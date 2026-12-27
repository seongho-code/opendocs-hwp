"""Read and edit existing HWP 5.0 documents.

    doc = HwpFile.open("양식.hwp")
    print(doc.text)
    doc.replace_text("{{이름}}", "홍길동")
    doc.save("결과.hwp")

The file is rewritten as a new compound file (see :mod:`.cfb`); every stream
we do not change is copied as is, and in the streams we do change (DocInfo,
BodyText/SectionN) every record we do not touch is written back unchanged.

Paragraph structure (spec §4.3, confirmed on 한글-saved files):

* ``PARA_HEADER`` at level *n*, followed by its records at level *n+1*:
  ``PARA_TEXT`` (absent when the paragraph has no text), ``PARA_CHAR_SHAPE``,
  ``PARA_LINE_SEG``, ``PARA_RANGE_TAG`` and one ``CTRL_HEADER`` per extended
  control in the text.
* Paragraph lists inside a control (table cells, notes, headers...) are a
  ``LIST_HEADER`` followed by ``PARA_HEADER`` records at the **same** level.
* ``nchars`` counts WCHARs including the closing 13; bit 31 marks the last
  paragraph of its list. Extended and inline controls take 8 WCHARs.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from collections.abc import Iterator, MutableMapping
from os import PathLike
from pathlib import Path
from typing import BinaryIO

from . import records as R
from . import track as TRACK
from .cfb import CompoundFile
from .distribution import DistributionInfo, decrypt_stream

#: Control characters that occupy a single WCHAR (table 6); all other codes
#: below 32 are inline/extended controls of 8 WCHARs.
CHAR_CONTROLS = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}
EXTENDED_CONTROLS = {1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23}
_TEXT_OF_CONTROL = {9: "\t", 10: "\n", 24: "-", 30: " ", 31: " "}
_OBJECT = "￼"
PARA_END = 13

#: How edited paragraphs treat their cached line layout (PARA_LINE_SEG).
#: "reset": keep one line segment with the first line's metrics and text
#: position 0, so 한글 lays the paragraph out again (see docs).
LINE_SEG_POLICY = "reset"


class _Tok:
    """One unit of paragraph text: a WCHAR or a whole 8-WCHAR control."""

    __slots__ = ("code", "ch", "raw")

    def __init__(self, code: int | None, ch: str, raw: bytes) -> None:
        self.code, self.ch, self.raw = code, ch, raw

    @property
    def width(self) -> int:
        return len(self.raw) // 2


def decode_text(data: bytes) -> list[_Tok]:
    words = struct.unpack(f"<{len(data) // 2}H", data[: len(data) // 2 * 2])
    toks: list[_Tok] = []
    k = 0
    while k < len(words):
        c = words[k]
        if c < 32:
            width = 1 if c in CHAR_CONTROLS else 8
            raw = data[2 * k : 2 * (k + width)]
            toks.append(_Tok(c, _TEXT_OF_CONTROL.get(c, "" if c == PARA_END else _OBJECT), raw))
            k += width
        else:
            toks.append(_Tok(None, chr(c), data[2 * k : 2 * k + 2]))
            k += 1
    return toks


def scan_text(data: bytes) -> tuple[int | None, int]:
    """(code of the last token or None for a plain WCHAR, number of extended controls) or (-1, 0) for no text:
    what decode_text would say, without making a token for every character."""
    n = len(data) // 2
    if not n:
        return -1, 0
    words = struct.unpack(f"<{n}H", data[: n * 2])
    last = None
    extended = 0
    k = 0
    for at in [i for i, c in enumerate(words) if c < 32]:
        if at < k:
            continue  # inside the 8 WCHARs of a control
        c = words[at]
        width = 1 if c in CHAR_CONTROLS else 8
        if c in EXTENDED_CONTROLS:
            extended += 1
        k = at + width
        last = (c, k)
    return (last[0] if last and last[1] >= n else None), extended


def _is_text(t: _Tok) -> bool:
    return t.code is None or t.code in _TEXT_OF_CONTROL


def _tab_raw(toks: list[_Tok]) -> bytes | None:
    return next((t.raw for t in toks if t.code == 9), None)


def _code_mask(toks: list[_Tok]) -> int:
    mask = 0
    for t in toks:
        if t.code is not None and t.code != PARA_END:
            mask |= 1 << t.code
    return mask


def encode_tokens(toks: list[_Tok]) -> bytes:
    return b"".join(t.raw for t in toks)


def _units(text: str) -> list[str]:
    """UTF-16 code units of ``text`` as one-character strings (surrogates split)."""
    data = text.encode("utf-16-le")
    return [chr(w) for w in struct.unpack(f"<{len(data) // 2}H", data)]


def _join_units(units: str) -> str:
    return units.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


def _new_tokens(text: str, tab_raw: bytes | None) -> list[_Tok]:
    toks = []
    for u in _units(text.replace("\r\n", "\n").replace("\r", "\n")):
        c = ord(u)
        if u == "\t":
            raw = tab_raw or struct.pack("<8H", 9, 0, 0, 0, 0, 0, 0, 9)
            toks.append(_Tok(9, "\t", raw))
        elif u == "\n":
            toks.append(_Tok(10, "\n", struct.pack("<H", 10)))
        elif c < 32:
            continue  # other control characters cannot be typed as text
        else:
            toks.append(_Tok(None, u, struct.pack("<H", c)))
    return toks


# ---------------------------------------------------------------------------
# Paragraphs
# ---------------------------------------------------------------------------


class HwpParagraph:
    """A paragraph of a section (body, table cell, note, header...)."""

    def __init__(self, section: "HwpSection", header: R.Record, hint: int = -1) -> None:
        self.section = section
        self.header = header
        self._hint = hint  # where the header was last found in section.records (checked before searching)

    def __repr__(self) -> str:
        return f"<HwpParagraph {self.text[:30]!r}>"

    # -- record access --

    def _index(self) -> int:
        records = self.section.records
        h = self._hint
        if 0 <= h < len(records) and records[h] is self.header:
            return h
        for i, r in enumerate(records):
            if r is self.header:
                self._hint = i
                return i
        raise ValueError("paragraph is no longer in its section")

    def _own(self, tag: int) -> R.Record | None:
        """The paragraph's own record with ``tag`` (level + 1, before any control)."""
        records = self.section.records
        i = self._index() + 1
        level = self.header.level
        while i < len(records) and records[i].level > level:
            r = records[i]
            if r.level == level + 1 and r.tag == tag:
                return r
            i += 1
        return None

    def _fields(self) -> list[int]:
        return list(struct.unpack_from("<IIHBBHHHI", self.header.data))

    @property
    def nchars(self) -> int:
        return self._fields()[0] & 0x7FFFFFFF

    @property
    def para_shape_id(self) -> int:
        return self._fields()[2]

    @property
    def style_id(self) -> int:
        return self._fields()[3]

    def _tokens(self) -> list[_Tok]:
        text = self._own(R.TAG_PARA_TEXT)
        if text is None:
            return [_Tok(PARA_END, "", struct.pack("<H", PARA_END))]
        return decode_text(text.data)

    def char_shapes(self) -> list[tuple[int, int]]:
        rec = self._own(R.TAG_PARA_CHAR_SHAPE)
        if rec is None:
            return []
        return [struct.unpack_from("<II", rec.data, k) for k in range(0, len(rec.data) - 7, 8)]

    # -- reading --

    def _kept(self, include_deleted: bool) -> list[_Tok]:
        """The text tokens of the paragraph, without those inside a tracked deletion (marks: hwp5/track.py)."""
        toks = self._tokens()
        deleted = [False] * len(toks)
        depth = 0
        for k, t in enumerate(toks):
            mark = TRACK.decode_mark(t.raw) if t.code in (TRACK.CODE_BEGIN, TRACK.CODE_END) else None
            if mark is not None and mark["name"].startswith("delete"):
                if mark["name"].endswith("Begin"):
                    depth += 1
                else:
                    if depth == 0:
                        for j in range(k):
                            deleted[j] = True
                    depth = max(depth - 1, 0)
            deleted[k] = deleted[k] or depth > 0
        return [t for t, gone in zip(toks, deleted) if include_deleted or not gone]

    @property
    def text(self) -> str:
        """The text with every tracked change accepted (text inside a tracked deletion is left out)."""
        return _join_units("".join(t.ch for t in self._kept(False) if t.ch != _OBJECT))

    @property
    def text_with_deleted(self) -> str:
        """The text including what tracked changes mark as deleted."""
        return _join_units("".join(t.ch for t in self._kept(True) if t.ch != _OBJECT))

    @property
    def controls(self) -> list[str]:
        """Ids of the extended controls in this paragraph ("secd", "tbl ", "%clk"...)."""
        records = self.section.records
        i, level, out = self._index() + 1, self.header.level, []
        while i < len(records) and records[i].level > level:
            r = records[i]
            if r.level == level + 1 and r.tag == R.TAG_CTRL_HEADER:
                out.append(r.data[:4][::-1].decode("latin-1"))
            i += 1
        return out

    # -- editing --

    def replace(self, old: str, new: str, count: int | None = None) -> int:
        """Replace ``old`` by ``new``; matches never span a control. Returns the count."""
        if not old:
            raise ValueError("old must not be empty")
        toks = self._tokens()
        # One character per token, so string offsets are token indices.
        full = "".join(t.ch if _is_text(t) else "\x00" for t in toks)
        target = "".join(_units(old))
        matches = []
        pos = full.find(target)
        while pos >= 0 and (count is None or len(matches) < count):
            matches.append(pos)
            pos = full.find(target, pos + len(target))
        if not matches:
            return 0
        replacement = _new_tokens(new, _tab_raw(toks))
        self._apply(toks, [(m, m + len(target), replacement) for m in matches])
        return len(matches)

    @text.setter
    def text(self, value: str) -> None:
        """Replace all text, keeping controls (section settings, tables...) in place.

        The new text goes where the first piece of text was; text after a
        control is removed.
        """
        toks = self._tokens()
        replacement = _new_tokens(str(value), _tab_raw(toks))
        edits: list[tuple[int, int, list[_Tok]]] = []
        start = None
        for i in range(len(toks) + 1):
            is_text = i < len(toks) and _is_text(toks[i])
            if is_text and start is None:
                start = i
            elif not is_text and start is not None:
                edits.append((start, i, [] if edits else replacement))
                start = None
        if not edits:
            # No text yet: insert before the paragraph end, after leading controls.
            end = len(toks) - 1 if toks and toks[-1].code == PARA_END else len(toks)
            edits = [(end, end, replacement)]
        self._apply(toks, edits)

    def _apply(self, toks: list[_Tok], edits: list[tuple[int, int, list[_Tok]]], inherit: bool = False) -> None:
        """Apply token-range edits (non-overlapping, any order) and fix dependent records.

        New text takes the character shape in effect at the start of the
        replaced range, or, with ``inherit``, the one just before it (used
        for 누름틀 guide text, which has its own red shape).
        """
        shapes = self.char_shapes()
        ranges = self._range_tags()
        offsets = []
        acc = 0
        for t in toks:
            offsets.append(acc)
            acc += t.width
        offsets.append(acc)
        for a, b, repl in sorted(edits, key=lambda e: e[0], reverse=True):
            start = offsets[a]
            old_w = offsets[b] - offsets[a]
            new_w = sum(t.width for t in repl)
            delta = new_w - old_w

            def move(p: int) -> int:
                if p < start or (p == start and not inherit):
                    return p
                if p >= start + old_w:
                    return p + delta
                return start + new_w

            shapes = [(move(p), i) for p, i in shapes]
            ranges = [(move(s), move(e), tag) for s, e, tag in ranges]
            toks[a:b] = repl  # right to left, so earlier offsets stay valid
        self._write(toks, shapes, ranges)

    def _range_tags(self) -> list[tuple[int, int, int]]:
        rec = self._own(R.TAG_PARA_RANGE_TAG)
        if rec is None:
            return []
        return [struct.unpack_from("<III", rec.data, k) for k in range(0, len(rec.data) - 11, 12)]

    def _write(self, toks: list[_Tok], shapes: list[tuple[int, int]], ranges: list[tuple[int, int, int]]) -> None:
        old_codes = _code_mask(self._tokens())
        records = self.section.records
        index = self._index()
        level = self.header.level
        if not toks or toks[-1].code != PARA_END:
            toks = [*toks, _Tok(PARA_END, "", struct.pack("<H", PARA_END))]
        nchars = sum(t.width for t in toks)

        # PARA_TEXT: present only when there is more than the paragraph end.
        text_rec = self._own(R.TAG_PARA_TEXT)
        if nchars > 1:
            data = encode_tokens(toks)
            if text_rec is None:
                records.insert(index + 1, R.Record(R.TAG_PARA_TEXT, level + 1, data))
            else:
                text_rec.data = data
        elif text_rec is not None:
            _remove(records, text_rec)

        # Character shapes: sorted, unique positions, first at 0, inside the text.
        by_pos: dict[int, int] = {}
        for p, shape in sorted(shapes, key=lambda s: s[0]):
            by_pos[min(p, nchars - 1) if p else 0] = shape
        if 0 not in by_pos:
            by_pos[0] = shapes[0][1] if shapes else 0
        shapes = []
        for pos, shape in sorted(by_pos.items()):
            if not shapes or shapes[-1][1] != shape:  # drop runs that repeat the previous shape
                shapes.append((pos, shape))
        shape_rec = self._own(R.TAG_PARA_CHAR_SHAPE)
        shape_data = b"".join(struct.pack("<II", p, i) for p, i in shapes)
        if shape_rec is not None:
            shape_rec.data = shape_data

        range_rec = self._own(R.TAG_PARA_RANGE_TAG)
        ranges = [(s, e, t) for s, e, t in ranges if s < e or (s == e and s < nchars)]
        if range_rec is not None:
            if ranges:
                range_rec.data = b"".join(struct.pack("<III", *r) for r in ranges)
            else:
                _remove(records, range_rec)

        lines = self._reset_line_segs()

        # controlMask: 한글 sets one bit per control code in the text, plus
        # bits it does not explain (0x800 is common in cells and after
        # tables), so only the bits of codes the edit added or removed change.
        fields = self._fields()
        fields[0] = (fields[0] & 0x80000000) | nchars
        fields[1] = (fields[1] & ~old_codes) | _code_mask(toks)
        fields[5] = len(shapes)
        fields[6] = len(ranges)
        fields[7] = lines
        self.header.data = struct.pack("<IIHBBHHHI", *fields) + self.header.data[22:]
        self.section._changed()

    def _reset_line_segs(self) -> int:
        rec = self._own(R.TAG_PARA_LINE_SEG)
        if rec is None or len(rec.data) < 36:
            return 0
        if LINE_SEG_POLICY == "keep":
            return len(rec.data) // 36
        if LINE_SEG_POLICY == "drop":
            _remove(self.section.records, rec)
            return 0
        # "reset": one segment, from text position 0, with the first line's
        # metrics; 한글 recomputes the line breaks when it lays the page out.
        first = list(struct.unpack_from("<9i", rec.data, 0))
        first[0] = 0
        rec.data = struct.pack("<9i", *first)
        return 1


    # -- paragraph lists --

    @property
    def is_last(self) -> bool:
        """True for the last paragraph of its list (section, cell, note...)."""
        return bool(self._fields()[0] & 0x80000000)

    def _set_last(self, last: bool) -> None:
        (nchars,) = struct.unpack_from("<I", self.header.data, 0)
        nchars = (nchars | 0x80000000) if last else (nchars & 0x7FFFFFFF)
        self.header.data = struct.pack("<I", nchars) + self.header.data[4:]

    def _end(self) -> int:
        """Index just after the paragraph's last record."""
        records = self.section.records
        i = self._index() + 1
        while i < len(records) and records[i].level > self.header.level:
            i += 1
        return i

    def _list(self) -> tuple[R.Record | None, list["HwpParagraph"]]:
        """The LIST_HEADER (None at section level) and the paragraphs of this paragraph's list."""
        level = self.header.level
        if level == 0:
            return None, self.section.paragraphs
        records = self.section.records
        i = self._index() - 1
        while i >= 0 and not (records[i].level == level and records[i].tag != R.TAG_PARA_HEADER):
            if records[i].level < level:
                raise ValueError("paragraph is not in a paragraph list")
            i -= 1
        if i < 0 or records[i].tag != R.TAG_LIST_HEADER:
            raise ValueError("paragraph is not in a paragraph list")
        return records[i], _list_paragraphs(self.section, i)

    def _text_shape(self) -> int:
        """Character shape of the last text character, or of the style when there is no text.

        An empty paragraph's shape is invisible (often left over from a
        guide text or a deleted heading), so it is not passed on.
        """
        shapes = self.char_shapes()
        pos, last = 0, None
        for t in self._tokens():
            if t.code is None:
                last = pos
            pos += t.width
        if last is None or not shapes:
            try:
                return self.section.file.style(self.style_id).char_shape
            except KeyError:
                return shapes[-1][1] if shapes else 0
        return [shape for start, shape in shapes if start <= last][-1]

    def insert_after(self, text: str = "", style: "str | int | None" = None) -> "HwpParagraph":
        """Add a paragraph after this one.

        Without ``style`` it copies this paragraph's shape, style and the
        character shape of its last text, so text added to a template looks
        like its neighbours; with ``style`` (name or id) it uses that style.
        """
        records = self.section.records
        level = self.header.level
        list_header, _ = self._list()
        fields = self._fields()
        if style is None:
            para_shape, style_id, char_shape = fields[2], fields[3], self._text_shape()
        else:
            st = self.section.file.style(style)
            if st.kind != 0:
                raise ValueError(f"style {st.name!r} is a character style")
            para_shape, style_id, char_shape = st.para_shape, st.id, st.char_shape
        line = self._own(R.TAG_PARA_LINE_SEG)
        new_fields = [(fields[0] & 0x80000000) | 1, 0, para_shape, style_id, 0, 1, 0, 1 if line else 0, 0]
        header = R.Record(R.TAG_PARA_HEADER, level, struct.pack("<IIHBBHHHI", *new_fields) + self.header.data[22:])
        new = [header, R.Record(R.TAG_PARA_CHAR_SHAPE, level + 1, struct.pack("<II", 0, char_shape))]
        if line is not None and len(line.data) >= 36:
            seg = list(struct.unpack_from("<9i", line.data, 0))
            seg[0] = 0
            new.append(R.Record(R.TAG_PARA_LINE_SEG, level + 1, struct.pack("<9i", *seg)))
        end = self._end()
        records[end:end] = new
        self._set_last(False)
        if list_header is not None:
            _set_list_count(list_header, _list_count(list_header) + 1)
        paragraph = HwpParagraph(self.section, header)
        if text:
            paragraph.text = text
        self.section._changed()
        return paragraph

    def delete(self) -> None:
        """Remove this paragraph and everything in it (tables, pictures...)."""
        if "secd" in self.controls:
            raise ValueError("the first paragraph of a section holds its page settings and cannot be deleted")
        list_header, siblings = self._list()
        if len(siblings) == 1:
            raise ValueError("a paragraph list keeps at least one paragraph; set its text to '' instead")
        position = next(k for k, p in enumerate(siblings) if p.header is self.header)
        was_last = self.is_last
        records = self.section.records
        del records[self._index() : self._end()]
        if was_last:
            siblings[position - 1]._set_last(True)
        if list_header is not None:
            _set_list_count(list_header, _list_count(list_header) - 1)
        self.section._changed()

    # -- controls --

    def _controls(self) -> list[tuple[int, R.Record]]:
        """(token index, CTRL_HEADER) for each extended control in the text."""
        records = self.section.records
        i, level, headers = self._index() + 1, self.header.level, []
        while i < len(records) and records[i].level > level:
            if records[i].level == level + 1 and records[i].tag == R.TAG_CTRL_HEADER:
                headers.append(records[i])
            i += 1
        positions = [k for k, t in enumerate(self._tokens()) if t.code in EXTENDED_CONTROLS]
        return list(zip(positions, headers))


