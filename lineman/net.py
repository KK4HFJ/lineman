"""Addresses: what this computer is connected to, and what a typed range means. No GUI code."""
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys

import psutil

MAX_ADDRESSES = 4096
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}      # no console flash on Windows


class Problem(Exception):
    """Something the user can fix. The text says what happened and what to do."""


def run(*cmd, timeout=10):
    """The output of a system command, or "" if it isn't there or fails."""
    if not shutil.which(cmd[0]):
        return ""
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **NO_WINDOW)
        return r.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def clean(text, limit=200):
    """Text a device sent us, made safe to show: one line, no control or direction-changing characters."""
    text = "".join(c if c.isprintable() else " " for c in str(text))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def mac_text(mac):
    """AA:BB:CC:DD:EE:FF, or "" when it is not a real device address."""
    digits = re.sub(r"[^0-9a-f]", "", re.sub(r"(?<![0-9a-f])([0-9a-f])(?![0-9a-f])", r"0\1", mac.lower()))
    if len(digits) != 12 or digits in ("0" * 12, "f" * 12) or int(digits[:2], 16) & 1:
        return ""
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)).upper()


def this_system():
    """'Windows 11', 'macOS 15', or the Linux name, for the computer Lineman runs on."""
    import platform
    if sys.platform == "win32":
        v = sys.getwindowsversion()
        if v.product_type != 1:
            return "Windows Server " + re.sub(r"\D*(\d{4}).*", r"\1", platform.win32_ver()[0])
        return "Windows 11" if v.build >= 22000 else f"Windows {platform.release()}"      # 11 still calls itself 10.0
    if sys.platform == "darwin":
        return "macOS " + platform.mac_ver()[0].split(".")[0]
    try:
        return clean(platform.freedesktop_os_release()["PRETTY_NAME"], 40)
    except (OSError, KeyError):
        return "Linux"


def interfaces():
    """[{name, ip, network, mac, up}] for each IPv4 address on this computer, loopback left out."""
    out, stats = [], psutil.net_if_stats()
    for name, addrs in psutil.net_if_addrs().items():
        mac = next((mac_text(a.address) for a in addrs if a.family == psutil.AF_LINK), "")
        for a in addrs:
            if a.family != socket.AF_INET or a.address.startswith("127."):
                continue
            try:
                network = ipaddress.ip_interface(f"{a.address}/{a.netmask or 32}").network
            except ValueError:
                continue
            out.append({"name": name, "ip": a.address, "network": network, "mac": mac,
                        "up": name not in stats or stats[name].isup})
    return out


