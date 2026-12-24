# -*- coding: utf-8 -*-
"""剛出現 0.1 秒就估落點、好壞球（v2.0.86，工作單 #17，engine/early.py）：
1. 只用當時看得到的圈：雜的圈（大小不對）不算、斷掉重新開始；改掉後面的路線、改掉最後落點，0.1 秒的估計不能變。
2. 球什麼時候到：飛的圈經過落點那一刻，不是停住的圈出現的時候（球過了本壘圈會多跑約 0.1 秒再跳回落點）。
3. 用假的場次學、考沒學過的場次：0.1 秒就猜得準、落點差不到半格；movement.fill 寫進 early_*，rel_p 不變。
4. 這張卡沒投過的球種不拿來比。
5. 打完重學（nightly.retrain_early）：沒有新場次不做、比較準才換上、變差不換；只拿最近的球學、有時間上限。
  python tests/test_early.py
"""
import csv
import json
import os
import random
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='bbo_early_')
os.environ['BBO_DATA'] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in ('engine', 'tools', os.path.join('tools', 'dev')):
    sys.path.insert(0, os.path.join(ROOT, d))
import early  # noqa: E402
import movement  # noqa: E402
import paths  # noqa: E402

FLY, STOP, NOISE = 42.0, 46.0, 18.0
# 假的球種：一開始往哪（跑完全程多少像素）、多晚才轉（次方）、從出現到進壘幾秒
KINDS = {'直球': (30, 20, 1.0, 0.42), '曲球': (150, 280, 1.3, 0.55), '滑球': (-240, 110, 2.0, 0.5)}


def pitch(kind, x, y, rng, step=1 / 30, noise=True):
    """落點 (x, y) 的一球 → pts（飛 → 過了落點再多跑 0.09 秒 → 停在落點）"""
    dx, dy, k, T = KINDS[kind]
    dx, dy, T = dx * rng.uniform(0.9, 1.1), dy * rng.uniform(0.9, 1.1), T * rng.uniform(0.97, 1.03)
    pts, t, t0 = [], -0.3 - rng.uniform(0, 0.05), -0.3
    while t < T + 0.6:
        rs = [[700.0, 450.0, NOISE]] if noise else []
        u = (t - t0) / T
        if 0 <= u <= 1 + 0.09 / T:
            a = 1 - u ** k
            rs.append([round(x - dx * a, 1), round(y - dy * a, 1), FLY])
        elif u > 1 + 0.2 / T:
            rs.append([x, y, STOP])
        pts.append([round(t, 3), rs])
        t += step
    return pts, t0 + T


rng = random.Random(1)
# ---- 1. 只往後追
pts, ta = pitch('曲球', 950, 830, rng)
s = early.flight(pts, 0.1)
assert s and all(q[1:] != (700.0, 450.0) for q in s) and s[-1][0] - s[0][0] <= 0.1 + 1e-6, s
assert early.flight([[0.0, [[700, 450, NOISE]]], [0.1, [[700, 450, NOISE]]]], 0.05) is None
gap = [[0.0, [[600, 400, FLY]]], [0.05, [[1000, 700, FLY]]], [0.08, [[1000, 705, FLY]]], [0.12, [[1000, 711, FLY]]], [0.2, [[1000, 720, FLY]]]]
assert early.flight(gap, 0.1)[0] == (0.05, 1000, 700), early.flight(gap, 0.1)         # 跳太遠（不是同一個圈）：從新的開始
assert early.flight(pts[:3], 0.1) is None                                              # 還沒看滿 0.1 秒
f = early.feat(s, 0.1)
assert f[2] > 50 and f[3] > 100 and early.feat(s[:1], 0.1) is None, f
print('只用當時看得到的圈測試通過')

# ---- 2. 球什麼時候到（◎ 跟停住的圈差 5 像素：真的筆電就是這樣）
for kind in KINDS:
    pts, ta = pitch(kind, 950, 830, rng)
    assert abs(early.arrival(pts, (949, 825)) - ta) < 0.03, (kind, early.arrival(pts, (949, 825)), ta)
assert early.arrival([], (950, 830)) is None and early.arrival(pts, None) is None
print('到達時間測試通過')


