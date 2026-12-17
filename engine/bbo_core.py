# -*- coding: utf-8 -*-
"""
BBO 共用工具：找遊戲視窗、截圖、背景存檔、燈號／◎ 偵測、熱鍵（從收集器 v0.2.1 拆出來）
"""

import argparse
import collections
import csv
import datetime
import json
import os
import queue
import sys
import threading
import time
import zipfile

import numpy as np
import cv2

# ---------------------------------------------------------------
# 區域設定：以「遊戲畫面 1920x1080」為基準 (x1, y1, x2, y2)。2026-12-03 用 1360x768 視窗的實測畫面校正過。
# 實際位置用 layout()：zone、marker（3D 畫面）照比例；scoreboard、lights、players（UI）固定像素貼角落。
# ---------------------------------------------------------------
BASE_W, BASE_H = 1920, 1080
REGIONS = {
    "scoreboard": (1410, 0, 1920, 120),   # 右上記分板（局數、比分、燈號、天氣、風）
    "lights": (1725, 10, 1815, 105),      # S/B/O 燈號
    "zone": (580, 520, 1320, 1080),       # 好球帶＋◎/⊗＋字卡（下緣到底，字卡在低處也不會被切掉）
    "marker": (760, 660, 1130, 990),      # 找 ◎ 藍圈的範圍（好球帶外擴）
    "players": (1390, 905, 1920, 1080),   # 右下：目前打者／投手面板
}

ZONE_OFFSETS = (-1.8, -1.2, -0.6)   # 燈號變化時，回頭存好球帶的時間點
ZONE_POST = 0.4                     # 燈號變化後再補一張
MARK_POST = (0.3, 0.8)              # ◎ 出現後再補幾張（字卡可能晚一點出現）

# 燈號偵測：只看「有顏色」的像素（亮起的燈是黃／綠／紅，監控文字是白灰色）
SAT_MIN, VAL_MIN = 90, 110
LIGHT_MIN_PIXELS = 25   # 以 1920 基準；會依視窗面積縮放
CONFIRM = 2

# ◎ 藍圈偵測：連續幾張沒圈才算圈消失
MARK_OFF_FRAMES = 3


# ---------------------------------------------------------------
# Windows：DPI、找視窗
# ---------------------------------------------------------------
IS_WIN = os.name == "nt"
if IS_WIN:
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32


def set_dpi_aware():
    if not IS_WIN:
        return
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def list_windows(keyword):
    found = []
    if not IS_WIN:
        return found
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value
        if keyword in title:
            rect = client_rect(hwnd)
            if rect:
                found.append((hwnd, title, rect))
        return True

    user32.EnumWindows(proc_type(cb), 0)
    return found


def client_rect(hwnd):
    """回傳遊戲畫面（不含標題列、邊框）在螢幕上的 (left, top, width, height)。"""
    if user32.IsIconic(hwnd):
        return None
    r = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return None
    pt = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    w, h = r.right - r.left, r.bottom - r.top
    if w < 320 or h < 180:
        return None
    return (pt.x, pt.y, w, h)


def pick_game_window(keyword):
    cands = list_windows(keyword)
    # 優先：標題完全一樣；再來：比例接近 16:9；同條件取最大
    def score(c):
        _, title, (_, _, w, h) = c
        ratio = w / h
        return (title.strip() == keyword, 1.65 <= ratio <= 1.85, w * h)
    cands.sort(key=score, reverse=True)
    for c in cands:
        _, title, (_, _, w, h) = c
        if title.strip() == keyword or 1.65 <= w / h <= 1.85:
            return c
    return None


