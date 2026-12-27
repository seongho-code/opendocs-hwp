"""A tiny HWP 3.0 writer for test fixtures (built from the public spec, not from any 한글 file).

Only what the tests need: page setup, fonts, paragraphs with character shapes, tab, table, picture,
header/footer and footnote, embedded image blocks, optional gzip.
"""

from __future__ import annotations

import gzip
import struct

from opendocs_hwp.hwp3 import charset

SIGNATURE = b"HWP Document File V3.00 \x1a\x01\x02\x03\x04\x05"


def hchars(text: str) -> bytes:
    return b"".join(struct.pack("<H", charset.encode_hchar(c)) for c in text)


def kchar(text: str, size: int) -> bytes:
    return text.encode("johab").ljust(size, b"\x00")


def char_shape(size: int = 250, bold: bool = False, italic: bool = False, underline: bool = False, color: int = 0,
               face: int = 0, ratio: int = 100, spacing: int = 0) -> bytes:
    attrs = (1 if italic else 0) | (2 if bold else 0) | (4 if underline else 0)
    return (struct.pack("<H", size) + bytes([face] * 7) + bytes([ratio] * 7) + struct.pack("<7b", *[spacing] * 7)
            + bytes([0, color, 0, attrs]) + b"\x00" * 4)


def para_shape(left: int = 0, right: int = 0, indent: int = 0, line: int = 160, after: int = 0, align: int = 0,
               before: int = 0, columns: int = 1, border: int = 0) -> bytes:
    raw = struct.pack("<HHhHH", left, right, indent, line, after) + bytes([100, align]) + b"\x00" * 160
    raw += bytes([columns]) + b"\x00" * 7 + bytes([0, border, 0]) + struct.pack("<H", before) + b"\x00\x00"
    assert len(raw) == 187, len(raw)
    return raw


class Para:
    def __init__(self, parts, shape: bytes | None = None, pshape: bytes | None = None, page_break: bool = False,
                 style: int = 0) -> None:
        self.parts = parts  # str | (str, char_shape bytes) | bytes (a raw special-character blob counted in hchar units)
        self.shape = shape or char_shape()
        self.pshape = pshape
        self.page_break = page_break
        self.style = style


def special_blob(code: int, payload_after_ident: bytes = b"") -> bytes:
    """Identification (hchar code, dword 0, hchar code) used by table/picture/header..."""
    return struct.pack("<HIH", code, 0, code)


def tab() -> bytes:
    return struct.pack("<HHHH", 9, 2000, 0, 9)


def encode_paragraphs(paras: list, end: str = "char") -> bytes:
    out = bytearray()
    prev_pshape = None
    for p in paras:
        if isinstance(p, tuple):  # (Para, trailer_bytes): controls whose data follows the paragraph text? (no: inline)
            raise TypeError
        out += _para(p, prev_pshape)
        prev_pshape = p.pshape or prev_pshape or para_shape()
    out += _end(end)
    return bytes(out)


def _end(variant: str) -> bytes:
    head = struct.pack("<BHHBB", 1, 0, 0, 0, 0) + b"\x00\x00\x00\x00" + b"\x00"
    if variant == "char":
        return head + b"\x00" * 31
    if variant == "short":
        return head
    return head + b"\x00" * 31 + b"\x00" * 187


