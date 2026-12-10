# -*- coding: utf-8 -*-
"""打擊框＋好球帶白框（engine/batbox.py、tools/dev/add_boxes.py）的測試：用樣板畫假的畫面。
- 白框位置 → 左右打（左打往右 30 像素）
- 四個角都在、少一個角（被打者擋住）都找得到框；只有好球帶白框、沒有框時不能亂找
- 黃色的角認成 yellow
- 1360×768、3360×1890（Windows 放大）的畫面一樣找得到（3D 畫面照比例）
- add_boxes：假影片＋假場次，被打出去那球補上框、每一球補上左右打、藍圈前看得到框的那球補上你自己的框
- 你自己的框（find_mybox）：兩部直播真的畫面（tests/baseline/mybox：出手後、藍圈出現前那張，只切框那塊）
GitHub Actions 每次跑（python tests/test_batbox.py）。"""
import csv
import json
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import batbox as B  # noqa: E402

T = np.load(os.path.join(ROOT, 'engine', 'batbox_templates.npz'))


def canvas(hand='R'):
    f = np.zeros((1080, 1920, 3), np.uint8)
    f[:] = (60, 140, 90)
    f[820:] = (70, 120, 190)                       # 內野紅土
    x = B.ZONE_X[hand]
    cv2.rectangle(f, (int(x), 749), (int(x + 166.7), 909), (225, 230, 230), 3)
    return f


def put_corners(f, rect, color='white', skip=()):
    t = T[color]
    big = cv2.resize(t, None, fx=1 / B.WORK, fy=1 / B.WORK, interpolation=cv2.INTER_LINEAR)
    if color == 'yellow':
        rgb = np.dstack([np.clip(big * 0.2, 0, 255), np.clip(big * 0.95, 0, 255), big]).astype(np.uint8)  # 黃（BGR）
    else:
        rgb = np.dstack([big, big, big]).astype(np.uint8)
    x1, y1, x2, y2 = [int(round(v)) for v in rect]
    h, w = big.shape
    off = int(round(B.CORNER / B.WORK))
    for name, img, (x, y) in (('tl', rgb, (x1 - off, y1 - off)), ('tr', rgb[:, ::-1], (x2 - w + 1 + off, y1 - off)),
                              ('bl', rgb[::-1], (x1 - off, y2 - h + 1 + off)), ('br', rgb[::-1, ::-1], (x2 - w + 1 + off, y2 - h + 1 + off))):
        if name not in skip:
            f[y:y + h, x:x + w] = img
    return f


def box_rect(hand, cu, cv, w=1.24, h=1.21):
    x = B.ZONE_X[hand]
    zw, zh = B.ZONE_W / B.WORK, B.ZONE_Y[1] - B.ZONE_Y[0]
    return (x + (cu - w / 2) * zw, B.ZONE_Y[0] + (cv - h / 2) * zh, x + (cu + w / 2) * zw, B.ZONE_Y[0] + (cv + h / 2) * zh)


def close(a, b, tol=6):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# 白框：左右打
for hand in ('R', 'L'):
    z, h = B.zone_frame(canvas(hand))
    assert h == hand and abs(z[0] - B.ZONE_X[hand]) < 4, (hand, z, h)
assert B.find_box(canvas('R')) is None, '只有白框不能找到打者框'
assert B.zone_frame(np.zeros((1080, 1920, 3), np.uint8)) == (None, None)

# 框：四個角、少一個角、黃色、左打
cases = [('R', 0.6, 0.4, 'white', ()), ('R', 0.4, 0.6, 'white', ('bl',)), ('L', 0.6, 0.6, 'white', ()),
         ('R', 0.4, 0.4, 'yellow', ())]
