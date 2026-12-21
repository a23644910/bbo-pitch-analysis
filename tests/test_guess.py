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


def row(i, game, u, v, card='P0001', batter='U0002', my=None, box=None, res='STRIKE', hand='R', side='opp', b=0, s=0,
        size=None, weather='晴'):
    """my＝出手前看到你的框在哪一格（畫面的欄、列 0～2）；box＝打出去那一刻四個角的中心（舊資料）；size＝框的寬、高"""
    x, y = xy(u, v, hand)
    r = {'game': game, 'idx': i, 'unix_time': 1000 + i, 'card': card, 'pitch': '速球', 'result': res,
         'balls': b, 'strikes': s, 'loc_x': x, 'loc_y': y, 'zone_hand': hand, 'pitcher_side': side,
         'batter_player': batter, 'loc_source': 'mark', 'weather': weather}
    if my:
        r.update(mybox_col=my[0], mybox_row=my[1], mybox_color='white', mybox_src='corner')
    if size:
        r.update(mybox_w=size[0], mybox_h=size[1] if size[1] is not None else '')
    if box:
        r.update(box_cu=box[0], box_cv=box[1], box_w=1.27, box_h=1.27, box_color='white', box_frames=4)
    return r


rows = []
# 以前（直播）：P0001 第一球都投上內角（右打的上內＝畫面左上）
for i in range(12):
    rows.append(row(i, 'g0', 0.1, 0.1, batter='U0050'))
# 這場：你打擊（U0002），框放左上那格（猜對）或右下（猜錯）
rows += [row(100, 'g1', 0.15, 0.15, my=(0, 0), size=(0.94, 0.93)), row(101, 'g1', 0.15, 0.15, my=(2, 2), size=(0.95, None)),
         row(102, 'g1', 0.15, 0.15, my=(0, 0), res='BALL'), row(103, 'g1', 0.2, 0.05, my=(0, 0))]
# 隊友（U0003）打出去的球：打出去那一刻看得到他的四個角，但不是你的猜測
rows.append(row(104, 'g1', 0.8, 0.8, batter='U0003', box=(0.6, 0.6), res='CONTACT'))
# 左打的你：畫面右上（靠近打者那一邊的上面）——程式學配球時左右翻過來跟右打一起算，猜完翻回畫面
rows.append(row(105, 'g1', 0.85, 0.15, my=(2, 0), hand='L', size=(1.1, 0.9), weather='雨'))
# 舊資料（2.0.34 以前沒有出手前的框）：沒打出去還看得到四個角（中心 0.4, 0.4）＝你放左上那格
rows.append(row(106, 'g1', 0.1, 0.2, box=(0.4, 0.4)))
# 兩好球：你放左中（中間那一列），球來左下 → 同一格沒中、左右對了
rows.append(row(107, 'g1', 0.1, 0.8, my=(0, 1), s=2))

check('看得出哪個打者是你（出手前看得到框）', G.me_ids(rows) == {'U0002'}, str(G.me_ids(rows)))
check('框放哪一格：出手前的優先、舊資料用四個角', G.mybox(rows[12]) == ((0.25, 0.25), 'pre') and
      G.mybox(rows[18]) == ((0.25, 0.25), 'contact') and G.mybox(rows[0]) is None)
res = G.compare(rows, only={'g1'})
st = res['all']
check('只算你的球（隊友打出去的不算）', st['n'] == 7 and st['pre'] == 6, str(st))
first = [p for p in res['pitches'] if p['group'] == 'first']
check('程式學到第一球都投靠近打者的上面 → 右打猜左上、左打猜右上',
      [p['prog'] for p in first] == ['左上'] * 4 + ['右上', '左上'], str([p['prog'] for p in first]))
check('你猜中 5 球、程式 6 球', st['you_hit'] == 5 and st['prog_hit'] == 6, str(st))
check('兩好球前 你 5/6、程式 6/6', (st['n_early'], st['you_early'], st['prog_early']) == (6, 5, 6), str(st))
check('兩好球看左右：你對（左邊那一行）、程式沒資料放正中', (st['n_two'], st['you_side'], st['prog_side']) == (1, 1, 0), str(st))
p105 = [p for p in res['pitches'] if p['idx'] == 105][0]
check('左打用畫面上的格子（右上）', p105['you'] == '右上' and p105['actual'] == '右上' and p105['prog'] == '右上', str(p105))
check('你放框的習慣（畫面上的格子，右打左打分開）', res['habit'] == {'R': {'first': {'左上': 4, '右下': 1}, 'two': {'左中': 1}},
                                                     'L': {'first': {'右上': 1}}}, str(res['habit']))
