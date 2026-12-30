# -*- coding: utf-8 -*-
"""
BBO 逐球紀錄（分析系統 v2；版本號看程式資料夾的 version.json）

v2.0：搬進 GitHub（a23644910/bbo-pitch-analysis），資料放 data\\，手機網頁可以一鍵更新。

v0.4：認出每一球是哪一張投手卡（右下面板的名字條），跨場累積到 db 資料夾，
      打完除了這場的摘要，也會更新「投手卡資料庫」報告（db\\report.html）。

v0.3：

比賽中自動記錄每一球，打完自動產生賽後摘要網頁：
  - 球數（S/B/O）、局數、上／下半、比分、天氣、風（讀右上記分板）
  - 結果（好球／壞球／擊到）、球種、球速（讀字卡）
  - 位置（字卡旁的 ◎／⊗ 標記 → 好球帶九宮格或帶外）
  - 誰在投（看記分板哪一行反藍＋你的名字在哪一行）
  - TAB 改成看畫面判斷（v0.2 用鍵盤偵測，遊戲在前面時收不到）

用法：雙擊「2_啟動.bat」，再開遊戲。打完把遊戲關掉，程式會自己收尾（或切回黑色視窗按 F10／Ctrl+C）。
產出：data\\captures\\bbo_日期_時間\\pitches.csv、report.html（自動用瀏覽器打開）
"""

import paths

VERSION = paths.version()

import argparse
import collections
import sys
import csv
import datetime
import json
import os
import time

import cv2
import numpy as np

import bbo_core
from bbo_core import (BASE_W, BASE_H, REGIONS, CONFIRM, IS_WIN,
                      GameSource, ScreenSource, Writer, ChangeDetector, MarkDetector, Hotkeys,
                      color_mask, find_rings, find_xmarks, set_dpi_aware, lower_priority, beep,
                      layout, light_min_pixels, detect_ui_scale, crop, zip_dir)
from sbreader import read_scoreboard, bo_match
from cardreader import read_card, reread_speed, is_tab_screen, set_new_names_path
from report import make_report
from pitcherdb import PitcherDB, PitcherTracker, split_games, cpu_players, is_cpu_game
from teams import TeamTracker, pitching_row, batting_row, fill_multi
from sbnames import NameTracker
from stance import batter_hand
import batbox
import movement
import outcome
import charge
import tabcards
import bases
import watch
from dbreport import make_db_report

# 好球帶（基準 1920x1080）。2026-12-03 用 146 顆好壞球的標記位置重新擬合：
# 壞球（沒揮、在帶外）46 顆只有 4 顆落在框內，好球 100 顆有 98 顆在框內。
ZONE_BOX = (864, 751, 1057, 901)
CELLS = ['上左', '上中', '上右', '中左', '中中', '中右', '下左', '下中', '下右']

PITCH_WINDOW = 2.6      # ◎ 出現後幾秒內找字卡
CARD_START = 0.2        # ◎ 出現後多久開始找字卡
DUP_SEC = 4.0           # 同一張字卡（結果＋球種＋球速一樣）這麼短時間內又出現 → 同一球，不重複記。
#                         以前是 6 秒：同一球再出現都在 1.7～3.5 秒（換鏡頭、打出去之後），但真的兩球最近只隔 4.4 秒，
#                         而很多球種球速每次都一樣（羅曼V2 169.4、AP卡特球 157.8）→ 連續兩顆一樣的被當成重複（12/8 直播 2.0.19 少 2 球）
NEW_PITCH_GAP = 1.5     # 兩球的 ◎ 至少隔幾秒
# 壞球的 ⊗ 補記（v2.0.64，P1-6 漏球基準）：壞球只有球在飛的時候有藍圈（落地變紅色 ⊗），桌機放大畫面每秒 5 張常常剛好沒看到 →
# 12/5～12/10 九場比賽當下漏了 24 球（直播有、前後球數證明真的漏了），23 球是壞球。⊗ 出現、這段時間沒有開過一球 → 補開一球。
STALE_SB = 30.0         # 記分板這麼久沒看到、也沒有 TAB 開著：沒讀到字卡的不算一球（v2.0.81：比賽結束後的畫面記成「被打出去」的假球）
X_LATE_GAP = 4.0        # 上一球開始後這麼久才算（⊗ 約在藍圈後 0.8 秒出現、停 2～4 秒；兩球最近隔 6 秒）
X_BACK = 0.8            # 補開的一球時間往前推（⊗ 比藍圈晚出現）
# v2.0.66：12/10 直播用每秒 5 張重跑（桌機比賽當下那種速度）：⊗ 補開 12 次只有 1 次是真的壞球，11 次是打者腳邊的火焰特效
# （技能，投手出手前 1～3.5 秒；看起來也像紅圈＋中間有東西）→ 沒讀到字卡就記成「被打出去」，還把下一球的集氣條、◎ 前的藍圈清掉。
# 12/14 晚上桌機比賽當下 3 場（2.0.65）也一樣：補開 23 次，讀到字卡的 5 次都是真的球（壞球 4、好球 1——那顆好球的藍圈也漏了），
# 沒字卡的 18 次是別的紅色東西（球場上固定位置的、打者腳邊的）。
# 現在補開的球要讀到字卡才記；補開的球不擋下一球的 ◎、不清集氣條（見 PitchTracker.busy、ring_start_ok）。
BURST_SEC = 1.2         # ◎ 出現後這段時間畫面讀快一點，記藍圈的移動路線
BOX_FROM, BOX_TO, BOX_STEP = 0.2, 1.0, 0.09   # 打擊框：◎ 出現後這段時間找（打出去在 0.3～0.5 秒，框停約半秒）
BURST_FPS = 30
# 藍圈整條路線（v2.0.43，P5-0）：藍圈在好球帶附近（marker 區）之前就會出現 → 每一圈也在投手丘到本壘那一大塊（movement.TRACK_ROI，
# 跳像素找，約 1 ms）找藍圈；看到了（◎ 還沒出現）就先讀快一點，那段也記進 tracks_full.jsonl
KEY_BEFORE, KEY_AFTER = 0.6, 1.0   # 你按的揮棒鍵（A／S／D）：◎ 出現前後這段時間的第一個算這一球的（v2.0.45）
KEY_FIELDS = ('key_swing', 'key_t', 'key_dt', 'key_n', 'key_pitch', 'key_hold', 'key_rel')
PITCH_KEYS = ('w', 'a', 's', 'd', 'x', 'z', 'c')   # 你投球：哪個鍵（球種）、按住多久（集氣）、什麼時候放開（出手）
PKEY_BEFORE, PKEY_AFTER = 6.0, 0.5   # 12/10 直播：放開鍵（出手）約在 ◎ 前 2～2.5 秒，按住最多 1 秒多
SUG_FIELDS = ('sug_box', 'sug_mode', 'sug_pct', 'sug_cover', 'sug_why', 'sug_zone')   # 這一球投之前手機顯示的建議（v2.0.76；手機有開才有）
CHARGE_FIELDS = ('pit_charge', 'pit_charge_t')   # 畫面上的集氣條（v2.0.46）：集了幾成、最後看到的時間（距 ◎ 幾秒，約＝出手）
CHARGE_BEFORE, CHARGE_GAP = 6.0, 0.3
CHARGE_MIN = 0.08                    # 條放開後還留一小截藍色（約 0.05）：不算
EARLY_SEC = 0.8         # 最後一次在大範圍看到藍圈後，這麼久還沒有 ◎ 就不再讀快
EARLY_KEEP = 1.0        # ◎ 出現時，往前留幾秒的藍圈位置
EARLY_STATIC = 2.0      # 一直都看得到（不是球）超過這麼久就不理它（不讓收集器一直讀快）
PRE_FRAMES = 8          # ◎ 出現前保留幾張畫面（看打者左右打、診斷用）
TAB_HAND_AFTER, TAB_HAND_UNTIL = 0.25, 1.5   # 按下 TAB 後多久讀投手左右投（等卡片出來）、讀不到最多試到幾秒
DIAG_PITCHES = 15       # 每場前幾球把投球過程的畫面存下來（給 Claude 研究軌跡）
DIAG_BOX = (480, 300, 1440, 1080)   # 存的範圍（1920x1080 座標）：投手到本壘
SB_EVERY = 1.0          # 每幾秒讀一次記分板（燈號一變也會讀）
GAME_GONE_STOP = 15     # 遊戲視窗消失幾秒後自動收尾
IDLE_AFTER = 30.0       # 這麼久沒看到記分板也沒有 TAB → 當作在大廳、選單
IDLE_PERIOD = 0.5       # 影片：那時每幾秒看一格
LIVE_IDLE_PERIOD = 1.0  # 即時（v2.0.61）：大廳、選單每秒只截 1 張（以前照常每秒 5～10 張；桌機 4K 放大畫面每張 12 ms＋處理 29 ms，
#                         使用者 12/14：開收集器＋直播，動滑鼠時偶爾掉幀，大廳選單最常動滑鼠）。看到記分板或 TAB 就馬上回到平常的速度
IN_MATCH = 5.0          # 這麼久內看過記分板／TAB 才算在比賽中：大範圍找藍圈（讀快一點）、集氣條只在比賽中看（大廳的藍色按鈕不會讓它讀快）


def loop_period(video, flying, active, idle_for, period, burst_fps):
    """下一圈隔多久（v2.0.61 拆出來好測）：球在飛讀快一點；沒有球在處理、太久沒看到記分板／TAB（大廳、選單）就讀慢"""
    p = (1.0 / burst_fps) if flying else period
    if active is None and idle_for > IDLE_AFTER:
        p = IDLE_PERIOD if video else max(p, LIVE_IDLE_PERIOD)
    return p


class StagePerf:
    """每一圈各段花多久（v2.0.61：桌機開直播時找效能瓶頸）。lap(名字) 記從上一個 lap 到現在；
    window() 拿這段時間每圈平均（狀態列用，拿了就歸零），total() 整場每圈平均（meta.json 的 perf_ms）"""
    ORDER = ('grab', 'tab', 'scoreboard', 'marker', 'track', 'charge', 'players', 'teams', 'hud', 'pitch', 'other')
    NAMES = {'grab': '抓圖', 'tab': 'TAB', 'scoreboard': '記分板', 'marker': '◎', 'track': '藍圈', 'charge': '集氣',
             'players': '投手卡', 'teams': '隊伍欄', 'hud': '手機', 'pitch': '這一球', 'other': '其他'}

    def __init__(self, clock=None):
        self.clock = clock or time.perf_counter
        self.tot, self.win, self.cur = collections.Counter(), collections.Counter(), collections.Counter()
        self.n = self.wn = 0
        self._t = None

    def start(self):
        self._t = self.clock()
        self.cur = collections.Counter()

    def lap(self, name):
        t = self.clock()
        if self._t is not None:
            self.cur[name] += t - self._t
        self._t = t

    def end(self):
        self.lap('other')
        self.win.update(self.cur)
        self.tot.update(self.cur)
        self.cur = collections.Counter()
        self.n += 1
        self.wn += 1

    def window(self):
        out = {k: self.win[k] / self.wn * 1000 for k in self.ORDER if self.wn and k in self.win}
        self.win, self.wn = collections.Counter(), 0
        return out

    def total(self):
        return {k: round(self.tot[k] / self.n * 1000, 2) for k in self.ORDER if k in self.tot} if self.n else {}

    def line(self, ms):
        return '｜'.join(f"{self.NAMES[k]} {ms[k]:.1f}" for k in self.ORDER if k in ms and ms[k] >= 0.05)


def _cpu_pct(c0, w0):
    """從 (os.times(), perf_counter) 到現在，這個程式用了一個核心的幾 %（Windows 的 os.times 有 user／system）"""
    try:
        c1 = os.times()
        return round((c1.user + c1.system - c0.user - c0.system) / max(time.perf_counter() - w0, 1e-6) * 100, 1)
    except Exception:
        return None


def to_base(x, y, w, h):
    return x * BASE_W / w, y * BASE_H / h


EDGE = 0.05   # 球心超出好球帶 5% 以內還算擦邊好球（球的半徑）；實測好球最多超出約 5%


def cell_of(bx, by, hand=None):
    """落點 → (格子, u, v)。知道左右打就用那一邊的白框（report.ZONE_FRAMES，擦邊 2%），不然用舊的固定框"""
    from report import ZONE_FRAMES, EDGE_FRAME
    x1, y1, x2, y2 = ZONE_FRAMES.get(hand, ZONE_BOX)
    e = EDGE_FRAME if hand in ZONE_FRAMES else EDGE
    u = (bx - x1) / (x2 - x1)
    v = (by - y1) / (y2 - y1)
    if -e <= u <= 1 + e and -e <= v <= 1 + e:
        cu, cv = min(max(u, 0), 1), min(max(v, 0), 1)
        return CELLS[min(2, int(cv * 3)) * 3 + min(2, int(cu * 3))], u, v
    tag = ('高' if v < 0 else '低' if v > 1 else '') + ('左' if u < 0 else '右' if u > 1 else '')
    return '帶外-' + tag, u, v


def pitcher_player_now(sb, team, team_tracker, name_tracker):
    """現在投球的是哪位玩家（U＝2v2 隊伍欄、S＝1v1 記分板）"""
    if not sb or not sb.get('visible'):
        return None
    bat = sb.get('batting')
    if team:
        pr = pitching_row(team, bat)
        return team_tracker.slot_pid.get(pr[1]['slot']) if pr else None
    if bat in ('away', 'home'):
        return name_tracker.pid.get('home' if bat == 'away' else 'away')
    return None


