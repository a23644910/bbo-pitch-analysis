# -*- coding: utf-8 -*-
"""
第一次用 v2 時，把舊版（桌面「BBO card」資料夾）的紀錄搬過來。
- 只在 data\\db 還沒有資料時做一次；舊資料夾不會被改動或刪掉。
- 搬：db\\ 整個（投手卡、玩家、all_pitches.csv…）、captures\\ 裡每一場的資料夾（.zip 不搬，跟資料夾重複）。

單獨執行：python engine\\import_old.py [舊資料夾路徑]
"""
import os
import shutil
import sys

import paths

OLD_NAME = 'BBO card'


def candidates():
    home = os.path.expanduser('~')
    c = [
        os.path.join(home, 'Desktop', OLD_NAME),
        os.path.join(home, 'OneDrive', 'Desktop', OLD_NAME),
        os.path.join(home, 'OneDrive', '桌面', OLD_NAME),
        os.path.join(os.path.dirname(paths.ROOT), OLD_NAME),
    ]
    return [p for p in c if os.path.exists(os.path.join(p, 'db', 'all_pitches.csv'))]


def needed():
    if paths.CLOUD:      # v2.0.71：資料庫在雲端 → 一定不搬（雲端硬碟剛好還沒出來時會以為是空的，舊紀錄會蓋掉雲端的）
        return False
    return not os.path.exists(os.path.join(paths.DB, 'all_pitches.csv'))


def import_from(old, log=print):
    db_src = os.path.join(old, 'db')
    log(f'[搬資料] 從 {old} 搬舊紀錄過來（舊資料夾不會動）…')
    shutil.copytree(db_src, paths.DB, dirs_exist_ok=True)
    cap_src = os.path.join(old, 'captures')
    n = 0
    if os.path.isdir(cap_src):
        os.makedirs(paths.CAPTURES, exist_ok=True)
        for name in sorted(os.listdir(cap_src)):
            src = os.path.join(cap_src, name)
            dst = os.path.join(paths.CAPTURES, name)
            if not os.path.isdir(src) or os.path.exists(dst):
                continue
            log(f'[搬資料]   {name}')
            shutil.copytree(src, dst)
            n += 1
    log(f'[搬資料] 完成：資料庫＋{n} 場紀錄')
    return n


def auto(log=print):
    """收集器開頭呼叫：data 是空的、又找得到舊資料夾就自動搬"""
    if not needed():
        return False
    found = candidates()
    if not found:
        return False
    try:
        import_from(found[0], log)
        return True
    except Exception as e:
        log(f'[搬資料] 失敗：{e}（照常記錄；可以之後執行 python engine\\import_old.py 再搬一次）')
        return False


if __name__ == '__main__':
    if len(sys.argv) > 1:
        import_from(sys.argv[1])
    elif not auto():
        print('沒有要搬的：data\\db 已經有資料，或找不到舊的「BBO card」資料夾。'
              '要指定位置：python engine\\import_old.py "舊資料夾路徑"')
