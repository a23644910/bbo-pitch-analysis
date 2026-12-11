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


# ---------------------------------------------------------------
# 打者卡（Batter）：五項等級（看顏色）、卡的天氣（v2.0.40，P4-4）
# 位置都是 1920 畫面上的（UI 固定像素、貼右下角 → 用離右下角的距離換到其他畫面）
GRADE_CELLS = {'power': (1733, 975, 1816, 990), 'hit': (1819, 975, 1903, 990), 'speed': (1733, 995, 1816, 1010),
               'arm': (1819, 995, 1903, 1010), 'defense': (1733, 1016, 1816, 1030)}
GRADE_NAME = {'power': '力量', 'hit': '打擊', 'speed': '速度', 'arm': '傳球', 'defense': '守備力'}
GRADES = ('上', '最上', '超上', '極上')
WX_BOX = (1704, 941, 1723, 961)      # 卡圖右上角上面那個圖示＝卡的天氣（下面小的是第二個天氣，還沒讀）
WX_FILL_RAIN, WX_FILL_SNOW = 0.6, 0.52   # 藍色那塊佔外框幾成：雨傘 0.65～0.71、雪花 0.44～0.49
COUNTER = {'晴': '陰', '陰': '晴', '雨': '雪', '雪': '雨'}   # 相剋（遊戲知識庫）
PANEL_X, PANEL_Y = 1625, 904         # tests/baseline/tab 的打者卡小圖（b1210_*.png）左上角在 1920 畫面的位置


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


def batter(frame, ui_scale=1.0, lossy=False):
    """TAB 畫面右下的打者卡：{'power','hit','speed','arm','defense'：等級, 'wx'：卡的天氣}；不是 TAB 畫面回傳 None。
    lossy：直播／jpg（藍色的天氣圖示不認，見 card_weather）"""
    if hand(frame, 'batter', ui_scale) is None:      # 標題列的「右投／左投」讀得到＝打者卡在
        return None
    out = {k: grade_of(_crop_br(frame, b, ui_scale)) for k, b in GRADE_CELLS.items()}
    out['wx'] = card_weather(_crop_br(frame, WX_BOX, ui_scale), lossy)
    return out


# 投手卡（v2.0.44）：Pitcher 卡跟 Batter 卡同一種排版，整個往上 164 像素（標題列「投」字 y 749 vs 913）。
# 卡圖右上一樣是卡的天氣；第一行是體力、控球的等級（看顏色；白／灰字＝上以下，讀成 ''）。
# 下面三行是這張卡的球種和等級（名字也是同一個顏色），哪一格是哪個球種要認字，還沒做。
# 使用者 12/11：位移跟集氣、體力、天氣相剋、卡片等級有關 → 每一球記這張卡的天氣，配這局的天氣看轉多少。
PIT_DY = -164
PIT_FIELDS = ('pit_sta', 'pit_ctl', 'pit_wx')


def _up(b):
    return (b[0], b[1] + PIT_DY, b[2], b[3] + PIT_DY)


def pitcher(frame, ui_scale=1.0, lossy=False):
    """TAB 畫面右下的投手卡：{'sta'：體力等級, 'ctl'：控球等級, 'wx'：卡的天氣}；讀不到 Pitcher 標題列回傳 None。
    12/10 那場 30 張 TAB：謝長亨（傳說）陰 最上／最上 20 張、17 史博威 雪 最上／最上、另外兩張卡 晴、陰。lossy（jpg）藍色的不認"""
    if hand(frame, 'pitcher', ui_scale) is None:
        return None
    return {'sta': grade_of(_crop_br(frame, _up(GRADE_CELLS['power']), ui_scale)),
            'ctl': grade_of(_crop_br(frame, _up(GRADE_CELLS['hit']), ui_scale)),
            'wx': card_weather(_crop_br(frame, _up(WX_BOX), ui_scale), lossy)}


def pit_key(p):
    return (p.get('sta') or '', p.get('ctl') or '', p.get('wx') or '')


def fill_pitchers(rows, votes):
    """收尾／補舊資料：每張投手卡讀到的（體力, 控球, 天氣）多數決 → 這張卡的每一球寫 pit_sta、pit_ctl、pit_wx。回傳寫了幾球"""
    n = 0
    for r in rows:
        v = vote(votes.get(r.get('pitcher_id') or '', Counter()))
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


