# -*- coding: utf-8 -*-
"""被打出去的球：落點（打到那一刻的藍圈）可不可靠、算進統計差多少、用路線猜球種準不準（12/11 使用者問：打出去的球、
尤其鏡頭停比較久的界外球，是不是也能知道進壘點）。只讀、只印報告，不改任何檔案。

    python tools/dev/contact_check.py [場次資料夾…] [--root 安裝版資料夾]

不給場次 → 重學用的全部場次（trainset.dirs()：這台的＋雲端 learned\\train 的副本，有 tracks_full 的）。
--root：這個檔放在安裝版外面（例如暫存資料夾）時，指到安裝版資料夾（用它的 engine\\ 和 local_settings.json）。

1. 落點可不可靠：從落點往回追藍圈（movement.path_of 同一套），藍圈跑到落點之後「停住」多久。
   有字卡的好壞球（落點＝◎，一定對）先看停住多久、停住的位置跟 ◎ 差幾像素；打出去的球照停住多久分：
   停住 ≥ STOP_SEC 秒＝藍圈有跑到本壘停下來（可靠）、沒停住（鏡頭切走或藍圈跟著球飛走）、只看到停住（沒看到跑過來）、追不到路線。再照界外／出局／上壘分。
2. 好球帶內 %（對手投的球，照球數群）：只算有字卡的（現在的做法）vs 再加上「可靠」的打出去的球。
3. 用路線猜球種：到達前 0.3／0.2／0.1 秒的位置減掉到達那一刻的位置（好球帶單位：路線的樣子，不含落點）＋左右打 → 同一張卡投過的其他球（字卡讀到球種的）kNN，
   拿有字卡的球一球一球考（每球只拿掉自己）：第一名、前兩名猜中幾 %。打出去的球也猜一次，列猜出來的球種分布。
"""
import argparse
import csv
import math
import os
import sys
from collections import Counter, defaultdict

STOP_SEC = 0.06        # 藍圈在落點停住至少這麼久＝有跑到本壘（影片每秒 30／60 格：2～4 格）
FEAT_T = (0.3, 0.2, 0.1, 0.0)
K = 7
MIN_CARD = 10          # 這張卡其他有字卡的球至少這麼多才猜


def _setup(root):
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, os.path.join(root, 'engine'))
    return root


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def stop_info(pts, final, movement):
    """往回追同一個圈 → (停住幾秒, 停住那幾格的中心離 final 幾像素, 有沒有移動的路線)；追不到 (None, None, False)"""
    seq, prev = [], final
    for t, rs in reversed(pts or []):
        if not rs:
            continue
        best = min(rs, key=lambda q: math.hypot(q[0] - prev[0], q[1] - prev[1]))
        if math.hypot(best[0] - prev[0], best[1] - prev[1]) > movement.JUMP:
            continue
        seq.append((t, best[0], best[1]))
        prev = (best[0], best[1])
    seq.reverse()
    if len(seq) < movement.MIN_PTS:
        return None, None, False
    k = len(seq)
    while k > 0 and math.hypot(seq[k - 1][1] - final[0], seq[k - 1][2] - final[1]) <= movement.STOP:
        k -= 1
    still = seq[k:]
    moving = k >= 4
    if not still:
        return 0.0, None, moving
    cx = sum(p[1] for p in still) / len(still)
    cy = sum(p[2] for p in still) / len(still)
    return still[-1][0] - still[0][0], math.hypot(cx - final[0], cy - final[1]), moving


def path_feat(r, d, movement):
    """路線的樣子：到達前 0.3／0.2／0.1 秒的位置減掉到達那一刻的位置（好球帶單位：多快、從哪個方向進來、怎麼彎）＋左右打。
    不放落點本身（投哪裡是投手選的，跟球種無關）。算不出來 None"""
    hand = movement._hand(r)
    fin = movement._final(r)
    if hand is None or fin is None or not d:
        return None
    p = movement.path_of(d.get('pts'), fin)
    if p is None:
        return None
    mv, ta = p
    end = movement.pos(mv, ta)
    if end is None:
        return None
    out = []
    for dt in FEAT_T[:-1]:
        q = movement.pos(mv, ta - dt)
        if q is None:
            return None
        out += [(q[0] - end[0]) / movement.ZW, (q[1] - end[1]) / movement.ZH]
    return out + [1.0 if hand == 'L' else 0.0]


