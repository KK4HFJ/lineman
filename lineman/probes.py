"""Asks one device about itself: which ports answer, what is behind them, and its name."""
import asyncio
import datetime
import html
import os
import re
import socket
import ssl
import struct
import time

from . import net, services

OPEN, CLOSED, SILENT = "open", "closed", "silent"


async def connect(ip, port, timeout, tls=None):
    """(state, reader, writer)"""
    try:
        r, w = await asyncio.wait_for(asyncio.open_connection(ip, port, ssl=tls, limit=1 << 17), timeout)
        return OPEN, r, w
    except ConnectionRefusedError:
        return CLOSED, None, None
    except (OSError, asyncio.TimeoutError, ssl.SSLError, ValueError):
        return SILENT, None, None


async def close(w):
    if w:
        w.close()
        try:
            await asyncio.wait_for(w.wait_closed(), 1)
        except (OSError, asyncio.TimeoutError, ssl.SSLError):
            pass


async def is_open(ip, port, timeout=1.0):
    state, _, w = await connect(ip, port, timeout)
    if w:
        w.transport.abort()                               # a reset frees the slot on small devices at once
    return state


def _any_tls():
    """Accepts old and self-signed servers: we only read what they show."""
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
    try:
        c.set_ciphers("ALL:@SECLEVEL=0")
        c.minimum_version = ssl.TLSVersion.TLSv1
    except (ssl.SSLError, ValueError):
        pass
    return c


def certificate(der):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    try:
        c = x509.load_der_x509_certificate(der)

        def common(n):
            got = n.get_attributes_for_oid(NameOID.COMMON_NAME) or n.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
            return net.clean(got[0].value, 100) if got else ""
        try:
            also = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName)
        except (x509.ExtensionNotFound, ValueError):
            also = []
        ends = c.not_valid_after_utc
        return {"for": common(c.subject), "from": common(c.issuer), "names": [net.clean(n, 100) for n in also[:10]],
                "self_signed": c.subject == c.issuer, "expires": ends.date().isoformat(),
                "days_left": (ends - datetime.datetime.now(datetime.timezone.utc)).days}
    except (ValueError, TypeError):
        return {}


async def _web(r, w, host):
    w.write(f"GET / HTTP/1.1\r\nHost: {host}\r\nUser-Agent: Lineman\r\nAccept: */*\r\nConnection: close\r\n\r\n".encode())
    data = b""
    try:
        async with asyncio.timeout(3) if hasattr(asyncio, "timeout") else _Timeout(3):
            await w.drain()
            while len(data) < 65536 and (more := await r.read(8192)):
                data += more
                if b"</title>" in data.lower():
                    break
    except (OSError, asyncio.TimeoutError, TimeoutError, ssl.SSLError):
        pass
    head, _, body = data.partition(b"\r\n\r\n")
    m = re.match(rb"HTTP/\d(?:\.\d)? (\d{3})", head)
    if not m:
        return {}
    out = {"web": int(m[1])}
    for key, name in (("server", b"server"), ("goes_to", b"location")):
        if h := re.search(rb"^" + name + rb":[ \t]*(.+?)\r?$", head, re.I | re.M):
            out[key] = net.clean(h[1].decode("latin-1"), 100)
    if t := re.search(rb"<title[^>]*>(.*?)</title>", body, re.I | re.S):
        out["title"] = net.clean(html.unescape(t[1].decode("utf-8", "replace")), 100)
    return out


class _Timeout:
    """asyncio.timeout for Python 3.10."""

    def __init__(self, seconds):
        self.seconds, self.hit = seconds, False

    async def __aenter__(self):
        task = asyncio.current_task()

        def fire():
            self.hit = True
            task.cancel()
        self.timer = asyncio.get_running_loop().call_later(self.seconds, fire)

    async def __aexit__(self, kind, *_):
        self.timer.cancel()
        if self.hit and kind is asyncio.CancelledError:
            raise TimeoutError


