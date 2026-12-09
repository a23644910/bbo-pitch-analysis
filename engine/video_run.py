# -*- coding: utf-8 -*-
"""讀影片（P1-1、P1-3、P1-4）：錄影檔跑跟即時一樣的逐球紀錄，產出一樣的場次資料夾（pitches.csv、report.html、問題報告）。

用法：
  python engine/video_run.py 影片.mp4 [--kind own|other] [--start 1:49:30] [--end 1:52:00]
         [--epoch "2026-11-30 20:00"] [--out 資料夾] [--db 資料夾] [--ui-scale 1.0 --rect x1,y1,x2,y2]

- --kind own：自己的直播存檔；other（預設）：別人的實況影片（source=video_other，預設不算進手機 HUD 統計）。
- 資料預設放 data\\video\\：captures\\bbo_日期_時間\\（日期時間＝影片裡那一刻）、db_own\\ 或 db_other\\。
  不寫進平常比賽用的資料庫（data\\db 或雲端）——影片的玩家、投手卡先分開記，之後 SQLite（P1-2）再決定怎麼合併。
- 影片時間當時鐘：平常每秒看 10 格、球在飛每秒看 30 格，跟即時一樣；跑多快只看電腦解碼和處理速度。
- 一部影片裡打好幾場會自動分場（GameSplitter），一樣寫在同一個資料夾（pitches_1.csv…）。
"""
import argparse
import os
import sys
import time
import types

import paths
import bbo_collector as bc
from video_source import VideoSource, fmt_time, parse_time

VIDEO_DIR = os.path.join(paths.DATA, 'video')


def main(argv=None):
    p = argparse.ArgumentParser(description='BBO 讀影片（逐球紀錄）')
    p.add_argument('video', help='影片檔（mp4／mkv／webm…）')
    p.add_argument('--kind', choices=('own', 'other'), default='other', help='own＝自己的直播；other＝別人的影片（預設）')
    p.add_argument('--start', default=None, help='從影片第幾秒開始（例：1:49:30）')
    p.add_argument('--end', default=None, help='看到第幾秒（預設看到最後）')
    p.add_argument('--epoch', default=None, help='影片第 0 秒的時間（例："2026-11-30 20:00"）；預設看 .info.json、檔名、檔案時間')
    p.add_argument('--out', default=None, help='場次資料夾放哪（預設 data\\video\\captures）')
    p.add_argument('--db', default=None, help='投手卡／玩家資料庫資料夾（預設 data\\video\\db_<kind>）')
    p.add_argument('--ui-scale', type=float, default=None, help='手動指定 UI 倍率（記分板框寬 ÷ 331），不自動校正')
    p.add_argument('--rect', default=None, help='手動指定遊戲在影片裡的範圍 x1,y1,x2,y2（配 --ui-scale）')
    p.add_argument('--fps', type=float, default=10, help='平常每秒看幾格（預設 10，跟即時一樣）')
    p.add_argument('--lite', action='store_true', help='只記錄、不存除錯用的圖（影片隨時可以重看）')
    p.add_argument('--max-mb', type=float, default=2000, help='存圖容量上限 MB')
    p.add_argument('--zip', action='store_true', help='做完打包成 zip')
    args = p.parse_args(argv)

    if not os.path.exists(args.video):
        print(f'找不到影片：{args.video}')
        return 2
    rect = tuple(int(v) for v in args.rect.split(',')) if args.rect else None
    if rect and args.ui_scale is None:
        print('--rect 要配 --ui-scale 一起用')
        return 2
    print(f'BBO 讀影片 v{bc.VERSION}：{args.video}（{args.kind}）')
    t0 = time.time()
    try:
        src = VideoSource(args.video, start=args.start, end=args.end, epoch=args.epoch, kind=args.kind,
                          ui_scale=args.ui_scale, rect=rect)
    except (OSError, RuntimeError, ValueError) as e:
        print(f'[影片] {e}')
        return 1
    print(f'[影片] {src.size[0]}x{src.size[1]} {src.fps:g} fps，長 {fmt_time(src.duration)}，'
          f'讀 {fmt_time(src.start)}～{fmt_time(src.end)}；時間從 {src.stamp}（{src.epoch_src}）')
    out = args.out or os.path.join(VIDEO_DIR, 'captures')
    db = args.db or os.path.join(VIDEO_DIR, f'db_{args.kind}')
    os.makedirs(out, exist_ok=True)
    os.makedirs(db, exist_ok=True)
    run_args = types.SimpleNamespace(
        fps=args.fps, max_mb=args.max_mb, minutes=0, min_gap=0.8, periodic=30, lite=args.lite, out=out,
        db=db, no_zip=not args.zip, no_open=True, port=0, no_hud=True, no_dxcam=True, restart=False)
    try:
        out_dir = bc.run(run_args, src, None)
    finally:
        src.close()
    try:   # 放進 SQLite（P1-2）＋影片的投手卡、玩家接到平常比賽的編號
        import store
        ids = store.import_game(out_dir)
        (c, nc), (u, nu), m = store.link(db)
        print(f'[影片] 資料庫：{len(ids)} 場放進 {store.store_path()}；投手卡接上 {c}/{nc} 張、玩家接上 {u}/{nu} 位'
              f'（影片裡重複的投手卡合併 {m} 張）')
    except Exception as e:
        print(f'[影片] 放進資料庫失敗：{e}')
    wall = time.time() - t0
    span = src.end - src.start
    print(f'[影片] 完成：{out_dir}')
    print(f'[影片] 影片 {fmt_time(span)} 花 {fmt_time(wall)}（{span / max(wall, 1e-6):.1f} 倍速），'
          f'解碼 {src.decoded} 格、看了 {src.used} 格')
    return 0


if __name__ == '__main__':
    sys.exit(main())
