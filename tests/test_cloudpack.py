# -*- coding: utf-8 -*-
"""每場打完把分析用得到的檔打成小包放雲端（v2.0.64，P1-7，engine/cloudpack.py）。
  python tests/test_cloudpack.py
"""
import json
import os
import sys
import tempfile
import zipfile

TMP = tempfile.mkdtemp(prefix='bbo_cloudpack_')
os.environ['BBO_DATA'] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cloudpack  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info and not ok else ''))
    if not ok:
        fails.append(name)


def write(p, n):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(os.urandom(n))


g = os.path.join(TMP, 'captures', 'bbo_20261214_200000')
for f in ('pitches.csv', 'events.csv', 'issues.md', 'tracks_full.jsonl'):
    write(os.path.join(g, f), 20000)
json.dump({'pitches': 3}, open(os.path.join(g, 'meta.json'), 'w'))
for i in range(4):
    write(os.path.join(g, 'pitches', f'p{i:04d}_card.png'), 600000)
write(os.path.join(g, 'tab', 'tab0001.png'), 3000000)
write(os.path.join(g, 'count', 'c0001.png'), 3000000)
for i in range(1, 41):        # v2.0.74：記球數時的整張畫面平均挑 24 張
    write(os.path.join(g, 'count', f'c{i:04d}_full.jpg'), 1000)
write(os.path.join(g, 'swing', 'p0001.jpg'), 70000)
write(os.path.join(g, 'issues', 'U0001_bar.png'), 5000)
cloud = os.path.join(TMP, 'cloud', 'captures')
check('沒設雲端（測試）又沒給位置 → 不放', cloudpack.pack(g) == 0)
n = cloudpack.pack(g, dest=cloud, max_mb=1.5, log=lambda *a: None)
out = os.path.join(cloud, 'bbo_20261214_200000')
zs = sorted(os.listdir(out))
names = set()
for z in zs:
    with zipfile.ZipFile(os.path.join(out, z)) as zf:
        names |= set(zf.namelist())
check('分成好幾包、每包不超過上限', n >= 2 and len(zs) == n and all(os.path.getsize(os.path.join(out, z)) <= 1.5 * 1048576 for z in zs), str(zs))
check('放了：最上層的 csv／json／md／jsonl、字卡、名字條', {'bbo_20261214_200000/pitches.csv', 'bbo_20261214_200000/meta.json',
      'bbo_20261214_200000/issues/U0001_bar.png', 'bbo_20261214_200000/pitches/p0003_card.png'} <= names, str(sorted(names)[:5]))
check('沒放：tab、count 的小圖、揮棒小圖', not any(('/tab/' in x or ('/count/' in x and not x.endswith('_full.jpg')) or '/swing/' in x) for x in names))
full = sorted(x for x in names if x.endswith('_full.jpg'))
check('記球數時的整張畫面平均挑 24 張（第一張、最後一張都有）', len(full) == 24 and full[0].endswith('c0001_full.jpg')
      and full[-1].endswith('c0040_full.jpg'), f'{len(full)} 張')
check('放過、沒變 → 不再放', cloudpack.pack(g, dest=cloud, max_mb=1.5, log=lambda *a: None) == 0)
os.remove(os.path.join(g, 'pitches', 'p0003_card.png'))
os.remove(os.path.join(g, 'pitches', 'p0002_card.png'))
n2 = cloudpack.pack(g, dest=cloud, max_mb=1.5, log=lambda *a: None)
check('檔變了 → 重放、多的舊包拿掉', n2 >= 1 and len(os.listdir(out)) == n2, str(os.listdir(out)))
check('--swing 才放揮棒小圖', 'bbo_20261214_200000/swing/p0001.jpg' in
      {x for z in [cloudpack.pack(g, dest=cloud, swing=True, force=True, log=lambda *a: None)] for x in
       zipfile.ZipFile(os.path.join(out, 'part01.zip')).namelist()} or any(
          'swing/p0001.jpg' in x for zz in os.listdir(out) for x in zipfile.ZipFile(os.path.join(out, zz)).namelist()))
json.dump({'video': {'kind': 'own'}}, open(os.path.join(g, 'meta.json'), 'w'))
check('讀影片的場次不放', cloudpack.pack(g, dest=cloud, force=True, log=lambda *a: None) == 0)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
