# -*- coding: utf-8 -*-
"""自我學習（v2.0.45）：每一球的結果、你按的鍵、打到的機率模型、模擬器、每晚重學（考過才換）。
  python tests/test_learn.py
"""
import csv
import json
import os
import random
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='bbo_learn_')
os.environ['BBO_DATA'] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import outcome  # noqa: E402
import learn  # noqa: E402
import movement  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info and not ok else ''))
    if not ok:
        fails.append(name)


# ---- 1. 結果：看下一球推
def P(idx, res, b, s, o, inn='3', half='上', sa=0, sh=0, bat='U1', game='g1'):
    return {'game': game, 'idx': idx, 'result': res, 'balls': b, 'strikes': s, 'outs': o, 'inning': inn, 'half': half,
            'score_away': sa, 'score_home': sh, 'batter_player': bat}


rows = [P(1, 'CONTACT', 0, 1, 0), P(2, 'CONTACT', 0, 2, 0),            # 界外（好球 +1）→ 打出去：下一球新打席、出局數 +1 → out
        P(3, 'STRIKE', 0, 0, 1, bat='U2'), P(4, 'CONTACT', 0, 1, 1, bat='U2'),   # 好球 → strike；打出去 → 下一球新打席、出局一樣 → safe
        P(5, 'STRIKE', 1, 2, 1, bat='U3', sa=0), P(6, 'BALL', 3, 0, 2, bat='U4'),   # 三振 → 出局 +1；四壞 → 新打席
        P(7, 'CONTACT', 0, 0, 2, bat='U5', sa=1), P(8, 'BALL', 0, 0, 0, inn='3', half='下', sa=2)]   # 換半局 → out（比分 +1 → runs 1）
n = outcome.label(rows)
got = [r['outcome'] for r in rows]
check('結果：界外／出局／好球／上壘／三振／四壞／換半局', got == ['foul', 'out', 'strike', 'safe', 'strikeout', 'walk', 'out', ''], str(got))
check('得分：比分變了寫 runs', rows[6]['runs'] == 1 and rows[0]['runs'] == 0, str([r['runs'] for r in rows]))
gap = [P(1, 'CONTACT', 0, 1, 0), P(3, 'BALL', 0, 0, 1)]
outcome.label(gap)
check('中間少了球不亂推', gap[0]['outcome'] == '', str(gap))
check('摘要', outcome.summary(rows).startswith('打出去 4 球：界外 1、出局 2、上壘 1'), outcome.summary(rows))

# v2.0.78：上壘的球是幾壘安打（看這一球和下一球的壘包＋得分）
HK = outcome.hit_kind
C = {'result': 'CONTACT'}
check('幾壘安打：壘上沒人 → 一壘／二壘／三壘／全壘打',
      [HK(dict(C, bases='0'), {'bases': b}, rn) for b, rn in (('1', 0), ('2', 0), ('3', 0), ('0', 1))] == ['1B', '2B', '3B', 'HR'])
check('幾壘安打：壘上有人（跑者跟著推進、得分）',
      [HK(dict(C, bases=b0), {'bases': b1}, rn) for b0, b1, rn in
       (('1', '12', 0), ('1', '23', 0), ('1', '2', 1), ('2', '13', 0), ('3', '1', 1), ('123', '0', 4))] == ['1B', '2B', '2B', '1B', '1B', 'HR'])
check('幾壘安打：人數對不上、壘包讀不到、不是打出去 → 不寫',
      [HK(dict(C, bases='1'), {'bases': '1'}, 0), HK(dict(C, bases=''), {'bases': '1'}, 0), HK(dict(C, bases='0'), None, 0),
       HK({'result': 'STRIKE', 'bases': '0'}, {'bases': '1'}, 0), HK(dict(C, bases='0'), {'bases': '1'}, None)] == [''] * 5)
hr = [dict(P(1, 'CONTACT', 0, 1, 0), bases='0'), dict(P(2, 'BALL', 0, 0, 0, bat='U2'), bases='2'),
      dict(P(3, 'CONTACT', 1, 1, 0, bat='U2'), bases='2'), dict(P(4, 'STRIKE', 0, 0, 0, bat='U3', sa=2), bases='0'),
      dict(P(5, 'CONTACT', 0, 0, 0, bat='U3', sa=2), bases='0'), dict(P(6, 'BALL', 0, 0, 1, bat='U4', sa=2), bases='0')]
outcome.label(hr)
check('label 寫 hit：二壘安打、兩分全壘打；出局不寫', [r['hit'] for r in hr] == ['2B', '', 'HR', '', '', ''], str([(r['outcome'], r['hit']) for r in hr]))
check('摘要多寫幾壘安打', '上壘裡分得出的 2 球：一壘 0、二壘 1、三壘 0、全壘打 1' in outcome.summary(hr), outcome.summary(hr))
check('hit 欄會存進 pitches.csv', 'hit' in outcome.FIELDS)

# ---- 2. 你按的鍵 → 這一球哪一種揮、早晚（收集器 PitchTracker）
import numpy as np  # noqa: E402
import bbo_collector as bcol  # noqa: E402


class _NoWriter:
    def put(self, *a, **k):
        pass


class _Keys:
    def __init__(self, presses):
        self.game_keys = list(presses)


def _card(z, ui_scale=1.0, lossy=False, allow_new=True):
    return {'result': 'STRIKE', 'header_score': 0.9, 'pitch': '測試球', 'name_score': 0.95, 'speed': 150.0,
            'header_xy': (0, 0), 'mark_xy': (1000 - 580, 860 - 520), 'mark_found': True, 'card_box': (0, 0, 20, 20)}


orig = bcol.read_card
bcol.read_card = _card
tk = bcol.PitchTracker(os.path.join(TMP, 'keys'), _NoWriter(), None, save_images=False)
tk.keys = _Keys([(9.0, 'a'), (10.30, 'w'), (10.42, 's'), (10.5, 'd'), (13.0, 'a')])   # 9.0、13.0 太早／太晚不算；w 不是揮棒
blank = np.zeros((1080, 1920, 3), np.uint8)
ring = lambda t: [[round(940 + 60 * min(1, (t + 0.3) / 0.6), 1), round(520 + 340 * min(1, (t + 0.3) / 0.6), 1), 40.0]]
tk.start(10.0, {'visible': True, 'batting': 'away', 'me_row': 'away'}, None, False)
for k in range(30):
    t = k / 30
    tk.update(10.0 + t, blank, {'zone': (580, 520, 1320, 1080)}, tuple(ring(t)[0]), trk=ring(t))
