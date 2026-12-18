# -*- coding: utf-8 -*-
"""對手配球習慣（v2.0.74，使用者 12/19：「不可能完全亂投，一定會有習慣——同點、來回（投 1 後投 2 再回來投 1）、
左右（左邊投完下一球一定投右邊）…很多情況你都要列出」）。

每個對手（玩家；沒有玩家編號就用投手卡）分開學，全部用畫面上的九格（左上、中上、右上、左中、正中、右中、左下、中下、右下）：

1. 連續兩球的位置（同一個打席、同一個投手）：
   同點（跟上一球同一格）、同一邊換高低、同一個高度換左右、左右交替、上下交替、對角、來回（1→2→回 1）、
   還有「上一球在 X 格之後投 Y 格」（9×9 每一種）。
   怎麼算「有這個習慣」：每一球照「現在的建議框」那套（這張卡＋同選手的卡在這個球數群最常來的格子，往所有對手靠）
   先估每一格本來的機率 → 這個樣式本來就會出現幾成（exp）；他實際出現幾次（obs）。實際 ÷ 本來＝倍數，
   往「所有對手的倍數」靠 A_PL 次（全部對手一起看幾乎都是 1：每個人的習慣不一樣，混在一起就抵消了），
   乘到那幾格上再挑最大的一格＝建議框。
2. 好球帶內 %（手機「好球帶內 N%」）：現在的預測（predict：這張卡這個球數群，往所有對手靠）之後一層一層調（logit）：
   所有對手「兩好球前／後 × 上一球的結果（壞球、看著進、揮空、被打出去）× 上一球在好球帶內／外」→ 這個人整體 →
   這個人兩好球前／後 → 這個人上一球在好球帶內／外之後。每一層學「前面幾層調完還差多少」，往 0 靠 ZONE_A。

12/19 用比賽當下 3,215 球照時間考（每一球只用它之前的資料）：
- 建議框猜中格子 24.3% → 26.3%（照場次 bootstrap 95% 都 > 0；前半的場次 23.9% → 24.7%、後半 24.6% → 27.4%：
  同一批人遇到越多次越有用）。只用全部對手的倍數（不分人）24.2%：沒用；分人才有用。
  打亂順序比（另外的分析）：26 個對手測 22 種樣式，30 個過門檻（亂的話約 6 個）。
- 好球帶內 %：log loss 0.592 → 0.570、猜中 69.5% → 70.9%（多半是「這個人整體比卡本來多投好球帶內／外」）。
- 只用過門檻的習慣調：24.6%、只用兩場都有的：24.4% → 全部照資料多寡往所有對手靠著用，過門檻的只拿來寫依據。
- 試過沒有更準、沒放進來：照下一球的球種猜位置、分你和隊友、跨打席（上一個打者最後一球 → 第一球）、
  上一球的結果 × 同一格、壘上有人（用打席結果推估，不準；要讀畫面上的壘包才能再試）。

手機（hud_server）：建議框照這個挑、旁邊寫用到的習慣（「・常投同一格 9/20」，只寫過門檻的）；好球帶內 % 照這個調；
「對手」頁每個人列最明顯的兩個習慣。賽後摘要一行、場次資料夾 habits.json。
「過門檻」：實際和本來差 |z| ≥ SIG_Z（約 p ≤ 0.01）、≥ SIG_N 次（9×9 的那種 ≥ TR_K 次而且 |z| ≥ TR_Z）；
「兩場都有」（sure）：≥2 場各自往同一個方向（每場 ≥ GAME_N 次）。

用法：python engine/habits.py [--all]   （照時間考一次，列每個對手過門檻的習慣；--all 連沒過的也列）
"""
import math
import os
import sys
from collections import Counter, defaultdict

CELLS = [(c, w) for c in range(3) for w in range(3)]      # 畫面九格 (左→右, 上→下)
A_PL = 6.0          # 每個人的倍數往「所有對手的倍數」靠幾次（12/19 試 4／6／8／12：4～6 最好）
B_ALL = 20.0        # 所有對手的倍數往 1 靠幾次
ZONE_A = 10.0       # 好球帶內：每一層往 0 靠（logit 位移）
SIG_Z = 2.58
SIG_N = 12
TR_Z = 3.3          # 9×9 那種：每個人有 72 種，門檻高一點
TR_K = 4
GAME_N = 3

COLN = ('左', '中', '右')
ROWN = ('上', '中', '下')


