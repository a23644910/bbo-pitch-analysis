# -*- coding: utf-8 -*-
"""即時效能監看用的 Windows 功能（v2.0.70）：全部用 ctypes，不用另外裝套件；非 Windows 時每個函式都回傳空的（測試可以 import）。

- 只「讀」系統資訊：程式清單、CPU、網路、顯示卡、記憶體。**不開遊戲程式的記憶體、不注入、不掛勾子**，
  對遊戲程式只用 PROCESS_QUERY_LIMITED_INFORMATION（跟工作管理員看 CPU 一樣）。
- 唯一會改的是「別的程式」的優先順序（perf_guard.py），收尾會改回來。
"""
import ctypes
import os
import socket
import struct
import sys
import time

IS_WIN = sys.platform.startswith('win')
if IS_WIN:
    from ctypes import wintypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    iph = ctypes.WinDLL('iphlpapi')
    ntdll = ctypes.WinDLL('ntdll')
    u32 = ctypes.WinDLL('user32')
    HANDLE, DWORD = wintypes.HANDLE, wintypes.DWORD
    k32.OpenProcess.restype = HANDLE
    k32.OpenProcess.argtypes = (DWORD, wintypes.BOOL, DWORD)
    k32.CloseHandle.argtypes = (HANDLE,)
    k32.CreateToolhelp32Snapshot.restype = HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = (DWORD, DWORD)
    k32.GetPriorityClass.argtypes = (HANDLE,)
    k32.SetPriorityClass.argtypes = (HANDLE, DWORD)
    k32.QueryFullProcessImageNameW.argtypes = (HANDLE, DWORD, wintypes.LPWSTR, ctypes.POINTER(DWORD))
    k32.ProcessIdToSessionId.argtypes = (DWORD, ctypes.POINTER(DWORD))

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [('dwSize', DWORD), ('cntUsage', DWORD), ('pid', DWORD), ('heap', ctypes.c_void_p), ('module', DWORD),
                    ('threads', DWORD), ('ppid', DWORD), ('base', ctypes.c_long), ('flags', DWORD), ('exe', ctypes.c_wchar * 260)]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = (HANDLE, ctypes.POINTER(PROCESSENTRY32W))

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ('ro', 'wo', 'oo', 'rb', 'wb', 'ob')]
    k32.GetProcessIoCounters.argtypes = (HANDLE, ctypes.POINTER(IO_COUNTERS))
    _FT = wintypes.FILETIME
    k32.GetProcessTimes.argtypes = (HANDLE,) + (ctypes.POINTER(_FT),) * 4

QUERY, SET_INFO = 0x1000, 0x0200
IDLE, BELOW_NORMAL, NORMAL, ABOVE_NORMAL, HIGH = 0x40, 0x4000, 0x20, 0x8000, 0x80


# ---------------------------------------------------------------- 時間
def qpc_freq():
    """QueryPerformanceCounter 一秒幾下（PresentMon 的 TimeInQPC ÷ 這個 ＝ time.perf_counter()）"""
    if not IS_WIN:
        return 1e9
    f = ctypes.c_longlong()
    k32.QueryPerformanceFrequency(ctypes.byref(f))
    return float(f.value or 1)


# ---------------------------------------------------------------- 程式清單、CPU
def _ft(f):
    return (f.dwHighDateTime << 32 | f.dwLowDateTime) / 1e7


def processes():
    """[(pid, 上一層 pid, 程式名稱)]"""
    if not IS_WIN:
        return []
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    out, e = [], PROCESSENTRY32W()
    e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        out.append((e.pid, e.ppid, e.exe))
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return out


def session_of(pid):
    s = DWORD()
    return s.value if k32.ProcessIdToSessionId(pid, ctypes.byref(s)) else None


def exe_path(h):
    buf, n = ctypes.create_unicode_buffer(1024), DWORD(1024)
    return buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)) else ''


class Open:
    """with Open(pid) as h：開不了（權限、已經關了）h 是 None"""

    def __init__(self, pid, access=QUERY):
        self.pid, self.access, self.h = pid, access, None

    def __enter__(self):
        self.h = k32.OpenProcess(self.access, False, int(self.pid)) if IS_WIN and self.pid else None
        return self.h or None

    def __exit__(self, *a):
        if self.h:
            k32.CloseHandle(self.h)