for hand, cu, cv, color, skip in cases:
    rect = box_rect(hand, cu, cv, *((1.1, 1.06) if color == 'yellow' else ()))
    f = put_corners(canvas(hand), rect, color, skip)
    b = B.find_box(f)
    assert b and close(b['rect'], rect), (hand, cu, cv, color, b, rect)
    assert b['color'] == color, (color, b)
    z, h = B.zone_frame(f)
    rel = B.relative(b['rect'], h, z)
    assert abs((rel[0] + rel[2]) / 2 - cu) < 0.04 and abs((rel[1] + rel[3]) / 2 - cv) < 0.04, (rel, cu, cv)
    # 別的解析度（3D 畫面照比例）：筆電 1360×768、桌機放大 3360×1890
    for W, H in ((1360, 768), (3360, 1890)):
        b2 = B.find_box(cv2.resize(f, (W, H), interpolation=cv2.INTER_AREA if W < 1920 else cv2.INTER_LINEAR))
        assert b2 and close(b2['rect'], rect, 8), (W, b2, rect)

# 投票：同一個框出現兩格以上才算（只有一格、又不是四個角都在 → 不算）
v = B.BoxVote()
v.add({'rect': (1, 2, 3, 4), 'n': 3, 'score': 0.7, 'color': 'white'})
assert v.result() is None
v.add({'rect': (2, 2, 3, 4), 'n': 3, 'score': 0.7, 'color': 'white'})
assert v.result()['frames'] == 2

# add_boxes：假影片（30 fps、4 秒），第 2 秒藍圈出現、2.4～2.9 秒畫面上有框（右打、框在右上）
import add_boxes  # noqa: E402
tmp = tempfile.mkdtemp(prefix='bbo_box_test_')
vid = os.path.join(tmp, 'v.avi')
wr = cv2.VideoWriter(vid, cv2.VideoWriter_fourcc(*'MJPG'), 30, (1920, 1080))
rect = box_rect('R', 0.6, 0.4)
for i in range(120):
    t = i / 30
    f = canvas('R' if t < 3.0 else 'L')
    if 2.4 <= t <= 2.9 or 1.6 <= t <= 1.8:      # 1.6～1.8 秒：藍圈出現前（你自己打擊時整個打席都看得到）
        f = put_corners(f, rect)
    wr.write(f)
wr.release()
gd = os.path.join(tmp, 'bbo_20261201_200000')
os.makedirs(gd)
with open(os.path.join(gd, 'meta.json'), 'w', encoding='utf-8') as f:
    json.dump({'video': {'path': vid, 'epoch': 1000.0, 'rect': [0, 0, 1920, 1080]}}, f)
with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=['idx', 'unix_time', 'result', 'batter_hand'])
    w.writeheader()
    w.writerows([{'idx': 1, 'unix_time': 1002.0, 'result': 'CONTACT', 'batter_hand': 'L'},
                 {'idx': 2, 'unix_time': 1003.5, 'result': 'BALL', 'batter_hand': ''}])
n, nz, nc, nb = add_boxes.add_boxes(gd, log=lambda *a: None)
assert (n, nz, nc, nb) == (2, 2, 1, 1), (n, nz, nc, nb)
with open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig') as f:
    r1, r2 = list(csv.DictReader(f))
assert r1['batter_hand'] == 'R' and r1['zone_hand'] == 'R' and r2['batter_hand'] == 'L', (r1, r2)   # 頭盔說 L、白框是 R → 用白框
assert abs(float(r1['box_cu']) - 0.6) < 0.04 and abs(float(r1['box_cv']) - 0.4) < 0.04 and r1['box_color'] == 'white', r1
assert r2['box_cu'] == '' and os.path.exists(os.path.join(gd, 'pitches.pre_box.csv'))
assert r1['swing'] == '1' and r2['swing'] == '0', (r1['swing'], r2['swing'], r2['swing_score'])   # 打出去＝有揮；沒動＝沒揮
assert (r1['mybox_col'], r1['mybox_row'], r1['mybox_src']) == ('2', '0', 'corner') and r2['mybox_col'] == '', r1   # 右上那格
add_boxes.add_boxes(gd, log=lambda *a: None, mybox_only=True)                    # 只補你的框：揮棒、框不動
with open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig') as f:
    q1, q2 = list(csv.DictReader(f))
assert (q1['mybox_col'], q1['mybox_row']) == ('2', '0') and q1['box_cu'] == r1['box_cu'] and q2['swing'] == '0', (q1, q2)