tk.close()
bcol.read_card = orig
r = tk.rows[-1]
check('你按的鍵：第一個 A／S／D、什麼時候按、跟到達比早晚',
      r.get('key_swing') == 'S' and abs(float(r['key_t']) - 0.42) < 1e-6 and r.get('key_n') == 2
      and abs(float(r['key_dt']) - (0.42 - float(r['mv_ta']))) < 1e-3, str({k: r.get(k) for k in bcol.KEY_FIELDS + ('mv_ta',)}))

# 你投球：最後一次按下的球種鍵、按住多久（集氣）、放開的時間；按住不放的重複按下只記一次
import bbo_core  # noqa: E402
hk = bbo_core.Hotkeys(listen=False)
import collections  # noqa: E402
hk.log_path = os.path.join(TMP, 'keys.jsonl')
for t, k, e in ((7.0, 'w', 'down'), (7.1, 'w', 'up'), (8.0, 'a', 'down'), (8.3, 'a', 'down'), (8.9, 'a', 'up')):
    if e == 'down' and k not in hk._down:
        hk._down.add(k)
        hk.game_keys.append((t, k))
        hk._event(t, k, 'down')
    elif e == 'up' and k in hk._down:
        hk._down.discard(k)
        hk._event(t, k, 'up')
hk.flush()      # v2.0.67：勾子裡面不寫檔，背景（或收尾）才寫
check('按住不放只記一次、按下放開都寫進 keys.jsonl', len(hk.key_events) == 4 and
      sum(1 for _ in open(os.path.join(TMP, 'keys.jsonl'), encoding='utf-8')) == 4, str(list(hk.key_events)))


class _K:      # 假的 pynput 鍵（v2.0.66：char 是別的字或沒有時看 vk）
    def __init__(self, char=None, vk=None):
        self.char, self.vk = char, vk


class _KB:
    class Key:
        up, down, left, right, alt, alt_l, alt_r, tab, f8, f10 = 'up', 'down', 'left', 'right', 'alt', 'alt_l', 'alt_r', 'tab', 'f8', 'f10'


hk2 = bbo_core.Hotkeys(listen=False)
hk2._kb = _KB
hk2.source = type('S', (), {'is_foreground': lambda self: True})()
for k in (_K('a', 0x41), _K('ㄇ', 0x41), _K(None, 0x53), _K('1', 0x31), 'up'):      # 一般、中文輸入法（注音）、沒有 char、別的鍵、方向鍵
    hk2._on_press(k)
    hk2._on_release(k)
hk2.source = type('S', (), {'is_foreground': lambda self: False})()
hk2._on_press(_K('d', 0x44))
check('收鍵：中文輸入法、沒有 char 的字母鍵看 vk；記下收到幾個（遊戲鍵／遊戲不在前面／其他）',
      [k for _, k in hk2.game_keys] == ['a', 'a', 's', 'up'] and dict(hk2.stats) == {'game': 4, 'other': 1, 'not_fg': 1},
      str((list(hk2.game_keys), dict(hk2.stats))))

# v2.0.67：勾子被 Windows 拿掉（12/14 晚上 3 場 0 行）→ 輪詢看得到：補記、重裝勾子、一直不行就改用輪詢記
class _State:          # 假的 GetAsyncKeyState
    def __init__(self):
        self.on = set()

    def __call__(self, vk):
        return 0x8000 if vk in self.on else 0


VK = bbo_core.POLL_VK
_restarted = []
hk3 = bbo_core.Hotkeys(listen=False)
hk3._kb = _KB
hk3._restart_listener = lambda: _restarted.append(1)
hk3.source = type('S', (), {'is_foreground': lambda self: True})()
hk3.log_path = os.path.join(TMP, 'keys3.jsonl')
st = _State()
tt = 100.0


def _tick(sec):
    global tt
    end = tt + sec
    while tt < end - 1e-9:
        tt = round(tt + 0.02, 3)
        hk3.poll_once(tt, st)


# ① 勾子活著：勾子收到的不重複記
st.on.add(VK['a'])
_tick(0.02)
hk3._hook_last['a'] = tt + 0.01
hk3._down.add('a')
hk3._record(tt + 0.01, 'a', 'down')
_tick(0.3)
st.on.discard(VK['a'])
hk3._down.discard('a')
hk3._record(tt, 'a', 'up')
_tick(0.6)
ok1 = hk3.stats['poll'] == 1 and hk3.stats.get('miss', 0) == 0 and len(hk3.game_keys) == 1
# ② 勾子死了：輪詢補記（按下、放開的時間都有）、連續 3 次就重裝
for k in ('s', 'd', 's'):
    st.on.add(VK[k])
    _tick(0.2)
    st.on.discard(VK[k])
    _tick(0.6)
ev3 = [(k, e) for _, k, e in hk3.key_events]
ok2 = (hk3.stats['miss'] == 3 and _restarted == [1] and ev3[2:] == [('s', 'down'), ('s', 'up'), ('d', 'down'), ('d', 'up'), ('s', 'down'), ('s', 'up')])
evs = list(hk3.key_events)
ok2 = ok2 and abs((evs[3][0] - evs[2][0]) - 0.2) < 0.03
# ③ 重裝 3 次還是收不到 → 改用輪詢記（之後不等勾子、馬上記）
for _r in range(3 * 3):
    st.on.add(VK['x'])
    _tick(0.1)
    st.on.discard(VK['x'])
    _tick(0.6)
n_before = len(hk3.key_events)
st.on.add(VK['w'])
_tick(0.04)
ok3 = hk3.mode == 'poll' and len(_restarted) == 3 and hk3.key_events[-1][1:] == ('w', 'down') and len(hk3.key_events) == n_before + 1
st.on.discard(VK['w'])
_tick(0.04)
hk3._on_press(_K('w', 0x57))      # 勾子又活過來：改用輪詢記之後不重複記
ok3 = ok3 and hk3.key_events[-1][1:] == ('w', 'up') and hk3.summary()['mode'] == 'poll'
# ④ 遊戲不在前面：輪詢也不算
hk3.source = type('S', (), {'is_foreground': lambda self: False})()
n_before = len(hk3.key_events)
st.on.add(VK['c'])
_tick(0.1)
st.on.discard(VK['c'])
_tick(0.1)
ok4 = len(hk3.key_events) == n_before
hk3.flush()
lines = [json.loads(x) for x in open(hk3.log_path, encoding='utf-8')]
ok5 = len(lines) == len(hk3.key_events) and lines[2].get('src') == 'poll' and 'src' not in lines[0]
check('勾子收不到（被 Windows 拿掉）：輪詢補記、重裝勾子、一直不行改用輪詢記、遊戲不在前面不算、keys.jsonl 標 src',
      ok1 and ok2 and ok3 and ok4 and ok5, str((ok1, ok2, ok3, ok4, ok5, dict(hk3.stats), ev3[:8], _restarted)))
