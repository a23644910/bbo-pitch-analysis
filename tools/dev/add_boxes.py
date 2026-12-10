# -*- coding: utf-8 -*-
"""讀過的直播補上打擊框（P3-2）、揮棒（P3-1）、白框左右打、你自己的框（v2.0.34）：不用整部重跑，只跳到每一球的時間看幾格。

    python tools/dev/add_boxes.py 場次資料夾 [場次資料夾…] [--video 影片檔] [--no-store] [--mybox-only]

- 場次資料夾＝讀影片的結果（data\\video\\captures\\bbo_…），要有 meta.json（影片在哪、影片第 0 秒的時間）和 pitches.csv。
- 每一球：藍圈出現前 0.3 秒那格看好球帶白框（左右打）＋你自己的框放哪一格（batbox.find_mybox，你這隊打擊時；
  mybox_col、mybox_row、mybox_color、mybox_src、框的大小 mybox_w、mybox_h）；被打出去的球（CONTACT）再看藍圈後 0.2～1.0 秒，
  每 0.09 秒找一次打者框的四個角（batbox.find_box），投票留最多格一致的框；好球、壞球看藍圈後 0～1 秒打者那一側
  每 0.1 秒一張，判斷有沒有揮棒（batbox.SwingTrack）。
- 寫回 pitches.csv（原本的先備份成 pitches.pre_box.csv，已經有備份就不再備份）：box_cu、box_cv、box_w、box_h（相對好球帶白框）、
  box_color、box_frames、zone_hand、swing（1 揮／0 沒揮／空白不確定）、swing_score；batter_hand 改用白框看到的。之後放進 SQLite（store.import_game）、重新接編號。
- --mybox-only：只看藍圈前那一格（白框、你的框），不重做打擊框和揮棒（快很多；以前補過框的直播用這個）。
"""
import argparse
import csv
import json
import os
import shutil
import sys

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
import batbox  # noqa: E402

NEW = ['box_cu', 'box_cv', 'box_w', 'box_h', 'box_color', 'box_frames', 'zone_hand', 'swing', 'swing_score',
       'mybox_col', 'mybox_row', 'mybox_color', 'mybox_src', 'mybox_w', 'mybox_h']
MY = ('mybox_col', 'mybox_row', 'mybox_color', 'mybox_src', 'mybox_w', 'mybox_h')
BOX_FROM, BOX_TO, BOX_STEP = 0.2, 1.0, 0.09


def _frames(cap, start, end, fps):
    """從 start 秒讀到 end 秒，回傳 (秒, 畫面)"""
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, start) * 1000)
    t = start
    while True:
        ok, fr = cap.read()
        if not ok:
            return
        t = (cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0) or (t + 1 / fps)
        if t < start - 0.5 / fps:
            continue
        yield t, fr
        if t >= end:
            return


