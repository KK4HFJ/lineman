"""Ping and traceroute without administrator rights, on Windows, Linux, and Mac.

Windows has a system call for it. Linux and Mac have a ping socket that ordinary users may open;
where that is turned off, the system's own ping command does the job."""
import ctypes
import os
import re
import select
import socket
import struct
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import net

DATA = b"lineman ping...."


# -- Windows
def _win_echo(ip, timeout, ttl=128):
    """(who answered, ms, status) by IcmpSendEcho. Status 0 is a reply, 11013 is 'ran out of hops here'."""
    from ctypes import wintypes as w

    class Options(ctypes.Structure):
        _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte), ("Flags", ctypes.c_ubyte),
                    ("OptionsSize", ctypes.c_ubyte), ("OptionsData", ctypes.c_void_p)]

    class Reply(ctypes.Structure):
        _fields_ = [("Address", ctypes.c_uint32), ("Status", ctypes.c_uint32), ("RoundTripTime", ctypes.c_uint32),
                    ("DataSize", ctypes.c_ushort), ("Reserved", ctypes.c_ushort), ("Data", ctypes.c_void_p),
                    ("Options", Options)]

    api = ctypes.WinDLL("iphlpapi", use_last_error=True)
    api.IcmpCreateFile.restype = w.HANDLE
    api.IcmpCloseHandle.argtypes = [w.HANDLE]
    api.IcmpSendEcho.argtypes = [w.HANDLE, ctypes.c_uint32, ctypes.c_char_p, w.WORD, ctypes.POINTER(Options),
                                 ctypes.c_void_p, w.DWORD, w.DWORD]
    api.IcmpSendEcho.restype = w.DWORD
    handle = api.IcmpCreateFile()
    if handle in (None, w.HANDLE(-1).value):
        return None, None, -1
    try:
        size = ctypes.sizeof(Reply) + len(DATA) + 64
        buf = ctypes.create_string_buffer(size)
        began = time.perf_counter()
        got = api.IcmpSendEcho(handle, struct.unpack("<I", socket.inet_aton(ip))[0], DATA, len(DATA),
                               ctypes.byref(Options(Ttl=ttl)), buf, size, int(timeout * 1000))
        ms = (time.perf_counter() - began) * 1000
        if not got:
            return None, None, ctypes.get_last_error()
        r = Reply.from_buffer(buf)
        return socket.inet_ntoa(struct.pack("<I", r.Address)), r.RoundTripTime or min(ms, 0.9), r.Status
    finally:
        api.IcmpCloseHandle(handle)


def send_arp(ip):
    """Ask the local network who has this address (Windows). Returns the MAC or ""."""
    api = ctypes.WinDLL("iphlpapi")
    mac, size = ctypes.create_string_buffer(8), ctypes.c_ulong(8)
    if api.SendARP(ctypes.c_uint32(struct.unpack("<I", socket.inet_aton(ip))[0]), ctypes.c_uint32(0), mac, ctypes.byref(size)):
        return ""
    return net.mac_text(mac.raw[:6].hex(":")) if size.value == 6 else ""


# -- Linux and Mac
def _checksum(b):
    s = sum(struct.unpack(f"!{len(b) // 2}H", b))
    s = (s >> 16) + (s & 0xFFFF)
    return ~(s + (s >> 16)) & 0xFFFF


def _packet(seq):
    head = struct.pack("!BBHHH", 8, 0, 0, 0x4C4D, seq)
    return struct.pack("!BBHHH", 8, 0, _checksum(head + DATA), 0x4C4D, seq) + DATA


def _socket():
    """A ping socket, or None when this system doesn't allow one."""
    for kind in (socket.SOCK_DGRAM, socket.SOCK_RAW):
        try:
            return socket.socket(socket.AF_INET, kind, socket.IPPROTO_ICMP)
        except OSError:
            pass
    return None


def _reply_seq(data):
    if data and data[0] >> 4 == 4:                        # Mac and raw sockets hand over the IP header too
        data = data[(data[0] & 15) * 4:]
    if len(data) >= 8 + len(DATA) and data[0] == 0 and data[8:8 + len(DATA)] == DATA:
        return struct.unpack("!H", data[6:8])[0]
    return None


def _command_ping(ip, timeout):
    wait = (["-n", "1", "-w", str(int(timeout * 1000))] if os.name == "nt" else
            ["-n", "-c", "1", "-W", str(int(timeout * 1000) if sys.platform == "darwin" else max(1, round(timeout)))])
    text = net.run("ping", *wait, ip, timeout=timeout + 3)
    m = re.search(r"[=<]\s*([\d.,]+)\s*ms", text)
    return float(m[1].replace(",", ".")) if m and re.search(r"ttl", text, re.I) else None


