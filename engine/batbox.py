# -*- coding: utf-8 -*-
"""打擊框（P3-2）＋好球帶白框（左右打）＋你自己的框（v2.0.34）。

畫面上看得到的事（12/9 從 11/30 深夜、12/8 兩部直播切的 2,240 張畫面看的）：
- 球被打出去（界內、界外）的那一刻，好球帶附近會畫出**四個角**（直角三角形、黑框），停約半秒（藍圈出現後 0.3～0.9 秒），
  鏡頭切到球場就沒了。大多是白色；黃色的是**縮框**（使用者 12/9 確認；兩好球後從沒出現過）。
- 你這隊打擊、輪到你自己打時，整個打席都看得到：四個角＋**你真正的框**（半透明白底、淡藍色邊的方塊，只有你自己的看得到）。
  12/10 看兩部直播 32 球你自己打擊、投手出手前的畫面：淡藍框只在 3×3 九個位置（中心約在白框的 0.25／0.5／0.75），
  大小跟著打者卡的力量、打擊、天氣相剋、潛能（使用者 12/10；寬約白框的 0.7～1.16 倍、高 0.7～1.15 倍，有的比較寬或比較高）；四個角圍住白框和你的框，**四個角的中心只會在 0.4／0.5／0.6**，
  跟淡藍框的九個位置一對一（32 球全對得上）→ 四個角的中心＝框放在哪一格（左中右、上中下），不是框真正的中心。
  投手出手後框不能移動（使用者 12/10）→ 出手後到藍圈出現前那張畫面的框＝你猜這球會來哪一格。
- 好球帶白框（3D 畫面，照畫面比例縮放）：右打 x 867～1033、左打往右約 30 像素 897～1064，y 749～909（1920 基準）。
  左打時整個往右移 → 用白框的位置就知道打者左右打。

find_box(frame)：一張畫面裡的四個角 → {'rect': (x1, y1, x2, y2) 1920 基準, 'color': 'white'|'yellow', 'n': 找到幾個角, 'score'}
zone_frame(frame)：好球帶白框 → ((x1, y1, x2, y2) 1920 基準, 'R'|'L')
find_mybox(frame, hand)：藍圈出現前那張畫面裡你自己的框放哪一格 → {'col': 0～2（左→右）, 'row': 0～2（上→下）, 'color', 'src', 'w', 'h'}
BoxVote：一球的好幾格畫面投票，留最多格一致的框。
"""
import os

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = 0.75                          # 在 1920 基準的 0.75 倍比對（樣板是這個大小）
ROI = (790, 670, 1140, 1000)          # 1920 基準：好球帶白框（867～1064, 749～909）＋框會到的範圍（框中心只在白框 0.4～0.6）
CORNER = 1                           # 直角那點（黑框外緣）在樣板裡的位置
TH = 0.62                            # 角的相似度門檻
SIZE_W = (95, 205)                   # 框的大小（工作尺寸 0.75 倍）：白框 150×143 左右、黃框 132×124、大框 166×161
SIZE_H = (90, 195)
ASPECT = (0.95, 1.18)                # 寬／高
TOL = 5                              # 同一邊的兩個角差幾像素以內
ZONE_W, ZONE_H = 125, 120            # 好球帶白框（工作尺寸）
ZONE_X = {'R': 867.0, 'L': 897.5}    # 白框左邊（1920 基準）
ZONE_Y = (749.0, 909.0)
_T = None


def _templates():
    global _T
    if _T is None:
        z = np.load(os.path.join(HERE, 'batbox_templates.npz'))
        _T = {}
        for color in ('white', 'yellow'):
            t = z[color].astype(np.float32)
            _T[color] = {'tl': t, 'tr': t[:, ::-1].copy(), 'bl': t[::-1].copy(), 'br': t[::-1, ::-1].copy()}
    return _T


def _work(frame, s=None, off=(0, 0)):
    """畫面 → 工作用的小圖（ROI、0.75 倍）。frame 也可以是切下來的一塊：s＝倍率、off＝那塊左上角（1920 基準）"""
    h, w = frame.shape[:2]
    s = s or w / 1920.0
    x0, y0, x1, y1 = [int(round((v - off[i % 2]) * s)) for i, v in enumerate(ROI)]
    x0, y0 = max(x0, 0), max(y0, 0)
    x1, y1 = min(x1, w), min(y1, h)
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    f = WORK / s
    crop = cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
    return crop


