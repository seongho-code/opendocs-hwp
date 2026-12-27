"""Shape shadows, connect lines and text art (글맵시) in HWP 5.0 records and their HWPX elements.

None of this is in the public spec text. The connect line and text art layouts, the text art shape numbers and the
shadow's transparency byte are taken from the read/write code of hwplib (Apache-2.0, layouts only) [관찰]; our earlier
guesses were wrong and 한글 did not draw the connect lines, mis-drew the text art or failed to open it. The shadow
kinds (SHADOW_TYPES) are still [추정]. Shared by the writer, the HWP 5.0 -> HWPX converter and
the editor (app/shapes3.py).
"""

from __future__ import annotations

import struct
from xml.etree import ElementTree as ET

from ..hwpx import namespaces as ns

HP = "{%s}" % ns.HP
HC = "{%s}" % ns.HC

#: [추정] shape shadow kinds in the order of their HWP 5.0 numbers (0 = none)
SHADOW_TYPES = ("NONE", "PARELLEL_LEFTTOP", "PARELLEL_RIGHTTOP", "PARELLEL_LEFTBOTTOM", "PARELLEL_RIGHTBOTTOM",
                "SHEAR_LEFTBOTTOM", "SHEAR_RIGHTBOTTOM", "SHEAR_LEFTTOP", "SHEAR_RIGHTTOP")
CONNECT_TYPES = ("STRAIGHT_NOARROW", "STRAIGHT_ONEWAY", "STRAIGHT_BOTH", "STROKE_NOARROW", "STROKE_ONEWAY",
                 "STROKE_BOTH", "ARC_NOARROW", "ARC_ONEWAY", "ARC_BOTH")
#: [관찰: hwplib/hwpxlib 열거형(Apache-2.0)] the 55 text art shapes 한글 knows, in HWP 5.0 number order; OWPML spells them
#: the same (``hp:textartPr@textShape``). The four names after them are our own presets from before this was known; they are
#: written as the shape in TEXTART_ALIAS and read back under the OWPML name.
TEXTART_OWPML_SHAPES = (
    "PARALLELOGRAM", "INVERTED_PARALLELOGRAM", "INVERTED_UPWARD_CASCADE", "INVERTED_DOWNWARD_CASCADE", "UPWARD_CASCADE",
    "DOWNWARD_CASCADE", "REDUCE_RIGHT", "REDUCE_LEFT", "ISOSCELES_TRAPEZOID", "INVERTED_ISOSCELES_TRAPEZOID",
    "TOP_RIBBON_RECTANGLE", "BOTTOM_RIBBON_RECTANGLE", "CHEVRON_DOWN", "CHEVRON", "BOW_TIE", "HEXAGON", "WAVE1", "WAVE2",
    "WAVE3", "WAVE4", "LEFT_TILT_CYLINDER", "RIGHT_TILT_CYLINDER", "BOTTOM_WIDE_CYLINDER", "TOP_WIDE_CYLINDER",
    "THIN_CURVE_UP1", "THIN_CURVE_UP2", "THIN_CURVE_DOWN1", "THIN_CURVE_DOWN2", "INVERSED_FINGERNAIL", "FINGERNAIL",
    "GINKO_LEAF1", "GINKO_LEAF2", "INFLATE_RIGHT", "INFLATE_LEFT", "INFLATE_UP_CONVEX", "INFLATE_BOTTOM_CONVEX",
    "DEFLATE_TOP", "DEFLATE_BOTTOM", "DEFLATE", "INFLATE", "INFLATE_TOP", "INFLATE_BOTTOM", "RECTANGLE", "LEFT_CYLINDER",
    "CYLINDER", "RIGHT_CYLINDER", "CIRCLE", "CURVE_DOWN", "ARCH_UP", "ARCH_DOWN", "SINGLE_LINE_CIRCLE1",
    "SINGLE_LINE_CIRCLE2", "TRIPLE_LINE_CIRCLE1", "TRIPLE_LINE_CIRCLE2", "DOUBLE_LINE_CIRCLE")
