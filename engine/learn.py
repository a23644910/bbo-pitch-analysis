# -*- coding: utf-8 -*-
"""自我學習（v2.0.45）：打擊模擬器第一版＋你按鍵的時機＋每晚的學習報告。

1. 打到的機率（`ContactModel`）：你出手前看得到框、有揮的球 → 球離框中心多遠（左右、上下各除以半個框）、
   最後轉多少、球速比這張卡這個球種平常快多少 → 打到（CONTACT）的機率（羅吉斯迴歸，numpy 自己算，照時間學、照時間考）。
2. 模擬器（`simulate_box`）：對手這張卡（＋同選手的卡）在這個球數以前投過的球，每一球都假設「框放這一格、好球帶內的球都揮」，
   用打到的機率模型算九格各能打到多少 → 最好的那一格。跟現在的建議框（最常來的那一格）比，照時間一球一球考
   （只用之前的球；模型也只用之前的資料學）。這是模型估的，不是真的打出來的——要拿比賽當下的結果驗證才算數。
3. 你按鍵的時機（`key_lines`）：收集器 2.0.45 起記你打擊時按的 A／S／D（哪一種揮、什麼時候按），
   跟藍圈到達落點的時間比 → 每個球種、快慢你平均早／晚幾秒、打到幾 %。也拿來核對揮棒偵測（有按鍵＝有揮）。
4. 每晚報告（`report`）：tools/nightly.py 叫它，寫進資料庫資料夾的 learn_report.md。
5. 什麼時候揮、揮不揮（v2.0.75，P6-3；`swing_timing_lines`、`swing_decision_lines`）：有記到按鍵的場次，你打擊、出手前看得到框的球
   → 按鍵比球到早幾秒 vs 打到幾 %；球離你的框多遠 × 好球帶內外 × 兩好球前後，揮了／沒揮各是什麼結果。

    python engine/learn.py          # 印報告
"""
import math
import os
import statistics as st
import sys
from collections import Counter, defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FEATS = ('|左右|', '|上下|', '框外多遠', '轉幾格', '比平常快')
# v2.0.75（P6-3）：按鍵比球到落點早幾秒（key_dt，負的＝早）；球離你的框多遠（半個框＝1）
# v2.0.87 改成三段：到達時間改對之後，你往框來的球 406 次揮棒 9 成在球到之前 0.20 秒內（打到 73%）、更早 48%、球到了才按 6%。
# 0.20 秒內不再細分：打出去的球到達時間是用最後的速度推的，跟揮空的可能差 0.02～0.035 秒，細分的高低會跟著變（三段的不會）
TIMING = (('早', -9.0, -0.20), ('剛好', -0.20, 0.0), ('太晚', 0.0, 9.0))
TIMING_TXT = {'早': '早 0.20 秒以上', '剛好': '球到之前 0.20 秒內', '太晚': '球到了才按'}
NEAR_BOX, FAR_BOX = 1.2, 1.4     # 球離框中心不到 1.2 個半框＝往框來；1.4 以上＝框放錯（12/18 筆電：揮了打到 4%）
MIN_GROUP = 5


def _f(v):
    try:
        return float(v) if v not in ('', None) else None
    except (TypeError, ValueError):
        return None


def _mag(r):
    bu, bv = _f(r.get('mv_bu')), _f(r.get('mv_bv'))
    return None if bu is None or bv is None else math.hypot(bu, bv) * 3


def swing_rows(rows):
    """你出手前看得到框、有揮的球（打出去一定是揮）→ [(row, 特徵, 打到 0/1)]"""
    import batbox
    import guess
    spd = defaultdict(list)
    for r in rows:
        s = _f(r.get('speed'))
        if s and s >= 100 and r.get('pitch'):
            spd[r['pitch']].append(s)
    med = {p: st.median(v) for p, v in spd.items() if len(v) >= 5}
    out = []
    for r in rows:
        m = guess.mybox(r)
        if not m or m[1] != 'pre' or r.get('pitcher_side') not in ('opp', ''):
            continue
        sw = batbox.swing_of(r)
        if sw != '1':
            continue
        f = feat(r, m[0], med)
        if f is None:
            continue
        out.append((r, f, 1 if r.get('result') == 'CONTACT' else 0))
    return out


def feat(r, box, speed_med=None, mag=None):
    """球（落點）相對框 box（畫面上的框中心 u, v）→ 特徵；沒有落點回傳 None"""
    import guess
    p = guess._uv(r)
    if p is None:
        return None
    w, h = _f(r.get('mybox_w')) or guess.BOX_W, _f(r.get('mybox_h')) or guess.BOX_H
    du, dv = abs(p[0] - box[0]) / (w / 2), abs(p[1] - box[1]) / (h / 2)
    mg = _mag(r) if mag is None else mag
    s = _f(r.get('speed'))
    fast = (s - speed_med.get(r.get('pitch'), s)) if (s and speed_med) else 0.0
    return [min(du, 3.0), min(dv, 3.0), max(0.0, max(du, dv) - 1.0), mg if mg is not None else 0.0, fast]


class ContactModel:
    """羅吉斯迴歸（打到的機率）。特徵加平方項讓「離框中心越遠掉越快」學得到"""

    def __init__(self, l2=1.0):
        self.w = None
        self.l2 = l2

    @staticmethod
    def _x(F):
        F = np.asarray(F, float)
        return np.hstack([np.ones((len(F), 1)), F, F[:, :2] ** 2])

    def fit(self, F, y, iters=300):
        X, y = self._x(F), np.asarray(y, float)
        w = np.zeros(X.shape[1])
        for _ in range(iters):        # 牛頓法（IRLS）
            p = 1 / (1 + np.exp(-X @ w))
            g = X.T @ (p - y) + self.l2 * np.r_[0, w[1:]]
            H = (X * (p * (1 - p))[:, None]).T @ X + self.l2 * np.diag(np.r_[0, np.ones(len(w) - 1)])
            step = np.linalg.solve(H, g)
            w -= step
            if np.abs(step).max() < 1e-6:
                break
        self.w = w
        return self

    def p(self, F):
        return 1 / (1 + np.exp(-self._x(F) @ self.w))


def contact_exam(rows, min_train=150):
    """照時間：前面的球學、後面的球考（每 100 球重學一次）→ {'n', 'brier', 'base_brier', 'auc'}"""
    data = swing_rows(rows)
    if len(data) < min_train + 50:
        return {'n': 0}
    ps, ys = [], []
    for i in range(min_train, len(data), 100):
        tr, te = data[:i], data[i:i + 100]
        m = ContactModel().fit([f for _, f, _ in tr], [y for _, _, y in tr])
        ps += list(m.p([f for _, f, _ in te]))
        ys += [y for _, _, y in te]
    ps, ys = np.array(ps), np.array(ys)
    base = np.mean([y for _, _, y in data[:min_train]])
    pos, neg = ps[ys == 1], ps[ys == 0]
    auc = float(np.mean([(a > b) + 0.5 * (a == b) for a in pos[:400] for b in neg[:400]])) if len(pos) and len(neg) else float('nan')
    return {'n': len(ys), 'brier': float(np.mean((ps - ys) ** 2)), 'base_brier': float(np.mean((base - ys) ** 2)), 'auc': auc}


def curve(model, mags=(0.5, 2.0, 3.5), dists=(0.3, 0.6, 0.9, 1.2, 1.6)):
    """模型學到的：球離框中心多遠（取大的那邊）×轉幾格 → 打到的機率表"""
    out = {}
    for mg in mags:
        out[mg] = [float(model.p([[d, 0.0, max(0.0, d - 1.0), mg, 0.0]])[0]) for d in dists]
    return dists, out


def cell_class(col, row):
    """九格的種類：正中／中間那一行或列（邊）／四個角"""
    return 'center' if (col, row) == (1, 1) else ('edge' if 1 in (col, row) else 'corner')