def times_of(h):
    """(開始時間, CPU 秒)；開始時間拿來確認 pid 沒被別的程式重用"""
    c, e, kt, ut = (_FT() for _ in range(4))
    if not k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kt), ctypes.byref(ut)):
        return None
    return round(_ft(c), 3), _ft(kt) + _ft(ut)


class CpuMeter:
    """每隔幾秒 sample() 一次 → 整台 CPU %、每個程式用了整台的幾 %、讀寫量"""

    def __init__(self):
        self.prev = None
        self.ncpu = os.cpu_count() or 1

    def _read(self):
        procs = {}
        for pid, ppid, name in processes():
            with Open(pid) as h:
                if h is None:
                    continue
                t = times_of(h)
                if t is None:
                    continue
                io = IO_COUNTERS()
                b = (io.rb + io.wb + io.ob) if k32.GetProcessIoCounters(h, ctypes.byref(io)) else 0
                procs[pid] = (name, ppid, t[0], t[1], b)
        i, kt, ut = (_FT() for _ in range(3))
        k32.GetSystemTimes(ctypes.byref(i), ctypes.byref(kt), ctypes.byref(ut))
        tot = _ft(kt) + _ft(ut)
        return time.perf_counter(), procs, tot - _ft(i), tot

    def sample(self):
        if not IS_WIN:
            return None
        now = self._read()
        prev, self.prev = self.prev, now
        if prev is None or now[0] - prev[0] < 0.05:
            return None
        wall = now[0] - prev[0]
        out = {}
        for pid, (name, ppid, ct, cpu, io) in now[1].items():
            p = prev[1].get(pid)
            if p and p[2] == ct:
                out[pid] = {'name': name, 'ppid': ppid, 'cpu': max(0.0, cpu - p[3]) / wall / self.ncpu * 100,
                            'io': max(0, io - p[4]) / wall}
        dt = now[3] - prev[3]
        return {'total': (now[2] - prev[2]) / dt * 100 if dt > 0 else None, 'procs': out}


# ---------------------------------------------------------------- 優先順序（perf_guard 用）
class _PT(ctypes.Structure):
    _fields_ = [('Version', ctypes.c_ulong), ('ControlMask', ctypes.c_ulong), ('StateMask', ctypes.c_ulong)]


def get_priority(pid):
    """(優先順序, 讀寫優先順序, 開始時間, 路徑)；開不了 None"""
    with Open(pid) as h:
        if h is None:
            return None
        pr = k32.GetPriorityClass(h)
        t = times_of(h)
        if not pr or t is None:
            return None
        io, n = ctypes.c_ulong(), ctypes.c_ulong()
        ok = ntdll.NtQueryInformationProcess(HANDLE(h), 33, ctypes.byref(io), 4, ctypes.byref(n)) == 0
        return pr, (io.value if ok else None), t[0], exe_path(h)


def set_priority(pid, priority, io=None, eco=None, created=None):
    """改一個程式的優先順序；created：開始時間要一樣才改（pid 沒被重用）。回傳有沒有成功"""
    with Open(pid, QUERY | SET_INFO) as h:
        if h is None:
            return False
        if created is not None:
            t = times_of(h)
            if t is None or abs(t[0] - created) > 0.01:
                return False
        ok = bool(k32.SetPriorityClass(h, priority))
        if io is not None:
            v = ctypes.c_ulong(io)
            ntdll.NtSetInformationProcess(HANDLE(h), 33, ctypes.byref(v), 4)
        if eco is not None:         # Windows 的「效率模式」：讓它跑在省電的頻率，不跟遊戲搶
            st = _PT(1, 1 if eco else 0, 1 if eco else 0)
            try:
                k32.SetProcessInformation(HANDLE(h), 4, ctypes.byref(st), ctypes.sizeof(st))
            except AttributeError:
                pass
        return ok


# ---------------------------------------------------------------- 網路：ping、路由、網卡、遊戲的連線
def ip_int(s):
    return struct.unpack('<L', socket.inet_aton(s))[0]


def ip_str(n):
    return socket.inet_ntoa(struct.pack('<L', n & 0xFFFFFFFF))


