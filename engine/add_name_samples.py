"""把新球種的字卡加進球種樣板。
用法：python add_name_samples.py 字卡圖.png=球種名 [...]
      python add_name_samples.py --base 字卡圖.png=球種名   ← 開發用：加進內建樣板 engine\\card_templates.npz
      python add_name_samples.py --video 字卡圖.png=球種名 [字卡圖.png=145.3 ...]
          ← 讀影片（直播錄影）的糊字卡：用讀影片的抓字法做「影片專用」樣板（vname／vdigit），
            只有讀影片時拿來比，即時讀法不受影響。「=數字」是球速（加數字樣板）。同一個球種／數字的多張會平均成一個。
字卡圖是 data\\captures\\bbo_xxx\\pitches 或 unknown 裡的 pXXXX_card.png。
預設存到 data\\learned\\card_names.npz（更新程式不會蓋掉）。"""
import os
import re
import sys
from collections import defaultdict

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cardreader as R  # noqa: E402
import paths  # noqa: E402

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'card_templates.npz')


def _card_rows(im):
    """字卡圖 → (球種那一行, 球速那一行)；找不到標題回 None"""
    f = R.find_header(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
    if f is None:
        return None
    _, _, x, y, w = f
    cx = x + w // 2
    return im[y + 34:y + 56, max(0, cx - 62):cx + 62], im[y + 55:y + 78, max(0, cx - 62):cx + 62]


def name_mask(im):
    """字卡圖 → 球種字的遮罩（跟 cardreader 讀的時候同一種處理）"""
    rows = _card_rows(im)
    if rows is None:
        return None
    return R._trim(R._clean_name_mask(R._blue_text(rows[0])))


def video_name_mask(im, blue=25):
    """影片的糊字卡 → 球種字的遮罩（跟讀影片時的抓法一樣：亮度＋藍色、拿掉兩端的雜點）"""
    rows = _card_rows(im)
    if rows is None:
        return None
    return R._lossy_mask(rows[0], 0.0, blue)


def _full_masks(ims):
    """同一個球種的好幾張 → 只留「字完整」的遮罩：最左邊的英文字母常被抹掉（變窄），
    做樣板前每張取原本抓法或藍色放寬抓法（兩種裡寬度接近這個球種完整寬度的），太窄的不用"""
    cand = []
    for im in ims:
        a, b = video_name_mask(im, 25), video_name_mask(im, 10)
        cand.append((a, b))
    widths = [t.shape[1] for pair in cand for t in pair if t is not None]
    if not widths:
        return []
    full = float(np.percentile(widths, 75))
    out = []
    for a, b in cand:
        for t in (a, b):
            if t is not None and abs(t.shape[1] - full) <= 3:
                out.append(t)
                break
    return out


def video_digit_parts(im, speed):
    """影片的糊字卡＋正確球速（字串，例如 '145.3'）→ [(數字, 遮罩)]。
    照讀影片時切數字的方法切；切出來的塊數跟答案的數字個數不一樣就不用（回傳空的）"""
    rows = _card_rows(im)
    if rows is None:
        return []
    ip, fp = speed.split('.')
    for m in (R._luma_white_text(rows[1]), R._white_text(rows[1])):
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        H, W = m.shape
        comps = []   # (x, 寬, 遮罩或 None＝小數點)
        for i in range(1, n):
            x, y, w, h, a = st[i]
            if x == 0 or x + w >= W:
                continue
            c = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
            if 9 <= h <= 16 and 11 < w <= 24:
                comps += [(x + dx, cc.shape[1], cc) for dx, cc in R._split_wide(c)]
            elif 9 <= h <= 16 and w <= 11:
                comps.append((x, w, c))
            elif h <= 4 and w <= 4 and a >= 2 and y >= H * 0.45:
                comps.append((x, w, None))
        comps.sort(key=lambda c: c[0])
        # 跟讀的時候一樣：從左邊開始，隔太遠（>5）就停；小數點前、後的數字個數都要跟答案一樣才用（免得錯位）
        seq, last = [], None
        for x, w, c in comps:
            if last is not None and x - last > 5:
                break
            seq.append(c)
            last = x + w
        dots = [i for i, c in enumerate(seq) if c is None]
        if not dots:
            continue
        d = dots[0]
        before, after = seq[:d], [c for c in seq[d + 1:] if c is not None][:len(fp)]
        if len(before) == len(ip) and len(after) == len(fp) and all(c is not None for c in before):
            return list(zip(ip + fp, before + after))
    return []


def add(items, target=None):
    """items：[(字卡圖 BGR, 球種名)]。回傳加了幾個。"""
    target = target or paths.LEARNED_NAMES
    os.makedirs(os.path.dirname(target), exist_ok=True)
    z = dict(np.load(target)) if os.path.exists(target) else {}
    pre = 's' if target == BASE else 'l'
    used = [int(k.split('|')[2][1:]) for k in z if k.startswith('name|')]
    idx = 1 + max(used) if used else 1
    n = 0
    for im, lab in items:
        t = name_mask(im)
        if t is None:
            continue
        z[f'name|{lab}|{pre}{idx}'] = cv2.resize(t.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA)
        z[f'namew|{lab}|{pre}{idx}'] = np.array([t.shape[1]], np.float32)
        idx += 1
        n += 1
    if n:
        np.savez_compressed(target, **z)
        R.reload_templates()
    return n


def add_video(items, target=None, tag='v', min_samples=2):
    """影片專用樣板：items＝[(字卡圖 BGR, 球種名或球速字串)]。同一個球種（數字）的平均成一個樣板。
    tag：樣板編號的開頭（同一個 tag 再加一次會換掉，例如 tag='v1208' 是 12/8 直播做的）。
    min_samples：一個球種至少要幾張（字完整的）才做樣板——只有一張的太看那張的糊法，
    會讓只差一個字母、還沒看過的球種對上（12/6 只有一張的「CK滑球」→ 12/8 的 JK滑球 12 球認成 CK滑球）。回傳 (球種數, 數字數)"""
    target = target or paths.LEARNED_NAMES
    os.makedirs(os.path.dirname(target), exist_ok=True)
    z = dict(np.load(target)) if os.path.exists(target) else {}
    name_ims, digits = defaultdict(list), defaultdict(list)
    for im, lab in items:
        if re.fullmatch(r'\d{2,3}\.\d', lab):
            for ch, c in video_digit_parts(im, lab):
                digits[ch].append(c)
        else:
            name_ims[lab].append(im)
    names = {lab: ts for lab, ts in ((lab, _full_masks(ims)) for lab, ims in name_ims.items()) if len(ts) >= min_samples}
    # 樣板編號要每個都不一樣（讀的時候用編號配對樣板和寬度）：<tag>_<序號>
    for k in [k for k in z if k.split('|')[0] in ('vname', 'vnamew', 'vdigit', 'vdigitwh')
              and k.split('|')[2].rsplit('_', 1)[0] == tag]:
        del z[k]
    i = 0
    for lab, ts in names.items():
        i += 1
        z[f'vname|{lab}|{tag}_{i}'] = np.mean([cv2.resize(t.astype(np.float32), (96, 20), interpolation=cv2.INTER_AREA)
                                              for t in ts], axis=0).astype(np.float32)
        z[f'vnamew|{lab}|{tag}_{i}'] = np.array([float(np.mean([t.shape[1] for t in ts]))], np.float32)
    for ch, cs in digits.items():
        i += 1
        z[f'vdigit|{ch}|{tag}_{i}'] = np.mean([cv2.resize(c.astype(np.float32), (10, 14), interpolation=cv2.INTER_AREA)
                                              for c in cs], axis=0).astype(np.float32)
        z[f'vdigitwh|{ch}|{tag}_{i}'] = np.array([float(np.median([c.shape[1] for c in cs])),
                                                 float(np.median([c.shape[0] for c in cs]))], np.float32)
    if names or digits:
        np.savez_compressed(target, **z)
        R.reload_templates()
    return len(names), len(digits)


def main(argv):
    target = BASE if '--base' in argv else paths.LEARNED_NAMES
    video = '--video' in argv
    items = []
    for it in argv:
        if it.startswith('--'):
            continue
        path, lab = it.rsplit('=', 1)
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if im is None or (video_name_mask(im) if video else name_mask(im)) is None:
            print('讀不到球種字：', path)
            continue
        items.append((im, lab))
    if video:
        nn, nd = add_video(items, target)
        print(f'加入影片專用樣板：球種 {nn} 個、數字 {nd} 個 → {target}')
        return
    n = add(items, target)
    print(f'加入 {n} 個樣板 → {target}')


if __name__ == '__main__':
    main(sys.argv[1:])
