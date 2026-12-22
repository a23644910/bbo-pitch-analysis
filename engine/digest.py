# -*- coding: utf-8 -*-
"""把問題整理成 GitHub issue（v2.0.57，P2-4；打完自動學的最後一步）。

每一場的問題報告（issues.json）和 Gemini 判讀（judge.json）複製一份到雲端 learned\\reports\\<場次>\\
（export：判讀完、學習開始時），所以在哪一台跑都看得到兩台的場次。

v2.0.79（使用者 12/22：AI 分工接近自動）：要修的問題改成**一個問題一張工作單**（engine/tickets.py）；
同一類一個 issue、一直加留言的只剩 LOG_CATS（自動取的名字，給人看的流水帳）。
下面的分類（build）照舊算：寫草稿、寫學習報告幾項。把還沒整理過的場次分成幾類：
  self-check    自我檢查偏低（球種有正名 <75%、球速 <90%、投手卡 <95%、誰投誰打／記分板／球數接得起來 <90%；那場 ≥30 球才看）
  card-misread  字卡 Gemini 跟程式讀的不一樣（球速一樣、球種不一樣＝其中一邊認錯；或球種一樣、球速不一樣）
  new-pitch     新球種還沒有正名（Gemini 看不清楚、兩張不一樣、只有一張）
  auto-labels   Gemini 自動取的名字（新球種正名、投手卡名字；玩家只寫幾位）→ 不對就 python engine/judge.py --undo
  judge-error   Gemini 判讀沒跑成（沒有金鑰、額度用完、模型不存在）
公開 repo：**不放玩家的遊戲 ID、圖、影片 ID**（玩家只寫數量；字卡圖只寫在你電腦上的位置）。

GitHub 權限（用你電腦上的，不放進程式）：環境變數 BBO_GITHUB_TOKEN（fine-grained token，只給這個 repo 的 Issues 讀寫），
沒有就用 gh（gh auth login 過的）；都沒有就只寫 learned\\digest_draft.md，不發。
"""
import datetime
import glob
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request

import paths
import tickets

REPO = os.environ.get('BBO_GITHUB_REPO') or 'a23644910/bbo-pitch-analysis'
LABEL = 'nightly'
DAYS = 7                 # 只整理這幾天內的場次（第一次跑不會把以前的全部發上去）
MIN_PITCHES = 30
MAX_LINES = 40
THRESH = {'字卡球種（有正名）': 0.75, '字卡球速（合理範圍）': 0.90, '投手卡': 0.95, '2v2 誰投誰打': 0.90,
          '記分板（局數、比分）': 0.90, '球數接得起來': 0.90}
CATS = {
    'self-check': ('每晚檢查：自我檢查偏低的場次',
                   '問題報告（issues.md）的自我檢查有一項明顯變差的場次（12/9 定：球種有正名低於 75% 這種才回頭查）。'
                   '看那場的 issues.md／判讀結果，找原因（新的卡、畫面設定、讀法退步）。'),
    'card-misread': ('每晚檢查：字卡 Gemini 跟程式讀的不一樣',
                     'Gemini 抽查字卡（可疑的＋每場隨機 3 張）：球速一樣、球種不一樣＝其中一邊認錯（例如只差一個字母、還沒樣板的球種）；'
                     '球種一樣、球速不一樣＝球速可能讀錯。紀錄沒有改，要看字卡圖確認後再補樣板。字卡圖在使用者電腦上（下面的路徑，data\\ 底下）。'),
    'new-pitch': ('每晚檢查：新球種還沒有正名',
                  'Gemini 沒辦法自動取正名的「新球種N」（看不清楚、兩張讀到的不一樣、只有一張）。'
                  '知道名字的話跟 Claude 說，或 python engine/add_name_samples.py 字卡圖=球種名。'),
    'auto-labels': ('每晚檢查：Gemini 自動取的名字（不對就 undo）',
                    'Gemini 判讀有把握才自動取的名字（新球種：兩張字卡讀到一樣、球速跟程式一樣；投手卡、玩家：名字條讀得清楚）。'
                    '玩家的遊戲 ID 不放 GitHub，只寫幾位。不對就在那台電腦跑 python engine/judge.py --undo --since 日期。'),
    'judge-error': ('每晚檢查：Gemini 判讀沒跑成',
                    '沒有金鑰（Windows 使用者環境變數 BBO_GEMINI_API_KEY）、額度用完、模型不存在（BBO_GEMINI_MODEL）。'),
}
LOG_CATS = ('auto-labels',)     # 只有這類還是同一個 issue 一直加留言；其他的開工作單（tickets）
ORDER = ('judge-error', 'self-check', 'card-misread', 'new-pitch', 'auto-labels')
VERDICT = {'name_diff': '球種不一樣（球速一樣）', 'speed_diff': '球速不一樣（球種一樣）'}
WHY = {'only_one': '只有一張能確認（讀得清楚、球速對得上）', 'unreadable': '看不清楚', 'other_card': 'STRIKE/BALL 對不上', 'speed_diff': '球速對不上',
       'names_differ': '兩張讀到的不一樣', 'no_speed': '程式沒讀到球速', 'bad_name': '讀到的不像球種', 'no_image': '沒有字卡圖',
       'gave_up': '試過 3 場都不行'}


