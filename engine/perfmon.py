# -*- coding: utf-8 -*-
"""即時效能監看（v2.0.70；使用者 12/17：筆電玩起來會卡，分不出是網路、遊戲還是電腦；揮棒時有微微的 lag）

另外開一個小程式（跟收集器分開，互不拖累），收集器開它、收尾時關它。手機 HUD 的「效能」頁看結果。
- 幀數：PresentMon（Intel 官方工具，看 Windows 的紀錄，不碰遊戲）每一幀花幾 ms → 現在的幀數、1% low、卡頓、按鍵到畫面的延遲。
- 網路：每 0.5 秒 ping 路由器、外網；遊戲伺服器看 Windows 的 TCP 統計（不多送封包）→ 分得出壞在 Wi‑Fi、外線還是伺服器。
- 每一球：揮棒前後最慢的一幀、那時候的網路，跟球種一起記（perf_swings.csv）→ 「AP卡特球是不是比較卡」有數字。
- 分析程式自己：比「截圖、處理那一瞬間」和「沒在忙」遊戲最慢的一幀 → 真的拖慢遊戲就叫收集器自己慢下來（yield）。
- 資源讓路：perf_guard.py。

跟收集器用 stdin／stdout 一行一個 JSON。平台無關的計算都在 Monitor（測試用假時間）；Windows 的東西在 perf_win.py。
"""
import argparse
import bisect
import collections
import csv
import hashlib
import heapq
import json
import math
import os
import queue
import statistics
import subprocess
import sys
import threading
import time
import urllib.request

import perf_win as W
from perf_guard import Guard, family

HERE = os.path.dirname(os.path.abspath(__file__))
GAME_EXE = 'AceClient.exe'
SPAN = 60.0                 # 手機上看最近幾秒
HITCH_X, HITCH_MIN = 2.0, 20.0        # 卡頓：比平常慢一倍以上、而且超過 20 ms（60 Hz 螢幕就少一格）
SWING_FROM, SWING_TO = -0.40, 0.20    # 按揮棒鍵前後這段時間算「揮棒那一下」
FLIGHT_FROM, FLIGHT_TO = -0.3, 0.7    # ◎ 出現前後：球在飛
NET_SPAN = 20.0
PING_EVERY, TCP_EVERY, RES_EVERY, GUARD_EVERY, WIFI_EVERY = 0.5, 0.5, 3.0, 15.0, 10.0
CAP_MIN = 1500              # 分析程式的影響：比過這麼多次才下結論（v2.0.73：300 → 1500；12/17 筆電開場 35 秒就判定拖慢、
                            # 整場降成每秒 5 次，最後量的卻是 9.5 vs 9.0 ms 看不出影響）
CAP_Z = 3.0                 # 而且差要夠明顯（平均差÷標準誤；v2.0.73 平均多幾 ms 那條也要看）
EP_GAP, EP_MIN = 20.0, 5.0  # 網路不穩的時段：隔不到 20 秒連成一段、至少 5 秒才列（v2.0.73）
EP_BUSY = 3.0               # 這台下載／上傳超過幾 Mbps 算「這台在傳東西」
UP_WARN = 3.0               # 比賽中這台上傳超過幾 Mbps 就提醒
CAP_SKIP = 120.0            # v2.0.73：每場開頭這麼多秒不拿來判斷拖慢（載入卡 2～3 秒、前幾球也常卡；12/17 開場 42 秒就判成拖慢）
CAP_GAP = 60.0              # 這麼久沒在比賽＝新的一場（大廳、選單）
PHASES = (('pre', -2.5, -0.3), ('flight', FLIGHT_FROM, FLIGHT_TO), ('after', FLIGHT_TO, 4.0))   # v2.0.73：離記球（◎）幾秒：出手前、球在飛、結果
PHASE_NAMES = {'pre': '出手前 2 秒', 'flight': '球在飛', 'after': '結果出來', 'between': '兩球之間'}
INET = ('8.8.8.8', '1.1.1.1')

# PresentMon 2.6.0（GameTechDev/PresentMon 的 GitHub 官方發佈、MIT 授權）：手機按「安裝」才下載，檔案指紋不一樣就不用
PM_URL = 'https://github.com/GameTechDev/PresentMon/releases/download/v2.6.0/PresentMon-2.6.0-x64.exe'
PM_SHA256 = 'b2a706bc6ad475749e3b7e3409263aa1e6906d45bdcf993f6dbc0f660188f1af'
PM_NAME = 'PresentMon-2.6.0-x64.exe'

CAUSES = {'gpu': '顯示卡來不及畫', 'hot': '過熱降頻', 'bg': '背景程式搶 CPU', 'cpu': 'CPU 滿載', 'net': '跟網路跳高同時',
          'game': '遊戲自己停了一下', 'tab': '開 TAB（遊戲換畫面）', 'scene': '好壞球後換畫面（遊戲自己）'}
# v2.0.75（12/18 筆電）：遊戲自己換畫面那一下會停一下，不影響揮棒 → 標出來、手機不亮紅、不算「幀數不太穩」
#   開 TAB：收集器第一次看到 TAB 畫面前 0.35 秒（畫面出現到收集器看到最多一圈 0.1 秒，再留一點）～後 0.8 秒（卡片淡入）；
#     卡頓的那一幀只要有一段碰到這個範圍就算（停很久的那一幀開始得早、結束在 TAB 畫好的時候）；
#     1,135 次有 9% 在打開那一下卡（隨便一段 0.2 秒約 3%），卡頓開始在收集器看到之前 → 是遊戲，不是收集器讀卡片
#   好壞球後：◎ 後 0.9～2.3 秒（字卡之後換回下一球；好壞球 7 成有，有沒有按 TAB 都一樣；被打出去的球之後幾乎沒有）
SCENE = ('tab', 'scene')
MARK_WIN = {'tab': (-0.35, 0.8), 'ring': (0.9, 2.3)}
GAP_MS = 3000.0             # v2.0.75：一幀 3 秒以上＝遊戲沒在畫（切到背景、最小化、載入），不算卡頓（12/18 一次 30.5 秒）
DACK_LO, DACK_HI = 30.0, 52.0   # v2.0.75：遊戲連線來回時間剛好比平常多 40 ms 左右（12/18 筆電 26 → 66～68 ms 擠在一起）
                                #   ＝伺服器等 40 ms 才回「收到」（TCP 延遲確認），不是網路塞住 → 不算跳高
DACK_RUN = 6                    # 連續這麼多次都多 40 ms 左右 → 是真的變慢了（伺服器那段），照算
# v2.0.89（工作單 #18）：手機只有「球在飛」（◎ 前 0.3～後 0.7 秒）或「你按揮棒鍵前 0.4～後 0.2 秒」卡住才亮紅；換局、換打者、兩球之間的照記、不亮
RED_HOLD = 6.0                  # 紅色亮幾秒（從卡的那一下、或知道那時候有球／有揮棒算起，看哪個晚）
LOW_FPS, LOW_SEC = 50.0, 20.0   # 比賽中最近 10 秒的中位數一直低於 50 幀、連續 20 秒＝整體幀數真的低 → 亮黃（8 場最近 10 秒低於 60 幀的只有 2 格，都不連續）


def _r(x, n=1):
    return None if x is None else round(x, n)


def pctl(s, q):
    """排好的 list 的百分位"""
    return s[min(len(s) - 1, int(round(q * (len(s) - 1))))] if s else None


