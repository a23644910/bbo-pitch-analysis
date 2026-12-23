# -*- coding: utf-8 -*-
"""對手檔案（P3-3 第一版：對手怎麼投）。

比賽當下記的球（all_pitches.csv）＋自己直播讀出來的球（SQLite，source=video_own）合在一起，
用接好的編號（store.load：影片的投手卡／玩家 → 平常比賽的編號）分到每個對手（玩家 U／S）和每張投手卡（P）。
別人的影片（video_other）不算。觀戰的球（v2.0.81）要 include_watch 才給：只給對手檔案看，不拿去預測、建議框。

- load()：所有的球（每一球有 card、pitcher_u、batter_u＝接好的編號；影片裡接不上的是「space:編號」）。
- VideoMatcher：比賽中遇到的投手卡／玩家，在這台電腦的影片資料庫裡還沒接上的，當下比一次名字條
  （投手卡用 store.same_card：卡色、名字條、天氣圖示、年份；玩家用認人那套比法），對上就把直播裡的球也算進來。
  只在有影片資料庫的電腦（桌機）有用；接上的結果下次 store.link 也會寫進資料庫。
- profile()：一個對手的摘要（遇過幾場、幾球、常用的卡、招牌球、第一球、兩好球後）。
- relink()：這台電腦的影片資料庫重新接一次編號（比賽結束後做：比賽中新建的投手卡／玩家，下次開就接得上）。
"""
import csv
import glob
import os
from collections import Counter

import paths

MIN_MIX = 5          # 有球種的球少於這個數就不算比例（只寫幾球）


def load(db_folder=None, include_watch=False):
    """所有的球（比賽當下＋自己的直播；include_watch 再加觀戰的）。SQLite 讀不到就只讀 all_pitches.csv"""
    db_folder = db_folder or paths.DB
    try:
        import store
        return store.load(db_folder, include_other=False, include_watch=include_watch)
    except Exception as e:      # 資料庫壞掉不能讓 HUD 開不起來
        print(f'[對手檔案] 讀直播資料失敗，只用比賽當下的紀錄：{e}')
    rows = []
    p = os.path.join(db_folder, 'all_pitches.csv')
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if r.get('trigger') == 'x' and r.get('result') not in ('BALL', 'STRIKE'):
                    continue     # 2.0.64／2.0.65 ⊗ 補開、沒有字卡的假球（store.x_junk）
                r.update(source=r.get('source') or 'live', space='main', card=r.get('pitcher_id') or '',
                         pitcher_u=r.get('pitcher_player') or '', batter_u=r.get('batter_player') or '')
                rows.append(r)
    try:
        import labels
        labels.apply_rows(rows, db_folder)
    except Exception:
        pass
    return rows


def video_folders():
    """這台電腦上的影片資料庫（自己的直播）→ {space: 資料夾}"""
    import store
    out = {}
    for f in sorted(glob.glob(os.path.join(paths.DATA, 'video', 'db_own'))):
        if os.path.exists(os.path.join(f, 'space.json')):
            out[store.space_of(f)] = f
    return out


def relink(main_folder=None):
    """影片資料庫重新接編號（比賽當下的資料庫有新的卡、新的人之後）。回傳接上的投手卡＋玩家數"""
    import store
    n = 0
    for f in video_folders().values():
        (c, _), (u, _), _ = store.link(f, main_folder)
        n += c + u
    return n


