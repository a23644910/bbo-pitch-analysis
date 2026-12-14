# -*- coding: utf-8 -*-
"""從讀過的直播切出「一球前後」的畫面（P3-1 揮棒偵測、P3-2 打擊框的研究資料）。

    python tools/dev/extract_frames.py 場次資料夾 [場次資料夾…] [--video 影片檔] [--n-contact 30] [--n-strike 30]
           [--n-ball 10] [--from -0.3] [--to 1.2] [--step 0.1] [--scale 0.75] [--out 輸出資料夾] [--zip-mb 9] [--side opp]
           [--idx 2,59] [--trigger x]

- 場次資料夾＝讀影片的結果（data\\video\\captures\\bbo_…），要有 meta.json（影片在哪、影片第 0 秒的時間）和 pitches.csv。
  影片不在 meta.json 記的位置就用 --video 指定（只給一個場次資料夾時）。
- 每一球從「藍圈出現」（pitches.csv 的 unix_time）前 0.3 秒到後 1.2 秒，每 0.1 秒一張。
  被打出去的（CONTACT：看打擊框）、好球（STRIKE：看有沒有揮棒）、壞球（BALL：對照）各挑幾球，平均分散在整部直播。
  --side opp／me／mate：只挑對手投（你這隊打擊）／你投／隊友投的球。
  --idx：另外加這幾球（pitches.csv 的 idx）；--trigger x：另外加看到 ⊗ 才補開的那幾球（v2.0.66，看火焰特效、漏掉的壞球）。
- 只切畫面中間（好球帶、打者、打擊框那塊，1920 基準 x 480～1440、y 380～1080），**不含記分板、隊伍欄、右下名字條**
  （沒有其他玩家的 ID），再縮小（預設 0.75 倍）存 jpg。
- 輸出：<輸出資料夾>\\<場次>\\*.jpg、index.csv（每張圖是哪一球、幾秒）；再打包成每包 --zip-mb 以內的
  frames_<場次>_partNN.zip（雲端的 Claude 一次只能下載 10 MB 以內）。
"""
import argparse
import csv
import json
import os
import sys
import zipfile

import cv2

CROP = (480, 380, 1440, 1080)    # 1920×1080 基準（3D 畫面照比例縮放）


def pick(rows, result, n, side=None):
    """這種結果的球平均挑 n 個（整部直播前後都有）；side：只挑這一方投的（pitcher_side）"""
    rs = [r for r in rows if r.get('result') == result and r.get('unix_time') and (not side or r.get('pitcher_side') == side)]
    if n <= 0 or not rs:
        return []
    if len(rs) <= n:
        return rs
    step = len(rs) / n
    return [rs[int(i * step)] for i in range(n)]


