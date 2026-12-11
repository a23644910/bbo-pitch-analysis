# -*- coding: utf-8 -*-
"""
投手卡辨識＋跨場資料庫。
右下面板（基準 1920x1080 的 (1390,905)-(1920,1080)；1360 畫面時 375x124）右半邊是目前投手：
  名字條 (185,54)-(356,75)：SP/RP 標記＋年份＋名字＋天氣圖示；名字條顏色＝卡色（紫、金…）
同一張卡的名字每次畫出來都一樣，所以直接用「名字的白字形狀」當身分證，不用讀中文。
2026-12-03 用第二次實測驗證：一整場分成 謝長亨（金）、17 史博威（紫）。
"""
import csv
import glob
import json
import os
import re
import time

import cv2
import numpy as np

PANEL_W, PANEL_H = 375, 124
NAME_BOX = (210, 56, 334, 73)      # 投手名字（含年份）
BAR_BOX = (185, 54, 356, 75)       # 整條名字條（報告顯示用）
HDR_BOX = (182, 12, 290, 40)       # 「控球 直球 變化」標題的白字，用來確認面板有出現
PAD = 4                            # 比對時允許上下左右偏移幾個像素
MATCH = 0.85                       # 跟已知投手相似度到這個就算同一張
COVER = 0.95                       # 特效干擾時：已知投手的名字字樣有 95% 都出現在畫面上，也算同一張
NEW_AGREE = 0.9                    # 新投手：同一球裡幾次讀到的名字要彼此這麼像
# 玩家（U 編號）才用：筆電（清楚）存的名字 vs 桌機放大（糊）讀到的，同一個人一般比法只有 0.69～0.82 → 會被當新玩家。
# 兩邊都模糊一下再比：同一人 ≥0.91（平均 0.96）、不同人最高 0.91（12/5 兩場，準確度基準私人資料）。
# 只有「一般比法對不到」時才用，而且要夠像、要贏第二名夠多、一般比法也不能太低；對到了就把這次的樣子加成那個玩家的另一個樣板
SOFT_SIGMA = 1.0
SOFT_MATCH = 0.93
SOFT_MARGIN = 0.05
SOFT_RAW = 0.65
MAX_ALTS = 4                       # 每個玩家最多再存幾個樣子（不同電腦／解析度）

_hdr = None


def _hdr_tpl():
    global _hdr
    if _hdr is None:
        t = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tpl_panel_hdr2.png'), 0)
        _hdr = None if t is None else (t > 127).astype(np.float32)
    return _hdr


def _ncc(a, b):
    a = a.astype(np.float32)
    b = b.astype(np.float32)
    if a.shape != b.shape:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    a = a - a.mean()
    b = b - b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else 0.0


def _crop(img, box):
    x1, y1, x2, y2 = box
    return img[y1:y2, x1:x2]


LOSSY_MATCH = 0.92                 # 影片：同一張卡 156/157 次 ≥0.92；只差年份的不同卡（22／24 E.菲利浦斯）0.89
# 糊的影片（12/6 直播：桌機 175% 放大再縮成 1080p 錄的）同一張卡只有 0.82～0.92 → 整條像到 0.82，
# 而且最左邊的年份數字那塊（22 格）也像（≥0.78）才算同一張：同卡 ≥0.75～0.8 以上，22／24 E.菲利浦斯 0.72、07／11 R.貝坦克特 0.48
# 12/6 名字條 79 → 43 張（真的 34 張，其他是滑鼠游標、技能特效擋住），沒有合錯；11/30 只差年份的卡還是分開
LOSSY_LOW = 0.82
LOSSY_YEAR = 0.78
YEAR_W = 22


def _year_sim(mp, ref, loc):
    """名字最左邊 YEAR_W 格（年份數字）在對齊的位置像不像"""
    xs = np.nonzero(ref.sum(axis=0))[0]
    if len(xs) == 0:
        return 0.0
    c0 = int(xs[0])
    lx, ly = loc
    A = mp[ly:ly + ref.shape[0], lx + c0:lx + c0 + YEAR_W].astype(np.float32)
    B = ref[:, c0:c0 + YEAR_W].astype(np.float32)
    if A.shape != B.shape or A.std() == 0 or B.std() == 0:
        return 0.0
    a, b = A - A.mean(), B - B.mean()
    return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))


