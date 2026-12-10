# -*- coding: utf-8 -*-
"""藍圈的整條路線（P5-0／P5-1）：
1. 讀過的直播補（tools/dev/add_tracks.py）：假影片裡藍圈從投手丘往本壘跑，每一格都要記到。
2. 最後 0.25 秒往哪跑（mv_du、mv_dv）＋出手判斷（rel_p…，只記錄）寫回 pitches.csv（--reuse 不讀影片）。
3. 比賽當下（收集器 PitchTracker）：◎ 出現前在大範圍看到的藍圈也記進 tracks_full.jsonl、每一球寫變化幅度。
4. 分析：「往下 2.7 格」、每張卡的中位數、出手判斷的成績。
  python tests/test_tracks.py
"""
import csv
import json
import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import add_tracks as A  # noqa: E402

TMP = tempfile.mkdtemp(prefix='bbo_tracks_')
vid = os.path.join(TMP, 'v.avi')
FPS = 30
wr = cv2.VideoWriter(vid, cv2.VideoWriter_fourcc(*'MJPG'), FPS, (1920, 1080))
path = {}
for k in range(4 * FPS):
    t = k / FPS
    f = np.zeros((1080, 1920, 3), np.uint8)
    f[:] = (60, 140, 90)
    if 1.6 <= t <= 2.6:                                  # 藍圈：1.6 秒出現，從 (940,520) 往 (1000,860) 跑，2.2 秒停住
        a = min(1.0, (t - 1.6) / 0.6)
        x, y = 940 + 60 * a, 520 + 340 * a
        cv2.circle(f, (int(x), int(y)), 18, (255, 80, 30), 5)
        path[round(t, 3)] = (x, y)
    cv2.circle(f, (300, 300), 18, (255, 80, 30), 5)      # 範圍外的藍圈（UI 那邊）不算
    wr.write(f)
wr.release()
gd = os.path.join(TMP, 'bbo_20261211_010000')
os.makedirs(gd)
with open(os.path.join(gd, 'meta.json'), 'w', encoding='utf-8') as f:
    json.dump({'video': {'path': vid, 'epoch': 1000.0, 'rect': [0, 0, 1920, 1080]}}, f)
with open(os.path.join(gd, 'pitches.csv'), 'w', encoding='utf-8-sig') as f:
    f.write('idx,unix_time,result\n7,1002.0,STRIKE\n8,,BALL\n')     # 藍圈在 2.0 秒被收集器看到（影片 2.0 秒）
n, ok = A.add_tracks(gd, log=lambda *a: None)
with open(os.path.join(gd, 'tracks_full.jsonl'), encoding='utf-8') as f:
    lines = [json.loads(x) for x in f]
assert n == 2 and len(lines) == 1 and lines[0]['idx'] == 7 and ok == 1, (n, ok, lines)
pts = lines[0]['pts']
first, last = pts[0], pts[-1]
assert -0.45 <= first[0] <= -0.35, first          # 2.0 秒之前 0.4 秒（1.6 秒）就開始有藍圈
assert all(len(p[1]) == 1 for p in pts), pts       # 範圍外的藍圈不算
assert abs(first[1][0][0] - 940) < 6 and abs(first[1][0][1] - 520) < 6, first
assert abs(last[1][0][0] - 1000) < 6 and abs(last[1][0][1] - 860) < 6, last
assert 0.55 <= last[0] <= 0.65, last               # 停住後還看得到，看到 2.6 秒
assert len(pts) >= 25, len(pts)
print(f'藍圈整條路線測試通過（{len(pts)} 格，從 {first[1][0][:2]} 到 {last[1][0][:2]}）')

# 2. 變化幅度＋出手判斷寫回 pitches.csv（藍圈 0.6 秒從 (940,520) 直直跑到 (1000,860)：最後 0.25 秒往右 25、往下 142 像素）
import movement  # noqa: E402
with open(os.path.join(gd, 'pitches.csv'), 'w', encoding='utf-8-sig') as f:
    f.write('idx,unix_time,result,loc_x,loc_y,zone_hand,batter_hand\n7,1002.0,STRIKE,1000,860,R,R\n8,,BALL,,,R,R\n')
A.main([gd, '--reuse', '--no-store'])
with open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig') as f:
    rows = list(csv.DictReader(f))
r = rows[0]
assert abs(float(r['mv_du']) - 25 / movement.ZW) < 0.04 and abs(float(r['mv_dv']) - 141.7 / movement.ZH) < 0.06, r
assert 0.5 <= float(r['mv_vis']) <= 0.7, r
assert 0.0 <= float(r['rel_p']) <= 1.0 and abs(float(r['rel_left']) - 0.4) < 0.08 and r['rel_votes'], r
assert rows[1]['mv_du'] == '' and rows[1]['rel_p'] == '', rows[1]           # 沒有路線的球留空
assert os.path.exists(os.path.join(gd, 'pitches.pre_tracks.csv'))
print(f"變化幅度、出手判斷寫回測試通過（往右 {r['mv_du']}、往下 {r['mv_dv']}、看得到 {r['mv_vis']} 秒；好球帶外機率 {r['rel_p']}）")

