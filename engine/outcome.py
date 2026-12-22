# -*- coding: utf-8 -*-
"""每一球的結果（v2.0.45，自我學習第 1 步）：從下一球的局數、出局數、球數、比分推這一球之後發生什麼事。

字卡只寫 STRIKE／BALL，被打出去的球沒有字卡 → 要知道「打出去之後是出局還是上壘」只能看下一球：
- 打出去（CONTACT）：
  - 下一球還是同一個打者、出局數一樣、好球數一樣或 +1、壞球數一樣 → foul（界外）
  - 出局數變多，或換半局了 → out
  - 下一球是新的打席（球數 0-0）、出局數一樣 → safe（安打、失誤都算）
- 好球（STRIKE）兩好球後、下一球是新的打席 → strikeout；壞球（BALL）三壞球後 → walk
- 比分變了 → runs（這一球之後得了幾分）
下一球讀不到、換場、資料接不起來就留空（不亂猜）。
- v2.0.78（使用者 12/21：最終要知道打出去是安打還是全壘打）：上壘（safe）的球再分一壘／二壘／三壘安打、全壘打（hit：
  1B／2B／3B／HR），看這一球和下一球的壘包（bases，2.0.77 起每一球都記）＋得分；壘包讀不到、人數對不上就留空。

    outcome.label(rows)    # rows 照場次、idx 排好；每一球寫 outcome、runs、hit（回傳寫了幾球）
"""
from collections import Counter

FIELDS = ('outcome', 'runs', 'hit')
HIT_KINDS = ('1B', '2B', '3B', 'HR')
HIT_NAME = {'1B': '一壘安打', '2B': '二壘安打', '3B': '三壘安打', 'HR': '全壘打'}


