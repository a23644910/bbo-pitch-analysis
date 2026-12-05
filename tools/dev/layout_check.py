"""開發用：檢查「UI 固定像素、貼角落裁」的版面（2026-12-05，v2.0.4）。

1. 不給參數：確認 1360×768 的裁切位置跟舊做法（全部照比例）逐格一樣。
2. 給截圖（檔案或資料夾）：每張跑一次記分板、燈號、字卡、右下面板、2v2 隊伍欄、TAB，印出讀到什麼。
   用法：python tools/dev/layout_check.py 截圖資料夾 [--ui-scale 1.0]
   - 遊戲內截圖、桌機 1920×1080 截圖：ui_scale 都是 1（UI 固定像素）。
   - 影片截圖：ui_scale ＝ 記分板框寬 ÷ 331；不給的話用 --auto 粗估（實驗性）。
   結果也寫成同資料夾的 layout_check.csv。
"""
import argparse
import csv
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'engine'))
import bbo_core as bc            # noqa: E402
import cardreader as cr          # noqa: E402
import pitcherdb as pdb          # noqa: E402
import sbreader as sb            # noqa: E402
import teams                     # noqa: E402

SB_BOX_W = 331   # 記分板框寬（原尺寸）


def check_1360():
    ok = bc.layout(1360, 768, 1.0) == bc.scale_regions(1360, 768)
    ok &= bc.light_min_pixels(1.0) == max(8, int(bc.LIGHT_MIN_PIXELS * (1360 * 768) / (1920 * 1080)))
    for side, cfg in teams.SIDES.items():
        boxes = [cfg['hdr']] + [(cfg['name'][0], a, cfg['name'][1], b) for a, b in teams.ROWS]
        ok &= all(bc.ui_box(b, cfg['anchor'], 1360, 768, 1.0) == tuple(b) for b in boxes)
    ok &= all(bc.ui_box(cr.TAB_BOX, a, 1360, 768, 1.0) == cr.TAB_BOX for a in ('tc', 'tl', 'tr'))
    print('1360×768 裁切位置跟舊做法一樣：', 'OK' if ok else '不一樣！')
    return ok


def estimate_ui_scale(frame):
    """實驗性：右上角找記分板深色框的寬度 ÷ 331"""
    h, w = frame.shape[:2]
    top = frame[:int(h * 0.12), int(w * 0.55):]
    v = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)[..., 2]
    best = 0
    for row in (v < 60):
        xs = np.flatnonzero(row)
        if len(xs) > 50:
            best = max(best, xs[-1] - xs[0] + 1)
    return round(best / SB_BOX_W, 3) if best else None


def imread(p):
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def check_image(p, ui_scale, auto):
    f = imread(p)
    if f is None:
        return None
    h, w = f.shape[:2]
    s = (estimate_ui_scale(f) or 1.0) if auto else ui_scale
    R = bc.layout(w, h, s)
    out = {'file': os.path.basename(p), 'size': f'{w}x{h}', 'ui_scale': s}
    st = sb.read_scoreboard(bc.crop(f, R['scoreboard']))
    out['scoreboard'] = (f"{st.get('inning')}{st.get('half') or ''} {st.get('score_away')}:{st.get('score_home')} "
                         f"S{st.get('strikes')}B{st.get('balls')}O{st.get('outs')} {st.get('weather') or '-'} "
                         f"{st.get('wind_kind') or '-'}{'（小記分板）' if st.get('compact') else ''}") if st.get('visible') else ''
    c = cr.read_card(bc.crop(f, R['zone']), s)
    out['card'] = f"{c['result']} {c['pitch']} {c['speed']}" if c else ''
    p_ = pdb.read_panel(bc.crop(f, R['players']))
    out['panel'] = 'Y' if p_ else ''
    tp = teams.read_side_panels(f, s)
    out['teams'] = '' if tp is None else ' '.join(
        f"{side}:{len(tp[side])}人" for side in ('home', 'away')) + (f" 我在{tp['me_side']}" if tp.get('me_side') else '')
    out['tab'] = 'Y' if cr.is_tab_screen(f, s) else ''
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('paths', nargs='*')
    ap.add_argument('--ui-scale', type=float, default=1.0)
    ap.add_argument('--auto', action='store_true', help='每張自己粗估 ui_scale（影片用，實驗性）')
    a = ap.parse_args()
    ok = check_1360()
    files = []
    for p in a.paths:
        if os.path.isdir(p):
            files += [os.path.join(p, n) for n in sorted(os.listdir(p)) if n.lower().endswith(('.png', '.jpg', '.jpeg'))]
        else:
            files.append(p)
    rows = [r for r in (check_image(p, a.ui_scale, a.auto) for p in files) if r]
    for r in rows:
        print(' | '.join(f'{k}={v}' for k, v in r.items()))
    if rows:
        n = len(rows)
        print(f'共 {n} 張：記分板 {sum(bool(r["scoreboard"]) for r in rows)}、字卡 {sum(bool(r["card"]) for r in rows)}、'
              f'右下面板 {sum(bool(r["panel"]) for r in rows)}、隊伍欄 {sum(bool(r["teams"]) for r in rows)}、TAB {sum(bool(r["tab"]) for r in rows)}')
        d = os.path.dirname(files[0]) if os.path.isdir(os.path.dirname(files[0]) or '.') else '.'
        out = os.path.join(d, 'layout_check.csv')
        with open(out, 'w', newline='', encoding='utf-8-sig') as fo:
            w = csv.DictWriter(fo, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print('結果：', out)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
