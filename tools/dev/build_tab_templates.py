# -*- coding: utf-8 -*-
"""TAB 卡片標題列的樣板（engine/tab_templates.npz）：「投」字、「右」「左」（v2.0.38，P4-7 投手左右投）。

    python tools/dev/build_tab_templates.py

從 tests/baseline/tab/labels.csv（標題列小圖＋看圖標的右投／左投）平均成樣板。加了新的標題列小圖就重跑、升版本。
"""
import csv
import os
import sys

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import tabcards  # noqa: E402


def main():
    d = os.path.join(ROOT, 'tests', 'baseline', 'tab')
    with open(os.path.join(d, 'labels.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    samples = [(cv2.imread(os.path.join(d, r['file'])), r['throws']) for r in rows]
    n = tabcards.build_templates(samples)
    print(f'樣板：{tabcards._path()}（右 {n.get("R", 0)} 張、左 {n.get("L", 0)} 張平均）')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
