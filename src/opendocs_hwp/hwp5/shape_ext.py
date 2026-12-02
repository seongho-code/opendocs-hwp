"""Shape shadows, connect lines and text art (글맵시) in HWP 5.0 records and their HWPX elements.

Nothing here is in the public spec text and none of our sample files has a connect line, a text art or a shape with a
shadow, so every layout below is [추정] (a guess from the HWPX attributes and from how other tools describe the
format); the records have to be checked in the Hancom viewer. Shared by the writer, the HWP 5.0 -> HWPX converter and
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
TEXTART_SHAPES = ("PLAIN", "ARCH_UP", "ARCH_DOWN", "WAVE", "SLANT_UP", "SLANT_DOWN")
TEXTART_STYLES = ("REGULAR", "BOLD", "ITALIC", "BOLD_ITALIC")
TEXTART_TYPES = ("UNKNOWN", "TTF", "HTF")
TEXTART_ALIGNS = ("LEFT", "CENTER", "RIGHT", "FULL")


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
    colour B2B2B2 and zeros in every file; [추정] the first of the six bytes is the transparency (percent)."""
    if sh is None:
        sh = {"type": "NONE", "color": "#B2B2B2", "offsetX": 0, "offsetY": 0, "alpha": 0}
    rest = bytearray(old[16:22] if old is not None and len(old) >= 22 else bytes(6))
    rest[0] = max(0, min(100, int(sh.get("alpha", 0))))
    kind = SHADOW_TYPES.index(sh["type"])
    return struct.pack("<IIii", kind, color_int(sh["color"]), int(sh["offsetX"]), int(sh["offsetY"])) + bytes(rest)


def parse_shadow(d: bytes, pos: int) -> dict | None:
    """The shadow model of the block at ``pos`` of SHAPE_COMPONENT data; None: no shadow or no (known) block."""
    if len(d) < pos + 16:
        return None
    kind, color, ox, oy = struct.unpack_from("<IIii", d, pos)
    if not kind or kind >= len(SHADOW_TYPES):
        return None
    alpha = d[pos + 16] if len(d) > pos + 16 else 0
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
    """[추정] the data of a connect line's SHAPE_COMPONENT_LINE record: kind u32, start (x, y, object id, connection
    point), end (x, y, id, point), the number of control points and each (x i32, y i32, type u16)."""
    (x1, y1), (x2, y2) = spec["points"]
    s, e = spec["start"] or {"ref": 0, "idx": 0}, spec["end"] or {"ref": 0, "idx": 0}
    out = struct.pack("<I2iII2iII", CONNECT_TYPES.index(spec["connType"]), x1, y1, s["ref"], s["idx"], x2, y2,
                      e["ref"], e["idx"])
    out += struct.pack("<I", len(spec["ctrl"]))
    return out + b"".join(struct.pack("<iiH", x, y, t) for x, y, t in spec["ctrl"])


def parse_connect(d: bytes) -> dict | None:
    if len(d) < 40:
        return None
    kind, x1, y1, sref, sidx, x2, y2, eref, eidx, n = struct.unpack_from("<I2iII2iIII", d, 0)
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
    """[추정] SHAPE_COMPONENT_TEXTART data: text, four corner points, font name and style, font kind, shape, line and
    character spacing, alignment, a shadow (kind, colour, offsets) and an empty outline list."""
    pts = ta["pts"] or textart_corners(ta["textShape"], *size)
    out = _wstr(ta["text"]) + struct.pack("<8i", *(v for p in pts for v in p))
    out += _wstr(ta["fontName"]) + _wstr(ta["fontStyle"])
    out += struct.pack("<IIiiI", TEXTART_TYPES.index(ta["fontType"]) if ta["fontType"] in TEXTART_TYPES else 1,
                       TEXTART_SHAPES.index(ta["textShape"]) if ta["textShape"] in TEXTART_SHAPES else 0,
                       ta["lineSpacing"], ta["charSpacing"],
                       TEXTART_ALIGNS.index(ta["align"]) if ta["align"] in TEXTART_ALIGNS else 1)
    return out + struct.pack("<IIiiI", 0, 0xB2B2B2, 0, 0, 0)


def parse_textart(d: bytes) -> dict | None:
    try:
        text, pos = _rstr(d, 0)
        pts = list(struct.unpack_from("<8i", d, pos))
        pos += 32
        font, pos = _rstr(d, pos)
        style, pos = _rstr(d, pos)
        ftype, shape, line, char, align = struct.unpack_from("<IIiiI", d, pos)
    except (struct.error, ValueError, UnicodeDecodeError):
        return None
    if ftype >= len(TEXTART_TYPES) or shape >= len(TEXTART_SHAPES) or align >= len(TEXTART_ALIGNS):
        return None
    return {"text": text, "fontName": font, "fontStyle": style if style in TEXTART_STYLES else "REGULAR",
            "fontType": TEXTART_TYPES[ftype], "textShape": TEXTART_SHAPES[shape], "lineSpacing": line,
            "charSpacing": char, "align": TEXTART_ALIGNS[align], "pts": [pts[0:2], pts[2:4], pts[4:6], pts[6:8]]}
