# -*- coding: utf-8 -*-
"""你猜 vs 程式猜（engine/guess.py）：假的紀錄——對手第一球都投上內角；你打擊時框放的那一格＝你的猜測。
  python tests/test_guess.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import guess as G  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info else ''))
    if not ok:
        fails.append(name)


# 白框（右打）(867,749)-(1033.7,909)：u、v 0～1 換成畫面座標
def xy(u, v, hand='R'):
    x0 = 867 if hand == 'R' else 897.5
    return x0 + u * 166.7, 749 + v * 160


def row(i, game, u, v, card='P0001', batter='U0002', my=None, box=None, res='STRIKE', hand='R', side='opp', b=0, s=0):
    """my＝出手前看到你的框在哪一格（畫面的欄、列 0～2）；box＝打出去那一刻四個角的中心（舊資料）"""
    x, y = xy(u, v, hand)
    r = {'game': game, 'idx': i, 'unix_time': 1000 + i, 'card': card, 'pitch': '速球', 'result': res,
         'balls': b, 'strikes': s, 'loc_x': x, 'loc_y': y, 'zone_hand': hand, 'pitcher_side': side,
         'batter_player': batter, 'loc_source': 'mark'}
    if my:
        r.update(mybox_col=my[0], mybox_row=my[1], mybox_color='white', mybox_src='corner')
    if box:
        r.update(box_cu=box[0], box_cv=box[1], box_w=1.27, box_h=1.27, box_color='white', box_frames=4)
    return r


rows = []
# 以前（直播）：P0001 第一球都投上內角（右打的上內＝畫面左上）
for i in range(12):
    rows.append(row(i, 'g0', 0.1, 0.1, batter='U0050'))
# 這場：你打擊（U0002），框放左上那格（猜對）或右下（猜錯）
rows += [row(100, 'g1', 0.15, 0.15, my=(0, 0)), row(101, 'g1', 0.15, 0.15, my=(2, 2)),
         row(102, 'g1', 0.15, 0.15, my=(0, 0), res='BALL'), row(103, 'g1', 0.2, 0.05, my=(0, 0))]
# 隊友（U0003）打出去的球：打出去那一刻看得到他的四個角，但不是你的猜測
rows.append(row(104, 'g1', 0.8, 0.8, batter='U0003', box=(0.6, 0.6), res='CONTACT'))
# 左打的你：框跟落點都左右翻過來，一樣算上內角（畫面右上那格）
rows.append(row(105, 'g1', 0.85, 0.15, my=(2, 0), hand='L'))
# 舊資料（2.0.34 以前沒有出手前的框）：沒打出去還看得到四個角（中心 0.4, 0.4）＝你放左上那格
rows.append(row(106, 'g1', 0.1, 0.2, box=(0.4, 0.4)))
# 兩好球：你放內角中間高度（守內角），球來內角低 → 同一格沒中、內外角對了
rows.append(row(107, 'g1', 0.1, 0.8, my=(0, 1), s=2))

check('看得出哪個打者是你（出手前看得到框）', G.me_ids(rows) == {'U0002'}, str(G.me_ids(rows)))
check('框放哪一格：出手前的優先、舊資料用四個角', G.mybox(rows[12]) == ((0.25, 0.25), 'pre') and
      G.mybox(rows[18]) == ((0.25, 0.25), 'contact') and G.mybox(rows[0]) is None)
res = G.compare(rows, only={'g1'})
st = res['all']
check('只算你的球（隊友打出去的不算）', st['n'] == 7 and st['pre'] == 6, str(st))
first = [p for p in res['pitches'] if p['group'] == 'first']
check('程式學到第一球都投上內 → 猜上內', all(p['prog'] == '上內' for p in first), str([p['prog'] for p in first]))
check('你猜中 5 球、程式 6 球', st['you_hit'] == 5 and st['prog_hit'] == 6, str(st))
check('兩好球前 你 5/6、程式 6/6', (st['n_early'], st['you_early'], st['prog_early']) == (6, 5, 6), str(st))
check('兩好球看內外角：你對（內角）、程式沒資料放正中', (st['n_two'], st['you_side'], st['prog_side']) == (1, 1, 0), str(st))
p105 = [p for p in res['pitches'] if p['idx'] == 105][0]
check('左打的框照內外角翻好', p105['you'] == '上內' and p105['actual'] == '上內', str(p105))
check('你放框的習慣：第一球上內 5、下外 1；兩好球內 1', res['habit']['first'] == {'上內': 5, '下外': 1} and
      res['habit']['two'] == {'內': 1}, str(res['habit']))
line = G.summary(st)
check('摘要一句話', line.startswith('猜位置（你打擊 7 球') and '你 71%、程式 86%' in line and '兩好球前 你 83%、程式 100%' in line
      and '兩好球只看內外角 你 100%、程式 0%' in line, line)
check('沒有你的球', G.summary({}) == '沒有你打擊、看得到框的球')
check('每一場分開算', set(res['games']) == {'g1'})
# 我們守備時（我投、隊友投）就算有 mybox 也不算
r = row(200, 'g1', 0.1, 0.1, my=(0, 0), side='me')
check('守備時的不算', G.compare(rows + [r], only={'g1'})['all']['n'] == 7)

print()
if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
