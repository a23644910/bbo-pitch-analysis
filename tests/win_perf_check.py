# -*- coding: utf-8 -*-
"""真的 Windows 上跑的檢查（GitHub Actions windows-latest；也可以在自己的電腦跑）：效能監看用到的系統功能真的讀得到。
  python tests/win_perf_check.py [--presentmon]      # --presentmon：下載官方 PresentMon，開一個小視窗當遊戲量幀數
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
os.environ.setdefault('BBO_DATA', tempfile.mkdtemp())
for st in (sys.stdout, sys.stderr):
    st.reconfigure(encoding='utf-8')
if not sys.platform.startswith('win'):
    print('不是 Windows，跳過')
    sys.exit(0)
import ctypes
import bbo_core
import perf_guard
import perf_win as W
import perfmon

bad = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {info}", flush=True)
    if not ok:
        bad.append(name)


print('系統管理員', bbo_core.is_elevated(), '｜session', W.session_of(os.getpid()), '｜CPU', os.cpu_count())
ck('perf_counter 跟 QPC 同一個起點', abs((lambda q: (W.k32.QueryPerformanceCounter(ctypes.byref(q)), q.value)[1])(ctypes.c_longlong()) / W.qpc_freq() - time.perf_counter()) < 0.05)
ps = W.processes()
ck('程式清單', any(p == os.getpid() for p, _, _ in ps), len(ps))
m = W.CpuMeter()
m.sample()
t = time.perf_counter()
while time.perf_counter() - t < 1.0:
    pass
s = m.sample()
me = s['procs'].get(os.getpid(), {})
ck('CPU：整台、自己（忙一個核心）', s['total'] and me.get('cpu', 0) > 60 / os.cpu_count(), (round(s['total'], 1), round(me.get('cpu', 0), 1)))
ck('網卡結構大小 1352', ctypes.sizeof(W.MIB_IF_ROW2) == 1352, ctypes.sizeof(W.MIB_IF_ROW2))
gw, idx = W.route()
nic = W.net_if(idx)
ck('路由、網卡', idx is not None and nic and nic['in'] > 0, (gw is not None, {k: nic[k] for k in ('wifi', 'name', 'rx', 'tx', 'in')} if nic else None))
p = W.Pinger('127.0.0.1')
r = [p.ping() for _ in range(5)]
ck('ping 自己', all(x is not None and x < 50 for x in r), [round(x, 2) for x in r if x is not None])
p = W.Pinger('203.0.113.1', 300)
ck('ping 不存在的位址 → None', p.ping() is None)
g = W.Pinger(gw).ping() if gw else None
print('     閘道 ping', g, '外網', W.Pinger('8.8.8.8').ping())
# TCP 來回時間：自己連 GitHub，看 Windows 的統計
c = socket.create_connection(('github.com', 80), 10)
tw = W.TcpWatch()
tw.read(os.getpid())
for k in range(4):
    c.sendall(b'HEAD / HTTP/1.1\r\nHost: github.com\r\nConnection: keep-alive\r\n\r\n')
    c.recv(4096)
    time.sleep(0.2)
row = tw.read(os.getpid())
print('     TCP', row and {k: row[k] for k in ('n', 'port', 'rtt', 'srtt', 'retr', 'rate', 'ok', 'fresh')})
ck('遊戲連線的來回時間（TCP 統計）', row and row['ok'] and 0 < row['srtt'] < 1000 and row['port'] == 80)
c.close()
u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
u.bind(('0.0.0.0', 0))
ck('UDP 有在用', W.udp_ports(os.getpid()) >= 1)
pdh = W.Pdh()
time.sleep(1)
d = pdh.read()
print('     效能計數器', d, 'base', W.base_mhz())
ck('記憶體', W.memory()[0] and W.memory()[1] > 0, W.memory())
print('     插電', W.on_ac(), '螢幕 Hz', W.screen_hz(), '背景錄製', W.background_recording(), '顯示卡', W.Gpu().read(), 'Wi-Fi', W.Wifi().read(nic['guid']) if nic else None)
# 讓路：開一個假的程式（不在 C:\Windows 底下的 python），降了要改得回來
dummy = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
time.sleep(0.7)
a = W.get_priority(dummy.pid)
ck('讀優先順序', a and a[0] in (W.NORMAL, W.BELOW_NORMAL) and a[3], a)
gd = perf_guard.Guard(os.path.join(os.environ['BBO_DATA'], 'perf', 'guard_state.json'))
gsess = W.session_of(os.getpid())
procs = [(dummy.pid, os.getpid(), 'chrome.exe')]
if gsess == 0:
    print('     （這裡是 session 0，把規則的 session 檢查換掉）')
    real = W.session_of
    W.session_of = lambda pid: 1
n = gd.apply(procs, os.getpid(), {os.getpid()}) if not a[3].lower().startswith(os.path.dirname(sys.executable).lower()) else None
if n is None:         # 假遊戲（這支）跟假程式是同一個 python 資料夾 → 規則會跳過，直接改
    gd.low[dummy.pid] = {'name': 'chrome.exe', 'pr': a[0], 'io': a[1], 't': a[2]}
    gd._save()
    W.set_priority(dummy.pid, W.IDLE, 1, True, a[2])
b = W.get_priority(dummy.pid)
ck('讓路：CPU Idle、讀寫 Low', b[0] == W.IDLE and b[1] == 1, b[:2])
g2 = perf_guard.Guard(gd.path)
ck('被強制關掉後，下次開會改回來', g2.restore_leftovers() == 1 and W.get_priority(dummy.pid)[:2] == a[:2], W.get_priority(dummy.pid)[:2])
dummy.kill()

if '--presentmon' in sys.argv:
    print('PresentMon')
    exe = perfmon.install_presentmon()
    ck('官方下載、指紋對', os.path.exists(exe), os.path.getsize(exe))
    game = subprocess.Popen([sys.executable, '-c', '''
import os, time
import pygame
from pygame._sdl2 import video
pygame.init()
names = [d.name for d in video.get_drivers()]
w = video.Window("fake game", size=(320, 180))
r = None
for n in ("direct3d", "direct3d11", "direct3d12", "opengl", "software"):
    if n in names:
        try:
            r = video.Renderer(w, names.index(n), vsync=False); r.clear(); r.present(); break
        except Exception as e:
            print("driver", n, e, flush=True)
print("fake game:", names, "->", n, flush=True)
t0 = time.perf_counter(); n = 0
while time.perf_counter() - t0 < 110:
    pygame.event.pump(); r.draw_color = (n % 255, 0, 0, 255); r.clear(); r.present(); n += 1
    time.sleep(0.120 if n % 200 == 0 else 0.010)
'''])
    time.sleep(4)
    print('     假遊戲還在嗎', game.poll() is None)
    x = subprocess.run([exe, '--output_stdout', '--no_console_stats', '--qpc_time', '--no_track_display', '--no_track_gpu', '--no_track_input', '--timed', '4', '--terminate_after_timed', '--stop_existing_session',
                        '--session_name', 'bbo_test'], capture_output=True, text=True, errors='replace', timeout=40)
    ls = x.stdout.splitlines()
    import collections
    print('     PresentMon 看到的：', collections.Counter(q.split(',')[0] for q in ls[1:]).most_common(6), '｜', x.stderr[-400:])
    print('     欄位：', ls[0] if ls else None)
    print('     一行：', next((q for q in ls[1:] if q.lower().startswith('python')), ls[1] if len(ls) > 1 else None))
    pid = game.pid
    for q, pp, nm in W.processes():           # venv 的 python 會再開一層
        if pp == game.pid and nm.lower().startswith('python'):
            pid = q
    out = os.path.join(os.environ['BBO_DATA'], 'g')
    os.makedirs(out, exist_ok=True)
    link = perfmon.Link(out)
    t0, ring = time.perf_counter(), 0.0
    while time.perf_counter() - t0 < 45:
        t = time.perf_counter()
        link.loop(t, 0.004, 0.010, 0.1, True, False, pid)
        time.sleep(0.1)
        if t - t0 > 37 and t - ring > 0.9:          # v2.0.89：最後 8 秒一直有「球在飛」（假遊戲每 2～3 秒停一下）
            ring = t
            link.mark('ring', time.time())
        if abs(t - t0 - 36) < 0.05:
            link.pitch({'unix_time': time.time() - 2.5, 'idx': 1, 'pitch': 'AP卡特球', 'speed': '170', 'result': 'STRIKE', 'pitcher_side': 'opp',
                        'swing': '1', 'key_swing': 'S', 'key_t': '0.2'})
    snap = json.loads(link.state())
    print(json.dumps({k: snap.get(k) for k in ('v', 'f', 'fs', 'fm', 'net', 'kind', 'res', 'warn', 'cap', 'sw', 'hz', 'if')}, ensure_ascii=False)[:3000])
    ck('手機看得到幀數', (snap.get('f') or {}).get('fps', 0) > 20, snap.get('f'))
    f = snap.get('f') or {}
    ck('抓到故意停 0.12 秒的卡頓', f.get('hit', 0) + f.get('sc', 0) >= 2, f)
    ck('球在飛的時候才算影響到球（v2.0.89）：前面沒有球的不算、最後 8 秒的算，而且亮紅',
       f.get('hit', 0) >= 1 and f.get('sc', 0) >= 1 and (snap.get('v') or {}).get('lv') == 2, (f, snap.get('v')))
    link.command({'cmd': 'speed'}) and print('     比賽中按測網速', end=' ')
    time.sleep(1.5)
    print(json.loads(link.state()).get('speed'))
    link.loop(time.perf_counter(), 0.004, 0.010, 0.1, False, False, pid)
    time.sleep(0.3)
    link.command({'cmd': 'speed'})
    time.sleep(13)
    print('     測網速', json.loads(link.state()).get('speed'))
    fin = link.stop()
    ck('收尾有摘要', bool(fin and fin.get('lines')), fin and fin.get('lines'))
    ck('寫了 perf.json、timeline、swings', all(os.path.exists(os.path.join(out, f)) for f in ('perf.json', 'perf_timeline.csv', 'perf_swings.csv')))
    print('     監看程式 log：', open(os.path.join(perfmon.perf_dir(), 'perfmon.log'), encoding='utf-8').read()[-1500:])
    time.sleep(1)
    left = subprocess.run(['logman', 'query', '-ets'], capture_output=True, text=True, errors='replace').stdout
    ck('沒有留下 PresentMon 的紀錄工作', 'bbo_perf' not in left)
    ck('沒有留下 PresentMon 程式', not any('presentmon' in n.lower() for _, _, n in W.processes()))
    game.kill()

# 真的收集器跑 20 秒（截整個螢幕、沒有遊戲）：監看程式接得上、收得了尾、優先順序和設定不出錯
print('收集器＋監看')
e = dict(os.environ, BBO_DATA=tempfile.mkdtemp(), BBO_NO_ADMIN='1')
x = subprocess.run([sys.executable, os.path.join(ROOT, 'engine', 'bbo_collector.py'), '--whole-screen', '--minutes', '0.35', '--no-open', '--no-zip', '--port', '8790'],
                   capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=150, env=e)
print('     ' + '\n     '.join((x.stdout + x.stderr).splitlines()[-22:]))
import glob
ms = glob.glob(os.path.join(e['BBO_DATA'], 'captures', '*', 'meta.json'))
mt = json.load(open(ms[0], encoding='utf-8')) if ms else {}
ck('收集器跑完、meta.json 有效能', x.returncode == 0 and mt.get('perfmon') is not None and mt.get('perf_ms'), {k: mt.get(k) for k in ('perfmon', 'perf_ms', 'cpu_pct')})
ck('perf.json 在場次資料夾', bool(glob.glob(os.path.join(e['BBO_DATA'], 'captures', '*', 'perf.json'))))

print('有錯：' + '、'.join(bad) if bad else '全部通過')
sys.exit(1 if bad else 0)
