"""Reading untrusted ZIP and XML for the DOCX / ODT importers.

* ZIP: the limits of the HWPX reader (entry count, inflated size per entry and in total, ratio) apply; they are checked
  from the directory and again while inflating (``hwpx.archive.read_entries``).
* XML: a DOCTYPE (and so any entity) is refused outright, and ``xml.etree`` never fetches external resources. A part
  larger than ``MAX_XML_BYTES``, nested deeper than ``MAX_DEPTH`` or with more than ``MAX_NODES`` elements is refused.
* Nothing here touches the network or the file system.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET

from ..hwpx.archive import HwpxError, read_entries

MAX_XML_BYTES = 128 * 1024 * 1024
MAX_DEPTH = 200
MAX_NODES = 6_000_000


class OfficeError(ValueError):
    """A DOCX/ODT file that cannot be opened (damaged, hostile, or not of that format)."""


_DOCTYPE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


def read_zip(data: bytes) -> dict[str, bytes]:
    """name -> bytes of every file in the package, within the HWPX reader's limits. Names that are not plain relative
    paths (``..``, absolute, backslashes) are dropped."""
    if data[:4] != b"PK\x03\x04":
        raise OfficeError("not a ZIP package")
    try:
        entries = read_entries(io.BytesIO(data))
    except HwpxError as exc:
        raise OfficeError(str(exc)) from None
    except Exception as exc:  # noqa: BLE001 - whatever a damaged ZIP does
        raise OfficeError(f"cannot read the package: {exc}") from None
    out: dict[str, bytes] = {}
    for e in entries:
        name = e.name
        if "\\" in name or name.startswith("/") or ".." in name.split("/") or "\x00" in name:
            continue
        out[name] = e.data
    return out


class _Target:
    """Parser target that builds the tree and counts depth and nodes."""

    def __init__(self, what: str) -> None:
        self.builder = ET.TreeBuilder()
        self.what = what
        self.depth = 0
        self.nodes = 0

    def start(self, tag, attrs):
        self.depth += 1
        self.nodes += 1
        if self.depth > MAX_DEPTH:
            raise OfficeError(f"{self.what} is nested deeper than {MAX_DEPTH} levels")
        if self.nodes > MAX_NODES:
            raise OfficeError(f"{self.what} has too many elements")
        return self.builder.start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return self.builder.end(tag)

    def data(self, data):
        self.builder.data(data)

    def close(self):
        return self.builder.close()


def parse_xml(data: bytes, what: str = "XML part") -> ET.Element:
    """Parse one XML part safely (no DOCTYPE, bounded size and depth)."""
    if len(data) > MAX_XML_BYTES:
        raise OfficeError(f"{what} is larger than {MAX_XML_BYTES >> 20} MB")
    if _DOCTYPE.search(data):
        raise OfficeError(f"{what} has a DOCTYPE/ENTITY declaration; refused")
    parser = ET.XMLParser(target=_Target(what))
    try:
        parser.feed(data)
        return parser.close()
    except ET.ParseError as exc:
        raise OfficeError(f"{what} is not well-formed XML: {exc}") from None
    except RecursionError:
        raise OfficeError(f"{what} is nested too deeply") from None


def local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def q(ns: str, name: str) -> str:
    return "{%s}%s" % (ns, name)


_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")


def esc(text: str) -> str:
    """XML text escaping that also drops characters XML 1.0 cannot hold."""
    text = _CTRL.sub("", text)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def attr(value) -> str:
    return esc(str(value)).replace('"', "&quot;").replace("\n", "&#10;").replace("\t", "&#9;").replace("\r", "&#13;")
