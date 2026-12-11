# -*- coding: utf-8 -*-
"""讀過的直播補「你們這隊投球的集氣條」（v2.0.46）：每一球（你／隊友投的）◎ 出現前 6 秒到前 0.3 秒，
看投手頭上那條藍色的集氣條（engine/charge.py）→ 最長集到幾成（pit_charge）、最後看到的時間（pit_charge_t，約＝出手）。

    python tools/dev/add_charge.py 場次資料夾 [場次資料夾…] [--video 影片檔] [--step 2] [--no-store]

- 12/10 直播：放開鍵（出手）約在 ◎ 前 2～2.5 秒，條每 0.1 秒長約一成（整條約 1 秒集滿）。
- 寫回 pitches.csv（原本的先備份成 pitches.pre_charge.csv）、放進 SQLite（--no-store 不放）。只看那一小塊畫面，不存圖、沒有玩家 ID。
- 一部 3 小時的直播你們這隊投約 300 球，每球讀 6 秒影片，大約幾分鐘到十幾分鐘。
"""
import argparse
import csv
import json
import os
import shutil
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import charge  # noqa: E402
from add_tracks import _frames  # noqa: E402

BEFORE, GAP = 6.0, 0.3
FIELDS = ('pit_charge', 'pit_charge_t')


def add_charge(game_dir, video=None, step=2, log=print):
    with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
        meta = json.load(f)
    v = meta.get('video') or {}
    video = video or v.get('path')
    if not video or not os.path.exists(video):
        raise FileNotFoundError(f'找不到影片：{video}（用 --video 指定）')
    epoch = float(v['epoch'])
    rect = v.get('rect')
    ui = float(meta.get('ui_scale') or 1.0)
    src = os.path.join(game_dir, 'pitches.csv')
    with open(src, encoding='utf-8-sig') as f:
        rd = csv.DictReader(f)
        fields = list(rd.fieldnames or [])
        rows = list(rd)
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise IOError(f'打不開影片：{video}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    def game(fr):
        if rect and len(rect) == 4 and list(rect[2:]) != [fr.shape[1], fr.shape[0]]:
            x1, y1, x2, y2 = rect
            return fr[y1:y2, x1:x2]
        return fr

    n_try = n_ok = 0
    t_start = time.time()
    for r in rows:
        for c in FIELDS:
            r.setdefault(c, '')
        if r.get('pitcher_side') not in ('me', 'mate') or not r.get('unix_time'):
            continue
        n_try += 1
        t0 = float(r['unix_time']) - epoch
        seen = []
        for k, (t, fr) in enumerate(_frames(cap, t0 - BEFORE, t0 - GAP, fps)):
            if k % step:
                continue
            x = charge.read(game(fr), ui)
            if x is not None and x >= 0.08:
                seen.append((t - t0, x))
        if seen:
            r['pit_charge'] = f'{max(x for _, x in seen):.2f}'
            r['pit_charge_t'] = f'{seen[-1][0]:.2f}'
            n_ok += 1
        if n_try % 50 == 0:
            log(f'  {os.path.basename(game_dir)}：{n_try} 球（{time.time() - t_start:.0f} 秒）')
    cap.release()
    for c in FIELDS:
        if c not in fields:
            fields.append(c)
    bak = os.path.join(game_dir, 'pitches.pre_charge.csv')
    if not os.path.exists(bak):
        shutil.copy(src, bak)
    tmp = src + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, src)
    log(f'{os.path.basename(game_dir)}：你們這隊投的 {n_try} 球，看到集氣條 {n_ok} 球（{time.time() - t_start:.0f} 秒）')
    return n_try, n_ok


def main(argv=None):
    ap = argparse.ArgumentParser(description='讀過的直播補你們這隊投球的集氣條')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--video', default=None)
    ap.add_argument('--step', type=int, default=2, help='每幾格看一次（預設 2：60 格的影片每秒看 30 次）')
    ap.add_argument('--no-store', action='store_true', help='不要放進 SQLite')
    a = ap.parse_args(argv)
    if a.video and len(a.games) > 1:
        ap.error('--video 只能配一個場次資料夾')
    for g in a.games:
        g = g.rstrip('\\/')
        add_charge(g, a.video, a.step)
        if not a.no_store:
            import store
            ids = store.import_game(g)
            print(f'  放進資料庫：{len(ids)} 場')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
