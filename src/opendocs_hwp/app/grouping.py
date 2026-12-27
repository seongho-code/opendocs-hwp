"""Grouping and ungrouping objects that keep their content: text boxes and pictures move with everything they hold.

The editor never rebuilds such an object from its model. A new group (or an object taken out of a group) names where
its element comes from, and the element or record tree itself is copied and re-placed; only the text box paragraph lists
come from the model, with the keys of the original paragraphs, so those (and the controls in them) are the same ones.

Protocol (next to objects.py's)::

    group item:    "sources": [item, ...]      the grouped objects (known: "c"; new: "tmp"), without their lists
                   "shape.children"[k]:        {"from": i, "at": [x, y], "lists": [j, ...]}  (x, y in the group's box;
                                               j indexes the group item's lists in the source's text box order)
    ungrouped one: "origin": {"group": group item, "path": [k], "base": the item as the editor made it}

The originals stay untouched in the registry (copies are placed), so undo after a save brings them back as they were.

[관찰: hwpxlib SimpleContainer.hwpx, hwplib basic_묶음.hwp] a child of a group has ``groupLevel`` 1 or more, its
translation in ``offset`` / ``transMatrix``, no ``sz`` / ``pos`` / ``outMargin`` (HWP 5.0: a SHAPE_COMPONENT that
writes its control id once, without a CTRL_HEADER). [추정] how 한글 takes the matrices of an object ungrouped here is
checked in the viewer only.
"""

from __future__ import annotations

import math
import struct
import xml.etree.ElementTree as ET

from ..hwpx import namespaces as ns
from .common import EditError
from .objects import _check_margin, _check_pos_value, check_size, mat_mul, rot_matrix

HP = "{%s}" % ns.HP
HC = "{%s}" % ns.HC
TAGS = ("pic", "rect", "ellipse", "line", "polygon", "curve", "arc", "connectLine", "textart", "container")
#: HWP 5.0 SHAPE_COMPONENT control ids of those kinds (as stored: reversed)
COMP_IDS = tuple(t[::-1] for t in (b"$pic", b"$rec", b"$ell", b"$lin", b"$pol", b"$arc", b"$cur", b"$col", b"$tat", b"$con"))
MAX_DEPTH = 16
IDENTITY = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
_AFTER = ("sz", "pos", "outMargin", "caption", "shapeComment")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _fmt(v: float) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.6f}".rstrip("0").rstrip(".")


# -- what the editor sends --------------------------------------------------------------------------------------------


def check_from_child(k: dict) -> dict:
    """The server-side part of a group child that is taken from a source object."""
    i, at, lists = k.get("from"), k.get("at"), k.get("lists", [])
    if not (_is_int(i) and i >= 0):
        raise EditError("bad source of a grouped object")
    if not (isinstance(at, list) and len(at) == 2 and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e8 for v in at)):
        raise EditError("a grouped object needs its place in the group")
    if not (isinstance(lists, list) and all(_is_int(j) and j >= 0 for j in lists)):
        raise EditError("bad text of a grouped object")
    return {"from": i, "at": [float(at[0]), float(at[1])], "lists": list(lists)}


def child_lists(it: dict, child: dict) -> list[dict]:
    """The group item's lists that hold the text of one grouped source."""
    lists = it.get("lists") or []
    if any(j >= len(lists) or lists[j].get("caption") for j in child["lists"]):
        raise EditError("bad text of a grouped object")
    return [lists[j] for j in child["lists"]]


def check_source(desc: object, depth: int) -> dict:
    if depth > MAX_DEPTH:
        raise EditError("the groups are nested too deeply")
    if not (isinstance(desc, dict) and desc.get("kind") in ("shape", "picture") and (desc.get("c") or desc.get("tmp"))):
        raise EditError("only drawing objects, text boxes and pictures can be grouped")
    return desc


def placeholder_lists(lists: list[dict]) -> list[dict]:
    """One empty paragraph per list: enough to build an object whose real text is applied to its copy afterwards."""
    out = []
    for lst in lists:
        paragraphs = lst.get("paragraphs") or []
        if not paragraphs:
            raise EditError("a paragraph list needs at least one paragraph")
        p = paragraphs[0]
        out.append({"vAlign": lst.get("vAlign", "TOP"), "textDir": lst.get("textDir", ""), "paragraphs": [
            {"ps": p.get("ps", 0), "st": p.get("st", 0), "ecs": p.get("ecs", 0), "pageBreak": False,
             "columnBreak": False, "items": []}]})
    return out


