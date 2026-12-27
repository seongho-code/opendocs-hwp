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
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwp5.shape_ext import (CONNECT_TYPES, TEXTART_ALIAS, SHADOW_TYPES, TEXTART_ALIGNS, TEXTART_SHAPES, TEXTART_STYLES,
                              TEXTART_TYPES, connect_record, parse_connect, textart_corners, textart_record)
from ..hwpx import namespaces as ns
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
        taken = [c for c in spec["children"] if "from" in c]
        if it.get("lists") and not taken and any(not lst.get("caption") for lst in it["lists"]):
            raise EditError("a group holds no text of its own")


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
    """A child of a new group: a shape model whose ``m`` maps into the group's box (only drawing shapes), or an
    existing or new object taken as it is (``from``, see grouping.py)."""
    if isinstance(k, dict) and "from" in k:
        from .grouping import check_from_child  # late: grouping imports objects, which imports this module
        return check_from_child(k)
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


# ---------------------------------------------------------------------------
# Changing a known arc, text art or connect line
# ---------------------------------------------------------------------------

#: the fields of ``shape`` that may change, per type
EDITABLE = {"arc": ("arcType",), "textart": ("textart",), "connectLine": ("connType", "points", "start", "end", "ctrl")}


def geometry_snapshot(sh: dict) -> dict:
    return {k: sh.get(k) for k in EDITABLE[sh["type"]]}


def geometry_change(base: dict, it: dict) -> dict:
    """The checked change of an arc's kind, a text art's settings or a connect line's ends: {"type", ...}. A connect
    line whose end points moved also has "box" (its new size): its own coordinates then are the object's."""
    sh = it["shape"]
    typ = sh["type"]
    if typ == "arc":
        if sh.get("arcType") not in ARC_TYPES:
            raise EditError(f"bad arc type: {sh.get('arcType')!r}")
        return {"type": typ, "arcType": sh["arcType"]}
    if typ == "textart":
        ta = check_textart(sh.get("textart"))
        old = base.get("textart") or {}
        if ta["pts"] is not None and ta["textShape"] != old.get("textShape") and ta["pts"] == old.get("pts"):
            ta["pts"] = None  # the corners follow the new shape
        return {"type": typ, "textart": ta, "orig": list(sh.get("orig") or [0, 0])}
    moved = sh.get("points") != base.get("points")
    w, h = it.get("width"), it.get("height")
    if moved:
        if sh.get("m") != [1, 0, 0, 0, 1, 0] or sh.get("orig") != [w, h]:
            raise EditError("a connect line with new end points is given in its own box")
    else:  # the points stay as they are (they may lie outside the box of a line 한글 made)
        w, h = 10**8, 10**8
    spec: dict = {}
    check_extra(typ, {**sh, "points": sh.get("points") if moved else [[0, 0], [0, 0]]}, w, h, spec, it)
    out = {"type": typ, "connType": spec["connType"], "start": spec["start"], "end": spec["end"], "ctrl": spec["ctrl"]}
    if moved:
        out["points"], out["box"] = spec["points"], (w, h)
    return out


