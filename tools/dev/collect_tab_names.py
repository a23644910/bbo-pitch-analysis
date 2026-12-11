# -*- coding: utf-8 -*-
"""把 TAB 投手卡球種表裡「認不出來的名字」收起來給 Claude 看圖標（v2.0.52，P4-8）。

    python tools/dev/collect_tab_names.py 場次資料夾 [場次資料夾 …] --out 資料夾 [--known]

- 每個場次：存下來的 TAB 畫面（tab\\tabNNNN.png／jpg）讀投手卡的球種表（tabcards.pitch_menu），那時候的投手卡跟 add_throws 一樣算。
- 認不出來的格：一樣的字形（樣板大小的亮度 ≥ SAME）併成一組，每組存一張小圖 uNNN_<幾次>.png（名字＋等級那一塊，
  只有球種名字，沒有玩家 ID）；index.csv 寫每組在哪些場次、哪些卡、等級，還有「這張卡投過、但表上認得的格裡沒有的球種」（看圖標的提示）。
- --known：認得的名字每種也存最多 3 張（不同的卡），拿來檢查有沒有認錯。
- 最後打包成 <資料夾>.zip。標好的放進 tests/baseline/tab/names/（names.csv：file,name,grade）→ tools/dev/build_tab_names.py。
"""
import argparse
import csv
import os
import shutil
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tabcards  # noqa: E402
from add_throws import _imread, card_at, tab_frames  # noqa: E402

SAME = 0.95


def _imwrite(p, img):
    ok, b = cv2.imencode('.png', img)
    if ok:
        b.tofile(p)


def collect(games, out, known=False, log=print):
    groups = []        # [{'feat', 'img', 'n', 'where': Counter, 'grades': Counter, 'lossy': n, 'hint': Counter}]
    kn = defaultdict(list)
    n_tab = n_menu = 0
    for g in games:
        g = g.rstrip('\\/')
        src = os.path.join(g, 'pitches.csv')
        if not os.path.exists(src):
            log(f'{g}：沒有 pitches.csv，跳過')
            continue
        with open(src, encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        pts = sorted((float(r['unix_time']), r.get('pitcher_id') or '') for r in rows if r.get('unix_time'))
        thrown = defaultdict(Counter)
        for r in rows:
            if r.get('pitcher_id') and r.get('pitch'):
                thrown[r['pitcher_id']][r['pitch']] += 1
        name = os.path.basename(g)
        k_tab = k_menu = 0
        for i, t, fp in tab_frames(g):
            img = _imread(fp)
            if img is None:
                continue
            k_tab += 1
            lossy = fp.lower().endswith(('.jpg', '.jpeg'))
            m = tabcards.pitch_menu(img, 1.0, lossy=lossy, detail=True)
            card = card_at(pts, t)
            if not m or not tabcards.menu_ready(m):
                continue
            k_menu += 1
            names_on = {s['name'] for s in m if s['name']}
            hint = [n for n, c in thrown.get(card, Counter()).most_common() if n not in names_on and c >= 2]
            for s in m:
                crop = tabcards._crop_br(img, tabcards.slot_box(s['k']), 1.0)
                if s['name']:
                    if known and len(kn[s['name']]) < 3 and (name, card) not in [w for w, _ in kn[s['name']]]:
                        kn[s['name']].append(((name, card), crop))
                    continue
                c = tabcards._center(s['feat'])
                for gr in groups:
                    if tabcards._ncc(gr['feat'], c) >= SAME:
                        break
                else:
                    gr = {'feat': c, 'img': crop, 'n': 0, 'where': Counter(), 'grades': Counter(), 'lossy': 0, 'hint': Counter()}
                    groups.append(gr)
                gr['n'] += 1
                gr['where'][f'{name}:{card or "?"}'] += 1
                gr['grades'][s['grade']] += 1
                gr['lossy'] += lossy
                gr['hint'].update(hint)
        log(f'{name}：TAB {k_tab} 張、讀到球種表 {k_menu} 張')
        n_tab += k_tab
        n_menu += k_menu
    os.makedirs(out, exist_ok=True)
    groups.sort(key=lambda x: -x['n'])
    idx = []
    for j, gr in enumerate(groups, 1):
        fn = f"u{j:03d}_{gr['n']}.png"
        _imwrite(os.path.join(out, fn), gr['img'])
        idx.append({'file': fn, 'reads': gr['n'], 'video': gr['lossy'], 'grade': '／'.join(k for k, _ in gr['grades'].most_common()),
                    'where': '；'.join(f'{k}×{v}' for k, v in gr['where'].most_common(8)),
                    'hint': '、'.join(f'{k}×{v}' for k, v in gr['hint'].most_common(6))})
    with open(os.path.join(out, 'index.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=['file', 'reads', 'video', 'grade', 'where', 'hint'])
        w.writeheader()
        w.writerows(idx)
    with open(os.path.join(out, 'names.csv'), 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['file', 'name', 'grade'])
        for r in idx:
            w.writerow([r['file'], '', r['grade'].split('／')[0]])
    if known:
        kd = os.path.join(out, 'known')
        os.makedirs(kd, exist_ok=True)
        for nm, xs in kn.items():
            for j, ((gname, card), crop) in enumerate(xs, 1):
                _imwrite(os.path.join(kd, f'{nm}_{j}.png'.replace('/', '_')), crop)
    z = shutil.make_archive(out.rstrip('\\/'), 'zip', out)
    log(f'共 TAB {n_tab} 張、讀到球種表 {n_menu} 張；認不出來的名字 {len(groups)} 種（{sum(g["n"] for g in groups)} 格次）'
        + (f'；認得的名字 {len(kn)} 種' if known else '') + f' → {z}')
    return groups


def main(argv=None):
    ap = argparse.ArgumentParser(description='收集 TAB 投手卡球種表裡認不出來的名字')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--out', required=True)
    ap.add_argument('--known', action='store_true', help='認得的名字也存幾張（檢查認錯）')
    a = ap.parse_args(argv)
    collect(a.games, a.out, a.known)
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
