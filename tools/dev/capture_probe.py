"""擷取方式測速（Windows，遊戲比賽中執行）：比較幾種截遊戲畫面的方法，每種花幾毫秒、畫面多大、字清不清楚。

背景（2026-12-05）：桌機 4K 螢幕、縮放 175%，遊戲開視窗模式時被 Windows 放大成 3360×1890，
現在的做法（mss 整張截）每次要搬 3 倍資料、字也被放大弄糊。這支程式找出最省、最清楚的方法。

測的方法：
  mss_full        現在的做法：整個遊戲畫面
  mss_regions     只截每一圈真的要看的小區域（燈號、◎ 範圍、TAB 字）
  printwindow_*   直接跟遊戲視窗要畫面（PrintWindow）；unaware＝用「不支援高 DPI」的身分要，可能拿到沒被放大的原圖
  dxcam           DXGI 桌面複製（舊版 11/10 在桌機用過）
  wgc             Windows Graphics Capture（windows-capture 套件，舊版背景截圖用過）

用法：比賽進行中（看得到右上記分板），雙擊「5_擷取測試.bat」。約 1 分鐘。
結果：data\\captures\\probe_日期_時間\\probe.json＋每種方法的範例圖。
「清楚度」＝記分板 B、O 字跟樣板的相似度：原圖約 0.99，被 Windows 放大過約 0.90。
"""
import ctypes
import datetime
import json
import os
import sys
import threading
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'engine'))
import bbo_core as bc        # noqa: E402
import paths                 # noqa: E402
import sbreader as sb        # noqa: E402

N = 30


def ms(ts):
    return round(float(np.median(ts)) * 1000, 1) if ts else None


def sharp(frame):
    if frame is None:
        return None, None
    s, score = bc.detect_ui_scale(frame, sb.bo_match)
    return s, round(float(score), 3)


# ---------------- PrintWindow（ctypes，不用 pywin32） ----------------
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', ctypes.c_uint32), ('biWidth', ctypes.c_int32), ('biHeight', ctypes.c_int32),
                ('biPlanes', ctypes.c_uint16), ('biBitCount', ctypes.c_uint16), ('biCompression', ctypes.c_uint32),
                ('biSizeImage', ctypes.c_uint32), ('biXPelsPerMeter', ctypes.c_int32), ('biYPelsPerMeter', ctypes.c_int32),
                ('biClrUsed', ctypes.c_uint32), ('biClrImportant', ctypes.c_uint32)]


def _setup_gdi():
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    vp = ctypes.c_void_p
    u.GetDC.restype = vp
    u.GetDC.argtypes = [vp]
    u.ReleaseDC.argtypes = [vp, vp]
    u.PrintWindow.argtypes = [vp, vp, ctypes.c_uint]
    u.SetThreadDpiAwarenessContext.restype = vp
    u.SetThreadDpiAwarenessContext.argtypes = [vp]
    g.CreateCompatibleDC.restype = vp
    g.CreateCompatibleDC.argtypes = [vp]
    g.CreateDIBSection.restype = vp
    g.CreateDIBSection.argtypes = [vp, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), vp, ctypes.c_uint32]
    g.SelectObject.restype = vp
    g.SelectObject.argtypes = [vp, vp]
    g.DeleteObject.argtypes = [vp]
    g.DeleteDC.argtypes = [vp]
    return u, g


def printwindow(hwnd, unaware):
    from ctypes import wintypes
    u, g = _setup_gdi()
    old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-1)) if unaware else None   # -1＝DPI_AWARENESS_CONTEXT_UNAWARE
    try:
        r = wintypes.RECT()
        u.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        hdc = u.GetDC(ctypes.c_void_p(hwnd))
        mdc = g.CreateCompatibleDC(hdc)
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        hbmp = g.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        prev = g.SelectObject(mdc, hbmp)
        ok = u.PrintWindow(ctypes.c_void_p(hwnd), mdc, 3)   # 1＝只要遊戲畫面＋2＝支援 DirectX
        img = None
        if ok and bits.value:
            buf = (ctypes.c_ubyte * (w * h * 4)).from_address(bits.value)
            img = np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, :3].copy()
        g.SelectObject(mdc, prev)
        g.DeleteObject(hbmp)
        g.DeleteDC(mdc)
        u.ReleaseDC(ctypes.c_void_p(hwnd), hdc)
        return img
    finally:
        if old:
            u.SetThreadDpiAwarenessContext(old)


