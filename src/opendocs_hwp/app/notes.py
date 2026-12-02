"""각주/미주 모양 (footnote and endnote shape) and the section's first page number, edited in the editor.

The shapes are not controls: the model's ``sections[k]["noteShapes"]`` holds one dict per kind::

    {"footnote": SHAPE, "endnote": SHAPE}
    SHAPE = {"format", "userChar", "prefix", "suffix", "sup", "start", "numbering", "place", "beneath",
             "lineLength", "lineType", "lineWidth", "lineColor", "above", "below", "between"}

``format`` is a number shape of ``NOTE_FORMATS`` (the 17 of the numbering plus ``SYMBOL`` = 한글's four
repeated characters and ``USER_CHAR`` = ``userChar`` repeated); ``prefix``/``suffix`` are one character or
``""``; ``start`` the number the section's notes start with; ``numbering`` ``CONTINUOUS`` (앞 구역에 이어서),
``ON_SECTION`` (구역마다 새로) or ``ON_PAGE`` (쪽마다 새로, footnotes only); ``place`` ``EACH_COLUMN`` /
``MERGED_COLUMN`` / ``RIGHT_MOST_COLUMN`` (footnotes) or ``END_OF_DOCUMENT`` / ``END_OF_SECTION`` (endnotes);
``beneath`` puts the note straight after the text; ``lineLength`` is HWPUNIT, or a negative preset (-1 is
the short line of 한글's default [추정: one third of the column; the other negative values are not known]),
``lineType`` one of the border types, ``lineWidth`` a width of the border widths (``"0.12 mm"``),
``above``/``below``/``between`` the spaces above the line, below it and between notes (HWPUNIT).

Saved into HWPX ``hp:secPr/hp:footNotePr`` / ``hp:endNotePr`` and the two ``FOOTNOTE_SHAPE`` records under the
``secd`` control [스펙 table 133/134]; only a shape that differs from the file is written (the other bytes stay).
Because 한글 stores the decoration and number shape in every note too (HWPX ``hp:footNote@suffixChar`` and its
``hp:autoNum``, HWP 5.0 the ``fn  ``/``en  `` header and its ``atno``), those are updated for the notes of the
section when the shape changed. ``sections[k]["pageStart"]`` (the first page number of the section, 0 = continue)
is written here too: HWPX ``hp:startNum@page``, HWP 5.0 ``secd`` bytes 20-21.
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwp5.writer import _cid
from ..hwpx import namespaces as ns
from .common import BORDER_TYPES, NUM_FORMATS, EditError, _int_in

HP = "{%s}" % ns.HP

NOTE_FORMATS = NUM_FORMATS + ["SYMBOL", "USER_CHAR"]
NOTE_FORMAT_CODES = {name: i for i, name in enumerate(NUM_FORMATS)} | {"SYMBOL": 0x80, "USER_CHAR": 0x81}
NUMBERINGS = ("CONTINUOUS", "ON_SECTION", "ON_PAGE")
PLACES = {"footnote": ("EACH_COLUMN", "MERGED_COLUMN", "RIGHT_MOST_COLUMN"),
          "endnote": ("END_OF_DOCUMENT", "END_OF_SECTION")}
WIDTHS = ["0.1 mm", "0.12 mm", "0.15 mm", "0.2 mm", "0.25 mm", "0.3 mm", "0.4 mm", "0.5 mm", "0.6 mm", "0.7 mm",
          "1.0 mm", "1.5 mm", "2.0 mm", "3.0 mm", "4.0 mm", "5.0 mm"]
FIELDS = ("format", "userChar", "prefix", "suffix", "sup", "start", "numbering", "place", "beneath", "lineLength",
          "lineType", "lineWidth", "lineColor", "above", "below", "between")
DEFAULT = {"footnote": {"format": "DIGIT", "userChar": "", "prefix": "", "suffix": ")", "sup": False, "start": 1,
                        "numbering": "CONTINUOUS", "place": "EACH_COLUMN", "beneath": False, "lineLength": -1,
                        "lineType": "SOLID", "lineWidth": "0.12 mm", "lineColor": "#000000", "above": 850,
                        "below": 567, "between": 283},
           "endnote": {"format": "DIGIT", "userChar": "", "prefix": "", "suffix": ")", "sup": False, "start": 1,
                       "numbering": "CONTINUOUS", "place": "END_OF_DOCUMENT", "beneath": False,
                       "lineLength": 14692344, "lineType": "SOLID", "lineWidth": "0.12 mm", "lineColor": "#000000",
                       "above": 850, "below": 567, "between": 0}}
_COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")
KINDS = ("footnote", "endnote")


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _char(value: object, what: str) -> str:
    if value is None or value == "":
        return ""
    if not (isinstance(value, str) and len(value) == 1 and 0x20 <= ord(value) <= 0xFFFF):
        raise EditError(f"bad note shape {what}: {value!r}")
    return value


def check_shape(kind: str, shape: object) -> dict:
    """The checked shape (a copy), or ``EditError``."""
    if not isinstance(shape, dict):
        raise EditError(f"bad {kind} shape")
    out = {}
    if shape.get("format") not in NOTE_FORMATS:
        raise EditError(f"bad {kind} number format {shape.get('format')!r}")
    out["format"] = shape["format"]
    for k in ("userChar", "prefix", "suffix"):
        out[k] = _char(shape.get(k), k)
    if out["format"] == "USER_CHAR" and not out["userChar"]:
        raise EditError("the 사용자 문자 number format needs the character")
    for k in ("sup", "beneath"):
        if not isinstance(shape.get(k), bool):
            raise EditError(f"bad {kind} shape: {k} must be true or false")
        out[k] = shape[k]
    if not _int_in(shape.get("start"), 1, 65535):
        raise EditError(f"bad {kind} start number {shape.get('start')!r}")
    out["start"] = shape["start"]
    allowed = NUMBERINGS if kind == "footnote" else NUMBERINGS[:2]
    if shape.get("numbering") not in allowed:
        raise EditError(f"bad {kind} numbering {shape.get('numbering')!r}")
    out["numbering"] = shape["numbering"]
    if shape.get("place") not in PLACES[kind]:
        raise EditError(f"bad {kind} position {shape.get('place')!r}")
    out["place"] = shape["place"]
    if not _int_in(shape.get("lineLength"), -100, 100_000_000):
        raise EditError(f"bad separator line length {shape.get('lineLength')!r}")
    out["lineLength"] = shape["lineLength"]
    if shape.get("lineType") not in BORDER_TYPES:
        raise EditError(f"bad separator line type {shape.get('lineType')!r}")
    out["lineType"] = shape["lineType"]
    if shape.get("lineWidth") not in WIDTHS:
        raise EditError(f"bad separator line width {shape.get('lineWidth')!r}")
    out["lineWidth"] = shape["lineWidth"]
    if not (isinstance(shape.get("lineColor"), str) and _COLOR.match(shape["lineColor"])):
        raise EditError(f"bad separator line colour {shape.get('lineColor')!r}")
    out["lineColor"] = shape["lineColor"].lower()
    for k in ("above", "below", "between"):
        if not _int_in(shape.get(k), 0, 32767):
            raise EditError(f"bad note spacing {k} = {shape.get(k)!r}")
        out[k] = shape[k]
    return out


def check_model(model: dict, base: dict | None = None) -> None:
    """Shapes that differ from the file's are checked (an odd file is not the editor's fault); the section's first
    page number must be a page number."""
    for sec in model["sections"]:
        shapes = sec.get("noteShapes")
        if shapes is not None:
            if not isinstance(shapes, dict):
                raise EditError("bad note shapes")
            old = (base or {}).get(sec.get("key")) or {}
            for kind in KINDS:
                if kind in shapes and shapes[kind] != old.get(kind):
                    check_shape(kind, shapes[kind])
        if "pageStart" in sec and not _int_in(sec["pageStart"], 0, 65535):
            raise EditError(f"bad first page number {sec['pageStart']!r}")


# -- HWPX -----------------------------------------------------------------------


def _hwpx_sec_pr(root: ET.Element) -> ET.Element | None:
    from .sections import hwpx_sec_pr

    return hwpx_sec_pr(root)


def hwpx_shape(el: ET.Element | None, kind: str) -> dict:
    out = dict(DEFAULT[kind])
    if el is None:
        return out
    fmt, line, space = el.find(HP + "autoNumFormat"), el.find(HP + "noteLine"), el.find(HP + "noteSpacing")
    num, place = el.find(HP + "numbering"), el.find(HP + "placement")
    if fmt is not None:
        out.update(format=fmt.get("type", "DIGIT"), userChar=fmt.get("userChar", ""), prefix=fmt.get("prefixChar", ""),
                   suffix=fmt.get("suffixChar", ""), sup=fmt.get("supscript") == "1")
    if line is not None:
        out.update(lineLength=_int(line.get("length"), -1), lineType=line.get("type", "SOLID"),
                   lineWidth=_norm_width(line.get("width")), lineColor=(line.get("color") or "#000000").lower())
    if space is not None:
        out.update(above=_int(space.get("aboveLine")), below=_int(space.get("belowLine")),
                   between=_int(space.get("betweenNotes")))
    if num is not None:
        out.update(numbering=num.get("type", "CONTINUOUS"), start=_int(num.get("newNum"), 1))
    if place is not None:
        out.update(place=place.get("place", out["place"]), beneath=place.get("beneathText") == "1")
    return out


def _norm_width(value: str | None) -> str:
    v = (value or "0.12 mm").replace("mm", " mm").replace("  ", " ").strip()
    return v if v in WIDTHS else v


def hwpx_export(root: ET.Element) -> dict:
    sec_pr = _hwpx_sec_pr(root)
    if sec_pr is None:
        return {k: dict(DEFAULT[k]) for k in KINDS}
    return {"footnote": hwpx_shape(sec_pr.find(HP + "footNotePr"), "footnote"),
            "endnote": hwpx_shape(sec_pr.find(HP + "endNotePr"), "endnote")}


def _sub(parent: ET.Element, tag: str) -> ET.Element:
    el = parent.find(HP + tag)
    return el if el is not None else ET.SubElement(parent, HP + tag)


def _hwpx_write(sec_pr: ET.Element, tag: str, shape: dict) -> None:
    el = sec_pr.find(HP + tag)
    if el is None:
        el = ET.Element(HP + tag)
        pos = sec_pr.find(HP + "pageBorderFill")
        if pos is not None:
            sec_pr.insert(list(sec_pr).index(pos), el)
        else:
            sec_pr.append(el)
    _sub(el, "autoNumFormat").attrib.update(
        {"type": shape["format"], "userChar": shape["userChar"], "prefixChar": shape["prefix"],
         "suffixChar": shape["suffix"], "supscript": "1" if shape["sup"] else "0"})
    _sub(el, "noteLine").attrib.update(
        {"length": str(shape["lineLength"]), "type": shape["lineType"], "width": shape["lineWidth"],
         "color": shape["lineColor"].upper()})
    _sub(el, "noteSpacing").attrib.update(
        {"betweenNotes": str(shape["between"]), "belowLine": str(shape["below"]), "aboveLine": str(shape["above"])})
    _sub(el, "numbering").attrib.update({"type": shape["numbering"], "newNum": str(shape["start"])})
    _sub(el, "placement").attrib.update({"place": shape["place"], "beneathText": "1" if shape["beneath"] else "0"})


def hwpx_apply(root: ET.Element, sec: dict, base: dict | None) -> bool:
    shapes = sec.get("noteShapes")
    if shapes is None:
        return False
    sec_pr = _hwpx_sec_pr(root)
    changed = False
    for kind, tag in (("footnote", "footNotePr"), ("endnote", "endNotePr")):
        if kind not in shapes or shapes[kind] == (base or {}).get(kind):
            continue
        if sec_pr is None:
            raise EditError("the section has no section definition")
        shape = check_shape(kind, shapes[kind])
        _hwpx_write(sec_pr, tag, shape)
        _hwpx_sync(root, kind, shape)
        changed = True
    return changed


def _hwpx_sync(root: ET.Element, kind: str, shape: dict) -> None:
    """Every note of the section gets the shape's decoration and number shape (as 한글 does)."""
    for note in root.iter(HP + ("footNote" if kind == "footnote" else "endNote")):
        note.set("suffixChar", str(ord(shape["suffix"])) if shape["suffix"] else "0")
        if note.get("prefixChar") is not None:
            note.set("prefixChar", str(ord(shape["prefix"])) if shape["prefix"] else "0")
        for auto in note.iter(HP + "autoNum"):
            if auto.get("numType") == kind.upper():
                fmt = auto.find(HP + "autoNumFormat")
                if fmt is None:
                    fmt = ET.SubElement(auto, HP + "autoNumFormat")
                fmt.attrib.update({"type": shape["format"], "userChar": shape["userChar"],
                                   "prefixChar": shape["prefix"], "suffixChar": shape["suffix"],
                                   "supscript": "1" if shape["sup"] else "0"})


