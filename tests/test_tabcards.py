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
tk.start(0.5, {'visible': True}, 0.0, False, pid='P0009')       # 看得到記分板的一球（v2.0.91：從來沒看過記分板又沒字卡的不記）
tk.finish()
tk.start(3.5, {'visible': True}, 3.0, False, pid='P0010')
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
KEYS = ('power', 'hit', 'speed', 'arm', 'defense', 'wx', 'wx2', 'train', 'pot')     # wx2：第二個天氣（v2.0.64；整個灰色的圓＝陰，使用者 2026-12-23 看圖確認）；pot：潛能（v2.0.66）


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
        if lossy and got and got.get('wx2') in ('', want['wx2']) and want['wx2'] != '晴':
            w2['wx2'] = got['wx2']          # jpg 的第二個天氣：只有晴一定要認得，其他讀不到也行（不能認錯）
        ok[name] += got == w2
        if got != w2:
            bad.append((r['file'], name, got))
nb = len(blabels)
check(f'打者卡 {nb} 張（12/10 那場 10 張卡）：等級＋卡的天氣＋第二個天氣＋訓練種類＋潛能，1920／放大 1.75 倍／1360 都對；jpg 雨雪不認、其他都對',
      all(v == nb for v in ok.values()) and len(ok) == 4, f'{dict(ok)} {bad[:3]}')
check('沒有 TAB 的畫面 → 沒有打者卡', T.batter(blank) is None)

# ---- 投手卡（v2.0.44）：跟打者卡同一種排版、往上 164 像素：體力、控球等級＋卡的天氣
with open(os.path.join(D, 'pitchers.csv'), encoding='utf-8') as f:
    plabels = list(csv.DictReader(f))
ok = Counter()
bad = []
for r in plabels:
    want = {'sta': r['sta'], 'ctl': r['ctl'], 'wx': r['wx'], 'train': r['train'], 'pot': r['pot']}     # train：訓練種類（v2.0.64）；pot：潛能（v2.0.66）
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
check(f'投手卡 {npc} 張（12/10 那場 5 張卡）：體力、控球等級＋卡的天氣＋訓練種類＋潛能（中間一個長名字的也讀到），1920／放大 1.75 倍／1360 都對；jpg 雨雪不認',
      all(v == npc for v in ok.values()) and len(ok) == 4, f'{dict(ok)} {bad[:3]}')
check('沒有 TAB 的畫面 → 沒有投手卡', T.pitcher(blank) is None)
rows_p = [{'pitcher_id': 'P1'}, {'pitcher_id': 'P1', 'pit_wx': '晴'}, {'pitcher_id': 'P2'}]
votes_p = {'P1': Counter({('最上', '最上', '陰'): 3, ('最上', '最上', ''): 1}), 'P2': Counter({('', '上', '晴'): 1, ('', '上', '陰'): 1})}
np_ = T.fill_pitchers(rows_p, votes_p)
check('投手卡多數決寫進每一球（讀不一致的卡不寫）', np_ == 2 and rows_p[0]['pit_wx'] == '陰' and rows_p[1]['pit_sta'] == '最上'
      and 'pit_wx' not in rows_p[2], str(rows_p))
# v2.0.66：每一欄分開多數決，潛能讀成 ? 的那次不算反對
vp = T.pit_vote(Counter({('最上', '上', '晴', '', '傳說:綠'): 2, ('最上', '上', '晴', '', '?:綠'): 2, ('最上', '上', '', '', '傳說:綠'): 1}))
check('投手卡每一欄分開多數決（潛能讀成 ? 的不算反對、讀不到的天氣不算）', vp == ('最上', '上', '晴', '', '傳說:綠'), str(vp))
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
pr2 = [{'unix_time': t, 'balls': b, 'strikes': 0, 'inning': '3', 'half': '上', 'game': 'g'} for t, b in ((10, 0), (15, 1), (40, 0))]
n2 = T.fill_batters(pr2, [(8, dict(A, bat_pot='快速傳球:綠|飛身撲球大師:紫')), (12, dict(A, bat_pot='快速傳球:綠|?:紫')),
                          (38, dict(A, bat_pot='?:綠|安打大師:紫'))])
check('同一個打席的打者卡：潛能讀成 ? 的那次不算不一樣（v2.0.66）',
      n2 == 3 and [r.get('bat_pot') for r in pr2] == ['快速傳球:綠|飛身撲球大師:紫'] * 2 + ['?:綠|安打大師:紫'], str(pr2))
check('pitches.csv 有投手卡潛能的欄', 'pit_pot' in bcol.PitchTracker.FIELDS and 'bat_pot' in bcol.PitchTracker.FIELDS)
srows = [dict(A, mybox_w=w, mybox_h=h, weather=wx, mybox_color='white') for w, h, wx in
         ((1.02, 1.03, '雨'), (1.00, 1.01, '雨'), (0.94, 0.95, '晴'), (0.96, 0.95, '陰'), (0.90, 0.92, '雪'), (0.92, 0.92, '雪'))]
