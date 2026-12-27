"""The Lineman window."""
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication, QIcon, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from . import answers, gear, mcpserver, net, services, store, work
from .jobs import Jobs
from .logpanel import JobLog, LogPanel, ai_line
from .mappage import MapPage
from .toolpage import ToolPage

KEY = Qt.ItemDataRole.UserRole
PORTS = ("common", "quick")
GREEN, AMBER, GRAY, BLUE = "#2f9e44", "#d08700", "#8a8f94", "#1a66c2"


class Cell(QTableWidgetItem):
    """A table cell that sorts by a value of its own: addresses by number, times by time."""

    def __init__(self, text, order=None, tip=""):
        super().__init__(str(text))
        self.order = text.lower() if order is None else order
        if tip:
            self.setToolTip(tip)

    def __lt__(self, other):
        try:
            return self.order < other.order
        except (TypeError, AttributeError):
            return str(self.text()) < str(other.text())


class Table(QTableWidget):
    """One column can take the spare width and still be dragged. Qt's Stretch mode locks its divider."""
    filler = None

    def fill_with(self, column, least=100):
        self.filler, self.least, self.extra, self.fitting = column, least, 0, False    # extra: what the user's dragging added
        self.horizontalHeader().sectionResized.connect(self._resized)
        self.fit()

    def fit(self):
        others = self.horizontalHeader().length() - self.columnWidth(self.filler)
        self.fitting = True
        self.setColumnWidth(self.filler, max(self.least, self.viewport().width() - others + self.extra))
        self.fitting = False

    def _resized(self, *_):
        if not self.fitting:
            self.extra = self.horizontalHeader().length() - self.viewport().width()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.filler is not None and ev.size().width() != ev.oldSize().width():
            self.fit()


def table(heads, widths):
    t = Table(0, len(heads))
    t.setHorizontalHeaderLabels(heads)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setAlternatingRowColors(True)
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.verticalHeader().hide()
    t.verticalHeader().setDefaultSectionSize(25)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    t.horizontalHeader().setHighlightSections(False)
    for i, w in enumerate(widths):
        t.setColumnWidth(i, w)
    t.horizontalHeader().setSectionResizeMode(len(heads) - 1, QHeaderView.ResizeMode.Stretch)
    t.setSortingEnabled(True)
    t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    return t


def warn(parent, text):
    QMessageBox.warning(parent, "Lineman", text)


class NetworkBox(QDialog):
    def __init__(self, parent, n=None):
        super().__init__(parent)
        self.setWindowTitle("Edit network" if n else "Add a network")
        n = n or {"cidr": "", "name": "", "vlan": "", "grp": "", "note": "", "ai_ok": False}
        form = QFormLayout(self)
        self.boxes = {}
        for k, label, hint in (("cidr", "Network", "10.1.20.0/24"), ("name", "Name", "Cameras"), ("vlan", "VLAN", "20"),
                               ("grp", "Group or site", "Building 4"), ("note", "Note", "")):
            self.boxes[k] = w = QLineEdit(n[k], placeholderText=hint)
            form.addRow(label, w)
        self.boxes["cidr"].setEnabled(not n["cidr"])
        self.ai = QCheckBox("AI may scan it")
        self.ai.setChecked(n["ai_ok"])
        form.addRow("", self.ai)
        ok = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        ok.accepted.connect(self.accept)
        ok.rejected.connect(self.reject)
        form.addRow(ok)
        self.resize(400, 0)

    def values(self):
        return {**{k: w.text().strip() for k, w in self.boxes.items()}, "ai_ok": self.ai.isChecked()}


