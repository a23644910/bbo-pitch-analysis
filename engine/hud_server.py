# -*- coding: utf-8 -*-
"""
手機即時提示（v0.5）：收集器開一個小網頁伺服器，手機連同一個 Wi-Fi 打開網址就能看。
- 輪到你打擊：顯示對手現在這張投手卡的習慣（這個球數最常丟什麼、位置、可以放掉的球、你常追打的球）。
- 輪到你投球：畫面變暗，顯示「你在投球」。
- 「對手」頁（對手檔案 P3-3 第一版）：這場對面每個人以前遇過幾次、常用哪幾張卡、招牌球、第一球和兩好球後怎麼投。
- 以前的球＝比賽當下記的（all_pitches.csv）＋自己直播讀出來的（SQLite，opponents.load）；直播裡還沒接上編號的卡／人，
  比賽中第一次遇到時當下比一次名字條（opponents.VideoMatcher）。
伺服器在背景執行緒，只有手機來問的時候才整理資料；資料沒變就只回一個版本號，筆電幾乎不用多做事。
"""
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import guess
import habits
import opponents
import outcome
import paths
import predict
import watch
from report import CHASE_MARGIN, outside, reliable_loc, zone_uv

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


def _int(v):
    """球數這種可能是字串、小數的 → 整數；讀不到 None"""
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
         'g': r.get('game') or '', 'c': r.get('card') or r.get('pitcher_id') or '',
         'pl': r.get('pitcher_u') or r.get('pitcher_player') or '', 'h': r.get('batter_hand') or ''}
    if str(r.get('source', '')).startswith('video'):
        d['src'] = 'v'                    # 自己直播讀出來的
    z = zone_uv(r) if reliable_loc(r) else None
    if z:
        d['u'], d['v'] = round(z[0], 3), round(z[1], 3)
        if z[2] != 0.05:
            d['e'] = z[2]                 # 擦邊門檻（用左右打的白框時比較小）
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
        self.pit_menu = None              # PitchTracker.pit_menu：這次 TAB 讀到的球種表（收集器設；v2.0.64 預測新的卡用）
        self.game_no = 1                  # 開著連打好幾場時，現在是第幾場
        self.port = port
        self.lock = threading.Lock()
        self.v = 0
        self.boot = int(time.time() * 10) % 1000000   # 收集器重開後版本號不會跟上一場撞到
        self.key = None
        self.live = {'sb': None, 'pid': None, 'player': None, 'side': None, 'mode': '1v1'}
        self.last_opp = (None, None)      # 你在投球時，手機繼續顯示上一個對手（投手卡, 玩家）
        self.cache = (None, b'')
        self.hist = {}                    # 以前的比賽（含自己的直播）：投手卡 → 每一球
        self.hist_pl = {}                 # 玩家 → 每一球（同一個人用不同的卡）
        self.opp_rows = []                # 你打擊時的每一球（算你常追打哪種球）
        self.hist_bat = {}                # 對手打擊（你們投）：打者 → 每一球（打擊框 P3-2）
        self.last_batter = None           # 你們守備時正在打的對手
        self.matcher = None               # 直播裡還沒接上的卡／人：比賽中遇到時當下比（opponents.VideoMatcher）
        self.tried = set()
        self.opps = ([], None)            # 這場對面的玩家（[編號…], 第幾場）
        self.pred = predict.Predictor()   # 預測下一球（P4）：以前的球＋這次記到的
        self.pred_n = 0                   # 這次記到的球已經放進預測的有幾球
        self.sug = guess.Suggester()      # 建議放框（跟賽後比的「程式猜」同一個算法）
        self.hab = habits.Habits()        # 對手的配球習慣（v2.0.74：建議框、好球帶內 % 照這個調）
        self.boxsize = guess.BoxSize()    # 你的框現在多大（v2.0.76：兩好球蓋兩個角還是猜角）
        self.streak = guess.Streak()      # v2.0.85：你連續幾球框沒對到球 →「先穩住」那一行（只看這次的球）
        self.shown = {}                   # 手機上顯示過的建議（第幾球, 壞, 好）→ 記進那一球（v2.0.76）
        self.mvp = None                   # 每張卡每個球種最後怎麼跑（v2.0.43，movement.Profile）
        self.timing = None                # v2.0.77：你打哪些球種常太早按（movement.Timing）→「下一球」寫「晚點按」
        self.alias = {}                   # 比賽當下的投手卡 → 直播裡接上的編號（預測要一起算）
        self.alias_pl = {}                # 比賽當下的玩家 → 直播裡接上的編號（預測球種看「這個人用這張卡」）
        self.fam_tried = set()            # 已經找過同選手的卡的投手卡
        self._load_history()
        with open(os.path.join(HERE, 'hud_live.html'), encoding='utf-8') as f:
            self.html = f.read().encode('utf-8')
        self.httpd = None
        self.restart_requested = False    # 手機按了更新：收集器收尾後自動重開
        self.updating = False
        self._upd = (0.0, None)           # (什麼時候查的, 結果)
        self.perf = None                  # 即時效能監看（perfmon.Link，收集器設；v2.0.70「效能」頁）
        self.watching = False             # 現在在觀戰（收集器設，v2.0.81）：手機最上面寫
        self.learn = None                 # 打完的背景學習（v2.0.72，aftergame.wait）：state／step／sec／summary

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
        t0 = time.time()
        allr = opponents.load(self.db.folder, include_watch=True)
        rows = watch.own(allr)            # 自己的比賽：預測、建議框、習慣都只用這些
        seen = [r for r in allr if r.get('pitcher_side') == watch.SIDE]
        for r in seen:                    # 觀戰（v2.0.81）：兩隊的投、打都只進「這個人」的檔案
            if r.get('pitcher_u'):
                self.hist_pl.setdefault(r['pitcher_u'], []).append(r)
            if r.get('batter_u'):
                self.hist_bat.setdefault(r['batter_u'], []).append(r)
        for r in rows:
            pid = r.get('card')
            if pid:
                self.hist.setdefault(pid, []).append(r)
            pl = r.get('pitcher_u')
            if pl:
                self.hist_pl.setdefault(pl, []).append(r)
            if r.get('pitcher_side') == 'opp':
                self.opp_rows.append(r)
            elif r.get('pitcher_side') in ('me', 'mate') and r.get('batter_u'):
                self.hist_bat.setdefault(r['batter_u'], []).append(r)
        try:
            self.matcher = opponents.VideoMatcher(self.db.folder, allr) or None
        except Exception as e:
            print(f'[手機] 直播資料比對沒辦法用：{e}')
        try:   # v2.0.64：同一張卡的不同編號（以前的球已經算到組裡最小的編號）→ 比賽中出現的是別的編號也一起算
            import store
            for src, dst in store.card_merge(self.db.folder).items():
                self.alias.setdefault(src, []).append(dst)
        except Exception as e:
            print(f'[手機] 同一張卡的編號沒合成：{e}')
        family = {}
        try:   # 同一個選手的卡（名字一樣、不看年份卡色）：預測球種時資料合在一起
            import cardfamily
            family = cardfamily.update(self.db.folder)
        except Exception as e:
            print(f'[手機] 同選手的卡沒算成（照舊一張一張算）：{e}')
        srt = predict.sort_rows(rows)
        try:   # v2.0.74：預測、建議框、對手習慣一起照時間放（習慣要知道每一球投之前「本來」的機率）
            mm = None
            try:
                mm = predict.MenuModel(rows)
            except Exception as e:                # 球種表學不成不影響預測
                print(f'[預測] 球種表模型沒學成：{e}')
            self.pred = predict.Predictor(family=family, menu_model=mm)
            self.sug = guess.Suggester()
            self.hab = habits.Habits()
            for r in srt:
                habits.feed(r, self.sug, self.pred, self.hab, family)
            self.boxsize = guess.BoxSize(guess.BoxSize.median_of(r for r in srt if (guess.mybox(r) or (0, ''))[1] == 'pre'))
        except Exception as e:
            print(f'[手機] 對手習慣沒算成（照舊）：{e}')
            self.hab = habits.Habits()
            try:
                self.pred = predict.Predictor(srt, family=family)
            except Exception as e:
                print(f'[手機] 預測下一球沒辦法用：{e}')
            try:
                self.sug = guess.Suggester(srt)
            except Exception as e:
                print(f'[手機] 建議放框沒辦法用：{e}')
        try:
            import movement
            self.mvp = movement.Profile(rows)
        except Exception as e:
            print(f'[手機] 球最後怎麼跑沒算成：{e}')
        try:   # v2.0.77：被打出去的球用路線猜球種，你打哪些球種常太早按
            import movement
            movement.guess_types(rows)
            self.timing = movement.Timing(rows)
        except Exception as e:
            print(f'[手機] 揮棒時機沒算成：{e}')
        nv = sum(1 for r in rows if str(r.get('source', '')).startswith('video'))
        if nv:
            print(f'[手機] 以前的球 {len(rows)} 球（含自己直播 {nv} 球），{time.time() - t0:.1f} 秒')

    def _attach(self, kind, mid):
        """比賽當下的編號第一次出現：直播裡還沒接上的同一張卡／同一個人，那些球改算到這個編號"""
        if not mid or (kind, mid) in self.tried or self.matcher is None:
            return
        self.tried.add((kind, mid))
        try:
            keys = self.matcher.card(mid) if kind == 'P' else self.matcher.player(mid)
        except Exception as e:
            print(f'[手機] 直播資料比對失敗：{e}')
            return
        if kind == 'P' and keys:
            self.alias.setdefault(mid, []).extend(keys)
        elif keys:
            self.alias_pl.setdefault(mid, []).extend(keys)
        for key in keys:
            if kind == 'P':
                for r in self.hist.pop(key, []):
                    r['card'] = mid
                    self.hist.setdefault(mid, []).append(r)
            else:
                for r in self.hist_pl.pop(key, []):
                    r['pitcher_u'] = mid
                    self.hist_pl.setdefault(mid, []).append(r)
                for r in self.opp_rows:
                    if r.get('batter_u') == key:
                        r['batter_u'] = mid
                for r in self.hist_bat.pop(key, []):
                    r['batter_u'] = mid
                    self.hist_bat.setdefault(mid, []).append(r)
            print(f'[手機] {mid} 接上直播裡的 {key}')

    def _cards(self, pid):
        """這張卡＋直播裡接上的編號＋同選手的卡（建議框、對手習慣用）"""
        cards = [pid] + self.alias.get(pid, [])
        return cards + [d for c in cards for d in self.pred.family.get(c, ())]

    def _card_info(self, c):
        if c and ':' in c:
            sp, vid = c.split(':', 1)
            if self.matcher is not None and sp in self.matcher.folders:
                return {'bar': f'/vbar/{sp}/{vid}.png', 'name': '', 'color': '', 'video': True}
            return {'bar': '', 'name': '', 'color': '', 'video': True}
        meta = self.db.meta.get(c, {})
        return {'bar': f'/bar/{c}.png', 'name': meta.get('name') or '', 'color': meta.get('color') or ''}

    def _opponents(self, rows, gno):
        ids, g = self.opps
        if g != gno:
            return []
        out = []
        for uid in ids:
            self._attach('U', uid)
            now = [dict(r, game='now') for r in rows if r.get('pitcher_player') == uid]
            for pid in {r.get('pitcher_id') for r in now} - {None, ''}:
                self._attach('P', pid)        # 這場用的卡：直播裡同一張卡的球也算到這個編號（卡的清單才不會重複）
            d = opponents.profile(self.hist_pl.get(uid, []) + now, self._card_info)
            d.update(id=uid, img=f'/pimg/{uid}.png' if uid[:1] in ('S', 'U') else '', box=self._box(uid, rows))
            try:   # v2.0.74：這個人過門檻的配球習慣（兩場都有的先）
                d['hab'] = [{'t': h['text'], 'k': h['k'], 'n': h['n'], 'sure': h['sure'], 'z': h['key'].startswith('z:'),
                             'pct': h['pct'], 'base': h['base']}
                            for h in self.hab.found([uid] + self.alias_pl.get(uid, []))[:2]]
            except Exception as e:
                print(f'[手機] 對手習慣失敗：{e}')
            out.append(d)
        return out

    # ---- 主迴圈每一圈呼叫（很便宜：只比對幾個值）
    def _box(self, uid, rows):
        """這個對手打擊時被打出去的框（以前＋這次）"""
        now = [r for r in rows if r.get('batter_player') == uid and r.get('pitcher_side') in ('me', 'mate', watch.SIDE)]
        return opponents.box_profile(self.hist_bat.get(uid, []) + now)

    def update(self, sb, pid, team, player=None, hand=None, opps=None, batter=None):
        side = None
        mode = 'multi' if team else '1v1'
        if sb and sb.get('visible'):
            bat = sb.get('batting')
            me = (team or {}).get('me_side') if team else sb.get('me_row')
            if bat and me:
                side = 'bat' if bat == me else 'field'
        if side == 'bat' and (pid or player):
            self.last_opp = (pid or self.last_opp[0], player or self.last_opp[1])
        if side == 'field' and batter and batter != self.last_batter:
            with self.lock:
                self.last_batter = batter
                self.v += 1
        if opps and (list(opps) != self.opps[0] or self.opps[1] != self.game_no):
            with self.lock:
                self.opps = (list(opps), self.game_no)
                self.v += 1
        s = sb or {}
        real = outcome.carry_now(self.rows[-1] if self.rows else None, s, pid, batter)
        if real:                          # 打席中途換投手：記分板先寫 0-0，投完一球才接回來（v2.0.82）→ 手機、預測、建議框用真的球數
            s = dict(s, balls=real[0], strikes=real[1])
        key = (s.get('inning'), s.get('half'), s.get('balls'), s.get('strikes'), s.get('outs'),
               s.get('batting'), s.get('score_away'), s.get('score_home'), pid, player, side, mode, hand, self.game_no, len(self.rows), self.watching)
        if key != self.key:
            with self.lock:
                self.key = key
                self.live = {'sb': dict(s) if s else None, 'pid': pid, 'player': player, 'side': side, 'mode': mode,
                             'hand': hand}
                self.v += 1

    # ---- 手機來問的時候才整理
    def set_learn(self, d):
        """打完的背景學習狀態（aftergame.Printer 每秒給）：換步驟、結束才換版本號（秒數手機自己往上加）"""
        with self.lock:
            old = self.learn or {}
            self.learn = dict(d)
            if (old.get('state'), old.get('step'), old.get('summary')) != (d.get('state'), d.get('step'), d.get('summary')):
                self.v += 1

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
        self._attach('P', pid)
        self._attach('U', player)
        sb = live['sb'] or {}
        out = {'v': f'{self.boot}.{v}', 'side': live['side'], 'mode': live['mode'], 'hand': live.get('hand'),
               'sb': {k: sb.get(k) for k in ('inning', 'half', 'balls', 'strikes', 'outs', 'score_away',
                                             'score_home', 'batting', 'weather', 'wind_kind', 'wind_speed')} if sb else None,
               'game_n': len(rows), 'pitcher': None, 'player': None, 'pitches': [], 'recent': [], 'chase': [],
               'learn': dict(self.learn) if self.learn else None, 'watch': bool(self.watching)}
        gno = str(self.game_no)
        mine_rows = [r for r in rows
                     if (pid and r.get('pitcher_id') == pid and (self.watching or r.get('pitcher_side') != watch.SIDE))
                     or (player and r.get('pitcher_player') == player)]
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
        out['opps'] = self._opponents(rows, self.game_no)
        b = self.last_batter
        if b:   # 你們守備時正在打的對手：他的框（P3-4 打者頁）
            self._attach('U', b)
            mine = self.hist_bat.get(b, []) + [r for r in rows if r.get('batter_player') == b and r.get('pitcher_side') in ('me', 'mate', watch.SIDE)]
            out['batter'] = {'id': b, 'img': f'/pimg/{b}.png' if b[:1] in ('S', 'U') else '', 'box': self._box(b, rows),
                             'eye': opponents.eye_profile(mine)}
        try:   # 預測下一球（P4）：這張卡在這個球數群會丟什麼、好球帶內的機率
            for i, r in enumerate(rows[self.pred_n:], self.pred_n):
                if r.get('pitcher_side') == watch.SIDE:
                    continue                # 觀戰的球：不拿去預測、建議框、習慣（v2.0.81）
                c = r.get('pitcher_id')
                habits.feed(r, self.sug, self.pred, self.hab, self.pred.family, cards=self._cards(c) if c else None)
                self.boxsize.feed(r)
                try:
                    self.streak.feed(r)
                except Exception as e:
                    print(f'[手機] 連續沒對到沒算成：{e}')
                shown = self.shown.get((i, _int(r.get('balls')), _int(r.get('strikes'))))
                if shown and not r.get('sug_box'):     # 這一球投之前手機上顯示的建議（手機有開才有）
                    r.update(shown)
                if self.mvp is not None:
                    self.mvp.add(r)
                if self.timing is not None:
                    self.timing.add(r)
            self.pred_n = len(rows)
            if pid and pid not in self.fam_tried:      # 這次第一次出現的卡：當下找同一個選手的卡（一張約 0.3 秒，只做一次）
                self.fam_tried.add(pid)
                if pid not in self.pred.family:
                    try:
                        import cardfamily
                        nbs = cardfamily.neighbors(pid, self.db.folder)
                        if nbs:
                            self.pred.family[pid] = nbs
                            print(f'[手機] {pid} 跟 {len(nbs)} 張同一個選手的卡一起算')
                    except Exception as e:
                        print(f'[手機] 找同選手的卡失敗：{e}')
            if pid and sb.get('balls') is not None and sb.get('strikes') is not None:
                menu = None
                if self.pit_menu and self.pit_menu.get(pid):     # 這次按 TAB 讀到的球種表（沒有就用以前紀錄裡的）
                    import tabcards
                    menu = tabcards.parse_menu(tabcards.menu_vote(self.pit_menu[pid])) or None
                out['pred'] = self.pred.predict([pid] + self.alias.get(pid, []), sb.get('balls'), sb.get('strikes'),
                                                [player] + self.alias_pl.get(player, []) if player else [], menu=menu)
                pr = out['pred']
                if pr and pr.get('mix') and self.mvp is not None:   # 下一球那個球種最後轉多少（這張卡＋直播別名＋同選手的卡；慢～快）
                    cards = [pid] + self.alias.get(pid, [])
                    pr['move'] = self.mvp.text(cards, pr['mix'][0][0], short=True) or \
                        self.mvp.text(cards + [d for c in cards for d in self.pred.family.get(c, ())], pr['mix'][0][0], short=True) or ''
                if pr and pr.get('mix') and self.timing is not None:   # v2.0.77：下一球（或第二可能、≥25%）是你常太早按的球種
                    for i, (k, pct) in enumerate(pr['mix'][:2]):
                        tp = self.timing.tip(k)
                        if tp and (i == 0 or pct >= 25):
                            pr['late'] = {'k': k, 'first': i == 0, 'kind': tp['k'], 'text': self.timing.text(k)}
                            break
                if pr is not None:   # 這個人用這張卡這場投到第幾球（體力：31 球以後轉得少一點，v2.0.44）
                    gno = str(self.game_no)
                    pr['pn'] = 1 + sum(1 for r in rows if str(r.get('game_no') or '1') == gno and r.get('pitcher_id') == pid
                                       and (not player or (r.get('pitcher_player') or player) == player))
        except Exception as e:
            print(f'[手機] 預測下一球失敗：{e}')
        if live['side'] == 'bat' and not self.watching and self.streak.game in (None, f'live{gno}'):
            out['streak'] = self.streak.tip(sb.get('strikes'))     # v2.0.85：連續沒對到 → 先穩住、別追
        try:   # 建議放框：這張卡（＋同選手的卡）在這個球數群最常來的那一格，再照這個人的配球習慣調（v2.0.74）
            if pid and sb.get('balls') is not None and sb.get('strikes') is not None:
                cards = self._cards(pid)
                pls = ([player] + self.alias_pl.get(player, [])) if player else ['card:' + pid]
                ctx = self.hab.ctx_next(f'live{gno}', sb.get('inning'), sb.get('half'), sb.get('balls'), sb.get('strikes'),
                                        [k for k in (player, 'card:' + pid) if k])
                size, _ = self.boxsize.size(f'live{gno}', sb.get('inning'), sb.get('half'), sb.get('balls'), sb.get('strikes'))
                out['box'] = self.sug.suggest(cards, sb.get('balls'), sb.get('strikes'), live.get('hand'),
                                              habits=self.hab, players=pls, ctx=ctx, size=size)
                pr = out.get('pred')
                p0 = self.pred.zone_p(cards, sb.get('balls'), sb.get('strikes'))
                if pr is not None and p0 is not None:     # 好球帶內 %：這個人整體、兩好球前後、上一球之後
                    p1, zw = self.hab.zone(p0, pls, ctx, predict.group(sb.get('balls'), sb.get('strikes')))
                    pr['zone_base'], pr['zone_in'] = round(p0 * 100), round(p1 * 100)
                    if zw:
                        pr['zone_why'] = {'text': zw['text'], 'pct': zw['pct'], 'n': zw['n'], 'sure': zw['sure']}
        except Exception as e:
            print(f'[手機] 建議放框失敗：{e}')
        try:   # v2.0.76：記下這個狀態手機上顯示的建議（下一球記好之後寫進那一球，賽後比「照著放 vs 沒照」）
            B, pr = out.get('box'), out.get('pred') or {}
            if B and sb.get('balls') is not None and sb.get('strikes') is not None:
                self.shown[(len(rows), _int(sb.get('balls')), _int(sb.get('strikes')))] = {
                    'sug_box': B.get('name') or '', 'sug_mode': B.get('mode') or 'guess', 'sug_pct': B.get('pct', ''),
                    'sug_cover': '+'.join(B.get('cover') or []), 'sug_why': (B.get('why') or {}).get('text', ''),
                    'sug_zone': pr.get('zone_in', '')}
                if len(self.shown) > 40:
                    for k in sorted(self.shown)[:-20]:
                        del self.shown[k]
        except Exception as e:
            print(f'[手機] 記建議失敗：{e}')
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
                    if path == '/perf':        # 幀數、網路、揮棒順不順（監看程式每秒一份，這裡只是轉交）
                        body = hud.perf.state() if hud.perf is not None else \
                            '{"off":1,"why":"這台沒有開效能監看"}'.encode('utf-8')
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
                    if path.startswith('/vbar/') and path.endswith('.png') and hud.matcher is not None:
                        parts = path.split('/')          # /vbar/<space>/<編號>.png：直播裡還沒接上的卡
                        if len(parts) == 4 and parts[2] in hud.matcher.folders and parts[3][:-4].replace('P', '').isdigit():
                            p = os.path.join(hud.matcher.folders[parts[2]], 'pitchers', f'{parts[3][:-4]}_bar.png')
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
                    if self.path == '/perf/cmd':
                        ok = False           # 要有自己的標頭：別的網頁沒辦法偷偷叫你的手機按（瀏覽器會先擋）
                        n = int(self.headers.get('Content-Length') or 0)
                        raw = self.rfile.read(n) if 0 < n <= 200 else b''
                        if self.headers.get('X-BBO') == '1' and hud.perf is not None:
                            try:
                                ok = hud.perf.command(json.loads(raw))
                            except ValueError:
                                pass
                        return self._send(200, json.dumps({'ok': ok}).encode(), 'application/json')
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
