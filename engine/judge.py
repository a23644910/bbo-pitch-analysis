# -*- coding: utf-8 -*-
"""Gemini 判讀（v2.0.57，P2-3）：比賽結束後，讓 Gemini 看程式看不懂的小圖，有把握的自動取名、其他的寫進報告。

比賽中不做任何事。收集器收尾（打包完）在背景開一個低優先的「python engine/judge.py --pending」（沒有金鑰就不開）；
每晚排程（tools/nightly.py）也會補跑這台還沒判讀的場次。

每一場（場次資料夾裡的 issues.json，engine/issues.py 寫的）：
1. 新球種取正名：同一個「新球種N」拿 2 張字卡各問一次（球種、球速、STRIKE/BALL）。
   兩張讀到的球種一樣、STRIKE/BALL 跟程式一樣、球速跟程式讀的差不到 0.15（證明 Gemini 看的是同一張字卡、讀得清楚）
   → 自動用正名（labels.py 的別名：以前的球、之後讀到的都用正名）。只有一張、兩張不一樣、看不清楚 → 不改，寫進報告。
   同一個新球種最多試 3 場（MAX_ATTEMPTS）。
2. 字卡抽查：程式讀到但可疑的（球種可能認錯 check_pitch、球速不合理、球速／球種沒讀到）＋每場隨機 3 張讀得好好的字卡，
   Gemini 也讀一次對答案。**只記錄、不改紀錄**：球速一樣但球種不一樣＝其中一邊認錯 → 每晚整理成 GitHub issue。
3. 新投手卡、新玩家取名字：名字條圖問一次，讀得清楚就寫進 pitchers.json（name_by gemini；原本有名字的不改）。
   玩家的遊戲 ID 只存在你的資料庫（雲端硬碟），不會放上 GitHub。

輸出：場次資料夾的 judge.json、judge.md；有改名字就重寫 issues.*；結果複製一份到雲端 learned\\reports\\<場次>\\（每晚整理用）。

    python engine/judge.py 場次資料夾 [--force]          ← 判讀一場
    python engine/judge.py --pending [--max-games N]      ← 這台還沒判讀的場次（新的先）
    python engine/judge.py --list                         ← 列出自動取的名字
    python engine/judge.py --undo [--since 2026-12-12] [--kind alias|card|player]   ← 拿掉自動取的名字
"""
import argparse
import datetime
import glob
import json
import os
import subprocess
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402
import labels  # noqa: E402
import gemini  # noqa: E402

VERSION = 1             # 判讀規則改了就 +1，--pending 會重跑舊的
SAME_NAME_CARDS = 3     # 不同的「新球種N」合起來要幾張不同的字卡讀到同一個名字才取名（v2.0.82）
MAX_ATTEMPTS = 3        # 同一個「新球種N」最多試幾場（看不清楚的不要每場都問）
SPEED_TOL = 0.15        # Gemini 讀的球速跟程式讀的差這麼多以內＝讀的是同一張字卡
SPOT = 3                # 每場抽查幾張讀得好好的字卡
MAX_CHECKS = 8          # 每場最多抽查幾張可疑的字卡
MAX_NAMES = 20          # 每場最多取幾個名字（新投手卡＋新玩家）
MAX_GROUPS = 15         # 每場最多問幾個新球種
LOCK_MIN = 60           # 分鐘：判讀中的鎖檔超過這麼久就當作上次沒結束乾淨
CARD_SCALE, BAR_SCALE = 3, 4      # 小圖放大幾倍再給 Gemini

PROMPT_CARD = (
    '這是手機遊戲《全民打棒球2》投完一球後畫面上的字卡（小圖，已放大）。三行：第一行判定（STRIKE 或 BALL）；'
    '第二行球種名稱（常是英文縮寫＋中文，例如「BD卡特球」「S-曲球」「強化s-curv」「PN蝴蝶球」「火車滑球」）；'
    '第三行球速（例如「146.7 Km/h」）。請照圖上一模一樣的字回答：不要猜、不要翻譯、不要改大小寫或符號，'
    '球速只回數字（例如 146.7）。有任何一個字看不清楚就把 readable 設成 false。')
SCHEMA_CARD = {'type': 'OBJECT', 'properties': {
    'readable': {'type': 'BOOLEAN'}, 'result': {'type': 'STRING'},
    'pitch': {'type': 'STRING'}, 'speed': {'type': 'NUMBER', 'nullable': True}},
    'required': ['readable', 'result', 'pitch', 'speed']}
PROMPT_CARDBAR = (
    '這是手機遊戲《全民打棒球2》投手卡的名字條（小圖，已放大）。左邊可能有守備位置（SP、RP、CP）、'
    '接著可能有兩位數年份（例如 99、14），再來是選手名字（中文、英文或縮寫，例如「P.尼克羅」「布來恩.B.D」），'
    '最右邊是天氣圖示（不用管）。請照圖上一模一樣的字回答年份（沒有就空字串）和選手名字（不含守備位置和年份），'
    '不要猜；有字看不清楚就把 readable 設成 false。')
