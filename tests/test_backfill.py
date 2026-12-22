# -*- coding: utf-8 -*-
"""以前的場次自己補資料（engine/backfill.py，v2.0.79）。

    python tests/test_backfill.py

畫面用 tests/baseline/bases/ 的真菱形小地圖貼回整張（跟 test_bases.py 一樣），場次、資料庫是假的。
"""
import csv
import json
import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

TMP = tempfile.mkdtemp(prefix='bbo_bf_')
os.environ['BBO_DATA'] = TMP
for k in ('BBO_NO_BACKFILL', 'BBO_GEMINI_API_KEY', 'BBO_GITHUB_TOKEN'):
    os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in ('engine', 'tools'):
    sys.path.insert(0, os.path.join(ROOT, d))
import backfill  # noqa: E402
import bases  # noqa: E402
import bbo_core  # noqa: E402
import paths  # noqa: E402
import store  # noqa: E402

FAILS = []
B = os.path.join(ROOT, 'tests', 'baseline', 'bases')
LABS = {r['bases']: r for r in csv.DictReader(open(os.path.join(B, 'labels.csv'), encoding='utf-8-sig'))}
LABS = [LABS[b] for b in ('0', '1', '12', '2')]        # 四球：沒人、一壘、一二壘、二壘
WANT = [r['bases'] for r in LABS]


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


