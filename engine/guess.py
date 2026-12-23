# -*- coding: utf-8 -*-
"""你猜 vs 程式猜（v2.0.34）：你打擊時，你的框放哪一格＝你猜這球會來哪（使用者 12/10：投手出手後框不能移動）；
程式也猜一格，每場比誰猜得準，並整理你放框的習慣，之後從你猜贏的情況學。

- 你的框（batbox.find_mybox）：藍圈出現前那張畫面（投手已出手）你的框放在 3×3 哪一格（mybox_col／mybox_row，
  畫面左→右、上→下）。框中心大約在白框的 0.25／0.5／0.75（batbox.MYBOX_CENTER；框的大小跟著打者卡）。
  2.0.34 以前的紀錄沒有 mybox：用球打出去那一刻的四個角（box_cu／box_cv 只會是 0.4／0.5／0.6，對應同一格）——
  只有沒打出去還看得到框的打者是你（隊友的框只有打出去時看得到），所以舊資料只算那些人的球。
- 程式的框：這張卡（含同一個選手的卡）在這個球數群以前的落點，往所有對手這個球數群的落點靠（8 球），挑九格裡球最常來的那一格。
  學的時候左打者的球左右翻過來跟右打者一起算（靠近打者那一邊對靠近打者那一邊），猜完再翻回畫面上的格子。
  每一球只用它之前的資料（跟預測考試一樣）。
  v2.0.74：再照這個對手的配球習慣調（habits.py：同點、左右交替、上下交替、對角、來回…每個人分開學）＝手機的建議框。
- 格子一律用畫面上的位置：左上、中上、右上、左中、正中、右中、左下、中下、右下（使用者 12/10：不講內外角，左右打不一樣）。
- 比的是「猜中」：球（藍圈）最靠近九格裡哪一格的中心，那一格跟你（程式）放的一樣。兩好球你多半把框放中間那一列
  （左中、右中，蓋比較多），所以兩好球另外看「左右（哪一行）對不對」。
- 框的大小（mybox_w、mybox_h，相對好球帶）每球都記：跟著打者卡的力量、打擊、天氣相剋、潛能（使用者 12/10）。
- 12/10 Antigravity 用 2.0.35 把 8 部直播補上出手前的框（你打擊 1,420 球、出手前 1,152 球）：你 20%、程式 26%；
  兩好球前 你 25%、程式 27%（事後挑一格固定放也只有 29%；對手 90% 的球落在四個角那四格 → 位置幾乎猜不出來）；
  兩好球只看左右 你 40%、程式 51%。以前只用打出去那一刻的框算出你 34%，是偏差（猜對才比較打得到 → 框比較常被看到）。

- 球離框很遠還揮（v2.0.37，使用者 12/10）：出手前看得到你的框的球，球（藍圈）離框中心超過 FAR 個半框（框裡 ≤1、框邊 1～1.25）
  你還揮了 → 記下球種（字卡；打出去的球沒有字卡）、球速、球在框的上下左右。程式量不到球移動的幅度，先用球種看是哪些球騙到你。
  8 部直播：兩好球前揮棒 37% 是這種、0 上壘；155 以上的球、比上一球快 10 以上的球最多；落在框下面的指叉／變速、二縫／伸卡也多。

用法：python engine/guess.py   （全部紀錄：你 vs 程式、每一場、你放框的習慣、騙到你的球種）
"""
import math
import os
import sys
from collections import Counter, defaultdict

GRID = (0.25, 0.5, 0.75)        # 九格的框中心（相對好球帶白框；跟 batbox.MYBOX_CENTER 一樣）
CENTERS = [(u, v) for u in GRID for v in GRID]
MID = (0.5, 0.5)
PRIOR_N = 8
GROUPS = ('first', 'ahead', 'even', 'behind', 'two', 'full')
FAR = 1.25                      # 球離框中心超過幾個半框算「離框很遠」
BOX_W, BOX_H = 0.92, 0.94       # 框的大小量不到時用（8 部直播量到的中位數，好球帶＝1）

# ---- v2.0.76（使用者 12/19「好」）：兩好球的建議框改成看「打到上壘的機率」，不是猜最可能的那一格
# 你 670 次揮棒（比賽當下＋4 部直播，出手前看得到框）：球離框中心的直線距離（半個框為 1）→ 揮了上壘
#   <0.5 47%、0.5～0.8 52%、0.8～1.0 54%、1.0～1.15 25%、1.15～1.3 20%、1.3～1.5 4%、>1.5 4～8%
# 對手好球帶內的球幾乎都在四個角的最邊邊 → 猜角猜錯一格（隔壁角）距離約 1.45＝幾乎沒機會；
# 框大的時候放「邊的中間」（中上、中下、左中、右中）一次蓋兩個角比較划算，框小還是猜角（照上面的曲線算）。
# 兩好球前不改：猜錯可以不揮（只多一個好球），猜角是對的。
COVER_CURVE = ((0.9, 0.52), (1.05, 0.25), (1.3, 0.18), (1.5, 0.05), (2.0, 0.04))
COVER_GOOD = 1.05        # 框附近＝直線距離 ≤ 這個（上面的曲線掉下來之前）
COVER_MIN_CELL = 0.04    # 「蓋到哪幾格」只列機率 ≥ 這個的
# 好球帶內的球每一格的平均位置（左打翻過來、好球帶＝1；12/19 比賽當下＋直播 2,516 球）；Suggester 學到的會蓋掉
COVER_POS = {(0, 0): (0.07, 0.06), (2, 0): (0.93, 0.06), (0, 2): (0.07, 0.94), (2, 2): (0.93, 0.95),
             (0, 1): (0.07, 0.48), (2, 1): (0.95, 0.50), (1, 0): (0.49, 0.10), (1, 2): (0.49, 0.96), (1, 1): (0.50, 0.50)}