def _para(p: Para, prev) -> bytes:
    # flatten parts into hchar units, tracking where specials (inline blobs) sit
    units = bytearray()
    shapes: list[bytes] = []
    inline_after: list = []
    specials = 1 << 13
    for part in p.parts:
        if isinstance(part, str):
            shp = p.shape
            text = part
        elif isinstance(part, tuple) and isinstance(part[0], str):
            text, shp = part
        else:  # raw special: (blob, n_units, trailing_data)
            blob, trailing = part
            specials |= 1 << struct.unpack_from("<H", blob)[0]
            units += blob
            shapes += [p.shape] * (len(blob) // 2)
            inline_after.append((len(units), trailing))
            continue
        data = hchars(text)
        units += data
        shapes += [shp] * (len(data) // 2)
    units += struct.pack("<H", 13)
    shapes.append(p.shape)
    nchars = len(units) // 2
    reuse = 0 if (p.pshape is not None or prev is None) else 1
    flags = 2 if p.page_break else 0
    distinct = len({s for s in shapes}) > 1
    head = struct.pack("<BHHBB", reuse, nchars, 1, 1 if distinct else 0, flags) + struct.pack("<I", specials) + bytes([p.style])  # [스펙] 4.1
    body = head + p.shape
    if reuse == 0:
        body += p.pshape or para_shape()
    body += b"\x00" * 14  # one line record
    if distinct:
        last = None
        for s in shapes:
            if s == last:
                body += b"\x01"
            else:
                body += b"\x00" + s
                last = s
    # text with inline trailing data
    pos = 0
    chunks = bytearray()
    data = bytes(units)
    for upto, trailing in inline_after:
        chunks += data[pos:upto]
        chunks += trailing
        pos = upto
    chunks += data[pos:]
    return body + bytes(chunks)


def reserved(code: int, data: bytes):
    """A special character with dword n, hchar, n bytes: field code, bookmark, cross reference, reserved codes."""
    return struct.pack("<HIH", code, len(data), code), data


def fixed(code: int, data: bytes):
    """code, data, code: the special characters of a fixed size."""
    return struct.pack("<H", code) + data + struct.pack("<H", code), b""


def hidden_comment(paras: list, end: str = "char"):
    return special_blob(15), b"\x00" * 8 + encode_paragraphs(paras, end)


def table(cells: list, kind: int = 0, end: str = "char", caption: list | None = None, caption_pos: int = 0,
          looks: dict | None = None):
    """cells: [(x, y, w, h, [Para...])] in hunit. Returns the (blob, trailing) part for a Para."""
    info = bytearray(84)
    struct.pack_into("<HH", info, 42, max(c[0] + c[2] for c in cells), max(c[1] + c[3] for c in cells))
    struct.pack_into("<HH", info, 78, kind, len(cells))
    struct.pack_into("<H", info, 70, caption_pos)
    struct.pack_into("<H", info, 50, 1 if caption else 0)  # caption size "length"
    trailing = bytearray(info)
    for k, (x, y, w, h, _) in enumerate(cells):
        c = bytearray(27)
        c[0], c[1] = k & 0xFF, k >> 8 & 0xFF  # the line, column numbers (not used by the converter)
        struct.pack_into("<6H", c, 4, x, y, w, h, 0, 0)
        c[19] = 1
        c[20:24] = bytes([1, 1, 1, 1])
        for offset, value in (looks or {}).get(k, {}).items():  # cell number -> {byte offset: value}
            c[offset] = value
        trailing += c
    for *_, paras in cells:
        trailing += encode_paragraphs(paras, end)
    trailing += encode_paragraphs(caption or [], end)
    return special_blob(10), bytes(trailing)


def picture(name: str, width: int, height: int, kind: int = 2, end: str = "char", caption: list | None = None,
            caption_pos: int = 0):
    info = bytearray(348)
    struct.pack_into("<HH", info, 42, width, height)
    info[74] = kind
    info[83:83 + 256] = kind_name(name)
    struct.pack_into("<H", info, 70, caption_pos)
    return special_blob(11), bytes(info) + encode_paragraphs(caption or [], end)


def kind_name(name: str) -> bytes:
    return name.encode("ascii").ljust(256, b"\x00")


def header_footer(paras: list, footer: bool = False, which: int = 0, end: str = "char"):
    info = bytearray(10)
    info[8], info[9] = int(footer), which
    return special_blob(16), bytes(info) + encode_paragraphs(paras, end)


def footnote(paras: list, end: str = "char", endnote: bool = False):
    info = bytearray(14)
    struct.pack_into("<HH", info, 8, 0, int(endnote))
    return special_blob(17), bytes(info) + encode_paragraphs(paras, end)


def build(paras: list, *, compress: bool = False, fonts=("바탕", "굴림"), page=None, summary=None, end: str = "char",
          images: dict | None = None, styles: int = 1, hwp3_encrypted: bool = False,
          all_languages: bool = False) -> bytes:
    page = page or {"length": 21024, "width": 14880, "top": 2400, "bottom": 1800, "left": 3000, "right": 3000,
                    "header": 1800, "footer": 1800}
    info = bytearray(128)
    struct.pack_into("<HH", info, 0, 0, 0)
    info[4], info[5] = 3, 0
    struct.pack_into("<9H", info, 6, page["length"], page["width"], page["top"], page["bottom"], page["left"],
                     page["right"], page["header"], page["footer"], 0)
    info[124] = 1 if compress else 0
    info[125] = 1
    struct.pack_into("<H", info, 96, 1 if hwp3_encrypted else 0)
    summ = bytearray(1008)
    for key, off in (("title", 0), ("subject", 112), ("author", 224), ("date", 336)):
        text = (summary or {}).get(key, "")
        data = hchars(text)
        summ[off:off + len(data)] = data
    body = bytearray()
    for lang in range(7):
        names = list(fonts) if lang == 0 or all_languages else []  # LibreOffice wants fonts in all seven
        body += struct.pack("<H", len(names)) + b"".join(kchar(n, 40) for n in names)
    body += struct.pack("<H", styles)
    for k in range(styles):
        body += kchar("바탕글" if k == 0 else f"스타일{k}", 20) + char_shape() + para_shape()
    body += encode_paragraphs(paras, end)
    for name, (fmt, data) in (images or {}).items():
        body += struct.pack("<II", 1, 32 + len(data)) + name.encode().ljust(16, b"\x00") + fmt.encode().ljust(16, b"\x00") + data
    body += b"\x00" * 8
    payload = gzip.compress(bytes(body)) if compress else bytes(body)
    trailer = struct.pack("<II", 0x80000000, 0)
    return SIGNATURE + bytes(info) + bytes(summ) + payload + trailer
