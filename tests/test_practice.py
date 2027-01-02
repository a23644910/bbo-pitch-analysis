# -*- coding: utf-8 -*-
"""沒有記分板的畫面（打擊練習、開場前的大廳）打出去的球不算比賽的球（v2.0.91，工作單 #31）。

    python tests/test_practice.py

12/24 晚筆電：開程式後先練了 30 分鐘，記分板從來沒出現過 → 63 球全部記成「被打出去」。
2.0.81 的「記分板 30 秒沒看到就不記」比的是距離上次看到多久，從來沒看過就沒有這個數字，所以沒擋到。
"""
import csv
import json
import os
import sys
import tempfile
import types

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_practice_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import paths  # noqa: E402
import issues  # noqa: E402
import store  # noqa: E402
import pitcherdb as P  # noqa: E402
import bbo_collector as bc  # noqa: E402

fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {'' if ok else info}")
    if not ok:
        fails.append(name)


class W:
    block = True

    def put(self, *a, **k):
        pass


SB = {'visible': True, 'inning': 1, 'half': '上', 'batting': 'away', 'me_row': None, 'balls': 0, 'strikes': 0, 'outs': 0,
      'score_away': 0, 'score_home': 0}
CARD = {'result': 'STRIKE', 'pitch': '四縫線', 'speed': 150.0, 'name_score': 0.9, 'mark_xy': (900, 800), 'mark_found': True, 'card_box': (0, 0, 1, 1)}


# ---- 1. 記一球：收集器的 PitchTracker
def one(tr, t, sb=None, sb_time=None, tab=False, card=None):
    n = len(tr.rows)
    tr.start(t, sb, sb_time, tab, None, None, {})
    if card:
        tr.active['card'], tr.active['zone_origin'], tr.active['frame_size'] = card, (0, 0), (1920, 1080)
    tr.active['ring'] = (900.0, 800.0)
    tr.finish()
    return tr.rows[-1] if len(tr.rows) > n else None


tr = bc.PitchTracker(os.path.join(TMP, 'cap'), W(), None, save_images=False)
ck('從來沒看過記分板、沒有字卡 → 不記（打擊練習）', one(tr, 1000.0) is None and not tr.rows)
ck('不記的有另外數（meta.json no_sb_dropped），不混進比賽結束後的假球', getattr(tr, 'no_sb_dropped', None) == 1 and tr.stale_dropped == 0)
r = one(tr, 1010.0, card=CARD)
ck('從來沒看過記分板、但有字卡 → 照記（記分板讀壞的時候，比賽才不會整場不見）', r is not None and r['result'] == 'STRIKE')
ck('從來沒看過記分板、開著 TAB → 照記（TAB 會蓋住記分板）', one(tr, 1020.0, tab=True) is not None)
r = one(tr, 1030.0, SB, 1029.5)
ck('正常比賽第 1 球（1 局上 0-0）被打出去 → 照記', r is not None and r['result'] == 'CONTACT' and r['inning'] == 1, r)
ck('影片第 0.0 秒就看到記分板 → 不會當成沒看過', one(tr, 0.8, SB, 0.0) is not None)
tr.watching = True
r = one(tr, 1040.0, SB, 1039.5)
ck('觀戰被打出去 → 照記', r is not None and r['pitcher_side'] == 'watch', r)
tr.watching = False
ck('打完去練習（記分板 5 分鐘沒看到）→ 不記，算在比賽結束後的假球', one(tr, 1340.0, SB, 1040.0) is None and tr.stale_dropped == 1 and tr.no_sb_dropped == 1
   if hasattr(tr, 'no_sb_dropped') else False)
tr.close()


# ---- 2. 整個收集器跑一次：先在沒有記分板的畫面打 2 球，再開始比賽打 1 球（假畫面：左上角的灰度＝現在演到哪一段）
LOBBY, RING, GAME, GAME_RING = 10, 20, 30, 40
STEPS = [LOBBY] * 3 + [RING] * 2 + [LOBBY] * 12 + [RING] * 2 + [LOBBY] * 12 + [GAME] * 12 + [GAME_RING] * 2 + [GAME] * 12


class Src:
    name, title, hwnd, ended = 'fake', '測試', 1, False

    def __init__(self):
        self.n = -1

    def grab(self):
        self.n += 1
        self.ended = self.n >= len(STEPS)
        return None if self.ended else np.full((1080, 1920, 3), STEPS[self.n], np.uint8)


args = types.SimpleNamespace(fps=30, max_mb=10, minutes=0, min_gap=0.8, periodic=30, lite=True, out=os.path.join(TMP, 'run'), db=paths.DB,
                             no_zip=True, no_open=True, port=0, no_hud=True, no_dxcam=True, restart=False, no_perfmon=True, no_wait_learn=True)
os.makedirs(args.out)
keep = {k: getattr(bc, k) for k in ('find_rings', 'read_scoreboard', 'PITCH_WINDOW', 'NEW_PITCH_GAP', 'SB_EVERY', 'loop_period')}
bc.find_rings = lambda im, *a, **k: [(100, 100, 40, 40)] if int(im[0, 0, 0]) in (RING, GAME_RING) else []
bc.read_scoreboard = lambda im, *a, **k: dict(SB) if int(im[0, 0, 0]) in (GAME, GAME_RING) else {'visible': False}
bc.PITCH_WINDOW, bc.NEW_PITCH_GAP, bc.SB_EVERY = 0.15, 0.2, 0.0
bc.loop_period = lambda *a, **k: 0.03
try:
    out_dir = bc.run(args, Src(), None)
