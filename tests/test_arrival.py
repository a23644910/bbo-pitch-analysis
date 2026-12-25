# -*- coding: utf-8 -*-
"""球到落點的時間（mv_ta，v2.0.87）：比賽當下停在落點的圈比較大、晚 0.1～0.2 秒才出現、跟 ◎ 差幾像素 → 以前被當成還在飛，
到達晚記約 0.25 秒：「最後往哪轉」會反過來、揮空的看起來都像「太早按」、手機亂寫「晚點按」。

    python tests/test_arrival.py
"""
import csv
import json
import os
import shutil
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix='bbo_arr_')
os.environ['BBO_DATA'] = TMP
for k in ('BBO_NO_BACKFILL', 'BBO_GEMINI_API_KEY', 'BBO_GITHUB_TOKEN'):
    os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import backfill  # noqa: E402
import learn  # noqa: E402
import movement as M  # noqa: E402
import paths  # noqa: E402

FAILS = []


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


# ---------------------------------------------------------------- 假的一球：跟 12/24 看到的真的路線同一種樣子
FIN = (930.0, 850.0)          # ◎（落點）
ARRIVE = 0.10                 # 真的到達：◎ 出現後 0.10 秒


def ball(break_px=(0.0, 0.0), fps=30, arrive=ARRIVE, mark=(6.0, 5.0), overshoot=0.10, mark_after=0.24, hit=False):
    """飛的圈（大小 41）直直往落點跑、最後 0.25 秒往 break_px 彎；穿過落點再跑 overshoot 秒就不見；
    到達後 mark_after 秒，落點旁邊 mark 像素出現大一點（46）、不動的圈。hit＝打出去（圈在到達前一格就不見、馬上停在落點）。
    取樣錯開半格：真的球不會剛好在經過落點那一刻被拍到"""
    v = (60.0, 700.0)         # 每秒幾像素
    pts = []
    for k in range(int(-0.45 * fps), int(1.0 * fps)):
        t = (k + 0.5) / fps
        dt = t - arrive
        if dt <= (0 if hit else overshoot) and not (hit and dt > -1.0 / fps):
            c = max(0.0, 0.25 + dt) / 0.25           # 最後 0.25 秒開始彎
            x = FIN[0] - break_px[0] + v[0] * dt + break_px[0] * c * c
            y = FIN[1] - break_px[1] + v[1] * dt + break_px[1] * c * c
            pts.append([round(t, 3), [[round(x, 1), round(y, 1), 41.0]]])
        elif dt >= (0 if hit else mark_after):
            pts.append([round(t, 3), [[FIN[0] + mark[0], FIN[1] + mark[1], 46.0]]])
    return {'idx': 1, 't0': 100.0, 'fps': fps, 'live': True, 'pts': pts}


def row(**k):
    return dict({'idx': '1', 'unix_time': '100.0', 'result': 'STRIKE', 'loc_x': str(FIN[0]), 'loc_y': str(FIN[1]), 'zone_hand': 'R',
                 'batter_hand': 'R', 'pitcher_side': 'opp'}, **k)


print('— 到達＝飛的圈經過落點那一刻，不是停在落點的圈出現的時間')
for fps, tol in ((30, 0.02), (15, 0.04), (60, 0.012)):
    m = M.late(row(), ball(fps=fps))
    check(f'每秒 {fps} 張：到達時間差不到 {tol} 秒', m and abs(float(m['mv_ta']) - ARRIVE) <= tol, m)
m = M.late(row(result='CONTACT'), ball(hit=True))
check('打出去的（圈還沒到就不見）：照最後的速度推，差不到 0.03 秒', m and abs(float(m['mv_ta']) - ARRIVE) <= 0.03, m)
m = M.late(row(), ball(break_px=(-90.0, 110.0)))
check('往左下轉的球：最後往左下（以前會變成右上）', m and M.direction(float(m['mv_bu']), float(m['mv_bv'])) in ('左下', '下', '左'), m)
m0 = M.late(row(), ball())
check('直直進來的球：幾乎不轉', m0 and abs(float(m0['mv_bu'])) < 0.1 and abs(float(m0['mv_bv'])) < 0.1, m0)
check('記下是哪一種算法', m0.get('mv_ver') == M.MV_VER and 'mv_ver' in M.FIELDS)
check('沒有飛的圈（只有停住的、雜的）→ 算不出來就留空，不亂猜',
      M.late(row(), {'pts': [[t / 30, [[FIN[0], FIN[1], 46.0], [700, 700, 25.0]]] for t in range(30)]}) == {})

print('— 剛出現就估（early）跟 mv_ta 用同一個到達時間')
import early  # noqa: E402
check('同一個函式', early.arrival is M.arrival and early.SIZE_FLY == M.SIZE_FLY)

print('— 以前的球重算')
r = row(mv_ta='0.340', mv_bu='0.60', mv_bv='-0.70', mv_du='0', mv_dv='0', rel_left='0.55', rel_p='0.31', rel_votes='四縫線:0.6',
        key_t='-0.020', key_dt='-0.360', path_f='1,1,1,1,1,1')