# ---------------------------------------------------------------
# 擷取來源：只截遊戲視窗
# ---------------------------------------------------------------
class GameSource:
    """截遊戲畫面。平常用 mss（筆電全螢幕 1360 一直這樣用）。
    收集器發現畫面被 Windows 放大（桌機視窗模式 3360×1890）時呼叫 set_fast(True) 改用 dxcam（DXGI 桌面複製）：
    12/5 桌機實測每張 9 ms，mss 要 45 ms、只截 3 小塊也要 16 ms。遊戲不在主螢幕、dxcam 出錯或一直黑畫面就改回 mss。"""
    name = "mss-window"

    def __init__(self, keyword, monitor=0, use_dxcam=True):
        import mss
        self.sct = mss.mss()
        self.allow_dx = use_dxcam and IS_WIN
        self.fast = False
        self.dx = None
        self._dx_last = None
        self._dx_black = 0
        self.keyword = keyword
        self.monitor = monitor
        self.hwnd = None
        self.title = None
        self.rect = None
        self.game_pid = None       # 遊戲是哪個程式（v2.0.67：同一個程式的視窗在前面也算遊戲在前面）
        self.game_admin = None     # 遊戲是不是用系統管理員權限在跑（v2.0.54）
        self.self_admin = None     # 收集器自己是不是
        self._last_lookup = 0.0
        self._warned = False
        self.dpi_scale = None
        self.lookup(force=True)

    def lookup(self, force=False):
        now = time.time()
        if not force and now - self._last_lookup < 1.0:
            return
        self._last_lookup = now
        if self.hwnd is not None and IS_WIN and user32.IsWindow(self.hwnd):
            if user32.IsIconic(self.hwnd):
                # 最小化（例如被彈出全螢幕）：視窗還在，只是暫停截圖
                self.rect = None
                return
            rect = client_rect(self.hwnd)
            if rect:
                if rect != self.rect:
                    print(f"[視窗] 遊戲畫面 {rect[2]}x{rect[3]}，位置 ({rect[0]},{rect[1]})")
                self.rect = rect
                return
        c = pick_game_window(self.keyword)
        if c:
            self.hwnd, self.title, self.rect = c
            self.dpi_scale = window_dpi_scale(self.hwnd)
            extra = f"（Windows 顯示縮放 {self.dpi_scale:g} 倍）" if self.dpi_scale and abs(self.dpi_scale - 1) > 0.01 else ""
            print(f"[視窗] 找到「{self.title}」：遊戲畫面 {self.rect[2]}x{self.rect[3]}，位置 ({self.rect[0]},{self.rect[1]}){extra}")
            self._warned = False
            self.game_pid = window_pid(self.hwnd)
            self.game_admin = is_elevated(self.game_pid)
            self.self_admin = is_elevated()
            line = admin_line(self.game_admin, self.self_admin)
            if line:
                print(line)
        else:
            self.hwnd = None
            self.rect = None
            if not self._warned:
                print(f"[視窗] 找不到標題含「{self.keyword}」的視窗，等遊戲開起來…（最小化時也會暫停）")
                self._warned = True

    def set_fast(self, on):
        """改用 dxcam（只在畫面被 Windows 放大、截圖很貴時開）"""
        if not on or not self.allow_dx:
            self.fast = False
            return
        if self.dx is None:
            try:
                import dxcam
                self.dx = dxcam.create(output_color="BGR")
            except Exception as e:
                self.allow_dx = False
                print(f"[截圖] 沒辦法用 dxcam（{type(e).__name__}: {e}），繼續用 mss")
                return
        if not self.fast:
            print("[截圖] 改用 dxcam（每張約 9 ms，mss 要 45 ms）")
        self.fast = True

    def _dx_fail(self, why):
        print(f"[截圖] dxcam {why}，改回 mss")
        self.fast = False
        self.allow_dx = False

    def _on_primary(self, x, y, w, h):
        try:
            sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        except Exception:
            return False
        return x >= 0 and y >= 0 and x + w <= sw and y + h <= sh

    def grab(self):
        self.lookup()
        if self.rect is None:
            return None
        x, y, w, h = self.rect
        if self.fast and self.dx is not None and self._on_primary(x, y, w, h):
            try:
                f = self.dx.grab(region=(x, y, x + w, y + h))
                if f is not None:
                    if float(f[::64, ::64].mean()) < 2.0:      # 整張黑（例如獨占全螢幕截不到）
                        self._dx_black += 1
                        if self._dx_black >= 30:
                            self._dx_fail("一直是黑畫面")
                    else:
                        self._dx_black = 0
                        self._dx_last = f
                        self.name = "dxcam-window"
                        return f
                else:
                    last = self._dx_last
                    if last is not None and last.shape[:2] == (h, w):
                        return last          # 畫面跟上一張一樣（dxcam 沒有新畫面時回傳 None）
            except Exception as e:
                self._dx_fail(f"出錯（{e}）")
        self.name = "mss-window"
        img = np.asarray(self.sct.grab({"left": x, "top": y, "width": w, "height": h}))
        return img[:, :, :3]

    def is_foreground(self):
        """遊戲在不在前面。v2.0.67：前面的是遊戲同一個程式的另一個視窗也算（以前只認找到的那個視窗）"""
        if not IS_WIN or self.hwnd is None:
            return True
        fg = user32.GetForegroundWindow()
        if fg == self.hwnd:
            return True
        return bool(fg and self.game_pid and window_pid(fg) == self.game_pid)

    def close(self):
        try:
            self.sct.close()
        except Exception:
            pass
        try:
            if self.dx is not None:
                self.dx.release()
        except Exception:
            pass


class ScreenSource:
    """備用：整個螢幕（--whole-screen）。"""
    name = "mss-screen"

    def __init__(self, monitor=0):
        import mss
        self.sct = mss.mss()
        mons = self.sct.monitors
        self.mon = mons[monitor + 1] if monitor + 1 < len(mons) else mons[1]
        self.rect = (self.mon["left"], self.mon["top"], self.mon["width"], self.mon["height"])

    def grab(self):
        return np.asarray(self.sct.grab(self.mon))[:, :, :3]

    def is_foreground(self):
        return True

    def close(self):
        try:
            self.sct.close()
        except Exception:
            pass


