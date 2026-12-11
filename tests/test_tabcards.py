# -*- coding: utf-8 -*-
"""TAB 右下卡片的投手左右投（engine/tabcards.py，v2.0.38）。
  python tests/test_tabcards.py

- tests/baseline/tab：12/10 桌機 30 張 TAB 的 Pitcher、Batter 標題列（只有「右投/右打」那一段，沒有玩家 ID），看圖標的右投／左投。
- 貼回 1920、放大 1.75 倍（3360）、筆電 1360 的畫面、存成 jpg 都要認對；沒有 TAB 的畫面要回 None。
- 收集器：TAB 讀到的左右投記到投手卡、每一球寫 throws；收尾補第一次按 TAB 之前的球。
- 以前的場次（tools/dev/add_throws.py）：存下來的 TAB 畫面＋events.csv → pitches.csv、all_pitches.csv 寫 throws。
"""
import csv
import os
import shutil
import sys
import tempfile
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_tab_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import tabcards as T  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info else ''))
    if not ok:
        fails.append(name)


D = os.path.join(ROOT, 'tests', 'baseline', 'tab')
with open(os.path.join(D, 'labels.csv'), encoding='utf-8') as f:
    labels = list(csv.DictReader(f))
Y0 = {'pitcher': 740, 'batter': 904}       # 標題列小圖在 1920 畫面的位置（x 1790）


def frame(crop, which):
    f = np.full((1080, 1920, 3), 40, np.uint8)
    f[Y0[which]:Y0[which] + crop.shape[0], 1790:1790 + crop.shape[1]] = crop
    return f


ok = Counter()
for r in labels:
    c = cv2.imread(os.path.join(D, r['file']))
    f = frame(c, r['card'])
    ok['1920'] += T.hand(f, r['card']) == r['throws']
    ok['3360（Windows 175%）'] += T.hand(cv2.resize(f, (3360, 1890), interpolation=cv2.INTER_CUBIC), r['card'], 1.75) == r['throws']
    ok['1360'] += T.hand(f[1080 - 768:, 1920 - 1360:], r['card']) == r['throws']
    ok['jpg'] += T.hand(cv2.imdecode(cv2.imencode('.jpg', f, [cv2.IMWRITE_JPEG_QUALITY, 70])[1], 1), r['card']) == r['throws']
n = len(labels)
n_l = sum(1 for r in labels if r['throws'] == 'L')
check(f'標題列 {n} 張（左投 {n_l}）：1920／放大 1.75 倍／1360／jpg 都認對', all(v == n for v in ok.values()) and len(ok) == 4, str(dict(ok)))
blank = np.full((1080, 1920, 3), 40, np.uint8)
check('沒有 TAB 的畫面 → None', T.hand(blank) is None and T.hand(blank, 'batter') is None)
pb = frame(cv2.imread(os.path.join(D, labels[0]['file'].replace('_P.', '_B.'))), 'batter')
check('只有 Batter 卡的位置有字 → Pitcher 讀不到', T.hand(pb, 'pitcher') is None and T.hand(pb, 'batter') == 'R')

check('多數決：3 比 1 → 多的', T.vote(Counter(R=3, L=1)) == 'R' and T.vote(Counter(L=2)) == 'L')
check('多數決：差不多就不算', T.vote(Counter(R=1, L=1)) == '' and T.vote(Counter(R=3, L=2)) == '' and T.vote(Counter()) == '')
rows = [{'pitcher_id': 'P0001'}, {'pitcher_id': 'P0002', 'throws': 'R'}, {'pitcher_id': 'P0003'}, {'pitcher_id': ''}]
nf = T.fill_throws(rows, {'P0001': Counter(L=2), 'P0002': Counter(L=3, R=1)})
check('收尾補 throws（讀到的卡每一球都寫；讀錯過的改掉）', nf == 2 and [r.get('throws') for r in rows] == ['L', 'L', None, None], str(rows))
ct = T.card_throws([{'card': 'P1', 'throws': 'R'}, {'card': 'P1', 'throws': 'R'}, {'card': 'P1', 'throws': 'L'},
                    {'card': 'P2', 'throws': 'L'}, {'card': 'P3', 'throws': ''}], key=lambda r: r['card'])
check('所有紀錄每張卡右投／左投', ct == {'P1': 'R', 'P2': 'L'}, str(ct))

# 收集器：TAB 讀到的記到投手卡 → 那張卡之後的球寫 throws
import bbo_collector as bcol  # noqa: E402


class _NoWriter:
    block = True

    def put(self, *a, **k):
        pass