def safe_rates(rows, k=5):
    """打出去（界內）之後上壘的機率，照框放在哪一種格子（四個角／邊／正中）；兩隊都算、看下一球推的結果（outcome）。
    使用者 12/10：框放正中打不好——打到不等於打得好，模擬器要乘這個"""
    import guess
    c = defaultdict(lambda: [0, 0])
    for r in rows:
        if r.get('result') != 'CONTACT' or r.get('outcome') not in ('safe', 'out'):
            continue
        m = guess.mybox(r)
        if not m:
            continue
        col, row = guess.GRID.index(m[0][0]) if m[0][0] in guess.GRID else 1, guess.GRID.index(m[0][1]) if m[0][1] in guess.GRID else 1
        cls = cell_class(col, row)
        c[cls][0] += 1
        c[cls][1] += r['outcome'] == 'safe'
    tot = sum(v[0] for v in c.values())
    base = sum(v[1] for v in c.values()) / tot if tot else 0.45
    return {cls: (c[cls][1] + k * base) / (c[cls][0] + k) for cls in ('corner', 'edge', 'center')}, {k2: v[0] for k2, v in c.items()}


# ---- v2.0.78：打出去會不會是安打（使用者 12/21：最終要知道這一球打出去是安打還是全壘打、打得好不好） ----
# 12/21 雲端 all_pitches.csv（比賽當下）你打出去、界內、出手前看得到框、落點可靠的 379 球照時間考：
# 球離框中心左右／上下（半個框＝1）＋縮框 → AUC 0.68（只用距離 0.66）；按鍵時機、最後轉幾格、打者卡力量／打擊等級加進去沒有更準 → 不放。
HIT_FEATS = ('|左右|', '|上下|', '框外多遠', '縮框')
HIT_BANDS = ((0.0, 0.5, '框正中間'), (0.5, 0.8, '框中間'), (0.8, 1.1, '框邊'), (1.1, 9.0, '框外勉強碰到'))
HIT_CALIB = ((0.0, 0.40), (0.40, 0.55), (0.55, 1.01))


def hit_feat(r, box):
    """打到的那一刻：球（藍圈）離你出手前的框中心 → [左右, 上下（半個框＝1）, 框外多遠, 縮框 0/1]；沒有落點 None"""
    import guess
    p = _uv(r)
    if p is None:
        return None
    w, h = _f(r.get('mybox_w')) or guess.BOX_W, _f(r.get('mybox_h')) or guess.BOX_H
    du, dv = abs(p[0] - box[0]) / (w / 2), abs(p[1] - box[1]) / (h / 2)
    return [min(du, 3.0), min(dv, 3.0), max(0.0, max(du, dv) - 1.0), 1.0 if r.get('mybox_color') == 'yellow' else 0.0]


def hit_rows(rows):
    """你打出去、界內（outcome out／safe）、出手前看得到框、落點可靠的球 → [(row, 特徵, 安打 0/1)]（照時間排好的 rows）"""
    import guess
    out = []
    for r in rows:
        if r.get('result') != 'CONTACT' or r.get('outcome') not in ('safe', 'out') or r.get('pitcher_side') not in ('opp', ''):
            continue
        m = guess.mybox(r)
        if not m or m[1] != 'pre':
            continue
        f = hit_feat(r, m[0])
        if f is not None:
            out.append((r, f, 1 if r['outcome'] == 'safe' else 0))
    return out


def hit_exam(rows, min_train=120, step=50):
    """照時間：前面的球學、後面的球考 → {'n', 'brier', 'base_brier', 'auc', 'calib': [(lo, hi, 球數, 模型說, 實際)]}"""
    data = hit_rows(rows)
    if len(data) < min_train + 30:
        return {'n': 0, 'have': len(data)}
    ps, ys = [], []
    for i in range(min_train, len(data), step):
        tr, te = data[:i], data[i:i + step]
        m = ContactModel(l2=2.0).fit([f for _, f, _ in tr], [y for _, _, y in tr])
        ps += list(m.p([f for _, f, _ in te]))
        ys += [y for _, _, y in te]
    ps, ys = np.array(ps), np.array(ys, float)
    base = np.mean([y for _, _, y in data[:min_train]])
    pos, neg = ps[ys == 1], ps[ys == 0]
    auc = float(np.mean([(a > b) + 0.5 * (a == b) for a in pos[:500] for b in neg[:500]])) if len(pos) and len(neg) else float('nan')
    calib = []
    for lo, hi in HIT_CALIB:
        s = (ps >= lo) & (ps < hi)
        if s.sum():
            calib.append((lo, hi, int(s.sum()), float(ps[s].mean()), float(ys[s].mean())))
    return {'n': len(ys), 'brier': float(np.mean((ps - ys) ** 2)), 'base_brier': float(np.mean((base - ys) ** 2)),
            'auc': auc, 'calib': calib, 'have': len(data)}


def _hit_band(d):
    return next((name for lo, hi, name in HIT_BANDS if lo <= d < hi), HIT_BANDS[-1][2])


def _pct(a, n):
    return f"{100 * a / n:.0f}%" if n else '-'


def hit_lines(rows):
    """每晚報告第 6 段（v2.0.78）：打出去的結果分細、打在框的哪裡／放框縮框／按的時機 → 安打幾 %、模型照時間考準不準、
    「揮一次會安打」（打到 × 界內 × 安打）照球離框中心多遠；長打、全壘打（壘包讀得到的）"""
    import outcome
    data = hit_rows(rows)
    out = []
    mine = [r for r in rows if r.get('result') == 'CONTACT' and r.get('pitcher_side') in ('opp', '')
            and (__import__('guess').mybox(r) or (None, ''))[1] == 'pre']
    hk = Counter(r.get('hit') for r in mine if r.get('outcome') == 'safe' and r.get('hit'))
    n_safe = sum(1 for r in mine if r.get('outcome') == 'safe')
    if not data:
        return ['你打出去、看得到框的球還沒有']
    s = sum(y for _, _, y in data)
    out.append(f"你打出去、界內、出手前看得到框、落點可靠的 {len(data)} 球：安打 {s}（{_pct(s, len(data))}）、出局 {len(data) - s}")
    if n_safe:
        out.append(f"安打是幾壘（壘包讀得到的 {sum(hk.values())}/{n_safe} 支；以前的場次補完壘包會更多）：" + outcome.hit_text(hk))
    bands = defaultdict(lambda: [0, 0, 0])
    for r, f, y in data:
        b = bands[_hit_band(max(f[0], f[1]))]
        b[0] += 1
        b[1] += y
        b[2] += r.get('hit') in ('2B', '3B', 'HR')
    out.append('打在框的哪裡（球離框中心，取左右、上下大的，半個框＝1）→ 安打：'
               + '、'.join(f"{name}（{lo}～{hi if hi < 9 else ''}）{_pct(bands[name][1], bands[name][0])}（{bands[name][0]} 球）"
                           for lo, hi, name in HIT_BANDS if bands[name][0]))
    col = defaultdict(lambda: [0, 0, 0])
    for r, f, y in data:
        c = col['縮框' if f[3] else '放框']
        c[0] += 1
        c[1] += y
        c[2] += r.get('hit') in ('2B', '3B', 'HR')
    out.append('放框 vs 縮框 → 安打：' + '、'.join(f"{k} {_pct(v[1], v[0])}（{v[0]} 球，長打 {v[2]}）" for k, v in col.items()))
    tm = defaultdict(lambda: [0, 0])
    for r, f, y in data:
        dt = key_dt(r)
        if dt is not None:
            t = tm[_timing(dt)]
            t[0] += 1
            t[1] += y
    if sum(v[0] for v in tm.values()) >= 20:
        out.append('按的時機 → 打到之後安打：' + '、'.join(f"{TIMING_TXT[k]} {_pct(tm[k][1], tm[k][0])}（{tm[k][0]} 球）"
                                               for k, _, _ in TIMING if tm[k][0] >= MIN_GROUP)
                   + '（時機主要影響打不打得到；打到之後安打靠的是打在框的哪裡）')
    ex = hit_exam(rows)
    if ex.get('n'):
        out.append(f"模型（球離框中心＋縮框 → 安打）照時間考 {ex['n']} 球：誤差 {ex['brier']:.3f}（只用平均 {ex['base_brier']:.3f}）、"
                   f"AUC {ex['auc']:.2f}；" + '、'.join(f"模型說 {100 * lo:.0f}～{min(100, 100 * hi):.0f}% 的 {n} 球實際 {100 * act:.0f}%（模型平均 {100 * pm:.0f}%）"
                                                     for lo, hi, n, pm, act in ex['calib']))
        cdata = swing_rows(rows)
        if len(cdata) >= 200:
            cm = ContactModel().fit([f for _, f, _ in cdata], [y for _, _, y in cdata])
            hm = ContactModel(l2=2.0).fit([f for _, f, _ in data], [y for _, _, y in data])
            fouls = sum(1 for r in mine if r.get('outcome') == 'foul')
            fair_share = 1 - fouls / max(1, fouls + len(data))
            dists = (0.3, 0.6, 0.9, 1.2)
            parts = []
            for mg in (0.5, 2.0):
                v = [float(cm.p([[d, 0.0, max(0.0, d - 1.0), mg, 0.0]])[0]) * fair_share
                     * float(hm.p([[d, 0.0, max(0.0, d - 1.0), 0.0]])[0]) for d in dists]
                parts.append(f"最後轉 {mg} 格 " + '／'.join(f'{100 * x:.0f}%' for x in v))
            out.append('揮一次會安打（打到 × 界內 × 安打，放框；球離框中心 ' + '／'.join(str(d) for d in dists) + '）：' + '｜'.join(parts))
    else:
        out.append(f"模型：資料還不夠（{ex.get('have', 0)} 球，要 150 球以上）")
    try:
        import movement
        if not any(r.get('pitch_guess') for r in rows):
            movement.guess_types(rows)
    except Exception:
        pass
    pt = defaultdict(lambda: [0, 0])
    for r, f, y in data:
        p = r.get('pitch') or r.get('pitch_guess') or ''
        if p:
            pt[p][0] += 1
            pt[p][1] += y
    top = sorted(((p, v) for p, v in pt.items() if v[0] >= 8), key=lambda x: -x[1][0])[:8]
    if top:
        out.append('打出去的球種（照路線猜的）→ 安打：' + '、'.join(f"{p} {_pct(v[1], v[0])}（{v[0]} 球）" for p, v in top))
    return out


