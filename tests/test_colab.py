# -*- coding: utf-8 -*-
"""在 Colab 上讀直播（tools/colab_batch.py、colab/read_streams.ipynb；P1-11）：不連 YouTube、不用真的 Colab。
假的雲端硬碟＋假影片跑完整個流程，確認：只寫 影片素材\\colab、場次時間是台灣時間（Colab 是 UTC）、YouTube 擋住會停下來講清楚、
斷線再跑會接著做、筆記本照順序跑得完。

    python tests/test_colab.py
"""
import contextlib
import csv
import datetime
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import zipfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_colab_test_')
CONTENT = os.path.join(TMP, 'content')                       # 代替 Colab 的 /content
os.environ['TZ'] = 'UTC'                                     # Colab 的時區
os.environ['BBO_COLAB_WORK'] = os.path.join(CONTENT, 'bbo_work')
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import colab_batch as cb  # noqa: E402

BASE = os.path.join(ROOT, 'tests', 'baseline')
FAILS = []


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


def fake_video(path, seconds=16, size=(1920, 1080)):
    """假影片：草地色背景＋準確度基準的記分板貼右上角（跟 test_video 一樣的做法）"""
    game = 'bbo_20261205_232805'
    rows = [r for r in csv.DictReader(open(os.path.join(BASE, 'scoreboards.csv'), encoding='utf-8-sig'))
            if r['game'] == game and r['visible'] == '1']
    wr = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), 10, size)
    assert wr.isOpened(), '這台電腦的 OpenCV 寫不了 mp4'
    for k in range(seconds // 2):
        sb = cv2.imread(os.path.join(BASE, 'scoreboards', game, f"c{int(rows[k % len(rows)]['idx']):04d}.png"))
        sb = cv2.resize(sb, (round(sb.shape[1] / 1.75), round(sb.shape[0] / 1.75)), interpolation=cv2.INTER_AREA)
        img = np.full((size[1], size[0], 3), (40, 110, 50), np.uint8)
        img[:sb.shape[0], size[0] - sb.shape[1]:] = sb
        for _ in range(20):
            wr.write(img)
    wr.release()


def make_drive(root, vids):
    """假的雲端硬碟：BBO投球分析\\影片素材（清單、紀錄、整部\\）＋db、learned"""
    drive = os.path.join(root, 'BBO投球分析')
    media = os.path.join(drive, '影片素材')
    for d in (os.path.join(media, '整部'), os.path.join(drive, 'db', 'store'), os.path.join(drive, 'learned')):
        os.makedirs(d)
    with open(os.path.join(drive, 'db', 'all_pitches.csv'), 'w') as f:
        f.write('不能動')
    np.savez(os.path.join(drive, 'learned', 'tab_names.npz'), x=np.zeros(1))
    with open(os.path.join(media, 'own_streams.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['標題', '網址', '影片ID', '日期', '長度', '備註'])
        for vid, date, length in vids:
            w.writerow(['我的直播', f'https://www.youtube.com/live/{vid}', vid, date, length, ''])
    return drive, media


def put_whole(media, vid, start):
    fake_video(os.path.join(media, '整部', f'{vid}.mp4'))
    tw = datetime.timezone(datetime.timedelta(hours=8))
    with open(os.path.join(media, '整部', f'{vid}.info.json'), 'w', encoding='utf-8') as f:
        json.dump({'id': vid, 'release_timestamp': datetime.datetime(*start, tzinfo=tw).timestamp()}, f)


def snapshot(folder, skip):
    out = {}
    for d, _, fs in os.walk(folder):
        for f in fs:
            p = os.path.join(d, f)
            if not p.startswith(skip):
                out[os.path.relpath(p, folder)] = hashlib.sha256(open(p, 'rb').read()).hexdigest()
    return out


def run(*args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cb.main(list(args))
    return rc, buf.getvalue()


def last_result(media):
    return json.load(open(max(glob.glob(os.path.join(media, 'colab', '結果_*.json')), key=os.path.getmtime), encoding='utf-8'))


try:
    # 1. 清單：兩份合起來、短的在前面、電腦最後一次讀的數字
    drive, media = make_drive(os.path.join(TMP, 'a'), [('testVideo01', '2026-12-07', '34:30'), ('testVideo02', '2026-11-29', '3:42:14')])
    with open(os.path.join(media, 'batch_log.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(cb.vb.FIELDS)
        w.writerow(['testVideo01', '2026-12-07', '0:34:29', '完成', '200', '1', '1/2', '0:20:00', '2.0.19'])
        w.writerow(['testVideo01', '2026-12-07', '0:34:29', '完成', '214', '1', '1/2', '0:15:04', '2.0.29'])
        w.writerow(['testVideo01', '2026-12-07', '0:34:29', '失敗：下載', '', '', '', '0:00:00', '2.0.30'])
        w.writerow(['testVideo03', '2026-12-10', '2:25:15', '完成', '738', '4', '1/2', '0:56:33', '2.0.42'])
    got = cb.streams(media)
    check('短的在前面、只在紀錄裡的也算', [e['id'] for e in got] == ['testVideo01', 'testVideo03', 'testVideo02'], got)
    check('電腦最後一次讀完的數字', got[0]['old'] == {'pitches': 214, 'games': 1, 'took': '0:15:04', 'version': '2.0.29'}, got[0])
    check('沒讀過的沒有得比', got[2]['old'] is None and got[2]['sec'] == 3 * 3600 + 42 * 60 + 14, got[2])

    # 2. yt-dlp 的錯誤講成白話
    for text, code in [
            ('ERROR: [youtube] testVideo01: Sign in to confirm you’re not a bot. Use --cookies-from-browser or --cookies', 'blocked'),
            ('ERROR: unable to download video data: HTTP Error 403: Forbidden', 'blocked'),
            ('ERROR: [youtube] testVideo01: Private video. Sign in if you\'ve been granted access to this video', 'private'),
            ('ERROR: [youtube] testVideo01: Video unavailable. This video has been removed by the uploader', 'gone'),
            ('ERROR: [youtube] testVideo01: Requested format is not available. Use --list-formats', 'format'),
            ('ERROR: Unable to connect to proxy', 'failed')]:
        check(f'看得懂：{text[:46]}…', cb.why(text)[0] == code, cb.why(text))

    # 3. 測試片段：答案照順序比，漏一球後面的還是算；檔不完整要講
    rows = [dict(zip(('result', 'pitch', 'speed'), a)) for a in cb.CLIP_ANSWER]
    check('一樣的 14 球', cb.same_as_answer(rows) == 14)
    check('中間漏一球 → 13', cb.same_as_answer(rows[:4] + rows[5:]) == 13)
    check('球速讀錯兩球 → 12', cb.same_as_answer([dict(r, speed='1') if k in (2, 9) else r for k, r in enumerate(rows)]) == 12)
    check('沒有測試片段', cb.check_clip(media)['state'] == 'missing')
    os.makedirs(os.path.join(media, 'clips'))
    with open(os.path.join(media, 'clips', 'clipA.mp4.part01'), 'wb') as f:
        f.write(b'half')
    check('測試片段不完整 → 不拿來比', cb.check_clip(media) == {'state': 'missing', 'msg': '測試片段不完整（1 份）'}, cb.check_clip(media))
    shutil.rmtree(os.path.join(media, 'clips'))

    # 4. 試跑：雲端硬碟有整部 → 不用抓；只寫 影片素材\colab；時間是台灣時間
    put_whole(media, 'testVideo01', (2026, 12, 7, 9, 25, 3))
    before = snapshot(drive, os.path.join(media, 'colab'))
    rc, out = run('--drive', drive)
    res = last_result(media)
    r = res['streams'][0]
    check('試跑只讀最短的一部', rc == 0 and [x['id'] for x in res['streams']] == ['testVideo01'] and r['state'] == 'done', (rc, out[-1500:], res))
    check('場次時間是台灣時間（這台設成 UTC）', r.get('game') == 'bbo_20261207_092503', r)
    check('雲端硬碟別的檔都沒動', snapshot(drive, os.path.join(media, 'colab')) == before)
    folder = os.path.join(media, 'colab', f"testVideo01_{res['version']}")
    names = [n for p in sorted(glob.glob(os.path.join(folder, 'part*.zip'))) for n in zipfile.ZipFile(p).namelist()]
    want = [f"{r.get('game')}/{x}" for x in ('pitches.csv', 'meta.json', 'issues.json', 'events.csv')] + ['db_own/space.json']
    check('之後要放進資料庫的檔都在', all(x in names for x in want), (want, names[:20]))
    check('一包不超過 9 MB', all(os.path.getsize(p) <= 9 * 1048576 for p in glob.glob(os.path.join(folder, 'part*.zip'))))
    check('暫存的影片刪掉了', not glob.glob(os.path.join(cb.WORK, 'testVideo01*')))
    html = open(os.path.join(cb.WORK, 'result.html'), encoding='utf-8').read()
    check('結果頁有電腦上次的數字、沒有影片 ID', '214 球' in html and 'testVideo01' not in html, html)
    check('0 球 vs 214 球 → 說差比較多', res['verdict'][0] == 'warn' and '差比較多' in res['verdict'][1], res['verdict'])

    # 5. 全部：YouTube 擋住就不再試別部；雲端硬碟有的照讀；讀過的跳過；--force 重讀
    put_whole(media, 'testVideo02', (2026, 11, 29, 20, 0, 0))
    asked = []

    def blocked(cmd, **kw):
        asked.append(cmd[-1])
        return types.SimpleNamespace(returncode=1, stdout='', stderr='ERROR: [youtube] x: Sign in to confirm you’re not a bot.')
    real_run = cb.subprocess.run
    cb.subprocess.run = blocked
    try:
        with open(os.path.join(media, 'own_streams.csv'), 'a', encoding='utf-8', newline='') as f:
            csv.writer(f).writerow(['我的直播', 'https://youtu.be/testVideo04', 'testVideo04', '2026-12-05', '1:47:37', ''])
        rc, out = run('--drive', drive, '--all', '--jobs', '2')
        res = last_result(media)
        st = {x['id']: x['state'] for x in res['streams']}
        check('全部：讀過的跳過、雲端有的照讀、抓不到的標擋住', res['skipped'] == 1 and
              st == {'testVideo02': 'done', 'testVideo03': 'blocked', 'testVideo04': 'blocked'}, (st, out[-1500:]))
        check('擋住了就不再一直試', len(asked) == 1, asked)
        check('結果講清楚要改成放影片檔', res['verdict'][0] == 'warn' and 'YouTube' in res['verdict'][1] and '雲端硬碟' in res['verdict'][2], res['verdict'])
        rc, out = run('--drive', drive, '--all')
        check('斷線再跑：只剩沒讀成的', {x['id'] for x in last_result(media)['streams']} == {'testVideo03', 'testVideo04'} and last_result(media)['skipped'] == 2)
        rc, out = run('--drive', drive, '--all', '--force')
        check('--force 全部重來', len(last_result(media)['streams']) == 4 and last_result(media)['skipped'] == 0)
    finally:
        cb.subprocess.run = real_run

    # 6. 測試片段讀得不一樣 → 不跑全部；程式自己出錯也要留下原因；選錯 Google 帳號要講
    real = cb.check_clip
    cb.check_clip = lambda m: {'state': 'diff', 'same': 5, 'total': 14, 'got': 9, 'wall': 1.0}
    rc, out = run('--drive', drive, '--all', '--force')
    res = last_result(media)
    check('測試片段不一樣 → 不跑全部', rc == 1 and 'streams' not in res and res['verdict'][0] == 'bad', res)

    def boom(m):
        raise RuntimeError('壞掉了')
    cb.check_clip = boom
    rc, out = run('--drive', drive)
    check('出錯 → 原因留在雲端硬碟', rc == 1 and '壞掉了' in last_result(media)['error'], last_result(media))
    cb.check_clip = real
    rc, out = run('--drive', os.path.join(TMP, 'nobody'))
    check('雲端硬碟裡沒有 → 提醒是不是別的帳號', rc == 2 and '帳號' in out, out)

    # 7. 筆記本：存檔時沒有留下輸出；三格照順序跑得完（main 還沒有這支程式 → 用測試中的那一版）
    nb = json.load(open(os.path.join(ROOT, 'colab', 'read_streams.ipynb'), encoding='utf-8'))
    cells = [c for c in nb['cells'] if c['cell_type'] == 'code']
    check('筆記本裡沒有上次的輸出（公開 repo）', all(not c['outputs'] and c['execution_count'] is None for c in cells))
    calls, shown, flushed = [], [], []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ['git', 'clone']:
            branch, dst = cmd[cmd.index('-b') + 1], cmd[-1]
            os.makedirs(os.path.join(dst, 'tools'))
            if branch != 'main':
                shutil.rmtree(dst)
                shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns('.git', 'baseline'))
        if 'venv' in cmd:
            os.makedirs(os.path.join(cmd[-1], 'bin'))
            with open(os.path.join(cmd[-1], 'bin', 'python'), 'w') as f:       # 同一個 Python（CI 已經裝好套件）
                f.write(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
            os.chmod(os.path.join(cmd[-1], 'bin', 'python'), 0o755)
        return types.SimpleNamespace(returncode=0, stdout='', stderr='')

    def mount(path):
        os.makedirs(path)
        os.symlink(os.path.dirname(drive), os.path.join(path, 'MyDrive'))
    fakes = {'google': types.ModuleType('google'), 'google.colab': types.ModuleType('google.colab'),
             'IPython': types.ModuleType('IPython'), 'IPython.display': types.ModuleType('IPython.display')}
    fakes['google.colab'].drive = types.SimpleNamespace(mount=mount, flush_and_unmount=lambda: flushed.append(1))
    fakes['IPython.display'].HTML, fakes['IPython.display'].display = str, shown.append
    sys.modules.update(fakes)
    ns, buf = {'__name__': '__main__'}, io.StringIO()
    subprocess.run = fake_run
    try:
        with contextlib.redirect_stdout(buf):
            for c in cells:
                exec(compile(''.join(c['source']).replace("'/content", f"'{CONTENT}"), c['metadata']['id'], 'exec'), ns)
    finally:
        subprocess.run = real_run
    clones = [c[c.index('-b') + 1] for c in calls if c[:2] == ['git', 'clone']]
    check('main 沒有這支程式 → 換測試中的那一版', clones == ['main', 'colab-streams'], clones)
    check('自己一個環境、照 colab/requirements.txt 裝', any(str(c[-1]).endswith('colab/requirements.txt') for c in calls), calls)
    check('跑完直接看得到結果、等上傳完', len(shown) == 1 and '那部' in shown[0] and flushed == [1], (shown, buf.getvalue()[-1500:]))
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print('\n' + ('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)))
sys.exit(1 if FAILS else 0)