def card_key(b):
    """打者卡的「長相」：五項等級＋卡的天氣（同一隊裡幾乎每張卡都不一樣；還沒讀名字條之前先用它分卡）"""
    if not b:
        return ''
    return '/'.join(b.get(k) or '?' for k in GRADE_CELLS) + '|' + (b.get('wx') or '?')


# 打者卡 → 每一球（這個打席的球都寫同一張卡）
BAT_FIELDS = ('bat_power', 'bat_hit', 'bat_speed', 'bat_arm', 'bat_def', 'bat_wx')
BAT_NEXT_SEC = 60.0      # TAB 之後多久內的第一球才算同一個打席


def bat_fields(b):
    """batter() → 每一球要寫的欄位"""
    return {'bat_power': b.get('power', ''), 'bat_hit': b.get('hit', ''), 'bat_speed': b.get('speed', ''),
            'bat_arm': b.get('arm', ''), 'bat_def': b.get('defense', ''), 'bat_wx': b.get('wx', '')}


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
        if any(x != fs[0] for x in fs):
            continue
        for r in groups[i]:
            if any(r.get(k) != fs[0][k] for k in BAT_FIELDS):
                r.update(fs[0])
                n += 1
    return n


def size_lines(rows, mine=None, top=8):
    """你的框（出手前量到的寬×高，好球帶＝1）跟卡的天氣（v2.0.41）。
    要比同一張卡：用「五項等級＋卡的天氣」當同一張卡（同一隊常有好幾張卡等級一樣，例如 12/10 林立 和 林智平，天氣不同就分得開），
    只算放框（四個角是白色的；縮框、顏色看不出來的不算——你天氣對到時常縮框，混進來會看起來變小）。
    第一行：天氣對到、被剋比無關大多少（每張卡比自己，用球數少的那邊當權重平均）；接著每張卡（球最多的前 top 張）；最後縮框。
    12/11 桌機 8 部直播＋比賽當下：對到 +7%（寬）、被剋 −2%。mine(r)：這球是不是你打擊"""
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
    g = dd(lambda: dd(list))
    shrink, white = [], []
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
        if not r.get('bat_power') or not r.get('bat_wx'):
            continue
        m = wx_match(r.get('bat_wx'), r.get('weather'))
        if m:
            g['/'.join(r.get(k) or '?' for k in BAT_FIELDS[:5]) + '・' + r['bat_wx']][m].append((w, h))
    out = []
    name = {'same': '天氣對到', 'neutral': '無關', 'against': '被剋'}
    ratio = {}
    for m in ('same', 'against'):
        acc = []
        for v in g.values():
            if v.get(m) and len(v.get('neutral', [])) >= 2:
                acc.append((math.log(med([x[0] for x in v[m]]) / med([x[0] for x in v['neutral']])),
                            min(len(v[m]), len(v['neutral'])), len(v[m])))
        if acc:
            wsum = sum(a[1] for a in acc)
            ratio[m] = (math.exp(sum(a[0] * a[1] for a in acc) / wsum), len(acc), sum(a[2] for a in acc))
    if ratio:
        out.append('放框（同一張卡比自己）：' + '；'.join(
            f"{name[m]}比無關 寬 {100 * (r - 1):+.0f}%（{n} 張卡、{k} 球）" for m, (r, n, k) in ratio.items()))
    for key in sorted(g, key=lambda k: -sum(len(x) for x in g[k].values()))[:top]:
        v = g[key]
        parts = []
        for m in ('same', 'neutral', 'against'):
            if v.get(m):
                hh = med([x[1] for x in v[m]])
                parts.append(f"{name[m]} {len(v[m])} 球 {med([x[0] for x in v[m]]):.2f}" + (f"×{hh:.2f}" if hh else ''))
        out.append(f"  {key}：" + '｜'.join(parts))
    if shrink and white:
        out.append(f"縮框（四個角黃色）{len(shrink)} 球：寬 {med([x[0] for x in shrink]):.2f}，放框 {len(white)} 球 {med([x[0] for x in white]):.2f}")
    return out
