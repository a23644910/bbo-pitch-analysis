# -*- coding: utf-8 -*-
"""Gemini 判讀（engine/judge.py、labels.py、gemini.py，v2.0.57 P2-3）＋每晚整理成 GitHub issue（engine/digest.py，P2-4）。
不連網路：Gemini、GitHub 都用假的（transport）。字卡用 tests/baseline/cards 的真字卡（答案在 cards.csv）。
GitHub Actions 每次 push／PR 跑（python tests/test_judge.py）。"""
import base64
import csv
import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='bbo_judge_')
os.environ['BBO_DATA'] = TMP
os.environ.pop('BBO_GEMINI_API_KEY', None)
os.environ.pop('BBO_GITHUB_TOKEN', None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import paths  # noqa: E402
import labels  # noqa: E402
import gemini  # noqa: E402
import judge  # noqa: E402
import digest  # noqa: E402
import issues  # noqa: E402
import cardreader  # noqa: E402
import store  # noqa: E402
from pitcherdb import PitcherDB  # noqa: E402

FAILS = []


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info and not ok else ''))
    if not ok:
        FAILS.append(name)


CARDS = os.path.join(ROOT, 'tests', 'baseline', 'cards')
ANS = {r['file']: r for r in csv.DictReader(open(os.path.join(ROOT, 'tests', 'baseline', 'cards.csv'), encoding='utf-8-sig'))}
FIELDS = ['idx', 'unix_time', 'time', 'inning', 'half', 'balls', 'strikes', 'outs', 'count_age', 'score_away', 'score_home',
          'result', 'pitch', 'speed', 'name_score', 'pitcher_id', 'mode', 'pitcher_slot', 'pitcher_player', 'batter_slot',
          'batter_player', 'game_no']
PLAYER = 'Tester01'          # 假的玩家 ID（不能出現在要發到 GitHub 的內容裡）

# 每一球：(字卡檔名, 程式讀到的球種)；程式讀到的球速＝答案（除了特別寫的）
GAME1 = [('bbo_20261205_230530_p0001.png', '新球種5'), ('bbo_20261205_230530_p0006.png', '新球種5'),   # 兩張都是 強化curv
         ('bbo_20261205_230530_p0002.png', '新球種6'), ('bbo_20261205_230530_p0005.png', '新球種6'),   # 混了兩種
         ('bbo_20261205_230530_p0007.png', '新球種7'),                                                 # 只有一張
         ('bbo_20261205_230530_p0008.png', '新球種8'), ('bbo_20261205_230530_p0010.png', '新球種8'),   # Gemini 球速對不上
         ('bbo_20261205_230530_p0009.png', '四縫線'), ('bbo_20261205_230530_p0011.png', '強化p-curv'),
         ('bbo_20261205_230530_p0012.png', '三振右曲'),     # 程式認錯（答案 三振左曲）→ 抽查要抓到
         ('bbo_20261205_230530_p0015.png', '四縫線'), ('bbo_20261205_230530_p0016.png', '三振左曲')]
GAME2 = [('bbo_20261205_230530_p0024.png', '新球種7')]      # 第二場又一張 新球種7（Gemini 讀成 指叉球，跟上一場一樣）


