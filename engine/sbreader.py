# -*- coding: utf-8 -*-
"""
記分板讀取（全民打棒球2 懷舊服，右上角記分板）
輸入：收集器的 scoreboard 區域截圖（基準 1920x1080 的 (1410,0)-(1920,120)）。
      內部會先縮放成 361x85（1360x768 遊戲畫面時的原尺寸），樣板就是在這個尺寸做的。
輸出：dict(visible, inning, half, balls, strikes, outs, score_away, score_home,
           weather, wind_speed, wind_dir, wind_kind, batting, me_row)
2026-12-03 用第二次實測 202 張記分板截圖做樣板。
"""
import os
import time

import cv2
import numpy as np

SB_W, SB_H = 361, 85
BOX = {'inn': (18, 20, 48, 42), 'half': (22, 46, 46, 70),
       's_away': (56, 18, 98, 44), 's_home': (56, 45, 98, 72),
       'sbo': (232, 18, 248, 70), 'wx': (298, 14, 346, 50),
       'warrow': (286, 50, 312, 72), 'wspd': (312, 50, 334, 70),
       'row1': (88, 18, 200, 42), 'row2': (88, 46, 200, 70),
       'hl1': (70, 22, 220, 40), 'hl2': (70, 50, 220, 68)}
DOTS = {'S': [(256, 27), (269, 27)], 'B': [(256, 43), (269, 43), (282, 43)], 'O': [(256, 61), (269, 61)]}

_T = None


def _templates():
    global _T
    if _T is None:
        z = np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sb_templates.npz'))
        _T = {}
        for k in z.files:
            group, label, _ = k.split('|')
            _T.setdefault(group, []).append((label, z[k].astype(np.float32)))
    return _T


def _sub(im, k):
    x1, y1, x2, y2 = BOX[k]
    return im[y1:y2, x1:x2]


def _white(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[..., 2] > 170) & (hsv[..., 1] < 80)).astype(np.float32)


def _yellow(img):
    b, g, r = [img[..., i].astype(int) for i in range(3)]
    return ((r > 170) & (g > 140) & (b < 110)).astype(np.float32)


def _ncc(a, b):
    if a.shape != b.shape:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def _best(v, group, min_score, skip=0):
    best = (None, -1.0)
    for lab, t in _templates().get(group, []):
        s = _ncc(v[skip:], t[skip:])
        if s > best[1]:
            best = (lab, s)
    return best[0] if best[1] >= min_score else None


INN_SKIP = 6
WX_SKIP = 12   # 天氣圖示上面 12 行（記分板 y<26，跟局數 INN_SKIP 一樣避開）不比：樣板是筆電截的，上面混到效能監控字（桌機沒有那些字，整張比只有 0.59）


def _best_masked(v, group, min_score):
    best = (None, -1.0)
    for lab, t in _templates().get(group, []):
        t = t.copy()
        t[:INN_SKIP] = 0
        s = _ncc(v, t)
        if s > best[1]:
            best = (lab, s)
    return best[0] if best[1] >= min_score else None


def _trim(m):
    ys, xs = np.nonzero(m)
    if len(xs) == 0:
        return None
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


_score_digits = None


def _score_digit_templates():
    global _score_digits
    if _score_digits is None:
        _score_digits = []
        for lab, t in _templates().get('score', []):
            tt = _trim(t)
            if tt is not None:
                _score_digits.append((lab, tt))
    return _score_digits


def _read_score(img):
    m = _yellow(img).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    comps = sorted([st[i] for i in range(1, n) if st[i][3] >= 10 and st[i][4] >= 12], key=lambda s: s[0])
    if not comps:
        return None
    out = ''
    for x, y, w, h, a in comps:
        c = m[y:y + h, x:x + w].astype(np.float32)
        best = (None, -1.0)
        for d, t in _score_digit_templates():
            s = _ncc(c, t)
            if s > best[1]:
                best = (d, s)
        if best[1] < 0.6:
            return None
        out += best[0]
    return int(out)


