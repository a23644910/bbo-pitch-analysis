# -*- coding: utf-8 -*-
"""開始前先確定放資料庫的雲端硬碟在（v2.0.71）。

12/17 筆電：Google 雲端硬碟沒在跑（G: 不見），收集器一開就 FileNotFoundError 停掉。現在：
- 雲端硬碟不在 → 幫忙打開它，等它出來再繼續（不會停掉；等太久就寫清楚要做什麼）。
- 換了磁碟機代號（G: → H:）→ 找到同一份資料庫就改設定。
- 這台看過資料庫之後，資料夾在、檔案還沒出來也等：不然會在雲端上開一個空的，把原本的蓋掉。
"""
import glob
import json
import os
import re
import subprocess
import time

import paths

DRIVE_DIR = os.path.join(os.environ.get('ProgramW6432') or os.environ.get('ProgramFiles') or r'C:\Program Files', 'Google', 'Drive File Stream')
STEP, SAY = 1.0, 30.0


def has_db(folder):
    return any(os.path.exists(os.path.join(folder, f)) for f in ('all_pitches.csv', 'pitchers.json'))


def seen():
    """這台以前用過雲端上的資料庫（記過，或這台已經有打過的場次）"""
    return bool(paths.settings().get('db_seen')) or bool(glob.glob(os.path.join(paths.CAPTURES, 'bbo_*')))


def mark_seen():
    """記下來：這台看過雲端上的資料庫（之後看不到就是還沒出來，不是新的）"""
    s = paths.settings()
    if s.get('db') and not s.get('db_seen'):
        s['db_seen'] = True
        try:
            with open(paths.SETTINGS, 'w', encoding='utf-8') as f:
                json.dump(s, f, ensure_ascii=False, indent=2)
        except OSError:
            pass


def state(db):
    """'ok'／'no_drive'（磁碟機或資料夾不在）／'no_files'（資料夾在，資料庫的檔案還沒出來）"""
    if has_db(db):
        return 'ok'
    if not os.path.isdir(os.path.dirname(db)):
        return 'no_drive'
    return 'no_files' if seen() else 'ok'


def newest_exe(folder=None):
    """Google 雲端硬碟的主程式（裝了好幾版就用最新的）"""
    def ver(p):
        return [int(x) for x in re.findall(r'\d+', os.path.basename(os.path.dirname(p)))]
    return max(glob.glob(os.path.join(folder or DRIVE_DIR, '*', 'GoogleDriveFS.exe')), key=ver, default=None)


def start_drive(exe, popen=subprocess.Popen):
    """用檔案總管開：收集器是系統管理員，直接開的話雲端硬碟也會變成系統管理員、檔案總管看不到它的磁碟機"""
    try:
        popen(['explorer.exe', exe])
        return True
    except OSError:
        return False


def running():
    import perf_win
    return any(n.lower() == 'googledrivefs.exe' for _, _, n in perf_win.processes())


def other_place(db):
    """磁碟機代號換了：別的雲端硬碟底下有同一份資料庫 → 路徑"""
    import cloud_setup
    for _, root in cloud_setup.find_roots():
        p = os.path.join(root, cloud_setup.FOLDER, 'db')
        if os.path.normcase(p) != os.path.normcase(db) and has_db(p):
            return p
    return None


def wait(db, log=print, clock=time.monotonic, sleep=time.sleep, exe=None, is_running=running, start=start_drive, find=other_place):
    """等到資料庫看得到 → True；換了位置 → 新的資料庫路徑。按 Ctrl+C 可以不等"""
    st = state(db)
    if st == 'ok':
        mark_seen()
        return True
    t0, said = clock(), None
    drive = os.path.splitdrive(db)[0] or os.path.dirname(db)
    google = 'google' in db.lower() or '雲端硬碟' in db or 'my drive' in db.lower()
    log(f'[資料庫] 找不到 {drive}：投手卡資料庫放在雲端硬碟上，要等它出來才能開始')
    if google and not is_running():
        exe = exe or newest_exe()
        if exe and start(exe):
            log('[資料庫] Google 雲端硬碟沒在跑 → 幫你打開了，等它連上…')
        else:
            log('[資料庫] Google 雲端硬碟沒在跑：從開始功能表打開「Google Drive」')
    while True:
        sleep(STEP)
        st = state(db)
        if st == 'ok':
            mark_seen()
            log(f'[資料庫] 好了（等了 {clock() - t0:.0f} 秒），繼續')
            return True
        el = clock() - t0
        if said is None and el >= SAY / 2 or said is not None and clock() - said >= SAY:
            said = clock()
            p = find(db) if st == 'no_drive' else None
            if p:
                log(f'[資料庫] 雲端硬碟換了位置，改用 {p}')
                return p
            log(f'[資料庫] 還在等（{el:.0f} 秒）：' + (
                f'打開檔案總管看有沒有 {drive}；沒有的話點右下角的雲端硬碟圖示，看是不是要重新登入'
                if st == 'no_drive' else '資料夾在了，檔案還在同步'))


def ensure(log=print, **kw):
    """收集器開頭呼叫。回傳 False＝資料庫位置換了、設定改好了，程式要重開一次"""
    if not paths.CLOUD:
        return True
    r = wait(paths.DB, log, **kw)
    if r is True:
        return True
    import cloud_setup
    cloud_setup.write_settings(r, os.path.join(os.path.dirname(r), 'learned'))
    return False
