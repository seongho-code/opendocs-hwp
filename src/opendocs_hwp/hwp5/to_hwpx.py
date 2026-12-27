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
import re
import struct
import zlib
from os import PathLike
from typing import BinaryIO

from .. import chart as C
from ..hwpx.package import BinaryItem, ExtraPart, Metadata, PackageParts, build_package
from ..hwpx.xmlwriter import to_xml_bytes
from . import records as R
from . import scripts as SC
from .distribution import decrypt_stream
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
    extra += _scripts(hwp, warnings)
    _losses(hwp, names, warnings)
    binaries = _binaries(hwp, head, warnings)
    from .. import history as H

    if any(H.HWP_NAME.match(n) for n in hwp.cfb.streams()):  # the versions this editor kept (history.py); 한글's DocHistory is dropped (_losses)
        for n, blob in H.blobs(H.wrap(hwp.cfb)):
            extra.append(ExtraPart(f"odhist{n}", f"{H.HWP_DIR}/Version{n}.bin", "application/octet-stream", blob, listed=False))
    parts = PackageParts(header_xml=to_xml_bytes(header_el), section_xmls=sections, binaries=binaries,
                         extra_parts=extra, preview_lines=_preview(hwp), metadata=_metadata(hwp),
                         caret=head.caret)
    return build_package(parts)


def _scripts(hwp: HwpFile, warnings: list[str]) -> list[ExtraPart]:
    """DefaultJScript as HWPX ``Scripts/`` parts (see :mod:`.scripts`); none for 한글's empty script."""
    names = [s for s in hwp.cfb.streams() if s.startswith("Scripts/")]
    lost = sum(n not in (SC.STREAM, SC.VERSION_STREAM) for n in names)
    texts = None
    if SC.STREAM in names:
        try:
            data = hwp.cfb.read(SC.STREAM)
            if hwp.distribution is not None:  # 배포용 문서 encrypt this stream like the body [관찰: distribution.hwp]
                data = decrypt_stream(data)[1]
            if hwp.header.compressed:
                try:
                    data = R.decompress(data)
                except zlib.error:  # some writers store it uncompressed anyway
                    pass
            texts = SC.parse(data)
        except (ValueError, struct.error, R.HwpError):
            lost += 1
    if lost:
        warnings.append(f"문서 스크립트 {lost}개는 읽지 못해 옮기지 않았습니다(원본 .hwp에는 남습니다).")
    if texts is None or SC.is_default(texts):
        return []
    return [ExtraPart(SC.PART_IDS[k], SC.part_name(k), SC.MEDIA_TYPE, text.encode("utf-16-le", "surrogatepass"), spine=True)
            for k, text in enumerate(texts) if k < 2 or text]


def _losses(hwp: HwpFile, sections: list[str], warnings: list[str]) -> None:
    """Warn about records that may hold settings whose layout is not known (nothing is guessed from them)."""
    params = numbered = links = 0
    for stream in sections:
        stack: list[R.Record] = []
        for r in hwp.records(stream):
            while stack and stack[-1].level >= r.level:
                stack.pop()
            if r.tag == R.TAG_CTRL_DATA:  # a parameter set: WORD id, INT16 item count [스펙 표 50]
                ctrl = next((p for p in reversed(stack) if p.tag == R.TAG_CTRL_HEADER), None)
                if ctrl is not None and ctrl.data[:4][::-1] in (b"gso ", b"tbl ", b"eqed") and r.data[2:4] > b"\0\0":
                    params += 1
            elif r.tag == R.TAG_CTRL_HEADER and r.data[:4][::-1] == b"secd":
                # [추정] 줄 번호 is in the bits or trailing bytes the spec (표 129, 130) leaves open; all zero without it
                numbered += any(r.data[30:]) or bool(int.from_bytes(r.data[4:8], "little") & 0x1F80FCC0)
            elif r.tag == R.TAG_LIST_HEADER and stack and stack[-1].tag == R.TAG_SHAPE_COMPONENT:
                # [추정] a text box link would be in the 8 undescribed bytes after the text width
                links += any(r.data[20:28])
            stack.append(r)
    history = sum(bool(re.match(r"DocHistory/VersionLog\d+$", s, re.I)) for s in hwp.cfb.streams())
    kept = "옮기지 않았습니다(원본 .hwp에는 남습니다)."
    warnings += [f"{what} {kept}" for n, what in (
        (params, f"개체 {params}개의 추가 설정(하이퍼링크 등)은 형식을 몰라"),
        (numbered, f"구역 {numbered}개의 해석하지 못하는 설정(줄 번호 등)은"),
        (links, f"글상자 {links}개의 해석하지 못하는 설정(글상자 연결 등)은"),
        (history, f"한글 문서 이력 {history}개는")) if n]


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
