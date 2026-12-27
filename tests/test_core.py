"""Everything that needs no network."""
import io
import socket
import threading

import pytest

from lineman import answers, gear, net, services, snmp, store, tools
from lineman.jobs import ports_for

A, B, C = "00:80:77:31:C2:30", "B8:27:EB:4A:10:15", "24:0A:C4:5E:90:71"


def test_targets():
    assert len(net.parse_target("192.168.1.0/24")[1]) == 254
    assert net.parse_target("192.168.1.77/24")[0] == "192.168.1.0/24"
    assert net.parse_target("192.168.1.*")[0] == "192.168.1.0/24"
    assert [str(i) for i in net.parse_target("10.0.0.254 - 10.0.1.1")[1]] == ["10.0.0.254", "10.0.0.255", "10.0.1.0", "10.0.1.1"]
    assert len(net.parse_target("10.0.0.1-3, 10.0.0.3-5")[1]) == 5
    for bad in ("", "10.0.0.0/8", "10.0.0.9-2", "10.0.0.300", "10.0.0.0/33", "fe80::1"):
        with pytest.raises(net.Problem):
            net.parse_target(bad)


def test_ports():
    assert ports_for("80, 22,8000-8002") == [22, 80, 8000, 8001, 8002]
    assert ports_for("") == services.COMMON
    for bad in ("0", "70000", "9-3", "ssh"):
        with pytest.raises(net.Problem):
            ports_for(bad)


def test_mac_text():
    assert net.mac_text("0:80:77:31:c2:30") == A == net.mac_text("00-80-77-31-C2-30")
    assert net.mac_text("ff:ff:ff:ff:ff:ff") == net.mac_text("01:00:5e:00:00:fb") == net.mac_text("") == ""


def test_text_from_a_device_is_made_safe():
    assert net.clean("a\x1b[2J\u202eb\nc") == "a [2J b c"
    assert store.sheet_safe("=cmd()") == "'=cmd()"


WINDOWS_ARP = """
Interface: 192.168.1.50 --- 0xb
  Internet Address      Physical Address      Type
  192.168.1.1           00-0c-42-11-20-01     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
"""
WINDOWS_ROUTE = """
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.50     35
          0.0.0.0          0.0.0.0      172.16.0.1      172.16.0.9      281
"""


def test_windows_tables(monkeypatch):
    monkeypatch.setattr(net.sys, "platform", "win32")
    monkeypatch.setattr(net, "run", lambda *a, **k: WINDOWS_ARP)
    assert net.neighbors() == {"192.168.1.1": ("00:0C:42:11:20:01", False)}
    monkeypatch.setattr(net, "run", lambda *a, **k: WINDOWS_ROUTE)
    monkeypatch.setattr(net.os, "name", "nt")
    assert net.gateway() == "192.168.1.1"


def test_import_with_headings(keep):
    text = "Name;Subnet;Mask;VLAN ID;Site\nCameras;10.1.20.0;255.255.255.0;VLAN 20;North\nPhones;10.1.30.0/24;;30;North\nx;oops;;1;\n"
    assert keep.import_networks(text) == (2, 0, ["x;oops;;1;"])
    n = keep.networks()[0]
    assert (n["cidr"], n["name"], n["vlan"], n["grp"], n["ai_ok"]) == ("10.1.20.0/24", "Cameras", "20", "North", False)


def test_import_pasted_lines_and_export(keep):
    assert keep.import_networks("10.1.20.0/24 VLAN 20 Cameras\n10.1.30.0 255.255.255.0 - Phones\n10.1.40.0/24\n") == (3, 0, [])
    assert [(n["vlan"], n["name"]) for n in keep.networks()] == [("20", "Cameras"), ("", "Phones"), ("", "")]
    keep.save_network("10.1.20.0/24", ai_ok=True, note="keep me")
    out = io.StringIO()
    keep.export_networks(out)
    assert keep.import_networks(out.getvalue()) == (0, 3, [])
    first = keep.networks()[0]
    assert first["note"] == "keep me" and first["ai_ok"]


def test_an_import_cannot_tick_the_ai_box(keep):
    keep.import_networks("network,name,ai_ok,claude\n10.1.20.0/24,Cameras,1,yes\n")
    assert not keep.networks()[0]["ai_ok"]


