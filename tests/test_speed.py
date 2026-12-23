# -*- coding: utf-8 -*-
"""字卡球速（v2.0.83，工作單 #11）：比賽當下沒讀到的、收尾換讀法；小雜點不要當成小數點；不合理的留空。

    python tests/test_speed.py

字卡圖是桌機 12/14～12/22 比賽當下真的沒讀到球速的（只有字卡，沒有玩家名字）。
"""
import csv
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_speed_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import bbo_collector as bc  # noqa: E402
import cardreader as cr  # noqa: E402

BASE = os.path.join(ROOT, 'tests', 'baseline')
fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {'' if ok else info}")
    if not ok:
        fails.append(name)


def img(*p):
    return cv2.imdecode(np.fromfile(os.path.join(BASE, *p), np.uint8), cv2.IMREAD_COLOR)


def whole(im):
    return 0, 0, im.shape[1], im.shape[0]


def same(v, want):
    return v is not None and abs(v - float(want)) < 0.05


# 1. 真的沒讀到的字卡：收尾換讀法讀得到；光掃過數字的 2 張留空，不亂猜
rows = list(csv.DictReader(open(os.path.join(BASE, 'cards_blur.csv'), encoding='utf-8')))
cards = {r['file']: img('cards_blur', r['file']) for r in rows}
got = {r['file']: cr.reread_speed(cards[r['file']], whole(cards[r['file']])) for r in rows}
bad = [(r['file'], r['speed'], got[r['file']]) for r in rows if r['readable'] == '1' and not same(got[r['file']], r['speed'])]
ck(f"沒讀到的 {sum(r['readable'] == '1' for r in rows)} 張都讀回來", len(rows) >= 20 and not bad, str(bad))
ck('光掃過數字的留空', all(got[r['file']] is None for r in rows if r['readable'] == '0'))

# 2. Windows 放大 1.75 倍的畫面、字卡在畫面中間：先切下來、縮回原尺寸再讀
wrong, n = [], 0
for r in rows[:12]:
    im = cards[r['file']]
    z = np.full((560, 740, 3), 90, np.uint8)
    z[200:200 + im.shape[0], 300:300 + im.shape[1]] = im
    big = cv2.resize(z, None, fx=1.75, fy=1.75, interpolation=cv2.INTER_CUBIC)
    box = [int(round(v * 1.75)) for v in (300, 200, 300 + im.shape[1], 200 + im.shape[0])]
    v = cr.reread_speed(big, box, 1.75)
    n += same(v, r['speed'])
    if v is not None and not same(v, r['speed']):
        wrong.append((r['file'], r['speed'], v))
ck('放大 1.75 倍的畫面也讀得到（放大又縮回來會更糊：至少 9／12），沒有讀錯', n >= 9 and not wrong, f'{n} {wrong}')
ck('切到空的、沒有字卡 → None', cr.reread_speed(np.zeros((50, 50, 3), np.uint8), (0, 0, 0, 0)) is None
   and cr.reread_speed(np.zeros((90, 170, 3), np.uint8), (0, 0, 170, 90)) is None)


# 3. 收集器：每一格都沒讀到 → 收尾讀一次；當下讀到的不動；字卡圖怪怪的也不會擋住這一球
class _W:
    def put(self, *a, **k):
        pass


def play(card_img, speed, reread=None):
    """假裝一球：每一格 read_card 都回同一張字卡（speed＝當下讀到的球速）"""
    h, w = card_img.shape[:2]

    def fake(z, ui_scale=1.0, lossy=False, allow_new=True):
        z[:h, :w] = card_img
        return {'result': 'STRIKE', 'header_score': 0.99, 'pitch': '四縫線', 'name_score': 0.99, 'speed': speed,
                'header_xy': (40, 6), 'mark_xy': (10, 10), 'mark_found': True, 'card_box': (0, 0, w, h)}
    keep = bc.read_card, bc.reread_speed
    bc.read_card = fake
    calls = []

    def spy(*a, **k):
        calls.append(1)
        return (reread or keep[1])(*a, **k)
    bc.reread_speed = spy
    try:
        tk = bc.PitchTracker(os.path.join(TMP, f'g{len(os.listdir(TMP))}'), _W(), None, save_images=False)
        tk.start(0.0, {}, None, False)
        for k in range(6):
            tk.update(bc.CARD_START + 0.05 * k, np.zeros((1080, 1920, 3), np.uint8), {'zone': (580, 520, 1320, 1080)}, None)
        tk.finish()
        tk.close()
    finally:
        bc.read_card, bc.reread_speed = keep
    return tk, len(calls)


one = next(r for r in rows if r['readable'] == '1')
tk, n = play(cards[one['file']], None)
ck('收集器：沒讀到球速 → 收尾讀到、只讀一次、有記數', same(float(tk.rows[-1]['speed'] or 0), one['speed']) and n == 1 and tk.speed_reread == 1,
   str((tk.rows[-1]['speed'], n)))
tk, n = play(cards[one['file']], 151.2)
ck('收集器：當下讀到的照舊，不重讀', float(tk.rows[-1]['speed']) == 151.2 and n == 0 and tk.speed_reread == 0)
blank = next(r for r in rows if r['readable'] == '0')
tk, n = play(cards[blank['file']], None)
ck('收集器：還是讀不到 → 空白，照樣記這一球', tk.rows[-1]['speed'] == '' and tk.rows[-1]['pitch'] == '四縫線' and tk.speed_reread == 0)


def boom(*a, **k):
    raise ValueError('x')


tk, n = play(cards[one['file']], None, reread=boom)
ck('收集器：讀法出錯也照樣記這一球', len(tk.rows) == 1 and tk.rows[-1]['speed'] == '')

# 4. 小雜點被當成小數點（讀直播；143.7 → 14.3、151.7 → 1.51）
want = {'bbo_20261208_211531_p0336.png': 143.7, 'bbo_20261208_211531_p0246.png': 151.7, 'bbo_20261208_211531_p0342.png': 141.8,
        'bbo_20261208_211531_p0563.png': 137.4, 'bbo_20261208_211531_p0679.png': 156.5, 'bbo_20261130_000215_p0299.png': 150.1}


def vread(f):
    im = cv2.copyMakeBorder(img('video_cards', f), 30, 30, 30, 30, cv2.BORDER_REPLICATE)
    return cr.reread_speed(im, whole(im))


res = {f: vread(f) for f in want}
ck('直播 6 張：雜點不當小數點', all(same(res[f], v) for f, v in want.items()), str(res))
ck('「3」斷掉一角、剩下的像「1」（133.6 會變 113.6）→ 留空', vread('bbo_20261208_211531_p0224.png') is None)

# 5. 不合理的球速留空；少讀開頭的「1」照舊補回來
keep = cr._read_speed_mask
z = np.zeros((23, 124, 3), np.uint8)
try:
    out = []
    for v in (14.3, 15.5, 47.2, 143.3, None, 96.0):
        cr._read_speed_mask = lambda m, k, lossy, v=v: v
        out.append((cr.read_speed(z), cr.read_speed(z, lossy=True)))
finally:
    cr._read_speed_mask = keep
ck('14.3、15.5 → 空白；47.2 → 147.2；143.3 不變；196 不可能 → 空白',
   out == [(None, None), (None, None), (147.2, 147.2), (143.3, 143.3), (None, None), (None, None)], str(out))

print()
print('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails))
sys.exit(1 if fails else 0)
