# -*- coding: utf-8 -*-
"""傳影片片段（v2.0.80）：把直播的一小段抓下來，切成小檔放到雲端硬碟，讓 Claude 看得到。

Claude 在雲端開不了 YouTube（公開、不公開都一樣），但讀得到使用者的雲端硬碟；一個檔要在 9 MB 以內。

用法：
  python tools/send_clip.py 直播網址 1:44:49 [1:51:00]     從哪裡到哪裡（不給結束＝往後 10 分鐘或到影片結束）
  python tools/send_clip.py "網址?t=6289"                  YouTube「從這裡開始分享」的網址，不用再打時間
  python tools/send_clip.py 錄影.mp4 0:30 2:00             電腦裡的影片檔也可以

- 只抓那一段（yt-dlp --download-sections）；抓不到才整支下載（3～4 GB，放 %USERPROFILE%\\Videos\\BBO\\，下次沿用）。
- 放到 影片素材\\片段\\月日_時分秒\\：overview_*.jpg（每 10 秒一張縮圖）、clip_000.mp4…（每 20 秒一個，畫面大小不變、沒有聲音）、說明.txt。
- 遊戲開著就不跑（會搶網路和 CPU）；一次最多 10 分鐘；不碰比賽的紀錄。
"""
import argparse
import datetime
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import paths  # noqa: E402
import video_batch as vb  # noqa: E402

FOLDER = '片段'
MAX_SEC = 600           # 一次最多幾秒
CLIP_SEC = 20           # 一個小檔幾秒
RATE_K = 3000           # 每秒最多幾 kbit：20 秒約 7.5 MB
MAX_BYTES = 9_000_000   # Claude 從雲端讀得到的大小
OVER_SEC = 10           # 縮圖每幾秒一張
OVER_COLS, OVER_ROWS = 4, 6


class Stop(Exception):
    """做不下去：訊息直接給使用者看"""


def parse_time(s):
    """'1:44:49'、'1：44：49'（全形也可以）、'6289'、'6289s'、'1h44m49s' → 秒；空的 → None；看不懂 → Stop"""
    s = str(s or '').strip().replace('：', ':').lower()
    if not s:
        return None
    m = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?', s)
    if m and any(m.groups()):
        h, mi, se = (int(x or 0) for x in m.groups())
        return float(h * 3600 + mi * 60 + se)
    if re.fullmatch(r'\d+(:\d{1,2}){1,2}(\.\d+)?', s):
        v = 0.0
        for p in s.split(':'):
            v = v * 60 + float(p)
        return v
    raise Stop(f'看不懂的時間：{s}（例：1:44:49）')


def url_time(url):
    """網址裡的 t=6289／t=1h44m49s → 秒；沒有 → None"""
    qs = parse_qs(urlparse(url).query)
    v = (qs.get('t') or qs.get('start') or [''])[0]
    try:
        return parse_time(v)
    except Stop:
        return None


def span(start, end, duration=None):
    """→ (開始, 結束, 要跟使用者說的話)；一次最多 MAX_SEC"""
    if duration and start >= duration:
        raise Stop(f'影片只有 {vb.fmt_hms(duration)}，沒有 {vb.fmt_hms(start)}')
    if end is not None and end <= start:
        raise Stop('結束時間要比開始時間晚')
    want = end if end is not None else (duration or start + MAX_SEC)
    if duration:
        want = min(want, duration)
    stop = min(want, start + MAX_SEC)
    note = f'一次最多 {MAX_SEC // 60} 分鐘，這次傳到 {vb.fmt_hms(stop)}；後面的再跑一次' if stop < want - 0.5 else ''
    return start, stop, note


def find_ffmpeg():
    exe = shutil.which('ffmpeg')
    if exe:
        return exe
    probe = vb.find_ffprobe()
    if probe:
        cand = os.path.join(os.path.dirname(probe), 'ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
        if os.path.isfile(cand):
            return cand
    return None


def _run(cmd, **kw):
    # 跟批次讀直播一樣用「低於標準」優先順序
    return subprocess.run(cmd, creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0), **kw)


