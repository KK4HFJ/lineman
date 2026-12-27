"""The window, with nothing sent to any network."""
import time

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lineman import app, net, scan, work

A, B = "00:80:77:31:C2:30", "B8:27:EB:4A:10:15"


@pytest.fixture(scope="module")
def qt():
    a = QApplication.instance() or QApplication([])
    work.start()
    return a


@pytest.fixture
def until(qt):
    def wait(true, seconds=8):
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end, "it took too long"
            qt.processEvents()
            time.sleep(0.01)
    return wait


@pytest.fixture
def win(qt, keep, monkeypatch):
    monkeypatch.setattr(app.QMessageBox, "warning", lambda *a: pytest.fail(a[2]))
    keep.import_networks("network,name,vlan\n10.1.20.0/24,Cameras,20\n10.1.30.0/24,Phones,30")
    w = app.Window(keep)
    w.show()
    yield w
    w.close()


def fake_scan(monkeypatch, *hosts, hold=None):
    def run(self):
        self.started = time.time()
        for h in hosts:
            self.hosts[h["ip"]] = h
            self.on_host(h)
        self.on_progress("Checking", 0.5)
        while hold and not hold[0] and not self.stopped.is_set():
            time.sleep(0.01)
        self.ended = time.time()
        return self
    monkeypatch.setattr(scan.Scan, "run", run)


def cell(t, text, col):
    return next(t.item(r, col) for r in range(t.rowCount()) if any(t.item(r, c).text() == text for c in range(t.columnCount())))


def test_first_start_adds_this_network_unticked(qt, keep, monkeypatch):
    monkeypatch.setattr(net, "local_networks", lambda: [net.ipaddress.IPv4Network("192.168.7.0/24")])
    w = app.Window(keep)
    assert [(n["cidr"], n["ai_ok"]) for n in keep.networks()] == [("192.168.7.0/24", False)]
    keep.remove_network("192.168.7.0/24")
    w.close()
    app.Window(keep).close()
    assert keep.networks() == []                          # it doesn't come back


def test_the_ai_tick_is_saved(win, keep):
    cell(win.networks.table, "Cameras", 0).setCheckState(Qt.CheckState.Checked)
    assert [n["ai_ok"] for n in keep.networks()] == [True, False]


def test_a_scan_from_start_to_table(win, keep, host, monkeypatch, until):
    done = [False]
    fake_scan(monkeypatch, host("10.1.20.5", A, "gate-cam", [80, 554]), host("10.1.20.6", B), hold=done)
    win.show_devices("10.1.20.0/24")
    win.devices.scan()
    until(lambda: win.devices.table.rowCount() == 2)
    assert win.devices.scan_button.text() == "Stop"
    until(lambda: "50%" in cell(win.networks.table, "Cameras", 7).text())
    done[0] = True
    until(lambda: win.devices.scan_button.text() == "Scan")
    assert cell(win.devices.table, "gate-cam", 0).text() == "● Answered"
    assert cell(win.networks.table, "Cameras", 5).text() == "2"
    assert cell(win.networks.table, "Cameras", 7).text() == "Done. 2 devices found."
    win.devices.find.setText("554 gate")
    assert sum(not win.devices.table.isRowHidden(r) for r in range(2)) == 1


def test_a_selection_survives_a_refresh_and_shows_details(win, scanned, host):
    scanned("10.1.20.0/24", [host("10.1.20.5", A, "gate-cam", [23]), host("10.1.20.6", B, "pi")])
    win.show_devices("10.1.20.0/24")
    t = win.devices.table
    t.selectRow(cell(t, "gate-cam", 0).row())
    assert "Telnet sends everything" in win.devices.more.toPlainText()
    t.sortByColumn(1, Qt.SortOrder.DescendingOrder)
    win.devices.reload()
    assert [h["name"] for h in win.devices.picked()] == ["gate-cam"]


def test_a_scan_by_an_ai_shows_up(win, scanned, host, until):
    win.show_devices("10.1.30.0/24")
    scanned("10.1.30.0/24", [host("10.1.30.9", A, "desk-phone")])
    until(lambda: win.devices.table.rowCount() == 1)


def test_addresses_sort_by_number(win, scanned, host):
    scanned("10.1.20.0/24", [host(f"10.1.20.{n}") for n in (100, 9, 20)])
    win.show_devices("10.1.20.0/24")
    assert [win.devices.table.item(r, 2).text() for r in range(3)] == ["10.1.20.9", "10.1.20.20", "10.1.20.100"]


