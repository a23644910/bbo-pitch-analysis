# -*- coding: utf-8 -*-
"""讀過的直播補藍圈的整條路線（tools/dev/add_tracks.py，P5-0）：假影片裡藍圈從投手丘往本壘跑，每一格都要記到。
  python tests/test_tracks.py
"""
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
shutil.rmtree(TMP, ignore_errors=True)
print(f'藍圈整條路線測試通過（{len(pts)} 格，從 {first[1][0][:2]} 到 {last[1][0][:2]}）')
