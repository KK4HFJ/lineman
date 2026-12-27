"""Your routers and switches: reading them, and what the answers add up to. Reads only, never changes a setting.
SNMP community names live in the computer's own password store, nowhere else."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import snmp
from .net import Problem

FRESH = 300                                               # seconds a reading is good for
_reading = threading.Lock()


def _keys():
    import keyring
    return keyring


def remember(ip, community):
    try:
        _keys().set_password("lineman-snmp", ip, community)
    except Exception as e:                                # keyring raises many kinds, by system
        raise Problem("This computer's password store isn't available, so the SNMP name can't be saved. "
                      f"({type(e).__name__})") from None


def community(ip):
    try:
        return _keys().get_password("lineman-snmp", ip) or "public"
    except Exception:
        return "public"


def forget(ip):
    try:
        _keys().delete_password("lineman-snmp", ip)
    except Exception:                                     # it was never saved
        pass


def read(store, ip):
    """Ask one router or switch for everything, and remember the answer."""
    try:
        data = snmp.everything(ip, community(ip))
        store.save_gear(ip, data=data)
        return data
    except Problem as e:
        store.save_gear(ip, error=str(e))
        raise


def refresh(store, older=FRESH):
    """Read the ones whose last answer is older than that. Returns them all."""
    with _reading:
        old = [g["ip"] for g in store.gear() if time.time() - (g["read"] or 0) > older]

        def one(ip):
            try:
                read(store, ip)
            except Problem:
                pass
        if old:
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(one, old))
    return store.gear()


def arp(store):
    """{ip: mac} from all routers together."""
    out = {}
    for g in refresh(store):
        if g["data"] and not g["error"]:
            out |= g["data"]["arp"]
    return out


def short(name):
    """sw1.example.net and SW1 are the same switch."""
    return name if name.replace(".", "").isdigit() else name.split(".")[0]


def network_map(store):
    """(nodes, links). A node is {id, name, ip, read, about}; a link is {a, a_port, b, b_port}, each cable once."""
    nodes, links, by = {}, [], {}
    rows = [g for g in store.gear()]
    for g in rows:
        nodes[g["ip"]] = {"id": g["ip"], "name": g["name"], "ip": g["ip"], "read": bool(g["data"]), "error": g["error"],
                          "about": (g["data"] or {}).get("system", {}).get("description", "")}
        by[short(g["name"]).lower()] = by[g["ip"]] = g["ip"]
        if g["data"] and g["data"]["system"]["name"]:
            by[short(g["data"]["system"]["name"]).lower()] = g["ip"]
    for g in rows:
        for n in (g["data"] or {}).get("neighbors", []):
            name = short(n["name"]).lower()
            other = by.get(n["ip"]) or by.get(name)
            if other is None:
                other = by[name] = n["ip"] or name
                if n["ip"]:
                    by[n["ip"]] = other
                nodes[other] = {"id": other, "name": n["name"], "ip": n["ip"], "read": False, "error": "", "about": n["about"]}
            if other == g["ip"]:
                continue
            link = {"a": g["ip"], "a_port": n["port"], "b": other, "b_port": n["their_port"]}
            twin = next((x for x in links if x["a"] == other and x["b"] == g["ip"] and
                         (_port(x["a_port"], link["b_port"]) or _port(x["b_port"], link["a_port"]))), None)
            if twin is None and link not in links:
                links.append(link)
    return list(nodes.values()), links


def _port(a, b):
    """GigabitEthernet0/1 and Gi0/1 are the same port."""
    split = lambda t: (t.rstrip("0123456789/.:")[:2].lower(), t[len(t.rstrip("0123456789/.:")):])
    return bool(a and b) and (a == b or split(a) == split(b))


def networks_behind(store, g):
    """The saved networks a router has lately talked to devices on."""
    import ipaddress
    ips = [ipaddress.IPv4Address(ip) for ip in (g["data"] or {}).get("arp", {})]
    return [n for n in store.networks() if any(ip in ipaddress.IPv4Network(n["cidr"]) for ip in ips)]


def plugged_in(store, mac):
    """[{switch, port, shared}] where switches hear this MAC, the likeliest port first. A port with many MACs
    is a link to another switch, so the port with the fewest is where the device really is."""
    out = []
    for g in store.gear():
        table = (g["data"] or {}).get("macs", {})
        if mac in table:
            port = table[mac]
            uplink = any(n["port"] == port for n in g["data"]["neighbors"])
            out.append({"switch": g["name"], "port": port, "shared": sum(p == port for p in table.values()), "uplink": uplink})
    return sorted(out, key=lambda x: (x["uplink"], x["shared"]))
