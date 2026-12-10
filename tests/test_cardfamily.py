# -*- coding: utf-8 -*-
"""同一個選手的投手卡（engine/cardfamily.py）＋預測時合在一起（predict.Predictor family）。
用畫的假名字條：同名字不同年份／卡色／清楚程度 → 同一人；只差一個字母、不同名字 → 不同人。
  python tests/test_cardfamily.py
"""
import json
import os
import sys
import tempfile

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_cf_')
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import paths  # noqa: E402
import pitcherdb as P  # noqa: E402
import cardfamily as CF  # noqa: E402
import predict  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info else ''))
    if not ok:
        fails.append(name)


RED, BLACK, GOLD, PURPLE = (45, 40, 200), (40, 30, 25), (40, 160, 200), (190, 60, 120)


def bar(text, bg, blur=0.0, cursor=False):
    """名字條（BAR_BOX 大小 171x21）：左邊 SP 標、名字（白字）、右邊天氣圖示"""
    w, h = P.BAR_BOX[2] - P.BAR_BOX[0], P.BAR_BOX[3] - P.BAR_BOX[1]
    im = np.zeros((h, w, 3), np.uint8)
    im[:] = bg
    cv2.rectangle(im, (1, 2), (20, 18), (30, 20, 20), -1)
    cv2.putText(im, 'SP', (3, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (230, 230, 230), 1, cv2.LINE_AA)
    x0 = P.NAME_BOX[0] - P.BAR_BOX[0] + 2
    cv2.putText(im, text, (x0, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.circle(im, (w - 10, h // 2), 7, (240, 240, 240), -1)
    if cursor:
        cv2.fillPoly(im, [np.array([[118, 4], [118, 16], [127, 10]])], (255, 230, 120))
    if blur:
        big = cv2.resize(im, None, fx=1.75, fy=1.75, interpolation=cv2.INTER_LINEAR)
        im = cv2.resize(cv2.GaussianBlur(big, (0, 0), blur), (w, h), interpolation=cv2.INTER_AREA)
    return im


feat = lambda t, bg, **k: CF.name_feat(bar(t, bg, **k))   # noqa: E731
print('① 名字一樣（不看年份、卡色、清楚程度、滑鼠游標）＝同一個選手')
a = feat('17 SMITH', RED)
check('紅卡有年份 vs 黑卡沒年份', CF.is_same(a, feat('SMITH', BLACK)))
check('紅卡 vs 金卡（名字置中也一樣）', CF.is_same(a, CF.name_feat(bar('    SMITH', GOLD))))
check('17 年 vs 19 年、桌機糊的', CF.is_same(a, feat('19 SMITH', RED, blur=0.8)))
check('紫卡、名字後面有滑鼠游標', CF.is_same(a, feat('17 SMITH', PURPLE, cursor=True)))
print('② 名字不一樣＝不同人')
for other in ('17 SMOTH', '17 JONES', '17 SMITHSON', '17 KIM'):
    full, worst = CF.same_name(a, feat(other, RED))
    check(f'SMITH vs {other.split()[1]}', not CF.is_same(a, feat(other, RED)), f'{full:.2f}／{worst:.2f}')

print('③ 算一次存起來（card_family.json）、只重算有變的、別台電腦的直播卡照舊保留')
main = paths.DB
os.makedirs(os.path.join(main, 'pitchers'), exist_ok=True)
for pid, (t, bg, bl) in {'P0001': ('17 SMITH', RED, 0), 'P0002': ('SMITH', BLACK, 0), 'P0003': ('17 JONES', RED, 0),
                         'P0004': ('19 SMITH', RED, 0.8)}.items():
    cv2.imencode('.png', bar(t, bg, blur=bl))[1].tofile(os.path.join(main, 'pitchers', f'{pid}_bar.png'))
nb = CF.update(main, {'': main})
check('SMITH 三張連在一起、JONES 自己一張', sorted(nb.get('P0001', [])) == ['P0002', 'P0004'] and 'P0003' not in nb, str(nb))
with open(os.path.join(main, CF.CACHE), encoding='utf-8') as f:
    data = json.load(f)
data['sigs']['own-zzz:P0009'] = '1:1'                                   # 別台電腦（桌機）的直播卡
data['nb']['own-zzz:P0009'] = ['P0003']
data['nb']['P0003'] = ['own-zzz:P0009']
with open(os.path.join(main, CF.CACHE), 'w', encoding='utf-8') as f:
    json.dump(data, f)
cv2.imencode('.png', bar('SMITH', GOLD))[1].tofile(os.path.join(main, 'pitchers', 'P0005_bar.png'))
nb = CF.update(main, {'': main})
check('新的卡加進去', 'P0005' in nb.get('P0002', []), str(nb.get('P0002')))
check('這台沒有的直播卡照舊保留', nb.get('P0003') == ['own-zzz:P0009'], str(nb.get('P0003')))
check('CF.load 讀得到', CF.load(main) == nb)
check('比賽中第一次出現的卡：當下找', CF.neighbors('P0005', main, {'': main}) == ['P0001', 'P0002', 'P0004'],
      str(CF.neighbors('P0005', main, {'': main})))
# 筆電：雲端同步後檔案時間不一樣 → 比賽當下的卡要重算，但看不到桌機的直播卡；跟它們的關係要留著
with open(os.path.join(main, CF.CACHE), encoding='utf-8') as f:
    data = json.load(f)
data['sigs']['P0003'] = 'other:time'
with open(os.path.join(main, CF.CACHE), 'w', encoding='utf-8') as f:
    json.dump(data, f)
nb = CF.update(main, {'': main})
check('重算這台的卡、跟別台電腦直播卡的關係還在', nb.get('P0003') == ['own-zzz:P0009'] and nb.get('own-zzz:P0009') == ['P0003'],
      f"{nb.get('P0003')} / {nb.get('own-zzz:P0009')}")

print('④ 預測：這張卡自己沒投過，同選手的卡夠多 → 第一球就猜得出來；球種對不上的不合')


def row(i, card, pitch, b=0, s=0):
    return {'idx': i, 'unix_time': 1000 + i, 'game': 'g', 'card': card, 'balls': b, 'strikes': s, 'pitch': pitch,
            'result': 'STRIKE', 'zone_u': 0.5, 'zone_v': 0.5, 'loc_source': 'mark', 'pitcher_side': 'opp'}


rows = [row(i, 'P0001', '蝴蝶球' if i % 3 else '四縫線') for i in range(20)]
fam = {'P0002': ['P0001'], 'P0001': ['P0002']}
pr = predict.Predictor(rows, family=fam)
q = pr.predict(['P0002'], 0, 0)
check('同選手的卡 20 球 → 新卡第一球就有預測', q['mix'] and q['mix'][0][0] == '蝴蝶球' and q['n_card'] == 0 and q['n_family'] == 20, str(q))
check('沒給同選手 → 跟以前一樣不猜', predict.Predictor(rows).predict(['P0002'], 0, 0)['mix'] == [])
check('有同選手時、這張卡自己夠多的結果跟以前一樣',
      predict.Predictor(rows, family=fam).predict(['P0001'], 0, 0)['mix'] == predict.Predictor(rows).predict(['P0001'], 0, 0)['mix'])
rows2 = rows + [row(100 + i, 'P0002', '指叉球' if i % 2 else '滑球') for i in range(16)]   # 例外：同名字但球種完全不同
q2 = predict.Predictor(rows2, family=fam).predict(['P0002'], 0, 0)
check('球種對不上（韓版／台版、黃卡以下 vs 紅卡以上…）→ 不合', q2['n_family'] == 0 and '蝴蝶球' not in [k for k, _ in q2['mix']], str(q2))
e1 = predict.exam(rows + [row(200 + i, 'P0002', '蝴蝶球') for i in range(5)])
e2 = predict.exam(rows + [row(200 + i, 'P0002', '蝴蝶球') for i in range(5)], family=fam)
check('自我考試：同選手一起算猜得到新卡的球', e2['type_n'] == e1['type_n'] + 5 and e2['top1'] >= e1['top1'] + 5, f"{e1['type_n']} → {e2['type_n']}")

print()
if fails:
    print(f'失敗 {len(fails)} 項：' + '、'.join(fails))
    sys.exit(1)
print('全部通過')
