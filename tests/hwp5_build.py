"""Hand-built HWP 5.0 files for tests.

Hancom-saved .hwp files are not shipped with the repository, so the editing
tests use small documents assembled record by record. The records mirror what
한글 writes (checked against hwplib's test files and documents saved by 한글
2018-2024): the first paragraph starts with the secd/cold controls, paragraph
lists in controls are a LIST_HEADER followed by PARA_HEADERs at the same
level, and so on. Only the records the editor reads are filled in; the files
are not meant to be opened in 한글.
"""

from __future__ import annotations

import struct

from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile


def ctrl_id(name: str) -> bytes:
    """A control id as stored: the four characters as a little-endian UINT32."""
    return name.encode("latin-1")[::-1]


def ctrl(code: int, name: str) -> tuple[int, str]:
    return code, name


def text_bytes(items: list) -> bytes:
    """Paragraph text from strings and ``(code, ctrl name)`` tuples; the closing 13 is added."""
    out = b""
    for item in items:
        if isinstance(item, str):
            out += item.encode("utf-16-le")
        else:
            code, name = item
            out += struct.pack("<H", code) + ctrl_id(name) + b"\x00" * 8 + struct.pack("<H", code)
    return out + struct.pack("<H", 13)


def line_seg() -> bytes:
    return struct.pack("<9i", 0, 0, 1000, 1000, 850, 600, 0, 42520, 0x60000)


def paragraph(items: list, *, level: int = 0, shapes=((0, 0),), last: bool = False, extra_mask: int = 0,
              para_shape: int = 0, style: int = 0, controls: list[list[R.Record]] = ()) -> list[R.Record]:
    data = text_bytes(items)
    nchars = len(data) // 2
    mask = extra_mask
    for item in items:
        if not isinstance(item, str):
            mask |= 1 << item[0]
    header = struct.pack("<IIHBBHHHI", nchars | (0x80000000 if last else 0), mask, para_shape, style, 0,
                         len(shapes), 0, 1, 0) + b"\x00\x00"
    recs = [R.Record(R.TAG_PARA_HEADER, level, header)]
    if nchars > 1:
        recs.append(R.Record(R.TAG_PARA_TEXT, level + 1, data))
    recs.append(R.Record(R.TAG_PARA_CHAR_SHAPE, level + 1, b"".join(struct.pack("<II", p, s) for p, s in shapes)))
    recs.append(R.Record(R.TAG_PARA_LINE_SEG, level + 1, line_seg()))
    for control in controls:
        recs.extend(control)
    return recs


def control(name: str, level: int, data: bytes = b"", children: list[R.Record] = ()) -> list[R.Record]:
    return [R.Record(R.TAG_CTRL_HEADER, level, ctrl_id(name) + data), *children]


def field_control(field_name: str, level: int, *, modified: bool = False) -> list[R.Record]:
    command = "Clickhere:set:66:Direction:wstring:6:여기에 입력 HelpState:wstring:0:  "
    data = struct.pack("<IB", 1 | (0x8000 if modified else 0), 9)
    data += struct.pack("<H", len(command)) + command.encode("utf-16-le") + struct.pack("<II", 1234, 0)
    name = field_name.encode("utf-16-le")
    params = struct.pack("<HhH", 0x021B, 1, 0) + struct.pack("<HHH", 0x4000, 1, len(field_name)) + name
    return control("%clk", level, data, [R.Record(R.TAG_CTRL_DATA, level + 1, params)])


def cell(col: int, row: int, lines: list[str], level: int) -> list[R.Record]:
    attrs = struct.pack("<HHHHIIHHHHH", col, row, 1, 1, 7000, 1000, 141, 141, 141, 141, 1)
    recs = [R.Record(R.TAG_LIST_HEADER, level, struct.pack("<hHI", len(lines), 0, 0x20) + attrs)]
    for k, line in enumerate(lines):
        recs += paragraph([line] if line else [], level=level, last=k == len(lines) - 1, extra_mask=0x800)
    return recs