def routed_ip(to="192.0.2.1"):
    """The address this computer would use to reach `to`. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect((to, 9))
            return s.getsockname()[0]
        except OSError:
            return ""


def gateway():
    """The router this computer sends internet traffic to, or ""."""
    if os.name == "nt":
        text = run("route", "print", "-4", "0.0.0.0")
        rows = re.findall(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s+(\S+)\s+(\d+)", text, re.M)
        return min(rows, key=lambda r: int(r[2]))[0] if rows else ""
    if sys.platform == "darwin":
        m = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", run("route", "-n", "get", "default"))
        return m[1] if m else ""
    try:
        best = None
        with open("/proc/net/route") as f:
            for line in list(f)[1:]:
                c = line.split()
                if c[1] == "00000000" and int(c[3], 16) & 2 and (best is None or int(c[6]) < best[0]):
                    best = (int(c[6]), socket.inet_ntoa(bytes.fromhex(c[2])[::-1]))
        return best[1] if best else ""
    except OSError:
        return ""


def local_networks():
    """Networks this computer is plugged in to, the one with the way out first, single addresses left out."""
    out, main = [], routed_ip("1.1.1.1")
    for i in sorted(interfaces(), key=lambda i: i["ip"] != main):
        n = i["network"]
        if i["up"] and n.prefixlen < 31 and not n.is_link_local and n not in out:
            out.append(n)
    return out


def scan_size(network):
    """A big network cut down to the part around this computer, so that the first suggestion is quick."""
    if network.num_addresses <= 1024:
        return network
    mine = next((i["ip"] for i in interfaces() if i["network"] == network), str(network.network_address))
    return ipaddress.ip_interface(f"{mine}/24").network


def parse_target(text):
    """What was typed, as (label, [addresses]). Takes 192.168.1.0/24, 192.168.1.10-50,
    192.168.1.10-192.168.2.20, 192.168.1.*, one address, a name, or several with commas."""
    ips, labels = {}, []
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        part = re.sub(r"\s*-\s*", "-", part)
        try:
            if m := re.fullmatch(r"(\d+\.\d+\.\d+)\.\*", part):
                part = m[1] + ".0/24"
            if m := re.fullmatch(r"(\d+\.\d+\.\d+\.)(\d+)-(\d+\.\d+\.\d+\.\d+|\d+)", part):
                first = ipaddress.IPv4Address(m[1] + m[2])
                last = ipaddress.IPv4Address(m[3] if "." in m[3] else m[1] + m[3])
                if last < first:
                    raise Problem(f"In {part}, the last address comes before the first.")
                count, got = int(last) - int(first) + 1, (first + n for n in range(int(last) - int(first) + 1))
                label = f"{first}-{last}"
            elif "/" in part or re.fullmatch(r"[\d.]+", part):
                net = ipaddress.IPv4Network(part, strict=False)
                count, got = net.num_addresses, net.hosts()
                label = str(net) if net.prefixlen < 32 else str(net.network_address)
            else:
                label = resolve(part)
                count, got = 1, [ipaddress.IPv4Address(label)]
        except ValueError:
            raise Problem(f"{clean(part, 60)} isn't an address or range I can read. "
                          "Try 192.168.1.0/24, 192.168.1.10-50, or one address.") from None
        if count + len(ips) > MAX_ADDRESSES:
            raise Problem(f"That is more than {MAX_ADDRESSES:,} addresses. Scan a smaller part at a time, such as a /24.")
        ips.update(dict.fromkeys(got))
        labels.append(label)
    if not ips:
        raise Problem("Type an address or a range first, such as 192.168.1.0/24.")
    return ", ".join(labels), sorted(ips)


def resolve(host):
    """A name or address as an IPv4 address."""
    host = host.strip()
    try:
        return str(ipaddress.IPv4Address(host))
    except ValueError:
        pass
    if ":" in host:
        raise Problem("Lineman works with IPv4 addresses only so far.")
    if not re.fullmatch(r"[A-Za-z0-9_]([A-Za-z0-9_.-]{0,251}[A-Za-z0-9_.])?", host):
        raise Problem(f"{clean(host, 60)!r} isn't a name or address I can look up.")
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except (OSError, UnicodeError):
        raise Problem(f"No IPv4 address was found for the name {host}.") from None


def parse_ports(text):
    """'22,80,8000-8010' as a sorted list."""
    out = set()
    for part in str(text).replace(" ", "").split(","):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        lo, hi = (int(m[1]), int(m[2] or m[1])) if m else (0, 0)
        if not 1 <= lo <= hi <= 65535:
            raise Problem(f"{clean(part, 40)} isn't a port or a range of ports. Try 22,80,443 or 8000-8100.")
        out.update(range(lo, hi + 1))
    if not out:
        raise Problem("Type at least one port, such as 22,80,443.")
    return sorted(out)


def neighbors():
    """{ip: (mac, sure)} from the system's ARP table. `sure` is False when the entry may be left
    over from a device that has gone."""
    out = {}
    if sys.platform.startswith("linux"):
        try:
            for r in json.loads(run("ip", "-j", "-4", "neigh") or "[]"):
                if mac := mac_text(r.get("lladdr", "")):
                    out[r["dst"]] = (mac, "REACHABLE" in r.get("state", []))
        except (ValueError, KeyError):
            pass
        if not out:
            try:
                with open("/proc/net/arp") as f:
                    for c in (line.split() for line in list(f)[1:]):
                        if int(c[2], 16) & 2 and (mac := mac_text(c[3])):
                            out[c[0]] = (mac, False)
            except OSError:
                pass
        return out
    for line in run("arp", "-a" if os.name == "nt" else "-an").splitlines():
        ip = re.search(r"\d+\.\d+\.\d+\.\d+", line)
        mac = re.search(r"\b[0-9a-fA-F]{1,2}([-:][0-9a-fA-F]{1,2}){5}\b", line)
        if ip and mac and (mac := mac_text(mac[0])):
            out[ip[0]] = (mac, False)
    return out


def subnet_facts(text):
    """The subnet calculator."""
    try:
        i = ipaddress.IPv4Interface(re.sub(r"\s+", "/", text.strip()))
    except ValueError:
        raise Problem("Type a network such as 192.168.1.0/24, or an address and mask such as "
                      "10.0.160.5 255.255.240.0.") from None
    n = i.network
    hosts = n.num_addresses if n.prefixlen >= 31 else n.num_addresses - 2
    first, last = (n[0], n[-1]) if n.prefixlen >= 31 else (n[1], n[-2])
    kind = ("loopback (this computer only)" if n.is_loopback else "link-local (no DHCP answer)" if n.is_link_local
            else "multicast" if n.is_multicast
            else "carrier-grade NAT (also used by Tailscale)" if n.subnet_of(ipaddress.IPv4Network("100.64.0.0/10"))
            else "private" if n.is_private else "public")
    facts = {"network": str(n), "mask": str(n.netmask), "wildcard": str(n.hostmask), "first": str(first), "last": str(last),
             "broadcast": str(n.broadcast_address) if n.prefixlen < 31 else "none", "hosts": hosts, "kind": kind}
    if n.prefixlen <= 29:
        facts["halves"] = [str(h) for h in n.subnets()]
    if n.prefixlen:
        facts["parent"] = str(n.supernet())
    return facts
