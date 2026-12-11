# -*- coding: utf-8 -*-
"""Gemini API（v2.0.57，P2-3）：只用標準函式庫（urllib），不用另外裝套件。

金鑰：Windows 使用者環境變數 BBO_GEMINI_API_KEY（故意不用 GEMINI_API_KEY，免得其他工具改用 API 計費；不能 commit，公開 repo）。
模型：BBO_GEMINI_MODEL（預設 gemini-3.5-flash-lite：12/6 Antigravity 用免費額度實測字卡三欄全對）。
免費額度每分鐘次數有限 → 每次至少隔 MIN_GAP 秒（BBO_GEMINI_MIN_GAP 可改）；429 照它說的等，再不行就停（這次額度用完）。
固定 JSON 回答（responseSchema）、temperature 0。

    c = Client()                      # 沒有金鑰 → c.ok False（c.why 寫原因）
    ans = c.ask(提示, [png bytes…], schema)   → dict；失敗丟 GeminiError（.fatal＝之後都不用再試）
測試：Client(transport=fn)，fn(url, headers, body_dict) → (http 狀態, 回應 dict)，不連網路。
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request

ENV_KEY = 'BBO_GEMINI_API_KEY'
DEFAULT_MODEL = 'gemini-3.5-flash-lite'
URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
MIN_GAP = 4.5          # 秒：免費額度每分鐘次數有限（flash-lite 約 15 次）
RETRIES = 3
TIMEOUT = 60


class GeminiError(Exception):
    def __init__(self, msg, fatal=False, status=None):
        super().__init__(msg)
        self.fatal = fatal          # 金鑰錯、模型不存在、額度用完：這次不用再試了
        self.status = status


def _http(url, headers, body):
    data = json.dumps(body).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers=dict(headers, **{'Content-Type': 'application/json'}), method='POST')
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8'))
        except ValueError:
            return e.code, {}


def _retry_delay(resp):
    """429 的回應裡 RetryInfo 的 retryDelay（"30s"）→ 秒"""
    try:
        for d in (resp.get('error') or {}).get('details') or []:
            v = d.get('retryDelay')
            if v:
                return min(120.0, float(str(v).rstrip('s')))
    except (TypeError, ValueError, AttributeError):
        pass
    return 30.0


class Client:
    def __init__(self, key=None, model=None, transport=None, min_gap=None, sleep=time.sleep, max_calls=None):
        self.key = key if key is not None else os.environ.get(ENV_KEY, '')
        self.model = model or os.environ.get('BBO_GEMINI_MODEL') or DEFAULT_MODEL
        self.transport = transport or _http
        try:
            self.min_gap = float(min_gap if min_gap is not None else os.environ.get('BBO_GEMINI_MIN_GAP', MIN_GAP))
        except ValueError:
            self.min_gap = MIN_GAP
        self.sleep = sleep
        self.max_calls = max_calls
        self.calls = 0
        self.tokens = 0
        self.last = 0.0
        self.dead = None            # 碰到 fatal 錯誤 → 原因（之後都不試）
        self.ok = bool(self.key)
        self.why = '' if self.key else f'沒有金鑰（Windows 使用者環境變數 {ENV_KEY}）'

    def ask(self, prompt, images=(), schema=None, mime='image/png'):
        if not self.ok:
            raise GeminiError(self.why, fatal=True)
        if self.dead:
            raise GeminiError(self.dead, fatal=True)
        if self.max_calls is not None and self.calls >= self.max_calls:
            raise GeminiError(f'這次最多問 {self.max_calls} 次，到了', fatal=True)
        parts = [{'text': prompt}] + [{'inlineData': {'mimeType': mime, 'data': base64.b64encode(b).decode('ascii')}}
                                      for b in images]
        body = {'contents': [{'role': 'user', 'parts': parts}],
                'generationConfig': {'temperature': 0, 'responseMimeType': 'application/json'}}
        if schema:
            body['generationConfig']['responseSchema'] = schema
        url = URL.format(model=self.model)
        headers = {'x-goog-api-key': self.key}
        for attempt in range(RETRIES + 1):
            wait = self.min_gap - (time.time() - self.last)
            if wait > 0:
                self.sleep(wait)
            self.last = time.time()
            self.calls += 1
            try:
                status, resp = self.transport(url, headers, body)
            except (OSError, ValueError) as e:      # 斷線、逾時
                if attempt < RETRIES:
                    self.sleep(5.0 * (attempt + 1))
                    continue
                raise GeminiError(f'連不上 Gemini：{e}')
            if status == 200:
                return self._parse(resp)
            msg = ((resp or {}).get('error') or {}).get('message') or f'HTTP {status}'
            if status == 429:
                if attempt < RETRIES:
                    self.sleep(_retry_delay(resp))
                    continue
                self.dead = f'額度用完或太快（429）：{msg[:160]}'
                raise GeminiError(self.dead, fatal=True, status=status)
            if status in (500, 502, 503, 504) and attempt < RETRIES:
                self.sleep(5.0 * (attempt + 1))
                continue
            if status in (401, 403, 404):
                self.dead = f'HTTP {status}（金鑰或模型 {self.model} 有問題）：{msg[:160]}'
                raise GeminiError(self.dead, fatal=True, status=status)
            raise GeminiError(f'HTTP {status}：{msg[:160]}', status=status)
        raise GeminiError('重試幾次都失敗')

    def _parse(self, resp):
        um = resp.get('usageMetadata') or {}
        try:
            self.tokens += int(um.get('totalTokenCount') or 0)
        except (TypeError, ValueError):
            pass
        cands = resp.get('candidates') or []
        if not cands:
            fb = resp.get('promptFeedback') or {}
            raise GeminiError(f'沒有回答（{fb.get("blockReason") or "?"}）')
        texts = [p.get('text') for p in ((cands[0].get('content') or {}).get('parts') or [])
                 if p.get('text') and not p.get('thought')]
        if not texts:
            raise GeminiError(f'回答是空的（{cands[0].get("finishReason") or "?"}）')
        t = texts[-1].strip()
        if t.startswith('```'):
            t = t.strip('`')
            t = t[t.find('{'):] if '{' in t else t
        try:
            out = json.loads(t)
        except ValueError:
            raise GeminiError(f'回答不是 JSON：{t[:80]}')
        if not isinstance(out, dict):
            raise GeminiError('回答格式不對')
        return out