def _lossy_name_mask(big, inner_box):
    """影片（壓縮過）：名字用亮度分（比名字條底色亮一截的就是字）。
    原本「V>200、S<70」在金色條（P.尼克羅：奶油色字）會斷成碎片，每次形狀都不一樣 → 11/30 整部直播 30 張卡被拆成 191 個編號。"""
    g = cv2.cvtColor(big, cv2.COLOR_BGR2GRAY).astype(np.float32)
    x1, y1, x2, y2 = inner_box
    inner = g[y1:y2, x1:x2]
    bg = float(np.median(inner))
    hi = float(np.percentile(inner, 99))
    if hi - bg < 40:
        return None
    return (g > bg + 0.45 * (hi - bg)).astype(np.uint8)


def read_panel(panel_img, lossy=False):
    """回傳 None（面板沒出現）或 dict(mask, bar, color)
    lossy：影片（壓縮過）→ 標題用寬鬆的門檻，名字用亮度分"""
    im = panel_img
    if im is None or im.size == 0:
        return None
    # 大小不是原尺寸＝Windows 放大過的畫面（字比較糊）：標題白字門檻放寬、模糊一下再比（12/5 桌機 1.75 倍：0.43 → 0.88）
    scaled = im.shape[1] != PANEL_W or im.shape[0] != PANEL_H
    if scaled:
        im = cv2.resize(im, (PANEL_W, PANEL_H), interpolation=cv2.INTER_AREA)
    hb = cv2.cvtColor(_crop(im, HDR_BOX), cv2.COLOR_BGR2HSV)
    tpl = _hdr_tpl()
    # 只比標題白字（背景會跟著球場變，v0.4 第一版就是被背景騙了）
    if tpl is None:
        return None
    if scaled or lossy:
        hw = ((hb[..., 2] > 130) & (hb[..., 1] < 110)).astype(np.float32)
        if hw.sum() < 50 or cv2.matchTemplate(cv2.GaussianBlur(hw, (0, 0), 1), cv2.GaussianBlur(tpl, (0, 0), 1),
                                              cv2.TM_CCOEFF_NORMED).max() < 0.8:
            return None
    else:
        hw = ((hb[..., 2] > 170) & (hb[..., 1] < 70)).astype(np.float32)
        if hw.sum() < 50 or cv2.matchTemplate(hw, tpl, cv2.TM_CCOEFF_NORMED).max() < 0.8:
            return None
    x1, y1, x2, y2 = NAME_BOX
    P = PAD
    big = im[max(0, y1 - P):y2 + P, max(0, x1 - P):x2 + P]
    oy, ox = y1 - max(0, y1 - P), x1 - max(0, x1 - P)
    if lossy:
        mask_pad = _lossy_name_mask(big, (ox, oy, ox + (x2 - x1), oy + (y2 - y1)))
        if mask_pad is None:
            return None
    else:
        hsv = cv2.cvtColor(big, cv2.COLOR_BGR2HSV)
        mask_pad = ((hsv[..., 2] > 200) & (hsv[..., 1] < 70)).astype(np.uint8)
    mask = mask_pad[oy:oy + (y2 - y1), ox:ox + (x2 - x1)]
    if mask.sum() < 10:
        return None
    bar = _crop(im, BAR_BOX).copy()
    return {'mask': mask, 'mask_pad': mask_pad, 'bar': bar, 'color': bar_color(bar)}


def bar_color(bar):
    """名字條的底色（BGR）。取中間、避開白字和左邊 SP/RP 黑框、上下邊框
    （12/4：陳毅信黑卡的條有金色外框，以前取最上面兩行，被認成藍）"""
    h, w = bar.shape[:2]
    reg = bar[3:max(4, h - 3), 30:max(31, w - 25)]
    hsv = cv2.cvtColor(reg, cv2.COLOR_BGR2HSV)
    keep = ~((hsv[..., 1] < 70) & (hsv[..., 2] > 170))
    px = reg[keep] if keep.sum() >= 20 else reg.reshape(-1, 3)
    return [int(v) for v in np.median(px.reshape(-1, 3), axis=0)]