def hwpx_apply_geometry(el: ET.Element, geo: dict) -> None:
    HP, HC = "{%s}" % ns.HP, "{%s}" % ns.HC
    typ = geo["type"]
    if el.tag != HP + typ:
        raise EditError(f"the object is not a {typ}")
    if typ == "arc":
        el.set("type", geo["arcType"])
        return

    def child(tag: str) -> ET.Element:
        e = el.find(tag)
        if e is None:  # before the size and position elements
            at = next((i for i, c in enumerate(el) if c.tag in (HP + "sz", HP + "pos")), len(el))
            e = ET.Element(tag)
            el.insert(at, e)
        return e

    if typ == "textart":
        ta = geo["textart"]
        el.set("text", ta["text"])
        pr = child(HP + "textartPr")
        pr.set("fontName", ta["fontName"])
        pr.set("fontStyle", ta["fontStyle"])
        pr.set("fontType", "HFT" if ta["fontType"] == "HTF" else ta["fontType"])
        pr.set("textShape", TEXTART_ALIAS.get(ta["textShape"], ta["textShape"]))
        for key in ("lineSpacing", "charSpacing", "align"):
            pr.set(key, str(ta[key]))
        for k, (x, y) in enumerate(ta["pts"] or textart_corners(ta["textShape"], *geo["orig"])):
            corner = child(HC + f"pt{k}")
            corner.set("x", str(x))
            corner.set("y", str(y))
        return
    el.set("type", geo["connType"])
    for tag, ref, k in ((HP + "startPt", geo["start"], 0), (HP + "endPt", geo["end"], 1)):
        e = el.find(tag)
        if e is None:
            e = el.find(HC + tag.split("}")[1])
        if e is None:
            e = child(tag)
        if "points" in geo:
            e.set("x", str(geo["points"][k][0]))
            e.set("y", str(geo["points"][k][1]))
        e.set("subjectIDRef", str(ref["ref"] if ref else 0))
        e.set("subjectIdx", str(ref["idx"] if ref else 0))
    old = el.find(HP + "controlPoints")
    if geo["ctrl"]:
        cp = old if old is not None else child(HP + "controlPoints")
        for c in list(cp):
            cp.remove(c)
        for x, y, t in geo["ctrl"]:
            ET.SubElement(cp, HP + "point", {"x": str(x), "y": str(y), "type": str(t)})
    elif old is not None:
        el.remove(old)
    if "box" not in geo:
        return
    # new end points: the line's own box is the object's box, unscaled and unturned [추정]
    w, h = (max(v, 1) for v in geo["box"])
    for tag, attrs in (("orgSz", {"width": w, "height": h}), ("curSz", {"width": w, "height": h}),
                       ("sz", {"width": w, "height": h}), ("offset", {"x": 0, "y": 0}),
                       ("flip", {"horizontal": 0, "vertical": 0}),
                       ("rotationInfo", {"angle": 0, "centerX": w // 2, "centerY": h // 2})):
        e = el.find(HP + tag)
        if e is not None:
            for key, value in attrs.items():
                e.set(key, str(value))
    info = el.find(HP + "renderingInfo")
    if info is not None:
        for c in list(info):
            info.remove(c)
        for name in ("transMatrix", "scaMatrix", "rotMatrix"):
            ET.SubElement(info, HC + name, {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"})


def hwp5_apply_geometry(ctrl, comp, geo: dict) -> None:
    """The same change in the records below a gso control: ``comp`` is its SHAPE_COMPONENT node."""
    from .grouping import Component  # late: grouping imports objects, which imports this module
    typ = geo["type"]
    tag = {"arc": R.TAG_SHAPE_COMPONENT_ARC, "textart": R.TAG_SHAPE_COMPONENT_TEXTART,
           "connectLine": R.TAG_SHAPE_COMPONENT_LINE}[typ]
    node = comp.child(tag)
    if node is None:
        raise EditError(f"the object is not a {typ}")
    d = node.rec.data
    if typ == "arc":
        if len(d) % 4 != 1:  # only the layout with a one byte kind is known [관찰: basic_호-곡선.hwp]
            raise EditError("이 호의 저장 형식은 알 수 없어 종류를 바꿀 수 없습니다.")
        node.rec.data = bytes([ARC_TYPES.index(geo["arcType"])]) + d[1:]
    elif typ == "textart":
        # the shadow and outline after the settings stay as they are
        pos = 32
        for _ in range(3):
            pos += 2 + 2 * struct.unpack_from("<H", d, pos)[0]
        tail = d[pos + 20:]
        new = textart_record(geo["textart"], tuple(geo["orig"]))
        node.rec.data = new[:-20] + tail if len(tail) >= 20 else new
    else:
        old = parse_connect(d)
        if old is None:
            raise EditError("이 연결선의 저장 형식은 알 수 없어 고칠 수 없습니다.")
        node.rec.data = connect_record({**old, **{k: geo[k] for k in ("connType", "start", "end", "ctrl")},
                                        "points": geo.get("points", old["points"])})
        if "box" in geo:
            w, h = geo["box"]
            c = Component(comp.rec.data)
            c.x = c.y = c.angle = 0
            c.ow, c.oh, c.cw, c.ch, c.cx, c.cy = w, h, w, h, w // 2, h // 2
            c.attr &= ~3
            identity = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
            c.trans, c.pairs = list(identity), [(list(identity), list(identity))]
            comp.rec.data = c.data(True)
            ctrl.rec.data = ctrl.rec.data[:16] + struct.pack("<II", w, h) + ctrl.rec.data[24:]