class Pinger:
    """ICMP ping（iphlpapi，不用管理員）。ping() → 毫秒；沒回應 None"""

    def __init__(self, addr, timeout=1000):
        self.addr, self.timeout = addr, timeout
        iph.IcmpCreateFile.restype = HANDLE
        iph.IcmpSendEcho.argtypes = (HANDLE, DWORD, ctypes.c_void_p, wintypes.WORD, ctypes.c_void_p, ctypes.c_void_p, DWORD, DWORD)
        self.h = iph.IcmpCreateFile()
        self.n = ip_int(addr)

    def ping(self):
        data = b'bbo-perf'
        buf = ctypes.create_string_buffer(256)
        t = time.perf_counter()
        n = iph.IcmpSendEcho(self.h, self.n, data, len(data), None, buf, len(buf), self.timeout)
        el = (time.perf_counter() - t) * 1000
        if not n:
            return None
        _, status, rtt = struct.unpack_from('<LLL', buf.raw, 0)
        if status != 0:
            return None
        return float(rtt) if rtt >= 2 else min(el, 2.0)      # 系統回報只到 1 ms；很快的用自己量的

    def close(self):
        iph.IcmpCloseHandle(HANDLE(self.h))


def route(dest='8.8.8.8'):
    """往外網走哪一張網卡：(閘道 IP 或 None, 網卡編號)"""
    if not IS_WIN:
        return None, None
    row = (DWORD * 14)()
    if iph.GetBestRoute(ip_int(dest), 0, ctypes.byref(row)) != 0:
        return None, None
    gw = ip_str(row[3])
    return (None if gw == '0.0.0.0' else gw), row[4]


if IS_WIN:
    class GUID(ctypes.Structure):
        _fields_ = [('a', DWORD), ('b', wintypes.WORD), ('c', wintypes.WORD), ('d', ctypes.c_ubyte * 8)]

    class MIB_IF_ROW2(ctypes.Structure):
        _fields_ = [('Luid', ctypes.c_ulonglong), ('Index', DWORD), ('Guid', GUID), ('Alias', ctypes.c_wchar * 257),
                    ('Description', ctypes.c_wchar * 257), ('PhysLen', DWORD), ('Phys', ctypes.c_ubyte * 32),
                    ('PermPhys', ctypes.c_ubyte * 32), ('Mtu', DWORD), ('Type', DWORD), ('Tunnel', DWORD), ('Media', DWORD),
                    ('PhysMedium', DWORD), ('Access', DWORD), ('Direction', DWORD), ('Flags', ctypes.c_ubyte), ('Oper', DWORD),
                    ('Admin', DWORD), ('Connect', DWORD), ('Network', GUID), ('ConnType', DWORD),
                    ('TxLink', ctypes.c_ulonglong), ('RxLink', ctypes.c_ulonglong)] + \
                   [(n, ctypes.c_ulonglong) for n in (
                       'InOctets', 'InUcast', 'InNUcast', 'InDiscards', 'InErrors', 'InUnknown', 'InUcastOctets', 'InMcastOctets',
                       'InBcastOctets', 'OutOctets', 'OutUcast', 'OutNUcast', 'OutDiscards', 'OutErrors', 'OutUcastOctets',
                       'OutMcastOctets', 'OutBcastOctets', 'OutQLen')]


def net_if(index):
    """網卡：{'wifi', 'name', 'rx', 'tx'（連線速率 Mbps）, 'in', 'out'（累計 byte）, 'err', 'guid'}"""
    if not IS_WIN or index is None:
        return None
    r = MIB_IF_ROW2()
    r.Index = index
    if iph.GetIfEntry2(ctypes.byref(r)) != 0:
        return None
    big = 1 << 62
    return {'wifi': r.Type == 71, 'name': r.Description, 'rx': r.RxLink / 1e6 if r.RxLink < big else None,
            'tx': r.TxLink / 1e6 if r.TxLink < big else None, 'in': r.InOctets, 'out': r.OutOctets,
            'err': r.InErrors + r.OutErrors + r.InDiscards + r.OutDiscards, 'guid': r.Guid}


class Wifi:
    """Wi-Fi 訊號、頻段（wlanapi；Windows 11 新版關掉「位置」時讀不到，回傳 None）"""

    def __init__(self):
        self.h = None
        try:
            self.lib = ctypes.WinDLL('wlanapi')
            h, v = HANDLE(), DWORD()
            if self.lib.WlanOpenHandle(2, None, ctypes.byref(v), ctypes.byref(h)) == 0:
                self.h = h
        except Exception:
            self.h = None

    def _query(self, guid, op):
        n, p = DWORD(), ctypes.c_void_p()
        if self.lib.WlanQueryInterface(self.h, ctypes.byref(guid), op, None, ctypes.byref(n), ctypes.byref(p), None) != 0:
            return None
        raw = ctypes.string_at(p, n.value)
        self.lib.WlanFreeMemory(p)
        return raw

    def read(self, guid):
        if self.h is None or guid is None:
            return None
        try:
            raw = self._query(guid, 7)               # 目前的連線
            if not raw or len(raw) < 588:
                return None
            sig, rx, tx = struct.unpack_from('<LLL', raw, 576)
            ch = self._query(guid, 8)                # 頻道
            ch = struct.unpack_from('<L', ch)[0] if ch and len(ch) >= 4 else None
            return {'sig': sig if sig <= 100 else None, 'band': None if not ch else ('2.4G' if ch <= 14 else '5G')}
        except Exception:
            return None


