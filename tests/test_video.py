# -*- coding: utf-8 -*-
"""讀影片（engine/video_source.py、video_run.py）的測試：用準確度基準的記分板圖做一段假影片，
確認版面校正量得到倍率、影片時鐘跑得完、燈號變化有記到、場次資料夾（meta.video、問題報告）都有寫。
GitHub Actions 每次 push／PR 跑（python tests/test_video.py）。真的直播片段有其他玩家 ID，不放 GitHub。"""
import csv
import json
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_video_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')        # 不碰使用者的資料
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import video_source as vs  # noqa: E402
import video_run  # noqa: E402

BASE = os.path.join(ROOT, 'tests', 'baseline')
GAME = 'bbo_20261205_232805'
SRC_SCALE = 1.75          # 基準的記分板圖是桌機 1.75 倍畫面裁的（632×149）

# 記分板有答案、球數一直在變的幾張（照時間順序）
labels = [r for r in csv.DictReader(open(os.path.join(BASE, 'scoreboards.csv'), encoding='utf-8-sig'))
          if r['game'] == GAME and r['visible'] == '1']
picked, last = [], None
for r in labels:
    key = (r['balls'], r['strikes'], r['outs'])
    if key != last:
        picked.append(r)
        last = key
    if len(picked) >= 8:
        break
assert len(picked) >= 6, len(picked)
crops = [cv2.imread(os.path.join(BASE, 'scoreboards', GAME, f"c{int(r['idx']):04d}.png")) for r in picked]


def frame_with(sb, scale, size, rect):
    """假畫面：草地色背景＋記分板貼在遊戲範圍 rect 的右上角（照 scale 縮放）"""
    W, H = size
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (30, 30, 30)
    x1, y1, x2, y2 = rect
    img[y1:y2, x1:x2] = (40, 110, 50)
    s = cv2.resize(sb, (int(round(sb.shape[1] * scale / SRC_SCALE)), int(round(sb.shape[0] * scale / SRC_SCALE))),
                   interpolation=cv2.INTER_AREA if scale < SRC_SCALE else cv2.INTER_CUBIC)
    img[y1:y1 + s.shape[0], x2 - s.shape[1]:x2] = s
    return img


# 1. 版面校正：填滿畫面（各種倍率）、有黑邊／旁邊有欄位
for scale, size, rect in [(1.75, (3360, 1890), (0, 0, 3360, 1890)),
                          (1.0, (1920, 1080), (0, 0, 1920, 1080)),
                          (1.5, (1920, 1080), (0, 0, 1920, 1080)),
                          (1.2, (1920, 1080), (0, 0, 1920, 1080)),
                          (0.8, (1920, 1080), (0, 108, 1536, 972))]:
    s, r, sc = vs.calibrate_frame(frame_with(crops[0], scale, size, rect))
    assert s is not None and abs(s - scale) <= 0.03, (scale, s, sc)
    assert abs(r[2] - rect[2]) <= 6 and abs(r[1] - rect[1]) <= 6, (scale, rect, r)
print('版面校正 OK（1.75／1／1.5／1.2 倍填滿畫面、0.8 倍有黑邊）')

# 2. 假影片（1920×1080、每張記分板停 2 秒）跑完整個流程
fps, hold, lobby = 10, 2.0, 75
vid = os.path.join(TMP, 'fake_20261205_2300.avi')
wr = cv2.VideoWriter(vid, cv2.VideoWriter_fourcc(*'MJPG'), fps, (1920, 1080))
assert wr.isOpened(), '這台電腦的 OpenCV 寫不了 MJPG 影片'
frames = [frame_with(c, 1.0, (1920, 1080), (0, 0, 1920, 1080)) for c in crops]
hall = np.zeros((1080, 1920, 3), np.uint8)
hall[:] = (120, 90, 60)
for _ in range(int(fps * lobby)):      # 開頭先在大廳 75 秒（版面校正要跳過去找，大廳每秒只看 2 格）
    wr.write(hall)
for f in frames:
    for _ in range(int(fps * hold)):
        wr.write(f)
wr.release()

