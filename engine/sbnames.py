# -*- coding: utf-8 -*-
"""
1v1 記分板上的雙方 ID（上面那行＝客隊、下面那行＝主隊）。
用白字形狀認人（跟投手卡一樣不讀中文），編號 S0001…，存在 db\\players1v1。
2v2／3v3 的記分板只寫 Away Team／Home Team，那時改用 teams.py 看左右兩側的隊伍欄（編號 U0001…）。
同一張投手卡可能被不同玩家用，配球習慣不一樣 → 每一球都記是哪位玩家投的。
"""
import cv2
import numpy as np

from pitcherdb import PAD

SB_W, SB_H = 361, 85
# 名字範圍（361x85 記分板座標）：避開最上面的監控字（y<16）和右邊的隊徽浮水印（x>195）
ROWS = {'away': (88, 22, 195, 42), 'home': (88, 49, 195, 70)}


def _white(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[..., 2] > 200) & (hsv[..., 1] < 60)).astype(np.uint8)


def _clean(m):
    """只留名字的字：拿掉碰到上下邊、太小的雜點"""
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    H = m.shape[0]
    out = np.zeros_like(m)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 2 or (y == 0 and h < 4) or (y + h >= H and h < 4):
            continue
        out[lab == i] = 1
    return out


def read_names(sb_img):
    """sb_img：記分板截圖（任何大小，會縮成 361x85）。回傳 {'away': reading, 'home': reading}；
    reading 跟 pitcherdb.read_panel 同格式，可以直接丟進 PitcherDB。字太少（沒名字）的那行是 None。"""
    im = sb_img
    if im.shape[1] != SB_W or im.shape[0] != SB_H:
        im = cv2.resize(im, (SB_W, SB_H), interpolation=cv2.INTER_AREA)
    out = {}
    for side, (x1, y1, x2, y2) in ROWS.items():
        m = _clean(_white(im[y1:y2, x1:x2]))
        if m.sum() < 25:
            out[side] = None
            continue
        big = _clean(_white(im[max(0, y1 - PAD):y2 + PAD, max(0, x1 - PAD):x2 + PAD]))
        out[side] = {'mask': m, 'mask_pad': big, 'bar': im[y1 - 2:y2 + 2, x1 - 4:x2].copy(), 'color': [0, 0, 0]}
    return out


class NameTracker:
    """1v1：每 2 秒看一次記分板的雙方 ID，認成玩家編號。換對手（下一場）會自己重新認。"""

    def __init__(self, player_db, every=2.0):
        self.db = player_db
        self.every = every
        self.last = 0.0
        self.pid = {'away': None, 'home': None}
        self.pending = {'away': [], 'home': []}
        self.miss = {'away': 0, 'home': 0}
        self.team_label = False   # 看到 Away Team／Home Team → 這是 2v2／3v3

    def update(self, now, sb_img, sb_state):
        if now - self.last < self.every or not sb_state or not sb_state.get('visible') or sb_state.get('compact'):
            return
        self.last = now
        rd = read_names(sb_img)
        for side in ('away', 'home'):
            r = rd.get(side)
            if r is None:
                continue
            pid, s = self.db.match(r)
            if pid and s >= 0.85 and self.db.meta.get(pid, {}).get('team_label'):
                self.pid[side] = None          # 2v2／3v3 記分板上的「Away Team／Home Team」不是玩家
                self.team_label = True
                continue
            if self.pid[side] and pid == self.pid[side] and s >= 0.85:
                self.miss[side] = 0
                continue
            if self.pid[side]:
                self.miss[side] += 1
                if self.miss[side] < 3:      # 偶爾被特效擋到，不要馬上換人
                    continue
                self.pid[side] = None
            if s >= 0.85:
                self.pid[side], self.miss[side], self.pending[side] = pid, 0, []
                continue
            lst = self.pending[side]
            lst.append(r)
            del lst[:-4]
            if len(lst) >= 2:
                p, _ = self.db.identify(lst)
                if p and not self.db.meta.get(p, {}).get('team_label'):
                    self.pid[side], self.miss[side], self.pending[side] = p, 0, []
