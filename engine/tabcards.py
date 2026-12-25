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
import json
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


# ---------------------------------------------------------------
# 打者卡（Batter）：五項等級（看顏色）、卡的天氣（v2.0.40，P4-4）
# 位置都是 1920 畫面上的（UI 固定像素、貼右下角 → 用離右下角的距離換到其他畫面）
GRADE_CELLS = {'power': (1733, 975, 1816, 990), 'hit': (1819, 975, 1903, 990), 'speed': (1733, 995, 1816, 1010),
               'arm': (1819, 995, 1903, 1010), 'defense': (1733, 1016, 1816, 1030)}
GRADE_NAME = {'power': '力量', 'hit': '打擊', 'speed': '速度', 'arm': '傳球', 'defense': '守備力'}
GRADES = ('上', '最上', '超上', '極上')
WX_BOX = (1704, 941, 1723, 961)      # 卡圖右上角上面那個圖示＝卡的天氣（下面小的是第二個天氣：WX2_BOX）
WX2_BOX = (1698, 950, 1728, 984)     # 第二個天氣（打者卡才有；v2.0.64）：在這塊裡找圖示中間的符號
WX2_CEN = (14.5, 14.5)               # 符號中心大約在 WX2_BOX 裡的這個位置（一般卡、傳說卡差 4～5 像素）
WX_FILL_RAIN, WX_FILL_SNOW = 0.6, 0.52   # 藍色那塊佔外框幾成：雨傘 0.65～0.71、雪花 0.44～0.49
COUNTER = {'晴': '陰', '陰': '晴', '雨': '雪', '雪': '雨'}   # 相剋（遊戲知識庫）
PANEL_X, PANEL_Y = 1625, 904         # tests/baseline/tab 的打者卡小圖（b1210_*.png）左上角在 1920 畫面的位置
# 訓練種類（標題列星星右邊那串字，例如「爆發力訓練」「A系列強化訓練」；沒有的卡是空的）、潛能（下面綠色／紫色的牌子，例如
# 「快速傳球」「飛身撲球大師」；打者卡左右兩個、投手卡常是中間一個）、名字條（卡圖下面「06 陳金鋒」）——v2.0.64
TITLE_BOX = (1728, 912, 1830, 930)   # 打者卡（投手卡往上 PIT_DY）；右邊 8 像素是「右投」的「右」，比的時候不算
TRAIN_BOX = (1728, 912, 1822, 930)
POT_BOXES = {'L': (1733, 942, 1812, 960), 'R': (1817, 942, 1896, 960), 'C': (1775, 942, 1854, 960)}   # 潛能牌子
NAMEBAR_BOX = (1626, 1040, 1724, 1058)
TRAIN_FILE = 'tab_train.npz'
TRAIN_MIN, TRAIN_STRIP_MIN = 0.92, 0.88      # 12/14 桌機 142 組看圖標的：對的最低 0.937／0.897，錯的（還沒樣板）最高 0.976／0.874
_TRAIN = None


def _crop_br(frame, box, ui_scale=1.0):
    """1920 畫面上貼右下角的 UI 區域 → 這張畫面上那塊（換回遊戲原尺寸）"""
    h, w = frame.shape[:2]
    s = ui_scale or 1.0
    x1, y1, x2, y2 = box
    X1, X2 = int(round(w - (1920 - x1) * s)), int(round(w - (1920 - x2) * s))
    Y1, Y2 = int(round(h - (1080 - y1) * s)), int(round(h - (1080 - y2) * s))
    if X1 < 0 or Y1 < 0 or X2 > w or Y2 > h:
        return None
    c = frame[Y1:Y2, X1:X2]
    if abs(s - 1.0) > 0.01:
        c = cv2.resize(c, (x2 - x1, y2 - y1), interpolation=cv2.INTER_AREA)
    return c


def grade_of(cell):
    """一格（數值名稱＋等級字）的顏色 → 上（橘）／最上（紅）／超上（黃）／極上（紫）；看不出來 ''。
    使用者 12/10 確認紅字＝最上；12/10 那場 30 張 TAB 的打者卡每張卡每次都讀到一樣的等級"""
    if cell is None or cell.size == 0:
        return ''
    hsv = cv2.cvtColor(cell, cv2.COLOR_BGR2HSV)
    m = (hsv[..., 1] > 90) & (hsv[..., 2] > 140)
    if int(m.sum()) < 15:
        return ''
    hue = hsv[..., 0][m].astype(int)
    med = float(np.median(np.where(hue >= 165, hue - 180, hue)))   # 紅色繞一圈：170～179 當成負的
    if -15 <= med <= 7:
        return '最上'
    if 10 <= med <= 23:
        return '上'
    if 24 <= med <= 38:
        return '超上'
    if 130 <= med <= 165:
        return '極上'
    return ''


def card_weather(icon, lossy=False):
    """卡的天氣圖示 → 晴／陰／雨／雪（認不出來 ''）。圖示裡的符號：晴＝紅色太陽、陰＝灰色雲、雪＝藍色雪花（細線）、
    雨＝藍色雨傘（實心）。一般卡是白色八角框、傳說卡是深色圓框（位置差 2 像素，WX_BOX 兩種都框得到）。
    12/10 那場 30 張 TAB（10 張卡）全對；雨傘只看過傳說卡那一種（黃龍義），一般卡的雨還沒看過。
    lossy（直播、jpg）：雪花的細線被壓掉只剩中間一團，看起來像雨傘（存成 jpg 試：雪 → 雨）→ 藍色的一律不認（回 ''），晴、陰照認。"""
    if icon is None or icon.size == 0:
        return ''
    hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV).astype(int)
    hh, ss, vv = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    blue = ((hh >= 95) & (hh <= 125) & (ss > 90) & (vv > 120)).astype(np.uint8)
    red = int((((hh <= 8) | (hh >= 170)) & (ss > 120) & (vv > 150)).sum())
    gray = int(((ss < 40) & (vv > 110) & (vv < 215)).sum())
    nb, fill = 0, 0.0
    n, _, st, _ = cv2.connectedComponentsWithStats(blue, connectivity=8)
    if n > 1:
        i = 1 + int(np.argmax(st[1:, 4]))
        nb, fill = int(st[i, 4]), st[i, 4] / float(st[i, 2] * st[i, 3])   # 最大那塊藍色、佔它外框的幾成（雨傘實心、雪花細線）
    if red >= 12 and nb < 10:
        return '晴'
    if nb >= 20 and red <= 6:
        if lossy:
            return ''
        return '雨' if fill >= WX_FILL_RAIN else '雪' if fill <= WX_FILL_SNOW else ''
    if gray >= 50 and red <= 6 and nb <= 10:
        return '陰'
    if lossy and red <= 6 and nb <= 10:
        # jpg：灰色的雲邊緣被顏色抹開（飽和度 40～60），傳說卡（深色圓框）的雲 12/10 PNG 剛好 50 點、jpg 剩 26～43（v2.0.44）
        if int(((ss < 60) & (vv > 110) & (vv < 215)).sum()) >= 45:
            return '陰'
    return ''


def second_weather(icon, lossy=False):
    """打者卡的第二個天氣（v2.0.64）：卡的天氣下面那個小圓圖示（WX2_BOX 那塊）→ 晴／雪／雨／陰／''（沒有）。
    小圓裡的符號：晴＝紅色太陽、雪＝淺藍雪花、雨＝深藍雨傘、陰＝整個灰色的圓（使用者 2026-12-23 看圖確認；
    2.0.87 以前寫成「灰」，store.load 讀的時候換）。
    投手卡沒有這個圖示。12/10 那場 30 張 TAB（10 張打者卡）照看圖標的答案全對（一張卡沒有圖示 → ''）。
    lossy（直播 jpg）：雪、雨分不清楚 → 藍色的不認。"""
    if icon is None or icon.size == 0:
        return ''
    hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV).astype(int)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    masks = (('晴', ((h <= 8) | (h >= 170)) & (s > 120) & (v > 150), 35, 8),     # 符號：4×4～7×7、13～31 點
             ('雪', (h >= 95) & (h <= 125) & (s > 60) & (v > 205), 35, 8),
             ('雨', (h >= 100) & (h <= 130) & (s > 120) & (v > 90) & (v <= 205), 35, 8),
             ('陰', (s < 40) & (v > 105) & (v < 225), 80, 11))                   # 整個灰色的圓：8×9、約 60 點
    best = None
    for k, m, amax, wmax in masks:
        if best is not None and k == '陰':
            break                 # 有顏色的符號優先（雨傘旁邊的白底也是灰的）
        n, _, st, cen = cv2.connectedComponentsWithStats(m.astype(np.uint8), connectivity=8)
        for i in range(1, n):
            x, y, w, hh, a = st[i]
            if not (5 <= a <= amax and w <= wmax and hh <= wmax):
                continue          # 太小是雜點、太大是卡圖背景
            if np.hypot(cen[i][0] - WX2_CEN[0], cen[i][1] - WX2_CEN[1]) > 6.5:
                continue
            if best is None or a > best[1]:
                best = (k, a)
    if best is None or (lossy and best[0] in ('雪', '雨')):
        return ''
    return best[0]


