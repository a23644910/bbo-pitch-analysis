# -*- coding: utf-8 -*-
"""漏球（v2.0.64，P1-6）的測試：壞球的紅色 ⊗ 找得到（真的畫面、各種倍率、jpg）、藍圈和火焰不算；
⊗ 補開一球的條件、補開的球寫 trigger=x、時間往前推；同一場有比賽當下＋直播時，比賽當下漏的球（前後球數證明）從直播補回來；
tools/dev/missed_check.py 對得出漏了哪幾球。GitHub Actions 每次跑（python tests/test_missed.py）。"""
import csv
import glob
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_missed_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import bbo_core  # noqa: E402
import movement  # noqa: E402

# 1. 找 ⊗：12/5 桌機真的畫面（好球帶那塊，1920 基準）
IMG = os.path.join(ROOT, 'tests', 'baseline', 'xmark')
for f in sorted(glob.glob(os.path.join(IMG, '*.jpg'))):
    im = cv2.imdecode(np.fromfile(f, np.uint8), cv2.IMREAD_COLOR)
    want = f.endswith('_ball.jpg')
    for W in (1360, 1920, 3360):            # 筆電、1920、桌機放大 1.75 倍
        s = W / 1920
        z = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
        for st in (1, movement.stride_for(s)):
            got = bbo_core.find_xmarks(z, s, st)
            assert bool(got) == want, (os.path.basename(f), W, st, got)
            if got:
                x, y, w, h = got[0]
                assert 30 * s <= w <= 80 * s, (f, W, got)
    ok, b = cv2.imencode('.jpg', im, [cv2.IMWRITE_JPEG_QUALITY, 50])      # 直播那種壓得很糊的
    assert bool(bbo_core.find_xmarks(cv2.imdecode(b, cv2.IMREAD_COLOR), 1.0)) == want, f
# 假的：藍圈、沒有 X 的紅圈、實心紅點都不算；真的 ⊗（紅圈＋X）算
f = np.zeros((330, 370, 3), np.uint8)
f[:] = (60, 140, 90)
cv2.circle(f, (90, 90), 22, (255, 80, 30), 5)                  # 藍圈（好球的 ◎）
cv2.circle(f, (90, 240), 22, (40, 40, 230), -1)                # 實心紅點
cv2.circle(f, (240, 240), 22, (40, 40, 230), 5)                # 紅圈沒有 X
cv2.circle(f, (260, 90), 22, (40, 40, 230), 5)                 # ⊗
cv2.line(f, (252, 82), (268, 98), (40, 40, 230), 4)
cv2.line(f, (268, 82), (252, 98), (40, 40, 230), 4)
got = bbo_core.find_xmarks(f, 1.0)
assert len(got) == 1 and abs(got[0][0] + got[0][2] / 2 - 260) < 4, got
print('找 ⊗ 測試通過（真的畫面 1360／1920／3360、跳像素、jpg；藍圈、火焰、沒有 X 的紅圈不算）')

# 2. ⊗ 補開一球：沒有正在記的球、上一球開始超過 4 秒才補
import bbo_collector as bcol  # noqa: E402
assert bcol.late_x_start(None, 100.0, 106.0)
assert not bcol.late_x_start(None, 100.0, 101.0)               # 剛剛藍圈開的那一球自己的 ⊗
assert not bcol.late_x_start({'t0': 105.0}, 100.0, 106.0)      # 正在記一球


class _NoWriter:
    def put(self, *a, **k):
        pass


def _card(z, ui_scale=1.0, lossy=False, allow_new=True):
    return {'result': 'BALL', 'header_score': 0.9, 'pitch': '測試球', 'name_score': 0.95, 'speed': 150.0,
            'header_xy': (0, 0), 'mark_xy': (300, 200), 'mark_found': True, 'card_box': (0, 0, 20, 20)}


orig = bcol.read_card
bcol.read_card = _card
blank = np.zeros((1080, 1920, 3), np.uint8)
regions = {'zone': (580, 520, 1320, 1080)}
tk = bcol.PitchTracker(os.path.join(TMP, 'late'), _NoWriter(), None, save_images=False)
now = 1000.0
tk.start(now - bcol.X_BACK, {'visible': True, 'balls': 0, 'strikes': 2, 'outs': 1, 'inning': 3, 'half': '上'}, now - 3, False)
tk.active['trigger'] = 'x'
for k in range(10):
    tk.update(now + 0.2 * k, blank, regions, None)