lines = G.habit_lines(res)
check('習慣那幾行不講內外角', lines[0].startswith('右打 第一球 5 球：左上 80%') and not any('內' in x or '外' in x for x in lines), str(lines))
check('框的大小每球都記（量不到的高留空）', [(x['w'], x['h'], x['weather']) for x in res['sizes']] ==
      [(0.94, 0.93, '晴'), (0.95, None, '晴'), (1.1, 0.9, '雨')], str(res['sizes']))
sl = G.size_lines(res)
check('框的大小照放框／縮框、天氣分開列', any(x.startswith('放框・晴 2 球：寬 0.95') for x in sl) and any('放框・雨 1 球' in x for x in sl), str(sl))
line = G.summary(st)
check('摘要一句話：只比兩好球前（v2.0.78：兩好球你放邊的中間，不比格子）',
      line.startswith('猜位置（兩好球前，你打擊 6 球') and '你 83%、程式 100%' in line and '只看左右' not in line
      and '內' not in line, line)
check('沒有你的球', G.summary({}) == '沒有你打擊、看得到框的球')
check('只有兩好球的球', G.summary({'n': 2, 'n_two': 2}).startswith('猜位置：兩好球前還沒有球'), G.summary({'n': 2, 'n_two': 2}))
check('每一場分開算', set(res['games']) == {'g1'})
# 我們守備時（我投、隊友投）就算有 mybox 也不算
r = row(200, 'g1', 0.1, 0.1, my=(0, 0), side='me')
check('守備時的不算', G.compare(rows + [r], only={'g1'})['all']['n'] == 7)

# 手機 HUD 的建議放框（Suggester）：每一球都要跟賽後比的「程式猜」一樣
import random  # noqa: E402
rng = random.Random(7)
mix = []
for i in range(300):
    mix.append(row(1000 + i, 'g2', rng.uniform(-.3, 1.3), rng.uniform(-.3, 1.3), card=rng.choice(['P0001', 'P0002']),
                   my=(rng.randint(0, 2), rng.randint(0, 2)), res=rng.choice(['STRIKE', 'BALL']),
                   hand=rng.choice('RL'), b=rng.randint(0, 3), s=rng.randint(0, 2)))
det = G.compare(mix)['pitches']
import habits as HB  # noqa: E402
S, HAB = G.Suggester(), HB.Habits()     # v2.0.74：手機那套（含對手的配球習慣）
diff = 0
for r, d in zip(mix, det):
    sg = S.suggest([r['card']], r['balls'], r['strikes'], r['zone_hand'], habits=HAB, players=HB.players_of(r), ctx=HAB.ctx(r),
                   cover=False)     # 程式猜＝猜一格（兩好球蓋兩個角另外考）
    diff += (sg['name'] if sg else '正中') != d['prog']
    HB.feed(r, S, None, HAB)
check('建議放框＝程式猜（300 球）', diff == 0 and len(det) == 300, f'不一樣 {diff}')
S0 = G.Suggester()                        # 沒有習慣時跟以前的算法（_best）一樣
diff0 = 0
for r in mix:
    sg = S0.suggest([r['card']], r['balls'], r['strikes'], r['zone_hand'], cover=False)
    g = __import__('predict').group(r['balls'], r['strikes'])
    pts = [x for x in S0.hist.get((r['card'], g), [])]
    old = G._io(G._best(pts, S0.hist.get(('g', g), [])), r['zone_hand']) if (pts or S0.hist.get(('g', g))) else None
    diff0 += ((sg['u'], sg['v']) if sg else None) != old
    S0.add(r)
