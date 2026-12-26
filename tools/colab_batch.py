# -*- coding: utf-8 -*-
"""在 Google Colab 上讀直播（P1-11）。平常不用打指令：打開 colab/read_streams.ipynb →「全部執行」。

為什麼：一部 3 小時的直播在桌機要讀 45～55 分鐘。丟到 Colab 跑，電腦可以拿來打球。
- 讀影片只用 CPU（OpenCV），不會用到 GPU；一部大約吃滿一個核心 → 有幾個核心就同時讀幾部。
- 使用者的雲端硬碟只讀：影片清單、測試片段、學到的樣板。結果另外放 影片素材\\colab\\，**不寫進資料庫**（BBO_DATA 指到暫存資料夾）。
- 一部一個 BBO_DATA：同時讀好幾部才不會搶同一個投手卡資料庫。
- 時區一定要是台灣（TZ）：場次編號用影片裡的時間取，Colab 是 UTC，不設的話同一部直播會變成另一場，以後放進資料庫會算兩次。

用法：
  python tools/colab_batch.py --drive "/content/drive/MyDrive/BBO投球分析"         試跑：測試片段對答案＋最短的一部
  python tools/colab_batch.py --drive … --all [--jobs 2] [--force]                全部讀一次（同一版讀過的跳過，斷線了再跑會接著做）

結果（影片素材\\colab\\）：
  結果_月日_時分.html／.json    這一次跑得怎樣（Claude 從雲端硬碟看 json）
  <影片 ID>_<版本>\\             part01.zip…（場次的 csv／json／字卡＋投手卡資料庫，之後要放進資料庫就用這包）、完成.json
"""
import argparse
import collections
import concurrent.futures
import csv
import difflib
import glob
import hashlib
import html
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile

os.environ['TZ'] = 'CST-8'          # POSIX 寫法的 UTC+8（不用裝時區資料）
if hasattr(time, 'tzset'):
    time.tzset()
WORK = os.path.abspath(os.environ.get('BBO_COLAB_WORK') or '/content/bbo_work')
os.environ['BBO_DATA'] = os.path.join(WORK, 'data')      # 要在 import paths 之前：這支程式碰不到真的資料庫

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import cloudpack  # noqa: E402
import paths  # noqa: E402
import video_batch as vb  # noqa: E402

OUT = 'colab'               # 影片素材\colab：只寫這裡
WHOLE = '整部'              # 影片素材\整部：YouTube 擋住時，把電腦裡的影片檔放這裡
PART_MB = 9.0               # 一包最多幾 MB（Claude 從雲端硬碟讀得到的大小）
EVERY = 60                  # 幾秒印一次進度

# 測試片段（影片素材\clips\clipA.mp4.part01～07，11/30 直播 2 分半）：答案是 2.0.88 讀的，看圖對過球種、球速
CLIP = 'clipA.mp4'
CLIP_SHA = '7420ab51badd9b7cd184c708ac409fd0bed15498dbfd6ca894ea444719cd2353'
CLIP_EPOCH = '2026-11-30 22:32'
CLIP_ANSWER = [
    ('STRIKE', 'V-二縫', '158.4'), ('BALL', 'BG伸卡球', '158.4'), ('STRIKE', '強化chag', '157.0'), ('BALL', 'BG伸卡球', '160.1'),
    ('STRIKE', 'BG伸卡球', '163.8'), ('STRIKE', '強化chag', '157.0'), ('BALL', '威力曲', '147.6'), ('STRIKE', 'BG伸卡球', '163.8'),
    ('STRIKE', 'BG伸卡球', '162.1'), ('STRIKE', '強化s-curv', '145.9'), ('STRIKE', '強化s-curv', '145.0'),
    ('STRIKE', '強化s-curv', '144.8'), ('STRIKE', '強化s-curv', '144.9'), ('CONTACT', '', '')]
