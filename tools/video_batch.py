# -*- coding: utf-8 -*-
"""批次讀直播（P1-5）：把 YouTube 播放清單或 own_streams.csv 裡的直播一支一支下載、確認 1080p、跑讀影片進 SQLite。

用法：
  python tools/video_batch.py                                 讀雲端 影片素材\\own_streams.csv
  python tools/video_batch.py https://www.youtube.com/playlist?list=...
  python tools/video_batch.py https://youtube.com/live/影片ID
  python tools/video_batch.py 影片素材\\own_streams.csv --delete-video

- 下載到 %USERPROFILE%\\Videos\\BBO\\（H.264 最高 1080p、純影像＋.info.json）；已下載過的直接沿用。
- 用 ffprobe 確認是 1920x1080；不是就記「跳過：解析度」不跑。
- 用目前這個程式資料夾的 Python（安裝版 .venv）跑 engine\\video_run.py --kind own，
  不改 BBO_DATA，結果會照 local_settings.json 進雲端的 db\\store\\。
- 每支跑完馬上寫進 影片素材\\batch_log.csv：同一個影片 ID、同一版程式已經完成或解析度不符就跳過；
  之前失敗或中途停掉，下次接著跑。
- 跑完預設保留影片檔；加 --delete-video 會在成功跑完後刪除該支影片檔（.mp4）。
"""
import argparse
import csv
import datetime
import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import cloud_setup  # noqa: E402
import paths  # noqa: E402

FIELDS = [
    '影片 ID', '直播日期', '長度', '狀態',
    '幾球', '幾場', '投手卡接上幾張', '花多久', '程式版本',
]
TARGET_W, TARGET_H = 1920, 1080
YTDLP_FORMAT = 'bv*[vcodec^=avc1][height<=1080]'
TW_TZ = datetime.timezone(datetime.timedelta(hours=8))
_ID_RE = re.compile(r'^[A-Za-z0-9_-]{11}$')


def fmt_hms(seconds):
    if seconds is None or seconds < 0:
        return ''
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f'{h}:{m:02d}:{sec:02d}'


def extract_video_id(text):
    """從 YouTube 網址或裸影片 ID 取出 11 碼影片 ID；不是就回 None"""
    s = (text or '').strip()
    if not s:
        return None
    if _ID_RE.match(s):
        return s
    try:
        u = urlparse(s)
    except ValueError:
        return None
    host = (u.netloc or '').lower()
    if host.startswith('www.'):
        host = host[4:]
    if host.startswith('m.'):
        host = host[2:]
    if host == 'youtu.be':
        cand = u.path.strip('/').split('/')[0]
        return cand if _ID_RE.match(cand) else None
    if host in ('youtube.com', 'music.youtube.com'):
        qs = parse_qs(u.query)
        if 'v' in qs and qs['v']:
            cand = qs['v'][0]
            if _ID_RE.match(cand):
                return cand
        parts = [p for p in u.path.strip('/').split('/') if p]
        if len(parts) >= 2 and parts[0] in ('live', 'shorts', 'embed', 'v'):
            cand = parts[1]
            if _ID_RE.match(cand):
                return cand
    return None


def is_playlist_url(text):
    """判斷是否為 YouTube 播放清單或頻道直播列表網址"""
    s = (text or '').strip()
    if not s.startswith(('http://', 'https://')):
        return False
    try:
        u = urlparse(s)
    except ValueError:
        return False
    host = (u.netloc or '').lower()
    if 'youtube.com' not in host:
        return False
    path = u.path.rstrip('/')
    qs = parse_qs(u.query)
    if path == '/playlist' and 'list' in qs:
        return True
    if 'list' in qs and not extract_video_id(s):
        return True
    if path.endswith('/streams') or path.endswith('/videos'):
        return True
    return False


def default_video_dir():
    return os.path.join(os.path.expanduser('~'), 'Videos', 'BBO')


def default_cloud_media_dir():
    """找雲端硬碟裡的 BBO投球分析\\影片素材；找不到回 None"""
    if paths.CLOUD:
        base = os.path.dirname(os.path.abspath(paths.DB))
        if os.path.isdir(base):
            return os.path.join(base, '影片素材')
    for _kind, root in cloud_setup.find_roots():
        base = os.path.join(root, cloud_setup.FOLDER)
        if os.path.isdir(base):
            return os.path.join(base, '影片素材')
    return None