srows += [dict(A, mybox_w=0.75, mybox_h=0.76, weather='雨', mybox_color='yellow'),     # 縮框：另外算
          dict(A, mybox_w=0.80, mybox_h=0.80, weather='雨', mybox_color=''),           # 看不出顏色（多半是縮框）：不算
          {'mybox_w': 0.9, 'mybox_color': 'white'}]                                   # 沒讀到打者卡的放框
sl = T.size_lines(srows)
check('框的大小：同一張卡（五項等級＋卡的天氣）比自己，只算放框；太少寫球數不夠；縮框另外列',
      sl == ['放框（同一張卡比自己、兩好球前）比「兩個都無關」：第一對到 球數不夠（1 張卡、2 球）；第一被剋 球數不夠（1 張卡、2 球）',
             '放框（同一張卡比自己、兩好球前）比「第一對到」：第一被剋 球數不夠（1 張卡、2 球）',
             '  極上/超上/極上/極上/超上・雨：雨（第一對到）2 球 1.02×1.03｜雪（第一被剋）2 球 0.92×0.92｜晴（都無關）1 球 0.94×0.95｜陰（都無關）1 球 0.96×0.95',
             '縮框（四個角黃色）1 球：寬 0.75，放框 7 球 0.94'], '\n'.join(sl))

# 第一天氣 × 第二天氣（v2.0.88，工作單 #16）
_WX = '晴陰雨雪'
_m = {(a, b): ''.join({'same': '對', 'second': '二', 'half': '半', 'against': '剋', 'second_against': '弱', 'neutral': '無', '': '?'}[
      T.bat_wx_match({'bat_wx': a, 'bat_wx2': b, 'weather': w})] for w in _WX) for a in _WX for b in ('',) + tuple(_WX)}
check('打者卡兩個天氣 × 這局的天氣（晴陰雨雪）：第一對到／第一被剋第二對到／只有第二對到、被剋／都無關；沒有第二天氣',
      [_m[k] for k in (('晴', '陰'), ('晴', '雪'), ('晴', '雨'), ('雪', '雨'), ('雪', '陰'), ('雨', '雪'), ('陰', '晴'), ('陰', '雪'), ('晴', ''), ('雪', ''))]
      == ['對半無無', '對剋弱二', '對剋二弱', '無無半對', '弱二剋對', '無無對半', '半對無無', '剋對弱二', '對剋無無', '無無剋對'], str(_m))
check('兩個天氣讀到一樣（多半是第一天氣讀錯）→ 不算', all(_m[(w, w)] == '????' for w in _WX), str(_m))
_two = {'bat_wx': '雪', 'bat_wx2': '', 'bat_pot': '安打大師:綠|打擊王牌:紫'}
check('第二天氣沒讀到（有兩個潛能＝老兵卡、一定有；直播認不出藍色的）→ 只有第一對到才算；只有一個潛能＝真的沒有',
      [T.bat_wx_match(dict(_two, weather=w)) for w in _WX] == ['', '', '', 'same']
      and [T.bat_wx_match(dict(_two, bat_pot='傳說:綠', source='video_own', weather=w)) for w in _WX] == ['', '', '', 'same']
      and [T.bat_wx_match(dict(_two, bat_pot='傳說:綠', weather=w)) for w in _WX] == ['neutral', 'neutral', 'against', 'same'])
check('這局的天氣、卡的天氣不知道 → 不算', T.bat_wx_match(dict(A)) == '' and T.bat_wx_match({'bat_wx2': '晴', 'weather': '晴'}) == '')


def _wx_rows(card, wx, wx2, widths, strikes='0'):
    return [dict(A, bat_power=card[0], bat_hit=card[1], bat_wx=wx, bat_wx2=wx2, bat_pot='安打大師:綠|打擊王牌:紫', weather=w, strikes=strikes,
                 mybox_w=str(x), mybox_h=str(x), mybox_color='white') for w, xs in widths.items() for x in xs]


wrows = []
for card in (('最上', '超上'), ('超上', '最上'), ('上', '超上')):      # 第二天氣剛好是剋第一天氣的那個：有「都無關」的局
    wrows += _wx_rows(card, '晴', '陰', {'晴': (1.05,) * 4, '陰': (0.99,) * 4, '雨': (1.0,) * 2, '雪': (1.0,) * 2})
for card in (('最上', '最上'), ('超上', '超上'), ('上', '最上')):      # 第二天氣在另一組：每一種天氣都跟其中一個有關，沒有「都無關」
    wrows += _wx_rows(card, '雪', '陰', {'雪': (1.0,) * 4, '陰': (0.95,) * 4, '晴': (0.97,) * 4, '雨': (0.87,) * 4})