def download_section(url, vid, start, end, folder, yt_dlp_cmd, ffmpeg):
    """只抓 start～end 到 folder；→ 檔案路徑，失敗回 None"""
    cmd = [*yt_dlp_cmd, '-f', vb.YTDLP_FORMAT, '--no-playlist', '--download-sections', f'*{start:g}-{end:g}',
           '--ffmpeg-location', os.path.dirname(os.path.abspath(ffmpeg)), '-o', os.path.join(folder, '%(id)s.%(ext)s'), url]
    print(f'[下載] {vb.fmt_hms(start)}～{vb.fmt_hms(end)}…')
    if _run(cmd).returncode != 0:
        return None
    return vb.find_existing_video(folder, vid)


def cut(src, offset, length, out, ffmpeg):
    """src 從 offset 秒起 length 秒 → out 裡的 clip_*.mp4、overview_*.jpg；→ 小檔清單"""
    os.makedirs(out, exist_ok=True)
    head = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-ss', f'{offset:g}', '-t', f'{length:g}', '-i', src, '-an']
    r = _run([*head, '-r', '30', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
              '-maxrate', f'{RATE_K}k', '-bufsize', f'{RATE_K}k', '-g', '150', '-force_key_frames', f'expr:gte(t,n_forced*{CLIP_SEC})',
              '-f', 'segment', '-segment_time', str(CLIP_SEC), '-segment_time_delta', '0.05', '-reset_timestamps', '1', os.path.join(out, 'clip_%03d.mp4')],
             capture_output=True, text=True, encoding='utf-8', errors='replace')
    clips = sorted(glob.glob(os.path.join(out, 'clip_*.mp4')))
    if r.returncode != 0 or not clips:
        raise Stop(f'切影片失敗：{(r.stderr or "").strip()[-300:]}')
    big = [os.path.basename(c) for c in clips if os.path.getsize(c) > MAX_BYTES]
    if big:
        print(f'[注意] {len(big)} 個小檔超過 9 MB，Claude 可能讀不到：{"、".join(big[:3])}')
    r = _run([*head, '-vf', f'fps=1/{OVER_SEC}:round=up,scale=480:-2,tile={OVER_COLS}x{OVER_ROWS}', '-q:v', '4',
              os.path.join(out, 'overview_%d.jpg')], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        print('[注意] 縮圖沒做成，小檔還是會傳')
    return clips


def describe(title, start, end, info, size, n):
    """說明.txt：Claude 打開第一個看的"""
    rows = [f'來源：{title}', f'影片裡的時間：{vb.fmt_hms(start)}～{vb.fmt_hms(end)}', f'畫面：{size}']
    ts = info.get('release_timestamp') or info.get('timestamp')
    if ts:
        t = datetime.datetime.fromtimestamp(float(ts) + start, tz=vb.TW_TZ)
        rows.append(f'換算實際時間：{t:%Y-%m-%d %H:%M:%S} 開始（用開播時間算，可能差幾秒）')
    rows += [f'小檔：{n} 個，一個 {CLIP_SEC} 秒（clip_000＝最前面）',
             f'縮圖：每 {OVER_SEC} 秒一張，一排 {OVER_COLS} 張，由左到右、由上到下',
             f'程式版本：{paths.version()}']
    return '\n'.join(rows) + '\n'


def publish(src, dst):
    """每個檔先寫成 .part 再換名字（雲端硬碟不會同步到寫一半的檔）；說明.txt 最後放＝全部放好了"""
    os.makedirs(dst, exist_ok=True)
    for name in sorted(os.listdir(src), key=lambda n: (n == '說明.txt', n)):
        tmp = os.path.join(dst, name + '.part')
        shutil.copyfile(os.path.join(src, name), tmp)
        os.replace(tmp, os.path.join(dst, name))


def out_dir(root, now):
    base = os.path.join(root, FOLDER, f'{now:%m%d_%H%M%S}')
    path, n = base, 2
    while os.path.exists(path):
        path, n = f'{base}_{n}', n + 1
    return path


def video_size(path):
    probe = vb.find_ffprobe()
    try:
        w, h, dur, _ = vb.probe_video(path, probe)
        return f'{w}x{h}', dur
    except Exception:
        return '不知道', None


def send(source, start=None, end=None, root=None, video_dir=None, force=False, now=None):
    """→ 放好的資料夾"""
    if not force:
        import backfill
        if backfill.game_open():
            raise Stop('遊戲開著，先不跑（會搶網路）。打完再點一次')
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise Stop('找不到 ffmpeg。在黑色視窗打：winget install Gyan.FFmpeg，裝完重開再試')
    root = root or (None if os.environ.get('BBO_DATA') else vb.default_cloud_media_dir())
    if not root:
        raise Stop('找不到雲端硬碟的「BBO投球分析」資料夾，請先確認 Google 雲端硬碟有開')
    video_dir = video_dir or vb.default_video_dir()
    local = os.path.isfile(source)
    a = parse_time(start)
    if a is None:
        a = 0.0 if local else url_time(source)
    if a is None:
        raise Stop('沒有開始時間（例：1:44:49）')
    b = parse_time(end)
    info, note = {}, ''
    with tempfile.TemporaryDirectory(prefix='bbo_clip_', ignore_cleanup_errors=True) as tmp:
        if local:
            video, title = source, os.path.basename(source)
        else:
            vid = vb.extract_video_id(source)
            if not vid:
                raise Stop('看不懂的網址，請貼 YouTube 的影片網址')
            url, title = f'https://www.youtube.com/watch?v={vid}', vid
            video = vb.find_existing_video(video_dir, vid)
            info = vb.read_info_json(video_dir, vid)
            yt = vb.find_yt_dlp()
            if not video and not yt:
                raise Stop('找不到 yt-dlp。在黑色視窗打：py -m pip install -U yt-dlp，裝完再試')
            if not info and yt:
                vb.fetch_info_json(url, tmp, yt)
                info = vb.read_info_json(tmp, vid)
            if info.get('live_status') == 'is_live':
                raise Stop('還在直播，結束後再傳')
        if local or video:
            size, dur = video_size(video)
            a, b, note = span(a, b, dur)
            offset = a
        else:
            a, b, note = span(a, b, info.get('duration'))
            offset = 0.0
            video = download_section(url, vid, a, b, tmp, yt, ffmpeg)
            if not video:
                print('[下載] 只抓一段沒成功，改抓整支（3～4 GB，會比較久）')
                if not vb.download_video(url, video_dir, yt) or not vb.find_existing_video(video_dir, vid):
                    raise Stop('下載失敗。先更新再試：py -m pip install -U yt-dlp')
                video, offset = vb.find_existing_video(video_dir, vid), a
            size, _ = video_size(video)
        if note:
            print(f'[注意] {note}')
        print('[整理] 切成小檔…')
        work = os.path.join(tmp, 'out')
        clips = cut(video, offset, b - a, work, ffmpeg)
        with open(os.path.join(work, '說明.txt'), 'w', encoding='utf-8') as f:
            f.write(describe(title, a, b, info, size, len(clips)))
        dst = out_dir(root, now or datetime.datetime.now())
        publish(work, dst)
    mb = sum(os.path.getsize(os.path.join(dst, n)) for n in os.listdir(dst)) / 1e6
    print(f'[完成] {len(clips)} 個小檔、共 {mb:.0f} MB → {dst}')
    print('等雲端硬碟圖示同步完，跟 Claude 說「傳好了」。看完可以整個資料夾刪掉。')
    return dst


def main(argv=None):
    p = argparse.ArgumentParser(description='把直播的一小段放到雲端硬碟給 Claude 看')
    p.add_argument('source', help='YouTube 網址，或電腦裡的影片檔')
    p.add_argument('start', nargs='?', default=None, help='從哪裡開始（例：1:44:49）；網址有 t= 可以不給')
    p.add_argument('end', nargs='?', default=None, help='到哪裡（不給＝往後 10 分鐘或到影片結束）')
    p.add_argument('--out', default=None, help='放哪（預設雲端硬碟的 影片素材）')
    p.add_argument('--force', action='store_true', help='遊戲開著也跑')
    args = p.parse_args(argv)
    try:
        send(args.source, args.start, args.end, root=args.out, force=args.force)
    except Stop as e:
        print(f'[停] {e}')
        return 1
    except KeyboardInterrupt:
        print('\n[停] 取消了，雲端沒有放東西')
        return 130
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
        except Exception:
            pass
    sys.exit(main())