TEXTART_ALIAS = {"PLAIN": "RECTANGLE", "WAVE": "WAVE1", "SLANT_UP": "PARALLELOGRAM", "SLANT_DOWN": "INVERTED_PARALLELOGRAM"}
TEXTART_SHAPES = TEXTART_OWPML_SHAPES + tuple(TEXTART_ALIAS)
#: the styles the editor offers; 한글 also stores the font's own style name ("진하게") [관찰: hwpxlib SimpleTextArt]
TEXTART_STYLES = ("REGULAR", "BOLD", "ITALIC", "BOLD_ITALIC")
TEXTART_TYPES = ("UNKNOWN", "TTF", "HFT", "HTF")  # HTF: the misspelling an earlier version of this editor wrote
TEXTART_ALIGNS = ("LEFT", "RIGHT", "CENTER", "FULL", "TABLE")  # [관찰: hwplib] HWP 5.0 numbers 0-4, OWPML names


def _int(v: object, default: int = 0) -> int:
    try:
        return int(float(v))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def color_int(c: str) -> int:
    """COLORREF (0x00BBGGRR) of "#RRGGBB"."""
    return int(c[1:3], 16) | int(c[3:5], 16) << 8 | int(c[5:7], 16) << 16


def color_str(v: int) -> str:
    return "#%02X%02X%02X" % (v & 255, v >> 8 & 255, v >> 16 & 255)


# -- shadow ---------------------------------------------------------------------------------------------------------


def shadow_bytes(sh: dict | None, old: bytes | None = None) -> bytes:
    """The 22-byte shadow block after a shape's fill: type u32, colour, offsets i32, then six bytes. [관찰] type 0,
    colour B2B2B2 and zeros in every file; [관찰: hwplib 읽기 코드] the six bytes are the instance id u32, one skipped byte
    and the transparency u8 (percent)."""
    if sh is None:
        sh = {"type": "NONE", "color": "#B2B2B2", "offsetX": 0, "offsetY": 0, "alpha": 0}
    rest = bytearray(old[16:22] if old is not None and len(old) >= 22 else bytes(6))
    rest[5] = max(0, min(100, int(sh.get("alpha", 0))))
    kind = SHADOW_TYPES.index(sh["type"])
    return struct.pack("<IIii", kind, color_int(sh["color"]), int(sh["offsetX"]), int(sh["offsetY"])) + bytes(rest)


def parse_shadow(d: bytes, pos: int) -> dict | None:
    """The shadow model of the block at ``pos`` of SHAPE_COMPONENT data; None: no shadow or no (known) block."""
    if len(d) < pos + 16:
        return None
    kind, color, ox, oy = struct.unpack_from("<IIii", d, pos)
    if not kind or kind >= len(SHADOW_TYPES):
        return None
    alpha = d[pos + 21] if len(d) > pos + 21 else 0
    return {"type": SHADOW_TYPES[kind], "color": color_str(color), "offsetX": ox, "offsetY": oy,
            "alpha": min(alpha, 100)}


def shadow_from_element(el: ET.Element | None) -> dict | None:
    """The shadow model of an ``hp:shadow`` element, or None for no shadow."""
    if el is None or el.get("type", "NONE") == "NONE" or el.get("type") not in SHADOW_TYPES:
        return None
    color = el.get("color", "#B2B2B2")
    ok = len(color) == 7 and color[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in color[1:])
    return {"type": el.get("type"), "color": color.upper() if ok else "#B2B2B2", "offsetX": _int(el.get("offsetX")),
            "offsetY": _int(el.get("offsetY")), "alpha": max(0, min(100, _int(el.get("alpha"))))}


# -- connect line ---------------------------------------------------------------------------------------------------


