import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent))


@pytest.fixture
def keep(tmp_path):
    from lineman.store import Store
    return Store(tmp_path / "lineman.db")


@pytest.fixture
def host():
    from lineman import services

    def make(ip, mac="", name="", ports=(), **more):
        return {"ip": ip, "mac": mac, "maker": services.maker(mac), "name": name, "ms": 1.0, "how": ["ping"], "kind": "", "why": "",
                "ports": {p: {"service": services.name(p)} for p in ports}, **more}
    return make


@pytest.fixture
def scanned(keep):
    """Save a scan as if it had just run."""
    clock = [1_000_000.0]

    def save(target, hosts, ports=(22, 80, 443), complete=True):
        class S:
            pass
        clock[0] += 100
        s = S()
        s.target, s.started, s.ended, s.ports, s.complete, s.notes = target, clock[0], clock[0] + 10, list(ports), complete, []
        s.hosts = {h["ip"]: h for h in hosts}
        return keep.save_scan(s)
    return save
