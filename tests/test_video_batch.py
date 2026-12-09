# -*- coding: utf-8 -*-
"""直播批次工具（tools/video_batch.py）的測試：不碰真實資料庫、不下載影片、不呼外部網路，
確認網址／清單解析、1920x1080 檢查、batch_log.csv 讀寫、同版不重跑、失敗可續跑、
新版會重跑、--delete-video 只在成功時刪檔、video_run.py 輸出解析都正常。"""
import csv
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='bbo_batch_test_')
os.environ['BBO_DATA'] = os.path.join(TMP, 'data')
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import video_batch as vb  # noqa: E402

try:
    # 1. YouTube 網址／影片 ID 與播放清單辨識
    assert vb.extract_video_id('testVideo01') == 'testVideo01'
    assert vb.extract_video_id('https://youtube.com/live/testVideo01') == 'testVideo01'
    assert vb.extract_video_id('https://www.youtube.com/watch?v=testVideo03&t=12s') == 'testVideo03'
    assert vb.extract_video_id('https://youtu.be/testVideo02?si=abc') == 'testVideo02'
    assert vb.extract_video_id('https://www.youtube.com/playlist?list=PL123456') is None
    assert vb.is_playlist_url('https://www.youtube.com/playlist?list=PL123456') is True
    assert vb.is_playlist_url('https://www.youtube.com/@example/streams') is True
    assert vb.is_playlist_url('https://youtube.com/live/testVideo01') is False

    # 2. own_streams.csv 解析（含去重、UTF-8 BOM）
    csv_path = os.path.join(TMP, 'own_streams.csv')
    with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(['標題', '網址', '影片ID', '日期', '備註'])
        w.writerow(['直播1', 'https://www.youtube.com/live/testVideo02', 'testVideo02', '2026-11-29', ''])
        w.writerow(['直播2', 'https://www.youtube.com/watch?v=testVideo03', '', '2026-11-30', ''])
        w.writerow(['重複', 'https://youtu.be/testVideo02', 'testVideo02', '2026-11-29', ''])
    entries = vb.load_csv_entries(csv_path)
    assert [e['id'] for e in entries] == ['testVideo02', 'testVideo03'], entries
    assert entries[0]['date'] == '2026-11-29'

    # 3. 輸出解析（正常行 + 場次資料夾備援）
    sample_lines = [
        'BBO 讀影片 v2.0.17：testVideo01.mp4（own）\n',
        '[紀錄] 共 805 球、TAB 12 次、900 個檔、50.0 MB\n',
        '[影片] 資料庫：4 場放進 C:\\tmp\\bbo.sqlite；投手卡接上 27/43 張、玩家接上 5/8 位\n',
        '[影片] 完成：C:\\tmp\\bbo_20261206_210000\n',
    ]
    parsed = vb.parse_video_run_output(sample_lines)
    assert parsed['pitches'] == '805', parsed
    assert parsed['games'] == '4', parsed
    assert parsed['cards'] == '27/43', parsed
    assert parsed['db_error'] is None

    # 4. 完整流程模擬：成功 → 同版跳過 → 解析度不符跳過 → 失敗不刪檔且下次可續跑 → 成功才刪檔
    vdir = os.path.join(TMP, 'videos')
    os.makedirs(vdir, exist_ok=True)
    log_path = os.path.join(TMP, 'batch_log.csv')

    def touch_video(vid, ts=1796566089):
        mp4 = os.path.join(vdir, f'{vid}.mp4')
        with open(mp4, 'wb') as f:
            f.write(b'fake-mp4')
        info = os.path.join(vdir, f'{vid}.info.json')
        with open(info, 'w', encoding='utf-8') as f:
            json.dump({'id': vid, 'release_timestamp': ts, 'duration': 10869, 'live_status': 'was_live'}, f)
        return mp4

    calls = []

    def fake_run_ok(video_path, kind='own'):
        calls.append((os.path.basename(video_path), kind))
        return 0, sample_lines, 125.0

    def fake_run_fail(video_path, kind='own'):
        calls.append(('fail:' + os.path.basename(video_path), kind))
        return 1, ['[影片] 模擬錯誤\n'], 10.0

    # 4a. 正常 1920x1080 影片：跑一次成功，留著影片
    mp4_ok = touch_video('testVideo01')
    done = vb.load_done_map(log_path, '2.0.17')
    r1 = vb.process_one(
        {'id': 'testVideo01', 'url': 'https://youtube.com/live/testVideo01', 'date': '', 'live_status': ''},
        video_dir=vdir, log_path=log_path, version='2.0.17', done_map=done,
        delete_video=False, yt_dlp_cmd=['yt-dlp'], ffprobe_cmd='ffprobe',
        probe_fn=lambda p, c: (1920, 1080, 10869.0, 'h264'),
        run_video_fn=fake_run_ok,
    )
    assert r1 == 'done', r1
    assert os.path.isfile(mp4_ok)  # 預設保留
    assert len(calls) == 1

    # 4b. 同影片同版本再跑一次：直接跳過、不重跑、不重複寫 log
    done = vb.load_done_map(log_path, '2.0.17')
    r2 = vb.process_one(
        {'id': 'testVideo01', 'url': 'https://youtube.com/live/testVideo01', 'date': '', 'live_status': ''},
        video_dir=vdir, log_path=log_path, version='2.0.17', done_map=done,
        yt_dlp_cmd=['yt-dlp'], ffprobe_cmd='ffprobe',
        probe_fn=lambda p, c: (1920, 1080, 10869.0, 'h264'),
        run_video_fn=fake_run_ok,
    )
    assert r2 == 'skipped_done', r2
    assert len(calls) == 1

    # 4c. 升版後（2.0.18）同一支會再跑，且加 --delete-video 成功後會刪掉 .mp4
    done_new = vb.load_done_map(log_path, '2.0.18')
    r3 = vb.process_one(
        {'id': 'testVideo01', 'url': 'https://youtube.com/live/testVideo01', 'date': '', 'live_status': ''},
        video_dir=vdir, log_path=log_path, version='2.0.18', done_map=done_new,
        delete_video=True, yt_dlp_cmd=['yt-dlp'], ffprobe_cmd='ffprobe',
        probe_fn=lambda p, c: (1920, 1080, 10869.0, 'h264'),
        run_video_fn=fake_run_ok,
    )
    assert r3 == 'done', r3
    assert not os.path.isfile(mp4_ok)  # --delete-video 已刪
    assert os.path.isfile(os.path.join(vdir, 'testVideo01.info.json'))  # info.json 保留
    assert len(calls) == 2

    # 4d. 不是 1920x1080（例如 1280x720）→ 記「跳過：解析度」，不跑 video_run.py
    touch_video('lowres00001')
    done = vb.load_done_map(log_path, '2.0.17')
    r4 = vb.process_one(
        {'id': 'lowres00001', 'url': 'https://youtu.be/lowres00001', 'date': '', 'live_status': ''},
        video_dir=vdir, log_path=log_path, version='2.0.17', done_map=done,
        yt_dlp_cmd=['yt-dlp'], ffprobe_cmd='ffprobe',
        probe_fn=lambda p, c: (1280, 720, 3600.0, 'h264'),
        run_video_fn=fake_run_ok,
    )
    assert r4 == 'skipped_res', r4
    assert len(calls) == 2  # 沒跑 video_run

    # 4e. 中途失敗：不刪檔，下次同版本會接著重跑
    mp4_fail = touch_video('retry000001')
    done = vb.load_done_map(log_path, '2.0.17')
    r5 = vb.process_one(
        {'id': 'retry000001', 'url': 'https://youtu.be/retry000001', 'date': '', 'live_status': ''},
        video_dir=vdir, log_path=log_path, version='2.0.17', done_map=done,
        delete_video=True, yt_dlp_cmd=['yt-dlp'], ffprobe_cmd='ffprobe',
        probe_fn=lambda p, c: (1920, 1080, 1800.0, 'h264'),
        run_video_fn=fake_run_fail,
    )
    assert r5 == 'failed', r5
    assert os.path.isfile(mp4_fail)  # 失敗不刪檔

    done = vb.load_done_map(log_path, '2.0.17')
    assert 'retry000001' not in done
    r6 = vb.process_one(
        {'id': 'retry000001', 'url': 'https://youtu.be/retry000001', 'date': '', 'live_status': ''},
        video_dir=vdir, log_path=log_path, version='2.0.17', done_map=done,
        delete_video=True, yt_dlp_cmd=['yt-dlp'], ffprobe_cmd='ffprobe',
        probe_fn=lambda p, c: (1920, 1080, 1800.0, 'h264'),
        run_video_fn=fake_run_ok,
    )
    assert r6 == 'done', r6
    assert not os.path.isfile(mp4_fail)  # 續跑成功才刪檔

    # 5. 檢查 batch_log.csv 欄位與內容
    with open(log_path, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0].keys()) == vb.FIELDS, list(rows[0].keys())
    assert len(rows) == 5, len(rows)
    assert rows[0]['影片 ID'] == 'testVideo01'
    assert rows[0]['直播日期'] == '2026-12-06'
    assert rows[0]['長度'] == '3:01:09'
    assert rows[0]['狀態'] == '完成'
    assert rows[0]['幾球'] == '805'
    assert rows[0]['幾場'] == '4'
    assert rows[0]['投手卡接上幾張'] == '27/43'
    assert rows[0]['花多久'] == '0:02:05'
    assert rows[0]['程式版本'] == '2.0.17'
    assert rows[2]['狀態'].startswith('跳過：解析度')
    assert rows[3]['狀態'].startswith('失敗')
    assert rows[4]['狀態'] == '完成'

    print('PASS: test_video_batch')
finally:
    shutil.rmtree(TMP, ignore_errors=True)
