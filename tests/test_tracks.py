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
assert abs(float(r['mv_bu'])) < 0.05 and abs(float(r['mv_bv'])) < 0.05, r      # 直直跑：沒有轉彎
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

# 4. 轉彎：直直往下跑，最後 0.25 秒往右彎 200 像素 → 往右轉約 3.6 格（扣掉本來就在走的）
pts = []
for k in range(-30, 34):
    t = k / 60
    x = 950 + (200 * (t / 0.25) ** 2 if t > 0 else 0) if t <= 0.25 else 1150
    y = 600 + 400 * (min(t, 0.25) + 0.5)
    pts.append([round(t, 3), [[x, y, 40.0]]])
m = movement.late({'loc_x': '1150', 'loc_y': '900'}, {'pts': pts})
assert abs(float(m['mv_bu']) - 200 / movement.ZW) < 0.1 and abs(float(m['mv_bv'])) < 0.05, m
assert movement.direction(float(m['mv_bu']), float(m['mv_bv'])) == '右', m
assert movement.direction(-0.5, 0.5) == '左下' and movement.direction(0.05, 0.05) == ''
print(f"轉彎測試通過（往右 {m['mv_bu']}、往下 {m['mv_bv']}）")

# 5. 分析
assert movement.cells_text(0.15, 0.885) == '往下 2.7 格', movement.cells_text(0.15, 0.885)
assert movement.cells_text(-0.4, 0.05) == '往左 1.2 格' and movement.cells_text(0.05, -0.1) == '幾乎直直進來'
hist = [{'card': 'P1', 'pitch': '指叉', 'result': 'STRIKE', 'mv_bu': '0.0', 'mv_bv': str(bv), 'speed': str(sp)}
        for bv, sp in ((0.5, 140), (0.7, 145), (0.9, 150)) for _ in range(3)]
prof = movement.Profile(hist)
assert prof.text(['P1'], '指叉') == '往下轉 2.1 格（145 以下 1.8、150 以上 2.7）', prof.text(['P1'], '指叉')
assert prof.text(['P1'], '指叉', short=True) == '往下轉 1.8～2.7 格' and prof.text(['P2'], '指叉') is None
assert movement.Profile(hist[:3]).text(['P1'], '指叉') == '往下轉 1.5 格'          # 球速都一樣：不分快慢
assert movement.Profile(hist[:2]).text(['P1'], '指叉') is None                     # 少於 3 球不說
assert movement.Profile([dict(h, mv_bv='0.05') for h in hist]).text(['P1'], '指叉') == '幾乎不轉'
lines = movement.game_lines([dict(hist[0], pitcher_side='opp')], hist)
assert lines and lines[0].startswith('指叉：往下轉'), lines
me = {'pitcher_side': 'opp', 'mybox_col': '0', 'mybox_row': '0'}
sw = [dict(me, result='STRIKE', pitch='大滑球', mv_bu='-1.2', mv_bv='0.2', swing_score='50')] * 3 + \
     [dict(me, result='CONTACT', mv_bu='0.05', mv_bv='0.0')] * 4 + [dict(me, result='BALL', pitch='速球', mv_bu='0', mv_bv='0', swing_score='20')] * 4 + \
     [dict(me, result='STRIKE', pitch='大滑球', mv_bu='-1.2', mv_bv='0.2', swing_score='50', pitcher_side='me')]       # 你投的不算
sl = movement.swing_lines(sw)
assert '轉不到 1 格 8 球 揮 50%、打到 100%' in sl[0] and '3 格以上 3 球 揮 100%、打到 0%' in sl[0], sl
assert sl[1] == '轉 2 格以上你揮空的球種：大滑球 3 次', sl
wr = [{'card': 'P1', 'pitch': 'X', 'result': 'STRIKE', 'mv_bu': '0', 'pit_wx': '晴', 'weather': w,
       'mv_bv': str({'晴': 0.9, '陰': 0.6, '雨': 0.75}[w])} for w in ('晴', '陰', '雨') * 10]
assert movement.weather_line(wr) == '投手卡的天氣 vs 這局：轉彎是平常的 天氣對到 1.20 倍（10 球）｜無關 1.00 倍（10 球）｜被剋 0.80 倍（10 球）', movement.weather_line(wr)
assert movement.weather_line(wr[:9]) == ''          # 每一種不到 10 球不說
ex = [{'card': 'P1', 'pitch': '指叉', 'result': 'BALL', 'rel_p': '0.9', 'rel_left': '0.3', 'rel_votes': '指叉:0.6|速球:0.4',
       'loc_x': '1200', 'loc_y': '830', 'zone_hand': 'R', 'loc_source': 'mark', 'zone_u': '2', 'zone_v': '0.5'},
      {'card': 'P1', 'pitch': '速球', 'result': 'STRIKE', 'rel_p': '0.2', 'rel_left': '0.25', 'rel_votes': '速球:1.0',
       'loc_x': '950', 'loc_y': '830', 'zone_hand': 'R', 'loc_source': 'mark', 'zone_u': '0.5', 'zone_v': '0.5'}]
