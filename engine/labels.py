# -*- coding: utf-8 -*-
"""自動取的名字（v2.0.57，P2-3）：「新球種N」的正名、投手卡／玩家的名字。讀的一邊很輕（不 import cv2／numpy），
字卡讀取、store.load、問題報告都會用到；寫的一邊給 engine/judge.py（Gemini 判讀）用。

放在資料庫資料夾（雲端，兩台共用）的 gemini\\：
  aliases_<電腦名稱>.json   {space: {"新球種92": {"name": "BD卡特球", "by": "gemini", ...}}}
                            「新球種N」是每個資料庫自己編的（平常比賽 db\\new_pitch_names.npz＝space main、
                            直播 data\\video\\db_own\\ 是另一個 space），所以照 space 分開記。
  log_<電腦名稱>.json       每一筆自動改的（別名、名字），undo 用：{at, kind, space, label|pid, value, prev, ...}
每台電腦只寫自己的檔（雲端硬碟同一個檔兩台一起寫會出事，跟 SQLite 一樣）；讀的時候全部合起來。
兩台給同一個「新球種N」不同的名字 → 都不用（留給人看）。

名字（投手卡、玩家）直接寫進那個資料庫的 pitchers.json（"name"，加 "name_by": "gemini"）：所有地方本來就讀它。
只在原本沒有名字時寫；收集器存 pitchers.json 時會保留磁碟上別人寫的名字（pitcherdb.PitcherDB.save）。

不對就：python engine/judge.py --undo [--since 2026-12-12] [--kind alias|card|player]
"""
import datetime
import glob
import json
import os
import platform
import re

import paths

SUB = 'gemini'
_CACHE = {'sig': None, 'data': {}}


def computer():
    return re.sub(r'[^A-Za-z0-9_-]', '_', platform.node() or 'pc')


def folder(db_main=None):
    return os.path.join(db_main or paths.DB, SUB)


def _read(p, default):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(p, data):
    """整個檔寫到暫存檔再換掉（雲端硬碟不要用附加寫）"""
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def space_for_folder(db_folder):
    """投手卡／玩家資料庫資料夾 → space（平常比賽＝main；影片的讀 space.json，沒有就 None；不會建新的）"""
    if not db_folder:
        return None
    if _same(db_folder, paths.DB):
        return 'main'
    d = _read(os.path.join(db_folder, 'space.json'), {})
    return d.get('space') if isinstance(d, dict) else None


# ---------------------------------------------------------------
# 讀：新球種的正名
# ---------------------------------------------------------------
def _alias_files(db_main=None):
    return sorted(glob.glob(os.path.join(folder(db_main), 'aliases_*.json')))


def aliases_full(db_main=None):
    """{space: {label: 那一筆}}（全部電腦合起來；同一個 label 名字不一樣的不算）"""
    files = _alias_files(db_main)
    sig = tuple((p, os.path.getmtime(p)) for p in files if os.path.exists(p))
    key = (db_main or paths.DB, sig)
    if _CACHE['sig'] == key:
        return _CACHE['data']
    out, bad = {}, set()
    for p in files:
        d = _read(p, {})
        if not isinstance(d, dict):
            continue
        for sp, labs in d.items():
            if not isinstance(labs, dict):
                continue
            for lab, rec in labs.items():
                if not isinstance(rec, dict) or not rec.get('name'):
                    continue
                cur = out.setdefault(sp, {}).get(lab)
                if cur and cur['name'] != rec['name']:
                    bad.add((sp, lab))
                elif not cur:
                    out[sp][lab] = rec
    for sp, lab in bad:
        out[sp].pop(lab, None)
    _CACHE['sig'], _CACHE['data'] = key, out
    return out


def aliases(db_main=None):
    """{space: {label: 正名}}"""
    return {sp: {lab: r['name'] for lab, r in labs.items()} for sp, labs in aliases_full(db_main).items()}


def alias(space, label, db_main=None):
    if not label or not str(label).startswith('新球種') or not space:
        return None
    return aliases(db_main).get(space, {}).get(label)