check('建議放框：沒有習慣時跟以前一樣（300 球）', diff0 == 0, f'不一樣 {diff0}')
S = G.Suggester([row(2000 + i, 'g3', 0.1, 0.1, b=0, s=0) for i in range(6)])     # 右打者都投畫面左上（靠近打者那邊）
sr, sl = S.suggest(['P0001'], 0, 0, 'R'), S.suggest(['P0001'], 0, 0, 'L')
check('建議放框：左打翻回畫面上的格子', (sr['col'], sr['row'], sr['name'], sr['pct'], sr['n']) == (0, 0, '左上', 100, 6)
      and (sl['col'], sl['row'], sl['name']) == (2, 0, '右上'), f'{sr} {sl}')
check('建議放框：沒資料', G.Suggester().suggest(['P0001'], 0, 0, 'R') is None)

# 球離框很遠還揮（v2.0.37）：框放左上（中心 0.25, 0.25；框 0.92×0.94），只算出手前看得到的框、揮棒判得出來的
def ch(i, u, v, sw, pitch, speed, s=0, my=(0, 0), box=None):
    r = row(i, 'g4', u, v, my=my, box=box, s=s)
    r.update(pitch=pitch, speed=speed, swing=sw, source='video_own')
    return r


cr = [ch(300, 0.9, 0.9, '1', 'EP橫掃球', 145.0),            # 右下：離框很遠、揮了
      ch(301, 0.9, 0.9, '0', '四縫線', 158.0),              # 離框很遠、沒揮
      ch(302, 0.25, 1.0, '1', '指叉球', 156.0, s=2),        # 兩好球、框的下面、揮了
      ch(303, 0.3, 0.3, '1', '曲球', 130.0),                # 框裡
      ch(304, 0.9, 0.9, '', '滑球', 140.0),                 # 揮了沒判斷不出來
      ch(305, 0.9, 0.9, '1', '卡特球', 150.0, my=None, box=(0.4, 0.4)),   # 舊資料（打出去才看到的框）不算
      ch(306, 0.75, 0.25, '1', '變速球', 140.0)]            # 框邊（1～1.25）不算很遠
rc = G.compare(cr, only={'g4'})
sc = rc['all']
check('離框很遠：兩好球前 2 球揮 1、兩好球 1 球揮 1',
      (sc.get('far_early'), sc.get('chase_early'), sc.get('far_two'), sc.get('chase_two')) == (2, 1, 1, 1), str(sc))
check('離框很遠還揮：記球種、球速、在框的哪一邊',
      [(x['pitch'], x['speed'], x['side'], x['two']) for x in rc['chase']] == [('EP橫掃球', 145.0, '右', False), ('指叉球', 156.0, '下', True)],
      str(rc['chase']))
cl = G.chase_line(rc)
check('賽後摘要一行（騙到你的球種）', cl == '球離框很遠還揮：兩好球前 1/2 球、兩好球 1/1 球｜球種：EP橫掃球 1、指叉球 1｜155 以上 1 球', cl)
ct = G.chase_table(rc, min_n=1)
check('每個球種揮了幾 %', ct == ['EP橫掃球 1/1（100%）', '指叉球 1/1（100%），兩好球 1', '四縫線 0/1（0%）'], str(ct))
check('沒有離框很遠的球就不寫', G.chase_line(G.compare([cr[3]], only={'g4'})) == '')

print()

# ---- v2.0.76：兩好球改看「打到上壘的機率」（框大放邊的中間蓋兩個角，框小還是猜角）
check('上壘機率曲線：框附近一半、越遠越低', G.cover_value(0.5) == 0.52 and G.cover_value(1.0) < 0.4 and
      G.cover_value(1.45) < 0.1 and all(G.cover_value(x) >= G.cover_value(x + 0.05) for x in [i / 20 for i in range(40)]))


def zrow(*a, **k):      # 落點可靠（有 zone_u）的球
    r = row(*a, **k)
    return dict(r, zone_u=a[2], zone_v=a[3])


cv = []
for i in range(40):     # 兩好球、好球帶內的球一半在左上角、一半在右上角（都在最邊邊）
    u = 0.06 if i % 2 else 0.94
    cv.append(zrow(300 + i, 'g3', u, 0.07, card='P0009', s=2, b=1))