def default_log_path():
    # 測試用 BBO_DATA 時，預設紀錄也留在暫存資料夾，不寫到真實雲端
    if os.environ.get('BBO_DATA'):
        return os.path.join(paths.DATA, 'video', 'batch_log.csv')
    media = default_cloud_media_dir()
    if media:
        return os.path.join(media, 'batch_log.csv')
    return os.path.join(paths.DATA, 'video', 'batch_log.csv')


def default_source_csv():
    media = default_cloud_media_dir()
    if media:
        return os.path.join(media, 'own_streams.csv')
    return None


def find_yt_dlp():
    """找本機可用的 yt-dlp 指令（回傳 list，找不到回 None）"""
    exe = shutil.which('yt-dlp')
    if exe:
        return [exe]
    if importlib.util.find_spec('yt_dlp') is not None:
        return [sys.executable, '-m', 'yt_dlp']
    if os.name == 'nt':
        py = shutil.which('py')
        if py:
            try:
                r = subprocess.run([py, '-m', 'yt_dlp', '--version'],
                                   capture_output=True, text=True, timeout=10)
                if r.returncode == 0:
                    return [py, '-m', 'yt_dlp']
            except OSError:
                pass
        local_app = os.environ.get('LOCALAPPDATA', '')
        if local_app:
            cands = sorted(glob.glob(os.path.join(local_app, 'Programs', 'Python', 'Python*', 'Scripts', 'yt-dlp.exe')),
                           reverse=True)
            if cands:
                return [cands[0]]
    return None


def find_ffprobe():
    exe = shutil.which('ffprobe')
    if exe:
        return exe
    ff = shutil.which('ffmpeg')
    if ff:
        cand = os.path.join(os.path.dirname(ff), 'ffprobe.exe' if os.name == 'nt' else 'ffprobe')
        if os.path.isfile(cand):
            return cand
    return None


def load_csv_entries(csv_path):
    """從 own_streams.csv 讀出要處理的影片清單"""
    entries = []
    seen = set()
    with open(csv_path, encoding='utf-8-sig', newline='') as f:
        rd = csv.DictReader(f)
        for row in rd:
            url = (row.get('網址') or row.get('url') or row.get('URL') or '').strip()
            vid = (row.get('影片ID') or row.get('影片 ID') or row.get('id') or row.get('ID') or '').strip()
            if not vid and url:
                vid = extract_video_id(url) or ''
            elif vid:
                vid = extract_video_id(vid) or vid
            if not vid or vid in seen:
                continue
            if not url:
                url = f'https://www.youtube.com/watch?v={vid}'
            seen.add(vid)
            entries.append({
                'id': vid,
                'url': url,
                'date': (row.get('日期') or row.get('直播日期') or '').strip(),
                'live_status': '',
            })
    return entries


def load_playlist_entries(url, yt_dlp_cmd):
    """用 yt-dlp 展開 YouTube 播放清單（只抓清單，不下載影片）"""
    if not yt_dlp_cmd:
        raise RuntimeError('找不到 yt-dlp，無法讀取播放清單（請先安裝：py -m pip install -U yt-dlp）')
    cmd = [*yt_dlp_cmd, '--flat-playlist', '--dump-single-json', '--no-warnings', url]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        msg = (r.stderr or r.stdout or '').strip().splitlines()
        tail = msg[-1] if msg else f'rc={r.returncode}'
        raise RuntimeError(f'讀取播放清單失敗：{tail}')
    data = json.loads(r.stdout)
    raw = data.get('entries') or []
    entries, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        vid = item.get('id') or extract_video_id(item.get('url') or item.get('webpage_url') or '')
        if not vid or vid in seen:
            continue
        seen.add(vid)
        link = item.get('webpage_url') or item.get('url') or f'https://www.youtube.com/watch?v={vid}'
        if not link.startswith(('http://', 'https://')):
            link = f'https://www.youtube.com/watch?v={vid}'
        ud = str(item.get('upload_date') or '')
        date_str = f'{ud[:4]}-{ud[4:6]}-{ud[6:8]}' if len(ud) == 8 and ud.isdigit() else ''
        entries.append({
            'id': vid,
            'url': link,
            'date': date_str,
            'live_status': item.get('live_status') or '',
        })
    return entries


