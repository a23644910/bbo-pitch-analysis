# -*- coding: utf-8 -*-
"""整理玩家資料庫：把「同一個人被建成好幾個玩家編號」合併回一個。

2.0.11 以前桌機（Windows 放大 1.75 倍）讀隊伍欄有問題，同一個人會一直被當成新玩家
（12/5 兩場：KDBear 被建了 100 多個編號，隊友也被拆成 2～3 個）。2.0.12 修好了讀法，這個工具把已經拆開的合回來。
2.0.30 起也整理 1v1 記分板的玩家（players1v1\\，S 編號）：2.0.29 以前桌機上打擊那一方的名字（藍底）跟投球時（黑底）
字形不一樣，同一個人被拆成兩個（12/10 KDBear：S0009、S0011 ＝ S0002）；糊掉的「Away Team／Home Team」也被當成玩家（S0007、S0008）。
1v1 的名字樣子用名字條圖（<id>_bar.png）照現在的讀法重做再比（sbnames.mask_from_bar）。

用法（先關掉收集器；資料庫在雲端時，另一台電腦也不要開著）：
  python tools/merge_players.py            只列出會怎麼合併，不改任何東西
  python tools/merge_players.py --apply    真的合併（先備份）
  python tools/merge_players.py --undo     回復到最近一次合併之前

怎麼判斷是同一個人（都是「名字的樣子」，不讀中文）：
  - 一般比法 ≥ 0.85（跟收集器認人一樣），或模糊比法夠像（跟收集器的 SOFT_* 一樣：≥0.93、贏第二名 0.05、一般比法 ≥0.65）
  - 而且兩個編號從來沒有同時出現：同一球一個投一個打、或同一場在不同位置（1P、2P…）→ 一定是不同人，不合
  - 1v1（S 編號）：同一場一個在客隊那行、一個在主隊那行 → 不同人
合併到編號最小的那個（最早建的、有取名字的優先）；被合併的名字樣子存成它的另一個樣板（最多 MAX_ALTS 個）。
all_pitches.csv 裡的 pitcher_player／batter_player 一起改。備份在 db\\players\\_merged_<時間>\\（1v1 在 db\\players1v1\\_merged_<時間>\\）。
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
import sbnames  # noqa: E402

# (資料夾, 編號開頭, 說明)
SUBS = (('players', 'U', '2v2 隊伍欄'), ('players1v1', 'S', '1v1 記分板'))


def _read_mask(folder, name):
    p = os.path.join(folder, 'pitchers', name)
    if not os.path.exists(p):
        return None
    m = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
    return None if m is None else (m > 127).astype(np.float32)


def _ref_mask(folder, pid, prefix):
    """比對用的名字樣子：1v1 有名字條圖就照現在的讀法重做（舊的 _mask.png 是舊讀法做的）"""
    if prefix == 'S':
        p = os.path.join(folder, 'pitchers', f'{pid}_bar.png')
        if os.path.exists(p):
            m = sbnames.mask_from_bar(cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR))
            if m is not None and m.sum() >= 20:
                return m.astype(np.float32)
    return _read_mask(folder, f'{pid}_mask.png')


def _score(a, b, blur):
    pa = np.pad(a, 3)
    if blur:
        pa = cv2.GaussianBlur(pa, (0, 0), P.SOFT_SIGMA)
        b = cv2.GaussianBlur(b, (0, 0), P.SOFT_SIGMA)
    if pa.shape[0] < b.shape[0] or pa.shape[1] < b.shape[1] or b.std() == 0:
        return 0.0
    return float(cv2.matchTemplate(pa, b, cv2.TM_CCOEFF_NORMED).max())


def conflicts(all_pitches, prefix='U'):
    """一定是不同人的編號對：同一球一投一打；同一場不同位置（2v2：1P、2P…；1v1：客隊那行、主隊那行）"""
    bad = set()
    slot = {}
    if not os.path.exists(all_pitches):
        return bad
    other = {'away': 'home', 'home': 'away'}
    with open(all_pitches, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            a, b = r.get('pitcher_player', ''), r.get('batter_player', '')
            if a.startswith(prefix) and b.startswith(prefix) and a != b:
                bad.add(frozenset((a, b)))
            if prefix == 'S':
                bat = r.get('batting', '')
                pos = ((a, other.get(bat, '')), (b, bat if bat in other else ''))
            else:
                pos = ((a, r.get('pitcher_slot', '')), (b, r.get('batter_slot', '')))
            for who, s in pos:
                if who.startswith(prefix) and s:
                    slot.setdefault(r.get('game', ''), {}).setdefault(who, set()).add(s)
    for g, d in slot.items():
        ids = list(d)
        for i, x in enumerate(ids):
            for y in ids[i + 1:]:
                if not (d[x] & d[y]):
                    bad.add(frozenset((x, y)))
    return bad


def plan(db_folder, sub='players', prefix='U'):
    pf = os.path.join(db_folder, sub)
    mp = os.path.join(pf, 'pitchers.json')
    if not os.path.exists(mp):
        return {}, {}, [], []
    with open(mp, encoding='utf-8') as f:
        meta = json.load(f)
    masks = {k: _ref_mask(pf, k, prefix) for k in sorted(meta)}
    masks = {k: v for k, v in masks.items() if v is not None and v.sum() >= 20}
    bad = conflicts(os.path.join(db_folder, 'all_pitches.csv'), prefix)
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


def _save_alts(pf, meta, masks, target, others, stamp):
    """另外存的樣子：從被合併的裡面挑跟現有樣子最不像的（不同電腦／解析度），最多 MAX_ALTS 個"""
    have = [masks[target]]
    n_alt = 0
    while os.path.exists(os.path.join(pf, 'pitchers', f'{target}_alt{n_alt + 1}_mask.png')):
        n_alt += 1
        have.append(_read_mask(pf, f'{target}_alt{n_alt}_mask.png'))
    cand = [k for k in others if k in masks]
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


def apply(db_folder, jobs):
    """jobs：[(資料夾, meta, masks, merges)]（2v2、1v1 一起整理，同一個時間戳記、all_pitches.csv 只寫一次）"""
    stamp = time.strftime('%Y%m%d_%H%M%S')
    ap = os.path.join(db_folder, 'all_pitches.csv')
    mapping, bks, per_sub = {}, [], {}
    for sub, meta, masks, merges in jobs:
        if not merges:
            continue
        pf = os.path.join(db_folder, sub)
        bk = os.path.join(pf, f'_merged_{stamp}')
        os.makedirs(os.path.join(bk, 'pitchers'))
        bks.append(bk)
        shutil.copy(os.path.join(pf, 'pitchers.json'), os.path.join(bk, 'pitchers.json'))
        if os.path.exists(ap):
            shutil.copy(ap, os.path.join(bk, 'all_pitches.csv'))
        sub_map = {}
        for target, others in merges:
            _save_alts(pf, meta, masks, target, others, stamp)
            t = meta[target]
            for k in others:
                sub_map[k] = target
                o = meta.pop(k)
                t['pitches'] = int(t.get('pitches', 0)) + int(o.get('pitches', 0))
                t['games'] = sorted(set(t.get('games', [])) | set(o.get('games', [])))
                t.setdefault('merged_from', []).append(k)
                for suf in ('_mask.png', '_bar.png'):
                    p = os.path.join(pf, 'pitchers', k + suf)
                    if os.path.exists(p):
                        shutil.move(p, os.path.join(bk, 'pitchers', k + suf))
        tmp = os.path.join(pf, 'pitchers.json.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(meta, f, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(pf, 'pitchers.json'))
        mapping.update(sub_map)
        per_sub[bk] = sub_map
    changed = {bk: 0 for bk in bks}
    if os.path.exists(ap) and mapping:
        head, rows, bad = P.read_all_pitches(ap)
        for r in rows:
            for c in ('pitcher_player', 'batter_player'):
                if r.get(c) in mapping:
                    for bk, sm in per_sub.items():
                        if r[c] in sm:
                            changed[bk] += 1
                    r[c] = mapping[r[c]]
        P.write_csv_atomic(ap, head, rows)
    for bk in bks:
        with open(os.path.join(bk, 'merge_log.json'), 'w', encoding='utf-8') as f:
            json.dump({'time': stamp, 'mapping': per_sub[bk], 'all_pitches_changed': changed[bk]}, f,
                      ensure_ascii=False, indent=1)
    paths.stamp_db(db_folder)
    try:
        from dbreport import make_db_report
        make_db_report(db_folder)
    except Exception as e:   # 報告寫不出來不影響合併
        print(f'（資料庫報告沒更新：{e}，下次打一場或重新整理就會更新）')
    return bks, mapping, sum(changed.values())


def undo(db_folder):
    """回復到最近一次整理之前（2v2、1v1 同一次整理的一起回復）"""
    found = []
    for sub, _, _ in SUBS:
        pf = os.path.join(db_folder, sub)
        if os.path.isdir(pf):
            found += [(d, sub) for d in os.listdir(pf) if d.startswith('_merged_')]
    if not found:
        print('沒有合併過，不用回復')
        return 1
    last = max(d for d, _ in found)
    n = 0
    for d, sub in found:
        if d != last:
            continue
        pf = os.path.join(db_folder, sub)
        bk = os.path.join(pf, d)
        with open(os.path.join(bk, 'merge_log.json'), encoding='utf-8') as f:
            log = json.load(f)
        for fn in os.listdir(os.path.join(bk, 'pitchers')):
            shutil.move(os.path.join(bk, 'pitchers', fn), os.path.join(pf, 'pitchers', fn))
        with open(os.path.join(bk, 'pitchers.json'), encoding='utf-8') as f:
            old = json.load(f)
        # 合併時新加的「另一個樣子」也拿掉（old 裡沒有記錄的 alt 檔）
        for target in set(log['mapping'].values()):
            n_old = len(old.get(target, {}).get('alts', []))
            k = 1
            while True:
                p = os.path.join(pf, 'pitchers', f'{target}_alt{k}_mask.png')
                if not os.path.exists(p):
                    break
                if k > n_old:
                    os.remove(p)
                k += 1
        shutil.copy(os.path.join(bk, 'pitchers.json'), os.path.join(pf, 'pitchers.json'))
        if os.path.exists(os.path.join(bk, 'all_pitches.csv')):
            shutil.copy(os.path.join(bk, 'all_pitches.csv'), os.path.join(db_folder, 'all_pitches.csv'))
        shutil.rmtree(bk)
        n += len(log['mapping'])
    paths.stamp_db(db_folder)
    try:
        from dbreport import make_db_report
        make_db_report(db_folder)
    except Exception as e:
        print(f'（資料庫報告沒更新：{e}）')
    print(f'已回復到 {last[len("_merged_"):]} 合併之前（{n} 個編號放回去）')
    return 0


def main(argv):
    db_folder = paths.DB
    print(f'玩家資料庫：{db_folder}')
    if '--undo' in argv:
        return undo(db_folder)
    jobs, total = [], 0
    for sub, prefix, label in SUBS:
        meta, masks, merges, blocked = plan(db_folder, sub, prefix)
        jobs.append((sub, meta, masks, merges))
        if not merges:
            if meta:
                print(f'{label}（{prefix} 編號）：沒有重複的玩家')
            continue
        n = sum(len(o) for _, o in merges)
        total += n
        print(f'{label}（{prefix} 編號）：{len(merges)} 個人被拆成好幾個編號，共 {n} 個編號會合併：')
        for target, others in merges:
            name = meta[target].get('name') or '（沒取名字）'
            show = '、'.join(others[:8]) + (f' …等 {len(others)} 個' if len(others) > 8 else '')
            print(f'  {target} {name} ← {show}')
        for a, b, (x, y) in blocked:
            print(f'  （{a} 跟 {b} 很像但不合併：{x}、{y} 同一球或同一場不同位置出現過，是不同人）')
    if not total:
        print('沒有找到重複的玩家，不用整理')
        return 0
    if '--apply' not in argv:
        print('\n這次只有列出來，沒有改任何東西。確定要合併就加 --apply 再跑一次。')
        return 0
    bks, mapping, changed = apply(db_folder, jobs)
    print(f'\n合併好了：{len(mapping)} 個編號，all_pitches.csv 改了 {changed} 格。備份在 ' + '、'.join(bks))
    print('要回復：python tools/merge_players.py --undo')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main(sys.argv[1:]))