def _remove(records: list[R.Record], record: R.Record) -> None:
    """Remove ``record`` itself; ``list.remove`` would take the first *equal*
    record, and identical line segments or texts are common."""
    del records[next(i for i, r in enumerate(records) if r is record)]


def _list_count(list_header: R.Record) -> int:
    return struct.unpack_from("<H", list_header.data, 0)[0]


def _set_list_count(list_header: R.Record, count: int) -> None:
    # The count is an INT16 (spec table 65); 한글 pads it to 4 bytes.
    list_header.data = struct.pack("<H", count) + list_header.data[2:]


def _list_paragraphs(section: "HwpSection", header_index: int) -> list[HwpParagraph]:
    """Paragraphs of the list whose LIST_HEADER is at ``header_index``."""
    records = section.records
    level = records[header_index].level
    out = []
    i = header_index + 1
    while i < len(records):
        r = records[i]
        if r.level < level or (r.level == level and r.tag != R.TAG_PARA_HEADER):
            break
        if r.level == level:
            paragraph = HwpParagraph(section, r, i)
            out.append(paragraph)
            if paragraph.is_last:
                break
        i += 1
    return out


# ---------------------------------------------------------------------------
# Sections and tables
# ---------------------------------------------------------------------------


class HwpTable:
    """A table control: cells are the paragraph lists after its TABLE record."""

    def __init__(self, section: "HwpSection", ctrl: R.Record) -> None:
        self.section = section
        self.ctrl = ctrl

    def _span(self) -> tuple[int, int]:
        records = self.section.records
        start = next(i for i, r in enumerate(records) if r is self.ctrl)
        end = start + 1
        while end < len(records) and records[end].level > self.ctrl.level:
            end += 1
        return start, end

    @property
    def rows(self) -> int:
        table = self._table_record()
        return struct.unpack_from("<H", table.data, 4)[0]

    @property
    def cols(self) -> int:
        table = self._table_record()
        return struct.unpack_from("<H", table.data, 6)[0]

    def _table_record(self) -> R.Record:
        start, end = self._span()
        for r in self.section.records[start + 1 : end]:
            if r.tag == R.TAG_TABLE and r.level == self.ctrl.level + 1:
                return r
        raise ValueError("table control without a TABLE record")

    def cells(self) -> list["HwpCell"]:
        """Cells in record order. A caption is a LIST_HEADER *before* TABLE."""
        start, end = self._span()
        records = self.section.records
        out = []
        seen_table = False
        for i in range(start + 1, end):
            r = records[i]
            if r.level != self.ctrl.level + 1:
                continue
            if r.tag == R.TAG_TABLE:
                seen_table = True
            elif r.tag == R.TAG_LIST_HEADER and seen_table:
                out.append(HwpCell(self, r))
        return out

    def cell(self, row: int, col: int) -> "HwpCell":
        for c in self.cells():
            if c.row <= row < c.row + c.row_span and c.col <= col < c.col + c.col_span:
                return c
        raise IndexError(f"no cell at ({row}, {col})")

    def to_list(self) -> list[list[str]]:
        return [[self.cell(r, c).text for c in range(self.cols)] for r in range(self.rows)]


