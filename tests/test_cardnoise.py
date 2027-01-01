# -*- coding: utf-8 -*-
"""字卡旁邊的雜點、掃過去的光線，不能害同一種球變成好幾個「新球種N」（v2.0.90，工作單 #22）。
真字卡 tests/baseline/cards_noise（12/14～12/26 比賽當下 18 張，答案看圖標的）：
  stray＝壞球的圓卡外面露出好球帶的淺藍框線、藍色衣服，被當成字 → 字變寬、對不到樣板
  glare＝一道白光剛好掃過球種的字（12/19 第 530 球 S-指叉，就是工作單的「新球種169」）
勇者變速 兩張是工作單 #37 的「新球種216、217」：2.0.92 起有樣板（第 534 球做的），第 517 球是沒拿來做樣板的考題。
GitHub Actions 每次 push／PR 跑（python tests/test_cardnoise.py）。"""
import csv
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='bbo_noise_t_')
os.environ['BBO_DATA'] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import cardreader as CR  # noqa: E402

B = os.path.join(ROOT, 'tests', 'baseline')
fail = 0


def check(name, ok, info=''):
    global fail
    fail += not ok
    print(('OK   ' if ok else 'FAIL ') + name + ('' if ok else f'  {info}'))


def rows(p):
    with open(os.path.join(B, p), encoding='utf-8') as fh:
        return list(csv.DictReader(fh))


def name_row(*p):
    c = cv2.imdecode(np.fromfile(os.path.join(B, *p), np.uint8), cv2.IMREAD_COLOR)
    _, _, x, y, w = CR.find_header(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY))
    cx = x + w // 2
    return c[y + 34:y + 56, max(0, cx - 62):cx + 62]


T = CR._templates()
ALL = T['name']
KNOWN = {t[0] for t in ALL}
cards = [dict(r, row=name_row('cards_noise', r['file']), soft=r['soft'] == '1') for r in rows('cards_noise.csv')]


def read(row, soft=False, scale=1.0, without=None):
    T['name'] = [t for t in ALL if t[0] != without]
    try:
        return CR.read_name(row, scale, soft=soft, allow_new=False)[0]
    finally:
        T['name'] = ALL


# ---- 1. 真字卡 ----
known = [c for c in cards if c['pitch'] in KNOWN]
got = {c['file']: read(c['row'], c['soft']) for c in known}
bad = [(c['file'], c['pitch'], got[c['file']]) for c in known if got[c['file']] != c['pitch']]
check('光線掃過的 S-指叉（工作單的新球種169）→ S-指叉', got['bbo_20261219_203008_p0530.png'] == 'S-指叉', got)
check(f'有樣板的 {len(known)} 張（雜點 {sum(c["why"] == "stray" for c in known)} 張）→ 都讀對', len(known) == 16 and not bad, bad)
brave = sorted((c for c in cards if c['pitch'] == '勇者變速'), key=lambda c: c['why'])
check('工作單 #37 的新球種216、217 → 都讀成 勇者變速', len(brave) == 2 and all(got.get(c['file']) == '勇者變速' for c in brave), got)
bad = [(c['pitch'], g) for c in known for g in [read(c['row'], c['soft'], without=c['pitch'])] if g is not None]
check('自己的樣板拿掉（當成沒看過的球種）→ 都不會認成別的', not bad, bad)
bad = [(c['pitch'], g) for c in cards if c['pitch'] not in KNOWN for g in [read(c['row'], c['soft'])] if g is not None]
check('真的沒有樣板的（LG曲球、跟 勇者變速 很像的 界勇變速）→ 不會認成別的', not bad, bad)

# 桌機視窗放大 1.75 倍、即時讀的那條路（存下來的圖放大來模擬）
big = [c for c in known if not c['soft'] and c['why'] == 'stray']
bad = [(c['pitch'], g) for c in big for g in [read(cv2.resize(c['row'], None, fx=1.75, fy=1.75, interpolation=cv2.INTER_LINEAR), scale=1.75)]
       if g != c['pitch']]
check(f'放大 1.75 倍再讀 {len(big)} 張 → 沒有認錯、最多 1 張讀不到', len(bad) <= 1 and all(g is None for _, g in bad), bad)