def hit_game_line(rows):
    """賽後摘要一行（v2.0.78）：這次你打出去的結果（幾壘安打、出局、界外）＋打在框的哪裡 → 安打"""
    import guess
    import outcome
    mine = [r for r in rows if r.get('result') == 'CONTACT' and r.get('pitcher_side') in ('opp', '')
            and (guess.mybox(r) or (None, ''))[1] == 'pre']
    if not mine:
        return ''
    c = Counter(r.get('outcome') for r in mine)
    hk = Counter(r.get('hit') for r in mine if r.get('outcome') == 'safe' and r.get('hit'))
    unk = c['safe'] - sum(hk.values())
    out = f"你打出去 {len(mine)} 球：出局 {c['out']}、界外 {c['foul']}、安打 {c['safe']}（{outcome.hit_text(hk, unk)}）"
    bands = defaultdict(lambda: [0, 0])
    for r, f, y in hit_rows(mine):
        b = bands[_hit_band(max(f[0], f[1]))]
        b[0] += 1
        b[1] += y
    if bands:
        out += '｜打在框的哪裡 → 安打：' + '、'.join(f"{name} {bands[name][1]}/{bands[name][0]}" for _, _, name in HIT_BANDS if bands[name][0])
    return out


def simulate_box(rows, family=None, min_hist=8):
    """模擬器：照時間一球一球，用之前的資料學打到的機率、用這張卡（＋同選手的卡）在這個球數群以前的好球帶內的球，
    算九格各能打到多少 → 最好的一格；跟現在的建議框、你實際放的格子比（都用模型估：這一球如果框在那、揮了，打到的機率）。
    回傳 {'n', 'sim', 'prog', 'you', 'same_as_prog'}"""
    import guess
    import predict
    import report
    family = family or {}
    sr, _ = safe_rates(rows)
    val = lambda box: sr[cell_class(guess.GRID.index(min(guess.GRID, key=lambda g: abs(g - box[0]))),
                                    guess.GRID.index(min(guess.GRID, key=lambda g: abs(g - box[1]))))]
    sug = guess.Suggester()
    hist = defaultdict(list)          # (卡, 球數群) → [(u, v)]（左打翻成右打）
    data = []
    model = None
    seen = 0
    res = Counter()
    for r in rows:
        k = predict._card(r)
        g = predict.group(r.get('balls'), r.get('strikes'))
        p = guess._uv(r)
        hand = guess._hand(r)
        m = guess.mybox(r)
        mine = m and m[1] == 'pre' and r.get('pitcher_side') in ('opp', '')
        if mine and p is not None and report.outside(r) is False and k and model is not None:
            cards = [k] + list(family.get(k, ()))
            past = [x for c in cards for x in hist.get((c, g), ())]
            if len(past) >= min_hist:
                fl = (lambda u: 1 - u) if hand == 'L' else (lambda u: u)
                pts = [(fl(u), v) for u, v in past]
                best, best_v = None, -1
                vals = {}
                for bu in guess.GRID:
                    for bv in guess.GRID:
                        F = [[abs(u - bu) / (guess.BOX_W / 2), abs(v - bv) / (guess.BOX_H / 2), 0, 0, 0] for u, v in pts]
                        for f in F:
                            f[2] = max(0.0, max(f[0], f[1]) - 1.0)
                        vals[(bu, bv)] = float(np.mean(model.p(F))) * val((bu, bv))   # 打到 × 打到之後上壘
                        if vals[(bu, bv)] > best_v:
                            best, best_v = (bu, bv), vals[(bu, bv)]
                s = sug.suggest(cards, r.get('balls'), r.get('strikes'), hand)
                prog = (s['u'], s['v']) if s else None
                sim_box = (fl(best[0]), best[1])
                f_this = lambda box: feat(r, box, mag=0.0)
                for name, box in (('sim', sim_box), ('prog', prog), ('you', m[0])):
                    if box is not None:
                        x = f_this(box)
                        if x is not None:
                            res[name] += float(model.p([x])[0]) * val(box)
                res['pick_' + cell_class(guess.GRID.index(sim_box[0]), guess.GRID.index(sim_box[1]))] += 1
                res['n'] += 1
                res['same_as_prog'] += prog is not None and abs(prog[0] - sim_box[0]) < 1e-6 and abs(prog[1] - sim_box[1]) < 1e-6
        # 學：這一球之後才加進去
        if k and p is not None and report.outside(r) is False:
            u = 1 - p[0] if hand == 'L' else p[0]
            hist[(k, g)].append((u, p[1]))
        sug.add(r)
        if mine:
            sw = None
            try:
                import batbox
                sw = batbox.swing_of(r)
            except Exception:
                pass
            if sw == '1':
                x = feat(r, m[0])
                if x is not None:
                    data.append((x, 1 if r.get('result') == 'CONTACT' else 0))
                    seen += 1
                    if len(data) >= 150 and (model is None or seen >= 50):
                        model = ContactModel().fit([d[0] for d in data], [d[1] for d in data])
                        seen = 0
    return res


