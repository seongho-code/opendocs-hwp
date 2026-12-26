#!/usr/bin/env python3
"""Builds the Windows program into dist/ (or --out DIR). Runs on any system: nothing here is compiled.

    python3 packaging/windows/build.py                 OpenDocs-HWP-Windows.zip, and OpenDocs-HWP-Setup.exe with makensis
    python3 packaging/windows/build.py --no-installer  the zip only

The program is this checkout's src/opendocs_hwp next to python.org's embeddable Python (pythonw.exe and the DLLs keep
the Python Software Foundation's signature); its window is that of Edge or Chrome (src/opendocs_hwp/app/desktop.py).
The installer needs NSIS 3 (`brew install makensis`, `apt install nsis`, or nsis.sourceforge.io on Windows).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "OpenDocs HWP"

PYTHON = "3.14.11"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip"
PYTHON_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"

#: Double-clicked in the unpacked zip. (ASCII only: cmd.exe reads it in the code page of the system.)
LAUNCHER = '@echo off\r\nstart "" "%~dp0python\\pythonw.exe" -m opendocs_hwp app %*\r\n'
CONSOLE = '@"%~dp0python\\python.exe" -m opendocs_hwp %*\r\n'


def version() -> str:
    return re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)[1]


def download(url: str, sha256: str) -> Path:
    """The file at `url`, kept in build/downloads; refused when its SHA-256 is another."""
    target = ROOT / "build" / "downloads" / url.rsplit("/", 1)[1]
    if not target.is_file():
        print(f"downloading {url}")
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        with urllib.request.urlopen(url) as src, open(part, "wb") as dst:
            shutil.copyfileobj(src, dst)
        part.replace(target)
    found = hashlib.sha256(target.read_bytes()).hexdigest()
    if found != sha256:
        raise SystemExit(f"{target}: SHA-256 is {found}, expected {sha256}")
    return target


def payload(folder: Path) -> None:
    """The program's folder: python/ (the runtime), app/opendocs_hwp/ (the package), the licences, the icon."""
    with zipfile.ZipFile(download(PYTHON_URL, PYTHON_SHA256)) as z:
        z.extractall(folder / "python")
    # the embeddable Python looks for modules only in the places this file lists (not in PYTHONPATH, not in the registry)
    major, minor, _ = PYTHON.split(".")
    (folder / "python" / f"python{major}{minor}._pth").write_text(f"python{major}{minor}.zip\n.\n..\\app\n", encoding="ascii")
    shutil.copytree(ROOT / "src" / "opendocs_hwp", folder / "app" / "opendocs_hwp",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    for name in ("LICENSE", "NOTICE"):  # .txt and CRLF: opens in Notepad
        text = (ROOT / name).read_text(encoding="utf-8")
        (folder / f"{name}.txt").write_text(text, encoding="utf-8-sig", newline="\r\n")
    shutil.copy(HERE / "opendocs-hwp.ico", folder)
    (folder / "opendocs-hwp.cmd").write_bytes(CONSOLE.encode("ascii"))


def portable(folder: Path, out: Path) -> Path:
    target = out / "OpenDocs-HWP-Windows.zip"
    target.unlink(missing_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(f"{NAME}/{NAME}.cmd", LAUNCHER)
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            z.write(path, f"{NAME}/{path.relative_to(folder).as_posix()}")
    return target


def installer(folder: Path, out: Path, makensis: str, x64: bool) -> Path:
    target = out / "OpenDocs-HWP-Setup.exe"
    size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) // 1024
    subprocess.run([makensis, "-V2", "-INPUTCHARSET", "UTF8", *(["-DX64"] if x64 else []), f"-DVERSION={version()}", f"-DPAYLOAD={folder}", f"-DSIZE_KB={size}",
                    f"-DOUT={target}", str(HERE / "installer.nsi")], check=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--no-installer", action="store_true")
    parser.add_argument("--x64", action="store_true", help="a 64-bit installer program (needs the NSIS of Debian/Ubuntu)")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    makensis = shutil.which("makensis")
    if not args.no_installer and makensis is None:
        print("makensis not found: install NSIS 3 (brew install makensis / apt install nsis) or pass --no-installer", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="odh-win-") as tmp:
        folder = Path(tmp) / NAME
        folder.mkdir()
        payload(folder)
        made = [portable(folder, out)]
        if not args.no_installer:
            made.append(installer(folder, out, makensis, args.x64))
    for path in made:
        print(f"built: {path} ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