class NetworksPage(QWidget):
    HEADS = ("AI", "Name", "VLAN", "Network", "Group", "Devices", "Last scan", "Progress", "Note")

    def __init__(self, win):
        super().__init__()
        self.win, self.store, self.filling = win, win.store, False
        self.table = table(self.HEADS, (62, 170, 60, 140, 130, 70, 120, 230, 120))
        self.table.horizontalHeaderItem(0).setToolTip("Ticked: the AI you connect may scan this network when you ask it to")
        self.table.sortByColumn(4, Qt.SortOrder.AscendingOrder)
        self.table.itemChanged.connect(self.ticked)
        self.table.cellDoubleClicked.connect(lambda r, c: c and self.win.show_devices(self.cidr(r)))
        self.table.customContextMenuRequested.connect(self.menu)
        bar = QHBoxLayout()
        self.ports = QComboBox()
        self.ports.addItems(PORTS)
        self.ports.setToolTip(f"common: {len(services.COMMON)} well-known ports. quick: {len(services.QUICK)}.")
        self.scan_some, self.scan_all, self.stop = QPushButton("Scan selected"), QPushButton("Scan all"), QPushButton("Stop")
        self.scan_some.setDefault(True)
        self.scan_some.clicked.connect(self.scan_selected)
        self.scan_all.clicked.connect(lambda: self.scan([n["cidr"] for n in self.store.networks()]))
        self.stop.clicked.connect(self.win.jobs.stop)
        for text, fn in (("Add…", self.add), ("Import CSV…", self.load), ("Paste list…", self.paste), ("Export…", self.save)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(QLabel("Ports"))
        for w in (self.ports, self.scan_some, self.scan_all, self.stop):
            bar.addWidget(w)
        self.hint = QLabel("Tick AI to let a connected AI scan a network when you ask. Double-click a network to see its devices. "
                           "Right-click for more.")
        box = QVBoxLayout(self)
        box.addLayout(bar)
        box.addWidget(self.table, 1)
        box.addWidget(self.hint)
        self.reload()

    def cidr(self, row):
        return self.table.item(row, 3).data(KEY)

    def selected(self):
        return [self.cidr(i.row()) for i in self.table.selectionModel().selectedRows()]

    def reload(self):
        chosen, rows = set(self.selected()), self.store.networks()
        self.filling = True
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(rows))
        for r, n in enumerate(rows):
            tick = Cell("", not n["ai_ok"])
            tick.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            tick.setCheckState(Qt.CheckState.Checked if n["ai_ok"] else Qt.CheckState.Unchecked)
            place = Cell(n["cidr"], store.ip_order(n["cidr"].split("/")[0]))
            place.setData(KEY, n["cidr"])
            order = (n["grp"].lower(), store.ip_order(n["cidr"].split("/")[0]))
            cells = [tick, Cell(n["name"]), Cell(n["vlan"], int(n["vlan"]) if n["vlan"].isdigit() else -1), place, Cell(n["grp"], order),
                     Cell("" if n["devices"] is None else n["devices"], n["devices"] or -1),
                     Cell(answers.ago(n["scanned"]), n["scanned"] or 0), Cell(""), Cell(n["note"])]
            for c, cell in enumerate(cells):
                self.table.setItem(r, c, cell)
        self.table.setSortingEnabled(True)
        self.table.clearSelection()
        mode = self.table.selectionMode()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for r in range(self.table.rowCount()):
            if self.cidr(r) in chosen:
                self.table.selectRow(r)
        self.table.setSelectionMode(mode)
        self.filling = False
        self.tick()

    def tick(self):
        """Show how the running scans are doing."""
        latest = {j.scan.target: j for j in self.win.jobs.all.values()}      # it keeps the result, so a quick scan still shows
        self.filling = True
        for r in range(self.table.rowCount()):
            j = latest.get(self.cidr(r))
            text = "" if j is None else j.text if j.done.is_set() else "Waiting" if j.state == "waiting" else f"{j.part:.0%}  {j.text}"
            if (cell := self.table.item(r, 7)).text() != text:
                cell.setText(text)
                cell.setToolTip(text)
        self.filling = False
        self.stop.setEnabled(bool(self.win.jobs.busy()))

    def ticked(self, cell):
        if not self.filling and cell.column() == 0:
            self.store.save_network(self.cidr(cell.row()), ai_ok=cell.checkState() == Qt.CheckState.Checked)

    def scan_selected(self):
        """With only one network in the list there is nothing to choose."""
        rows = self.store.networks()
        some = self.selected() or ([rows[0]["cidr"]] if len(rows) == 1 else [])
        if some:
            self.scan(some)
        else:
            warn(self, "Click a network's name to select it first. Ctrl+click picks several. The AI tick only lets an AI scan it; it doesn't select it." if rows else "Add a network first.")

    def scan(self, cidrs):
        for c in cidrs:
            self.win.scan(c, self.ports.currentText())

    def add(self):
        self.edit(None)

    def edit(self, n):
        d = NetworkBox(self, n)
        while d.exec():
            v = d.values()
            try:
                if not n and net.ipaddress.IPv4Network(v["cidr"], strict=False).num_addresses > net.MAX_ADDRESSES:
                    warn(self, f"Lineman scans up to {net.MAX_ADDRESSES:,} addresses at a time, a /20. Add this network in smaller parts.")
                    continue
                self.store.save_network(v.pop("cidr"), **v)
                self.win.reload()
                return
            except (net.Problem, ValueError):
                warn(self, "That isn't a network I can read. Try 10.1.20.0/24.")

    def take(self, text):
        added, updated, bad = self.store.import_networks(text)
        self.win.reload()
        self.win.say(f"{added} added, {updated} updated.")
        if bad:
            warn(self, f"{added} added, {updated} updated.\n\nThese lines weren't understood, because no network such as 10.1.20.0/24 was found:\n\n"
                 + "\n".join(bad[:15]) + (f"\n… and {len(bad) - 15} more" if len(bad) > 15 else ""))

    def load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import networks", "", "Lists (*.csv *.txt *.tsv);;All files (*)")
        if path:
            try:
                raw = Path(path).read_bytes()
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("cp1252", "replace")
                self.take(text)
            except OSError as e:
                warn(self, f"That file couldn't be read: {e.strerror}.")

    def paste(self):
        text, ok = QInputDialog.getMultiLineText(
            self, "Paste a list", "One network on each line, such as:\n10.1.20.0/24 VLAN 20 Cameras\n"
            "Or paste from a spreadsheet, with headings: network, name, vlan, group, note", QGuiApplication.clipboard().text())
        if ok and text.strip():
            self.take(text)

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export networks", "networks.csv", "CSV (*.csv)")
        if path:
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    self.store.export_networks(f)
                self.win.say(f"Saved {path}")
            except OSError as e:
                warn(self, f"That file couldn't be saved: {e.strerror}.")

    def menu(self, pos):
        some = self.selected()
        if not some:
            return
        m = QMenu(self)
        m.addAction("Scan", lambda: self.scan(some))
        if len(some) == 1:
            m.addAction("Show devices", lambda: self.win.show_devices(some[0]))
            m.addAction("Edit…", lambda: self.edit(next(n for n in self.store.networks() if n["cidr"] == some[0])))
        m.addSeparator()
        m.addAction("Let AI scan", lambda: self.allow(some, True))
        m.addAction("Don't let AI scan", lambda: self.allow(some, False))
        m.addSeparator()
        m.addAction("Remove from the list", lambda: self.drop(some))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def allow(self, some, ok):
        for c in some:
            self.store.save_network(c, ai_ok=ok)
        self.reload()

    def drop(self, some):
        text = some[0] if len(some) == 1 else f"{len(some)} networks"
        if QMessageBox.question(self, "Lineman", f"Remove {text} from the list? Past scans are kept.") == QMessageBox.StandardButton.Yes:
            for c in some:
                self.store.remove_network(c)
            self.win.reload()


