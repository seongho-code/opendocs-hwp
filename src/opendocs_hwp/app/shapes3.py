"""Drawing round 3: arcs, curves, groups, connect lines, shape shadows and text art (글맵시).

Shared by the HWPX and HWP 5.0 adapters. New shapes use the item protocol of objects.py; the ``shape`` field gets
these additional keys (all coordinates in the shape's own system, the box ``orig``)::

    "shadow": {"type", "color", "offsetX", "offsetY", "alpha"}      (every styled shape; absent = no shadow)
    arc:        "arcType": "NORMAL" | "PIE" | "CHORD", "arc": [cx, cy, a1x, a1y, a2x, a2y]
    curve:      "points": [[x, y], ...], "segs": [0 | 1, ...]  (1 = smooth curve, 0 = straight; one per segment)
    connectLine:"connType": one of CONNECT_TYPES, "points": [[x1, y1], [x2, y2]],
                "start" / "end": {"ref": object id, "idx": connection point} | None, "ctrl": [[x, y, type], ...]
    textart:    "textart": {"text", "fontName", "fontStyle", "fontType", "textShape", "lineSpacing", "charSpacing",
                            "align", "pts": [[x, y] * 4]}
    container:  "children": [shape models]; each child's ``m`` maps its own coordinates into the group's box.

[스펙] = public spec, [관찰] = seen in a sample file, [추정] = a guess (no sample of 한글's own output was available;
check in the viewer): the shadow kinds, the connect line and text art records of HWP 5.0 and the HWPX text art
element layout are all [추정].
"""

from __future__ import annotations

import math
import struct

from ..hwp5.shape_ext import (CONNECT_TYPES, TEXTART_ALIAS, SHADOW_TYPES, TEXTART_ALIGNS, TEXTART_SHAPES, TEXTART_STYLES,
                              TEXTART_TYPES, textart_corners)
from ..hwpx.xmlwriter import Element
from .common import EditError

ARC_TYPES = ("NORMAL", "PIE", "CHORD")  # [관찰] byte 0 of the 25-byte ARC record: 0 / 1 / 2 (basic_호-곡선.hwp, writer)
NEW_TYPES = ("arc", "curve", "connectLine", "textart", "container")
#: shape types that carry line, fill and shadow
STYLED = ("rect", "ellipse", "line", "arc", "polygon", "curve", "connectLine", "textart")
#: [추정] the connection points of a shape: 0 top, 1 left, 2 bottom, 3 right (middle of each side)
SIDES = ("TOP", "LEFT", "BOTTOM", "RIGHT")
MAX_POINTS = 1000
MAX_OFFSET = 100000


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _color_ok(v: object) -> bool:
    return isinstance(v, str) and len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in v[1:])


# ---------------------------------------------------------------------------
# Shadow
# ---------------------------------------------------------------------------


def check_shadow(sh: object) -> dict | None:
    """A shape shadow {type, color, offsetX, offsetY, alpha} (None or type NONE = no shadow); raises EditError."""
    if sh is None:
        return None
    if not isinstance(sh, dict) or sh.get("type") not in SHADOW_TYPES or not _color_ok(sh.get("color")):
        raise EditError(f"bad shape shadow: {sh!r}")
    off = [sh.get("offsetX", 0), sh.get("offsetY", 0)]
    alpha = sh.get("alpha", 0)
    if not all(_is_int(v) and abs(v) <= MAX_OFFSET for v in off) or not (_is_int(alpha) and 0 <= alpha <= 100):
        raise EditError(f"bad shape shadow: {sh!r}")
    if sh["type"] == "NONE":
        return None
    return {"type": sh["type"], "color": sh["color"].upper(), "offsetX": off[0], "offsetY": off[1], "alpha": alpha}


def shadow_element(sh: dict | None) -> Element:
    sh = sh or {"type": "NONE", "color": "#B2B2B2", "offsetX": 0, "offsetY": 0, "alpha": 0}
    return Element("hp:shadow", {"type": sh["type"], "color": sh["color"], "offsetX": sh["offsetX"],
                                 "offsetY": sh["offsetY"], "alpha": sh["alpha"]})