tk.close()
bcol.read_card = orig
r = tk.rows[-1]
assert r['trigger'] == 'x' and r['result'] == 'BALL' and r['pitch'] == '測試球' and abs(float(r['unix_time']) - (now - bcol.X_BACK)) < 1e-3, r
assert str(r['balls']) == '0' and str(r['strikes']) == '2', r                  # 球數是這球之前的
assert 'trigger' in bcol.PitchTracker.FIELDS
assert tk.x_kept_at == now and tk.x_dropped == 0
print('⊗ 補開一球測試通過（條件、trigger=x、時間往前推 0.8 秒）')

# 2b. v2.0.66：⊗ 補開、沒讀到字卡（12/10 直播每秒 5 張重跑 12 次有 11 次、12/14 晚上比賽當下 23 次有 18 次是別的紅色東西）→ 不記；
#     補開的那一球不擋下一球的 ◎、不算「正在記一球」（集氣條、◎ 前的藍圈照讀）
for fake in (lambda *a, **k: None,):                                              # 沒有字卡（火焰特效）
    bcol.read_card = fake
    tk2 = bcol.PitchTracker(os.path.join(TMP, 'late_fake'), _NoWriter(), None, save_images=False)
    tk2.start(now - bcol.X_BACK, {'visible': True, 'balls': 0, 'strikes': 0}, now - 3, False)
    tk2.active['trigger'] = 'x'
    assert tk2.x_open() and not tk2.busy()
    assert bcol.ring_start_ok(tk2, now + 0.2)                 # ◎ 緊接著出現：照樣開下一球（不管 NEW_PITCH_GAP）
    for k in range(5):
        tk2.update(now + 0.2 * k, blank, regions, None)
    tk2.finish()
    bcol.read_card = orig
    assert not tk2.rows and tk2.idx == 0 and tk2.x_dropped == 1 and tk2.x_kept_at == 0.0, tk2.rows
    tk2.start(now + 1.0, {'visible': True}, now, False)       # 一般的一球
    assert tk2.busy() and not tk2.x_open() and not bcol.ring_start_ok(tk2, now + 1.5)
    tk2.close()
buf = [(now - 3.0, 0.5), (now - 1.0, 0.9), (now + 2.0, 0.7)]
assert bcol.since(buf, 0.0) == buf and bcol.since(buf, now) == [(now + 2.0, 0.7)]   # 真的壞球：那之前的集氣條是它的
bcol.read_card = lambda *a, **k: dict(_card(None), result='STRIKE')      # 好球字卡：藍圈也漏了的好球（12/14 晚上有一顆），照記
tk3 = bcol.PitchTracker(os.path.join(TMP, 'late_strike'), _NoWriter(), None, save_images=False)
tk3.start(now - bcol.X_BACK, {'visible': True, 'balls': 1, 'strikes': 1}, now - 3, False)
tk3.active['trigger'] = 'x'
for k in range(5):
    tk3.update(now + 0.2 * k, blank, regions, None)
tk3.close()
bcol.read_card = orig
assert len(tk3.rows) == 1 and tk3.rows[0]['result'] == 'STRIKE' and tk3.x_dropped == 0, tk3.rows
print('⊗ 補開但沒有字卡測試通過（不記；有字卡的照記；不擋下一球、不清集氣條）')

# 3. 同一場有比賽當下＋直播：比賽當下漏的壞球從直播補回來；看不出來誰對的不補
import store  # noqa: E402


def pa(seq, t0, inning=1, half='上', outs=0):
    """一個打席：[(結果, 球種)] → 球（球數照結果推）"""
    out, b, s = [], 0, 0
    for k, (res, name) in enumerate(seq):
        out.append({'unix_time': f'{t0 + 9 * k:.3f}', 'result': res, 'pitch': name, 'balls': str(b), 'strikes': str(s),
                    'outs': str(outs), 'inning': str(inning), 'half': half, 'speed': '150.0'})
        b, s = b + (res == 'BALL'), s + (res == 'STRIKE')
    return out


video = []
t = 5000.0
for o in range(3):
    for inn in (1, 2):
        video += pa([('STRIKE', 'A'), ('BALL', 'B'), ('STRIKE', 'A'), ('BALL', 'B'), ('CONTACT', '')], t, inning=inn, outs=o)
        t += 60