class HwpCell:
    def __init__(self, table: HwpTable, list_header: R.Record) -> None:
        self.table = table
        self.list_header = list_header

    def _cell_fields(self) -> tuple[int, int, int, int]:
        # LIST_HEADER: count(INT16) + property(UINT32) [+ 2 bytes in files from
        # 한글; spec says 6 bytes] then the cell attributes (table 80).
        data = self.list_header.data
        offset = 8  # observed in 한글 files (hwprec reports the same)
        col, row, col_span, row_span = struct.unpack_from("<HHHH", data, offset)
        return col, row, col_span, row_span

    @property
    def col(self) -> int:
        return self._cell_fields()[0]

    @property
    def row(self) -> int:
        return self._cell_fields()[1]

    @property
    def col_span(self) -> int:
        return self._cell_fields()[2]

    @property
    def row_span(self) -> int:
        return self._cell_fields()[3]

    @property
    def paragraphs(self) -> list[HwpParagraph]:
        records = self.table.section.records
        index = next(i for i, r in enumerate(records) if r is self.list_header)
        return _list_paragraphs(self.table.section, index)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)

    @text.setter
    def text(self, value: str) -> None:
        """Set the cell text, one paragraph per line (extra paragraphs are removed)."""
        lines = str(value).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        paragraphs = self.paragraphs
        for extra in reversed(paragraphs[len(lines):]):
            extra.delete()
        paragraphs = paragraphs[: len(lines)]
        for paragraph, line in zip(paragraphs, lines):
            paragraph.text = line
        last = paragraphs[-1]
        for line in lines[len(paragraphs):]:
            last = last.insert_after(line)