def resolve_entries(source, yt_dlp_cmd=None):
    """把輸入（CSV 路徑、播放清單網址、單支網址或影片 ID）轉成統一清單"""
    if not source:
        csv_path = default_source_csv()
        if not csv_path or not os.path.isfile(csv_path):
            raise FileNotFoundError(
                '沒有指定網址或 CSV，而且找不到預設的 影片素材\\own_streams.csv；'
                '請在後面貼上 YouTube 播放清單網址或 own_streams.csv 路徑。'
            )
        print(f'[批次] 使用清單：{csv_path}')
        return load_csv_entries(csv_path)
    if os.path.isfile(source):
        print(f'[批次] 使用清單：{source}')
        return load_csv_entries(source)
    if is_playlist_url(source):
        print(f'[批次] 讀取播放清單：{source}')
        return load_playlist_entries(source, yt_dlp_cmd)
    vid = extract_video_id(source)
    if vid:
        url = source if source.startswith(('http://', 'https://')) else f'https://www.youtube.com/watch?v={vid}'
        return [{'id': vid, 'url': url, 'date': '', 'live_status': ''}]
    raise ValueError(f'認不得這個輸入（不是存在的 CSV、播放清單網址或 YouTube 影片網址）：{source}')


def load_done_map(log_path, version):
    """讀 batch_log.csv：找出同一版程式已經完成（或解析度不符跳過）的影片 ID"""
    done = {}
    if not os.path.isfile(log_path):
        return done
    with open(log_path, encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            vid = (row.get('影片 ID') or '').strip()
            ver = (row.get('程式版本') or '').strip()
            st = (row.get('狀態') or '').strip()
            if not vid or ver != version:
                continue
            if st == '完成' or st.startswith('跳過：解析度'):
                done[vid] = st
    return done


def append_log(log_path, row):
    """把一筆結果立刻寫進 batch_log.csv（UTF-8 BOM，Excel 直接開不亂碼）。
    整個檔寫到暫存檔再換掉，不用附加：雲端硬碟上附加曾經寫到檔案中間（2026-12-09 all_pitches.csv）"""
    parent = os.path.dirname(os.path.abspath(log_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    old = []
    if os.path.isfile(log_path):
        with open(log_path, encoding='utf-8-sig', newline='') as f:
            old = [r for r in csv.DictReader(f) if None not in r]
    tmp = log_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction='ignore')
        w.writeheader()
        w.writerows(old)
        w.writerow({k: row.get(k, '') for k in FIELDS})
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, log_path)


def find_existing_video(video_dir, video_id):
    """找已經下載好的影片檔（優先 .mp4）"""
    mp4 = os.path.join(video_dir, f'{video_id}.mp4')
    if os.path.isfile(mp4):
        return mp4
    for ext in ('mkv', 'webm'):
        p = os.path.join(video_dir, f'{video_id}.{ext}')
        if os.path.isfile(p):
            return p
    return None


def read_info_json(video_dir, video_id):
    p = os.path.join(video_dir, f'{video_id}.info.json')
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def info_live_date(info, fallback=''):
    """從 .info.json 取出台灣時間的直播日期 YYYY-MM-DD"""
    for key in ('release_timestamp', 'timestamp'):
        ts = info.get(key)
        if ts is not None:
            try:
                dt = datetime.datetime.fromtimestamp(float(ts), tz=TW_TZ)
                return dt.strftime('%Y-%m-%d')
            except (TypeError, ValueError, OSError):
                pass
    ud = str(info.get('upload_date') or '')
    if len(ud) == 8 and ud.isdigit():
        return f'{ud[:4]}-{ud[4:6]}-{ud[6:8]}'
    return fallback


def fetch_info_json(url, video_dir, yt_dlp_cmd):
    os.makedirs(video_dir, exist_ok=True)
    tmpl = os.path.join(video_dir, '%(id)s')
    cmd = [*yt_dlp_cmd, '--skip-download', '--write-info-json', '--no-playlist', '-o', tmpl, url]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    return r.returncode == 0


def download_video(url, video_dir, yt_dlp_cmd):
    """用 yt-dlp 下載純影像 H.264 1080p 與 .info.json"""
    os.makedirs(video_dir, exist_ok=True)
    tmpl = os.path.join(video_dir, '%(id)s.%(ext)s')
    cmd = [*yt_dlp_cmd, '-f', YTDLP_FORMAT, '--write-info-json', '--no-playlist', '-o', tmpl, url]
    print(f'[下載] {" ".join(cmd)}')
    r = subprocess.run(cmd)
    return r.returncode == 0


def probe_video(video_path, ffprobe_cmd):
    """用 ffprobe 檢查解析度與片長，回傳 (width, height, duration_sec, codec_name)"""
    cmd = [
        ffprobe_cmd, '-v', 'error',
        '-select_streams', 'v:0',
        '-show_entries', 'stream=width,height,codec_name:format=duration',
        '-of', 'json',
        video_path,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f'ffprobe rc={r.returncode}').strip())
    data = json.loads(r.stdout)
    streams = data.get('streams') or []
    if not streams:
        raise RuntimeError('找不到影像軌')
    st = streams[0]
    w = int(st.get('width') or 0)
    h = int(st.get('height') or 0)
    codec = st.get('codec_name') or ''
    dur_raw = (data.get('format') or {}).get('duration') or st.get('duration')
    dur = float(dur_raw) if dur_raw is not None else None
    return w, h, dur, codec