# ---------------------------------------------------------------------------
# Checks of new shapes
# ---------------------------------------------------------------------------


def _points(v: object, n_min: int, n_max: int, what: str, bound: tuple[int, int] | None = None) -> list[list[int]]:
    if not (isinstance(v, list) and n_min <= len(v) <= n_max and all(
            isinstance(p, list) and len(p) == 2 and _is_int(p[0]) and _is_int(p[1]) for p in v)):
        raise EditError(f"bad {what}")
    if bound is not None and not all(0 <= p[0] <= bound[0] and 0 <= p[1] <= bound[1] for p in v):
        raise EditError(f"the {what} must lie inside the shape box")
    return [list(p) for p in v]


def check_extra(typ: str, sh: dict, width: int, height: int, spec: dict, it: dict) -> None:
    """Validate the type-specific fields of a new arc, curve, connect line, text art or group into ``spec``."""
    spec["shadow"] = check_shadow(sh.get("shadow")) if typ in STYLED else None
    if typ == "arc":
        arc = sh.get("arc", [0, 0, 0, height, width, 0])
        if not (isinstance(arc, list) and len(arc) == 6 and all(_is_int(v) and -MAX_OFFSET * 100 <= v <= MAX_OFFSET * 100
                                                                 for v in arc)):
            raise EditError("bad arc geometry")
        if sh.get("arcType", "NORMAL") not in ARC_TYPES:
            raise EditError(f"bad arc type: {sh.get('arcType')!r}")
        if (arc[2], arc[3]) == (arc[0], arc[1]) or (arc[4], arc[5]) == (arc[0], arc[1]):
            raise EditError("the arc axes need a length")
        spec["arc"], spec["arcType"] = list(arc), sh.get("arcType", "NORMAL")
    elif typ == "curve":
        pts = _points(sh.get("points"), 2, MAX_POINTS, "curve points", (width, height))
        segs = sh.get("segs", [1] * (len(pts) - 1))
        if not (isinstance(segs, list) and len(segs) == len(pts) - 1 and all(s in (0, 1) and _is_int(s) for s in segs)):
            raise EditError("a curve needs one segment type (0 or 1) between each two points")
        spec["points"], spec["segs"] = pts, list(segs)
    elif typ == "connectLine":
        pts = _points(sh.get("points", [[0, 0], [width, height]]), 2, 2, "connect line end points", (width, height))
        if sh.get("connType", "STRAIGHT_NOARROW") not in CONNECT_TYPES:
            raise EditError(f"bad connect line type: {sh.get('connType')!r}")
        ends = []
        for k in ("start", "end"):
            e = sh.get(k)
            if e is not None and not (isinstance(e, dict) and _is_int(e.get("ref")) and 0 < e["ref"] <= 0xFFFFFFFF
                                      and _is_int(e.get("idx")) and 0 <= e["idx"] < 16):
                raise EditError(f"bad connect line {k}")
            ends.append(None if e is None else {"ref": e["ref"], "idx": e["idx"]})
        ctrl = sh.get("ctrl", [])
        if not (isinstance(ctrl, list) and len(ctrl) <= 8 and all(
                isinstance(c, list) and len(c) == 3 and all(_is_int(v) for v in c) for c in ctrl)):
            raise EditError("bad connect line control points")
        spec.update({"points": pts, "connType": sh.get("connType", "STRAIGHT_NOARROW"), "start": ends[0],
                     "end": ends[1], "ctrl": [list(c) for c in ctrl]})
    elif typ == "textart":
        spec["textart"] = check_textart(sh.get("textart"))
    elif typ == "container":
        kids = sh.get("children")
        if not (isinstance(kids, list) and 1 <= len(kids) <= 100):
            raise EditError("a group needs 1 to 100 objects")
        spec["children"] = [check_child(k) for k in kids]
        if it.get("lists"):
            raise EditError("a group holds no text")


