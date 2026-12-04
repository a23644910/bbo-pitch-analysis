# -*- coding: utf-8 -*-
"""
打者左打／右打：看打者的大頭盔（畫面中下方一大塊深色圓形）在好球帶的哪一邊。
鏡頭在打者背後：頭盔在好球帶左邊＝右打（R），在右邊＝左打（L）。
"""
import cv2
import numpy as np

BASE_W, BASE_H = 1920, 1080
AREA = (380, 360, 1540, 860)      # 找頭盔的範圍（1920x1080 座標）
MID_X = 960                       # 好球帶中線


def batter_hand(frame):
    """回傳 ('R' 或 'L' 或 None, 頭盔中心 x)"""
    h, w = frame.shape[:2]
    sx, sy = w / BASE_W, h / BASE_H
    x1, y1, x2, y2 = AREA
    sub = frame[int(y1 * sy):int(y2 * sy), int(x1 * sx):int(x2 * sx)]
    # 縮小到固定大小算，快又不受解析度影響
    k = 0.25 / sx
    small = cv2.resize(sub, None, fx=k * sx / sx, fy=k * sx / sx, interpolation=cv2.INTER_AREA) if k != 1 else sub
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    m = (hsv[..., 2] < 60).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    s = small.shape[1] / ((x2 - x1))          # small 像素 / 基準像素
    best = None
    for i in range(1, n):
        x, y, bw, bh, a = st[i]
        area = a / (s * s)                     # 換回 1920 基準的面積
        if area < 18000:                       # 頭盔至少這麼大（場上小球員、陰影不算）
            continue
        if a / float(bw * bh) > 0.88:          # 長方形＝介面面板
            continue
        if best is None or a > best[0]:
            best = (a, x1 + cen[i][0] / s)
    if best is None:
        return None, None
    cx = best[1]
    if abs(cx - MID_X) < 150:
        return None, cx
    return ('R' if cx < MID_X else 'L'), cx
