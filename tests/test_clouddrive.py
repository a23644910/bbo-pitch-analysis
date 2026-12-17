# -*- coding: utf-8 -*-
"""開始前等雲端硬碟（v2.0.71）。python tests/test_clouddrive.py"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'engine'))
os.environ['BBO_DATA'] = tempfile.mkdtemp()
import clouddrive as C
import import_old
import paths

T = tempfile.mkdtemp()
paths.SETTINGS = os.path.join(T, 'local_settings.json')
fails = []


def ck(name, ok, info=''):
    print(f"  {'OK ' if ok else '錯 '} {name} {info if not ok else ''}")
    if not ok:
        fails.append(name)


class Clock:
    """假時鐘；events＝{第幾秒: 做什麼}"""

    def __init__(self, events):
        self.t, self.ev = 0.0, dict(events)

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.t > 500:
            raise RuntimeError('一直等不到')
        for k in [k for k in self.ev if k <= self.t]:
            self.ev.pop(k)()


def settings(db, **kw):
    json.dump(dict(db=db, learned=os.path.join(os.path.dirname(db), 'learned'), **kw), open(paths.SETTINGS, 'w', encoding='utf-8'))


def go(db, events, **kw):
    log, started = [], []
    c = Clock(events)
    d = dict(is_running=lambda: False, start=lambda e: started.append(e) or True, find=lambda p: None, exe='X:\\GoogleDriveFS.exe')
    d.update(kw)
    return C.wait(db, log.append, c, c.sleep, **d), log, started, c.t


def touch(p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w').close()


db = os.path.join(T, 'a', '我的雲端硬碟', 'BBO投球分析', 'db')
settings(db)
r, log, st, t = go(db, {20: lambda: touch(os.path.join(db, 'all_pitches.csv'))})
ck('雲端硬碟沒在跑 → 幫忙打開、等到出來就繼續', r is True and st == ['X:\\GoogleDriveFS.exe'] and t == 20 and any('幫你打開' in x for x in log), (r, st, t, log))
ck('記下看過資料庫', json.load(open(paths.SETTINGS, encoding='utf-8')).get('db_seen') is True)
r, log, st, t = go(db, {})
ck('平常（看得到）：不等、不印', r is True and not log and not st and t == 0)

db2 = os.path.join(T, 'b', '我的雲端硬碟', 'BBO投球分析', 'db')
settings(db2, db_seen=True)
r, log, st, t = go(db2, {5: lambda: os.makedirs(db2), 50: lambda: touch(os.path.join(db2, 'pitchers.json'))}, is_running=lambda: True)
ck('資料夾先出來、檔案還沒 → 繼續等，不會開一個空的資料庫', r is True and t == 50 and not st and any('還在同步' in x for x in log), (r, t, log))
ck('等的時候不洗版面', len(log) <= 5, log)
db3 = os.path.join(T, 'c', 'OneDrive', 'BBO投球分析', 'db')
os.makedirs(db3)
settings(db3)
ck('第一台、雲端上還沒有資料庫 → 照常開始', go(db3, {})[0] is True)
touch(os.path.join(paths.CAPTURES, 'bbo_20261216_205346', 'meta.json'))
r, log, st, t = go(db3, {12: lambda: touch(os.path.join(db3, 'pitchers.json'))})
ck('這台打過、檔案還沒出來 → 等（2.0.70 以前沒記過的也算）', r is True and t == 12, (r, t))
db4 = os.path.join(T, 'd', '我的雲端硬碟', 'BBO投球分析', 'db')
new = os.path.join(T, 'e', '我的雲端硬碟', 'BBO投球分析', 'db')
settings(db4, db_seen=True)
r, log, st, t = go(db4, {}, find=lambda p: new)
ck('磁碟機代號換了 → 用新的位置', r == new and t <= 20, (r, t))
paths.CLOUD, paths.DB = True, db4
c = Clock({})
ck('設定改好、要重開', C.ensure(lambda x: None, clock=c, sleep=c.sleep, is_running=lambda: True, find=lambda p: new) is False
   and json.load(open(paths.SETTINGS, encoding='utf-8'))['db'] == new)

old = os.path.join(T, 'old')
touch(os.path.join(old, 'db', 'all_pitches.csv'))
import_old.candidates = lambda: [old]
ck('資料庫在雲端時不自動搬舊紀錄（不會蓋掉雲端的）', import_old.auto(lambda x: None) is False and not os.path.exists(db4))
paths.CLOUD, paths.DB = False, os.path.join(T, 'local', 'db')
paths.CAPTURES = os.path.join(T, 'local', 'captures')
ck('只用這台電腦時照舊會搬', import_old.auto(lambda x: None) is True and os.path.exists(os.path.join(paths.DB, 'all_pitches.csv')))

for v in ('99.0.1.0', '134.0.1.0', '135.0.1.0'):
    touch(os.path.join(T, 'dfs', v, 'GoogleDriveFS.exe'))
ck('裝了好幾版 → 用最新的', '135.0.1.0' in C.newest_exe(os.path.join(T, 'dfs')))
cmd = []
C.start_drive('x.exe', cmd.append)
ck('用檔案總管開（不要變成系統管理員）', cmd == [['explorer.exe', 'x.exe']])
print('\n有錯：' + '、'.join(fails) if fails else '\n全部通過')
sys.exit(1 if fails else 0)
