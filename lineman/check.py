"""`lineman --check [FILE]`: does this installation work? It scans only this computer, in a
temporary folder, and leaves saved networks and settings alone."""
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HIDE = 0x08000000 if os.name == "nt" else 0


def run(app):
    """Returns (all good, report)."""
    from PySide6.QtCore import qVersion

    from . import __version__, app as gui, mcpserver, services, store
    from .jobs import Jobs
    rows = []

    def until(true, limit=60):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            app.processEvents()
            if r := true():
                return r
            time.sleep(0.02)
        raise TimeoutError("no answer in time")

    def look(name, job):
        try:
            rows.append((True, name, str(job() or "")))
        except BaseException as e:
            rows.append((False, name, f"{type(e).__name__}: {e}"))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, socket.socket() as door:
        was, store.HOME = store.HOME, Path(d) / "lineman"
        env = {**os.environ, "LINEMAN_HOME": str(store.HOME)}
        door.bind(("127.0.0.1", 0))
        door.listen()
        port = door.getsockname()[1]
        w = None

        def greet():
            while True:
                try:
                    c, _ = door.accept()
                    with c:
                        c.sendall(b"SSH-2.0-LinemanCheck\r\n")
                        c.settimeout(1)
                        c.recv(100)
                except OSError:
                    if door.fileno() < 0:
                        return
        threading.Thread(target=greet, daemon=True).start()

        def window():
            nonlocal w
            w = gui.Window()
            w.show()
            until(w.isVisible)
            assert not gui.icon().isNull(), "its icon is missing"

        def scan():
            keep = store.Store()
            job = Jobs(keep, "check").start("127.0.0.1", str(port))
            until(job.done.is_set)
            assert job.state == "done", job.text
            assert port in job.scan.hosts["127.0.0.1"]["ports"], "it missed an open port"
            return "found an open port on this computer"

        def makers():
            assert "Raspberry" in services.maker("B8:27:EB:00:00:01")

        def helper():
            cmd = mcpserver.helper()
            assert Path(cmd[0]).is_absolute(), f"{cmd[0]} is not a full path"
            ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "check", "version": "1"}}},
                   {"jsonrpc": "2.0", "method": "notifications/initialized"},
                   {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "devices", "arguments": {"search": "127.0.0.1"}}}]
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, creationflags=HIDE)
            got = []
            threading.Thread(target=lambda: got.extend(iter(p.stdout.readline, b"")), daemon=True).start()
            try:
                for m in ask:
                    p.stdin.write(json.dumps(m).encode() + b"\n")
                    p.stdin.flush()
                answer = until(lambda: next((x for x in got if b'"id":2' in x.replace(b" ", b"")), None))
            finally:
                p.kill()
            assert b"127.0.0.1" in answer and str(port).encode() in answer, answer[:300]
            return Path(cmd[0]).name

        def command_line():
            cmd = mcpserver.command_line()
            r = subprocess.run([*cmd, "devices", "127.0.0.1"], capture_output=True, text=True, encoding="utf-8", timeout=60, env=env,
                               stdin=subprocess.DEVNULL, creationflags=HIDE)
            assert r.returncode == 0 and "127.0.0.1" in r.stdout, (r.stdout + r.stderr)[-300:]
            return Path(cmd[0]).name

        def passwords():
            import keyring
            from keyring.backends import fail
            return "none, so SNMP names can't be saved" if isinstance(keyring.get_keyring(), fail.Keyring) else "yes"

        for name, job in (("window", window), ("scan", scan), ("list of makers", makers), ("AI helper", helper),
                          ("command line", command_line), ("password store", passwords)):
            look(name, job)
        if w:
            w.close()
        store.HOME = was
    good = all(ok for ok, *_ in rows)
    head = (f"Lineman {__version__}, Qt {qVersion()}, Python {platform.python_version()}, {platform.platform()}, "
            f"{platform.machine()}, {'packaged' if getattr(sys, 'frozen', False) else 'from source'}")
    return good, "\n".join([head, *(f"{'ok    ' if ok else 'FAILED'}  {n}{': ' + s if s else ''}" for ok, n, s in rows),
                            "Everything works." if good else "Something doesn't work."])
