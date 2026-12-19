# -*- coding: utf-8 -*-
"""壘包（v2.0.77；使用者 12/19：配球習慣要包括壘上有人）。

畫面左上角（HOME 隊伍欄下面）有一個菱形小地圖：上＝二壘、左＝三壘、右＝一壘、下＝本壘，中間寫「No Out／1 Out／2 Out」。
**壘上有人＝那個角有紫色圓圈「1p／2p／3p」**（跑者是第幾棒），沒人就是白色的角。記分板上沒有壘包。
12/19 下午筆電 1360×768 的整張畫面 24 張（jpg）：沒人的壘白色 ≥0.99、紫色 0；有人的壘白色 0、紫色 360～416 點；
球在跑的時候圓圈在兩個壘中間（離壘 20 多像素，紫色 76～109 點、白色的角還看得到）→ 算沒人（只要投球前那一刻）。

UI 固定像素、貼左上（`BASES` 是 1360／1920 畫面的位置），Windows 放大的畫面乘 ui_scale。菱形的黑框四條至少三條看得到、
三個壘都要看得清楚（白的角或紫的圓圈）才算讀到；被 TAB、別的畫面蓋住、1v1 沒有這個小地圖（還沒驗證）→ None。

    read(畫面, ui_scale) → '0'（壘上沒人）／'1'／'13'／'123'…（有人的壘）／None（讀不到）
"""
import cv2
import numpy as np

BASES = {'1': (162, 267), '2': (99, 204), '3': (36, 267)}   # 每個壘白色的角的中心（1360／1920 畫面）
HOME = (99, 330)
EDGES = (('2', '1'), ('2', '3'), ('3', 'H'), ('1', 'H'))      # 菱形的四條黑框（壘跟壘中間）
EDGE_DARK = 70                  # 黑框：每條邊 30%～70% 那段、旁邊 3 像素內最暗的亮度平均（24 張 11～46；全白畫面 255）
ROI = (10, 180, 200, 350)       # 只看這一塊（x0, y0, x1, y1）
WHITE_R, PURPLE_R = 4, 14       # 看白色的角／紫色圓圈的半徑（像素）
WHITE_ON = 0.5                  # 白色的點佔幾成以上＝白色的角看得到（沒人）
PURPLE_ON = 150                 # 紫色點數以上＝有人（1 倍畫面；放大的畫面乘倍率的平方）
EVERY = 0.3                     # 收集器多久讀一次（秒；球不在飛、比賽中）
BEFORE = (4.0, 0.4)             # ◎ 出現前 4～0.4 秒最後一次讀到的＝這一球投之前壘上的人（出手約在 ◎ 前 0.5 秒）
FIELD = 'bases'


def _masks(hsv):
    white = (hsv[..., 1] < 50) & (hsv[..., 2] > 215)
    purple = (hsv[..., 0] >= 125) & (hsv[..., 0] <= 165) & (hsv[..., 1] >= 110) & (hsv[..., 2] >= 120)
    return white, purple


def read(frame, ui_scale=1.0):
    if frame is None:
        return None
    s = float(ui_scale or 1.0)
    x0, y0, x1, y1 = (int(round(v * s)) for v in ROI)
    h, w = frame.shape[:2]
    if x1 > w or y1 > h:
        return None
    roi = frame[y0:y1, x0:x1]
    if roi.ndim != 3 or roi.shape[2] < 3:
        return None
    hsv = cv2.cvtColor(np.ascontiguousarray(roi[..., :3]), cv2.COLOR_BGR2HSV)
    if not _frame_ok(hsv[..., 2], s, x0, y0):
        return None                 # 沒有菱形的黑框（別的畫面、全白、被蓋住）
    white, purple = _masks(hsv)
    rw, rp = max(2, int(round(WHITE_R * s))), max(4, int(round(PURPLE_R * s)))
    on = []
    for k, (bx, by) in sorted(BASES.items()):
        cx, cy = int(round(bx * s)) - x0, int(round(by * s)) - y0
        wf = white[cy - rw:cy + rw + 1, cx - rw:cx + rw + 1].mean()
        pn = int(purple[cy - rp:cy + rp + 1, cx - rp:cx + rp + 1].sum())
        is_white, is_purple = wf >= WHITE_ON, pn >= PURPLE_ON * s * s
        if is_white == is_purple:
            return None             # 兩個都像、或兩個都不像＝這個角看不清楚（被蓋住、不是這個畫面）
        if is_purple:
            on.append(k)
    return ''.join(on) or '0'


def _frame_ok(v, s, x0, y0):
    """四條黑框至少三條看得到"""
    pts = dict(BASES, H=HOME)
    r = max(2, int(round(3 * s)))
    dark = 0
    for a, b in EDGES:
        (ax, ay), (bx, by) = pts[a], pts[b]
        vals = []
        for t in (0.3, 0.4, 0.5, 0.6, 0.7):
            x = int(round((ax + (bx - ax) * t) * s)) - x0
            y = int(round((ay + (by - ay) * t) * s)) - y0
            win = v[max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
            if win.size:
                vals.append(int(win.min()))
        dark += bool(vals) and sum(vals) / len(vals) < EDGE_DARK
    return dark >= 3


def pick(reads, t0):
    """收集器讀到的 [(時間, 結果)] → ◎ 出現（t0）前 BEFORE 那段時間最後一次讀到的；沒有回傳 ''"""
    lo, hi = t0 - BEFORE[0], t0 - BEFORE[1]
    for t, v in reversed(reads):
        if lo <= t <= hi and v is not None:
            return v
        if t < lo:
            break
    return ''


def runners(v):
    """'13' → 2（壘上幾個人）；不知道 None"""
    if v in (None, ''):
        return None
    return 0 if v == '0' else len(v)


def label(v):
    """'13' → '一三壘有人'；'0' → '壘上沒人'；'' → ''"""
    if v in (None, ''):
        return ''
    if v == '0':
        return '壘上沒人'
    if v == '123':
        return '滿壘'
    return ''.join('一二三'[int(c) - 1] for c in v) + '壘有人'
