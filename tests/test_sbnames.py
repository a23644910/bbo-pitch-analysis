# -*- coding: utf-8 -*-
"""1v1 記分板上的玩家名字（S 編號，engine/sbnames.py）＋整理玩家（tools/merge_players.py）的 1v1 部分。
2026-12-10：桌機（Windows 放大 1.75 倍）上打擊那一方的名字底色會變藍，舊讀法（V>200、S<60）藍底的字被吃掉一大半
→ KDBear 打擊時 S0009、投球時 S0011，筆電存的 S0002 也認不回來；糊掉的 Away Team／Home Team 被當成玩家（S0007、S0008）。
  python tests/test_sbnames.py
"""
import csv
import json
import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_sbn_')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))

import paths  # noqa: E402
import pitcherdb as P  # noqa: E402
import sbnames as SN  # noqa: E402
import merge_players as MP  # noqa: E402

DARK = (39, 35, 36)        # 名字那行平常的底色（BGR）
BLUE = (179, 89, 18)       # 打擊那一方的底色
fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info else ''))
    if not ok:
        fails.append(name)


def board(away, home, away_bg=BLUE, home_bg=DARK, scale=1.0):
    """畫一個 1v1 記分板。scale 1.75 ＝ 桌機：遊戲照 1 倍畫，Windows 把整個畫面拉大 1.75 倍（遊戲不支援高 DPI），
    收集器再縮回 361x85 讀 → 字變糊"""
    im = np.zeros((SN.SB_H, SN.SB_W, 3), np.uint8)
    im[:] = (60, 52, 48)
    for name, bg, (x1, y1, x2, y2) in ((away, away_bg, SN.ROWS['away']), (home, home_bg, SN.ROWS['home'])):
        cv2.rectangle(im, (70, y1 - 2), (200, y2 + 1), bg, -1)
        if name:
            cv2.putText(im, name, (x1 + 3, y2 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    if scale != 1.0:
        big = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        im = cv2.resize(big, (SN.SB_W, SN.SB_H), interpolation=cv2.INTER_AREA)
    return im


def ncc(a, b):
    if a is None or b is None:   # 讀不到名字（舊讀法在糊的藍底會這樣）
        return 0.0
    return float(cv2.matchTemplate(a['mask_pad'].astype(np.float32), b['mask'].astype(np.float32),
                                   cv2.TM_CCOEFF_NORMED).max())


print('① 同一個名字：藍底（打擊）跟黑底（投球）讀出來一樣')
for sc in (1.0, 1.75):
    r_blue = SN.read_names(board('KDBear', 'Zephyr', BLUE, DARK, sc))['away']
    r_dark = SN.read_names(board('KDBear', 'Zephyr', DARK, BLUE, sc))['away']
    s = ncc(r_blue, r_dark)
    check(f'{sc} 倍：藍底 vs 黑底 ≥0.95', s >= 0.95, f'{s:.3f}')

print('② 沒有記分板的畫面（亮的天空、選單）不當成名字')
sky = np.full((SN.SB_H, SN.SB_W, 3), (200, 196, 190), np.uint8)
sky[:, :, 0] += np.linspace(0, 20, SN.SB_W).astype(np.uint8)[None, :]
rd = SN.read_names(sky)
check('兩行都沒有名字', rd['away'] is None and rd['home'] is None)

print('③ 筆電（清楚）存的編號，桌機（糊、藍底黑底都有）認得回來；不同人建新的')
d1 = os.path.join(paths.DB, 'players1v1')
db = P.PitcherDB(d1, prefix='S')
check('S 編號用模糊比法', db.soft)
laptop = SN.read_names(board('KDBear', 'Zephyr', BLUE, DARK, 1.0))
kd = db.add(laptop['away'])
rk = db.add(laptop['home'])
db.meta[kd]['name'] = 'KDBear'
db.save()
nt = SN.NameTracker(P.PitcherDB(d1, prefix='S'), every=0)
seq = [(BLUE, DARK)] * 3 + [(DARK, BLUE)] * 3 + [(BLUE, DARK)] * 2
ids = []
for t, (ab, hb) in enumerate(seq):
    nt.update(t * 2.0, board('KDBear', 'Zephyr', ab, hb, 1.75), {'visible': True})
    ids.append(dict(nt.pid))
check('KDBear 打擊、投球都是同一個編號', all(x['away'] == kd for x in ids), str([x['away'] for x in ids]))
check('對手也是', all(x['home'] == rk for x in ids[1:]), str([x['home'] for x in ids]))
check('沒有建新編號', sorted(nt.db.meta) == sorted([kd, rk]), str(sorted(nt.db.meta)))
for t in range(4):
    nt.update(100 + t * 2.0, board('KDBear', 'Xenomorph', BLUE, DARK, 1.75), {'visible': True})
check('新的對手建新編號', nt.pid['home'] not in (None, kd, rk) and len(nt.db.meta) == 3, str(nt.pid))

print('④ 舊讀法存的名字樣子：用名字條圖照新讀法重做（只換記憶體，不改檔）')
d2 = tempfile.mkdtemp(prefix='bbo_sbn_old_')
db2 = P.PitcherDB(d2, prefix='S')
old = laptop['away']
hsv = cv2.cvtColor(old['bar'], cv2.COLOR_BGR2HSV)
old_mask = ((hsv[..., 2] > 200) & (hsv[..., 1] < 60)).astype(np.uint8)[2:-2, 4:]
pid = db2.add(dict(old, mask=old_mask))
mp = os.path.join(d2, 'pitchers', f'{pid}_mask.png')
before = open(mp, 'rb').read()
db3 = P.PitcherDB(d2, prefix='S')
n = SN.refresh_refs(db3)
check('重做了 1 個', n == 1)
check('跟現在讀到的一樣', np.array_equal(db3.refs[pid], laptop['away']['mask']))
check('檔案沒改', open(mp, 'rb').read() == before)

print('⑤ 整理玩家：1v1 拆開的合回去；同一場不同行的不合；可以回復')
dbf = paths.DB
shutil.rmtree(d1)
db = P.PitcherDB(d1, prefix='S')
s1 = db.add(SN.read_names(board('KDBear', 'Zephyr', DARK, DARK, 1.0))['away'])      # 筆電：KDBear
db.meta[s1]['name'] = 'KDBear'
s_opp = db.add(SN.read_names(board('KDBear', 'Zephyr', DARK, DARK, 1.0))['home'])   # 對手
s_bat = db.add(SN.read_names(board('KDBear', 'Zephyr', BLUE, DARK, 1.75))['away'])  # 桌機打擊（藍底）
s_pit = db.add(SN.read_names(board('KDBear', 'Zephyr', DARK, BLUE, 1.75))['away'])  # 桌機投球（黑底）
s_twin = db.add(SN.read_names(board('Zephyr', 'KDBear', DARK, DARK, 1.0))['home'])  # 名字一樣、但同一場在另一行
db.save()
F = ['game', 'idx', 'batting', 'pitcher_side', 'pitcher_player', 'batter_player']
rows = [
    {'game': 'bbo_20261210_123202', 'idx': 1, 'batting': 'away', 'pitcher_side': 'opp', 'pitcher_player': s_opp, 'batter_player': s_bat},
    {'game': 'bbo_20261210_123202', 'idx': 2, 'batting': 'home', 'pitcher_side': 'me', 'pitcher_player': s_pit, 'batter_player': s_opp},
    {'game': 'bbo_20261203_132000', 'idx': 1, 'batting': 'away', 'pitcher_side': 'opp', 'pitcher_player': s_opp, 'batter_player': s1},
    # s_twin：跟 s1 同一場、在主隊那行 → 一定是不同人
    {'game': 'bbo_20261203_132000', 'idx': 2, 'batting': 'home', 'pitcher_side': 'me', 'pitcher_player': s1, 'batter_player': s_twin},
]
ap = os.path.join(dbf, 'all_pitches.csv')
with open(ap, 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=F)
    w.writeheader()
    w.writerows(rows)
orig = open(ap, 'rb').read()
meta, masks, merges, blocked = MP.plan(dbf, 'players1v1', 'S')
check('KDBear 三個編號合成一個', (s1, sorted([s_bat, s_pit])) in merges, str(merges))
check('同一場另一行的不合', not any(s_twin in o or t == s_twin for t, o in merges) and blocked, str(blocked))
check('2v2 資料夾沒有也不會出錯', MP.plan(dbf, 'players', 'U')[2] == [])
bks, mapping, changed = MP.apply(dbf, [('players1v1', meta, masks, merges)])
with open(ap, encoding='utf-8-sig') as f:
    after = list(csv.DictReader(f))
check('all_pitches.csv 換成合併後的編號', after[0]['batter_player'] == s1 and after[1]['pitcher_player'] == s1, str(changed))
log = json.load(open(os.path.join(bks[0], 'merge_log.json'), encoding='utf-8'))
check('紀錄合併了哪些', log['mapping'] == {s_bat: s1, s_pit: s1})
check('補球用的對照表讀得到 1v1 的合併', any(m[2].get(s_bat) == s1 for m in P._merge_maps(dbf)))
MP.undo(dbf)
check('回復後 all_pitches.csv 一樣', open(ap, 'rb').read() == orig)
check('回復後編號都在', sorted(json.load(open(os.path.join(d1, 'pitchers.json'), encoding='utf-8'))) ==
      sorted([s1, s_opp, s_bat, s_pit, s_twin]))

print('⑥ 從那場自己的紀錄補球：之後的整理玩家也要換編號（之前的不換）')
cap = tempfile.mkdtemp(prefix='bbo_sbn_cap_')
os.makedirs(os.path.join(cap, 'bbo_20261210_123202'))
with open(os.path.join(cap, 'bbo_20261210_123202', 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=F[1:])
    w.writeheader()
    w.writerows({k: v for k, v in r.items() if k != 'game'} for r in rows[:2])
fake = tempfile.mkdtemp(prefix='bbo_sbn_mm_')
for stamp, mp_ in (('_merged_20261209_000000', {s_opp: 'S9998'}), ('_merged_20261211_000000', {s_bat: s1})):
    os.makedirs(os.path.join(fake, 'players1v1', stamp))
    json.dump({'mapping': mp_}, open(os.path.join(fake, 'players1v1', stamp, 'merge_log.json'), 'w', encoding='utf-8'))
src = P._restore_sources(fake, {'bbo_20261210_123202'}, cap)
r1 = src.get(('bbo_20261210_123202', '1'), {})
check('比賽之後的合併有換', r1.get('batter_player') == s1, str(r1))
check('比賽之前的合併不換', r1.get('pitcher_player') == s_opp, str(r1))

print('⑦ 2v2 記分板上的「Away Team／Home Team」：程式自己認得（不用在資料庫裡標），不當成玩家')
import glob  # noqa: E402
n_lab = n_row = 0
for f in sorted(glob.glob(os.path.join(ROOT, 'tests', 'baseline', 'scoreboards', '*', '*.png'))):
    rd = SN.read_names(cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR))
    for side in ('away', 'home'):
        if rd[side] is not None:
            n_row += 1
            n_lab += SN.is_team_label(rd[side])
check('12/5 桌機 1.75 倍的記分板：每一行都認得是隊名', n_row >= 500 and n_lab == n_row, f'{n_lab}/{n_row}')
pl = SN.read_names(board('KDBear', 'Zephyr', BLUE, DARK, 1.75))
check('玩家名字不是隊名', not SN.is_team_label(pl['away']) and not SN.is_team_label(pl['home']))
d4 = tempfile.mkdtemp(prefix='bbo_sbn_lab_')
nt4 = SN.NameTracker(P.PitcherDB(d4, prefix='S'), every=0)    # 讀直播用的新資料庫：沒有標隊名
f0 = sorted(glob.glob(os.path.join(ROOT, 'tests', 'baseline', 'scoreboards', '*', '*.png')))[0]
for t in range(4):
    nt4.update(t * 2.0, cv2.imdecode(np.fromfile(f0, np.uint8), cv2.IMREAD_COLOR), {'visible': True})
check('新的資料庫也不會把隊名建成玩家', nt4.team_label and not nt4.db.meta and nt4.pid == {'away': None, 'home': None},
      str(sorted(nt4.db.meta)))

print()
if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