def opponents_now(sb, team, team_tracker, name_tracker):
    """這場對面的玩家（2v2／3v3：對面那隊每個位置認出來的 U 編號；1v1：記分板上不是你的那一行的 S 編號）"""
    if team:
        me = team.get('me_side')
        if me not in ('home', 'away'):
            return []
        other = 'away' if me == 'home' else 'home'
        return [team_tracker.slot_pid[r['slot']] for r in team.get(other, []) if team_tracker.slot_pid.get(r['slot'])]
    me = (sb or {}).get('me_row')
    if me in ('home', 'away'):
        p = name_tracker.pid.get('away' if me == 'home' else 'home')
        return [p] if p else []
    return []


def batter_player_now(sb, team, team_tracker, name_tracker):
    """現在打擊的是哪位玩家（U＝2v2 隊伍欄、S＝1v1 記分板）"""
    if not sb or not sb.get('visible'):
        return None
    bat = sb.get('batting')
    if team:
        br = batting_row(team, bat)
        return team_tracker.slot_pid.get(br[1]['slot']) if br else None
    if bat in ('away', 'home'):
        return name_tracker.pid.get(bat)
    return None


class GameSplitter:
    """開著不關、連打好幾場：看記分板判斷「新的一場開始了」。
    條件（連續兩次讀到才算；超過 1 分鐘沒看到記分板之後，一次就算）：0 好 0 壞 0 出局、局數是 1 上（或讀不到），而且
      - 比分回到 0:0（這場之前有過分數），或
      - 回到 1 局上、0:0（或比分讀不到），但這場已經打到 2 局以上。"""

    GAP = 60.0      # 這麼久沒看到記分板（大廳、選單）之後第一次看到「1 局上 0:0、0-0-0」：一次就算新的一場

    def __init__(self):
        self.no = 1
        self.max_total = 0
        self.max_inn = 0
        self.cand = 0
        self.last_seen = None

    def update(self, sb, now=None):
        if not sb or not sb.get('visible'):
            return False
        # 12/6 直播：開場按著 TAB（記分板被蓋住），第一次看到記分板時已經投了一球 → 0-0-0 只讀到一次，第 4 場被併進第 3 場
        gap = (now - self.last_seen) if (now is not None and self.last_seen is not None) else 0.0
        if now is not None:
            self.last_seen = now
        sa, sh, inn = sb.get('score_away'), sb.get('score_home'), sb.get('inning')
        tot = sa + sh if sa is not None and sh is not None else None
        fresh = sb.get('balls') == 0 and sb.get('strikes') == 0 and sb.get('outs') == 0
        # 新的一場一定是 1 局上、0:0。以前「總分變少」就算新的一場：比分讀錯（7 讀成 1）就被切開
        # （11/30 整部直播 3 場被切成 11 場，都是局數 3～7、比分讀錯）→ 局數讀得到又不是 1 上，就不算
        start = inn in (None, 1) and sb.get('half') in (None, '上')
        reset = fresh and start and ((tot == 0 and self.max_total > 0) or
                                     (inn == 1 and sb.get('half') == '上' and tot in (None, 0) and self.max_inn >= 2))
        if reset:
            self.cand += 1
            if self.cand >= 2 or gap >= self.GAP:
                self.no += 1
                self.cand = 0
                self.max_total, self.max_inn = tot or 0, inn or 0
                return True
            return False
        self.cand = 0
        if tot is not None:
            self.max_total = max(self.max_total, tot)
        if inn:
            self.max_inn = max(self.max_inn, inn)
        return False

    def force(self):
        """進觀戰／離開觀戰（v2.0.81）：一定是另一場"""
        self.no += 1
        self.cand = self.max_total = self.max_inn = 0


def _card_rank(c):
    """影片：同一球讀到好幾格字卡時挑哪格（讀到的欄位多 → 球種分數高 → 標題對得清楚）"""
    return ((c['pitch'] is not None) + (c['speed'] is not None),
            c['name_score'] if c['pitch'] else 0.0, c.get('header_score', 0.0))