class TCPROW(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulong) for n in ('state', 'laddr', 'lport', 'raddr', 'rport')]


class PATH_ROD(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulong) for n in (
        'FastRetran', 'Timeouts', 'SubsequentTimeouts', 'CurTimeoutCount', 'AbruptTimeouts', 'PktsRetrans', 'BytesRetrans',
        'DupAcksIn', 'SacksRcvd', 'SackBlocksRcvd', 'CongSignals', 'PreCongSumCwnd', 'PreCongSumRtt', 'PostCongSumRtt',
        'PostCongCountRtt', 'EcnSignals', 'EceRcvd', 'SendStall', 'QuenchRcvd', 'RetranThresh', 'SndDupAckEpisodes',
        'SumBytesReordered', 'NonRecovDa', 'NonRecovDaEpisodes', 'AckAfterFr', 'DsackDups', 'SampleRtt', 'SmoothedRtt', 'RttVar',
        'MaxRtt', 'MinRtt', 'SumRtt', 'CountRtt', 'CurRto', 'MaxRto', 'MinRto', 'CurMss', 'MaxMss', 'MinMss', 'SpuriousRto')]


class DATA_ROD(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ('BytesOut', 'SegsOut', 'BytesIn', 'SegsIn', 'TotSegsOut', 'TotSegsIn')] + \
               [(n, ctypes.c_ulong) for n in ('SoftErrors', 'SoftErrorReason', 'SndUna', 'SndNxt', 'SndMax')] + \
               [('ThruAcked', ctypes.c_ulonglong), ('RcvNxt', ctypes.c_ulong), ('ThruRecv', ctypes.c_ulonglong)]


def _pids(pid):
    return {pid} if isinstance(pid, int) else set(pid or ())


def tcp_rows(pid):
    """這個程式（或這幾個程式，2.0.73）連到外面的 TCP 連線 [TCPROW]（不含本機）；每一條的 .owner＝哪個程式"""
    want = _pids(pid)
    if not IS_WIN or not want:
        return []
    n = DWORD(0)
    iph.GetExtendedTcpTable(None, ctypes.byref(n), False, 2, 4, 0)
    buf = ctypes.create_string_buffer(n.value + 4096)
    n.value = len(buf)
    if iph.GetExtendedTcpTable(buf, ctypes.byref(n), False, 2, 4, 0) != 0:
        return []
    cnt = struct.unpack_from('<L', buf.raw, 0)[0]
    out = []
    for i in range(cnt):
        st, la, lp, ra, rp, p = struct.unpack_from('<6L', buf.raw, 4 + i * 24)
        if p in want and st == 5 and (ra & 0xFF) not in (0, 127):
            r = TCPROW(st, la, lp, ra, rp)
            r.owner = p
            out.append(r)
    return out


def udp_ports(pid):
    """這個程式（或這幾個程式）開了幾個 UDP 連接埠（UDP 沒有「連到誰」的紀錄，只知道有在用）"""
    want = _pids(pid)
    if not IS_WIN or not want:
        return 0
    n = DWORD(0)
    iph.GetExtendedUdpTable(None, ctypes.byref(n), False, 2, 1, 0)
    buf = ctypes.create_string_buffer(n.value + 4096)
    n.value = len(buf)
    if iph.GetExtendedUdpTable(buf, ctypes.byref(n), False, 2, 1, 0) != 0:
        return 0
    cnt = struct.unpack_from('<L', buf.raw, 0)[0]
    return sum(1 for i in range(cnt) if struct.unpack_from('<3L', buf.raw, 4 + i * 12)[2] in want)