# ---------------------------------------------------------------
# 背景存檔
# ---------------------------------------------------------------
class Writer(threading.Thread):
    def __init__(self, max_bytes):
        super().__init__(daemon=True)
        self.q = queue.Queue(maxsize=600)
        self.max_bytes = max_bytes
        self.bytes = 0
        self.files = 0
        self.dropped = 0
        self.block = False      # 影片：處理比存檔快的時候等存檔，不要丟圖（即時遊戲不能等，滿了就丟）

    @property
    def full(self):
        return self.bytes >= self.max_bytes

    def put(self, path, img, quality=92, scale=None):
        """scale：存之前先縮放（在背景執行緒做，不拖慢主迴圈）。例如 Windows 放大 1.75 倍的畫面存回原本大小。"""
        if self.full:
            self.dropped += 1
            return False
        try:
            if self.block:
                self.q.put((path, img, quality, scale))
            else:
                self.q.put_nowait((path, img, quality, scale))
            return True
        except queue.Full:
            self.dropped += 1
            return False

    def run(self):
        while True:
            item = self.q.get()
            if item is None:
                break
            path, img, quality, scale = item
            ext = os.path.splitext(path)[1].lower()
            if scale and abs(scale - 1.0) > 0.01:
                img = cv2.resize(img, (max(1, int(round(img.shape[1] * scale))), max(1, int(round(img.shape[0] * scale)))),
                                 interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
            params = [cv2.IMWRITE_JPEG_QUALITY, int(quality)] if ext in (".jpg", ".jpeg") else []
            try:
                ok, buf = cv2.imencode(ext, img, params)
                if ok:
                    buf.tofile(path)  # 用 tofile 才不怕中文路徑
                    self.bytes += buf.nbytes
                    self.files += 1
            except Exception as e:
                print(f"[存檔] 失敗 {path}: {e}")

    def close(self):
        self.q.put(None)
        self.join(timeout=60)


# ---------------------------------------------------------------
# 偵測
# ---------------------------------------------------------------
def color_mask(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[..., 1] > SAT_MIN) & (hsv[..., 2] > VAL_MIN)).astype(np.uint8)


def blue_mask(img):
    b = img[..., 0].astype(np.int16)
    g = img[..., 1].astype(np.int16)
    r = img[..., 2].astype(np.int16)
    return ((b > 170) & (r < 90) & (b - g > 70)).astype(np.uint8)


def find_rings(img, s):
    """找 ◎ 藍圈：藍色、接近正方形、中間空心、像素到中心距離差不多（圓環）。
    s＝遊戲畫面寬 / 1920。2026-12-03 實測：藍手套、藍球衣不會被當成圈。"""
    m = blue_mask(img)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    rings = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 25 * s * s or not (16 * s <= w <= 90 * s and 16 * s <= h <= 90 * s):
            continue
        if not 0.75 <= w / h <= 1.33:
            continue
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        rr = np.hypot(xs + 0.5 - w / 2, ys + 0.5 - h / 2)
        mr = rr.mean()
        if mr < 0.28 * max(w, h) or rr.std() / mr > 0.22:
            continue
        rings.append((int(x), int(y), int(w), int(h)))
    return rings


def red_mask(img):
    b = img[..., 0].astype(np.int16)
    g = img[..., 1].astype(np.int16)
    r = img[..., 2].astype(np.int16)
    return ((r > 160) & (g < 110) & (b < 110) & (r - np.maximum(g, b) > 80)).astype(np.uint8)


def find_xmarks(img, s, stride=1):
    """找 ⊗（壞球落地後的紅色圈＋中間的 X，v2.0.64）：紅色圓環（中間空的）＋圓環裡面也有紅色（X）。
    s＝遊戲畫面寬 / 1920；stride＝隔幾個像素取一個（省時間，⊗ 約 46 像素，縮一半還找得到）。回傳的位置是 img 上的像素。
    12/5 桌機 75 張畫面：有 ⊗ 的 2 張都找到、火焰特效不算；直播 195 張（出手前後）0 張誤認。"""
    if stride > 1:
        return [(x * stride, y * stride, w * stride, h * stride) for x, y, w, h in find_xmarks(img[::stride, ::stride], s / stride)]
    m = red_mask(img)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a < 60 * s * s or not (30 * s <= w <= 80 * s and 30 * s <= h <= 80 * s) or not 0.8 <= w / h <= 1.25:
            continue
        ys, xs = np.nonzero(lab[y:y + h, x:x + w] == i)
        rr = np.hypot(xs + 0.5 - w / 2, ys + 0.5 - h / 2) / (max(w, h) / 2)
        if np.mean(rr > 0.7) < 0.65 or np.mean(rr < 0.45) > 0.1:      # 圓環：點都在外圈、中間是空的
            continue
        cx, cy, k = x + w // 2, y + h // 2, max(2, int(w * 0.22))
        if m[cy - k:cy + k + 1, cx - k:cx + k + 1].mean() < 0.15:       # 中間要有 X
            continue
        out.append((int(x), int(y), int(w), int(h)))
    return out


def dark_ratio(img):
    """記分板是深色底；比例低代表記分板沒顯示（過場、守備鏡頭）。"""
    v = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[..., 2]
    return float(np.count_nonzero(v < 70)) / v.size


class ChangeDetector:
    """跟上一個穩定狀態比，變了而且新狀態穩定下來，才回報一次。"""

    def __init__(self, min_pixels, confirm=CONFIRM):
        self.min_pixels = min_pixels
        self.confirm = confirm
        self.ref = None
        self.prev = None
        self.stable_count = 0
        self.last_n = 0

    def update(self, m):
        if self.ref is None or self.ref.shape != m.shape:
            self.ref = self.prev = m
            return False
        n_ref = int(np.count_nonzero(m != self.ref))
        n_prev = int(np.count_nonzero(m != self.prev))
        self.prev = m
        if n_ref >= self.min_pixels and n_prev < self.min_pixels:
            self.stable_count += 1
            if self.stable_count >= self.confirm:
                self.ref = m
                self.stable_count = 0
                self.last_n = n_ref
                return True
        else:
            self.stable_count = 0
        return False


