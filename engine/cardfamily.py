# -*- coding: utf-8 -*-
"""同一個選手的投手卡（v2.0.33）：名字一樣（不看年份、卡色）→ 預測球種時資料合在一起。

使用者 12/10：同一個人的卡，不管年份、卡色，球種和投球姿勢基本上一樣，差別只在數值；配球只差個人偏好。
例外（不多）：韓版／台版的卡不同、以前改版只改新卡、同一人黃卡以下 vs 紅卡以上球種不同、2022 以後中職卡
→ 這裡只看名字；球種對不上的（例外）在 predict 裡分開（predict.family_conflict）。

怎麼比名字：名字條（<id>_bar.png）→ 名字那塊的「白字蓋住多少」（每個通道從底色往白色走了多少取最小，不管卡色）
→ 開頭的年份（兩個數字＋空白）拿掉、後面隔太遠的東西（滑鼠游標）拿掉 → 比較清楚的那張模糊到跟另一張差不多
→ 整個名字最像的位置 ≥ FULL，而且那個位置上每一小段（約一個字寬）都 ≥ STRIP。
12/10 用比賽當下 155 張＋直播 219 張卡、看圖標的 64 對（分數 0.82～0.95 最難分的那段）：同一人 39/49 合得到、
不同人（鄭佑英／鄭海英、韓賢熙／柳賢振、林晨樺／林朝皇…只差一個字的）0/15 誤合；全部 374 張找到 294 張有同名的卡。
用它預測（考 12/8 以後的對手）：有猜球種的球 374 → 453（+21%），多出來的 79 球第一名 46%、前兩名 70%，整體準度不變。

結果存在資料庫資料夾的 card_family.json（兩台共用；筆電沒有直播的卡圖，就用桌機算好的）。
用法：python engine/cardfamily.py   （重算、列出同一個選手的卡）
"""
import glob
import json
import os
import sys

import cv2
import numpy as np

FULL = 0.85          # 整個名字
STRIP = 0.6          # 每一小段（約一個字寬）
STRIP_W, STRIP_STEP = 12, 4
PRE = 0.74           # 先用二值名字粗篩（快），過了才細比
CURSOR_GAP = 9       # 名字後面隔這麼遠的東西不算名字（滑鼠游標）
BLURS = (0.3, 0.5, 0.7, 0.9, 1.1, 1.4)
CACHE = 'card_family.json'


def name_feat(bar):
    """名字條圖 → 名字部分的特徵（不含年份）；讀不到回傳 None"""
    import pitcherdb as P
    import store
    if bar is None:
        return None
    m = store.bar_mask(bar)
    if m is None:
        return None
    nm = m[1]
    sg = store._segs(nm, n=99)
    if not sg:
        return None
    # 年份：兩個數字（中間隔 ≤4）＋空白（≥4）。12/10 的 374 張卡：年份後面的空白都是 4～6、兩個數字中間 1～4；
    # 只看 store._year_glyphs（空白 ≥2）會把「SM」ITH 這種開頭兩個窄字母的名字當成年份
    i0 = 2 if (len(sg) > 2 and store._year_glyphs(nm) is not None and sg[2][0] - sg[1][1] >= 4
               and sg[1][0] - sg[0][1] <= 4) else 0
    # 比較糊時兩個數字黏成一塊（寬 11～16）＋空白 ≥4 也是年份（12/10 的 374 張卡沒有這種、也沒有誤判）
    if not i0 and len(sg) > 1 and 11 <= sg[0][1] - sg[0][0] <= 16 and sg[1][0] - sg[0][1] >= 4:
        i0 = 1
    x0, x1 = sg[i0]
    for a, b in sg[i0 + 1:]:
        if a - x1 >= CURSOR_GAP:
            break
        x1 = b
    if x1 - x0 < 6:
        return None
    nx1, ny1, nx2, ny2 = P.NAME_BOX
    bx, by = P.BAR_BOX[:2]
    reg = bar[ny1 - by:ny2 - by, nx1 - bx:nx2 - bx].astype(np.float32)
    if reg.shape[:2] != nm.shape[:2]:
        return None
    bg = np.median(reg.reshape(-1, 3), 0)
    alpha = np.clip(((reg - bg) / np.maximum(255.0 - bg, 1.0)).min(2), 0, 1)[:, x0:x1]
    mask = nm[:, x0:x1].astype(np.float32)
    f = {'w': x1 - x0, 'alpha': alpha,
         'mpad': cv2.GaussianBlur(np.pad(mask, ((3, 3), (6, 6))), (0, 0), 0.6),
         'mb': cv2.GaussianBlur(mask, (0, 0), 0.6), 'sharp': _sharp(alpha)}
    f['blur'] = [(s, cv2.GaussianBlur(alpha, (0, 0), s)) for s in BLURS]
    f['blur'] = [(s, a, _sharp(a)) for s, a in f['blur']]
    return f


