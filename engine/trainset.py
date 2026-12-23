# -*- coding: utf-8 -*-
"""每晚重學用的訓練資料放雲端（v2.0.49；使用者 12/11：之後每晚排程要改到筆電上跑，先預留）。

每晚重學出手判斷（tools/nightly.py）要每一場的 pitches.csv＋tracks_full.jsonl（整條藍圈路線）。這些放在各台電腦自己的
captures（不在雲端）：桌機有比賽當下＋9 部直播（data\\video\\captures），筆電只有筆電打的。排程換到筆電，就看不到桌機的場次，
重學會少掉大半資料。所以每一場打完（收集器收尾、讀完直播）就把這兩個檔複製一份到雲端的 learned\\train\\<場次>\\
（pitches.csv 原樣、tracks_full.jsonl 壓成 .gz，一場約 0.1～0.5 MB）；每晚重學時用「這台的場次＋雲端的副本」（同名的用這台的）。
整個檔寫到暫存檔再換掉（雲端硬碟不要用附加寫）；來源沒變就不再寫。別人的影片（kind other，視野可能不同）不放。
電腦場（對手是資料庫裡標成 cpu 的玩家，跟收集器「不放進資料庫」同一個判斷）不放、雲端已經有的也不拿來學（v2.0.53：
電腦配球很規律，分析和 AI 訓練都排除電腦場——遊戲知識庫）。

    trainset.export(場次資料夾) → True（有寫）／False
    trainset.export_all() → (新放幾個, 更新幾個, 共幾個)
    trainset.dirs() → 重學用的場次資料夾（這台的＋雲端副本）
"""
import csv
import glob
import gzip
import json
import os
import shutil

import paths

FILES = ('pitches.csv', 'tracks_full.jsonl')


def root():
    return os.path.join(paths.LEARNED, 'train')


_CPUS = None


def _cpus():
    """資料庫裡標成電腦的玩家（一次讀好）"""
    global _CPUS
    if _CPUS is None:
        try:
            from pitcherdb import cpu_players
            _CPUS = cpu_players(paths.DB)
        except Exception:
            _CPUS = set()
    return _CPUS


def is_cpu_dir(g):
    """這個場次（資料夾裡的 pitches.csv）的對手是電腦 → True（pitcherdb.is_cpu_game，跟收集器同一個判斷）"""
    cpus = _cpus()
    if not cpus:
        return False
    try:
        with open(os.path.join(g, 'pitches.csv'), encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
    except (OSError, ValueError):
        return False
    from pitcherdb import is_cpu_game
    return is_cpu_game(rows, cpus)


def is_watch_dir(g):
    """這個場次整個都在觀戰（v2.0.81）→ 不放、不學（一半打一半觀戰的：學的時候只拿掉觀戰的球，build_release_model.load_game）"""
    import watch
    try:
        with open(os.path.join(g, 'pitches.csv'), encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
    except (OSError, ValueError):
        return False
    return bool(rows) and not watch.own(rows)


def _ok_local(g):
    if g.rstrip('\\/').endswith('_2.0.18') or not os.path.isdir(g):
        return False
    if not all(os.path.exists(os.path.join(g, f)) for f in FILES) or os.path.getsize(os.path.join(g, 'tracks_full.jsonl')) == 0:
        return False
    try:      # 別人的影片（視野可能不同）不拿來學
        with open(os.path.join(g, 'meta.json'), encoding='utf-8') as f:
            if ((json.load(f).get('video') or {}).get('kind')) == 'other':
                return False
    except (OSError, ValueError):
        pass
    return not is_cpu_dir(g) and not is_watch_dir(g)


def local_dirs():
    """這台電腦的場次：比賽當下 data\\captures\\bbo_*＋自己的直播 data\\video\\captures\\bbo_*（有整條藍圈路線的）"""
    out = []
    for base in (paths.CAPTURES, os.path.join(paths.DATA, 'video', 'captures')):
        out += [g for g in sorted(glob.glob(os.path.join(base, 'bbo_*'))) if _ok_local(g)]
    return out


def cloud_dirs():
    out = []
    for g in sorted(glob.glob(os.path.join(root(), 'bbo_*'))):
        if os.path.exists(os.path.join(g, 'pitches.csv')) and (
                os.path.exists(os.path.join(g, 'tracks_full.jsonl.gz')) or os.path.exists(os.path.join(g, 'tracks_full.jsonl'))) \
                and not is_cpu_dir(g):
            out.append(g)
    return out


def dirs():
    """重學用的場次：這台的＋雲端副本（同一個場次名字用這台的）"""
    loc = local_dirs()
    names = {os.path.basename(g) for g in loc}
    return loc + [g for g in cloud_dirs() if os.path.basename(g) not in names]


def _stale(src, dst):
    return not os.path.exists(dst) or os.path.getmtime(src) > os.path.getmtime(dst) + 1


def _put(src, dst, gz=False):
    tmp = dst + '.tmp'
    if gz:
        with open(src, 'rb') as fi, gzip.open(tmp, 'wb', compresslevel=6) as fo:
            shutil.copyfileobj(fi, fo)
    else:
        shutil.copyfile(src, tmp)
    m = os.path.getmtime(src)
    os.utime(tmp, (m, m))          # 跟來源同一個時間：下次來源沒變就不再寫
    os.replace(tmp, dst)


def export(g):
    """一個場次 → learned\\train\\<名字>\\；來源沒變就不寫。回傳 True＝有寫"""
    g = g.rstrip('\\/')
    if not _ok_local(g):
        return False
    dst = os.path.join(root(), os.path.basename(g))
    os.makedirs(dst, exist_ok=True)
    wrote = False
    for f, gz in (('pitches.csv', False), ('tracks_full.jsonl', True)):
        src = os.path.join(g, f)
        d = os.path.join(dst, f + ('.gz' if gz else ''))
        if _stale(src, d):
            _put(src, d, gz)
            wrote = True
    return wrote


def export_all(log=print):
    """這台所有的場次都放一份到雲端（每晚重學前、或 tools/nightly.py --export-only）→ (新放, 更新, 共幾個)"""
    new = upd = 0
    loc = local_dirs()
    for g in loc:
        had = os.path.isdir(os.path.join(root(), os.path.basename(g)))
        try:
            if export(g):
                if had:
                    upd += 1
                else:
                    new += 1
        except OSError as e:
            log(f'[每晚] {os.path.basename(g)} 放雲端失敗：{e}')
    total = len(cloud_dirs())
    log(f'[每晚] 重學用的資料放雲端：這台 {len(loc)} 個場次，新放 {new} 個、更新 {upd} 個；雲端共 {total} 個')
    return new, upd, total
