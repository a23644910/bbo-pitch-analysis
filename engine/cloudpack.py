# -*- coding: utf-8 -*-
"""每場打完把「分析用得到的檔」打成小包放雲端（v2.0.64，P1-7；使用者 12/14 說做）。

以前 Claude 要看一場的字卡、問題報告，要請 Antigravity 傳；整個場次資料夾太大（12/5 兩場 628 MB：tab\\ 407 MB、count\\ 211 MB），
雲端硬碟連接一次只能拿 10 MB 以內的檔。→ 收尾在雲端 `BBO投球分析\\captures\\<場次>\\` 放 part01.zip、part02.zip…（每包 ≤ MAX_MB）：
- 放：場次資料夾最上層的 csv／json／jsonl／md／html／txt（pitches.csv、events.csv、meta.json、issues.*、judge.*、guess.json、
  exam.json、tracks_full.jsonl、keys.jsonl…）＋ pitches\\（字卡）、unknown\\、issues\\（新玩家／新投手卡的名字條）、tab_unknown\\。
- 不放：tab\\、count\\（大圖）、swing\\（揮棒小圖，一場幾十 MB；--swing 才放）。
  v2.0.74：count\\ 的整張畫面（cNNNN_full.jpg）平均挑 COUNT_SAMPLE 張放（一張約 100～200 KB）——程式還不知道畫面上哪裡顯示
  壘上有人（記分板上沒有），Claude 要看整張畫面找出來才能讀壘包（使用者 12/19：配球習慣也要看壘上有人）。
- 讀影片的場次不放（在桌機、影片本身就有）；沒設雲端（local_settings.json）不放；BBO_DATA（測試）要給 dest 才放。
- 同一場放過、檔沒變就不再放（場次資料夾的 cloud_pack.json）。
`python engine/cloudpack.py 場次… [--swing]`：以前的場次手動放。
"""
import json
import os
import zipfile

import paths

MAX_MB = 9.0
TOP_EXT = ('.csv', '.json', '.jsonl', '.md', '.html', '.txt')
SUBDIRS = ('pitches', 'unknown', 'issues', 'tab_unknown')
COUNT_SAMPLE = 24
STATE = 'cloud_pack.json'


def cloud_root():
    """雲端的 BBO投球分析\\captures（沒設雲端回 None）"""
    if not paths.CLOUD:
        return None
    base = os.path.dirname(os.path.abspath(paths.DB))
    return os.path.join(base, 'captures') if os.path.isdir(base) else None


def files_of(game_dir, swing=False):
    """要放的檔：[(相對路徑, 完整路徑, 大小)]"""
    out = []
    for f in sorted(os.listdir(game_dir)):
        p = os.path.join(game_dir, f)
        if os.path.isfile(p) and f.lower().endswith(TOP_EXT) and f != STATE:
            out.append((f, p, os.path.getsize(p)))
    cd = os.path.join(game_dir, 'count')
    if os.path.isdir(cd):        # 記球數時的整張畫面：平均挑 COUNT_SAMPLE 張
        fs = sorted(f for f in os.listdir(cd) if f.endswith('_full.jpg'))
        if len(fs) > COUNT_SAMPLE:
            fs = [fs[round(i * (len(fs) - 1) / (COUNT_SAMPLE - 1))] for i in range(COUNT_SAMPLE)]
        for f in fs:
            p = os.path.join(cd, f)
            out.append((os.path.join('count', f), p, os.path.getsize(p)))
    for sub in SUBDIRS + (('swing',) if swing else ()):
        d = os.path.join(game_dir, sub)
        if not os.path.isdir(d):
            continue
        for root, _, fs in os.walk(d):
            for f in sorted(fs):
                p = os.path.join(root, f)
                out.append((os.path.relpath(p, game_dir), p, os.path.getsize(p)))
    return out


def _sig(items):
    return [[r, s, int(os.path.getmtime(p))] for r, p, s in items]


def pack(game_dir, dest=None, swing=False, max_mb=MAX_MB, force=False, log=print):
    """→ 放了幾包（0＝沒放：沒設雲端、讀影片的場次、沒變）"""
    game_dir = os.path.abspath(game_dir.rstrip('\\/'))
    name = os.path.basename(game_dir)
    try:
        with open(os.path.join(game_dir, 'meta.json'), encoding='utf-8') as f:
            if json.load(f).get('video'):
                return 0
    except (OSError, ValueError):
        pass
    root = dest or cloud_root()
    if not root:
        return 0
    items = files_of(game_dir, swing)
    if not items:
        return 0
    st_path = os.path.join(game_dir, STATE)
    sig = _sig(items)
    try:
        with open(st_path, encoding='utf-8') as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    out_dir = os.path.join(root, name)
    if not force and old.get('sig') == sig and old.get('dest') == out_dir and os.path.isdir(out_dir):
        return 0
    limit = int(max_mb * 1048576)
    parts, cur, size = [], [], 0
    for it in items:
        if cur and size + it[2] > limit * 0.95:      # 壓縮後一定比較小；留一點邊
            parts.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += it[2]
    if cur:
        parts.append(cur)
    os.makedirs(out_dir, exist_ok=True)
    names = []
    for k, part in enumerate(parts, 1):
        fn = f'part{k:02d}.zip'
        tmp = os.path.join(game_dir, fn + '.tmp')
        with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for rel, p, _ in part:
                z.write(p, os.path.join(name, rel))
        dst = os.path.join(out_dir, fn)
        with open(tmp, 'rb') as fi, open(dst + '.tmp', 'wb') as fo:     # 整個檔寫好再換掉（雲端硬碟不要寫一半）
            fo.write(fi.read())
        os.replace(dst + '.tmp', dst)
        os.remove(tmp)
        names.append(fn)
    for f in os.listdir(out_dir):        # 上一次比較多包：多的拿掉
        if f.startswith('part') and f.endswith('.zip') and f not in names:
            try:
                os.remove(os.path.join(out_dir, f))
            except OSError:
                pass
    with open(st_path, 'w', encoding='utf-8') as f:
        json.dump({'sig': sig, 'dest': out_dir, 'parts': names}, f, ensure_ascii=False)
    log(f'[雲端] {name}：{len(items)} 個檔、{sum(s for _, _, s in items) / 1048576:.1f} MB → {len(names)} 包（{out_dir}）')
    return len(names)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='把場次的分析用檔打成小包放雲端 BBO投球分析\\captures')
    ap.add_argument('games', nargs='+')
    ap.add_argument('--swing', action='store_true', help='揮棒小圖也放（一場幾十 MB）')
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args(argv)
    if not cloud_root():
        print('這台沒設雲端（4_資料放雲端.bat），不放')
        return 1
    for g in a.games:
        n = pack(paths.game_dir(g), swing=a.swing, force=a.force)
        if not n:
            print(f'{g}：沒放（讀影片的場次、沒有檔，或放過而且沒變）')
    return 0


if __name__ == '__main__':
    import sys
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