SCHEMA_CARDBAR = {'type': 'OBJECT', 'properties': {
    'readable': {'type': 'BOOLEAN'}, 'year': {'type': 'STRING'}, 'name': {'type': 'STRING'}},
    'required': ['readable', 'year', 'name']}
PROMPT_PLAYER = (
    '這是手機遊戲《全民打棒球2》2v2 隊伍欄裡一位玩家的遊戲 ID（小圖，已放大）。請照圖上一模一樣的字回答'
    '（大小寫、數字、符號、中文都要一樣；1P～6P 這種位置標籤不算），不要猜；有字看不清楚就把 readable 設成 false。')
SCHEMA_PLAYER = {'type': 'OBJECT', 'properties': {'readable': {'type': 'BOOLEAN'}, 'name': {'type': 'STRING'}},
                 'required': ['readable', 'name']}
# v2.0.64：TAB 投手卡球種表裡認不出來的名字（收集器收尾存的 tab_unknown\）
PROMPT_TABNAME = (
    '這是手機遊戲《全民打棒球2》TAB 畫面投手卡「球種表」的一格（小圖，已放大）。左邊是球種名字（常是英文縮寫＋中文，'
    '例如「BD卡特」「S-曲球」「強化s-curv」「豪哥螺旋」「DY滑球」），右邊是等級（上、最上、超上、極上、中、下）。'
    '請照圖上一模一樣的字回答球種名字（不含等級）：不要猜、不要翻譯、不要改大小寫或符號；'
    '有任何一個字看不清楚、或被游標、箭頭擋住，就把 readable 設成 false。')
MAX_TAB = 8             # 每場最多問幾組認不出來的球種表名字（每組問 2 張）
TAB_SCALE = 5


# ---------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------
def _read_json(p, default=None):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(p, data):
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def norm(s):
    """比名字用：全形→半形、拿掉空白"""
    return ''.join(unicodedata.normalize('NFKC', str(s or '')).split())


_KNOWN = {}


def known_names():
    """內建＋學到的球種樣板名字：{norm: 原本的寫法}（Gemini 讀到的跟已知的一樣時用這個寫法）"""
    if not _KNOWN:
        try:
            import cardreader
            T = cardreader._templates()
            for lab, _, _ in T['name'] + T['vname']:
                _KNOWN.setdefault(norm(lab), lab)
        except Exception:
            pass
    return _KNOWN


