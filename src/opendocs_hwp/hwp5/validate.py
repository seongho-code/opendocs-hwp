"""Structural checks for HWP 5.0 files.

These are the invariants 한글's own files satisfy and that a writer can get
wrong; they do not prove that 한글 will open a file, but every file 한글
rejected during development broke one of them.

* compound file, FileHeader signature and version, required streams;
* every stream decompresses and splits into records; record levels never
  jump by more than one;
* DocInfo: ID_MAPPINGS counts match the records that follow;
* per paragraph: ``nchars`` matches PARA_TEXT, the char shape / range tag /
  line segment counts match their records, char shape positions start at 0
  and increase, one CTRL_HEADER per extended control, shape ids exist;
* per paragraph list: only the last paragraph has bit 31 set, and a
  LIST_HEADER's paragraph count is right.
"""

from __future__ import annotations

import struct
from os import PathLike
from pathlib import Path

from ..hwpx.validate import Issue
from . import records as R
from .cfb import CfbError, CompoundFile
from .document import scan_text

#: ID_MAPPINGS entries (spec table 15) and the DocInfo records they count.
_MAPPED = [
    ("BIN_DATA", [R.TAG_BIN_DATA], 1),
    ("FACE_NAME", [R.TAG_FACE_NAME], 7),  # seven language slots, summed
    ("BORDER_FILL", [R.TAG_BORDER_FILL], 1),
    ("CHAR_SHAPE", [R.TAG_CHAR_SHAPE], 1),
    ("TAB_DEF", [R.TAG_TAB_DEF], 1),
    ("NUMBERING", [R.TAG_NUMBERING], 1),
    ("BULLET", [R.TAG_BULLET], 1),
    ("PARA_SHAPE", [R.TAG_PARA_SHAPE], 1),
    ("STYLE", [R.TAG_STYLE], 1),
]


def validate_hwp(source: str | PathLike | bytes) -> list[Issue]:
    """Return all problems found in an HWP 5.0 file (empty list = clean)."""
    issues: list[Issue] = []

    def error(part: str, message: str) -> None:
        issues.append(Issue(part, message, "error"))

    def warning(part: str, message: str) -> None:
        issues.append(Issue(part, message, "warning"))

    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    try:
        cfb = CompoundFile.open(data)
    except CfbError as exc:
        return [Issue("(file)", f"not a compound file: {exc}")]
    if "FileHeader" not in cfb:
        return [Issue("FileHeader", "missing")]
    try:
        header = R.FileHeader.parse(cfb.read("FileHeader"))
    except R.HwpError as exc:
        return [Issue("FileHeader", str(exc))]
    if header.version[0] != 5:
        error("FileHeader", f"version {header.version_str} is not 5.x")
    protected = R.FLAG_ENCRYPTED | R.FLAG_DISTRIBUTION | R.FLAG_DRM | R.FLAG_CERT_ENCRYPTED | R.FLAG_CERT_DRM
    if header.flags & protected == R.FLAG_DISTRIBUTION:
        return _validate_distribution(cfb, header, issues)
    if header.flags & protected:
        warning("FileHeader", "protected document: contents were not checked")
        return issues

    def records(stream: str) -> list[R.Record] | None:
        try:
            raw = cfb.read(stream)
            return R.parse_records(R.decompress(raw) if header.compressed else raw)
        except Exception as exc:  # zlib.error, HwpError
            error(stream, f"cannot read records: {exc}")
            return None

    if "DocInfo" not in cfb:
        error("DocInfo", "missing")
        docinfo = []
    else:
        docinfo = records("DocInfo") or []
    counts = _check_docinfo(docinfo, error)

    sections = sorted((s for s in cfb.streams() if s.startswith("BodyText/Section")),
                      key=lambda s: int(s.rsplit("Section", 1)[1] or 0))
    if not sections:
        error("BodyText", "no sections")
    bins = [r for r in docinfo if r.tag == R.TAG_BIN_DATA and len(r.data) >= 2]
    storage_ids = {struct.unpack_from("<H", r.data, 2)[0] for r in bins
                   if len(r.data) >= 4 and struct.unpack_from("<H", r.data)[0] & 0xF != 0}
    # a LINK record (type 0) has no storage id; it is referred to by its place in the list [추정]
    storage_ids |= {k + 1 for k, r in enumerate(bins) if struct.unpack_from("<H", r.data)[0] & 0xF == 0}
    videos = 0
    for stream in sections:
        recs = records(stream)
        if recs is not None:
            _check_section(stream, recs, counts, error)
            videos += _check_videos(stream, recs, storage_ids, error, warning)
    if videos and not header.flags & R.FLAG_VIDEO:
        warning("FileHeader", "the document has video objects but bit 16 (video control included) is not set")
    return issues


