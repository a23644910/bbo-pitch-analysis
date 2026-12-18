# -*- coding: utf-8 -*-
"""預測對手下一球＋自我考試（P4 第一版）。

用以前的球（opponents.load：比賽當下＋自己直播）預測對手的下一球：
- 球種：這張卡在這個球數群（第一球／投手領先／平手／投手落後／兩好球／滿球數）的比例，樣本少時往這張卡全部的比例靠（α=4）。
  12/9 用四部直播對手投的 1,054 球一球一球考（每球只用它之前的資料）：這張卡之前有 ≥10 球時，第一名猜中 53%、前兩名 72%。
  加「上一球是什麼」「這場到目前的比例」都沒有更準——球種主要看卡（每張卡有一顆招牌球，約一半都丟它）。
  v2.0.32：再往「這個人用這張卡」的比例靠（隊友共用同一張卡、配球不一樣）：12/8 以後的對手第一名 45% → 50%（見 MIN_PLAYER）。
- 好球帶內的機率：所有對手在這個球數群好球帶內的比例，再往這張卡在這個球數群的比例調（α=8）：內／外猜中 71%
  （一律猜好球帶內 54%）。好球帶用分左右打的白框（v2.0.26 重算）：第一球 72% 在好球帶內、0-2 只有 16%、1-2 21%、2-2 25%、
  投手落後 69～90%。

exam(rows)：照時間一球一球考（只用那一球之前的資料），回傳猜中率；比賽收尾寫進賽後摘要（這場的成績＋全部紀錄的成績）。
用法：python engine/predict.py exam   （全部紀錄考一次，列每一場的成績）
"""
import os
import sys
from collections import Counter, defaultdict

A_TYPE = 4.0        # 球種：這個球數群的比例往這張卡全部的比例靠多少
A_ZONE_GRP = 5.0    # 好球帶內：球數群往全部靠
A_ZONE_CARD = 8.0   # 好球帶內：這張卡的球數群往所有對手的球數群靠
MIN_SHOW = 10       # 這張卡之前少於這麼多球：球種不給預測（只給好球帶內的機率，那個看球數就有用）
# 球種再看「誰投的」（v2.0.32）：2v2 隊友會共用同一張投手卡，兩個人配球不一樣，只看卡會混在一起。
# 這個人用這張卡投過 ≥ MIN_PLAYER 球，就往他自己的比例靠（權重 n／(n＋A_PLAYER)）。
# 12/10 用 7 部直播＋比賽當下考 12/8 以後的對手 374 球：第一名 45% → 50%、前兩名 68% → 72%（黑卡 48% → 55%、65% → 71%）；
# 全部紀錄 1,143 球 47% → 50%、67% → 69%。MIN_PLAYER 3～5、A_PLAYER 2～8 都差不多；好球帶內外加玩家沒有更準（76% 一樣）。
MIN_PLAYER = 5
A_PLAYER = 4.0
# 同一個選手的卡一起算（v2.0.33，cardfamily）：名字一樣（不看年份、卡色）的卡，資料合在一起當底，再往這張卡自己的靠
# （權重 n／(n＋A_FAM)）。這張卡自己不到 10 球、同選手的卡加起來夠就能猜。12/10 考 12/8 以後的對手：
# 有猜球種的球 374 → 453，多出來的第一名 46%、前兩名 70%，整體準度不變。
# 例外（韓版／台版、黃卡以下 vs 紅卡以上…球種不一樣）：兩張卡都投過 ≥ CONFLICT_MIN 球，
# 一張的主要球種（≥ CONFLICT_SHARE）另一張一次都沒投過 → 不合在一起。
A_FAM = 6.0
CONFLICT_MIN = 15
CONFLICT_SHARE = 0.15
# 投手卡的球種表（v2.0.64，TAB 讀的 pit_menu）：卡上 6 個球種各會丟幾成，用「特殊球種（只有 ≤2 張卡有的名字）、強化、四縫線、
# 第幾格、等級」學出來（softmax，球數群另外調特殊／強化／四縫線）。12/14 用比賽當下 4,925 球（157 張卡有球種表）、卡分 5 份輪流考：
# 卡以前不到 10 球（以前不猜）的 864 球：猜得出 833 球，第一名 37%、前兩名 57%（照「全部紀錄最常見」排表上的名字只有 14%／32%）；
# 卡以前 ≥10 球的也往球種表靠一點（A_MENU）：第一名 55% → 55.4%、前兩名 74% → 74.6%。
# 特殊球種平均佔 35%、強化 28%、四縫線 12%、其他 11%；第 2 格（變速球那格）只有 4%。
A_MENU = 3.0
MENU_SPECIAL_CARDS = 2     # 球種表上出現在 ≤ 這麼多張卡的名字＝特殊球種
_GRADE = {'下': 0, '中': 1, '上': 2, '最上': 3, '超上': 4, '極上': 5}
_GROUPS = ('first', 'ahead', 'even', 'behind', 'two', 'full')


