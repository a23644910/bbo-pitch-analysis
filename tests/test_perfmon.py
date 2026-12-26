# -*- coding: utf-8 -*-
"""即時效能監看（v2.0.70）：假時間、假的幀數和網路。真的 Windows 功能在 tests/win_perf_check.py。
  python tests/test_perfmon.py [--serve 8770 [--scene ok|frame|gap|wifi|server|new]]     # --serve：開假資料的手機網頁看版面
"""
import json
import os
import random
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
os.environ['BBO_DATA'] = tempfile.mkdtemp()
import perf_guard
import perf_win as W
import perfmon
from perfmon import Monitor, PmParser

fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {info if not ok else ''}")
    if not ok:
        fails.append(name)


UT = 1797426000.0         # unix − perf_counter（假的）


def play(sec=90, fps=180, hitch=(), gw_bad=(), inet_bad=(), game_bad=(), pitches=(), grab_hurt=0.0, seed=1, hz=144, udp=False,
         capped=False, frames=True, hurt_until=None, marks=(), fg_off=None):
    """假的一段比賽：hitch＝[(第幾秒, ms, gpu 幾成)]；*_bad＝[(從, 到)] 那段網路掉包、跳高；pitches＝[(◎ 第幾秒, 球種, 揮棒時間 or None)]"""
    rnd, m = random.Random(seed), Monitor(hz)
    m.game_on, m.fstate = True, 'run' if frames else 'need_pm'
    m.on_state({'in': True, 'fly': False, 'ut': UT, 'pc': 0.0})
    m.iface = {'wifi': True, 'sig': 78, 'band': '5G', 'rate': 866, 'down': 0.4, 'up': 0.2}
    t, hs, nextp, nextl, nextr = 0.0, sorted(hitch), 0.0, 0.0, 0.0
    grabs = []
    mk = sorted(marks)
    for s in range(int(sec)):
        m.fg = not (fg_off and fg_off[0] <= s < fg_off[1])      # v2.0.75：遊戲不在前面
        while mk and mk[0][0] < s + 1:                              # v2.0.75：收集器說「遊戲換畫面」（開 TAB、◎）
            a, w = mk.pop(0)
            m.on_mark({'w': w, 't': a + UT})
        while nextl < s + 1:
            m.on_loop(nextl, 0.013, 0.028, 0.1)
            grabs.append((nextl, nextl + 0.013))
            nextl += 0.1
        gi = 0
        loc = [g for g in grabs if g[0] >= s - 0.2]
        while frames and t < s + 1:
            ms = (1000 / fps) * (1 if capped else rnd.uniform(.85, 1.2))
            gpu = 0.5
            if hs and t >= hs[0][0]:
                _, ms, gpu = hs.pop(0)
            while gi < len(loc) and loc[gi][1] < t:
                gi += 1
            if grab_hurt and (hurt_until is None or t < hurt_until) and gi < len(loc) and loc[gi][0] < t + ms / 1000:
                ms += grab_hurt
            m.on_frame((t, t + ms / 1000, ms, ms * gpu, ms * .6, 24 + rnd.random() * 6 if rnd.random() < .1 else None, 'A'))
            t += ms / 1000
        while nextp < s + 1:
            def net(base, bads):
                if any(a <= nextp <= b for a, b in bads):
                    return None if rnd.random() < .35 else base + rnd.uniform(40, 160)
                return base + rnd.random() * 2
            m.on_ping('gw', nextp, net(2, gw_bad))
            m.on_ping('inet', nextp, net(8, tuple(inet_bad) + tuple(gw_bad)))
            g = net(34, tuple(game_bad) + tuple(inet_bad) + tuple(gw_bad))
            m.on_tcp(nextp, None if udp else {'rtt': g, 'retr': int(g is None), 'fresh': g is not None}, udp=2 if udp else 0)
            nextp += 0.5
        if nextr <= s:
            m.on_res({'cpu': 46, 'game': 21, 'ours': 6, 'dc': 2, 'perf': 128, 'ghz': 3.6, 'gpu': 62, 'gt': 74, 'ghot': False, 'mem': 58, 'free': 6.6,
                      'ac': True, 'dvr': False, 'others': [('chrome', 3.1, 1e4), ('LINE', 1.2, 0)]})
            nextr += 3
        for i, (p, k, kt) in enumerate(pitches):
            if s <= p + 2.6 < s + 1:
                m.on_pitch({'idx': i + 1, 't0': p + UT, 'name': k, 'sp': '168', 'res': 'STRIKE', 'side': 'opp', 'swing': int(kt is not None), 'kt': kt})
        m.tick(s + 1.0)
    return m, float(int(sec))


SWINGS = [(6 + i * 5.5, 'AP卡特球' if i % 2 else '四縫線', None if i % 5 == 4 else 0.1) for i in range(15)]