def origin_of(it: dict) -> tuple[dict, list[int], dict]:
    """(group descriptor, child path, base item) of an object taken out of a group."""
    o = it.get("origin")
    if not (isinstance(o, dict) and isinstance(o.get("path"), list) and 1 <= len(o["path"]) <= MAX_DEPTH
            and all(_is_int(k) and k >= 0 for k in o["path"]) and isinstance(o.get("base"), dict)):
        raise EditError("bad origin of an ungrouped object")
    group = check_source(o.get("group"), 1)
    base = o["base"]
    check_size(base, min_value=0)
    pos = base.get("pos")
    if not isinstance(pos, dict) or base.get("inline"):
        raise EditError("an ungrouped object needs its position")
    for k, v in pos.items():
        _check_pos_value(k, v)
    _check_margin(base.get("outMargin", [0, 0, 0, 0]))
    return group, o["path"], base


# -- geometry ---------------------------------------------------------------------------------------------------------


def apply(m: list[float], x: float, y: float) -> tuple[float, float]:
    return m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]


def place(m: list[float], orig: tuple[int, int]) -> dict:
    """How an object with the composite matrix ``m`` (own coordinates -> page-like space) stands on its own:
    {"at": top left, "box": bounding box size, "cur", "angle", "flipH", "flipV", "trans", "sca", "rot"} where
    trans · sca · rot maps the own coordinates into the box."""
    ow, oh = orig
    corners = [apply(m, x, y) for x, y in ((0, 0), (ow, 0), (ow, oh), (0, oh))]
    bx, by = min(p[0] for p in corners), min(p[1] for p in corners)
    a, b, c, d, e, f = m
    sx, sy = math.hypot(a, d), math.hypot(b, e)
    if sx > 1e-9 and sy > 1e-9 and abs(a * b + d * e) <= 1e-4 * sx * sy:  # turned, scaled and flipped, not sheared
        flip = a * e - b * d < 0
        angle = round(math.degrees(math.atan2(-d, -a) if flip else math.atan2(d, a))) % 360
        flip_h, flip_v = flip, False
        if angle == 180 and not flip:
            angle, flip_h, flip_v = 0, True, True
        elif angle == 180 and flip:
            angle, flip_h, flip_v = 0, False, True
        cw, ch = round(ow * sx), round(oh * sy)
        sca = [cw / ow if ow else 1.0, 0.0, 0.0, 0.0, ch / oh if oh else 1.0, 0.0]
        trans, rot, box = list(IDENTITY), list(IDENTITY), (cw, ch)
        if angle or flip_h or flip_v:
            rot, box = rot_matrix((cw, ch), {"angle": angle, "flipH": flip_h, "flipV": flip_v}, sca, trans)
    else:
        angle, flip_h, flip_v = 0, False, False
        box = (round(max(p[0] for p in corners) - bx), round(max(p[1] for p in corners) - by))
        cw, ch = round(ow * sx), round(oh * sy)
        trans, sca, rot = [1.0, 0.0, c - bx, 0.0, 1.0, f - by], [a, b, 0.0, d, e, 0.0], list(IDENTITY)
    return {"at": (bx, by), "box": box, "cur": (cw, ch), "angle": angle, "flipH": flip_h, "flipV": flip_v,
            "trans": trans, "sca": sca, "rot": rot}


# -- HWPX -------------------------------------------------------------------------------------------------------------


def kids(el: ET.Element) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) in TAGS] if _local(el.tag) == "container" else []


def descendants(el: ET.Element) -> list[ET.Element]:
    """Every object inside a group, in document order."""
    return [d for c in kids(el) for d in (c, *descendants(c))]


def matrix_of(el: ET.Element) -> list[float]:
    info = el.find(HP + "renderingInfo")
    m = list(IDENTITY)
    for mat in info if info is not None else ():
        m = mat_mul(m, [float(mat.get(f"e{k}", 1 if k in (1, 5) else 0)) for k in range(1, 7)])
    return m


def text_lists(el: ET.Element) -> list[ET.Element]:
    """The ``subList`` of every text box in an object, in the order of the model's lists."""
    out = [s for c in kids(el) for s in text_lists(c)]
    sub = el.find(f"{HP}drawText/{HP}subList")
    return out + ([sub] if sub is not None else [])