bcol.read_card = _card
tk = bcol.PitchTracker(os.path.join(TMP, 'pkeys'), _NoWriter(), None, save_images=False)
tk.keys = hk
tk.start(10.0, {'visible': True, 'batting': 'home', 'me_row': 'away'}, None, False)      # 對手打擊＝你投球
for k in range(30):
    t = k / 30
    tk.update(10.0 + t, blank, {'zone': (580, 520, 1320, 1080)}, tuple(ring(t)[0]), trk=ring(t))
tk.close()
bcol.read_card = orig
r = tk.rows[-1]
check('你投球：哪個鍵、按住多久（集氣）、放開距 ◎ 幾秒', r.get('pitcher_side') == 'me' and r.get('key_pitch') == 'A'
      and abs(float(r['key_hold']) - 0.9) < 1e-6 and abs(float(r['key_rel']) + 1.1) < 1e-6 and not r.get('key_swing'),
      str({k: r.get(k) for k in bcol.KEY_FIELDS}))
pk = [{'key_pitch': 'A', 'key_hold': str(0.3 + 0.1 * i), 'speed': str(140 + i), 'pitch': '測試球', 'mv_bu': '0', 'mv_bv': str(0.2 + 0.05 * i)}
      for i in range(9)]
pl = learn.pitch_key_lines(pk)
check('你投球的報告：按越久越快、轉越多（同一張卡同一個球種比自己）；鍵對球種', '跟球速相關 +1.00（9 球）' in pl[1] and '跟轉彎相關 +1.00' in pl[1]
      and '快 +6.0 km/h（1 組）' in pl[1] and pl[2] == '鍵對球種（最常的）：A→測試球', str(pl))

# ---- 3. 打到的機率模型、模擬器、按鍵報告
rng = random.Random(1)


def swing(i, d, mag, hit=None):
    """你打擊、框在左上、球離框中心 d（半框）、最後轉 mag 格"""
    u = 0.25 + d * 0.46 * rng.choice((-1, 1))
    p_hit = max(0.05, 0.9 - 0.45 * d - 0.1 * mag)
    hit = rng.random() < p_hit if hit is None else hit
    return {'game': 'g2', 'idx': i, 'pitcher_side': 'opp', 'mybox_col': 0, 'mybox_row': 0, 'zone_hand': 'R',
            'loc_x': str(867 + u * 166.7), 'loc_y': str(749 + 0.25 * 160), 'loc_source': 'mark', 'zone_u': '0.5', 'zone_v': '0.5',
            'result': 'CONTACT' if hit else 'STRIKE', 'swing': '1', 'source': 'video_own',
            'mv_bu': '0', 'mv_bv': str(mag / 3), 'speed': '150', 'pitch': '測試球', 'card': 'P1', 'balls': 0, 'strikes': 0}


data = [swing(i, rng.uniform(0, 1.8), rng.choice((0.3, 3.5))) for i in range(600)]
ex = learn.contact_exam(data)
check('打到的機率：照時間考，比只用平均準', ex['n'] > 300 and ex['brier'] < ex['base_brier'] and ex['auc'] > 0.7, str(ex))
m = learn.ContactModel().fit([f for _, f, _ in learn.swing_rows(data)], [y for _, _, y in learn.swing_rows(data)])
d, tab = learn.curve(m)
check('學到的：離框越遠、轉越多越打不到', tab[0.5][0] > tab[0.5][-1] and tab[0.5][0] > tab[3.5][0], str(tab))
check('框放哪一種格子：四個角／邊／正中', learn.cell_class(0, 0) == 'corner' and learn.cell_class(1, 0) == 'edge' and learn.cell_class(1, 1) == 'center')


# v2.0.78：打出去會不會是安打——打在框的中間比較常安打、縮框比較少
def contact(i, d, yellow=False, game='gh'):
    u = 0.25 + d * 0.46 * rng.choice((-1, 1))
    safe = rng.random() < max(0.05, 0.75 - 0.4 * d - (0.15 if yellow else 0))
    return {'game': game, 'idx': i, 'pitcher_side': 'opp', 'mybox_col': 0, 'mybox_row': 0, 'zone_hand': 'R',
            'mybox_color': 'yellow' if yellow else 'white',
            'loc_x': str(867 + u * 166.7), 'loc_y': str(749 + 0.25 * 160), 'loc_source': 'ring', 'ring_ok': '1',
            'zone_u': '0.5', 'zone_v': '0.5', 'result': 'CONTACT', 'outcome': 'safe' if safe else 'out',
            'hit': ('1B' if rng.random() < 0.7 else 'HR') if safe else '', 'key_dt': str(rng.uniform(-0.3, -0.05)),
            'balls': 0, 'strikes': 0}


hits = [contact(i, rng.uniform(0, 1.6), yellow=rng.random() < 0.2) for i in range(500)]
hx = learn.hit_exam(hits)
check('打出去會不會安打：照時間考比只用平均準', hx['n'] > 300 and hx['brier'] < hx['base_brier'] and hx['auc'] > 0.6, str(hx))
check('模型說高的實際也高（分段對得上）', hx['calib'] and hx['calib'][-1][4] > hx['calib'][0][4], str(hx.get('calib')))
hl = learn.hit_lines(hits + data)
txt = '\n'.join(hl)
check('報告：安打是幾壘、打在框的哪裡、放框縮框、模型、揮一次會安打',
      '一壘' in txt and '全壘打' in txt and '框正中間' in txt and '縮框' in txt and '照時間考' in txt and '揮一次會安打' in txt, txt)
