# -*- coding: utf-8 -*-
"""影片檔當畫面來源（P1-3、P1-4）：讀錄影跟即時遊戲走同一套流程（bbo_collector.run）。

- 時鐘用影片時間：主迴圈 sleep(0.1) 就是「往後看 0.1 秒的影片」，不會真的等；處理多久都不影響讀到哪一格。
  所以跟即時一樣：平常每秒看 10 格、◎ 出現後 1.2 秒每秒 30 格。
- 影片一格一格解碼（cap.grab，不轉圖），只有要看的那格才取出來（cap.retrieve）；往後跳超過 SEEK_GAP 秒才用 seek。
- 版面校正（docs/架構.md 3.2）：在影片前段找右上記分板的 B、O 字，量出 UI 倍率（記分板框寬 ÷ 331）和遊戲在影片裡的範圍。
  - 遊戲剛好填滿畫面（自己的直播 1920×1080 就是 1 倍）：貼右上角試倍率就對得上。
  - 有黑邊、旁邊有聊天室欄：在右上角那塊用樣板比對找 B、O 字的位置 → 推回遊戲右上角，遊戲範圍假設 16:9、上下黑邊一樣寬。
- unix_time 用「影片開始的時間＋影片秒數」：有 yt-dlp 的 .info.json 就用直播開始時間，沒有就用 --epoch，再沒有用檔案時間。
"""
import datetime
import json
import os
import re

import cv2
import numpy as np

from bbo_core import REGIONS, NATIVE_W, native_box, ui_box

SEEK_GAP = 3.0            # 往後跳超過幾秒才 seek（短距離一格一格解比較快也比較準）
CAL_STEP = 2.0            # 版面校正：每幾秒看一張
CAL_MAX = 6 * 3600.0      # 最多找幾秒（整部都可以找）
CAL_STEP_LONG = 10.0      # 找了 1 分鐘還沒看到記分板：改每 10 秒看一張（跳過去用 seek，不用每格解碼）
CAL_ANY_EVERY = 30.0      # 有黑邊／側欄的找法（約 1 秒）多久試一次
CAL_NEED = 3              # 幾張的結果一致才算數
CAL_MIN_SCORE = 0.80      # 記分板 B、O 字的相似度門檻（跟即時 detect_ui_scale 一樣）
SCALE_LO, SCALE_HI = 0.6, 2.2


class VideoClock:
    """影片時間（秒，加上影片開始的 unix 時間）。sleep 只把時間往後撥，不真的等。"""

    def __init__(self, t0):
        self.t = float(t0)

    def time(self):
        return self.t

    def perf_counter(self):
        return self.t       # 主迴圈用它算「這圈花多久」→ 永遠 0，下一圈剛好往後 1/fps 秒

    def sleep(self, d):
        self.t += max(float(d), 0.0)


def parse_time(s):
    """'1:23:45'、'83:45'、'5025'、'5025.5' → 秒"""
    if s is None or s == '':
        return None
    if isinstance(s, (int, float)):
        return float(s)
    parts = [float(p) for p in str(s).strip().split(':')]
    v = 0.0
    for p in parts:
        v = v * 60 + p
    return v


def fmt_time(sec):
    sec = max(0, int(sec))
    return f'{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}'


def video_epoch(path, epoch=None):
    """影片第 0 秒是什麼時候（unix 秒）。回傳 (時間, 來源說明)"""
    if epoch not in (None, ''):
        if isinstance(epoch, (int, float)):
            return float(epoch), 'epoch'
        for f in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y%m%d_%H%M%S', '%Y-%m-%d'):
            try:
                return datetime.datetime.strptime(str(epoch), f).timestamp(), 'epoch'
            except ValueError:
                pass
        raise ValueError(f'看不懂的時間：{epoch}（例：2026-11-30 20:15）')
    base = os.path.splitext(path)[0]
    for info in (base + '.info.json', path + '.info.json'):
        try:
            with open(info, encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        for k in ('release_timestamp', 'timestamp'):    # 直播：開播時間
            if d.get(k):
                return float(d[k]), f'info.json {k}'
        if d.get('upload_date'):
            return datetime.datetime.strptime(d['upload_date'], '%Y%m%d').timestamp(), 'info.json upload_date'
    m = re.search(r'(20\d\d)[-_]?(\d\d)[-_]?(\d\d)[ _-]?(\d\d)?[-_:]?(\d\d)?', os.path.basename(path))
    if m:
        y, mo, d, hh, mm = m.groups()
        try:
            return datetime.datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0)).timestamp(), 'file name'
        except ValueError:
            pass
    return os.path.getmtime(path), 'file time'


