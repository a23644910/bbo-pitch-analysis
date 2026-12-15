# -*- coding: utf-8 -*-
"""以前的場次補上投手左右投（v2.0.38，P4-7）＋打者卡（v2.0.40，P4-4）：讀場次資料夾裡存下來的 TAB 畫面，不用重看影片。

    python tools/dev/add_throws.py 場次資料夾 [場次資料夾…] [--no-store]     （可以用 *：data\\captures\\bbo_*）

- 每張 TAB 畫面（tab\\tabNNNN.png／jpg，時間在 events.csv）讀 Pitcher 卡的「右投／左投」（tabcards.hand）；
  那時候的投手卡＝TAB 之後 60 秒內的第一球（沒有就之前 30 秒內最後一球）的 pitcher_id。
- 同一張卡讀到的多數決（tabcards.vote），這張卡的每一球寫 throws（R／L）。
- 打者卡（tabcards.batter：五項等級看顏色、卡的天氣）：只算打擊畫面（看得到好球帶白框）的 TAB，寫進 TAB 之後 60 秒內第一球
  那個打席的每一球（bat_power、bat_hit、bat_speed、bat_arm、bat_def、bat_wx；tabcards.fill_batters）。
- 投手卡的球種表（v2.0.52，tabcards.pitch_menu）：一樣算給那時候的投手卡，多數決寫 pit_menu；
  比賽當下的場次（png）先照這張卡投過的球種自動補樣板（tabcards.auto_label，直播的 jpg 太糊不補）。
- 沒有 pitches.csv（開了沒打就關）的場次跳過。
- 寫回 pitches.csv（原本的先備份成 pitches.pre_throws.csv，已經有就不再備份）。
- 讀影片的場次（meta.json 有 video）：再放進 SQLite（store.import_game）、重新接編號；
  比賽當下的場次：資料庫的 all_pitches.csv 裡這場的球也寫（整個檔寫到暫存檔再換掉，寫之前先檢查／修一次）。
"""
import argparse
import csv
import glob
import json
import os
import shutil
import sys
from collections import Counter, defaultdict

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import tabcards  # noqa: E402
import batbox  # noqa: E402

NEXT_SEC, PREV_SEC = 60.0, 30.0


def _imread(p):
    try:
        return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)   # Windows 中文路徑也讀得到
    except (OSError, ValueError):
        return None


def tab_frames(game_dir):
    """場次資料夾的 TAB 畫面 → [(第幾張, 時間, 圖檔路徑)]（events.csv 有記、圖檔還在的）"""
    ev = os.path.join(game_dir, 'events.csv')
    if not os.path.exists(ev):
        return []
    with open(ev, encoding='utf-8-sig') as f:
        tabs = [(int(r['idx']), float(r['unix_time'])) for r in csv.DictReader(f) if r.get('type') == 'tab']   # 第一欄叫 type（收集器寫的）
    out = []
    for i, t in tabs:
        fs = glob.glob(os.path.join(game_dir, 'tab', f'tab{i:04d}.*'))
        if fs:
            out.append((i, t, fs[0]))
    return out


def card_at(pts, t):
    """TAB 那時候的投手卡：之後 NEXT_SEC 秒內第一球的 pitcher_id，沒有就之前 PREV_SEC 秒內最後一球的。
    前後兩球都有、卻是不同張卡（換局、換投手的時候按 TAB）→ 不知道 TAB 是哪一張，回 ''（v2.0.60：12/13 桌機球種表混到別張卡）"""
    nxt = [p for u, p in pts if t <= u <= t + NEXT_SEC and p]
    prv = [p for u, p in pts if t - PREV_SEC <= u < t and p]
    if nxt and prv and nxt[0] != prv[-1]:
        return ''
    return nxt[0] if nxt else (prv[-1] if prv else '')


def tab_votes(game_dir, rows, log=print, bat=None, pit=None, menu=None, reads=None):
    """場次資料夾的 TAB 畫面 → {投手卡: Counter(R／L)}；bat 給一個 list 就順便放打者卡 [(時間, bat_fields)]；
    pit 給一個 dict 就順便放投手卡的（體力, 控球, 天氣）{投手卡: Counter}（v2.0.44）；
    menu 給一個 dict 就順便放球種表 {投手卡: Counter(字串)}、reads 給一個 dict 放每次讀到的（自動補樣板用，只放 png 的）（v2.0.52）"""
    pts = sorted((float(r['unix_time']), r.get('pitcher_id') or '') for r in rows if r.get('unix_time'))
    votes = defaultdict(Counter)
    n_read = n_img = 0
    for i, t, fp in tab_frames(game_dir):
        img = _imread(fp)
        if img is None:
            continue
        n_img += 1
        lossy = fp.lower().endswith(('.jpg', '.jpeg'))   # 直播存 jpg：藍色天氣圖示不認、球種表不自動補樣板
        hd = tabcards.hand(img, 'pitcher', 1.0)     # 存下來的 TAB 畫面已經縮回遊戲原尺寸
        if bat is not None:
            b = tabcards.batter(img, 1.0, lossy=lossy)
            if b and batbox.zone_frame(img)[1] is not None:     # 打擊畫面才算（打出去後鏡頭在外野不知道是哪個打席）
                bat.append((t, tabcards.bat_fields(b)))
        if not hd:
            continue
        card = card_at(pts, t)
        if card:
            votes[card][hd] += 1
            n_read += 1
            if pit is not None:
                p = tabcards.pitcher(img, 1.0, lossy=lossy)
                if p and any(p.values()):
                    pit.setdefault(card, Counter())[tabcards.pit_key(p)] += 1
            if menu is not None:
                m = tabcards.pitch_menu(img, 1.0, lossy=lossy, detail=True)
                if m and tabcards.menu_ready(m):      # 顏色還沒出來（卡片淡入中）的不算（v2.0.54）
                    menu.setdefault(card, Counter())[tabcards.menu_str(m)] += 1
                    if reads is not None and not lossy:
                        reads.setdefault(card, []).append(tabcards.slim(m))
    log(f'  TAB 畫面 {n_img} 張，讀到左右投 {n_read} 張、{len(votes)} 張投手卡' + (f'；打者卡 {len(bat)} 張' if bat is not None else ''))
    return votes


