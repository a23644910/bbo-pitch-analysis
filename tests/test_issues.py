# -*- coding: utf-8 -*-
"""問題紀錄（engine/issues.py）的規則測試：用做出來的小場次，確認每種問題都抓得到、正常的球不會被當問題。
GitHub Actions 每次 push／PR 跑（python tests/test_issues.py）。讀影片之後也用同一套，改規則要先過這個。"""
import csv
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import issues  # noqa: E402

FIELDS = ['idx', 'unix_time', 'time', 'inning', 'half', 'balls', 'strikes', 'outs', 'count_age', 'score_away',
          'score_home', 'result', 'pitch', 'speed', 'name_score', 'pitcher_id', 'mode', 'pitcher_slot', 'pitcher_player',
          'batter_slot', 'batter_player', 'game_no']


def row(i, t, b, s, o, res, pitch='四縫線', speed='150.1', **kw):
    r = dict(idx=i, unix_time=1000 + t, time=f'00:00:{t:02d}', inning=1, half='上', balls=b, strikes=s, outs=o,
             count_age=0.2, score_away=0, score_home=0, result=res, pitch=pitch if res != 'CONTACT' else '',
             speed=speed if res != 'CONTACT' else '', name_score=0.99, pitcher_id='P0001', mode='multi',
             pitcher_slot='4P', pitcher_player='U0002', batter_slot='1P', batter_player='U0001', game_no=1)
    r.update(kw)
    return r


def run(rows, source='test', db=None):
    d = tempfile.mkdtemp(prefix='bbo_20261207_120000_')
    gd = os.path.join(d, 'bbo_20261207_120000')
    os.makedirs(gd)
    with open(os.path.join(gd, 'pitches.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(gd, 'events.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        f.write('type,idx,unix_time,time,info\n')
    issues.write(gd, db, source=source)
    with open(os.path.join(gd, 'issues.json'), encoding='utf-8') as f:
        return json.load(f)


def types(res):
    return sorted(i['type'] for i in res['issues'])


# 1. 正常的一個打席：沒有問題
ok = [row(1, 0, 0, 0, 0, 'BALL'), row(2, 9, 1, 0, 0, 'STRIKE'), row(3, 18, 1, 1, 0, 'CONTACT'),   # 界外
      row(4, 27, 1, 2, 0, 'CONTACT'), row(5, 36, 1, 2, 0, 'STRIKE'),                                  # 兩好球界外、三振
      row(6, 45, 0, 0, 1, 'BALL'), row(7, 54, 1, 0, 1, 'CONTACT'),                                    # 打進場 → 下一個打者
      row(8, 63, 0, 0, 2, 'STRIKE')]
res = run(ok)
assert types(res) == [], types(res)
assert all(c['ok'] == c['total'] for c in res['self_check'] if c['total']), res['self_check']

# 2. 每種問題各一個
bad = [row(1, 0, 0, 0, 0, 'BALL', pitch='新球種3'),
       row(2, 9, 1, 0, 0, 'STRIKE', speed=''),
       row(3, 18, 1, 1, 0, 'STRIKE', speed='14.3'),                       # 少讀中間的數字（v2.0.64 起 58.3 這種少讀開頭「1」的會自動補成 158.3，不再問）
       row(4, 30, 2, 2, 0, 'BALL', pitch=''),                             # 1-1 STRIKE 之後變 2-2：中間漏了一顆壞球
       row(5, 39, 3, 2, 0, 'CONTACT', pitcher_id=''),
       row(6, 41, 3, 2, 0, 'CONTACT', pitcher_slot=''),                   # 隔 2 秒球數沒變：同一球記兩次
       row(7, 50, 0, 0, 1, 'BALL', pitcher_player='S0007', mode='1v1'),   # 2v2 那場記成 1v1 編號
       row(8, 59, 1, 0, 1, 'BALL', inning='')]
res = run(bad)
t = types(res)
for k in ('new_pitch', 'no_speed', 'odd_speed', 'no_pitch_name', 'count_jump', 'no_pitcher_card', 'no_team',
          'wrong_player_id', 'no_scoreboard'):
    assert k in t, (k, t)
cj = [i for i in res['issues'] if i['type'] == 'count_jump']
assert any(i['idx'] == 4 for i in cj), cj                                 # 漏球
assert any(i['idx'] == 6 and '同一球記了兩次' in i['guess'] for i in cj), cj   # 重複
assert all(i['ask'] and i['answer_keys'] for i in res['issues'])
# 3. 影片：同一個球種這場的分數偏低（還沒看過、只差一個字母的新球種整批認成已有的）→ 問一次；即時的不問
low = [row(1, 0, 0, 0, 0, 'BALL', pitch='JH滑球', name_score=0.82), row(2, 9, 1, 0, 0, 'STRIKE', pitch='JH滑球', name_score=0.84),
       row(3, 18, 1, 1, 0, 'STRIKE', pitch='JH滑球', name_score=0.85), row(4, 27, 1, 2, 0, 'BALL', name_score=0.95)]
res = run(low, source='video_own')
cp = [i for i in res['issues'] if i['type'] == 'check_pitch']
assert len(cp) == 1 and cp[0]['guess'] == 'JH滑球' and cp[0]['idx'] == 1 and cp[0]['detail']['pitches'] == 3, cp
assert 'check_pitch' not in types(run(low)), '即時（非影片）不問'
# 4. 新投手卡：開著連打好幾場時資料庫記的是 bbo_…_1、bbo_…_2，也要問（12/12 筆電連打兩場，12 張新卡都沒問）
db = tempfile.mkdtemp(prefix='bbo_db_')
cards = {'P0001': {'games': ['bbo_20261207_120000_1', 'bbo_20261207_120000_2'], 'first_seen': '2026-12-07 12:01'},
         'P0002': {'games': ['bbo_20261207_120000'], 'first_seen': '2026-12-07 12:01'},
         'P0003': {'games': ['bbo_20261206_200000_1', 'bbo_20261207_120000_2'], 'first_seen': '2026-12-06 20:01'},
         'P0004': {'games': ['bbo_20261207_120000_1'], 'first_seen': '2026-12-07 12:01', 'name': '17 史博威'},
         'P0005': {'games': ['bbo_20261207_1200001'], 'first_seen': '2026-12-07 12:01'}}
with open(os.path.join(db, 'pitchers.json'), 'w', encoding='utf-8') as f:
    json.dump(cards, f)
two = [row(i + 1, i * 9, 0, 0, 0, 'BALL', pitcher_id=f'P000{i % 5 + 1}', game_no=1 + i // 5) for i in range(10)]
nc = sorted(i['detail']['pid'] for i in run(two, db=db)['issues'] if i['type'] == 'new_pitcher_card')
assert nc == ['P0001', 'P0002'], nc   # 以前見過的（P0003）、有名字的（P0004）、別的場次（P0005）不問
print(f'問題紀錄規則測試通過（正常 {len(ok)} 球 0 個問題；故意做錯的 {len(bad)} 球抓到 {len(t)} 個：{", ".join(sorted(set(t)))}）')