def _to_base(x, y):
    return ROI[0] + x / WORK, ROI[1] + y / WORK


def _cands(g, k=8):
    out = {}
    for color, tpl in _templates().items():
        for name, t in tpl.items():
            th, tw = t.shape
            if g.shape[0] < th or g.shape[1] < tw:
                continue
            r = np.nan_to_num(cv2.matchTemplate(g, t, cv2.TM_CCOEFF_NORMED), nan=-1.0)
            c = out.setdefault(name, [])
            for _ in range(k):
                _, s, _, (x, y) = cv2.minMaxLoc(r)
                if s < TH:
                    break
                px = x + CORNER if name in ('tl', 'bl') else x + tw - 1 - CORNER
                py = y + CORNER if name in ('tl', 'tr') else y + th - 1 - CORNER
                c.append((float(s), px, py))
                cv2.rectangle(r, (x - 7, y - 7), (x + 7, y + 7), -1.0, -1)
    for name in out:   # 兩種顏色的樣板找到同一個角：留分數高的
        c = sorted(out[name], reverse=True)
        keep = []
        for s, x, y in c:
            if all(abs(x - a) > 4 or abs(y - b) > 4 for _, a, b in keep):
                keep.append((s, x, y))
        out[name] = keep[:8]
    return out


def _color(crop, rect):
    """角裡面的顏色：飽和度高＝黃色"""
    x1, y1, x2, y2 = [int(round(v)) for v in rect]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    ss = []
    for cx, cy, dx, dy in ((x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)):
        vals = [hsv[cy + dy * b, cx + dx * a] for a in range(4, 9) for b in range(4, 9)
                if a + b <= 12 and 0 <= cy + dy * b < hsv.shape[0] and 0 <= cx + dx * a < hsv.shape[1]]
        v = np.array(vals)
        if len(v):
            v = v[v[:, 2] > 150]
            if len(v):
                ss.append(float(np.median(v[:, 1])))
    if not ss:
        return None
    return 'yellow' if np.median(ss) > 100 else 'white'


def find_box(frame, s=None, off=(0, 0)):
    crop = _work(frame, s, off)
    if crop is None:
        return None
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    C = _cands(g)
    best = None
    for tl in C.get('tl', []) + [None]:
        for tr in C.get('tr', []) + [None]:
            for bl in C.get('bl', []) + [None]:
                for br in C.get('br', []) + [None]:
                    have = {k: v for k, v in (('tl', tl), ('tr', tr), ('bl', bl), ('br', br)) if v}
                    n = len(have)
                    if n < 2 or (n == 2 and set(have) not in ({'tl', 'br'}, {'tr', 'bl'})):
                        continue
                    L = [v[1] for k, v in have.items() if k in ('tl', 'bl')]
                    R = [v[1] for k, v in have.items() if k in ('tr', 'br')]
                    U = [v[2] for k, v in have.items() if k in ('tl', 'tr')]
                    D = [v[2] for k, v in have.items() if k in ('bl', 'br')]
                    if any(max(z) - min(z) > TOL for z in (L, R, U, D)):
                        continue
                    x1, y1, x2, y2 = np.mean(L), np.mean(U), np.mean(R), np.mean(D)
                    w, h = x2 - x1, y2 - y1
                    if not (SIZE_W[0] <= w <= SIZE_W[1] and SIZE_H[0] <= h <= SIZE_H[1] and ASPECT[0] <= w / h <= ASPECT[1]):
                        continue
                    sc = float(np.mean([v[0] for v in have.values()]))
                    if n == 2 and sc < 0.75:     # 只有斜對角兩個角：要更像才算
                        continue
                    key = (n, sc)
                    if best is None or key > best[0]:
                        best = (key, (x1, y1, x2, y2))
    if best is None:
        return None
    (n, sc), r = best
    bx1, by1 = _to_base(r[0], r[1])
    bx2, by2 = _to_base(r[2], r[3])
    return {'rect': (round(bx1, 1), round(by1, 1), round(bx2, 1), round(by2, 1)), 'n': n, 'score': round(sc, 3),
            'color': _color(crop, r)}


