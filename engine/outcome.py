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

    outcome.label(rows)    # rows 照場次、idx 排好；每一球寫 outcome、runs（回傳寫了幾球）
"""
from collections import Counter

FIELDS = ('outcome', 'runs')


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


def label(rows):
    """rows 照場次、idx 排好（同一場連在一起）→ 每一球寫 outcome、runs。回傳寫了幾球"""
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
        n += bool(o)
    return n


def summary(rows, mine=None):
    """打出去的球：界外／出局／上壘各幾球（mine：只算哪些球，例如你自己打擊的）"""
    c = Counter(r.get('outcome') for r in rows if r.get('result') == 'CONTACT' and (mine is None or mine(r)))
    tot = sum(v for k, v in c.items() if k)
    if not tot:
        return ''
    fair = c['out'] + c['safe']
    return (f"打出去 {tot} 球：界外 {c['foul']}、出局 {c['out']}、上壘 {c['safe']}"
            + (f"（界內上壘率 {100 * c['safe'] / fair:.0f}%）" if fair else ''))
