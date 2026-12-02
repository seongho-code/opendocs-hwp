"""Column definitions (다단) made and changed in the editor.

A column definition is the model item ``{"kind": "cold", "cols": {...}}`` (HWPX ``hp:colPr`` inside ``hp:ctrl``,
HWP 5.0 ``cold`` CTRL_HEADER)::

    cols = {"count": 1-255, "type": NEWSPAPER|BALANCED_NEWSPAPER|PARALLEL, "layout": LEFT|RIGHT|MIRROR,
            "same": bool, "gap": HWPUNIT (same widths), "widths": [..], "gaps": [..],
            "line": None | {"type", "width" (mm), "color"}}

Unequal widths (``same`` false): [관찰] 한글 stores them as *relative* sizes that add up to ``RELATIVE_TOTAL`` (32768)
together with the gaps between the columns, not as HWPUNIT (reader_writer_MultiColumn.hwpx: 6552 + 873 + 12234 + 873
+ 12236 = 32768 on a 42520 wide body; the stored lines are 8502 = 6552 * 42520 / 32768 wide). The editor writes them
the same way (``relative_widths``) and reads any other total as HWPUNIT.
HWP 5.0 keeps (width, gap) pairs for unequal columns [추정: the spec table lists only widths; the pair form is
what the HWPX sample's per-column gaps and ``Hwp5Adapter`` already assume].

A new ``cold`` with ``cols`` (and no ``from``) starts a new column region at its paragraph; a known ``cold``
whose ``cols`` differ from the export is rewritten in place. Both adapters keep ``cols_base`` (control key -> cols as
exported) and, after a change, drop the cached line layout of the section's paragraphs from the control on.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwp5.writer import WIDTHS, _cid, _ctrl_chars, color
from ..hwpx import namespaces as ns
from .common import BORDER_TYPES, EditError, _int_in

HP = "{%s}" % ns.HP

COLUMN_TYPES = ("NEWSPAPER", "BALANCED_NEWSPAPER", "PARALLEL")
COLUMN_LAYOUTS = ("LEFT", "RIGHT", "MIRROR")
RELATIVE_TOTAL = 32768
MAX_COLUMNS = 255
MAX_GAP = 0xFFFF
LINE_WIDTHS = [float(w.split()[0]) for w in WIDTHS]


def _is_color(value: object) -> bool:
    return (isinstance(value, str) and len(value) == 7 and value[0] == "#"
            and all(c in "0123456789abcdefABCDEF" for c in value[1:]))


def check_cols(cols: object) -> dict:
    """The checked column definition (a normalised copy); ``EditError`` for values 한글 cannot have."""
    if not isinstance(cols, dict):
        raise EditError("bad column definition")
    count = cols.get("count")
    if not _int_in(count, 1, MAX_COLUMNS):
        raise EditError(f"bad column count {count!r}")
    if cols.get("type", "NEWSPAPER") not in COLUMN_TYPES:
        raise EditError(f"bad column type {cols.get('type')!r}")
    if cols.get("layout", "LEFT") not in COLUMN_LAYOUTS:
        raise EditError(f"bad column direction {cols.get('layout')!r}")
    same = cols.get("same", True)
    if not isinstance(same, bool):
        raise EditError("column 'same' must be true or false")
    gap = cols.get("gap", 0)
    if not _int_in(gap, 0, MAX_GAP):
        raise EditError(f"bad column gap {gap!r}")
    out = {"count": count, "type": cols.get("type", "NEWSPAPER"), "layout": cols.get("layout", "LEFT"),
           "same": same or count == 1, "gap": gap, "widths": [], "gaps": [], "line": None}
    if not out["same"]:
        widths, gaps = cols.get("widths"), cols.get("gaps")
        if not (isinstance(widths, list) and len(widths) == count and all(_int_in(w, 1, 0xFFFF) for w in widths)):
            raise EditError("unequal columns need one width (1-65535) per column")
        if not (isinstance(gaps, list) and len(gaps) == count and all(_int_in(g, 0, MAX_GAP) for g in gaps)):
            raise EditError("unequal columns need one gap (0-65535) per column")
        out["widths"], out["gaps"] = list(widths), list(gaps)
    line = cols.get("line")
    if line is not None:
        if not (isinstance(line, dict) and line.get("type") in BORDER_TYPES and line.get("type") != "NONE"
                and line.get("width") in LINE_WIDTHS and _is_color(line.get("color"))):
            raise EditError(f"bad column separator line {line!r}")
        out["line"] = {"type": line["type"], "width": line["width"], "color": line["color"].upper()}
    return out


def relative_widths(widths: list[float], gaps: list[float]) -> tuple[list[int], list[int]]:
    """Widths and gaps (any unit, the last gap is ignored) as relative sizes that add up to 32768."""
    n = len(widths)
    gaps = list(gaps[:n - 1]) + [0]
    total = sum(widths) + sum(gaps)
    if total <= 0:
        raise EditError("columns need a width")
    scale = RELATIVE_TOTAL / total
    w = [max(int(round(v * scale)), 1) for v in widths]
    g = [int(round(v * scale)) for v in gaps]
    w[-1] += RELATIVE_TOTAL - sum(w) - sum(g)  # rounding goes to the last column
    return w, g


# -- HWPX -----------------------------------------------------------------------


def hwpx_fill(el: ET.Element, cols: dict) -> None:
    """Set ``cols`` on an ``hp:colPr`` element (attributes and ``colSz`` / ``colLine`` children)."""
    c = check_cols(cols)
    el.set("type", c["type"])
    el.set("layout", c["layout"])
    el.set("colCount", str(c["count"]))
    el.set("sameSz", "1" if c["same"] else "0")
    el.set("sameGap", str(c["gap"] if c["same"] else 0))
    for child in list(el):
        if child.tag in (HP + "colSz", HP + "colLine"):
            el.remove(child)
    for w, g in zip(c["widths"], c["gaps"]):
        ET.SubElement(el, HP + "colSz", {"width": str(w), "gap": str(g)})
    if c["line"]:
        ET.SubElement(el, HP + "colLine", {"type": c["line"]["type"], "width": f"{c['line']['width']:g} mm",
                                             "color": c["line"]["color"]})


def hwpx_build(ad, it: dict) -> ET.Element:
    """``hp:ctrl`` > ``hp:colPr`` of a new column definition with ``cols``."""
    ctrl = ET.Element(HP + "ctrl")
    el = ET.SubElement(ctrl, HP + "colPr", {"id": ""})
    hwpx_fill(el, it["cols"])
    ad.created[str(it["tmp"])] = ad.reg.key(ctrl)
    return ctrl


def hwpx_colpr(obj) -> ET.Element | None:
    if isinstance(obj, ET.Element):
        return obj if obj.tag == HP + "colPr" else obj.find(HP + "colPr")
    return None


# -- HWP 5.0 --------------------------------------------------------------------


def hwp5_data(cols: dict, old: bytes | None = None) -> bytes:
    """CTRL_HEADER data of a column definition; the attribute bits that are not ours come from ``old``."""
    c = check_cols(cols)
    attr = COLUMN_TYPES.index(c["type"]) | (c["count"] << 2) | (COLUMN_LAYOUTS.index(c["layout"]) << 10)
    attr |= (1 if c["same"] else 0) << 12
    high = 0
    if old is not None and len(old) >= 8:
        attr |= struct.unpack_from("<H", old, 4)[0] & 0xE000  # bits 13-15
        rest = old[8:]
        if len(rest) >= 8:
            high = struct.unpack_from("<H", rest, len(rest) - 8)[0]
    data = _cid("cold") + struct.pack("<HH", attr, c["gap"] if c["same"] else 0)
    if not c["same"]:
        data += b"".join(struct.pack("<HH", w, g) for w, g in zip(c["widths"], c["gaps"]))
    line = c["line"]
    data += struct.pack("<HBBI", high, BORDER_TYPES.index(line["type"]) if line else 0,
                        LINE_WIDTHS.index(line["width"]) if line else 0, color(line["color"]) if line else 0)
    return data


def hwp5_build(ad, it: dict, level: int):
    """(8 WCHARs, record node) of a new column definition with ``cols``."""
    from .hwp5_model import Node

    node = Node(R.Record(R.TAG_CTRL_HEADER, level, hwp5_data(it["cols"])))
    raw = _ctrl_chars(2, _cid("cold"))
    key = ad.reg.key(node)
    ad.raw[key] = raw
    ad.created[str(it["tmp"])] = key
    return raw, node


# -- shared ---------------------------------------------------------------------


def changed(base: dict | None, it: dict) -> bool:
    """A known ``cold`` item whose ``cols`` the editor changed (checked when so)."""
    if base is None or "cols" not in it:
        return False
    if it["cols"] == base:
        return False
    check_cols(it["cols"])
    return True


def first_changed(model: dict, base: dict[str, dict]) -> dict[int, int]:
    """For each section index of the model with a new or changed ``cold``: the index of the first paragraph that
    holds one (the paragraphs from there on lay out differently)."""
    out: dict[int, int] = {}
    for si, sec in enumerate(model["sections"]):
        for pi, p in enumerate(sec["paragraphs"]):
            for it in p["items"]:
                if "t" in it or it.get("kind") != "cold" or not isinstance(it.get("cols"), dict):
                    continue
                if ("c" not in it and "from" not in it) or ("c" in it and changed(base.get(it["c"]), it)):
                    out.setdefault(si, pi)
    return out
