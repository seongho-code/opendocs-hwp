"""Open an existing HWPX package and save it back without collateral changes.

Every ZIP entry is kept as raw bytes with its original order, name,
timestamp and compression. XML parts are parsed only when asked for and
re-serialized only when marked as changed, so parts we never touch are
written back byte for byte (including things we do not understand, such as
scripts, OLE objects or the preview image).
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import BinaryIO, Iterator

from . import namespaces as ns
from . import xmltree
from .package import MIMETYPE

_OPF = "{%s}" % ns.OPF


@dataclass
class Entry:
    name: str
    data: bytes
    compress_type: int = zipfile.ZIP_DEFLATED
    date_time: tuple[int, int, int, int, int, int] = (1980, 1, 1, 0, 0, 0)
    external_attr: int = 0


@dataclass
class ManifestItem:
    id: str
    href: str
    media_type: str
    element: object  # the opf:item element


class HwpxPackage:
    """Raw access to the parts of an HWPX file."""

    def __init__(self, entries: list[Entry]) -> None:
        self._entries: dict[str, Entry] = {e.name: e for e in entries}
        self._xml: dict[str, xmltree.XmlPart] = {}
        self._dirty: set[str] = set()

    # -- opening / saving ---------------------------------------------------

    @classmethod
    def open(cls, source: "str | PathLike[str] | bytes | BinaryIO") -> "HwpxPackage":
        if isinstance(source, (bytes, bytearray)):
            stream: BinaryIO = io.BytesIO(source)
        elif hasattr(source, "read"):
            stream = io.BytesIO(source.read())  # type: ignore[union-attr]
        else:
            stream = io.BytesIO(Path(source).read_bytes())
        entries = []
        with zipfile.ZipFile(stream) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                entries.append(
                    Entry(info.filename, zf.read(info), info.compress_type, info.date_time, info.external_attr)
                )
        if not any(e.name == "mimetype" for e in entries):
            raise ValueError("not an HWPX package: no mimetype entry")
        return cls(entries)

    def to_bytes(self) -> bytes:
        for name in sorted(self._dirty):
            if name in self._xml and name in self._entries:
                self._entries[name].data = self._xml[name].to_bytes()
        self._dirty.clear()

        out = io.BytesIO()
        entries = list(self._entries.values())
        # mimetype must be the first entry and stored (한글 and the OCF rule).
        entries.sort(key=lambda e: e.name != "mimetype")
        with zipfile.ZipFile(out, "w") as zf:
            for entry in entries:
                info = zipfile.ZipInfo(entry.name, date_time=_safe_date(entry.date_time))
                info.compress_type = zipfile.ZIP_STORED if entry.name == "mimetype" else entry.compress_type
                info.external_attr = entry.external_attr
                zf.writestr(info, entry.data)
        return out.getvalue()

    def save(self, target: "str | PathLike[str] | BinaryIO") -> None:
        data = self.to_bytes()
        if hasattr(target, "write"):
            target.write(data)  # type: ignore[union-attr]
        else:
            Path(target).write_bytes(data)

    # -- entries --------------------------------------------------------------

    def names(self) -> list[str]:
        return list(self._entries)

    def __contains__(self, name: str) -> bool:
        return name in self._entries

    def read(self, name: str) -> bytes:
        if name in self._dirty and name in self._xml:
            return self._xml[name].to_bytes()
        return self._entries[name].data

    def write(self, name: str, data: bytes, *, compress: bool | None = None) -> None:
        """Add or replace an entry. New entries are deflated unless ``compress=False``."""
        self._xml.pop(name, None)
        self._dirty.discard(name)
        if name in self._entries:
            entry = self._entries[name]
            entry.data = data
            if compress is not None:
                entry.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        else:
            kind = zipfile.ZIP_STORED if compress is False else zipfile.ZIP_DEFLATED
            self._entries[name] = Entry(name, data, kind, _now_or_default(self._entries))

    def remove(self, name: str) -> None:
        self._entries.pop(name)
        self._xml.pop(name, None)
        self._dirty.discard(name)

    # -- XML parts ----------------------------------------------------------

    def xml(self, name: str) -> xmltree.XmlPart:
        """Parsed XML part (cached). Call :meth:`mark_dirty` after changing it."""
        if name not in self._xml:
            self._xml[name] = xmltree.parse(self._entries[name].data)
        return self._xml[name]

    def mark_dirty(self, name: str) -> None:
        if name not in self._xml:
            raise KeyError(f"{name} was not opened as XML")
        self._dirty.add(name)

    def is_dirty(self, name: str) -> bool:
        return name in self._dirty

    # -- manifest -----------------------------------------------------------

    @property
    def mimetype(self) -> str:
        return self._entries["mimetype"].data.decode("ascii", "replace") if "mimetype" in self else ""

    def manifest(self) -> list[ManifestItem]:
        hpf = self.xml("Contents/content.hpf").root
        return [
            ManifestItem(item.get("id", ""), item.get("href", ""), item.get("media-type", ""), item)
            for item in hpf.iter(_OPF + "item")
        ]

    def section_names(self) -> list[str]:
        """Section parts in reading order (spine order, XML items only)."""
        hpf = self.xml("Contents/content.hpf").root
        items = {m.id: m for m in self.manifest()}
        names = []
        for ref in hpf.iter(_OPF + "itemref"):
            item = items.get(ref.get("idref", ""))
            if item and item.id != "header" and not item.id.startswith("masterpage") and "xml" in item.media_type and item.href in self:
                names.append(item.href)
        return names

    def header_name(self) -> str:
        for item in self.manifest():
            if item.id == "header":
                return item.href
        return "Contents/header.xml"

    def add_manifest_item(self, item_id: str, href: str, media_type: str, *, embedded: bool = True) -> None:
        part = self.xml("Contents/content.hpf")
        manifest = part.root.find(_OPF + "manifest")
        if manifest is None:
            raise ValueError("content.hpf has no opf:manifest")
        if any(m.id == item_id for m in self.manifest()):
            raise ValueError(f"manifest item {item_id!r} already exists")
        attrs = {"id": item_id, "href": href, "media-type": media_type}
        if embedded:
            attrs["isEmbeded"] = "1"  # sic, as 한글 writes it
        ET.SubElement(manifest, _OPF + "item", attrs)
        self.mark_dirty("Contents/content.hpf")

    def iter_xml_names(self) -> Iterator[str]:
        for name in self._entries:
            if name.endswith((".xml", ".hpf", ".rdf")):
                yield name


def _safe_date(value: tuple[int, int, int, int, int, int]) -> tuple[int, int, int, int, int, int]:
    # ZIP (DOS) timestamps cover 1980-2107; 한글 sometimes writes 2107-12-31.
    year = min(max(value[0], 1980), 2107)
    return (year, *value[1:])


def _now_or_default(entries: dict[str, Entry]) -> tuple[int, int, int, int, int, int]:
    # New parts get the same timestamp as the package's mimetype for consistency.
    first = entries.get("mimetype")
    return first.date_time if first else (1980, 1, 1, 0, 0, 0)


def is_hwpx(data: bytes) -> bool:
    """Quick check: a ZIP whose first entry is the HWPX mimetype."""
    if not data.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return zf.read("mimetype").decode("ascii", "replace").strip() == MIMETYPE
    except (zipfile.BadZipFile, KeyError):
        return False
