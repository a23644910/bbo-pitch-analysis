# -*- coding: utf-8 -*-
"""全壘打後多記的假球、打席中途換投手球數歸零（v2.0.82，engine/outcome.py）。

    python tests/test_echo.py

每一組都是 12/3～12/22 真的發生過的順序（秒數、球數、比分、軌跡格數照抄；沒有玩家 ID）。
"""
import csv
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_echo_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import issues  # noqa: E402
import outcome as O  # noqa: E402
import paths  # noqa: E402
import pitcherdb as P  # noqa: E402
import store  # noqa: E402
import bbo_collector as bc  # noqa: E402

fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {'' if ok else info}")
    if not ok:
        fails.append(name)


def game(*balls, inn=5, half='上'):
    """(秒, 球數 BSO, 比分 客:主, 結果, 其他) → 一場的球"""
    out = []
    for i, (t, c, sc, res, k) in enumerate(balls, 1):
        a, h = sc.split(':')
        out.append(dict({'idx': str(i), 'unix_time': f'{1000 + t:.3f}', 'inning': str(inn), 'half': half, 'balls': c[0], 'strikes': c[1], 'outs': c[2],
                         'score_away': a, 'score_home': h, 'result': res, 'count_age': '0.5', 'track_n': '16', 'ring_ok': '1', 'box_cu': '',
                         'bases': '0', 'pitcher_id': 'P1', 'batter_player': 'U1', 'game_no': '1', 'tab_screen': '0'}, **k))
    return out


F = {'track_n': '2', 'ring_ok': '0'}              # 假球：軌跡 1～9 格、藍圈沒停在本壘
idx = lambda rs: [r['idx'] for r in rs]  # noqa: E731


def fixed(rs):
    d = O.echo_balls(rs)
    k = O.remove(rs, d)
    O.carry_counts(k)
    O.label(k)
    return idx(d), k


# ---- 1. 全壘打後多記的假球
hr = game((0, '101', '0:3', 'CONTACT', {}), (12.9, '101', '1:3', 'CONTACT', F), (23.3, '001', '1:3', 'STRIKE', {}))
O.label(hr)
ck('修正前：全壘打被推成界外（重現問題）', hr[0]['outcome'] == 'foul')
d, k = fixed(game((0, '101', '0:3', 'CONTACT', {}), (12.9, '101', '1:3', 'CONTACT', F), (23.3, '001', '1:3', 'STRIKE', {})))
ck('比分變了、球數沒變 → 假球；前一球是全壘打', d == ['2'] and (k[0]['outcome'], k[0]['runs'], k[0]['hit']) == ('safe', 1, 'HR'), (d, k[0]['outcome'], k[0]['hit']))
d, k = fixed(game((0, '210', '0:1', 'CONTACT', {}), (12.6, '210', '0:1', 'CONTACT', dict(F, count_age='6.1')), (22.4, '000', '0:2', 'BALL', {}), half='下'))
ck('記分板還沒換比分、好球不到兩個 → 也是', d == ['2'] and k[0]['hit'] == 'HR', d)
d, k = fixed(game((0, '221', '3:5', 'CONTACT', {}), (12.2, '221', '3:5', 'CONTACT', dict(F, count_age='8.2')), (44, '001', '4:5', 'STRIKE', {})))
ck('兩好球、記分板剛剛 8 秒沒看到 → 也是', d == ['2'] and k[0]['hit'] == 'HR', d)
d, k = fixed(game((0, '000', '5:0', 'CONTACT', {}), (12.8, '000', '8:0', 'CONTACT', dict(F, track_n='1')), (36, '000', '8:0', 'STRIKE', {})))
ck('第一球就打全壘打（球數本來就 0-0）→ 也是', d == ['2'] and k[0]['outcome'] == 'safe' and k[0]['runs'] == 3, d)
d, k = fixed(game((0, '012', '2:1', 'CONTACT', {}), (10.3, '002', '3:1', 'CONTACT', F), (18.9, '002', '3:1', 'STRIKE', {})))
ck('球數已經歸零才多記 → 也是', d == ['2'] and k[0]['hit'] == 'HR', d)
d, _ = fixed(game((0, '101', '1:3', 'CONTACT', {}), (12.7, '101', '1:3', 'CONTACT', dict(F, count_age='6.5')), (14.2, '101', '2:3', 'CONTACT', F),
                  (27, '001', '2:3', 'STRIKE', {})))