def png(path, scale):
    """小圖 → 放大後的 PNG bytes（中文路徑也行）；讀不到 None"""
    try:
        import cv2
        import numpy as np
        im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if im is None:
            return None
        im = cv2.resize(im, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        ok, b = cv2.imencode('.png', im)
        return b.tobytes() if ok else None
    except Exception:
        return None


def _meta(gd):
    return _read_json(os.path.join(gd, 'meta.json'), {}) or {}


def _is_video(meta):
    return bool(meta.get('video'))


def _source(meta):
    return f"video_{(meta.get('video') or {}).get('kind', 'other')}" if _is_video(meta) else 'live'


def _db_folder(gd, meta):
    if _is_video(meta):
        import store
        return store.video_db_folder(gd, meta)
    return paths.DB


def _issues(gd, db_folder, source):
    d = _read_json(os.path.join(gd, 'issues.json'))
    if not d:
        import issues
        issues.write(gd, db_folder, source=source)
        d = _read_json(os.path.join(gd, 'issues.json'), {}) or {}
    return d.get('issues') or []


def _rows(gd):
    import csv
    p = os.path.join(gd, 'pitches.csv')
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8-sig') as f:
        return {int(r['idx']): r for r in csv.DictReader(f) if str(r.get('idx', '')).isdigit()}


def _card_path(gd, idx):
    for sub in ('pitches', 'unknown'):
        p = os.path.join(gd, sub, f'p{int(idx):04d}_card.png')
        if os.path.exists(p):
            return p
    return None


def _attempts_path():
    return os.path.join(labels.folder(), f'attempts_{labels.computer()}.json')


def _attempts():
    """{space: {label: {'n': 試過幾場, 'good': [{'game', 'idx', 'name'}…]}}}（全部電腦合起來）。
    good＝讀得清楚、STRIKE/BALL 和球速都對得上的那幾次：只出現一次的新球種，跨場次湊到 2 次一樣的也算"""
    out = {}
    for p in glob.glob(os.path.join(labels.folder(), 'attempts_*.json')):
        d = _read_json(p, {}) or {}
        for sp, labs in (d.items() if isinstance(d, dict) else ()):
            for lab, rec in (labs or {}).items():
                if not isinstance(rec, dict):
                    continue
                cur = out.setdefault(sp, {}).setdefault(lab, {'n': 0, 'good': []})
                cur['n'] += int(rec.get('n') or 0)
                have = {(x.get('game'), x.get('idx')) for x in cur['good']}
                cur['good'] += [x for x in rec.get('good') or [] if (x.get('game'), x.get('idx')) not in have]
    return out


def _add_attempt(space, label, good):
    p = _attempts_path()
    d = _read_json(p, {}) or {}
    rec = d.setdefault(space, {}).setdefault(label, {'n': 0, 'good': []})
    rec['n'] = int(rec.get('n') or 0) + 1
    rec['good'] = (rec.get('good') or []) + good
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _write_json(p, d)


# ---------------------------------------------------------------
# 問 Gemini
# ---------------------------------------------------------------
def ask_card(client, path):
    b = png(path, CARD_SCALE)
    if b is None:
        return None
    a = client.ask(PROMPT_CARD, [b], SCHEMA_CARD)
    sp = _f(a.get('speed'))
    return {'readable': bool(a.get('readable')), 'result': str(a.get('result') or '').upper().strip(),
            'pitch': str(a.get('pitch') or '').strip(), 'speed': sp}


def _prog(row):
    return {'result': row.get('result') or '', 'pitch': row.get('pitch') or '', 'speed': _f(row.get('speed'))}


def _speed_same(a, b):
    return a is not None and b is not None and abs(a - b) <= SPEED_TOL + 1e-9


def compare(prog, gem):
    """程式讀的 vs Gemini 讀的 → 結論：
    unreadable（Gemini 看不清楚）、other_card（STRIKE/BALL 不一樣，可能不是同一張）、agree、
    name_diff（球速一樣、球種不一樣＝其中一邊認錯）、speed_diff（球種一樣、球速不一樣）、both_diff、gemini_only（程式沒讀到）"""
    if not gem or not gem['readable'] or not gem['pitch']:
        return 'unreadable'
    if prog['result'] in ('STRIKE', 'BALL') and gem['result'] and gem['result'] != prog['result']:
        return 'other_card'
    pn, gn = norm(prog['pitch']), norm(gem['pitch'])
    if not pn or pn.startswith('新球種') or prog['speed'] is None:
        return 'gemini_only'
    same_name, same_speed = pn == gn, _speed_same(prog['speed'], gem['speed'])
    if same_name and same_speed:
        return 'agree'
    if same_speed:
        return 'name_diff'
    if same_name:
        return 'speed_diff'
    return 'both_diff'


def good_read(prog, gem):
    """這次判讀能不能當證據：讀得清楚、STRIKE/BALL 一樣、程式有讀到球速而且 Gemini 讀的一樣 → (True, '')；不然 (False, 原因)"""
    if not gem or not gem['readable'] or not gem['pitch']:
        return False, 'unreadable'
    if prog['result'] in ('STRIKE', 'BALL') and gem['result'] != prog['result']:
        return False, 'other_card'
    if prog['speed'] is None:
        return False, 'no_speed'
    if not _speed_same(prog['speed'], gem['speed']):
        return False, 'speed_diff'
    return True, ''


def decide_new(names, bad=()):
    """同一個新球種讀得清楚的幾次（名字，可以跨場次）→ (正名 或 None, 原因)。
    至少 2 次、全部一樣才算；有一次不一樣就不算（可能混了兩種球種）"""
    ns = [norm(n) for n in names]
    if not ns:
        return None, (list(bad) or ['no_image'])[0]
    if len(set(ns)) > 1:
        return None, 'names_differ'
    if len(ns) < 2:
        return None, 'only_one'
    n = ns[0]
    if not n or n.startswith('新球種') or len(n) > 14:
        return None, 'bad_name'
    return known_names().get(n, n), 'ok'


def _bar_name(a):
    if not a or not a.get('readable'):
        return None
    name = str(a.get('name') or '').strip()
    for role in ('SP', 'RP', 'CP'):
        if name.upper().startswith(role + ' '):
            name = name[len(role):].strip()
    year = ''.join(ch for ch in unicodedata.normalize('NFKC', str(a.get('year') or '')) if ch.isdigit())
    if not name or len(name) > 16 or '\n' in name:
        return None
    return f'{year} {name}' if len(year) == 2 else name


def _player_name(a):
    if not a or not a.get('readable'):
        return None
    name = str(a.get('name') or '').strip()
    if not name or len(name) > 20 or '\n' in name:
        return None
    return name


# ---------------------------------------------------------------
# 一場
# ---------------------------------------------------------------
def judge_game(gd, client=None, force=False, log=print, db_folder=None):
    gd = os.path.abspath(gd.rstrip('\\/'))
    game = os.path.basename(gd)
    out_path = os.path.join(gd, 'judge.json')
    old = _read_json(out_path)
    if old and not force and int(old.get('version') or 0) >= VERSION and not old.get('fatal'):
        return old
    client = client or gemini.Client()
    meta = _meta(gd)
    source = _source(meta)
    db_folder = db_folder or _db_folder(gd, meta)
    space = labels.space_for_folder(db_folder) if _is_video(meta) else 'main'
    res = {'game': game, 'version': VERSION, 'program_version': paths.version(), 'model': client.model,
           'source': source, 'space': space or '', 'started': datetime.datetime.now().isoformat(timespec='seconds'),
           'new_pitch': [], 'checks': [], 'names': [], 'tab_names': [], 'applied': {'alias': 0, 'card': 0, 'player': 0, 'tab': 0},
           'errors': [], 'fatal': ''}
    if not client.ok:
        res['fatal'] = client.why
        log(f'[判讀] {game}：{client.why}，不判讀')
        return _finish(gd, res, client, db_folder, source, log, wrote_labels=False)
    iss = _issues(gd, db_folder, source)
    rows = _rows(gd)
    calls0 = client.calls

    def guard(fn, *a):
        try:
            return fn(*a)
        except gemini.GeminiError as e:
            res['errors'].append(str(e)[:200])
            if e.fatal:
                res['fatal'] = str(e)[:200]
                raise
            return None

    try:
        # 1. 新球種取正名
        groups = {}
        for i in iss:
            if i.get('type') == 'new_pitch' and i.get('idx') is not None:
                groups.setdefault(i.get('guess') or '', []).append(int(i['idx']))
        tried = _attempts().get(space or '', {})
        for label, idxs in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:MAX_GROUPS]:
            if not label.startswith('新球種') or not space:
                continue
            rec = {'label': label, 'pitches': len(idxs), 'idxs': idxs[:20], 'reads': [], 'name': None, 'why': ''}
            if labels.alias(space, label):
                rec['why'] = 'already'
                rec['name'] = labels.alias(space, label)
                res['new_pitch'].append(rec)
                continue
            if (tried.get(label) or {}).get('n', 0) >= MAX_ATTEMPTS:
                rec['why'] = 'gave_up'
                res['new_pitch'].append(rec)
                continue
            prev = tried.get(label) or {}
            done = {(x.get('game'), x.get('idx')) for x in prev.get('good') or []}
            cand = [k for k in idxs if k in rows and _card_path(gd, k) and (game, k) not in done]
            cand.sort(key=lambda k: (_f(rows[k].get('speed')) is None, -(_f(rows[k].get('name_score')) or 0)))
            good, bad = [], []
            for k in cand[:2]:
                g = guard(ask_card, client, _card_path(gd, k))
                ok, why = good_read(_prog(rows[k]), g)
                if ok:
                    good.append({'game': game, 'idx': k, 'name': g['pitch']})
                else:
                    bad.append(why)
                rec['reads'].append({'idx': k, 'program_speed': _f(rows[k].get('speed')), 'program_result': rows[k].get('result'),
                                     'gemini': g, 'ok': ok, 'why': why})
            names = [x['name'] for x in (prev.get('good') or []) + good]
            name, why = decide_new(names, bad)
            rec['name'], rec['why'] = name, why
            rec['earlier'] = len(prev.get('good') or [])
            if name:
                if labels.add_alias(space, label, name, {'by': 'gemini', 'model': client.model, 'game': game,
                                                          'evidence': [f"{x['game']}/p{x['idx']:04d}" for x in
                                                                       (prev.get('good') or []) + good]}):
                    res['applied']['alias'] += 1
                    log(f'[判讀] {game}：{label} → {name}')
            elif rec['reads']:
                _add_attempt(space, label, good)
            res['new_pitch'].append(rec)

        # 2. 字卡抽查（只記錄）
        todo = []
        for kind in ('check_pitch', 'odd_speed', 'no_pitch_name', 'no_speed'):
            for i in iss:
                if i.get('type') == kind and i.get('idx') is not None:
                    todo.append((kind, int(i['idx'])))
        seen = set()
        todo = [(k, x) for k, x in todo if not (x in seen or seen.add(x))][:MAX_CHECKS]
        good = [k for k, r in sorted(rows.items()) if r.get('result') in ('STRIKE', 'BALL') and r.get('pitch')
                and not str(r['pitch']).startswith('新球種') and _f(r.get('speed')) is not None and k not in seen
                and _card_path(gd, k)]
        if good:
            step = max(1, len(good) // (SPOT + 1))
            todo += [('spot', good[min(len(good) - 1, step * (j + 1))]) for j in range(min(SPOT, len(good)))]
        done = set()
        for kind, k in todo:
            if k in done or k not in rows or not _card_path(gd, k):
                continue
            done.add(k)
            g = guard(ask_card, client, _card_path(gd, k))
            p = _prog(rows[k])
            res['checks'].append({'kind': kind, 'idx': k, 'program': p, 'gemini': g, 'verdict': compare(p, g)})

        # 3. 新投手卡、新玩家取名字
        n_names = 0
        for i in iss:
            if i.get('type') not in ('new_pitcher_card', 'new_player') or n_names >= MAX_NAMES:
                continue
            pid = (i.get('detail') or {}).get('pid') or i.get('guess')
            img = os.path.join(gd, i.get('img') or '') if i.get('img') else None
            if not pid or not img or not os.path.exists(img):
                continue
            n_names += 1
            player = i['type'] == 'new_player'
            b = png(img, BAR_SCALE)
            if b is None:
                continue
            a = guard(client.ask, PROMPT_PLAYER if player else PROMPT_CARDBAR, [b], SCHEMA_PLAYER if player else SCHEMA_CARDBAR)
            name = _player_name(a) if player else _bar_name(a)
            rec = {'kind': 'player' if player else 'card', 'pid': pid, 'name': name or '', 'applied': False}
            if name:
                folder = os.path.join(db_folder, 'players') if player else db_folder
                if labels.set_name(folder, pid, name, rec['kind'], {'game': game}):
                    rec['applied'] = True
                    res['applied'][rec['kind']] += 1
                    log(f'[判讀] {game}：{pid} 取名字' + ('' if player else f'「{name}」'))
            res['names'].append(rec)

        # 4. TAB 球種表認不出來的名字（v2.0.64）
        tab_names_step(gd, client, guard, res, log)
    except gemini.GeminiError:
        pass
    res['calls'] = client.calls - calls0
    return _finish(gd, res, client, db_folder, source, log, wrote_labels=any(res['applied'].values()))


def tab_plausible():
    """球種表名字可能是哪些（Gemini 讀到的要在裡面才用）：字卡樣板的名字＋球種表樣板的名字＋新球種的正名"""
    out = {norm(k): k for k in known_names().values()}
    try:
        import tabcards
        for k in tabcards.name_templates():
            out.setdefault(norm(k), k)
    except Exception:
        pass
    for labs in labels.aliases().values():
        for v in labs.values():
            out.setdefault(norm(v), v)
    return out


def tab_names_step(gd, client, guard, res, log=print):
    """tab_unknown\\index.json 的每一組（≥2 次）兩張小圖各問一次：都讀得清楚、一樣，而且是已知的球種名字
    （或這張卡投過、表上沒有的球種）→ 加進 learned\\tab_names.npz（tools/dev/add_tab_names.py --list／--undo）"""
    d = os.path.join(gd, 'tab_unknown')
    idx = _read_json(os.path.join(d, 'index.json'), []) or []
    if not idx:
        return
    import cv2
    import numpy as np
    import tabcards
    ok_names = tab_plausible()
    game = os.path.basename(gd)
    items = []
    for g in [x for x in idx if x.get('n', 0) >= 2 and len(x.get('files') or []) >= 2][:MAX_TAB]:
        reads = []
        for fn in g['files'][:2]:
            b = png(os.path.join(d, fn), TAB_SCALE)
            a = guard(client.ask, PROMPT_TABNAME, [b], SCHEMA_PLAYER) if b is not None else None
            reads.append((a or {}).get('name', '').strip() if a and a.get('readable') else '')
        rec = {'id': g['id'], 'n': g['n'], 'reads': reads, 'name': '', 'why': ''}
        hint = {norm(h): h for h in g.get('hint') or []}
        if not all(reads):
            rec['why'] = 'unreadable'
        elif norm(reads[0]) != norm(reads[1]):
            rec['why'] = 'differ'
        elif norm(reads[0]) not in ok_names and norm(reads[0]) not in hint:
            rec['why'] = 'unknown_name'
        else:
            rec['name'] = ok_names.get(norm(reads[0])) or hint[norm(reads[0])]
            im = cv2.imdecode(np.fromfile(os.path.join(d, g['files'][0]), np.uint8), cv2.IMREAD_COLOR)
            if im is not None:
                items.append((rec['name'], tabcards.unknown_feat(im), f"gemini_{game}_{g['id']}"))
                rec['why'] = 'ok'
        res['tab_names'].append(rec)
    if items:
        n = tabcards.add_templates(items, 'gemini', game)
        res['applied']['tab'] += n
        log(f"[判讀] {game}：球種表名字加了 {n} 個樣板（" + '、'.join(x[0] for x in items) + '）')


def _finish(gd, res, client, db_folder, source, log, wrote_labels):
    res['finished'] = datetime.datetime.now().isoformat(timespec='seconds')
    res['tokens'] = client.tokens
    res['summary'] = summary(res)
    try:
        _write_json(os.path.join(gd, 'judge.json'), res)
        with open(os.path.join(gd, 'judge.md'), 'w', encoding='utf-8') as f:
            f.write(markdown(res))
    except OSError as e:
        log(f'[判讀] 寫不出 judge.json：{e}')
    if wrote_labels:
        try:
            import issues
            issues.write(gd, db_folder, source=source)
        except Exception as e:
            log(f'[判讀] 問題報告重寫失敗：{e}')
    try:
        import digest
        digest.export(gd)
    except Exception as e:
        log(f'[判讀] 放雲端失敗：{e}')
    log(f"[判讀] {res['game']}：{res['summary']}")
    return res


def summary(res):
    if res.get('fatal') and not res.get('calls'):
        return f"沒判讀（{res['fatal']}）"
    ap = res['applied']
    np_ = [r for r in res['new_pitch'] if r['why'] != 'already']
    ck = res['checks']
    bad = sum(1 for c in ck if c['verdict'] in ('name_diff', 'speed_diff'))
    s = (f"新球種 {len(np_)} 種、自動取正名 {ap['alias']} 種；字卡抽查 {len(ck)} 張、"
         f"{sum(1 for c in ck if c['verdict'] == 'agree')} 張一樣、{bad} 張不一樣；"
         f"投手卡取名字 {ap['card']} 張、玩家 {ap['player']} 位"
         + (f"；球種表名字 {len(res.get('tab_names') or [])} 組、加樣板 {ap.get('tab', 0)} 個" if res.get('tab_names') else '')
         + f"；問了 {res.get('calls', 0)} 次")
    if res.get('fatal'):
        s += f"（中途停：{res['fatal']}）"
    return s


WHY = {'ok': '自動用正名', 'already': '之前已經取過', 'gave_up': f'試過 {MAX_ATTEMPTS} 場都看不清楚，不再問',
       'only_one': '只有一張能確認（讀得清楚、球速對得上），先不改', 'unreadable': 'Gemini 看不清楚', 'other_card': 'STRIKE/BALL 跟程式讀的不一樣',
       'speed_diff': '球速跟程式讀的不一樣', 'names_differ': '兩張讀到的不一樣（可能混了兩種球種）',
       'no_speed': '程式沒讀到球速，對不了', 'bad_name': '讀到的名字不像球種', 'no_image': '沒有字卡圖'}
VERDICT = {'agree': '一樣', 'name_diff': '球種不一樣（球速一樣）', 'speed_diff': '球速不一樣（球種一樣）', 'both_diff': '都不一樣',
           'gemini_only': '程式沒讀到、Gemini 讀到', 'unreadable': 'Gemini 看不清楚', 'other_card': 'STRIKE/BALL 不一樣'}


def _gtxt(g):
    if not g:
        return '（沒問到）'
    if not g.get('readable'):
        return '看不清楚'
    sp = g.get('speed')
    return f"{g.get('result') or '?'} {g.get('pitch') or '?'} {sp if sp is not None else '?'}"


def markdown(res):
    L = [f"# Gemini 判讀 {res['game']}", '',
         f"{res['started']}｜模型 {res['model']}｜程式 {res['program_version']}", '', res.get('summary') or summary(res), '']
    if res['new_pitch']:
        L += ['## 新球種', '']
        for r in res['new_pitch']:
            reads = '；'.join(f"p{x['idx']:03d} {_gtxt(x['gemini'])}（程式 {x.get('program_speed')}）" for x in r['reads'])
            L.append(f"- **{r['label']}**（{r['pitches']} 球）：{WHY.get(r['why'], r['why'])}"
                     + (f"「{r['name']}」" if r.get('name') else '') + (f'——{reads}' if reads else ''))
        L.append('')
    if res['checks']:
        L += ['## 字卡抽查（只記錄，不改紀錄）', '']
        for c in res['checks']:
            p = c['program']
            L.append(f"- p{c['idx']:03d}（{c['kind']}）：程式 {p['result']} {p['pitch'] or '?'} {p['speed'] if p['speed'] is not None else '?'}"
                     f"｜Gemini {_gtxt(c['gemini'])} → {VERDICT.get(c['verdict'], c['verdict'])}")
        L.append('')
    if res['names']:
        L += ['## 取名字', '']
        for n in res['names']:
            L.append(f"- {n['pid']}（{'玩家' if n['kind'] == 'player' else '投手卡'}）：" +
                     (f"「{n['name']}」" + ('' if n['applied'] else '（原本有名字，沒改）') if n['name'] else '看不清楚，沒取'))
        L.append('')
    if res['errors']:
        L += ['## 錯誤', ''] + [f'- {e}' for e in res['errors'][:10]] + ['']
    L += ['不對就：`python engine/judge.py --undo --since ' + res['started'][:10] + '`（拿掉這天以後自動取的名字）', '']
    return '\n'.join(L)


# ---------------------------------------------------------------
# 這台還沒判讀的場次
# ---------------------------------------------------------------
def local_games():
    out = []
    for base in (paths.CAPTURES, os.path.join(paths.DATA, 'video', 'captures')):
        out += [g for g in glob.glob(os.path.join(base, 'bbo_*')) if os.path.isdir(g)
                and os.path.exists(os.path.join(g, 'issues.json')) and not g.rstrip('\\/').endswith('_2.0.18')]
    return sorted(out, key=lambda g: os.path.basename(g)[4:19], reverse=True)


def pending(games=None):
    out = []
    for g in games if games is not None else local_games():
        j = _read_json(os.path.join(g, 'judge.json'))
        if not j or int(j.get('version') or 0) < VERSION or j.get('fatal'):
            out.append(g)
    return out


def _lock_path():
    return os.path.join(paths.DATA, 'judge.lock')


def same_names(log=print):
    """不同的「新球種N」其實是同一種球（字卡糊，被拆成好幾個，每個只有一張讀得清楚 → 永遠湊不到兩張）：
    同一個資料庫裡，**3 張以上不同的字卡**都讀到同一個名字（已經取好名的，它的證據也算）→ 那些還沒名字的都用這個名字（v2.0.82，工作單 #9）。
    同一個新球種讀到兩種名字的不算；人拿掉過的（--undo）不再取。不問 Gemini。回傳取了幾個"""
    undone = {(e.get('space'), e.get('label')) for e in labels.log_entries() if e.get('kind') == 'alias' and e.get('undone')}
    n = 0
    for sp, labs in _attempts().items():
        cards, one = {}, {}
        for lab, rec in labels.aliases_full().get(sp, {}).items():
            cards.setdefault(norm(rec['name']), set()).update(str(x) for x in rec.get('evidence') or [])
        for lab, rec in labs.items():
            ns = {norm(g.get('name') or '') for g in rec['good']}
            if len(ns) != 1 or '' in ns:
                continue
            nm = ns.pop()
            cards.setdefault(nm, set()).update(f"{g['game']}/p{int(g['idx']):04d}" for g in rec['good'])
            if not labels.alias(sp, lab) and (sp, lab) not in undone:
                one[lab] = nm
        for lab, nm in sorted(one.items(), key=lambda kv: (kv[1], int(kv[0][3:] or 0) if kv[0][3:].isdigit() else 0)):
            if len(cards[nm]) < SAME_NAME_CARDS:
                continue
            name, why = decide_new([nm, nm])
            if name and labels.add_alias(sp, lab, name, {'by': 'gemini', 'rule': 'same_name', 'evidence': sorted(cards[nm])[:10],
                                                          'game': (labs[lab]['good'][0] or {}).get('game', '')}):
                n += 1
                log(f'[判讀] {lab} → {name}（{len(cards[nm])} 張不同的字卡讀到一樣）')
    return n


def _reread_card(path, soft, video):
    """存下來的字卡圖用現在的讀法再讀一次 → 球種 或 None（不暫時命名、不寫任何檔）。裁切跟 reprocess 的「字卡重讀」一樣"""
    import cv2
    import numpy as np
    import cardreader as cr
    im = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    h = None if im is None else cr.find_header(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY))
    if h is None:
        return None
    _, _, x, y, w = h
    cx = x + w // 2
    return cr.read_name(im[y + 34:y + 56, max(0, cx - 62):cx + 62], soft=soft, lossy=video, allow_new=False)[0]