class MenuModel:
    """投手卡球種表 → 每個球種會丟幾成（v2.0.64）"""

    def __init__(self, rows=(), menus=None):
        import tabcards
        self.menus = menus if menus is not None else tabcards.menu_of(rows)
        self.oncards = Counter()
        for m in self.menus.values():
            for n, _ in set(m):
                self.oncards[n] += 1
        self.w = None
        X, M, Y = [], [], []
        for r in rows:
            m = self.menus.get(_card(r))
            p = r.get('pitch')
            if not m or not p or r.get('result') not in ('STRIKE', 'BALL', 'CONTACT'):
                continue
            names = [n for n, _ in m]
            if p not in names:
                continue
            x, mk = self._x(m, group(r.get('balls'), r.get('strikes')))
            X.append(x)
            M.append(mk)
            Y.append(names.index(p))
        if len(Y) >= 50:
            self.w = self._fit(X, M, Y)

    def _x(self, menu, g):
        import numpy as np
        X = np.zeros((6, 9 + 3 * len(_GROUPS)), np.float32)
        mk = np.zeros(6, bool)
        for i, (n, gr) in enumerate(menu[:6]):
            if not n or n == '?':
                continue
            mk[i] = True
            cat = (n == '四縫線', n.startswith('強化'), self.oncards[n] <= MENU_SPECIAL_CARDS and not n.startswith('強化'))
            X[i, 0] = 1.0
            X[i, 1:4] = cat
            if i >= 1:
                X[i, 3 + i] = 1.0          # 第幾格（第 1 格當基準）
            X[i, 8] = _GRADE.get(gr, 2) / 5.0
            if g in _GROUPS:
                j = _GROUPS.index(g)
                X[i, 9 + 3 * j:12 + 3 * j] = cat
        return X, mk

    @staticmethod
    def _fit(X, M, Y, l2=1.0, iters=300, lr=5.0):
        import numpy as np
        X, M, Y = np.array(X), np.array(M), np.array(Y)
        w = np.zeros(X.shape[2])
        N = len(Y)
        for _ in range(iters):
            s = np.where(M, X @ w, -1e9)
            s -= s.max(axis=1, keepdims=True)
            p = np.exp(s) * M
            p /= p.sum(axis=1, keepdims=True)
            g = (X[np.arange(N), Y] - np.einsum('ni,nid->nd', p, X)).sum(0) - l2 * w
            w += lr * g / N
        return w

    def prior(self, menu, g):
        """→ {球種: 機率}（表上認不出來的格不算）"""
        import numpy as np
        if self.w is None or not menu:
            return {}
        X, mk = self._x(menu, g)
        if not mk.any():
            return {}
        s = np.where(mk, X @ self.w, -1e9)
        p = np.exp(s - s.max()) * mk
        p /= p.sum()
        out = Counter()
        for (n, _), v in zip(menu[:6], p):
            if n and n != '?':
                out[n] += float(v)
        return dict(out)


