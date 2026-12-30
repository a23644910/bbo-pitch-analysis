# -*- coding: utf-8 -*-
"""問題紀錄（P2-1）＋賽後問題報告（P2-2）。

一場結束後（即時收集、重新整理、之後讀影片都一樣）從這場「存下來的東西」找出看不懂／可疑的地方。
比賽中不多做任何事（不影響幀數）：只讀 pitches.csv、events.csv、meta.json、存下來的圖，和資料庫。

輸出（場次資料夾裡）：
  issues.jsonl  一行一個問題（給程式、Gemini 判讀用；欄位見 make_issue）
  issues.json   摘要＋自我檢查＋全部問題（Antigravity 整理 GitHub issue 用）
  issues.md     給人和 AI 看的報告（附圖連結）
  issues\\      新玩家、新投手卡的名字圖（從資料庫複製，報告才看得到）

每個問題都有 ask（要問的事）和 answer_keys（回答要填哪些欄位），之後 Gemini 判讀（P2-3）照這個回答。

用法：python engine/issues.py 場次資料夾 [資料庫資料夾]
"""
import csv
import datetime
import json
import os
import shutil
import sys

SPEED_MIN, SPEED_MAX = 100.0, 185.0   # 球速合理範圍（清楚畫面的場次沒有低於 100 的；12/5 讀錯的都是少一個「1」；R-速球 有 177.0、179.0）
DUP_GAP = 4.0   # 兩球隔不到這麼多秒、球數沒變＝同一球記了兩次（資料庫 1335 對：<3.1 秒的 8 對全是，下一對 4.4 秒是真的兩球）
CHECK_PITCH_MED = 0.86   # 影片：這場某個球種的分數中位數低於這個 → 問一次「真的是這個球種嗎」
#   還沒看過、只差一個字母的新球種會整批被認成已有的（12/9 11/30 深夜那段直播：JD滑球 7 球認成 JH滑球，分數 0.81～0.86；
#   那部認對的最低 0.863）。認錯不會變成「新球種」，不問就沒人知道。四部直播模擬：每部 0～2 個

# 類型：(嚴重度, 中文名, 要問的事, 回答欄位)
TYPES = {
    'new_pitch': ('warn', '新球種（沒有樣板）', '字卡上的球種名稱是什麼？', ['pitch']),
    'check_pitch': ('warn', '球種可能認錯（這場這個球種的分數偏低）', '這幾球字卡上的球種真的是這個嗎？不是的話是什麼？', ['pitch']),
    'no_pitch_name': ('warn', '球種沒讀到', '字卡上的球種名稱是什麼？', ['pitch']),
    'no_speed': ('warn', '球速沒讀到', '字卡上的球速是多少（km/h）？', ['speed']),
    'odd_speed': ('warn', '球速不合理', '字卡上的球速是多少（km/h）？', ['speed']),
    'no_pitcher_card': ('warn', '投手卡沒認到', '右下面板投手名字條寫什麼（卡名）？', ['card_name']),
    'no_team': ('warn', '2v2 誰投誰打沒讀到', '左右隊伍欄：誰的名字是黃色（在投）、誰的 nP 是黃色（在打）？', ['pitcher_slot', 'batter_slot']),
    'wrong_player_id': ('error', '2v2 記成 1v1 的玩家編號', '這球是 2v2：誰在投、誰在打？', ['pitcher_slot', 'batter_slot']),
    'no_scoreboard': ('warn', '局數／比分沒讀到', '記分板上是幾局、上下、比分多少？', ['inning', 'half', 'score_away', 'score_home']),
    'count_jump': ('warn', '球數接不起來（可能漏球或球數讀錯）', '這兩球中間有沒有沒記到的球？前後的球數各是多少？',
                   ['missed_pitches', 'balls_before', 'strikes_before', 'outs_before']),
    'new_player': ('info', '新玩家（要取名字）', '這個玩家的遊戲 ID 是什麼？', ['name']),
    'new_pitcher_card': ('info', '新投手卡（要取名字）', '這張投手卡的名字是什麼？', ['name']),
}


