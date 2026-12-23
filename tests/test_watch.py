# -*- coding: utf-8 -*-
"""觀戰（v2.0.81，engine/watch.py）＋比賽結束後的假球。

    python tests/test_watch.py

真的畫面：tests/baseline/watch/（12/21 直播觀戰 9 張、自己比賽桌機 4 張、筆電 4 張裡最像的；只切左下角按鈕那一塊，沒有玩家 ID）。
"""
import csv
import glob
import json
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_watch_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import paths  # noqa: E402
import store  # noqa: E402
import opponents  # noqa: E402
import pitcherdb as P  # noqa: E402
import teams  # noqa: E402
import trainset  # noqa: E402
import watch  # noqa: E402
import bbo_collector as bc  # noqa: E402

fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {'' if ok else info}")
    if not ok:
        fails.append(name)


# ---- 1. 認「View」按鈕
D = os.path.join(ROOT, 'tests', 'baseline', 'watch')


def full(crop, w=1920, h=1080, scale=1.0, jpg=0):
    im = np.full((h, w, 3), 90, np.uint8)
    im[h - 48:h - 12, 400:500] = crop
    if scale != 1.0:
        im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    if jpg:
        im = cv2.imdecode(cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, jpg])[1], cv2.IMREAD_COLOR)
    return im


crops = {os.path.basename(p): cv2.imread(p) for p in sorted(glob.glob(os.path.join(D, '*.png')))}
ck('測試圖：觀戰 9 張、自己比賽 8 張', sum(k.startswith('watch') for k in crops) == 9 and sum(k.startswith('own') for k in crops) == 8)
for name, kw in (('1920', {}), ('筆電 1360', {'w': 1360, 'h': 768}), ('放大 1.75 倍', {'scale': 1.75}), ('壓糊的 jpg', {'jpg': 60})):
    bad = [k for k, c in crops.items() if watch.seen(full(c, **kw), kw.get('scale', 1.0)) != k.startswith('watch')]
    ck(f'{name}：觀戰都認得、自己比賽都不會誤認', not bad, bad)
ck('黑畫面、太小的畫面、沒有畫面 → 不是觀戰', not watch.seen(np.zeros((1080, 1920, 3), np.uint8)) and
   not watch.seen(np.zeros((30, 200, 3), np.uint8)) and not watch.seen(None))
st = watch.State()
ck('看到一次不算，連續兩次才算進觀戰', [st.update(x) for x in (True, False, True, True)] == [False, False, False, True] and st.on)
ck('被特效蓋住幾秒不會當作離開', not any(st.update(x) for x in (False, False, False, False, True)) and st.on)
ck('自己的比賽開始（連續 5 次沒看到）→ 離開觀戰', [st.update(False) for _ in range(5)][-1] and not st.on)
sp = bc.GameSplitter()
sp.update({'visible': True, 'score_away': 7, 'score_home': 5, 'inning': 9, 'half': '下', 'balls': 1, 'strikes': 0, 'outs': 0})
sp.force()
ck('進觀戰＝另外一場', sp.no == 2 and sp.max_inn == 0)


# ---- 2. 記一球：收集器的 PitchTracker
class W:
    block = True

    def put(self, *a, **k):
        pass


def one(tr, t, sb_age=0.5, tab=False, card=None, team=None, batting='away'):
    sb = {'visible': True, 'inning': 8, 'half': '上', 'batting': batting, 'me_row': None, 'balls': 0, 'strikes': 0, 'outs': 0,
          'score_away': 2, 'score_home': 3}
    n = len(tr.rows)
    tr.start(t, sb, t - sb_age, tab, 'P0001', team, {})
    if card:
        tr.active['card'], tr.active['zone_origin'], tr.active['frame_size'] = card, (0, 0), (1920, 1080)
    tr.active['ring'] = (900.0, 800.0)
    tr.active['charge'] = [(-1.0, 0.9)]
    tr.finish()
    return tr.rows[-1] if len(tr.rows) > n else None


tr = bc.PitchTracker(os.path.join(TMP, 'cap'), W(), None, save_images=False)
r = one(tr, 1000.0)
ck('自己比賽：照舊', r and r['pitcher_side'] == '' and r['pit_charge'] == '0.90', r and (r['pitcher_side'], r['pit_charge']))
tr.watching = True
r = one(tr, 1010.0)
ck('觀戰：誰投寫 watch，你的框、集氣、按鍵都不記',
   r and r['pitcher_side'] == 'watch' and not r['me_row'] and not r['mybox_col'] and not r['pit_charge'] and not r['key_swing'], r)
