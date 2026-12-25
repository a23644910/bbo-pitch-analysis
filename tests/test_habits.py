# -*- coding: utf-8 -*-
"""對手配球習慣（engine/habits.py，v2.0.74）的測試：假的紀錄。
- 上一球怎麼找：同一場、同一個半局、同一個投手、不是 0-0、球數沒有變少；換打席、換投手、換半局都不算
- 常投同一格的人：找得到這個習慣（過門檻、兩場都有）、建議框改成上一球那格、寫出依據
- 左右交替的人：上一球左上 → 建議框到右邊
- 全部對手一起看沒有習慣（每個人不一樣）：不亂調
- 好球帶內：常投好球帶外的人 → 好球帶內 % 往下調
- 照時間考：有習慣的資料，加上習慣比現在的建議框準
- 手機（hud_server）：建議框、好球帶內、對手頁的習慣
GitHub Actions 每次跑（python tests/test_habits.py）。"""
import json
import os
import random
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_habit_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import guess  # noqa: E402
import habits as H  # noqa: E402
import predict  # noqa: E402

ok = True


def check(name, cond, info=''):
    global ok
    print(('  OK  ' if cond else '  ✗   ') + name + (f'（{info}）' if info else ''))
    ok = ok and bool(cond)


# 畫面九格的中心（右打者的白框），落點用 loc_x／loc_y 放
X1, Y1, X2, Y2 = 867, 749, 1033.7, 909


def loc(cell, jit=0.0, rnd=None):
    u, v = (0.2, 0.5, 0.8)[cell[0]], (0.2, 0.5, 0.8)[cell[1]]
    if rnd:
        u, v = u + rnd.uniform(-jit, jit), v + rnd.uniform(-jit, jit)
    return X1 + u * (X2 - X1), Y1 + v * (Y2 - Y1)


T0 = 1797000000.0


def pitch(game, idx, cell, b, s, inn=1, half='上', pl='U0101', card='P0001', res='BALL', swing='0', rnd=None, t=None):
    x, y = loc(cell, 0.05, rnd)
    return {'game': game, 'idx': idx, 'unix_time': T0 + (t if t is not None else idx), 'inning': inn, 'half': half,
            'balls': b, 'strikes': s, 'pitcher_side': 'opp', 'pitcher_player': pl, 'pitcher_u': pl, 'pitcher_id': card,
            'card': card, 'result': res, 'swing': swing, 'loc_x': f'{x:.1f}', 'loc_y': f'{y:.1f}', 'loc_source': 'mark',
            'zone_u': '0.5', 'zone_v': '0.5', 'zone_hand': 'R', 'batter_hand': 'R', 'pitch': 'A球'}


CORNERS = [(0, 0), (2, 0), (0, 2), (2, 2)]


