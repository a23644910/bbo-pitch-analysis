# -*- coding: utf-8 -*-
"""
賽後摘要：讀 pitches.csv，產生一頁 HTML（手機也好看）。
也可以單獨跑：python report.py captures\\bbo_xxx\\pitches.csv
"""
import base64
import csv
import html
import json
import os
import sys
from collections import Counter, defaultdict

CELLS = ['上左', '上中', '上右', '中左', '中中', '中右', '下左', '下中', '下右']
COUNT_GROUPS = ['第一球', '投手領先', '平手', '投手落後', '兩好球', '滿球數']
EDGE = 0.05           # 球心超出好球帶 5% 以內還算擦邊（球的半徑）
CHASE_MARGIN = 0.10   # 追打：超出 10% 以上才算，避免把擦邊好球當成追打
# 好球帶跟著打者左右打（v2.0.26）：畫面上的白框就是好球帶，左打整個往右 30 像素（1920 基準）。以前用的固定框
# (864,751)-(1057,901) 其實是左右打兩個框合起來 → 右打者右邊、左打者左邊的壞球被算進好球帶。
# 12/9 四部直播 687 顆壞球、1,377 顆好球：用白框＋擦邊 2%，壞球算進好球帶 3.3%（舊的 9.6%），好球一樣 77%（其他是追打）。
ZONE_FRAMES = {'R': (867.0, 749.0, 1033.7, 909.0), 'L': (897.5, 749.0, 1064.2, 909.0)}
EDGE_FRAME = 0.02
CHASE_FRAME = 0.08

