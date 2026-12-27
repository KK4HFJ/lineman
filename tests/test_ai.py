"""What an AI may and may not do."""
import json

import anyio
import pytest

from lineman import icmp, mcpserver, mcptools, scan, store
from lineman.mcptools import Desk

A, B = "00:80:77:31:C2:30", "B8:27:EB:4A:10:15"


@pytest.fixture
def desk(keep, monkeypatch):
    def never(*a, **k):
        raise AssertionError("a packet would have been sent")
    monkeypatch.setattr(scan.Scan, "run", never)
    keep.import_networks("network,name,vlan\n10.1.20.0/24,Cameras,20\n10.1.30.0/24,Phones,30")
    return Desk(keep)


@pytest.mark.parametrize("network", ["Cameras", "VLAN 20", "10.1.20.0/24", "10.1.20.5", "10.1.20.0/25", "8.8.8.0/24", "all",
                                     "10.1.30.250-10.1.31.5", "10.1.30.1,10.1.20.1"])
def test_nothing_is_sent_to_networks_that_are_not_ticked(desk, network):
    desk.store.save_network("10.1.30.0/24", ai_ok=network != "all")
    text, failed = desk.call("scan", {"network": network})
    assert failed and "ticked" in text


def test_all_means_the_ticked_ones(desk, monkeypatch):
    desk.store.save_network("10.1.30.0/24", ai_ok=True)
    ran = []

    def run(self):
        ran.append(self.target)
        self.started = self.ended = 1.0
    monkeypatch.setattr(scan.Scan, "run", run)
    text, failed = desk.call("scan", {"network": "all"})
    assert not failed and ran == ["10.1.30.0/24"] and "Not scanned" in text and "Cameras" in text


def test_a_name_is_checked_by_where_it_points(desk, monkeypatch):
    desk.store.save_network("10.1.30.0/24", ai_ok=True)
    monkeypatch.setattr(mcptools.net, "resolve", lambda h: "93.184.216.34")
    text, failed = desk.call("scan", {"network": "phones.example"})
    assert failed and "ticked" in text


def test_there_is_no_tool_that_ticks_or_adds(desk):
    words = " ".join(json.dumps(t.input_schema) for t in mcptools.TOOLS)
    assert "ai_ok" not in words and "community" not in words
    assert not {"add", "allow", "add_network"} & {t.name for t in mcptools.TOOLS}
    text, failed = desk.call("do_status", {})
    assert failed


def test_every_tool_exists_and_takes_what_it_says(desk):
    import inspect
    for t in mcptools.TOOLS:
        have = inspect.signature(getattr(desk, "do_" + t.name)).parameters
        want = {("kind" if k == "type" else k) for k in t.input_schema["properties"]}
        assert want == set(have), t.name
        assert {k for k, p in have.items() if p.default is p.empty} == set(t.input_schema["required"]), t.name


def test_naming_and_ambiguity(desk, scanned, host):
    scanned("10.1.20.0/24", [host("10.1.20.5", A, "cam-1"), host("10.1.20.6", B, "cam-2")])
    text, failed = desk.call("name_device", {"device": "cam", "name": "x"})
    assert failed and "Which one?" in text
    assert not desk.call("name_device", {"device": "cam-1", "name": "Gate camera"})[1]
    assert "Gate camera" in desk.call("devices", {"search": "gate"})[0]
    assert "VLAN 20" in desk.call("devices", {"search": "gate"})[0]


def test_waking_needs_a_tick(desk, scanned, host, monkeypatch):
    sent = []
    monkeypatch.setattr(mcptools.tools, "wake", lambda mac, n=None: sent.append(mac))
    scanned("10.1.20.0/24", [host("10.1.20.5", A, "pc")])
    assert desk.call("wake", {"device": "pc"})[1] and not sent
    desk.store.save_network("10.1.20.0/24", ai_ok=True)
    assert not desk.call("wake", {"device": "pc"})[1] and sent == [A]


def test_calls_are_logged(desk):
    desk.call("status", {}, "Test app")
    line = json.loads((desk.store.path.parent / "ai-log.jsonl").read_text().splitlines()[-1])
    assert (line["client"], line["tool"], line["result"]) == ("Test app", "status", "ok")


def test_http_needs_the_token(desk, monkeypatch, tmp_path):
    import httpx2 as httpx
    monkeypatch.setattr(store, "HOME", tmp_path)
    app = mcpserver.web_app("192.168.1.9", desk)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:47331") as c:
            return [(await c.post("/mcp", json=body, headers={"Accept": "application/json, text/event-stream", **h})).status_code
                    for h in ({}, {"Authorization": "Bearer wrong"})]
    assert anyio.run(go) == [401, 401]
    assert mcpserver.token() == (tmp_path / "token").read_text() and len(mcpserver.token()) > 30


def test_ping_text():
    from lineman import answers
    assert "answered 2 of 3" in answers.ping_text("x", "10.0.0.1", [1.0, None, 3.0])
    assert icmp._reply_seq(icmp._packet(7)) is None       # a request is not a reply


def test_the_setup_path_is_full_wherever_lineman_was_started(tmp_path, monkeypatch):
    (tmp_path / "lineman-mcp.exe").write_text("")
    monkeypatch.setattr(mcpserver.sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.chdir(tmp_path)
    assert mcpserver.helper() == [str(tmp_path / "lineman-mcp.exe")]