def zone_frame(frame):
    """好球帶白框 → ((x1, y1, x2, y2) 1920 基準, 'R'／'L')；找不到回傳 (None, None)"""
    crop = _work(frame)
    if crop is None:
        return None, None
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    hp = g - cv2.GaussianBlur(g, (0, 0), 3)
    t = np.zeros((ZONE_H + 4, ZONE_W + 4), np.float32)
    cv2.rectangle(t, (2, 2), (ZONE_W + 1, ZONE_H + 1), 1.0, 2)
    t -= t.mean()
    if hp.shape[0] < t.shape[0] or hp.shape[1] < t.shape[1]:
        return None, None
    r = cv2.matchTemplate(hp, t, cv2.TM_CCORR)
    _, s, _, (x, y) = cv2.minMaxLoc(r)
    if s < 25000:             # 白框沒出現（鏡頭在球場、選單）
        return None, None
    x1, y1 = _to_base(x + 2, y + 2)
    x2, y2 = _to_base(x + 2 + ZONE_W, y + 2 + ZONE_H)
    if abs(y1 - ZONE_Y[0]) > 25:
        return None, None
    hand = min(ZONE_X, key=lambda k: abs(ZONE_X[k] - x1))
    if abs(ZONE_X[hand] - x1) > 12:
        return None, None
    return (round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)), hand


def relative(rect, hand=None, zone=None):
    """1920 基準的框 → 相對好球帶白框（0～1＝白框裡）：(u1, v1, u2, v2)"""
    if zone is None:
        x = ZONE_X.get(hand or 'R', ZONE_X['R'])
        zone = (x, ZONE_Y[0], x + ZONE_W / WORK, ZONE_Y[1])
    zx1, zy1, zx2, zy2 = zone
    return tuple(round(v, 3) for v in ((rect[0] - zx1) / (zx2 - zx1), (rect[1] - zy1) / (zy2 - zy1),
                                       (rect[2] - zx1) / (zx2 - zx1), (rect[3] - zy1) / (zy2 - zy1)))


# ---------------------------------------------------------------
# 你自己的框（v2.0.34）：藍圈出現前那張畫面（投手已經出手、框不能動了）
# 1) 四個角（find_box，白的）→ 中心 0.4／0.5／0.6 → 哪一格；
# 2) 四個角找不到（黃色的縮框在糊的直播上對不到樣板）→ 找淡藍框本身（find_square）。
# 12/10 兩部直播 70 球你這隊打擊、出手前 0.3／0.2／0.1 秒各一張（420 張）：你自己打的 32 球 96 張全找到，
#   別人打（隊友、對手）324 張 0 張誤認；兩種都找到的 77 張有 72 張同一格，不同的 5 張是淡藍框找錯（四個角對）→ 四個角優先。
# ---------------------------------------------------------------
MY_ROI = (780, 660, 1160, 1010)        # 1920 基準：四個角（ROI）和淡藍框（SQ_ROI）都在裡面
SQ_ROI = (790, 670, 1150, 1000)
SQ_RIDGE = 10.0                         # 細亮線：比左右（上下）3 像素外亮多少
SQ_ADJ = 15.0                           # 緊貼著邊，框裡比框外白多少（三個顏色裡最小的那個；半透明白底）：真的框 25～45、別的 ≤10
SQ_PLATE = 15.0                         # 下緣壓在本壘板上：綠減紅比上下 3 像素外大多少
SQ_COV = 0.6                            # 邊上有線的比例
SQ_K = 0.96                             # 下緣常壓到本壘板看不清楚：用寬度估高度
MYBOX_CENTER = (0.25, 0.5, 0.75)        # 九個位置的框中心（相對白框，大約；框的大小跟著打者卡）


def my_crop(frame):
    """藍圈出現前那張畫面：只留框那塊（複製一份，收尾再找，不拖慢球在飛時的截圖）→ (小圖, 倍率, 左上角)"""
    h, w = frame.shape[:2]
    s = w / 1920.0
    x0, y0, x1, y1 = [int(round(v * s)) for v in MY_ROI]
    return frame[max(y0, 0):min(y1, h), max(x0, 0):min(x1, w)].copy(), s, (MY_ROI[0], MY_ROI[1])


def _peaks(p, k=10, sup=3, mn=25):
    p = p.astype(np.float32).copy()
    out = []
    for _ in range(k):
        i = int(np.argmax(p))
        if p[i] < mn:
            break
        out.append(i)
        p[max(0, i - sup):i + sup + 1] = 0
    return sorted(out)


