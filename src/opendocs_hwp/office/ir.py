"""A small neutral document model between HWPX and the Office formats.

HWPX -> ``Doc`` (``from_hwpx``) -> DOCX / ODT (``export``), and DOCX / ODT -> ``Doc`` (``importers``) -> HWPX
(``to_hwpx``). Lengths are HWPUNIT (1/7200 inch) unless a name says otherwise; font sizes are points. A format field
that is ``None`` means "not set here" (inherited from the style), which is what lets paragraphs and runs carry only
what differs from their style.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, replace
from typing import Optional, Union

HU_PER_INCH = 7200
HU_PER_PT = 100


def hu_to_twips(v: int) -> int:
    return round(v / 5)


def hu_to_emu(v: int) -> int:
    return round(v * 127)


def hu_to_cm(v: int) -> float:
    return v / HU_PER_INCH * 2.54


def twips_to_hu(v: float) -> int:
    return round(v * 5)


def emu_to_hu(v: float) -> int:
    return round(v / 127)


def cm_to_hu(v: float) -> int:
    return round(v / 2.54 * HU_PER_INCH)


def pt_to_hu(v: float) -> int:
    return round(v * HU_PER_PT)


class _Fmt:
    """Dataclass mixin: all fields optional."""

    def diff(self, base: "_Fmt | None"):
        """The fields of ``self`` that differ from ``base`` (others become None)."""
        if base is None:
            return replace(self)
        return type(self)(**{f.name: (getattr(self, f.name) if getattr(self, f.name) != getattr(base, f.name) else None)
                             for f in fields(self)})

    def over(self, top: "_Fmt | None"):
        """``self`` with the set fields of ``top`` on top."""
        if top is None:
            return replace(self)
        return type(self)(**{f.name: (getattr(top, f.name) if getattr(top, f.name) is not None else getattr(self, f.name))
                             for f in fields(self)})

    def empty(self) -> bool:
        return all(getattr(self, f.name) is None for f in fields(self))


@dataclass
class CharFmt(_Fmt):
    ea: Optional[str] = None  # East-Asian (Hangul) font face
    latin: Optional[str] = None
    size: Optional[float] = None  # pt
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[str] = None  # none | single | double | dash | dot
    strike: Optional[bool] = None
    color: Optional[str] = None  # #RRGGBB
    shade: Optional[str] = None  # background (highlight) #RRGGBB, "none" clears
    vert: Optional[str] = None  # super | sub | base
    spacing: Optional[float] = None  # pt added after each character


@dataclass
class ParaFmt(_Fmt):
    align: Optional[str] = None  # left | right | center | justify | distribute
    first: Optional[int] = None  # first-line indent (negative = hanging)
    left: Optional[int] = None
    right: Optional[int] = None
    before: Optional[int] = None
    after: Optional[int] = None
    line_kind: Optional[str] = None  # percent | fixed | atleast
    line: Optional[int] = None  # percent, or HWPUNIT for fixed/atleast
    keep_next: Optional[bool] = None
    keep_lines: Optional[bool] = None
    widow: Optional[bool] = None
    break_before: Optional[str] = None  # page | column
    suppress_ln: Optional[bool] = None  # 줄 번호에서 제외


# -- inline items ---------------------------------------------------------------------------------------------------


@dataclass
class Text:
    text: str
    fmt: CharFmt = field(default_factory=CharFmt)


@dataclass
class Tab:
    fmt: CharFmt = field(default_factory=CharFmt)


@dataclass
class Br:
    kind: str = "line"  # line | page | column
    fmt: CharFmt = field(default_factory=CharFmt)


@dataclass
class Image:
    data: bytes
    ext: str  # png | jpg | gif | bmp
    w: int
    h: int
    inline: bool = True
    #: floating placement: {"h_rel": column|page|margin, "h_align": left|center|right|None, "h_off": hu,
    #:                      "v_rel": paragraph|page|margin, "v_align": top|center|bottom|None, "v_off": hu,
    #:                      "wrap": square|topbottom|behind|front|none}
    anchor: Optional[dict] = None
    alt: str = ""


@dataclass
class Note:
    kind: str  # footnote | endnote
    blocks: list = field(default_factory=list)


@dataclass
class NoteRef:
    """The automatic note number at the start of a note's first paragraph."""


@dataclass
class PageField:
    kind: str = "page"  # page | pages
    num_format: str = "decimal"  # decimal | upperRoman | lowerRoman | upperLetter | lowerLetter
    fmt: CharFmt = field(default_factory=CharFmt)


@dataclass
class Link:
    target: str  # a URL, "mailto:...", or "#bookmark"
    children: list = field(default_factory=list)


@dataclass
class Bookmark:
    name: str


@dataclass
class Ruby:
    """덧말: ``base`` with the small ``text`` above it (Word and ODF ruby)."""

    base: str
    text: str
    fmt: CharFmt = field(default_factory=CharFmt)


@dataclass
class CommentStart:
    """A 메모 (Word comment, ODF annotation): its range begins here and runs to the ``CommentEnd`` of the same id."""

    id: int
    author: str = ""
    date: str = ""  # local time, "YYYY-MM-DD HH:MM[:SS]" or ""
    blocks: list = field(default_factory=list)