def low1(ms):
    """1% low：最慢 1% 的幀平均起來換成每秒幾幀"""
    if not ms:
        return None
    w = heapq.nlargest(max(1, len(ms) // 100), ms)
    return 1000.0 / (sum(w) / len(w))


# ---------------------------------------------------------------- PresentMon 的一行 → 一幀
class PmParser:
    """照欄位名稱讀（1.x、2.x 各版欄位不一樣）。feed(一行) → (開始, 結束, ms, gpu ms, cpu ms, 按鍵到畫面 ms, 哪個畫面)，時間＝perf_counter 的秒"""
    TIME = (('timeinqpc', 'end'), ('qpctime', 'end'), ('cpustartqpc', 'start'))
    MS = {'end': ('msbetweenpresents', 'frametime', 'msbetweenappstart'), 'start': ('frametime', 'msbetweenappstart', 'msbetweenpresents')}
    OPT = {'gpu': ('msgpubusy', 'gpubusy', 'msgpuactive'), 'cpu': ('mscpubusy', 'cpubusy'),
           'inp': ('msallinputtophotonlatency', 'allinputtophotonlatency', 'mssinceinput'), 'chain': ('swapchainaddress',),
           'mode': ('presentmode',)}

    def __init__(self, freq):
        self.freq, self.cols, self.mode = freq, None, None

    def _header(self, parts):
        names = [p.strip().lower() for p in parts]
        if 'application' not in names:
            return False
        for t, kind in self.TIME:
            ms = next((c for c in self.MS[kind] if c in names), None)
            if t in names and ms:
                self.cols = {'t': names.index(t), 'kind': kind, 'ms': names.index(ms)}
                for k, cands in self.OPT.items():
                    c = next((c for c in cands if c in names), None)
                    self.cols[k] = names.index(c) if c else None
                return True
        return False

    def feed(self, line):
        parts = line.rstrip('\r\n').split(',')
        if self.cols is None:
            self._header(parts)
            return None
        c = self.cols

        def num(k):
            i = c.get(k)
            try:
                return float(parts[i]) if i is not None else None
            except (ValueError, IndexError):
                return None
        t, ms = num('t'), num('ms')
        if t is None or ms is None or ms <= 0 or ms > 60000:
            return None
        t /= self.freq
        a, b = (t - ms / 1000, t) if c['kind'] == 'end' else (t, t + ms / 1000)
        if c.get('mode') is not None and len(parts) > c['mode']:
            self.mode = parts[c['mode']]
        return a, b, ms, num('gpu'), num('cpu'), num('inp'), parts[c['chain']] if c.get('chain') is not None else ''


# ---------------------------------------------------------------- 網路一條線的紀錄
class Series:
    def __init__(self, keep=SPAN + 10):
        self.d, self.keep = collections.deque(), keep
        self.n = self.lost = self.spikes = 0          # 整場
        self.hist = collections.Counter()
        self.all, self._base = collections.Counter(), (0, None)     # 開機到現在每一次：平常的來回時間從這裡算

    def base(self):
        """平常的來回時間：開到現在較快的那四分之一（不用最近 20 秒的中位數——一直不穩的時候中位數自己也變大，就看不出跳高）"""
        n = sum(self.all.values())
        if not n:
            return None
        if self._base[1] is None or n >= self._base[0] + 10:
            c = 0
            for v in sorted(self.all):
                c += self.all[v]
                if c * 4 >= n:
                    self._base = (n, v + 0.5)
                    break
        return self._base[1]

    def reset(self):
        self.d.clear()
        self.all, self._base = collections.Counter(), (0, None)

    def add(self, t, rtt, match=False):
        self.d.append((t, rtt))
        if rtt is not None:
            self.all[int(rtt)] += 1
        while self.d and self.d[0][0] < t - self.keep:
            self.d.popleft()
        if match:
            self.n += 1
            if rtt is None:
                self.lost += 1
            else:
                self.hist[int(rtt)] += 1
                self.spikes += is_spike(rtt, self.base())

    def med(self, now, span=SPAN):
        v = [r for t, r in self.d if r is not None and t >= now - span]
        return statistics.median(v) if v else None

    def stats(self, now, span=NET_SPAN):
        v = [(t, r) for t, r in self.d if t >= now - span]
        if not v:
            return None
        ok = sorted(r for _, r in v if r is not None)
        seq = [r for _, r in v if r is not None]
        lost = len(v) - len(ok)
        if not ok:
            return {'n': len(v), 'loss': 100.0, 'lost': lost, 'med': None, 'p95': None, 'jit': None, 'spikes': 0, 'last': None}
        m = statistics.median(ok)
        jit = sum(abs(b - a) for a, b in zip(seq, seq[1:])) / max(1, len(seq) - 1)
        return {'n': len(v), 'loss': round(lost * 100 / len(v), 1), 'lost': lost, 'med': round(m, 1), 'p95': round(pctl(ok, .95), 1),
                'jit': round(jit, 1), 'spikes': sum(is_spike(r, self.base()) for r in ok), 'last': _r(v[-1][1])}

    def whole(self):
        """整場：中位數、掉幾 %、跳高幾次"""
        k = sum(self.hist.values())
        if not self.n:
            return None
        c, med = 0, None
        for v in sorted(self.hist):
            c += self.hist[v]
            if c * 2 >= k:
                med = v
                break
        return {'n': self.n, 'med': med, 'loss': round(self.lost * 100 / self.n, 2), 'lost': self.lost, 'spikes': self.spikes}

    def seconds(self, now, n=60):
        """最近 n 秒，每秒一格：最差的來回時間；掉包 -1；沒資料 None"""
        out = [None] * n
        for t, r in self.d:
            i = n - 1 - int(now - t)
            if 0 <= i < n and t <= now:
                if r is None:
                    out[i] = -1
                elif out[i] != -1:
                    out[i] = max(out[i] or 0, round(r, 1))
        return out


def is_spike(r, med):
    """比平常慢一倍以上、而且多 25 ms 以上"""
    return r >= max(med * 2, med + 25)


def bad_net(s):
    """這 20 秒算不算不穩：掉 2 個以上而且 ≥5%、跳高 3 次以上"""
    return bool(s) and ((s['lost'] >= 2 and s['loss'] >= 5) or s['spikes'] >= 3)


# ---------------------------------------------------------------- 全部的計算（不碰系統，時間由外面給）
class Monitor:
    def __init__(self, hz=None):
        self.hz = hz
        self.fr, self.fe = [], []          # 每一幀、每一幀的結束時間（排好的）
        self.chain = None
        self.med = None                    # 最近 10 秒的中位數 ms
        self.hits = collections.deque(maxlen=400)      # (時間, ms, 原因)
        self.hit_n, self.hit_by, self.hit_max = 0, collections.Counter(), 0.0
        self.hist = collections.Counter()  # 比賽中每一幀（0.1 ms 一格）
        self.net = {'gw': Series(), 'inet': Series(), 'game': Series()}
        self.game_ip = None
        self.game_kind, self.retr, self.retr_win = None, 0, collections.deque()
        self.iface, self.speed = {}, None
        self.res, self.best_perf = {}, None
        self.res_sum = collections.defaultdict(list)
        self.in_match, self.match_sec, self.game_on, self.flying = False, 0.0, False, False
        self.loops = collections.deque()
        self.cap = self._cap0()            # 現在拿來判斷的這一段（v2.0.73：每比滿 CAP_MIN 次判斷一次、再重算下一段）
        self.cap_all = self._cap0()        # 整場（摘要用）
        self.match_t0, self.last_loop_t = None, None
        self.yield_log = []                # v2.0.73：[(unix 時間, True 慢下來／False 改回來, 那時候比的數字)]
        self.hit_log = []                  # v2.0.73：每一次卡頓 (開始時間 perf, ms, 原因)
        self.game_net = {}                 # v2.0.73：遊戲連線在哪個程式：{'names', 'tcp', 'udp', 'proc'}
        self.pend, self.swings, self.pitches = [], [], []
        self.off = 0.0                     # unix 時間 − perf_counter
        self.last_tick = None
        self.rows, self.row_t = [], None
        self.fstate = 'wait'               # 幀數量到了沒：run／wait／need_pm／no_admin／error
        self.fmsg = ''
        self.guard = {'on': False, 'n': 0, 'names': []}
        self.task = None                   # 手機按的：安裝中／測速中的那句話
        self.yielded = False
        self.nv = collections.Counter()    # 比賽中網路不穩幾秒、壞在哪
        self.episodes = []                 # 比賽中網路不穩的時段（v2.0.73）：[開始, 結束, 壞在哪, 外網最高 ms, 這台下載最多, 上傳最多]
        self.warn_seen = collections.Counter()
        self.marks = collections.deque(maxlen=400)   # v2.0.75：收集器說的「遊戲換畫面」時間點 (perf 時間, 'tab'／'ring')
        self.fg = True                     # v2.0.75：遊戲在不在前面（收集器每 0.5 秒說一次）
        self.gaps, self.gap_max = 0, 0.0   # v2.0.75：3 秒以上沒畫面幾次、最長幾 ms（不算卡頓）
        self.dack, self.dack_run = 0, 0    # v2.0.75：遊戲連線剛好多 40 ms（延遲確認）幾次，不算跳高；連續幾次了
        self.balls = []                    # v2.0.89：球在飛、你揮棒前後的時間 (從, 到, 什麼時候知道的)，只留最近一分多鐘
        self.slow_sec = 0.0                # v2.0.89：整體幀數已經連續低幾秒

    # ---- 進來的資料
    def on_frame(self, f):
        if self.chain is not None and f[6] != self.chain:
            return                          # 同一個程式的別的視窗（聊天、廣告）
        if self.fe and f[1] < self.fe[-1]:
            return
        self.fr.append(f)
        self.fe.append(f[1])
        if self.in_match and f[2] >= GAP_MS:
            self.gaps += 1                  # v2.0.75：遊戲沒在畫（切到背景、最小化、載入）→ 不算卡頓、不算 1% low
            self.gap_max = max(self.gap_max, f[2])
        elif self.in_match and self.fg:
            self.hist[min(50000, int(f[2] * 10))] += 1
            thr = self.threshold()
            if thr and f[2] >= thr:
                c = self.cause(f)
                self.hits.append([f[1], f[2], c])
                if len(self.hit_log) < 50000:
                    self.hit_log.append([f[0], f[2], c])         # 從這一幀開始畫面停住（v2.0.75：list，換畫面的標記晚到時改原因）
                self.hit_n += 1
                self.hit_by[c] += 1
                self.hit_max = max(self.hit_max, f[2])

    def threshold(self):
        return None if self.med is None else max(HITCH_X * self.med, HITCH_MIN)

    def cause(self, f):
        r = self.res
        if f[3] is not None and f[3] >= 0.7 * f[2]:
            return 'gpu'
        if r.get('ghot') or (self.best_perf and r.get('perf') and r['perf'] < 0.7 * self.best_perf):
            return 'hot'
        if sum(c for _, c, _ in r.get('others', ())) >= 20:
            return 'bg'
        if (r.get('cpu') or 0) >= 92:
            return 'cpu'
        if self.net_event(f[0] - 0.7, f[1] + 0.3):
            return 'net'
        return self.scene_of(f[0], f[1]) or 'game'

    def scene_of(self, a, b=None):
        """v2.0.75：從 a 到 b（perf；一幀的開始、結束）有沒有碰到遊戲換畫面那一段 → 'tab'／'scene'／None"""
        b = a if b is None else b
        for m, w in reversed(self.marks):
            if m < a - 3:
                break
            lo, hi = MARK_WIN[w]
            if a <= m + hi and b >= m + lo:
                return 'tab' if w == 'tab' else 'scene'
        return None

    def on_mark(self, m):
        """v2.0.75：收集器看到 TAB 畫面（'tab'）、◎（'ring'）→ 記下來，之後那段的卡頓算遊戲換畫面。
        開 TAB 的卡頓開始在收集器看到之前 → 這時候已經記成「遊戲自己停了一下」的，碰到範圍就改過來（原因的次數一起改）"""
        if m.get('t') is None or m.get('w') not in ('tab', 'ring'):
            return
        w = 'tab' if m['w'] == 'tab' else 'ring'
        t = m['t'] - self.off
        self.marks.append((t, w))
        if w == 'ring':
            self.balls.append((t + FLIGHT_FROM, t + FLIGHT_TO, t))
        lo, hi = t + MARK_WIN[w][0], t + MARK_WIN[w][1]
        k = 'tab' if w == 'tab' else 'scene'
        for h in reversed(self.hits):                  # [結束, ms, 原因]（最近 400 次；原因的次數照這個改）
            if h[0] < lo - 1:
                break
            if h[2] == 'game' and h[0] - h[1] / 1000 <= hi and h[0] >= lo:
                h[2] = k
                self.hit_by['game'] -= 1
                self.hit_by[k] += 1
        for h in reversed(self.hit_log):               # [開始, ms, 原因]（perf_hitches.csv、卡頓時段）
            if h[0] + h[1] / 1000 < lo - 1:
                break
            if h[2] == 'game' and h[0] <= hi and h[0] + h[1] / 1000 >= lo:
                h[2] = k

    def at_ball(self, h):
        """v2.0.89：這次卡頓有沒有碰到球在飛、你揮棒前後 → 從什麼時候起知道的（紅色從這時候亮）／None＝沒影響到球。
        每次要用才看，不記在卡頓上：◎ 的標記比那一幀晚到（收集器一圈 0.1～0.2 秒）、你按的鍵要等那一球記完（◎ 後 2.6 秒）才知道。
        開 TAB 是你自己按的 → 照舊不算；「好壞球後換畫面」是照時間猜的，碰到揮棒就照揮棒算"""
        if h[2] == 'tab':
            return None
        a, b = h[0] - h[1] / 1000, h[0]
        seen = [s for x, y, s in self.balls if a < y and b > x]
        return max(b, min(seen)) if seen else None

    def when(self, h):
        """v2.0.89：沒影響到球的卡頓是在什麼時候（手機上的字）"""
        if h[2] in SCENE:
            return CAUSES[h[2]].split('（')[0] + '時'
        a, after = h[0] - h[1] / 1000, False
        for t, w in reversed(self.marks):
            if t < a - PHASES[-1][2]:
                break
            if w == 'ring':
                if PHASES[0][1] <= a - t < 0:
                    return '出手前'
                after = after or a >= t
        return '結果出來時' if after else '兩球之間'

    def net_event(self, a, b):
        """這段時間網路有沒有掉包、跳高 → 'gw'／'inet'／'game'／None"""
        for k in ('game', 'inet', 'gw'):
            s = self.net[k]
            m = s.base()
            if m is None:
                continue
            if any(a <= t <= b and (r is None or is_spike(r, m)) for t, r in s.d):
                return k
        return None

    def on_ping(self, which, t, rtt):
        self.net[which].add(t, rtt, self.in_match)

    def on_tcp(self, t, row, udp=0):
        if row is None:
            self.game_kind = 'udp' if udp else None
            return
        self.game_kind = 'tcp'
        if row.get('proc'):
            self.game_net['proc'] = row['proc']
        if row.get('ip') != self.game_ip:       # 換伺服器：平常多快要重新算
            self.game_ip = row.get('ip')
            self.net['game'].reset()
        if row.get('retr'):
            self.retr_win.append((t, row['retr']))
            if self.in_match:
                self.retr += row['retr']
        if row.get('fresh') and row.get('rtt') is not None:
            b = self.net['game'].base()
            if b is not None and DACK_LO <= row['rtt'] - b <= DACK_HI:
                self.dack_run += 1
                if self.dack_run <= DACK_RUN:
                    if self.in_match:
                        self.dack += 1      # v2.0.75：伺服器晚 40 ms 回「收到」，不是網路慢 → 不算（連續很多次才算真的變慢）
                    return
            else:
                self.dack_run = 0
            self.net['game'].add(t, row['rtt'], self.in_match)

    def on_res(self, r):
        self.res = r
        if r.get('perf'):
            self.best_perf = max(self.best_perf or 0, r['perf'])
        if self.in_match:
            for k in ('cpu', 'game', 'ours', 'dc', 'ghz', 'gpu', 'gt', 'mem'):
                if r.get(k) is not None:
                    self.res_sum[k].append(r[k])

    def on_state(self, m):
        self.in_match = bool(m.get('in'))
        self.flying = bool(m.get('fly'))
        self.fg = m.get('fg') is not False
        if m.get('ut') is not None and m.get('pc') is not None:
            self.off = m['ut'] - m['pc']

    @staticmethod
    def _cap0():
        return {k: [0, 0.0, 0.0, 0, 0, 0.0] for k in ('grab', 'proc')}    # 次數, 忙的時候最慢一幀合計, 沒在忙的, 忙的時候慢的次數, 沒在忙的, 兩邊差的平方合計

    def on_loop(self, t0, grab, busy, nxt):
        """收集器一圈：開始、抓圖幾秒、整圈幾秒、到下一圈開始幾秒"""
        if self.in_match:
            if self.last_loop_t is None or t0 - self.last_loop_t > CAP_GAP:
                self.match_t0 = t0                 # 新的一場：開頭 CAP_SKIP 秒不拿來判斷
            self.last_loop_t = t0
            self.loops.append((t0, grab, busy, nxt))

    def on_pitch(self, m):
        m['p0'] = m['t0'] - self.off
        self.pend.append(m)
        seen = self.last_tick if self.last_tick is not None else m['p0']
        self.balls.append((m['p0'] + FLIGHT_FROM, m['p0'] + FLIGHT_TO, seen))        # v2.0.89：漏了 ◎、⊗ 補開的球沒有標記
        if m.get('kt') is not None:                                                  # 有按鍵時間的（你打擊）；沒有的都在球在飛那段裡
            self.balls.append((m['p0'] + m['kt'] + SWING_FROM, m['p0'] + m['kt'] + SWING_TO, seen))

    # ---- 一段時間裡的幀
    def between(self, a, b):
        i = bisect.bisect_left(self.fe, a)
        out = []
        while i < len(self.fr) and self.fr[i][0] < b:
            out.append(self.fr[i])
            i += 1
        return out

    def worst(self, a, b):
        w = 0.0
        i = bisect.bisect_left(self.fe, a)
        while i < len(self.fr) and self.fr[i][0] < b:
            w = max(w, self.fr[i][2])
            i += 1
        return w or None

    def _capture_effect(self, now):
        """分析程式忙的那一瞬間 vs 同一圈裡沒在忙、一樣長的一段：遊戲最慢的一幀。
        兩邊拿一樣長的時間比——不然慢的幀本來就比較容易剛好碰到（長的東西占的時間多）"""
        while self.loops and self.loops[0][0] < now - 3:
            t0, grab, busy, nxt = self.loops.popleft()
            if self.match_t0 is not None and t0 < self.match_t0 + CAP_SKIP:
                continue                            # v2.0.73：每場開頭不算
            for k, a, n in (('grab', t0, grab), ('proc', t0 + grab, busy - grab)):
                idle = nxt - busy
                if n < 0.002 or idle < n + 0.004:
                    continue
                c0 = t0 + busy + (idle - n) / 2
                w, c = self.worst(a, a + n), self.worst(c0, c0 + n)
                if w is None or c is None or not self.med:
                    continue
                late = max(self.med * 1.5, self.med + 4)
                top = max(self.med * 3, self.med + 20)      # v2.0.73：先封頂，一次載入卡頓（2.8 秒）不能左右平均
                w, c = min(w, top), min(c, top)
                for x in (self.cap[k], self.cap_all[k]):
                    x[0] += 1
                    x[1] += w
                    x[2] += c
                    x[3] += w >= late
                    x[4] += c >= late
                    x[5] += (w - c) ** 2

    def capture(self, whole=False):
        """→ {'n', 'busy' 忙的時候最慢一幀平均, 'idle', 'late', 'late0'（%）, 'hurt'（None＝還不夠次數）, 'what'}
        whole：整場（摘要）；不然是現在拿來判斷的這一段"""
        best = None
        for k, (n, a, b, la, lb, ss) in (self.cap_all if whole else self.cap).items():
            if not n:
                continue
            hurt = None
            if n >= CAP_MIN:
                pa, pb = la / n, lb / n
                se = math.sqrt(max((pa * (1 - pa) + pb * (1 - pb)) / n, 1e-9))
                d = (a - b) / n                                       # 忙的時候最慢一幀平均多幾 ms（同一圈兩段比）
                se_d = math.sqrt(max(ss / n - d * d, 1e-9) / n)
                hurt = (pa - pb >= 0.03 and (pa - pb) / se >= CAP_Z) or (d >= max(1.0, 0.15 * (self.med or 5)) and d / se_d >= CAP_Z)
            d = {'what': k, 'n': n, 'busy': round(a / n, 1), 'idle': round(b / n, 1), 'late': round(la * 100 / n, 1),
                 'late0': round(lb * 100 / n, 1), 'hurt': hurt}
            if best is None or (bool(d['hurt']), d['busy'] - d['idle']) > (bool(best['hurt']), best['busy'] - best['idle']):
                best = d
        return best

    def _eval_pitch(self, m):
        t0 = m['p0']
        sw = m.get('kt') is not None or m.get('swing') == 1
        ts = t0 + (m['kt'] if m.get('kt') is not None else 0.3)
        fl = self.between(t0 + FLIGHT_FROM, t0 + FLIGHT_TO)
        thr = self.threshold()
        out = {'idx': m.get('idx'), 't': round(m['t0'], 3), 'k': m.get('name') or '', 'sp': m.get('sp') or '', 'side': m.get('side') or '',
               'res': m.get('res') or '', 'swing': int(sw), 'key': int(m.get('kt') is not None), 'kt': m.get('kt'),
               'fl_ms': _r(max((f[2] for f in fl), default=None)), 'fl_fps': _r(1000 * len(fl) / sum(f[2] for f in fl), 0) if fl else None,
               'pre_ms': _r(self.worst(t0 + PHASES[0][1], t0 + PHASES[0][2]))}
        a, b = (ts + SWING_FROM, ts + SWING_TO) if sw else (t0 + FLIGHT_FROM, t0 + FLIGHT_TO)
        fs = self.between(a, b)
        out['ms'] = _r(max((f[2] for f in fs), default=None))
        inp = [f[5] for f in self.between(ts - 0.01, ts + 0.15) if f[5]] if sw and m.get('kt') is not None else []
        out['inp'] = _r(inp[0]) if inp else None
        near = [r for t, r in self.net['game'].d if a - 0.5 <= t <= b + 0.3 and r is not None] or \
               [r for t, r in self.net['inet'].d if a - 0.5 <= t <= b + 0.3 and r is not None]
        out['rtt'] = _r(max(near)) if near else None
        hit = bool(thr and out['ms'] and out['ms'] >= thr)
        net = self.net_event(a - 0.3, b + 0.3)
        if net == 'gw' and not self.net_event_of('inet', a - 0.8, b + 0.8):
            net = None                      # 路由器懶得回 ping，外網沒事 → 不算
        out['bad'] = 'both' if hit and net else 'frame' if hit else 'net' if net else ''
        out['lv'] = None if out['ms'] is None and out['rtt'] is None else 2 if hit else 1 if net else 0
        return out

    def net_event_of(self, k, a, b):
        s = self.net[k]
        m = s.base()
        return m is not None and any(a <= t <= b and (r is None or is_spike(r, m)) for t, r in s.d)

    # ---- 每秒一次
    def tick(self, now):
        dt = min(2.0, now - self.last_tick) if self.last_tick is not None else 0.0
        self.last_tick = now
        if self.in_match:
            self.match_sec += dt
            nl, nk, _ = self.net_verdict(now)
            if nl:
                self.nv[nk] += dt
                self._episode(now, nk)
        if self.fr:
            i = bisect.bisect_left(self.fe, now - SPAN - 5)
            if i > 2000:
                del self.fr[:i], self.fe[:i]
            last10 = [f[2] for f in self.between(now - 10, now + 1)]
            if last10:
                self.med = statistics.median(last10)
            low = self.in_match and self.fg and last10 and 1000 / self.med < LOW_FPS     # v2.0.89：整體一直很低（不是卡一下）
            self.slow_sec = self.slow_sec + dt if low else 0.0
        self.balls = [x for x in self.balls if x[1] >= now - SPAN - 10]
        self._capture_effect(now)
        keep = []
        for m in self.pend:
            if now - m['p0'] < 1.8:
                keep.append(m)
                continue
            e = self._eval_pitch(m)
            self.pitches.append(e)
            if e['swing'] and e['side'] == 'opp':
                self.swings.append(e)
        self.pend = keep
        c = self.capture()
        if c and c['hurt'] is not None:
            # v2.0.73：每比滿 CAP_MIN 次判斷一次、再重算下一段：真的拖慢 → 叫收集器慢下來；之後有一段看不出影響 → 改回來
            if bool(c['hurt']) != self.yielded:
                self.yielded = bool(c['hurt'])
                self.yield_log.append((round(now + self.off, 1), self.yielded, {k: c[k] for k in ('what', 'n', 'busy', 'idle', 'late', 'late0')}))
            self.cap = self._cap0()
        if self.in_match and (self.row_t is None or now - self.row_t >= 10):
            self.row_t = now
            self.rows.append(self._row(now))
            self.warn_seen.update(w.split('：')[0].split('（')[0] for w in self.warnings(now))
        while self.retr_win and self.retr_win[0][0] < now - SPAN:
            self.retr_win.popleft()

    def frames_now(self, now):
        s1 = [f for f in self.between(now - 2.5, now + 1)]
        ms = [f[2] for f in self.between(now - SPAN, now + 1)]
        if not ms or not s1 or s1[-1][1] < now - 3:
            return None
        inp = [f[5] for f in self.between(now - SPAN, now + 1) if f[5]]
        h60 = [h for h in self.hits if h[0] >= now - SPAN]
        off = {h[0] for h in h60 if self.at_ball(h) is None}      # v2.0.89：沒影響到球的（換局、換打者、開 TAB、好壞球後…）
        n60 = len(h60) - len(off)
        fps, low = 1000 * len(s1) / sum(f[2] for f in s1), low1(ms)
        # 「幀數不太穩」：球在飛、揮棒前後一分鐘卡 3 次以上；或有卡而且去掉沒影響到球的之後 1% low 還是很低；或整體一直很低
        weak = self.slow_sec >= LOW_SEC or n60 >= 3
        if not weak and n60 and low < 0.4 * fps and low < 60:
            rest = low1([f[2] for f in self.between(now - SPAN, now + 1) if f[1] not in off and f[2] < GAP_MS])
            weak = bool(rest) and rest < 0.4 * fps and rest < 60
        return {'sc': len(off), 'fps': round(fps), 'low': round(low), 'med': round(self.med or 0, 1),
                'max5': round(max((f[2] for f in self.between(now - 5, now + 1)), default=0), 1), 'hit': n60, 'weak': int(weak),
                'inp': _r(statistics.median(inp)) if len(inp) >= 5 else None}

    def _episode(self, now, kind):
        """網路不穩的時段：隔不到 EP_GAP 秒的連成一段；記外網最高幾 ms、這台那時在下載／上傳多少（v2.0.73：
        12/17 筆電 4 段外網 150～340 ms、路由器 2 ms——要分得出是這台在傳東西、還是家裡別的裝置／外線）"""
        last = [r for t, r in self.net['inet'].d if t >= now - 2 and r is not None]
        hi = max(last, default=0)
        dn, up = self.iface.get('down') or 0, self.iface.get('up') or 0
        top = self.top_io()                     # v2.0.73：那時讀寫最多的別的程式（含硬碟，只當線索）
        e = self.episodes[-1] if self.episodes else None
        if e and now - e[1] <= EP_GAP:
            e[1], e[3], e[4], e[5] = now, max(e[3], hi), max(e[4], dn), max(e[5], up)
            if kind not in e[2]:
                e[2] += [kind]
        else:
            e = [now, now, [kind], hi, dn, up, collections.Counter()]
            self.episodes.append(e)
        if top:
            e[6][top[0]] += 1

    def top_io(self):
        """讀寫最多的別的程式 → (名稱, MB/s)；都不到 0.3 MB/s 就 None（讀寫含硬碟，只當線索）"""
        o = [x for x in self.res.get('others', ()) if len(x) > 2 and x[2] >= 3e5]
        if not o:
            return None
        n, _, b = max(o, key=lambda x: x[2])
        return n, b / 1e6

    def episodes_out(self):
        """→ [{'t' 開始（unix）, 'sec', 'kind', 'max_ms', 'down', 'up'}]（至少 EP_MIN 秒的）"""
        return [{'t': round(e[0] + self.off, 1), 'sec': round(e[1] - e[0] + 1), 'kind': '/'.join(e[2]), 'max_ms': _r(e[3]), 'down': _r(e[4]),
                 'up': _r(e[5]), 'io': [n for n, _ in e[6].most_common(2)]} for e in self.episodes if e[1] - e[0] + 1 >= EP_MIN]

    def _row(self, now):
        f = self.frames_now(now) or {}
        s = {k: v.stats(now, 10) or {} for k, v in self.net.items()}
        ms10 = [x[2] for x in self.between(now - 10, now + 1)]
        r = self.res
        return [round(now + self.off, 1), f.get('fps'), round(low1(ms10)) if ms10 else None, _r(max(ms10, default=None)),
                s['gw'].get('med'), s['inet'].get('med'), s['inet'].get('lost'), s['game'].get('med'), _r(r.get('cpu')), _r(r.get('game')),
                _r(r.get('ours')), _r(r.get('ghz'), 2), r.get('gpu'), r.get('gt'), _r(self.iface.get('down')), self.iface.get('sig'),
                _r(self.iface.get('up')), (lambda x: f'{x[0]} {x[1]:.1f}' if x else '')(self.top_io())]
    ROW = ['time', 'fps', 'low1_10s', 'worst_ms', 'router_ms', 'internet_ms', 'internet_lost', 'server_ms', 'cpu_pct', 'game_cpu_pct',
           'tool_cpu_pct', 'cpu_ghz', 'gpu_pct', 'gpu_temp', 'down_mbps', 'wifi_signal', 'up_mbps', 'busy_io_mbs']

    # ---- 判斷
    def net_verdict(self, now):
        """→ (等級 0～2, 壞在哪 wifi／isp／server／None, 一句話)"""
        g, i, s = (self.net[k].stats(now) for k in ('gw', 'inet', 'game'))
        wl = 'Wi‑Fi' if self.iface.get('wifi') else '網路線／路由器'
        gone = bool(g) and g['med'] is None       # 路由器完全不回 ping
        if i and not self.net['inet'].all:
            return 0, None, '外網不回 ping（被擋），只能看遊戲連線' if s else '外網不回 ping（被擋），量不到'
        if i and i['med'] is None and (not g or gone):
            return 2, 'wifi', f'連不到外網（{wl}）'
        if bad_net(i):
            if s and s['n'] >= 8 and not bad_net(s):
                return 0, None, '外網 ping 有跳，遊戲連線沒事'
            what = f"掉 {i['loss']:g}%" if i['lost'] >= 2 else f"跳高 {i['spikes']} 次"
            if gone or not g:
                return 2, 'wifi', f'網路不穩（{what}，路由器不回 ping，分不出 {wl} 還是外線）'
            if bad_net(g):
                return 2, 'wifi', f'{wl} 不穩（{what}）'
            return 2, 'isp', f'對外線路不穩（{what}，路由器正常）'
        r20 = sum(n for t, n in self.retr_win if t >= now - NET_SPAN)
        if bad_net(s) or r20 >= 4:
            return 2, 'server', '遊戲伺服器那段不穩' + (f'（重傳 {r20} 次）' if r20 else '') + '，你這邊正常'
        return 0, None, '網路正常' if i else '還沒量到網路'

    def verdict(self, now):
        f, (nl, nk, nt) = self.frames_now(now), self.net_verdict(now)
        # v2.0.89：球在飛、揮棒前後卡的才亮紅（v2.0.75 起開 TAB、好壞球後就不亮）；其他的只寫一句
        # 最多晚幾秒亮：球在飛的 1 秒左右（每秒算一次）；你按得早、按得晚，卡在那一段外面的，要等那一球記完 → 卡了之後 2～5 秒
        hit = [(h, self.at_ball(h)) for h in self.hits if h[0] >= now - RED_HOLD - 6]
        real = [h for h, t in hit if t is not None and t >= now - RED_HOLD]
        if real:
            h = max(real, key=lambda x: x[1])
            t = f'剛剛卡了 {h[1]:.0f} ms'
            return {'lv': 2, 'k': 'frame', 't': t, 's': CAUSES[h[2]] + ('｜' + nt if nl else '')}
        sc = max((h for h, t in hit if t is None and h[0] >= now - 6), key=lambda x: x[1], default=None)
        note = f"剛剛{self.when(sc)}停了 {sc[1]:.0f} ms" + ('（遊戲自己換畫面，正常）' if sc[2] in SCENE else '，沒影響到球') if sc else None
        if nl:
            return {'lv': nl, 'k': nk, 't': {'wifi': '網路不穩：你這邊', 'isp': '網路不穩：外線', 'server': '網路不穩：遊戲伺服器'}[nk], 's': nt}
        if not self.game_on:
            return {'lv': None, 'k': 'wait', 't': '等遊戲開起來', 's': nt}
        if f is None:
            return {'lv': None if self.fstate != 'run' else 0, 'k': 'ok', 't': '網路正常', 's': self.fmsg or '幀數還沒量到'}
        if self.slow_sec >= LOW_SEC:
            return {'lv': 1, 'k': 'low', 't': '幀數一直很低', 's': f"只有 {f['fps']} 幀，已經 {self.slow_sec:.0f} 秒"}
        if f['weak']:
            return {'lv': 1, 'k': 'low', 't': '幀數不太穩', 's': f"1% low 只有 {f['low']}，最近一分鐘球在飛、揮棒時卡 {f['hit']} 次"}
        return {'lv': 0, 'k': 'ok', 't': '順', 's': note or nt}

    def warnings(self, now):
        """可以自己處理的事，重要的在前"""
        r, i, f, out = self.res, self.iface, self.frames_now(now), []
        if r.get('ac') is False:
            out.append('沒插電：筆電會自動降速，插上變壓器')
        if r.get('dvr'):
            out.append('Xbox 背景錄製開著：一直用顯示卡，到 設定→遊戲→擷取 關掉')
        if i.get('wifi') and i.get('band') == '2.4G':
            out.append('Wi‑Fi 連在 2.4G：換 5G，或插網路線')
        elif i.get('wifi') and (i.get('sig') or 100) < 50:
            out.append(f"Wi‑Fi 訊號只有 {i['sig']}%：靠近路由器，或插網路線")
        if r.get('ghot') or (self.best_perf and r.get('perf') and r['perf'] < 0.7 * self.best_perf and (r.get('cpu') or 0) > 30):
            out.append('太熱在降頻：墊高散熱、把幀數鎖低一點')
        if f and self.hz and f['fps'] > self.hz * 1.4:
            out.append(f"幀數沒鎖（{f['fps']}，螢幕只有 {self.hz} Hz）：多的看不到，只會更熱")
        big = [(n, c) for n, c, _ in r.get('others', ()) if c >= 6]
        if big:
            out.append('背景程式在吃 CPU：' + '、'.join(f'{n} {c:.0f}%' for n, c in big[:2]) + '，建議關掉')
        if self.in_match and (i.get('down') or 0) >= 5:
            io = [n for n, _, b in r.get('others', ()) if b >= 3e5]
            out.append(f"背景在下載 {i['down']:.0f} Mbps" + (f"（可能是 {io[0]}）" if io else ''))
        if self.in_match and (i.get('up') or 0) >= UP_WARN:      # v2.0.73：上傳把線塞滿也會讓 ping 跳高（家裡上傳通常比較小）
            io = [n for n, _, b in r.get('others', ()) if b >= 3e5]
            out.append(f"背景在上傳 {i['up']:.0f} Mbps" + (f"（可能是 {io[0]}）" if io else ''))
        if r.get('free') is not None and r['free'] < 1.2:
            out.append(f"記憶體快滿（剩 {r['free']} GB）：關掉瀏覽器分頁")
        if self.in_match and f and r.get('gpu') is not None and r['gpu'] <= 3 and f['fps'] >= 30:
            out.append('遊戲可能跑在內建顯示：到 NVIDIA 控制面板把遊戲設成高效能處理器')
        return out

    def swing_stats(self, sw=None):
        sw = [s for s in (self.swings if sw is None else sw) if s['lv'] is not None]
        c = collections.Counter(s['bad'] or 'ok' for s in sw)
        return {'n': len(sw), 'ok': c['ok'], 'frame': c['frame'] + c['both'], 'net': c['net']}

    def snapshot(self, now):
        f = self.frames_now(now)
        ser = None
        sc = None
        if f:
            ser = [0.0] * 120                     # 最近 60 秒，每半秒最慢的一幀
            sc = [0] * 120                        # v2.0.75：那一格最慢的一幀是遊戲換畫面或沒畫面 → 手機畫灰色；v2.0.89：沒影響到球的都是
            h60 = {h[0]: self.at_ball(h) is not None for h in self.hits if h[0] >= now - 61}
            red, gray = set(), min(self.threshold() or GAP_MS, GAP_MS)
            for x in self.between(now - 60, now + 1):
                i = 119 - int((now - x[1]) * 2)
                if not 0 <= i < 120:
                    continue
                if h60.get(x[1]):
                    red.add(i)                    # 同一格裡還有更慢、沒影響到球的一幀 → 還是畫紅的
                if x[2] >= ser[i]:
                    ser[i] = round(x[2], 1)
                    sc[i] = int(h60.get(x[1]) is False or x[2] >= gray)       # 大廳、載入時的不在紀錄裡，也是灰的
            for i in red:
                sc[i] = 0
        marks = [[round(now - (s['t'] - self.off + (s['kt'] if s['kt'] is not None else .3)), 1), s['lv']] for s in self.swings[-30:]]
        net = {k: s.stats(now) for k, s in self.net.items()}
        return {'t': round(now + self.off, 1), 'in': self.in_match, 'on': self.game_on, 'v': self.verdict(now), 'f': f, 'fs': self.fstate,
                'fm': self.fmsg, 'thr': _r(self.threshold()), 'ser': ser, 'hz': self.hz, 'net': net, 'nk': self.net_verdict(now)[1],
                'kind': self.game_kind, 'retr': sum(n for _, n in self.retr_win), 'nser': {k: s.seconds(now) for k, s in self.net.items()},
                'if': {k: v for k, v in self.iface.items() if k in ('wifi', 'sig', 'band', 'rate', 'down', 'up')}, 'speed': self.speed,
                'res': dict({k: v for k, v in self.res.items() if k not in ('others',)},
                            others=[[n, round(c, 1)] for n, c, _ in self.res.get('others', ())[:3]]),
                'warn': self.warnings(now), 'g': self.guard, 'sw': dict(self.swing_stats(), last=[
                    {'k': s['k'], 'lv': s['lv'], 'bad': s['bad'], 'ms': s['ms'], 'rtt': s['rtt']} for s in self.swings[-14:]]),
                'marks': [m for m in marks if 0 <= m[0] <= 60], 'cap': self.capture(), 'yield': self.yielded, 'task': self.task, 'sc': sc}

    # ---- 整場
    def hit_phases(self):
        """v2.0.73：每一次卡頓在一球的哪個時候 → (每一次 [unix 時間, ms, 原因, 離 ◎ 幾秒, 時段], {時段: {'n', 'per_min'}})。
        一次卡頓同時在兩球的範圍裡（上一球結果、下一球出手前）時，球在飛 > 出手前 > 結果"""
        ts = sorted(p['t'] for p in self.pitches if p.get('t') is not None)
        rank = {'flight': 0, 'pre': 1, 'after': 2}
        rows, cnt = [], collections.Counter()
        for a, ms, c in self.hit_log:
            u = a + self.off
            i = bisect.bisect_left(ts, u - PHASES[-1][2])
            best = None
            while i < len(ts) and ts[i] <= u - PHASES[0][1] + 0.001:
                d = u - ts[i]
                for k, lo, hi in PHASES:
                    if lo <= d < hi and (best is None or rank[k] < rank[best[0]]):
                        best = (k, d)
                i += 1
            k, d = best if best else ('between', None)
            cnt[k] += 1
            rows.append([round(u, 3), round(ms, 1), c, _r(d, 2), k])
        if not ts or not self.hit_log:
            return rows, {}
        span = {k: len(ts) * (hi - lo) for k, lo, hi in PHASES}
        span['between'] = max(60.0, self.match_sec - sum(span.values()))
        return rows, {k: {'n': cnt[k], 'per_min': round(cnt[k] * 60 / max(span[k], 1.0), 1)} for k in ('pre', 'flight', 'after', 'between')}

    def whole_frames(self):
        n = sum(self.hist.values())
        if not n:
            return None
        tot = sum(k * v for k, v in self.hist.items()) / 10 + n * 0.05
        need, s, c = max(1, n // 100), 0.0, 0
        for k in sorted(self.hist, reverse=True):
            v = min(self.hist[k], need - c)
            s += (k / 10 + 0.05) * v
            c += v
            if c >= need:
                break
        by = self.hit_by
        return {'n': n, 'fps': round(1000 * n / tot), 'low': round(1000 * c / s), 'hit': self.hit_n, 'max': round(self.hit_max),
                'by': dict(by), 'min': round(self.match_sec / 60, 1), 'scene': sum(by[k] for k in SCENE),
                'gaps': self.gaps, 'gap_max': round(self.gap_max)}


    def by_type(self):
        """對手投的每個球種：幾次揮棒、卡幾次、最慢一幀的中位數（揮棒那一下）"""
        g = collections.defaultdict(list)
        for s in self.swings:
            if s['ms'] is not None:
                g[s['k'] or '打出去（看不到球種）'].append(s)
        out = [{'k': k, 'n': len(v), 'bad': sum(x['bad'] in ('frame', 'both') for x in v), 'net': sum(x['bad'] == 'net' for x in v),
                'ms': round(statistics.median(x['ms'] for x in v), 1)} for k, v in g.items()]
        return sorted(out, key=lambda x: -x['n'])

    def lines(self):
        out, f = [], self.whole_frames()
        if f:
            hb = self.hit_by
            by = '、'.join([f'{CAUSES[k]} {n}' for k, n in hb.most_common() if k not in SCENE][:3])
            sc = '、'.join(f"{'開 TAB' if k == 'tab' else '好壞球後'} {hb[k]}" for k in SCENE if hb[k])
            out.append(f"畫面：平均 {f['fps']} 幀、1% low {f['low']}，比賽 {f['min']:g} 分鐘卡 {f['hit']} 次"
                       + (f"（最長 {f['max']} ms；" + (f"遊戲換畫面 {f['scene']}（{sc}，正常）" + ('；' if by else '') if sc else '') + by + '）'
                          if f['hit'] else '')
                       + (f"；沒畫面 {f['gaps']} 次（最長 {f['gap_max'] / 1000:.0f} 秒，遊戲在背景或載入，不算卡頓）" if f['gaps'] else ''))
        elif self.match_sec > 60:
            out.append('畫面：這場沒量到幀數' + (f'（{self.fmsg}）' if self.fmsg else ''))
        n = {k: s.whole() for k, s in self.net.items()}
        if n['inet']:
            def one(name, x, extra=''):
                if x['med'] is None:
                    return f'{name} 不回 ping'
                return f"{name} {x['med']} ms" + (f"、掉 {x['loss']:g}%" if x['lost'] else '') + (f"、跳高 {x['spikes']} 次" if x['spikes'] else '') + extra
            p = [one('路由器', n['gw'])] if n['gw'] and n['gw']['med'] is not None else []
            p.append(one('外網', n['inet']))
            if n['game']:
                p.append(one('遊戲伺服器', n['game'], (f'、重傳 {self.retr} 次' if self.retr else '')
                             + (f'（伺服器晚 40 ms 回應的 {self.dack} 次不算）' if self.dack else '')))
            who = {'wifi': '你這邊（Wi‑Fi／路由器）', 'isp': '外線', 'server': '遊戲伺服器'}
            bad = [f'{who[k]} {v:.0f} 秒' for k, v in self.nv.most_common() if v >= 3]
            out.append('網路：' + '；'.join(p) + (' → 不穩的時間：' + '、'.join(bad) if bad else ' → 全程正常' if n['inet']['med'] is not None or n['game'] else '，這場看不出網路好壞'))
            eps = self.episodes_out()
            if eps:      # v2.0.73：哪幾段、那時這台有沒有在傳東西（沒有 → 家裡別的裝置在用網路，或外線）
                def _hm(t):
                    return time.strftime('%H:%M', time.localtime(t))
                quiet = all((e['down'] or 0) < EP_BUSY and (e['up'] or 0) < EP_BUSY for e in eps)
                outside = any(k in e['kind'] for e in eps for k in ('isp', 'wifi'))   # v2.0.75：只有遊戲伺服器那段的不寫「家裡別的裝置」
                where = {'server': '遊戲伺服器', 'isp': '外線', 'wifi': '你這邊'}
                out.append('網路不穩的時段：' + '、'.join(
                    f"{_hm(e['t'])}（{'／'.join(where.get(k, k) for k in e['kind'].split('/'))}，{e['sec'] // 60} 分 {e['sec'] % 60} 秒"
                    + (f"，外網最高 {e['max_ms']:g} ms" if e['max_ms'] else '')
                    + (f"，這台在下載 {e['down']:g} Mbps" if (e['down'] or 0) >= EP_BUSY else '')
                    + (f"，這台在上傳 {e['up']:g} Mbps" if (e['up'] or 0) >= EP_BUSY else '')
                    + (f"，讀寫最多：{e['io'][0]}" if e.get('io') and max(e['down'] or 0, e['up'] or 0) >= EP_BUSY else '') + '）' for e in eps[:6])
                    + ('（這台那時沒在傳東西 → 可能是家裡別的裝置在用網路，或外線）' if quiet and outside else ''))
        s = self.swing_stats()
        if s['n']:
            t = f"揮棒 {s['n']} 次：順 {s['ok']}、畫面卡 {s['frame']}、網路卡 {s['net']}"
            inp = [x['inp'] for x in self.swings if x.get('inp')]
            if len(inp) >= 5:
                t += f"；按鍵到畫面 {statistics.median(inp):.0f} ms"
            bt = [x for x in self.by_type() if x['n'] >= 3][:4]
            if bt:
                t += '。揮棒那一下最慢一幀：' + '、'.join(f"{x['k']} {x['ms']:g} ms（{x['n']} 次" + (f"卡 {x['bad']}" if x['bad'] else '') + '）' for x in bt)
            out.append(t)
        _, ph = self.hit_phases()
        if ph:
            out.append('卡頓在什麼時候（每分鐘幾次）：' + '、'.join(f"{PHASE_NAMES[k]} {v['per_min']:g}" for k, v in ph.items()))
        c = self.capture(whole=True)
        if c and c['hurt'] is not None:
            w = '截圖' if c['what'] == 'grab' else '處理'
            t = f"分析程式的影響：{w}那一瞬間遊戲最慢一幀平均 {c['busy']} ms、沒在忙時 {c['idle']} ms → " + ('有拖慢遊戲' if c['hurt'] else '看不出影響')
            if self.yield_log:
                t += '；' + '、'.join(time.strftime('%H:%M', time.localtime(x[0])) + (' 放慢' if x[1] else ' 改回來') for x in self.yield_log[:6])
            out.append(t)
        return out

    def final(self):
        return {'frames': self.whole_frames(), 'net': {k: s.whole() for k, s in self.net.items()}, 'server_kind': self.game_kind,
                'game_net': dict(self.game_net, dack=self.dack), 'retransmits': self.retr, 'swings': self.swing_stats(), 'by_type': self.by_type(),
                'capture': self.capture(whole=True), 'yielded': any(x[1] for x in self.yield_log) or self.yielded, 'yield_log': self.yield_log,
                'hit_phase': self.hit_phases()[1], 'hz': self.hz, 'guard': self.guard, 'speed': self.speed, 'frame_state': self.fstate,
                'frame_msg': self.fmsg, 'res_avg': {k: round(sum(v) / len(v), 1) for k, v in self.res_sum.items() if v},
                'res_max': {k: round(max(v), 1) for k, v in self.res_sum.items() if v},
                'iface': {k: v for k, v in self.iface.items() if k in ('wifi', 'sig', 'band', 'rate')},
                'net_bad_sec': {k: round(v) for k, v in self.nv.items()}, 'net_episodes': self.episodes_out(),
                'warn': [k for k, n in self.warn_seen.most_common(6) if n >= 2],
                'lines': self.lines()}


# ---------------------------------------------------------------- PresentMon
def perf_dir():
    import paths
    return os.path.join(paths.DATA, 'perf')


def find_presentmon(folder=None):
    """官方 2.6.0（指紋對的）優先，沒有才用你自己放的 data\\perf\\*PresentMon*.exe"""
    import glob
    d = folder or perf_dir()
    p = os.path.join(d, PM_NAME)
    if os.path.exists(p):
        return p
    return next(iter(sorted(glob.glob(os.path.join(d, '*PresentMon*.exe')))), None)


def install_presentmon(folder=None, opener=None, url=PM_URL, sha=PM_SHA256):
    """從 GitHub 官方發佈下載，檔案指紋（SHA-256）跟程式裡寫的一樣才留下。成功回傳路徑，失敗丟 RuntimeError"""
    d = folder or perf_dir()
    os.makedirs(d, exist_ok=True)
    req = urllib.request.Request(url, headers={'User-Agent': 'BBO-perf'})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=60) as r:
            data = r.read()
    except Exception as e:
        raise RuntimeError(f'下載失敗（{type(e).__name__}）') from e
    if not sha or hashlib.sha256(data).hexdigest() != sha.lower():
        raise RuntimeError('檔案指紋不對，沒有安裝')
    p = os.path.join(d, PM_NAME)
    with open(p + '.tmp', 'wb') as f:
        f.write(data)
    os.replace(p + '.tmp', p)
    return p


class PmProc:
    """開著 PresentMon 讀它印出來的每一幀"""
    SESSION = 'bbo_perf'

    # 簡單模式：只看遊戲什麼時候交出一幀，不追到螢幕（沒有顯示卡忙多久、按鍵到畫面）。有些畫面模式完整的追不到，就一幀都不會印
    SIMPLE = ['--no_track_display', '--no_track_gpu', '--no_track_input']
    SIMPLE_AFTER = 20.0

    def __init__(self, exe, name, on_frame, simple=False):
        self.exe, self.on_frame, self.err, self.count = exe, on_frame, '', 0
        self.simple, self.t0 = simple, time.perf_counter()
        self.p = subprocess.Popen([exe, '--process_name', name, '--output_stdout', '--no_console_stats', '--qpc_time',
                                   '--stop_existing_session', '--session_name', self.SESSION] + (self.SIMPLE if simple else []),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        self.parser = PmParser(W.qpc_freq())
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read(self):
        for raw in self.p.stdout:
            f = self.parser.feed(raw.decode('utf-8', 'replace'))
            if f:
                self.count += 1
                self.on_frame(f)

    def _read_err(self):
        for raw in self.p.stderr:
            t = raw.decode('utf-8', 'replace').strip()
            if t:
                self.err = t[-200:]

    def alive(self):
        return self.p.poll() is None

    def stop(self):
        if self.alive():
            try:      # 先叫 Windows 把這個紀錄工作停掉（直接砍掉會留著），它自己會結束
                subprocess.run([self.exe, '--terminate_existing_session', '--session_name', self.SESSION], timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
                self.p.wait(2)
            except Exception:
                pass
        if self.alive():
            self.p.kill()


NO_WINDOW = 0x08000000 if W.IS_WIN else 0


# ---------------------------------------------------------------- 測網速（手機按了才測；比賽中不測）
def speed_test(sec=5.0, conns=4, base='https://speed.cloudflare.com', opener=None):
    """→ {'down', 'up'}（Mbps）。下載、上傳各 sec 秒，前 1 秒不算（還在加速）"""
    op = opener or urllib.request.urlopen
    hdr = {'User-Agent': 'Mozilla/5.0 BBO-perf', 'Content-Type': 'application/octet-stream'}

    def run(work):
        n, lock, t0, stop = [0], threading.Lock(), time.perf_counter(), threading.Event()

        def add(k):
            if time.perf_counter() - t0 >= 1.0:
                with lock:
                    n[0] += k
        err = []

        def body():
            while not stop.is_set():
                try:
                    work(add, stop)
                except Exception as e:
                    err.append(e)
                    return
        th = [threading.Thread(target=body, daemon=True) for _ in range(conns)]
        for t in th:
            t.start()
        while time.perf_counter() - t0 < sec and any(t.is_alive() for t in th):
            time.sleep(0.05)
        el = time.perf_counter() - t0 - 1.0
        stop.set()
        for t in th:
            t.join(3)
        if not n[0] or el <= 0.2:
            raise RuntimeError(f'連不到測速主機{f"（{type(err[0]).__name__}）" if err else ""}')
        return round(n[0] * 8 / el / 1e6, 1)

    def down(add, stop):
        with op(urllib.request.Request(base + '/__down?bytes=25000000', headers=hdr), timeout=8) as r:
            while not stop.is_set():
                b = r.read(65536)
                if not b:
                    break
                add(len(b))

    blob = os.urandom(1 << 20)

    def up(add, stop):
        with op(urllib.request.Request(base + '/__up', data=blob, headers=hdr, method='POST'), timeout=8) as r:
            r.read()
        add(len(blob))
    out = {'down': run(down)}
    try:
        out['up'] = run(up)
    except RuntimeError:
        out['up'] = None
    return out


# ---------------------------------------------------------------- 監看程式本體（收集器開的小程式）
class Service:
    def __init__(self, out_dir=None, emit=None, settings=None, parent=None):
        self.mon = Monitor(W.screen_hz())
        self.lock = threading.RLock()
        self.out_dir, self.emit = out_dir, emit
        self.quit = threading.Event()
        self.dir = perf_dir()
        self.set_path = os.path.join(self.dir, 'settings.json')
        self.settings = settings if settings is not None else self._load_settings()
        self.game_pid, self.game_exe = None, GAME_EXE
        self.guard = Guard(os.path.join(self.dir, 'guard_state.json'))
        self.pm, self.pm_fail, self.pm_next, self.pm_simple = None, 0, 0.0, False
        self.parent = parent or os.getppid()      # 收集器（不要讓路的：它和它開的程式）
        self.admin = None

    def _load_settings(self):
        try:
            with open(self.set_path, encoding='utf-8') as f:
                return dict({'guard': True}, **json.load(f))
        except (OSError, ValueError):
            return {'guard': True}

    def _save_settings(self):
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(self.set_path, 'w', encoding='utf-8') as f:
                json.dump(self.settings, f)
        except OSError:
            pass

    # ---- 收集器送來的一行
    def handle(self, m):
        k = m.get('k')
        with self.lock:
            if k == 's':
                self.mon.on_state(m)
                if m.get('pid') != self.game_pid:
                    self.game_pid = m.get('pid')
                    self.mon.game_on = bool(self.game_pid)
                    self.game_exe = next((n for p, _, n in W.processes() if p == self.game_pid), GAME_EXE)
            elif k == 'l':
                for x in m['v']:
                    self.mon.on_loop(*x)
            elif k == 'p':
                self.mon.on_pitch(m)
            elif k == 'mk':
                self.mon.on_mark(m)
            elif k == 'quit':
                self.quit.set()
        if k == 'cmd':
            self.command(m)

    def command(self, m):
        c = m.get('cmd')
        if c == 'guard':
            self.settings['guard'] = bool(m.get('on'))
            self._save_settings()
            if not self.settings['guard']:
                with self.lock:
                    self.guard.restore()
                    self.mon.guard = {'on': False, 'n': 0, 'names': []}
            else:
                self._guard_now()
        elif c in ('install', 'speed') and self.mon.task is None:
            threading.Thread(target=getattr(self, '_do_' + c), daemon=True).start()

    def _do_install(self):
        self.mon.task = {'k': 'install', 't': '下載 PresentMon 中…'}
        try:
            install_presentmon(self.dir)
            self.pm_fail, self.pm_next = 0, 0.0
            self.mon.fmsg = ''
        except RuntimeError as e:
            self.mon.fmsg = str(e)
        finally:
            self.mon.task = None

    def _do_speed(self):
        if self.mon.in_match:
            self.mon.speed = {'err': '比賽中不測（會卡）', 't': time.time()}
            return
        self.mon.task = {'k': 'speed', 't': '測網速中…（約 10 秒）'}
        try:
            m0 = self.mon.net['inet'].med(time.perf_counter(), 15)
            t0 = time.perf_counter()
            r = speed_test()
            load = [x for t, x in self.mon.net['inet'].d if t >= t0 + 1 and x is not None]
            if m0 is not None and load:
                r['load'] = round(max(0.0, statistics.median(load) - m0))     # 網路塞滿時延遲多多少
            self.mon.speed = dict(r, t=time.time())
        except Exception as e:
            self.mon.speed = {'err': str(e)[:60], 't': time.time()}
        finally:
            self.mon.task = None

    # ---- 各種量測
    def _ping_loop(self, which):
        addr, p, miss, ti = None, None, 0, 0
        while not self.quit.is_set():
            t = time.perf_counter()
            if which == 'gw':
                a = W.route()[0]
            else:
                a = INET[ti % len(INET)]
                if miss >= 10:                  # 這個目標一直不回 → 換一個
                    ti, miss = ti + 1, 0
                    a = INET[ti % len(INET)]
            if a != addr:
                if p:
                    p.close()
                addr, p = a, W.Pinger(a) if a else None
            if p:
                r = p.ping()
                miss = miss + 1 if r is None else 0
                with self.lock:
                    self.mon.on_ping(which, t, r)
            self.quit.wait(max(0.05, PING_EVERY - (time.perf_counter() - t)))

    def game_family(self, pid, procs=None, paths=None):
        """v2.0.73：遊戲連線可能不在遊戲視窗那個程式上（12/17 筆電：視窗那個程式 TCP、UDP 都沒有）→ 遊戲開出來的程式＋裝在遊戲資料夾的程式。
        → {pid: 名稱}；paths 是 pid → (開始時間, 路徑) 的快取，同一個程式不重查"""
        procs = W.processes() if procs is None else procs
        paths = {} if paths is None else paths

        def path_of(p):
            g = W.get_priority(p)
            return (g[2], (g[3] or '').lower()) if g else (None, '')
        fam = family(procs, pid, up=False)
        name = {p: n for p, _, n in procs}
        gpath = path_of(pid)[1]
        gdir = gpath.rsplit('\\', 1)[0] + '\\' if '\\' in gpath else None
        out = {p: name.get(p, '') for p in fam}
        if gdir:
            for p, _, n in procs:
                if p in out or p <= 4:
                    continue
                if p not in paths:
                    paths[p] = path_of(p)
                if paths[p][1].startswith(gdir):
                    out[p] = n
        for p in [p for p in paths if p not in name]:
            paths.pop(p)
        return out

    def _net_loop(self):
        tcp, wifi, last, wt = W.TcpWatch(), W.Wifi(), None, -1e9
        fam, fam_pid, fam_t, paths = {}, None, -1e9, {}
        while not self.quit.is_set():
            t = time.perf_counter()
            try:
                pid = self.game_pid
                if pid and (pid != fam_pid or t - fam_t >= GUARD_EVERY):
                    fam_pid, fam_t = pid, t
                    fam = self.game_family(pid, paths=paths) or {pid: self.game_exe}
                pids = set(fam) if pid else set()
                row = tcp.read(pids, fam) if pids else None
                n = W.udp_ports(pids) if pids and row is None else 0
                if pid:
                    with self.lock:
                        g = self.mon.game_net
                        g['names'] = sorted({v for v in fam.values() if v})[:8]
                        g['tcp'] = row['n'] if row else 0
                        g['udp'] = max(n, g.get('udp', 0)) if row is None else g.get('udp', 0)
                nic = W.net_if(W.route()[1])
                upd = {}
                if nic:
                    upd = {'wifi': nic['wifi'], 'rate': _r(nic['rx'], 0)}
                    if last and t > last[0]:
                        upd['down'] = max(0, nic['in'] - last[1]) * 8 / (t - last[0]) / 1e6
                        upd['up'] = max(0, nic['out'] - last[2]) * 8 / (t - last[0]) / 1e6
                    last = (t, nic['in'], nic['out'])
                    if nic['wifi'] and t - wt >= WIFI_EVERY:
                        wt = t
                        upd.update(wifi.read(nic['guid']) or {})
                with self.lock:
                    self.mon.on_tcp(t, row, n)
                    f = self.mon.iface
                    for k in ('down', 'up'):               # 平滑一點
                        if k in upd and k in f:
                            upd[k] = 0.6 * f[k] + 0.4 * upd[k]
                    f.update(upd)
            except Exception as e:
                log(f'網路：{type(e).__name__} {e}')
            self.quit.wait(max(0.05, TCP_EVERY - (time.perf_counter() - t)))

    def _res_loop(self):
        cpu, gpu, pdh, base = W.CpuMeter(), W.Gpu(), W.Pdh(), W.base_mhz()
        dvr, n, gt = W.background_recording(), 0, -1e9
        while not self.quit.wait(RES_EVERY if n else 0.5):
            n += 1
            try:
                r = self.read_res(cpu.sample(), gpu.read(), pdh.read(), base)
                r['dvr'] = dvr
                with self.lock:
                    self.mon.on_res(r)
                    self.mon.hz = W.screen_hz() or self.mon.hz
                if time.perf_counter() - gt >= GUARD_EVERY:
                    gt = time.perf_counter()
                    self._guard_now()
            except Exception as e:
                log(f'資源：{type(e).__name__} {e}')
        gpu.close()
        pdh.close()

    def read_res(self, c, g, p, base):
        mem, free = W.memory()
        r = {'mem': mem, 'free': free, 'ac': W.on_ac(), 'perf': p.get('perf'), 'dpc': p.get('dpc'),
             'ghz': round(base * p['perf'] / 1e5, 2) if base and p.get('perf') else None}
        if g:
            r.update(gpu=g.get('use'), gt=g.get('temp'), ghot=g.get('hot'))
        if c:
            procs = [(pid, d['ppid'], d['name']) for pid, d in c['procs'].items()]
            ours, game = family(procs, self.parent), family(procs, self.game_pid, up=False)
            r.update(cpu=_r(c['total']), game=0.0, ours=0.0, dc=0.0)
            oth = collections.defaultdict(lambda: [0.0, 0.0])
            for pid, d in c['procs'].items():
                k = 'ours' if pid in ours else 'game' if pid in game else 'dc' if d['name'].lower().startswith('discord') else None
                if k:
                    r[k] = round(r[k] + d['cpu'], 1)
                elif pid > 4:
                    nm = d['name'][:-4] if d['name'].lower().endswith('.exe') else d['name']
                    oth[nm][0] += d['cpu']
                    oth[nm][1] += d['io']
            r['others'] = sorted(((n, round(v[0], 1), v[1]) for n, v in oth.items() if v[0] >= 1 or v[1] >= 3e5), key=lambda x: -x[1])[:6]
        return r

    def _guard_now(self):
        if not W.IS_WIN:
            return
        with self.lock:
            on = self.settings.get('guard', True)
            if on and self.game_pid:
                procs = W.processes()
                keep = family(procs, self.parent) | family(procs, self.game_pid, up=False)
                keep |= {pp for p, pp, _ in procs if p == self.game_pid}
                self.guard.apply(procs, self.game_pid, keep)
            elif self.guard.low:
                self.guard.restore()
            self.mon.guard = {'on': on, 'n': len(self.guard.low), 'names': self.guard.names()[:8]}

    def _drop_pm(self, now):
        """關掉現在的 PresentMon（另一個執行緒等它結束，這裡拿著鎖不能等）；8 秒後才開新的，免得收掉的是新的那個"""
        pm, self.pm, self.pm_next = self.pm, None, now + 8
        threading.Thread(target=pm.stop, daemon=True).start()

    def _pm_step(self, now):
        """PresentMon 該開就開、掛了就再開（最多 3 次）"""
        m = self.mon
        if self.pm and not self.pm.alive():
            self.pm_fail += 1
            m.fstate, m.fmsg = 'error', self.pm.err or 'PresentMon 自己停了'
            log(f'PresentMon 停了：{self.pm.err}')
            self.pm, self.pm_next = None, now + 5
        if not self.game_pid:
            if self.pm:
                self._drop_pm(now)
            m.fstate = 'wait'
            return
        if self.pm:
            if not self.pm.count and not self.pm_simple and now - self.pm.t0 > PmProc.SIMPLE_AFTER and m.in_match:
                log('20 秒一幀都沒有 → 改用簡單模式')
                self.pm_simple = True
                self._drop_pm(now)
                return
            m.fstate = 'run'
            if m.fr and self.pm.count:
                m.fmsg = ''
            return
        if self.pm_fail >= 3 or now < self.pm_next:
            return
        exe = find_presentmon(self.dir)
        if exe is None:
            m.fstate = 'need_pm'
        elif self.admin is False:
            m.fstate, m.fmsg = 'no_admin', '要用系統管理員開分析程式才量得到幀數'
        else:
            try:
                self.pm = PmProc(exe, self.game_exe, self._frame, self.pm_simple)
                m.fstate = 'run'
            except OSError as e:
                self.pm_fail += 1
                self.pm_next = now + 5
                m.fstate, m.fmsg = 'error', f'PresentMon 開不起來（{e}）'

    def _frame(self, f):
        with self.lock:
            c = self.chains
            c[f[6]] += 1
            self.mon.on_frame(f)

    def run(self):
        self.chains, pick = collections.Counter(), 0.0
        if W.IS_WIN:
            import bbo_core
            self.admin = bbo_core.is_elevated()
            n = self.guard.restore_leftovers()
            if n:
                log(f'上次沒改回來的優先順序改回來了：{n} 個')
            for fn, a in ((self._ping_loop, ('gw',)), (self._ping_loop, ('inet',)), (self._net_loop, ()), (self._res_loop, ())):
                threading.Thread(target=fn, args=a, daemon=True).start()
        try:
            while not self.quit.wait(1.0):
                now = time.perf_counter()
                with self.lock:
                    self._pm_step(now)
                    if now - pick >= 5 and self.chains:       # 哪一個畫面是遊戲：最近 5 秒最多幀的
                        pick = now
                        self.mon.chain = self.chains.most_common(1)[0][0]
                        self.chains.clear()
                    self.mon.tick(now)
                    snap = self.mon.snapshot(now)
                self.emit(snap)
        finally:
            self.close()

    def close(self):
        if self.pm:
            self.pm.stop()
        self.guard.restore()
        with self.lock:
            self.mon.tick(time.perf_counter() + 5)
            fin = self.mon.final()
            if self.out_dir:
                write_game(self.out_dir, self.mon, fin)
        self.emit({'final': fin})


def write_game(out_dir, mon, fin):
    """這場的 perf.json（摘要）、perf_timeline.csv（比賽中每 10 秒一行）、perf_swings.csv（每一球）"""
    try:
        with open(os.path.join(out_dir, 'perf.json'), 'w', encoding='utf-8') as f:
            json.dump(fin, f, ensure_ascii=False, indent=1)
        if mon.rows:
            with open(os.path.join(out_dir, 'perf_timeline.csv'), 'w', newline='', encoding='utf-8-sig') as f:
                csv.writer(f).writerows([Monitor.ROW] + mon.rows)
        if mon.pitches:
            with open(os.path.join(out_dir, 'perf_swings.csv'), 'w', newline='', encoding='utf-8-sig') as f:
                w = csv.DictWriter(f, fieldnames=list(mon.pitches[0]))
                w.writeheader()
                w.writerows(mon.pitches)
        rows, _ = mon.hit_phases()
        if rows:
            with open(os.path.join(out_dir, 'perf_hitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
                csv.writer(f).writerows([['time', 'ms', 'cause', 'from_pitch_s', 'phase']] + rows)
    except OSError as e:
        log(f'寫檔失敗：{e}')


def log(t):
    print(f'{time.strftime("%H:%M:%S")} {t}', file=sys.stderr, flush=True)


def child_main(out_dir, parent=None):
    out = sys.stdout
    wl = threading.Lock()

    def emit(obj):
        try:
            with wl:
                out.write(json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n')
                out.flush()
        except (OSError, ValueError):
            svc.quit.set()               # 收集器不在了
    svc = Service(out_dir, emit, parent=parent)

    def reader():
        for line in sys.stdin:
            try:
                svc.handle(json.loads(line))
            except Exception as e:
                log(f'{type(e).__name__} {e}')
        svc.quit.set()                   # 收集器關了（包含被強制關掉）→ 收尾、把優先順序改回來
    threading.Thread(target=reader, daemon=True).start()
    svc.run()


# ---------------------------------------------------------------- 收集器這邊
class Link:
    """收集器用：開監看程式、丟資料給它（不等它）、留最新一份給手機看"""

    def __init__(self, out_dir=None, popen=None):
        self.latest, self.ver, self.final, self.why = b'', 0, None, ''
        self.yielded = False
        self.q = queue.Queue(maxsize=400)
        self.loops, self.last_flush, self.last_state = [], 0.0, None
        self.done = threading.Event()
        self.p = None
        d = perf_dir()
        os.makedirs(d, exist_ok=True)
        cmd = [sys.executable, '-u', os.path.join(HERE, 'perfmon.py'), '--child', '--pid', str(os.getpid())] + (['--out', out_dir] if out_dir else [])
        env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
        try:
            self.err = open(os.path.join(d, 'perfmon.log'), 'w', encoding='utf-8')
            self.p = (popen or subprocess.Popen)(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.err, env=env,
                                                 creationflags=NO_WINDOW)
        except OSError as e:
            self.why = f'監看程式開不起來（{e}）'
            return
        threading.Thread(target=self._write, daemon=True, name='perf-w').start()
        threading.Thread(target=self._read, daemon=True, name='perf-r').start()

    def _write(self):
        while True:
            m = self.q.get()
            if m is None:
                break
            try:
                self.p.stdin.write((json.dumps(m, separators=(',', ':')) + '\n').encode('utf-8'))
                self.p.stdin.flush()
            except (OSError, ValueError):
                break

    def _read(self):
        for line in self.p.stdout:
            if line.startswith(b'{"final"'):
                try:
                    self.final = json.loads(line)['final']
                except ValueError:
                    pass
                break
            self.latest = line.strip()
            self.ver += 1
            if b'"yield":true' in line:
                self.yielded = True
            elif b'"yield":false' in line:        # v2.0.73：再比過看不出影響 → 改回來
                self.yielded = False
        self.why = self.why or '監看程式停了'
        self.done.set()

    def alive(self):
        return self.p is not None and not self.done.is_set()

    def send(self, m):
        try:
            self.q.put_nowait(m)
        except queue.Full:
            pass

    def loop(self, t0, grab, busy, nxt, in_match, flying, pid, fg=True):
        """每一圈叫一次（很便宜）：每 0.5 秒、狀態變了才真的送（v2.0.75：fg＝遊戲在不在前面，不在前面時不算卡頓）"""
        if not self.alive():
            return
        self.loops.append((round(t0, 5), round(grab, 5), round(busy, 5), round(nxt, 5)))
        st = (in_match, pid, bool(fg))
        if st != self.last_state or t0 - self.last_flush >= 0.5:
            self.last_flush, self.last_state = t0, st
            self.send({'k': 's', 'in': in_match, 'fly': flying, 'pid': pid, 'fg': bool(fg), 'ut': time.time(), 'pc': time.perf_counter()})
            self.send({'k': 'l', 'v': self.loops})
            self.loops = []

    def mark(self, what, t):
        """v2.0.75：遊戲換畫面的時間點（'tab' 第一次看到 TAB 畫面、'ring' ◎ 出現；t＝unix 時間）→ 那段的卡頓標成遊戲自己換畫面"""
        if self.alive():
            self.send({'k': 'mk', 'w': what, 't': t})

    def pitch(self, r):
        """記完一球：pitches.csv 的那一列 → 監看程式對揮棒前後的幀數、網路"""
        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None
        if num(r.get('unix_time')) is None:
            return
        self.send({'k': 'p', 'idx': r.get('idx'), 't0': num(r['unix_time']), 'sp': r.get('speed'), 'res': r.get('result'),
                   'side': r.get('pitcher_side'), 'swing': 1 if str(r.get('swing')) == '1' else 0,
                   'kt': num(r.get('key_t')) if r.get('key_swing') else None, 'name': r.get('pitch')})

    def state(self):
        """手機 /perf 的內容"""
        if self.latest and self.alive():
            return self.latest
        return json.dumps({'off': 1, 'why': self.why or '啟動中…'}, ensure_ascii=False).encode('utf-8')

    COMMANDS = ('guard', 'install', 'speed')

    def command(self, m):
        if not isinstance(m, dict) or m.get('cmd') not in self.COMMANDS or not self.alive():
            return False
        self.send({'k': 'cmd', 'cmd': m['cmd'], 'on': bool(m.get('on'))})
        return True

    def stop(self, timeout=12):
        """收尾：等它把這場的 perf.json 寫完、優先順序改回來"""
        if self.p is None:
            return None
        if self.loops:
            self.send({'k': 'l', 'v': self.loops})
        self.send({'k': 'quit'})
        self.done.wait(timeout)
        self.q.put(None)
        try:
            self.p.stdin.close()
            self.p.wait(3)
        except Exception:
            pass
        if self.p.poll() is None:
            self.p.kill()
        try:
            self.err.close()
        except OSError:
            pass
        return self.final


def main(argv=None):
    ap = argparse.ArgumentParser(description='即時效能監看（平常由收集器自動開）')
    ap.add_argument('--child', action='store_true')
    ap.add_argument('--out', default=None)
    ap.add_argument('--pid', type=int, default=None, help='收集器的 pid')
    ap.add_argument('--install', action='store_true', help='只下載 PresentMon')
    ap.add_argument('--speed', action='store_true', help='只測網速')
    a = ap.parse_args(argv)
    if a.install:
        print(install_presentmon())
    elif a.speed:
        print(speed_test())
    elif a.child:
        child_main(a.out, a.pid)
    else:
        ap.print_help()


if __name__ == '__main__':
    main()