class MarkDetector:
    """◎ 藍圈：從「沒有圈」變成「有圈」時觸發一次；連續幾張都沒圈才重置。"""

    def __init__(self, off_frames=3):
        self.off_frames = off_frames
        self.active = False
        self.missing = 0
        self.last = 0

    def update(self, n_rings):
        self.last = n_rings
        if n_rings > 0:
            self.missing = 0
            if not self.active:
                self.active = True
                return True
            return False
        self.missing += 1
        if self.missing >= self.off_frames:
            self.active = False
        return False


# ---------------------------------------------------------------
# 熱鍵
# ---------------------------------------------------------------
GAME_KEYS = set('wasdzxc')    # 遊戲用的鍵：打擊 A／S／D 三種揮棒、投球 W／A／S／D／X／C 選球種（使用者 12/11 截圖：下面一排是 X、C；Z 也記著）＋方向鍵
# v2.0.67：輪詢（GetAsyncKeyState）看的鍵——不經過鍵盤勾子，勾子被 Windows 拿掉也看得到
POLL_VK = {'w': 0x57, 'a': 0x41, 's': 0x53, 'd': 0x44, 'z': 0x5A, 'x': 0x58, 'c': 0x43,
           'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27}
FUNC_VK = {'f8': 0x77, 'f10': 0x79}      # 手動截圖、停止（v2.0.70：也用輪詢看）
POLL_HZ = 100             # 每秒查幾次（每次 13 個鍵，不到 0.05 ms；v2.0.70 以前 50）
HOOK_GRACE = 0.5          # 輪詢看到按下後，等勾子收到同一個鍵最多幾秒（勾子慢一點也算收到）
HOOK_MISS_RESTART = 3     # 輪詢看到、勾子沒收到，連續幾次就重裝勾子
HOOK_MAX_RESTART = 3      # 重裝幾次還是收不到 → 這次改用輪詢記
KEY_FLUSH_SEC = 0.25      # keys.jsonl 隔幾秒寫一次（v2.0.67：勾子裡面不寫檔）


class Hotkeys:
    """收你在遊戲裡按的鍵（pynput 鍵盤勾子）＋ F8 手動截圖、F10 停止。
    v2.0.67：12/14 晚上桌機 3 場 keys.jsonl 0 行（早上那場從頭記到尾）。Windows 的鍵盤勾子回應太慢會被系統**不通知、直接拿掉**，
    之後整場都收不到；收集器是「低於標準優先順序」、晚上又開直播（CPU 忙），以前勾子裡面每個鍵還要開檔寫一行 → 很可能是這個。
    現在：勾子裡面只記在記憶體（背景每 0.25 秒寫 keys.jsonl）、收鍵的執行緒提高優先順序；另外每秒 50 次用 GetAsyncKeyState 直接看
    遊戲鍵有沒有按下（不經過勾子）：看到按下、勾子 0.5 秒內沒收到，連續 3 次 → 重裝勾子；重裝 3 次還是收不到 → 這次改用輪詢記
    （時間差最多 0.02 秒，keys.jsonl 標 "src": "poll"）。勾子漏掉的那幾下也用輪詢補上，不會少。
    **v2.0.70：預設不裝勾子，只用輪詢**（每秒 100 次）。勾子會讓「每一個」按鍵先等收集器處理完才交給遊戲：收集器在球飛的時候
    最忙（每秒 30 圈，截圖＋辨識），你揮棒那一下就會晚到，遊戲幀數卻看不出來（使用者 12/17：揮棒時常有微微的 lag；
    tools\\dev\\key_latency.py 量得到）。輪詢只是自己去看鍵有沒有按著，不擋在按鍵和遊戲中間。要用回勾子：--key-hook。"""

    def __init__(self, tab_delay=0.35, tab_gap=3.0, listen=True, hook=False):
        self.game_keys = collections.deque(maxlen=400)   # (時間, 鍵)：遊戲在前面時按下的遊戲鍵（記你什麼時候按、按哪一種揮；只記這幾個鍵）
        self.key_events = collections.deque(maxlen=800)  # (時間, 鍵, 'down'／'up')：按下、放開都記（投球按住多久＝集氣）
        self._down = set()                                # 勾子記成按著的鍵
        self.log_path = None                              # 收集器設：captures\<場次>\keys.jsonl（每個按下／放開一行，只有這幾個鍵）
        self.tab_at = None
        self.manual = False
        self.stop = False
        self.tab_delay = tab_delay
        self.tab_gap = tab_gap
        self.alt_down = False
        self._last_tab = 0.0
        self.listener = None
        self.source = None
        self._kb = None
        # v2.0.66：記下收到幾個鍵（game＝勾子記到的遊戲鍵、not_fg＝遊戲鍵但那時候前面的視窗不是遊戲、other＝其他鍵）
        # v2.0.67：poll＝輪詢看到幾次按下、miss＝其中勾子沒收到的、restart＝重裝勾子幾次、poll_mode＝改用輪詢記、late＝勾子比輪詢晚到（已補過）
        self.stats = collections.Counter()
        self.mode = 'hook'          # 'hook'＝勾子記；'poll'＝勾子一直收不到，改用輪詢記
        self.restarts = 0
        self._hook_last = {}        # 鍵 → 勾子最後一次收到按下的時間
        self._pdown = set()         # 輪詢看到按著的鍵
        self._prec = set()          # 這一次按下是輪詢記的（放開也由輪詢記）
        self._pending = []          # [(時間, 鍵)]：輪詢看到按下、還在等勾子
        self._pend_up = {}          # 等勾子的鍵已經放開：鍵 → 放開的時間
        self._miss_run = 0
        self._out = []              # [(檔案, 一行)]：還沒寫進 keys.jsonl 的
        self._lock = threading.Lock()
        self._poll_stop = False
        self._poll_thread = None
        self._fdown = set()
        self._polled = False
        if not listen:
            return
        if not hook and IS_WIN:
            self.mode = 'poll'
            print("[熱鍵] F8 手動截圖、F10 停止（按鍵用看的，不擋在你的鍵盤和遊戲中間）")
            self._poll_thread = threading.Thread(target=self._poll_loop, name='bbo-keypoll', daemon=True)
            self._poll_thread.start()
            boost_thread(self._poll_thread)
            return
        try:
            from pynput import keyboard
            self._kb = keyboard
            self._start_listener()
            print("[熱鍵] F8 手動截圖、F10 停止（遊戲在前面時可能收不到，關掉遊戲程式也會自己收尾）")
        except Exception as e:
            print(f"[熱鍵] 無法啟用（{e}），只能用 Ctrl+C 停止")
        if IS_WIN:
            self._poll_thread = threading.Thread(target=self._poll_loop, name='bbo-keypoll', daemon=True)
            self._poll_thread.start()

    def _start_listener(self):
        self.listener = self._kb.Listener(on_press=self._on_press, on_release=self._on_release)
        self.listener.daemon = True
        self.listener.start()
        boost_thread(self.listener)

    def _restart_listener(self):
        old = self.listener
        try:
            if old is not None:
                old.stop()
        except Exception:
            pass
        try:
            self._start_listener()
        except Exception:
            self.stats['restart_error'] += 1

    def _is_alt(self, key):
        kb = self._kb
        return key in (kb.Key.alt, kb.Key.alt_l, kb.Key.alt_r, getattr(kb.Key, "alt_gr", None))

    def _name(self, key):
        """pynput 的鍵 → 遊戲鍵的名字（a～z 裡的 wasdzxc、方向鍵）；不是就 None。
        字母先看 char，再看 vk（v2.0.66：中文輸入法開著、或鍵盤配置不同時 char 可能是別的字或沒有）"""
        kb = self._kb
        ch = getattr(key, 'char', None)
        if ch and ch.lower() in GAME_KEYS:
            return ch.lower()
        vk = getattr(key, 'vk', None)
        if isinstance(vk, int) and 0x41 <= vk <= 0x5A and chr(vk).lower() in GAME_KEYS:
            return chr(vk).lower()
        return {kb.Key.up: 'up', kb.Key.down: 'down', kb.Key.left: 'left', kb.Key.right: 'right'}.get(key)

    def _fg(self):
        return self.source is None or self.source.is_foreground()

    def _on_press(self, key):
        """勾子收到按下（在勾子裡面：要很快，不寫檔）"""
        kb = self._kb
        now = time.time()
        try:
            name = self._name(key)
            if name and self._fg():
                self.stats['game'] += 1
                self._hook_last[name] = now
                if self.mode == 'poll' or name in self._prec:
                    if name in self._prec:
                        self.stats['late'] += 1       # 輪詢已經記了這一下
                elif name not in self._down:          # 按住不放時 Windows 會一直重送按下：只記第一次
                    self._down.add(name)
                    self._record(now, name, 'down')
            elif name:
                self.stats['not_fg'] += 1
            else:
                self.stats['other'] += 1
        except Exception:
            self.stats['error'] += 1
        if self._is_alt(key):
            self.alt_down = True
        elif key == kb.Key.tab:
            if self.alt_down:
                return  # Alt+Tab 切視窗，不算
            if self.source is not None and not self.source.is_foreground():
                return  # 遊戲不在前景，不算
            if now - self._last_tab >= self.tab_gap:
                self._last_tab = now
                self.tab_at = now + self.tab_delay
        elif key == kb.Key.f8:
            self.manual = True
        elif key == kb.Key.f10:
            self.stop = True

    def _on_release(self, key):
        try:
            name = self._name(key)
            if name and name in self._down:
                self._down.discard(name)
                self._record(time.time(), name, 'up')
        except Exception:
            pass
        if self._is_alt(key):
            self.alt_down = False

    def _record(self, t, name, kind, src=None):
        if kind == 'down':
            self.game_keys.append((t, name))
        self.key_events.append((t, name, kind))
        if self.log_path:
            line = f'{{"t": {t:.3f}, "key": "{name}", "e": "{kind}"' + (f', "src": "{src}"' if src else '') + '}\n'
            with self._lock:
                self._out.append((self.log_path, line))

    _event = _record     # 舊名字（測試用）

    def flush(self):
        """把還沒寫的按鍵寫進 keys.jsonl（背景每 0.25 秒；收尾、數行數前也叫一次）"""
        with self._lock:
            out, self._out = self._out, []
        if not out:
            return
        by = {}
        for p, line in out:
            by.setdefault(p, []).append(line)
        for p, lines in by.items():
            try:
                with open(p, 'a', encoding='utf-8') as f:
                    f.writelines(lines)
            except OSError:
                pass

    # ---- 輪詢（v2.0.67）
    def poll_once(self, now, state):
        """看一次遊戲鍵現在有沒有按著（state(vk) → GetAsyncKeyState 的值）；勾子沒收到的補上、勾子一直收不到就重裝"""
        fg = None
        first, self._polled = not self._polled, True
        if self.listener is None:               # 沒裝勾子：F8、F10 也用看的
            for name, vk in FUNC_VK.items():
                down = bool((state(vk) or 0) & 0x8000)
                if down and name not in self._fdown and not first:
                    if name == 'f8':
                        self.manual = True
                    else:
                        self.stop = True
                (self._fdown.add if down else self._fdown.discard)(name)
        for name, vk in POLL_VK.items():
            v = state(vk) or 0
            down = bool(v & 0x8000)
            if not down and v & 1 and self.mode == 'poll' and not first and name not in self._pdown and self._fg():
                self.stats['poll'] += 1         # 兩次之間按下又放開（不到 0.01 秒的快按）：Windows 記著「上次看過之後按過」
                self.stats['tap'] += 1
                self._record(now, name, 'down', 'poll')
                self._record(now, name, 'up', 'poll')
                continue
            if down and name not in self._pdown:
                self._pdown.add(name)
                if fg is None:
                    fg = self._fg()
                if fg:
                    self.stats['poll'] += 1
                    if self.mode == 'poll':
                        self._prec.add(name)
                        self._record(now, name, 'down', 'poll')
                    else:
                        self._pending.append((now, name))
            elif not down and name in self._pdown:
                self._pdown.discard(name)
                if name in self._prec:
                    self._prec.discard(name)
                    self._record(now, name, 'up', 'poll')
                elif any(k == name for _, k in self._pending):
                    self._pend_up[name] = now
        self._check_pending(now)

    def _check_pending(self, now):
        keep = []
        for t, name in self._pending:
            h = self._hook_last.get(name)
            if h is not None and abs(h - t) <= HOOK_GRACE:
                self._miss_run = 0                    # 勾子有收到
                self._pend_up.pop(name, None)
                continue
            if now - t < HOOK_GRACE:
                keep.append((t, name))
                continue
            self.stats['miss'] += 1                   # 勾子沒收到 → 輪詢補記
            self._miss_run += 1
            if name not in self._down:
                self._record(t, name, 'down', 'poll')
                up = self._pend_up.pop(name, None)
                if up is not None:
                    self._record(up, name, 'up', 'poll')
                elif name in self._pdown:
                    self._prec.add(name)
        self._pending = keep
        if self._miss_run >= HOOK_MISS_RESTART and self.mode == 'hook':
            self._miss_run = 0
            if self.restarts < HOOK_MAX_RESTART and self._kb is not None:
                self.restarts += 1
                self.stats['restart'] += 1
                print(f"[熱鍵] 鍵盤勾子收不到你按的鍵（可能被 Windows 拿掉了）→ 重裝（第 {self.restarts} 次）")
                self._restart_listener()
            else:
                self.mode = 'poll'
                self.stats['poll_mode'] = 1
                print("[熱鍵] 鍵盤勾子一直收不到 → 這次改用輪詢記你按的鍵（每秒 50 次）")

    def _poll_loop(self):
        gaks = user32.GetAsyncKeyState
        last_flush = time.time()
        while not self._poll_stop:
            time.sleep(1.0 / POLL_HZ)
            now = time.time()
            try:
                self.poll_once(now, gaks)
            except Exception:
                self.stats['poll_error'] += 1
            if now - last_flush >= KEY_FLUSH_SEC:
                last_flush = now
                self.flush()

    def summary(self):
        """寫進 meta.json 的 key_stats"""
        d = dict(self.stats)
        d['mode'] = self.mode
        return d

    def close(self):
        self._poll_stop = True
        if self.listener is not None:
            try:
                self.listener.stop()
            except Exception:
                pass
        self.flush()


def boost_thread(thread, priority=2):
    """把執行緒（收鍵的勾子）調成「最高」優先順序（THREAD_PRIORITY_HIGHEST＝2）：收集器整個是低於標準優先順序，
    遊戲、直播忙的時候勾子回應太慢會被 Windows 拿掉（v2.0.67）"""
    if not IS_WIN or thread is None:
        return False
    try:
        tid = None
        for _ in range(50):
            tid = getattr(thread, 'native_id', None)
            if tid:
                break
            time.sleep(0.01)
        if not tid:
            return False
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.OpenThread.restype = wintypes.HANDLE
        k32.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.SetThreadPriority.argtypes = (wintypes.HANDLE, ctypes.c_int)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = k32.OpenThread(0x0020, False, int(tid))           # THREAD_SET_INFORMATION
        if not h:
            return False
        try:
            return bool(k32.SetThreadPriority(h, priority))
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


# ---------------------------------------------------------------
# 工具
# ---------------------------------------------------------------
def is_elevated(pid=None):
    """這個程式（pid=None）或 pid 那個程式是不是用系統管理員權限（提升權限）在跑；查不到回傳 None。
    12/11 筆電：遊戲 AceClient.exe 是提升權限在跑，一般權限的收集器收不到你在遊戲裡按的鍵（Windows 擋的）→ 收集器開頭會要求權限（v2.0.54 在 2_啟動.bat、v2.0.55 改成收集器自己問）"""
    if not IS_WIN:
        return None
    try:
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        adv = ctypes.WinDLL('advapi32', use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        adv.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
        adv.GetTokenInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD))
        h = k32.GetCurrentProcess() if pid is None else k32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            tok = wintypes.HANDLE()
            if not adv.OpenProcessToken(h, 0x0008, ctypes.byref(tok)):                                 # TOKEN_QUERY
                return None
            try:
                elev, n = wintypes.DWORD(), wintypes.DWORD()
                if not adv.GetTokenInformation(tok, 20, ctypes.byref(elev), ctypes.sizeof(elev), ctypes.byref(n)):  # TokenElevation
                    return None
                return bool(elev.value)
            finally:
                k32.CloseHandle(tok)
        finally:
            if pid is not None:
                k32.CloseHandle(h)
    except Exception:
        return None