def color_name(bgr):
    b, g, r = bgr
    hsv = cv2.cvtColor(np.uint8([[bgr]]), cv2.COLOR_BGR2HSV)[0, 0]
    h, s, v = int(hsv[0]), int(hsv[1]), int(hsv[2])
    if v < 100:          # 黑卡的條是很深的藍黑色（亮度約 60）；其他卡色亮度都在 180 以上
        return '黑'
    if s < 50:
        return '灰'
    if 125 <= h <= 160:
        return '紫'
    if 15 <= h <= 35:
        return '金'
    if 10 <= h < 15:
        return '橙'
    if h < 10 or h > 165:
        return '紅'
    if 35 < h <= 85:
        return '綠'
    if 85 < h < 125:
        return '藍'
    return '?'


class PitcherDB:
    """資料夾結構：
       pitchers.json        id → 資料（名字可以自己填）
       pitchers/<id>_mask.png、<id>_bar.png
       all_pitches.csv      所有比賽的每一球
    """

    def __init__(self, folder, prefix='P'):
        self.folder = folder
        self.prefix = prefix
        os.makedirs(os.path.join(folder, 'pitchers'), exist_ok=True)
        self.meta_path = os.path.join(folder, 'pitchers.json')
        self.meta = {}
        if os.path.exists(self.meta_path):
            with open(self.meta_path, encoding='utf-8') as f:
                self.meta = json.load(f)
        self.soft = prefix in ('U', 'S')   # 玩家名字（2v2 隊伍欄、1v1 記分板）：跨電腦／解析度也要認得（見 SOFT_*）
        self.lossy = False          # 影片：名字用亮度分、門檻 LOSSY_MATCH（set_lossy）
        self.match_th = MATCH
        self.refs = {}
        self.alts = {}              # pid → [另外存的樣子]（pitchers/<id>_alt<n>_mask.png）
        self.last_soft = None       # 上一次 match 是不是用模糊比法對到的（identify 用來加樣板）
        for pid in self.meta:
            p = os.path.join(folder, 'pitchers', f'{pid}_mask.png')
            if os.path.exists(p):
                m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
                if m is not None:
                    self.refs[pid] = (m > 127).astype(np.uint8)
            for n in range(1, MAX_ALTS + 1):
                p = os.path.join(folder, 'pitchers', f'{pid}_alt{n}_mask.png')
                if not os.path.exists(p):
                    break
                m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
                if m is not None:
                    self.alts.setdefault(pid, []).append((m > 127).astype(np.uint8))

    def set_lossy(self, on=True):
        """影片的投手卡資料庫：名字遮罩用亮度分（read_panel lossy），同一張卡的門檻提高到 0.92"""
        self.lossy = bool(on)
        self.match_th = LOSSY_MATCH if on and self.prefix == 'P' else MATCH

    def _masks(self, pid):
        return ([self.refs[pid]] if pid in self.refs else []) + self.alts.get(pid, [])

    def match(self, reading):
        mp = reading['mask_pad'].astype(np.float32)
        self.last_soft = None
        best = (None, 0.0)
        best_loc = None
        cover = []
        raw = {}
        for pid, ref in self.refs.items():
            r = ref.astype(np.float32)
            if mp.shape[0] < r.shape[0] or mp.shape[1] < r.shape[1] or r.std() == 0:
                continue
            res = cv2.matchTemplate(mp, r, cv2.TM_CCOEFF_NORMED)
            _, s, _, loc = cv2.minMaxLoc(res)
            s = float(s)
            if s > best[1]:
                best_loc = (pid, r, loc)
            for a in self.alts.get(pid, []):
                a = a.astype(np.float32)
                if mp.shape[0] >= a.shape[0] and mp.shape[1] >= a.shape[1] and a.std() > 0:
                    s = max(s, float(cv2.matchTemplate(mp, a, cv2.TM_CCOEFF_NORMED).max()))
            raw[pid] = s
            if s > best[1]:
                best = (pid, s)
            # 名字字樣有沒有「完整出現」（技能特效的光點會多出很多白點，讓相似度掉下去）
            ov = cv2.matchTemplate(mp, r, cv2.TM_CCORR)
            cnt = cv2.matchTemplate(mp, np.ones_like(r), cv2.TM_CCORR)
            i = np.unravel_index(int(ov.argmax()), ov.shape)
            n = float(r.sum())
            if n >= 40:
                cover.append((float(ov[i]) / n, float(cnt[i]) / n, pid))
        if self.lossy and self.prefix == 'P' and LOSSY_LOW <= best[1] < self.match_th and best_loc and best_loc[0] == best[0]:
            if _year_sim(mp, best_loc[1], best_loc[2]) >= LOSSY_YEAR:
                return best[0], self.match_th
        if best[1] < self.match_th and cover:
            cover.sort(reverse=True)
            rec, extra, pid = cover[0]
            second = cover[1][0] if len(cover) > 1 else 0.0
            if rec >= COVER and second < 0.7 and extra <= 3.0:
                return pid, self.match_th
        if best[1] < self.match_th and self.soft and raw:
            sp = self._soft_match(mp, raw)
            if sp:
                self.last_soft = sp
                return sp, self.match_th
        return best

    def _soft_match(self, mp, raw):
        """一般比法對不到時：兩邊都模糊再比（只看一般比法 ≥ SOFT_RAW 的候選）"""
        mb = cv2.GaussianBlur(mp, (0, 0), SOFT_SIGMA)
        sc = []
        for pid, s_raw in raw.items():
            if s_raw < SOFT_RAW - 0.15:   # 差太多的不用算（省時間）；第二名也要算到，所以門檻放低一點
                continue
            best = 0.0
            for m in self._masks(pid):
                b = cv2.GaussianBlur(m.astype(np.float32), (0, 0), SOFT_SIGMA)
                if mb.shape[0] >= b.shape[0] and mb.shape[1] >= b.shape[1] and b.std() > 0:
                    best = max(best, float(cv2.matchTemplate(mb, b, cv2.TM_CCOEFF_NORMED).max()))
            sc.append((best, pid))
        if not sc:
            return None
        sc.sort(reverse=True)
        top, pid = sc[0]
        second = sc[1][0] if len(sc) > 1 else 0.0
        if top >= SOFT_MATCH and top - second >= SOFT_MARGIN and raw[pid] >= SOFT_RAW:
            return pid
        return None

    def add_alt(self, pid, reading):
        """模糊比法認出來的：這次的樣子存成這個玩家的另一個樣板（下次一般比法就對得到）。刪掉 _alt 檔就回復"""
        lst = self.alts.setdefault(pid, [])
        if len(lst) >= MAX_ALTS:
            return False
        m = reading['mask'].astype(np.uint8)
        lst.append(m)
        n = len(lst)
        cv2.imencode('.png', m * 255)[1].tofile(os.path.join(self.folder, 'pitchers', f'{pid}_alt{n}_mask.png'))
        meta = self.meta.get(pid)
        if meta is not None:
            meta.setdefault('alts', []).append(time.strftime('%Y-%m-%d %H:%M'))
            self.save()
        print(f'[玩家] {pid} 多存一個樣子（模糊比對認出來的，第 {n} 個）')
        return True

    def add(self, reading):
        n = 1 + max([int(k[1:]) for k in self.meta] or [0])
        pid = f'{self.prefix}{n:04d}'
        self.refs[pid] = reading['mask']
        self.meta[pid] = {'name': '', 'color': color_name(reading['color']) if self.prefix == 'P' else '',
                          'first_seen': time.strftime('%Y-%m-%d %H:%M'), 'games': [], 'pitches': 0}
        d = os.path.join(self.folder, 'pitchers')
        cv2.imencode('.png', reading['mask'] * 255)[1].tofile(os.path.join(d, f'{pid}_mask.png'))
        cv2.imencode('.png', reading['bar'])[1].tofile(os.path.join(d, f'{pid}_bar.png'))
        self.save()
        return pid

    def identify(self, readings):
        """一球裡讀到的幾次名字 → (pid, 是不是新的)。都對不到又彼此一致才建新的。"""
        if not readings:
            return None, False
        best = (None, 0.0)
        soft = None
        for r in readings:
            pid, s = self.match(r)
            if s > best[1] or (s == best[1] and soft and not self.last_soft):
                best = (pid, s)
                soft = r if self.last_soft else None
        if best[1] >= self.match_th:
            if soft is not None:
                self.add_alt(best[0], soft)
            return best[0], False
        if len(readings) >= 2:
            # 找跟其他次最一致的那一次
            scores = []
            for i, r in enumerate(readings):
                agree = [_ncc(r['mask'], o['mask']) for j, o in enumerate(readings) if j != i]
                scores.append((float(np.median(agree)), i))
            sc, i = max(scores)
            if sc >= NEW_AGREE:
                return self.add(readings[i]), True
        return None, False

    def note_game(self, pid, game_id, n_pitches):
        m = self.meta.get(pid)
        if m is None:
            return
        if game_id not in m['games']:
            m['games'].append(game_id)
        m['pitches'] = int(m.get('pitches', 0)) + n_pitches
        m['last_seen'] = time.strftime('%Y-%m-%d %H:%M')

    def save(self):
        # 磁碟上有、記憶體裡沒有的名字留著：收集器開著的時候，Gemini 判讀（engine/judge.py，v2.0.57）可能剛幫
        # 新的投手卡／玩家取了名字（寫進同一個 pitchers.json），不能被這次存檔蓋掉
        try:
            with open(self.meta_path, encoding='utf-8') as f:
                disk = json.load(f)
            for pid, m in self.meta.items():
                d = disk.get(pid) if isinstance(disk, dict) else None
                if isinstance(d, dict) and d.get('name') and not m.get('name'):
                    for k in ('name', 'name_by', 'name_at'):
                        if k in d:
                            m[k] = d[k]
        except (OSError, ValueError, AttributeError):
            pass
        tmp = self.meta_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.meta, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.meta_path)

    def append_game(self, game_id, rows, fields):
        """把一場的每一球加進 all_pitches.csv（同一場以前放過就換掉）。欄位取聯集，舊場次的欄位不會錯位。
        整個檔重寫到暫存檔再換掉，不用「附加」：2026-12-09 雲端硬碟（I:）上先整個重寫、馬上再附加，
        附加的第一段（8 KB、38 球）被寫到檔案中間，蓋掉 12/3 那場 39 球。寫之前先檢查／修一次（repair_all_pitches）。"""
        path = os.path.join(self.folder, 'all_pitches.csv')
        try:
            repair_all_pitches(self.folder)
        except Exception as e:
            print(f'[資料庫] all_pitches.csv 檢查失敗：{e}')
        head, old = ['game'] + list(fields), []
        if os.path.exists(path):
            oh, old, _ = read_all_pitches(path)
            head = oh + [k for k in head if k not in oh]
        old = [r for r in old if r.get('game') != game_id]
        write_csv_atomic(path, head, old + [dict(r, game=game_id) for r in rows])