def _read(p, default=None):
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def root():
    return os.path.join(paths.LEARNED, 'reports')


# ---------------------------------------------------------------
# 放雲端
# ---------------------------------------------------------------
def export(gd):
    """一個場次的 issues.json、judge.json → learned\\reports\\<場次>\\（有變才寫）。回傳 True＝有寫"""
    gd = gd.rstrip('\\/')
    dst = os.path.join(root(), os.path.basename(gd))
    wrote = False
    for f in ('issues.json', 'judge.json'):
        src = os.path.join(gd, f)
        if not os.path.exists(src):
            continue
        d = os.path.join(dst, f)
        if os.path.exists(d) and os.path.getmtime(src) <= os.path.getmtime(d) + 1:
            continue
        os.makedirs(dst, exist_ok=True)
        tmp = d + '.tmp'
        shutil.copyfile(src, tmp)
        m = os.path.getmtime(src)
        os.utime(tmp, (m, m))
        os.replace(tmp, d)
        wrote = True
    return wrote


def export_all(log=print):
    n = 0
    for base in (paths.CAPTURES, os.path.join(paths.DATA, 'video', 'captures')):
        for g in sorted(glob.glob(os.path.join(base, 'bbo_*'))):
            if os.path.isdir(g) and not g.endswith('_2.0.18') and os.path.exists(os.path.join(g, 'issues.json')):
                try:
                    n += export(g)
                except OSError as e:
                    log(f'[每晚] {os.path.basename(g)} 放雲端失敗：{e}')
    return n


# ---------------------------------------------------------------
# 整理
# ---------------------------------------------------------------
def _game_time(game):
    try:
        return datetime.datetime.strptime(game[4:19], '%Y%m%d_%H%M%S')
    except ValueError:
        return None


def _state_path():
    return os.path.join(paths.LEARNED, 'digest_state.json')


def reports(now=None):
    """雲端的每一場 → [{'game', 'issues', 'judge'}]（新的在後）"""
    out = []
    for d in sorted(glob.glob(os.path.join(root(), 'bbo_*'))):
        iss = _read(os.path.join(d, 'issues.json'))
        jg = _read(os.path.join(d, 'judge.json'))
        if iss or jg:
            out.append({'game': os.path.basename(d), 'issues': iss or {}, 'judge': jg or {}})
    return out


def _player_names(reps):
    """判讀讀到的玩家名字（只拿來檢查：這些字不能出現在要發的內容裡）"""
    out = set()
    for r in reps:
        for n in (r['judge'].get('names') or []):
            if n.get('kind') == 'player' and n.get('name'):
                out.add(n['name'])
    return out


def _img_path(r, idx):
    base = 'video\\captures' if str(r['judge'].get('source') or r['issues'].get('summary', {}).get('source') or '').startswith('video') \
        else 'captures'
    return f"data\\{base}\\{r['game']}\\pitches\\p{int(idx):04d}_card.png"


def _g(g):
    if not g:
        return '?'
    sp = g.get('speed')
    return f"{g.get('pitch') or '?'} {sp if sp is not None else '?'}"


