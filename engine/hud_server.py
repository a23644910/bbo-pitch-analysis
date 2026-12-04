# -*- coding: utf-8 -*-
"""
手機即時提示（v0.5）：收集器開一個小網頁伺服器，手機連同一個 Wi-Fi 打開網址就能看。
- 輪到你打擊：顯示對手現在這張投手卡的習慣（這個球數最常丟什麼、位置、可以放掉的球、你常追打的球）。
- 輪到你投球：畫面變暗，顯示「你在投球」。
伺服器在背景執行緒，只有手機來問的時候才整理資料；資料沒變就只回一個版本號，筆電幾乎不用多做事。
"""
import csv
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import paths
from report import CHASE_MARGIN, outside, reliable_loc

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORT = 8765


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _plain(o):
    """numpy 的數字（記分板讀出來的燈號數）轉成一般數字"""
    return o.item() if hasattr(o, 'item') else str(o)


def compact(r):
    """一球 → 手機用的精簡格式"""
    d = {'b': _i(r.get('balls')), 's': _i(r.get('strikes')), 'k': r.get('pitch') or '',
         'r': r.get('result') or '', 'sp': r.get('speed') or '', 'cell': r.get('cell') or '',
         'g': r.get('game') or '', 'c': r.get('pitcher_id') or '', 'pl': r.get('pitcher_player') or '',
         'h': r.get('batter_hand') or ''}
    if reliable_loc(r):
        d['u'], d['v'] = round(_f(r['zone_u']), 3), round(_f(r['zone_v']), 3)
    return d


def lan_ips():
    """筆電在區網的 IP（手機要連的那個）。第一個最可能是對的。"""
    ips = []
    for target in ('192.168.0.1', '10.0.0.1', '172.16.0.1'):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((target, 80))          # UDP connect 不會真的送封包，只是讓系統選網卡
            ip = s.getsockname()[0]
            s.close()
            if ip not in ips and not ip.startswith('127.'):
                ips.append(ip)
        except OSError:
            pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in ips and not ip.startswith('127.'):
                ips.append(ip)
    except OSError:
        pass
    return ips