GAME_ID = re.compile(r'^bbo_\w+$')


def read_all_pitches(path):
    """all_pitches.csv → (欄位, 每一球, 壞掉的行)。壞掉的行＝檔案被寫壞時留下的半行（場次名稱不對、idx 不是數字、欄位太多）"""
    with open(path, encoding='utf-8-sig', newline='') as f:
        rd = csv.DictReader(f)
        head = list(rd.fieldnames or [])
        rows, bad = [], []
        for r in rd:
            if None in r or not GAME_ID.match(r.get('game') or '') or not str(r.get('idx') or '').isdigit():
                bad.append(r)
            else:
                rows.append(r)
    return head, rows, bad


def write_csv_atomic(path, head, rows, tries=2):
    """整個檔寫到旁邊的暫存檔、寫完再一次換掉，寫完讀回來數一下筆數（雲端硬碟上不要用附加）"""
    for k in range(tries):
        tmp = path + '.tmp'
        with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=head, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        with open(path, encoding='utf-8-sig', newline='') as f:
            n = sum(1 for _ in csv.DictReader(f))
        if n == len(rows):
            return True
        print(f'[資料庫] {os.path.basename(path)} 寫完讀回來 {n} 筆，應該是 {len(rows)} 筆' + ('，再寫一次' if k + 1 < tries else ''))
        time.sleep(1.0)
    return False


