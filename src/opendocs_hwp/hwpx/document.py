"""High-level API for building HWPX documents.

Example::

    from opendocs_hwp import HwpxDocument

    doc = HwpxDocument()
    doc.add_paragraph("제목", style="개요 1")
    p = doc.add_paragraph("본문은 ")
    p.add_run("굵게", bold=True)
    p.add_footnote("각주 내용")
    table = doc.add_table(2, 2, data=[["이름", "값"], ["가", "1"]])
    doc.add_picture("logo.png")
    doc.save("hello.hwpx")

Paragraphs can be added to the body, to table cells, to headers/footers and
to notes with the same ``add_paragraph`` signature. Formatting options are
applied on top of the paragraph's style; identical character/paragraph
properties are shared automatically.
"""

from __future__ import annotations

import os
import re
from dataclasses import replace
from pathlib import Path
from typing import BinaryIO, Sequence, Union

from .. import __version__
from .header import BorderFill, Bullet, Header, Numbering, Strikeout, Underline, WinBrush, per_lang
from .notes import NoteNode
from .package import BinaryItem, Metadata, PackageParts, build_package
from .picture import HWPUNIT_PER_PIXEL_96DPI, PictureNode, image_info
from .section import (
    PAGE_NUMBER_POSITIONS,
    AutoNumber,
    CaptionNode,
    HeaderFooterNode,
    HiddenCommentNode,
    PageNumber,
    PageSetup,
    ParagraphNode,
    RunNode,
    SectionNode,
    WriteContext,
    split_inline,
)
from .table import CellNode, TableNode
from .xmlwriter import to_xml_bytes

PathLike = Union[str, "os.PathLike[str]"]

_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")

_ALIGN = {
    "justify": "JUSTIFY",
    "left": "LEFT",
    "right": "RIGHT",
    "center": "CENTER",
    "distribute": "DISTRIBUTE",
    "distribute_space": "DISTRIBUTE_SPACE",
}
_VALIGN = {"top": "TOP", "center": "CENTER", "middle": "CENTER", "bottom": "BOTTOM"}

_CHAR_KEYS = {
    "bold",
    "italic",
    "underline",
    "strikeout",
    "size",
    "color",
    "font",
    "superscript",
    "subscript",
    "char_spacing",
    "width_ratio",
}
_PARA_KEYS = {
    "align",
    "line_spacing",
    "indent",
    "margin_left",
    "margin_right",
    "space_before",
    "space_after",
    "keep_with_next",
    "keep_lines",
    "widow_orphan",
}
_LIST_KEYS = {"list_type", "list_level", "bullet_char", "restart_numbering"}
#: Left margin added per list level (20 pt).
LIST_LEVEL_INDENT = 2000


def _check_keys(given: dict, allowed: set[str], what: str) -> None:
    unknown = set(given) - allowed
    if unknown:
        raise TypeError(f"unknown {what} option(s): {', '.join(sorted(unknown))}")


def _check_color(value: str) -> str:
    color = str(value)
    if not _COLOR.match(color):
        raise ValueError(f"color must look like '#RRGGBB', got {value!r}")
    return color.upper()


# ---------------------------------------------------------------------------
# Proxies
# ---------------------------------------------------------------------------


class Run:
    """A span of text sharing one character format."""

    def __init__(self, node: RunNode) -> None:
        self._node = node

    @property
    def text(self) -> str:
        return self._node.text

    @property
    def char_pr_id(self) -> int:
        return self._node.char_pr_id


class ParagraphContainer:
    """Anything that holds paragraphs: the body, a table cell, a header, a note."""

    def __init__(self, document: "HwpxDocument", paragraphs: list[ParagraphNode], default_style: int = 0) -> None:
        self._doc = document
        self._paragraphs = paragraphs
        self._default_style = default_style

    @property
    def paragraphs(self) -> list["Paragraph"]:
        return [Paragraph(self._doc, p) for p in self._paragraphs]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self._paragraphs)

    def add_paragraph(
        self,
        text: str = "",
        *,
        style: str | int | None = None,
        page_break: bool = False,
        **options,
    ) -> "Paragraph":
        """Append a paragraph. See :meth:`HwpxDocument.add_paragraph` for options."""
        return self._doc._append_paragraph(
            self._paragraphs, text, self._default_style if style is None else style, page_break, options
        )