def window_pid(hwnd):
    """視窗是哪個程式的（pid）；查不到 None"""
    if not IS_WIN or not hwnd:
        return None
    try:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value or None
    except Exception:
        return None


def keys_blocked(game_elevated, self_elevated):
    """遊戲用系統管理員權限跑、收集器沒有 → 收不到你在遊戲裡按的鍵"""
    return bool(game_elevated) and self_elevated is False


def _lvl(e):
    return '系統管理員' if e else '一般權限'


def admin_line(game_elevated, self_elevated):
    """v2.0.56：找到遊戲視窗時印一行，看得出收集器收不收得到你在遊戲裡按的鍵（以前只有收不到才印，收得到什麼都沒寫）"""
    if game_elevated is None or self_elevated is None:
        return None
    who = f"遊戲：{_lvl(game_elevated)}、收集器：{_lvl(self_elevated)}"
    if keys_blocked(game_elevated, self_elevated):
        return (f"[權限] {who} → 收不到你在遊戲裡按的鍵（投球的球種鍵、打擊的 A／S／D）。"
                "關掉收集器再開 2_啟動.bat，Windows 問的時候按「是」")
    return f"[權限] {who} → 收得到你在遊戲裡按的鍵"


def self_line(self_elevated):
    """v2.0.56：收集器一開就印自己是不是系統管理員（視窗標題也寫）"""
    if self_elevated is None:
        return None
    if self_elevated:
        return "[權限] 收集器：系統管理員（遊戲用系統管理員權限在跑也收得到你按的鍵）"
    return "[權限] 收集器：一般權限（遊戲用系統管理員權限在跑時，收不到你在遊戲裡按的鍵）"