def find_square(frame, s=None, off=(0, 0)):
    """淡藍框（半透明白底）→ {'rect': (x1, y1, x2, y2) 1920 基準, 'bottom': 下緣有沒有真的找到（沒有＝用寬度估）}；沒有回傳 None
    - 邊：細亮線（灰階比左右／上下 3 像素外亮 SQ_RIDGE）；下緣壓在白色本壘板上時線看不出亮，改看「紅色變暗、綠色不變」
    - 框裡比框外白（三個顏色最小的那個；半透明白底）：只看緊貼著線的幾個像素（SQ_ADJ），
      好球帶白框的線離淡藍框只有 8 像素時（框在中間那一行／列）才分得開"""
    h, w = frame.shape[:2]
    s = s or w / 1920.0
    x0, y0, x1, y1 = SQ_ROI
    a, b = int(round((x0 - off[0]) * s)), int(round((y0 - off[1]) * s))
    crop = frame[max(b, 0):int(round((y1 - off[1]) * s)), max(a, 0):int(round((x1 - off[0]) * s))]
    if crop.size == 0 or a < 0 or b < 0:
        return None
    W, H = x1 - x0, y1 - y0
    if crop.shape[1] != W or crop.shape[0] != H:
        crop = cv2.resize(crop, (W, H), interpolation=cv2.INTER_AREA if s > 1 else cv2.INTER_LINEAR)
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    white = crop.min(2).astype(np.float32)          # 半透明白底：三個顏色裡最小的那個變大最多
    gr = crop[..., 1].astype(np.float32) - crop[..., 2].astype(np.float32)
    md = np.zeros(g.shape, bool)
    rx = np.zeros(g.shape, np.float32)
    ry = np.zeros(g.shape, np.float32)
    rx[:, 3:-3] = g[:, 3:-3] - np.maximum(g[:, :-6], g[:, 6:])
    ry[3:-3, :] = g[3:-3, :] - np.maximum(g[:-6, :], g[6:, :])
    mx, my = rx > SQ_RIDGE, ry > SQ_RIDGE
    md[3:-3, :] = gr[3:-3, :] - np.maximum(gr[:-6, :], gr[6:, :]) > SQ_PLATE      # 淡藍線壓在本壘板上
    cols, rows = _peaks(mx.sum(0)), _peaks(my.sum(1))
    rows_b = _peaks((my | md).sum(1), k=14)

    def vcov(x, ya, yb):
        return float(mx[ya:yb, max(0, x - 2):x + 3].any(1).mean()) if yb > ya else 0.0

    def hcov(y, xa, xb, m=my):
        return float(m[max(0, y - 2):y + 3, xa:xb].any(0).mean()) if xb > xa else 0.0

    def _step_v(x, ya, yb, side):
        i = white[ya:yb, x + 3:x + 7] if side > 0 else white[ya:yb, max(0, x - 6):x - 2]
        o = white[ya:yb, max(0, x - 6):x - 2] if side > 0 else white[ya:yb, x + 3:x + 7]
        return float(np.median(np.median(i, 1) - np.median(o, 1))) if i.size and o.size else -99.0

    def _step_h(y, xa, xb, side):
        i = white[y + 3:y + 7, xa:xb] if side > 0 else white[max(0, y - 6):y - 2, xa:xb]
        o = white[max(0, y - 6):y - 2, xa:xb] if side > 0 else white[y + 3:y + 7, xa:xb]
        return float(np.median(np.median(i, 0) - np.median(o, 0))) if i.size and o.size else -99.0

    def step_v(x, ya, yb, side):     # side=1：框在右邊；緊貼著線（3～6 像素）框裡比框外白多少
        # 先把位置對到線最亮的那一行（差 1～2 像素，兩邊的窗就不對稱、單純的線也會像有落差）
        xs = [x + d for d in (-2, -1, 0, 1, 2) if 3 <= x + d < W - 3]
        xc = max(xs, key=lambda v: float(np.median(rx[ya:yb, v]))) if xs and yb > ya else x
        return _step_v(xc, ya, yb, side)

    def step_h(y, xa, xb, side):     # side=1：框在下面
        ys = [y + d for d in (-2, -1, 0, 1, 2) if 3 <= y + d < H - 3]
        yc = max(ys, key=lambda v: float(np.median(ry[v, xa:xb]))) if ys and xb > xa else y
        return _step_h(yc, xa, xb, side)

    best = None
    for xl in cols:
        for xr in cols:
            wd = xr - xl
            if not 100 <= wd <= 200:
                continue
            for yt in rows:
                ym = min(H - 2, yt + int(wd * 0.6))     # 左右兩邊只看上面 60%（下面常壓到本壘板）
                c = (vcov(xl, yt + 8, ym), vcov(xr, yt + 8, ym), hcov(yt, xl + 8, xr - 8))
                if min(c) < SQ_COV:
                    continue
                f = (step_v(xl, yt + 10, ym, 1), step_v(xr, yt + 10, ym, -1), step_h(yt, xl + 10, xr - 10, 1))
                if min(f) < SQ_ADJ:
                    continue
                yb, hb = None, None
                for r in rows_b:
                    if not 0.7 * wd <= r - yt <= 1.4 * wd:
                        continue
                    ca = hcov(r, xl + 8, xr - 8, my | md)
                    fb = step_h(r, xl + 10, xr - 10, -1) >= SQ_ADJ
                    if (fb and ca >= 0.5) or hcov(r, xl + 8, xr - 8, md) >= 0.5:
                        if hb is None or (fb, ca) > hb:
                            yb, hb = r, (fb, ca)
                key = min(c) * 20 + min(f)
                if best is None or key > best[0]:
                    yy = yb if yb is not None else min(H - 1, yt + int(round(wd * SQ_K)))
                    best = (key, (xl + x0, yt + y0, xr + x0, yy + y0), yb is not None)
    if best is None:
        return None
    return {'rect': tuple(float(v) for v in best[1]), 'bottom': best[2]}


