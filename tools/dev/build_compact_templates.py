"""用 1v1 記分板截圖模擬 2v2/3v3 的小記分板，做出小記分板專用的樣板（compact_templates.npz）。

做法：1v1 截圖先讀出正確答案 → 縮小成 70.6%（隨機次像素位置）→ 用跟程式一樣的方式放大回來
→ 各欄位的軟遮罩取平均當樣板。只需要在開發時跑一次。
用法：python build_compact_templates.py <1v1 計數截圖資料夾...>
"""
import glob
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbreader as S  # noqa: E402

SC = 0.706


def simulate(im, tx, ty):
    """把 1v1 記分板縮成小記分板（像遊戲那樣），再用程式的方式放大回 1v1 座標。"""
    blur = cv2.GaussianBlur(im, (0, 0), 0.45 / SC)
    M = np.float32([[SC, 0, tx], [0, SC, ty]])
    small = cv2.warpAffine(blur, M, (S.SB_W, S.SB_H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return S._unshrink(small, (SC, tx, ty))


def main(folders):
    files = []
    for f in folders:
        files += glob.glob(os.path.join(f, '**', '*_sb.png'), recursive=True)
    acc = {}
    rng = np.random.default_rng(1)
    n = 0
    for p in sorted(files):
        im = cv2.imread(p)
        if im is None or im.shape[:2] != (S.SB_H, S.SB_W):
            continue
        S._compact = None
        r = S.read_scoreboard(im)
        if not r.get('visible') or r.get('compact'):
            continue
        n += 1
        labels = {'inn': r.get('inning'), 'half': r.get('half'), 'wspd': r.get('wind_speed'),
                  'wx': r.get('weather'), 'warrow': r.get('wind_dir') if r.get('wind_dir') is not None else 'none'}
        for _ in range(3):
            tx, ty = 100 + rng.random(), rng.random()
            u = simulate(im, tx, ty)
            for k, lab in labels.items():
                if lab is None:
                    continue
                m = S.compact_mask(u, k)
                key = (k, str(lab))
                if key not in acc:
                    acc[key] = [np.zeros_like(m), 0]
                acc[key][0] += m
                acc[key][1] += 1
    out = {}
    for (k, lab), (s, c) in sorted(acc.items()):
        out[f'{k}|{lab}'] = (s / c).astype(np.float32)
        print(k, lab, c)
    dst = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'compact_templates.npz')
    np.savez_compressed(dst, **out)
    print('samples', n, '→', dst)


if __name__ == '__main__':
    main(sys.argv[1:])
