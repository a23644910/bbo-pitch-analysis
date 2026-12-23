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


GAP = '_gap'      # 這一球後面拿掉了幾筆假的（同一球兩筆、全壘打後的假球）：推結果時跳過去看下一顆真的（v2.0.82，只在記憶體裡）


def remove(rows, bad):
    """拿掉假的球（bad），前一顆真的記下後面少了幾筆 → 剩下的（順序不變）。rows 是同一場的"""
    ids = {id(r) for r in bad}
    if not ids:
        return rows
    ts = [_t(r) for r in rows]
    last = None
    for i in sorted((i for i in range(len(rows)) if ts[i] is not None), key=lambda i: ts[i]):
        if id(rows[i]) not in ids:
            last = rows[i]
        elif last is not None:
            last[GAP] = (_i(last.get(GAP)) or 0) + 1
    return [r for r in rows if id(r) not in ids]


def label(rows):
    """rows 照場次、idx 排好（同一場連在一起）→ 每一球寫 outcome、runs、hit（上壘的球是幾壘安打）。回傳寫了幾球"""
    n = 0
    for i, r in enumerate(rows):
        nx = rows[i + 1] if i + 1 < len(rows) else None
        if nx is not None and (nx.get('game') or '') != (r.get('game') or ''):
            nx = None
        if nx is not None:
            gi, gn = _i(r.get('idx')), _i(nx.get('idx'))
            if gi is not None and gn is not None and gn != gi + 1 + (_i(r.get(GAP)) or 0):
                if r.get('outcome'):          # 中間少的是收尾時拿掉的假球（v2.0.82）：那時已經推好了，留著
                    n += 1
                    continue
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


ECHO_SEC = (SAME_PITCH_SEC, 18.0)   # 打出去之後幾秒內（真的紀錄 7～14 秒最多；4 秒內是 same_pitch_dups）
ECHO_WEAK = 9                       # 路線只有這麼多格以下（真的球幾乎都 10 格以上）
ECHO_HIDDEN = 4.0                   # 記分板這麼多秒沒看到＝還在演上一球（守備畫面、全壘打慶祝）


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _weak(r):
    """路線很短、藍圈沒有停在本壘、沒有打擊框（沒存路線的舊紀錄 → 不知道，不算）"""
    n = _f(r.get('track_n'))
    return n is not None and n <= ECHO_WEAK and str(r.get('ring_ok')) != '1' and not r.get('box_cu')


def echo_balls(rows):
    """打出去（多半是全壘打）之後，慶祝動畫、記分板剛回來那幾秒多記的一顆「被打出去」（v2.0.82）→ 回傳要拿掉的。rows 是同一場的。
    全壘打後約 13 秒記分板回來：比分已經加了、**球數還停在舊的 4～5 秒** → 這時有東西被認成藍圈就多記一球，
    而且球數沒變讓前一球（真的那支全壘打）被推成「界外」。前一球也是打出去的、同半局、出局數一樣，而且：
    - 球數一樣（不是 0-0）：比分變了（打席已經結束，不可能還是這個球數）、或好球不到兩個（界外的話好球會 +1）、
      或兩好球但記分板剛剛 4 秒以上沒看到（真的界外不會切畫面）
    - 球數 0-0（第一球就打全壘打、或球數已經歸零）：比分變了（或記分板 4 秒以上沒看到、下一球比分變了），而且下一球也是 0-0、出局數一樣
    只拿路線很短、沒有框的（_weak）；比分變了、球數沒變的不管路線（記分板要是新的）。有打擊框的一律留著"""
    ts = [_t(r) for r in rows]
    order = [rows[i] for i in sorted((i for i in range(len(rows)) if ts[i] is not None), key=lambda i: ts[i])]
    drop, prev = [], None
    for i, r in enumerate(order):
        p = prev
        prev = r
        if p is None or r.get('result') != 'CONTACT' or p.get('result') != 'CONTACT' or r.get('box_cu'):
            continue
        k, kp = _count_key(r), _count_key(p)
        if not k or not kp or k[:2] != kp[:2] or k[4] != kp[4] or not ECHO_SEC[0] <= _t(r) - _t(p) <= ECHO_SEC[1]:
            continue
        s, sp, age, weak = _score(r), _score(p), _f(r.get('count_age')), _weak(r)
        up = s is not None and sp is not None and s > sp
        hidden = age is not None and age >= ECHO_HIDDEN
        nx = next((q for q in order[i + 1:] if not (q.get('result') == 'CONTACT' and _weak(q))), None)
        if k[2:4] != ('0', '0'):
            bad = k == kp and ((up and (weak or (age is not None and age < ECHO_HIDDEN))) or (weak and (k[3] != '2' or hidden)))
        else:
            kn = _count_key(nx) if nx is not None else None
            later = nx is not None and s is not None and _score(nx) is not None and _score(nx) > s
            bad = weak and (nx is None or kn == k) and (up or (hidden and later))
        if bad:
            drop.append(r)
            prev = p
    return drop