@dataclass
class CommentEnd:
    id: int


Inline = Union[Text, Tab, Br, Image, Note, NoteRef, PageField, Link, Bookmark, CommentStart, CommentEnd, Ruby]


# -- blocks ---------------------------------------------------------------------------------------------------------


@dataclass
class Paragraph:
    style: Optional[str] = None  # Style.id
    fmt: ParaFmt = field(default_factory=ParaFmt)
    inlines: list = field(default_factory=list)
    list_id: Optional[str] = None
    list_level: int = 0
    outline: Optional[int] = None  # heading level 1..9


@dataclass
class Border:
    kind: str = "none"  # none | single | dashed | dotted | double
    width: float = 0.0  # pt
    color: str = "#000000"


@dataclass
class Cell:
    blocks: list = field(default_factory=list)
    col: int = 0
    row: int = 0
    colspan: int = 1
    rowspan: int = 1
    width: int = 0
    valign: str = "top"  # top | center | bottom
    borders: dict = field(default_factory=dict)  # left/right/top/bottom -> Border
    fill: Optional[str] = None
    margins: Optional[tuple] = None  # left, right, top, bottom (HWPUNIT)


@dataclass
class Row:
    cells: list = field(default_factory=list)
    height: Optional[int] = None
    header: bool = False


@dataclass
class Table:
    cols: list = field(default_factory=list)  # column widths
    rows: list = field(default_factory=list)
    align: Optional[str] = None  # left | center | right
    inline: bool = False


Block = Union[Paragraph, Table]


# -- styles, lists, sections ----------------------------------------------------------------------------------------


@dataclass
class Style:
    id: str
    name: str
    kind: str = "para"  # para | char
    para: ParaFmt = field(default_factory=ParaFmt)
    char: CharFmt = field(default_factory=CharFmt)
    outline: Optional[int] = None
    next: Optional[str] = None
    builtin: Optional[str] = None  # Normal | Heading 1 ... | Header | Footer


@dataclass
class ListLevel:
    fmt: str = "decimal"  # decimal upperRoman lowerRoman upperLetter lowerLetter ganada chosung circled bullet none
    text: str = "%1."  # %1..%9 placeholders (bullet: the bullet character)
    start: int = 1
    left: Optional[int] = None  # HWPUNIT, only used when a paragraph says nothing
    hanging: Optional[int] = None


@dataclass
class ListDef:
    id: str
    levels: list = field(default_factory=list)  # up to 9 (10 for HWPX outlines, cut at 9 by the writers)


@dataclass
class Page:
    width: int = 59528
    height: int = 84188
    landscape: bool = False  # width/height are the real (already rotated) paper size
    left: int = 8504
    right: int = 8504
    top: int = 5668  # page edge to the header area (한글's 위쪽 여백)
    bottom: int = 4252
    header: int = 4252  # height of the header area (한글's 머리말 여백)
    footer: int = 4252
    gutter: int = 0


@dataclass
class Section:
    page: Page = field(default_factory=Page)
    blocks: list = field(default_factory=list)
    headers: dict = field(default_factory=dict)  # default | even | first -> list of blocks
    footers: dict = field(default_factory=dict)
    even_odd: bool = False
    columns: int = 1
    column_gap: int = 0
    page_start: Optional[int] = None
    line_numbers: Optional[dict] = None  # 줄 번호: restart (page|section|continuous), count_by, distance (HWPUNIT), start
    title_page: bool = False  # the first page has its own header/footer: headers["first"], footers["first"], or none


@dataclass
class Doc:
    sections: list = field(default_factory=list)
    styles: dict = field(default_factory=dict)  # id -> Style (insertion order = order in the file)
    lists: dict = field(default_factory=dict)  # id -> ListDef
    meta: dict = field(default_factory=dict)  # title creator subject description keywords
    warnings: list = field(default_factory=list)
    default_style: Optional[str] = None  # the style paragraphs get without one
    default_char: CharFmt = field(default_factory=CharFmt)

    def warn(self, msg: str) -> None:
        if msg not in self.warnings and len(self.warnings) < 200:
            self.warnings.append(msg)


#: the most characters a 덧말 (and its 본말) holds (app/textobj.py TEXT_MAX)
RUBY_MAX = 200


def ruby_or_text(base: str, text: str, fmt: CharFmt) -> list:
    """The inline items for ruby: a 덧말 when 한글 can hold it, else the base text (and the small one in brackets)."""
    base, text = ("".join(c for c in s if c >= " " and c != "\x7f") for s in (base, text))
    if base and text and len(base) <= RUBY_MAX and len(text) <= RUBY_MAX:
        return [Ruby(base, text, fmt)]
    plain = f"{base}({text})" if base and text else base or text
    return [Text(plain, fmt)] if plain else []


def walk_inlines(inlines: list):
    """Every inline item, links flattened (not notes' content)."""
    for it in inlines:
        yield it
        if isinstance(it, Link):
            yield from walk_inlines(it.children)