def make_issue(kind, idx=None, time='', guess='', conf=None, img='', detail=None, source=''):
    sev, title, ask, keys = TYPES[kind]
    return {'id': f'{kind}-{idx if idx is not None else (detail or {}).get("pid", "")}', 'type': kind, 'severity': sev,
            'title': title, 'idx': idx, 'time': time, 'guess': guess, 'conf': conf, 'img': img,
            'ask': ask, 'answer_keys': keys, 'detail': detail or {}, 'source': source}


def _read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _next_counts(b, s, o, res):
    """這一球之後，下一球投之前可能的（B, S, O）"""
    out = set()
    if res == 'BALL':
        out.add((b + 1, s, o) if b < 3 else (0, 0, o))          # 四壞 → 下一個打者
    elif res == 'STRIKE':
        out.add((b, s + 1, o) if s < 2 else (0, 0, o + 1))      # 三振
        if s >= 2:
            out.add((0, 0, o))                                  # 不死三振
    elif res == 'CONTACT':
        out.add((b, min(s + 1, 2), o))                          # 界外
        for oo in range(o, 3):
            out.add((0, 0, oo))                                 # 打進場 → 下一個打者
    return out


def _multi_games(rows):
    """哪幾場（game_no）是 2v2／3v3：那場有任何一球看到左右面板就算（沒看到面板的球也是 2v2）"""
    return {r.get('game_no') or '' for r in rows if r.get('mode') == 'multi'}


def count_jumps(rows):
    """一球一球跟球數：這球之前的球數＋結果 → 下一球之前應該是哪幾種；對不上＝中間可能漏了球（或球數讀錯）"""
    out = []
    for p, q in zip(rows, rows[1:]):
        try:
            b, s, o = int(p['balls']), int(p['strikes']), int(p['outs'])
            b2, s2, o2 = int(q['balls']), int(q['strikes']), int(q['outs'])
        except (TypeError, ValueError, KeyError):
            continue
        if (p.get('game_no') or '') != (q.get('game_no') or ''):
            continue
        gap = (_f(q.get('unix_time')) or 0.0) - (_f(p.get('unix_time')) or 0.0)
        if 0 <= gap < DUP_GAP and (b, s, o) == (b2, s2, o2):
            out.append((p, q))   # 兩顆真的球不可能隔這麼近：同一球記了兩次（兩好球後的界外球數也不變，只看球數抓不到）
            continue
        # 局數沒讀到的那一球只比上下半
        same_half = (p.get('half') == q.get('half') and
                     (not p.get('inning') or not q.get('inning') or p.get('inning') == q.get('inning')))
        if not same_half:
            # 換半局：這一球要能造成第三個出局
            if o == 2 or (p.get('result') == 'CONTACT' and o >= 1):
                continue
        elif (b2, s2, o2) in _next_counts(b, s, o, p.get('result')):
            continue
        out.append((p, q))
    return out


def _frame_before(gd, events, t):
    """這個時間之前最近一張燈號畫面（count\\cNNNN_full.jpg）"""
    best = None
    for et, i in events:
        if et <= t + 0.2:
            best = i
        else:
            break
    if best is None:
        return ''
    p = f'count/c{best:04d}_full.jpg'
    return p if os.path.exists(os.path.join(gd, p)) else ''


def _card_img(gd, idx):
    for sub in ('unknown', 'pitches'):
        p = f'{sub}/p{int(idx):04d}_card.png'
        if os.path.exists(os.path.join(gd, p)):
            return p
    return ''


def _game_start(game_id):
    """bbo_20261205_232805 → '2026-12-05 23:28'（資料庫 first_seen 的格式）"""
    try:
        d = datetime.datetime.strptime('_'.join(os.path.basename(game_id).split('_')[1:3]), '%Y%m%d_%H%M%S')
        return d.strftime('%Y-%m-%d %H:%M')
    except ValueError:
        return None


