"""HWP 5.0 stream primitives: FileHeader, compression and records.

References are to "한글 문서 파일 형식 5.0" revision 1.3 (Hancom, 2018-11):
FileHeader is table 3, the record header is §3.2 / figure 2, tag ids are
tables 13 and 57.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

SIGNATURE = b"HWP Document File"

# FileHeader property bits (table 3)
FLAG_COMPRESSED = 1 << 0
FLAG_ENCRYPTED = 1 << 1
FLAG_DISTRIBUTION = 1 << 2
FLAG_SCRIPT = 1 << 3
FLAG_DRM = 1 << 4
FLAG_XML_TEMPLATE = 1 << 5
FLAG_HISTORY = 1 << 6
FLAG_SIGNATURE = 1 << 7
FLAG_CERT_ENCRYPTED = 1 << 8
FLAG_CERT_DRM = 1 << 10
FLAG_PRIVATE_INFO = 1 << 13  # 개인 정보 보안 문서 [스펙 표 3]
FLAG_TRACK_CHANGES = 1 << 14
FLAG_VIDEO = 1 << 16  # 비디오 컨트롤 포함 여부 [스펙 표 3]

HWPTAG_BEGIN = 0x10

# DocInfo (table 13)
TAG_DOCUMENT_PROPERTIES = HWPTAG_BEGIN
TAG_ID_MAPPINGS = HWPTAG_BEGIN + 1
TAG_BIN_DATA = HWPTAG_BEGIN + 2
TAG_FACE_NAME = HWPTAG_BEGIN + 3
TAG_BORDER_FILL = HWPTAG_BEGIN + 4
TAG_CHAR_SHAPE = HWPTAG_BEGIN + 5
TAG_TAB_DEF = HWPTAG_BEGIN + 6
TAG_NUMBERING = HWPTAG_BEGIN + 7
TAG_BULLET = HWPTAG_BEGIN + 8
TAG_PARA_SHAPE = HWPTAG_BEGIN + 9
TAG_STYLE = HWPTAG_BEGIN + 10
TAG_DOC_DATA = HWPTAG_BEGIN + 11
TAG_DISTRIBUTE_DOC_DATA = HWPTAG_BEGIN + 12
TAG_COMPATIBLE_DOCUMENT = HWPTAG_BEGIN + 14
TAG_LAYOUT_COMPATIBILITY = HWPTAG_BEGIN + 15
TAG_TRACKCHANGE = HWPTAG_BEGIN + 16
TAG_MEMO_SHAPE = HWPTAG_BEGIN + 76
TAG_MEMO_LIST = HWPTAG_BEGIN + 77  # 메모 목록: the number of a memo whose paragraphs follow (hwp5/memo5.py)
TAG_FORBIDDEN_CHAR = HWPTAG_BEGIN + 78
TAG_TRACK_CHANGE = HWPTAG_BEGIN + 80
TAG_TRACK_CHANGE_AUTHOR = HWPTAG_BEGIN + 81

# Body text (table 57)
TAG_PARA_HEADER = HWPTAG_BEGIN + 50
TAG_PARA_TEXT = HWPTAG_BEGIN + 51
TAG_PARA_CHAR_SHAPE = HWPTAG_BEGIN + 52
TAG_PARA_LINE_SEG = HWPTAG_BEGIN + 53
TAG_PARA_RANGE_TAG = HWPTAG_BEGIN + 54
TAG_CTRL_HEADER = HWPTAG_BEGIN + 55
TAG_LIST_HEADER = HWPTAG_BEGIN + 56
TAG_PAGE_DEF = HWPTAG_BEGIN + 57
TAG_FOOTNOTE_SHAPE = HWPTAG_BEGIN + 58
TAG_PAGE_BORDER_FILL = HWPTAG_BEGIN + 59
TAG_SHAPE_COMPONENT = HWPTAG_BEGIN + 60
TAG_TABLE = HWPTAG_BEGIN + 61
TAG_SHAPE_COMPONENT_LINE = HWPTAG_BEGIN + 62
TAG_SHAPE_COMPONENT_RECTANGLE = HWPTAG_BEGIN + 63
TAG_SHAPE_COMPONENT_ELLIPSE = HWPTAG_BEGIN + 64
TAG_SHAPE_COMPONENT_ARC = HWPTAG_BEGIN + 65
TAG_SHAPE_COMPONENT_POLYGON = HWPTAG_BEGIN + 66
TAG_SHAPE_COMPONENT_CURVE = HWPTAG_BEGIN + 67
TAG_SHAPE_COMPONENT_OLE = HWPTAG_BEGIN + 68
TAG_SHAPE_COMPONENT_PICTURE = HWPTAG_BEGIN + 69
TAG_SHAPE_COMPONENT_CONTAINER = HWPTAG_BEGIN + 70
TAG_CTRL_DATA = HWPTAG_BEGIN + 71
TAG_EQEDIT = HWPTAG_BEGIN + 72
TAG_SHAPE_COMPONENT_TEXTART = HWPTAG_BEGIN + 74
TAG_VIDEO_DATA = HWPTAG_BEGIN + 82  # 비디오 데이터 [스펙 표 57]

TAG_NAMES = {v: k[4:] for k, v in globals().items() if k.startswith("TAG_")}


class HwpError(ValueError):
    pass


@dataclass
class FileHeader:
    version: tuple[int, int, int, int] = (5, 0, 3, 4)
    flags: int = FLAG_COMPRESSED
    flags2: int = 0
    encrypt_version: int = 0
    kogl_country: int = 0
    reserved: bytes = b"\x00" * 207
    signature: bytes = SIGNATURE + b"\x00" * (32 - len(SIGNATURE))

    @classmethod
    def parse(cls, data: bytes) -> "FileHeader":
        if len(data) < 256 or not data.startswith(SIGNATURE):
            raise HwpError("not an HWP 5.0 file (FileHeader signature)")
        version_raw, flags, flags2, encrypt = struct.unpack_from("<IIII", data, 32)
        version = ((version_raw >> 24) & 0xFF, (version_raw >> 16) & 0xFF, (version_raw >> 8) & 0xFF, version_raw & 0xFF)
        return cls(version, flags, flags2, encrypt, data[48], data[49:256], data[:32])

    def to_bytes(self) -> bytes:
        mm, nn, pp, rr = self.version
        out = self.signature[:32].ljust(32, b"\x00")
        out += struct.pack("<IIII", (mm << 24) | (nn << 16) | (pp << 8) | rr, self.flags, self.flags2, self.encrypt_version)
        out += bytes([self.kogl_country]) + self.reserved[:207].ljust(207, b"\x00")
        return out

    @property
    def compressed(self) -> bool:
        return bool(self.flags & FLAG_COMPRESSED)

    @property
    def version_str(self) -> str:
        return ".".join(map(str, self.version))

    def at_least(self, *version: int) -> bool:
        return self.version >= tuple(version)


#: The most one inflated stream may be (bytes). A deflate stream can expand about 1000 times, so a few kilobytes of
#: crafted data would otherwise fill the memory; the largest stream of a real document (a big picture) is far below.
MAX_INFLATED = 512 * 1024 * 1024


def decompress(data: bytes, limit: int | None = None) -> bytes:
    """Raw deflate (no zlib header), as 한글 writes compressed streams.

    The output is produced in steps and counted as it grows; more than ``limit`` bytes is an :class:`HwpError`
    (a decompression bomb), whatever sizes the file claims."""
    limit = MAX_INFLATED if limit is None else limit
    d = zlib.decompressobj(-15)
    out = bytearray()
    pending = data
    while not d.eof:
        chunk = d.decompress(pending, 1 << 20)
        out += chunk
        if len(out) > limit:
            raise HwpError(f"a compressed stream inflates to more than {limit >> 20} MB; refused (decompression bomb)")
        pending = d.unconsumed_tail
        if not chunk and not pending:
            break
    out += d.flush()
    if len(out) > limit:
        raise HwpError(f"a compressed stream inflates to more than {limit >> 20} MB; refused (decompression bomb)")
    return bytes(out)


def compress(data: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


@dataclass
class Record:
    tag: int
    level: int
    data: bytes
    #: The size was written in the extra DWORD even though it fits in 12 bits
    #: (kept so that untouched records are written back identically).
    long_size: bool = False

    @property
    def name(self) -> str:
        return TAG_NAMES.get(self.tag, f"0x{self.tag:03X}")

    def __repr__(self) -> str:
        return f"<Record {self.name} level={self.level} {len(self.data)} B>"


def parse_records(data: bytes) -> list[Record]:
    records = []
    pos = 0
    end = len(data)
    while pos < end:
        if pos + 4 > end:
            raise HwpError(f"truncated record header at {pos}")
        (header,) = struct.unpack_from("<I", data, pos)
        pos += 4
        tag, level, size = header & 0x3FF, (header >> 10) & 0x3FF, header >> 20
        long_size = size == 0xFFF
        if long_size:
            if pos + 4 > end:
                raise HwpError(f"truncated record size at {pos}")
            (size,) = struct.unpack_from("<I", data, pos)
            pos += 4
        if pos + size > end:
            raise HwpError(f"record {tag:#x} at {pos} runs past the stream end")
        records.append(Record(tag, level, data[pos : pos + size], long_size and size < 0xFFF))
        pos += size
    return records


def serialize_records(records: list[Record]) -> bytes:
    out = bytearray()
    for r in records:
        size = len(r.data)
        if size >= 0xFFF or r.long_size:
            out += struct.pack("<II", r.tag | (r.level << 10) | (0xFFF << 20), size)
        else:
            out += struct.pack("<I", r.tag | (r.level << 10) | (size << 20))
        out += r.data
    return bytes(out)


# ---------------------------------------------------------------------------
# Column definition (CTRL_HEADER "cold")
# ---------------------------------------------------------------------------


def parse_column_def(data: bytes) -> dict:
    """The fields of a column definition's CTRL_HEADER data (id included).

    [관찰: hwplib 읽기 코드(Apache-2.0); 스펙 표 138의 "너비 배열"과 다름] Layout after the 4 id bytes:
    equal widths (or fewer than 2 columns): attr u16, gap u16, attr2 u16; unequal widths: attr u16, attr2 u16, then
    (width u16, gap u16) per column, with no separate gap word. Both end with line type u8, width u8, color u32.
    """
    attr = struct.unpack_from("<H", data, 4)[0] if len(data) >= 6 else 4
    count = max(attr >> 2 & 0xFF, 1)
    same = bool(attr >> 12 & 1) or count < 2
    pos = 6
    gap = 0
    pairs: list[tuple[int, int]] = []
    if same:
        if len(data) >= pos + 2:
            gap = struct.unpack_from("<H", data, pos)[0]
        pos += 2
    attr2 = struct.unpack_from("<H", data, pos)[0] if len(data) >= pos + 2 else 0
    pos += 2
    if not same:
        if len(data) >= pos + 4 * count:
            pairs = [struct.unpack_from("<HH", data, pos + 4 * i) for i in range(count)]
        else:  # damaged: read the columns as equal ones
            same = True
        pos += 4 * count
    line = struct.unpack_from("<BBI", data, pos) if len(data) >= pos + 6 else (0, 0, 0)
    return {"attr": attr, "count": count, "same": same, "gap": gap, "attr2": attr2, "pairs": pairs, "line": line}


def build_column_def(attr: int, same: bool, gap: int, attr2: int, pairs: list[tuple[int, int]],
                     line: tuple[int, int, int]) -> bytes:
    """Inverse of :func:`parse_column_def` (``attr`` bit 12 and the count must already match ``same``)."""
    out = b"dloc" + struct.pack("<H", attr)
    if same:
        out += struct.pack("<HH", gap, attr2)
    else:
        out += struct.pack("<H", attr2) + b"".join(struct.pack("<HH", w, g) for w, g in pairs)
    return out + struct.pack("<BBI", *line)
