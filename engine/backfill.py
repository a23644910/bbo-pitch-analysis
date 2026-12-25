# -*- coding: utf-8 -*-
"""以前的場次自己補資料（v2.0.79；使用者 12/22：AI 分工要接近自動，不要再傳話請人跑指令）。

新版多讀一種東西（例如 2.0.77 的壘包），以前的場次要從存下來的畫面補。以前每次都是「請 Antigravity 在你電腦上跑 add_xxx.py」，
其實是一行固定的指令、不用 AI → 打完自動學（tools/nightly.py --after-game）順便補。

- **只跑寫在這個檔 JOBS 裡的工作**（白名單）。不會從 GitHub issue、雲端檔案、AI 的回答裡拿指令來跑。
- 只看這台電腦自己的場次（data\\captures），新的先補；一次最多 BUDGET 秒，沒補完下次打完接著補。
- 遊戲開著就停（比賽中不跑）；每補完一場看一次。
- 做過的記在 data\\backfill_state.json（每場一筆），不會重做。中途關機、當掉都接得起來：
    start（開始讀）→ read（寫進這場的 pitches.csv 了）→ done（也寫進共用的 all_pitches.csv 了）
- 共用的 all_pitches.csv 在雲端硬碟，一次補好幾場也只整個換一次；第一次補之前留一份 all_pitches.pre_<欄位>.csv。
- 同一場出錯 MAX_FAIL 次就不再試，寫進結果、開 GitHub 工作單。
- 結果放雲端 learned\\backfill\\<電腦名稱>.json → 每天早上的進度檢查看得到補到哪。

加新的補資料工作：在 JOBS 加一筆 Job（need：這場要不要補；run：補、寫進這場的 pitches.csv；field：要寫進 all_pitches.csv 的欄位，
一個或好幾個；blank：新的算不出來就把 all_pitches.csv 舊的也清掉，舊的是錯的時候用）。

    python engine/backfill.py             看補到哪
    python engine/backfill.py --run       現在就補（--budget 秒，預設補到完）
"""
import argparse
import csv
import datetime
import glob
import json
import os
import re
import shutil
import sys
import time

import paths

ROOT = paths.ROOT
BUDGET = 180            # 打完自動跑：一次最多補幾秒（使用者在等「可以關機」）
MAX_FAIL = 2            # 同一場出錯幾次就不再試
MAX_START = 5           # 開始了沒做完（關機、當掉）幾次就不再試
GAME_TITLE = '全民打棒球'


class Job:
    def __init__(self, id, title, field, need, run, blank=False):
        self.id, self.title, self.need, self.run, self.blank = id, title, need, run, blank
        self.fields = (field,) if isinstance(field, str) else tuple(field)


# ---------------------------------------------------------------
# 白名單：補資料的工作
# ---------------------------------------------------------------
def _vtuple(v):
    m = re.match(r'\s*(\d+)\.(\d+)\.(\d+)', str(v or ''))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def _meta(gd):
    try:
        with open(os.path.join(gd, 'meta.json'), encoding='utf-8') as f:
            m = json.load(f)
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def _bases_need(gd):
    """2.0.77 起比賽當下就會讀壘包（那時候讀不到留空的是故意的，不用補）；沒存整張畫面的補不了"""
    return (_vtuple(_meta(gd).get('version')) < (2, 0, 77)
            and bool(glob.glob(os.path.join(gd, 'count', 'c*_full.jpg'))))


def _bases_run(gd, log):
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
    import add_bases
    return add_bases.add_bases(gd, log=log)


def _arrival_need(gd):
    """2.0.87 以前記的場次：球到落點的時間（比賽當下常晚記）重算；只讀存下來的藍圈路線，不看畫面，一場不到 1 秒"""
    p = os.path.join(gd, 'tracks_full.jsonl')
    return _vtuple(_meta(gd).get('version')) < (2, 0, 87) and os.path.exists(p) and os.path.getsize(p) > 0


def _arrival_run(gd, log):
    import movement
    import pitcherdb
    src = os.path.join(gd, 'pitches.csv')
    with open(src, encoding='utf-8-sig', newline='') as f:
        rd = csv.DictReader(f)
        head, rows = list(rd.fieldnames or []), list(rd)
    tr = movement.load_full(gd)
    n = sum(movement.redo(r, tr.get(int(r['idx'])) if str(r.get('idx') or '').isdigit() else None) for r in rows)
    if n:
        bak = os.path.join(gd, 'pitches.pre_arrival.csv')
        if not os.path.exists(bak):
            shutil.copy2(src, bak)
        head += [c for c in movement.REDO if c not in head]
        if not pitcherdb.write_csv_atomic(src, head, rows):
            raise OSError('pitches.csv 寫完讀回來筆數不對')
    log(f'  {len(rows)} 球重算了 {n} 球')


