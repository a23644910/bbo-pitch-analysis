# -*- coding: utf-8 -*-
"""以前的場次補上壘包（v2.0.77）：讀場次資料夾裡存下來的整張畫面（count\\cNNNN_full.jpg，球數變的那一刻），不用重看影片。

    python tools/dev/add_bases.py 場次資料夾 [場次資料夾…] [--no-store]     （可以用 *：data\\captures\\bbo_*）

- 每張 count 整張畫面（時間在 events.csv 的 count）讀左上角菱形小地圖（bases.read：紫色圓圈＝壘上有人）。
- 每一球（◎ 的時間 t）：上一球 ◎ 後 0.8 秒到這一球 ◎ 前 0.4 秒之間、最後一張讀得到的＝這一球投之前壘上的人；
  那段沒有（同一個球數連投好幾球）就往前找到 30 秒內最後一張讀得到的。存下來的畫面都是遊戲原本的大小（ui_scale 1）。
- 寫回 pitches.csv 的 bases（原本的先備份成 pitches.pre_bases.csv，已經有就不再備份）；已經有 bases 的球不改。
- 讀影片的場次（meta.json 有 video）：再放進 SQLite（store.import_game）、重新接編號；
  比賽當下的場次：資料庫的 all_pitches.csv 裡這場的球也寫（整個檔寫到暫存檔再換掉，寫之前先檢查／修一次）。
- 雲端小包（2.0.74 起每場 24 張）也能讀：只是張數少，很多球會是空的。
- v2.0.79 起不用自己跑：打完自動學會順便補（engine/backfill.py，一次最多 3 分鐘）。
"""
import argparse
import csv
import glob
import json
import os
import shutil
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import bases  # noqa: E402

AFTER_PREV, BEFORE, LOOK_BACK = 0.8, 0.4, 30.0


def _imread(p):
    try:
        return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)   # Windows 中文路徑也讀得到
    except (OSError, ValueError):
        return None


def count_reads(game_dir):
    """→ [(時間, 壘包 or None)]，照時間排"""
    ev = os.path.join(game_dir, 'events.csv')
    if not os.path.exists(ev):
        return []
    with open(ev, encoding='utf-8-sig') as f:
        times = {int(r['idx']): float(r['unix_time']) for r in csv.DictReader(f) if r.get('type') == 'count'}
    out = []
    for p in sorted(glob.glob(os.path.join(game_dir, 'count', 'c*_full.jpg'))):
        try:
            i = int(os.path.basename(p)[1:5])
        except ValueError:
            continue
        if i in times:
            out.append((times[i], bases.read(_imread(p), 1.0)))
    return sorted(out)


def assign(rows, reads):
    """每一球填 bases（已經有的不改）→ 填了幾球"""
    pts = sorted((float(r['unix_time']), r) for r in rows if r.get('unix_time') not in (None, ''))
    n, prev = 0, None
    for t, r in pts:
        if not r.get(bases.FIELD):
            lo = (prev + AFTER_PREV) if prev is not None else t - LOOK_BACK
            v = next((b for tt, b in reversed(reads) if max(lo, t - LOOK_BACK) <= tt <= t - BEFORE and b is not None), None)
            if v is None:
                v = next((b for tt, b in reversed(reads) if t - LOOK_BACK <= tt <= t - BEFORE and b is not None), None)
            if v is not None:
                r[bases.FIELD] = v
                n += 1
        prev = t
    return n


def add_bases(game_dir, log=print):
    """回傳這場的球（寫好 bases）；沒有 pitches.csv 回傳 None"""
    src = os.path.join(game_dir, 'pitches.csv')
    if not os.path.exists(src):
        log('  沒有 pitches.csv（這次沒有記到球），跳過')
        return None
    with open(src, encoding='utf-8-sig') as f:
        rd = csv.DictReader(f)
        head = list(rd.fieldnames or [])
        rows = list(rd)
    reads = count_reads(game_dir)
    ok = sum(1 for _, b in reads if b is not None)
    n = assign(rows, reads)
    if n:
        bak = os.path.join(game_dir, 'pitches.pre_bases.csv')
        if not os.path.exists(bak):
            shutil.copy2(src, bak)
        if bases.FIELD not in head:
            head.append(bases.FIELD)
        import pitcherdb
        if not pitcherdb.write_csv_atomic(src, head, rows):     # 整個寫好才換掉：打完自動補的時候中途關機也不會剩半個檔
            raise OSError('pitches.csv 寫完讀回來筆數不對')
    has = [r.get(bases.FIELD) for r in rows if r.get(bases.FIELD)]
    log(f"  整張畫面 {len(reads)} 張、讀得到 {ok} 張；{len(rows)} 球寫了 {n} 球（有壘包的 {len(has)} 球，"
        f"壘上有人 {sum(1 for v in has if v != '0')} 球）")
    return rows


def update_all_pitches(db_folder, game_id, rows, log=print):
    """比賽當下的場次：all_pitches.csv 裡這場（含分出來的 _1、_2…）的球照 idx 寫 bases"""
    import pitcherdb
    path = os.path.join(db_folder, 'all_pitches.csv')
    if not os.path.exists(path):
        return 0
    pitcherdb.repair_all_pitches(db_folder)
    head, allr, _ = pitcherdb.read_all_pitches(path)
    by = {str(r.get('idx')): r.get(bases.FIELD) for r in rows if r.get(bases.FIELD)}
    n = 0
    for r in allr:
        g = r.get('game') or ''
        v = by.get(str(r.get('idx'))) if (g == game_id or g.startswith(game_id + '_')) else None
        if v and r.get(bases.FIELD) != v:
            r[bases.FIELD] = v
            n += 1
    if n:
        if bases.FIELD not in head:
            head.append(bases.FIELD)
        pitcherdb.write_csv_atomic(path, head, allr)
    log(f'  all_pitches.csv 寫了 {n} 球')
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description='以前的場次補上壘包（讀存下來的整張畫面）')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--no-store', action='store_true', help='不要寫進資料庫（SQLite／all_pitches.csv）')
    a = ap.parse_args(argv)
    games = []
    for g in a.games:      # 自己展開 *（Windows cmd 不展開），例如 data\captures\bbo_*
        games += [d for d in sorted(glob.glob(g)) if os.path.isdir(d)] if any(c in g for c in '*?[') else [g]
    for g in games:
        g = g.rstrip('\\/')
        print(g)
        rows = add_bases(g)
        if a.no_store or rows is None:
            continue
        try:
            with open(os.path.join(g, 'meta.json'), encoding='utf-8') as f:
                meta = json.load(f)
        except (OSError, ValueError):
            meta = {}
        if meta.get('video'):
            import store
            ids = store.import_game(g)
            (c, nc), (u, nu), m = store.link(store.video_db_folder(g))
            print(f'  放進資料庫：{len(ids)} 場；投手卡接上 {c}/{nc}、玩家接上 {u}/{nu}、重複的投手卡合併 {m}')
        else:
            import paths
            update_all_pitches(paths.DB, os.path.basename(g), rows)
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
