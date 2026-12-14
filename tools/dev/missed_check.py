# -*- coding: utf-8 -*-
"""漏球基準（P1-6，v2.0.64；只讀、只印）：同一場有比賽當下＋自己直播兩份時，兩邊對齊，看誰漏了哪幾球。

    python tools/dev/missed_check.py [--db 資料庫資料夾] [--video 直播場次資料夾…] [-v]
    python tools/dev/missed_check.py --jumps [--db 資料庫資料夾] [--video 場次資料夾…]

對齊跟 store.drop_video_dups 同一套（每球的結果＋球數試時間差）。同一球＝兩邊時間差不到 0.7 秒（被打出去的球 3 秒）、結果一樣。
只有直播有的球，前後球數證明比賽當下真的漏了（store.live_missed）才算「比賽當下漏的」；其他的可能是直播多記、讀錯或打席交界看不出來。
--jumps：沒有直播的場次也能估——同一個打席裡下一球的球數比推出來的多（例如 0-1 好球之後變 1-2）＝中間少了幾球（也可能是記分板讀錯）。
不改任何檔案；只有球數、結果、球種，沒有玩家 ID。

2026-12-14（12/5～12/10 桌機放大畫面、九場）：比賽當下 1,656 球、直播同一段時間 1,691 球；比賽當下漏的 24 球（壞球 23、好球 1），
多半是「好球之後的壞球」（壞球只有球在飛的時候有藍圈、落地變紅色 ⊗，桌機每秒 5 張常常剛好沒看到）→ 2.0.64 收集器看到 ⊗ 也補開一球。
"""
import argparse
import collections
import csv
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))


def _sorted(rows):
    import numpy as np
    import store
    t = store._times(rows)
    o = [i for i in np.argsort(t, kind='stable') if not np.isnan(t[i])]
    return [rows[i] for i in o], t[o]


def compare(live, video):
    """live、video：{場次: [球…]} → 每一對同一場的結果（list of dict）"""
    import numpy as np
    import store
    keys = {}
    key = lambda r: keys.setdefault((r.get('result'), str(r.get('balls')), str(r.get('strikes'))), len(keys))
    out = []
    for gv, rv0 in sorted(video.items()):
        rv, tv = _sorted(rv0)
        if len(rv) < 10:
            continue
        kv = np.array([key(r) for r in rv])
        for gl, rl0 in sorted(live.items()):
            rl, tl = _sorted(rl0)
            if len(rl) < 10 or tl.min() > tv.max() + 120 or tl.max() < tv.min() - 120:
                continue
            kl = np.array([key(r) for r in rl])
            off, n = store._align(tl, kl, tv, kv, np.arange(-90.0, 90.0, 0.25), store.DUP_TOL)
            off, n = store._align(tl, kl, tv, kv, np.arange(off - 0.3, off + 0.3, 0.02), 0.5)
            if n < max(10, 0.5 * min(len(rl), len(rv))):
                continue
            q = tl + off
            lo, hi = max(q.min(), tv.min()) - 3, min(q.max(), tv.max()) + 3      # 兩邊都有在記的那段
            used_v, live_only = set(), []
            for i, (r, t) in enumerate(zip(rl, q)):
                if not lo <= t <= hi:
                    continue
                tol = store.DUP_TOL_CONTACT if r.get('result') == 'CONTACT' else store.DUP_TOL
                cand = [j for j in np.nonzero(np.abs(tv - t) < tol)[0] if j not in used_v and rv[j].get('result') == r.get('result')]
                if cand:
                    used_v.add(min(cand, key=lambda j: abs(tv[j] - t)))
                else:
                    live_only.append(i)
            video_only, missed = [], []
            for j, t in enumerate(tv):
                if not lo <= t <= hi or j in used_v:
                    continue
                video_only.append(j)
                i = int(np.searchsorted(q, t))
                if 0 < i < len(rl) and store.live_missed(rl[i - 1], rv[j], rl[i]):
                    missed.append(j)
            out.append({'live_game': gl, 'video_game': gv, 'offset': round(float(off), 2),
                        'n_live': int(sum(lo <= t <= hi for t in q)), 'n_video': int(sum(lo <= t <= hi for t in tv)),
                        'live_only': [(float(q[i]), rl[i]) for i in live_only],
                        'video_only': [(float(tv[j]), rv[j]) for j in video_only],
                        'missed': [(float(tv[j]), rv[j], rv[j - 1].get('result') if j else '') for j in missed],
                        't0': float(q.min())})
    return out


def jumps(rows):
    """同一個打席裡球數跳過幾球（壞球、好球分開）→ (看了幾對, 少的壞球, 少的好球)"""
    rows, _ = _sorted(rows)
    n = mb = ms = 0
    for a, b in zip(rows, rows[1:]):
        try:
            ba, sa, oa = int(a['balls']), int(a['strikes']), int(a['outs'])
            bb, sb, ob = int(b['balls']), int(b['strikes']), int(b['outs'])
        except (KeyError, TypeError, ValueError):
            continue
        if (a.get('inning'), a.get('half'), oa) != (b.get('inning'), b.get('half'), ob):
            continue
        eb, es = ba + (a.get('result') == 'BALL'), sa + (a.get('result') == 'STRIKE')
        if a.get('result') == 'CONTACT':
            es = min(2, sa + 1)            # 界外：兩好球之後不加
        if eb >= 4 or es >= 3 or ((bb, sb) == (0, 0) and (eb, es) != (0, 0)):
            continue                       # 四壞、三振、新的打席
        n += 1
        mb += max(0, bb - eb)
        ms += max(0, sb - es) if not (a.get('result') == 'CONTACT' and sb == sa) else 0
    return n, mb, ms