def main():
    if not bc.IS_WIN:
        print('只能在 Windows 跑')
        return
    bc.set_dpi_aware()
    c = bc.pick_game_window('全民打棒球')
    if not c:
        print('找不到遊戲視窗，請先開遊戲、進到比賽')
        return
    hwnd, title, (L, T, W, H) = c
    out_dir = os.path.join(paths.CAPTURES, 'probe_' + datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    os.makedirs(out_dir, exist_ok=True)
    dpi = bc.window_dpi_scale(hwnd)
    print(f'遊戲視窗「{title}」{W}x{H}，位置 ({L},{T})，Windows 縮放 {dpi}')
    res = {'window': [W, H], 'pos': [L, T], 'dpi_scale': dpi, 'methods': {}}

    def record(name, ts, sample, note=''):
        s, score = sharp(sample)
        res['methods'][name] = {'ms_median': ms(ts), 'n': len(ts), 'size': None if sample is None else list(sample.shape[:2][::-1]),
                                'ui_scale': s, 'sharp': score, 'note': note}
        if sample is not None:
            cv2.imencode('.png', sample)[1].tofile(os.path.join(out_dir, f'{name}.png'))
        print(f'  {name:18s} 每次 {ms(ts)} ms，畫面 {res["methods"][name]["size"]}，UI 倍率 {s}，清楚度 {score} {note}')

    import mss
    sct = mss.mss()
    # 1) mss 整張（現在的做法）
    ts, last = [], None
    for _ in range(N):
        t = time.perf_counter()
        last = np.asarray(sct.grab({'left': L, 'top': T, 'width': W, 'height': H}))[:, :, :3]
        ts.append(time.perf_counter() - t)
    record('mss_full', ts, last)
    ui = res['methods']['mss_full']['ui_scale'] or (dpi or 1.0)

    # 2) mss 只截每圈要的小區域
    R = bc.layout(W, H, ui)
    import cardreader as cr
    boxes = [R['lights'], R['marker'], bc.ui_box(cr.TAB_BOX, 'tc', W, H, ui)]
    ts = []
    for _ in range(N):
        t = time.perf_counter()
        for x1, y1, x2, y2 in boxes:
            np.asarray(sct.grab({'left': L + x1, 'top': T + y1, 'width': x2 - x1, 'height': y2 - y1}))
        ts.append(time.perf_counter() - t)
    record('mss_regions', ts, None, f'（{len(boxes)} 塊：燈號、◎ 範圍、TAB 字）')

    # 3) PrintWindow：一般身分／不支援高 DPI 的身分
    for name, unaware in (('printwindow_aware', False), ('printwindow_unaware', True)):
        ts, last = [], None
        try:
            for _ in range(N):
                t = time.perf_counter()
                last = printwindow(hwnd, unaware)
                ts.append(time.perf_counter() - t)
            black = last is not None and float(last.mean()) < 3
            record(name, ts, None if black else last, '（整張黑＝這方法截不到）' if black else '')
        except Exception as e:
            res['methods'][name] = {'error': str(e)}
            print(f'  {name:18s} 失敗：{e}')

    # 4) dxcam
    try:
        import dxcam
        cam = dxcam.create(output_color='BGR')
        ts, last, tries = [], None, 0
        while len(ts) < N and tries < N * 40:
            tries += 1
            t = time.perf_counter()
            f = cam.grab(region=(L, T, L + W, T + H))
            dt = time.perf_counter() - t
            if f is not None:
                ts.append(dt)
                last = f
            else:
                time.sleep(0.003)
        record('dxcam', ts, last, '' if ts else '（沒拿到畫面：可能不在主螢幕）')
        del cam
    except ImportError:
        res['methods']['dxcam'] = {'error': '沒裝 dxcam'}
        print('  dxcam              沒裝（5_擷取測試.bat 會自動裝）')
    except Exception as e:
        res['methods']['dxcam'] = {'error': str(e)}
        print(f'  dxcam              失敗：{e}')

    # 5) Windows Graphics Capture（windows-capture）
    try:
        from windows_capture import WindowsCapture
        got, ts_copy, arrive = [], [], []
        done = threading.Event()
        cap = WindowsCapture(cursor_capture=False, draw_border=False, window_name=title)

        @cap.event
        def on_frame_arrived(frame, control):
            t = time.perf_counter()
            img = np.array(frame.frame_buffer)[:, :, :3]
            ts_copy.append(time.perf_counter() - t)
            arrive.append(t)
            got.append(img)
            if len(got) >= N:
                control.stop()
                done.set()

        @cap.event
        def on_closed():
            done.set()

        th = threading.Thread(target=cap.start, daemon=True)
        th.start()
        done.wait(10)
        fps = round((len(arrive) - 1) / (arrive[-1] - arrive[0]), 1) if len(arrive) > 1 else None
        record('wgc', ts_copy, got[-1] if got else None, f'（每秒 {fps} 張；時間只算複製）')
    except ImportError:
        res['methods']['wgc'] = {'error': '沒裝 windows-capture'}
        print('  wgc                沒裝（5_擷取測試.bat 會自動裝）')
    except Exception as e:
        res['methods']['wgc'] = {'error': str(e)}
        print(f'  wgc                失敗：{e}')

    with open(os.path.join(out_dir, 'probe.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print('\n結果存在：', out_dir)
    print('跟 Claude 說一聲「測好了」就可以，它會自己讀這個資料夾。')


if __name__ == '__main__':
    main()