def extract(game_dir, video=None, n=(30, 30, 10), t_from=-0.3, t_to=1.2, step=0.1, scale=0.75, out=None, log=print, side=None,
            idx=None, trigger=None):
    with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
        meta = json.load(f)
    v = meta.get('video') or {}
    video = video or v.get('path')
    if not video or not os.path.exists(video):
        raise FileNotFoundError(f'找不到影片：{video}（用 --video 指定）')
    epoch = float(v['epoch'])
    rect = v.get('rect') or None
    with open(os.path.join(game_dir, 'pitches.csv'), encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    sel = pick(rows, 'CONTACT', n[0], side) + pick(rows, 'STRIKE', n[1], side) + pick(rows, 'BALL', n[2], side)
    want = {str(i) for i in (idx or [])}
    sel += [r for r in rows if r.get('unix_time') and r not in sel and
            (str(r.get('idx')) in want or (trigger and r.get('trigger') == trigger))]
    sel.sort(key=lambda r: float(r['unix_time']))
    name = os.path.basename(os.path.normpath(game_dir))
    out_dir = os.path.join(out or os.path.join(game_dir, 'frames'), name)
    os.makedirs(out_dir, exist_ok=True)
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise IOError(f'打不開影片：{video}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    offs = []
    k = 0
    while t_from + k * step <= t_to + 1e-6:
        offs.append(round(t_from + k * step, 3))
        k += 1
    index = []
    for i, r in enumerate(sel, 1):
        t0 = float(r['unix_time']) - epoch
        start = max(0.0, t0 + offs[0])
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        want = list(offs)
        t = start
        while want:
            ok, fr = cap.read()
            if not ok:
                break
            t = (cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0) or (t + 1 / fps)
            if t + 0.5 / fps < t0 + want[0]:
                continue
            off = want.pop(0)
            if rect and len(rect) == 4:
                x1, y1, x2, y2 = rect
                fr = fr[y1:y2, x1:x2]
            h, w = fr.shape[:2]
            sx, sy = w / 1920.0, h / 1080.0
            c = fr[int(CROP[1] * sy):int(CROP[3] * sy), int(CROP[0] * sx):int(CROP[2] * sx)]
            c = cv2.resize(c, None, fx=scale / sx, fy=scale / sy, interpolation=cv2.INTER_AREA)
            fn = f"p{int(r['idx']):04d}_{'m' if off < 0 else 'p'}{abs(off):.1f}.jpg"
            # cv2.imwrite 在 Windows 寫中文路徑（例如 I:\\我的雲端硬碟\\…）會無聲失敗 → 先編碼再寫檔
            ok, buf = cv2.imencode('.jpg', c, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                continue
            buf.tofile(os.path.join(out_dir, fn))
            index.append({'file': fn, 'game': name, 'idx': r['idx'], 'result': r['result'], 'pitch': r.get('pitch', ''),
                          'balls': r.get('balls', ''), 'strikes': r.get('strikes', ''),
                          'pitcher_side': r.get('pitcher_side', ''), 'batter_hand': r.get('batter_hand', ''),
                          'trigger': r.get('trigger', ''), 'off': off, 'video_t': round(t, 3)})
        if i % 10 == 0:
            log(f'  {name}：{i}/{len(sel)} 球')
    cap.release()
    with open(os.path.join(out_dir, 'index.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(index[0]) if index else ['file'])
        w.writeheader()
        w.writerows(index)
    log(f'{name}：{len(sel)} 球、{len(index)} 張 → {out_dir}')
    return out_dir, len(sel), len(index)


def zip_parts(folder, prefix, limit_mb=9.0):
    """資料夾裡的檔案分成每包 limit_mb 以內的 zip（各自能解壓）。回傳 zip 檔清單"""
    files = sorted(os.listdir(folder))
    files = ['index.csv'] + [f for f in files if f != 'index.csv']   # 每包都放 index.csv
    limit = limit_mb * 1024 * 1024 * 0.97
    parts, cur, size = [], [], 0
    for f in files[1:]:
        s = os.path.getsize(os.path.join(folder, f))
        if cur and size + s > limit:
            parts.append(cur)
            cur, size = [], 0
        cur.append(f)
        size += s
    if cur:
        parts.append(cur)
    out = []
    for k, fs in enumerate(parts, 1):
        p = os.path.join(os.path.dirname(folder), f'{prefix}_part{k:02d}.zip')
        with zipfile.ZipFile(p, 'w', zipfile.ZIP_STORED) as z:     # jpg 已經壓過，不用再壓
            for f in ['index.csv'] + fs:
                z.write(os.path.join(folder, f), f)
        out.append(p)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='從讀過的直播切出一球前後的畫面（揮棒、打擊框研究用）')
    ap.add_argument('games', nargs='+', help='場次資料夾（data\\video\\captures\\bbo_…）')
    ap.add_argument('--video', default=None, help='影片檔（只給一個場次時；預設用 meta.json 記的）')
    ap.add_argument('--n-contact', type=int, default=30)
    ap.add_argument('--n-strike', type=int, default=30)
    ap.add_argument('--n-ball', type=int, default=10)
    ap.add_argument('--from', dest='t_from', type=float, default=-0.3)
    ap.add_argument('--to', dest='t_to', type=float, default=1.2)
    ap.add_argument('--step', type=float, default=0.1)
    ap.add_argument('--scale', type=float, default=0.75)
    ap.add_argument('--out', default=None, help='輸出資料夾（預設放在場次資料夾的 frames\\）')
    ap.add_argument('--zip-mb', type=float, default=9.0, help='每包 zip 最大幾 MB（0＝不打包）')
    ap.add_argument('--side', choices=('opp', 'me', 'mate'), default=None, help='只挑這一方投的球（opp＝你這隊打擊）')
    ap.add_argument('--idx', default='', help='另外加這幾球（idx，逗號分開）')
    ap.add_argument('--trigger', default=None, help='另外加 trigger 是這個的球（x＝看到 ⊗ 才補開的）')
    a = ap.parse_args(argv)
    if a.video and len(a.games) > 1:
        ap.error('--video 只能配一個場次資料夾')
    for g in a.games:
        d, n, m = extract(g, a.video, (a.n_contact, a.n_strike, a.n_ball), a.t_from, a.t_to, a.step, a.scale, a.out, side=a.side,
                          idx=[i for i in a.idx.split(',') if i.strip()], trigger=a.trigger)
        if a.zip_mb > 0 and m:
            zs = zip_parts(d, f'frames_{os.path.basename(d)}', a.zip_mb)
            if zs:
                print(f'  打包 {len(zs)} 個 zip：{os.path.dirname(zs[0])}')
            else:
                print('  沒有圖可以打包（圖沒寫出來？）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
