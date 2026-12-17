# -*- coding: utf-8 -*-
"""遊戲掉幀測試（Windows；v2.0.61，使用者 12/14：桌機開收集器＋直播，動滑鼠時偶爾掉幀）。

量兩件事，比較「只有遊戲／＋收集器／＋直播／都開」、「滑鼠不動／一直動」：
  1. 遊戲每一幀花多久：PresentMon（Intel 的免費工具，ETW 記遊戲每次 Present；要系統管理員權限）
  2. 每個程式用多少 CPU：遊戲、收集器（python）、直播（obs64）、整台電腦（ctypes 讀 GetProcessTimes／GetSystemTimes）

用法（遊戲開著，在看得到記分板的畫面，例如電腦場或練習模式；收集器、直播照這次要比的開或關）：
  .venv\\Scripts\\python.exe tools\\dev\\perf_probe.py run 名字 [--sec 20] [--presentmon 路徑]
      先 SEC 秒滑鼠不要動 → 嗶兩聲 → SEC 秒一直在遊戲視窗上動滑鼠（畫圈）→ 嗶一聲結束
  .venv\\Scripts\\python.exe tools\\dev\\perf_probe.py report        所有跑過的列成一張表（也寫 data\\perf\\report.md）
  .venv\\Scripts\\python.exe tools\\dev\\perf_probe.py capture       截圖方式測速：dxcam（現在用的）、整個螢幕轉色本身多貴、mss 整張；dxcam 版本
PresentMon：放在 data\\perf\\PresentMon.exe（或 --presentmon 給路徑；檔名有 PresentMon 的 exe 都找）。沒有就只量 CPU。
結果：data\\perf\\perf_<時間>_<名字>.json（只有數字和程式名稱，沒有畫面、沒有玩家 ID）。
「卡頓」＝這一幀比中位數慢一倍以上、而且超過 25 ms（60 fps 一幀約 16.7 ms）。
"""
import argparse
import csv
import datetime
import glob
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'engine'))

IS_WIN = sys.platform.startswith('win')
GAME_EXE = 'AceClient.exe'
WATCH = {'game': ('aceclient.exe',), 'obs': ('obs64.exe', 'obs32.exe', 'obs.exe'), 'collector': ('python.exe', 'pythonw.exe')}
HITCH_MS, HITCH_X = 25.0, 2.0
FT_COLUMNS = ('MsBetweenPresents', 'msBetweenPresents', 'FrameTime', 'MsBetweenAppStart')


# ---------------------------------------------------------------- 幀的統計（各平台都能測）
def frame_stats(ms):
    """每一幀幾 ms 的 list → {frames, fps, median_ms, p99_ms, low1_fps（最慢 1% 的平均）, max_ms, hitches, hitch_per_min}"""
    ms = [float(x) for x in ms if x is not None and float(x) > 0]
    if not ms:
        return {'frames': 0}
    s = sorted(ms)
    med = statistics.median(s)
    p99 = s[min(len(s) - 1, int(round(0.99 * (len(s) - 1))))]
    hit = [x for x in s if x > max(HITCH_X * med, HITCH_MS)]
    total_s = sum(s) / 1000.0
    worst = s[-max(1, len(s) // 100):]          # 1% low：最慢那 1% 的幀平均起來換成 fps
    low1 = 1000.0 / (sum(worst) / len(worst))
    return {'frames': len(s), 'fps': round(len(s) / total_s, 1) if total_s else None, 'median_ms': round(med, 2),
            'p99_ms': round(p99, 2), 'low1_fps': round(low1, 1), 'max_ms': round(s[-1], 1),
            'hitches': len(hit), 'hitch_per_min': round(len(hit) / total_s * 60, 1) if total_s else None}


def read_presentmon_csv(path, process=GAME_EXE):
    """PresentMon 的 CSV（1.x 的 MsBetweenPresents 或 2.x 的 FrameTime）→ 這個程式每一幀幾 ms"""
    out = []
    try:
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            rd = csv.DictReader(f)
            cols = rd.fieldnames or []
            col = next((c for c in FT_COLUMNS if c in cols), None)
            if col is None:
                return []
            for r in rd:
                app = (r.get('Application') or r.get('ProcessName') or '').lower()
                if app and process and app != process.lower():
                    continue
                try:
                    v = float(r[col])
                except (TypeError, ValueError):
                    continue
                if v > 0:
                    out.append(v)
    except OSError:
        return []
    return out


# ---------------------------------------------------------------- Windows：程式清單、CPU
def _win():
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32

    class PE(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                    ('th32DefaultHeapID', ctypes.c_void_p), ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', ctypes.c_long), ('dwFlags', wintypes.DWORD),
                    ('szExeFile', ctypes.c_wchar * 260)]
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.OpenProcess.restype = wintypes.HANDLE
    return ctypes, wintypes, k, PE


def processes():
    """[(pid, 程式名稱)]"""
    if not IS_WIN:
        return []
    ctypes, wintypes, k, PE = _win()
    snap = k.CreateToolhelp32Snapshot(0x2, 0)
    out = []
    e = PE()
    e.dwSize = ctypes.sizeof(PE)
    ok = k.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        out.append((e.th32ProcessID, e.szExeFile))
        ok = k.Process32NextW(snap, ctypes.byref(e))
    k.CloseHandle(snap)
    return out


def _ft(ft):
    return (ft.dwHighDateTime << 32 | ft.dwLowDateTime) / 1e7


def cpu_times():
    """{pid: (名字, CPU 秒)}＋('_system', (忙的秒, 全部秒))"""
    if not IS_WIN:
        return {}
    ctypes, wintypes, k, _ = _win()
    out = {}
    for pid, name in processes():
        h = k.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        c, e, kt, ut = (wintypes.FILETIME() for _ in range(4))
        if k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
            out[pid] = (name, _ft(kt) + _ft(ut))
        k.CloseHandle(h)
    idle, kt, ut = (wintypes.FILETIME() for _ in range(3))
    if k.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kt), ctypes.byref(ut)):
        tot = _ft(kt) + _ft(ut)
        out['_system'] = ('_system', (tot - _ft(idle), tot))
    return out


