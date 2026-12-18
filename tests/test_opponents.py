# -*- coding: utf-8 -*-
"""對手檔案（engine/opponents.py＋手機 HUD 的「對手」頁資料）的測試：假的直播資料庫＋假的比賽當下資料庫。
- 直播的球放進 SQLite 後，HUD 讀以前的球會算到（source=video_own，src='v'）
- 比賽中才第一次遇到的投手卡／玩家（直播裡還沒接上編號）：當下比名字條，直播的球改算到比賽當下的編號
- 天氣圖示不同的卡不能接；profile 的招牌球、第一球、兩好球後算對
GitHub Actions 每次跑（python tests/test_opponents.py）。"""
import csv
import json
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_opp_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import paths  # noqa: E402
import store  # noqa: E402
import opponents  # noqa: E402
import pitcherdb as P  # noqa: E402
from bbo_collector import PitchTracker  # noqa: E402

RED = (50, 40, 200)


def bar(year, name, blur=0.0, icon='sun'):
    """假的投手名字條：年份兩個數字分開畫、名字、最右邊天氣圖示"""
    w, h = P.BAR_BOX[2] - P.BAR_BOX[0], P.BAR_BOX[3] - P.BAR_BOX[1]
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = RED
    x, f = P.NAME_BOX[0] - P.BAR_BOX[0] + 4 + (1 if blur else 0), cv2.FONT_HERSHEY_SIMPLEX
    if year:
        cv2.putText(img, year[0], (x, 16), f, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(img, year[1], (x + 9, 16), f, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
        x += 24
    cv2.putText(img, name, (x, 16), f, 0.45, (255, 255, 255), 1, cv2.LINE_AA)
    cx, cy = w - 11, h // 2
    if icon == 'sun':
        cv2.circle(img, (cx, cy), 5, (80, 200, 255), -1)
    else:
        cv2.ellipse(img, (cx, cy - 1), (6, 5), 0, 180, 360, (255, 230, 200), -1)
        cv2.line(img, (cx, cy - 1), (cx, cy + 6), (255, 230, 200), 1)
    return cv2.GaussianBlur(img, (0, 0), blur) if blur else img


def name_mask(seed):
    return (np.random.default_rng(seed).random((17, 120)) > 0.75).astype(np.uint8)


def write_db(folder, cards, players):
    os.makedirs(os.path.join(folder, 'pitchers'), exist_ok=True)
    meta = {}
    for pid, args in cards.items():
        cv2.imwrite(os.path.join(folder, 'pitchers', f'{pid}_bar.png'), bar(*args))
        meta[pid] = {'name': '', 'color': '紅', 'games': [], 'pitches': 0}
    with open(os.path.join(folder, 'pitchers.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False)
    pf = os.path.join(folder, 'players', 'pitchers')
    os.makedirs(pf, exist_ok=True)
    for uid, seed in players.items():
        cv2.imwrite(os.path.join(pf, f'{uid}_mask.png'), name_mask(seed) * 255)
    with open(os.path.join(folder, 'players', 'pitchers.json'), 'w', encoding='utf-8') as f:
        json.dump({u: {'name': '', 'games': [], 'pitches': 0} for u in players}, f)


# 直播的資料庫：對手 U0002 用 P0001（17 ABCDEF，晴）投了 20 球；P0002 是同名同年份但天氣不同的另一張卡
vdb = os.path.join(paths.DATA, 'video', 'db_own')
write_db(vdb, {'P0001': ('17', 'ABCDEF', 0.8), 'P0002': ('17', 'ABCDEF', 0.8, 'rain')}, {'U0001': 1, 'U0002': 2})
gd = os.path.join(paths.DATA, 'video', 'captures', 'bbo_20261206_220000')
os.makedirs(gd)
with open(os.path.join(gd, 'meta.json'), 'w', encoding='utf-8') as f:
    json.dump({'version': 'test', 'video': {'kind': 'own', 'file': 'x.mp4', 'epoch': 0}, 'db_folder': vdb}, f)
rows = []
seq = [('A球', 0, 0, 0.5, 0.5), ('B球', 0, 1, 1.4, 0.5), ('A球', 1, 1, 0.5, 0.2), ('C球', 1, 2, 0.5, 1.5),
       ('C球', 2, 2, -0.4, 0.5)]
for i in range(20):
    k, b, s, u, v = seq[i % 5]
    rows.append({'idx': i + 1, 'unix_time': 1000 + i * 20, 'result': 'BALL' if u < 0 or u > 1 or v > 1 else 'STRIKE',
                 'pitch': k, 'balls': b, 'strikes': s, 'zone_u': u, 'zone_v': v, 'loc_source': 'mark',
                 'pitcher_id': 'P0001' if i < 16 else 'P0002', 'pitcher_player': 'U0002', 'batter_player': 'U0001',
                 'pitcher_side': 'opp', 'mode': 'multi', 'game_no': 1})
with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=PitchTracker.FIELDS, extrasaction='ignore')
    w.writeheader()
    w.writerows(rows)
store.import_game(gd)
(c, _), (u, _), m = store.link(vdb)     # 比賽當下的資料庫還是空的：都接不上
assert (c, u, m) == (0, 0, 0), (c, u, m)

# 之後比賽當下才遇到：P0005＝直播的 P0001（清楚的）、U0007＝直播的 U0002
write_db(paths.DB, {'P0005': ('17', 'ABCDEF', 0)}, {'U0007': 2, 'U0008': 3})
from hud_server import HudServer  # noqa: E402
live = [{'idx': 1, 'result': 'STRIKE', 'pitch': 'A球', 'balls': 0, 'strikes': 0, 'pitcher_id': 'P0005',
         'pitcher_player': 'U0007', 'game_no': 1}]
hud = HudServer(P.PitcherDB(paths.DB), live, port=0)
assert hud.matcher, '有直播資料庫的電腦要能當下比對'
sb = {'visible': True, 'batting': 'home', 'balls': 0, 'strikes': 0, 'outs': 0, 'inning': 1, 'half': '上'}
hud.update(sb, 'P0005', {'me_side': 'home', 'home': [], 'away': []}, 'U0007', 'R', ['U0007', 'U0008'])
d = json.loads(hud._payload())
assert d['learn'] is None, d['learn']                                  # 還在比賽：沒有學習那條
v0 = hud.v
hud.set_learn({'state': 'running', 'step': 'Gemini 判讀', 'sec': 3, 'summary': ''})
hud.set_learn({'state': 'running', 'step': 'Gemini 判讀', 'sec': 4, 'summary': ''})
assert hud.v == v0 + 1, (v0, hud.v)                                   # 秒數變不換版本號（手機自己往上加），換步驟才換
assert json.loads(hud._payload())['learn']['step'] == 'Gemini 判讀'
hud.set_learn({'state': 'done', 'step': '', 'sec': 70, 'summary': '出手判斷沒換'})
assert hud.v == v0 + 2 and json.loads(hud._payload())['learn']['state'] == 'done'
hud.learn = None
hud.v += 1
d = json.loads(hud._payload())
vids = [p for p in d['pitches'] if p.get('src') == 'v']
assert len(vids) == 20, len(vids)                                      # 這個人在直播投的 20 球都算進來
assert sum(1 for p in vids if p['c'] == 'P0005') == 16, [p['c'] for p in vids]   # 同一張卡接上；天氣不同的那張不接
assert all(p['pl'] == 'U0007' for p in vids)
o1, o2 = d['opps']
assert (o1['id'], o1['games'], o1['n'], o1['n_now'], o1['n_video']) == ('U0007', 1, 20, 1, 20), o1
assert o1['last'] == '12/06', o1['last']
assert [c['c'] for c in o1['cards']][0] == 'P0005' and o1['cards'][0]['n'] == 17, o1['cards']
assert o1['mix'][0] == ['A球', 43] and o1['mix_n'] == 21, o1['mix']   # A 9 球（含這場 1 球）／21
assert o1['first']['mix'] == [['A球', 100]] and o1['first']['zone'] is None, o1['first']   # 有落點的只有 4 球：不算比例
assert o1['zone'] == 40, o1['zone']                                     # 20 球有落點，8 球在好球帶內
assert o1['two']['mix'] == [['C球', 100]] and o1['two']['zone'] == 0, o1['two']   # 兩好球都是好球帶外的 C球
assert (o2['id'], o2['n'], o2['n_now']) == ('U0008', 0, 0), o2                      # 第一次遇到
pr = d['pred']                                                         # 預測下一球（P4）：0-0，這張卡以前 16＋1 球
assert pr['group'] == 'first' and pr['n_card'] == 17 and pr['mix'][0][0] == 'A球' and 0 <= pr['zone_in'] <= 100, pr
# 打擊框（P3-2）：打者頁＋對手頁的「框」
bp = opponents.box_profile([{'box_cu': '0.60', 'box_cv': '0.40', 'box_color': 'white'}] * 3 +
                           [{'box_cu': '0.39', 'box_cv': '0.60', 'box_color': 'yellow'}, {'box_cu': ''}])
assert bp['n'] == 4 and bp['grid'][0][2] == 3 and bp['grid'][2][0] == 1, bp
assert bp['top'][0] == ['右上', 75] and bp['small'] == 1 and bp['avoid'] == '左下', bp
assert opponents.box_profile([{'box_cu': '0.5', 'box_cv': '0.4'}])['avoid'] == '左下'      # 框在正上 → 投下面的角
assert [opponents.cell_name(c, rr) for rr in range(3) for c in range(3)] == \
    ['左上', '中上', '右上', '左中', '正中', '右中', '左下', '中下', '右下']                   # 畫面上的九格（不講內外角）
ep = opponents.eye_profile([
    {'result': 'STRIKE', 'swing': '1', 'zone_u': '1.4', 'zone_v': '0.5', 'loc_source': 'mark'},     # 好球帶外揮了
    {'result': 'BALL', 'swing': '0', 'zone_u': '1.4', 'zone_v': '0.5', 'loc_source': 'mark'},       # 好球帶外沒揮
    {'result': 'STRIKE', 'swing': '0', 'zone_u': '0.5', 'zone_v': '0.5', 'loc_source': 'mark'},     # 好球帶內看著進
    {'result': 'CONTACT', 'swing': '1', 'zone_u': '0.5', 'zone_v': '0.5', 'loc_source': 'ring'}])   # 打出去的不算
assert ep == {'chase': 50, 'chase_n': 2, 'take': 100, 'take_n': 1}, ep
hud.update(dict(sb, batting='away'), 'P0005', {'me_side': 'home', 'home': [], 'away': []}, 'U0001', 'R', ['U0007'], 'U0007')
d2 = json.loads(hud._payload())
assert d2['batter']['id'] == 'U0007' and d2['batter']['box']['n'] == 0 and d2['opps'][0]['box']['n'] == 0, d2['batter']
assert d2['batter']['eye']['chase'] is None, d2['batter']['eye']

# 比賽結束後重新接編號（bbo_collector 收尾會做）：下次開 HUD 不用再當下比
assert opponents.relink() == 2
vrows = [r for r in opponents.load() if r['source'] == 'video_own']
assert sum(1 for r in vrows if r['card'] == 'P0005') == 16 and all(r['pitcher_u'] == 'U0007' for r in vrows)
print(f"對手檔案測試通過：直播 {len(vids)} 球接到比賽當下的編號；對手 {o1['id']} 招牌 {o1['mix']}、兩好球 {o1['two']}")
