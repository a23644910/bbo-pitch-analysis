# -*- coding: utf-8 -*-
"""TAB 投手卡球種表的名字樣板（engine/tab_names.npz，v2.0.52，P4-8）。

    python tools/dev/build_tab_names.py

- tests/baseline/tab/pitch_menus.csv：投手卡小圖（p1210_*.png，左上角在 1920 畫面的 (1625, 740)）每一格的球種、等級。
- tests/baseline/tab/names/names.csv（有的話）：一格一格的小圖（tools/dev/collect_tab_names.py 存的，
  左上角＝tabcards.slot_box(k) 的左上角）＋看圖標的球種：file,name。
同一個球種最多留 MAX_PER_NAME 個樣板（v2.0.60 3 → 6：直播 jpg 的糊樣子也留得下；不同等級＝不同顏色的優先；亮度看的，顏色本來就差不多）。
- v2.0.63：挑完再檢查一次，標好的小圖還認不出來就把那張也當樣板（每種最多 MAX_COVER 個）。
- names.csv 的 src（live／video）只給測試用（tests/test_tabcards.py：比賽當下的都要認對）。加了標好的小圖就重跑、升版本。
"""
import csv
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import tabcards  # noqa: E402

PANEL = (tabcards.PANEL_X, tabcards.PANEL_Y + tabcards.PIT_DY)   # 投手卡小圖的左上角（1920 畫面）
MAX_PER_NAME = 6
MAX_COVER = 24      # v2.0.63：標好的認不出來時再補樣板，每種最多到這麼多（四縫線每張卡都有、樣子最多）


def _imread(p):
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def panel_slot(img, k):
    """投手卡小圖 → 第 k 格名字的窗（四邊各多 NAME_PAD）"""
    r, c = divmod(k, 2)
    x, y = tabcards.MENU_COLS[c] - PANEL[0], tabcards.MENU_ROWS[r] - PANEL[1]
    p = tabcards.NAME_PAD
    return img[y - p:y + tabcards.NAME_H + p, x - p:x + tabcards.NAME_W + p]


def slot_window(img):
    """一格的小圖（slot_box 那塊）→ 名字的窗"""
    p = tabcards.NAME_PAD
    return img[0:tabcards.NAME_H + 2 * p, 0:tabcards.NAME_W + 2 * p]


def samples(base=None):
    """[(球種, 等級, 標籤, 名字的窗)]"""
    d = base or os.path.join(ROOT, 'tests', 'baseline', 'tab')
    out = []
    with open(os.path.join(d, 'pitch_menus.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            img = _imread(os.path.join(d, r['file']))
            k = int(r['slot'])
            out.append((r['name'], r.get('grade', ''), f"{os.path.splitext(r['file'])[0]}_{k}", panel_slot(img, k)))
    nd = os.path.join(d, 'names')
    if os.path.exists(os.path.join(nd, 'names.csv')):
        with open(os.path.join(nd, 'names.csv'), encoding='utf-8') as f:
            for r in csv.DictReader(f):
                if r.get('name'):
                    img = _imread(os.path.join(nd, r['file']))
                    out.append((r['name'], r.get('grade', ''), os.path.splitext(r['file'])[0], slot_window(img)))
    return out


def _tp(picks):
    return {name: [tabcards._center(tabcards.name_feat(win)).astype(np.float16).astype(np.float32) for _, win in ps]
            for name, ps in picks.items()}


def build(out_path=None, base=None):
    by = {}
    for name, grade, tag, win in samples(base):
        by.setdefault(name, []).append((grade, tag, win))
    picks = {}
    for name, ss in by.items():
        seen, pick = set(), []
        for g, tag, win in ss:            # 不同等級的先
            if g not in seen:
                seen.add(g)
                pick.append((tag, win))
        got = {t for t, _ in pick}
        pick += [(tag, win) for g, tag, win in ss if tag not in got]
        picks[name] = pick[:MAX_PER_NAME]
    # v2.0.63：標好的小圖用挑好的樣板還認不出來（或認成別的）→ 那張也當樣板（每種最多 MAX_COVER 個）。
    # 直播 jpg 糊法、TAB 上的箭頭動畫讓同一個名字樣子很多，只留 6 個會有標好的認不出來
    for _ in range(5):
        tp, added = _tp(picks), 0
        for name, ss in by.items():
            have = {t for t, _ in picks[name]}
            for g, tag, win in ss:
                if tag in have or len(picks[name]) >= MAX_COVER:
                    continue
                if tabcards.match_name(tabcards.name_feat(win), tp)[0] != name:
                    picks[name].append((tag, win))
                    have.add(tag)
                    added += 1
        if not added:
            break
    z = {}
    for name, ps in picks.items():
        for tag, win in ps:
            z[f'name|{name}|{tag}'] = tabcards._center(tabcards.name_feat(win)).astype(np.float16)   # 讀的時候轉回 float32；檔小一半
    p = out_path or os.path.join(ROOT, 'engine', tabcards.NAMES_FILE)
    np.savez_compressed(p, **z)
    tabcards.name_templates(reload=True)
    return len(by), len(z)


def main():
    n, k = build()
    print(f'樣板：engine/{tabcards.NAMES_FILE}（{n} 種球種、{k} 個樣板）')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
