"""The scan: who is there, then what each one offers. No GUI code."""
import asyncio
import os
import socket
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from . import icmp, net, probes, services

KNOCK = (443, 80, 22, 445)
LOSS = 4                                                  # extra pings that measure each link


class Scan:
    """One scan. Runs on whatever thread calls run(). stop() may be called from any other."""

    def __init__(self, target, ports=None, host=lambda h: None, progress=lambda text, part: None, pings=3,
                 routers=None, before=None):
        self.target, self.ips = net.parse_target(target)
        self.ports = sorted(services.COMMON if ports is None else ports)
        self.on_host, self.on_progress, self.pings = host, progress, pings
        self.routers = routers                            # gives {ip: mac} as the routers know it
        self.before = before or {}                        # {ip: ports that were open last time}
        self.hosts, self.notes = {}, []
        self.stopped = threading.Event()
        self.started = self.ended = None

    def stop(self):
        self.stopped.set()

    @property
    def complete(self):
        return self.ended is not None and not self.stopped.is_set()

    def run(self):
        self.started = time.time()
        try:
            asyncio.run(self._run())
        finally:
            self.ended = time.time()
        return self

    # -- the steps
    async def _run(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda *_: None)       # sockets that devices drop midway are not news
        self.pool = ThreadPoolExecutor(32)
        # A Mac allows a program few open sockets
        self.slots = asyncio.Semaphore(120 if sys.platform == "darwin" else 256)
        mine = net.interfaces()
        self.own = {i["ip"]: i["mac"] for i in mine}
        self.way_out = net.gateway()
        nets = [i["network"] for i in mine if i["up"]]
        self.near = {str(ip) for ip in self.ips if any(ip in n for n in nets)}
        try:
            await self._find()
            if self.hosts and not self.stopped.is_set():
                self.on_progress(f"{len(self.hosts)} found. Checking {len(self.ports):,} ports on each", 0.4)
                await self._loss()
                await asyncio.gather(self._names(), self._ports(), self._far_macs())
            self._doubts()
        finally:
            self.pool.shutdown(wait=False, cancel_futures=True)

    def _thread(self, fn, *a):
        return asyncio.get_running_loop().run_in_executor(self.pool, fn, *a)

    def _alive(self, ip, how, ms=None, mac=None):
        h = self.hosts.get(ip)
        if h is None:
            h = self.hosts[ip] = {"ip": ip, "mac": "", "maker": "", "name": "", "ms": None, "how": [], "ports": {},
                                  "kind": "", "why": ""}
        if how not in h["how"]:
            h["how"].append(how)
        if ms is not None and h["ms"] is None:
            h["ms"] = round(ms, 1)
        if mac and not h["mac"]:
            h["mac"], h["maker"] = mac, services.maker(mac)
        self.on_host(h)

    async def _find(self):
        everyone = [str(ip) for ip in self.ips]
        for ip in everyone:
            if ip in self.own:
                self._alive(ip, "this computer", 0.0, self.own[ip])
        left = lambda: [ip for ip in everyone if ip not in self.hosts]
        self.on_progress(f"Looking for devices at {len(everyone):,} addresses" if len(everyone) > 1 else f"Looking for {everyone[0]}", 0.02)
        knocks = asyncio.gather(*(self._knock(ip, p) for ip in left() for p in (KNOCK if len(everyone) <= 1024 else KNOCK[::2])))
        for n in range(self.pings):                       # Wi-Fi devices often miss the first one
            if self.stopped.is_set():
                break
            for ip, ms in (await self._thread(icmp.sweep, left(), 1.0 + n / 2, self.stopped.is_set)).items():
                self._alive(ip, "ping", ms)
            await self._note_macs()
            if left():
                self.on_progress(f"{len(self.hosts)} found so far. Asking the quiet addresses again", 0.05 + 0.08 * n)
        await knocks
        await self._arp(left)

    async def _note_macs(self):
        """Right after a device answers, the system knows its MAC. A later ARP request that fails can wipe that."""
        for ip, (mac, _) in (await self._thread(net.neighbors)).items():
            if ip in self.near and ip in self.hosts and not self.hosts[ip]["mac"]:
                self.hosts[ip]["mac"], self.hosts[ip]["maker"] = mac, services.maker(mac)

    async def _knock(self, ip, port):
        """Any answer to a connection, even a refusal, means somebody is there."""
        async with self.slots:
            if self.stopped.is_set() or ip in self.hosts:
                return
            if await probes.is_open(ip, port, probes.REFUSAL_WAIT) != probes.SILENT:
                self._alive(ip, "tcp")

    async def _arp(self, left):
        """On the same network a device must answer ARP, even with its firewall shut."""
        if not self.near or self.stopped.is_set():
            return
        self.on_progress("Checking for devices that ignore pings", 0.32)
        found = {}
        if os.name == "nt" and len(self.near) <= 1024:
            ips = [ip for ip in sorted(self.near) if ip not in self.own]
            with ThreadPoolExecutor(128) as many:
                macs = await asyncio.gather(*(asyncio.get_running_loop().run_in_executor(many, icmp.send_arp, ip) for ip in ips))
            found = {ip: m for ip, m in zip(ips, macs) if m}
            # Wi-Fi loses ARP replies. The system may have caught one that we missed, and if not, ask again
            for again in range(3):
                if not (missing := [ip for ip in ips if ip in self.hosts and ip not in found and not self.hosts[ip]["mac"]]):
                    break
                table = await self._thread(net.neighbors)
                found |= {ip: table[ip][0] for ip in missing if ip in table}
                for ip in missing:
                    if ip not in found and (mac := await self._thread(icmp.send_arp, ip)):
                        found[ip] = mac
        else:
            end = time.monotonic() + 9
            while True:                                   # Linux takes a few seconds to settle a doubtful entry
                table = {ip: v for ip, v in (await self._thread(net.neighbors)).items() if ip in self.near}
                found = {ip: mac for ip, (mac, sure) in table.items() if sure or ip in self.hosts}
                doubtful = [ip for ip, (_, sure) in table.items() if not sure and ip not in self.hosts]
                if not doubtful or time.monotonic() > end or self.stopped.is_set() or not sys.platform.startswith("linux"):
                    break
                await asyncio.sleep(0.7)
        quiet = Counter(mac for ip, mac in found.items() if ip not in self.hosts)
        for ip, mac in found.items():
            if ip in self.hosts:
                self._alive(ip, "arp", mac=mac)
            elif quiet[mac] <= 5:                         # more than that is one router answering for others
                self._alive(ip, "arp", mac=mac)

    async def _far_macs(self):
        """MAC addresses stop at a router, so ask the routers."""
        if self.routers and any(ip not in self.near for ip in self.hosts):
            known = await self._thread(self.routers)
            for ip, h in self.hosts.items():
                if not h["mac"] and ip in known:
                    h["mac"], h["maker"] = known[ip], services.maker(known[ip])
                    self._think(h)
                    self.on_host(h)

    async def _loss(self):
        """Ping everyone a few more times. A weak link needs more tries, and is worth knowing about."""
        ips = [ip for ip, h in self.hosts.items() if "ping" in h["how"]]
        missed = Counter()
        for _ in range(LOSS):
            if self.stopped.is_set():
                return
            got = await self._thread(icmp.sweep, ips, 0.8, self.stopped.is_set)
            missed.update(ip for ip in ips if ip not in got)
        for ip in missed:
            self.hosts[ip]["loss"] = missed[ip]

    async def _ports(self):
        done, total = 0, max(1, len(self.hosts) * len(self.ports))
        few = len(self.ports) <= 200

        async def one(h, port, gate):
            nonlocal done
            async with gate, self.slots:
                if self.stopped.is_set():
                    return
                wait = max(1.0, min(3.0, (h["ms"] or 0) / 1000 * 4))
                # A lost packet shouldn't hide a service, least of all one that was there last time
                tries = [wait, wait] if few and h["how"] != ["arp"] else [wait]
                if h.get("loss") or port in self.before.get(h["ip"], ()):
                    tries += [2.3, 2.3]
                for wait in tries:
                    state = await probes.is_open(h["ip"], port, wait)
                    if state != probes.SILENT or self.stopped.is_set():
                        break
                if state == probes.OPEN:
                    h["ports"][port] = await probes.identify(h["ip"], port)
                    h["ports"] = dict(sorted(h["ports"].items()))
                    self._think(h)
                    self.on_host(h)
            done += 1
            if done % 25 == 0:
                self.on_progress(f"{len(self.hosts)} found. Checking ports", 0.4 + 0.58 * done / total)

        # Few at a time to each device: small ones have room for only about ten connections
        jobs = []
        for h in list(self.hosts.values()):
            gate = asyncio.Semaphore((24 if h["how"] == ["arp"] else 12) if few else 100)
            jobs += [one(h, p, gate) for p in self.ports]
        for at in range(0, len(jobs), 20_000):
            await asyncio.gather(*jobs[at:at + 20_000])

    async def _names(self):
        ips = [ip for ip in self.hosts]
        near = [ip for ip in ips if ip in self.near and ip not in self.own]
        ask = [self.way_out] if self.way_out in self.near else []
        dns, mdns, bios = await asyncio.gather(
            asyncio.gather(*(self._thread(probes.dns_name, ip, ask if ip in self.near else ()) for ip in ips)),
            self._thread(probes.mdns_names, near), self._thread(probes.netbios_names, ips))
        for ip, name in zip(ips, dns):
            h = self.hosts[ip]
            h["name"] = name or mdns.get(ip, "") or bios.get(ip, "") or (socket.gethostname() if ip in self.own else "")
            self._think(h)
            self.on_host(h)

    def _think(self, h):
        if h["ip"] in self.own:
            h["kind"], h["why"] = f"This computer ({net.this_system()})", "Lineman runs on it"
        elif h["ip"] == self.way_out:
            h["kind"], h["why"] = "Router", "this computer reaches the internet through it"
        else:
            h["kind"], h["why"] = services.guess(h["maker"], h["ports"], h["name"], h["mac"])

    def _doubts(self):
        """Say so when the result itself looks odd."""
        tcp_only = sum(h["how"] == ["tcp"] for h in self.hosts.values())
        if tcp_only > 30 and tcp_only > 0.8 * len(self.ips):
            self.notes.append("Nearly every address accepted a connection but none answered a ping. A firewall or VPN is probably "
                              "answering for them, so don't take these as real devices.")
        far = [h for ip, h in self.hosts.items() if ip not in self.near]
        if far and not any(h["mac"] for h in far):
            self.notes.append("These devices are behind a router, which hides their MAC addresses. Add that router under Routers "
                              "and switches, and Lineman can ask it.")
