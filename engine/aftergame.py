# -*- coding: utf-8 -*-
"""打完自動學（v2.0.62；使用者 12/14：不用為了每晚 04:30 的排程讓筆電一直開著）。

收集器收尾（打包後）在背景開一個程式：不開視窗、低於標準優先順序、不等它。
- 這次有真的比賽（放進資料庫的場次 ≥1：不是電腦場、不是 0 球）→ tools/nightly.py --after-game：
  Gemini 判讀這台還沒判讀的（最多 3 場、問 150 次）→ 出手判斷重學（有新場次才學、考過才換）
  → 學習報告 learn_report.md → 整理成 GitHub issue（隔 12 小時以上才整理一次）。
  約 2～3 分鐘（12/14 筆電 04:30 那次 2 分半）。輸出 data\\learn_log.txt。
- 讀影片、電腦場、0 球 → 只開 Gemini 判讀（跟 2.0.57 一樣，有金鑰才開；輸出 data\\judge_log.txt）。
  讀過的直播下次打完一起學（重學只看「現在用的模型還沒學過的場次」）。
- BBO_DATA（測試）、BBO_NO_LEARN → 不開學習，只照舊開判讀。BBO_NO_GEMINI → 都不判讀。

v2.0.72（使用者 12/18：打完很快就關機，背景學習被中斷；要看得到「學習中／學完了，可以關機」）：
- 學習的每一步寫 data\\learn_status.json（write_status：哪一步、開始的時間；學完 done、出錯 failed）。
- 收集器收尾開了學習之後等它（wait）：黑色視窗、手機（HUD 上面一條）顯示「學習中，先別關機」→「學完了，可以關機」；
  Ctrl+C 不等（背景照樣學完）；超過 WAIT_MAX 秒就不等了；手機按更新要重開時不等。
- 輸出不經過緩衝（PYTHONUNBUFFERED）：中途被關掉，learn_log.txt 也看得出停在哪一步。
"""
import datetime
import json
import os
import subprocess
import sys
import time

import gemini
import paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_MAX = 2 * 1024 * 1024      # log 超過這麼大就換成 .old（每次約 8 KB）
JUDGE_GAMES = 3
JUDGE_CALLS = 150
STATUS_NAME = 'learn_status.json'
WAIT_MAX = 20 * 60          # 收集器最多等學習幾秒（判讀最多問 150 次 × 4.5 秒≈11 分鐘＋重學、報告）
PRINT_EVERY = 30            # 黑色視窗多久印一次「還在學」
DONE_LINGER = 20            # 學完之後手機那條再留幾秒（之後收集器結束、手機連不到）
LAST = None                 # 這次收尾開的程式（subprocess.Popen；wait 用）


def plan(video=False, games_added=0, env=None):
    """→ ('learn'|'judge'|None, 指令)"""
    env = os.environ if env is None else env
    no_gemini = bool(env.get('BBO_NO_GEMINI'))
    if games_added and not video and not env.get('BBO_DATA') and not env.get('BBO_NO_LEARN'):
        cmd = [sys.executable, os.path.join(ROOT, 'tools', 'nightly.py'), '--after-game']
        if no_gemini:
            cmd.append('--no-judge')
        return 'learn', cmd
    if env.get(gemini.ENV_KEY) and not no_gemini:
        return 'judge', [sys.executable, os.path.join(ROOT, 'engine', 'judge.py'), '--pending',
                         '--max-games', str(JUDGE_GAMES), '--max-calls', str(JUDGE_CALLS)]
    return None, None


def _open_log(name):
    os.makedirs(paths.DATA, exist_ok=True)
    lp = os.path.join(paths.DATA, name)
    try:
        if os.path.getsize(lp) > LOG_MAX:
            os.replace(lp, lp + '.old')
    except OSError:
        pass
    return open(lp, 'a', encoding='utf-8')


def spawn(video=False, games_added=0, popen=subprocess.Popen):
    """收集器收尾用 → 開了哪一種（'learn'／'judge'／None）"""
    what, cmd = plan(video, games_added)
    if not what:
        return None
    logf = _open_log('learn_log.txt' if what == 'learn' else 'judge_log.txt')
    logf.write(f"\n==== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} 收集器收尾開的{'學習' if what == 'learn' else '判讀'} ====\n")
    logf.flush()
    kw = {'stdout': logf, 'stderr': subprocess.STDOUT, 'stdin': subprocess.DEVNULL, 'close_fds': True}
    if os.name == 'nt':
        kw['creationflags'] = 0x08000000 | 0x00004000 | 0x00000200   # 不開視窗、低於標準、自己一個 process group
    else:
        kw['start_new_session'] = True
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')   # 邊跑邊寫進 log（中途被關掉也看得出停在哪）
    global LAST
    if what == 'learn':
        write_status('starting', '準備中')
    try:
        LAST = popen(cmd, env=env, **kw)
    finally:
        logf.close()
    return what