def family_conflict(a, b):
    """兩張卡投過的球種（Counter）對不上 → True"""
    na, nb = sum(a.values()), sum(b.values())
    if na < CONFLICT_MIN or nb < CONFLICT_MIN:
        return False
    for x, nx, y in ((a, na, b), (b, nb, a)):
        for p, n in x.items():
            if not p.startswith('新球種') and n / nx >= CONFLICT_SHARE and not y.get(p):
                return True
    return False


def group(b, s):
    """球數群（跟手機 HUD 一樣）"""
    try:
        b, s = int(b), int(s)
    except (TypeError, ValueError):
        return None
    if b == 0 and s == 0:
        return 'first'
    if s == 2 and b == 3:
        return 'full'
    if s == 2:
        return 'two'
    if s > b:
        return 'ahead'
    if b > s:
        return 'behind'
    return 'even'


GROUP_NAME = {'first': '第一球', 'ahead': '投手領先', 'even': '平手', 'behind': '投手落後', 'two': '兩好球', 'full': '滿球數'}


def _card(r):
    return r.get('card') or r.get('pitcher_id') or ''


def _player(r):
    """誰投的：直播裡接上的編號優先（pitcher_u），比賽當下的是 pitcher_player"""
    return r.get('pitcher_u') or r.get('pitcher_player') or ''


def _blend(ctx, prior, a):
    n = sum(ctx.values())
    keys = set(ctx) | set(prior)
    return {k: (ctx.get(k, 0) + a * prior.get(k, 0)) / (n + a) for k in keys}


def _norm(c):
    n = sum(c.values())
    return {k: v / n for k, v in c.items()} if n else {}


