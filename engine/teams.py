# -*- coding: utf-8 -*-
"""
2v2／3v3 左右兩側的隊伍面板（1v1 沒有）。
  左邊 HOME：1P、2P（3P）；右邊 AWAY：4P、5P（6P）
  - 守備那隊：正在投球的玩家「名字」變黃色
  - 進攻那隊：正在打擊的玩家「1P／2P」標籤變黃色
  - 記分板兩行在 2v2 只寫 Away Team／Home Team，所以要從這裡找 KDBear 在哪一隊
2026-12-03 晚上用筆電 1360x768 的 2v2 截圖重新校正。
"""
import os

import cv2
import numpy as np

from bbo_core import ui_box

NW, NH = 1360, 768
SIDES = {
    'home': {'hdr': (76, 84, 124, 101), 'label': (15, 33), 'name': (34, 160), 'slots': ['1P', '2P', '3P'], 'anchor': 'tl'},
    'away': {'hdr': (1232, 84, 1283, 101), 'label': (1170, 1189), 'name': (1190, 1318), 'slots': ['4P', '5P', '6P'], 'anchor': 'tr'},
}
ROWS = [(111, 128), (134, 151), (157, 174)]
# 注意：遊戲介面是「固定像素大小」，不會跟著解析度放大縮小。
# 這裡是筆電 1360x768 實際的位置（12/3 晚上 2v2 截圖）；之前用的截圖其實是 1920 畫面縮小的，位置不對。
# 其他解析度（例如桌機 1920×1080）：左邊 HOME 貼左上角、右邊 AWAY 貼右上角，原像素裁（2026-12-05；1920 還沒用 2v2 畫面驗證）。

_T = None


def _tpl():
    global _T
    if _T is None:
        z = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'team_templates.npz'))
        _T = {k: z[k].astype(np.float32) for k in z.files}
    return _T


def _crop(frame, box, anchor='tl', ui_scale=1.0):
    """box 是 1360x768 座標；UI 固定像素 → 貼著 anchor 那個角裁，回傳原尺寸（1360 時的大小）的小圖"""
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    if (w, h) == (NW, NH) and ui_scale == 1.0:
        return frame[y1:y2, x1:x2]
    X1, Y1, X2, Y2 = ui_box(box, anchor, w, h, ui_scale)
    c = frame[Y1:Y2, X1:X2]
    if c.size == 0 or c.shape[:2] == (y2 - y1, x2 - x1):
        return c
    return cv2.resize(c, (x2 - x1, y2 - y1), interpolation=cv2.INTER_AREA)