# ---- 2. 暫時命名：同一種沒看過的球，有雜點、沒雜點要是同一個「新球種N」 ----
db = os.path.join(TMP, 'db')
os.makedirs(db)
npz = os.path.join(db, 'new_pitch_names.npz')
CR.set_new_names_path(npz)
check('allow_new=False → 不命名、不寫檔', read(cards[-1]['row']) is None and not os.path.exists(npz))
T['name'] = [t for t in ALL if t[0] != '勇者變速']       # 當成還沒有樣板（2.0.91 以前就是這樣）
labs = [CR.read_name(c['row'])[0] for c in brave]
T['name'] = ALL
check('勇者變速（還沒有樣板時）乾淨的、有框線的 → 同一個新球種', labs == ['新球種1', '新球種1'], labs)
labs = [CR.read_name(c['row'])[0] for c in brave]
check('字形已經存成新球種 → 補了樣板就讀成 勇者變速', labs == ['勇者變速', '勇者變速'], labs)
lg = CR.read_name([c for c in cards if c['pitch'] == 'LG曲球'][0]['row'])[0]
check('LG曲球 → 另一個新球種', lg == '新球種2', lg)
z = np.load(npz)
check('存的字形是拿掉雜點的寬度（LG曲球 47，不是連框線的 81）', abs(float(z['w|新球種2'][0]) - 47) <= 1, z['w|新球種2'])

# 使用者的資料庫裡已經存了被光蓋到的字形（新球種169）→ 還是要讀成真正的樣板
s530 = [c for c in cards if c['why'] == 'glare'][0]['row']
T['name'] = [t for t in ALL if t[0] != 'S-指叉']
old = CR.read_name(s530)[0]                          # 還沒有樣板：存成一個新球種
T['name'] = ALL
check('被光蓋到的字形已經存成新球種 → 有樣板時還是讀 S-指叉', (old, CR.read_name(s530)[0]) == ('新球種3', 'S-指叉'), (old, CR.read_name(s530)))
CR.set_new_names_path(None)


# ---- 3. 把光線貼到別的球種上（直的亮度分佈照第 530 球量到的）：可以讀不到，不能認錯 ----
def streak(row, y, x0, x1):
    a = np.zeros(row.shape[:2], np.float32)
    for j, v in enumerate((.1, .75, 1.0, .5)):
        if 0 <= y + j < a.shape[0]:
            a[y + j, x0:x1] = v
    return (row + a[..., None] * (255.0 - row)).round().astype(np.uint8)


seen = {}
for r in rows(os.path.join('laptop', 'cards.csv')):
    if r['known'] == '1' and r['pitch'] not in seen:
        row = name_row('laptop', 'cards', r['file'])
        if read(row) == r['pitch']:
            seen[r['pitch']] = row
n = ok = 0
bad = []
for lab, row in seen.items():
    for y in range(1, 20, 3):
        for x0, x1 in ((0, 124), (0, 62), (62, 124), (30, 60)):
            q = streak(row, y, x0, x1)
            n += 1
            g = read(q)
            ok += g == lab
            bad += [(lab, y, x0, x1, g)] * (g not in (None, lab))
            g = read(q, without=lab)
            bad += [(lab + '（沒樣板）', y, x0, x1, g)] * (g is not None)
check(f'{len(seen)} 種球貼光線 {n} 張 → 0 張認錯', len(seen) >= 20 and not bad, bad[:5])
check(f'其中讀對 {ok} 張（2.0.89 是 703 張）', ok >= n * 0.9, (ok, n))
full = seen['S-曲球'].copy()
full[:, :58] = 230                                   # 前面的「S-」整個被白光蓋掉，剩下「曲球」
check('S-曲球 前面整個被蓋掉 → 不能認成 曲球', read(full) in (None, 'S-曲球'), read(full))

# ---- 4. 直的、斜的、有圓形亮頭的光（審查員 12/27 在 PR #38 找到的）：一整欄被蓋住的地方可能藏著字 ----
# 例：強化curv 的 v 被蓋住，剩下的「強化cur」很像「強化cut」；只看光線那條路
# （一整欄都被蓋掉、原本的走法就會認成別的那種，2.0.89 也一樣，這裡不管）
YY, XX = np.mgrid[0:22, 0:124].astype(np.float32)