live = [dict(r, unix_time=f"{float(r['unix_time']) - 7.8:.3f}") for r in video]
miss = [i for i, r in enumerate(live) if r['result'] == 'BALL'][:3]       # 比賽當下漏了 3 顆壞球
live = [r for i, r in enumerate(live) if i not in miss]
extra = dict(video[7], unix_time=f"{float(video[7]['unix_time']) + 4.5:.3f}", result='BALL', balls='2', strikes='0')   # 直播多讀的一顆（球數接不上）
video.append(extra)
rows = [dict(r, source='live', game='bbo_20261208_211801_1', idx=str(i + 1)) for i, r in enumerate(live)] + \
       [dict(r, source='video_own', game='bbo_20261208_211531', idx=str(i + 1)) for i, r in enumerate(video)]
out = store.drop_video_dups(rows)
kept = [r for r in out if r['source'] == 'video_own']
assert len(store.LAST_DUPS) == 1 and store.LAST_DUPS[0][5] == 3, store.LAST_DUPS
assert len(kept) == 3 and all(r.get('fill_src') == 'video_miss' and r['result'] == 'BALL' for r in kept), kept
assert not any(r is extra for r in out)
assert store.live_missed({'result': 'STRIKE', 'balls': '0', 'strikes': '0', 'outs': '0', 'inning': '1', 'half': '上'},
                         {'result': 'BALL', 'balls': '0', 'strikes': '1', 'outs': '0', 'inning': '1', 'half': '上'},
                         {'result': 'STRIKE', 'balls': '1', 'strikes': '1', 'outs': '0', 'inning': '1', 'half': '上'})
assert not store.live_missed({'result': 'STRIKE', 'balls': '0', 'strikes': '0', 'outs': '0', 'inning': '1', 'half': '上'},
                             {'result': 'BALL', 'balls': '0', 'strikes': '1', 'outs': '0', 'inning': '1', 'half': '上'},
                             {'result': 'STRIKE', 'balls': '0', 'strikes': '1', 'outs': '0', 'inning': '1', 'half': '上'})
print('直播補比賽當下漏的球測試通過（漏 3 顆壞球都補回來、直播多讀的 1 顆不補）')

