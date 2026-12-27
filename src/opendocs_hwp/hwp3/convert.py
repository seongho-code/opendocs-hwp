"""HWP 3.0 -> HWPX, through the library's :class:`HwpxDocument` (HWP 5.0 then follows from the writer).

``convert(data)`` returns HWPX bytes; ``convert_ex`` also returns warnings about what was approximated or left
out (see docs/hwp3-notes.md for the limitations).
"""

from __future__ import annotations

from os import PathLike
from pathlib import Path

from ..hwpx.document import HwpxDocument
from ..hwpx.header import BorderFill, BorderLine, Header, SlashLine, WinBrush
from ..hwpx.picture import image_info
from ..hwpx.section import AutoNumber, PageSetup
from . import reader as R
from .reader import SIGNATURE, Hwp3Error

__all__ = ["SIGNATURE", "convert", "convert_ex", "is_hwp3", "to_document"]

is_hwp3 = R.is_hwp3

#: [스펙] table 16: 0-7 in menu order
COLORS = ["#000000", "#0000FF", "#00FF00", "#00FFFF", "#FF0000", "#FF00FF", "#FFFF00", "#FFFFFF"]
#: [추정] align codes follow the DOS menu order: 양쪽, 왼쪽, 오른쪽, 가운데, 배분, 나눔
ALIGNS = ["justify", "left", "right", "center", "distribute", "justify", "justify", "justify"]
UNIT = 4  # 1/1800 inch -> HWPUNIT (1/7200 inch)
#: [추정] mapping of the 쪽번호달기 position codes 0-8; only used to choose bottom/top
_FORMATS = {0: "DIGIT", 1: "ROMAN_CAPITAL", 2: "ROMAN_SMALL"}
#: [스펙] table 53, the kinds of a number code; 1 and 2 (the note's own number) are written by the library
_NUMBERS = {0: "PAGE", 3: "PICTURE", 4: "TABLE", 5: "EQUATION"}
#: The grid of a table comes from its cells' edges, so a few hostile cells could claim millions of positions, each
#: written as a cell. A table may have MAX_GRID positions and MAX_COLS columns (한글's limit [추정]); positions
#: beyond four per cell also come out of one SPARE_GRID for the whole document. Other tables become lines.
MAX_GRID, MAX_COLS, SPARE_GRID = 20000, 256, 20000
#: [스펙] table 42, cell line types: none, solid, thick, dotted, double (widths are our choice)
_LINES = [("NONE", "0.1 mm"), ("SOLID", "0.12 mm"), ("SOLID", "0.4 mm"), ("DOT", "0.12 mm"), ("DOUBLE_SLIM", "0.5 mm")]
#: the style names a new document has anyway: losing one of these names is no loss
_BUILTIN_STYLES = {s.name for s in Header.default().styles}


def _hu(v: int) -> int:
    return int(v) * UNIT


