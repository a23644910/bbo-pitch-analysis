# -*- coding: utf-8 -*-
"""壘包（v2.0.77）＋你常太早按的球種（movement.Timing）。

    python tests/test_bases.py

真的畫面：tests/baseline/bases/（12/19 筆電 1360×768 的 count 整張畫面，只切左上角菱形那一塊、沒有玩家 ID；labels.csv＝看圖標的答案）。
"""
import csv
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
os.environ['BBO_DATA'] = tempfile.mkdtemp()
import bases  # noqa: E402

D = os.path.join(ROOT, 'tests', 'baseline', 'bases')
fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {'' if ok else info}")
    if not ok:
        fails.append(name)


def full_frame(crop, w=1360, h=768, scale=1.0):
    """菱形那一塊貼回整張畫面（其他地方黑的）；scale＝Windows 放大的畫面"""
    x0, y0, x1, y1 = bases.ROI
    im = np.zeros((h, w, 3), np.uint8)
    im[y0:y1, x0:x1] = crop
    if scale != 1.0:
        im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
    return im


def main():
    with open(os.path.join(D, 'labels.csv'), encoding='utf-8-sig') as f:
        labs = list(csv.DictReader(f))
    crops = [(r, cv2.imread(os.path.join(D, r['file']))) for r in labs]
    print('真的畫面（24 張）')
    for name, kw in (('1360', {}), ('1920', {'w': 1920, 'h': 1080}), ('放大 1.75 倍', {'w': 1920, 'h': 1080, 'scale': 1.75})):
        s = kw.get('scale', 1.0)
        got = [(r['file'], r['bases'], bases.read(full_frame(c, **kw), s)) for r, c in crops]
        bad = [g for g in got if g[1] != g[2]]
        ck(f'{name}：每一張都對（有人的壘、沒人、跑者在兩壘中間算沒人）', not bad, bad)
    bad = []
    for r, c in crops:
        ok, enc = cv2.imencode('.jpg', full_frame(c), [cv2.IMWRITE_JPEG_QUALITY, 60])
        v = bases.read(cv2.imdecode(enc, cv2.IMREAD_COLOR))
        if v != r['bases']:
            bad.append((r['file'], r['bases'], v))
    ck('jpg 壓得比較糊也對', not bad, bad)
    ck('有人的壘：一壘、二壘、一二壘、二三壘都有', {r['bases'] for r in labs} >= {'1', '2', '12', '23', '0'})

    print('讀不到的不亂說')
    ck('黑畫面 → None', bases.read(np.zeros((768, 1360, 3), np.uint8)) is None)
    ck('全白畫面 → None', bases.read(np.full((768, 1360, 3), 255, np.uint8)) is None)
    rng = np.random.default_rng(1)
    noise = sum(1 for _ in range(20) if bases.read(rng.integers(0, 256, (768, 1360, 3), dtype=np.uint8)) is not None)
    ck('雜訊畫面 20 張 → 都讀不到', noise == 0, noise)
    c = crops[4][1].copy()                         # 一壘有人那張，菱形被蓋住一半（像 TAB 蓋住）
    c[:, :100] = 30
    ck('被蓋住一半 → None', bases.read(full_frame(c)) is None)
    ck('畫面太小 → None', bases.read(np.zeros((200, 150, 3), np.uint8)) is None)

    print('投球之前那一刻')
    reads = [(10.0, '0'), (10.3, '1'), (10.6, None), (10.9, '12'), (11.8, '123')]
    ck('◎ 前 0.4 秒以前最後一次讀到的（None 跳過）', bases.pick(reads, 11.5) == '12' and bases.pick(reads, 11.0) == '1')
    ck('太久以前的不算', bases.pick(reads, 20.0) == '')
    ck('壘上幾個人、怎麼寫', bases.runners('13') == 2 and bases.runners('0') == 0 and bases.runners('') is None
       and bases.label('13') == '一三壘有人' and bases.label('0') == '壘上沒人' and bases.label('123') == '滿壘')

    print('以前的場次用 count 整張畫面補（add_bases）')
    import add_bases
    rows = [{'idx': str(i + 1), 'unix_time': str(t)} for i, t in enumerate((100.0, 110.0, 120.0, 130.0))]
    reads = [(99.0, '0'), (101.5, '1'), (111.0, None), (119.8, '13'), (125.0, '2')]
    n = add_bases.assign(rows, reads)
    ck('每一球用上一球之後、這一球之前最後讀到的', n == 4 and [r['bases'] for r in rows] == ['0', '1', '1', '2'], [r.get('bases') for r in rows])
    rows[0]['bases'] = '3'
    add_bases.assign(rows, reads)
    ck('已經有的不改', rows[0]['bases'] == '3')
    g = tempfile.mkdtemp()
    os.makedirs(os.path.join(g, 'count'))
    ev = [['type', 'idx', 'unix_time', 'time', 'info']]
    for i, (r, c) in enumerate(crops[:6]):
        cv2.imwrite(os.path.join(g, 'count', f'c{i + 1:04d}_full.jpg'), full_frame(c))
        ev.append(['count', i + 1, f'{1000 + 10 * i:.3f}', '', ''])
    with open(os.path.join(g, 'events.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        csv.writer(f).writerows(ev)
    with open(os.path.join(g, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=['idx', 'unix_time', 'result'])
        w.writeheader()
        for i in range(6):
            w.writerow({'idx': i + 1, 'unix_time': f'{1005 + 10 * i:.3f}', 'result': 'STRIKE'})
    out = add_bases.add_bases(g, log=lambda *a: None)
    ck('場次資料夾：讀畫面、寫回 pitches.csv、留備份', [r['bases'] for r in out] == [r['bases'] for r, _ in crops[:6]]
       and os.path.exists(os.path.join(g, 'pitches.pre_bases.csv')), [r.get('bases') for r in out])

    print('收集器：每一球多一欄 bases')
    import bbo_collector
    ck('pitches.csv 有 bases 欄', bases.FIELD in bbo_collector.PitchTracker.FIELDS)

    print('你常太早按的球種（movement.Timing）')
    import movement
    rows = []
    for i in range(30):                                     # 四縫線：藍圈看到到落點 0.42 秒；你按得剛好
        rows.append({'pitch': '四縫線', 'result': 'STRIKE', 'rel_left': '0.22', 'key_swing': 'S', 'key_dt': '-0.12', 'pitcher_side': 'opp'})
    for i in range(30):                                     # AP卡特球：晚到 0.15 秒；你 10 次裡 6 次早 0.20 秒以上
        rows.append({'pitch': 'AP卡特球', 'result': 'BALL', 'rel_left': '0.37'})
    for i in range(10):
        rows.append({'pitch': 'AP卡特球', 'result': 'STRIKE', 'key_swing': 'S', 'key_dt': '-0.32' if i < 6 else '-0.15', 'pitcher_side': 'opp'})
    for i in range(30):                                     # S-曲球：晚到 0.2 秒，但你按得剛好 → 不提醒
        rows.append({'pitch': 'S-曲球', 'result': 'STRIKE', 'rel_left': '0.42', 'key_swing': 'S', 'key_dt': '-0.14', 'pitcher_side': 'opp'})
    for i in range(10):                                     # 沒打過的 CF曲球：晚到 0.2 秒 → 不提醒（v2.0.87：晚到的球你沒有比較常早按）
        rows.append({'pitch': 'CF曲球', 'result': 'BALL', 'rel_left': '0.42'})
    for i in range(10):                                     # 晚到 0.05 秒、沒打過 → 不提醒
        rows.append({'pitch': 'V-二縫', 'result': 'BALL', 'rel_left': '0.27'})
    for i in range(6):                                      # 被打出去的球用路線猜的球種也算
        rows.append({'pitch': '', 'pitch_guess': 'AP卡特球', 'result': 'CONTACT', 'key_swing': 'D', 'key_dt': '-0.15', 'pitcher_side': 'opp'})
    ck('舊算法的到達時間（沒有 mv_ver）不算', not movement.Timing(rows).dt and movement.Timing(rows).tip('AP卡特球') is None)
    for r in rows:
        r['mv_ver'] = movement.MV_VER
    tm = movement.Timing(rows)
    t = tm.tip('AP卡特球')
    ck('常太早按的球種 → 提醒（幾次裡幾次早）', t and t['k'] == 'early' and t['early'] == 6 and t['n'] == 16 and abs(t['late'] - 0.15) < 1e-6, t)
    ck('晚到但你按得剛好 → 不提醒', tm.tip('S-曲球') is None and tm.tip('四縫線') is None)
    ck('沒打過的球種 → 不提醒（算得出晚到幾秒）', tm.tip('CF曲球') is None and abs(tm.late_by('CF曲球') - 0.20) < 1e-6 and tm.tip('V-二縫') is None)
    ck('一句話', '常太早按' in tm.text('AP卡特球') and '晚一點按' in tm.text('AP卡特球') and tm.text('CF曲球') == tm.text('四縫線') == '')
    tm.add({'pitch': '四縫線', 'result': 'STRIKE', 'key_swing': 'S', 'key_dt': '-0.4', 'pitcher_side': 'opp', 'mv_ver': movement.MV_VER})
    ck('一球一球加（手機）', len(tm.dt['四縫線']) == 31)
    import learn
    ln = learn.late_pitch_lines(rows)
    ck('每晚報告：常太早按的球種、早按／沒早按打到幾次', ln and 'AP卡特球（16 次裡 6 次' in ln[0] and '早按 6 次打到 0 次' in ln[0], ln)

    print('\n有錯：' + '、'.join(fails) if fails else '\n全部通過')
    return 1 if fails else 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
