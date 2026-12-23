# -*- coding: utf-8 -*-
"""觀戰（v2.0.81；使用者 12/22：遊戲開放觀戰系統，想拿來分析別人的對戰）。

觀戰的畫面跟自己比賽一樣（記分板、隊伍欄、字卡、藍圈、投打卡、TAB 都在），只多一個記號：**左下角 Camera、Time 右邊的
望遠鏡「View」按鈕**。12/21 直播觀戰 7 分鐘：進場後到畫面淡出前每半秒看一次，717 次最低 0.91；
自己比賽的整張畫面 48 張（桌機 24、筆電 24）最高 0.43。UI 固定像素、貼左下角，1360 和 1920 畫面位置一樣，Windows 放大的畫面乘 ui_scale。

    seen(畫面, ui_scale) → True／False（這一格看不看得到 View）
    State.update(現在, 看不看得到) → 進觀戰／離開觀戰的那一刻回傳 True（State.on＝現在是不是在觀戰）
    is_watch(同一場的球) → 這場是觀戰的

觀戰的球 `pitcher_side` 寫 SIDE（'watch'）：不是對手投的、也不是你們投的 → 你的打擊、按鍵、猜球、預測、建議框、習慣都不會算到
（那些只認 opp／me／mate／空白）。不放進 all_pitches.csv，放 SQLite（store，來源 watch／video_watch），只有「對手檔案」會去拿。
"""
import os

import cv2
import numpy as np

SIDE = 'watch'
ICON = (463, 43, 26, 26)     # View 按鈕：左上角離左邊 463、離下邊 43，寬 26、高 26（固定像素）
PAD = 4                      # 位置差幾像素內都找
MATCH = 0.7                  # 灰階相似度
EVERY = 1.0                  # 收集器多久看一次（秒；球不在飛、比賽中），一次約 0.05 ms
ON_N = 2                     # 連續看到幾次＝在觀戰
OFF_N = 5                    # 記分板（或 TAB）看得到、卻連續幾次沒看到 View＝離開觀戰（自己的比賽開始了）
_TPL = None


def _tpl():
    global _TPL
    if _TPL is None:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'view_icon.png')
        _TPL = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    return _TPL


def score(frame, ui_scale=1.0):
    if frame is None or frame.ndim != 3:
        return 0.0
    s = float(ui_scale or 1.0)
    h, w = frame.shape[:2]
    x, up, bw, bh = ICON
    x0, x1 = int(round((x - PAD) * s)), int(round((x + bw + PAD) * s))
    y0, y1 = h - int(round((up + PAD) * s)), h - int(round((up - bh - PAD) * s))
    if y0 < 0 or x1 > w:
        return 0.0
    g = cv2.cvtColor(np.ascontiguousarray(frame[y0:y1, x0:x1, :3]), cv2.COLOR_BGR2GRAY)
    if abs(s - 1.0) > 0.01:
        g = cv2.resize(g, (bw + 2 * PAD, bh + 2 * PAD), interpolation=cv2.INTER_AREA)
    if g.std() < 5:
        return 0.0            # 一整片同一個顏色（黑畫面、選單）：相似度沒有意義
    return float(cv2.matchTemplate(g, _tpl(), cv2.TM_CCOEFF_NORMED).max())


def seen(frame, ui_scale=1.0):
    return score(frame, ui_scale) >= MATCH


class State:
    def __init__(self):
        self.on = False
        self.n = 0              # 連續幾次跟現在的狀態不一樣

    def update(self, is_seen):
        """每次看一格（記分板或 TAB 看得到的時候才看）→ 狀態換了回傳 True"""
        if bool(is_seen) == self.on:
            self.n = 0
            return False
        self.n += 1
        if self.n < (OFF_N if self.on else ON_N):
            return False
        self.on, self.n = not self.on, 0
        return True


def is_watch(rows):
    """同一場的球 → 是不是觀戰（一半以上標觀戰）"""
    n = sum(1 for r in rows if r.get('pitcher_side') == SIDE)
    return n > 0 and n * 2 >= len(rows)


def own(rows):
    """拿掉觀戰的球"""
    return [r for r in rows if r.get('pitcher_side') != SIDE]