def cpu_usage(a, b, wall, me=None):
    """兩次 cpu_times 之間：每組（game／obs／collector）和前幾名程式用了一個核心的幾 %，整台電腦幾 %（全部核心＝100%）"""
    groups, top = {k: 0.0 for k in WATCH}, []
    for pid, (name, t1) in b.items():
        if pid == '_system' or pid == me or pid not in a:
            continue
        pct = (t1 - a[pid][1]) / max(wall, 1e-6) * 100
        if pct <= 0:
            continue
        top.append((round(pct, 1), name))
        for g, names in WATCH.items():
            if name.lower() in names:
                groups[g] += pct
    out = {g: round(v, 1) for g, v in groups.items()}
    if '_system' in a and '_system' in b:
        busy = b['_system'][1][0] - a['_system'][1][0]
        tot = b['_system'][1][1] - a['_system'][1][1]
        out['system'] = round(busy / tot * 100, 1) if tot > 0 else None
    out['top'] = sorted(top, reverse=True)[:8]
    return out


def beep(n=1):
    if IS_WIN:
        try:
            import winsound
            for _ in range(n):
                winsound.Beep(1200, 180)
                time.sleep(0.12)
            return
        except Exception:
            pass
    print('\a', end='', flush=True)


# ---------------------------------------------------------------- PresentMon
def find_presentmon(given=None):
    import paths
    cands = [given] if given else []
    cands += glob.glob(os.path.join(paths.DATA, 'perf', '*PresentMon*.exe')) + glob.glob(os.path.join(HERE, '*PresentMon*.exe'))
    return next((c for c in cands if c and os.path.exists(c)), None)


def run_presentmon(exe, sec, out_csv, process=GAME_EXE):
    """跑 PresentMon sec 秒、寫 out_csv；2.x 的參數不行就試 1.x 的。回傳 None＝成功，不然是錯誤訊息"""
    tries = (['--process_name', process, '--output_file', out_csv, '--timed', str(int(sec)), '--terminate_after_timed',
              '--stop_existing_session', '--no_console_stats', '--session_name', 'bbo_perf'],
             ['-process_name', process, '-output_file', out_csv, '-timed', str(int(sec)), '-terminate_after_timed',
              '-stop_existing_session', '-no_top', '-session_name', 'bbo_perf'])
    err = ''
    for args in tries:
        if os.path.exists(out_csv):
            os.remove(out_csv)
        try:
            p = subprocess.run([exe] + args, capture_output=True, text=True, timeout=sec + 30)
        except (OSError, subprocess.TimeoutExpired) as e:
            err = str(e)
            continue
        if os.path.exists(out_csv) and os.path.getsize(out_csv) > 0:
            return None
        err = (p.stderr or p.stdout or '').strip()[-300:] or f'exit {p.returncode}'
    return err or 'PresentMon 沒有寫出 CSV'