def connect_from_element(el: ET.Element) -> dict:
    """{"connType", "points", "start", "end", "ctrl"} of an ``hp:connectLine`` element."""

    def end(tag: str) -> tuple[list[int], dict | None]:
        e = el.find(HP + tag)
        if e is None:
            e = el.find(HC + tag)
        if e is None:
            return [0, 0], None
        ref = _int(e.get("subjectIDRef"))
        return [_int(e.get("x")), _int(e.get("y"))], ({"ref": ref, "idx": _int(e.get("subjectIdx"))} if ref else None)

    (p1, s), (p2, e) = end("startPt"), end("endPt")
    cp = el.find(HP + "controlPoints")
    ctrl = [[_int(p.get("x")), _int(p.get("y")), _int(p.get("type"))] for p in (cp if cp is not None else [])]
    kind = el.get("type", "STRAIGHT_NOARROW")
    return {"connType": kind if kind in CONNECT_TYPES else "STRAIGHT_NOARROW", "points": [p1, p2], "start": s,
            "end": e, "ctrl": ctrl}


def connect_record(spec: dict) -> bytes:
    """The data of a connect line's SHAPE_COMPONENT_LINE record. [관찰: hwplib 읽기·쓰기 코드(Apache-2.0)] start x, y and
    end x, y (i32 each), kind u32, start object id and connection point, end object id and point (u32 each), the number
    of control points and each (x u32, y u32, type u16), then 4 zero bytes. (Our earlier guess interleaved the points
    with the object ids; 한글 did not draw those connect lines.)"""
    (x1, y1), (x2, y2) = spec["points"]
    s, e = spec["start"] or {"ref": 0, "idx": 0}, spec["end"] or {"ref": 0, "idx": 0}
    out = struct.pack("<4iI4I", x1, y1, x2, y2, CONNECT_TYPES.index(spec["connType"]), s["ref"], s["idx"],
                      e["ref"], e["idx"])
    out += struct.pack("<I", len(spec["ctrl"]))
    return out + b"".join(struct.pack("<iiH", x, y, t) for x, y, t in spec["ctrl"]) + bytes(4)


def parse_connect(d: bytes) -> dict | None:
    if len(d) < 40:
        return None
    x1, y1, x2, y2, kind, sref, sidx, eref, eidx, n = struct.unpack_from("<4iI5I", d, 0)
    if kind >= len(CONNECT_TYPES) or n > 64 or len(d) < 40 + 10 * n:
        return None
    ctrl = [list(struct.unpack_from("<iiH", d, 40 + 10 * k)) for k in range(n)]
    return {"connType": CONNECT_TYPES[kind], "points": [[x1, y1], [x2, y2]],
            "start": {"ref": sref, "idx": sidx} if sref else None,
            "end": {"ref": eref, "idx": eidx} if eref else None, "ctrl": ctrl}


# -- text art -------------------------------------------------------------------------------------------------------


def textart_corners(shape: str, w: int, h: int) -> list[list[int]]:
    """The four corners (top left, top right, bottom right, bottom left) a text art preset stretches its text over."""
    shear = w // 5
    shape = TEXTART_ALIAS.get(shape, shape)
    if shape == "PARALLELOGRAM":
        return [[shear, 0], [w, 0], [w - shear, h], [0, h]]
    if shape == "INVERTED_PARALLELOGRAM":
        return [[0, 0], [w - shear, 0], [w, h], [shear, h]]
    if shape == "SLANT_UP":
        return [[shear, 0], [w, 0], [w - shear, h], [0, h]]
    if shape == "SLANT_DOWN":
        return [[0, 0], [w - shear, 0], [w, h], [shear, h]]
    return [[0, 0], [w, 0], [w, h], [0, h]]


