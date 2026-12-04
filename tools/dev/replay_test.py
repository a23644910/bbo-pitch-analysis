"""開發用：用舊版收集器存的 mark/ 截圖重播一場，跑完整個主迴圈（不用開遊戲）。
用法：REPLAY_DIR=舊的一場資料夾 LIMIT=40 python tools/dev/replay_test.py"""
import sys, os, csv, json, bisect, types, cv2, numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'engine'))
import bbo_collector as bc

D = os.environ.get('REPLAY_DIR', '/home/claude/bbo_v2/data/bbo_20261203_084804')
ev = list(csv.DictReader(open(f'{D}/events.csv', encoding='utf-8-sig')))
marks = [(float(r['unix_time']), int(r['idx'])) for r in ev if r['type'] == 'mark']
counts = [(float(r['unix_time']), int(r['idx'])) for r in ev if r['type'] == 'count']
ct = [t for t, _ in counts]
LIMIT = int(os.environ.get('LIMIT', '0')) or len(marks)
marks = marks[:LIMIT]

class Clock:
    def __init__(self): self.t = 1_800_000_000.0
    def time(self): return self.t
    def perf_counter(self): return self.t
    def sleep(self, d): self.t += max(d, 0.0)
clk = Clock()
bc.time = types.SimpleNamespace(time=clk.time, perf_counter=clk.perf_counter, sleep=clk.sleep)

ZX, ZY = 411, 370  # 好球帶區域在 1360x768 的左上
SBX = 999
cache = {}
def img(p):
    if p not in cache: cache[p] = cv2.imread(p)
    return cache[p]

class Replay:
    name = 'replay'; title = 'replay'; rect = (0, 0, 1360, 768); hwnd = 1
    SEG = 4.0
    def __init__(self): self.t0 = clk.t
    def grab(self):
        s = clk.t - self.t0
        k = int(s // self.SEG)
        if k >= len(marks):
            self.hwnd = None
            return None
        tr, mi = marks[k]
        j = bisect.bisect_right(ct, tr) - 1
        ci = counts[max(j, 0)][1]
        f = img(f'{D}/count/c{ci:04d}_full.jpg').copy()
        sb = img(f'{D}/count/c{ci:04d}_sb.png'); f[0:sb.shape[0], SBX:SBX + sb.shape[1]] = sb
        pl = img(f'{D}/count/c{ci:04d}_players.png'); f[644:644 + pl.shape[0], 985:985 + pl.shape[1]] = pl
        f[ZY:768, ZX:ZX + 524] = 0
        d = s - k * self.SEG
        z = None
        if d < 0.3: z = f'{D}/mark/m{mi:04d}_z+0.jpg'
        elif d < 0.8: z = f'{D}/mark/m{mi:04d}_z+3.jpg'
        elif d < 2.0: z = f'{D}/mark/m{mi:04d}_z+8.jpg'
        if z and os.path.exists(z):
            zz = img(z); hh = min(zz.shape[0], 768 - ZY); f[ZY:ZY + hh, ZX:ZX + zz.shape[1]] = zz[:hh]
        return f
    def is_foreground(self): return True
    def close(self): pass

args = types.SimpleNamespace(fps=10, max_mb=300, minutes=0, min_gap=0.8, periodic=0, lite=False,
                             out=os.environ.get('REPLAY_OUT', '/tmp/v2_replay'), no_zip=True, no_open=True,
                             db=os.environ.get('REPLAY_DB', '/tmp/v2_db'), port=8790, no_hud=False)
hk = types.SimpleNamespace(stop=False, manual=False)
out = bc.run(args, Replay(), hk)
print('OUT', out)