class HwpSection:
    def __init__(self, file: "HwpFile", stream: str) -> None:
        self.file = file
        self.stream = stream

    def __repr__(self) -> str:
        return f"<HwpSection {self.stream}>"

    @property
    def records(self) -> list[R.Record]:
        return self.file.records(self.stream)

    def _changed(self) -> None:
        self.file._dirty.add(self.stream)
        self.file._text_changed = True

    @property
    def paragraphs(self) -> list[HwpParagraph]:
        """Top-level paragraphs (level 0)."""
        return [HwpParagraph(self, r, i) for i, r in enumerate(self.records) if r.tag == R.TAG_PARA_HEADER and r.level == 0]

    def iter_paragraphs(self) -> Iterator[HwpParagraph]:
        """All paragraphs in record order, including those in tables, notes and headers."""
        for i, r in enumerate(list(self.records)):
            if r.tag == R.TAG_PARA_HEADER:
                yield HwpParagraph(self, r, i)

    @property
    def tables(self) -> list[HwpTable]:
        return [HwpTable(self, r) for r in self.records
                if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b" lbt"]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.iter_paragraphs())

    def add_paragraph(
        self, text: str = "", *, style: str | int | None = None, after: HwpParagraph | None = None
    ) -> HwpParagraph:
        """Add a body paragraph (after ``after``, or at the end of the section)."""
        return (after or self.paragraphs[-1]).insert_after(text, style)


