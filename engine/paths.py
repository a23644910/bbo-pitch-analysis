# -*- coding: utf-8 -*-
"""
程式和資料放在哪裡（v2）。

  <程式資料夾>\\
    engine\\        程式＋內建樣板（更新時會被換掉）
    tools\\         更新程式等
    data\\          你的紀錄（更新時不會動）
      captures\\    每次開的紀錄 bbo_日期_時間\\
      db\\          投手卡／玩家資料庫、all_pitches.csv、report.html
      learned\\     在你電腦上學到的東西（新球種樣板…），更新時不會被蓋掉

測試或特殊用途可以用環境變數 BBO_DATA 指定別的資料夾（這時不看 local_settings.json）。

資料庫放雲端（兩台電腦共用，4_資料放雲端.bat 設定）：
  程式資料夾的 local_settings.json 寫 {"db": "...\\BBO投球分析\\db", "learned": "...\\BBO投球分析\\learned"}
  每場的截圖（captures）還是留在各自電腦（一次幾百 MB，放雲端很快就滿）。
"""
import datetime
import json
import os
import platform

ENGINE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(ENGINE)
SETTINGS = os.path.join(ROOT, 'local_settings.json')   # 只在這台電腦，不在 GitHub 上、更新不會動


def settings():
    try:
        with open(SETTINGS, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


_TEST = bool(os.environ.get('BBO_DATA'))
_S = {} if _TEST else settings()
DATA = os.environ.get('BBO_DATA') or os.path.join(ROOT, 'data')
CAPTURES = os.path.join(DATA, 'captures')
DB = _S.get('db') or os.path.join(DATA, 'db')
LEARNED = _S.get('learned') or os.path.join(DATA, 'learned')
LEARNED_NAMES = os.path.join(LEARNED, 'card_names.npz')   # 在使用者電腦上加的球種樣板
CLOUD = bool(_S.get('db'))
STAMP = 'last_writer.json'


def stamp_db(folder=None):
    """資料庫寫完記一下是哪台電腦、什麼時候（兩台共用時看得出來雲端同步好了沒）"""
    try:
        with open(os.path.join(folder or DB, STAMP), 'w', encoding='utf-8') as f:
            json.dump({'computer': platform.node(), 'time': f'{datetime.datetime.now():%Y-%m-%d %H:%M}',
                       'version': version()}, f, ensure_ascii=False)
    except OSError:
        pass


def read_stamp(folder=None):
    try:
        with open(os.path.join(folder or DB, STAMP), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def version():
    try:
        with open(os.path.join(ROOT, 'version.json'), encoding='utf-8') as f:
            return json.load(f).get('version', '?')
    except (OSError, ValueError):
        return '?'


def game_dir(arg):
    """reprocess 等工具：給資料夾路徑或只給 bbo_xxx 名字都可以"""
    if os.path.isdir(arg):
        return arg
    p = os.path.join(CAPTURES, os.path.basename(arg.rstrip('\\/')))
    return p if os.path.isdir(p) else arg
