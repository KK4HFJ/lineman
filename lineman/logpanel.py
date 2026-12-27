"""The log at the bottom of the window: everything Lineman does, as it happens, with the progress bar on top."""
import json
import time

from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import __version__, answers, work


def took(seconds):
    return f"{seconds:.0f} s" if seconds < 60 else f"{int(seconds // 60)} min {int(seconds % 60)} s"


def ai_name(client):
    """What an AI app calls itself, as people know it."""
    c = client.lower()
    return "Claude Code" if c.startswith("claude-code") else "Claude desktop" if c.startswith(("claude-ai", "local-agent-mode")) else client or "An AI"


def ai_line(line):
    """One entry of the AI log as (time, who, what), or None."""
    try:
        r = json.loads(line)
        asked = ", ".join(f"{k}={v}" for k, v in r["args"].items())
        return r["time"], ai_name(r["client"]), f"{r['tool']}" + (f" ({asked})" if asked else "") + (", refused or failed" if r["result"] == "failed" else "")
    except (ValueError, KeyError, AttributeError, TypeError):
        return None


class JobLog:
    """Turns one scan's callbacks into log lines. Called on the scan's own thread."""

    def __init__(self, title, write):
        self.title, self.write, self.said, self.last = title, write, set(), ""

    def once(self, key, text):
        if key not in self.said:
            self.said.add(key)
            work.on_gui(lambda: self.write(text))

    def changed(self, job):
        if job.done.is_set():
            seconds = (job.scan.ended or time.time()) - (job.scan.started or time.time())
            self.once("end", f"{self.title}: {job.text}" + (f" It took {took(seconds)}." if job.scan.started else ""))
        elif job.state == "running" and job.part and job.text != self.last and not job.text.endswith("Checking ports"):
            self.last = job.text
            self.once(job.text, f"{self.title}: {job.text}.")

    def host(self, job, h):
        ip = h["ip"]
        self.once(ip, f"  {ip} answered ({h['how'][0]})")
        if h["name"]:
            self.once((ip, "name"), f"  {ip} is {h['name']}")
        for p, r in h["ports"].items():
            self.once((ip, p), f"  {ip} has port {answers.port_text(p, r)} open")


class LogPanel(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win, self.batch, self.go = win, [], None
        self.bar, self.button = QProgressBar(), QPushButton()
        self.bar.setFixedWidth(220)
        self.button.clicked.connect(lambda: self.go and self.go())
        self.line = QLabel("Log")
        self.line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.save, self.clear, self.fold = QPushButton("Save…"), QPushButton("Clear"), QPushButton("Hide log")
        self.save.clicked.connect(self.save_as)
        self.clear.clicked.connect(lambda: self.text.clear())
        self.fold.clicked.connect(lambda: self.show_log(self.text.isHidden()))
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.text.setMaximumBlockCount(10_000)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        row = QHBoxLayout()
        for w in (self.bar, self.button):
            row.addWidget(w)
        row.addWidget(self.line, 1)
        for w in (self.save, self.clear, self.fold, QLabel(f"Lineman {__version__}")):
            row.addWidget(w)
        box = QVBoxLayout(self)
        box.setContentsMargins(9, 4, 9, 6)
        box.addLayout(row)
        box.addWidget(self.text, 1)
        self.latest, self.height_was = "", 190
        self.ai_path = win.store.path.parent / "ai-log.jsonl"
        self.ai_at = self.ai_path.stat().st_size if self.ai_path.exists() else 0
        self.write("Ready.")
        self.refresh()

    def write(self, text):
        for line in text.splitlines():
            self.latest = f"{time.strftime('%H:%M:%S')}  {line}"
            self.text.appendPlainText(self.latest)
        self.show_latest()

    def show_latest(self):
        """The newest line stays in sight when the log is hidden."""
        self.line.setText(self.latest if self.text.isHidden() else "Log")
        self.line.setToolTip(self.latest if self.text.isHidden() else "")

    def show_log(self, on):
        split = self.win.split
        if not on and not self.text.isHidden() and split.sizes()[1] > 60:
            self.height_was = split.sizes()[1]
        self.text.setHidden(not on)
        self.fold.setText("Hide log" if on else "Show log")
        self.setMaximumHeight(16_777_215 if on else self.layout().minimumSize().height())
        low = self.height_was if on else self.maximumHeight()
        split.setSizes([max(100, sum(split.sizes()) - low), low])
        self.show_latest()

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save the log", time.strftime("lineman-log-%Y-%m-%d.txt"), "Text (*.txt)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.text.toPlainText() + "\n")
                self.write(f"Saved {path}")
            except OSError as e:
                QMessageBox.warning(self, "Lineman", f"That file couldn't be saved: {e.strerror}.")

    def title(self, target):
        n = next((n for n in self.win.store.networks() if n["cidr"] == target), None)
        return answers.network_title(n) if n else target

    def offer(self, title, fn):
        self.button.setText(title)
        self.go = fn

    def refresh(self):
        """The progress bar and the button. Several times a second."""
        busy, tools = self.win.jobs.busy(), self.win.tools.running()
        self.batch += [j for j in busy if j not in self.batch]
        if busy or tools:
            parts = [j.part for j in self.batch] + [t.part for t in tools if t.part is not None]
            self.bar.setRange(0, 100 if parts else 0)     # it sweeps back and forth when there is no telling how long
            if parts:
                self.bar.setValue(int(100 * sum(parts) / len(parts)))
            self.offer("Stop" if len(busy) + len(tools) == 1 else "Stop all", self.stop)
        elif self.batch:
            done, self.batch = self.batch, []
            if len(done) == 1:
                self.offer("Show devices", lambda c=done[0].scan.target: self.win.show_devices(c))
            else:
                self.write(f"All {len(done)} networks are done: {answers.count(sum(len(j.scan.hosts) for j in done), 'device')} found.")
                self.offer("What changed", lambda: self.win.nav.setCurrentRow(2))
        elif self.button.text().startswith("Stop"):
            self.go = None
        self.bar.setVisible(bool(busy or tools))
        self.button.setVisible(self.go is not None)

    def stop(self):
        self.write("Stopping…")
        self.win.jobs.stop()
        for t in self.win.tools.running():
            t.stop()

    def follow_ai(self):
        """Add what an AI asked for since the last look. It runs in a program of its own."""
        try:
            size = self.ai_path.stat().st_size
            if size == self.ai_at:
                return
            with open(self.ai_path, "rb") as f:
                f.seek(self.ai_at if size > self.ai_at else 0)
                new = f.read()
        except OSError:
            return
        whole = new[:new.rfind(b"\n") + 1]
        self.ai_at = (self.ai_at if size > self.ai_at else 0) + len(whole)
        for line in whole.decode("utf-8", "replace").splitlines():
            if got := ai_line(line):
                self.write(f"{got[1]} asked for {got[2]}")
