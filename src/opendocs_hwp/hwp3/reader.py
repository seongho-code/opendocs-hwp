"""HWP 3.0 binary reader (spec: "한글 문서 파일 형식 3.0", sections 3-10).

``read(data)`` returns a :class:`Hwp3Document`: page setup, summary, fonts,
and the paragraph list with its controls (tables, pictures, headers, notes).
Everything is read in one forward pass over the (decompressed) stream, as
the spec says. Facts are marked [스펙] (stated in the spec), [관찰]
(inferred from how other readers treat files) or [추정] (a guess).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

from . import charset

SIGNATURE = b"HWP Document File V3.00 \x1a\x01\x02\x03\x04\x05"  # [스펙] 3.1, 30 bytes
FRONT = 30 + 128 + 1008


class Hwp3Error(ValueError):
    pass


# -- data classes ---------------------------------------------------------------------------------------------------


@dataclass
class CharShape:  # [스펙] table 16, 31 bytes
    size: int = 250  # hunit (1/1800 inch)
    faces: tuple = (0,) * 7
    ratios: tuple = (100,) * 7
    spacings: tuple = (0,) * 7
    shade_color: int = 0
    color: int = 0
    shade_ratio: int = 0
    attrs: int = 0

    @classmethod
    def parse(cls, d: bytes) -> "CharShape":
        (size,) = struct.unpack_from("<H", d, 0)
        return cls(size, tuple(d[2:9]), tuple(d[9:16]), struct.unpack_from("<7b", d, 16), d[23], d[24], d[25], d[26])

    @property
    def italic(self) -> bool:
        return bool(self.attrs & 1)

    @property
    def bold(self) -> bool:
        return bool(self.attrs & 2)

    @property
    def underline(self) -> bool:
        return bool(self.attrs & 4)

    @property
    def superscript(self) -> bool:
        return bool(self.attrs & 0x20)

    @property
    def subscript(self) -> bool:
        return bool(self.attrs & 0x40)


@dataclass
class ParaShape:  # [스펙] table 13, 187 bytes
    left: int = 0
    right: int = 0
    indent: int = 0
    line_spacing: int = 160  # percent unless the MSB is set (absolute hunit)
    space_after: int = 0
    word_spacing: int = 100
    align: int = 0
    tabs: list = field(default_factory=list)
    shade: int = 0
    border: int = 0
    space_before: int = 0
    columns: int = 1

    @classmethod
    def parse(cls, d: bytes) -> "ParaShape":
        left, right, indent, line, after = struct.unpack_from("<HHhHH", d, 0)
        tabs = []
        for k in range(40):
            kind, leader, pos = struct.unpack_from("<BBH", d, 12 + 4 * k)
            if kind == 0 and pos == 0 and leader == 0 and k:
                continue
            tabs.append((kind, leader, pos))
        (before,) = struct.unpack_from("<H", d, 183)
        return cls(left, right, indent, line, after, d[10], d[11], tabs, d[180], d[181], before, d[172])


@dataclass
class Style:
    name: str
    char: CharShape
    para: ParaShape


@dataclass
class Text:
    """A run of text with one character shape."""

    text: str
    shape: CharShape


@dataclass
class Tab:
    shape: CharShape


@dataclass
class Para:
    shape: ParaShape
    style: int = 0
    flags: int = 0  # bit 0 column break, bit 1 page break
    items: list = field(default_factory=list)  # Text | Tab | Control objects

    @property
    def page_break(self) -> bool:
        return bool(self.flags & 2)


@dataclass
class Cell:
    row_col: tuple
    x: int
    y: int
    w: int
    h: int
    height: int
    fill: int
    borders: tuple
    shade: int
    paragraphs: list = field(default_factory=list)
    center: bool = False  # text in the middle of the cell's height
    diagonal: int = 0  # 1 \, 2 /, 3 both


@dataclass
class Table:
    kind: int  # 0 table, 1 text box, 2 equation, 3 button
    width: int
    height: int
    cells: list
    caption: list = field(default_factory=list)
    caption_pos: int = 0  # menu order 0-7


@dataclass
class Picture:
    kind: int  # 0 external file, 1 OLE, 2 embedded image, 3 drawing object
    name: str
    width: int
    height: int
    caption: list = field(default_factory=list)
    data: bytes = b""
    fmt: str = ""
    caption_pos: int = 0


@dataclass
class HeaderFooter:
    footer: bool
    which: int  # 0 both, 1 even, 2 odd
    paragraphs: list


@dataclass
class Note:
    endnote: bool
    paragraphs: list


@dataclass
class Hidden:
    """숨은 설명."""

    paragraphs: list


@dataclass
class Simple:
    """A one-word control: ``kind`` is "pagenum", "date", "datecode" ..."""

    kind: str
    value: object = None
    shape: CharShape = field(default_factory=CharShape)


@dataclass
class Hwp3Document:
    version: str = "3.00"
    page: dict = field(default_factory=dict)
    summary: dict = field(default_factory=dict)
    fonts: list = field(default_factory=list)  # per language: list of names
    styles: list = field(default_factory=list)
    paragraphs: list = field(default_factory=list)
    images: dict = field(default_factory=dict)  # block name (upper case) -> (format, bytes)
    image_order: list = field(default_factory=list)
    compressed: bool = False
    encrypted: bool = False
    warnings: list = field(default_factory=list)


# -- low-level reader -----------------------------------------------------------------------------------------------


class _Buf:
    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.d = data
        self.p = pos

    def need(self, n: int) -> None:
        if n < 0 or self.p + n > len(self.d):
            raise Hwp3Error(f"truncated data at {self.p} (need {n} bytes)")

    def take(self, n: int) -> bytes:
        self.need(n)
        out = self.d[self.p : self.p + n]
        self.p += n
        return out

    def skip(self, n: int) -> None:
        self.need(n)
        self.p += n

    def u8(self) -> int:
        return self.take(1)[0]

    def u16(self) -> int:
        return struct.unpack("<H", self.take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    @property
    def left(self) -> int:
        return len(self.d) - self.p


def is_hwp3(data: bytes) -> bool:
    return data[:24] == SIGNATURE[:24]  # "HWP Document File V3.00 "


MAX_BODY = 512 * 1024 * 1024  # bytes a compressed body may inflate to
MAX_DEPTH = 32  # lists inside lists (table in a cell in a table ...); hostile nesting must not overflow the stack

# Special characters whose content is not carried over. [스펙] table 31 names them.
_LOST = {
    5: "필드(누름틀·계산식·문서 정보)는 안의 글자만 옮겼습니다",
    6: "책갈피는 옮기지 않았습니다",
    19: "새 번호로 시작 지정은 옮기지 않았습니다",
    21: "홀수 쪽 시작·감추기 지정은 옮기지 않았습니다",
    22: "메일 머지 표시는 옮기지 않았습니다",
    23: "글자 겹침은 겹치지 않고 나란히 옮겼습니다",
    25: "차례 표시는 옮기지 않았습니다",
    26: "찾아보기 표시는 옮기지 않았습니다",
    28: "개요 번호·글머리표는 옮기지 않았습니다",
    29: "상호 참조는 연결 없이 글자만 옮겼습니다",
}
_LOST_BLOCKS = {2: "OLE 개체는 옮기지 않았습니다", 3: "하이퍼텍스트(연결)는 옮기지 않았습니다",
                6: "배경 그림은 옮기지 않았습니다"}


def _decompress(blob: bytes) -> bytes:
    """[스펙] 1: the part after the front matter is one gzip stream."""
    for wbits in (31, -15, 15):
        try:
            d = zlib.decompressobj(wbits)
            out = d.decompress(blob, MAX_BODY)
            if d.unconsumed_tail or (len(out) >= MAX_BODY and not d.eof):
                raise Hwp3Error(f"the document body inflates to more than {MAX_BODY >> 20} MB; refused (decompression bomb)")
            return out + d.flush()
        except zlib.error:
            continue
    raise Hwp3Error("cannot decompress the document body (gzip)")


class _Reader:
    # The end-of-list paragraph (nchars == 0) is 43 bytes, header and character shape ("char") [관찰: a 한글 97
    # file in LibreOffice's tests, and its reader]. The spec's "43 or 230" left room for the other two, which stay
    # as fallbacks.
    END_VARIANTS = ("char", "short", "full")

    def __init__(self, doc: Hwp3Document, buf: _Buf, end_variant: str) -> None:
        self.doc = doc
        self.b = buf
        self.end_variant = end_variant
        self.depth = 0

    # -- paragraphs --

    def para_list(self) -> list[Para]:
        if self.depth >= MAX_DEPTH:
            raise Hwp3Error("paragraph lists are nested too deeply")
        self.depth += 1
        paras: list[Para] = []
        prev: ParaShape | None = None
        while True:
            para = self.paragraph(prev)
            if para is None:
                self.depth -= 1
                return paras
            prev = para.shape
            paras.append(para)

    def paragraph(self, prev: ParaShape | None) -> Para | None:
        b = self.b
        reuse = b.u8()
        nchars = b.u16()
        nlines = b.u16()
        has_shapes = b.u8()
        flags = b.u8()
        b.skip(4)  # special-character flags
        style = b.u8()
        if nchars == 0:
            if self.end_variant == "char":
                b.skip(31)
            elif self.end_variant == "full":
                b.skip(31 + (187 if reuse == 0 else 0))
            return None
        base = CharShape.parse(b.take(31))
        if reuse == 0:
            shape = ParaShape.parse(b.take(187))
        else:
            shape = prev or ParaShape()
        b.skip(14 * nlines)
        shapes: list[CharShape] = []
        if has_shapes:
            cur = base
            for _ in range(nchars):
                flag = b.u8()
                if flag != 1:
                    cur = CharShape.parse(b.take(31))
                shapes.append(cur)
        else:
            shapes = [base] * nchars
        para = Para(shape, style, flags)
        self.content(para, nchars, shapes)
        return para

    def content(self, para: Para, nchars: int, shapes: list[CharShape]) -> None:
        b = self.b
        text: list[str] = []
        text_shape: CharShape | None = None

        def flush() -> None:
            if text:
                para.items.append(Text("".join(text), text_shape or CharShape()))
                text.clear()

        i = 0
        while i < nchars:
            w = b.u16()
            shape = shapes[i] if i < len(shapes) else (shapes[-1] if shapes else CharShape())
            i += 1
            if w >= 32:
                if text_shape != shape and text:
                    flush()
                text_shape = shape
                text.append(charset.hchar(w))
                continue
            if w == 13:
                break
            if text_shape != shape:
                flush()
                text_shape = shape
            extra = self.special(w, para, shape, flush, text)
            i += extra
        flush()

    def special(self, code: int, para: Para, shape: CharShape, flush, text: list[str]) -> int:
        """Read a special character after its code word; returns the number of further hchars consumed."""
        b = self.b
        if code in (9,):  # [스펙] 10.5 tab: width, leader, closing code
            b.skip(6)
            flush()
            para.items.append(Tab(shape))
            return 3
        if code in (10, 11, 14, 15, 16, 17):  # [스펙] 10.6-10.11: 8-byte identification, then the object
            b.skip(6)
            flush()
            self.block(code, para, shape)
            return 3
        if code in _LOST:
            self.doc.warnings.append(_LOST[code])
        fixed = {7: 82, 8: 94, 18: 6, 19: 6, 20: 6, 21: 6, 22: 22, 23: 8, 24: 4, 25: 4, 26: 244, 28: 62, 30: 2, 31: 2}
        if code == 6:  # [스펙] table 36: dword 34, code, 34 bytes
            b.skip(40)
            return 3
        if code in fixed:
            raw = b.take(fixed[code])
            n = fixed[code] // 2
            if code == 24:
                text.append("-")
            elif code in (30, 31):
                text.append(" ")
            elif code == 23:  # [스펙] table 58: up to 3 characters on top of each other
                text.extend(charset.hchar(c) for c in struct.unpack_from("<3H", raw, 0) if c >= 32)
            elif code == 20:
                flush()
                para.items.append(Simple("pagenum", struct.unpack_from("<HH", raw, 0)))
            elif code == 8:
                flush()
                para.items.append(Simple("datecode", (charset.hchars(struct.unpack_from("<40H", raw, 0)),
                                                       struct.unpack_from("<4H", raw, 80), struct.unpack_from("<2H", raw, 88))))
            elif code == 18:
                flush()
                para.items.append(Simple("autonum", struct.unpack_from("<HH", raw, 0), shape))
            return n
        # [스펙] table 32: field code (5), cross reference (29) and the reserved codes carry dword n, hchar, n
        # bytes. Only the 4 words of that header count towards the paragraph's length [관찰: LibreOffice].
        if code not in _LOST:
            self.doc.warnings.append("알 수 없는 특수 문자는 건너뛰었습니다")
        n = b.u32()
        b.skip(2)
        data = b.take(n)
        if code == 29 and n >= 46 and data[0] == 1:  # [스펙] table 63: a use of the reference shows this text
            size = min(struct.unpack_from("<H", data, 40)[0], n - 46) // 2
            text.append(charset.hchars(struct.unpack_from(f"<{size}H", data, 46)))
        return 3

    # -- controls with data --

    def block(self, code: int, para: Para, shape: CharShape) -> None:
        b = self.b
        if code == 10:
            para.items.append(self.table())
        elif code == 11:
            para.items.append(self.picture())
        elif code == 14:
            b.skip(84)  # [스펙] 10.8 line: not converted
            self.doc.warnings.append("선(그리기 선)은 변환하지 않았습니다")
        elif code == 15:
            b.skip(8)  # [스펙] 10.9: 8 reserved bytes, then the comment's paragraphs
            para.items.append(Hidden(self.para_list()))
        elif code == 16:
            info = b.take(10)
            para.items.append(HeaderFooter(info[8] == 1, info[9], self.para_list()))
        elif code == 17:
            info = b.take(14)
            (kind,) = struct.unpack_from("<H", info, 10)
            para.items.append(Note(kind == 1, self.para_list()))

    def table(self) -> Table:
        b = self.b
        info = b.take(84)  # [스펙] table 40
        kind, ncells = struct.unpack_from("<HH", info, 78)[0], struct.unpack_from("<H", info, 80)[0]
        width, height = struct.unpack_from("<HH", info, 42)
        cells = []
        for _ in range(ncells):
            c = b.take(27)  # [스펙] table 42
            x, y, w, h, _text_height, cell_height = struct.unpack_from("<6H", c, 4)
            cells.append(Cell((c[0], c[1]), x, y, w, h, cell_height, struct.unpack_from("<H", c, 2)[0],
                              tuple(c[20:24]), c[24], center=c[19] != 0, diagonal=c[25] & 3))
        for cell in cells:
            cell.paragraphs = self.para_list()
        caption = self.para_list()
        (caption_pos,) = struct.unpack_from("<H", info, 70)
        return Table(kind, width, height, cells, caption, caption_pos)

    def picture(self) -> Picture:
        b = self.b
        info = b.take(348)  # [스펙] table 44
        (extra,) = struct.unpack_from("<I", info, 0)
        width, height = struct.unpack_from("<HH", info, 42)
        kind = info[74]
        name = charset.kchars(info[83:339])
        b.skip(extra)  # additional info: hypertext or, for drawing objects, the object list
        pic = Picture(kind, name, width, height, caption_pos=struct.unpack_from("<H", info, 70)[0])
        pic.caption = self.para_list()
        return pic


def _read_front(data: bytes, doc: Hwp3Document) -> int:
    """Document info, summary, info blocks. Returns the offset of the compressed part."""
    if len(data) < FRONT:
        raise Hwp3Error("file too short")
    info = data[30:158]
    (cursor_line, cursor_col) = struct.unpack_from("<HH", info, 0)
    paper, orient = info[4], info[5]
    length, width, top, bottom, left, right, header, footer, gutter = struct.unpack_from("<9H", info, 6)
    doc.page = {"paper": paper, "landscape": orient == 1, "length": length, "width": width, "top": top,
                "bottom": bottom, "left": left, "right": right, "header": header, "footer": footer,
                "gutter": gutter}
    doc.encrypted = struct.unpack_from("<H", info, 96)[0] != 0  # [스펙] table 3: 암호 여부
    doc.compressed = info[124] != 0
    (info_len,) = struct.unpack_from("<H", info, 126)
    s = data[158:FRONT]
    names = ["title", "subject", "author", "date", "keywords", "etc"]
    pos = 0
    for key, count in zip(names, (1, 1, 1, 1, 2, 3)):  # [스펙] table 5
        parts = []
        for _ in range(count):
            parts.append(charset.hchars(struct.unpack_from("<56H", s, pos)))
            pos += 112
        doc.summary[key] = "\n".join(p for p in parts if p)
    return FRONT + info_len


def _read_fonts(b: _Buf, doc: Hwp3Document) -> None:
    for _ in range(7):  # [스펙] 3.5: 한글, 영문, 한자, 일어, 기타, 기호, 사용자
        n = b.u16()
        doc.fonts.append([charset.kchars(b.take(40)) for _ in range(n)])


def _read_styles(b: _Buf, doc: Hwp3Document) -> None:
    n = b.u16()  # [스펙] 3.6, 238 bytes each
    for _ in range(n):
        raw = b.take(238)
        doc.styles.append(Style(charset.kchars(raw[:20]), CharShape.parse(raw[20:51]), ParaShape.parse(raw[51:238])))


def _read_extra(b: _Buf, doc: Hwp3Document) -> bool:
    """[스펙] 3.8/8: (id, length, data) until 8 zero bytes."""
    while b.left >= 8:
        ident, length = struct.unpack_from("<II", b.d, b.p)
        b.skip(8)
        if ident == 0 and length == 0:
            return True
        body = b.take(min(length, b.left))
        if ident in _LOST_BLOCKS:
            doc.warnings.append(_LOST_BLOCKS[ident])
        if ident == 1 and len(body) >= 32:  # embedded image: name[16], format[16], data
            name = body[:16].split(b"\x00")[0].decode("latin-1")
            fmt = body[16:32].split(b"\x00")[0].decode("latin-1")
            doc.images[name.upper()] = (fmt, body[32:])
            doc.image_order.append(name.upper())
    return False


def read(data: bytes) -> Hwp3Document:
    if not is_hwp3(data):
        raise Hwp3Error("not an HWP 3.0 file (signature)")
    doc = Hwp3Document()
    body_at = _read_front(data, doc)
    if doc.encrypted:
        raise Hwp3Error("password-protected HWP 3.0 files are not supported")
    rest = data[body_at:]
    if doc.compressed:
        rest = _decompress(rest)
    last: Exception | None = None
    for variant in _Reader.END_VARIANTS:
        attempt = Hwp3Document(version=doc.version, page=doc.page, summary=doc.summary, compressed=doc.compressed)
        b = _Buf(rest)
        try:
            _read_fonts(b, attempt)
            _read_styles(b, attempt)
            reader = _Reader(attempt, b, variant)
            attempt.paragraphs = reader.para_list()
            if not _read_extra(b, attempt):
                raise Hwp3Error("additional information blocks do not end with the 8 zero bytes")
        except (Hwp3Error, struct.error, IndexError) as exc:
            last = exc
            continue
        return attempt  # whatever follows is block #2 (preview image/text), not needed
    raise Hwp3Error(f"cannot read the HWP 3.0 body: {last}")