# 3. 比賽當下：◎ 出現前（大範圍）看到的藍圈 → early，◎ 之後每一張的 trk 也記；收尾寫 tracks_full.jsonl＋變化幅度
import bbo_collector as bcol  # noqa: E402


class _NoWriter:
    def put(self, *a, **k):
        pass


def _card(z, ui_scale=1.0, lossy=False, allow_new=True):
    return {'result': 'BALL', 'header_score': 0.9, 'pitch': '測試球', 'name_score': 0.95, 'speed': 150.0,
            'header_xy': (0, 0), 'mark_xy': (1000 - 580, 860 - 520), 'mark_found': True, 'card_box': (0, 0, 20, 20)}


orig = bcol.read_card
bcol.read_card = _card
blank = np.zeros((1080, 1920, 3), np.uint8)
regions = {'zone': (580, 520, 1320, 1080)}
lv = os.path.join(TMP, 'live')
tk = bcol.PitchTracker(lv, _NoWriter(), None, save_images=False)
ring = lambda t: [[round(940 + 60 * min(1, (t + 0.3) / 0.6), 1), round(520 + 340 * min(1, (t + 0.3) / 0.6), 1), 40.0]]
early = [(10.0 + t, [ring(t)[0]]) for t in (-0.3, -0.2, -0.1)] + [(8.0, [[900.0, 500.0, 40.0]])]   # 8.0：太久以前的不算
tk.start(10.0, {}, None, False, early=early)
for k in range(30):
    t = k / 30
    tk.update(10.0 + t, blank, regions, tuple(ring(t)[0]), trk=ring(t))
tk.close()
bcol.read_card = orig
with open(os.path.join(lv, 'tracks_full.jsonl'), encoding='utf-8') as f:
    d = json.loads(f.readline())
assert d['live'] and d['pts'][0][0] == -0.3 and len(d['pts']) == 33, d['pts'][:4]
r = tk.rows[-1]
assert r['result'] == 'BALL' and abs(float(r['mv_dv']) - 141.7 / movement.ZH) < 0.08 and r['mv_vis'] != '', r
print(f"比賽當下整條路線測試通過（◎ 前 3 格＋之後 30 格；往下 {r['mv_dv']}）")

# 4. 分析
assert movement.cells_text(0.15, 0.885) == '往下 2.7 格', movement.cells_text(0.15, 0.885)
assert movement.cells_text(-0.4, 0.05) == '往左 1.2 格' and movement.cells_text(0.05, -0.1) == '幾乎直直進來'
hist = [{'card': 'P1', 'pitch': '指叉', 'result': 'STRIKE', 'mv_du': '0.02', 'mv_dv': str(0.7 + 0.01 * i)} for i in range(5)]
prof = movement.Profile(hist)
assert prof.text(['P1'], '指叉') == '往下 2.2 格' and prof.text(['P2'], '指叉') is None
assert movement.Profile(hist[:2]).text(['P1'], '指叉') is None             # 少於 3 球不說
lines = movement.game_lines([dict(hist[0], pitcher_side='opp')], hist)
assert lines and lines[0].startswith('指叉：往下 2.1 格（6 球）'), lines
ex = [{'card': 'P1', 'pitch': '指叉', 'result': 'BALL', 'rel_p': '0.9', 'rel_left': '0.3', 'rel_votes': '指叉:0.6|速球:0.4',
       'loc_x': '1200', 'loc_y': '830', 'zone_hand': 'R', 'loc_source': 'mark', 'zone_u': '2', 'zone_v': '0.5'},
      {'card': 'P1', 'pitch': '速球', 'result': 'STRIKE', 'rel_p': '0.2', 'rel_left': '0.25', 'rel_votes': '速球:1.0',
       'loc_x': '950', 'loc_y': '830', 'zone_hand': 'R', 'loc_source': 'mark', 'zone_u': '0.5', 'zone_v': '0.5'}]
res = movement.exam(ex, [{'card': 'P1', 'pitch': '指叉'}] * 6 + [{'card': 'P1', 'pitch': '速球'}] * 6)
assert res['n'] == 2 and res['ok'] == 2 and res['sure'] == 1 and res['sure_ok'] == 1 and res['p1'] == 2, res
assert '猜對 100%' in movement.exam_line(res), movement.exam_line(res)
shutil.rmtree(TMP, ignore_errors=True)
print('變化幅度、出手判斷分析測試通過')