# ---------------------------------------------------------------- run／report／capture
def do_run(label, sec, pm_given=None, process=GAME_EXE):
    import paths
    out_dir = os.path.join(paths.DATA, 'perf')
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    pm = find_presentmon(pm_given)
    running = {n.lower() for _, n in processes()}
    res = {'label': label, 'time': stamp, 'sec': sec, 'presentmon': bool(pm),
           'running': {g: any(n in running for n in names) for g, names in WATCH.items()}, 'phases': {}}
    if IS_WIN:
        import bbo_core
        res['admin'] = bbo_core.is_elevated()
    if not pm:
        print('[測試] 找不到 PresentMon（放在 data\\perf\\PresentMon.exe）：這次只量 CPU，不量遊戲幀數')
    elif IS_WIN and not res.get('admin'):
        print('[測試] PresentMon 要系統管理員權限：請用系統管理員開這個視窗')
    print(f"[測試] {label}：遊戲 {'有' if res['running']['game'] else '沒'}開、收集器 {'有' if res['running']['collector'] else '沒'}開、"
          f"直播 {'有' if res['running']['obs'] else '沒'}開")
    for phase, say in (('still', f'{sec} 秒：滑鼠不要動'), ('move', f'{sec} 秒：一直在遊戲視窗上動滑鼠（畫圈）')):
        print(f'[測試] 3 秒後開始 → {say}')
        time.sleep(3)
        beep(1 if phase == 'still' else 2)
        print(f'[測試] 開始：{say}')
        a, w0 = cpu_times(), time.perf_counter()
        frames, err = [], None
        if pm:
            csv_path = os.path.join(out_dir, f'pm_{stamp}_{phase}.csv')
            err = run_presentmon(pm, sec, csv_path, process)
            frames = read_presentmon_csv(csv_path, process) if err is None else []
        else:
            time.sleep(sec)
        b, w1 = cpu_times(), time.perf_counter()
        ph = {'frames': frame_stats(frames), 'cpu': cpu_usage(a, b, w1 - w0, os.getpid())}
        if err:
            ph['presentmon_error'] = err
            print(f'[測試] PresentMon 失敗：{err}')
        res['phases'][phase] = ph
        print('[測試] ' + phase_line(phase, ph))
    beep(1)
    path = os.path.join(out_dir, f'perf_{stamp}_{_safe(label)}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(f'[測試] 存到 {path}')
    return res


def _safe(s):
    return ''.join(c if c.isalnum() or c in '-_' else '_' for c in s)[:40]


def phase_line(phase, ph):
    fr, cpu = ph.get('frames') or {}, ph.get('cpu') or {}
    name = {'still': '滑鼠不動', 'move': '動滑鼠'}.get(phase, phase)
    f_txt = (f"{fr['fps']} fps、中位數 {fr['median_ms']} ms、1% low {fr['low1_fps']} fps、最慢 {fr['max_ms']} ms、卡頓 {fr['hitches']} 次"
             if fr.get('frames') else '沒量幀數')
    return (f"{name}：{f_txt}｜CPU 遊戲 {cpu.get('game')}%、收集器 {cpu.get('collector')}%、直播 {cpu.get('obs')}%"
            f"（一個核心＝100%）、整台 {cpu.get('system')}%")


def report_rows(results):
    """[(名字, 時間, 不動 fps, 不動 1% low, 不動卡頓, 動 fps, 動 1% low, 動卡頓, 遊戲 CPU, 收集器 CPU, 直播 CPU, 整台)]"""
    rows = []
    for r in sorted(results, key=lambda x: x.get('time', '')):
        st = (r.get('phases') or {}).get('still') or {}
        mv = (r.get('phases') or {}).get('move') or {}
        fs, fm = st.get('frames') or {}, mv.get('frames') or {}
        cm = mv.get('cpu') or st.get('cpu') or {}
        rows.append((r.get('label'), r.get('time'), fs.get('fps'), fs.get('low1_fps'), fs.get('hitches'),
                     fm.get('fps'), fm.get('low1_fps'), fm.get('hitches'),
                     cm.get('game'), cm.get('collector'), cm.get('obs'), cm.get('system')))
    return rows


def report_md(rows):
    head = ('| 情況 | 時間 | 不動 fps | 不動 1% low | 不動卡頓 | 動滑鼠 fps | 動滑鼠 1% low | 動滑鼠卡頓 | 遊戲 CPU% | 收集器 CPU% | 直播 CPU% | 整台 % |\n'
            '|---|---|---|---|---|---|---|---|---|---|---|---|\n')
    return head + ''.join('| ' + ' | '.join('' if v is None else str(v) for v in r) + ' |\n' for r in rows)


def do_report():
    import paths
    d = os.path.join(paths.DATA, 'perf')
    res = []
    for p in sorted(glob.glob(os.path.join(d, 'perf_*.json'))):
        try:
            with open(p, encoding='utf-8') as f:
                res.append(json.load(f))
        except (OSError, ValueError):
            pass
    md = report_md(report_rows(res))
    print(md)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'report.md'), 'w', encoding='utf-8') as f:
        f.write(md)
    return md


