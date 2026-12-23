# -*- coding: utf-8 -*-
"""用 TAB 投手卡的球種表幫「新球種N」取正名（v2.0.64；使用者 12/14 說做）。

字卡上的球種名字對不到樣板就暫時叫「新球種N」（cardreader.provisional），以前要等打完 Gemini 讀到 2 張一樣的字卡才有正名。
TAB 的球種表（tabcards.pitch_menu）把這張卡的 6 個球種名字都寫出來了：
  這張卡投了一個新球種（≥ MIN_THROWN 球），而表上「字卡讀法認不得的名字」（沒有字卡樣板）只剩一個、表上也沒有認不出來的格（?）
  → 那個新球種就是它。
另外比字的寬度：新球種N 存的字寬（1360 字卡的像素）跟那個名字照字數估的寬度（中文 13.3、英數 7.1、加 4.1；
427 個樣板平均差 2.2、95% 在 5.7 內）差超過 WIDTH_TOL 就不取——擋掉「糊掉的已知球種被當成新球種」那種。
- 比賽中：收集器每次讀到球種表、每一球記完都看一次（tracker），取到就當下換掉（cardreader 之後讀到的、這次記的球、手機都顯示正名），
  收尾才寫進別名檔（labels.add_alias，by='menu'，跟 Gemini 取的一樣可以 `python engine/judge.py --undo --kind alias` 拿掉）。
- 以前的場次：`python engine/menunames.py [--apply]`（列出來；--apply 才寫）；打完自動學（tools/nightly.py）也跑一次。
- Gemini 已經取了名字的不改；跟球種表不一樣的列出來（conflicts：例如 12/13 新球種63 Gemini 讀「豪哥螺旋」）。
"""
import os
import re
from collections import Counter, defaultdict

MIN_THROWN = 2          # 這張卡投了這個新球種幾球以上才算
WIDTH_TOL = 8.0         # 新球種的字寬跟名字估的寬度最多差幾像素
W_CJK, W_ASC, W_BASE = 13.32, 7.11, 4.14


def expected_width(name):
    """字卡上這個名字大約多寬（1360 字卡的像素）"""
    cj = sum(1 for ch in name if ord(ch) > 0x2E80)
    return W_CJK * cj + W_ASC * (len(name) - cj) + W_BASE


def card_known_names(lossy=False):
    """字卡讀法認得的名字（有樣板的；比賽當下用 name，影片多 vname）"""
    import cardreader
    T = cardreader._templates()
    return {lab for lab, _, _ in (T['lname'] if lossy else T['name'])}


def new_widths(npz_path):
    """新球種資料庫（db\\new_pitch_names.npz）→ {新球種N: 字寬}"""
    out = {}
    if not npz_path or not os.path.exists(npz_path):
        return out
    import numpy as np
    try:
        z = np.load(npz_path)
    except (OSError, ValueError):
        return out
    for k in z.files:
        if k.startswith('w|'):
            out[k[2:]] = float(z[k][0])
    return out


def propose(menu, thrown, widths, known):
    """menu：[(球種, 等級)…]（多數決的球種表；認不出來的格是 '?'）；thrown：Counter(這張卡投的球種，新球種用原本的「新球種N」)；
    widths：{新球種N: 字寬}；known：字卡認得的名字。→ (新球種N, 正名, 說明) 或 None"""
    if not menu:
        return None
    names = [n for n, _ in menu]
    if any((not n) or n == '?' for n in names):
        return None
    unknown = [n for n in dict.fromkeys(names) if n not in known and n not in thrown]
    news = [lab for lab, c in thrown.items() if str(lab).startswith('新球種') and c >= MIN_THROWN]
    if len(unknown) != 1 or len(news) != 1:
        return None
    lab, name = news[0], unknown[0]
    w = widths.get(lab)
    if w is None or abs(w - expected_width(name)) > WIDTH_TOL:
        return None
    return lab, name, f'球種表 {"、".join(names)}；投了 {lab} {thrown[lab]} 球；字寬 {w:.0f}／估 {expected_width(name):.0f}'


class Live:
    """比賽中（收集器）：一張卡讀到球種表、投了新球種 → 當下取名字"""

    def __init__(self, lossy=False):
        self.known = None
        self.lossy = lossy
        self.done = {}            # 新球種N → (正名, 卡, 說明)

    def check(self, card, menu_votes, rows):
        """menu_votes：tracker.pit_menu[卡]（Counter）；rows：這次記到的每一球。→ (新球種N, 正名) 或 None（取到就改 rows、cardreader 的別名）"""
        if not card or not menu_votes:
            return None
        import cardreader
        import tabcards
        # 投過的球種用現在的名字（有正名的新球種讀到就是正名、這次取過的也已經換掉）→ 剩下的「新球種N」都是還沒有正名的
        thrown = Counter(r.get('pitch') for r in rows if r.get('pitcher_id') == card and r.get('pitch'))
        if not any(str(k).startswith('新球種') for k in thrown):
            return None
        menu = tabcards.parse_menu(tabcards.menu_vote(menu_votes))
        if self.known is None:
            self.known = card_known_names(self.lossy)
        widths = {lab: w for lab, _, w in cardreader._new_items()}
        p = propose(menu, thrown, widths, self.known)
        if not p:
            return None
        lab, name, why = p
        self.done[lab] = (name, card, why)
        if cardreader._NEW.get('alias') is None:
            cardreader._NEW['alias'] = {}
        cardreader._NEW['alias'][lab] = name
        for r in rows:
            if r.get('pitch') == lab:
                r['pitch_raw'] = lab
                r['pitch'] = name
        return lab, name

    def save(self, db_folder, game=''):
        """收尾：這次取的名字寫進別名檔（by='menu'）→ 寫了幾個"""
        if not self.done:
            return 0
        import labels
        sp = labels.space_for_folder(db_folder)
        n = 0
        for lab, (name, card, why) in self.done.items():
            n += bool(labels.add_alias(sp, lab, name, {'by': 'menu', 'game': game, 'card': card, 'evidence': why}))
        return n