def _sharp(a):
    gx = np.diff(a, axis=1)
    return float((gx * gx).mean() / max(1e-6, float((a * a).mean())))


def _ncc_max(big, ref):
    if ref.std() == 0 or big.shape[0] < ref.shape[0] or big.shape[1] < ref.shape[1]:
        return 0.0, (0, 0)
    r = cv2.matchTemplate(big, ref, cv2.TM_CCOEFF_NORMED)
    _, v, _, loc = cv2.minMaxLoc(r)
    return float(v), loc


def _pre(fa, fb):
    """粗篩：二值名字（模糊 0.6）"""
    best = 0.0
    for x, y in ((fa, fb), (fb, fa)):
        if x['mpad'].shape[1] >= y['mb'].shape[1]:
            best = max(best, _ncc_max(x['mpad'], y['mb'])[0])
    return best


def same_name(fa, fb):
    """兩張卡的名字 → (整個名字, 最差的一小段)"""
    if fa is None or fb is None or min(fa['w'], fb['w']) < 0.75 * max(fa['w'], fb['w']):
        return 0.0, 0.0
    A, B = fa['alpha'], fb['alpha']
    # 比較清楚的那張模糊到跟另一張差不多（筆電清楚、桌機放大糊、直播壓縮糊）
    if fa['sharp'] > fb['sharp']:
        cand = [(abs(sh - fb['sharp']), s, a) for s, a, sh in fa['blur']] + [(abs(fa['sharp'] - fb['sharp']), 0, A)]
        A = min(cand, key=lambda x: x[0])[2]
    else:
        cand = [(abs(sh - fa['sharp']), s, a) for s, a, sh in fb['blur']] + [(abs(fa['sharp'] - fb['sharp']), 0, B)]
        B = min(cand, key=lambda x: x[0])[2]
    best = (0.0, 0.0)
    for X, Y in ((A, B), (B, A)):
        px = max(5, (Y.shape[1] - X.shape[1]) // 2 + 5)
        Xp = np.pad(X, ((2, 2), (px, px)))
        v, (lx, ly) = _ncc_max(Xp, Y)
        if v <= best[0]:
            continue
        win = Xp[ly:ly + Y.shape[0], lx:lx + Y.shape[1]]
        worst = 1.0
        for x in range(0, max(1, Y.shape[1] - STRIP_W + 1), STRIP_STEP):
            p, q = win[:, x:x + STRIP_W], Y[:, x:x + STRIP_W]
            pa, qa = p - p.mean(), q - q.mean()
            d = float(np.sqrt((pa * pa).sum() * (qa * qa).sum()))
            if d > 1e-6:
                worst = min(worst, float((pa * qa).sum()) / d)
        best = (v, worst)
    return best


def is_same(fa, fb):
    if fa is None or fb is None or min(fa['w'], fb['w']) < 0.75 * max(fa['w'], fb['w']):
        return False
    if _pre(fa, fb) < PRE:
        return False
    full, worst = same_name(fa, fb)
    return full >= FULL and worst >= STRIP


# ---------------------------------------------------------------
# 卡片來源、快取
# ---------------------------------------------------------------
def sources(main_folder=None):
    """{前綴: 投手卡資料夾}：平常比賽的（前綴空白）＋這台電腦上的直播資料庫（space:）"""
    import paths
    out = {'': main_folder or paths.DB}
    try:
        import opponents
        for sp, f in opponents.video_folders().items():
            out[sp + ':'] = f
    except Exception:
        pass
    return out


def _bar_files(folder):
    return {os.path.basename(p)[:-8]: p for p in glob.glob(os.path.join(folder, 'pitchers', 'P*_bar.png'))}


def _sig(p):
    st = os.stat(p)
    return f'{int(st.st_mtime)}:{st.st_size}'


def _read(p):
    try:
        return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)
    except (OSError, ValueError):
        return None


