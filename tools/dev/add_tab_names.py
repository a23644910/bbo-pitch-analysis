# -*- coding: utf-8 -*-
"""TAB 投手卡球種表的名字樣板：手動加、列出、拿掉（v2.0.52，P4-8）。

    python tools/dev/add_tab_names.py 小圖.png=球種 [小圖.png=球種 …]   ← 加進 learned\\tab_names.npz（更新程式不會蓋掉）
    python tools/dev/add_tab_names.py --list                              ← 列出 learned 裡的樣板（自動補的、手動加的）
    python tools/dev/add_tab_names.py --undo [key…]                       ← 拿掉這些（不給 key＝拿掉全部自動補的）

小圖：tools/dev/collect_tab_names.py 存的一格（名字＋等級那一塊，左上角＝tabcards.slot_box 的左上角）。
內建樣板（跟著程式更新）改 tests/baseline/tab/names/names.csv 再跑 tools/dev/build_tab_names.py。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import numpy as np  # noqa: E402
import paths  # noqa: E402
import tabcards  # noqa: E402
from build_tab_names import _imread, slot_window  # noqa: E402


def learned_keys():
    p = os.path.join(paths.LEARNED, tabcards.NAMES_FILE)
    if not os.path.exists(p):
        return []
    with np.load(p) as z:
        return list(z.files)


def log_entries():
    try:
        with open(os.path.join(paths.LEARNED, tabcards.NAMES_LOG), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def main(argv=None):
    ap = argparse.ArgumentParser(description='TAB 投手卡球種表的名字樣板')
    ap.add_argument('pairs', nargs='*', help='小圖.png=球種')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--undo', action='store_true', help='拿掉給的 key；沒給 key 就拿掉全部自動補的')
    a = ap.parse_args(argv)
    if a.list:
        info = {e['key']: e for e in log_entries()}
        keys = learned_keys()
        print(f'learned\\{tabcards.NAMES_FILE}：{len(keys)} 個樣板')
        for k in keys:
            e = info.get(k, {})
            print(f"  {k}　{e.get('source', '')} {e.get('note', '')} {e.get('at', '')} {e.get('host', '')}")
        return 0
    if a.undo:
        keys = a.pairs or [k for k in learned_keys() if k.split('|')[-1].startswith('auto_')]
        print(f'拿掉 {tabcards.remove_templates(keys)} 個樣板')
        return 0
    items = []
    for p in a.pairs:
        fp, _, name = p.rpartition('=')
        img = _imread(fp) if fp and os.path.exists(fp) else None
        if img is None or not name:
            print(f'讀不到：{p}')
            return 1
        f = tabcards.name_feat(slot_window(img))
        got = tabcards.match_name(f)
        if got[0] and got[0] != name:
            print(f'注意：{os.path.basename(fp)} 現在認成 {got[0]}（{got[1]:.2f}），還是照你給的 {name} 加')
        items.append((name, tabcards._center(f), 'manual_' + os.path.splitext(os.path.basename(fp))[0]))
    print(f'加了 {tabcards.add_templates(items, "manual")} 個樣板 → learned\\{tabcards.NAMES_FILE}')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
