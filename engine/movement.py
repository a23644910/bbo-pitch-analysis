# -*- coding: utf-8 -*-
"""藍圈整條路線：球最後怎麼跑（變化幅度）＋出手判斷好壞球（只記錄）（P5-0／P5-1，v2.0.43）。

畫面上的藍圈跟著球跑：球進好球帶前約 0.5 秒（155 以上約 0.43 秒）在好球帶上方或附近出現、一路移動到落點停住。
- tracks_full.jsonl：每一球一行 {"idx", "t0", "fps", "pts": [[距 ◎ 出現幾秒, [[x, y, 圈的大小], …]], …]}（1920 基準）。
  讀過的直播用 tools/dev/add_tracks.py 補（影片每一格）；比賽當下收集器自己記（v2.0.43：在 TRACK_ROI 找藍圈，
  看到就讀快一點，跟 add_tracks 同一種格式，只是每秒 30 張（桌機放大畫面 15 張））。
- 變化幅度（`late`）：從停住的落點往回追同一個圈，到達前 LATE 0.25 秒藍圈在哪 → 最後這段往哪跑、跑多少
  （mv_du 往右＋、mv_dv 往下＋，單位＝好球帶寬／高；1 格＝1/3）。9 部直播 5,577 球：四縫線幾乎不動（0.1）、
  銳叔指叉往下 0.75、NH曲球往下 1.2、AP卡特球往左 1.3、JK滑球往左 0.9。
- 出手判斷（`release`）：藍圈第一次看到後 REL_DT 0.2 秒，用那時的路線（位置、方向）跟以前的球比（kNN，
  engine/release_model.npz，tools/dev/build_release_model.py 做）→ 這球在好球帶外的機率 rel_p、最像的球種 rel_votes。
  只記錄，不出聲、不碰鍵盤。12/11 用 9 部直播換一部考：好球帶內外對 69～72%（一律猜好球帶內 54%）、
  ≥80% 才說壞球的球 9 成真的在好球帶外；判斷時離球到約 0.27 秒（桌機放大畫面約 0.22 秒）。

    python engine/movement.py              # 每張卡每個球種最後怎麼跑（全部紀錄）
    python engine/movement.py exam         # 出手判斷（只記錄）的成績：每場、全部
"""
import json
import math
import os
import statistics as st
import sys
from collections import Counter, defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK_ROI = (560, 380, 1360, 1010)   # 1920 基準：投手丘到本壘、好球帶下面一點（藍圈會經過的地方）
ZW, ZH = 166.7, 160.0                # 好球帶白框寬、高（1920 基準；左右打一樣大）
ZX = {'R': 867.0, 'L': 897.5}
ZY = 749.0
LATE = 0.25          # 最後幾秒的變化
JUMP = 140           # 往回追同一個圈：相鄰兩格最多跳幾像素
STOP = 3             # 離落點幾像素內算停住了（tools/dev/contact_check.py 用；到達時間看 arrival）
SIZE_FLY = (39.5, 44.5)      # 飛的圈多大（1920 基準；12/24：直播、筆電、桌機都有 94% 以上在這裡面）
SIZE_STOP = (44.5, 48.5)     # 停在落點的圈（比較大）
GAP = 0.30                   # 中間看不到超過這麼久＝不是同一球，重新開始
MV_VER = '2'                 # 這一球的到達時間是哪一種算法（v2.0.87 起 2；空白＝舊的，比賽當下常晚記，跟按鍵比的統計不能用）
MIN_PTS = 6
FIELDS = ('mv_du', 'mv_dv', 'mv_bu', 'mv_bv', 'mv_vis', 'mv_ta', 'mv_ver', 'rel_p', 'rel_left', 'rel_votes', 'ring_stop', 'ring_ok', 'path_f',
          'early_p', 'early_loc', 'early_left')      # v2.0.86：剛出現 0.1 秒就估（engine/early.py）
BREAK_FROM = 0.35    # 轉彎：到達前 0.35→0.25 秒的方向直直走到到達那一刻，跟最後落點差多少（mv_bu、mv_bv）
BIG = 2 / 3          # 轉 2 格以上（好球帶單位 0.67）算「位移大」
REL_DT = 0.2         # 藍圈第一次看到後幾秒判斷
REL_K = 30
REL_SURE = 0.8       # 把握多少才算「說壞球」
# 被打出去的球（v2.0.54）：落點＝打到那一刻的藍圈。藍圈跑過來、在一個地方停住 ≥ RING_STOP_SEC 秒＝停在本壘（可靠）；
# 沒停住（鏡頭切走、跟著球飛走）不可靠。停住不跟 ◎／落點比，看路線最後那幾格自己有沒有擠在一起（比賽當下找圈跟落點是兩種找法、
# 位置差幾像素）。12/11 9 部直播：打出去 86% 停住（有字卡的球藍圈停住的地方離 ◎ 中位數 1.3 像素）
RING_STOP_SEC = 0.06
STOP_TOL, STOP_TOL_LIVE = 3.0, 6.0   # 影片每一格都看、原尺寸找圈；比賽當下跳像素找、畫面比較小（1360）
PATH_T = (0.3, 0.2, 0.1)             # 路線的樣子：到達前這幾秒的位置減到達那一刻的位置（猜球種用）
MODEL = os.path.join(HERE, 'release_model.npz')


# ---------------------------------------------------------------- 找圈
def stride_for(s):
    """畫面倍率 s（寬/1920）→ 找圈時隔幾個像素取一個（約縮到 0.55 倍：圈 36～42 像素 → 20 像素還找得到）"""
    return max(1, int(round(s / 0.55)))


def rings_in(frame, stride=1):
    """這張畫面（遊戲範圍）在 TRACK_ROI 裡的藍圈 → [[x, y, 大小], …]（1920 基準）"""
    from bbo_core import find_rings
    h, w = frame.shape[:2]
    s = w / 1920.0
    x1, y1, x2, y2 = (int(round(v * s)) for v in TRACK_ROI)
    c = frame[y1:y2, x1:x2]
    if stride > 1:
        c = c[::stride, ::stride]
    ss = s / stride
    out = []
    for (x, y, rw, rh) in find_rings(c, ss):
        out.append([round(x1 / s + (x + rw / 2) / ss, 1), round(y1 / s + (y + rh / 2) / ss, 1), round(rw / ss, 1)])
    return out


