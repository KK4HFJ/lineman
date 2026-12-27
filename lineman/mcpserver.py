"""lineman-mcp: what Claude desktop, Claude Code, and other AI apps start. `serve` offers the same tools over HTTP, for n8n."""
import hmac
import os
import secrets
import sys
from pathlib import Path

import anyio

from . import store
from .mcptools import Desk, build_server

PORT = 47331


def token():
    """The password for HTTP access: ~/.lineman/token, readable only by you."""
    path = store.HOME / "token"
    if not path.exists():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return path.read_text().strip()


def _program(name, module):
    here = Path(sys.executable).absolute().parent         # not shutil.which: on Windows it tries the current folder first,
    for file in (name + ".exe", name):                    # and then answers with a path that works only from there
        if (here / file).is_file():
            return [str(here / file)]
    return [sys.executable, "-m", module]


def helper():
    """The command that starts this helper, from this same install."""
    return _program("lineman-mcp", "lineman.mcpserver")


def command_line():
    """The same for lineman-cli."""
    return _program("lineman-cli", "lineman.cli")


def shell(cmd):
    """A command as someone types it. On Windows that is PowerShell, which needs the & before a quoted program."""
    text = " ".join(f'"{c}"' if " " in c or "\\" in c else c for c in cmd)
    return "& " + text if text.startswith('"') and os.name == "nt" else text


def passing(cmd):
    """A Mac runs a program from a disk image, or a downloaded one that was never moved, at a path that soon stops working."""
    return cmd[0].startswith("/Volumes/") or "/AppTranslocation/" in cmd[0]


async def _stdio():
    from mcp.server.stdio import stdio_server
    server = build_server(Desk())
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main():
    anyio.run(_stdio)


def web_app(address, desk=None):
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.responses import JSONResponse
    inner = build_server(desk or Desk()).streamable_http_app(
        json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(allowed_hosts=["127.0.0.1:*", "localhost:*", "host.docker.internal:*", f"{address}:*"]))
    want = f"Bearer {token()}".encode()

    async def app(scope, receive, send):
        if scope["type"] == "http" and not hmac.compare_digest(dict(scope["headers"]).get(b"authorization", b""), want):
            return await JSONResponse({"error": "A valid token is needed"}, 401)(scope, receive, send)
        await inner(scope, receive, send)
    return app


def serve(address="127.0.0.1", port=PORT):
    import uvicorn
    uvicorn.run(web_app(address), host=address, port=port, log_level="warning")


if __name__ == "__main__":
    main()