def set_console_title(text):
    """黑色視窗的標題（工作列也看得到）"""
    if not IS_WIN:
        return
    try:
        ctypes.WinDLL('kernel32').SetConsoleTitleW(str(text))
    except Exception:
        pass


# v2.0.55：收集器自己要求系統管理員權限（2.0.54 放在 2_啟動.bat：fltmc 沒權限時回傳負數，
# 「if not errorlevel 1」當成有權限 → 筆電沒問就開了；cmd 還把一行很長的中文註解讀錯位置）
RELAUNCHED = 75     # 收集器自己重開了（系統管理員／更新完）：2_啟動.bat 看到就直接關這個視窗、不 pause


def _arg(a):
    a = str(a)
    return '"' + a.replace('"', '') + '"' if (not a or any(c in a for c in ' \t&()^|<>')) else a


def admin_params(bat, args=()):
    """cmd /c 的參數：外面再包一層引號（cmd 會拿掉第一個和最後一個引號），路徑有空白、括號（桌機的「(1)」）也不會斷"""
    return '/c ""' + bat + '"' + ''.join(' ' + _arg(a) for a in args) + '"'


def relaunch_as_admin(bat, args=()):
    """用系統管理員權限重開 bat（Windows 會問一次）。開了回傳 True；按「否」、失敗、不是 Windows 回傳 False。"""
    if not IS_WIN:
        return False
    try:
        sh = ctypes.WinDLL('shell32', use_last_error=True)
        sh.ShellExecuteW.restype = ctypes.c_void_p
        sh.ShellExecuteW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                     wintypes.LPCWSTR, ctypes.c_int)
        rc = sh.ShellExecuteW(None, 'runas', os.environ.get('ComSpec') or 'cmd.exe',
                              admin_params(bat, args), os.path.dirname(bat), 1)
        return (rc or 0) > 32       # ≤32 是錯誤（按「否」＝ERROR_CANCELLED／SE_ERR_ACCESSDENIED）
    except Exception:
        return False


