# -*- coding: utf-8 -*-
"""傳影片片段（v2.0.80）：時間、網址、只抓一段、抓不到改整支、小檔不超過 9 MB、放雲端的順序。不連網路。

    python tests/test_send_clip.py
"""
import contextlib
import datetime
import io
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_clip_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import backfill  # noqa: E402
import send_clip as sc  # noqa: E402
import video_batch as vb  # noqa: E402

FAILS = []
NOW = datetime.datetime(2026, 1, 2, 3, 4, 5)
VID = 'testVideo01'


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


def stopped(fn, *a, **k):
    try:
        fn(*a, **k)
    except sc.Stop as e:
        return str(e)
    return ''


# 1. 時間、網址
check('時間：1:44:49、全形冒號、秒數、1h44m49s 都一樣',
      [sc.parse_time(x) for x in ('1:44:49', '1：44：49', '6289', '6289s', '1h44m49s')] == [6289.0] * 5)
check('時間：空的 → 沒給；亂打 → 說看不懂', sc.parse_time('') is None and '看不懂' in stopped(sc.parse_time, '一點'))
check('網址的 t= 當開始時間', sc.url_time(f'https://youtu.be/{VID}?si=x&t=6289') == 6289.0
      and sc.url_time(f'https://www.youtube.com/live/{VID}?si=x') is None)
check('不給結束 → 到影片結束', sc.span(6289, None, 6708) == (6289, 6708, ''))
a, b, note = sc.span(0, None, 6708)
check('一次最多 10 分鐘，而且會說', (a, b) == (0, 600) and '10 分鐘' in note, (a, b, note))
check('開始超過片長、結束比開始早 → 停', '影片只有' in stopped(sc.span, 7000, None, 6708) and '晚' in stopped(sc.span, 50, 40, 6708))

