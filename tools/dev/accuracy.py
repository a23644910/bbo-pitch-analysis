# -*- coding: utf-8 -*-
"""準確度基準：拿 tests/baseline 的截圖＋人工標的正確答案，算各項辨識的準確率。

用法：
  python tools/dev/accuracy.py            印各項準確率
  python tools/dev/accuracy.py -v         另外列出每一個讀錯的
  python tools/dev/accuracy.py --check    跟 tests/baseline/expected.json 比，有任何一項退步就失敗（GitHub Actions 用）
  python tools/dev/accuracy.py --update   把這次的結果存成新的 expected.json（確定是進步、或加了新的測試圖才用）

不讀使用者的資料：執行時把 BBO_DATA 指到空的暫存資料夾（不會用到 data\\learned 的球種樣板、不會寫資料庫）。
測試圖和答案怎麼來的見 tests/baseline/README.md。
"""
import csv
import json
import os
import sys
import tempfile

os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_accuracy_')   # 一定要在 import engine 之前

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import cardreader as CR  # noqa: E402
import sbreader as SB  # noqa: E402

BASE = os.path.join(ROOT, 'tests', 'baseline')
EXPECTED = os.path.join(BASE, 'expected.json')

# 欄位：(代號, 顯示名稱)
FIELDS = [
    ('card_result', '字卡 STRIKE/BALL'),
    ('card_pitch', '字卡 球種'),
    ('card_speed', '字卡 球速（從存下來的字卡重讀）'),
    ('sb_visible', '記分板 有沒有'),
    ('sb_inning', '記分板 局數'),
    ('sb_half', '記分板 上/下'),
    ('sb_balls', '記分板 B'),
    ('sb_strikes', '記分板 S'),
    ('sb_outs', '記分板 O'),
    ('sb_score_away', '記分板 客隊分'),
    ('sb_score_home', '記分板 主隊分'),
    ('sb_wind_speed', '記分板 風速'),
]


def imread(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)


def eval_cards(stats, errors):
    """存下來的字卡圖（pitches\\pXXXX_card.png）。裁切位置跟 engine/reprocess.py 的「字卡重讀」一樣"""
    with open(os.path.join(BASE, 'cards.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        card = imread(os.path.join(BASE, 'cards', r['file']))
        h = CR.find_header(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY))
        got_res = got_name = got_speed = None
        if h:
            got_res, _, x, y, w = h
            cx = x + w // 2
            got_name, _ = CR.read_name(card[y + 34:y + 56, max(0, cx - 62):cx + 62], soft=r['soft'] == '1')
            got_speed = CR.read_speed(card[y + 55:y + 78, max(0, cx - 62):cx + 62])
        tag = r['file']
        add(stats, errors, 'card_result', tag, r['result'], got_res)
        add(stats, errors, 'card_pitch', tag, r['pitch'], got_name)
        ok_speed = got_speed is not None and abs(got_speed - float(r['speed'])) < 0.05
        add(stats, errors, 'card_speed', tag, r['speed'], got_speed, ok_speed)


def eval_scoreboards(stats, errors):
    """記分板：小記分板的局數要「依序」看（用上下半交替推算），所以每場從頭照順序讀，再對有標答案的那幾張。
    資料夾裡只放「有記分板」的畫面＋有標答案的畫面：沒有記分板的畫面不會改變推算的狀態，拿掉結果一樣。"""
    with open(os.path.join(BASE, 'scoreboards.csv'), encoding='utf-8') as f:
        labels = {(r['game'], int(r['idx'])): r for r in csv.DictReader(f)}
    root = os.path.join(BASE, 'scoreboards')
    for game in sorted(os.listdir(root)):
        # 每場重新開始（跟 reprocess 一場一場跑一樣）
        SB._cinn.update(inn=None, half=None, cand=None, cnt=0, t=0.0, runs=None)
        SB._compact = None
        for fn in sorted(os.listdir(os.path.join(root, game))):
            idx = int(fn[1:5])
            out = SB.read_scoreboard(imread(os.path.join(root, game, fn)))
            lab = labels.get((game, idx))
            if lab is None:
                continue
            tag = f'{game}/{fn}'
            vis = lab['visible'] == '1'
            add(stats, errors, 'sb_visible', tag, vis, bool(out.get('visible')))
            if not vis:
                continue
            for k in ('inning', 'half', 'balls', 'strikes', 'outs', 'score_away', 'score_home', 'wind_speed'):
                got = out.get(k)
                add(stats, errors, 'sb_' + k, tag, lab[k], got, str(got) == lab[k])


def add(stats, errors, field, tag, want, got, ok=None):
    if ok is None:
        ok = want == got
    s = stats.setdefault(field, [0, 0])
    s[0] += bool(ok)
    s[1] += 1
    if not ok:
        errors.append((field, tag, want, got))


def main(argv):
    stats, errors = {}, []
    eval_cards(stats, errors)
    eval_scoreboards(stats, errors)
    print('準確度基準（tests/baseline）')
    for k, name in FIELDS:
        if k in stats:
            c, n = stats[k]
            print(f'  {name:<28} {c:>4}/{n:<4} {100.0 * c / n:6.1f}%')
    if '-v' in argv and errors:
        print('\n讀錯的：')
        for field, tag, want, got in errors:
            print(f'  {field:<14} {tag:<40} 答案 {want!s:<10} 讀到 {got}')
    if '--update' in argv:
        with open(EXPECTED, 'w', encoding='utf-8') as f:
            json.dump({k: {'correct': v[0], 'total': v[1]} for k, v in stats.items()}, f, ensure_ascii=False, indent=1)
        print(f'\n已存成 {os.path.relpath(EXPECTED, ROOT)}')
    if '--check' in argv:
        with open(EXPECTED, encoding='utf-8') as f:
            exp = json.load(f)
        bad = []
        for k, e in exp.items():
            c, n = stats.get(k, (0, 0))
            if n != e['total']:
                bad.append(f'{k}：題數 {n}，expected.json 是 {e["total"]}（加了測試圖要跑 --update）')
            elif c < e['correct']:
                bad.append(f'{k}：{c}/{n}，比基準 {e["correct"]}/{n} 少 {e["correct"] - c} 個')
        if bad:
            print('\n退步了：')
            for b in bad:
                print('  ' + b)
            worse = {b.split('：')[0] for b in bad}
            print('\n退步那幾項讀錯的：')
            for field, tag, want, got in errors:
                if field in worse:
                    print(f'  {field:<14} {tag:<40} 答案 {want!s:<10} 讀到 {got}')
            return 1
        better = [k for k, e in exp.items() if stats.get(k, (0, 0))[0] > e['correct']]
        print('\n沒有退步' + (f'（進步：{", ".join(better)}，可以跑 --update 更新基準）' if better else ''))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main(sys.argv[1:]))
