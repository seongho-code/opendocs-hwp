"""문서 이력 관리 (document history): the versions kept inside a HWP 5.0 or HWPX file.

What the public documents say, and what they do not ([스펙] = HWP 5.0 spec rev 1.3, 3.2.11 and 4.4):

* HWP 5.0 keeps the history in a storage ``DocHistory`` with one stream ``VersionLog<n>`` per version (plus
  ``HistoryLastDoc``); FileHeader bit 6 says it exists. A stream is "compressed and encrypted" [스펙], and holds
  records ``HISTORY_RECORD_TYPE_STAG`` (0x10, flag + option), VERSION (0x20, DWORD), DATE (0x21, SYSTEMDATE),
  WRITER (0x22), DESCRIPTION (0x23), DIFFDATA (0x30, "DiffML", text) and ``ETAG`` (0x11). The spec does not say
  how a stream is encrypted, nor what DiffML looks like. **So 한글's own history streams cannot be decoded here**:
  :func:`list_versions` tries raw deflate and the record layout, and when that fails the entry is listed as
  unreadable. Nothing is ever written into ``DocHistory`` and FileHeader bit 6 is left as the file has it.
* HWPX has ``hhs:history`` parts (``DocHistory/versionlog*.xml`` [추정, from the OWPML schema as reverse
  engineered by python-hwpx; no sample file at hand]) whose ``hhs:historyEntry`` carries revisionNumber,
  revisionDate, revisionAuthor, revisionDesc, revisionLock, autoSave and diff parts (packageDiff, headDiff,
  bodyDiff, tailDiff: insert / update / delete / position). Those are listed read-only (metadata) too. The schema
  does not say what a ``path`` of a diff means, so no old version is rebuilt from them.
* What can be read is the HWPML document kept with the history (``DocHistory/historylastdoc.hml``, record
  LASTDOCDATA): its text only (:func:`hancom_text`).

What this module writes is therefore **its own container**, not 한글's: every version saved from the editor is a
stream ``OpenDocsHistory/Version<n>`` (HWP 5.0 compound file) or a part ``OpenDocsHistory/Version<n>.bin``
(HWPX, not listed in the manifest) holding the *whole document* of that moment, in the format it had then
([추정]: 한글 ignores storages and parts it does not know; the main agent checks that in the viewer).
That makes a version viewable, openable and comparable without a diff format. The blob is::

    b"ODHV1" | u32 length of the metadata | metadata (UTF-8 JSON) | raw deflate of the document bytes

Untouched files stay byte-identical: nothing here runs unless a version is added, removed or cleared.
"""

from __future__ import annotations

import datetime
import json
import re
import struct
import zlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import safexml as X
from .hwp5 import records as R
from .hwp5.cfb import CompoundFile, CfbError
from .hwpx.archive import HwpxError, HwpxPackage

MAGIC = b"ODHV1"
HWP_DIR = "OpenDocsHistory"
HWP_NAME = re.compile(r"^OpenDocsHistory/Version(\d{1,6})$")
HWPX_NAME = re.compile(r"^OpenDocsHistory/Version(\d{1,6})\.bin$")
HWPX_HANCOM = re.compile(r"^DocHistory/[^/]+\.(xml|hml)$", re.I)
HWPX_LASTDOC = re.compile(r"^DocHistory/historylastdoc\.hml$", re.I)  # [스펙: hwpx-owpml-model] the last document, HWPML
MAX_VERSIONS = 200
MAX_SNAPSHOT = 256 * 1024 * 1024
MAX_TEXT = 200
CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

HISTORY_TAGS = {0x10: "STAG", 0x11: "ETAG", 0x20: "VERSION", 0x21: "DATE", 0x22: "WRITER", 0x23: "DESCRIPTION",
                0x30: "DIFFDATA", 0x31: "LASTDOCDATA"}


class HistoryError(ValueError):
    """A request the history cannot satisfy (bad number, too long text, no such version ...)."""