# 2. 真的切一次（畫面全是雜訊＝最難壓的情況）
FF = sc.find_ffmpeg()
check('這台有 ffmpeg（測試要用）', bool(FF))
if FF:
    src = os.path.join(TMP, 'src.mp4')
    subprocess.run([FF, '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1920x1080:r=30:d=27', '-vf', 'noise=alls=60:allf=t',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '30', src], check=True)
    cloud = os.path.join(TMP, 'cloud')
    with contextlib.redirect_stdout(io.StringIO()):
        out = sc.send(src, '0:03', '0:27', root=cloud, now=NOW)
    names = sorted(os.listdir(out))
    clips = [n for n in names if n.startswith('clip_')]
    durs = [vb.probe_video(os.path.join(out, n), vb.find_ffprobe()) for n in clips]
    check('放在 片段\\月日_時分秒；24 秒 → 20、4 秒兩個小檔', os.path.relpath(out, cloud) == os.path.join('片段', '0102_030405')
          and [round(d[2]) for d in durs] == [20, 4], (out, [d[2] for d in durs]))
    check('畫面大小不變（1920×1080）', all(d[:2] == (1920, 1080) for d in durs), durs)
    big = max(os.path.getsize(os.path.join(out, n)) for n in clips)
    check('全是雜訊也不超過 9 MB', big <= sc.MAX_BYTES, big)
    check('有縮圖、說明，沒有寫一半的檔', 'overview_1.jpg' in names and '說明.txt' in names and not [n for n in names if n.endswith('.part')], names)
    txt = open(os.path.join(out, '說明.txt'), encoding='utf-8').read()
    check('說明寫影片裡的時間、大小、幾個', '0:00:03～0:00:27' in txt and '1920x1080' in txt and '2 個' in txt, txt)
    check('原本的影片還在', os.path.isfile(src))

    # 3. 網址：先只抓一段；不行才整支
    vdir = os.path.join(TMP, 'videos')
    os.makedirs(vdir)
    calls = []
    real = (vb.find_yt_dlp, vb.fetch_info_json, vb.download_video, sc._run)
    vb.find_yt_dlp = lambda: ['yt-dlp']

    def fake_info(url, folder, yt):
        with open(os.path.join(folder, f'{VID}.info.json'), 'w', encoding='utf-8') as f:
            f.write('{"duration": 27, "release_timestamp": 1767290400, "live_status": "was_live"}')
        return True

    def make_run(ok):
        def run(cmd, **kw):
            if cmd[0] != 'yt-dlp':
                return real[3](cmd, **kw)
            calls.append(cmd)
            if ok:
                tmpl = cmd[cmd.index('-o') + 1]
                shutil.copyfile(src, tmpl.replace('%(id)s', VID).replace('%(ext)s', 'mp4'))
            return subprocess.CompletedProcess(cmd, 0 if ok else 1)
        return run

    def fake_full(url, folder, yt):
        calls.append('full')
        shutil.copyfile(src, os.path.join(folder, f'{VID}.mp4'))
        return True

    vb.fetch_info_json, vb.download_video = fake_info, fake_full
    url = f'https://www.youtube.com/live/{VID}?si=x&t=22'
    try:
        sc._run = make_run(True)
        with contextlib.redirect_stdout(io.StringIO()):
            o1 = sc.send(url, root=cloud, video_dir=vdir, now=NOW)
        sec = calls[0][calls[0].index('--download-sections') + 1]
        t1 = open(os.path.join(o1, '說明.txt'), encoding='utf-8').read()
        check('網址：只抓 t= 到結束那一段，不抓整支', sec == '*22-27' and 'full' not in calls and not os.listdir(vdir), (sec, calls))
        check('同一秒再傳一次不會蓋掉上一次', o1 != out and os.path.isdir(out), o1)
        check('說明有換算實際時間（台灣時間）', '2026-01-02 02:00:22' in t1, t1)
        calls.clear()
        sc._run = make_run(False)
        with contextlib.redirect_stdout(io.StringIO()):
            o2 = sc.send(url, root=cloud, video_dir=vdir, now=NOW)
        n2 = [n for n in os.listdir(o2) if n.startswith('clip_')]
        d2 = vb.probe_video(os.path.join(o2, n2[0]), vb.find_ffprobe())[2]
        check('只抓一段失敗 → 抓整支、從那個時間開始切', calls[-1] == 'full' and len(n2) == 1 and round(d2) == 5, (calls, n2, d2))
        calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            sc.send(url, root=cloud, video_dir=vdir, now=NOW)
        check('整支抓過了 → 直接用，不再下載', calls == [], calls)
    finally:
        vb.find_yt_dlp, vb.fetch_info_json, vb.download_video, sc._run = real

    # 4. 停下來的情況都有講原因
    was = backfill.game_open
    backfill.game_open = lambda: True
    n0 = len(os.listdir(os.path.join(cloud, '片段')))
    check('遊戲開著 → 不跑', '遊戲開著' in stopped(sc.send, src, '0', '10', root=cloud))
    backfill.game_open = was
    check('不是 YouTube 網址 → 說看不懂', '看不懂的網址' in stopped(sc.send, 'https://example.com/x', '1', root=cloud))
    check('沒給時間 → 說要時間', '沒有開始時間' in stopped(sc.send, f'https://youtu.be/{VID}', root=cloud))
    check('找不到雲端硬碟 → 說清楚（測試時不會寫到真的雲端）', '雲端硬碟' in stopped(sc.send, src, '0', '10'))
    check('停下來的都沒有在雲端留東西', len(os.listdir(os.path.join(cloud, '片段'))) == n0)
    # 說明.txt 最後才放：看到它就是全部放好了
    order, rep = [], os.replace
    os.replace = lambda x, y: (order.append(os.path.basename(y)), rep(x, y))[1]
    try:
        sc.publish(out, os.path.join(TMP, 'pub'))
    finally:
        os.replace = rep
    check('說明.txt 最後才放', order[-1] == '說明.txt' and len(order) == len(names), order)

bat = open(os.path.join(ROOT, '9_傳影片片段.bat'), 'rb').read()
check('9_傳影片片段.bat：CRLF、叫的是 send_clip.py', b'\r\n' in bat and bat.count(b'\n') == bat.count(b'\r\n') and b'tools\\send_clip.py' in bat)
shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)))
sys.exit(1 if FAILS else 0)
