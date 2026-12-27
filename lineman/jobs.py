"""Scans in the background, a few at a time. The window and the MCP server both use this."""
import itertools
import threading
from concurrent.futures import ThreadPoolExecutor

from . import gear, services
from .net import Problem, parse_ports
from .scan import Scan

AT_ONCE = 3


def ports_for(text):
    """'quick', 'common', 'all', or a list such as 22,80,8000-8100."""
    t = str(text or "common").strip().lower()
    return {"quick": services.QUICK, "common": services.COMMON, "all": range(1, 65536)}.get(t) or parse_ports(t)


class Job:
    def __init__(self, number, scan, by):
        self.id, self.scan, self.by = number, scan, by
        self.state, self.text, self.part, self.saved = "waiting", "Waiting for its turn", 0.0, None
        self.done = threading.Event()

    def stop(self):
        self.scan.stop()


class Jobs:
    def __init__(self, store, by):
        self.store, self.by, self.numbers, self.all = store, by, itertools.count(1), {}
        self.pool = ThreadPoolExecutor(AT_ONCE, thread_name_prefix="scan")

    def start(self, target, ports="common", changed=lambda job: None, host=lambda job, h: None):
        ports = ports_for(ports)
        scan = Scan(target, ports, routers=lambda: gear.arp(self.store))
        known = self.store.view(scan.target)[1]
        scan.before = {h["ip"]: set(h["ports"]) for h in known}
        macs = {(h["ip"], h["name"]): h["mac"] for h in known if h["mac"] and h["name"]}
        if len(ports) > 1000 and len(scan.ips) > 16:
            raise Problem("That many ports is for one device or a few at a time. Pick 'common' for a whole network.")
        same = next((j for j in self.all.values() if not j.done.is_set() and j.scan.target == scan.target), None)
        if same:
            return same
        job = Job(next(self.numbers), scan, self.by)
        self.all[job.id] = job

        def progress(text, part):
            job.text, job.part = text, part
            changed(job)

        def work():
            if not scan.stopped.is_set():
                job.state, job.text = "running", "Starting"
                changed(job)
                scan.on_progress, scan.on_host = progress, lambda h: host(job, h)
                try:
                    scan.run()
                    for h in scan.hosts.values():         # the same name at the same address is the same device
                        if not h["mac"] and (h["ip"], h["name"]) in macs:
                            h["mac"] = macs[h["ip"], h["name"]]
                            h["maker"] = services.maker(h["mac"])
                            scan._think(h)
                    job.saved = self.store.save_scan(scan, self.by)
                except Exception as e:
                    job.state, job.text = "failed", f"The scan stopped on an error: {type(e).__name__}: {e}"
            if job.state != "failed":
                n = len(scan.hosts)
                job.state = "stopped" if scan.stopped.is_set() else "done"
                job.text = f"{'Stopped' if job.state == 'stopped' else 'Done'}. {n} device{'s' * (n != 1)} found."
            job.part = 1.0
            job.done.set()
            changed(job)
        self.pool.submit(work)
        return job

    def stop(self):
        for j in list(self.all.values()):
            j.stop()

    def busy(self):
        return [j for j in self.all.values() if not j.done.is_set()]