def check_textart(ta: object) -> dict:
    if not isinstance(ta, dict):
        raise EditError("a text art needs its settings")
    text = ta.get("text")
    if not (isinstance(text, str) and 1 <= len(text) <= 200 and "\x00" not in text):
        raise EditError("the text art text must be 1 to 200 characters")
    font = ta.get("fontName", "함초롬돋움")
    if not (isinstance(font, str) and 1 <= len(font) <= 60):
        raise EditError("bad text art font")
    style = ta.get("fontStyle", "REGULAR")
    # besides ours, the font's own style name of a file ("진하게") stays
    if not (style in TEXTART_STYLES or isinstance(style, str) and len(style) <= 60 and any("가" <= c <= "힣" for c in style)):
        raise EditError("bad text art fontStyle")
    out = {"text": text, "fontName": font, "fontStyle": style}
    for key, allowed, default in (("fontType", TEXTART_TYPES, "TTF"),
                                  ("textShape", TEXTART_SHAPES, "PLAIN"), ("align", TEXTART_ALIGNS, "CENTER")):
        out[key] = ta.get(key, default)
        if out[key] not in allowed:
            raise EditError(f"bad text art {key}: {out[key]!r}")
    for key, default in (("lineSpacing", 120), ("charSpacing", 100)):
        v = ta.get(key, default)
        if not (_is_int(v) and 0 <= v <= 1000):
            raise EditError(f"bad text art {key}")
        out[key] = v
    pts = ta.get("pts")
    out["pts"] = _points(pts, 4, 4, "text art corners") if pts is not None else None
    return out


def check_child(k: object) -> dict:
    """A child of a new group: a shape model whose ``m`` maps into the group's box; only drawing shapes."""
    if not isinstance(k, dict) or k.get("type") not in ("rect", "ellipse", "line", "polygon", "arc", "curve",
                                                         "connectLine", "textart", "container"):
        raise EditError("only drawing shapes without text can be grouped")
    if k.get("text") or k.get("src"):
        raise EditError("only drawing shapes without text can be grouped")
    orig = k.get("orig")
    m = k.get("m", [1, 0, 0, 0, 1, 0])
    if not (isinstance(orig, list) and len(orig) == 2 and all(_is_int(v) and 0 <= v <= 0xFFFFFF for v in orig)):
        raise EditError("a grouped shape needs its own size")
    if not (isinstance(m, list) and len(m) == 6 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                         and abs(v) < 1e9 for v in m)):
        raise EditError("bad matrix of a grouped shape")
    ow, oh = orig
    spec: dict = {"type": k["type"], "orig": list(orig), "m": [float(v) for v in m], "width": ow, "height": oh}
    from .objects import check_style  # late: objects imports this module too
    style = check_style(k) if k["type"] != "container" else {"line": None, "fill": None}
    spec.update(line=style["line"], fill=style["fill"])
    spec["radius"] = 0
    spec["points"] = None
    spec["text"] = None
    spec["id"] = k.get("oid") if _is_int(k.get("oid")) and 0 < k["oid"] <= 0x7FFFFFFF else None
    typ = k["type"]
    if typ == "rect":
        box = k.get("box", [0, 0, ow, oh])
        if not (isinstance(box, list) and len(box) == 4 and all(_is_int(v) for v in box)):
            raise EditError("bad rectangle")
        spec["box"] = box
        spec["radius"] = k.get("radius", 0) if _is_int(k.get("radius", 0)) and 0 <= k.get("radius", 0) <= 50 else 0
    elif typ == "ellipse":
        e = k.get("ellipse", [ow / 2, oh / 2, ow / 2, oh / 2])
        if not (isinstance(e, list) and len(e) == 4 and all(isinstance(v, (int, float)) for v in e)):
            raise EditError("bad ellipse")
        spec["ellipse"] = [round(v) for v in e]
    elif typ == "line":
        spec["points"] = _points(k.get("points", [[0, 0], [ow, oh]]), 2, 2, "line end points")
    elif typ == "polygon":
        spec["points"] = _points(k.get("points"), 3, MAX_POINTS, "polygon points")
    else:
        sub: dict = {}
        if typ == "container":
            kids = k.get("children")
            if not (isinstance(kids, list) and kids):
                raise EditError("an empty group")
            sub["children"] = [check_child(c) for c in kids]
        else:
            check_extra(typ, k, ow, oh, sub, {})
        spec.update(sub)
    spec.setdefault("shadow", check_shadow(k.get("shadow")) if typ in STYLED else None)
    return spec