# 4. tools/dev/missed_check.py：對得出漏了哪幾球；--jumps 照球數估
import missed_check as MC  # noqa: E402
res = MC.compare({'bbo_20261208_211801_1': live}, {'bbo_20261208_211531': video})
assert len(res) == 1 and len(res[0]['missed']) == 3 and len(res[0]['live_only']) == 0, res[0]['missed']
assert all(p == 'STRIKE' for _, _, p in res[0]['missed'])
n, mb, ms = MC.jumps(live)
assert mb == 3 and ms == 0, (n, mb, ms)
db = os.path.join(TMP, 'db')
vd = os.path.join(TMP, 'vid', 'bbo_20261208_211531')
os.makedirs(db)
os.makedirs(vd)
keys = sorted({k for r in live + video for k in r})
with open(os.path.join(db, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as fo:
    w = csv.DictWriter(fo, fieldnames=['game'] + keys)
    w.writeheader()
    for r in live:
        w.writerow(dict(r, game='bbo_20261208_211801_1'))
with open(os.path.join(vd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as fo:
    w = csv.DictWriter(fo, fieldnames=keys)
    w.writeheader()
    w.writerows(video)
assert MC.main(['--db', db, '--video', vd]) == 0
assert MC.main(['--db', db, '--video', vd, '--jumps']) == 0
print('漏球基準工具測試通過（漏的 3 顆都對出來、前一球都是好球；照球數估少 3 顆壞球）')

# 5. 1v1 你是哪一邊讀不到（12/7 直播：你打擊時名字底色變藍、舊版讀不到 → 對手投的球沒標誰投）→ 整場多數決補
import outcome  # noqa: E402
g = [{'mode': '1v1', 'batting': 'away', 'me_row': 'home', 'pitcher_side': 'me'} for _ in range(12)] + \
    [{'mode': '1v1', 'batting': 'home', 'me_row': '', 'pitcher_side': ''} for _ in range(10)]
assert outcome.fill_1v1(g) == 10 and all(r['pitcher_side'] == 'opp' and r['me_row'] == 'home' for r in g[12:]), g[12:]
g = [{'mode': '1v1', 'batting': 'away', 'me_row': 'home', 'pitcher_side': 'me'} for _ in range(6)] + \
    [{'mode': '1v1', 'batting': 'home', 'me_row': 'away', 'pitcher_side': 'me'} for _ in range(6)] + \
    [{'mode': '1v1', 'batting': 'home', 'me_row': '', 'pitcher_side': ''}]
assert outcome.fill_1v1(g) == 0 and g[-1]['pitcher_side'] == '', g[-1]          # 兩邊都有：看不出來不補
g = [{'mode': 'multi', 'batting': 'away', 'me_row': 'home', 'pitcher_side': 'me'} for _ in range(12)] + [{'mode': 'multi', 'batting': 'home', 'me_row': ''}]
assert outcome.fill_1v1(g) == 0                                                  # 2v2 交給 fill_multi
print('1v1 誰投補洞測試通過（整場多數決、兩邊都有不補、2v2 不管）')

# 6. 像「講好隨便打」的段落（12/6 直播第 3 場 6～9 局：連續被打出去、落點都在同一點）→ 標出來、store.load 預設不算
seq = [{'result': 'CONTACT', 'loc_x': str(960 + (k % 3) * 8), 'loc_y': '830', 'balls': '0', 'strikes': '0', 'inning': str(6 + k // 4), 'half': '上'} for k in range(12)]
seq.insert(5, {'result': 'STRIKE', 'loc_x': '900', 'loc_y': '800'})          # 中間夾一顆好球還算
normal = [{'result': r, 'loc_x': str(x), 'loc_y': str(y)} for r, x, y in
          [('STRIKE', 900, 800), ('CONTACT', 1060, 760), ('BALL', 1100, 700), ('CONTACT', 870, 900), ('CONTACT', 1000, 700)] * 4]
runs = outcome.casual_runs(normal + seq + normal)
assert len(runs) == 1 and runs[0][2] == 12 and runs[0][0] is seq[0] and runs[0][1] is seq[-1], runs
assert outcome.casual_runs(normal * 3) == []
assert outcome.casual_runs(seq[:7]) == []                                      # 不到 8 球不算
dbc = os.path.join(TMP, 'db_casual')
os.makedirs(dbc)
allr = [dict(r, idx=str(i + 1), unix_time=f'{100 + 10 * i:.3f}') for i, r in enumerate(normal + seq + normal)]
with open(os.path.join(dbc, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as fo:
    w = csv.DictWriter(fo, fieldnames=['game', 'idx', 'unix_time', 'result', 'loc_x', 'loc_y', 'balls', 'strikes', 'inning', 'half'],
                       extrasaction='ignore')
    w.writeheader()
    for r in allr:
        w.writerow(dict(r, game='bbo_20261206_230000'))
got = store.load(dbc)
assert len(got) == len(allr) - len(seq) and len(store.LAST_CASUAL) == 1, (len(got), store.LAST_CASUAL)
assert len(store.load(dbc, include_casual=True)) == len(allr)
print('講好隨便打的段落測試通過（連續 12 球同一點、中間夾 1 顆好球；一般的不算；store.load 預設拿掉）')

# 6b. 2.0.64／2.0.65 ⊗ 補開的假球（trigger=x、沒有字卡＝記成 CONTACT）讀的時候不算（v2.0.66）；有字卡的好球、壞球照算
dbx = os.path.join(TMP, 'db_xjunk')
os.makedirs(dbx)
xr = [{'idx': str(i + 1), 'unix_time': f'{100 + 9 * i:.3f}', 'result': res, 'trigger': trg, 'balls': '0', 'strikes': '0'}
      for i, (res, trg) in enumerate([('STRIKE', ''), ('CONTACT', 'x'), ('STRIKE', 'x'), ('BALL', 'x'), ('CONTACT', ''), ('CONTACT', 'x')])]
with open(os.path.join(dbx, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as fo:
    w = csv.DictWriter(fo, fieldnames=['game', 'idx', 'unix_time', 'result', 'trigger', 'balls', 'strikes'])
    w.writeheader()
    for r in xr:
        w.writerow(dict(r, game='bbo_20261214_210000'))
got = store.load(dbx)
assert [r['idx'] for r in got] == ['1', '3', '4', '5'] and store.LAST_XJUNK == [('bbo_20261214_210000', 2)], (got, store.LAST_XJUNK)
assert any('⊗' in ln and '2 球' in ln for ln in store.stats(dbx)), store.stats(dbx)
import opponents  # noqa: E402
assert [r['idx'] for r in opponents.load(dbx)] == ['1', '3', '4', '5']
print('⊗ 補開的假球讀的時候不算測試通過')

# 7. 直播的比分：進攻那一隊反白的比分格讀錯（「1」讀成 7、3，或讀不到）→ 照前後守備時讀到的修正
def half(inn, hf, away, home, n=4):
    bat = 'away' if hf == '上' else 'home'
    m = len(away) if isinstance(away, list) else len(home) if isinstance(home, list) else n
    aw = away if isinstance(away, list) else [away] * m
    ho = home if isinstance(home, list) else [home] * m
    return [{'inning': str(inn), 'half': hf, 'batting': bat, 'score_away': str(a), 'score_home': str(h)} for a, h in zip(aw, ho)]


g = half(1, '上', 0, 0) + half(1, '下', 0, [7, 1, 3, '', 1]) + half(2, '上', [1, 7, 7, 1, 2, 2], 1) + \
    half(2, '下', 2, [1, 7, 4, 7]) + half(3, '上', 2, 1) + half(3, '下', 2, [3, 7])
n = outcome.smooth_scores(g)
home = [r['score_home'] for r in g]
away = [r['score_away'] for r in g]
assert home[4:9] == ['0', '1', '1', '1', '1'], home    # 1 下：進攻前 0、之後守備時讀到 1 → 這半局有得分，讀錯的 7、3 當沒讀到
assert away[9:15] == ['1', '1', '1', '1', '2', '2'], away     # 2 上：1 → 2，中間讀成 7 的不算、不會變少
assert home[15:19] == ['1'] * 4, home        # 2 下：前後都是 1 → 整個半局 1
assert home[-2:] == ['1', '1'], home         # 整場最後一次進攻：讀到的不可信，用進攻前的
assert g[4]['score_home_raw'] == '7' and 'score_home_raw' not in g[5], g[4:6]      # 原本讀到的留著
assert n >= 9, n
live_like = half(1, '上', 0, 0) + half(1, '下', 0, [0, 1, 1, 1]) + half(2, '上', 0, 1)
assert outcome.smooth_scores(live_like) == 0                    # 讀對的不改
print(f'直播比分修正測試通過（改了 {n} 格：讀成 7、3、讀不到的都修好，真的得分留著）')

# v2.0.72：同一球記了兩筆（12/15、12/17 筆電：按 TAB 蓋住字卡、藍圈不見又出現、投球前瞄準）
def pr(idx, t, res, b=0, s=0, o=0, inn=1, half='上', ring_ok='', track_n=5):
    return {'idx': str(idx), 'unix_time': str(1797518000 + t), 'result': res, 'inning': str(inn), 'half': half,
            'balls': str(b), 'strikes': str(s), 'outs': str(o), 'ring_ok': ring_ok, 'track_n': str(track_n)}


seq = [pr(1, 0, 'STRIKE'),
       pr(2, 20, 'CONTACT', s=1, ring_ok='1', track_n=15), pr(3, 21.8, 'CONTACT', s=1, track_n=17),    # 藍圈不見又出現：留停在本壘那筆
       pr(4, 40, 'CONTACT', s=2, track_n=2), pr(5, 43.8, 'STRIKE', s=2, track_n=6),                     # 按 TAB 字卡晚出現：留有字卡那筆
       pr(6, 60, 'CONTACT', b=1, s=2, track_n=1), pr(7, 61.9, 'BALL', b=1, s=2),                        # 瞄準時藍圈一樣的東西
       pr(8, 80, 'STRIKE', b=2, s=2), pr(9, 82, 'CONTACT', b=2, s=3),                                   # 球數不一樣：不動
       pr(10, 100, 'CONTACT', inn=2), pr(11, 104.5, 'CONTACT', inn=2),                                   # 隔 4 秒以上：不動
       pr(12, 120, 'STRIKE', inn=3), pr(13, 122, 'STRIKE', inn=3),                                      # 兩筆都有字卡：不是這種情況，不動
       pr(14, 140, 'CONTACT', inn=4, half='', track_n=3), pr(15, 141, 'CONTACT', inn=4, half='')]       # 讀不到球數：不動
gone = sorted(int(r['idx']) for r in outcome.same_pitch_dups(seq))
assert gone == [3, 4, 6], gone
import store  # noqa: E402
src = open(os.path.join(ROOT, 'engine', 'bbo_collector.py'), encoding='utf-8').read()
assert 'outcome.same_pitch_dups(rs_)' in src and '"same_pitch_dropped"' in src
assert 'outcome.same_pitch_dups(rs)' in open(os.path.join(ROOT, 'engine', 'store.py'), encoding='utf-8').read()
print(f'同一球記兩筆測試通過（拿掉 {gone}：留有字卡的、藍圈停在本壘的；球數不一樣、隔 4 秒以上、兩筆都有字卡、讀不到球數的不動）')