class DevicesPage(QWidget):
    HEADS = ("Status", "Name", "Address", "Likely kind", "Open ports", "Maker", "MAC", "Ping", "Last answer")

    def __init__(self, win):
        super().__init__()
        self.win, self.store, self.hosts = win, win.store, []
        self.where = QComboBox(editable=True)
        self.where.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.where.lineEdit().setPlaceholderText("Pick a network, or type 192.168.1.0/24, 10.1.2.10-50, or one address")
        self.where.setMinimumWidth(330)
        self.where.activated.connect(lambda _: self.reload())
        self.where.lineEdit().returnPressed.connect(self.scan)
        self.ports = QComboBox(editable=True)
        self.ports.addItems(PORTS)
        self.ports.setToolTip("common, quick, or your own list such as 22,80,8000-8100")
        self.find = QLineEdit(placeholderText="Filter: name, address, maker, port…", clearButtonEnabled=True)
        self.find.textChanged.connect(self.sift)
        self.scan_button, save = QPushButton("Scan"), QPushButton("Export…")
        self.scan_button.clicked.connect(lambda: self.job().stop() if self.job() else self.scan())
        save.clicked.connect(self.save)
        bar = QHBoxLayout()
        for w in (self.where, QLabel("Ports"), self.ports, self.scan_button):
            bar.addWidget(w)
        bar.addWidget(self.find, 1)
        bar.addWidget(save)
        self.table = table(self.HEADS, (98, 155, 100, 190, 205, 125, 125, 52, 80))
        self.table.horizontalHeader().setSectionResizeMode(len(self.HEADS) - 1, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(len(self.HEADS) - 1, 105)
        self.table.fill_with(4)                           # spare width goes to the ports, not to the last column
        self.table.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        self.table.itemSelectionChanged.connect(self.tell)
        self.table.cellDoubleClicked.connect(lambda *_: self.rename())
        self.table.customContextMenuRequested.connect(self.menu)
        self.more = QPlainTextEdit(readOnly=True)
        self.more.setPlaceholderText("Select a device to see everything known about it.")
        self.summary = QLabel()
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.more)
        split.setSizes([430, 190])
        box = QVBoxLayout(self)
        box.addLayout(bar)
        box.addWidget(self.summary)
        box.addWidget(split, 1)
        self.fill_networks()

    # -- which network
    def fill_networks(self):
        text = self.where.currentText()
        self.where.blockSignals(True)
        self.where.clear()
        rows = self.store.networks()
        for n in rows:
            self.where.addItem(answers.network_title(n), n["cidr"])
        known = {n["cidr"] for n in rows}
        for t in dict.fromkeys(s["target"] for s in self.store.scans(limit=200)):
            if t not in known:
                self.where.addItem(t, t)
        self.where.setCurrentText(text if text or not rows else answers.network_title(rows[0]))
        i = self.where.findText(self.where.currentText())
        if i >= 0:
            self.where.setCurrentIndex(i)
        self.where.blockSignals(False)

    def target(self):
        """The address range in the box, or None while it doesn't mean one."""
        i = self.where.findText(self.where.currentText())
        if i >= 0:
            return self.where.itemData(i)
        try:
            return net.parse_target(self.where.currentText())[0] if self.where.currentText()[:1].isdigit() else None
        except net.Problem:
            return None

    def show_network(self, cidr):
        self.fill_networks()
        i = self.where.findData(cidr)
        if i >= 0:
            self.where.setCurrentIndex(i)
        else:
            self.where.setEditText(cidr)
        self.reload()

    def job(self):
        t = self.target()
        return next((j for j in self.win.jobs.busy() if j.scan.target == t), None)

    def scan(self):
        i = self.where.findText(self.where.currentText())
        text = self.where.itemData(i) if i >= 0 else self.where.currentText()
        job = self.win.scan(text, self.ports.currentText())
        if job and i < 0:
            self.where.setEditText(job.scan.target)
        self.reload()

    # -- the table
    def reload(self):
        t = self.target()
        last, known = self.store.view(t) if t else (None, [])
        job = self.job()
        if job:                                           # what this scan has found so far, over what was known
            live = {h["ip"]: h for h in self.copy(job.scan)}
            known = [h for h in known if h["ip"] not in live]
            for h in known:
                h["pending"] = True
            labels = {h["mac"]: h for h in self.store.view(t)[1] if h["mac"]}
            known += [{**h, "key": store.key_of(h), "label": labels.get(h["mac"], {}).get("label", ""), "note": "", "misses": 0,
                       "live": True, "first": job.scan.started, "last": job.scan.started} for h in live.values()]
        self.hosts = known
        self.scan_button.setText("Stop" if job else "Scan")
        here = sum(not h["misses"] and not h.get("pending") for h in known)
        if job:
            self.summary.setText(f"{job.text} ({job.part:.0%})" if job.state == "running" else job.text)
        elif last:
            away = len(known) - here
            self.summary.setText(f"{answers.count(here, 'device')} answered {answers.ago(last['ended'])}, {answers.count(len(last['ports']), 'port')} checked"
                                 f" on each{', by ' + last['by'] if last['by'] != 'window' else ''}." + (f" {away} known from earlier didn't." if away else "") +
                                 "".join(f"\n{n}" for n in last["notes"]))
        else:
            self.summary.setText("Not scanned yet." if t else "Type a network or a range, then Scan.")
        self.fill()

    @staticmethod
    def copy(scan):
        while True:
            try:
                return [json_copy(h) for h in list(scan.hosts.values())]
            except RuntimeError:                          # it changed while we looked
                continue

    def fill(self):
        chosen = {self.table.item(i.row(), 2).data(KEY) for i in self.table.selectionModel().selectedRows()}
        at = self.table.verticalScrollBar().value()
        self.table.blockSignals(True)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.hosts))
        for r, h in enumerate(self.hosts):
            word, color, order = (("Checking…", GRAY, 3) if h.get("pending") else ("Answered", GREEN, 0) if not h["misses"] else
                                  (f"Missed {h['misses']}", AMBER if h["misses"] < 3 else GRAY, 1 + h["misses"] / 1000))
            status = Cell("● " + word, order, "" if not h["misses"] else f"It {answers.quiet(h)}. Wi-Fi devices sleep and miss scans, so one miss means little.")
            status.setForeground(QColor(color))
            place = Cell(h["ip"], store.ip_order(h["ip"]))
            place.setData(KEY, h["key"] + " " + h["ip"])
            place.setData(KEY + 1, r)
            name = Cell(answers.called(h) if h["label"] or h["name"] else "", tip=h["name"])
            if h["label"]:
                f = name.font()
                f.setBold(True)
                name.setFont(f)
            ports = ", ".join(f"{p} {x.get('service', services.name(p))}" for p, x in h["ports"].items())
            careful = services.notes(h["ports"])
            cells = [status, name, place, Cell(h["kind"], tip=f"Because {h['why']}" if h["why"] else ""),
                     Cell(ports, len(h["ports"]), ports), Cell(h["maker"]), Cell(h["mac"]),
                     Cell("" if h["ms"] is None else f"{h['ms']:.0f} ms" if h["ms"] >= 1 else "<1 ms", 1e9 if h["ms"] is None else h["ms"]),
                     Cell("now" if h.get("live") else answers.ago(h.get("answered") or h["last"]), h.get("answered") or h["last"])]
            if careful:
                cells[4].setForeground(QColor("#c2410c" if self.palette().base().color().lightness() > 128 else "#ff9a5c"))
                cells[4].setToolTip(ports + "\n\n" + "\n".join(careful))
            for c, cell in enumerate(cells):
                self.table.setItem(r, c, cell)
        self.table.setSortingEnabled(True)
        self.table.clearSelection()
        mode = self.table.selectionMode()
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        for r in range(self.table.rowCount()):
            if self.table.item(r, 2).data(KEY) in chosen:
                self.table.selectRow(r)
        self.table.setSelectionMode(mode)
        self.table.blockSignals(False)
        self.table.verticalScrollBar().setValue(at)
        self.sift()
        self.tell()

    def sift(self):
        words = self.find.text().lower().split()
        for r in range(self.table.rowCount()):
            h = self.hosts[self.table.item(r, 2).data(KEY + 1)]
            said = " ".join(str(v) for x in h["ports"].values() for v in x.values())
            text = " ".join(self.table.item(r, c).text() for c in range(self.table.columnCount())) + f" {h['name']} {h['note']} {said}"
            self.table.setRowHidden(r, not all(w in text.lower() for w in words))

    def picked(self):
        return [self.hosts[self.table.item(i.row(), 2).data(KEY + 1)] for i in self.table.selectionModel().selectedRows()
                if not self.table.isRowHidden(i.row())]

    def tell(self):
        some = self.picked()
        text = answers.device(some[0], gear.plugged_in(self.store, some[0]["mac"]) if some[0]["mac"] else ()) if len(some) == 1 else \
            f"{len(some)} devices selected." if some else ""
        if text != self.more.toPlainText():
            self.more.setPlainText(text)

    # -- what to do with a device
    def rename(self):
        some = self.picked()
        if len(some) != 1 or some[0].get("live"):
            return
        h = some[0]
        text, ok = QInputDialog.getText(self, "Name this device", f"Your name for {h['ip']} (empty to clear it):", text=h["label"])
        if ok:
            self.store.label(h["key"], text)
            self.reload()

    def note(self):
        h = self.picked()[0]
        text, ok = QInputDialog.getText(self, "Note", f"A note about {answers.called(h)}:", text=h["note"])
        if ok:
            self.store.label(h["key"], note=text)
            self.reload()

    def menu(self, pos):
        some = self.picked()
        if not some:
            return
        m, h, tools = QMenu(self), some[0], self.win.open_tool
        if len(some) == 1:
            for p, r in h["ports"].items():
                if "web" in r:
                    safe = "tls" in r
                    m.addAction(f"Open {'https' if safe else 'http'}://{h['ip']}:{p}", lambda p=p, s=safe: QDesktopServices.openUrl(
                        QUrl(f"{'https' if s else 'http'}://{h['ip']}:{p}/")))
            if m.actions():
                m.addSeparator()
            m.addAction("Ping", lambda: tools("ping", host=h["ip"]))
            m.addAction("Trace route", lambda: tools("trace", host=h["ip"]))
            m.addAction("Can't reach it?", lambda: tools("diagnose", target=h["ip"], port=""))
            m.addAction("Check all ports…", lambda: tools("ports", host=h["ip"], ports="all"))
            m.addAction("SNMP…", lambda: tools("snmp", run=False, host=h["ip"]))
            if h["mac"]:
                m.addAction("Wake-on-LAN", lambda: tools("wake", mac=h["mac"]))
            m.addSeparator()
            if not h.get("live"):
                m.addAction("Name it…", self.rename)
                m.addAction("Note…", self.note)
                m.addSeparator()
        copy = QGuiApplication.clipboard().setText
        m.addAction("Copy address", lambda: copy("\n".join(x["ip"] for x in some)))
        if any(x["mac"] for x in some):
            m.addAction("Copy MAC", lambda: copy("\n".join(x["mac"] for x in some)))
        if len(some) == 1:
            m.addAction("Copy details", lambda: copy(self.more.toPlainText()))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def save(self):
        shown = [self.hosts[self.table.item(r, 2).data(KEY + 1)] for r in range(self.table.rowCount()) if not self.table.isRowHidden(r)]
        path, _ = QFileDialog.getSaveFileName(self, "Export devices", "devices.csv", "CSV (*.csv)")
        if path:
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    store.export_devices(shown, f)
                self.win.say(f"Saved {path}")
            except OSError as e:
                warn(self, f"That file couldn't be saved: {e.strerror}.")