# ---------------------------------------------------------------------------
# 누름틀 (click-here fields)
# ---------------------------------------------------------------------------

FIELD_BEGIN, FIELD_END = 3, 4
#: Field attribute bit 15: the content was changed (the guide text is gone).
FIELD_MODIFIED = 1 << 15


def _field_name(ctrl_data: bytes) -> str | None:
    """Field name from the CTRL_DATA parameter set (item 0x4000, a BSTR)."""
    if len(ctrl_data) < 6:
        return None
    _, count, _ = struct.unpack_from("<HhH", ctrl_data, 0)
    pos = 6
    for _ in range(max(count, 0)):
        if pos + 6 > len(ctrl_data):
            return None
        item_id, kind = struct.unpack_from("<HH", ctrl_data, pos)
        if kind != 1:  # only BSTR items are understood
            return None
        (length,) = struct.unpack_from("<H", ctrl_data, pos + 4)
        value = ctrl_data[pos + 6 : pos + 6 + 2 * length].decode("utf-16-le", "replace")
        if item_id == 0x4000:
            return value
        pos += 6 + 2 * length
    return None


class _Field:
    def __init__(self, paragraph: HwpParagraph, ctrl: R.Record, name: str) -> None:
        self.paragraph, self.ctrl, self.name = paragraph, ctrl, name

    def _span(self) -> tuple[list[_Tok], int, int | None]:
        """Tokens of the begin paragraph, the begin index and the end index (None if in a later paragraph)."""
        toks = self.paragraph._tokens()
        begin = next(k for k, c in self.paragraph._controls() if c is self.ctrl)
        depth = 0
        for k in range(begin + 1, len(toks)):
            if toks[k].code == FIELD_BEGIN:
                depth += 1
            elif toks[k].code == FIELD_END:
                if depth == 0:
                    return toks, begin, k
                depth -= 1
        return toks, begin, None

    @property
    def value(self) -> str:
        toks, begin, end = self._span()
        if end is not None:
            return _join_units("".join(t.ch for t in toks[begin + 1 : end] if t.ch != _OBJECT))
        parts = [_join_units("".join(t.ch for t in toks[begin + 1 :] if t.ch != _OBJECT))]
        _, siblings = self.paragraph._list()
        after = False
        for p in siblings:
            if p.header is self.paragraph.header:
                after = True
                continue
            if not after:
                continue
            more = p._tokens()
            stop = next((k for k, t in enumerate(more) if t.code == FIELD_END), None)
            parts.append(_join_units("".join(t.ch for t in more[:stop] if t.ch != _OBJECT)))
            if stop is not None:
                break
        return "\n".join(parts)

    @property
    def attributes(self) -> int:
        return struct.unpack_from("<I", self.ctrl.data, 4)[0]

    @value.setter
    def value(self, text: str) -> None:
        toks, begin, end = self._span()
        if end is None:
            raise ValueError(f"field {self.name!r} spans several paragraphs; replace its text instead")
        modified = bool(self.attributes & FIELD_MODIFIED)
        replacement = _new_tokens(str(text), _tab_raw(toks))
        # While the guide text is shown it has its own (red) shape; the value
        # takes the shape in effect before the field, as 한글 does.
        self.paragraph._apply(toks, [(begin + 1, end, replacement)], inherit=not modified)
        attrs = self.attributes | FIELD_MODIFIED
        self.ctrl.data = self.ctrl.data[:4] + struct.pack("<I", attrs) + self.ctrl.data[8:]