tr.watching = False
CARD = {'result': 'STRIKE', 'pitch': '四縫線', 'speed': 150.0, 'name_score': 0.9, 'mark_xy': (900, 800), 'mark_found': True, 'card_box': (0, 0, 1, 1)}
ck('記分板 187 秒沒看到、沒有字卡 → 不記（12/21 晚那顆假球）', one(tr, 1200.0, sb_age=187.2) is None and tr.stale_dropped == 1)
ck('記分板很久沒看到、但有字卡 → 照記（12/14 有一顆真的）', one(tr, 1210.0, sb_age=47.9, card=CARD) is not None)
ck('TAB 開著蓋住記分板 → 照記', one(tr, 1220.0, sb_age=40.0, tab=True) is not None)
ck('平常 → 照記', one(tr, 1230.0, sb_age=29.0) is not None)
tr.close()

# ---- 3. 收尾補洞、分場
rows = [{'mode': 'multi', 'pitcher_side': 'watch', 'me_row': '', 'batting': 'away', 'pitcher_id': 'P0001', 'pitcher_slot': '2P' if i else '',
         'pitcher_player': 'U0002' if i else '', 'batter_slot': '4P', 'batter_player': 'U0001', 'inning': 8, 'half': '上', 'idx': i,
         'game_no': 2} for i in range(6)]
teams.fill_multi(rows)
ck('補洞：位置、玩家照補，不會變成「對手投」', rows[0]['pitcher_slot'] == '2P' and rows[0]['pitcher_player'] == 'U0002' and
   all(r['pitcher_side'] == 'watch' and not r['me_row'] for r in rows), rows[0])
ck('整場觀戰認得、混進一兩球不算', watch.is_watch(rows) and not watch.is_watch([{'pitcher_side': 'opp'}] * 9 + rows[:2]) and not watch.is_watch([]))

# ---- 4. 資料庫：觀戰的分開放
os.makedirs(os.path.join(paths.DB, 'players', 'pitchers'), exist_ok=True)
with open(os.path.join(paths.DB, 'pitchers.json'), 'w', encoding='utf-8') as f:
    json.dump({}, f)
with open(os.path.join(paths.DB, 'players', 'pitchers.json'), 'w', encoding='utf-8') as f:
    json.dump({u: {'name': '', 'games': [], 'pitches': 0} for u in ('U0001', 'U0002')}, f)


def ball(i, side, pl, bl, t0=1000.0, res='STRIKE', **k):
    return dict({'idx': i, 'unix_time': f'{t0 + 8 * i:.3f}', 'inning': 1 + i // 12, 'half': '上', 'balls': i % 3, 'strikes': i % 2, 'outs': 0,
                 'result': res, 'pitch': '四縫線', 'speed': '150', 'zone_u': '0.2', 'zone_v': '0.2', 'loc_source': 'mark', 'pitcher_id': 'P0001',
                 'pitcher_player': pl, 'batter_player': bl, 'pitcher_side': side, 'mode': 'multi', 'game_no': 1, 'count_age': '0.5', 'tab_screen': 0}, **k)


db = P.PitcherDB(paths.DB)
mine = [ball(i, 'opp', 'U0001', 'U0009') for i in range(1, 13)] + [
    ball(13, 'opp', 'U0001', 'U0009', res='CONTACT', count_age='187.2'), ball(14, 'opp', 'U0001', 'U0009', count_age='187.2'),
    ball(15, 'opp', 'U0001', 'U0009', res='CONTACT', count_age='40', tab_screen=1)]
db.append_game('bbo_20261201_200000', mine, bc.PitchTracker.FIELDS)
seen = [ball(i, 'watch', 'U0002', 'U0001', t0=90000.0, outs=np.int64(1), inning=None) for i in range(1, 13)] + [ball(13, 'watch', 'U0001', 'U0002', t0=90000.0)]
store.import_watch('bbo_20261222_000500', seen, paths.DB, os.path.join(TMP, 'cap'))
store.import_watch('bbo_20261222_000500', seen, paths.DB, os.path.join(TMP, 'cap'))      # 再放一次：換掉，不會變兩倍
with open(os.path.join(paths.DB, 'all_pitches.csv'), encoding='utf-8-sig') as f:
    ap = list(csv.DictReader(f))