def scene(name):
    kw = {'ok': {}, 'frame': {'hitch': [(33.55, 64, .9), (50.1, 48, .3), (87.2, 71, .9)], 'marks': [(50.15, 'tab'), (87.0, 'ring')]},
          'gap': {'hitch': [(62.0, 40, .3), (71.3, 55, .3), (80.4, 38, .3), (87.2, 120, .3)]}, 'wifi': {'gw_bad': [(70, 90)]},
          'isp': {'inet_bad': [(72, 90)]}, 'server': {'game_bad': [(70, 90)]}, 'new': {'frames': False}}[name]
    m, now = play(pitches=SWINGS, **kw)
    m.guard = {'on': True, 'n': 14, 'names': ['chrome', 'LINE', 'OneDrive']}
    if name == 'frame':
        m.res.update(gt=88, gpu=99, ghot=True, cpu=71, ac=True)
    if name == 'wifi':
        m.iface.update(band='2.4G', sig=46)
    if name == 'ok':
        m.speed = {'down': 312.4, 'up': 98.1, 'load': 14, 't': 0}
    return m, now


def main():
    print('PresentMon 的 CSV')
    p = PmParser(1e7)
    p.feed('Application,ProcessID,SwapChainAddress,PresentRuntime,SyncInterval,PresentFlags,AllowsTearing,PresentMode,TimeInQPC,MsBetweenSimulationStart,'
           'MsBetweenPresents,MsBetweenDisplayChange,MsInPresentAPI,MsRenderPresentLatency,MsUntilDisplayed,CPUStartQPC,MsBetweenAppStart,MsCPUBusy,MsCPUWait,'
           'MsGPULatency,MsGPUTime,MsGPUBusy,MsGPUWait,MsAnimationError,AnimationTime,MsFlipDelay,MsAllInputToPhotonLatency,MsClickToPhotonLatency')
    f = p.feed('AceClient.exe,10,0x1,D3D9,0,0,1,Hardware: Legacy Flip,100000000,NA,5.0,5,0.1,1,8,99900000,5,4,1,1,3,2.5,.5,NA,NA,0,23.5,NA')
    ck('2.6：時間、ms、顯示卡、按鍵到畫面', f and abs(f[1] - 10) < 1e-9 and abs(f[0] - 9.995) < 1e-9 and f[2] == 5 and f[3] == 2.5 and f[5] == 23.5, f)
    p = PmParser(1e7)
    p.feed('Application,ProcessID,SwapChainAddress,CPUStartQPC,FrameTime,CPUBusy,GPUBusy')
    f = p.feed('AceClient.exe,10,0x1,100000000,16.0,9,8')
    ck('2.0～2.2 的欄位（開始時間＋FrameTime）', f and f[0] == 10 and abs(f[1] - 10.016) < 1e-9 and f[5] is None, f)
    ck('NA、亂掉的行不算', p.feed('AceClient.exe,10,0x1,NA,NA,NA,NA') is None and p.feed('warning: lost') is None)

    print('順的時候')
    m, now = scene('ok')
    s = m.snapshot(now)
    ck('幀數、1% low', 170 <= s['f']['fps'] <= 190 and 140 <= s['f']['low'] <= s['f']['fps'], s['f'])
    ck('判斷：順、網路正常', s['v']['lv'] == 0 and s['v']['t'] == '順' and s['nk'] is None, s['v'])
    ck('揮棒都順', s['sw']['n'] == s['sw']['ok'] == len([x for x in SWINGS if x[2] is not None and x[0] + 1.8 < 88]), s['sw'])
    ck('JSON 送得出去、不到 8 KB', len(json.dumps(s, ensure_ascii=False).encode()) < 8000, len(json.dumps(s)))

    print('遊戲卡')
    m, now = scene('frame')
    s = m.snapshot(now)
    ck('三次卡頓、原因（第 50 秒那次剛好在開 TAB）', m.hit_n == 3 and m.hit_by['gpu'] == 2 and m.hit_by['tab'] == 1, (m.hit_n, dict(m.hit_by)))
    ck('剛剛卡了 71 ms：顯示卡', s['v']['lv'] == 2 and '71' in s['v']['t'] and s['v']['s'].startswith('顯示卡'), s['v'])
    bad = [(x['k'], x['ms']) for x in m.swings if x['bad'] == 'frame']
    ck('那一下揮棒標成畫面卡（第 33、50 秒）', bad == [('AP卡特球', 64), ('四縫線', 48)], bad)
    ck('照球種分', {x['k']: x['bad'] for x in m.by_type()} == {'四縫線': 1, 'AP卡特球': 1}, m.by_type())
    ck('1% low 抓得到、平均看不出來', m.whole_frames()['fps'] > 165 and m.whole_frames()['hit'] == 3, m.whole_frames())

    print('網路：壞在哪一段')
    for nm, k in (('wifi', 'wifi'), ('isp', 'isp'), ('server', 'server')):
        m, now = scene(nm)
        v = m.snapshot(now)['v']
        ck(f'{nm} → {k}', v['k'] == k and v['lv'] == 2, v)
    m, now = play(90, gw_bad=())
    for i in range(40):
        m.on_ping('gw', 90 - 20 + i * .5, None if i % 3 == 0 else 60)        # 路由器懶得回 ping，外網、遊戲都沒事
    ck('路由器 ping 亂但外網沒事 → 不算', m.net_verdict(now)[0] == 0, m.net_verdict(now))
    m, now = play(90)
    for i in range(40):
        m.on_ping('inet', 70 + i * .5, None if i % 4 == 0 else 8)
    ck('外網 ping 掉、遊戲連線正常 → 不嚇人', m.net_verdict(now)[0] == 0 and '遊戲連線沒事' in m.net_verdict(now)[2], m.net_verdict(now))
    m, now = play(60, udp=True)
    ck('遊戲用 UDP：量不到就說量不到', m.snapshot(now)['kind'] == 'udp' and m.snapshot(now)['net']['game'] is None)
    m, _ = play(120, gw_bad=[(60, 90)], pitches=[(70, 'AP卡特球', .1), (20, '滑球', .1)])
    ln = m.lines()
    ck('整場摘要寫壞在哪、幾秒', any('不穩的時間：你這邊' in x for x in ln), ln)
    ck('揮棒網路卡', m.swing_stats()['net'] == 1 and m.swing_stats()['ok'] == 1, m.swing_stats())
    m, _ = play(200, inet_bad=[(40, 70), (120, 150)])
    eps = m.final()['net_episodes']
    ln = m.lines()
    ck('網路不穩的時段（v2.0.73）：兩段分開、記外網最高、這台沒在傳 → 說可能是家裡別的裝置或外線',
       len(eps) == 2 and all(e['sec'] >= 20 and (e['max_ms'] or 0) > 40 for e in eps)
       and any('網路不穩的時段' in x and '家裡別的裝置' in x for x in ln), (eps, ln))
    m.iface['up'] = 12.0
    ck('比賽中這台在上傳 → 提醒（上傳塞滿也會讓 ping 跳高）', any('背景在上傳 12 Mbps' in w for w in m.warnings(200)), m.warnings(200))
    ck('每 10 秒那一列多記上傳、讀寫最多的程式', perfmon.Monitor.ROW[-2:] == ['up_mbps', 'busy_io_mbs'] and len(m.rows[-1]) == len(perfmon.Monitor.ROW), m.rows[-1])
    m, _ = play(120, inet_bad=[(40, 90)])
    m.iface['up'] = 6.0
    m.res['others'] = [('GoogleDriveFS', 2.0, 9e5)]
    for k in range(5):
        m._episode(95 + k, 'isp')
    e = m.episodes_out()[-1]
    ck('網路不穩那段這台在上傳 → 也記那時讀寫最多的程式（v2.0.73）', e['io'] == ['GoogleDriveFS'] and any('讀寫最多：GoogleDriveFS' in x for x in m.lines()),
       (e, [x for x in m.lines() if '時段' in x]))

    print('分析程式有沒有拖慢遊戲（v2.0.73：≥1500 次、差要夠明顯、開頭 2 分鐘不算、封頂、每段重算、會改回來）')
    long = int(perfmon.CAP_SKIP + perfmon.CAP_MIN / 10 + 20)
    m, now = play(long)
    c = m.capture(whole=True)
    ck('沒影響 → 不怪它', c['n'] >= perfmon.CAP_MIN and c['hurt'] is False and not m.yielded and not m.yield_log, c)
    m, now = play(long, grab_hurt=6.0)
    c = m.capture(whole=True)
    ck('截圖時每幀多 6 ms → 抓得到、叫它慢下來', c['hurt'] and c['what'] == 'grab' and m.yielded and c['busy'] - c['idle'] > 4
       and m.yield_log and m.yield_log[0][1] is True, (c, m.yield_log))
    m, now = play(long, fps=60, hz=60, capped=True, hitch=[(x + .37, 40, .3) for x in range(5, long - 5, 3)])
    ck('60 幀、隨便哪裡都會卡（跟截圖無關）→ 不怪它', m.capture(whole=True)['hurt'] is False and not m.yielded, m.capture(whole=True))
    m, now = play(100, grab_hurt=6.0)
    ck('開頭 2 分鐘不下結論（就算真的有影響；12/17 開場 42 秒就判定拖慢）', m.capture() is None and not m.yielded, m.capture())
    flagged = []
    for sd in range(1, 6):      # 常常亂卡（跟截圖無關、每 0.1 秒 15% 機會卡 30～90 ms）→ 不怪它
        rr = random.Random(100 + sd)
        hs = [(x / 10 + rr.random() / 10, rr.uniform(30, 90), .3) for x in range(20, long * 10 - 10) if rr.random() < 0.15]
        m, now = play(long, fps=140, hitch=hs, seed=sd)
        flagged.append(bool(m.yield_log) or m.capture(whole=True)['hurt'])
    ck('常常亂卡、跟截圖無關（5 種亂數）→ 都不怪它', not any(flagged), flagged)
    # 12/17 筆電：開場載入卡 2.8 秒、接著 175、83、68 ms（每 10 秒最慢一幀）；2.0.71 開場 42 秒就判成拖慢、整場降成每秒 5 次，
    # 整場比下來卻看不出影響。那 42 秒為什麼判成拖慢量不到（逐幀沒存；這裡的假資料用舊規則也不會誤判）→ 開頭不判、每段重算、會改回來
    load = [(0.5, 2786.7, .1), (11.0, 175.1, .2), (21.0, 83.0, .2), (35.0, 68.1, .2)] + [(x + .21, 110, .2) for x in range(150, long, 41)]
    m, now = play(long, hitch=load)
    ck('開場載入卡 2.8 秒、偶爾換局卡 → 不怪它', not m.yielded and not m.yield_log and m.capture(whole=True)['hurt'] is False, m.yield_log)
    m, now = play(long, grab_hurt=6.0, hurt_until=60)
    ck('只有開頭 1 分鐘截圖會拖慢（之後沒有）→ 不放慢整場', not m.yield_log, m.yield_log)
    m, now = play(long + 2 * perfmon.CAP_MIN // 10 + 30, grab_hurt=6.0, hurt_until=long)
    ck('慢下來之後再比過看不出影響 → 改回來', [x[1] for x in m.yield_log] == [True, False] and not m.yielded, m.yield_log)
    ck('記下那時候比的數字（之後查得到為什麼）', m.yield_log[0][2]['n'] >= perfmon.CAP_MIN and m.yield_log[0][2]['busy'] > m.yield_log[0][2]['idle'],
       m.yield_log[0])
    fin = m.final()
    ck('摘要記得有慢下來過、幾點改回來', fin['yielded'] is True and len(fin['yield_log']) == 2 and any('改回來' in x for x in fin['lines']),
       (fin['yielded'], fin['lines'][-1:]))

    print('卡頓在一球的哪個時候（v2.0.73）')
    pits = [(20.0 + i * 10, '四縫線', None) for i in range(6)]
    hz_ = [(19.0, 40, .2), (20.2, 40, .2), (22.0, 40, .2), (25.5, 40, .2), (29.3, 40, .2), (30.1, 40, .2), (32.5, 40, .2), (85.0, 40, .2)]
    m, now = play(90, pitches=pits, hitch=hz_)
    rows, ph = m.hit_phases()
    got = [r[4] for r in rows]
    ck('出手前、球在飛、結果、兩球之間分得開（兩球的範圍重疊時算球在飛／出手前）',
       got == ['pre', 'flight', 'after', 'between', 'pre', 'flight', 'after', 'between'], got)
    ck('每分鐘幾次：兩球之間攤的時間長', ph['flight']['n'] == 2 and ph['flight']['per_min'] > ph['between']['per_min'], ph)
    ck('離 ◎ 幾秒', abs(rows[0][3] + 1.0) < .02 and abs(rows[1][3] - .2) < .02, rows[:2])
    ck('摘要多一行', any(x.startswith('卡頓在什麼時候') for x in m.lines()), m.lines())
    sw = [x for x in m.pitches if x['idx'] == 1]
    ck('每一球也記出手前 2 秒最慢一幀', sw and sw[0]['pre_ms'] == 40, sw)
    out = tempfile.mkdtemp()
    perfmon.write_game(out, m, m.final())
    import csv as _csv
    with open(os.path.join(out, 'perf_hitches.csv'), encoding='utf-8-sig') as f:
        hr = list(_csv.DictReader(f))
    ck('perf_hitches.csv：每一次一行', len(hr) == 8 and hr[0]['phase'] == 'pre' and float(hr[0]['time']) > UT, hr[:1])

    print('遊戲連線不在遊戲視窗那個程式上（v2.0.73）')
    m = Monitor(144)
    m.on_tcp(1.0, {'rtt': 30, 'retr': 0, 'fresh': True, 'proc': 'SPVPLoader.exe'})
    ck('記下連線是哪個程式的', m.game_net.get('proc') == 'SPVPLoader.exe' and m.final()['game_net']['proc'] == 'SPVPLoader.exe', m.game_net)
    svc = perfmon.Service.__new__(perfmon.Service)
    procs = [(10, 5, 'AceClient.exe'), (11, 10, 'crash.exe'), (5, 4, 'SPVPLoader.exe'), (6, 4, 'chrome.exe'), (7, 1, 'ace_net.exe'), (4, 0, 'System')]
    paths = {10: r'D:\Games\BBO\AceClient.exe', 5: r'D:\Games\BBO\SPVPLoader.exe', 6: r'C:\Program Files\Chrome\chrome.exe',
             7: r'D:\Games\BBO\bin\ace_net.exe', 11: r'D:\Games\BBO\crash.exe'}
    old = W.get_priority
    W.get_priority = lambda p: (W.NORMAL, 2, 1.0, paths[p]) if p in paths else None
    try:
        fam = svc.game_family(10, procs)
    finally:
        W.get_priority = old
    ck('遊戲開出來的＋裝在遊戲資料夾的（啟動器）都找；別的程式不找', set(fam) == {10, 11, 5, 7}, fam)

    print('遊戲換畫面、沒畫面、伺服器晚 40 ms 回應（v2.0.75，12/18 筆電）')
    m, now = play(40, hitch=[(37.05, 45, .2)], marks=[(37.1, 'tab')])
    v = m.verdict(now)
    ck('開 TAB 那一下卡（卡頓在收集器看到 TAB 前一點）→ 標成開 TAB、手機不亮紅、寫是遊戲換畫面',
       m.hit_by['tab'] == 1 and v['lv'] == 0 and '開 TAB' in v['s'] and '正常' in v['s'], (dict(m.hit_by), v))
    f = m.frames_now(now)
    ck('最近一分鐘「卡幾次」不算換畫面的（另外數）', f['hit'] == 0 and f['sc'] == 1, f)
    sn = m.snapshot(now)
    ck('手機 60 秒的長條：換畫面那一格標灰', sn['sc'] and sum(sn['sc']) == 1 and sn['ser'][sn['sc'].index(1)] >= 45, sum(sn['sc'] or []))
    m, now = play(40, hitch=[(37.05, 45, .2)])
    m.on_mark({'w': 'tab', 't': 37.15 + UT})
    ck('換畫面的標記比那一幀晚到 → 再看一次也算', m.verdict(now)['lv'] == 0 and m.hit_by['tab'] == 1, m.verdict(now))
    m, now = play(40, hitch=[(36.5, 500, .2)])
    m.on_mark({'w': 'tab', 't': 37.05 + UT})
    ck('開 TAB 停很久（0.5 秒，開始得比範圍早、結束在 TAB 畫好時）→ 也算開 TAB', m.hit_by['tab'] == 1 and m.verdict(now)['lv'] == 0,
       (dict(m.hit_by), m.verdict(now)))
    m, now = play(40, hitch=[(30.05, 45, .2)])
    m.on_mark({'w': 'tab', 't': 30.1 + UT})
    for j in range(500):
        m.on_mark({'w': 'ring', 't': 41 + j * 0.01 + UT})
    rows, _ = m.hit_phases()
    ck('晚到的標記改過的原因，之後再多標記也不會變回去（perf_hitches.csv 也是）', m.hit_by['tab'] == 1 and m.hit_by['game'] == 0
       and rows[0][2] == 'tab', (dict(m.hit_by), rows[:1]))
    m, now = play(40, hitch=[(37.5, 60, .2)], marks=[(36.0, 'ring')])
    ck('好壞球後（◎ 後 1.5 秒）換畫面 → 標成好壞球後換畫面', m.hit_by['scene'] == 1 and m.verdict(now)['lv'] == 0, dict(m.hit_by))
    m, now = play(40, hitch=[(39.0, 60, .2)], marks=[(36.0, 'ring')])
    ck('◎ 後 3 秒才卡 → 不算換畫面（原因照記；v2.0.89 起不亮，球已經結束）', m.hit_by['game'] == 1 and m.verdict(now)['lv'] == 0, dict(m.hit_by))
    m, now = play(60, hitch=[(10.05, 45, .2), (20.6, 50, .2), (30.0, 70, .2)], marks=[(10.1, 'tab'), (19.1, 'ring')])
    ln = m.lines()[0]
    ck('摘要：卡幾次、其中遊戲換畫面幾次（開 TAB、好壞球後）', '遊戲換畫面 2（開 TAB 1、好壞球後 1，正常）' in ln and '遊戲自己停了一下 1' in ln, ln)
    m, now = play(40, hitch=[(20.0, 30500, .1)])
    wf = m.whole_frames()
    ck('一幀 30 秒（遊戲在背景、沒在畫）→ 不算卡頓、不算 1% low，摘要另外寫', wf['hit'] == 0 and wf['gaps'] == 1 and wf['max'] < 1000
       and '沒畫面 1 次' in m.lines()[0], (wf, m.lines()[0]))
    m, now = play(40, hitch=[(37.05, 45, .2)], fg_off=(36, 39))
    ck('遊戲不在前面時卡 → 不算', m.hit_n == 0, m.hit_n)
    m = Monitor(144)
    m.in_match = True
    for i in range(40):
        m.on_tcp(i * .5, {'rtt': 26 + (i % 2), 'retr': 0, 'fresh': True})
    for i, r in enumerate((66, 67, 68, 74, 140, 27)):
        m.on_tcp(20 + i * .5, {'rtt': r, 'retr': 0, 'fresh': True})
    ck('遊戲連線剛好多 40 ms（伺服器晚回「收到」）不算跳高，真的 140 ms 照算',
       m.dack == 4 and m.net['game'].spikes == 1 and m.final()['game_net']['dack'] == 4, (m.dack, m.net['game'].spikes))
    for i in range(30):
        m.on_tcp(30 + i * .5, {'rtt': 66, 'retr': 0, 'fresh': True})
    st_ = m.net['game'].stats(45)
    ck('一直都多 40 ms（真的變慢了）→ 前幾次不算、之後照算（量得到、看得出不穩）',
       st_ and st_['n'] >= 20 and m.net['game'].spikes > 10 and m.net_verdict(45)[1] == 'server', (st_, m.net_verdict(45)))
    m, now = play(200, game_bad=[(40, 70), (120, 150)])
    ln = [x for x in m.lines() if '時段' in x]
    ck('只有遊戲伺服器那段不穩 → 時段寫「遊戲伺服器」，不寫「家裡別的裝置」',
       ln and '遊戲伺服器' in ln[0] and '家裡別的裝置' not in ln[0], ln)

    print('只有球在飛、揮棒前後卡住才亮紅（v2.0.89，工作單 #18）')
    m, now = play(40, hitch=[(37.05, 45, .2)])
    v, sn = m.verdict(now), m.snapshot(now)
    ck('換局、換打者（附近沒有球）卡 → 不亮，寫沒影響到球', v['lv'] == 0 and '45 ms' in v['s'] and '沒影響到球' in v['s'], v)
    ck('那一次照樣記（次數、原因、perf_hitches.csv、摘要），只是手機畫灰色、「卡到球」不算',
       m.hit_n == 1 and m.hit_by['game'] == 1 and len(m.hit_phases()[0]) == 1 and '卡 1 次' in m.lines()[0]
       and sn['f']['hit'] == 0 and sn['f']['sc'] == 1 and sum(sn['sc']) == 1 and sn['ser'][sn['sc'].index(1)] >= 45, (sn['f'], m.lines()[0]))
    m, now = play(40, hitch=[(37.3, 45, .2)], marks=[(37.0, 'ring')])
    v, sn = m.verdict(now), m.snapshot(now)
    ck('球在飛卡 → 亮紅、長條紅色', v['lv'] == 2 and '45' in v['t'] and sn['f']['hit'] == 1 and sum(sn['sc']) == 0, (v, sn['f']))
    m, now = play(40, hitch=[(37.3, 45, .2)])
    v0 = m.verdict(now)['lv']
    m.on_mark({'w': 'ring', 't': 37.4 + UT})
    ck('◎ 的標記比那一幀晚到 → 再看一次就亮', v0 == 0 and m.verdict(now)['lv'] == 2, (v0, m.verdict(now)))
    m, now = play(40, hitch=[(36.45, 400, .2)], marks=[(37.0, 'ring')])
    ck('停很久（◎ 前 0.55 秒開始、停到球在飛）→ 亮', m.verdict(now)['lv'] == 2, m.verdict(now))
    m, now = play(40, hitch=[(35.0, 45, .2)], marks=[(37.0, 'ring')])
    ck('出手前 2 秒卡 → 不亮，寫出手前', m.verdict(now)['lv'] == 0 and '出手前' in m.verdict(now)['s'], m.verdict(now))
    late = dict(hitch=[(35.8, 45, .2)], marks=[(35.0, 'ring')], pitches=[(35.0, 'S-曲球', .9)])
    m, now = play(37, **late)
    v0 = m.verdict(now)['lv']
    m, now = play(38, **late)
    ck('揮棒前後卡（慢球，◎ 後 0.8 秒、你 0.9 秒按）→ 那一球記完（◎ 後 2.6 秒）就亮', v0 == 0 and m.verdict(now)['lv'] == 2, (v0, m.verdict(now)))
    m, now = play(40, hitch=[(35.95, 45, .2)], marks=[(35.0, 'ring')], pitches=[(35.0, 'S-曲球', .9)])
    ck('時間剛好也在「好壞球後換畫面」範圍、但你正在揮棒 → 照揮棒算，亮（跟下面那排「畫面卡」一致）',
       m.hit_by['scene'] == 1 and m.swings[-1]['bad'] == 'frame' and m.verdict(now)['lv'] == 2, (dict(m.hit_by), m.verdict(now)))
    m, now = play(38, hitch=[(34.2, 45, .2)], marks=[(35.0, 'ring')], pitches=[(35.0, '四縫線', -.5)])
    ck('提早按（◎ 前 0.5 秒）那時候卡 → 亮，從知道那一刻算 6 秒（手機在別頁 3 秒才問一次也看得到）',
       m.verdict(now)['lv'] == 2 and m.verdict(42.0)['lv'] == 2 and m.verdict(45.0)['lv'] != 2, (m.verdict(now), m.verdict(42.0)))
    m, now = play(40, hitch=[(37.3, 45, .2)], marks=[(37.0, 'ring'), (37.35, 'tab')])
    ck('球在飛時你開 TAB → 照舊算開 TAB，不亮', m.hit_by['tab'] == 1 and m.verdict(now)['lv'] == 0, m.verdict(now))
    m, now = play(40, hitch=[(5.0 + i * 4, 60, .2) for i in range(7)])
    ck('最近一分鐘換局、換打者卡 7 次 → 不亮黃', m.frames_now(now)['sc'] == 7 and m.verdict(now)['lv'] == 0, (m.frames_now(now), m.verdict(now)))
    m, now = play(40, hitch=[(5.2 + i * 6, 60, .2) for i in range(4)], marks=[(5.0 + i * 6, 'ring') for i in range(4)])
    ck('最近一分鐘球在飛卡 4 次 → 亮黃「幀數不太穩」', m.verdict(now)['lv'] == 1 and '4 次' in m.verdict(now)['s'], m.verdict(now))
    m, now = play(40, hitch=[(5.2, 25, .2)] + [(8.0 + i, 120, .2) for i in range(20)], marks=[(5.0, 'ring')])
    ck('球在飛只輕輕卡 1 次、其他都在兩球之間 → 不會因為 1% low 被拉低亮黃', m.verdict(now)['lv'] == 0, (m.frames_now(now), m.verdict(now)))
    m, now = play(60, fps=35)
    ck('整體一直只有 35 幀（一次「卡」都沒有）→ 亮黃', m.verdict(now)['lv'] == 1 and '一直很低' in m.verdict(now)['t'] and m.frames_now(now)['weak'], m.verdict(now))
    m, now = play(60, fps=60, hz=60, capped=True)
    ck('鎖 60 幀 → 正常', m.verdict(now)['lv'] == 0 and not m.frames_now(now)['weak'], m.verdict(now))
    m, now = play(60, hitch=[(20.0, 33, .3)] * 300)
    ck('只慢 10 秒（載入、換場）→ 不算一直很低', m.verdict(now)['lv'] == 0, m.verdict(now))
    m, now = play(60, fps=35, fg_off=(0, 60))
    ck('遊戲不在前面時變慢 → 不算', m.verdict(now)['lv'] == 0, m.verdict(now))
    m = Monitor(144)
    m.game_on, m.fstate = True, 'run'
    for i in range(2000):
        m.on_frame((i * .01, i * .01 + (.06 if i == 1000 else .01), 60 if i == 1000 else 10, 5, 5, None, 'A'))
        if i % 100 == 99:
            m.tick((i + 1) * .01)
    sn = m.snapshot(20.0)
    ck('大廳、載入時的卡頓（不在比賽中，不記）→ 長條也是灰的', m.hit_n == 0 and sum(sn['sc']) == 1, (m.hit_n, sum(sn['sc'])))
    m, now = play(90, inet_bad=[(72, 90)], hitch=[(87.2, 60, .2)])
    ck('網路不穩照舊亮（兩球之間的卡頓不會蓋掉它）', m.verdict(now)['lv'] == 2 and m.verdict(now)['k'] == 'isp', m.verdict(now))

    print('提醒')
    m, now = scene('ok')
    m.res.update(ac=False, dvr=True, others=[('chrome', 12, 5e6)], free=.8, gpu=1)
    m.iface.update(band='2.4G', down=22)
    w = m.warnings(now)
    ck('沒插電、背景錄製、2.4G、背景程式、下載、記憶體、內顯', len(w) == 7 and w[0].startswith('沒插電') and any('chrome' in x and '下載' in x for x in w), w)
    m, now = play(20, fps=216, hz=60)
    ck('幀數沒鎖', any('沒鎖' in x for x in m.warnings(now)), m.warnings(now))

    print('資源讓路')

    class Api:
        def __init__(self):
            self.t = {10: [W.NORMAL, 2, 1.0, r'D:\Games\BBO\AceClient.exe'], 11: [W.NORMAL, 2, 1.0, r'D:\Games\BBO\guard.exe'],
                      20: [W.NORMAL, 2, 2.0, r'C:\Users\a\AppData\Local\Discord\app\Discord.exe'], 30: [W.NORMAL, 2, 3.0, r'C:\Program Files\Google\Chrome\chrome.exe'],
                      31: [W.BELOW_NORMAL, 2, 3.1, r'C:\Program Files\LINE\LINE.exe'], 40: [W.NORMAL, 2, 4.0, r'C:\Windows\explorer.exe'],
                      41: [W.NORMAL, 2, 4.0, r'C:\Program Files\NVIDIA Corporation\NvContainer\nvcontainer.exe'], 50: [W.NORMAL, 2, 5.0, r'C:\py\python.exe'],
                      51: [W.NORMAL, 2, 5.0, r'C:\py\python.exe'], 60: [W.NORMAL, 2, 6.0, r'C:\Program Files\Service\svc.exe'], 70: [W.HIGH, 2, 7.0, r'C:\x\hi.exe'],
                      80: [W.NORMAL, 2, 8.0, r'C:\obs\obs64.exe']}

        def session_of(self, pid):
            return 0 if pid == 60 else 1

        def get_priority(self, pid):
            return tuple(self.t[pid]) if pid in self.t else None

        def set_priority(self, pid, pr, io=None, eco=None, created=None):
            if pid not in self.t or (created is not None and self.t[pid][2] != created):
                return False
            self.t[pid][0] = pr
            if io is not None:
                self.t[pid][1] = io
            return True
    api = Api()
    path = os.path.join(os.environ['BBO_DATA'], 'perf', 'guard_state.json')
    procs = [(p, 50 if p == 51 else 1, v[3].rsplit('\\', 1)[1]) for p, v in api.t.items()]
    before = {p: v[:2] for p, v in api.t.items()}
    g = perf_guard.Guard(path, api)
    keep = perf_guard.family(procs, 50) | {10}
    g.apply(procs, 10, keep)
    low = {p for p, v in api.t.items() if v[0] == W.IDLE}
    ck('只降 Chrome、LINE；遊戲、防外掛、Discord、OBS、Windows、驅動、分析程式都不碰', low == {30, 31} and api.t[30][1] == 1, low)
    ck('名字', g.names() == ['chrome', 'LINE'], g.names())
    g.apply(procs, 10, keep)
    g2 = perf_guard.Guard(path, api)                     # 收集器被強制關掉 → 下次開
    ck('被強制關掉，下次開先改回來', g2.restore_leftovers() == 2 and {p: v[:2] for p, v in api.t.items()} == before)
    g2.apply(procs, 10, keep)
    api.t[30][2] = 9.9                                    # pid 被別的程式重用
    api.t[30][0] = W.NORMAL
    g2.restore()
    ck('改回來；pid 被重用的不碰', api.t[31][:2] == before[31] and api.t[30][0] == W.NORMAL and not os.path.exists(path))

    print('安裝 PresentMon')
    import io
    op = lambda req, timeout=0: io.BytesIO(b'not the real file')
    try:
        perfmon.install_presentmon(os.environ['BBO_DATA'], op)
        ck('指紋不對不裝', False)
    except RuntimeError as e:
        ck('指紋不對不裝', '指紋' in str(e) and not any(x.endswith('.exe') for x in os.listdir(os.environ['BBO_DATA'])))
    import hashlib
    q = perfmon.install_presentmon(os.environ['BBO_DATA'], op, sha=hashlib.sha256(b'not the real file').hexdigest())
    ck('指紋對就裝、找得到', perfmon.find_presentmon(os.environ['BBO_DATA']) == q)

    print('整個流程：收集器 ↔ 監看程式 ↔ 手機')
    out = tempfile.mkdtemp()
    link = perfmon.Link(out)
    import types
    import hud_server
    h = hud_server.HudServer.__new__(hud_server.HudServer)
    h.perf, h.port, h.html, h.boot, h.v = link, 18790, b'', 1, 1
    h.matcher, h.db = None, types.SimpleNamespace(folder=out)
    port = h.start()
    t0 = time.perf_counter()
    while link.ver < 3 and time.perf_counter() - t0 < 15:
        t = time.perf_counter()
        link.loop(t, .01, .02, .1, True, False, 4321)
        time.sleep(.1)
    link.pitch({'unix_time': time.time() - 3, 'idx': 1, 'pitch': 'AP卡特球', 'speed': '170', 'result': 'STRIKE', 'pitcher_side': 'opp', 'swing': '1',
                'key_swing': 'S', 'key_t': '0.2'})
    link.pitch({'unix_time': '', 'idx': 2})
    link.mark('tab', time.time())                       # v2.0.75
    link.loop(time.perf_counter(), .01, .02, .1, True, False, 4321, fg=False)
    d = json.loads(urllib.request.urlopen(f'http://127.0.0.1:{port}/perf').read())
    ck('手機拿得到', d.get('on') is True and d.get('in') is True and 'v' in d, d)

    def post(body, hdr):
        r = urllib.request.Request(f'http://127.0.0.1:{port}/perf/cmd', data=json.dumps(body).encode(), headers=hdr, method='POST')
        return json.loads(urllib.request.urlopen(r).read())['ok']
    ck('指令要有標頭', post({'cmd': 'guard', 'on': False}, {}) is False and post({'cmd': 'guard', 'on': False}, {'X-BBO': '1'}) is True)
    ck('不認得的指令不收', post({'cmd': 'kill', 'pid': 1}, {'X-BBO': '1'}) is False and post([1], {'X-BBO': '1'}) is False)
    time.sleep(1.2)
    ck('讓路開關記住了', json.load(open(os.path.join(perfmon.perf_dir(), 'settings.json')))['guard'] is False)
    fin = link.stop()
    lk = perfmon.Link.__new__(perfmon.Link)                # 收集器那邊：監看程式說改回來就改回來（v2.0.73）
    lk.yielded, lk.latest, lk.ver, lk.final, lk.why, lk.done = False, b'', 0, None, '', threading.Event()
    seen = []
    lines_ = [b'{"t":1,"yield":true}\n', b'{"t":2,"yield":true}\n', b'{"t":3,"yield":false}\n']
    lk.p = types.SimpleNamespace(stdout=(seen.append(lk.yielded) or x for x in lines_))
    lk._read()
    ck('收集器讀得到慢下來、改回來', seen == [False, True, True] and lk.yielded is False, (seen, lk.yielded))
    ck('收尾：perf.json、perf_swings.csv', fin is not None and os.path.exists(os.path.join(out, 'perf.json')) and os.path.exists(os.path.join(out, 'perf_swings.csv')), fin)
    ck('收尾後手機看到停了', json.loads(link.state()).get('off') == 1)
    h.stop()
    print('\n有錯：' + '、'.join(fails) if fails else '\n全部通過')
    return 1 if fails else 0


def serve(port, name):
    """假資料的手機網頁（看版面用）"""
    import types
    import hud_server
    m, now = scene(name)
    h = hud_server.HudServer.__new__(hud_server.HudServer)
    body = json.dumps(m.snapshot(now), ensure_ascii=False).encode()
    h.perf = types.SimpleNamespace(state=lambda: body, command=lambda c: True)
    h.port, h.boot, h.v, h.matcher = port, 1, 1, None
    h.html = open(os.path.join(ROOT, 'engine', 'hud_live.html'), encoding='utf-8').read().encode()
    h.db = types.SimpleNamespace(folder=tempfile.mkdtemp())
    h.update_info = lambda: {'available': False}
    h._payload = lambda: json.dumps({'v': '1.1', 'side': 'bat', 'mode': '1v1', 'hand': 'R', 'sb': {'inning': 3, 'half': '上', 'balls': 1, 'strikes': 2, 'outs': 1,
                                     'score_away': 2, 'score_home': 1}, 'pitcher': None, 'player': None, 'pitches': [], 'recent': [], 'chase': []}).encode()
    print('http://127.0.0.1:%d/#perf' % h.start(), flush=True)
    threading.Event().wait()


if __name__ == '__main__':
    if '--serve' in sys.argv:
        serve(int(sys.argv[sys.argv.index('--serve') + 1]), sys.argv[sys.argv.index('--scene') + 1] if '--scene' in sys.argv else 'ok')
    sys.exit(main())