def parse_video_run_output(lines):
    """從 engine/video_run.py 的輸出擷取幾球、幾場、投手卡接上幾張、場次資料夾與資料庫錯誤"""
    pitches = None
    games = None
    cards = ''
    out_dir = None
    db_error = None
    for line in lines:
        s = line.strip()
        m = re.search(r'\[紀錄\]\s*共\s*(\d+)\s*球', s)
        if m:
            pitches = int(m.group(1))
        m = re.search(r'\[影片\]\s*資料庫：(\d+)\s*場.*?投手卡接上\s*(\d+/\d+)\s*張', s)
        if m:
            games = int(m.group(1))
            cards = m.group(2)
        m = re.search(r'\[影片\]\s*放進資料庫失敗：(.+)$', s)
        if m:
            db_error = m.group(1).strip()
        m = re.search(r'\[影片\]\s*完成：(.+)$', s)
        if m:
            out_dir = m.group(1).strip()
    # 若某行沒抓到，從場次資料夾補算
    if out_dir and os.path.isdir(out_dir):
        if pitches is None:
            pcsv = os.path.join(out_dir, 'pitches.csv')
            if os.path.isfile(pcsv):
                with open(pcsv, encoding='utf-8-sig', newline='') as f:
                    pitches = max(0, sum(1 for _ in csv.reader(f)) - 1)
        if games is None:
            split_files = [fn for fn in os.listdir(out_dir) if re.match(r'^pitches_\d+\.csv$', fn)]
            if split_files:
                games = len(split_files)
            elif pitches:
                games = 1
            else:
                games = 0
    return {
        'pitches': '' if pitches is None else str(pitches),
        'games': '' if games is None else str(games),
        'cards': cards,
        'out_dir': out_dir,
        'db_error': db_error,
    }


def run_video_engine(video_path, kind='own'):
    """用目前這個 Python（安裝版 .venv）跑 engine/video_run.py，不改 BBO_DATA"""
    script = os.path.join(ROOT, 'engine', 'video_run.py')
    cmd = [sys.executable, script, video_path, '--kind', kind]
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    env['PYTHONUNBUFFERED'] = '1'
    print(f'[讀影片] {" ".join(cmd)}')
    # 讀影片很吃 CPU：Windows 上用「低於標準」優先順序跑，批次跑到一半開遊戲時讓遊戲（和即時收集器）先用 CPU
    flags = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
    t0 = time.time()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        env=env,
        creationflags=flags,
    )
    lines = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            lines.append(line)
        rc = proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        raise
    return rc, lines, time.time() - t0