def reread_names(log=print):
    """只有一張的「新球種N」：Gemini 讀到名字、但只有一張不敢取。讀法改好以後（v2.0.90 雜點、光線，工作單 #22）用現在的讀法
    再讀同一張字卡，**跟 Gemini 讀到的一樣**＝兩邊各自讀到同一個名字 → 取正名。只看這台電腦有字卡圖的、不問 Gemini。
    同一個新球種 Gemini 讀到兩種名字的不算；人拿掉過的（--undo）不再取。回傳取了幾個"""
    undone = {(e.get('space'), e.get('label')) for e in labels.log_entries() if e.get('kind') == 'alias' and e.get('undone')}
    n = 0
    for sp, labs in _attempts().items():
        for lab, rec in labs.items():
            if labels.alias(sp, lab) or (sp, lab) in undone or len({norm(g.get('name') or '') for g in rec['good']}) != 1:
                continue
            for g in rec['good']:
                gd = next((d for d in (os.path.join(b, str(g['game'])) for b in
                                       (paths.CAPTURES, os.path.join(paths.DATA, 'video', 'captures'))) if os.path.isdir(d)), None)
                p = gd and _card_path(gd, g['idx'])
                if not p:
                    continue
                meta = _meta(gd)
                got = _reread_card(p, bool(meta.get('ui_fix')), _is_video(meta))
                if got and not got.startswith('新球種') and norm(got) == norm(g['name']):
                    if labels.add_alias(sp, lab, got, {'by': 'gemini', 'rule': 'reread', 'game': g['game'],
                                                       'evidence': [f"{g['game']}/p{int(g['idx']):04d}"]}):
                        n += 1
                        log(f'[判讀] {lab} → {got}（現在的讀法重讀同一張字卡，跟 Gemini 一樣）')
                    break
    return n


