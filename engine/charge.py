# -*- coding: utf-8 -*-
"""投球的集氣條（v2.0.46）：你（和看得到的隊友）投球按住球種鍵時，投手頭上那一帶會出現一條藍色的條，越按越長。

使用者 12/11 截圖（1920 基準）：左邊一顆棒球圖示、右邊一條深色的槽，藍色從 x≈853 往右長，整條約 191 像素長、20 像素高
（那張截圖集到 77%）。UI 是固定像素：整條的長度在放大畫面要乘 ui_scale。12/10 直播你投球的畫面：放開鍵（出手）約在 ◎ 出現前
2.0～2.3 秒，條每 0.1 秒長約 18 像素（整條約 1 秒集滿），放開後條就不見了。
程式不需要知道條固定在哪：在投手丘上方那一大塊找「藍色、高 12～30 像素、寬至少 8 像素、左邊緊貼一顆白色棒球、右邊是深色的槽」最寬的那一塊，
寬度 ÷ 191 ＝ 集了幾成（看台、招牌上的藍色不會兩個都有）。

    charge.read(畫面, ui_scale) → 0～1（看不到條回傳 None）
"""
import cv2
import numpy as np

SEARCH = (640, 300, 1280, 620)     # 1920 基準：投手丘上方、中間那一帶（條會出現的地方，寬鬆一點；筆電 1360 也框得到）
FULL_LEN = 191.0                   # 整條的長度（UI 像素；放大畫面乘 ui_scale）
H_MIN, H_MAX = 12, 30              # 條的高度（UI 像素）
W_MIN = 8


def read(frame, ui_scale=1.0, stride=1):
    """畫面上的集氣條 → 集了幾成（0～1）；看不到回傳 None。UI 固定像素：量到的寬高 × stride ÷ ui_scale ＝ UI 像素"""
    if frame is None:
        return None
    h, w = frame.shape[:2]
    s = w / 1920.0
    x1, y1, x2, y2 = (int(round(v * s)) for v in SEARCH)
    c = frame[y1:y2, x1:x2]
    if stride > 1:
        c = c[::stride, ::stride]
    if c.size == 0:
        return None
    hsv = cv2.cvtColor(c, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 0] >= 95) & (hsv[..., 0] <= 125) & (hsv[..., 1] > 120) & (hsv[..., 2] > 150)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    k = (ui_scale or 1.0) / stride
    vv, ss = hsv[..., 2].astype(int), hsv[..., 1].astype(int)
    best = 0.0
    for i in range(1, n):
        bx, by, bw, bh, area = st[i]
        wb, hb = bw / k, bh / k
        if not (H_MIN <= hb <= H_MAX and wb >= W_MIN and area >= 0.6 * bw * bh and wb > best):
            continue
        # 真的集氣條：左邊緊貼一顆棒球（白）、右邊沒集滿的地方是深色的槽；看台、招牌上的藍色不會兩個都有
        y0, y1_ = max(0, by - int(6 * k)), min(c.shape[0], by + bh + int(6 * k))
        lx0, lx1 = max(0, bx - int(45 * k)), max(0, bx - int(3 * k))
        ball = int(((vv[y0:y1_, lx0:lx1] > 200) & (ss[y0:y1_, lx0:lx1] < 60)).sum()) if lx1 > lx0 else 0
        if ball < 25 * k * k:
            continue
        if wb / FULL_LEN < 0.95:
            rx0, rx1 = bx + bw + int(2 * k), min(c.shape[1], bx + bw + int(14 * k))
            if rx1 <= rx0 or vv[by:by + bh, rx0:rx1].mean() > 90:
                continue
        best = wb
    if not best:
        return None
    return float(min(1.0, best / FULL_LEN))
