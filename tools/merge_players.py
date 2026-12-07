# -*- coding: utf-8 -*-
"""整理玩家資料庫：把「同一個人被建成好幾個玩家編號」合併回一個。

2.0.11 以前桌機（Windows 放大 1.75 倍）讀隊伍欄有問題，同一個人會一直被當成新玩家
（12/5 兩場：KDBear 被建了 100 多個編號，隊友也被拆成 2～3 個）。2.0.12 修好了讀法，這個工具把已經拆開的合回來。

用法（先關掉收集器；資料庫在雲端時，另一台電腦也不要開著）：
  python tools/merge_players.py            只列出會怎麼合併，不改任何東西
  python tools/merge_players.py --apply    真的合併（先備份）
  python tools/merge_players.py --undo     回復到最近一次合併之前

怎麼判斷是同一個人（都是「名字的樣子」，不讀中文）：
  - 一般比法 ≥ 0.85（跟收集器認人一樣），或模糊比法夠像（跟收集器的 SOFT_* 一樣：≥0.93、贏第二名 0.05、一般比法 ≥0.65）
  - 而且兩個編號從來沒有同時出現：同一球一個投一個打、或同一場在不同位置（1P、2P…）→ 一定是不同人，不合
合併到編號最小的那個（最早建的、有取名字的優先）；被合併的名字樣子存成它的另一個樣板（最多 MAX_ALTS 個）。
all_pitches.csv 裡的 pitcher_player／batter_player 一起改。備份在 db\\players\\_merged_<時間>\\。
"""
import csv
import json
import os
import shutil
import sys
import time

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import paths  # noqa: E402
import pitcherdb as P  # noqa: E402


def _read_mask(folder, name):
    p = os.path.join(folder, 'pitchers', name)
    if not os.path.exists(p):
        return None
    m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    return None if m is None else (m > 127).astype(np.float32)


def _score(a, b, blur):
    pa = np.pad(a, 3)
    if blur:
        pa = cv2.GaussianBlur(pa, (0, 0), P.SOFT_SIGMA)
        b = cv2.GaussianBlur(b, (0, 0), P.SOFT_SIGMA)
    if pa.shape[0] < b.shape[0] or pa.shape[1] < b.shape[1] or b.std() == 0:
        return 0.0
    return float(cv2.matchTemplate(pa, b, cv2.TM_CCOEFF_NORMED).max())


