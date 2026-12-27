"""The single-purpose tools: DNS, who owns an address, Wake-on-LAN, and "why can't I reach it?"."""
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request

from . import icmp, net, probes, services
from .net import Problem, clean

RECORDS = ("A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "SRV", "CAA", "PTR")


def dns_lookup(name, kind="A", server=""):
    """{question, kind, server, ms, answers: [{value, ttl}], says}"""
    import dns.exception
    import dns.resolver
    import dns.reversename
    name, kind = name.strip().rstrip("."), kind.upper()
    if kind not in RECORDS:
        raise Problem(f"Record types are {', '.join(RECORDS)}.")
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", name):
        name, kind = str(dns.reversename.from_address(net.resolve(name))), "PTR"
    if not name:
        raise Problem("Type a name to look up, such as example.com.")
    try:
        res = dns.resolver.Resolver(configure=not server)
    except dns.exception.DNSException:
        raise Problem("This computer has no DNS server set. Check its network connection, or name a server to ask.") from None
    if server:
        res.nameservers = [net.resolve(server)]
    res.timeout, res.lifetime = 3, 6
    out = {"question": clean(name, 255), "kind": kind, "server": ", ".join(str(s) for s in res.nameservers), "ms": None, "answers": []}
    began = time.perf_counter()
    try:
        a = res.resolve(name, kind, search=False)
        out["answers"] = [{"value": clean(r.to_text(), 500), "ttl": a.rrset.ttl} for r in a]
        out["server"], out["says"] = str(a.nameserver), "ok"
    except dns.resolver.NXDOMAIN:
        out["says"] = "that name doesn't exist"
    except dns.resolver.NoAnswer:
        out["says"] = f"the name exists, but it has no {kind} record"
    except dns.resolver.NoNameservers:
        out["says"] = "the server refused, or couldn't get an answer"
    except dns.exception.Timeout:
        out["says"] = "the DNS server didn't answer"
    except (dns.exception.DNSException, UnicodeError) as e:
        out["says"] = f"that name can't be looked up ({type(e).__name__})"
    out["ms"] = round((time.perf_counter() - began) * 1000, 1)
    return out


def _whois(server, text):
    with socket.create_connection((server, 43), 8) as s:
        s.sendall(text.encode("idna" if not text.isascii() else "ascii") + b"\r\n")
        got = b""
        while len(got) < 100_000 and (more := s.recv(8192)):
            got += more
    return got.decode("utf-8", "replace")


def owner(what):
    """Who registered a domain or an address: {about, source, facts: {...}}. Asks RDAP, then WHOIS."""
    what = what.strip().lower().rstrip(".")
    is_ip = bool(re.fullmatch(r"\d+\.\d+\.\d+\.\d+", what))
    if is_ip:
        kind = net.subnet_facts(what + "/32")["kind"]
        if kind != "public":
            return {"about": what, "source": "", "facts": {"use": f"{kind} address, so nobody on the internet owns it"}}
    elif not re.fullmatch(r"([a-z0-9-]{1,63}\.)+[a-z0-9-]{2,63}", what):
        raise Problem("Type a domain such as example.com, or an IPv4 address.")
    try:
        req = urllib.request.Request(f"https://rdap.org/{'ip' if is_ip else 'domain'}/{what}",
                                     headers={"Accept": "application/rdap+json", "User-Agent": "Lineman"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return {"about": what, "source": "RDAP", "facts": _rdap(json.loads(r.read(1_000_000)))}
    except urllib.error.HTTPError as e:
        if e.code == 404 and not is_ip:
            missing = True
        else:
            missing = False
    except (OSError, ValueError):
        missing = False
    try:
        first = _whois("whois.iana.org", what)
        m = re.search(r"^(?:refer|whois):\s*(\S+)", first, re.M)
        text = _whois(m[1], what) if m else first
    except (OSError, UnicodeError):
        raise Problem(f"No registration was found for {what}." if missing else
                      "Neither registration service (RDAP or WHOIS) could be reached from this computer.") from None
    keep = {}
    for line in text.splitlines():
        k = re.match(r"\s*(registrar|registrant organi[sz]ation|org-?name|organi[sz]ation|netname|cidr|inetnum|country|creation date|created|"
                     r"registry expiry date|expir\w*|updated date|name server|domain status)\s*:\s*(.+)", line, re.I)
        if k:
            keep.setdefault(k[1].lower(), [])
            if len(keep[k[1].lower()]) < 6:
                keep[k[1].lower()].append(clean(k[2], 120))
    if not keep:
        raise Problem(f"No registration was found for {what}.")
    return {"about": what, "source": "WHOIS", "facts": {k: ", ".join(dict.fromkeys(v)) for k, v in keep.items()}}


def _rdap(d):
    facts = {}
    if d.get("startAddress"):
        facts["range"] = f"{d['startAddress']} - {d.get('endAddress', '')}"
    for k in ("name", "country"):
        if d.get(k):
            facts[k] = clean(d[k], 100)
    for e in d.get("entities", []):
        card = (e.get("vcardArray") or [None, []])[1]
        name = next((v[3] for v in card if v[0] == "fn" and isinstance(v[3], str) and v[3]), "")
        for role in e.get("roles", []):
            if name and role in ("registrar", "registrant", "abuse"):
                facts.setdefault(role, clean(name, 100))
    for e in d.get("events", []):
        if e.get("eventAction") in ("registration", "expiration", "last changed"):
            facts[e["eventAction"]] = clean(e.get("eventDate", ""), 10)
    servers = [clean(n.get("ldhName", ""), 80).lower() for n in d.get("nameservers", [])]
    if servers:
        facts["name servers"] = ", ".join(servers[:6])
    if d.get("status"):
        facts["status"] = clean(", ".join(map(str, d["status"][:6])), 200)
    return facts


def wake(mac, network=None):
    """Send the wake-up packet. Nothing comes back, so only a later ping can tell."""
    mac = net.mac_text(mac)
    if not mac:
        raise Problem("That isn't a MAC address. It looks like AA:BB:CC:DD:EE:FF.")
    packet = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
    sent = 0
    for i in net.interfaces():
        if i["up"] and i["network"].prefixlen < 31 and (network is None or i["network"].overlaps(network)):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                try:
                    s.bind((i["ip"], 0))
                    s.sendto(packet, (str(i["network"].broadcast_address), 9))
                    sent += 1
                except OSError:
                    pass
    if not sent:
        raise Problem("The packet can only go to a network this computer is plugged in to, and it isn't on that one.")
    return mac


def diagnose(target="", port=None, step=lambda text, ok: None):
    """Works outward from this computer until something fails. Returns {steps: [(text, ok)], verdict}.
    ok is None for something worth seeing that isn't a failure."""
    steps = []

    def note(text, ok):
        steps.append((text, ok))
        step(text, ok)

    def done(verdict):
        return {"steps": steps, "verdict": verdict}

    here = [i for i in net.interfaces() if i["up"]]
    real = [i for i in here if not i["network"].is_link_local]
    if not real:
        note("This computer has no network address" + (", only a self-assigned one (169.254.x.x)" if here else ""), False)
        return done("This computer isn't on a network. Check the cable or Wi-Fi. A 169.254 address means no DHCP server answered."
                    if here else "This computer isn't on a network. Check the cable or Wi-Fi.")
    main = net.routed_ip("1.1.1.1") or real[0]["ip"]
    note(f"This computer's address is {main}", True)

    ip = None
    if target:
        named = not re.fullmatch(r"[\d.]+", target.strip())
        try:
            ip = net.resolve(target)
            if named:
                note(f"The name {target} is {ip}", True)
        except Problem as e:
            note(str(e), False)
    way = net.gateway()
    near = ip and any(ipaddress.IPv4Address(ip) in i["network"] for i in real)
    if not near:
        if not way:
            note("There is no default gateway", False)
            if not ip:
                return done("This computer has no way out of its own network, because it has no default gateway. Check its IP settings or DHCP.")
        else:
            ms = [m for m in icmp.ping(way, 3, 1.0, 0.1) if m is not None]
            silent = not ms and way not in net.neighbors()
            note(f"The router {way} answers in {min(ms):.0f} ms" if ms else
                 f"The router {way} doesn't answer" if silent else f"The router {way} is there, but it ignores pings", bool(ms) or (False if silent else None))
            if silent:
                return done(f"The trouble is between this computer and its router ({way}). Check the cable or Wi-Fi first, then the router.")
    if not target or ip is None:
        out = any(probes.check(a, p)[0] == probes.OPEN for a, p in (("1.1.1.1", 443), ("8.8.8.8", 53)))
        note("The internet can be reached by address" if out else "Neither 1.1.1.1 nor 8.8.8.8 can be reached", out)
        d = dns_lookup("example.com")
        works = d["says"] == "ok"
        note(f"DNS works (server {d['server']})" if works else f"DNS: {d['says']} (server {d['server']})", works)
        if not target:
            return done("The connection looks healthy: router, internet, and DNS all answer." if out and works else
                        f"The internet works but DNS doesn't, so names fail while addresses work. The DNS server is {d['server']}." if out else
                        "DNS answers, but direct connections to the internet don't. A firewall or proxy may be in the way." if works else
                        "Your own network works, but nothing beyond the router does. The router's internet link is the likely place.")
        return done(f"The name {target} can't be found. " + (
            "DNS works for other names, so check the spelling, or whether that name exists only on another network." if works else
            "DNS isn't working at all, so that is the thing to fix first."))

    ms = [m for m in icmp.ping(ip, 4, 1.5, 0.2) if m is not None]
    note(f"{ip} answers pings: {len(ms)} of 4, about {sum(ms) / len(ms):.0f} ms" if ms else f"{ip} doesn't answer pings",
         True if len(ms) == 4 else None)
    if port:
        state, info = probes.check(ip, port)
        note(f"Port {port} ({services.name(port)}) is {'open' if state == probes.OPEN else 'closed: something refused the connection' if state == probes.CLOSED else 'silent: no answer at all'}",
             state == probes.OPEN)
        if state == probes.OPEN:
            return done(f"{target} is up and port {port} accepts connections" + (f" (it says: {info.get('title') or info.get('banner')})"
                        if info.get("title") or info.get("banner") else "") + ". If it still fails, look at the program or its login, not the network.")
        if state == probes.CLOSED:
            return done(f"The network path to {target} works, but nothing is listening on port {port}. The service is stopped, or it uses another port.")
        if ms or os.name == "nt" and near and icmp.send_arp(ip):
            return done(f"{target} is up, but port {port} gives no answer. " + ("A firewall is probably dropping it" if os.name != "nt" else
                        "Either a firewall drops it or nothing is listening") + f", on {target} itself or on the way there.")
    if ms:
        loss = 4 - len(ms)
        return done(f"{target} is up" + (f", but it missed {loss} of 4 pings. The link is weak or busy." if loss else " and answers normally."))
    if near:
        there = net.neighbors().get(ip) or (os.name == "nt" and icmp.send_arp(ip))
        note(f"{ip} {'answers ARP, so it is powered on and connected' if there else 'does not answer ARP either'}", None if there else False)
        return done(f"{target} is on the network, but it gives no answer to pings" + (f" or on port {port}. Its own firewall is the likely reason." if port else
                    ", which is normal behind a firewall. Try a port it should have open.") if there else
                    f"{target} is on your own network and doesn't answer anything. It is off, asleep, unplugged, or has a different address now.")
    hops = [h for h in icmp.trace(ip, 20, 1.0) if h["ip"]]
    last = hops[-1]["ip"] if hops else None
    if hops and hops[-1]["refused"]:
        note(f"The router {last} says it can't deliver to {ip}", False)
        return done(f"The path is good as far as the router {last}, which says it can't deliver to {target}. "
                    "The device is probably off or gone, or that router has no route to its network.")
    if last:
        note(f"The last router that answered on the way is {last}, hop {hops[-1]['hop']}", None)
    return done(f"{target} doesn't answer pings. " + (f"The path is good as far as {last}. The trouble is after that, or {target} simply ignores pings. "
                if last else "") + "Try a port it should have open, because many hosts drop pings on purpose.")
