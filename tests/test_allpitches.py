# -*- coding: utf-8 -*-
"""all_pitches.csv（平常比賽的每一球）寫入、修復，和「同一場有比賽當下＋直播兩份」只算一次。
2026-12-09：雲端硬碟上先整個重寫、馬上附加 → 附加的第一段 8 KB 被寫到檔案中間，蓋掉 12/3 那場 39 球（留下半行）。
  python tests/test_allpitches.py
"""
import csv
import json
import os
import random
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_allp_')
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import paths  # noqa: E402
import pitcherdb as P  # noqa: E402
import store  # noqa: E402

DB = paths.DB
os.makedirs(DB, exist_ok=True)
AP = os.path.join(DB, 'all_pitches.csv')
F_OLD = ['idx', 'unix_time', 'result', 'balls', 'strikes', 'pitcher_player', 'batter_player', 'game_no']
F_NEW = F_OLD + ['swing', 'swing_score']


def row(i, t, res='STRIKE', b=0, s=0, pp='U0003', bp='U0002', game_no=1):
    return {'idx': i, 'unix_time': f'{t:.3f}', 'result': res, 'balls': b, 'strikes': s,
            'pitcher_player': pp, 'batter_player': bp, 'game_no': game_no}


def read():
    with open(AP, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


# ① append_game：整個檔換掉（不附加）、欄位取聯集、同一場再放一次是換掉
db = P.PitcherDB(DB)
db.append_game('bbo_20261203_132000', [row(i, 1000 + i * 10) for i in range(1, 81)], F_OLD)
db.append_game('bbo_20261208_211801_1', [row(i, 5000 + i * 10) for i in range(1, 11)], F_NEW)
rs = read()
assert len(rs) == 90 and 'swing' in rs[0] and rs[0]['swing'] == '', (len(rs), list(rs[0]))
db.append_game('bbo_20261208_211801_1', [row(i, 5000 + i * 10) for i in range(1, 12)], F_NEW)
assert len(read()) == 91, len(read())
assert not os.path.exists(AP + '.tmp')

# ② 模擬 12/9 寫壞：前面一段被新的那場蓋掉、留下半行，後面又有那場剩下的球
with open(AP, encoding='utf-8-sig') as f:
    lines = f.read().splitlines(True)
new = [f'bbo_20261209_221135_1,{i},{9000 + i * 10:.3f},BALL,0,0,U0005,U0002,1,,\r\n' for i in range(1, 6)]
half = lines[45][len(lines[45]) // 2:]                 # 被蓋掉的最後一行剩下的後半段
bad = lines[:38] + new + [half] + lines[46:] + [f'bbo_20261209_221135_1,{i},{9000 + i * 10:.3f},BALL,0,0,U0005,U0002,1,,\r\n'
                                                for i in range(6, 9)]
bad += [bad[-1]]                                       # 重複一筆
with open(AP, 'w', encoding='utf-8-sig', newline='') as f:
    f.write(''.join(bad))
h, ok, broken = P.read_all_pitches(AP)
assert len(broken) == 1, broken
lost = {str(i) for i in range(38, 46)}                 # 12/3 那場 idx 38～45 不見了（lines[k] 是第 k 球）
have = {r['idx'] for r in ok if r['game'] == 'bbo_20261203_132000'}
assert not (lost & have) and '37' in have and '46' in have, sorted(have, key=int)[:50]

# 補的地方：12/3 那場自己的 pitches.csv 只有 idx 38～40（另一台電腦的紀錄只剩一部分）；
#           整理玩家的備份有全部，但玩家編號是合併前的（U0099 → U0002）
cap = os.path.join(paths.CAPTURES, 'bbo_20261203_132000')
os.makedirs(cap, exist_ok=True)
with open(os.path.join(cap, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=F_OLD)
    w.writeheader()
    w.writerows([row(i, 1000 + i * 10, res='BALL') for i in (38, 39, 40)])
bk = os.path.join(DB, 'players', '_merged_20261207_171018')
os.makedirs(bk)
with open(os.path.join(bk, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=['game'] + F_OLD)
    w.writeheader()
    w.writerows([dict(row(i, 1000 + i * 10, bp='U0099'), game='bbo_20261203_132000') for i in range(1, 81)])
with open(os.path.join(bk, 'merge_log.json'), 'w', encoding='utf-8') as f:
    json.dump({'time': '20261207_171018', 'mapping': {'U0099': 'U0002'}}, f)

dry = P.repair_all_pitches(DB, apply=False)
assert dry['bad'] == 1 and dry['dup'] == 1 and dry['restored'] == 8 and dry['changed'], dry
assert len(read()) == len(bad) - 1                     # apply=False 不動檔案
out = P.repair_all_pitches(DB)
assert out == dry, (out, dry)
rs = read()
g = [r for r in rs if r['game'] == 'bbo_20261203_132000']
assert [int(r['idx']) for r in g] == list(range(1, 81)), [r['idx'] for r in g]
by = {r['idx']: r for r in g}
assert by['38']['result'] == 'BALL' and by['41']['result'] == 'STRIKE'     # 38～40 用那場自己的紀錄，41～45 用備份
assert by['41']['batter_player'] == 'U0002', by['41']                       # 備份的編號照合併紀錄換掉
assert sum(1 for r in rs if r['game'] == 'bbo_20261209_221135_1') == 8
games = [r['game'] for r in rs]
assert games == sorted(games, key=lambda x: games.index(x)) and games.index('bbo_20261209_221135_1') > games.index('bbo_20261208_211801_1')
assert any(n.startswith('all_pitches.bak_') for n in os.listdir(DB))
assert P.repair_all_pitches(DB)['changed'] is False                         # 修好了再跑一次不會再動

# 沒有地方補：留著，回報少哪幾球
with open(AP, encoding='utf-8-sig') as f:
    lines = f.read().splitlines(True)
with open(AP, 'w', encoding='utf-8-sig', newline='') as f:
    f.write(''.join(l for l in lines if not l.startswith('bbo_20261208_211801_1,5,')))
out = P.repair_all_pitches(DB, apply=False)
assert out['missing'] == {'bbo_20261208_211801_1': [5]} and not out['changed'], out

# ③ 同一場有比賽當下和直播兩份 → 用比賽當下的；直播的時間晚 7.7 秒、每球再差一點點
random.seed(3)
seq = []
for i in range(60):
    seq.append((random.choice(['STRIKE', 'BALL', 'CONTACT']), random.randint(0, 3), random.randint(0, 2)))
live = [dict(row(i + 1, 20000 + i * 15.0 + random.uniform(0, 3), *seq[i]), game='bbo_20261208_211801_1',
             source='live', space='main') for i in range(60)]
vid = []
for i in range(60):
    if i == 30:
        continue                                        # 直播少讀一球
    v = dict(row(i + 1, live[i]['unix_time'] and float(live[i]['unix_time']) + 7.7 + random.uniform(-0.2, 0.4), *seq[i]),
             game='bbo_20261208_211531_1', source='video_own', space='own-x', swing='1' if i % 2 else '0',
             swing_score='45' if i % 2 else '20', box_cu='0.40')
    vid.append(v)
vid.append(dict(row(99, 20000 + 60 * 15 + 600, 'BALL'), game='bbo_20261208_211531_1', source='video_own', space='own-x'))
other = [dict(row(i, 90000 + i * 15.0), game='bbo_20261206_220809_1', source='video_own', space='own-x') for i in range(1, 21)]
rows = store.drop_video_dups(live + vid + other)
src = [r['source'] for r in rows]
assert src.count('live') == 60 and src.count('video_own') == 1 + 20, (src.count('live'), src.count('video_own'))
assert len(store.LAST_DUPS) == 1 and abs(store.LAST_DUPS[0][2] - 7.8) < 0.4, store.LAST_DUPS
filled = [r for r in rows if r.get('swing_src') == 'video']
assert len(filled) >= 55 and all(r['box_cu'] == '0.40' for r in filled), len(filled)
# 只有一小段對得上（不到一半）→ 不當同一場
half_live = [dict(r) for r in live[:8]]
assert len(store.drop_video_dups(half_live + [dict(v) for v in vid])) == 8 + len(vid)
print('all_pitches 測試通過：整個檔換掉、修壞掉的半行／重複／少掉的球（那場紀錄＋整理玩家備份）、同一場兩份只算一次')
