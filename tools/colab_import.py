# -*- coding: utf-8 -*-
"""把 Colab 讀完的直播放進資料庫（P1-11）。colab_batch.py 讀完的包在 影片素材\\colab。

    python tools/colab_import.py [--packs 影片素材\\colab] [--fix 修正.json] [--dry]

寫成 db\\store\\bbo_colab.sqlite 一個檔：先在暫存資料夾整個做好、檢查過，才換上去。
- **別的檔只讀**。同一場有兩份時 store.load 用最後放的那份 → 新讀的蓋過以前讀的；刪掉 bbo_colab.sqlite 就換回以前讀的。
- 每一部在 Colab 都是從空的投手卡資料庫開始讀，編號跟電腦上的不一樣 → 找以前讀的同一球（時間、結果一樣），編號換成以前的：
  接好的編號（links）、正名、對手檔案照用。以前讀的也把同名不同年份的卡分得比較開；1v1 的玩家則是新讀的比較乾淨（以前會拆成好幾個）。
- 看圖改過的球種、球速（--fix）：原本讀的留在 pitch_read、speed_read。修正表一起存在檔案裡（info 的 fix），下次不給 --fix 就用同一份。
  格式：{"bbo_20261206_220809": {"name": {"新球種1": "蝴蝶球"}, "pitch": {"140": "CK滑球"}, "speed": {"86": 145.0}}}（數字是 idx）
- 投手卡的天氣（pit_wx）改看名字條右邊的圖示（bar_weather）：直播裡 TAB 的圖示糊掉了，雪一半讀成陰。
- 新讀的空白、以前讀的有（TAB 的左右投、體力…）→ 不補：新版覺得不可靠才留空的（以前的左右投跟比賽當下比，11 張只對 8 張）。
以前沒讀過的直播對不到編號 → 跳過（先在電腦上讀一次）；球數比以前少很多 → 跳過（讀壞了）。
"""
import argparse
import collections
import csv
import glob
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import paths  # noqa: E402
import store  # noqa: E402

NAME = 'colab'
TOL = 1.5            # 同一球：兩次讀的時間差不到幾秒（9 部的中位數 0.03 秒）
MAIN_SHARE = 0.85    # 同一位投手在同半局的同一張新卡，以前的編號這麼多都一樣 → 其他幾球是讀錯；不然就是兩張同名的卡，照每一球
MIN_PITCHES = 0.97   # 新的球數不到以前的這麼多 → 不換


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return float('nan')


# ---------------------------------------------------------------
# 包
# ---------------------------------------------------------------
def packs_in(folder):
    """每一部最新版、整包都在的 → [(資料夾, [part…])]；還沒同步完、場次時間是猜的不用（印出來）"""
    best = {}
    for d in sorted(glob.glob(os.path.join(folder, '*', '完成.json'))):
        d = os.path.dirname(d)
        with open(os.path.join(d, '完成.json'), encoding='utf-8') as f:
            done = json.load(f)
        parts = sorted(glob.glob(os.path.join(d, 'part*.zip')))
        why = ('還沒同步完' if len(parts) != done.get('parts') else '場次時間是猜的' if not done.get('has_info') else '')
        if why:
            print(f"[跳過] {done.get('game')}：{why}")
            continue
        vid, _, ver = os.path.basename(d).rpartition('_')
        key = [int(x) for x in re.findall(r'\d+', ver)]
        if vid not in best or key > best[vid][0]:
            best[vid] = (key, d, parts)
    return [(d, parts) for _, d, parts in best.values()]


def unpack(parts, dst):
    """→ (場次資料夾, 投手卡資料庫)"""
    for p in parts:
        with zipfile.ZipFile(p) as z:
            z.extractall(dst)
    return glob.glob(os.path.join(dst, 'bbo_*'))[0], os.path.join(dst, 'db_own')


# ---------------------------------------------------------------
# 以前讀的
# ---------------------------------------------------------------
def old_reading(db_folder, base):
    """別的檔裡同一個直播 → (每一球, 編號空間)；沒有 → ([], '')。同一場有好幾份就用最後放的"""
    best = {}
    like = base.replace('_', '\\_') + '\\_%'
    for p in glob.glob(os.path.join(store.store_dir(db_folder), 'bbo_*.sqlite')):
        if os.path.basename(p) == f'bbo_{NAME}.sqlite':
            continue
        con = sqlite3.connect(f'file:{p}?mode=ro', uri=True, timeout=30)
        try:
            for gid, sp, at in con.execute("SELECT game_id, space, imported_at FROM games WHERE game_id = ? OR game_id LIKE ? ESCAPE '\\'",
                                           (base, like)).fetchall():
                if gid not in best or at > best[gid][0]:
                    best[gid] = (at, sp, [json.loads(d) for d, in con.execute('SELECT data FROM pitches WHERE game_id = ?', (gid,))])
        finally:
            con.close()
    spaces = {sp for _, sp, _ in best.values()}
    if len(spaces) != 1:
        return [], ''
    return sorted((r for _, _, rs in best.values() for r in rs), key=lambda r: _num(r['unix_time'])), spaces.pop()


