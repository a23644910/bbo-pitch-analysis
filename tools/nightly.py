# -*- coding: utf-8 -*-
"""自我學習（v2.0.45 每晚排程；v2.0.62 起收集器打完自動在背景跑 --after-game）。

    python tools/nightly.py [--after-game] [--holdout 2] [--dry-run] [--force] [--export-only]

v2.0.62（使用者 12/14：每晚只跑 2 分半，不值得為它讓筆電一直開著）：收集器收尾（engine/aftergame.py）
有真的比賽就在背景開 --after-game：不看「別台 18 小時內跑過」、Gemini 判讀最多 3 場／問 150 次（跟以前收尾開的一樣）、
GitHub issue 隔 DIGEST_EVERY_HOURS 小時以上才整理一次（沒整理的下次一起，7 天內都會整理到）。
同一台同時只跑一個（data\\learn.lock，LOCK_MIN 分鐘沒結束當作上次沒結束乾淨）。不用再設排程；手動跑照舊。

1. 出手判斷重新學：所有有整條藍圈路線（tracks_full.jsonl）的場次——比賽當下 data\\captures\\bbo_*（2.0.43 以後）
   ＋自己的直播 data\\video\\captures\\bbo_*——重新做 kNN 資料。
   有現在用的那份沒學過的場次才重學。考法（v2.0.72）：最近 EXAM_GAMES 個場次輪流拿出來當考題（考的那場兩邊都不學），
   A＝只用現在學過的場次、B＝全部場次（多了新的）；B 的好球帶內外猜對率不比 A 低 0.5 個百分點以上，
   才用全部場次重學、換上去（data\\learned\\release_model.npz，舊的留 release_model.prev.npz，刪掉就回到內建的）。
   沒有新的場次就不重學。每次結果記在 learned\\model_history.json。
   只換學出來的資料，程式本身不改（AGENTS.md：程式不自己改自己的程式碼）。
2. 學習報告：engine\\learn.py 的報告（結果、打到的機率、模擬器、你按鍵的時機、預測考試）寫到資料庫資料夾的 learn_report.md（兩台共用）。

哪一台跑都可以（v2.0.49；使用者 12/11：之後排程要改到筆電）：
- 重學用的場次＝這台的＋雲端 learned\\train\\ 的副本（engine/trainset.py；收集器收尾、讀完直播都會放一份，
  這裡開始前也會把這台的全部放一份）→ 筆電跑也看得到桌機的比賽當下和直播。
- 同一天只跑一台：learned\\nightly_last.json 記哪台、什麼時候跑的；別台 18 小時內跑過就不跑（--force 照跑）。
- 先設 OPENBLAS_NUM_THREADS=1（12/11 桌機記憶體不夠失敗過一次；筆電記憶體更少）。
- --export-only：只把這台的場次放雲端（排程搬到筆電前，在桌機跑一次）。

v2.0.57（P2-3／P2-4）：
0. Gemini 判讀這台還沒判讀的場次（engine/judge.py；有金鑰才做，最多問 JUDGE_MAX_CALLS 次），
   每一場的問題報告＋判讀結果放雲端 learned\\reports（engine/digest.py export）。
3. 最後把還沒整理過的場次（兩台的）整理成 GitHub issue（engine/digest.py；v2.0.79 起一個問題一張工作單，engine/tickets.py；
   不放玩家 ID）；--no-github 只寫草稿 learned\\digest_draft.md。--no-judge 不判讀。

v2.0.86（工作單 #17）：出手判斷重學之後，剛出現 0.1 秒就估落點、好壞球的資料也重做（`retrain_early`，engine/early.py）：
   同一批場次，最近 EXAM_GAMES 場輪流當考題；同一批球不比 rel_p 差、加了新場次也沒有變差，才換上 learned\\early_model.npz。

v2.0.79（使用者 12/22：AI 分工接近自動）：寫報告之前先補以前場次的資料（engine/backfill.py，一次最多 3 分鐘；--no-backfill 不補）。
"""
import os

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')    # 一定要在 import numpy 之前

import argparse  # noqa: E402
import datetime  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import paths  # noqa: E402
import aftergame  # noqa: E402
import movement  # noqa: E402
import early  # noqa: E402
import trainset  # noqa: E402
import build_release_model as brm  # noqa: E402