def key_lines(rows):
    """你按的揮棒鍵（2.0.45 起）：每個球種、快慢早／晚幾秒、打到幾 %；揮棒偵測對不對（有按鍵＝有揮）"""
    import batbox
    ks = [r for r in rows if r.get('key_swing')]
    if not ks:
        return ['你按的鍵：還沒有紀錄（收集器 2.0.45 起，你打擊時按的 A／S／D 才會記）']
    out = []
    dts = [(r, key_dt(r)) for r in ks]
    dts = [(r, d) for r, d in dts if d is not None]
    if dts:
        by = defaultdict(list)
        for r, d in dts:
            by[r.get('pitch') or '打出去的（沒有球種）'].append((d, r.get('result') == 'CONTACT'))
        parts = []
        for p, v in sorted(by.items(), key=lambda x: -len(x[1]))[:8]:
            if len(v) >= 3:
                md = st.median(x[0] for x in v)
                parts.append(f"{p} {'早' if md < 0 else '晚'} {abs(md):.2f} 秒（{len(v)} 次）")
        hit = [d for r, d in dts if r.get('result') == 'CONTACT']
        miss = [d for r, d in dts if r.get('result') != 'CONTACT']
        out.append(f"你按揮棒鍵的時機（跟藍圈到達落點比，中位數）：打到的 {st.median(hit):+.2f} 秒（{len(hit)} 次）、沒打到的 "
                   f"{st.median(miss):+.2f} 秒（{len(miss)} 次）" if hit and miss else f"你按揮棒鍵的時機：{len(dts)} 次")
        if parts:
            out.append('每個球種：' + '、'.join(parts))
    c = Counter(r['key_swing'] for r in ks)
    out.append('揮哪一種：' + '、'.join(f'{k} {v} 次' for k, v in sorted(c.items())))
    # 只比有記到按鍵的場次（v2.0.59）：以前的直播、2.0.45 以前、沒有系統管理員權限的場次 key_n 也是空白，
    # 混進來會變成「偵測說有揮、你沒按」（12/13 每晚報告 372 球裡 99 球，多半是這種）
    keyed = {r.get('game') for r in rows if r.get('key_swing') or r.get('key_pitch')}
    agree = Counter()
    for r in rows:
        if r.get('result') not in ('STRIKE', 'BALL') or r.get('mybox_col') in (None, '') or r.get('game') not in keyed:
            continue
        sw = batbox.swing_of(r)
        if sw in ('1', '0') and 'key_n' in r:
            agree[(sw, bool(r.get('key_swing')))] += 1
    if agree:
        ok = agree[('1', True)] + agree[('0', False)]
        out.append(f"揮棒偵測 vs 你的按鍵：{ok}/{sum(agree.values())} 一樣（偵測說有揮、你沒按 {agree[('1', False)]}；"
                   f"偵測說沒揮、你有按 {agree[('0', True)]}）")
    return out


def box_dist(r):
    """球（落點）離你出手前的框中心多遠：左右、上下各除以半個框取大的（框邊＝1）；不知道回傳 None。
    被打出去的球是打到那一刻藍圈的位置（比本壘前面一點、偏上），只當參考"""
    import guess
    m = guess.mybox(r)
    z = _uv(r)
    if not m or m[1] != 'pre' or z is None:
        return None
    w, h = _f(r.get('mybox_w')) or guess.BOX_W, _f(r.get('mybox_h')) or guess.BOX_H
    return max(abs(z[0] - m[0][0]) / (w / 2), abs(z[1] - m[0][1]) / (h / 2))


def bat_rows(rows):
    """有記到按鍵的場次，你打擊、出手前看得到你的框的球 → [{'r', 'd' 離框多遠, 'iz' 好球帶內, 'sw' 有揮, 'two' 兩好球}]
    （有按揮棒鍵或打出去＝有揮；沒記到按鍵的場次不算——分不出沒揮還是沒記到）"""
    import guess
    keyed = {r.get('game') for r in rows if r.get('key_swing') or r.get('key_pitch')}
    out = []
    for r in rows:
        if r.get('game') not in keyed or r.get('result') not in ('STRIKE', 'BALL', 'CONTACT') \
                or r.get('pitcher_side') not in ('opp', ''):
            continue
        m = guess.mybox(r)
        if not m or m[1] != 'pre':
            continue
        d, iz = box_dist(r), _in_zone(r)
        if d is None or iz is None:
            continue
        out.append({'r': r, 'd': d, 'iz': iz, 'sw': bool(r.get('key_swing')) or r.get('result') == 'CONTACT',
                    'two': (_f(r.get('strikes')) or 0) >= 2})
    return out


def key_dt(r):
    """這一球你按鍵比球到落點早幾秒（負的＝早）；沒按、算不出來、還是舊算法的到達時間（v2.0.87 以前，比賽當下常晚記）→ None"""
    import movement
    if r.get('mv_ver') != movement.MV_VER:
        return None
    d = _f(r.get('key_dt'))
    return None if d is None or math.isnan(d) else d


def _timing(dt):
    return next((k for k, lo, hi in TIMING if lo <= dt < hi), '太晚')


def swing_timing_lines(rows):
    """v2.0.75（P6-3）：什麼時候揮——有記到按鍵、球往框來（離框中心 < NEAR_BOX）的揮棒，按鍵比球到早幾秒 vs 打到幾 %；
    沒打到的分成：框放錯（球離框 ≥ FAR_BOX）、太早、太晚、時機對也沒打到"""
    ks = [(x, key_dt(x['r'])) for x in bat_rows(rows) if x['r'].get('key_swing')]
    ks = [(x, dt) for x, dt in ks if dt is not None]
    if len(ks) < 30:
        return []
    near = [(x, dt) for x, dt in ks if x['d'] < NEAR_BOX]
    g = defaultdict(lambda: [0, 0, 0])
    for x, dt in near:
        c = g[_timing(dt)]
        c[0] += 1
        c[1] += x['r'].get('result') == 'CONTACT'
        c[2] += x['r'].get('outcome') == 'safe'
    parts = [f"{TIMING_TXT[k]} 打到 {100 * g[k][1] / g[k][0]:.0f}%（{g[k][0]} 次，上壘 {100 * g[k][2] / g[k][0]:.0f}%）"
             for k, _, _ in TIMING if g[k][0] >= MIN_GROUP]
    out = []
    if parts:
        best = max((k for k, _, _ in TIMING if g[k][0] >= MIN_GROUP), key=lambda k: g[k][1] / g[k][0])
        left = sum(1 for r in rows if r.get('key_swing') and r.get('result') == 'CONTACT' and _uv(r) is None)
        out.append(f"什麼時候揮（球往你的框來、有記到按鍵 {len(near)} 次；跟球到落點比）：" + '、'.join(parts)
                   + f" → 最好{TIMING_TXT[best]}按" + (f"（打出去、落點不可靠的 {left} 次不算）" if left else ''))
    miss = [(x, dt) for x, dt in ks if x['r'].get('result') != 'CONTACT']
    if miss:
        c = Counter('框放錯' if x['d'] >= FAR_BOX else {'早': '太早', '太晚': '太晚'}.get(_timing(dt), '時機對') for x, dt in miss)
        out.append(f"你揮了沒打到的 {len(miss)} 次：球離你的框很遠（框放錯）{c['框放錯']}、太早 {c['太早']}、太晚 {c['太晚']}、"
                   f"時機對也沒打到 {c['時機對']}")
    return out


def swing_decision_lines(rows):
    """v2.0.75（P6-3）：揮不揮——球離你的框很遠（≥ FAR_BOX，框放錯）時，揮了／沒揮的結果，兩好球前後、好球帶內外分開"""
    xs = [x for x in bat_rows(rows) if x['d'] >= FAR_BOX]
    if len(xs) < 30:
        return []

    def grp(two, iz, sw):
        return [x for x in xs if x['two'] == two and x['iz'] == iz and x['sw'] == sw]

    def pct(a, b):
        return f"{100 * a / b:.0f}%" if b else '–'
    out = []
    so0, tk0, si0 = grp(False, False, True), grp(False, False, False), grp(False, True, True)
    if len(so0) >= MIN_GROUP and len(tk0) >= MIN_GROUP:
        t = (f"兩好球前、球離你的框很遠（框放錯）：好球帶外揮了 {len(so0)} 次打到 {sum(x['r'].get('result') == 'CONTACT' for x in so0)} 次、"
             f"沒揮的 {len(tk0)} 次 {pct(sum(x['r'].get('result') == 'BALL' for x in tk0), len(tk0))} 是壞球")
        if len(si0) >= MIN_GROUP:
            t += (f"；好球帶內揮了 {len(si0)} 次打到 {sum(x['r'].get('result') == 'CONTACT' for x in si0)} 次"
                  f"（上壘 {sum(x['r'].get('outcome') == 'safe' for x in si0)}；沒揮也是好球，差不多）")
        out.append(t + ' → 框放錯時好球帶外的別揮')
    so2, tk2 = grp(True, False, True), grp(True, False, False)
    si2, ti2 = grp(True, True, True), grp(True, True, False)
    p2 = []
    if len(so2) >= MIN_GROUP and len(tk2) >= MIN_GROUP:
        p2.append(f"好球帶外揮了 {len(so2)} 次三振 {sum(x['r'].get('outcome') == 'strikeout' for x in so2)}、沒揮的 {len(tk2)} 次 "
                  f"{pct(sum(x['r'].get('result') == 'BALL' for x in tk2), len(tk2))} 是壞球")
    if len(si2) >= MIN_GROUP:
        p2.append(f"好球帶內揮了 {len(si2)} 次打到 {pct(sum(x['r'].get('result') == 'CONTACT' for x in si2), len(si2))}"
                  f"（上壘 {pct(sum(x['r'].get('outcome') == 'safe' for x in si2), len(si2))}）"
                  + (f"、沒揮的 {len(ti2)} 次三振 {sum(x['r'].get('outcome') == 'strikeout' for x in ti2)}" if ti2 else ''))
    if p2:
        out.append('兩好球、球離你的框很遠：' + '；'.join(p2) + ' → 兩好球好球帶內要揮（不揮就三振）、好球帶外別追')
    return out


