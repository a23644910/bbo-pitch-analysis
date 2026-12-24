# -*- coding: utf-8 -*-
"""藍圈剛出現就估這一球的落點、是不是壞球（v2.0.86，工作單 #17；只記錄，不出聲、不碰鍵盤）。

跟出手判斷 rel_p（movement.release）差在哪：
- **只用當時看得到的圈**：`flight` 從第一次看到往後追；rel_p 是拿最後落點往回追（比賽當下還不知道落點）。
- 圈的大小：飛的時候 40～43、停在落點的 45～47、雜的（手套、衣服）多半 17～38（1920 基準）→ 只追飛的那種，
  不會從雜的圈開始算、也不會把落點的圈當成還在飛。
- 看 0.1 秒就先估，之後每 0.05 秒更新（`TIMES`）。

怎麼估（`Model`，只用 numpy，沒有要「訓練」的參數，就是以前的球）：
1. 落點：找路線最像的 `K1` 20 球（起點、速度、加速度、左右打；這張卡沒投過的球種加罰 `PEN`），
   看它們「那一刻之後還跑了多少」，照路線的差別修正（加權線性）→ 加到現在的位置＝估的落點。
2. 好球帶外的機率：估的落點（相對白框）、鄰居散得多開、鄰居落點在外面的比例、還要跑多遠、路線、是不是兩好球，
   跟以前「一樣用估的」的球比（`K2` 60 球）→ 其中真的在好球帶外的比例。以前的球的估法不用同一場的球（`build`）。

寫進每一球（`fill`，movement.fill 會叫）：
- early_p：看 0.1／0.15／0.2／0.25／0.3 秒時好球帶外的機率（用 | 隔開；那時球已經到了、或圈不夠就空著）
- early_loc：那時估的落點 x,y（1920 基準，用 | 隔開）
- early_left：看 0.1 秒時，球離落點還有幾秒（到達＝飛的圈最靠近落點那一刻，`arrival`）

    python engine/early.py 場次資料夾…     # 考試：每一場輪流當考題（考的那場不學）
"""
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict

import numpy as np

import movement

TIMES = (0.1, 0.15, 0.2, 0.25, 0.3)
FIELDS = ('early_p', 'early_loc', 'early_left')
SIZE_FLY = (39.5, 44.5)      # 飛的圈（12/24：直播、筆電、桌機都有 94% 以上在這裡面）
SIZE_STOP = (44.5, 48.5)     # 停在落點的圈
GAP = 0.30                   # 中間看不到超過這麼久＝不是同一球，重新開始
K1, K2 = 20, 60
PEN = 0.3
RIDGE = 0.01
SURE = 0.85                  # 多少才算「很有把握說壞球」（準度要跟 rel_p 的 0.8 一樣）
MIN_TYPES = 5                # 這張卡至少看過幾球，才拿「投過的球種」來挑
MIN_LEFT = 0.02
MODES = ((0.1, 30), (0.2, 15))     # 直播每一格都有 → 做成比賽當下的取樣（沒看到圈時幾秒看一次、看到之後每秒幾張）
CELL = np.array([movement.ZW / 3, movement.ZH / 3])      # 1 格＝好球帶的 1/3
NAME = 'early_model.npz'
MAX_BALLS = 19000            # 只拿最近這麼多球學（直播一球算 2 次取樣；12/24 全部約 18,400）→ 場次再多，重學、每球的時間都不會變長
LIMIT_SEC = 120              # 重學最多幾秒，超過這次就不學（舊的照用）


# ---------------------------------------------------------------- 路線（只往後追）
def _fly(rs):
    return [q for q in rs or () if SIZE_FLY[0] <= q[2] <= SIZE_FLY[1]]


def _next(p, t, rs):
    """上一格 p 之後 t 秒那一格裡，同一個圈在哪；接不上 None"""
    if t - p[0] > GAP or not rs:
        return None
    q = min(rs, key=lambda q: math.hypot(q[0] - p[1], q[1] - p[2]))
    return (t, q[0], q[1]) if math.hypot(q[0] - p[1], q[1] - p[2]) <= 40 + 1800 * (t - p[0]) else None