def hwpx_start(root: ET.Element, sec: dict) -> bool:
    """The section's first page number (``hp:startNum@page``)."""
    if "pageStart" not in sec:
        return False
    sec_pr = _hwpx_sec_pr(root)
    start = sec_pr.find(HP + "startNum") if sec_pr is not None else None
    if start is None or _int(start.get("page")) == sec["pageStart"]:
        return False
    start.set("page", str(sec["pageStart"]))
    return True


# -- HWP 5.0 --------------------------------------------------------------------


def _shape_nodes(secd) -> list:
    return [c for c in secd.children if c.rec.tag == R.TAG_FOOTNOTE_SHAPE]


def _wchar(code: int) -> str:
    return chr(code) if code else ""


def hwp5_shape(data: bytes, kind: str) -> dict:
    out = dict(DEFAULT[kind])
    if len(data) < 28:
        return out
    attr, user, prefix, suffix, start, length, above, below, between, ltype, lwidth, color = struct.unpack_from(
        "<IHHHHiHHHBBI", data)
    code = attr & 0xFF
    names = {v: k for k, v in NOTE_FORMAT_CODES.items()}
    places = PLACES[kind]
    out.update(format=names.get(code, f"RAW_{code}"), userChar=_wchar(user), prefix=_wchar(prefix),
               suffix=_wchar(suffix), sup=bool(attr >> 12 & 1), start=start or 1,
               numbering=NUMBERINGS[min(attr >> 10 & 3, 2)], place=places[min(attr >> 8 & 3, len(places) - 1)],
               beneath=bool(attr >> 13 & 1), lineLength=length,
               lineType=BORDER_TYPES[ltype] if ltype < len(BORDER_TYPES) else "SOLID",
               lineWidth=WIDTHS[lwidth] if lwidth < len(WIDTHS) else WIDTHS[0],
               lineColor="#%02x%02x%02x" % (color & 0xFF, color >> 8 & 0xFF, color >> 16 & 0xFF),
               above=above, below=below, between=between)
    return out