def process_one(
    entry,
    *,
    video_dir,
    log_path,
    version,
    done_map,
    kind='own',
    delete_video=False,
    force=False,
    dry_run=False,
    yt_dlp_cmd=None,
    ffprobe_cmd=None,
    fetch_info_fn=fetch_info_json,
    download_fn=download_video,
    probe_fn=probe_video,
    run_video_fn=run_video_engine,
):
    vid = entry['id']
    url = entry['url']
    if not force and vid in done_map:
        print(f'[跳過] {vid}（v{version} 已有紀錄：{done_map[vid]}）')
        return 'skipped_done'

    if dry_run:
        existing = find_existing_video(video_dir, vid)
        tag = '已下載' if existing else '待下載'
        print(f'[預覽] {vid}（{tag}）{url}')
        return 'dry_run'

    if entry.get('live_status') == 'is_live':
        print(f'[跳過] {vid} 正在直播中，結束後再跑')
        append_log(log_path, {
            '影片 ID': vid, '直播日期': entry.get('date', ''), '長度': '',
            '狀態': '跳過：直播中', '幾球': '', '幾場': '', '投手卡接上幾張': '',
            '花多久': '0:00:00', '程式版本': version,
        })
        return 'skipped_live'

    video_path = find_existing_video(video_dir, vid)
    info = read_info_json(video_dir, vid)

    # 先確認 .info.json（還沒下載前也能用來避免誤抓正在直播的串流）
    if not info and yt_dlp_cmd:
        fetch_info_fn(url, video_dir, yt_dlp_cmd)
        info = read_info_json(video_dir, vid)

    if info.get('is_live') or info.get('live_status') == 'is_live':
        print(f'[跳過] {vid} 正在直播中，結束後再跑')
        append_log(log_path, {
            '影片 ID': vid, '直播日期': info_live_date(info, entry.get('date', '')), '長度': '',
            '狀態': '跳過：直播中', '幾球': '', '幾場': '', '投手卡接上幾張': '',
            '花多久': '0:00:00', '程式版本': version,
        })
        return 'skipped_live'

    if not video_path:
        if not yt_dlp_cmd:
            print(f'[失敗] {vid} 尚未下載，且找不到 yt-dlp（請先安裝：py -m pip install -U yt-dlp）')
            append_log(log_path, {
                '影片 ID': vid, '直播日期': info_live_date(info, entry.get('date', '')), '長度': '',
                '狀態': '失敗：找不到 yt-dlp', '幾球': '', '幾場': '', '投手卡接上幾張': '',
                '花多久': '0:00:00', '程式版本': version,
            })
            return 'failed'
        ok = download_fn(url, video_dir, yt_dlp_cmd)
        video_path = find_existing_video(video_dir, vid)
        info = read_info_json(video_dir, vid) or info
        if not ok or not video_path:
            print(f'[失敗] {vid} 下載失敗')
            append_log(log_path, {
                '影片 ID': vid, '直播日期': info_live_date(info, entry.get('date', '')), '長度': '',
                '狀態': '失敗：下載', '幾球': '', '幾場': '', '投手卡接上幾張': '',
                '花多久': '0:00:00', '程式版本': version,
            })
            return 'failed'
    else:
        print(f'[沿用] {video_path}')

    live_date = info_live_date(info, entry.get('date', ''))
    if not ffprobe_cmd:
        print(f'[失敗] {vid} 找不到 ffprobe，無法檢查解析度')
        append_log(log_path, {
            '影片 ID': vid, '直播日期': live_date, '長度': fmt_hms(info.get('duration')),
            '狀態': '失敗：找不到 ffprobe', '幾球': '', '幾場': '', '投手卡接上幾張': '',
            '花多久': '0:00:00', '程式版本': version,
        })
        return 'failed'

    try:
        w, h, dur, _codec = probe_fn(video_path, ffprobe_cmd)
    except Exception as e:
        print(f'[失敗] {vid} ffprobe 失敗：{e}')
        append_log(log_path, {
            '影片 ID': vid, '直播日期': live_date, '長度': fmt_hms(info.get('duration')),
            '狀態': '失敗：ffprobe', '幾球': '', '幾場': '', '投手卡接上幾張': '',
            '花多久': '0:00:00', '程式版本': version,
        })
        return 'failed'

    dur_str = fmt_hms(dur if dur is not None else info.get('duration'))
    if (w, h) != (TARGET_W, TARGET_H):
        status = f'跳過：解析度({w}x{h})'
        print(f'[跳過] {vid} 解析度為 {w}x{h}（不是 1920x1080），不跑')
        append_log(log_path, {
            '影片 ID': vid, '直播日期': live_date, '長度': dur_str,
            '狀態': status, '幾球': '', '幾場': '', '投手卡接上幾張': '',
            '花多久': '0:00:00', '程式版本': version,
        })
        done_map[vid] = status
        return 'skipped_res'

    rc, lines, wall = run_video_fn(video_path, kind=kind)
    parsed = parse_video_run_output(lines)
    if rc != 0:
        status = f'失敗：讀影片(rc={rc})'
    elif parsed['db_error']:
        status = '失敗：資料庫'
    else:
        status = '完成'

    append_log(log_path, {
        '影片 ID': vid,
        '直播日期': live_date,
        '長度': dur_str,
        '狀態': status,
        '幾球': parsed['pitches'],
        '幾場': parsed['games'],
        '投手卡接上幾張': parsed['cards'],
        '花多久': fmt_hms(wall),
        '程式版本': version,
    })

    if status == '完成':
        done_map[vid] = status
        if delete_video:
            try:
                os.remove(video_path)
                print(f'[清理] 已刪除影片檔：{video_path}')
            except OSError as e:
                print(f'[清理] 刪除影片檔失敗（不影響紀錄）：{e}')
        return 'done'
    return 'failed'