# 揮棒：打者那一側連續兩張大變化（棒子掃過去）→ 揮；只有小晃動 → 沒揮
def cut_scene(f):
    yy, xx = np.indices(f.shape[:2])                                 # 換成完全不一樣的畫面（相鄰兩張差 60 以上）
    g = np.zeros_like(f)
    g[(yy // 80 + xx // 80) % 2 == 0] = 255
    return g


def batter_frames(hand, swing):
    out = []
    x0, y0, x1, y1 = B.SWING_REGION[hand]
    for k in range(11):
        f = canvas(hand)
        dx = 12 if k % 2 else 0                                      # 待機的小晃動
        cv2.rectangle(f, (x0 + 60 + dx, y0 + 80), (x0 + 160 + dx, y0 + 500), (200, 200, 230), -1)   # 站著的打者
        if swing and k == 4:                                         # 揮到一半：身體開始轉
            cv2.rectangle(f, (x0 + 40, y0 + 60), (x0 + 260, y0 + 560), (90, 90, 100), -1)
        if swing and k >= 5:                                         # 棒子掃到前面、身體轉過去（相鄰兩張差 27、32，跟直播的揮棒差不多）
            cv2.rectangle(f, (x0 + 200, y0 + 60), (x1 - 10, y0 + 560), (90, 90, 100), -1)
        if swing == 'cut' and k >= 6:                                # 鏡頭切走（盜壘、暴投）：整個畫面換掉
            f = cut_scene(f)
        out.append(f)
    return out
for hand in ('R', 'L'):
    for sw in (False, True):
        st = B.SwingTrack()
        for k, f in enumerate(batter_frames(hand, sw)):
            st.add(k * 0.1, B.swing_patch(f, hand))
        res, sc = st.result()
        assert res == ('1' if sw else '0'), (hand, sw, res, sc)
        st2 = B.SwingTrack()                                         # 3360×1890（Windows 放大）一樣
        for k, f in enumerate(batter_frames(hand, sw)):
            st2.add(k * 0.1, B.swing_patch(cv2.resize(f, (3360, 1890)), hand))
        assert st2.result()[0] == res, (hand, sw, st2.result())
        assert st.result(yes=B.SWING_YES_LIVE)[0] == res, (hand, sw)       # 比賽當下比較嚴的門檻：這兩個一樣分得出來
    st = B.SwingTrack()                                              # 沒揮、0.6 秒鏡頭切走 → 切走之前的沒揮
    for k, f in enumerate(batter_frames(hand, 'cut')):
        st.add(k * 0.1, B.swing_patch(f, hand))
    res, sc = st.result()
    assert st.cut and res == '1' and sc < B.SWING_CUT_SUM, (hand, res, sc)   # 'cut' 也有揮（k=4、5）：切走前的揮棒還在
    frames = batter_frames(hand, False)
    frames = frames[:6] + [cut_scene(frames[0])] * 5
    st = B.SwingTrack()
    for k, f in enumerate(frames):
        st.add(k * 0.1, B.swing_patch(f, hand))
    res, sc = st.result()
    assert st.cut and res == '0' and abs(st.dt - 0.1) < 1e-6, (hand, res, sc, st.dt)
    th = B.swing_thumb(cv2.resize(frames[0], (3360, 1890)), hand)
    assert th.shape == (188, 120, 3) and B.swing_strip([(0.0, th), (0.1, th)]).shape == (188, 240, 3)
# 分析用：比賽當下的用分數重新判斷、直播的用存的
assert B.swing_of({'result': 'BALL', 'swing': '1', 'swing_score': '40.6', 'source': 'live'}) == ''
assert B.swing_of({'result': 'STRIKE', 'swing': '1', 'swing_score': '47', 'source': 'live'}) == '1'
# 12/10 標答案：比賽當下 44.2、44.7 是沒揮（看完球放鬆、鏡頭拉近）→ 45 以下不算揮；45.0 是揮
assert B.swing_of({'result': 'STRIKE', 'swing': '1', 'swing_score': '44.7', 'source': 'live'}) == ''
assert B.swing_of({'result': 'STRIKE', 'swing': '1', 'swing_score': '45.0', 'source': 'live'}) == '1'
assert B.swing_of({'result': 'BALL', 'swing': '1', 'swing_score': '106.4'}) == ''              # 鏡頭切換
assert B.swing_of({'result': 'STRIKE', 'swing': '1', 'swing_score': '40.6', 'source': 'video_own'}) == '1'
assert B.swing_of({'result': 'STRIKE', 'swing': '0', 'swing_score': '', 'source': 'live'}) == '0'
assert B.swing_of({'result': 'CONTACT'}) == '1'
print(f"打擊框測試通過：左右打、四角／三角、黃框、1360／3360 畫面、投票、揮棒、補直播（框中心 {r1['box_cu']}, {r1['box_cv']}）")

# 你自己的框（v2.0.34）：直播真的畫面，出手後、藍圈出現前那張（my_crop 切下來的那塊，0.75 倍）
# 四個角（白）優先；黃色的角在糊的直播上對不到 → 找淡藍框本身；隊友、對手打擊時（沒有你的框）不能亂找
with open(os.path.join(ROOT, 'tests', 'baseline', 'mybox', 'labels.csv'), encoding='utf-8') as f:
    labs = list(csv.DictReader(f))
bad = []
for lb in labs:
    img = cv2.imdecode(np.fromfile(os.path.join(ROOT, 'tests', 'baseline', 'mybox', lb['file']), np.uint8), cv2.IMREAD_COLOR)
    got = B.find_mybox(img, lb['hand'] or None, 0.75, B.MY_ROI[:2])
    want = (int(lb['col']), int(lb['row']), lb['src']) if lb['col'] != '' else None
    if (got and (got['col'], got['row'], got['src'])) != want and not (got is None and want is None):
        bad.append((lb['file'], want, got))
    for k in ('w', 'h'):     # 看圖量過大小的：差 0.04 以內（框的大小跟著打者卡、天氣，要記）
        if lb.get(k) and (not got or got[k] is None or abs(got[k] - float(lb[k])) > 0.04):
            bad.append((lb['file'], k, lb[k], got and got[k]))
assert not bad, bad
n_my = sum(1 for lb in labs if lb['col'] != '')
assert n_my >= 15 and len(labs) - n_my >= 12, (n_my, len(labs))
# 同一張畫面整張給、放大 1.75 倍（桌機 Windows 放大）也一樣
img = cv2.imdecode(np.fromfile(os.path.join(ROOT, 'tests', 'baseline', 'mybox', 's1130_p0009.jpg'), np.uint8), cv2.IMREAD_COLOR)
full = np.zeros((810, 1440, 3), np.uint8)
x0, y0 = int(B.MY_ROI[0] * 0.75), int(B.MY_ROI[1] * 0.75)
full[y0:y0 + img.shape[0], x0:x0 + img.shape[1]] = img
for fr in (full, cv2.resize(full, (3360, 1890), interpolation=cv2.INTER_CUBIC)):
    got = B.find_mybox(fr, 'R')
    assert got and (got['col'], got['row']) == (0, 0), got
    c, sc, off = B.my_crop(fr)
    got = B.find_mybox(c, 'R', sc, off)
    assert got and (got['col'], got['row']) == (0, 0), got
print(f'你自己的框測試通過：真的畫面 {len(labs)} 張（你的框 {n_my} 張、別人打擊 {len(labs) - n_my} 張）')

# 好球帶跟著左右打（report.zone_uv／outside）：右打右邊一點點的壞球、左打算好球帶內
import report as R  # noqa: E402
r = {'loc_x': '1045', 'loc_y': '830', 'zone_u': '0.94', 'zone_v': '0.53', 'loc_source': 'mark', 'zone_hand': 'R'}
assert R.outside(r) is True and R.cell_uv(r) == '帶外-右'           # 舊的固定框會算好球帶內（0.94）
r['zone_hand'] = 'L'
assert R.outside(r) is False and R.cell_uv(r) == '中右'
r = {'loc_x': '880', 'loc_y': '830', 'zone_u': '0.08', 'zone_v': '0.53', 'loc_source': 'mark', 'batter_hand': 'L'}
assert R.outside(r) is True and R.outside(r, R.CHASE_MARGIN) is True   # 左打的左邊 17 像素外：明顯的壞球
r = {'zone_u': '0.94', 'zone_v': '0.53', 'loc_source': 'mark'}          # 不知道左右打：照舊用固定框
assert R.outside(r) is False
print('好球帶分左右打測試通過')
