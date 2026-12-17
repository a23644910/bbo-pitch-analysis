# -*- coding: utf-8 -*-
"""效能（v2.0.61）：收集器每一圈各段計時、大廳選單讀慢一點；掉幀測試工具（tools/dev/perf_probe.py）的統計和報告。
  python tests/test_perf.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_perf_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import bbo_collector as bc  # noqa: E402
import perf_probe as pp  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info else ''))
    if not ok:
        fails.append(name)


# ---- 下一圈隔多久
P, B = 0.2, 15
check('比賽中：平常照設定、球在飛讀快', bc.loop_period(False, False, None, 2.0, P, B) == P
      and abs(bc.loop_period(False, True, None, 2.0, P, B) - 1 / B) < 1e-9)
check('即時：大廳、選單（30 秒沒看到記分板／TAB）每秒 1 張', bc.loop_period(False, False, None, 31.0, P, B) == bc.LIVE_IDLE_PERIOD)
check('影片：大廳、選單照舊每 0.5 秒一格', bc.loop_period(True, False, None, 31.0, 0.1, 30) == bc.IDLE_PERIOD)
check('有一球在處理就不讀慢（大廳判斷不管）', bc.loop_period(False, True, {'t0': 0}, 99.0, P, B) == 1 / B)
check('筆電設定本來就比 1 秒慢的不會變快', bc.loop_period(False, False, None, 31.0, 2.0, B) == 2.0)


# ---- 每一圈各段計時
class FakeClock:
    t = 0.0

    def __call__(self):
        return self.t


fc = FakeClock()
sp = bc.StagePerf(clock=fc)
for _ in range(4):
    sp.start()
    fc.t += 0.012
    sp.lap('grab')
    fc.t += 0.003
    sp.lap('teams')
    fc.t += 0.001
    sp.end()
w = sp.window()
check('每圈平均：抓圖 12、隊伍欄 3、其他 1 ms', abs(w['grab'] - 12) < 1e-6 and abs(w['teams'] - 3) < 1e-6 and abs(w['other'] - 1) < 1e-6, w)
check('狀態列那段拿完就歸零、整場平均還在', sp.window() == {} and abs(sp.total()['grab'] - 12) < 1e-6, sp.total())
check('印出來照順序、中文名字', sp.line(w).startswith('抓圖 12.0｜隊伍欄 3.0｜其他 1.0'), sp.line(w))
check('收集器 CPU%：沒錯就回數字', isinstance(bc._cpu_pct(os.times(), bc.time.perf_counter() - 1), float))

# ---- 掉幀測試的統計
ms = [16.7] * 1180 + [40.0] * 10 + [100.0] * 2
fs = pp.frame_stats(ms)
check('幀數統計：60 fps 左右、中位數 16.7、卡頓 12 次、1% low', 55 < fs['fps'] < 60 and fs['median_ms'] == 16.7 and fs['hitches'] == 12
      and fs['max_ms'] == 100.0 and 15 < fs['low1_fps'] < 25, fs)
check('一幀都沒有 → frames 0', pp.frame_stats([]) == {'frames': 0})

v1 = os.path.join(TMP, 'pm_v1.csv')
with open(v1, 'w', encoding='utf-8') as f:
    f.write('Application,ProcessID,SwapChainAddress,Runtime,TimeInSeconds,MsBetweenPresents\n')
    f.write('AceClient.exe,123,0x1,D3D9,0.016,16.6\nAceClient.exe,123,0x1,D3D9,0.033,17.0\nobs64.exe,9,0x2,DXGI,0.01,8.0\n')
v2 = os.path.join(TMP, 'pm_v2.csv')
with open(v2, 'w', encoding='utf-8') as f:
    f.write('Application,ProcessID,SwapChainAddress,PresentRuntime,CPUStartTime,FrameTime,CPUBusy\n')
    f.write('AceClient.exe,123,0x1,D3D9,1.0,16.5,3.0\nACECLIENT.EXE,123,0x1,D3D9,2.0,33.4,3.0\n')
check('PresentMon 1.x 的 CSV（MsBetweenPresents）：只算遊戲', pp.read_presentmon_csv(v1) == [16.6, 17.0], pp.read_presentmon_csv(v1))
check('PresentMon 2.x 的 CSV（FrameTime）：大小寫不同也算', pp.read_presentmon_csv(v2) == [16.5, 33.4], pp.read_presentmon_csv(v2))
check('沒有這個檔 → 空的', pp.read_presentmon_csv(os.path.join(TMP, 'none.csv')) == [])

a = {1: ('AceClient.exe', 10.0), 2: ('python.exe', 5.0), 3: ('obs64.exe', 20.0), 4: ('python.exe', 1.0), '_system': ('_system', (100.0, 400.0))}
b = {1: ('AceClient.exe', 14.0), 2: ('python.exe', 7.0), 3: ('obs64.exe', 30.0), 4: ('python.exe', 9.0), '_system': ('_system', (130.0, 480.0))}
cu = pp.cpu_usage(a, b, 10.0, me=4)
check('CPU：遊戲 40%、收集器 20%（不算測試自己）、直播 100%、整台 37.5%', cu['game'] == 40.0 and cu['collector'] == 20.0
      and cu['obs'] == 100.0 and cu['system'] == 37.5 and cu['top'][0] == (100.0, 'obs64.exe'), cu)

res = [{'label': '只有遊戲', 'time': '20261214_010000', 'phases': {'still': {'frames': {'fps': 60.0, 'low1_fps': 50.0, 'hitches': 0}},
                                                                  'move': {'frames': {'fps': 58.0, 'low1_fps': 30.0, 'hitches': 4},
                                                                           'cpu': {'game': 30.0, 'collector': 0.0, 'obs': 0.0, 'system': 10.0}}}},
       {'label': '都開', 'time': '20261214_011000', 'phases': {'move': {'frames': {}, 'cpu': {'game': 31.0, 'collector': 25.0}}}}]
rows = pp.report_rows(res)
md = pp.report_md(rows)
check('報告：照時間排、一個情況一行、沒量到的留空', rows[0][0] == '只有遊戲' and rows[0][5] == 58.0 and rows[1][9] == 25.0
      and md.count('\n') == 4 and '| 都開 |' in md, md)
check('情況名字可以當檔名', pp._safe('遊戲＋收集器 dxcam') == '遊戲_收集器_dxcam')

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print()
if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