def _merge_maps(folder):
    """整理玩家（tools/merge_players.py）留下的備份：[(時間, 備份的 all_pitches.csv, 之後要換的編號 {舊: 新})]，舊的在前。
    2v2（players\\）和 1v1（players1v1\\，2.0.30 起）同一次整理的合成一筆"""
    by = {}
    for sub in ('players', 'players1v1'):
        for d in glob.glob(os.path.join(folder, sub, '_merged_*')):
            stamp = os.path.basename(d)
            logp = os.path.join(d, 'merge_log.json')
            mp = {}
            if os.path.exists(logp):
                try:
                    with open(logp, encoding='utf-8') as f:
                        mp = json.load(f).get('mapping') or {}
                except (OSError, ValueError):
                    mp = {}
            if stamp in by:
                by[stamp][2].update(mp)
            else:
                by[stamp] = (stamp, os.path.join(d, 'all_pitches.csv'), dict(mp))
    return [by[k] for k in sorted(by)]


def _remap(r, maps):
    for _, _, mp in maps:
        for c in ('pitcher_player', 'batter_player'):
            if r.get(c) in mp:
                r[c] = mp[r[c]]
    return r


def _restore_sources(folder, games, captures):
    """少掉的球可以從哪裡補：這台電腦的 captures\\<場次>\\pitches.csv（那場自己的紀錄），
    再來是整理玩家的備份（換成合併後的玩家編號）。回傳 {(game, idx): row}，先找到的優先"""
    src = {}
    maps = _merge_maps(folder)
    for g in games:
        base = g if os.path.isdir(os.path.join(captures, g)) else re.sub(r'_\d+$', '', g)
        # 那場自己的紀錄是整理玩家之前記的：之後的每一次合併都要換（_merged_<時間> 跟 bbo_<時間> 比先後）
        later = [m for m in maps if m[0][len('_merged_'):] > base[len('bbo_'):]]
        p = os.path.join(captures, base, 'pitches.csv')
        if not os.path.exists(p):
            continue
        try:
            with open(p, encoding='utf-8-sig', newline='') as f:
                rs = [r for r in csv.DictReader(f) if None not in r]
        except OSError:
            continue
        for gid, part in split_games(rs, base):
            if gid == g:
                for r in part:
                    src.setdefault((g, str(r.get('idx'))), _remap(dict(r, game=g), later))
    for i, (_, p, _) in enumerate(maps):
        if not os.path.exists(p):
            continue
        try:
            _, rs, _ = read_all_pitches(p)
        except OSError:
            continue
        for r in rs:
            if r['game'] not in games:
                continue
            r = _remap(dict(r), maps[i:])        # 這份備份之後的每一次合併都要換
            src.setdefault((r['game'], r['idx']), r)
    return src


