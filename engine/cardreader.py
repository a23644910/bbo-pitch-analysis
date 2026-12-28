# -*- coding: utf-8 -*-
"""
字卡讀取：STRIKE／BALL、球種、球速，以及結果標記（◎／⊗）位置。
輸入：好球帶區域截圖（基準 1920x1080 的 (580,520)-(1320,1080)）。
      樣板是在 1360x768 遊戲畫面做的。字卡是 UI，固定像素大小：不管遊戲解析度都不縮放，
      只有影片（實況放大縮小過）才用 ui_scale 縮回原尺寸。
2026-12-03 用第二次實測 146 顆字卡做樣板。
內建樣板 card_templates.npz（跟著程式更新）＋ data\\learned\\card_names.npz（使用者電腦上新加的）。
"""
import os
import re
import cv2
import numpy as np

from bbo_core import ui_box

NATIVE_W = 1360  # 樣板對應的遊戲畫面寬

_T = None


def _templates():
    global _T
    if _T is None:
        z = dict(np.load(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'card_templates.npz')))
        # 在使用者電腦上加的球種樣板（data\\learned，更新程式不會蓋掉）
        try:
            import paths
            if os.path.exists(paths.LEARNED_NAMES):
                for k, v in np.load(paths.LEARNED_NAMES).items():
                    if k.split('|')[0] in ('name', 'namew', 'vname', 'vnamew', 'vdigit', 'vdigitwh'):
                        z[k] = v
        except Exception as e:  # 學到的樣板壞掉也不能影響記錄
            print(f'[字卡] 讀不到學到的球種樣板：{e}')
        T = {'name': [], 'digit': [], 'hdr': {}, 'tab': None}
        names, nw, digits, dwh = {}, {}, {}, {}
        vnames, vnw, vdigits, vdwh = {}, {}, {}, {}
        for k in z:
            g, lab, idx = k.split('|')
            if g in ('name', 'vname'):
                a = z[k].astype(np.float32)
                (names if g == 'name' else vnames)[idx] = (lab, a / 255.0 if a.max() > 1.5 else a)
            elif g in ('namew', 'vnamew'):
                (nw if g == 'namew' else vnw)[idx] = float(z[k][0])
            elif g in ('digit', 'vdigit'):
                (digits if g == 'digit' else vdigits)[idx] = (lab, z[k])
            elif g in ('digitwh', 'vdigitwh'):
                (dwh if g == 'digitwh' else vdwh)[idx] = tuple(float(v) for v in z[k])
            elif g == 'hdr':
                T['hdr'][lab] = z[k]
            elif g == 'tab':
                T['tab'] = z[k]
        T['name'] = [(lab, rep, nw[i]) for i, (lab, rep) in names.items()]
        T['digit'] = [(lab, rep, dwh[i][0], dwh[i][1]) for i, (lab, rep) in digits.items()]
        # 影片專用（vname／vdigit）：從直播影片的糊字卡做的樣板，只有讀影片（lossy）時才拿來比，即時讀法不受影響
        T['vname'] = [(lab, rep, vnw[i]) for i, (lab, rep) in vnames.items()]
        T['vdigit'] = [(lab, rep, vdwh[i][0], vdwh[i][1]) for i, (lab, rep) in vdigits.items()]
        T['lname'] = T['name'] + T['vname']
        T['ldigit'] = T['digit'] + T['vdigit']
        _T = T
    return _T


def reload_templates():
    """加了新的球種樣板之後，下一次讀字卡就會用到"""
    global _T
    _T = None


def _ncc(a, b):
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def _blue_text(img):
    b, g, r = [img[..., i].astype(int) for i in range(3)]
    return ((b > 150) & (b - r > 45)).astype(np.uint8)


def _white_text(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[..., 2] > 170) & (hsv[..., 1] < 70)).astype(np.uint8)


def _trim(m):
    ys, xs = np.nonzero(m)
    if len(xs) == 0:
        return None
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _clean_name_mask(m):
    """拿掉碰到邊緣的藍色雜點（好球帶的淺藍框線、背景），球種名稱不會碰到裁切範圍的邊"""
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    H, W = m.shape
    out = np.zeros_like(m)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if x == 0 or x + w >= W or y == 0 and h <= 3 or y + h >= H and h <= 3:
            continue
        out[lab == i] = 1
    return out


SCALED_BLUR = 1.0     # 放大過（糊）的畫面：樣板和讀到的字都模糊一下再比
SCALED_MATCH = 0.85   # 糊的畫面：認對的約 0.88～0.92，第二像的 ≤0.65（12/5 桌機 1.75 倍實際 9 張字卡）
SCALED_MARGIN = 0.12  # 而且要比第二像的球種高這麼多（避免 KJ曲球／S-曲球 這種很像的認錯）
SCALED_SHARP_MARGIN = 0.05  # 差不到 0.12 時：不模糊再比，第一名要贏這麼多


def _read_name_scaled(t, s):
    """Windows 放大過的畫面：在放大的解析度直接讀（不要先縮小，縮了會再糊一次）→ (球種 或 None, 最像的分數)"""
    v = cv2.resize(t.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA)
    vb = cv2.GaussianBlur(v, (0, 0), SCALED_BLUR)
    width = t.shape[1] / s
    by = {}
    for lab, rep, w in _templates()['name']:
        if abs(w - width) > 8:
            continue
        sc = _ncc(vb, cv2.GaussianBlur(rep, (0, 0), SCALED_BLUR))
        if sc > by.get(lab, -1):
            by[lab] = sc
    ranked = sorted(by.items(), key=lambda x: -x[1])
    if ranked and ranked[0][1] >= SCALED_MATCH and (len(ranked) < 2 or ranked[0][1] - ranked[1][1] >= SCALED_MARGIN):
        return ranked[0]
    if len(ranked) >= 2 and ranked[0][1] >= SCALED_MATCH:
        # 前兩名只差一個字（H-二縫／V-二縫 模糊後 0.95）：不模糊再比一次，第一名還是它、而且贏 0.05 才算
        sharp = {}
        for lab, rep, w in _templates()['name']:
            if lab in (ranked[0][0], ranked[1][0]) and abs(w - width) <= 8:
                sharp[lab] = max(sharp.get(lab, -1), _ncc(v, rep))
        a_, b_ = sharp.get(ranked[0][0], -1), sharp.get(ranked[1][0], -1)
        if a_ - b_ >= SCALED_SHARP_MARGIN:
            return ranked[0]
    return None, ranked[0][1] if ranked else 0.0