async def identify(ip, port, host=None, timeout=3.0):
    """What an open port says about itself. Sends nothing at all to printers and controllers."""
    out = {"service": services.name(port)}
    if port in services.NO_SEND:
        return out
    use_tls = port in services.TLS
    state, r, w = await connect(ip, port, timeout, _any_tls() if use_tls else None)
    if use_tls and state != OPEN:                         # the usual TLS port, but it doesn't speak TLS
        use_tls = False
        state, r, w = await connect(ip, port, timeout)
    if state != OPEN:
        return out
    try:
        if use_tls:
            o = w.get_extra_info("ssl_object")
            out["tls"] = {"version": o.version(), **certificate(o.getpeercert(True) or b"")}
        banner = b""
        if port not in services.WEB:
            try:
                banner = await asyncio.wait_for(r.read(300), 1.2)
            except (OSError, asyncio.TimeoutError, ssl.SSLError):
                pass
        if banner:
            text = re.sub(rb"\xff[\xfb-\xfe].|\xff.", b"", banner)       # Telnet's option talk
            text = re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]", b"", text)           # and its screen codes
            line = net.clean(text.decode("utf-8", "replace").replace("\ufffd", ""), 120)
            if len(line) > 2:
                out["banner"] = line
        elif port in services.WEB or port not in services.KNOWN:
            out |= await _web(r, w, host or ip)
            if "web" in out and out["service"] == "unknown":
                out["service"] = "HTTP"
    finally:
        await close(w)
    return out


def check(ip, port):
    """One port, in detail: (state, what it says)."""
    async def go():
        state = await is_open(ip, port, 3.0)
        if state == SILENT:
            state = await is_open(ip, port, 3.0)
        return state, await identify(ip, port) if state == OPEN else {}
    return asyncio.run(go())


# -- names
def dns_name(ip, servers=()):
    """The name DNS has for an address, asking the system's servers and then the router."""
    import dns.exception
    import dns.resolver
    import dns.reversename
    who = dns.reversename.from_address(ip)
    for server in (None, *servers):
        try:
            res = dns.resolver.Resolver(configure=server is None)
            if server:
                res.nameservers = [server]
            res.timeout, res.lifetime = 1.0, 1.5
            return net.clean(res.resolve(who, "PTR")[0].target.to_text(omit_final_dot=True), 100)
        except (dns.exception.DNSException, OSError, ValueError):
            continue
    return ""


def mdns_names(ips, wait=2.0):
    """{ip: name} from devices that announce a .local name: Macs, Pis, phones, printers, many ESP32s."""
    import dns.exception
    import dns.message
    import dns.rdatatype
    import dns.reversename
    want = {dns.reversename.from_address(ip): ip for ip in ips}
    out = {}
    if not want:
        return out
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        s.settimeout(0.2)
        try:
            if source := net.routed_ip(ips[0]):
                s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(source))
            for again in range(2):
                for q in want:
                    if want[q] not in out:
                        s.sendto(dns.message.make_query(q, "PTR", flags=0).to_wire(), ("224.0.0.251", 5353))
                        time.sleep(0.002)
                end = time.monotonic() + wait / 2
                while time.monotonic() < end and len(out) < len(want):
                    try:
                        data, (who, _) = s.recvfrom(4096)
                        for rr in dns.message.from_wire(data, ignore_trailing=True).answer:
                            if rr.rdtype == dns.rdatatype.PTR and want.get(rr.name) == who:
                                out[who] = net.clean(rr[0].target.to_text(omit_final_dot=True), 100)
                    except socket.timeout:
                        continue
                    except (dns.exception.DNSException, OSError, ValueError):
                        continue
        except OSError:
            pass
    return out


def netbios_names(ips, wait=1.5):
    """{ip: name} from Windows computers and NAS boxes."""
    out, ask = {}, b"\x4c\x4d\0\0\0\1\0\0\0\0\0\0\x20CK" + b"A" * 30 + b"\0\0\x21\0\1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(0.2)
        for ip in ips:
            try:
                s.sendto(ask, (ip, 137))
            except OSError:
                pass
        end = time.monotonic() + wait
        while time.monotonic() < end and len(out) < len(ips):
            try:
                data, (who, _) = s.recvfrom(4096)
                for n in range(data[56]):
                    row = data[57 + n * 18:75 + n * 18]
                    if row[15] == 0 and not struct.unpack("!H", row[16:18])[0] & 0x8000:   # its own name, not its group's
                        out[who] = net.clean(row[:15].decode("ascii", "replace"), 20)
                        break
            except (socket.timeout, OSError, IndexError, struct.error):
                continue
    return out


REFUSAL_WAIT = 2.6 if os.name == "nt" else 1.2            # Windows retries a refused connection for about 2 seconds
