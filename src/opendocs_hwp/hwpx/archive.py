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
import zlib
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import BinaryIO, Iterator

from . import namespaces as ns
from . import xmltree
from .package import MIMETYPE

_OPF = "{%s}" % ns.OPF


class HwpxError(ValueError):
    """A package that cannot be opened: not a ZIP file, damaged, or beyond the limits below."""


#: Limits for opening a package (a ZIP bomb is a few kilobytes that inflate to gigabytes). They are generous for real
#: documents, which hold at most a few hundred pictures of a few megabytes each. The sizes in the ZIP directory are
#: checked first, and the bytes are counted again while inflating, because the directory can lie.
MAX_ENTRIES = 10_000  # files in the package
MAX_ENTRY_BYTES = 256 * 1024 * 1024  # inflated size of one file
MAX_TOTAL_BYTES = 1024 * 1024 * 1024  # inflated size of all files together
MAX_RATIO = 500  # inflated size / compressed size of one file, checked for files from RATIO_FROM on (real XML: 5-30)
RATIO_FROM = 8 * 1024 * 1024
_STEP = 1 << 20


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


def _mb(n: int) -> str:
    return f"{n >> 20} MB"


def _check_ratio(name: str, size: int, packed: int) -> None:
    if size >= RATIO_FROM and size > MAX_RATIO * max(packed, 1):
        raise HwpxError(f"{name!r} inflates {size // max(packed, 1)} times (more than {MAX_RATIO}); "
                        "refused as a ZIP bomb")


def _inflate(zf: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """The bytes of one entry, at most ``limit`` of them (counted while inflating)."""
    out = bytearray()
    try:
        with zf.open(info) as src:
            while True:
                chunk = src.read(_STEP)
                if not chunk:
                    break
                out += chunk
                if len(out) > limit:
                    raise HwpxError(f"{info.filename!r} inflates to more than {_mb(limit)}; refused as a ZIP bomb")
                _check_ratio(info.filename, len(out), info.compress_size)
    except HwpxError:
        raise
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as exc:
        raise HwpxError(f"cannot read {info.filename!r} from the package: {exc}") from None
    return bytes(out)


def read_entries(stream: BinaryIO) -> list[Entry]:
    """All files of a ZIP package, within the limits above."""
    try:
        zf = zipfile.ZipFile(stream)
    except zipfile.BadZipFile as exc:
        raise HwpxError(f"not a ZIP file: {exc}") from None
    entries: list[Entry] = []
    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > MAX_ENTRIES:
            raise HwpxError(f"the package holds {len(infos)} files (more than {MAX_ENTRIES}); refused")
        for info in infos:
            if info.file_size > MAX_ENTRY_BYTES:
                raise HwpxError(f"{info.filename!r} is {_mb(info.file_size)} (more than {_mb(MAX_ENTRY_BYTES)}); refused")
            _check_ratio(info.filename, info.file_size, info.compress_size)
        if sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            raise HwpxError(f"the package inflates to more than {_mb(MAX_TOTAL_BYTES)}; refused as a ZIP bomb")
        left = MAX_TOTAL_BYTES
        for info in infos:
            data = _inflate(zf, info, min(MAX_ENTRY_BYTES, left))
            left -= len(data)
            entries.append(Entry(info.filename, data, info.compress_type, info.date_time, info.external_attr))
    return entries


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
        entries = read_entries(stream)
        if not any(e.name == "mimetype" for e in entries):
            raise HwpxError("not an HWPX package: no mimetype entry")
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
        """Section parts in reading order (spine order, XML items only).

        한글 may list other XML parts in the spine too [관찰: hwpxlib error_20240305_2022, Custom/bibliography.xml]:
        an item not called ``section...`` counts only when its root is ``hs:sec``."""
        hpf = self.xml("Contents/content.hpf").root
        items = {m.id: m for m in self.manifest()}
        names = []
        for ref in hpf.iter(_OPF + "itemref"):
            item = items.get(ref.get("idref", ""))
            if item and item.id != "header" and not item.id.startswith("masterpage") and "xml" in item.media_type and item.href in self:
                if item.id.startswith("section") or self._is_section(item.href):
                    names.append(item.href)
        return names

    def _is_section(self, name: str) -> bool:
        try:
            return self.xml(name).root.tag == "{%s}sec" % ns.HS
        except Exception:  # noqa: BLE001 - a part that is not XML is no section
            return False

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
