"""HWP 5.0 DocInfo -> HWPX ``Contents/header.xml`` (the reverse of ``DocInfoWriter`` in writer.py).

Every table keeps its binary index: char shapes, paragraph shapes, tab definitions and styles are 0-based in
both formats, border fills, numberings and bullets 1-based, so the body can copy the ids as they are.
A table cell, paragraph or character shape that points at "no border fill" (0) is given an extra, empty border
fill appended at the end, because HWPX has no such value.
"""

from __future__ import annotations

import struct

from ..hwpx import namespaces as ns
from ..hwpx.xmlwriter import Element
from . import records as R
from . import track as TRACK
from .writer import (ALIGN_STYLES, ARROW_SIZES, ARROWS, BORDER_TYPES, GRADIENT_TYPES, H_ALIGN, HEADING,
                     IMAGE_MODES, LANGS, LINE_SHAPES, LINE_SPACING, NUM_FORMATS, SYM_MARKS, WIDTHS, _LANG_ATTRS)

HEADER_VERSION = "1.4"
UNSET_ID = 4294967295
MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
               "bmp": "image/bmp", "wmf": "image/x-wmf", "emf": "image/x-emf", "tif": "image/tiff",
               "tiff": "image/tiff", "svg": "image/svg+xml", "ole": "application/ole",
               "mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime", "avi": "video/x-msvideo",
               "wmv": "video/x-ms-wmv"}


class Rd:
    """Little-endian reader over one record's data; running past the end is an HwpError."""

    __slots__ = ("d", "p")

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.d = data
        self.p = pos

    def left(self) -> int:
        return len(self.d) - self.p

    def _take(self, fmt: str):
        size = struct.calcsize(fmt)
        if self.p + size > len(self.d):
            raise R.HwpError("record is shorter than its layout")
        (value,) = struct.unpack_from(fmt, self.d, self.p)
        self.p += size
        return value

    def u8(self) -> int:
        return self._take("<B")

    def i8(self) -> int:
        return self._take("<b")

    def u16(self) -> int:
        return self._take("<H")

    def i16(self) -> int:
        return self._take("<h")

    def u32(self) -> int:
        return self._take("<I")

    def i32(self) -> int:
        return self._take("<i")

    def f32(self) -> float:
        return self._take("<f")

    def raw(self, n: int) -> bytes:
        if self.p + n > len(self.d):
            raise R.HwpError("record is shorter than its layout")
        out = self.d[self.p: self.p + n]
        self.p += n
        return out

    def wstr(self) -> str:
        n = self.u16()
        return self.raw(2 * n).decode("utf-16-le", "replace")


def colorhex(value: int, none: str = "none") -> str:
    """COLORREF (0x00BBGGRR) -> "#RRGGBB"; 0xFFFFFFFF is "no color"."""
    if value == 0xFFFFFFFF:
        return none
    return "#%02X%02X%02X" % (value & 0xFF, value >> 8 & 0xFF, value >> 16 & 0xFF)


def pick(table: list[str], index: int, what: str) -> str:
    if not 0 <= index < len(table):
        raise R.HwpError(f"unknown {what} value {index}")
    return table[index]


def lang_attrs(values) -> dict[str, int]:
    return dict(zip(_LANG_ATTRS, values))


def char_of(value: int) -> str:
    return chr(value) if value else ""


class FillError(R.HwpError):
    pass


