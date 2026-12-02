"""Equations (수식) in the editor, shared by the HWPX and HWP 5.0 adapters.

The model item of an equation is an object item (``inline``, ``width``, ``height``, ``pos``, ... as in
objects.py) plus the field ``eq``::

    {"kind": "equation", ..., "eq": {"script": "{a} over {b}", "size": 1000 (HWPUNIT; the base size, 1000 = 10 pt),
     "color": "#000000", "lineMode": "CHAR" | "LINE", "baseLine": 0..100 (percent of the height above the baseline),
     "version": "Equation Version 60", "font": "HYhwpEQ"}}

A new equation follows the new-control protocol (common.py): ``tmp``, ``cs``, ``kind``, ``inline: true``, ``width``,
``height`` (the box the editor measured for the script), ``eq``. The editor may change ``eq`` and the size of a
known equation; placement fields are not edited for equations. Only what differs from the exported value is
written back, so an unchanged equation stays byte-identical.

Files: HWPX ``hp:equation`` (attributes version, baseLine, textColor, baseUnit, lineMode, font; child ``hp:script``;
box in ``hp:sz``); HWP 5.0 ``eqed`` CTRL_HEADER (object common, box at bytes 16..24) with the EQEDIT record
[스펙 table 104/105]: attribute (bit 0 = line mode), script (WORD length + WCHARs), base size, colour, base line (short),
a zero WORD [관찰], version and font name as strings.
"""

from __future__ import annotations

import secrets
import struct
import xml.etree.ElementTree as ET

from ..hwpx import namespaces as ns
from .common import EditError

HP = "{%s}" % ns.HP

MAX_SCRIPT = 20000
MIN_SIZE, MAX_SIZE = 100, 20000  # base size in HWPUNIT (1 pt = 100)
MAX_BOX = 0xFFFFFF
LINE_MODES = ("CHAR", "LINE")
DEFAULT_VERSION = "Equation Version 60"
DEFAULT_FONT = "HYhwpEQ"
FIELDS = ("script", "size", "color", "lineMode", "baseLine", "version", "font")


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _color_ok(v: object) -> bool:
    return isinstance(v, str) and len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in v[1:])


def _script_ok(v: object) -> bool:
    if not isinstance(v, str) or len(v) > MAX_SCRIPT:
        return False
    if any(ord(c) < 32 and c not in "\n\r\t" for c in v):
        return False
    if any(0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in v):
        return False
    return True


def _name_ok(v: object) -> bool:
    return isinstance(v, str) and len(v) <= 64 and all(32 <= ord(c) < 0xD800 for c in v)


def check_eq(eq: object) -> dict:
    """The normalized ``eq`` of an equation item, or EditError."""
    if not isinstance(eq, dict):
        raise EditError("an equation needs its eq fields")
    script = eq.get("script")
    if not _script_ok(script):
        raise EditError("bad equation script")
    size = eq.get("size")
    if not (_is_int(size) and MIN_SIZE <= size <= MAX_SIZE):
        raise EditError(f"bad equation size: {size!r}")
    if not _color_ok(eq.get("color", "#000000")):
        raise EditError(f"bad equation colour: {eq.get('color')!r}")
    if eq.get("lineMode", "CHAR") not in LINE_MODES:
        raise EditError(f"bad equation line mode: {eq.get('lineMode')!r}")
    base = eq.get("baseLine", 0)
    if not (_is_int(base) and 0 <= base <= 100):
        raise EditError(f"bad equation base line: {base!r}")
    for k, d in (("version", DEFAULT_VERSION), ("font", DEFAULT_FONT)):
        if not _name_ok(eq.get(k, d)):
            raise EditError(f"bad equation {k}: {eq.get(k)!r}")
    return {"script": script, "size": size, "color": eq.get("color", "#000000").upper(),
            "lineMode": eq.get("lineMode", "CHAR"), "baseLine": base,
            "version": eq.get("version", DEFAULT_VERSION), "font": eq.get("font", DEFAULT_FONT)}


def check_box(it: dict) -> tuple[int, int]:
    w, h = it.get("width"), it.get("height")
    if not (_is_int(w) and _is_int(h) and 1 <= w <= MAX_BOX and 1 <= h <= MAX_BOX):
        raise EditError("bad equation size")
    return w, h


def check_new(it: dict) -> tuple[dict, int, int]:
    """(eq, width, height) of a new equation item."""
    eq = check_eq(it.get("eq"))
    w, h = check_box(it)
    if it.get("inline") is not True:
        raise EditError("an equation is inserted as a character")
    return eq, w, h


def snapshot(it: dict) -> tuple:
    """What may change on a known equation, as exported."""
    eq = it.get("eq") or {}
    return (tuple(eq.get(k) for k in FIELDS), it.get("width"), it.get("height"))


def changes(base: tuple, it: dict) -> tuple[dict, int, int] | None:
    """(eq, width, height) when the editor changed the equation, else None; values are checked only then."""
    if snapshot(it) == base:
        return None
    eq = check_eq(it.get("eq"))
    w, h = check_box(it)
    return eq, w, h