class HwpFields(MutableMapping):
    """누름틀 fields by name: ``doc.fields["이름"] = "홍길동"`` fills every field with that name."""

    def __init__(self, doc: "HwpFile") -> None:
        self.doc = doc

    def _all(self) -> list[_Field]:
        out = []
        for paragraph in self.doc.iter_paragraphs():
            for _, ctrl in paragraph._controls():
                if ctrl.data[:4] != b"klc%":
                    continue
                name = _field_name(_ctrl_data(paragraph.section.records, ctrl) or b"")
                if name is not None:
                    out.append(_Field(paragraph, ctrl, name))
        return out

    def _named(self, name: str) -> list[_Field]:
        found = [f for f in self._all() if f.name == name]
        if not found:
            raise KeyError(name)
        return found

    def __getitem__(self, name: str) -> str:
        return self._named(name)[0].value

    def __setitem__(self, name: str, value: str) -> None:
        for field in self._named(name):
            field.value = value

    def __delitem__(self, name: str) -> None:
        raise TypeError("fields cannot be removed; set them to '' instead")

    def __iter__(self) -> Iterator[str]:
        seen: dict[str, None] = {}
        for f in self._all():
            seen.setdefault(f.name)
        return iter(seen)

    def __len__(self) -> int:
        return len({f.name for f in self._all()})