class HudServer:
    def __init__(self, db, rows, port=DEFAULT_PORT):
        self.db = db                      # PitcherDB（投手卡的名字條圖、卡色）
        self.rows = rows                  # PitchTracker.rows：這次開著記到的每一球（一直在變長）
        self.game_no = 1                  # 開著連打好幾場時，現在是第幾場
        self.port = port
        self.lock = threading.Lock()
        self.v = 0
        self.boot = int(time.time() * 10) % 1000000   # 收集器重開後版本號不會跟上一場撞到
        self.key = None
        self.live = {'sb': None, 'pid': None, 'player': None, 'side': None, 'mode': '1v1'}
        self.last_opp = (None, None)      # 你在投球時，手機繼續顯示上一個對手（投手卡, 玩家）
        self.cache = (None, b'')
        self.hist = {}                    # 資料庫裡以前的比賽：投手卡 → 每一球
        self.hist_pl = {}                 # 玩家 → 每一球（同一個人用不同的卡）
        self.opp_rows = []                # 你打擊時的每一球（算你常追打哪種球）
        self._load_history()
        with open(os.path.join(HERE, 'hud_live.html'), encoding='utf-8') as f:
            self.html = f.read().encode('utf-8')
        self.httpd = None
        self.restart_requested = False    # 手機按了更新：收集器收尾後自動重開
        self.updating = False
        self._upd = (0.0, None)           # (什麼時候查的, 結果)

    # ---- 一鍵更新（tools\\updater.py，從 GitHub 下載，data\\ 不會動）
    def _updater(self):
        import sys
        tools = os.path.join(paths.ROOT, 'tools')
        if tools not in sys.path:
            sys.path.insert(0, tools)
        import updater
        return updater

    def update_info(self):
        t, info = self._upd
        if info is None or time.time() - t > 600:
            try:
                info = self._updater().check()
            except Exception as e:
                info = {'local': paths.version(), 'available': False, 'reachable': False, 'error': str(e)}
            self._upd = (time.time(), info)
        return dict(info, local=paths.version(), updating=self.updating, restarting=self.restart_requested)

    def apply_update(self):
        if self.updating or self.restart_requested:
            return {'ok': False, 'log': ['已經在更新了']}
        self.updating = True
        log = []
        try:
            ok = self._updater().apply_update(log.append)
        except Exception as e:
            ok = False
            log.append(f'更新失敗：{e}')
        finally:
            self.updating = False
        if ok:
            self.restart_requested = True
            self._upd = (0.0, None)
        return {'ok': ok, 'log': log}

    def _load_history(self):
        p = os.path.join(self.db.folder, 'all_pitches.csv')
        if not os.path.exists(p):
            return
        with open(p, encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                pid = r.get('pitcher_id')
                if pid:
                    self.hist.setdefault(pid, []).append(r)
                pl = r.get('pitcher_player')
                if pl:
                    self.hist_pl.setdefault(pl, []).append(r)
                if r.get('pitcher_side') == 'opp':
                    self.opp_rows.append(r)

    # ---- 主迴圈每一圈呼叫（很便宜：只比對幾個值）
    def update(self, sb, pid, team, player=None, hand=None):
        side = None
        mode = 'multi' if team else '1v1'
        if sb and sb.get('visible'):
            bat = sb.get('batting')
            me = (team or {}).get('me_side') if team else sb.get('me_row')
            if bat and me:
                side = 'bat' if bat == me else 'field'
        if side == 'bat' and (pid or player):
            self.last_opp = (pid or self.last_opp[0], player or self.last_opp[1])
        s = sb or {}
        key = (s.get('inning'), s.get('half'), s.get('balls'), s.get('strikes'), s.get('outs'),
               s.get('batting'), s.get('score_away'), s.get('score_home'), pid, player, side, mode, hand, self.game_no, len(self.rows))
        if key != self.key:
            with self.lock:
                self.key = key
                self.live = {'sb': dict(s) if s else None, 'pid': pid, 'player': player, 'side': side, 'mode': mode,
                             'hand': hand}
                self.v += 1

    # ---- 手機來問的時候才整理
    def _payload(self):
        with self.lock:
            v, live, last_opp = self.v, dict(self.live), self.last_opp
        if self.cache[0] == v:
            return self.cache[1]
        rows = list(self.rows)
        if live['side'] == 'field' or (live['pid'] is None and live['player'] is None):
            pid, player = last_opp
        else:
            pid, player = live['pid'], live['player']
            if pid is None:
                pid = last_opp[0] if last_opp[1] == player else None
        sb = live['sb'] or {}
        out = {'v': f'{self.boot}.{v}', 'side': live['side'], 'mode': live['mode'], 'hand': live.get('hand'),
               'sb': {k: sb.get(k) for k in ('inning', 'half', 'balls', 'strikes', 'outs', 'score_away',
                                             'score_home', 'batting', 'weather', 'wind_kind', 'wind_speed')} if sb else None,
               'game_n': len(rows), 'pitcher': None, 'player': None, 'pitches': [], 'recent': [], 'chase': []}
        gno = str(self.game_no)
        mine_rows = [r for r in rows
                     if (pid and r.get('pitcher_id') == pid) or (player and r.get('pitcher_player') == player)]
        now_rows = [dict(r, game='now') for r in mine_rows if str(r.get('game_no') or '1') == gno]
        earlier = [dict(r, game=f"s{r.get('game_no')}") for r in mine_rows if str(r.get('game_no') or '1') != gno]
        past, seen = list(earlier), set()
        for r in (self.hist.get(pid, []) if pid else []) + (self.hist_pl.get(player, []) if player else []):
            if id(r) not in seen:
                seen.add(id(r))
                past.append(r)
        if pid:
            meta = self.db.meta.get(pid, {})
            out['pitcher'] = {'pid': pid, 'name': meta.get('name') or '', 'color': meta.get('color') or '',
                              'bar': f'/bar/{pid}.png'}
        if player:
            out['player'] = {'id': player, 'img': f'/pimg/{player}.png'}
        out['pitches'] = [compact(r) for r in past + now_rows if r.get('result') in ('STRIKE', 'BALL', 'CONTACT')]
        out['game_n'] = sum(1 for r in rows if str(r.get('game_no') or '1') == gno)
        cur = [r for r in now_rows if (not pid or r.get('pitcher_id') == pid) and (not player or r.get('pitcher_player') == player)]
        out['recent'] = [compact(r) for r in cur[-8:]][::-1]
        # 你常追打：這張卡／這個人會丟的球種，你（面對所有對手）好球帶外揮空的比例
        kinds = {p['k'] for p in out['pitches'] if p['k']}
        mine = self.opp_rows + [r for r in rows if r.get('pitcher_side') == 'opp']
        by = {}
        for r in mine:
            k = r.get('pitch')
            if k not in kinds or r.get('result') not in ('STRIKE', 'BALL'):
                continue
            if not outside(r, CHASE_MARGIN):
                continue
            n, c = by.get(k, (0, 0))
            by[k] = (n + 1, c + (r.get('result') == 'STRIKE'))
        out['chase'] = [{'k': k, 'n': n, 'c': c} for k, (n, c) in by.items() if n >= 3 and c / n >= 0.3]
        out['chase'].sort(key=lambda x: -x['c'] / x['n'])
        data = json.dumps(out, ensure_ascii=False, default=_plain).encode('utf-8')
        self.cache = (v, data)
        return data

    def start(self):
        hud = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype):
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path, _, q = self.path.partition('?')
                try:
                    if path in ('/', '/index.html'):
                        return self._send(200, hud.html, 'text/html; charset=utf-8')
                    if path == '/update':
                        body = json.dumps(hud.update_info(), ensure_ascii=False).encode('utf-8')
                        return self._send(200, body, 'application/json; charset=utf-8')
                    if path == '/state':
                        have = dict(x.split('=', 1) for x in q.split('&') if '=' in x).get('v')
                        if have is not None and have == f'{hud.boot}.{hud.v}':
                            return self._send(200, b'{"same":1}', 'application/json')
                        return self._send(200, hud._payload(), 'application/json; charset=utf-8')
                    if path.startswith('/pimg/') and path.endswith('.png'):
                        plid = os.path.basename(path)[:-4]
                        if plid[:1] in ('S', 'U') and plid[1:].isdigit():
                            sub = 'players1v1' if plid[0] == 'S' else 'players'
                            p = os.path.join(hud.db.folder, sub, 'pitchers', f'{plid}_bar.png')
                            if os.path.exists(p):
                                with open(p, 'rb') as f:
                                    return self._send(200, f.read(), 'image/png')
                    if path.startswith('/bar/') and path.endswith('.png'):
                        pid = os.path.basename(path)[:-4]
                        if pid.replace('P', '').isdigit():
                            p = os.path.join(hud.db.folder, 'pitchers', f'{pid}_bar.png')
                            if os.path.exists(p):
                                with open(p, 'rb') as f:
                                    return self._send(200, f.read(), 'image/png')
                    self._send(404, b'not found', 'text/plain')
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def do_POST(self):
                try:
                    if self.path == '/update/apply':
                        body = json.dumps(hud.apply_update(), ensure_ascii=False).encode('utf-8')
                        return self._send(200, body, 'application/json; charset=utf-8')
                    self._send(404, b'not found', 'text/plain')
                except (BrokenPipeError, ConnectionResetError):
                    pass

        for port in range(self.port, self.port + 10):
            try:
                self.httpd = ThreadingHTTPServer(('0.0.0.0', port), H)
                self.port = port
                break
            except OSError:
                continue
        if self.httpd is None:
            return None
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True, name='hud').start()
        return self.port

    def stop(self):
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