def load(main_folder=None):
    """快取的結果：{卡: [同一個選手的其他卡]}（沒算過回傳 {}）"""
    import paths
    p = os.path.join(main_folder or paths.DB, CACHE)
    try:
        with open(p, encoding='utf-8') as f:
            return {k: list(v) for k, v in json.load(f).get('nb', {}).items()}
    except (OSError, ValueError):
        return {}


def update(main_folder=None, srcs=None, verbose=False):
    """重算有變的卡（新的卡、名字條圖換過的），其他沿用快取；這台電腦沒有的直播資料庫照舊保留。回傳 {卡: [同選手的卡]}"""
    import paths
    main_folder = main_folder or paths.DB
    srcs = srcs or sources(main_folder)
    path = os.path.join(main_folder, CACHE)
    try:
        with open(path, encoding='utf-8') as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    sigs_old = old.get('sigs', {})
    nb_old = {k: set(v) for k, v in old.get('nb', {}).items()}
    here = set(srcs)
    keep_other = lambda k: (k.split(':', 1)[0] + ':' if ':' in k else '') not in here   # noqa: E731（別台電腦的直播資料庫）
    files, sigs = {}, {}
    for pre, folder in srcs.items():
        for pid, p in _bar_files(folder).items():
            files[pre + pid] = p
            sigs[pre + pid] = _sig(p)
    for k, s in sigs_old.items():
        if keep_other(k):
            sigs[k] = s
    changed = {k for k in files if sigs_old.get(k) != sigs[k]}
    gone = {k for k in sigs_old if k not in sigs}
    if not changed and not gone and old.get('v') == 1:
        return {k: sorted(v) for k, v in nb_old.items()}
    feats = {k: name_feat(_read(p)) for k, p in files.items()}
    nb = {}
    for k, v in nb_old.items():
        if k in gone:
            continue
        if k in changed:          # 重算；跟這台看不到的卡（別台電腦的直播資料庫）的關係沒辦法重比，照舊保留
            kept = {b for b in v if keep_other(b)}
        elif keep_other(k):       # 別台電腦的卡：照舊（拿掉不見的）
            kept = set(v) - gone
        else:
            kept = set(v) - gone - changed
        if kept:
            nb[k] = kept
    keys = sorted(feats)
    for a in sorted(changed):
        for b in keys:
            if b == a or (b in changed and b < a):
                continue
            if is_same(feats[a], feats[b]):
                nb.setdefault(a, set()).add(b)
                nb.setdefault(b, set()).add(a)
    nb = {k: v for k, v in nb.items() if v}
    data = {'v': 1, 'sigs': sigs, 'nb': {k: sorted(v) for k, v in sorted(nb.items())}}
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    if verbose:
        print(f'[同選手的卡] 重算 {len(changed)} 張、共 {len(nb)} 張有同名的卡')
    return data['nb']


def neighbors(key, main_folder=None, srcs=None, _cache={}):
    """還沒算過的卡（比賽中第一次出現）：當下跟所有卡比一次"""
    srcs = srcs or sources(main_folder)
    pre = key.split(':', 1)[0] + ':' if ':' in key else ''
    pid = key.split(':', 1)[1] if ':' in key else key
    if pre not in srcs:
        return []
    fa = name_feat(_read(os.path.join(srcs[pre], 'pitchers', f'{pid}_bar.png')))
    if fa is None:
        return []
    ck = tuple(sorted(srcs.items()))
    if ck not in _cache:
        _cache.clear()
        _cache[ck] = {p + k: name_feat(_read(f)) for p, folder in srcs.items() for k, f in _bar_files(folder).items()}
    return sorted(k for k, fb in _cache[ck].items() if k != key and is_same(fa, fb))


def main():
    import paths
    nb = update(verbose=True)
    meta = {}
    try:
        with open(os.path.join(paths.DB, 'pitchers.json'), encoding='utf-8') as f:
            meta = json.load(f)
    except (OSError, ValueError):
        pass
    seen = set()
    for k in sorted(nb):
        if k in seen:
            continue
        grp = sorted({k} | set(nb[k]))
        seen |= set(grp)
        names = [f"{g}{'（' + meta[g]['name'] + '）' if meta.get(g, {}).get('name') else ''}" for g in grp]
        print('  ' + '、'.join(names))
    return 0


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main())
