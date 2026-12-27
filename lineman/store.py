"""What Lineman remembers: your networks, devices, and past scans. One SQLite file that the window
and the MCP server share. No GUI code."""
import contextlib
import csv
import ipaddress
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from . import services
from .net import Problem, clean

HOME = Path(os.environ.get("LINEMAN_HOME") or Path.home() / ".lineman")
KEEP = 60                                                 # scans kept for each target

TABLES = """
CREATE TABLE IF NOT EXISTS networks(cidr TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', vlan TEXT NOT NULL DEFAULT '',
  grp TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', ai_ok INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS scans(id INTEGER PRIMARY KEY, target TEXT NOT NULL, started REAL, ended REAL, ports TEXT,
  complete INTEGER, by TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS seen(scan INTEGER REFERENCES scans(id) ON DELETE CASCADE, ip TEXT, key TEXT, host TEXT,
  PRIMARY KEY(scan, ip));
CREATE INDEX IF NOT EXISTS seen_key ON seen(key);
CREATE INDEX IF NOT EXISTS scans_target ON scans(target, id);
CREATE TABLE IF NOT EXISTS devices(key TEXT PRIMARY KEY, label TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
  first REAL, last REAL);
CREATE TABLE IF NOT EXISTS gear(ip TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', read REAL, data TEXT, error TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS prefs(name TEXT PRIMARY KEY, value TEXT);
"""


def key_of(h):
    return h["mac"] or "ip:" + h["ip"]


def ip_order(ip):
    return int(ipaddress.IPv4Address(ip))