def _apply_aliases(gd, rows, db_folder, source):
    """「新球種N」已經有正名（Gemini 判讀取的，labels.py）→ 當正名算（不再問、算進「有正名」）"""
    try:
        import labels
        sp = labels.space_for_folder(db_folder) if (db_folder and _is_video(gd, source)) else 'main'
        for r in rows:
            r['space'] = sp or ''
        labels.apply_rows(rows)
    except Exception:
        pass


def _game_rows(rows):
    """拿掉不是比賽的球（沒有記分板的打擊練習、比賽結束後的假球；store.not_game，v2.0.91）：
    12/24 晚 63 球練習的把自我檢查算成 80%、開了兩張假的工作單"""
    try:
        import store
        return [r for r in rows if not store.not_game(r)]
    except Exception:
        return rows


def collect(game_dir, db_folder=None, source=''):
    gd = game_dir
    rows = _game_rows(_read_csv(os.path.join(gd, 'pitches.csv')))
    _apply_aliases(gd, rows, db_folder, source)
    events = sorted((float(r['unix_time']), int(r['idx'])) for r in _read_csv(os.path.join(gd, 'events.csv'))
                    if r.get('type') == 'count' and r.get('unix_time'))
    issues = []
    multi_nos = _multi_games(rows)
    for r in rows:
        idx = int(r['idx'])
        t = _f(r.get('unix_time')) or 0.0
        tm = r.get('time', '')
        res = r.get('result')
        if res in ('STRIKE', 'BALL'):
            name = r.get('pitch') or ''
            if name.startswith('新球種'):
                issues.append(make_issue('new_pitch', idx, tm, name, _f(r.get('name_score')), _card_img(gd, idx), source=source))
            elif not name:
                issues.append(make_issue('no_pitch_name', idx, tm, '', _f(r.get('name_score')), _card_img(gd, idx), source=source))
            sp = _f(r.get('speed') or r.get('speed_raw'))      # 14.3 這種讀紀錄時當作沒讀到（v2.0.83），報告照樣寫讀到什麼
            if sp is None:
                issues.append(make_issue('no_speed', idx, tm, '', None, _card_img(gd, idx), source=source))
            elif not SPEED_MIN <= sp <= SPEED_MAX:
                issues.append(make_issue('odd_speed', idx, tm, str(sp), None, _card_img(gd, idx), source=source))
        if not r.get('pitcher_id'):
            issues.append(make_issue('no_pitcher_card', idx, tm, '', None, _frame_before(gd, events, t), source=source))
        if (r.get('game_no') or '') in multi_nos:
            pp, bp = r.get('pitcher_player') or '', r.get('batter_player') or ''
            if pp.startswith('S') or bp.startswith('S'):
                issues.append(make_issue('wrong_player_id', idx, tm, f'{pp}／{bp}', None, _frame_before(gd, events, t),
                                         source=source))
            elif not r.get('pitcher_slot') or not r.get('batter_slot'):
                issues.append(make_issue('no_team', idx, tm, f'{r.get("pitcher_slot") or "?"}／{r.get("batter_slot") or "?"}',
                                         None, _frame_before(gd, events, t), source=source))
        if not r.get('inning') or r.get('score_away', '') == '' or r.get('score_home', '') == '':
            issues.append(make_issue('no_scoreboard', idx, tm, f'{r.get("inning") or "?"}{r.get("half") or ""}', None,
                                     _frame_before(gd, events, t), source=source))
    for p, q in count_jumps(rows):
        gap = (_f(q.get('unix_time')) or 0.0) - (_f(p.get('unix_time')) or 0.0)
        same = (p['balls'], p['strikes'], p['outs']) == (q['balls'], q['strikes'], q['outs'])
        # 兩球隔不到 4 秒、球數沒變：多半是同一球記了兩次（12/5 p046→p047 2.9 秒）；隔很久：多半中間漏了球
        hint = '可能同一球記了兩次' if gap < DUP_GAP and same else ('可能中間漏了球' if gap > 12.0 else '')
        guess = (f'{p.get("inning")}{p.get("half")} B{p["balls"]}S{p["strikes"]}O{p["outs"]} {p.get("result")} → '
                 f'{q.get("inning")}{q.get("half")} B{q["balls"]}S{q["strikes"]}O{q["outs"]}，隔 {gap:.1f} 秒'
                 + (f'（{hint}）' if hint else ''))
        issues.append(make_issue('count_jump', int(q['idx']), q.get('time', ''), guess, None,
                                 _frame_before(gd, events, _f(q.get('unix_time')) or 0.0),
                                 detail={'after_idx': int(p['idx']), 'gap_s': round(gap, 1), 'hint': hint,
                                         'count_age': [p.get('count_age'), q.get('count_age')]},
                                 source=source))
    if _is_video(gd, source):
        issues += _check_pitches(gd, rows, source)
    issues += _new_in_db(gd, rows, db_folder, source)
    return rows, issues