def same_pitch(new, old):
    """新讀的每一球 → 以前讀的同一球（沒有就 None）"""
    import numpy as np
    t = np.array([_num(r['unix_time']) for r in old])
    out = []
    for r in new:
        j = int(np.argmin(np.abs(t - _num(r['unix_time']))))
        out.append(old[j] if abs(t[j] - _num(r['unix_time'])) <= TOL and old[j]['result'] == r['result'] else None)
    return out


def linker(db_folder, space):
    """(kind, 以前讀的編號) → 接好的編號（同一張卡、同一個人的好幾個編號會變成同一個）"""
    _, _, links = store._read_files(db_folder)
    merge = store.card_merge(db_folder)

    def canon(kind, v):
        k = links.get((kind, space, v))
        k = k['dst'] if k else f'{space}:{v}'
        return merge.get(k, k) if kind == 'P' else k
    return canon


# ---------------------------------------------------------------
# 換編號、改錯
# ---------------------------------------------------------------
def _top(votes, canon, kind):
    """以前的編號得票 → (最多的那個, 幾票)；接到同一張卡、同一個人的編號一起算"""
    by = collections.defaultdict(collections.Counter)
    for v, n in votes.items():
        by[canon(kind, v)][v] += n
    c = max(by.values(), key=lambda c: sum(c.values()))
    return c.most_common(1)[0][0], sum(c.values())


def give_ids(rows, mate, canon):
    """投手卡、玩家的編號換成以前讀的（以前沒有的留空）。→ 換完是空的有幾球 {欄位: 球數}"""
    who = collections.defaultdict(collections.Counter)
    groups = collections.defaultdict(list)
    for i, (r, o) in enumerate(zip(rows, mate)):
        for k in ('pitcher_player', 'batter_player'):
            if o and r.get(k) and o.get(k):
                who[r[k]][o[k]] += 1
        groups[(r.get('pitcher_id'), r.get('pitcher_player'), r.get('game_no'), r.get('half'))].append(i)
    who = {k: _top(c, canon, 'U')[0] for k, c in who.items()}
    for (pid, *_), idx in groups.items():
        c = collections.Counter(mate[i]['pitcher_id'] for i in idx if mate[i] and mate[i].get('pitcher_id'))
        best, n = _top(c, canon, 'P') if c else ('', 0)
        for i in idx:
            own = (mate[i] or {}).get('pitcher_id') or ''
            rows[i]['pitcher_id'] = own if own and n < MAIN_SHARE * sum(c.values()) or not pid else best
    lost, known = collections.Counter(), set(who.values())
    for r, o in zip(rows, mate):
        for k in ('pitcher_player', 'batter_player'):
            v, was = r.get(k), (o or {}).get(k)
            r[k] = who.get(v, '') or (was if was in known else '')      # 這次沒讀到的用以前的
            lost[k] += bool(v and not r[k])
        lost['pitcher_id'] += not r['pitcher_id']
    return +lost


def correct(rows, fix):
    """看圖改過的球種、球速；還沒有名字的「新球種N」留空（編號是這一部自己的，留著會跟以前的撞名）。→ (改幾球, 沒有名字的幾球)"""
    n = none = 0
    for r in rows:
        p = r.get('pitch') or ''
        to = fix.get('pitch', {}).get(r['idx']) or fix.get('name', {}).get(p) or ('' if p.startswith('新球種') else p)
        if to != p:
            r['pitch_read'], r['pitch'] = p, to
            n += bool(to)
            none += not to
        v = fix.get('speed', {}).get(r['idx'])
        if v is not None and str(v) != r.get('speed'):
            r['speed_read'], r['speed'] = r.get('speed') or '', str(v)
            n += 1
    return n, none