def load_full(game_dir):
    """場次資料夾的 tracks_full.jsonl（雲端的訓練副本是 tracks_full.jsonl.gz，v2.0.49）→ {idx: 那一行}"""
    p = os.path.join(game_dir, 'tracks_full.jsonl')
    out = {}
    if not os.path.exists(p):
        if not os.path.exists(p + '.gz'):
            return out
        import gzip
        opener = lambda: gzip.open(p + '.gz', 'rt', encoding='utf-8')  # noqa: E731
    else:
        opener = lambda: open(p, encoding='utf-8')  # noqa: E731
    with opener() as f:
        for line in f:
            try:
                d = json.loads(line)
                out[int(d['idx'])] = d
            except (ValueError, KeyError, TypeError):
                continue
    return out


# ---------------------------------------------------------------- 路線
def _fl(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def trace(pts, final):
    """從落點往回追同一個圈（相鄰 ≤ JUMP 像素）→ [(t, x, y)] 照時間排"""
    seq, prev = [], final
    for t, rs in reversed(pts or []):
        if not rs:
            continue
        best = min(rs, key=lambda q: math.hypot(q[0] - prev[0], q[1] - prev[1]))
        if math.hypot(best[0] - prev[0], best[1] - prev[1]) > JUMP:
            continue
        seq.append((t, best[0], best[1]))
        prev = (best[0], best[1])
    seq.reverse()
    return seq


def ring_stop(d, final):
    """藍圈最後有沒有停住 → (停住幾秒, 停住之前有沒有在動)；追不到 None。停住＝最後那幾格都在最後一格 tol 像素內"""
    if not d or final is None:
        return None
    seq = trace(d.get('pts'), final)
    if len(seq) < MIN_PTS:
        return None
    tol = STOP_TOL_LIVE if d.get('live') else STOP_TOL
    end = seq[-1]
    i = len(seq) - 1
    while i > 0 and math.hypot(seq[i - 1][1] - end[1], seq[i - 1][2] - end[2]) <= tol:
        i -= 1
    moving = i >= 3 and math.hypot(seq[0][1] - end[1], seq[0][2] - end[2]) > 6 * tol
    return seq[-1][0] - seq[i][0], moving


def ring_fields(row, d):
    """被打出去的球：{'ring_stop': 停住幾秒, 'ring_ok': '1'（停在本壘、落點可靠）／'0'}；不是打出去的球、追不到 {}"""
    if row.get('result') != 'CONTACT':
        return {}
    r = ring_stop(d, _final(row))
    if r is None:
        return {'ring_ok': '0'} if d else {}
    stop, moving = r
    return {'ring_stop': f'{stop:.2f}', 'ring_ok': '1' if stop >= RING_STOP_SEC and moving else '0'}


def path_shape(row, d):
    """路線的樣子（猜球種用）：到達前 0.3／0.2／0.1 秒的位置減到達那一刻的位置（好球帶單位，6 個數字）；算不出來 ''"""
    fin = _final(row)
    if fin is None or not d:
        return ''
    p = path_of(d.get('pts'), fin)
    if p is None:
        return ''
    mv, ta = p
    end = pos(mv, ta)
    out = []
    for dt in PATH_T:
        q = pos(mv, ta - dt)
        if q is None or end is None:
            return ''
        out += [(q[0] - end[0]) / ZW, (q[1] - end[1]) / ZH]
    return ','.join(f'{v:.3f}' for v in out)


def fly(rs):
    """這一格裡飛的圈（停在落點的、手套衣服那些雜的不算）"""
    return [q for q in rs or () if SIZE_FLY[0] <= q[2] <= SIZE_FLY[1]]


def next_ring(p, t, rs):
    """上一格 p 之後 t 秒那一格裡，同一個圈在哪；接不上 None"""
    if t - p[0] > GAP or not rs:
        return None
    q = min(rs, key=lambda q: math.hypot(q[0] - p[1], q[1] - p[2]))
    return (t, q[0], q[1]) if math.hypot(q[0] - p[1], q[1] - p[2]) <= 40 + 1800 * (t - p[0]) else None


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
        rs = fly(rs)
        if not rs:
            continue
        n = next_ring(s[-1], t, rs) if s else None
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


def path_of(pts, final):
    """從落點往回追同一個圈 → (移動中的路線 [(t, x, y)]（到到達那一刻為止）, 到達時間)；追不到回傳 None。
    v2.0.87：到達改看飛的圈（arrival）。以前是「離落點 3 像素內才算停住」，比賽當下停在落點的圈跟 ◎ 差 4～10 像素、
    又晚 0.1～0.2 秒才出現 → 被當成還在飛，44% 的球晚記 0.05 秒以上（晚的那些中位數 0.25 秒）"""
    seq = trace(pts, final)
    if len(seq) < MIN_PTS:
        return None
    ta = arrival(pts, final)
    if ta is None:
        return None
    mv = [p for p in seq if p[0] < ta - 1e-6]
    if len(mv) < 3:
        return None
    return mv + [(ta, final[0], final[1])], ta


def pos(mv, t):
    if t < mv[0][0] - 1e-6 or t > mv[-1][0] + 1e-6:
        return None
    for a, b in zip(mv, mv[1:]):
        if a[0] <= t <= b[0]:
            w = (t - a[0]) / max(1e-6, b[0] - a[0])
            return (a[1] + w * (b[1] - a[1]), a[2] + w * (b[2] - a[2]))
    return (mv[-1][1], mv[-1][2])


def _final(row):
    x, y = _fl(row.get('loc_x')), _fl(row.get('loc_y'))
    return None if x is None or y is None else (x, y)


def late(row, d, dl=LATE):
    """這一球最後 dl 秒往哪跑 → {'mv_du', 'mv_dv'（最後 dl 秒移動多少）, 'mv_bu', 'mv_bv'（轉彎：照到達前 0.35→0.25 秒的方向
    直直走會到的地方 → 最後落點，＝「以為會到那裡、結果跑掉多少」，扣掉本來就在走的）, 'mv_vis'（看得到藍圈幾秒）}；算不出來回傳 {}
    同一張卡同一個球種：集氣越多（球速越快）轉越多、同一場投越多球轉越少（使用者 12/11；9 部直播 38 組中位數相關 +0.64）"""
    fin = _final(row)
    if fin is None or not d:
        return {}
    p = path_of(d.get('pts'), fin)
    if p is None:
        return {}
    mv, ta = p
    q = pos(mv, ta - dl)
    if q is None:
        return {}
    out = {'mv_du': f'{(fin[0] - q[0]) / ZW:.2f}', 'mv_dv': f'{(fin[1] - q[1]) / ZH:.2f}', 'mv_vis': f'{ta - mv[0][0]:.2f}',
           'mv_ta': f'{ta:.3f}', 'mv_ver': MV_VER}     # 到達落點的時間（距 ◎ 出現幾秒；你按鍵的時機跟它比）
    a = pos(mv, ta - BREAK_FROM)
    if a is not None:
        k = dl / (BREAK_FROM - dl)
        ex = (q[0] + (q[0] - a[0]) * k, q[1] + (q[1] - a[1]) * k)
        out.update(mv_bu=f'{(fin[0] - ex[0]) / ZW:.2f}', mv_bv=f'{(fin[1] - ex[1]) / ZH:.2f}')
    return out


# ---------------------------------------------------------------- 出手判斷
def _hand(row):
    h = row.get('zone_hand') or row.get('batter_hand')
    return h if h in ('R', 'L') else None


def rel_feat(mv, hand, dt=REL_DT):
    """藍圈第一次看到後 dt 秒：那時的路線 → 特徵（位置×4、最後一段和整段的方向、左右打）；不夠長回傳 None"""
    t0 = mv[0][0]
    ps = [pos(mv, t0 + k * dt / 3) for k in range(4)]
    if any(p is None for p in ps):
        return None
    us = [((p[0] - ZX[hand]) / ZW, (p[1] - ZY) / ZH) for p in ps]
    return [c for q in us for c in q] + [us[3][0] - us[2][0], us[3][1] - us[2][1], us[3][0] - us[0][0], us[3][1] - us[0][1],
                                          1.0 if hand == 'L' else 0.0]


def out_of_zone(row):
    """落點在好球帶外？（好壞球、落點可靠才算；report.outside）"""
    if row.get('result') not in ('STRIKE', 'BALL'):
        return None
    try:
        import report
        return report.outside(row)
    except Exception:
        return None


class ReleaseModel:
    """kNN（release_model.npz：以前直播的球的特徵、在不在好球帶外、球種）"""

    def __init__(self, path=MODEL):
        z = np.load(path, allow_pickle=False)
        self.X = z['X'].astype(np.float32)
        self.out = z['out'].astype(np.float32)
        self.pitch = z['pitch'].astype(np.int32)
        self.names = [str(x) for x in z['names']]
        self.mu = self.X.mean(0)
        self.sd = self.X.std(0) + 1e-6
        self.A = (self.X - self.mu) / self.sd

    def predict(self, feat, k=REL_K):
        b = (np.asarray(feat, np.float32) - self.mu) / self.sd
        d = ((self.A - b) ** 2).sum(1)
        idx = np.argpartition(d, k)[:k]
        w = 1.0 / (np.sqrt(d[idx]) + 0.3)
        p = float((self.out[idx] * w).sum() / w.sum())
        votes = defaultdict(float)
        for j, ww in zip(self.pitch[idx], w):
            if j >= 0:
                votes[self.names[j]] += float(ww)
        tot = sum(votes.values()) or 1.0
        top = sorted(votes.items(), key=lambda x: -x[1])[:5]
        return p, [(n, round(v / tot, 2)) for n, v in top]


_MODEL = None


def learned_model_path():
    """每晚重新學過、考試比較準才換上的（tools/nightly.py，放在 learned 資料夾，更新程式不會蓋掉）；沒有就用內建的"""
    try:
        import paths
        p = os.path.join(paths.LEARNED, 'release_model.npz')
        if os.path.exists(p):
            return p
    except Exception:
        pass
    return MODEL


def model():
    global _MODEL
    if _MODEL is None:
        p = learned_model_path()
        _MODEL = ReleaseModel(p) if os.path.exists(p) else False
    return _MODEL or None


def release(row, d, m=None):
    """出手判斷（只記錄）：藍圈第一次看到後 0.2 秒 → {'rel_p', 'rel_left', 'rel_votes'}；判斷不了回傳 {}"""
    m = m or model()
    hand = _hand(row)
    fin = _final(row)
    if m is None or hand is None or fin is None or not d:
        return {}
    p = path_of(d.get('pts'), fin)
    if p is None:
        return {}
    mv, ta = p
    if mv[0][0] + REL_DT > ta - 0.02:
        return {}
    f = rel_feat(mv, hand)
    if f is None:
        return {}
    pr, votes = m.predict(f)
    return {'rel_p': f'{pr:.2f}', 'rel_left': f'{ta - mv[0][0] - REL_DT:.2f}',
            'rel_votes': '|'.join(f'{n}:{v}' for n, v in votes)}


def fill(row, d):
    """收尾／補舊資料：一球的變化幅度＋出手判斷＋（打出去的球）藍圈有沒有停在本壘＋路線的樣子寫進 row，回傳寫了幾個欄位"""
    vals = {}
    vals.update(late(row, d))
    try:
        vals.update(release(row, d))
    except Exception:
        pass
    try:
        vals.update(ring_fields(row, d))
        pf = path_shape(row, d)
        if pf:
            vals['path_f'] = pf
    except Exception:
        pass
    try:      # v2.0.86：只用當時看得到的路線，看 0.1 秒就估落點、好壞球（只記錄；rel_p 照舊）
        import early
        vals.update(early.fill(row, d))
    except Exception:
        pass
    row.update(vals)
    return len(vals)


REDO = ('mv_du', 'mv_dv', 'mv_bu', 'mv_bv', 'mv_vis', 'mv_ta', 'mv_ver', 'rel_left', 'path_f', 'key_dt')


def redo(row, d):
    """以前的球照新的到達時間重算（v2.0.87，engine/backfill.py；只用存下來的路線）：REDO 這幾欄，現在算不出來的清掉（舊的多半是錯的）。
    比賽當下估的（rel_p、rel_votes、early_*）不動：現在的模型學過那一場，重算等於先看過答案。沒有路線的球不動。回傳有沒有改"""
    if not d:
        return False
    vals = dict.fromkeys(REDO, '')
    vals.update(late(row, d))
    fin = _final(row)
    p = path_of(d.get('pts'), fin) if fin is not None else None
    if p is not None:
        vals['path_f'] = path_shape(row, d)
        left = p[1] - p[0][0][0] - REL_DT
        if left >= 0.02:
            vals['rel_left'] = f'{left:.2f}'
    kt, ta = _fl(row.get('key_t')), _fl(vals['mv_ta'])
    if kt is not None and ta is not None:
        vals['key_dt'] = f'{kt - ta:.3f}'
    changed = any((row.get(k) or '') != v for k, v in vals.items())
    row.update(vals)
    return changed


# ---------------------------------------------------------------- 打出去的球猜球種（v2.0.54）
GUESS_K, GUESS_MIN = 7, 10      # kNN 幾個；這張卡其他有字卡、有路線的球至少幾球才猜


def _pf(r):
    try:
        v = [float(x) for x in (r.get('path_f') or '').split(',')]
    except ValueError:
        return None
    if len(v) != 2 * len(PATH_T):
        return None
    return v + [1.0 if _hand(r) == 'L' else 0.0]


def _knn(f, pool, k=GUESS_K):
    ds = sorted((sum((a - b) ** 2 for a, b in zip(f, g)), n) for g, n in pool)[:k]
    votes = defaultdict(float)
    for dd, n in ds:
        votes[n] += 1.0 / (math.sqrt(dd) + 0.05)
    return sorted(votes.items(), key=lambda x: -x[1])


def _type_pool(rows):
    pool = defaultdict(list)          # 卡 → [(特徵, 球種, row)]
    for r in rows:
        p = r.get('pitch') or ''
        if r.get('result') in ('STRIKE', 'BALL') and p and not p.startswith('新球種') and _card(r):
            f = _pf(r)
            if f:
                pool[_card(r)].append((f, p, r))
    return pool


def guess_types(rows):
    """被打出去而且藍圈停在本壘的球（沒有字卡、不知道球種）：用路線的樣子在同一張卡有字卡的球裡找最像的 → r['pitch_guess']、
    r['pitch_guess2']（前兩名）。這是「猜的」，不會寫進 pitch。回傳猜了幾球。12/11 9 部直播拿有字卡的球考：第一名 77%、前兩名 86%"""
    pool = _type_pool(rows)
    n = 0
    for r in rows:
        if r.get('result') != 'CONTACT' or r.get('ring_ok') != '1':
            continue
        xs = pool.get(_card(r))
        f = _pf(r)
        if not xs or len(xs) < GUESS_MIN or f is None:
            continue
        top = _knn(f, [(g, p) for g, p, _ in xs])
        if top:
            r['pitch_guess'] = top[0][0]
            r['pitch_guess2'] = top[1][0] if len(top) > 1 else ''
            n += 1
    return n


def guess_exam(rows):
    """拿有字卡的球一球一球考（每球只拿掉自己）→ (球數, 第一名猜中, 前兩名猜中, 一律猜這張卡最常投的猜中)"""
    from collections import Counter
    n = t1 = t2 = base = 0
    for card, xs in _type_pool(rows).items():
        if len(xs) <= GUESS_MIN:
            continue
        cnt = Counter(p for _, p, _ in xs)
        for i, (f, p, _) in enumerate(xs):
            top = [k for k, _ in _knn(f, [(g, q) for j, (g, q, _) in enumerate(xs) if j != i])]
            c2 = cnt.copy()
            c2[p] -= 1
            base += c2.most_common(1)[0][0] == p
            n += 1
            t1 += bool(top) and top[0] == p
            t2 += p in top[:2]
    return n, t1, t2, base


def guess_line(rows):
    """每晚報告：打出去的球猜球種＋拿有字卡的球考的成績；沒有路線資料回傳 ''"""
    from collections import Counter
    n, t1, t2, base = guess_exam(rows)
    if not n:
        return ''
    k = guess_types(rows)
    c = Counter(r['pitch_guess'] for r in rows if r.get('pitch_guess'))
    pct = lambda a: f'{100 * a / n:.0f}%'  # noqa: E731
    return (f"用路線猜球種（同一張卡有字卡的球，考 {n} 球）：第一名 {pct(t1)}、前兩名 {pct(t2)}（一律猜最常投的 {pct(base)}）；"
            f"打出去而且落點可靠的 {k} 球猜出來：" + ('、'.join(f'{a} {b}' for a, b in c.most_common(6)) or '—'))


HIT_MIN = 40            # 這個球種（有字卡的＋猜的）至少幾球才列


def hit_share_line(rows):
    """對手的球種被打出去的比例（v2.0.64，P5-2）：被打出去的球沒有字卡、不知道球種 → 配球比例（HUD 的「下一球」）只用有字卡的球算，
    常被打出去的球種會被算少。用路線猜（guess_types，先跑過）補上被打出去的，看每個球種有幾 % 被打出去。
    12/14 雲端資料：V-二縫 17%、卡特球 12%、AP卡特球 0%；把猜的算進配球比例，照時間考有字卡的球沒有更準（45.2% → 44.6～44.9%）→ 預測先不改。"""
    from collections import Counter
    card, hit = Counter(), Counter()
    for r in rows:
        if r.get('pitcher_side') not in ('opp', '', None):
            continue
        p = r.get('pitch') or ''
        if r.get('result') in ('STRIKE', 'BALL') and p and not p.startswith('新球種'):
            card[p] += 1
        elif r.get('result') == 'CONTACT' and r.get('pitch_guess'):
            hit[r['pitch_guess']] += 1
    items = [(k, hit[k] / (card[k] + hit[k]), card[k] + hit[k]) for k in set(card) | set(hit) if card[k] + hit[k] >= HIT_MIN]
    if not items:
        return ''
    items.sort(key=lambda x: -x[1])
    return ('對手的球種被打出去的比例（被打出去的照路線猜球種；配球比例只用有字卡的球，常被打的球種會算少）：'
            + '、'.join(f'{k} {v * 100:.0f}%' for k, v, _ in items[:6])
            + (' … 最少 ' + '、'.join(f'{k} {v * 100:.0f}%' for k, v, _ in items[-3:]) if len(items) > 9 else ''))


# ---------------------------------------------------------------- 分析
def _card(r):
    return r.get('card') or r.get('pitcher_id') or ''


def cells_text(du, dv):
    """變化（好球帶單位）→「往下 2.2 格、往左 1 格」（1 格＝好球帶的 1/3）；都不到半格寫「幾乎直直進來」"""
    parts = []
    if abs(dv) * 3 >= 0.5:
        parts.append(f"往{'下' if dv > 0 else '上'} {abs(dv) * 3:.1f} 格")
    if abs(du) * 3 >= 0.5:
        parts.append(f"往{'右' if du > 0 else '左'} {abs(du) * 3:.1f} 格")
    return '、'.join(parts) if parts else '幾乎直直進來'


def direction(du, dv):
    """轉彎的方向（畫面上）：上、右上、右…；太小回傳 ''"""
    if math.hypot(du, dv) * 3 < 0.5:
        return ''
    a = math.degrees(math.atan2(-dv, du)) % 360        # 0＝右、90＝上
    return ['右', '右上', '上', '左上', '左', '左下', '下', '右下'][int(((a + 22.5) % 360) // 45)]


def _brk(r):
    bu, bv = _fl(r.get('mv_bu')), _fl(r.get('mv_bv'))
    return None if bu is None or bv is None else (bu, bv)


class Timing:
    """v2.0.77（使用者 12/19：強的投手只能提早揮，又被吊到）：你打哪些球種常太早按 → 手機「下一球」寫「晚點按」。
    - 你常太早：你打擊、按了揮棒鍵的球（球種＝字卡或路線猜的 pitch_guess），按鍵比球到落點早 `EARLY_DT` 0.20 秒以上的佔
      `EARLY_SHARE` 以上（≥`MIN_SWINGS` 次）。不用中位數：打到的球按鍵時間本來就在 −0.1 附近，會把中位數拉回來。
    - v2.0.87：只算新算法的到達時間（`mv_ver`）。以前比賽當下的到達時間常晚記 0.2 秒以上（揮空 56%、打到 6%）→
      看起來像「早按就打不到」（AP卡特球 13/31、BG伸卡球 10/13…）；改對之後 AP卡特球 0/29、BG伸卡球 1/13，沒有一種要提醒。
    - 「沒打過、比四縫線晚到 0.15 秒以上」不再提醒：那種球你早 0.20 秒以上按的只有 4%，跟其他球一樣（12/24，136 次 vs 670 次）。"""
    MIN_ARRIVE = 8
    EARLY_DT, EARLY_SHARE, MIN_SWINGS = -0.20, 0.35, 8
    BASE = '四縫線'

    def __init__(self, rows=()):
        self.see = defaultdict(list)     # 球種 → [藍圈看到到落點幾秒]
        self.dt = defaultdict(list)      # 球種 → [你按鍵比球到早幾秒（負＝早）]
        self._cache = {}
        for r in rows:
            self.add(r)

    def add(self, r):
        p = r.get('pitch') or r.get('pitch_guess') or ''
        if not p or r.get('mv_ver') != MV_VER:
            return
        rl = _fl(r.get('rel_left'))
        if rl is not None and r.get('result') in ('STRIKE', 'BALL'):
            self.see[p].append(rl + REL_DT)
        d = _fl(r.get('key_dt'))
        if d is not None and r.get('key_swing') and r.get('pitcher_side') in ('opp', ''):
            self.dt[p].append(d)
        self._cache.pop(p, None)
        if p == self.BASE:
            self._cache.clear()

    def late_by(self, pitch):
        """這個球種比四縫線晚到幾秒（樣本不夠 None）"""
        a, b = self.see.get(pitch, ()), self.see.get(self.BASE, ())
        if len(a) < self.MIN_ARRIVE or len(b) < self.MIN_ARRIVE:
            return None
        return st.median(a) - st.median(b)

    def tip(self, pitch):
        """→ {'k': 'early'（你常太早按）, 'early' 幾次早, 'n' 幾次, 'late' 比四縫線晚到幾秒}；不用提醒 None"""
        if not pitch:
            return None
        if pitch in self._cache:
            return self._cache[pitch]
        d = self.dt.get(pitch, ())
        early = sum(1 for x in d if x < self.EARLY_DT)
        out = None
        if len(d) >= self.MIN_SWINGS and early >= self.EARLY_SHARE * len(d):
            late = self.late_by(pitch)
            out = {'k': 'early', 'early': early, 'n': len(d), 'late': None if late is None else round(late, 2)}
        self._cache[pitch] = out
        return out

    def text(self, pitch):
        t = self.tip(pitch)
        return '' if not t else (f"你打 {pitch} 常太早按（{t['n']} 次裡 {t['early']} 次比球到早 {-self.EARLY_DT:.2f} 秒以上；"
                                 f"最好在球到之前 {-self.EARLY_DT:.2f} 秒內按）→ 晚一點按")


class Profile:
    """每張卡每個球種最後轉多少（轉彎 mv_bu／mv_bv 的中位數），照球速分快慢（集氣多＝快＝轉越多）。
    一球一球加（HUD），`get` 回傳 dict、`text` 給一句話"""
    MIN_N = 3
    MIN_SPLIT = 9      # 有球速的球這麼多才分快慢

    def __init__(self, rows=()):
        self.d = defaultdict(list)     # (卡, 球種) → [(bu, bv, 球速 or None)]
        for r in rows:
            self.add(r)

    def add(self, r):
        if r.get('result') not in ('STRIKE', 'BALL'):
            return
        b = _brk(r)
        k, p = _card(r), r.get('pitch') or ''
        if b is None or not k or not p:
            return
        sp = _fl(r.get('speed'))
        self.d[(k, p)].append((b[0], b[1], sp if sp is not None and sp >= 100 else None))

    def get(self, cards, pitch):
        v = [x for c in cards for x in self.d.get((c, pitch), ())]
        if len(v) < self.MIN_N:
            return None
        bu, bv = st.median(x[0] for x in v), st.median(x[1] for x in v)
        g = {'n': len(v), 'bu': bu, 'bv': bv, 'dir': direction(bu, bv),
             'mag': st.median(math.hypot(x[0], x[1]) * 3 for x in v), 'slow': None, 'fast': None}
        sv = [x for x in v if x[2] is not None]
        if len(sv) >= self.MIN_SPLIT:
            sps = sorted(x[2] for x in sv)
            lo, hi = sps[len(sps) // 3], sps[(2 * len(sps)) // 3]
            if hi - lo >= 1.0:
                ms = [math.hypot(x[0], x[1]) * 3 for x in sv if x[2] <= lo]
                mf = [math.hypot(x[0], x[1]) * 3 for x in sv if x[2] >= hi]
                g.update(slow=(lo, st.median(ms)), fast=(hi, st.median(mf)))
        return g

    def text(self, cards, pitch, short=False):
        g = self.get(cards, pitch)
        if g is None:
            return None
        if not g['dir'] and g['mag'] < 0.5:
            return '幾乎不轉'
        d = f"往{g['dir']}轉" if g['dir'] else '轉（方向不固定）'
        if g['slow'] and g['fast'] and g['fast'][1] - g['slow'][1] >= 0.3:
            (lo, ms), (hi, mf) = g['slow'], g['fast']
            if short:
                return f"{d} {ms:.1f}～{mf:.1f} 格"
            return f"{d} {g['mag']:.1f} 格（{lo:.0f} 以下 {ms:.1f}、{hi:.0f} 以上 {mf:.1f}）"
        return f"{d} {g['mag']:.1f} 格"

    def table(self, min_n=MIN_N):
        """[(卡, 球種, 幾球, 這句話)]，球多的先"""
        out = []
        for (k, p), v in self.d.items():
            if len(v) >= min_n:
                out.append((k, p, len(v), self.text([k], p)))
        out.sort(key=lambda x: -x[2])
        return out


def weather_line(rows, min_n=10):
    """投手卡的天氣（pit_wx，TAB 讀的）跟這局的天氣：對到／無關／被剋時，轉彎是這張卡這個球種平常（中位數）的幾倍（v2.0.44）"""
    try:
        import tabcards
    except Exception:
        return ''
    g = defaultdict(list)
    for r in rows:
        b = _brk(r)
        if r.get('result') in ('STRIKE', 'BALL') and b is not None and _card(r) and r.get('pitch'):
            g[(_card(r), r['pitch'])].append((math.hypot(*b), tabcards.wx_match(r.get('pit_wx'), r.get('weather'))))
    ratio = defaultdict(list)
    for v in g.values():
        if len(v) < 5:
            continue
        m = st.median(x[0] for x in v)
        if m * 3 < 0.5:
            continue                    # 本來就不太轉的不算
        for mag, w in v:
            if w:
                ratio[w].append(mag / m)
    parts = [f"{name} {st.median(ratio[k]):.2f} 倍（{len(ratio[k])} 球）" for k, name in
             (('same', '天氣對到'), ('neutral', '無關'), ('against', '被剋')) if len(ratio[k]) >= min_n]
    return ('投手卡的天氣 vs 這局：轉彎是平常的 ' + '｜'.join(parts)) if parts else ''


def pot_weather_lines(rows, min_base=5, min_cond=3):
    """投手卡的天氣潛能（v2.0.69；使用者 12/15：最佳狀態只有投手有）：同一張卡同一個球種比自己——
    天氣對到／被剋的局比無關的局，球速差多少、轉彎是幾倍（平常轉半格以上的才比轉彎）；
    ① 最佳狀態（天氣加成 +50%）：天氣對到時，有的卡 vs 沒有的卡；② 調整狀態／鐵人／熱情（相剋效果減少）：被剋時，有的卡 vs 沒有的卡；
    ③ 晴天達人／陰天達人…：那種天氣的局（卡的天氣無關時）比其他天氣的局。
    潛能讀不到（pit_pot 空的或有 ?）的球不算（分不出有沒有）。每組：比的那邊 ≥ min_cond 球、無關 ≥ min_base 球，用兩邊少的當權重"""
    import tabcards
    g = defaultdict(lambda: defaultdict(list))      # (卡, 球種) → same／neutral／against → [(球速, 轉彎格)]
    fan = defaultdict(lambda: defaultdict(list))    # (卡, 球種) → 這局的天氣（卡的天氣無關的局）→ [...]
    pots = {}
    for r in rows:
        s_pot = r.get('pit_pot') or ''
        if r.get('result') not in ('STRIKE', 'BALL') or not r.get('pitch') or not _card(r) or not s_pot or '?' in s_pot:
            continue
        m = tabcards.wx_match(r.get('pit_wx'), r.get('weather'))
        if not m:
            continue
        b = _brk(r)
        x = (_fl(r.get('speed')), math.hypot(*b) * 3 if b is not None else None)
        k = (_card(r), r['pitch'])
        g[k][m].append(x)
        pots[k] = {n for n in tabcards.pot_names(s_pot) if n}
        if m == 'neutral':
            fan[k][r.get('weather')].append(x)

    def eff(cond, base):
        """(球速差, 轉彎 log 倍數 or None, 權重)；不夠球回 None"""
        if len(cond) < min_cond or len(base) < min_base:
            return None
        w = min(len(cond), len(base))
        sc, sb = [x[0] for x in cond if x[0]], [x[0] for x in base if x[0]]
        ds = st.median(sc) - st.median(sb) if len(sc) >= min_cond and len(sb) >= min_base else None
        bc, bb = [x[1] for x in cond if x[1] is not None], [x[1] for x in base if x[1] is not None]
        lr = (math.log(max(st.median(bc), 0.05) / st.median(bb))
              if len(bc) >= min_cond and len(bb) >= min_base and st.median(bb) >= 0.5 else None)
        return (ds, lr, w, len(cond)) if (ds is not None or lr is not None) else None

    def avg(es):
        es = [e for e in es if e]
        if not es:
            return None
        sp = [(e[0], e[2]) for e in es if e[0] is not None]
        br = [(e[1], e[2]) for e in es if e[1] is not None]
        t = []
        if sp:
            t.append(f"球速 {sum(d * w for d, w in sp) / sum(w for _, w in sp):+.1f} km/h")
        if br:
            t.append(f"轉彎 {math.exp(sum(d * w for d, w in br) / sum(w for _, w in br)):.2f} 倍")
        return '、'.join(t) + f"（{len(es)} 組、{sum(e[3] for e in es)} 球）"

    out = []
    for m, names, what in (('same', tabcards.POT_WX_BOOST, '天氣對到比無關'), ('against', tabcards.POT_WX_GUARD, '被剋比無關')):
        yes = avg([eff(v.get(m, []), v.get('neutral', [])) for k, v in g.items() if pots[k] & set(names)])
        no = avg([eff(v.get(m, []), v.get('neutral', [])) for k, v in g.items() if not pots[k] & set(names)])
        if yes:
            out.append(f"{'／'.join(names)}：{what} 有的卡 {yes}；沒有的卡 {no or '還沒有'}")
    for pot, wx in tabcards.POT_WX_FAN.items():
        es = []
        for k, v in fan.items():
            if pot in pots[k]:
                es.append(eff(v.get(wx, []), [x for w2, xs in v.items() if w2 != wx for x in xs]))
        a = avg(es)
        if a:
            out.append(f"{pot}：{wx}天的局比其他天氣的局（卡的天氣無關的局）{a}")
    return out


GRADE_ORDER = ('下', '中', '上', '最上', '超上', '極上')


def grade_lines(rows, min_n=8, top=12):
    """同一個球種名字、在卡上的等級不同（TAB 投手卡的球種表，v2.0.52）：球速、轉彎的中位數。
    不同的卡混在一起比（同一個球種名字，等級高的多半是比較好的卡），每個等級寫幾張卡。每個等級 ≥ min_n 球、至少兩個等級才列"""
    import tabcards
    g = defaultdict(lambda: defaultdict(list))
    for r in rows:
        b = _brk(r)
        gr = tabcards.pitch_grade(r)
        if r.get('result') in ('STRIKE', 'BALL') and gr and r.get('pitch'):
            g[r['pitch']][gr].append((math.hypot(*b) * 3 if b is not None else None, _fl(r.get('speed')), _card(r)))
    out = []
    for p, by in sorted(g.items(), key=lambda x: -sum(len(v) for v in x[1].values())):
        parts = []
        for gr in GRADE_ORDER:
            v = by.get(gr) or []
            if len(v) < min_n:
                continue
            sp = [x[1] for x in v if x[1]]
            mg = [x[0] for x in v if x[0] is not None]
            t = [f"{st.median(sp):.1f} km/h"] if sp else []
            t += [f"轉 {st.median(mg):.1f} 格"] if len(mg) >= min_n else []
            parts.append(f"{gr} " + '、'.join(t) + f"（{len(v)} 球、{len({x[2] for x in v if x[2]})} 張卡）")
        if len(parts) >= 2:
            out.append(f"{p}：" + '｜'.join(parts))
        if len(out) >= top:
            break
    return out


def pot_lines(rows, min_n=8, top=10):
    """投手卡的潛能（TAB 讀到的 pit_pot，v2.0.67）：同一個球種、卡上同一個等級，有這個潛能的卡 vs 沒有的卡——球速差多少、轉彎是幾倍。
    每一組（球種＋等級）兩邊各 ≥ min_n 球才算，用兩邊球數少的那邊當權重平均。不同的卡比（卡本身的數值也不同），只供參考"""
    import tabcards
    g = defaultdict(list)       # (球種, 等級) → [(潛能 set, 球速, 轉彎, 卡)]
    for r in rows:
        if r.get('result') not in ('STRIKE', 'BALL') or not r.get('pitch') or not r.get('pit_pot'):
            continue
        gr = tabcards.pitch_grade(r)
        pots = {n for n in tabcards.pot_names(r['pit_pot']) if n and n != '?'}
        if not gr or not pots:
            continue
        b = _brk(r)
        g[(r['pitch'], gr)].append((pots, _fl(r.get('speed')), math.hypot(*b) * 3 if b is not None else None, _card(r)))
    allp = Counter(p for v in g.values() for x in v for p in x[0])
    res = []
    for p in allp:
        dsp, rbr, nb, cards = [], [], 0, set()
        for v in g.values():
            yes = [x for x in v if p in x[0]]
            no = [x for x in v if p not in x[0]]
            if len(yes) < min_n or len(no) < min_n:
                continue
            w = min(len(yes), len(no))
            sy, sn = [x[1] for x in yes if x[1]], [x[1] for x in no if x[1]]
            if len(sy) >= min_n and len(sn) >= min_n:
                dsp.append((st.median(sy) - st.median(sn), w))
            by_, bn = [x[2] for x in yes if x[2] is not None], [x[2] for x in no if x[2] is not None]
            if len(by_) >= min_n and len(bn) >= min_n and st.median(bn) >= 0.5:     # 平常轉半格以上的才比轉幾倍
                rbr.append((math.log(max(st.median(by_), 0.05) / st.median(bn)), w))
            nb += len(yes)
            cards |= {x[3] for x in yes if x[3]}
        if not dsp and not rbr:
            continue
        t = []
        if dsp:
            t.append(f"球速 {sum(d * w for d, w in dsp) / sum(w for _, w in dsp):+.1f} km/h")
        if rbr:
            t.append(f"轉彎 {math.exp(sum(d * w for d, w in rbr) / sum(w for _, w in rbr)):.2f} 倍")
        res.append((nb, f"{p}（{len(cards)} 張卡、{nb} 球、{max(len(dsp), len(rbr))} 組）：" + '、'.join(t)))
    return [x for _, x in sorted(res, key=lambda x: -x[0])[:top]]


def swing_lines(rows):
    """你打擊（出手前看得到你的框）、揮棒判得出來的球：照轉多少分，你揮了幾 %、揮了打到幾 %（看位移大的球要不要放掉）"""
    try:
        import batbox
        import guess
    except Exception:
        return []
    buck = [(0, 1, '轉不到 1 格'), (1, 2, '1～2 格'), (2, 3, '2～3 格'), (3, 99, '3 格以上')]
    c = defaultdict(lambda: [0, 0, 0])      # 球數、揮、打到
    big = defaultdict(lambda: [0, 0])
    for r in rows:
        m = guess.mybox(r)
        b = _brk(r)
        if not m or m[1] != 'pre' or b is None or r.get('pitcher_side') not in ('opp', ''):
            continue
        sw = '1' if r.get('result') == 'CONTACT' else batbox.swing_of(r)
        if sw not in ('1', '0'):
            continue
        mag = math.hypot(*b) * 3
        for lo, hi, name in buck:
            if lo <= mag < hi:
                c[name][0] += 1
                c[name][1] += sw == '1'
                c[name][2] += r.get('result') == 'CONTACT'
        if mag >= BIG * 3 and sw == '1' and r.get('result') != 'CONTACT' and r.get('pitch'):
            big[r['pitch']][0] += 1        # 有字卡＝沒打到（打出去的球沒有字卡、不知道球種）
    if not c:
        return []
    out = ['你打擊時，球最後轉多少 → 你揮了幾 %、揮了打到幾 %：' + '｜'.join(
        f"{name} {v[0]} 球 揮 {100 * v[1] / v[0]:.0f}%、打到 {100 * v[2] / max(1, v[1]):.0f}%" for _, _, name in buck
        for v in [c[name]] if v[0])]
    if big:
        out.append('轉 2 格以上你揮空的球種：' + '、'.join(f'{p} {a[0]} 次' for p, a in
                                               sorted(big.items(), key=lambda x: -x[1][0])[:8]))
    return out


def game_lines(rows, hist=(), top=6):
    """賽後摘要：這場對手的卡用的球種最後怎麼跑（這場的球＋以前的紀錄一起算中位數）→ ['NH曲球：往下 3.6 格（74 球）', …]
    同一個球種名字這場有好幾張卡在用才在前面寫卡的編號"""
    this = [r for r in rows if r.get('pitcher_side') in ('opp', '') and r.get('result') in ('STRIKE', 'BALL')]
    if not this:
        return []
    prof = Profile(list(hist) + list(rows))
    use = defaultdict(int)
    for r in this:
        if _card(r) and r.get('pitch'):
            use[(_card(r), r['pitch'])] += 1
    names = defaultdict(int)
    for (k, p) in use:
        names[p] += 1
    out = []
    for (k, p), n in sorted(use.items(), key=lambda x: -x[1]):
        t = prof.text([k], p)
        if t is None:
            continue
        out.append(f"{k + ' ' if names[p] > 1 else ''}{p}：{t}（{prof.get([k], p)['n']} 球）")
        if len(out) >= top:
            break
    return out


def game_line(rows, hist=()):
    """賽後摘要的一行"""
    ls = game_lines(rows, hist)
    return ('對手的球最後轉多少（1 格＝好球帶的 1/3；集氣越多、球越快轉越多）：' + '｜'.join(ls)) if ls else ''


def exam(rows, hist=()):
    """出手判斷（只記錄）的成績：有 rel_p、落點可靠的好壞球。回傳 dict"""
    seen = defaultdict(lambda: defaultdict(int))
    for r in hist:
        if _card(r) and r.get('pitch'):
            seen[_card(r)][r['pitch']] += 1
    res = {'n': 0, 'ok': 0, 'inz': 0, 'sure': 0, 'sure_ok': 0, 'left': [], 'chase': 0, 'chase_warn': 0,
           'pn': 0, 'p1': 0, 'p2': 0}
    try:
        import batbox
    except Exception:
        batbox = None
    for r in rows:
        p = _fl(r.get('rel_p'))
        o = out_of_zone(r) if p is not None else None
        if p is not None and o is not None:
            res['n'] += 1
            res['ok'] += (p >= 0.5) == bool(o)
            res['inz'] += not o
            if p >= REL_SURE:
                res['sure'] += 1
                res['sure_ok'] += bool(o)
            lf = _fl(r.get('rel_left'))
            if lf is not None:
                res['left'].append(lf)
            if o and r.get('pitcher_side') == 'opp' and batbox is not None and batbox.swing_of(r) == '1':
                res['chase'] += 1
                res['chase_warn'] += p >= REL_SURE
        votes = [v.split(':')[0] for v in (r.get('rel_votes') or '').split('|') if v]
        rep = seen.get(_card(r), {})
        if votes and r.get('pitch') and sum(rep.values()) >= 10:
            cand = [v for v in votes if v in rep][:2]
            if cand:
                res['pn'] += 1
                res['p1'] += cand[0] == r['pitch']
                res['p2'] += r['pitch'] in cand
        if _card(r) and r.get('pitch'):
            seen[_card(r)][r['pitch']] += 1
    try:
        import early
        res['early'] = early.exam_line(rows)
    except Exception:
        res['early'] = ''
    return res


def exam_line(res):
    if not res or not res['n']:
        return ''
    s = (f"出手判斷（只記錄，沒出聲）：{res['n']} 球，好球帶內外猜對 {100 * res['ok'] / res['n']:.0f}%"
         f"（一律猜好球帶內 {100 * res['inz'] / res['n']:.0f}%）；很有把握說壞球 {res['sure']} 球、真的在好球帶外 {res['sure_ok']} 球")
    if res['chase']:
        s += f"；你追打的 {res['chase']} 球會提醒到 {res['chase_warn']} 球"
    if res['left']:
        s += f"；判斷時離球到中位數 {st.median(res['left']):.2f} 秒"
    if res['pn']:
        s += f"；球種（這張卡投過的裡面挑）第一名 {100 * res['p1'] / res['pn']:.0f}%、前兩名 {100 * res['p2'] / res['pn']:.0f}%"
    if res.get('early'):
        s += '。' + res['early']
    return s


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    import store
    rows = store.load()
    rows.sort(key=lambda r: (r.get('game') or '', int(_fl(r.get('idx')) or 0)))
    if argv and argv[0] == 'exam':
        by = defaultdict(list)
        for r in rows:
            by[r.get('game')].append(r)
        hist = []
        for g, rs in by.items():
            res = exam(rs, hist)
            if res['n']:
                print(g, exam_line(res))
            hist += rs
        print('全部：', exam_line(exam(rows)) or '還沒有出手判斷的紀錄（收集器 2.0.43 以後、或 add_tracks 補過的直播）')
        return 0
    prof = Profile(rows)
    tab = prof.table()
    if not tab:
        print('還沒有變化幅度的紀錄（收集器 2.0.43 以後、或 add_tracks 補過的直播）')
        return 0
    print('每張卡每個球種最後轉多少（照到達前 0.35→0.25 秒的方向直直走 vs 最後落點；中位數，1 格＝好球帶的 1/3）')
    by = defaultdict(list)
    for r in rows:
        b = _brk(r)
        if r.get('result') in ('STRIKE', 'BALL') and b is not None and r.get('pitch'):
            by[(r['pitch'], r.get('throws') or '')].append(r)
    print('\n球種（全部的卡；左右投分開）')
    names = defaultdict(int)
    for (p, t), v in by.items():
        names[p] += len(v)
    for p, _ in sorted(names.items(), key=lambda x: -x[1])[:30]:
        parts = []
        for t, name in (('R', '右投'), ('L', '左投'), ('', '不知道')):
            w = [_brk(r) for r in by.get((p, t), ())]
            if len(w) >= 5:
                du, dv = st.median(x[0] for x in w), st.median(x[1] for x in w)
                mg, d = st.median(math.hypot(*x) * 3 for x in w), direction(du, dv)
                t = '幾乎不轉' if mg < 0.5 else (f'往{d}轉 {mg:.1f} 格' if d else f'轉 {mg:.1f} 格（方向不固定）')
                parts.append(f"{name} {t}（{len(w)}）")
        print(f"  {p}：{'｜'.join(parts)}")
    print('\n每張卡')
    for k, p, n, t in tab[:60]:
        print(f"  {k} {p}：{t}（{n} 球）")
    for x in swing_lines(rows):
        print('\n' + x)
    w = weather_line(rows)
    print('\n' + (w or '投手卡的天氣還不夠多（2.0.44 起按 TAB 讀；以前的場次用 tools/dev/add_throws.py 補）'))
    gl = grade_lines(rows)
    print('\n同一個球種、卡上的等級不同（TAB 投手卡的球種表）：' if gl else
          '\n球種的等級還不夠多（2.0.52 起按 TAB 讀投手卡的球種表；以前的場次用 tools/dev/add_throws.py 補）')
    for x in gl:
        print('  ' + x)
    wl = pot_weather_lines(rows)
    print('\n投手卡的天氣潛能（同一張卡同一個球種比自己）：' if wl else
          '\n投手卡的天氣潛能還不夠多（最佳狀態、調整狀態、晴／陰天達人；2.0.66 起按 TAB 讀）')
    for x in wl:
        print('  ' + x)
    pl = pot_lines(rows)
    print('\n投手卡的潛能（同一個球種、同一個等級，有這個潛能的卡 vs 沒有的卡）：' if pl else
          '\n投手卡的潛能還不夠多（2.0.66 起按 TAB 讀；以前的場次用 tools/dev/add_throws.py 補）')
    for x in pl:
        print('  ' + x)
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