class Store:
    def __init__(self, path=None):
        self.path = Path(path or HOME / "lineman.db")
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(TABLES)

    @contextlib.contextmanager
    def _db(self):
        """A connection for one job, saved at the end. Threads and programs can each have one."""
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def pref(self, name, value=None):
        """Read a remembered setting, or save it."""
        with self._db() as db:
            if value is not None:
                db.execute("INSERT INTO prefs VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, json.dumps(value)))
                return value
            r = db.execute("SELECT value FROM prefs WHERE name=?", (name,)).fetchone()
            return json.loads(r[0]) if r else None

    # -- networks
    def networks(self):
        with self._db() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM networks")]
            last = {r["target"]: dict(r) for r in db.execute(
                "SELECT target, max(id) id, ended, (SELECT count(*) FROM seen WHERE scan=scans.id) devices "
                "FROM scans WHERE complete GROUP BY target")}
        for r in rows:
            r["ai_ok"] = bool(r["ai_ok"])
            r["scanned"], r["devices"] = (last[r["cidr"]]["ended"], last[r["cidr"]]["devices"]) if r["cidr"] in last else (None, None)
        return sorted(rows, key=lambda r: (r["grp"].lower(), ip_order(r["cidr"].split("/")[0])))

    def save_network(self, cidr, **what):
        """Add a network, or change what is given about one that is there."""
        try:
            cidr = str(ipaddress.IPv4Network(cidr.strip(), strict=False))
        except ValueError:
            raise Problem(f"{clean(cidr, 60)!r} isn't a network. Try 192.168.1.0/24.") from None
        what = {k: int(v) if k == "ai_ok" else clean(v, 200) for k, v in what.items() if k in ("name", "vlan", "grp", "note", "ai_ok")}
        with self._db() as db:
            new = db.execute("INSERT OR IGNORE INTO networks(cidr) VALUES(?)", (cidr,)).rowcount
            for k, v in what.items():
                db.execute(f"UPDATE networks SET {k}=? WHERE cidr=?", (v, cidr))
        return cidr, bool(new)

    def remove_network(self, cidr):
        with self._db() as db:
            db.execute("DELETE FROM networks WHERE cidr=?", (cidr,))

    def import_networks(self, text):
        """Networks from CSV with headings, or from pasted lines such as '10.1.20.0/24 VLAN 20 Cameras'.
        Returns (added, updated, [lines not understood]). The AI ticks are never imported."""
        lines = [x for x in text.lstrip("\ufeff").splitlines() if x.strip() and not x.lstrip().startswith("#")]
        added = updated = 0
        bad, head = [], None
        if lines:
            split = "\t" if "\t" in lines[0] else ";" if ";" in lines[0] else ","
            first = [c.strip().lower() for c in next(csv.reader([lines[0]], delimiter=split))]
            names = {"cidr": ("network", "subnet", "cidr", "prefix", "address"), "name": ("name", "description"),
                     "vlan": ("vlan", "vlan id", "vid"), "grp": ("group", "site", "location"), "note": ("note", "notes", "comment"),
                     "mask": ("mask", "netmask", "subnet mask")}
            found = {k: next((first.index(n) for n in opts if n in first), None) for k, opts in names.items()}
            if found["cidr"] is not None:
                head, lines = found, lines[1:]
        for line in lines:
            if head:
                cells = [c.strip() for c in next(csv.reader([line], delimiter=split))]
                got = {k: cells[i] for k, i in head.items() if i is not None and i < len(cells)}
                cidr, mask = got.pop("cidr", ""), got.pop("mask", "")
                cidr = f"{cidr}/{mask}" if mask and "/" not in cidr else cidr
            else:
                m = re.search(r"\d+\.\d+\.\d+\.\d+(?:\s*/\s*\d+|\s+255\.\d+\.\d+\.\d+)", line)
                cidr = re.sub(r"\s*/\s*|\s+", "/", m[0]) if m else ""
                rest = line.replace(m[0], " ", 1) if m else line
                v = re.search(r"\bvlan\s*#?(\d+)\b", rest, re.I)
                got = {"vlan": v[1] if v else ""}
                got["name"] = (rest.replace(v[0], " ", 1) if v else rest).strip(" \t,;-:|")
            got = {k: v for k, v in got.items() if v}     # an empty cell doesn't wipe what is there
            if "vlan" in got:
                got["vlan"] = re.sub(r"^vlan\s*", "", got["vlan"], flags=re.I)
            try:
                if "/" not in cidr:
                    raise Problem("no size")
                _, new = self.save_network(cidr, **got)
                added, updated = added + new, updated + (not new)
            except Problem:
                bad.append(clean(line, 80))
        return added, updated, bad

    def export_networks(self, f):
        w = csv.writer(f)
        w.writerow(["network", "name", "vlan", "group", "note"])
        for n in self.networks():
            w.writerow([n["cidr"], *(sheet_safe(n[k]) for k in ("name", "vlan", "grp", "note"))])

    def find_network(self, text):
        """The saved networks that a name, VLAN number, group, or address means."""
        text, rows = text.strip(), self.networks()
        if text.lower() in ("all", "*", ""):
            return rows
        try:
            want = ipaddress.IPv4Network(text, strict=False)
            exact = [n for n in rows if n["cidr"] == str(want)]
            return exact or [n for n in rows if want.subnet_of(ipaddress.IPv4Network(n["cidr"]))]
        except ValueError:
            pass
        low = text.lower()
        if v := re.fullmatch(r"(?:vlan\s*#?)?(\d+)", low):
            return [n for n in rows if n["vlan"] == v[1]]
        return ([n for n in rows if n["name"].lower() == low] or [n for n in rows if n["grp"].lower() == low]
                or [n for n in rows if low in f"{n['name']} {n['note']} {n['grp']}".lower()])

    def allowed(self, ips):
        """The addresses among these that are not in a network ticked for the AI."""
        ok = [ipaddress.IPv4Network(n["cidr"]) for n in self.networks() if n["ai_ok"]]
        return [ip for ip in ips if not any(ip in n for n in ok)]

    # -- scans
    def save_scan(self, scan, by="window"):
        hosts = list(scan.hosts.values())
        with self._db() as db:
            sid = db.execute("INSERT INTO scans(target,started,ended,ports,complete,by,notes) VALUES(?,?,?,?,?,?,?)",
                             (scan.target, scan.started, scan.ended, json.dumps(scan.ports), int(scan.complete), by,
                              json.dumps(scan.notes))).lastrowid
            for h in hosts:
                if h["mac"]:                              # known only by its address until now
                    db.execute("INSERT OR IGNORE INTO devices SELECT ?,label,note,first,last FROM devices WHERE key=?",
                               (h["mac"], "ip:" + h["ip"]))
                db.execute("INSERT INTO seen VALUES(?,?,?,?)", (sid, h["ip"], key_of(h), json.dumps(h)))
                db.execute("INSERT INTO devices(key,first,last) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET last=max(last,excluded.last)",
                           (key_of(h), scan.started, scan.ended))
            db.execute("DELETE FROM scans WHERE target=? AND id NOT IN (SELECT id FROM scans WHERE target=? ORDER BY id DESC LIMIT ?)",
                       (scan.target, scan.target, KEEP))
        return sid

    def scans(self, target=None, complete=True, limit=KEEP):
        with self._db() as db:
            rows = db.execute("SELECT * FROM scans WHERE (? IS NULL OR target=?) AND complete>=? ORDER BY id DESC LIMIT ?",
                              (target, target, int(complete), limit)).fetchall()
        return [{**dict(r), "ports": json.loads(r["ports"]), "notes": json.loads(r["notes"])} for r in rows]

    def newest(self):
        with self._db() as db:
            return db.execute("SELECT coalesce(max(id),0) FROM scans").fetchone()[0]

    def hosts(self, scan_id):
        with self._db() as db:
            rows = db.execute("SELECT s.key, s.host, d.label, d.note, d.first, d.last FROM seen s JOIN devices d USING(key) "
                              "WHERE scan=?", (scan_id,)).fetchall()
        return sorted((self._host(r) for r in rows), key=lambda h: ip_order(h["ip"]))

    @staticmethod
    def _host(r):
        h = json.loads(r["host"])
        h["maker"] = h["maker"] or services.maker(h["mac"])        # the list of makers grows
        h["ports"] = {int(p): v for p, v in h["ports"].items()}
        return {**h, "key": r["key"], "label": r["label"], "note": r["note"], "first": r["first"], "last": r["last"]}

    def view(self, target):
        """Everything known at a target: the last scan's devices, then the ones that were quiet in it.
        Each has `misses`: how many complete scans in a row it didn't answer."""
        scans = self.scans(target)
        if not scans:
            return None, []
        out, have, place = [], set(), {s["id"]: n for n, s in enumerate(scans)}
        with self._db() as db:
            rows = db.execute("SELECT s.scan, s.key, s.host, d.label, d.note, d.first, d.last FROM seen s JOIN devices d USING(key) "
                              "JOIN scans c ON c.id=s.scan WHERE c.target=? AND c.complete ORDER BY s.scan DESC", (target,)).fetchall()
        for r in rows:
            n = place.get(r["scan"])
            h = self._host(r) if n is not None else None
            if h is None or (n and r["key"] in have):
                continue
            if n and any(x["ip"] == h["ip"] and x["misses"] == 0 and "ip:" in x["key"] + h["key"] for x in out):
                continue                                  # the same device, once known by address and once by MAC
            have.add(r["key"])
            out.append({**h, "misses": n, "answered": scans[n]["ended"]})
        return scans[0], sorted(out, key=lambda h: (ip_order(h["ip"]), h["misses"]))

    def changes(self, target):
        """The last complete scan against the one before it, or None without two."""
        scans = self.scans(target, limit=2)
        if len(scans) < 2:
            return None
        now, was = ({h["key"]: h for h in self.hosts(s["id"])} for s in scans)
        for a, b in ((now, was), (was, now)):             # one side may know a device by its address only
            ips = {h["ip"]: k for k, h in b.items()}
            for k in [k for k in a if k.startswith("ip:") and k not in b and ips.get(a[k]["ip"]) not in (None, *a)]:
                h = a.pop(k)
                a[ips[h["ip"]]] = h
        both = set(scans[0]["ports"]) & set(scans[1]["ports"])
        quiet = {h["key"]: h for h in self.view(target)[1] if h["misses"]}
        out = {"since": scans[1]["ended"], "now": scans[0]["ended"], "new": [], "back": [], "quiet": [], "moved": [], "ports": []}
        for k, h in now.items():
            if k not in was:
                out["new" if h["first"] >= scans[0]["started"] - 1 else "back"].append(h)
                continue
            if h["ip"] != was[k]["ip"]:
                out["moved"].append({**h, "from": was[k]["ip"]})
            a, b = set(h["ports"]) & both, set(was[k]["ports"]) & both
            if a != b:
                out["ports"].append({**h, "opened": sorted(a - b), "closed": sorted(b - a)})
        out["quiet"] = [quiet.get(k, {**h, "misses": 1}) for k, h in was.items() if k not in now]
        return out

    # -- routers and switches
    def gear(self):
        with self._db() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM gear")]
        for r in rows:
            r["data"] = json.loads(r["data"]) if r["data"] else None
            r["name"] = r["name"] or (r["data"] or {}).get("system", {}).get("name") or r["ip"]
        return sorted(rows, key=lambda r: ip_order(r["ip"]))

    def save_gear(self, ip, name=None, data=None, error=""):
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO gear(ip) VALUES(?)", (ip,))
            if name is not None:
                db.execute("UPDATE gear SET name=? WHERE ip=?", (clean(name, 60), ip))
            if data:
                db.execute("UPDATE gear SET data=?, read=? WHERE ip=?", (json.dumps(data), time.time(), ip))
            db.execute("UPDATE gear SET error=? WHERE ip=?", (error, ip))

    def remove_gear(self, ip):
        with self._db() as db:
            db.execute("DELETE FROM gear WHERE ip=?", (ip,))

    # -- devices
    def label(self, key, label=None, note=None):
        with self._db() as db:
            for col, v in (("label", label), ("note", note)):
                if v is not None:
                    db.execute(f"UPDATE devices SET {col}=? WHERE key=?", (clean(v, 60 if col == "label" else 500), key))

    def find_device(self, text):
        """Devices whose label, name, address, MAC, maker, kind, or service matches, from each target's last scans.
        Each has `target`."""
        low, out, have = text.strip().lower(), [], set()
        mac = re.sub(r"[^0-9a-f]", "", low)
        # "Raspberry Pis" and "cameras" mean the same as one of them. Each word must fit
        single = [w[:-1] if w.endswith("s") and len(w) > 2 and not w.endswith("ss") else w for w in low.split()]
        port = int(low) if low.isdigit() and int(low) < 65536 else None
        targets = {s["target"]: s["id"] for s in reversed(self.scans(limit=10_000))}
        for target in targets:
            for h in self.view(target)[1]:
                words = " ".join([h["label"], h["name"], h["maker"], h["kind"], h["note"],
                                  *(f"{r['service']} {r.get('title', '')} {r.get('banner', '')} {r.get('server', '')}"
                                    for r in h["ports"].values())]).lower()
                hit = (port in h["ports"] if port else
                       not low or low == h["ip"] or low in words or (low.isascii() and not low.replace(".", "").isdigit() and all(w in words for w in single)) or
                       (len(mac) >= 6 and mac in h["mac"].replace(":", "").lower()))
                if hit and (h["key"], h["ip"]) not in have:
                    have.add((h["key"], h["ip"]))
                    out.append({**h, "target": target})
        exact = [h for h in out if low in (h["ip"], h["label"].lower(), h["name"].lower(), h["mac"].lower())]
        return exact or out


def sheet_safe(v):
    """A spreadsheet runs a cell that starts like a formula. A device chose some of these texts."""
    v = str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v


def export_devices(hosts, f):
    w = csv.writer(f)
    w.writerow(["ip", "label", "name", "mac", "maker", "likely kind", "open ports", "answered last scan", "last answer", "note"])
    for h in hosts:
        w.writerow([h["ip"], *(sheet_safe(h[k]) for k in ("label", "name", "mac", "maker", "kind")), " ".join(map(str, h["ports"])),
                    "no" if h.get("misses") else "yes", time.strftime("%Y-%m-%d %H:%M", time.localtime(h.get("answered") or h["last"])),
                    sheet_safe(h["note"])])
