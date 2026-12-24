# -*- coding: utf-8 -*-
"""準確度基準：拿 tests/baseline 的截圖＋人工標的正確答案，算各項辨識的準確率。

用法：
  python tools/dev/accuracy.py            印各項準確率
  python tools/dev/accuracy.py -v         另外列出每一個讀錯的
  python tools/dev/accuracy.py --check    跟 tests/baseline/expected.json 比，有任何一項退步就失敗（GitHub Actions 用）
  python tools/dev/accuracy.py --update   把這次的結果存成新的 expected.json（確定是進步、或加了新的測試圖才用）
  python tools/dev/accuracy.py --private 資料夾 [--scale 1.75] [--check | --update]
      誰投誰打、玩家編號（答案有其他玩家的遊戲 ID，不放 GitHub，在使用者雲端硬碟 BBO投球分析\\測試資料\\）。
      資料夾裡要有 captures\\<場次>\\（count\\*_full.jpg、events.csv、pitches.csv）、who_labels.csv、who_players.csv；
      基準存在資料夾裡的 expected_private.json。--scale 1.75：把畫面放大 1.75 倍模擬桌機視窗模式即時讀的情況。

不讀使用者的資料：執行時把 BBO_DATA 指到空的暫存資料夾（不會用到 data\\learned 的球種樣板、不會寫資料庫）。
測試圖和答案怎麼來的見 tests/baseline/README.md。
"""
import csv
import json
import os
import sys
import tempfile

os.environ['BBO_DATA'] = tempfile.mkdtemp(prefix='bbo_accuracy_')   # 一定要在 import engine 之前

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import cardreader as CR  # noqa: E402
import sbreader as SB  # noqa: E402

BASE = os.path.join(ROOT, 'tests', 'baseline')
VERBOSE = '-v' in sys.argv
EXPECTED = os.path.join(BASE, 'expected.json')

# 欄位：(代號, 顯示名稱)
FIELDS = [
    ('card_result', '字卡 STRIKE/BALL'),
    ('card_pitch', '字卡 球種'),
    ('card_speed', '字卡 球速（從存下來的字卡重讀）'),
    ('sb_visible', '記分板 有沒有'),
    ('sb_inning', '記分板 局數'),
    ('sb_half', '記分板 上/下'),
    ('sb_balls', '記分板 B'),
    ('sb_strikes', '記分板 S'),
    ('sb_outs', '記分板 O'),
    ('sb_score_away', '記分板 客隊分'),
    ('sb_score_home', '記分板 主隊分'),
    ('sb_wind_speed', '記分板 風速'),
    ('vcard_pitch', '影片字卡 球種'),
    ('vcard_pitch_nowrong', '影片字卡 球種沒有認錯'),
    ('vcard_speed', '影片字卡 球速'),
    ('vcard_speed_nowrong', '影片字卡 球速沒有讀錯'),
    ('card_reread', '字卡 球速（收尾換讀法）'),
    ('card_reread_nowrong', '字卡 球速（收尾換讀法）沒有讀錯'),
    ('lcard_result', '筆電字卡 STRIKE/BALL'),
    ('lcard_pitch', '筆電字卡 球種（有內建樣板的）'),
    ('lcard_pitch_nowrong', '筆電字卡 球種沒有認錯'),
    ('lcard_speed', '筆電字卡 球速'),
    ('lcard_speed_nowrong', '筆電字卡 球速沒有讀錯'),
    ('lcard_reread', '筆電字卡 球速（收尾換讀法）'),
    ('lcard_reread_nowrong', '筆電字卡 球速（收尾換讀法）沒有讀錯'),
    ('lsb_visible', '筆電記分板 有沒有'),
    ('lsb_inning', '筆電記分板 局數'),
    ('lsb_half', '筆電記分板 上/下'),
    ('lsb_balls', '筆電記分板 B'),
    ('lsb_strikes', '筆電記分板 S'),
    ('lsb_outs', '筆電記分板 O'),
    ('lsb_score_away', '筆電記分板 客隊分（jpg）'),
    ('lsb_score_home', '筆電記分板 主隊分（jpg）'),
    ('lsb_wind_speed', '筆電記分板 風速'),
    ('who_pitch_slot', '誰投（位置）'),
    ('who_bat_slot', '誰打（位置）'),
    ('who_pitch_player', '投手是誰（一人一個編號）'),
    ('who_bat_player', '打者是誰（一人一個編號）'),
]