def _ctrl_data(records: list[R.Record], ctrl: R.Record) -> bytes | None:
    index = next(i for i, r in enumerate(records) if r is ctrl)
    i = index + 1
    while i < len(records) and records[i].level > ctrl.level:
        if records[i].level == ctrl.level + 1 and records[i].tag == R.TAG_CTRL_DATA:
            return records[i].data
        i += 1
    return None


@dataclass
class HwpStyle:
    """A STYLE record of DocInfo (spec table 47)."""

    id: int
    name: str
    english_name: str
    kind: int  # 0 paragraph style, 1 character style
    next_style: int
    lang: int
    para_shape: int
    char_shape: int

    @classmethod
    def parse(cls, index: int, data: bytes) -> "HwpStyle":
        (n,) = struct.unpack_from("<H", data, 0)
        name = data[2 : 2 + 2 * n].decode("utf-16-le", "replace")
        pos = 2 + 2 * n
        (m,) = struct.unpack_from("<H", data, pos)
        english = data[pos + 2 : pos + 2 + 2 * m].decode("utf-16-le", "replace")
        pos += 2 + 2 * m
        kind, next_style, lang, para_shape, char_shape = struct.unpack_from("<BBhHH", data, pos)
        return cls(index, name, english, kind & 0x7, next_style, lang, para_shape, char_shape)


# ---------------------------------------------------------------------------
# File
# ---------------------------------------------------------------------------