def run_pending(max_games=None, client=None, log=print):
    """→ (判讀了幾場, 結果清單)。最後把被拆成好幾個的新球種合起來取名（same_names）、只有一張的重讀一次（reread_names）"""
    lp = _lock_path()
    busy = os.path.exists(lp) and time.time() - os.path.getmtime(lp) < LOCK_MIN * 60
    r = _run_pending(max_games, client, log)
    if not busy:
        try:
            same_names(log)
        except Exception as e:
            log(f'[判讀] 同名的新球種沒合起來：{e}')
        try:
            reread_names(log)
        except Exception as e:
            log(f'[判讀] 只有一張的新球種沒重讀：{e}')
    return r


def _run_pending(max_games=None, client=None, log=print):
    """→ (判讀了幾場, 結果清單)。另一個判讀還在跑（鎖檔）就不跑"""
    lp = _lock_path()
    if os.path.exists(lp) and time.time() - os.path.getmtime(lp) < LOCK_MIN * 60:
        log('[判讀] 另一個判讀還在跑，這次不跑')
        return 0, []
    client = client or gemini.Client()
    if not client.ok:
        log(f'[判讀] {client.why}，不判讀')
        return 0, []
    todo = pending()
    if max_games:
        todo = todo[:max_games]
    if not todo:
        log('[判讀] 沒有要判讀的場次')
        return 0, []
    os.makedirs(paths.DATA, exist_ok=True)
    with open(lp, 'w', encoding='utf-8') as f:
        f.write(str(os.getpid()))
    out = []
    try:
        for g in todo:
            out.append(judge_game(g, client=client, force=True, log=log))
            if client.dead:
                log(f'[判讀] 停：{client.dead}')
                break
    finally:
        try:
            os.remove(lp)
        except OSError:
            pass
    return len(out), out


