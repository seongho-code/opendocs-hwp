"""Document information (문서 정보): title, subject, author, keywords, comments and the dates.

The model carries ``"meta": {title, subject, author, keywords, comments, lastAuthor, created, modified}`` (strings;
the two dates are ISO 8601 UTC, ``YYYY-MM-DDTHH:MM:SSZ``, or ""). The editor may change the first six; a changed
file also gets a new ``modified`` date. Saving writes only what differs from the export, so a document whose
information was not edited keeps its bytes.

HWPX [관찰]: ``Contents/content.hpf`` → ``opf:metadata``: ``opf:title`` and ``opf:meta name=creator|subject|
description|lastsaveby|CreatedDate|ModifiedDate|date|keyword content="text"``.

HWP 5.0 [스펙: 표 3 "\\005HwpSummaryInformation", OLE 속성 집합; 관찰: 표본 16개]: a property set with one section
(FMTID {9FA2B660-1061-11D4-B4C6-006097C09D8C}). Property ids: 2 title, 3 subject, 4 author, 5 keywords,
6 comments, 8 last author, 12 created, 13 last saved (VT_FILETIME 0x40), 14 page count (VT_I4)... Strings are
VT_LPWSTR (0x1F: type, length in characters with the NUL, UTF-16LE, padded to 4 bytes) as 한글 writes them; the
reader also accepts VT_LPSTR (0x1E, cp949). Properties the editor does not know (the dictionary, counts) are
copied byte for byte.
"""

from __future__ import annotations

import datetime
import struct
import xml.etree.ElementTree as ET

from .common import EditError

OPF = "{http://www.idpf.org/2007/opf/}"
HPF_NAME = "Contents/content.hpf"
SUMMARY = "\x05HwpSummaryInformation"
EDITABLE = ("title", "subject", "author", "keywords", "comments", "lastAuthor")
MAX_LEN = 1000
FMTID = bytes.fromhex("60b6a29f6110d411b4c6006097c09d8c")
STRING_IDS = {"title": 2, "subject": 3, "author": 4, "keywords": 5, "comments": 6, "lastAuthor": 8}
DATE_IDS = {"created": 12, "modified": 13}
HWPX_META = {"author": "creator", "subject": "subject", "comments": "description", "lastAuthor": "lastsaveby",
             "created": "CreatedDate", "modified": "ModifiedDate", "keywords": "keyword"}
EPOCH = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_meta(meta, base: dict) -> dict:
    """The fields of ``meta`` that differ from ``base`` (checked); raises EditError for anything not editable."""
    if meta is None:
        return {}
    if not isinstance(meta, dict):
        raise EditError("meta must be an object")
    changes = {}
    for key, value in meta.items():
        if key not in base:
            raise EditError(f"the document information has no field {key!r}")
        if value == base[key]:
            continue
        if key not in EDITABLE:
            raise EditError(f"document information field {key!r} cannot be changed")
        if not isinstance(value, str) or len(value) > MAX_LEN or any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise EditError(f"bad value for document information field {key!r}")
        changes[key] = value
    return changes


# -- HWPX ---------------------------------------------------------------------------------------------------------

def _hpf(file):
    pkg = file.package
    if HPF_NAME not in pkg:
        return None
    return pkg.xml(HPF_NAME)


def _meta_el(root: ET.Element, name: str) -> ET.Element | None:
    md = root.find(OPF + "metadata")
    if md is None:
        return None
    for el in md.findall(OPF + "meta"):
        if el.get("name") == name:
            return el
    return None


def hwpx_export(file) -> dict | None:
    part = _hpf(file)
    if part is None or part.root.find(OPF + "metadata") is None:
        return None
    md = part.root.find(OPF + "metadata")
    title = md.find(OPF + "title")
    out = {"title": (title.text or "") if title is not None else ""}
    for key in ("author", "subject", "keywords", "comments", "lastAuthor", "created", "modified"):
        el = _meta_el(part.root, HWPX_META[key])
        out[key] = (el.text or "") if el is not None else ""
    return out


def hwpx_apply(file, meta, base: dict | None) -> None:
    if meta is None:
        return
    if base is None:
        raise EditError("this document has no document information")
    changes = check_meta(meta, base)
    if not changes:
        return
    part = _hpf(file)
    md = part.root.find(OPF + "metadata")
    changes["modified"] = now_iso()
    for key, value in changes.items():
        if key == "title":
            el = md.find(OPF + "title")
            if el is None:
                el = ET.SubElement(md, OPF + "title")
        else:
            name = HWPX_META[key]
            el = _meta_el(part.root, name)
            if el is None:
                el = ET.SubElement(md, OPF + "meta", {"name": name, "content": "text"})
        el.text = value or None
    file.package.mark_dirty(HPF_NAME)


# -- HWP 5.0 property set -------------------------------------------------------------------------------------------