def cover_value(d):
    """球離框中心的直線距離（半個框為 1）→ 揮了上壘的機率（COVER_CURVE 中間照直線補）"""
    if d <= COVER_CURVE[0][0]:
        return COVER_CURVE[0][1]
    for (x0, y0), (x1, y1) in zip(COVER_CURVE, COVER_CURVE[1:]):
        if d <= x1:
            return y0 + (y1 - y0) * (d - x0) / (x1 - x0)
    return COVER_CURVE[-1][1]


def box_dist(p, box, size):
    """球 p（好球帶座標）離框中心 box 的直線距離，半個框為 1；size＝(寬, 高)"""
    w, h = size
    return math.hypot((p[0] - box[0]) / (w / 2), (p[1] - box[1]) / (h / 2))


def _zero(v):
    return str(v) in ('0', '0.0')


class BoxSize:
    """你的框現在多大（v2.0.76）：同一個打席前幾球量到的（同一張打者卡、同一個天氣）→ 這場最近量到的 → 以前的中位數。
    一球一球 feed（照時間）；size(場次, 局, 上下, 壞, 好) 給下一球用 → ((寬, 高), 'pa'|'game'|'default')"""

    def __init__(self, default=None):
        self.pa, self.game = {}, {}
        self.default = default or (BOX_W, BOX_H)

    def feed(self, r, game=None):
        g = game or r.get('game') or f"live{r.get('game_no') or 1}"
        key = (str(r.get('inning')), str(r.get('half')))
        cur = self.pa.get(g)
        if (_zero(r.get('balls')) and _zero(r.get('strikes'))) or not cur or cur[0] != key:
            self.pa[g] = cur = [key, None]
        w, h = _f(r.get('mybox_w')), _f(r.get('mybox_h'))
        if w and h:
            cur[1] = self.game[g] = (w, h)

    def size(self, game, inning, half, balls=None, strikes=None):
        cur = self.pa.get(game)
        if cur and cur[1] and cur[0] == (str(inning), str(half)) and not (_zero(balls) and _zero(strikes)):
            return cur[1], 'pa'
        if self.game.get(game):
            return self.game[game], 'game'
        return self.default, 'default'

    @staticmethod
    def median_of(rows):
        """以前量到的框（寬, 高）的中位數（≥10 次才算）"""
        ws = sorted((_f(r.get('mybox_w')), _f(r.get('mybox_h'))) for r in rows if _f(r.get('mybox_w')) and _f(r.get('mybox_h')))
        return ws[len(ws) // 2] if len(ws) >= 10 else None


def _bat(r):
    return r.get('batter_u') or r.get('batter_player') or ''


def _hand(r):
    h = r.get('zone_hand') or r.get('batter_hand') or ''
    return h if h in ('R', 'L') else 'R'


def _uv(r):
    from report import zone_uv
    z = zone_uv(r)
    if not z or z[0] is None:
        return None
    u, v = float(z[0]), float(z[1])
    return (u, v) if -0.5 <= u <= 1.5 and -0.5 <= v <= 1.5 else None


def _lvl(x, lo, hi):
    return 0 if x < lo else 2 if x > hi else 1


def mybox(r):
    """你的框在哪一格（畫面座標的框中心）＋從哪來：('pre'＝出手前那張、'contact'＝打出去那一刻的四個角)；沒有回傳 None"""
    try:
        if str(r.get('mybox_col', '')) not in ('', 'None') and str(r.get('mybox_row', '')) not in ('', 'None'):
            return (GRID[int(float(r['mybox_col']))], GRID[int(float(r['mybox_row']))]), 'pre'
    except (TypeError, ValueError, IndexError):
        pass
    try:
        if float(r.get('box_frames') or 0) > 0 and r.get('box_cu') not in ('', None):
            return (GRID[_lvl(float(r['box_cu']), 0.45, 0.55)], GRID[_lvl(float(r['box_cv']), 0.45, 0.55)]), 'contact'
    except (TypeError, ValueError):
        pass
    return None


def _io(p, hand):
    """程式學配球用：左打者整個左右翻過來，跟右打者一起算（靠近打者那一邊對靠近打者那一邊）；翻兩次＝翻回畫面"""
    return p if hand != 'L' else (1 - p[0], p[1])


def _d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _cell(p):
    """落點最靠近哪一格的中心"""
    return min(CENTERS, key=lambda c: _d(c, p))


def _best(pts, base):
    """最常來的那一格（這張卡的落點，往所有對手這個球數群靠 PRIOR_N 球）；一樣多挑靠中間的"""
    cp = Counter(_cell(x) for x in pts)
    cb = Counter(_cell(x) for x in base)
    nb = len(base)

    def score(ct):
        return ((cp[ct] + PRIOR_N * (cb[ct] / nb if nb else 0)) / (len(pts) + PRIOR_N), -_d(ct, MID))
    return max(CENTERS, key=score)


class Suggester:
    """手機 HUD 的「建議放框」（v2.0.36）：跟賽後比的「程式猜」同一個算法（_best），一球一球加進來。
    學的時候左打翻過來跟右打一起算，suggest() 再翻回畫面上的格子，HUD 拿去畫淡藍框。
    v2.0.74：dist() 給九格的機率；suggest(habits=…) 再照這個對手的配球習慣調（habits.Habits.cells），
    pct 改成調過之後這一格的機率（沒有習慣時＝這張卡往所有對手靠過的比例）、why＝用到的過門檻習慣。"""

    def __init__(self, rows=()):
        self.hist = defaultdict(list)
        self.cnt = defaultdict(Counter)       # 同一個 key 每一格幾球（翻過的；算機率用，比每次重數快）
        self.cin = defaultdict(Counter)       # 只算好球帶內的球（v2.0.76：兩好球蓋哪裡用）
        self.pos = defaultdict(lambda: [0.0, 0.0, 0])   # 好球帶內的球每一格（翻過的）的位置加總
        for r in rows:
            self.add(r)

    def add(self, r):
        import predict
        if r.get('pitcher_side') not in ('opp', '', None):
            return
        g = predict.group(r.get('balls'), r.get('strikes'))
        c = predict._card(r)
        p = _uv(r)
        if not g or not c or p is None:
            return
        pi = _io(p, _hand(r))
        ci = _cell(pi)
        for k in ((c, g), ('g', g)):
            self.hist[k].append(pi)
            self.cnt[k][ci] += 1
        import report
        if report.reliable_loc(r) and report.outside(r) is False:
            for k in ((c, g), ('g', g)):
                self.cin[k][ci] += 1
            ps = self.pos[ci]
            ps[0] += pi[0]
            ps[1] += pi[1]
            ps[2] += 1

    def dist(self, cards, balls, strikes, hand=None, inzone=False):
        """九格的機率（跟 _best 同一個算法：這張卡的落點往所有對手這個球數群靠 PRIOR_N 球）→
        ({(畫面上左→右 0～2, 上→下 0～2): 機率}, 這張卡這個球數群幾球)；沒資料 (None, 0)"""
        import predict
        g = predict.group(balls, strikes)
        if not g:
            return None, 0
        src = self.cin if inzone else self.cnt       # inzone：只算好球帶內的球（v2.0.76）
        cp = Counter()
        for k in dict.fromkeys(c for c in cards if c):
            cp.update(src.get((k, g), {}))
        cb = src.get(('g', g), Counter())
        n, nb = sum(cp.values()), sum(cb.values())
        if not n and not nb:
            return None, 0
        h = hand if hand in ('R', 'L') else 'R'
        d = {}
        for ct in CENTERS:
            u, v = _io(ct, h)
            d[(GRID.index(u), GRID.index(v))] = (cp[ct] + PRIOR_N * (cb[ct] / nb if nb else 0)) / (n + PRIOR_N)
        t = sum(d.values()) or 1.0
        return {k: x / t for k, x in d.items()}, n

    def where_in(self, cell, hand):
        """好球帶內的球在這一格（畫面）平均在哪（好球帶座標）：學到 ≥10 球用學到的，不然用 COVER_POS"""
        h = hand if hand in ('R', 'L') else 'R'
        ci = _io((GRID[cell[0]], GRID[cell[1]]), h)
        ps = self.pos.get(ci)
        key = (GRID.index(ci[0]), GRID.index(ci[1]))
        p = (ps[0] / ps[2], ps[1] / ps[2]) if ps and ps[2] >= 10 else COVER_POS[key]
        return _io(p, h)

    def cover(self, cards, balls, strikes, hand=None, size=None, habits=None, players=(), ctx=None):
        """兩好球（v2.0.76）：好球帶內的球照機率（這張卡＋同選手的卡，往所有對手靠；再照習慣調），九個放法各算
        「揮了上壘」的期望（COVER_CURVE，框的大小 size），挑最大的。回傳跟 suggest 一樣的 dict，多 'mode'='cover'、
        'cover'（框附近的格子名字，機率大的先）、'pct'（好球帶內的球在框附近的機率 %）、'ev'（估計揮了上壘 %）、'w'；
        沒資料回傳 None"""
        d, n = self.dist(cards, balls, strikes, hand, inzone=True)
        if d is None:
            return None
        why = None
        if habits is not None and ctx and players:
            d, why = habits.cells(d, list(players), ctx)
        size = size or (BOX_W, BOX_H)
        h = hand if hand in ('R', 'L') else 'R'
        at = {c: self.where_in(c, h) for c in d}
        best, bev = None, -1.0
        for ct in CENTERS:          # 一樣好挑靠中間的（翻過的座標裡比，左右打一樣）
            u, v = _io(ct, h)
            ev = sum(pc * cover_value(box_dist(at[c], (u, v), size)) for c, pc in d.items())
            if ev > bev + 1e-9 or (abs(ev - bev) <= 1e-9 and best is not None and _d(ct, MID) < _d(best, MID)):
                best, bev = ct, ev
        u, v = _io(best, h)
        col, row = GRID.index(u), GRID.index(v)
        near = sorted((c for c, pc in d.items() if pc >= COVER_MIN_CELL and box_dist(at[c], (u, v), size) <= COVER_GOOD),
                      key=lambda c: -d[c])
        out = {'col': col, 'row': row, 'u': u, 'v': v, 'name': where((u, v)), 'n': n, 'mode': 'cover',
               'cover': [where((GRID[c[0]], GRID[c[1]])) for c in near], 'pct': round(sum(d[c] for c in near) * 100),
               'ev': round(bev * 100), 'w': round(size[0], 2)}
        if why:
            out['why'] = {'text': why['text'], 'k': why['k'], 'n': why['n'], 'sure': why['sure']}
        return out

    def suggest(self, cards, balls, strikes, hand=None, habits=None, players=(), ctx=None, size=None, cover=True):
        """cards：這張卡＋直播裡接上的編號＋同選手的卡。habits／players／ctx：這個對手的配球習慣（habits.Habits）、
        誰投的（玩家編號＋別名）、上一球（Habits.ctx_next）。回傳
        {'col', 'row'（畫面左→右、上→下 0～2）, 'u', 'v'（框中心，相對好球帶）, 'name'（畫面上九格的名字）,
         'pct'（這一格的機率 %）, 'n'（這張卡這個球數群幾球）, 'why'（用到的習慣 或 None）}；沒資料回傳 None。
        v2.0.76：兩好球（cover=True 時）改用 cover()：框多大（size＝(寬, 高)，BoxSize）決定蓋兩個角還是猜角"""
        if cover and str(strikes) in ('2', '2.0'):
            out = self.cover(cards, balls, strikes, hand, size, habits, players, ctx)
            if out is not None:
                return out
        d, n = self.dist(cards, balls, strikes, hand)
        if d is None:
            return None
        why = None
        if habits is not None and ctx and players:
            d, why = habits.cells(d, list(players), ctx)
        h = hand if hand in ('R', 'L') else 'R'
        # 挑最大的一格；一樣大挑靠中間的（跟 _best 一樣在翻過的座標裡比，一樣大時挑的格子跟以前一樣）
        best = max(CENTERS, key=lambda ct: (d[tuple(GRID.index(x) for x in _io(ct, h))], -_d(ct, MID)))
        u, v = _io(best, h)
        col, row = GRID.index(u), GRID.index(v)
        out = {'col': col, 'row': row, 'u': u, 'v': v, 'name': where((u, v)), 'pct': round(d[(col, row)] * 100), 'n': n}
        if why:
            out['why'] = {'text': why['text'], 'k': why['k'], 'n': why['n'], 'sure': why['sure']}
        return out


STREAK_N = 4            # 連續幾球框沒對到球才提醒（v2.0.85）
STREAK_NEAR = 1.05      # 對到＝球離框中心不到這麼多個半框（跟 COVER_GOOD 一樣）


class Streak:
    """連續對不到球（v2.0.85，使用者 12/23：「連續幾球都打不到，就會被他的配球牽著走、很急躁、容易被釣到」）。
    只看你自己打擊、出手前看得到框的球，一球一球 feed（照時間）；打到球（界外、打進場）也算對到。
    12/23 用 34 場算：連續沒對到之後，下一球對到的機會沒有變差（多半是運氣），變的是你——好球帶外多揮 1.5～2 倍
    （兩好球前 17% → 27%、兩好球 22% → 41%；換 8 種算法，兩好球前都變多：15～23% → 26～34%）。
    → tip() 給手機一行小字：先固定一個角、沒進框別揮；這段期間又追了好球帶外（chase）才變明顯。兩好球不提醒（好球帶內一定要揮）。"""

    def __init__(self):
        self.game = None
        self._reset()

    def _reset(self):
        self.n = 0              # 現在連續幾球沒對到
        self.hot = False        # 連續沒對到 STREAK_N 球以上之後，又追了好球帶外
        self.chased = 0         # 這場追了幾球好球帶外（含兩好球）

    def feed(self, r, game=None):
        """→ 這一球 {'before': 投之前連續幾球沒對到, 'two': 兩好球, 'hit': 對到, 'out': 明顯好球帶外（None＝打出去、不知道）,
        'chase': 追了, 'swing': 揮了（None＝不知道）, 'contact'}；不是你打擊、看不到框、落點不可靠 → None"""
        if r.get('pitcher_side') not in ('opp', '', None):
            return None
        m = mybox(r)
        if not m or m[1] != 'pre':
            return None
        g = game or r.get('game') or f"live{r.get('game_no') or 1}"
        if g != self.game:
            self.game = g
            self._reset()
        from report import CHASE_MARGIN, outside, reliable_loc
        contact = r.get('result') == 'CONTACT'
        if not contact and not reliable_loc(r):
            return None
        d = None if contact else off_box(r, m[0])[0]
        if not contact and d is None:
            d = 9.0                              # 離好球帶很遠的球：量不到幾個半框，一定沒對到
        out = None if contact else bool(outside(r, CHASE_MARGIN))
        two = _lvl_two(r.get('strikes'))
        e = {'before': self.n, 'two': two, 'hit': contact or d <= STREAK_NEAR, 'out': out, 'contact': contact,
             'chase': bool(out) and r.get('result') == 'STRIKE', 'game': g, 'r': r}
        if contact:
            e['swing'] = True
        elif e['chase']:
            e['swing'] = True                    # 好球帶外卻是好球＝一定有揮
        else:
            sw = str(r.get('swing') or '')
            e['swing'] = {'1': True, '0': False}.get(sw)
        if e['chase']:
            self.chased += 1
            if self.n >= STREAK_N:
                self.hot = True
        if e['hit']:
            self.n, self.hot = 0, False
        else:
            self.n += 1
        return e

    def tip(self, strikes=None):
        """手機那一行：{'n': 連續幾球, 'chased': 這場追了幾球, 'hot': 要不要明顯}；不用提醒 → None"""
        if self.n < STREAK_N or _lvl_two(strikes):
            return None
        return {'n': self.n, 'chased': self.chased, 'hot': self.hot}


def _lvl_two(s):
    try:
        return int(float(s)) >= 2
    except (TypeError, ValueError):
        return False


def me_ids(rows):
    """你是哪個（些）打者編號：出手前看得到框的打者（只有你自己的看得到）；
    舊資料再加上「有框、沒打出去」的打者（隊友的框只有打出去時看得到）"""
    c = Counter()
    for r in rows:
        if r.get('pitcher_side') not in ('opp', '', None):
            continue
        m = mybox(r)
        if m and (m[1] == 'pre' or r.get('result') in ('STRIKE', 'BALL')):
            c[_bat(r)] += 1
    return {b for b, n in c.items() if b and n >= 3}


COL_NAME = ('左', '中', '右')
ROW_NAME = ('上', '中', '下')


def where(p):
    """畫面上九格的名字：左上、中上、右上、左中、正中、右中、左下、中下、右下（不講內外角：左右打不一樣）"""
    c = 0 if p[0] < 0.4 else 2 if p[0] > 0.6 else 1
    rr = 0 if p[1] < 0.4 else 2 if p[1] > 0.6 else 1
    return '正中' if (c, rr) == (1, 1) else COL_NAME[c] + ROW_NAME[rr]


def _f(v):
    try:
        return float(v) if v not in ('', None) else None
    except (TypeError, ValueError):
        return None


def off_box(r, box):
    """球離你的框多遠（框中心到球，左右、上下各除以半個框，取大的：框裡 ≤1）＋在框的哪一邊（畫面上的上／下／左／右）"""
    p = _uv(r)
    if p is None or box is None:
        return None, ''
    w, h = _f(r.get('mybox_w')) or BOX_W, _f(r.get('mybox_h')) or BOX_H
    du, dv = (p[0] - box[0]) / (w / 2), (p[1] - box[1]) / (h / 2)
    side = ('下' if dv > 0 else '上') if abs(dv) >= abs(du) else ('右' if du > 0 else '左')
    return max(abs(du), abs(dv)), side


def compare(rows, family=None, only=None):
    """rows 照時間排好（opponents.load＋predict.sort_rows）。only：只算這些場次。全部用畫面上的格子（左上～右下）。
    回傳 {'all': 統計, 'games': {場次: 統計}, 'habit': {左右打: {球數群: Counter(格子)}}, 'size': {左右打: {球數群: Counter}},
    'sizes': [出手前量到的框大小], 'pitches': [每一球], 'chase': [球離框很遠還揮的每一球]}"""
    import predict
    import habits as H
    from batbox import swing_of
    family = family or {}
    me = me_ids(rows)
    sug, hab = Suggester(), H.Habits()       # v2.0.74：程式猜＝手機的建議框（含對手的配球習慣）
    tot, games = Counter(), defaultdict(Counter)
    habit = defaultdict(lambda: defaultdict(Counter))
    size = defaultdict(lambda: defaultdict(Counter))
    sizes, detail, chase, far = [], [], [], []
    for r in rows:
        _compare_one(r, sug, hab, family, me, only, tot, games, habit, size, sizes, detail, chase, far, swing_of)
        H.feed(r, sug, None, hab, family)
    return {'all': dict(tot), 'games': {k: dict(v) for k, v in games.items()},
            'habit': {k: {g: dict(c) for g, c in v.items()} for k, v in habit.items()},
            'size': {k: {g: dict(c) for g, c in v.items()} for k, v in size.items()}, 'sizes': sizes, 'pitches': detail,
            'chase': chase, 'far': far}


def _compare_one(r, sug, hab, family, me, only, tot, games, habit, size, sizes, detail, chase, far, swing_of):
    """compare 的一球（v2.0.74 拆出來：每一球不管算不算，最後都要放進建議框和對手習慣）"""
    import predict
    import habits as H
    g = predict.group(r.get('balls'), r.get('strikes'))
    p = _uv(r)
    if not g or p is None:
        return
    c = predict._card(r)
    h = _hand(r)
    m = mybox(r)
    side = r.get('pitcher_side') or ''
    mine = bool(m) and ((m[1] == 'pre' and side in ('opp', '')) or
                        (m[1] == 'contact' and side == 'opp' and (r.get('result') in ('STRIKE', 'BALL') or _bat(r) in me)))
    if mine and (only is None or r.get('game') in only):
        cards = [c] + list(family.get(c, [])) if c else []
        sg = sug.suggest(cards, r.get('balls'), r.get('strikes'), h, habits=hab, players=H.players_of(r), ctx=hab.ctx(r),
                         cover=False)       # 程式猜＝猜一格（兩好球蓋兩個角另外考：cover_exam）
        prog = (sg['u'], sg['v']) if sg else MID
        you = m[0]
        cell = _cell(p)
        st = Counter(n=1, you_hit=you == cell, prog_hit=prog == cell, pre=m[1] == 'pre')
        if g in ('two', 'full'):   # 兩好球多半放中間那一列（左中、右中）蓋比較多：再看左右（哪一行）對不對
            st.update(n_two=1, you_side=you[0] == cell[0], prog_side=prog[0] == cell[0])
        else:
            st.update(n_early=1, you_early=you == cell, prog_early=prog == cell)
        if m[1] == 'pre':   # 球離框很遠還揮（只算出手前看得到的框；打出去那一刻的框是對了才看得到）
            d, way = off_box(r, you)
            sw = swing_of(r)
            if d is not None and d > FAR and sw in ('1', '0'):
                two = g in ('two', 'full')
                st.update({'far_two' if two else 'far_early': 1})
                far.append(r.get('pitch') or '')
                if sw == '1':
                    st.update({'chase_two' if two else 'chase_early': 1})
                    chase.append({'game': r.get('game'), 'idx': r.get('idx'), 'group': g, 'two': two,
                                  'pitch': r.get('pitch') or '', 'speed': _f(r.get('speed')), 'side': way,
                                  'd': round(d, 2), 'result': r.get('result'), 'zone_out': _outside(r)})
        tot.update(st)
        games[r.get('game', '')].update(st)
        habit[h][g][where(you)] += 1
        col = r.get('mybox_color') if m[1] == 'pre' else r.get('box_color')
        size[h][g]['縮框' if col == 'yellow' else '放框'] += 1
        w, hh = (_f(r.get('mybox_w')), _f(r.get('mybox_h'))) if m[1] == 'pre' else (None, None)
        if w or hh:
            sizes.append({'game': r.get('game'), 'idx': r.get('idx'), 'w': w, 'h': hh, 'color': col or '',
                          'weather': r.get('weather') or '', 'hand': h})
        detail.append({'game': r.get('game'), 'idx': r.get('idx'), 'group': g, 'hand': h, 'you': where(you),
                       'prog': where(prog), 'actual': where(cell), 'src': m[1], 'w': w, 'h': hh})



def cover_exam(rows, family=None, only=None):
    """v2.0.76：兩好球、好球帶內的球照時間考「框放哪」（每一球只用之前的資料）：
    猜一格（以前的建議框）vs 照框大小挑上壘最多的（現在的建議框）vs 你實際放的，
    用 cover_value 估「揮了上壘」的機率（球的真正位置、那時候量到的框大小）。only：只算這些場次"""
    import predict
    import habits as H
    import report
    family = family or {}
    sug, hab, bs = Suggester(), H.Habits(), BoxSize()
    tot, games = Counter(), defaultdict(Counter)
    for r in rows:
        g = predict.group(r.get('balls'), r.get('strikes'))
        c = predict._card(r)
        if (g in ('two', 'full') and c and r.get('pitcher_side') == 'opp' and report.reliable_loc(r)
                and report.outside(r) is False and (only is None or r.get('game') in only)):
            p = _uv(r)
            if p is not None:
                h = _hand(r)
                game = r.get('game') or f"live{r.get('game_no') or 1}"
                size, _ = bs.size(game, r.get('inning'), r.get('half'), r.get('balls'), r.get('strikes'))
                cards = [c] + list(family.get(c, []))
                kw = dict(habits=hab, players=H.players_of(r), ctx=hab.ctx(r), size=size)
                old = sug.suggest(cards, r.get('balls'), r.get('strikes'), h, cover=False, **kw)
                new = sug.suggest(cards, r.get('balls'), r.get('strikes'), h, **kw)
                if old and new:
                    st = Counter(n=1, old=cover_value(box_dist(p, (old['u'], old['v']), size)),
                                 new=cover_value(box_dist(p, (new['u'], new['v']), size)),
                                 edge=(new['col'] == 1) != (new['row'] == 1))
                    m = mybox(r)
                    if m and m[1] == 'pre':
                        ms = (_f(r.get('mybox_w')) or size[0], _f(r.get('mybox_h')) or size[1])
                        d_my, d_new = box_dist(p, m[0], ms), box_dist(p, (new['u'], new['v']), ms)
                        st.update(my_n=1, my=cover_value(d_my),
                                  my_old=cover_value(box_dist(p, (old['u'], old['v']), ms)),
                                  my_new=cover_value(d_new),
                                  # v2.0.78（使用者 12/21）：程式的框沒揮過，上壘只能估 → 主要比看得到的「球有沒有到框附近」
                                  my_near=d_my <= COVER_GOOD, new_near=d_new <= COVER_GOOD)
                    tot.update(st)
                    games[r.get('game') or ''].update(st)
        H.feed(r, sug, None, hab, family)
        bs.feed(r)
    return {'all': dict(tot), 'games': {k: dict(v) for k, v in games.items()}}


def cover_line(st):
    """cover_exam 的一行（賽後摘要、python engine/guess.py）。v2.0.78（使用者 12/21：程式的框沒揮過，怎麼知道會不會上壘）：
    先寫兩個框都看得到的「球有沒有到框附近」（離框中心 ≤ COVER_GOOD），估計的上壘只當參考"""
    n = st.get('n', 0)
    if not n:
        return ''
    if st.get('my_n'):
        m = st['my_n']
        return (f"兩好球、好球帶內、你出手前看得到框的 {m} 球：球到框附近 你 {st.get('my_near', 0)} 球、建議框 {st.get('new_near', 0)} 球"
                f"（估計揮了上壘 你放的 {st['my'] * 100 / m:.0f}%、建議框 {st['my_new'] * 100 / m:.0f}%，程式的框沒揮過、只當參考）")
    return (f"兩好球、好球帶內 {n} 球（估計揮了上壘，只當參考）：猜一格 {st['old'] * 100 / n:.0f}% → 照框大小挑 {st['new'] * 100 / n:.0f}%"
            f"（蓋兩個角 {st.get('edge', 0)} 次）")


def follow_line(rows):
    """v2.0.76：手機上看到建議框的球（sug_box，手機有開才有）裡，你出手前的框跟建議同一格 vs 不同格的結果"""
    st = defaultdict(Counter)
    for r in rows:
        sb = r.get('sug_box')
        m = mybox(r)
        if not sb or not m or m[1] != 'pre' or r.get('pitcher_side') not in ('opp', ''):
            continue
        k = '照著放' if where(m[0]) == sb else '沒照'
        s = st[k]
        s['n'] += 1
        s['hit'] += r.get('result') == 'CONTACT'
        s['safe'] += r.get('outcome') == 'safe'
        s['k'] += r.get('outcome') == 'strikeout'
    if not st:
        return ''
    parts = [f"{k} {s['n']} 球（打出去 {s['hit'] * 100 // s['n']}%、上壘 {s['safe'] * 100 // s['n']}%、三振 {s['k'] * 100 // s['n']}%）"
             for k, s in sorted(st.items(), key=lambda kv: kv[0] != '照著放')]
    return '手機建議框（你打擊、手機有開）：' + '、'.join(parts)

def _outside(r):
    try:
        from report import outside
        return bool(outside(r))
    except Exception:
        return False


def chase_line(res, top=5):
    """賽後摘要一行：球離框很遠還揮幾次、是哪些球種（程式量不到球移動的幅度，先看球種；打出去的球沒有字卡）"""
    st = res['all']
    n_e, n_t = st.get('far_early', 0), st.get('far_two', 0)
    if not n_e and not n_t:
        return ''
    out = (f"球離框很遠還揮：兩好球前 {st.get('chase_early', 0)}/{n_e} 球、兩好球 {st.get('chase_two', 0)}/{n_t} 球")
    names = Counter(x['pitch'] for x in res.get('chase', []) if x['pitch'])
    if names:
        out += '｜球種：' + '、'.join(f'{k} {v}' for k, v in names.most_common(top))
    fast = sum(1 for x in res.get('chase', []) if x['speed'] and x['speed'] >= 155)
    if fast:
        out += f'｜155 以上 {fast} 球'
    return out


def chase_table(res, min_n=6):
    """全部紀錄：每個球種離框很遠時你揮了幾 %（球數 ≥ min_n），揮最多的在上"""
    seen, sw, two = Counter(), Counter(), Counter()
    for x in res.get('chase', []):
        sw[x['pitch']] += 1
        two[x['pitch']] += x['two']
    for x in res.get('far', []):
        seen[x] += 1
    out = []
    for k in sorted(seen, key=lambda k: (-sw[k], -seen[k])):
        if k and seen[k] >= min_n:
            out.append(f'{k} {sw[k]}/{seen[k]}（{sw[k] * 100 // seen[k]}%）' + (f'，兩好球 {two[k]}' if two[k] else ''))
    return out


def summary(st):
    n = st.get('n', 0)
    if not n:
        return '沒有你打擊、看得到框的球'

    def pct(k, d):
        return f"{st.get(k, 0) * 100 / st[d]:.0f}%" if st.get(d) else '-'
    # v2.0.78（使用者 12/21）：兩好球前你放四個角、兩好球放邊的中間（中上、中下、左中、右中）一次蓋兩個角——
    # 兩好球不是在猜那一格，比格子、比「只看左右」對你不公平 → 只比兩好球前；兩好球看 cover_line（球有沒有到框附近）
    if st.get('n_early'):
        return (f"猜位置（兩好球前，你打擊 {st['n_early']} 球，球來的那一格＝框放的那一格）：你 {pct('you_early', 'n_early')}、"
                f"程式 {pct('prog_early', 'n_early')}（兩好球你放邊的中間蓋兩個角，不比格子，看下一行）")
    return f"猜位置：兩好球前還沒有球（你打擊 {n} 球都是兩好球）"


def habit_lines(res):
    """你放框的位置（畫面上的格子），右打、左打分開"""
    import predict
    out = []
    for h, hn in (('R', '右打'), ('L', '左打')):
        for g in GROUPS:
            c = res['habit'].get(h, {}).get(g, {})
            n = sum(c.values())
            if n:
                top = '、'.join(f'{k} {v * 100 // n}%' for k, v in sorted(c.items(), key=lambda x: -x[1])[:4])
                shrink = res['size'].get(h, {}).get(g, {}).get('縮框', 0)
                out.append(f'{hn} {predict.GROUP_NAME[g]} {n} 球：{top}' + (f'（縮框 {shrink}）' if shrink else ''))
    return out


def size_lines(res):
    """框的大小（寬×高，相對好球帶；中位數）：放框／縮框、天氣分開。大小跟著打者卡的力量、打擊、天氣相剋、潛能（使用者 12/10）"""
    def med(v):
        v = sorted(x for x in v if x is not None)
        return f'{v[len(v) // 2]:.2f}' if v else '-'
    out = []
    groups = defaultdict(list)
    for x in res.get('sizes', []):
        groups[('縮框' if x['color'] == 'yellow' else '放框' if x['color'] == 'white' else '框', x['weather'] or '天氣?')].append(x)
    for (kind, wx), xs in sorted(groups.items(), key=lambda kv: (kv[0][0], -len(kv[1]))):
        ws = [x['w'] for x in xs if x['w']]
        out.append(f"{kind}・{wx} {len(xs)} 球：寬 {med(ws)}（{min(ws):.2f}～{max(ws):.2f}）×高 {med([x['h'] for x in xs])}"
                   if ws else f"{kind}・{wx} {len(xs)} 球：高 {med([x['h'] for x in xs])}")
    return out


def main():
    import opponents
    import predict
    try:
        import cardfamily
        family = cardfamily.load()
    except Exception:
        family = {}
    rows = predict.sort_rows(opponents.load())
    res = compare(rows, family)
    print('全部紀錄 ' + summary(res['all']) + f"（出手前看到框的 {res['all'].get('pre', 0)} 球）")
    try:     # v2.0.76：兩好球蓋兩個角（估計）、手機建議框照著放 vs 沒照
        print(cover_line(cover_exam(rows, family)['all']) or '兩好球：沒有資料')
        print(follow_line(rows) or '手機建議框：還沒有記到（2.0.76 起手機有開才會記）')
    except Exception as e:
        print(f'兩好球蓋兩個角沒算成：{e}')
    for g, st in sorted(res['games'].items()):
        print(f'  {g}：{summary(st)}')
    print('你放框的位置（畫面上的格子）：')
    for line in habit_lines(res):
        print('  ' + line)
    lines = size_lines(res)
    if lines:
        print('框的大小（寬×高，好球帶＝1；跟著打者卡的力量、打擊、天氣相剋、潛能）：')
        for line in lines:
            print('  ' + line)
    try:     # 框的大小 × 打者卡（v2.0.40：TAB 讀到的力量、打擊等級、卡的天氣跟這局的天氣）
        import tabcards
        lines = tabcards.size_lines(rows, mine=lambda r: (mybox(r) or (None, ''))[1] == 'pre' and r.get('pitcher_side') in ('opp', ''))
    except Exception:
        lines = []
    if lines:
        print('框的大小 × 打者卡（TAB 讀到的；寬×高的中位數，好球帶＝1）：')
        for line in lines:
            print('  ' + line)
    try:     # 框的大小 × 打者卡的力量、打擊等級（v2.0.68）
        lines = tabcards.grade_size_lines(rows, mine=lambda r: (mybox(r) or (None, ''))[1] == 'pre' and r.get('pitcher_side') in ('opp', ''))
    except Exception:
        lines = []
    if lines:
        print('框的大小 × 打者卡的力量、打擊等級（寬×高，好球帶＝1）：')
        for line in lines:
            print('  ' + line)
    try:     # 框的大小 × 潛能（v2.0.67）
        lines = tabcards.pot_size_lines(rows, mine=lambda r: (mybox(r) or (None, ''))[1] == 'pre' and r.get('pitcher_side') in ('opp', ''))
    except Exception:
        lines = []
    print('框的大小 × 打者卡的潛能（放框的寬）：' if lines else
          '框的大小 × 潛能：資料還不夠（2.0.66 起按 TAB 讀潛能；以前的場次用 tools/dev/add_throws.py 補）')
    for line in lines:
        print('  ' + line)
    line = chase_line(res)
    if line:
        print('全部紀錄 ' + line)
        print('球離框很遠時你揮了幾 %（每個球種；沒打出去、有字卡的球；揮最多的在上）：')
        for line in chase_table(res):
            print('  ' + line)
    return 0


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main())