def add_boxes(game_dir, video=None, log=print, mybox_only=False):
    with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
        meta = json.load(f)
    v = meta.get('video') or {}
    video = video or v.get('path')
    if not video or not os.path.exists(video):
        raise FileNotFoundError(f'找不到影片：{video}（用 --video 指定）')
    epoch = float(v['epoch'])
    rect = v.get('rect')
    src = os.path.join(game_dir, 'pitches.csv')
    with open(src, encoding='utf-8-sig') as f:
        rd = csv.DictReader(f)
        fields = list(rd.fieldnames or [])
        rows = list(rd)
    for k in NEW:
        if k not in fields:
            fields.append(k)
    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise IOError(f'打不開影片：{video}')
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0

    def game(fr):
        if rect and len(rect) == 4 and list(rect[2:]) != [fr.shape[1], fr.shape[0]]:
            x1, y1, x2, y2 = rect
            return fr[y1:y2, x1:x2]
        return fr

    n_zone = n_box = n_contact = n_swing = n_my = 0
    for i, r in enumerate(rows, 1):
        if not r.get('unix_time'):
            continue
        t0 = float(r['unix_time']) - epoch
        zone, hand, mb = None, None, None
        for _, fr in _frames(cap, t0 - 0.3, t0 - 0.25, fps):
            g = game(fr)
            zone, hand = batbox.zone_frame(g)
            if hand:
                if r.get('pitcher_side') not in ('me', 'mate'):
                    mb = batbox.find_mybox(g, hand)
                break
        if hand:
            r['zone_hand'] = r['batter_hand'] = hand
            n_zone += 1
        for k in MY:
            r[k] = ''
        if mb:
            r.update(mybox_col=mb['col'], mybox_row=mb['row'], mybox_color=mb['color'] or '', mybox_src=mb['src'],
                     mybox_w='' if mb['w'] is None else mb['w'], mybox_h='' if mb['h'] is None else mb['h'])
            n_my += 1
        if mybox_only:
            if i % 100 == 0:
                log(f'  {os.path.basename(game_dir)}：{i}/{len(rows)} 球')
            continue
        if r.get('result') in ('STRIKE', 'BALL') and (hand or r.get('batter_hand')) in batbox.SWING_REGION:
            st, nxt = batbox.SwingTrack(), t0 + batbox.SWING_FROM
            for t, fr in _frames(cap, t0 + batbox.SWING_FROM, t0 + batbox.SWING_TO, fps):
                if t >= nxt - 0.004:
                    nxt = t + batbox.SWING_STEP - 0.004
                    st.add(t - t0, batbox.swing_patch(game(fr), hand or r.get('batter_hand')))
            sw, sc = st.result()
            r['swing'], r['swing_score'] = sw, '' if sc is None else sc
            n_swing += sw != ''
        if r.get('result') == 'CONTACT':
            r['swing'] = '1'
            n_contact += 1
            vote, nxt = batbox.BoxVote(), t0 + BOX_FROM
            for t, fr in _frames(cap, t0 + BOX_FROM, t0 + BOX_TO, fps):
                if t >= nxt:
                    nxt = t + BOX_STEP
                    vote.add(batbox.find_box(game(fr)))
            bx = vote.result()
            if bx:
                u1, v1, u2, v2 = batbox.relative(bx['rect'], hand or r.get('batter_hand') or 'R', zone)
                r.update(box_cu=f'{(u1 + u2) / 2:.2f}', box_cv=f'{(v1 + v2) / 2:.2f}', box_w=f'{u2 - u1:.2f}',
                         box_h=f'{v2 - v1:.2f}', box_color=bx['color'] or '', box_frames=bx['frames'])
                n_box += 1
        if i % 100 == 0:
            log(f'  {os.path.basename(game_dir)}：{i}/{len(rows)} 球')
    cap.release()
    bak = os.path.join(game_dir, 'pitches.pre_box.csv')
    if not os.path.exists(bak):
        shutil.copy(src, bak)
    with open(src, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
    log(f'{os.path.basename(game_dir)}：{len(rows)} 球，白框看到 {n_zone} 球，你自己的框 {n_my} 球'
        + ('' if mybox_only else f'；打出去 {n_contact} 球，看到框 {n_box} 球；好壞球判斷得出有沒有揮 {n_swing} 球'))
    return len(rows), n_zone, n_contact, n_box


def main(argv=None):
    ap = argparse.ArgumentParser(description='讀過的直播補上打擊框和白框左右打')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--video', default=None)
    ap.add_argument('--no-store', action='store_true', help='不要放進 SQLite')
    ap.add_argument('--mybox-only', action='store_true', help='只補白框左右打和你自己的框（不重做打擊框、揮棒）')
    a = ap.parse_args(argv)
    if a.video and len(a.games) > 1:
        ap.error('--video 只能配一個場次資料夾')
    for g in a.games:
        add_boxes(g, a.video, mybox_only=a.mybox_only)
        if not a.no_store:
            import store
            ids = store.import_game(g)
            (c, nc), (u, nu), m = store.link(store.video_db_folder(g))
            print(f'  放進資料庫：{len(ids)} 場；投手卡接上 {c}/{nc}、玩家接上 {u}/{nu}、重複的投手卡合併 {m}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
