"""Hancom's own fonts found on this computer, served to the editor's page (GET /api/localfonts).

한글 starts every document with 함초롬바탕 and 함초롬돋움 (HCR Batang, HCR Dotum), and older documents use 한컴돋움. A
browser sees only installed fonts, while the Mac 한글 viewer and Hancom Office keep these inside the application, where
the editor fell back to look-alikes (AppleMyungjo, Apple SD Gothic Neo) with other glyphs. When such a file is on the
computer, the server hands it to the page, which draws and measures the text with it (js/fonts.js `registerLocalFonts`).

Nothing is copied or shipped: the files are read where Hancom put them when the page asks for one. Looked at are the
folders named in ``OPENDOCS_HWP_FONT_DIRS`` (separated like PATH) and the font folders of Hancom applications
(/Applications/Hancom*.app on macOS, Program Files\\Hnc* on Windows, /opt/hnc on Linux). Fonts installed in the system
are left to the browser, which already sees them. ``OPENDOCS_HWP_LOCAL_FONTS=0`` turns the lookup off.

Only the families in ``FAMILIES`` are served, each under the names documents give it.
"""
from __future__ import annotations

import os
import struct
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

# family (name table, nameID 1) -> the names a document may use for it
FAMILIES = {
    "HCR Batang": ["함초롬바탕", "HCR Batang", "HCRBatang"],
    "HCR Dotum": ["함초롬돋움", "HCR Dotum", "HCRDotum"],
    "Haansoft Dotum": ["한컴돋움", "Haansoft Dotum"],
}
FONT_EXTS = (".ttf", ".otf")
MAX_FILES = 2000  # files looked at per search (a folder of fonts named by mistake, or a deep tree)


@dataclass(frozen=True)
class LocalFont:
    id: int
    family: str
    names: tuple[str, ...]
    weight: int
    italic: bool
    path: Path
    size: int

    def describe(self) -> dict:
        return {"id": self.id, "family": self.family, "names": list(self.names), "weight": self.weight,
                "style": "italic" if self.italic else "normal", "size": self.size}


def read_font_names(path: Path) -> tuple[set[str], int, bool] | None:
    """The family names (nameID 1 and 16), weight class and italic flag of a TrueType/OpenType file, or None."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO"):
                return None
            count = struct.unpack(">H", head[4:6])[0]
            if not 0 < count < 100:
                return None
            entries = f.read(16 * count)
            tables = {}
            for i in range(count):
                tag, _, off, length = struct.unpack(">4sIII", entries[16 * i: 16 * i + 16])
                tables[tag] = (off, length)
            if b"name" not in tables:
                return None
            off, length = tables[b"name"]
            f.seek(off)
            data = f.read(min(length, 1 << 20))
            names: set[str] = set()
            if len(data) >= 6:
                n, base = struct.unpack(">HH", data[2:6])
                for i in range(min(n, (len(data) - 6) // 12)):
                    pid, eid, _lang, nid, ln, o = struct.unpack(">6H", data[6 + 12 * i: 18 + 12 * i])
                    if nid not in (1, 16):
                        continue
                    raw = data[base + o: base + o + ln]
                    if pid in (0, 3):
                        names.add(raw.decode("utf-16-be", "replace").strip())
                    elif pid == 1 and eid == 0:
                        names.add(raw.decode("mac_roman", "replace").strip())
            weight, italic = 400, False
            if b"OS/2" in tables:
                f.seek(tables[b"OS/2"][0] + 4)
                raw = f.read(2)
                if len(raw) == 2:
                    weight = struct.unpack(">H", raw)[0] or 400
            if b"head" in tables:
                f.seek(tables[b"head"][0] + 44)
                raw = f.read(2)
                if len(raw) == 2:
                    style = struct.unpack(">H", raw)[0]
                    italic = bool(style & 2)
                    if style & 1 and weight < 600:
                        weight = 700
            return names, weight, italic
    except (OSError, struct.error):
        return None


def default_dirs() -> list[Path]:
    """The folders looked in: OPENDOCS_HWP_FONT_DIRS, then those of Hancom applications."""
    dirs = [Path(p).expanduser() for p in (os.environ.get("OPENDOCS_HWP_FONT_DIRS") or "").split(os.pathsep) if p]
    if sys.platform == "darwin":
        for apps in (Path("/Applications"), Path.home() / "Applications"):
            for app in sorted(apps.glob("Hancom*.app")):
                dirs.append(app / "Contents" / "Resources" / "Hnc" / "Shared" / "TTF")
    elif os.name == "nt":
        for var in ("ProgramFiles(x86)", "ProgramFiles"):
            base = os.environ.get(var)
            if base:
                for hnc in sorted(Path(base).glob("H[Nn][Cc]*")):
                    dirs.extend(sorted(hnc.glob("Shared*/TTF")))
    else:
        dirs.append(Path("/opt/hnc"))
    return dirs


def find_fonts(dirs: list[Path], families: dict[str, list[str]] | None = None) -> list[LocalFont]:
    """The files under `dirs` (and their subfolders) whose family is one of `families`; one per family, weight and
    style (the first found wins)."""
    families = FAMILIES if families is None else families
    found: list[LocalFont] = []
    seen: set[tuple[str, int, bool]] = set()
    looked = 0
    for top in dirs:
        if not top.is_dir():
            continue
        for root, subdirs, files in os.walk(top):
            subdirs.sort()
            for name in sorted(files):
                if not name.lower().endswith(FONT_EXTS):
                    continue
                looked += 1
                if looked > MAX_FILES:
                    return found
                path = Path(root) / name
                info = read_font_names(path)
                if not info:
                    continue
                names, weight, italic = info
                family = next((fam for fam in families if fam in names), None)
                if family is None:
                    continue
                key = (family, 700 if weight >= 600 else 400, italic)
                if key in seen:
                    continue
                seen.add(key)
                try:
                    size = path.stat().st_size
                except OSError:
                    continue
                found.append(LocalFont(len(found), family, tuple(families[family]), key[1], italic, path, size))
    return found


class LocalFonts:
    """The fonts this server hands out, looked up once (on first use)."""

    def __init__(self, dirs: list[Path] | None = None, families: dict[str, list[str]] | None = None,
                 enabled: bool | None = None) -> None:
        self._dirs = dirs
        self._families = families
        self.enabled = os.environ.get("OPENDOCS_HWP_LOCAL_FONTS", "1") != "0" if enabled is None else enabled
        self._fonts: list[LocalFont] | None = None
        self._lock = threading.Lock()

    @property
    def fonts(self) -> list[LocalFont]:
        with self._lock:
            if self._fonts is None:
                self._fonts = find_fonts(self._dirs if self._dirs is not None else default_dirs(), self._families) \
                    if self.enabled else []
            return self._fonts

    def listing(self) -> list[dict]:
        return [f.describe() for f in self.fonts]

    def get(self, font_id: str) -> LocalFont | None:
        if not font_id.isdigit():
            return None
        k = int(font_id)
        fonts = self.fonts
        return fonts[k] if k < len(fonts) else None