def imread(p):
    return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_COLOR)


def eval_cards(stats, errors):
    """存下來的字卡圖（pitches\\pXXXX_card.png）。裁切位置跟 engine/reprocess.py 的「字卡重讀」一樣"""
    with open(os.path.join(BASE, 'cards.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        card = imread(os.path.join(BASE, 'cards', r['file']))
        h = CR.find_header(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY))
        got_res = got_name = got_speed = None
        if h:
            got_res, _, x, y, w = h
            cx = x + w // 2
            got_name, _ = CR.read_name(card[y + 34:y + 56, max(0, cx - 62):cx + 62], soft=r['soft'] == '1')
            got_speed = CR.read_speed(card[y + 55:y + 78, max(0, cx - 62):cx + 62])
        tag = r['file']
        add(stats, errors, 'card_result', tag, r['result'], got_res)
        add(stats, errors, 'card_pitch', tag, r['pitch'], got_name)
        ok_speed = got_speed is not None and abs(got_speed - float(r['speed'])) < 0.05
        add(stats, errors, 'card_speed', tag, r['speed'], got_speed, ok_speed)
        _reread(stats, errors, tag, card, r['speed'])
    # 桌機放大的畫面、比賽當下真的沒讀到球速的字卡（12/14～12/22，v2.0.83）
    with open(os.path.join(BASE, 'cards_blur.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            _reread(stats, errors, r['file'], imread(os.path.join(BASE, 'cards_blur', r['file'])), r['speed'])


def _reread(stats, errors, tag, card, want, field='card_reread'):
    v = CR.reread_speed(card, (0, 0, card.shape[1], card.shape[0]), 1.0)
    ok = v is not None and abs(v - float(want)) < 0.05
    add(stats, errors, field, tag, want, v, ok)
    add(stats, errors, field + '_nowrong', tag, want, v, ok or v is None)


def eval_laptop(stats, errors):
    """筆電 1360×768 的清楚畫面（12/15～12/20 四場；雲端小包）。這條路（不放大、不模糊）以前沒有基準：改壞了抓不到。
    字卡：比賽當下存的原圖（png），跟即時讀法一樣讀（不用 soft、不暫時命名）。
      known=1＝內建樣板有這個球種；其他的是在使用者電腦上才學到的，這裡讀不到（None）是對的，但不能認成別的球種。
    記分板：從整張畫面（jpg）裁下來 → 比分的黃字被 jpg 抹開，照讀影片的方式讀（lossy）；其他欄位跟即時讀法同一段程式。"""
    base = os.path.join(BASE, 'laptop')
    with open(os.path.join(base, 'cards.csv'), encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        card = imread(os.path.join(base, 'cards', r['file']))
        h = CR.find_header(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY))
        res = name = sp = None
        if h:
            res, _, x, y, w = h
            cx = x + w // 2
            name, _ = CR.read_name(card[y + 34:y + 56, max(0, cx - 62):cx + 62], allow_new=False)
            sp = CR.read_speed(card[y + 55:y + 78, max(0, cx - 62):cx + 62])
        tag = 'laptop/' + r['file']
        add(stats, errors, 'lcard_result', tag, r['result'], res)
        if r['known'] == '1':
            add(stats, errors, 'lcard_pitch', tag, r['pitch'], name)
        add(stats, errors, 'lcard_pitch_nowrong', tag, r['pitch'], name, name is None or name == r['pitch'])
        ok = sp is not None and abs(sp - float(r['speed'])) < 0.05
        add(stats, errors, 'lcard_speed', tag, r['speed'], sp, ok)
        add(stats, errors, 'lcard_speed_nowrong', tag, r['speed'], sp, ok or sp is None)
        _reread(stats, errors, tag, card, r['speed'], 'lcard_reread')
    with open(os.path.join(base, 'scoreboards.csv'), encoding='utf-8') as f:
        labs = list(csv.DictReader(f))
    game = None
    for r in labs:                                   # 照時間排好的：局數用上下半交替推算，要依序讀
        if r['game'] != game:
            game = r['game']
            SB._cinn.update(inn=None, half=None, cand=None, cnt=0, t=0.0, runs=None)
            SB._compact = None
        fn = f"c{int(r['idx']):04d}.png"
        out = SB.read_scoreboard(imread(os.path.join(base, 'scoreboards', game, fn)), lossy=True)
        tag = f'laptop/{game}/{fn}'
        vis = r['visible'] == '1'
        add(stats, errors, 'lsb_visible', tag, vis, bool(out.get('visible')))
        if vis:
            for k in ('inning', 'half', 'balls', 'strikes', 'outs', 'score_away', 'score_home', 'wind_speed'):
                add(stats, errors, 'lsb_' + k, tag, r[k], out.get(k), str(out.get(k)) == r[k])


def eval_video_cards(stats, errors):
    """直播影片的字卡（讀影片時存下來的那格，壓縮過、糊）：跟讀影片一樣用 lossy 讀、不暫時命名。
    「沒有認錯」＝沒讀到也算過（認錯比沒讀到糟：沒讀到會進問題報告，認錯會默默算進對手檔案）。
    注意：影片專用樣板就是用這些字卡做的（tools/dev/build_video_templates.py），成績偏高——拿來擋退步，不是真正的準確率"""
    path = os.path.join(BASE, 'video_cards.csv')
    if not os.path.exists(path):
        return
    with open(path, encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        card = imread(os.path.join(BASE, 'video_cards', r['file']))
        pad = cv2.copyMakeBorder(card, 30, 30, 30, 30, cv2.BORDER_REPLICATE)   # 讀的時候是整個好球帶區域，字卡四周有畫面
        c = CR.read_card(pad, ui_scale=1.0, lossy=True, allow_new=False)
        name = c['pitch'] if c else None
        tag = r['file']
        add(stats, errors, 'vcard_pitch', tag, r['pitch'], name)
        add(stats, errors, 'vcard_pitch_nowrong', tag, r['pitch'], name, name is None or name == r['pitch'])
        if r['speed']:
            sp = c['speed'] if c else None
            ok = sp is not None and abs(sp - float(r['speed'])) < 0.05
            add(stats, errors, 'vcard_speed', tag, r['speed'], sp, ok)
            add(stats, errors, 'vcard_speed_nowrong', tag, r['speed'], sp, ok or sp is None or not 100 <= sp <= 185)


def eval_scoreboards(stats, errors):
    """記分板：小記分板的局數要「依序」看（用上下半交替推算），所以每場從頭照順序讀，再對有標答案的那幾張。
    資料夾裡只放「有記分板」的畫面＋有標答案的畫面：沒有記分板的畫面不會改變推算的狀態，拿掉結果一樣。"""
    with open(os.path.join(BASE, 'scoreboards.csv'), encoding='utf-8') as f:
        labels = {(r['game'], int(r['idx'])): r for r in csv.DictReader(f)}
    root = os.path.join(BASE, 'scoreboards')
    for game in sorted(os.listdir(root)):
        # 每場重新開始（跟 reprocess 一場一場跑一樣）
        SB._cinn.update(inn=None, half=None, cand=None, cnt=0, t=0.0, runs=None)
        SB._compact = None
        for fn in sorted(os.listdir(os.path.join(root, game))):
            idx = int(fn[1:5])
            out = SB.read_scoreboard(imread(os.path.join(root, game, fn)))
            lab = labels.get((game, idx))
            if lab is None:
                continue
            tag = f'{game}/{fn}'
            vis = lab['visible'] == '1'
            add(stats, errors, 'sb_visible', tag, vis, bool(out.get('visible')))
            if not vis:
                continue
            for k in ('inning', 'half', 'balls', 'strikes', 'outs', 'score_away', 'score_home', 'wind_speed'):
                got = out.get(k)
                add(stats, errors, 'sb_' + k, tag, lab[k], got, str(got) == lab[k])


def eval_who(private, scale, stats, errors):
    """2v2 誰投誰打：每場照順序讀每張燈號畫面的左右面板（跟 reprocess 一樣），兩場共用一個全新的玩家資料庫
    （同一個人兩場要是同一個編號）。每一球取投球前 12 秒內最後一張有面板的畫面：
      who_pitch_slot／who_bat_slot：讀到的位置（1P…）對不對
      who_pitch_player／who_bat_player：用答案的位置去拿當時的玩家編號；每個人只能有一個編號（取他最常出現的那個），其他都算錯
      who_players_created：資料庫最後有幾個玩家（越接近真正的人數越好；這項越少越好，--check 不能變多）"""
    import bisect
    import shutil
    from pitcherdb import PitcherDB
    from teams import TeamTracker, batting_row, pitching_row

    with open(os.path.join(private, 'who_labels.csv'), encoding='utf-8-sig') as f:
        labels = list(csv.DictReader(f))
    with open(os.path.join(private, 'who_players.csv'), encoding='utf-8-sig') as f:
        people = {(r['game'], r['slot']): r['name'] for r in csv.DictReader(f)}
    tmp = tempfile.mkdtemp(prefix='bbo_who_')
    # players_start\\：比賽開始前的玩家資料庫（跟當時即時紀錄一樣，從「已經認識幾個人」開始）；沒有就從空的開始
    start = os.path.join(private, 'players_start')
    if os.path.isdir(start):
        shutil.copytree(start, os.path.join(tmp, 'players'))
    db = PitcherDB(os.path.join(tmp, 'players'), prefix='U')
    known = {m.get('name') for m in db.meta.values() if m.get('name')}
    n_start = len(db.meta)
    got = {'pitch': [], 'bat': []}   # (人, 編號, tag)
    for game in sorted({r['game'] for r in labels}):
        gd = os.path.join(private, 'captures', game)
        with open(os.path.join(gd, 'events.csv'), encoding='utf-8-sig') as f:
            ev = [(float(r['unix_time']), int(r['idx'])) for r in csv.DictReader(f) if r['type'] == 'count']
        with open(os.path.join(gd, 'pitches.csv'), encoding='utf-8-sig') as f:
            pitches = {r['idx']: r for r in csv.DictReader(f)}
        tt = TeamTracker(db, every=0)
        tt.ui_scale = scale
        snaps = []   # (時間, 面板, 當時的 位置→編號)
        for t, i in ev:
            fr = imread(os.path.join(gd, 'count', f'c{i:04d}_full.jpg'))
            if fr is None:
                continue
            if scale != 1.0:
                fr = cv2.resize(fr, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
            tt.update(t, fr)
            snaps.append((t, tt.last if tt.last_t == t else None, dict(tt.slot_pid)))
        ts = [s[0] for s in snaps]
        for lab in (r for r in labels if r['game'] == game):
            p = pitches.get(lab['idx'])
            if p is None or not lab['pitcher_slot']:
                continue
            t = float(p['unix_time'])
            bat = {'上': 'away', '下': 'home'}.get(p.get('half'))
            j = bisect.bisect_right(ts, t) - 1
            snap = None
            while j >= 0 and ts[j] >= t - 12:
                if snaps[j][1] is not None:
                    snap = snaps[j]
                    break
                j -= 1
            tag = f'{game}/p{int(lab["idx"]):03d}'
            pr = pitching_row(snap[1], bat) if snap else None
            br = batting_row(snap[1], bat) if snap else None
            add(stats, errors, 'who_pitch_slot', tag, lab['pitcher_slot'], pr[1]['slot'] if pr else None)
            add(stats, errors, 'who_bat_slot', tag, lab['batter_slot'], br[1]['slot'] if br else None)
            for kind, slot in (('pitch', lab['pitcher_slot']), ('bat', lab['batter_slot'])):
                got[kind].append((people[(game, slot)], snap[2].get(slot) if snap else None, tag))
    for kind in ('pitch', 'bat'):
        cnt = {}
        for person, pid, _ in got[kind]:
            if pid:
                cnt.setdefault(person, {}).setdefault(pid, 0)
                cnt[person][pid] += 1
        canon = {p: max(c, key=c.get) for p, c in cnt.items()}
        if VERBOSE:
            print(f'  [{kind}] 每個人對到的編號：' + '、'.join(
                f'{p}→{canon[p]}（{db.meta.get(canon[p], {}).get("name") or "新"}）' + (f' 另外 {len(c) - 1} 個' if len(c) > 1 else '')
                for p, c in sorted(cnt.items())))
        for person, pid, tag in got[kind]:
            add(stats, errors, f'who_{kind}_player', tag, f'{person}={canon.get(person)}', pid,
                pid is not None and pid == canon.get(person))
    new_people = len(set(people.values()) - known)
    stats['who_players_created'] = [len(db.meta) - n_start, new_people]   # 特別：[新建了幾個, 真正新出現幾個人]
    shutil.rmtree(tmp, ignore_errors=True)


def add(stats, errors, field, tag, want, got, ok=None):
    if ok is None:
        ok = want == got
    s = stats.setdefault(field, [0, 0])
    s[0] += bool(ok)
    s[1] += 1
    if not ok:
        errors.append((field, tag, want, got))


def _arg(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


def main(argv):
    stats, errors = {}, []
    private = _arg(argv, '--private')
    expected = EXPECTED
    if private:
        scale = float(_arg(argv, '--scale', '1.0'))
        eval_who(private, scale, stats, errors)
        expected = os.path.join(private, f'expected_private_x{scale:g}.json')
        print(f'準確度基準（私人資料 {private}，畫面 {scale:g} 倍）')
    else:
        eval_cards(stats, errors)
        eval_scoreboards(stats, errors)
        eval_video_cards(stats, errors)
        eval_laptop(stats, errors)
        print('準確度基準（tests/baseline）')
    for k, name in FIELDS:
        if k in stats:
            c, n = stats[k]
            print(f'  {name:<28} {c:>4}/{n:<4} {100.0 * c / n:6.1f}%')
    if 'who_players_created' in stats:
        c, n = stats['who_players_created']
        print(f'  {"玩家資料庫新建了幾個編號":<23} {c:>4}（真正新出現 {n} 個人）')
    if '-v' in argv and errors:
        print('\n讀錯的：')
        for field, tag, want, got in errors:
            print(f'  {field:<14} {tag:<40} 答案 {want!s:<10} 讀到 {got}')
    if '--update' in argv:
        with open(expected, 'w', encoding='utf-8') as f:
            json.dump({k: {'correct': v[0], 'total': v[1]} for k, v in stats.items()}, f, ensure_ascii=False, indent=1)
        print(f'\n已存成 {expected}')
    if '--check' in argv:
        with open(expected, encoding='utf-8') as f:
            exp = json.load(f)
        bad = []
        for k, e in exp.items():
            c, n = stats.get(k, (0, 0))
            if k == 'who_players_created':   # 編號建越少越好
                if c > e['correct']:
                    bad.append(f'{k}：建了 {c} 個玩家編號，比基準 {e["correct"]} 多')
            elif n != e['total']:
                bad.append(f'{k}：題數 {n}，基準是 {e["total"]}（加了測試圖要跑 --update）')
            elif c < e['correct']:
                bad.append(f'{k}：{c}/{n}，比基準 {e["correct"]}/{n} 少 {e["correct"] - c} 個')
        if bad:
            print('\n退步了：')
            for b in bad:
                print('  ' + b)
            worse = {b.split('：')[0] for b in bad}
            print('\n退步那幾項讀錯的：')
            for field, tag, want, got in errors:
                if field in worse:
                    print(f'  {field:<14} {tag:<40} 答案 {want!s:<10} 讀到 {got}')
            return 1
        better = [k for k, e in exp.items() if k != 'who_players_created' and stats.get(k, (0, 0))[0] > e['correct']]
        print('\n沒有退步' + (f'（進步：{", ".join(better)}，可以跑 --update 更新基準）' if better else ''))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
    sys.exit(main(sys.argv[1:]))