def test_a_tool_runs_and_reports_mistakes(win, until):
    t = win.tools.tools["subnet"]
    win.open_tool("subnet", network="10.0.0.0/30")
    until(lambda: "2 usable" in t.out.toPlainText() and not t.stopped)
    win.open_tool("subnet", network="nonsense")
    until(lambda: "Type a network" in t.out.toPlainText())


def test_the_map_remembers_where_a_box_was_put(win, keep):
    keep.save_gear("10.0.0.1", "gw")
    win.nav.setCurrentRow(3)
    win.map.nodes["10.0.0.1"].setPos(321, 45)
    win.map.keep()
    win.map.reload()
    assert (win.map.nodes["10.0.0.1"].x(), win.map.nodes["10.0.0.1"].y()) == (321, 45)


def test_closing_stops_the_scans(qt, keep, host, monkeypatch, until):
    fake_scan(monkeypatch, host("10.1.20.5"), hold=[False])
    keep.import_networks("10.1.20.0/24 Cameras")
    w = app.Window(keep)
    job = w.scan("10.1.20.0/24", "quick")
    until(lambda: job.state == "running")
    w.close()
    assert job.done.wait(3) and job.state == "stopped"


def test_the_log_follows_a_scan_on_every_page(win, host, monkeypatch, until):
    done = [False]
    fake_scan(monkeypatch, host("10.1.20.5", A, "gate-cam", [80]), host("10.1.20.6", B), hold=done)
    p = win.panel
    log = p.text.toPlainText
    assert not p.bar.isVisible() and not p.button.isVisible()
    win.networks.scan(["10.1.20.0/24"])
    assert p.bar.isVisible() and "Cameras (VLAN 20, 10.1.20.0/24): scan started" in log() and p.button.text() == "Stop"   # with no wait
    until(lambda: p.bar.value() == 50)
    win.nav.setCurrentRow(4)
    assert p.bar.isVisible()
    done[0] = True
    until(lambda: p.button.text() == "Show devices")
    for words in ("10.1.20.5 answered (ping)", "10.1.20.5 is gate-cam", "10.1.20.5 has port 80 HTTP open", "Done. 2 devices found. It took"):
        assert log().count(words) == 1, words
    assert not p.bar.isVisible()
    p.button.click()
    assert win.stack.currentWidget() is win.devices and win.devices.table.rowCount() == 2


def test_the_log_counts_several_networks_and_stops_them(win, host, monkeypatch, until):
    fake_scan(monkeypatch, host("10.1.20.5", A), hold=[False])
    win.networks.scan(["10.1.20.0/24", "10.1.30.0/24"])
    p = win.panel
    assert p.button.text() == "Stop all"
    until(lambda: all(j.state == "running" for j in win.jobs.all.values()))
    p.button.click()
    until(lambda: "All 2 networks are done" in p.text.toPlainText())
    assert p.text.toPlainText().count("Stopped. 1 device found.") == 2


def test_the_ports_tool_shows_progress_and_stops(win, host, monkeypatch, until):
    fake_scan(monkeypatch, host("10.1.20.5", A, "", [22]), hold=[False])
    win.open_tool("ports", host="10.1.20.5", ports="all")
    p = win.panel
    log = p.text.toPlainText
    until(lambda: p.bar.isVisible() and p.bar.maximum() == 100 and p.bar.value() == 50)
    assert "Ports: started for 10.1.20.5 all" in log() and "10.1.20.5 has port 22 SSH open" in log() and p.button.text() == "Stop"
    p.button.click()
    until(lambda: not win.tools.running())
    until(lambda: not p.bar.isVisible() and not p.button.isVisible())
    assert "Ports: Stopped. 1 open port." in log()


def test_a_community_name_never_reaches_the_log(win, monkeypatch, until):
    monkeypatch.setattr("lineman.toolpage.snmp.info", lambda ip, name: (_ for _ in ()).throw(net.Problem("no answer")))
    t = win.tools.tools["snmp"]
    t.fill(host="10.0.0.1", name="hush-hush")
    t.go()
    until(lambda: not t.stopped)
    assert "SNMP: started for 10.0.0.1" in win.panel.text.toPlainText() and "hush" not in win.panel.text.toPlainText()


def test_what_an_ai_asks_for_is_logged_once(win, keep, until):
    from lineman.mcptools import Desk
    Desk(keep).call("devices", {"search": "printer"}, "claude-code")
    until(lambda: "Claude Code asked for devices (search=printer)" in win.panel.text.toPlainText())
    win.tick()
    assert win.panel.text.toPlainText().count("Claude Code asked") == 1


