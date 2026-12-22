# -*- coding: utf-8 -*-
"""共用說明（AGENTS.md）不能再長回去（v2.0.79）。

Antigravity 每個規則檔只讀前 24,000 bytes（https://antigravity.google/docs/rules）。AGENTS.md 12/9 就超過、12/22 長到 150 KB，
後面的發版、測試、資料規則它都看不到；Claude 每開一個對話也要整份讀進去。細節放 docs/程式/，這裡只放規則和目錄。

    python tests/test_docs.py
"""
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX = 20000             # AGENTS.md 最多幾 bytes（Antigravity 24,000 就截掉）
FAILS = []


def check(name, ok, info=''):
    print(('OK  ' if ok else 'FAIL') + f' {name}' + (f'：{info}' if info != '' and not ok else ''))
    if not ok:
        FAILS.append(name)


def read(p):
    with open(os.path.join(ROOT, p), encoding='utf-8') as f:
        return f.read()


n = len(read('AGENTS.md').encode('utf-8'))
check(f'AGENTS.md {n:,} bytes ≤ {MAX:,}', n <= MAX, '細節搬到 docs/程式/ 對應那份，這裡只放規則和目錄')
agents = read('AGENTS.md')
links = set(re.findall(r'`(docs/[^`*<]+?\.md)`', agents))
missing = sorted(p for p in links if not os.path.exists(os.path.join(ROOT, p)))
check('AGENTS.md 寫到的文件都在', links and not missing, missing)
files = {'docs/程式/' + os.path.basename(p) for p in glob.glob(os.path.join(ROOT, 'docs', '程式', '*.md'))}
check('docs/程式/ 每一份都在目錄裡（不然沒人知道要讀）', files and files <= links, sorted(files - links))
wf = read('.github/workflows/accuracy.yml')
tests = [os.path.basename(p) for p in glob.glob(os.path.join(ROOT, 'tests', 'test_*.py'))]
check('每一組測試都接上 GitHub 自動測試', all(f'tests/{t}' in wf for t in tests), [t for t in tests if f'tests/{t}' not in wf])
check('CLAUDE.md 引入 AGENTS.md', read('CLAUDE.md').lstrip().startswith('@AGENTS.md'))
print('\n' + ('全部通過' if not FAILS else f'失敗 {len(FAILS)} 項：' + '、'.join(FAILS)))
sys.exit(1 if FAILS else 0)