ck('觀戰不進 all_pitches.csv', not any(r['pitcher_side'] == 'watch' for r in ap) and len(ap) == 15)
rs = store.load()
ck('平常讀（預測、學習、報告）讀不到觀戰的球', not any(r['pitcher_side'] == 'watch' for r in rs), len(rs))
ck('以前比賽結束後的假球拿掉 1 顆；有字卡的、開著 TAB 的留著', len(rs) == 14 and [g for g, _ in store.LAST_STALE] == ['bbo_20261201_200000'], (len(rs), store.LAST_STALE))
allr = store.load(include_watch=True)
ck('要的時候才給、放兩次不重複', sum(r['pitcher_side'] == 'watch' for r in allr) == 13)
ck('資料庫統計有列出來', any(x.startswith('watch：1 場、13 球') for x in store.stats()), store.stats())

# 同一場觀戰，直播也讀了一次 → 只算一份
vdb = os.path.join(paths.DATA, 'video', 'db_own')
os.makedirs(vdb, exist_ok=True)
g = os.path.join(paths.DATA, 'video', 'captures', 'bbo_20261222_000510')
os.makedirs(g)
vr = [dict(r, unix_time=f"{float(r['unix_time']) + 3:.3f}", pitcher_player='', batter_player='') for r in seen] + \
     [ball(100 + i, 'opp', '', '', t0=500000.0, game_no=2) for i in range(12)]