def status_path():
    return os.path.join(paths.DATA, STATUS_NAME)


def write_status(state, step='', summary='', path=None):
    """學習程式（tools/nightly.py）每一步寫一次：state＝starting／running／done／failed／skipped"""
    p = path or status_path()
    now = time.time()
    old = read_status(p)
    start = old.get('start') if old.get('state') in ('starting', 'running') and state != 'starting' else now
    d = {'state': state, 'step': step, 'summary': summary, 'pid': os.getpid(), 'start': start, 'at': now}
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, p)
    except OSError:
        pass
    return d


def read_status(path=None):
    try:
        with open(path or status_path(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _mmss(sec):
    sec = max(0, int(sec))
    return f'{sec // 60}:{sec % 60:02d}'


def console_line(d):
    """黑色視窗那一行"""
    st, step, sec = d.get('state'), d.get('step') or '', d.get('sec', 0)
    if st == 'running':
        return f"[學習] 背景學習中（{_mmss(sec)}）：{step}…先別關機"
    if st == 'done':
        return f"[學習] 學完了（{_mmss(sec)}），可以關機了" + (f"：{d['summary']}" if d.get('summary') else '')
    if st == 'failed':
        return f"[學習] 學習沒跑完（{step or '出錯'}），可以關機；下次打完會補（data\\learn_log.txt）"
    if st == 'timeout':
        return f"[學習] 等了 {_mmss(sec)} 還沒學完，不等了：背景會繼續跑；這時關機的話下次打完會補"
    if st == 'skip':
        return "[學習] 不等了：背景照樣會學完；這時關機的話下次打完會補"
    if st == 'busy':
        return "[學習] 上一次的學習還在背景跑（這場下次打完會補）：等幾分鐘再關機"
    return f"[學習] {step}"


def wait(show, proc=None, max_wait=WAIT_MAX, poll=1.0, now=time.time, sleep=time.sleep, path=None):
    """等收尾開的學習跑完：show(d) 每秒叫一次（d＝state／step／sec／summary）→ 最後的 state
    （done／failed／timeout／skip；沒有開學習 None）。Ctrl+C＝不等（學習在自己的 process group，不會被 Ctrl+C 停掉）。"""
    p = LAST if proc is None else proc
    if p is None or not hasattr(p, 'poll'):
        return None
    t0 = now()
    d = {'state': 'running', 'step': '準備中', 'sec': 0, 'summary': ''}
    try:
        while True:
            rc = p.poll()
            st = read_status(path)
            el = now() - t0
            d = {'state': 'running', 'step': st.get('step') or '準備中', 'sec': int(el), 'summary': ''}
            if rc is not None:
                ok = rc == 0 and st.get('state') == 'done'
                d.update(state='done' if ok else 'failed', summary=(st.get('summary') or '') if ok else '')
                if rc == 0 and st.get('state') == 'skipped':
                    d['state'] = 'busy'        # 上一次的學習還在跑（鎖檔）：這次沒學
                if not ok and st.get('state') == 'failed':
                    d['step'] = st.get('step') or d['step']
                show(d)
                return d['state']
            if el >= max_wait:
                d['state'] = 'timeout'
                show(d)
                return 'timeout'
            show(d)
            sleep(poll)
    except KeyboardInterrupt:
        d['state'] = 'skip'
        show(d)
        return 'skip'


class Printer:
    """wait 的 show：黑色視窗只在換步驟、每 PRINT_EVERY 秒、結束時印；手機（hud.set_learn）每次都給"""
    def __init__(self, hud=None, out=print):
        self.hud, self.out = hud, out
        self.key, self.t = None, 0

    def __call__(self, d):
        if self.hud is not None:
            try:
                self.hud.set_learn(dict(d))
            except Exception:
                pass
        key, sec = (d.get('state'), d.get('step')), d.get('sec', 0)
        if key != self.key or (key[0] == 'running' and sec - self.t >= PRINT_EVERY):
            self.out(console_line(d))
            self.key, self.t = key, sec