def flight(pts, dt):
    """第一次看到飛的圈之後 dt 秒，那時看得到的路線 [(t, x, y), …]；看不滿 dt 秒 None"""
    seq = []
    for t, rs in pts or ():
        if seq and t > seq[0][0] + dt + 1e-6:
            return seq
        rs = _fly(rs)
        if not rs:
            continue
        n = _next(seq[-1], t, rs) if seq else None
        if n:
            seq.append(n)
        else:
            seq = [(t, rs[0][0], rs[0][1])]
    return seq if seq and seq[-1][0] >= seq[0][0] + dt - 1e-6 else None


def feat(seq, dt):
    """→ [起點 x, y, 速度 x, y, 加速度 x, y, 第 dt 秒的位置 x, y]（像素、秒）；不到 2 格 None"""
    if not seq or len(seq) < 2:
        return None
    t = np.array([s[0] for s in seq]) - seq[0][0]
    P = np.array([s[1:3] for s in seq], float)
    A = np.stack([np.ones(len(t)), t], 1)
    v = np.linalg.lstsq(A, P, rcond=None)[0][1]
    acc, ve = np.zeros(2), v
    if len(t) > 2:                      # 二次（加速度收一點，免得雜訊放大）
        A = np.stack([np.ones(len(t)), t, t * t], 1)
        c = np.linalg.solve(A.T @ A + np.diag([0, 0, 2e-6 * len(t)]), A.T @ P)
        acc, ve = 2 * c[2], c[1] + 2 * c[2] * t[-1]
    now = P[-1] + ve * (dt - t[-1])
    return [P[0, 0], P[0, 1], v[0], v[1], acc[0], acc[1], now[0], now[1]]


def arrival(pts, fin):
    """球到落點的時間（跟 pts 同一個時間）：飛的圈最靠近落點那一刻；看不到就照最後的速度推。算不出來 None。
    （球過了本壘，飛的圈會再多跑約 0.1 秒，才在落點換成大一點的圈——不能拿那個圈出現的時間當到達）"""
    if fin is None:
        return None
    stop = [q for _, rs in pts or () for q in rs or () if SIZE_STOP[0] < q[2] <= SIZE_STOP[1]
            and math.hypot(q[0] - fin[0], q[1] - fin[1]) < 25]
    e = stop[-1][:2] if stop else fin
    s = []
    for t, rs in pts or ():
        rs = _fly(rs)
        if not rs:
            continue
        n = _next(s[-1], t, rs) if s else None
        if n:
            s.append(n)
        elif len(s) >= 4:
            break
        else:
            s = [(t, rs[0][0], rs[0][1])]
    if len(s) < 2:
        return None
    best = None
    for a, b in zip(s, s[1:]):
        dx, dy = b[1] - a[1], b[2] - a[2]
        L = dx * dx + dy * dy
        w = max(0.0, min(1.0, ((e[0] - a[1]) * dx + (e[1] - a[2]) * dy) / L)) if L else 0.0
        d = math.hypot(a[1] + w * dx - e[0], a[2] + w * dy - e[1])
        if best is None or d < best[0] - 0.5:
            best = (d, a[0] + w * (b[0] - a[0]))
    d, ta = best
    if d > 8 and ta >= s[-1][0] - 1e-6:       # 還沒到就看不到了
        v = math.hypot(s[-1][1] - s[-2][1], s[-1][2] - s[-2][2]) / max(1e-6, s[-1][0] - s[-2][0])
        if v > 50:
            ta += min(0.3, d / v)
    return ta


# ---------------------------------------------------------------- 比對
def _scale(dt):
    return np.array([135, 115, 220, 200, 250 / dt, 250 / dt, 1.0], np.float32)


def _x(F, left, dt):
    """特徵 → 比對用（每一欄除以它的尺度）"""
    return np.concatenate([F[:, :6], left[:, None]], 1).astype(np.float32) / _scale(dt)


def _frame(left):
    import report
    fr = np.array([report.ZONE_FRAMES['R'], report.ZONE_FRAMES['L']], float)
    return fr[np.asarray(left, int)], report.EDGE_FRAME


def _uv(xy, left):
    fr, e = _frame(left)
    while fr.ndim < xy.ndim:
        fr = fr[:, None]
    return (xy[..., 0] - fr[..., 0]) / (fr[..., 2] - fr[..., 0]), (xy[..., 1] - fr[..., 1]) / (fr[..., 3] - fr[..., 1]), e


