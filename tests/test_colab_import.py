# -*- coding: utf-8 -*-
"""Colab 讀完的直播放進資料庫（tools/colab_import.py；P1-11）：假的資料庫＋假的包。
確認：以前讀的檔一個位元都不動、刪掉新的檔就換回以前讀的；投手卡、玩家換成以前的編號（同名的兩張卡不會併成一張）；
看圖改過的有留原本讀的；沒讀過的直播、沒同步完的包、球數變少的不放；名字條的天氣圖示（真的 44 張）；
再放一次（#40）：別版的包不套以前的看圖修正、少了以前放過的場次就停、修正表另外有一份 修正.json。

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
import sqlite3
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

# ── 修正表另外有一份（#40） ───────────────────────────────────────
SIDE = os.path.join(MEDIA, '修正.json')


def load_json(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def saved_fix(new=None):
    """bbo_colab.sqlite 裡的修正表；給 new 就換掉"""
    c = sqlite3.connect(DST)
    with c:
        if new is not None:
            c.execute("UPDATE info SET value = ? WHERE key = 'fix'", (json.dumps(new, ensure_ascii=False),))
        v = json.loads(c.execute("SELECT value FROM info WHERE key = 'fix'").fetchone()[0])
    c.close()
    return v


def stopped(name, *words, argv=()):
    """要停下來：回傳失敗、說明有這些字、資料庫的檔一個位元都沒動"""
    was = open(DST, 'rb').read() if os.path.exists(DST) else b''
    rc, out = run(*argv)
    check(name, rc == 1 and '[停]' in out and all(w in out for w in words) and (open(DST, 'rb').read() if os.path.exists(DST) else b'') == was, out)


check('修正表另外寫了一份，跟檔案裡的一樣多、記得是看哪一版寫的',
      os.path.isfile(SIDE) and load_json(SIDE)[A] == dict(load_json(fix)[A], version='2.0.89'), glob.glob(os.path.join(MEDIA, '*.json')))
rc, out = run()
check('資料庫的檔刪掉了、不給 --fix：用 修正.json 的，看圖改的沒有不見', rc == 0 and rows_of(A)['8']['pitch'] == 'CK滑球' and rows_of(A)['10']['speed'] == '143.2', out)
if os.path.isfile(SIDE):
    mine = load_json(SIDE)
    mine[A]['pitch']['9'] = 'JR滑球'
    with open(SIDE, 'w', encoding='utf-8') as f:
        json.dump(mine, f, ensure_ascii=False)
    stopped('自己改了 修正.json、忘了給 --fix → 停，不會被舊的蓋掉', '修正.json', '--fix')
    check('改的還在', load_json(SIDE) == mine)
    rc, out = run('--fix', SIDE)
    check('--fix 給 修正.json 本身：可以', rc == 0 and rows_of(A)['9']['pitch'] == 'JR滑球' and load_json(SIDE) == mine, out)

# ── 新版重讀的包：以前的修正不能套上去（#40；審查員 12/27 用假資料重現的） ───────────────
old_style = {A: load_json(fix)[A]}                                                          # 12/27 放進雲端的那份：修正沒記版本、沒有另外一份
saved_fix(old_style)
if os.path.isfile(SIDE):
    os.remove(SIDE)
new_v = [dict(r) for r in new_a]
new_v[7]['pitch'], new_v[9]['speed'] = '四縫線', '150.0'                                     # 這次第 8、10 球都讀對了，新球種3 是另一種球
new_v[4]['pitch'], new_v[8]['pitch'] = '四縫線', '新球種3'
pack(A, new_v, {'P0001': 'm_P0005', 'P0002': 'm_P0014'}, version='2.0.95')
stopped('--dry 也會停', '2.0.89', '2.0.95', argv=('--dry',))
check('--dry 不寫修正表', not os.path.exists(SIDE))
stopped('包跟上次不是同一版、不給 --fix → 停，說要重新給', A, '2.0.89', '2.0.95', '--fix')
check('停的時候把舊的修正寫出來，可以照著改', os.path.isfile(SIDE) and load_json(SIDE) == {A: dict(old_style[A], version='2.0.89')})
stopped('拿舊的那份當 --fix 給也停', A, '2.0.89', '2.0.95', argv=('--fix', SIDE))
fix2 = os.path.join(TMP, 'fix2.json')
with open(fix2, 'w', encoding='utf-8') as f:
    json.dump({A: {'name': {'新球種3': 'JR滑球'}}}, f, ensure_ascii=False)
rc, out = run('--fix', fix2)
r = rows_of(A)
check('照新版重新給 --fix：讀對的沒被改錯', rc == 0 and (r['8']['pitch'], r['9']['pitch'], r['10']['speed']) == ('四縫線', 'JR滑球', '150.0'),
      (out, r['8']['pitch'], r['9']['pitch'], r['10']['speed']))
check('兩份修正表都換成新的、記新的版本', saved_fix() == {A: {'name': {'新球種3': 'JR滑球'}, 'version': '2.0.95'}} and os.path.isfile(SIDE) and load_json(SIDE) == saved_fix())
rc, out = run()
check('同一版再放一次、不給 --fix：照用', rc == 0 and rows_of(A)['9']['pitch'] == 'JR滑球', out)

# ── 放過兩部，再放一次時少了一部、或只剩舊版的包 → 停，不會默默退回去（#40） ────────────────
folder_b, away = (os.path.join(d, f'v{B[-6:]}_2.0.95') for d in (MEDIA, TMP))
pack(B, [pitch(i, 'P0001', 'U0002', 'U0001', pitch='新讀的') for i in range(1, 41)], {}, version='2.0.95')
rc, out = run()
check('（準備）兩部都放好', rc == 0 and rows_of(B)['1']['pitch'] == '新讀的', out)
shutil.move(folder_b, away)
stopped('少一個包 → 停', B)
shutil.move(away, folder_b)
done = os.path.join(folder_b, '完成.json')
whole = load_json(done)
with open(done, 'w', encoding='utf-8') as f:
    json.dump(dict(whole, parts=3), f)
stopped('還沒同步完 → 停', B)
with open(done, 'w', encoding='utf-8') as f:
    json.dump(whole, f)
pack(B, [pitch(i, 'P0001', 'U0002', 'U0001') for i in range(1, 31)], {}, version='2.0.96')   # 更新的版本只讀到 30 球 → 那一部會被跳過
stopped('新版讀到的球太少、那一部被跳過 → 停', B)
shutil.rmtree(os.path.join(MEDIA, f'v{B[-6:]}_2.0.96'))
pack(B, [pitch(i, 'P0001', 'U0002', 'U0001', pitch='舊版') for i in range(1, 41)], {}, version='2.0.90')
shutil.move(folder_b, away)
stopped('最新的包不見了、只剩舊版的 → 停', B, '2.0.90', '2.0.95')
shutil.move(away, folder_b)
rc, out = run()
check('包都回來了 → 照常放', rc == 0 and rows_of(B)['1']['pitch'] == '新讀的' and digest() == sha, out)
with open(fix2, 'w', encoding='utf-8') as f:
    json.dump({B: {'speed': {'1': 151.0}}}, f)
rc, out = run('--fix', fix2, '--dry')
check('新給的 --fix 少了上次有修正的那一部：會提醒', rc == 0 and f'[注意] 上次有看圖修正、這次給的沒有：{A}' in out, out)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'全部通過' if not FAILS else '沒過：' + '、'.join(FAILS)}")
sys.exit(1 if FAILS else 0)