def _is_video(gd, source):
    if str(source).startswith('video'):
        return True
    try:
        with open(os.path.join(gd, 'meta.json'), encoding='utf-8') as f:
            return bool(json.load(f).get('video'))
    except (OSError, ValueError):
        return False


def _check_pitches(gd, rows, source):
    """影片：同一個球種在這場的分數中位數偏低 → 問一次（附分數最低那張）。每個球種最多一個問題"""
    by = {}
    for r in rows:
        name = r.get('pitch') or ''
        sc = _f(r.get('name_score'))
        if r.get('result') in ('STRIKE', 'BALL') and name and not name.startswith('新球種') and sc is not None:
            by.setdefault(name, []).append((sc, r))
    out = []
    for name, lst in sorted(by.items()):
        scores = sorted(s for s, _ in lst)
        n = len(scores)
        med = scores[n // 2] if n % 2 else (scores[n // 2 - 1] + scores[n // 2]) / 2
        if med >= CHECK_PITCH_MED:
            continue
        low = min(lst, key=lambda x: x[0])[1]
        idx = int(low['idx'])
        out.append(make_issue('check_pitch', idx, low.get('time', ''), name, round(med, 3), _card_img(gd, idx),
                              detail={'pitches': n, 'median': round(med, 3), 'idxs': [int(r['idx']) for _, r in lst]},
                              source=source))
    return out


def _new_in_db(gd, rows, db_folder, source):
    """這場第一次出現的玩家（U）、投手卡（P）：名字圖複製到 issues\\，報告裡問名字"""
    out = []
    if not db_folder or not rows:
        return out
    start = _game_start(gd)
    game_id = os.path.basename(os.path.normpath(gd))
    for sub, col, kind in (('players', ('pitcher_player', 'batter_player'), 'new_player'),
                           ('', ('pitcher_id',), 'new_pitcher_card')):
        folder = os.path.join(db_folder, sub) if sub else db_folder
        try:
            with open(os.path.join(folder, 'pitchers.json'), encoding='utf-8') as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        used = {}
        for r in rows:
            for c in col:
                v = r.get(c) or ''
                if v in meta:
                    used[v] = used.get(v, 0) + 1
        for pid, n in sorted(used.items()):
            m = meta[pid]
            if m.get('name'):
                continue
            games = m.get('games') or []
            first = m.get('first_seen') or ''
            # 開著連打好幾場時，資料庫記的是分開的 bbo_…_1、bbo_…_2（split_games）：都算這次（v2.0.58；以前只認 [game_id]，
            # 連打的場次從來不問新投手卡的名字，Gemini 判讀也就不會幫它們取名字）
            is_new = (all(g == game_id or g.startswith(game_id + '_') for g in games) if games
                      else (start is not None and first >= start))
            if not is_new:
                continue
            img = ''
            src = os.path.join(folder, 'pitchers', f'{pid}_bar.png')
            if os.path.exists(src):
                os.makedirs(os.path.join(gd, 'issues'), exist_ok=True)
                shutil.copy(src, os.path.join(gd, 'issues', f'{pid}_bar.png'))
                img = f'issues/{pid}_bar.png'
            out.append(make_issue(kind, None, '', pid, None, img, detail={'pid': pid, 'pitches': n, 'first_seen': first},
                                  source=source))
    return out


def self_check(rows, issues):
    """自我檢查：每一項「有讀到」的比例（不是對答案）"""
    card = [r for r in rows if r.get('result') in ('STRIKE', 'BALL')]
    nos = _multi_games(rows)
    multi = [r for r in rows if (r.get('game_no') or '') in nos]
    by = {}
    for i in issues:
        by.setdefault(i['type'], 0)
        by[i['type']] += 1
    n_pairs = max(len(rows) - 1, 0)

    def item(name, ok, total):
        return {'name': name, 'ok': ok, 'total': total, 'rate': round(ok / total, 3) if total else None}

    return [
        item('字卡球種（有正名）', sum(1 for r in card if r.get('pitch') and not r['pitch'].startswith('新球種')), len(card)),
        item('字卡球速（合理範圍）', sum(1 for r in card if (_f(r.get('speed')) or 0) and SPEED_MIN <= _f(r['speed']) <= SPEED_MAX), len(card)),
        item('投手卡', sum(1 for r in rows if r.get('pitcher_id')), len(rows)),
        item('2v2 誰投誰打', sum(1 for r in multi if r.get('pitcher_slot') and r.get('batter_slot')
                                 and not str(r.get('pitcher_player', '')).startswith('S')), len(multi)),
        item('記分板（局數、比分）', sum(1 for r in rows if r.get('inning') and r.get('score_away', '') != ''
                                     and r.get('score_home', '') != ''), len(rows)),
        item('球數接得起來', n_pairs - by.get('count_jump', 0), n_pairs),
    ]


def write(game_dir, db_folder=None, source=''):
    """產生 issues.jsonl、issues.json、issues.md；回傳 issues.md 路徑"""
    gd = game_dir
    rows, issues = collect(gd, db_folder, source)
    meta = {}
    try:
        with open(os.path.join(gd, 'meta.json'), encoding='utf-8') as f:
            meta = json.load(f)
    except (OSError, ValueError):
        pass
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import paths
        ver = paths.version()
    except Exception:
        ver = '?'
    game_id = os.path.basename(os.path.normpath(gd))
    checks = self_check(rows, issues)
    by_type = {}
    for i in issues:
        by_type.setdefault(i['type'], []).append(i)
    summary = {
        'game': game_id, 'source': source, 'program_version': ver, 'recorded_version': meta.get('version'),
        'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), 'pitches': len(rows),
        'by_result': {k: sum(1 for r in rows if r.get('result') == k) for k in ('STRIKE', 'BALL', 'CONTACT')},
        'ui_scale': meta.get('ui_fix') or meta.get('ui_scale') or 1,
        'issues': len(issues), 'to_answer': sum(1 for i in issues if i['severity'] != 'info'),
        'by_type': {k: len(v) for k, v in by_type.items()},
        'not_game': len(_read_csv(os.path.join(gd, 'pitches.csv'))) - len(rows),      # 不算的：練習、比賽結束後（v2.0.91）
    }
    with open(os.path.join(gd, 'issues.jsonl'), 'w', encoding='utf-8') as f:
        for i in issues:
            f.write(json.dumps(i, ensure_ascii=False) + '\n')
    with open(os.path.join(gd, 'issues.json'), 'w', encoding='utf-8') as f:
        json.dump({'summary': summary, 'self_check': checks, 'issues': issues}, f, ensure_ascii=False, indent=1)
    md = _markdown(summary, checks, by_type)
    path = os.path.join(gd, 'issues.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(md)
    return path


def _markdown(summary, checks, by_type):
    s = summary
    L = [f'# 問題報告 {s["game"]}', '',
         f'來源：{s["source"] or "?"}｜記錄時版本 {s["recorded_version"] or "?"}｜產生 {s["generated"]}（{s["program_version"]}）'
         f'｜畫面倍率 {s["ui_scale"]}', '',
         f'{s["pitches"]} 球（STRIKE {s["by_result"]["STRIKE"]}、BALL {s["by_result"]["BALL"]}、CONTACT {s["by_result"]["CONTACT"]}）；'
         f'問題 {s["issues"]} 個，要回答 {s["to_answer"]} 個。'
         + (f'另外 {s["not_game"]} 球不是比賽的（沒有記分板：打擊練習、大廳），不算。' if s.get('not_game') else ''), '',
         '## 自我檢查（有沒有讀到，不是對答案）', '', '| 項目 | 讀到 | 比例 |', '|---|---|---|']
    for c in checks:
        if c['total']:
            L.append(f'| {c["name"]} | {c["ok"]}/{c["total"]} | {c["rate"] * 100:.1f}% |')
    L.append('')
    order = ['wrong_player_id', 'count_jump', 'new_pitch', 'check_pitch', 'no_pitch_name', 'no_speed', 'odd_speed', 'no_pitcher_card',
             'no_team', 'no_scoreboard', 'new_player', 'new_pitcher_card']
    if not any(by_type.get(k) for k in order):
        L += ['沒有問題。', '']
        return '\n'.join(L)
    for k in order:
        lst = by_type.get(k)
        if not lst:
            continue
        sev, title, ask, keys = TYPES[k]
        L += [f'## {title}（{len(lst)}）', '', f'問：{ask}（回答欄位：{"、".join(keys)}）', '']
        if k == 'new_pitch':
            # 同一個暫時名字（新球種N）是同一種球：每種列一次＋球數＋例子
            groups = {}
            for i in lst:
                groups.setdefault(i['guess'], []).append(i)
            for g, items in sorted(groups.items(), key=lambda kv: (len(kv[0]), kv[0])):
                ex = items[0]
                L.append(f'- **{g}**：{len(items)} 球（' + '、'.join(f'p{i["idx"]:03d}' for i in items[:8])
                         + (' …' if len(items) > 8 else '') + f'）' + (f' ![]({ex["img"]})' if ex['img'] else ''))
        elif k == 'check_pitch':
            for i in lst:
                d = i['detail']
                L.append(f'- **{i["guess"]}**：{d["pitches"]} 球，分數中位數 {d["median"]}（' + '、'.join(f'p{x:03d}' for x in d['idxs'][:8])
                         + (' …' if len(d['idxs']) > 8 else '') + '）' + (f' ![]({i["img"]})' if i['img'] else ''))
        else:
            for i in lst[:30]:
                where = f'p{i["idx"]:03d} {i["time"]}' if i['idx'] is not None else i['guess']
                extra = f'：{i["guess"]}' if i['guess'] and i['idx'] is not None else ''
                if k in ('new_player', 'new_pitcher_card'):
                    extra = f'：這場 {i["detail"].get("pitches")} 球，第一次 {i["detail"].get("first_seen")}'
                L.append(f'- {where}{extra}' + (f' [圖]({i["img"]})' if i['img'] else ''))
            if len(lst) > 30:
                L.append(f'- …還有 {len(lst) - 30} 個（全部在 issues.json）')
        L.append('')
    return '\n'.join(L)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import paths
    gdir = paths.game_dir(sys.argv[1])
    dbf = sys.argv[2] if len(sys.argv) > 2 else paths.DB
    print(write(gdir, dbf, source='manual'))