def test_find_network(keep):
    keep.import_networks("network,name,vlan,group\n10.1.20.0/24,Cameras,20,North\n10.1.30.0/24,Phones,30,North\n10.2.20.0/24,Cameras south,20,South")
    find = lambda t: [n["cidr"] for n in keep.find_network(t)]
    assert find("vlan 20") == find("20") == ["10.1.20.0/24", "10.2.20.0/24"]
    assert find("cameras") == ["10.1.20.0/24"]
    assert find("north") == ["10.1.20.0/24", "10.1.30.0/24"]
    assert find("10.1.30.64/26") == ["10.1.30.0/24"]
    assert len(find("all")) == 3 and find("nothing") == []


def test_changes(keep, scanned, host):
    t = "10.0.0.0/24"
    scanned(t, [host("10.0.0.1", A, ports=[22, 80]), host("10.0.0.2", B)])
    assert keep.changes(t) is None
    scanned(t, [host("10.0.0.1", A, ports=[80, 443]), host("10.0.0.3", C)])
    c = keep.changes(t)
    assert [h["mac"] for h in c["new"]] == [C] and [h["mac"] for h in c["quiet"]] == [B]
    assert c["ports"][0]["opened"] == [443] and c["ports"][0]["closed"] == [22]
    scanned(t, [host("10.0.0.9", A, ports=[80, 443]), host("10.0.0.2", B)])
    c = keep.changes(t)
    assert [h["mac"] for h in c["back"]] == [B] and not c["new"]
    assert (c["moved"][0]["from"], c["moved"][0]["ip"]) == ("10.0.0.1", "10.0.0.9")
    assert "went from 10.0.0.1 to 10.0.0.9" in answers.changes_text("Lab", c)


def test_only_ports_that_both_scans_checked_are_compared(keep, scanned, host):
    scanned("t", [host("10.0.0.1", A, ports=[22, 80])], ports=[22, 80])
    scanned("t", [host("10.0.0.1", A, ports=[80])], ports=[80, 443])
    assert keep.changes("t")["ports"] == []


def test_misses_are_counted_and_stopped_scans_are_not(keep, scanned, host):
    scanned("t", [host("10.0.0.1", A), host("10.0.0.2", B)])
    scanned("t", [host("10.0.0.1", A)])
    scanned("t", [], complete=False)
    scanned("t", [host("10.0.0.1", A)])
    _, hosts = keep.view("t")
    assert [(h["mac"], h["misses"]) for h in hosts] == [(A, 0), (B, 2)]
    assert "hasn't answered the last 2 scans" in answers.quiet(hosts[1])


def test_learning_a_mac_later_is_not_a_new_device(keep, scanned, host):
    scanned("t", [host("10.0.0.5")])
    keep.label("ip:10.0.0.5", "Door camera", "by the gate")
    scanned("t", [host("10.0.0.5", A)])
    c = keep.changes("t")
    assert not c["new"] and not c["quiet"] and not c["back"]
    h, = keep.view("t")[1]
    assert (h["label"], h["note"], h["misses"]) == ("Door camera", "by the gate", 0)
    scanned("t", [host("10.0.0.5")])                      # the router couldn't be asked this time
    c = keep.changes("t")
    assert not c["new"] and not c["quiet"] and not c["back"] and len(keep.view("t")[1]) == 1


def test_find_device(keep, scanned, host):
    scanned("10.0.0.0/24", [host("10.0.0.1", A, "label-01", [23]), host("10.0.0.10", B, "pi")])
    scanned("10.0.1.0/24", [host("10.0.1.1", C, "sensor", [80])])
    find = lambda t: [h["ip"] for h in keep.find_device(t)]
    assert find("10.0.0.1") == ["10.0.0.1"]               # not 10.0.0.10
    assert find("telnet") == find("23") == find("00-80-77-31-c2-30") == ["10.0.0.1"]
    assert find("Raspberry Pis") == ["10.0.0.10"] and find("telnets") == ["10.0.0.1"] and find("raspberry telnet") == []
    assert find("10.0.0") == [] and find("raspberry") == ["10.0.0.10"] and find("sensor") == ["10.0.1.1"]
    assert keep.find_device("sensor")[0]["target"] == "10.0.1.0/24"


def test_old_scans_are_dropped(keep, scanned, host, monkeypatch):
    monkeypatch.setattr(store, "KEEP", 3)
    for _ in range(6):
        scanned("t", [host("10.0.0.1", A)])
    assert len(keep.scans("t", limit=99)) == 3


def test_subnets():
    f = net.subnet_facts("10.0.160.5 255.255.240.0")
    assert (f["network"], f["first"], f["last"], f["hosts"]) == ("10.0.160.0/20", "10.0.160.1", "10.0.175.254", 4094)
    assert net.subnet_facts("10.0.0.0/31")["hosts"] == 2 and net.subnet_facts("10.0.0.1/32")["hosts"] == 1
    assert "Tailscale" in net.subnet_facts("100.93.0.0/16")["kind"] and net.subnet_facts("8.8.8.0/24")["kind"] == "public"