def repair_all_pitches(folder, captures=None, apply=True):
    """all_pitches.csv 健康檢查：① 壞掉的半行拿掉 ② 同一場同一球重複的只留一筆 ③ 一場中間少掉的球（idx 有缺口）
    從 captures\\<場次>\\pitches.csv 或整理玩家的備份補回來 ④ 每場照時間排好。
    有要改的、apply=True 才寫（先備份成 all_pitches.bak_<時間>.csv）。回傳 {'bad', 'dup', 'restored', 'missing', 'changed'}"""
    import paths
    path = os.path.join(folder, 'all_pitches.csv')
    out = {'bad': 0, 'dup': 0, 'restored': 0, 'missing': {}, 'changed': False}
    if not os.path.exists(path):
        return out
    head, rows, bad = read_all_pitches(path)
    out['bad'] = len(bad)
    seen, uniq = set(), []
    for r in rows:
        k = (r['game'], r['idx'])
        if k in seen:
            out['dup'] += 1
            continue
        seen.add(k)
        uniq.append(r)
    idx = {}
    for r in uniq:
        idx.setdefault(r['game'], set()).add(int(r['idx']))
    gaps = {g: [i for i in range(min(s), max(s)) if i not in s] for g, s in idx.items()}
    gaps = {g: v for g, v in gaps.items() if v}
    if gaps:
        src = _restore_sources(folder, set(gaps), captures or paths.CAPTURES)
        for g, miss in gaps.items():
            left = []
            for i in miss:
                r = src.get((g, str(i)))
                if r is None:
                    left.append(i)
                else:
                    uniq.append(r)
                    out['restored'] += 1
            if left:
                out['missing'][g] = left
    # 只是順序亂（例如重新整理過的場次排在最後）不算要修；有要修的才順便照時間排
    out['changed'] = bool(out['bad'] or out['dup'] or out['restored'])
    if out['changed'] and apply:
        first = {}
        for r in uniq:
            try:
                t = float(r.get('unix_time') or 0)
            except ValueError:
                t = 0.0
            if t and (r['game'] not in first or t < first[r['game']]):
                first[r['game']] = t
        order = sorted(uniq, key=lambda r: (first.get(r['game'], 0.0), r['game'], int(r['idx'])))
        import shutil
        bk = os.path.join(folder, f'all_pitches.bak_{time.strftime("%Y%m%d_%H%M%S")}.csv')
        shutil.copy(path, bk)
        write_csv_atomic(path, head, order)
        miss = sum(len(v) for v in out['missing'].values())
        print(f'[資料庫] all_pitches.csv 修好了：拿掉壞掉的 {out["bad"]} 行、重複 {out["dup"]} 筆，補回 {out["restored"]} 球'
              + (f'，還少 {miss} 球（{"、".join(out["missing"])}：那場的紀錄在另一台電腦）' if miss else '')
              + f'。原本的檔備份在 {os.path.basename(bk)}')
    return out


