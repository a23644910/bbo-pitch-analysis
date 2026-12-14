# -*- coding: utf-8 -*-
"""TAB 卡片「潛能」牌子的內建樣板（v2.0.66）：tests/baseline/tab/pots/（labels.csv：file,text,kind,reads；
tools/dev/collect_tab_cards.py --kinds pot_b,pot_p 收的牌子小圖，Claude 看圖標的）→ engine/tab_pots.npz
（'pot|<名字>|<n>' → tabcards.pot_feat 四邊各裁 POT_TRIM 像素；float16）。

挑樣板：每個名字先放讀到最多次的那張，再一張一張（讀到多的先）用現有的樣板認——認不出來或認錯的那張也當樣板
（同一個名字最多 MAX_PER 張：牌子綠／紫、字發亮變黃、閃光特效蓋住一角都長得不一樣）。

    python tools/dev/build_tab_pots.py [--check]

--check：① 拿掉自己那張樣板考（同一個名字還有別的樣板時要認對；只有一張的要留空）；
② 拿掉那個名字全部的樣板（＝沒看過的潛能）考：一定要留空，不能認成別的。兩種都不能有認錯。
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

D = os.path.join(ROOT, 'tests', 'baseline', 'tab', 'pots')
OUT = os.path.join(ROOT, 'engine', tabcards.POT_FILE)
MAX_PER = 12


def load():
    with open(os.path.join(D, 'labels.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        im = cv2.imdecode(np.fromfile(os.path.join(D, r['file']), np.uint8), cv2.IMREAD_COLOR)
        out.append({'file': r['file'], 'text': r['text'], 'reads': int(r.get('reads') or 0), 'f': tabcards.pot_feat(im)})
    out.sort(key=lambda x: -x['reads'])
    return out


def pick(items):
    """→ {名字: [第幾張…]}"""
    chosen = {}
    for i, it in enumerate(items):
        if it['text'] not in chosen:
            chosen[it['text']] = [i]
    for _ in range(3):
        added = 0
        tp = {n: [tabcards.pot_template(items[j]['f']) for j in js] for n, js in chosen.items()}
        for i, it in enumerate(items):
            if i in chosen[it['text']] or len(chosen[it['text']]) >= MAX_PER:
                continue
            if tabcards.match_pot(it['f'], tp)[0] != it['text']:
                chosen[it['text']].append(i)
                tp[it['text']].append(tabcards.pot_template(it['f']))
                added += 1
        if not added:
            break
    return chosen


def check(items, chosen):
    tp_all = {n: [(j, tabcards.pot_template(items[j]['f'])) for j in js] for n, js in chosen.items()}
    ok = blank = bad = unseen_bad = 0
    for i, it in enumerate(items):
        tp = {n: [t for j, t in ts if j != i] for n, ts in tp_all.items()}
        tp = {n: ts for n, ts in tp.items() if ts}
        got = tabcards.match_pot(it['f'], tp)[0]
        if got == it['text']:
            ok += 1
        elif got is None:
            blank += 1
        else:
            bad += 1
            print('認錯', it['file'], it['text'], '→', got)
        tp2 = {n: ts for n, ts in tp.items() if n != it['text']}
        got2 = tabcards.match_pot(it['f'], tp2)[0]
        if got2 is not None:
            unseen_bad += 1
            print('沒看過的認錯', it['file'], it['text'], '→', got2)
    w_ok = sum(it['reads'] for i, it in enumerate(items))
    print(f'拿掉自己考：對 {ok}、留空 {blank}、認錯 {bad}（共 {len(items)} 張）；'
          f'拿掉那個名字全部的樣板（沒看過的潛能）：認錯 {unseen_bad}')
    return ok, blank, bad, unseen_bad, w_ok


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    items = load()
    chosen = pick(items)
    n_t = sum(len(v) for v in chosen.values())
    if a.check:
        _, _, bad, unseen_bad, _ = check(items, chosen)
        return 1 if bad or unseen_bad else 0
    out = {}
    for n, js in chosen.items():
        for k, j in enumerate(js):
            out[f'pot|{n}|{k}'] = tabcards.pot_template(items[j]['f']).astype(np.float16)
    np.savez_compressed(OUT, **out)
    print(f'{len(chosen)} 種潛能、{n_t} 個樣板 → {OUT}（{os.path.getsize(OUT) // 1024} KB）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