def _lvl(x, lo, hi):
    return 0 if x < lo else 2 if x > hi else 1


def _size(q, hand, col, row):
    """淡藍框的寬、高（相對白框）；邊被好球帶白框的線混到、下緣沒找到的就不算（None）"""
    zx1 = ZONE_X[hand]
    zx2 = zx1 + ZONE_W / WORK
    x1, y1, x2, y2 = q['rect']
    # 往左（右、上、下）那一格：那一邊一定在白框外面；中間那一格：兩邊都貼著白框的線＝找到的是白框，不算
    ok_w = ((col == 1 and not (abs(x1 - zx1) <= 4 and abs(x2 - zx2) <= 4)) or (col == 0 and x1 < zx1 - 6) or
            (col == 2 and x2 > zx2 + 6))
    ok_h = q['bottom'] and ((row == 1 and not (abs(y1 - ZONE_Y[0]) <= 4 and abs(y2 - ZONE_Y[1]) <= 4)) or
                            (row == 0 and y1 < ZONE_Y[0] - 6) or (row == 2 and y2 > ZONE_Y[1] + 6))
    return (round((x2 - x1) / (zx2 - zx1), 2) if ok_w else None,
            round((y2 - y1) / (ZONE_Y[1] - ZONE_Y[0]), 2) if ok_h else None)


def find_mybox(frame, hand=None, s=None, off=(0, 0)):
    """藍圈出現前那張畫面裡你自己的框 → {'col': 0／1／2（畫面左→右）, 'row': 0／1／2（上→下）,
    'color': 'white'|'yellow'|None, 'src': 'corner'|'square', 'w', 'h': 淡藍框的寬、高（相對白框；量不準的是 None）}；
    沒有回傳 None。frame 也可以是 my_crop 切下來的那塊（s、off 照 my_crop 回傳的給）。
    框的大小跟著打者卡的力量、打擊、天氣相剋、潛能（使用者 12/10）→ 每球都記，之後跟打者卡、天氣一起看。"""
    hand = hand if hand in ZONE_X else 'R'
    b = find_box(frame, s, off)
    q = find_square(frame, s, off)
    qg = None
    if q:
        u1, v1, u2, v2 = relative(q['rect'], hand)
        qg = (_lvl((u1 + u2) / 2, 0.4, 0.6), _lvl((v1 + v2) / 2, 0.4, 0.6))
    if b:
        u1, v1, u2, v2 = relative(b['rect'], hand)
        col, row = _lvl((u1 + u2) / 2, 0.45, 0.55), _lvl((v1 + v2) / 2, 0.45, 0.55)
        out = {'col': col, 'row': row, 'color': b['color'], 'src': 'corner', 'w': None, 'h': None}
    elif q:
        col, row = qg
        out = {'col': col, 'row': row, 'color': None, 'src': 'square', 'w': None, 'h': None}
    else:
        return None
    if q and qg == (col, row):          # 淡藍框跟四個角同一格才量大小
        out['w'], out['h'] = _size(q, hand, col, row)
    return out


