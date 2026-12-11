# -*- coding: utf-8 -*-
"""集氣條（v2.0.46）：投手頭上那條藍色的條讀幾成、看台的藍色不算、收集器寫進你們這隊投的球、讀過的直播補。
  python tests/test_charge.py
"""
import csv
import json
import os
import re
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
chs = [0.3, 0.4, 0.5, 0.6, 0.65, 0.75, 0.8, 0.85, 0.92, 0.95, 0.98, 1.0]
rows_c = [{'pitcher_side': 'me', 'card': 'P1', 'pit_charge': str(c), 'speed': str(140 + i), 'pitch': 'X',
           'mv_bu': '0', 'mv_bv': str(0.1 + 0.05 * i)} for i, c in enumerate(chs)]
rows_c += [{'pitcher_side': 'me', 'card': 'P2', 'pit_charge': str(c), 'speed': str(120 + i), 'pitch': 'Y',
            'mv_bu': '0', 'mv_bv': str(0.5 + 0.05 * i)} for i, c in enumerate(chs)]     # 另一個球種本來就慢、轉多：不能混在一起比
cl = learn.charge_lines(rows_c)
check('報告：同一張卡同一個球種比自己：集越多越快、轉越多', '跟球速相關 +1.00（24 球）' in cl[1] and '跟轉彎相關 +0.9' in cl[1]
      and '集 9 成以上比不到 7 成快 +7.5 km/h（2 組）' in cl[1] and '轉彎 2.' in cl[1], str(cl))
# 對手打擊：9 成以上 10 球（揮 8：打出去 4（界內 2 上壘 1）、揮空 4）、不到 7 成 10 球（揮 2：都打出去）
oc = [{'pitcher_side': 'me', 'pit_charge': '0.95', 'pitch': 'X', 'source': 'video_own', 'strikes': '0', 'balls': '0',
       'result': 'CONTACT' if i < 4 else 'STRIKE' if i < 8 else 'BALL', 'swing': '1' if i < 8 else '0',
       'outcome': ['safe', 'out', 'foul', 'foul'][i] if i < 4 else ''} for i in range(10)]
oc += [{'pitcher_side': 'me', 'pit_charge': '0.5', 'pitch': 'X', 'source': 'video_own', 'strikes': '0', 'balls': '0',
        'result': 'CONTACT' if i < 2 else 'STRIKE', 'swing': '1' if i < 2 else '0', 'outcome': ''} for i in range(10)]
cl2 = learn.charge_lines(oc)
check('報告：集多少 → 對手揮了幾 %、揮空幾 %', any('9 成以上 10 球 對手揮 80%、揮了揮空 50%' in x and '不到 7 成 10 球 對手揮 20%、揮了揮空 0%' in x
                                         for x in cl2), str(cl2))

# 照球數調過：集滿的球都在兩好球（打者本來就常揮、常揮空）、點放都在兩好球前 → 不調看起來集滿揮空多；
# 兩種球數裡集滿、點放其實一樣 → 調過之後一樣
def mk(ch, k, two, sw, miss):
    return [{'pitcher_side': 'me', 'pit_charge': str(ch), 'pitch': 'X', 'source': 'video_own', 'strikes': '2' if two else '0',
             'balls': '0', 'result': 'STRIKE' if i < miss else 'CONTACT' if i < sw else 'BALL',
             'swing': '1' if i < sw else '0', 'outcome': 'out' if miss <= i < sw else ''} for i in range(k)]
cc = (mk(0.95, 40, True, 30, 18) + mk(0.95, 20, False, 8, 2)        # 集滿：兩好球 40 球（揮 75%、揮空 60%）、兩好球前 20 球（40%、25%）
      + mk(0.5, 20, True, 15, 9) + mk(0.5, 40, False, 16, 4))         # 點放：兩好球 20 球（揮 75%、揮空 60%）、兩好球前 40 球（40%、25%）
cl3 = learn.charge_lines(cc)
alls = [x for x in cl3 if '對手打擊（全部）' in x]
adj = [x for x in cl3 if '照球數調過' in x]
nums = re.findall(r'對手揮 (\d+)%、揮了揮空 (\d+)%', adj[0]) if adj else []
check('報告：照球數調過（兩好球時本來就常揮空，不算成集氣的）', alls and '9 成以上 60 球 對手揮 63%、揮了揮空 53%' in alls[0]
      and '不到 7 成 60 球 對手揮 52%、揮了揮空 42%' in alls[0] and len(nums) == 2 and nums[0] == nums[1]
      and any(x.strip().startswith('兩好球前：') for x in cl3) and any(x.strip().startswith('兩好球：') for x in cl3), str(cl3))
# 點放看用途（使用者 12/11）：① 搶好球（好球帶內、對方不揮）② 同點（跟上一球同一點、比較壞，對方心急揮空）③ 點放特別多的場次
def pt(u, v, ch, res, sw, b, s, inn):
    return {'pitcher_side': 'me', 'pit_charge': str(ch), 'pitch': 'X', 'source': 'video_own', 'game': 'g1', 'inning': str(inn),
            'half': 'top', 'balls': str(b), 'strikes': str(s), 'result': res, 'swing': sw, 'zone_hand': 'R', 'zone_u': '0.5',
            'loc_source': 'mark', 'loc_x': str(867 + u * 166.7), 'loc_y': str(749 + v * 160)}
lr = []
for i in range(6):
    lr += [pt(0.8, 0.2, 0.95, 'STRIKE', '0', 0, 0, i), pt(1.04, 0.2, 0.4, 'STRIKE', '1', 0, 1, i)]   # 集滿塞右上 → 同一點偏外的點放、揮空
for i in range(6):
    lr += [pt(0.5, 0.5, 0.5, 'STRIKE', '0', 0, 0, 10 + i)]                                           # 點放塞好球帶、看著進
ll = learn._light_lines(lr, lr)
check('點放看用途：搶好球看著進、同點揮空、點放多的場次列出來',
      any('搶好球' in x and '點放 6 球 看著進的好球 100%' in x and '集 9 成以上 6 球 看著進的好球 100%' in x for x in ll)
      and any('同點' in x and '點放 6 球（好球帶外 100%）對手揮 100%、揮了揮空 100%' in x for x in ll)
      and any('點放特別多的場次' in x and 'g1 12/18 球' in x for x in ll), str(ll))
# 被打出去的球沒有字卡（位置是打到那一刻的藍圈，loc_source ring）也要算進去（2.0.50 漏掉 → 「被打出去 0%」「揮空 100%」）
cr = []
for i in range(6):
    a = pt(0.8, 0.2, 0.95, 'STRIKE', '0', 0, 0, 20 + i)
    b = pt(0.82, 0.22, 0.95, 'CONTACT', '', 0, 1, 20 + i)
    b.update(loc_source='ring', outcome='safe' if i < 2 else 'out')
    cr += [a, b]
lc = learn._light_lines(cr, cr)
check('被打出去的球（藍圈位置）也算：搶好球的被打出去、同點的揮了打到',
      any('搶好球' in x and '集 9 成以上 12 球 看著進的好球 50%、被打出去 50%（上壘 2 球）' in x for x in lc)
      and any('同點' in x and '集 9 成以上 6 球（好球帶外 0%）對手揮 100%、揮了揮空 0%' in x for x in lc), str(lc))
shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