def build(reps, state, now=None):
    """還沒整理過的部分 → ({類別: [行]}, 新的 state)"""
    now = now or datetime.datetime.now()
    cut = now - datetime.timedelta(days=DAYS)
    posted = dict(state.get('posted') or {})
    cats = {k: [] for k in CATS}
    seen_np = set()
    try:          # 已經有正名的（後來的場次湊到了、或別台取了）不用再列「還沒有正名」
        import labels
        named = {(sp, lab) for sp, labs in labels.aliases().items() for lab in labs}
    except Exception:
        named = set()
    for r in reps:
        game = r['game']
        st = dict(posted.get(game) or {})
        gt = _game_time(game)
        iss, jg = r['issues'], r['judge']
        # 自我檢查（一場只整理一次；太舊的不整理）
        if iss and not st.get('issues'):
            if gt and gt >= cut:
                summ = iss.get('summary') or {}
                low = []
                for c in iss.get('self_check') or []:
                    th = THRESH.get(c.get('name'))
                    if th and (c.get('total') or 0) >= MIN_PITCHES and c.get('rate') is not None and c['rate'] < th:
                        low.append(f"{c['name']} {100 * c['rate']:.1f}%（{c['ok']}/{c['total']}）")
                if low:
                    cats['self-check'].append(f"{game}（{summ.get('source') or '?'}，記錄時 {summ.get('recorded_version') or '?'}，"
                                              f"{summ.get('pitches', '?')} 球）：" + '、'.join(low))
            st['issues'] = True
        # 判讀（判讀過、還沒整理過這次的）
        fin = jg.get('finished') or ''
        if jg and fin and st.get('judge') != fin:
            ft = None
            try:
                ft = datetime.datetime.fromisoformat(fin)
            except ValueError:
                pass
            if ft is None or ft >= cut:
                if jg.get('fatal'):
                    cats['judge-error'].append(f"{game}：{jg['fatal']}")
                for c in jg.get('checks') or []:
                    if c.get('verdict') in VERDICT:
                        p = c.get('program') or {}
                        cats['card-misread'].append(
                            f"{game} p{c['idx']:03d}（{c.get('kind')}）：程式「{_g(p)}」、Gemini「{_g(c.get('gemini'))}」→ "
                            f"{VERDICT[c['verdict']]}；字卡圖 {_img_path(r, c['idx'])}")
                for n in jg.get('new_pitch') or []:
                    key = (jg.get('space'), n.get('label'))
                    if n.get('why') == 'ok':
                        cats['auto-labels'].append(f"{n['label']} → {n['name']}（{game}{'，' + jg.get('space') if jg.get('space') != 'main' else ''}）")
                    elif n.get('why') not in ('already', 'gave_up') and key not in seen_np and key not in named:
                        seen_np.add(key)
                        reads = '／'.join(_g(x.get('gemini')) for x in n.get('reads') or [] if x.get('gemini'))
                        ex = (n.get('idxs') or [None])[0]
                        cats['new-pitch'].append(
                            f"{n['label']}（{game}{'，' + jg.get('space') if jg.get('space') != 'main' else ''}，{n.get('pitches')} 球）："
                            f"{WHY.get(n.get('why'), n.get('why'))}" + (f"；Gemini 讀到 {reads}" if reads else '')
                            + (f"；字卡圖 {_img_path(r, ex)}" if ex is not None else ''))
                cards = [n for n in jg.get('names') or [] if n.get('applied') and n.get('kind') == 'card']
                players = sum(1 for n in jg.get('names') or [] if n.get('applied') and n.get('kind') == 'player')
                if cards or players:
                    cats['auto-labels'].append(f"{game}：" + '、'.join(f"{n['pid']}＝{n['name']}" for n in cards)
                                               + (('；' if cards else '') + f'玩家 {players} 位取了名字（不放 GitHub）' if players else ''))
            st['judge'] = fin
        posted[game] = st
    return {k: v for k, v in cats.items() if v}, dict(state, posted=posted)


def _clean(lines, forbidden):
    """保險：讀到的玩家名字不能出現在要發的內容裡（有就整行拿掉）"""
    out = []
    for ln in lines:
        if any(f and f in ln for f in forbidden):
            continue
        out.append(ln)
    return out


def render(key, lines, now=None, host=''):
    now = now or datetime.datetime.now()
    head = f"**{now:%m/%d %H:%M}**" + (f"（{host}）" if host else '') + f"：{len(lines)} 項"
    body = [head, ''] + [f'- {ln}' for ln in lines[:MAX_LINES]]
    if len(lines) > MAX_LINES:
        body.append(f'- …還有 {len(lines) - MAX_LINES} 項（在 learned\\digest_draft.md）')
    body += ['', f'_每晚自動整理（tools/nightly.py，程式 {paths.version()}）_']
    return '\n'.join(body)


def marker(key):
    return f'<!-- bbo-nightly:{key} -->'


# ---------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------
class GitHubError(Exception):
    pass


def _urllib(method, url, headers, body):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            txt = r.read().decode('utf-8')
            return r.status, (json.loads(txt) if txt else {})
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8'))
        except ValueError:
            return e.code, {}


