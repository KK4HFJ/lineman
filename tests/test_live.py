"""Small checks against this computer itself. They run on Windows, Linux, and Mac."""
import http.server
import threading

import pytest

from lineman import icmp, net, probes, scan


@pytest.fixture(scope="module")
def web():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<title>Hello</title>")

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_port
    s.shutdown()


def test_ping_this_computer():
    got = icmp.sweep(["127.0.0.1"], 2)
    assert 0 <= got["127.0.0.1"] < 500


def test_this_computer_is_on_a_network():
    assert net.interfaces() and net.local_networks()
    assert net.gateway().count(".") == 3


def test_a_port_open_and_closed(web):
    state, info = probes.check("127.0.0.1", web)
    assert state == "open" and info["title"] == "Hello" and info["service"] == "HTTP"
    assert probes.check("127.0.0.1", 1)[0] in ("closed", "silent")


def test_scan_this_computer(web):
    s = scan.Scan("127.0.0.1", [1, web], pings=1).run()
    assert s.complete and list(s.hosts["127.0.0.1"]["ports"]) == [web]


def test_trace_to_this_computer():
    hops = icmp.trace("127.0.0.1", timeout=2)
    assert hops and hops[-1]["ip"] == "127.0.0.1"


def test_this_system_has_a_name():
    import platform
    assert {"Windows": "Windows", "Darwin": "macOS"}.get(platform.system(), "") in net.this_system() != ""