def name(c):
    return '正中' if c == (1, 1) else COLN[c[0]] + ROWN[c[1]]


# ---- 連續兩球的樣式：x＝這一球的格子、A＝上一球、Z＝上上一球（可能 None）
def _same(x, A, Z):
    return x == A


def _side(x, A, Z):
    return A[0] != 1 and x[0] == A[0] and x != A


def _height(x, A, Z):
    return A[1] != 1 and x[1] == A[1] and x != A


def _lr(x, A, Z):
    return A[0] != 1 and x[0] == 2 - A[0]


def _ud(x, A, Z):
    return A[1] != 1 and x[1] == 2 - A[1]


def _diag(x, A, Z):
    return A[0] != 1 and A[1] != 1 and x == (2 - A[0], 2 - A[1])


def _back(x, A, Z):
    return Z is not None and Z != A and x == Z


# 名字 → (判斷, 多的時候怎麼說, 少的時候怎麼說)
SEQ = {
    'same': (_same, '常投同一格', '很少投同一格'),
    'side': (_side, '常同一邊換高低', '很少同一邊換高低'),
    'height': (_height, '常同一個高度換左右', '很少同一個高度換左右'),
    'lr': (_lr, '左右交替', '很少換邊'),
    'ud': (_ud, '上下交替', '很少換高低'),
    'diag': (_diag, '常投對角', '很少投對角'),
    'back': (_back, '常來回（1→2→回 1）', '很少回到上上一球那格'),
}


def _tr_key(A, B):
    return 'tr%d%d%d%d' % (A[0], A[1], B[0], B[1])


def _features(A, Z):
    """上一球在 A（上上一球 Z）時會用到的樣式 → [(名字, 這個樣式成立的格子)]"""
    out = []
    for k, (fn, _, _) in SEQ.items():
        sel = [x for x in CELLS if fn(x, A, Z)]
        if sel:
            out.append((k, sel))
    for B in CELLS:
        out.append((_tr_key(A, B), [B]))
    return out


def text(key, more=True):
    """樣式的說法（手機、報告都用）"""
    if key in SEQ:
        return SEQ[key][1 if more else 2]
    if key.startswith('tr'):
        A, B = (int(key[2]), int(key[3])), (int(key[4]), int(key[5]))
        return f"{name(A)}之後{'常' if more else '很少'}投{name(B)}"
    if key.startswith('z:'):
        _, layer, *rest = key.split(':')
        what = '常塞好球帶' if more else '常投好球帶外'
        if layer == 'all':
            return what
        if layer == 'two':
            return ('兩好球' if rest[0] == 'two' else '兩好球前') + what
        if layer == 'io':
            return f"上一球好球帶{'內' if rest[0] == 'in' else '外'}之後{what}"
    return key


# ---- 每一球的基本資料
def cell_of(r):
    """落點可靠的球 → 畫面九格 (col, row)；沒有回傳 None"""
    import guess
    import report
    if not report.reliable_loc(r):
        return None
    p = guess._uv(r)
    if p is None:
        return None
    cu, cv = guess._cell(p)
    return guess.GRID.index(cu), guess.GRID.index(cv)


def in_zone(r):
    from opponents import _in_zone
    return _in_zone(r)


def res_kind(r):
    res = r.get('result')
    if res == 'BALL':
        return 'ball'
    if res == 'CONTACT':
        return 'contact'
    if res == 'STRIKE':
        sw = str(r.get('swing') or '')
        return 'whiff' if sw == '1' else 'look' if sw == '0' else 'strike'
    return ''