def _load(db, video_dirs):
    live, video = collections.defaultdict(list), collections.defaultdict(list)
    p = os.path.join(db, 'all_pitches.csv')
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if str(r.get('game') or '').startswith('bbo_') and None not in r:
                    live[r['game']].append(r)
    if video_dirs:
        for g in video_dirs:
            name = os.path.basename(g.rstrip('\\/'))
            if name in live or any(k.startswith(name + '_') for k in live):
                continue                  # 這個資料夾是比賽當下的（雲端 learned\train 兩種都有）
            with open(os.path.join(g, 'pitches.csv'), encoding='utf-8-sig') as f:
                video[name] = list(csv.DictReader(f))
    else:
        import store
        _, vrows, _ = store._read_files(db)
        for r in vrows:
            if r.get('source') == 'video_own':
                video[r['game']].append(r)
    return live, video


def _row(r):
    return f"{r.get('inning', '')}{r.get('half', '')} {r.get('balls')}-{r.get('strikes')}-{r.get('outs')} {r.get('result', ''):7s} {r.get('pitch', '')}"


def main(argv=None):
    ap = argparse.ArgumentParser(description='漏球基準：比賽當下 vs 直播')
    ap.add_argument('--db', help='資料庫資料夾（預設：平常比賽的）')
    ap.add_argument('--video', nargs='*', help='直播場次資料夾（有 pitches.csv；不給就用資料庫裡的直播）')
    ap.add_argument('--jumps', action='store_true', help='每一場（不用直播）照球數估漏了幾球')
    ap.add_argument('-v', action='store_true', help='列出每一球')
    a = ap.parse_args(argv)
    if a.db is None:
        import paths
        a.db = paths.DB
    vdirs = []
    for v in a.video or []:
        vdirs += [d for d in sorted(glob.glob(v)) if os.path.exists(os.path.join(d, 'pitches.csv'))]
    live, video = _load(a.db, vdirs)
    if a.jumps:
        print('場次｜球數｜同一個打席的下一球｜少的壞球、好球｜估計漏了')
        tot = [0, 0, 0, 0]
        for name, rows in sorted(list(live.items()) + [('直播 ' + k, v) for k, v in video.items()]):
            n, mb, ms = jumps(rows)
            print(f'{name}｜{len(rows)}｜{n}｜{mb}、{ms}｜{100 * (mb + ms) / max(1, len(rows)):.1f}%')
            tot = [tot[0] + len(rows), tot[1] + n, tot[2] + mb, tot[3] + ms]
        print(f'合計｜{tot[0]}｜{tot[1]}｜{tot[2]}、{tot[3]}｜{100 * (tot[2] + tot[3]) / max(1, tot[0]):.1f}%')
        return 0
    res = compare(live, video)
    if not res:
        print('沒有同一場有比賽當下＋直播兩份的。')
        return 0
    tot = collections.Counter()
    prev = collections.Counter()
    for d in res:
        k = collections.Counter(r.get('result') for _, r, _ in d['missed'])
        print(f"{d['live_game']}／直播 {d['video_game']}（晚 {d['offset']:.1f} 秒）：比賽當下 {d['n_live']} 球、直播 {d['n_video']} 球｜"
              f"只有直播 {len(d['video_only'])}（比賽當下漏的 {len(d['missed'])}：壞球 {k['BALL']}、好球 {k['STRIKE']}）｜只有比賽當下 {len(d['live_only'])}")
        tot.update(n_live=d['n_live'], n_video=d['n_video'], video_only=len(d['video_only']), missed=len(d['missed']),
                   live_only=len(d['live_only']), ball=k['BALL'], strike=k['STRIKE'])
        prev.update(f'{p or "?"}→{r.get("result")}' for _, r, p in d['missed'])
        if a.v:
            for t, r, p in d['missed']:
                print(f"   {t - d['t0']:7.1f}s 比賽當下漏的：{_row(r)}（前一球 {p}）")
            for t, r in d['video_only']:
                if not any(r is m for _, m, _ in d['missed']):
                    print(f"   {t - d['t0']:7.1f}s 只有直播（看不出來誰對）：{_row(r)}")
            for t, r in d['live_only']:
                print(f"   {t - d['t0']:7.1f}s 只有比賽當下：{_row(r)}")
    print(f"合計 {len(res)} 場：比賽當下 {tot['n_live']} 球、直播同一段 {tot['n_video']} 球；只有直播 {tot['video_only']} 球，"
          f"其中比賽當下漏的 {tot['missed']} 球（壞球 {tot['ball']}、好球 {tot['strike']}，{100 * tot['missed'] / max(1, tot['n_live'] + tot['missed']):.1f}%）；"
          f"只有比賽當下 {tot['live_only']} 球")
    if prev:
        print('比賽當下漏的球（前一球→這球）：' + '、'.join(f'{k} {v}' for k, v in prev.most_common()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