def test_a_hidden_log_shows_its_newest_line_and_stays_hidden(win, keep):
    before = win.stack.height()
    win.panel.fold.click()
    QApplication.processEvents()
    assert win.panel.height() < 70 and win.stack.height() > before + 80      # the page takes the room, and no gap is left
    win.panel.fold.click()
    QApplication.processEvents()
    assert abs(win.stack.height() - before) < 8
    win.panel.fold.click()
    win.say("Something happened")
    assert not win.panel.text.isVisible() and "Something happened" in win.panel.line.text()
    win.close()
    w = app.Window(keep)
    assert w.panel.text.isHidden() and w.panel.fold.text() == "Show log"
    w.close()


def test_scan_selected_never_does_nothing_in_silence(win, keep, monkeypatch):
    said, ran = [], []
    monkeypatch.setattr(app, "warn", lambda parent, text: said.append(text))
    monkeypatch.setattr(win, "scan", lambda c, p: ran.append(c))
    win.networks.table.clearSelection()
    win.networks.scan_some.click()
    assert "Click a network" in said[0] and not ran
    keep.remove_network("10.1.30.0/24")
    win.networks.reload()
    win.networks.scan_some.click()
    assert ran == ["10.1.20.0/24"]


def test_the_map_says_why_a_router_was_not_read_without_a_click(win, keep):
    keep.save_gear("10.0.0.1", error="It didn't answer SNMP.")
    win.nav.setCurrentRow(3)
    assert win.map.about.text() == "It didn't answer SNMP."


def drag(t, c, by):
    h = t.horizontalHeader()
    at = QPoint(h.sectionViewportPosition(c) + h.sectionSize(c) - 1, h.height() // 2)
    QTest.mouseMove(h.viewport(), at)
    QTest.mousePress(h.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    QTest.mouseMove(h.viewport(), at + QPoint(by, 0))
    QTest.mouseRelease(h.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at + QPoint(by, 0))
    QApplication.processEvents()


@pytest.mark.parametrize("c", range(9))
def test_every_divider_in_the_devices_list_can_be_dragged(qt, keep, c):
    w = app.Window(keep)
    t = w.devices.table
    t.setParent(None)
    t.resize(1400, 300)
    t.show()
    qt.processEvents()
    before = [t.columnWidth(i) for i in range(9)]
    assert sum(before) == t.viewport().width()
    drag(t, c, -12)
    before[c] -= 12
    assert [t.columnWidth(i) for i in range(9)] == before
    t.resize(1500, 300)                                   # the ports still take the change
    qt.processEvents()
    before[4] += 100
    assert [t.columnWidth(i) for i in range(9)] == before
    t.close()
    w.close()


def test_the_self_check_passes(qt, tmp_path):
    from lineman import check, store
    was = store.HOME
    good, report = check.run(qt)
    assert good, report
    assert store.HOME == was


def test_the_ai_page_gives_commands_that_can_be_pasted(win, monkeypatch):
    from lineman import mcpserver
    monkeypatch.setattr(mcpserver, "helper", lambda: ["/Applications/Lineman.app/Contents/MacOS/lineman-mcp"])
    monkeypatch.setattr(mcpserver, "command_line", lambda: ["/Applications/Lineman.app/Contents/MacOS/lineman-cli"])
    page = app.AiPage(win)
    assert page.setups["Ollama (on this computer)"][1].startswith("/Applications/Lineman.app/Contents/MacOS/lineman-cli ask ")
    monkeypatch.setattr(mcpserver, "command_line", lambda: [r"C:\Users\Pat Lee\AppData\Local\Programs\Lineman\lineman-cli.exe"])
    monkeypatch.setattr(mcpserver.os, "name", "nt")
    text = mcpserver.shell(mcpserver.command_line())
    monkeypatch.undo()
    assert text.startswith('& "C:') and text.endswith('lineman-cli.exe"')


def test_the_ai_page_waits_until_a_mac_app_is_in_its_place(win, monkeypatch):
    from lineman import mcpserver
    monkeypatch.setattr(mcpserver, "helper", lambda: ["/private/var/folders/x/AppTranslocation/1/d/Lineman.app/Contents/MacOS/lineman-mcp"])
    page = app.AiPage(win)
    assert "Applications" in page.how.text() and not page.text.toPlainText()