class BoxVote:
    """一球好幾格畫面的框：同一個框（4 像素內）出現最多格的那個"""

    def __init__(self):
        self.det = []

    def add(self, b):
        if b:
            self.det.append(b)

    def result(self, min_frames=2):
        if not self.det:
            return None
        groups = []
        for b in self.det:
            for g in groups:
                if all(abs(a - c) <= 6 for a, c in zip(g[0]['rect'], b['rect'])):
                    g.append(b)
                    break
            else:
                groups.append([b])
        groups.sort(key=lambda g: (len(g), max(x['n'] for x in g)), reverse=True)
        g = groups[0]
        if len(g) < min_frames and max(x['n'] for x in g) < 4:
            return None
        rect = tuple(round(float(np.median([x['rect'][i] for x in g])), 1) for i in range(4))
        colors = [x['color'] for x in g if x['color']]
        return {'rect': rect, 'frames': len(g), 'n': max(x['n'] for x in g),
                'color': max(set(colors), key=colors.count) if colors else None}


# ---------------------------------------------------------------
# 揮棒（P3-1）：打者那一側的畫面，藍圈出現後 0～1 秒每 0.1 秒一張，相鄰兩張差多少。
# 揮棒（含揮空）是整個人轉過去、棒子掃到前面，連續兩張差很大；看著進只有待機的小晃動、火焰特效。
# 12/9 兩部直播 80 球看圖標答案（好球 60：揮 22、沒揮 38；壞球 20）：最大的兩個差加起來
#   沒揮 ≤35.0、揮 ≥37.3 → ≥38 算揮、≤33 算沒揮、中間不確定（80 球 0 錯、不確定 2～5 球）。
#   換一部直播看門檻也一樣（11/30 深夜：沒揮 ≤35、揮 ≥38.7；12/8：沒揮 ≤31、揮 ≥37.3）。
# 打出去的球（CONTACT）一定有揮。
# ---------------------------------------------------------------
# 比賽當下（桌機 1.75 倍放大畫面）12/9 三場 720 球：壞球（一定沒揮）的分數比直播高一截（壞球 ≥38 有 8.7%，直播 1.6%），
#   → 比賽當下用 SWING_YES_LIVE（2.0.29：44，壞球 ≥44 只剩 1.6%），中間的當不確定。
#   原因（12/10 查到）：桌機放大畫面球在飛時每秒 15 張（0.067 秒一張），「每 0.1 秒一張」實際變成隔一張取一張＝0.133 秒
#   （swing_dt 中位數 0.135），一秒只有 8 張（直播 11 張）→ 相鄰兩張之間動作多一截，分數整體偏高、看完球的放鬆動作也接近揮棒。
#   12/10 中午 1v1（桌機）揮棒小圖 158 球看圖標答案（好球 126：揮 35、沒揮 91；壞球 32）：
#   揮最低 35.3、沒揮最高 44.7（鏡頭拉近 41～44.7、看完球放鬆把棒子放下 41～44.2）、壞球最高 43.9。
#   44：121 對、2 錯（都是沒揮判成揮）、35 不確定；45：0 錯、37 不確定（揮 25/35 判得出來，沒揮 ≤33 的 96 球全對）。
#   12/9 三場壞球 ≥44 有 3 球、≥45 剩 1 球 → SWING_YES_LIVE 45。直播的門檻 38 用在比賽當下會錯 10 球。
# 鏡頭切換：直播 80 球裡相鄰兩張差最多 37（揮）、20（沒揮）；比賽當下有 100～230 的（盜壘、暴投鏡頭切走）
#   → 相鄰兩張差 ≥ SWING_CUT 當成鏡頭切換，那之後的不算；舊資料（2.0.28）分數 ≥ SWING_CUT_SUM 的當不確定。
SWING_REGION = {'R': (480, 380, 880, 1007), 'L': (1040, 380, 1440, 1007)}   # 1920 基準：右打站左邊、左打站右邊
SWING_FROM, SWING_TO, SWING_STEP = 0.0, 1.0, 0.1
SWING_YES, SWING_NO = 38.0, 33.0
SWING_YES_LIVE = 45.0
SWING_CUT, SWING_CUT_SUM = 55.0, 85.0


