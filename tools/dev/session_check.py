# -*- coding: utf-8 -*-
"""一次比賽紀錄的自我檢查（只讀、只印）：這次記到什麼、新功能有沒有作用（12/11 筆電電腦場測試用）。

    python tools/dev/session_check.py 場次資料夾 [場次資料夾…] [--root 安裝版資料夾]

印：球數和結果、誰投（你／隊友／對手）、是不是電腦場（跟收集器同一個判斷）、TAB 幾次、每張投手卡的球種表（認得幾格）
跟這張卡字卡讀到的球種、你投球的按鍵和集氣條、打擊按鍵、藍圈路線（轉彎）、打出去的球有沒有落點、效能（meta.json）、
雲端 learned 裡球種表樣板（自動補的）有幾個。不改任何檔案；只有球種名字和程式的編號，沒有玩家 ID。
"""
import argparse
import csv
import json
import os
import statistics as st
import sys
from collections import Counter, defaultdict


def _setup(root):
    root = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, os.path.join(root, 'engine'))


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check(g, log=print):
    import paths
    import pitcherdb
    import tabcards
    name = os.path.basename(g.rstrip('\\/'))
    p = os.path.join(g, 'pitches.csv')
    if not os.path.exists(p):
        log(f'{name}：沒有 pitches.csv（沒有記到球）')
        return {}
    with open(p, encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    res = Counter(r.get('result') or '?' for r in rows)
    side = Counter(r.get('pitcher_side') or '不知道' for r in rows)
    log(f'{name}：{len(rows)} 球（' + '、'.join(f'{k} {v}' for k, v in res.most_common()) + '）；投的人：'
        + '、'.join(f'{ {"me": "你", "mate": "隊友", "opp": "對手"}.get(k, k)} {v}' for k, v in side.most_common())
        + f"；模式 {'/'.join(sorted({r.get('mode') or '?' for r in rows}))}")
    try:
        cpus = pitcherdb.cpu_players(paths.DB)
        log(f"  電腦場判斷：{'是（不進資料庫）' if pitcherdb.is_cpu_game(rows, cpus) else '不是'}（資料庫標成電腦的玩家 {len(cpus)} 個）")
    except Exception as e:
        log(f'  電腦場判斷失敗：{e}')
    ev = Counter()
    try:
        with open(os.path.join(g, 'events.csv'), encoding='utf-8-sig') as f:
            ev = Counter(r.get('type') for r in csv.DictReader(f))
    except OSError:
        pass
    log(f"  TAB {ev.get('tab', 0)} 次；讀到 右投／左投 {ev.get('throws', 0)} 次、投手卡等級天氣 {ev.get('pitcher', 0)} 次、"
        f"球種表 {ev.get('menu', 0)} 次、打者卡 {ev.get('batter', 0)} 次")
    try:      # 漏球（v2.0.64）：藍圈沒看到、靠紅色 ⊗ 補開的球；同一個打席球數跳過幾球
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import missed_check
        n_, mb, ms = missed_check.jumps(rows)
        xs = [r for r in rows if r.get('trigger') == 'x']
        xb = sum(1 for r in xs if r.get('result') in ('BALL', 'STRIKE'))
        try:      # v2.0.66：補開了、沒讀到字卡（不是漏掉的球）就不記，次數在 meta.json
            with open(os.path.join(g, 'meta.json'), encoding='utf-8') as f:
                xd = json.load(f).get('x_dropped')
        except (OSError, ValueError):
            xd = None
        log(f"  漏球：靠 ⊗ 補記 {xb} 球" + (f"（另 {len(xs) - xb} 球沒有字卡：2.0.64／2.0.65 的假球，讀的時候不算）" if len(xs) > xb else '')
            + (f"、看到 ⊗ 但沒有字卡不記 {xd} 次" if xd else '')
            + f"；同一個打席球數跳過 壞球 {mb}、好球 {ms}（漏球或記分板讀錯）")
    except Exception as e:
        log(f'  漏球檢查失敗：{e}')
    cards = defaultdict(list)
    for r in rows:
        if r.get('pitcher_id'):
            cards[r['pitcher_id']].append(r)
    for c, rs in sorted(cards.items(), key=lambda x: -len(x[1])):
        menu = Counter(r.get(tabcards.MENU_FIELD) for r in rs if r.get(tabcards.MENU_FIELD))
        thrown = Counter(r.get('pitch') for r in rs if r.get('pitch'))
        who = Counter(r.get('pitcher_side') or '?' for r in rs).most_common(1)[0][0]
        m = tabcards.parse_menu(menu.most_common(1)[0][0]) if menu else []
        known = sum(1 for n, _ in m if n != '?')
        log(f"  卡 {c}（{ {'me': '你', 'mate': '隊友', 'opp': '對手'}.get(who, who)}，{len(rs)} 球，"
            f"{rs[0].get('throws') or '?'}投，體力/控球/天氣 {rs[0].get('pit_sta') or '-'}/{rs[0].get('pit_ctl') or '-'}/{rs[0].get('pit_wx') or '-'}）："
            f"球種表 {'、'.join(f'{n}({g_})' for n, g_ in m) if m else '沒讀到'}"
            + (f'（認得 {known}/{len(m)} 格）' if m else '')
            + '；字卡讀到 ' + ('、'.join(f'{k} {v}' for k, v in thrown.most_common(8)) or '—'))
    me = [r for r in rows if r.get('pitcher_side') == 'me']
    kp = [r for r in me if r.get('key_pitch')]
    ch = [_f(r.get('pit_charge')) for r in me if _f(r.get('pit_charge')) is not None]
    hold = [_f(r.get('key_hold')) for r in kp if _f(r.get('key_hold')) is not None]
    log(f"  你投球 {len(me)} 球：記到按鍵 {len(kp)} 球（" + '、'.join(f'{k.upper()} {v}' for k, v in Counter(r['key_pitch'] for r in kp).most_common())
        + (f'，按住中位數 {st.median(hold):.2f} 秒' if hold else '') + f"）；集氣條 {len(ch)} 球"
        + (f'（中位數 {100 * st.median(ch):.0f}%）' if ch else ''))
    bat = [r for r in rows if r.get('pitcher_side') in ('opp', '')]
    ks = [r for r in bat if r.get('key_swing')]
    kdt = [_f(r.get('key_dt')) for r in ks if _f(r.get('key_dt')) is not None]
    log(f"  你們這隊打擊（對手投）{len(bat)} 球：記到揮棒鍵 {len(ks)} 球（" + '、'.join(f'{k} {v}' for k, v in Counter(r['key_swing'] for r in ks).most_common())
        + (f'；比球到 早晚中位數 {st.median(kdt):+.2f} 秒' if kdt else '') + '）；出手前看到你的框 '
        + f"{sum(1 for r in bat if str(r.get('mybox_col') or '') not in ('', 'None'))} 球")
    bs = [r.get('bases') for r in rows if r.get('bases')]      # v2.0.77：壘包（左上角菱形小地圖）
    log(f"  壘包：讀到 {len(bs)}/{len(rows)} 球" + (f"（壘上有人 {sum(1 for v in bs if v != '0')} 球：" + '、'.join(
        f'{k} {v}' for k, v in Counter(b for b in bs if b != '0').most_common(4)) + '）' if bs else '（2.0.77 以前的場次沒有；add_bases.py 可以補）'))
    mv = [r for r in rows if r.get('mv_bu')]
    con = [r for r in rows if r.get('result') == 'CONTACT']
    try:      # 打出去的球：藍圈有沒有停在本壘（落點可不可靠，v2.0.54 的判斷；舊的場次照存下來的路線算）
        import movement
        if hasattr(movement, 'ring_fields'):
            tr = movement.load_full(g)
            ok = sum(1 for r in con if (r.get('ring_ok') or movement.ring_fields(r, tr.get(int(float(r.get('idx') or 0)))).get('ring_ok')) == '1')
            log(f"  打出去 {len(con)} 球：藍圈停在本壘（落點可靠）{ok} 球（{100 * ok / len(con):.0f}%）" if con else '  沒有打出去的球')
    except Exception as e:
        log(f'  打出去的球判斷失敗：{e}')
    log(f"  藍圈路線（轉彎）{len(mv)}/{len(rows)} 球、出手判斷 {sum(1 for r in rows if r.get('rel_p'))} 球；"
        f"打出去 {len(con)} 球有落點 {sum(1 for r in con if r.get('loc_x'))} 球；揮棒判斷 {sum(1 for r in rows if r.get('swing') in ('0', '1'))} 球")
    try:
        with open(os.path.join(g, 'meta.json'), encoding='utf-8') as f:
            meta = json.load(f)
        log(f"  效能：抓圖 {meta.get('grab_ms_avg')} ms、處理 {meta.get('proc_ms_avg')} ms、每秒 {meta.get('fps_actual')} 次、"
            f"畫面 {meta.get('capture_size')}、版本 {meta.get('version', '?')}")
        if meta.get('perf_ms'):          # v2.0.70：每圈各段幾 ms、收集器用了一個核心的幾 %
            log('  每圈 ms：' + '、'.join(f'{k} {v}' for k, v in meta['perf_ms'].items() if v >= 0.1) + f"；收集器 CPU {meta.get('cpu_pct')}%")
        try:      # v2.0.70：即時效能監看（幀數、網路、每次揮棒順不順）
            with open(os.path.join(g, 'perf.json'), encoding='utf-8') as f2:
                pf = json.load(f2)
            for x in pf.get('lines', ()):
                log(f'  {x}')
            if pf.get('warn'):
                log('  電腦提醒：' + '、'.join(pf['warn']))
        except (OSError, ValueError):
            pass
        if 'self_admin' in meta:
            yn = {True: '是', False: '不是', None: '不知道'}
            ks = meta.get('key_stats')
            log(f"  系統管理員權限：遊戲 {yn[meta.get('game_admin')]}、收集器 {yn[meta.get('self_admin')]}；"
                f"keys.jsonl {meta.get('keys_logged', 0)} 行"
                + (f"；收到的鍵：遊戲鍵 {ks.get('game', 0)}、遊戲鍵但遊戲不在前面 {ks.get('not_fg', 0)}、其他鍵 {ks.get('other', 0)}"
                   if isinstance(ks, dict) else '')
                + (f"；輪詢看到按下 {ks.get('poll', 0)}、勾子沒收到 {ks.get('miss', 0)}、重裝勾子 {ks.get('restart', 0)} 次"
                   + ("、改用輪詢記" if ks.get('mode') == 'poll' else '')
                   if isinstance(ks, dict) and 'poll' in ks else ''))
    except (OSError, ValueError):
        pass
    return {'rows': len(rows), 'cards': len(cards)}


def learned_lines(log=print):
    import paths
    import tabcards
    p = os.path.join(paths.LEARNED, tabcards.NAMES_FILE)
    if not os.path.exists(p):
        log('雲端 learned 裡還沒有自動補的球種表樣板')
        return
    import numpy as np
    with np.load(p) as z:
        ks = list(z.files)
    log(f'雲端 learned 的球種表樣板 {len(ks)} 個：' + '、'.join(k.split('|')[1] + ('（自動）' if '|auto_' in k else '') for k in ks))


def main(argv=None):
    ap = argparse.ArgumentParser(description='一次比賽紀錄的自我檢查（只讀）')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--root')
    a = ap.parse_args(argv)
    _setup(a.root)
    for g in a.games:
        check(g)
    learned_lines()
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