def _validate_distribution(cfb: CompoundFile, header: R.FileHeader, issues: list[Issue]) -> list[Issue]:
    """A 배포용 문서: the placeholder BodyText must parse, and the decrypted ViewText sections are checked as the
    BodyText of an ordinary document."""
    from .distribution import decrypt_stream

    views = sorted((s for s in cfb.streams() if s.startswith("ViewText/Section")),
                   key=lambda s: int(s.rsplit("Section", 1)[1] or 0))
    if not views:
        return issues + [Issue("ViewText", "배포용 문서 without ViewText sections")]
    for name in views:
        body = "BodyText/" + name.split("/", 1)[1]
        try:
            if body not in cfb:
                raise R.HwpError("missing")
            raw = cfb.read(body)
            R.parse_records(R.decompress(raw) if header.compressed else raw)
        except Exception as exc:  # noqa: BLE001
            issues.append(Issue(body, f"cannot read the placeholder records: {exc}", "error"))
        try:
            _info, plain = decrypt_stream(cfb.read(name))
            cfb.write(body, plain)
        except Exception as exc:  # noqa: BLE001
            issues.append(Issue(name, f"cannot decrypt: {exc}", "error"))
            return issues
    for name in [n for n in cfb.streams() if n.startswith("ViewText/")]:
        cfb.delete(name)
    if "ViewText" in cfb:
        cfb.delete("ViewText")
    header.flags &= ~R.FLAG_DISTRIBUTION
    cfb.write("FileHeader", header.to_bytes())
    return issues + validate_hwp(cfb.to_bytes())


def _check_docinfo(docinfo: list[R.Record], error) -> dict[str, int]:
    found: dict[int, int] = {}
    for r in docinfo:
        found[r.tag] = found.get(r.tag, 0) + 1
    counts = {name: found.get(tags[0], 0) for name, tags, _ in _MAPPED}
    mapping = next((r for r in docinfo if r.tag == R.TAG_ID_MAPPINGS), None)
    if mapping is None:
        if docinfo:
            error("DocInfo", "no ID_MAPPINGS record")
        return counts
    values = list(struct.unpack_from(f"<{len(mapping.data) // 4}i", mapping.data))
    k = 0
    for name, tags, slots in _MAPPED:
        declared = sum(values[k : k + slots])
        k += slots
        if declared != counts[name]:
            error("DocInfo", f"ID_MAPPINGS says {declared} {name} record(s), found {counts[name]}")
    return counts


def _check_section(stream: str, recs: list[R.Record], counts: dict[str, int], error) -> None:
    if not recs or recs[0].tag != R.TAG_PARA_HEADER or recs[0].level != 0:
        error(stream, "must start with a level 0 PARA_HEADER")
        return
    for i in range(1, len(recs)):
        if recs[i].level > recs[i - 1].level + 1:
            error(stream, f"record {i} ({recs[i].name}) jumps from level {recs[i - 1].level} to {recs[i].level}")
            return

    for i, r in enumerate(recs):
        if r.tag == R.TAG_PARA_HEADER:
            _check_paragraph(stream, recs, i, counts, error)

    # Paragraph lists: the section body and every LIST_HEADER.
    _check_list(stream, recs, -1, 0, error)
    for i, r in enumerate(recs):
        if r.tag == R.TAG_LIST_HEADER:
            _check_list(stream, recs, i, r.level, error)


def _check_videos(stream: str, recs: list[R.Record], storage_ids: set[int], error, warning) -> int:
    """HWPTAG_VIDEO_DATA records (spec 4.3.9.8): after a SHAPE_COMPONENT, BinData ids that exist. A record of a kind that
    is not read (unknown type) is only a warning: such records are kept byte for byte. Returns their count."""
    from ..app import video as VID

    count = 0
    for i, r in enumerate(recs):
        if r.tag != R.TAG_VIDEO_DATA:
            continue
        count += 1
        where = f"{stream} record {i}"
        data = VID.parse_record(r.data)
        if data is None:
            warning(where, "VIDEO_DATA is of a kind this code does not read; it is kept as it is")
            continue
        parent = next((recs[j] for j in range(i - 1, -1, -1) if recs[j].level < r.level), None)
        if parent is None or parent.tag != R.TAG_SHAPE_COMPONENT:
            error(where, "VIDEO_DATA does not belong to a SHAPE_COMPONENT")
        if data["type"] == "local" and data["file"] not in storage_ids:
            error(where, f"the video refers to BinData {data['file']}, which DocInfo does not list")
        if data["poster"] and data["poster"] not in storage_ids:
            error(where, f"the video thumbnail refers to BinData {data['poster']}, which DocInfo does not list")
    return count