def late_pitch_lines(rows):
    """v2.0.77（使用者 12/19：強的投手只能提早揮，又被吊到）：你常太早按的球種（movement.Timing）＋這些球早按／沒早按打到幾次"""
    import movement
    if not any(r.get('pitch_guess') for r in rows):
        try:
            movement.guess_types(rows)       # 被打出去的球（沒有字卡）用路線猜球種
        except Exception:
            pass
    tm = movement.Timing(rows)
    flagged = [(p, tm.tip(p)) for p in tm.dt]
    flagged = sorted([(p, t) for p, t in flagged if t and t['k'] == 'early'], key=lambda x: -x[1]['early'])
    if not flagged:
        return []
    names = {p for p, _ in flagged}
    e = [0, 0]
    n = [0, 0]
    for r in rows:
        p = r.get('pitch') or r.get('pitch_guess') or ''
        d = key_dt(r)
        if p not in names or d is None or not r.get('key_swing') or r.get('pitcher_side') not in ('opp', ''):
            continue
        c = e if d < movement.Timing.EARLY_DT else n
        c[0] += 1
        c[1] += r.get('result') == 'CONTACT'
    out = [f'你常太早按的球種（比球到早 {-movement.Timing.EARLY_DT:.2f} 秒以上的佔 {100 * movement.Timing.EARLY_SHARE:.0f}% 以上）：'
           + '、'.join(f"{p}（{t['n']} 次裡 {t['early']} 次" + (f"，比四縫線晚到 {t['late']:.2f} 秒" if t.get('late') else '') + '）'
                      for p, t in flagged[:6])
           + f"；這些球早按 {e[0]} 次打到 {e[1]} 次、沒早按 {n[0]} 次打到 {n[1]} 次 → 手機「下一球」寫「晚點按」時晚一點按"]
    return out


# ---------------------------------------------------------------- 連續對不到球（v2.0.85，工作單 #20）
MISS_MIN = 20           # 這場兩好球前（看得到框）至少幾球才說運氣還是不對盤
MISS_BASE_MIN = 100     # 以前的球不夠這麼多：平常對到幾成用 MISS_P
MISS_P = 0.27           # 12/23 34 場：兩好球前框對到球 27%（打到球也算對到）
MISS_SAME = 0.05        # 跟平常差不到 5 個百分點＝差不多
MISS_LUCK = 0.05        # 純運氣也有這麼大的機會這麼低 → 算運氣範圍內
MISS_FOE = 0.01         # 同一個對手 2 場以上合起來低到這樣才說「可能不對盤」


def miss_events(rows):
    """每一場照時間 feed（guess.Streak）→ [一球一筆]，只有你打擊、出手前看得到框的球"""
    import guess
    by = defaultdict(list)
    for r in rows:
        by[(r.get('source'), r.get('game') or f"live{r.get('game_no') or 1}")].append(r)
    out = []
    for (_, g), rs in by.items():
        s = guess.Streak()
        for r in sorted(rs, key=lambda r: _f(r.get('unix_time')) or 0.0):
            e = s.feed(r, game=g)
            if e:
                out.append(e)
    return out


def _low(k, n, p):
    """每球對到的機會是 p，n 球只對到 k 球以下的機率（二項分布）"""
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def _rate(xs):
    xs = [bool(x) for x in xs if x is not None]
    return sum(xs), len(xs)


def miss_lines(rows):
    """學習報告：平常 vs 連續 4 球以上沒對到時——追好球帶外、揮了打到、下一球對到（看手機的提醒有沒有用）"""
    import guess
    ev = miss_events(rows)
    if len(ev) < 50:
        return []
    out = []
    for name, sel in (('平常', [e for e in ev if e['before'] < guess.STREAK_N]),
                      (f'連續 {guess.STREAK_N} 球以上沒對到', [e for e in ev if e['before'] >= guess.STREAK_N])):
        a = _rate(e['chase'] for e in sel if e['out'] and not e['two'])
        a2 = _rate(e['chase'] for e in sel if e['out'] and e['two'])
        b = _rate(e['contact'] for e in sel if e['swing'])
        c = _rate(e['hit'] for e in sel if not e['two'])
        out.append(f"{name}：追好球帶外 兩好球前 {_pct(*a)}（{a[0]}/{a[1]}）、兩好球 {_pct(*a2)}（{a2[0]}/{a2[1]}）、揮了打到 {_pct(*b)}（{b[0]}/{b[1]}）、"
                   f"兩好球前框對到球 {_pct(*c)}（{c[0]}/{c[1]}）")
    return ['你連續對不到球的時候（只算你打擊、出手前看得到框）：' + '｜'.join(out)]


def miss_game_lines(rows, only):
    """賽後摘要：only 這幾場，每場一行——框對到球幾成、是不是運氣範圍內、連續沒對到時追了幾球。
    「可能不對盤」要同一個對手遇過 2 場以上、合起來還是低到不像運氣才說；不然只說看不出來"""
    import guess
    ev = miss_events(rows)
    by = defaultdict(list)
    for e in ev:
        by[e['game']].append(e)
    foe = defaultdict(lambda: defaultdict(list))          # 對手 → 場次 → 對到沒有
    for e in ev:
        u = e['r'].get('pitcher_u') or e['r'].get('pitcher_player')
        if u and not e['two']:
            foe[u][e['game']].append(e['hit'])
    out = []
    for g in [g for g in by if g in only]:
        es = by[g]
        k, n = _rate(e['hit'] for e in es if not e['two'])
        if not n:
            continue
        rest = _rate(e['hit'] for h, xs in by.items() if h != g for e in xs if not e['two'])
        p = rest[0] / rest[1] if rest[1] >= MISS_BASE_MIN else MISS_P
        t = f"框對到球（兩好球前）{k}/{n}＝{_pct(k, n)}，平常 {100 * p:.0f}%"
        if n < MISS_MIN:
            t += '：球數少，還看不出來'
        elif k / n >= p - MISS_SAME:
            t += '：跟平常差不多' if k / n < p + MISS_SAME else '：比平常好'
        elif _low(k, n, p) >= MISS_LUCK:
            t += '：比平常低，但多半是運氣'
        else:
            bad = 0
            for u, gs in foe.items():
                if g in gs and len(gs) >= 2:
                    xs = [x for v in gs.values() for x in v]
                    if len(xs) >= 2 * MISS_MIN and _low(sum(xs), len(xs), p) < MISS_FOE:
                        bad += 1
            t += (f"：可能不對盤（{bad} 個對手遇過 2 場以上都對不到，看下面他的配球習慣）" if bad else
                  '：低到不太像運氣，但同一個對手的球還不夠，不能說是不對盤')
        ch = [e for e in es if e['chase']]
        hot = [e for e in ch if e['before'] >= guess.STREAK_N]
        if ch:
            t += f"｜追了 {len(ch)} 球好球帶外" + (f"，{len(hot)} 球是在連續 {guess.STREAK_N} 球以上沒對到之後" if hot else '')
        out.append(t)
    return out