def train_templates(reload=False):
    """{訓練種類: [樣板…]}（內建 engine/tab_train.npz＋learned 的；樣板＝TRAIN_BOX 那塊的 name_feat 四邊各裁 2／3 像素）"""
    global _TRAIN
    if _TRAIN is None or reload:
        import paths
        out = defaultdict(list)
        for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), TRAIN_FILE), os.path.join(paths.LEARNED, TRAIN_FILE)):
            if not os.path.exists(p):
                continue
            try:
                z = np.load(p)
            except (OSError, ValueError):
                continue
            for k in z.files:
                parts = k.split('|')
                if len(parts) >= 2 and parts[0] == 'train':
                    out[parts[1]].append(z[k].astype(np.float32))
        _TRAIN = dict(out)
    return _TRAIN


def train_feat(crop):
    """TRAIN_BOX 那塊 → name_feat（字的亮度，跟顏色無關）"""
    return name_feat(crop)


def match_train(f, templates=None):
    """訓練種類那塊的 train_feat → (名字 或 None（認不出來）, 分數, 每段最低)；空的（沒有訓練）→ ('', 1, 1)"""
    if f.max() < 0.3:
        return '', 1.0, 1.0
    best = (None, 0.0, 0.0)
    for name, ts in (train_templates() if templates is None else templates).items():
        for t in ts:
            if f.shape[0] < t.shape[0] or f.shape[1] < t.shape[1]:
                continue
            r = cv2.matchTemplate(f, t, cv2.TM_CCOEFF_NORMED)
            _, sc, _, (x, y) = cv2.minMaxLoc(r)
            st = _strip_min(f[y:y + t.shape[0], x:x + t.shape[1]], t)
            if sc + st > best[1] + best[2]:
                best = (name, float(sc), float(st))
    if best[0] is None or best[1] < TRAIN_MIN or best[2] < TRAIN_STRIP_MIN:
        return None, best[1], best[2]
    return best


def training(frame, who='batter', ui_scale=1.0):
    """TAB 右下那張卡（who：batter／pitcher）的訓練種類（v2.0.64）→ 名字、''（沒有）、'?'（認不出來）"""
    box = TRAIN_BOX if who == 'batter' else _up(TRAIN_BOX)
    c = _crop_br(frame, box, ui_scale)
    if c is None:
        return '?'
    name = match_train(train_feat(c))[0]
    return '?' if name is None else name


POT_GAP = (1812, 945, 1817, 957)     # 左右兩個牌子中間的縫：有牌子的顏色＝只有一個、放中間
POT_GAP_EDGES = ((1812, 944, 1817, 946), (1812, 956, 1817, 958))   # v2.0.66：只看縫的上下緣（字的上面、下面）——
#   中間那個牌子的名字長（變化球達人）時字會蓋住縫，整塊只剩 0.37 是牌子的顏色 → 以前當成左右兩個、兩邊又都不到 → 漏掉
POT_MIN = 0.25                       # 牌子那塊有幾成是牌子的顏色（綠、紫）才算有（v2.0.66：0.4 → 0.25——發亮的紫色牌子存成 jpg 只剩 0.34；
#                                      先用縫的上下緣決定是不是中間一個，左右兩個那種沒有牌子的那邊幾乎是 0）


def _badge_frac(c):
    if c is None or c.size == 0:
        return 0.0
    h = cv2.cvtColor(c, cv2.COLOR_BGR2HSV).astype(int)
    hh = h[..., 0]
    m = (h[..., 1] > 100) & (h[..., 2] > 80) & (((hh >= 30) & (hh <= 50)) | ((hh >= 120) & (hh <= 155)))
    return float(m.mean())


def pot_slots(frame, who='batter', ui_scale=1.0):
    """潛能牌子（v2.0.64，先收集看圖標、還沒讀字）→ [(位置 L／R／C, 那塊小圖)]：中間的縫有牌子的顏色＝只有一個放中間（C），
    不然看左右兩個各有沒有。12/10 那場：打者卡多是兩個（綠＋紫）、投手卡多是中間一個（傳說、Z大師、變化球達人）。"""
    up = (lambda b: b) if who == 'batter' else _up
    if np.mean([_badge_frac(_crop_br(frame, up(b), ui_scale)) for b in POT_GAP_EDGES]) > 0.5:
        c = _crop_br(frame, up(POT_BOXES['C']), ui_scale)
        return [('C', c)] if _badge_frac(c) >= POT_MIN else []
    out = []
    for k in ('L', 'R'):
        c = _crop_br(frame, up(POT_BOXES[k]), ui_scale)
        if _badge_frac(c) >= POT_MIN:
            out.append((k, c))
    return out


# 潛能的字（v2.0.66）：12/14 桌機收的 1,030 組牌子（pot_b 660、pot_p 370）Claude 看圖標了 178 種名字
#   （快速傳球、內野本能、變化球大師、飛身撲球大師、安打大師、傳說、賽揚…；外籍卡有英文的 Phillip、The Judge、No.35…）
#   → tests/baseline/tab/pots/ → tools/dev/build_tab_pots.py 做 engine/tab_pots.npz。
#   字是白的（有的會發亮變黃，像是潛能正在作用的動畫，同一張卡不一定每次都黃 → 不記）；牌子綠色或紫色（記下來）。
#   比法跟訓練種類一樣（整個名字＋每 12 像素一段），只是亮度改成「R、G 取小的」（綠底、紫底都低，白字、黃字都高），
#   而且只有兩個字的名字整個看很像（賽揚／毒瘤／傳說 0.96～0.97）→ 每一段 ≥ POT_STRIP_MIN、贏第二名 POT_LEAD 才算。
POT_FILE = 'tab_pots.npz'
POT_TRIM = 3                         # 樣板四邊各裁幾像素（可以在牌子裡上下左右移動對齊）
POT_MIN_SC, POT_STRIP_MIN, POT_LEAD = 0.88, 0.80, 0.03   # 拿掉自己考 956 張：認得 841、0 認錯；拿掉那個名字全部的樣板（沒看過的名字）0 認錯
_POTS = None


def pot_feat(c):
    """潛能牌子那塊 → 字的亮度（0～1）：每一點 R、G 取小的，照這塊的底色（中位數）和最亮的字（97%）拉開"""
    v = np.minimum(c[..., 1], c[..., 2]).astype(np.float32)
    bg, hi = float(np.median(v)), float(np.percentile(v, 97))
    return np.clip((v - bg - 10) / max(hi - bg - 10, 20), 0, 1)


def pot_template(f):
    return f[POT_TRIM:-POT_TRIM, POT_TRIM:-POT_TRIM]


def pot_templates(reload=False):
    """{潛能: [樣板…]}（內建 engine/tab_pots.npz＋learned 的）"""
    global _POTS
    if _POTS is None or reload:
        import paths
        out = defaultdict(list)
        for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), POT_FILE), os.path.join(paths.LEARNED, POT_FILE)):
            if not os.path.exists(p):
                continue
            try:
                z = np.load(p)
            except (OSError, ValueError):
                continue
            for k in z.files:
                parts = k.split('|')
                if len(parts) >= 2 and parts[0] == 'pot':
                    out[parts[1]].append(z[k].astype(np.float32))
        _POTS = dict(out)
    return _POTS


def match_pot(f, templates=None):
    """潛能牌子的 pot_feat → (名字 或 None（認不出來）, 分數, 每段最低)"""
    best = {}
    for name, ts in (pot_templates() if templates is None else templates).items():
        for t in ts:
            if f.shape[0] < t.shape[0] or f.shape[1] < t.shape[1]:
                continue
            r = cv2.matchTemplate(f, t, cv2.TM_CCOEFF_NORMED)
            _, sc, _, (x, y) = cv2.minMaxLoc(r)
            if sc < POT_MIN_SC - 0.1:
                continue
            st = _strip_min(f[y:y + t.shape[0], x:x + t.shape[1]], t)
            if name not in best or sc + st > sum(best[name]):
                best[name] = (float(sc), float(st))
    if not best:
        return None, 0.0, 0.0
    order = sorted(best.items(), key=lambda kv: -sum(kv[1]))
    name, (sc, st) = order[0]
    lead = sc + st - (sum(order[1][1]) if len(order) > 1 else 0.0)
    if sc < POT_MIN_SC or st < POT_STRIP_MIN or lead < POT_LEAD:
        return None, sc, st
    return name, sc, st