def hwp5_export(secd) -> dict:
    nodes = _shape_nodes(secd) if secd is not None else []
    return {kind: hwp5_shape(nodes[k].rec.data if k < len(nodes) else b"", kind) for k, kind in enumerate(KINDS)}


def _code(ch: str) -> int:
    return ord(ch) if ch else 0


def hwp5_pack(old: bytes, kind: str, shape: dict) -> bytes:
    """``old`` (the 28 bytes of a FOOTNOTE_SHAPE; bytes beyond them stay) with ``shape`` written."""
    places = PLACES[kind]
    attr = struct.unpack_from("<I", old)[0] if len(old) >= 4 else 0
    attr &= ~(0xFF | 3 << 8 | 3 << 10 | 1 << 12 | 1 << 13)
    attr |= NOTE_FORMAT_CODES[shape["format"]] | places.index(shape["place"]) << 8
    attr |= NUMBERINGS.index(shape["numbering"]) << 10 | (1 << 12 if shape["sup"] else 0) | (1 << 13 if shape["beneath"] else 0)
    c = shape["lineColor"]
    color = int(c[5:7], 16) << 16 | int(c[3:5], 16) << 8 | int(c[1:3], 16)
    body = struct.pack("<IHHHHiHHHBBI", attr, _code(shape["userChar"]), _code(shape["prefix"]), _code(shape["suffix"]),
                       shape["start"], shape["lineLength"], shape["above"], shape["below"], shape["between"],
                       BORDER_TYPES.index(shape["lineType"]), WIDTHS.index(shape["lineWidth"]), color)
    return body + old[28:]