# ---------------------------------------------------------------------------
# HWPX
# ---------------------------------------------------------------------------


def _int(v: str | None, default: int = 0) -> int:
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


def export_hwpx(el: ET.Element) -> dict:
    script = el.find(HP + "script")
    color = el.get("textColor", "#000000")
    return {"script": (script.text or "") if script is not None else "", "size": _int(el.get("baseUnit"), 1000),
            "color": color.upper() if _color_ok(color) else "#000000", "lineMode": el.get("lineMode", "CHAR"),
            "baseLine": _int(el.get("baseLine")), "version": el.get("version", DEFAULT_VERSION),
            "font": el.get("font", DEFAULT_FONT)}


def _set_attrs(el: ET.Element, eq: dict) -> None:
    el.set("version", eq["version"])
    el.set("baseLine", str(eq["baseLine"]))
    el.set("textColor", eq["color"])
    el.set("baseUnit", str(eq["size"]))
    el.set("lineMode", eq["lineMode"])
    el.set("font", eq["font"])


def hwpx_build(eq: dict, width: int, height: int, z_order: int = 0) -> ET.Element:
    """A new inline ``hp:equation`` the way 한글 writes one [관찰: hwpxlib SimpleEquation]."""
    el = ET.Element(HP + "equation", {
        "id": str(1_000_000_001 + secrets.randbelow(1_000_000_000)), "zOrder": str(z_order),
        "numberingType": "EQUATION", "textWrap": "TOP_AND_BOTTOM", "textFlow": "BOTH_SIDES", "lock": "0",
        "dropcapstyle": "None"})
    _set_attrs(el, eq)
    ET.SubElement(el, HP + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                  "heightRelTo": "ABSOLUTE", "protect": "0"})
    ET.SubElement(el, HP + "pos", {
        "treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0", "holdAnchorAndSO": "0",
        "vertRelTo": "PARA", "horzRelTo": "PARA", "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": "0",
        "horzOffset": "0"})
    ET.SubElement(el, HP + "outMargin", {"left": "56", "right": "56", "top": "0", "bottom": "0"})
    comment = ET.SubElement(el, HP + "shapeComment")
    comment.text = "수식입니다."
    ET.SubElement(el, HP + "script").text = eq["script"]
    return el


def hwpx_apply(el: ET.Element, eq: dict, width: int, height: int) -> None:
    _set_attrs(el, eq)
    script = el.find(HP + "script")
    if script is None:
        script = ET.SubElement(el, HP + "script")
    script.text = eq["script"]
    sz = el.find(HP + "sz")
    if sz is not None:
        sz.set("width", str(width))
        sz.set("height", str(height))


# ---------------------------------------------------------------------------
# HWP 5.0
# ---------------------------------------------------------------------------


def _wstr_pack(text: str) -> bytes:
    data = text.encode("utf-16-le")
    return struct.pack("<H", len(data) // 2) + data


def _wstr_read(data: bytes, pos: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<H", data, pos)
    pos += 2
    if pos + 2 * n > len(data):
        raise struct.error("string runs past the record")
    return data[pos: pos + 2 * n].decode("utf-16-le", "replace"), pos + 2 * n


def parse_eqedit(data: bytes) -> dict | None:
    """The ``eq`` fields of an EQEDIT record, or None when it is not readable."""
    try:
        attr = struct.unpack_from("<I", data)[0]
        script, pos = _wstr_read(data, 4)
        size, colorref, base = struct.unpack_from("<IIh", data, pos)
        pos += 12
        version, font = DEFAULT_VERSION, DEFAULT_FONT
        if len(data) >= pos + 4:  # a zero WORD, then the version and the font name
            version, pos = _wstr_read(data, pos)
            font, pos = _wstr_read(data, pos)
    except struct.error:
        return None
    color = "#%02X%02X%02X" % (colorref & 0xFF, colorref >> 8 & 0xFF, colorref >> 16 & 0xFF)
    return {"script": script, "size": size, "color": color, "lineMode": "LINE" if attr & 1 else "CHAR",
            "baseLine": base, "version": version, "font": font}


def eqedit_data(eq: dict, old: bytes | None = None) -> bytes:
    """EQEDIT record data for ``eq``; the attribute bits other than the line mode, the zero WORD and anything after
    the strings are taken from the old record."""
    attr = 0
    tail = b""
    if old:
        try:
            attr = struct.unpack_from("<I", old)[0] & ~1
            _, pos = _wstr_read(old, 4)
            pos += 12
            if len(old) >= pos + 4:
                _, p2 = _wstr_read(old, pos)
                _, p3 = _wstr_read(old, p2)
                tail = old[p3:]
        except struct.error:
            tail = b""
    attr |= 1 if eq["lineMode"] == "LINE" else 0
    c = eq["color"]
    colorref = int(c[1:3], 16) | int(c[3:5], 16) << 8 | int(c[5:7], 16) << 16
    return (struct.pack("<I", attr) + _wstr_pack(eq["script"]) + struct.pack("<IIhH", eq["size"], colorref, eq["baseLine"], 0)
            + _wstr_pack(eq["version"]) + _wstr_pack(eq["font"]) + tail)
