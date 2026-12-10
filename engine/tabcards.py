# -*- coding: utf-8 -*-
"""TAB 畫面右下的兩張卡：Pitcher（現在的投手）、Batter（現在的打者）（v2.0.38，P4-7）。

- 兩張卡的標題列最右邊寫「右投/右打」這種字。UI 固定像素、貼畫面右下角：1920 畫面上 Pitcher 的「投」字左上角在
  (1838,749)、Batter 的在 (1838,913)（12/10 桌機 30 張 TAB 全部同一個位置）→ 離右邊 82、離下邊 331／167 像素，
  放大的畫面（Windows 175%）乘倍率。
- hand(畫面, 'pitcher')：先在那附近找「投」字，再比它左邊那個字是「右」還是「左」→ 'R'／'L'（認不出來 None）。
  投手左右投每張卡固定 → 收集器在 TAB 畫面讀一次，記到那時候的投手卡（PitcherTracker.current），每一球寫 throws。
- 數值等級看顏色（使用者 12/10 確認紅字＝最上；名稱和等級字同一個顏色）：上 金、最上 紅、超上 黃、極上 紫 → 之後讀打者卡（P4-4）。

樣板 engine/tab_templates.npz（tools/dev/build_tab_templates.py 從 tests/baseline/tab 的標題列做）。
測試 python tests/test_tabcards.py。
"""
import os
from collections import Counter, defaultdict

import cv2
import numpy as np

TOU_AT = {'pitcher': (82, 331), 'batter': (82, 167)}   # 「投」字左上角離畫面右邊、下邊幾像素（遊戲原尺寸）
TOU_W, TOU_H = 15, 17                                  # 「投」字（原尺寸）
HAND_W = 14                                            # 「右」「左」在「投」左邊，寬 14
SEARCH = 8                                             # 「投」字前後上下找幾像素
TOU_MIN = 0.7                                          # 「投」字至少這麼像才算找到
HAND_MIN, HAND_GAP = 0.75, 0.08                        # 「右」或「左」至少這麼像、贏另一個這麼多
BLUR = 0.7

_TPL = None


def _path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tab_templates.npz')


def _templates():
    global _TPL
    if _TPL is None:
        z = np.load(_path())
        _TPL = {k: z[k].astype(np.float32) for k in z.files}
    return _TPL


def _gray(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return cv2.GaussianBlur(g.astype(np.float32), (0, 0), BLUR)


def _window(frame, which, ui_scale=1.0):
    """「投」字附近那塊（換回遊戲原尺寸、灰階、模糊）＋這塊左上角在原尺寸座標裡「投」字應該在的位置"""
    h, w = frame.shape[:2]
    s = ui_scale or 1.0
    dx, dy = TOU_AT[which]
    left, top = dx + HAND_W + SEARCH + 2, dy + SEARCH
    right, bottom = dx - TOU_W - SEARCH, dy - TOU_H - SEARCH
    x1, x2 = int(round(w - left * s)), int(round(w - right * s))
    y1, y2 = int(round(h - top * s)), int(round(h - bottom * s))
    if x1 < 0 or y1 < 0 or x2 > w or y2 > h:
        return None
    win = frame[y1:y2, x1:x2]
    if abs(s - 1.0) > 0.01:
        win = cv2.resize(win, (left - right, top - bottom), interpolation=cv2.INTER_AREA)
    return _gray(win)


def _score(a, b):
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 1e-6 else 0.0


def hand(frame, which='pitcher', ui_scale=1.0, detail=False):
    """TAB 畫面上這張卡寫的是右投（'R'）還是左投（'L'）；不是 TAB 畫面、認不出來回傳 None。
    detail=True 回傳 (結果, 「投」字分數, 右的分數, 左的分數)"""
    tp = _templates()
    win = _window(frame, which, ui_scale)
    out = (None, 0.0, 0.0, 0.0)
    if win is not None and win.shape[0] >= TOU_H and win.shape[1] >= TOU_W:
        r = cv2.matchTemplate(win, tp['tou'], cv2.TM_CCOEFF_NORMED)
        _, ts, _, (tx, ty) = cv2.minMaxLoc(r)
        if ts >= TOU_MIN and tx >= HAND_W + 1:
            best = {}
            for k in ('R', 'L'):
                sc = 0.0
                for ox in (-1, 0, 1):          # 「右」「左」跟「投」的距離差一像素也行
                    for oy in (-1, 0, 1):
                        x, y = tx - HAND_W + ox, ty + oy
                        if x < 0 or y < 0 or y + TOU_H > win.shape[0]:
                            continue
                        sc = max(sc, _score(win[y:y + TOU_H, x:x + HAND_W], tp[k]))
                best[k] = sc
            k = max(best, key=best.get)
            o = 'L' if k == 'R' else 'R'
            got = k if best[k] >= HAND_MIN and best[k] - best[o] >= HAND_GAP else None
            out = (got, ts, best['R'], best['L'])
    return out if detail else out[0]


def vote(votes):
    """一張卡讀到的右投／左投次數 → 'R'／'L'（多的那個、至少多一倍；一樣多不算）"""
    c = Counter(votes) if not isinstance(votes, Counter) else votes
    if not c:
        return ''
    (k, n), = c.most_common(1)
    m = sum(c.values()) - n
    return k if n > m and n >= 2 * m else ''


def fill_throws(rows, votes):
    """收尾：這次讀到左右投的投手卡，每一球都寫 throws（之前沒寫到的也補）。回傳補了幾球"""
    n = 0
    for r in rows:
        v = vote(votes.get(r.get('pitcher_id') or '', Counter()))
        if v and r.get('throws') != v:
            r['throws'] = v
            n += 1
    return n


def card_throws(rows, key=None):
    """所有紀錄：每張卡是右投還是左投（每一球的 throws 多數決）。key：哪一欄當卡（預設 predict._card：接好的編號）"""
    if key is None:
        import predict
        key = predict._card
    c = defaultdict(Counter)
    for r in rows:
        t = r.get('throws')
        k = key(r)
        if t in ('R', 'L') and k:
            c[k][t] += 1
    return {k: v for k, v in ((k, vote(x)) for k, x in c.items()) if v}


def build_templates(samples, out=None):
    """samples：[(標題列小圖, 'R'／'L')]，「投」字在小圖的 (TOU_X, TOU_Y)。平均成樣板存成 tab_templates.npz"""
    tou, gl = [], defaultdict(list)
    for img, k in samples:
        g = _gray(img)
        tou.append(g[TOU_Y:TOU_Y + TOU_H, TOU_X:TOU_X + TOU_W])
        gl[k].append(g[TOU_Y:TOU_Y + TOU_H, TOU_X - HAND_W:TOU_X])
    z = {'tou': np.mean(tou, 0).astype(np.float32)}
    for k, v in gl.items():
        z[k] = np.mean(v, 0).astype(np.float32)
    np.savez_compressed(out or _path(), **z)
    global _TPL
    _TPL = None
    return {k: len(v) for k, v in gl.items()}


TOU_X, TOU_Y = 48, 9      # tests/baseline/tab 的標題列小圖（1920 畫面 x 1790～1900、「投」字上面 9 像素起）裡「投」字的位置