def pot_color(c):
    """牌子的顏色：綠／紫（''＝看不出來）"""
    if c is None or c.size == 0:
        return ''
    h = cv2.cvtColor(c, cv2.COLOR_BGR2HSV).astype(int)
    hh = h[..., 0]
    sat = (h[..., 1] > 100) & (h[..., 2] > 80)
    g, p = int((sat & (hh >= 30) & (hh <= 50)).sum()), int((sat & (hh >= 120) & (hh <= 155)).sum())
    if max(g, p) < 0.2 * c.shape[0] * c.shape[1]:
        return ''
    return '綠' if g > p else '紫'


def potentials(frame, who='batter', ui_scale=1.0, templates=None):
    """TAB 右下那張卡的潛能（v2.0.66）→「快速傳球:綠|飛身撲球大師:紫」（左到右；投手卡常是中間一個「傳說:綠」）；
    認不出來的名字寫 ?（「?:紫」），沒有牌子 ''"""
    out = []
    for _, c in pot_slots(frame, who, ui_scale):
        name = match_pot(pot_feat(c), templates)[0]
        out.append(f"{name or '?'}:{pot_color(c)}")
    return '|'.join(out)


def pot_names(s):
    """「快速傳球:綠|?:紫」→ ['快速傳球', '?']"""
    return [x.split(':')[0] for x in (s or '').split('|') if x]


def batter(frame, ui_scale=1.0, lossy=False):
    """TAB 畫面右下的打者卡：{'power','hit','speed','arm','defense'：等級, 'wx'：卡的天氣}；不是 TAB 畫面回傳 None。
    lossy：直播／jpg（藍色的天氣圖示不認，見 card_weather）"""
    if hand(frame, 'batter', ui_scale) is None:      # 標題列的「右投／左投」讀得到＝打者卡在
        return None
    out = {k: grade_of(_crop_br(frame, b, ui_scale)) for k, b in GRADE_CELLS.items()}
    out['wx'] = card_weather(_crop_br(frame, WX_BOX, ui_scale), lossy)
    out['wx2'] = second_weather(_crop_br(frame, WX2_BOX, ui_scale), lossy)
    out['train'] = training(frame, 'batter', ui_scale)
    out['pot'] = potentials(frame, 'batter', ui_scale)
    return out


# 投手卡（v2.0.44）：Pitcher 卡跟 Batter 卡同一種排版，整個往上 164 像素（標題列「投」字 y 749 vs 913）。
# 卡圖右上一樣是卡的天氣；第一行是體力、控球的等級（看顏色；白／灰字＝上以下，讀成 ''）。
# 下面三行是這張卡的球種和等級（名字也是同一個顏色），哪一格是哪個球種要認字，還沒做。
# 使用者 12/11：位移跟集氣、體力、天氣相剋、卡片等級有關 → 每一球記這張卡的天氣，配這局的天氣看轉多少。
PIT_DY = -164
PIT_FIELDS = ('pit_sta', 'pit_ctl', 'pit_wx', 'pit_train', 'pit_pot')


def _up(b):
    return (b[0], b[1] + PIT_DY, b[2], b[3] + PIT_DY)


def pitcher(frame, ui_scale=1.0, lossy=False):
    """TAB 畫面右下的投手卡：{'sta'：體力等級, 'ctl'：控球等級, 'wx'：卡的天氣}；讀不到 Pitcher 標題列回傳 None。
    12/10 那場 30 張 TAB：謝長亨（傳說）陰 最上／最上 20 張、17 史博威 雪 最上／最上、另外兩張卡 晴、陰。lossy（jpg）藍色的不認"""
    if hand(frame, 'pitcher', ui_scale) is None:
        return None
    return {'sta': grade_of(_crop_br(frame, _up(GRADE_CELLS['power']), ui_scale)),
            'ctl': grade_of(_crop_br(frame, _up(GRADE_CELLS['hit']), ui_scale)),
            'wx': card_weather(_crop_br(frame, _up(WX_BOX), ui_scale), lossy),
            'train': training(frame, 'pitcher', ui_scale),
            'pot': potentials(frame, 'pitcher', ui_scale)}


def pit_key(p):
    return (p.get('sta') or '', p.get('ctl') or '', p.get('wx') or '', p.get('train') or '', p.get('pot') or '')


def _unknown(v):
    return not v or '?' in str(v)


def pit_vote(votes):
    """一張投手卡每次讀到的 pit_key → 每一欄分開多數決（v2.0.66；以前整組一起比，潛能偶爾讀成 ? 就會整組對不上）：
    讀不到／有 ? 的不算票（全部都是才用它）；多的至少多一倍才算。有一欄讀到兩種、分不出多數（例如天氣 晴 1 次、陰 1 次）
    ＝可能混了兩張卡 → 整張不寫。回傳跟 PIT_FIELDS 一樣長的 tuple（沒有就 ()）"""
    c = votes if isinstance(votes, Counter) else Counter(votes)
    if not c:
        return ()
    out = []
    for i in range(len(PIT_FIELDS)):
        per = Counter()
        for k, n in c.items():
            per[k[i] if i < len(k) else ''] += n
        known = Counter({v: n for v, n in per.items() if not _unknown(v)})
        v = vote(known) if known else vote(per)
        if known and not v:
            return ()
        out.append(v)
    return tuple(out) if any(out) else ()


def fill_pitchers(rows, votes):
    """收尾／補舊資料：每張投手卡讀到的（體力, 控球, 天氣）多數決 → 這張卡的每一球寫 pit_sta、pit_ctl、pit_wx。回傳寫了幾球"""
    n = 0
    for r in rows:
        v = pit_vote(votes.get(r.get('pitcher_id') or '', Counter()))
        if v:
            new = dict(zip(PIT_FIELDS, v))
            if any((r.get(k) or '') != x for k, x in new.items()):
                r.update(new)
                n += 1
    return n


def wx_match(card_wx, inning_wx):
    """卡的天氣跟這局的天氣：same（一樣，數值 +10%）／against（被剋，−10%）／neutral／''（不知道）"""
    if not card_wx or not inning_wx:
        return ''
    if card_wx == inning_wx:
        return 'same'
    return 'against' if COUNTER.get(card_wx) == inning_wx else 'neutral'


# 打者卡的兩個天氣 × 這局的天氣（v2.0.88，工作單 #16）。四種天氣只有兩組相剋（晴⇄陰、雨⇄雪）→
# 第二天氣剛好是剋第一天氣的那個（晴＋陰）：另外兩種天氣的局才「都無關」；
# 第二天氣在另一組（晴＋雪）：每一種天氣都跟其中一個有關，沒有「都無關」的局 → 只能跟自己「第一對到」的局比。
BAT_WX_NAME = {'same': '第一對到', 'half': '第一被剋、第二對到', 'second': '只有第二對到', 'second_against': '只有第二被剋',
               'against': '第一被剋', 'neutral': '都無關'}


def _wx2_unread(r):
    """第二個天氣是空的，但不是「沒有」、是沒讀到：直播（jpg）藍色的雨、雪不認；有兩個潛能的卡都有第二個天氣
    （老兵卡多一個潛能；雲端 12/3～12/24 兩個潛能的 443 種卡只有 2 種是空的，同一張卡別次讀到陰）"""
    return not r.get('bat_wx2') and (str(r.get('source') or '').startswith('video') or len(pot_names(r.get('bat_pot'))) >= 2)


def bat_wx_match(r):
    """這一球打者卡的兩個天氣跟這局的天氣 → BAT_WX_NAME 的其中一個；不知道、不能信的 ''：
    第二天氣沒讀到（第一對到的不受影響，照算）、兩個天氣讀到一樣（同一張卡別場讀到 陰＋晴、這場 晴＋晴：多半是第一天氣讀錯）"""
    first = wx_match(r.get('bat_wx'), r.get('weather'))
    if not first or r.get('bat_wx') == r.get('bat_wx2'):
        return ''
    if first == 'same':
        return 'same'
    if _wx2_unread(r):
        return ''
    second = wx_match(r.get('bat_wx2'), r.get('weather'))
    if first == 'against':
        return 'half' if second == 'same' else 'against'
    return {'same': 'second', 'against': 'second_against'}.get(second, 'neutral')


