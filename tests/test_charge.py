# -*- coding: utf-8 -*-
"""集氣條（v2.0.46）：投手頭上那條藍色的條讀幾成、看台的藍色不算、收集器寫進你們這隊投的球、讀過的直播補。
  python tests/test_charge.py
"""
import csv
import json
import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

TMP = tempfile.mkdtemp(prefix='bbo_charge_')
os.environ['BBO_DATA'] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import charge  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info and not ok else ''))
    if not ok:
        fails.append(name)


def bar(f, x, y, fill, k=1.0):
    """畫一條集氣條：左邊白色棒球、深色的槽、藍色集到 fill（UI 像素 × k）"""
    L, H = int(191 * k), int(20 * k)
    cv2.circle(f, (int(x - 16 * k), int(y + H / 2)), int(14 * k), (245, 245, 245), -1)
    cv2.rectangle(f, (x, y), (x + L, y + H), (30, 30, 30), -1)
    if fill > 0:
        cv2.rectangle(f, (x, y), (x + int(L * fill), y + H), (235, 150, 20), -1)
    return f


bg = lambda w, h: np.full((h, w, 3), (60, 140, 90), np.uint8)
f = bar(bg(1920, 1080), 853, 420, 0.6)
v1 = charge.read(f)
v2 = charge.read(cv2.resize(f, (3360, 1890), interpolation=cv2.INTER_CUBIC), 1.75, stride=3)
v3 = charge.read(f, 1.0, stride=2)
v4 = charge.read(bar(bg(1360, 768), 560, 300, 0.6))                    # 筆電：UI 一樣大
v5 = charge.read(cv2.imdecode(cv2.imencode('.jpg', f, [cv2.IMWRITE_JPEG_QUALITY, 70])[1], 1))
check('集到 6 成：1920／放大 1.75 倍／跳像素／筆電 1360／jpg', all(v is not None and abs(v - 0.6) < 0.04 for v in (v1, v2, v3, v4, v5)),
      str((v1, v2, v3, v4, v5)))
check('集滿', abs(charge.read(bar(bg(1920, 1080), 853, 420, 1.0)) - 1.0) < 0.02)
g = bg(1920, 1080)
cv2.rectangle(g, (900, 450), (1000, 470), (235, 150, 20), -1)       # 看台、招牌上的藍色（沒有棒球、沒有槽）
check('沒有條 → None；藍色的招牌不算', charge.read(bg(1920, 1080)) is None and charge.read(g) is None)

# 收集器：你們這隊投球，◎ 前看到的條 → pit_charge、pit_charge_t；對手投的不寫
import bbo_collector as bcol  # noqa: E402


class _NoWriter:
    def put(self, *a, **k):
        pass


def _card(z, ui_scale=1.0, lossy=False, allow_new=True):
    return {'result': 'STRIKE', 'header_score': 0.9, 'pitch': '測試球', 'name_score': 0.95, 'speed': 150.0,
            'header_xy': (0, 0), 'mark_xy': (400, 300), 'mark_found': True, 'card_box': (0, 0, 20, 20)}


orig = bcol.read_card
bcol.read_card = _card
blank = np.zeros((1080, 1920, 3), np.uint8)
got = []
for sb in ({'visible': True, 'batting': 'home', 'me_row': 'away'}, {'visible': True, 'batting': 'away', 'me_row': 'away'}):
    tk = bcol.PitchTracker(os.path.join(TMP, 'c'), _NoWriter(), None, save_images=False)
    tk.start(10.0, sb, None, False, charge_seen=[(2.0, 0.9), (7.0, 0.3), (7.4, 0.7), (7.6, 0.8), (9.9, 0.5)])   # 2.0 太早、9.9 太近
    tk.update(10.3, blank, {'zone': (580, 520, 1320, 1080)}, None)
    tk.close()
    got.append({k: tk.rows[-1].get(k) for k in ('pitcher_side', 'pit_charge', 'pit_charge_t')})
bcol.read_card = orig
check('收集器：你投的寫最長集到幾成、最後看到的時間；對手投的不寫',
      got[0] == {'pitcher_side': 'me', 'pit_charge': '0.80', 'pit_charge_t': '-2.40'} and not got[1].get('pit_charge'), str(got))

# 讀過的直播補（假影片：◎ 前 3 秒開始集、前 2 秒放開，集到 9 成）
import add_charge as AC  # noqa: E402
vid = os.path.join(TMP, 'v.avi')
wr = cv2.VideoWriter(vid, cv2.VideoWriter_fourcc(*'MJPG'), 30, (1920, 1080))
for k in range(8 * 30):
    t = k / 30
    fr = bg(1920, 1080)
    if 3.0 <= t <= 4.0:
        bar(fr, 853, 420, min(0.9, (t - 3.0) * 0.9 / 1.0))
    wr.write(fr)
wr.release()
gd = os.path.join(TMP, 'bbo_20261211_220000')
os.makedirs(gd)
json.dump({'video': {'path': vid, 'epoch': 1000.0, 'rect': [0, 0, 1920, 1080]}, 'ui_scale': 1.0}, open(os.path.join(gd, 'meta.json'), 'w'))
with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as fo:
    fo.write('idx,unix_time,result,pitcher_side\n1,1006.0,STRIKE,me\n2,1006.0,STRIKE,opp\n')
n, ok = AC.add_charge(gd, step=1, log=lambda *a: None)
rows = list(csv.DictReader(open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig')))
check('讀過的直播補：你投的那球集到 9 成、約 ◎ 前 2 秒放開；對手投的不看', n == 1 and ok == 1 and abs(float(rows[0]['pit_charge']) - 0.9) < 0.05
      and -2.1 <= float(rows[0]['pit_charge_t']) <= -1.9 and rows[1]['pit_charge'] == '', str(rows))

import learn  # noqa: E402
cl = learn.charge_lines([{'pitcher_side': 'me', 'pit_charge': str(0.3 + 0.1 * i), 'speed': str(140 + i), 'pitch': 'X',
                          'mv_bu': '0', 'mv_bv': str(0.1 * i)} for i in range(8)])
check('報告：集氣跟球速、最後轉多少的相關', '球速（比這個球種平常快多少）相關 +1.00' in cl[0] and '轉多少相關 +1.00' in cl[0], str(cl))
shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
