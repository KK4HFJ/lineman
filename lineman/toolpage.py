"""The Tools page: one tab for each single-purpose tool."""
import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout,
                               QWidget)

from . import answers, icmp, net, probes, services, snmp, tools, work
from .logpanel import took
from .net import Problem


class Flag(threading.Event):
    """Set by Stop. Calling it asks whether it is set."""
    __call__ = threading.Event.is_set


class Tool(QWidget):
    """Fields on top, a Run button that becomes Stop, and the answer below."""

    def __init__(self, about, fields, job):
        super().__init__()
        self.job, self.fields, self.stopped = job, {}, None
        self.title, self.log = "", lambda text: None      # the page fills these in
        self.part = None                                  # how far along, 0 to 1, when that can be known
        text = QLabel(about)
        text.setWordWrap(True)
        row = QHBoxLayout()
        for name, label, kind in fields:
            if isinstance(kind, bool):
                w = QCheckBox(label)
                w.setChecked(kind)
            else:
                row.addWidget(cap := QLabel(label))
                if isinstance(kind, (list, tuple)):
                    w = QComboBox()
                    w.addItems(kind)
                else:
                    w = QLineEdit()
                    w.setPlaceholderText(kind.lstrip("*"))
                    if kind.startswith("*"):
                        w.setEchoMode(QLineEdit.EchoMode.Password)
                    w.returnPressed.connect(self.go)
                cap.setBuddy(w)
            row.addWidget(w, 1 if isinstance(w, QLineEdit) and len(self.fields) == 0 else 0)
            self.fields[name] = w
        self.button = QPushButton("Run")
        self.button.clicked.connect(lambda: self.stop() if self.stopped else self.go())
        row.addWidget(self.button)
        self.out = QPlainTextEdit(readOnly=True)
        self.out.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.out.setMaximumBlockCount(5000)
        box = QVBoxLayout(self)
        box.addWidget(text)
        box.addLayout(row)
        box.addWidget(self.out, 1)

    def values(self):
        return {k: w.isChecked() if isinstance(w, QCheckBox) else w.currentText() if isinstance(w, QComboBox) else w.text().strip()
                for k, w in self.fields.items()}

    def fill(self, **values):
        for k, v in values.items():
            self.fields[k].setText(str(v))

    def go(self):
        if self.stopped:
            return
        flag = self.stopped = Flag()
        self.button.setText("Stop")
        self.out.setPlainText("")

        values, began = self.values(), time.monotonic()
        about = " ".join(w.text().strip() for w in self.fields.values()
                         if isinstance(w, QLineEdit) and w.echoMode() == QLineEdit.EchoMode.Normal and w.text().strip())
        self.part, said = None, set()
        self.log(f"{self.title}: started{' for ' + about if about else ''}")

        def say(text):
            if not flag.is_set():
                work.on_gui(lambda: self.out.appendPlainText(text))

        def step(text, part=None):
            """Progress, for the bar and the log. The same step is logged once."""
            def show():
                if self.stopped is flag:
                    self.part = part
                    if text not in said:
                        said.add(text)
                        self.log(f"{self.title}: {text}")
            work.on_gui(show)

        def end(text=None):
            if self.stopped is flag:
                self.stopped = self.part = None
                self.button.setText("Run")
                if text:
                    self.out.appendPlainText(text)
                first = next((x for x in (text or "").splitlines() if x.strip()), "done")
                self.log(f"{self.title}: {'stopped. ' if flag.is_set() and not first.startswith('Stopped') else ''}{first}"
                         f"  ({took(time.monotonic() - began)})")
        work.run(lambda: self.job(values, say, flag, step), end,
                 lambda e: end(str(e) if isinstance(e, Problem) else f"{type(e).__name__}: {e}"))

    def stop(self):
        self.stopped.set()


def _ping(v, say, stop, step):
    ip = net.resolve(v["host"])
    say(f"Pinging {v['host']}" + (f" ({ip})" if ip != v["host"] else "") + "\n")
    got = icmp.ping(ip, 1_000_000 if v["forever"] else 5, pause=0.8, stop=stop,
                    got=lambda n, ms: say(f"{n + 1:>5}.  " + (f"{ms:.1f} ms" if ms is not None else "no answer")))
    return "\n" + answers.ping_text(v["host"], ip, got) if got else "Stopped."


def _trace(v, say, stop, step):
    ip = net.resolve(v["host"])
    say(f"The way to {v['host']}" + (f" ({ip})" if ip != v["host"] else "") + "\n")

    def hop(h):
        name = probes.dns_name(h["ip"]) if h["ip"] and v["names"] else ""
        say(f"{h['hop']:>3}.  " + (f"{h['ip']:<16} {h['ms']:>7.1f} ms   {name}" if h["ip"] else "no answer"))
    hops = icmp.trace(ip, stop=stop, got=hop)
    return "\n" + answers.trace_text(v["host"], ip, hops).split("\n")[0] if hops else "Nothing answered on the way there."


