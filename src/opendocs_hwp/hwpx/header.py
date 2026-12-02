"""``Contents/header.xml``: the document-wide property tables (refList).

Body XML never stores formatting inline. Every run points at a ``charPr`` by
id, every paragraph at a ``paraPr`` and a ``style``, and so on. This module
models those tables as immutable dataclasses so identical properties can be
de-duplicated and ids are assigned in one place.

Id conventions observed in Hancom output:

* 0-based: charPr, paraPr, tabPr, style, font (per language)
* 1-based: borderFill, numbering, bullet

Default values reproduce the property set of a blank document saved by
Hancom 한글 (fonts 함초롬바탕/함초롬돋움, 10pt, 160% line spacing, 23 styles).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .namespaces import HP10, HWPUNITCHAR, root_namespace_attrs
from .xmlwriter import Element

LANGS: tuple[str, ...] = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")
LANG_ATTRS: tuple[str, ...] = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")

# Hancom uses u32::MAX as "not set / inherit" in id references.
UNSET_ID = 4294967295

# Header format version we emit. 1.4 is what 한글 2020 writes; 한글 2024
# writes 1.5 and adds attributes (e.g. paraPr@textDir) that we omit.
HEADER_VERSION = "1.4"

PerLang = tuple  # 7 ints, one per entry in LANGS


def per_lang(value: int) -> PerLang:
    return (value,) * len(LANGS)


def _lang_attrs(values: Sequence[int]) -> dict[str, int]:
    if len(values) != len(LANG_ATTRS):
        raise ValueError(f"expected {len(LANG_ATTRS)} per-language values, got {len(values)}")
    return dict(zip(LANG_ATTRS, values))


# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class FontTypeInfo:
    """PANOSE-like classification. Optional; Hancom omits it for some fonts."""

    family_type: str = "FCAT_GOTHIC"
    weight: int = 6
    proportion: int = 4
    contrast: int = 0
    stroke_variation: int = 1
    arm_style: int = 1
    letterform: int = 1
    midline: int = 1
    x_height: int = 1

    def to_element(self) -> Element:
        return Element(
            "hh:typeInfo",
            {
                "familyType": self.family_type,
                "weight": self.weight,
                "proportion": self.proportion,
                "contrast": self.contrast,
                "strokeVariation": self.stroke_variation,
                "armStyle": self.arm_style,
                "letterform": self.letterform,
                "midline": self.midline,
                "xHeight": self.x_height,
            },
        )


@dataclass(frozen=True)
class Font:
    face: str
    type: str = "TTF"  # TTF | HFT (Hancom font)
    is_embedded: bool = False
    type_info: FontTypeInfo | None = None

    def to_element(self, font_id: int) -> Element:
        el = Element(
            "hh:font",
            {"id": font_id, "face": self.face, "type": self.type, "isEmbedded": self.is_embedded},
        )
        if self.type_info is not None:
            el.append(self.type_info.to_element())
        return el


# --------------------------------------------------------------------------
# Border / fill
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class BorderLine:
    type: str = "NONE"  # NONE | SOLID | DASH | DOT | DOUBLE_SLIM | ...
    width: str = "0.1 mm"
    color: str = "#000000"

    def to_element(self, tag: str) -> Element:
        return Element(tag, {"type": self.type, "width": self.width, "color": self.color})


@dataclass(frozen=True)
class SlashLine:
    type: str = "NONE"
    crooked: bool = False
    is_counter: bool = False

    def to_element(self, tag: str) -> Element:
        # "Crooked" really is capitalised in Hancom output.
        return Element(tag, {"type": self.type, "Crooked": self.crooked, "isCounter": self.is_counter})


@dataclass(frozen=True)
class WinBrush:
    face_color: str = "none"
    hatch_color: str = "#999999"
    alpha: int = 0

    def to_element(self) -> Element:
        return Element(
            "hc:fillBrush",
            children=[
                Element(
                    "hc:winBrush",
                    {"faceColor": self.face_color, "hatchColor": self.hatch_color, "alpha": self.alpha},
                )
            ],
        )


@dataclass(frozen=True)
class BorderFill:
    three_d: bool = False
    shadow: bool = False
    center_line: str = "NONE"
    break_cell_separate_line: bool = False
    slash: SlashLine = SlashLine()
    back_slash: SlashLine = SlashLine()
    left: BorderLine = BorderLine()
    right: BorderLine = BorderLine()
    top: BorderLine = BorderLine()
    bottom: BorderLine = BorderLine()
    diagonal: BorderLine = BorderLine(type="SOLID")
    fill: WinBrush | None = None

    @classmethod
    def box(cls, *, width: str = "0.12 mm", color: str = "#000000", fill: str | None = None) -> "BorderFill":
        """Solid lines on all four sides (a 한글 table cell), optional background."""
        line = BorderLine("SOLID", width, color)
        brush = WinBrush(face_color=fill, hatch_color="#999999", alpha=0) if fill else None
        return cls(left=line, right=line, top=line, bottom=line, diagonal=BorderLine("SOLID", "0.1 mm", "#000000"),
                   fill=brush)

    def to_element(self, border_fill_id: int) -> Element:
        el = Element(
            "hh:borderFill",
            {
                "id": border_fill_id,
                "threeD": self.three_d,
                "shadow": self.shadow,
                "centerLine": self.center_line,
                "breakCellSeparateLine": self.break_cell_separate_line,
            },
        )
        el.append(self.slash.to_element("hh:slash"))
        el.append(self.back_slash.to_element("hh:backSlash"))
        el.append(self.left.to_element("hh:leftBorder"))
        el.append(self.right.to_element("hh:rightBorder"))
        el.append(self.top.to_element("hh:topBorder"))
        el.append(self.bottom.to_element("hh:bottomBorder"))
        el.append(self.diagonal.to_element("hh:diagonal"))
        if self.fill is not None:
            el.append(self.fill.to_element())
        return el


# --------------------------------------------------------------------------
# Character properties
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Underline:
    type: str = "NONE"  # NONE | BOTTOM | CENTER | TOP
    shape: str = "SOLID"
    color: str = "#000000"


@dataclass(frozen=True)
class Strikeout:
    shape: str = "NONE"  # NONE | SOLID | ...
    color: str = "#000000"


@dataclass(frozen=True)
class CharShadow:
    type: str = "NONE"
    color: str = "#C0C0C0"
    offset_x: int = 10
    offset_y: int = 10


@dataclass(frozen=True)
class CharPr:
    """글자 모양. ``height`` is the font size in HWPUNIT (1000 = 10pt)."""

    height: int = 1000
    text_color: str = "#000000"
    shade_color: str = "none"
    use_font_space: bool = False
    use_kerning: bool = False
    sym_mark: str = "NONE"
    border_fill_id: int = 2
    font_ref: PerLang = per_lang(0)
    ratio: PerLang = per_lang(100)
    spacing: PerLang = per_lang(0)
    rel_sz: PerLang = per_lang(100)
    offset: PerLang = per_lang(0)
    italic: bool = False
    bold: bool = False
    underline: Underline = Underline()
    strikeout: Strikeout = Strikeout()
    outline: str = "NONE"
    shadow: CharShadow = CharShadow()
    emboss: bool = False
    engrave: bool = False
    supscript: bool = False
    subscript: bool = False

    def to_element(self, char_pr_id: int) -> Element:
        el = Element(
            "hh:charPr",
            {
                "id": char_pr_id,
                "height": self.height,
                "textColor": self.text_color,
                "shadeColor": self.shade_color,
                "useFontSpace": self.use_font_space,
                "useKerning": self.use_kerning,
                "symMark": self.sym_mark,
                "borderFillIDRef": self.border_fill_id,
            },
        )
        # Child order follows Hancom output (and the OWPML schema).
        el.sub("hh:fontRef", _lang_attrs(self.font_ref))
        el.sub("hh:ratio", _lang_attrs(self.ratio))
        el.sub("hh:spacing", _lang_attrs(self.spacing))
        el.sub("hh:relSz", _lang_attrs(self.rel_sz))
        el.sub("hh:offset", _lang_attrs(self.offset))
        if self.italic:
            el.sub("hh:italic")
        if self.bold:
            el.sub("hh:bold")
        el.sub("hh:underline", {"type": self.underline.type, "shape": self.underline.shape, "color": self.underline.color})
        el.sub("hh:strikeout", {"shape": self.strikeout.shape, "color": self.strikeout.color})
        el.sub("hh:outline", {"type": self.outline})
        el.sub(
            "hh:shadow",
            {
                "type": self.shadow.type,
                "color": self.shadow.color,
                "offsetX": self.shadow.offset_x,
                "offsetY": self.shadow.offset_y,
            },
        )
        if self.emboss:
            el.sub("hh:emboss")
        if self.engrave:
            el.sub("hh:engrave")
        if self.supscript:
            el.sub("hh:supscript")
        if self.subscript:
            el.sub("hh:subscript")
        return el


# --------------------------------------------------------------------------
# Tabs, numbering
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class TabPr:
    auto_tab_left: bool = False
    auto_tab_right: bool = False

    def to_element(self, tab_pr_id: int) -> Element:
        return Element(
            "hh:tabPr",
            {"id": tab_pr_id, "autoTabLeft": self.auto_tab_left, "autoTabRight": self.auto_tab_right},
        )


@dataclass(frozen=True)
class ParaHead:
    level: int
    num_format: str
    text: str | None
    checkable: bool = False
    start: int | None = 1  # bullets omit the attribute
    align: str = "LEFT"
    use_inst_width: bool = True
    auto_indent: bool = True
    width_adjust: int = 0
    text_offset_type: str = "PERCENT"
    text_offset: int = 50
    char_pr_id: int = UNSET_ID

    def to_element(self) -> Element:
        return Element(
            "hh:paraHead",
            {
                "start": self.start,
                "level": self.level,
                "align": self.align,
                "useInstWidth": self.use_inst_width,
                "autoIndent": self.auto_indent,
                "widthAdjust": self.width_adjust,
                "textOffsetType": self.text_offset_type,
                "textOffset": self.text_offset,
                "numFormat": self.num_format,
                "charPrIDRef": self.char_pr_id,
                "checkable": self.checkable,
            },
            [self.text] if self.text else [],
        )


# 개요 번호 (outline numbering) of a blank Hancom document: 1. 가. 1) 가) (1) (가) ① ㉮ ...
DEFAULT_OUTLINE_HEADS: tuple[ParaHead, ...] = (
    ParaHead(1, "DIGIT", "^1."),
    ParaHead(2, "HANGUL_SYLLABLE", "^2."),
    ParaHead(3, "DIGIT", "^3)"),
    ParaHead(4, "HANGUL_SYLLABLE", "^4)"),
    ParaHead(5, "DIGIT", "(^5)"),
    ParaHead(6, "HANGUL_SYLLABLE", "(^6)"),
    ParaHead(7, "CIRCLED_DIGIT", "^7", checkable=True),
    ParaHead(8, "CIRCLED_HANGUL_SYLLABLE", "^8", checkable=True),
    ParaHead(9, "HANGUL_JAMO", None),
    ParaHead(10, "ROMAN_SMALL", None, checkable=True),
)


@dataclass(frozen=True)
class Numbering:
    start: int = 0
    heads: tuple[ParaHead, ...] = DEFAULT_OUTLINE_HEADS

    def to_element(self, numbering_id: int) -> Element:
        return Element(
            "hh:numbering",
            {"id": numbering_id, "start": self.start},
            [h.to_element() for h in self.heads],
        )


BULLET_HEAD = ParaHead(level=0, num_format="DIGIT", text=None, start=None, use_inst_width=False)


@dataclass(frozen=True)
class Bullet:
    """글머리표 definition, referenced by ``heading type="BULLET"``."""

    char: str = "●"
    use_image: bool = False
    head: ParaHead = BULLET_HEAD

    def to_element(self, bullet_id: int) -> Element:
        return Element(
            "hh:bullet",
            {"id": bullet_id, "char": self.char, "useImage": self.use_image},
            [self.head.to_element()],
        )


# --------------------------------------------------------------------------
# Paragraph properties
# --------------------------------------------------------------------------

ALIGNMENTS = ("JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE")


@dataclass(frozen=True)
class ParaPr:
    """문단 모양. Lengths are HWPUNIT; ``line_spacing`` is a percentage.

    ``indent`` is the first-line indent (negative = hanging indent).
    """

    tab_pr_id: int = 0
    condense: int = 0
    font_line_height: bool = False
    snap_to_grid: bool = True
    suppress_line_numbers: bool = False
    checked: bool = False
    align: str = "JUSTIFY"
    vertical_align: str = "BASELINE"
    heading_type: str = "NONE"  # NONE | OUTLINE | NUMBER | BULLET
    heading_id_ref: int = 0
    heading_level: int = 0
    break_latin_word: str = "KEEP_WORD"
    break_non_latin_word: str = "BREAK_WORD"
    widow_orphan: bool = False
    keep_with_next: bool = False
    keep_lines: bool = False
    page_break_before: bool = False
    line_wrap: str = "BREAK"
    auto_spacing_eng: bool = False
    auto_spacing_num: bool = False
    indent: int = 0
    margin_left: int = 0
    margin_right: int = 0
    space_before: int = 0
    space_after: int = 0
    line_spacing: int = 160
    border_fill_id: int = 2
    border_offset_left: int = 0
    border_offset_right: int = 0
    border_offset_top: int = 0
    border_offset_bottom: int = 0
    border_connect: bool = False
    border_ignore_margin: bool = False

    def __post_init__(self) -> None:
        if self.align not in ALIGNMENTS:
            raise ValueError(f"align must be one of {ALIGNMENTS}, got {self.align!r}")

    def _heading(self) -> Element:
        attrs = {"type": self.heading_type, "idRef": self.heading_id_ref, "level": self.heading_level}
        if self.heading_type == "OUTLINE" and self.heading_level >= 7:
            # 개요 8-10 only exist since the 2016 paragraph namespace; Hancom
            # wraps them in a switch with a level-less fallback.
            return Element(
                "hp:switch",
                children=[
                    Element("hp:case", {"hp:required-namespace": HP10}, [Element("hh:heading", attrs)]),
                    Element("hp:default", children=[Element("hh:heading", {"type": "NONE", "idRef": 0, "level": 0})]),
                ],
            )
        return Element("hh:heading", attrs)

    def _margin_and_spacing(self, factor: int) -> list[Element]:
        def length(tag: str, value: int) -> Element:
            return Element(tag, {"value": value * factor, "unit": "HWPUNIT"})

        margin = Element(
            "hh:margin",
            children=[
                length("hc:intent", self.indent),  # sic: Hancom spells it "intent"
                length("hc:left", self.margin_left),
                length("hc:right", self.margin_right),
                length("hc:prev", self.space_before),
                length("hc:next", self.space_after),
            ],
        )
        spacing = Element("hh:lineSpacing", {"type": "PERCENT", "value": self.line_spacing, "unit": "HWPUNIT"})
        return [margin, spacing]

    def to_element(self, para_pr_id: int) -> Element:
        el = Element(
            "hh:paraPr",
            {
                "id": para_pr_id,
                "tabPrIDRef": self.tab_pr_id,
                "condense": self.condense,
                "fontLineHeight": self.font_line_height,
                "snapToGrid": self.snap_to_grid,
                "suppressLineNumbers": self.suppress_line_numbers,
                "checked": self.checked,
            },
        )
        el.sub("hh:align", {"horizontal": self.align, "vertical": self.vertical_align})
        el.append(self._heading())
        el.sub(
            "hh:breakSetting",
            {
                "breakLatinWord": self.break_latin_word,
                "breakNonLatinWord": self.break_non_latin_word,
                "widowOrphan": self.widow_orphan,
                "keepWithNext": self.keep_with_next,
                "keepLines": self.keep_lines,
                "pageBreakBefore": self.page_break_before,
                "lineWrap": self.line_wrap,
            },
        )
        el.sub("hh:autoSpacing", {"eAsianEng": self.auto_spacing_eng, "eAsianNum": self.auto_spacing_num})
        # Readers that understand the HwpUnitChar namespace take the real
        # values; the fallback branch carries the legacy doubled values, which
        # is exactly what Hancom writes.
        el.sub(
            "hp:switch",
            children=[
                Element("hp:case", {"hp:required-namespace": HWPUNITCHAR}, self._margin_and_spacing(1)),
                Element("hp:default", children=self._margin_and_spacing(2)),
            ],
        )
        el.sub(
            "hh:border",
            {
                "borderFillIDRef": self.border_fill_id,
                "offsetLeft": self.border_offset_left,
                "offsetRight": self.border_offset_right,
                "offsetTop": self.border_offset_top,
                "offsetBottom": self.border_offset_bottom,
                "connect": self.border_connect,
                "ignoreMargin": self.border_ignore_margin,
            },
        )
        return el


# --------------------------------------------------------------------------
# Styles
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Style:
    name: str
    eng_name: str
    para_pr_id: int
    char_pr_id: int
    next_style_id: int
    type: str = "PARA"  # PARA | CHAR
    lang_id: int = 1042
    lock_form: bool = False

    def to_element(self, style_id: int) -> Element:
        return Element(
            "hh:style",
            {
                "id": style_id,
                "type": self.type,
                "name": self.name,
                "engName": self.eng_name,
                "paraPrIDRef": self.para_pr_id,
                "charPrIDRef": self.char_pr_id,
                "nextStyleIDRef": self.next_style_id,
                "langID": self.lang_id,
                "lockForm": self.lock_form,
            },
        )


# --------------------------------------------------------------------------
# Header
# --------------------------------------------------------------------------


@dataclass
class BeginNum:
    page: int = 1
    footnote: int = 1
    endnote: int = 1
    pic: int = 1
    tbl: int = 1
    equation: int = 1


class Header:
    """All refList tables plus document-level options."""

    def __init__(self) -> None:
        self.fontfaces: dict[str, list[Font]] = {lang: [] for lang in LANGS}
        self.border_fills: list[BorderFill] = []
        self.char_prs: list[CharPr] = []
        self.tab_prs: list[TabPr] = []
        self.numberings: list[Numbering] = []
        self.bullets: list[Bullet] = []
        self.para_prs: list[ParaPr] = []
        self.styles: list[Style] = []
        self.begin_num = BeginNum()
        self._char_pr_ids: dict[CharPr, int] = {}
        self._para_pr_ids: dict[ParaPr, int] = {}
        self._border_fill_ids: dict[BorderFill, int] = {}

    # -- registration -----------------------------------------------------

    def ensure_font(self, face: str, *, type: str = "TTF") -> PerLang:
        """Return the per-language font ids for ``face``, adding it if missing."""
        ids = []
        for lang in LANGS:
            fonts = self.fontfaces[lang]
            for index, font in enumerate(fonts):
                if font.face == face:
                    ids.append(index)
                    break
            else:
                fonts.append(Font(face, type=type))
                ids.append(len(fonts) - 1)
        return tuple(ids)

    def add_border_fill(self, border_fill: BorderFill) -> int:
        """Register (or reuse) a borderFill and return its 1-based id."""
        if border_fill not in self._border_fill_ids:
            self.border_fills.append(border_fill)
            self._border_fill_ids[border_fill] = len(self.border_fills)
        return self._border_fill_ids[border_fill]

    def add_char_pr(self, char_pr: CharPr) -> int:
        """Register (or reuse) a charPr and return its 0-based id."""
        if char_pr not in self._char_pr_ids:
            self.char_prs.append(char_pr)
            self._char_pr_ids[char_pr] = len(self.char_prs) - 1
        return self._char_pr_ids[char_pr]

    def add_para_pr(self, para_pr: ParaPr) -> int:
        """Register (or reuse) a paraPr and return its 0-based id."""
        if para_pr not in self._para_pr_ids:
            self.para_prs.append(para_pr)
            self._para_pr_ids[para_pr] = len(self.para_prs) - 1
        return self._para_pr_ids[para_pr]

    def add_tab_pr(self, tab_pr: TabPr) -> int:
        self.tab_prs.append(tab_pr)
        return len(self.tab_prs) - 1

    def add_numbering(self, numbering: Numbering) -> int:
        self.numberings.append(numbering)
        return len(self.numberings)

    def add_bullet(self, bullet: Bullet) -> int:
        """Register (or reuse) a bullet and return its 1-based id."""
        if bullet in self.bullets:
            return self.bullets.index(bullet) + 1
        self.bullets.append(bullet)
        return len(self.bullets)

    def add_style(self, style: Style) -> int:
        self.styles.append(style)
        return len(self.styles) - 1

    def find_style(self, name: str) -> int:
        """Look up a style id by Korean or English name (e.g. "본문" / "Body")."""
        for index, style in enumerate(self.styles):
            if name in (style.name, style.eng_name):
                return index
        known = ", ".join(s.name for s in self.styles)
        raise KeyError(f"unknown style {name!r}; available: {known}")

    # -- serialization ----------------------------------------------------

    def to_element(self, section_count: int) -> Element:
        root = Element("hh:head", {**root_namespace_attrs(), "version": HEADER_VERSION, "secCnt": section_count})
        bn = self.begin_num
        root.sub(
            "hh:beginNum",
            {
                "page": bn.page,
                "footnote": bn.footnote,
                "endnote": bn.endnote,
                "pic": bn.pic,
                "tbl": bn.tbl,
                "equation": bn.equation,
            },
        )
        ref_list = root.sub("hh:refList")

        fontfaces = ref_list.sub("hh:fontfaces", {"itemCnt": len(LANGS)})
        for lang in LANGS:
            fonts = self.fontfaces[lang]
            fontfaces.sub(
                "hh:fontface",
                {"lang": lang, "fontCnt": len(fonts)},
                [font.to_element(i) for i, font in enumerate(fonts)],
            )

        ref_list.sub(
            "hh:borderFills",
            {"itemCnt": len(self.border_fills)},
            [bf.to_element(i + 1) for i, bf in enumerate(self.border_fills)],
        )
        ref_list.sub(
            "hh:charProperties",
            {"itemCnt": len(self.char_prs)},
            [cp.to_element(i) for i, cp in enumerate(self.char_prs)],
        )
        ref_list.sub(
            "hh:tabProperties",
            {"itemCnt": len(self.tab_prs)},
            [tp.to_element(i) for i, tp in enumerate(self.tab_prs)],
        )
        ref_list.sub(
            "hh:numberings",
            {"itemCnt": len(self.numberings)},
            [n.to_element(i + 1) for i, n in enumerate(self.numberings)],
        )
        if self.bullets:  # 한글 omits the list when it is empty
            ref_list.sub(
                "hh:bullets",
                {"itemCnt": len(self.bullets)},
                [b.to_element(i + 1) for i, b in enumerate(self.bullets)],
            )
        ref_list.sub(
            "hh:paraProperties",
            {"itemCnt": len(self.para_prs)},
            [pp.to_element(i) for i, pp in enumerate(self.para_prs)],
        )
        ref_list.sub(
            "hh:styles",
            {"itemCnt": len(self.styles)},
            [st.to_element(i) for i, st in enumerate(self.styles)],
        )

        root.sub("hh:compatibleDocument", {"targetProgram": "HWP201X"}, [Element("hh:layoutCompatibility")])
        root.sub("hh:docOption", children=[Element("hh:linkinfo", {"path": "", "pageInherit": 0, "footnoteInherit": 0})])
        # sic: Hancom writes "trackchageConfig" (the schema says trackchangeConfig).
        root.sub("hh:trackchageConfig", {"flags": 56})
        return root

    # -- defaults ---------------------------------------------------------

    @classmethod
    def default(cls) -> "Header":
        """Property tables equivalent to a blank document saved by 한글."""
        header = cls()

        type_info = FontTypeInfo()
        for lang in LANGS:
            header.fontfaces[lang] = [
                Font("함초롬돋움", type_info=type_info),  # id 0
                Font("함초롬바탕", type_info=type_info),  # id 1
            ]
        dotum, batang = per_lang(0), per_lang(1)

        header.add_border_fill(BorderFill())  # 1: page border
        header.add_border_fill(BorderFill(fill=WinBrush()))  # 2: char/para default

        for cp in (
            CharPr(font_ref=batang),  # 0 바탕글/본문/개요
            CharPr(font_ref=dotum),  # 1 쪽 번호
            CharPr(height=900, font_ref=dotum),  # 2 머리말
            CharPr(height=900, font_ref=batang),  # 3 각주/미주
            CharPr(height=900, font_ref=dotum, spacing=per_lang(-5)),  # 4 메모
            CharPr(height=1600, font_ref=dotum, text_color="#2E74B5"),  # 5 차례 제목
            CharPr(height=1100, font_ref=dotum),  # 6 차례 1-3
        ):
            header.add_char_pr(cp)

        header.add_tab_pr(TabPr())
        header.add_tab_pr(TabPr(auto_tab_left=True))
        header.add_tab_pr(TabPr(auto_tab_right=True))

        header.add_numbering(Numbering())

        keep = "KEEP_WORD"

        def outline(level: int, left: int) -> ParaPr:
            if level >= 7:
                return ParaPr(
                    tab_pr_id=1, heading_type="OUTLINE", heading_level=level, break_non_latin_word=keep, margin_left=left
                )
            return ParaPr(
                tab_pr_id=1,
                condense=20,
                heading_type="OUTLINE",
                heading_level=level,
                break_non_latin_word=keep,
                margin_left=left,
            )

        para_prs = [
            ParaPr(),  # 0 바탕글
            ParaPr(break_non_latin_word=keep, margin_left=1500),  # 1 본문
            *(outline(level, 1000 * (level + 1)) for level in range(7)),  # 2-8 개요 1-7
            ParaPr(line_spacing=150),  # 9 머리말
            ParaPr(break_non_latin_word=keep, indent=-1310, line_spacing=130),  # 10 각주/미주
            ParaPr(align="LEFT", line_spacing=130),  # 11 메모
            ParaPr(tab_pr_id=1, condense=20, align="LEFT", space_before=1200, space_after=300),  # 12 차례 제목
            ParaPr(tab_pr_id=2, align="LEFT", space_after=700),  # 13 차례 1
            ParaPr(tab_pr_id=2, align="LEFT", margin_left=1100, space_after=700),  # 14 차례 2
            ParaPr(tab_pr_id=2, align="LEFT", margin_left=2200, space_after=700),  # 15 차례 3
            outline(8, 9000),  # 16 개요 9
            outline(9, 10000),  # 17 개요 10
            outline(7, 8000),  # 18 개요 8
            ParaPr(break_non_latin_word=keep, space_after=800, line_spacing=150),  # 19 캡션
        ]
        for pp in para_prs:
            header.add_para_pr(pp)

        styles = [
            Style("바탕글", "Normal", 0, 0, 0),
            Style("본문", "Body", 1, 0, 1),
            *(Style(f"개요 {n}", f"Outline {n}", n + 1, 0, n + 1) for n in range(1, 8)),
            Style("개요 8", "Outline 8", 18, 0, 9),
            Style("개요 9", "Outline 9", 16, 0, 10),
            Style("개요 10", "Outline 10", 17, 0, 11),
            Style("쪽 번호", "Page Number", 0, 1, 0, type="CHAR"),
            Style("줄 번호", "Line Number", 0, 0, 0, type="CHAR"),
            Style("머리말", "Header", 9, 2, 14),
            Style("각주", "Footnote", 10, 3, 15),
            Style("미주", "Endnote", 10, 3, 16),
            Style("메모", "Memo", 11, 4, 17),
            Style("차례 제목", "TOC Heading", 12, 5, 18),
            Style("차례 1", "TOC 1", 13, 6, 19),
            Style("차례 2", "TOC 2", 14, 6, 20),
            Style("차례 3", "TOC 3", 15, 6, 21),
            Style("캡션", "Caption", 19, 0, 22),
        ]
        for style in styles:
            header.add_style(style)
        return header


__all__ = [
    "LANGS",
    "UNSET_ID",
    "BeginNum",
    "BorderFill",
    "BorderLine",
    "Bullet",
    "CharPr",
    "CharShadow",
    "Font",
    "FontTypeInfo",
    "Header",
    "Numbering",
    "ParaHead",
    "ParaPr",
    "SlashLine",
    "Strikeout",
    "Style",
    "TabPr",
    "Underline",
    "WinBrush",
    "per_lang",
]