def _rank_corr(x, y):
    if len(x) < 5:
        return float('nan')
    rx, ry = np.argsort(np.argsort(x)), np.argsort(np.argsort(y))
    return float(np.corrcoef(rx, ry)[0, 1])


def _groups(rows):
    """同一張卡同一個球種（predict._card＋球種）→ 球速中位數、轉彎（格）中位數（各 ≥5 球）"""
    import predict
    sp, mg = defaultdict(list), defaultdict(list)
    for r in rows:
        if not r.get('pitch'):
            continue
        k = (predict._card(r), r['pitch'])
        s_ = _f(r.get('speed'))
        if s_ and s_ >= 100:
            sp[k].append(s_)
        b = _mag(r)
        if b is not None:
            mg[k].append(b)
    return ({k: st.median(v) for k, v in sp.items() if len(v) >= 5},
            {k: st.median(v) for k, v in mg.items() if len(v) >= 5})


def _effect(rs, val, groups, hi, lo):
    """rs 每一球的 val(r)（集氣幾成、按住幾秒）→ 同一張卡同一個球種裡比自己（不同球種本來就快慢、轉多少不一樣，混在一起比會被蓋掉）：
    c_s／n_s：val 跟「比這張卡這個球種平常快幾 km/h」的相關（兩邊都先減掉這一組的中位數）；
    c_b／n_b：val 跟「轉彎是這張卡這個球種平常的幾倍」的相關（只算平常轉半格以上的）；
    d_s／g_s：val ≥hi 比 <lo 平均快幾 km/h（每組兩邊各 ≥3 球，用少的那邊當權重）；r_b／g_b：轉彎是幾倍"""
    import predict
    smed, mmed = groups
    gv = defaultdict(list)
    for r in rs:
        v = val(r)
        if v is not None and r.get('pitch'):
            gv[(predict._card(r), r['pitch'])].append(v)
    vmed = {k: st.median(v) for k, v in gv.items()}
    xs, ys, xb, yb = [], [], [], []
    by = defaultdict(lambda: ([], [], [], []))
    for r in rs:
        v = val(r)
        if v is None or not r.get('pitch'):
            continue
        k = (predict._card(r), r['pitch'])
        s_ = _f(r.get('speed'))
        if s_ and s_ >= 100 and k in smed:
            d = s_ - smed[k]
            xs.append(v - vmed[k])
            ys.append(d)
            if v >= hi:
                by[k][0].append(d)
            elif v < lo:
                by[k][1].append(d)
        b = _mag(r)
        if b is not None and mmed.get(k, 0) >= 0.5:
            q = b / mmed[k]
            xb.append(v - vmed[k])
            yb.append(q)
            if v >= hi:
                by[k][2].append(q)
            elif v < lo:
                by[k][3].append(q)
    sd = [(st.mean(h) - st.mean(l_), min(len(h), len(l_))) for h, l_, _, _ in by.values() if len(h) >= 3 and len(l_) >= 3]
    br = [(math.log(max(st.median(h), 0.05) / max(st.median(l_), 0.05)), min(len(h), len(l_)))
          for _, _, h, l_ in by.values() if len(h) >= 3 and len(l_) >= 3]
    out = {'n_s': len(xs), 'c_s': _rank_corr(xs, ys), 'n_b': len(xb), 'c_b': _rank_corr(xb, yb), 'g_s': len(sd), 'g_b': len(br)}
    if sd:
        out['d_s'] = sum(d * w for d, w in sd) / sum(w for _, w in sd)
    if br:
        out['r_b'] = math.exp(sum(d * w for d, w in br) / sum(w for _, w in br))
    return out


def _effect_text(e, hi_name, lo_name):
    parts = []
    if e['n_s'] >= 5:
        parts.append(f"跟球速相關 {e['c_s']:+.2f}（{e['n_s']} 球）")
    if e['n_b'] >= 5:
        parts.append(f"跟轉彎相關 {e['c_b']:+.2f}（{e['n_b']} 球，只算平常轉半格以上的）")
    if 'd_s' in e:
        parts.append(f"{hi_name}比{lo_name}快 {e['d_s']:+.1f} km/h（{e['g_s']} 組）")
    if 'r_b' in e:
        parts.append(f"轉彎 {e['r_b']:.2f} 倍（{e['g_b']} 組）")
    return ('同一張卡同一個球種比自己：' + '、'.join(parts)) if parts else ''