def sweep(ips, timeout=1.0, stop=lambda: False):
    """{ip: ms} for the addresses that answered one ping each."""
    ips = [str(i) for i in ips]
    if not ips:
        return {}
    s = None if os.name == "nt" else _socket()
    if s is None:
        def one(ip):
            if os.name != "nt":
                return _command_ping(ip, timeout)
            who, ms, status = _win_echo(ip, timeout)
            return ms if status == 0 and who == ip else None

        with ThreadPoolExecutor(min(96, len(ips))) as pool:
            got = list(pool.map(lambda ip: None if stop() else one(ip), ips))
        return {ip: ms for ip, ms in zip(ips, got) if ms is not None}
    out, sent, todo = {}, {}, list(enumerate(ips))[::-1]
    with s:
        s.setblocking(False)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        except OSError:
            pass
        end = time.perf_counter() + timeout
        while (todo or time.perf_counter() < end) and len(out) < len(ips) and not stop():
            for _ in range(8):                            # gentle: about 1,600 a second
                if not todo:
                    break
                n, ip = todo.pop()
                sent[n & 0xFFFF] = (ip, time.perf_counter())
                try:
                    s.sendto(_packet(n & 0xFFFF), (ip, 0))
                except OSError:                           # no route, or the send queue is full
                    pass
                end = time.perf_counter() + timeout
            if select.select([s], [], [], 0.005)[0]:
                while True:
                    try:
                        data, (who, _) = s.recvfrom(2048)
                    except OSError:
                        break
                    ip, at = sent.get(_reply_seq(data), (None, 0))
                    if ip == who:
                        out.setdefault(ip, (time.perf_counter() - at) * 1000)
    return out


def ping(ip, count=4, timeout=1.5, pause=0.5, got=lambda n, ms: None, stop=lambda: False):
    """[ms or None] for `count` pings in a row."""
    out = []
    for n in range(count):
        if stop():
            break
        ms = sweep([ip], timeout).get(ip)
        out.append(ms)
        got(n, ms)
        if n < count - 1:
            time.sleep(pause)
    return out


def _linux_hop(ip, ttl, timeout, icmp):
    """(who, ms, arrived) for one probe. The kernel reports the router that dropped it on the error queue."""
    RECVERR, ERRQUEUE = 11, 0x2000
    s = _socket() if icmp else socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    with s:
        raw = s.type & 0xF == socket.SOCK_RAW
        s.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
        s.setsockopt(socket.IPPROTO_IP, RECVERR, 1)
        began = time.perf_counter()
        try:
            s.connect((ip, 0 if icmp else 33434 + ttl))
            s.send(_packet(ttl) if icmp else DATA)
        except OSError:
            return None, None, False
        poll = select.poll()
        poll.register(s, select.POLLIN | select.POLLERR)
        while (left := timeout - (time.perf_counter() - began)) > 0 and poll.poll(left * 1000):
            ms = (time.perf_counter() - began) * 1000
            try:
                _, anc, _, _ = s.recvmsg(512, 512, ERRQUEUE)
                for _, kind, d in anc:
                    if kind == RECVERR and len(d) >= 24 and d[4] == 2:     # it came as an ICMP message
                        who = socket.inet_ntoa(d[20:24])
                        return who, ms, d[5] == 3          # 3: it can't be delivered, so this is the end
            except OSError:
                pass
            try:
                data = s.recv(2048, socket.MSG_DONTWAIT)
                if not icmp or _reply_seq(data) == ttl:
                    return ip, ms, True
            except OSError:
                if raw:
                    time.sleep(0.005)
    return None, None, False


def trace(ip, hops=30, timeout=1.5, got=lambda hop: None, stop=lambda: False):
    """[{hop, ip, ms, refused}] up to the target. ip is None for a hop that stayed silent; refused means that
    router said it can't deliver to the target."""
    out = []

    def add(n, who, ms, refused=False):
        out.append({"hop": n, "ip": who, "ms": ms, "refused": refused})
        got(out[-1])

    if sys.platform == "darwin":
        text = net.run("traceroute", "-n", "-q", "1", "-w", "2", "-m", str(hops), ip, timeout=hops * 2 + 5)
        for m in re.finditer(r"^\s*(\d+)\s+(?:\*|(\d+\.\d+\.\d+\.\d+)\s+([\d.]+) ms)", text, re.M):
            add(int(m[1]), m[2], float(m[3]) if m[3] else None)
        return out
    icmp = os.name != "nt" and bool(sweep([ip], timeout)) and _socket() is not None
    silent = 0
    for n in range(1, hops + 1):
        if stop():
            break
        for _ in range(2):
            if os.name == "nt":
                who, ms, status = _win_echo(ip, timeout, n)
                there = status in (0, 11002, 11003, 11004, 11005)          # 11002 to 11005: can't be delivered
            else:
                who, ms, there = _linux_hop(ip, n, timeout, icmp)
            if who:
                break
        add(n, who, ms, there and who != ip)
        silent = 0 if who else silent + 1
        if there or silent >= 6:                          # six quiet hops in a row: nothing more to learn
            break
    while len(out) > 1 and out[-1]["ip"] is None and out[-2]["ip"] is None:
        out.pop()
    return out
