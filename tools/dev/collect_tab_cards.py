# -*- coding: utf-8 -*-
"""把 TAB 畫面右下兩張卡的「訓練種類」「潛能」「名字條」收起來給 Claude 看圖標（v2.0.64，P4-4 還沒做的部分）。

    python tools/dev/collect_tab_cards.py 場次資料夾 [場次資料夾 …] --out 資料夾

- 每個場次：存下來的 TAB 畫面（tab\\tabNNNN.png／jpg），標題列「右投／右打」讀得到的卡才算（tabcards.hand）。
- 小圖：打者卡／投手卡的訓練種類（title_b／title_p，標題列星星右邊的字，例如 爆發力訓練；12/14 標好、做成 engine/tab_train.npz）、
  潛能牌子（pot_b／pot_p，綠色或紫色的牌子，一個一張；tabcards.pot_slots）、名字條（name_b／name_p）。
  一樣的（灰階 ≥ SAME）併成一組，每組存一張 <種類>_NNN_<幾次>.png；index.csv 寫每組在哪些場次、投手卡的編號（投手卡那兩種）、
  打者卡的五項等級＋天氣（打者卡那兩種，看圖標時對照）。
- 只有卡上印的字（潛能名稱、職棒選手名字），沒有玩家 ID。打包成 <資料夾>.zip。
- 標好的放 tests/baseline/tab/cards/（labels.csv：file,kind,text）之後做成樣板讀（還沒做）。
"""
import argparse
import csv
import os
import shutil
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tabcards  # noqa: E402
from add_throws import _imread, card_at, tab_frames  # noqa: E402

SAME = 0.95
KINDS = {'title_b': ('batter', tabcards.TITLE_BOX), 'title_p': ('pitcher', tabcards._up(tabcards.TITLE_BOX)),
         'pot_b': ('batter', None), 'pot_p': ('pitcher', None),
         'name_b': ('batter', tabcards.NAMEBAR_BOX), 'name_p': ('pitcher', tabcards._up(tabcards.NAMEBAR_BOX))}


def _feat(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g -= g.mean()
    return g / (np.linalg.norm(g) + 1e-6)


def _imwrite(p, img):
    ok, b = cv2.imencode('.png', img)
    if ok:
        b.tofile(p)


def collect(games, out, log=print, kinds=None):
    use = {k: v for k, v in KINDS.items() if not kinds or k in kinds}
    groups = {k: [] for k in use}
    n_tab = 0
    for g in games:
        g = g.rstrip('\\/')
        name = os.path.basename(g)
        rows = []
        p = os.path.join(g, 'pitches.csv')
        if os.path.exists(p):
            with open(p, encoding='utf-8-sig') as f:
                rows = list(csv.DictReader(f))
        pts = sorted((float(r['unix_time']), r.get('pitcher_id') or '') for r in rows if r.get('unix_time'))
        k = 0
        for i, t, fp in tab_frames(g):
            img = _imread(fp)
            if img is None:
                continue
            lossy = fp.lower().endswith(('.jpg', '.jpeg'))
            seen = {w: tabcards.hand(img, w, 1.0) is not None for w in ('batter', 'pitcher')}
            if not any(seen.values()):
                continue
            k += 1
            bat = tabcards.batter(img, 1.0, lossy) if seen['batter'] else None
            card = card_at(pts, t) if seen['pitcher'] else ''
            for kind, (who, box) in use.items():
                if not seen[who]:
                    continue
                if box is None:      # 潛能牌子：一個一張
                    crops = [c for _, c in tabcards.pot_slots(img, who, 1.0)]
                else:
                    crops = [tabcards._crop_br(img, box, 1.0)]
                for crop in crops:
                    if crop is None:
                        continue
                    f = _feat(crop)
                    for gr in groups[kind]:
                        if gr['feat'].shape == f.shape and float((gr['feat'] * f).sum()) >= SAME:
                            break
                    else:
                        gr = {'feat': f, 'img': crop, 'n': 0, 'where': Counter(), 'hint': Counter(), 'lossy': 0}
                        groups[kind].append(gr)
                    gr['n'] += 1
                    gr['lossy'] += lossy
                    gr['where'][name] += 1
                    if who == 'pitcher' and card:
                        gr['hint'][card] += 1
                    if who == 'batter' and bat:
                        gr['hint'][tabcards.card_key(bat)] += 1
        log(f'{name}：TAB {k} 張讀得到卡')
        n_tab += k
    os.makedirs(out, exist_ok=True)
    idx = []
    for kind, grs in groups.items():
        grs.sort(key=lambda x: -x['n'])
        for j, gr in enumerate(grs, 1):
            fn = f"{kind}_{j:03d}_{gr['n']}.png"
            _imwrite(os.path.join(out, fn), gr['img'])
            idx.append({'file': fn, 'kind': kind, 'reads': gr['n'], 'video': gr['lossy'],
                        'where': '；'.join(f'{a}×{b}' for a, b in gr['where'].most_common(6)),
                        'hint': '；'.join(f'{a}×{b}' for a, b in gr['hint'].most_common(4))})
    with open(os.path.join(out, 'index.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=['file', 'kind', 'reads', 'video', 'where', 'hint'])
        w.writeheader()
        w.writerows(idx)
    with open(os.path.join(out, 'labels.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['file', 'kind', 'text'])
        for r in idx:
            w.writerow([r['file'], r['kind'], ''])
    z = shutil.make_archive(out.rstrip('\\/'), 'zip', out)
    log(f'共 TAB {n_tab} 張；' + '、'.join(f'{k} {len(v)} 種' for k, v in groups.items()) + f' → {z}')
    return groups


def main(argv=None):
    ap = argparse.ArgumentParser(description='收集 TAB 卡片的潛能、名字條小圖（看圖標用）')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--out', required=True)
    ap.add_argument('--kinds', default='', help='只收這幾種，逗號分開（例：pot_b,pot_p）；預設全部')
    a = ap.parse_args(argv)
    import glob
    games = []
    for g in a.games:          # Windows 的 cmd 不會展開 *：這裡自己展開
        games += [d for d in sorted(glob.glob(g)) if os.path.isdir(d)] if any(c in g for c in '*?[') else [g]
    collect(games, a.out, kinds=[k for k in a.kinds.split(',') if k] or None)
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
