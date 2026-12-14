# -*- coding: utf-8 -*-
"""TAB 卡片「訓練種類」的內建樣板（v2.0.64）：tests/baseline/tab/train/（labels.csv：file,text,reads；看圖標的小圖，
tools/dev/collect_tab_cards.py 收的 title_* 那種）→ engine/tab_train.npz（'train|<名字>|<n>' → TRAIN_BOX 那塊的 name_feat，
四邊各裁 2／3 像素讓它可以在小圖裡左右上下移動對齊；float16）。空的（text 空白＝沒有訓練）不做樣板（程式看亮度就知道是空的）。

    python tools/dev/build_tab_train.py [--check]

--check：拿掉自己那張樣板考一次（還有同一個名字的其他樣板時要認對；只有一張的要留空，不能認錯）。
"""
import argparse
import csv
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tabcards  # noqa: E402

D = os.path.join(ROOT, 'tests', 'baseline', 'tab', 'train')
OUT = os.path.join(ROOT, 'engine', tabcards.TRAIN_FILE)
W = tabcards.TRAIN_BOX[2] - tabcards.TRAIN_BOX[0]


def load():
    with open(os.path.join(D, 'labels.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        im = cv2.imdecode(np.fromfile(os.path.join(D, r['file']), np.uint8), cv2.IMREAD_COLOR)
        out.append((r['file'], r['text'], tabcards.train_feat(im[:, :W])))
    return out


def template(f):
    return f[2:-2, 3:-3]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    items = load()
    if a.check:
        ok = bad = blank = 0
        for i, (fn, text, f) in enumerate(items):
            tp = {}
            for j, (_, t2, f2) in enumerate(items):
                if j != i and t2:
                    tp.setdefault(t2, []).append(template(f2))
            got = tabcards.match_train(f, tp)[0]
            if got == text:
                ok += 1
            elif got is None and text not in tp:
                blank += 1          # 只有一張的名字：拿掉自己就沒有樣板，留空是對的
            else:
                bad += 1
                print('認錯', fn, text, '→', got)
        print(f'拿掉自己考：對 {ok}、沒樣板留空 {blank}、認錯 {bad}（共 {len(items)}）')
        return 1 if bad else 0
    z = {}
    n = {}
    for fn, text, f in items:
        if not text:
            continue
        n[text] = n.get(text, 0) + 1
        z[f'train|{text}|{n[text]}'] = template(f).astype(np.float16)
    np.savez_compressed(OUT, **z)
    print(f'{len(n)} 種、{len(z)} 個樣板 → {OUT}')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