def spawn_background(max_games=3):
    """收集器收尾用：有金鑰才在背景開一個低優先的判讀（不等它、不開視窗）。回傳 True＝有開"""
    if not os.environ.get(gemini.ENV_KEY) or os.environ.get('BBO_NO_GEMINI'):
        return False
    cmd = [sys.executable, os.path.abspath(__file__), '--pending', '--max-games', str(max_games), '--max-calls', '150']
    os.makedirs(paths.DATA, exist_ok=True)
    logf = open(os.path.join(paths.DATA, 'judge_log.txt'), 'a', encoding='utf-8')
    logf.write(f'\n==== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} 收集器收尾開的判讀 ====\n')
    logf.flush()
    kw = {'stdout': logf, 'stderr': subprocess.STDOUT, 'stdin': subprocess.DEVNULL, 'close_fds': True}
    if os.name == 'nt':
        kw['creationflags'] = 0x08000000 | 0x00004000 | 0x00000200   # 不開視窗、低於標準、自己一個 process group
    else:
        kw['start_new_session'] = True
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    subprocess.Popen(cmd, env=env, **kw)
    logf.close()
    return True


def list_labels(log=print):
    al = labels.aliases_full()
    for sp, labs in sorted(al.items()):
        for lab, r in sorted(labs.items(), key=lambda kv: (len(kv[0]), kv[0])):
            log(f"[{sp}] {lab} → {r['name']}（{r.get('by', '?')} {r.get('at', '')[:16]}，{r.get('game', '')}）")
    for e in labels.log_entries():
        if e.get('kind') in ('card', 'player'):
            log(f"{e.get('pid')}（{'投手卡' if e['kind'] == 'card' else '玩家'}）＝「{e.get('value')}」"
                f"（{e.get('at', '')[:16]}，{e.get('game', '')}）" + ('（已拿掉）' if e.get('undone') else ''))


