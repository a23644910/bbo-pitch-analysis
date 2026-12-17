# -*- coding: utf-8 -*-
"""資源讓路（v2.0.70；使用者 12/17：遊玩時資源只用在遊戲、Discord、分析程式）。

做法：遊戲開著時，把「其他你自己開的程式」降到最低優先順序（CPU Idle＋讀寫 Low＋Windows 效率模式）：
遊戲要用 CPU 時一定先拿到，別的程式只能用剩下的。**不關任何程式、不會掉資料**，遊戲關掉或收集器結束就改回原本的。
- 不碰：遊戲（連優先順序都不改，免得被防外掛誤會）、Discord、分析程式自己（含放資料庫的 Google 雲端硬碟）、OBS（有開就當作在直播）、
  Windows 本身（C:\\Windows 底下的、系統服務）、顯示卡／音效／滑鼠鍵盤的驅動程式。
- 原本的優先順序寫在 data\\perf\\guard_state.json：收集器被強制關掉的話，下次開會先改回來。
"""
import json
import os

import perf_win as W

KEEP = ('discord.exe', 'discordptb.exe', 'discordcanary.exe', 'obs64.exe', 'obs32.exe', 'obs.exe', 'presentmon.exe',
        'googledrivefs.exe')       # 投手卡資料庫在 Google 雲端硬碟上：它慢了，分析程式讀寫也會跟著等
# 驅動程式、音效、滑鼠鍵盤、螢幕顯示幀數的工具：降了可能破音、掉鍵
SKIP_WORDS = ('\\nvidia corporation\\', '\\intel\\', '\\amd\\', '\\realtek\\', '\\nahimic', '\\dolby', '\\dts', '\\lghub\\', '\\logi',
              '\\razer\\', '\\steelseries\\', '\\corsair\\', '\\hyperx', '\\rivatuner', '\\msi afterburner\\', '\\voicemeeter',
              '\\windows defender\\', '\\microsoft\\edgewebview\\', '\\discord', '\\wave link', '\\synaptics')
SHELL = ('python.exe', 'pythonw.exe', 'py.exe', 'cmd.exe', 'conhost.exe', 'openconsole.exe', 'windowsterminal.exe')


def family(procs, root, up=True):
    """root 這個程式的整家：它開出來的（一層一層）＋上面幾層黑色視窗。procs＝[(pid, ppid, 名稱)]"""
    if not root:
        return set()
    kids, par, name = {}, {}, {}
    for pid, ppid, n in procs:
        kids.setdefault(ppid, []).append(pid)
        par[pid], name[pid] = ppid, n.lower()
    out, todo = set(), [root]
    while todo:
        p = todo.pop()
        if p in out:
            continue
        out.add(p)
        todo += kids.get(p, [])
    p = root
    for _ in range(4 if up else 0):
        p = par.get(p)
        if not p or name.get(p) not in SHELL:
            break
        out.add(p)
    return out


def should_lower(name, path, session, game_session, windir=None):
    """這個程式要不要讓路（pid 是不是遊戲／分析程式另外排除）"""
    n, p = (name or '').lower(), (path or '').lower()
    if n in KEEP or 'presentmon' in n or not p:
        return False
    if session in (None, 0) or session != game_session:      # 系統服務、別的使用者
        return False
    if p.startswith((windir or os.environ.get('SystemRoot', r'C:\Windows')).lower() + '\\'):
        return False
    return not any(w in p for w in SKIP_WORDS)


class Guard:
    def __init__(self, state_path, api=W):
        self.path, self.api = state_path, api
        self.low = {}          # pid → {name, pr, io, t}
        self.failed = set()
        self.seen = {}         # pid → 開始時間：看過、不用改的

    # ---- 上次沒改回來的
    def restore_leftovers(self):
        try:
            with open(self.path, encoding='utf-8') as f:
                old = json.load(f)
        except (OSError, ValueError):
            return 0
        n = 0
        for pid, d in old.items():
            if self.api.set_priority(int(pid), d['pr'], d.get('io'), False, d['t']):
                n += 1
        self._save()
        return n

    def _save(self):
        try:
            if self.low:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path + '.tmp', 'w', encoding='utf-8') as f:
                    json.dump(self.low, f, ensure_ascii=False)
                os.replace(self.path + '.tmp', self.path)
            elif os.path.exists(self.path):
                os.remove(self.path)
        except OSError:
            pass

    def apply(self, procs, game_pid, keep):
        """把還沒讓路的程式降下來。procs＝perf_win.processes()；keep＝遊戲、分析程式那幾個 pid"""
        gs = self.api.session_of(game_pid)
        g = self.api.get_priority(game_pid)            # 只讀：遊戲裝在哪個資料夾（同一個資料夾的啟動器、防外掛都不碰）
        gdir = g[3].lower().rsplit('\\', 1)[0] + '\\' if g and '\\' in (g[3] or '') else None
        alive = {p for p, _, _ in procs}
        changed = False
        for pid in [p for p in self.low if p not in alive]:
            self.low.pop(pid)
            changed = True
        todo = []
        for pid, _, name in procs:
            if pid in keep or pid in self.low or pid in self.failed or pid <= 4:
                continue
            g = self.api.get_priority(pid)
            if g is None:
                self.failed.add(pid)
                continue
            pr, io, t, path = g
            if self.seen.get(pid) == t:
                continue
            if pr not in (W.NORMAL, W.ABOVE_NORMAL, W.BELOW_NORMAL) or \
                    (gdir and (path or '').lower().startswith(gdir)) or not should_lower(name, path, self.api.session_of(pid), gs):
                self.seen[pid] = t
                continue
            todo.append((pid, {'name': name, 'pr': pr, 'io': io, 't': t}))
        if todo:                      # 先寫檔再改：中途被關掉也改得回來
            self.low.update(todo)
            self._save()
            for pid, d in todo:
                if not self.api.set_priority(pid, W.IDLE, 1 if d['io'] is not None else None, True, d['t']):
                    self.low.pop(pid, None)
                    self.failed.add(pid)
                    changed = True
        if changed:
            self._save()
        return len(todo)

    def restore(self):
        n = 0
        for pid, d in list(self.low.items()):
            n += bool(self.api.set_priority(int(pid), d['pr'], d['io'], False, d['t']))
        self.low, self.seen, self.failed = {}, {}, set()
        self._save()
        return n

    def names(self):
        """讓路的程式名稱（同名只列一次，多的在前）"""
        c = {}
        for d in self.low.values():
            k = d['name'][:-4] if d['name'].lower().endswith('.exe') else d['name']
            c[k] = c.get(k, 0) + 1
        return [k for k, _ in sorted(c.items(), key=lambda x: (-x[1], x[0].lower()))]