def _near(Q, X, k, extra=None):
    """每個 Q 最近的 k 個 X → (距離平方, 哪幾個)"""
    d = (Q * Q).sum(1)[:, None] + (X * X).sum(1)[None] - 2 * Q @ X.T
    np.maximum(d, 0, out=d)
    if extra is not None:
        d += extra
    ix = np.argpartition(d, k - 1, 1)[:, :k]
    return np.take_along_axis(d, ix, 1), ix


def _bell(d2, edge=1.05):
    h2 = d2.max(1, keepdims=True) * edge ** 2 + 1e-9
    return np.clip(1 - d2 / h2, 0, 1) ** 2 + 1e-6


def _land(Q, F, left, X, D, extra=None):
    """落點（第 1 步）→ (估的落點 (n,2), 散得多開（格）, 鄰居落點在好球帶外的比例)"""
    d2, ix = _near(Q, X, K1, extra)
    w = _bell(d2)
    w /= w.sum(1, keepdims=True)
    A0 = X[ix] - Q[:, None]
    A = np.concatenate([np.ones(A0.shape[:2] + (1,), np.float32), A0], 2)
    Aw = A * w[..., None]
    M = np.einsum('nki,nkj->nij', Aw, A) + np.diag([0.0] + [RIDGE] * A0.shape[2])
    C = np.linalg.solve(M, np.einsum('nki,nkj->nij', Aw, D[ix]))
    each = D[ix] - np.einsum('nki,nij->nkj', A0, C[:, 1:])     # 每個鄰居：如果路線跟這球一樣會多跑多少
    s = np.sqrt((w[..., None] * (each - C[:, :1]) ** 2).sum((1, 2)))
    u, v, e = _uv(F[:, None, 6:8] + each * CELL, left)
    out = (u < -e) | (u > 1 + e) | (v < -e) | (v > 1 + e)
    return F[:, 6:8] + C[:, 0] * CELL, s, (w * out).sum(1)


def _z(F, left, two, loc, s, a):
    """第 2 步比對用的特徵"""
    u, v, _ = _uv(loc, left)
    mv = (loc - F[:, 6:8]) / 500
    return np.stack([u, v, np.log(np.clip(s, 0.02, 3)) * 0.05, a * 0.2, mv[:, 0], mv[:, 1],
                     F[:, 0] / 1350, F[:, 1] / 1150, F[:, 2] / 2200, F[:, 3] / 2000, two * 0.15], 1).astype(np.float32)


class Model:
    """以前的球（build 做的 npz）"""

    def __init__(self, path):
        z = np.load(path, allow_pickle=False)
        self.games = [str(x) for x in z['games']]
        self.skipped = [str(x) for x in z['skipped'] if str(x)] if 'skipped' in z.files else []      # 看過但太舊沒拿來學的
        self.names = [str(x) for x in z['names']]
        self.idx = {n: i for i, n in enumerate(self.names)}
        self.t = []
        ti = z['ti']
        for i, dt in enumerate(TIMES):
            m = ti == i
            F, fin, left = z['F'][m].astype(np.float32), z['fin'][m].astype(np.float32), z['left'][m].astype(np.float32)
            Z = _z(F, left, z['two'][m].astype(np.float32), z['loc'][m].astype(np.float32), z['s'][m].astype(np.float32), z['a'][m].astype(np.float32))
            self.t.append({'X': _x(F, left, dt), 'D': (fin - F[:, 6:8]) / CELL.astype(np.float32), 'ty': z['ty'][m], 'Z': Z,
                           'out': z['out'][m].astype(np.float32), 'w': z['w'][m].astype(np.float32), 'game': z['game'][m]})
        self.cards = defaultdict(Counter)       # 比賽當下的卡 → 投過的球種（以前的場次）
        if 'cards' in z.files:
            for c, k, n in zip(z['cards'], z['card_ty'], z['card_n']):
                self.cards[str(c)][int(k)] += int(n)

    def penalty(self, ty, types):
        """這張卡沒投過的球種加罰；types＝{球種編號: 幾球} 或 None"""
        if not types or sum(types.values()) < MIN_TYPES:
            return None
        return np.where(np.isin(ty, list(types)), 0.0, PEN).astype(np.float32)[None]

    def predict(self, i, f, left, two, types=None):
        """第 TIMES[i] 秒：f＝feat() → (好球帶外的機率, (落點 x, y))"""
        t = self.t[i]
        if len(t['X']) < K2:
            return None
        F, lf = np.array([f], np.float32), np.array([float(left)], np.float32)
        loc, s, a = _land(_x(F, lf, TIMES[i]), F, lf, t['X'], t['D'], self.penalty(t['ty'], types))
        return float(_prob(_z(F, lf, np.array([float(two)]), loc, s, a), t)[0]), (float(loc[0, 0]), float(loc[0, 1]))


