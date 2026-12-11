# -*- coding: utf-8 -*-
"""每晚自我學習（v2.0.45，給 Antigravity 排程；不要跟打球同時跑）。

    python tools/nightly.py [--holdout 2] [--dry-run]

1. 出手判斷重新學：所有有整條藍圈路線（tracks_full.jsonl）的場次——比賽當下 data\\captures\\bbo_*（2.0.43 以後）
   ＋自己的直播 data\\video\\captures\\bbo_*——重新做 kNN 資料。
   先拿「最新、現在用的那份沒學過的」幾個場次當考題：新的（不含考題學的）比現在用的準（好球帶內外猜對率不低於 0.5 個百分點以上），
   才用全部場次重學、換上去（data\\learned\\release_model.npz，舊的留 release_model.prev.npz，刪掉就回到內建的）。
   沒有新的場次就不重學。每次結果記在 learned\\model_history.json。
   只換學出來的資料，程式本身不改（AGENTS.md：程式不自己改自己的程式碼）。
2. 學習報告：engine\\learn.py 的報告（結果、打到的機率、模擬器、你按鍵的時機、預測考試）寫到資料庫資料夾的 learn_report.md（兩台共用）。
"""
import argparse
import datetime
import glob
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dev'))
import paths  # noqa: E402
import movement  # noqa: E402
import build_release_model as brm  # noqa: E402

MIN_GAIN = -0.005      # 新的猜對率至少不比現在的低 0.5 個百分點


def game_dirs():
    out = []
    for base in (paths.CAPTURES, os.path.join(paths.DATA, 'video', 'captures')):
        for g in sorted(glob.glob(os.path.join(base, 'bbo_*'))):
            if g.endswith('_2.0.18') or not os.path.isdir(g):
                continue
            if os.path.exists(os.path.join(g, 'tracks_full.jsonl')) and os.path.exists(os.path.join(g, 'pitches.csv')):
                out.append(g)
    return out


def _stamp(g):
    """場次資料夾名字裡的時間（bbo_20261210_220609）→ 排序用"""
    b = os.path.basename(g)
    return b[4:19] if b.startswith('bbo_') else b


def retrain(holdout=2, dry=False, log=print):
    dirs = game_dirs()
    if not dirs:
        log('出手判斷：沒有整條藍圈路線的場次，不重學')
        return None
    cur_path = movement.learned_model_path()
    cur = movement.ReleaseModel(cur_path)
    import numpy as np
    z = np.load(cur_path, allow_pickle=False)
    cur_games = set(str(x) for x in z['games']) if 'games' in z.files else set()
    names = [os.path.basename(g) for g in dirs]
    new = [g for g in dirs if os.path.basename(g) not in cur_games]
    if not new:
        log(f'出手判斷：沒有新的場次（現在用的學過 {len(cur_games)} 個），不重學')
        return {'promoted': False, 'reason': 'no new games'}
    test = sorted(new, key=_stamp)[-holdout:]
    train = [g for g in dirs if g not in test]
    groups = {g: (os.path.basename(g),) + brm.load_game(g) for g in dirs}
    n_cur, acc_cur, sure_cur = brm.evaluate(cur, [groups[g] for g in test])
    tmp = os.path.join(paths.LEARNED, 'release_model.candidate.npz')
    os.makedirs(paths.LEARNED, exist_ok=True)
    brm.build([groups[g] for g in train], tmp)
    cand = movement.ReleaseModel(tmp)
    n_new, acc_new, sure_new = brm.evaluate(cand, [groups[g] for g in test])
    promote = n_new > 0 and acc_new - acc_cur >= MIN_GAIN and not dry
    rec = {'date': datetime.datetime.now().isoformat(timespec='seconds'), 'games': len(dirs), 'test': [os.path.basename(g) for g in test],
           'n_test': n_new, 'acc_current': round(acc_cur, 4), 'acc_new': round(acc_new, 4),
           'sure_current': round(sure_cur, 4), 'sure_new': round(sure_new, 4), 'promoted': bool(promote)}
    log(f"出手判斷：考 {', '.join(rec['test'])}（{n_new} 球）：現在用的 {100 * acc_cur:.1f}%、重學的 {100 * acc_new:.1f}%"
        f"（很有把握說壞球的準度 {100 * sure_cur:.0f}% → {100 * sure_new:.0f}%）→ {'換上（用全部 ' + str(len(dirs)) + ' 個場次重學）' if promote else '不換'}")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description='每晚自我學習：出手判斷重新學（考過比較準才換）＋學習報告')
    ap.add_argument('--holdout', type=int, default=2, help='拿最新的幾個場次當考題（預設 2）')
    ap.add_argument('--dry-run', action='store_true', help='只考試、不換、不寫報告')
    a = ap.parse_args(argv)
    rec = retrain(a.holdout, a.dry_run)
    line = ''
    if rec and rec.get('n_test'):
        line = (f"出手判斷每晚重學：考 {rec['n_test']} 球，現在用的 {100 * rec['acc_current']:.1f}% → 重學的 {100 * rec['acc_new']:.1f}%"
                f"（{'換上' if rec['promoted'] else '沒換'}）")
    import store
    import learn
    import cardfamily
    rows = store.load()
    lines = learn.report(rows, cardfamily.load(paths.DB), line)
    text = '\n'.join(lines) + '\n'
    print(text)
    if not a.dry_run:
        out = os.path.join(paths.DB, 'learn_report.md')
        tmp = out + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(f"（{datetime.datetime.now():%Y-%m-%d %H:%M} tools/nightly.py）\n\n" + text)
        os.replace(tmp, out)
        print(f'[每晚] 報告寫到 {out}')
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