wrows += _wx_rows(('最上', '超上'), '晴', '陰', {'晴': (1.30,) * 9, '雨': (0.80,) * 9}, strikes='2')       # 兩好球的框大小會變：不比
wrows += _wx_rows(('最上', '超上'), '晴', '晴', {'晴': (0.94,) * 3, '陰': (1.10,) * 3})                    # 第一天氣讀錯的：不比
wrows += _wx_rows(('最上', '超上'), '晴', '', {'雨': (0.5,) * 2})                                           # 第二天氣沒讀到：不比
wl = T.size_lines(wrows)
check('框的大小 × 兩個天氣：以前算「被剋」的，第二天氣對到的分開；沒有「都無關」的卡跟自己第一對到的局比；讀錯、沒讀到的不算、有寫幾球',
      wl[:2] == ['放框（同一張卡比自己、兩好球前）比「兩個都無關」：第一對到 寬 +5%（3 張卡、12 球）；第一被剋、第二對到 寬 -1%（3 張卡、12 球）',
                 '放框（同一張卡比自己、兩好球前）比「第一對到」：第一被剋、第二對到 寬 -6%（3 張卡、12 球）；只有第二對到 寬 -5%（3 張卡、12 球）；'
                 '只有第二被剋 寬 -3%（3 張卡、12 球）；第一被剋 寬 -13%（3 張卡、12 球）']
      and any(x.startswith('  超上/最上/極上/極上/超上・晴＋陰：晴（第一對到）4 球 1.05×1.05｜陰（第一被剋、第二對到）4 球 0.99×0.99｜雨（都無關）2 球') for x in wl)
      and '沒有算：第二天氣沒讀到 2 球、兩個天氣讀到一樣 6 球（多半是第一天氣讀錯）' in wl, '\n'.join(wl))