def _prob(Z, t, extra=None):
    d2, ix = _near(Z, t['Z'], K2, extra)
    w = np.clip(1 - d2 / (d2.max(1, keepdims=True) * 1.05 ** 2 + 1e-12), 0, 1) * t['w'][ix] + 1e-9
    return (w * t['out'][ix]).sum(1) / w.sum(1)


# ---------------------------------------------------------------- 每一球
_MODEL = None
_SEEN = defaultdict(Counter)       # 這次開著記到的（卡 → 投過的球種名字）


def model_path():
    import paths
    return os.path.join(paths.LEARNED, NAME)


def model():
    """每次打完重學的（tools/nightly.py）；還沒有就 None（欄位空著，學過一次之後才有）"""
    global _MODEL
    if _MODEL is None:
        p = model_path()
        try:
            _MODEL = Model(p) if os.path.exists(p) else False
        except Exception:       # 檔案壞了、舊格式：當作還沒有（下次學會重做）
            _MODEL = False
    return _MODEL or None


def _live(d):
    return bool(d.get('live')) or 'fps' not in d      # 收集器給的只有 pts；讀過的直播有 fps、沒有 live


def _two(row):
    return str(row.get('strikes') or '') == '2'


def estimate(row, d, m, types=None):
    """→ [(機率, 落點)…]（照 TIMES，沒辦法估的 None）、看 0.1 秒時離球到還有幾秒"""
    hand, pts = movement._hand(row), d.get('pts')
    ta = arrival(pts, movement._final(row))
    out, left0 = [], None
    for i, dt in enumerate(TIMES):
        seq = flight(pts, dt)
        f = feat(seq, dt)
        r = None
        if seq and ta is not None:
            left = ta - seq[0][0] - dt
            left0 = left if i == 0 else left0
            if f and left >= MIN_LEFT:
                r = m.predict(i, f, hand == 'L', _two(row), types)
        out.append(r)
    return out, left0


def fill(row, d, m=None):
    """一球的 early_* 欄位 → {欄位: 值}；算不出來 {}。順便記這張卡投過什麼球種（下一球用）"""
    m = m or model()
    if m is None or not d or movement._hand(row) is None:
        return {}
    live = _live(d)
    key = (live, row.get('pitcher_id') or '')
    types = Counter({m.idx[n]: c for n, c in _SEEN[key].items() if n in m.idx}) if key[1] else Counter()
    if live and key[1]:
        types += m.cards.get(key[1], Counter())
    res, left = estimate(row, d, m, types)
    p = row.get('pitch') or ''
    if key[1] and p and not p.startswith('新球種'):
        _SEEN[key][p] += 1
    if not any(res):
        return {}
    return {'early_p': '|'.join('' if r is None else f'{r[0]:.2f}' for r in res),
            'early_loc': '|'.join('' if r is None else f'{r[1][0]:.0f},{r[1][1]:.0f}' for r in res),
            'early_left': '' if left is None else f'{left:.2f}'}


def read(row):
    """early_p／early_loc → {秒: (機率, (x, y))}"""
    out = {}
    for dt, p, q in zip(TIMES, str(row.get('early_p') or '').split('|'), str(row.get('early_loc') or '').split('|')):
        try:
            out[dt] = (float(p), tuple(float(v) for v in q.split(',')))
        except ValueError:
            continue
    return out


