# -*- coding: utf-8 -*-
"""連續對不到球（v2.0.85，工作單 #20）：假的紀錄——你的框放左上，球投右下＝沒對到。
- 比賽中：連續 4 球沒對到才寫、對到就收掉、又追了好球帶外才變明顯、兩好球不寫；隊友、觀戰、看不到框的球不算
- 手機（hud_server）：/state 的 streak；你們守備、觀戰時不寫
- 賽後摘要：多半是運氣／可能不對盤（同一個對手 2 場以上）／還看不出來；學習報告的平常 vs 連續沒對到
  python tests/test_streak.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BBO_DATA'] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import guess as G  # noqa: E402
import learn as L  # noqa: E402
import watch  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info != '' and not ok else ''))
    if not ok:
        fails.append(name)


SPOT = {'對到': (0.2, 0.2), '沒對到': (0.8, 0.8), '帶外': (0.5, 1.5), '很遠': (3.0, 3.0)}
T = [1000]


def ball(where, res='BALL', s=0, side='opp', my=(0, 0), game='g1', u='U0009', swing=None, **kw):
    T[0] += 10
    x, y = SPOT[where]
    r = {'game': game, 'unix_time': T[0], 'pitch': '速球', 'result': res, 'balls': 0, 'strikes': s, 'inning': 1, 'half': '上',
         'loc_x': 867 + x * 166.7, 'loc_y': 749 + y * 160, 'zone_u': x, 'zone_v': y, 'zone_hand': 'R', 'loc_source': 'mark',
         'pitcher_side': side, 'pitcher_player': u, 'pitcher_id': 'P0001', 'batter_player': 'U0002'}
    if swing is not None:
        r['swing'] = swing
    if my:
        r.update(mybox_col=my[0], mybox_row=my[1], mybox_color='white', mybox_src='corner')
    r.update(kw)
    return r


def run(balls):
    s = G.Streak()
    for b in balls:
        s.feed(b)
    return s


# ---- 1. 比賽中的判斷
miss = [ball('沒對到') for _ in range(4)]
check('連續 3 球沒對到：不寫', run(miss[:3]).tip(0) is None)
check('連續 4 球沒對到：寫、不明顯', run(miss).tip(0) == {'n': 4, 'chased': 0, 'hot': False}, run(miss).tip(0))
check('兩好球不寫（好球帶內一定要揮）', run(miss).tip(2) is None and run(miss).tip('2') is None and run(miss).tip(None))
check('框對到球就收掉', run(miss + [ball('對到')]).tip(0) is None)
check('打到球（框外、當下還不知道藍圈停了沒）也收掉', run(miss + [ball('沒對到', 'CONTACT', loc_source='ring')]).tip(0) is None)
check('離好球帶很遠的球算沒對到', run(miss[:3] + [ball('很遠')]).tip(0) is not None)
hot = run(miss + [ball('帶外', 'STRIKE')])
check('連續沒對到之後又追好球帶外：變明顯', hot.tip(0) == {'n': 5, 'chased': 1, 'hot': True}, hot.tip(0))
check('兩好球追的也算', run(miss + [ball('帶外', 'STRIKE', s=2)]).tip(0)['hot'])
check('忍住沒揮（好球帶外壞球）不變明顯', run(miss + [ball('帶外', 'BALL')]).tip(0)['hot'] is False)
early = run([ball('帶外', 'STRIKE')] + miss)
check('連續 4 球之前追的不變明顯，但這場的球數有算', early.tip(0) == {'n': 5, 'chased': 1, 'hot': False}, early.tip(0))
s = hot
s.feed(ball('對到', 'STRIKE'))
for b in [ball('沒對到') for _ in range(4)]:
    s.feed(b)
check('對到之後重新算：又變回小字', s.tip(0) == {'n': 4, 'chased': 1, 'hot': False}, s.tip(0))
other = [ball('對到', side='mate'), ball('對到', side='me'), ball('對到', side=watch.SIDE), ball('對到', my=None),
         ball('對到', loc_x='', loc_y='', zone_u='', zone_v='', loc_source='')]
check('隊友、你投的、觀戰、看不到框、沒有落點的球：不加也不歸零', run(miss + other).tip(0) == {'n': 4, 'chased': 0, 'hot': False},
      run(miss + other).tip(0))
check('換一場重新算', run(miss + [ball('沒對到', game='g2')]).n == 1)

# ---- 2. 手機
from hud_server import HudServer  # noqa: E402
import paths  # noqa: E402
import pitcherdb as P  # noqa: E402
os.makedirs(paths.DB, exist_ok=True)


def live(bs):
    out = []
    for b in bs:
        b = dict(b, game_no=1)
        b.pop('game')
        out.append(b)
    return out


rows = live(miss)
hud = HudServer(P.PitcherDB(paths.DB), rows, port=0)
sb = {'visible': True, 'batting': 'home', 'balls': 1, 'strikes': 0, 'outs': 0, 'inning': 1, 'half': '下'}
ME, FOE = {'me_side': 'home', 'home': [], 'away': []}, {'me_side': 'away', 'home': [], 'away': []}


def state(sb, teams=ME):
    hud.update(sb, 'P0001', teams, 'U0009', 'R', ['U0009'])
    return json.loads(hud._payload())


d = state(sb)
check('手機：你打擊、連續 4 球沒對到 → 有那一行', d['side'] == 'bat' and d.get('streak') == {'n': 4, 'chased': 0, 'hot': False},
      (d['side'], d.get('streak')))
check('手機：兩好球收起來', not state(dict(sb, strikes=2)).get('streak'))
rows += live([ball('帶外', 'STRIKE')])
check('手機：又追了好球帶外 → 明顯', (state(dict(sb, strikes=1)).get('streak') or {}).get('hot') is True)
d = state(dict(sb, balls=0), FOE)
check('手機：你們守備時不寫', d['side'] == 'field' and not d.get('streak'), (d['side'], d.get('streak')))
hud.watching = True
check('手機：觀戰時不寫', not state(dict(sb, balls=3)).get('streak'))
hud.watching = False
rows += live([ball('對到')])
check('手機：對到一球就收掉', not state(dict(sb, balls=2)).get('streak'))
with open(os.path.join(ROOT, 'engine', 'hud_live.html'), encoding='utf-8') as f:
    page = f.read()
check('手機頁面有那一行', 'id="loc-stk"' in page and 'streak' in page)

# ---- 3. 賽後摘要


def many(game, k, n, u):
    """一場 n 球（兩好球前、都沒揮），k 球對到，平均散開"""
    return [ball('對到' if (i * k) // n != ((i + 1) * k) // n else '沒對到', game=game, u=u) for i in range(n)]


usual = [b for i in range(8) for b in many(f'old{i}', 9, 30, f'U01{i:02d}')]       # 平常 30%
one = L.miss_game_lines(usual + many('now', 6, 30, 'U0200'), {'now'})
check('比平常低一點 → 多半是運氣', len(one) == 1 and '6/30＝20%' in one[0] and '多半是運氣' in one[0], one)
check('跟平常一樣 → 差不多', '跟平常差不多' in L.miss_game_lines(usual + many('now', 9, 30, 'U0200'), {'now'})[0])
few = L.miss_game_lines(usual + many('now', 0, 10, 'U0200'), {'now'})
check('球數少 → 還看不出來', '還看不出來' in few[0] and '不對盤' not in few[0], few)
first = L.miss_game_lines(usual + many('now', 2, 40, 'U0200'), {'now'})
check('只遇過一場：再低也不說不對盤', '不能說是不對盤' in first[0] and '可能不對盤' not in first[0], first)
twice = L.miss_game_lines(usual + many('before', 3, 40, 'U0200') + many('now', 2, 40, 'U0200'), {'now'})
check('同一個對手 2 場以上都很低 → 可能不對盤', '可能不對盤' in twice[0], twice)
okb = L.miss_game_lines(usual + many('before', 18, 40, 'U0200') + many('now', 2, 40, 'U0200'), {'now'})
check('同一個對手上次打得好 → 不說不對盤', '可能不對盤' not in okb[0], okb)
ch = many('now', 9, 30, 'U0200') + [ball('沒對到', game='now') for _ in range(4)] + [ball('帶外', 'STRIKE', game='now')]
x = L.miss_game_lines(usual + ch, {'now'})
check('寫追了幾球、幾球是在連續沒對到之後', '追了 1 球好球帶外，1 球是在連續 4 球以上沒對到之後' in x[0], x)
check('只列這幾場；沒有你的球就不寫', len(one) == 1 and L.miss_game_lines(usual, {'now'}) == [] and L.miss_game_lines([], {'now'}) == [])

# ---- 4. 學習報告
mix = usual + [ball('沒對到', game='z') for _ in range(4)] + [ball('帶外', 'STRIKE', game='z'), ball('帶外', 'BALL', game='z')]
rep = L.miss_lines(mix)
check('學習報告：平常 vs 連續 4 球以上沒對到', len(rep) == 1 and '兩好球前 50%（1/2）' in rep[0] and '｜連續 4 球以上沒對到' in rep[0], rep)
check('球太少不寫', L.miss_lines(mix[:20]) == [])

if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