class TcpWatch:
    """看遊戲自己那條連線的來回時間（Windows 的 TCP 統計，要管理員；不多送任何封包到遊戲伺服器）"""

    def __init__(self):
        self.on, self.last = set(), {}

    def _key(self, r):
        return r.laddr, r.lport, r.raddr, r.rport

    def read(self, pid, names=None):
        """pid：遊戲（或遊戲那一家的幾個程式）→ {'n' 幾條連線, 'ip', 'port', 'rtt' 最近一次來回 ms, 'srtt', 'retr' 這段時間重傳幾個,
        'rate' 每秒 byte, 'proc' 連線是哪個程式的（names 有給才有）}；沒有連線 None"""
        rows = tcp_rows(pid)
        if not rows:
            return None
        best, alive = None, set()
        for r in rows[:16]:
            k = self._key(r)
            alive.add(k)
            if k not in self.on:
                en = ctypes.c_ubyte(1)
                a = iph.SetPerTcpConnectionEStats(ctypes.byref(r), 3, ctypes.byref(en), 0, 1, 0)
                b = iph.SetPerTcpConnectionEStats(ctypes.byref(r), 1, ctypes.byref(en), 0, 1, 0)
                if a == 0 and b == 0:
                    self.on.add(k)
            p, d = PATH_ROD(), DATA_ROD()
            e1 = iph.GetPerTcpConnectionEStats(ctypes.byref(r), 3, None, 0, 0, None, 0, 0, ctypes.byref(p), 0, ctypes.sizeof(p))
            e2 = iph.GetPerTcpConnectionEStats(ctypes.byref(r), 1, None, 0, 0, None, 0, 0, ctypes.byref(d), 0, ctypes.sizeof(d))
            now = time.perf_counter()
            b = d.BytesIn + d.BytesOut if e2 == 0 else 0
            pr = self.last.get(k)
            self.last[k] = (now, b, p.PktsRetrans, p.CountRtt)
            rate = (b - pr[1]) / max(now - pr[0], 1e-3) if pr else 0.0
            ok = e1 == 0 and k in self.on and 0 < p.SmoothedRtt < 60000
            row = {'n': len(rows), 'ip': ip_str(r.raddr), 'port': socket.ntohs(r.rport & 0xFFFF), 'rate': rate,
                   'rtt': float(p.SampleRtt) if ok and 0 < p.SampleRtt < 60000 else None, 'srtt': float(p.SmoothedRtt) if ok else None,
                   'retr': (p.PktsRetrans - pr[2]) if pr and ok else 0, 'fresh': bool(pr and ok and p.CountRtt != pr[3]), 'ok': ok,
                   'proc': (names or {}).get(getattr(r, 'owner', None))}
            if best is None or (row['rate'], row['ok']) > (best['rate'], best['ok']):
                best = row
        for k in list(self.last):
            if k not in alive:
                self.last.pop(k, None)
                self.on.discard(k)
        return best