def exam(rows):
    """記下來的成績：{秒: Counter(n, ok, sure, sure_ok, n_rel, rel_ok, both_ok), 'err': {秒: [差幾格]}, 'left': [...]}
    n_rel、rel_ok、both_ok＝同一批球裡也有 rel_p 的（rel_p 是看 0.2 秒的）"""
    res = {dt: Counter() for dt in TIMES}
    err, lefts = defaultdict(list), []
    for r in rows:
        e = read(r)
        o = movement.out_of_zone(r) if e else None
        if o is None:
            continue
        fin, rp = movement._final(r), movement._fl(r.get('rel_p'))
        lf = movement._fl(r.get('early_left'))
        if lf is not None:
            lefts.append(lf)
        for dt, (p, q) in e.items():
            c = res[dt]
            c['n'] += 1
            c['ok'] += (p >= 0.5) == bool(o)
            if p >= SURE:
                c['sure'] += 1
                c['sure_ok'] += bool(o)
            if rp is not None:
                c['n_rel'] += 1
                c['rel_ok'] += (rp >= 0.5) == bool(o)
                c['both_ok'] += (p >= 0.5) == bool(o)
            err[dt].append(math.hypot((q[0] - fin[0]) / CELL[0], (q[1] - fin[1]) / CELL[1]))
    return {**res, 'err': err, 'left': lefts}


def exam_line(rows):
    """一行：看 0.1／0.2／0.3 秒，好球帶內外猜對幾 %、落點差幾格（1 格＝好球帶的 1/3）"""
    x = exam(rows)
    parts = []
    for dt in (0.1, 0.2, 0.3):
        c = x[dt]
        if c['n']:
            parts.append(f"{dt} 秒 {100 * c['ok'] / c['n']:.0f}%、落點差 {np.median(x['err'][dt]):.1f} 格")
    if not parts:
        return ''
    c = x[0.1]
    s = f"剛出現就估（只記錄，{max(x[dt]['n'] for dt in TIMES)} 球）：看 " + '；'.join(parts)
    if c['sure']:
        s += f"；0.1 秒就很有把握說壞球 {c['sure']} 球、真的在好球帶外 {c['sure_ok']} 球"
    if x['left']:
        s += f"；看 0.1 秒時離球到還有約 {np.median(x['left']):.2f} 秒"
    return s


# ---------------------------------------------------------------- 學（每次打完重做，tools/nightly.py）
def resample(pts, idle, fps, rng):
    """直播每一格的圈 → 比賽當下的取樣：沒看到圈每 idle 秒看一次、看到之後每 1/fps 秒看一次"""
    if not pts:
        return []
    out, i, last = [], 0, -9.0
    t = pts[0][0] - rng.uniform(0, idle)
    while t <= pts[-1][0] + 1e-6:
        while i + 1 < len(pts) and pts[i + 1][0] <= t + 1e-6:
            i += 1
        if pts[i][0] <= t + 1e-6 and t - pts[i][0] < 0.02:
            out.append([round(t, 4), pts[i][1]])
            if pts[i][1]:
                last = t
        t += 1.0 / fps if t - last < 0.8 else idle
    return out


def recent(dirs, load, limit=None):
    """dirs 照時間排（舊 → 新）→ (最近 limit 球的場次 [(名字, rows, tracks)]，一樣舊 → 新, 太舊沒用的名字)。只讀用得到的場次"""
    limit = MAX_BALLS if limit is None else limit
    out, n = [], 0
    for i in range(len(dirs) - 1, -1, -1):
        rows, tracks = load(dirs[i])
        k = sum(1 if _live(d) else len(MODES) for d in tracks.values())
        if out and n + k > limit:
            return out[::-1], [os.path.basename(g) for g in dirs[:i + 1]]
        out.append((os.path.basename(dirs[i]), rows, tracks))
        n += k
    return out[::-1], []


def _check(deadline):
    if deadline is not None and time.monotonic() > deadline:
        raise TimeoutError(f'超過 {LIMIT_SEC} 秒')


