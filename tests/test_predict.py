# -*- coding: utf-8 -*-
"""預測下一球＋自我考試（engine/predict.py）的測試：假的對手投球紀錄。
- 球種：這張卡這個球數群的比例（樣本少往這張卡全部的比例靠）；這張卡以前不到 10 球不給球種
- 好球帶內：所有對手這個球數群，再往這張卡調
- exam：每一球只用它之前的資料，猜中數對得上
GitHub Actions 每次跑（python tests/test_predict.py）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import predict  # noqa: E402


def row(i, card, b, s, pitch, inside, side='opp', game='g1'):
    return {'idx': i, 'unix_time': 1000 + i, 'game': game, 'card': card, 'balls': b, 'strikes': s, 'pitch': pitch,
            'result': 'STRIKE' if inside else 'BALL', 'zone_u': 0.5 if inside else 1.5, 'zone_v': 0.5,
            'loc_source': 'mark', 'pitcher_side': side}


assert [predict.group(b, s) for b, s in ((0, 0), (0, 1), (1, 1), (2, 1), (1, 2), (3, 2))] == \
    ['first', 'ahead', 'even', 'behind', 'two', 'full']

# 卡 A：第一球都是速球、進好球帶；兩好球都是曲球、好球帶外。卡 B 沒看過
rows = []
for k in range(12):
    rows.append(row(2 * k, 'A', 0, 0, '速球', True))
    rows.append(row(2 * k + 1, 'A', 0, 2, '曲球', False))
P = predict.Predictor(rows)
p0, p2 = P.predict(['A'], 0, 0), P.predict(['A'], 0, 2)
assert p0['mix'][0][0] == '速球' and p0['mix'][0][1] >= 70 and p0['zone_in'] >= 80, p0
assert p2['mix'][0][0] == '曲球' and p2['zone_in'] <= 20, p2
pb = P.predict(['B'], 0, 2)
assert pb['mix'] == [] and pb['n_card'] == 0 and pb['zone_in'] <= 20, pb    # 沒看過的卡：只看球數
assert P.predict(['A', 'B'], 0, 0)['n_card'] == 24                          # 別名一起算
assert P.predict(['A'], None, 2) is None

# 自我考試：卡 A 第 11 球（之前 10 球）起才猜球種 → 14 球都猜中；好球帶內外 24 球
e = predict.exam(rows)
assert (e['type_n'], e['top1'], e['top2']) == (14, 14, 14), e
assert e['zone_n'] == 24 and e['zone_hit'] >= 20 and e['base_hit'] == 12, e
assert predict.exam(rows, only={'zzz'}).get('zone_n') is None
assert predict.exam(rows, is_target=lambda r: r['pitcher_side'] == 'me') == {'games': {}}

# 玩家＋卡（v2.0.32）：隊友共用卡 C——U0001 第一球都丟速球（4 球）、U0002 都丟指叉（12 球）
rows2 = []
for k in range(16):
    pl, pitch = ('U0001', '速球') if k < 4 else ('U0002', '指叉')
    r = row(k, 'C', 0, 0, pitch, True)
    r['pitcher_player'] = pl
    rows2.append(r)
P2 = predict.Predictor(rows2)
assert P2.predict(['C'], 0, 0)['mix'][0][0] == '指叉'                       # 只看卡：多數的指叉
q = P2.predict(['C'], 0, 0, ['U0001'])
assert q['n_player'] == 4 and q['mix'][0][0] == '指叉', q                   # 他只投過 4 球（< MIN_PLAYER）：還是只看卡
r = row(16, 'C', 0, 0, '速球', True); r['pitcher_player'] = 'U0001'
P2.add(r)
q = P2.predict(['C'], 0, 0, ['U0001'])
assert q['n_player'] == 5 and q['mix'][0][0] == '速球', q                   # 5 球：往他自己的比例靠
assert P2.predict(['C'], 0, 0, ['U0002'])['mix'][0][0] == '指叉'
rv = dict(r, pitcher_player='', pitcher_u='own-x:U0009')                    # 直播裡的編號（pitcher_u 優先）
P2.add(rv)
assert P2.predict(['C'], 0, 0, ['U0001', 'own-x:U0009'])['n_player'] == 6   # 別名一起算
# v2.0.64：投手卡的球種表 → 卡以前球少時照表猜（特殊球種常丟、第 2 格的變速很少丟）
import random  # noqa: E402
rnd = random.Random(3)
mrows = []
for k in range(12):
    sp = f'招牌{k}'
    menu = f'四縫線:極上|變速球:上|S-曲球:上|V-二縫:最上|滑球:上|{sp}:最上'
    for i in range(30):
        x = rnd.random()
        p = sp if x < 0.45 else ('四縫線' if x < 0.6 else ('V-二縫' if x < 0.75 else ('S-曲球' if x < 0.9 else ('滑球' if x < 0.97 else '變速球'))))
        mrows.append({'result': 'STRIKE', 'balls': 0, 'strikes': i % 3, 'card': f'M{k}', 'pitch': p, 'pit_menu': menu, 'game': 'g', 'idx': i})
mm = predict.MenuModel(mrows)
pr = mm.prior(predict.MenuModel(mrows).menus['M0'], 'first')
assert mm.w is not None and max(pr, key=pr.get) == '招牌0' and pr['變速球'] < pr['四縫線'], pr
P3 = predict.Predictor(mrows)
newm = [('四縫線', '極上'), ('變速球', '上'), ('S-曲球', '上'), ('V-二縫', '最上'), ('滑球', '上'), ('沒看過的招牌', '最上')]
q = P3.predict(['NEW'], 0, 0, menu=newm)
assert q['mix'] and q['mix'][0][0] == '沒看過的招牌' and q.get('menu'), q      # 新的卡（0 球）：照球種表猜，特殊球種第一
assert not P3.predict(['NEW'], 0, 0)['mix']                                   # 沒有球種表：跟以前一樣不猜
assert P3.predict(['M1'], 0, 0)['mix'][0][0] == '招牌1' and not P3.predict(['M1'], 0, 0).get('menu')   # 球多的卡照舊（也往表靠一點）
print(f"預測下一球測試通過：{predict.summary(e)}")