def bar_weather(bar):
    """名字條最右邊的圖示 → 晴（紅太陽）／陰（灰雲）／雪（淺藍雪花）／雨（深藍雨傘）；看不出來、別的圖示 ''。
    雪、雨用顏色分：綠色在紅、藍中間的哪裡（雪花 0.36～0.66、雨傘 -0.35～0.07），名字條反光變淡也一樣。
    12/27 看圖對過 356 張名字條（9 部直播 312 張、比賽當下和以前的直播 44 張）全對，裡面 3 張綠色圓形的圖示 → ''"""
    import numpy as np
    import pitcherdb as P
    x0, x1 = P.NAME_BOX[2] - P.BAR_BOX[0] + 1, P.BAR_BOX[2] - P.BAR_BOX[0] - 1
    h = P.BAR_BOX[3] - P.BAR_BOX[1]
    if bar is None or bar.shape[0] < h or bar.shape[1] < x1:
        return ''
    icon = bar[1:h - 1, x0:x1].astype(int)
    hh, ww = icon.shape[:2]
    yy, xx = np.mgrid[:hh, :ww]
    b, g, r = icon[np.hypot(yy - (hh - 1) / 2, xx - (ww - 1) / 2) < min(hh, ww) * 0.36].T      # 白色圓圈裡面的符號
    blue = b - r > 40
    red, gray = (r - b > 40).mean(), ((abs(b - r) <= 30) & (g < 210)).mean()
    if (g - np.maximum(r, b) > 30).mean() >= 0.2:
        return ''
    if blue.mean() >= 0.2:
        return '雨' if np.median((g - r)[blue] / (b - r)[blue]) < 0.2 else '雪'
    if red >= 0.27 and blue.mean() <= 0.1:
        return '晴'
    return '陰' if gray >= 0.24 and red <= 0.2 else ''


# ---------------------------------------------------------------
# 做成一個檔
# ---------------------------------------------------------------
def read_fix(path, dst):
    """--fix 給的；沒給就用上次存在 bbo_colab.sqlite 裡的"""
    if path:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    if os.path.isfile(dst):
        con = sqlite3.connect(f'file:{dst}?mode=ro', uri=True)
        try:
            r = con.execute("SELECT value FROM info WHERE key = 'fix'").fetchone()
            return json.loads(r[0]) if r else {}
        finally:
            con.close()
    return {}