def samples(groups, deadline=None):
    """groups：[(場次, rows, tracks)] → 每一球每個時間一列（dict of list）＋球種名字＋每張卡投過的球種"""
    c = defaultdict(list)
    names, cards = {}, defaultdict(Counter)
    seen = defaultdict(Counter)             # 照時間：這一球之前這張卡投過的球種
    for gi, (g, rows, tracks) in enumerate(groups):
        _check(deadline)
        for r in rows:
            try:
                d = tracks.get(int(r.get('idx')))
            except (TypeError, ValueError):
                continue
            p, live = r.get('pitch') or '', bool(d and _live(d))
            ty = names.setdefault(p, len(names)) if p and not p.startswith('新球種') else -1
            key = (live, r.get('pitcher_id') or '')
            before = dict(seen[key]) if key[1] and sum(seen[key].values()) >= MIN_TYPES else None
            if ty >= 0 and key[1]:
                seen[key][ty] += 1
                if live:
                    cards[key[1]][ty] += 1
            o, hand, fin = movement.out_of_zone(r), movement._hand(r), movement._final(r)
            if not d or o is None or hand is None or fin is None:
                continue
            pts = d.get('pts')
            ta = arrival(pts, fin)
            vs = [pts] if live else [resample(pts, i, f, random.Random(f"3:{g}:{r['idx']}:{i}")) for i, f in MODES]
            for v in vs:
                for ti, dt in enumerate(TIMES):
                    seq = flight(v, dt)
                    f = feat(seq, dt)
                    if not f or ta is None or ta - seq[0][0] - dt < MIN_LEFT:
                        continue
                    for k, x in (('F', f), ('fin', fin), ('left', hand == 'L'), ('two', _two(r)), ('out', bool(o)), ('ty', ty),
                                 ('w', 1.0 if live else 0.5), ('game', gi), ('ti', ti), ('before', before),
                                 ('idx', int(r['idx'])), ('live', live), ('rel', movement._fl(r.get('rel_p')))):
                        c[k].append(x)
    return c, sorted(names, key=names.get), cards


def _loo(S, dt, m, only=None, pool=None, chunk=400, deadline=None):
    """同一場的球不拿來估 → (每一列的落點, 散開, 外面的比例)。only：只算這幾列；pool：只用這幾列"""
    F, left, fin, ty, game = (S[k][m] for k in ('F', 'left', 'fin', 'ty', 'game'))
    X, D = _x(F, left, dt), ((fin - F[:, 6:8]) / CELL).astype(np.float32)
    before = [S['before'][i] for i in np.where(m)[0]]
    n = len(X)
    loc, s, a = np.zeros((n, 2)), np.zeros(n), np.zeros(n)
    rows = np.arange(n) if only is None else np.where(only)[0]
    for q in range(0, len(rows), chunk):
        _check(deadline)
        e = rows[q:q + chunk]
        ex = np.where(game[e][:, None] == game[None], np.float32(1e9), np.float32(0))
        for j, i in enumerate(e):
            if before[i]:
                ex[j] += np.where(np.isin(ty, list(before[i])), 0, PEN).astype(np.float32)
        if pool is not None:
            ex += np.where(pool, 0, np.float32(1e9))[None]
        loc[e], s[e], a[e] = _land(X[e], F[e], left[e], X, D, ex)
    return loc, s, a


def _arrays(c):
    S = {k: np.array(v, dtype=t) for k, v, t in ((k, c[k], t) for k, t in (
        ('F', np.float32), ('fin', np.float32), ('left', np.float32), ('two', np.float32), ('out', np.float32), ('ty', np.int32),
        ('w', np.float32), ('game', np.int32), ('ti', np.int8), ('idx', np.int32), ('live', bool)))}
    S['before'] = c['before']
    S['rel'] = np.array([np.nan if x is None else x for x in c['rel']], np.float32)
    return S