# ---------------------------------------------------------------------------
# HWPX elements
# ---------------------------------------------------------------------------


def hwpx_geometry(el: Element, spec: dict) -> None:
    """Append the type-specific children of a new arc, curve, connect line or text art (after the shadow)."""
    typ = spec["type"]
    if typ == "arc":
        cx, cy, a1x, a1y, a2x, a2y = spec["arc"]
        el.attrs["type"] = spec["arcType"]
        for tag, (x, y) in (("center", (cx, cy)), ("ax1", (a1x, a1y)), ("ax2", (a2x, a2y))):
            el.sub(f"hc:{tag}", {"x": x, "y": y})
    elif typ == "curve":
        pts = spec["points"]
        for k, kind in enumerate(spec["segs"]):
            el.sub("hp:seg", {"type": "CURVE" if kind else "LINE", "x1": pts[k][0], "y1": pts[k][1],
                              "x2": pts[k + 1][0], "y2": pts[k + 1][1]})
    elif typ == "connectLine":
        (x1, y1), (x2, y2) = spec["points"]
        for tag, (x, y), ref in (("startPt", (x1, y1), spec["start"]), ("endPt", (x2, y2), spec["end"])):
            attrs = {"x": x, "y": y, "subjectIDRef": ref["ref"] if ref else 0, "subjectIdx": ref["idx"] if ref else 0}
            el.sub(f"hp:{tag}", attrs)
        if spec["ctrl"]:
            cp = el.sub("hp:controlPoints")
            for x, y, t in spec["ctrl"]:
                cp.sub("hp:point", {"x": x, "y": y, "type": t})
    elif typ == "textart":
        ta = spec["textart"]
        w, h = spec["orig"]
        for k, (x, y) in enumerate(ta["pts"] or textart_corners(ta["textShape"], w, h)):
            el.sub(f"hc:pt{k}", {"x": x, "y": y})
        el.sub("hp:textartPr", {"fontName": ta["fontName"], "fontStyle": ta["fontStyle"], "fontType": "HFT" if ta["fontType"] == "HTF" else ta["fontType"],
                                # OWPML knows only the 55 names of 한글; our own presets (PLAIN ...) are drawn sheared
                                "textShape": TEXTART_ALIAS.get(ta["textShape"], ta["textShape"]), "lineSpacing": ta["lineSpacing"],
                                "charSpacing": ta["charSpacing"], "align": ta["align"]})


def curve_segs(points: list, kinds: list[int]) -> list[int]:
    return [1 if k else 0 for k in kinds[:max(len(points) - 1, 0)]]


# ---------------------------------------------------------------------------
# Connection points (used by the editor too, mirrored in draw3.js)
# ---------------------------------------------------------------------------


def side_point(w: float, h: float, idx: int) -> tuple[float, float]:
    """The ``idx``-th connection point of a w x h box: 0 top, 1 left, 2 bottom, 3 right (middle of the side)."""
    return [(w / 2, 0.0), (0.0, h / 2), (w / 2, float(h)), (float(w), h / 2)][idx % 4]


def arc_angles(arc: list[float]) -> tuple[float, float]:
    """Angles (degrees, y down) of the two axis points of an arc seen from its centre in the normalised ellipse."""
    cx, cy, ax, ay, bx, by = arc
    return math.degrees(math.atan2(ay - cy, ax - cx)), math.degrees(math.atan2(by - cy, bx - cx))