CLIP_OK = 13                # 14 球裡一樣的有這麼多就算過（以後讀法改了可能差一球）
NEAR = 0.05                 # 整部的球數跟桌機差 5% 以內算一樣（版本不同本來就會差幾球）

# yt-dlp 的錯誤 → (代號, 給使用者看的話)
WHY = [
    (r'not a bot|HTTP Error 429|HTTP Error 403|rate-limited', 'blocked', 'YouTube 擋住 Colab（它常擋雲端的機器）'),
    (r'Private video|video is private', 'private', '這部是「私人」影片，要登入才看得到'),
    (r'live event will begin|is currently live|Premieres in', 'live', '還沒播完'),
    (r'Video unavailable|has been removed|account .*terminated', 'gone', 'YouTube 說這部看不到'),
    (r'Requested format is not available', 'format', 'YouTube 沒有給 1080p 的檔'),
]


def say(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------
# 要讀哪些
# ---------------------------------------------------------------
def seconds(s):
    """'34:30'、'3:42:14' → 秒；看不懂 → None"""
    try:
        v = 0.0
        for p in str(s or '').strip().split(':'):
            v = v * 60 + float(p)
        return v
    except ValueError:
        return None


def _rows(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def streams(media):
    """own_streams.csv＋batch_log.csv（電腦讀過的）→ [{id, url, date, sec, old}]，短的在前面。old＝電腦最後一次讀的數字"""
    src = os.path.join(media, 'own_streams.csv')
    out = {}
    if os.path.isfile(src):
        for e in vb.load_csv_entries(src):
            out[e['id']] = {'id': e['id'], 'url': e['url'], 'date': e['date'], 'sec': None, 'old': None}
        for r in _rows(src):
            vid = vb.extract_video_id(r.get('影片ID') or '') or vb.extract_video_id(r.get('網址') or '')
            if vid in out:
                out[vid]['sec'] = seconds(r.get('長度'))
    for r in _rows(os.path.join(media, 'batch_log.csv')):
        vid = vb.extract_video_id(r.get('影片 ID') or '')
        if not vid or r.get('狀態') != '完成':
            continue
        e = out.setdefault(vid, {'id': vid, 'url': f'https://www.youtube.com/watch?v={vid}', 'date': '', 'sec': None, 'old': None})
        e['date'] = r.get('直播日期') or e['date']
        e['sec'] = seconds(r.get('長度')) or e['sec']
        e['old'] = {'pitches': int(r.get('幾球') or 0), 'games': int(r.get('幾場') or 0),
                    'took': r.get('花多久') or '', 'version': r.get('程式版本') or ''}
    return sorted(out.values(), key=lambda e: (e['sec'] or 1e9, e['id']))


def day(e):
    return (e.get('date') or '')[5:].replace('-', '/') or '?'


def label(e):
    return f"{day(e)} 那部（{vb.fmt_hms(e.get('sec')) or '不知道多長'}）"


# ---------------------------------------------------------------
# 拿影片：先看雲端硬碟的 整部\，沒有才去 YouTube 抓
# ---------------------------------------------------------------
def _copy(src, dst):
    shutil.copyfile(src, dst + '.part')
    os.replace(dst + '.part', dst)


def from_drive(vid, media, vdir):
    src = vb.find_existing_video(os.path.join(media, WHOLE), vid)
    if not src:
        return None
    os.makedirs(vdir, exist_ok=True)
    dst = os.path.join(vdir, os.path.basename(src))
    _copy(src, dst)          # 直接從雲端硬碟一格一格讀很慢
    info = os.path.join(media, WHOLE, f'{vid}.info.json')
    if os.path.isfile(info):
        _copy(info, os.path.join(vdir, f'{vid}.info.json'))
    return dst


def why(text):
    """yt-dlp 的錯誤訊息 → (代號, 白話)"""
    for pat, code, msg in WHY:
        if re.search(pat, text or '', re.I):
            return code, msg
    return 'failed', '下載失敗'


def from_youtube(e, vdir):
    """→ (影片路徑, None) 或 (None, (代號, 白話, yt-dlp 最後幾行))"""
    os.makedirs(vdir, exist_ok=True)
    cmd = [sys.executable, '-m', 'yt_dlp', '-f', vb.YTDLP_FORMAT, '--write-info-json', '--no-playlist', '--no-progress',
           '-o', os.path.join(vdir, '%(id)s.%(ext)s'), e['url']]
    env = dict(os.environ, PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ.get('PATH', ''))   # 同一個環境裡的 deno
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)
    p = vb.find_existing_video(vdir, e['id'])
    if r.returncode == 0 and p:
        return p, None
    tail = '\n'.join(((r.stderr or '') + '\n' + (r.stdout or '')).strip().splitlines()[-12:])
    return None, (*why(tail), tail)


def video_size(path):
    import cv2
    cap = cv2.VideoCapture(path)
    try:
        return int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        cap.release()


# ---------------------------------------------------------------
# 讀
# ---------------------------------------------------------------
def read_video(path, data, epoch=None, tell=None):
    """跑 engine/video_run.py，紀錄放 data（這部自己的 BBO_DATA）→ {rc, wall, dir, pitches, games, speed, error, tail}"""
    cmd = [sys.executable, os.path.join(ROOT, 'engine', 'video_run.py'), path, '--kind', 'own']
    if epoch:
        cmd += ['--epoch', epoch]
    env = dict(os.environ, BBO_DATA=data, BBO_NO_GEMINI='1', PYTHONUTF8='1', PYTHONUNBUFFERED='1')
    t0, lines, speed = time.time(), [], 0.0
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', env=env)
    for line in p.stdout:
        lines.append(line.rstrip())
        m = re.search(r'影片 ([\d:]+)／([\d:]+)（([\d.]+) 倍速', line)
        if m and tell:
            tell((seconds(m.group(1)) or 0) / max(seconds(m.group(2)) or 1, 1), float(m.group(3)))
        m = re.search(r'\[影片\] 影片 [\d:]+ 花 [\d:]+（([\d.]+) 倍速', line)
        if m:
            speed = float(m.group(1))
    rc = p.wait()
    got = vb.parse_video_run_output(lines)
    return {'rc': rc, 'wall': round(time.time() - t0, 1), 'dir': got['out_dir'], 'pitches': int(got['pitches'] or 0),
            'games': int(got['games'] or 0), 'speed': speed, 'error': got['db_error'], 'tail': lines[-15:]}


def pitches_of(game_dir):
    return _rows(os.path.join(game_dir, 'pitches.csv'))


def checks_of(game_dir):
    """這一場的自我檢查（issues.json）→ [[名稱, 讀到的比例]]；沒有的項目不列"""
    try:
        with open(os.path.join(game_dir, 'issues.json'), encoding='utf-8') as f:
            return [[c['name'], c['rate']] for c in json.load(f)['self_check'] if c.get('rate') is not None]
    except (OSError, ValueError, KeyError):
        return []


def same_as_answer(rows):
    """測試片段讀出來的 vs 答案 → 照順序一樣的有幾球（中間漏一球，後面的還是算）"""
    got = [(r.get('result') or '', r.get('pitch') or '', r.get('speed') or '') for r in rows]
    return sum(b.size for b in difflib.SequenceMatcher(None, CLIP_ANSWER, got, autojunk=False).get_matching_blocks())


def check_clip(media):
    """測試片段：這台 Colab 讀出來的跟答案一樣嗎 → {state: ok｜diff｜missing｜failed, …}"""
    parts = sorted(glob.glob(os.path.join(media, 'clips', CLIP + '.part*')))
    if not parts:
        return {'state': 'missing', 'msg': '雲端硬碟裡沒有測試片段'}
    os.makedirs(WORK, exist_ok=True)
    path, h = os.path.join(WORK, CLIP), hashlib.sha256()
    with open(path, 'wb') as out:
        for p in parts:
            with open(p, 'rb') as f:
                b = f.read()
            h.update(b)
            out.write(b)
    if h.hexdigest() != CLIP_SHA:
        return {'state': 'missing', 'msg': f'測試片段不完整（{len(parts)} 份）'}
    data = os.path.join(WORK, 'clip')
    shutil.rmtree(data, ignore_errors=True)
    r = read_video(path, data, epoch=CLIP_EPOCH)
    if r['rc'] or not r['dir']:
        return {'state': 'failed', 'msg': '測試片段沒讀成', 'tail': r['tail']}
    same = same_as_answer(pitches_of(r['dir']))
    return {'state': 'ok' if same >= CLIP_OK else 'diff', 'same': same, 'total': len(CLIP_ANSWER), 'got': r['pitches'], 'wall': r['wall'],
            'speed': r['speed']}


# ---------------------------------------------------------------
# 結果放回雲端硬碟（只寫 影片素材\colab）
# ---------------------------------------------------------------
def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def pack(game_dir, data, dst):
    """場次裡分析用得到的檔（跟 cloudpack 一樣的選法）＋這部的投手卡資料庫 → dst\\part01.zip…；→ 幾包"""
    name = os.path.basename(game_dir)
    items = [(os.path.join(name, rel), p, n) for rel, p, n in cloudpack.files_of(game_dir)]
    db = os.path.join(data, 'video', 'db_own')
    for folder, _, files in os.walk(db):
        for f in sorted(files):
            p = os.path.join(folder, f)
            items.append((os.path.join('db_own', os.path.relpath(p, db)), p, os.path.getsize(p)))
    limit, parts, size = PART_MB * 1048576 * 0.95, [[]], 0
    for it in items:
        if parts[-1] and size + it[2] > limit:
            parts.append([])
            size = 0
        parts[-1].append(it)
        size += it[2]
    os.makedirs(dst, exist_ok=True)
    for k, part in enumerate(parts, 1):
        tmp = os.path.join(data, 'pack.zip')
        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for rel, p, _ in part:
                z.write(p, rel)
        _copy(tmp, os.path.join(dst, f'part{k:02d}.zip'))
        os.remove(tmp)
    return len(parts)


def done_path(media, e, version):
    return os.path.join(media, OUT, f"{e['id']}_{version}", '完成.json')


def bring_learned(drive):
    """學到的樣板（learned\\*.npz）複製一份，讀法才跟電腦上一樣；→ 幾個檔"""
    dst = os.path.join(WORK, 'learned')
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    files = glob.glob(os.path.join(drive, 'learned', '*.npz'))
    for p in files:
        shutil.copyfile(p, os.path.join(dst, os.path.basename(p)))
    return len(files)


# ---------------------------------------------------------------
# 一部、好幾部
# ---------------------------------------------------------------
class Progress:
    """同時讀好幾部：每 EVERY 秒印一行"""
    def __init__(self):
        self.now, self.lock = collections.OrderedDict(), threading.Lock()

    def set(self, name, text):
        with self.lock:
            if text is None:
                self.now.pop(name, None)
            else:
                self.now[name] = text

    def line(self):
        with self.lock:
            return '　｜　'.join(f'{k} {v}' for k, v in self.now.items())


def bar(p, n=20):
    k = int(round(max(0.0, min(1.0, p)) * n))
    return '█' * k + '░' * (n - k)


def one(e, media, version, prog, gate):
    """一部：拿影片 → 讀 → 放回雲端 → {id, date, sec, old, state, msg, …}。gate＝(下載一次一部的鎖, 被擋住了就不再試的旗子)"""
    lock, blocked = gate
    name, r = f"{day(e)} {vb.fmt_hms(e.get('sec'))}", dict(e, state='failed', msg='')
    base = os.path.join(WORK, e['id'])
    data, vdir = os.path.join(base, 'data'), os.path.join(base, 'video')
    shutil.rmtree(base, ignore_errors=True)
    try:
        prog.set(name, '抓影片')
        with lock:
            t0 = time.time()
            path, r['from'] = from_drive(e['id'], media, vdir), 'drive'
            if not path:
                r['from'] = 'youtube'
                if blocked.is_set():
                    r.update(state='blocked', msg='YouTube 擋住了，這部沒有再試')
                    return r
                path, err = from_youtube(e, vdir)
                if err:
                    r['state'], r['msg'], r['tail'] = err[0], err[1], err[2].splitlines()
                    if err[0] == 'blocked':
                        blocked.set()
                    return r
            r['fetch'] = round(time.time() - t0, 1)
        w, h = video_size(path)
        if (w, h) != (vb.TARGET_W, vb.TARGET_H):
            r.update(state='format', msg=f'解析度是 {w}x{h}，不是 1920x1080')
            return r
        r['has_info'] = os.path.isfile(os.path.join(vdir, f"{e['id']}.info.json"))      # 沒有的話場次時間是猜的，不能放進資料庫
        shutil.copytree(os.path.join(WORK, 'learned'), os.path.join(data, 'learned'), dirs_exist_ok=True)
        prog.set(name, bar(0))
        got = read_video(path, data, tell=lambda p, x: prog.set(name, f'{bar(p)} {p * 100:.0f}%（{x:g} 倍速）'))
        r['wall'] = got['wall']
        if got['rc'] or got['error'] or not got['dir']:
            r.update(msg='讀到一半出錯', tail=got['tail'])
            return r
        r.update(state='done', pitches=got['pitches'], games=got['games'], game=os.path.basename(got['dir']),
                 speed=got['speed'], checks=checks_of(got['dir']))
        done = done_path(media, e, version)
        r['parts'] = pack(got['dir'], data, os.path.dirname(done))
        write_atomic(done, json.dumps(dict(r, version=version), ensure_ascii=False, indent=1))      # 最後才寫：看到它＝整包放好了
        return r
    except Exception as ex:
        r.update(state='failed', msg=f'出錯：{ex}', tail=traceback.format_exc().splitlines()[-12:])
        return r
    finally:
        prog.set(name, None)
        shutil.rmtree(base, ignore_errors=True)


def run_many(todo, media, version, jobs):
    prog, gate = Progress(), (threading.Lock(), threading.Event())
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        futs = [ex.submit(one, e, media, version, prog, gate) for e in todo]
        left, t = set(futs), time.time()
        while left:
            fin, left = concurrent.futures.wait(left, timeout=5, return_when=concurrent.futures.FIRST_COMPLETED)
            for f in fin:
                r = f.result()
                say(f"[{time.strftime('%H:%M')}] {label(r)}：" + (f"讀完，{r['pitches']} 球、{r['games']} 場，花 {vb.fmt_hms(r['wall'])}"
                                                                 if r['state'] == 'done' else r['msg']))
            if left and time.time() - t >= EVERY:
                t = time.time()
                say(f"[{time.strftime('%H:%M')}] {prog.line()}")
        return [f.result() for f in futs]


# ---------------------------------------------------------------
# 結果
# ---------------------------------------------------------------
def machine():
    import cv2
    import numpy
    try:
        ram = round(os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 1e9, 1)
    except (AttributeError, ValueError, OSError):
        ram = None
    return {'cpu': os.cpu_count() or 1, 'ram_gb': ram, 'disk_gb': round(shutil.disk_usage(WORK).free / 1e9),
            'python': platform.python_version(), 'opencv': cv2.__version__, 'numpy': numpy.__version__}


def off(r):
    """整部的球數跟電腦上次讀的差幾 %（沒得比 → None）"""
    old = (r.get('old') or {}).get('pitches')
    return None if not old or r['state'] != 'done' else (r['pitches'] - old) / old


def verdict(res):
    """→ (good｜warn｜bad, 一句話, 接下來做什麼)"""
    clip, rs = res.get('clip') or {}, res.get('streams') or []
    tell = '回去跟 Claude 說「Colab 跑好了」。'
    if res.get('error'):
        return 'bad', '程式出錯，沒跑完', '回去跟 Claude 說「Colab 出錯了」，它看得到原因。'
    if clip.get('state') in ('diff', 'failed'):
        return 'bad', 'Colab 讀出來的跟答案不一樣，先不要用', tell
    if any(r['state'] == 'blocked' for r in rs):
        return 'warn', '讀得動，但是 YouTube 不讓 Colab 抓影片', tell + '（要改成先把影片檔放到雲端硬碟）'
    bad = [r for r in rs if r['state'] != 'done']
    if bad:
        return 'warn', f'有 {len(bad)} 部沒讀成：{bad[0]["msg"]}', tell
    if not rs and res.get('skipped'):
        return 'good', '這一版全部讀過了，沒有要讀的', tell
    far = [r for r in rs if abs(off(r) or 0) > NEAR]
    if far:
        return 'warn', f'讀完了，但是有 {len(far)} 部球數跟電腦上次讀的差比較多', tell
    return 'good', '可以用 Colab 讀直播', tell


def page(res):
    """結果頁（筆記本裡直接顯示、雲端硬碟也放一份）：深色、淺色都看得清楚，不指定字的顏色"""
    kind, title, nxt = verdict(res)
    mark = {'good': ('✅', '#1a7f37'), 'warn': ('⚠️', '#b26a00'), 'bad': ('❌', '#c62828')}[kind]
    e, rows = html.escape, []

    def row(ok, head, text, extra=''):
        rows.append(f'<tr><td style="padding:8px 10px;vertical-align:top">{ok}</td><td style="padding:8px 10px;text-align:left">'
                    f'<b>{e(head)}</b><br>{text}{extra}</td></tr>')

    def meter(name, p):
        return (f'<div style="display:flex;gap:8px;align-items:center;margin:3px 0"><span style="width:11em">{e(name)}</span>'
                f'<span style="flex:0 0 160px;height:10px;background:#8884;border-radius:5px"><span style="display:block;height:10px;'
                f'width:{p * 100:.0f}%;background:#2a78d6;border-radius:5px"></span></span><span>{p * 100:.1f}%</span></div>')

    c, m = res.get('clip') or {}, res.get('machine') or {}
    if c.get('state') in ('ok', 'diff'):
        row('✅' if c['state'] == 'ok' else '❌', '測試片段對答案', f"{c['same']}／{c['total']} 球跟答案一樣",
            meter('一樣的', c['same'] / c['total']))
    elif c:
        row('➖' if c['state'] == 'missing' else '❌', '測試片段對答案', e(c.get('msg', '')))
    for r in res.get('streams') or []:
        if r['state'] == 'done':
            old = r.get('old')
            text = f"{r['pitches']} 球、{r['games']} 場，花 {vb.fmt_hms(r['wall'])}（{r['speed']:g} 倍速）"
            if old:
                text += f"<br>電腦上次（{e(old['version'])}）：{old['pitches']} 球、{old['games']} 場，花 {e(old['took'])}"
            row('✅' if abs(off(r) or 0) <= NEAR else '⚠️', label(r), text, ''.join(meter(n, p) for n, p in r['checks']))
        else:
            row('⚠️', label(r), e(r['msg']))
    if res.get('skipped'):
        row('➖', '這一版讀過、跳過的', f"{res['skipped']} 部")
    if res.get('error'):
        row('❌', '出錯', f'<pre style="white-space:pre-wrap">{e(res["error"][-1500:])}</pre>')
    foot = f"程式 {e(res['version'])}｜{e(res['at'])}" + (f"｜這台 Colab：{m['cpu']} 個核心、{m['ram_gb']} GB 記憶體" if m else '')
    return (f'<div style="font-family:sans-serif;max-width:640px;border:2px solid {mark[1]};border-radius:10px;padding:14px">'
            f'<div style="font-size:20px;font-weight:bold">{mark[0]} {e(title)}</div><div style="margin:6px 0 10px">{e(nxt)}</div>'
            f'<table style="border-collapse:collapse;width:100%">{"".join(rows)}</table>'
            f'<div style="opacity:.7;font-size:12px;margin-top:8px">{foot}</div></div>')


def publish(res, media):
    name = os.path.join(media, OUT, '結果_' + time.strftime('%m%d_%H%M'))
    res['verdict'] = list(verdict(res))
    text = page(res)
    write_atomic(os.path.join(WORK, 'result.html'), text)
    write_atomic(name + '.html', '<!doctype html><meta charset="utf-8">' + text)
    write_atomic(name + '.json', json.dumps(res, ensure_ascii=False, indent=1))
    return name


def main(argv=None):
    p = argparse.ArgumentParser(description='在 Google Colab 上讀直播')
    p.add_argument('--drive', required=True, help='雲端硬碟的 BBO投球分析 資料夾')
    p.add_argument('--all', action='store_true', help='全部讀一次（預設只試跑最短的一部）')
    p.add_argument('--jobs', type=int, default=0, help='同時讀幾部（預設＝幾個核心就幾部）')
    p.add_argument('--force', action='store_true', help='這一版讀過的也重讀')
    args = p.parse_args(argv)
    media = os.path.join(args.drive, '影片素材')
    todo = streams(media)
    if not todo:
        say('[停] 雲端硬碟裡找不到「BBO投球分析／影片素材／own_streams.csv」。')
        say('     剛剛允許的是不是別的 Google 帳號？要用放 BBO投球分析 的那一個。')
        return 2
    os.makedirs(WORK, exist_ok=True)
    res = {'version': paths.version(), 'at': time.strftime('%Y-%m-%d %H:%M'), 'mode': 'all' if args.all else 'trial'}
    try:
        res['machine'] = m = machine()
        say(f"BBO Colab 讀直播 {res['version']}｜{m['cpu']} 個核心、{m['ram_gb']} GB 記憶體、OpenCV {m['opencv']}")
        say('① 先讀一段知道答案的片段（約 1～3 分鐘）…')
        res['clip'] = c = check_clip(media)
        say(f"   {c['same']}／{c['total']} 球跟答案一樣" if 'same' in c else '   ' + c['msg'])
        if args.all and c['state'] in ('diff', 'failed'):
            say('[停] 測試片段讀出來跟答案不一樣，先不跑全部。')
        else:
            bring_learned(args.drive)
            if args.all:
                n = len(todo)
                todo = todo if args.force else [e for e in todo if not os.path.isfile(done_path(media, e, res['version']))]
                res['skipped'] = n - len(todo)
                todo.sort(key=lambda e: -(e['sec'] or 0))       # 長的先開始，最後才不會只剩一部在跑
            else:
                todo = todo[:1]
            jobs = max(1, min(args.jobs or m['cpu'], len(todo) or 1))
            say('② 讀整部：' + ('、'.join(label(e) for e in todo) or '沒有要讀的') + (f'（一次 {jobs} 部）' if jobs > 1 else ''))
            res['jobs'], res['streams'] = jobs, run_many(todo, media, res['version'], jobs)
    except Exception:
        res['error'] = traceback.format_exc()
        say(res['error'])
    name = publish(res, media)
    say(f'③ {res["verdict"][1]}。{res["verdict"][2]}')
    say(f'   結果放在雲端硬碟：BBO投球分析／影片素材／{OUT}／{os.path.basename(name)}')
    return 1 if res['verdict'][0] == 'bad' else 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
