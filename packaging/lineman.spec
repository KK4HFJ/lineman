# PyInstaller: the window, the command line, and the AI helper, side by side in one folder.
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata

HERE = Path(SPECPATH)
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from lineman import __version__  # noqa: E402

datas = [(str(ROOT / "lineman/assets"), "lineman/assets"), (str(HERE / "build-licenses"), "licenses")]
for name in ("mcp", "keyring"):
    datas += copy_metadata(name)
hidden = [m for name in ("keyring.backends", "uvicorn", "mcp.server", "dns") for m in collect_submodules(name)]


def program(script, name, console):
    a = Analysis([str(HERE / script)], pathex=[str(ROOT)], datas=datas, hiddenimports=hidden,
                 excludes=["tkinter", "pytest"] + ([] if name == "lineman" else ["PySide6", "shiboken6"]))
    icon = ROOT / "lineman/assets" / ("icon.ico" if sys.platform == "win32" else "icon.png")
    return a, EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name=name, console=console, icon=str(icon))


# Parts of Qt that come along but that a window of plain widgets doesn't use.
EXTRA = re.compile(r"/translations/|opengl32sw|qtvirtualkeyboard|/q?(lib)?qpdf|(?:Qt6?|/Qt)(Qml|Quick|Pdf|VirtualKeyboard)", re.I)
parts = []
for script, name, console in (("run_app.py", "lineman", False), ("run_cli.py", "lineman-cli", True), ("run_mcp.py", "lineman-mcp", True)):
    a, exe = program(script, name, console)
    parts += [exe] + [[x for x in kind if not EXTRA.search(x[0].replace("\\", "/"))] for kind in (a.binaries, a.datas)]
everything = COLLECT(*parts, name="Lineman")
if sys.platform == "darwin":
    BUNDLE(everything, name="Lineman.app", icon=str(ROOT / "lineman/assets/icon.png"),
           bundle_identifier="com.kk4hfj.lineman", version=__version__,
           info_plist={"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "14.0",
                       "NSLocalNetworkUsageDescription": "Lineman looks for the devices on the networks you choose to scan.",
                       "NSHumanReadableCopyright": "Copyright 2026 Steve Spence (KK4HFJ). MIT license."})