def write_csv(p, rows, head):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=head, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def read_csv(p):
    with open(p, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def make_game(name, ver='2.0.70', images=True, split=False):
    """4 球；每一球之前有一張整張畫面（真的菱形）"""
    gd = os.path.join(paths.CAPTURES, name)
    os.makedirs(os.path.join(gd, 'count'), exist_ok=True)
    ev, rows = [], []
    for i, r in enumerate(LABS):
        if images:
            x0, y0, x1, y1 = bases.ROI
            im = np.zeros((768, 1360, 3), np.uint8)
            im[y0:y1, x0:x1] = cv2.imread(os.path.join(B, r['file']))
            cv2.imwrite(os.path.join(gd, 'count', f'c{i + 1:04d}_full.jpg'), im)
        ev.append({'type': 'count', 'idx': i + 1, 'unix_time': f'{1000 + 10 * i:.3f}'})
        rows.append({'idx': i + 1, 'unix_time': f'{1005 + 10 * i:.3f}', 'result': 'STRIKE', 'game_no': 1 if i < 2 else 2})
    write_csv(os.path.join(gd, 'events.csv'), ev, ['type', 'idx', 'unix_time', 'time', 'info'])
    write_csv(os.path.join(gd, 'pitches.csv'), rows, ['idx', 'unix_time', 'result', 'game_no'])
    json.dump({'version': ver}, open(os.path.join(gd, 'meta.json'), 'w'))
    return [dict(r, game=f"{name}_{r['game_no']}" if split else name) for r in rows]


def all_pitches():
    return read_csv(os.path.join(paths.DB, 'all_pitches.csv'))


def state():
    return json.load(open(backfill.state_path(), encoding='utf-8'))['bases']


def quiet(*a):
    pass


G = ['bbo_20261210_200000', 'bbo_20261211_200000', 'bbo_20261212_200000', 'bbo_20261213_200000', 'bbo_20261219_200000']
rows = make_game(G[0]) + make_game(G[1], split=True) + make_game(G[2]) + make_game(G[3], images=False) + make_game(G[4], ver='2.0.77')
other = [{'game': 'bbo_20261209_200000', 'idx': 1, 'unix_time': '1', 'result': 'BALL', 'game_no': 1}]      # 另一台電腦打的，這台沒有資料夾
write_csv(os.path.join(paths.DB, 'all_pitches.csv'), other + rows, ['game', 'idx', 'unix_time', 'result', 'game_no'])

print('— 停下來、接著補')
steps = []
clk = iter([0, 0, 200, 200, 200, 200])              # 補完第一場就超過時間
r = backfill.run(budget=180, log=quiet, status=steps.append, is_open=lambda: False, clock=lambda: next(clk))
st = state()
check('時間到就停：這次只補最新的一場，還剩 2 場', st[G[2]]['step'] == 'done' and G[1] not in st and G[0] not in st
      and '還剩 2 場' in r['lines'][0] and '時間到' in r['lines'][0], (st, r['lines']))
check('手機看得到補到哪', steps == ['補以前場次的壘包（1/3）'], steps)
check('不用補的（2.0.77 以後、沒有整張畫面）直接記下來', st[G[3]]['why'] == '不用補' and st[G[4]]['why'] == '不用補')
r = backfill.run(log=quiet, is_open=lambda: True)
check('遊戲開著 → 不補', G[1] not in state() and '遊戲開著' in r['lines'][0], r['lines'])
r = backfill.run(log=quiet, is_open=lambda: False)
check('下次接著補完，資料庫多 8 球', all(state()[g]['step'] == 'done' for g in G) and '讀了 2 場、資料庫多 8 球，還剩 0 場' in r['lines'][0], r['lines'])

print('— 補得對')
for g in G[:3]:
    check(f'{g}：壘包跟答案一樣', [x.get('bases') for x in read_csv(os.path.join(paths.CAPTURES, g, 'pitches.csv'))] == WANT)
ap = all_pitches()
by = {}
for x in ap:
    by.setdefault(x['game'], []).append(x.get('bases') or '')
check('共用資料庫：每一場都對，連打分成 _1、_2 的也對', by[G[0]] == WANT and by[G[1] + '_1'] + by[G[1] + '_2'] == WANT and by[G[2]] == WANT, by)
check('不該動的沒動（別台的場次、2.0.77 的、沒畫面的）、球數一樣', by['bbo_20261209_200000'] == [''] and by[G[3]] == [''] * 4
      and by[G[4]] == [''] * 4 and len(ap) == len(other + rows), by)
bk = os.path.join(paths.DB, 'all_pitches.pre_bases.csv')
check('第一次補之前的樣子留一份', os.path.exists(bk) and len(read_csv(bk)) == len(ap) and 'bases' not in read_csv(bk)[0])
cloud = json.load(open(os.path.join(paths.LEARNED, 'backfill', store.computer() + '.json'), encoding='utf-8'))
check('補到哪放雲端（給早上的進度檢查看）', cloud['jobs']['bases']['left'] == 0 and cloud['jobs']['bases']['games'] == 5, cloud)
m0 = os.path.getmtime(os.path.join(paths.DB, 'all_pitches.csv'))
r = backfill.run(log=quiet, is_open=lambda: False)
check('都補完了 → 不再碰資料庫、報告不寫', not r['lines'] and os.path.getmtime(os.path.join(paths.DB, 'all_pitches.csv')) == m0, r['lines'])

print('— 中途關機、出錯')
G6 = 'bbo_20261208_200000'
more = make_game(G6)
write_csv(os.path.join(paths.DB, 'all_pitches.csv'), all_pitches() + more, ['game', 'idx', 'unix_time', 'result', 'game_no', 'bases'])


class PowerOff(BaseException):
    pass


real = backfill.JOBS[0].run


def off(gd, log):
    real(gd, log)
    raise PowerOff                    # 寫完那場的 pitches.csv、還沒寫進資料庫就關機


try:
    backfill.run(log=quiet, is_open=lambda: False, jobs=[backfill.Job('bases', '壘包', 'bases', backfill._bases_need, off)])
except PowerOff:
    pass
check('中途關機：記著「開始了」', state()[G6]['step'] == 'start')
r = backfill.run(log=quiet, is_open=lambda: False)
check('下次再做一次，資料庫補得上', state()[G6]['step'] == 'done' and [x['bases'] for x in all_pitches() if x['game'] == G6] == WANT)
G7 = 'bbo_20261207_200000'
write_csv(os.path.join(paths.DB, 'all_pitches.csv'), all_pitches() + make_game(G7), ['game', 'idx', 'unix_time', 'result', 'game_no', 'bases'])
wr = backfill.merge_all_pitches


def no_cloud(*a, **k):
    raise FileNotFoundError('G:')


backfill.merge_all_pitches = no_cloud
r = backfill.run(log=quiet, is_open=lambda: False)
backfill.merge_all_pitches = wr
check('雲端硬碟沒開：留著，報告有寫', state()[G7]['step'] == 'read' and any('沒寫成' in x for x in r['lines']), r['lines'])
backfill.run(log=quiet, is_open=lambda: False)
check('下次補寫進資料庫', state()[G7]['step'] == 'done' and [x['bases'] for x in all_pitches() if x['game'] == G7] == WANT)
G8, G9 = 'bbo_20261205_200000', 'bbo_20261206_200000'
make_game(G8)
make_game(G9)


def bad(gd, log):
    if gd.endswith(G9):
        raise ValueError('壞掉的檔')
    return real(gd, log)


jb = [backfill.Job('bases', '壘包', 'bases', backfill._bases_need, bad)]
r1 = backfill.run(log=quiet, is_open=lambda: False, jobs=jb)
check('一場壞掉不影響別場', state()[G8]['step'] == 'done' and state()[G9]['fail'] == 1 and not r1['failed'], state()[G9])
r2 = backfill.run(log=quiet, is_open=lambda: False, jobs=jb)
r3 = backfill.run(log=quiet, is_open=lambda: False, jobs=jb)
check('同一場錯兩次 → 不再試、回報給工作單', state()[G9]['fail'] == 2 and r2['failed'] and r3['failed'][0]['game'] == G9
      and '壞掉的檔' in r3['failed'][0]['why'], (state()[G9], r3))

print('— 白名單、接在打完自動學裡')
src = open(os.path.join(ROOT, 'engine', 'backfill.py'), encoding='utf-8').read()
check('不會執行外面來的指令（沒有 subprocess、eval、網路）', not any(w in src for w in ('subprocess', 'os.system', 'eval(', 'exec(', 'urllib', 'requests')))
lw = bbo_core.list_windows
wins = []
bbo_core.list_windows = lambda kw: [w for w in wins if kw in w[1]]
r0 = backfill.game_open()
wins = [(1, '全民打棒球2 直播 - YouTube', (0, 0, 900, 1000))]
r1_ = backfill.game_open()
wins = [(1, '全民打棒球', (0, 0, 1360, 768))]
r2_ = backfill.game_open()
bbo_core.list_windows = lw
check('遊戲開著沒：跟收集器同一個找法（沒視窗、看直播的分頁不算，遊戲視窗才算）', (r0, r1_, r2_) == (False, False, True), (r0, r1_, r2_))
import nightly  # noqa: E402
G10 = 'bbo_20261204_200000'
write_csv(os.path.join(paths.DB, 'all_pitches.csv'), all_pitches() + make_game(G10), ['game', 'idx', 'unix_time', 'result', 'game_no', 'bases'])
nightly.main(['--after-game', '--no-judge', '--no-github', '--no-backfill'])
check('--no-backfill 不補', G10 not in state())
nightly.main(['--after-game', '--no-judge', '--no-github'])
rep = open(os.path.join(paths.DB, 'learn_report.md'), encoding='utf-8').read()
check('打完自動學會補，學習報告有寫', state()[G10]['step'] == 'done' and '補以前場次的壘包：這次讀了 1 場' in rep, rep[-600:])
check('學完照樣是「學完了」', nightly.aftergame.read_status().get('state') == 'done')

shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)))
sys.exit(1 if FAILS else 0)
