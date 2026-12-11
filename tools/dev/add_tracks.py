# -*- coding: utf-8 -*-
"""讀過的直播：每一球藍圈從出現到進好球帶的整條路線（P5-0 量球移動的幅度；v2.0.42）。

    python tools/dev/add_tracks.py 場次資料夾 [場次資料夾…] [--video 影片檔] [--before 0.6] [--after 1.0]

- 直播畫面裡藍圈會跟著球跑：球進好球帶前約 0.3 秒就在好球帶上方出現、一路移動到落點（12/10 看直播畫面）。
  收集器的 tracks.jsonl 是藍圈進到好球帶附近（marker 區）才開始記，只剩最後 0.1～0.2 秒 → 量不到球怎麼跑。
- 這個工具跳到每一球藍圈出現（unix_time）前 --before 秒到後 --after 秒，影片每一格都看（30／60 格），
  在投手到本壘那一大塊（TRACK_ROI，1920 基準）找藍圈（bbo_core.find_rings），每一格記下所有找到的圈。
- 結果寫 `場次資料夾\\tracks_full.jsonl`：每一球一行 {"idx", "t0"（影片秒數）, "fps", "pts": [[距藍圈出現幾秒, [[x, y, 圈的大小], …]], …]}，
  座標都是 1920 基準（直播畫面有黑邊、倍率不同也換好了）。只記藍圈位置，沒有玩家 ID，可以整個傳給 Claude 分析。
- v2.0.43：算完每一球最後 0.25 秒往哪跑（mv_du、mv_dv、mv_vis）和出手判斷（rel_p、rel_left、rel_votes，只記錄）寫回 pitches.csv
  （原本的先備份成 pitches.pre_tracks.csv）、放進 SQLite（--no-store 不放）。已經有 tracks_full.jsonl 的場次加 --reuse：
  不讀影片，只用那個檔重算（幾秒）。一部 3 小時的直播（約 700 球）讀影片大概跟 add_boxes 差不多久。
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
import movement  # noqa: E402
from movement import TRACK_ROI  # noqa: E402,F401  （以前在這裡定義；收集器也用同一個）
BEFORE, AFTER = 0.6, 1.0     # 慢的球（蝴蝶球、曲球）藍圈出現後還會跑 0.5 秒以上，字卡約 0.8 秒出現


def _frames(cap, start, end, fps):
    """從 start 秒讀到 end 秒，回傳 (秒, 畫面)（跟 add_boxes 一樣）"""
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, start) * 1000)
    t = start
    while True:
        ok, fr = cap.read()
        if not ok:
            return
        t = (cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0) or (t + 1 / fps)
        if t < start - 0.5 / fps:
            continue
        yield t, fr
        if t >= end:
            return


def rings_in(frame):
    """這一格畫面（遊戲範圍）在 TRACK_ROI 裡的藍圈 → [[x, y, 大小], …]（1920 基準；影片每一格都看，不跳像素）"""
    return movement.rings_in(frame, 1)


def add_tracks(game_dir, video=None, before=BEFORE, after=AFTER, log=print):
    with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
        meta = json.load(f)
    v = meta.get('video') or {}
    video = video or v.get('path')
    if not video or not os.path.exists(video):
        raise FileNotFoundError(f'找不到影片：{video}（用 --video 指定）')
    epoch = float(v['epoch'])
    rect = v.get('rect')
    import csv
    with open(os.path.join(game_dir, 'pitches.csv'), encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise IOError(f'打不開影片：{video}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    def game(fr):
        if rect and len(rect) == 4 and list(rect[2:]) != [fr.shape[1], fr.shape[0]]:
            x1, y1, x2, y2 = rect
            return fr[y1:y2, x1:x2]
        return fr

    out_path = os.path.join(game_dir, 'tracks_full.jsonl')
    tmp = out_path + '.tmp'
    n_ok = n_pts = 0
    t_start = time.time()
    with open(tmp, 'w', encoding='utf-8') as fo:
        for i, r in enumerate(rows, 1):
            if not r.get('unix_time'):
                continue
            t0 = float(r['unix_time']) - epoch
            pts = []
            for t, fr in _frames(cap, t0 - before, t0 + after, fps):
                rs = rings_in(game(fr))
                if rs:
                    pts.append([round(t - t0, 3), rs])
            fo.write(json.dumps({'idx': int(r['idx']), 't0': round(t0, 3), 'fps': round(fps, 2), 'pts': pts}, ensure_ascii=False) + '\n')
            n_pts += len(pts)
            n_ok += len(pts) >= 5
            if i % 100 == 0:
                log(f'  {os.path.basename(game_dir)}：{i}/{len(rows)} 球（{time.time() - t_start:.0f} 秒）')
    cap.release()
    os.replace(tmp, out_path)
    log(f'{os.path.basename(game_dir)}：{len(rows)} 球，看到藍圈 5 格以上 {n_ok} 球，平均每球 {n_pts / max(1, len(rows)):.1f} 格；'
        f'寫到 {out_path}（{time.time() - t_start:.0f} 秒）')
    return len(rows), n_ok


def fill_rows(game_dir, log=print):
    """tracks_full.jsonl → 每一球的變化幅度＋出手判斷寫回 pitches.csv（備份 pitches.pre_tracks.csv）。回傳 (球數, 有變化幅度, 有出手判斷)"""
    src = os.path.join(game_dir, 'pitches.csv')
    with open(src, encoding='utf-8-sig') as f:
        rd = csv.DictReader(f)
        fields = list(rd.fieldnames or [])
        rows = list(rd)
    tracks = movement.load_full(game_dir)
    n_mv = n_rel = 0
    for r in rows:
        for c in movement.FIELDS:
            r[c] = ''
        try:
            d = tracks.get(int(r.get('idx')))
        except (TypeError, ValueError):
            d = None
        movement.fill(r, d)
        n_mv += r.get('mv_du', '') != ''
        n_rel += r.get('rel_p', '') != ''
    for c in movement.FIELDS:
        if c not in fields:
            fields.append(c)
    bak = os.path.join(game_dir, 'pitches.pre_tracks.csv')
    if not os.path.exists(bak):
        shutil.copy(src, bak)
    tmp = src + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, src)
    log(f'{os.path.basename(game_dir)}：{len(rows)} 球，算出最後怎麼跑 {n_mv} 球、出手判斷 {n_rel} 球（寫回 pitches.csv）')
    return len(rows), n_mv, n_rel


def main(argv=None):
    ap = argparse.ArgumentParser(description='讀過的直播：每一球藍圈從出現到進好球帶的整條路線（量球移動的幅度）')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--video', default=None)
    ap.add_argument('--before', type=float, default=BEFORE, help='藍圈出現前幾秒開始看（預設 0.6）')
    ap.add_argument('--after', type=float, default=AFTER, help='藍圈出現後看到幾秒（預設 1.0）')
    ap.add_argument('--reuse', action='store_true', help='已經有 tracks_full.jsonl 就不讀影片，只重算變化幅度和出手判斷')
    ap.add_argument('--no-store', action='store_true', help='不要放進 SQLite')
    a = ap.parse_args(argv)
    if a.video and len(a.games) > 1:
        ap.error('--video 只能配一個場次資料夾')
    for g in a.games:
        g = g.rstrip('\\/')
        if not (a.reuse and os.path.exists(os.path.join(g, 'tracks_full.jsonl'))):
            add_tracks(g, a.video, a.before, a.after)
        fill_rows(g)
        if not a.no_store:
            import store
            ids = store.import_game(g)
            print(f'  放進資料庫：{len(ids)} 場')
            try:      # 每晚重學用的資料也放一份到雲端（v2.0.49：排程在別台電腦也看得到）
                import trainset
                if trainset.export(g):
                    print('  每晚重學用的資料放雲端了')
            except Exception as e:
                print(f'  每晚重學用的資料沒放成：{e}')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
