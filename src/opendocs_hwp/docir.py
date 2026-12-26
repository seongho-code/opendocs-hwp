"""A small, format-neutral document tree shared by the exporters (``opendocs_hwp.export``) and the importers
(``opendocs_hwp.importers``).

Exporters read a 한글 document (the editor model, see ``app/common.py``) into this tree and write TXT/HTML/Markdown
from it. Importers read TXT/HTML/Markdown into the same tree and ``importers/build.py`` writes it as HWPX. The tree
keeps only what both sides can say: paragraphs of styled text, outline headings, lists, tables with merged cells,
pictures, links, notes and equations (as their script text).

Lengths are HWPUNIT (1/7200 inch, 100 per point), character sizes are points.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Union


@dataclass(frozen=True)
class Style:
    """Character format. Only what differs from the document's body text is set for size/color/face."""

    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    sup: bool = False
    sub: bool = False
    size: float | None = None  # pt
    color: str | None = None  # "#RRGGBB"
    shade: str | None = None  # highlight "#RRGGBB"
    face: str | None = None

    @property
    def plain(self) -> bool:
        return self == PLAIN


PLAIN = Style()


@dataclass
class Text:
    text: str
    style: Style = PLAIN


@dataclass
class Br:
    """A forced line break inside a paragraph."""


@dataclass
class Link:
    target: str
    children: list["Inline"] = field(default_factory=list)


@dataclass
class Image:
    data: bytes
    mime: str = "image/png"
    width: int | None = None  # HWPUNIT
    height: int | None = None
    alt: str = ""


@dataclass
class NoteRef:
    number: int  # 1-based index into Doc.notes


@dataclass
class Equation:
    script: str


@dataclass
class Ruby:
    base: str
    text: str


Inline = Union[Text, Br, Link, Image, NoteRef, Equation, Ruby]


@dataclass
class ListInfo:
    ordered: bool
    level: int = 0  # 0-based nesting
    label: str = ""  # the number or bullet 한글 shows ("1.", "가)", "●"); "" when not known
    numfmt: str = "DIGIT"  # numbering shape (ordered)
    start: int = 1  # the number of this item (ordered)


@dataclass
class Para:
    inlines: list[Inline] = field(default_factory=list)
    align: str | None = None  # LEFT | CENTER | RIGHT | JUSTIFY | DISTRIBUTE
    left: int = 0  # left margin
    right: int = 0
    indent: int = 0  # first line (negative: hanging)
    before: int = 0
    after: int = 0
    line_percent: int | None = None
    heading: int = 0  # outline level 1..: 0 for body text
    list: ListInfo | None = None
    page_break: bool = False
    kind: str = "normal"  # normal | code | quote | caption
    quote: int = 0  # block quote depth (kind == "quote")

    def text(self) -> str:
        """The plain text (links, images and notes contribute their text or nothing)."""
        return inline_text(self.inlines)


@dataclass
class Cell:
    blocks: list["Block"] = field(default_factory=list)
    row: int = 0
    col: int = 0
    rowspan: int = 1
    colspan: int = 1
    header: bool = False
    borders: dict[str, tuple[str, float, str]] | None = None  # side -> (type, width mm, color); None: not known
    fill: str | None = None
    valign: str | None = None  # TOP | CENTER | BOTTOM
    width: int | None = None  # HWPUNIT


@dataclass
class Table:
    rows: int
    cols: int
    cells: list[Cell] = field(default_factory=list)
    caption: list["Para"] = field(default_factory=list)
    header_rows: int = 0
    border: bool = True  # the table has visible lines at all
    width: int | None = None

    def grid(self) -> list[list[Cell | None]]:
        """rows x cols; the top-left slot of a merged cell holds it, the slots it covers hold ``None``."""
        out: list[list[Cell | None]] = [[None] * self.cols for _ in range(self.rows)]
        for c in self.cells:
            if 0 <= c.row < self.rows and 0 <= c.col < self.cols:
                out[c.row][c.col] = c
        return out


@dataclass
class Box:
    """A text box or similar drawing object with text: its paragraphs, shown where the object is anchored."""

    blocks: list["Block"] = field(default_factory=list)
    what: str = "text box"


Block = Union[Para, Table, Box]


@dataclass
class Note:
    number: int
    blocks: list[Block] = field(default_factory=list)
    kind: str = "footnote"  # footnote | endnote


@dataclass
class Doc:
    blocks: list[Block] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    headers: list[Block] = field(default_factory=list)
    footers: list[Block] = field(default_factory=list)
    title: str = ""
    base_size: float = 10.0  # pt, of the body text
    base_face: str = ""
    skipped: list[str] = field(default_factory=list)  # kinds of objects that could not be written (shapes, charts ...)
    warnings: list[str] = field(default_factory=list)  # what the reader should be told was left out or changed


def inline_text(inlines: list[Inline]) -> str:
    out: list[str] = []
    for it in inlines:
        if isinstance(it, Text):
            out.append(it.text)
        elif isinstance(it, Br):
            out.append("\n")
        elif isinstance(it, Link):
            out.append(inline_text(it.children))
        elif isinstance(it, Equation):
            out.append(it.script)
        elif isinstance(it, Ruby):
            out.append(it.base)
    return "".join(out)


def block_text(blocks: list[Block], sep: str = "\n") -> str:
    """Plain text of blocks (tables as tab separated rows)."""
    lines: list[str] = []
    for b in blocks:
        if isinstance(b, Para):
            lines.append(b.text())
        elif isinstance(b, Box):
            lines.append(block_text(b.blocks, sep))
        else:
            for row in b.grid():
                lines.append("\t".join(block_text(c.blocks, " ").replace("\n", " ") if c else "" for c in row))
    return sep.join(lines)


def merge_runs(inlines: list[Inline]) -> list[Inline]:
    """Neighbouring text runs of equal style joined (links are merged inside as well)."""
    out: list[Inline] = []
    for it in inlines:
        if isinstance(it, Text):
            if not it.text:
                continue
            if out and isinstance(out[-1], Text) and out[-1].style == it.style:
                out[-1] = Text(out[-1].text + it.text, it.style)
                continue
        elif isinstance(it, Link):
            it = Link(it.target, merge_runs(it.children))
        out.append(it)
    return out