@dataclass
class Version:
    n: int
    date: str = ""  # ISO 8601 (UTC for ours); what 한글 stored for its own entries
    author: str = ""
    desc: str = ""
    kind: str = "opendocs"  # "opendocs" (ours, whole document) | "hancom" (한글's, read-only metadata)
    format: str = ""  # the document format of the snapshot ("hwp" | "hwpx"), ours only
    size: int = 0
    readable: bool = True  # False: the entry could be listed but its content cannot be decoded
    lock: bool = False
    auto: bool = False
    store: str = ""  # the stream/part name
    text: bool = False  # 한글's entries: a document in HWPML lies with it, whose text can be read

    def json(self) -> dict:
        return {"n": self.n, "date": self.date, "author": self.author, "desc": self.desc, "kind": self.kind,
                "format": self.format, "size": self.size, "readable": self.readable, "lock": self.lock, "auto": self.auto,
                "restorable": self.kind == "opendocs",
                "hasText": self.text or (self.kind == "opendocs" and self.readable)}


# ------------------------------------------------------------------ containers --


class _Cfb:
    format = "hwp"

    def __init__(self, cfb: CompoundFile) -> None:
        self.cfb = cfb

    def names(self) -> list[str]:
        return self.cfb.streams()

    def read(self, name: str) -> bytes:
        return self.cfb.read(name)

    def write(self, name: str, data: bytes) -> None:
        self.cfb.write(name, data)

    def remove(self, name: str) -> None:
        self.cfb.delete(name)
        parent = name.rsplit("/", 1)[0] if "/" in name else ""
        if parent and parent in self.cfb and not any(n.startswith(parent + "/") for n in self.cfb.streams()):
            self.cfb.delete(parent)

    def ours(self, n: int) -> str:
        return f"{HWP_DIR}/Version{n}"

    def match(self, name: str) -> int | None:
        m = HWP_NAME.match(name)
        return int(m.group(1)) if m else None


class _Zip:
    format = "hwpx"

    def __init__(self, pkg: HwpxPackage) -> None:
        self.pkg = pkg

    def names(self) -> list[str]:
        return self.pkg.names()

    def read(self, name: str) -> bytes:
        return self.pkg.read(name)

    def write(self, name: str, data: bytes) -> None:
        self.pkg.write(name, data, compress=False)  # the blob is deflated already

    def remove(self, name: str) -> None:
        self.pkg.remove(name)
        if "Contents/content.hpf" not in self.pkg:  # a listed part leaves the manifest too
            return
        try:
            part = self.pkg.xml("Contents/content.hpf")
        except Exception:  # noqa: BLE001
            return
        ids, changed = set(), False
        for parent in list(part.root.iter()):
            for child in list(parent):
                if child.tag.endswith("}item") and child.get("href") == name:
                    ids.add(child.get("id"))
                    parent.remove(child)
                    changed = True
        for parent in list(part.root.iter()):
            for child in list(parent):
                if child.tag.endswith("}itemref") and child.get("idref") in ids:
                    parent.remove(child)
        if changed:
            self.pkg.mark_dirty("Contents/content.hpf")

    def ours(self, n: int) -> str:
        return f"{HWP_DIR}/Version{n}.bin"

    def match(self, name: str) -> int | None:
        m = HWPX_NAME.match(name)
        return int(m.group(1)) if m else None


def wrap(obj):
    """A container for an open :class:`CompoundFile` or :class:`HwpxPackage`."""
    if isinstance(obj, CompoundFile):
        return _Cfb(obj)
    if isinstance(obj, HwpxPackage):
        return _Zip(obj)
    raise TypeError("a compound file or an HWPX package is needed")


def open_bytes(data: bytes):
    """A container for the bytes of an HWP 5.0 or HWPX file."""
    try:
        if data[:8] == CFB_MAGIC:
            return _Cfb(CompoundFile.open(data))
        if data[:4] == b"PK\x03\x04":
            return _Zip(HwpxPackage.open(data))
    except (CfbError, HwpxError, R.HwpError, struct.error, ValueError, IndexError, KeyError) as exc:
        raise HistoryError(f"cannot read the file: {exc}") from None
    raise HistoryError("not an HWP or HWPX file")


def to_bytes(c) -> bytes:
    return c.cfb.to_bytes() if isinstance(c, _Cfb) else c.pkg.to_bytes()


# ------------------------------------------------------------------ our blobs --