class Paragraph:
    def __init__(self, document: "HwpxDocument", node: ParagraphNode) -> None:
        self._doc = document
        self._node = node

    @property
    def text(self) -> str:
        return self._node.text

    @property
    def runs(self) -> list[Run]:
        return [Run(r) for r in self._node.runs]

    def _run_for(self, char_format: dict) -> RunNode:
        _check_keys(char_format, _CHAR_KEYS, "character")
        style = self._doc.header.styles[self._node.style_id]
        char_pr_id = self._doc._char_pr_for(style.char_pr_id, char_format) if char_format else self._node.char_pr_id
        node = RunNode(char_pr_id)
        self._node.runs.append(node)
        return node

    def add_run(self, text: str, **char_format) -> Run:
        """Append text. ``\\t`` becomes a tab, ``\\n`` a line break.

        Character options: ``bold``, ``italic``, ``underline``, ``strikeout``,
        ``size`` (pt), ``color`` ("#RRGGBB"), ``font`` (face name),
        ``superscript``, ``subscript``, ``char_spacing`` (자간, %),
        ``width_ratio`` (장평, %).
        """
        node = self._run_for(char_format)
        node.content.extend(split_inline(text))
        return Run(node)

    def _last_run(self) -> RunNode:
        if not self._node.runs:
            self._node.runs.append(RunNode(self._node.char_pr_id))
        return self._node.runs[-1]

    def _add_note(self, kind: str, text: str, options: dict) -> "Note":
        note = NoteNode(kind)
        self._last_run().content.append(note)
        container = Note(self._doc, note)
        if text or options:
            container.add_paragraph(text, **options)
        return container

    def add_hidden_comment(self) -> ParagraphContainer:
        """Attach a hidden comment (숨은 설명) after the current end of this paragraph."""
        node = HiddenCommentNode()
        self._last_run().content.append(node)
        return ParagraphContainer(self._doc, node.paragraphs)

    def add_caption(self, side: str = "bottom", *, width: int = 8504, gap: int = 850) -> ParagraphContainer:
        """Caption the picture or table last placed in this paragraph; add its paragraphs to the result."""
        for run in reversed(self._node.runs):
            for item in reversed(run.content):
                if isinstance(item, (PictureNode, TableNode)):
                    return self._doc._caption(item, side, width, gap)
        raise ValueError("the paragraph has no picture or table to caption")

    def add_footnote(self, text: str = "", **options) -> "Note":
        """Attach a footnote (각주) after the current end of this paragraph."""
        return self._add_note("footnote", text, options)

    def add_endnote(self, text: str = "", **options) -> "Note":
        """Attach an endnote (미주) after the current end of this paragraph."""
        return self._add_note("endnote", text, options)

    def add_page_number(self, *, format: str = "DIGIT", **char_format) -> Run:
        """Insert the current page number (for headers and footers)."""
        node = self._run_for(char_format)
        node.content.append(AutoNumber("PAGE", 1, format))
        return Run(node)

    def add_picture(self, image: bytes | PathLike, *, width: int | None = None, height: int | None = None) -> Run:
        """Insert a picture inline, treated as a character."""
        node = self._last_run() if self._node.runs else self._run_for({})
        node.content.append(self._doc._picture_node(image, width, height))
        return Run(node)


class Cell(ParagraphContainer):
    def __init__(self, document: "HwpxDocument", node: CellNode) -> None:
        super().__init__(document, node.paragraphs)
        self._node = node

    @property
    def text(self) -> str:
        return self._node.text

    @text.setter
    def text(self, value: str) -> None:
        self._node.paragraphs.clear()
        for line in str(value).split("\n"):
            self.add_paragraph(line)

    @property
    def background(self) -> str | None:
        fill = self._doc.header.border_fills[self._node.border_fill_id - 1].fill
        return fill.face_color if fill else None

    @background.setter
    def background(self, color: str | None) -> None:
        current = self._doc.header.border_fills[self._node.border_fill_id - 1]
        fill = WinBrush(face_color=_check_color(color), hatch_color="#999999", alpha=0) if color else None
        self._node.border_fill_id = self._doc.header.add_border_fill(replace(current, fill=fill))

    @property
    def vertical_align(self) -> str:
        return self._node.vertical_align.lower()

    @vertical_align.setter
    def vertical_align(self, value: str) -> None:
        key = str(value).lower()
        if key not in _VALIGN:
            raise ValueError(f"vertical_align must be one of {sorted(_VALIGN)}, got {value!r}")
        self._node.vertical_align = _VALIGN[key]

    @property
    def row_span(self) -> int:
        return self._node.row_span

    @property
    def col_span(self) -> int:
        return self._node.col_span


