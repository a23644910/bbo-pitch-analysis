# -*- coding: utf-8 -*-
"""Colab 讀完的直播放進資料庫（tools/colab_import.py；P1-11）：假的資料庫＋假的包。
確認：以前讀的檔一個位元都不動、刪掉新的檔就換回以前讀的；投手卡、玩家換成以前的編號（同名的兩張卡不會併成一張）；
看圖改過的有留原本讀的；沒讀過的直播、沒同步完的包、球數變少的不放；名字條的天氣圖示（真的 44 張）。

    python tests/test_colab_import.py
"""
import contextlib
import csv
import glob
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_colab_import_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import colab_import as ci  # noqa: E402
import paths  # noqa: E402
import store  # noqa: E402

FAILS = []
BARS = os.path.join(ROOT, 'tests', 'baseline', 'card_bars')
A, B, C = 'bbo_20261206_220809', 'bbo_20261208_211531', 'bbo_20261210_220609'
MEDIA = os.path.join(TMP, 'colab')
DST = os.path.join(paths.DB, 'store', 'bbo_colab.sqlite')


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


def pitch(i, pid, who, bat, pitch='四縫線', half='上', no='1', dt=0.0, **k):
    return dict({'idx': str(i), 'unix_time': f'{1000 + i * 20 + dt:.2f}', 'result': 'BALL' if i % 3 else 'STRIKE', 'inning': '1', 'half': half,
                 'balls': '0', 'strikes': '0', 'outs': '0', 'game_no': no, 'pitcher_id': pid, 'pitcher_player': who, 'batter_player': bat,
                 'pitcher_side': 'opp', 'pitch': pitch, 'speed': '150.0', 'cell': '中中', 'pit_wx': '陰'}, **k)


