"""``Contents/sectionN.xml``: paragraphs, runs, inline objects and the section definition.

Structure Hancom expects (observed in files saved by 한글)::

    <hs:sec>
      <hp:p paraPrIDRef styleIDRef ...>          first paragraph of the section
        <hp:run charPrIDRef>
          <hp:secPr>...</hp:secPr>                page size, margins, notes
          <hp:ctrl><hp:colPr .../></hp:ctrl>      single column
          <hp:ctrl><hp:header>...</hp:ctrl>       optional header/footer/page number
        </hp:run>
        <hp:run charPrIDRef><hp:t>text</hp:t></hp:run>
      </hp:p>
      <hp:p>...</hp:p>
    </hs:sec>

A run holds text (``hp:t`` with inline ``hp:tab``/``hp:lineBreak``) and
objects (``hp:tbl``, ``hp:pic``, ``hp:ctrl``) as siblings of ``hp:t``.

We never write ``hp:linesegarray`` (the cached line layout). It is optional
and 한글 recomputes the layout when it is missing; writing a stale or guessed
one is what breaks line wrapping.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, Union

from .namespaces import root_namespace_attrs
from .xmlwriter import Element

# A4 portrait and the default margins of a blank 한글 document (HWPUNIT).
A4_WIDTH = 59528
A4_HEIGHT = 84188


class WriteContext:
    """Per-save state: object ids, z-order and note numbers in document order."""

    def __init__(self) -> None:
        self._next_id = 1_000_000_001
        self._next_z = 0
        self.footnotes = 0
        self.endnotes = 0

    def new_id(self) -> int:
        value = self._next_id
        self._next_id += 1
        return value

    def new_z(self) -> int:
        value = self._next_z
        self._next_z += 1
        return value


class InlineObject(Protocol):
    """Something that sits in a run next to ``hp:t`` (table, picture, note...)."""

    def to_element(self, ctx: WriteContext) -> Element: ...


@dataclass
class PageSetup:
    """용지 설정. All lengths in HWPUNIT (see :mod:`opendocs_hwp.units`)."""

    width: int = A4_WIDTH
    height: int = A4_HEIGHT
    landscape: bool = False
    margin_left: int = 8504  # 30 mm
    margin_right: int = 8504  # 30 mm
    margin_top: int = 5668  # 20 mm
    margin_bottom: int = 4252  # 15 mm
    margin_header: int = 4252  # 15 mm
    margin_footer: int = 4252  # 15 mm
    margin_gutter: int = 0
    gutter_type: str = "LEFT_ONLY"

    @property
    def text_width(self) -> int:
        paper = self.height if self.landscape else self.width
        return paper - self.margin_left - self.margin_right - self.margin_gutter


@dataclass(frozen=True)
class Tab:
    """Inline tab. Its width is layout output that 한글 recomputes, so we omit it."""

    def to_element(self) -> Element:
        return Element("hp:tab")


@dataclass(frozen=True)
class LineBreak:
    """Soft line break inside a paragraph (Shift+Enter)."""

    def to_element(self) -> Element:
        return Element("hp:lineBreak")


@dataclass(frozen=True)
class AutoNumber:
    """Auto number inside text: page number in a header/footer, note numbers."""

    num_type: str = "PAGE"  # PAGE | FOOTNOTE | ENDNOTE | TOTAL_PAGE | ...
    number: int = 1
    format: str = "DIGIT"
    suffix: str = ""

    def to_element(self, ctx: WriteContext | None = None) -> Element:
        return Element(
            "hp:ctrl",
            children=[
                Element(
                    "hp:autoNum",
                    {"num": self.number, "numType": self.num_type},
                    [
                        Element(
                            "hp:autoNumFormat",
                            {
                                "type": self.format,
                                "userChar": "",
                                "prefixChar": "",
                                "suffixChar": self.suffix,
                                "supscript": 0,
                            },
                        )
                    ],
                )
            ],
        )


TextItem = Union[str, Tab, LineBreak]
RunItem = Union[str, Tab, LineBreak, InlineObject]


def split_inline(text: str) -> list[TextItem]:
    """Turn ``\\t`` into :class:`Tab` and ``\\n`` into :class:`LineBreak`."""
    out: list[TextItem] = []
    buf: list[str] = []
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for ch in text:
        if ch == "\t" or ch == "\n":
            if buf:
                out.append("".join(buf))
                buf = []
            out.append(Tab() if ch == "\t" else LineBreak())
        else:
            buf.append(ch)
    if buf:
        out.append("".join(buf))
    return out


def _is_text_item(item: object) -> bool:
    return isinstance(item, (str, Tab, LineBreak))


# Objects after which Hancom closes the run with an empty <hp:t/>.
_TRAILING_EMPTY_T = {"hp:tbl", "hp:pic"}


@dataclass
class RunNode:
    char_pr_id: int
    content: list = field(default_factory=list)  # list[RunItem]

    @property
    def text(self) -> str:
        parts = []
        for item in self.content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, Tab):
                parts.append("\t")
            elif isinstance(item, LineBreak):
                parts.append("\n")
        return "".join(parts)

    def to_element(self, ctx: WriteContext) -> Element:
        run = Element("hp:run", {"charPrIDRef": self.char_pr_id})
        pending: list = []
        last_tag = None
        for item in self.content:
            if _is_text_item(item):
                pending.append(item if isinstance(item, str) else item.to_element())
                continue
            if pending:
                run.sub("hp:t", children=pending)
                pending = []
            element = item.to_element(ctx)
            run.append(element)
            last_tag = element.tag
        if pending:
            run.sub("hp:t", children=pending)
        elif last_tag in _TRAILING_EMPTY_T:
            run.sub("hp:t")
        return run


@dataclass
class ParagraphNode:
    para_pr_id: int = 0
    style_id: int = 0
    char_pr_id: int = 0  # used for the (empty) run when there is no content
    page_break: bool = False
    column_break: bool = False
    runs: list[RunNode] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    def to_element(self, ctx: WriteContext, leading_controls: list[Element] | None = None) -> Element:
        p = Element(
            "hp:p",
            {
                "id": 0,
                "paraPrIDRef": self.para_pr_id,
                "styleIDRef": self.style_id,
                "pageBreak": self.page_break,
                "columnBreak": self.column_break,
                "merged": False,
            },
        )
        runs = [r for r in self.runs if r.content] or [RunNode(self.char_pr_id)]
        if leading_controls:
            # Section/column definitions (and header/footer) live in a leading
            # run that uses the same charPr as the first content run.
            p.sub("hp:run", {"charPrIDRef": runs[0].char_pr_id}, leading_controls)
            if not runs[0].content:
                # Hancom writes "<hp:t/>" for the empty run after secPr.
                p.sub("hp:run", {"charPrIDRef": runs[0].char_pr_id}, [Element("hp:t")])
                return p
        for run in runs:
            p.append(run.to_element(ctx))
        return p


def sub_list(
    paragraphs: list[ParagraphNode],
    ctx: WriteContext,
    *,
    vertical_align: str = "TOP",
    text_width: int = 0,
    text_height: int = 0,
) -> Element:
    """``hp:subList``: the paragraph list inside cells, headers, notes."""
    element = Element(
        "hp:subList",
        {
            "id": "",
            "textDirection": "HORIZONTAL",
            "lineWrap": "BREAK",
            "vertAlign": vertical_align,
            "linkListIDRef": 0,
            "linkListNextIDRef": 0,
            "textWidth": text_width,
            "textHeight": text_height,
            "hasTextRef": 0,
            "hasNumRef": 0,
        },
    )
    for para in paragraphs or [ParagraphNode()]:
        element.append(para.to_element(ctx))
    return element


@dataclass
class CaptionNode:
    """``hp:caption`` of a table or picture."""

    side: str = "BOTTOM"  # LEFT | RIGHT | TOP | BOTTOM
    width: int = 8504  # used when the caption is beside the object
    gap: int = 850
    paragraphs: list[ParagraphNode] = field(default_factory=list)

    def to_element(self, ctx: WriteContext, object_width: int) -> Element:
        last = self.width if self.side in ("LEFT", "RIGHT") else object_width
        caption = Element("hp:caption", {"side": self.side, "fullSz": 0, "width": self.width, "gap": self.gap,
                                         "lastWidth": last})
        caption.append(sub_list(self.paragraphs, ctx))
        return caption


@dataclass
class HiddenCommentNode:
    """숨은 설명: a paragraph list anchored in a run, not shown on the page."""

    paragraphs: list[ParagraphNode] = field(default_factory=list)

    def to_element(self, ctx: WriteContext) -> Element:
        return Element("hp:ctrl", children=[Element("hp:hiddenComment", children=[sub_list(self.paragraphs, ctx)])])


@dataclass
class HeaderFooterNode:
    """머리말 (``kind="header"``) or 꼬리말 (``kind="footer"``) of a section."""

    kind: str  # header | footer
    page_type: str = "BOTH"  # BOTH | EVEN | ODD
    paragraphs: list[ParagraphNode] = field(default_factory=list)

    def to_element(self, ctx: WriteContext, page: PageSetup) -> Element:
        is_header = self.kind == "header"
        body = Element("hp:header" if is_header else "hp:footer", {"id": ctx.new_id(), "applyPageType": self.page_type})
        body.append(
            sub_list(
                self.paragraphs,
                ctx,
                vertical_align="TOP" if is_header else "BOTTOM",
                text_width=page.text_width,
                text_height=page.margin_header if is_header else page.margin_footer,
            )
        )
        return Element("hp:ctrl", children=[body])


PAGE_NUMBER_POSITIONS = (
    "NONE",
    "TOP_LEFT",
    "TOP_CENTER",
    "TOP_RIGHT",
    "BOTTOM_LEFT",
    "BOTTOM_CENTER",
    "BOTTOM_RIGHT",
    "OUTSIDE_TOP",
    "OUTSIDE_BOTTOM",
    "INSIDE_TOP",
    "INSIDE_BOTTOM",
)


@dataclass(frozen=True)
class PageNumber:
    """쪽 번호 매기기 (the ``hp:pageNum`` control, as 한글 writes it)."""

    position: str = "BOTTOM_CENTER"
    format: str = "DIGIT"  # DIGIT | ROMAN_CAPITAL | ROMAN_SMALL | HANGUL_SYLLABLE | ...
    side_char: str = "-"  # drawn on both sides: "- 1 -"; "" for none

    def to_element(self) -> Element:
        return Element(
            "hp:ctrl",
            children=[
                Element("hp:pageNum", {"pos": self.position, "formatType": self.format, "sideChar": self.side_char})
            ],
        )


def _note_pr(tag: str, *, note_line_length: int, between_notes: int, place: str) -> Element:
    return Element(
        tag,
        children=[
            Element(
                "hp:autoNumFormat",
                {"type": "DIGIT", "userChar": "", "prefixChar": "", "suffixChar": ")", "supscript": 0},
            ),
            Element("hp:noteLine", {"length": note_line_length, "type": "SOLID", "width": "0.12 mm", "color": "#000000"}),
            Element("hp:noteSpacing", {"betweenNotes": between_notes, "belowLine": 567, "aboveLine": 850}),
            Element("hp:numbering", {"type": "CONTINUOUS", "newNum": 1}),
            Element("hp:placement", {"place": place, "beneathText": 0}),
        ],
    )


def _page_border_fill(kind: str) -> Element:
    return Element(
        "hp:pageBorderFill",
        {
            "type": kind,
            "borderFillIDRef": 1,
            "textBorder": "PAPER",
            "headerInside": 0,
            "footerInside": 0,
            "fillArea": "PAPER",
        },
        [Element("hp:offset", {"left": 1417, "right": 1417, "top": 1417, "bottom": 1417})],
    )


def section_controls(page: PageSetup, *, outline_numbering_id: int = 1) -> list[Element]:
    """``hp:secPr`` + single-column ``hp:colPr`` for the first paragraph."""
    sec_pr = Element(
        "hp:secPr",
        {
            "id": "",
            "textDirection": "HORIZONTAL",
            "spaceColumns": 1134,
            "tabStop": 8000,
            "tabStopVal": 4000,
            "tabStopUnit": "HWPUNIT",
            "outlineShapeIDRef": outline_numbering_id,
            "memoShapeIDRef": 0,
            "textVerticalWidthHead": 0,
            "masterPageCnt": 0,
        },
    )
    sec_pr.sub("hp:grid", {"lineGrid": 0, "charGrid": 0, "wonggojiFormat": 0})
    sec_pr.sub("hp:startNum", {"pageStartsOn": "BOTH", "page": 0, "pic": 0, "tbl": 0, "equation": 0})
    sec_pr.sub(
        "hp:visibility",
        {
            "hideFirstHeader": 0,
            "hideFirstFooter": 0,
            "hideFirstMasterPage": 0,
            "border": "SHOW_ALL",
            "fill": "SHOW_ALL",
            "hideFirstPageNum": 0,
            "hideFirstEmptyLine": 0,
            "showLineNumber": 0,
        },
    )
    sec_pr.sub("hp:lineNumberShape", {"restartType": 0, "countBy": 0, "distance": 0, "startNumber": 0})
    # 한글 stores the paper size as-is and flags the orientation:
    # WIDELY = portrait (세로), NARROWLY = landscape (가로).
    page_pr = sec_pr.sub(
        "hp:pagePr",
        {
            "landscape": "NARROWLY" if page.landscape else "WIDELY",
            "width": page.width,
            "height": page.height,
            "gutterType": page.gutter_type,
        },
    )
    page_pr.sub(
        "hp:margin",
        {
            "header": page.margin_header,
            "footer": page.margin_footer,
            "gutter": page.margin_gutter,
            "left": page.margin_left,
            "right": page.margin_right,
            "top": page.margin_top,
            "bottom": page.margin_bottom,
        },
    )
    sec_pr.append(_note_pr("hp:footNotePr", note_line_length=-1, between_notes=283, place="EACH_COLUMN"))
    sec_pr.append(_note_pr("hp:endNotePr", note_line_length=14692344, between_notes=0, place="END_OF_DOCUMENT"))
    for kind in ("BOTH", "EVEN", "ODD"):
        sec_pr.append(_page_border_fill(kind))

    col_ctrl = Element(
        "hp:ctrl",
        children=[
            Element(
                "hp:colPr",
                {"id": "", "type": "NEWSPAPER", "layout": "LEFT", "colCount": 1, "sameSz": 1, "sameGap": 0},
            )
        ],
    )
    return [sec_pr, col_ctrl]


@dataclass
class SectionNode:
    page: PageSetup = field(default_factory=PageSetup)
    paragraphs: list[ParagraphNode] = field(default_factory=list)
    headers: list[HeaderFooterNode] = field(default_factory=list)  # headers and footers
    page_number: PageNumber | None = None
    hide_first: bool = False  # 첫 쪽에만 머리말·꼬리말 감추기

    def to_element(self, ctx: WriteContext) -> Element:
        root = Element("hs:sec", root_namespace_attrs())
        paragraphs = self.paragraphs or [ParagraphNode()]
        for index, para in enumerate(paragraphs):
            controls = None
            if index == 0:
                controls = section_controls(self.page)
                if self.hide_first:
                    visibility = next(c for c in controls[0].children if c.tag == "hp:visibility")
                    visibility.attrs.update(hideFirstHeader=1, hideFirstFooter=1)
                controls.extend(h.to_element(ctx, self.page) for h in self.headers)
                if self.page_number is not None:
                    controls.append(self.page_number.to_element())
            root.append(para.to_element(ctx, controls))
        return root

    def text_lines(self) -> list[str]:
        return [p.text for p in self.paragraphs]