SPEED_FIX_LO, SPEED_FIX_HI = 30.0, 100.0   # v2.0.64：讀到 30～99.9＝開頭的「1」沒讀到（遊戲裡沒有 100 以下的球）


def fix_speed(v):
    """球速少讀開頭的「1」（147.2 讀成 47.2；12/14 Gemini 抽查球速不一樣的 28 張有 25 張是這個）→ 補回 1xx。
    v：數字、字串或 None；回傳同一種（字串照樣回字串）。14.3（少中間一個數字）這種補不回來，照舊"""
    if v is None or v == '':
        return v
    try:
        x = float(v)
    except (TypeError, ValueError):
        return v
    if SPEED_FIX_LO <= x < SPEED_FIX_HI:
        y = round(x + 100.0, 1)
        return f'{y:.1f}' if isinstance(v, str) else y
    return v


def apply_speed_rows(rows):
    """以前記的球：球速 30～99.9 → 補 1；不到 30 的（14.3＝143.3 少讀一個數字，不知道少哪個）→ 當作沒讀到（v2.0.83）。
    原本的放 speed_raw。回傳改了幾球"""
    n = 0
    for r in rows:
        v = r.get('speed')
        fv = fix_speed(v if isinstance(v, str) else (None if v is None else str(v)))
        try:
            if fv not in (None, '') and 0 < float(fv) < SPEED_FIX_LO:
                fv = ''
        except (TypeError, ValueError):
            pass
        if fv != v and fv is not None and str(fv) != str(v):
            r['speed_raw'] = v
            r['speed'] = fv
            n += 1
    return n


def apply_rows(rows, db_main=None):
    """每一球的 pitch 是「新球種N」而且有正名 → 換成正名（原本的放 pitch_raw）。沒有 space 的當 main。回傳換了幾球
    v2.0.64：也補球速少讀的「1」（apply_speed_rows）"""
    apply_speed_rows(rows)
    al = aliases(db_main)
    if not al:
        return 0
    n = 0
    for r in rows:
        p = r.get('pitch') or ''
        if not p.startswith('新球種'):
            continue
        name = al.get(r.get('space') or 'main', {}).get(p)
        if name:
            r['pitch_raw'] = p
            r['pitch'] = name
            n += 1
    return n


# ---------------------------------------------------------------
# 寫（engine/judge.py 用）
# ---------------------------------------------------------------
def _now():
    return datetime.datetime.now().isoformat(timespec='seconds')


def _log_path(db_main=None, host=None):
    return os.path.join(folder(db_main), f'log_{host or computer()}.json')


def _alias_path(db_main=None, host=None):
    return os.path.join(folder(db_main), f'aliases_{host or computer()}.json')


def _log(entry, db_main=None):
    p = _log_path(db_main)
    lst = _read(p, [])
    if not isinstance(lst, list):
        lst = []
    lst.append(dict(entry, at=_now(), host=computer()))
    _write(p, lst)


def add_alias(space, label, name, info=None, db_main=None):
    """新球種N → 正名（這台的 aliases 檔）。已經有（任何一台）就不改，回傳 False"""
    if not space or not str(label).startswith('新球種') or not name:
        return False
    if aliases_full(db_main).get(space, {}).get(label):
        return False
    p = _alias_path(db_main)
    d = _read(p, {})
    if not isinstance(d, dict):
        d = {}
    rec = dict(info or {}, name=name, by=(info or {}).get('by', 'gemini'), at=_now())
    d.setdefault(space, {})[label] = rec
    _write(p, d)
    _CACHE['sig'] = None
    _log({'kind': 'alias', 'space': space, 'label': label, 'value': name, 'prev': '',
          'game': (info or {}).get('game', '')}, db_main)
    return True