class HwpFile:
    """An existing HWP 5.0 document opened for reading and editing."""

    def __init__(self, cfb: CompoundFile) -> None:
        self.cfb = cfb
        self.header = R.FileHeader.parse(cfb.read("FileHeader"))
        protected = R.FLAG_ENCRYPTED | R.FLAG_DRM | R.FLAG_CERT_ENCRYPTED | R.FLAG_CERT_DRM
        if self.header.flags & protected:
            raise R.HwpError("password-protected and DRM documents are not supported")
        #: Set for 배포용 문서: copy/print restriction info (see :mod:`.distribution`). The ViewText sections are
        #: decrypted into BodyText in memory, so everything else reads the document like any other.
        self.distribution: DistributionInfo | None = None
        self._allow_restricted_save = False
        if self.header.flags & R.FLAG_DISTRIBUTION:
            self._unlock_distribution()
        self._records: dict[str, list[R.Record]] = {}
        self._dirty: set[str] = set()
        self._text_changed = False

    def _unlock_distribution(self) -> None:
        info = None
        for name in [n for n in self.cfb.streams() if n.startswith("ViewText/Section")]:
            info, plain = decrypt_stream(self.cfb.read(name))
            self.cfb.write("BodyText/" + name.split("/", 1)[1], plain)
        if info is None:
            raise R.HwpError("distribution document without ViewText sections")
        for name in [n for n in self.cfb.streams() if n.startswith("ViewText/")]:
            self.cfb.delete(name)
        if "ViewText" in self.cfb:
            self.cfb.delete("ViewText")
        for name in [n for n in self.cfb.streams() if n.startswith("Scripts/")]:
            try:  # 한글 encrypts the script streams like the body [관찰: distribution.hwp]; ours leave them plain
                self.cfb.write(name, decrypt_stream(self.cfb.read(name))[1])
            except (R.HwpError, ValueError, IndexError, struct.error):
                pass
        self.distribution = info
        # The in-memory file now looks like an ordinary one; the header must agree with it.
        self.header.flags &= ~R.FLAG_DISTRIBUTION
        self.cfb.write("FileHeader", self.header.to_bytes())

    def check_convertible(self) -> None:
        """Raise :class:`HwpError` for a 배포용 문서 whose copy/print restrictions are set: it can be read and shown,
        but not turned into another (unrestricted) document."""
        if self.distribution is not None and self.distribution.restricted:
            raise R.HwpError(
                "this 배포용 문서 has copy/print restrictions (distribution document); it can be read but not "
                "converted or saved as another document"
            )

    def allow_restricted_save(self) -> None:
        """Allow :meth:`save` of a 배포용 문서 without restriction bits, as an ordinary document.

        A 배포용 문서 whose copy/print restrictions are set is refused: its author asked for it not to be copied."""
        self.check_convertible()
        self._allow_restricted_save = True

    @classmethod
    def open(cls, source: str | PathLike | bytes | BinaryIO) -> "HwpFile":
        if isinstance(source, (bytes, bytearray)):
            data = bytes(source)
        elif hasattr(source, "read"):
            data = source.read()  # type: ignore[union-attr]
        else:
            data = Path(source).read_bytes()
        return cls(CompoundFile.open(data))

    # -- streams --

    def records(self, stream: str) -> list[R.Record]:
        if stream not in self._records:
            raw = self.cfb.read(stream)
            data = R.decompress(raw) if self.header.compressed else raw
            self._records[stream] = R.parse_records(data)
        return self._records[stream]

    def mark_dirty(self, stream: str) -> None:
        self._dirty.add(stream)

    @property
    def docinfo(self) -> list[R.Record]:
        return self.records("DocInfo")

    @property
    def sections(self) -> list[HwpSection]:
        names = [s for s in self.cfb.streams() if s.startswith("BodyText/Section")]
        names.sort(key=lambda s: int(s.rsplit("Section", 1)[1] or 0))
        return [HwpSection(self, s) for s in names]

    # -- reading --

    @property
    def paragraphs(self) -> list[HwpParagraph]:
        return [p for s in self.sections for p in s.paragraphs]

    def iter_paragraphs(self) -> Iterator[HwpParagraph]:
        for s in self.sections:
            yield from s.iter_paragraphs()

    @property
    def tables(self) -> list[HwpTable]:
        return [t for s in self.sections for t in s.tables]

    @property
    def text(self) -> str:
        return "\n".join(s.text for s in self.sections)

    def to_hwpx(self) -> bytes:
        """This document as HWPX bytes (see :mod:`.to_hwpx`); raises :class:`HwpError` for unsupported content."""
        from .to_hwpx import convert

        return convert(self)

    @property
    def fields(self) -> HwpFields:
        return HwpFields(self)

    # -- editing --

    def replace_text(self, old: str, new: str) -> int:
        """Replace text in every paragraph (body, cells, notes...). Returns the count."""
        return sum(p.replace(old, new) for p in list(self.iter_paragraphs()) if old in p.text)

    def add_paragraph(self, text: str = "", *, style: str | int | None = None) -> HwpParagraph:
        """Add a paragraph at the end of the last section."""
        return self.sections[-1].add_paragraph(text, style=style)

    # -- DocInfo --

    @property
    def styles(self) -> list["HwpStyle"]:
        out = []
        for r in self.docinfo:
            if r.tag == R.TAG_STYLE:
                out.append(HwpStyle.parse(len(out), r.data))
        return out

    def style(self, key: str | int) -> "HwpStyle":
        for st in self.styles:
            if key in (st.id, st.name, st.english_name):
                return st
        raise KeyError(f"no style {key!r}")

    # -- saving --

    def to_bytes(self) -> bytes:
        if self.distribution is not None:
            self.check_convertible()
            if not self._allow_restricted_save:
                raise R.HwpError(
                    "this is a 배포용 문서 (distribution document); saving it writes an ordinary document. "
                    "Call allow_restricted_save() to write one (only when no restriction bit is set)"
                )
        for stream in sorted(self._dirty):
            data = R.serialize_records(self._records[stream])
            self.cfb.write(stream, R.compress(data) if self.header.compressed else data)
        self._dirty.clear()
        if self._text_changed and "PrvText" in self.cfb:
            self.cfb.write("PrvText", _preview_text(self))
        return self.cfb.to_bytes()

    def to_distribution_bytes(self, *, password: str | None = None, no_print: bool = False,
                              no_copy: bool = False) -> bytes:
        """The document as a 배포용 문서 (see :mod:`.distribution`). A document that is itself a restricted
        배포용 문서 is refused."""
        from .distribution import make_distribution

        if self.distribution is not None:
            self.check_convertible()
            self._allow_restricted_save = True
        return make_distribution(self.to_bytes(), password=password, no_print=no_print, no_copy=no_copy)

    def save_distribution(self, path: str | PathLike, *, password: str | None = None, no_print: bool = False,
                          no_copy: bool = False) -> None:
        """Write the document to a new file as a 배포용 문서. ``password`` is needed later to lift the distribution
        ([추정] stored as a SHA-1 hex digest); ``no_print`` / ``no_copy`` set the restriction bits ([추정] mapping)."""
        Path(path).write_bytes(self.to_distribution_bytes(password=password, no_print=no_print, no_copy=no_copy))

    def save(self, target: str | PathLike | BinaryIO) -> None:
        data = self.to_bytes()
        if hasattr(target, "write"):
            target.write(data)  # type: ignore[union-attr]
        else:
            Path(target).write_bytes(data)


def _preview_text(doc: HwpFile, limit: int = 1024) -> bytes:
    """PrvText: the beginning of the text, UTF-16LE (as 한글 writes it)."""
    lines = []
    size = 0
    for p in doc.iter_paragraphs():
        line = p.text.replace("\n", " ")
        lines.append(line)
        size += len(line) + 2
        if size > limit:  # only the beginning is kept: no need to read the whole document
            break
    text = "\r\n".join(lines)[:limit]
    return text.encode("utf-16-le")
