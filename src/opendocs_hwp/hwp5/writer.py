"""Write HWP 5.0 files from HWPX (OWPML) parts.

OWPML was designed as the XML form of the HWP 5.0 records, so a document is
written by building it as HWPX (all the API in :mod:`opendocs_hwp.hwpx`) and
translating ``header.xml`` to DocInfo records and each ``sectionN.xml`` to a
BodyText section, element by element. The translation covers what
:class:`~opendocs_hwp.HwpxDocument` produces; an element it does not know
raises :class:`HwpError` instead of being dropped silently.

Record layouts follow 「한글 문서 파일 형식 5.0」 rev 1.3; where 한글's files
differ from the text (sizes, enum values, extra bytes) we follow the files,
see docs/hwp5-notes.md. The output is version 5.1.0.1, what current 한글
writes, so that ten outline/numbering levels can be stored.
"""

from __future__ import annotations

import base64
import re
import copy
import struct
import xml.etree.ElementTree as ET
from os import PathLike
from typing import BinaryIO, Iterable

from .. import dropcap as DC
from ..hwpx import namespaces as ns
from ..linenames import LineNames
from ..hwpx.archive import HwpxPackage
from . import formobj as FO
from . import memo5 as M5
from . import records as R
from . import scripts as SC
from . import shape_ext as SX
from . import track as TRACK
from .cfb import CompoundFile

HH = "{%s}" % ns.HH
HP = "{%s}" % ns.HP
FONT_FAMILIES = ("FCAT_UNKNOWN", "FCAT_MYUNGJO", "FCAT_GOTHIC", "FCAT_SSERIF", "FCAT_BRUSHSCRIPT",
                 "FCAT_DECORATIVE", "FCAT_NONRECTMJ", "FCAT_NONRECTGT")
HC = "{%s}" % ns.HC
HS = "{%s}" % ns.HS

VERSION = (5, 1, 0, 1)
LANGS = ["HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER"]
_LANG_ATTRS = ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]

# Border line types (OWPML LineType2 → binary; 0 is "none" in real files,
# the spec's table 25 is shifted by one for borders).
BORDER_TYPES = LineNames(["NONE", "SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE",
                "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE",
                "THICK_3D", "THICK_3D_REVERS", "3D", "3D_REVERS"])
# Underline / strikeout shapes use table 25 as written (0 = solid).
LINE_SHAPES = LineNames(["SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE", "DOUBLE_SLIM",
               "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE", "THICK_3D",
               "THICK_3D_REVERS", "3D", "3D_REVERS"])
WIDTHS = ["0.1 mm", "0.12 mm", "0.15 mm", "0.2 mm", "0.25 mm", "0.3 mm", "0.4 mm", "0.5 mm", "0.6 mm",
          "0.7 mm", "1.0 mm", "1.5 mm", "2.0 mm", "3.0 mm", "4.0 mm", "5.0 mm"]
NUM_FORMATS = ["DIGIT", "CIRCLED_DIGIT", "ROMAN_CAPITAL", "ROMAN_SMALL", "LATIN_CAPITAL", "LATIN_SMALL",
               "CIRCLED_LATIN_CAPITAL", "CIRCLED_LATIN_SMALL", "HANGUL_SYLLABLE", "CIRCLED_HANGUL_SYLLABLE",
               "HANGUL_JAMO", "CIRCLED_HANGUL_JAMO", "HANGUL_PHONETIC", "IDEOGRAPH", "CIRCLED_IDEOGRAPH",
               "DECAGON_CIRCLE", "DECAGON_CIRCLE_HANJA"]
#: Number shapes of notes: the numbering ones plus 0x80 (four characters in turn) and 0x81 (a user character).
NOTE_FORMATS = {name: i for i, name in enumerate(NUM_FORMATS)} | {"SYMBOL": 0x80, "USER_CHAR": 0x81}
H_ALIGN = {"JUSTIFY": 0, "LEFT": 1, "RIGHT": 2, "CENTER": 3, "DISTRIBUTE": 4, "DISTRIBUTE_SPACE": 5}
V_ALIGN = {"BASELINE": 0, "TOP": 1, "CENTER": 2, "BOTTOM": 3}
HEADING = {"NONE": 0, "OUTLINE": 1, "NUMBER": 2, "BULLET": 3}
LINE_SPACING = {"PERCENT": 0, "FIXED": 1, "BETWEEN_LINES": 2, "AT_LEAST": 3}
ALIGN_STYLES = ["TOP_LEFT", "TOP", "TOP_RIGHT", "LEFT", "CENTER", "RIGHT", "BOTTOM_LEFT", "BOTTOM", "BOTTOM_RIGHT"]
# Spec table 115, in order (stored + 500).
COLOR_EFFECTS = ["ALPHA", "ALPHA_MOD", "ALPHA_OFF", "RED", "RED_MOD", "RED_OFF", "GREEN", "GREEN_MOD", "GREEN_OFF",
                 "BLUE", "BLUE_MOD", "BLUE_OFF", "HUE", "HUE_MOD", "HUE_OFF", "SAT", "SAT_MOD", "SAT_OFF", "LUM",
                 "LUM_MOD", "LUM_OFF", "SHADE", "TINT", "GRAY", "COMP", "GAMMA", "INV_GAMMA", "INV"]
SYM_MARKS = {"NONE": 0, "DOT_ABOVE": 1, "RING_ABOVE": 2, "CARON": 3, "TILDE": 4, "SIDE": 5, "COLON": 6}
GRADIENT_TYPES = {"LINEAR": 1, "RADIAL": 2, "CONICAL": 3, "SQUARE": 4}
IMAGE_MODES = ["TILE", "TILE_HORZ_TOP", "TILE_HORZ_BOTTOM", "TILE_VERT_LEFT", "TILE_VERT_RIGHT", "TOTAL", "CENTER",
               "CENTER_TOP", "CENTER_BOTTOM", "LEFT_CENTER", "LEFT_TOP", "LEFT_BOTTOM", "RIGHT_CENTER", "RIGHT_TOP",
               "RIGHT_BOTTOM", "ZOOM"]
# Arrow heads (spec table 87 lists nine shapes; hwplib has a tenth, the "spear", at 2).
ARROWS = ["NORMAL", "ARROW", "SPEAR", "CONCAVE_ARROW", "EMPTY_DIAMOND", "EMPTY_CIRCLE", "EMPTY_BOX", "DIAMOND",
          "CIRCLE", "BOX"]
ARROW_SIZES = [f"{a}_{b}" for a in ("SMALL", "MEDIUM", "LARGE") for b in ("SMALL", "MEDIUM", "LARGE")]
# Field kinds (OWPML FieldType → control id as written in the file).
FIELD_IDS = {
    "UNKNOWN": "%unk", "CLICK_HERE": "%clk", "HYPERLINK": "%hlk", "BOOKMARK": "%bmk", "FORMULA": "%fmu",
    "SUMMERY": "%smr", "SUMMARY": "%smr", "USER_INFO": "%usr", "DATE": "%dte", "DOC_DATE": "%ddt", "PATH": "%pat",
    "MAILMERGE": "%mmg", "MAIL_MERGE": "%mmg", "CROSSREF": "%xrf", "MEMO": "%%me",
    "REVISION_DELETE": "%%*d", "REVISION_ATTACH": "%%*a", "REVISION_CLIPPING": "%%*C", "REVISION_SAWTOOTH": "%%*S",
    "REVISION_THINKING": "%%*T", "REVISION_PRAISE": "%%*P", "REVISION_LINE": "%%*L", "REVISION_SIMPLECHANGE": "%%*c",
    "REVISION_HYPERLINK": "%%*h", "REVISION_LINEATTACH": "%%*A", "REVISION_LINELINK": "%%*i",
    "REVISION_LINETRANSFER": "%%*t", "REVISION_RIGHTMOVE": "%%*r", "REVISION_LEFTMOVE": "%%*l",
    "REVISION_TRANSFER": "%%*n", "REVISION_SIMPLEINSERT": "%%*e", "REVISION_SPLIT": "%spl", "REVISION_CHANGE": "%%mr", "REVISION_SIGN": "%sig",
    "PRIVATE_INFO_SECURITY": "%cpr",  # FIELD_PRIVATE_INFO_SECURITY [스펙 표 128]; the OWPML type name is a guess from the naming [추정]
}
FIELD_DIRTY = 1 << 15
FORM_TAGS = frozenset(FO.ID_OF_KIND)


def _int(value: str | None, default: int = 0) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


def _s32(value: str | None, default: int = 0) -> int:
    """A signed 32-bit number written either way: [관찰] 한글 writes -1 as 4294967295 in some HWPX attributes
    (a shape's ``hp:offset y``), which does not fit a signed field as is."""
    n = _int(value, default)
    return (n + 0x80000000) % 0x100000000 - 0x80000000


def _u16(value: str | None, default: int = 0) -> int:
    """A 16-bit field (margins, language id): signed or unsigned, and 한글's -1 written as 4294967295."""
    n = _s32(value, default)
    if not -0x8000 <= n <= 0xFFFF:
        raise R.HwpError(f"값 {value}은(는) HWP 5.0 파일에 담을 수 없습니다. HWPX로 저장하세요.")
    return n & 0xFFFF


def _paragraphs(sub: ET.Element | None) -> list[ET.Element]:
    """The paragraphs of an ``hp:subList``. A HWP 5.0 list has at least one, so an empty one gets an empty paragraph."""
    paragraphs = sub.findall(HP + "p") if sub is not None else []
    return paragraphs or [ET.Element(HP + "p", {"paraPrIDRef": "0", "styleIDRef": "0"})]


def color(value: str | None) -> int:
    """"#RRGGBB" → COLORREF (0x00BBGGRR); "none" → 0xFFFFFFFF."""
    if not value or value.lower() == "none":
        return 0xFFFFFFFF
    v = value.lstrip("#")
    if len(v) == 8:  # #AARRGGBB
        v = v[2:]
    r, g, b = int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
    return r | (g << 8) | (b << 16)


def _width(value: str | None) -> int:
    norm = (value or "0.1 mm").replace("mm", " mm").replace("  ", " ").strip()
    return WIDTHS.index(norm) if norm in WIDTHS else 0


def _memo_width(value: str) -> int:
    """A memo's line width: "0.12 mm", or the number of the width itself as 한글's HWPX writes it."""
    return int(value) if value.isdigit() and int(value) < len(WIDTHS) else _width(value)


def _char(value: str | None) -> int:
    """One WCHAR from an OWPML character attribute ("" → 0)."""
    return ord(value[0]) & 0xFFFF if value else 0


VIDEO_EXTS = ("mp4", "webm", "mov", "avi", "wmv")