def from_rows(rows, db_folders):
    """以前的場次：store.load() 的球 → (提議 [(space, 新球種N, 正名, 卡, 說明)], 跟現在正名不一樣的 [(space, 新球種N, 現在的, 球種表的, 卡)])。
    db_folders：{space: 那個資料庫資料夾}（找 new_pitch_names.npz 的字寬）"""
    import labels
    import tabcards
    al = labels.aliases()
    by = defaultdict(lambda: {'menu': Counter(), 'thrown': Counter(), 'named': Counter(), 'space': None})
    for r in rows:
        sp = r.get('space') or 'main'
        k = (sp, r.get('pitcher_id') or '')
        if not k[1]:
            continue
        d = by[k]
        d['space'] = sp
        if r.get(tabcards.MENU_FIELD):
            d['menu'][r[tabcards.MENU_FIELD]] += 1
        if r.get('pitch'):                       # 現在的名字（有正名的新球種已經換成正名）
            d['thrown'][r['pitch']] += 1
        if str(r.get('pitch_raw') or '').startswith('新球種'):
            d['named'][r['pitch_raw']] += 1
    known_live, known_video = card_known_names(False), card_known_names(True)
    widths = {sp: new_widths(os.path.join(f, 'new_pitch_names.npz')) for sp, f in db_folders.items()}
    out, conflicts, seen = [], [], set()
    for (sp, card), d in sorted(by.items()):
        if not d['menu'] or sp not in widths:
            continue
        menu = tabcards.parse_menu(tabcards.menu_vote(d['menu']))
        thrown = d['thrown']
        named = al.get(sp, {})
        known = known_live if sp == 'main' else known_video
        p = propose(menu, thrown, widths[sp], known)        # 還沒有正名的新球種
        if p and (sp, p[0]) not in seen:
            seen.add((sp, p[0]))
            out.append((sp, p[0], p[1], card, p[2]))
        # 已經有正名（Gemini）的：把那個名字換回「新球種N」再問球種表一次，不一樣就列出來
        for lab, c in d['named'].items():
            x = named.get(lab)
            if not x:
                continue
            t = Counter({k: v for k, v in thrown.items() if k != x and not str(k).startswith('新球種')})
            t[lab] = c
            p2 = propose(menu, t, widths[sp], known)
            if p2 and p2[0] == lab and _norm(p2[1]) != _norm(x):
                conflicts.append((sp, lab, x, p2[1], card))
    return out, conflicts


def _norm(s):
    import unicodedata
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(s)))


def db_folders():
    """{space: 資料庫資料夾}：平常比賽（main）＋這台的直播資料庫"""
    import labels
    import paths
    out = {'main': paths.DB}
    vroot = os.path.join(paths.DATA, 'video')
    for kind in ('db_own', 'db_other'):
        f = os.path.join(vroot, kind)
        if os.path.isdir(f):
            out[labels.space_for_folder(f)] = f
    return out


def run(apply=False, log=print, rows=None):
    """以前的場次全部看一次 → (取了幾個, 報告用的幾行)"""
    if rows is None:
        import store
        rows = store.load(include_other=True, include_watch=True)
    props, conflicts = from_rows(rows, db_folders())
    n = 0
    if apply:
        import labels
        for sp, lab, name, card, why in props:
            n += bool(labels.add_alias(sp, lab, name, {'by': 'menu', 'card': card, 'evidence': why}))
    for sp, lab, name, card, why in props:
        log(f'[球種表取名] {sp} {lab} → {name}（{card}；{why}）')
    for sp, lab, cur, mn, card in conflicts:
        log(f'[球種表取名] 不一樣：{sp} {lab} 現在是「{cur}」，球種表是「{mn}」（{card}）')
    lines = []
    if props or conflicts:
        lines.append(f'球種表幫新球種取正名：{len(props)} 個' + (f'（寫了 {n} 個）' if apply else '')
                     + (f'；跟 Gemini 取的不一樣 {len(conflicts)} 個：' + '、'.join(f'{lab}「{cur}」vs「{mn}」' for _, lab, cur, mn, _ in conflicts[:5])
                        if conflicts else ''))
    return n, lines


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='用 TAB 球種表幫「新球種N」取正名（以前的場次）')
    ap.add_argument('--apply', action='store_true', help='寫進別名檔（不加只列出來）')
    a = ap.parse_args(argv)
    n, lines = run(a.apply)
    for x in lines:
        print(x)
    if not lines:
        print('沒有可以取的')
    return 0


if __name__ == '__main__':
    import sys
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
