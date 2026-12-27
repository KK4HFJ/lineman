"""Rebuild lineman/assets/makers.txt.gz, the list of who makes which MAC address, from the npm package oui-data
(IEEE's registry as JSON, BSD-2-Clause, refreshed weekly). Run: npm pack oui-data, extract it, then

    python tools/update_makers.py package/index.json
"""
import gzip
import json
import re
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text("utf-8"))
rows = [f"{prefix.upper()}\t{name}" for prefix, text in sorted(data.items())
        if (name := re.sub(r"\s+", " ", text.split("\n")[0]).strip()) and name != "IEEE Registration Authority"]
out = Path(__file__).parent.parent / "lineman" / "assets" / "makers.txt.gz"
out.write_bytes(gzip.compress("\n".join(rows).encode(), 9, mtime=0))
print(f"{len(rows):,} makers, {out.stat().st_size:,} bytes")