# ---------------------------------------------------------------
# 版面校正
# ---------------------------------------------------------------
def _bo_ref():
    import sbreader
    ref = sbreader._templates()['sbo'][0][1][sbreader.BO_ROW:]     # B、O 兩個字（原尺寸，灰階 float32）
    x1, y1 = sbreader.BOX['sbo'][:2]
    # 在 1360×768 畫面上的位置：記分板裁切區（貼右上）＋ sbo 在記分板裡的位置
    nb = native_box(REGIONS['scoreboard'])
    return ref, nb[0] + x1, nb[1] + y1 + sbreader.BO_ROW


def find_ui_fill(frame, lo=SCALE_LO, hi=SCALE_HI):
    """遊戲填滿畫面：貼右上角試倍率（lo～hi）。回傳 (倍率, 相似度)"""
    from sbreader import bo_match
    h, w = frame.shape[:2]
    nb = native_box(REGIONS['scoreboard'])

    def score(s):
        x1, y1, x2, y2 = ui_box(nb, 'tr', w, h, s)
        c = frame[y1:y2, x1:x2]
        if c.shape[0] < 20 or c.shape[1] < 80:
            return 0.0
        return bo_match(c)

    best = max(((score(s), s) for s in np.arange(lo, hi + 1e-6, 0.02)), default=(0.0, None))
    if best[1] is None:
        return None, 0.0
    lo = best[1]
    best = max([best] + [(score(s), s) for s in np.arange(lo - 0.02, lo + 0.021, 0.005)])
    s = round(float(best[1]), 3)
    if abs(s - 1.0) <= 0.011 and score(1.0) >= best[0] - 0.02:
        return 1.0, score(1.0)
    return s, float(best[0])