class PitchTracker:
    """◎ 出現 → 開一球；之後 2.6 秒內找字卡、記最後的 ◎ 位置；時間到就寫一筆。"""

    FIELDS = ['idx', 'unix_time', 'time', 'inning', 'half', 'batting', 'me_row', 'pitcher_side',
              'balls', 'strikes', 'outs', 'count_age', 'score_away', 'score_home', 'weather',
              'wind_kind', 'wind_dir', 'wind_speed', 'result', 'pitch', 'speed', 'name_score',
              'loc_x', 'loc_y', 'zone_u', 'zone_v', 'cell', 'loc_source', 'tab_screen',
              'pitcher_id', 'pitcher_src', 'mode', 'pitcher_slot', 'pitcher_player', 'batter_slot', 'batter_player',
              'batter_hand', 'track_n', 'game_no',
              'box_cu', 'box_cv', 'box_w', 'box_h', 'box_color', 'box_frames', 'zone_hand', 'swing', 'swing_score', 'swing_dt',
              'mybox_col', 'mybox_row', 'mybox_color', 'mybox_src', 'mybox_w', 'mybox_h', 'throws'] + list(tabcards.BAT_FIELDS) + \
        list(movement.FIELDS) + list(tabcards.PIT_FIELDS) + list(KEY_FIELDS) + list(outcome.FIELDS) + list(CHARGE_FIELDS) + [tabcards.MENU_FIELD, 'trigger'] + list(SUG_FIELDS) + [bases.FIELD]

    def __init__(self, out_dir, writer, db, save_images=True):
        self.out_dir = out_dir
        self.db = db
        self.ptrack = None      # run() 會接上 PitcherTracker
        self.throws = collections.defaultdict(collections.Counter)   # 投手卡 → TAB 畫面讀到右投／左投幾次（v2.0.38）
        self.pit_card = collections.defaultdict(collections.Counter)  # 投手卡 → TAB 讀到的（體力, 控球, 卡的天氣）幾次（v2.0.44）
        self.pit_menu = collections.defaultdict(collections.Counter)  # 投手卡 → TAB 讀到的球種表（字串）幾次（v2.0.52）
        self.menu_reads = collections.defaultdict(list)  # 投手卡 → 每次讀到的球種表（認不出來的格留字形，收尾自動補樣板用）
        self.bat_reads = []     # TAB 畫面讀到的打者卡 [(時間, 等級＋卡的天氣)]，收尾寫進那個打席的每一球（v2.0.40）
        self.team_tracker = None
        self.rows = []
        self.writer = writer
        self.save_images = save_images
        self.idx = 0
        self.active = None
        self.last_start = 0.0
        os.makedirs(os.path.join(out_dir, 'pitches'), exist_ok=True)
        os.makedirs(os.path.join(out_dir, 'unknown'), exist_ok=True)
        if not getattr(writer, 'block', False):   # 比賽當下（不是讀影片）：揮棒小圖
            os.makedirs(os.path.join(out_dir, 'swing'), exist_ok=True)
        self.f = open(os.path.join(out_dir, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig')
        self.csv = csv.DictWriter(self.f, fieldnames=self.FIELDS)
        self.csv.writeheader()
        self.f.flush()
        self.count_by_kind = {'STRIKE': 0, 'BALL': 0, 'CONTACT': 0}
        self.game_no = 1
        self.tf = open(os.path.join(out_dir, 'tracks.jsonl'), 'a', encoding='utf-8')   # 每球藍圈的移動路線
        self.tff = open(os.path.join(out_dir, 'tracks_full.jsonl'), 'a', encoding='utf-8')   # 藍圈整條路線（跟 add_tracks 同一種格式）
        self.burst_fps = BURST_FPS
        self.keys = None        # bbo_core.Hotkeys（有 game_keys）：你按的遊戲鍵
        self.prev_card = None   # (時間, 結果, 球種, 球速)：同一張字卡換鏡頭後又出現，不重複記
        self.duplicates = 0
        self.speed_reread = 0   # 比賽當下沒讀到球速、收尾換讀法讀到的（v2.0.83）
        self.x_dropped = 0      # ⊗ 補開、但沒讀到字卡（火焰特效、球場上紅色的東西…）→ 不記（v2.0.66）
        self.x_kept_at = 0.0    # 最後一次 ⊗ 補記到真的壞球的時間（看到 ⊗ 那一刻）：這之前的集氣條、藍圈是那一球的
        self.ui_scale = 1.0     # UI 放大倍率（即時遊戲＝1；影片由來源決定）
        self.save_scale = 1.0   # 存圖前縮放（Windows 放大過的畫面存回原本大小）
        self.heavy = False      # 截圖很吃效能（Windows 放大過的大畫面）：少存研究用的軌跡圖、少看幾次左右打
        self.lossy = False      # 影片（壓縮過）：字卡每格都讀、留最清楚的
        self.watching = False   # 現在在觀戰（watch.State，v2.0.81）：球照記，pitcher_side 寫 watch
        self.stale_dropped = 0  # 記分板很久沒看到、沒讀到字卡 → 不記（比賽結束後的假球，v2.0.81）
        self.no_sb_dropped = 0  # 開程式到現在沒看過記分板、沒讀到字卡 → 不記（打擊練習、開場前的大廳，v2.0.91）

    def start(self, now, sb_state, sb_time, tab, pid=None, team=None, names=None, pre=None, early=None, charge_seen=None):
        if self.active is not None:
            self.finish()
        self.last_start = now
        self.active = {'t0': now, 'sb': dict(sb_state or {}), 'sb_age': (now - sb_time) if sb_time is not None else None,
                       'card': None, 'card_zone': None, 'ring': None, 'ring_frame': None, 'tab': tab,
                       'pid': pid, 'team': team, 'names': dict(names or {}),
                       'game_no': self.game_no, 'track': [], 'hands': [],
                       'diag': self.idx < DIAG_PITCHES and self.save_images and not self.heavy and not self.lossy,
                       'diag_n': 0,   # 研究用的投球過程圖：影片本身就有，不存
                       'zone': None, 'zone_hand': None, 'zone_tries': 0, 'boxv': batbox.BoxVote(), 'box_next': BOX_FROM,
                       'sw': batbox.SwingTrack(), 'sw_next': batbox.SWING_FROM, 'sw_imgs': [],
                       'full': [[round(t - now, 3), rs] for t, rs in (early or []) if rs and now - EARLY_KEEP <= t < now],
                       'charge': [(t - now, v) for t, v in (charge_seen or []) if now - CHARGE_BEFORE <= t <= now - CHARGE_GAP]}
        # 好球帶白框的位置 → 打者左右打（左打整個往右 30 像素；比看頭盔準）。◎ 出現前最後一張先試
        # ◎ 出現前的畫面：打者還在打擊區站好 → 判斷左右打；前幾球存下來研究
        for t, fr in (pre or []):
            self._look(t, fr, pre=True)
        if pre:
            self._zone(pre[-1][1])
            # 你自己的框（v2.0.34）：◎ 出現前最後一張（投手已出手、框不能動了）先切下框那塊，收尾再找（不拖慢球在飛時的截圖）
            try:
                self.active['my_crop'] = batbox.my_crop(pre[-1][1])
            except Exception:
                self.active['my_crop'] = None

    def x_open(self):
        """正在記的是 ⊗ 補開的那一球（球已經落地了）"""
        return self.active is not None and self.active.get('trigger') == 'x'

    def busy(self):
        """有一球在飛、在找字卡。⊗ 補開的不算（v2.0.66）：球已經落地，可能根本不是球（火焰特效）——
        集氣條、◎ 前的藍圈、左右打照讀，給下一球用"""
        return self.active is not None and not self.x_open()

    def _zone(self, frame):
        a = self.active
        if a is None or a['zone_hand'] is not None or a['zone_tries'] >= 3:
            return
        a['zone_tries'] += 1
        try:
            a['zone'], a['zone_hand'] = batbox.zone_frame(frame)
        except Exception:
            a['zone'], a['zone_hand'] = None, None

    def _look(self, t, frame, pre=False, ring=None):
        a = self.active
        if a is None:
            return
        if len(a['hands']) < (4 if self.heavy else 12):
            k, _ = batter_hand(frame)
            if k:
                a['hands'].append(k)
        if a['diag'] and a['diag_n'] < 60:
            h, w = frame.shape[:2]
            x1, y1, x2, y2 = DIAG_BOX
            sx, sy = w / 1920, h / 1080
            a['diag_n'] += 1
            a.setdefault('diag_frames', []).append((round(t - a['t0'], 3), frame[int(y1 * sy):int(y2 * sy), int(x1 * sx):int(x2 * sx)].copy()))

    def update(self, now, frame, regions, rings_frame, trk=None):
        a = self.active
        if a is None:
            return
        h, w = frame.shape[:2]
        if rings_frame:
            a['ring'] = rings_frame[:2]
        if now - a['t0'] <= BURST_SEC and trk:
            a['full'].append([round(now - a['t0'], 3), trk])
        if now - a['t0'] <= BURST_SEC:
            a['track'].append([round(now - a['t0'], 3)] + ([round(v, 1) for v in rings_frame] if rings_frame else []))
            self._look(now, frame)
        if a['pid'] is None and self.ptrack is not None and self.ptrack.current:
            a['pid'] = self.ptrack.current
        dt = now - a['t0']
        if a['zone_hand'] is None and dt < 0.3:
            self._zone(frame)
        # 打擊框（P3-2）：球被打出去那一刻畫面會畫出打者框的四個角（停約半秒）→ 這段時間每 0.1 秒看一次，收尾投票
        if BOX_FROM <= dt <= BOX_TO and dt >= a['box_next']:
            a['box_next'] = dt + BOX_STEP
            try:
                a['boxv'].add(batbox.find_box(frame))
            except Exception:
                pass
        # 揮棒（P3-1）：打者那一側每 0.1 秒一張小圖，收尾看相鄰兩張差多少
        hand = a['zone_hand'] or (max(('R', 'L'), key=a['hands'].count) if a['hands'] else None)
        if hand and batbox.SWING_FROM <= dt <= batbox.SWING_TO + 0.02 and dt >= a['sw_next']:
            a['sw_next'] = dt + batbox.SWING_STEP - 0.01
            try:
                a['sw'].add(dt, batbox.swing_patch(frame, hand))
                if not self.lossy and self.save_images:     # 比賽當下的揮棒小圖：之後標答案、定比賽當下的門檻
                    a['sw_imgs'].append((dt, batbox.swing_thumb(frame, hand)))
            except Exception:
                pass
        need = a['card'] is None or a['card']['pitch'] is None or a['card']['speed'] is None
        if now - a['t0'] >= CARD_START and (need or self.lossy):
            z = crop(frame, regions['zone'])
            # 影片（壓縮過）：字卡淡入時字不清楚 → 每格都讀，留最清楚的那格；對不到樣板先不命名，收尾再用最清楚那格命名
            c = read_card(z, self.ui_scale, lossy=self.lossy, allow_new=not self.lossy)
            if c is not None:
                if self.lossy:
                    better = a['card'] is None or _card_rank(c) > _card_rank(a['card'])
                    if c['pitch']:
                        # 每格讀到的球種記票數（收尾時用票最多的，見 finish）
                        n, best = a.setdefault('votes', {}).get(c['pitch'], (0, None))
                        if best is None or _card_rank(c) > _card_rank(best[0]):
                            best = (c, z.copy())
                        a['votes'][c['pitch']] = (n + 1, best)
                else:
                    better = a['card'] is None or (c['pitch'] is not None) + (c['speed'] is not None) > \
                        (a['card']['pitch'] is not None) + (a['card']['speed'] is not None)
                if better:
                    a['card'] = c
                    a['card_zone'] = z.copy()
                    a['zone_origin'] = regions['zone'][:2]
                    a['frame_size'] = (w, h)
        if now - a['t0'] >= PITCH_WINDOW:
            self.finish()

    def finish(self):
        a = self.active
        self.active = None
        if a is None:
            return
        sb = a['sb']
        c = a['card']
        if c is not None and self.lossy and a.get('votes'):
            # 影片：一球的字卡讀了十幾格，最清楚那格的球種可能是只出現一格的誤認（糊的格子多試幾次總會有一次剛好像別的）→
            # 用讀到最多格的球種（一樣多再比清楚程度），球速沒讀到就沿用原本那格的
            lab, (_, (bc, bz)) = max(a['votes'].items(), key=lambda kv: (kv[1][0], _card_rank(kv[1][1][0])))
            if lab != c['pitch']:
                spd = bc['speed'] if bc['speed'] is not None else c['speed']
                c = dict(bc, speed=spd)
                a['card'], a['card_zone'] = c, bz
        if c is not None and self.lossy and c['pitch'] is None and a['card_zone'] is not None:
            c2 = read_card(a['card_zone'], self.ui_scale, lossy=True, allow_new=True)   # 最清楚那格：沒看過的球種暫時命名
            if c2 is not None and c2['pitch']:
                c['pitch'], c['name_score'] = c2['pitch'], c2['name_score']
        if c is not None and not self.lossy and c['speed'] is None and a['card_zone'] is not None:
            try:                     # 每一格都沒讀到球速（桌機放大的畫面約 5～9%）→ 換比較不怕糊的讀法（v2.0.83）
                c['speed'] = reread_speed(a['card_zone'], c['card_box'], self.ui_scale)
                self.speed_reread += c['speed'] is not None
            except Exception:
                pass
        if a.get('trigger') == 'x' and c is None:
            self.x_dropped += 1      # ⊗ 補開的：沒讀到字卡＝不是漏掉的球（火焰特效、球場上紅色的東西…），不記（v2.0.66）
            return
        if c is None and stale_start(a.get('sb_age'), a.get('tab')):
            if a.get('sb_age') is None:
                self.no_sb_dropped += 1  # 還沒看過記分板：打擊練習、開場前的大廳（12/24 晚 63 球；v2.0.91）
            else:
                self.stale_dropped += 1  # 比賽結束後的畫面（12/3～12/21 有 26 顆，全是比賽結束後、沒有一顆是真的；v2.0.81）
            return
        if c is not None:
            key = (c['result'], c['pitch'], c['speed'])
            if self.prev_card and a['t0'] - self.prev_card[0] < DUP_SEC and self.prev_card[1:] == key:
                self.duplicates += 1
                return
            self.prev_card = (a['t0'],) + key
        if a.get('trigger') == 'x':
            self.x_kept_at = a['t0'] + X_BACK
        self.idx += 1
        row = {k: '' for k in self.FIELDS}
        row.update(idx=self.idx, unix_time=f"{a['t0']:.3f}", game_no=a.get('game_no', self.game_no),
                   time=datetime.datetime.fromtimestamp(a['t0']).strftime('%H:%M:%S.%f')[:-3],
                   tab_screen=int(bool(a['tab'])), trigger=a.get('trigger', ''), bases=a.get('bases', ''))
        if sb.get('visible'):
            for k in ('inning', 'half', 'batting', 'me_row', 'balls', 'strikes', 'outs', 'score_away',
                      'score_home', 'weather', 'wind_kind', 'wind_dir', 'wind_speed'):
                v = sb.get(k)
                row[k] = '' if v is None else v
            row['count_age'] = f"{a['sb_age']:.1f}" if a['sb_age'] is not None else ''
            if sb.get('batting') and sb.get('me_row'):
                row['pitcher_side'] = 'opp' if sb['batting'] == sb['me_row'] else 'me'
        loc = None
        if c is not None:
            row['result'] = c['result']
            row['pitch'] = c['pitch'] or ''
            row['speed'] = '' if c['speed'] is None else c['speed']
            row['name_score'] = c['name_score']
            ox, oy = a['zone_origin']
            w, h = a['frame_size']
            loc = to_base(ox + c['mark_xy'][0], oy + c['mark_xy'][1], w, h)
            row['loc_source'] = 'mark' if c['mark_found'] else 'card'
        else:
            row['result'] = 'CONTACT'
            if a['ring'] is not None:
                loc = a['ring']
                row['loc_source'] = 'ring'
        # 投手卡（PitcherTracker 一直盯著右下面板）
        if a['pid']:
            row['pitcher_id'], row['pitcher_src'] = a['pid'], 'panel'
            row['throws'] = tabcards.vote(self.throws.get(a['pid'], collections.Counter()))   # 右投／左投（TAB 讀到的；收尾再補）
            pv = tabcards.pit_vote(self.pit_card.get(a['pid'], collections.Counter()))
            if pv:
                row.update(zip(tabcards.PIT_FIELDS, pv))   # 投手卡的體力、控球、天氣、訓練、潛能（TAB 讀到的；收尾再補）
            mv = tabcards.menu_vote(self.pit_menu.get(a['pid'], collections.Counter()))
            if mv:
                row[tabcards.MENU_FIELD] = mv              # 投手卡的球種表（TAB 讀到的；收尾再補）
        # 2v2／3v3：左右面板決定你在哪隊、誰在投（你／隊友／對手哪一位）
        team = a.get('team')
        # 這一場已經看過左右面板＝2v2／3v3。這球剛好沒看到面板（按著 TAB、面板被擋）也不能當 1v1：
        # 1v1 會去讀記分板的名字，2v2 那裡只寫 Away/Home Team → 記成 S 編號（12/5 桌機 3 球）。誰投誰打留空，收尾 fill_multi 補
        multi = bool(team) or (self.team_tracker is not None and self.team_tracker.mode == 'multi')
        row['mode'] = 'multi' if multi else '1v1'
        if team and sb.get('visible'):
            bat = sb.get('batting')
            if team.get('me_side'):
                row['me_row'] = team['me_side']
            pr = pitching_row(team, bat)
            if pr:
                row['pitcher_slot'] = pr[1]['slot']
                row['pitcher_player'] = self.team_tracker.slot_pid.get(pr[1]['slot'], '') if self.team_tracker else ''
            br = batting_row(team, bat)
            if br:
                row['batter_slot'] = br[1]['slot']
                row['batter_player'] = self.team_tracker.slot_pid.get(br[1]['slot'], '') if self.team_tracker else ''
            if bat and team.get('me_side'):
                if bat == team['me_side']:
                    row['pitcher_side'] = 'opp'
                elif pr:
                    row['pitcher_side'] = 'me' if pr[1]['is_me'] else 'mate'
        elif not multi and sb.get('visible') and sb.get('batting') in ('away', 'home'):
            # 1v1：記分板兩行的 ID（S0001…）→ 誰投、誰打
            names = a.get('names') or {}
            bat = sb['batting']
            row['pitcher_player'] = names.get('home' if bat == 'away' else 'away') or ''
            row['batter_player'] = names.get(bat) or ''
        if self.watching:      # 觀戰（v2.0.81）：兩隊都不是你們 → 下面的「你的框、按鍵、集氣」都不做
            row['pitcher_side'], row['me_row'] = watch.SIDE, ''
        # 打者左右打（◎ 前後幾張畫面投票）
        if a['hands']:
            r_n = a['hands'].count('R')
            l_n = len(a['hands']) - r_n
            if max(r_n, l_n) >= 2 and max(r_n, l_n) >= 2 * min(r_n, l_n):
                row['batter_hand'] = 'R' if r_n > l_n else 'L'
        if a.get('zone_hand'):
            row['zone_hand'] = a['zone_hand']
            row['batter_hand'] = a['zone_hand']      # 白框位置比頭盔準（兩部直播 46 球：一樣 45 球，不一樣那球看畫面是白框對）
        # 你自己的框放哪一格（只有你自己打擊時看得到；隊友、對手打擊時找不到）＝你猜這球會來哪（guess.py 跟程式比）
        mc = a.get('my_crop')
        if mc is not None and row.get('pitcher_side') not in ('me', 'mate', watch.SIDE):
            try:
                mb = batbox.find_mybox(mc[0], a.get('zone_hand') or row.get('batter_hand') or 'R', mc[1], mc[2])
            except Exception:
                mb = None
            if mb:
                # 框的大小（相對白框）跟著打者卡的力量、打擊、天氣相剋、潛能 → 每球都記（量不準的留空）
                row.update(mybox_col=mb['col'], mybox_row=mb['row'], mybox_color=mb['color'] or '', mybox_src=mb['src'],
                           mybox_w='' if mb['w'] is None else mb['w'], mybox_h='' if mb['h'] is None else mb['h'])
        if loc is not None:
            # 好球帶跟著左右打（白框）；不知道左右打才用舊的固定框
            cell, u, v = cell_of(*loc, hand=row.get('batter_hand') or None)
            row.update(loc_x=f'{loc[0]:.0f}', loc_y=f'{loc[1]:.0f}', zone_u=f'{u:.2f}', zone_v=f'{v:.2f}', cell=cell)
        # 藍圈整條路線（P5-0）：最後 0.25 秒往哪跑＋出手判斷（只記錄，不出聲）
        try:
            movement.fill(row, {'pts': a['full']})
        except Exception:
            pass
        # 你按的鍵（v2.0.45，自我學習）：你打擊的球（看得到你的框、或 1v1 對手投），◎ 前 0.6 秒到後 1.0 秒第一個 A／S／D
        # ＝哪一種揮、什麼時候按；跟球到達落點的時間（mv_ta）比＝早／晚幾秒（key_dt，負的＝早）。只記這幾個鍵，只存在這台電腦的紀錄
        if self.keys is not None and (row.get('mybox_col') not in (None, '') or
                                      (row.get('pitcher_side') == 'opp' and row.get('mode') != 'multi')):
            try:
                t0 = a['t0']
                ks = sorted((t - t0, k) for t, k in list(self.keys.game_keys)     # 照時間排（v2.0.67：輪詢補記的會晚一點才放進來）
                            if t0 - KEY_BEFORE <= t <= t0 + KEY_AFTER and k in ('a', 's', 'd'))
                if ks:
                    kt, kk = ks[0]
                    row.update(key_swing=kk.upper(), key_t=f'{kt:.3f}', key_n=len(ks))
                    ta = movement._fl(row.get('mv_ta'))
                    if ta is not None:
                        row['key_dt'] = f'{kt - ta:.3f}'
            except Exception:
                pass
        # 集氣條（v2.0.46）：你們這隊投球、◎ 前 6 秒內畫面上看到的集氣條 → 最長集到幾成、最後看到的時間（約＝出手）
        if a.get('charge') and row.get('pitcher_side') in ('me', 'mate', ''):
            v = max(x for _, x in a['charge'])
            row.update(pit_charge=f'{v:.2f}', pit_charge_t=f"{a['charge'][-1][0]:.2f}")
        # 你投球（v2.0.45）：◎ 前 6 秒到後 0.5 秒最後一次按下的球種鍵（W／A／S／D／X／C，Z 也記）→ 哪個鍵、按住多久（＝集氣）、
        # 放開的時間（距 ◎ 幾秒）。球速、最後轉多少、落點都在同一列 → 學「集氣多少 → 球多快、轉多少」
        if self.keys is not None and row.get('pitcher_side') == 'me' and hasattr(self.keys, 'key_events'):
            try:
                t0 = a['t0']
                ev = sorted((t, k, e) for t, k, e in list(self.keys.key_events)
                            if t0 - PKEY_BEFORE <= t <= t0 + PKEY_AFTER and k in PITCH_KEYS)
                downs = [(t, k) for t, k, e in ev if e == 'down' and t <= t0]
                if downs:
                    td, kd = downs[-1]
                    ups = [t for t, k, e in ev if e == 'up' and k == kd and t >= td]
                    row['key_pitch'] = kd.upper()
                    if ups:
                        row.update(key_hold=f'{ups[0] - td:.3f}', key_rel=f'{ups[0] - t0:.3f}')
            except Exception:
                pass
        try:
            self.tff.write(json.dumps({'idx': self.idx, 't0': round(a['t0'], 3), 'fps': self.burst_fps, 'live': True,
                                       'pts': a['full']}, ensure_ascii=False) + '\n')
            self.tff.flush()
        except (OSError, ValueError):
            pass
        if row['result'] == 'CONTACT':
            row['swing'] = '1'                       # 打出去一定有揮
        else:
            # 影片用直播標答案定的門檻；比賽當下（桌機放大畫面取樣隔 0.133 秒）分數比較高，用 SWING_YES_LIVE（batbox 的說明）
            row['swing'], sc = a['sw'].result(yes=batbox.SWING_YES if self.lossy else batbox.SWING_YES_LIVE)
            row['swing_score'] = '' if sc is None else sc
            row['swing_dt'] = '' if a['sw'].dt is None else a['sw'].dt
            if a['sw_imgs'] and row['result'] in ('STRIKE', 'BALL'):
                try:
                    strip = batbox.swing_strip(a['sw_imgs'])
                    tag = {'1': 'y', '0': 'n'}.get(row['swing'], 'u')
                    self.writer.put(os.path.join(self.out_dir, 'swing',
                                                 f"p{self.idx:04d}_{row['result'][0]}_{tag}_{row['swing_score']}.jpg"), strip, 85)
                except Exception:
                    pass
        bx = a['boxv'].result()
        if bx:
            u1, v1, u2, v2 = batbox.relative(bx['rect'], a.get('zone_hand') or row['batter_hand'] or 'R', a.get('zone'))
            row.update(box_cu=f'{(u1 + u2) / 2:.2f}', box_cv=f'{(v1 + v2) / 2:.2f}', box_w=f'{u2 - u1:.2f}',
                       box_h=f'{v2 - v1:.2f}', box_color=bx['color'] or '', box_frames=bx['frames'])
        pts = [p for p in a['track'] if len(p) > 1]
        row['track_n'] = len(pts)
        try:
            self.tf.write(json.dumps({'idx': self.idx, 't0': round(a['t0'], 3), 'result': row['result'],
                                      'pitch': row['pitch'], 'speed': row['speed'], 'hand': row['batter_hand'],
                                      'track': a['track'],
                                      'diag': [t for t, _ in a.get('diag_frames', [])]}, ensure_ascii=False) + '\n')
            self.tf.flush()
        except (OSError, ValueError):
            pass
        for j, (t, img) in enumerate(a.get('diag_frames', [])):
            self.writer.put(os.path.join(self.out_dir, 'traj', f'p{self.idx:04d}_{j:02d}.jpg'), img, 75, scale=self.save_scale)
        self.csv.writerow(row)
        self.f.flush()
        self.rows.append(row)
        self.count_by_kind[row['result']] = self.count_by_kind.get(row['result'], 0) + 1
        if c is not None and a['card_zone'] is not None:
            x1, y1, x2, y2 = c['card_box']
            card_img = a['card_zone'][y1:y2, x1:x2]
            if self.save_images and card_img.size:
                self.writer.put(os.path.join(self.out_dir, 'pitches', f'p{self.idx:04d}_card.png'), card_img.copy(), scale=self.save_scale)
            if (c['pitch'] is None or c['speed'] is None or str(c['pitch']).startswith('新球種')) and card_img.size:
                self.writer.put(os.path.join(self.out_dir, 'unknown', f'p{self.idx:04d}_card.png'), card_img.copy(), scale=self.save_scale)

    def close(self):
        if self.active is not None:
            self.finish()
        self.f.close()
        self.tf.close()
        self.tff.close()


def _key_stats(hotkeys):
    """meta.json 的 key_stats：收到幾個鍵、勾子／輪詢（v2.0.67 多 mode）"""
    if hotkeys is None:
        return {}
    if hasattr(hotkeys, 'summary'):
        try:
            return hotkeys.summary()
        except Exception:
            pass
    return dict(getattr(hotkeys, 'stats', {}) or {})


def _count_lines(p):
    try:
        with open(p, encoding='utf-8') as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def run(args, source, hotkeys=None):
    # 影片來源（video_source.VideoSource）帶自己的時鐘：影片時間，sleep 只是往後看，不真的等。即時遊戲用真的時間。
    clk = getattr(source, "clock", None)
    video = clk is not None
    if clk is None:
        clk = time
    wall_start = time.time()
    stamp = getattr(source, "stamp", None) or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(args.out or paths.CAPTURES, f"bbo_{stamp}")
    for sub in ("count", "tab", "manual", "periodic", "traj"):
        os.makedirs(os.path.join(out_dir, sub), exist_ok=True)

    writer = Writer(int(args.max_mb * 1024 * 1024))
    writer.block = video
    writer.start()
    db = PitcherDB(args.db or paths.DB)
    if video:
        db.set_lossy(True)      # 影片：投手名字用亮度分、門檻 0.92（壓縮過的金色名字條原本會被拆成好幾張卡）
    tracker = PitchTracker(out_dir, writer, db, save_images=not args.lite)
    import menunames
    menu_namer = menunames.Live(lossy=video)      # v2.0.64：球種表幫「新球種N」當場取正名
    rows_seen = 0
    if hotkeys is not None and hasattr(hotkeys, 'game_keys'):
        tracker.keys = hotkeys
        hotkeys.log_path = os.path.join(out_dir, 'keys.jsonl')   # 這場每個遊戲鍵按下／放開都記（只存在這台電腦）
    tracker.lossy = video
    ptrack = PitcherTracker(db)
    tracker.ptrack = ptrack
    team_tracker = TeamTracker(PitcherDB(os.path.join(db.folder, 'players'), prefix='U'))
    tracker.team_tracker = team_tracker
    name_tracker = NameTracker(PitcherDB(os.path.join(db.folder, 'players1v1'), prefix='S'))
    set_new_names_path(os.path.join(db.folder, 'new_pitch_names.npz'))   # 沒看過的球種暫時叫「新球種N」

    # 手機即時提示（同一個 Wi-Fi 打開網址）
    hud = None
    if not args.no_hud:
        try:
            from hud_server import HudServer, lan_ips
            hud = HudServer(db, tracker.rows, args.port)
            hud.pit_menu = tracker.pit_menu      # v2.0.64：新的卡照這次 TAB 讀到的球種表猜球種
            port = hud.start()
            if port:
                ips = lan_ips() or ['（找不到筆電 IP）']
                print("[手機] 用手機（同一個 Wi-Fi）打開：" + "  或  ".join(f"http://{ip}:{port}" for ip in ips[:2]))
                print("[手機] 第一次開會跳 Windows 防火牆視窗：勾「私人網路」，按「允許存取」；手機連不到的話看使用說明")
            else:
                print("[手機] 開不了手機提示（連接埠被占用），照常記錄")
                hud = None
        except Exception as e:
            print(f"[手機] 手機提示啟動失敗：{e}（照常記錄）")
            hud = None

    # 即時效能監看（v2.0.70）：另外一個小程式量幀數、網路、每次揮棒順不順，別的程式讓路；手機「效能」頁看
    link = None
    if not video and IS_WIN and not getattr(args, 'no_perfmon', False):
        try:
            import perfmon
            link = perfmon.Link(out_dir)
            if hud is not None:
                hud.perf = link
            print("[效能] 開始監看幀數、網路（手機「效能」頁）；遊戲開著時別的程式先讓路，Discord、分析程式不動，關遊戲就改回來")
        except Exception as e:
            print(f"[效能] 監看開不起來：{e}（照常記錄）")
            link = None

    period = base_period = 1.0 / max(1.0, args.fps)
    burst_fps = BURST_FPS
    regions = frame_size = None
    light_det = mark_det = x_det = None
    ring_scale = 1.0
    trk_stride = 1
    early_buf = collections.deque(maxlen=60)   # ◎ 出現前在大範圍看到的藍圈 (時間, [[x, y, 大小], …])
    early_seen, trk_on_since = -1e9, None
    charge_buf = collections.deque(maxlen=120)   # (時間, 集了幾成)：你們這隊投球前畫面上的集氣條（v2.0.46）
    bases_buf = collections.deque(maxlen=40)     # (時間, 壘上有人的壘 or None)：左上角菱形小地圖（v2.0.77，每 0.3 秒）
    bases_t = 0.0
    # UI 放大倍率：即時遊戲不管解析度都是 1（UI 固定像素）；影片來源自己帶 ui_scale（記分板框寬 ÷ 331）
    ui_scale = float(getattr(source, "ui_scale", 1.0) or 1.0)
    tracker.ui_scale = ui_scale
    team_tracker.ui_scale = ui_scale
    # 即時遊戲：遊戲不支援高 DPI 時，Windows 顯示縮放會把整個畫面放大（175% → 1920×1080 變 3360×1890）。
    # 看記分板對得上哪個倍率，對上了就把每張畫面縮回遊戲原本的大小，後面照 1 倍處理（又省效能）。
    auto_cal = not hasattr(source, "ui_scale")
    ui_fix = None
    cal_size, cal_done, cal_last = None, False, 0.0
    t_grab = t_proc = 0.0      # 這段時間抓圖、處理花的秒數（狀態列顯示平均）
    n_timed = 0
    tot_grab = tot_proc = 0.0
    tot_n = 0
    sb_state, sb_time, last_sb_read = None, None, 0.0
    tab_on = False
    tab_start, tab_read, menu_done = 0.0, True, True   # 這次按 TAB 從什麼時候開始、投手左右投讀過了沒、球種表讀過了沒
    c_idx = tab_idx = man_idx = per_idx = 0
    last_count = last_periodic = 0.0
    last_status = clk.time()
    status_every = 60 if video else 15
    loops = 0
    start = clk.time()
    seen_game = False
    gone_since = None
    in_game_t = start          # 最後一次看到記分板或 TAB 的時間（大廳、選單看少一點）
    perf = StagePerf()         # 每一圈各段花多久（v2.0.61）
    last_loop = None           # 上一圈：(開始, 抓圖幾秒, 整圈幾秒)，給效能監看比「分析程式忙的時候遊戲有沒有變慢」
    perf_rows = 0
    slowed = False
    cpu0 = os.times()
    cpu_last, wall_last = cpu0, time.perf_counter()
    wall0 = wall_last

    ev_file = open(os.path.join(out_dir, "events.csv"), "w", newline="", encoding="utf-8-sig")
    ev_csv = csv.writer(ev_file)
    ev_csv.writerow(["type", "idx", "unix_time", "time", "info"])

    def log(kind, idx, t, info=""):
        ev_csv.writerow([kind, idx, f"{t:.3f}", datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f")[:-3], info])

    print(f"[紀錄] 開始，存到：{out_dir}")
    if not video:
        print("[紀錄] 打完把遊戲關掉，程式會自己收尾（或切回這裡按 F10／Ctrl+C）")
    beep("ok")

    pre_buf = collections.deque(maxlen=PRE_FRAMES)   # ◎ 出現前的幾張畫面
    splitter = GameSplitter()
    watching, watch_t = watch.State(), 0.0
    hand_votes = collections.deque(maxlen=5)          # 現在打者左右打（給手機用）
    last_hand = 0.0
    try:
        while True:
            t0 = time.perf_counter()
            perf.start()
            if link is not None and last_loop is not None:
                link.loop(*last_loop, t0 - last_loop[0], now - in_game_t <= IN_MATCH, flying, getattr(source, 'game_pid', None),
                          fg=source.is_foreground() if hasattr(source, 'is_foreground') else True)
                if link.yielded != slowed:          # 量到分析程式真的拖慢遊戲 → 自己慢下來；v2.0.73：之後再比過看不出影響 → 改回來
                    slowed = link.yielded
                    if slowed:
                        period, burst_fps = max(period, 0.2), min(burst_fps, 15)
                        print("[效能] 量到截圖會拖慢遊戲 → 改成平常每秒 5 次、球在飛每秒 15 次")
                    else:
                        period, burst_fps = (max(base_period, 0.2), 15) if tracker.heavy else (base_period, BURST_FPS)
                        print("[效能] 再比過看不出截圖拖慢遊戲 → 改回原本的速度")
                    tracker.burst_fps = burst_fps
                    log("yield" if slowed else "unyield", 0, now)
            if hotkeys is not None and hotkeys.stop:
                print("[紀錄] 收到 F10，停止")
                break
            if hud is not None and hud.restart_requested:
                print("[更新] 新版已下載，先把這次的紀錄收尾，再自動重開")
                break
            tg = time.perf_counter()
            frame = source.grab()
            grab_dt = time.perf_counter() - tg
            perf.lap('grab')
            now = clk.time()
            if frame is None and getattr(source, "ended", False):
                break           # 影片看完了
            if frame is None:
                # 只有視窗真的不見了才算關遊戲；最小化不算
                if seen_game and getattr(source, "hwnd", 1) is None:
                    gone_since = gone_since or now
                    if now - gone_since >= GAME_GONE_STOP:
                        print("[紀錄] 遊戲已關閉，收尾中…")
                        break
                else:
                    gone_since = None
                last_loop = None
                if link is not None:
                    link.loop(t0, 0.0, 0.0, 0.5, False, False, getattr(source, 'game_pid', None) if getattr(source, 'hwnd', None) else None)
                clk.sleep(0.5)
                continue
            seen_game = True
            gone_since = None
            loops += 1

            if auto_cal:
                raw_h, raw_w = frame.shape[:2]
                if cal_size != (raw_w, raw_h):
                    cal_size, cal_done, ui_fix = (raw_w, raw_h), False, None
                    ui_scale = 1.0
                    tracker.ui_scale = team_tracker.ui_scale = ui_scale
                    period, burst_fps, tracker.heavy = (max(base_period, 0.2), 15, False) if slowed else (base_period, BURST_FPS, False)
                    tracker.burst_fps = burst_fps
                    if hasattr(source, "set_fast"):
                        source.set_fast(False)
                if not cal_done and now - cal_last >= 1.0:
                    cal_last = now
                    s_det, s_score = detect_ui_scale(frame, bo_match, hints=(getattr(source, "dpi_scale", None),))
                    if s_det is not None:
                        cal_done = True
                        if s_det > 1.05:
                            ui_fix = s_det
                            ui_scale = s_det
                            tracker.ui_scale = team_tracker.ui_scale = ui_scale
                            frame_size = None          # 區域、燈號門檻照新倍率重算
                            # 大畫面截一次很貴：平常每秒 5 次、球在飛每秒 15 次，研究用的軌跡圖先不存（2026-12-05 桌機掉幀）
                            period, burst_fps, tracker.heavy = max(base_period, 0.2), 15, True
                            tracker.burst_fps = burst_fps
                            if hasattr(source, "set_fast"):
                                source.set_fast(True)   # 大畫面改用 dxcam（12/5 擷取測試：45 ms → 9 ms）
                            lw, lh = int(round(raw_w / s_det)), int(round(raw_h / s_det))
                            print(f"[畫面] 遊戲畫面被 Windows 放大 {s_det:g} 倍（{raw_w}x{raw_h}，遊戲本身是 {lw}x{lh}），改照 {s_det:g} 倍讀。")
                            print("[畫面] 放大過的畫面字會糊（球速可能讀不到）、截圖多 3 倍資料 → 先降成平常每秒 5 次、球在飛每秒 15 次，"
                                  "研究用軌跡圖不存。可以跑「5_擷取測試.bat」找更省的截圖方式。")
                        log("ui_scale", 0, now, f"{s_det:g} ({s_score:.2f})")

            h, w = frame.shape[:2]
            if frame_size != (w, h):
                frame_size = (w, h)
                regions = layout(w, h, ui_scale)
                save_scale = 1.0 / ui_scale     # 存檔一律存回遊戲原本的大小（重新整理、樣板都用原尺寸）
                tracker.save_scale = save_scale
                light_det = ChangeDetector(light_min_pixels(ui_scale))
                mark_det = MarkDetector(3)
                x_det = MarkDetector(3)
                ring_scale = w / BASE_W
                trk_stride = movement.stride_for(ring_scale)
                print(f"[紀錄] 遊戲畫面 {w}x{h}（UI 倍率 {ui_scale:g}）")

            perf.lap('other')
            # ---- TAB（看畫面）
            tab_now = is_tab_screen(frame, ui_scale)
            if tab_now and not tab_on:
                tab_idx += 1
                if video:   # 影片隨時可以重看：存 jpg 就好（png 一張 2 MB）
                    writer.put(os.path.join(out_dir, "tab", f"tab{tab_idx:04d}.jpg"), frame.copy(), 80, scale=save_scale)
                else:
                    writer.put(os.path.join(out_dir, "tab", f"tab{tab_idx:04d}.png"), frame.copy(), scale=save_scale)
                log("tab", tab_idx, now)
                tab_start, tab_read, menu_done = now, False, False
                if link is not None:
                    link.mark('tab', now)       # v2.0.75：開 TAB 那一下遊戲自己會停一下 → 效能監看標成遊戲換畫面
            tab_on = tab_now
            if tab_on:
                in_game_t = now
                # 投手左右投（v2.0.38，P4-7）：TAB 右下 Pitcher 卡寫「右投／左投」→ 畫面穩下來後讀一次，記到現在的投手卡
                # 打者卡（v2.0.40，P4-4）：同一張畫面讀右下 Batter 卡的五項等級（看顏色）和卡的天氣；只在打擊畫面
                # （看得到好球帶白框）才算，打出去後鏡頭在外野時按的 TAB 不知道是哪個打席
                if not tab_read and now - tab_start >= TAB_HAND_AFTER:
                    hd = bt = pc = pm = None
                    try:
                        hd = tabcards.hand(frame, 'pitcher', ui_scale)
                        pc = tabcards.pitcher(frame, ui_scale, lossy=video) if hd else None
                        bt = tabcards.batter(frame, ui_scale, lossy=video)
                        if bt and batbox.zone_frame(frame)[1] is None:
                            bt = None
                    except Exception:
                        tab_read = True
                    if hd or bt or now - tab_start > TAB_HAND_UNTIL:
                        tab_read = True
                    if hd and ptrack.current:
                        tracker.throws[ptrack.current][hd] += 1
                        log("throws", tab_idx, now, f"{ptrack.current} {hd}")
                    if pc and any(pc.values()) and ptrack.current:
                        tracker.pit_card[ptrack.current][tabcards.pit_key(pc)] += 1
                        log("pitcher", tab_idx, now, f"{ptrack.current} {'/'.join(tabcards.pit_key(pc))}")
                    if bt:
                        tracker.bat_reads.append((now, tabcards.bat_fields(bt)))
                        log("batter", tab_idx, now, tabcards.card_key(bt) + (f"|{bt['pot']}" if bt.get('pot') else ''))
                # 球種表（v2.0.52）：等等級的顏色都出來才算（v2.0.54：12/11 筆電有一次 TAB 剛跳出來、顏色還沒出來就讀了）
                if not menu_done and now - tab_start >= TAB_HAND_AFTER:
                    pm = None
                    try:
                        pm = tabcards.pitch_menu(frame, ui_scale, lossy=video, detail=True)
                    except Exception:
                        menu_done = True
                    if pm and tabcards.menu_ready(pm):
                        menu_done = True
                        if ptrack.current:
                            tracker.pit_menu[ptrack.current][tabcards.menu_str(pm)] += 1
                            if not video:      # 認不出來的格留字形（收尾照這張卡投過的球種自動補樣板；直播太糊不補）
                                tracker.menu_reads[ptrack.current].append(tabcards.slim(pm, frame, ui_scale))
                            log("menu", tab_idx, now, f"{ptrack.current} {tabcards.menu_str(pm)}")
                            _menu_name(menu_namer, ptrack.current, tracker, log, tab_idx, now)
                    elif now - tab_start > TAB_HAND_UNTIL:
                        menu_done = True

            perf.lap('tab')
            # ---- 記分板
            sb_crop = crop(frame, regions["scoreboard"])
            lights_changed = light_det.update(color_mask(crop(frame, regions["lights"])))
            if lights_changed or now - last_sb_read >= SB_EVERY:
                last_sb_read = now
                s = read_scoreboard(sb_crop, lossy=video)
                if s.get('visible'):
                    sb_state, sb_time = s, now
                    in_game_t = now
                    if team_tracker.mode != 'multi' and team_tracker.current(now, max_age=30) is None:
                        name_tracker.update(now, sb_crop, s)   # 1v1 才認記分板上的 ID（2v2 那裡只寫 Away/Home Team）
                    if splitter.update(s, now):
                        tracker.game_no = splitter.no
                        team_tracker.reset()   # 新的一場：位置上的人可能換了
                        if hud is not None:
                            hud.game_no = splitter.no
                        print(f"[紀錄] 第 {splitter.no} 場開始")
                        log("game", splitter.no, now)
            # 記分板剛剛有讀到才算球數變了：大廳、選單畫面那一塊也有會變的顏色（12/6 直播大廳 9 分鐘記了 120 次、存了 360 張沒用的圖）
            if lights_changed and now - last_count >= args.min_gap and not writer.full and \
                    sb_time is not None and now - sb_time <= 2.0:
                last_count = now
                c_idx += 1
                if not args.lite:
                    pre = os.path.join(out_dir, "count", f"c{c_idx:04d}")
                    writer.put(pre + "_sb.png", sb_crop.copy())
                    writer.put(pre + "_players.png", crop(frame, regions["players"]).copy())
                    writer.put(pre + "_full.jpg", frame.copy(), 75, scale=save_scale)
                st = sb_state or {}
                log("count", c_idx, now, f"{st.get('inning')}{st.get('half')} B{st.get('balls')}S{st.get('strikes')}O{st.get('outs')}")

            perf.lap('scoreboard')
            in_match = now - in_game_t <= IN_MATCH
            if in_match and not tracker.busy() and now - watch_t >= watch.EVERY:
                watch_t = now           # 觀戰（v2.0.81）：左下角有沒有「View」按鈕，約 0.05 ms
                if watching.update(watch.seen(frame, ui_scale)):
                    splitter.force()    # 自己的比賽和觀戰一定是不同場；位置上的人也換了
                    tracker.game_no = splitter.no
                    tracker.watching = watching.on
                    team_tracker.reset()
                    if hud is not None:
                        hud.game_no, hud.watching = splitter.no, watching.on
                    log("watch", int(watching.on), now)
                    print("[觀戰] 看到「View」按鈕：這場是觀戰，另外記，不算進你的打擊、按鍵、建議框" if watching.on else "[觀戰] 離開觀戰")
            # ---- ◎ → 一球
            mr = crop(frame, regions["marker"])
            rings = find_rings(mr, ring_scale)
            ring_frame = None
            if rings:
                x, y, rw, rh = max(rings, key=lambda q: q[2] * q[3])
                ring_frame = tuple(to_base(regions["marker"][0] + x + rw / 2, regions["marker"][1] + y + rh / 2, w, h)) + \
                    (rw / ring_scale,)   # 第三個數字：圈的大小（1920 基準）
            perf.lap('marker')
            trk = []
            if in_match or tracker.active is not None:     # 大廳、選單不找（v2.0.61：藍色按鈕不會讓收集器讀快）
                try:
                    trk = movement.rings_in(frame, trk_stride)
                except Exception:
                    trk = []
            if trk:
                trk_on_since = now if trk_on_since is None else trk_on_since
                if not tracker.busy() and now - trk_on_since < EARLY_STATIC:
                    early_seen = now         # 藍圈出現了、◎ 還沒：先讀快一點
            else:
                trk_on_since = None
            perf.lap('track')
            st0 = sb_state or {}
            if in_match and not tracker.busy() and not watching.on and not (st0.get('batting') and st0.get('me_row') and st0['batting'] == st0['me_row']):
                try:      # 我們這隊在守備（或還不知道）：看投手頭上的集氣條（約 1 ms）
                    cv_ = charge.read(frame, ui_scale, trk_stride)
                    if cv_ is not None and cv_ >= CHARGE_MIN:
                        charge_buf.append((now, cv_))
                except Exception:
                    pass
            if in_match and not tracker.busy() and now - bases_t >= bases.EVERY:
                bases_t = now           # 壘包（v2.0.77）：左上角菱形小地圖的紫色圓圈，約 0.5 ms
                try:
                    bases_buf.append((now, bases.read(frame, ui_scale)))
                except Exception:
                    pass
            perf.lap('charge')
            ptrack.update(now, crop(frame, regions["players"]), (st0.get('inning'), st0.get('half')))
            if len(tracker.rows) != rows_seen:     # 記完一球：這張卡有球種表就看看能不能幫新球種取正名
                rows_seen = len(tracker.rows)
                _menu_name(menu_namer, tracker.rows[-1].get('pitcher_id') if tracker.rows else None, tracker, log, tab_idx, now)
            perf.lap('players')
            team_tracker.update(now, frame)
            perf.lap('teams')
            if hud is not None:
                if not tracker.busy() and now - last_hand >= 0.5:
                    last_hand = now
                    k, _ = batter_hand(frame)
                    if k:
                        hand_votes.append(k)
                hand = None
                if len(hand_votes) >= 2:
                    hand = max(('R', 'L'), key=lambda x: hand_votes.count(x))
                tm = team_tracker.current(now)
                hud.update(sb_state, ptrack.current, tm, pitcher_player_now(sb_state, tm, team_tracker, name_tracker), hand,
                           opponents_now(sb_state, tm, team_tracker, name_tracker),
                           batter_player_now(sb_state, tm, team_tracker, name_tracker))
            perf.lap('hud')
            if mark_det.update(len(rings)) and ring_start_ok(tracker, now):
                if tracker.x_open():
                    tracker.finish()     # ⊗ 補開的那一球先收（有字卡才記），集氣條、藍圈才知道要不要分給它
                tracker.start(now, sb_state, sb_time, tab_on, ptrack.current, team_tracker.current(now), name_tracker.pid,
                              pre=list(pre_buf), early=since(early_buf, tracker.x_kept_at),
                              charge_seen=since(charge_buf, tracker.x_kept_at))
                if link is not None:
                    link.mark('ring', now)      # v2.0.75：好壞球之後約 1.5 秒遊戲換畫面會停一下
                tracker.active['bases'] = bases.pick(bases_buf, now)   # v2.0.77：這一球投之前壘上的人
                charge_buf.clear()
                early_buf.clear()
            xms = find_xmarks(crop(frame, regions["zone"]), ring_scale, trk_stride) if tracker.active is None else []   # 約 0.3 ms
            if x_det.update(len(xms)) and late_x_start(tracker.active, tracker.last_start, now):
                xx, xy, xw, xh = xms[0]
                tracker.start(now - X_BACK, sb_state, sb_time, tab_on, ptrack.current, team_tracker.current(now), name_tracker.pid,
                              charge_seen=since(charge_buf, tracker.x_kept_at))
                tracker.active['trigger'] = 'x'
                tracker.active['bases'] = bases.pick(bases_buf, now - X_BACK)
                tracker.active['ring'] = tuple(to_base(regions["zone"][0] + xx + xw / 2, regions["zone"][1] + xy + xh / 2, w, h))
                # 集氣條、◎ 前的藍圈不清（v2.0.66）：可能不是球（火焰特效），那些是下一球的；真的是壞球的話下一球只拿這之後的（x_kept_at）
                log("late_x", tracker.idx + 1, now)
            tracker.update(now, frame, regions, ring_frame, trk=trk)
            pre_buf.append((now, frame))
            if trk and not tracker.busy():
                early_buf.append((now, trk))
            perf.lap('pitch')

            # ---- F8
            if hotkeys is not None and hotkeys.manual:
                hotkeys.manual = False
                man_idx += 1
                writer.put(os.path.join(out_dir, "manual", f"m{man_idx:04d}.png"), frame.copy(), scale=save_scale)
                log("manual", man_idx, now)
                beep("ok")

            if not args.lite and args.periodic > 0 and now - last_periodic >= args.periodic:
                last_periodic = now
                per_idx += 1
                writer.put(os.path.join(out_dir, "periodic", f"p{per_idx:04d}.jpg"), frame, 70, scale=0.5 * save_scale)

            if now - last_status >= status_every:
                elapsed = now - start
                k = tracker.count_by_kind
                st = sb_state or {}
                tm_txt = f"｜抓圖 {t_grab / n_timed * 1000:.0f} ms、處理 {t_proc / n_timed * 1000:.0f} ms" if n_timed else ""
                if video:
                    wall = time.time() - wall_start
                    tm_txt += f"｜{source.status()}（{elapsed / max(wall, 1e-6):.1f} 倍速）"
                print(f"[狀態] {elapsed / 60:5.1f} 分｜{st.get('inning', '?')}{st.get('half', '')}｜"
                      f"記錄 {tracker.idx} 球（好 {k['STRIKE']} 壞 {k['BALL']} 擊 {k['CONTACT']}）｜TAB {tab_idx}｜"
                      f"{writer.bytes / 1048576:5.1f} MB｜{loops / elapsed:4.1f} 次/秒{tm_txt}"
                      + ("｜大廳、選單：每秒 1 張" if not video and now - in_game_t > IDLE_AFTER else ""))
                pw = perf.window()
                if getattr(args, 'perf', False):
                    c1, w1 = os.times(), time.perf_counter()
                    cpu = (c1.user + c1.system - cpu_last.user - cpu_last.system) / max(w1 - wall_last, 1e-6) * 100
                    cpu_last, wall_last = c1, w1
                    print(f"[效能] 每圈 ms：{perf.line(pw)}｜收集器 CPU {cpu:.0f}%（一個核心＝100%）")
                last_status = now
                t_grab = t_proc = 0.0
                n_timed = 0
            if writer.full:
                print("[紀錄] 到達容量上限，之後只記錄不存圖")
                args.lite = True
                tracker.save_images = False
                writer.max_bytes = float("inf")
            if args.minutes > 0 and now - start >= args.minutes * 60:
                print("[紀錄] 到達時間上限，停止")
                break

            perf.end()
            if link is not None and len(tracker.rows) != perf_rows:
                for r in tracker.rows[perf_rows:]:
                    link.pitch(r)
                perf_rows = len(tracker.rows)
            dt = time.perf_counter() - t0
            last_loop = (t0, grab_dt, dt)
            t_grab += grab_dt
            t_proc += max(0.0, dt - grab_dt)
            n_timed += 1
            tot_grab += grab_dt
            tot_proc += max(0.0, dt - grab_dt)
            tot_n += 1
            act = tracker.active
            busy = tracker.busy()      # ⊗ 補開的那一球不算在飛（球已經落地；下一球的藍圈照樣讀快一點）
            flying = (busy and now - act['t0'] <= BURST_SEC) or (not busy and now - early_seen <= EARLY_SEC)
            # 球在飛：讀快一點；大廳、選單（30 秒沒看到記分板也沒有 TAB）：影片每秒看 2 格、即時每秒截 1 張（v2.0.61）
            p_now = loop_period(video, flying, act, now - in_game_t, period, burst_fps)
            if video:
                clk.sleep(p_now)        # 影片：處理多久都一樣，下一圈看 p_now 秒後那一格
            elif dt < p_now:
                time.sleep(p_now - dt)
    except KeyboardInterrupt:
        print("[紀錄] Ctrl+C，停止")
    finally:
        tracker.close()
        perf_fin = None
        if link is not None:
            for r in tracker.rows[perf_rows:]:
                link.pitch(r)
            perf_fin = link.stop()          # 寫這場的 perf.json、把別的程式的優先順序改回來
            for x in (perf_fin or {}).get('lines', ()):
                print(f"[效能] {x}")
        ev_file.close()
        writer.close()
        elapsed = clk.time() - start
        if hotkeys is not None and hasattr(hotkeys, 'flush'):
            hotkeys.flush()         # v2.0.67：按鍵背景每 0.25 秒寫一次，數 keys.jsonl 行數前先寫完
        if video and ui_fix is None and abs(ui_scale - 1.0) > 0.01:
            ui_fix = ui_scale       # 影片放大／縮小過：重新整理時字卡要用模糊比對（reprocess 看 ui_fix）
        same_dups = []     # v2.0.72：同一球記了兩筆（同一個球數、隔不到 4 秒、其中一筆是被打出去）→ 只留一筆
        for _, rs_ in (split_games(tracker.rows, 'x') if tracker.rows else []):
            same_dups += outcome.same_pitch_dups(rs_)
        if same_dups:
            tracker.rows[:] = outcome.remove(tracker.rows, same_dups)
            print(f"[紀錄] 同一球記了兩筆：拿掉 {len(same_dups)} 筆（第 {'、'.join(str(r.get('idx')) for r in same_dups)} 球；"
                  f"按 TAB 蓋住字卡、藍圈不見又出現時會這樣）")
        echo, carried = [], []     # v2.0.82：全壘打後多記的假球；打席中途換投手、記分板暫時歸零的球數
        try:
            for _, rs_ in (split_games(tracker.rows, 'x') if tracker.rows else []):
                bad_ = outcome.echo_balls(rs_)
                echo += bad_
                carried += outcome.carry_counts([r for r in rs_ if not any(r is x for x in bad_)])
        except Exception as e:     # 存檔最重要：這段出錯就不改（store.load 讀的時候還會再整理一次）
            print(f"[紀錄] 假球／換投手球數沒整理：{e}")
            echo = []
        if echo:
            tracker.rows[:] = outcome.remove(tracker.rows, echo)
            print(f"[紀錄] 打出去之後（多半是全壘打）多記的假球：拿掉 {len(echo)} 筆（第 {'、'.join(str(r.get('idx')) for r in echo)} 球）")
        if carried:
            print(f"[紀錄] 打席中途換投手、記分板暫時歸零：{len(carried)} 球改成換人前的球數（第 {'、'.join(str(r.get('idx')) for r in carried)} 球）")
        meta = {
            "version": VERSION, "source": getattr(source, "name", "?"),
            "window_title": getattr(source, "title", None), "frame_size": frame_size,
            "regions_base_1920x1080": REGIONS, "zone_box_base": ZONE_BOX,
            "ui_scale": ui_scale, "regions_used": regions, "db_folder": os.path.abspath(db.folder),
            "capture_size": cal_size, "ui_fix": ui_fix,
            "game_admin": getattr(source, "game_admin", None), "self_admin": getattr(source, "self_admin", None),   # v2.0.54：收不收得到按鍵
            "keys_logged": _count_lines(os.path.join(out_dir, "keys.jsonl")),
            "key_stats": _key_stats(hotkeys),     # v2.0.66：收到幾個鍵（game／not_fg／other）；v2.0.67：輪詢（poll／miss／restart／mode）
            "grab_ms_avg": round(tot_grab / tot_n * 1000, 1) if tot_n else None,
            "proc_ms_avg": round(tot_proc / tot_n * 1000, 1) if tot_n else None,
            "fps_target": args.fps, "fps_actual": round(loops / elapsed, 2) if elapsed > 0 else 0,
            "perf_ms": perf.total(),      # v2.0.61：每圈各段平均幾 ms（grab 抓圖、tab、scoreboard 記分板、marker ◎、track 藍圈、charge 集氣條、
            #                               players 投手卡、teams 隊伍欄、hud 手機、pitch 這一球、other）
            "perfmon": {k: (perf_fin or {}).get(k) for k in ('frames', 'swings', 'capture', 'net_bad_sec', 'yielded', 'frame_state')} if perf_fin else None,
            "cpu_pct": _cpu_pct(cpu0, wall0),   # 收集器整場用了一個核心的幾 %（含背景存圖）
            "minutes": round(elapsed / 60, 2), "pitches": tracker.idx, "by_result": tracker.count_by_kind, "duplicates_skipped": tracker.duplicates,
            "speed_reread": tracker.speed_reread,    # v2.0.83：每一格都沒讀到球速、收尾換讀法讀到的球數
            "x_dropped": tracker.x_dropped,      # v2.0.66：⊗ 補開但沒讀到字卡、不記的次數
            "stale_dropped": tracker.stale_dropped,    # v2.0.81：記分板很久沒看到、沒讀到字卡、不記的次數
            "no_sb_dropped": tracker.no_sb_dropped,    # v2.0.91：從來沒看過記分板（打擊練習、大廳）、沒讀到字卡、不記的次數
            "watch_pitches": sum(1 for r in tracker.rows if r.get('pitcher_side') == watch.SIDE),    # v2.0.81：觀戰的球
            "same_pitch_dropped": len(same_dups),  # v2.0.72：同一球記了兩筆、拿掉的
            "echo_dropped": [r.get('idx') for r in echo],           # v2.0.82：全壘打後多記的假球（第幾球）
            "count_carried": [r.get('idx') for r in carried],       # v2.0.82：記分板寫 0-0、改成換投手前的球數（第幾球）
            "count_events": c_idx, "tab": tab_idx, "manual": man_idx,
            "files": writer.files, "mb": round(writer.bytes / 1048576, 1), "dropped": writer.dropped,
        }
        if video:
            meta["video"] = source.info()
            meta["wall_minutes"] = round((time.time() - wall_start) / 60, 2)
        with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"[紀錄] 共 {tracker.idx} 球、TAB {tab_idx} 次、{writer.files} 個檔、{writer.bytes / 1048576:.1f} MB，"
              f"實際 {meta['fps_actual']} 次/秒")
        if tracker.no_sb_dropped:
            print(f"[紀錄] 還沒看到記分板時（打擊練習、大廳）打出去的 {tracker.no_sb_dropped} 球不算比賽，沒有記")
        if meta.get("perf_ms"):
            print(f"[效能] 每圈平均 ms：{perf.line(meta['perf_ms'])}｜收集器 CPU {meta['cpu_pct']}%（一個核心＝100%）")
        game_id = os.path.basename(out_dir)
        games = split_games(tracker.rows, game_id) if tracker.rows else []
        for _, rs in games:
            fill_multi(rs)          # 2v2：沒看到面板的那幾球，用同一張卡、同一隊補上
            outcome.fill_1v1(rs)    # 1v1：你是哪一邊讀不到的球（v2.0.64）
        n_sc = sum(outcome.smooth_scores(rs) for _, rs in games) if video else 0    # 直播：進攻那一隊反白的比分格常讀錯（v2.0.64）
        if n_sc:
            print(f"[紀錄] 比分：進攻那一隊讀錯的 {n_sc} 格照前後守備時讀到的修正")
        n_out = sum(outcome.label(rs) for _, rs in games)   # 每一球的結果（界外／出局／上壘…，看下一球推的；v2.0.45）
        filled = tabcards.fill_throws(tracker.rows, tracker.throws) if tracker.throws else 0
        if tracker.throws:          # 投手左右投（TAB 讀到的）：第一次按 TAB 之前的球也補上
            hands = {k: tabcards.vote(v) for k, v in tracker.throws.items()}
            print(f"[紀錄] 投手左右投：{sum(1 for v in hands.values() if v == 'R')} 張右投、"
                  f"{sum(1 for v in hands.values() if v == 'L')} 張左投（TAB 讀到）、補寫 {filled} 球")
        n_pit = tabcards.fill_pitchers(tracker.rows, tracker.pit_card) if tracker.pit_card else 0
        if tracker.pit_card:        # 投手卡的體力、控球、天氣（TAB 讀到的）：第一次按 TAB 之前的球也補上
            print(f"[紀錄] 投手卡：TAB 讀到 {len(tracker.pit_card)} 張的體力、控球、天氣，寫了 {n_pit} 球")
        n_menu, learned = 0, []
        if tracker.pit_menu:        # 投手卡的球種表（TAB 讀到的，v2.0.52）：先照這場投過的球種自動補樣板，再多數決寫進每一球
            try:
                learned = tabcards.auto_label(tracker.menu_reads, tracker.rows, game_id) if tracker.menu_reads else []
                if learned:
                    tracker.pit_menu.update(tabcards.rematch(tracker.menu_reads))
            except Exception as e:
                print(f"[紀錄] 球種表自動補樣板失敗：{e}")
            n_menu = tabcards.fill_menus(tracker.rows, tracker.pit_menu)
            try:    # v2.0.64：還認不出來的名字存小圖（收尾背景的 Gemini 判讀讀，兩張一樣才加樣板）
                n_unk = tabcards.save_unknown(tracker.menu_reads, tracker.rows, out_dir) if tracker.menu_reads else 0
                if n_unk:
                    print(f"[紀錄] 球種表還認不出來的名字 {n_unk} 種（存在 tab_unknown，給 Gemini 讀）")
            except Exception as e:
                print(f"[紀錄] 認不出來的名字沒存成：{e}")
            known, slots = tabcards.menu_known(tracker.pit_menu)
            print(f"[紀錄] 球種表：TAB 讀到 {len(tracker.pit_menu)} 張卡、認得 {known}/{slots} 格、寫了 {n_menu} 球"
                  + (('；自動補樣板 ' + '、'.join(f'{c} 第 {k + 1} 格＝{n}' for c, k, n in learned)
                      + '（learned\\tab_names.npz，不對就 python tools\\dev\\add_tab_names.py --undo）') if learned else ''))
        n_bat = tabcards.fill_batters(tracker.rows, tracker.bat_reads) if tracker.bat_reads else 0
        if tracker.bat_reads:       # 打者卡（TAB 讀到的）→ 那個打席的每一球
            print(f"[紀錄] 打者卡：TAB 讀到 {len(tracker.bat_reads)} 次、寫了 {n_bat} 球")
        n_mn = 0
        if menu_namer.done:         # v2.0.64：比賽中用球種表取的正名寫進別名檔（by='menu'，可以 judge.py --undo 拿掉）
            try:
                n_mn = menu_namer.save(db.folder, game_id)
                print(f"[紀錄] 球種表幫新球種取正名：" + "、".join(f"{k}＝{v[0]}" for k, v in menu_namer.done.items())
                      + f"（寫進別名檔 {n_mn} 個）")
            except Exception as e:
                print(f"[紀錄] 球種表取的正名沒寫成：{e}")
        if filled or n_bat or n_pit or n_menu or n_out or n_sc or menu_namer.done or same_dups or any(r.get('mode') == 'multi' for r in tracker.rows) \
                or any(r.get('sug_box') for r in tracker.rows):
            try:
                with open(os.path.join(out_dir, "pitches.csv"), "w", newline="", encoding="utf-8-sig") as f:
                    w = csv.DictWriter(f, fieldnames=PitchTracker.FIELDS, extrasaction="ignore")
                    w.writeheader()
                    w.writerows(tracker.rows)
            except OSError as e:
                print(f"[紀錄] pitches.csv 補寫失敗：{e}")
        try:      # 每晚重學用的資料放一份到雲端 learned\train（v2.0.49：排程換到別台電腦也看得到這場）
            import trainset
            if trainset.export(out_dir):
                print("[紀錄] 每晚重學用的資料放雲端了（learned\\train）")
        except Exception as e:
            print(f"[紀錄] 每晚重學用的資料沒放成：{e}")
        added = 0
        all_games = games
        watched = [(gid, rs) for gid, rs in games if watch.is_watch(rs)]
        games = [(gid, rs) for gid, rs in games if not watch.is_watch(rs)]      # 下面的考試、你猜 vs 程式猜只看自己的比賽
        for gid, rs in watched:         # 觀戰（v2.0.81）：放 SQLite，不進 all_pitches.csv、不算進卡的場次；讀影片的由 video_run 放
            try:                        # 自己一個 try：觀戰的沒存成，不能害自己的比賽也沒存
                if not video:
                    import store
                    store.import_watch(gid, rs, db.folder, out_dir, meta)
                    db.save()           # 觀戰時第一次看到的投手卡
                print(f"[紀錄] {gid}：觀戰 {len(rs)} 球，只放進對手檔案")
            except Exception as e:
                print(f"[紀錄] {gid}：觀戰的球沒存成：{e}")
        try:
            cpus = cpu_players(db.folder)
            for gid, rs in games:
                if is_cpu_game(rs, cpus):
                    print(f"[紀錄] {gid}：對手是電腦，不放進資料庫")
                    continue
                db.append_game(gid, rs, PitchTracker.FIELDS)
                from collections import Counter
                for pid, n in Counter(r['pitcher_id'] for r in rs if r.get('pitcher_id')).items():
                    db.note_game(pid, gid, n)
                added += 1
            if added:
                db.save()
                paths.stamp_db(db.folder)
                dbr = make_db_report(db.folder)
                print(f"[紀錄] 投手卡資料庫：{dbr}（目前 {len(db.meta)} 張卡）")
        except Exception as e:
            print(f"[紀錄] 資料庫更新失敗：{e}")
        if not video:
            try:   # 對手檔案：這次新建的投手卡／玩家，接到這台電腦的直播資料（下次開手機提示就算進去）
                import opponents
                if opponents.video_folders():
                    print(f"[紀錄] 直播資料重新接編號：接上 {opponents.relink(db.folder)} 個")
            except Exception as e:
                print(f"[紀錄] 直播資料接編號失敗：{e}")
        family = {}
        if not video:
            try:   # 同一個選手的卡（名字一樣、不看年份卡色）：這次新建的投手卡也算進去（預測用）
                import cardfamily
                family = cardfamily.update(db.folder, verbose=True)
                try:   # v2.0.64：同一張卡被建成好幾個編號 → 分析時當同一張（card_merge.json，原本的紀錄不改）
                    import store
                    store.update_card_merge(db.folder, family=family, verbose=True)
                except Exception as e:
                    print(f"[紀錄] 同一張卡的編號沒合成：{e}")
            except Exception as e:
                print(f"[紀錄] 同選手的卡沒算成：{e}")
        exam_line = ''
        hab_lines = []
        guess_line = ''
        chase_line = ''
        cover_lines = []
        move_line = rel_line = ''
        if not video and (games or not watched):        # 整次都在觀戰：沒有你的球，不用算
            try:   # 你猜 vs 程式猜（v2.0.34）：你打擊時框放哪＝你猜的位置，跟程式建議的框比誰離落點近
                import opponents
                import predict
                import guess
                gr = guess.compare(predict.sort_rows(opponents.load(db.folder)), family, only={gid for gid, _ in games})
                if gr['all'].get('n'):
                    guess_line = guess.summary(gr['all'])
                    print(f"[紀錄] {guess_line}")
                    chase_line = guess.chase_line(gr)        # 球離框很遠還揮：哪些球種騙到你（v2.0.37）
                    if chase_line:
                        print(f"[紀錄] {chase_line}")
                try:   # v2.0.76：兩好球蓋兩個角（估計）、手機建議框照著放 vs 沒照
                    cx = guess.cover_exam(predict.sort_rows(opponents.load(db.folder)), family, only={gid for gid, _ in games})
                    for x in (guess.cover_line(cx['all']), guess.follow_line(tracker.rows)):
                        if x:
                            cover_lines.append(x)
                            print(f"[紀錄] {x}")
                except Exception as e:
                    print(f"[紀錄] 兩好球蓋兩個角沒算成：{e}")
                try:   # v2.0.78：這次你打出去的結果（幾壘安打）＋打在框的哪裡 → 安打
                    import learn
                    x = learn.hit_game_line([r for _, rs in games for r in rs])
                    if x:
                        cover_lines.append(x)
                        print(f"[紀錄] {x}")
                except Exception as e:
                    print(f"[紀錄] 打出去的結果沒算成：{e}")
                try:   # v2.0.85：這場框對到球幾成（運氣還是不對盤）、連續沒對到時追了幾球
                    import learn
                    for x in learn.miss_game_lines(opponents.load(db.folder), {gid for gid, _ in games}):
                        cover_lines.append(x)
                        print(f"[紀錄] {x}")
                except Exception as e:
                    print(f"[紀錄] 對到球幾成沒算成：{e}")
                with open(os.path.join(out_dir, "guess.json"), "w", encoding="utf-8") as f:
                    json.dump(gr, f, ensure_ascii=False)
            except Exception as e:
                print(f"[紀錄] 你猜 vs 程式猜沒算成：{e}")
            try:   # 預測自我考試（P4）：這次每一球只用它之前的資料猜，看猜中多少
                import opponents
                import predict
                ex = predict.exam(predict.sort_rows(opponents.load(db.folder)), family=family)
                this = collections.Counter()
                for gid, _ in games:
                    this.update(ex['games'].get(gid, {}))
                exam_line = f"預測考試：這次{predict.summary(this)}。全部紀錄：{predict.summary(ex)}"
                print(f"[紀錄] {exam_line}")
                with open(os.path.join(out_dir, "exam.json"), "w", encoding="utf-8") as f:
                    json.dump({'this': dict(this), 'all': {k: v for k, v in ex.items() if k != 'games'}}, f, ensure_ascii=False)
            except Exception as e:
                print(f"[紀錄] 預測考試失敗：{e}")
            try:   # 對手的配球習慣（v2.0.74）：這場的對手每個人過門檻的習慣＋照時間考（建議框、好球帶內加上習慣準多少）
                import opponents
                import predict
                import habits
                allr = predict.sort_rows(opponents.load(db.folder))
                gids = {gid for gid, _ in games}
                hres, hab = habits.exam(allr, family)
                this = collections.Counter()
                for gid in gids:
                    this.update(hres['games'].get(gid, {}))
                if this.get('n') or this.get('zn'):
                    hab_lines.append(habits.summary(this).replace('對手習慣：', '對手習慣（這次）：') +
                                     '；全部紀錄 ' + habits.summary(hres['all']).replace('對手習慣：', ''))
                pls = [p for p, _ in collections.Counter(habits.who(r) for r in allr if r.get('game') in gids
                                                          and r.get('pitcher_side') == 'opp').most_common() if p]
                hab_lines += ['對手習慣｜' + x for x in habits.game_lines(hab, pls)]
                for x in hab_lines:
                    print(f"[紀錄] {x}")
                with open(os.path.join(out_dir, "habits.json"), "w", encoding="utf-8") as f:
                    json.dump({'this': dict(this), 'all': hres['all'], 'players': {p: hab.found([p], all_=True)[:20] for p in pls}},
                              f, ensure_ascii=False)
            except Exception as e:
                print(f"[紀錄] 對手習慣沒算成：{e}")
            try:   # 藍圈整條路線（v2.0.43，P5）：對手的球最後怎麼跑＋出手判斷（只記錄，沒出聲）
                import opponents
                import predict
                allr = predict.sort_rows(opponents.load(db.folder))
                gids = {gid for gid, _ in games}
                this_rows = [r for r in allr if r.get('game') in gids]
                hist = [r for r in allr if r.get('game') not in gids]
                move_line = movement.game_line(this_rows, hist)
                rel_line = movement.exam_line(movement.exam(this_rows, hist))
                sw = movement.swing_lines(allr)        # 全部紀錄：轉多少的球你揮了幾 %、打到幾 %（選掉位移大的球）
                wl = movement.weather_line(allr)       # 投手卡天氣對到／被剋時轉多少（v2.0.44）
                if wl:
                    sw.append(wl)
                if sw:
                    move_line = (move_line + '。' if move_line else '') + '全部紀錄：' + '；'.join(sw)
                for x in (move_line, rel_line):
                    if x:
                        print(f"[紀錄] {x}")
            except Exception as e:
                print(f"[紀錄] 球最後怎麼跑／出手判斷沒算成：{e}")
        try:
            title = f"BBO 賽後摘要 {datetime.datetime.fromtimestamp(start):%m/%d %H:%M}"
            rp = make_report(os.path.join(out_dir, "pitches.csv"), db_folder=db.folder, title=title)
            if len(all_games) > 1:
                # 好幾場：每場一份，總表最上面放連結
                links = []
                for k, (gid, rs) in enumerate(all_games, 1):
                    cp = os.path.join(out_dir, f"pitches_{k}.csv")
                    with open(cp, "w", newline="", encoding="utf-8-sig") as f:
                        w = csv.DictWriter(f, fieldnames=PitchTracker.FIELDS, extrasaction="ignore")
                        w.writeheader()
                        w.writerows(rs)
                    make_report(cp, os.path.join(out_dir, f"report_{k}.html"), title=f"{title} 第 {k} 場", db_folder=db.folder)
                    links.append(f'<a href="report_{k}.html">第 {k} 場（{'觀戰 ' if watch.is_watch(rs) else ''}{len(rs)} 球）</a>')
                with open(rp, encoding="utf-8") as f:
                    html_txt = f.read()
                html_txt = html_txt.replace("</h1>", "</h1><p>這次開著打了 %d 場（下面是全部合在一起）：%s</p>" % (len(all_games), "　".join(links)), 1)
                with open(rp, "w", encoding="utf-8") as f:
                    f.write(html_txt)
            perf_lines = ['電腦、網路｜' + x for x in (perf_fin or {}).get('lines', ())]
            if exam_line or guess_line or move_line or rel_line or perf_lines or hab_lines or cover_lines:
                import html as _html
                with open(rp, encoding="utf-8") as f:
                    html_txt = f.read()
                extra = ''.join(f"<p>{_html.escape(x)}</p>" for x in (*perf_lines, exam_line, *hab_lines, guess_line, *cover_lines, chase_line, move_line, rel_line) if x)
                with open(rp, "w", encoding="utf-8") as f:
                    f.write(html_txt.replace("</h1>", f"</h1>{extra}", 1))
            print(f"[紀錄] 賽後摘要：{rp}")
            if IS_WIN and not args.no_open:
                os.startfile(rp)
        except Exception as e:
            print(f"[紀錄] 摘要產生失敗：{e}")
        try:   # 問題報告（P2-1／P2-2）：比賽結束後只讀存下來的東西，不影響比賽中的幀數
            import issues
            ip = issues.write(out_dir, db.folder, source=f"video_{source.kind}" if video else 'live')
            print(f"[紀錄] 問題報告：{ip}")
        except Exception as e:
            print(f"[紀錄] 問題報告產生失敗：{e}")
        if not args.no_zip:
            print("[紀錄] 打包中…")
            zip_dir(out_dir, out_dir + ".zip")
            print(f"[紀錄] 完成：{out_dir}.zip")
        if not video:
            try:   # v2.0.64（P1-7）：分析用得到的檔打成小包放雲端 captures\<場次>\（Claude 可以直接看，不放 tab、count 大圖）
                import cloudpack
                cloudpack.pack(out_dir)
            except Exception as e:
                print(f"[紀錄] 放雲端失敗：{e}")
        try:   # 打完自動學（v2.0.62，以前是每晚 04:30 的排程）：Gemini 判讀＋出手判斷重學＋學習報告＋GitHub issue，
            # 在背景、低優先跑（不開視窗、不等它）；讀影片、電腦場、0 球只開 Gemini 判讀（v2.0.57，有金鑰才開）
            import aftergame
            what = aftergame.spawn(video=video, games_added=added)
            if what == 'learn':
                print("[紀錄] 在背景學這場（Gemini 判讀、出手判斷重學、學習報告，約 2～5 分鐘；data\\learn_log.txt）")
            elif what == 'judge':
                print("[紀錄] Gemini 判讀在背景跑（新球種取正名、新投手卡／玩家取名字），結果在這場的 judge.md")
            # v2.0.72（使用者 12/18：打完很快就關機，學習被中斷）：等它學完，黑色視窗、手機都顯示「學完了，可以關機」
            if what == 'learn' and not (hud is not None and hud.restart_requested) and not getattr(args, 'no_wait_learn', False):
                print("[學習] 等它學完再關機（手機上面也看得到）；要馬上再打或不想等就按 Ctrl+C，背景照樣會學完")
                res = aftergame.wait(aftergame.Printer(hud))
                if res == 'done':
                    beep("ok")
                    if hud is not None:
                        try:
                            time.sleep(aftergame.DONE_LINGER)     # 手機那條「學完了」多留一下再關
                        except KeyboardInterrupt:
                            pass
        except Exception as e:
            print(f"[紀錄] 背景學習沒開成：{e}")
        if hud is not None:
            hud.stop()
            args.restart = hud.restart_requested
        beep("ok")
    return out_dir


def ring_start_ok(tracker, now):
    """◎ 出現 → 開新的一球：上一球開始超過 NEW_PITCH_GAP 秒；正在記的是 ⊗ 補開的那一球也開（球已經落地，◎ 一定是下一球；v2.0.66）"""
    return now - tracker.last_start >= NEW_PITCH_GAP or tracker.x_open()


def stale_start(sb_age, tab):
    """開這一球的時候，記分板已經 STALE_SB 秒沒看到、TAB 也沒開（大廳、比賽結束後的畫面；v2.0.81）。
    sb_age 是 None＝開程式到現在從來沒看過記分板（打擊練習、開場前的大廳；v2.0.91）：真的比賽一開程式就讀得到記分板，
    12/3～12/29 的 14,384 球裡這種「被打出去」有 72 球，全部在那次第一次看到記分板之前、沒有一球是比賽的"""
    return (sb_age is None or sb_age > STALE_SB) and not tab


def since(buf, t):
    """[(時間, …)] 裡 t 之後的（⊗ 補記到真的壞球：那之前的集氣條、藍圈是那一球的，不給下一球）"""
    return [e for e in buf if e[0] > t]


def late_x_start(active, last_start, now):
    """⊗ 剛出現：這時候沒有正在記的球、上一球開始已經超過 X_LATE_GAP 秒 → 這一球的藍圈沒看到，補開一球"""
    return active is None and now - last_start >= X_LATE_GAP


def _menu_name(namer, card, tracker, log, tab_idx, now):
    """球種表幫新球種取正名（v2.0.64，menunames.Live）：取到就印一行、記 events.csv；出錯不影響記錄"""
    if not card or card not in tracker.pit_menu:
        return
    try:
        got = namer.check(card, tracker.pit_menu.get(card), tracker.rows)
    except Exception as e:
        print(f"[球種表] 取正名出錯：{e}")
        return
    if got:
        print(f"[球種表] {card} 的 {got[0]} ＝ {got[1]}（球種表上只剩這個名字字卡認不得）")
        log("menu_name", tab_idx, now, f"{card} {got[0]} {got[1]}")


def main(argv=None):
    p = argparse.ArgumentParser(description="BBO 逐球紀錄")
    p.add_argument("--title", default="全民打棒球", help="遊戲視窗標題關鍵字")
    p.add_argument("--whole-screen", action="store_true", help="不找視窗，截整個螢幕")
    p.add_argument("--fps", type=float, default=10, help="每秒讀幾次畫面（預設 10，筆電卡可以改 6）")
    p.add_argument("--monitor", type=int, default=0)
    p.add_argument("--max-mb", type=float, default=600, help="存圖容量上限 MB；到了之後只記錄不存圖")
    p.add_argument("--minutes", type=float, default=0, help="最多記幾分鐘（0＝不限）")
    p.add_argument("--min-gap", type=float, default=0.8)
    p.add_argument("--periodic", type=float, default=30)
    p.add_argument("--lite", action="store_true", help="只記錄、不存除錯用的圖")
    p.add_argument("--out", default=None)
    p.add_argument("--db", default=None, help="投手卡資料庫資料夾（預設 data\\db）")
    p.add_argument("--no-zip", action="store_true")
    p.add_argument("--no-open", action="store_true", help="結束時不自動打開摘要")
    p.add_argument("--port", type=int, default=8765, help="手機提示網頁的連接埠")
    p.add_argument("--no-hud", action="store_true", help="不開手機提示")
    p.add_argument("--no-dxcam", action="store_true", help="不用 dxcam 截圖（改回 mss）")
    p.add_argument("--no-admin", action="store_true", help="不要求系統管理員權限（收不到你在遊戲裡按的鍵）")
    p.add_argument("--no-perfmon", action="store_true", help="不開即時效能監看（手機「效能」頁、資源讓路）")
    p.add_argument("--no-wait-learn", action="store_true", help="打完不等背景學習（v2.0.72 起預設等它學完、顯示可以關機）")
    p.add_argument("--perf", action="store_true", help="每 15 秒多印一行：每一圈各段花幾 ms、收集器用多少 CPU（找效能瓶頸用）")
    p.add_argument("--after-update", action="store_true", help=argparse.SUPPRESS)
    argv = sys.argv[1:] if argv is None else list(argv)
    args = p.parse_args(argv)
    args.restart = False

    print(f"BBO 逐球紀錄 v{VERSION}")
    if ensure_admin(args, argv):
        sys.exit(bbo_core.RELAUNCHED)
    show_admin(args)
    if args.after_update:
        print("[更新] 已更新到這個版本")
    if args.db is None:
        import clouddrive
        try:            # v2.0.71：資料庫在雲端硬碟上、雲端硬碟還沒開 → 幫忙打開、等它（以前直接停掉）
            if not clouddrive.ensure():
                import subprocess
                sys.exit(subprocess.call([sys.executable] + sys.argv))      # 磁碟機代號換了：設定改好，重開一次
        except KeyboardInterrupt:
            print("[資料庫] 不等了，先關掉。雲端硬碟開好之後再按 2_啟動.bat")
            return
        import import_old
        import_old.auto()
        st = paths.read_stamp()
        where = f"雲端：{paths.DB}" if paths.CLOUD else paths.DB
        print(f"[資料庫] {where}" + (f"（最後更新 {st['time']}，{st['computer']}）" if st else ""))
    check_update_async()
    set_dpi_aware()
    lower_priority()
    cv2.setNumThreads(1)        # v2.0.70：影像運算只用一個核心，不把每個核心都吵醒跟遊戲搶（每次只看小區域，多核心也不會比較快）
    source = ScreenSource(args.monitor) if args.whole_screen else GameSource(args.title, use_dxcam=not args.no_dxcam)
    hotkeys = Hotkeys()
    hotkeys.source = source
    try:
        run(args, source, hotkeys)
    finally:
        hotkeys.close()
        source.close()
    if args.restart and restart_after_update():
        sys.exit(bbo_core.RELAUNCHED)       # 新視窗開了：這個視窗直接關（不 pause）


def ensure_admin(args, argv, elevated=None, relaunch=None):
    """v2.0.55：遊戲是用系統管理員權限在跑（12/11 筆電），一般權限的收集器收不到你在遊戲裡按的鍵 → 開頭自己要求一次。
    回傳 True＝已經用系統管理員權限開了新視窗，這個要結束。按「否」就照一般權限繼續，更新完自動重開時也不再問。
    （elevated、relaunch 給測試換掉）"""
    if args.no_admin or os.environ.get("BBO_NO_ADMIN"):
        return False
    if elevated is None:
        if not IS_WIN:
            return False
        elevated = bbo_core.is_elevated()
    if elevated is not False:           # 已經是系統管理員，或查不到
        return False
    print("[權限] 遊戲是用系統管理員權限在跑，收集器也要用系統管理員權限，才收得到你在遊戲裡按的鍵。")
    print("[權限] Windows 會問一次，按「是」；按「否」就照一般權限繼續，只是收不到按鍵。")
    bat = os.path.join(paths.ROOT, "2_啟動.bat")
    if (relaunch or bbo_core.relaunch_as_admin)(bat, argv):
        print("[權限] 已經用系統管理員權限開了新的視窗，這個視窗會自己關掉")
        return True
    print("[權限] 沒有切換成系統管理員（按了「否」），照一般權限繼續：收不到你在遊戲裡按的鍵")
    os.environ["BBO_NO_ADMIN"] = "1"    # 更新完自動重開時不再問（新視窗會繼承）
    return False


def show_admin(args, elevated=None):
    """v2.0.56：開頭印一行、視窗標題也寫「系統管理員／一般權限」，一看就知道收不收得到按鍵（12/11 使用者：打開看不出來）"""
    if elevated is None:
        if not IS_WIN:
            return None
        elevated = bbo_core.is_elevated()
    line = bbo_core.self_line(elevated)
    if line:
        print(line)
    if elevated is not None:
        bbo_core.set_console_title(f"BBO 逐球紀錄 v{VERSION}｜{'系統管理員' if elevated else '一般權限'}")
    return line


def check_update_async():
    """開頭在背景看 GitHub 有沒有新版（連不到就算了，不影響記錄）"""
    import threading

    def work():
        try:
            sys.path.insert(0, os.path.join(paths.ROOT, "tools"))
            import updater
            info = updater.check()
            if info.get("available"):
                print(f"[更新] 有新版 {info['remote']}：{info.get('notes', '')}")
                print("[更新] 手機網頁上方按「更新」，或關掉這個視窗後雙擊「更新.bat」")
        except Exception:
            pass
    threading.Thread(target=work, daemon=True).start()


def restart_after_update():
    import subprocess
    bat = os.path.join(paths.ROOT, "2_啟動.bat")
    if IS_WIN and os.path.exists(bat):
        print("[更新] 重新啟動中…")
        subprocess.Popen(["cmd", "/c", "start", "", bat, "--after-update"], cwd=paths.ROOT)
        return True
    return False


if __name__ == "__main__":
    main()
