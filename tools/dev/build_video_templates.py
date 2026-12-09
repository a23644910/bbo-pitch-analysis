# -*- coding: utf-8 -*-
"""用 tests/baseline/video_cards（直播影片的字卡＋人工看圖標的答案）做「影片專用樣板」，存進內建樣板 engine/card_templates.npz。

  python tools/dev/build_video_templates.py          重做（每部直播一組：樣板編號 v<場次>_<序號>，重做會整組換掉）
  python tools/dev/build_video_templates.py --dry    只印會做幾個，不存

- 球種（vname）：同一部直播、同一個球種、字完整的至少 2 張才做（平均成一個）；template=0 的（滑鼠游標擋住）不用。
- 數字（vdigit）：有標球速的字卡（目前只有 12/8 直播），照讀的時候的切法切，小數點前後個數跟答案一樣才用。
- 只有讀影片（lossy）才拿來比，即時讀法完全不受影響。
加了新的標好答案的字卡（video_cards.csv）就重跑這支，再跑 accuracy.py -v 確認、--update。
"""
import csv
import os
import sys
import tempfile
from collections import defaultdict

os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_vt_')   # 不讀使用者的 learned 樣板
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import add_name_samples as A  # noqa: E402

BASE = os.path.join(ROOT, 'tests', 'baseline')


def main(argv):
    dry = '--dry' in argv
    rows = list(csv.DictReader(open(os.path.join(BASE, 'video_cards.csv'), encoding='utf-8')))
    by_game = defaultdict(list)
    for r in rows:
        if r['template'] != '1':
            continue
        im = cv2.imdecode(np.fromfile(os.path.join(BASE, 'video_cards', r['file']), np.uint8), cv2.IMREAD_COLOR)
        by_game[r['game']].append((im, r['pitch']))
        if r['speed']:
            by_game[r['game']].append((im, r['speed']))
    target = A.BASE if not dry else os.path.join(os.environ['BBO_DATA'], 'dry.npz')
    for game, items in sorted(by_game.items()):
        tag = 'v' + game.replace('bbo_', '').replace('_', '')
        nn, nd = A.add_video(items, target, tag=tag)
        print(f'{game}：球種 {nn} 個、數字 {nd} 個（{tag}）')
    print('（沒存，--dry）' if dry else f'→ {target}')


if __name__ == '__main__':
    main(sys.argv[1:])