def _dot_on(im, x, y):
    p = im[y - 2:y + 3, x - 2:x + 3]
    hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV)
    return hsv[..., 1].mean() > 120 and hsv[..., 2].mean() > 150


def _highlight(im, k):
    p = _sub(im, k).astype(int)
    b, g, r = p[..., 0], p[..., 1], p[..., 2]
    return float(((b > 120) & (b - r > 60)).mean())


def arrow_dir(img):
    """風向箭頭角度（0＝往上＝往外野，順時針）；沒有箭頭回 None"""
    b, g, r = [img[..., i].astype(int) for i in range(3)]
    m = ((g > 150) & (b < 100) & (r > 80)).astype(np.uint8)
    if m.sum() < 15:
        return None
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(cs, key=cv2.contourArea)
    if len(c) < 5:
        return None
    hull = cv2.convexHull(c, returnPoints=False)
    try:
        d = cv2.convexityDefects(c, hull)
    except cv2.error:
        d = None
    if d is None or len(d) == 0:
        return None
    d = d.reshape(-1, 4)
    notch = c[d[np.argmax(d[:, 3]), 2]][0].astype(float)
    pts = c[:, 0, :].astype(float)
    tip = pts[np.argmax(np.hypot(*(pts - notch).T))]
    dx, dy = tip - notch
    ang = (np.degrees(np.arctan2(dx, -dy)) + 360) % 360
    return int(round(ang / 45.0)) % 8 * 45


WIND_KIND = {0: '順風', 45: '斜順風', 315: '斜順風', 90: '側風', 270: '側風', 135: '斜逆風', 225: '斜逆風', 180: '逆風'}


_compact = None   # 2v2／3v3 的小記分板：(縮放, x, y)，找到一次就記住


COMPACT_SCALES = (0.702, 0.706, 0.710)
BO_ROW = 18   # sbo 樣板裡 B 字開始的列（上面是 S，可能被 OSD 蓋住）