def pitch_key_lines(rows):
    """你投球（2.0.45 起）：按住球種鍵多久（＝集氣）→ 同一張卡同一個球種裡比自己：球速、最後轉多少；哪個鍵是哪個球種"""
    ks = [r for r in rows if r.get('key_pitch') and _f(r.get('key_hold')) is not None]
    if not ks:
        return ['你投球的按鍵：還沒有紀錄（收集器 2.0.45 起，你投球時按的 W／A／S／D／X／C 按住多久才會記）']
    hs = sorted(_f(r['key_hold']) for r in ks)
    q1, q2 = hs[len(hs) // 3], hs[(2 * len(hs)) // 3]
    e = _effect(ks, lambda r: _f(r.get('key_hold')), _groups(rows), q2, q1)
    out = [f"你投球按住球種鍵（集氣）：{len(ks)} 球，按住中位數 {st.median(hs):.2f} 秒"]
    t = _effect_text(e, f'按 {q2:.2f} 秒以上', f' {q1:.2f} 秒以下')
    if t:
        out.append(t)
    mp = defaultdict(Counter)
    for r in ks:
        if r.get('pitch'):
            mp[r['key_pitch']][r['pitch']] += 1
    if mp:
        out.append('鍵對球種（最常的）：' + '、'.join(f"{k}→{c.most_common(1)[0][0]}" for k, c in sorted(mp.items())))
    return out


CHARGE_BINS = ((0.9, 1.01, '9 成以上'), (0.7, 0.9, '7～9 成'), (0.0, 0.7, '不到 7 成'))
COUNT_SPLIT = (('two_before', '兩好球前'), ('two', '兩好球'))


def _two(r):
    """球數：兩好球（'two'）／兩好球前（'two_before'）／不知道（None）"""
    try:
        return 'two' if int(r.get('strikes')) >= 2 else 'two_before'
    except (TypeError, ValueError):
        return None


def _opp(b):
    """對手打擊：這些球裡對手揮了幾球、揮空幾球、打出去幾球、界內幾球、上壘幾球"""
    import batbox
    c = Counter(n=len(b))
    for r in b:
        res = r.get('result')
        if ('1' if res == 'CONTACT' else batbox.swing_of(r)) != '1':
            continue
        c['sw'] += 1
        if res == 'CONTACT':
            c['con'] += 1
            o = r.get('outcome')
            if o in ('out', 'safe'):
                c['fair'] += 1
                c['safe'] += o == 'safe'
        elif res == 'STRIKE':
            c['miss'] += 1
    return c


def _opp_text(nm, c, min_n=10):
    if c['n'] < min_n:
        return ''
    p = f"{nm} {c['n']} 球 對手揮 {100 * c['sw'] / c['n']:.0f}%"
    if c['miss'] + c['con']:
        p += f"、揮了揮空 {100 * c['miss'] / (c['miss'] + c['con']):.0f}%"
    if c['fair'] >= 5:
        p += f"、打出去界內上壘 {100 * c['safe'] / c['fair']:.0f}%"
    return p


def _charge_opp_lines(rs):
    """集氣分三段 → 對手怎麼打：全部一行、照球數調過一行（兩好球前、兩好球各佔的比例當成一樣，
    兩好球時打者本來就比較常揮、揮空，你兩好球時又比較常集滿 → 不調會把球數的影響算成集氣的）、兩好球前／兩好球各一行"""
    bins = [(nm, [r for r in rs if lo <= _f(r['pit_charge']) < up]) for lo, up, nm in CHARGE_BINS]
    out = []
    parts = [t for t in (_opp_text(nm, _opp(b)) for nm, b in bins) if t]
    if parts:
        out.append('對手打擊（全部）：' + '｜'.join(parts))
    # 照球數調過：每一段在兩好球前／兩好球各自的「揮了幾 %」「揮了揮空幾 %」，用全部球（揮了的球）在兩好球前／兩好球的比例加權
    share_n, share_sw = Counter(), Counter()
    for r in rs:
        g = _two(r)
        if g:
            share_n[g] += 1
            c = _opp([r])
            share_sw[g] += c['miss'] + c['con']
    adj = []
    for nm, b in bins:
        sw_rate = miss_rate = 0.0
        ok = True
        for g, _ in COUNT_SPLIT:
            c = _opp([r for r in b if _two(r) == g])
            wn = share_n[g] / max(1, sum(share_n.values()))
            ws = share_sw[g] / max(1, sum(share_sw.values()))
            if (wn and c['n'] < 5) or (ws and c['miss'] + c['con'] < 3):
                ok = False
                break
            sw_rate += wn * (c['sw'] / c['n'] if c['n'] else 0)
            miss_rate += ws * (c['miss'] / (c['miss'] + c['con']) if c['miss'] + c['con'] else 0)
        if ok:
            adj.append(f"{nm} 對手揮 {100 * sw_rate:.0f}%、揮了揮空 {100 * miss_rate:.0f}%")
    if adj:
        out.append('照球數調過（兩好球前、兩好球的比例當成一樣）：' + '｜'.join(adj))
    for g, gname in COUNT_SPLIT:
        parts = [t for t in (_opp_text(nm, _opp([r for r in b if _two(r) == g]), 5) for nm, b in bins) if t]
        if parts:
            out.append(f'{gname}：' + '｜'.join(parts))
    return out


LIGHT, FULL = 0.7, 0.9      # 點放（不到 7 成）、集滿（9 成以上）
SAME_SPOT = 0.25            # 跟上一球差不到 0.25 個好球帶（約四分之三格）＝同點
LIGHT_GAME_SHARE, LIGHT_GAME_MIN = 0.3, 10


def _uv(r):
    """落點（相對好球帶）。被打出去的球沒有字卡、◎，位置是打到那一刻藍圈的位置（loc_source ring）——
    2.0.50 只用字卡／◎ 的位置，被打出去的球全部被拿掉，「被打出去 0%」「揮了揮空 100%」是錯的（v2.0.51 修）"""
    import report
    # v2.0.54 起打出去的球記了藍圈有沒有停在本壘（ring_ok）：停住的才算（reliable_loc）；沒記的舊資料照 2.0.51 都算
    ok = report.reliable_loc(r) or (r.get('result') == 'CONTACT' and r.get('loc_source') == 'ring'
                                    and r.get('ring_ok') in (None, ''))
    z = report.zone_uv(r) if ok else None
    return None if z is None else (z[0], z[1], z[2])


def _in_zone(r):
    z = _uv(r)
    if z is None:
        return None
    u, v, e = z
    return -e <= u <= 1 + e and -e <= v <= 1 + e


def _light_lines(rows, rs):
    """點放看用途（使用者 12/11：點放不是為了讓人揮空）：
    ① 搶好球：猜對方的框不在那裡，點放塞好球帶、對方不揮 → 好球帶內的點放有幾 % 是看著進的好球（跟集滿的比）；
    ② 同點：猜對方在抓你的配球，投一顆跟上一球同一點、比較壞的點放 → 對方心急揮、揮空 → 同點的點放對手揮幾 %、揮空幾 %；
    ③ 放棄比賽／講好隨便打的場次會故意點放 → 列出點放特別多的場次，使用者說是的話標成不算（store.py exclude）"""
    import batbox
    import tabcards
    mine = {id(r) for r in rs}
    zone = {'light': Counter(), 'full': Counter()}
    same = {'light': Counter(), 'full': Counter()}

    def kind(r):
        c = _f(r.get('pit_charge'))
        return 'light' if c < LIGHT else 'full' if c >= FULL else None

    def sw(r):
        return '1' if r.get('result') == 'CONTACT' else batbox.swing_of(r)

    for r in rs:
        k = kind(r)
        if k is None or r.get('result') not in ('STRIKE', 'BALL', 'CONTACT'):
            continue
        if _in_zone(r):
            z = zone[k]
            z['n'] += 1
            s_ = sw(r)
            if r.get('result') == 'STRIKE' and s_ == '0':
                z['look'] += 1
            elif r.get('result') == 'CONTACT':
                z['con'] += 1
                z['safe'] += r.get('outcome') == 'safe'
    for pa in tabcards.pa_groups(rows):
        for a, b in zip(pa, pa[1:]):
            if id(b) not in mine:
                continue
            k = kind(b)
            ua, ub = _uv(a), _uv(b)
            if k is None or ua is None or ub is None or max(abs(ua[0] - ub[0]), abs(ua[1] - ub[1])) > SAME_SPOT:
                continue
            c = same[k]
            c['n'] += 1
            s_ = sw(b)
            if s_ == '1':
                c['sw'] += 1
                c['miss'] += b.get('result') == 'STRIKE'
            if _in_zone(b) is False:
                c['out'] += 1
    out = []
    zt = []
    for k, nm in (('light', '點放'), ('full', '集 9 成以上')):
        z = zone[k]
        if z['n'] >= 5:
            zt.append(f"{nm} {z['n']} 球 看著進的好球 {100 * z['look'] / z['n']:.0f}%、被打出去 {100 * z['con'] / z['n']:.0f}%"
                      f"（上壘 {z['safe']} 球）")
    if zt:
        out.append('搶好球（好球帶內的球）：' + '｜'.join(zt))
    st_ = []
    for k, nm in (('light', '點放'), ('full', '集 9 成以上')):
        c = same[k]
        if c['n'] >= 5:
            t = f"{nm} {c['n']} 球（好球帶外 {100 * c['out'] / c['n']:.0f}%）對手揮 {100 * c['sw'] / c['n']:.0f}%"
            if c['sw']:
                t += f"、揮了揮空 {100 * c['miss'] / c['sw']:.0f}%"
            st_.append(t)
    if st_:
        out.append('同點（跟上一球差不到四分之三格）：' + '｜'.join(st_))
    per = defaultdict(Counter)
    for r in rs:
        per[r.get('game') or ''][kind(r) == 'light'] += 1
    many = [(g, c[True], c[True] + c[False]) for g, c in per.items()
            if c[True] >= LIGHT_GAME_MIN and c[True] / (c[True] + c[False]) >= LIGHT_GAME_SHARE]
    if many:
        out.append('點放特別多的場次（放棄比賽或講好隨便打的話，跟 Claude 說，可以標成不算）：'
                   + '、'.join(f'{g} {a}/{n} 球' for g, a, n in sorted(many)))
    return out


def charge_lines(rows):
    """你們這隊投球（2.0.46 起；直播用 tools/dev/add_charge.py 補）：畫面上的集氣條集到幾成 →
    同一張卡同一個球種裡比自己：球速、最後轉多少；對手揮了幾 %、揮了揮空幾 %、打出去上壘幾 %（outcome 要先標好）"""
    cs = [r for r in rows if _f(r.get('pit_charge')) is not None and r.get('pitcher_side') in ('me', 'mate')]
    if not cs:
        return ['集氣條：還沒有紀錄（收集器 2.0.46 起你們這隊投球時讀；以前的直播用 tools/dev/add_charge.py 補）']
    groups = _groups(rows)
    out = []
    for side, name in (('me', '你'), ('mate', '隊友')):
        rs = [r for r in cs if r['pitcher_side'] == side]
        if not rs:
            continue
        ch = [_f(r['pit_charge']) for r in rs]
        # 直播每格都讀；比賽當下每 0.1～0.2 秒讀一次、條每 0.1 秒長約一成 → 讀到的比放開那一刻少最多一兩成，不說「集滿」
        hi = sum(1 for c_ in ch if c_ >= 0.9)
        out.append(f"{name}投球的集氣條：{len(rs)} 球，集到的中位數 {100 * st.median(ch):.0f}%、9 成以上 {100 * hi / len(rs):.0f}%"
                   + ('（你的畫面上多半看不到隊友的條，這些可能是誰投的記錯，先不看）' if side == 'mate' else ''))
        if side == 'mate':
            continue
        t = _effect_text(_effect(rs, lambda r: _f(r.get('pit_charge')), groups, 0.9, 0.7), '集 9 成以上', '不到 7 成')
        if t:
            out.append('  ' + t)
        out += ['  ' + x for x in _charge_opp_lines(rs)]
        out += ['  ' + x for x in _light_lines(rows, rs)]
    return out


def report(rows, family=None, model_line=''):
    """每晚的學習報告（markdown 的每一行）"""
    import outcome
    import predict
    rows = predict.sort_rows(rows)
    by_game = defaultdict(list)
    for r in rows:
        by_game[r.get('game')].append(r)
    for rs in by_game.values():
        rs.sort(key=lambda r: int(_f(r.get('idx')) or 0))
        outcome.label(rs)
    lines = ['# BBO 每晚學習報告', '']
    lines.append(f"資料：{len(by_game)} 場、{len(rows)} 球；有整條藍圈路線 {sum(1 for r in rows if r.get('mv_bu'))} 球；"
                 f"有你的按鍵 {sum(1 for r in rows if r.get('key_swing'))} 球")
    if model_line:
        lines.append(model_line)
    lines.append('')
    lines.append('## 1. 結果（從下一球推的）')
    import guess
    mine = lambda r: (guess.mybox(r) or (None, ''))[1] in ('pre', 'contact') and r.get('pitcher_side') in ('opp', '')
    lines.append('- 你打擊：' + (outcome.summary(rows, mine) or '還沒有'))
    lines.append('- 全部：' + (outcome.summary(rows) or '還沒有'))
    lines.append('')
    lines.append('## 2. 打到的機率（模擬器用的模型）')
    ex = contact_exam(rows)
    if ex.get('n'):
        lines.append(f"- 照時間考 {ex['n']} 次揮棒：模型的誤差（Brier）{ex['brier']:.3f}，只用平均打到率 {ex['base_brier']:.3f}"
                     f"（越小越準）；分得出打到／沒打到的程度 AUC {ex['auc']:.2f}（0.5＝亂猜）")
        data = swing_rows(rows)
        m = ContactModel().fit([f for _, f, _ in data], [y for _, _, y in data])
        dists, tab = curve(m)
        lines.append('- 學到的：球離框中心（取左右、上下大的那邊，框邊＝1）' + '／'.join(f'{d}' for d in dists) + ' → 打到的機率')
        for mg, v in tab.items():
            lines.append(f"  - 最後轉 {mg} 格：" + '／'.join(f'{100 * x:.0f}%' for x in v))
    else:
        lines.append('- 你出手前看得到框、有揮的球還不夠（要 200 次以上）')
    lines.append('')
    lines.append('## 3. 模擬器：框放哪一格（好球帶內的球；模型估的「揮一次會上壘」機率＝打到 × 打到後上壘）')
    sr, cnt = safe_rates(rows)
    lines.append('- 打到之後上壘（框放在）：' + '、'.join(f"{name} {100 * sr[k]:.0f}%（{cnt.get(k, 0)} 球）" for k, name in
                                               (('corner', '四個角'), ('edge', '中間那一行／列'), ('center', '正中'))))
    sim = simulate_box(rows, family)
    if sim.get('n'):
        n = sim['n']
        lines.append(f"- 照時間考 {n} 球（你打擊、好球帶內、這張卡這個球數以前 ≥8 球）：模擬器挑的格子 {100 * sim['sim'] / n:.0f}%、"
                     f"現在的建議框 {100 * sim['prog'] / n:.0f}%、你實際放的 {100 * sim['you'] / n:.0f}%；"
                     f"跟現在的建議框同一格 {100 * sim['same_as_prog'] / n:.0f}%；模擬器挑四個角 {sim['pick_corner']}、"
                     f"邊 {sim['pick_edge']}、正中 {sim['pick_center']} 次")
        lines.append('- 注意：這是模型估的，不是真的打出來的；要在比賽當下換上去、看實際打到幾 % 才算數')
    else:
        lines.append('- 資料還不夠')
    try:     # 框的大小 × 打者卡的潛能（v2.0.67，P4-4）
        import tabcards
        pl = tabcards.pot_size_lines(rows, mine=lambda r: (guess.mybox(r) or (None, ''))[1] == 'pre'
                                     and r.get('pitcher_side') in ('opp', ''))
    except Exception:
        pl = []
    try:     # 框的大小 × 打者卡的力量、打擊等級（v2.0.68）
        gl = tabcards.grade_size_lines(rows, mine=lambda r: (guess.mybox(r) or (None, ''))[1] == 'pre'
                                       and r.get('pitcher_side') in ('opp', ''))
    except Exception:
        gl = []
    if gl:
        lines.append('- 你的框 × 打者卡的力量、打擊等級：')
        lines += [('  - ' + x.strip()) for x in gl]
    if pl:
        lines.append('- 你的框（放框的寬）× 打者卡的潛能：')
        lines += [('  - ' + x.strip()) for x in pl]
    lines.append('')
    lines.append('## 4. 你按鍵的時機')
    lines += ['- ' + x for x in key_lines(rows)]
    lines += ['- ' + x for x in swing_timing_lines(rows) + swing_decision_lines(rows)]    # v2.0.75（P6-3）
    try:
        lines += ['- ' + x for x in late_pitch_lines(rows)]          # v2.0.77：常太早按的球種
    except Exception as e:
        lines.append(f'- 常太早按的球種沒算成：{e}')
    try:
        lines += ['- ' + x for x in miss_lines(rows)]                # v2.0.85：連續對不到球的時候有沒有追比較多
    except Exception as e:
        lines.append(f'- 連續對不到球沒算成：{e}')
    lines += ['- ' + x for x in pitch_key_lines(rows)]
    lines += [('  - ' + x.strip()) if x.startswith('  ') else '- ' + x for x in charge_lines(rows)]
    lines.append('')
    lines.append('## 5. 預測考試（每一球只用之前的資料）')
    try:
        exm = predict.exam(rows, family=family)
        lines.append('- 全部紀錄：' + predict.summary(exm))
    except Exception as e:
        lines.append(f'- 沒算成：{e}')
    try:
        import movement
        lines.append('- 出手判斷（只記錄）：' + (movement.exam_line(movement.exam(rows)) or '還沒有'))
        lines += ['- ' + x for x in movement.swing_lines(rows)]
        gq = movement.guess_line(rows)
        if gq:          # 打出去的球用路線猜球種（v2.0.54，只記錄，還沒拿來預測）
            lines.append('- ' + gq)
            hs = movement.hit_share_line(rows)
            if hs:      # v2.0.64（P5-2）：每個球種被打出去的比例
                lines.append('- ' + hs)
        gl = movement.grade_lines(rows)
        if gl:          # TAB 投手卡的球種表（v2.0.52）：同一個球種、卡上的等級不同
            lines.append('- 同一個球種、卡上的等級不同（不同的卡混在一起比）：')
            lines += ['  - ' + x for x in gl]
        wl = movement.pot_weather_lines(rows)
        if wl:          # 投手卡的天氣潛能（v2.0.69：最佳狀態只有投手有）
            lines.append('- 投手卡的天氣潛能（同一張卡同一個球種比自己）：')
            lines += ['  - ' + x for x in wl]
        pl = movement.pot_lines(rows)
        if pl:          # 投手卡的潛能（v2.0.67）
            lines.append('- 投手卡的潛能：同一個球種、同一個等級，有這個潛能的卡 vs 沒有的卡（不同的卡比，只供參考）：')
            lines += ['  - ' + x for x in pl]
    except Exception as e:
        lines.append(f'- 出手判斷沒算成：{e}')
    lines.append('')
    lines.append('## 6. 打出去會不會是安打（v2.0.78）')
    try:
        lines += ['- ' + x for x in hit_lines(rows)]
    except Exception as e:
        lines.append(f'- 沒算成：{e}')
    return lines


def main(argv=None):
    import store
    rows = store.load()
    try:
        import cardfamily
        import paths
        family = cardfamily.load(paths.DB)
    except Exception:
        family = {}
    print('\n'.join(report(rows, family)))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
