# -*- coding: utf-8 -*-
"""打擊框（P3-2）＋好球帶白框（左右打）。

畫面上看得到的事（12/9 從 11/30 深夜、12/8 兩部直播切的 2,240 張畫面看的）：
- 球被打出去（界內、界外）的那一刻，好球帶附近會畫出**打者框的四個角**（直角三角形、黑框），停約半秒（藍圈出現後 0.3～0.9 秒），
  鏡頭切到球場就沒了。大多是白色；黃色、比較小（約小 10%）的是**縮框**（使用者 12/9 確認；兩好球後從沒出現過）。
  你這隊打擊、輪到你自己打時，你的框整打席都看得到（白色、半透明底）。
- 好球帶白框（3D 畫面，照畫面比例縮放）：右打 x 867～1033、左打往右約 30 像素 897～1064，y 749～909（1920 基準）。
  左打時整個往右移 → 用白框的位置就知道打者左右打。

find_box(frame)：一張畫面裡的打者框 → {'rect': (x1, y1, x2, y2) 1920 基準, 'color': 'white'|'yellow', 'n': 找到幾個角, 'score'}
zone_frame(frame)：好球帶白框 → ((x1, y1, x2, y2) 1920 基準, 'R'|'L')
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


def _work(frame):
    """畫面 → 工作用的灰階小圖（ROI、0.75 倍）＋換回 1920 基準用的資料"""
    h, w = frame.shape[:2]
    s = w / 1920.0
    x0, y0, x1, y1 = [int(round(v * s)) for v in ROI]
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


def find_box(frame):
    crop = _work(frame)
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
