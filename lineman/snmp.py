"""Just enough SNMP v1/v2c to ask a switch, router, or printer who it is. Reads only."""
import os
import socket

from .net import Problem, clean, mac_text

SYSTEM = {"description": "1.3.6.1.2.1.1.1.0", "uptime": "1.3.6.1.2.1.1.3.0", "contact": "1.3.6.1.2.1.1.4.0",
          "name": "1.3.6.1.2.1.1.5.0", "location": "1.3.6.1.2.1.1.6.0"}
IF = "1.3.6.1.2.1.2.2.1."
COLUMNS = {"name": IF + "2", "speed": IF + "5", "admin": IF + "7", "link": IF + "8", "in": IF + "10", "errors": IF + "14", "out": IF + "16"}
ALIAS, IF_NAME = "1.3.6.1.2.1.31.1.1.1.18", "1.3.6.1.2.1.31.1.1.1.1"


def _tlv(tag, body):
    n = len(body)
    size = bytes([n]) if n < 128 else (lambda b: bytes([0x80 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + body


def _int(v):
    return _tlv(2, v.to_bytes(v.bit_length() // 8 + 1, "big", signed=True))


def _oid(text):
    p = [int(x) for x in text.split(".")]
    out = bytearray([p[0] * 40 + p[1]])
    for v in p[2:]:
        part = [v & 127]
        while v := v >> 7:
            part.append(v & 127 | 128)
        out += bytes(reversed(part))
    return _tlv(6, bytes(out))


def _read(b, at=0):
    """(tag, body, where the next one starts)"""
    tag, n, at = b[at], b[at + 1], at + 2
    if n & 128:
        size = n & 127
        n, at = int.from_bytes(b[at:at + size], "big"), at + size
    if at + n > len(b):
        raise ValueError("short packet")
    return tag, b[at:at + n], at + n


def _value(tag, b):
    if tag == 2:
        return int.from_bytes(b, "big", signed=True)
    if tag in (0x41, 0x42, 0x43, 0x46):
        return int.from_bytes(b, "big")
    if tag == 6:
        out, v = [b[0] // 40, b[0] % 40], 0
        for c in b[1:]:
            v = v << 7 | c & 127
            if not c & 128:
                out.append(v)
                v = 0
        return ".".join(map(str, out))
    if tag == 0x40:
        return socket.inet_ntoa(b)
    if tag == 4:
        return bytes(b)
    return None                                           # null, or v2c's "no such object"


def _ask(ip, community, oids, following=0, version=1, port=161, timeout=1.5, tries=2):
    """[(oid, value)] for a get, or for the next `following` rows. None when nothing answered."""
    want = int.from_bytes(os.urandom(3), "big")
    kind, rows_each = (0xA0, 0) if not following else (0xA1, 0) if version == 0 else (0xA5, following)
    binds = _tlv(0x30, b"".join(_tlv(0x30, _oid(o) + _tlv(5, b"")) for o in oids))
    msg = _tlv(0x30, _int(version) + _tlv(4, community.encode()) +
               _tlv(kind, _int(want) + _int(0) + _int(rows_each) + binds))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        for _ in range(tries):
            try:
                s.connect((ip, port))
                s.send(msg)
                while True:
                    _, b, _ = _read(s.recv(65535))
                    _, _, at = _read(b)
                    _, _, at = _read(b, at)
                    _, pdu, _ = _read(b, at)
                    _, rid, at = _read(pdu)
                    if int.from_bytes(rid, "big", signed=True) != want:
                        continue
                    _, err, at = _read(pdu, at)
                    _, _, at = _read(pdu, at)
                    _, rows, _ = _read(pdu, at)
                    if any(err):
                        return []
                    out, at = [], 0
                    while at < len(rows):
                        _, row, at = _read(rows, at)
                        _, oid, k = _read(row)
                        tag, val, _ = _read(row, k)
                        out.append((_value(6, oid), _value(tag, val)))
                    return out
            except (OSError, ValueError, IndexError):
                continue
    return None


def _text(v, limit=60):
    return clean(v.decode("utf-8", "replace") if isinstance(v, bytes) else v or "", limit)


class Agent:
    """One router, switch, or printer that answers SNMP."""

    def __init__(self, ip, community="public", port=161):
        self.ip, self.community, self.port = ip, community, port
        for self.version in (1, 0):
            rows = _ask(ip, community, list(SYSTEM.values()), 0, self.version, port)
            if rows:
                break
        else:
            raise Problem(f"{ip} didn't answer SNMP with that community name. SNMP may be off, the name may be different, "
                          "it may only answer certain computers, or it may use SNMP v3, which Lineman doesn't speak yet. OpenWrt has no SNMP unless you add it.")
        got = dict(rows)
        self.system = {k: _text(got.get(o), 300) if k != "uptime" else got.get(o) or 0 for k, o in SYSTEM.items()}

    def column(self, base, limit=20_000):
        """{the rest of the oid: value} for everything under `base`."""
        out, at = {}, base
        while len(out) < limit:
            rows = _ask(self.ip, self.community, [at], 25, self.version, self.port)
            if not rows:
                break
            for oid, value in rows:
                if not oid.startswith(base + ".") or oid[len(base) + 1:] in out:
                    return out
                out[oid[len(base) + 1:]] = value
            at = rows[-1][0]
        return out

    def interfaces(self):
        cols = {k: self.column(o) for k, o in COLUMNS.items()}
        alias = self.column(ALIAS) if self.version else {}
        self.names = {i: _text(n) for i, n in (self.column(IF_NAME) if self.version else {}).items()} or \
            {i: _text(n) for i, n in cols["name"].items()}
        return [{"index": i, "name": self.names.get(i) or _text(n), "label": _text(alias.get(i)), "up": cols["link"].get(i) == 1,
                 "turned_off": cols["admin"].get(i) == 2, "speed": cols["speed"].get(i) or 0, "in": cols["in"].get(i) or 0,
                 "out": cols["out"].get(i) or 0, "errors": cols["errors"].get(i) or 0} for i, n in cols["name"].items()]

    def arp(self):
        """{ip: mac} for the devices this router has talked to lately."""
        out = {}
        for rest, v in self.column("1.3.6.1.2.1.4.22.1.2").items():
            out[".".join(rest.split(".")[-4:])] = v
        if not out:                                       # the newer table: interface, 1 for IPv4, length 4, address
            for rest, v in self.column("1.3.6.1.2.1.4.35.1.4").items():
                if rest.split(".")[1:3] == ["1", "4"]:
                    out[".".join(rest.split(".")[3:7])] = v
        return {ip: m for ip, v in out.items() if isinstance(v, bytes) and len(v) == 6 and (m := mac_text(v.hex(":")))}

    def neighbors(self):
        """What is plugged in to its ports, as the other end describes itself by LLDP or CDP."""
        out, lldp = [], "1.0.8802.1.1.2.1."
        cols = {k: self.column(lldp + "4.1.1." + n) for k, n in
                (("idtype", "4"), ("id", "5"), ("port", "7"), ("portname", "8"), ("name", "9"), ("about", "10"))}
        if cols["id"]:
            here = {**{k: _port(v) for k, v in self.column(lldp + "3.7.1.3").items()},
                    **{k: t for k, v in self.column(lldp + "3.7.1.4").items() if (t := _text(v))}}
            where = {}
            for rest in self.column(lldp + "4.2.1.3"):
                p = rest.split(".")
                if p[3:5] == ["1", "4"]:
                    where[".".join(p[:3])] = ".".join(p[5:9])
            for k, v in cols["id"].items():
                mac = mac_text(v.hex(":")) if cols["idtype"].get(k) == 4 and len(v) == 6 else ""
                port = k.split(".")[1]
                out.append({"port": here.get(port) or self.names.get(port) or f"port {port}", "ip": where.get(k, ""), "mac": mac,
                            "name": _text(cols["name"].get(k)) or (mac or _text(v)),
                            "their_port": _port(cols["port"].get(k)) or _text(cols["portname"].get(k)),
                            "about": _text(cols["about"].get(k), 120), "by": "LLDP"})
        cdp = "1.3.6.1.4.1.9.9.23.1.2.1.1."
        ids = self.column(cdp + "6")
        if ids:
            addr, port, about = (self.column(cdp + n) for n in ("4", "7", "8"))
            for k, v in ids.items():
                a = addr.get(k)
                name, mine = _text(v), k.split(".")[0]
                mine = self.names.get(mine) or f"port {mine}"
                if not any(n["port"] == mine and _same(n["name"], name) for n in out):
                    out.append({"port": mine, "ip": ".".join(map(str, a)) if isinstance(a, bytes) and len(a) == 4 else "", "mac": "",
                                "name": name, "their_port": _text(port.get(k)), "about": _text(about.get(k), 120), "by": "CDP"})
        return out

    def macs(self):
        """{mac: port name} from a switch's own table of what it hears where."""
        ports = {p: str(i) for p, i in self.column("1.3.6.1.2.1.17.1.4.1.2").items()}
        table = self.column("1.3.6.1.2.1.17.7.1.2.2.1.2") or self.column("1.3.6.1.2.1.17.4.3.1.2")
        out = {}
        for rest, p in table.items():
            if p and (mac := mac_text(bytes(int(x) & 255 for x in rest.split(".")[-6:]).hex(":"))):
                out[mac] = self.names.get(ports.get(str(p), "")) or f"port {p}"
        return out


def _port(v):
    """A port id is a name, or sometimes six raw bytes of a MAC."""
    if isinstance(v, bytes) and len(v) == 6 and not v.isascii():
        return mac_text(v.hex(":"))
    return _text(v)


def _same(a, b):
    return a.split(".")[0].lower() == b.split(".")[0].lower() != ""


def info(ip, community="public", port=161):
    """{system, interfaces}"""
    a = Agent(ip, community, port)
    return {"system": a.system, "interfaces": a.interfaces()}


def everything(ip, community="public", port=161):
    a = Agent(ip, community, port)
    return {"system": a.system, "interfaces": a.interfaces(), "arp": a.arp(), "neighbors": a.neighbors(), "macs": a.macs()}