def _find_compact(im):
    """2v2/3v3 的記分板是 1v1 的縮小版（固定約 70.6%），右邊對齊。
    用 S/B/O 字母欄的 B、O 兩個字（S 那行常被 OSD 蓋住）找位置；B/O 太短不好定縮放，所以縮放只在小範圍內找。"""
    T = _templates()['sbo'][0][1][BO_ROW:]
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    best = None
    for sc in COMPACT_SCALES:
        up = cv2.resize(g, None, fx=2 / sc, fy=2 / sc, interpolation=cv2.INTER_CUBIC)
        t = cv2.resize(T, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        if up.shape[0] < t.shape[0] or up.shape[1] < t.shape[1]:
            continue
        r = cv2.matchTemplate(up, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if best is None or mx > best[0]:
            best = (mx, float(sc), loc)
    if best is None or best[0] < 0.75:
        return None
    mx, sc, (lx, ly) = best
    return (sc, (lx / 2 - BOX['sbo'][0]) * sc, (ly / 2 - BOX['sbo'][1] - BO_ROW) * sc)


def _unshrink(im, tf):
    sc, ox, oy = tf
    M = np.float32([[sc, 0, ox], [0, sc, oy]])   # 1v1 座標 → 小記分板座標
    return cv2.warpAffine(im, M, (SB_W, SB_H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)


# ---------- 小記分板（2v2/3v3）專用讀法 ----------
CPAD = 2          # 小記分板欄位外擴的像素，容許 ±1 像素的位置誤差
_CT = None


def _soft_white(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32)
    return np.clip((hsv[..., 2] - 100) / 90, 0, 1) * np.clip((120 - hsv[..., 1]) / 70, 0, 1)


def _soft_yellow(img):
    b, g, r = [img[..., i].astype(np.float32) for i in range(3)]
    return np.clip((r - 110) / 70, 0, 1) * np.clip((g - 90) / 60, 0, 1) * np.clip((150 - b) / 60, 0, 1)


def _soft_green(img):
    b, g, r = [img[..., i].astype(np.float32) for i in range(3)]
    return np.clip((g - 120) / 60, 0, 1) * np.clip((g - b - 50) / 60, 0, 1) * np.clip((r - 60) / 60, 0, 1)


def _sub_pad(im, k, pad=CPAD):
    x1, y1, x2, y2 = BOX[k]
    return im[max(0, y1 - pad):y2 + pad, max(0, x1 - pad):x2 + pad]


def compact_mask(u, k):
    """小記分板放大回 1v1 座標後，某欄位的軟遮罩（樣板跟讀取共用）"""
    img = _sub_pad(u, k)
    if k == 'wx':
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    if k == 'warrow':
        return _soft_green(img)
    return _soft_white(img)


def _compact_templates():
    global _CT
    if _CT is None:
        _CT = {}
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'compact_templates.npz')
        if os.path.exists(p):
            z = np.load(p)
            for key in z.files:
                k, lab = key.split('|')
                _CT.setdefault(k, []).append((lab, z[key][1:-1, 1:-1]))
    return _CT


def _compact_rank(u, k):
    v = compact_mask(u, k)
    sc = []
    for lab, t in _compact_templates().get(k, []):
        if lab == 'none' or v.shape[0] < t.shape[0] or v.shape[1] < t.shape[1]:
            continue
        sc.append((float(cv2.matchTemplate(v, t, cv2.TM_CCOEFF_NORMED).max()), lab))
    sc.sort(reverse=True)
    return sc


def _compact_best(u, k, min_score, margin):
    sc = _compact_rank(u, k)
    if not sc or sc[0][0] < min_score:
        return None
    if len(sc) > 1 and sc[0][0] - sc[1][0] < margin:
        return None
    return sc[0][1]


def _read_score_soft(img):
    y = _soft_yellow(img)
    m = (y > 0.3).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    comps = sorted([st[i] for i in range(1, n) if st[i][3] >= 8 and st[i][4] >= 10], key=lambda s: s[0])
    if not comps:
        return None
    out = ''
    for x, yy, w, h, a in comps:
        c = y[yy:yy + h, x:x + w]
        best = (None, -1.0)
        for d, t in _score_digit_templates():
            s = _ncc(c, t)
            if s > best[1]:
                best = (d, s)
        if best[1] < 0.4:
            return None
        out += best[0]
    return int(out)


# 小記分板的局數：字很小又常被 OSD 蓋到，用「上下半局交替」來推算，讀到的數字只拿來校正
_cinn = {'inn': None, 'half': None, 'cand': None, 'cnt': 0, 't': 0.0, 'runs': None}


def _compact_inning(raw, half, scores0, runs=None):
    st = _cinn
    now = time.time()
    new_game = now - st['t'] > 120   # 兩分鐘沒看到小記分板 → 當作新的一場
    if runs is not None:
        if st['runs'] is not None and runs < st['runs']:
            new_game = True           # 總分變少＝換了一場
        st['runs'] = runs
    if new_game:
        st.update(inn=None, half=None, cand=None, cnt=0)
    st['t'] = now
    if half and st['half'] and half != st['half'] and half == '上' and st['inn']:
        st['inn'] += 1                # 下半 → 上半：進下一局
    if half:
        st['half'] = half
    if st['inn'] is None and half == '上' and scores0:
        st['inn'] = 1                 # 一開始就看到 0:0 上半 → 第 1 局
    if raw is not None:
        if raw == st['cand']:
            st['cnt'] += 1
        else:
            st['cand'], st['cnt'] = raw, 1
        if raw != st['inn'] and st['cnt'] >= (2 if st['inn'] is None else 4):
            st['inn'] = raw
    return st['inn']


def _wind_speed(sp, wd, rank=None):
    """風速的字（可能 None）＋風向（None＝沒有箭頭）→ 風速。0 m 不會有箭頭，9 跟 0 長得最像：
    有箭頭卻讀到 0 ＝ 9；0、9 分不開（rank 前兩名就是它們）→ 看有沒有箭頭。
    v2.0.84：以前沒有「9」的樣板，10,544 球沒有一球讀到 9，88 球有風向卻寫 0"""
    if sp is None and rank and len(rank) > 1 and rank[0][0] >= 0.6 and {rank[0][1], rank[1][1]} == {'0', '9'}:
        sp = '0'
    if sp is None:
        return None
    return 9 if str(sp) == '0' and wd is not None else int(sp)


def _read_compact(u):
    out = {'visible': True, 'compact': True}
    out['strikes'] = sum(_dot_on(u, x, y) for x, y in DOTS['S'])
    out['balls'] = sum(_dot_on(u, x, y) for x, y in DOTS['B'])
    out['outs'] = sum(_dot_on(u, x, y) for x, y in DOTS['O'])
    h1, h2 = _highlight(u, 'hl1'), _highlight(u, 'hl2')
    out['batting'] = 'away' if h1 > h2 + 0.2 else ('home' if h2 > h1 + 0.2 else None)
    half = {'away': '上', 'home': '下'}.get(out['batting']) or _compact_best(u, 'half', 0.5, 0.1)
    out['half'] = half
    out['score_away'] = _read_score_soft(_sub(u, 's_away'))
    out['score_home'] = _read_score_soft(_sub(u, 's_home'))
    raw = _compact_best(u, 'inn', 0.7, 0.025)
    out['inning_raw'] = int(raw) if raw else None
    sa, sh = out['score_away'], out['score_home']
    out['inning'] = _compact_inning(out['inning_raw'], half, sa == 0 and sh == 0,
                                    sa + sh if sa is not None and sh is not None else None)
    out['weather'] = _compact_best(u, 'wx', 0.55, 0.04)
    wd = None
    if _soft_green(_sub_pad(u, 'warrow')).sum() > 15:
        r = _compact_best(u, 'warrow', 0.5, 0.0)
        wd = int(r) if r is not None else None
    out['wind_dir'] = wd
    out['wind_speed'] = _wind_speed(_compact_best(u, 'wspd', 0.6, 0.04), wd, _compact_rank(u, 'wspd'))
    if wd is None and out['wind_speed'] in (0, None):
        out['wind_kind'] = '無風' if out['wind_speed'] == 0 else None
    else:
        out['wind_kind'] = WIND_KIND.get(wd)
    out['me_row'] = None              # 2v2/3v3 的名字欄是 Away Team / Home Team，自己在哪邊由 teams.py 判斷
    return out


def read_scoreboard(sb_img, _compact_try=True, lossy=False):
    """lossy：影片（壓縮過）→ 一般樣板讀不到的欄位跟放大畫面一樣用模糊的那套補
    （11/30 直播片段：主隊比分 15/50 → 47/50，黃色數字被壓縮抹開）"""
    global _compact
    im = sb_img
    scaled = im.shape[1] != SB_W or im.shape[0] != SB_H   # Windows 放大過（或影片）的記分板：字比較糊
    if scaled:
        im = cv2.resize(im, (SB_W, SB_H), interpolation=cv2.INTER_AREA)
    T = _templates()
    ref = T['sbo'][0][1]
    g = cv2.cvtColor(_sub(im, 'sbo'), cv2.COLOR_BGR2GRAY).astype(np.float32)
    if _ncc(g, ref) < 0.8:
        if not _compact_try:
            return {'visible': False}
        # 可能是 2v2/3v3 的小記分板
        for tf in ([_compact] if _compact else []) + [None]:
            if tf is None:
                tf = _find_compact(im)
                if tf is None:
                    return {'visible': False}
            u = _unshrink(im, tf)
            g2 = cv2.cvtColor(_sub(u, 'sbo'), cv2.COLOR_BGR2GRAY).astype(np.float32)
            if _ncc(g2[BO_ROW:], ref[BO_ROW:]) >= 0.75:     # 小記分板：只看 B、O（S 那行常被 OSD 蓋住）
                _compact = tf
                return _read_compact(u)
        return {'visible': False}
    out = {'visible': True}
    out['strikes'] = sum(_dot_on(im, x, y) for x, y in DOTS['S'])
    out['balls'] = sum(_dot_on(im, x, y) for x, y in DOTS['B'])
    out['outs'] = sum(_dot_on(im, x, y) for x, y in DOTS['O'])
    wi = _white(_sub(im, 'inn'))
    wi[:INN_SKIP] = 0     # 上面幾行常有筆電的監控字（FPS／CPU），局數字從第 8 行才開始
    inn = _best_masked(wi, 'inn', 0.7)
    out['inning'] = int(inn) if inn else None
    out['half'] = _best(_white(_sub(im, 'half')), 'half', 0.7)
    h1, h2 = _highlight(im, 'hl1'), _highlight(im, 'hl2')
    out['batting'] = 'away' if h1 > h2 + 0.2 else ('home' if h2 > h1 + 0.2 else None)
    out['score_away'] = _read_score(_sub(im, 's_away'))
    out['score_home'] = _read_score(_sub(im, 's_home'))
    gx = cv2.cvtColor(_sub(im, 'wx'), cv2.COLOR_BGR2GRAY).astype(np.float32)
    out['weather'] = _best(gx, 'wx', 0.6, WX_SKIP)
    wd = arrow_dir(_sub(im, 'warrow'))
    out['wind_dir'] = wd
    out['wind_speed'] = _wind_speed(_best(_white(_sub(im, 'wspd')), 'wspd', 0.7), wd)
    if wd is None and out['wind_speed'] in (0, None):
        out['wind_kind'] = '無風' if out['wind_speed'] == 0 else None
    else:
        out['wind_kind'] = WIND_KIND.get(wd)
    # 使用者在哪一行（用名字樣板）
    me = T.get('me')
    if me:
        s1 = s2 = -1
        for _, t in me:
            for k in ('row1', 'row2'):
                w = _white(_sub(im, k))
                if w.shape[0] >= t.shape[0] and w.shape[1] >= t.shape[1]:
                    r = cv2.matchTemplate(w, t, cv2.TM_CCOEFF_NORMED).max()
                    if k == 'row1':
                        s1 = max(s1, r)
                    else:
                        s2 = max(s2, r)
        out['me_row'] = 'away' if s1 > 0.7 and s1 > s2 else ('home' if s2 > 0.7 and s2 > s1 else None)
    if scaled or lossy:
        # 糊的畫面：一般樣板讀不到的欄位，用小記分板那套（模糊過的樣板＋局數用上下半推算）補（12/5 桌機 1.75 倍）
        k = _read_compact(im)
        for key in ('inning', 'half', 'score_away', 'score_home', 'weather', 'wind_dir', 'wind_speed', 'wind_kind'):
            if out.get(key) is None and k.get(key) is not None:
                out[key] = k[key]
    return out


def bo_match(sb_img):
    """記分板「B、O」字樣跟樣板的相似度：拿來判斷 UI 倍率對不對（S 那行可能被監控字蓋住，不看）"""
    im = sb_img
    if im is None or im.size == 0:
        return 0.0
    if im.shape[1] != SB_W or im.shape[0] != SB_H:
        im = cv2.resize(im, (SB_W, SB_H), interpolation=cv2.INTER_AREA)
    ref = _templates()['sbo'][0][1]
    g = cv2.cvtColor(_sub(im, 'sbo'), cv2.COLOR_BGR2GRAY).astype(np.float32)
    return _ncc(g[BO_ROW:], ref[BO_ROW:])
