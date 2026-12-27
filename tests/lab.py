"""A fake network of Linux namespaces, for tests that need real packets. Linux and root only.

  me (10.9.1.2) -- LAN 10.9.1.0/24 -- router (10.9.1.1 / 10.9.2.1, snmpd) -- LAN 10.9.2.0/24
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LAN = {"web": 10, "shut": 20, "printer": 30, "old": 40, "flaky": 50}
FAR = {"farweb": 5}


def sh(cmd, ns=None, check=True):
    return subprocess.run((["ip", "netns", "exec", ns] if ns else []) + ["sh", "-c", cmd], check=check, capture_output=True, text=True)


SERVER = r'''
import socket, ssl, sys, threading, time
kind, log = sys.argv[1], sys.argv[2]
PAGE = b"HTTP/1.1 200 OK\r\nServer: lighttpd/1.4\r\nConnection: close\r\n\r\n<html><title>Shop &amp; Yard</title></html>"
def serve(port, talk, ctx=None):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("", port)); s.listen(50)
    def one(c):
        try:
            c.settimeout(5)
            if ctx: c = ctx.wrap_socket(c, server_side=True)
            talk(c)
        except OSError: pass
        finally: c.close()
    def loop():
        while True:
            c, _ = s.accept(); threading.Thread(target=one, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
def web(c): c.recv(2000); c.sendall(PAGE)
def say(b):
    def f(c): c.sendall(b); c.recv(100)
    return f
def paper(c):
    got = c.recv(1000)
    if got: open(log, "ab").write(got)
if kind == "web": serve(80, web); serve(22, say(b"SSH-2.0-OpenSSH_9.6 Debian\r\n")); serve(7777, web)
if kind == "farweb": serve(80, web)
if kind == "flaky": serve(80, web)
if kind == "printer": serve(9100, paper); serve(515, paper); serve(502, paper)
if kind == "old":
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(log + ".pem")
    serve(23, say(b"\xff\xfb\x01\xff\xfd\x03\x1b[2Jlogin: ")); serve(8443, web, ctx)
print("ready", flush=True)
time.sleep(3600)
'''


def old_certificate():
    """A self-signed one that ran out years ago."""
    import datetime
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "old.example")])
    cert = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(7)
            .not_valid_before(datetime.datetime(2020, 1, 1)).not_valid_after(datetime.datetime(2021, 1, 1)).sign(key, hashes.SHA256()))
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + \
        cert.public_bytes(serialization.Encoding.PEM)


class Lab:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lineman-lab-"))
        self.procs = []
        self.log = self.dir / "paper"

    def up(self):
        self.clean()
        for b in ("me", "router", *LAN, *FAR):
            sh(f"ip netns add lm-{b} && ip -n lm-{b} link set lo up")
        for bridge in ("lmbr1", "lmbr2"):
            sh(f"ip link add {bridge} type bridge && ip link set {bridge} up")
        self.wire("me", "lmbr1", "10.9.1.2", "eth0", "10.9.1.1")
        self.wire("router", "lmbr1", "10.9.1.1", "lan1")
        self.wire("router", "lmbr2", "10.9.2.1", "lan2")
        sh("sysctl -w net.ipv4.ip_forward=1", "lm-router")
        for name, n in LAN.items():
            self.wire(name, "lmbr1", f"10.9.1.{n}", "eth0", "10.9.1.1")
        for name, n in FAR.items():
            self.wire(name, "lmbr2", f"10.9.2.{n}", "eth0", "10.9.2.1")
        for name in ("me", *LAN):
            sh("sysctl -w 'net.ipv4.ping_group_range=0 2147483647'", "lm-" + name)
        # Its firewall drops everything. Only ARP gives it away.
        sh("nft add table ip f; nft 'add chain ip f in { type filter hook input priority 0; policy drop; }'", "lm-shut")
        # Loses four packets in ten, like a weak Wi-Fi link
        sh("nft add table ip f; nft 'add chain ip f in { type filter hook input priority 0; }'; "
           "nft add rule ip f in numgen random mod 10 '<' 4 drop", "lm-flaky")
        (self.dir / "paper.pem").write_bytes(old_certificate())
        for name in (*LAN, *FAR):
            if name != "shut":
                p = subprocess.Popen(["ip", "netns", "exec", "lm-" + name, sys.executable, "-c", SERVER, name, str(self.log)],
                                     stdout=subprocess.PIPE)
                p.stdout.readline()
                self.procs.append(p)
        conf = self.dir / "snmpd.conf"
        conf.write_text("agentaddress udp:161\nrocommunity shopnet\nsysname edge-router\nsyslocation Shed\nsysdescr Test router\n")
        self.procs.append(subprocess.Popen(["ip", "netns", "exec", "lm-router", "snmpd", "-f", "-Lf", "/dev/null", "-C", "-c", str(conf),
                                            "-p", str(self.dir / "pid")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(1.5)
        return self

    def wire(self, box, bridge, ip, dev, gw=None):
        end = "lm" + box[:8] + dev[-1]
        sh(f"ip link add {end} type veth peer name {dev} netns lm-{box} && ip link set {end} master {bridge} up && "
           f"ip -n lm-{box} addr add {ip}/24 dev {dev} && ip -n lm-{box} link set {dev} up")
        if gw:
            sh(f"ip -n lm-{box} route add default via {gw}")

    def clean(self):
        for b in ("me", "router", *LAN, *FAR):
            sh(f"ip netns del lm-{b}", check=False)
        for bridge in ("lmbr1", "lmbr2"):
            sh(f"ip link del {bridge}", check=False)

    def down(self):
        for p in self.procs:
            p.terminate()
        self.clean()
        shutil.rmtree(self.dir, ignore_errors=True)


def usable():
    return sys.platform.startswith("linux") and os.geteuid() == 0 and all(map(shutil.which, ("ip", "nft", "snmpd")))