def find_ui_anywhere(frame):
    """有黑邊／旁邊有別的東西：在畫面上半部用樣板比對找 B、O 字 → (倍率, 遊戲範圍, 相似度)"""
    ref, rx, ry = _bo_ref()
    h, w = frame.shape[:2]
    top = frame[:h // 2, w // 3:]
    g = cv2.cvtColor(top, cv2.COLOR_BGR2GRAY).astype(np.float32)
    def at(s):
        gs = cv2.resize(g, (max(1, int(g.shape[1] / s)), max(1, int(g.shape[0] / s))), interpolation=cv2.INTER_AREA)
        if gs.shape[0] < ref.shape[0] or gs.shape[1] < ref.shape[1]:
            return (0.0, None, None)
        r = cv2.matchTemplate(gs, ref, cv2.TM_CCOEFF_NORMED)
        _, mv, _, loc = cv2.minMaxLoc(r)
        return (float(mv), float(s), loc)

    best = max((at(s) for s in np.arange(SCALE_LO, SCALE_HI + 1e-6, 0.02)), key=lambda x: x[0])
    if best[1] is not None:      # 再細找一次（B、O 字小，倍率差 0.01 位置就差好幾格）
        best = max([best] + [at(s) for s in np.arange(best[1] - 0.02, best[1] + 0.021, 0.005)], key=lambda x: x[0])
    sc, s, loc = best
    if s is None:
        return None, None, 0.0
    bx, by = w // 3 + loc[0] * s, loc[1] * s          # B 字左上角在影片上的位置
    right = bx + (NATIVE_W - rx) * s                    # 遊戲右緣、上緣
    top_y = by - ry * s
    top_y = max(0.0, top_y)
    gh = h - 2 * top_y                                  # 上下黑邊一樣寬
    gw = min(right, gh * 16 / 9)
    rect = (int(round(right - gw)), int(round(top_y)), int(round(right)), int(round(top_y + gh)))
    return round(s, 3), rect, sc


def calibrate_frame(frame, anywhere=True):
    """一張畫面 → (倍率, 遊戲範圍 (x1,y1,x2,y2), 相似度)；找不到記分板回傳 (None, None, 相似度)
    anywhere=False：只試「填滿畫面」（快，約 40 ms）；有黑邊／側欄的找法約 1 秒，大廳很長時不要每張都做"""
    h, w = frame.shape[:2]
    s, sc = find_ui_fill(frame)
    if s is not None and sc >= CAL_MIN_SCORE:
        return s, (0, 0, w, h), sc
    if not anywhere:
        return None, None, sc
    s2, rect, sc2 = find_ui_anywhere(frame)
    if s2 is not None and sc2 >= CAL_MIN_SCORE:
        # 用找到的範圍裁下來再貼右上角確認一次（右緣、上緣差一兩格字就對不準 → 附近都試）
        x1, y1, x2, y2 = rect
        best = (None, 0.0, rect)
        for dx in range(-3, 4):
            for dy in range(-2, 3):
                r2 = (x1, max(0, y1 + dy), min(w, x2 + dx), y2)
                sub = frame[r2[1]:r2[3], r2[0]:r2[2]]
                if not sub.size:
                    continue
                s3, sc3 = find_ui_fill(sub, s2 - 0.04, s2 + 0.04)
                if s3 is not None and abs(s3 - s2) <= 0.05 and sc3 > best[1]:
                    best = (s3, sc3, r2)
        if best[0] is not None and best[1] >= CAL_MIN_SCORE:
            return best[0], best[2], best[1]
    return None, None, max(sc, sc2 or 0.0)


# ---------------------------------------------------------------
# 影片來源
# ---------------------------------------------------------------
class VideoSource:
    """bbo_collector.run 用的畫面來源：grab() 回傳「現在影片時間」那一格（只回遊戲那塊）。"""

    name = 'video'

    def __init__(self, path, start=None, end=None, epoch=None, kind='other', ui_scale=None, rect=None, log=print):
        self.path = path
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise OSError(f'打不開影片：{path}')
        self.fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 0) or 30.0
        n = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.size = (int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        self.duration = n / self.fps if n > 0 else float('inf')
        self.start = max(0.0, parse_time(start) or 0.0)
        self.end = min(parse_time(end) or self.duration, self.duration)
        self.epoch, self.epoch_src = video_epoch(path, epoch)
        self.kind = kind                    # own（自己的直播）／other（別人的影片）
        self.title = os.path.basename(path)
        self.hwnd = 1
        self.ended = False
        self.pos = -1                       # 最後解碼的那一格
        self.frame = None
        self.decoded = self.used = self.seeks = 0
        self.log = log
        self.cal = None
        if ui_scale is None:
            self.cal = self.calibrate()
            ui_scale, rect = self.cal['ui_scale'], self.cal['rect']
        self.ui_scale = float(ui_scale)
        self.rect = tuple(rect) if rect else (0, 0) + self.size
        self.clock = VideoClock(self.epoch + self.start)
        self.stamp = datetime.datetime.fromtimestamp(self.epoch + self.start).strftime('%Y%m%d_%H%M%S')
        self._seek(self.start)

    # 影片時間（秒）
    def vt(self):
        return self.clock.t - self.epoch

    def _seek(self, t):
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * self.fps)))
        self.pos = int(round(t * self.fps)) - 1
        self.frame = None
        self.seeks += 1

    def _read_at(self, t):
        """影片第 t 秒那一格（整張）"""
        idx = int(t * self.fps + 1e-6)
        if idx == self.pos and self.frame is not None:
            return self.frame
        if idx < self.pos or idx - self.pos > SEEK_GAP * self.fps:
            self._seek(t)
        while self.pos < idx - 1:
            if not self.cap.grab():
                return None
            self.pos += 1
            self.decoded += 1
        ok, fr = self.cap.read()
        if not ok:
            return None
        self.pos += 1
        self.decoded += 1
        self.frame = fr
        return fr

    def calibrate(self):
        """找到記分板、3 張倍率一致就定案。前 1 分鐘每 2 秒看一張，之後每 10 秒（直播開頭常在大廳十幾分鐘：
        11/30 那部前 17 分鐘都在大廳，以前只找前 10 分鐘就放棄）；有黑邊／側欄的找法每 30 秒才試一次"""
        t, hits, best = self.start, [], 0.0
        last_any, last_log = -1e9, self.start
        stop = min(self.end, self.start + CAL_MAX)
        while t < stop:
            fr = self._read_at(t)
            if fr is None:
                break
            anywhere = t - last_any >= CAL_ANY_EVERY or bool(hits)
            if anywhere:
                last_any = t
            s, rect, sc = calibrate_frame(fr, anywhere)
            if t - last_log >= 300:
                last_log = t
                self.log(f'[影片] 找記分板中…（{fmt_time(t)}，大廳、選單先跳過）')
            best = max(best, sc)
            if s is not None:
                hits.append((s, rect, sc, t))
                same = [x for x in hits if abs(x[0] - s) <= 0.02 and all(abs(a - b) <= 4 for a, b in zip(x[1], rect))]
                if len(same) >= CAL_NEED:
                    ss = float(np.median([x[0] for x in same]))
                    out = {'ui_scale': round(ss, 3), 'rect': list(rect), 'score': round(min(x[2] for x in same), 3),
                           'at': [round(x[3], 1) for x in same], 'video_size': list(self.size)}
                    self.log(f'[影片] 版面：UI 倍率 {out["ui_scale"]:g}（記分板框寬約 {331 * out["ui_scale"]:.0f} px），'
                             f'遊戲範圍 {rect}，相似度 {out["score"]:.2f}')
                    if out['ui_scale'] < 0.95:
                        self.log('[影片] 注意：倍率小於 1（影片比遊戲小），球速小字可能讀錯')
                    return out
            t += CAL_STEP if (t - self.start < 60 or hits) else CAL_STEP_LONG
        raise RuntimeError(f'找不到記分板，沒辦法校正版面（看了 {fmt_time(self.start)}～{fmt_time(t)}，最高相似度 {best:.2f}）。'
                           f'可以用 --start 指到比賽中的時間，或用 --ui-scale、--rect 手動指定。')

    def grab(self):
        t = self.vt()
        if t >= self.end:
            self.ended = True
            self.hwnd = None
            return None
        fr = self._read_at(t)
        if fr is None:
            self.ended = True
            self.hwnd = None
            return None
        self.used += 1
        x1, y1, x2, y2 = self.rect
        if (x1, y1, x2, y2) != (0, 0) + self.size:
            fr = fr[y1:y2, x1:x2]
        return fr

    def status(self):
        return f'影片 {fmt_time(self.vt())}／{fmt_time(self.end)}'

    def info(self):
        return {'path': os.path.abspath(self.path), 'file': self.title, 'kind': self.kind, 'fps': self.fps,
                'size': list(self.size), 'duration': round(self.duration, 2), 'start': round(self.start, 2),
                'end': round(self.end, 2), 'epoch': round(self.epoch, 3), 'epoch_src': self.epoch_src,
                'ui_scale': self.ui_scale, 'rect': list(self.rect), 'calibration': self.cal,
                'frames_decoded': self.decoded, 'frames_used': self.used, 'seeks': self.seeks}

    def is_foreground(self):
        return True

    def close(self):
        try:
            self.cap.release()
        except Exception:
            pass