def card_key(b):
    """打者卡的「長相」：五項等級＋卡的天氣（同一隊裡幾乎每張卡都不一樣；還沒讀名字條之前先用它分卡）"""
    if not b:
        return ''
    return '/'.join(b.get(k) or '?' for k in GRADE_CELLS) + '|' + (b.get('wx') or '?')


# 打者卡 → 每一球（這個打席的球都寫同一張卡）
BAT_FIELDS = ('bat_power', 'bat_hit', 'bat_speed', 'bat_arm', 'bat_def', 'bat_wx', 'bat_wx2', 'bat_train', 'bat_pot')
BAT_NEXT_SEC = 60.0      # TAB 之後多久內的第一球才算同一個打席


def bat_fields(b):
    """batter() → 每一球要寫的欄位"""
    return {'bat_power': b.get('power', ''), 'bat_hit': b.get('hit', ''), 'bat_speed': b.get('speed', ''),
            'bat_arm': b.get('arm', ''), 'bat_def': b.get('defense', ''), 'bat_wx': b.get('wx', ''), 'bat_wx2': b.get('wx2', ''),
            'bat_train': b.get('train', ''), 'bat_pot': b.get('pot', '')}


def _num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def pa_groups(rows):
    """照時間排好的球 → 一個一個打席（球數 0-0 開始新的打席；換半局也是）。球數讀不到的跟著上一球"""
    out, cur, key = [], [], None
    for r in rows:
        k = (r.get('game') or '', r.get('inning') or '', r.get('half') or '')
        new = _num(r.get('balls')) == 0 and _num(r.get('strikes')) == 0
        if cur and (new or (k != key and all(k) and all(key))):
            out.append(cur)
            cur = []
        cur.append(r)
        key = k if all(k) else key
    if cur:
        out.append(cur)
    return out


def fill_batters(rows, reads):
    """reads：[(時間, bat_fields)]——TAB 畫面在打擊畫面（看得到好球帶白框）時讀到的打者卡。
    每一個讀到的算給它之後 BAT_NEXT_SEC 秒內第一球的那個打席，那個打席每一球都寫（一個打席讀到不一樣的就不寫）。回傳寫了幾球"""
    rs = sorted(rows, key=lambda r: float(r.get('unix_time') or 0))
    groups = pa_groups(rs)
    start = [(float(g[0].get('unix_time') or 0), float(g[-1].get('unix_time') or 0), i) for i, g in enumerate(groups)]
    got = {}
    for t, f in sorted(reads, key=lambda x: x[0]):
        for t0, t1, i in start:
            if t1 >= t and t0 <= t + BAT_NEXT_SEC:
                got.setdefault(i, []).append(f)
                break
    n = 0
    for i, fs in got.items():
        f = _merge_reads(fs)
        if f is None:
            continue
        for r in groups[i]:
            if any(r.get(k) != f.get(k, '') for k in BAT_FIELDS):
                r.update(f)
                n += 1
    return n


def _merge_reads(fs):
    """同一個打席讀到好幾次打者卡 → 一份（v2.0.66）：讀不到／有 ? 的那次不算（潛能的牌子有閃光特效時偶爾讀成 ?）；
    讀到的有兩種不一樣的＝不是同一張卡（換代打…），回傳 None 不寫"""
    out = {}
    for k in set().union(*fs):
        vals = [x.get(k, '') for x in fs]
        known = {v for v in vals if not _unknown(v)}
        if len(known) > 1:
            return None
        out[k] = known.pop() if known else Counter(vals).most_common(1)[0][0]
    return out


SIZE_MIN_CARDS, SIZE_MIN_BALLS = 3, 10      # 比框的大小：一組至少幾張卡、幾球才寫 %（不到就寫「球數不夠」）