def hwp5_apply(secd, sec: dict, base: dict | None) -> bool:
    shapes = sec.get("noteShapes")
    if shapes is None or secd is None:
        return False
    nodes = _shape_nodes(secd)
    changed = False
    for k, kind in enumerate(KINDS):
        if kind not in shapes or shapes[kind] == (base or {}).get(kind):
            continue
        if k >= len(nodes):
            raise EditError("the section has no note shape record")
        shape = check_shape(kind, shapes[kind])
        nodes[k].rec.data = hwp5_pack(nodes[k].rec.data, kind, shape)
        changed = True
    return changed


def hwp5_sync(roots, sec: dict, base: dict | None) -> bool:
    """The notes of the section take the decoration and number shape of changed shapes."""
    shapes = sec.get("noteShapes")
    if shapes is None:
        return False
    todo = {}
    for kind, cid, num in (("footnote", "fn  ", 1), ("endnote", "en  ", 2)):
        if kind in shapes and shapes[kind] != (base or {}).get(kind):
            todo[cid] = (check_shape(kind, shapes[kind]), num)
    if not todo:
        return False
    auto = _cid("atno")
    changed = False

    def visit(nodes, outer) -> None:
        nonlocal changed
        for n in nodes:
            owner = outer
            data = n.rec.data
            if n.rec.tag == R.TAG_CTRL_HEADER and len(data) >= 4:
                cid = data[:4]
                for name, (shape, _num) in todo.items():
                    if cid == _cid(name) and len(data) >= 16:
                        n.rec.data = (data[:8] + struct.pack("<HHI", _code(shape["prefix"]), _code(shape["suffix"]),
                                                             NOTE_FORMAT_CODES[shape["format"]]) + data[16:])
                        changed = True
                        owner = (shape, _num)
                if cid == auto and owner is not None and len(data) >= 16:
                    shape, num = owner
                    attr = struct.unpack_from("<I", data, 4)[0]
                    if (attr & 0xF) == num:
                        attr = (attr & 0xF) | NOTE_FORMAT_CODES[shape["format"]] << 4 | (1 << 12 if shape["sup"] else 0)
                        n.rec.data = (data[:4] + struct.pack("<IHHHH", attr, *struct.unpack_from("<H", data, 8),
                                                             _code(shape["userChar"]), _code(shape["prefix"]),
                                                             _code(shape["suffix"])) + data[16:])
                        changed = True
            visit(n.children, owner)

    visit(roots, None)
    return changed


def hwp5_start(secd, sec: dict) -> bool:
    """The section's first page number (``secd`` bytes 20-21)."""
    if "pageStart" not in sec or secd is None or len(secd.rec.data) < 22:
        return False
    if struct.unpack_from("<H", secd.rec.data, 20)[0] == sec["pageStart"]:
        return False
    d = bytearray(secd.rec.data)
    struct.pack_into("<H", d, 20, sec["pageStart"])
    secd.rec.data = bytes(d)
    return True
