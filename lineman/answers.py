"""Results as plain sentences: what the MCP server and the command line say."""
import time

from . import services


def certain(kind):
    return kind == "Router" or kind.startswith("This computer")


def ago(t):
    if not t:
        return "never"
    s = max(0, time.time() - t)
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if s >= size:
            n = int(s // size)
            return f"{n} {word}{'s' * (n != 1)} ago"
    return "just now"


def count(n, word):
    return f"{n:,} {word}{'s' * (n != 1)}"


def called(h):
    """The best name for a device, for a sentence."""
    if h.get("label") or h["name"]:
        return h.get("label") or h["name"]
    if h["kind"]:
        return h["kind"] + ("" if certain(h["kind"]) else " (likely)")
    title = next((r["title"] for r in h["ports"].values() if r.get("title")), "")
    return (h["maker"] if h["maker"] != "Private address" else "") or (f'"{title}" web page' if title else "unnamed device")


def network_title(n):
    return (n["name"] or n["cidr"]) + (f" (VLAN {n['vlan']}, {n['cidr']})" if n["vlan"] else f" ({n['cidr']})" if n["name"] else "")


def quiet(h):
    if not h.get("misses"):
        return ""
    return ("didn't answer the last scan" if h["misses"] == 1 else f"hasn't answered the last {h['misses']} scans") + \
        f", last answered {ago(h.get('answered') or h['last'])}"


def port_text(p, r, long=False):
    words = f"{p} {r['service']}"
    if long:
        said = [x for x in (r.get("title") and f"page title \"{r['title']}\"", r.get("server") and f"server {r['server']}",
                            r.get("banner") and f"says \"{r['banner']}\"", r.get("goes_to") and f"sends you to {r['goes_to']}") if x]
        if t := r.get("tls"):
            said.append(f"certificate for {t.get('for') or 'no name'}" + (", self-signed" if t.get("self_signed") else f", from {t.get('from')}")
                        + (f", ends {t['expires']}" if t.get("expires") else ""))
        words += f" ({services.meaning(p)})" + (": " + "; ".join(said) if said else "")
    return words


def device_line(h):
    parts = [h["ip"], called(h)]
    if h["name"] and h.get("label"):
        parts.append(h["name"])
    if h["kind"] and not parts[1].startswith(h["kind"]):
        parts.append(f"likely {h['kind']}" if not certain(h["kind"]) else h["kind"])
    if h["maker"] and h["maker"] not in parts[1]:
        parts.append("private MAC" if h["maker"] == "Private address" else h["maker"])
    parts.append("ports " + ", ".join(port_text(p, r) for p, r in h["ports"].items()) if h["ports"] else "no open ports found")
    if h.get("loss", 0) > 1:
        parts.append(f"weak link, missed {h['loss']} of 4 pings")
    if h.get("misses"):
        parts.append(quiet(h).upper()[0] + quiet(h)[1:])
    return " | ".join(parts)


def device(h, where=()):
    """Everything about one device."""
    out = [f"{called(h)} at {h['ip']}" + (f". It {quiet(h)}." if h.get("misses") else " answered the last scan.")]
    if h["kind"]:
        out.append(f"{'Kind' if certain(h['kind']) else 'Likely kind'}: {h['kind']}, because {h['why']}.")
    for k, v in (("Name on the network", h["name"]), ("MAC address", h["mac"]), ("Maker", h["maker"]), ("Your note", h.get("note"))):
        if v:
            out.append(f"{k}: {v}" + (" (made up by the device, as phones do on Wi-Fi)" if v == "Private address" else ""))
    out.append(f"First seen {ago(h['first'])}. Found by {', '.join(h['how'])}.")
    if h.get("loss"):
        out.append(f"Weak link: it missed {h['loss']} of 4 extra pings during the scan.")
    if where:
        w = where[0]
        out.append(f"Plugged in to {w['switch']} port {w['port']}" + (
            f", or behind it: {w['shared']} devices share that port, so there is another switch or access point there." if w["shared"] > 2 or w["uplink"] else "."))
    out.append("Open ports:" if h["ports"] else "No open ports were found among those checked.")
    out += [f"- {port_text(p, r, True)}" for p, r in h["ports"].items()]
    if notes := services.notes(h["ports"]):
        out += ["Worth knowing:"] + [f"- {n}" for n in notes]
    return "\n".join(out)


def scan_text(title, scan, hosts, limit=150):
    """A finished scan. `hosts` comes from Store.view."""
    if not scan:
        return f"{title} hasn't been scanned yet."
    here, away = [h for h in hosts if not h["misses"]], [h for h in hosts if h["misses"]]
    out = [f"{title}: {count(len(here), 'device')} answered the last scan, {ago(scan['ended'])}, which checked {count(len(scan['ports']), 'port')} on each." +
           (f" {len(away):,} more known from earlier didn't." if away else "")]
    out += [device_line(h) for h in (here + away)[:limit]]
    if len(hosts) > limit:
        out.append(f"... and {len(hosts) - limit} more. Search for a name, maker, or port to narrow it down.")
    notes = [f"- {called(h)} ({h['ip']}): {n}" for h in here for n in services.notes(h["ports"])]
    if notes:
        out += ["Worth knowing:"] + notes[:30]
    out += [f"Note: {n}" for n in scan["notes"]]
    if away:
        out.append("A device that didn't answer isn't necessarily off. Wi-Fi devices sleep and miss scans, so go by several misses in a row.")
    return "\n".join(out)


def changes_text(title, c):
    if c is None:
        return f"{title}: there is nothing to compare yet. It takes two finished scans."
    out = []
    for h in c["new"]:
        out.append(f"- NEW, never seen before: {device_line(h)}")
    for h in c["back"]:
        out.append(f"- Back: {device_line(h)}")
    for h in c["quiet"]:
        out.append(f"- Quiet: {called(h)} ({h['ip']}) {quiet(h) or 'did not answer the last scan'}")
    for h in c["moved"]:
        out.append(f"- Address changed: {called(h)} went from {h['from']} to {h['ip']}")
    for h in c["ports"]:
        bits = ([f"opened {', '.join(port_text(p, h['ports'][p]) for p in h['opened'])}"] if h["opened"] else []) + \
            ([f"no longer answers on {', '.join(map(str, h['closed']))}"] if h["closed"] else [])
        out.append(f"- Ports: {called(h)} ({h['ip']}) {' and '.join(bits)}")
    span = f"between the scans of {ago(c['since'])} and {ago(c['now'])}"
    return f"{title}: " + (f"{count(len(out), 'change')} {span}.\n" + "\n".join(out) if out else f"nothing changed {span}.")


def snmp_text(ip, d):
    s = d["system"]
    up = s["uptime"] // 100
    out = [f"{s['name'] or ip} ({ip}): {s['description'] or 'no description'}",
           f"Running for {count(up // 86400, 'day')}, {count(up % 86400 // 3600, 'hour')}." +
           (f" Location: {s['location']}." if s["location"] else "") + (f" Contact: {s['contact']}." if s["contact"] else "")]
    ports = d["interfaces"]
    out.append(f"{count(len(ports), 'interface')}, {sum(i['up'] for i in ports)} up:")
    for i in ports[:100]:
        speed = i["speed"]
        rate = f"{speed // 10**9} Gbit/s" if 10**9 <= speed < 4294967295 else f"{speed // 10**6} Mbit/s" if 10**6 <= speed < 10**9 else ""
        out.append(f"- {i['name']}" + (f" \"{i['label']}\"" if i["label"] else "") +
                   f": {'up' if i['up'] else 'turned off' if i['turned_off'] else 'down'}" + (f", {rate}" if rate and i["up"] else "") +
                   (f", {i['errors']:,} receive errors" if i["errors"] else ""))
    return "\n".join(out)


def map_text(nodes, links):
    if not nodes:
        return ("There is no map yet. The user adds a router or switch under Routers and switches in Lineman, "
                "and it reports what it is connected to.")
    names = {n["id"]: n["name"] for n in nodes}
    out = [f"{count(len(nodes), 'router or switch') if len(nodes) == 1 else str(len(nodes)) + ' routers and switches'}, {count(len(links), 'link')}."]
    out += [f"- {names[x['a']]} port {x['a_port']} <-> {names[x['b']]}" + (f" port {x['b_port']}" if x["b_port"] else "") for x in links]
    for n in nodes:
        if n["error"]:
            out.append(f"- {n['name']} ({n['ip']}) couldn't be read: {n['error']}")
        elif not n["read"]:
            out.append(f"- {n['name']}{' (' + n['ip'] + ')' if n['ip'] else ''} was reported by a neighbor, but it isn't on the user's list, so its own links aren't known.")
        elif not any(n["id"] in (x["a"], x["b"]) for x in links):
            out.append(f"- {n['name']} reports no neighbors. LLDP or CDP may be off on it.")
    return "\n".join(out)


def ping_text(target, ip, got):
    ok = [m for m in got if m is not None]
    who = target if target == ip else f"{target} ({ip})"
    if not ok:
        return f"{who} didn't answer any of {len(got)} pings. It may be off, or it may ignore pings."
    return f"{who} answered {len(ok)} of {len(got)} pings, {min(ok):.1f} to {max(ok):.1f} ms, average {sum(ok) / len(ok):.1f} ms." + (
        " Losing some means a weak or busy link." if len(ok) < len(got) else "")


def trace_text(target, ip, hops):
    out = [f"{h['hop']}. " + (f"{h['ip']}  {h['ms']:.1f} ms" if h["ip"] else "no answer") for h in hops]
    last = hops[-1] if hops else {"ip": None, "refused": False}
    end = (f"Reached {target} in {count(len(hops), 'hop')}." if last["ip"] == ip else
           f"{last['ip']} says it can't deliver to {target}." if last["refused"] else
           f"{target} itself didn't answer. The hops above are as far as the replies go. Silent hops are common and aren't a fault by themselves.")
    return "\n".join([end] + out)


def dns_text(r):
    if r["answers"]:
        return f"{r['question']} {r['kind']}, from {r['server']} in {r['ms']:.0f} ms:\n" + "\n".join(
            f"- {a['value']}  (kept for {a['ttl']} s)" for a in r["answers"])
    return f"{r['question']} {r['kind']}: {r['says']}. Asked {r['server']}."


def owner_text(r):
    return f"{r['about']}" + (f" (from {r['source']})" if r["source"] else "") + ":\n" + "\n".join(f"- {k}: {v}" for k, v in r["facts"].items())


def subnet_text(f):
    return (f"{f['network']} is a {f['kind']} network with {f['hosts']:,} usable addresses, {f['first']} to {f['last']}.\n"
            f"- Mask {f['mask']}, wildcard {f['wildcard']}, broadcast {f['broadcast']}" +
            (f"\n- Split in two: {' and '.join(f['halves'])}" if f.get("halves") else "") +
            (f"\n- Part of {f['parent']}" if f.get("parent") else ""))


def diagnosis_text(d):
    mark = {True: "OK  ", False: "FAIL", None: "NOTE"}
    return d["verdict"] + "\n" + "\n".join(f"[{mark[ok]}] {t}" for t, ok in d["steps"])