def fill_brush(rd: Rd, bin_ref) -> Element | None:
    """Fill information (spec table 28) -> ``hc:fillBrush`` (None when there is no fill).

    ``bin_ref(storage id)`` gives the manifest id of an image fill's picture.
    """
    kind = rd.u32()
    children: list[Element] = []
    alphas = []
    win = grad = img = None
    if kind & 1:
        face, hatch_color, hatch = rd.u32(), rd.u32(), rd.i32()
        # 무늬 종류 0~5 (-1 = none) [관찰: basic_etc.hwp has 4 and 한글 draws a + grid]
        hatches = {0: "HORIZONTAL", 1: "VERTICAL", 2: "BACK_SLASH", 3: "SLASH", 4: "CROSS", 5: "CROSS_DIAGONAL"}
        win = {"faceColor": colorhex(face), "hatchColor": colorhex(hatch_color, "#000000")}
        if hatch in hatches:
            win["hatchStyle"] = hatches[hatch]
    if kind & 4:
        # [관찰] 한글's own files (basic_etc.hwp) store the type as one byte and the other five values as INT32;
        # the spec table (and the writer here) say six INT16. Try the observed layout first, then the spec's.
        start = rd.p
        try:
            gtype = rd.u8()
            angle, cx, cy, step, num = (rd.i32() for _ in range(5))
            if not 1 < num <= 64 or rd.left() < 4 * num or not -720 <= angle <= 720:
                raise FillError("gradation with an impossible number of colors")
        except (FillError, R.HwpError):
            rd.p = start
            gtype, angle, cx, cy, step, num = (rd.i16() for _ in range(6))
            if not 1 < num <= 64:
                raise FillError("gradation with an impossible number of colors") from None
        if num > 2:
            rd.raw(4 * num)  # change positions: OWPML has none
        colors = [colorhex(rd.u32(), "#000000") for _ in range(num)]
        grad = ({"type": pick(["", *GRADIENT_TYPES], gtype, "gradation type") if gtype else "LINEAR",
                 "angle": angle, "centerX": cx, "centerY": cy, "step": step, "colorNum": num}, colors)
    if kind & 2:
        mode, contrast, bright, effect, bin_id = rd.u8(), rd.i8(), rd.i8(), rd.u8(), rd.u16()  # contrast first [관찰: 한글 viewer]
        effects = ["REAL_PIC", "GRAY_SCALE", "BLACK_WHITE", "PATTERN8x8"]
        ref = bin_ref(bin_id)
        if ref is not None:
            img = ({"mode": IMAGE_MODES[mode] if mode < len(IMAGE_MODES) else "TOTAL"},
                   {"binaryItemIDRef": ref, "bright": bright, "contrast": contrast,
                    "effect": effects[effect] if effect < len(effects) else "REAL_PIC"})
    extra_len = rd.u32() if rd.left() >= 4 else 0
    extra = rd.raw(min(extra_len, rd.left()))
    for _ in range(bin(kind & 7).count("1")):
        alphas.append(rd.u8() if rd.left() else 0)
    alpha = iter(alphas)
    if win is not None:
        children.append(Element("hc:winBrush", {**win, "alpha": next(alpha)}))
    if grad is not None:
        attrs, colors = grad
        attrs = {**attrs, "stepCenter": extra[0] if extra else 50, "alpha": next(alpha)}
        children.append(Element("hc:gradation", attrs, [Element("hc:color", {"value": c}) for c in colors]))
    if img is not None:
        brush_attrs, img_attrs = img
        children.append(Element("hc:imgBrush", brush_attrs, [Element("hc:img", {**img_attrs, "alpha": next(alpha)})]))
    return Element("hc:fillBrush", children=children) if children else None