def _children(recs: list[R.Record], i: int) -> list[R.Record]:
    level = recs[i].level
    out = []
    j = i + 1
    while j < len(recs) and recs[j].level > level:
        if recs[j].level == level + 1:
            out.append(recs[j])
        j += 1
    return out


def _check_paragraph(stream: str, recs: list[R.Record], i: int, counts: dict[str, int], error) -> None:
    where = f"{stream} record {i}"
    header = recs[i]
    if len(header.data) < 22:
        error(where, "PARA_HEADER is shorter than 22 bytes")
        return
    nchars, _, para_shape, style, _, n_shapes, n_ranges, n_lines, _ = struct.unpack_from("<IIHBBHHHI", header.data)
    nchars &= 0x7FFFFFFF
    own = _children(recs, i)
    by_tag: dict[int, R.Record] = {}
    for r in own:
        by_tag.setdefault(r.tag, r)
    text = by_tag.get(R.TAG_PARA_TEXT)
    if text is None:
        if nchars != 1:
            error(where, f"nchars is {nchars} but there is no PARA_TEXT")
        extended = 0
    else:
        if len(text.data) != 2 * nchars:
            error(where, f"nchars is {nchars} but PARA_TEXT holds {len(text.data) // 2} WCHARs")
        last, extended = scan_text(text.data)
        if last != 13:
            error(where, "PARA_TEXT does not end with the paragraph end (13)")
    ctrl_headers = sum(1 for r in own if r.tag == R.TAG_CTRL_HEADER)
    if extended != ctrl_headers:
        error(where, f"{extended} extended control(s) in the text but {ctrl_headers} CTRL_HEADER record(s)")

    shapes_rec = by_tag.get(R.TAG_PARA_CHAR_SHAPE)
    shapes = [] if shapes_rec is None else [
        struct.unpack_from("<II", shapes_rec.data, k) for k in range(0, len(shapes_rec.data) - 7, 8)]
    if n_shapes != len(shapes):
        error(where, f"header says {n_shapes} char shape(s), PARA_CHAR_SHAPE has {len(shapes)}")
    if shapes:
        positions = [p for p, _ in shapes]
        if positions[0] != 0:
            error(where, "the first char shape does not start at 0")
        if any(b <= a for a, b in zip(positions, positions[1:])) or positions[-1] >= max(nchars, 1):
            error(where, f"char shape positions {positions} are not increasing inside the text")
        if counts["CHAR_SHAPE"]:
            bad = sorted({s for _, s in shapes if s >= counts["CHAR_SHAPE"]})
            if bad:
                error(where, f"char shape id(s) {bad} do not exist")
    if counts["PARA_SHAPE"] and para_shape >= counts["PARA_SHAPE"]:
        error(where, f"para shape id {para_shape} does not exist")
    if counts["STYLE"] and style >= counts["STYLE"]:
        error(where, f"style id {style} does not exist")

    lines = by_tag.get(R.TAG_PARA_LINE_SEG)
    have = 0 if lines is None else len(lines.data) // 36
    if n_lines != have:
        error(where, f"header says {n_lines} line segment(s), PARA_LINE_SEG has {have}")
    ranges = by_tag.get(R.TAG_PARA_RANGE_TAG)
    have = 0 if ranges is None else len(ranges.data) // 12
    if n_ranges != have:
        error(where, f"header says {n_ranges} range tag(s), PARA_RANGE_TAG has {have}")


def _check_list(stream: str, recs: list[R.Record], start: int, level: int, error) -> None:
    """Paragraphs of one list: after LIST_HEADER ``start`` (or the section body when -1)."""
    paragraphs = []
    j = start + 1
    while j < len(recs):
        r = recs[j]
        if r.level < level or (r.level == level and r.tag != R.TAG_PARA_HEADER):
            break
        if r.level == level:
            paragraphs.append(j)
        j += 1
    where = f"{stream} {'body' if start < 0 else f'list at record {start}'}"
    if not paragraphs:
        error(where, "has no paragraph")
        return
    lasts = [k for k in paragraphs if struct.unpack_from("<I", recs[k].data)[0] & 0x80000000]
    if lasts != [paragraphs[-1]]:
        error(where, "the last paragraph (and only it) must have bit 31 of nchars set")
    if start >= 0:
        (declared,) = struct.unpack_from("<h", recs[start].data)
        if declared != len(paragraphs):
            error(where, f"LIST_HEADER says {declared} paragraph(s), found {len(paragraphs)}")