def split_games(rows, base_id):
    """一次開著打了好幾場：依 game_no 分開，編號 bbo_xxx_1、bbo_xxx_2…；只有一場就用原本的名字。"""
    nos = []
    for r in rows:
        n = str(r.get('game_no') or '1')
        if n not in nos:
            nos.append(n)
    if len(nos) <= 1:
        return [(base_id, list(rows))]
    return [(f'{base_id}_{n}', [r for r in rows if str(r.get('game_no') or '1') == n]) for n in nos]


def cpu_players(folder):
    """標成電腦的玩家（pitchers.json 裡 "cpu": true）"""
    out = set()
    for sub in ('players1v1', 'players'):
        p = os.path.join(folder, sub, 'pitchers.json')
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                for k, v in json.load(f).items():
                    if v.get('cpu'):
                        out.add(k)
    return out


def is_cpu_game(rows, cpus):
    """對手（你打擊時投球的人、你投球時打擊的人）是電腦 → 電腦場"""
    opp = [r.get('pitcher_player') for r in rows if r.get('pitcher_side') == 'opp'] + \
          [r.get('batter_player') for r in rows if r.get('pitcher_side') in ('me', 'mate')]
    opp = [x for x in opp if x]
    return bool(opp) and sum(x in cpus for x in opp) >= 0.5 * len(opp)


class PitcherTracker:
    """一直盯著右下面板（不只投球那一下），記住「現在投手是誰」。
    面板常在投球動畫時消失，所以每 0.5 秒讀一次；換半局就清掉（換另一隊投）。"""

    def __init__(self, db, every=0.5):
        self.db = db
        self.every = every
        self.last_read = 0.0
        self.current = None
        self.half_key = None
        self.pending = []
        self.prev = None          # 上一個半局的投手
        self.changed_at = 0.0

    STALE = 8.0  # 換半局後幾秒內，面板可能還是上一個半局的投手

    def update(self, now, panel_img, half_key):
        # 只看上／下有沒有換：局數字偶爾會讀錯（6 讀成 8），不能因為這樣就把投手清掉；讀不到也不算換
        h = half_key[1] if isinstance(half_key, tuple) else half_key
        if h is not None and h != self.half_key:
            self.half_key = h
            if self.current:
                self.prev = self.current
            self.current = None
            self.pending = []
            self.changed_at = now
        if now - self.last_read < self.every:
            return self.current
        self.last_read = now
        r = read_panel(panel_img, lossy=self.db.lossy)
        if r is None:
            return self.current
        pid, s = self.db.match(r)
        th = self.db.match_th
        if s >= th and pid == self.prev and now - self.changed_at < self.STALE:
            return self.current  # 還是上半局的投手，先不算
        if s >= th:
            self.current = pid
            self.pending = []
            return pid
        self.pending.append(r)
        self.pending = self.pending[-4:]
        if len(self.pending) >= 2:
            pid, _ = self.db.identify(self.pending)
            if pid:
                self.current = pid
                self.pending = []
        return self.current
