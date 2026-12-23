# -*- coding: utf-8 -*-
"""SQLite 資料庫（engine/store.py）的測試：假的平常比賽資料庫＋假的影片場次，
確認放進去、重放會換掉、兩台電腦的檔合起來用最新的、影片的編號接到平常比賽的編號（年份不同、卡色不同不能接）、
影片資料庫自己的重複投手卡合併（天氣圖示、年份不同不合）、別人的影片預設不算。GitHub Actions 每次跑（python tests/test_store.py）。"""
import csv
import json
import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_store_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import paths  # noqa: E402
import store  # noqa: E402
import pitcherdb as P  # noqa: E402
from bbo_collector import PitchTracker  # noqa: E402

COLORS = {'紫': (190, 40, 120), '紅': (50, 40, 200)}


def bar(year, name, color, blur=0.0, dx=0, icon='sun'):
    """假的投手名字條（BAR_BOX 大小）：年份兩個數字分開畫（中間留空），再畫名字；最右邊畫天氣圖示"""
    w, h = P.BAR_BOX[2] - P.BAR_BOX[0], P.BAR_BOX[3] - P.BAR_BOX[1]
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = COLORS[color]
    x = P.NAME_BOX[0] - P.BAR_BOX[0] + 4 + dx
    y = 16
    f = cv2.FONT_HERSHEY_SIMPLEX
    if year:
        cv2.putText(img, year[0], (x, y), f, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(img, year[1], (x + 9, y), f, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        x += 24
    cv2.putText(img, name, (x, y), f, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    cx, cy = w - 11, h // 2
    if icon == 'sun':
        cv2.circle(img, (cx, cy), 5, (80, 200, 255), -1)
    else:   # 雨：傘（上半圓＋柄）
        cv2.ellipse(img, (cx, cy - 1), (6, 5), 0, 180, 360, (255, 230, 200), -1)
        cv2.line(img, (cx, cy - 1), (cx, cy + 6), (255, 230, 200), 1)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    return img


def make_db(folder, cards, players):
    os.makedirs(os.path.join(folder, 'pitchers'), exist_ok=True)
    meta = {}
    for pid, (year, name, color, nm, blur, *icon) in cards.items():
        cv2.imwrite(os.path.join(folder, 'pitchers', f'{pid}_bar.png'),
                    bar(year, name, color, blur, dx=1 if blur else 0, icon=icon[0] if icon else 'sun'))
        meta[pid] = {'name': nm, 'color': color, 'games': [], 'pitches': 0}
    with open(os.path.join(folder, 'pitchers.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False)
    pf = os.path.join(folder, 'players', 'pitchers')
    os.makedirs(pf, exist_ok=True)
    pm = {}
    for uid, seed in players.items():
        rng = np.random.default_rng(seed)
        m = (rng.random((17, 120)) > 0.75).astype(np.uint8)
        cv2.imwrite(os.path.join(pf, f'{uid}_mask.png'), m * 255)
        pm[uid] = {'name': '', 'games': [], 'pitches': 0}
    with open(os.path.join(folder, 'players', 'pitchers.json'), 'w', encoding='utf-8') as f:
        json.dump(pm, f)


# 平常比賽的資料庫：有名字的卡（年份 0～9 都有，當數字樣板）
main = paths.DB
make_db(main, {
    'P0001': ('17', 'ABCDEF', '紫', '17 ABCDEF', 0), 'P0002': ('18', 'ABCDEF', '紫', '18 ABCDEF', 0),
    'P0003': ('20', 'KLMNO', '紅', '20 KLMNO', 0), 'P0004': ('34', 'QRSTU', '紅', '34 QRSTU', 0),
    'P0005': ('56', 'VWXYZ', '紅', '56 VWXYZ', 0), 'P0006': ('89', 'HIJKL', '紅', '89 HIJKL', 0),
    'P0007': ('', 'NOYEAR', '紅', 'NOYEAR', 0),
}, {'U0001': 1, 'U0002': 2})
with open(os.path.join(main, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=['game'] + PitchTracker.FIELDS, extrasaction='ignore')
    w.writeheader()
    w.writerow({'game': 'bbo_20261201_200000', 'idx': 1, 'unix_time': 1, 'result': 'STRIKE', 'pitcher_id': 'P0001',
                'pitcher_player': 'U0001', 'batter_player': 'U0002', 'game_no': 1})

# 影片的資料庫：同一張卡（糊一點、偏一格）、別的年份、別的卡色、沒有年份的；玩家一個跟 U0001 一樣、一個沒看過
vdb = os.path.join(paths.DATA, 'video', 'db_own')
make_db(vdb, {
    'P0001': ('17', 'ABCDEF', '紫', '', 0.7),     # → main P0001（不是只差一個數字的 P0002）
    'P0002': ('19', 'ABCDEF', '紫', '', 0.7),     # 19 年：平常比賽的資料庫沒有 → 不接
    'P0003': ('17', 'ABCDEF', '紅', '', 0.7),     # 卡色不一樣 → 不接
    'P0004': ('', 'NOYEAR', '紅', '', 0.7),       # 沒有年份 → main P0007
    # 影片資料庫自己重複的：
    'P0005': ('19', 'ABCDEF', '紫', '', 1.1),     # 跟 P0002 同一張（另一部直播比較糊）→ 合到 P0002
    'P0006': ('19', 'ABCDEF', '紫', '', 0.7, 'rain'),   # 天氣圖示不一樣 → 不是同一張卡
    'P0008': ('', 'NOYEAR', '紅', '', 1.1),       # 跟 P0004 同一張 → 也接到 main P0007
}, {'U0001': 1, 'U0002': 99})


def video_game(name, kind, rows, epoch=1000.0):
    gd = os.path.join(paths.DATA, 'video', 'captures', name)
    os.makedirs(gd, exist_ok=True)
    with open(os.path.join(gd, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'version': 'test', 'video': {'kind': kind, 'file': f'{name}.mp4', 'epoch': epoch},
                   'db_folder': os.path.join(paths.DATA, 'video', f'db_{kind}')}, f)
    with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=PitchTracker.FIELDS, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    return gd


def r(i, pid, pp='U0001', bp='U0002', game_no=1, t=None):
    return {'idx': i, 'unix_time': 1000 + (t if t is not None else i * 10), 'result': 'BALL', 'pitch': '四縫線',
            'pitcher_id': pid, 'pitcher_player': pp, 'batter_player': bp, 'game_no': game_no}


g1 = video_game('bbo_20261130_200000', 'own',
                [r(1, 'P0001'), r(2, 'P0002'), r(3, 'P0003', game_no=2), r(4, 'P0004', game_no=2),
                 r(5, 'P0005', game_no=2), r(6, 'P0006', game_no=2), r(7, 'P0008', game_no=2)])
ids = store.import_game(g1)
assert ids == ['bbo_20261130_200000_1', 'bbo_20261130_200000_2'], ids
ids = store.import_game(g1)        # 重放一次：換掉，不會變兩份
# 影片資料庫自己重複的投手卡：組裡有一張接到平常比賽的 → 整組接過去；都沒接上 → 接到組裡最小的編號；接到兩個不同的 → 不動
sl = {x[0]: x[1] for x in store.self_link_cards(vdb, {'P0004': 'P0007'}, 'sp')}
assert sl == {'P0005': 'sp:P0002', 'P0008': 'P0007'}, sl          # P0006（天氣圖示）、P0001（年份 17／19）不合
assert store.self_link_cards(vdb, {'P0002': 'P0010', 'P0005': 'P0011', 'P0004': 'P0007', 'P0008': 'P0007'}, 'sp') == []
(c, nc), (u, nu), m = store.link(vdb)
assert (c, nc) == (3, 7), (c, nc)      # P0001→P0001、P0004→P0007、P0008→P0007
assert (u, nu) == (1, 2), (u, nu)
assert m == 1, m                       # P0005 → P0002

rows = store.load()
live = [x for x in rows if x['source'] == 'live']
vid = {x['pitcher_id']: x for x in rows if x['source'] == 'video_own'}
assert len(live) == 1 and len(vid) == 7, (len(live), len(vid))
space = store.space_of(vdb)
assert space.startswith('own-'), space
assert vid['P0001']['card'] == 'P0001', vid['P0001']['card']                 # 接上
assert vid['P0002']['card'] == f'{space}:P0002', vid['P0002']['card']       # 19 年不能接到 17／18
assert vid['P0003']['card'] == f'{space}:P0003', vid['P0003']['card']       # 卡色不同
assert vid['P0004']['card'] == 'P0007', vid['P0004']['card']                 # 沒年份的名字
assert vid['P0005']['card'] == f'{space}:P0002', vid['P0005']['card']       # 影片裡重複的：合到 P0002
assert vid['P0006']['card'] == f'{space}:P0006', vid['P0006']['card']       # 天氣圖示不同 → 不合
assert vid['P0008']['card'] == 'P0007', vid['P0008']['card']                 # 合到 P0004 → 平常比賽的 P0007
assert vid['P0001']['pitcher_u'] == 'U0001' and vid['P0001']['batter_u'] == f'{space}:U0002'

# 別人的影片：預設不算
vdb2 = os.path.join(paths.DATA, 'video', 'db_other')
make_db(vdb2, {}, {})
g2 = video_game('bbo_20261130_210000', 'other', [r(1, 'P0001')])
store.import_game(g2)
assert not [x for x in store.load() if x['source'] == 'video_other']
assert len([x for x in store.load(include_other=True) if x['source'] == 'video_other']) == 1

# 另一台電腦的檔：同一場比較舊 → 用這台（新的）；那台才有的場次也要讀得到
other = os.path.join(store.store_dir(), 'bbo_OTHERPC.sqlite')
shutil.copy(store.store_path(), other)
import sqlite3  # noqa: E402
con = sqlite3.connect(other)
con.execute('UPDATE games SET imported_at = 1')
con.execute("UPDATE pitches SET data = json_set(data, '$.pitch', '舊的')")
con.execute("INSERT INTO games VALUES ('bbo_x_only', 'video_own', ?, '', 0, 1, '', '', 0, 5, 'OTHERPC')", (space,))
con.execute("INSERT INTO pitches (game_id, idx, data) VALUES ('bbo_x_only', 1, ?)",
            (json.dumps({'idx': '1', 'pitcher_id': 'P0001', 'pitch': '滑球'}),))
con.commit()
con.close()
rows = store.load()
assert all(x.get('pitch') != '舊的' for x in rows), '兩台電腦都有的場次要用最後放進去的'
assert any(x['game'] == 'bbo_x_only' and x['card'] == 'P0001' for x in rows), '別台電腦才有的場次也要讀得到'
# 不算的場次（例如俱樂部模式）：給場次資料夾名字，分出來的每一場都不算；include 恢復
n_all = len(store.load())
store.set_excluded(['bbo_20261130_200000'], '俱樂部模式')
assert not [x for x in store.load() if str(x.get('game', '')).startswith('bbo_20261130_200000')]
assert len(store.load()) == n_all - 7 and len(store.load(include_excluded=True)) == n_all
assert store.main(['include', 'bbo_20261130_200000']) == 0 and len(store.load()) == n_all
# v2.0.64：球速少讀開頭的「1」（47.2）→ 讀的時候補回 147.2（原本的放 speed_raw）；14.3（少中間的數字）、正常的不動
import labels  # noqa: E402
assert labels.fix_speed('47.2') == '147.2' and labels.fix_speed(65.3) == 165.3 and labels.fix_speed(99.9) == 199.9
assert labels.fix_speed('14.3') == '14.3' and labels.fix_speed('155.0') == '155.0' and labels.fix_speed('') == '' and labels.fix_speed(None) is None
_sr = [{'speed': '47.2'}, {'speed': '14.3'}, {'speed': '152.0'}, {'speed': ''}]
assert labels.apply_speed_rows(_sr) == 2 and _sr[0] == {'speed': '147.2', 'speed_raw': '47.2'} and _sr[1] == {'speed': '', 'speed_raw': '14.3'}   # 14.3＝少讀一個數字 → 當作沒讀到（v2.0.83）
_ap = os.path.join(main, 'all_pitches.csv')
with open(_ap, encoding='utf-8-sig') as f:
    _rows = list(csv.DictReader(f))
_g0 = _rows[0]['game']
_rows[0]['speed'] = '47.2'
with open(_ap, 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(_rows[0]))
    w.writeheader()
    w.writerows(_rows)
_fx = [x for x in store.load() if x.get('speed_raw') == '47.2']
assert len(_fx) == 1 and _fx[0]['speed'] == '147.2' and _fx[0]['game'] == _g0, '以前記的 47.2 讀的時候要補成 147.2'
# v2.0.64：平常比賽資料庫自己的重複投手卡（同選手的卡裡：卡色、名字條、天氣圖示、年份一樣，球種表也對得上 → 合成同一張）
mf = os.path.join(TMP, 'merge_db')
os.makedirs(os.path.join(mf, 'pitchers'), exist_ok=True)
for pid, args in {'P0001': ('17', 'Shelby', '紫', 0.0), 'P0046': ('17', 'Shelby', '紫', 0.8),
                  'P0072': ('18', 'Shelby', '紫', 0.0), 'P0099': ('17', 'Shelby', '紫', 0.0),
                  'P0100': ('17', 'Shelby', '紅', 0.0)}.items():
    cv2.imwrite(os.path.join(mf, 'pitchers', f'{pid}_bar.png'), bar(args[0], args[1], args[2], blur=args[3]))
menu_a, menu_b = '四縫線:極上|S-曲球:上|測試球:最上', '四縫線:極上|S-曲球:上|別的球:超上'
with open(os.path.join(mf, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=['game', 'idx', 'pitcher_id', 'pit_menu', 'pitch'])
    w.writeheader()
    for i, (pid, m) in enumerate([('P0001', menu_a), ('P0046', menu_a), ('P0072', menu_a), ('P0099', menu_b), ('P0100', menu_a)]):
        w.writerow({'game': 'bbo_20261214_200000', 'idx': i + 1, 'pitcher_id': pid, 'pit_menu': m, 'pitch': '四縫線'})
fam = {p: [q for q in ('P0001', 'P0046', 'P0072', 'P0099', 'P0100') if q != p] for p in ('P0001', 'P0046', 'P0072', 'P0099', 'P0100')}
mp = store.update_card_merge(mf, family=fam)
assert mp == {'P0046': 'P0001'}, mp        # 糊一點的同一張合；年份不同（18）、球種表不一樣、卡色不一樣的都不合
mj = json.load(open(os.path.join(mf, store.MERGE_FILE), encoding='utf-8'))
assert mj['vetoed_by_menu'] and mj['vetoed_by_menu'][0][:2] in (['P0001', 'P0099'], ['P0046', 'P0099']), mj
rows_m = store.load(mf)
assert {r['pitcher_id']: r['card'] for r in rows_m} == {'P0001': 'P0001', 'P0046': 'P0001', 'P0072': 'P0072', 'P0099': 'P0099', 'P0100': 'P0100'}
mj['off'] = True
json.dump(mj, open(os.path.join(mf, store.MERGE_FILE), 'w', encoding='utf-8'))
assert store.card_merge(mf) == {} and [r['card'] for r in store.load(mf) if r['pitcher_id'] == 'P0046'] == ['P0046'], '--off 就不用'
assert store.menus_compatible([('四縫線', '極上'), ('?', '上')], [('四縫線', '極上'), ('滑球', '上')])
print('資料庫（SQLite）測試通過：' + '；'.join(store.stats()))
