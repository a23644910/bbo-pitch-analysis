# -*- coding: utf-8 -*-
"""比賽紀錄的 SQLite 資料庫（P1-2）：比賽當下記的、讀影片讀出來的放在一起查，每一球標來源。

放哪裡：平常比賽的資料庫資料夾（db\\，兩台電腦共用時在雲端硬碟）裡的 store\\bbo_<電腦名稱>.sqlite。
  - 每台電腦只寫自己的那個檔（雲端單一寫入：雲端硬碟同步時不會兩台搶同一個檔）；讀的時候把所有電腦的檔合起來，
    同一場在不同電腦都有的話用最後匯入的那份。
  - 同一台電腦兩個程式同時寫（例如邊打球邊讀影片），SQLite 自己會排隊（timeout 30 秒）。
存什麼：
  - games：每一場（來源 source：video_own／video_other；v2.0.81 觀戰：watch＝當場記的、video_watch＝從自己的直播讀的；space＝這場的投手卡、玩家編號是哪個資料庫的）
  - pitches：每一球（常用欄位＋整筆 JSON）
  - links：影片資料庫的編號 → 平常比賽資料庫的編號（同一張投手卡、同一個玩家）。影片和比賽當下各自有編號，
    靠這張表把同一個人、同一張卡接起來（對手檔案才能合在一起算）。
平常比賽（source=live）的每一球還是以 db\\all_pitches.csv 為準（手機 HUD、報告、整理玩家都用它），
讀的時候直接從那裡讀，不另外存一份；影片的場次才存進 SQLite。

用法：
  python engine/store.py import 場次資料夾…   把讀影片的場次放進資料庫（video_run 跑完會自動做）
  python engine/store.py rebuild             data\\video\\captures 裡全部重新放一次＋重新接編號
  python engine/store.py link                重新接編號（影片的投手卡、玩家 → 平常比賽的）
  python engine/store.py stats [--other]     各來源幾場幾球、接上幾個編號
  python engine/store.py exclude 場次… [--reason 原因]   這幾場不算進對手檔案、預測（例如俱樂部模式）；include 場次… 恢復
"""
import collections
import csv
import glob
import json
import os
import platform
import re
import sqlite3
import sys
import time
import uuid

import paths
import watch

SCHEMA_VERSION = 1
WATCH = ('watch', 'video_watch')      # 觀戰的來源（v2.0.81）：load() 預設不給，只有對手檔案會要
STALE_SB = 30.0                      # 記分板這麼多秒沒看到才記的「被打出去」＝比賽結束後的假球（跟 bbo_collector 一樣）
SB_FIELDS = ('count_age', 'inning', 'half', 'balls', 'strikes', 'outs', 'score_away', 'score_home')     # 看過記分板就至少有一格（v2.0.91）
KEY_COLS = ['unix_time', 'inning', 'half', 'balls', 'strikes', 'outs', 'result', 'pitch', 'speed', 'cell',
            'zone_u', 'zone_v', 'pitcher_id', 'pitcher_player', 'batter_player', 'pitcher_side', 'batter_hand', 'mode']
SCHEMA = """
CREATE TABLE IF NOT EXISTS info (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS games (
  game_id TEXT PRIMARY KEY, source TEXT, space TEXT, folder TEXT, started REAL, pitches INTEGER,
  version TEXT, video TEXT, video_start REAL, imported_at REAL, computer TEXT);
CREATE TABLE IF NOT EXISTS pitches (
  game_id TEXT, idx INTEGER, %s, data TEXT, PRIMARY KEY (game_id, idx));
CREATE TABLE IF NOT EXISTS links (
  kind TEXT, space TEXT, src TEXT, dst TEXT, score REAL, method TEXT, at REAL, PRIMARY KEY (kind, space, src));
""" % ', '.join(f'{c} TEXT' for c in KEY_COLS)


def computer():
    return re.sub(r'[^A-Za-z0-9_-]', '_', platform.node() or 'pc')


def store_dir(db_folder=None):
    return os.path.join(db_folder or paths.DB, 'store')


def store_path(db_folder=None):
    return os.path.join(store_dir(db_folder), f'bbo_{computer()}.sqlite')


