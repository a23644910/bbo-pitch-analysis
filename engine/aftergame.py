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
"""
import datetime
import os
import subprocess
import sys

import gemini
import paths

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_MAX = 2 * 1024 * 1024      # log 超過這麼大就換成 .old（每次約 8 KB）
JUDGE_GAMES = 3
JUDGE_CALLS = 150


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
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        popen(cmd, env=env, **kw)
    finally:
        logf.close()
    return what
