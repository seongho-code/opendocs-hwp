"""Convert an HWP 5.0 document to HWPX (the reverse of :mod:`.writer`).

    from opendocs_hwp.hwp5.to_hwpx import convert
    hwpx_bytes = convert(open("문서.hwp", "rb").read())

DocInfo becomes ``header.xml`` (:mod:`.to_hwpx_head`), each BodyText section a ``sectionN.xml``
(:mod:`.to_hwpx_body`, :mod:`.to_hwpx_objects`), BinData streams become ``BinData/`` files listed in the
manifest, the preview text and the summary information are carried over. Anything that has no HWPX counterpart
here raises :class:`HwpError`; :func:`convert_ex` also returns the harmless approximations as warnings.
"""

from __future__ import annotations

import datetime
import struct
from os import PathLike
from typing import BinaryIO

from .. import chart as C
from ..hwpx.package import BinaryItem, ExtraPart, Metadata, PackageParts, build_package
from ..hwpx.xmlwriter import to_xml_bytes
from . import records as R
from .document import HwpFile
from . import memo5 as M5
from .to_hwpx_body import Ids, Section, build_tree
from .to_hwpx_head import MEDIA_TYPES, Head, Rd


def convert(source: "str | PathLike | bytes | BinaryIO | HwpFile") -> bytes:
    """HWP 5.0 file (path, bytes, file object or an open :class:`HwpFile`) -> HWPX bytes."""
    return convert_ex(source)[0]


def convert_ex(source: "str | PathLike | bytes | BinaryIO | HwpFile") -> tuple[bytes, list[str]]:
    """Like :func:`convert`, also returning warnings about parts that were approximated or left out.

    A 배포용 문서 with copy/print restrictions is refused; see docs/hwp5-notes.md for the policy."""
    warnings: list[str] = []
    try:
        hwp = source if isinstance(source, HwpFile) else HwpFile.open(source)
        hwp.check_convertible()
        return _convert(hwp, warnings), warnings
    except R.HwpError:
        raise
    except (struct.error, IndexError, KeyError, ValueError, OverflowError) as exc:
        raise R.HwpError(f"cannot convert this document ({type(exc).__name__}: {exc})") from exc


def _convert(hwp: HwpFile, warnings: list[str]) -> bytes:
    head = Head(hwp.docinfo, warnings)
    names = [s for s in hwp.cfb.streams() if s.startswith("BodyText/Section")]
    names.sort(key=lambda s: int(s.rsplit("Section", 1)[1] or 0))
    if not names:
        raise R.HwpError("the document has no BodyText section")
    header_el = head.element(len(names))  # first: the body may add an empty border fill to it
    ids = Ids()
    sections, extra = [], []
    charts = _Charts(hwp, head, extra)
    body, tail = M5.split_tail(hwp.records(names[-1]))  # 한글's memos: their paragraphs end the last section
    memos = {number: (lh, paras) for number, _head, lh, paras in M5.groups(build_tree(tail))} if tail else {}
    for k, stream in enumerate(names):
        converter = Section(head, warnings, ids, charts)
        converter.memos = memos
        root, masters = converter.element(build_tree(body if k == len(names) - 1 else hwp.records(stream)), k)
        sections.append(to_xml_bytes(root))
        for master in masters:
            extra.append(ExtraPart(master.attrs["id"], f"Contents/{master.attrs['id'].replace('masterpage', 'masterPage')}.xml",
                                   "application/xml", to_xml_bytes(master), spine=True))
    binaries = _binaries(hwp, head, warnings)
    from .. import history as H

    if any(H.HWP_NAME.match(n) for n in hwp.cfb.streams()):  # the versions this editor kept (history.py); 한글's DocHistory is dropped
        for n, blob in H.blobs(H.wrap(hwp.cfb)):
            extra.append(ExtraPart(f"odhist{n}", f"{H.HWP_DIR}/Version{n}.bin", "application/octet-stream", blob, listed=False))
    parts = PackageParts(header_xml=to_xml_bytes(header_el), section_xmls=sections, binaries=binaries,
                         extra_parts=extra, preview_lines=_preview(hwp), metadata=_metadata(hwp))
    return build_package(parts)


class _Charts:
    """Finds the charts among the OLE objects: ``chart(bin id)`` is the part name of a chart that has OOXML data.

    A chart whose compound file has only the old ``Contents`` stream (한글 Neo) stays a plain OLE object: its data
    is not documented well enough to write the OOXML chart from it. The part is written to the package but not listed
    in the manifest, as 한글 does."""

    def __init__(self, hwp: HwpFile, head: Head, extra: list[ExtraPart]) -> None:
        self.hwp, self.head, self.extra = hwp, head, extra
        self.names: dict[int, str | None] = {}

    def __call__(self, bin_id: int) -> str | None:
        if bin_id in self.names:
            return self.names[bin_id]
        self.names[bin_id] = None
        item = self.head.bins.get(bin_id)
        if item is not None and item["kind"] == "storage":
            from .. import ole as OLE
            streams = {s.lower(): s for s in self.hwp.cfb.streams()}
            name = next((s for low, s in streams.items() if low.startswith(item["stream"].lower())), None)
            if name is not None:
                data = self.hwp.cfb.read(name)
                if item["compress"] == 1 or (item["compress"] == 0 and self.hwp.header.compressed):
                    try:
                        data = R.decompress(data)
                    except Exception:
                        pass
                info = OLE.describe(data)
                if info is not None and info.chart_xml is not None and C.parse_chart(info.chart_xml) is not None:
                    href = f"Chart/chart{sum(1 for v in self.names.values() if v) + 1}.xml"
                    self.extra.append(ExtraPart(f"chart{len(self.extra)}", href, "application/xml", info.chart_xml,
                                                listed=False))
                    self.names[bin_id] = href
        return self.names[bin_id]