def main(argv=None):
    ap = argparse.ArgumentParser(description='Gemini 判讀：新球種取正名、字卡抽查、新投手卡／玩家取名字')
    ap.add_argument('games', nargs='*', help='場次資料夾（或 bbo_xxx 名字）')
    ap.add_argument('--pending', action='store_true', help='這台還沒判讀的場次（新的先）')
    ap.add_argument('--max-games', type=int, default=0)
    ap.add_argument('--max-calls', type=int, default=0, help='最多問 Gemini 幾次（0＝不限；收集器收尾開的是 150）')
    ap.add_argument('--force', action='store_true', help='判讀過的也重來')
    ap.add_argument('--list', action='store_true', help='列出自動取的名字')
    ap.add_argument('--ping', action='store_true', help='試問 Gemini 一次（看金鑰、模型能不能用）')
    ap.add_argument('--undo', action='store_true', help='拿掉自動取的名字')
    ap.add_argument('--since', default=None, help='--undo：這天（2026-12-12）以後的')
    ap.add_argument('--kind', action='append', choices=['alias', 'card', 'player'], help='--undo：只拿掉這種')
    a = ap.parse_args(argv)
    if a.list:
        list_labels()
        return 0
    if a.undo:
        n = labels.undo(a.since, a.kind)
        print(f'拿掉 {n} 個自動取的名字（收集器開著的話，關掉再開）')
        return 0
    client = gemini.Client(max_calls=a.max_calls or None)
    if a.ping:
        try:
            ans = client.ask('這是連線測試，請回答 {"ok": true, "say": "BBO"}', [], {
                'type': 'OBJECT', 'properties': {'ok': {'type': 'BOOLEAN'}, 'say': {'type': 'STRING'}}, 'required': ['ok', 'say']})
            print(f'Gemini 可以用（模型 {client.model}）：{ans}')
            return 0
        except gemini.GeminiError as e:
            print(f'Gemini 不能用（模型 {client.model}）：{e}')
            return 1
    if a.pending:
        run_pending(a.max_games or None, client=client)
        return 0
    if not a.games:
        ap.print_help()
        return 1
    for g in a.games:
        judge_game(paths.game_dir(g), client=client, force=a.force)
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main())