res = movement.exam(ex, [{'card': 'P1', 'pitch': '指叉'}] * 6 + [{'card': 'P1', 'pitch': '速球'}] * 6)
assert res['n'] == 2 and res['ok'] == 2 and res['sure'] == 1 and res['sure_ok'] == 1 and res['p1'] == 2, res
assert '猜對 100%' in movement.exam_line(res), movement.exam_line(res)
print('變化幅度、出手判斷分析測試通過')

# 5. 被打出去的球（tools/dev/contact_check.py，只讀）：藍圈停住＝可靠、沒停住（鏡頭切走）不算；好球帶內 % 加上可靠的；路線猜球種
import random  # noqa: E402
import contact_check as CC  # noqa: E402
cg = os.path.join(TMP, 'bbo_20261211_020000')
os.makedirs(cg)
rng = random.Random(3)
crow, ctrk = [], []


def ring_path(fx, fy, curve, stop, cut=False):
    pts = []
    for k in range(-15, 15):                  # 30 fps：-0.5 秒出現、0 秒到、之後停住 stop 秒
        t = k / 30
        if t > (0 if cut else stop) + 1e-6:
            break
        a = min(1.0, (t + 0.5) / 0.5)
        x = 950 + (fx - 950) * a + curve * a ** 3
        y = 500 + (fy - 500) * a
        pts.append([round(t, 3), [[x + (curve if a >= 1 else 0) * 0, y, 40.0]]])
    return pts


idx = 0
for i in range(40):                            # 有字卡的好壞球：直球直直進來、曲球最後往右彎 60 像素
    idx += 1
    kind = '直球' if i % 2 else '曲球'
    fx, fy = 900 + rng.uniform(0, 130), 760 + rng.uniform(0, 140)
    curve = 0 if kind == '直球' else 60
    crow.append({'idx': idx, 'result': 'STRIKE' if i % 3 else 'BALL', 'pitch': kind, 'pitcher_id': 'P1', 'pitcher_side': 'opp',
                 'loc_x': f'{fx + curve:.1f}', 'loc_y': f'{fy:.1f}', 'loc_source': 'mark', 'zone_u': '0.5', 'zone_v': '0.5',
                 'zone_hand': 'R', 'balls': '0', 'strikes': '0'})
    ctrk.append({'idx': idx, 't0': 0, 'fps': 30, 'pts': ring_path(fx, fy, curve, 0.3)})
for i in range(10):                            # 打出去：6 球藍圈停住（可靠，好球帶內）、4 球到一半鏡頭切走
    idx += 1
    cut = i >= 6
    fx, fy = 950, (820 if not cut else 640)
    crow.append({'idx': idx, 'result': 'CONTACT', 'pitcher_id': 'P1', 'pitcher_side': 'opp', 'loc_x': str(fx), 'loc_y': str(fy),
                 'loc_source': 'ring', 'zone_hand': 'R', 'balls': '0', 'strikes': '0'})
    ctrk.append({'idx': idx, 't0': 0, 'fps': 30, 'pts': ring_path(fx, fy if not cut else 900, 0, 0.3, cut=False)[:12 if cut else 99]})