S2 = G.Suggester(cv)
big = S2.suggest(['P0009'], 1, 2, 'R', size=(1.0, 1.0))
small = S2.suggest(['P0009'], 1, 2, 'R', size=(0.8, 0.8))
check('框大：放中上、蓋左上＋右上', big['mode'] == 'cover' and big['name'] == '中上' and set(big['cover']) == {'左上', '右上'}
      and big['pct'] >= 90, str(big))
check('框小：還是猜角（左上或右上）', small['mode'] == 'cover' and small['name'] in ('左上', '右上') and len(small['cover']) == 1, str(small))
check('兩好球前照舊猜一格', S2.suggest(['P0009'], 1, 1, 'R', size=(1.0, 1.0)) is None or
      S2.suggest(['P0009'], 1, 1, 'R', size=(1.0, 1.0)).get('mode') != 'cover')
check('cover=False（賽後程式猜）兩好球也猜一格', S2.suggest(['P0009'], 1, 2, 'R', cover=False).get('mode') is None)
cvl = G.Suggester(cv)
left = cvl.suggest(['P0009'], 1, 2, 'L', size=(1.0, 1.0))
check('左打一樣蓋兩個角（翻回畫面）', left['name'] == '中上', str(left))
bs = G.BoxSize(default=(0.9, 0.9))
bs.feed({'game': 'g', 'inning': 1, 'half': '上', 'balls': 0, 'strikes': 0, 'mybox_w': 1.05, 'mybox_h': 1.0})
check('框的大小：同一個打席前幾球量到的', bs.size('g', 1, '上', 0, 1) == ((1.05, 1.0), 'pa'))
bs.feed({'game': 'g', 'inning': 1, 'half': '上', 'balls': 0, 'strikes': 0})
check('框的大小：新的打席先用這場最近量到的、別場用以前的中位數',
      bs.size('g', 1, '上', 0, 0) == ((1.05, 1.0), 'game') and bs.size('x', 1, '上', 0, 2) == ((0.9, 0.9), 'default'))
md = G.BoxSize.median_of([{'mybox_w': 0.9 + i / 100, 'mybox_h': 0.9} for i in range(11)])
check('以前的中位數（≥10 次才算）', abs(md[0] - 0.95) < 1e-9 and md[1] == 0.9
      and G.BoxSize.median_of([{'mybox_w': 1, 'mybox_h': 1}]) is None)
ex = []
import random  # noqa: E402
rq = random.Random(5)
for i in range(80):     # 照時間考：兩好球的球隨機在左上、右上（沒有左右交替的習慣）；你的框 1.0 → 蓋兩個角比猜一格好
    u = rq.choice((0.06, 0.94))
    ex.append(zrow(400 + i, 'g4', u, 0.07, card='P0010', s=2, b=1, my=(0, 0), size=(1.0, 1.0)))
ce = G.cover_exam(ex)['all']
check('照時間考：兩好球蓋兩個角比猜一格好（估計揮了上壘）', ce['n'] > 60 and ce['new'] > ce['old'] + 0.1 * ce['n'], str(ce))
check('考試那一行', G.cover_line(ce).startswith('兩好球、好球帶內'), G.cover_line(ce))
# v2.0.78：你的框放左上（u 0.06 那半的球都在框裡），建議框蓋兩個角 → 球到框附近兩邊都算得出來、先寫這個、上壘只當參考
check('兩好球：球到框附近（看得到的）', ce.get('my_n', 0) > 60 and 0 < ce.get('my_near', 0) < ce['my_n']
      and ce.get('new_near', 0) > ce.get('my_near', 0), str(ce))
cl = G.cover_line(ce)
check('兩好球那一行先寫球到框附近、上壘只當參考', '球到框附近 你' in cl and '只當參考' in cl, cl)
fl = [dict(row(500, 'g5', 0.1, 0.1, my=(0, 0)), sug_box='左上', outcome='safe', result='CONTACT'),
      dict(row(501, 'g5', 0.1, 0.1, my=(2, 2)), sug_box='左上', outcome='strikeout'),
      dict(row(502, 'g5', 0.1, 0.1, my=(0, 0)))]
check('手機建議框照著放 vs 沒照', G.follow_line(fl) == '手機建議框（你打擊、手機有開）：照著放 1 球（打出去 100%、上壘 100%、三振 0%）、沒照 1 球（打出去 0%、上壘 0%、三振 100%）',
      G.follow_line(fl))

if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