def table(rows: list[list[list[str]]], level: int = 1) -> list[R.Record]:
    n_rows, n_cols = len(rows), len(rows[0])
    table_rec = R.Record(R.TAG_TABLE, level + 1, struct.pack("<IHH", 0x04000006, n_rows, n_cols) + b"\x00" * 16)
    caption = [R.Record(R.TAG_LIST_HEADER, level + 1, struct.pack("<hHI", 1, 0, 0) + b"\x00" * 16),
               *paragraph(["표 1"], level=level + 1, last=True)]
    cells = [rec for r, row in enumerate(rows) for c, lines in enumerate(row) for rec in cell(c, r, lines, level + 1)]
    return control("tbl ", level, b"\x00" * 40, caption + [table_rec] + cells)


def style(name: str, english: str, kind: int, para_shape: int, char_shape: int) -> R.Record:
    data = struct.pack("<H", len(name)) + name.encode("utf-16-le")
    data += struct.pack("<H", len(english)) + english.encode("utf-16-le")
    data += struct.pack("<BBhHH", kind, 0, 1042, para_shape, char_shape) + b"\x00\x00"
    return R.Record(R.TAG_STYLE, 0, data)


def docinfo() -> list[R.Record]:
    """Styles plus placeholder char/para shapes, so that shape ids used in the
    body exist and ID_MAPPINGS adds up (the editor never reads shape contents)."""
    # 10 pt, ratios and relative sizes 100 %, so the editor can lay the text out
    char = bytes(14) + b"\x64" * 7 + bytes(7) + b"\x64" * 7 + bytes(7) + struct.pack("<I", 1000) + bytes(26)
    para = bytes(24) + struct.pack("<i", 160) + bytes(26)
    char_shapes = [R.Record(R.TAG_CHAR_SHAPE, 1, char) for _ in range(8)]
    para_shapes = [R.Record(R.TAG_PARA_SHAPE, 1, para) for _ in range(3)]
    styles = [
        style("바탕글", "Normal", 0, 0, 0),
        style("개요 1", "Outline 1", 0, 2, 0),
        style("쪽 번호", "Page Number", 1, 0, 1),
    ]
    mapping = [0, 0, 0, 0, 0, 0, 0, 0, 0, len(char_shapes), 0, 0, 0, len(para_shapes), len(styles), 0, 0, 0]
    return [
        R.Record(R.TAG_DOCUMENT_PROPERTIES, 0, struct.pack("<7H", 1, 1, 1, 1, 1, 1, 1) + b"\x00" * 12),
        R.Record(R.TAG_ID_MAPPINGS, 0, struct.pack(f"<{len(mapping)}i", *mapping)),
        *char_shapes, *para_shapes, *[R.Record(r.tag, 1, r.data) for r in styles],
    ]


def section() -> list[R.Record]:
    first = paragraph(
        [ctrl(2, "secd"), ctrl(2, "cold"), "안녕하세요 세계"],
        shapes=((0, 0), (22, 1)),
        extra_mask=0x800,
        controls=[control("secd", 1, b"\x00" * 8, [R.Record(R.TAG_PAGE_DEF, 2, b"\x00" * 40)]),
                  control("cold", 1, b"\x00" * 8)],
    )
    name_field = paragraph(
        ["이름: ", ctrl(3, "%clk"), "여기에 입력", ctrl(4, "%clk"), " 님"],
        # "이름: " 0-3, field begin 4-11, guide 12-17 (red shape 7), field end 18-25
        shapes=((0, 0), (12, 7), (18, 0)),
        controls=[field_control("이름", 1)],
    )
    with_table = paragraph([ctrl(11, "tbl ")], controls=[table([[["A1"], ["B1"]], [["A2", "A2 둘째"], [""]]])])
    last = paragraph(["끝 문단"], last=True)
    return first + name_field + with_table + last


def build(*, compressed: bool = True, flags: int = 0, body: list[R.Record] | None = None) -> bytes:
    header = R.FileHeader(version=(5, 0, 5, 0), flags=(R.FLAG_COMPRESSED if compressed else 0) | flags)
    cfb = CompoundFile()
    cfb.write("FileHeader", header.to_bytes())

    def stream(recs: list[R.Record]) -> bytes:
        data = R.serialize_records(recs)
        return R.compress(data) if compressed else data

    cfb.write("DocInfo", stream(docinfo()))
    cfb.write("BodyText/Section0", stream(body if body is not None else section()))
    cfb.write("PrvText", "미리보기".encode("utf-16-le"))
    return cfb.to_bytes()