def build_parser():
    p = argparse.ArgumentParser(description='BBO 直播批次工具：下載 YouTube 1080p 直播並逐支跑讀影片')
    p.add_argument('source', nargs='?', default=None,
                   help='YouTube 播放清單網址、單支影片網址／ID，或 own_streams.csv 路徑（不給就用雲端的 影片素材\\own_streams.csv）')
    p.add_argument('--video-dir', default=None,
                   help='下載的影片放哪（預設 %%USERPROFILE%%\\Videos\\BBO）')
    p.add_argument('--log', default=None,
                   help='紀錄檔 batch_log.csv 路徑（預設 雲端 影片素材\\batch_log.csv）')
    p.add_argument('--kind', choices=('own', 'other'), default='own',
                   help='傳給 video_run.py 的 --kind（預設 own）')
    p.add_argument('--delete-video', action='store_true',
                   help='跑完且成功後刪除該支影片檔（.mp4），節省硬碟空間；預設保留')
    p.add_argument('--force', action='store_true',
                   help='忽略 batch_log.csv 的完成紀錄，強制重跑')
    p.add_argument('--dry-run', action='store_true',
                   help='只列出會跑哪些、跳過哪些，不下載也不跑')
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    version = paths.version()
    video_dir = os.path.abspath(args.video_dir or default_video_dir())
    log_path = os.path.abspath(args.log or default_log_path())
    yt_dlp_cmd = find_yt_dlp()
    ffprobe_cmd = find_ffprobe()

    print(f'BBO 直播批次工具 v{version}')
    print(f'  影片資料夾：{video_dir}')
    print(f'  批次紀錄檔：{log_path}')
    print(f'  資料庫位置：{paths.DB}（{"雲端" if paths.CLOUD else "本機"}）')
    if args.delete_video:
        print('  跑完刪片　：開啟（成功跑完後刪除 .mp4）')

    try:
        entries = resolve_entries(args.source, yt_dlp_cmd=yt_dlp_cmd)
    except Exception as e:
        print(f'[錯誤] {e}')
        return 2

    if not entries:
        print('[批次] 清單裡沒有影片')
        return 0

    done_map = load_done_map(log_path, version)
    print(f'[批次] 共 {len(entries)} 支影片（v{version} 已處理 {len(done_map)} 支）')

    counts = {'done': 0, 'skipped_done': 0, 'skipped_res': 0, 'skipped_live': 0, 'failed': 0, 'dry_run': 0}
    try:
        for i, entry in enumerate(entries, 1):
            print(f'\n=== ({i}/{len(entries)}) {entry["id"]} ===')
            res = process_one(
                entry,
                video_dir=video_dir,
                log_path=log_path,
                version=version,
                done_map=done_map,
                kind=args.kind,
                delete_video=args.delete_video,
                force=args.force,
                dry_run=args.dry_run,
                yt_dlp_cmd=yt_dlp_cmd,
                ffprobe_cmd=ffprobe_cmd,
            )
            counts[res] = counts.get(res, 0) + 1
    except KeyboardInterrupt:
        print('\n[批次] 收到中斷，前面已跑完的都已存進 batch_log.csv，下次再跑會自動接著做。')
        return 130

    print(
        f'\n[批次] 結束：完成 {counts["done"]}、跳過(已跑) {counts["skipped_done"]}、'
        f'跳過(解析度) {counts["skipped_res"]}、跳過(直播中) {counts["skipped_live"]}、失敗 {counts["failed"]}'
    )
    return 1 if counts['failed'] else 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main())