def _after(b, s, res):
    """這一球之後打席沒結束的話是幾好幾壞 → (壞, 好)；打席結束了 None（被打出去當作界外）"""
    if res == 'BALL':
        return (b + 1, s) if b < 3 else None
    if res == 'STRIKE':
        return (b, s + 1) if s < 2 else None
    return (b, min(2, s + 1)) if res == 'CONTACT' else None


def _cnt(r):
    c = _i(r.get('balls')), _i(r.get('strikes')), _i(r.get('outs'))
    return None if None in c else c


def carry_counts(rows):
    """打席中途換投手：記分板的好壞球先歸零，投完一球才接回原本的球數（遊戲就是這樣顯示；v2.0.82）→ 那一球改成換人前的球數。
    12/3～12/22：上一球明明沒結束打席、下一球卻變 0-0 的，換投手的 134 次裡 95 次再下一球接回舊球數、只有 5 次真的從 0-0 開始（漏了球）。
    - 再下一球接得回舊球數 → 改（沒認出換投手也改）
    - 再下一球是從 0-0 接下去的 → 不改
    - 看不出來（那一球就三振、保送、打出去，或中間漏球）：投手卡真的換了、打者沒換、再下一球不矛盾 → 改
    上一球是「被打出去」的：只有再下一球接得回去才改（不然就是安打、出局後的新打席）。rows 是同一場的；回傳改了的球"""
    ts = [_t(r) for r in rows]
    order = [rows[i] for i in sorted((i for i in range(len(rows)) if ts[i] is not None), key=lambda i: ts[i])]
    out = []
    for i in range(1, len(order)):
        a, b = order[i - 1], order[i]
        ca, cb = _cnt(a), _cnt(b)
        if not ca or not cb or cb[:2] != (0, 0) or cb[2] != ca[2] or _half(a) != _half(b) or '' in _half(a):
            continue
        e = _after(ca[0], ca[1], a.get('result'))
        if not e:
            continue
        nx = order[i + 1] if i + 1 < len(order) else None
        cn = _cnt(nx) if nx is not None and _half(nx) == _half(b) else None
        same_outs = cn is not None and cn[2] == cb[2]
        e2, z2 = _after(e[0], e[1], b.get('result')), _after(0, 0, b.get('result'))
        if same_outs and e2 and cn[:2] == e2:
            ok = True                                    # 接得回去（從 0-0 接不出這個球數）
        elif a.get('result') == 'CONTACT' or (same_outs and cn[:2] == z2):
            ok = False
        else:
            card = [r.get('card') or r.get('pitcher_id') or '' for r in (a, b)]
            who = [_batter(r) for r in (a, b)]
            changed = card[0] and card[1] and card[0] != card[1]
            ended = not same_outs or cn[:2] == (0, 0)    # 再下一球是新的打席（或換半局、讀不到）
            ok = bool(changed and not (who[0] and who[1] and who[0] != who[1]) and
                      ((ended and (e2 is None or b.get('result') == 'CONTACT')) or
                       (same_outs and not ended and cn[0] >= e[0] and cn[1] >= e[1])))
        if ok:
            b['balls'], b['strikes'] = (str(e[0]), str(e[1])) if isinstance(b['balls'], str) else e
            out.append(b)
    return out


def carry_now(last, sb, pid, batter=None):
    """比賽當下：剛換投手、記分板暫時歸零 → 真的球數 (壞, 好)；不是這種情形 None。last＝上一球（已經記好的）"""
    if not last or not sb or last.get('result') not in ('BALL', 'STRIKE') or not pid or not last.get('pitcher_id') or pid == last['pitcher_id']:
        return None
    ca, cb = _cnt(last), _cnt(sb)
    if not ca or not cb or cb[:2] != (0, 0) or cb[2] != ca[2] or _half(last) != _half(sb) or '' in _half(sb):
        return None
    if batter and last.get('batter_player') and batter != last['batter_player']:
        return None
    return _after(ca[0], ca[1], last['result'])