ck('連記兩顆 → 兩顆都拿掉', d == ['2', '3'], d)

ok = [('兩好球一直界外（真的）', game((0, '222', '2:1', 'CONTACT', {}), (8.4, '222', '2:1', 'CONTACT', {}), (16, '222', '2:1', 'STRIKE', {}))),
      ('兩好球界外、軌跡讀得短但記分板一直在', game((0, '222', '2:1', 'CONTACT', {}), (9, '222', '2:1', 'CONTACT', F), (18, '000', '2:1', 'STRIKE', {}))),
      ('有打擊框的一律留著', game((0, '101', '0:3', 'CONTACT', {}), (12.9, '101', '1:3', 'CONTACT', dict(F, box_cu='0.4')), (23, '001', '1:3', 'STRIKE', {}))),
      ('安打得分後第一球就打（軌跡正常）', game((0, '000', '2:1', 'CONTACT', {}), (12.5, '000', '3:1', 'CONTACT', {}), (25, '000', '3:1', 'BALL', {}))),
      ('下一球是 0-1：那一球是真的界外', game((0, '001', '9:6', 'CONTACT', {}), (16.7, '001', '10:6', 'CONTACT', F), (24, '011', '10:6', 'BALL', {}))),
      ('有字卡的不碰', game((0, '101', '0:3', 'CONTACT', {}), (12.9, '101', '1:3', 'STRIKE', F))),
      ('舊紀錄沒存軌跡、0-0 → 不知道就不拿', game((0, '001', '4:5', 'CONTACT', {}), (12, '001', '4:6', 'CONTACT', {'track_n': '', 'ring_ok': ''}), (24, '001', '4:6', 'BALL', {})))]
for name, rs in ok:
    ck('留著：' + name, not O.echo_balls(rs), idx(O.echo_balls(rs)))

# ---- 2. 打席中途換投手，記分板先歸零
P2 = {'pitcher_id': 'P2'}


def carry(*b):
    rs = game(*b)
    return idx(O.carry_counts(rs)), [r['balls'] + r['strikes'] for r in rs]


c = carry((0, '111', '0:0', 'BALL', {}), (15, '001', '0:0', 'STRIKE', P2), (30, '221', '0:0', 'BALL', P2))
ck('換投手、再下一球接回舊球數 → 改成 2-1', c == (['2'], ['11', '21', '22']), c)
c = carry((0, '101', '0:0', 'BALL', {}), (15, '001', '0:0', 'STRIKE', {}), (30, '211', '0:0', 'BALL', P2))
ck('沒認出換投手、但接得回去 → 也改', c[0] == ['2'] and c[1][1] == '20', c)
c = carry((0, '222', '0:0', 'BALL', {}), (15, '002', '0:0', 'STRIKE', P2))
ck('換投手後第一球就三振（3-2）→ 改', c[0] == ['2'] and c[1][1] == '32', c)
c = carry((0, '220', '0:0', 'BALL', {}), (15, '000', '0:0', 'STRIKE', dict(P2, batter_player='U2')), (30, '010', '0:0', 'BALL', dict(P2, batter_player='U2')))
ck('從 0-0 接下去的（中間漏了球）→ 不改', c[0] == [], c)
c = carry((0, '110', '0:0', 'BALL', {}), (15, '000', '0:0', 'CONTACT', dict(P2, batter_player='U2')))
ck('看不出來、打者換了 → 不改', c[0] == [], c)
c = carry((0, '110', '0:0', 'CONTACT', {}), (15, '000', '0:0', 'STRIKE', P2), (30, '010', '0:0', 'BALL', P2))
ck('打出去之後換投手＝新的打席 → 不改', c[0] == [], c)
c = carry((0, '120', '0:0', 'STRIKE', {}), (15, '001', '0:0', 'STRIKE', P2))
ck('三振之後 → 不改', c[0] == [], c)
rs = game((0, '100', '0:0', 'BALL', {}), (15, '000', '0:0', 'STRIKE', P2), (30, '210', '0:0', 'BALL', P2))
n0 = len(issues.count_jumps(rs))
O.carry_counts(rs)
ck('自我檢查「球數接得起來」跟著變好', (n0, len(issues.count_jumps(rs))) == (2, 0), n0)