def add_throws(game_dir, log=print):
    """回傳 (投手卡 {卡: R/L}, 這場的球)；沒有 pitches.csv 回傳 ({}, None)"""
    src = os.path.join(game_dir, 'pitches.csv')
    if not os.path.exists(src):
        log('  沒有 pitches.csv（這次沒有記到球），跳過')
        return {}, None
    with open(src, encoding='utf-8-sig') as f:
        rd = csv.DictReader(f)
        head = list(rd.fieldnames or [])
        rows = list(rd)
    bat, pit, menu, reads = [], {}, {}, {}
    votes = tab_votes(game_dir, rows, log, bat, pit, menu, reads)
    hands = {k: tabcards.vote(v) for k, v in votes.items()}
    n = tabcards.fill_throws(rows, votes)
    nb = tabcards.fill_batters(rows, bat) if bat else 0
    npc = tabcards.fill_pitchers(rows, pit) if pit else 0
    learned = tabcards.auto_label(reads, rows, os.path.basename(game_dir.rstrip('\\/'))) if reads else []
    if learned:
        menu.update(tabcards.rematch(reads))
    nm = tabcards.fill_menus(rows, menu) if menu else 0
    if n or nb or npc or nm:
        bak = os.path.join(game_dir, 'pitches.pre_throws.csv')
        if not os.path.exists(bak):
            shutil.copy2(src, bak)
        head += [k for k in ('throws',) + tabcards.BAT_FIELDS + tabcards.PIT_FIELDS + (tabcards.MENU_FIELD,) if k not in head]
        with open(src, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=head, extrasaction='ignore')
            w.writeheader()
            w.writerows(rows)
    log(f"  右投 {sum(1 for v in hands.values() if v == 'R')} 張、左投 {sum(1 for v in hands.values() if v == 'L')} 張、"
        f"分不出來 {sum(1 for v in hands.values() if not v)} 張；寫了 {n} 球；打者卡寫了 {nb} 球；投手卡的天氣、等級寫了 {npc} 球")
    if menu:
        k, s = tabcards.menu_known(menu)
        log(f"  球種表：{len(menu)} 張卡、認得 {k}/{s} 格、寫了 {nm} 球" +
            (('；自動補樣板 ' + '、'.join(f'{c} 第 {i + 1} 格＝{x}' for c, i, x in learned)) if learned else ''))
    return {k: v for k, v in hands.items() if v}, rows


def update_all_pitches(db_folder, game_id, rows, log=print):
    """比賽當下的場次：all_pitches.csv 裡這場（含分出來的 _1、_2…）的球照 idx 寫 throws 和打者卡"""
    import pitcherdb
    path = os.path.join(db_folder, 'all_pitches.csv')
    if not os.path.exists(path):
        return 0
    pitcherdb.repair_all_pitches(db_folder)
    head, allr, _ = pitcherdb.read_all_pitches(path)
    keys = ('throws',) + tabcards.BAT_FIELDS + tabcards.PIT_FIELDS + (tabcards.MENU_FIELD,)
    by = {str(r.get('idx')): {k: r[k] for k in keys if r.get(k)} for r in rows}
    n = 0
    for r in allr:
        g = r.get('game') or ''
        new = by.get(str(r.get('idx'))) if (g == game_id or g.startswith(game_id + '_')) else None
        if new and any(r.get(k) != v for k, v in new.items()):
            r.update(new)
            n += 1
    if n:
        head += [k for k in keys if k not in head]
        pitcherdb.write_csv_atomic(path, head, allr)
    log(f'  all_pitches.csv 寫了 {n} 球')
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description='以前的場次補上投手左右投和打者卡（讀存下來的 TAB 畫面）')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--no-store', action='store_true', help='不要寫進資料庫（SQLite／all_pitches.csv）')
    a = ap.parse_args(argv)
    games = []
    for g in a.games:      # v2.0.67：自己展開 *（Windows cmd 不展開），例如 data\captures\bbo_*
        games += [d for d in sorted(glob.glob(g)) if os.path.isdir(d)] if any(c in g for c in '*?[') else [g]
    for g in games:
        g = g.rstrip('\\/')
        print(g)
        _, rows = add_throws(g)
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