# ---------------------------------------------------------------- 顯示卡（NVIDIA）、CPU 頻率、記憶體、電源、螢幕
class Gpu:
    """NVIDIA 顯示卡：使用率、溫度、頻率、有沒有因為太熱降頻（nvml.dll，驅動程式自帶）"""
    HOT, POWER = 0x8 | 0x20 | 0x40, 0x4 | 0x80

    def __init__(self):
        self.h = None
        if not IS_WIN:
            return
        for p in ('nvml.dll', os.path.join(os.environ.get('ProgramW6432', r'C:\Program Files'), 'NVIDIA Corporation', 'NVSMI', 'nvml.dll')):
            try:
                self.lib = ctypes.CDLL(p)
                if self.lib.nvmlInit_v2() == 0:
                    h = ctypes.c_void_p()
                    if self.lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) == 0:
                        self.h = h
                        return
            except (OSError, AttributeError):
                continue

    def read(self):
        if self.h is None:
            return None
        u, t, c, m, why = (ctypes.c_uint * 2)(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_uint(), ctypes.c_ulonglong()
        L, out = self.lib, {}
        if L.nvmlDeviceGetUtilizationRates(self.h, ctypes.byref(u)) == 0:
            out['use'] = u[0]
        if L.nvmlDeviceGetTemperature(self.h, 0, ctypes.byref(t)) == 0:
            out['temp'] = t.value
        if L.nvmlDeviceGetClockInfo(self.h, 0, ctypes.byref(c)) == 0:
            out['mhz'] = c.value
        if L.nvmlDeviceGetMaxClockInfo(self.h, 0, ctypes.byref(m)) == 0:
            out['max_mhz'] = m.value
        if L.nvmlDeviceGetCurrentClocksThrottleReasons(self.h, ctypes.byref(why)) == 0:
            out['hot'] = bool(why.value & self.HOT)
            out['power'] = bool(why.value & self.POWER)
        return out

    def close(self):
        if self.h is not None:
            self.lib.nvmlShutdown()


class Pdh:
    """效能計數器（英文名稱，中文 Windows 也行）"""
    PATHS = {'perf': r'\Processor Information(_Total)\% Processor Performance', 'dpc': r'\Processor Information(_Total)\% DPC Time',
             'limit': r'\Processor Information(_Total)\% Performance Limit'}

    class _V(ctypes.Structure):
        _fields_ = [('st', ctypes.c_ulong), ('v', ctypes.c_double)]

    def __init__(self):
        self.q, self.c = None, {}
        if not IS_WIN:
            return
        try:
            self.lib = ctypes.WinDLL('pdh')
            self.lib.PdhAddEnglishCounterW.argtypes = (ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_void_p)
            self.lib.PdhCollectQueryData.argtypes = self.lib.PdhCloseQuery.argtypes = (ctypes.c_void_p,)
            self.lib.PdhGetFormattedCounterValue.argtypes = (ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)
            q = ctypes.c_void_p()
            if self.lib.PdhOpenQueryW(None, None, ctypes.byref(q)) != 0:
                return
            self.q = q
            for k, p in self.PATHS.items():
                c = ctypes.c_void_p()
                if self.lib.PdhAddEnglishCounterW(q, p, None, ctypes.byref(c)) == 0:
                    self.c[k] = c
            self.lib.PdhCollectQueryData(q)
        except (OSError, AttributeError):
            self.q = None

    def read(self):
        if self.q is None or self.lib.PdhCollectQueryData(self.q) != 0:
            return {}
        out = {}
        for k, c in self.c.items():
            v = self._V()
            if self.lib.PdhGetFormattedCounterValue(c, 0x200, None, ctypes.byref(v)) == 0:
                out[k] = round(v.v, 1)
        return out

    def close(self):
        if self.q is not None:
            self.lib.PdhCloseQuery(self.q)


def base_mhz():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as k:
            return winreg.QueryValueEx(k, '~MHz')[0]
    except Exception:
        return None


def memory():
    """(用了幾 %, 還剩幾 GB)"""
    if not IS_WIN:
        return None, None

    class M(ctypes.Structure):
        _fields_ = [('n', DWORD), ('load', DWORD)] + [(x, ctypes.c_ulonglong) for x in 'abcdefg']
    m = M()
    m.n = ctypes.sizeof(M)
    if not k32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None, None
    return m.load, round(m.b / 2 ** 30, 1)


def on_ac():
    """有沒有插電：True／False／None（桌機、查不到）"""
    if not IS_WIN:
        return None
    b = (ctypes.c_ubyte * 12)()
    if not k32.GetSystemPowerStatus(ctypes.byref(b)) or b[1] & 0x80:      # 0x80＝沒有電池
        return None
    return {0: False, 1: True}.get(b[0])


def screen_hz():
    """主螢幕現在的更新率"""
    if not IS_WIN:
        return None

    class DM(ctypes.Structure):
        _fields_ = [('name', ctypes.c_wchar * 32), ('spec', wintypes.WORD), ('drv', wintypes.WORD), ('size', wintypes.WORD),
                    ('extra', wintypes.WORD), ('fields', DWORD), ('u', ctypes.c_byte * 16), ('color', ctypes.c_short),
                    ('duplex', ctypes.c_short), ('yres', ctypes.c_short), ('tt', ctypes.c_short), ('collate', ctypes.c_short),
                    ('form', ctypes.c_wchar * 32), ('log', wintypes.WORD), ('bpp', DWORD), ('w', DWORD), ('h', DWORD),
                    ('flags', DWORD), ('hz', DWORD), ('rest', DWORD * 8)]
    d = DM()
    d.size = ctypes.sizeof(DM)
    if not u32.EnumDisplaySettingsW(None, -1, ctypes.byref(d)):
        return None
    return d.hz if d.hz > 1 else None


def background_recording():
    """Xbox Game Bar 的「背景錄製」有沒有開（會一直用顯示卡錄影）：True／False／None"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\GameDVR') as k:
            return bool(winreg.QueryValueEx(k, 'HistoricalCaptureEnabled')[0])
    except Exception:
        return None