def knn(feat, pool, k=K):
    """pool：[(特徵, 球種)] → [(球種, 分數)] 由高到低"""
    ds = sorted((sum((a - b) ** 2 for a, b in zip(feat, f)), n) for f, n in pool)[:k]
    votes = defaultdict(float)
    for d, n in ds:
        votes[n] += 1.0 / (math.sqrt(d) + 0.05)
    return sorted(votes.items(), key=lambda x: -x[1])


def pct(a, b):
    return f'{100 * a / b:.0f}%' if b else '—'


def run(games, log=print):
    import movement
    import outcome
    import predict
    import report
    try:
        import store
        ex = store.excluded()
    except Exception:
        ex = {}
    rows_all, tracks = [], {}
    for g in games:
        name = os.path.basename(g.rstrip('\\/'))
        try:
            with open(os.path.join(g, 'pitches.csv'), encoding='utf-8-sig') as f:
                rs = list(csv.DictReader(f))
        except OSError:
            continue
        tr = movement.load_full(g)
        for r in rs:
            r['_g'] = name
            r['game'] = r.get('game') or name
            r['_ex'] = any(name == k or name.startswith(k + '_') for k in ex)
        rs.sort(key=lambda r: (r['game'], int(_f(r.get('idx')) or 0)))
        by = defaultdict(list)
        for r in rs:
            by[r['game']].append(r)
        for x in by.values():
            outcome.label(x)
        for r in rs:
            try:
                tracks[(name, int(float(r.get('idx'))))] = tr.get(int(float(r.get('idx'))))
            except (TypeError, ValueError):
                pass
        rows_all += rs
    log(f'場次 {len(games)} 個、{len(rows_all)} 球（有整條藍圈路線的 {sum(1 for v in tracks.values() if v)} 球）')

    def trk(r):
        try:
            return tracks.get((r['_g'], int(float(r.get('idx')))))
        except (TypeError, ValueError):
            return None

    # ---- 1. 落點可不可靠
    ref = []
    for r in rows_all:
        if r.get('result') in ('STRIKE', 'BALL') and report.reliable_loc(r):
            fin, d = movement._final(r), trk(r)
            if fin and d:
                s, off, mv = stop_info(d.get('pts'), fin, movement)
                if s is not None:
                    ref.append((s, off, mv))
    if ref:
        st = sorted(x[0] for x in ref)
        ok = [x for x in ref if x[0] >= STOP_SEC]
        offs = sorted(x[1] for x in ok if x[1] is not None)
        log(f'\n1. 有字卡的好壞球 {len(ref)} 球（落點＝◎，一定對）：藍圈在落點停住 ≥{STOP_SEC} 秒的 {pct(len(ok), len(ref))}；'
            f'停住秒數中位數 {st[len(st) // 2]:.2f}；停住的位置離 ◎ 中位數 {offs[len(offs) // 2]:.1f} 像素、九成在 {offs[int(len(offs) * 0.9)]:.1f} 像素內'
            if offs else '')
    cat = defaultdict(Counter)
    reliable = set()
    vpos = defaultdict(list)
    for r in rows_all:
        if r.get('result') != 'CONTACT':
            continue
        oc = r.get('outcome') or '不知道'
        fin, d = movement._final(r), trk(r)
        if fin is None:
            c = '沒有落點'
        elif not d:
            c = '沒有整條路線'
        else:
            s, off, mv = stop_info(d.get('pts'), fin, movement)
            if s is None:
                c = '追不到路線'
            elif s >= STOP_SEC and mv:
                c = '停住（可靠）'
                reliable.add(id(r))
            elif mv:
                c = '沒停住'
            else:
                c = '只看到停住'
        cat[oc][c] += 1
        cat['全部'][c] += 1
        z = report.zone_uv(r)
        if z:
            vpos[c].append(z[1])
    kinds = ['停住（可靠）', '沒停住', '只看到停住', '追不到路線', '沒有整條路線', '沒有落點']
    name = {'foul': '界外', 'out': '出局', 'safe': '上壘', '不知道': '結果不知道', '全部': '全部'}
    log('   打出去的球（落點＝打到那一刻的藍圈）：')
    for oc in ('全部', 'foul', 'out', 'safe', '不知道'):
        c = cat.get(oc)
        if c:
            n = sum(c.values())
            log(f"   - {name[oc]} {n} 球：" + '、'.join(f'{k} {c[k]}（{pct(c[k], n)}）' for k in kinds if c[k]))
    if hasattr(movement, 'ring_fields'):      # v2.0.54 的判斷（看路線最後幾格自己擠在一起；比賽當下放寬到 6 像素），照來源分
        by = defaultdict(Counter)
        for r in rows_all:
            if r.get('result') != 'CONTACT':
                continue
            d = trk(r)
            src = '比賽當下' if d and d.get('live') else '直播'
            by[src]['n'] += 1
            by[src]['ok'] += movement.ring_fields(r, d).get('ring_ok') == '1'
        log('   - 2.0.54 的判斷（收集器、補資料用的）：' + '；'.join(f"{k} {v['n']} 球、停在本壘 {v['ok']}（{pct(v['ok'], v['n'])}）"
                                                       for k, v in by.items()))
    for k in kinds:
        v = sorted(vpos.get(k, []))
        if len(v) >= 10:
            log(f'   - {k}：落點上下（好球帶上緣 0、下緣 1）中位數 {v[len(v) // 2]:.2f}，'
                f'在 −0.5～1.5 之間 {pct(sum(1 for x in v if -0.5 <= x <= 1.5), len(v))}')

    # ---- 2. 好球帶內 %：現在（只算有字卡的）vs 加上可靠的打出去的球
    def inz(r):
        z = report.zone_uv(r)
        if not z:
            return None
        u, v, e = z[0], z[1], z[2]
        return -e <= u <= 1 + e and -e <= v <= 1 + e
    log('\n2. 對手投的球進好球帶的比例（俱樂部等不算的場次除外）：現在只算有字卡的 → 再加上「停住（可靠）」的打出去的球')
    grp = defaultdict(lambda: [0, 0, 0, 0, 0])     # 有字卡：球數、內；打出去可靠：球數、內；打出去全部
    for r in rows_all:
        if r['_ex'] or r.get('pitcher_side') not in ('opp', ''):
            continue
        g = predict.group(r.get('balls'), r.get('strikes'))
        if g is None:
            continue
        for key in (g, 'all'):
            if r.get('result') in ('STRIKE', 'BALL') and report.reliable_loc(r):
                y = inz(r)
                if y is not None:
                    grp[key][0] += 1
                    grp[key][1] += y
            elif r.get('result') == 'CONTACT':
                grp[key][4] += 1
                if id(r) in reliable:
                    y = inz(r)
                    if y is not None:
                        grp[key][2] += 1
                        grp[key][3] += y
    for key in ('all', 'first', 'ahead', 'even', 'behind', 'two', 'full'):
        a = grp.get(key)
        if not a or not a[0]:
            continue
        nm = '全部' if key == 'all' else predict.GROUP_NAME[key]
        log(f'   - {nm}：{pct(a[1], a[0])}（{a[0]} 球）→ {pct(a[1] + a[3], a[0] + a[2])}（{a[0] + a[2]} 球）；'
            f'打出去 {a[4]} 球、可靠 {a[2]} 球裡好球帶內 {pct(a[3], a[2])}')

    # ---- 3. 用路線猜球種
    pool = defaultdict(list)            # 卡 → [(特徵, 球種, row)]
    for r in rows_all:
        if r.get('result') in ('STRIKE', 'BALL') and r.get('pitch') and not r['pitch'].startswith('新球種') and r.get('pitcher_id'):
            f = path_feat(r, trk(r), movement)
            if f:
                pool[r['pitcher_id']].append((f, r['pitch'], r))
    n = t1 = t2 = base = 0
    for card, xs in pool.items():
        if len(xs) <= MIN_CARD:
            continue
        cnt = Counter(p for _, p, _ in xs)
        for i, (f, p, r) in enumerate(xs):
            others = [(ff, pp) for j, (ff, pp, _) in enumerate(xs) if j != i]
            top = [k for k, _ in knn(f, others)]
            c2 = cnt.copy()
            c2[p] -= 1
            base += c2.most_common(1)[0][0] == p
            n += 1
            t1 += bool(top) and top[0] == p
            t2 += p in top[:2]
    log(f'\n3. 用路線猜球種（同一張卡其他有字卡的球 kNN；這張卡其他球 >{MIN_CARD} 球才猜）：考 {n} 球，'
        f'第一名 {pct(t1, n)}、前兩名 {pct(t2, n)}（一律猜這張卡最常投的 {pct(base, n)}）')
    guess = Counter()
    m = 0
    for r in rows_all:
        if r.get('result') != 'CONTACT' or id(r) not in reliable:
            continue
        xs = pool.get(r.get('pitcher_id') or '')
        if not xs or len(xs) <= MIN_CARD:
            continue
        f = path_feat(r, trk(r), movement)
        if f is None:
            continue
        top = knn(f, [(ff, pp) for ff, pp, _ in xs])
        if top:
            guess[top[0][0]] += 1
            m += 1
    if m:
        log(f'   打出去而且可靠的球猜得出來 {m} 球：' + '、'.join(f'{k} {v}' for k, v in guess.most_common(10)))

    # ---- 4. 打到那一刻的藍圈是不是比較高（還沒到本壘）：你自己打擊（出手前看得到你的框）——
    # 打出去的球（藍圈停住的地方）vs 揮空的球（◎，一定對）離你的框中心多少（左右、上下；好球帶寬、高＝1，往右、往下為正）
    try:
        import guess as gmod
        import batbox
        dd = defaultdict(lambda: ([], []))
        for r in rows_all:
            if r['_ex'] or r.get('pitcher_side') not in ('opp', ''):
                continue
            mb = gmod.mybox(r)
            if not mb or mb[1] != 'pre':
                continue
            z = report.zone_uv(r)
            if not z:
                continue
            if r.get('result') == 'CONTACT' and id(r) in reliable:
                k = '打出去（藍圈）'
            elif r.get('result') == 'STRIKE' and report.reliable_loc(r) and batbox.swing_of(r) == '1':
                k = '揮空（◎）'
            else:
                continue
            dd[k][0].append(z[0] - mb[0][0])
            dd[k][1].append(z[1] - mb[0][1])
        if dd:
            log('\n4. 你打擊（出手前看得到你的框）：球離框中心（好球帶寬、高＝1；往右、往下為正）')
            for k, (du, dv) in dd.items():
                if len(du) >= 5:
                    du, dv = sorted(du), sorted(dv)
                    log(f'   - {k} {len(du)} 球：左右中位數 {du[len(du) // 2]:+.2f}、上下中位數 {dv[len(dv) // 2]:+.2f}'
                        f'（上下四分位 {dv[len(dv) // 4]:+.2f}～{dv[3 * len(dv) // 4]:+.2f}）')
            log('   （打出去的球上下中位數比揮空的明顯小（偏上）＝打到那一刻球還沒到本壘、藍圈比較高，要往下修）')
    except Exception as e:
        log(f'\n4. 沒算成：{e}')
    return {'ref': len(ref), 'cat': cat, 'grp': dict(grp), 'exam': (n, t1, t2, base), 'guess': guess}


def main(argv=None):
    ap = argparse.ArgumentParser(description='被打出去的球：落點可不可靠、算進統計差多少、用路線猜球種')
    ap.add_argument('games', nargs='*')
    ap.add_argument('--root', help='安裝版資料夾（這個檔放在安裝版外面時）')
    a = ap.parse_args(argv)
    _setup(a.root)
    games = a.games
    if not games:
        import trainset
        games = trainset.dirs()
    run(games)
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