rc = video_run.main([vid, '--epoch', '2026-12-05 23:00', '--fps', '10'])
assert rc == 0, rc
caps = os.path.join(os.environ['BBO_DATA'], 'video', 'captures')
dirs = sorted(os.listdir(caps))
assert dirs == ['bbo_20261205_230000'], dirs          # 資料夾名字＝影片裡的時間
gd = os.path.join(caps, dirs[0])
meta = json.load(open(os.path.join(gd, 'meta.json'), encoding='utf-8'))
v = meta['video']
assert v['kind'] == 'other' and abs(v['ui_scale'] - 1.0) <= 0.02, v
assert abs(meta['minutes'] - (lobby + len(frames) * hold) / 60) < 0.05, meta['minutes']     # 影片時間，不是跑了多久
assert v['calibration']['at'][0] >= lobby, v['calibration']        # 記分板是大廳之後才出現的
ev = [r for r in csv.DictReader(open(os.path.join(gd, 'events.csv'), encoding='utf-8-sig')) if r['type'] == 'count']
assert len(ev) >= len(frames) - 2, (len(ev), len(frames))   # 燈號每換一次就記一次
# 只比上下半＋球數（局數在糊的記分板是用上下半交替推的，這段假影片中間跳過幾個半局，推不準是正常的）
got = [e['info'].lstrip('0123456789') for e in ev]
want = [f"{r['half']} B{r['balls']}S{r['strikes']}O{r['outs']}" for r in picked[1:]]
hit = sum(w in got for w in want)
assert hit >= len(want) - 2, (got, want)
iss = json.load(open(os.path.join(gd, 'issues.json'), encoding='utf-8'))
assert iss['summary']['source'] == 'video_other', iss['summary']
main_db = os.path.join(os.environ['BBO_DATA'], 'db')
for f in ('all_pitches.csv', 'pitchers.json'):     # 影片不能寫進平常比賽的資料庫（手機 HUD 用的）
    assert not os.path.exists(os.path.join(main_db, f)), f'影片不能寫進平常比賽的資料庫：{f}'
import store  # noqa: E402
games, _, _ = store._read_files(main_db)        # 假影片沒有投球（只有記分板），場次還是要在
assert any(g.startswith('bbo_20261205_230000') for g in games), ('影片的場次要放進 SQLite', list(games))
print(f'讀影片測試通過（假影片：大廳 {lobby} 秒＋記分板 {len(frames) * hold:.0f} 秒、記到 {len(ev)} 次燈號變化，對上答案 {hit}/{len(want)}）')

# 3. 影片字卡投票（2.0.19）：一球的字卡讀了好幾格，用讀到最多格的球種——最清楚那格剛好認錯（只出現一格）不能蓋過
import bbo_collector as bcol  # noqa: E402


class _NoWriter:
    def put(self, *a, **k):
        pass


def _fake_cards(seq):
    it = iter(seq)

    def read_card(z, ui_scale=1.0, lossy=False, allow_new=True):
        lab, sc, sp = next(it)
        return {'result': 'STRIKE', 'header_score': 0.9, 'pitch': lab, 'name_score': sc, 'speed': sp,
                'header_xy': (0, 0), 'mark_xy': (10, 10), 'mark_found': True, 'card_box': (0, 0, 20, 20)}
    return read_card


_orig_read_card = bcol.read_card
blank = np.zeros((1080, 1920, 3), np.uint8)
regions = {'zone': (580, 520, 1320, 1080)}
for seq, want_pitch, want_speed in [
        ([('JK滑球', 0.85, None), ('JK滑球', 0.86, 145.3), ('CK滑球', 0.90, 145.3), ('JK滑球', 0.84, 145.3)], 'JK滑球', 145.3),
        ([('CK滑球', 0.90, 145.3), ('JK滑球', 0.85, None), ('JK滑球', 0.84, None)], 'JK滑球', 145.3),  # 換球種時球速沿用原本那格
        ([('ES曲球', 0.82, 143.4), ('ES曲球', 0.90, 143.4)], 'ES曲球', 143.4)]:
    bcol.read_card = _fake_cards(seq)
    tk = bcol.PitchTracker(os.path.join(TMP, 'vote'), _NoWriter(), None, save_images=False)
    tk.lossy = True
    tk.start(0.0, {}, None, False)
    for k in range(len(seq)):
        tk.update(bcol.CARD_START + 0.05 * k, blank, regions, None)
    tk.close()
    assert tk.rows[-1]['pitch'] == want_pitch and float(tk.rows[-1]['speed']) == want_speed, (seq, tk.rows[-1])
