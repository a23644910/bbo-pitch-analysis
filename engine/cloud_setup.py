# -*- coding: utf-8 -*-
"""
把投手卡資料庫放到雲端硬碟，讓筆電和桌機共用（4_資料放雲端.bat）。

- 自動找 Google 雲端硬碟電腦版（G:\\我的雲端硬碟）或 OneDrive；找不到可以自己貼資料夾路徑。
- 雲端上還沒有資料庫 → 把這台的 data\\db、data\\learned 複製上去（這台是第一台）。
- 雲端上已經有了（另一台先傳了）→ 直接接上；這台原本的資料庫改名備份（data\\db_備份_日期），不會刪。
- 設定寫在程式資料夾的 local_settings.json（只在這台電腦）。
- 只放資料庫；每場的截圖（captures）還是留在各自電腦。

用法：python engine\\cloud_setup.py [雲端資料夾] ／ --off（改回只用這台電腦的資料）
"""
import datetime
import json
import os
import shutil
import string
import sys

import paths

FOLDER = 'BBO投球分析'


def find_roots():
    """可能的雲端硬碟資料夾"""
    out = []
    for letter in string.ascii_uppercase:
        for name in ('我的雲端硬碟', 'My Drive'):
            p = f'{letter}:\\{name}'
            if os.path.isdir(p):
                out.append(('Google 雲端硬碟', p))
    home = os.path.expanduser('~')
    for base in ('Google Drive', 'Google 雲端硬碟'):
        for sub in ('我的雲端硬碟', 'My Drive'):
            p = os.path.join(home, base, sub)
            if os.path.isdir(p):
                out.append(('Google 雲端硬碟', p))
    od = os.environ.get('OneDrive') or os.environ.get('OneDriveConsumer')
    if od and os.path.isdir(od):
        out.append(('OneDrive', od))
    seen, uniq = set(), []
    for k, p in out:
        if p.lower() not in seen:
            seen.add(p.lower())
            uniq.append((k, p))
    return uniq


def has_db(folder):
    return os.path.exists(os.path.join(folder, 'all_pitches.csv')) or os.path.exists(os.path.join(folder, 'pitchers.json'))


def write_settings(db, learned):
    s = paths.settings()
    if db:
        s.update(db=db, learned=learned)
    else:
        s.pop('db', None)
        s.pop('learned', None)
    with open(paths.SETTINGS, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=2)


def setup(cloud_root, log=print):
    base = os.path.join(cloud_root, FOLDER)
    cdb, clearn = os.path.join(base, 'db'), os.path.join(base, 'learned')
    # 已經在用雲端、要換資料夾：來源是現在的雲端資料庫
    local_db = paths.DB if paths.CLOUD else os.path.join(paths.DATA, 'db')
    local_learn = paths.LEARNED if paths.CLOUD else os.path.join(paths.DATA, 'learned')
    if os.path.normcase(os.path.abspath(local_db)) == os.path.normcase(os.path.abspath(cdb)):
        log(f'已經在用這個資料夾：{cdb}')
        return cdb
    os.makedirs(base, exist_ok=True)
    if has_db(cdb):
        st = paths.read_stamp(cdb)
        log(f'雲端上已經有資料庫（最後更新：{st["time"]}，{st["computer"]}）' if st else '雲端上已經有資料庫')
        if has_db(local_db) and not paths.CLOUD:
            bak = os.path.join(paths.DATA, f'db_備份_{datetime.datetime.now():%Y%m%d_%H%M}')
            shutil.move(local_db, bak)
            log(f'這台原本的資料庫改名備份：{bak}（沒有刪）')
        if os.path.isdir(local_learn):
            shutil.copytree(local_learn, clearn, dirs_exist_ok=True)
    else:
        if has_db(local_db):
            log('把這台的資料庫複製到雲端…')
            shutil.copytree(local_db, cdb, dirs_exist_ok=True)
            paths.stamp_db(cdb)
        else:
            os.makedirs(cdb, exist_ok=True)
            log('這台還沒有資料，雲端先建一個空的資料庫')
        if os.path.isdir(local_learn):
            shutil.copytree(local_learn, clearn, dirs_exist_ok=True)
    os.makedirs(clearn, exist_ok=True)
    write_settings(cdb, clearn)
    log(f'完成：之後資料庫都讀寫 {cdb}')
    log('注意：兩台不要同時開；換電腦前，先確認雲端硬碟同步完成（右下角圖示打勾）。')
    return cdb


def off(log=print):
    s = paths.settings()
    if not s.get('db'):
        log('本來就是只用這台電腦的資料')
        return
    local_db = os.path.join(paths.DATA, 'db')
    if has_db(local_db):
        bak = os.path.join(paths.DATA, f'db_備份_{datetime.datetime.now():%Y%m%d_%H%M}')
        shutil.move(local_db, bak)
        log(f'這台原本的資料庫改名備份：{bak}')
    shutil.copytree(s['db'], local_db, dirs_exist_ok=True)
    write_settings(None, None)
    log(f'已改回只用這台電腦：把雲端的資料庫複製回 {local_db}')


def main(argv):
    if '--off' in argv:
        return off()
    if argv:
        root = argv[0]
    else:
        roots = find_roots()
        if paths.CLOUD:
            print(f'現在已經用雲端資料庫：{paths.DB}')
            print('要換資料夾的話，在後面加上新的雲端資料夾路徑再執行。')
            return
        if not roots:
            print('找不到雲端硬碟。請先安裝「Google 雲端硬碟電腦版」並登入：https://www.google.com/drive/download/')
            print('裝好後重新執行；或直接貼上要放資料的雲端資料夾路徑（按 Enter 取消）：')
            root = input('> ').strip().strip('"')
            if not root:
                return
        elif len(roots) == 1:
            root = roots[0][1]
            print(f'找到 {roots[0][0]}：{root}')
        else:
            print('找到這幾個雲端資料夾：')
            for i, (k, p) in enumerate(roots, 1):
                print(f'  {i}. {k}：{p}')
            ans = input('要用哪一個？輸入號碼（Google 雲端硬碟建議選它）：').strip()
            try:
                root = roots[int(ans) - 1][1]
            except (ValueError, IndexError):
                print('取消')
                return
    if not os.path.isdir(root):
        print(f'找不到這個資料夾：{root}')
        return
    setup(root)


if __name__ == '__main__':
    main(sys.argv[1:])