def connect(db_folder=None):
    """這台電腦自己的資料庫檔（寫的時候用）"""
    p = store_path(db_folder)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    con = sqlite3.connect(p, timeout=30)
    con.execute('PRAGMA journal_mode=DELETE')     # 不用 WAL：雲端硬碟同步 -wal／-shm 檔會出事
    con.executescript(SCHEMA)
    con.execute("INSERT OR REPLACE INTO info VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
    con.commit()
    return con


# ---------------------------------------------------------------
# 編號空間：每個投手卡／玩家資料庫一個名字（平常比賽的＝main；影片的資料庫第一次用時給一個隨機名字）
# ---------------------------------------------------------------
def space_of(db_folder):
    if os.path.normcase(os.path.abspath(db_folder)) == os.path.normcase(os.path.abspath(paths.DB)):
        return 'main'
    p = os.path.join(db_folder, 'space.json')
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)['space']
    except (OSError, ValueError, KeyError):
        pass
    kind = os.path.basename(os.path.normpath(db_folder)).replace('db_', '') or 'db'
    sp = f'{kind}-{uuid.uuid4().hex[:8]}'
    os.makedirs(db_folder, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump({'space': sp, 'created': time.strftime('%Y-%m-%d %H:%M'), 'computer': computer()}, f)
    return sp


# ---------------------------------------------------------------
# 放進資料庫
# ---------------------------------------------------------------
def _meta(game_dir):
    try:
        with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def video_db_folder(game_dir, meta=None):
    """讀影片的場次用的投手卡／玩家資料庫（meta.json 有記就用記的，舊的場次用預設位置）"""
    meta = meta if meta is not None else _meta(game_dir)
    if meta.get('db_folder') and os.path.isdir(meta['db_folder']):
        return meta['db_folder']
    kind = (meta.get('video') or {}).get('kind', 'other')
    return os.path.join(paths.DATA, 'video', f'db_{kind}')


def _put(con, gid, source, space, folder, started, rows, version, video=None, video_start=None):
    con.execute('INSERT OR REPLACE INTO games VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (gid, source, space, folder, started, len(rows), version, video, video_start, time.time(), computer()))
    for r in rows:
        con.execute(f'INSERT OR REPLACE INTO pitches VALUES (?,?,{",".join("?" * len(KEY_COLS))},?)',
                    [gid, int(r['idx'])] + [r.get(c, '') for c in KEY_COLS] + [json.dumps(r, ensure_ascii=False)])


def import_watch(gid, rows, db_folder=None, game_dir='', meta=None):
    """觀戰當場記的一場（v2.0.81）→ 這台電腦的 SQLite（來源 watch；編號是平常比賽資料庫的）。同一場再放會整場換掉。
    不進 all_pitches.csv：那裡是「你的比賽」，很多地方直接讀"""
    rows = [{k: '' if v is None else str(v) for k, v in r.items()} for r in rows]    # 跟從 csv 讀回來的一樣（記分板的數字是 numpy，存不進 JSON）
    con = connect(db_folder)
    try:
        with con:
            con.execute('DELETE FROM pitches WHERE game_id = ?', (gid,))
            t0 = min((float(r['unix_time']) for r in rows if r.get('unix_time')), default=None)
            _put(con, gid, 'watch', 'main', os.path.abspath(game_dir) if game_dir else '', t0, rows,
                 (meta or _meta(game_dir)).get('version'))
    finally:
        con.close()


def import_game(game_dir, db_folder=None, con=None):
    """一個場次資料夾（讀影片的）→ 資料庫。同一場再放一次會整個換掉（重新整理過的場次）。回傳放進去的場次編號"""
    from pitcherdb import split_games
    meta = _meta(game_dir)
    v = meta.get('video')
    if not v:
        raise ValueError(f'{game_dir} 不是讀影片的場次（比賽當下的紀錄在 all_pitches.csv，不用放）')
    source = f"video_{v.get('kind', 'other')}"
    space = space_of(video_db_folder(game_dir, meta))
    with open(os.path.join(game_dir, 'pitches.csv'), encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    base = os.path.basename(os.path.normpath(game_dir))
    own = con is None
    con = con or connect(db_folder)
    ids = []
    try:
        with con:
            like = base.replace('_', '\\_') + '\\_%'      # 同一個資料夾分成好幾場：bbo_xxx_1、bbo_xxx_2…
            con.execute("DELETE FROM pitches WHERE game_id = ? OR game_id LIKE ? ESCAPE '\\'", (base, like))
            con.execute("DELETE FROM games WHERE game_id = ? OR game_id LIKE ? ESCAPE '\\'", (base, like))
            for gid, rs in split_games(rows, base):
                t0 = min((float(r['unix_time']) for r in rs if r.get('unix_time')), default=None)
                vs = None
                if t0 is not None and v.get('epoch') is not None:
                    vs = round(t0 - float(v['epoch']), 1)
                src = 'video_watch' if source == 'video_own' and watch.is_watch(rs) else source      # 直播裡觀戰的那幾場（v2.0.81）
                _put(con, gid, src, space, os.path.abspath(game_dir), t0, rs, meta.get('version'), v.get('file'), vs)
                ids.append(gid)
    finally:
        if own:
            con.close()
    return ids


# ---------------------------------------------------------------
# 接編號：影片資料庫的投手卡／玩家 → 平常比賽資料庫的
# ---------------------------------------------------------------
CARD_LINK = 0.97      # 名字條灰階（兩邊都模糊 σ=1）：同一張卡 0.976～0.997；只差名字的「94 陳毅信／94 曹圭帝」0.94、
#                       「04 潘威倫／94 陳毅信」0.96（12/6 直播 79 張對 12/4～5 的資料庫：27 張接上、0 張接錯）
GRAY_SIGMA = 1.0
# 年份要一樣：同一個選手不同年份的卡很多（22／23／24 E.菲利浦斯、18／19 黃子鵬、25／26 陳冠宇），名字條灰階都 0.98 以上，
# 只差第二個數字。→ 年份兩個數字用「平常比賽資料庫裡有取名字的卡」當 0～9 樣板讀出來（12/6 糊的直播 62 張讀對 61 張，
# 讀錯那張分數 0.44），兩邊年份讀得出來而且一樣才接；讀不出來（分數 < 0.6）就不接。
DIGIT_MIN = 0.6


def _read_bar(p):
    import cv2
    import numpy as np
    import pitcherdb as P
    try:
        bar = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
    except (OSError, ValueError):
        return None
    x2, y2 = P.NAME_BOX[2:]
    bx, by = P.BAR_BOX[:2]
    if bar is None or bar.shape[0] < y2 - by or bar.shape[1] < x2 + P.PAD - bx:
        return None
    return bar


def bar_mask(bar):
    """一張名字條圖 → (加邊的遮罩, 名字遮罩, 卡色)；讀不到回傳 None。兩邊都用同一套方法重算，才比得起來"""
    import pitcherdb as P
    x1, y1, x2, y2 = P.NAME_BOX
    bx, by = P.BAR_BOX[:2]
    pad = P.PAD
    big = bar[max(0, y1 - pad - by):y2 + pad - by, x1 - pad - bx:x2 + pad - bx]
    oy, ox = (y1 - by) - max(0, y1 - pad - by), pad
    mp = P._lossy_name_mask(big, (ox, oy, ox + (x2 - x1), oy + (y2 - y1)))
    if mp is None:
        return None
    return mp, mp[oy:oy + (y2 - y1), ox:ox + (x2 - x1)], P.color_name(P.bar_color(bar))


def bar_gray(bar):
    """名字條的灰階（模糊過）：(加邊, 名字)。兩邊清楚程度不同（比賽當下 vs 影片）時比二值遮罩穩"""
    import cv2
    import numpy as np
    import pitcherdb as P
    x1, y1, x2, y2 = P.NAME_BOX
    bx, by = P.BAR_BOX[:2]
    pad = P.PAD
    g = cv2.cvtColor(bar, cv2.COLOR_BGR2GRAY).astype(np.float32)
    big = g[max(0, y1 - pad - by):y2 + pad - by, x1 - pad - bx:x2 + pad - bx]
    oy, ox = (y1 - by) - max(0, y1 - pad - by), pad
    return (cv2.GaussianBlur(big, (0, 0), GRAY_SIGMA),
            cv2.GaussianBlur(big[oy:oy + (y2 - y1), ox:ox + (x2 - x1)], (0, 0), GRAY_SIGMA))


def bar_icon(bar):
    """名字條最右邊的天氣圖示（灰階、模糊過）"""
    import cv2
    import numpy as np
    import pitcherdb as P
    x0 = P.NAME_BOX[2] - P.BAR_BOX[0] + 1
    x1 = P.BAR_BOX[2] - P.BAR_BOX[0] - 1
    h = P.BAR_BOX[3] - P.BAR_BOX[1]
    if bar.shape[0] < h or bar.shape[1] < x1:
        return None
    g = cv2.cvtColor(bar, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return cv2.GaussianBlur(g[1:h - 1, x0:x1], (0, 0), 1.0)


def _bars(db_folder, fn):
    out = {}
    for p in sorted(glob.glob(os.path.join(db_folder, 'pitchers', 'P*_bar.png'))):
        bar = _read_bar(p)
        v = fn(bar) if bar is not None else None
        if v is not None:
            out[os.path.basename(p)[:5]] = v
    return out


def _bar_masks(db_folder):
    return _bars(db_folder, bar_mask)


def _bar_grays(db_folder):
    return _bars(db_folder, bar_gray)


def _gray_score(a, b):
    import cv2
    s = 0.0
    for big, ref in ((a[0], b[1]), (b[0], a[1])):
        if ref.std() > 0 and big.shape[0] >= ref.shape[0] and big.shape[1] >= ref.shape[1]:
            s = max(s, float(cv2.matchTemplate(big, ref, cv2.TM_CCOEFF_NORMED).max()))
    return s


def _segs(mask, n=3):
    col = mask.sum(axis=0)
    out, x = [], 0
    while x < mask.shape[1] and len(out) < n:
        if col[x] > 0:
            st = x
            while x < mask.shape[1] and col[x] > 0:
                x += 1
            out.append((st, x))
        x += 1
    return out


def _glyph(mask, seg):
    import cv2
    import numpy as np
    g = mask[:, seg[0]:seg[1]].astype(np.float32)
    ys = np.nonzero(g.sum(axis=1))[0]
    if len(ys) == 0:
        return None
    return cv2.GaussianBlur(cv2.resize(g[ys[0]:ys[-1] + 1], (8, 12), interpolation=cv2.INTER_AREA), (0, 0), 0.7)


def _year_glyphs(name_mask):
    """名字最前面是不是「兩個數字＋空白」（年份）→ 兩個數字的樣子；不是回傳 None"""
    sg = _segs(name_mask)
    if len(sg) < 3:
        return None
    (a0, a1), (b0, b1), (c0, c1) = sg[:3]
    if not (3 <= a1 - a0 <= 8 and 3 <= b1 - b0 <= 8 and c0 - b1 >= 2):
        return None
    ga, gb = _glyph(name_mask, (a0, a1)), _glyph(name_mask, (b0, b1))
    return (ga, gb) if ga is not None and gb is not None else None


def _ncc(a, b):
    import numpy as np
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d else 0.0


def _digit_lib(masks, names):
    """有取名字、名字開頭是年份的卡 → 0～9 每個數字的樣子"""
    lib = []
    for pid, m in masks.items():
        nm = names.get(pid, '')
        if len(nm) >= 3 and nm[:2].isdigit() and nm[2] == ' ':
            yg = _year_glyphs(m[1])
            if yg:
                lib += [(nm[0], yg[0]), (nm[1], yg[1])]
    return lib


def _read_year(m, lib):
    """名字條的年份：'' 沒有年份；'17' 讀到；None 有年份但讀不出來"""
    yg = _year_glyphs(m[1])
    if yg is None:
        return ''
    if not lib:
        return None
    out = ''
    for g in yg:
        by = {}
        for lab, t in lib:
            by[lab] = max(by.get(lab, -1.0), _ncc(g, t))
        lab, sc = max(by.items(), key=lambda x: x[1])
        if sc < DIGIT_MIN:
            return None
        out += lab
    return out


def link_cards(src_folder, main_folder):
    """影片資料庫的每張投手卡 → 平常比賽資料庫裡同一張（卡色一樣、名字條灰階夠像、年份數字也像）。回傳 [(src, dst, 分數)]"""
    src, dst = _bar_masks(src_folder), _bar_masks(main_folder)
    gsrc, gdst = _bar_grays(src_folder), _bar_grays(main_folder)
    isrc, idst = _bar_icons(src_folder), _bar_icons(main_folder)
    try:
        with open(os.path.join(main_folder, 'pitchers.json'), encoding='utf-8') as f:
            names = {k: v.get('name', '') for k, v in json.load(f).items()}
    except (OSError, ValueError):
        names = {}
    named = {k for k, v in names.items() if v}
    lib = _digit_lib(dst, names)
    out = []
    for sid, a in src.items():
        cands = []
        if sid not in gsrc:
            continue
        ya = None
        for did, b in dst.items():
            if a[2] != b[2] or did not in gdst:
                continue
            s = _gray_score(gsrc[sid], gdst[did])
            if s < CARD_LINK:
                continue
            if ya is None:
                ya = _read_year(a, lib)
            nm = names.get(did, '')
            yb = nm[:2] if len(nm) >= 3 and nm[:2].isdigit() and nm[2] == ' ' else _read_year(b, lib)
            if ya is None or yb is None:
                # 年份讀不出來（平常比賽的資料庫還沒有取名字的卡當數字樣板、字太糊）：改用影片自己合併那套——
                # 年份兩個數字直接比＋天氣圖示也要一樣（v2.0.22）
                if sid not in isrc or did not in idst or \
                        not same_card((a, gsrc[sid], isrc[sid]), (b, gdst[did], idst[did])):
                    continue
            elif ya != yb:
                continue
            cands.append((s, did in named, did))
        if cands:
            top = max(c[0] for c in cands)
            # 平常比賽的資料庫自己也有重複的（同一張卡兩個編號）：差不多像的話接到有名字的那個
            s, _, did = max((c for c in cands if c[0] >= top - 0.005), key=lambda c: (c[1], c[0]))
            out.append((sid, did, round(s, 3)))
    return out


# 影片資料庫自己的重複投手卡：同一張卡在清楚的直播（11/30）和糊的直播（12/6、12/8）名字條差太多，比賽當下那套 0.92 對不上，
# 被建了兩個編號；同一部直播裡技能特效蓋住名字條時也會多建（三部直播 127 張裡 14 韓賢熙、Noodles.H、17 史博威、金卡 J.科斯曼…
# 13 組）。分析時（對手檔案）要當同一張 → 接編號時一起做（links 的 method='self'），比賽當下的資料庫不動。
# 條件比接到平常比賽資料庫更嚴：卡色一樣、名字條灰階 ≥ CARD_LINK，而且
#  - 天氣圖示（名字條最右邊；每張卡固定一種天氣）要像：同一張卡 0.95～0.99；同選手不同年份的卡天氣常不同，0.60～0.85
#  - 年份兩個數字直接比（不用讀出是幾）：同一張卡最低 0.625；不同年份至少一個數字 ≤ 0.44；一邊有年份一邊沒有 → 不合
# 12/9 用三部直播（127 張）、加第四部（139 張）的影片資料庫看圖對過：13 組（18 張）全合；灰階 ≥0.97 的不同年份 6 對全擋掉
# （天氣圖示、年份各自都擋得掉）；漏掉的只有滑鼠游標蓋住名字條的 1 張（灰階 0.905）。
CARD_SELF_ICON = 0.90
CARD_SELF_YEAR = 0.55


def _bar_icons(db_folder):
    return _bars(db_folder, bar_icon)


def _icon_score(a, b):
    """兩個天氣圖示像不像（容許上下 1、左右 2 像素的偏移）"""
    import numpy as np
    best = -1.0
    for dy in (-1, 0, 1):
        for dx in (-2, -1, 0, 1, 2):
            bs = np.roll(np.roll(b, dy, 0), dx, 1)
            best = max(best, _ncc(a[2:-2, 3:-3], bs[2:-2, 3:-3]))
    return best


def _same_year(ma, mb):
    ya, yb = _year_glyphs(ma[1]), _year_glyphs(mb[1])
    if ya is None and yb is None:
        return True
    if ya is None or yb is None:
        return False
    return min(_ncc(x, y) for x, y in zip(ya, yb)) >= CARD_SELF_YEAR


def same_card(a, b):
    """兩張名字條是不是同一張卡（a、b＝(bar_mask, bar_gray, bar_icon)）：卡色、名字條灰階、天氣圖示、年份數字都要對上。
    回傳名字條灰階分數，不是同一張回傳 0"""
    (ma, ga, ia), (mb, gb, ib) = a, b
    if ma[2] != mb[2]:
        return 0.0
    s = _gray_score(ga, gb)
    if s < CARD_LINK or _icon_score(ia, ib) < CARD_SELF_ICON or not _same_year(ma, mb):
        return 0.0
    return s


def self_link_cards(src_folder, linked, space):
    """影片資料庫裡同一張卡的不同編號 → 分組（像的兩兩連起來）。回傳 [(src, dst, 分數)]：
    組裡有接到平常比賽的編號（只有一個）→ 沒接上的也接到它；都沒接上 → 接到組裡最小的編號（寫成 space:編號）；
    組裡接到兩個不同的平常比賽編號 → 那幾個不動，只把沒接上的併在一起。linked：{影片編號: 平常比賽編號}"""
    masks, grays, icons = _bar_masks(src_folder), _bar_grays(src_folder), _bar_icons(src_folder)
    ids = sorted(set(masks) & set(grays) & set(icons))
    parent = {i: i for i in ids}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    best = {}
    for n, a in enumerate(ids):
        for b in ids[n + 1:]:
            s = same_card((masks[a], grays[a], icons[a]), (masks[b], grays[b], icons[b]))
            if not s:
                continue
            parent[root(b)] = root(a)
            best[a] = max(best.get(a, 0.0), s)
            best[b] = max(best.get(b, 0.0), s)
    groups = {}
    for i in ids:
        groups.setdefault(root(i), []).append(i)
    out = []
    for g in groups.values():
        if len(g) < 2:
            continue
        mains = {linked[i] for i in g if i in linked}
        free = sorted(i for i in g if i not in linked)
        if len(mains) == 1:
            dst = mains.pop()
            out += [(i, dst, round(best[i], 3)) for i in free]
        elif len(free) >= 2:
            out += [(i, f'{space}:{free[0]}', round(best[i], 3)) for i in free[1:]]
    return out


# 平常比賽資料庫自己的重複投手卡（v2.0.64；使用者 12/14 說做）：桌機放大畫面糊、筆電清楚，同一張卡被建成好幾個編號
# （12/14 雲端資料庫：17 史博威 P0001／P0046／P0072／P0199、P.尼克羅 黑卡 5 個…同選手同卡色 116 對）。
# 候選只看「同一個選手」（cardfamily 的 nb）而且兩邊都是平常比賽的編號；判斷跟直播自己的重複卡一樣嚴（same_card：卡色、
# 名字條灰階 ≥ CARD_LINK、天氣圖示、年份數字），再加：兩張卡都讀過 TAB 球種表 → 每一格的名字和等級要一樣（不一樣＝不同年份／版本）。
# 結果存資料庫資料夾的 card_merge.json（兩台共用）：{'map': {編號: 組裡最小的編號}}；store.load 的 card、手機的預測都用合併後的。
# 原本的紀錄不改。`python engine/store.py merge-cards [--list|--off|--on]`（--off 先不用、--on 恢復）。
MERGE_FILE = 'card_merge.json'
_MERGE_CACHE = {}


def card_merge(db_folder=None):
    """{編號: 合併到的編號}（沒有或 --off 回 {}）"""
    p = os.path.join(db_folder or paths.DB, MERGE_FILE)
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {}
    c = _MERGE_CACHE.get(p)
    if c and c[0] == mt:
        return c[1]
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    m = {} if d.get('off') else dict(d.get('map') or {})
    _MERGE_CACHE[p] = (mt, m)
    return m


def _menus_by_card(db_folder):
    """all_pitches.csv 每張卡的球種表（多數決）"""
    import tabcards
    from collections import Counter, defaultdict
    c = defaultdict(Counter)
    p = os.path.join(db_folder, 'all_pitches.csv')
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if r.get('pitcher_id') and r.get(tabcards.MENU_FIELD):
                    c[r['pitcher_id']][r[tabcards.MENU_FIELD]] += 1
    return {k: tabcards.parse_menu(tabcards.menu_vote(v)) for k, v in c.items()}


def menus_compatible(a, b):
    """兩張卡的球種表：都有讀到的格名字、等級要一樣（一邊沒讀過＝不擋）"""
    if not a or not b:
        return True
    if len(a) != len(b):
        return False
    for (na, ga), (nb, gb) in zip(a, b):
        if na != '?' and nb != '?' and na != nb:
            return False
        if ga and gb and ga != gb:
            return False
    return True


def update_card_merge(db_folder=None, family=None, verbose=False):
    """重算 card_merge.json（--off 的照舊不用）。family：cardfamily 的 {卡: [同選手的卡]}（不給就讀快取）。回傳 {編號: 合併到的}"""
    db_folder = db_folder or paths.DB
    p = os.path.join(db_folder, MERGE_FILE)
    try:
        with open(p, encoding='utf-8') as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    if family is None:
        import cardfamily
        family = cardfamily.load(db_folder)
    pairs = sorted({tuple(sorted((a, b))) for a, nbs in family.items() for b in nbs
                    if ':' not in a and ':' not in b and a.startswith('P') and b.startswith('P')})
    ids = sorted({x for ab in pairs for x in ab})
    bars = {}
    for i in ids:
        bar = _read_bar(os.path.join(db_folder, 'pitchers', f'{i}_bar.png'))
        if bar is None:
            continue
        m, g, ic = bar_mask(bar), bar_gray(bar), bar_icon(bar)
        if m is not None and ic is not None:
            bars[i] = (m, g, ic)
    menus = _menus_by_card(db_folder)
    parent = {i: i for i in bars}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    ok, vetoed = [], []
    for a, b in pairs:
        if a not in bars or b not in bars:
            continue
        sc = same_card(bars[a], bars[b])
        if not sc:
            continue
        if not menus_compatible(menus.get(a), menus.get(b)):
            vetoed.append([a, b, round(sc, 3)])
            continue
        ok.append([a, b, round(sc, 3)])
        parent[root(b)] = root(a)
    groups = {}
    for i in bars:
        groups.setdefault(root(i), []).append(i)
    mp = {}
    for g in groups.values():
        if len(g) < 2:
            continue
        g = sorted(g)
        # 組裡的球種表要彼此都對得上（A 像 B、B 像 C 但 A、C 的表不一樣 → 這組不合）
        if any(not menus_compatible(menus.get(x), menus.get(y)) for k, x in enumerate(g) for y in g[k + 1:]):
            continue
        for x in g[1:]:
            mp[x] = g[0]
    out = {'v': 1, 'off': bool(old.get('off')), 'map': mp, 'pairs': ok, 'vetoed_by_menu': vetoed, 'candidates': len(pairs),
           'at': __import__('datetime').datetime.now().isoformat(timespec='seconds')}
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    _MERGE_CACHE.pop(p, None)
    if verbose:
        print(f'[資料庫] 同一張卡的不同編號：候選 {len(pairs)} 對、合併 {len(mp)} 個編號（{len(ok)} 對像）、'
              f'球種表不一樣擋掉 {len(vetoed)} 對' + ('（現在 --off 不用）' if out['off'] else ''))
    return {} if out['off'] else mp


def link_players(src_folder, main_folder):
    """影片資料庫的玩家 → 平常比賽資料庫的（用認人那套比法，含模糊比法）。回傳 [(src, dst, 分數)]"""
    import cv2
    import numpy as np
    import pitcherdb as P
    if not os.path.isdir(os.path.join(src_folder, 'players')) or not os.path.isdir(os.path.join(main_folder, 'players')):
        return []
    main = P.PitcherDB(os.path.join(main_folder, 'players'), prefix='U')
    out = []
    for p in sorted(glob.glob(os.path.join(src_folder, 'players', 'pitchers', 'U*_mask.png'))):
        if '_alt' in os.path.basename(p):
            continue
        m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
        if m is None:
            continue
        m = (m > 127).astype(np.uint8)
        pid, s = main.match({'mask': m, 'mask_pad': np.pad(m, 3), 'bar': None, 'color': [0, 0, 0]})
        if pid and s >= main.match_th:
            out.append((os.path.basename(p)[:5], pid, round(float(s), 3)))
    return out


def link(src_folder, main_folder=None, con=None):
    """接一個影片資料庫的編號，寫進 links（同一個編號重接會換成新的結果）。
    回傳 (投手卡接上幾張／共幾張, 玩家…, 影片資料庫裡重複的投手卡合併幾張)"""
    main_folder = main_folder or paths.DB
    space = space_of(src_folder)
    cards = link_cards(src_folder, main_folder)
    players = link_players(src_folder, main_folder)
    selfs = self_link_cards(src_folder, {s: d for s, d, _ in cards}, space)
    own = con is None
    con = con or connect(main_folder)
    try:
        with con:
            con.execute('DELETE FROM links WHERE space = ?', (space,))
            now = time.time()
            for kind, lst, method in (('P', cards, 'bar'), ('U', players, 'mask'), ('P', selfs, 'self')):
                for s, d, sc in lst:
                    con.execute('INSERT OR REPLACE INTO links VALUES (?,?,?,?,?,?,?)', (kind, space, s, d, sc, method, now))
    finally:
        if own:
            con.close()
    n_cards = len(glob.glob(os.path.join(src_folder, 'pitchers', 'P*_bar.png')))
    n_players = len([p for p in glob.glob(os.path.join(src_folder, 'players', 'pitchers', 'U*_mask.png')) if '_alt' not in p])
    return (len(cards), n_cards), (len(players), n_players), len(selfs)


# ---------------------------------------------------------------
# 讀：所有電腦的檔＋平常比賽的 all_pitches.csv 合起來，編號換成平常比賽資料庫的
# ---------------------------------------------------------------
def player_moves(db_folder=None):
    """整理玩家（tools/merge_players.py）合併掉的編號 → 現在的編號。all_pitches.csv 合併時就改了，觀戰的球在 SQLite 裡沒改 → 讀的時候換。
    現在還在用的編號不換（合併可以 --undo）"""
    out = {}
    for sub in ('players', 'players1v1'):
        d = os.path.join(db_folder or paths.DB, sub)
        try:
            with open(os.path.join(d, 'pitchers.json'), encoding='utf-8') as f:
                now = json.load(f)
        except (OSError, ValueError):
            continue
        mp = {}
        for p in sorted(glob.glob(os.path.join(d, '_merged_*', 'merge_log.json'))):
            try:
                with open(p, encoding='utf-8') as f:
                    mp.update(json.load(f).get('mapping') or {})
            except (OSError, ValueError):
                pass
        for k, v in now.items():
            mp.update({o: k for o in v.get('merged_from') or ()})
        for k in mp:
            v, n = k, 0
            while v not in now and v in mp and n < 20:
                v, n = mp[v], n + 1
            if v != k and v in now:
                out[k] = v
    return out


def _read_files(db_folder):
    games, pitches, links = {}, {}, {}
    for p in sorted(glob.glob(os.path.join(store_dir(db_folder), 'bbo_*.sqlite'))):
        try:
            con = sqlite3.connect(f'file:{p}?mode=ro', uri=True, timeout=10)
        except sqlite3.Error:
            continue
        try:
            con.row_factory = sqlite3.Row
            for g in con.execute('SELECT * FROM games'):
                g = dict(g)
                if g['game_id'] not in games or (g['imported_at'] or 0) > (games[g['game_id']][0]['imported_at'] or 0):
                    games[g['game_id']] = (g, p)
            for k in con.execute('SELECT * FROM links'):
                k = dict(k)
                key = (k['kind'], k['space'], k['src'])
                if key not in links or (k['at'] or 0) > (links[key]['at'] or 0):
                    links[key] = k
            pitches[p] = con
        except sqlite3.Error:
            con.close()
    out = []
    for gid, (g, p) in games.items():
        con = pitches.get(p)
        if con is None:
            continue
        for r in con.execute('SELECT data FROM pitches WHERE game_id = ? ORDER BY idx', (gid,)):
            row = json.loads(r[0])
            row.update(game=gid, source=g['source'], space=g['space'])
            out.append(row)
    for con in pitches.values():
        con.close()
    return games, out, links


# ---------------------------------------------------------------
# 不算的場次（例如俱樂部模式：對手、卡的規則不一樣）：資料庫資料夾的 excluded_games.json（兩台電腦共用）
# 給場次資料夾名字（bbo_20261128_224959）就是那個資料夾分出來的每一場（_1、_2…）都不算；資料本身不刪，include 就恢復
# ---------------------------------------------------------------
EXCLUDE_FILE = 'excluded_games.json'


def excluded(db_folder=None):
    try:
        with open(os.path.join(db_folder or paths.DB, EXCLUDE_FILE), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def set_excluded(games, reason='', db_folder=None, remove=False):
    db_folder = db_folder or paths.DB
    d = excluded(db_folder)
    for g in games:
        g = os.path.basename(os.path.normpath(g))
        if remove:
            d.pop(g, None)
        else:
            d[g] = {'reason': reason, 'at': time.strftime('%Y-%m-%d %H:%M'), 'computer': computer()}
    os.makedirs(db_folder, exist_ok=True)
    with open(os.path.join(db_folder, EXCLUDE_FILE), 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    return d


def is_excluded(game, ex):
    g = str(game or '')
    return any(g == k or g.startswith(k + '_') for k in ex)


def load(db_folder=None, include_other=False, include_live=True, include_excluded=False, include_casual=False, include_watch=False):
    """所有的球（dict），加上 game、source、space，以及接好的編號：
    card（投手卡）、pitcher_u、batter_u（玩家）——平常比賽的編號；影片裡接不上的寫成「space:編號」，不會跟別的撞。
    include_other：別人的影片（video_other）預設不算。
    include_watch：觀戰的球（v2.0.81，來源 watch／video_watch、pitcher_side＝watch）預設不給：不是你的比賽。
    include_casual：像「講好隨便打」的段落（outcome.casual_runs：連續 8 球以上被打出去、落點都在同一點）預設不算（v2.0.64）。"""
    db_folder = db_folder or paths.DB
    rows = []
    if include_live:
        p = os.path.join(db_folder, 'all_pitches.csv')
        if os.path.exists(p):
            with open(p, encoding='utf-8-sig') as f:
                for r in csv.DictReader(f):
                    if None in r or not str(r.get('game') or '').startswith('bbo_'):
                        continue                 # 檔案被寫壞留下的半行（pitcherdb.repair_all_pitches 下次寫入時會修）
                    r['source'] = r.get('source') or 'live'
                    r['space'] = 'main'
                    rows.append(r)
    _, vrows, links = _read_files(db_folder)
    rows += [r for r in vrows if (include_other or r['source'] != 'video_other') and (include_watch or r['source'] not in WATCH)]
    for r in rows:
        if r.get('bat_wx2') == '灰':       # 打者卡第二天氣「整個灰色的圓」＝陰天（使用者 2026-12-23）；2.0.88 起直接記「陰」，以前的讀的時候換、檔案不動
            r['bat_wx2'] = '陰'
    ex = {} if include_excluded else excluded(db_folder)
    if ex:
        rows = [r for r in rows if not is_excluded(r.get('game'), ex)]
    del LAST_XJUNK[:]
    junk = collections.Counter(r.get('game') for r in rows if x_junk(r))
    if junk:      # 2.0.64／2.0.65 看到 ⊗ 補開、沒讀到字卡的球（火焰特效、球場上紅色的東西）：記成被打出去，不算（v2.0.66）
        rows = [r for r in rows if not x_junk(r)]
        LAST_XJUNK.extend(sorted(junk.items()))
    del LAST_STALE[:]
    stale = collections.Counter(r.get('game') for r in rows if stale_junk(r))
    if stale:     # 比賽結束後的畫面記成「被打出去」（v2.0.81；收集器 2.0.81 起不記）
        rows = [r for r in rows if not stale_junk(r)]
        LAST_STALE.extend(sorted(stale.items()))
    del LAST_NOSB[:]
    nosb = collections.Counter(r.get('game') for r in rows if no_sb_junk(r))
    if nosb:      # 從來沒看過記分板的「被打出去」：打擊練習、開場前的大廳（v2.0.91；收集器 2.0.91 起不記）
        rows = [r for r in rows if not no_sb_junk(r)]
        LAST_NOSB.extend(sorted(nosb.items()))
    del LAST_SAMEDUP[:], LAST_ECHO[:], LAST_CARRY[:]
    dirty = set()
    try:      # 同一球記了兩筆（v2.0.72；以前的場次讀的時候拿掉，收集器 2.0.72 起收尾就拿掉）
        import outcome
        grp = {}
        for r in rows:
            grp.setdefault((r.get('source'), r.get('game'), r.get('game_no')), []).append(r)
        sd, dirty = [], set()
        for key, rs in grp.items():
            d = outcome.same_pitch_dups(rs)
            if d:
                LAST_SAMEDUP.append((key[1], len(d)))
            e = outcome.echo_balls([r for r in rs if not any(r is x for x in d)])      # 全壘打後多記的假球（v2.0.82）
            if e:
                LAST_ECHO.append((key[1], len(e)))
            if d or e:
                outcome.remove(rs, d + e)      # 前一球記下後面少了幾筆（重推結果要跳過去）
                sd += d + e
                dirty.add(key)
        if sd:
            ids = {id(r) for r in sd}
            rows = [r for r in rows if id(r) not in ids]
    except Exception as e:
        print(f'[資料庫] 同一球兩筆沒拿掉：{e}')
    rows = drop_video_dups(rows)
    del LAST_CASUAL[:]
    try:      # 1v1 你是哪一邊讀不到的球：整場多數決補（v2.0.64；12/7 直播對手投的 107 球沒標誰投）
        import outcome
        by = {}
        for r in rows:
            by.setdefault((r.get('source'), r.get('game'), r.get('game_no')), []).append(r)
        casual = set()
        for (src, g, gno), rs in by.items():
            outcome.fill_1v1(rs)
            all_rs = rs
            ts = _times(rs)
            rs = [rs[i] for i in sorted(range(len(rs)), key=lambda i: (ts[i] != ts[i], ts[i]))]
            if str(src).startswith('video') and not any(r.get('score_away_raw') or r.get('score_home_raw') for r in rs):
                outcome.smooth_scores(rs)      # 直播：進攻那一隊反白的比分格常讀錯（以前讀的也在這裡修，v2.0.64）
            c = outcome.carry_counts(all_rs)   # 打席中途換投手、記分板暫時歸零的球數（v2.0.82；收集器 2.0.82 起收尾就改）
            if c:
                LAST_CARRY.append((g, len(c)))
            if c or (src, g, gno) in dirty:
                outcome.label(rs)              # 拿掉假球、改了球數 → 界外／上壘／幾壘安打重推
            if include_casual:
                continue
            for a, b, n in outcome.casual_runs(rs):
                i0, i1 = next(i for i, r in enumerate(rs) if r is a), next(i for i, r in enumerate(rs) if r is b)
                casual.update(id(r) for r in rs[i0:i1 + 1])
                LAST_CASUAL.append((g, f"{a.get('inning')}{a.get('half')}～{b.get('inning')}{b.get('half')}", i1 - i0 + 1))
        if casual:      # 像「講好隨便打」的段落：不算（打出去的球都在同一點，不是真的配球；store.load(include_casual=True) 看得到）
            rows = [r for r in rows if id(r) not in casual]
    except Exception as e:
        print(f'[資料庫] 1v1 補誰投／隨便打的段落失敗：{e}')

    moved = player_moves(db_folder) if any(r['source'] == 'watch' for r in rows) else {}

    def canon(kind, space, v):
        if not v or space == 'main':
            return moved.get(v, v) if v and kind == 'U' else v or ''
        k = links.get((kind, space, v))
        return k['dst'] if k else f'{space}:{v}'

    merge = card_merge(db_folder)        # v2.0.64：平常比賽資料庫裡同一張卡的不同編號
    for r in rows:
        sp = r['space']
        c = canon('P', sp, r.get('pitcher_id'))
        r['card'] = merge.get(c, c)
        r['pitcher_u'] = canon('U', sp, r.get('pitcher_player'))
        r['batter_u'] = canon('U', sp, r.get('batter_player'))
    try:      # 「新球種N」有正名（Gemini 判讀取的，v2.0.57）→ 用正名（原本的在 pitch_raw）
        import labels
        labels.apply_rows(rows, db_folder)
    except Exception as e:
        print(f'[資料庫] 新球種正名讀不到：{e}')
    return rows


DUP_FILL = ('box_cu', 'box_cv', 'box_w', 'box_h', 'box_color', 'box_frames', 'zone_hand', 'swing', 'swing_score',
            'mybox_col', 'mybox_row', 'mybox_color', 'mybox_src', 'mybox_w', 'mybox_h')
MOVE_FILL = ('mv_du', 'mv_dv', 'mv_bu', 'mv_bv', 'mv_vis')   # 球最後怎麼跑（v2.0.43）：直播（影片每一格）量得比比賽當下準，比賽當下沒有就補（不算揮棒來源）
DUP_TOL = 0.7          # 對齊之後同一球兩邊差不到這麼多秒
DUP_TOL_CONTACT = 3.0  # 被打出去的球：兩邊記的時間點不一樣（藍圈什麼時候不見），差到 3 秒都算同一球
LAST_ECHO = []         # 最近一次 load 拿掉的全壘打後的假球（v2.0.82，outcome.echo_balls）：[(場次, 幾球)]
LAST_CARRY = []        # 最近一次 load 改的「換投手、記分板暫時歸零」的球數（v2.0.82，outcome.carry_counts）：[(場次, 幾球)]
LAST_CASUAL = []       # 最近一次 load 拿掉的「講好隨便打」段落：[(場次, 局數, 幾球)]
LAST_XJUNK = []        # 最近一次 load 拿掉的 ⊗ 補開、沒有字卡的假球（v2.0.66）：[(場次, 幾球)]
LAST_SAMEDUP = []      # 最近一次 load 拿掉的「同一球記了兩筆」（v2.0.72，outcome.same_pitch_dups）：[(場次, 幾筆)]


def x_junk(r):
    """2.0.64／2.0.65 看到 ⊗ 補開一球、卻沒讀到字卡（火焰特效、球場上紅色的東西…）→ 記成「被打出去」的假球。
    2.0.66 起收集器不記這種球；以前記的讀的時候拿掉（有字卡的好球、壞球是真的，照算）。"""
    return r.get('trigger') == 'x' and r.get('result') not in ('BALL', 'STRIKE')


def stale_junk(r):
    """比賽結束後（大廳、結算畫面）記成「被打出去」的假球：開這一球時記分板已經 30 秒以上沒看到、TAB 也沒開、沒有字卡。
    12/3～12/21 有 26 顆，全部在那場最後一球之後、沒有一顆有打擊框；2.0.81 起收集器不記，以前的讀的時候拿掉"""
    if r.get('result') != 'CONTACT' or str(r.get('tab_screen')) == '1':
        return False
    try:
        return float(r.get('count_age')) > STALE_SB
    except (TypeError, ValueError):
        return False


def no_sb_junk(r):
    """從開程式到這一球都沒看過記分板（記分板那幾格全部空白）、TAB 沒開、沒有字卡的「被打出去」＝打擊練習、開場前的大廳，不是比賽
    （v2.0.91，工作單 #31：12/24 晚 63 球）。12/3～12/29 有 72 球，全部在那次第一次看到記分板之前；有字卡的照算"""
    return (r.get('result') == 'CONTACT' and str(r.get('tab_screen')) != '1' and 'count_age' in r and
            all(r.get(k) in (None, '') for k in SB_FIELDS))


def not_game(r):
    """不是比賽的球：比賽結束後的假球、沒有記分板的打擊練習（問題報告、自我檢查讀單場的 pitches.csv 時用；load 自己會拿掉）"""
    return stale_junk(r) or no_sb_junk(r)


LAST_STALE = []        # 最近一次 load 拿掉的比賽結束後的假球（v2.0.81）：[(場次, 幾球)]
LAST_NOSB = []         # 最近一次 load 拿掉的沒有記分板的球（打擊練習、開場前的大廳；v2.0.91）：[(場次, 幾球)]
LAST_DUPS = []         # 最近一次 load 找到的重複：[(比賽當下的場次, 直播的場次, 時間差, 對上幾球, 拿掉幾球, 補回幾球)]


def _count(r):
    try:
        return int(r.get('balls')), int(r.get('strikes'))
    except (TypeError, ValueError):
        return None


def _next_count(r):
    """這一球之後、同一個打席下一球的球數（壞球、好球才推得出來；四壞、三振、打出去 → None）"""
    c = _count(r)
    if c is None:
        return None
    b, s = c
    if r.get('result') == 'BALL':
        return (b + 1, s) if b < 3 else None
    if r.get('result') == 'STRIKE':
        return (b, s + 1) if s < 2 else None
    return None


def live_missed(prev_live, ball, next_live):
    """比賽當下漏掉、直播有記到的球（v2.0.64，P1-6 漏球基準）：比賽當下前一球推出來的球數＝直播這球的球數，
    而且直播這球推出來的球數＝比賽當下下一球的球數（同一局、同一個半局）→ 真的是比賽當下漏的，不是直播多記或讀錯"""
    if prev_live is None or next_live is None:
        return False
    same = lambda a, b: a.get('inning') == b.get('inning') and a.get('half') == b.get('half') and a.get('outs') == b.get('outs')
    if not (same(prev_live, ball) and same(ball, next_live)):
        return False
    e1, e2 = _next_count(prev_live), _next_count(ball)
    return e1 is not None and e2 is not None and e1 == _count(ball) and e2 == _count(next_live)


def _times(rs):
    import numpy as np
    t = []
    for r in rs:
        try:
            t.append(float(r.get('unix_time')))
        except (TypeError, ValueError):
            t.append(float('nan'))
    return np.array(t)


def _align(tl, kl, tv, kv, offs, tol):
    """直播的時間 − 比賽當下的時間 試 offs 裡每個值，回傳 (最好的時間差, 對上幾球)：對上＝最近的那球在 tol 秒內、結果和球數一樣"""
    import numpy as np
    best = (0.0, -1)
    for off in offs:
        q = tl + off
        i = np.searchsorted(tv, q)
        i0, i1 = np.clip(i - 1, 0, len(tv) - 1), np.clip(i, 0, len(tv) - 1)
        d0, d1 = np.abs(tv[i0] - q), np.abs(tv[i1] - q)
        j = np.where(d1 < d0, i1, i0)
        n = int(np.sum((np.minimum(d0, d1) < tol) & (kv[j] == kl)))
        if n > best[1]:
            best = (float(off), n)
    return best


def drop_video_dups(rows):
    """同一場同時有比賽當下的紀錄（live）和自己直播讀出來的（video_own）→ 只留比賽當下的（不然 HUD、預測算兩次）。
    直播的時間是從影片開始時間推的，會差幾秒（12/8 差 7.6 秒）→ 用每一球的結果＋球數對齊；一半以上對得上才算同一場。
    對上的球：比賽當下沒有的打擊框、揮棒（舊版還沒做）從直播那球補（swing_src='video'）；比賽當下那段時間裡直播的球都不算，
    除了比賽當下漏掉的（v2.0.64：前後的球數證明真的漏了，`live_missed`）→ 留著、標 fill_src='video_miss'。
    12/5～12/10 九場：比賽當下 1,656 球，直播多出來的 63 球裡 24 球是這種（23 球是壞球：桌機放大畫面每秒 5 張，壞球的藍圈只在飛的時候出現）。"""
    import numpy as np
    del LAST_DUPS[:]
    by = {}
    for r in rows:
        by.setdefault((r.get('source'), r.get('game')), []).append(r)
    # 自己的比賽對自己的直播；觀戰當場記的對直播裡觀戰的那幾場（v2.0.81）。兩種不互相對
    pairs = [([(g, rs) for (s, g), rs in by.items() if s == a], [(g, rs) for (s, g), rs in by.items() if s == b])
             for a, b in (('live', 'video_own'), WATCH)]
    if not any(live and vids for live, vids in pairs):
        return rows
    keys = {}
    key = lambda r: keys.setdefault((r.get('result'), str(r.get('balls')), str(r.get('strikes'))), len(keys))
    drop = set()
    for live, (gv, rv) in [(live, v) for live, vids in pairs for v in vids]:
        tv = _times(rv)
        order = [i for i in np.argsort(np.where(np.isnan(tv), np.inf, tv)) if not np.isnan(tv[i])]
        rv, tv = [rv[i] for i in order], tv[order]
        if len(rv) < 10:
            continue
        kv = np.array([key(r) for r in rv])
        for gl, rl in live:
            tl = _times(rl)
            ok = ~np.isnan(tl)
            rl2, tl = [r for r, o in zip(rl, ok) if o], tl[ok]
            o2 = np.argsort(tl, kind='stable')
            rl2, tl = [rl2[i] for i in o2], tl[o2]
            if len(rl2) < 10 or tl.min() > tv.max() + 120 or tl.max() < tv.min() - 120:
                continue
            kl = np.array([key(r) for r in rl2])
            off, n = _align(tl, kl, tv, kv, np.arange(-90.0, 90.0, 0.25), DUP_TOL)
            off, n = _align(tl, kl, tv, kv, np.arange(off - 0.3, off + 0.3, 0.02), 0.5)
            if n < max(10, 0.5 * min(len(rl2), len(rv))):
                continue
            q = tl + off
            seen = set()          # 直播這邊有對到比賽當下某一球的（同一球）
            for r, t in zip(rl2, q):
                tol = DUP_TOL_CONTACT if r.get('result') == 'CONTACT' else DUP_TOL
                near = np.nonzero(np.abs(tv - t) < tol)[0]
                same = [int(j) for j in near if rv[j].get('result') == r.get('result')]
                seen.update(same or [int(j) for j in near])
            for r, t, k in zip(rl2, q, kl):
                j = int(np.argmin(np.abs(tv - t)))
                if abs(tv[j] - t) < DUP_TOL and kv[j] == k:
                    v = rv[j]
                    if any(v.get(c) not in (None, '') and r.get(c) in (None, '') for c in DUP_FILL):
                        for c in DUP_FILL:
                            if r.get(c) in (None, '') and v.get(c) not in (None, ''):
                                r[c] = v[c]
                        r['swing_src'] = 'video'
                    for c in MOVE_FILL:
                        if r.get(c) in (None, '') and v.get(c) not in (None, ''):
                            r[c] = v[c]
            lo, hi = q.min() - 5, q.max() + 5
            keep = 0
            gone = []
            for j, (v, t) in enumerate(zip(rv, tv)):
                if not lo <= t <= hi:
                    continue
                if j not in seen and v.get('result') in ('BALL', 'STRIKE'):
                    i = int(np.searchsorted(q, t))
                    if 0 < i < len(rl2) and live_missed(rl2[i - 1], v, rl2[i]):
                        v['fill_src'] = 'video_miss'
                        keep += 1
                        continue
                gone.append(id(v))
            drop.update(gone)
            LAST_DUPS.append((gl, gv, round(off, 2), n, len(gone), keep))
    return [r for r in rows if id(r) not in drop] if drop else rows


def video_captures():
    return sorted(d for d in glob.glob(os.path.join(paths.DATA, 'video', 'captures', 'bbo_*')) if os.path.isdir(d))


def stats(db_folder=None, include_other=False):
    db_folder = db_folder or paths.DB
    rows = load(db_folder, include_other=include_other, include_watch=True)
    by = {}
    for r in rows:
        s = by.setdefault(r['source'], [set(), 0, set(), set()])
        s[0].add(r.get('game'))
        s[1] += 1
        if r.get('card'):
            s[2].add(r['card'])
        if r.get('pitcher_u'):
            s[3].add(r['pitcher_u'])
    lines = []
    for src, (g, n, cards, players) in sorted(by.items()):
        lines.append(f'{src}：{len(g)} 場、{n} 球、投手卡 {len(cards)} 張、投手玩家 {len(players)} 位')
    _, _, links = _read_files(db_folder)
    spaces = {}
    for (kind, sp, _), k in links.items():
        spaces.setdefault(sp, {'P': 0, 'U': 0, 'self': 0})['self' if k.get('method') == 'self' else kind] += 1
    for sp, d in sorted(spaces.items()):
        lines.append(f'  {sp}：投手卡接上 {d["P"]} 張、玩家接上 {d["U"]} 位、影片裡重複的投手卡合併 {d["self"]} 張')
    for gl, gv, off, n, gone, keep in LAST_DUPS:
        lines.append(f'同一場有比賽當下和直播兩份：{gl}／{gv}（直播晚 {off:.1f} 秒、對上 {n} 球）→ 用比賽當下的，直播的 {gone} 球不算'
                     + (f'、比賽當下漏掉的 {keep} 球從直播補' if keep else ''))
    for g, inn, n in LAST_CASUAL:
        lines.append(f'像講好隨便打的段落（連續被打出去、落點都在同一點）：{g} {inn} {n} 球不算')
    if LAST_XJUNK:
        lines.append(f'看到 ⊗ 補開、沒有字卡的假球（2.0.64／2.0.65，火焰特效、球場上紅色的東西）不算：'
                     f'{sum(n for _, n in LAST_XJUNK)} 球（{len(LAST_XJUNK)} 場）')
    if LAST_STALE:
        lines.append(f'比賽結束後的畫面記成被打出去的假球不算：{sum(n for _, n in LAST_STALE)} 球（{len(LAST_STALE)} 場）')
    if LAST_NOSB:
        lines.append(f'沒有記分板的畫面（打擊練習、開場前的大廳）打出去的球不算：{sum(n for _, n in LAST_NOSB)} 球（{len(LAST_NOSB)} 場）')
    if LAST_ECHO:
        lines.append(f'全壘打之後多記的假球不算：{sum(n for _, n in LAST_ECHO)} 球（{len(LAST_ECHO)} 場）')
    if LAST_CARRY:
        lines.append(f'打席中途換投手、記分板暫時歸零：{sum(n for _, n in LAST_CARRY)} 球改成換人前的球數（{len(LAST_CARRY)} 場）')
    if LAST_SAMEDUP:
        lines.append(f'同一球記了兩筆（同一個球數、隔不到 4 秒、其中一筆是被打出去）只算一筆：拿掉 '
                     f'{sum(n for _, n in LAST_SAMEDUP)} 筆（{len(LAST_SAMEDUP)} 場）')
    ex = excluded(db_folder)
    if ex:
        lines.append('不算的場次：' + '、'.join(f"{k}（{v.get('reason') or '沒寫原因'}）" for k, v in ex.items()))
    return lines


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ('import', 'rebuild', 'link', 'stats', 'exclude', 'include', 'merge-cards'):
        print(__doc__)
        return 1
    cmd, rest = argv[0], argv[1:]
    if cmd == 'import':
        for d in rest:
            ids = import_game(paths.game_dir(d))
            print(f'{d} → {", ".join(ids)}')
            (c, nc), (u, nu), m = link(video_db_folder(paths.game_dir(d)))
            print(f'  投手卡接上 {c}/{nc}、玩家接上 {u}/{nu}、重複的投手卡合併 {m}')
    elif cmd == 'rebuild':
        folders = set()
        for d in video_captures():
            try:
                ids = import_game(d)
                folders.add(video_db_folder(d))
                print(f'{os.path.basename(d)} → {len(ids)} 場')
            except (OSError, ValueError) as e:
                print(f'{os.path.basename(d)}：{e}')
        for f in sorted(folders):
            (c, nc), (u, nu), m = link(f)
            print(f'{f}：投手卡接上 {c}/{nc}、玩家接上 {u}/{nu}、重複的投手卡合併 {m}')
    elif cmd == 'link':
        for f in sorted({video_db_folder(d) for d in video_captures()}):
            (c, nc), (u, nu), m = link(f)
            print(f'{f}：投手卡接上 {c}/{nc}、玩家接上 {u}/{nu}、重複的投手卡合併 {m}')
    elif cmd == 'stats':
        for line in stats(include_other='--other' in rest):
            print(line)
    elif cmd in ('exclude', 'include'):
        reason = ''
        if '--reason' in rest:
            i = rest.index('--reason')
            reason = ' '.join(rest[i + 1:i + 2])
            rest = rest[:i] + rest[i + 2:]
        d = set_excluded(rest, reason, remove=cmd == 'include')
        print(f'不算的場次（{len(d)}）：' + ('、'.join(f"{k}（{v.get('reason') or '沒寫原因'}）" for k, v in d.items()) or '沒有'))
    elif cmd == 'merge-cards':          # v2.0.64：平常比賽資料庫裡同一張卡的不同編號
        p = os.path.join(paths.DB, MERGE_FILE)
        if '--off' in rest or '--on' in rest:
            try:
                d = json.load(open(p, encoding='utf-8'))
            except (OSError, ValueError):
                d = {}
            d['off'] = '--off' in rest
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            print('合併同一張卡：' + ('先不用（紀錄沒改，--on 恢復）' if d['off'] else '用'))
            return 0
        mp = update_card_merge(verbose=True)
        if '--list' in rest:
            meta = {}
            try:
                meta = json.load(open(os.path.join(paths.DB, 'pitchers.json'), encoding='utf-8'))
            except (OSError, ValueError):
                pass
            groups = {}
            for a, b in mp.items():
                groups.setdefault(b, [b]).append(a)
            for dst, g in sorted(groups.items()):
                print(f"  {dst}（{(meta.get(dst) or {}).get('name') or '沒名字'}）← " + '、'.join(g[1:]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