class VideoMatcher:
    """比賽中遇到、還沒接到影片資料的投手卡／玩家 → 影片資料庫裡同一張卡／同一個人（space:編號）"""

    def __init__(self, main_folder, rows):
        self.main = main_folder
        self.folders = video_folders()
        self.free = {'P': {}, 'U': {}}         # space → 還沒接上的影片編號（rows 裡用到的）
        for r in rows:
            sp = r.get('space')
            if sp not in self.folders:
                continue
            for kind, key in (('P', 'card'), ('U', 'pitcher_u'), ('U', 'batter_u')):
                v = r.get(key) or ''
                if v.startswith(sp + ':'):
                    self.free[kind].setdefault(sp, set()).add(v.split(':', 1)[1])
        self._cards = {}                       # space → {編號: (mask, gray, icon)}
        self._players = {}                     # space → PitcherDB（只留還沒接上的）

    def __bool__(self):
        return bool(self.folders)

    @staticmethod
    def _card_feat(path):
        import store
        bar = store._read_bar(path)
        if bar is None:
            return None
        m, g, i = store.bar_mask(bar), store.bar_gray(bar), store.bar_icon(bar)
        return (m, g, i) if m is not None and i is not None else None

    def card(self, pid):
        """比賽當下的投手卡編號 → 影片裡同一張卡（還沒接上的）的 space:編號 清單"""
        import store
        a = self._card_feat(os.path.join(self.main, 'pitchers', f'{pid}_bar.png'))
        if a is None:
            return []
        out = []
        for sp, ids in self.free['P'].items():
            if sp not in self._cards:
                feats = {}
                for vid in ids:
                    f = self._card_feat(os.path.join(self.folders[sp], 'pitchers', f'{vid}_bar.png'))
                    if f is not None:
                        feats[vid] = f
                self._cards[sp] = feats
            out += [f'{sp}:{vid}' for vid, b in self._cards[sp].items() if store.same_card(a, b)]
        return out

    def player(self, uid):
        """比賽當下的玩家編號（2v2 的 U）→ 影片裡同一個人（還沒接上的）的 space:編號 清單"""
        import cv2
        import numpy as np
        import pitcherdb as P
        if not uid or not uid.startswith('U'):
            return []
        p = os.path.join(self.main, 'players', 'pitchers', f'{uid}_mask.png')
        try:
            m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
        except (OSError, ValueError):
            return []
        if m is None:
            return []
        m = (m > 127).astype(np.uint8)
        out = []
        for sp, ids in self.free['U'].items():
            if sp not in self._players:
                db = P.PitcherDB(os.path.join(self.folders[sp], 'players'), prefix='U')
                db.refs = {k: v for k, v in db.refs.items() if k in ids}
                db.alts = {k: v for k, v in db.alts.items() if k in ids}
                self._players[sp] = db
            db = self._players[sp]
            if not db.refs:
                continue
            vid, s = db.match({'mask': m, 'mask_pad': np.pad(m, 3), 'bar': None, 'color': [0, 0, 0]})
            if vid and s >= db.match_th:
                out.append(f'{sp}:{vid}')
        return out


def _date(gid):
    """場次編號 bbo_20261208_211531_2 → 12/08"""
    parts = (gid or '').split('_')
    if len(parts) >= 2 and len(parts[1]) == 8 and parts[1].isdigit():
        return f'{parts[1][4:6]}/{parts[1][6:8]}'
    return ''


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _in_zone(r):
    """好球帶內（擦邊算內；知道左右打就用那一邊的白框，report.zone_uv）；沒有可靠落點回傳 None"""
    from report import outside
    o = outside(r)
    return None if o is None else not o


def _mix(rows, top=3):
    c = Counter(r['pitch'] for r in rows if r.get('pitch'))
    n = sum(c.values())
    return n, [[k, round(v * 100 / n)] for k, v in c.most_common(top)] if n else []


def _zone_pct(rows):
    z = [x for x in (_in_zone(r) for r in rows) if x is not None]
    return (round(sum(z) * 100 / len(z)) if z else None), len(z)


# 打擊框（P3-2）：被打出去那一刻看到的框。框的中心只會在白框的 0.4／0.5／0.6（3×3 九個位置，大多在四個角），
# 框比好球帶大一點（白色約 1.24 倍、大框 1.35 倍；黃色＝縮框，比較小約 1.1 倍），所以框的位置＝他的甜蜜點偏哪邊。
BOX_COLS = ('左', '中', '右')
BOX_ROWS = ('上', '中', '下')


def box_cell(r):
    """一球的框中心 → (欄 0～2, 列 0～2)；沒有框回傳 None"""
    try:
        cu, cv = float(r.get('box_cu')), float(r.get('box_cv'))
    except (TypeError, ValueError):
        return None
    return (0 if cu < 0.45 else 2 if cu > 0.55 else 1), (0 if cv < 0.45 else 2 if cv > 0.55 else 1)


def cell_name(c, rr):
    """畫面上九格的名字：左上、中上、右上、左中、正中、右中、左下、中下、右下（使用者 12/10：不講內外角）"""
    if c == 1 and rr == 1:
        return '正中'
    return BOX_COLS[c] + BOX_ROWS[rr]