class Predictor:
    def __init__(self, rows=(), family=None, menu_model=None):
        self.family = family or {}               # card → [同一個選手的其他卡]（cardfamily）
        self.types = defaultdict(Counter)        # card → 球種
        self.types_g = defaultdict(Counter)      # (card, 球數群) → 球種
        self.zone = defaultdict(lambda: [0, 0])  # key → [有落點的球, 在好球帶內]
        rows = list(rows)
        if menu_model is None and rows:
            try:
                menu_model = MenuModel(rows)
            except Exception as e:                # 球種表學不成不影響預測
                print(f'[預測] 球種表模型沒學成：{e}')
        self.menu_model = menu_model            # v2.0.64：投手卡的球種表（沒有就跟以前一樣）
        for r in rows:
            self.add(r)

    def add(self, r):
        from opponents import _in_zone
        if r.get('result') not in ('STRIKE', 'BALL', 'CONTACT'):
            return
        card, g = _card(r), group(r.get('balls'), r.get('strikes'))
        if g is None:
            return
        if card and r.get('pitch'):
            self.types[card][r['pitch']] += 1
            self.types_g[(card, g)][r['pitch']] += 1
            pl = _player(r)
            if pl:
                self.types[('pl', pl, card)][r['pitch']] += 1
                self.types_g[('pl', pl, card, g)][r['pitch']] += 1
        y = _in_zone(r)
        if y is None:
            return
        keys = [('cg', card, g)] if card else []
        if r.get('pitcher_side') in ('opp', '', None):   # 對手投的（舊紀錄沒有這欄也算）
            keys += [('all',), ('g', g)]
        for k in keys:
            self.zone[k][0] += 1
            self.zone[k][1] += int(y)

    def _zp(self, key, prior, a):
        n, y = self.zone[key] if key in self.zone else (0, 0)
        return (y + a * prior) / (n + a), n

    def predict(self, cards, balls, strikes, players=(), menu=None):
        """cards：這張卡的編號（直播裡接上的別名也一起給）；players：誰投的（別名也一起給，可以不給）；
        menu：這張卡的球種表 [(球種, 等級)…]（不給就用以前紀錄裡的）。回傳
        {'mix': [[球種, 機率%]…前 3], 'n_card': 這張卡以前幾球有球種, 'n_player': 這個人用這張卡幾球,
         'zone_in': 好球帶內 %, 'zone_n': 這張卡這個球數群有落點的球}"""
        cards = [c for c in (cards if isinstance(cards, (list, tuple)) else [cards]) if c]
        players = [p for p in (players if isinstance(players, (list, tuple)) else [players]) if p]
        g = group(balls, strikes)
        if g is None:
            return None
        tc, tg, pc, pg_ = Counter(), Counter(), Counter(), Counter()
        zn, zy = 0, 0
        for c in cards:
            tc.update(self.types.get(c, {}))
            tg.update(self.types_g.get((c, g), {}))
            for pl in players:
                pc.update(self.types.get(('pl', pl, c), {}))
                pg_.update(self.types_g.get(('pl', pl, c, g), {}))
            if ('cg', c, g) in self.zone:
                n, y = self.zone[('cg', c, g)]
                zn, zy = zn + n, zy + y
        # 同一個選手的其他卡（球種對不上的不算）
        fa, fg = Counter(tc), Counter(tg)
        n_fam = 0
        for d in sorted({d for c in cards for d in self.family.get(c, ())} - set(cards)):
            td = self.types.get(d)
            if not td or family_conflict(tc, td):
                continue
            fa.update(td)
            fg.update(self.types_g.get((d, g), {}))
            n_fam += 1
        out = {'group': g, 'n_card': sum(tc.values()), 'n_family': sum(fa.values()) - sum(tc.values()),
               'n_player': sum(pc.values()), 'mix': [], 'zone_n': zn}
        mm = self.menu_model
        if menu is None and mm is not None:
            menu = next((mm.menus[c] for c in cards if c in mm.menus), None)
        pr = mm.prior(menu, g) if (mm is not None and menu) else {}
        if pr and sum(fa.values()) < MIN_SHOW:     # 以前球少（以前不猜）：照球種表猜，有幾球就往那幾球靠
            p = _blend(fa, pr, A_MENU)
            out['mix'] = [[k, round(v * 100)] for k, v in sorted(p.items(), key=lambda x: -x[1])[:3]]
            out['menu'] = True
        elif sum(fa.values()) >= MIN_SHOW:
            p = _blend(fg, _norm(fa), A_TYPE)
            nc = out['n_card']
            if n_fam and nc:                 # 往這張卡自己的靠
                pcard = _blend(tg, _norm(tc), A_TYPE)
                w = nc / (nc + A_FAM)
                p = {k: w * pcard.get(k, 0) + (1 - w) * p.get(k, 0) for k in set(p) | set(pcard)}
            n = out['n_player']
            if n >= MIN_PLAYER:            # 這個人用這張卡投過夠多球：往他自己的比例靠
                pp = _blend(pg_, _norm(pc), A_TYPE)
                w = n / (n + A_PLAYER)
                p = {k: w * pp.get(k, 0) + (1 - w) * p.get(k, 0) for k in set(p) | set(pp)}
            if pr:                         # 球種表也算一點（A_MENU 球的份量）
                nn = sum(fa.values())
                p = {k: (nn * p.get(k, 0) + A_MENU * pr.get(k, 0)) / (nn + A_MENU) for k in set(p) | set(pr)}
            out['mix'] = [[k, round(v * 100)] for k, v in sorted(p.items(), key=lambda x: -x[1])[:3]]
        out['zone_in'] = round(self._zone(zy, zn, g) * 100)
        return out

    def _zone(self, zy, zn, g):
        pa, _ = self._zp(('all',), 0.5, 1.0)
        pg, _ = self._zp(('g', g), pa, A_ZONE_GRP)
        return (zy + A_ZONE_CARD * pg) / (zn + A_ZONE_CARD)

    def zone_p(self, cards, balls, strikes):
        """好球帶內的機率（0～1，跟 predict 的 zone_in 一樣、沒四捨五入；v2.0.74 habits 用）"""
        g = group(balls, strikes)
        if g is None:
            return None
        zn = zy = 0
        for c in dict.fromkeys(c for c in (cards if isinstance(cards, (list, tuple)) else [cards]) if c):
            if ('cg', c, g) in self.zone:
                n, y = self.zone[('cg', c, g)]
                zn, zy = zn + n, zy + y
        return self._zone(zy, zn, g)


