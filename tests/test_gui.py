"""The window, with nothing sent to any network."""
import time

import pytest
from PySide6.QtCore import Qt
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


def test_the_claude_tick_is_saved(win, keep):
    cell(win.networks.table, "Cameras", 0).setCheckState(Qt.CheckState.Checked)
    assert [n["ai_ok"] for n in keep.networks()] == [True, False]


def test_a_scan_from_start_to_table(win, keep, host, monkeypatch, until):
    done = [False]
    fake_scan(monkeypatch, host("10.1.20.5", A, "gate-cam", [80, 554]), host("10.1.20.6", B), hold=done)
    win.show_devices("10.1.20.0/24")
    win.devices.scan()
    until(lambda: win.devices.table.rowCount() == 2)
    assert win.devices.scan_button.text() == "Stop" and "50%" in cell(win.networks.table, "Cameras", 7).text()
    done[0] = True
    until(lambda: win.devices.scan_button.text() == "Scan")
    assert cell(win.devices.table, "gate-cam", 0).text() == "● Answered"
    assert cell(win.networks.table, "Cameras", 5).text() == "2"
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


def test_a_scan_by_claude_shows_up(win, scanned, host, until):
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