def conflicts(all_pitches):
    """一定是不同人的編號對：同一球一投一打；同一場不同位置"""
    bad = set()
    slot = {}
    if not os.path.exists(all_pitches):
        return bad
    with open(all_pitches, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            a, b = r.get('pitcher_player', ''), r.get('batter_player', '')
            if a.startswith('U') and b.startswith('U') and a != b:
                bad.add(frozenset((a, b)))
            for who, s in ((a, r.get('pitcher_slot', '')), (b, r.get('batter_slot', ''))):
                if who.startswith('U') and s:
                    slot.setdefault(r.get('game', ''), {}).setdefault(who, set()).add(s)
    for g, d in slot.items():
        ids = list(d)
        for i, x in enumerate(ids):
            for y in ids[i + 1:]:
                if not (d[x] & d[y]):
                    bad.add(frozenset((x, y)))
    return bad


def plan(db_folder):
    pf = os.path.join(db_folder, 'players')
    with open(os.path.join(pf, 'pitchers.json'), encoding='utf-8') as f:
        meta = json.load(f)
    masks = {k: _read_mask(pf, f'{k}_mask.png') for k in sorted(meta)}
    masks = {k: v for k, v in masks.items() if v is not None and v.sum() >= 20}
    bad = conflicts(os.path.join(db_folder, 'all_pitches.csv'))
    ids = sorted(masks)
    raw = {}
    for a in ids:
        for b in ids:
            if a < b:
                raw[(a, b)] = max(_score(masks[a], masks[b], False), _score(masks[b], masks[a], False))
    same = set()
    for (a, b), s in raw.items():
        if s >= P.MATCH:
            same.add((a, b))
    # 模糊比法：對每個編號找最像的；夠像、贏第二名夠多、一般比法也不太低才算
    for a in ids:
        sc = []
        for b in ids:
            if b == a:
                continue
            r = raw[(min(a, b), max(a, b))]
            if r < P.SOFT_RAW - 0.15:
                continue
            sc.append((max(_score(masks[a], masks[b], True), _score(masks[b], masks[a], True)), b, r))
        sc.sort(reverse=True)
        if not sc:
            continue
        top, b, r = sc[0]
        # 第二名如果跟第一名本來就是同一個人（一般比法 ≥0.85），不算對手
        second = next((s for s, c, _ in sc[1:] if (min(b, c), max(b, c)) not in same), 0.0)
        if top >= P.SOFT_MATCH and top - second >= P.SOFT_MARGIN and r >= P.SOFT_RAW:
            same.add((min(a, b), max(a, b)))
    par = {k: k for k in ids}

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    blocked = []
    for a, b in sorted(same):
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        ga = [k for k in ids if find(k) == ra]
        gb = [k for k in ids if find(k) == rb]
        clash = [(x, y) for x in ga for y in gb if frozenset((x, y)) in bad]
        if clash:
            blocked.append((a, b, clash[0]))
            continue
        par[max(ra, rb)] = min(ra, rb)
    groups = {}
    for k in ids:
        groups.setdefault(find(k), []).append(k)
    merges = []
    for g in groups.values():
        if len(g) < 2:
            continue
        named = [k for k in g if meta[k].get('name')]
        target = min(named) if named else min(g)
        merges.append((target, sorted(k for k in g if k != target)))
    return meta, masks, sorted(merges), blocked


def apply(db_folder, meta, masks, merges):
    pf = os.path.join(db_folder, 'players')
    stamp = time.strftime('%Y%m%d_%H%M%S')
    bk = os.path.join(pf, f'_merged_{stamp}')
    os.makedirs(os.path.join(bk, 'pitchers'))
    shutil.copy(os.path.join(pf, 'pitchers.json'), os.path.join(bk, 'pitchers.json'))
    ap = os.path.join(db_folder, 'all_pitches.csv')
    if os.path.exists(ap):
        shutil.copy(ap, os.path.join(bk, 'all_pitches.csv'))
    mapping = {}
    for target, others in merges:
        # 另外存的樣子：從被合併的裡面挑跟現有樣子最不像的（不同電腦／解析度），最多 MAX_ALTS 個
        have = [masks[target]]
        n_alt = 0
        while os.path.exists(os.path.join(pf, 'pitchers', f'{target}_alt{n_alt + 1}_mask.png')):
            n_alt += 1
            have.append(_read_mask(pf, f'{target}_alt{n_alt}_mask.png'))
        cand = list(others)
        while n_alt < P.MAX_ALTS and cand:
            best = max(cand, key=lambda k: -max(_score(masks[k], h, False) for h in have))
            if max(_score(masks[best], h, False) for h in have) >= 0.97:
                break   # 剩下的都跟現有樣子幾乎一樣，不用再存
            n_alt += 1
            m = (masks[best] > 0).astype(np.uint8)
            cv2.imencode('.png', m * 255)[1].tofile(os.path.join(pf, 'pitchers', f'{target}_alt{n_alt}_mask.png'))
            meta[target].setdefault('alts', []).append(f'合併 {stamp}（{best}）')
            have.append(masks[best])
            cand.remove(best)
        t = meta[target]
        for k in others:
            mapping[k] = target
            o = meta.pop(k)
            t['pitches'] = int(t.get('pitches', 0)) + int(o.get('pitches', 0))
            t['games'] = sorted(set(t.get('games', [])) | set(o.get('games', [])))
            t.setdefault('merged_from', []).append(k)
            for suf in ('_mask.png', '_bar.png'):
                p = os.path.join(pf, 'pitchers', k + suf)
                if os.path.exists(p):
                    shutil.move(p, os.path.join(bk, 'pitchers', k + suf))
    with open(os.path.join(pf, 'pitchers.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    changed = 0
    if os.path.exists(ap):
        with open(ap, encoding='utf-8-sig') as f:
            rd = csv.DictReader(f)
            fields = rd.fieldnames
            rows = list(rd)
        for r in rows:
            for c in ('pitcher_player', 'batter_player'):
                if r.get(c) in mapping:
                    r[c] = mapping[r[c]]
                    changed += 1
        tmp = ap + '.tmp'
        with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, ap)
    with open(os.path.join(bk, 'merge_log.json'), 'w', encoding='utf-8') as f:
        json.dump({'time': stamp, 'mapping': mapping, 'all_pitches_changed': changed}, f, ensure_ascii=False, indent=1)
    paths.stamp_db(db_folder)
    try:
        from dbreport import make_db_report
        make_db_report(db_folder)
    except Exception as e:   # 報告寫不出來不影響合併
        print(f'（資料庫報告沒更新：{e}，下次打一場或重新整理就會更新）')
    return bk, mapping, changed


def undo(db_folder):
    pf = os.path.join(db_folder, 'players')
    bks = sorted(d for d in os.listdir(pf) if d.startswith('_merged_'))
    if not bks:
        print('沒有合併過，不用回復')
        return 1
    bk = os.path.join(pf, bks[-1])
    with open(os.path.join(bk, 'merge_log.json'), encoding='utf-8') as f:
        log = json.load(f)
    for fn in os.listdir(os.path.join(bk, 'pitchers')):
        shutil.move(os.path.join(bk, 'pitchers', fn), os.path.join(pf, 'pitchers', fn))
    with open(os.path.join(bk, 'pitchers.json'), encoding='utf-8') as f:
        old = json.load(f)
    # 合併時新加的「另一個樣子」也拿掉（old 裡沒有記錄的 alt 檔）
    for target in set(log['mapping'].values()):
        n_old = len(old.get(target, {}).get('alts', []))
        n = 1
        while True:
            p = os.path.join(pf, 'pitchers', f'{target}_alt{n}_mask.png')
            if not os.path.exists(p):
                break
            if n > n_old:
                os.remove(p)
            n += 1
    shutil.copy(os.path.join(bk, 'pitchers.json'), os.path.join(pf, 'pitchers.json'))
    if os.path.exists(os.path.join(bk, 'all_pitches.csv')):
        shutil.copy(os.path.join(bk, 'all_pitches.csv'), os.path.join(db_folder, 'all_pitches.csv'))
    shutil.rmtree(bk)
    paths.stamp_db(db_folder)
    try:
        from dbreport import make_db_report
        make_db_report(db_folder)
    except Exception as e:
        print(f'（資料庫報告沒更新：{e}）')
    print(f'已回復到 {log["time"]} 合併之前（{len(log["mapping"])} 個編號放回去）')
    return 0


def main(argv):
    db_folder = paths.DB
    print(f'玩家資料庫：{os.path.join(db_folder, "players")}')
    if '--undo' in argv:
        return undo(db_folder)
    meta, masks, merges, blocked = plan(db_folder)
    if not merges:
        print('沒有找到重複的玩家，不用整理')
        return 0
    total = sum(len(o) for _, o in merges)
    print(f'找到 {len(merges)} 個人被拆成好幾個編號，共 {total} 個編號會合併：')
    for target, others in merges:
        name = meta[target].get('name') or '（沒取名字）'
        show = '、'.join(others[:8]) + (f' …等 {len(others)} 個' if len(others) > 8 else '')
        print(f'  {target} {name} ← {show}')
    for a, b, (x, y) in blocked:
        print(f'  （{a} 跟 {b} 很像但不合併：{x}、{y} 同一球或同一場不同位置出現過，是不同人）')
    if '--apply' not in argv:
        print('\n這次只有列出來，沒有改任何東西。確定要合併就加 --apply 再跑一次。')
        return 0
    bk, mapping, changed = apply(db_folder, meta, masks, merges)
    print(f'\n合併好了：{len(mapping)} 個編號，all_pitches.csv 改了 {changed} 格。備份在 {bk}')
    print('要回復：python tools/merge_players.py --undo')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main(sys.argv[1:]))