# 以前記的「灰」＝陰天：讀的時候換，原始檔不動（v2.0.88）
import store
dbg = os.path.join(os.environ['BBO_DATA'], 'db_gray')
os.makedirs(dbg)
with open(os.path.join(dbg, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.writer(f)
    w.writerow(['game', 'idx', 'unix_time', 'result', 'bat_wx', 'bat_wx2'])
    w.writerows([['bbo_20261219_144700', i, 100 + 20 * i, 'STRIKE', '晴', x] for i, x in enumerate(('灰', '雪', ''), 1)])
raw0 = open(os.path.join(dbg, 'all_pitches.csv'), 'rb').read()
got = [r.get('bat_wx2') for r in store.load(dbg)]
check('以前記成「灰」的第二天氣：讀的時候換成「陰」，檔案不動', got == ['陰', '雪', ''] and open(os.path.join(dbg, 'all_pitches.csv'), 'rb').read() == raw0, str(got))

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

# ---- 投手卡的球種表（v2.0.52，P4-8）：三行兩格，名字＋等級（同一個顏色）
with open(os.path.join(D, 'pitch_menus.csv'), encoding='utf-8') as f:
    mlabels = list(csv.DictReader(f))
want_menu = {}
for r in mlabels:
    want_menu.setdefault(r['file'], []).append((r['name'], r['grade']))
PY = T.PANEL_Y + T.PIT_DY


def pframe(crop):
    f = np.full((1080, 1920, 3), 40, np.uint8)
    f[PY:PY + crop.shape[0], T.PANEL_X:T.PANEL_X + crop.shape[1]] = crop
    return f


def variants(f):
    return (('1920', f, 1.0, False), ('3360', cv2.resize(f, (3360, 1890), interpolation=cv2.INTER_CUBIC), 1.75, False),
            ('1360', f[1080 - 768:, 1920 - 1360:], 1.0, False),
            ('jpg', cv2.imdecode(cv2.imencode('.jpg', f, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 1), 1.0, True))


ok, bad = Counter(), []
for fn, want in want_menu.items():
    for name, im, sc, lossy in variants(pframe(cv2.imread(os.path.join(D, fn)))):
        got = [(x['name'], x['grade']) for x in T.pitch_menu(im, sc, lossy) or []]
        ok[name] += got == want
        if got != want:
            bad.append((fn, name, got))
nm_ = len(want_menu)
check(f'球種表 {nm_} 張投手卡（{len(mlabels)} 格、{len({r["name"] for r in mlabels})} 種名字、6 種等級裡的 5 種）：'
      '1920／放大 1.75 倍／1360／jpg 名字和等級都對', all(v == nm_ for v in ok.values()) and len(ok) == 4, f'{dict(ok)} {bad[:2]}')
check('沒有 TAB 的畫面 → 沒有球種表', T.pitch_menu(blank) is None)
check('只有 5 個球種的卡：第 6 格是空的不列', len(T.pitch_menu(pframe(cv2.imread(os.path.join(D, 'p1210_0080.png'))))) == 5)

# 沒看過的名字：拿掉自己那張做的樣板考（5 張輪流）→ 認不出來就留空，不能認成別的（H-二縫／V-二縫、阿草指叉／阿三指叉、S-曲球／ES曲球 只差一個字）
import build_tab_names as BTN  # noqa: E402
allsamp = BTN.samples()
wrong, unk, okn, tot_new = [], 0, 0, 0
for fn, want in want_menu.items():
    tag = os.path.splitext(fn)[0]
    tp = {}
    for nm, g, tg, win in allsamp:
        if not tg.startswith(tag):
            tp.setdefault(nm, []).append(T._center(T.name_feat(win)))
    for name, im, sc, lossy in variants(pframe(cv2.imread(os.path.join(D, fn)))):
        for x, (wn, wg) in zip(T.pitch_menu(im, sc, lossy, templates=tp) or [], want):
            if wn in tp:
                okn += x['name'] == wn
            else:
                tot_new += 1
                unk += x['name'] == ''
            if x['name'] and x['name'] != wn:
                wrong.append((fn, name, wn, x['name'], x['score']))
check(f'拿掉自己那張的樣板考：看過的名字都認對、沒看過的 {tot_new} 格都留空（不認錯）',
      not wrong and unk == tot_new and okn > 0, f'認錯 {wrong[:3]}、留空 {unk}/{tot_new}')

check('球種表字串＋解析', T.menu_str([{'name': '四縫線', 'grade': '最上'}, {'name': '', 'grade': '上'}]) == '四縫線:最上|?:上'
      and T.parse_menu('四縫線:最上|?:上') == [('四縫線', '最上'), ('?', '上')])
mv = T.menu_vote(Counter({'四縫線:最上|?:上|滑球:上': 2, '四縫線:最上|阿草指叉:上|滑球:上': 1, '四縫線:最上|阿草指叉:上': 1}))
check('球種表多數決：每一格分開投，讀成 ? 的不算反對；格數用最多次的', mv == '四縫線:最上|阿草指叉:上|滑球:上', mv)
check('球種表多數決：同一格兩個名字一樣多 → ?', T.menu_vote(Counter({'A:上': 1, 'B:上': 1})) == '?:上')
mix = T.menu_vote(Counter({'四縫線:極上|C-變速:最上|?:極上': 5, '四縫線:極上|C-變速:最上|指叉球:超上': 2}))
check('球種表多數決：別張卡（等級組合不一樣）混進來不算，認不出來的那格不會被別張卡的名字蓋掉', mix == '四縫線:極上|C-變速:最上|?:極上', mix)
import add_throws as ADT  # noqa: E402
pts_ = [(100.0, 'P1'), (110.0, 'P1'), (150.0, 'P2'), (160.0, 'P2')]
check('以前的場次：TAB 前後兩球同一張卡才算；換投手、換局之間按的 TAB 不算',
      ADT.card_at(pts_, 105.0) == 'P1' and ADT.card_at(pts_, 130.0) == '' and ADT.card_at(pts_, 155.0) == 'P2'
      and ADT.card_at(pts_, 50.0) == 'P1' and ADT.card_at(pts_, 170.0) == 'P2')
mrows = [{'pitcher_id': 'P1', 'pitch': '滑球'}, {'pitcher_id': 'P1', 'pitch': '曲球'}, {'pitcher_id': 'P2', 'pitch': '滑球'}]
nfm = T.fill_menus(mrows, {'P1': Counter({'四縫線:最上|滑球:上': 2})})
check('球種表寫進這張卡的每一球；這球的球種在表上的等級', nfm == 2 and T.pitch_grade(mrows[0]) == '上'
      and T.pitch_grade(mrows[1]) == '' and T.pitch_grade(mrows[2]) == '' and 'pit_menu' not in mrows[2])
check('所有紀錄每張卡的球種表', T.menu_of(mrows, key=lambda r: r['pitcher_id']) == {'P1': [('四縫線', '最上'), ('滑球', '上')]})
check('pitches.csv 有 pit_menu 欄', T.MENU_FIELD in bcol.PitchTracker.FIELDS)
tk2 = bcol.PitchTracker(os.path.join(TMP, 'tk2'), _NoWriter(), None, save_images=False)
tk2.pit_menu['P0009']['四縫線:最上|滑球:上'] += 2
tk2.start(0.5, {'visible': True}, 0.0, False, pid='P0009')
tk2.finish()
tk2.close()
check('收集器：每一球寫這張卡的球種表', tk2.rows[0].get('pit_menu') == '四縫線:最上|滑球:上', str(tk2.rows[0].get('pit_menu')))

# 自動補樣板：一張卡只剩一格認不出來、這張卡投過（≥3 球）不在表上的球種只剩一個 → 那一格就是那個球種
base_tp = T.name_templates(reload=True)
fr1 = pframe(cv2.imread(os.path.join(D, 'p1210_0001.png')))      # 四縫線 C-變速 強化s-curv 滑球 V-二縫 阿草指叉


def without(*names):
    T._NAMES = {k: v for k, v in base_tp.items() if k not in names}


def reads_of(fr, n=2):
    return {'P0001': [T.slim(T.pitch_menu(fr, detail=True)) for _ in range(n)]}


without('阿草指叉')
rd = reads_of(fr1)
check('（拿掉阿草指叉的樣板）第 6 格認不出來', [x['name'] for x in rd['P0001'][0]][5] == '')
th = [{'pitcher_id': 'P0001', 'pitch': p} for p in ['四縫線'] * 5 + ['滑球'] * 4 + ['阿草指叉'] * 3 + ['C-變速'] * 2]
without('阿草指叉')
check('不補：只投了 2 球', T.auto_label(reads_of(fr1), [r for r in th if r['pitch'] != '阿草指叉'] + th[9:11], 'g') == [])
without('阿草指叉')
check('不補：只讀到一次 TAB', T.auto_label(reads_of(fr1, 1), th, 'g') == [])
without('阿草指叉')
th2 = th + [{'pitcher_id': 'P0001', 'pitch': '指叉球'}] * 3
check('不補：不在表上的球種有兩個（不知道是哪個）', T.auto_label(reads_of(fr1), th2, 'g') == [])
without('阿草指叉')
th3 = th + [{'pitcher_id': 'P0001', 'pitch': p} for p in ['曲球', '卡特球', 'S-曲球'] for _ in range(3)]
check('不補：投過的球種比表上的格子多（卡記錯）', T.auto_label(reads_of(fr1), th3, 'g') == [])
without('阿草指叉', '強化s-curv')
check('不補：兩格認不出來', T.auto_label(reads_of(fr1), th, 'g') == [])
without('阿草指叉')
rd = reads_of(fr1)
got = T.auto_label(rd, th, 'bbo_test')
lp = os.path.join(os.environ['BBO_DATA'], 'learned')
with np.load(os.path.join(lp, T.NAMES_FILE)) as z:
    lk = list(z.files)
check('補了：第 6 格＝阿草指叉，寫進 learned（記一筆）', got == [('P0001', 5, '阿草指叉')] and lk == ['name|阿草指叉|auto_bbo_test_P0001_5']
      and os.path.exists(os.path.join(lp, T.NAMES_LOG)), f'{got} {lk}')
mv2 = T.menu_vote(T.rematch(rd)['P0001'])
check('補了之後重新比：球種表認全', mv2.split('|')[5] == '阿草指叉:最上', mv2)
without('阿草指叉')       # 只剩 learned 補的那個樣板也認得
T._NAMES['阿草指叉'] = T.name_templates(reload=True)['阿草指叉'][-1:]
check('learned 補的樣板認得到（放大 1.75 倍也是）',
      T.pitch_menu(cv2.resize(fr1, (3360, 1890), interpolation=cv2.INTER_CUBIC), 1.75)[5]['name'] == '阿草指叉')
import add_tab_names as ATN  # noqa: E402
ATN.main(['--undo'])
check('--undo 拿掉自動補的', ATN.learned_keys() == [] and '阿草指叉' in T.name_templates(reload=True))

# 以前的場次：add_throws 補球種表（比賽當下的 png 自動補樣板）；沒有 pitches.csv 的跳過
gd3 = os.path.join(os.environ['BBO_DATA'], 'captures', 'bbo_20261210_210000')
os.makedirs(os.path.join(gd3, 'tab'))
cv2.imwrite(os.path.join(gd3, 'tab', 'tab0001.png'), fr1)
cv2.imwrite(os.path.join(gd3, 'tab', 'tab0002.png'), fr1)
with open(os.path.join(gd3, 'events.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.writer(f)
    w.writerow(['type', 'idx', 'unix_time', 'time', 'info'])
    w.writerows([['tab', 1, '100.0', '', ''], ['tab', 2, '105.5', '', '']])
prow3 = [{'idx': i + 1, 'unix_time': f'{101 + i}.0', 'pitcher_id': 'P0001', 'result': 'BALL', 'pitch': p} for i, p in enumerate(
    ['四縫線'] * 5 + ['滑球'] * 4 + ['阿草指叉'] * 3)]
with open(os.path.join(gd3, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(prow3[0]))
    w.writeheader()
    w.writerows(prow3)
without('阿草指叉')
logs = []
AT.add_throws(gd3, log=logs.append)
with open(os.path.join(gd3, 'pitches.csv'), encoding='utf-8-sig') as f:
    got = [r.get('pit_menu') for r in csv.DictReader(f)]
check('以前的場次補球種表（自動補了阿草指叉）', got[0] == '四縫線:最上|C-變速:上|強化s-curv:上|滑球:上|V-二縫:上|阿草指叉:最上'
      and len(set(got)) == 1 and any('自動補樣板' in x for x in logs), f'{got[0]} {logs[-1:]}')
ATN.main(['--undo'])
T.name_templates(reload=True)
empty = os.path.join(os.environ['BBO_DATA'], 'captures', 'bbo_20261203_074535')
os.makedirs(empty)
check('沒有 pitches.csv 的場次跳過（不噴錯）', AT.add_throws(empty, log=lambda *a: None) == ({}, None))

# v2.0.54：卡片淡入中（顏色還沒出來）的球種表不算
m_ok = T.pitch_menu(fr1)
dim = fr1.copy()
dim[PY:PY + 164, T.PANEL_X:] = (dim[PY:PY + 164, T.PANEL_X:].astype(np.float32) * 0.55).astype(np.uint8)
m_dim = T.pitch_menu(dim)
check('球種表讀好了才算：每一格都看得出等級顏色（卡片淡入中的不算）',
      T.menu_ready(m_ok) and m_dim is not None and not T.menu_ready(m_dim) and not T.menu_ready([]), str([x['grade'] for x in m_dim or []]))
gd4 = os.path.join(os.environ['BBO_DATA'], 'captures', 'bbo_20261210_220000')
os.makedirs(os.path.join(gd4, 'tab'))
cv2.imwrite(os.path.join(gd4, 'tab', 'tab0001.png'), dim)
shutil.copy(os.path.join(gd3, 'events.csv'), os.path.join(gd4, 'events.csv'))
shutil.copy(os.path.join(gd3, 'pitches.pre_throws.csv'), os.path.join(gd4, 'pitches.csv'))
AT.add_throws(gd4, log=lambda *a: None)
with open(os.path.join(gd4, 'pitches.csv'), encoding='utf-8-sig') as f:
    got4 = [r.get('pit_menu') for r in csv.DictReader(f)]
check('以前的場次：淡入中的 TAB 畫面不寫球種表', not any(got4), str(got4[:2]))

# 收集認不出來的名字給 Claude 看圖標
import collect_tab_names as CTN  # noqa: E402
without('阿草指叉', '強化s-curv')
outd = os.path.join(TMP, 'tabnames_out')
gr = CTN.collect([gd3, empty], outd, known=True, log=lambda *a: None)
with open(os.path.join(outd, 'index.csv'), encoding='utf-8-sig') as f:
    idx = list(csv.DictReader(f))
check('收集：認不出來的 2 種名字各一張小圖（同一個字形併成一組）、提示寫這張卡投過但表上沒有的球種',
      len(gr) == 2 and all(r['reads'] == '2' for r in idx) and all('阿草指叉' in r['hint'] for r in idx)
      and os.path.exists(outd + '.zip') and len(os.listdir(os.path.join(outd, 'known'))) == 4, str(idx))
T.name_templates(reload=True)

# 收集打者卡的潛能、名字條（v2.0.64）：gd2 的兩張 TAB（兩張不同的打者卡）→ 打者卡名字條 2 種、潛能 1～2 種
import collect_tab_cards as CTC  # noqa: E402
outc = os.path.join(TMP, 'tabcards_out')
grc = CTC.collect([gd2], outc, log=lambda *a: None)
with open(os.path.join(outc, 'index.csv'), encoding='utf-8-sig') as f:
    idxc = list(csv.DictReader(f))
check('收集訓練種類、潛能、名字條：兩張不同的打者卡 → 名字條 2 種、潛能牌子 3～4 種、每組有五項等級的提示、打包成 zip',
      len(grc['name_b']) == 2 and 1 <= len(grc['title_b']) <= 2 and 3 <= len(grc['pot_b']) <= 4
      and all(r['hint'] for r in idxc if r['kind'] == 'name_b') and os.path.exists(outc + '.zip'), str(idxc))
grk = CTC.collect([gd2], outc + '_pot', log=lambda *a: None, kinds=['pot_b'])
check('收集只要潛能（--kinds pot_b）', list(grk) == ['pot_b'] and len(grk['pot_b']) == len(grc['pot_b']), str(list(grk)))
# 潛能牌子的排法：打者卡兩個（左、右）、投手卡一個放中間（12/10 那場真的投手卡小圖）
pf = np.full((1080, 1920, 3), 40, np.uint8)
pc = cv2.imread(os.path.join(D, plabels[0]['file']))
pf[T.PANEL_Y + T.PIT_DY:T.PANEL_Y + T.PIT_DY + pc.shape[0], T.PANEL_X:T.PANEL_X + pc.shape[1]] = pc
check('潛能牌子：打者卡左右兩個、投手卡（傳說）中間一個、沒有 TAB 沒有',
      [k for k, _ in T.pot_slots(bframe(c1))] == ['L', 'R'] and [k for k, _ in T.pot_slots(pf, 'pitcher')] == ['C']
      and T.pot_slots(blank) == [], str([k for k, _ in T.pot_slots(bframe(c1))]))
# 訓練種類的樣板：拿掉自己那張考，沒有認錯（只有一張的名字留空）
import build_tab_train as BTT  # noqa: E402
check('訓練種類：12/14 桌機標好的 95 張拿掉自己那張考，0 認錯', BTT.main(['--check']) == 0)
import build_tab_pots as BTP  # noqa: E402
check('潛能：12/14 桌機標好的 1,013 張（178 種）拿掉自己考、拿掉整個名字考（沒看過的潛能），0 認錯', BTP.main(['--check']) == 0)

# 球種等級 vs 球速、轉彎（不同的卡混在一起比）
import movement  # noqa: E402
gr_rows = []
for i in range(10):
    gr_rows.append({'result': 'STRIKE', 'pitch': '四縫線', 'speed': '160', 'pit_menu': '四縫線:最上|滑球:上', 'card': 'A',
                    'mv_bu': '0.1', 'mv_bv': '0'})
    gr_rows.append({'result': 'BALL', 'pitch': '四縫線', 'speed': '150', 'pit_menu': '四縫線:上', 'card': 'B',
                    'mv_bu': '0.2', 'mv_bv': '0'})
gl = movement.grade_lines(gr_rows)
check('同一個球種、卡上的等級不同：球速、轉彎', gl == ['四縫線：上 150.0 km/h、轉 0.6 格（10 球、1 張卡）｜最上 160.0 km/h、轉 0.3 格（10 球、1 張卡）'], str(gl))

# 潛能 × 框的大小（v2.0.67）：天氣的潛能同一張卡比自己；其他潛能跟力量、打擊等級一樣的卡比
def _pb(grades, wx, pot, inning_wx, w, color='white'):
    g = grades.split('/')
    return {'bat_power': g[0], 'bat_hit': g[1], 'bat_speed': g[2], 'bat_arm': g[3], 'bat_def': g[4], 'bat_wx': wx,
            'bat_pot': pot, 'weather': inning_wx, 'mybox_w': str(w), 'mybox_color': color}


GA, GB = '極上/超上/極上/極上/超上', '最上/最上/上/上/上'
prow = []
prow += [_pb(GA, '雨', '最佳狀態:綠|安打大師:紫', x, w) for x, w in (('雨', 1.10), ('雨', 1.12), ('晴', 0.96), ('陰', 0.98))]
prow += [_pb(GB, '晴', '鐵人:綠|快速傳球:紫', x, w) for x, w in
         (('晴', 1.03), ('晴', 1.05), ('雨', 0.96), ('雪', 0.98), ('雨', 0.97), ('陰', 0.95), ('陰', 0.95))]
prow += [_pb(GB, '陰', '快速傳球:綠|飛身撲球大師:紫|雨天達人:綠', x, w) for x, w in
         (('陰', 1.0), ('雨', 0.97), ('雪', 0.99), ('雪', 1.01), ('晴', 0.88), ('晴', 0.88))]
prow += [_pb(GA, '雪', '安打大師:綠|跳接守備:紫', x, w) for x, w in (('晴', 1.05), ('陰', 1.07))]
prow += [_pb(GA, '晴', '快速傳球:綠', x, w) for x, w in (('雨', 0.95), ('雪', 0.97))]
prow += [_pb(GA, '雨', '最佳狀態:綠|安打大師:紫', '雨', 0.70, 'yellow'), dict(_pb(GA, '雨', '', '雨', 1.5))]   # 縮框、沒讀到潛能：不算
psl = T.pot_size_lines(prow)
check('框的大小 × 潛能：鐵人被剋小得少、雨天達人、其他潛能跟同等級的卡比；最佳狀態只有投手卡有，打者不比（v2.0.69）',
      psl == ['調整狀態／鐵人／熱情：被剋比無關 寬 有的卡 -2%（1 張卡、2 球）；沒有的卡 -11%（1 張卡、2 球）',
              '雨天達人：雨天的局比其他天氣的局 寬 -4%（1 張卡、1 球；卡的天氣無關的局）',
              '其他潛能（天氣無關的局；跟力量、打擊等級一樣、沒有這個潛能的卡比，不同的卡比只供參考）：',
              '  安打大師：寬 +6%（有的 2 張卡 4 球 vs 沒有的 1 張卡）'], '\n'.join(psl))
check('框的大小 × 潛能：沒有潛能的資料就不寫', T.pot_size_lines(srows) == [])
# 框的大小 × 力量、打擊等級（v2.0.68）：天氣無關的局，每張卡的中位數照「力量 × 打擊」分格；打擊高一級 vs 力量高一級
grow = []
for grades, ws, color in (('最上/超上/上/上/上', (0.98, 0.99), 'white'), ('最上/超上/上/上/極上', (1.00, 1.02), 'white'),
                          ('超上/最上/上/上/上', (0.86, 0.88), 'white'), ('超上/超上/上/上/上', (0.97, 0.99), 'white'),
                          ('最上/最上/上/上/上', (0.87, 0.89), 'white'), ('極上/最上/上/上/上', (0.80, 0.82), 'yellow')):
    grow += [_pb(grades, '晴', '', '雨', w, color) for w in ws]
grow += [_pb('最上/最上/上/上/上', '晴', '', '晴', 1.20),        # 天氣對到：不算
         _pb('上/上/上/上/上', '晴', '', '雨', 0.70)]               # 這張卡只有 1 球：不算
gsl = T.grade_size_lines(grow)
check('框的大小 × 力量、打擊等級：天氣無關的局、每張卡的中位數分格；打擊高一級 vs 力量高一級',
      gsl == ['放框（天氣無關的局；每格＝那幾張卡的中位數，括號＝幾張卡、幾球）：力量一樣、打擊高一級 寬 +14%（2 組）；打擊一樣、力量高一級 寬 -2%（2 組）',
              '  力量 最上：打擊 最上 0.89（1 張、2 球）｜打擊 超上 1.02（2 張、4 球）',
              '  力量 超上：打擊 最上 0.88（1 張、2 球）｜打擊 超上 0.99（1 張、2 球）',
              '縮框（天氣無關的局；每格＝那幾張卡的中位數，括號＝幾張卡、幾球）：',
              '  力量 極上：打擊 最上 0.82（1 張、2 球）'], '\n'.join(gsl))
pp = []
for i in range(10):
    pp.append({'result': 'STRIKE', 'pitch': '四縫線', 'speed': '162', 'pit_menu': '四縫線:最上', 'card': 'P1', 'pit_pot': '火球男:綠',
               'mv_bu': '0.2', 'mv_bv': '0'})
    pp.append({'result': 'BALL', 'pitch': '四縫線', 'speed': '158', 'pit_menu': '四縫線:最上', 'card': 'P2', 'pit_pot': '傳說:綠|?:紫',
               'mv_bu': '0.2', 'mv_bv': '0'})
pl = movement.pot_lines(pp)
# 投手卡的天氣潛能（v2.0.69；使用者 12/15：最佳狀態只有投手有）：同一張卡同一個球種比自己
def _pw(card, wx, pot, inning, sp, bv, pitch='S-曲球'):
    return {'result': 'STRIKE', 'pitch': pitch, 'card': card, 'pit_wx': wx, 'weather': inning, 'pit_pot': pot,
            'speed': str(sp), 'mv_bu': '0', 'mv_bv': str(bv)}


pw = [_pw('P1', '晴', '最佳狀態:綠', '雨' if i % 2 else '雪', 130, 0.3) for i in range(6)]
pw += [_pw('P1', '晴', '最佳狀態:綠', '晴', 133, 0.4) for _ in range(4)]
pw += [_pw('P2', '陰', '傳說:綠', '雨', 130, 0.3) for _ in range(6)] + [_pw('P2', '陰', '傳說:綠', '陰', 131, 0.33) for _ in range(3)]
pw += [_pw('P3', '雨', '晴天達人:綠', '晴', 150, 0, '四縫線') for _ in range(3)]
pw += [_pw('P3', '雨', '晴天達人:綠', '陰', 148, 0, '四縫線') for _ in range(5)]
pw += [_pw('P4', '晴', '?:綠', '晴', 170, 0.9) for _ in range(5)]          # 潛能讀不到：分不出有沒有，不算
pwl = movement.pot_weather_lines(pw)
check('投手卡的天氣潛能：最佳狀態對到時有的卡 vs 沒有的卡、晴天達人晴天的局；潛能讀不到的不算',
      pwl == ['最佳狀態：天氣對到比無關 有的卡 球速 +3.0 km/h、轉彎 1.33 倍（1 組、4 球）；沒有的卡 球速 +1.0 km/h、轉彎 1.10 倍（1 組、3 球）',
              '晴天達人：晴天的局比其他天氣的局（卡的天氣無關的局）球速 +2.0 km/h（1 組、3 球）'], '\n'.join(pwl))
check('投手卡的潛能：同一個球種同等級，有／沒有這個潛能的卡比球速、轉彎',
      pl == ['火球男（1 張卡、10 球、1 組）：球速 +4.0 km/h、轉彎 1.00 倍', '傳說（1 張卡、10 球、1 組）：球速 -4.0 km/h、轉彎 1.00 倍'], str(pl))

# 12/13 桌機收集、看圖標的球種名字（tests/baseline/tab/names，v2.0.60）：比賽當下的小圖用內建樣板都要認對、直播 jpg 九成以上，都不能認錯
ND = os.path.join(D, 'names')
zb = np.load(os.path.join(ROOT, 'engine', T.NAMES_FILE))
builtin = {}
for k in zb.files:
    builtin.setdefault(k.split('|')[1], []).append(zb[k].astype(np.float32))
nres, nwrong = {'live': [0, 0], 'video': [0, 0]}, []
with open(os.path.join(ND, 'names.csv'), encoding='utf-8') as f:
    for r in csv.DictReader(f):
        im = cv2.imdecode(np.fromfile(os.path.join(ND, r['file']), dtype=np.uint8), cv2.IMREAD_COLOR)
        got = T.match_name(T.name_feat(BTN.slot_window(im)), builtin)[0]
        nres[r['src']][0] += got == r['name']
        nres[r['src']][1] += 1
        if got and got != r['name']:
            nwrong.append((r['file'], r['name'], got))
check(f'標好的球種名字 {len(builtin)} 種：比賽當下 {nres["live"][0]}/{nres["live"][1]} 全對、直播 jpg {nres["video"][0]}/{nres["video"][1]}、沒有認錯',
      nres['live'][0] == nres['live'][1] > 0 and nres['video'][0] >= 0.9 * nres['video'][1] and not nwrong, str(nwrong[:3]))

shutil.rmtree(TMP, ignore_errors=True)
print()
if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