def exam(rows, only=None, is_target=None, family=None):
    """照時間一球一球考：每一球只用它之前的資料預測，再放進資料。rows 要照時間排好。
    only：只算這些場次（例如這次開著打的）；is_target：哪些球要考（預設對手投的）；family：同一個選手的卡（cardfamily）。
    回傳 {'type_n', 'top1', 'top2', 'zone_n', 'zone_hit', 'base_hit', 'games': {場次: 同樣的欄位}}"""
    from opponents import _in_zone
    is_target = is_target or (lambda r: r.get('pitcher_side') == 'opp')
    try:   # 球種表模型（v2.0.64）：卡的球種表是卡本身的資料，用全部紀錄學（不是那一球的答案）
        mm = MenuModel(rows)
    except Exception:
        mm = None
    P = Predictor(family=family, menu_model=mm)
    tot = Counter()
    games = defaultdict(Counter)
    for r in rows:
        game = r.get('game') or ''
        if is_target(r) and (only is None or game in only):
            p = P.predict([_card(r)], r.get('balls'), r.get('strikes'), [_player(r)])
            if p is not None:
                st = Counter()
                if r.get('pitch') and p['mix']:
                    st['type_n'] += 1
                    top = [k for k, _ in p['mix']]
                    st['top1'] += top[0] == r['pitch']
                    st['top2'] += r['pitch'] in top[:2]
                y = _in_zone(r)
                if y is not None:
                    st['zone_n'] += 1
                    st['zone_hit'] += (p['zone_in'] >= 50) == y
                    st['base_hit'] += bool(y)            # 一律猜「好球帶內」的成績（比較用）
                tot.update(st)
                games[game].update(st)
        P.add(r)
    out = dict(tot)
    out['games'] = {g: dict(c) for g, c in games.items()}
    return out


def pct(a, b):
    return f'{a * 100 / b:.0f}%' if b else '—'


def summary(e):
    """exam 的結果 → 一句話"""
    parts = []
    if e.get('type_n'):
        parts.append(f"球種第一名猜中 {pct(e.get('top1', 0), e['type_n'])}、前兩名 {pct(e.get('top2', 0), e['type_n'])}"
                     f"（{e['type_n']} 球）")
    if e.get('zone_n'):
        parts.append(f"好球帶內／外猜中 {pct(e.get('zone_hit', 0), e['zone_n'])}（一律猜好球帶內是 "
                     f"{pct(e.get('base_hit', 0), e['zone_n'])}，{e['zone_n']} 球）")
    return '；'.join(parts) or '沒有可以考的球（對手投的球太少，或這張卡以前沒遇過）'


def sort_rows(rows):
    def t(r):
        try:
            return float(r.get('unix_time') or 0)
        except ValueError:
            return 0.0
    return sorted(rows, key=lambda r: (t(r), r.get('game') or '', int(float(r.get('idx') or 0))))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != 'exam':
        print(__doc__)
        return 1
    import opponents
    rows = sort_rows(opponents.load())
    try:
        import cardfamily
        family = cardfamily.update()
    except Exception as ex:
        print(f'（同選手的卡沒算成：{ex}）')
        family = {}
    e = exam(rows, family=family)
    print(f'全部紀錄（{len(rows)} 球）：{summary(e)}')
    for g, st in sorted(e['games'].items()):
        if st.get('type_n') or st.get('zone_n'):
            print(f'  {g}：{summary(st)}')
    return 0


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.exit(main())
