# -*- coding: utf-8 -*-
"""用 TAB 球種表幫「新球種N」取正名（v2.0.64，engine/menunames.py）。
  python tests/test_menunames.py
"""
import os
import sys
import tempfile
from collections import Counter

TMP = tempfile.mkdtemp(prefix='bbo_menunames_')
os.environ['BBO_DATA'] = TMP
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import numpy as np  # noqa: E402
import menunames as M  # noqa: E402
import cardreader  # noqa: E402
import labels  # noqa: E402
import paths  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info and not ok else ''))
    if not ok:
        fails.append(name)


known = M.card_known_names()
check('字卡認得的名字有四縫線、S-曲球（沒有假的「測試魔球」）', {'四縫線', 'S-曲球'} <= known and '測試魔球' not in known)
w4 = M.expected_width('測試魔球')
check('字寬：4 個中文約 57、英數比較窄', 55 < w4 < 60 and M.expected_width('強化knukl') < M.expected_width('強化指叉球指'))
menu = [('四縫線', '極上'), ('S-曲球', '上'), ('測試魔球', '最上')]
thrown = Counter({'四縫線': 5, '新球種7': 4})
p = M.propose(menu, thrown, {'新球種7': w4 + 2}, known)
check('表上只剩一個字卡認不得的名字、投了一個新球種、字寬對得上 → 取名字', p and p[:2] == ('新球種7', '測試魔球'), str(p))
check('表上有認不出來的格（?）→ 不取', M.propose(menu + [('?', '上')], thrown, {'新球種7': w4}, known) is None)
check('投了兩個新球種 → 不取', M.propose(menu, thrown + Counter({'新球種8': 3}), {'新球種7': w4, '新球種8': w4}, known) is None)
check('表上兩個字卡認不得的名字 → 不取', M.propose(menu + [('另一個魔球', '上')], thrown, {'新球種7': w4}, known) is None)
check('字寬差太多（糊掉的已知球種被當成新球種那種）→ 不取', M.propose(menu, thrown, {'新球種7': w4 + 20}, known) is None)
check('新球種只投 1 球 → 不取', M.propose(menu, Counter({'新球種7': 1}), {'新球種7': w4}, known) is None)

# 比賽中：讀到球種表、這張卡投了新球種 → 當下取名字（這次的球、之後讀到的都顯示正名），收尾寫進別名檔（by=menu）
os.makedirs(paths.DB, exist_ok=True)
npz = os.path.join(paths.DB, 'new_pitch_names.npz')
np.savez_compressed(npz, **{'rep|新球種7': np.zeros((20, 96), np.float32), 'w|新球種7': np.array([w4], np.float32)})
cardreader.set_new_names_path(npz)
rows = [{'pitcher_id': 'P0009', 'pitch': '新球種7', 'idx': i} for i in range(3)] + [{'pitcher_id': 'P0009', 'pitch': '四縫線', 'idx': 9},
                                                                                  {'pitcher_id': 'P0001', 'pitch': '新球種7', 'idx': 10}]
votes = Counter({'四縫線:極上|S-曲球:上|測試魔球:最上': 3})
live = M.Live()
got = live.check('P0009', votes, rows)
check('比賽中：取到就改這次的球（原本的放 pitch_raw）', got == ('新球種7', '測試魔球')
      and [r['pitch'] for r in rows[:3]] == ['測試魔球'] * 3 and rows[0]['pitch_raw'] == '新球種7', str(rows[:2]))
check('比賽中：之後讀到的新球種7 也直接是正名（cardreader 的別名）', cardreader._alias('新球種7') == '測試魔球')
check('同一個新球種不再取第二次', live.check('P0009', votes, rows) is None)
n = live.save(paths.DB, 'bbo_20261214_200000')
al = labels.aliases_full()
check('收尾：寫進別名檔（by=menu、哪張卡、證據）', n == 1 and al.get('main', {}).get('新球種7', {}).get('by') == 'menu'
      and al['main']['新球種7']['name'] == '測試魔球' and al['main']['新球種7'].get('card') == 'P0009', str(al))
