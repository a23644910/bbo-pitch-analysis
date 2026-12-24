# -*- coding: utf-8 -*-
"""筆電清楚畫面的兩個讀錯（v2.0.84，使用者 12/23 說做準確度基準時抓到的）：
1. 沒有樣板的「BK滑球」整體 0.883 對到「CK滑球」→ 分四段比，差的那個字那一段只有 0.58
2. 風速「9」沒有樣板 → 讀成 0（有風向箭頭卻寫 0 m）
"""
import csv
import os
import sys
import tempfile

os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_lap_t_')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import cardreader as CR  # noqa: E402
import sbreader as SB  # noqa: E402

D = os.path.join(ROOT, 'tests', 'baseline', 'laptop')
fail = 0


def check(name, ok, info=''):
    global fail
    fail += not ok
    print(('OK   ' if ok else 'FAIL ') + name + ('' if ok else f'  {info}'))


def imread(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)


def name_row(f):
    c = imread(os.path.join(D, 'cards', f))
    _, _, x, y, w = CR.find_header(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY))
    cx = x + w // 2
    return c[y + 34:y + 56, max(0, cx - 62):cx + 62]


with open(os.path.join(D, 'cards.csv'), encoding='utf-8') as fh:
    cards = list(csv.DictReader(fh))
bk = [r['file'] for r in cards if r['pitch'] == 'BK滑球']
T = CR._templates()
all_names = T['name']
check('BK滑球 有樣板 → 讀到 BK滑球', len(bk) == 3 and all(CR.read_name(name_row(f), allow_new=False)[0] == 'BK滑球' for f in bk))
T['name'] = [t for t in all_names if t[0] != 'BK滑球']           # 還沒看過這個球種時（真正的情況）
got = [CR.read_name(name_row(f), allow_new=False)[0] for f in bk]
check('BK滑球 還沒有樣板 → 不能認成 CK滑球（留空，當新球種）', got == [None] * 3, got)
T['name'] = all_names
# 每一種有樣板的球種，把自己的樣板拿掉：只差一個字的也不能認成別的（H-二縫／V-二縫 兩種都有樣板，不算）
bad = []
seen = {}
for r in cards:
    if r['known'] == '1' and r['pitch'] not in ('H-二縫', 'V-二縫'):
        seen.setdefault(r['pitch'], r['file'])
for lab, f in seen.items():
    T['name'] = [t for t in all_names if t[0] != lab]
    g = CR.read_name(name_row(f), allow_new=False)[0]
    if g is not None:
        bad.append((lab, g))
T['name'] = all_names
check(f'{len(seen)} 種球拿掉自己的樣板 → 都不會認成別的球種', not bad, bad)

W = SB._wind_speed
check('有箭頭讀到 0 → 9；沒有箭頭 → 0', (W('0', 90), W('0', None)) == (9, 0))
check('其他數字照舊、讀不到還是空的', (W('3', 90), W('8', 0), W(None, 90), W(None, None)) == (3, 8, None, None))
check('0、9 分不開 → 看有沒有箭頭', (W(None, 45, [(0.9, '0'), (0.88, '9')]), W(None, None, [(0.9, '9'), (0.88, '0')])) == (9, 0))
check('分不開的不是 0、9，或都不像 → 不猜', (W(None, 45, [(0.9, '6'), (0.88, '8')]), W(None, 45, [(0.4, '0'), (0.39, '9')])) == (None, None))
s = SB.read_scoreboard(imread(os.path.join(D, 'scoreboards', 'bbo_20261219_203008', 'c0604.png')), lossy=True)
check('9 m 的記分板 → 9、有風向', s.get('wind_speed') == 9 and s.get('wind_dir') is not None, s)

print('\n全部通過' if not fail else f'\n{fail} 個沒過')
sys.exit(1 if fail else 0)