def box_profile(rows):
    """一個打者被打出去時的框 → {'n', 'grid': 3×3 次數, 'top': [[位置, %]…], 'small': 縮框（黃色的角）幾次, 'avoid': 建議投的角}"""
    cells = [(box_cell(r), r) for r in rows]
    cells = [(c, r) for c, r in cells if c]
    out = {'n': len(cells), 'grid': [[0] * 3 for _ in range(3)], 'top': [], 'small': 0, 'avoid': ''}
    if not cells:
        return out
    cnt = Counter(c for c, _ in cells)
    for (c, rr), k in cnt.items():
        out['grid'][rr][c] = k
    out['top'] = [[cell_name(c, rr), round(k * 100 / len(cells))] for (c, rr), k in cnt.most_common(3)]
    out['small'] = sum(1 for _, r in cells if r.get('box_color') == 'yellow')
    (c, rr), _ = cnt.most_common(1)[0]
    # 離他最常放的框中心最遠的角（框打不好的地方）
    out['avoid'] = cell_name(2 - c if c != 1 else 0, 2 - rr if rr != 1 else 2)
    return out


def eye_profile(rows):
    """一個打者的選球（揮棒偵測 P3-1）：沒打出去的球裡，好球帶外（明顯的）揮了幾 %＝追打、好球帶內沒揮幾 %＝看著進。
    打出去的球不算（落點不準）。回傳 {'chase', 'chase_n', 'take', 'take_n'}（% 或 None）"""
    from report import CHASE_MARGIN, outside
    from batbox import swing_of      # 比賽當下的用比較嚴的門檻重新判斷（batbox.SWING_YES_LIVE）
    sw = [(r, swing_of(r)) for r in rows if r.get('result') in ('STRIKE', 'BALL')]
    sw = [(r, s) for r, s in sw if s in ('0', '1')]
    ch = [s for r, s in sw if outside(r, CHASE_MARGIN)]
    tk = [s for r, s in sw if outside(r) is False]
    pct = lambda ss, v: round(sum(1 for s in ss if s == v) * 100 / len(ss)) if ss else None
    return {'chase': pct(ch, '1'), 'chase_n': len(ch), 'take': pct(tk, '0'), 'take_n': len(tk)}


def profile(rows, card_info=None):
    """一個對手（他投的每一球；這場的球 game='now'）→ 摘要：以前遇過幾場、幾球（直播幾球）、上次哪天，
    常用的卡（含這場）、招牌球、第一球、兩好球後（球種比例＋好球帶內／外）。card_info(card) → {'bar': 圖網址, …}"""
    rows = [r for r in rows if r.get('result') in ('STRIKE', 'BALL', 'CONTACT')]
    prev = [r for r in rows if r.get('game') != 'now']        # game='now'：這場（還沒放進資料庫）
    games = sorted({r.get('game') or '' for r in prev} - {''})
    n_watch = sum(1 for r in prev if r.get('pitcher_side') == 'watch')      # n 球裡觀戰看到的（v2.0.81）
    n_video = sum(1 for r in prev if str(r.get('source', '')) == 'video_own')
    out = {'games': len(games), 'n': len(prev), 'n_now': len(rows) - len(prev), 'n_video': n_video, 'n_watch': n_watch,
           'last': max((_date(g) for g in games), default=''), 'cards': [], 'mix': [], 'first': None, 'two': None}
    cards = Counter(r.get('card') or r.get('pitcher_id') for r in rows if r.get('card') or r.get('pitcher_id'))
    for c, n in cards.most_common(3):
        d = {'c': c, 'n': n}
        d.update((card_info or (lambda _: {}))(c) or {})
        out['cards'].append(d)
    n, mix = _mix(rows)
    out['mix'], out['mix_n'] = mix, n
    first = [r for r in rows if str(r.get('balls')) == '0' and str(r.get('strikes')) == '0']
    two = [r for r in rows if str(r.get('strikes')) == '2']
    for key, rs in (('first', first), ('two', two)):
        n, mix = _mix(rs, 2)
        zp, zn = _zone_pct(rs)
        if n or zn:
            out[key] = {'n': n, 'mix': mix if n >= MIN_MIX else [], 'zone': zp if zn >= MIN_MIX else None, 'zn': zn}
    zp, zn = _zone_pct(rows)
    out['zone'] = zp if zn >= MIN_MIX else None
    out['move'] = move_of(rows, [k for k, _ in out['mix']])
    return out


def move_of(rows, pitches, top=2):
    """這個對手的球種最後轉多少（他所有卡的這個球種合起來，≥3 球才說；球速慢～快）→ [[球種, '往左轉 2.8～5.1 格'], …]（v2.0.43）"""
    import movement
    prof = movement.Profile(rows)
    cards = sorted({movement._card(r) for r in rows if movement._card(r)})
    out = []
    for p in pitches:
        t = prof.text(cards, p, short=True)
        if t:
            out.append([p, t])
        if len(out) >= top:
            break
    return out