MIN_GAIN = -0.005      # 加上新場次的猜對率至少不比只用舊的低 0.5 個百分點
EXAM_GAMES = 6         # 最近幾個場次輪流當考題（v2.0.72）
JUDGE_MAX_CALLS = 250  # 每晚 Gemini 判讀最多問幾次（免費額度）
ONE_PER_HOURS = 18     # 別台電腦這麼久之內跑過就不跑（兩台都設了排程也只跑一次；--after-game 不看）
AFTER_JUDGE_GAMES = 3  # --after-game：Gemini 判讀最多幾場
AFTER_JUDGE_CALLS = 150
DIGEST_EVERY_HOURS = 12   # --after-game：GitHub issue 隔這麼久以上才整理一次（一天打好幾次也不會一直留言）
LOCK_MIN = 60


def game_dirs():
    """重學用的場次：這台的＋雲端副本（trainset）"""
    return trainset.dirs()


def _host():
    import store
    return store.computer()


def last_run():
    p = os.path.join(paths.LEARNED, 'nightly_last.json')
    try:
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def ran_elsewhere(now=None):
    """別台電腦 ONE_PER_HOURS 小時內跑過 → 那筆紀錄；不然 None"""
    rec = last_run()
    now = time.time() if now is None else now
    if rec and rec.get('host') != _host() and now - float(rec.get('at') or 0) < ONE_PER_HOURS * 3600:
        return rec
    return None


def mark_run(mode='scheduled', digested=True):
    """learned\\nightly_last.json：哪台、什麼時候、哪一版、怎麼開的（after-game／scheduled）、上次整理 GitHub issue 的時間"""
    p = os.path.join(paths.LEARNED, 'nightly_last.json')
    os.makedirs(paths.LEARNED, exist_ok=True)
    now = time.time()
    prev = last_run()
    dig = now if digested else prev.get('digest_at', prev.get('at') if prev.get('mode', 'scheduled') == 'scheduled' else None)
    tmp = p + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'host': _host(), 'at': now, 'when': datetime.datetime.now().isoformat(timespec='seconds'),
                   'version': paths.version(), 'mode': mode, 'digest_at': dig}, f, ensure_ascii=False)
    os.replace(tmp, p)


def digest_due(now=None):
    """--after-game：上次整理 GitHub issue 已經隔 DIGEST_EVERY_HOURS 小時以上（或從來沒整理過）"""
    rec = last_run()
    at = rec.get('digest_at', rec.get('at') if rec.get('mode', 'scheduled') == 'scheduled' else None)
    now = time.time() if now is None else now
    return not at or now - float(at) >= DIGEST_EVERY_HOURS * 3600


def _lock_path():
    return os.path.join(paths.DATA, 'learn.lock')


def take_lock():
    """同一台同時只跑一個 → True＝拿到了"""
    lp = _lock_path()
    if os.path.exists(lp) and time.time() - os.path.getmtime(lp) < LOCK_MIN * 60:
        return False
    os.makedirs(paths.DATA, exist_ok=True)
    with open(lp, 'w', encoding='utf-8') as f:
        f.write(str(os.getpid()))
    return True


def release_lock():
    try:
        os.remove(_lock_path())
    except OSError:
        pass


def _stamp(g):
    """場次資料夾名字裡的時間（bbo_20261210_220609）→ 排序用"""
    b = os.path.basename(g)
    return b[4:19] if b.startswith('bbo_') else b


