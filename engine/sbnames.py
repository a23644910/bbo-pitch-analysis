# -*- coding: utf-8 -*-
"""
1v1 記分板上的雙方 ID（上面那行＝客隊、下面那行＝主隊）。
用白字形狀認人（跟投手卡一樣不讀中文），編號 S0001…，存在 db\\players1v1。
2v2／3v3 的記分板只寫 Away Team／Home Team，那時改用 teams.py 看左右兩側的隊伍欄（編號 U0001…）。
同一張投手卡可能被不同玩家用，配球習慣不一樣 → 每一球都記是哪位玩家投的。
"""
import os

import cv2
import numpy as np

from pitcherdb import PAD

SB_W, SB_H = 361, 85
# 名字範圍（361x85 記分板座標）：避開最上面的監控字（y<16）和右邊的隊徽浮水印（x>195）
ROWS = {'away': (88, 22, 195, 42), 'home': (88, 49, 195, 70)}
# 字：白字蓋住這一格多少（0＝底色、1＝全白）。2.0.30 以前用「很白、不帶顏色」（V>200、S<60），
# 打擊那一方的名字底色會變藍，桌機放大的糊畫面上藍底的字被吃掉一大半 → 同一個人打擊、投球時字形不一樣，
# 被拆成兩個編號（12/10 KDBear：S0009 打擊、S0011 投球）。用 12/3～12/10 的名字條試：
# 同一人藍底 vs 黑底 0.76 → 0.99；清楚 vs 糊（兩邊模糊 σ1）≥0.95；不同人一般比法最高 0.54
TEXT_ALPHA = 0.4


def _text(img, bg=None):
    """名字的字：每個顏色通道都算「從底色往白色走了多少」，取最小的。
    白字三個通道一起變亮；藍底、黑底都一樣算；黃、藍這種有顏色的亮點（隊徽）不算。bg：底色（BGR），不給就用這塊的中位數"""
    f = img.astype(np.float32)
    if bg is None:
        bg = np.median(f.reshape(-1, 3), 0)
    a = ((f - bg) / np.maximum(255.0 - bg, 1.0)).min(2)
    return (a > TEXT_ALPHA).astype(np.uint8)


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
        row = im[y1:y2, x1:x2]
        bg = np.median(row.reshape(-1, 3).astype(np.float32), 0)
        m = _clean(_text(row, bg))
        if m.sum() < 25:
            out[side] = None
            continue
        big = _clean(_text(im[max(0, y1 - PAD):y2 + PAD, max(0, x1 - PAD):x2 + PAD], bg))
        out[side] = {'mask': m, 'mask_pad': big, 'bar': im[y1 - 2:y2 + 2, x1 - 4:x2].copy(), 'color': [0, 0, 0]}
    return out


_labels = None
LABEL_MATCH = 0.85      # 一般比法
LABEL_SOFT = 0.93       # 兩邊模糊（pitcherdb.SOFT_SIGMA）再比


def _label_masks():
    """內建的「Away Team」「Home Team」字樣（engine/team_labels.npz：筆電清楚、桌機 1.75 倍糊的各一張，從名字條圖照現在的讀法做）"""
    global _labels
    if _labels is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'team_labels.npz')
        try:
            z = np.load(p)
            _labels = [z[k].astype(np.float32) for k in z.files]
        except OSError:
            _labels = []
    return _labels


def is_team_label(reading):
    """2v2／3v3 記分板上的「Away Team／Home Team」？以前要在資料庫裡手動標 team_label，
    讀直播用的新資料庫沒有標 → 2v2 開頭還沒看到隊伍欄的幾球被記成 S 編號（12/10 Antigravity：11/29 下午那部 11 球）"""
    if reading is None:
        return False
    mp = reading['mask_pad'].astype(np.float32)
    mb = None
    for lab in _label_masks():
        if mp.shape[0] < lab.shape[0] or mp.shape[1] < lab.shape[1]:
            continue
        if float(cv2.matchTemplate(mp, lab, cv2.TM_CCOEFF_NORMED).max()) >= LABEL_MATCH:
            return True
        if mb is None:
            from pitcherdb import SOFT_SIGMA
            mb = cv2.GaussianBlur(mp, (0, 0), SOFT_SIGMA)
            sig = SOFT_SIGMA
        lb = cv2.GaussianBlur(lab, (0, 0), sig)
        if float(cv2.matchTemplate(mb, lb, cv2.TM_CCOEFF_NORMED).max()) >= LABEL_SOFT:
            return True
    return False


def mask_from_bar(bar):
    """存著的名字條圖（<id>_bar.png ＝ 記分板 im[y1-2:y2+2, x1-4:x2]）→ 用現在的抓法重做名字樣子"""
    if bar is None or bar.shape[0] < 6 or bar.shape[1] < 8:
        return None
    row = bar[2:-2, 4:]
    return _clean(_text(row))


def refresh_refs(db):
    """舊版存的名字樣子（<id>_mask.png）是舊抓法做的，跟現在讀到的比不準：
    有名字條圖的，用現在的抓法重做一次（只換記憶體裡的，不改檔；刪掉 _bar.png 就用原本的）。回傳換了幾個"""
    n = 0
    for pid in list(db.meta):
        p = os.path.join(db.folder, 'pitchers', f'{pid}_bar.png')
        if not os.path.exists(p):
            continue
        bar = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
        m = mask_from_bar(bar)
        if m is not None and m.sum() >= 25:
            db.refs[pid] = m
            n += 1
    return n


class NameTracker:
    """1v1：每 2 秒看一次記分板的雙方 ID，認成玩家編號。換對手（下一場）會自己重新認。"""

    def __init__(self, player_db, every=2.0):
        self.db = player_db
        refresh_refs(player_db)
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
            if is_team_label(r):
                self.pid[side] = None          # 2v2／3v3 記分板上的「Away Team／Home Team」不是玩家
                self.team_label = True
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