def light(row, a):
    return (row + a[..., None] * (255.0 - row)).round().clip(0, 255).astype(np.uint8)


def beam(x, deg, w):
    """一道過 (x, 字的中間)、寬 w 格的光；90＝直的"""
    t = np.deg2rad(deg)
    return np.clip(w / 2 + 1 - abs((XX - x) * np.sin(t) - (YY - 11) * np.cos(t)), 0, 1)


def comet(x, y, r, side):
    """圓形亮頭＋往左或往右的尾巴"""
    head = np.clip(r + 1 - np.hypot(XX - x, YY - y), 0, 1)
    return np.maximum(head, .8 * np.clip(2 - abs(YY - y), 0, 1) * ((XX - x) * side > 0))


def glare_only(row, without=None):
    """原本的走法讀不到、靠光線那條路才讀到的 → 球種；其他 None"""
    T['name'] = [t for t in ALL if t[0] != without]
    try:
        m = CR._clean_name_mask(CR._blue_text(row))
        t = CR._trim(m)
        if t is None or t.shape[1] < 10 or CR._match_name(t)[0] is not None:
            return None
        return CR._match_glare(row, m)[0]
    finally:
        T['name'] = ALL


for c in cards:                                      # 強化curv 只有這裡有清楚的字卡
    if c['pitch'] not in seen and not c['soft'] and got.get(c['file']) == c['pitch']:
        m = CR._clean_name_mask(CR._blue_text(c['row']))
        m = CR._center_text(m) if CR._center_text(m) is not None else m
        xs = np.nonzero(m.any(axis=0))[0]
        clean = c['row'].copy()                      # 字的左右（框線、衣服）塗成字卡的底色，只留字
        clean[:, :xs[0] - 2] = clean[:, xs[-1] + 3:] = (45, 45, 45)
        if read(clean) == c['pitch']:
            seen[c['pitch']] = clean
tail = [('圓頭', x, r, comet(x, y, r, side)) for x in range(82, 100, 2) for y in (5, 11, 16) for r in (8, 11) for side in (-1, 0, 1)]
tail += [('斜', x, d, beam(x, d, w)) for x in range(70, 100, 2) for d in (45, 65, 115, 135, 155) for w in (4, 8)]
bad = [sh[:3] + (g,) for sh in tail for g in [glare_only(light(seen['強化curv'], sh[3]))] if g not in (None, '強化curv')]
check(f'強化curv 尾巴的 v 被光蓋住 {len(tail)} 張 → 不能認成 強化cut', '強化cut' in KNOWN and not bad, bad)
bad = [(x, g) for x in range(30, 60) for g in [glare_only(light(seen['BK滑球'], beam(x, 90, 2)), 'BK滑球')] if g is not None]
check('BK滑球（沒有樣板時）左邊一道細直光 → 不能認成 CK滑球', 'CK滑球' in KNOWN and not bad, bad)
shapes = [('直', x, w, beam(x, 90, w)) for w in (2, 6, 12) for x in range(20, 106, 10)]
shapes += [('斜', x, d, beam(x, d, w)) for d, w in ((45, 4), (65, 2), (115, 4), (155, 4)) for x in range(20, 106, 10)]
shapes += [('圓頭', x, r, comet(x, 11, r, side)) for r, side in ((5, -1), (8, 1), (11, 0)) for x in range(20, 106, 10)]
bad = [(lab + ('（沒樣板）' if wo else ''),) + sh[:3] + (g,) for lab, row in seen.items() for sh in shapes for wo in (None, lab)
       for g in [glare_only(light(row, sh[3]), wo)] if g not in (None, None if wo else lab)]
check(f'{len(seen)} 種球貼直的、斜的、圓頭的光 {len(seen) * len(shapes)} 張 → 光線那條路 0 張認錯', len(seen) >= 30 and not bad, (len(bad), bad[:6]))

shutil.rmtree(TMP, ignore_errors=True)
print('\n全部通過' if not fail else f'\n{fail} 個沒過')
sys.exit(1 if fail else 0)