def set_name(db_folder, pid, name, kind, info=None, db_main=None):
    """pitchers.json 裡這個編號沒有名字 → 寫進去（name_by gemini）。kind：card／player。回傳 True＝有寫"""
    p = os.path.join(db_folder, 'pitchers.json')
    meta = _read(p, None)
    if not isinstance(meta, dict) or pid not in meta or not name:
        return False
    m = meta[pid]
    if m.get('name'):
        return False
    m['name'] = name
    m['name_by'] = 'gemini'
    m['name_at'] = _now()
    _write(p, meta)
    root = os.path.dirname(db_folder) if kind == 'player' else db_folder
    _log({'kind': kind, 'space': space_for_folder(root) or '', 'sub': 'players' if kind == 'player' else '',
          'folder': os.path.abspath(db_folder), 'pid': pid, 'value': name, 'prev': '',
          'game': (info or {}).get('game', '')}, db_main)
    return True


def log_entries(db_main=None):
    out = []
    for p in sorted(glob.glob(os.path.join(folder(db_main), 'log_*.json'))):
        lst = _read(p, [])
        if isinstance(lst, list):
            out += [dict(e, _file=p) for e in lst if isinstance(e, dict)]
    return sorted(out, key=lambda e: e.get('at') or '')


def _name_folder(e, db_main=None):
    if e.get('space') == 'main':
        return os.path.join(db_main or paths.DB, e.get('sub') or '')
    f = e.get('folder') or ''
    return f if f and os.path.isdir(f) else None


def undo(since=None, kinds=None, db_main=None, log=print):
    """拿掉自動取的名字（since：'2026-12-12' 這天以後；kinds：alias／card／player）。回傳拿掉幾個"""
    n = 0
    ents = [e for e in log_entries(db_main) if not e.get('undone')
            and (not since or (e.get('at') or '') >= since) and (not kinds or e.get('kind') in kinds)]
    for e in reversed(ents):
        ok = False
        if e.get('kind') == 'alias':
            for p in _alias_files(db_main):
                d = _read(p, {})
                rec = (d.get(e['space']) or {}).get(e['label']) if isinstance(d, dict) else None
                if rec and rec.get('name') == e['value']:
                    del d[e['space']][e['label']]
                    _write(p, d)
                    ok = True
            _CACHE['sig'] = None
            what = f"{e['label']} → {e['value']}"
        else:
            f = _name_folder(e, db_main)
            what = f"{e.get('pid')}（{'投手卡' if e.get('kind') == 'card' else '玩家'}）"
            if f:
                p = os.path.join(f, 'pitchers.json')
                meta = _read(p, None)
                m = meta.get(e.get('pid')) if isinstance(meta, dict) else None
                if m is not None and m.get('name') == e['value'] and m.get('name_by') == 'gemini':
                    m['name'] = e.get('prev') or ''
                    for k in ('name_by', 'name_at'):
                        m.pop(k, None)
                    _write(p, meta)
                    ok = True
        if ok:
            n += 1
            log(f'拿掉：{what}')
        lst = _read(e['_file'], [])
        for x in lst:
            if x.get('at') == e.get('at') and x.get('kind') == e.get('kind') and x.get('value') == e.get('value') \
                    and x.get('label', x.get('pid')) == e.get('label', e.get('pid')):
                x['undone'] = _now()
        _write(e['_file'], lst)
    return n


def main(argv=None):
    """手動幫「新球種N」取正名（v2.0.72；Claude 看圖讀出來、只出現一次 Gemini 不取的那種）：
        python engine/labels.py add 新球種129=SO-橫掃球 新球種132=H-二縫 [--space main]
    寫進這台的別名檔（by＝manual），跟 Gemini 取的一樣可以 python engine/judge.py --undo --kind alias 拿掉。"""
    import argparse
    import sys
    ap = argparse.ArgumentParser(description='手動幫「新球種N」取正名')
    ap.add_argument('cmd', choices=['add'])
    ap.add_argument('pairs', nargs='+', help='新球種N=正名')
    ap.add_argument('--space', default='main', help='哪一個資料庫的編號（平常比賽＝main）')
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    n = 0
    for p in a.pairs:
        lab, _, name = p.partition('=')
        lab, name = lab.strip(), name.strip()
        ok = add_alias(a.space, lab, name, {'by': 'manual'})
        n += ok
        print(f"{lab} → {name}：{'寫好了' if ok else '沒寫（格式不對，或已經有正名）'}")
    return 0 if n else 1


if __name__ == '__main__':
    raise SystemExit(main())