def _check_text(value, what: str, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit or any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
        raise HistoryError(f"bad {what}")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise HistoryError(f"bad {what}: it holds an invalid character") from None
    return value


def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pack(meta: dict, snapshot: bytes) -> bytes:
    head = json.dumps(meta, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return MAGIC + struct.pack("<I", len(head)) + head + R.compress(snapshot)


def _unpack_meta(blob: bytes) -> tuple[dict, int]:
    if blob[:5] != MAGIC or len(blob) < 9:
        raise HistoryError("not a version of this editor")
    (n,) = struct.unpack_from("<I", blob, 5)
    if n > 1 << 16 or 9 + n > len(blob):
        raise HistoryError("damaged version")
    try:
        meta = json.loads(blob[9: 9 + n].decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise HistoryError("damaged version") from None
    if not isinstance(meta, dict):
        raise HistoryError("damaged version")
    return meta, 9 + n


def _ours(c, name: str, n: int) -> Version:
    try:
        meta, _ = _unpack_meta(c.read(name))
    except (HistoryError, KeyError):
        return Version(n, kind="opendocs", readable=False, store=name)

    def s(key: str, limit: int) -> str:
        v = meta.get(key)
        return v[:limit] if isinstance(v, str) else ""

    size = meta.get("size")
    return Version(n, s("date", 40), s("author", 200), s("desc", 2000), "opendocs", s("format", 8) if meta.get("format") in ("hwp", "hwpx") else "",
                   size if isinstance(size, int) and not isinstance(size, bool) else 0, True, meta.get("lock") is True, meta.get("auto") is True, name)


# ------------------------------------------------------------------ 한글's own entries (read only) --


def _systemdate(data: bytes) -> str:
    """SYSTEMDATE: year, month, day of week, day, hour, minute, second, milliseconds (WORD each) [스펙 표 157 / Win32]."""
    if len(data) < 14:
        return ""
    y, mo, _dow, d, h, mi, s = struct.unpack_from("<7H", data, 0)
    if not (1601 <= y <= 9999 and 1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 and s < 62):
        return ""
    return f"{y:04d}-{mo:02d}-{d:02d}T{h:02d}:{mi:02d}:{min(s, 59):02d}"


def _wchars(data: bytes) -> str:
    """A WCHAR record: UTF-16LE, possibly with a WORD length in front [추정: the spec shows only the type WCHAR]."""
    if len(data) >= 2:
        (n,) = struct.unpack_from("<H", data, 0)
        if 2 + 2 * n == len(data):
            data = data[2:]
    try:
        return data.decode("utf-16-le").rstrip("\x00")
    except UnicodeDecodeError:
        return ""


def _hancom_hwp(c: _Cfb, name: str, n: int) -> Version:
    """A ``DocHistory/VersionLog<n>`` stream: metadata when the stream can be inflated and parsed [추정], else unreadable."""
    raw = c.read(name)
    v = Version(n, kind="hancom", size=len(raw), readable=False, store=name)
    try:
        recs = R.parse_records(R.decompress(raw, 64 * 1024 * 1024))
    except Exception:  # noqa: BLE001 - encrypted (the spec does not say how) or damaged: listed, not decoded
        return v
    if not recs or recs[0].tag != 0x10:
        return v
    v.readable = True
    for r in recs:
        if r.tag == 0x10 and len(r.data) >= 2:
            (flag,) = struct.unpack_from("<H", r.data, 0)
            v.lock = bool(flag & 0x40)
            if len(r.data) >= 6:
                v.auto = bool(struct.unpack_from("<I", r.data, 2)[0] & 1)
        elif r.tag == 0x20 and len(r.data) >= 4:
            v.n = struct.unpack_from("<I", r.data, 0)[0]
        elif r.tag == 0x21:
            v.date = _systemdate(r.data)
        elif r.tag == 0x22:
            v.author = _wchars(r.data)[:200]
        elif r.tag == 0x23:
            v.desc = _wchars(r.data)[:2000]
        elif r.tag == 0x31 and r.data:
            v.text = True
    return v


def hwpml_text(data: bytes, limit: int = 200_000) -> tuple[str, int]:
    """The text of an HWPML document and its paragraph count [스펙: HWPML, P > TEXT > CHAR]; styles, pictures and
    layout are not read, and nothing is turned into a document."""
    try:
        root = X.parse(data)
    except X.XmlError as exc:
        raise HistoryError(f"HWPML 문서를 읽을 수 없습니다: {exc}") from None
    if root.local != "HWPML":
        raise HistoryError("HWPML 문서가 아닙니다")
    out, size, count = [], 0, 0
    marks = {"TAB": "\t", "LINEBREAK": "\n", "HYPEN": "-", "NBSPACE": " ", "FWSPACE": " "}
    for p in root.iter():
        if p.local != "P":
            continue
        parts = []
        for text in p.findall("TEXT"):
            for char in text.findall("CHAR"):
                parts += [c if isinstance(c, str) else marks.get(getattr(c, "local", ""), "") for c in char.children]
        line = "".join(parts)
        count += 1
        size += len(line) + 1
        out.append(line)
        if size > limit:
            break
    return "\n".join(out)[:limit], count


def hancom_text(c, n: int, kind: str) -> tuple[str, int]:
    """The text of the HWPML document 한글 kept with its history: the HWPX part ``historylastdoc.hml`` (``kind``
    "lastdoc") or the LASTDOCDATA record of a HWP 5.0 entry that can be read."""
    if kind == "lastdoc" and isinstance(c, _Zip):
        for name in c.names():
            if HWPX_LASTDOC.match(name):
                return hwpml_text(c.read(name))
    elif kind == "hancom" and isinstance(c, _Cfb):
        for v in list_versions(c):
            if v.kind == "hancom" and v.n == n and v.text:
                recs = R.parse_records(R.decompress(c.read(v.store), 64 * 1024 * 1024))
                raw = next(r.data for r in recs if r.tag == 0x31)
                xml = raw.decode("utf-16-le", "replace").lstrip("\ufeff").rstrip("\x00")
                xml = re.sub(r"^<\?xml[^>]*\?>", "", xml)
                return hwpml_text(xml.encode("utf-8", "replace"))
    raise HistoryError("이 항목에는 읽을 수 있는 본문이 없습니다")


def _hancom_hwpx(c: _Zip, name: str) -> list[Version]:
    """``hhs:historyEntry`` elements of a history part [추정: schema only]."""
    try:
        root = ET.fromstring(c.read(name))
    except (ET.ParseError, KeyError):
        return []
    if root.tag.rsplit("}", 1)[-1] != "history":
        return []
    out = []
    for k, e in enumerate(x for x in root if x.tag.rsplit("}", 1)[-1] == "historyEntry"):
        try:
            n = int(e.get("revisionNumber", k))
        except ValueError:
            n = k
        out.append(Version(n, (e.get("revisionDate") or "")[:40], (e.get("revisionAuthor") or "")[:200], (e.get("revisionDesc") or "")[:2000],
                           "hancom", "", len(ET.tostring(e)), True, e.get("revisionLock") == "1" or e.get("revisionLock") == "true",
                           e.get("autoSave") == "1" or e.get("autoSave") == "true", name))
    return out


def hancom_names(c) -> list[str]:
    if isinstance(c, _Cfb):
        return [n for n in c.names() if n.startswith("DocHistory/")]
    return [n for n in c.names() if HWPX_HANCOM.match(n)]


# ------------------------------------------------------------------ the API --


def list_versions(c) -> list[Version]:
    """Our versions (by number) and, after them, those 한글 stored (metadata when readable)."""
    mine, theirs = [], []
    for name in c.names():
        n = c.match(name)
        if n is not None:
            mine.append(_ours(c, name, n))
    mine.sort(key=lambda v: v.n)
    for name in hancom_names(c):
        if isinstance(c, _Cfb):
            m = re.match(r"^DocHistory/VersionLog(\d+)$", name)
            if m:
                theirs.append(_hancom_hwp(c, name, int(m.group(1))))
        else:
            if HWPX_LASTDOC.match(name):
                theirs.append(Version(-1, desc="한글 이력에 함께 저장된 마지막 문서", kind="lastdoc", size=len(c.read(name)),
                                      store=name, text=True))
            else:
                theirs += _hancom_hwpx(c, name)
    theirs.sort(key=lambda v: v.n)
    return mine + theirs


def has_history(c) -> bool:
    return any(c.match(n) is not None for n in c.names())


def next_number(c) -> int:
    return max([c.match(n) or 0 for n in c.names() if c.match(n) is not None] + [0]) + 1


def read_snapshot(c, n: int) -> tuple[bytes, Version]:
    """The document bytes of our version ``n``."""
    name = c.ours(n)
    if name not in c.names():
        raise HistoryError(f"no version {n}")
    blob = c.read(name)
    meta, start = _unpack_meta(blob)
    try:
        data = R.decompress(blob[start:], MAX_SNAPSHOT)
    except Exception as exc:  # noqa: BLE001 - zlib errors, HwpError (too big)
        raise HistoryError(f"damaged version {n}: {exc}") from None
    return data, _ours(c, name, n)


def add_version(c, snapshot: bytes, *, author: str, desc: str, date: str | None = None, auto: bool = False) -> Version:
    """Keep ``snapshot`` (the document bytes, without history) as the next version."""
    author = _check_text(author, "author", 200)
    desc = _check_text(desc, "description", 2000)
    if not snapshot or snapshot[:8] != CFB_MAGIC and snapshot[:4] != b"PK\x03\x04":
        raise HistoryError("a version holds an HWP or HWPX document")
    fmt = "hwp" if snapshot[:8] == CFB_MAGIC else "hwpx"
    count = sum(1 for n in c.names() if c.match(n) is not None)
    if count >= MAX_VERSIONS:
        raise HistoryError(f"too many versions (at most {MAX_VERSIONS}): delete some first")
    n = next_number(c)
    meta = {"n": n, "date": date or now_iso(), "author": author, "desc": desc, "format": fmt, "size": len(snapshot), "auto": bool(auto), "lock": False}
    c.write(c.ours(n), _pack(meta, snapshot))
    return _ours(c, c.ours(n), n)


def remove_version(c, n: int) -> None:
    if isinstance(n, bool) or not isinstance(n, int):
        raise HistoryError("bad version number")
    name = c.ours(n)
    if name not in c.names():
        raise HistoryError(f"no version {n}" + (" (한글이 저장한 이력 항목은 하나씩 지울 수 없습니다)" if any(v.n == n for v in list_versions(c)) else ""))
    c.remove(name)


def clear(c, *, hancom: bool = True) -> int:
    """Remove every version (also 한글's own entries when ``hancom``; FileHeader bit 6 is cleared by the caller)."""
    names = [n for n in c.names() if c.match(n) is not None]
    if hancom:
        names += hancom_names(c)
    for name in names:
        c.remove(name)
    return len(names)


def strip(data: bytes) -> bytes:
    """``data`` without our versions (a version never holds the earlier ones)."""
    c = open_bytes(data)
    if not has_history(c):
        return data
    clear(c, hancom=False)
    return to_bytes(c)


def copy_versions(src, dst) -> int:
    """Copy our versions from one container to another (HWP <-> HWPX conversion: the blobs are format independent)."""
    n = 0
    for name in src.names():
        k = src.match(name)
        if k is not None:
            dst.write(dst.ours(k), src.read(name))
            n += 1
    return n


def blobs(c) -> list[tuple[int, bytes]]:
    return sorted((c.match(n), c.read(n)) for n in c.names() if c.match(n) is not None)


def text_of_model(model: dict, limit: int = 200_000) -> tuple[str, int]:
    """The plain text of an exported model (body, table cells, headers/footers, notes, text boxes) and its paragraph count."""
    out: list[str] = []
    size = [0]
    count = [0]

    def paragraphs(paras) -> None:
        for p in paras:
            if size[0] > limit:
                return
            parts = []
            for it in p.get("items", []):
                if "t" in it:
                    parts.append(it["t"])
                for lst in it.get("lists", []) or []:
                    paragraphs(lst.get("paragraphs", []))
            line = "".join(parts)
            count[0] += 1
            size[0] += len(line) + 1
            out.append(line)

    for sec in model.get("sections", []):
        paragraphs(sec.get("paragraphs", []))
    return "\n".join(out)[:limit], count[0]