# 同一張字卡又出現才算重複（≤4 秒）；連續兩顆一樣的球（同球種、同球速，隔 5 秒）兩顆都要記（2.0.20）
for gap, want_rows in ((5.0, 2), (2.0, 1)):
    tk = bcol.PitchTracker(os.path.join(TMP, 'dup'), _NoWriter(), None, save_images=False)
    tk.lossy = True
    for t0 in (0.0, gap):
        bcol.read_card = _fake_cards([('羅曼V2', 0.9, 169.4)] * 3)
        tk.start(t0, {}, None, False)
        for k in range(3):
            tk.update(t0 + bcol.CARD_START + 0.05 * k, blank, regions, None)
        tk.finish()
    tk.close()
    assert len(tk.rows) == want_rows, (gap, len(tk.rows))
bcol.read_card = _orig_read_card
print('字卡投票測試通過（只出現一格的誤認不會蓋過讀到好幾格的球種；隔 5 秒一樣的兩顆都記、隔 2 秒算重複）')

# 4. 你自己的框（2.0.34）：◎ 出現前那張畫面切下框那塊、收尾找 → mybox_col／mybox_row（直播真的畫面：框在左上那格）
import batbox  # noqa: E402
smp = cv2.imdecode(np.fromfile(os.path.join(ROOT, 'tests', 'baseline', 'mybox', 's1130_p0009.jpg'), np.uint8), cv2.IMREAD_COLOR)
c75 = np.zeros((810, 1440, 3), np.uint8)
x0, y0 = int(batbox.MY_ROI[0] * 0.75), int(batbox.MY_ROI[1] * 0.75)
c75[y0:y0 + smp.shape[0], x0:x0 + smp.shape[1]] = smp
pre_fr = cv2.resize(c75, (1920, 1080), interpolation=cv2.INTER_CUBIC)
for side_sb, want in (({}, ('0', '0')), ({'visible': True, 'batting': 'home', 'me_row': 'away'}, ('', ''))):
    bcol.read_card = _fake_cards([('羅曼V2', 0.9, 169.4)] * 2)
    tk = bcol.PitchTracker(os.path.join(TMP, 'mybox'), _NoWriter(), None, save_images=False)
    tk.start(0.0, side_sb, None, False, pre=[(-0.1, pre_fr)])
    for k in range(2):
        tk.update(bcol.CARD_START + 0.05 * k, blank, regions, None)
    tk.close()
    got = (str(tk.rows[-1]['mybox_col']), str(tk.rows[-1]['mybox_row']))
    assert got == want, (side_sb, got, tk.rows[-1].get('pitcher_side'))
bcol.read_card = _orig_read_card
print('你自己的框測試通過（◎ 前那張找到左上那格；我們守備時不找）')

# 5. 沒有樣板的球種不要硬套成只有後半一樣的（v2.0.82；觀戰「羅爾伸卡」7 球讀成「高津伸卡」）：把「V-二縫」的樣板拿掉，不可以變成「H-二縫」
import cardreader as cr  # noqa: E402
tpl = cr._templates()
vc = {f: cv2.copyMakeBorder(cv2.imdecode(np.fromfile(os.path.join(BASE, 'video_cards', f), np.uint8), cv2.IMREAD_COLOR),
                            30, 30, 30, 30, cv2.BORDER_REPLICATE)
      for f in ('bbo_20261208_211531_p0121.png', 'bbo_20261208_211531_p0291.png', 'bbo_20261130_000215_p0155.png')}


def _read_vc():
    return [cr.read_card(im, ui_scale=1.0, lossy=True, allow_new=False)['pitch'] for im in vc.values()]


assert _read_vc() == ['V-二縫'] * 3, _read_vc()
keep = {k: tpl[k] for k in ('name', 'vname', 'lname')}
half = cr.LOSSY_HALF_NAME
try:
    for k in keep:
        tpl[k] = [x for x in keep[k] if x[0] != 'V-二縫']
    got_new = _read_vc()
    cr.LOSSY_HALF_NAME = 0.0
    got_old = _read_vc()
finally:
    tpl.update(keep)
    cr.LOSSY_HALF_NAME = half
assert got_old == ['H-二縫'] * 3, got_old          # 以前會硬套
assert got_new == [None] * 3, got_new              # 現在留空（正式讀的時候變成「新球種N」，打完 Gemini 取名）
print('沒樣板的球種不硬套測試通過（V-二縫 樣板拿掉：以前讀成 H-二縫、現在留空）')