class Head:
    """The property tables of a document, ready to be written as header.xml."""

    def __init__(self, records: list[R.Record], warnings: list[str]) -> None:
        self.warnings = warnings
        by_tag: dict[int, list[R.Record]] = {}
        for r in records:
            by_tag.setdefault(r.tag, []).append(r)
        self.by_tag = by_tag
        props = by_tag.get(R.TAG_DOCUMENT_PROPERTIES)
        if not props:
            raise R.HwpError("DocInfo has no document properties")
        rd = Rd(props[0].data)
        self.section_count = rd.u16()
        self.begin = [rd.u16() if rd.left() >= 2 else 1 for _ in range(6)]  # page, footnote, endnote, pic, tbl, eq
        self.caret = tuple(rd.u32() if rd.left() >= 4 else 0 for _ in range(3))  # list, paragraph, position
        counts = [0] * 18
        if by_tag.get(R.TAG_ID_MAPPINGS):
            data = by_tag[R.TAG_ID_MAPPINGS][0].data
            n = len(data) // 4
            counts[:n] = struct.unpack_from(f"<{n}i", data)[:18]
        self.counts = counts
        self.bins = self._bin_items()
        self.used_bins: set[int] = set()
        self.extra_border_fill: int | None = None
        self.n_border = len(by_tag.get(R.TAG_BORDER_FILL, []))
        self.n_char = len(by_tag.get(R.TAG_CHAR_SHAPE, []))
        self.n_para = len(by_tag.get(R.TAG_PARA_SHAPE, []))
        self.n_style = len(by_tag.get(R.TAG_STYLE, []))
        self.n_tab = len(by_tag.get(R.TAG_TAB_DEF, []))
        self.n_numbering = len(by_tag.get(R.TAG_NUMBERING, []))
        self.n_bullet = len(by_tag.get(R.TAG_BULLET, []))
        self._border_fills: Element | None = None
        self._root: Element | None = None

    # -- binary items --

    def _bin_items(self) -> dict[int, dict]:
        """The BIN_DATA records by their storage id. Pictures, fills and bullets refer to this id (the field of the
        record that names the ``BinData/BINnnnn`` stream), never to the record's position in the list; the two are
        the same in most files and differ in a file whose ids do not run 1, 2, 3 ... in record order."""
        out: dict[int, dict] = {}
        links = []
        for k, r in enumerate(self.by_tag.get(R.TAG_BIN_DATA, [])):
            rd = Rd(r.data)
            attr = rd.u16()
            kind = attr & 0xF
            if kind == 0:  # a link to a file outside the document: absolute path, then relative path [스펙 표 17]
                try:
                    paths = [rd.wstr(), rd.wstr()]
                except Exception:
                    paths = ["", ""]
                links.append((k, paths[0] or paths[1]))
                continue
            bin_id = rd.u16()
            ext = rd.wstr().lower().lstrip(".") if kind == 1 and rd.left() >= 2 else ("ole" if kind == 2 else "")
            ext = ext or ("ole" if kind == 2 else "bin")
            n = len(out) + 1
            name = f"ole{n}" if kind == 2 else f"video{n}" if ext in ("mp4", "webm", "mov", "avi", "wmv") else f"image{n}"
            out[bin_id] = {"kind": "embed" if kind == 1 else "storage", "id": name, "ext": ext, "compress": attr >> 4 & 3,
                           "stream": f"BinData/BIN{bin_id:04X}.", "href": f"BinData/{name}.{ext}"}
        # A link has no storage id; it is referred to by its place in the list (1-based) [추정: our writer numbers
        # every item that way]. One whose place is taken by a storage id stays unreachable, as before.
        for k, path in links:
            ext = path.rsplit(".", 1)[-1].lower() if "." in path.replace("\\", "/").rsplit("/", 1)[-1] else "bin"
            n = len(out) + 1
            name = f"video{n}" if ext in ("mp4", "webm", "mov", "avi", "wmv") else f"image{n}"
            out[k + 1 if k + 1 not in out else -(k + 1)] = {"kind": "link", "index": k, "id": name, "ext": ext,
                                                            "href": path}
        return out

    def bin_ref(self, bin_id: int) -> str:
        item = self.bins.get(bin_id)
        if item is None:
            raise R.HwpError(f"picture refers to BinData {bin_id}, which DocInfo does not list")
        self.used_bins.add(bin_id)
        return item["id"]

    def fill_bin_ref(self, bin_id: int) -> str | None:
        """Like :meth:`bin_ref` for an image fill; one that points at a linked or missing file is dropped with a warning."""
        if bin_id in self.bins and self.bins[bin_id]["kind"] != "link":
            return self.bin_ref(bin_id)
        self.warnings.append(f"an image fill refers to BinData {bin_id}, which is not an embedded picture; the image was dropped")
        return None

    # -- border fills --

    def border(self, value: int) -> int:
        """A borderFill reference as HWPX needs it: 0 ("none") becomes an empty border fill added at the end."""
        if 1 <= value <= self.n_border:
            return value
        if self.extra_border_fill is None:
            self.extra_border_fill = self.n_border + 1
            if self._border_fills is not None:
                self._add_empty_border_fill()
        return self.extra_border_fill

    def _add_empty_border_fill(self) -> None:
        bf = Element("hh:borderFill", {"id": self.extra_border_fill, "threeD": 0, "shadow": 0, "centerLine": "NONE",
                                       "breakCellSeparateLine": 0})
        bf.sub("hh:slash", {"type": "NONE", "Crooked": 0, "isCounter": 0})
        bf.sub("hh:backSlash", {"type": "NONE", "Crooked": 0, "isCounter": 0})
        for side in ("leftBorder", "rightBorder", "topBorder", "bottomBorder"):
            bf.sub("hh:" + side, {"type": "NONE", "width": "0.1 mm", "color": "#000000"})
        bf.sub("hh:diagonal", {"type": "SOLID", "width": "0.1 mm", "color": "#000000"})
        bf.sub("hc:fillBrush", children=[Element("hc:winBrush", {"faceColor": "none", "hatchColor": "#FF000000", "alpha": 0})])
        assert self._border_fills is not None
        self._border_fills.append(bf)
        self._border_fills.attrs["itemCnt"] = len(self._border_fills.children)

    def _border_fill(self, k: int, data: bytes) -> Element:
        rd = Rd(data)
        attr = rd.u16()
        sides = []
        for _ in range(5):
            kind, width, color = rd.u8(), rd.u8(), rd.u32()
            sides.append({"type": pick(BORDER_TYPES, kind, "border line type"),
                          "width": WIDTHS[width] if width < len(WIDTHS) else WIDTHS[0], "color": colorhex(color, "#000000")})
        center = "NONE" if not attr >> 13 & 1 else "CROSS"  # [추정] bit 13 only says that there is a center line
        el = Element("hh:borderFill", {"id": k, "threeD": attr & 1, "shadow": attr >> 1 & 1, "centerLine": center,
                                       "breakCellSeparateLine": 0})
        diag = ["NONE", "NONE", "CENTER", "CENTER_BELOW", "NONE", "NONE", "CENTER_ABOVE", "ALL"]
        el.sub("hh:slash", {"type": diag[attr >> 2 & 7], "Crooked": attr >> 8 & 1, "isCounter": attr >> 11 & 1})
        el.sub("hh:backSlash", {"type": diag[attr >> 5 & 7], "Crooked": attr >> 10 & 1, "isCounter": attr >> 12 & 1})
        for name, side in zip(("leftBorder", "rightBorder", "topBorder", "bottomBorder", "diagonal"), sides):
            el.sub("hh:" + name, side)
        if rd.left() >= 4:
            brush = fill_brush(rd, self.fill_bin_ref)
            if brush is not None:
                el.append(brush)
        return el

    # -- tables --

    def _fonts(self) -> list[Element]:
        faces = self.by_tag.get(R.TAG_FACE_NAME, [])
        out, start = [], 0
        for lang, name in enumerate(LANGS):
            n = self.counts[1 + lang]
            fonts = []
            for k, r in enumerate(faces[start: start + n]):
                fonts.append(self._font(k, r.data))
            start += n
            out.append(Element("hh:fontface", {"lang": name, "fontCnt": len(fonts)}, fonts))
        if start != len(faces):
            raise R.HwpError("FACE_NAME records do not match the ID_MAPPINGS counts")
        return out

    @staticmethod
    def _font(k: int, data: bytes) -> Element:
        rd = Rd(data)
        attr = rd.u8()
        face = rd.wstr()
        kinds = {1: "TTF", 2: "HFT"}
        el = Element("hh:font", {"id": k, "face": face, "type": kinds.get(attr & 3, "TTF"), "isEmbedded": 0})
        if attr & 0x80:
            sub_type, sub_name = rd.u8(), rd.wstr()
            el.sub("hh:substFont", {"face": sub_name, "type": kinds.get(sub_type, "TTF"), "isEmbedded": 0,
                                    "binaryItemIDRef": ""})
        if attr & 0x40:
            t = list(rd.raw(10))
            families = ["FCAT_UNKNOWN", "FCAT_MYUNGJO", "FCAT_GOTHIC", "FCAT_SSERIF", "FCAT_BRUSHSCRIPT",
                        "FCAT_DECORATIVE", "FCAT_NONRECTMJ", "FCAT_NONRECTGT"]
            el.sub("hh:typeInfo", {"familyType": families[t[0]] if t[0] < len(families) else "FCAT_UNKNOWN",
                                   "weight": t[2], "proportion": t[3], "contrast": t[4], "strokeVariation": t[5],
                                   "armStyle": t[6], "letterform": t[7], "midline": t[8], "xHeight": t[9]})
        return el

    def _face_count(self, lang: int) -> int:
        return self.counts[1 + lang]

    def _char_pr(self, k: int, data: bytes) -> Element:
        d = data
        if len(d) < 68:
            raise R.HwpError(f"CHAR_SHAPE {k} is too short ({len(d)} bytes)")
        faces = struct.unpack_from("<7H", d, 0)
        ratio = struct.unpack_from("<7B", d, 14)
        spacing = struct.unpack_from("<7b", d, 21)
        rel = struct.unpack_from("<7B", d, 28)
        offset = struct.unpack_from("<7b", d, 35)
        height, attr = struct.unpack_from("<iI", d, 42)
        shadow_x, shadow_y = struct.unpack_from("<bb", d, 50)
        text_color, underline_color, shade_color, shadow_color = struct.unpack_from("<IIII", d, 52)
        border = struct.unpack_from("<H", d, 68)[0] if len(d) >= 70 else 0
        strike_color = struct.unpack_from("<I", d, 70)[0] if len(d) >= 74 else 0
        for lang, face in enumerate(faces):
            if face >= max(self._face_count(lang), 1):
                raise R.HwpError(f"CHAR_SHAPE {k} uses font {face} of {LANGS[lang]}, which does not exist")
        el = Element("hh:charPr", {
            "id": k, "height": height, "textColor": colorhex(text_color, "#000000"), "shadeColor": colorhex(shade_color),
            "useFontSpace": attr >> 25 & 1, "useKerning": attr >> 30 & 1,
            "symMark": pick(list(SYM_MARKS), attr >> 21 & 15, "emphasis mark"), "borderFillIDRef": self.border(border)})
        el.sub("hh:fontRef", lang_attrs(faces))
        el.sub("hh:ratio", lang_attrs(ratio))
        el.sub("hh:spacing", lang_attrs(spacing))
        el.sub("hh:relSz", lang_attrs(rel))
        el.sub("hh:offset", lang_attrs(offset))
        if attr & 1:
            el.sub("hh:italic")
        if attr & 2:
            el.sub("hh:bold")
        underline = ["NONE", "BOTTOM", "CENTER", "TOP"][attr >> 2 & 3]
        el.sub("hh:underline", {"type": underline, "shape": pick(LINE_SHAPES, attr >> 4 & 15, "underline shape"),
                                "color": colorhex(underline_color, "#000000")})
        strike = attr >> 18 & 7
        el.sub("hh:strikeout", {"shape": pick(LINE_SHAPES, attr >> 26 & 15, "strikeout shape") if strike else "NONE",
                                "color": colorhex(strike_color, "#000000")})
        outlines = ["NONE", "SOLID", "DOT", "THICK", "DASH", "DASH_DOT", "DASH_DOT_DOT"]
        el.sub("hh:outline", {"type": pick(outlines, attr >> 8 & 7, "outline type")})
        el.sub("hh:shadow", {"type": pick(["NONE", "DROP", "CONTINUOUS"], attr >> 11 & 3, "shadow type"),
                             "color": colorhex(shadow_color, "#B2B2B2"), "offsetX": shadow_x, "offsetY": shadow_y})
        for bit, name in ((13, "emboss"), (14, "engrave"), (15, "supscript"), (16, "subscript")):
            if attr >> bit & 1:
                el.sub("hh:" + name)
        return el

    @staticmethod
    def _tab_pr(k: int, data: bytes) -> Element:
        rd = Rd(data)
        attr, count = rd.u32(), rd.i32()
        el = Element("hh:tabPr", {"id": k, "autoTabLeft": attr & 1, "autoTabRight": attr >> 1 & 1})
        types = ["LEFT", "RIGHT", "CENTER", "DECIMAL"]
        case, default = [], []
        for _ in range(count):
            pos, kind, leader = rd.i32(), rd.u8(), rd.u8()
            rd.raw(2)
            lead = pick(BORDER_TYPES, leader, "tab leader")
            kind_name = pick(types, kind, "tab type")
            # the binary position is twice the unit-based one; 한글 keeps both in an hp:switch
            case.append(Element("hh:tabItem", {"pos": pos // 2, "type": kind_name, "leader": lead, "unit": "HWPUNIT"}))
            default.append(Element("hh:tabItem", {"pos": pos, "type": kind_name, "leader": lead}))
        if count:
            el.sub("hp:switch", children=[Element("hp:case", {"hp:required-namespace": ns.HWPUNITCHAR}, case),
                                          Element("hp:default", children=default)])
        return el

    @staticmethod
    def _para_head(rd: Rd, level: int, start: int | None, bullet: bool = False) -> tuple[Element, str]:
        attr, width_adjust, text_offset, char_pr = rd.u32(), rd.i16(), rd.i16(), rd.u32()
        fmt = attr >> 5 & 0xF
        fmt_name = NUM_FORMATS[fmt] if fmt < len(NUM_FORMATS) else "DIGIT"
        attrs = {"start": start, "level": level, "align": ["LEFT", "CENTER", "RIGHT"][min(attr & 3, 2)],
                 "useInstWidth": attr >> 2 & 1, "autoIndent": attr >> 3 & 1, "widthAdjust": width_adjust,
                 "textOffsetType": "HWPUNIT" if attr >> 4 & 1 else "PERCENT", "textOffset": text_offset,
                 "numFormat": fmt_name, "charPrIDRef": char_pr,
                 "checkable": 1 if fmt_name.startswith("CIRCLED") else 0}  # [추정] no attribute bit for it was found
        return Element("hh:paraHead", attrs), fmt_name

    def _numbering(self, k: int, data: bytes) -> Element:
        rd = Rd(data)
        heads = []
        for level in range(1, 8):
            el, _ = self._para_head(rd, level, 1)
            el.children.append(rd.wstr())
            heads.append(el)
        start = rd.u16() if rd.left() >= 2 else 1
        if rd.left() >= 28:
            for el in heads:
                el.attrs["start"] = rd.u32()
        for level in range(8, 11):  # 5.1.0.0 and later
            if rd.left() < 14:
                break
            el, _ = self._para_head(rd, level, 1)
            el.children.append(rd.wstr())
            heads.append(el)
        if len(heads) > 7 and rd.left() >= 4 * (len(heads) - 7):
            for el in heads[7:]:
                el.attrs["start"] = rd.u32()
        return Element("hh:numbering", {"id": k, "start": start}, heads)

    def _bullet(self, k: int, data: bytes) -> Element:
        rd = Rd(data)
        head, _ = self._para_head(rd, 0, None)
        head.attrs["start"] = None
        ch = rd.u16()
        image = rd.i32() if rd.left() >= 4 else 0
        check = struct.unpack_from("<H", data, len(data) - 2)[0] if len(data) >= 24 else 0
        attrs = {"id": k, "char": chr(ch) if ch else "", "checkedChar": char_of(check) or None, "useImage": 1 if image else 0}
        children = [head]
        if image:  # 그림 글머리표: image info is contrast, brightness, effect, BinItem id
            contrast, bright, _effect, bin_id = struct.unpack_from("<bbBH", data, 18) if len(data) >= 23 else (0, 0, 0, image)
            children.insert(0, Element("hc:img", {"binaryItemIDRef": self.bin_ref(bin_id or image), "bright": bright,
                                                  "contrast": contrast, "effect": "REAL_PIC", "alpha": 0}))
        return Element("hh:bullet", attrs, children)

    def _para_pr(self, k: int, data: bytes) -> Element:
        d = data
        if len(d) < 42:
            raise R.HwpError(f"PARA_SHAPE {k} is too short ({len(d)} bytes)")
        attr1, left, right, indent, prev, nxt, old_spacing = struct.unpack_from("<Iiiiiii", d, 0)
        tab_def, number_ref, border_fill = struct.unpack_from("<HHH", d, 28)
        offsets = struct.unpack_from("<4h", d, 34)
        attr2 = struct.unpack_from("<I", d, 42)[0] if len(d) >= 46 else 0
        if len(d) >= 54:
            line_type = struct.unpack_from("<I", d, 46)[0] & 0x1F
            line_value = struct.unpack_from("<I", d, 50)[0]
        else:
            line_type, line_value = attr1 & 3, old_spacing
        level = struct.unpack_from("<I", d, 54)[0] if len(d) >= 58 else attr1 >> 25 & 7
        kind = attr1 >> 23 & 3
        heading = pick(list(HEADING), kind, "heading kind")
        if kind == 2 and number_ref > self.n_numbering:  # 0: no numbering chosen
            raise R.HwpError(f"PARA_SHAPE {k} refers to numbering {number_ref}, which does not exist")
        if kind == 3 and not 1 <= number_ref <= self.n_bullet:
            raise R.HwpError(f"PARA_SHAPE {k} refers to bullet {number_ref}, which does not exist")
        if tab_def >= max(self.n_tab, 1):
            raise R.HwpError(f"PARA_SHAPE {k} refers to tab definition {tab_def}, which does not exist")
        el = Element("hh:paraPr", {"id": k, "tabPrIDRef": tab_def, "condense": attr1 >> 9 & 0x7F,
                                   "fontLineHeight": attr1 >> 22 & 1, "snapToGrid": attr1 >> 8 & 1,
                                   "suppressLineNumbers": attr2 >> 6 & 1, "checked": 0})
        el.sub("hh:align", {"horizontal": pick(list(H_ALIGN), attr1 >> 2 & 7, "alignment"),
                            "vertical": pick(list(("BASELINE", "TOP", "CENTER", "BOTTOM")), attr1 >> 20 & 3, "vertical alignment")})
        head = {"type": heading, "idRef": number_ref if kind in (2, 3) else 0, "level": min(level, 9)}
        if kind == 1 and level >= 7:  # 개요 8-10 exist since the 2016 namespace; 한글 adds a level-less fallback
            el.sub("hp:switch", children=[
                Element("hp:case", {"hp:required-namespace": ns.HP10}, [Element("hh:heading", head)]),
                Element("hp:default", children=[Element("hh:heading", {"type": "NONE", "idRef": 0, "level": 0})])])
        else:
            el.sub("hh:heading", head)
        latin = ["KEEP_WORD", "HYPHENATION", "BREAK_WORD"][min(attr1 >> 5 & 3, 2)]
        el.sub("hh:breakSetting", {
            "breakLatinWord": latin, "breakNonLatinWord": "KEEP_WORD" if attr1 >> 7 & 1 else "BREAK_WORD",
            "widowOrphan": attr1 >> 16 & 1, "keepWithNext": attr1 >> 17 & 1, "keepLines": attr1 >> 18 & 1,
            "pageBreakBefore": attr1 >> 19 & 1, "lineWrap": ["BREAK", "SQUEEZE", "KEEP"][min(attr2 & 3, 2)]})
        el.sub("hh:autoSpacing", {"eAsianEng": attr2 >> 4 & 1, "eAsianNum": attr2 >> 5 & 1})
        spacing_type = pick(list(LINE_SPACING), line_type, "line spacing type")
        fixed = line_type != 0

        def margin(unit_based: bool) -> list[Element]:
            def conv(v: int) -> int:
                return int(v / 2) if unit_based else v

            out = [Element("hc:" + tag, {"value": conv(value), "unit": "HWPUNIT"})
                   for tag, value in (("intent", indent), ("left", left), ("right", right), ("prev", prev), ("next", nxt))]
            spacing = Element("hh:lineSpacing", {"type": spacing_type, "unit": "HWPUNIT",
                                                 "value": conv(line_value) if fixed else line_value})
            return [Element("hh:margin", children=out), spacing]

        # 한글 keeps the unit-based values in the HwpUnitChar branch and the binary (doubled) ones in the default
        el.sub("hp:switch", children=[Element("hp:case", {"hp:required-namespace": ns.HWPUNITCHAR}, margin(True)),
                                      Element("hp:default", children=margin(False))])
        el.sub("hh:border", {"borderFillIDRef": self.border(border_fill), "offsetLeft": offsets[0],
                             "offsetRight": offsets[1], "offsetTop": offsets[2], "offsetBottom": offsets[3],
                             "connect": attr1 >> 28 & 1, "ignoreMargin": attr1 >> 29 & 1})
        return el

    def _style(self, k: int, data: bytes) -> Element:
        rd = Rd(data)
        name, eng = rd.wstr(), rd.wstr()
        attr, nxt, lang, para, char = rd.u8(), rd.u8(), rd.u16(), rd.u16(), rd.u16()
        kind = "CHAR" if attr & 7 == 1 else "PARA"
        if kind == "PARA" and para >= max(self.n_para, 1):
            raise R.HwpError(f"style {name!r} refers to paragraph shape {para}, which does not exist")
        if char >= max(self.n_char, 1):
            raise R.HwpError(f"style {name!r} refers to character shape {char}, which does not exist")
        return Element("hh:style", {"id": k, "type": kind, "name": name, "engName": eng, "paraPrIDRef": para,
                                    "charPrIDRef": char, "nextStyleIDRef": nxt, "langID": lang, "lockForm": 0})

    def _memo_pr(self, k: int, data: bytes) -> Element:
        # [추정] 22 bytes: width, line type, line width, line/fill/active colors, memo type
        rd = Rd(data)
        width, line_type, line_width = rd.u32(), rd.u8(), rd.u8()
        line, fill, active, memo = rd.u32(), rd.u32(), rd.u32(), rd.u32() if rd.left() >= 4 else 0
        return Element("hh:memoPr", {
            "id": k, "width": width, "lineWidth": WIDTHS[line_width] if line_width < len(WIDTHS) else WIDTHS[0],
            "lineType": pick(BORDER_TYPES, line_type, "memo line type") if line_type else "SOLID",
            "lineColor": colorhex(line, "#000000"), "fillColor": colorhex(fill), "activeColor": colorhex(active),
            "memoType": ["NOMAL", "USER_INSERT", "USER_DELETE", "USER_UPDATE"][memo] if memo < 4 else "NOMAL"})

    # -- header.xml --

    def element(self, section_count: int) -> Element:
        by = self.by_tag
        root = Element("hh:head", {**ns.root_namespace_attrs(), "version": HEADER_VERSION, "secCnt": section_count})
        page, foot, end, pic, tbl, eq = self.begin
        root.sub("hh:beginNum", {"page": page, "footnote": foot, "endnote": end, "pic": pic, "tbl": tbl, "equation": eq})
        ref = root.sub("hh:refList")
        ref.sub("hh:fontfaces", {"itemCnt": len(LANGS)}, self._fonts())
        borders = [self._border_fill(k, r.data) for k, r in enumerate(by.get(R.TAG_BORDER_FILL, []), start=1)]
        self._border_fills = ref.sub("hh:borderFills", {"itemCnt": len(borders)}, borders)
        chars = [self._char_pr(k, r.data) for k, r in enumerate(by.get(R.TAG_CHAR_SHAPE, []))]
        ref.sub("hh:charProperties", {"itemCnt": len(chars)}, chars)
        tabs = [self._tab_pr(k, r.data) for k, r in enumerate(by.get(R.TAG_TAB_DEF, []))]
        ref.sub("hh:tabProperties", {"itemCnt": len(tabs)}, tabs)
        numberings = [self._numbering(k, r.data) for k, r in enumerate(by.get(R.TAG_NUMBERING, []), start=1)]
        ref.sub("hh:numberings", {"itemCnt": len(numberings)}, numberings)
        bullets = [self._bullet(k, r.data) for k, r in enumerate(by.get(R.TAG_BULLET, []), start=1)]
        if bullets:  # 한글 omits the list when it is empty
            ref.sub("hh:bullets", {"itemCnt": len(bullets)}, bullets)
        paras = [self._para_pr(k, r.data) for k, r in enumerate(by.get(R.TAG_PARA_SHAPE, []))]
        ref.sub("hh:paraProperties", {"itemCnt": len(paras)}, paras)
        styles = [self._style(k, r.data) for k, r in enumerate(by.get(R.TAG_STYLE, []))]
        ref.sub("hh:styles", {"itemCnt": len(styles)}, styles)
        memos = [self._memo_pr(k, r.data) for k, r in enumerate(by.get(R.TAG_MEMO_SHAPE, []), start=1)]
        if memos:
            ref.sub("hh:memoProperties", {"itemCnt": len(memos)}, memos)
        changes = [TRACK.decode_change(r.data) for r in by.get(R.TAG_TRACK_CHANGE, []) if len(r.data) >= 32]
        if changes:
            ref.sub("hh:trackChanges", {"itemCnt": len(changes)}, [
                Element("hh:trackChange", {"type": c["type"], "date": c["date"], "authorID": c["author"],
                                           "hide": c["hide"], "id": c["id"]}) for c in changes])
        authors = [TRACK.decode_author(r.data) for r in by.get(R.TAG_TRACK_CHANGE_AUTHOR, []) if len(r.data) >= 10]
        if authors:
            ref.sub("hh:trackChangeAuthors", {"itemCnt": len(authors)}, [
                Element("hh:trackChangeAuthor", {"name": a["name"], "mark": a["mark"], "id": a["id"]}) for a in authors])
        compat = by.get(R.TAG_COMPATIBLE_DOCUMENT)
        target = struct.unpack_from("<I", compat[0].data)[0] if compat and len(compat[0].data) >= 4 else 0
        root.sub("hh:compatibleDocument", {"targetProgram": ["HWP201X", "HWP200X", "MS_WORD"][min(target, 2)]},
                 [Element("hh:layoutCompatibility")])
        layout = by.get(R.TAG_LAYOUT_COMPATIBILITY)
        if layout and any(layout[0].data):
            self.warnings.append("layout compatibility flags were not converted")
        forbidden = by.get(R.TAG_FORBIDDEN_CHAR)
        if forbidden and any(forbidden[0].data):
            self.warnings.append("the forbidden-character table was not converted")
        root.sub("hh:docOption", children=[Element("hh:linkinfo", {"path": "", "pageInherit": 0, "footnoteInherit": 0})])
        root.sub("hh:trackchageConfig", {"flags": 56})  # sic, as 한글 writes it
        self._root = root
        return root