class Table:
    def __init__(self, document: "HwpxDocument", node: TableNode) -> None:
        self._doc = document
        self._node = node

    @property
    def rows(self) -> int:
        return self._node.row_count

    @property
    def cols(self) -> int:
        return self._node.col_count

    def cell(self, row: int, col: int) -> Cell:
        node = self._node.cells.get((row, col))
        if node is None:
            if (row, col) in self._node.covered:
                raise KeyError(f"cell ({row}, {col}) is covered by a merged cell")
            raise IndexError(f"cell ({row}, {col}) is outside the {self.rows}x{self.cols} table")
        return Cell(self._doc, node)

    def merge(self, row1: int, col1: int, row2: int, col2: int) -> Cell:
        """Merge the rectangle from (row1, col1) to (row2, col2), inclusive."""
        return Cell(self._doc, self._node.merge(row1, col1, row2, col2))

    def add_caption(self, side: str = "bottom", *, width: int = 8504, gap: int = 850) -> ParagraphContainer:
        """Set the caption (side: left/right/top/bottom); add its paragraphs to the result."""
        return self._doc._caption(self._node, side, width, gap)

    def set_header_rows(self, count: int) -> None:
        """Mark the first ``count`` rows as 제목 행 (repeated on every page)."""
        for cell in self._node.cells.values():
            cell.header = cell.row < count
        self._node.repeat_header = count > 0


class HeaderFooter(ParagraphContainer):
    def __init__(self, document: "HwpxDocument", node: HeaderFooterNode, default_style: int) -> None:
        super().__init__(document, node.paragraphs, default_style)
        self._node = node


class Note(ParagraphContainer):
    def __init__(self, document: "HwpxDocument", node: NoteNode) -> None:
        style = document.header.find_style("각주" if node.kind == "footnote" else "미주")
        super().__init__(document, node.paragraphs, style)
        self._node = node


# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------