# -- a switch made of paper
class Switch(threading.Thread):
    """Answers SNMP v2c from {oid: (tag, bytes)}."""

    def __init__(self, table):
        super().__init__(daemon=True)
        self.rows = sorted((tuple(map(int, k.split("."))), v) for k, v in table.items())
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.start()

    def run(self):
        while True:
            try:
                data, who = self.sock.recvfrom(65535)
            except OSError:
                return
            _, b, _ = snmp._read(data)
            _, _, at = snmp._read(b)
            _, name, at = snmp._read(b, at)
            kind, pdu, _ = snmp._read(b, at)
            if name != b"paper":
                continue
            _, rid, at = snmp._read(pdu)
            _, _, at = snmp._read(pdu, at)
            _, each, at = snmp._read(pdu, at)
            _, binds, _ = snmp._read(pdu, at)
            out, at = b"", 0
            while at < len(binds):
                _, row, at = snmp._read(binds, at)
                want = tuple(map(int, snmp._value(6, snmp._read(row)[1]).split(".")))
                if kind == 0xA0:
                    got = [(want, dict(self.rows).get(want, (0x81, b"")))]
                else:
                    got = [r for r in self.rows if r[0] > want][:max(1, each[-1])] or [(want, (0x82, b""))]
                for oid, (tag, v) in got:
                    out += snmp._tlv(0x30, snmp._oid(".".join(map(str, oid))) + snmp._tlv(tag, v))
            self.sock.sendto(snmp._tlv(0x30, snmp._int(1) + snmp._tlv(4, name) + snmp._tlv(
                0xA2, snmp._tlv(2, rid) + snmp._int(0) + snmp._int(0) + snmp._tlv(0x30, out))), who)


def paper_switch():
    text = lambda s: (4, s.encode())
    num = lambda n, tag=2: (tag, n.to_bytes(4, "big"))
    raw = lambda mac: (4, bytes.fromhex(mac.replace(":", "")))
    t = {"1.3.6.1.2.1.1.1.0": text("Paper switch"), "1.3.6.1.2.1.1.3.0": num(8_640_000, 0x43), "1.3.6.1.2.1.1.5.0": text("sw-1.example")}
    for i in (1, 2, 3):
        t[f"1.3.6.1.2.1.2.2.1.2.{i}"] = text(f"GigabitEthernet0/{i}")
        t[f"1.3.6.1.2.1.2.2.1.5.{i}"] = num(10**9, 0x42)
        t[f"1.3.6.1.2.1.2.2.1.7.{i}"] = num(1)
        t[f"1.3.6.1.2.1.2.2.1.8.{i}"] = num(1 if i < 3 else 2)
        t[f"1.3.6.1.2.1.31.1.1.1.1.{i}"] = text(f"Gi0/{i}")
        t[f"1.3.6.1.2.1.17.1.4.1.2.{i + 100}"] = num(i)
    lldp = "1.0.8802.1.1.2.1."
    t[lldp + "3.7.1.3.1"] = text("Gi0/1")
    t[lldp + "4.1.1.4.0.1.9"] = num(4)
    t[lldp + "4.1.1.5.0.1.9"] = raw("00:0C:42:11:20:01")
    t[lldp + "4.1.1.7.0.1.9"] = text("ether2")
    t[lldp + "4.1.1.9.0.1.9"] = text("gw-main")
    t[lldp + "4.2.1.3.0.1.9.1.4.10.99.0.1"] = num(2)
    cdp = "1.3.6.1.4.1.9.9.23.1.2.1.1."
    t[cdp + "4.2.1"] = (4, bytes([10, 99, 0, 7]))
    t[cdp + "6.2.1"] = text("ap-7.example")
    t[cdp + "7.2.1"] = text("eth0")
    t["1.3.6.1.2.1.4.22.1.2.1.10.20.0.9"] = raw(A)
    for mac, port in ((A, 103), (B, 102), (C, 102)):
        t["1.3.6.1.2.1.17.4.3.1.2." + ".".join(str(int(x, 16)) for x in mac.split(":"))] = num(port)
    return Switch(t)


