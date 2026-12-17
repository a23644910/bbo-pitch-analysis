# -*- coding: utf-8 -*-
"""按鍵會不會被分析程式卡住（Windows；v2.0.70，使用者 12/17：揮棒時常有微微的 lag）。

鍵盤勾子（pynput，2.0.45～2.0.69 用的）：你每按一個鍵，Windows 先叫勾子、等它回來，才把按鍵交給遊戲。
勾子跟辨識在同一個 Python 裡，球在飛的時候辨識最忙（每秒 30 次），勾子就要排隊 → 按鍵晚到，遊戲幀數卻完全正常。
這支量「送一個沒有作用的鍵（F24）出去，多久才送到」：沒有勾子／有勾子但程式閒著／有勾子而且正在辨識／輪詢（2.0.70 改用的）。
--busy N：另外開 N 個標準優先順序、一直算的程式，模擬「遊戲把 CPU 吃滿」（收集器是低於標準，搶不到 CPU 時勾子最容易慢）。

用法：.venv\\Scripts\\python.exe tools\\dev\\key_latency.py [--n 400]
（不用開遊戲；一般權限也能量。數字是「多等幾毫秒」，1 幀在 60 fps 是 16.7 ms）
"""
import argparse
import ctypes
import json
import os
import statistics
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np

import bbo_core


class KI(ctypes.Structure):
    _fields_ = [('vk', ctypes.c_ushort), ('scan', ctypes.c_ushort), ('flags', ctypes.c_ulong), ('time', ctypes.c_ulong),
                ('extra', ctypes.c_void_p), ('pad', ctypes.c_ubyte * 8)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', ctypes.c_ulong), ('ki', KI)]


def send(vk, up):
    i = INPUT(1, KI(vk, 0, 2 if up else 0, 0, None))
    t = time.perf_counter()
    n = ctypes.windll.user32.SendInput(1, ctypes.byref(i), ctypes.sizeof(INPUT))
    return (time.perf_counter() - t) * 1000, n


class Load:
    """跟收集器一樣：每秒 30 圈，截一張 1360×768、跑平常每圈都跑的那些辨識"""

    def __init__(self, fps=30):
        self.stop, self.ms, self.fps = False, [], fps
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def run(self):
        import charge
        import movement
        from cardreader import is_tab_screen
        from sbreader import read_scoreboard
        rng = np.random.default_rng(1)
        base = np.kron(rng.integers(0, 255, (96, 170, 3), dtype=np.uint8), np.ones((8, 8, 1), np.uint8))
        try:
            import mss
            sct = mss.mss()
            m = sct.monitors[1]
            box = {'left': m['left'], 'top': m['top'], 'width': min(1360, m['width']), 'height': min(768, m['height'])}
        except Exception:
            sct = None
        reg = bbo_core.layout(1360, 768, 1.0)
        s = 1360 / bbo_core.BASE_W
        st = movement.stride_for(s)
        while not self.stop:
            t = time.perf_counter()
            if sct:
                np.asarray(sct.grab(box))[:, :, :3]
            f = np.roll(base, int(t * 30) % 64, 1)
            is_tab_screen(f, 1.0)
            read_scoreboard(bbo_core.crop(f, reg['scoreboard']))
            bbo_core.color_mask(bbo_core.crop(f, reg['lights']))
            bbo_core.find_rings(bbo_core.crop(f, reg['marker']), s)
            movement.rings_in(f, st)
            charge.read(f, 1.0, st)
            bbo_core.find_xmarks(bbo_core.crop(f, reg['zone']), s, st)
            d = time.perf_counter() - t
            self.ms.append(d * 1000)
            time.sleep(max(0.0, 1 / self.fps - d))

    def end(self):
        self.stop = True
        self.t.join(2)


def measure(n):
    out, rng = [], np.random.default_rng(2)
    for k in range(n):
        time.sleep(0.008 + 0.02 * rng.random())
        ms, ok = send(0x87, k % 2)
        if ok:
            out.append(ms)
    out.sort()
    if not out:
        return None
    return {'n': len(out), 'median': round(statistics.median(out), 2), 'p95': round(out[int(.95 * (len(out) - 1))], 2),
            'p99': round(out[int(.99 * (len(out) - 1))], 2), 'max': round(out[-1], 2), 'over8ms_pct': round(sum(x > 8 for x in out) * 100 / len(out), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=400)
    ap.add_argument('--busy', type=int, default=0)
    a = ap.parse_args()
    import subprocess
    sp = [subprocess.Popen([sys.executable, '-c', 'import ctypes\nctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x20)\nwhile 1: pass'])
          for _ in range(a.busy)]
    bbo_core.lower_priority()
    sender = threading.current_thread()          # 送鍵的這條要快（模擬鍵盤），不能跟著慢
    bbo_core.boost_thread(sender, 15)
    print(f'CPU {os.cpu_count()} 核、模擬遊戲 {a.busy} 個')
    res = {}

    def step(name, hook, load):
        hk = bbo_core.Hotkeys(hook=hook) if hook is not None else None
        ld = Load() if load else None
        time.sleep(1.5)
        r = measure(a.n)
        if hk is not None and r:
            r['hook_got'] = hk.stats.get('other', 0) + hk.stats.get('game', 0)
        if ld:
            ld.end()
            if r:
                r['loop_ms'] = round(statistics.median(ld.ms), 1) if ld.ms else None
        if hk is not None:
            hk.close()
        res[name] = r
        print(f'{name:24s} {r}')
        time.sleep(0.5)
    step('沒有勾子', None, False)
    step('沒有勾子＋辨識', None, True)
    step('勾子＋閒著', True, False)
    step('勾子＋辨識（2.0.69）', True, True)
    step('輪詢＋辨識（2.0.70）', False, True)
    for q in sp:
        q.kill()
    print(json.dumps(res, ensure_ascii=False))
    return res


if __name__ == '__main__':
    main()