with open(os.path.join(cg, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=sorted({k for r in crow for k in r}))
    w.writeheader()
    w.writerows(crow)
with open(os.path.join(cg, 'tracks_full.jsonl'), 'w', encoding='utf-8') as f:
    for d in ctrk:
        f.write(json.dumps(d) + '\n')
out = []
res = CC.run([cg], log=out.append)
cat = res['cat']['全部']
assert cat['停住（可靠）'] == 6 and cat['停住（可靠）'] + cat['沒停住'] + cat['追不到路線'] + cat['只看到停住'] == 10, (dict(cat), out)
g = res['grp']['all']
assert g[0] == 40 and g[2] == 6 and g[3] == 6 and g[4] == 10, g     # 有字卡 40 球、可靠的打出去 6 球都在好球帶內
n, t1, t2, base = res['exam']
assert n == 40 and t1 >= 36 and t2 == 40, res['exam']                 # 直球／曲球從路線分得出來
assert sum(res['guess'].values()) == 6 and res['guess']['直球'] == 6, res['guess']
assert any('停住（可靠） 6' in x for x in out), out
print('被打出去的球：落點可不可靠、好球帶內 %、路線猜球種測試通過')

# 6. 一次比賽紀錄的自我檢查（tools/dev/session_check.py，只讀）：跑得完、球種表認得幾格、你投球的按鍵／集氣條
import session_check as SC  # noqa: E402
with open(os.path.join(cg, 'pitches.csv'), encoding='utf-8-sig') as f:
    srows = list(csv.DictReader(f))
srows[0].update(pit_menu='直球:上|?:最上', pitcher_side='me', key_pitch='w', key_hold='0.8', pit_charge='0.9')
with open(os.path.join(cg, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=list(srows[0]))
    w.writeheader()
    w.writerows(srows)
sout = []
info = SC.check(cg, log=sout.append)
SC.learned_lines(log=sout.append)
assert info == {'rows': 50, 'cards': 1} and any('認得 1/2 格' in x for x in sout) and any('記到按鍵 1 球（W 1' in x and '集氣條 1 球' in x for x in sout), sout
print('一次比賽紀錄的自我檢查測試通過')

# 7. v2.0.54：打出去的球藍圈有沒有停在本壘（ring_ok）→ 落點可靠才算進好球帶內 %；路線的樣子（path_f）→ 猜球種
import report  # noqa: E402


def contact_track(stop, cut=False, live=False, jitter=0.0, off=(0, 0)):
    pts = []
    for k in range(-15, 15):
        t = k / 30
        if t > (0 if cut else stop) + 1e-6:
            break
        a = min(1.0, (t + 0.5) / 0.5)
        j = jitter * (1 if k % 2 else -1) if a >= 1 else 0
        pts.append([round(t, 3), [[950 + j, 500 + 320 * a + j, 40.0]]])
    d = {'idx': 1, 'pts': pts}
    if live:
        d['live'] = True
    return d, {'result': 'CONTACT', 'loc_x': str(950 + off[0]), 'loc_y': str(820 + off[1]), 'loc_source': 'ring', 'zone_hand': 'R'}


d, r = contact_track(0.2)
assert movement.ring_fields(r, d) == {'ring_stop': '0.20', 'ring_ok': '1'}, movement.ring_fields(r, d)
d, r = contact_track(0.2, cut=True)
assert movement.ring_fields(r, d)['ring_ok'] == '0', movement.ring_fields(r, d)            # 跑到一半鏡頭切走
d, r = contact_track(0.2, live=True, jitter=2.0, off=(4, -3))                              # 比賽當下：找圈比較粗、跟落點差幾像素
assert movement.ring_fields(r, d)['ring_ok'] == '1', movement.ring_fields(r, d)
d, r = contact_track(0.2, jitter=2.0)                                                      # 影片的門檻比較嚴
assert movement.ring_fields(r, d)['ring_ok'] == '0', movement.ring_fields(r, d)
assert movement.ring_fields(dict(r, result='STRIKE'), d) == {}
movement.fill(r, contact_track(0.2)[0])
assert r['ring_ok'] == '1' and len(r['path_f'].split(',')) == 6, r
rz = dict(r, zone_u='0.5', zone_v='0.4')
assert report.reliable_loc(rz) and not report.reliable_loc(dict(rz, ring_ok='0')) and not report.reliable_loc(dict(rz, ring_ok=''))
assert report.reliable_loc({'loc_source': 'mark', 'zone_u': '0.5', 'loc_x': '1', 'loc_y': '1'})
import learn  # noqa: E402
assert learn._uv(dict(rz, ring_ok='0')) is None and learn._uv(dict(rz, ring_ok='')) is not None   # 舊資料（沒有 ring_ok）照舊算
print('打出去的球：藍圈停在本壘才算可靠（影片、比賽當下）測試通過')

gr = []
for i in range(30):                      # 同一張卡：直球直直來、曲球最後往右彎 → 路線的樣子分得開
    kind = '直球' if i % 2 else '曲球'
    dd = ring_path(950, 820, 0 if kind == '直球' else 60, 0.3)
    rr = {'idx': i, 'result': 'STRIKE', 'pitch': kind, 'pitcher_id': 'P9', 'zone_hand': 'R', 'loc_x': str(950 + (0 if kind == '直球' else 60)),
          'loc_y': '820', 'loc_source': 'mark'}
    movement.fill(rr, {'pts': dd})
    gr.append(rr)
for kind, curve in (('?', 60), ('?', 0)):
    rr = {'idx': 99, 'result': 'CONTACT', 'pitcher_id': 'P9', 'zone_hand': 'R', 'loc_x': str(950 + curve), 'loc_y': '820', 'loc_source': 'ring'}
    movement.fill(rr, {'pts': ring_path(950, 820, curve, 0.3)})
    gr.append(rr)
n_, t1_, t2_, base_ = movement.guess_exam(gr)
assert n_ == 30 and t1_ >= 28 and t2_ == 30, (n_, t1_, t2_, base_)
assert movement.guess_types(gr) == 2 and gr[-2]['pitch_guess'] == '曲球' and gr[-1]['pitch_guess'] == '直球', gr[-2:]
assert '第一名' in movement.guess_line(gr) and '打出去而且落點可靠的 2 球' in movement.guess_line(gr), movement.guess_line(gr)
hs = [{'pitcher_side': 'opp', 'result': 'BALL', 'pitch': '直球'}] * 36 + [{'pitcher_side': 'opp', 'result': 'CONTACT', 'pitch_guess': '直球'}] * 4 + \
     [{'pitcher_side': 'opp', 'result': 'STRIKE', 'pitch': '曲球'}] * 40 + [{'pitcher_side': 'me', 'result': 'CONTACT', 'pitch_guess': '曲球'}] * 9
assert '直球 10%、曲球 0%' in movement.hit_share_line(hs), movement.hit_share_line(hs)      # 你投的不算
assert movement.hit_share_line(hs[:30]) == ''                                                   # 不到 40 球不列
print('打出去的球用路線猜球種測試通過（含每個球種被打出去的比例）')
shutil.rmtree(TMP, ignore_errors=True)