bands = [x for x in hl if x.startswith('打在框的哪裡')][0]
import re  # noqa: E402
pc = [int(v) for v in re.findall(r'）(\d+)%（', bands)]
check('框正中間的安打比框外高', len(pc) >= 3 and pc[0] > pc[-1], bands)
gl = learn.hit_game_line(hits[:20] + [dict(hits[0], idx=999, outcome='foul', hit='')])
check('賽後摘要一行：幾壘安打＋打在框的哪裡', gl.startswith('你打出去 21 球：') and '界外 1' in gl and '打在框的哪裡 → 安打' in gl, gl)
check('沒有你打出去的球不寫', learn.hit_game_line([dict(hits[0], pitcher_side='me')]) == '')
check('每晚報告有第 6 段', any(x.startswith('## 6. 打出去會不會是安打') for x in learn.report(hits + data)))
kr = [dict(data[0], key_swing='A', key_dt='-0.05', key_n=1), dict(data[1], key_swing='S', key_dt='0.02', key_n=1)]
kl = learn.key_lines(kr + [dict(data[2], key_n=0, result='STRIKE', swing='0')])
check('按鍵報告：揮哪一種、早晚', any('揮哪一種：A 1 次、S 1 次' == x for x in kl), str(kl))
# 揮棒偵測 vs 按鍵：沒有記到按鍵的場次（以前的直播）不能算成「你沒按」
old = [dict(data[i], game='old', result='STRIKE', swing='1', key_n='') for i in range(10, 30)]
kl2 = learn.key_lines(kr + [dict(data[2], key_n=0, result='STRIKE', swing='0')] + old)
cmp_line = [x for x in kl2 if x.startswith('揮棒偵測 vs 你的按鍵')]
check('揮棒偵測 vs 按鍵：沒記到按鍵的場次不算', cmp_line and '你沒按 0' in cmp_line[0] and '/22 ' not in cmp_line[0], str(cmp_line))


# 什麼時候揮、揮不揮（v2.0.75，P6-3）：框在左上（0.25, 0.25）
def kb(i, u, v, res, dt=None, two=False, out=None, game='gk'):
    return {'game': game, 'idx': i, 'pitcher_side': 'opp', 'mybox_col': 0, 'mybox_row': 0, 'zone_hand': 'R',
            'loc_x': str(867 + u * 166.7), 'loc_y': str(749 + v * 160), 'loc_source': 'mark', 'zone_u': str(u), 'zone_v': str(v),
            'result': res, 'key_swing': 'S' if dt is not None else '', 'key_dt': '' if dt is None else str(dt), 'key_n': 1 if dt is not None else 0,
            'strikes': 2 if two else 0, 'balls': 0, 'outcome': out or {'CONTACT': 'safe', 'BALL': 'ball', 'STRIKE': 'strike'}[res],
            'mv_ver': movement.MV_VER}


kd, i = [], 0
for res, n, u, v, dt, two, out in [('CONTACT', 34, .3, .3, -.15, False, None), ('STRIKE', 6, .3, .3, -.15, False, None),
                                   ('STRIKE', 10, .3, .3, .05, False, None), ('CONTACT', 5, .3, .3, -.35, False, None),
                                   ('STRIKE', 5, .3, .3, -.35, False, None), ('STRIKE', 25, 1.3, .25, -.15, False, None),
                                   ('BALL', 30, 1.3, .25, None, False, None), ('STRIKE', 6, 1.3, .25, -.15, True, 'strikeout'),
                                   ('BALL', 10, 1.3, .25, None, True, None), ('CONTACT', 4, .25, .95, -.15, True, None),
                                   ('STRIKE', 2, .25, .95, -.15, True, 'strikeout'), ('STRIKE', 5, .25, .95, None, True, 'strikeout')]:
    for _ in range(n):
        i += 1
        kd.append(kb(i, u, v, res, dt, two, out))
nokey = [dict(kb(900 + j, .3, .3, 'STRIKE'), game='old', key_n='') for j in range(20)]     # 沒記到按鍵的場次不算
tl = learn.swing_timing_lines(kd + nokey)
check('什麼時候揮：球到之前 0.20 秒內打到最多、寫出最好什麼時候按', tl and '球到之前 0.20 秒內 打到 85%（40 次' in tl[0]
      and '最好球到之前 0.20 秒內按' in tl[0] and '球到了才按 打到 0%（10 次' in tl[0] and '早 0.20 秒以上 打到 50%（10 次' in tl[0], str(tl))
check('舊算法的到達時間（v2.0.87 以前）不拿來算什麼時候揮', learn.swing_timing_lines([dict(r, mv_ver='') for r in kd]) == [])
check('揮了沒打到的分成框放錯、太早、太晚', len(tl) > 1 and '框放錯）33、太早 5、太晚 10、時機對也沒打到 6' in tl[1], str(tl))
dl = learn.swing_decision_lines(kd + nokey)
check('揮不揮：兩好球前框放錯、好球帶外揮了都沒打到、沒揮都是壞球',
      dl and '好球帶外揮了 25 次打到 0 次、沒揮的 30 次 100% 是壞球' in dl[0] and '別揮' in dl[0], str(dl))
check('揮不揮：兩好球好球帶內不揮就三振、好球帶外別追', len(dl) > 1 and '好球帶外揮了 6 次三振 6' in dl[1]
      and '好球帶內揮了 6 次打到 67%' in dl[1] and '沒揮的 5 次三振 5' in dl[1], str(dl))
check('沒有按鍵紀錄 → 不寫', learn.swing_timing_lines(nokey) == [] and learn.swing_decision_lines(nokey) == [])
rep = learn.report(data)
check('學習報告有六段（v2.0.78 多「打出去會不會是安打」）', sum(1 for x in rep if x.startswith('## ')) == 6, str([x for x in rep if x.startswith('## ')]))

# ---- 4. 每晚重學：新的場次當考題，比較準才換上；沒有新的場次不重學
import nightly  # noqa: E402
import build_release_model as brm  # noqa: E402
import paths  # noqa: E402