def _i(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def who(r):
    """誰投的（同一個打席要同一個投手）：玩家編號，沒有就投手卡"""
    import predict
    return predict._player(r) or ('card:' + predict._card(r) if predict._card(r) else '')


def players_of(r):
    w = who(r)
    return [w] if w else []


def _game(r):
    return r.get('game') or f"live{r.get('game_no') or 1}"


def _follows(a, inning, half, balls, strikes, pitcher):
    """這一球（局、上下、球數、投手）是不是接在 a 後面、同一個打席：同一個半局、同一個投手、不是 0-0、球數沒有變少。
    （試過再要求「球數剛好接得起來」：球數讀錯的那幾球也丟掉，反而沒有更準）"""
    if a is None or (a.get('inning'), a.get('half')) != (inning, half):
        return False
    if pitcher and who(a) != pitcher:
        return False
    b, s = _i(balls), _i(strikes)
    if b is None or s is None or (b, s) == (0, 0):
        return False
    ba, sa = _i(a.get('balls')), _i(a.get('strikes'))
    return ba is None or sa is None or (b >= ba and s >= sa)


def _lg(p):
    p = min(0.98, max(0.02, p))
    return math.log(p / (1 - p))


def _sg(x):
    return 1 / (1 + math.exp(-x))


class Habits:
    """一球一球放進來（照時間；每一球先 ctx／cells／zone 預測，再 feed）"""

    def __init__(self):
        self.st = defaultdict(lambda: [0, 0.0, 0.0, 0])     # (人, 樣式) → [obs, exp, var, n]
        self.gst = defaultdict(lambda: [0, 0.0])            # 樣式 → [obs, exp]（所有對手）
        self.pg = defaultdict(lambda: defaultdict(lambda: [0, 0.0, 0]))   # (人, 樣式) → 場次 → [obs, exp, n]
        self.zs = defaultdict(lambda: [0.0, 0.0, 0, 0, 0.0])  # 好球帶 key → [Σ(y−p), Σp(1−p), n, Σy, Σp]
        self.zg = defaultdict(lambda: defaultdict(lambda: [0.0, 0]))  # (人, key) → 場次 → [Σ(y−p), n]
        self.last = {}                                      # 場次 → (上一球, 它的上一球)
        self.pkeys = defaultdict(set)                       # 人 → 學過的樣式
        self.n = 0

    # ---- 上一球
    def ctx(self, r):
        """這一球的上一球、上上一球（同一場、同一個打席、同一個投手、球數接得起來）→ (A 列, Z 列) 或 None"""
        a = self.last.get(_game(r))
        if a is None:
            return None
        A, Z = a
        idx, ia = _i(r.get('idx')), _i(A.get('idx'))
        if idx is not None and ia is not None and idx != ia + 1:
            return None
        if not _follows(A, r.get('inning'), r.get('half'), r.get('balls'), r.get('strikes'), who(r)):
            return None
        return A, Z

    def ctx_next(self, game, inning, half, balls, strikes, pitcher_keys=()):
        """手機：下一球（還沒投）的上一球。game＝live<第幾場>；pitcher_keys：現在投球的人（玩家、投手卡）"""
        a = self.last.get(game)
        if a is None:
            return None
        A, Z = a
        if pitcher_keys and who(A) not in pitcher_keys and ('card:' + (A.get('pitcher_id') or '')) not in pitcher_keys:
            return None
        if not _follows(A, inning, half, balls, strikes, None):
            return None
        return A, Z

    @staticmethod
    def _cells_ctx(ctx):
        if not ctx:
            return None, None
        A, Z = ctx
        ca = cell_of(A)
        return ca, (cell_of(Z) if (Z is not None and ca is not None) else None)

    # ---- 位置
    def _mult(self, players, k):
        go, ge = self.gst[k] if k in self.gst else (0, 0.0)
        mg = (go + B_ALL) / (ge + B_ALL)
        po = pe = 0.0
        for p in players:
            s = self.st.get((p, k))
            if s:
                po += s[0]
                pe += s[1]
        return (po + A_PL * mg) / (pe + A_PL)

    def cells(self, d0, players, ctx):
        """d0：畫面九格 → 機率（guess.Suggester.dist）→ (調過的, 用到的過門檻習慣 why 或 None)"""
        A, Z = self._cells_ctx(ctx)
        if A is None or not players:
            return d0, None
        d = dict(d0)
        used = []
        for k, sel in _features(A, Z):
            m = self._mult(players, k)
            if abs(m - 1) < 1e-9:
                continue
            for x in sel:
                d[x] *= m
            used.append((k, sel, m))
        t = sum(d.values()) or 1.0
        d = {x: v / t for x, v in d.items()}
        best = max(CELLS, key=lambda c: (d[c], -abs(c[0] - 1) - abs(c[1] - 1)))
        old = max(CELLS, key=lambda c: (d0[c], -abs(c[0] - 1) - abs(c[1] - 1)))
        why = None
        for k, sel, m in used:   # 過門檻、而且讓這一格變大（或讓原本那格變小）的習慣，挑最明顯的
            if not ((best in sel and m > 1) or (best != old and old in sel and m < 1)):
                continue
            h = self.habit(players, k)
            if h and h['sig'] and (why is None or abs(h['z']) > abs(why['z'])):
                why = h
        return d, why

    # ---- 好球帶內
    def _zkeys(self, players, ctx, two):
        A = ctx[0] if ctx else None
        if A is not None:
            y = in_zone(A)
            io = 'in' if y else 'out' if y is False else '?'
            g = ('g', two, res_kind(A) or 'x', io)
        else:
            io = None
            g = ('g', two, 'none')
        keys = [[g], [('p', p) for p in players], [('p', p, two) for p in players]]
        if io in ('in', 'out'):
            keys.append([('p', p, io) for p in players])
        return keys

    def _shift(self, layer):
        s0 = s1 = 0.0
        for k in layer:
            v = self.zs.get(k)
            if v:
                s0 += v[0]
                s1 += v[1]
        return s0 / (s1 + ZONE_A)

    def zone(self, p0, players, ctx, group):
        """p0：現在的好球帶內機率（0～1）→ (調過的, 用到的過門檻習慣 why 或 None)"""
        if p0 is None:
            return None, None
        two = 'two' if group in ('two', 'full') else 'pre'
        x = _lg(p0)
        for layer in self._zkeys(players, ctx, two):
            x += self._shift(layer)
        p1 = _sg(x)
        why = None
        if players:
            for h in self.found(players, kinds=('zone',)):
                k = h['key'].split(':')
                if k[1] == 'all' or (k[1] == 'two' and k[2] == two) or \
                        (k[1] == 'io' and ctx and in_zone(ctx[0]) is (k[2] == 'in')):
                    why = h
                    break
        return p1, why

    # ---- 學
    def feed(self, r, d0=None, p0=None):
        """這一球投完：d0＝這一球投之前（guess.Suggester.dist）每一格的機率（畫面九格）、p0＝好球帶內的機率（predict.zone_p）。
        只學對手投的（舊紀錄沒有 pitcher_side 的也算）；最後記成這場的「上一球」"""
        if r.get('pitcher_side') in ('opp', '', None) and r.get('result') in ('STRIKE', 'BALL', 'CONTACT'):
            ctx = self.ctx(r)
            pls = players_of(r)
            game = _game(r)
            cell = cell_of(r)
            A, Z = self._cells_ctx(ctx)
            if pls and d0 and cell is not None and A is not None:
                for k, sel in _features(A, Z):
                    e = sum(d0.get(x, 0.0) for x in sel)
                    o = 1 if cell in sel else 0
                    g = self.gst[k]
                    g[0] += o
                    g[1] += e
                    for p in pls:
                        self.pkeys[p].add(k)
                        s = self.st[(p, k)]
                        s[0] += o
                        s[1] += e
                        s[2] += e * (1 - e)
                        s[3] += 1
                        pg = self.pg[(p, k)][game]
                        pg[0] += o
                        pg[1] += e
                        pg[2] += 1
            y = in_zone(r)
            if pls and p0 is not None and y is not None:
                import predict
                g = predict.group(r.get('balls'), r.get('strikes'))
                two = 'two' if g in ('two', 'full') else 'pre'
                x = _lg(p0)
                for layer in self._zkeys(pls, ctx, two):
                    pk = _sg(x)
                    for k in layer:
                        v = self.zs[k]
                        v[0] += y - pk
                        v[1] += pk * (1 - pk)
                        v[2] += 1
                        v[3] += int(y)
                        v[4] += pk
                        if k[0] == 'p':
                            gg = self.zg[k][game]
                            gg[0] += y - pk
                            gg[1] += 1
                    x += self._shift(layer)
            self.n += 1
        if r.get('result') in ('STRIKE', 'BALL', 'CONTACT'):
            prev = self.ctx(r)
            self.last[_game(r)] = (r, prev[0] if prev else None)

    # ---- 過門檻的習慣
    def habit(self, players, key):
        """一個人（＋別名）一個樣式 → {'key', 'text', 'k', 'n', 'pct', 'base', 'z', 'sig', 'more', 'games', 'sure'}"""
        o = e = v = n = 0.0
        games = defaultdict(lambda: [0, 0.0, 0])
        for p in players:
            s = self.st.get((p, key))
            if not s:
                continue
            o, e, v, n = o + s[0], e + s[1], v + s[2], n + s[3]
            for gm, x in self.pg[(p, key)].items():
                gg = games[gm]
                gg[0] += x[0]
                gg[1] += x[1]
                gg[2] += x[2]
        if not n or v <= 0:
            return None
        z = (o - e) / math.sqrt(v)
        tr = key.startswith('tr')
        sig = (abs(z) >= TR_Z and o >= TR_K and z > 0) if tr else (abs(z) >= SIG_Z and n >= SIG_N)
        way = [1 if (x[0] - x[1]) * z > 0 else 0 for x in games.values() if x[2] >= GAME_N]
        return {'key': key, 'text': text(key, z > 0), 'k': int(o), 'n': int(n), 'pct': round(o * 100 / n),
                'base': round(e * 100 / n), 'z': round(z, 2), 'sig': bool(sig), 'more': z > 0,
                'games': len(games), 'sure': bool(sig) and sum(way) >= 2}

    def zone_habit(self, players, key):
        k = key.split(':')
        if k[1] == 'all':
            ks = [('p', p) for p in players]
        else:
            ks = [('p', p, k[2]) for p in players]
        s0 = s1 = sy = sp = 0.0
        n = 0
        games = defaultdict(lambda: [0.0, 0])
        for kk in ks:
            v = self.zs.get(kk)
            if not v:
                continue
            s0, s1, n, sy, sp = s0 + v[0], s1 + v[1], n + v[2], sy + v[3], sp + v[4]
            for gm, x in self.zg[kk].items():
                games[gm][0] += x[0]
                games[gm][1] += x[1]
        if not n or s1 <= 0:
            return None
        z = s0 / math.sqrt(s1)
        sig = abs(z) >= SIG_Z and n >= SIG_N
        way = [1 if x[0] * z > 0 else 0 for x in games.values() if x[1] >= GAME_N]
        return {'key': key, 'text': text(key, z > 0), 'k': int(sy), 'n': int(n), 'pct': round(sy * 100 / n),
                'base': round(sp * 100 / n), 'z': round(z, 2), 'sig': bool(sig), 'more': z > 0,
                'games': len(games), 'sure': bool(sig) and sum(way) >= 2}

    def keys_of(self, players):
        return sorted({k for p in players for k in self.pkeys.get(p, ())})

    def found(self, players, kinds=('seq', 'tr', 'zone'), all_=False):
        """這個人（＋別名）的習慣，最明顯的在前面；all_=False 只回傳過門檻的"""
        out = []
        if 'seq' in kinds or 'tr' in kinds:
            for k in self.keys_of(players):
                if (k.startswith('tr') and 'tr' not in kinds) or (not k.startswith('tr') and 'seq' not in kinds):
                    continue
                h = self.habit(players, k)
                if h and (all_ or h['sig']):
                    out.append(h)
        if 'zone' in kinds:
            zk = ['z:all'] + [f'z:two:{t}' for t in ('pre', 'two')] + [f'z:io:{t}' for t in ('in', 'out')]
            for k in zk:
                h = self.zone_habit(players, k)
                if h and (all_ or h['sig']):
                    out.append(h)
        out.sort(key=lambda h: (not h['sure'], -abs(h['z'])))
        return out

    def players(self):
        return sorted(set(self.pkeys) | {k[1] for k in self.zs if k[0] == 'p'})


def describe(h, short=False):
    """一個習慣 → 一句話（畫面九格的說法）"""
    if short:
        return f"{h['text']} {h['k']}/{h['n']}"
    tail = '，兩場都有' if h['sure'] else ''
    if h['key'].startswith('z:'):
        return f"{h['text']}：好球帶內 {h['pct']}%（照卡和球數本來 {h['base']}%，{h['n']} 球{tail}）"
    return f"{h['text']}：{h['k']}/{h['n']} 次 {h['pct']}%（照他平常投的位置本來 {h['base']}%{tail}）"


# ---- 整套照時間跑一次（HUD 開的時候、賽後、考試都用）
def run(rows, family=None, on_pitch=None, menu_model=None):
    """rows 照時間排好（predict.sort_rows）。一球一球：先用之前的資料猜（建議框、好球帶內），再放進去。
    on_pitch(r, 猜的結果 dict)：每一個對手投、有落點的球呼叫一次（考試用）。回傳 (Suggester, Predictor, Habits)"""
    import guess
    import predict
    family = family or {}
    sug = guess.Suggester()
    pred = predict.Predictor(family=family, menu_model=menu_model)
    hab = Habits()
    for r in rows:
        feed(r, sug, pred, hab, family, on_pitch)
    return sug, pred, hab


def feed(r, sug, pred, hab, family=None, on_pitch=None, cards=None):
    """一球放進三個模型（先算這一球投之前的機率給 Habits 學）"""
    import predict
    family = family or {}
    c = predict._card(r)
    g = predict.group(r.get('balls'), r.get('strikes'))
    d0 = p0 = None
    if c and g and r.get('pitcher_side') in ('opp', '', None) and r.get('result') in ('STRIKE', 'BALL', 'CONTACT'):
        cs = cards or ([c] + [x for x in family.get(c, ()) if x != c])
        import guess
        d0, _ = sug.dist(cs, r.get('balls'), r.get('strikes'), guess._hand(r))
        p0 = pred.zone_p(cs, r.get('balls'), r.get('strikes')) if pred is not None else None
        if on_pitch is not None and r.get('pitcher_side') == 'opp':
            ctx = hab.ctx(r)
            pls = players_of(r)
            out = {'d0': d0, 'p0': p0}
            if d0:
                out['d1'], out['why'] = hab.cells(d0, pls, ctx)
            if p0 is not None:
                out['p1'], out['zwhy'] = hab.zone(p0, pls, ctx, g)
            on_pitch(r, out)
    hab.feed(r, d0, p0)
    sug.add(r)
    if pred is not None:
        pred.add(r)


def _pick(d):
    return max(CELLS, key=lambda c: (d[c], -abs(c[0] - 1) - abs(c[1] - 1)))


def exam(rows, family=None, only=None):
    """照時間考：建議框猜中格子（現在的 vs 加上習慣）、好球帶內（log loss／猜中）。only：只算這些場次"""
    st = Counter()
    games = defaultdict(Counter)

    def on(r, o):
        if only is not None and r.get('game') not in only:
            return
        cell = cell_of(r)
        s = Counter()
        if cell is not None and o.get('d0'):
            s.update(n=1, base=_pick(o['d0']) == cell, hab=_pick(o['d1']) == cell, why=o.get('why') is not None)
        y = in_zone(r)
        if y is not None and o.get('p0') is not None:
            p0, p1 = min(.99, max(.01, o['p0'])), min(.99, max(.01, o['p1']))
            s.update(zn=1, z0=(p0 >= .5) == y, z1=(p1 >= .5) == y)
            s['ll0'] += -math.log(p0 if y else 1 - p0)
            s['ll1'] += -math.log(p1 if y else 1 - p1)
        st.update(s)
        games[r.get('game') or ''].update(s)
    _, _, hab = run(rows, family, on)
    return {'all': dict(st), 'games': {k: dict(v) for k, v in games.items()}}, hab


def summary(s):
    if not s.get('n') and not s.get('zn'):
        return ''
    parts = []
    if s.get('n'):
        parts.append(f"建議框猜中 {s['base'] * 100 / s['n']:.0f}% → 加上對手習慣 {s['hab'] * 100 / s['n']:.0f}%（{s['n']} 球）")
    if s.get('zn'):
        parts.append(f"好球帶內／外 {s['z0'] * 100 / s['zn']:.0f}% → {s['z1'] * 100 / s['zn']:.0f}%")
    return '對手習慣：' + '，'.join(parts)


def game_lines(hab, players, top=3):
    """這場的對手每個人過門檻的習慣 → 幾句話"""
    out = []
    for p in players:
        hs = hab.found([p])[:top]
        if hs:
            out.append(f"{p}：" + '；'.join(describe(h) for h in hs))
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import opponents
    import predict
    import paths
    family = {}
    try:
        import cardfamily
        family = cardfamily.update(paths.DB)
    except Exception as e:
        print(f'同選手的卡沒算成：{e}')
    rows = predict.sort_rows(opponents.load())
    res, hab = exam(rows, family)
    print(summary(res['all']) or '沒有資料')
    a = res['all']
    if a.get('zn'):
        print(f"好球帶內 log loss {a['ll0'] / a['zn']:.4f} → {a['ll1'] / a['zn']:.4f}")
    cnt = Counter(who(r) for r in rows if r.get('pitcher_side') == 'opp' and cell_of(r) is not None)
    for p, n in cnt.most_common():
        hs = hab.found([p], all_='--all' in argv)
        if not hs:
            continue
        print(f"\n{p}（{n} 球）")
        for h in hs[:12]:
            print('  ' + describe(h) + ('' if h['sig'] else '　（沒過門檻）'))


if __name__ == '__main__':
    main()