def textart_from_element(el: ET.Element) -> dict:
    """The text art model of an ``hp:textart`` element (corner points and settings)."""
    pr = el.find(HP + "textartPr")

    def g(k: str, d: str) -> str:
        return pr.get(k, d) if pr is not None else d

    pts = []
    for k in range(4):
        p = el.find(HC + f"pt{k}")
        pts.append([_int(p.get("x")), _int(p.get("y"))] if p is not None else None)
    return {"text": el.get("text", ""), "fontName": g("fontName", "함초롬돋움"), "fontStyle": g("fontStyle", "REGULAR"),
            "fontType": g("fontType", "TTF"), "textShape": g("textShape", "PLAIN"),
            "lineSpacing": _int(g("lineSpacing", "120"), 120), "charSpacing": _int(g("charSpacing", "100"), 100),
            "align": g("align", "CENTER"), "pts": pts if all(pts) else None}


def _wstr(s: str) -> bytes:
    raw = s.encode("utf-16-le")
    return struct.pack("<H", len(raw) // 2) + raw


def _rstr(d: bytes, pos: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<H", d, pos)
    end = pos + 2 + 2 * n
    if end > len(d):
        raise ValueError("string out of range")
    return d[pos + 2:end].decode("utf-16-le"), end


def textart_record(ta: dict, size: tuple[int, int]) -> bytes:
    """SHAPE_COMPONENT_TEXTART data. [관찰: hwplib 읽기·쓰기 코드(Apache-2.0)] the four corner points (x, y i32 each), the
    text, font name and font style (each a WORD length and UTF-16 characters), then i32 values: font kind (0 unknown,
    1 TTF, 2 HFT), shape (0-54), line spacing, character spacing, alignment (0 left, 1 right, 2 center, 3 full,
    4 table), shadow kind, shadow offset x and y, then the shadow colour (u32) and the outline: its point count and
    the points (x, y i32). (Our earlier guess started with the text and had the alignment and shadow fields in
    another order; 한글 drew the text sheared or the viewer crashed.)"""
    pts = ta["pts"] or textart_corners(ta["textShape"], *size)
    out = struct.pack("<8i", *(v for p in pts for v in p))
    # 한글's HWPX writes a line break of the text as the two symbols U+240D U+240A; the record holds CR LF [추정]
    out += _wstr(ta["text"].replace("\u240d", "\r").replace("\u240a", "\n")) + _wstr(ta["fontName"]) + _wstr(ta["fontStyle"])
    shape = TEXTART_ALIAS.get(ta["textShape"], ta["textShape"])
    out += struct.pack("<5i", {"UNKNOWN": 0, "TTF": 1, "HFT": 2, "HTF": 2}.get(ta["fontType"], 1),
                       TEXTART_OWPML_SHAPES.index(shape) if shape in TEXTART_OWPML_SHAPES else 42,
                       ta["lineSpacing"], ta["charSpacing"],
                       TEXTART_ALIGNS.index(ta["align"]) if ta["align"] in TEXTART_ALIGNS else 2)
    return out + struct.pack("<iiiIi", 0, 0, 0, 0xB2B2B2, 0)


def parse_textart(d: bytes) -> dict | None:
    try:
        pts = list(struct.unpack_from("<8i", d, 0))
        text, pos = _rstr(d, 32)
        font, pos = _rstr(d, pos)
        style, pos = _rstr(d, pos)
        ftype, shape, line, char, align = struct.unpack_from("<5i", d, pos)
    except (struct.error, ValueError, UnicodeDecodeError):
        return None
    if not (0 <= ftype <= 2 and 0 <= shape < len(TEXTART_OWPML_SHAPES) and 0 <= align < len(TEXTART_ALIGNS)):
        return None
    text = text.replace("\r", "\u240d").replace("\n", "\u240a")  # as 한글 writes it in HWPX
    return {"text": text, "fontName": font, "fontStyle": style or "REGULAR",
            "fontType": TEXTART_TYPES[ftype], "textShape": TEXTART_OWPML_SHAPES[shape], "lineSpacing": line,
            "charSpacing": char, "align": TEXTART_ALIGNS[align], "pts": [pts[0:2], pts[2:4], pts[4:6], pts[6:8]]}
