"""Real packets, on a fake network. Linux and root only: see lab.py."""
import os
import subprocess
import sys
import time

import pytest

import lab
from lineman.store import Store

pytestmark = pytest.mark.skipif(not lab.usable(), reason="needs Linux, root, nftables, and snmpd")


@pytest.fixture(scope="module")
def net_lab():
    x = lab.Lab()
    try:
        yield x.up()
    finally:
        x.down()


@pytest.fixture(scope="module")
def cli(net_lab, tmp_path_factory):
    home = tmp_path_factory.mktemp("home")

    def run(*args, code=0):
        r = subprocess.run(["ip", "netns", "exec", "lm-me", sys.executable, "-m", "lineman.cli", *args], capture_output=True, text=True,
                           env={**os.environ, "LINEMAN_HOME": str(home)}, timeout=120)
        assert r.returncode == code, r.stdout + r.stderr
        return r.stdout + r.stderr
    run.home = home
    run("add", "10.9.1.0/24", "--name", "Shop", "--vlan", "10")
    run("add", "10.9.2.0/24", "--name", "Far", "--vlan", "20")
    return run


@pytest.fixture(scope="module")
def shop(cli):
    cli("scan", "VLAN 10")
    return {h["ip"]: h for h in Store(cli.home / "lineman.db").view("10.9.1.0/24")[1]}


def test_finds_every_device(shop):
    assert set(shop) == {f"10.9.1.{n}" for n in (1, 2, 10, 20, 30, 40, 50)}
    assert all(h["mac"] for h in shop.values())


def test_a_firewalled_device_is_found_by_arp_alone(shop):
    assert shop["10.9.1.20"]["how"] == ["arp"] and not shop["10.9.1.20"]["ports"]


def test_a_device_that_loses_packets_is_found_with_its_port(shop):
    assert 80 in shop["10.9.1.50"]["ports"]
    assert "loss" not in shop["10.9.1.10"]


def test_what_is_behind_the_ports(shop):
    web, old = shop["10.9.1.10"]["ports"], shop["10.9.1.40"]["ports"]
    assert web[80]["title"] == "Shop & Yard" and web[22]["banner"].startswith("SSH-2.0-OpenSSH")
    assert old[23]["banner"] == "login:" and old[8443]["tls"]["for"] == "old.example" and old[8443]["tls"]["days_left"] < 0


def test_nothing_is_ever_sent_to_a_printer(shop, net_lab):
    assert set(shop["10.9.1.30"]["ports"]) == {502, 515, 9100}
    assert not net_lab.log.exists()


def test_behind_a_router(cli):
    out = cli("scan", "Far")
    assert "10.9.2.5" in out and "behind a router" in out


def test_ping_and_trace(cli):
    assert "4 of 4 pings" in cli("ping", "10.9.2.5")
    assert "Reached 10.9.2.5 in 2 hops" in cli("trace", "10.9.2.5")


@pytest.mark.parametrize("args,says", [
    (("10.9.1.10", "80"), "is up and port 80 accepts connections"), (("10.9.1.10", "81"), "nothing is listening on port 81"),
    (("10.9.1.20", "80"), "Its own firewall is the likely reason"), (("10.9.1.99",), "doesn't answer anything"),
    (("10.9.2.77",), "The path is good as far as the router 10.9.1.1, which says"), (("10.9.2.5",), "answers normally")])
def test_diagnose(cli, args, says):
    assert says in cli("diagnose", *args)


def test_a_real_snmp_agent(net_lab):
    code = "from lineman import snmp; d = snmp.everything('10.9.1.1', 'shopnet'); print(d['system']['name'], [i['name'] for i in d['interfaces']], d['arp'])"
    out = subprocess.run(["ip", "netns", "exec", "lm-me", sys.executable, "-c", code], capture_output=True, text=True).stdout
    assert out.startswith("edge-router ['lo', 'lan1', 'lan2']") and "10.9.2.5" in out


def test_the_http_server(cli, net_lab):
    p = subprocess.Popen(["ip", "netns", "exec", "lm-me", sys.executable, "-m", "lineman.cli", "serve", "--address", "10.9.1.2"],
                         env={**os.environ, "LINEMAN_HOME": str(cli.home)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    code = """if 1:
        import sys, json, urllib.request, urllib.error
        r = urllib.request.Request("http://10.9.1.2:47331/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "status", "arguments": {}}}).encode(), {"Content-Type": "application/json",
            "Accept": "application/json, text/event-stream", **({"Authorization": "Bearer " + sys.argv[1]} if sys.argv[1] else {})})
        try: print(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(r).read().decode())
        except urllib.error.HTTPError as e: print(e.code, e.read().decode())"""
    ask = lambda t: subprocess.run(["ip", "netns", "exec", "lm-web", sys.executable, "-c", code, t], capture_output=True, text=True)
    try:
        for _ in range(40):
            time.sleep(0.25)
            if "Connection refused" not in (r := ask("wrong")).stderr:
                break
        assert r.stdout.startswith("401")
        assert ask("").stdout.startswith("401")           # no token at all
        assert "2 saved networks" in (r := ask((cli.home / "token").read_text())).stdout, r
    finally:
        p.terminate()