check('pitches.csv 有 throws 欄', 'throws' in bcol.PitchTracker.FIELDS)
tk = bcol.PitchTracker(os.path.join(TMP, 'tk'), _NoWriter(), None, save_images=False)
tk.throws['P0009']['L'] += 1
tk.start(0.0, {}, None, False, pid='P0009')
tk.finish()
tk.start(3.0, {}, None, False, pid='P0010')
tk.finish()
tk.close()
check('每一球寫這張卡的左右投（沒讀到的卡空白）', [r['throws'] for r in tk.rows] == ['L', ''], str([r['throws'] for r in tk.rows]))

# 以前的場次：存下來的 TAB 畫面＋events.csv → pitches.csv、all_pitches.csv
import add_throws as AT  # noqa: E402
gd = os.path.join(os.environ['BBO_DATA'], 'captures', 'bbo_20261210_123202')
os.makedirs(os.path.join(gd, 'tab'))
lab_l = next(r for r in labels if r['throws'] == 'L' and r['card'] == 'pitcher')
lab_r = next(r for r in labels if r['throws'] == 'R' and r['card'] == 'pitcher')
cv2.imwrite(os.path.join(gd, 'tab', 'tab0001.png'), frame(cv2.imread(os.path.join(D, lab_l['file'])), 'pitcher'))
cv2.imwrite(os.path.join(gd, 'tab', 'tab0002.png'), frame(cv2.imread(os.path.join(D, lab_r['file'])), 'pitcher'))
cv2.imwrite(os.path.join(gd, 'tab', 'tab0003.png'), blank)
with open(os.path.join(gd, 'events.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.writer(f)
    w.writerow(['type', 'idx', 'unix_time', 'time', 'info'])      # 跟收集器寫的 events.csv 一樣（12/10 Antigravity 抓到以前寫成 kind）
    w.writerows([['tab', 1, '100.0', '', ''], ['tab', 2, '200.0', '', ''], ['tab', 3, '300.0', '', '']])
head = ['idx', 'unix_time', 'pitcher_id', 'result']
prow = [{'idx': 1, 'unix_time': '90.0', 'pitcher_id': 'P0005', 'result': 'BALL'},      # TAB 之前就投的：收尾一樣補
        {'idx': 2, 'unix_time': '105.0', 'pitcher_id': 'P0005', 'result': 'STRIKE'},   # TAB 1（左投）之後第一球
        {'idx': 3, 'unix_time': '230.0', 'pitcher_id': 'P0006', 'result': 'STRIKE'},   # TAB 2（右投）之後第一球
        {'idx': 4, 'unix_time': '305.0', 'pitcher_id': 'P0007', 'result': 'STRIKE'}]   # TAB 3 不是 TAB 畫面
with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=head)
    w.writeheader()
    w.writerows(prow)
hands, out = AT.add_throws(gd, log=lambda *a: None)
check('以前的場次：TAB 畫面 → 那時候的投手卡', hands == {'P0005': 'L', 'P0006': 'R'}, str(hands))
with open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig') as f:
    got = [r.get('throws') for r in csv.DictReader(f)]
check('寫回 pitches.csv（含 TAB 之前的球）＋備份', got == ['L', 'L', 'R', ''] and os.path.exists(os.path.join(gd, 'pitches.pre_throws.csv')), str(got))
dbf = os.path.join(os.environ['BBO_DATA'], 'db')
os.makedirs(dbf)
ah = ['game', 'idx', 'unix_time', 'pitcher_id', 'result']
arows = [dict(r, game='bbo_20261210_123202') for r in prow] + [{'game': 'bbo_20261209_200000', 'idx': 2, 'unix_time': '1.0', 'pitcher_id': 'P0005', 'result': 'BALL'}]
with open(os.path.join(dbf, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=ah)
    w.writeheader()
    w.writerows(arows)
nw = AT.update_all_pitches(dbf, 'bbo_20261210_123202', out, log=lambda *a: None)
with open(os.path.join(dbf, 'all_pitches.csv'), encoding='utf-8-sig') as f:
    got = [(r['game'][-6:], r.get('throws')) for r in csv.DictReader(f)]
check('all_pitches.csv 只改這場', nw == 3 and got == [('123202', 'L'), ('123202', 'L'), ('123202', 'R'), ('123202', ''), ('200000', '')], str(got))

# ---- 打者卡（v2.0.40，P4-4）：五項等級看顏色、卡的天氣
with open(os.path.join(D, 'batters.csv'), encoding='utf-8') as f:
    blabels = list(csv.DictReader(f))
KEYS = ('power', 'hit', 'speed', 'arm', 'defense', 'wx')


def bframe(crop, zone=False):
    f = np.full((1080, 1920, 3), 40, np.uint8)
    if zone:                                   # 打擊畫面：好球帶白框（右打）
        f[:] = (60, 140, 90)
        cv2.rectangle(f, (867, 749), (1034, 909), (225, 230, 230), 3)
    f[T.PANEL_Y:T.PANEL_Y + crop.shape[0], T.PANEL_X:T.PANEL_X + crop.shape[1]] = crop
    return f


ok = Counter()
bad = []
for r in blabels:
    want = {k: r[k] for k in KEYS}
    f = bframe(cv2.imread(os.path.join(D, r['file'])))
    for name, im, s, lossy in (('1920', f, 1.0, False), ('3360', cv2.resize(f, (3360, 1890), interpolation=cv2.INTER_CUBIC), 1.75, False),
                               ('1360', f[1080 - 768:, 1920 - 1360:], 1.0, False),
                               ('jpg', cv2.imdecode(cv2.imencode('.jpg', f, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 1), 1.0, True)):
        got = T.batter(im, s, lossy)
        w2 = dict(want, wx=want['wx'] if not lossy or want['wx'] in ('晴', '陰') else '')   # jpg：藍色的（雨、雪）不認
        ok[name] += got == w2
        if got != want:
            bad.append((r['file'], name, got))
nb = len(blabels)
check(f'打者卡 {nb} 張（12/10 那場 10 張卡）：等級＋卡的天氣，1920／放大 1.75 倍／1360 都對；jpg 雨雪不認、其他都對',
      all(v == nb for v in ok.values()) and len(ok) == 4, f'{dict(ok)} {bad[:3]}')
check('沒有 TAB 的畫面 → 沒有打者卡', T.batter(blank) is None)

# ---- 投手卡（v2.0.44）：跟打者卡同一種排版、往上 164 像素：體力、控球等級＋卡的天氣
with open(os.path.join(D, 'pitchers.csv'), encoding='utf-8') as f:
    plabels = list(csv.DictReader(f))
ok = Counter()
bad = []
for r in plabels:
    want = {'sta': r['sta'], 'ctl': r['ctl'], 'wx': r['wx']}
    f = np.full((1080, 1920, 3), 40, np.uint8)
    crop = cv2.imread(os.path.join(D, r['file']))
    f[T.PANEL_Y + T.PIT_DY:T.PANEL_Y + T.PIT_DY + crop.shape[0], T.PANEL_X:T.PANEL_X + crop.shape[1]] = crop
    for name, im, s, lossy in (('1920', f, 1.0, False), ('3360', cv2.resize(f, (3360, 1890), interpolation=cv2.INTER_CUBIC), 1.75, False),
                               ('1360', f[1080 - 768:, 1920 - 1360:], 1.0, False),
                               ('jpg', cv2.imdecode(cv2.imencode('.jpg', f, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 1), 1.0, True)):
        got = T.pitcher(im, s, lossy)
        w2 = dict(want, wx=want['wx'] if not lossy or want['wx'] in ('晴', '陰') else '')
        ok[name] += got == w2
        if got != w2:
            bad.append((r['file'], name, got))
npc = len(plabels)
check(f'投手卡 {npc} 張（12/10 那場 5 張卡）：體力、控球等級＋卡的天氣，1920／放大 1.75 倍／1360 都對；jpg 雨雪不認',
      all(v == npc for v in ok.values()) and len(ok) == 4, f'{dict(ok)} {bad[:3]}')
check('沒有 TAB 的畫面 → 沒有投手卡', T.pitcher(blank) is None)
rows_p = [{'pitcher_id': 'P1'}, {'pitcher_id': 'P1', 'pit_wx': '晴'}, {'pitcher_id': 'P2'}]
votes_p = {'P1': Counter({('最上', '最上', '陰'): 3, ('最上', '最上', ''): 1}), 'P2': Counter({('', '上', '晴'): 1, ('', '上', '陰'): 1})}
np_ = T.fill_pitchers(rows_p, votes_p)
check('投手卡多數決寫進每一球（讀不一致的卡不寫）', np_ == 2 and rows_p[0]['pit_wx'] == '陰' and rows_p[1]['pit_sta'] == '最上'
      and 'pit_wx' not in rows_p[2], str(rows_p))
check('卡的天氣跟這局的天氣：一樣／被剋／無關',
      (T.wx_match('雨', '雨'), T.wx_match('雨', '雪'), T.wx_match('晴', '陰'), T.wx_match('晴', '雨'), T.wx_match('', '晴'))
      == ('same', 'against', 'against', 'neutral', ''))

# 一個一個打席：TAB 讀到的打者卡寫進那個打席的每一球
A = {'bat_power': '極上', 'bat_hit': '超上', 'bat_speed': '極上', 'bat_arm': '極上', 'bat_def': '超上', 'bat_wx': '雨'}
Bc = dict(A, bat_power='最上', bat_wx='陰')
pr = [{'unix_time': t, 'balls': b, 'strikes': s, 'inning': '3', 'half': '上', 'game': 'g'} for t, b, s in
      ((10, 0, 0), (15, 0, 1), (20, 1, 1), (40, 0, 0), (45, 0, 1), (70, 0, 0), (75, '', ''), (90, 0, 0))]
check('一個一個打席（0-0 開始新的；球數讀不到跟著上一球）', [len(g) for g in T.pa_groups(pr)] == [3, 2, 2, 1])
nfb = T.fill_batters(pr, [(8, A), (42, Bc), (69, A), (72, Bc), (200, A)])
check('打者卡寫進那個打席（TAB 在打席中間按也算；同一個打席讀到兩張不一樣的不寫；太久以後的不算）',
      nfb == 5 and [r.get('bat_wx') for r in pr] == ['雨', '雨', '雨', '陰', '陰', None, None, None],
      str([r.get('bat_wx') for r in pr]))
check('pitches.csv 有打者卡的欄', all(k in bcol.PitchTracker.FIELDS for k in T.BAT_FIELDS))
srows = [dict(A, mybox_w=w, mybox_h=h, weather=wx, mybox_color='white') for w, h, wx in
         ((1.02, 1.03, '雨'), (1.00, 1.01, '雨'), (0.94, 0.95, '晴'), (0.96, 0.95, '陰'), (0.90, 0.92, '雪'), (0.92, 0.92, '雪'))]
srows += [dict(A, mybox_w=0.75, mybox_h=0.76, weather='雨', mybox_color='yellow'),     # 縮框：另外算
          dict(A, mybox_w=0.80, mybox_h=0.80, weather='雨', mybox_color=''),           # 看不出顏色（多半是縮框）：不算
          {'mybox_w': 0.9, 'mybox_color': 'white'}]                                   # 沒讀到打者卡的放框
sl = T.size_lines(srows)
check('框的大小：同一張卡（五項等級＋卡的天氣）比自己，只算放框；縮框另外列',
      sl == ['放框（同一張卡比自己）：天氣對到比無關 寬 +6%（1 張卡、2 球）；被剋比無關 寬 -4%（1 張卡、2 球）',
             '  極上/超上/極上/極上/超上・雨：天氣對到 2 球 1.02×1.03｜無關 2 球 0.96×0.95｜被剋 2 球 0.92×0.92',
             '縮框（四個角黃色）1 球：寬 0.75，放框 7 球 0.94'], str(sl))

# 以前的場次：打擊畫面的 TAB → 打者卡寫進那個打席；鏡頭在外野時按的不算
gd2 = os.path.join(os.environ['BBO_DATA'], 'captures', 'bbo_20261210_200000')
os.makedirs(os.path.join(gd2, 'tab'))
c1 = cv2.imread(os.path.join(D, blabels[0]['file']))      # 黃龍義（雨）
c2 = cv2.imread(os.path.join(D, blabels[1]['file']))      # 林立（陰）
cv2.imwrite(os.path.join(gd2, 'tab', 'tab0001.png'), bframe(c1, zone=True))
cv2.imwrite(os.path.join(gd2, 'tab', 'tab0002.png'), bframe(c2, zone=False))   # 鏡頭在外野（沒有好球帶）
with open(os.path.join(gd2, 'events.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.writer(f)
    w.writerow(['type', 'idx', 'unix_time', 'time', 'info'])
    w.writerows([['tab', 1, '100.0', '', ''], ['tab', 2, '150.0', '', '']])
head2 = ['idx', 'unix_time', 'pitcher_id', 'result', 'balls', 'strikes', 'inning', 'half']
prow2 = [{'idx': i, 'unix_time': t, 'pitcher_id': 'P0001', 'result': 'STRIKE', 'balls': b, 'strikes': s, 'inning': '1', 'half': '下'}
         for i, t, b, s in ((1, '104.0', 0, 0), (2, '110.0', 0, 1), (3, '155.0', 0, 0))]
with open(os.path.join(gd2, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=head2)
    w.writeheader()
    w.writerows(prow2)
_, out2 = AT.add_throws(gd2, log=lambda *a: None)
with open(os.path.join(gd2, 'pitches.csv'), encoding='utf-8-sig') as f:
    got = [(r.get('bat_power'), r.get('bat_wx')) for r in csv.DictReader(f)]
check('以前的場次補打者卡（打擊畫面才算）', got == [('極上', '雨'), ('極上', '雨'), ('', '')], str(got))

shutil.rmtree(TMP, ignore_errors=True)
print()
if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