M.redo(r, ball(break_px=(-90.0, 110.0)))
check('到達、早晚、往哪轉都換成對的', abs(float(r['mv_ta']) - ARRIVE) <= 0.02 and abs(float(r['key_dt']) + 0.12) <= 0.02 and float(r['mv_bv']) > 0, r)
check('比賽當下估的（rel_p、rel_votes）不動', r['rel_p'] == '0.31' and r['rel_votes'] == '四縫線:0.6', r)
r = row(mv_ta='0.340', mv_bu='0.60', mv_bv='-0.70', rel_left='0.55', key_t='-0.020', key_dt='-0.360')
M.redo(r, {'pts': [[t / 30, [[FIN[0], FIN[1], 46.0]]] for t in range(30)]})
check('現在算不出來的 → 舊的（錯的）清掉', r['mv_ta'] == '' and r['mv_bu'] == '' and r['key_dt'] == '' and r['key_t'] == '-0.020', r)
r = row(mv_ta='0.340', key_dt='-0.360')
check('沒有路線的球不動', M.redo(r, None) is False and r['mv_ta'] == '0.340', r)

print('— 手機「晚點按」、每晚報告只算新的到達時間')
old = [dict(row(), pitch='AP卡特球', key_swing='S', key_dt='-0.36') for _ in range(10)]
new = [dict(x, mv_ver=M.MV_VER) for x in old]
check('舊的到達時間 → 不提醒', M.Timing(old).tip('AP卡特球') is None and learn.late_pitch_lines(old) == [] and learn.key_dt(old[0]) is None)
check('新的到達時間、真的太早 → 才提醒', (M.Timing(new).tip('AP卡特球') or {}).get('early') == 10 and learn.key_dt(new[0]) == -0.36)

print('— 打完自動把以前的場次重算（backfill）')


def write_csv(p, rows, head):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=head, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def read_csv(p):
    with open(p, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


HEAD = ['idx', 'unix_time', 'result', 'loc_x', 'loc_y', 'zone_hand', 'game_no', 'pitch', 'key_swing', 'key_t', 'key_dt', 'mv_ta', 'mv_bu', 'mv_bv', 'rel_p']


def make_game(name, ver, tracks=True):
    gd = os.path.join(paths.CAPTURES, name)
    os.makedirs(gd, exist_ok=True)
    rows = [row(idx=str(i + 1), unix_time=str(1000 + 10 * i), game_no=1, pitch='AP卡特球', key_swing='S', key_t='-0.020', key_dt='-0.360',
                mv_ta='0.340', mv_bu='0.60', mv_bv='-0.70', rel_p='0.31') for i in range(3)]
    write_csv(os.path.join(gd, 'pitches.csv'), rows, HEAD)
    with open(os.path.join(gd, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({'version': ver}, f)
    if tracks:
        ds = [dict(ball(break_px=(-90.0, 110.0)), idx=1), dict(ball(), idx=2, pts=[[t / 30, [[FIN[0], FIN[1], 46.0]]] for t in range(30)])]
        with open(os.path.join(gd, 'tracks_full.jsonl'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(json.dumps(d) for d in ds) + '\n')          # 第 3 球沒有路線
    return [dict(r, game=name) for r in rows]


G = ['bbo_20261212_200000', 'bbo_20261213_200000', 'bbo_20261226_200000']
allp = make_game(G[0], '2.0.80') + make_game(G[1], '2.0.80', tracks=False) + make_game(G[2], '2.0.87')
write_csv(os.path.join(paths.DB, 'all_pitches.csv'), allp, ['game'] + HEAD)
job = [j for j in backfill.JOBS if j.id == 'arrival']
res = backfill.run(log=lambda *a: None, is_open=lambda: False, jobs=job)
ap = {(r['game'], r['idx']): r for r in read_csv(os.path.join(paths.DB, 'all_pitches.csv'))}
a, b, c = (ap[(G[0], str(i))] for i in (1, 2, 3))
check('共用資料庫：到達、早晚、往哪轉改對、記下新算法', abs(float(a['mv_ta']) - ARRIVE) <= 0.02 and abs(float(a['key_dt']) + 0.12) <= 0.02
      and float(a['mv_bv']) > 0 and a['mv_ver'] == M.MV_VER, a)
check('算不出來的清掉、沒有路線的不動、rel_p 不動', b['mv_ta'] == '' and b['key_dt'] == '' and c['mv_ta'] == '0.340' and a['rel_p'] == b['rel_p'] == '0.31', (b, c))
check('沒有路線檔、2.0.87 以後的場次不動', all(ap[(g, '1')]['mv_ta'] == '0.340' for g in G[1:]))
check('補之前的樣子留一份', os.path.exists(os.path.join(paths.DB, 'all_pitches.pre_arrival.csv'))
      and os.path.exists(os.path.join(paths.CAPTURES, G[0], 'pitches.pre_arrival.csv')))
check('報告有寫、球數沒變', '球到落點的時間' in res['lines'][0] and len(ap) == 9, res['lines'])
res = backfill.run(log=lambda *a: None, is_open=lambda: False, jobs=job)
check('補過的不再補', not res['lines'], res['lines'])

shutil.rmtree(TMP, ignore_errors=True)
print('\n' + ('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)))
sys.exit(1 if FAILS else 0)