def _bright(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return (hsv[..., 2] > 150).astype(np.float32)


def _is_yellow(img):
    """亮的字整體偏黃（R、G 比 B 高很多）；白字 R≈G≈B。直播壓縮過的畫面也看得出來"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    m = hsv[..., 2] > 150
    if m.sum() < 4:
        return False
    px = img[m].astype(float)
    return float((px[:, 1].mean() + px[:, 2].mean()) / 2 - px[:, 0].mean()) > 45


def _slide(big, t):
    if big.shape[0] < t.shape[0] or big.shape[1] < t.shape[1] or t.std() == 0 or big.std() == 0:
        return 0.0
    return float(cv2.matchTemplate(big, t, cv2.TM_CCOEFF_NORMED).max())


def read_side_panels(frame, ui_scale=1.0):
    """沒有左右面板（1v1）回傳 None；有的話回傳
       {'home': [row...], 'away': [row...], 'me_side': 'home'/'away'/None}
       row = {slot, is_me, name_yellow, label_yellow, name_img}"""
    T = _tpl()
    out = {}
    for side, cfg in SIDES.items():
        x1, y1, x2, y2 = cfg['hdr']
        anc = cfg['anchor']
        hdr = _bright(_crop(frame, (x1 - 4, y1 - 3, x2 + 4, y2 + 3), anc, ui_scale))
        if _slide(hdr, T['hdr_' + side]) < 0.6:
            return None
        rows = []
        for i, (ry1, ry2) in enumerate(ROWS):
            # 名字和「加 3 像素邊」的名字從同一次裁切取：放大畫面（ui_scale≠1）時兩張分開裁、分開縮小會差零點幾像素，
            # 同一個名字跟自己存的樣子只剩 0.8 左右（門檻 0.85）→ 每次都被當成新玩家（12/5 桌機 KDBear 在 2P）。
            # 原尺寸時兩種裁法逐格一樣。
            pad_img = _crop(frame, (cfg['name'][0] - 3, ry1 - 3, cfg['name'][1] + 3, ry2 + 3), anc, ui_scale)
            name = pad_img[3:-3, 3:-3]
            label = _crop(frame, (cfg['label'][0], ry1, cfg['label'][1], ry2), anc, ui_scale)
            nb = _bright(name)
            if nb.sum() < 12:
                continue  # 這一列沒人（2v2 只有兩列）
            pad = _bright(pad_img)
            rows.append({'slot': cfg['slots'][i], 'me_score': _slide(pad, T['me']), 'is_me': False,
                         'name_yellow': bool(_is_yellow(name)), 'label_yellow': bool(_is_yellow(label)),
                         'name_img': name.copy(), 'mask': nb.astype(np.uint8), 'mask_pad': pad.astype(np.uint8)})
        out[side] = rows
    # 自己的名字：筆電無損截圖分數約 1.0；直播壓縮過約 0.4，比別人高一截
    allr = sorted(out['home'] + out['away'], key=lambda r: -r['me_score'])
    if allr and (allr[0]['me_score'] > 0.6 or
                 (allr[0]['me_score'] > 0.35 and allr[0]['me_score'] - (allr[1]['me_score'] if len(allr) > 1 else 0) > 0.12)):
        allr[0]['is_me'] = True
    out['me_side'] = 'home' if any(r['is_me'] for r in out['home']) else \
        ('away' if any(r['is_me'] for r in out['away']) else None)
    return out


def pitching_row(panels, batting):
    """守備那隊裡名字是黃色的那一列（正在投球的玩家）"""
    if not panels or batting not in ('home', 'away'):
        return None
    field = 'home' if batting == 'away' else 'away'
    for r in panels[field]:
        if r['name_yellow']:
            return field, r
    return None


def batting_row(panels, batting):
    if not panels or batting not in ('home', 'away'):
        return None
    for r in panels[batting]:
        if r['label_yellow']:
            return batting, r
    return None


SLOT_RECHECK = 3   # 同一個位置連續這麼多次跟記住的玩家對不上 → 重新認人


class TeamTracker:
    """2v2/3v3：每秒看一次左右面板。記住最近一次的面板，並把每個位置（1P、2P、4P…）認成玩家編號（U0001…）。
    位置→玩家不是永久的：換一場會清掉（reset），比賽中每次也會核對名字，連續對不上就重新認
    （12/4：第二場隊友跟你換了 1P／2P、對手整隊換人，結果全部沿用第一場的玩家）。"""

    def __init__(self, player_db, every=1.0):
        self.db = player_db
        self.every = every
        self.last_read = 0.0
        self.last = None
        self.last_t = 0.0
        self.slot_pid = {}
        self.pending = {}
        self.miss = {}
        self.mode = None   # 'multi' 或 '1v1'
        self.ui_scale = 1.0   # UI 放大倍率（即時遊戲＝1；影片由來源決定）

    def reset(self):
        """新的一場：位置上的人可能換了，也可能換成 1v1"""
        self.slot_pid.clear()
        self.pending.clear()
        self.miss.clear()
        self.mode = None

    def _still_same(self, pid, rd):
        ref = self.db.refs.get(pid)
        if ref is None:
            return False
        mp = rd['mask_pad'].astype(np.float32)
        r = ref.astype(np.float32)
        if mp.shape[0] < r.shape[0] or mp.shape[1] < r.shape[1] or r.std() == 0:
            return True   # 比不了就當沒變
        if float(cv2.matchTemplate(mp, r, cv2.TM_CCOEFF_NORMED).max()) >= 0.85:
            return True
        pid2, _ = self.db.match(rd)   # 特效光點干擾時 match 有後備判斷
        return pid2 == pid

    def update(self, now, frame):
        if now - self.last_read < self.every:
            return self.last
        self.last_read = now
        p = read_side_panels(frame, self.ui_scale)
        if p is None:
            return self.last
        self.mode = 'multi'
        self.last, self.last_t = p, now
        for side in ('home', 'away'):
            for r in p[side]:
                rd = {'mask': r['mask'], 'mask_pad': r['mask_pad'], 'bar': r['name_img'], 'color': [0, 0, 0]}
                slot = r['slot']
                if slot in self.slot_pid:
                    if self._still_same(self.slot_pid[slot], rd):
                        self.miss[slot] = 0
                        continue
                    self.miss[slot] = self.miss.get(slot, 0) + 1
                    if self.miss[slot] < SLOT_RECHECK:
                        continue
                    print(f"[隊伍] {slot} 換人了（原本 {self.slot_pid[slot]}），重新認")
                    self.slot_pid.pop(slot, None)
                    self.miss[slot] = 0
                lst = self.pending.setdefault(r['slot'], [])
                lst.append(rd)
                pid, _ = self.db.identify(lst[-3:])
                if pid:
                    self.slot_pid[r['slot']] = pid
                    self.pending.pop(r['slot'], None)
        return p

    def current(self, now, max_age=4.0):
        return self.last if self.last is not None and now - self.last_t <= max_age else None


def fill_multi(rows):
    """2v2／3v3 賽後補洞：有些球剛好沒看到左右面板（鏡頭切走）。
    - 你是哪一隊：整場多數決
    - 投手卡 → 哪個位置（1P…）投的：同一場同一張卡都是同一個人投
    - 你那隊在打 → 對手投；你那隊在守 → 看那張卡是你還是隊友"""
    from collections import Counter
    multi = [r for r in rows if r.get('mode') == 'multi']
    if not multi:
        return rows
    watching = any(r.get('pitcher_side') == 'watch' for r in multi)      # 觀戰（v2.0.81）：沒有「你們這隊」，只補位置和玩家
    me_side = Counter(r['me_row'] for r in multi if r.get('me_row')).most_common(1)
    me_side = me_side[0][0] if me_side and not watching else None
    my_slot = Counter(r['pitcher_slot'] for r in multi if r.get('pitcher_side') == 'me' and r.get('pitcher_slot')).most_common(1)
    my_slot = my_slot[0][0] if my_slot else None
    card = {}
    for r in multi:
        if r.get('pitcher_id') and r.get('pitcher_slot'):
            card.setdefault(r['pitcher_id'], Counter())[(r['pitcher_slot'], r.get('pitcher_player') or '')] += 1
    for r in multi:
        if me_side and not r.get('me_row'):
            r['me_row'] = me_side
        if not r.get('pitcher_slot') and r.get('pitcher_id'):
            # 先找同一個半局、同一張卡、最近一球看得到的人（2v2 換人時卡可能不換，同一張卡不一定同一個人）
            got = _nearest_same(multi, r)
            if got is None and r['pitcher_id'] in card:
                c = card[r['pitcher_id']]
                top, n = c.most_common(1)[0]
                if n >= 0.9 * sum(c.values()):
                    got = top
            if got:
                r['pitcher_slot'] = got[0]
                if not r.get('pitcher_player'):
                    r['pitcher_player'] = got[1]
        if me_side and r.get('batting') in ('home', 'away'):
            if r['batting'] == me_side:
                r['pitcher_side'] = 'opp'
            elif r.get('pitcher_slot') and my_slot:
                r['pitcher_side'] = 'me' if r['pitcher_slot'] == my_slot else 'mate'
    # 位置 → 玩家：同一場同一個位置都是同一個人（沒認到名字的球補上）
    sp = {}
    for r in multi:
        for a, b in (('pitcher_slot', 'pitcher_player'), ('batter_slot', 'batter_player')):
            if r.get(a) and str(r.get(b, '')).startswith('U'):
                sp.setdefault(r[a], Counter())[r[b]] += 1
    for r in multi:
        for a, b in (('pitcher_slot', 'pitcher_player'), ('batter_slot', 'batter_player')):
            if r.get(a) and not r.get(b) and r[a] in sp:
                top, n = sp[r[a]].most_common(1)[0]
                if n >= 0.9 * sum(sp[r[a]].values()):
                    r[b] = top
    return rows


def _nearest_same(rows, r):
    i = rows.index(r)
    key = (r.get('inning'), r.get('half'), r.get('pitcher_id'))
    for d in range(1, len(rows)):
        for j in (i - d, i + d):
            if 0 <= j < len(rows):
                q = rows[j]
                if (q.get('inning'), q.get('half'), q.get('pitcher_id')) == key and q.get('pitcher_slot'):
                    return q['pitcher_slot'], q.get('pitcher_player') or ''
        if d > 12:
            break
    return None