def _i(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _batter(r):
    return r.get('batter_u') or r.get('batter_player') or r.get('batter_slot') or ''


def _score(r):
    a, h = _i(r.get('score_away')), _i(r.get('score_home'))
    return None if a is None or h is None else a + h


def _half(r):
    return (str(r.get('inning') or ''), str(r.get('half') or ''))


def one(r, n):
    """這一球 r、下一球 n（同一場）→ (結果, 得分) ；推不出來 ('', None)"""
    if n is None:
        return '', None
    b0, s0, o0 = _i(r.get('balls')), _i(r.get('strikes')), _i(r.get('outs'))
    b1, s1, o1 = _i(n.get('balls')), _i(n.get('strikes')), _i(n.get('outs'))
    if None in (b0, s0, o0, b1, s1, o1):
        return '', None
    h0, h1 = _half(r), _half(n)
    if '' in h0 or '' in h1:
        return '', None
    runs = None
    sc0, sc1 = _score(r), _score(n)
    if sc0 is not None and sc1 is not None and sc1 >= sc0:
        runs = sc1 - sc0
    new_half = h1 != h0
    new_pa = new_half or (b1 == 0 and s1 == 0) or (_batter(n) and _batter(r) and _batter(n) != _batter(r))
    res = r.get('result')
    if res == 'CONTACT':
        if not new_pa and o1 == o0 and b1 == b0 and s1 in (s0, s0 + 1):
            return 'foul', runs
        if new_half or o1 > o0:
            return 'out', runs
        if new_pa and o1 == o0:
            return 'safe', runs
        return '', runs
    if res == 'STRIKE' and s0 == 2 and new_pa:
        return 'strikeout', runs
    if res == 'BALL' and b0 == 3 and new_pa and (new_half or o1 == o0):
        return 'walk', runs
    if not new_pa:
        return res.lower() if res in ('STRIKE', 'BALL') else '', runs
    return '', runs


def _bases(v):
    """bases 欄（'0'＝沒人、'1'／'13'／'123'…）→ 有人的壘的集合；讀不到 None"""
    s = str(v if v is not None else '').strip()
    if s == '0':
        return set()
    if s and all(ch in '123' for ch in s):
        return {int(ch) for ch in s}
    return None


def hit_kind(r, n, runs):
    """v2.0.78：上壘的那一球是一壘／二壘／三壘安打還是全壘打（'1B'／'2B'／'3B'／'HR'；分不出 ''）。
    安打時壘上的人至少跟打者推進一樣多 → 打者到的壘＝下一球壘上號碼最小的那個；壘上清空、得分＝原本的人＋打者＝全壘打。
    人數要對得上（原本壘上的人＋打者－得分＝下一球壘上的人），對不上（盜壘、跑壘出局、讀錯）就不寫。失誤分不出來，算在安打裡"""
    if r.get('result') != 'CONTACT' or n is None or runs is None:
        return ''
    b0, b1 = _bases(r.get('bases')), _bases(n.get('bases'))
    if b0 is None or b1 is None or len(b0) + 1 - runs != len(b1):
        return ''
    if not b1:
        return 'HR'
    return {1: '1B', 2: '2B', 3: '3B'}[min(b1)]


def label(rows):
    """rows 照場次、idx 排好（同一場連在一起）→ 每一球寫 outcome、runs、hit（上壘的球是幾壘安打）。回傳寫了幾球"""
    n = 0
    for i, r in enumerate(rows):
        nx = rows[i + 1] if i + 1 < len(rows) else None
        if nx is not None and (nx.get('game') or '') != (r.get('game') or ''):
            nx = None
        if nx is not None:
            gi, gn = _i(r.get('idx')), _i(nx.get('idx'))
            if gi is not None and gn is not None and gn != gi + 1:
                nx = None                     # 中間少了球：接不起來就不推
        o, runs = one(r, nx)
        r['outcome'] = o
        r['runs'] = '' if runs is None else runs
        r['hit'] = hit_kind(r, nx, runs) if o == 'safe' else ''
        n += bool(o)
    return n


def hit_text(c, unknown=0):
    """Counter(1B/2B/3B/HR) → 「一壘 3、二壘 1、三壘 0、全壘打 1」（v2.0.78）"""
    out = '、'.join(f"{HIT_NAME[k].replace('安打', '')} {c.get(k, 0)}" for k in HIT_KINDS)
    return out + (f"、分不出 {unknown}" if unknown else '')


def summary(rows, mine=None):
    """打出去的球：界外／出局／上壘各幾球（mine：只算哪些球，例如你自己打擊的）；v2.0.78 起上壘再分幾壘安打（壘包讀得到的）"""
    sel = [r for r in rows if r.get('result') == 'CONTACT' and (mine is None or mine(r))]
    c = Counter(r.get('outcome') for r in sel)
    tot = sum(v for k, v in c.items() if k)
    if not tot:
        return ''
    fair = c['out'] + c['safe']
    out = (f"打出去 {tot} 球：界外 {c['foul']}、出局 {c['out']}、上壘 {c['safe']}"
           + (f"（界內上壘率 {100 * c['safe'] / fair:.0f}%）" if fair else ''))
    hk = Counter(r.get('hit') for r in sel if r.get('outcome') == 'safe' and r.get('hit'))
    if hk:
        out += f"；上壘裡分得出的 {sum(hk.values())} 球：" + hit_text(hk)
    return out


def fill_1v1(rows):
    """1v1 賽後補洞（v2.0.64）：你是哪一邊（me_row）整場都一樣 → 讀不到的球用整場多數決補（≥10 球、≥90% 一樣才補），
    誰投（你／對手）跟著補；只補空白的，讀到的不改。rows＝同一場的球。回傳補了幾球。
    12/7 早上直播 1v1：你打擊時名字底色變藍、舊版（2.0.30 以前）讀不到 → 對手投的 107 球沒標誰投（pitcher_side 空白）。"""
    one = [r for r in rows if r.get('mode') == '1v1']
    c = Counter(r['me_row'] for r in one if r.get('me_row') in ('home', 'away'))
    if not c:
        return 0
    side, n = c.most_common(1)[0]
    if n < 10 or n < 0.9 * sum(c.values()):
        return 0
    k = 0
    for r in one:
        if not r.get('me_row'):
            r['me_row'] = side
            k += 1
            if r.get('batting') in ('home', 'away') and not r.get('pitcher_side'):
                r['pitcher_side'] = 'opp' if r['batting'] == side else 'me'
    return k


CASUAL_MIN = 8          # 連續這麼多球被打出去、落點都在同一點
CASUAL_TOL = 30.0       # 同一點：離這段的中位數幾像素內（1920 基準）


def casual_runs(rows):
    """像「講好隨便打」的段落（v2.0.64；只標記、不刪）：照順序看，連續被打出去的球落點都在同一點（≥CASUAL_MIN 球、
    中間夾的好壞球不到兩成）。12/6 直播第 3 場 6～9 局：兩隊 20 球幾乎都是第一球就打、都在好球帶正中同一點。
    rows＝同一場照順序的球 → [(第一球, 最後一球, 打出去幾球)]"""
    def xy(r):
        try:
            return float(r['loc_x']), float(r['loc_y'])
        except (KeyError, TypeError, ValueError):
            return None
    out, run, other = [], [], 0

    def close():
        hits = [r for r in run if r.get('result') == 'CONTACT']
        if len(hits) >= CASUAL_MIN:
            out.append((run[0], hits[-1], len(hits)))      # 結尾夾的好壞球不算進去
    for r in rows:
        p = xy(r) if r.get('result') == 'CONTACT' else None
        if p is not None:
            pts = [xy(q) for q in run if q.get('result') == 'CONTACT']
            if pts:
                mx = sorted(x for x, _ in pts)[len(pts) // 2]
                my = sorted(y for _, y in pts)[len(pts) // 2]
            if not pts or max(abs(p[0] - mx), abs(p[1] - my)) <= CASUAL_TOL:
                run.append(r)
                continue
            close()
            run, other = [r], 0
            continue
        if run and r.get('result') in ('BALL', 'STRIKE') and other + 1 <= 0.2 * (len(run) + 1):
            run.append(r)
            other += 1
            continue
        close()
        run, other = [], 0
    close()
    return out



def smooth_scores(rows):
    """讀影片的比分修正（v2.0.64）：進攻那一隊的比分格會反白，糊的直播上那一格常讀錯（「1」讀成 7、3、4，12 讀成 72，或讀不到），
    守備那一隊的比分格讀得準（9 部直播「讀錯一兩球又變回來」33 次全是進攻那一隊）。比分只有進攻時會變、而且只會變多 →
    進攻那一隊的比分用「這個半局前、後守備時讀到的」夾住：一樣就整個半局都是它；不一樣（這半局有得分）就照讀到的、
    超出兩個之間的當作沒讀到、不能變少；整場最後一次進攻（後面沒有守備時讀到的）用進攻前的（再見安打那一兩球會少算）。原本的放 score_*_raw。
    rows＝同一場照時間排好的球；只給讀影片的用（比賽當下 12/3～12/13 0 次讀錯）。回傳改了幾格。"""
    n = 0
    for side, team in (('score_away', 'away'), ('score_home', 'home')):
        rel = [(i, _i(r.get(side))) for i, r in enumerate(rows)
               if r.get('batting') in ('home', 'away') and r['batting'] != team and _i(r.get(side)) is not None]
        for k in range(len(rel) - 2, -1, -1):       # 守備時讀到的也要不會變少（少數讀錯：用後面的最小值夾）
            if rel[k][1] > rel[k + 1][1]:
                rel[k] = (rel[k][0], rel[k + 1][1])
        first = rows[0] if rows else {}
        start = 0 if str(first.get('inning')) == '1' else None
        prev, prev_half = None, None
        for i, r in enumerate(rows):
            if r.get('batting') != team:
                continue
            before = [v for j, v in rel if j < i]
            after = [v for j, v in rel if j > i]
            lo = before[-1] if before else start
            hi = after[0] if after else None
            v = _i(r.get(side))
            half = (r.get('inning'), r.get('half'))
            if half != prev_half:
                prev, prev_half = None, half
            if lo is not None and hi is not None and lo == hi:
                new = lo
            else:
                ok = v is not None and (lo is None or v >= lo) and (hi is None or v <= hi)
                new = v if ok else (prev if prev is not None else lo)       # 超出前後範圍的（「1」讀成 7）當作沒讀到
                if new is not None and prev is not None:
                    new = max(new, prev)
                if hi is None and lo is not None:
                    new = lo                           # 整場最後一次進攻（後面沒有守備時讀到的）：讀到的不可信，用進攻前的
            if new is None:
                continue
            prev = new
            if _i(r.get(side)) != new:
                r[side + '_raw'] = r.get(side, '')
                r[side] = str(new)
                n += 1
    return n


SAME_PITCH_SEC = 4.0    # 同一個球數、隔不到這麼多秒的兩筆＝同一球（真的兩球最近隔 4.4 秒，docs/程式/讀影片.md DUP_SEC）


def _t(r):
    try:
        return float(r.get('unix_time'))
    except (TypeError, ValueError):
        return None


def _count_key(r):
    k = (str(r.get('inning') or ''), str(r.get('half') or ''), str(r.get('balls') or ''),
         str(r.get('strikes') or ''), str(r.get('outs') or ''))
    return k if all(k) else None


def _keep_score(r):
    """兩筆是同一球時留哪一筆：有字卡的（好球／壞球）＞ 藍圈停在本壘的 ＞ 路線長的 ＞ 先記的"""
    try:
        tn = int(float(r.get('track_n') or 0))
    except ValueError:
        tn = 0
    return (r.get('result') in ('STRIKE', 'BALL'), str(r.get('ring_ok')) == '1', tn)


def same_pitch_dups(rows):
    """同一球記了兩筆（v2.0.72）：照時間相鄰、球數（局、上下、好、壞、出局）一樣、隔不到 SAME_PITCH_SEC 秒，
    其中一筆是「被打出去」（沒有字卡）→ 只留一筆（_keep_score），回傳要拿掉的那幾筆。
    12/15、12/17 筆電 7 次：按 TAB 那一下字卡被蓋住（先記成被打出去、字卡晚出現又記一球）、
    打出去的藍圈停在本壘一下不見又出現、投球前瞄準時藍圈一樣的東西。rows 是同一場的。"""
    ts = [_t(r) for r in rows]
    order = sorted((i for i in range(len(rows)) if ts[i] is not None), key=lambda i: ts[i])
    drop, prev = [], None
    for i in order:
        r = rows[i]
        if prev is not None:
            p = rows[prev]
            k = _count_key(r)
            if k and k == _count_key(p) and ts[i] - ts[prev] < SAME_PITCH_SEC and 'CONTACT' in (p.get('result'), r.get('result')):
                if _keep_score(r) > _keep_score(p):
                    drop.append(p)
                    prev = i
                else:
                    drop.append(r)
                continue
        prev = i
    return drop