def lower_priority():
    if not IS_WIN:
        return
    try:
        BELOW_NORMAL = 0x00004000
        h = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.kernel32.SetPriorityClass(h, BELOW_NORMAL)
        print("[系統] 已降成低於標準優先權（遊戲優先）")
    except Exception:
        pass


def beep(kind="ok"):
    if not IS_WIN:
        return
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_OK if kind == "ok" else winsound.MB_ICONHAND)
    except Exception:
        pass


def scale_regions(w, h):
    """全部照比例換算（舊做法；現在只用在 3D 畫面的區域）"""
    sx, sy = w / BASE_W, h / BASE_H
    out = {}
    for k, (x1, y1, x2, y2) in REGIONS.items():
        out[k] = (int(round(x1 * sx)), int(round(y1 * sy)),
                  int(round(x2 * sx)), int(round(y2 * sy)))
    return out


# ---------------------------------------------------------------
# 版面：UI 固定像素、3D 畫面照比例（2026-12-05）
#   遊戲 UI（記分板、燈號、右下面板、字卡、隊伍欄、TAB）是固定像素大小，貼著畫面角落畫，
#   不管遊戲開 1360×768 還是 1920×1080 都一樣大（記分板框寬都是 331 px）。
#   3D 畫面（球場、好球帶、◎、打者）才會照解析度放大縮小。
#   樣板都在筆電 1360×768 做 → UI 區域用 1360 的位置，換算成「離哪個角多遠」。
#   ui_scale：UI 在這張畫面上的放大倍率。即時遊戲永遠是 1（不管解析度）；
#   影片＝記分板框寬 ÷ 331（實況放大縮小過）。
# ---------------------------------------------------------------
NATIVE_W, NATIVE_H = 1360, 768
UI_ANCHOR = {"scoreboard": "tr", "lights": "tr", "players": "br"}   # t/b＝上/下、l/r＝左/右