def _redo_fields():
    import movement
    return movement.REDO


JOBS = [
    Job('bases', '壘包', 'bases', _bases_need, _bases_run),      # v2.0.77 P4-11
    Job('arrival', '球到落點的時間', _redo_fields(), _arrival_need, _arrival_run, blank=True),      # v2.0.87
]


# ---------------------------------------------------------------
# 狀態
# ---------------------------------------------------------------
def state_path():
    return os.path.join(paths.DATA, 'backfill_state.json')


def _read(p, default):
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _now():
    return datetime.datetime.now().isoformat(timespec='seconds')


def game_open():
    """遊戲視窗開著嗎：跟收集器同一個找法（標題有「全民打棒球」的瀏覽器分頁不會每次都算）。不是 Windows、查不到＝沒開"""
    try:
        import bbo_core
        return bbo_core.pick_game_window(GAME_TITLE) is not None
    except Exception:
        return False


def games():
    """這台電腦比賽當下的場次（有 pitches.csv 的），新的在前"""
    out = [g for g in glob.glob(os.path.join(paths.CAPTURES, 'bbo_*')) if os.path.exists(os.path.join(g, 'pitches.csv'))]
    return sorted(out, key=os.path.basename, reverse=True)


def given_up(rec):
    return rec.get('step') != 'done' and (int(rec.get('fail') or 0) >= MAX_FAIL or int(rec.get('starts') or 0) >= MAX_START)


def todo(job, st, gs):
    """→ (還要讀畫面的場次, 讀完了、還沒寫進 all_pitches.csv 的場次)；不用補的直接記 done"""
    need, ready = [], []
    for g in gs:
        name = os.path.basename(g)
        rec = st.get(name) or {}
        step = rec.get('step')
        if step == 'done' or given_up(rec):
            continue
        if step == 'read':
            ready.append(g)
        elif step == 'start' or job.need(g):     # 開始過但沒做完：不管看起來要不要補都再做一次
            need.append(g)
        else:
            st[name] = {'step': 'done', 'why': '不用補', 'at': _now()}
    return need, ready


# ---------------------------------------------------------------
# 寫進共用的 all_pitches.csv（一次換掉整個檔）
# ---------------------------------------------------------------
def _fields_of(gd, fields, blank=False):
    """這場的 pitches.csv → {idx: {欄位: 值}}；空白的只有 blank 才帶（＝要把舊的清掉）"""
    with open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig', newline='') as f:
        return {str(r.get('idx')): {k: r.get(k) or '' for k in fields if r.get(k) or blank} for r in csv.DictReader(f)}


def merge_all_pitches(db_folder, name, by_game, log=print):
    """by_game：{場次: {idx: {欄位: 值}}} → all_pitches.csv 裡那幾場（含連打分出來的 _1、_2…）的球寫上去。回傳寫了幾球。
    name：這個工作的名字（第一次補之前的備份 all_pitches.pre_<name>.csv）"""
    import pitcherdb
    path = os.path.join(db_folder, 'all_pitches.csv')
    if not os.path.exists(path):
        return 0
    pitcherdb.repair_all_pitches(db_folder)
    head, rows, _ = pitcherdb.read_all_pitches(path)
    n = 0
    for r in rows:
        g = r.get('game') or ''
        vals = by_game.get(g) or by_game.get(re.sub(r'_\d{1,2}$', '', g))
        new = {k: v for k, v in ((vals or {}).get(str(r.get('idx'))) or {}).items() if (r.get(k) or '') != v}
        if new:
            r.update(new)
            n += 1
            head += [k for k in new if k not in head]
    if n:
        bak = os.path.join(db_folder, f'all_pitches.pre_{name}.csv')      # 第一次補之前的樣子留一份，可以換回來
        if not os.path.exists(bak):
            shutil.copy2(path, bak)
        if not pitcherdb.write_csv_atomic(path, head, rows):
            raise OSError('all_pitches.csv 寫完讀回來筆數不對')
        paths.stamp_db(db_folder)
    log(f'  all_pitches.csv 寫了 {n} 球（{len(by_game)} 場）')
    return n