def json_copy(h):
    return {**h, "how": list(h["how"]), "ports": {p: dict(r) for p, r in h["ports"].items()}}


class ChangesPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.store = win.store
        self.text = QPlainTextEdit(readOnly=True)
        self.all = QCheckBox("Also list networks where nothing changed")
        self.all.toggled.connect(self.reload)
        box = QVBoxLayout(self)
        box.addWidget(QLabel("The last two finished scans of each network, compared."))
        box.addWidget(self.text, 1)
        box.addWidget(self.all)
        self.reload()

    def reload(self):
        out, same, waiting = [], [], []
        for n in self.store.networks():
            c = self.store.changes(n["cidr"])
            text = answers.changes_text(answers.network_title(n), c)
            (waiting if c is None else out if "\n" in text else same).append(text)
        parts = out + (same + waiting if self.all.isChecked() else [])
        rest = [x for x in ((f"{len(same)} with no changes" if same else ""), (f"{len(waiting)} without two scans to compare yet" if waiting else "")) if x]
        if rest and not self.all.isChecked():
            parts.append(("Other networks: " if out else "Networks: ") + ", ".join(rest) + ".")
        self.text.setPlainText("\n\n".join(parts) or "Add a network and scan it twice. Changes show up here.")


class AiPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.store = win.store
        cmd, cli = mcpserver.helper(), mcpserver.shell(mcpserver.command_line())
        entry = {"command": cmd[0], **({"args": cmd[1:]} if cmd[1:] else {})}
        quoted = mcpserver.shell(cmd).removeprefix("& ")
        self.setups = {
            "Claude desktop": ("In Claude desktop, open Settings, Developer, Edit Config. Add the lineman entry inside mcpServers, next to any that are there. "
                               "Then quit Claude desktop fully and start it again.", json.dumps({"mcpServers": {"lineman": entry}}, indent=2)),
            "Claude Code": ("Run this once in a terminal:", f"claude mcp add --scope user lineman -- {quoted}"),
            "Ollama (on this computer)": ("Ask a model that runs here, with nothing sent to a company. It needs a model that can use tools. "
                                          f"In {'PowerShell' if sys.platform == 'win32' else 'a terminal'}:",
                                          f'{cli} ask "What is on my network?"'),
            "Another app": ("Any app that supports MCP can start this program. Most use the same form as Claude desktop:", json.dumps({"mcpServers": {"lineman": entry}}, indent=2)),
            "n8n": ("Start the server on the computer that can reach your networks. In n8n, add an MCP Client Tool with this address, HTTP Streamable, and Bearer Auth. "
                    "The token is the text in the file below. Traffic isn't encrypted, so keep it to a trusted network or a tunnel.",
                    f"{cli} serve --address <this computer's address>\n\nAddress:  http://<this computer's address>:{mcpserver.PORT}/mcp\n"
                    f"Token:    in {store.HOME / 'token'}, made on the first start"),
        }
        self.pick = QComboBox()
        self.pick.addItems(self.setups)
        self.pick.currentTextChanged.connect(self.show_setup)
        self.how, self.text = QLabel(wordWrap=True), QPlainTextEdit(readOnly=True)
        self.text.setMaximumHeight(170)
        copy = QPushButton("Copy")
        copy.clicked.connect(lambda: (QGuiApplication.clipboard().setText(self.text.toPlainText()), win.say("Copied.")))
        intro = QLabel("Connect an AI that supports MCP, such as Claude, then ask in plain words: “What changed on my networks today?”, “Which subnet has the label printer?”, "
                       "“Scan VLAN 20”, “Why can't I reach 10.1.20.5?”\n\n"
                       "It can look at past results at any time, open window or not. It scans only the networks you tick on the Networks page, "
                       "and it can't add or tick one itself. Whatever it reads goes to the company that runs it, unless it runs on your own computer.", wordWrap=True)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setPlaceholderText("Nothing yet.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Set up"))
        row.addWidget(self.pick)
        row.addStretch(1)
        row.addWidget(copy)
        box = QVBoxLayout(self)
        box.addWidget(intro)
        box.addSpacing(8)
        box.addLayout(row)
        box.addWidget(self.how)
        box.addWidget(self.text)
        box.addSpacing(8)
        box.addWidget(QLabel("What the AI asked for lately"))
        box.addWidget(self.log, 1)
        if mcpserver.passing(cmd):
            move = "First drag Lineman to the Applications folder and start it from there. Until then, its path keeps changing and an AI app can't find it."
            self.setups = {name: (move, "") for name in self.setups}
        self.show_setup(self.pick.currentText())

    def show_setup(self, name):
        how, text = self.setups[name]
        self.how.setText(how)
        self.text.setPlainText(text)

    def reload(self):
        try:
            with open(self.store.path.parent / "ai-log.jsonl", "rb") as f:
                f.seek(max(0, f.seek(0, 2) - 60_000))
                lines = f.read().decode("utf-8", "replace").splitlines()[-200:]
        except OSError:
            return
        out = []
        for line in reversed(lines):
            if got := ai_line(line):
                out.append(f"{got[0][:16].replace('T', ' ')}  {got[1]}: {got[2]}")
        self.log.setPlainText("\n".join(out))


