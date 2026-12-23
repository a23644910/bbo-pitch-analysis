# -*- coding: utf-8 -*-
"""
用存下來的截圖重新整理一場比賽（讀取規則更新後，舊資料也能修正）。
用法：python engine\\reprocess.py bbo_xxx（或整個資料夾路徑）[db 資料夾，預設 data\\db]
      也可以把 data\\captures 裡那一場的資料夾拖到「3_重新整理一場.bat」上
會備份原本的 pitches.csv（pitches.orig.csv），重寫 pitches.csv、report.html，
並把這場從資料庫裡換成新的紀錄，重做資料庫報告。
"""
import bisect
import csv
import os
import shutil
import sys

import cv2

from sbreader import read_scoreboard
from cardreader import find_header, read_name, read_speed, set_new_names_path
from pitcherdb import (PitcherDB, PitcherTracker, split_games, cpu_players, is_cpu_game, read_all_pitches,
                      repair_all_pitches, write_csv_atomic)
from sbnames import NameTracker
from teams import TeamTracker, pitching_row, batting_row, fill_multi
from stance import batter_hand
from report import make_report, cell_uv
from dbreport import make_db_report
import outcome
import watch


def imread(p):
    import numpy as np
    if not os.path.exists(p):
        return None
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)


def reprocess(game_dir, db_folder):
    game_id = os.path.basename(os.path.normpath(game_dir))
    src = os.path.join(game_dir, 'pitches.csv')
    orig = os.path.join(game_dir, 'pitches.orig.csv')
    if not os.path.exists(orig):
        shutil.copy(src, orig)
    with open(orig, encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
        fields = list(rows[0].keys()) if rows else []
    for k in ('pitcher_id', 'pitcher_src', 'pitcher_player', 'batter_player', 'batter_hand', 'mode', 'pitcher_slot', 'batter_slot'):
        if k not in fields:
            fields.append(k)
    # v0.6.2 以後收集器即時記的「誰投、誰打、哪張卡」比重新整理準（即時每 0.5～1 秒看一次面板，
    # 重新整理只有燈號變化那幾張畫面）→ 有值就保留，只補空白
    trust_live = False
    soft = False      # Windows 放大過的畫面（桌機視窗模式）：存下來的字卡是糊的 → 球種用模糊比對
    lossy = False     # 影片（壓縮過）：球種用亮度抓字、記分板讀不到的欄位用模糊那套補
    try:
        import json
        with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
            meta = json.load(f)
        ver = tuple(int(x) for x in str(meta.get('version', '0')).split('.')[:3])
        trust_live = ver >= (0, 6, 2)
        soft = bool(meta.get('ui_fix'))
        lossy = bool(meta.get('video'))
    except (OSError, ValueError):
        pass
    with open(os.path.join(game_dir, 'events.csv'), encoding='utf-8-sig') as f:
        events = [(float(r['unix_time']), int(r['idx'])) for r in csv.DictReader(f) if r['type'] == 'count']

    # 記分板與面板，照時間順序跑一遍
    db = PitcherDB(db_folder)
    if lossy:
        db.set_lossy(True)
    set_new_names_path(os.path.join(db_folder, "new_pitch_names.npz"))
    tr = PitcherTracker(db, every=0)
    nt = NameTracker(PitcherDB(os.path.join(db_folder, 'players1v1'), prefix='S'), every=0)
    tt = TeamTracker(PitcherDB(os.path.join(db_folder, 'players'), prefix='U'), every=0)
    timeline = []  # (時間, 記分板狀態, 目前投手, 1v1 雙方 ID, 2v2 左右面板)
    sb_last = None
    sb_t = None
    me_rows = {}
    for t, i in events:
        sb = imread(os.path.join(game_dir, 'count', f'c{i:04d}_sb.png'))
        if sb is not None:
            s = read_scoreboard(sb, lossy=lossy)
            if s.get('visible'):
                sb_last, sb_t = s, t
                if tt.mode != 'multi':
                    nt.update(t, sb, s)
                if s.get('me_row'):
                    me_rows[s['me_row']] = me_rows.get(s['me_row'], 0) + 1
        full = imread(os.path.join(game_dir, 'count', f'c{i:04d}_full.jpg'))
        panels = tt.update(t, full) if full is not None else None
        panels = panels if panels is not None and tt.last_t == t else None
        pl = imread(os.path.join(game_dir, 'count', f'c{i:04d}_players.png'))
        half = (sb_last.get('inning'), sb_last.get('half')) if sb_last else None
        cur = tr.update(t, pl, half) if pl is not None else tr.current
        timeline.append((t, sb_last, cur, dict(nt.pid), panels, sb_t))
    me_row = max(me_rows, key=me_rows.get) if me_rows else None
    times = [x[0] for x in timeline]

    hand_cache = {}

    def hand_at(i):
        if i not in hand_cache:
            fr = imread(os.path.join(game_dir, 'count', f'c{i:04d}_full.jpg'))
            hand_cache[i] = batter_hand(fr)[0] if fr is not None else None
        return hand_cache[i]

    ev_t = [e[0] for e in events]
    watch_idx = {r.get('idx') for r in rows if r.get('pitcher_side') == watch.SIDE}
    out = []
    for r in rows:
        t = float(r['unix_time'])
        # 左右打：這球之後 4 秒內的燈號畫面（打者還在打擊區），沒有就用之前 8 秒內的
        if not r.get('batter_hand'):
            k = bisect.bisect_right(ev_t, t)
            got = None
            for j in range(k, len(events)):
                if events[j][0] > t + 4.0:
                    break
                got = hand_at(events[j][1])
                if got:
                    break
            j = k - 1
            while got is None and j >= 0 and events[j][0] >= t - 8.0:
                got = hand_at(events[j][1])
                j -= 1
            if got:
                r['batter_hand'] = got
        # 投球前最後一次記分板（新的讀法）：即時紀錄是空的才補；局數跟前一球不一樣、新讀到的跟前一球一樣才改
        # （燈號畫面可能比投球早很久，換半局附近會是舊的，所以不全部換掉）
        k0 = bisect.bisect_right(times, t) - 1
        sbk = timeline[k0][1] if k0 >= 0 and timeline[k0][5] is not None and t - timeline[k0][5] <= 15.0 else None
        if sbk:
            for a in ('half', 'score_away', 'score_home', 'inning'):
                if str(r.get(a, '')) == '' and sbk.get(a) is not None:
                    r[a] = sbk[a]
            if out and sbk.get('inning') is not None and str(r.get('inning')) != str(out[-1].get('inning')) \
                    and str(sbk['inning']) == str(out[-1].get('inning')):
                r['inning'] = sbk['inning']
        live_multi = trust_live and r.get('mode') == 'multi' and r.get('pitcher_slot')
        if not r.get('me_row') and me_row:
            r['me_row'] = me_row
        if r.get('batting') and r.get('me_row') and not live_multi:
            r['pitcher_side'] = 'opp' if r['batting'] == r['me_row'] else 'me'
        # 投手：先看這球之前 6 秒內認到的投手，沒有再看之後 3 秒內
        pid = ''
        if not (trust_live and r.get('pitcher_id')):
            j = bisect.bisect_right(times, t) - 1
            while j >= 0 and times[j] >= t - 6.0:
                if timeline[j][2]:
                    pid = timeline[j][2]
                    break
                j -= 1
            if not pid:
                for j in range(bisect.bisect_right(times, t), len(timeline)):
                    if times[j] > t + 3.0:
                        break
                    if timeline[j][2]:
                        pid = timeline[j][2]
                        break
        if pid:
            r['pitcher_id'], r['pitcher_src'] = pid, 'reprocess'
        # 2v2／3v3：這球之前 8 秒內（沒有就之後 4 秒內）的左右面板 → 誰投、誰打、你是哪隊
        # （之後的面板可能已經換下一個打者、或失分後換了投手）
        team = None
        k2 = bisect.bisect_right(times, t)
        j = k2 - 1
        while team is None and j >= 0 and timeline[j][0] >= t - 8.0:
            team = timeline[j][4]
            j -= 1
        if team is None:
            for j in range(k2, len(timeline)):
                if timeline[j][0] > t + 4.0:
                    break
                if timeline[j][4]:
                    team = timeline[j][4]
                    break
        if live_multi:
            pass   # 即時紀錄有，保留
        elif team is not None and r.get('batting') in ('away', 'home'):
            bat = r['batting']
            r['mode'] = 'multi'
            if team.get('me_side'):
                r['me_row'] = team['me_side']
            pr = pitching_row(team, bat)
            br = batting_row(team, bat)
            r['pitcher_slot'] = pr[1]['slot'] if pr else ''
            r['pitcher_player'] = tt.slot_pid.get(pr[1]['slot'], '') if pr else ''
            r['batter_slot'] = br[1]['slot'] if br else ''
            r['batter_player'] = tt.slot_pid.get(br[1]['slot'], '') if br else ''
            if team.get('me_side'):
                if bat == team['me_side']:
                    r['pitcher_side'] = 'opp'
                elif pr:
                    r['pitcher_side'] = 'me' if pr[1]['is_me'] else 'mate'
                else:
                    r['pitcher_side'] = 'me'
        elif tt.mode == 'multi':
            r['mode'] = 'multi'
            for k in ('pitcher_player', 'batter_player'):
                if not str(r.get(k, '')).startswith('U'):
                    r[k] = ''   # 記分板上的 Away/Home Team（S 編號）不是玩家
        # 1v1：這球之前最後一次認到的雙方 ID
        k = bisect.bisect_right(times, t) - 1
        if r.get('mode') != 'multi' and k >= 0 and r.get('batting') in ('away', 'home'):
            names = timeline[k][3]
            bat = r['batting']
            r['pitcher_player'] = names.get('home' if bat == 'away' else 'away') or ''
            r['batter_player'] = names.get(bat) or ''
        # 字卡重讀
        card = imread(os.path.join(game_dir, 'pitches', f"p{int(r['idx']):04d}_card.png"))
        if card is not None and r.get('result') in ('STRIKE', 'BALL'):
            g = cv2.cvtColor(card, cv2.COLOR_BGR2GRAY)
            h = find_header(g)
            if h:
                _, _, x, y, w = h
                cx = x + w // 2
                nm, ns = read_name(card[y + 34:y + 56, max(0, cx - 62):cx + 62], soft=soft, lossy=lossy)
                # 放大過的場次（soft）：球速用即時讀的，不重讀。存下來的字卡縮回原尺寸後很糊，
                # 開頭的「1」常讀不到（12/5 桌機兩場 18 球變成 43.5、55.4 這種）；即時是在放大的解析度讀，準
                # 即時沒讀到的（空白）用比較不怕糊的讀法補（v2.0.83）
                crop_ = card[y + 55:y + 78, max(0, cx - 62):cx + 62]
                sp = None if soft and r.get('speed') else read_speed(crop_, lossy=lossy or soft)
                if nm:
                    r['pitch'], r['name_score'] = nm, ns
                if sp:
                    r['speed'] = sp
        c = cell_uv(r)
        if c:
            r['cell'] = c
        out.append(r)

    for r in out:      # 觀戰的球（v2.0.81）：兩隊都不是你們，重新整理也不能改成對手／你投的
        if r.get('idx') in watch_idx:
            r['pitcher_side'], r['me_row'] = watch.SIDE, ''
    fill_multi(out)   # 2v2：沒看到面板的那幾球，用同一張卡、同一隊補上
    outcome.fill_1v1(out)   # 1v1：你是哪一邊讀不到的球（v2.0.64）
    with open(src, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(out)

    # 資料庫：拿掉這場舊的，換新的
    allp = os.path.join(db_folder, 'all_pitches.csv')
    keep, head = [], ['game']
    if os.path.exists(allp):
        try:
            repair_all_pitches(db_folder)
        except Exception as e:
            print(f'all_pitches.csv 檢查失敗：{e}')
        head, rd, _ = read_all_pitches(allp)
        head = head or ['game']
        keep = [x for x in rd if x.get('game') != game_id and not str(x.get('game', '')).startswith(game_id + '_')]
    head += [k for k in fields if k not in head]      # 欄位取聯集，舊場次的欄位不會被丟掉
    cpus = cpu_players(db_folder)
    allrows = list(keep)
    for gid, rs in split_games(out, game_id):
        if is_cpu_game(rs, cpus):
            print(f'{gid}：對手是電腦，不放進資料庫')
            continue
        if watch.is_watch(rs):         # 觀戰（v2.0.81）：放 SQLite，不進 all_pitches.csv（讀影片的在最後 import_game 一起放）
            if not lossy:
                import store
                store.import_watch(gid, rs, db_folder, game_dir)
            continue
        allrows += [dict(x, game=gid) for x in rs]
    write_csv_atomic(allp, head, allrows)      # 雲端硬碟上整個檔一次換掉（pitcherdb.append_game 的說明）
    # 每張卡的場次、球數用整個資料庫重算（不會重複加）
    from collections import Counter
    n_by = Counter(x['pitcher_id'] for x in allrows if x.get('pitcher_id'))
    for pid in db.meta:
        games = []
        for x in allrows:
            if x.get('pitcher_id') == pid and x.get('game') not in games:
                games.append(x.get('game'))
        db.meta[pid]['games'] = games
        db.meta[pid]['pitches'] = n_by.get(pid, 0)
    db.save()
    try:
        import paths
        paths.stamp_db(db_folder)
    except Exception:
        pass
    rp = make_report(src, db_folder=db_folder, title=f'BBO 賽後摘要（重新整理）{game_id[4:]}')
    dbr = make_db_report(db_folder)
    try:   # 問題報告（issues.md／json）：重新整理後也重寫一份
        import issues
        issues.write(game_dir, db_folder, source='reprocess')
    except Exception as e:
        print(f'（問題報告沒寫出來：{e}）')
    if lossy:
        try:   # 讀影片的場次：資料庫（SQLite）裡那幾場也換成重新整理過的
            import store
            store.import_game(game_dir)
        except Exception as e:
            print(f'（放進資料庫失敗：{e}）')
    return out, rp, dbr


if __name__ == '__main__':
    import paths
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    dbf = sys.argv[2] if len(sys.argv) > 2 else paths.DB
    for game in sys.argv[1:2]:
        gd = paths.game_dir(game)
        if len(sys.argv) <= 2:
            # 讀影片產生的場次：預設用影片自己的資料庫（data\video\db_own／db_other），不要寫進平常比賽的資料庫
            try:
                import json
                with open(os.path.join(gd, 'meta.json'), encoding='utf-8') as f:
                    v = json.load(f).get('video')
                if v:
                    dbf = os.path.join(paths.DATA, 'video', f"db_{v.get('kind', 'other')}")
                    print(f'（影片的場次：用影片的資料庫 {dbf}）')
            except (OSError, ValueError):
                pass
        rows, rp, dbr = reprocess(gd, dbf)
        print(f'{len(rows)} 球；摘要 {rp}；資料庫 {dbr}')
