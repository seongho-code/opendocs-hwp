"""HWP 3.0 -> HWPX, through the library's :class:`HwpxDocument` (HWP 5.0 then follows from the writer).

``convert(data)`` returns HWPX bytes; ``convert_ex`` also returns warnings about what was approximated or left
out (see docs/hwp3-notes.md for the limitations).
"""

from __future__ import annotations

from os import PathLike
from pathlib import Path

from ..hwpx.document import HwpxDocument
from ..hwpx.picture import image_info
from ..hwpx.section import PageSetup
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


def _hu(v: int) -> int:
    return int(v) * UNIT


class _Converter:
    def __init__(self, src: R.Hwp3Document) -> None:
        self.src = src
        self.doc = HwpxDocument()
        self.warnings: list[str] = list(src.warnings)
        self.embedded = 0
        self.page_number: tuple | None = None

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

    def paragraphs(self, container, paras: list[R.Para], *, cell: bool = False) -> None:
        for para in paras:
            self.paragraph(container, para)

    def paragraph(self, container, para: R.Para) -> None:
        """One HWP 3.0 paragraph becomes one or more HWPX paragraphs (a table or picture splits it)."""
        fmt = self.para_format(para.shape)
        current = None  # the HWPX paragraph being filled
        pending: list = []  # footnotes etc. are attached in order, so nothing waits

        def start():
            nonlocal current
            if current is None:
                current = container.add_paragraph("", page_break=para.page_break and not started[0], **fmt)
                started[0] = True
            return current

        started = [False]
        for item in para.items:
            if isinstance(item, R.Text):
                cf = self.char_format(item.shape)
                start().add_run(item.text, **cf)
            elif isinstance(item, R.Tab):
                start().add_run("\t", **self.char_format(item.shape))
            elif isinstance(item, R.Table):
                current = None
                self.table(container, item, fmt)
                started[0] = True
            elif isinstance(item, R.Picture):
                current = None
                self.picture(container, item, fmt)
                started[0] = True
            elif isinstance(item, R.HeaderFooter):
                self.header_footer(item)
            elif isinstance(item, R.Note):
                note = start().add_endnote() if item.endnote else start().add_footnote()
                self.paragraphs(note, item.paragraphs)
            elif isinstance(item, R.Simple):
                if item.kind == "pagenum":
                    self.page_number = item.value
                elif item.kind == "datecode":
                    start().add_run(self.date_text(item.value))
                elif item.kind == "autonum":
                    self.warnings.append("번호 코드는 변환하지 않았습니다")
        if current is None and not started[0]:
            start()  # an empty paragraph keeps its place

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
        page_type = ("both", "even", "odd")[item.which] if item.which < 3 else "both"
        hf = (self.doc.add_footer if item.footer else self.doc.add_header)("", page_type=page_type)
        self.paragraphs(hf, item.paragraphs)

    def table(self, container, t: R.Table, fmt: dict) -> None:
        if t.kind == 2:  # equation: the paragraph list holds the script
            text = " ".join(self.plain(p) for c in t.cells for p in c.paragraphs).strip()
            container.add_paragraph(f"[수식] {text}" if text else "[수식]", **{k: v for k, v in fmt.items() if k == "align"})
            self.warnings.append("수식은 글자로만 옮겼습니다")
            return
        if not t.cells:
            return
        xs = sorted({c.x for c in t.cells} | {c.x + c.w for c in t.cells})
        ys = sorted({c.y for c in t.cells} | {c.y + c.h for c in t.cells})
        xs = _merge_close(xs)
        ys = _merge_close(ys)
        cols, rows = len(xs) - 1, len(ys) - 1
        if cols < 1 or rows < 1 or cols * rows > 4096:
            return
        widths = [max(1, _hu(xs[i + 1] - xs[i])) for i in range(cols)]
        if container is not self.doc:  # [한계] the library places tables in the body only
            self.warnings.append("표 안/머리말/각주의 표는 글자(탭으로 나눈 줄)로 옮겼습니다")
            for row in sorted({c.y for c in t.cells}):
                line = [self.plain(p) for c in sorted((c for c in t.cells if c.y == row), key=lambda c: c.x)
                        for p in c.paragraphs]
                container.add_paragraph("\t".join(line))
            return
        table = self.doc.add_table(rows, cols, col_widths=widths, border=t.kind == 0, treat_as_char=False)
        covered: set = set()
        spans = []
        for c in t.cells:
            r0, c0 = _index(ys, c.y), _index(xs, c.x)
            r1, c1 = max(r0, _index(ys, c.y + c.h) - 1), max(c0, _index(xs, c.x + c.w) - 1)
            if (r0, c0) in covered:
                continue
            spans.append((c, r0, c0, r1, c1))
            for r in range(r0, r1 + 1):
                for k in range(c0, c1 + 1):
                    covered.add((r, k))
        for c, r0, c0, r1, c1 in spans:
            if (r1, c1) != (r0, c0):
                try:
                    table.merge(r0, c0, r1, c1)
                except (KeyError, IndexError, ValueError):
                    continue
        for c, r0, c0, r1, c1 in spans:
            try:
                cell = table.cell(r0, c0)
            except (KeyError, IndexError):
                continue
            cell._node.paragraphs.clear()
            self.paragraphs(cell, c.paragraphs)
            if not cell._node.paragraphs:
                cell.add_paragraph("")
            if c.shade and c.fill:
                gray = 255 - round(255 * min(c.shade, 100) / 100)
                cell.background = f"#{gray:02X}{gray:02X}{gray:02X}"

    def picture(self, container, p: R.Picture, fmt: dict) -> None:
        data = b""
        if p.kind == 2:
            hit = self.src.images.get(p.name.split("\\")[-1].split("/")[-1].upper())
            if hit is None and self.embedded < len(self.src.image_order):
                hit = self.src.images.get(self.src.image_order[self.embedded])
            self.embedded += 1
            if hit is not None:
                data = hit[1]
        if not data:
            self.warnings.append(f"그림 '{p.name}'을(를) 옮기지 못했습니다 (종류 {p.kind})")
            return
        try:
            image_info(data)
        except ValueError:
            self.warnings.append(f"그림 '{p.name}'은(는) 지원하지 않는 형식입니다")
            return
        width, height = _hu(p.width) or None, _hu(p.height) or None
        if container is self.doc:
            para = self.doc.add_picture(data, width=width, height=height, align=fmt.get("align"))
        else:
            para = container.add_paragraph("", **{k: v for k, v in fmt.items() if k == "align"})
            para.add_picture(data, width=width, height=height)
        if p.caption:
            self.paragraphs(container, p.caption)

    def plain(self, para: R.Para) -> str:
        return "".join(it.text if isinstance(it, R.Text) else "\t" if isinstance(it, R.Tab) else "" for it in para.items)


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
    return conv.build(), conv.warnings


def convert_ex(source: "bytes | str | PathLike") -> tuple[bytes, list[str]]:
    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    doc, warnings = to_document(data)
    return doc.to_bytes(), warnings


def convert(source: "bytes | str | PathLike") -> bytes:
    return convert_ex(source)[0]