check('可以拿掉（judge --undo 那套）', labels.undo(kinds=['alias'], log=lambda *a: None) >= 1 and not labels.aliases().get('main', {}).get('新球種7'))

# 以前的場次：store.load 的球 → 提議；已經有正名（Gemini）跟球種表不一樣的列出來
old = [dict(r, space='main', pit_menu='四縫線:極上|S-曲球:上|測試魔球:最上') for r in
       [{'pitcher_id': 'P0009', 'pitch': '新球種7'}] * 3 + [{'pitcher_id': 'P0009', 'pitch': '四縫線'}]]
props, conf = M.from_rows(old, {'main': paths.DB})
check('以前的場次：提議 新球種7 ＝ 測試魔球', [(p[1], p[2]) for p in props] == [('新球種7', '測試魔球')], str(props))
labels.add_alias('main', '新球種7', '別的名字', {'by': 'gemini'})
old2 = [dict(r, pitch='別的名字', pitch_raw='新球種7') if r['pitch'] == '新球種7' else r for r in old]
props, conf = M.from_rows(old2, {'main': paths.DB})
check('Gemini 已經取了名字 → 不改，跟球種表不一樣的列出來', not props and conf and conf[0][1:4] == ('新球種7', '別的名字', '測試魔球'), str((props, conf)))
n, lines = M.run(apply=True, log=lambda *a: None, rows=old2)
check('報告那行：寫了 0 個、列出不一樣的', n == 0 and lines and '不一樣 1 個' in lines[0], str(lines))

# v2.0.64：收尾把還認不出來的球種表名字存成小圖（給 Gemini 讀）：一樣的字形一組、兩張不同次讀到的、這張卡投過表上沒有的當提示
import cv2  # noqa: E402
import tabcards  # noqa: E402
ND = os.path.join(ROOT, 'tests', 'baseline', 'tab', 'names')
ima, imb = (cv2.imread(os.path.join(ND, f)) for f in ('d1214_u021_13.png', 'l1214_u004_13.png'))


def cell(im, k=5):
    return {'name': '', 'grade': '最上', 'k': k, 'img': im,
            'feat': tabcards.name_feat(im[0:tabcards.NAME_H + 2 * tabcards.NAME_PAD, 0:tabcards.NAME_W + 2 * tabcards.NAME_PAD])}


reads = {'P0001': [[{'name': '四縫線', 'grade': '極上', 'k': 0}, cell(ima)] for _ in range(3)] + [[cell(imb)]]}
gd = os.path.join(TMP, 'g1')
n = tabcards.save_unknown(reads, [{'pitcher_id': 'P0001', 'pitch': '新球種66'}] * 3 + [{'pitcher_id': 'P0001', 'pitch': '四縫線'}], gd)
ix = __import__('json').load(open(os.path.join(gd, 'tab_unknown', 'index.json'), encoding='utf-8'))
check('收尾存認不出來的名字：字形一樣的併一組（3 次、2 張圖）、不一樣的另一組、提示是投過但表上沒有的',
      n == 2 and ix[0]['n'] == 3 and len(ix[0]['files']) == 2 and ix[0]['hint'] == ['新球種66'] and ix[1]['n'] == 1
      and os.path.exists(os.path.join(gd, 'tab_unknown', ix[0]['files'][1])), str(ix))
f0 = tabcards.unknown_feat(cv2.imread(os.path.join(gd, 'tab_unknown', ix[0]['files'][0])))
check('存的小圖做出來的樣板跟原本的字形一樣', tabcards._ncc(f0, tabcards._center(cell(ima)['feat'])) > 0.99)

import shutil  # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not fails else f'失敗 {len(fails)} 項：' + '、'.join(fails)))
sys.exit(1 if fails else 0)