finally:
    for k, v in keep.items():
        setattr(bc, k, v)
with open(os.path.join(out_dir, 'pitches.csv'), encoding='utf-8-sig') as f:
    got = list(csv.DictReader(f))
with open(os.path.join(out_dir, 'meta.json'), encoding='utf-8') as f:
    meta = json.load(f)
ck('收集器跑一次：練習的 2 球不記，比賽的第 1 球照記', [(r['idx'], r['result'], r['inning']) for r in got] == [('1', 'CONTACT', '1')],
   [(r['idx'], r['result'], r['inning'], r['count_age']) for r in got])
ck('meta.json 記了幾球沒記', meta.get('no_sb_dropped') == 2 and meta['stale_dropped'] == 0, {k: meta.get(k) for k in ('no_sb_dropped', 'stale_dropped')})


# ---- 3. 以前的場次：原始檔不動，讀的時候拿掉（12/24 那場的樣子：前面幾球什麼都沒有，後面是真的比賽）
def ball(i, t0=1000.0, res='STRIKE', **k):
    return dict({'idx': i, 'unix_time': f'{t0 + 8 * i:.3f}', 'inning': 1 + i // 12, 'half': '上', 'batting': 'away', 'balls': i % 3, 'strikes': i % 2,
                 'outs': 0, 'score_away': 0, 'score_home': 0, 'result': res, 'pitch': '四縫線' if res != 'CONTACT' else '',
                 'speed': '150' if res != 'CONTACT' else '', 'zone_u': '0.2', 'zone_v': '0.2', 'loc_source': 'mark', 'pitcher_id': 'P0001',
                 'pitcher_player': 'U0001', 'batter_player': 'U0009', 'pitcher_slot': '1P', 'batter_slot': '4P', 'pitcher_side': 'opp',
                 'mode': 'multi', 'game_no': 1, 'count_age': '0.5', 'tab_screen': 0}, **k)


def practice(i, **k):
    return dict({'idx': i, 'unix_time': f'{100 + 8 * i:.3f}', 'result': 'CONTACT', 'zone_u': f'{0.1 * (i % 9):.2f}', 'zone_v': '0.5', 'loc_source': 'ring',
                 'mode': '1v1', 'game_no': 1, 'tab_screen': 0, 'swing': '1', 'mybox_col': 1, 'mybox_row': 1, 'key_swing': 'A'}, **k)


rows = [practice(i) for i in range(1, 7)] + [
    practice(7, tab_screen=1),                                                   # TAB 開著：留
    ball(8, res='BALL', inning='', half='', batting='', balls='', strikes='', outs='', score_away='', score_home='', count_age=''),   # 有字卡：留
    ball(9, res='CONTACT', inning=''),                                           # 只有局數沒讀到（12/5 有一球）：留
] + [ball(i) for i in range(10, 22)] + [ball(22, res='CONTACT')]
os.makedirs(os.path.join(paths.DB, 'players'), exist_ok=True)
db = P.PitcherDB(paths.DB)
db.append_game('bbo_20261224_201134', rows, bc.PitchTracker.FIELDS)
ap = os.path.join(paths.DB, 'all_pitches.csv')
before = open(ap, 'rb').read()
got = [r for r in store.load() if r['game'] == 'bbo_20261224_201134']
ck('以前記的練習 6 球拿掉；TAB、有字卡、只有局數沒讀到的留著', [int(r['idx']) for r in got] == list(range(7, 23)), [r['idx'] for r in got])
ck('原始檔不動', open(ap, 'rb').read() == before)
ck('資料庫統計寫得出拿掉幾球', any('沒有記分板' in x and '6 球' in x for x in store.stats()), store.stats())
ck('欄位不全的舊資料（連記分板欄位都沒有）不會被當成練習', not store.not_game({'result': 'CONTACT', 'tab_screen': '0', 'idx': '1'}))

# ---- 4. 自我檢查、問題報告不算
gd = os.path.join(paths.CAPTURES, 'bbo_20261224_201134')
os.makedirs(gd)
with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=bc.PitchTracker.FIELDS, extrasaction='ignore')
    w.writeheader()
    w.writerows([practice(i) for i in range(1, 64)] + [ball(i) for i in range(64, 94)])
issues.write(gd, paths.DB, source='test')
with open(os.path.join(gd, 'issues.json'), encoding='utf-8') as f:
    d = json.load(f)
rate = {c['name']: (c['ok'], c['total']) for c in d['self_check']}
ck('自我檢查：練習的 63 球不算（投手卡、記分板、誰投誰打都是 30/30）',
   all(rate[k] == (30, 30) for k in ('投手卡', '記分板（局數、比分）', '2v2 誰投誰打')), rate)
ck('問題報告：練習的球不會變成「投手卡沒認到」', not any(i['idx'] and i['idx'] < 64 for i in d['issues']), d['summary']['by_type'])
ck('問題報告寫得出有幾球不算', d['summary'].get('not_game') == 63 and '63 球' in open(os.path.join(gd, 'issues.md'), encoding='utf-8').read(),
   d['summary'])

print()
if fails:
    print(f'{len(fails)} 個沒過：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