def native_box(box, base=(BASE_W, BASE_H)):
    """基準座標的區域 → 1360×768 原尺寸上的位置（跟 scale_regions(1360, 768) 一樣的四捨五入）"""
    sx, sy = NATIVE_W / base[0], NATIVE_H / base[1]
    x1, y1, x2, y2 = box
    return (int(round(x1 * sx)), int(round(y1 * sy)), int(round(x2 * sx)), int(round(y2 * sy)))


def ui_box(nbox, anchor, w, h, ui_scale=1.0):
    """1360×768 原尺寸上的 UI 區域 → 這張畫面上的位置（貼著 anchor 那個角，乘 ui_scale）"""
    s = ui_scale
    x1, y1, x2, y2 = nbox
    if anchor[1] == "r":
        X1, X2 = w - (NATIVE_W - x1) * s, w - (NATIVE_W - x2) * s
    elif anchor[1] == "c":
        X1, X2 = w / 2 - (NATIVE_W / 2 - x1) * s, w / 2 - (NATIVE_W / 2 - x2) * s
    else:
        X1, X2 = x1 * s, x2 * s
    if anchor[0] == "b":
        Y1, Y2 = h - (NATIVE_H - y1) * s, h - (NATIVE_H - y2) * s
    else:
        Y1, Y2 = y1 * s, y2 * s
    cx = lambda v: min(max(int(round(v)), 0), w)
    cy = lambda v: min(max(int(round(v)), 0), h)
    return (cx(X1), cy(Y1), cx(X2), cy(Y2))


def layout(w, h, ui_scale=1.0):
    """這張畫面上各區域的位置：3D（zone、marker）照比例；UI（scoreboard、lights、players）固定像素貼角落。
    1360×768、ui_scale=1 時跟以前的 scale_regions 完全一樣。"""
    out = scale_regions(w, h)
    for k, anchor in UI_ANCHOR.items():
        out[k] = ui_box(native_box(REGIONS[k]), anchor, w, h, ui_scale)
    return out


UI_SCALES = (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5, 3.0)   # Windows 顯示縮放常見的倍率


def detect_ui_scale(frame, score_fn, hints=(), min_score=0.8):
    """看右上記分板在哪個倍率下對得上（score_fn＝sbreader.bo_match）。
    遊戲不支援高 DPI 時，Windows 會把整個遊戲畫面放大（例如 175% → 1920×1080 變 3360×1890），UI 也跟著變大。
    回傳 (倍率, 相似度)；記分板還沒出現（大廳）回傳 (None, 最高分)。1 倍對得上就直接用 1。"""
    h, w = frame.shape[:2]
    nb = native_box(REGIONS["scoreboard"])
    best = (None, 0.0)
    for s in [x for x in hints if x] + list(UI_SCALES):
        x1, y1, x2, y2 = ui_box(nb, "tr", w, h, s)
        c = frame[y1:y2, x1:x2]
        if c.shape[0] < 20 or c.shape[1] < 80:
            continue
        sc = score_fn(c)
        if abs(s - 1.0) < 1e-6 and sc >= min_score:
            return 1.0, sc
        if sc > best[1]:
            best = (s, sc)
    return best if best[1] >= min_score else (None, best[1])


def window_dpi_scale(hwnd):
    """Windows 顯示縮放把這個視窗放大幾倍（遊戲不支援高 DPI、螢幕設 175% → 1.75）。拿不到回傳 None。"""
    if not IS_WIN or not hwnd:
        return None
    try:
        user32.GetDpiForWindow.restype = ctypes.c_uint
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        wdpi = user32.GetDpiForWindow(hwnd)
        mon = user32.MonitorFromWindow(hwnd, 2)
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        f = ctypes.windll.shcore.GetDpiForMonitor
        f.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        if not mon or wdpi <= 0 or f(mon, 0, ctypes.byref(dx), ctypes.byref(dy)) != 0:
            return None
        return round(dx.value / wdpi, 3)
    except Exception:
        return None


def light_min_pixels(ui_scale=1.0):
    """燈號變化門檻：燈是 UI，大小只跟 ui_scale 有關（1360 時跟以前一樣是 12）"""
    area = (NATIVE_W * NATIVE_H) / (BASE_W * BASE_H) * ui_scale * ui_scale
    return max(8, int(LIGHT_MIN_PIXELS * area))


def crop(img, r):
    x1, y1, x2, y2 = r
    return img[y1:y2, x1:x2]


def half(img):
    return cv2.resize(img, (img.shape[1] // 2, img.shape[0] // 2), interpolation=cv2.INTER_AREA)


def zip_dir(src_dir, zip_path):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as z:
        for root, _, files in os.walk(src_dir):
            for f in files:
                p = os.path.join(root, f)
                z.write(p, os.path.relpath(p, os.path.dirname(src_dir)))


# ---------------------------------------------------------------
# 主程式
# ---------------------------------------------------------------