def make_bar(text, path):
    im = np.full((21, 171, 3), 30, np.uint8)
    cv2.putText(im, text, (6, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
    cv2.imencode('.png', im)[1].tofile(path)


def make_game(name, plan, t0=1000):
    gd = os.path.join(paths.CAPTURES, name)
    os.makedirs(os.path.join(gd, 'pitches'), exist_ok=True)
    rows = []
    for i, (fn, prog) in enumerate(plan, 1):
        a = ANS[fn]
        shutil.copy(os.path.join(CARDS, fn), os.path.join(gd, 'pitches', f'p{i:04d}_card.png'))
        rows.append(dict(idx=i, unix_time=t0 + 20 * i, time=f'00:{i:02d}:00', inning=1, half='上', balls=0, strikes=0, outs=0,
                         count_age=0.2, score_away=0, score_home=0, result=a['result'], pitch=prog, speed=a['speed'],
                         name_score=0.7 if prog.startswith('新球種') else 0.97, pitcher_id='P0001', mode='multi',
                         pitcher_slot='4P', pitcher_player='U0001', batter_slot='1P', batter_player='U0002', game_no=1))
    with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(gd, 'events.csv'), 'w', encoding='utf-8-sig') as f:
        f.write('type,idx,unix_time,time,info\n')
    with open(os.path.join(gd, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'version': '2.0.57'}, f)
    return gd, rows


# ---- 資料庫：新投手卡 P0001、新玩家 U0001、U0002（名字條圖） ----
os.makedirs(os.path.join(paths.DB, 'pitchers'), exist_ok=True)
os.makedirs(os.path.join(paths.DB, 'players', 'pitchers'), exist_ok=True)
shutil.copy(os.path.join(ROOT, 'tests', 'baseline', 'card_bars', 'm_P0005.png'), os.path.join(paths.DB, 'pitchers', 'P0001_bar.png'))
make_bar(PLAYER, os.path.join(paths.DB, 'players', 'pitchers', 'U0001_bar.png'))
make_bar('???', os.path.join(paths.DB, 'players', 'pitchers', 'U0002_bar.png'))
G1 = 'bbo_20261212_210000'
with open(os.path.join(paths.DB, 'pitchers.json'), 'w', encoding='utf-8') as f:
    json.dump({'P0001': {'name': '', 'color': '金', 'games': [G1], 'first_seen': '2026-12-12 21:00'}}, f)
with open(os.path.join(paths.DB, 'players', 'pitchers.json'), 'w', encoding='utf-8') as f:
    json.dump({'U0001': {'name': '', 'games': [G1], 'first_seen': '2026-12-12 21:00'},
               'U0002': {'name': '', 'games': [G1], 'first_seen': '2026-12-12 21:00'}}, f)
pdb_before = PitcherDB(paths.DB, 'P')        # 收集器開著（判讀前就讀了 pitchers.json）

gd1, rows1 = make_game(G1, GAME1)
issues.write(gd1, paths.DB, source='live')
iss1 = json.load(open(os.path.join(gd1, 'issues.json'), encoding='utf-8'))
check('問題報告：4 種新球種、新投手卡、新玩家', iss1['summary']['by_type'].get('new_pitch') == 7
      and iss1['summary']['by_type'].get('new_pitcher_card') == 1 and iss1['summary']['by_type'].get('new_player') == 2,
      str(iss1['summary']['by_type']))

# ---- 假的 Gemini：看圖（md5）回答 ----
IMG = {}
for name in (G1,):
    for i, (fn, _) in enumerate(GAME1, 1):
        IMG[hashlib.md5(judge.png(os.path.join(gd1, 'pitches', f'p{i:04d}_card.png'), judge.CARD_SCALE)).hexdigest()] = ('card', fn)
IMG[hashlib.md5(judge.png(os.path.join(paths.DB, 'pitchers', 'P0001_bar.png'), judge.BAR_SCALE)).hexdigest()] = ('bar', 'P0001')
IMG[hashlib.md5(judge.png(os.path.join(paths.DB, 'players', 'pitchers', 'U0001_bar.png'), judge.BAR_SCALE)).hexdigest()] = ('player', 'U0001')
IMG[hashlib.md5(judge.png(os.path.join(paths.DB, 'players', 'pitchers', 'U0002_bar.png'), judge.BAR_SCALE)).hexdigest()] = ('player', 'U0002')
SEEN = []


def answer(kind, key):
    if kind == 'bar':
        return {'readable': True, 'year': '', 'name': 'P.尼克羅'}
    if kind == 'player':
        return {'readable': key == 'U0001', 'name': PLAYER if key == 'U0001' else ''}
    a = ANS[key]
    out = {'readable': True, 'result': a['result'], 'pitch': a['pitch'], 'speed': float(a['speed'])}
    if key == 'bbo_20261205_230530_p0007.png' or key == 'bbo_20261205_230530_p0024.png':
        out['pitch'] = '指叉球'                       # 新球種7：兩場兩張都讀成 指叉球
    if key == 'bbo_20261205_230530_p0010.png':
        out['speed'] = float(a['speed']) + 1.0          # 新球種8：球速對不上（可能不是同一張）
    return out


def fake_gemini(url, headers, body):
    parts = body['contents'][0]['parts']
    assert headers.get('x-goog-api-key') == 'k' and 'generateContent' in url
    assert body['generationConfig']['temperature'] == 0 and body['generationConfig'].get('responseSchema')
    h = hashlib.md5(base64.b64decode(parts[1]['inlineData']['data'])).hexdigest()
    kind, key = IMG.get(h, ('?', ''))
    SEEN.append((kind, key))
    if kind == '?':
        return 200, {'candidates': [{'content': {'parts': [{'text': '{"readable": false, "result": "", "pitch": "", "speed": null}'}]}}]}
    return 200, {'candidates': [{'content': {'parts': [{'text': json.dumps(answer(kind, key), ensure_ascii=False)}]}}],
                 'usageMetadata': {'totalTokenCount': 300}}


sleeps = []
client = gemini.Client(key='k', transport=fake_gemini, sleep=sleeps.append)
res = judge.judge_game(gd1, client=client, log=lambda *a: None)
np_ = {r['label']: r for r in res['new_pitch']}
check('新球種5：兩張都讀到 強化curv、球速對得上 → 自動用正名', np_['新球種5']['why'] == 'ok' and labels.alias('main', '新球種5') == '強化curv',
      str(np_['新球種5']))
check('新球種6：兩張讀到不一樣（混了兩種）→ 不改', np_['新球種6']['why'] == 'names_differ' and not labels.alias('main', '新球種6'))
check('新球種7：只有一張 → 先不改（記下來）', np_['新球種7']['why'] == 'only_one' and not labels.alias('main', '新球種7'))
check('新球種8：一張球速對不上 → 只剩一張能當證據，不改', np_['新球種8']['why'] == 'only_one' and not labels.alias('main', '新球種8'),
      np_['新球種8']['why'])
ck = {c['idx']: c for c in res['checks']}
check('抽查：每場 3 張讀得好好的字卡', sum(1 for c in res['checks'] if c['kind'] == 'spot') == 3, str([(c['kind'], c['idx']) for c in res['checks']]))
check('抽查抓到程式認錯（三振右曲 → Gemini 三振左曲、球速一樣）', 10 in ck and ck[10]['verdict'] == 'name_diff', str(ck.get(10)))
check('抽查讀得一樣的算一樣', all(c['verdict'] == 'agree' for k, c in ck.items() if k != 10), str(ck))
meta = json.load(open(os.path.join(paths.DB, 'pitchers.json'), encoding='utf-8'))
pl = json.load(open(os.path.join(paths.DB, 'players', 'pitchers.json'), encoding='utf-8'))
check('新投手卡取名字（name_by gemini）', meta['P0001'].get('name') == 'P.尼克羅' and meta['P0001'].get('name_by') == 'gemini', str(meta['P0001']))
check('新玩家：讀得清楚的取名字、看不清楚的不取', pl['U0001'].get('name') == PLAYER and not pl['U0002'].get('name'))
check('每次至少隔一下（免費額度）', len(sleeps) >= res['calls'] - 1 and all(s > 0 for s in sleeps), f'{len(sleeps)} / {res["calls"]}')
check('judge.json、judge.md 寫好了', os.path.exists(os.path.join(gd1, 'judge.json')) and os.path.exists(os.path.join(gd1, 'judge.md')))
iss1b = json.load(open(os.path.join(gd1, 'issues.json'), encoding='utf-8'))
check('問題報告重寫：新球種5 不再問、新投手卡不再問', iss1b['summary']['by_type'].get('new_pitch') == 5
      and not iss1b['summary']['by_type'].get('new_pitcher_card'), str(iss1b['summary']['by_type']))
sc = {c['name']: c for c in iss1b['self_check']}
check('自我檢查：有正名的變多', sc['字卡球種（有正名）']['ok'] == 7, str(sc['字卡球種（有正名）']))

# 收集器開著時存 pitchers.json：不能蓋掉剛取的名字
pdb_before.save()
meta = json.load(open(os.path.join(paths.DB, 'pitchers.json'), encoding='utf-8'))
check('收集器存檔留著 Gemini 剛取的名字', meta['P0001'].get('name') == 'P.尼克羅', str(meta['P0001']))

# 再跑一次：判讀過就跳過
n0 = client.calls
judge.judge_game(gd1, client=client, log=lambda *a: None)
check('判讀過的不再問', client.calls == n0)

# 第二場：新球種7 又一張，跟上一場讀到一樣 → 湊到 2 張
G2 = 'bbo_20261213_210000'
gd2, _ = make_game(G2, GAME2, t0=5000)
for i, (fn, _) in enumerate(GAME2, 1):
    IMG[hashlib.md5(judge.png(os.path.join(gd2, 'pitches', f'p{i:04d}_card.png'), judge.CARD_SCALE)).hexdigest()] = ('card', fn)
issues.write(gd2, paths.DB, source='live')
res2 = judge.judge_game(gd2, client=client, log=lambda *a: None)
r7 = [r for r in res2['new_pitch'] if r['label'] == '新球種7'][0]
check('跨場次湊到兩張一樣（指叉球）→ 自動用正名', r7['why'] == 'ok' and labels.alias('main', '新球種7') == '指叉球', str(r7))

# ---- 正名用在哪裡 ----
cardreader.set_new_names_path(os.path.join(paths.DB, 'new_pitch_names.npz'))
check('讀字卡：新球種5 → 強化curv（之後讀到的）', cardreader._alias('新球種5') == '強化curv' and cardreader._alias('新球種6') is None)
with open(os.path.join(paths.DB, 'all_pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.DictWriter(f, fieldnames=['game'] + FIELDS)
    w.writeheader()
    for r in rows1:
        w.writerow(dict(r, game=G1))
rows = store.load()
p5 = [r for r in rows if r.get('pitch_raw') == '新球種5']
check('store.load：以前的球也用正名（原本的在 pitch_raw）', len(p5) == 2 and all(r['pitch'] == '強化curv' for r in p5))
check('沒有正名的照舊', sum(1 for r in rows if r['pitch'] == '新球種6') == 2)

# 兩台給同一個新球種不同名字 → 都不用
other = os.path.join(labels.folder(), 'aliases_OTHERPC.json')
json.dump({'main': {'新球種5': {'name': '強化curve', 'by': 'gemini'}, '新球種9': {'name': '巨怪滑球', 'by': 'gemini'}}},
          open(other, 'w', encoding='utf-8'), ensure_ascii=False)
labels._CACHE['sig'] = None
check('兩台不一樣的不用、別台的照用', labels.alias('main', '新球種5') is None and labels.alias('main', '新球種9') == '巨怪滑球')
os.remove(other)
labels._CACHE['sig'] = None

# ---- 每晚整理（P2-4） ----
check('判讀完放雲端 learned\\reports', os.path.exists(os.path.join(digest.root(), G1, 'judge.json'))
      and os.path.exists(os.path.join(digest.root(), G1, 'issues.json')))
check('測試模式（BBO_DATA）不會發到真的 GitHub', not digest.GitHub().ok)
GH = {'issues': [], 'comments': []}


def fake_github(method, path, body):
    if method == 'GET' and '/issues?' in path:
        return 200, [dict(i) for i in GH['issues']]
    if method == 'POST' and path.endswith('/issues'):
        n = len(GH['issues']) + 1
        GH['issues'].append({'number': n, 'title': body['title'], 'body': body['body'], 'labels': body.get('labels')})
        return 201, {'number': n}
    if method == 'POST' and path.endswith('/comments'):
        GH['comments'].append((int(path.split('/')[-2]), body['body']))
        return 201, {'id': 1}
    return 404, {'message': 'not found'}


gh = digest.GitHub(transport=fake_github)
now = datetime.datetime(2026, 12, 14, 4, 30)
counts, lines = digest.run(gh=gh, now=now, host='LAPTOP', log=lambda *a: None)
titles = {i['title'] for i in GH['issues']}
# v2.0.79：同一類一個 issue 只剩「自動取的名字」；要修的問題開工作單（tests/test_tickets.py），只出現一次的先累積
check('每晚整理：自動取的名字一個 issue；只出現一次的問題還不開工作單',
      titles == {'每晚檢查：Gemini 自動取的名字（不對就 undo）'} and counts.get('card-misread') and counts.get('new-pitch'), f'{titles} {counts}')
allbody = '\n'.join(i['body'] for i in GH['issues']) + '\n'.join(b for _, b in GH['comments'])
check('GitHub 上沒有玩家的遊戲 ID', PLAYER not in allbody and '玩家 1 位取了名字' in allbody)
check('新球種正名、投手卡名字有寫', '新球種5 → 強化curv' in allbody and 'P0001＝P.尼克羅' in allbody)
dr = open(os.path.join(paths.LEARNED, 'digest_draft.md'), encoding='utf-8').read()
check('草稿：每一類都有、字卡圖寫的是使用者電腦上的位置、沒有玩家 ID', 'data\\captures\\' + G1 + '\\pitches\\p' in dr and PLAYER not in dr
      and digest.CATS['card-misread'][0] in dr and digest.CATS['new-pitch'][0] in dr)
check('issue 有記號、標 nightly', all('<!-- bbo-nightly:' in i['body'] and i['labels'] == ['nightly'] for i in GH['issues']))
check('學習報告那幾行：幾項、還在累積幾種', any('還在累積' in x for x in lines), str(lines))
n_issues = len(GH['issues'])
counts2, _ = digest.run(gh=gh, now=now, host='LAPTOP', log=lambda *a: None)
check('整理過的不再發', not counts2 and len(GH['issues']) == n_issues and not GH['comments'])
# 第三場：同一個認錯（三振右曲 其實是 三振左曲）又出現 → 開一張工作單
G3 = 'bbo_20261214_200000'
gd3, _ = make_game(G3, [('bbo_20261205_230530_p0034.png', '三振右曲')], t0=9000)
for i in (1,):
    IMG[hashlib.md5(judge.png(os.path.join(gd3, 'pitches', f'p{i:04d}_card.png'), judge.CARD_SCALE)).hexdigest()] = \
        ('card', 'bbo_20261205_230530_p0034.png')
issues.write(gd3, paths.DB, source='live')
judge.judge_game(gd3, client=client, log=lambda *a: None)
digest.run(gh=gh, now=now, host='LAPTOP', log=lambda *a: None)
tk = [i for i in GH['issues'] if 'ticket' in i['labels']]
if os.environ.get('SHOW'):
    for i in GH['issues']:
        print('=====', i['title'], i['labels']); print(i['body'])
    for n, b in GH['comments']:
        print('===== 留言', n); print(b)
check('從真的判讀結果：同一個認錯出現兩次 → 一張工作單，兩個證據都在',
      len(tk) == 1 and '三振右曲' in tk[0]['title'] and G1 in tk[0]['body'] and G3 in tk[0]['body'] and PLAYER not in tk[0]['body'], str(tk))
# 沒有金鑰：馬上開一張，同一週不重複
c0 = len(GH['comments']) + len(GH['issues'])
digest.run(gh=gh, now=now, host='LAPTOP', log=lambda *a: None, extra={'judge-error': ['LAPTOP：沒有金鑰']})
c1 = len(GH['comments']) + len(GH['issues'])
digest.run(gh=gh, now=now + datetime.timedelta(days=1), host='LAPTOP', log=lambda *a: None, extra={'judge-error': ['LAPTOP：沒有金鑰']})
c2 = len(GH['comments']) + len(GH['issues'])
check('「沒有金鑰」馬上開一張、同一週只發一次', c1 == c0 + 1 and c2 == c1, f'{c0} {c1} {c2}')
# 沒有 GitHub 權限：只寫草稿、不記整理過
st0 = json.load(open(digest._state_path(), encoding='utf-8'))
nogh = digest.GitHub(transport=None)
check('沒有權限時 ok=False', not nogh.ok)

# v2.0.72：手動取正名（Claude 看圖讀出來、只出現一次 Gemini 不取的）
rc = labels.main(['add', '新球種9=H-二縫', '新球種5=別的', '不是新球種=X'])
check('手動取正名：寫進別名檔、記是手動；已經有正名的、格式不對的不寫', rc == 0 and labels.alias('main', '新球種9') == 'H-二縫'
      and labels.aliases_full().get('main', {}).get('新球種9', {}).get('by') == 'manual' and labels.alias('main', '新球種5') == '強化curv')
# ---- 拿掉自動取的名字 ----
n = labels.undo(kinds=['alias'], log=lambda *a: None)
check('undo：新球種正名拿掉（手動的也可以）', n == 3 and labels.alias('main', '新球種5') is None and labels.alias('main', '新球種7') is None
      and labels.alias('main', '新球種9') is None)
n = labels.undo(log=lambda *a: None)
meta = json.load(open(os.path.join(paths.DB, 'pitchers.json'), encoding='utf-8'))
pl = json.load(open(os.path.join(paths.DB, 'players', 'pitchers.json'), encoding='utf-8'))
check('undo：投手卡、玩家名字拿掉', n == 2 and not meta['P0001'].get('name') and not pl['U0001'].get('name'), f'{n} {meta["P0001"]}')
check('undo 過的不再拿一次', labels.undo(log=lambda *a: None) == 0)

# ---- Gemini 出錯 ----
def forbidden(url, headers, body):
    return 403, {'error': {'message': 'API key not valid'}}


c403 = gemini.Client(key='k', transport=forbidden, sleep=lambda s: None)
G4 = 'bbo_20261214_220000'
gd4, _ = make_game(G4, [('bbo_20261205_230530_p0031.png', '新球種12'), ('bbo_20261205_230530_p0019.png', '新球種12')], t0=12000)
issues.write(gd4, paths.DB, source='live')
r4 = judge.judge_game(gd4, client=c403, log=lambda *a: None)
check('金鑰錯（403）→ 停下來、記錄、之後會再判讀', r4['fatal'] and c403.dead and gd4 in judge.pending([gd4]) and c403.calls == 1, str(r4['fatal']))
tries = {'n': 0}


def busy(url, headers, body):
    tries['n'] += 1
    if tries['n'] == 1:
        return 429, {'error': {'message': 'quota', 'details': [{'retryDelay': '7s'}]}}
    return 200, {'candidates': [{'content': {'parts': [{'text': '{"readable": true, "name": "x"}'}]}}]}


waits = []
c429 = gemini.Client(key='k', transport=busy, sleep=waits.append, min_gap=0)
check('429：照它說的等一下再試', c429.ask('p', [b'x'], judge.SCHEMA_PLAYER)['name'] == 'x' and 7.0 in waits, str(waits))
check('沒有金鑰 → 不判讀、不開背景', not gemini.Client(key='').ok and not judge.spawn_background())
nokey = judge.judge_game(gd4, client=gemini.Client(key=''), log=lambda *a: None)
check('沒有金鑰的 judge.json 寫原因', '沒有金鑰' in nokey['fatal'])

# v2.0.64：TAB 球種表認不出來的名字（tab_unknown\）→ Gemini 讀兩張、一樣而且是已知的名字（或這張卡投過的）才加樣板
import tabcards  # noqa: E402
gd5 = os.path.join(TMP, 'captures', 'bbo_20261214_210000')
ud = os.path.join(gd5, 'tab_unknown')
os.makedirs(ud, exist_ok=True)
src = os.path.join(ROOT, 'tests', 'baseline', 'tab', 'names', 'd1214_u021_13.png')
idx5 = []
for j, (n, hint) in enumerate([(5, ['測試魔球']), (4, []), (1, ['測試魔球']), (3, [])], 1):
    fs = [f'u{j:03d}_a.png', f'u{j:03d}_b.png']
    for fn in fs:
        shutil.copy(src, os.path.join(ud, fn))
    idx5.append({'id': f'u{j:03d}', 'files': fs, 'n': n, 'cards': {'P0001': n}, 'grade': '最上', 'hint': hint})
json.dump(idx5, open(os.path.join(ud, 'index.json'), 'w', encoding='utf-8'), ensure_ascii=False)
ANS = iter(['測試魔球', '測試魔球', 'DY滑球', 'DW滑球', '亂寫的球', '亂寫的球'])


def fake_tab(url, headers, body):
    return 200, {'candidates': [{'content': {'parts': [{'text': json.dumps({'readable': True, 'name': next(ANS)}, ensure_ascii=False)}]}}]}


ctab = gemini.Client(key='k', transport=fake_tab, sleep=lambda s: None, min_gap=0)
res5 = {'tab_names': [], 'applied': {'tab': 0}}
judge.tab_names_step(gd5, ctab, lambda fn, *a: fn(*a), res5, log=lambda *a: None)
why5 = {r['id']: r['why'] for r in res5['tab_names']}
check('球種表名字：兩張都讀到「測試魔球」、這張卡投過 → 加樣板；讀到不一樣、不像球種名的不加；只讀到 1 次的不問',
      why5 == {'u001': 'ok', 'u002': 'differ', 'u004': 'unknown_name'} and res5['applied']['tab'] == 1 and ctab.calls == 6, str(why5))
tp5 = tabcards.name_templates(reload=True)
log5 = json.load(open(os.path.join(paths.LEARNED, tabcards.NAMES_LOG), encoding='utf-8'))
check('加的樣板在 learned（記是 Gemini 加的，可以用 add_tab_names.py --undo 拿掉）',
      '測試魔球' in tp5 and any(e['source'] == 'gemini' and '測試魔球' in e['key'] for e in log5))
im5 = __import__('cv2').imread(src)
check('加了之後同一個字形認得了（測試用的圖其實是 DY滑球，只拿加的那個樣板比）',
      tabcards.match_name(tabcards.name_feat(im5[0:tabcards.NAME_H + 4, 0:tabcards.NAME_W + 4]), {'測試魔球': tp5['測試魔球']})[0] == '測試魔球')

# ---- 不同的「新球種N」其實是同一種球（v2.0.82，工作單 #9：飛刀卡特被拆成 4 個、每個只有一張讀得清楚）
def tried(space, **labs):
    for lab, names in labs.items():
        judge._add_attempt(space, lab, [{'game': f'bbo_{lab}', 'idx': k, 'name': n} for k, n in enumerate(names)])


tried('t82', 新球種901=['飛刀卡特'], 新球種902=['飛刀卡特'], 新球種903=['飛刀卡特'], 新球種904=['飛刀卡特', '飛刀V2'],
      新球種905=['只有兩張'], 新球種906=['只有兩張'], 新球種907=['書僮曲球'], 新球種909=[])
labels.add_alias('t82', '新球種908', '書僮曲球', {'evidence': ['a/p0001', 'b/p0002']})
tried('t83', 新球種901=['只有兩張'])                      # 別的資料庫的編號：不能混在一起算
got = judge.same_names(log=lambda *a: None)
al = labels.aliases().get('t82', {})
check('3 張不同的字卡讀到「飛刀卡特」→ 三個新球種都取名', [al.get(f'新球種90{k}') for k in (1, 2, 3)] == ['飛刀卡特'] * 3, str(al))
check('已經取好名的（2 張證據）＋1 張 → 也算', al.get('新球種907') == '書僮曲球', str(al))
check('只有兩張、讀到兩種名字、沒讀到 → 不取', not any(al.get(f'新球種90{k}') for k in (4, 5, 6, 9)) and '新球種901' not in labels.aliases().get('t83', {}), str(al))
check('回傳取了幾個、再跑一次不會重複', got == 4 and judge.same_names(log=lambda *a: None) == 0, str(got))
labels.undo(kinds=['alias'], log=lambda *a: None)
check('人拿掉（--undo）之後不會又自己加回來', judge.same_names(log=lambda *a: None) == 0)

# ---- 只有一張的「新球種N」：現在的讀法重讀同一張字卡，跟 Gemini 讀到的一樣 → 取正名（v2.0.90，工作單 #22）
NOISE = os.path.join(ROOT, 'tests', 'baseline', 'cards_noise')
GN, GV, GB, GY = 'bbo_20261219_203008', 'bbo_20261210_220609', 'bbo_20261222_230548', 'bbo_20261226_203247'


def put(base, game, idx, src, sub='pitches', **meta):
    d = os.path.join(base, game)
    os.makedirs(os.path.join(d, sub), exist_ok=True)
    shutil.copy(src, os.path.join(d, sub, f'p{idx:04d}_card.png'))
    json.dump(meta, open(os.path.join(d, 'meta.json'), 'w', encoding='utf-8'))


put(paths.CAPTURES, GN, 530, os.path.join(NOISE, GN + '_p0530.png'), sub='unknown', ui_fix=None)
put(paths.CAPTURES, GN, 507, os.path.join(NOISE, GN + '_p0507.png'), ui_fix=None)
put(paths.CAPTURES, GN, 10, os.path.join(NOISE, GN + '_p0010.png'), ui_fix=None)
put(paths.CAPTURES, GB, 311, os.path.join(NOISE, GB + '_p0311.png'), ui_fix=1.75)                      # 桌機放大的（糊）
for k in (517, 534):                                                                                      # 工作單 #37：兩個各一張的 勇者變速
    put(paths.CAPTURES, GY, k, os.path.join(NOISE, f'{GY}_p{k:04d}.png'), sub='unknown', ui_fix=None)
put(os.path.join(paths.DATA, 'video', 'captures'), GV, 721,
    os.path.join(ROOT, 'tests', 'baseline', 'video_cards', 'bbo_20261208_211531_p0566.png'), video={'kind': 'own'}, ui_fix=1.0)   # 直播
npz = os.path.join(paths.DB, 'new_pitch_names.npz')
before = os.path.exists(npz) and open(npz, 'rb').read()
for sp, lab, g, k, nm in [('main', '新球種1169', GN, 530, 'S-指叉'), ('main', '新球種1168', GN, 507, '四縫線球'),
                          ('main', '新球種1160', GN, 10, 'LG曲球'), ('main', '新球種1189', GB, 311, 'EC卡特球'),
                          ('main', '新球種1216', GY, 517, '勇者變速'), ('main', '新球種1217', GY, 534, '勇者變速'),
                          ('main', '新球種1170', 'bbo_別台電腦的', 5, '四縫線'), ('own-t22', '新球種45', GV, 721, 'S-指叉')]:
    judge._add_attempt(sp, lab, [{'game': g, 'idx': k, 'name': nm}])
got = judge.reread_names(log=lambda *a: None)
al, own = labels.aliases().get('main', {}), labels.aliases().get('own-t22', {})
check('光線掃過的 S-指叉、桌機糊的 EC卡特球、直播的 S-指叉 → 都取正名',
      (al.get('新球種1169'), al.get('新球種1189'), own.get('新球種45')) == ('S-指叉', 'EC卡特球', 'S-指叉'), str((got, al, own)))
check('上面第一場只讀清楚一張的 新球種8 也補到（答案 三振左曲）', al.get('新球種8') == '三振左曲' and got == 6, str((got, al)))
check('勇者變速 有樣板了（v2.0.92）→ 兩個各只有一張的都補到正名', (al.get('新球種1216'), al.get('新球種1217')) == ('勇者變速',) * 2, str(al))
check('跟 Gemini 讀的不一樣、沒有樣板、字卡圖不在這台 → 不取', not {'新球種1168', '新球種1160', '新球種1170'} & set(al), str(al))
check('再跑一次不會重複、沒有寫新球種的字形檔', judge.reread_names(log=lambda *a: None) == 0
      and (os.path.exists(npz) and open(npz, 'rb').read()) == before)
labels.undo(kinds=['alias'], log=lambda *a: None)
check('人拿掉（--undo）之後不會又自己加回來（重讀的）', judge.reread_names(log=lambda *a: None) == 0)

shutil.rmtree(TMP, ignore_errors=True)
print()
print('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS))
sys.exit(1 if FAILS else 0)