def write_game(folder, rows, db):
    os.makedirs(folder)
    with open(os.path.join(folder, 'pitches.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(folder, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'version': '2.0.89', 'video': {'kind': 'own', 'file': 'x.mp4', 'epoch': 900.0}, 'db_folder': db}, f)
    return folder


def pack(base, rows, bars, parts=1, version='2.0.89', has_info=True):
    """影片素材\\colab\\<影片>_<版本>：場次＋這一部自己的投手卡資料庫"""
    tmp = os.path.join(TMP, 'made', f'{base}_{version}')
    write_game(os.path.join(tmp, base), rows, '/content/x')
    os.makedirs(os.path.join(tmp, 'db_own', 'pitchers'))
    for pid, src in bars.items():
        shutil.copy(os.path.join(BARS, src + '.png'), os.path.join(tmp, 'db_own', 'pitchers', f'{pid}_bar.png'))
    d = os.path.join(MEDIA, f'v{base[-6:]}_{version}')
    os.makedirs(d)
    with zipfile.ZipFile(os.path.join(d, 'part01.zip'), 'w') as z:
        for p in glob.glob(os.path.join(tmp, '**', '*.*'), recursive=True):
            z.write(p, os.path.relpath(p, tmp))
    with open(os.path.join(d, '完成.json'), 'w', encoding='utf-8') as f:
        json.dump({'parts': parts, 'has_info': has_info, 'game': base}, f)


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = ci.main(['--packs', MEDIA, *argv])
    return rc, out.getvalue()


def rows_of(base=''):
    """{idx: 那一球}；不給場次 → 全部 {(場次, idx): 那一球}"""
    rs = store.load(include_live=False, include_watch=True)
    return {r['idx']: r for r in rs if r['game'].startswith(base)} if base else {(r['game'], r['idx']): r for r in rs}


# ── 名字條的天氣圖示：真的名字條，看圖標的答案 ─────────────────────────
ANSWER = '雪雨雨晴雪雪雪雨陰陰晴晴雨陰晴晴雨晴雨雨陰陰雨雪陰雨陰晴晴雪雨晴雪雨雪雪雪陰雪雨陰陰陰雪'
files = sorted(glob.glob(os.path.join(BARS, '*.png')))
got = ''.join(ci.bar_weather(cv2.imread(p)) or '？' for p in files)
check('天氣圖示：44 張真的名字條都對（反光的也是）', got == ANSWER, got)

# ── 以前在電腦上讀的（桌機的檔） ─────────────────────────────────────
vdb = os.path.join(paths.DATA, 'video', 'db_own')
SPACE = store.space_of(vdb)
me, store.computer = store.computer, lambda: 'DESKTOP'
old_a = ([pitch(i, 'P0101', 'U0011', 'U0001') for i in range(1, 11)]                       # 甲投 P0101（第 4 球以前認錯成 P0109）
         + [pitch(i, 'P0102', 'U0012', 'U0001', half='下') for i in range(11, 15)]          # 乙同半局用兩張同名的卡：P0102、P0103
         + [pitch(i, 'P0103', 'U0012', 'U0001', half='下') for i in range(15, 19)]
         + [pitch(i, 'P0101', f'S00{i}', 'S0003', no='2') for i in range(19, 23)]           # 1v1：同一個人以前拆成好幾個編號
         + [pitch(i, 'P0101', 'S0002', 'S0003', no='2') for i in range(23, 31)])
old_a[3]['pitcher_id'] = 'P0109'
old_a[6]['pitch'] = '新球種3'                                                               # 以前那個資料庫的新球種3＝UJ二縫線球
old_b = [pitch(i, 'P0101', 'U0011', 'U0001') for i in range(1, 41)]
for base, rs in ((A, old_a), (B, old_b)):
    store.import_game(write_game(os.path.join(TMP, 'old', base), rs, vdb))
con = store.connect()
with con:
    con.executemany('INSERT INTO links VALUES (?,?,?,?,1,?,0)', [('P', SPACE, 'P0101', 'P0001', 'bar'), ('U', SPACE, 'U0011', 'U0005', 'mask')])
con.close()
OLD = store.store_path()
store.computer = me
os.makedirs(os.path.join(paths.DB, 'gemini'))
with open(os.path.join(paths.DB, 'gemini', 'aliases_DESKTOP.json'), 'w', encoding='utf-8') as f:
    json.dump({SPACE: {'新球種3': {'name': 'UJ二縫線球'}}}, f, ensure_ascii=False)
digest = lambda: hashlib.sha256(open(OLD, 'rb').read()).hexdigest()
sha, before, a = digest(), rows_of(), rows_of(A)
check('（準備）以前讀的：70 球、正名、接好的編號', len(before) == 70 and a['7']['pitch'] == 'UJ二縫線球' and a['1']['card'] == 'P0001', a.get('7'))

# ── Colab 讀的：編號從頭開始、時間差一點、多讀到一球 ─────────────────────
new_a = ([pitch(i, 'P0001', 'U0002', 'U0001', dt=0.04) for i in range(1, 11)]
         + [pitch(i, 'P0002', 'U0003', 'U0001', half='下', dt=-0.03) for i in range(11, 19)]
         + [pitch(i, 'P0001', 'S0001', 'S0002', no='2', dt=0.04) for i in range(19, 32)])   # 第 31 球以前沒讀到
new_a[4]['pitch'], new_a[7]['pitch'], new_a[8]['pitch'], new_a[9]['speed'] = '新球種3', 'JK滑球', '新球種4', ''
new_a[5]['batter_player'] = ''
pack(A, new_a, {'P0001': 'm_P0005', 'P0002': 'm_P0014'})                                    # 名字條是雪、雨
for v in ('2.0.9', '2.0.80'):                                                               # 同一部舊版讀的 → 用新版的
    pack(A, [dict(r, pitch='舊版') for r in new_a], {}, version=v)
pack(B, [pitch(i, 'P0001', 'U0002', 'U0001') for i in range(1, 31)], {})                    # 40 球只讀到 30 球
pack(C, new_a, {})                                                                          # 電腦上沒讀過
pack('bbo_20261201_200000', new_a, {}, parts=3)                                             # 雲端還沒同步完
fix = os.path.join(TMP, 'fix.json')
with open(fix, 'w', encoding='utf-8') as f:
    json.dump({A: {'name': {'新球種3': 'CY二縫線球'}, 'pitch': {'8': 'CK滑球'}, 'speed': {'10': 143.2}}}, f, ensure_ascii=False)

rc, out = run('--fix', fix, '--dry')
check('--dry：看得到結果、沒有寫檔', rc == 0 and not os.path.exists(DST) and f'{A}：31 球（以前 30）' in out, out)
check('沒讀過的、球數變少的、沒同步完的都跳過', all(x in out for x in (f'{C}：跳過', f'{B}：跳過（只有 30 球', '[跳過] bbo_20261201_200000：還沒同步完')), out)
rc, out = run('--fix', fix)
check('放好了', rc == 0 and os.path.isfile(DST) and not glob.glob(DST + '.tmp*'), out)
check('以前讀的檔沒有動', digest() == sha)

r = rows_of(A)
check('用新讀的（31 球）、新版的包', len(r) == 31 and all(x['pitch'] != '舊版' for x in r.values()), len(r))
check('另一部沒換：還是以前讀的 40 球', len(rows_of(B)) == 40)
check('投手卡換成以前的編號（以前認錯的那球也改對）→ 接到平常比賽的卡', {r[str(i)]['card'] for i in range(1, 11)} == {'P0001'})
check('同名的兩張卡沒有併成一張', [r[str(i)]['pitcher_id'] for i in range(11, 19)] == ['P0102'] * 4 + ['P0103'] * 4,
      [r[str(i)]['pitcher_id'] for i in range(11, 19)])
check('玩家接到平常比賽的編號', {r[str(i)]['pitcher_u'] for i in range(1, 11)} == {'U0005'})
check('1v1 以前拆成好幾個的變成一個（多讀到的那球也是）', {r[str(i)]['pitcher_player'] for i in range(19, 32)} == {'S0002'},
      {r[str(i)]['pitcher_player'] for i in range(19, 32)})
check('這次沒讀到打者：用以前的', r['6']['batter_player'] == 'U0001')
check('這一部的新球種3 用看圖的名字，不是以前那個資料庫的', (r['5']['pitch'], r['5']['pitch_read']) == ('CY二縫線球', '新球種3'), r['5'].get('pitch'))
check('看圖改的球種、球速，原本讀的留著', (r['8']['pitch'], r['8']['pitch_read'], r['10']['speed'], r['10']['speed_read']) == ('CK滑球', 'JK滑球', '143.2', ''))
check('還沒有名字的留空', (r['9']['pitch'], r['9']['pitch_read']) == ('', '新球種4'))
check('投手卡天氣看名字條的圖示', (r['1']['pit_wx'], r['11']['pit_wx']) == ('雪', '雨'), (r['1']['pit_wx'], r['11']['pit_wx']))
check('同名的另一張卡沒有圖 → 天氣留空', r['15']['pit_wx'] == '', r['15']['pit_wx'])

rc, out = run()
check('再放一次、不給 --fix：用上次存的修正，還是跟以前讀的比', rc == 0 and rows_of(A)['8']['pitch'] == 'CK滑球' and '（以前 30）' in out, out)
os.remove(DST)
check('刪掉新的檔 → 換回以前讀的，一模一樣', rows_of() == before and digest() == sha)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'全部通過' if not FAILS else '沒過：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