def retrain(holdout=EXAM_GAMES, dry=False, log=print):
    """出手判斷重學：有現在用的模型沒學過的場次才學；考過才換上（考法見檔案開頭 1.）"""
    dirs = game_dirs()
    if not dirs:
        log('出手判斷：沒有整條藍圈路線的場次，不重學')
        return None
    cur_path = movement.learned_model_path()
    cur = movement.ReleaseModel(cur_path)
    import numpy as np
    z = np.load(cur_path, allow_pickle=False)
    cur_games = set(str(x) for x in z['games']) if 'games' in z.files else set()
    new = [g for g in dirs if os.path.basename(g) not in cur_games]
    if not new:
        log(f'出手判斷：沒有新的場次（現在用的學過 {len(cur_games)} 個），不重學')
        return {'promoted': False, 'reason': 'no new games'}
    # v2.0.72：以前拿「新的場次」當考題、比「現在用的」vs「不含考題重學的」——新的只有一兩場時兩邊學的一模一樣，一定過
    # （12/15～12/18 好幾次 75.5% → 75.5%）。現在：最近 holdout 個場次（新的、舊的都有）輪流拿出來當考題，
    # 兩邊都不學考的那場：A＝只用現在學過的場次、B＝全部場次（多了新的）→ 加了新場次沒有變差才換上。
    exam = sorted(dirs, key=_stamp)[-max(1, holdout):]
    groups = {g: (os.path.basename(g),) + brm.load_game(g) for g in dirs}
    known = [g for g in dirs if os.path.basename(g) in cur_games]
    tmp = os.path.join(paths.LEARNED, 'release_model.candidate.npz')
    os.makedirs(paths.LEARNED, exist_ok=True)
    tot = {'A': [0, 0, 0, 0], 'B': [0, 0, 0, 0]}

    def _score(train, f):
        if not train:
            return None
        brm.build([groups[g] for g in train], tmp)
        return brm.evaluate_counts(movement.ReleaseModel(tmp), [groups[f]])

    for f in exam:
        a_tr = [g for g in known if g != f]
        b_tr = [g for g in dirs if g != f]
        sb = _score(b_tr, f)
        if sb is None:
            continue
        if a_tr == b_tr:
            sa = sb
        elif a_tr:
            sa = _score(a_tr, f)
        elif os.path.basename(f) not in cur_games:
            sa = brm.evaluate_counts(cur, [groups[f]])     # 現在用的學過的場次這台都沒有（例如內建的）：直接考它
        else:
            continue
        for k, sc in (('A', sa), ('B', sb)):
            tot[k] = [x + y for x, y in zip(tot[k], sc)]
    n_a, ok_a, su_a, so_a = tot['A']
    n_b, ok_b, su_b, so_b = tot['B']
    acc_cur, acc_new = (ok_a / n_a if n_a else 0.0), (ok_b / n_b if n_b else 0.0)
    sure_cur, sure_new = (so_a / su_a if su_a else 0.0), (so_b / su_b if su_b else 0.0)
    promote = n_b > 0 and n_a == n_b and acc_new - acc_cur >= MIN_GAIN and not dry
    rec = {'date': datetime.datetime.now().isoformat(timespec='seconds'), 'games': len(dirs), 'method': 'folds',
           'new': [os.path.basename(g) for g in new], 'test': [os.path.basename(g) for g in exam],
           'n_test': n_b, 'acc_current': round(acc_cur, 4), 'acc_new': round(acc_new, 4),
           'sure_current': round(sure_cur, 4), 'sure_new': round(sure_new, 4), 'promoted': bool(promote)}
    log(f"出手判斷：加上新的 {len(new)} 場有沒有比較準——最近 {len(exam)} 場輪流當考題（考的那場兩邊都不學，{n_b} 球）："
        f"只用現在學過的 {100 * acc_cur:.1f}% → 加上新的 {100 * acc_new:.1f}%"
        f"（很有把握說壞球的準度 {100 * sure_cur:.0f}% → {100 * sure_new:.0f}%）"
        f"→ {'換上（用全部 ' + str(len(dirs)) + ' 個場次重學）' if promote else '不換'}")
    if promote:
        dst = os.path.join(paths.LEARNED, 'release_model.npz')
        if os.path.exists(dst):
            shutil.copy2(dst, os.path.join(paths.LEARNED, 'release_model.prev.npz'))
        brm.build([groups[g] for g in dirs], tmp)
        os.replace(tmp, dst)
    elif os.path.exists(tmp):
        os.remove(tmp)
    hp = os.path.join(paths.LEARNED, 'model_history.json')
    try:
        hist = json.load(open(hp, encoding='utf-8')) if os.path.exists(hp) else []
    except ValueError:
        hist = []
    hist.append(rec)
    if not dry:
        with open(hp, 'w', encoding='utf-8') as f:
            json.dump(hist, f, ensure_ascii=False, indent=1)
    return rec


