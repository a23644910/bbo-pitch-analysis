# -*- coding: utf-8 -*-
"""同一個選手的投手卡（engine/cardfamily.py）＋預測時合在一起（predict.Predictor family）。
用真的名字條（tests/baseline/card_bars：12/10 看圖標好答案的 27 對，同一人 12、只差一個字的不同人 15）。
  python tests/test_cardfamily.py
"""
import csv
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
import cardfamily as CF  # noqa: E402
import predict  # noqa: E402

fails = []


def check(name, ok, info=''):
    print(('  OK  ' if ok else '  NG  ') + name + (f'（{info}）' if info else ''))
    if not ok:
        fails.append(name)


BARS = os.path.join(ROOT, 'tests', 'baseline', 'card_bars')


def real(name):
    """真的名字條（12/10 比賽當下 m_、直播 v_；只有棒球選手的名字，沒有玩家 ID）"""
    return cv2.imdecode(np.fromfile(os.path.join(BARS, name + '.png'), np.uint8), cv2.IMREAD_COLOR)


print('① 真的名字條：看圖標好答案的 27 對（同一人 12：不同顏色、有沒有年份、清楚 vs 糊；不同人 15：只差一個字的）')
with open(os.path.join(BARS, 'pairs.csv'), encoding='utf-8') as f:
    pairs = list(csv.DictReader(f))
feat = {}
for p in pairs:
    for k in (p['a'], p['b']):
        if k not in feat:
            feat[k] = CF.name_feat(real(k))
same_ok = sum(CF.is_same(feat[p['a']], feat[p['b']]) for p in pairs if p['same'] == '1')
diff_bad = [(p['a'], p['b']) for p in pairs if p['same'] == '0' and CF.is_same(feat[p['a']], feat[p['b']])]
n_same = sum(p['same'] == '1' for p in pairs)
check(f'同一人都認得出來（{same_ok}/{n_same}）', same_ok == n_same)
check('不同人都沒認錯', not diff_bad, str(diff_bad))
check('沒有名字條的不會出錯', CF.name_feat(None) is None and CF.name_feat(np.zeros((21, 171, 3), np.uint8)) is None)

print('② 算一次存起來（card_family.json）、只重算有變的、別台電腦的直播卡照舊保留')
main = paths.DB
os.makedirs(os.path.join(main, 'pitchers'), exist_ok=True)
# J.費南德茲：16 年紅卡（清楚、糊）、黑卡；E.菲利浦斯 另一個人
for pid, src in {'P0001': 'm_P0026', 'P0002': 'm_P0089', 'P0003': 'm_P0014', 'P0004': 'm_P0071'}.items():
    cv2.imencode('.png', real(src))[1].tofile(os.path.join(main, 'pitchers', f'{pid}_bar.png'))
nb = CF.update(main, {'': main})
check('J.費南德茲 三張連在一起、E.菲利浦斯 自己一張', sorted(nb.get('P0001', [])) == ['P0002', 'P0004'] and 'P0003' not in nb, str(nb))
with open(os.path.join(main, CF.CACHE), encoding='utf-8') as f:
    data = json.load(f)
data['sigs']['own-zzz:P0009'] = '1:1'                                   # 別台電腦（桌機）的直播卡
data['nb']['own-zzz:P0009'] = ['P0003']
data['nb']['P0003'] = ['own-zzz:P0009']
with open(os.path.join(main, CF.CACHE), 'w', encoding='utf-8') as f:
    json.dump(data, f)
cv2.imencode('.png', real('v_P0002'))[1].tofile(os.path.join(main, 'pitchers', 'P0005_bar.png'))   # 直播裡的 J.費南德茲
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

print('③ 預測：這張卡自己沒投過，同選手的卡夠多 → 第一球就猜得出來；球種對不上的不合')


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