class Window(QMainWindow):
    def __init__(self, keep=None):
        super().__init__()
        self.store = keep or store.Store()
        self.jobs = Jobs(self.store, "window")
        if not self.store.networks() and not self.store.pref("started"):
            for n in net.local_networks()[:4]:            # a first network to try. It is not ticked for the AI
                self.store.save_network(str(net.scan_size(n)), name="This computer's network")
        self.store.pref("started", True)
        self.setWindowTitle("Lineman")
        self.setWindowIcon(icon())
        self.resize(1240, 860)
        self.nav, self.stack = QListWidget(), QStackedWidget()
        self.nav.setFixedWidth(150)
        self.nav.setSpacing(2)
        self.nav.setFrameShape(QListWidget.Shape.NoFrame)
        self.networks, self.devices, self.changes = NetworksPage(self), DevicesPage(self), ChangesPage(self)
        self.map, self.tools, self.ai = MapPage(self.store, self.say), ToolPage(self.say), AiPage(self)
        self.pages = [("Networks", self.networks), ("Devices", self.devices), ("What changed", self.changes), ("Map", self.map),
                      ("Tools", self.tools), ("AI", self.ai)]
        for n, (title, page) in enumerate(self.pages):
            self.nav.addItem(title)
            self.nav.item(n).setSizeHint(QSize(0, 34))
            self.stack.addWidget(page)
            go = QAction(self, shortcut=QKeySequence(f"Ctrl+{n + 1}"))
            go.triggered.connect(lambda _, n=n: self.nav.setCurrentRow(n))
            self.addAction(go)
        self.nav.currentRowChanged.connect(self.turn)
        self.nav.setCurrentRow(0)
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.nav)
        row.addWidget(self.stack, 1)
        self.panel = LogPanel(self)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(body)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 1)
        self.setCentralWidget(self.split)
        kept = self.store.pref("log") or {}
        self.panel.height_was = kept.get("height", 190)
        self.split.setSizes([600, self.panel.height_was])
        self.panel.show_log(kept.get("shown", True))
        self.newest = self.store.newest()
        self.dirty = False
        self.timer = QTimer(self, interval=400)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def say(self, text):
        self.panel.write(text)

    def turn(self, n):
        self.stack.setCurrentIndex(n)
        page = self.pages[n][1]
        if hasattr(page, "reload"):
            page.reload()

    def reload(self):
        self.networks.reload()
        self.devices.fill_networks()
        self.stack.currentWidget() is self.networks or self.turn(self.stack.currentIndex())

    def tick(self):
        self.panel.refresh()
        self.panel.follow_ai()
        if self.jobs.busy():
            self.networks.tick()
            if self.devices.job() and self.stack.currentWidget() is self.devices:
                self.devices.reload()
        newest = self.store.newest()
        if newest != self.newest or self.dirty:           # ours just finished, or an AI ran one
            self.newest, self.dirty = newest, False
            self.reload()

    def scan(self, target, ports):
        try:
            log = None

            def changed(job):
                log.changed(job)
                if job.done.is_set():
                    self.dirty = True
            busy = self.jobs.busy()
            log = JobLog(self.panel.title(net.parse_target(target)[0]), self.panel.write)
            job = self.jobs.start(target, ports, changed, log.host)
            if job in busy:
                self.say(f"{log.title} is being scanned already.")
            else:
                self.say(f"{log.title}: scan started, {answers.count(len(job.scan.ports), 'port')} to check on each device.")
            self.panel.refresh()                          # at once, not at the next tick
            self.networks.tick()
            return job
        except net.Problem as e:
            warn(self, str(e))

    def show_devices(self, cidr):
        self.nav.setCurrentRow(1)
        self.devices.show_network(cidr)

    def open_tool(self, key, run=True, **values):
        self.nav.setCurrentRow(4)
        self.tools.open(key, run, **values)

    def closeEvent(self, e):
        self.timer.stop()
        shown = not self.panel.text.isHidden()
        height = self.split.sizes()[1] if shown else self.panel.height_was
        self.store.pref("log", {"height": height, "shown": shown})
        self.jobs.stop()
        for t in self.tools.tools.values():
            if t.stopped:
                t.stop()
        e.accept()


def icon():
    return QIcon(str(Path(__file__).parent / "assets" / "icon.png"))


def main():
    if sys.platform == "win32":                           # its own taskbar button, not Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KK4HFJ.Lineman")
    app = QApplication(sys.argv)
    app.setApplicationName("Lineman")
    app.setDesktopFileName("lineman")
    work.start()
    if "--check" in sys.argv[1:]:
        from . import check
        good, report = check.run(app)
        if where := sys.argv[sys.argv.index("--check") + 1:]:
            Path(where[0]).write_text(report + "\n", "utf-8")
        else:
            (QMessageBox.information if good else QMessageBox.warning)(None, "Lineman check", report)
        os._exit(0 if good else 1)                        # threads of the check may still be waiting
    w = Window()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