def test_reading_a_switch():
    sw = paper_switch()
    d = snmp.everything("127.0.0.1", "paper", sw.port)
    assert d["system"]["name"] == "sw-1.example" and [i["up"] for i in d["interfaces"]] == [True, True, False]
    assert d["arp"] == {"10.20.0.9": A}
    assert d["macs"] == {A: "Gi0/3", B: "Gi0/2", C: "Gi0/2"}
    one, two = d["neighbors"]
    assert (one["by"], one["port"], one["name"], one["ip"], one["their_port"], one["mac"]) == (
        "LLDP", "Gi0/1", "gw-main", "10.99.0.1", "ether2", "00:0C:42:11:20:01")
    assert (two["by"], two["port"], two["name"], two["ip"], two["their_port"]) == ("CDP", "Gi0/2", "ap-7.example", "10.99.0.7", "eth0")
    assert "Running for 1 day, 0 hours" in answers.snmp_text("127.0.0.1", d)
    with pytest.raises(net.Problem, match="SNMP"):
        snmp.info("127.0.0.1", "wrong", sw.port)


def test_the_map_draws_each_cable_once(keep):
    def box(ip, name, *near):
        keep.save_gear(ip, data={"system": {"name": name, "description": "", "uptime": 0}, "interfaces": [], "arp": {}, "macs": {}, "neighbors": [
            {"port": p, "name": n, "ip": i, "mac": "", "their_port": t, "about": "", "by": "LLDP"} for p, n, i, t in near]})
    box("10.0.0.1", "gw", ("ether2", "core.example", "", "GigabitEthernet0/1"), ("ether3", "core.example", "", "GigabitEthernet0/2"))
    box("10.0.0.2", "core", ("Gi0/1", "gw", "10.0.0.1", "ether2"), ("Gi0/2", "gw", "10.0.0.1", "ether3"), ("Gi0/9", "ap", "10.0.0.9", "eth0"))
    nodes, links = gear.network_map(keep)
    assert sorted(n["name"] for n in nodes) == ["ap", "core", "gw"] and len(links) == 3
    assert "gw port ether2 <-> core port GigabitEthernet0/1" in answers.map_text(nodes, links)


def test_the_port_a_device_is_really_on(keep):
    base = {"system": {"name": "", "description": "", "uptime": 0}, "interfaces": [], "arp": {}}
    keep.save_gear("10.0.0.2", "core", {**base, "macs": {A: "Gi0/1", B: "Gi0/1", C: "Gi0/1"},
                                        "neighbors": [{"port": "Gi0/1", "name": "sw", "ip": "10.0.0.3", "their_port": "", "mac": "", "about": "", "by": "LLDP"}]})
    keep.save_gear("10.0.0.3", "sw", {**base, "macs": {A: "Gi0/7", B: "Gi0/8"}, "neighbors": []})
    best = gear.plugged_in(keep, A)[0]
    assert (best["switch"], best["port"], best["shared"]) == ("sw", "Gi0/7", 1)


def test_who_owns_a_private_address_sends_nothing(monkeypatch):
    monkeypatch.setattr(tools.urllib.request, "urlopen", None)
    assert "private" in tools.owner("10.1.2.3")["facts"]["use"]


def test_guesses_say_why():
    assert services.guess("", {9100: {}}, "", "") == ("Printer", "it has a printer port open")
    assert services.guess("Espressif Inc.", {}, "", C)[0] == "ESP32 or ESP8266"
    assert services.guess("", {80: {}}, "", "") == ("", "")
    assert services.maker(B).startswith("Raspberry Pi") and services.maker("DA:00:00:00:00:01") == "Private address"


def test_makers():
    assert services.maker("94:A9:90:00:00:01").startswith("Espressif")
    assert services.maker("C8:5C:E2:7A:BC:DE").startswith("SYNERGY")      # a small maker inside a shared block
    assert services.maker("") == ""


def test_what_it_is_comes_before_what_it_does():
    ports = {22: {"banner": "SSH-2.0-OpenSSH Debian"}, 80: {"title": "OctoPrint Login"}, 631: {}, 8554: {}}
    assert services.guess(services.maker(B), ports, "shop.lan", B) == ("Raspberry Pi with OctoPrint", "of its maker")
    assert services.guess("", ports, "shop.lan", "")[0] == "Camera"


@pytest.mark.parametrize("name,kind", [
    ("Pat-s-S25-Ultra.lan", "Samsung phone (Android)"), ("Pat-s-S24", "Samsung phone (Android)"), ("Galaxy-A54-5G", "Samsung phone (Android)"),
    ("Pat-s-Galaxy-Tab-S9.lan", "Samsung tablet (Android)"), ("Pixel-9-Pro", "Google phone (Android)"), ("Pats-iPhone", "iPhone"),
    ("Pats-iPad.lan", "iPad"), ("nas-s25.lan", ""), ("switch-a24", ""), ("pixelserver", ""), ("tools-20", "")])