with open(os.path.join(g, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=bc.PitchTracker.FIELDS, extrasaction='ignore')
    w.writeheader()
    w.writerows(vr)
with open(os.path.join(g, 'meta.json'), 'w', encoding='utf-8') as f:
    json.dump({'version': 'x', 'video': {'kind': 'own', 'file': 'a.mp4', 'epoch': 0}, 'db_folder': vdb}, f)
store.import_game(g)
allr = store.load(include_watch=True)
ck('同一場觀戰直播也讀過 → 只算一份', sum(r['pitcher_side'] == 'watch' for r in allr) == 13, sum(r['pitcher_side'] == 'watch' for r in allr))
ck('同一部直播裡自己打的那場還是自己的', sum(r['source'] == 'video_own' for r in store.load()) == 12)

# 整理玩家把 U0002 併到 U0005：觀戰的球也要跟著（SQLite 裡的不會改）
bk = os.path.join(paths.DB, 'players', '_merged_20261223_000000')
os.makedirs(bk)
with open(os.path.join(bk, 'merge_log.json'), 'w', encoding='utf-8') as f:
    json.dump({'mapping': {'U0002': 'U0004'}}, f)
pj = os.path.join(paths.DB, 'players', 'pitchers.json')
keep = open(pj, encoding='utf-8').read()
with open(pj, 'w', encoding='utf-8') as f:
    json.dump({'U0001': {}, 'U0005': {'merged_from': ['U0004']}}, f)
got = {r['pitcher_u'] for r in store.load(include_watch=True) if r['source'] == 'watch'}
ck('整理玩家合併過（連兩次）→ 觀戰的球也換成現在的編號', got == {'U0005', 'U0001'}, got)
with open(pj, 'w', encoding='utf-8') as f:
    f.write(keep)
got = {r['pitcher_u'] for r in store.load(include_watch=True) if r['source'] == 'watch'}
ck('合併 --undo 回來 → 用原本的編號', got == {'U0002', 'U0001'}, got)

# ---- 5. 手機：只有對手檔案看得到觀戰的球
from hud_server import HudServer  # noqa: E402
live = []
hud = HudServer(P.PitcherDB(paths.DB), live, port=0)
ck('對手檔案：U0001 他投的 14 球＋觀戰 1 球', len(hud.hist_pl['U0001']) == 15 and opponents.profile(hud.hist_pl['U0001'])['n_watch'] == 1,
   len(hud.hist_pl.get('U0001', [])))
ck('「觀戰 N」只算以前的，不會比總球數多', (lambda d: d['n_watch'] == 1 and d['n'] == 15 and d['n_now'] == 1)(
    opponents.profile(hud.hist_pl['U0001'] + [ball(1, 'watch', 'U0001', 'U0002', game='now')])))
ck('沒對過、只觀戰過的人也有檔案', len(hud.hist_pl.get('U0002', [])) == 12)
ck('他打擊的球（觀戰）進打者檔案', len(hud.hist_bat.get('U0001', [])) == 12)
ck('投手卡的檔案、你追打的統計沒有觀戰的球', not any(r['pitcher_side'] == 'watch' for v in hud.hist.values() for r in v) and
   not any(r['pitcher_side'] == 'watch' for r in hud.opp_rows))
pr = json.dumps(hud.pred.predict(['P0001'], 0, 0, []), ensure_ascii=False, default=str)
hud.watching = True
live += [ball(i, 'watch', 'U0002', 'U0001', t0=200000.0, pitch='變速球') for i in range(1, 30)]
hud.update({'visible': True, 'inning': 1, 'half': '上', 'balls': 0, 'strikes': 0, 'outs': 0, 'batting': 'away'}, 'P0001', None)
d = json.loads(hud._payload())
ck('觀戰中：手機寫「觀戰中」', d.get('watch') is True)
ck('觀戰看到 29 球變速球 → 預測完全沒變', json.dumps(hud.pred.predict(['P0001'], 0, 0, []), ensure_ascii=False, default=str) == pr)
html = open(os.path.join(ROOT, 'engine', 'hud_live.html'), encoding='utf-8').read()
ck('手機頁面有觀戰那一條', 'id="wat"' in html and 'd.watch' in html)

# ---- 6. 整個收集器跑一次（比賽當下那條路）：先自己打 12 球、再觀戰 12 球，看收尾各放到哪裡
class Src:
    name, title, hwnd, ended = 'fake', '測試', 1, False

    def __init__(self):
        self.n = 0

    def grab(self):
        self.n += 1
        self.ended = self.n > 3
        return None if self.ended else np.zeros((1080, 1920, 3), np.uint8)


import types  # noqa: E402
now, old_init = 1767200000.0, bc.PitchTracker.__init__


def init(self, *a, **k):
    old_init(self, *a, **k)
    for i in range(24):
        w = i >= 12
        r = {k: '' for k in self.FIELDS}
        r.update(ball(i + 1, 'watch' if w else 'opp', 'U0002', 'U0001', t0=now, game_no=2 if w else 1, balls=np.int64(i % 3), time='00:00:00.000'))
        self.rows.append(r)
    self.idx = 24


bc.PitchTracker.__init__ = init
args = types.SimpleNamespace(fps=30, max_mb=10, minutes=0, min_gap=0.8, periodic=30, lite=True, out=os.path.join(TMP, 'run'), db=paths.DB,
                             no_zip=True, no_open=True, port=0, no_hud=True, no_dxcam=True, restart=False, no_perfmon=True, no_wait_learn=True)
os.makedirs(args.out)
n0 = len(store.load())
try:
    od = os.path.basename(bc.run(args, Src(), None))
finally:
    bc.PitchTracker.__init__ = old_init
new = [r for r in store.load(include_watch=True) if str(r['game']).startswith(od)]
ck('收集器收尾：自己打的那場進 all_pitches.csv、觀戰那場進 SQLite', sorted((r['game'][-2:], r['source']) for r in new) ==
   [('_1', 'live')] * 12 + [('_2', 'watch')] * 12, sorted({(r['game'], r['source']) for r in new}))
ck('平常讀只多自己打的 12 球', len(store.load()) == n0 + 12, (n0, len(store.load())))
real = store.import_watch
store.import_watch = lambda *a, **k: 1 / 0
bc.PitchTracker.__init__ = init
try:
    import time
    time.sleep(1.1)                 # 場次名字到秒
    od = os.path.basename(bc.run(args, Src(), None))
finally:
    bc.PitchTracker.__init__, store.import_watch = old_init, real
ck('觀戰的沒存成，自己打的照樣存', sum(str(r['game']).startswith(od) for r in store.load()) == 12)

# ---- 7. 重學、報告
cap = os.path.join(paths.CAPTURES, 'bbo_20261222_010000')
os.makedirs(cap, exist_ok=True)


def write_cap(rs):
    with open(os.path.join(cap, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=bc.PitchTracker.FIELDS, extrasaction='ignore')
        w.writeheader()
        w.writerows(rs)


with open(os.path.join(cap, 'tracks_full.jsonl'), 'w', encoding='utf-8') as f:
    f.write('{"idx": 1, "t0": 1, "fps": 30, "pts": []}\n')
write_cap(seen)
ck('整場觀戰 → 不拿去重學出手判斷', not trainset._ok_local(cap))
write_cap(seen + [ball(50 + i, 'opp', 'U0001', 'U0009') for i in range(5)])
import build_release_model as brm  # noqa: E402
ck('一半觀戰一半自己打 → 只學自己打的', trainset._ok_local(cap) and len(brm.load_game(cap)[0]) == 5)
for r in seen:
    r['time'], r['inning'] = '00:05:58.000', 8
write_cap(seen)
from report import make_report  # noqa: E402
h = open(make_report(os.path.join(cap, 'pitches.csv')), encoding='utf-8').read()
ck('賽後摘要寫「觀戰」，不會說是對手投、不確定', '觀戰 13' in h and '不確定' not in h and '對手投球' not in h)

print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