def retrain_early(holdout=EXAM_GAMES, dry=False, log=print):
    """剛出現就估落點、好壞球（engine/early.py）：有沒學過的場次才重做；考過才換上 → 報告的一行（沒重做 ''）"""
    dirs = sorted(game_dirs(), key=_stamp)
    dst = early.model_path()
    try:
        cur = early.Model(dst) if os.path.exists(dst) else None
    except Exception:          # 壞掉的檔：重做
        cur = None
    known, old = (set(cur.games), set(cur.skipped)) if cur else (set(), set())
    new = [n for n in (os.path.basename(g) for g in dirs) if n not in known and n not in old]
    if not new:
        log('剛出現就估落點：沒有新的場次，不重做')
        return ''
    os.makedirs(paths.LEARNED, exist_ok=True)
    tmp = os.path.join(paths.LEARNED, 'early_model.candidate.npz')
    groups, skipped = early.recent(dirs, brm.load_game)          # 只拿最近的球學：場次再多時間也不會變長
    test = [g for g, _, _ in groups][-max(1, holdout):]
    try:
        res = early.build(groups, tmp, test, known or None, skipped=skipped, limit_sec=early.LIMIT_SEC)
    except TimeoutError as e:
        line = f'剛出現就估落點、好壞球：{e}，這次不學（舊的照用）'
        log(line)
        return line
    ok = bool(res) and not dry
    ab = [x for x in res.values() if 'old' in x]
    if ab and sum(x['new'] - x['old'] for x in ab) / sum(x['n'] for x in ab) < MIN_GAIN:
        ok = False                          # 加了新場次變差（看 0.1、0.2 秒合起來）
    last = res.get(max(res)) if res else None
    if last and last['n_rel'] and (last['new_rel'] - last['rel']) / last['n_rel'] < MIN_GAIN:
        ok = False                          # 同一批球、一樣看 0.2 秒，比現在的 rel_p 差
    if ok:
        if os.path.exists(dst):
            shutil.copy2(dst, os.path.join(paths.LEARNED, 'early_model.prev.npz'))
        os.replace(tmp, dst)
    elif os.path.exists(tmp):
        os.remove(tmp)
    line = (f"剛出現就估落點、好壞球：{len(groups)} 個場次（新的 {len(new)}{f'、太舊不用的 {len(skipped)}' if skipped else ''}），考最近 {len(test)} 場——"
            f"{early.result_line(res) or '球不夠，沒考'}（{'換上' if ok else '沒換'}）")
    log(line)
    if not dry:
        hp = os.path.join(paths.LEARNED, 'early_history.json')
        try:
            with open(hp, encoding='utf-8') as f:
                hist = json.load(f)
        except (OSError, ValueError):
            hist = []
        hist.append({'date': datetime.datetime.now().isoformat(timespec='seconds'), 'games': len(groups), 'skipped': len(skipped), 'new': new, 'test': test,
                     'result': {str(k): v for k, v in res.items()}, 'promoted': ok})
        with open(hp + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(hist, f, ensure_ascii=False, indent=1)
        os.replace(hp + '.tmp', hp)
    return line


def judge_step(a, log=print):
    """Gemini 判讀這台還沒判讀的場次＋每一場的報告放雲端 → ([報告裡的幾行], {digest 另外加的})"""
    import digest
    import gemini
    import judge
    out, extra = [], {}
    if a.no_judge or a.dry_run:
        out.append('Gemini 判讀：這次不跑')
    else:
        after = getattr(a, 'after_game', False)
        client = gemini.Client(max_calls=AFTER_JUDGE_CALLS if after else JUDGE_MAX_CALLS)
        if not client.ok:
            out.append(f'Gemini 判讀：{client.why}')
            extra['judge-error'] = [f'{_host()}：{client.why}，這台的場次沒判讀']
        else:
            try:
                n, res = judge.run_pending(max_games=AFTER_JUDGE_GAMES if after else None, client=client, log=log)
                ap = {k: sum((r.get('applied') or {}).get(k, 0) for r in res) for k in ('alias', 'card', 'player')}
                a.judge_applied = ap
                out.append(f'Gemini 判讀：{n} 場、問了 {client.calls} 次；新球種自動取正名 {ap["alias"]} 種、'
                           f'投手卡取名字 {ap["card"]} 張、玩家 {ap["player"]} 位' + (f'（停：{client.dead}）' if client.dead else ''))
            except Exception as e:
                out.append(f'Gemini 判讀失敗：{e}')
    if not a.dry_run:
        try:
            digest.export_all(log)
        except Exception as e:
            out.append(f'問題報告放雲端失敗：{e}')
    return out, extra


def backfill_step(a, log=print):
    """以前的場次補資料（engine/backfill.py：只跑白名單裡的）→ ([報告裡的幾行], [補不了的，開工作單用])"""
    if a.dry_run or a.no_backfill or os.environ.get('BBO_NO_BACKFILL'):
        return [], []
    try:
        import backfill
        r = backfill.run(log=log, status=lambda step: aftergame.write_status('running', step))
        return r['lines'], r['failed']
    except Exception as e:           # 補資料壞掉不影響學習
        return [f'補以前場次的資料失敗：{type(e).__name__}: {e}'], []


def main(argv=None):
    ap = argparse.ArgumentParser(description='自我學習：出手判斷重新學（考過比較準才換）＋學習報告＋整理成 GitHub issue')
    ap.add_argument('--after-game', action='store_true', help='收集器打完自動開的（不看別台跑過沒；GitHub issue 隔 12 小時以上才整理）')
    ap.add_argument('--holdout', type=int, default=EXAM_GAMES, help=f'最近幾個場次輪流當考題（預設 {EXAM_GAMES}）')
    ap.add_argument('--dry-run', action='store_true', help='只考試、不換、不寫報告')
    ap.add_argument('--force', action='store_true', help=f'別台電腦 {ONE_PER_HOURS} 小時內跑過也照跑')
    ap.add_argument('--export-only', action='store_true', help='只把這台的場次放到雲端 learned\\train（給別台重學用）')
    ap.add_argument('--no-judge', action='store_true', help='不跑 Gemini 判讀')
    ap.add_argument('--no-backfill', action='store_true', help='不補以前場次的資料（engine/backfill.py）')
    ap.add_argument('--no-github', action='store_true', help='不發 GitHub issue（只寫草稿 learned\\digest_draft.md）')
    a = ap.parse_args(argv)
    if a.export_only:
        trainset.export_all()
        return 0
    other = None if (a.force or a.dry_run or a.after_game) else ran_elsewhere()
    if other:
        print(f"[每晚] {other.get('host')} 在 {other.get('when')} 已經跑過（{ONE_PER_HOURS} 小時內），這台不跑；要照跑加 --force")
        return 0
    if not take_lock():
        print('[學習] 這台另一個學習還在跑，這次不跑')
        aftergame.write_status('skipped', '另一個學習還在跑')
        return 0
    try:
        return _run(a)
    except BaseException as e:      # v2.0.72：收集器、手機看得到「沒學完」
        aftergame.write_status('failed', f'{type(e).__name__}: {e}'[:120])
        raise
    finally:
        release_lock()


def _run(a):
    # 先把會用到的都 import（背景跑的時候手機按更新換掉程式檔，也不會跑到一半混到新版）
    import store
    import learn
    import cardfamily
    import digest
    import tickets  # noqa: F401
    import backfill  # noqa: F401
    mode = 'after-game' if a.after_game else 'scheduled'
    if a.after_game:
        print(f"[學習] 打完自動跑（{_host()}，{paths.version()}）")
    aftergame.write_status('running', '把這場放雲端（重學用）')
    if not a.dry_run:
        trainset.export_all()
    aftergame.write_status('running', 'Gemini 判讀（新球種、投手卡、玩家名字）')
    judge_lines, extra = judge_step(a)
    aftergame.write_status('running', '球種表取正名、場次放雲端')
    try:      # v2.0.64（P1-7）：最近幾場判讀完再放一次雲端小包（判讀的 judge.json 也放進去；沒變不放）
        import glob as _glob
        import cloudpack
        for g in sorted(_glob.glob(os.path.join(paths.CAPTURES, 'bbo_*')))[-3:]:
            if os.path.isdir(g):
                cloudpack.pack(g, log=lambda *x: None)
    except Exception as e:
        judge_lines.append(f'場次小包放雲端失敗：{e}')
    try:      # v2.0.64：用 TAB 球種表幫「新球種N」取正名（Gemini 取過的不改，不一樣的列出來）
        import menunames
        _, mlines = menunames.run(apply=not a.dry_run)
        judge_lines += mlines
    except Exception as e:
        judge_lines.append(f'球種表取正名失敗：{e}')
    aftergame.write_status('running', '出手判斷重學')
    rec = retrain(a.holdout, a.dry_run)
    line = ''
    if rec and rec.get('n_test'):
        line = (f"出手判斷重學：加上新的 {len(rec.get('new') or [])} 場，考最近 {len(rec['test'])} 場 {rec['n_test']} 球："
                f"只用以前的 {100 * rec['acc_current']:.1f}% → 加上新的 {100 * rec['acc_new']:.1f}%"
                f"（{'換上' if rec['promoted'] else '沒換'}）")
    aftergame.write_status('running', '剛出現就估落點重學')
    try:
        early_line = retrain_early(a.holdout, a.dry_run)
    except Exception as e:            # 壞掉不影響其他的學習
        early_line = f'剛出現就估落點沒重做成：{type(e).__name__}: {e}'
        print(early_line)
    bf_lines, bf_failed = backfill_step(a)      # v2.0.79：在寫報告之前補，這次的報告就用得到
    judge_lines += bf_lines
    aftergame.write_status('running', '學習報告')
    try:   # v2.0.64：同一張卡的不同編號重算一次（新的卡、新讀到的球種表）
        mp = store.update_card_merge(paths.DB)
        judge_lines.append(f'同一張卡被記成好幾個編號：合併 {len(mp)} 個編號（card_merge.json）')
    except Exception as e:
        judge_lines.append(f'同一張卡的編號沒合成：{e}')
    rows = store.load()
    lines = learn.report(rows, cardfamily.load(paths.DB), line)
    if early_line:
        lines += ['', '## 剛出現就估落點、好壞球（只記錄）', '', '- ' + early_line]
    do_digest = not a.after_game or a.force or digest_due()
    if do_digest:
        aftergame.write_status('running', '整理成 GitHub issue')
        try:
            _, dlines = digest.run(dry=a.dry_run or a.no_github, host=_host(), extra=extra, backfill_failed=bf_failed)
        except Exception as e:
            dlines = [f'整理成 GitHub issue 失敗：{e}']
    else:
        dlines = [f'整理成 GitHub issue：上次整理還不到 {DIGEST_EVERY_HOURS} 小時，這次的問題下次一起整理']
    lines += [''] + ['## Gemini 判讀、整理成 GitHub issue', ''] + [f'- {x}' for x in judge_lines + dlines]
    text = '\n'.join(lines) + '\n'
    print(text)
    if not a.dry_run:
        out = os.path.join(paths.DB, 'learn_report.md')
        os.makedirs(paths.DB, exist_ok=True)
        tmp = out + '.tmp'
        how = '打完自動跑' if a.after_game else '排程／手動'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(f"（{datetime.datetime.now():%Y-%m-%d %H:%M} tools/nightly.py，{how}，{_host()}，{paths.version()}）\n\n" + text)
        os.replace(tmp, out)
        print(f'[學習] 報告寫到 {out}')
        mark_run(mode, digested=do_digest and not a.no_github)
    aftergame.write_status('done', summary=_summary(a, rec))
    return 0


def _summary(a, rec):
    """學完那一行（黑色視窗、手機）：Gemini 取了幾個名字、出手判斷換了沒"""
    out = []
    ap = getattr(a, 'judge_applied', None)
    if ap and any(ap.values()):
        out.append('Gemini 取名字：' + '、'.join(f'{t} {ap[k]}' for k, t in (('alias', '球種'), ('card', '投手卡'), ('player', '玩家'))
                                              if ap.get(k)))
    if rec and rec.get('n_test'):
        out.append('出手判斷' + ('換上新的' if rec.get('promoted') else '沒換'))
    return '；'.join(out)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