def at_bats(game, pl, card, rule, n_ab, rnd, t0=0, inn0=1):
    """一個投手投 n_ab 個打席，每個打席 4 球（0-0、1-0、1-1、2-1）；rule(上一格, rnd) → 這一格"""
    out, t, idx = [], t0, 1
    counts = [(0, 0), (1, 0), (1, 1), (2, 1)]
    for ab in range(n_ab):
        prev = None
        for k, (b, s) in enumerate(counts):
            cell = rnd.choice(CORNERS) if prev is None else rule(prev, rnd)
            res = 'BALL' if k in (0, 2) else 'STRIKE'
            out.append(pitch(game, idx, cell, b, s, inn=inn0 + ab // 3, pl=pl, card=card, res=res, rnd=rnd, t=t))
            prev, idx, t = cell, idx + 1, t + 1
    return out


rnd = random.Random(3)
same = lambda prev, r: prev if r.random() < 0.7 else r.choice(CORNERS)                       # 常投同一格
flip = lambda prev, r: (2 - prev[0], r.choice((0, 2))) if r.random() < 0.85 else r.choice(CORNERS)   # 左右交替
rand = lambda prev, r: r.choice(CORNERS)                                                       # 亂投

# ---- 上一球怎麼找
hb = H.Habits()
a = pitch('g0', 1, (0, 0), 0, 0)
hb.feed(a)
check('上一球：同一個打席接下一球', hb.ctx(pitch('g0', 2, (0, 0), 1, 0))[0] is a)
check('上一球：0-0（新的打席）不算', hb.ctx(pitch('g0', 2, (0, 0), 0, 0)) is None)
check('上一球：換投手不算', hb.ctx(pitch('g0', 2, (0, 0), 1, 0, pl='U0999')) is None)
check('上一球：換半局不算', hb.ctx(pitch('g0', 2, (0, 0), 1, 0, half='下')) is None)
check('上一球：中間漏了一球（idx 跳過）不算', hb.ctx(pitch('g0', 3, (0, 0), 1, 0)) is None)
b2 = pitch('g0', 2, (2, 0), 1, 0)
hb.feed(b2)
check('上一球：球數變少（漏了新打席的第一球）不算', hb.ctx(pitch('g0', 3, (0, 0), 0, 1)) is None)
A, Z = hb.ctx(pitch('g0', 3, (0, 0), 1, 1))
check('上上一球也記得（來回用）', A is b2 and Z is a)
check('手機：下一球的上一球', hb.ctx_next('g0', 1, '上', 1, 1, ['U0101'])[0] is b2 and
      hb.ctx_next('g0', 1, '上', 0, 0, ['U0101']) is None and hb.ctx_next('g0', 1, '上', 1, 1, ['U0999']) is None)

# ---- 常投同一格的人（兩場）＋亂投的人：一起學
rows = []
for g in ('g1', 'g2'):
    rows += at_bats(g, 'U0101', 'P0001', same, 30, rnd, t0=len(rows) * 10)
    rows += at_bats(g, 'U0102', 'P0002', rand, 30, rnd, t0=len(rows) * 10 + 5)
rows = predict.sort_rows(rows)
res, hab = H.exam(rows)
f1 = hab.found(['U0101'])
top = f1[0] if f1 else {}
check('常投同一格：找得到、過門檻、兩場都有', top.get('key') == 'same' and top.get('sig') and top.get('sure') and top['more'],
      H.describe(top) if top else f1)
check('亂投的人：沒有過門檻的位置習慣', not [h for h in hab.found(['U0102']) if not h['key'].startswith('z:')],
      [H.describe(h) for h in hab.found(['U0102'])])
sug = guess.Suggester(rows)
ctx = (pitch('g3', 1, (2, 2), 0, 0, pl='U0101'), None)
plain = sug.suggest(['P0001'], 1, 0, 'R')
s1 = sug.suggest(['P0001'], 1, 0, 'R', habits=hab, players=['U0101'], ctx=ctx)
check('建議框：上一球右下 → 這球也放右下（寫出依據）', (s1['col'], s1['row']) == (2, 2) and s1.get('why', {}).get('text') == '常投同一格'
      and s1['why']['sure'], f'{plain["name"]} → {s1}')
s2 = sug.suggest(['P0002'], 1, 0, 'R', habits=hab, players=['U0102'], ctx=(pitch('g3', 1, (2, 2), 0, 0, pl='U0102'), None))
check('亂投的人：不寫依據', 'why' not in s2, s2)
check('照時間考：加上習慣比較準', res['all']['hab'] > res['all']['base'] + 20, res['all'])

# ---- 左右交替的人
rows2 = predict.sort_rows(at_bats('g5', 'U0201', 'P0003', flip, 60, random.Random(5)))
_, hab2 = H.exam(rows2)
s3 = guess.Suggester(rows2).suggest(['P0003'], 1, 1, 'R', habits=hab2, players=['U0201'],
                                    ctx=(pitch('g6', 2, (0, 0), 1, 0, pl='U0201'), None))
check('左右交替：上一球左上 → 建議框在右邊', s3['col'] == 2 and s3.get('why', {}).get('text') in ('左右交替', '很少投同一格', '很少同一邊換高低'), s3)
check('左右交替：習慣清單裡有', any(h['key'] == 'lr' and h['more'] for h in hab2.found(['U0201'])),
      [H.describe(h) for h in hab2.found(['U0201'])[:4]])

# ---- 沒看過的人：只用所有對手的倍數（往 1 靠），不寫依據；兩個人習慣相反時所有對手的倍數接近 1
r3 = at_bats('g7', 'U0301', 'P0004', lambda p, r: p if r.random() < 0.5 else r.choice(CORNERS), 40, random.Random(7))
r3 += at_bats('g7', 'U0302', 'P0005', lambda p, r: r.choice([c for c in CORNERS if c != p]), 40, random.Random(8), t0=500)
_, hab3 = H.exam(predict.sort_rows(r3))
d0 = {c: 1 / 9 for c in H.CELLS}
d1, why = hab3.cells(d0, ['U0399'], (pitch('g8', 1, (0, 0), 0, 0, pl='U0399'), None))
check('沒看過的人：幾乎不調、不寫依據', max(abs(d1[c] - d0[c]) for c in H.CELLS) < 0.03 and why is None,
      round(max(abs(d1[c] - d0[c]) for c in H.CELLS), 3))
d2, _ = hab3.cells(d0, ['U0302'], (pitch('g8', 1, (0, 0), 0, 0, pl='U0302'), None))
check('從不投同一格的人：上一球那格變小', d2[(0, 0)] < d0[(0, 0)] / 3, round(d2[(0, 0)], 3))

# ---- 好球帶內：U0401 幾乎都投好球帶外（卡本來一半一半）
zr = []
rz = random.Random(9)
for i in range(120):
    pl = 'U0401' if i % 2 else 'U0402'
    out = rz.random() < (0.9 if pl == 'U0401' else 0.1)
    r = pitch('g9', i + 1, (0, 0), 0, 0, pl=pl, card='P0006', t=i)
    x = X2 + 40 if out else (X1 + X2) / 2
    r['loc_x'] = f'{x:.1f}'
    zr.append(r)
_, hab4 = H.exam(zr)
p_out, w_out = hab4.zone(0.5, ['U0401'], None, 'first')
p_in, _ = hab4.zone(0.5, ['U0402'], None, 'first')
check('好球帶內：常投好球帶外的人往下調、常塞的人往上調', p_out < 0.3 and p_in > 0.7 and w_out and w_out['text'] == '常投好球帶外',
      f'{p_out:.2f} {p_in:.2f} {w_out and H.describe(w_out)}')

# ---- 手機
import paths  # noqa: E402
import pitcherdb as P  # noqa: E402
from bbo_collector import PitchTracker  # noqa: E402
import csv  # noqa: E402
os.makedirs(paths.DB, exist_ok=True)
with open(os.path.join(paths.DB, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    flds = list(PitchTracker.FIELDS)
    for k in ('game', 'unix_time'):
        if k not in flds:
            flds.insert(0, k)
    w = csv.DictWriter(f, fieldnames=flds, extrasaction='ignore')
    w.writeheader()
    w.writerows([dict(r, game='bbo_2026120%s_000000' % r['game'][-1]) for r in rows])    # store.load 只讀 bbo_ 開頭的場次
from hud_server import HudServer  # noqa: E402
live = [dict(pitch('now', 1, (2, 2), 0, 0), game_no=1)]
for r in live:
    r.pop('game')
hud = HudServer(P.PitcherDB(paths.DB), live, port=0)
sb = {'visible': True, 'batting': 'home', 'balls': 1, 'strikes': 0, 'outs': 0, 'inning': 1, 'half': '上'}
hud.update(sb, 'P0001', {'me_side': 'home', 'home': [], 'away': []}, 'U0101', 'R', ['U0101'])
d = json.loads(hud._payload())
B = d.get('box') or {}
check('手機：建議框照習慣（上一球右下 → 右下）、寫依據', (B.get('col'), B.get('row')) == (2, 2) and B.get('why', {}).get('text') == '常投同一格', B)
check('手機：好球帶內 % 有算', d.get('pred') and 0 <= d['pred']['zone_in'] <= 100 and 'zone_base' in d['pred'], d.get('pred'))
o = d['opps'][0]
check('手機：對手頁列他的習慣', o.get('hab') and o['hab'][0]['t'] == '常投同一格' and o['hab'][0]['sure'], o.get('hab'))
hud.update(dict(sb, balls=0), 'P0001', {'me_side': 'home', 'home': [], 'away': []}, 'U0101', 'R', ['U0101'])
d = json.loads(hud._payload())
check('手機：新的打席（0-0）不看上一球', 'why' not in (d.get('box') or {}), d.get('box'))
# v2.0.76：手機顯示過的建議記進下一球（手機有開才有）
hud.update(dict(sb, balls=1, strikes=0), 'P0001', {'me_side': 'home', 'home': [], 'away': []}, 'U0101', 'R', ['U0101'])
d = json.loads(hud._payload())
nxt = dict(pitch('now', 2, (2, 2), 1, 0), game_no=1)
nxt.pop('game')
live.append(nxt)
hud.update(dict(sb, balls=2, strikes=0), 'P0001', {'me_side': 'home', 'home': [], 'away': []}, 'U0101', 'R', ['U0101'])
hud._payload()
check('手機：顯示過的建議記進那一球（sug_box、sug_mode、sug_zone）', nxt.get('sug_box') == d['box']['name'] and nxt.get('sug_mode') == 'guess'
      and nxt.get('sug_zone') == d['pred']['zone_in'], {k: v for k, v in nxt.items() if k.startswith('sug')})

# v2.0.77：下一球是你常太早按的球種 →「晚點按」
import movement  # noqa: E402
k0 = (d.get('pred') or {}).get('mix', [[None]])[0][0]
hud.timing = movement.Timing([{'pitch': k0, 'result': 'STRIKE', 'key_swing': 'S', 'key_dt': '-0.35' if i < 4 else '-0.15',
                               'pitcher_side': 'opp', 'mv_ver': movement.MV_VER} for i in range(10)])
hud.update(dict(sb, balls=1), 'P0001', {'me_side': 'home', 'home': [], 'away': []}, 'U0101', 'R', ['U0101'])
d = json.loads(hud._payload())
lt = (d.get('pred') or {}).get('late') or {}
check('手機：下一球是你常太早按的球種 → 晚點按', k0 and lt.get('k') == k0 and lt.get('first') and lt.get('kind') == 'early', lt)
hud.timing = movement.Timing([])
hud.update(dict(sb, balls=2), 'P0001', {'me_side': 'home', 'home': [], 'away': []}, 'U0101', 'R', ['U0101'])
d = json.loads(hud._payload())
check('手機：沒有紀錄的球種不亂提醒', 'late' not in (d.get('pred') or {}), d.get('pred'))

print('\n全部通過' if ok else '\n有失敗')
sys.exit(0 if ok else 1)