def _wstr(text: str) -> bytes:
    data = text.encode("utf-16-le")
    return struct.pack("<H", len(data) // 2) + data


def _rec(tag: int, level: int, data: bytes) -> R.Record:
    return R.Record(tag, level, data)


def _alpha(el: ET.Element) -> int:
    try:
        return int(float(el.get("alpha", "0"))) & 0xFF
    except ValueError:
        return 0


def fill_bytes(brush: ET.Element | None, bin_ids: dict[str, int] | None = None) -> bytes:
    """Fill information (spec table 28) from an ``hc:fillBrush``.

    Order as 한글 writes it: type, solid (12 bytes), gradation, image (6 bytes),
    the extra size (1 for a gradation, with the blur centre), then one alpha
    byte per kind of fill. A shape without a brush is the two zero words 한글 writes.
    """
    if brush is None:
        return struct.pack("<II", 0, 0)
    win, grad, img = (brush.find(HC + k) for k in ("winBrush", "gradation", "imgBrush"))
    kind, body, alphas, extra = 0, b"", b"", b""
    if win is not None:
        hatch = win.get("hatchStyle")
        hatch_types = {"HORIZONTAL": 0, "VERTICAL": 1, "BACK_SLASH": 2, "SLASH": 3, "CROSS": 4, "CROSS_DIAGONAL": 5}  # -1 = none
        kind |= 1
        body += struct.pack("<IIi", color(win.get("faceColor")), color(win.get("hatchColor", "#000000")),
                            hatch_types.get(hatch, -1) if hatch else -1)
        alphas += bytes([_alpha(win)])
    if grad is not None:
        colors = [color(c.get("value")) for c in grad.findall(HC + "color")]
        if len(colors) < 2:
            colors = (colors + [0xFFFFFF, 0xFFFFFF])[:2]
        num = len(colors)
        kind |= 4
        # [관찰] 한글 writes the type as one byte and the other five values as INT32 (hwplib basic_etc.hwp),
        # not the six INT16 of the spec's table 28
        body += struct.pack("<B5i", GRADIENT_TYPES.get(grad.get("type", "LINEAR"), 1), _int(grad.get("angle")),
                            _int(grad.get("centerX")), _int(grad.get("centerY")), _int(grad.get("step"), 50), num)
        if num > 2:  # change positions, spread evenly (OWPML stores none)
            body += b"".join(struct.pack("<i", round(100 * k / (num - 1))) for k in range(num))
        body += b"".join(struct.pack("<I", c) for c in colors)
        extra = bytes([_int(grad.get("stepCenter"), 50) & 0xFF])
        alphas += bytes([_alpha(grad)])
    if img is not None:
        pic = img.find(HC + "img")
        ref = pic.get("binaryItemIDRef") if pic is not None else None
        if pic is None or not bin_ids or ref not in bin_ids:
            raise R.HwpError("fill image is not in the package")
        mode = img.get("mode", "TILE")
        effects = {"REAL_PIC": 0, "GRAY_SCALE": 1, "BLACK_WHITE": 2, "PATTERN8x8": 3}
        kind |= 2
        body += struct.pack("<BbbBH", IMAGE_MODES.index(mode) if mode in IMAGE_MODES else 5, _int(pic.get("contrast")),
                            _int(pic.get("bright")), effects.get(pic.get("effect", "REAL_PIC"), 0), bin_ids[ref])
        alphas += bytes([_alpha(pic)])
    if not kind:
        return struct.pack("<II", 0, 0)
    return struct.pack("<I", kind) + body + struct.pack("<I", len(extra)) + extra + alphas


# 세로쓰기: the values of the 텍스트 방향 bits (LIST_HEADER bits 0-2, secd bits 16-18) are the positions here. [스펙: 0 가로,
# 1 세로] The split of 세로 into 영문 눕힘 (1) and 영문 세움 (2) is hwplib's reading; HWPX writes VERTICAL and VERTICALALL.
TEXT_DIRECTIONS = ("HORIZONTAL", "VERTICAL", "VERTICALALL")


# [관찰: 한글 뷰어] a section is shown horizontally whatever bits 16-18 of its definition say
VERTICAL_NOT_IN_HWP = ("구역 세로쓰기는 HWP 5.0 규격대로 적지만 한글 뷰어에서는 가로로 보입니다. "
                       "세로로 쓰려면 HWPX로 저장하세요.")


def text_direction(name: str | None) -> int:
    return TEXT_DIRECTIONS.index(name) if name in TEXT_DIRECTIONS else 0


def text_direction_name(value: int) -> str:
    return TEXT_DIRECTIONS[value] if value < len(TEXT_DIRECTIONS) else "VERTICAL"


class _Ids:
    """OWPML id attribute → binary index (0- or 1-based)."""

    def __init__(self, elements: Iterable[ET.Element], base: int) -> None:
        self.map: dict[str, int] = {}
        for k, el in enumerate(elements):
            self.map[el.get("id", str(k))] = k + base
        self.base = base

    def __call__(self, value: str | None, default: int | None = None) -> int:
        if value is None or value == "":
            return default if default is not None else self.base
        if value in self.map:
            return self.map[value]
        if default is not None:
            return default
        raise R.HwpError(f"reference to undefined id {value!r}")


# ---------------------------------------------------------------------------
# DocInfo
# ---------------------------------------------------------------------------


class DocInfoWriter:
    def __init__(self, head: ET.Element, section_count: int, bin_items: list[tuple[str, str]],
                 track_changes: str = "keep") -> None:
        self.head = head
        self.track_changes = track_changes
        self.section_count = section_count
        self.bin_items = bin_items  # (manifest id, extension) in BinData order
        self.links: dict[str, str] = {}  # manifest id -> path of a linked file (a LINK record, no stream)
        ref = head.find(HH + "refList")
        self.ref = ref if ref is not None else ET.Element(HH + "refList")
        self.fonts = {lang: [] for lang in LANGS}
        for face in self._all("fontfaces", "fontface"):
            self.fonts[face.get("lang", "HANGUL")] = face.findall(HH + "font")
        self.font_ids = {lang: _Ids(fonts, 0) for lang, fonts in self.fonts.items()}
        self.border_fills = self._all("borderFills", "borderFill")
        self.char_prs = self._all("charProperties", "charPr")
        self.tab_prs = self._all("tabProperties", "tabPr")
        self.numberings = self._all("numberings", "numbering")
        self.bullets = self._all("bullets", "bullet")
        self.para_prs = self._all("paraProperties", "paraPr")
        self.styles = self._all("styles", "style")
        self.memo_prs = self._all("memoProperties", "memoPr")
        self.caret = (0, 0, 0)  # settings.xml: list, paragraph, character position
        self.needs_memo_shape = False  # the body has memos: DocInfo gets a MEMO_SHAPE even when the head has none
        self.border_fill_id = _Ids(self.border_fills, 1)
        self.char_pr_id = _Ids(self.char_prs, 0)
        self.tab_pr_id = _Ids(self.tab_prs, 0)
        self.numbering_id = _Ids(self.numberings, 1)
        self.bullet_id = _Ids(self.bullets, 1)
        self.para_pr_id = _Ids(self.para_prs, 0)
        self.style_id = _Ids(self.styles, 0)
        # tracked changes (see hwp5/track.py): only written when they are kept
        # (a change of another type has no record here; its mark is an attribute that is not carried either)
        self.changes = [c for c in self._all("trackChanges", "trackChange")
                        if c.get("type") in TRACK.TYPES] if track_changes == "keep" else []
        self.authors = self._all("trackChangeAuthors", "trackChangeAuthor") if track_changes == "keep" else []

    def memo_shapes(self) -> list[bytes]:
        """MEMO_SHAPE data: 22 bytes, width, line type, line width, line / fill / active colours, type [관찰]. The
        head's own memo properties, or the default one (한글's) when the body has memos and the head has none."""
        shapes = []
        types = ["NOMAL", "USER_INSERT", "USER_DELETE", "USER_UPDATE"]
        for m in self.memo_prs:
            line = m.get("lineType", "SOLID")
            shapes.append(struct.pack("<IBBIIII", _int(m.get("width"), 15591),
                                      BORDER_TYPES.index(line) if line in BORDER_TYPES else 1,
                                      _memo_width(m.get("lineWidth", "0.12 mm")), color(m.get("lineColor", "#000000")),
                                      color(m.get("fillColor", "#99FFCC")), color(m.get("activeColor", "#99FFFF")),
                                      types.index(m.get("memoType")) if m.get("memoType") in types else 0))
        if not shapes and self.needs_memo_shape:
            shapes.append(M5.DEFAULT_SHAPE)
        return shapes

    def _all(self, container: str, item: str) -> list[ET.Element]:
        box = self.ref.find(HH + container)
        return [] if box is None else box.findall(HH + item)

    def records(self) -> list[R.Record]:
        begin = self.head.find(HH + "beginNum")
        b = (lambda k: _int(begin.get(k), 1)) if begin is not None else (lambda k: 1)
        props = struct.pack("<7H", self.section_count, b("page"), b("footnote"), b("endnote"), b("pic"),
                            b("tbl"), b("equation"))
        # [스펙 표 14] the caret; without one (our own documents say 0, 0, 0) the start of the text, after secd/cold
        props += struct.pack("<III", *(self.caret if any(self.caret) else (0, 0, 16)))
        counts = [len(self.bin_items)] + [len(self.fonts[lang]) for lang in LANGS] + [
            len(self.border_fills), len(self.char_prs), len(self.tab_prs), len(self.numberings),
            len(self.bullets), len(self.para_prs), len(self.styles), len(self.memo_shapes()), len(self.changes),
            len(self.authors)]
        out = [_rec(R.TAG_DOCUMENT_PROPERTIES, 0, props),
               _rec(R.TAG_ID_MAPPINGS, 0, struct.pack("<18i", *counts))]
        for k, (bid, ext) in enumerate(self.bin_items):
            if bid in self.links:  # LINK (type 0): absolute path, relative path [스펙 표 17]; we only know one path
                path = self.links[bid]
                out.append(_rec(R.TAG_BIN_DATA, 1, struct.pack("<H", 0x0000) + _wstr(path) + _wstr(path)))
                continue
            if ext == "ole":  # STORAGE (type 2), storage id k+1 and the extension as 한글 writes it [관찰: basic_ole.hwp]
                out.append(_rec(R.TAG_BIN_DATA, 1, struct.pack("<HH", 0x0002, k + 1) + _wstr("OLE")))
                continue
            if ext in VIDEO_EXTS:  # EMBEDDING, "do not compress" (bits 4-5 = 2): video is compressed already
                out.append(_rec(R.TAG_BIN_DATA, 1, struct.pack("<HH", 0x0021, k + 1) + _wstr(ext)))
                continue
            # EMBEDDING (type 1), default compression, storage id k+1, extension.
            out.append(_rec(R.TAG_BIN_DATA, 1, struct.pack("<HH", 0x0001, k + 1) + _wstr(ext)))
        for lang in LANGS:
            out += [_rec(R.TAG_FACE_NAME, 1, self._face(f)) for f in self.fonts[lang]]
        out += [_rec(R.TAG_BORDER_FILL, 1, self._border_fill(bf)) for bf in self.border_fills]
        out += [_rec(R.TAG_CHAR_SHAPE, 1, self._char_shape(cp)) for cp in self.char_prs]
        out += [_rec(R.TAG_TAB_DEF, 1, self._tab_def(tp)) for tp in self.tab_prs]
        out += [_rec(R.TAG_NUMBERING, 1, self._numbering(n)) for n in self.numberings]
        out += [_rec(R.TAG_BULLET, 1, self._bullet(b_)) for b_ in self.bullets]
        out += [_rec(R.TAG_PARA_SHAPE, 1, self._para_shape(pp)) for pp in self.para_prs]
        out += [_rec(R.TAG_STYLE, 1, self._style(st)) for st in self.styles]
        out += [_rec(R.TAG_MEMO_SHAPE, 1, d) for d in self.memo_shapes()]
        out += [_rec(R.TAG_TRACK_CHANGE_AUTHOR, 1, TRACK.encode_author(_int(a.get("id")), a.get("name", ""),
                                                                      _int(a.get("mark"), 1))) for a in self.authors]
        out += [_rec(R.TAG_TRACK_CHANGE, 1, TRACK.encode_change(_int(c.get("id")), c.get("type", "Insert"),
                                                                c.get("date", ""), _int(c.get("authorID")),
                                                                _int(c.get("hide")))) for c in self.changes]
        compat = self.head.find(HH + "compatibleDocument")
        target = {"HWP201X": 0, "HWP200X": 1, "MS_WORD": 2}.get(
            compat.get("targetProgram", "HWP201X") if compat is not None else "HWP201X", 0)
        out.append(_rec(R.TAG_COMPATIBLE_DOCUMENT, 0, struct.pack("<I", target)))
        out.append(_rec(R.TAG_LAYOUT_COMPATIBILITY, 1, b"\x00" * 20))
        return out

    # -- records --

    @staticmethod
    def _face(font: ET.Element) -> bytes:
        """FACE_NAME [스펙 표 19]: attribute (bits 0-1 font type, 1 TTF, 2 HFT; 0x80 substitute font, 0x40 type
        information), name, the substitute's type and name, the ten bytes of type information."""
        kinds = {"TTF": 1, "HFT": 2}
        attr = kinds.get(font.get("type", "TTF"), 0)
        sub, info = font.find(HH + "substFont"), font.find(HH + "typeInfo")
        tail = b""
        if sub is not None:
            attr |= 0x80
            tail += struct.pack("<B", kinds.get(sub.get("type", "TTF"), 0)) + _wstr(sub.get("face", ""))
        if info is not None:
            attr |= 0x40
            family = info.get("familyType", "")
            values = [FONT_FAMILIES.index(family) if family in FONT_FAMILIES else 0, 0]  # HWPX has no serif style
            values += [_int(info.get(k)) for k in ("weight", "proportion", "contrast", "strokeVariation",
                                                   "armStyle", "letterform", "midline", "xHeight")]
            tail += bytes(min(max(v, 0), 255) for v in values)
        return struct.pack("<B", attr) + _wstr(font.get("face", "")) + tail

    def _border_fill(self, bf: ET.Element) -> bytes:
        attr = (1 if bf.get("threeD") == "1" else 0) | (2 if bf.get("shadow") == "1" else 0)
        slash = bf.find(HH + "slash")
        back = bf.find(HH + "backSlash")
        diag_bits = {"NONE": 0, "CENTER": 0b010, "CENTER_BELOW": 0b011, "CENTER_ABOVE": 0b110, "ALL": 0b111}
        if slash is not None:
            attr |= diag_bits.get(slash.get("type", "NONE"), 0) << 2
        if back is not None:
            attr |= diag_bits.get(back.get("type", "NONE"), 0) << 5
        if bf.get("centerLine", "NONE") != "NONE":
            attr |= 1 << 13
        # Each side is (type, width, color) in turn: 한글's files interleave
        # them, although the spec's table 23 shows three arrays.
        out = struct.pack("<H", attr)
        for side in ("leftBorder", "rightBorder", "topBorder", "bottomBorder", "diagonal"):
            el = bf.find(HH + side)
            kind = el.get("type", "NONE") if el is not None else "NONE"
            out += struct.pack("<BBI", BORDER_TYPES.index(kind) if kind in BORDER_TYPES else 0,
                               _width(el.get("width")) if el is not None else 0,
                               color(el.get("color", "#000000")) if el is not None else 0)
        return out + self._fill(bf.find(HC + "fillBrush"))

    def _fill(self, brush: ET.Element | None) -> bytes:
        return fill_bytes(brush, {bid: k + 1 for k, (bid, _) in enumerate(self.bin_items)})

    def _char_shape(self, cp: ET.Element) -> bytes:
        def per_lang(tag: str, default: int) -> list[int]:
            el = cp.find(HH + tag)
            return [_int(el.get(a), default) if el is not None else default for a in _LANG_ATTRS]

        refs = cp.find(HH + "fontRef")
        faces = [self.font_ids[lang](refs.get(a) if refs is not None else None, 0)
                 for lang, a in zip(LANGS, _LANG_ATTRS)]
        attr = 0
        if cp.find(HH + "italic") is not None:
            attr |= 1
        if cp.find(HH + "bold") is not None:
            attr |= 2
        underline = cp.find(HH + "underline")
        if underline is not None:
            attr |= {"NONE": 0, "BOTTOM": 1, "CENTER": 2, "TOP": 3}.get(underline.get("type", "NONE"), 0) << 2
            shape = underline.get("shape", "SOLID")
            attr |= (LINE_SHAPES.index(shape) if shape in LINE_SHAPES else 0) << 4
        outline = cp.find(HH + "outline")
        if outline is not None:
            outlines = ["NONE", "SOLID", "DOT", "THICK", "DASH", "DASH_DOT", "DASH_DOT_DOT"]
            attr |= (outlines.index(outline.get("type")) if outline.get("type") in outlines else 0) << 8
        shadow = cp.find(HH + "shadow")
        if shadow is not None:
            attr |= {"NONE": 0, "DROP": 1, "CONTINUOUS": 2}.get(shadow.get("type", "NONE"), 0) << 11
        if cp.find(HH + "emboss") is not None:
            attr |= 1 << 13
        if cp.find(HH + "engrave") is not None:
            attr |= 1 << 14
        if cp.find(HH + "supscript") is not None:
            attr |= 1 << 15
        if cp.find(HH + "subscript") is not None:
            attr |= 1 << 16
        strike = cp.find(HH + "strikeout")
        if strike is not None and strike.get("shape", "NONE") not in ("NONE", "3D"):
            attr |= 1 << 18
            shape = strike.get("shape", "SOLID")
            attr |= (LINE_SHAPES.index(shape) if shape in LINE_SHAPES else 0) << 26
        attr |= SYM_MARKS.get(cp.get("symMark", "NONE"), 0) << 21
        if cp.get("useFontSpace") == "1":
            attr |= 1 << 25
        if cp.get("useKerning") == "1":
            attr |= 1 << 30
        data = struct.pack("<7H", *faces)
        data += struct.pack("<7B", *per_lang("ratio", 100))
        data += struct.pack("<7b", *per_lang("spacing", 0))
        data += struct.pack("<7B", *per_lang("relSz", 100))
        data += struct.pack("<7b", *per_lang("offset", 0))
        sx = _int(shadow.get("offsetX"), 10) if shadow is not None else 10
        sy = _int(shadow.get("offsetY"), 10) if shadow is not None else 10
        data += struct.pack("<iIbb", _int(cp.get("height"), 1000), attr, sx, sy)
        data += struct.pack("<IIII", color(cp.get("textColor", "#000000")),
                            color(underline.get("color", "#000000")) if underline is not None else 0,
                            color(cp.get("shadeColor", "none")),
                            color(shadow.get("color", "#B2B2B2")) if shadow is not None else 0xB2B2B2)
        data += struct.pack("<H", self.border_fill_id(cp.get("borderFillIDRef"), 0))
        data += struct.pack("<I", color(strike.get("color", "#000000")) if strike is not None else 0)
        return data + b"\x00\x00"  # 한글 writes 74 bytes

    @staticmethod
    def _tab_def(tp: ET.Element) -> bytes:
        attr = (1 if tp.get("autoTabLeft") == "1" else 0) | (2 if tp.get("autoTabRight") == "1" else 0)
        # 한글 puts each tab in both branches of an hp:switch: the unit-based value (HwpUnitChar case) and the
        # binary one, which is twice as large (default branch). The binary format stores the latter.
        stops: list[tuple[ET.Element, int]] = []
        for switch in tp.findall(HP + "switch"):
            default = switch.find(HP + "default")
            case = switch.find(HP + "case")
            # [관찰: 15차 뷰어] when both branches are there 한글 reads the case (HWPUNIT) one
            if case is not None:
                stops += [(it, 2) for it in case.findall(HH + "tabItem")]
            elif default is not None:
                stops += [(it, 1) for it in default.findall(HH + "tabItem")]
        # [관찰: 15차 뷰어] a bare tabItem holds HWPUNIT (not doubled); the binary position is twice that
        stops += [(it, 2) for it in tp.findall(HH + "tabItem")]
        seen, unique = set(), []
        for it, factor in stops:
            key = (_int(it.get("pos")) * factor, it.get("type"))
            if key not in seen:
                seen.add(key)
                unique.append((it, factor))
        data = struct.pack("<Ii", attr, len(unique))
        kinds = {"LEFT": 0, "RIGHT": 1, "CENTER": 2, "DECIMAL": 3}
        for it, factor in unique:
            leader = it.get("leader", "NONE")
            data += struct.pack("<iBBH", _int(it.get("pos")) * factor, kinds.get(it.get("type", "LEFT"), 0),
                                BORDER_TYPES.index(leader) if leader in BORDER_TYPES else 0, 0)
        return data

    def _para_head(self, head: ET.Element | None) -> bytes:
        if head is None:
            return struct.pack("<IhhI", 0x0C, 0, 50, 0xFFFFFFFF)
        attr = {"LEFT": 0, "CENTER": 1, "RIGHT": 2}.get(head.get("align", "LEFT"), 0)
        attr |= (1 if head.get("useInstWidth") == "1" else 0) << 2
        attr |= (1 if head.get("autoIndent") == "1" else 0) << 3
        attr |= (0 if head.get("textOffsetType", "PERCENT") == "PERCENT" else 1) << 4
        fmt = head.get("numFormat", "DIGIT")
        attr |= (NUM_FORMATS.index(fmt) if fmt in NUM_FORMATS else 0) << 5
        char_pr = _int(head.get("charPrIDRef"), 0xFFFFFFFF)
        char_pr = char_pr if char_pr == 0xFFFFFFFF else self.char_pr_id(head.get("charPrIDRef"), 0)
        return struct.pack("<IhhI", attr, _int(head.get("widthAdjust")), _int(head.get("textOffset"), 50), char_pr)

    def _numbering(self, num: ET.Element) -> bytes:
        heads = {_int(h.get("level"), k + 1): h for k, h in enumerate(num.findall(HH + "paraHead"))}
        data = b""
        for level in range(1, 8):
            h = heads.get(level)
            data += self._para_head(h) + _wstr(h.text or "" if h is not None else "")
        data += struct.pack("<H", _int(num.get("start"), 0))
        data += b"".join(struct.pack("<I", _int(heads[lv].get("start"), 1) if lv in heads else 1) for lv in range(1, 8))
        for level in range(8, 11):  # 5.1.0.0 and later
            h = heads.get(level)
            data += self._para_head(h) + _wstr(h.text or "" if h is not None else "")
        data += b"".join(struct.pack("<I", _int(heads[lv].get("start"), 1) if lv in heads else 1)
                         for lv in range(8, 11))
        return data

    def _bullet(self, bullet: ET.Element) -> bytes:
        data = self._para_head(bullet.find(HH + "paraHead"))
        char = bullet.get("char", "●")[:1] or "●"
        check = bullet.get("checkedChar", "")[:1]
        image = bullet.find(HC + "img") if bullet.get("useImage") == "1" else None
        index = 0
        if image is not None:  # 그림 글머리표: the storage id of the BIN_DATA record (this writer numbers them 1, 2 ... in record order)
            ids = {bid: k + 1 for k, (bid, _) in enumerate(self.bin_items)}
            ref = image.get("binaryItemIDRef")
            if ref not in ids:
                raise R.HwpError(f"picture bullet refers to {ref!r}, which the package does not list")
            index = ids[ref]
        data += struct.pack("<H", ord(char) & 0xFFFF) + struct.pack("<i", index)
        # image info: contrast, brightness, effect, BinItem id [스펙 표 42: 대비, 밝기, 효과, ID]
        data += struct.pack("<bbBH", _int(image.get("contrast")) if image is not None else 0,
                            _int(image.get("bright")) if image is not None else 0, 0, index)
        return data + struct.pack("<H", ord(check) & 0xFFFF if check else 0)

    def _para_shape(self, pp: ET.Element) -> bytes:
        align = pp.find(HH + "align")
        heading = pp.find(HH + "heading")
        if heading is None:  # 개요 8-10: inside an hp:switch of its own
            heading = pp.find(f"{HP}switch/{HP}case/{HH}heading")
        brk = pp.find(HH + "breakSetting")
        auto = pp.find(HH + "autoSpacing")
        border = pp.find(HH + "border")
        # Margins and line spacing: the hp:default branch holds the values
        # in the unit of the binary format (twice the HwpUnitChar case).
        switch = next((s for s in pp.findall(HP + "switch") if s.find(f".//{HH}margin") is not None), None)
        branch = switch.find(HP + "default") if switch is not None else None
        holder = branch if branch is not None else pp
        margin = holder.find(HH + "margin")
        spacing = holder.find(HH + "lineSpacing")

        def m(tag: str) -> int:
            el = margin.find(HC + tag) if margin is not None else None
            return _int(el.get("value")) if el is not None else 0

        attr1 = 0
        attr1 |= H_ALIGN.get(align.get("horizontal", "JUSTIFY") if align is not None else "JUSTIFY", 0) << 2
        if brk is not None:
            attr1 |= {"KEEP_WORD": 0, "HYPHENATION": 1, "BREAK_WORD": 2}.get(brk.get("breakLatinWord", "KEEP_WORD"), 0) << 5
            attr1 |= (1 if brk.get("breakNonLatinWord", "KEEP_WORD") == "KEEP_WORD" else 0) << 7
            attr1 |= (1 if brk.get("widowOrphan") == "1" else 0) << 16
            attr1 |= (1 if brk.get("keepWithNext") == "1" else 0) << 17
            attr1 |= (1 if brk.get("keepLines") == "1" else 0) << 18
            attr1 |= (1 if brk.get("pageBreakBefore") == "1" else 0) << 19
        attr1 |= (1 if pp.get("snapToGrid", "1") == "1" else 0) << 8
        attr1 |= (min(_int(pp.get("condense")), 75) & 0x7F) << 9
        attr1 |= V_ALIGN.get(align.get("vertical", "BASELINE") if align is not None else "BASELINE", 0) << 20
        attr1 |= (1 if pp.get("fontLineHeight") == "1" else 0) << 22
        kind = HEADING.get(heading.get("type", "NONE"), 0) if heading is not None else 0
        level = _int(heading.get("level")) if heading is not None else 0
        attr1 |= kind << 23
        attr1 |= min(level, 6) << 25
        if border is not None:
            attr1 |= (1 if border.get("connect") == "1" else 0) << 28
            attr1 |= (1 if border.get("ignoreMargin") == "1" else 0) << 29
        number_ref = 0
        if kind in (HEADING["NUMBER"], HEADING["BULLET"]):
            ids = self.numbering_id if kind == HEADING["NUMBER"] else self.bullet_id
            ref = heading.get("idRef")
            number_ref = ids(ref, 0 if ref == "0" else None)  # [관찰] 0 is 한글's own numbering (1. / 1.1. ...)
        line_type = LINE_SPACING.get(spacing.get("type", "PERCENT"), 0) if spacing is not None else 0
        line_value = _int(spacing.get("value"), 160) if spacing is not None else 160
        attr1 |= min(line_type, 2)  # the 한글 2007 field knows three kinds
        attr2 = {"BREAK": 0, "SQUEEZE": 1, "KEEP": 2}.get(brk.get("lineWrap", "BREAK") if brk is not None else "BREAK", 0)
        if auto is not None:
            attr2 |= (1 if auto.get("eAsianEng") == "1" else 0) << 4
            attr2 |= (1 if auto.get("eAsianNum") == "1" else 0) << 5
        attr2 |= (1 if pp.get("suppressLineNumbers") in ("1", "true") else 0) << 6  # [참조 구현: hwplib]
        data = struct.pack("<Iiiiiii", attr1, m("left"), m("right"), m("intent"), m("prev"), m("next"), line_value)
        data += struct.pack("<HHH", self.tab_pr_id(pp.get("tabPrIDRef"), 0), number_ref,
                            self.border_fill_id(border.get("borderFillIDRef") if border is not None else None, 1))
        data += struct.pack("<hhhh", *(_int(border.get(k)) if border is not None else 0
                                       for k in ("offsetLeft", "offsetRight", "offsetTop", "offsetBottom")))
        data += struct.pack("<III", attr2, line_type, line_value)
        return data + struct.pack("<I", level)  # 5.1: the full outline/number level (0..9)

    def _style(self, st: ET.Element) -> bytes:
        kind = 0 if st.get("type", "PARA") == "PARA" else 1
        data = _wstr(st.get("name", "")) + _wstr(st.get("engName", ""))
        # [관찰] 한글 writes any 16-bit value here (44284 ...), unsigned
        data += struct.pack("<BBHHH", kind, self.style_id(st.get("nextStyleIDRef"), 0), _u16(st.get("langID"), 1042),
                            self.para_pr_id(st.get("paraPrIDRef"), 0), self.char_pr_id(st.get("charPrIDRef"), 0))
        return data + b"\x00\x00"


# ---------------------------------------------------------------------------
# Body text
# ---------------------------------------------------------------------------


def _ctrl_chars(code: int, ctrl_id: bytes) -> bytes:
    """An 8-WCHAR control in PARA_TEXT: code, the id (as stored), zeros, code."""
    return struct.pack("<H", code) + ctrl_id + b"\x00" * 8 + struct.pack("<H", code)


def _cid(name: str) -> bytes:
    return name.encode("latin-1")[::-1]


class _Para:
    """Collects one paragraph's text, character shapes and controls."""

    def __init__(self) -> None:
        self.text = bytearray()
        self.shapes: list[tuple[int, int]] = []
        self.controls: list[list[R.Record]] = []  # records relative to level 0 (shifted later)
        self.codes = 0
        self.ranges: list[tuple[int, int, int]] = []  # PARA_RANGE_TAG: start, end, tag (type << 24 | data)
        self.open_marks: list[tuple[int, int]] = []  # highlighter starts: (position, colour)

    @property
    def pos(self) -> int:
        return len(self.text) // 2

    def shape(self, char_shape: int) -> None:
        if self.shapes and self.shapes[-1][0] == self.pos:
            self.shapes[-1] = (self.pos, char_shape)
        elif not self.shapes or self.shapes[-1][1] != char_shape:
            self.shapes.append((self.pos, char_shape))

    def chars(self, text: str) -> None:
        self.text += text.encode("utf-16-le")

    def code(self, code: int) -> None:
        self.text += struct.pack("<H", code)
        self.codes |= 1 << code

    def control(self, code: int, ctrl_id: bytes, records: list[R.Record] | None = None,
                info: bytes | None = None) -> None:
        if info is None:
            self.text += _ctrl_chars(code, ctrl_id)
        else:
            self.text += struct.pack("<H", code) + info.ljust(12, b"\x00")[:12] + struct.pack("<H", code)
        self.codes |= 1 << code
        if records is not None:
            self.controls.append(records)


SHAPES = {HP + k: v for k, v in {"rect": "$rec", "ellipse": "$ell", "line": "$lin", "polygon": "$pol", "arc": "$arc",
                                 "curve": "$cur", "container": "$con", "connectLine": "$col",
                                 "textart": "$tat"}.items()}


# SHAPE_COMPONENT_* record offset from SHAPE_COMPONENT_LINE
SHAPE_GEOMETRY = {"line": 0, "rect": 1, "ellipse": 2, "arc": 3, "polygon": 4, "curve": 5, "connectLine": 0,
                  "textart": 12}


class SectionWriter:
    def __init__(self, info: DocInfoWriter, bin_index: dict[str, int]) -> None:
        self.info = info
        self.track = getattr(info, "track_changes", "keep")  #"keep", "final" (deletions dropped) or "original" (insertions dropped)
        self.in_deletion = 0
        self.in_insertion = 0
        self.bin_index = bin_index
        # OLE objects: the package (to read chart parts and OLE fallbacks) and the compound files made for charts,
        # which become BinData items after the ones of the manifest (see hwpx_to_hwp).
        self.package: HwpxPackage | None = None
        self.ole_hrefs: dict[str, str] = {}  # manifest id -> href of an OLE item
        self.new_bins: list[bytes] = []
        self.serials: dict[str, int] = {}
        self.fields: dict[str, tuple[bytes, int, int]] = {}  # field id → (control id, other byte, attribute)
        self.memos: list[tuple[int, list[R.Record]]] = []  # 한글's memos: (number, MEMO_LIST, LIST_HEADER and paragraphs)
        self.memo_ends: dict[str, int] = {}  # field id of a memo → its number

    def records(self, sec: ET.Element) -> list[R.Record]:
        paragraphs = sec.findall(HP + "p")
        if not paragraphs or paragraphs[0].find(f"{HP}run/{HP}secPr") is None:
            raise R.HwpError("구역 정의로 시작하는 문단이 없는 구역은 HWP 5.0 파일에 저장할 수 없습니다.")
        return self.paragraph_list(paragraphs, 0)

    def paragraph_list(self, paragraphs: list[ET.Element], level: int) -> list[R.Record]:
        out: list[R.Record] = []
        for k, p in enumerate(paragraphs):
            out += self.paragraph(p, level, last=k == len(paragraphs) - 1)
        return out

    def paragraph(self, p: ET.Element, level: int, last: bool) -> list[R.Record]:
        para = _Para()
        for run in p.findall(HP + "run"):
            para.shape(self.info.char_pr_id(run.get("charPrIDRef"), 0))
            for child in run:
                self.run_child(para, child, level)
        para.code(13)
        nchars = para.pos
        for start, colour in reversed(para.open_marks):  # a highlighter never closed ends with the paragraph
            para.ranges.append((start, nchars - 1, 2 << 24 | colour))
        mask = para.codes & ~(1 << 13)
        shapes = para.shapes or [(0, 0)]
        if shapes[0][0] != 0:
            shapes.insert(0, (0, shapes[0][1]))
        # drop a trailing shape that starts at the paragraph end only when it repeats
        shapes = [s for k, s in enumerate(shapes) if s[0] < nchars or k == 0]
        brk = (4 if p.get("pageBreak") == "1" else 0) | (8 if p.get("columnBreak") == "1" else 0)
        if any(c[0].data[:4] == _cid("secd") for c in para.controls):
            brk |= 3
        header = struct.pack("<IIHBBHHHI", nchars | (0x80000000 if last else 0), mask,
                             self.info.para_pr_id(p.get("paraPrIDRef"), 0), self.info.style_id(p.get("styleIDRef"), 0),
                             brk, len(shapes), len(para.ranges), 1, 0) + b"\x00\x00"
        out = [_rec(R.TAG_PARA_HEADER, level, header)]
        if nchars > 1:
            out.append(_rec(R.TAG_PARA_TEXT, level + 1, bytes(para.text)))
        out.append(_rec(R.TAG_PARA_CHAR_SHAPE, level + 1, b"".join(struct.pack("<II", *s) for s in shapes)))
        # One line segment; 한글 lays the paragraph out again when it opens the file.
        out.append(_rec(R.TAG_PARA_LINE_SEG, level + 1,
                        struct.pack("<9i", 0, 0, 1000, 1000, 850, 600, 0, 0, 0x60000)))
        if para.ranges:
            out.append(_rec(R.TAG_PARA_RANGE_TAG, level + 1,
                            b"".join(struct.pack("<III", *r) for r in sorted(para.ranges))))
        for ctrl in para.controls:
            out += [R.Record(r.tag, r.level + level + 1, r.data, r.long_size) for r in ctrl]
        return out

    # -- run content --

    def run_child(self, para: _Para, el: ET.Element, level: int) -> None:
        tag = el.tag
        if tag == HP + "t":
            self.text(para, el)
        elif tag in (HP + "markpenBegin", HP + "markpenEnd"):  # 한글 also puts them around controls
            if not self.hidden():
                self.markpen(para, el)
        elif tag == HP + "secPr":
            para.control(2, _cid("secd"), self.section_def(el))
        elif tag == HP + "ctrl":
            for c in el:
                self.ctrl(para, c, level)
        elif tag == HP + "tbl":
            para.control(11, _cid("tbl "), self.table(el))
        elif tag == HP + "pic":
            para.control(11, _cid("gso "), self.picture(el))
        elif tag == HP + "equation":
            para.control(11, _cid("eqed"), self.equation(el))
        elif tag.startswith(HP) and tag[len(HP):] in FORM_TAGS:
            para.control(11, _cid("form"), self.form(el))
        elif tag in SHAPES:
            para.control(11, _cid("gso "), self.drawing_object(el))
        elif tag == HP + "ole":
            para.control(11, _cid("gso "), self.ole(el))
        elif tag == HP + "video":
            para.control(11, _cid("gso "), self.video(el))
        elif tag in (HP + "chart", HP + "switch"):
            self.switch(para, el, level)
        elif tag in (HP + "dutmal", HP + "compose"):
            self.ctrl(para, el, level)
        else:
            raise R.HwpError(f"cannot write {el.tag.split('}')[-1]} to HWP 5.0 yet")

    def hidden(self) -> bool:
        """Text inside a range that the chosen view of the tracked changes leaves out."""
        return (self.track == "final" and self.in_deletion > 0) or (self.track == "original" and self.in_insertion > 0)

    def track_mark(self, para: _Para, c: ET.Element, name: str) -> None:
        deletion, end = TRACK.MARKS[name]
        step = -1 if end else 1
        if deletion:
            self.in_deletion = max(self.in_deletion + step, 0)
        else:
            self.in_insertion = max(self.in_insertion + step, 0)
        if self.track == "keep":
            para.control(TRACK.CODE_END if end else TRACK.CODE_BEGIN, b"",
                         info=TRACK.encode_mark(name, _int(c.get("TcId")), _int(c.get("Id")),
                                                c.get("paraend") == "1")[2:14])

    def text(self, para: _Para, t: ET.Element) -> None:
        if t.text and not self.hidden():
            para.chars(t.text)
        for c in t:
            name = c.tag.split("}")[-1]
            if name in TRACK.MARKS:
                self.track_mark(para, c, name)
            elif self.hidden():
                pass
            elif name == "tab":
                para.control(9, b"", info=struct.pack("<IH", _int(c.get("width")), 0))
            elif name == "lineBreak":
                para.code(10)
            elif name == "nbSpace":
                para.code(30)
            elif name == "fwSpace":
                para.code(31)
            elif name == "hyphen":
                para.code(24)
            elif name == "titleMark":
                para.control(8, b"", info=b"\x00" * 12)  # inline control 8; its 12 info bytes are not documented
            elif name in ("markpenBegin", "markpenEnd"):
                self.markpen(para, c)
            else:
                raise R.HwpError(f"cannot write hp:t/{name} to HWP 5.0 yet")
            if c.tail and not self.hidden():
                para.chars(c.tail)

    @staticmethod
    def markpen(para: _Para, el: ET.Element) -> None:
        """형광펜: a range of the text in PARA_RANGE_TAG, not a character of it."""
        if el.tag == HP + "markpenBegin":
            para.open_marks.append((para.pos, color(el.get("color", "#FFFF00")) & 0xFFFFFF))
        elif para.open_marks:
            start, colour = para.open_marks.pop()
            if para.pos > start:
                para.ranges.append((start, para.pos, 2 << 24 | colour))

    def ctrl(self, para: _Para, c: ET.Element, level: int) -> None:
        name = c.tag.split("}")[-1]
        if name == "colPr":
            para.control(2, _cid("cold"), [self.column_def(c)])
        elif name in ("header", "footer"):
            para.control(16, _cid("head" if name == "header" else "foot"), self.header_footer(c, name))
        elif name in ("footNote", "endNote"):
            para.control(17, _cid("fn  " if name == "footNote" else "en  "), self.note(c))
        elif name == "autoNum":
            para.control(18, _cid("atno"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("atno") + self.auto_number(c))])
        elif name == "pageNum":
            para.control(21, _cid("pgnp"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("pgnp") + self.page_number(c))])
        elif name == "fieldBegin":
            self.field_begin(para, c)
        elif name == "fieldEnd":
            self.field_end(para, c)
        elif name == "bookmark":
            para.control(22, _cid("bokm"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("bokm")),
                                            _rec(R.TAG_CTRL_DATA, 1, self.param_set(c.get("name", "")))])
        elif name == "indexmark":
            keys = [c.find(HP + k) for k in ("firstKey", "secondKey")]
            first, second = ((k.text or "") if k is not None else "" for k in keys)
            para.control(22, _cid("idxm"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("idxm") + _wstr(first) + _wstr(second) + b"\x00\x00")])
        elif name == "hiddenComment":
            para.control(15, _cid("tcmt"), self.hidden_comment(c))
        elif name == "newNum":
            data = _cid("nwno") + struct.pack("<IH", self.number_kind(c.get("numType", "PAGE")), _int(c.get("num"), 1))
            para.control(21, _cid("nwno"), [_rec(R.TAG_CTRL_HEADER, 0, data)])
        elif name == "pageHiding":
            bits = ("hideHeader", "hideFooter", "hideMasterPage", "hideBorder", "hideFill", "hidePageNum")
            attr = sum((1 if c.get(b) == "1" else 0) << k for k, b in enumerate(bits))
            para.control(21, _cid("pghd"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("pghd") + struct.pack("<I", attr))])
        elif name == "pageNumCtrl":
            attr = {"BOTH": 0, "EVEN": 1, "ODD": 2}.get(c.get("pageStartsOn", "BOTH"), 0)
            para.control(21, _cid("pgct"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("pgct") + struct.pack("<I", attr))])
        elif name == "dutmal":
            para.control(23, _cid("tdut"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("tdut") + self.dutmal(c))])
        elif name == "compose":
            para.control(23, _cid("tcps"), [_rec(R.TAG_CTRL_HEADER, 0, _cid("tcps") + self.compose(c))])
        else:
            raise R.HwpError(f"cannot write control {name} to HWP 5.0 yet")

    # -- fields, bookmarks and the other small controls --

    @staticmethod
    def param_set(name: str) -> bytes:
        """CTRL_DATA parameter set holding one string, item 0x4000: a field or bookmark name."""
        raw = name.encode("utf-16-le", "surrogatepass")
        return struct.pack("<HhHHHH", 0x021B, 1, 0, 0x4000, 1, len(raw) // 2) + raw

    @staticmethod
    def list_name(name: str) -> bytes:
        """The name of a cell or text box inside its LIST_HEADER: a 0 byte, or 0xff and the parameter set
        [관찰: hwplib setting-celltext-by-field.hwp, inserting_image_cell.hwp]."""
        return b"\xff" + SectionWriter.param_set(name[:0x7FFF]) if name else b"\0"

    @staticmethod
    def number_kind(kind: str) -> int:
        kinds = {"PAGE": 0, "FOOTNOTE": 1, "ENDNOTE": 2, "PICTURE": 3, "TABLE": 4, "EQUATION": 5}
        if kind not in kinds:
            raise R.HwpError(f"cannot write number type {kind} to HWP 5.0")
        return kinds[kind]

    def field_begin(self, para: _Para, c: ET.Element) -> None:
        """필드 시작 (spec 4.3.10.15): control id, attribute (bit 0 editable, bit 15 changed), other byte
        (the ``Prop`` parameter), command string, instance id and, in 한글's files, a zero DWORD.
        The field's name goes into a child CTRL_DATA."""
        kind = c.get("type", "CLICK_HERE")
        if kind not in FIELD_IDS:
            raise R.HwpError(f"cannot write field type {kind} to HWP 5.0")
        cid = _cid(FIELD_IDS[kind])
        params = {p.get("name"): p for p in c.iter() if p.tag in (HP + "stringParam", HP + "integerParam")}
        prop = _int(params["Prop"].text) if "Prop" in params else (9 if kind == "CLICK_HERE" else 0)
        command = (params["Command"].text or "") if "Command" in params else ""
        if kind == "MEMO":
            from ..app import memo as MEMO

            if not MEMO.WRITE_HWP5:
                raise R.HwpError("cannot write a memo (메모) to HWP 5.0; save as HWPX instead")
            self.memo_begin(para, c, params)
            return
        if not command and kind == "CLICK_HERE":
            guide = (params["Direction"].text or "") if "Direction" in params else ""
            help_ = (params["HelpState"].text or "") if "HelpState" in params else ""
            body = f"Direction:wstring:{len(guide)}:{guide} HelpState:wstring:{len(help_)}:{help_} "
            command = f"Clickhere:set:{len(body)}:{body} "
        attr = (1 if c.get("editable") == "1" else 0) | (FIELD_DIRTY if c.get("dirty") == "1" else 0)
        self.fields[c.get("id", "")] = (cid, prop, attr)
        data = cid + struct.pack("<IB", attr, prop & 0xFF) + _wstr(command)
        data += struct.pack("<II", _int(c.get("id")) & 0xFFFFFFFF, 0)
        records = [_rec(R.TAG_CTRL_HEADER, 0, data)]
        if c.get("name"):
            records.append(_rec(R.TAG_CTRL_DATA, 1, self.param_set(c.get("name", ""))))
        para.control(3, cid, records)

    def memo_begin(self, para: _Para, c: ET.Element, params: dict) -> None:
        """한글's memo (hwp5/memo5.py): a field begin whose CTRL_HEADER is ``%unk`` with the memo command, and a block
        of the memo's paragraphs for the end of the last section (see ``memo_tail``)."""
        from ..app.memo import AUTHOR_MAX

        def text(name: str) -> str:
            return (params[name].text or "") if name in params else ""

        info = M5.parse_command(text("Command"))  # [관찰, public description] 한글 2024's Command is the HWP one
        author = info["author"] if info is not None else text("Author")
        if len(author) > AUTHOR_MAX or any(ch in author for ch in M5.BAD_AUTHOR):
            raise R.HwpError("cannot write this memo author to HWP 5.0 (it has a slash, backslash or semicolon)")
        number = len(self.memos) + 1
        sub = c.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        self.memos.append((number, []))  # the number is taken before the paragraphs are written
        recs = [R.Record(r.tag, r.level, r.data[:22] if r.tag == R.TAG_PARA_HEADER and r.level == 1 else r.data,
                         r.long_size) for r in self.paragraph_list(paragraphs, 1)]  # [관찰] headers of 22 bytes
        self.memos[-1] = (number, [_rec(R.TAG_MEMO_LIST, 1, struct.pack("<I", number)),
                                   _rec(R.TAG_LIST_HEADER, 1, M5.list_header(len(paragraphs)))] + recs)
        self.memo_ends[c.get("id", "")] = number
        if info is not None:  # the Command's time (UTC) is kept as it is
            data = M5.header_data(number, author, "", _int(c.get("id")), (info["low"], info["high"]))
        else:
            from ..app.memo import date_of_iso

            data = M5.header_data(number, author, date_of_iso(text("CreateDateTime")), _int(c.get("id")))
        para.control(3, M5.BEGIN_ID, [_rec(R.TAG_CTRL_HEADER, 0, data)])

    def memo_tail(self) -> list[R.Record]:
        """The memo blocks, to follow the records of the last section."""
        return [r for _, recs in self.memos for r in recs]

    def field_end(self, para: _Para, c: ET.Element) -> None:
        """필드 끝: an inline control whose info is the control id with its last byte replaced by the field's
        other byte, then a DWORD that is 1 when the field is editable or changed (observed in 한글's files)."""
        number = self.memo_ends.get(c.get("beginIDRef", ""))
        if number is not None:
            para.control(4, b"", info=M5.end_info(number))
            return
        cid, prop, attr = self.fields.get(c.get("beginIDRef", ""), (_cid("%clk"), 9, 1))
        flag = 1 if attr & (FIELD_DIRTY | 1) else 0
        para.control(4, b"", info=cid[:3] + bytes([prop & 0xFF]) + struct.pack("<I", flag))

    def hidden_comment(self, c: ET.Element) -> list[R.Record]:
        """숨은 설명: a 4-byte CTRL_HEADER and a note-style list (list header + 8 bytes)."""
        sub = c.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        head = struct.pack("<hHI", len(paragraphs), 0, self.list_property(sub)) + b"\x00" * 8
        return ([_rec(R.TAG_CTRL_HEADER, 0, _cid("tcmt")), _rec(R.TAG_LIST_HEADER, 1, head)]
                + self.shifted(self.paragraph_list(paragraphs, 0), 1))

    def dutmal(self, c: ET.Element) -> bytes:
        """덧말 (spec table 151): main text, ruby text, position, size ratio, option, style, alignment."""
        main, sub = (c.find(HP + k) for k in ("mainText", "subText"))
        pos = {"TOP": 0, "BOTTOM": 1, "CENTER": 2}.get(c.get("posType", "TOP"), 0)
        data = _wstr((main.text or "") if main is not None else "") + _wstr((sub.text or "") if sub is not None else "")
        return data + struct.pack("<5I", pos, _int(c.get("szRatio")), _int(c.get("option")), _int(c.get("styleIDRef")),
                                  H_ALIGN.get(c.get("align", "CENTER"), 3))

    def compose(self, c: ET.Element) -> bytes:
        """글자 겹침 (spec table 150): the characters, frame, inner size, spread flag and a char shape per character."""
        frames = ["CHAR", "SHAPE_CIRCLE", "SHAPE_REVERSAL_CIRCLE", "SHAPE_RECTANGLE", "SHAPE_REVERSAL_RECTANGLE",
                  "SHAPE_TRIANGLE", "SHAPE_REVERSAL_TIRANGLE", "SHAPE_RHOMBUS", "SHAPE_REVERSAL_RHOMBUS"]
        frame = c.get("circleType", "CHAR")
        if frame not in frames:
            raise R.HwpError(f"cannot write compose frame {frame} to HWP 5.0")
        refs = [el.get("prIDRef") for el in c.findall(HP + "charPr")]
        ids = [0xFFFFFFFF if v in (None, "4294967295") else self.info.char_pr_id(v, 0) for v in refs]
        data = _wstr(c.get("composeText", ""))
        data += struct.pack("<BbBB", frames.index(frame), _int(c.get("charSz"), -3),
                            1 if c.get("composeType") == "SPREAD" else 0, len(ids))
        return data + b"".join(struct.pack("<I", i) for i in ids)

    def header_footer(self, c: ET.Element, kind: str) -> list[R.Record]:
        """머리말/꼬리말: CTRL_HEADER (page type, serial) and a 34-byte LIST_HEADER.

        The spec (table 140) puts the text area size in the control; 한글's
        files carry the page type and a 1-based serial in the control and the
        text area size, reference bytes and 16 zero bytes after the list header.
        """
        self.serials[kind] = self.serials.get(kind, 0) + 1
        page = {"BOTH": 0, "EVEN": 1, "ODD": 2}.get(c.get("applyPageType", "BOTH"), 0)
        sub = c.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        get = (lambda k: _int(sub.get(k)) if sub is not None else 0)
        data = struct.pack("<hHI", len(paragraphs), 0, self.list_property(sub))
        data += struct.pack("<IIBB", get("textWidth"), get("textHeight"), get("hasTextRef"), get("hasNumRef"))
        data += b"\x00" * 16
        ctrl_id = _cid("head" if kind == "header" else "foot")
        return ([_rec(R.TAG_CTRL_HEADER, 0, ctrl_id + struct.pack("<II", page, self.serials[kind])),
                 _rec(R.TAG_LIST_HEADER, 1, data)]
                + self.shifted(self.paragraph_list(paragraphs, 0), 1))

    def note(self, c: ET.Element) -> list[R.Record]:
        """각주/미주: number, decoration characters, number shape and instance id, then the list."""
        sub = c.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        fmt = c.find(".//" + HP + "autoNumFormat")
        shape = fmt.get("type", "DIGIT") if fmt is not None else "DIGIT"
        prefix = _char(fmt.get("prefixChar")) if fmt is not None else 0
        suffix = _int(c.get("suffixChar"), _char(fmt.get("suffixChar")) if fmt is not None else 0)
        ctrl_id = _cid("fn  " if c.tag == HP + "footNote" else "en  ")
        data = ctrl_id + struct.pack("<IHHII", _int(c.get("number"), 1), prefix, suffix,
                                     NOTE_FORMATS.get(shape, 0),
                                     _int(c.get("instId")) & 0xFFFFFFFF)
        # A note's list header has 8 bytes after the property (spec 4.3.10.4).
        head = struct.pack("<hHI", len(paragraphs), 0, self.list_property(sub)) + b"\x00" * 8
        return ([_rec(R.TAG_CTRL_HEADER, 0, data), _rec(R.TAG_LIST_HEADER, 1, head)]
                + self.shifted(self.paragraph_list(paragraphs, 0), 1))

    @staticmethod
    def auto_number(c: ET.Element) -> bytes:
        kinds = {"PAGE": 0, "FOOTNOTE": 1, "ENDNOTE": 2, "PICTURE": 3, "TABLE": 4, "EQUATION": 5}
        kind = c.get("numType", "PAGE")
        if kind not in kinds:
            raise R.HwpError(f"cannot write auto number {kind} to HWP 5.0")
        fmt = c.find(HP + "autoNumFormat")
        get = (lambda k, d="": fmt.get(k, d) if fmt is not None else d)
        shape = get("type", "DIGIT")
        attr = kinds[kind] | NOTE_FORMATS.get(shape, 0) << 4
        attr |= (1 if get("supscript") == "1" else 0) << 12
        return struct.pack("<IHHHH", attr, _int(c.get("num"), 1), _char(get("userChar")),
                           _char(get("prefixChar")), _char(get("suffixChar")))

    @staticmethod
    def page_number(c: ET.Element) -> bytes:
        positions = ["NONE", "TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_CENTER", "BOTTOM_RIGHT",
                     "OUTSIDE_TOP", "OUTSIDE_BOTTOM", "INSIDE_TOP", "INSIDE_BOTTOM"]
        pos, shape = c.get("pos", "BOTTOM_CENTER"), c.get("formatType", "DIGIT")
        attr = (NUM_FORMATS.index(shape) if shape in NUM_FORMATS else 0)
        attr |= (positions.index(pos) if pos in positions else 5) << 8
        # user symbol, prefix, suffix, then the side character (spec: "always '-'").
        return struct.pack("<IHHHH", attr, 0, 0, 0, _char(c.get("sideChar")))

    # -- objects --

    def object_common(self, el: ET.Element, ctrl_id: bytes, numbering: int) -> bytes:
        """CTRL_HEADER data shared by tables, pictures and drawing objects (spec table 69)."""
        sz = el.find(HP + "sz")
        pos = el.find(HP + "pos")
        out = el.find(HP + "outMargin")
        g = (lambda e, k, d="0": e.get(k, d) if e is not None else d)
        attr = 1 if g(pos, "treatAsChar") == "1" else 0
        attr |= (1 if g(pos, "affectLSpacing") == "1" else 0) << 2
        attr |= {"PAPER": 0, "PAGE": 1, "PARA": 2}.get(g(pos, "vertRelTo", "PARA"), 2) << 3
        aligns = {"TOP": 0, "LEFT": 0, "CENTER": 1, "BOTTOM": 2, "RIGHT": 2, "INSIDE": 3, "OUTSIDE": 4}
        attr |= aligns.get(g(pos, "vertAlign", "TOP"), 0) << 5
        attr |= {"PAPER": 0, "PAGE": 1, "COLUMN": 2, "PARA": 3}.get(g(pos, "horzRelTo", "COLUMN"), 2) << 8
        attr |= aligns.get(g(pos, "horzAlign", "LEFT"), 0) << 10
        attr |= (1 if g(pos, "flowWithText") == "1" else 0) << 13
        attr |= (1 if g(pos, "allowOverlap") == "1" else 0) << 14
        attr |= {"PAPER": 0, "PAGE": 1, "COLUMN": 2, "PARA": 3, "ABSOLUTE": 4}.get(g(sz, "widthRelTo", "ABSOLUTE"), 4) << 15
        attr |= {"PAPER": 0, "PAGE": 1, "ABSOLUTE": 2}.get(g(sz, "heightRelTo", "ABSOLUTE"), 2) << 18
        attr |= (1 if g(sz, "protect") == "1" else 0) << 20
        # Text wrap as 한글 stores it (the spec's table 70 lists six values;
        # files use 0 square, 1 top-and-bottom, 2 behind, 3 in front).
        wraps = {"SQUARE": 0, "TIGHT": 0, "THROUGH": 0, "TOP_AND_BOTTOM": 1, "BEHIND_TEXT": 2, "IN_FRONT_OF_TEXT": 3}
        attr |= wraps.get(el.get("textWrap", "TOP_AND_BOTTOM"), 1) << 21
        attr |= {"BOTH_SIDES": 0, "LEFT_ONLY": 1, "RIGHT_ONLY": 2, "LARGEST_ONLY": 3}.get(el.get("textFlow", "BOTH_SIDES"), 0) << 24
        attr |= numbering << 26
        if el.find(HP + "caption") is not None:
            attr |= 1 << 29  # every object 한글 saved with a caption has it, none without [관찰: hwplib samples]
        comment = el.find(HP + "shapeComment")
        text = (comment.text or "") if comment is not None else ""
        data = ctrl_id + struct.pack(
            "<IiiIIi4HIi", attr, _s32(g(pos, "vertOffset")), _s32(g(pos, "horzOffset")), _int(g(sz, "width")),
            _int(g(sz, "height")), _s32(el.get("zOrder")),
            *(_u16(g(out, k)) for k in ("left", "right", "top", "bottom")),
            # [스펙 표 69] 쪽 나눔 방지: OWPML's "keep the object and its anchor on one page" [추정]
            _int(el.get("id")) & 0xFFFFFFFF, 1 if g(pos, "holdAnchorAndSO") == "1" else 0)
        return data + _wstr(text)

    def shape_component(self, el: ET.Element, ctrl_id: bytes, top: bool = True, text: bool = False) -> bytes:
        """SHAPE_COMPONENT data (spec tables 82-86) for a drawing object.

        A top-level object repeats its control id, one inside a container
        writes it once. Every picture 한글 saved has bits 19, 26 and 29 set in
        the flip field besides the two flip bits (other shapes bit 19, and bit 24
        when they hold text); they are not described in the spec, so they are
        copied as observed.
        """
        def size(tag: str) -> tuple[int, int]:
            e = el.find(HP + tag)
            return (_int(e.get("width")), _int(e.get("height"))) if e is not None else (0, 0)

        offset, flip, rot = (el.find(HP + k) for k in ("offset", "flip", "rotationInfo"))
        org, cur = size("orgSz"), size("curSz")
        if cur == (0, 0):  # hwpxlib writes 0 x 0 for shapes it did not lay out
            cur = org if org != (0, 0) else size("sz")
        if org == (0, 0):
            org = cur
        attr = 0x24080000 if ctrl_id == _cid("$pic") else 0x80000
        attr |= 0x1000000 if text else 0
        if flip is not None:
            attr |= (1 if flip.get("horizontal") == "1" else 0) | (2 if flip.get("vertical") == "1" else 0)
        data = ctrl_id * (2 if top else 1) + struct.pack(
            "<iiHHIIIII", _s32(offset.get("x")) if offset is not None else 0,
            _s32(offset.get("y")) if offset is not None else 0, _int(el.get("groupLevel")), 1, *org, *cur, attr)
        data += struct.pack("<hii", _int(rot.get("angle")) if rot is not None else 0,
                            _s32(rot.get("centerX")) if rot is not None else cur[0] // 2,
                            _s32(rot.get("centerY")) if rot is not None else cur[1] // 2)
        render = el.find(HP + "renderingInfo")
        matrices = list(render) if render is not None else []
        trans = next((m for m in matrices if m.tag == HC + "transMatrix"), None)
        scales = [m for m in matrices if m.tag == HC + "scaMatrix"]
        rots = [m for m in matrices if m.tag == HC + "rotMatrix"]
        if not scales:
            scales, rots = [None], [None]

        def matrix(m: ET.Element | None) -> bytes:
            values = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
            if m is not None:
                values = [float(m.get(f"e{k}", values[k - 1])) for k in range(1, 7)]
            return struct.pack("<6d", *values)

        data += struct.pack("<H", len(scales)) + matrix(trans)
        for k, s in enumerate(scales):
            data += matrix(s) + matrix(rots[k] if k < len(rots) else None)
        return data

    def picture(self, pic: ET.Element) -> list[R.Record]:
        numbering = {"NONE": 0, "PICTURE": 1, "TABLE": 2, "EQUATION": 3}.get(pic.get("numberingType", "PICTURE"), 1)
        return ([_rec(R.TAG_CTRL_HEADER, 0, self.object_common(pic, _cid("gso "), numbering))]
                + self.caption(pic) + self.shifted(self.picture_component(pic, True), 1))

    def picture_component(self, pic: ET.Element, top: bool) -> list[R.Record]:
        """SHAPE_COMPONENT and SHAPE_COMPONENT_PICTURE of a picture (level 0 and 1)."""
        rect = pic.find(HP + "imgRect")
        points = [rect.find(HC + f"pt{k}") for k in range(4)] if rect is not None else [None] * 4
        cur = pic.find(HP + "curSz")
        w, h = (_int(cur.get("width")), _int(cur.get("height"))) if cur is not None else (0, 0)
        defaults = [(0, 0), (w, 0), (w, h), (0, h)]
        coords = [v for k, p in enumerate(points)
                  for v in ((_int(p.get("x")), _int(p.get("y"))) if p is not None else defaults[k])]
        clip, margin, dim, img = (pic.find(HP + k) for k in ("imgClip", "inMargin", "imgDim", "img"))
        if img is None:
            img = pic.find(HC + "img")
        if img is None or img.get("binaryItemIDRef") not in self.bin_index:
            raise R.HwpError("picture refers to an image that is not in the package")
        dim_w = _int(dim.get("dimwidth")) if dim is not None else 0
        dim_h = _int(dim.get("dimheight")) if dim is not None else 0
        effects = {"REAL_PIC": 0, "GRAY_SCALE": 1, "BLACK_WHITE": 2, "PATTERN8x8": 3}
        line = pic.find(HP + "lineShape")
        # Border: colour, width, attribute (spec table 86). 한글 writes 0xC0000001 (solid, arrow flags) for a
        # picture without a border and 0 for some old ones; a real border keeps the line attribute as it is.
        if line is not None:
            data = struct.pack("<IiI", color(line.get("color", "#000000")), _int(line.get("width")), self.line_attr(line))
        else:
            data = struct.pack("<iiI", 0, 0, 0)
        data += struct.pack("<8i", *coords)
        data += struct.pack("<4i", *(_int(clip.get(k)) if clip is not None else d
                                     for k, d in (("left", 0), ("top", 0), ("right", dim_w), ("bottom", dim_h))))
        data += struct.pack("<4H", *(_u16(margin.get(k)) if margin is not None else 0
                                     for k in ("left", "right", "top", "bottom")))
        data += struct.pack("<bbBH", _int(img.get("contrast")), _int(img.get("bright")),
                            effects.get(img.get("effect", "REAL_PIC"), 0), self.bin_index[img.get("binaryItemIDRef")])
        # The byte after the picture info is the border's transparency [스펙]. A picture without a border has no use
        # for it, so it carries the picture's own transparency (hc:img@alpha) there [추정, see docs/editor-notes.md].
        bordered = line is not None and _int(line.get("width")) > 0
        data += struct.pack("<BI", _alpha(line) if bordered else _alpha(img),
                            _int(pic.get("instid")) & 0xFFFFFFFF)
        # Picture effects, then the original image size (spec table 116; 한글 omits the alpha byte).
        data += self.picture_effects(pic.find(HP + "effects")) + struct.pack("<II", dim_w, dim_h)
        return [_rec(R.TAG_SHAPE_COMPONENT, 0, self.shape_component(pic, _cid("$pic"), top)),
                _rec(R.TAG_SHAPE_COMPONENT_PICTURE, 1, data)]

    # -- OLE objects and charts --

    OLE_KINDS = ["UNKNOWN", "EMBEDDED", "LINK", "STATIC", "EQUATION"]
    OLE_ASPECTS = {"CONTENT": 1, "THUMB_NAIL": 2, "ICON": 4, "DOC_PRINT": 8}

    def ole(self, el: ET.Element) -> list[R.Record]:
        """An ``hp:ole``: the gso control with SHAPE_COMPONENT ($ole) and SHAPE_COMPONENT_OLE (spec 4.3.9.5)."""
        numbering = {"NONE": 0, "PICTURE": 1, "TABLE": 2, "EQUATION": 3}.get(el.get("numberingType", "PICTURE"), 1)
        out = [_rec(R.TAG_CTRL_HEADER, 0, self.object_common(el, _cid("gso "), numbering))] + self.caption(el)
        return out + self.shifted(self.ole_component(el, True), 1)

    def ole_component(self, el: ET.Element, top: bool, bin_id: int | None = None, kind: int | None = None) -> list[R.Record]:
        ref = el.get("binaryItemIDRef")
        if bin_id is None:
            if ref not in self.bin_index:
                raise R.HwpError("an OLE object refers to data that is not in the package")
            bin_id = self.bin_index[ref]
        extent = el.find(HC + "extent")
        org = el.find(HP + "orgSz")
        ex, ey = ((_int(extent.get("x")), _int(extent.get("y"))) if extent is not None else
                  (_int(org.get("width")), _int(org.get("height"))) if org is not None else (7200, 7200))
        if kind is None:
            kind = self.OLE_KINDS.index(el.get("objectType")) if el.get("objectType") in self.OLE_KINDS else 1
        attr = self.OLE_ASPECTS.get(el.get("drawAspect", "CONTENT"), 1) | (1 if el.get("hasMoniker") == "1" else 0) << 8
        attr |= (_int(el.get("eqBaseLine")) & 0x7F) << 9 | kind << 16
        line = el.find(HP + "lineShape")
        if line is not None and line.get("style", "NONE") != "NONE":
            border = struct.pack("<IiI", color(line.get("color", "#000000")), _int(line.get("width")), self.line_attr(line))
        else:
            border = struct.pack("<IiI", 0, 0, 0)
        data = struct.pack("<IiiH", attr, ex, ey, bin_id) + border
        return [_rec(R.TAG_SHAPE_COMPONENT, 0, self.shape_component(el, _cid("$ole"), top)),
                _rec(R.TAG_SHAPE_COMPONENT_OLE, 1, data)]

    has_video = False

    def video(self, el: ET.Element) -> list[R.Record]:
        """An ``hp:video``: the gso control with SHAPE_COMPONENT ($vid) and HWPTAG_VIDEO_DATA (spec 4.3.9.8)."""
        numbering = {"NONE": 0, "PICTURE": 1, "TABLE": 2, "EQUATION": 3}.get(el.get("numberingType", "PICTURE"), 1)
        out = [_rec(R.TAG_CTRL_HEADER, 0, self.object_common(el, _cid("gso "), numbering))] + self.caption(el)
        return out + self.shifted(self.video_component(el, True), 1)

    def video_component(self, el: ET.Element, top: bool, file_id: int | None = None, poster_id: int | None = None) -> list[R.Record]:
        """SHAPE_COMPONENT ($vid) and its VIDEO_DATA record. The ids are BinData storage ids (looked up from the
        ``fileIDRef`` / ``imageIDRef`` of the element unless given); a missing thumbnail is written as 0 [추정]."""
        from ..app import video as VID

        web = (el.get("videotype") or el.get("videoType") or "").lower() == "web"
        if not web and file_id is None:
            ref = el.get("fileIDRef")
            if ref not in self.bin_index:
                raise R.HwpError("a video refers to a file that is not in the package")
            file_id = self.bin_index[ref]
        if poster_id is None:
            poster_id = self.bin_index.get(el.get("imageIDRef", ""), 0)
        self.has_video = True
        data = VID.record_data("web" if web else "local", file_id or 0, poster_id, el.get("tag", ""))
        return [_rec(R.TAG_SHAPE_COMPONENT, 0, self.shape_component(el, _cid("$vid"), top)),
                _rec(R.TAG_VIDEO_DATA, 1, data)]

    def switch(self, para: _Para, el: ET.Element, level: int) -> None:
        """``hp:switch`` as 한글 2018+ writes charts: ``hp:case`` holds the ``hp:chart``, ``hp:default`` an ``hp:ole``.

        A chart becomes the OLE object of the old format: a compound file whose ``OOXMLChartContents`` stream is the
        chart part [스펙 4.3.9.6]. When the default branch has the OLE storage 한글 saved, that storage is kept
        and only its chart stream is replaced if the part differs.
        """
        chart = el if el.tag == HP + "chart" else el.find(f"{HP}case/{HP}chart")
        if chart is None:
            for branch in ("default", "case"):
                inner = el.find(HP + branch)
                if inner is not None and len(inner):
                    for child in inner:
                        self.run_child(para, child, level)
                    return
            raise R.HwpError("cannot write an empty hp:switch to HWP 5.0")
        fallback = el.find(f"{HP}default/{HP}ole") if el.tag == HP + "switch" else None
        para.control(11, _cid("gso "), self.chart(chart, fallback))

    def chart(self, el: ET.Element, fallback: ET.Element | None) -> list[R.Record]:
        from .. import ole as OLE
        if self.package is None:
            raise R.HwpError("a chart can only be written from a package")
        name = el.get("chartIDRef", "")
        if name not in self.package:
            raise R.HwpError(f"the chart part {name!r} is missing from the package")
        xml = self.package.read(name)
        base = None
        if fallback is not None and fallback.get("binaryItemIDRef") in self.ole_hrefs:
            base = self.package.read(self.ole_hrefs[fallback.get("binaryItemIDRef")])
        sz = el.find(HP + "sz")
        size = (int(sz.get("width", "0")), int(sz.get("height", "0"))) if sz is not None else None
        data = OLE.chart_storage(xml, base, size if size and all(size) else None)
        if base is not None and data == base:
            bin_id = self.bin_index[fallback.get("binaryItemIDRef")]
        else:
            self.new_bins.append(data)
            bin_id = len(self.bin_index) + len(self.new_bins)
        numbering = {"NONE": 0, "PICTURE": 1, "TABLE": 2, "EQUATION": 3}.get(el.get("numberingType", "PICTURE"), 1)
        out = [_rec(R.TAG_CTRL_HEADER, 0, self.object_common(el, _cid("gso "), numbering))] + self.caption(el)
        # 한글 writes the chart's OLE record with kind 0 (unknown) and 7200 x 7200 as its extent [관찰: basic_차트.hwp].
        return out + self.shifted(self.ole_component(el, True, bin_id, 0), 1)

    # -- drawing objects --

    @staticmethod
    def line_attr(line: ET.Element) -> int:
        """Line attribute (spec table 87): type, end cap, arrow shapes and sizes, arrow fill flags."""
        style = line.get("style", "SOLID")
        if style not in BORDER_TYPES:
            raise R.HwpError(f"cannot write line style {style} to HWP 5.0")
        head, tail = line.get("headStyle", "NORMAL"), line.get("tailStyle", "NORMAL")
        if head not in ARROWS or tail not in ARROWS:
            raise R.HwpError(f"cannot write arrow {head}/{tail} to HWP 5.0")
        head_size, tail_size = line.get("headSz", "MEDIUM_MEDIUM"), line.get("tailSz", "MEDIUM_MEDIUM")
        attr = BORDER_TYPES.index(style) | (1 if line.get("endCap") == "FLAT" else 0) << 6
        attr |= ARROWS.index(head) << 10 | ARROWS.index(tail) << 16
        attr |= (ARROW_SIZES.index(head_size) if head_size in ARROW_SIZES else 4) << 22
        attr |= (ARROW_SIZES.index(tail_size) if tail_size in ARROW_SIZES else 4) << 26
        attr |= (1 if line.get("headfill", "1") == "1" else 0) << 30 | (1 if line.get("tailfill", "1") == "1" else 0) << 31
        return attr

    def shape_tail(self, el: ET.Element) -> bytes:
        """Line (13 bytes), fill and shadow (22 bytes) that follow the matrices of a drawing object."""
        line = el.find(HP + "lineShape")
        if line is not None:
            outline = {"NORMAL": 0, "OUTER": 1, "INNER": 2}.get(line.get("outlineStyle", "NORMAL"), 0)
            data = struct.pack("<IiIB", color(line.get("color", "#000000")), _int(line.get("width")),
                               self.line_attr(line), outline)
        else:
            data = struct.pack("<IiIB", 0, 0, 0, 0)
        data += fill_bytes(el.find(HC + "fillBrush"), self.bin_index)
        shadow = el.find(HP + "shadow")
        if shadow is None:
            return data + SX.shadow_bytes(None)
        kind = shadow.get("type", "NONE")
        if kind not in SX.SHADOW_TYPES:
            raise R.HwpError(f"cannot write shape shadow {kind} to HWP 5.0")
        c = shadow.get("color", "#B2B2B2")
        return data + SX.shadow_bytes({"type": kind, "color": c if len(c) == 7 and c[0] == "#" else "#B2B2B2",
                                       "offsetX": _int(shadow.get("offsetX")), "offsetY": _int(shadow.get("offsetY")),
                                       "alpha": _int(shadow.get("alpha"))})

    def caption(self, el: ET.Element) -> list[R.Record]:
        """캡션: a LIST_HEADER (level 1) right after the CTRL_HEADER and before the object's own records.

        Layout seen in 한글's files: list header (8 bytes), caption attribute (bits 0-1 side - left, right, top,
        bottom - and bit 2 full size), caption width, gap to the object (u16), text width, and 8 zero bytes.
        """
        cap = el.find(HP + "caption")
        if cap is None:
            return []
        sub = cap.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        side = {"LEFT": 0, "RIGHT": 1, "TOP": 2, "BOTTOM": 3}.get(cap.get("side", "BOTTOM"), 3)
        attr = side | (4 if cap.get("fullSz") == "1" else 0)
        data = struct.pack("<hHI", len(paragraphs), 0, self.list_property(sub))
        data += struct.pack("<IIHI", attr, _int(cap.get("width")), _int(cap.get("gap")), _int(cap.get("lastWidth")))
        data += b"\x00" * 8
        return [_rec(R.TAG_LIST_HEADER, 1, data)] + self.shifted(self.paragraph_list(paragraphs, 0), 1)

    def drawing_object(self, el: ET.Element) -> list[R.Record]:
        numbering = {"NONE": 0, "PICTURE": 1, "TABLE": 2, "EQUATION": 3}.get(el.get("numberingType", "PICTURE"), 1)
        out = [_rec(R.TAG_CTRL_HEADER, 0, self.object_common(el, _cid("gso "), numbering))] + self.caption(el)
        return out + self.shifted(self.shape_records(el, True), 1)

    @staticmethod
    def point(el: ET.Element, tag: str) -> tuple[int, int]:
        e = el.find(HC + tag)
        return (_s32(e.get("x")), _s32(e.get("y"))) if e is not None else (0, 0)

    def shape_records(self, el: ET.Element, top: bool) -> list[R.Record]:
        """SHAPE_COMPONENT (level 0) with its text box and geometry records (level 1); a container nests its children."""
        name = el.tag.split("}")[-1]
        if name == "pic":
            return self.picture_component(el, top)
        if name == "ole":
            return self.ole_component(el, top)
        if name == "video":
            return self.video_component(el, top)
        if el.tag not in SHAPES:
            raise R.HwpError(f"cannot write {name} to HWP 5.0 yet")
        ctrl_id = _cid(SHAPES[el.tag])
        if name == "container":
            children = [c for c in el if c.tag in SHAPES or c.tag in (HP + "pic", HP + "ole", HP + "video")]
            ids = [_cid("$pic") if c.tag == HP + "pic" else _cid("$ole") if c.tag == HP + "ole"
                   else _cid("$vid") if c.tag == HP + "video" else _cid(SHAPES[c.tag]) for c in children]
            data = self.shape_component(el, ctrl_id, top) + struct.pack("<H", len(ids)) + b"".join(ids)
            out = [_rec(R.TAG_SHAPE_COMPONENT, 0, data + struct.pack("<I", 0))]
            for c in children:
                out += self.shifted(self.shape_records(c, False), 1)
            return out
        draw = el.find(HP + "drawText")
        data = self.shape_component(el, ctrl_id, top, text=draw is not None) + self.shape_tail(el)
        out = [_rec(R.TAG_SHAPE_COMPONENT, 0, data)]
        if name == "rect" and top:
            out.append(_rec(R.TAG_CTRL_DATA, 1, b"\x00" * 6))  # an empty parameter set, as 한글 writes after rectangles
        if draw is not None:
            out += self.shifted(self.text_box(draw), 1)
        out.append(_rec(R.TAG_SHAPE_COMPONENT_LINE + SHAPE_GEOMETRY[name], 1, self.geometry(el, name)))
        return out

    def text_box(self, draw: ET.Element) -> list[R.Record]:
        """글상자 글: a LIST_HEADER (8 bytes, four margins, text width, 8 zero bytes, editable
        in forms, the field name) and the paragraphs (spec table 89)."""
        sub = draw.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        margin = draw.find(HP + "textMargin")
        data = struct.pack("<hHI", len(paragraphs), 0, self.list_property(sub))
        data += struct.pack("<4H", *(_u16(margin.get(k), 283) if margin is not None else 283
                                     for k in ("left", "right", "top", "bottom")))
        data += struct.pack("<I", _int(draw.get("lastWidth")))
        link = _hwp5_link(sub)
        data += struct.pack("<II", *(link or (0, 0)))  # 글상자 연결 [관찰: 한글 뷰어, docs/hwp5-notes.md]
        data += struct.pack("<i", draw.get("editable") == "1") + self.list_name(draw.get("name", ""))
        return [_rec(R.TAG_LIST_HEADER, 0, data)] + self.paragraph_list(paragraphs, 0)

    def geometry(self, el: ET.Element, name: str) -> bytes:
        """The shape-specific record: line, rectangle, ellipse, arc, polygon or curve (spec 4.3.9.2)."""
        pt = self.point
        if name == "line":
            return struct.pack("<4iI", *pt(el, "startPt"), *pt(el, "endPt"), 1 if el.get("isReverseHV") == "1" else 0)
        if name == "rect":
            corners = [v for k in range(4) for v in pt(el, f"pt{k}")]
            return struct.pack("<B8i", min(_int(el.get("ratio")), 100), *corners)
        if name in ("ellipse", "arc"):
            kinds = {"NORMAL": 0, "PIE": 1, "CHORD": 2}
            arc = (el.get("arcType") if name == "ellipse" else el.get("type")) or "NORMAL"
            if arc not in kinds:
                raise R.HwpError(f"cannot write arc type {arc} to HWP 5.0")
            common = [*pt(el, "center"), *pt(el, "ax1"), *pt(el, "ax2")]
            if name == "arc":
                return struct.pack("<B6i", kinds[arc], *common)
            attr = (1 if el.get("intervalDirty") == "1" else 0) | (2 if el.get("hasArcPr") == "1" else 0)
            attr |= kinds[arc] << 2
            return struct.pack("<I14i", attr, *common, *pt(el, "start1"), *pt(el, "end1"), *pt(el, "start2"),
                               *pt(el, "end2"))
        if name == "polygon":
            points = [(_s32(p.get("x")), _s32(p.get("y"))) for p in el.findall(HC + "pt")]
            return struct.pack("<i", len(points)) + b"".join(struct.pack("<ii", *p) for p in points)
        if name == "curve":
            points, kinds = [], []
            for k, seg in enumerate(el.findall(HP + "seg")):
                if k == 0:
                    points.append((_s32(seg.get("x1")), _s32(seg.get("y1"))))
                points.append((_s32(seg.get("x2")), _s32(seg.get("y2"))))
                kinds.append(1 if seg.get("type", "CURVE") == "CURVE" else 0)
            data = struct.pack("<i", len(points)) + b"".join(struct.pack("<ii", *p) for p in points)
            return data + bytes(kinds) + b"\x00" * 4
        if name == "connectLine":
            return SX.connect_record(SX.connect_from_element(el))
        if name == "textart":
            cur = el.find(HP + "curSz")
            size = (_int(cur.get("width")), _int(cur.get("height"))) if cur is not None else (0, 0)
            ta = SX.textart_from_element(el)
            if not ta["text"]:
                raise R.HwpError("내용이 없는 글맵시는 HWP 5.0 파일에 저장할 수 없습니다.")
            return SX.textart_record(ta, size)
        raise R.HwpError(f"cannot write {name} to HWP 5.0 yet")

    def form(self, el: ET.Element) -> list[R.Record]:
        """양식 개체: CTRL_HEADER ``form`` (object common attributes) and its FORM_OBJECT record (see formobj.py)."""
        f = FO.form_from_element(el, HP)
        if f.kind == "scrollBar":
            raise R.HwpError(FO.SCROLLBAR_REFUSED)
        return [_rec(R.TAG_CTRL_HEADER, 0, self.object_common(el, _cid("form"), 0)),
                _rec(FO.TAG_FORM_OBJECT, 1, FO.new_record(f))]

    def equation(self, eq: ET.Element) -> list[R.Record]:
        """수식: CTRL_HEADER ``eqed`` (object common attributes), optional caption, EQEDIT.

        EQEDIT: attribute (bit 0 = line mode), script, size, colour, base line, a zero WORD, version and
        font name as strings (spec table 105 lacks the WORD and the string lengths).
        """
        script = eq.find(HP + "script")
        text = (script.text or "") if script is not None else ""
        data = struct.pack("<I", 1 if eq.get("lineMode") == "LINE" else 0) + _wstr(text)
        data += struct.pack("<IIhH", _int(eq.get("baseUnit"), 1000), color(eq.get("textColor", "#000000")),
                            _int(eq.get("baseLine")), 0)
        data += _wstr(eq.get("version", "Equation Version 60")) + _wstr(eq.get("font", "HYhwpEQ"))
        numbering = {"NONE": 0, "PICTURE": 1, "TABLE": 2, "EQUATION": 3}.get(eq.get("numberingType", "EQUATION"), 3)
        return ([_rec(R.TAG_CTRL_HEADER, 0, self.object_common(eq, _cid("eqed"), numbering))]
                + self.caption(eq) + [_rec(R.TAG_EQEDIT, 1, data)])

    @staticmethod
    def picture_effects(effects: ET.Element | None) -> bytes:
        """그림 효과 (spec tables 108-115): a flag word, then shadow, glow, soft edge, reflection.

        Layouts were checked against 한글's files: the reflection block is 56
        bytes (the spec says 53), and a color effect type is stored as its
        table 115 value + 500 (SAT_MOD 16 → 516).
        """
        if effects is None or len(effects) == 0:
            return struct.pack("<I", 0)
        order = ["shadow", "glow", "softEdge", "reflection"]
        found = {}
        for e in effects:
            name = e.tag.split("}")[-1]
            if name not in order:
                raise R.HwpError(f"cannot write picture effect {name} to HWP 5.0")
            found[name] = e

        def f(e: ET.Element | None, key: str, default: float = 0.0) -> float:
            return float(e.get(key, default)) if e is not None else default

        def pair(e: ET.Element, tag: str, default: float) -> tuple[float, float]:
            c = e.find(HP + tag)
            return f(c, "x", default), f(c, "y", default)

        def effect_color(e: ET.Element) -> bytes:
            c = e.find(HP + "effectsColor")
            if c is None:
                return struct.pack("<iII", 0, 0, 0)
            if c.get("type", "RGB") != "RGB":
                raise R.HwpError(f"cannot write {c.get('type')} effect colors to HWP 5.0")
            rgb = c.find(HP + "rgb")
            r, g, b = ((_int(rgb.get(k)) & 0xFF for k in ("r", "g", "b")) if rgb is not None else (0, 0, 0))
            mods = c.findall(HP + "effect")
            # 0x00rrggbb as the spec says (not COLORREF): checked in 한글 with a gold glow.
            out = struct.pack("<iII", 0, r << 16 | g << 8 | b, len(mods))
            for m in mods:
                kind = m.get("type", "")
                if kind not in COLOR_EFFECTS:
                    raise R.HwpError(f"cannot write color effect {kind} to HWP 5.0")
                out += struct.pack("<if", COLOR_EFFECTS.index(kind) + 500, f(m, "value"))
            return out

        def align(e: ET.Element) -> int:
            value = e.get("alignStyle", "CENTER")
            return ALIGN_STYLES.index(value) if value in ALIGN_STYLES else 4

        flags, out = 0, b""
        if "shadow" in found:
            e = found["shadow"]
            flags |= 1
            out += struct.pack("<iffffiffffi", 1 if e.get("style") == "INSIDE" else 0, f(e, "alpha"), f(e, "radius"),
                               f(e, "direction"), f(e, "distance"), align(e), *pair(e, "skew", 0.0),
                               *pair(e, "scale", 1.0), _int(e.get("rotationStyle")))
            out += effect_color(e)
        if "glow" in found:
            e = found["glow"]
            flags |= 2
            out += struct.pack("<ff", f(e, "alpha"), f(e, "radius")) + effect_color(e)
        if "softEdge" in found:
            flags |= 4
            out += struct.pack("<f", f(found["softEdge"], "radius"))
        if "reflection" in found:
            e = found["reflection"]
            flags |= 8
            alpha, pos = e.find(HP + "alpha"), e.find(HP + "pos")
            out += struct.pack("<ifffffffifffff", align(e), f(e, "radius"), f(e, "direction"), f(e, "distance"),
                               *pair(e, "skew", 0.0), *pair(e, "scale", 1.0), _int(e.get("rotationStyle")),
                               f(alpha, "start"), f(pos, "start"), f(alpha, "end"), f(pos, "end"),
                               f(e, "fadeDirection"))
        return struct.pack("<I", flags) + out

    def table(self, tbl: ET.Element) -> list[R.Record]:
        rows = tbl.findall(HP + "tr")
        n_rows, n_cols = _int(tbl.get("rowCnt"), len(rows)), _int(tbl.get("colCnt"))
        inner = tbl.find(HP + "inMargin")
        margins = [_u16(inner.get(k)) if inner is not None else 0 for k in ("left", "right", "top", "bottom")]
        attr = {"NONE": 0, "TABLE": 1, "CELL": 2}.get(tbl.get("pageBreak", "CELL"), 2)
        attr |= (1 if tbl.get("repeatHeader") == "1" else 0) << 2
        table_data = struct.pack("<IHHH4H", attr, n_rows, n_cols, _int(tbl.get("cellSpacing")), *margins)
        table_data += b"".join(struct.pack("<H", len(tr.findall(HP + "tc"))) for tr in rows)
        zones = tbl.findall(HP + "cellzoneList/" + HP + "cellzone")  # start row, col, end row, col, fill [관찰: 한글 뷰어] (스펙 표 79 names the columns first)
        table_data += struct.pack("<HH", self.info.border_fill_id(tbl.get("borderFillIDRef"), 1), len(zones))
        for z in zones:
            table_data += struct.pack("<5H", *(_int(z.get(k)) for k in ("startRowAddr", "startColAddr", "endRowAddr", "endColAddr")),
                                      self.info.border_fill_id(z.get("borderFillIDRef"), 1))
        out = ([_rec(R.TAG_CTRL_HEADER, 0, self.object_common(tbl, _cid("tbl "), 2))] + self.caption(tbl)
               + [_rec(R.TAG_TABLE, 1, table_data)])
        for tr in rows:
            for tc in tr.findall(HP + "tc"):
                out += self.cell(tc, inner)
        return out

    def cell(self, tc: ET.Element, table_margin: ET.Element | None = None) -> list[R.Record]:
        sub = tc.find(HP + "subList")
        paragraphs = _paragraphs(sub)
        addr, span, size, margin = (tc.find(HP + k) for k in ("cellAddr", "cellSpan", "cellSz", "cellMargin"))
        prop = self.list_property(sub)
        prop |= (1 if tc.get("hasMargin") == "1" else 0) << 16
        prop |= (1 if tc.get("protect") == "1" else 0) << 17
        prop |= (1 if tc.get("header") == "1" else 0) << 18
        prop |= (1 if tc.get("editable") == "1" else 0) << 19
        width = _int(size.get("width")) if size is not None else 0
        data = struct.pack("<hHI", len(paragraphs), 0, prop)
        data += struct.pack("<4H", _int(addr.get("colAddr")) if addr is not None else 0,
                            _int(addr.get("rowAddr")) if addr is not None else 0,
                            _int(span.get("colSpan"), 1) if span is not None else 1,
                            _int(span.get("rowSpan"), 1) if span is not None else 1)
        data += struct.pack("<II", width, _int(size.get("height")) if size is not None else 0)
        sides = []
        for k in ("left", "right", "top", "bottom"):
            value = margin.get(k) if margin is not None else None
            # [관찰] 한글 writes -1 (4294967295) for a cell that uses the table's margin (hasMargin="0")
            if _s32(value) == -1:
                value = table_margin.get(k) if table_margin is not None else None
            sides.append(_u16(value))
        data += struct.pack("<4H", *sides)
        data += struct.pack("<HI", self.info.border_fill_id(tc.get("borderFillIDRef"), 1), width)
        data += self.list_name(tc.get("name", "")) + b"\x00" * 8
        return [_rec(R.TAG_LIST_HEADER, 1, data)] + self.shifted(self.paragraph_list(paragraphs, 0), 1)

    @staticmethod
    def list_property(sub: ET.Element | None) -> int:
        if sub is None:
            return 0
        prop = text_direction(sub.get("textDirection"))
        prop |= {"BREAK": 0, "SQUEEZE": 1, "KEEP": 2}.get(sub.get("lineWrap", "BREAK"), 0) << 3
        prop |= {"TOP": 0, "CENTER": 1, "BOTTOM": 2}.get(sub.get("vertAlign", "TOP"), 0) << 5
        return prop

    @staticmethod
    def shifted(records: list[R.Record], by: int) -> list[R.Record]:
        return [R.Record(r.tag, r.level + by, r.data, r.long_size) for r in records]

    # -- section and column definitions --

    def section_def(self, sp: ET.Element) -> list[R.Record]:
        vis = sp.find(HP + "visibility")
        attr = 0
        if vis is not None:
            attr |= (1 if vis.get("hideFirstHeader") == "1" else 0)
            attr |= (1 if vis.get("hideFirstFooter") == "1" else 0) << 1
            attr |= (1 if vis.get("hideFirstMasterPage") == "1" else 0) << 2
            attr |= (1 if vis.get("border", "SHOW_ALL") == "HIDE_FIRST" else 0) << 3
            attr |= (1 if vis.get("fill", "SHOW_ALL") == "HIDE_FIRST" else 0) << 4
            attr |= (1 if vis.get("hideFirstPageNum") == "1" else 0) << 5
            attr |= (1 if vis.get("border") == "SHOW_FIRST" else 0) << 8
            attr |= (1 if vis.get("fill") == "SHOW_FIRST" else 0) << 9
            attr |= (1 if vis.get("hideFirstEmptyLine") == "1" else 0) << 19
        attr |= text_direction(sp.get("textDirection")) << 16
        grid = sp.find(HP + "grid")
        if grid is not None and grid.get("wonggojiFormat") == "1":
            attr |= 1 << 22  # 원고지 정서법 [스펙: 표 130 bit 22]
        for ref in sp.findall(HP + "masterPage"):  # bits 29/30/31: which master pages exist [관찰]
            kind = self._master_type(ref)
            attr |= {"BOTH": 1 << 29, "EVEN": 1 << 30, "ODD": 1 << 31}.get(kind, 0)
        start = sp.find(HP + "startNum")
        s = (lambda k: _int(start.get(k))) if start is not None else (lambda k: 0)
        outline = sp.get("outlineShapeIDRef")
        data = _cid("secd") + struct.pack(
            "<IHHHIHHHHHH", attr, _int(sp.get("spaceColumns"), 1134),
            _int(grid.get("lineGrid")) if grid is not None else 0, _int(grid.get("charGrid")) if grid is not None else 0,
            _int(sp.get("tabStop"), 8000), self.outline_numbering(outline),
            s("page"), s("pic"), s("tbl"), s("equation"), 0)
        data += b"\x00" * 17  # 한글 writes 47 bytes
        out = [_rec(R.TAG_CTRL_HEADER, 0, data)]
        out.append(_rec(R.TAG_PAGE_DEF, 1, self.page_def(sp.find(HP + "pagePr"))))
        out.append(_rec(R.TAG_FOOTNOTE_SHAPE, 1, self.note_shape(sp.find(HP + "footNotePr"), endnote=False)))
        out.append(_rec(R.TAG_FOOTNOTE_SHAPE, 1, self.note_shape(sp.find(HP + "endNotePr"), endnote=True)))
        fills = {f.get("type"): f for f in sp.findall(HP + "pageBorderFill")}
        for kind in ("BOTH", "EVEN", "ODD"):
            out.append(_rec(R.TAG_PAGE_BORDER_FILL, 1, self.page_border_fill(fills.get(kind))))
        out += self.master_pages(sp)
        return out

    def outline_numbering(self, ref: str | None) -> int:
        """``outlineShapeIDRef`` → the 1-based numbering id of the section, 0 for none [관찰: 한글 writes "0" in
        documents with and without numberings]. A reference to a missing numbering takes the first one."""
        if ref in (None, "", "0"):
            return self.info.numbering_id(ref, 0) if ref == "0" else 0
        return self.info.numbering_id(ref, 1 if self.info.numberings else 0)

    def _master_type(self, ref: ET.Element) -> str:
        if self.package is None:
            return ""
        href = {m.id: m.href for m in self.package.manifest()}.get(ref.get("idRef", ""))
        if href is None or href not in self.package:
            return ""
        return self.package.xml(href).root.get("type", "BOTH")

    def master_pages(self, sp: ET.Element) -> list[R.Record]:
        """The master pages of a section definition: LIST_HEADER + paragraphs after the page border/fill records.
        The records carry no page type, the k-th list is 양쪽, 홀수, 짝수 [추정, spec 4.3.10.1]: a missing type
        before a present one is written as an empty list. 마지막 쪽/임의 쪽 (확장 바탕쪽) cannot be written."""
        refs = sp.findall(HP + "masterPage")
        if not refs:
            return []
        if self.package is None:
            raise R.HwpError("master pages need the package they are in")
        items = {m.id: m.href for m in self.package.manifest()}
        by_type: dict[str, ET.Element] = {}
        for ref in refs:
            href = items.get(ref.get("idRef", ""))
            if href is None or href not in self.package:
                raise R.HwpError(f"master page {ref.get('idRef')!r} is not in the package")
            root = self.package.xml(href).root
            kind = root.get("type", "BOTH")
            if kind not in ("BOTH", "ODD", "EVEN"):
                name = {"LAST_PAGE": "마지막 쪽", "OPTIONAL_PAGE": "임의 쪽"}.get(kind, kind)
                raise R.HwpError(f"{name} 바탕쪽(확장 바탕쪽, {kind})은 HWP 5.0 파일에서의 저장 위치를 알 수 없어 저장할 수 "
                                 "없습니다. HWPX로 저장하세요.")
            by_type[kind] = root
        out: list[R.Record] = []
        for kind in ("BOTH", "EVEN", "ODD"):  # only the present types, in this order [관찰]
            root = by_type.get(kind)
            if root is None:
                continue
            sub = root.find(HP + "subList") if root is not None else None
            paragraphs = _paragraphs(sub)
            data = struct.pack("<hHI", max(len(paragraphs), 1), 0, 0)
            data += struct.pack("<IIBB", _int(sub.get("textWidth")) if sub is not None else 0,
                                _int(sub.get("textHeight")) if sub is not None else 0,
                                _int(sub.get("hasTextRef")) if sub is not None else 0,
                                _int(sub.get("hasNumRef")) if sub is not None else 0) + b"\x00" * 16
            out.append(_rec(R.TAG_LIST_HEADER, 1, data))
            if paragraphs:
                out += self.shifted(self.paragraph_list(paragraphs, 0), 1)
            else:  # an empty list still needs a paragraph
                out += self.shifted(self.blank_paragraph(), 1)
        return out

    @staticmethod
    def blank_paragraph() -> list[R.Record]:
        header = struct.pack("<IIHBBHHHI", 1 | 0x80000000, 0, 0, 0, 0, 1, 0, 1, 0) + b"\x00\x00"
        return [_rec(R.TAG_PARA_HEADER, 0, header),
                _rec(R.TAG_PARA_TEXT, 1, b"\r\x00"),
                _rec(R.TAG_PARA_CHAR_SHAPE, 1, struct.pack("<II", 0, 0)),
                _rec(R.TAG_PARA_LINE_SEG, 1, struct.pack("<9i", 0, 0, 1000, 1000, 850, 600, 0, 0, 0x60000))]

    @staticmethod
    def page_def(pp: ET.Element | None) -> bytes:
        if pp is None:
            return struct.pack("<9iI", 59528, 84188, 8504, 8504, 5668, 4252, 4252, 4252, 0, 0)
        m = pp.find(HP + "margin")
        g = (lambda k, d: _int(m.get(k), d)) if m is not None else (lambda k, d: d)
        attr = (1 if pp.get("landscape", "WIDELY") == "NARROWLY" else 0)
        attr |= {"LEFT_ONLY": 0, "LEFT_RIGHT": 1, "TOP_BOTTOM": 2}.get(pp.get("gutterType", "LEFT_ONLY"), 0) << 1
        return struct.pack("<9iI", _int(pp.get("width"), 59528), _int(pp.get("height"), 84188), g("left", 8504),
                           g("right", 8504), g("top", 5668), g("bottom", 4252), g("header", 4252), g("footer", 4252),
                           g("gutter", 0), attr)

    @staticmethod
    def note_shape(np_: ET.Element | None, endnote: bool) -> bytes:
        fmt = np_.find(HP + "autoNumFormat") if np_ is not None else None
        line = np_.find(HP + "noteLine") if np_ is not None else None
        spacing = np_.find(HP + "noteSpacing") if np_ is not None else None
        numbering = np_.find(HP + "numbering") if np_ is not None else None
        placement = np_.find(HP + "placement") if np_ is not None else None
        kind = fmt.get("type", "DIGIT") if fmt is not None else "DIGIT"
        attr = NOTE_FORMATS.get(kind, 0)
        places = {"EACH_COLUMN": 0, "MERGED_COLUMN": 1, "RIGHT_MOST_COLUMN": 2, "END_OF_DOCUMENT": 0,
                  "END_OF_SECTION": 1}
        if placement is not None:
            attr |= places.get(placement.get("place", ""), 0) << 8
            attr |= (1 if placement.get("beneathText") == "1" else 0) << 13
        if numbering is not None:
            attr |= {"CONTINUOUS": 0, "ON_SECTION": 1, "ON_PAGE": 2}.get(numbering.get("type", "CONTINUOUS"), 0) << 10
        if fmt is not None and fmt.get("supscript") == "1":
            attr |= 1 << 12

        def ch(key: str) -> int:
            v = fmt.get(key, "") if fmt is not None else ""
            return ord(v[0]) if v else 0

        suffix = ch("suffixChar") if fmt is not None else ord(")")
        length = _int(line.get("length"), -1) if line is not None else (14692344 if endnote else -1)
        line_type = line.get("type", "SOLID") if line is not None else "SOLID"
        return struct.pack(
            "<IHHHHiHHHBBI", attr, ch("userChar"), ch("prefixChar"), suffix,
            _int(numbering.get("newNum"), 1) if numbering is not None else 1, length,
            _int(spacing.get("aboveLine"), 850) if spacing is not None else 850,
            _int(spacing.get("belowLine"), 567) if spacing is not None else 567,
            _int(spacing.get("betweenNotes"), 0 if endnote else 283) if spacing is not None else 283,
            BORDER_TYPES.index(line_type) if line_type in BORDER_TYPES else 1,
            _width(line.get("width") if line is not None else "0.12 mm"),
            color(line.get("color", "#000000")) if line is not None else 0)

    def page_border_fill(self, f: ET.Element | None) -> bytes:
        if f is None:
            return struct.pack("<IHHHHH", 1, 1417, 1417, 1417, 1417, 1)
        attr = 1 if f.get("textBorder", "PAPER") == "PAPER" else 0
        attr |= (1 if f.get("headerInside") == "1" else 0) << 1
        attr |= (1 if f.get("footerInside") == "1" else 0) << 2
        attr |= {"PAPER": 0, "PAGE": 1, "BORDER": 2}.get(f.get("fillArea", "PAPER"), 0) << 3
        off = f.find(HP + "offset")
        o = (lambda k: _int(off.get(k), 1417)) if off is not None else (lambda k: 1417)
        return struct.pack("<IHHHHH", attr, o("left"), o("right"), o("top"), o("bottom"),
                           self.info.border_fill_id(f.get("borderFillIDRef"), 1))

    def column_def(self, cp: ET.Element) -> R.Record:
        count = max(1, _int(cp.get("colCount"), 1))
        kind = {"NEWSPAPER": 0, "BALANCED_NEWSPAPER": 1, "PARALLEL": 2}.get(cp.get("type", "NEWSPAPER"), 0)
        layout = {"LEFT": 0, "RIGHT": 1, "MIRROR": 2}.get(cp.get("layout", "LEFT"), 0)
        same = cp.get("sameSz", "1") == "1"
        attr = kind | (count << 2) | (layout << 10) | ((1 if same else 0) << 12)
        pairs = [(_int(c.get("width")), _int(c.get("gap"))) for c in cp.findall(HP + "colSz")]
        if not same and (count < 2 or len(pairs) < count):
            same = True  # 한글 reads fewer than 2 columns / a short list as equal widths
        if same:
            attr |= 1 << 12
        line = cp.find(HP + "colLine")
        line_type = line.get("type", "NONE") if line is not None else "NONE"
        data = R.build_column_def(attr & 0xFFFF, same, _int(cp.get("sameGap")), attr >> 16, pairs[:count],
                                  (BORDER_TYPES.index(line_type) if line_type in BORDER_TYPES else 0,
                                   _width(line.get("width")) if line is not None else 0,
                                   color(line.get("color", "#000000")) if line is not None else 0))
        return _rec(R.TAG_CTRL_HEADER, 0, data)


# ---------------------------------------------------------------------------
# File
# ---------------------------------------------------------------------------


def _carry_history(pkg: HwpxPackage, cfb: CompoundFile) -> None:
    """The versions this editor kept in the package (history.py) go into the compound file; 한글's own history parts
    cannot be written as DocHistory streams (their layout is not public) and are dropped (:func:`_losses` says so)."""
    from .. import history as H

    if any(H.HWPX_NAME.match(n) for n in pkg.names()):
        H.copy_versions(H.wrap(pkg), H.wrap(cfb))


def _carry_scripts(pkg: HwpxPackage, cfb: CompoundFile, header: R.FileHeader, compress: bool) -> int:
    """``Scripts/`` parts into DefaultJScript (see :mod:`.scripts`); the return value counts parts left out.
    Nothing is written for 한글's empty script, so documents without scripts come out as before."""
    media = {m.href: m.media_type for m in pkg.manifest()}
    texts, lost = ["", "", "", ""], 0
    for name in pkg.names():
        if not name.startswith("Scripts/") or name.endswith("/"):
            continue
        k = SC.part_index(name)
        try:
            text = SC.decode_part(pkg.read(name), media.get(name, ""))
        except UnicodeDecodeError:
            lost += 1
            continue
        if k is None or (texts[k] and texts[k] != text):
            lost += bool(text.strip())
        else:
            texts[k] = text
    if not SC.is_default(texts):
        data = SC.build(texts)
        cfb.write(SC.STREAM, R.compress(data) if compress else data)
        cfb.write(SC.VERSION_STREAM, R.compress(SC.VERSION) if compress else SC.VERSION)
        header.flags |= R.FLAG_SCRIPT  # [스펙 표 3] bit 3: a script is stored
    return lost


def _settings(pkg: HwpxPackage) -> ET.Element | None:
    if "settings.xml" not in pkg:
        return None
    try:
        return pkg.xml("settings.xml").root
    except (ET.ParseError, ValueError):
        return None


def _caret(pkg: HwpxPackage) -> tuple[int, int, int]:
    root = _settings(pkg)
    el = next((e for e in root.iter() if e.tag.endswith("}CaretPosition")), None) if root is not None else None
    if el is None:
        return (0, 0, 0)
    return tuple(_int(el.get(k)) & 0xFFFFFFFF for k in ("listIDRef", "paraIDRef", "pos"))


#: settings.xml ``PrintInfo`` items as most of 한글's files have them
PRINT_DEFAULTS = {"PrintAutoFootNote": "false", "PrintAutoHeadNote": "false", "PrintMethod": "0", "OverlapSize": "0",
                  "PrintCropMark": "0", "BinderHoleType": "0", "ZoomX": "100", "ZoomY": "100"}


def _small_losses(pkg: HwpxPackage, roots: list[ET.Element]) -> list[tuple[int, str]]:
    """(count, what) of the small settings without a known place in HWP 5.0, counted only when not the default."""
    head = pkg.xml(pkg.header_name()).root
    settings = _settings(pkg)

    def blank(word: str | None) -> bool:
        try:
            return not base64.b64decode(word or "").decode("utf-16-le").strip("\0 \r\n\t")
        except ValueError:
            return False

    words = sum(not blank(w.text) for w in head.iter(HH + "forbiddenWord"))
    printing = 0
    if settings is not None:
        printing = sum(e.get("name") in PRINT_DEFAULTS and (e.text or "").strip() != PRINT_DEFAULTS[e.get("name")]
                       for e in settings.iter() if e.tag.endswith("}config-item"))
    elements = [el for root in roots for el in root.iter()]
    locked_styles = sum(s.get("lockForm") == "1" for s in head.iter(HH + "style"))
    split = sum(b.get("breakCellSeparateLine") == "1" for b in head.iter(HH + "borderFill"))
    linked = sum(bool(e.get("path")) for e in head.iter(HH + "linkinfo"))
    password = sum(e.get("name") == "TrackChangePasswordInfo" for e in head.iter() if e.tag.endswith("}config-item-set"))
    fixed = sum(el.tag == HP + "tbl" and el.get("noAdjust") == "1" for el in elements)
    labels = sum(el.tag == HP + "label" for el in elements)
    tabs = sum(el.tag == HP + "tab" and (el.get("leader", "0") not in ("0", "") or el.get("type", "0") not in ("0", "1", ""))
               for el in elements)
    locked = sum(el.get("lock") == "1" for el in elements)
    dropcaps = 0
    for el in elements:
        if el.get("dropcapstyle", "None") != "None":
            comment = el.find(HP + "shapeComment")
            dropcaps += DC.style_of(None, (comment.text or "") if comment is not None else "") != el.get("dropcapstyle")
    params = sum(el.tag == HP + "parameterset" for el in elements)
    memos = any(el.tag == HP + "fieldBegin" and el.get("type") == "MEMO" for el in elements)
    memo_shapes = sum(memos and _int(el.get("memoShapeIDRef")) > 1 for el in elements if el.tag == HP + "secPr")
    return [(words, f"금칙 문자 {words}개 목록은"), (printing, "인쇄 설정은"),
            (locked_styles, f"스타일 {locked_styles}개의 양식 모드 보호 설정은"),
            (split, f"테두리 {split}개의 '나눠진 경계선' 설정은"), (linked, "연결 문서 설정은"),
            (password, "변경 추적 암호 설정은"), (fixed, f"표 {fixed}개의 '크기 고정' 설정은"),
            (labels, f"표 {labels}개의 라벨 용지 설정은"), (tabs, f"탭 {tabs}개의 채움 모양·종류 정보는"),
            (locked, f"개체 {locked}개의 잠금은"), (dropcaps, f"개체 {dropcaps}개의 첫 글자 장식 설정은"),
            (params, f"개체 {params}개의 추가 속성은"), (memo_shapes, f"구역 {memo_shapes}개의 메모 모양 지정은")]


def _hwp5_link(sub: ET.Element) -> tuple[int, int] | None:
    """(own, next) link numbers of a text box's hp:subList; None when they do not fit the two u32 of HWP 5.0."""
    try:
        link = int(sub.get("linkListIDRef") or 0), int(sub.get("linkListNextIDRef") or 0)
    except ValueError:
        return None
    return link if all(0 <= v <= 0xFFFFFFFF for v in link) else None


def _losses(pkg: HwpxPackage, sections: list[ET.Element]) -> list[str]:
    """Warnings for what an HWPX document holds and no known place of HWP 5.0 takes: where 한글 keeps these is
    not public and no sample shows it, so nothing is guessed."""
    from .. import history as H

    masters = [pkg.xml(n).root for n in pkg.names() if re.match(r"Contents/masterpage\d*\.xml$", n, re.I)]
    # a link is carried by text boxes only, and only with numbers that fit
    boxes = {s for root in sections + masters for s in root.iterfind(f".//{HP}drawText/{HP}subList")
             if _hwp5_link(s) is not None}
    links = sum(el.get("linkListNextIDRef", "0") not in ("", "0") and el not in boxes for root in sections + masters
                for el in root.iter(HP + "subList"))
    hrefs = sum(bool(el.get("href")) for root in sections + masters for el in root.iter())
    numbered = 0
    for root in sections:
        shown = any(v.get("showLineNumber") == "1" for v in root.iter(HP + "visibility"))
        shaped = any(s.get(k, "0") != "0" for s in root.iter(HP + "lineNumberShape")
                     for k in ("restartType", "countBy", "distance", "startNumber"))
        numbered += shown or shaped
    history = sum(bool(H.HWPX_HANCOM.match(n)) and not H.HWPX_LASTDOC.match(n) for n in pkg.names())
    shows = sum(1 for root in sections for _ in root.iter(HP + "presentation"))
    tags = sum((el.get("metaTag") or el.get("metatag") or (el.text if str(el.tag).endswith("}metaTag") else "") or "").strip()
               not in ("", "{}", '{"name":""}') for root in sections + masters + [pkg.xml(pkg.header_name()).root]
               for el in root.iter())

    def count(part: str, tag: str, wanted=lambda el: True) -> int:
        if part not in pkg:
            return 0
        try:  # these parts are not converted: a broken one must not stop the conversion
            root = pkg.xml(part).root
        except (ET.ParseError, ValueError):
            return 1
        return sum(str(el.tag).rsplit("}", 1)[-1] == tag and wanted(el) for el in root.iter())

    replies = count("Contents/memoExtended.xml", "memo", lambda el: el.get("parentId", "0") not in ("", "0"))
    sources = count("Custom/bibliography.xml", "Source")
    kept = "HWP 5.0 파일에 저장하지 않았습니다(.hwpx에는 남습니다)."
    from .. import signature as SIG

    signed = ["전자 서명 정보는 " + kept] if SIG.present(pkg) else []
    return signed + [f"{what} {kept}" for n, what in (
        (hrefs, f"개체 하이퍼링크 {hrefs}개는"), (numbered, f"구역 {numbered}개의 줄 번호 설정은"),
        (links, f"글상자 연결 {links}개(번호가 범위를 벗어났거나 글상자가 아닌 곳)는"), (history, f"한글 문서 이력 {history}개는"),
        (replies, f"메모 답글 연결 {replies}개는"), (sources, f"참고 문헌 자료 {sources}개는"),
        (shows, f"구역 {shows}개의 프레젠테이션 설정은"), (tags, f"메타태그 {tags}개는"),
        *_small_losses(pkg, sections + masters)) if n]


def _summary_info(pkg: HwpxPackage, cfb: CompoundFile) -> None:
    """문서 정보 (title, author, ... and the two dates) from content.hpf into ``\\005HwpSummaryInformation``."""
    from types import SimpleNamespace

    from ..app import docinfo as DI

    meta = DI.hwpx_export(SimpleNamespace(package=pkg)) or {}
    summary = DI.new_summary()
    for key, pid in sorted({**DI.STRING_IDS, **DI.DATE_IDS}.items(), key=lambda kv: kv[1]):
        value = meta.get(key)
        if not value:
            continue
        if key in DI.STRING_IDS:
            summary.set(pid, DI.encode_string(value))
        else:
            try:
                summary.set(pid, DI.encode_time(value))
            except (ValueError, struct.error):  # a date in another shape: better none than a wrong one
                pass
    if summary.props:
        cfb.write(DI.SUMMARY, summary.to_bytes())


def hwpx_to_hwp(source: str | PathLike | bytes | BinaryIO, *, compress: bool = True,
                track_changes: str = "keep", warnings: list[str] | None = None) -> bytes:
    """Translate an HWPX package (ours, or one with the same elements) to HWP 5.0 bytes.

    ``track_changes`` says what happens to tracked changes (``hp:insertBegin`` ... ``hp:deleteEnd``): "keep"
    writes the author/change records and the marks (layouts [추정], see hwp5/track.py), "final" writes the text as
    if every change were accepted (deleted text left out), "original" as if every change were rejected.
    ``warnings``, when a list is given, gets what the HWP 5.0 file could not hold.
    """
    if track_changes not in ("keep", "final", "original"):
        raise ValueError("track_changes must be 'keep', 'final' or 'original'")
    pkg = HwpxPackage.open(source)
    head = pkg.xml(pkg.header_name()).root
    sections = [pkg.xml(name).root for name in pkg.section_names()]
    if track_changes != "keep":  # resolved here: deleted paragraph marks and objects go with their ranges
        from ..office.from_hwpx import drop_deleted

        sections = [copy.deepcopy(sec) for sec in sections]
        for sec in sections:
            drop_deleted(sec, "delete" if track_changes == "final" else "insert")
    # embedded files, and linked ones (isEmbeded="0", the href a path outside the package: 한글 writes a linked
    # video this way); a link becomes a LINK record that takes its place in the numbering but has no stream
    binaries = [m for m in pkg.manifest()
                if (m.href.startswith("BinData/") and m.href in pkg)
                or (m.element.get("isEmbeded") == "0" and m.href not in pkg and not m.href.startswith("Contents/"))]
    links = {m.id: m.href for m in binaries if m.href not in pkg}
    bin_items = [(m.id, m.href.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower()) for m in binaries]
    info = DocInfoWriter(head, len(sections), bin_items, track_changes)
    info.links = links
    info.caret = _caret(pkg)
    # a picture refers to the storage id of its BIN_DATA record; the records written above get 1, 2 ... in this order
    writer = SectionWriter(info, {m.id: k + 1 for k, m in enumerate(binaries)})

    flags = (R.FLAG_COMPRESSED if compress else 0)  # bit 14 (변경 추적 문서) is never set: the Hancom viewer refuses such files [관찰]
    header = R.FileHeader(version=VERSION, flags=flags)
    cfb = CompoundFile()

    def stream(recs: list[R.Record]) -> bytes:
        data = R.serialize_records(recs)
        return R.compress(data) if compress else data

    writer.package = pkg
    writer.ole_hrefs = {m.id: m.href for m, (_, ext) in zip(binaries, bin_items) if ext == "ole"}
    texts = []
    try:
        bodies = [writer.records(sec) for sec in sections]
    except struct.error as e:  # a number beyond the field it goes into
        raise R.HwpError(f"HWP 5.0 파일에 담을 수 없는 크기의 값이 있습니다. HWPX로 저장하세요. ({e})") from None
    if bodies:
        bodies[-1] += writer.memo_tail()  # 한글 keeps the memo paragraphs behind the last paragraph of the last section
    for k, (sec, recs) in enumerate(zip(sections, bodies)):
        cfb.write(f"BodyText/Section{k}", stream(recs))
        texts.append(sec)
    info.needs_memo_shape = bool(writer.memos)
    if writer.has_video:  # FileHeader bit 16: the document has video controls [스펙 표 3]
        header.flags |= R.FLAG_VIDEO
    lost_scripts = _carry_scripts(pkg, cfb, header, compress)
    cfb.write("FileHeader", header.to_bytes())
    # DocInfo after the body: charts made while writing it add BinData items (their OLE storages)
    info.bin_items += [(f"chart{n + 1}", "ole") for n in range(len(writer.new_bins))]
    cfb.write("DocInfo", stream(info.records()))
    for k, m in enumerate(binaries):
        if m.id in links:
            continue
        data = pkg.read(m.href)
        name = f"BinData/BIN{k + 1:04X}." + ("OLE" if bin_items[k][1] == "ole" else bin_items[k][1])
        cfb.write(name, R.compress(data) if compress and bin_items[k][1] not in VIDEO_EXTS else data)
    for n, data in enumerate(writer.new_bins):
        cfb.write(f"BinData/BIN{len(binaries) + n + 1:04X}.OLE", R.compress(data) if compress else data)
    preview = "Preview/PrvText.txt"
    if preview in pkg:
        cfb.write("PrvText", pkg.read(preview).decode("utf-8", "replace").encode("utf-16-le"))
    _summary_info(pkg, cfb)
    _carry_history(pkg, cfb)
    if warnings is not None:
        warnings += _losses(pkg, sections)
        if any(text_direction(p.get("textDirection")) for s in sections for p in s.iter(HP + "secPr")):
            warnings.append(VERTICAL_NOT_IN_HWP)
        if lost_scripts:
            warnings.append(f"문서 스크립트 파일 {lost_scripts}개는 읽지 못해 HWP 5.0 파일에 저장하지 않았습니다(.hwpx에는 남습니다).")
    return cfb.to_bytes()