def build(packs, db_folder, fix, work):
    """→ (做好的檔, 報告的每一行)；沒有可以放的 → ('', …)"""
    games, lines, wx = [], [], collections.defaultdict(collections.Counter)
    for k, (folder, parts) in enumerate(packs):
        game_dir, db_own = unpack(parts, os.path.join(work, f'p{k}'))
        base = os.path.basename(game_dir)
        with open(os.path.join(game_dir, 'pitches.csv'), encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        old, space = old_reading(db_folder, base)
        if not old or len(rows) < MIN_PITCHES * len(old):
            lines.append(f"{base}：跳過（{'以前沒讀過，對不到編號' if not old else f'只有 {len(rows)} 球，以前 {len(old)} 球'}）")
            continue
        mate, canon = same_pitch(rows, old), linker(db_folder, space)
        cards = [r.get('pitcher_id') for r in rows]
        lost = give_ids(rows, mate, canon)
        n, none = correct(rows, fix.get(base, {}))
        mine = collections.defaultdict(collections.Counter)         # 這一部的卡 → 以前的哪張卡（同名的兩張讀成一張：圖是最多的那張）
        for c, r in zip(cards, rows):
            r['_card'] = canon('P', r['pitcher_id']) if r['pitcher_id'] else ''
            mine[c][r['_card']] += 1
        for c, v in mine.items():
            w = bar_weather(store._read_bar(os.path.join(db_own, 'pitchers', f'{c}_bar.png'))) if c else ''
            if w:
                wx[v.most_common(1)[0][0]][w] += 1
        games.append((folder, game_dir, space, rows))
        lines.append(f"{base}：{len(rows)} 球（以前 {len(old)}），{sum(m is not None for m in mate)} 球對到以前的同一球；看圖改 {n} 個"
                     + (f'；球種沒有名字 {none} 球' if none else '') + ''.join(f'；{k} 空的 {v} 球' for k, v in lost.items()))
    if not games:
        return '', lines
    db = os.path.join(work, 'db')
    computer, store.computer = store.computer, lambda: NAME         # 檔名、games.computer 都用 colab
    try:
        for folder, game_dir, space, rows in games:
            for r in rows:
                w = wx.get(r.pop('_card'))
                r['pit_wx'] = max(w, key=w.get) if w and len(w) == 1 else ''
            sp = os.path.join(work, space)                          # import_game 從 meta 的 db_folder 讀編號空間
            os.makedirs(sp, exist_ok=True)
            with open(os.path.join(sp, 'space.json'), 'w', encoding='utf-8') as f:
                json.dump({'space': space}, f)
            meta = dict(store._meta(game_dir), db_folder=sp)
            with open(os.path.join(game_dir, 'meta.json'), 'w', encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False)
            cols = list(dict.fromkeys(k for r in rows for k in r))
            with open(os.path.join(game_dir, 'pitches.csv'), 'w', encoding='utf-8-sig', newline='') as f:
                w = csv.DictWriter(f, cols, restval='')
                w.writeheader()
                w.writerows(rows)
            ids = store.import_game(game_dir, db_folder=db)
            con = store.connect(db)
            with con:
                con.executemany('UPDATE games SET folder = ? WHERE game_id = ?', [(f'colab/{os.path.basename(folder)}', g) for g in ids])
            con.close()
        con = store.connect(db)
        with con:
            con.execute("INSERT OR REPLACE INTO info VALUES ('fix', ?)", (json.dumps(fix, ensure_ascii=False),))
            con.execute("INSERT OR REPLACE INTO info VALUES ('report', ?)", ('\n'.join(lines),))
        ok = con.execute('PRAGMA integrity_check').fetchone()[0]
        con.execute('VACUUM')
        con.close()
        if ok != 'ok':
            raise RuntimeError(f'做出來的檔壞了：{ok}')
        return store.store_path(db), lines
    finally:
        store.computer = computer


def totals(db_folder):
    """{場次: (球數, 沒有球種名字的, 沒接上投手卡的)}：影片的場次，換之前、之後各看一次"""
    out = collections.defaultdict(lambda: [0, 0, 0])
    for r in store.load(db_folder, include_live=False, include_excluded=True, include_watch=True):
        o = out[r['game']]
        o[0] += 1
        o[1] += r.get('result') in ('BALL', 'STRIKE') and (not r.get('pitch') or r['pitch'].startswith('新球種'))
        o[2] += not r['card'] or ':' in r['card']
    return {k: tuple(v) for k, v in out.items()}


def main(argv=None):
    p = argparse.ArgumentParser(description='把 Colab 讀完的直播放進資料庫')
    p.add_argument('--packs', default=os.path.join(os.path.dirname(paths.DB), '影片素材', 'colab'))
    p.add_argument('--db', default=paths.DB, help='資料庫資料夾（預設＝平常比賽的）')
    p.add_argument('--fix', default='', help='看圖改過的球種、球速（json）；不給就用上次的')
    p.add_argument('--dry', action='store_true', help='只做到檢查，不換上去')
    args = p.parse_args(argv)
    dst = os.path.join(store.store_dir(args.db), f'bbo_{NAME}.sqlite')
    work = tempfile.mkdtemp(prefix='bbo_colab_import_')
    try:
        made, lines = build(packs_in(args.packs), args.db, read_fix(args.fix, dst), work)
        print('\n'.join(lines) or f'[停] {args.packs} 裡沒有讀完的包')
        if not made:
            return 1
        # 照放進去之後的樣子看一次：別的檔＋新的這個
        trial = os.path.join(work, 'trial')
        shutil.copytree(args.db, trial, ignore=lambda d, names: [n for n in names if n.startswith('_') or n.endswith(('.png', '.jpg', '.npz'))])
        before = totals(trial)
        shutil.copyfile(made, os.path.join(store.store_dir(trial), f'bbo_{NAME}.sqlite'))
        after = totals(trial)
        if sorted(before) != sorted(after):
            print(f'[停] 場次變了：少了 {sorted(set(before) - set(after))}、多了 {sorted(set(after) - set(before))}，沒有放進去')
            return 1
        a, b = ([sum(v[i] for v in t.values()) for i in range(3)] for t in (before, after))
        print(f'影片的場次 {len(after)} 場：{a[0]} → {b[0]} 球；沒有球種名字 {a[1]} → {b[1]}；投手卡沒接上平常比賽的 {a[2]} → {b[2]}')
        if args.dry:
            print('（--dry：沒有放進去）')
            return 0
        shutil.copyfile(made, dst + '.tmp')
        os.replace(dst + '.tmp', dst)
        print(f'放好了：{dst}（{time.strftime("%m/%d %H:%M")}）。要換回以前讀的：把這個檔刪掉。')
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