def _matrix_el(tag: str, m: list[float]) -> ET.Element:
    return ET.Element(HC + tag, {f"e{k + 1}": _fmt(v) for k, v in enumerate(m)})


def _level(el: ET.Element, delta: int) -> None:
    el.set("groupLevel", str(max(0, int(el.get("groupLevel", "0")) + delta)))
    for c in kids(el):
        _level(c, delta)


def _strip(el: ET.Element) -> None:
    for c in list(el):
        if _local(c.tag) in _AFTER:
            el.remove(c)
    el.tail = None


def to_child(el: ET.Element, at: list[float], level: int = 1) -> None:
    """Turn (a copy of) a top object, or of a deeper one, into a child of a group at ``at`` in the group's box."""
    _strip(el)
    info = el.find(HP + "renderingInfo")
    if info is None or not len(info):
        raise EditError("this object cannot be grouped (no rendering information)")
    trans = info[0]
    x = float(trans.get("e3", 0)) + at[0]
    y = float(trans.get("e6", 0)) + at[1]
    trans.set("e3", _fmt(x))
    trans.set("e6", _fmt(y))
    offset = el.find(HP + "offset")
    if offset is not None:
        offset.set("x", str(round(x)))
        offset.set("y", str(round(y)))
    _level(el, level - int(el.get("groupLevel", "0")))
    el.set("numberingType", "NONE")
    if el.get("id") in (None, "", "0"):
        el.set("id", el.get("instid", "0"))


