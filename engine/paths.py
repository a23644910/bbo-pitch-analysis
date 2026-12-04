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

測試或特殊用途可以用環境變數 BBO_DATA 指定別的資料夾。
"""
import json
import os

ENGINE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(ENGINE)
DATA = os.environ.get('BBO_DATA') or os.path.join(ROOT, 'data')
CAPTURES = os.path.join(DATA, 'captures')
DB = os.path.join(DATA, 'db')
LEARNED = os.path.join(DATA, 'learned')
LEARNED_NAMES = os.path.join(LEARNED, 'card_names.npz')   # 在使用者電腦上加的球種樣板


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