def _luma_blue_text(img, lift=0.0, blue=25):
    """影片（YouTube 壓縮）：顏色只有一半解析度、還被抹開，藍字用顏色門檻抓會斷成碎片。
    改用亮度（全解析度）分出字（Otsu），再用模糊過的顏色確認是藍的（排除白字、背景）。
    12/5→11/30 直播片段：強化chag 0.43 → 0.89、V-二縫 0.82 → 0.90（不模糊比）。
    lift：門檻從 Otsu 往最亮的字再提高這麼多（0～1）→ 筆畫變細（12/8 直播更糊，Otsu 抓的字太粗、黏在一起）；
    blue：藍色要比紅色多多少（字卡旁邊是橘色球場時，最左邊的英文字母顏色被抹掉，25 會整個不見）"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    t0, m = cv2.threshold(g, 0, 1, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if lift:
        hi = float(np.percentile(g, 99))
        m = (g > t0 + lift * max(0.0, hi - t0)).astype(np.uint8)
    bl = cv2.GaussianBlur(img, (0, 0), 1.5).astype(np.int16)
    m = (m.astype(bool) & ((bl[..., 0] - bl[..., 2]) > blue)).astype(np.uint8)
    # 從上通到下的直線（好球帶的淺藍框線剛好經過字卡旁邊）不是字：字只有十幾格高（11/30 直播「R-速球」被框線拉寬認不出來）
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    H = m.shape[0]
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if y == 0 and y + h >= H:
            m[lab == i] = 0
    return m


LOSSY_MATCH = 0.80    # 影片：認對的大多 0.9 以上；BALL 圓卡、細的「-」被抹掉的 0.83～0.85（11/30 直播 522 張字卡）
LOSSY_MARGIN = 0.10   # 第一名要贏第二名這麼多
LOSSY_NEW = 0.80      # 沒看過的球種：跟已經暫時命名的「新球種N」這麼像就算同一個
LOSSY_BLUR = 1.5      # 影片比對前兩邊都模糊這麼多（12/6 直播是 175% 放大再縮小錄的，比 11/30 糊）：
#                       616 張字卡 σ1.0 → 1.5：已知球種 435 → 457／475、0 張認錯；新球種同名 p10 0.82、不同名最高 0.77


def _norm96(a, blur=True):
    v = cv2.resize(a.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(v, (0, 0), LOSSY_BLUR) if blur else v


def _pads(a, W):
    """窄的那邊補空白到寬 W：靠左、置中、靠右三種"""
    d = W - a.shape[1]
    if d <= 0:
        return [a]
    return [np.pad(a, ((0, 0), (k, d - k))) for k in sorted({0, d // 2, d})]


class _LossyMatcher:
    """影片：這次的字（遮罩 t，畫面像素）跟樣板（96×20＋原尺寸寬）比。
    壓縮會把最左／右的筆畫抹掉（變窄），或多黏一點雜點（變寬）→ 窄的那邊補空白（靠左、置中、靠右）到一樣寬再比，取最高。"""

    def __init__(self, t, s):
        self.t, self.s = t, s
        self.width = t.shape[1] / s
        self.cache = {}

    def halves(self, rep, w):
        """跟 score 一樣的對齊（取整體最像的那種），回傳 (左半, 右半) 各自多像"""
        t = self.t
        wt, wr = t.shape[1], max(1, int(round(w * self.s)))
        rb = cv2.GaussianBlur(rep, (0, 0), LOSSY_BLUR)
        if wt <= wr:
            pairs = [(_norm96(x), rb) for x in _pads(t, wr)]
        else:
            tt = _norm96(t)
            b = cv2.resize(rep, (wr, t.shape[0]), interpolation=cv2.INTER_LINEAR)
            pairs = [(tt, _norm96(x)) for x in _pads(b, wt)]
        a, b = max(pairs, key=lambda p: _ncc(p[0], p[1]))
        return _ncc(a[:, :48], b[:, :48]), _ncc(a[:, 48:], b[:, 48:])

    def score(self, rep, w, blur=True):
        """blur=False：不模糊再比（前兩名只差一個字時用）"""
        t = self.t
        wt, wr = t.shape[1], max(1, int(round(w * self.s)))
        rb = cv2.GaussianBlur(rep, (0, 0), LOSSY_BLUR) if blur else rep
        if wt <= wr:
            k = (wr, blur)
            if k not in self.cache:
                self.cache[k] = [_norm96(x, blur) for x in _pads(t, wr)]
            return max(_ncc(x, rb) for x in self.cache[k])
        k = ('self', blur)
        if k not in self.cache:
            self.cache[k] = _norm96(t, blur)
        b = cv2.resize(rep, (wr, t.shape[0]), interpolation=cv2.INTER_LINEAR)
        return max(_ncc(self.cache[k], _norm96(x, blur)) for x in _pads(b, wt))


def _drop_strays(m):
    """影片：字的左右兩端、隔一大段的小東西不是字（滑鼠游標、技能特效、球場的白線碎點），
    留著會讓字變寬、對到別的球種（12/8 直播「PN蝴蝶球」右邊隔 25 像素多一個白點 → 認成 巨怪滑球）。
    但「S-曲球」「C-變速」的「-」被抹掉時，前面的字母也會隔 10～16 像素、只剩幾個點 → 不能只看距離和大小：
    球種名稱是置中在字卡上的（裁切範圍以標題中心為中心），拿掉之後字要更置中才拿掉。"""
    cols = np.nonzero(m.any(axis=0))[0]
    if len(cols) == 0:
        return m
    gaps = np.nonzero(np.diff(cols) >= 11)[0]          # 隔 10 像素以上
    if len(gaps) == 0:
        return m
    cuts = [cols[0]] + [cols[i + 1] for i in gaps]
    ends = [cols[i] for i in gaps] + [cols[-1]]
    mass = [int(m[:, a:b + 1].sum()) for a, b in zip(cuts, ends)]
    total = sum(mass)
    mid = m.shape[1] / 2.0
    lo, hi = 0, len(mass) - 1

    def off(a, b):
        return abs((cuts[a] + ends[b]) / 2.0 - mid)

    changed = True
    while changed and lo < hi:
        changed = False
        if mass[hi] < 0.10 * total and off(lo, hi - 1) + 2 <= off(lo, hi):
            hi -= 1
            changed = True
        elif mass[lo] < 0.10 * total and off(lo + 1, hi) + 2 <= off(lo, hi):
            lo += 1
            changed = True
    if lo == 0 and hi == len(mass) - 1:
        return m
    out = np.zeros_like(m)
    out[:, cuts[lo]:ends[hi] + 1] = m[:, cuts[lo]:ends[hi] + 1]
    return out


LOSSY_HALF = 0.66   # 對到「影片專用樣板」時：球種名稱左半、右半都要這麼像（只有尾巴一樣的不算）
LOSSY_HALF_NAME = 0.72   # 對到一般樣板時也要（v2.0.82）：沒有樣板的「羅爾伸卡」只靠右半「伸卡」對到「高津伸卡」0.81（12/23 錄影 7 球）。
#                      1,213 張直播字卡把正確的樣板拿掉再讀：硬套成別的球種 85 → 58 張；樣板都在時讀對的 1,197 張一張沒少（0.55～0.80 都一樣）


def _read_name_lossy(t, s, allow_new=True):
    m = _LossyMatcher(t, s)
    by, win = {}, {}
    nv = len(_templates()['name'])
    for i, (lab, rep, w) in enumerate(_templates()['lname']):
        if abs(w - m.width) > 8:
            continue
        sc = m.score(rep, w)
        if sc > by.get(lab, -1):
            by[lab] = sc
            win[lab] = (i >= nv, rep, w)        # 這個球種最像的是不是影片專用樣板
    ranked = sorted(by.items(), key=lambda x: -x[1])
    while ranked and ranked[0][1] >= LOSSY_MATCH and (win[ranked[0][0]][0] or LOSSY_HALF_NAME):
        # 影片專用樣板是好幾張糊字卡平均的，比較寬容：「KC滑球」整體會對到「RB滑球」0.80～0.84（左半只有 0.55～0.64）
        # → 左右兩半分開看，有一半不像就不算（12/8 直播認對的 99% 兩半都 ≥0.67）
        _, rep, w = win[ranked[0][0]]
        if min(m.halves(rep, w)) >= (LOSSY_HALF if win[ranked[0][0]][0] else LOSSY_HALF_NAME):
            break
        ranked = ranked[1:]
    if ranked and ranked[0][1] >= LOSSY_MATCH and (len(ranked) < 2 or ranked[0][1] - ranked[1][1] >= LOSSY_MARGIN):
        return ranked[0]
    if len(ranked) >= 2 and ranked[0][1] >= LOSSY_MATCH:
        # 前兩名只差一個字（H-二縫 0.95／V-二縫 0.90）：不模糊再比，第一名還是它、而且贏 0.05 才算（跟放大畫面同一招）
        sharp = {}
        for lab, rep, w in _templates()['lname']:
            if lab in (ranked[0][0], ranked[1][0]) and abs(w - m.width) <= 8:
                sharp[lab] = max(sharp.get(lab, -1), m.score(rep, w, blur=False))
        if sharp.get(ranked[0][0], -1) - sharp.get(ranked[1][0], -1) >= SCALED_SHARP_MARGIN:
            return ranked[0]
        # 12/9 試過「再分不出來就左右兩半分開比」：JH滑球／JD滑球 4 張讀回來，但換一部沒看過的直播測多認錯 6 球
        # （還沒樣板的 小雞滑球、火車滑球 被推成 大頭滑球）→ 不做，分不出來就留空、進問題報告
    best = ranked[0][1] if ranked else 0.0
    if not allow_new or not _NEW['path'] or m.width < 20:
        return None, best
    # 沒看過的球種：跟已經暫時命名的比（同一套補空白比法，寬度差 8 以內），都不像才給新名字
    items = _new_items()
    nb = (None, 0.0)
    for lab, rep, w in items:
        if abs(w - m.width) > 8:
            continue
        sc = m.score(rep, w)
        if sc > nb[1]:
            nb = (lab, sc)
    if nb[1] >= LOSSY_NEW:
        return nb[0], best
    return _add_new(cv2.resize(t.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA), m.width), best


# 影片：原本的抓字（Otsu、藍色 >25）對不到時，再試這幾種抓法：(lift, blue)。
# 12/8 直播比 12/6 更糊：Otsu 抓的字太粗（黏成一團）、橘色球場旁邊的英文字母被當成不是藍的。
LOSSY_VARIANTS = ((0.0, 25), (0.0, 10), (0.15, 25), (0.3, 25), (0.45, 25))
LOSSY_ALT_MATCH = 0.80   # 換抓法才對到的：分數門檻（第一名贏第二名 LOSSY_MARGIN 照舊）


def _lossy_mask(img, lift=0.0, blue=25):
    return _trim(_drop_strays(_clean_name_mask(_luma_blue_text(img, lift, blue))))


def _read_name_lossy_multi(img, s, allow_new=True):
    first, best = None, 0.0
    for k, (lift, blue) in enumerate(LOSSY_VARIANTS):
        t = _lossy_mask(img, lift, blue)
        if t is None or t.shape[1] < 10 * s:
            continue
        if first is None:
            first = t
        lab, sc = _read_name_lossy(t, s, allow_new=False)
        if lab and k == 0:
            # 最左邊的英文字母被抹掉時，會剛好對到比較短的球種（「EC卡特球」→「卡特球」、「LS滑球」→「滑球」）：
            # 藍色放寬抓到的字比較寬、而且對到「尾巴一樣、比較長」的球種，就用那個
            t2 = _lossy_mask(img, 0.0, 10)
            if t2 is not None and t2.shape[1] >= t.shape[1] + 6 * s:
                lab2, sc2 = _read_name_lossy(t2, s, allow_new=False)
                if lab2 and lab2 != lab and lab2.endswith(lab) and sc2 >= LOSSY_ALT_MATCH:
                    return lab2, sc2
            return lab, sc
        if lab and sc >= LOSSY_ALT_MATCH:
            return lab, sc
        best = max(best, sc)
    if first is None:
        return None, 0.0
    if not allow_new:
        return None, best
    lab, _ = _read_name_lossy(first, s, allow_new=True)     # 都對不到：用原本的抓法暫時命名「新球種N」
    return lab, best


def read_name(img, scale=1.0, soft=False, lossy=False, allow_new=True):
    """字卡的球種那一行 → (球種, 分數)。暫時命名的「新球種N」有正名（Gemini 判讀取的，labels.py）就回傳正名。
    參數見 _read_name_raw"""
    lab, sc = _read_name_raw(img, scale, soft, lossy, allow_new)
    if lab and str(lab).startswith('新球種'):
        lab = _alias(lab) or lab
    return lab, sc


def _alias(lab):
    """「新球種N」的正名（v2.0.57）：這個新球種資料庫（_NEW['path'] 那個資料夾）的 space 的別名；讀不到就 None，不影響讀字卡"""
    try:
        if _NEW.get('alias') is None:
            import labels
            sp = labels.space_for_folder(os.path.dirname(_NEW['path'])) if _NEW['path'] else None
            _NEW['alias'] = labels.aliases().get(sp, {}) if sp else {}
        return _NEW['alias'].get(lab)
    except Exception:
        _NEW['alias'] = {}
        return None


SHARP_PARTS, SHARP_PART_MIN = 4, 0.72   # 清楚的畫面（v2.0.84）：分四段，每一段都要這麼像才算同一個球種


def _part_min(a, b, parts=SHARP_PARTS):
    """左到右切成幾段分開比，最不像的那一段有多像。只差一個字的球種（BK滑球／CK滑球）整體 0.883 過得了門檻，
    但差的那個字那一段只有 0.58；認對的最低 0.83（12/15～12/20 筆電四場 731 張字卡）"""
    e = np.linspace(0, a.shape[1], parts + 1).astype(int)
    return min(_ncc(a[:, e[i]:e[i + 1]], b[:, e[i]:e[i + 1]]) for i in range(parts))


def _read_name_raw(img, scale=1.0, soft=False, lossy=False, allow_new=True):
    """soft：字是糊的（Windows 放大過的畫面存下來的字卡圖，重新整理時用）→ 跟放大畫面同一套模糊比對
    lossy：影片（壓縮過）→ 用亮度抓字，再用模糊比對。allow_new=False：對不到樣板就回傳 None，不暫時命名
    （影片一球會讀很多格，最後挑最清楚的那格才命名，免得同一個球種被拆成好幾個「新球種」）"""
    if lossy:
        return _read_name_lossy_multi(img, scale, allow_new)
    m = _clean_name_mask(_blue_text(img))
    t = _trim(m)
    if t is None or t.shape[1] < 10 * scale:
        return None, 0.0
    blurry = soft or abs(scale - 1.0) > 0.01
    lab, best = _match_name(t, scale, blurry)
    if lab is None:                          # 對不到 → 拿掉字卡外面的雜點再比一次（v2.0.90）
        c = _center_text(m, scale)
        if c is not None:
            m, t = c, _trim(c)
            lab, b2 = _match_name(t, scale, blurry)
            best = max(best, b2)
    if lab is None and not blurry:           # 一道光剛好掃過球種的字 → 光蓋住的地方不比（v2.0.90）
        lab, b2 = _match_glare(img, m)
        best = max(best, b2)
    if lab is not None or not allow_new:
        return lab, best
    # 沒看過的球種：先給一個暫時的名字（新球種1、新球種2…），同一個字樣每次都會給同一個名字
    v = cv2.resize(t.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA)
    return provisional(v, t.shape[1] / scale, blur=blurry), best


SHARP_MATCH = 0.88      # 字是固定像素畫的，認對的都 ≥0.95；KJ曲球 對到 S-曲球 只有 0.78 → 不夠像就當新球種


def _match_name(t, scale=1.0, blurry=False):
    """球種字的遮罩跟樣板比 → (球種 或 None, 最像的分數)；不暫時命名"""
    if blurry:
        return _read_name_scaled(t, scale)
    v = cv2.resize(t.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA)
    best = (None, 0.0)
    for lab, rep, w in _templates()['name']:
        if abs(w - t.shape[1]) > 8:
            continue
        s = _ncc(v, rep)
        if s > best[1] and (s < SHARP_MATCH or _part_min(v, rep) >= SHARP_PART_MIN):
            best = (lab, s)
    return best if best[1] >= SHARP_MATCH else (None, best[1])


# 12/17～12/26 比賽當下 9 場 2,533 張沒有雜點的字卡：字和字最多隔 4 格、整串的中心偏字卡中心 -3～+1 格
TEXT_GAP = 10       # 隔這麼多格就不是同一串字（字卡外面的雜點都離字 10 格以上）
TEXT_OFF = (-5, 3)  # 球種名稱一定在字卡正中間；前面的「S-」整個被光蓋掉時，剩下的「曲球」會偏 +8


def _center_text(m, scale=1.0):
    """只留字卡正中間那一串字（m、回傳的都是還沒切邊的遮罩）。壞球的字卡是圓的，左右兩邊露出後面的畫面，
    好球帶的淺藍框線、藍色的衣服會被當成字 → 變寬、對不到樣板，每次都變成一個「新球種N」（v2.0.90，工作單 #22）。
    沒有隔開的雜點、中間那串太窄、或拿掉之後字不在正中間 → None"""
    cols = np.nonzero(m.any(axis=0))[0]
    cuts = np.nonzero(np.diff(cols) >= TEXT_GAP * scale)[0]
    if len(cuts) == 0:
        return None
    a = [cols[0]] + [cols[i + 1] for i in cuts]
    b = [cols[i] for i in cuts] + [cols[-1]]
    mid = m.shape[1] / 2.0
    k = min(range(len(a)), key=lambda i: max(a[i] - mid, mid - b[i], 0))      # 離正中間最近的那一串
    off = ((a[k] + b[k] + 1) / 2.0 - mid) / scale
    if b[k] - a[k] + 1 < 20 * scale or not TEXT_OFF[0] <= off <= TEXT_OFF[1]:
        return None
    out = np.zeros_like(m)
    out[:, a[k]:b[k] + 1] = m[:, a[k]:b[k] + 1]
    return out


GLARE_R = 115           # 光蓋住的地方：紅色這麼亮（乾淨的球種字最多 94、字卡的底 40～70；光線 120～250）
GLARE_MAX = 0.4         # 字的範圍被蓋住超過這麼多就不猜
GLARE_PART = 0.5        # 分四段，每一段都要看得到這麼多（被蓋住的剛好是那個不一樣的字母就不能猜）
GLARE_MARGIN = 0.10     # 看得到的部分要贏第二像的球種這麼多
GLARE_COL = 0.5         # 有一整欄被蓋住超過這麼多就不猜：那裡可能藏著一個字母（強化curv 的 v 被蓋住，剩下的很像 強化cut）
GLARE_SIDE = 8          # 看得到的字左右各多看這麼多格（字和字最多隔 4 格，更外面不會再有字）


def _match_glare(img, m):
    """字卡剛出現時會有一道白光橫掃過去，剛好蓋到球種的字（12/19 第 530 球「S-指叉」的 S 下半被洗白 → 0.78，變成新球種169）：
    光蓋住的地方兩邊都不比，其他地方照原本的門檻。樣板都不像再跟已經暫時命名的「新球種N」比
    （順序不能反：以前被光蓋到的字形也存成新球種，會跟真正的樣板一樣像）。
    沒有光、蓋太多、有一整欄大半被蓋住（直的、斜的、圓的光）、分不出來 → (None, 分數)"""
    g = img[..., 2] > GLARE_R
    ink = m.astype(bool) & ~g
    ys, xs = np.nonzero(ink)
    if len(xs) == 0 or xs.max() - xs.min() < 20:
        return None, 0.0
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    hid = g[y0:y1, x0:x1]
    if hid.sum() < 3 or hid.mean() > GLARE_MAX:
        return None, 0.0
    if g[y0:y1, max(0, x0 - GLARE_SIDE):x1 + GLARE_SIDE].mean(axis=0).max() > GLARE_COL:
        return None, 0.0
    ink, seen = ink[y0:y1].astype(np.float32), (~g)[y0:y1].astype(np.float32)
    e = np.linspace(0, 96, SHARP_PARTS + 1).astype(int)
    win = {}

    def parts_ok(v, rep, see):
        for i, j in zip(e[:-1], e[1:]):
            k = see[:, i:j]
            if k.mean() < GLARE_PART or _ncc(v[:, i:j][k], rep[:, i:j][k]) < SHARP_PART_MIN:
                return False
        return True

    def rank(items):
        by = {}
        for lab, rep, w in items:
            w = int(round(w))
            if not x1 - x0 <= w <= x1 - x0 + 4:          # 最左、最右的筆畫可能被蓋住 → 可以比看到的寬一點
                continue
            key = _alias(lab) or lab
            for a in range(max(0, x1 - w), min(x0, ink.shape[1] - w) + 1):
                if not TEXT_OFF[0] <= a + (w - ink.shape[1]) / 2.0 <= TEXT_OFF[1]:
                    continue
                if (a, w) not in win:
                    win[a, w] = (cv2.resize(ink[:, a:a + w], (96, 20), interpolation=cv2.INTER_AREA),
                                 cv2.resize(seen[:, a:a + w], (96, 20), interpolation=cv2.INTER_AREA) > 0.99)
                v, see = win[a, w]
                s = _ncc(v[see], rep[see])
                if s > by.get(key, (0.0,))[0] and (s < SHARP_MATCH or parts_ok(v, rep, see)):
                    by[key] = (s, lab)
        rk = sorted(by.values(), reverse=True)
        if rk and rk[0][0] >= SHARP_MATCH and (len(rk) < 2 or rk[0][0] - rk[1][0] >= GLARE_MARGIN):
            return rk[0][1], rk[0][0]
        return None, rk[0][0] if rk else 0.0

    lab, best = rank(_templates()['name'])
    if lab is None:
        lab, b2 = rank(_new_items())
        best = max(best, b2)
    return lab, best


# ---- 沒看過的球種暫時命名 ----
_NEW = {'path': None, 'items': None, 'alias': None}


def set_new_names_path(path):
    """收集器開始時設定（db\new_pitch_names.npz）；沒設定就不做暫時命名。新球種的正名（labels.py）也在這時重新讀"""
    _NEW['path'], _NEW['items'], _NEW['alias'] = path, None, None
    _alias('')          # 開始時就讀好（比賽中第一次遇到新球種不用再讀雲端硬碟上的檔）


def _new_items():
    if _NEW['items'] is None:
        _NEW['items'] = []
        p = _NEW['path']
        if p and os.path.exists(p):
            z = np.load(p)
            for k in z.files:
                if k.startswith('rep|'):
                    lab = k.split('|', 1)[1]
                    _NEW['items'].append((lab, z[k].astype(np.float32), float(z['w|' + lab][0])))
    return _NEW['items']


def provisional(v, width, blur=False):
    """blur：糊的畫面兩邊都模糊再比（12/5 桌機：不模糊的話同一個球種會被拆成兩個「新球種」）"""
    if not _NEW['path'] or width < 20:
        return None
    items = _new_items()
    best = (None, 0.0)
    vb = cv2.GaussianBlur(v, (0, 0), SCALED_BLUR) if blur else v
    for lab, rep, w in items:
        if abs(w - width) > 4:
            continue
        s = _ncc(vb, cv2.GaussianBlur(rep, (0, 0), SCALED_BLUR) if blur else rep)
        if s > best[1]:
            best = (lab, s)
    if best[1] >= 0.85:
        return best[0]
    return _add_new(v, width)


def _add_new(v, width):
    """給一個新的暫時名字「新球種N」，存進 db\\new_pitch_names.npz"""
    items = _new_items()
    lab = f'新球種{len(items) + 1}'
    items.append((lab, v.astype(np.float32), float(width)))
    try:
        data = {}
        for l2, rep, w in items:
            data['rep|' + l2] = rep
            data['w|' + l2] = np.array([w], np.float32)
        np.savez_compressed(_NEW['path'], **data)
    except OSError:
        pass
    return lab


def _digit_best(c, k):
    """一塊字 → (數字, 差距)；大小跟樣板差太多的不比"""
    h, w = c.shape
    v = cv2.resize(c.astype(np.float32), (10, 14), interpolation=cv2.INTER_AREA)
    best = (None, 9.0)
    for ch, rep, tw, th in _templates()['digit']:
        if abs(tw - w / k) > 2 or abs(th - h / k) > 3:
            continue
        d = float(np.abs(v - rep).mean())
        if d < best[1]:
            best = (ch, d)
    return best


def _bbox(part):
    xs = np.nonzero(part.sum(axis=0))[0]
    ys = np.nonzero(part.sum(axis=1))[0]
    if not len(xs) or not len(ys):
        return None
    return xs[0], part[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]


def _split_wide(c, k=1.0):
    """影片：兩個數字被壓縮黏在一起（11/30 直播「144.8」的兩個 4 被橫線連成一塊寬 17）→
    中間每個位置都試著切開（兩邊再各去掉 0～2 行連接的細線），兩塊都像數字、加起來最像的那種切法"""
    w = c.shape[1]
    best = None
    for cut in range(max(1, int(w * 0.3)), min(w - 1, int(w * 0.7)) + 1):
        for tl in (0, 1, 2):
            for tr in (0, 1, 2):
                if cut - tl <= 0 or cut + tr >= w:
                    continue
                L, R = _bbox(c[:, :cut - tl]), _bbox(c[:, cut + tr:])
                if L is None or R is None:
                    continue
                a, b = _digit_best(L[1], k), _digit_best(R[1], k)
                if a[0] is None or b[0] is None or a[0] == '.' or b[0] == '.':
                    continue
                sc = a[1] + b[1]
                if best is None or sc < best[0]:
                    best = (sc, [(L[0], L[1]), (cut + tr + R[0], R[1])], max(a[1], b[1]))
    if best is None or best[2] > 0.2:
        return []
    return best[1]


LOSSY_DIGIT = 0.26   # 影片：數字形狀差距門檻（糊的「1」0.19～0.20、「8」0.20；「K」0.41 以上）
LOSSY_DIGIT_RELAX = 0.32   # 影片：0.26～0.32 之間的，要贏第二像的數字 LOSSY_DIGIT_MARGIN 才算
LOSSY_DIGIT_MARGIN = 0.08
LOSSY_SPEED_MAX = 185      # 影片：合理球速上限（R-速球 有 177.0、179.0）


def _luma_white_text(img):
    """影片：白字用亮度分（比字卡底色亮一半以上的就是字）。
    12/6 直播是桌機 175% 放大後再縮成 1080p 錄的，字很糊：「V>170、S<70」會把細的「1」整個吃掉
    （162.8 讀成 62.8、144.2 讀成 44.2，616 球只讀到 283 球）"""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    bg, hi = float(np.median(g)), float(np.percentile(g, 99))
    if hi - bg < 60:
        return np.zeros(g.shape, np.uint8)
    return (g > bg + 0.5 * (hi - bg)).astype(np.uint8)


def read_speed(img, scale=1.0, lossy=False):
    """scale：Windows 放大過的畫面直接在放大的解析度讀，大小門檻跟著放大（1＝原尺寸，跟以前一樣）
    lossy：影片 → 白字用亮度分、黏在一起的兩個數字先切開"""
    k = scale
    if img.size == 0 or img.shape[0] < 16 * k:
        return None
    import labels
    if not lossy:
        v = labels.fix_speed(_read_speed_mask(_white_text(img), k, False))
        return v if _speed_ok(v) else None      # 14.3 這種一定是少讀：留空（下一格再讀、收尾再試），不要記錯的（v2.0.83）
    # 影片：先用亮度分的字讀；讀不到或不合理（不在 100～175）再用原本的顏色門檻讀一次
    first = _read_speed_mask(_luma_white_text(img), k, True)
    if first is not None and 100 <= first <= LOSSY_SPEED_MAX:
        return first
    second = _read_speed_mask(_white_text(img), k, True)
    if second is not None and 100 <= second <= LOSSY_SPEED_MAX:
        return second
    # v2.0.64：兩種讀法都不合理 → 開頭的「1」沒讀到（47.2）就補回來
    v = labels.fix_speed(first if first is not None else second)
    return v if _speed_ok(v) else None          # 補了還是不合理（14.3）→ 留空，不要記錯的（v2.0.83）


def reread_speed(zone, card_box, ui_scale=1.0):
    """這一球收尾還是沒讀到球速 → 切下字卡、縮回原尺寸，用讀影片那套（比較不怕糊）再讀一次（v2.0.83）。
    Windows 放大 1.75 倍的畫面，8、9、4、6 常糊到跟樣板差一點點就整個放棄；縮回來的字跟存檔的字卡圖一樣，
    12/14～12/22 桌機 4 次 619 張：原本讀到的 574 張一張都沒讀錯，原本空白的 45 張讀回 43 張。約 4～5 ms，一球最多一次。"""
    x1, y1, x2, y2 = (int(v) for v in card_box)
    im = zone[max(0, y1):y2, max(0, x1):x2]
    if im.size == 0:
        return None
    s = ui_scale or 1.0
    if abs(s - 1.0) > 0.01:
        im = cv2.resize(im, (max(1, int(round(im.shape[1] / s))), max(1, int(round(im.shape[0] / s)))), interpolation=cv2.INTER_AREA)
    f = find_header(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
    if f is None:
        return None
    _, _, x, y, w = f
    cx = x + w // 2
    return read_speed(im[y + 55:y + 78, max(0, cx - 62):cx + 62], lossy=True)


def _read_speed_mask(m, k, lossy):
    scaled = abs(k - 1.0) > 0.01
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
    comps = []
    H, W = m.shape
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if x == 0 or x + w >= W:
            continue  # 碰到邊的是卡片邊框或背景碎點
        if lossy and 9 * k <= h <= 16 * k and 11 * k < w <= 24 * k:
            for dx, c in _split_wide((lab[y:y + h, x:x + w] == i).astype(np.uint8), k):
                comps.append((x + dx, c.shape[1], c.shape[0], c))
            continue
        if 9 * k <= h <= 16 * k and w <= 11 * k:
            comps.append((x, w, h, (lab[y:y + h, x:x + w] == i).astype(np.uint8)))
        elif h <= 4 * k and w <= 4 * k and a >= (2 * k if scaled else 2) and y >= H * 0.45:
            comps.append((x, w, h, (lab[y:y + h, x:x + w] == i).astype(np.uint8)))  # 小數點在下半部
    comps.sort(key=lambda c: c[0])
    v = _join_digits(comps, k, scaled, lossy)
    if (scaled or lossy) and not _speed_ok(v):
        # 兩個數字中間的小雜點先被當成小數點：「143.7」讀成 14.3、「151.7」只讀到 1.51（v2.0.83，工作單 #11）
        # → 每個小點都留著，看哪一個當小數點才是「三位數.一位數」；只有一種才算
        t = _join_digits(comps, k, scaled, lossy, all_dots=True)
        ok = {float(x) for x in (t[:i].replace('.', '') + t[i:i + 2] for i, ch in enumerate(t) if ch == '.')
              if re.fullmatch(r'\d{3}\.\d', x) and t[i + 2:].strip('.') == '' and _speed_ok(float(x))}
        if len(ok) == 1:
            return ok.pop()
    return v


def _speed_ok(v):
    return v is not None and 100 <= v <= LOSSY_SPEED_MAX


def _join_digits(comps, k, scaled, lossy, all_dots=False):
    """一個一個字塊由左到右認 → 球速（像 143.7 才算，不然 None）。all_dots：每個小點都留著，回傳字串（「14.3.7」）"""
    s = ''
    last_x = None
    for x, w, h, c in comps:
        if last_x is not None and x - last_x > 5 * k:
            break
        if (scaled or lossy) and h <= 4 * k:
            # 糊的畫面小數點形狀不準：下半部的小點就當小數點（不在最前面）
            if s and ('.' not in s or all_dots):
                s += '.'
                last_x = x + w
            continue
        if all_dots and w < 5 * k:
            return ''     # 小雜點是「3」斷掉的一角、剩下的看起來像「1」（133.6 → 113.6）：這麼窄的不是完整的數字，不猜
        v = cv2.resize(c.astype(np.float32), (10, 14), interpolation=cv2.INTER_AREA)
        by = {}
        for ch, rep, tw, th in _templates()['ldigit' if lossy else 'digit']:
            # 字卡背景是半透明的，字的高度可能少一兩個像素 → 大小放寬，比形狀
            if abs(tw - w / k) > 2 or abs(th - h / k) > 3:
                continue
            d = float(np.abs(v - rep).mean())
            if d < by.get(ch, 9.0):
                by[ch] = d
        rk = sorted(by.items(), key=lambda x: x[1])
        best = rk[0] if rk else (None, 9.0)
        ok = best[0] is not None and best[1] <= (LOSSY_DIGIT if lossy else 0.2)
        if lossy and not ok and best[0] is not None and best[1] <= LOSSY_DIGIT_RELAX:
            # 更糊的影片（12/8）：形狀差距 0.27～0.30，但明顯比第二像的數字像 → 也算
            ok = (rk[1][1] if len(rk) > 1 else 9.0) - best[1] >= LOSSY_DIGIT_MARGIN
        if not ok:
            if h <= 4:
                continue  # 小雜點（不是小數點）跳過就好，不要因為它停下來
            if s:
                break
            continue
        if best[0] == '.' and not s:
            continue  # 小數點不會在最前面
        s += best[0]
        last_x = x + w
    if all_dots:
        return s
    return float(s) if re.fullmatch(r'\d{2,3}\.\d', s) else None


def find_header(gray):
    """在灰階好球帶圖找 STRIKE／BALL 標題，回傳 (結果, 分數, x, y, 標題寬) 或 None"""
    best = None
    for hdr, tp in _templates()['hdr'].items():
        if gray.shape[0] < tp.shape[0] or gray.shape[1] < tp.shape[1]:
            continue
        r = cv2.matchTemplate(gray, tp, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx >= 0.8 and (best is None or mx > best[1]):
            best = (hdr, float(mx), loc[0], loc[1], tp.shape[1])
    return best


MARK_OFFSET = {'STRIKE': (-17, -9), 'BALL': (-25, -32)}  # 標記中心相對標題左上（1360 畫面）


def read_card(zone_img, ui_scale=1.0, lossy=False, allow_new=True):
    """zone_img：好球帶附近的畫面（任何大小）。字卡是 UI，固定像素大小，跟遊戲解析度無關：
    ui_scale＝UI 在這張畫面上的放大倍率（即時遊戲永遠是 1；影片＝記分板框寬 ÷ 331），會先縮回原尺寸。
    （2026-12-05 以前是照區域寬度縮成 1360 比例，1920 的遊戲畫面字卡會被縮成 0.7 倍而讀不到。）
    lossy：影片（壓縮過）→ 球種用亮度抓字＋模糊比對；allow_new：對不到樣板要不要暫時命名「新球種N」。
    回傳 dict(result, pitch, speed, header_xy, mark_xy, mark_found) 或 None；座標是換算前的 zone_img 座標。"""
    h0, w0 = zone_img.shape[:2]
    scale = 1.0
    img = zone_img
    if ui_scale and abs(ui_scale - 1.0) > 0.01:
        scale = 1.0 / ui_scale
        img = cv2.resize(zone_img, (int(round(w0 * scale)), int(round(h0 * scale))),
                         interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    f = find_header(g)
    if f is None:
        return None
    res, sc, x, y, w = f
    cx = x + w // 2
    if scale == 1.0:
        name, ns = read_name(img[y + 34:y + 56, max(0, cx - 62):cx + 62], lossy=lossy, allow_new=allow_new)
        spd = read_speed(img[y + 55:y + 78, max(0, cx - 62):cx + 62], lossy=lossy)
    else:
        # 放大過的畫面：標題在縮小圖找，球種、球速回到原本（放大的）圖讀，比較清楚
        u = ui_scale
        Y, CX = int(round(y * u)), int(round((x + w / 2) * u))
        x1 = max(0, CX - int(round(62 * u)))
        x2 = CX + int(round(62 * u))
        name, ns = read_name(zone_img[Y + int(round(34 * u)):Y + int(round(56 * u)), x1:x2], u,
                             lossy=lossy, allow_new=allow_new)
        spd = read_speed(zone_img[Y + int(round(55 * u)):Y + int(round(78 * u)), x1:x2], u, lossy=lossy)
    # 結果標記：卡片左上方，好球找藍、壞球找紅
    X0, Y0 = max(0, x - 60), max(0, y - 60)
    win = img[Y0:y + 10, X0:x + 20]
    found = False
    mx, my = x + MARK_OFFSET[res][0], y + MARK_OFFSET[res][1]
    if win.size:
        b, gg, r = [win[..., i].astype(int) for i in range(3)]
        if res == 'STRIKE':
            m = (b > 170) & (r < 90) & (b - gg > 70)
        else:
            m = (r > 170) & (b < 90) & (r - gg > 70)
        ys, xs = np.nonzero(m)
        if len(xs) > 20:
            mx, my = xs.mean() + X0, ys.mean() + Y0
            found = True
    inv = 1.0 / scale
    return {'result': res, 'header_score': round(sc, 3), 'pitch': name, 'name_score': round(ns, 3),
            'speed': spd, 'header_xy': (x * inv, y * inv), 'mark_xy': (mx * inv, my * inv),
            'mark_found': found, 'card_box': (int(max(0, x - 40) * inv), int(max(0, y - 6) * inv),
                                              int((x + w + 40) * inv), int((y + 80) * inv))}


TAB_BOX = (334, 20, 436, 58)   # 1360×768 上「TEAM」字的位置
_tab_anchor = None             # 上次在哪個對齊方式找到（UI 固定像素，但 TAB 大記分板貼左邊還是置中，1920 還沒驗證）


def is_tab_screen(frame, ui_scale=1.0):
    """整個遊戲畫面：TAB 畫面上方會出現「TEAM 1 2 3 …」的大記分板。
    UI 固定像素：1360 畫面就是 TAB_BOX；其他解析度依序試「置中、貼左、貼右」，找到後記住。"""
    global _tab_anchor
    tp = _templates()['tab']
    h, w = frame.shape[:2]
    s = ui_scale or 1.0
    order = ['tc', 'tl', 'tr']
    if _tab_anchor in order:
        order.remove(_tab_anchor)
        order.insert(0, _tab_anchor)
    seen = set()
    for anc in order:
        x1, y1, x2, y2 = ui_box(TAB_BOX, anc, w, h, s)
        if (x1, y1) in seen:
            continue
        seen.add((x1, y1))
        win = frame[y1:y2, x1:x2]
        if win.size == 0:
            continue
        g = cv2.cvtColor(win, cv2.COLOR_BGR2GRAY)
        if abs(s - 1.0) > 0.01:
            g = cv2.resize(g, (int(round(g.shape[1] / s)), int(round(g.shape[0] / s))), interpolation=cv2.INTER_AREA)
        if g.shape[0] < tp.shape[0] or g.shape[1] < tp.shape[1]:
            continue
        if float(cv2.matchTemplate(g, tp, cv2.TM_CCOEFF_NORMED).max()) > 0.7:
            _tab_anchor = anc
            return True
    return False