def to_top(el: ET.Element, m: list[float], base: dict, ctx) -> dict:
    """Turn (a copy of) a group child into a top object whose composite matrix is ``m``; ``base`` is the editor's item.
    Returns the placement (see ``place``)."""
    org = el.find(HP + "orgSz")
    cur = el.find(HP + "curSz")
    ow, oh = (int(org.get("width", 0)), int(org.get("height", 0))) if org is not None else (0, 0)
    if not (ow or oh) and cur is not None:
        ow, oh = int(cur.get("width", 0)), int(cur.get("height", 0))
    p = place(m, (ow, oh))
    _strip(el)
    _level(el, -int(el.get("groupLevel", "0")))
    pos = base.get("pos") or {}
    el.set("numberingType", "PICTURE")
    el.set("textWrap", pos.get("textWrap", "IN_FRONT_OF_TEXT"))
    el.set("textFlow", pos.get("textFlow", "BOTH_SIDES"))
    z = base.get("zOrder")
    el.set("zOrder", str(z if _is_int(z) and 0 <= z <= 0x7FFFFFFF else ctx.new_z()))
    if el.get("id") in (None, "", "0"):
        el.set("id", el.get("instid") if el.get("instid") not in (None, "", "0") else str(ctx.new_id()))

    def sub(tag: str, attrs: dict) -> ET.Element:
        e = el.find(HP + tag)
        if e is None:
            e = ET.SubElement(el, HP + tag)
        for k, v in attrs.items():
            e.set(k, str(v))
        return e

    info = el.find(HP + "renderingInfo")
    if info is None:
        raise EditError("this object cannot be taken out of the group (no rendering information)")
    for c in list(info):
        info.remove(c)
    info.extend([_matrix_el("transMatrix", p["trans"]), _matrix_el("scaMatrix", p["sca"]), _matrix_el("rotMatrix", p["rot"])])
    cw, ch = p["cur"]
    if _local(el.tag) in ("line", "connectLine"):  # [관찰] 한글 does not draw a line with a size of 0
        cw, ch = max(cw, 1), max(ch, 1)
    sub("offset", {"x": 0, "y": 0})
    sub("curSz", {"width": cw, "height": ch})
    sub("flip", {"horizontal": int(p["flipH"]), "vertical": int(p["flipV"])})
    sub("rotationInfo", {"angle": p["angle"], "centerX": cw // 2, "centerY": ch // 2})
    draw = el.find(HP + "drawText")
    if draw is not None and draw.get("lastWidth") is not None:
        draw.set("lastWidth", str(cw))
    bw, bh = p["box"]
    if _local(el.tag) in ("line", "connectLine"):
        bw, bh = max(bw, 1), max(bh, 1)
    ET.SubElement(el, HP + "sz", {"width": str(bw), "widthRelTo": "ABSOLUTE", "height": str(bh),
                                  "heightRelTo": "ABSOLUTE", "protect": "0"})
    ET.SubElement(el, HP + "pos", {
        "treatAsChar": "0", "affectLSpacing": "0", "flowWithText": "1" if pos.get("flowWithText") else "0",
        "allowOverlap": "1" if pos.get("allowOverlap") else "0", "holdAnchorAndSO": "0",
        "vertRelTo": pos.get("vertRelTo", "PARA"), "horzRelTo": pos.get("horzRelTo", "COLUMN"),
        "vertAlign": pos.get("vertAlign", "TOP"), "horzAlign": pos.get("horzAlign", "LEFT"),
        "vertOffset": str(int(pos.get("vertOffset", 0))), "horzOffset": str(int(pos.get("horzOffset", 0)))})
    ET.SubElement(el, HP + "outMargin", dict(zip(("left", "right", "top", "bottom"),
                                                 map(str, base.get("outMargin", [0, 0, 0, 0])))))
    return p


def walk(root, matrix, children, path: list[int]):
    """(the node at ``path`` below ``root``, its composite matrix)."""
    node, m = root, matrix(root)
    for k in path:
        below = children(node)
        if k >= len(below):
            raise EditError("that object is not in the group")
        node = below[k]
        m = mat_mul(m, matrix(node))
    return node, m


# -- HWP 5.0 ----------------------------------------------------------------------------------------------------------


class Component:
    """The data of a SHAPE_COMPONENT record taken apart."""

    def __init__(self, data: bytes) -> None:
        top = data[:4] == data[4:8]
        self.cid = data[:4]
        at = 8 if top else 4
        (self.x, self.y, self.level, self.version, self.ow, self.oh, self.cw, self.ch, self.attr,
         self.angle, self.cx, self.cy, count) = struct.unpack_from("<iiHHIIIIIhiiH", data, at)
        at += 44
        self.trans = list(struct.unpack_from("<6d", data, at))
        at += 48
        self.pairs = []
        for _ in range(count):
            self.pairs.append((list(struct.unpack_from("<6d", data, at)), list(struct.unpack_from("<6d", data, at + 48))))
            at += 96
        self.tail = data[at:]

    def matrix(self) -> list[float]:
        m = self.trans
        for sca, rot in self.pairs:
            m = mat_mul(mat_mul(m, sca), rot)
        return m

    def data(self, top: bool) -> bytes:
        out = self.cid * (2 if top else 1) + struct.pack(
            "<iiHHIIIIIhiiH", self.x, self.y, self.level, self.version, self.ow, self.oh, self.cw, self.ch, self.attr,
            self.angle, self.cx, self.cy, len(self.pairs)) + struct.pack("<6d", *self.trans)
        return out + b"".join(struct.pack("<12d", *sca, *rot) for sca, rot in self.pairs) + self.tail


def comp_kids(comp, tag: int) -> list:
    return [c for c in comp.children if c.rec.tag == tag] if comp.rec.data[:4] == b"noc$" else []


def set_level(comp, tag: int, delta: int) -> None:
    """Shift the group level of a component and of every component nested in it."""
    c = Component(comp.rec.data)
    top = comp.rec.data[:4] == comp.rec.data[4:8]
    c.level = max(0, c.level + delta)
    comp.rec.data = c.data(top)
    for k in comp_kids(comp, tag):
        set_level(k, tag, delta)


def comp_to_child(comp, tag: int, at: list[float], level: int = 1) -> None:
    c = Component(comp.rec.data)
    c.trans[2] += at[0]
    c.trans[5] += at[1]
    c.x, c.y = round(c.trans[2]), round(c.trans[5])
    delta = level - c.level
    comp.rec.data = c.data(False)
    set_level(comp, tag, delta)


def comp_to_top(comp, tag: int, m: list[float]) -> dict:
    """Turn (a copy of) a group child's component into a top one with the composite matrix ``m``; the placement."""
    c = Component(comp.rec.data)
    ow, oh = (c.ow, c.oh) if c.ow or c.oh else (c.cw, c.ch)
    p = place(m, (ow, oh))
    delta = -c.level
    c.trans, c.pairs = p["trans"], [(p["sca"], p["rot"])]
    c.x = c.y = 0
    c.cw, c.ch = p["cur"]
    c.attr = (c.attr & ~3) | int(p["flipH"]) | int(p["flipV"]) << 1
    c.angle, c.cx, c.cy = p["angle"], c.cw // 2, c.ch // 2
    comp.rec.data = c.data(True)
    set_level(comp, tag, delta)
    return p