class HwpxDocument(ParagraphContainer):
    """A new HWPX document, pre-populated with 한글's blank-document styles."""

    def __init__(self, page: PageSetup | None = None) -> None:
        self.header = Header.default()
        self.sections: list[SectionNode] = [SectionNode(page or PageSetup())]
        self.metadata = Metadata()
        self._binaries: list[BinaryItem] = []
        self._numbering_id: int | None = None  # current numbered list
        super().__init__(self, self.sections[-1].paragraphs)

    # -- structure ----------------------------------------------------------

    @property
    def page(self) -> PageSetup:
        """Page setup of the current (last) section."""
        return self.sections[-1].page

    def add_section(self, page: PageSetup | None = None) -> SectionNode:
        """Start a new section (구역), written as its own ``sectionN.xml``."""
        section = SectionNode(page or PageSetup())
        self.sections.append(section)
        self._paragraphs = section.paragraphs
        return section

    def add_paragraph(
        self,
        text: str = "",
        *,
        style: str | int | None = None,
        page_break: bool = False,
        **options,
    ) -> Paragraph:
        """Append a paragraph to the current section.

        ``style`` is a style name ("바탕글", "본문", "개요 1", ... or the English
        name) or id. ``page_break=True`` starts the paragraph on a new page.

        Paragraph options: ``align`` (left/right/center/justify/distribute),
        ``line_spacing`` (%), ``indent``, ``margin_left``, ``margin_right``,
        ``space_before``, ``space_after`` (HWPUNIT; see :mod:`opendocs_hwp.units`),
        ``keep_with_next``, ``keep_lines``, ``widow_orphan``.

        List options: ``list_type`` ("bullet" or "number"), ``list_level``
        (0-based), ``bullet_char`` (default "●"), ``restart_numbering``.

        Any character option of :meth:`Paragraph.add_run` applies to ``text``.
        """
        return super().add_paragraph(text, style=style, page_break=page_break, **options)

    def add_bullet(self, text: str = "", *, level: int = 0, char: str = "●", **options) -> Paragraph:
        """Append a bulleted paragraph (글머리표)."""
        return self.add_paragraph(text, list_type="bullet", list_level=level, bullet_char=char, **options)

    def add_numbered(self, text: str = "", *, level: int = 0, restart: bool = False, **options) -> Paragraph:
        """Append a numbered paragraph. Consecutive calls continue one list."""
        return self.add_paragraph(text, list_type="number", list_level=level, restart_numbering=restart, **options)

    def add_table(
        self,
        rows: int,
        cols: int,
        *,
        data: Sequence[Sequence[object]] | None = None,
        col_widths: Sequence[int] | None = None,
        width: int | None = None,
        border: bool = True,
        border_color: str = "#000000",
        header_rows: int = 0,
        align: str | None = None,
        treat_as_char: bool | None = None,
        into: ParagraphContainer | None = None,
    ) -> Table:
        """Append a table in its own paragraph.

        ``col_widths`` (HWPUNIT) default to splitting ``width`` (default: the
        text width) evenly. ``data`` fills cells row by row. ``align`` places
        the table (left/center/right). ``treat_as_char`` keeps the table on one
        page like a character; by default it is used only when the table is
        short enough to fit on a page. ``into`` puts the table in a cell, header
        or note instead of the body.
        """
        if rows < 1 or cols < 1:
            raise ValueError("a table needs at least one row and one column")
        if col_widths is not None:
            if len(col_widths) != cols:
                raise ValueError(f"col_widths has {len(col_widths)} entries for {cols} columns")
            widths = [int(w) for w in col_widths]
        else:
            total = int(width) if width is not None else self.page.text_width
            base = total // cols
            widths = [base] * cols
            widths[-1] += total - base * cols

        line = BorderFill.box(color=_check_color(border_color)) if border else BorderFill()
        border_id = self.header.add_border_fill(line)
        if treat_as_char is None:
            treat_as_char = rows * 1900 < self._body_height()
        table = TableNode(widths, rows, border_fill_id=border_id, treat_as_char=treat_as_char,
                          repeat_header=header_rows > 0)
        for r in range(rows):
            for c in range(cols):
                table.cells[(r, c)] = CellNode(r, c, widths[c], border_fill_id=border_id, header=r < header_rows)

        para_options = {"align": align} if align else {}
        holder = (self if into is None else into).add_paragraph(**para_options)
        holder._last_run().content.append(table)
        proxy = Table(self, table)
        for r in range(rows):
            for c in range(cols):
                value = data[r][c] if data is not None and r < len(data) and c < len(data[r]) else ""
                proxy.cell(r, c).text = "" if value is None else str(value)
        return proxy

    def add_picture(
        self,
        image: bytes | PathLike,
        *,
        width: int | None = None,
        height: int | None = None,
        align: str | None = None,
    ) -> Paragraph:
        """Append a picture in its own paragraph.

        ``width``/``height`` are HWPUNIT; give one to keep the aspect ratio.
        Without either, the image is sized at 96 DPI and shrunk to the text
        width if needed.
        """
        paragraph = self.add_paragraph(**({"align": align} if align else {}))
        paragraph.add_picture(image, width=width, height=height)
        return paragraph

    def add_header(self, text: str = "", *, page_type: str = "both", **options) -> HeaderFooter:
        """Set the header (머리말) of the current section."""
        return self._header_footer("header", text, page_type, options)

    def add_footer(self, text: str = "", *, page_type: str = "both", **options) -> HeaderFooter:
        """Set the footer (꼬리말) of the current section."""
        return self._header_footer("footer", text, page_type, options)

    def set_page_number(self, position: str = "bottom_center", *, format: str = "DIGIT", side_char: str = "-") -> None:
        """Number pages (쪽 번호 매기기) in the current section."""
        pos = position.upper()
        if pos not in PAGE_NUMBER_POSITIONS:
            raise ValueError(f"position must be one of {[p.lower() for p in PAGE_NUMBER_POSITIONS]}")
        self.sections[-1].page_number = PageNumber(pos, format.upper(), side_char)

    # -- internals ----------------------------------------------------------

    def _caption(self, node: "PictureNode | TableNode", side: str, width: int, gap: int) -> ParagraphContainer:
        if side.upper() not in ("LEFT", "RIGHT", "TOP", "BOTTOM"):
            raise ValueError("side must be 'left', 'right', 'top' or 'bottom'")
        node.caption = CaptionNode(side.upper(), width, gap)
        return ParagraphContainer(self, node.caption.paragraphs)

    def _body_height(self) -> int:
        page = self.page
        paper = page.width if page.landscape else page.height
        return paper - page.margin_top - page.margin_bottom - page.margin_header - page.margin_footer

    def _header_footer(self, kind: str, text: str, page_type: str, options: dict) -> HeaderFooter:
        apply = page_type.upper()
        if apply not in ("BOTH", "EVEN", "ODD"):
            raise ValueError("page_type must be 'both', 'even' or 'odd'")
        section = self.sections[-1]
        section.headers[:] = [h for h in section.headers if not (h.kind == kind and h.page_type == apply)]
        node = HeaderFooterNode(kind, apply)
        section.headers.append(node)
        section.headers.sort(key=lambda h: h.kind != "header")  # headers before footers
        container = HeaderFooter(self, node, self.header.find_style("머리말"))
        if text or options:
            container.add_paragraph(text, **options)
        return container

    def _picture_node(self, image: bytes | PathLike, width: int | None, height: int | None) -> PictureNode:
        data = bytes(image) if isinstance(image, (bytes, bytearray)) else Path(image).read_bytes()
        info = image_info(data)
        native_w = max(1, info.width_px * HWPUNIT_PER_PIXEL_96DPI)
        native_h = max(1, info.height_px * HWPUNIT_PER_PIXEL_96DPI)
        if width is None and height is None:
            width, height = native_w, native_h
            limit = self.page.text_width
            if width > limit:
                width, height = limit, round(native_h * limit / native_w)
        elif width is None:
            width = round(native_w * int(height) / native_h)
        elif height is None:
            height = round(native_h * int(width) / native_w)
        if int(width) <= 0 or int(height) <= 0:
            raise ValueError("picture width and height must be positive")
        # The same image placed twice is stored once in BinData.
        item = next((b for b in self._binaries if b.data == data), None)
        if item is None:
            item = BinaryItem(f"image{len(self._binaries) + 1}", info.format, info.media_type, data)
            self._binaries.append(item)
        return PictureNode(item.item_id, int(width), int(height), native_w, native_h)

    def _append_paragraph(
        self, target: list[ParagraphNode], text: str, style: str | int, page_break: bool, options: dict
    ) -> Paragraph:
        para_format = {k: v for k, v in options.items() if k in _PARA_KEYS}
        list_format = {k: v for k, v in options.items() if k in _LIST_KEYS}
        char_format = {k: v for k, v in options.items() if k not in _PARA_KEYS and k not in _LIST_KEYS}
        _check_keys(char_format, _CHAR_KEYS, "paragraph/character")

        style_id = style if isinstance(style, int) else self.header.find_style(style)
        if not 0 <= style_id < len(self.header.styles):
            raise ValueError(f"style id {style_id} out of range")
        style_def = self.header.styles[style_id]
        if style_def.type != "PARA":
            raise ValueError(f"style {style_def.name!r} is a character style")

        node = ParagraphNode(
            para_pr_id=self._para_pr_for(style_def.para_pr_id, para_format, list_format),
            style_id=style_id,
            char_pr_id=self._char_pr_for(style_def.char_pr_id, char_format),
            page_break=page_break,
        )
        target.append(node)
        paragraph = Paragraph(self, node)
        if text:
            paragraph.add_run(text, **char_format)
        return paragraph

    def _char_pr_for(self, base_id: int, fmt: dict) -> int:
        if not fmt:
            return base_id
        base = self.header.char_prs[base_id]
        changes: dict = {}
        if "bold" in fmt:
            changes["bold"] = bool(fmt["bold"])
        if "italic" in fmt:
            changes["italic"] = bool(fmt["italic"])
        if "underline" in fmt:
            changes["underline"] = Underline(type="BOTTOM") if fmt["underline"] else Underline()
        if "strikeout" in fmt:
            changes["strikeout"] = Strikeout(shape="SOLID") if fmt["strikeout"] else Strikeout()
        if "size" in fmt:
            size = float(fmt["size"])
            if not 1 <= size <= 4096:
                raise ValueError(f"font size out of range: {size}")
            changes["height"] = round(size * 100)
        if "color" in fmt:
            changes["text_color"] = _check_color(fmt["color"])
        if "font" in fmt:
            changes["font_ref"] = self.header.ensure_font(str(fmt["font"]))
        if "superscript" in fmt:
            changes["supscript"] = bool(fmt["superscript"])
        if "subscript" in fmt:
            changes["subscript"] = bool(fmt["subscript"])
        if "char_spacing" in fmt:
            changes["spacing"] = per_lang(int(fmt["char_spacing"]))
        if "width_ratio" in fmt:
            changes["ratio"] = per_lang(int(fmt["width_ratio"]))
        return self.header.add_char_pr(replace(base, **changes))

    def _para_pr_for(self, base_id: int, fmt: dict, list_fmt: dict | None = None) -> int:
        if not fmt and not list_fmt:
            return base_id
        base = self.header.para_prs[base_id]
        changes: dict = {}
        if "align" in fmt:
            key = str(fmt["align"]).lower()
            if key not in _ALIGN:
                raise ValueError(f"align must be one of {sorted(_ALIGN)}, got {fmt['align']!r}")
            changes["align"] = _ALIGN[key]
        if "line_spacing" in fmt:
            changes["line_spacing"] = int(fmt["line_spacing"])
        for key in ("indent", "margin_left", "margin_right", "space_before", "space_after"):
            if key in fmt:
                changes[key] = int(fmt[key])
        for key in ("keep_with_next", "keep_lines", "widow_orphan"):
            if key in fmt:
                changes[key] = bool(fmt[key])
        if list_fmt:
            changes.update(self._list_heading(list_fmt))
            if "margin_left" not in fmt:
                # The heading level only picks the number shape; the indent
                # comes from the paragraph margin, as in 한글's outline styles.
                level = changes["heading_level"]
                changes["margin_left"] = base.margin_left + LIST_LEVEL_INDENT * level
        return self.header.add_para_pr(replace(base, **changes))

    def _list_heading(self, list_fmt: dict) -> dict:
        kind = list_fmt.get("list_type")
        level = int(list_fmt.get("list_level", 0))
        if not 0 <= level <= 9:
            raise ValueError("list_level must be between 0 and 9")
        if kind == "bullet":
            bullet_id = self.header.add_bullet(Bullet(char=str(list_fmt.get("bullet_char") or "●")))
            return {"heading_type": "BULLET", "heading_id_ref": bullet_id, "heading_level": level}
        if kind == "number":
            if self._numbering_id is None or list_fmt.get("restart_numbering"):
                # A separate numbering definition gives the list its own counter.
                self._numbering_id = self.header.add_numbering(Numbering())
            return {"heading_type": "NUMBER", "heading_id_ref": self._numbering_id, "heading_level": level}
        raise ValueError(f"list_type must be 'bullet' or 'number', got {kind!r}")

    # -- output -------------------------------------------------------------

    def to_bytes(self) -> bytes:
        ctx = WriteContext()
        section_xmls = [to_xml_bytes(s.to_element(ctx)) for s in self.sections]
        parts = PackageParts(
            header_xml=to_xml_bytes(self.header.to_element(len(self.sections))),
            section_xmls=section_xmls,
            preview_lines=[line for s in self.sections for line in s.text_lines()],
            metadata=self.metadata,
            app_version=__version__,
            binaries=list(self._binaries),
        )
        return build_package(parts)

    def to_hwp_bytes(self, *, compress: bool = True) -> bytes:
        """The document as an HWP 5.0 file (``.hwp``)."""
        from ..hwp5.writer import hwpx_to_hwp

        return hwpx_to_hwp(self.to_bytes(), compress=compress)

    def save_distribution(self, path: PathLike, *, password: str | None = None, no_print: bool = False,
                          no_copy: bool = False) -> None:
        """Write the document as an HWP 5.0 배포용 문서 (converted first; see hwp5/distribution.py)."""
        from ..hwp5.distribution import make_distribution

        Path(path).write_bytes(make_distribution(self.to_hwp_bytes(), password=password, no_print=no_print,
                                                 no_copy=no_copy))

    def save(self, target: PathLike | BinaryIO, *, format: str | None = None) -> None:
        """Write the document. ``format`` is "hwpx" or "hwp" (HWP 5.0);
        by default a path ending in ``.hwp`` gets HWP 5.0 and anything else HWPX."""
        if format is None:
            format = "hwp" if not hasattr(target, "write") and Path(target).suffix.lower() == ".hwp" else "hwpx"
        if format not in ("hwp", "hwpx"):
            raise ValueError(f"format must be 'hwp' or 'hwpx', got {format!r}")
        data = self.to_hwp_bytes() if format == "hwp" else self.to_bytes()
        if hasattr(target, "write"):
            target.write(data)  # type: ignore[union-attr]
            return
        Path(target).write_bytes(data)


__all__ = ["Cell", "HeaderFooter", "HwpxDocument", "Note", "Paragraph", "ParagraphContainer", "Run", "Table"]