class GitHub:
    """token（BBO_GITHUB_TOKEN）→ REST；沒有就用 gh；都沒有 ok=False。測試：transport(method, path, body) → (狀態, json)"""

    def __init__(self, repo=REPO, token=None, transport=None):
        self.repo = repo
        self.token = token if token is not None else os.environ.get('BBO_GITHUB_TOKEN', '')
        self.transport = transport
        self.mode = 'test' if transport else ('token' if self.token else ('gh' if shutil.which('gh') else ''))
        self.why = '' if self.mode else '沒有 GitHub 權限（環境變數 BBO_GITHUB_TOKEN，或 gh auth login）'
        if not transport and (getattr(paths, '_TEST', False) or os.environ.get('BBO_NO_GITHUB')):
            # 測試（BBO_DATA）、開發時絕對不能發到真的 repo
            self.mode, self.why = '', '測試模式（BBO_DATA）或 BBO_NO_GITHUB，不發'
        self.ok = bool(self.mode)

    def call(self, method, path, body=None):
        if self.mode == 'test':
            st, js = self.transport(method, path, body)
        elif self.mode == 'token':
            st, js = _urllib(method, 'https://api.github.com' + path,
                             {'Authorization': f'Bearer {self.token}', 'Accept': 'application/vnd.github+json',
                              'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'bbo-nightly',
                              'Content-Type': 'application/json'}, body)
        elif self.mode == 'gh':
            cmd = ['gh', 'api', '-X', method, path]
            if body is not None:
                cmd += ['--input', '-']
            p = subprocess.run(cmd, input=json.dumps(body) if body is not None else None, capture_output=True, text=True,
                               encoding='utf-8', timeout=60)
            if p.returncode != 0:
                raise GitHubError(f'gh api {method} {path}：{(p.stderr or p.stdout).strip()[:200]}')
            return json.loads(p.stdout) if p.stdout.strip() else {}
        else:
            raise GitHubError(self.why)
        if st not in (200, 201):
            raise GitHubError(f'{method} {path}：HTTP {st} {(js or {}).get("message", "")}'[:200])
        return js

    def open_issues(self):
        out = []
        for page in range(1, 4):
            lst = self.call('GET', f'/repos/{self.repo}/issues?state=open&per_page=100&page={page}')
            if not isinstance(lst, list):
                break
            out += [i for i in lst if 'pull_request' not in i]
            if len(lst) < 100:
                break
        return out

    def closed_tickets(self):
        """關掉的工作單（同一個問題又出現時要知道以前開過幾號、什麼時候關的）"""
        lst = self.call('GET', f'/repos/{self.repo}/issues?state=closed&labels=ticket&per_page=100')
        return [i for i in lst if 'pull_request' not in i] if isinstance(lst, list) else []

    def create(self, title, body, labels):
        return self.call('POST', f'/repos/{self.repo}/issues', {'title': title, 'body': body, 'labels': list(labels)}).get('number')

    def comment(self, number, text):
        self.call('POST', f'/repos/{self.repo}/issues/{number}/comments', {'body': text})

    def post(self, key, text):
        """這一類已經有開著的 issue → 加留言；沒有 → 開新的。回傳 (issue 編號, 'comment'|'new')"""
        mk = marker(key)
        for i in self.open_issues():
            if mk in (i.get('body') or ''):
                self.call('POST', f'/repos/{self.repo}/issues/{i["number"]}/comments', {'body': text})
                return i['number'], 'comment'
        title, intro = CATS[key]
        js = self.call('POST', f'/repos/{self.repo}/issues',
                       {'title': title, 'body': f'{mk}\n{intro}\n\n{text}', 'labels': [LABEL]})
        return js.get('number'), 'new'