def fake_game(name, n, seed):
    g = os.path.join(TMP, 'video', 'captures', name)
    os.makedirs(g, exist_ok=True)
    rr = random.Random(seed)
    with open(os.path.join(g, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f, \
            open(os.path.join(g, 'tracks_full.jsonl'), 'w', encoding='utf-8') as ft:
        w = csv.DictWriter(f, fieldnames=['idx', 'result', 'loc_x', 'loc_y', 'zone_hand', 'loc_source', 'zone_u', 'zone_v', 'pitch'])
        w.writeheader()
        for i in range(1, n + 1):
            out = rr.random() < 0.5
            fx = 950 + (rr.choice((-1, 1)) * rr.uniform(100, 160) if out else rr.uniform(-60, 60))
            fy = 830 + rr.uniform(-60, 60)
            sx, sy = 950 + (fx - 950) * 0.3, 560               # 一開始的方向就看得出來（假的）
            pts = []
            for k in range(-30, 40):
                t = k / 60
                a = min(1.0, max(0.0, (t + 0.5) / 0.8))
                pts.append([round(t, 3), [[sx + (fx - sx) * a, sy + (fy - sy) * a, 40.0]]])
            ft.write(json.dumps({'idx': i, 't0': 0, 'fps': 60, 'pts': pts}) + '\n')
            w.writerow({'idx': i, 'result': 'BALL' if out else 'STRIKE', 'loc_x': fx, 'loc_y': fy, 'zone_hand': 'R',
                        'loc_source': 'mark', 'zone_u': '0.5', 'zone_v': '0.5', 'pitch': '測試球'})
    return g


old = [fake_game('bbo_20261201_200000', 60, 1), fake_game('bbo_20261202_200000', 60, 2)]
os.makedirs(paths.LEARNED, exist_ok=True)
brm.build([(os.path.basename(g),) + brm.load_game(g) for g in old], os.path.join(paths.LEARNED, 'release_model.npz'))
movement._MODEL = None
rec = nightly.retrain(holdout=1, log=lambda *a: None)
check('沒有新的場次 → 不重學', rec == {'promoted': False, 'reason': 'no new games'}, str(rec))
fake_game('bbo_20261212_200000', 60, 3)
rec = nightly.retrain(holdout=1, log=lambda *a: None)
hist = json.load(open(os.path.join(paths.LEARNED, 'model_history.json'), encoding='utf-8'))
check('新的場次當考題、比較準（或一樣）才換上、記在 history',
      rec['test'] == ['bbo_20261212_200000'] and rec['n_test'] > 0 and rec['promoted'] == (rec['acc_new'] - rec['acc_current'] >= nightly.MIN_GAIN)
      and hist[-1] == rec, str(rec))
if rec['promoted']:
    import numpy as np  # noqa: F811
    z = np.load(os.path.join(paths.LEARNED, 'release_model.npz'))
    check('換上的是用全部場次學的、舊的留一份', len(z['games']) == 3 and os.path.exists(os.path.join(paths.LEARNED, 'release_model.prev.npz')))
check('出手判斷優先用 learned 裡的', movement.learned_model_path() == os.path.join(paths.LEARNED, 'release_model.npz'))
# v2.0.72：重學的考法——以前拿「新的場次」當考題，新的只有一兩場時兩邊學的一模一樣、一定換上（12/15～12/18 好幾次一模一樣）
# 現在最近幾場輪流當考題（考的那場兩邊都不學）：A＝只用現在學過的、B＝多了新的 → 新的場次讓別場猜錯就不換
_real_build, _real_eval = brm.build, brm.evaluate_counts
_built, _pairs = [], []
BAD = 'bbo_20261212_210000'


def _rec_build(groups, out_path, seed=1):
    _built.append([g[0] for g in groups])
    return _real_build(groups, out_path, seed)


def _fake_eval(model, groups, seed=2):
    names, f = _built[-1], groups[0][0]
    _pairs.append((tuple(names), f))
    return (100, 60 if BAD in names else 80, 10, 9)        # 學了壞的場次 → 別場猜錯變多


bad = fake_game(BAD, 60, 9)
brm.build, brm.evaluate_counts = _rec_build, _fake_eval
try:
    rec = nightly.retrain(holdout=4, log=lambda *a: None)
finally:
    brm.build, brm.evaluate_counts = _real_build, _real_eval
check('重學考試：最近 4 場輪流當考題、考的那場兩邊都不學', rec.get('method') == 'folds' and len(rec['test']) == 4
      and all(f not in names for names, f in _pairs) and rec.get('new') == [BAD], str(rec))
check('重學考試：新的場次讓別場猜錯變多 → 不換（以前的考法只考新的那場，一定換上）',
      rec['promoted'] is False and rec['acc_new'] < rec['acc_current']
      and any(BAD in names for names, _ in _pairs) and any(BAD not in names for names, _ in _pairs), str(rec))
_built.clear()
_pairs.clear()
shutil.rmtree(bad)
good = fake_game('bbo_20261212_220000', 60, 10)
rec = nightly.retrain(holdout=4, log=lambda *a: None)
z = np.load(os.path.join(paths.LEARNED, 'release_model.npz'))
check('重學考試：一般的新場次（真的資料、真的考）→ 沒有變差就換上、用全部場次學',
      rec['promoted'] and rec['n_test'] > 0 and rec['acc_new'] - rec['acc_current'] >= nightly.MIN_GAIN
      and 'bbo_20261212_220000' in [str(x) for x in z['games']], str(rec))
shutil.rmtree(good)

# ---- 5. 排程換到別台電腦（v2.0.49）：重學用的資料放雲端 learned\train、同一天只跑一台
import time  # noqa: E402
import trainset  # noqa: E402
check('先設 OPENBLAS_NUM_THREADS（記憶體不夠時不會失敗）', bool(os.environ.get('OPENBLAS_NUM_THREADS')))
other = fake_game('bbo_20261213_200000', 20, 4)
with open(os.path.join(other, 'meta.json'), 'w', encoding='utf-8') as f:
    json.dump({'video': {'kind': 'other'}}, f)                     # 別人的影片：不拿來學
cpu = fake_game('bbo_20261214_200000', 20, 5)                       # 電腦場（v2.0.53）：不拿來學
with open(os.path.join(cpu, 'pitches.csv'), encoding='utf-8-sig') as f:
    crows = list(csv.DictReader(f))
with open(os.path.join(cpu, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(crows[0]) + ['pitcher_side', 'pitcher_player', 'batter_player'])
    w.writeheader()
    w.writerows([dict(r, pitcher_side='opp', pitcher_player='S0007') for r in crows])
os.makedirs(os.path.join(paths.DB, 'players1v1'), exist_ok=True)
with open(os.path.join(paths.DB, 'players1v1', 'pitchers.json'), 'w', encoding='utf-8') as f:
    json.dump({'S0007': {'cpu': True}, 'S0002': {}}, f)
trainset._CPUS = None
check('電腦場：對手是標成電腦的玩家 → 認得出來', trainset.is_cpu_dir(cpu) and not trainset.is_cpu_dir(old[0]))
n_new, n_upd, n_tot = trainset.export_all(log=lambda *a: None)
cl = [os.path.basename(g) for g in trainset.cloud_dirs()]
check('電腦場不放雲端、這台重學也不用', 'bbo_20261214_200000' not in cl and cpu not in trainset.local_dirs()
      and not os.path.exists(os.path.join(trainset.root(), 'bbo_20261214_200000')))
shutil.copytree(cpu, os.path.join(trainset.root(), 'bbo_20261214_200000'))      # 2.0.52 以前放上去的電腦場
check('雲端已經有的電腦場也不拿來學', 'bbo_20261214_200000' not in [os.path.basename(g) for g in trainset.cloud_dirs()])
shutil.rmtree(cpu)
check('這台的場次放一份到雲端（tracks 壓成 .gz）、別人的影片不放', n_new == 3 and n_tot == 3 and 'bbo_20261213_200000' not in cl
      and os.path.exists(os.path.join(trainset.root(), 'bbo_20261212_200000', 'tracks_full.jsonl.gz')), str((n_new, n_upd, n_tot, cl)))
check('來源沒變就不再寫', trainset.export(os.path.join(TMP, 'video', 'captures', 'bbo_20261212_200000')) is False)
src = os.path.join(TMP, 'video', 'captures', 'bbo_20261212_200000', 'pitches.csv')
os.utime(src, (time.time() + 60, time.time() + 60))
check('來源改過（例如補了東西）就更新', trainset.export(os.path.dirname(src)) is True)
loc = {os.path.basename(g): brm.load_game(g) for g in trainset.local_dirs()}
shutil.rmtree(os.path.join(TMP, 'video'))                            # 換到筆電：這台沒有直播的資料夾
gd = nightly.game_dirs()
ok_same = all(len(brm.load_game(g)[0]) == len(loc[os.path.basename(g)][0]) and
              len(brm.load_game(g)[1]) == len(loc[os.path.basename(g)][1]) for g in gd)
check('別台電腦：用雲端的副本（球數、路線跟原本一樣）', len(gd) == 3 and ok_same and all(g.startswith(trainset.root()) for g in gd), str(gd))
rec = nightly.retrain(holdout=1, log=lambda *a: None)
check('別台電腦：學過的場次一樣 → 不重學（不會只用這台的少數場次重學）', rec.get('reason') == 'no new games' or rec.get('n_test', 0) > 0, str(rec))
with open(os.path.join(paths.LEARNED, 'nightly_last.json'), 'w', encoding='utf-8') as f:
    json.dump({'host': 'OTHER-PC', 'at': time.time() - 3600, 'when': '剛剛'}, f)
check('別台 18 小時內跑過 → 不跑', nightly.ran_elsewhere() is not None)
rp = os.path.join(paths.DB, 'learn_report.md')
if os.path.exists(rp):
    os.remove(rp)
nightly.main(['--holdout', '1'])
check('別台跑過時不寫報告', not os.path.exists(rp))
check('超過 18 小時就照跑', nightly.ran_elsewhere(now=time.time() + 18 * 3600) is None)
nightly.main(['--holdout', '1', '--force'])
last = nightly.last_run()
check('--force 照跑，跑完記下是哪台', os.path.exists(rp) and last.get('host') == nightly._host(), str(last))

# v2.0.62：打完自動學（使用者 12/14：不用為了每晚排程讓筆電一直開著）
import aftergame  # noqa: E402
import gemini  # noqa: E402
NG = os.path.join(ROOT, 'tools', 'nightly.py')
w_, c_ = aftergame.plan(video=False, games_added=2, env={gemini.ENV_KEY: 'k'})
check('有真的比賽 → 背景跑 nightly --after-game（含 Gemini 判讀）', w_ == 'learn' and c_[1:] == [NG, '--after-game'], str(c_))
w_, c_ = aftergame.plan(video=False, games_added=1, env={})
check('沒有 Gemini 金鑰也照學（判讀那段自己寫「沒有金鑰」）', w_ == 'learn' and '--no-judge' not in c_, str(c_))
w_, c_ = aftergame.plan(video=False, games_added=1, env={'BBO_NO_GEMINI': '1', gemini.ENV_KEY: 'k'})
check('BBO_NO_GEMINI → 學、不判讀', w_ == 'learn' and c_[-1] == '--no-judge', str(c_))
check('讀影片、電腦場／0 球 → 只開判讀（有金鑰才開）、測試（BBO_DATA）不學',
      aftergame.plan(True, 3, {gemini.ENV_KEY: 'k'})[0] == 'judge' and aftergame.plan(False, 0, {gemini.ENV_KEY: 'k'})[0] == 'judge'
      and aftergame.plan(True, 3, {}) == (None, None) and aftergame.plan(False, 0, {}) == (None, None)
      and aftergame.plan(False, 2, {'BBO_DATA': TMP, gemini.ENV_KEY: 'k'})[0] == 'judge'
      and aftergame.plan(False, 2, {'BBO_NO_LEARN': '1'}) == (None, None)
      and '--max-calls' in aftergame.plan(True, 1, {gemini.ENV_KEY: 'k'})[1])
_spawned = []


def _fake_popen(cmd, **kw):
    _spawned.append((cmd, kw))


_bd = os.environ.pop('BBO_DATA')
try:
    got = aftergame.spawn(video=False, games_added=1, popen=_fake_popen)
finally:
    os.environ['BBO_DATA'] = _bd
check('收集器收尾：在背景開（不等它）、不開視窗、寫 data\\learn_log.txt',
      got == 'learn' and len(_spawned) == 1 and _spawned[0][0][-1] == '--after-game'
      and _spawned[0][1]['stdin'] is not None and ('creationflags' in _spawned[0][1] or _spawned[0][1].get('start_new_session'))
      and '收集器收尾開的學習' in open(os.path.join(paths.DATA, 'learn_log.txt'), encoding='utf-8').read(), str(_spawned))
check('測試（BBO_DATA）沒有金鑰 → 什麼都不開', aftergame.spawn(video=False, games_added=1, popen=_fake_popen) is None and len(_spawned) == 1)
col_src = open(os.path.join(ROOT, 'engine', 'bbo_collector.py'), encoding='utf-8').read()
check('收集器收尾改用 aftergame（放進資料庫幾場才決定學不學）',
      'aftergame.spawn(video=video, games_added=added)' in col_src and 'judge.spawn_background()' not in col_src)
# v2.0.72（使用者 12/18：打完很快就關機，學習被中斷）：邊跑邊寫 log、學習狀態、收集器等它學完
check('學習的輸出不經過緩衝（中途被關掉也看得出停在哪）', _spawned[0][1]['env'].get('PYTHONUNBUFFERED') == '1')
check('開學習時先寫狀態「準備中」', aftergame.read_status().get('state') == 'starting')


class _FakeProc:
    def __init__(self, rcs):
        self.rcs = list(rcs)

    def poll(self):
        return self.rcs.pop(0) if len(self.rcs) > 1 else self.rcs[0]


def _run_wait(rcs, statuses, max_wait=aftergame.WAIT_MAX, ctrl_c_at=None):
    clock, shown, it = [0.0], [], iter(statuses)

    def _sleep(dt):
        clock[0] += dt
        if ctrl_c_at is not None and clock[0] >= ctrl_c_at:
            raise KeyboardInterrupt
        st = next(it, None)
        if st:
            aftergame.write_status(*st)
    aftergame.write_status('starting', '準備中')
    res = aftergame.wait(shown.append, proc=_FakeProc(rcs), max_wait=max_wait, now=lambda: clock[0], sleep=_sleep)
    return res, shown


res, shown = _run_wait([None, None, None, 0], [('running', 'Gemini 判讀'), ('running', '出手判斷重學'),
                                               ('done', '', 'Gemini 取名字：球種 2；出手判斷換上新的')])
check('等學習：每秒給一次狀態（哪一步、幾秒）→ 學完 done、帶摘要',
      res == 'done' and [d['step'] for d in shown[:3]] == ['準備中', 'Gemini 判讀', '出手判斷重學']
      and shown[-1]['state'] == 'done' and '球種 2' in shown[-1]['summary'] and shown[-1]['sec'] == 3, str(shown))
res, shown = _run_wait([None, 1], [('failed', 'ValueError: x')])
check('等學習：程式出錯結束 → failed（顯示哪裡錯）', res == 'failed' and shown[-1]['step'] == 'ValueError: x', str(shown))
res, shown = _run_wait([None], [('running', 'Gemini 判讀')] * 10, max_wait=5)
check('等學習：等太久 → 不等了（背景照樣跑）', res == 'timeout' and shown[-1]['state'] == 'timeout', str(shown[-1]))
res, shown = _run_wait([None], [('running', 'Gemini 判讀')] * 10, ctrl_c_at=2)
check('等學習：Ctrl+C → 不等了', res == 'skip' and shown[-1]['state'] == 'skip')
res, shown = _run_wait([None, 0], [('skipped', '另一個學習還在跑')])
check('等學習：上一次的學習還在跑（這次沒學）→ busy、不說學完了', res == 'busy')
check('沒開學習 → 不等', aftergame.wait(lambda d: None, proc=None) is None or aftergame.LAST is not None)
outl, got = [], []


class _FakeHud:
    def set_learn(self, d):
        got.append(d)


pr = aftergame.Printer(_FakeHud(), out=outl.append)
for sec in range(0, 70):
    pr({'state': 'running', 'step': 'Gemini 判讀' if sec < 40 else '學習報告', 'sec': sec, 'summary': ''})
pr({'state': 'done', 'step': '學習報告', 'sec': 70, 'summary': '出手判斷沒換'})
check('黑色視窗：換步驟、每 30 秒、學完才印（不是每秒）；手機每秒都給',
      len(got) == 71 and len(outl) == 4 and '先別關機' in outl[0] and '可以關機' in outl[-1] and '出手判斷沒換' in outl[-1], str(outl))
check('收集器：開了學習就等它學完（手機按更新要重開時不等；--no-wait-learn 不等）',
      'aftergame.wait(aftergame.Printer(hud))' in col_src and 'hud.restart_requested' in col_src and '--no-wait-learn' in col_src)
# --after-game：別台 18 小時內跑過也照跑；GitHub issue 隔 12 小時以上才整理
with open(os.path.join(paths.LEARNED, 'nightly_last.json'), 'w', encoding='utf-8') as f:
    json.dump({'host': 'OTHER-PC', 'at': time.time() - 3600, 'when': '剛剛'}, f)
os.remove(rp)
nightly.main(['--holdout', '1', '--after-game'])
last = nightly.last_run()
rtxt = open(rp, encoding='utf-8').read() if os.path.exists(rp) else ''
check('--after-game：別台 18 小時內跑過也照跑（打完一定學這場）、記下是打完自動跑的',
      '打完自動跑' in rtxt and last.get('mode') == 'after-game' and last.get('host') == nightly._host(), str(last))
check('--after-game：舊紀錄（排程那次）1 小時前才整理過 → 這次不整理 GitHub issue',
      '不到 12 小時' in rtxt and abs(float(last.get('digest_at') or 0) - (time.time() - 3600)) < 60, str(last))
check('隔 12 小時以上就整理（從上次整理算）', not nightly.digest_due() and not nightly.digest_due(now=time.time() + 10.9 * 3600)
      and nightly.digest_due(now=time.time() + 11 * 3600 + 60))
with open(os.path.join(paths.LEARNED, 'nightly_last.json'), 'w', encoding='utf-8') as f:
    json.dump({'host': 'OTHER-PC', 'at': time.time() - 13 * 3600, 'when': '昨天'}, f)
nightly.main(['--holdout', '1', '--after-game'])
last = nightly.last_run()
check('超過 12 小時 → 這次整理，記下整理的時間', time.time() - float(last.get('digest_at') or 0) < 60
      and '不到 12 小時' not in open(rp, encoding='utf-8').read(), str(last))
st_ = aftergame.read_status()
check('學習跑完寫狀態 done（收集器、手機看得到「學完了」）', st_.get('state') == 'done' and st_.get('pid') == os.getpid(), str(st_))
# 同一台同時只跑一個（鎖檔）；鎖檔太舊當作上次沒結束乾淨
os.remove(rp)
with open(nightly._lock_path(), 'w') as f:
    f.write('1')
nightly.main(['--holdout', '1', '--after-game'])
check('另一個學習還在跑（鎖檔）→ 這次不跑', not os.path.exists(rp) and os.path.exists(nightly._lock_path()))
check('另一個學習還在跑 → 狀態寫 skipped（收集器不會說學完了）', aftergame.read_status().get('state') == 'skipped')
old_t = time.time() - (nightly.LOCK_MIN + 1) * 60
os.utime(nightly._lock_path(), (old_t, old_t))
nightly.main(['--holdout', '1', '--after-game'])
check('鎖檔超過 60 分鐘 → 當作沒結束乾淨，照跑、跑完拿掉鎖檔', os.path.exists(rp) and not os.path.exists(nightly._lock_path()))

# v2.0.54：遊戲用系統管理員權限在跑、收集器沒有 → 收不到你在遊戲裡按的鍵（12/11 筆電查到）
import bbo_core  # noqa: E402
check('權限：遊戲提升、收集器沒有 → 收不到按鍵；都提升、查不到都不算', bbo_core.keys_blocked(True, False)
      and not bbo_core.keys_blocked(True, True) and not bbo_core.keys_blocked(False, False) and not bbo_core.keys_blocked(None, False)
      and not bbo_core.keys_blocked(True, None))
check('不是 Windows：查不到權限（None）', os.name == 'nt' or (bbo_core.is_elevated() is None and bbo_core.window_pid(123) is None))
# v2.0.55：2.0.54 在 bat 裡用 fltmc 檢查（沒權限時回傳負數 → 當成有權限、沒問就開），cmd 還把一行很長的中文註解讀錯位置
# → 改成收集器自己要求權限；bat 在 :noinstall 前面只用英文字（ASCII），python 後面的事都寫在同一行
bat_b = open(os.path.join(ROOT, '2_啟動.bat'), 'rb').read()
bat = bat_b.decode('utf-8')
py_line = [ln for ln in bat.splitlines() if 'bbo_collector.py' in ln]
check('2_啟動.bat：:noinstall 前面只有英文字（cmd 不會讀錯位置）、不再用 fltmc',
      all(c < 128 for c in bat_b.split(b':noinstall')[0]) and 'fltmc' not in bat and 'RunAs' not in bat, bat)
check('2_啟動.bat：python 後面 pause／結束寫在同一行（更新換掉這個檔也不會讀到一半）；75＝自己重開了就直接關',
      len(py_line) == 1 and f'if errorlevel {bbo_core.RELAUNCHED} (exit /b 0) else (pause & exit /b 0)' in py_line[0]
      and bbo_core.RELAUNCHED == 75, str(py_line))
b2_b = open(os.path.join(ROOT, '2b_啟動_一般權限.bat'), 'rb').read()
import glob  # noqa: E402
check('2b_啟動_一般權限.bat：只有英文字、設 BBO_NO_ADMIN、找到的 2_*.bat 只有 2_啟動.bat',
      all(c < 128 for c in b2_b) and b'BBO_NO_ADMIN=1' in b2_b and b'2_*.bat' in b2_b
      and [os.path.basename(p) for p in glob.glob(os.path.join(ROOT, '2_*.bat'))] == ['2_啟動.bat'])
desk = r'C:\Users\x\Desktop\bbo-pitch-analysis-main (1)\bbo-pitch-analysis-main\2_啟動.bat'
prm = bbo_core.admin_params(desk, ['--after-update', 'a b'])
# cmd /c 遇到有括號的路徑：拿掉第一個和最後一個引號，剩下的照常讀
inner = prm[3:][1:-1] if prm.startswith('/c "') and prm.endswith('"') else ''
check('用系統管理員權限重開：路徑有空白、括號也不會斷，參數照傳',
      inner == '"' + desk + '" --after-update "a b"' and bbo_core.admin_params(desk) == '/c ""' + desk + '""', prm)
check('不是 Windows：不重開', os.name == 'nt' or bbo_core.relaunch_as_admin(desk) is False)
import bbo_collector  # noqa: E402
_calls = []


def _fake_relaunch(ok):
    def f(b, a):
        _calls.append((b, list(a)))
        return ok
    return f


class _A:
    no_admin = False


_old_env = os.environ.pop('BBO_NO_ADMIN', None)
r1 = bbo_collector.ensure_admin(_A(), ['--after-update'], elevated=False, relaunch=_fake_relaunch(True))
check('不是系統管理員 → 要求一次（重開 2_啟動.bat、參數照傳），這個視窗結束',
      r1 is True and _calls and _calls[-1][0].endswith('2_啟動.bat') and _calls[-1][1] == ['--after-update']
      and 'BBO_NO_ADMIN' not in os.environ, str(_calls))
n0 = len(_calls)
r2 = bbo_collector.ensure_admin(_A(), [], elevated=False, relaunch=_fake_relaunch(False))
check('按「否」→ 照一般權限繼續，更新完自動重開時不再問', r2 is False and os.environ.get('BBO_NO_ADMIN') == '1' and len(_calls) == n0 + 1)
r3 = bbo_collector.ensure_admin(_A(), [], elevated=False, relaunch=_fake_relaunch(True))
check('設了 BBO_NO_ADMIN（2b_啟動_一般權限.bat）→ 不問', r3 is False and len(_calls) == n0 + 1)
os.environ.pop('BBO_NO_ADMIN', None)
_na = _A()
_na.no_admin = True
check('已經是系統管理員、查不到、--no-admin → 不問',
      not bbo_collector.ensure_admin(_A(), [], elevated=True, relaunch=_fake_relaunch(True))
      and (os.name == 'nt' or bbo_collector.ensure_admin(_A(), [], elevated=None, relaunch=_fake_relaunch(True)) is False)
      and not bbo_collector.ensure_admin(_na, [], elevated=False, relaunch=_fake_relaunch(True)) and len(_calls) == n0 + 1)
if _old_env is not None:
    os.environ['BBO_NO_ADMIN'] = _old_env
# v2.0.56：收得到也要寫出來（12/11 使用者：打開看不出來是不是系統管理員）
_al = bbo_core.admin_line
check('找到遊戲視窗時：收得到、收不到都印一行；查不到不印',
      '收得到' in _al(True, True) and '收不到' in _al(True, False) and '收得到' in _al(False, False)
      and '收得到' in _al(False, True) and _al(None, True) is None and _al(True, None) is None
      and '系統管理員' in _al(True, True) and '一般權限' in _al(True, False), _al(True, False))
check('收集器一開就寫自己是系統管理員還是一般權限',
      '系統管理員' in bbo_collector.show_admin(_A(), elevated=True)
      and '一般權限' in bbo_collector.show_admin(_A(), elevated=False)
      and (os.name == 'nt' or bbo_collector.show_admin(_A()) is None))
shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
