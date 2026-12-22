# -*- coding: utf-8 -*-
"""出手判斷的 kNN 資料（engine/release_model.npz）：讀過的直播每一球藍圈第一次看到後 0.2 秒的路線特徵、
在不在好球帶外、球種（v2.0.43，P5-1）。

    python tools/dev/build_release_model.py 場次資料夾… [--out engine/release_model.npz] [--cv]

- 場次資料夾要有 pitches.csv、tracks_full.jsonl（tools/dev/add_tracks.py 補的）。
- 比賽當下每秒只看 10 次（桌機放大畫面 5 次）、球在飛 30（15）次，第一次看到藍圈會晚 0～0.1（0.2）秒 →
  每一球除了影片每一格的版本，再做這兩種取樣的版本（固定亂數種子），三種都放進去。
- 只有座標、好壞、球種名字（遊戲裡的），沒有玩家 ID。
- --cv：每一部直播輪流拿掉、用其他的考（好球帶內外猜對幾 %、≥80% 說壞球的準度）。
"""
import argparse
import csv
import os
import random
import sys
from collections import Counter

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import movement  # noqa: E402

MODES = ((None, None), (0.1, 30), (0.2, 15))   # (閒置時隔幾秒看一次, 球在飛每秒幾張)
MIN_NAME = 15


def resample(mv, idle, fps, rng):
    """影片每一格的路線 → 比賽當下那種取樣：第一次看到晚 0～idle 秒，之後每 1/fps 秒一張"""
    if idle is None:
        return mv
    t = mv[0][0] + rng.uniform(0, idle)
    out = []
    while t <= mv[-1][0] + 1e-6:
        p = movement.pos(mv, t)
        if p is not None:
            out.append((t, p[0], p[1]))
        t += 1.0 / fps
    return out


def samples(rows, tracks, rng):
    """[(特徵, 好球帶外 0/1, 球種名字, 模式)]"""
    out = []
    for r in rows:
        try:
            d = tracks.get(int(r.get('idx')))
        except (TypeError, ValueError):
            continue
        o = movement.out_of_zone(r)
        hand = movement._hand(r)
        fin = movement._final(r)
        if not d or o is None or hand is None or fin is None:
            continue
        p = movement.path_of(d.get('pts'), fin)
        if p is None:
            continue
        mv, ta = p
        for mi, (idle, fps) in enumerate(MODES):
            m2 = resample(mv, idle, fps, rng)
            if len(m2) < 2 or m2[0][0] + movement.REL_DT > ta - 0.02:
                continue
            f = movement.rel_feat(m2, hand)
            if f is not None:
                out.append((f, int(bool(o)), r.get('pitch') or '', mi))
    return out


def load_game(g):
    with open(os.path.join(g, 'pitches.csv'), encoding='utf-8-sig') as f:
        rows = [r for r in csv.DictReader(f) if r.get('pitcher_side') != 'watch']      # 觀戰的球先不拿來學（v2.0.81）
    return rows, movement.load_full(g)


def build(groups, out_path, seed=1):
    """groups：[(名字, rows, tracks)] → 寫 npz，回傳 (球數, 球種數)
    v2.0.72：每個場次自己的亂數（名字當種子）→ 同一個場次不管跟哪些場次一起學，取樣都一樣（重學考試兩邊只差新場次）"""
    allx = []
    for name, rows, tracks in groups:
        allx += samples(rows, tracks, random.Random(f'{seed}:{name}'))
    cnt = Counter(s[2] for s in allx if s[3] == 0)
    names = sorted(n for n, c in cnt.items() if c >= MIN_NAME and n and not n.startswith('新球種'))
    idx = {n: i for i, n in enumerate(names)}
    X = np.array([s[0] for s in allx], np.float32)
    out = np.array([s[1] for s in allx], np.int8)
    pitch = np.array([idx.get(s[2], -1) for s in allx], np.int16)
    np.savez_compressed(out_path, X=X, out=out, pitch=pitch, names=np.array(names),
                        games=np.array([g for g, _, _ in groups]))      # 用哪些場次學的（每晚重學時，考試要用沒學過的場次）
    return sum(1 for s in allx if s[3] == 0), len(names)


def evaluate(model, groups, seed=2):
    """拿 groups（沒學過的場次）考 model：比賽當下那兩種取樣 → (球數, 好球帶內外猜對率, ≥80% 說壞球的準度)"""
    n, ok, sure, sure_ok = evaluate_counts(model, groups, seed)
    return n, (ok / n if n else 0.0), (sure_ok / sure if sure else 0.0)


def evaluate_counts(model, groups, seed=2):
    """→ (球數, 猜對幾球, ≥80% 說壞球幾球, 其中真的在好球帶外幾球)"""
    rng = random.Random(seed)
    n = ok = sure = sure_ok = 0
    for _, rows, tracks in groups:
        for f, o, _, mi in samples(rows, tracks, rng):
            if mi == 0:
                continue
            pr, _ = model.predict(f)
            n += 1
            ok += (pr >= 0.5) == bool(o)
            if pr >= movement.REL_SURE:
                sure += 1
                sure_ok += o
    return n, ok, sure, sure_ok


def cv(groups, seed=1):
    rng = random.Random(seed)
    per = [(g, samples(rows, tracks, rng)) for g, rows, tracks in groups]
    n = ok = sure = sure_ok = inz = 0
    import tempfile
    for i, (g, te) in enumerate(per):
        tr = [s for j, (_, ss) in enumerate(per) if j != i for s in ss]
        if not tr or not te:
            continue
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'm.npz')
            names = sorted({s[2] for s in tr if s[2]})
            idx = {k: j for j, k in enumerate(names)}
            np.savez(p, X=np.array([s[0] for s in tr], np.float32), out=np.array([s[1] for s in tr], np.int8),
                     pitch=np.array([idx.get(s[2], -1) for s in tr], np.int16), names=np.array(names))
            m = movement.ReleaseModel(p)
        for f, o, _, mi in te:
            if mi == 0:
                continue      # 考比賽當下那兩種取樣
            pr, _ = m.predict(f)
            n += 1
            ok += (pr >= 0.5) == bool(o)
            inz += not o
            if pr >= movement.REL_SURE:
                sure += 1
                sure_ok += o
    if n:
        print(f'換一部考（比賽當下的取樣）：{n} 球，好球帶內外猜對 {100 * ok / n:.1f}%（一律猜好球帶內 {100 * inz / n:.1f}%）；'
              f'≥80% 說壞球 {sure} 球（{100 * sure / n:.0f}%）、真的在好球帶外 {100 * sure_ok / max(1, sure):.1f}%')


def main(argv=None):
    ap = argparse.ArgumentParser(description='出手判斷的 kNN 資料（release_model.npz）')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--out', default=movement.MODEL)
    ap.add_argument('--cv', action='store_true')
    a = ap.parse_args(argv)
    groups = [(os.path.basename(g.rstrip('\\/')),) + load_game(g.rstrip('\\/')) for g in a.games]
    if a.cv:
        cv(groups)
    n, k = build(groups, a.out)
    print(f'寫到 {a.out}：{n} 球（×3 種取樣）、{k} 種球種')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
