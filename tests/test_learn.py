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
hk = bbo_core.Hotkeys.__new__(bbo_core.Hotkeys)
import collections  # noqa: E402
hk.game_keys, hk.key_events, hk._down, hk.log_path, hk.source = collections.deque(), collections.deque(), set(), os.path.join(TMP, 'keys.jsonl'), None
for t, k, e in ((7.0, 'w', 'down'), (7.1, 'w', 'up'), (8.0, 'a', 'down'), (8.3, 'a', 'down'), (8.9, 'a', 'up')):
    if e == 'down' and k not in hk._down:
        hk._down.add(k)
        hk.game_keys.append((t, k))
        hk._event(t, k, 'down')
    elif e == 'up' and k in hk._down:
        hk._down.discard(k)
        hk._event(t, k, 'up')
check('按住不放只記一次、按下放開都寫進 keys.jsonl', len(hk.key_events) == 4 and
      sum(1 for _ in open(os.path.join(TMP, 'keys.jsonl'), encoding='utf-8')) == 4, str(list(hk.key_events)))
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
kr = [dict(data[0], key_swing='A', key_dt='-0.05', key_n=1), dict(data[1], key_swing='S', key_dt='0.02', key_n=1)]
kl = learn.key_lines(kr + [dict(data[2], key_n=0, result='STRIKE', swing='0')])
check('按鍵報告：揮哪一種、早晚', any('揮哪一種：A 1 次、S 1 次' == x for x in kl), str(kl))
# 揮棒偵測 vs 按鍵：沒有記到按鍵的場次（以前的直播）不能算成「你沒按」
old = [dict(data[i], game='old', result='STRIKE', swing='1', key_n='') for i in range(10, 30)]
kl2 = learn.key_lines(kr + [dict(data[2], key_n=0, result='STRIKE', swing='0')] + old)
cmp_line = [x for x in kl2 if x.startswith('揮棒偵測 vs 你的按鍵')]
check('揮棒偵測 vs 按鍵：沒記到按鍵的場次不算', cmp_line and '你沒按 0' in cmp_line[0] and '/22 ' not in cmp_line[0], str(cmp_line))
rep = learn.report(data)
check('學習報告有五段', sum(1 for x in rep if x.startswith('## ')) == 5, str([x for x in rep if x.startswith('## ')]))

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