# ---------------------------------------------------------------
# 每晚
# ---------------------------------------------------------------
def run(dry=False, gh=None, now=None, host='', log=print, extra=None, backfill_failed=None):
    """整理還沒整理過的場次 → 要修的開工作單、自動取的名字加留言（dry：只寫草稿）。
    extra：{類別: [行]} 另外加的（例如這台沒有金鑰）；backfill_failed：補不了的場次（engine/backfill.py）。
    回傳 ({類別: 幾項}, [寫進學習報告的幾行])"""
    import labels
    now = now or datetime.datetime.now()
    reps = reports()
    state = _read(_state_path(), {}) or {}
    cats, new_state = build(reps, state, now)
    for k, v in (extra or {}).items():
        if k in CATS and v:
            cats[k] = list(v) + cats.get(k, [])
    forbidden = _player_names(reps)
    cats = {k: _clean(v, forbidden) for k, v in cats.items()}
    cats = {k: v for k, v in cats.items() if v}
    # 工作單：把問題收進 new_state['tickets']（累積到夠了才開）
    new_state['tickets'] = json.loads(json.dumps(state.get('tickets') or {}))
    new_state['tk_seen'] = json.loads(json.dumps(state.get('tk_seen') or {}))
    try:
        named = {(sp, lab) for sp, labs in labels.aliases().items() for lab in labs}
    except Exception:
        named = set()
    tickets.collect(reps, new_state, now, THRESH, MIN_PITCHES, _img_path, _g, named=named, alias=labels.alias,
                    fix_speed=labels.fix_speed)
    tickets.add_extra(new_state, (extra or {}).get('judge-error'), now)
    tickets.add_backfill(new_state, backfill_failed)

    def clean(lines):
        return _clean(lines, forbidden)

    texts = {k: render(k, cats[k], now, host) for k in ORDER if k in cats}
    counts = {k: len(v) for k, v in cats.items()}
    tdraft = tickets.draft(new_state, paths.version())
    draft = '\n\n'.join(f"## {CATS[k][0]}\n\n{t}" for k, t in texts.items())
    draft = '\n\n'.join(x for x in (f'## 夠了要開的工作單\n\n{tdraft}' if tdraft else '', draft) if x) or '（沒有新的問題）'
    try:
        os.makedirs(paths.LEARNED, exist_ok=True)
        with open(os.path.join(paths.LEARNED, 'digest_draft.md'), 'w', encoding='utf-8') as f:
            f.write(f'# 每晚整理 {now:%Y-%m-%d %H:%M}\n\n' + '\n'.join(clean(draft.split('\n'))) + '\n')
    except OSError:
        pass
    items = '、'.join(f'{CATS[k][0].split("：", 1)[1]} {counts[k]} 項' for k in texts)
    pending = any(t['ev'] for t in new_state['tickets'].values())
    if not texts and not pending:
        log('[每晚] GitHub issue：沒有新的問題')
        _write(_state_path(), new_state)
        return counts, ['每晚整理：沒有新的問題']
    gh = gh or GitHub()
    if dry or not gh.ok:
        why = '只看不發' if dry else gh.why
        log(f'[每晚] GitHub issue 沒發（{why}），草稿在 learned\\digest_draft.md')
        return counts, [f"每晚整理：{items or '沒有新的'}（沒發 GitHub：{why}）"]     # 沒發就不記「整理過」：有權限之後還會發
    lines = [f'每晚整理：{items}'] if items else []

    def save_tickets():                 # 每開一張就記：中途斷線，下次不會重複開
        _write(_state_path(), dict(state, tickets=new_state['tickets'], tk_seen=new_state['tk_seen']))

    try:
        lines += tickets.post(new_state, gh, paths.version(), clean, now, save=save_tickets, log=log)
        for k in LOG_CATS:
            if k in texts:
                num, how = gh.post(k, texts[k])
                lines.append(f'{CATS[k][0].split("：", 1)[1]}：GitHub #{num}')
                log(f"[每晚] GitHub issue #{num}（{'新的' if how == 'new' else '加留言'}）：{CATS[k][0]} {counts[k]} 項")
        _write(_state_path(), new_state)
    except (GitHubError, OSError, ValueError) as e:
        log(f'[每晚] GitHub issue 發不出去：{e}')
        lines.append('GitHub 有的沒發成，下次打完再試')
    return counts, lines


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='每晚整理成 GitHub issue（平常由 tools/nightly.py 跑）')
    ap.add_argument('--check', action='store_true', help='只檢查這台有沒有 Gemini 金鑰、GitHub 權限（不發）')
    ap.add_argument('--dry-run', action='store_true', help='整理、寫草稿 learned\\digest_draft.md，不發')
    a = ap.parse_args(argv)
    if a.check:
        import gemini
        g = gemini.Client()
        gh = GitHub()
        print(f"Gemini：{'有金鑰（模型 ' + g.model + '）' if g.ok else g.why}")
        if gh.ok:
            try:
                n = len(gh.open_issues())
                print(f'GitHub：可以用（{gh.mode}，{gh.repo} 開著的 issue {n} 個）')
            except (GitHubError, OSError, ValueError) as e:
                print(f'GitHub：有設定（{gh.mode}）但讀不到：{e}')
        else:
            print(f'GitHub：{gh.why}')
        return 0
    export_all()
    counts, lines = run(dry=a.dry_run)
    print('\n'.join(lines))
    return 0


if __name__ == '__main__':
    import sys
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main())