# ---------------------------------------------------------------
# 跑
# ---------------------------------------------------------------
def run(budget=BUDGET, log=print, status=None, is_open=game_open, clock=time.monotonic, jobs=None):
    """補到時間到、遊戲開了、或補完 → {'lines': [寫進學習報告的幾行], 'failed': [放棄的（開工作單用）], 'jobs': {...}}"""
    t0 = clock()
    jobs = JOBS if jobs is None else jobs
    state = _read(state_path(), {})
    gs = games()
    lines, failed, summary, stopped = [], [], {}, ''
    for job in jobs:
        st = state.setdefault(job.id, {})
        need, ready = todo(job, st, gs)
        total, did = len(need) + len(ready), 0
        for g in need:
            if clock() - t0 >= budget:
                stopped = '時間到'
            elif is_open():
                stopped = '遊戲開著'
            if stopped:
                break
            name = os.path.basename(g)
            rec = dict(st.get(name) or {})
            rec.update(step='start', starts=int(rec.get('starts') or 0) + 1, at=_now(), version=paths.version())
            st[name] = rec
            _write(state_path(), state)          # 先記「開始了」：中途關機，下次知道這場要再做一次
            if status:
                status(f'補以前場次的{job.title}（{did + 1}/{len(need)}）')
            log(f'[補資料] {job.title}：{name}')
            try:
                job.run(g, log)
                rec['step'] = 'read'
                rec.pop('why', None)
                ready.append(g)
                did += 1
            except Exception as e:               # 一場壞掉不影響別場、不影響學習
                rec['fail'] = int(rec.get('fail') or 0) + 1
                rec['why'] = f'{type(e).__name__}: {e}'[:160]
                log(f"  補不了：{rec['why']}")
            _write(state_path(), state)
        filled = 0
        if ready and not is_open():
            try:
                filled = merge_all_pitches(paths.DB, job.id, {os.path.basename(g): _fields_of(g, job.fields, job.blank) for g in ready}, log)
                for g in ready:
                    st[os.path.basename(g)] = {'step': 'done', 'at': _now(), 'version': paths.version()}
            except Exception as e:               # 雲端硬碟沒開、寫不進去：留在 read，下次再寫
                log(f'  all_pitches.csv 沒寫成（下次再寫）：{type(e).__name__}: {e}')
                lines.append(f'補以前場次的{job.title}：共用資料庫沒寫成（{type(e).__name__}），下次打完再寫')
        _write(state_path(), state)
        bad = [(os.path.basename(g), st[os.path.basename(g)].get('why') or '一直沒做完') for g in gs
               if given_up(st.get(os.path.basename(g)) or {})]
        left = sum(1 for g in gs if (st.get(os.path.basename(g)) or {}).get('step') != 'done') - len(bad)
        summary[job.id] = {'title': job.title, 'games': len(gs), 'left': left, 'filled': filled,
                           'failed': [{'game': g, 'why': w} for g, w in bad]}
        failed += [{'job': job.id, 'title': job.title, 'game': g, 'why': w} for g, w in bad]
        if total or bad:
            lines.append(f'補以前場次的{job.title}：這次讀了 {did} 場、資料庫多 {filled} 球，還剩 {left} 場'
                         + (f'（{stopped}，下次打完接著補）' if left and stopped else '') + (f'；補不了 {len(bad)} 場' if bad else ''))
    _export(summary, log)
    return {'lines': lines, 'failed': failed, 'jobs': summary}


def _export(summary, log=print):
    """補到哪放雲端（每天早上的進度檢查看）"""
    import store
    host = store.computer()
    try:
        _write(os.path.join(paths.LEARNED, 'backfill', f'{host}.json'),
               {'host': host, 'at': _now(), 'version': paths.version(), 'jobs': summary})
    except OSError as e:
        log(f'[補資料] 結果放雲端失敗：{e}')


def main(argv=None):
    ap = argparse.ArgumentParser(description='以前的場次自己補資料（平常打完自動跑）')
    ap.add_argument('--run', action='store_true', help='現在就補')
    ap.add_argument('--budget', type=float, default=1e9, help='最多補幾秒（預設補到完）')
    a = ap.parse_args(argv)
    if a.run:
        r = run(budget=a.budget)
        print('\n'.join(r['lines']) or '沒有要補的')
        return 0
    state, gs = _read(state_path(), {}), games()
    for job in JOBS:
        st = dict(state.get(job.id) or {})
        need, ready = todo(job, st, gs)
        bad = [os.path.basename(g) for g in gs if given_up(st.get(os.path.basename(g)) or {})]
        print(f'{job.title}：這台 {len(gs)} 場，還要補 {len(need) + len(ready)} 場' + (f'，補不了 {len(bad)} 場' if bad else ''))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