def do_capture(n=30, title='全民打棒球'):
    """截遊戲視窗的幾種方式各 n 次：中位數幾 ms、這個程式用了多少 CPU"""
    import numpy as np
    import bbo_core
    bbo_core.set_dpi_aware()
    c = bbo_core.pick_game_window(title)
    if not c:
        print('[測試] 找不到遊戲視窗')
        return {}
    hwnd, _, (x, y, w, h) = c
    out = {'window': [w, h]}
    try:
        from importlib.metadata import version
        out['dxcam_version'] = version('dxcam')
    except Exception:
        out['dxcam_version'] = None
    print(f"[測試] 遊戲畫面 {w}x{h}、dxcam {out['dxcam_version']}")

    def bench(name, fn):
        ts, ok = [], 0
        c0, w0 = os.times(), time.perf_counter()
        for _ in range(n):
            t = time.perf_counter()
            f = fn()
            ts.append(time.perf_counter() - t)
            ok += f is not None
            time.sleep(0.05)
        c1, w1 = os.times(), time.perf_counter()
        cpu = (c1.user + c1.system - c0.user - c0.system) / max(w1 - w0, 1e-6) * 100
        out[name] = {'ms': round(statistics.median(ts) * 1000, 1), 'got': ok, 'cpu_pct_at_20fps': round(cpu, 1)}
        print(f"[測試] {name:12s} 每張 {out[name]['ms']} ms、拿到 {ok}/{n}、這段 CPU {out[name]['cpu_pct_at_20fps']}%")

    try:
        import dxcam
        cam = dxcam.create(output_color='BGR')       # 收集器現在用的
        bench('dxcam_BGR', lambda: cam.grab(region=(x, y, x + w, y + h)))
        cam.release()
    except Exception as e:
        out['dxcam_error'] = str(e)
        print(f'[測試] dxcam 失敗：{e}')
    # dxcam 0.0.5 每張都把「整個螢幕」從 BGRA 轉成 BGR 再切出遊戲那塊：量這一步本身多貴（換 BGRA、自己切能省多少）
    try:
        import cv2
        import ctypes
        sw, sh = ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
        full = np.zeros((sh, sw, 4), np.uint8)
        bench('cvt_full_screen', lambda: cv2.cvtColor(full, cv2.COLOR_BGRA2BGR))
        bench('copy_game_part', lambda: np.ascontiguousarray(full[y:y + h, x:x + w, :3]))
        out['screen'] = [sw, sh]
    except Exception as e:
        out['cvt_error'] = str(e)
    try:
        import mss
        with mss.mss() as sct:
            bench('mss_full', lambda: np.asarray(sct.grab({'left': x, 'top': y, 'width': w, 'height': h})))
    except Exception as e:
        out['mss_error'] = str(e)
    import paths
    d = os.path.join(paths.DATA, 'perf')
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"capture_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.json"), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description='遊戲掉幀測試：PresentMon 量幀數＋各程式 CPU')
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run')
    r.add_argument('label')
    r.add_argument('--sec', type=float, default=20)
    r.add_argument('--presentmon', default=None)
    r.add_argument('--process', default=GAME_EXE)
    sub.add_parser('report')
    c = sub.add_parser('capture')
    c.add_argument('--n', type=int, default=30)
    a = ap.parse_args(argv)
    if a.cmd == 'run':
        do_run(a.label, a.sec, a.presentmon, a.process)
    elif a.cmd == 'report':
        do_report()
    else:
        do_capture(a.n)


if __name__ == '__main__':
    main()
