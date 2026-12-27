"""lineman-cli: the same tools without a window, for a server or a Raspberry Pi."""
import argparse
import getpass
import sys

from . import __version__, answers, gear, localai, mcpserver, net, store
from .jobs import Jobs
from .mcptools import Desk


def main(argv=None):
    p = argparse.ArgumentParser(prog="lineman-cli", description="Network scanner and toolkit, without the window.")
    p.add_argument("--version", action="version", version=__version__)
    s = p.add_subparsers(dest="do", required=True, metavar="command")

    def add(name, text, *args):
        q = s.add_parser(name, help=text, description=text)
        for a in args:
            q.add_argument(a[0], **a[1])
    network = ("network", {"help": "a saved name, 'VLAN 20', or 192.168.1.0/24"})
    host = ("host", {"help": "a name or an address"})
    add("scan", "Scan a network", network, ("--ports", {"default": "common", "help": "quick, common, all, or 22,80,8000-8100"}))
    add("devices", "Show devices from past scans", ("search", {"nargs": "?"}))
    add("changes", "What changed since the scan before", ("network", {"nargs": "?", "default": "all"}))
    add("networks", "List the saved networks")
    add("add", "Save a network", ("network", {}), ("--name", {"default": ""}), ("--vlan", {"default": ""}), ("--group", {"default": ""}))
    add("import", "Add networks from a CSV or text file", ("file", {}))
    add("allow", "Let the connected AI scan a saved network", network)
    add("disallow", "Stop letting the AI scan it", network)
    add("router", "Read a router or switch, and remember it (asks for its SNMP name)", ("address", {}))
    add("map", "How the routers and switches are connected")
    add("diagnose", "Why can't I reach it?", ("target", {"nargs": "?", "default": ""}), ("port", {"nargs": "?", "type": int}))
    add("ping", "Ping a host", host)
    add("trace", "Trace the route to a host", host)
    add("dns", "Look up a DNS record", ("name", {}), ("type", {"nargs": "?", "default": "A"}))
    add("whois", "Who owns a domain or address", ("what", {}))
    add("subnet", "Subnet calculator", ("network", {}))
    add("ask", "Ask a question of a model on this computer, through Ollama", ("question", {}), ("--model", {"default": "", "help": "default: the best guess for an 8 GB graphics card"}),
        ("--live", {"action": "store_true", "help": "let it use every tool, such as ping and scan; without this it only reads past scans"}),
        ("--ollama", {"default": localai.URL, "help": "its address"}))
    add("serve", "Offer the tools to n8n over HTTP", ("--address", {"default": "127.0.0.1"}), ("--port", {"type": int, "default": mcpserver.PORT}))
    a = p.parse_args(argv)
    try:
        return run(a) or 0
    except net.Problem as e:
        print(e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def run(a):
    keep = store.Store()
    desk = Desk(keep)
    if a.do == "scan":
        jobs = Jobs(keep, "command line")
        for title, target in desk._targets(a.network):
            job = jobs.start(target, a.ports)
            try:
                while not job.done.wait(0.5):
                    print(f"\r{job.text}, {job.part:.0%}".ljust(78)[:78], end="", file=sys.stderr, flush=True)
            except KeyboardInterrupt:
                job.stop()
                raise
            print("\r" + " " * 78 + "\r", end="", file=sys.stderr)
            if job.state == "failed":
                raise net.Problem(job.text)
            print(answers.scan_text(title, *keep.view(target), limit=5000))
    elif a.do == "add":
        cidr, new = keep.save_network(a.network, name=a.name, vlan=a.vlan, grp=a.group)
        print(f"{'Added' if new else 'Updated'} {cidr}.")
    elif a.do == "import":
        with open(a.file, encoding="utf-8-sig") as f:
            added, updated, bad = keep.import_networks(f.read())
        print(f"{added} added, {updated} updated." + (f" Not understood: {'; '.join(bad)}" if bad else ""))
    elif a.do in ("allow", "disallow"):
        rows = keep.find_network(a.network)
        if not rows:
            raise net.Problem("No saved network matches. Save it first with: lineman-cli add 192.168.1.0/24")
        for n in rows:
            keep.save_network(n["cidr"], ai_ok=a.do == "allow")
            print(f"The AI may {'' if a.do == 'allow' else 'no longer '}scan {answers.network_title(n)}.")
    elif a.do == "router":
        ip = net.resolve(a.address)
        name = getpass.getpass("Its SNMP community name (Enter for 'public'): ")
        if name:
            gear.remember(ip, name)
        print(answers.snmp_text(ip, gear.read(keep, ip)))
    elif a.do == "ask":
        print(localai.ask(desk, a.question, a.model, a.ollama, a.live, lambda text: print(f"  {text}", file=sys.stderr, flush=True)))
    elif a.do == "serve":
        print(f"MCP address: http://{a.address}:{a.port}/mcp\nSend the header: Authorization: Bearer <the text in {store.HOME / 'token'}>", flush=True)
        mcpserver.token()
        mcpserver.serve(a.address, a.port)
    else:
        tool, args = {
            "devices": ("devices", {"search": getattr(a, "search", None)}), "changes": ("what_changed", {"network": getattr(a, "network", "all")}),
            "networks": ("status", {}), "map": ("network_map", {}),
            "diagnose": ("diagnose", {"target": getattr(a, "target", ""), "port": getattr(a, "port", None)}),
            "ping": ("ping", {"host": getattr(a, "host", "")}), "trace": ("trace_route", {"host": getattr(a, "host", "")}),
            "dns": ("dns_lookup", {"name": getattr(a, "name", ""), "kind": getattr(a, "type", "A")}),
            "whois": ("who_owns", {"what": getattr(a, "what", "")}), "subnet": ("subnet_calculator", {"network": getattr(a, "network", "")}),
        }[a.do]
        print(getattr(desk, "do_" + tool)(**args))


if __name__ == "__main__":
    sys.exit(main())
