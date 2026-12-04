# -*- coding: utf-8 -*-
"""
投手卡資料庫報告：把所有比賽（db\\all_pitches.csv）依投手卡整理成一頁。
也可以單獨跑：python dbreport.py db
"""
import html
import json
import os
import sys
import time
from collections import Counter, defaultdict

from report import load, page, pitcher_block, bar_img


def make_db_report(db_folder, html_path=None, min_pitches=5):
    csv_path = os.path.join(db_folder, 'all_pitches.csv')
    html_path = html_path or os.path.join(db_folder, 'report.html')
    rows = load(csv_path) if os.path.exists(csv_path) else []
    meta = {}
    mp = os.path.join(db_folder, 'pitchers.json')
    if os.path.exists(mp):
        with open(mp, encoding='utf-8') as f:
            meta = json.load(f)
    by = defaultdict(list)
    for r in rows:
        if r.get('pitcher_id'):
            by[r['pitcher_id']].append(r)

    def side_of(rs):
        c = Counter('me' if r.get('pitcher_side') == 'mate' else r.get('pitcher_side')
                    for r in rs if r.get('pitcher_side') in ('opp', 'me', 'mate'))
        return c.most_common(1)[0][0] if c else '?'

    def last_seen(pid):
        return meta.get(pid, {}).get('last_seen', '')

    opp = sorted([p for p in by if side_of(by[p]) == 'opp'], key=last_seen, reverse=True)
    mine = sorted([p for p in by if side_of(by[p]) == 'me'], key=lambda p: -len(by[p]))
    games = sorted(set(r['game'] for r in rows))

    def title_of(pid):
        m = meta.get(pid, {})
        g = len(set(r['game'] for r in by[pid]))
        name = m.get('name') or f'{pid}（{m.get("color", "?")}卡）'
        return f'{name}｜{g} 場'

    body = [f'<h1>投手卡資料庫</h1><div class="muted small">更新：{time.strftime("%Y-%m-%d %H:%M")}｜'
            f'{len(games)} 場、{len(rows)} 球、{len(by)} 張投手卡</div>'
            '<div class="muted small">同一張卡不管誰用都算在一起；「誰投的」列出用過這張卡的玩家，兩個人以上可以展開「依玩家分開看」。名字條圖片就是遊戲右下角那條；'
            '想取名字可以改 db\\pitchers.json 的 "name"，或跟 Claude 說。</div>']
    # 目錄
    body.append('<h2>對手投手卡<span class="n">最近遇到的在前面</span></h2>')
    if not opp:
        body.append('<p class="muted">還沒有資料</p>')
    shown = 0
    for pid in opp:
        rs = by[pid]
        if len(rs) < min_pitches:
            continue
        shown += 1
        body.append(pitcher_block(rs, title_of(pid), db_folder, pid, chase=True, by_player=True))
    few = [p for p in opp if len(by[p]) < min_pitches]
    if few:
        body.append('<details><summary>資料太少的卡（少於 %d 球）</summary>' % min_pitches)
        for pid in few:
            body.append(f'<div>{bar_img(db_folder, pid)}{html.escape(title_of(pid))}｜{len(by[pid])} 球</div>')
        body.append('</details>')
    if mine:
        body.append('<details><summary>我方投手卡</summary>')
        for pid in mine:
            body.append(pitcher_block(by[pid], title_of(pid), db_folder, pid, chase=False))
        body.append('</details>')
    with open(html_path, 'w', encoding='utf-8') as f:
        f.write(page('BBO 投手卡資料庫', '\n'.join(body)))
    return html_path


if __name__ == '__main__':
    import paths
    print(make_db_report(sys.argv[1] if len(sys.argv) > 1 else paths.DB))