# ---- 3. 假的場次：學、考
def fake(name, n, seed, live):
    rr = random.Random(seed)
    g = os.path.join(TMP, 'captures', name)
    os.makedirs(g, exist_ok=True)
    rows, lines = [], []
    for i in range(1, n + 1):
        kind = rr.choice(list(KINDS))
        u, v = rr.choice([(-0.25, 0.1), (0.06, 0.06), (0.94, 0.06), (0.06, 0.94), (0.94, 0.94), (1.22, 0.9), (0.1, 1.2), (0.5, 0.5)])
        x, y = 867 + (u - 0.5 + 0.5) * 166.7 + rr.gauss(0, 4), 749 + v * 160 + rr.gauss(0, 4)
        ps, _ = pitch(kind, round(x), round(y), rr, step=1 / 30 if live else 1 / 60)
        r = {'idx': i, 'loc_x': round(x), 'loc_y': round(y), 'zone_hand': 'R', 'loc_source': 'mark', 'zone_u': '0.5', 'zone_v': '0.5',
             'pitch': kind, 'pitcher_id': 'P0001', 'pitcher_side': 'opp', 'strikes': i % 3, 'balls': 0}
        out = bool(movement.out_of_zone(dict(r, result='BALL')))
        r['result'] = 'BALL' if out else 'STRIKE'
        r['rel_p'] = '0.90' if out == (rr.random() < 0.6) else '0.10'         # 舊的：只猜對六成
        rows.append(r)
        d = {'idx': i, 't0': 0, 'fps': 30 if live else 60, 'pts': ps}
        lines.append(json.dumps(dict(d, live=True) if live else d))
    with open(os.path.join(g, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(g, 'tracks_full.jsonl'), 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return g


import build_release_model as brm  # noqa: E402
gs = [fake('bbo_20261201_200000', 160, 1, False), fake('bbo_20261212_200000', 160, 2, True), fake('bbo_20261213_200000', 160, 3, True)]
G = [(os.path.basename(g),) + brm.load_game(g) for g in gs]
mp = os.path.join(TMP, 'm.npz')
res = early.build(G[:2], mp)
m = early.Model(mp)
assert set(m.names) == set(KINDS) and m.cards['P0001'] and all(len(t['X']) > 200 for t in m.t), (m.names, dict(m.cards))
rows, tracks = G[2][1], G[2][2]
n = ok = 0
err, old = [], movement.ReleaseModel()
early._MODEL = m
for r in rows:
    d = tracks[int(r['idx'])]
    rel = movement.release(r, d, old)
    r.pop('rel_p')
    movement._MODEL = old
    movement.fill(r, {'pts': d['pts']})
    assert {k: r.get(k) for k in rel} == rel, (rel, r)                    # rel_p 的意思、數字都不變
    e = early.read(r)
    if 0.1 in e:
        o = movement.out_of_zone(r)
        n += 1
        ok += (e[0.1][0] >= 0.5) == o
        err.append(((e[0.1][1][0] - float(r['loc_x'])) ** 2 + (e[0.1][1][1] - float(r['loc_y'])) ** 2) ** 0.5 / early.CELL[0])
        assert 0.1 < float(r['early_left']) < 0.6, r
err.sort()
assert n >= 140 and ok >= 0.85 * n and err[len(err) // 2] < 0.5, (n, ok, err[len(err) // 2])
assert set(('early_p', 'early_loc', 'early_left')) <= set(movement.FIELDS) and len(rows[5]['early_p'].split('|')) == len(early.TIMES)
line = movement.exam_line(movement.exam(rows))
assert '剛出現就估' in line and '看 0.1 秒' in line, line
print(f'0.1 秒就估測試通過（沒學過的場次 {n} 球：猜對 {ok}、落點差中位數 {err[len(err) // 2]:.2f} 格）')

# 改掉 0.1 秒以後的路線、改掉最後落點 → 0.1 秒那格不能變（以前的 rel_p 會變，因為從落點往回追）
r = next(x for x in rows if 0.1 in early.read(x) and 0.2 in early.read(x))
d = tracks[int(r['idx'])]
t0 = early.flight(d['pts'], 0.1)[0][0]
cut = [p if p[0] <= t0 + 0.1 + 1e-6 else [p[0], [[q[0] + min(25, 250 * (p[0] - t0 - 0.1)), q[1], q[2]] for q in p[1]]] for p in d['pts']]
early._SEEN.clear()
a = early.estimate(r, d, m)[0][0]
b = early.estimate(r, {'pts': cut}, m)[0][0]
c = early.estimate(dict(r, loc_x=float(r['loc_x']) + 12, loc_y=float(r['loc_y']) + 12), d, m)[0][0]
assert a and a == b == c, (a, b, c)
early._MODEL = False
assert early.fill(r, d) == {}                                               # 還沒學過：空著
print('只用過去的路線測試通過')

# ---- 4. 這張卡沒投過的球種不拿來比
import numpy as np  # noqa: E402
ty = np.array([0, 1, 2, -1])
assert m.penalty(ty, {0: 3}) is None                                        # 球太少：不挑
assert list(m.penalty(ty, {0: 4, 2: 2})[0]) == [0, np.float32(early.PEN), 0, np.float32(early.PEN)]
early._SEEN.clear()
early.fill({'zone_hand': 'R', 'pitcher_id': 'P9', 'pitch': '曲球', 'loc_x': r['loc_x'], 'loc_y': r['loc_y']}, d, m)
assert early._SEEN[(True, 'P9')] == {'曲球': 1}, dict(early._SEEN)          # 有 live：比賽當下的卡
print('這張卡的球種測試通過')

# ---- 5. 打完重學
import nightly  # noqa: E402
quiet = dict(log=lambda *a: None)
line = nightly.retrain_early(holdout=2, **quiet)
assert '換上' in line and '沒換' not in line and early.Model(early.model_path()).games == [g[0] for g in G], line
assert '現在的 rel_p' in line, line
assert nightly.retrain_early(holdout=2, **quiet) == ''                      # 沒有新的場次：不重做
_real = early.build


def scored(**k):
    """真的學、真的寫檔，只把考試成績換掉（假資料球太少，猜對率上下跳）"""
    early.build = lambda *a, **kw: {dt: dict(x, **k) for dt, x in _real(*a, **kw).items()}


fake('bbo_20261214_200000', 120, 4, True)
scored(n=100, new=90, old=90, n_rel=100, new_rel=90, rel=80)
line = nightly.retrain_early(holdout=2, **quiet)
assert '新的 1' in line and '沒換' not in line and os.path.exists(os.path.join(paths.LEARNED, 'early_model.prev.npz')), line
assert len(early.Model(early.model_path()).games) == 4
keep = open(early.model_path(), 'rb').read()
fake('bbo_20261215_200000', 120, 5, True)
scored(n=100, new=80, old=90, n_rel=100, new_rel=90, rel=80)
line = nightly.retrain_early(holdout=2, **quiet)
assert '沒換' in line and open(early.model_path(), 'rb').read() == keep, line   # 加了新場次變差：不換
scored(n=100, new=90, old=90, n_rel=100, new_rel=70, rel=80)
line = nightly.retrain_early(holdout=2, **quiet)
assert '沒換' in line and open(early.model_path(), 'rb').read() == keep, line   # 比現在的 rel_p 差：不換
early.build = _real
# 只拿最近的球學：太舊的場次不讀、記在 skipped，下次不會又當成新的一直重做；超過時間這次不學、舊的照用
used = []
gs2, old2 = early.recent(['a', 'b', 'c', 'd'], lambda g: used.append(g) or ([], {i: {'pts': [], 'fps': 30, 'live': g != 'c'} for i in range(100)}), 350)
assert [g for g, _, _ in gs2] == ['c', 'd'] and old2 == ['a', 'b'] and used == ['d', 'c', 'b'], (gs2, old2, used)      # 直播的一球算 2 次
_max, early.MAX_BALLS = early.MAX_BALLS, 450
early.build = lambda *a, **kw: {dt: dict(x, n=100, new=90, old=90, n_rel=0) for dt, x in _real(*a, **kw).items()}
line = nightly.retrain_early(holdout=2, **quiet)
m2 = early.Model(early.model_path())
assert '太舊不用的 2' in line and '沒換' not in line and len(m2.games) == 3 and len(m2.skipped) == 2, (line, m2.games, m2.skipped)
assert nightly.retrain_early(holdout=2, **quiet) == ''
early.build, early.MAX_BALLS = _real, _max
keep = open(early.model_path(), 'rb').read()
fake('bbo_20261216_200000', 40, 6, True)
_sec, early.LIMIT_SEC = early.LIMIT_SEC, 0
line = nightly.retrain_early(holdout=2, **quiet)
assert '這次不學' in line and open(early.model_path(), 'rb').read() == keep, line
early.LIMIT_SEC = _sec
print('重學的上限測試通過')
hist = json.load(open(os.path.join(paths.LEARNED, 'early_history.json'), encoding='utf-8'))
assert [h['promoted'] for h in hist] == [True, True, False, False, True], hist
print('打完重學測試通過')
shutil.rmtree(TMP, ignore_errors=True)
print('全部通過')