def build(groups, out_path=None, exam_games=(), old_games=None, times=(0.1, 0.2), skipped=(), limit_sec=None):
    """groups：[(場次, rows, tracks)]（照時間）→ 寫 out_path；回傳考試成績
    {秒: {'n', 'new', 'sure', 'sure_ok', 'old'（只用 old_games 的）, 'n_rel', 'rel', 'new_rel'（同一批球 rel_p／新的猜對幾球）, 'err'}}
    exam_games 每一場當考題時，那場的球不拿來學（路線、機率都是）。limit_sec：超過就丟 TimeoutError、不寫檔"""
    deadline = None if limit_sec is None else time.monotonic() + limit_sec
    c, names, cards = samples(groups, deadline)
    if not c['F']:
        return {}
    S = _arrays(c)
    gname = [g for g, _, _ in groups]
    n = len(S['F'])
    loc, s, a = np.zeros((n, 2)), np.zeros(n), np.zeros(n)
    res = {}
    ex_id = {i for i, g in enumerate(gname) if g in set(exam_games)}
    old_id = None if old_games is None else {i for i, g in enumerate(gname) if g in set(old_games)}
    for ti, dt in enumerate(TIMES):
        m = S['ti'] == ti
        if m.sum() < 3 * K2:
            continue
        loc[m], s[m], a[m] = _loo(S, dt, m, deadline=deadline)
        if dt not in times or not ex_id:
            continue
        game = S['game'][m]
        e = np.isin(game, list(ex_id)) & S['live'][m]
        if not e.any():
            continue
        t = {'Z': _z(S['F'][m], S['left'][m], S['two'][m], loc[m], s[m], a[m]), 'out': S['out'][m], 'w': S['w'][m]}
        same = np.where(game[e][:, None] == game[None], np.float32(1e9), np.float32(0))
        p, o = _prob(t['Z'][e], t, same), t['out'][e] > 0.5
        x = {'n': int(e.sum()), 'new': int(((p >= 0.5) == o).sum()), 'sure': int((p >= SURE).sum()), 'sure_ok': int(o[p >= SURE].sum()),
             'err': float(np.median(np.hypot(*((loc[m][e] - S['fin'][m][e]) / CELL).T)))}
        rel = S['rel'][m][e]
        k = ~np.isnan(rel)
        x.update(n_rel=int(k.sum()), rel=int(((rel[k] >= 0.5) == o[k]).sum()), new_rel=int(((p[k] >= 0.5) == o[k]).sum()))
        if old_id is not None:
            keep = np.isin(game, list(old_id))
            if keep.sum() >= 3 * K2:
                l2, s2, a2 = _loo(S, dt, m, e, keep, deadline=deadline)
                z2 = _z(S['F'][m][e], S['left'][m][e], S['two'][m][e], l2[e], s2[e], a2[e])
                x['old'] = int(((_prob(z2, t, same + np.where(keep, 0, np.float32(1e9))[None]) >= 0.5) == o).sum())
        res[dt] = x
    if out_path:
        cn = [(k, t, q) for k, v in cards.items() for t, q in v.items()]
        clip = lambda v: np.clip(np.round(v), -32000, 32000).astype(np.int16)      # noqa: E731
        np.savez_compressed(out_path, F=clip(S['F']), fin=clip(S['fin']), loc=clip(loc), s=s.astype(np.float16), a=a.astype(np.float16),
                            left=S['left'].astype(np.int8), two=S['two'].astype(np.int8), out=S['out'].astype(np.int8),
                            ty=S['ty'].astype(np.int16), w=S['w'].astype(np.float16), game=S['game'].astype(np.int16), ti=S['ti'],
                            games=np.array(gname), skipped=np.array(list(skipped) or ['']), names=np.array(names or ['']),
                            cards=np.array([x[0] for x in cn] or ['']), card_ty=np.array([x[1] for x in cn] or [0], np.int16),
                            card_n=np.array([x[2] for x in cn] or [0], np.int32))
    return res


def result_line(res):
    """考試成績一行"""
    out = []
    for dt, x in sorted(res.items()):
        s = f"看 {dt} 秒 {100 * x['new'] / x['n']:.1f}%（{x['n']} 球、落點差 {x['err']:.2f} 格）"
        if x['n_rel']:
            s += f"，同一批 {x['n_rel']} 球現在的 rel_p（看 0.2 秒）{100 * x['rel'] / x['n_rel']:.1f}%、新的 {100 * x['new_rel'] / x['n_rel']:.1f}%"
        if x['sure']:
            s += f"，很有把握說壞球 {x['sure']} 球對 {100 * x['sure_ok'] / x['sure']:.0f}%"
        out.append(s)
    return '；'.join(out)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    sys.path.insert(0, os.path.join(os.path.dirname(movement.HERE), 'tools', 'dev'))
    import build_release_model as brm
    gs = sorted(argv, key=lambda g: os.path.basename(g.rstrip('\\/')))
    groups = [(os.path.basename(g.rstrip('\\/')),) + brm.load_game(g.rstrip('\\/')) for g in gs]
    print(json.dumps(build(groups, None, [g for g, _, _ in groups], times=TIMES), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