def swing_patch(frame, hand):
    """打者那一側 → 小張模糊灰階（0.75 倍模糊 σ2 再縮 1/4，跟標答案時一樣）"""
    if hand not in SWING_REGION:
        return None
    h, w = frame.shape[:2]
    s = w / 1920.0
    x0, y0, x1, y1 = [int(round(v * s)) for v in SWING_REGION[hand]]
    crop = frame[y0:min(y1, h), x0:min(x1, w)]
    if crop.size == 0:
        return None
    f = WORK / s
    g = cv2.cvtColor(cv2.resize(crop, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR),
                     cv2.COLOR_BGR2GRAY).astype(np.float32)
    g = cv2.GaussianBlur(g, (0, 0), 2)
    return cv2.resize(g, (75, 118), interpolation=cv2.INTER_LINEAR)


THUMB = 0.3     # 揮棒小圖：1920 基準的 0.3 倍（一張 120×188）


def swing_thumb(frame, hand):
    """打者那一側的彩色小圖（存起來給人看圖標答案用）"""
    h, w = frame.shape[:2]
    s = w / 1920.0
    x0, y0, x1, y1 = [int(round(v * s)) for v in SWING_REGION[hand]]
    crop = frame[y0:min(y1, h), x0:min(x1, w)]
    tw, th = int(round((x1 - x0) / s * THUMB)), int(round((y1 - y0) / s * THUMB))
    return cv2.resize(crop, (tw, th), interpolation=cv2.INTER_AREA)


def swing_strip(imgs):
    """[(秒, 小圖)] → 一張橫的長條圖，每張上面寫藍圈後幾秒"""
    h = max(im.shape[0] for _, im in imgs)
    tiles = []
    for t, im in imgs:
        im = im if im.shape[0] == h else cv2.resize(im, (im.shape[1] * h // im.shape[0], h))
        im = im.copy()
        cv2.putText(im, f'{t:.2f}', (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(im, f'{t:.2f}', (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(im)
    return np.hstack(tiles)


class SwingTrack:
    """一球：每 0.1 秒一張 swing_patch → 揮了沒（'1'／'0'／'' 不確定）和分數"""

    def __init__(self):
        self.pts = []

    def add(self, t, patch):
        if patch is not None:
            self.pts.append((t, patch))

    def result(self, yes=SWING_YES, no=SWING_NO):
        """→ ('1' 揮／'0' 沒揮／'' 不確定, 分數)；self.dt＝用到的相鄰兩張平均隔幾秒、self.cut＝有沒有鏡頭切換"""
        d, dts = [], []
        self.dt, self.cut = None, False
        for (t1, a), (t2, b) in zip(self.pts, self.pts[1:]):
            if 0.05 <= t2 - t1 <= 0.16 and a.shape == b.shape:
                v = float(np.mean(np.abs(b - a)))
                if v >= SWING_CUT:          # 鏡頭切走了：之後的畫面不是打者
                    self.cut = True
                    break
                d.append(v)
                dts.append(t2 - t1)
        if dts:
            self.dt = round(sum(dts) / len(dts), 3)
        if len(d) < (3 if self.cut else 4):
            return '', None
        sc = round(sum(sorted(d)[-2:]), 1)
        return ('1' if sc >= yes else '0' if sc <= no else ''), sc


def swing_of(r):
    """分析用：一球揮了沒（'1'／'0'／''）。打出去＝揮；直播（影片）用存的；比賽當下的用分數重新判斷
    （門檻 SWING_YES_LIVE；2.0.28 沒擋鏡頭切換，分數 ≥ SWING_CUT_SUM 當不確定）"""
    res = r.get('result')
    if res == 'CONTACT':
        return '1'
    if res not in ('STRIKE', 'BALL'):
        return ''
    if str(r.get('source') or 'live').startswith('video') or r.get('swing_src') == 'video':
        return r.get('swing') or ''
    try:
        sc = float(r.get('swing_score'))
    except (TypeError, ValueError):
        return r.get('swing') or ''          # 沒有分數：用存的
    if sc >= SWING_CUT_SUM:
        return ''
    return '1' if sc >= SWING_YES_LIVE else '0' if sc <= SWING_NO else ''