CSS = '''
body{font-family:system-ui,"Microsoft JhengHei",sans-serif;margin:0;padding:16px;background:#14161a;color:#e8e8e8;line-height:1.5}
h1{font-size:20px;margin:0 0 4px} h2{font-size:18px;margin:28px 0 8px;border-bottom:1px solid #333;padding-bottom:4px}
h3{font-size:15px;margin:16px 0 6px;color:#bbb} h4{font-size:14px;margin:12px 0 4px;color:#aaa}
.n{font-size:13px;color:#999;margin-left:8px;font-weight:normal}
table{border-collapse:collapse;width:100%;max-width:720px;font-size:13px} th,td{border-bottom:1px solid #2a2d33;padding:4px 4px;text-align:left}
th{color:#999;font-weight:normal} .muted{color:#888} .small{font-size:12px}
.grids{display:flex;flex-wrap:wrap;gap:16px} .gridbox{width:150px} .cap{font-size:13px;margin-bottom:4px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:2px;border:2px solid #ddd;padding:2px}
.cell{height:40px;display:flex;align-items:center;justify-content:center;font-size:14px;color:#fff}
details{margin-top:20px} summary{cursor:pointer;color:#9cf}
.card{border:1px solid #2a2d33;border-radius:8px;padding:10px 12px;margin:14px 0;background:#1a1d22}
.bar{height:26px;vertical-align:middle;border-radius:3px;margin-right:8px}
.pl{height:20px;vertical-align:middle;border-radius:3px;margin:0 4px}
.who{margin:4px 0}
.warn{color:#f9a}
'''


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def load(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def count_group(r):
    b, s = _i(r.get('balls')), _i(r.get('strikes'))
    if b is None or s is None:
        return None
    if b == 0 and s == 0:
        return '第一球'
    if s == 2 and b == 3:
        return '滿球數'
    if s == 2:
        return '兩好球'
    if s > b:
        return '投手領先'
    if b > s:
        return '投手落後'
    return '平手'


def pitch_label(r):
    if r.get('pitch'):
        return r['pitch']
    if r.get('result') == 'CONTACT':
        return '擊到(不明)'
    return '（沒讀到）'


def reliable_loc(r):
    """落點可靠：有 ◎／字卡的球；被打出去的球（落點＝打到那一刻的藍圈）要藍圈有停在本壘（movement.ring_fields 寫的 ring_ok，
    v2.0.54）——以前打出去的球全部不算，被打出去的多是好球帶內的球，好球帶內 % 被低估（12/11 9 部直播：兩好球 21% → 38%）"""
    if r.get('zone_u') in (None, '') and (r.get('loc_x') in (None, '') or r.get('loc_y') in (None, '')):
        return False
    src = r.get('loc_source')
    if src in ('mark', 'card'):
        return r.get('zone_u') not in (None, '')
    return src == 'ring' and r.get('result') == 'CONTACT' and r.get('ring_ok') == '1'


def zone_uv(r):
    """落點相對好球帶 → (u, v, 擦邊, 追打門檻)。知道左右打（白框 zone_hand，沒有就頭盔 batter_hand）而且有畫面座標：
    用那一邊的白框；不然用舊的固定框（zone_u、zone_v）。拿不到回傳 None"""
    hand = r.get('zone_hand') or r.get('batter_hand')
    x, y = _f(r.get('loc_x')), _f(r.get('loc_y'))
    if hand in ZONE_FRAMES and x is not None and y is not None:
        x1, y1, x2, y2 = ZONE_FRAMES[hand]
        return (x - x1) / (x2 - x1), (y - y1) / (y2 - y1), EDGE_FRAME, CHASE_FRAME
    u, v = _f(r.get('zone_u')), _f(r.get('zone_v'))
    if u is None or v is None:
        return None
    return u, v, EDGE, CHASE_MARGIN


def cell_uv(r):
    """重新算格子（擦邊算框內）"""
    z = zone_uv(r)
    if z is None:
        return None
    u, v, e, _ = z
    if -e <= u <= 1 + e and -e <= v <= 1 + e:
        cu, cv = min(max(u, 0), 1), min(max(v, 0), 1)
        return CELLS[min(2, int(cv * 3)) * 3 + min(2, int(cu * 3))]
    return '帶外-' + ('高' if v < 0 else '低' if v > 1 else '') + ('左' if u < 0 else '右' if u > 1 else '')


def cell_text(c):
    return (c or '').replace('帶外-', '好球帶外 ')


def outside(r, m=EDGE):
    """位置可靠時：是不是在好球帶外。m＝EDGE（擦邊算好球帶內）或 CHASE_MARGIN（明顯的好球帶外，算追打）；
    用白框（分左右打）時換成白框的門檻"""
    if not reliable_loc(r):
        return None
    z = zone_uv(r)
    if z is None:
        return None
    u, v, e, ch = z
    if z[2] == EDGE_FRAME:
        m = ch if m == CHASE_MARGIN else e
    return u < -m or u > 1 + m or v < -m or v > 1 + m


def bar_img(db_folder, pid):
    if not db_folder or not pid:
        return ''
    p = os.path.join(db_folder, 'pitchers', f'{pid}_bar.png')
    if not os.path.exists(p):
        return ''
    with open(p, 'rb') as f:
        b64 = base64.b64encode(f.read()).decode()
    return f'<img class="bar" src="data:image/png;base64,{b64}" alt="{html.escape(pid)}">'


def player_img(db_folder, plid):
    """玩家 ID 圖（S＝1v1 記分板、U＝2v2 隊伍欄）"""
    if not db_folder or not plid:
        return ''
    sub = 'players1v1' if plid.startswith('S') else 'players'
    p = os.path.join(db_folder, sub, 'pitchers', f'{plid}_bar.png')
    if not os.path.exists(p):
        return html.escape(plid)
    with open(p, 'rb') as f:
        b64 = base64.b64encode(f.read()).decode()
    return f'<img class="pl" src="data:image/png;base64,{b64}" alt="{html.escape(plid)}" title="{html.escape(plid)}">'


def player_name(db_folder, plid):
    """玩家名字（db\\players\\pitchers.json 的 name；沒填就用編號）"""
    try:
        sub = 'players1v1' if plid.startswith('S') else 'players'
        with open(os.path.join(db_folder, sub, 'pitchers.json'), encoding='utf-8') as f:
            return json.load(f).get(plid, {}).get('name') or plid
    except (OSError, ValueError, TypeError, AttributeError):
        return plid


def players_line(rows, db_folder):
    c = Counter(r.get('pitcher_player') for r in rows if r.get('pitcher_player'))
    if not c:
        return ''
    return ('<div class="who small">誰投的：' +
            '、'.join(f'{player_img(db_folder, p)}{n} 球' for p, n in c.most_common()) + '</div>')


def pitch_table(rows, extra=True):
    by = defaultdict(list)
    for r in rows:
        by[pitch_label(r)].append(r)
    two = [r for r in rows if count_group(r) in ('兩好球', '滿球數') and r.get('pitch')]
    head = '<tr><th>球種</th><th>顆數</th><th>比例</th><th>平均</th><th>最快</th><th>好/壞</th>'
    if extra:
        head += '<th>好球帶外</th><th>兩好</th>'
    out = ['<table>' + head + '</tr>']
    for k, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        sp = [_f(r['speed']) for r in rs if _f(r.get('speed'))]
        avg = f'{sum(sp) / len(sp):.1f}' if sp else '–'
        top = f'{max(sp):.1f}' if sp else '–'
        st = sum(r['result'] == 'STRIKE' for r in rs)
        bl = sum(r['result'] == 'BALL' for r in rs)
        cells = (f'<tr><td>{html.escape(k)}</td><td>{len(rs)}</td><td>{len(rs) / len(rows):.0%}</td>'
                 f'<td>{avg}</td><td>{top}</td><td>{st}/{bl}</td>')
        if extra:
            o = [outside(r) for r in rs if outside(r) is not None]
            orate = f'{sum(o) / len(o):.0%}' if o else '–'
            t2 = sum(1 for r in two if pitch_label(r) == k)
            t2s = f'{t2 / len(two):.0%}' if two and rs[0].get('pitch') else '–'
            cells += f'<td>{orate}</td><td>{t2s}</td>'
        out.append(cells + '</tr>')
    out.append('</table>')
    if extra:
        out.append('<div class="muted small">好/壞＝字卡好球／壞球顆數；好球帶外＝看得到位置的球裡落在好球帶外的比例；兩好＝兩好球時丟這種球的比例。</div>')
    return '\n'.join(out)


def count_table(rows):
    out = ['<table><tr><th>球數</th><th>顆數</th><th>最常丟</th></tr>']
    any_row = False
    for gname in COUNT_GROUPS:
        rs = [r for r in rows if count_group(r) == gname and r.get('pitch')]
        if not rs:
            continue
        any_row = True
        c = Counter(r['pitch'] for r in rs)
        top = '、'.join(f'{html.escape(k)} {v / len(rs):.0%}' for k, v in c.most_common(3))
        out.append(f'<tr><td>{gname}</td><td>{len(rs)}</td><td>{top}</td></tr>')
    out.append('</table>')
    return '\n'.join(out) if any_row else '<p class="muted small">還沒有資料</p>'


def chase_table(rows):
    """對手投、你在打：帶外球你揮了多少（好球字卡＋落點在帶外＝揮空的壞球）"""
    by = defaultdict(lambda: [0, 0])
    for r in rows:
        if not r.get('pitch'):
            continue
        o = outside(r, CHASE_MARGIN)
        if not o:
            continue
        by[r['pitch']][0] += 1
        if r['result'] == 'STRIKE':
            by[r['pitch']][1] += 1
    if not by:
        return '<p class="muted small">還沒有好球帶外的資料</p>'
    out = ['<table><tr><th>球種</th><th>好球帶外</th><th>你追打</th><th>追打率</th></tr>']
    for k, (n, c) in sorted(by.items(), key=lambda kv: -kv[1][1]):
        cls = ' class="warn"' if n >= 3 and c / n >= 0.4 else ''
        out.append(f'<tr{cls}><td>{html.escape(k)}</td><td>{n}</td><td>{c}</td><td>{c / n:.0%}</td></tr>')
    out.append('</table><div class="muted small">追打＝落點在好球帶外（超出 10% 以上）卻出現好球字卡（揮空）。界外和打進場的球看不到，所以實際追打會更多。</div>')
    return '\n'.join(out)


def grid_html(rows, caption):
    c = Counter(cell_uv(r) for r in rows if reliable_loc(r))
    total = sum(c.values())
    if not total:
        return ''
    mx = max(c.values())
    cells = []
    for name in CELLS:
        n = c.get(name, 0)
        a = 0.12 + 0.75 * n / mx if n else 0.04
        cells.append(f'<div class="cell" style="background:rgba(230,80,60,{a:.2f})">{n or ""}</div>')
    outside_n = sum(v for k, v in c.items() if k.startswith('帶外'))
    detail = '、'.join(f'{k[3:]} {v}' for k, v in c.most_common() if k.startswith('帶外'))
    return (f'<div class="gridbox"><div class="cap">{caption}（{total}）</div><div class="grid">{"".join(cells)}</div>'
            f'<div class="muted small">好球帶外 {outside_n}{"：" + detail if detail else ""}</div></div>')


def grids(rows, n_types=4):
    by = defaultdict(list)
    for r in rows:
        if r.get('pitch'):
            by[r['pitch']].append(r)
    out = ['<div class="grids">', grid_html(rows, '全部'),
           grid_html([r for r in rows if count_group(r) in ('兩好球', '滿球數')], '兩好球後')]
    for k, rs in sorted(by.items(), key=lambda kv: -len(kv[1]))[:n_types]:
        out.append(grid_html(rs, html.escape(k)))
    out.append('</div><div class="muted small">位置只算沒被打到的球；從打者背後看，左＝畫面左邊；超出好球帶 5% 以內算擦邊、算框內。</div>')
    return '\n'.join(out)


def pitcher_block(rows, title, db_folder=None, pid=None, chase=False, by_player=False):
    out = [f'<div class="card"><div>{bar_img(db_folder, pid)}<b>{html.escape(title)}</b>'
           f'<span class="n">{len(rows)} 球</span></div>', players_line(rows, db_folder)]
    out.append('<h4>球種</h4>' + pitch_table(rows))
    out.append('<h4>依球數（有讀到球種的球）</h4>' + count_table(rows))
    if chase:
        out.append('<h4>你的選球</h4>' + chase_table(rows))
    out.append('<h4>位置</h4>' + grids(rows))
    if by_player:
        # 同一張卡被不同玩家用：配球習慣可能不一樣，分開看
        byp = defaultdict(list)
        for r in rows:
            if r.get('pitcher_player'):
                byp[r['pitcher_player']].append(r)
        many = [(p, rs) for p, rs in byp.items() if len(rs) >= 5]
        if len(many) >= 2:
            out.append('<details><summary>依玩家分開看</summary>')
            for p, rs in sorted(many, key=lambda kv: -len(kv[1])):
                out.append(pitcher_block(rs, f'{player_name(db_folder, p)} 用這張卡', db_folder, pid, chase))
            out.append('</details>')
    out.append('</div>')
    return '\n'.join(out)


def side_section(rows, title, db_folder, chase):
    out = [f'<h2>{html.escape(title)}<span class="n">{len(rows)} 球</span></h2>']
    if not rows:
        out.append('<p class="muted">沒有紀錄</p>')
        return '\n'.join(out)
    meta = {}
    if db_folder and os.path.exists(os.path.join(db_folder, 'pitchers.json')):
        with open(os.path.join(db_folder, 'pitchers.json'), encoding='utf-8') as f:
            meta = json.load(f)
    by = defaultdict(list)
    for r in rows:
        by[r.get('pitcher_id') or ''].append(r)
    for pid, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        if pid:
            m = meta.get(pid, {})
            name = m.get('name') or f'{pid}（{m.get("color", "?")}卡）'
        else:
            name = '沒認出投手'
        out.append(pitcher_block(rs, name, db_folder, pid, chase))
    return '\n'.join(out)


def listing_html(rows):
    out = ['<details><summary>逐球紀錄</summary><table class="small"><tr><th>#</th><th>時間</th><th>局</th>'
           '<th>投</th><th>投手</th><th>球數</th><th>結果</th><th>球種</th><th>球速</th><th>位置</th><th>天氣</th><th>風</th></tr>']
    for r in rows:
        side = {'opp': '對手', 'me': '我', 'mate': '隊友', 'watch': '觀戰'}.get(r.get('pitcher_side'), '?')
        if r.get('pitcher_slot'):
            side += r['pitcher_slot']
        cnt = f"{r.get('balls', '?')}-{r.get('strikes', '?')}"
        res = {'STRIKE': '好', 'BALL': '壞', 'CONTACT': '擊'}.get(r['result'], r['result'])
        out.append(f"<tr><td>{r['idx']}</td><td>{r['time'][:8]}</td><td>{r.get('inning', '')}{r.get('half', '')}</td>"
                   f"<td>{side}</td><td>{r.get('pitcher_id', '')}</td><td>{cnt}</td><td>{res}</td>"
                   f"<td>{html.escape(r.get('pitch') or '')}</td><td>{r.get('speed') or ''}</td><td>{html.escape(cell_text(cell_uv(r) or r.get('cell')))}</td>"
                   f"<td>{r.get('weather') or ''}</td><td>{(r.get('wind_kind') or '')}{r.get('wind_speed') or ''}</td></tr>")
    out.append('</table></details>')
    return '\n'.join(out)


def page(title, body):
    return (f'<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>'
            f'<style>{CSS}</style></head><body>{body}</body></html>')


def make_report(csv_path, html_path=None, title=None, db_folder=None):
    rows = load(csv_path)
    html_path = html_path or os.path.join(os.path.dirname(csv_path), 'report.html')
    opp = [r for r in rows if r.get('pitcher_side') == 'opp']
    me = [r for r in rows if r.get('pitcher_side') == 'me']
    mate = [r for r in rows if r.get('pitcher_side') == 'mate']
    seen = [r for r in rows if r.get('pitcher_side') == 'watch']      # 觀戰（v2.0.81）
    unk = len(rows) - len(opp) - len(me) - len(mate) - len(seen)
    t0 = rows[0]['time'][:8] if rows else ''
    t1 = rows[-1]['time'][:8] if rows else ''
    title = title or 'BBO 賽後摘要'
    body = (f'<h1>{html.escape(title)}</h1>'
            f'<div class="muted small">{t0} – {t1}｜共 {len(rows)} 球（對手 {len(opp)}、你 {len(me)}'
            f'{f"、隊友 {len(mate)}" if mate else ""}'
            f'{f"、觀戰 {len(seen)}" if seen else ""}'
            f'{f"、不確定 {unk}" if unk else ""}）</div>'
            f'<div class="muted small">球種、球速只有沒被打到的球才有（字卡）；「擊」＝打到的球。'
            f'{" 跨場累積請看 db 資料夾的 report.html。" if db_folder else ""}</div>'
            + (side_section(opp, '對手投球', db_folder, chase=True) if opp or not seen else '')
            + (side_section(me, '你投球', db_folder, chase=False) if me or not seen else '')
            + (side_section(mate, '隊友投球', db_folder, chase=False) if mate else '')
            + (side_section(seen, '觀戰（兩隊投球）', db_folder, chase=False) if seen else '')
            + listing_html(rows))
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(page(title, body))
    return html_path


if __name__ == '__main__':
    print(make_report(sys.argv[1], db_folder=sys.argv[2] if len(sys.argv) > 2 else None))