def _binaries(hwp: HwpFile, head: Head, warnings: list[str]) -> list[BinaryItem]:
    streams = {s.lower(): s for s in hwp.cfb.streams()}
    out = []
    for bin_id, item in head.bins.items():
        if item["kind"] == "link":
            if bin_id in head.used_bins:  # listed with isEmbeded="0" and the path as href, as 한글 writes a linked video
                ext = item["ext"]
                out.append(BinaryItem(item["id"], ext, "image/" + ext, b"", embedded=False, link=item["href"]))
            continue
        wanted = f"{item['stream']}{item['ext']}".lower()
        name = streams.get(wanted) or next((s for low, s in streams.items() if low.startswith(item["stream"].lower())), None)
        if name is None:
            if bin_id in head.used_bins:
                raise R.HwpError(f"BinData {bin_id} is listed in DocInfo but its stream is missing")
            warnings.append(f"BinData {bin_id} has no stream; skipped")
            continue
        data = hwp.cfb.read(name)
        compressed = item["compress"] == 1 or (item["compress"] == 0 and hwp.header.compressed)
        if compressed:
            try:
                data = R.decompress(data)
            except Exception:  # some writers store it uncompressed anyway
                pass
        ext = item["ext"]
        out.append(BinaryItem(item["id"], ext,
                              MEDIA_TYPES.get(ext, "application/octet-stream"), data, embedded=item["kind"] == "embed"))
    return out


def _preview(hwp: HwpFile) -> list[str]:
    if "PrvText" not in hwp.cfb:
        return []
    text = hwp.cfb.read("PrvText").decode("utf-16-le", "replace")
    return text.replace("\r\n", "\n").split("\n")


def _metadata(hwp: HwpFile) -> Metadata:
    meta = Metadata()
    name = next((s for s in hwp.cfb.streams() if s.endswith("HwpSummaryInformation")), None)
    if name is None:
        return meta
    try:
        props = _property_set(hwp.cfb.read(name))
    except (struct.error, IndexError, ValueError):
        return meta
    meta.title = props.get(2, "") if isinstance(props.get(2), str) else ""
    meta.subject = props.get(3, "") if isinstance(props.get(3), str) else ""
    meta.creator = props.get(4, "") if isinstance(props.get(4), str) else ""
    meta.keywords = props.get(5, "") if isinstance(props.get(5), str) else ""
    meta.description = props.get(6, "") if isinstance(props.get(6), str) else ""
    meta.last_saved_by = props.get(8, "") if isinstance(props.get(8), str) else ""
    for pid, attr in ((12, "created"), (13, "modified")):
        if isinstance(props.get(pid), datetime.datetime):
            setattr(meta, attr, props[pid])
    return meta


def _property_set(data: bytes) -> dict:
    """The first section of an OLE property set stream: property id -> str / FILETIME as datetime."""
    (count,) = struct.unpack_from("<I", data, 24)
    if count < 1:
        return {}
    (offset,) = struct.unpack_from("<I", data, 44)
    n_props = struct.unpack_from("<I", data, offset + 4)[0]
    out: dict = {}
    for k in range(min(n_props, 64)):
        pid, poff = struct.unpack_from("<II", data, offset + 8 + 8 * k)
        pos = offset + poff
        (vt,) = struct.unpack_from("<I", data, pos)
        if vt == 0x1E:  # VT_LPSTR
            (n,) = struct.unpack_from("<I", data, pos + 4)
            raw = data[pos + 8: pos + 8 + n].split(b"\x00")[0]
            try:
                out[pid] = raw.decode("cp949")
            except UnicodeDecodeError:
                out[pid] = raw.decode("latin-1")
        elif vt == 0x1F:  # VT_LPWSTR
            (n,) = struct.unpack_from("<I", data, pos + 4)
            out[pid] = data[pos + 8: pos + 8 + 2 * n].decode("utf-16-le", "replace").split("\x00")[0]
        elif vt == 0x40:  # VT_FILETIME
            (ft,) = struct.unpack_from("<Q", data, pos + 4)
            if ft:
                try:
                    out[pid] = (datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)
                                + datetime.timedelta(microseconds=ft // 10))
                except OverflowError:
                    pass
    return out