def test_phones_by_name(name, kind):
    assert services.guess("Private address", {80: {}}, name, "DA:00:00:00:00:01")[0] == kind


def test_a_lost_arp_reply_on_windows_is_made_up_for(monkeypatch):
    """One reply comes the first time, one is in the system's table, one comes on the second try, one never does."""
    import asyncio
    from types import SimpleNamespace

    from lineman import icmp, scan
    asked = []

    def send_arp(ip):
        asked.append(ip)
        return {"10.0.0.1": A, "10.0.0.3": C}.get(ip, "") if ip != "10.0.0.3" or asked.count(ip) > 1 else ""
    monkeypatch.setattr(scan, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(icmp, "send_arp", send_arp)
    monkeypatch.setattr(net, "neighbors", lambda: {"10.0.0.2": (B, False), "10.0.0.9": (B, False)})
    s = scan.Scan("10.0.0.0/28")

    async def go():
        s.pool, s.own, s.way_out, s.near = scan.ThreadPoolExecutor(4), {}, "", {str(i) for i in s.ips}
        for n in (1, 2, 3, 4):
            s._alive(f"10.0.0.{n}", "ping", 1.0)
        await s._arp(lambda: [])
    asyncio.run(go())
    assert {ip: h["mac"] for ip, h in s.hosts.items()} == {"10.0.0.1": A, "10.0.0.2": B, "10.0.0.3": C, "10.0.0.4": ""}


def test_a_mac_missed_once_is_kept_from_last_time(keep, scanned, host, monkeypatch):
    from lineman import jobs, scan
    scanned("10.0.0.0/24", [host("10.0.0.5", B, "pi"), host("10.0.0.6", C, "sensor")])

    def run(self):
        self.started = self.ended = 2_000_000.0
        self.own, self.way_out = {}, ""
        self.hosts = {"10.0.0.5": host("10.0.0.5", "", "pi"), "10.0.0.6": host("10.0.0.6", "", "someone-else")}
    monkeypatch.setattr(scan.Scan, "run", run)
    jobs.Jobs(keep, "test").start("10.0.0.0/24").done.wait(5)
    now = {h["ip"]: h["mac"] for h in keep.view("10.0.0.0/24")[1] if not h["misses"]}
    assert now == {"10.0.0.5": B, "10.0.0.6": ""}


def test_windows_11_is_not_called_10(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(net.sys, "platform", "win32")
    monkeypatch.setattr("platform.release", lambda: "10")
    monkeypatch.setattr("platform.win32_ver", lambda: ("2022Server", "", "", ""))
    for build, kind, says in ((26100, 1, "Windows 11"), (19045, 1, "Windows 10"), (20348, 3, "Windows Server 2022")):
        monkeypatch.setattr(net.sys, "getwindowsversion", lambda: SimpleNamespace(build=build, product_type=kind), raising=False)
        assert net.this_system() == says


def test_what_is_known_is_not_called_likely(host):
    line = lambda kind: answers.device_line({**host("10.0.0.1"), "kind": kind})
    assert "likely" not in line("This computer (Windows 11)") and "likely" not in line("Router")
    assert "likely" in line("Router or access point") and "likely" in line("Raspberry Pi")


def test_a_mac_is_noted_before_a_failed_request_wipes_it(monkeypatch):
    """The phone answers the ping, then sleeps: the ARP request fails and clears the system's entry."""
    import asyncio
    from types import SimpleNamespace

    from lineman import icmp, probes, scan
    table = {"10.0.0.1": (A, False), "10.0.0.2": (B, False)}

    def send_arp(ip):
        table.pop(ip, None)
        return ""

    async def silent(*a):
        return probes.SILENT
    monkeypatch.setattr(scan, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(icmp, "send_arp", send_arp)
    monkeypatch.setattr(icmp, "sweep", lambda ips, *a: {ip: 210.0 for ip in ips if ip == "10.0.0.1"})
    monkeypatch.setattr(probes, "is_open", silent)
    monkeypatch.setattr(net, "neighbors", lambda: dict(table))
    s = scan.Scan("10.0.0.0/29")

    async def go():
        s.pool, s.slots, s.own, s.way_out, s.near = scan.ThreadPoolExecutor(4), asyncio.Semaphore(9), {}, "", {str(i) for i in s.ips}
        await s._find()
    asyncio.run(go())
    assert {ip: h["mac"] for ip, h in s.hosts.items()} == {"10.0.0.1": A}      # and .2, a leftover entry, is not a device