class _Converter:
    def __init__(self, src: R.Hwp3Document) -> None:
        self.src = src
        self.doc = HwpxDocument()
        self.warnings: list[str] = list(src.warnings)
        self.embedded = 0
        self.page_number: tuple | None = None
        self.furniture: set = set()  # (footer, which) already defined
        self.spare = SPARE_GRID

    # -- page / summary --

    def page(self) -> PageSetup:
        p = self.src.page
        if not p or not p.get("width") or not p.get("length"):
            return PageSetup()
        w, h = _hu(p["width"]), _hu(p["length"])
        landscape = bool(p["landscape"])
        if landscape and w > h:  # PageSetup keeps the portrait size and swaps it by the flag
            w, h = h, w
        return PageSetup(width=w, height=h, landscape=landscape, margin_left=_hu(p["left"]), margin_right=_hu(p["right"]),
                         margin_top=_hu(p["top"]), margin_bottom=_hu(p["bottom"]), margin_header=_hu(p["header"]),
                         margin_footer=_hu(p["footer"]), margin_gutter=_hu(p["gutter"]))

    def build(self) -> HwpxDocument:
        doc = self.doc
        doc.sections[0].page = self.page()
        meta = doc.metadata
        meta.title = self.src.summary.get("title", "")
        meta.subject = self.src.summary.get("subject", "")
        meta.creator = self.src.summary.get("author", "")
        meta.keywords = self.src.summary.get("keywords", "").replace("\n", ", ")
        meta.description = self.src.summary.get("etc", "")
        self.paragraphs(doc, self.src.paragraphs)
        if self.page_number is not None:
            doc.set_page_number("bottom_center", format=_FORMATS.get(self.page_number[1] % 3, "DIGIT"))
            self.warnings.append("쪽 번호 위치는 해석하지 않고 아래쪽 가운데로 두었습니다")
        return doc

    # -- paragraphs --

    def font(self, shape: R.CharShape) -> str | None:
        names = self.src.fonts[0] if self.src.fonts else []
        idx = shape.faces[0]
        return names[idx] if idx < len(names) and names[idx] else None

    def char_format(self, shape: R.CharShape) -> dict:
        fmt: dict = {"size": max(1.0, round(shape.size / 25, 1))}
        if shape.bold:
            fmt["bold"] = True
        if shape.italic:
            fmt["italic"] = True
        if shape.underline:
            fmt["underline"] = True
        if shape.superscript:
            fmt["superscript"] = True
        if shape.subscript:
            fmt["subscript"] = True
        if shape.color:
            fmt["color"] = COLORS[shape.color & 7]
        face = self.font(shape)
        if face:
            fmt["font"] = face
        if shape.ratios[0] and shape.ratios[0] != 100 and 50 <= shape.ratios[0] <= 200:
            fmt["width_ratio"] = shape.ratios[0]
        if shape.spacings[0]:
            fmt["char_spacing"] = shape.spacings[0]
        return fmt

    def para_format(self, shape: R.ParaShape) -> dict:
        fmt: dict = {"align": ALIGNS[shape.align & 7]}
        if not shape.line_spacing & 0x8000 and 50 <= shape.line_spacing <= 500:
            fmt["line_spacing"] = shape.line_spacing
        if shape.left:
            fmt["margin_left"] = _hu(shape.left & 0x7FFF)
        if shape.right:
            fmt["margin_right"] = _hu(shape.right & 0x7FFF)
        if shape.indent:
            fmt["indent"] = _hu(shape.indent)
        if shape.space_before:
            fmt["space_before"] = _hu(shape.space_before)
        if shape.space_after:
            fmt["space_after"] = _hu(shape.space_after)
        return fmt

    def paragraphs(self, container, paras: list[R.Para]) -> None:
        for para in paras:
            self.paragraph(container, para)

    def paragraph(self, container, para: R.Para) -> None:
        """One HWP 3.0 paragraph becomes one or more HWPX paragraphs (a table or picture splits it)."""
        self.check_shape(para)
        name = self.src.styles[para.style].name if para.style < len(self.src.styles) else ""
        if name and name not in _BUILTIN_STYLES:
            self.warnings.append("사용자가 만든 스타일의 이름은 옮기지 않았습니다(모양은 그대로입니다)")
        fmt = self.para_format(para.shape)
        current = None  # the HWPX paragraph being filled
        started = False

        def start():
            nonlocal current, started
            if current is None:
                current = container.add_paragraph("", page_break=para.page_break and not started, **fmt)
                started = True
            return current

        for item in para.items:
            if isinstance(item, R.Text):
                start().add_run(item.text, **self.char_format(item.shape))
            elif isinstance(item, R.Tab):
                start().add_run("\t", **self.char_format(item.shape))
            elif isinstance(item, (R.Table, R.Picture)):
                before = len(container._paragraphs)
                self.object(container, item, fmt)
                if para.page_break and not started and len(container._paragraphs) > before:
                    container._paragraphs[before].page_break = True
                current, started = None, True
            elif isinstance(item, R.HeaderFooter):
                if container is self.doc:
                    self.header_footer(item)
                else:
                    self.warnings.append("표·머리말·각주 안에서 정의한 머리말/꼬리말은 그 자리에 글로 옮겼습니다")
                    self.paragraphs(container, item.paragraphs)
                    current, started = None, True
            elif isinstance(item, R.Note):
                note = start().add_endnote() if item.endnote else start().add_footnote()
                self.paragraphs(note, item.paragraphs)
            elif isinstance(item, R.Hidden):
                self.paragraphs(start().add_hidden_comment(), item.paragraphs)
            elif isinstance(item, R.Simple):
                if item.kind == "pagenum":
                    self.page_number = item.value
                elif item.kind == "datecode":
                    start().add_run(self.date_text(item.value))
                elif item.kind == "autonum":
                    self.auto_number(start, item)
        if current is None and not started:
            start()  # an empty paragraph keeps its place

    def check_shape(self, para: R.Para) -> None:
        """Say which parts of the paragraph's and characters' looks are not carried over."""
        shape = para.shape
        if shape.columns > 1:
            self.warnings.append("다단(여러 단)은 한 단으로 옮겼습니다")
        if shape.shade or shape.border:
            self.warnings.append("문단 테두리·음영은 옮기지 않았습니다")
        if any(kind or leader or pos % 1000 for kind, leader, pos in shape.tabs):  # not the default stops
            self.warnings.append("탭 설정은 옮기지 않았습니다")
        if any(it.shape.shade_ratio or it.shape.attrs & 0x18 for it in para.items if isinstance(it, R.Text)):
            self.warnings.append("글자 음영·외곽선·그림자는 옮기지 않았습니다")

    def auto_number(self, start, item: R.Simple) -> None:
        kind, number = item.value
        if kind in _NUMBERS:
            run = start()._run_for(self.char_format(item.shape))
            run.content.append(AutoNumber(_NUMBERS[kind], number))
        elif kind not in (1, 2):
            self.warnings.append("알 수 없는 번호 코드는 옮기지 않았습니다")

    def date_text(self, value) -> str:
        fmt, date, time = value
        year, month, weekday, day = date
        hour, minute = time
        out = []
        it = iter(fmt)
        names = "일월화수목금토"
        for ch in it:
            if ch == "\\":
                out.append(next(it, ""))
            elif ch == "1":
                out.append(f"{year:04d}")
            elif ch == "!":
                out.append(f"{year % 100:02d}")
            elif ch == "2":
                out.append(str(month))
            elif ch == "3":
                out.append(str(day))
            elif ch == "4":
                out.append(str((hour % 12) or 12))
            elif ch == "$":
                out.append(str(hour))
            elif ch in "5%":
                out.append(f"{minute:02d}")
            elif ch == "6":
                out.append(names[weekday % 7])
            elif ch == "7":
                out.append("오전" if hour < 12 else "오후")
            else:
                out.append(ch)
        return "".join(out)

    # -- controls --

    def header_footer(self, item: R.HeaderFooter) -> None:
        which = item.which if item.which < 3 else 0
        if (item.footer, which) in self.furniture:
            self.warnings.append("머리말/꼬리말이 여러 번 정의되어 마지막 것만 남겼습니다")
        self.furniture.add((item.footer, which))
        add = self.doc.add_footer if item.footer else self.doc.add_header
        self.paragraphs(add("", page_type=("both", "even", "odd")[which]), item.paragraphs)

    def object(self, container, item, fmt: dict) -> None:
        if isinstance(item, R.Table):
            self.table(container, item, fmt)
        else:
            self.picture(container, item, fmt)

    def has_caption(self, item) -> bool:
        return any(p.items for p in item.caption)

    def caption_side(self, item) -> str:
        return "top" if item.caption_pos % 2 else "bottom"  # [관찰: LibreOffice] odd positions are above

    def around(self, container, item, place) -> None:
        """For what cannot carry a caption: its paragraphs go before or after, as ``caption_pos`` says."""
        above = self.has_caption(item) and self.caption_side(item) == "top"
        if above:
            self.paragraphs(container, item.caption)
        place()
        if self.has_caption(item) and not above:
            self.paragraphs(container, item.caption)

    def table(self, container, t: R.Table, fmt: dict) -> None:
        align = {k: v for k, v in fmt.items() if k == "align"}
        if t.kind == 2:  # equation: the paragraph list holds the script
            text = " ".join(self.plain(p) for c in t.cells for p in c.paragraphs).strip()
            self.around(container, t, lambda: container.add_paragraph(f"[수식] {text}" if text else "[수식]", **align))
            self.warnings.append("수식은 글자로만 옮겼습니다")
            return
        if not t.cells:
            self.around(container, t, lambda: self.warnings.append("칸이 없는 표는 옮기지 않았습니다"))
            return
        if t.kind == 3:
            self.warnings.append("버튼(하이퍼텍스트)은 글자만 옮겼습니다")
        xs = _merge_close(sorted({c.x for c in t.cells} | {c.x + c.w for c in t.cells}))
        ys = _merge_close(sorted({c.y for c in t.cells} | {c.y + c.h for c in t.cells}))
        cols, rows = len(xs) - 1, len(ys) - 1
        spans = self.spans(t, xs, ys) if self.fits(cols, rows, len(t.cells)) else None
        if spans is None:
            self.warnings.append("너무 크거나 칸이 어긋난 표는 글자(탭으로 나눈 줄)로 옮겼습니다")
            self.around(container, t, lambda: self.table_lines(container, t, fmt))
            return
        widths = [max(1, _hu(xs[i + 1] - xs[i])) for i in range(cols)]
        body = container is self.doc
        table = self.doc.add_table(rows, cols, col_widths=widths, border=t.kind == 0,
                                   treat_as_char=not body, into=None if body else container)
        for c, r0, c0, r1, c1 in spans:
            if (r1, c1) != (r0, c0):
                table.merge(r0, c0, r1, c1)
        for c, r0, c0, r1, c1 in spans:
            cell = table.cell(r0, c0)
            cell._node.paragraphs.clear()
            self.paragraphs(cell, c.paragraphs)
            if not cell._node.paragraphs:
                cell.add_paragraph("")
            self.cell_look(cell, c, t.kind)
        if self.has_caption(t):
            self.paragraphs(table.add_caption(self.caption_side(t)), t.caption)

    def cell_look(self, cell, c: R.Cell, kind: int) -> None:
        """Vertical alignment, the four border lines, diagonals and shade."""
        cell.vertical_align = "center" if c.center else "top"
        left, right, top, bottom = (BorderLine(*_LINES[v if v < len(_LINES) else 1]) for v in c.borders)
        fill = None
        if c.shade and c.fill:
            gray = 255 - round(255 * min(c.shade, 100) / 100)
            fill = WinBrush(face_color=f"#{gray:02X}{gray:02X}{gray:02X}")
        look = BorderFill(left=left, right=right, top=top, bottom=bottom, fill=fill,
                          back_slash=SlashLine("CENTER" if c.diagonal & 1 else "NONE"),
                          slash=SlashLine("CENTER" if c.diagonal & 2 else "NONE"),
                          diagonal=BorderLine("SOLID", "0.1 mm"))
        cell._node.border_fill_id = self.doc.header.add_border_fill(look)

    def fits(self, cols: int, rows: int, ncells: int) -> bool:
        extra = max(0, cols * rows - 4 * ncells)
        if not (1 <= cols <= MAX_COLS and rows >= 1 and cols * rows <= MAX_GRID and extra <= self.spare):
            return False
        self.spare -= extra
        return True

    def spans(self, t: R.Table, xs: list[int], ys: list[int]) -> list | None:
        """(cell, first row, first column, last row, last column), or None if cells overlap (text would be lost)."""
        out, area = [], 0
        for c in t.cells:
            r0, c0 = _index(ys, c.y), _index(xs, c.x)
            r1, c1 = max(r0, _index(ys, c.y + c.h) - 1), max(c0, _index(xs, c.x + c.w) - 1)
            if r0 >= len(ys) - 1 or c0 >= len(xs) - 1:
                return None
            out.append((c, r0, c0, r1, c1))
            area += (r1 - r0 + 1) * (c1 - c0 + 1)
        if area > (len(xs) - 1) * (len(ys) - 1):  # checked first: bounds the work below
            return None
        covered = {(r, k) for _, r0, c0, r1, c1 in out for r in range(r0, r1 + 1) for k in range(c0, c1 + 1)}
        return out if len(covered) == area else None

    def table_lines(self, container, t: R.Table, fmt: dict) -> None:
        """One line per row, cells separated by tabs; what is inside the cells besides text follows its line."""
        rows: dict = {}
        for c in sorted(t.cells, key=lambda c: (c.y, c.x)):
            rows.setdefault(c.y, []).extend(c.paragraphs)
        for paras in rows.values():
            line = container.add_paragraph("\t".join(self.plain(p) for p in paras))
            for item in (it for p in paras for it in p.items):
                if isinstance(item, (R.Table, R.Picture)):
                    self.object(container, item, fmt)
                elif isinstance(item, R.Note):
                    self.paragraphs(line.add_endnote() if item.endnote else line.add_footnote(), item.paragraphs)
                elif isinstance(item, R.Hidden):
                    self.paragraphs(line.add_hidden_comment(), item.paragraphs)
                elif isinstance(item, R.HeaderFooter):
                    self.paragraphs(container, item.paragraphs)

    def picture(self, container, p: R.Picture, fmt: dict) -> None:
        data = b""
        if p.kind == 2:
            hit = self.src.images.get(p.name.split("\\")[-1].split("/")[-1].upper())
            if hit is None and self.embedded < len(self.src.image_order):
                hit = self.src.images.get(self.src.image_order[self.embedded])
            self.embedded += 1
            if hit is not None:
                data = hit[1]
        problem = None
        if p.kind == 3:
            problem = "그리기 개체(글상자 속 글 포함)는 옮기지 않았습니다"
        elif not data:
            problem = f"그림 '{p.name}'을(를) 옮기지 못했습니다 (종류 {p.kind})"
        else:
            try:
                image_info(data)
            except ValueError:
                problem = f"그림 '{p.name}'은(는) 지원하지 않는 형식입니다"
        if problem:
            self.around(container, p, lambda: self.warnings.append(problem))
            return
        para = container.add_paragraph("", **{k: v for k, v in fmt.items() if k == "align"})
        para.add_picture(data, width=_hu(p.width) or None, height=_hu(p.height) or None)
        if self.has_caption(p):
            self.paragraphs(para.add_caption(self.caption_side(p)), p.caption)

    def plain(self, para: R.Para) -> str:
        out = []
        for it in para.items:
            if isinstance(it, R.Text):
                out.append(it.text)
            elif isinstance(it, R.Tab):
                out.append("\t")
            elif isinstance(it, R.Simple) and it.kind == "datecode":
                out.append(self.date_text(it.value))
            elif isinstance(it, R.Simple) and it.kind == "autonum" and it.value[0] in _NUMBERS:
                out.append(str(it.value[1]))
        return "".join(out)


def _merge_close(values: list[int], tol: int = 2) -> list[int]:
    out: list[int] = []
    for v in values:
        if out and v - out[-1] <= tol:
            continue
        out.append(v)
    return out


def _index(edges: list[int], v: int) -> int:
    best = min(range(len(edges)), key=lambda i: abs(edges[i] - v))
    return best


def to_document(data: bytes) -> tuple[HwpxDocument, list[str]]:
    src = R.read(data)
    conv = _Converter(src)
    doc = conv.build()
    return doc, list(dict.fromkeys(conv.warnings))  # each loss is said once


def convert_ex(source: "bytes | str | PathLike") -> tuple[bytes, list[str]]:
    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    doc, warnings = to_document(data)
    return doc.to_bytes(), warnings


def convert(source: "bytes | str | PathLike") -> bytes:
    return convert_ex(source)[0]