class PropertySet:
    """One-section OLE property set: ``head`` (the 0x30 bytes before the section), the properties in file order as
    ``(id, raw value bytes)``."""

    def __init__(self, head: bytes, props: list[tuple[int, bytes]]) -> None:
        self.head = head
        self.props = props

    @classmethod
    def parse(cls, data: bytes) -> "PropertySet":
        if len(data) < 0x38 or data[:2] != b"\xfe\xff":
            raise ValueError("not a property set")
        (sections,) = struct.unpack_from("<I", data, 24)
        if sections != 1:
            raise ValueError("more than one property set section")
        (offset,) = struct.unpack_from("<I", data, 44)
        size, count = struct.unpack_from("<II", data, offset)
        if offset + size > len(data) or count > 256 or 8 + 8 * count > size:
            raise ValueError("bad property set section")
        pairs = [struct.unpack_from("<II", data, offset + 8 + 8 * k) for k in range(count)]
        ends = sorted({off for _p, off in pairs} | {size})
        props = []
        for pid, off in sorted(pairs, key=lambda x: x[1]):
            end = next(e for e in ends if e > off)
            if off < 8 + 8 * count or end > size:
                raise ValueError("bad property offset")
            props.append((pid, data[offset + off: offset + end]))
        # the file order of the pairs table may differ from the offset order; keep the table order
        order = {pid: k for k, (pid, _o) in enumerate(pairs)}
        props.sort(key=lambda x: order[x[0]])
        return cls(data[:offset], props)

    def to_bytes(self) -> bytes:
        count = len(self.props)
        table = 8 + 8 * count
        pairs, body, at = b"", b"", table
        for pid, raw in self.props:
            pairs += struct.pack("<II", pid, at)
            body += raw
            at += len(raw)
        return self.head + struct.pack("<II", table + len(body), count) + pairs + body

    def get(self, pid: int):
        for p, raw in self.props:
            if p == pid:
                return decode_value(raw)
        return None

    def set(self, pid: int, raw: bytes) -> None:
        for k, (p, _old) in enumerate(self.props):
            if p == pid:
                self.props[k] = (pid, raw)
                return
        self.props.append((pid, raw))


def encode_string(text: str) -> bytes:
    data = struct.pack("<II", 0x1F, len(text) + 1) + text.encode("utf-16-le") + b"\0\0"
    return data + b"\0" * (-len(data) % 4)


def encode_time(iso: str) -> bytes:
    when = datetime.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    ticks = int((when - EPOCH).total_seconds()) * 10_000_000
    return struct.pack("<IQ", 0x40, ticks)


def decode_value(raw: bytes):
    """A string (VT_LPSTR/VT_LPWSTR), an ISO date (VT_FILETIME, "" when zero) or None for other types."""
    if len(raw) < 8:
        return None
    (vt,) = struct.unpack_from("<I", raw, 0)
    if vt == 0x1F:
        (n,) = struct.unpack_from("<I", raw, 4)
        return raw[8: 8 + 2 * n].decode("utf-16-le", "replace").split("\0")[0]
    if vt == 0x1E:
        (n,) = struct.unpack_from("<I", raw, 4)
        chunk = raw[8: 8 + n].split(b"\0")[0]
        try:
            return chunk.decode("cp949")
        except UnicodeDecodeError:
            return chunk.decode("latin-1")
    if vt == 0x40 and len(raw) >= 12:
        (ticks,) = struct.unpack_from("<Q", raw, 4)
        if not ticks:
            return ""
        try:
            when = EPOCH + datetime.timedelta(microseconds=ticks // 10)
        except OverflowError:
            return ""
        return when.strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


def new_summary() -> PropertySet:
    head = (b"\xfe\xff\x00\x00\x06\x01\x02\x00" + FMTID + struct.pack("<I", 1) + FMTID + struct.pack("<I", 0x30))
    return PropertySet(head, [])


def hwp5_export(file) -> dict:
    """The document information of a HWP 5.0 file (all empty when it has no summary stream)."""
    out = {key: "" for key in (*STRING_IDS, *DATE_IDS)}
    if SUMMARY not in file.cfb:
        return out
    try:
        ps = PropertySet.parse(file.cfb.read(SUMMARY))
    except (ValueError, struct.error):
        return out
    for key, pid in {**STRING_IDS, **DATE_IDS}.items():
        value = ps.get(pid)
        out[key] = value if isinstance(value, str) else ""
    return out


def hwp5_apply(file, meta, base: dict | None) -> None:
    if meta is None:
        return
    changes = check_meta(meta, base or {})
    if not changes:
        return
    if SUMMARY in file.cfb:
        try:
            ps = PropertySet.parse(file.cfb.read(SUMMARY))
        except (ValueError, struct.error) as exc:
            raise EditError(f"cannot edit the document information of this file: {exc}") from None
    else:
        ps = new_summary()
    changes["modified"] = now_iso()
    for key, value in changes.items():
        if key in STRING_IDS:
            ps.set(STRING_IDS[key], encode_string(value))
        else:
            ps.set(DATE_IDS[key], encode_time(value))
    if SUMMARY not in file.cfb and not ps.get(12):
        ps.set(12, encode_time(changes["modified"]))
    file.cfb.write(SUMMARY, ps.to_bytes())