def _ports(v, say, stop, step):
    from .jobs import ports_for
    from .scan import Scan
    ip = net.resolve(v["host"])
    ports = ports_for(v["ports"])
    say(f"Checking {answers.count(len(ports), 'port')} on {ip}. " + ("This takes some minutes.\n" if len(ports) > 5000 else "\n"))
    said = set()
    scan = Scan(ip, ports, pings=1)
    scan.stopped = stop                                   # so that Stop ends it at once

    def found(h):
        for p, r in list(h["ports"].items()):
            if p not in said and r:
                said.add(p)
                say(answers.port_text(p, r, True))
                step(f"{ip} has port {answers.port_text(p, r)} open", progress.part)
    scan.on_host = found

    def progress(text, part):
        if not text.endswith("Checking ports"):
            progress.text = text
        progress.part = part
        step(progress.text, part)
    progress.text, progress.part = "Looking for it", 0.0
    scan.on_progress = progress
    scan.run()
    h = scan.hosts.get(ip)
    if not h:
        return f"{ip} doesn't answer pings, connections, or ARP. It is probably off."
    return f"\n{'Stopped. ' if scan.stopped.is_set() else ''}{answers.count(len(h['ports']), 'open port')}." + "".join(
        f"\n{n}" for n in services.notes(h["ports"]))


def _diagnose(v, say, stop, step):
    port = None
    if v["port"]:
        port = net.parse_ports(v["port"])[0]
    mark = {True: "OK  ", False: "FAIL", None: "NOTE"}
    return "\n" + tools.diagnose(v["target"], port, lambda t, ok: (say(f"[{mark[ok]}]  {t}"), step(t)))["verdict"]


def _dns(v, say, stop, step):
    return answers.dns_text(tools.dns_lookup(v["name"], v["type"], v["server"]))


def _snmp(v, say, stop, step):
    ip = net.resolve(v["host"])
    return answers.snmp_text(ip, snmp.info(ip, v["name"] or "public"))


def _wake(v, say, stop, step):
    return f"The wake-up packet for {tools.wake(v['mac'])} was sent. Nothing comes back from it. Ping the computer in a minute to see."


class ToolPage(QTabWidget):
    def __init__(self, log=lambda text: None):
        super().__init__()
        self.setDocumentMode(True)
        self.tools = {}
        for key, title, tool in (
            ("diagnose", "Can't reach it?", Tool(
                "Works outward from this computer until something fails, and says where. Leave both boxes empty to check the internet connection.",
                [("target", "Name or address", "server.example.com or 10.1.20.5"), ("port", "Port", "optional")], _diagnose)),
            ("ping", "Ping", Tool("Is it there, how fast is the link, and is it losing packets?",
                                  [("host", "Name or address", "192.168.1.1"), ("forever", "Keep going until I stop it", False)], _ping)),
            ("trace", "Trace route", Tool("The routers between this computer and another one.",
                                          [("host", "Name or address", "example.com"), ("names", "Look up names", True)], _trace)),
            ("ports", "Ports", Tool("Which ports are open on one device, and what is behind them. 'all' checks every port from 1 to 65535.",
                                    [("host", "Name or address", "192.168.1.1"), ("ports", "Ports", "common, all, or 22,80,8000-8100")], _ports)),
            ("dns", "DNS", Tool("Look up a name. An address gives its name.",
                                [("name", "Name", "example.com"), ("type", "Record", tools.RECORDS), ("server", "Ask", "this computer's DNS")], _dns)),
            ("owner", "Who owns it", Tool("Who registered a domain or a public address (RDAP, then WHOIS).",
                                          [("what", "Domain or address", "example.com")], lambda v, *_: answers.owner_text(tools.owner(v["what"])))),
            ("subnet", "Subnet", Tool("Size, range, and mask.", [("network", "Network", "10.0.160.0/20 or 10.0.160.5 255.255.240.0")],
                                      lambda v, *_: answers.subnet_text(net.subnet_facts(v["network"])))),
            ("snmp", "SNMP", Tool("Ask a switch, router, or printer who it is and how its ports are doing. The community name isn't kept. "
                                  "To have a router remembered, add it on the Map page.",
                                  [("host", "Name or address", "192.168.1.1"), ("name", "Community", "*public")], _snmp)),
            ("wake", "Wake-on-LAN", Tool("Wakes a sleeping computer on this network, if it is set up for that.",
                                         [("mac", "MAC address", "AA:BB:CC:DD:EE:FF")], _wake)),
        ):
            self.tools[key] = tool
            tool.title, tool.log = title, log
            self.addTab(tool, title)

    def running(self):
        return [t for t in self.tools.values() if t.stopped]

    def open(self, key, run=True, **values):
        tool = self.tools[key]
        self.setCurrentWidget(tool)
        if tool.stopped:
            tool.stop()
            tool.stopped = None
        tool.fill(**values)
        if run:
            tool.go()
        else:
            next(iter(tool.fields.values())).setFocus(Qt.FocusReason.OtherFocusReason)