def size_lines(rows, mine=None, top=8):
    """你的框（出手前量到的寬×高，好球帶＝1）跟打者卡的兩個天氣（v2.0.41；v2.0.88 加第二天氣，分組見 bat_wx_match）。
    要比同一張卡：用「五項等級＋兩個天氣＋訓練種類」當同一張卡（同一隊常有好幾張卡等級一樣，例如 12/10 林立 和 林智平，天氣不同就分得開），
    只算放框（四個角是白色的；縮框、顏色看不出來的不算——你天氣對到時常縮框，混進來會看起來變小）、
    只算兩好球前（同一張卡同一種天氣，兩好球前每次幾乎一樣大（差不到 0.03）；兩好球時會有 0.89、1.00、1.15 好幾種）。
    前兩行：每一組比「兩個都無關」、比自己「第一對到」大多少（每張卡比自己，用球數少的那邊當權重平均；太少寫球數不夠）；
    接著每張卡每一種天氣（球最多的前 top 張：無關的兩種天氣常常不一樣大，要分開看）；沒有算的球；最後縮框。mine(r)：這球是不是你打擊"""
    import math
    from collections import defaultdict as dd

    def f(v):
        try:
            return float(v) if v not in ('', None) else None
        except (TypeError, ValueError):
            return None

    def med(xs):
        xs = sorted(x for x in xs if x)
        return xs[len(xs) // 2] if xs else None
    g = dd(lambda: dd(list))         # 卡 → (哪一組, 這局的天氣) → [(寬, 高)]
    shrink, white = [], []
    unread = twin = 0
    for r in rows:
        if mine is not None and not mine(r):
            continue
        w, h = f(r.get('mybox_w')), f(r.get('mybox_h'))
        if not w:
            continue
        if r.get('mybox_color') == 'yellow':
            shrink.append((w, h))
            continue
        if r.get('mybox_color') != 'white':
            continue
        white.append((w, h))
        if not r.get('bat_power') or not wx_match(r.get('bat_wx'), r.get('weather')) or _num(r.get('strikes')) == 2:
            continue
        m = bat_wx_match(r)
        if not m:
            same = r.get('bat_wx') == r.get('bat_wx2')
            twin, unread = twin + same, unread + (not same)
            continue
        g['/'.join(r.get(k) or '?' for k in BAT_FIELDS[:5]) + '・' + r['bat_wx'] + ('＋' + r['bat_wx2'] if r.get('bat_wx2') else '')
          + ('・' + r['bat_train'] if r.get('bat_train') not in (None, '', '?') else '')][(m, r['weather'])].append((w, h))   # 訓練種類也一樣才算同一張卡（v2.0.65）

    def widths(v, m):
        return [x[0] for (m2, _), xs in v.items() if m2 == m for x in xs]

    def versus(m, base):
        """每張卡：m 這一組比 base 那一組（寬的中位數相除）→「寬 +7%（7 張卡、56 球）」；沒有卡可以比 None"""
        acc = []
        for v in g.values():
            a, b = widths(v, m), widths(v, base)
            if a and len(b) >= 2:
                acc.append((math.log(med(a) / med(b)), min(len(a), len(b)), len(a)))
        if not acc:
            return None
        n = sum(x[2] for x in acc)
        size = f'（{len(acc)} 張卡、{n} 球）'
        if len(acc) < SIZE_MIN_CARDS or n < SIZE_MIN_BALLS:
            return '球數不夠' + size
        pct = 100 * (math.exp(sum(x[0] * x[1] for x in acc) / sum(x[1] for x in acc)) - 1)
        return f'寬 {pct:+.0f}%' + size

    out = []
    for base, label in (('neutral', '兩個都無關'), ('same', '第一對到')):
        parts = [(BAT_WX_NAME[m], versus(m, base)) for m in BAT_WX_NAME if m != base and not (base == 'same' and m == 'neutral')]
        parts = [f'{n} {t}' for n, t in parts if t]
        if parts:
            out.append(f'放框（同一張卡比自己、兩好球前）比「{label}」：' + '；'.join(parts))
    order = list(BAT_WX_NAME)
    for key in sorted(g, key=lambda k: -sum(len(x) for x in g[k].values()))[:top]:
        parts = []
        for (m, wx), xs in sorted(g[key].items(), key=lambda kv: (order.index(kv[0][0]), '晴陰雨雪'.find(kv[0][1]))):
            hh = med([x[1] for x in xs])
            parts.append(f"{wx}（{BAT_WX_NAME[m]}）{len(xs)} 球 {med([x[0] for x in xs]):.2f}" + (f"×{hh:.2f}" if hh else ''))
        out.append(f"  {key}：" + '｜'.join(parts))
    if unread or twin:
        out.append('沒有算：' + '、'.join(([f'第二天氣沒讀到 {unread} 球'] if unread else [])
                                      + ([f'兩個天氣讀到一樣 {twin} 球（多半是第一天氣讀錯）'] if twin else [])))
    if shrink and white:
        out.append(f"縮框（四個角黃色）{len(shrink)} 球：寬 {med([x[0] for x in shrink]):.2f}，放框 {len(white)} 球 {med([x[0] for x in white]):.2f}")
    return out


# 潛能 × 框的大小（v2.0.67，P4-4）。效果是知識庫查到的（PTT 潛力總整理、官方；還沒在懷舊服驗證）→ 拿你的框驗證。
# 哪些潛能在哪種卡（v2.0.69；使用者 12/15：最佳狀態只有投手有，有些潛能只有投手或只有打者會有）：12/14 桌機標好的牌子
# （tests/baseline/tab/pots/labels.csv，1,013 組）最佳狀態（讀到 1,151 次）、晴天達人（48）、陰天達人（18）都只在投手卡；
# 調整狀態 投手卡 278、打者卡 28；傳說兩種都有；鐵人、熱情、雨天達人、雪天達人沒看過。
# → 打者（框的大小）只驗證相剋那幾個；最佳狀態、X天達人改在投手卡驗證（movement.pot_weather_lines）
POT_WX_BOOST = ('最佳狀態',)                    # 投手卡：天氣加成 +50%（10% → 15%）
POT_WX_GUARD = ('調整狀態', '鐵人', '熱情')      # 天氣相剋效果減少 50%／70%、天氣影響減少 70% → 被剋時影響應該小一點
POT_WX_FAN = {'晴天達人': '晴', '陰天達人': '陰', '雨天達人': '雨', '雪天達人': '雪'}   # 那種天氣能力 +5%（懷舊服看到的都在投手卡）
POT_MIN_BALLS = 2       # 一張卡在一種天氣（對到／無關／被剋）至少幾球才算


def _bat_pots(r):
    """這一球打者卡的潛能名字（讀不到的 ? 不算）；沒讀到潛能 None"""
    s = r.get('bat_pot')
    if not s:
        return None
    names = {n for n in pot_names(s) if n and n != '?'}
    return names or None


def pot_size_lines(rows, mine=None, top=8, min_cards=2):
    """你的框（出手前量到的寬，只算放框）× 打者卡的潛能（v2.0.67）：
    ① 天氣的潛能（同一張卡比自己，跟 size_lines 一樣）：有「調整狀態／鐵人／熱情」的卡被剋時小多少 vs 沒有的卡；
       「晴天達人」這種：那種天氣的局（卡的天氣無關時）比其他天氣的局（懷舊服看到的都在投手卡，打者卡有才會列）。
       最佳狀態只有投手卡有（v2.0.69，使用者 12/15），改在投手卡驗證（movement.pot_weather_lines）。
    ② 其他潛能：天氣無關的局，有這個潛能的卡 vs 力量、打擊等級一樣、沒有這個潛能的卡（不同的卡比，只供參考）。
    同一張卡＝五項等級＋卡的天氣＋訓練種類＋潛能都一樣。mine(r)：這球是不是你打擊"""
    import math
    from collections import defaultdict as dd

    def f(v):
        try:
            return float(v) if v not in ('', None) else None
        except (TypeError, ValueError):
            return None

    def med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None

    by = dd(lambda: dd(list))        # 卡 → 天氣對到／無關／被剋 → 寬
    fan = dd(lambda: dd(list))       # 卡 → 這局的天氣（卡的天氣無關的局）→ 寬
    info = {}
    for r in rows:
        if mine is not None and not mine(r):
            continue
        w = f(r.get('mybox_w'))
        pots = _bat_pots(r)
        if not w or r.get('mybox_color') != 'white' or not pots or not r.get('bat_power') or not r.get('bat_wx'):
            continue
        m = wx_match(r.get('bat_wx'), r.get('weather'))
        if not m:
            continue
        key = ('/'.join(r.get(k) or '?' for k in BAT_FIELDS[:5]) + '・' + r['bat_wx'] + '・' + (r.get('bat_train') or '')
               + '・' + '、'.join(sorted(pots)))
        by[key][m].append(w)
        if m == 'neutral':
            fan[key][r.get('weather')].append(w)
        info[key] = (pots, (r.get('bat_power') or '', r.get('bat_hit') or ''))

    def ratios(m):
        """每張卡：天氣 m 比無關（寬的中位數相除）、權重（兩邊球數少的那邊）"""
        out = {}
        for k, v in by.items():
            if len(v.get(m, [])) >= 1 and len(v.get('neutral', [])) >= POT_MIN_BALLS:
                out[k] = (math.log(med(v[m]) / med(v['neutral'])), min(len(v[m]), len(v['neutral'])), len(v[m]))
        return out

    def avg(items):
        if not items:
            return None
        ws = sum(x[1] for x in items)
        return 100 * (math.exp(sum(x[0] * x[1] for x in items) / ws) - 1), len(items), sum(x[2] for x in items)

    def part(label, a):
        return f"{label} {a[0]:+.0f}%（{a[1]} 張卡、{a[2]} 球）" if a else f"{label} 還沒有"

    out = []
    for m, names, what in (('against', POT_WX_GUARD, '被剋比無關'),):      # 最佳狀態只有投手卡有（v2.0.69），打者不比
        rt = ratios(m)
        yes = avg([v for k, v in rt.items() if info[k][0] & set(names)])
        no = avg([v for k, v in rt.items() if not info[k][0] & set(names)])
        if yes:
            out.append(f"{'／'.join(names)}：{what} 寬 " + part('有的卡', yes) + '；' + part('沒有的卡', no))
    for pot, wx in POT_WX_FAN.items():
        acc = []
        for k, v in fan.items():
            if pot in info[k][0] and len(v.get(wx, [])) >= 1:
                other = [x for w2, xs in v.items() if w2 != wx for x in xs]
                if len(other) >= POT_MIN_BALLS:
                    acc.append((math.log(med(v[wx]) / med(other)), min(len(v[wx]), len(other)), len(v[wx])))
        a = avg(acc)
        if a:
            out.append(f"{pot}：{wx}天的局比其他天氣的局 寬 {a[0]:+.0f}%（{a[1]} 張卡、{a[2]} 球；卡的天氣無關的局）")
    # ② 其他潛能：天氣無關的局，跟力量、打擊等級一樣、沒有這個潛能的卡比
    base = {k: (med(v['neutral']), len(v['neutral'])) for k, v in by.items() if len(v.get('neutral', [])) >= POT_MIN_BALLS}
    skip = set(POT_WX_GUARD) | set(POT_WX_FAN)
    allp = Counter(p for k in base for p in info[k][0] if p not in skip)
    res = []
    for p, nc in allp.items():
        if nc < min_cards:
            continue
        acc, ncards, nballs, others = [], 0, 0, set()
        for k, (w, n) in base.items():
            if p not in info[k][0]:
                continue
            peers = [(w2, n2) for k2, (w2, n2) in base.items() if p not in info[k2][0] and info[k2][1] == info[k][1]]
            if not peers:
                continue
            others |= {k2 for k2, _ in base.items() if p not in info[k2][0] and info[k2][1] == info[k][1]}
            pw = med([x[0] for x in peers])
            acc.append((math.log(w / pw), min(n, sum(x[1] for x in peers)), n))
            ncards += 1
            nballs += n
        if ncards >= min_cards:
            ws = sum(x[1] for x in acc)
            res.append((ncards, p, 100 * (math.exp(sum(x[0] * x[1] for x in acc) / ws) - 1), nballs, len(others)))
    if res:
        out.append('其他潛能（天氣無關的局；跟力量、打擊等級一樣、沒有這個潛能的卡比，不同的卡比只供參考）：')
        for ncards, p, pct, nballs, no in sorted(res, key=lambda x: (-x[0], -x[3]))[:top]:
            out.append(f"  {p}：寬 {pct:+.0f}%（有的 {ncards} 張卡 {nballs} 球 vs 沒有的 {no} 張卡）")
    return out


GRADE_SEQ = ('下', '中', '上', '最上', '超上', '極上')


def grade_size_lines(rows, mine=None, min_balls=2):
    """你的框（出手前量到的寬×高）× 打者卡的力量、打擊等級（v2.0.68，P4-4）：只算天氣無關的局（天氣對到／被剋會差 ±5%），
    每張卡先取中位數，再照「力量 × 打擊」分格（每格＝那幾張卡的中位數）；放框、縮框分開。
    第一行：力量一樣、打擊高一級 vs 打擊一樣、力量高一級，寬差多少（相鄰兩格比、用兩邊卡數少的當權重）。
    12/15 桌機：列出的 8 張卡打擊 超上 0.98～1.01、打擊 最上（力量 超上）0.86～0.88 → 看是打擊還是力量在決定框的大小"""
    import math
    from collections import defaultdict as dd

    def f(v):
        try:
            return float(v) if v not in ('', None) else None
        except (TypeError, ValueError):
            return None

    def med(xs):
        xs = sorted(x for x in xs if x is not None)
        return xs[len(xs) // 2] if xs else None

    def rank(g):
        return GRADE_SEQ.index(g) if g in GRADE_SEQ else -1

    cards = dd(lambda: {'white': [], 'yellow': []})
    info = {}
    for r in rows:
        if mine is not None and not mine(r):
            continue
        col, w = r.get('mybox_color'), f(r.get('mybox_w'))
        if col not in ('white', 'yellow') or not w or not r.get('bat_power') or not r.get('bat_hit'):
            continue
        if wx_match(r.get('bat_wx'), r.get('weather')) != 'neutral':
            continue
        pots = _bat_pots(r) or set()
        key = ('/'.join(r.get(k) or '?' for k in BAT_FIELDS[:5]) + '・' + r['bat_wx'] + '・' + (r.get('bat_train') or '')
               + '・' + '、'.join(sorted(pots)))
        cards[key][col].append((w, f(r.get('mybox_h'))))
        info[key] = (r['bat_power'], r['bat_hit'])
    out = []
    for col, label in (('white', '放框'), ('yellow', '縮框')):
        cell = dd(list)            # (力量, 打擊) → [(寬, 高, 球數)]
        for k, v in cards.items():
            xs = v[col]
            if len(xs) >= min_balls:
                cell[info[k]].append((med([x[0] for x in xs]), med([x[1] for x in xs]), len(xs)))
        if not cell:
            continue
        cw = {k: med([x[0] for x in v]) for k, v in cell.items()}

        def step(axis):
            acc = []
            for (p, h), w in cw.items():
                for (p2, h2), w2 in cw.items():
                    same, a, b = (p == p2, rank(h), rank(h2)) if axis == 'hit' else (h == h2, rank(p), rank(p2))
                    if same and a >= 0 and b == a + 1:
                        acc.append((math.log(w2 / w), min(len(cell[(p, h)]), len(cell[(p2, h2)]))))
            if not acc:
                return None
            ws = sum(x[1] for x in acc)
            return 100 * (math.exp(sum(x[0] * x[1] for x in acc) / ws) - 1), len(acc)

        sh, sp = step('hit'), step('power')
        head = f'{label}（天氣無關的局；每格＝那幾張卡的中位數，括號＝幾張卡、幾球）'
        tail = []
        if sh:
            tail.append(f"力量一樣、打擊高一級 寬 {sh[0]:+.0f}%（{sh[1]} 組）")
        if sp:
            tail.append(f"打擊一樣、力量高一級 寬 {sp[0]:+.0f}%（{sp[1]} 組）")
        out.append(head + ('：' + '；'.join(tail) if tail else '：'))
        for p in sorted({p for p, _ in cell}, key=rank):
            parts = []
            for h in sorted({h for pp, h in cell if pp == p}, key=rank):
                v = cell[(p, h)]
                hh = med([x[1] for x in v])
                parts.append(f"打擊 {h} {cw[(p, h)]:.2f}" + (f"×{hh:.2f}" if hh else '') + f"（{len(v)} 張、{sum(x[2] for x in v)} 球）")
            out.append(f"  力量 {p}：" + '｜'.join(parts))
    return out


# ---------------------------------------------------------------
# 投手卡的球種表（v2.0.52，P4-8）：體力／控球下面三行、每行左右兩格，最多 6 個球種。
# 每一格＝球種名字（靠左）＋等級（置中在固定位置）；名字和等級同一個顏色：下 白、中 青、上 金、最上 紅、超上 黃、極上 紫。
# 名字：UI 固定像素 → 「亮度」（三個顏色最大的那個，跟顏色無關）在固定的窗裡跟樣板比（上下左右差 2 像素也行）。
#   12/10 那場 5 張投手卡（28 格、16 種名字）拿掉自己那張考：認得的名字 0.99 以上，不同的名字最高 0.92（H-二縫 vs V-二縫，
#   只差第一個字母）→ 整個名字 ≥ NAME_MIN、每一小段（約一個字寬）≥ NAME_STRIP_MIN、贏第二名 NAME_GAP 才算，不然留 '?'。
#   放大 1.75 倍、存成 jpg 也一樣分得開（jpg 認得的最低 0.94／每段 0.85，不同的名字每段最高 0.79）。
# 樣板：engine/tab_names.npz（tools/dev/build_tab_names.py 從 tests/baseline/tab 標好的做）＋ learned\tab_names.npz
#   （這台電腦／雲端學到的：tools/dev/add_tab_names.py 手動加，或收尾時 auto_label 照「這張卡投過的球種」自動補）。
MENU_ROWS = (831, 851, 872)          # 三行球種的上緣（1920 畫面；體力／控球那行在 811）
MENU_COLS = (1733, 1819)             # 左、右兩格名字的左緣
MENU_GRADE = (1789, 1875)            # 左、右兩格等級字那塊的左緣（等級置中在 1802、1888.5）
NAME_W, NAME_H, MENU_GRADE_W = 58, 16, 28   # 名字的窗只到兩個字的等級（最上）左邊：長名字（強化s-curv）尾巴切掉一點，每次都一樣
NAME_PAD = 2                         # 找名字時窗外多看幾像素（對不準一兩像素也行）
NAME_LO, NAME_SPAN = 70, 130         # 亮度 70 以下＝底色、200 以上＝字
NAME_MIN, NAME_STRIP_MIN, NAME_GAP = 0.90, 0.80, 0.02
STRIP_W = 12                         # 一小段的寬（約一個中文字）
MENU_MIN_PX = 10                     # 名字的窗裡亮的點少於這個＝這格是空的（只有 5 個球種的卡）
MENU_FIELD = 'pit_menu'              # 每一球寫這張卡的球種表：「四縫線:最上|C-變速:上|…」，認不出來的名字寫 ?
NAMES_FILE = 'tab_names.npz'
NAMES_LOG = 'tab_names_log.json'
_NAMES = None


def slot_box(k, pad=NAME_PAD):
    """第 k 格（0～5：左上、右上、左中、右中、左下、右下）名字＋等級那一塊（1920 畫面，存圖給人看用）"""
    r, c = divmod(k, 2)
    x, y = MENU_COLS[c], MENU_ROWS[r]
    return (x - pad, y - pad, MENU_GRADE[c] + MENU_GRADE_W, y + NAME_H + pad)


def name_feat(img):
    """名字那塊 → 亮度（0～1，跟顏色無關），模糊 0.7"""
    v = img.max(axis=2).astype(np.float32) if img.ndim == 3 else img.astype(np.float32)
    f = np.clip((v - NAME_LO) / NAME_SPAN, 0, 1)
    return cv2.GaussianBlur(f, (0, 0), BLUR)


def _names_paths():
    import paths
    return [os.path.join(os.path.dirname(os.path.abspath(__file__)), NAMES_FILE), os.path.join(paths.LEARNED, NAMES_FILE)]


def name_templates(reload=False):
    """{球種: [樣板…]}（內建＋learned；樣板＝名字的窗 NAME_H×NAME_W 的 name_feat）"""
    global _NAMES
    if _NAMES is None or reload:
        out = defaultdict(list)
        for p in _names_paths():
            if not os.path.exists(p):
                continue
            try:
                z = np.load(p)
            except (OSError, ValueError):
                continue
            for k in z.files:
                parts = k.split('|')
                if len(parts) >= 2 and parts[0] == 'name':
                    out[parts[1]].append(z[k].astype(np.float32))
        _NAMES = dict(out)
    return _NAMES


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum() / d) if d > 1e-6 else 0.0


def _strip_min(win, t):
    """對齊之後一小段一小段比（只差一個字母的名字整體很像，那一段不像）"""
    out = 1.0
    for x0 in range(0, t.shape[1], STRIP_W):
        a, b = win[:, x0:x0 + STRIP_W], t[:, x0:x0 + STRIP_W]
        if a.max() < 0.3 and b.max() < 0.3:
            continue
        out = min(out, _ncc(a, b))
    return out


def match_name(f, templates=None):
    """名字那塊（name_feat，四邊各多 NAME_PAD）→ (球種 或 '', 整個名字的分數, 每段最低, 第二名的分數, 第二名)"""
    tp = name_templates() if templates is None else templates
    best = []
    for name, ts in tp.items():
        top = (-1.0, None)
        for t in ts:
            if f.shape[0] < t.shape[0] or f.shape[1] < t.shape[1]:
                continue
            r = cv2.matchTemplate(f, t, cv2.TM_CCOEFF_NORMED)
            _, s, _, loc = cv2.minMaxLoc(r)
            if s > top[0]:
                top = (float(s), (loc, t))
        if top[1] is not None:
            best.append((top[0], name, top[1]))
    if not best:
        return '', 0.0, 0.0, 0.0, ''
    best.sort(key=lambda x: -x[0])
    s, name, ((x, y), t) = best[0]
    s2, n2 = (best[1][0], best[1][1]) if len(best) > 1 else (0.0, '')
    st = _strip_min(f[y:y + t.shape[0], x:x + t.shape[1]], t)
    ok = s >= NAME_MIN and st >= NAME_STRIP_MIN and s - s2 >= NAME_GAP
    return (name if ok else ''), s, st, s2, n2


def slot_grade(cell):
    """等級字那塊的顏色 → 下（白）／中（青）／上（金）／最上（紅）／超上（黃）／極上（紫）；空的或看不出來 ''"""
    if cell is None or cell.size == 0:
        return ''
    hsv = cv2.cvtColor(cell, cv2.COLOR_BGR2HSV).astype(int)
    m = hsv[..., 2] > 140
    if int(m.sum()) < 8:
        return ''
    if float(np.median(hsv[..., 1][m])) < 60:
        return '下'
    m &= hsv[..., 1] > 90
    if int(m.sum()) < 8:
        return ''
    hue = hsv[..., 0][m]
    med = float(np.median(np.where(hue >= 165, hue - 180, hue)))
    for lo, hi, g in ((-15, 7, '最上'), (10, 23, '上'), (24, 38, '超上'), (80, 105, '中'), (130, 165, '極上')):
        if lo <= med <= hi:
            return g
    return ''


def pitch_menu(frame, ui_scale=1.0, lossy=False, detail=False, templates=None):
    """TAB 畫面右下投手卡的球種表 → [{'name': 球種 或 '', 'grade': 等級, 'score', 'strip'}…]（照順序，空的格不列）；
    讀不到 Pitcher 標題列回傳 None。detail=True 每格多給 'feat'（名字那塊，auto_label、存樣板用）和 'k'（第幾格）"""
    if hand(frame, 'pitcher', ui_scale) is None:
        return None
    out = []
    for k in range(6):
        r, c = divmod(k, 2)
        x, y = MENU_COLS[c], MENU_ROWS[r]
        win = _crop_br(frame, (x - NAME_PAD, y - NAME_PAD, x + NAME_W + NAME_PAD, y + NAME_H + NAME_PAD), ui_scale)
        if win is None:
            continue
        f = name_feat(win)
        if int((f > 0.5).sum()) < MENU_MIN_PX:
            continue
        name, s, st, s2, n2 = match_name(f, templates)
        slot = {'name': name, 'grade': slot_grade(_crop_br(frame, (MENU_GRADE[c], y, MENU_GRADE[c] + MENU_GRADE_W,
                                                                   y + NAME_H), ui_scale)),
                'score': round(s, 3), 'strip': round(st, 3)}
        if detail:
            slot.update(feat=f, k=k, second=n2, score2=round(s2, 3))
        out.append(slot)
    return out


def menu_ready(menu):
    """球種表讀好了：每一格都看得出等級的顏色（TAB 剛跳出來、卡片還在淡入時顏色不夠亮，等級讀成空的、名字也可能認不出來；
    12/11 筆電電腦場有一次這樣，v2.0.54 起這種不算、下一張再讀）"""
    return bool(menu) and all(s.get('grade') for s in menu)


def menu_str(menu):
    """pitch_menu 的結果 → 「四縫線:最上|C-變速:上|…」（認不出來的名字寫 ?）"""
    return '|'.join(f"{s.get('name') or '?'}:{s.get('grade') or ''}" for s in (menu or ()))


# 名字改過的（以前存的球種表照新的名字讀）：v2.0.63 12/13 標錯的「憲」其實是「豪」（Gemini 從字卡讀到兩次豪哥螺旋）
RENAMED = {'憲哥螺旋': '豪哥螺旋', '小憲曲球': '小豪曲球'}


def parse_menu(s):
    """「四縫線:最上|…」→ [(球種 或 '?', 等級)…]"""
    out = []
    for p in (s or '').split('|'):
        if p:
            n, _, g = p.partition(':')
            out.append((RENAMED.get(n, n), g))
    return out


def menu_vote(c):
    """一張卡讀到的球種表（menu_str 的字串 → 次數）→ 多數決的球種表字串。
    每一格分開投票：認得的名字優先（同一格有一次讀成 ? 不算反對）；格數用最多次的。都沒有回 ''
    等級（顏色）的組合跟最多次的不一樣的讀法不算（別張卡混進來）"""
    if not c:
        return ''
    # 別張卡的球種表混進來（TAB 那時候算成別的投手卡：換局、換投手的時候）：每一格的等級跟最多次的那種組合對不上就不算（v2.0.60）。
    # 12/13 桌機：P0240 第 6 格讀到 40 次認不出來的「羅力指叉（極上）」，被別張卡的「指叉球（超上）」幾次就蓋過去（? 不算反對）
    parsed = [(parse_menu(s), n) for s, n in c.items()]
    sig = Counter()
    for m, n in parsed:
        sig[tuple(g for _, g in m)] += n
    top = max(sig.items(), key=lambda x: (x[1], len(x[0])))[0]
    lens, names, grades = Counter(), defaultdict(Counter), defaultdict(Counter)
    for m, n in parsed:
        if any(g and t and g != t for (_, g), t in zip(m, top)):
            continue
        lens[len(m)] += n
        for i, (nm, g) in enumerate(m):
            if nm and nm != '?':
                names[i][nm] += n
            if g:
                grades[i][g] += n
    L = max(lens.items(), key=lambda x: (x[1], x[0]))[0] if lens else 0
    out = []
    for i in range(L):
        out.append(f"{vote(names[i]) or '?'}:{vote(grades[i])}")
    return '|'.join(out) if L else ''


def fill_menus(rows, votes):
    """收尾／補舊資料：每張投手卡讀到的球種表多數決 → 這張卡的每一球寫 pit_menu。回傳寫了幾球"""
    n = 0
    for r in rows:
        v = menu_vote(votes.get(r.get('pitcher_id') or '', Counter()))
        if v and r.get(MENU_FIELD) != v:
            r[MENU_FIELD] = v
            n += 1
    return n


def menu_of(rows, key=None):
    """所有紀錄：每張卡（預設 predict._card：接好的編號）的球種表 [(球種, 等級)…]（每一球的 pit_menu 多數決）"""
    if key is None:
        import predict
        key = predict._card
    c = defaultdict(Counter)
    for r in rows:
        s, k = r.get(MENU_FIELD), key(r)
        if s and k:
            c[k][s] += 1
    return {k: parse_menu(v) for k, v in ((k, menu_vote(x)) for k, x in c.items()) if v}


def pitch_grade(r):
    """這一球的球種在這張卡的球種表上是什麼等級（沒有球種表、表上沒這個球種 ''）"""
    p = r.get('pitch')
    if not p:
        return ''
    for n, g in parse_menu(r.get(MENU_FIELD)):
        if n == p:
            return g
    return ''


# 自動補樣板：一張卡的球種表只剩一格認不出來，而這張卡（字卡讀到的）投過 ≥ AUTO_MIN_THROWN 球、不在表上的球種只剩一個
# → 那一格就是那個球種。這格至少讀到 AUTO_MIN_READS 次、每次的字形都一樣（≥ AUTO_SAME）；那個球種已經有樣板卻對不上的不補
# （字卡讀錯、這張卡記錯都有可能）。只用比賽當下的畫面（直播 jpg 太糊，做出來的樣板會讓清楚的畫面分不開）。
# 補的寫進 learned\tab_names.npz（key 'name|球種|auto_…'）、learned\tab_names_log.json 記一筆；
# tools/dev/add_tab_names.py --list 列出來、--undo 拿掉。
AUTO_MIN_THROWN, AUTO_MIN_READS, AUTO_SAME = 3, 2, 0.95


def _center(f):
    """name_feat（四邊各多 NAME_PAD）→ 樣板大小（NAME_H×NAME_W）"""
    return f[NAME_PAD:NAME_PAD + NAME_H, NAME_PAD:NAME_PAD + NAME_W].copy()


def auto_candidates(reads, thrown):
    """reads：{卡: [pitch_menu(detail=True)…]}；thrown：{卡: Counter(字卡讀到的球種)}。
    回傳 [(卡, 第幾格, 球種, 樣板, 這格讀到幾次)]（還沒寫進 learned）"""
    tp = name_templates()
    out = []
    for card, ms in reads.items():
        ms = [m for m in ms if m]
        if not ms:
            continue
        by = defaultdict(list)
        for m in ms:
            for s in m:
                by[s['k']].append(s)
        known, unknown = set(), []
        for k, ss in by.items():
            nm = vote(Counter(s['name'] for s in ss if s['name']))
            if nm:
                known.add(nm)
            elif all(not s['name'] for s in ss):
                unknown.append(k)
        if len(unknown) != 1:
            continue
        k = unknown[0]
        ss = by[k]
        if len(ss) < AUTO_MIN_READS:
            continue
        th = thrown.get(card) or Counter()
        cand = [n for n, c in th.items() if c >= AUTO_MIN_THROWN and n not in known and not n.startswith('新球種')]
        many = sum(1 for n, c in th.items() if c >= AUTO_MIN_THROWN and not n.startswith('新球種'))
        if len(cand) != 1 or cand[0] in tp or many > len(by):    # 投過的球種比表上的格子多＝卡記錯或字卡讀錯
            continue
        fs = [_center(s['feat']) for s in ss]
        if min(_ncc(fs[0], x) for x in fs[1:]) < AUTO_SAME:
            continue
        out.append((card, k, cand[0], np.mean(fs, 0).astype(np.float32), len(ss)))
    return out


def _learned_path():
    import paths
    return os.path.join(paths.LEARNED, NAMES_FILE)


def add_templates(items, source='manual', note=''):
    """items：[(球種, 樣板, 標籤)] → 加進 learned\\tab_names.npz（整個檔寫到暫存檔再換掉），log 記一筆。回傳加了幾個"""
    import datetime
    import json
    import paths
    if not items:
        return 0
    p = _learned_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    z = {}
    if os.path.exists(p):
        try:
            with np.load(p) as old:
                z = {k: old[k] for k in old.files}
        except (OSError, ValueError):
            z = {}
    keys = []
    for name, t, tag in items:
        key = f'name|{name}|{tag}'
        z[key] = np.asarray(t, np.float32)
        keys.append(key)
    tmp = p + '.tmp.npz'
    np.savez_compressed(tmp, **z)
    os.replace(tmp, p)
    lp = os.path.join(paths.LEARNED, NAMES_LOG)
    try:
        with open(lp, encoding='utf-8') as f:
            log = json.load(f)
    except (OSError, ValueError):
        log = []
    try:
        import store
        host = store.computer()
    except Exception:
        host = ''
    now = datetime.datetime.now().isoformat(timespec='seconds')
    log += [{'key': k, 'source': source, 'note': note, 'at': now, 'host': host, 'version': paths.version()} for k in keys]
    with open(lp + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=1)
    os.replace(lp + '.tmp', lp)
    name_templates(reload=True)
    return len(keys)


def remove_templates(keys):
    """從 learned\\tab_names.npz 拿掉這些 key。回傳拿掉幾個"""
    p = _learned_path()
    if not os.path.exists(p):
        return 0
    with np.load(p) as old:
        z = {k: old[k] for k in old.files}
    n = sum(1 for k in keys if z.pop(k, None) is not None)
    if n:
        tmp = p + '.tmp.npz'
        np.savez_compressed(tmp, **z)
        os.replace(tmp, p)
        name_templates(reload=True)
    return n


def auto_label(reads, rows, game='', key='pitcher_id'):
    """收尾／補舊資料：照這場每張卡投過的球種自動補球種表的樣板（見上面）。回傳 [(卡, 第幾格, 球種)]"""
    thrown = defaultdict(Counter)
    for r in rows:
        if r.get(key) and r.get('pitch'):
            thrown[r[key]][r['pitch']] += 1
    cands = auto_candidates(reads, thrown)
    seen, items, out = set(), [], []
    for card, k, name, t, n in cands:
        if name in seen:          # 同一場兩張卡都補同一個球種：留第一張
            continue
        seen.add(name)
        items.append((name, t, f'auto_{game}_{card}_{k}'))
        out.append((card, k, name))
    if items:
        add_templates(items, 'auto', game)
    return out


def slim(menu, frame=None, ui_scale=1.0):
    """pitch_menu(detail=True) → 留著收尾用：認得的格拿掉字形（省記憶體），認不出來的留著。
    frame：v2.0.64 認不出來的格也留那一格的小圖（名字＋等級，原尺寸，約 100×20；收尾存起來給 Gemini 讀）"""
    out = []
    for s in (menu or ()):
        if s.get('name'):
            out.append(dict(s, feat=None))
        else:
            d = dict(s)
            if frame is not None and s.get('k') is not None:
                try:
                    d['img'] = _crop_br(frame, slot_box(s['k']), ui_scale)
                except Exception:
                    pass
            out.append(d)
    return out


# 認不出來的名字存起來給 Gemini 讀（v2.0.64）：收尾把這場每次讀到的認不出來的格照字形併成一組（≥ UNK_SAME），
# 每組存 2 張小圖（第一次、最後一次讀到的，不同的兩張才能互相印證）＋index.json（幾次、哪些卡、等級、這張卡投過但表上沒有的球種）。
UNK_DIR, UNK_SAME, UNK_MAX = 'tab_unknown', 0.95, 30


def save_unknown(reads, rows, out_dir, key='pitcher_id'):
    """reads：{卡: [slim(...)…]}；rows：這場的每一球。→ 存了幾組（out_dir 的 tab_unknown 資料夾：uNNN_a.png、uNNN_b.png、index.json）"""
    thrown = defaultdict(Counter)
    for r in rows:
        if r.get(key) and r.get('pitch'):
            thrown[r[key]][r['pitch']] += 1
    groups = []
    for card, ms in reads.items():
        for m in ms:
            if not m:
                continue
            on = {x['name'] for x in m if x.get('name')}
            for s in m:
                if s.get('name') or s.get('feat') is None or s.get('img') is None:
                    continue
                c = _center(s['feat'])
                for g in groups:
                    if _ncc(g['feat'], c) >= UNK_SAME:
                        break
                else:
                    g = {'feat': c, 'imgs': [], 'n': 0, 'cards': Counter(), 'grades': Counter(), 'hint': Counter()}
                    groups.append(g)
                g['n'] += 1
                g['cards'][card] += 1
                g['grades'][s.get('grade') or ''] += 1
                g['hint'].update({p: c_ for p, c_ in thrown.get(card, {}).items() if p not in on and c_ >= 2})
                if not g['imgs']:
                    g['imgs'].append(s['img'])
                elif len(g['imgs']) == 1 or g['n'] > 2:
                    g['imgs'][1:] = [s['img']]
    groups = sorted(groups, key=lambda g: -g['n'])[:UNK_MAX]
    if not groups:
        return 0
    d = os.path.join(out_dir, UNK_DIR)
    os.makedirs(d, exist_ok=True)
    idx = []
    for j, g in enumerate(groups, 1):
        files = []
        for t, im in zip('ab', g['imgs']):
            fn = f'u{j:03d}_{t}.png'
            ok, b = cv2.imencode('.png', im)
            if ok:
                b.tofile(os.path.join(d, fn))
                files.append(fn)
        idx.append({'id': f'u{j:03d}', 'files': files, 'n': g['n'], 'cards': dict(g['cards']),
                    'grade': g['grades'].most_common(1)[0][0], 'hint': [p for p, _ in g['hint'].most_common(6)]})
    with open(os.path.join(d, 'index.json'), 'w', encoding='utf-8') as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)
    return len(idx)


def unknown_feat(img):
    """tab_unknown 的小圖（slot_box 那塊）→ 樣板（_center(name_feat)）"""
    return _center(name_feat(img[0:NAME_H + 2 * NAME_PAD, 0:NAME_W + 2 * NAME_PAD]))


def rematch(reads, templates=None):
    """補了樣板之後：每次讀到的球種表裡認不出來的格重新比一次 → {卡: Counter(球種表字串)}"""
    out = defaultdict(Counter)
    for card, ms in reads.items():
        for m in ms:
            if not m:
                continue
            for s in m:
                if not s.get('name') and s.get('feat') is not None:
                    s['name'] = match_name(s['feat'], templates)[0]
            out[card][menu_str(m)] += 1
    return out


def menu_known(votes):
    """{卡: Counter(球種表字串)} → (認得的格數, 全部格數)（多數決之後）"""
    k = n = 0
    for c in votes.values():
        for nm, _ in parse_menu(menu_vote(c)):
            n += 1
            k += nm != '?'
    return k, n