last = game((0, '111', '0:0', 'BALL', {}))[0]
sb = {'visible': True, 'inning': 5, 'half': '上', 'balls': 0, 'strikes': 0, 'outs': 1}
ck('比賽當下：換投手 → 手機用 2-1', O.carry_now(last, sb, 'P2', 'U1') == (2, 1))
ck('比賽當下：投手沒換、換了打者、換了出局數、球數不是 0-0、沒有上一球 → 照記分板',
   [O.carry_now(*a) for a in ((last, sb, 'P1', 'U1'), (last, sb, 'P2', 'U9'), (last, dict(sb, outs=2), 'P2', 'U1'),
                              (last, dict(sb, strikes=1), 'P2', 'U1'), (None, sb, 'P2', 'U1'))] == [None] * 5)
from hud_server import HudServer  # noqa: E402
os.makedirs(paths.DB, exist_ok=True)
hud = HudServer(P.PitcherDB(paths.DB), [last], port=0)
hud.update(sb, 'P2', None, None, 'R', None, 'U1')
ck('手機畫面的球數', [json.loads(hud._payload())['sb'][k] for k in ('balls', 'strikes', 'outs')] == [2, 1, 1] and sb['balls'] == 0)

# ---- 3. 以前的場次：讀的時候修，檔案不改
rs = game((0, '101', '0:3', 'CONTACT', {}), (12.9, '101', '1:3', 'CONTACT', F), (23.3, '001', '1:3', 'BALL', {}), (38, '001', '1:3', 'STRIKE', P2),
          (52, '111', '1:3', 'BALL', P2))
O.label(rs)
db = P.PitcherDB(paths.DB)
db.append_game('bbo_20261201_200000', rs, bc.PitchTracker.FIELDS)
with open(os.path.join(paths.DB, 'all_pitches.csv'), encoding='utf-8-sig') as f:
    raw = f.read()
got = store.load()
ck('store.load：拿掉 1 顆、全壘打找回來、球數接回 1-0', [(r['idx'], r['outcome'], r['hit'], r['balls'] + r['strikes']) for r in got] ==
   [('1', 'safe', 'HR', '10'), ('3', 'ball', '', '00'), ('4', 'strike', '', '10'), ('5', '', '', '11')],
   [(r['idx'], r['outcome'], r['hit'], r['balls'] + r['strikes']) for r in got])
ck('資料庫統計有寫', any('全壘打之後多記的假球不算：1 球' in x for x in store.stats()) and any('1 球改成換人前的球數' in x for x in store.stats()))
with open(os.path.join(paths.DB, 'all_pitches.csv'), encoding='utf-8-sig') as f:
    ck('檔案沒有改', f.read() == raw)
# 收集器收尾已經拿掉、推好的（中間少一個編號）：重推不會洗掉
k = [dict(r) for r in fixed(game((0, '101', '0:3', 'CONTACT', {}), (12.9, '101', '1:3', 'CONTACT', F), (23.3, '001', '1:3', 'BALL', {})))[1]]
for r in k:
    r.pop(O.GAP, None)
O.label(k)
ck('存檔後再重推，全壘打還在', k[0]['hit'] == 'HR', k[0])

print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
