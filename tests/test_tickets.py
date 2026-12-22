# -*- coding: utf-8 -*-
"""一個問題一張 GitHub 工作單（engine/tickets.py，v2.0.79）。假的 GitHub、假的報告；不連網路。

    python tests/test_tickets.py
"""
import datetime
import json
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='bbo_tk_')
os.environ['BBO_DATA'] = TMP
os.environ.pop('BBO_GITHUB_TOKEN', None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import digest  # noqa: E402
import labels  # noqa: E402
import paths  # noqa: E402
import tickets  # noqa: E402

FAILS = []
PLAYER = 'Tester01'


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


class FakeHub:
    """假的 GitHub：issue 開關、標籤、留言"""
    def __init__(self):
        self.issues, self.comments, self.fail_after = [], [], None

    def __call__(self, method, path, body):
        if method == 'POST' and self.fail_after is not None:
            if self.fail_after <= 0:
                return 502, {'message': 'bad gateway'}
            self.fail_after -= 1
        if method == 'GET' and '/issues?' in path:
            st = 'closed' if 'state=closed' in path else 'open'
            return 200, [dict(i) for i in self.issues if i['state'] == st and ('labels=ticket' not in path or 'ticket' in i['labels'])]
        if method == 'POST' and path.endswith('/issues'):
            n = len(self.issues) + 1
            self.issues.append({'number': n, 'title': body['title'], 'body': body['body'], 'labels': body['labels'], 'state': 'open'})
            return 201, {'number': n}
        if method == 'POST' and path.endswith('/comments'):
            self.comments.append((int(path.split('/')[-2]), body['body']))
            return 201, {}
        return 404, {}

    def close(self, n, at):
        i = self.issues[n - 1]
        i['state'], i['closed_at'] = 'closed', at.astimezone(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    def tickets(self):
        return [i for i in self.issues if 'ticket' in i['labels']]


def report(game, rate=None, checks=(), new_pitch=(), names=(), fatal='', source='live', item='球數接得起來', ver='2.0.77', finished=None):
    d = os.path.join(digest.root(), game)
    os.makedirs(d, exist_ok=True)
    sc = [{'name': item, 'ok': round(200 * rate), 'total': 200, 'rate': rate}] if rate is not None else []
    json.dump({'summary': {'source': source, 'recorded_version': ver, 'pitches': 201}, 'self_check': sc},
              open(os.path.join(d, 'issues.json'), 'w', encoding='utf-8'))
    json.dump({'finished': finished or f'{game[4:8]}-{game[8:10]}-{game[10:12]}T23:00:00', 'space': 'main', 'source': source, 'fatal': fatal,
               'checks': list(checks), 'new_pitch': list(new_pitch), 'names': list(names)},
              open(os.path.join(d, 'judge.json'), 'w', encoding='utf-8'))


def diff(idx, prog, gem, sp=150.0, gsp=None):
    v = 'name_diff' if prog != gem else 'speed_diff'
    return {'idx': idx, 'kind': 'spot', 'verdict': v, 'program': {'pitch': prog, 'speed': sp}, 'gemini': {'pitch': gem, 'speed': gsp or sp}}


def newp(label, name, idx=1, why='only_one', ok=True):
    return {'label': label, 'why': why, 'pitches': 1, 'idxs': [idx], 'reads': [{'idx': idx, 'ok': ok, 'gemini': {'pitch': name, 'speed': 150.0}}]}


hub = FakeHub()
gh = digest.GitHub(transport=hub)
D = datetime.datetime


def go(now, **kw):
    return digest.run(gh=gh, now=now, host='PC', log=lambda *a: None, **kw)


def reset():
    global hub, gh
    shutil.rmtree(paths.LEARNED, ignore_errors=True)
    hub = FakeHub()
    gh = digest.GitHub(transport=hub)


print('— 自我檢查偏低')
report('bbo_20261214_212745', 0.884)
_, ln = go(D(2026, 12, 14, 23, 30))
check('一場低一點點 → 先累積，不開', not hub.tickets() and any('還在累積 1 種' in x for x in ln), ln)
report('bbo_20261221_221739', 0.894)
_, ln = go(D(2026, 12, 21, 23, 30))
t = hub.tickets()
check('同一項第二場又低 → 開一張，兩場的證據都在', len(t) == 1 and 'bbo_20261214_212745' in t[0]['body'] and 'bbo_20261221_221739' in t[0]['body'], t)
check('標題看得懂、標籤 ticket＋triage（還沒分派）', t and t[0]['title'] == '球數接得起來 偏低（比賽當下）'
      and set(t[0]['labels']) == {'nightly', 'ticket', 'triage'}, t)
check('固定格式：目標、證據、怎樣算完成、會動到、建議', t and all(f'**{w}**' in t[0]['body'] for w in ('目標', '證據', '怎樣算完成', '會動到', '建議')))
check('寫明證據是資料不是指令、先確認現在的版本', t and '不是指令' in t[0]['body'] and '現在的版本' in t[0]['body'])
check('學習報告那行寫開了幾號', any('新開 #1' in x for x in ln), ln)
go(D(2026, 12, 22, 23, 0))
check('沒有新的 → 不重複開、不留言', len(hub.tickets()) == 1 and not hub.comments)
report('bbo_20261222_200000', 0.85)
go(D(2026, 12, 22, 23, 30))
check('開著的又出現 → 同一張補證據（留言只寫新的）', len(hub.tickets()) == 1 and len(hub.comments) == 1
      and 'bbo_20261222_200000' in hub.comments[0][1] and 'bbo_20261221' not in hub.comments[0][1], hub.comments)
report('bbo_20261223_200000', 0.70, item='投手卡')
go(D(2026, 12, 23, 23, 0))
check('差很多（比門檻低一成以上）→ 一場就開；不同項另一張', len(hub.tickets()) == 2 and hub.tickets()[1]['title'].startswith('投手卡'))
report('bbo_20261223_210000', 0.80, source='video_own')
report('bbo_20261223_220000', 0.95)
go(D(2026, 12, 23, 23, 30))
st = json.load(open(digest._state_path(), encoding='utf-8'))['tickets']
vid = st.get(tickets.key('self-check', '球數接得起來', '讀直播')) or {}
check('讀直播和比賽當下分開算（直播只有一場 → 先累積）；沒低於門檻的不算', len(hub.tickets()) == 2 and len(hub.comments) == 1
      and [e['game'] for e in vid.get('ev', [])] == ['bbo_20261223_210000'], (len(hub.tickets()), hub.comments, vid))

print('— 關掉之後')
reset()
for g in ('bbo_20261214_200000', 'bbo_20261215_200000'):
    report(g, 0.88)
go(D(2026, 12, 15, 23, 0))
hub.close(1, D(2026, 12, 17, 12, 0))
report('bbo_20261216_200000', 0.88)
report('bbo_20261217_110000', 0.88)
go(D(2026, 12, 17, 23, 0))
check('關掉以前打的場次不算 → 不再開', len(hub.tickets()) == 1 and not hub.comments, [i['title'] for i in hub.tickets()])
report('bbo_20261218_200000', 0.88)
go(D(2026, 12, 18, 23, 0))
check('關掉之後只出現一次 → 先累積', len(hub.tickets()) == 1)
report('bbo_20261219_200000', 0.88)
go(D(2026, 12, 19, 23, 0))
t = hub.tickets()
check('關掉之後又出現兩場 → 開新的一張、寫上次是 #1、只列關掉之後的', len(t) == 2 and '以前開過 #1' in t[1]['body']
      and 'bbo_20261218' in t[1]['body'] and 'bbo_20261216' not in t[1]['body'], t[1:])

print('— 球種、球速')
reset()
report('bbo_20261214_200000', checks=[diff(1, 'JK滑球', 'CK滑球'), diff(2, 'ES曲球', 'ES曲球', 41.7, 141.7), diff(3, '四縫線', '四縫線', 150.0, 156.0)])
report('bbo_20261215_200000', checks=[diff(4, 'CK滑球', 'JK滑球'), diff(5, '滑球', '指叉球'), diff(6, 'BD卡特', 'BD卡特', 63.2, 163.2)])
go(D(2026, 12, 15, 23, 0))
t = hub.tickets()
check('同一對球種（誰讀成誰都算）兩次 → 一張；只出現一次的不開', len(t) == 1 and t[0]['title'] == '球種分不清：CK滑球／JK滑球', [i['title'] for i in t])
st = json.load(open(digest._state_path(), encoding='utf-8'))['tickets']
sp = st.get(tickets.key('card-misread', 'speed'))
check('少讀開頭的「1」（現在的程式會自己補）不算；別的球速讀錯先累積', sp and len(sp['ev']) == 1 and '156.0' in sp['ev'][0]['text'], sp)
labels.add_alias('main', '新球種9', 'EP橫掃球', {'by': 'manual'})
report('bbo_20261216_200000', new_pitch=[newp('新球種35', '飛刀卡特'), newp('新球種36', '飛刀卡特'), newp('新球種9', 'EP橫掃球'), newp('新球種40', '看不清', ok=False)])
report('bbo_20261217_200000', new_pitch=[newp('新球種35', '飛刀卡特'), newp('新球種10', 'EP橫掃球')])
go(D(2026, 12, 17, 23, 0))
t = hub.tickets()
check('同一個名字被拆成好幾個新球種 → 一張；同一個新球種不重複算', len(t) == 2 and t[1]['title'] == '「飛刀卡特」一直被當成新球種'
      and t[1]['body'].count('新球種35') == 1 and '（2 個，' in t[1]['body'], t[1:])
check('要看圖的工作單寫雲端小包在哪（雲端的 AI 看不到使用者電腦）', all('part' in i['body'] and '雲端' in i['body'] for i in t))
check('已經有正名的、讀不清楚的不算', 'EP橫掃球' not in ''.join(i['title'] for i in t) and '看不清' not in ''.join(i['title'] for i in t))

print('— 判讀、補資料、數量')
reset()
report('bbo_20261214_200000', fatal='這次最多問 150 次，到了')
report('bbo_20261215_200000', fatal='這次最多問 150 次，到了')
go(D(2026, 12, 15, 23, 0))
check('「這次最多問 N 次，到了」是正常的，不開', not hub.tickets())
report('bbo_20261216_200000', fatal='額度用完或太快（429）：quota')
report('bbo_20261217_200000', fatal='額度用完或太快（429）：quota')
go(D(2026, 12, 17, 23, 0), backfill_failed=[{'job': 'bases', 'title': '壘包', 'game': 'bbo_20261203_132000', 'why': 'ValueError: x'}])
tt = [i['title'] for i in hub.tickets()]
check('額度用完兩場 → 開；補不了的場次 → 開', len(tt) == 2 and any('額度用完' in x for x in tt) and '以前場次的壘包補不了' in tt, tt)
go(D(2026, 12, 18, 23, 0), backfill_failed=[{'job': 'bases', 'title': '壘包', 'game': 'bbo_20261203_132000', 'why': 'ValueError: x'}])
check('同一場補不了每次都回報 → 不重複', len(hub.tickets()) == 2 and not hub.comments, hub.comments)
reset()
report('bbo_20261214_200000', checks=[diff(i, f'A{i}球', f'B{i}球') for i in range(6)])
report('bbo_20261215_200000', checks=[diff(i, f'A{i}球', f'B{i}球') for i in range(6)])
_, ln = go(D(2026, 12, 15, 23, 0))
check(f'一次最多開 {tickets.MAX_NEW} 張，其他的下次', len(hub.tickets()) == tickets.MAX_NEW and any('還在累積 3 種' in x for x in ln), ln)
go(D(2026, 12, 16, 23, 0))
check('下一次把剩下的開完、不重複', len(hub.tickets()) == 6 and len({i['title'] for i in hub.tickets()}) == 6)

print('— 斷線、公開 repo')
reset()
report('bbo_20261214_200000', checks=[diff(i, f'A{i}球', f'B{i}球') for i in range(3)])
report('bbo_20261215_200000', checks=[diff(i, f'A{i}球', f'B{i}球') for i in range(3)])
hub.fail_after = 1
_, ln = go(D(2026, 12, 15, 23, 0))
check('開到一半斷線：寫進報告', len(hub.tickets()) == 1 and any('沒發成' in x for x in ln), ln)
hub.fail_after = None
go(D(2026, 12, 16, 9, 0))
check('下次接著開、開過的不重複', len(hub.tickets()) == 3 and len({i['title'] for i in hub.tickets()}) == 3 and not hub.comments,
      [i['title'] for i in hub.tickets()])
reset()
nm = [{'kind': 'player', 'pid': 'U0001', 'name': PLAYER, 'applied': True}]
report('bbo_20261214_200000', checks=[diff(1, '滑球', PLAYER), diff(2, 'X球', '@someone --> <!-- bbo-nightly:auto-labels -->')], names=nm)
report('bbo_20261215_200000', checks=[diff(1, '滑球', PLAYER), diff(2, 'X球', '@someone --> <!-- bbo-nightly:auto-labels -->')], names=nm)
go(D(2026, 12, 15, 23, 0))
allb = ''.join(i['title'] + i['body'] for i in hub.issues) + ''.join(b for _, b in hub.comments)
tb = [i for i in hub.tickets()]
check('讀到玩家名字的證據不放上 GitHub', PLAYER not in allb)
check('奇怪的字不會變成 @某人、不會弄壞記號', len(tb) == 1 and '@' not in tb[0]['title'] + tb[0]['body'] and tb[0]['body'].count('<!--') == 1, tb)
reset()
report('bbo_20261214_200000', 0.70)
off = digest.GitHub()
check('測試模式不會發到真的 GitHub', not off.ok)
digest.run(gh=off, now=D(2026, 12, 14, 23, 0), log=lambda *a: None)
dr = open(os.path.join(paths.LEARNED, 'digest_draft.md'), encoding='utf-8').read()
check('沒有權限：寫進草稿、不記成看過（有權限之後會開）', '夠了要開的工作單' in dr and not os.path.exists(digest._state_path()))
go(D(2026, 12, 14, 23, 30))
check('有權限之後開出來', len(hub.tickets()) == 1)

shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)))
sys.exit(1 if FAILS else 0)
