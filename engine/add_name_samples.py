"""把新球種的字卡加進球種樣板。
用法：python add_name_samples.py 字卡圖.png=球種名 [...]
      python add_name_samples.py --base 字卡圖.png=球種名   ← 開發用：加進內建樣板 engine\\card_templates.npz
字卡圖是 data\\captures\\bbo_xxx\\pitches 或 unknown 裡的 pXXXX_card.png。
預設存到 data\\learned\\card_names.npz（更新程式不會蓋掉）。"""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cardreader as R  # noqa: E402
import paths  # noqa: E402

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'card_templates.npz')


def name_mask(im):
    """字卡圖 → 球種字的遮罩（跟 cardreader 讀的時候同一種處理）"""
    f = R.find_header(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
    if f is None:
        return None
    _, _, x, y, w = f
    cx = x + w // 2
    return R._trim(R._clean_name_mask(R._blue_text(im[y + 34:y + 56, max(0, cx - 62):cx + 62])))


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


def main(argv):
    target = BASE if '--base' in argv else paths.LEARNED_NAMES
    items = []
    for it in argv:
        if it.startswith('--'):
            continue
        path, lab = it.rsplit('=', 1)
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if im is None or name_mask(im) is None:
            print('讀不到球種字：', path)
            continue
        items.append((im, lab))
    n = add(items, target)
    print(f'加入 {n} 個樣板 → {target}')


if __name__ == '__main__':
    main(sys.argv[1:])
