"""Drawing objects (선, 사각형, 타원, 글상자) and object placement in the editor,
shared by the HWPX and HWP 5.0 adapters.

New shapes follow the new-control protocol (common.py)::

    {"tmp", "cs", "kind": "shape", "inline", "width", "height" (HWPUNIT), "zOrder": 0, "outMargin": [l, r, t, b],
     "pos": {vertRelTo, vertAlign, horzRelTo, horzAlign, vertOffset, horzOffset, flowWithText, textWrap, textFlow},
     "shape": {"type": "rect" | "ellipse" | "line", "orig": [w, h], "m": [1, 0, 0, 0, 1, 0],
               "line": {"color": "#000000", "width": 33, "style": "SOLID"} | None,
               "fill": {"color": "#FFFFFF"} | None,
               "radius": 0..50 (rect), "points": [[x1, y1], [x2, y2]] (line, inside the box),
               "text": {"list": 0, "margin": [l, r, t, b]} (rect: a 글상자)},
     "lists": [{"tmp", "vAlign", "paragraphs": [...]}]   (only with "text")}

The placement fields (``inline``, ``pos``, ``outMargin``) and the size of a known
picture or shape may change; so may ``shape.line`` and ``shape.fill`` of a known
rect/ellipse/line. Only what differs from the exported value (``snapshot``) is
written back, so an unchanged object stays byte-identical.
"""

from __future__ import annotations

import copy
import math
import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwpx import namespaces as ns
from ..hwpx.section import WriteContext
from ..hwpx.xmlwriter import Element
from ..hwp5 import shape_ext as SX
from ..hwp5.writer import text_direction
from . import picfx as PFX
from . import shapes3 as S3
from .. import dropcap as DC
from . import textwm as TW
from .common import BORDER_TYPES, EditError, text_dir
from . import lineends as LE

HP = "{%s}" % ns.HP
HC = "{%s}" % ns.HC

DRAW_TYPES = ("rect", "ellipse", "line", "polygon", "arc", "curve", "connectLine", "textart", "container")
#: drawing objects the editor knows (they carry an object id that connect lines refer to)
DRAWN = ("rect", "ellipse", "line", "polygon", "arc", "curve", "connectLine", "textart", "container")
#: types whose line and fill the editor may change on a known shape
STYLE_TYPES = ("rect", "ellipse", "line", "arc", "polygon", "curve", "connectLine", "textart")
WRAPS = ("SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT")
FLOWS = ("BOTH_SIDES", "LEFT_ONLY", "RIGHT_ONLY", "LARGEST_ONLY")
V_REL = ("PAPER", "PAGE", "PARA")
H_REL = ("PAPER", "PAGE", "COLUMN", "PARA")
ALIGNS = ("TOP", "CENTER", "BOTTOM", "INSIDE", "OUTSIDE")  # vertical (LEFT/RIGHT map to TOP/BOTTOM in the file bits)
H_ALIGNS = ("LEFT", "CENTER", "RIGHT", "INSIDE", "OUTSIDE")
LINE_STYLES = ("NONE", "SOLID", "DASH", "DOT", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE")
POS_KEYS = ("vertRelTo", "vertAlign", "horzRelTo", "horzAlign", "vertOffset", "horzOffset", "flowWithText",
            "textWrap", "textFlow", "allowOverlap")
CAPTION_SIDES = ("LEFT", "RIGHT", "TOP", "BOTTOM")
MAX_SIZE = 0xFFFFFF
MAX_OFFSET = 1 << 28
MAX_LINE_WIDTH = 20000
DEFAULT_MARGIN = [283, 283, 283, 283]
DESCRIPTIONS = {"rect": "사각형입니다.", "ellipse": "타원입니다.", "line": "선입니다.", "textbox": "글상자입니다.",
                "polygon": "다각형입니다.", "arc": "호입니다.", "curve": "곡선입니다.", "connectLine": "연결선입니다.",
                "textart": "글맵시입니다.", "container": "묶음 개체입니다."}
#: the shadow block 한글 stores after the fill of every drawing object (no shadow), copied as observed
SHADOW = bytes.fromhex("00000000b2b2b200") + bytes(14)
#: line attribute word 한글 writes for ordinary lines: solid, flat ends, medium arrow sizes [관찰]
LINE_ATTR = 0xD1000041


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _color_ok(v: object) -> bool:
    return isinstance(v, str) and len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in v[1:])


# ---------------------------------------------------------------------------
# Checks and snapshots
# ---------------------------------------------------------------------------


def _check_pos_value(key: str, v: object) -> None:
    ok = {
        "vertRelTo": lambda: v in V_REL, "horzRelTo": lambda: v in H_REL,
        "vertAlign": lambda: v in ALIGNS, "horzAlign": lambda: v in H_ALIGNS,
        "vertOffset": lambda: _is_int(v) and abs(v) <= MAX_OFFSET,
        "horzOffset": lambda: _is_int(v) and abs(v) <= MAX_OFFSET,
        "flowWithText": lambda: isinstance(v, bool), "allowOverlap": lambda: isinstance(v, bool),
        "textWrap": lambda: v in WRAPS, "textFlow": lambda: v in FLOWS,
    }[key]()
    if not ok:
        raise EditError(f"bad object position field {key}: {v!r}")


def _check_margin(v: object, what: str = "outer margin") -> list[int]:
    if not (isinstance(v, (list, tuple)) and len(v) == 4 and all(_is_int(x) and 0 <= x <= 0x7FFF for x in v)):
        raise EditError(f"bad {what}: {v!r}")
    return list(v)


def check_size(it: dict, *, min_value: int = 1) -> tuple[int, int]:
    w, h = it.get("width"), it.get("height")
    if not (_is_int(w) and _is_int(h) and min_value <= w <= MAX_SIZE and min_value <= h <= MAX_SIZE):
        raise EditError("bad object size")
    return w, h


# 글상자 연결. The editor keeps a chain as {"id", "next"} on each box (next = the id of the box the text goes on in,
# 0 = none) and all the text in the first box; `link_attrs` is the one place that says how that is written.
# [관찰: 한글 뷰어] linkListIDRef is the box's own number (not 0), linkListNextIDRef the next box's; any numbers that
# pair up flow, and text stored in a later box is not shown (docs/editor-notes.md).
def link_attrs(link: tuple[int, int]) -> dict[str, str]:
    """The attributes of a text box's hp:subList for the link (id, next); (0, 0) is a box without one."""
    own, nxt = link
    return {"id": str(own) if own else "", "linkListIDRef": str(own), "linkListNextIDRef": str(nxt)}


# [관찰: 한글 뷰어] In HWP 5.0 the same two numbers are u32 values in a text box's LIST_HEADER, right after the text width.
HWP5_LINK_AT = 20


def hwp5_apply_link(data: bytes, link: tuple[int, int]) -> bytes:
    """LIST_HEADER data of a text box with the link (own, next) written in; every other byte stays. A header that ends
    earlier is first filled with zeros to the 33 bytes of a new text box."""
    if len(data) < HWP5_LINK_AT + 8:
        data = data.ljust(33, b"\x00")
    return data[:HWP5_LINK_AT] + struct.pack("<II", *link) + data[HWP5_LINK_AT + 8:]


def check_link(text: object) -> tuple[int, int]:
    """(id, next) of the "link" of a text box item's ``shape.text``; (0, 0) when it has none."""
    link = text.get("link") if isinstance(text, dict) else None
    if link is None:
        return 0, 0
    values = (link.get("id"), link.get("next")) if isinstance(link, dict) else (None, None)
    if not all(_is_int(v) and 0 <= v <= 0x7FFFFFFF for v in values):
        raise EditError("bad text box link")
    return values


def snapshot(it: dict) -> dict:
    """What may change on a known object, as exported (compared with the editor's copy when saving)."""
    pos = it.get("pos") or {}
    snap = {"inline": bool(it.get("inline")), "size": (it.get("width"), it.get("height")),
            "outMargin": list(it.get("outMargin") or [0, 0, 0, 0]),
            "pos": {k: pos[k] for k in POS_KEYS if k in pos}}
    sh = it.get("shape") if it.get("kind") == "shape" else None
    if isinstance(sh, dict) and sh.get("type") in STYLE_TYPES:
        snap["style"] = (sh.get("line"), sh.get("fill"))
        snap["shadow"] = sh.get("shadow")
    if isinstance(sh, dict) and sh.get("type") in S3.EDITABLE:
        snap["geo"] = S3.geometry_snapshot(sh)
    snap["rot"] = (it.get("angle") or 0, bool(it.get("flipH")), bool(it.get("flipV")))
    snap["z"] = it.get("zOrder") or 0
    if isinstance(sh, dict) and isinstance(sh.get("text"), dict):
        link = sh["text"].get("link")
        snap["link"] = (link.get("id"), link.get("next")) if isinstance(link, dict) else (0, 0)
    if it.get("kind") == "shape":  # 글자 방향 of the text boxes, in the order of their lists
        snap["textDir"] = tuple(lst.get("textDir") or "" for lst in it.get("lists") or () if not lst.get("caption"))
    if it.get("kind") == "picture":
        crop = it.get("crop")
        snap["crop"] = tuple(crop) if crop else None
        snap["pic"] = PFX.snapshot(it)
    return snap


def caption_sig(it: dict) -> tuple | None:
    """(side, width, gap) of the caption of an object or table item, or None."""
    cap = it.get("caption")
    if not isinstance(cap, dict):
        return None
    return (cap.get("side"), cap.get("width"), cap.get("gap"))


def new_base(it: dict) -> dict:
    """The baseline of a picture just built inline with the default placement: every placement field the editor
    sent counts as changed, so a floating new picture gets its wrap and offsets written."""
    snap = snapshot(it)
    snap["inline"] = True
    snap["outMargin"] = [0, 0, 0, 0]
    snap["pos"] = {k: None for k in snap["pos"]}
    snap["pic"] = copy.deepcopy(PFX.DEFAULT)
    return snap


def new_z(it: dict) -> int | None:
    """The z-order of a new object when the editor set it explicitly (zSet), else None (the writer's own)."""
    if not it.get("zSet"):
        return None
    z = it.get("zOrder")
    if not (_is_int(z) and 0 <= z <= 0x7FFFFFFF):
        raise EditError(f"bad z-order: {z!r}")
    return z


def new_crop(it: dict) -> list[int] | None:
    """The crop of a new picture when it does not show the whole image, else None (checked)."""
    crop, dim = it.get("crop"), it.get("imgDim")
    if crop is None or not isinstance(dim, (list, tuple)) or len(dim) != 2 or list(crop) == [0, 0, dim[0], dim[1]]:
        return None
    return check_crop(it)


def changes(base: dict, it: dict) -> dict:
    """The parts of a known object that the editor changed: {"size", "inline", "pos": {...}, "outMargin", "style"}.

    Values are checked only where they differ from the exported ones."""
    now = snapshot(it)
    out: dict = {}
    if now["size"] != base["size"]:
        line = it.get("kind") == "shape" and isinstance(it.get("shape"), dict) and it["shape"].get("type") == "line"
        out["size"] = check_size(it, min_value=0 if line else 1)
    if now["inline"] != base["inline"]:
        if not isinstance(it.get("inline"), bool):
            raise EditError("inline must be true or false")
        out["inline"] = now["inline"]
    pos = {}
    for k, v in now["pos"].items():
        if base["pos"].get(k, v) != v:
            _check_pos_value(k, v)
            pos[k] = v
    if pos:
        out["pos"] = pos
    if now["outMargin"] != base["outMargin"]:
        out["outMargin"] = _check_margin(it.get("outMargin"))
    if now["rot"] != base.get("rot", now["rot"]):
        out["rot"] = check_rot(it)
        if "size" in out:
            # turning changes the bounding box: that is the one size change that goes with it
            cur = it.get("cur")
            ok = isinstance(cur, (list, tuple)) and len(cur) == 2 and all(_is_int(v) and v >= 0 for v in cur)
            if not ok or tuple(out["size"]) != rot_bbox(cur[0], cur[1], out["rot"]["angle"]):
                raise EditError("an object cannot be resized and rotated in one step")
            del out["size"]
            # resized before it was turned (not saved in between): the adapters size it to this first
            out["rot"]["cur"] = (cur[0], cur[1])
    # only an explicit change of the order (zSet) counts: new objects carry a provisional zOrder in the editor
    if it.get("zSet") and now["z"] != base.get("z", now["z"]):
        z = it.get("zOrder")
        if not (_is_int(z) and 0 <= z <= 0x7FFFFFFF):
            raise EditError(f"bad z-order: {z!r}")
        out["z"] = z
    if now.get("crop") is not None and now["crop"] != base.get("crop", now["crop"]):
        out["crop"] = check_crop(it)
    if "textDir" in base and len(now.get("textDir", ())) == len(base["textDir"]):
        turned = {k: text_dir({"textDir": v}) for k, (v, was) in enumerate(zip(now["textDir"], base["textDir"])) if v != was}
        if turned:
            out["textDir"] = turned
    if "link" in base and now.get("link", base["link"]) != base["link"]:
        out["link"] = check_link(it["shape"]["text"])
    if "pic" in base:
        pic = PFX.changes(base["pic"], it)
        if pic:
            out["pic"] = pic
    if "style" in base and now.get("style", base["style"]) != base["style"]:
        (nl, nf), (bl, bf) = now["style"], base["style"]
        out["style"] = check_style(it["shape"], line_changed=nl != bl, fill_changed=nf != bf)
    if "shadow" in base and now.get("shadow") != base["shadow"]:
        out["shadow"] = {"value": S3.check_shadow(it["shape"].get("shadow"))}
    if "geo" in base and now.get("geo") != base["geo"]:
        out["geo"] = S3.geometry_change(base["geo"], it)
    return out


def check_rot(it: dict) -> dict:
    """{"angle": 0..359, "flipH": bool, "flipV": bool} of a rotated / flipped object."""
    angle = it.get("angle") or 0
    if not (_is_int(angle) and 0 <= angle < 360):
        raise EditError(f"bad rotation angle: {angle!r}")
    flips = (it.get("flipH") or False, it.get("flipV") or False)
    if not all(isinstance(f, bool) for f in flips):
        raise EditError("the flip flags must be true or false")
    return {"angle": angle, "flipH": flips[0], "flipV": flips[1]}


def is_turned(it: dict) -> bool:
    """True when a new item is rotated or flipped (its width/height are then the bounding box)."""
    return bool(it.get("angle") or it.get("flipH") or it.get("flipV"))


def unturned_size(it: dict) -> tuple[int, int]:
    """The size of an object before rotation: ``cur`` for a turned one, else width and height."""
    if not is_turned(it):
        return it["width"], it["height"]
    cur = it.get("cur")
    if not (isinstance(cur, (list, tuple)) and len(cur) == 2 and all(_is_int(v) and 0 <= v <= MAX_SIZE for v in cur)):
        raise EditError("a turned object needs its size before rotation")
    return cur[0], cur[1]


def check_crop(it: dict) -> list[int]:
    """The crop rectangle [left, top, right, bottom] of a picture, in image units (inside ``imgDim``)."""
    crop, dim = it.get("crop"), it.get("imgDim")
    if not (isinstance(dim, (list, tuple)) and len(dim) == 2 and all(_is_int(v) and v > 0 for v in dim)):
        raise EditError("the picture has no original image size")
    if not (isinstance(crop, (list, tuple)) and len(crop) == 4 and all(_is_int(v) for v in crop)):
        raise EditError(f"bad crop rectangle: {crop!r}")
    left, top, right, bottom = crop
    if not (0 <= left < right <= dim[0] and 0 <= top < bottom <= dim[1]):
        raise EditError("the crop rectangle must lie inside the picture and keep some of it")
    return [left, top, right, bottom]


def check_caption(it: dict, kind_ok: bool = True) -> dict | None:
    """The caption of an item as {"side", "width", "gap", "new": list | None}; None when there is none."""
    cap = it.get("caption")
    if cap is None:
        return None
    if not isinstance(cap, dict) or cap.get("side") not in CAPTION_SIDES:
        raise EditError(f"bad caption: {cap!r}")
    width, gap = cap.get("width"), cap.get("gap")
    if not (_is_int(width) and 0 <= width <= MAX_SIZE) or not (_is_int(gap) and 0 <= gap <= 0x7FFF):
        raise EditError("bad caption size or gap")
    lists = it.get("lists")
    k = cap.get("list")
    if not (isinstance(lists, list) and _is_int(k) and 0 <= k < len(lists) and lists[k].get("caption")):
        raise EditError("the caption has no paragraph list")
    return {"side": cap["side"], "width": width, "gap": gap, "list": lists[k]}


def check_style(sh: dict, *, line_changed: bool = True, fill_changed: bool = True) -> dict:
    """{"line", "fill", "line_changed", "fill_changed"} from a shape model; only the changed parts are checked.

    line: {color, width, style, head?, tail?} (app/lineends.py) | None; fill: {color} | None (gradient and picture fills cannot be made here)."""
    line, fill = sh.get("line"), sh.get("fill")
    if line_changed and line is not None:
        if not isinstance(line, dict) or not _color_ok(line.get("color")) or line.get("style") not in LINE_STYLES \
                or not (_is_int(line.get("width")) and 0 <= line["width"] <= MAX_LINE_WIDTH):
            raise EditError(f"bad line of a shape: {line!r}")
        line = None if line["style"] == "NONE" else LE.check(line)
    if fill_changed and fill is not None:
        if not isinstance(fill, dict) or set(fill) - {"color", "alpha"} or not _color_ok(fill.get("color")):
            raise EditError(f"bad fill of a shape: {fill!r}")
    return {"line": line, "fill": fill, "line_changed": line_changed, "fill_changed": fill_changed}


def _check_wm(it: dict, spec: dict) -> None:
    """``wm: true`` marks a text watermark (textwm.py): a floating text box or text art."""
    wm = it.get("wm")
    if wm is None:
        return
    if wm is not True:
        raise EditError("wm must be true")
    if not (spec["text"] or spec["type"] == "textart") or spec["inline"] or spec.get("dropcap"):
        raise EditError("a text watermark is a floating text box or text art")
    spec["wm"] = True


def check_new_shape(it: dict) -> dict:
    """Validate a new shape item; the normalized spec used by the builders."""
    sh = it.get("shape")
    if not isinstance(sh, dict) or sh.get("type") not in DRAW_TYPES:
        raise EditError("this kind of shape cannot be created")
    typ = sh["type"]
    flat = typ in ("line", "connectLine")
    check_size(it, min_value=0 if flat else 1)
    width, height = unturned_size(it)
    if flat and width == 0 and height == 0:
        raise EditError("bad object size")
    if not isinstance(it.get("inline"), bool):
        raise EditError("inline must be true or false")
    pos = it.get("pos")
    if not isinstance(pos, dict):
        raise EditError("a shape needs its position fields")
    full = {"textFlow": "BOTH_SIDES", "allowOverlap": False} | {k: pos[k] for k in POS_KEYS if k in pos}
    for k in POS_KEYS:
        if k not in full:
            raise EditError(f"missing position field {k}")
        _check_pos_value(k, full[k])
    style = check_style(sh)
    spec = {"type": typ, "width": width, "height": height, "inline": it["inline"], "pos": full,
            "outMargin": _check_margin(it.get("outMargin", [0, 0, 0, 0])), **style, "radius": 0, "points": None,
            "text": None, "orig": (width, height), "m": [1, 0, 0, 0, 1, 0], "shadow": None, "id": None}
    if it.get("oid") is not None:
        if not (_is_int(it["oid"]) and 0 < it["oid"] <= 0x7FFFFFFF):
            raise EditError("bad object id")
        spec["id"] = it["oid"]
    if typ in S3.NEW_TYPES or sh.get("honorMatrix"):
        spec_matrix(sh, spec)
        if is_turned(it) and spec["orig"][0] and spec["orig"][1]:
            # the editor's matrix of a turned new shape already holds the turn, which is written from ``angle`` below:
            # only its scale is kept (else the shape would be turned twice)
            cw, ch = unturned_size(it)
            spec["m"] = [cw / spec["orig"][0], 0.0, 0.0, 0.0, ch / spec["orig"][1], 0.0]
    if typ in S3.NEW_TYPES:
        S3.check_extra(typ, sh, spec["orig"][0], spec["orig"][1], spec, it)
        raw = sh.get("line")
        if typ == "connectLine" and spec["line"] and not any(end in raw for end in LE.ENDS):
            spec["line"] = LE.of_connector(sh.get("connType") or "", spec["line"])
        if typ != "container" and any(not lst.get("caption") for lst in it.get("lists") or ()):
            raise EditError("only a text box holds paragraph lists")
        _check_wm(it, spec)
        return spec
    if sh.get("shadow") is not None:
        spec["shadow"] = S3.check_shadow(sh["shadow"])
    if typ == "rect":
        radius = sh.get("radius", 0)
        if not (_is_int(radius) and 0 <= radius <= 50):
            raise EditError("the corner radius must be 0 to 50 percent")
        spec["radius"] = radius
    elif typ == "line":
        bw, bh = spec["orig"]
        pts = sh.get("points") or [[0, 0], [bw, bh]]
        if not (isinstance(pts, list) and len(pts) == 2 and all(
                isinstance(p, list) and len(p) == 2 and _is_int(p[0]) and _is_int(p[1])
                and 0 <= p[0] <= bw and 0 <= p[1] <= bh for p in pts)):
            raise EditError("bad line end points")
        spec["points"] = [list(p) for p in pts]
    elif typ == "polygon":
        bw, bh = spec["orig"]
        pts = sh.get("points")
        if not (isinstance(pts, list) and 3 <= len(pts) <= 1000 and all(
                isinstance(p, list) and len(p) == 2 and _is_int(p[0]) and _is_int(p[1])
                and 0 <= p[0] <= bw and 0 <= p[1] <= bh for p in pts)):
            raise EditError("a polygon needs 3 to 1000 points inside its box")
        spec["points"] = [list(p) for p in pts]
    text = sh.get("text")
    if text is not None:
        if typ != "rect":
            raise EditError("only a rectangle can hold text")
        lists = [lst for lst in (it.get("lists") or []) if isinstance(lst, dict) and not lst.get("caption")]
        if not (len(lists) == 1 and lists[0].get("paragraphs") and not it["lists"][0].get("caption")):
            raise EditError("a text box needs one paragraph list")
        if not isinstance(text, dict):
            raise EditError("bad text box")
        spec["text"] = {"margin": _check_margin(text.get("margin", DEFAULT_MARGIN), "text margin"),
                        "vAlign": lists[0].get("vAlign", "CENTER"), "textDir": text_dir(lists[0]),
                        "link": check_link(text)}
        if spec["text"]["vAlign"] not in ("TOP", "CENTER", "BOTTOM"):
            raise EditError("bad vertical alignment")
    elif any(not lst.get("caption") for lst in it.get("lists") or ()):
        raise EditError("only a text box holds paragraph lists")
    dropcap = it.get("dropcap")
    if dropcap is not None:
        if dropcap not in DC.DROPCAPS:
            raise EditError(f"bad drop cap style: {dropcap!r}")
        if not spec["text"] or spec["inline"]:
            raise EditError("a drop cap is a floating text box")
        spec["dropcap"] = dropcap
    _check_wm(it, spec)
    return spec


def spec_matrix(sh: dict, spec: dict) -> None:
    """The shape's own box (``orig``) and the matrix into the object box, when the editor sent them."""
    orig, m = sh.get("orig"), sh.get("m")
    if orig is not None:
        if not (isinstance(orig, (list, tuple)) and len(orig) == 2 and all(_is_int(v) and 0 <= v <= MAX_SIZE for v in orig)
                and (orig[0] or orig[1])):
            raise EditError("bad shape original size")
        spec["orig"] = (orig[0], orig[1])
    if m is not None:
        if not (isinstance(m, (list, tuple)) and len(m) == 6 and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) < 1e9 for v in m)):
            raise EditError("bad shape matrix")
        spec["m"] = [float(v) for v in m]


def model_shape(spec: dict) -> dict:
    """The ``shape`` field the adapters export for a shape made from ``spec`` (what the editor draws)."""
    w, h = spec["width"], spec["height"]
    out: dict = {"type": spec["type"], "orig": [w, h], "m": [1, 0, 0, 0, 1, 0]}
    if spec["line"]:
        out["line"] = dict(spec["line"])
    if spec["fill"]:
        out["fill"] = dict(spec["fill"])
    if spec["type"] == "rect":
        out["box"] = [0, 0, w, h]
        out["radius"] = spec["radius"]
    elif spec["type"] == "ellipse":
        out["ellipse"] = [w / 2, h / 2, w / 2, h / 2]
    else:
        out["points"] = spec["points"]
        if spec["type"] == "polygon":
            out["closed"] = True
    return out


# ---------------------------------------------------------------------------
# HWPX
# ---------------------------------------------------------------------------


def _matrix(tag: str) -> Element:
    return Element(tag, {"e1": 1, "e2": 0, "e3": 0, "e4": 0, "e5": 1, "e6": 0})


def _is_axis(m: list[float]) -> bool:
    return abs(m[1]) < 1e-9 and abs(m[3]) < 1e-9


def hwpx_element(spec: dict, ctx: WriteContext, level: int = 0) -> Element:
    """The ``hp:rect`` / ``hp:ellipse`` / ... for a new shape (child order as 한글 writes it [관찰]).

    ``level`` > 0 builds a child of a group: no size, position or margins, ``groupLevel`` and the offset in the group."""
    w, h = spec["width"], spec["height"]
    ow, oh = spec.get("orig") or (w, h)
    m = spec.get("m") or [1, 0, 0, 0, 1, 0]
    typ = spec["type"]
    if typ in ("line", "connectLine"):
        # [관찰] 한글 does not draw a HWPX line whose sz, orgSz or curSz has a width or height of 0: at least 1
        w, h, ow, oh = max(w, 1), max(h, 1), max(ow, 1), max(oh, 1)
    oid = spec.get("id") or ctx.new_id()
    pos = spec.get("pos") or {}
    attrs = {"id": oid, "zOrder": ctx.new_z(), "numberingType": "PICTURE" if not level else "NONE",
             "textWrap": pos.get("textWrap", "TOP_AND_BOTTOM"), "textFlow": pos.get("textFlow", "BOTH_SIDES"),
             "lock": 0, "dropcapstyle": spec.get("dropcap") or "None", "href": "", "groupLevel": level,
             "instid": oid}
    if typ == "rect":
        attrs["ratio"] = spec["radius"]
    elif typ == "ellipse":
        attrs.update({"intervalDirty": 0, "hasArcPr": 0, "arcType": "NORMAL"})
    elif typ == "line":
        attrs["isReverseHV"] = 0
    elif typ == "connectLine":
        attrs["type"] = spec["connType"]
    elif typ == "textart":
        attrs["text"] = spec["textart"]["text"]
    el = Element(f"hp:{typ}", attrs)
    # the matrix into the object box: translation in transMatrix, the linear part (scale, flip, turn) in scaMatrix
    cw, ch = (round(ow * abs(m[0])), round(oh * abs(m[4]))) if _is_axis(m) and (ow or oh) else (ow, oh)
    if typ in ("line", "connectLine"):
        cw, ch = max(cw, 1), max(ch, 1)
    el.sub("hp:offset", {"x": round(m[2]) if level else 0, "y": round(m[5]) if level else 0})
    el.sub("hp:orgSz", {"width": ow, "height": oh})
    el.sub("hp:curSz", {"width": cw, "height": ch})
    el.sub("hp:flip", {"horizontal": 0, "vertical": 0})
    el.sub("hp:rotationInfo", {"angle": 0, "centerX": cw // 2, "centerY": ch // 2, "rotateimage": 1})
    el.sub("hp:renderingInfo", children=[
        Element("hc:transMatrix", {"e1": 1, "e2": 0, "e3": _mnum(m[2]), "e4": 0, "e5": 1, "e6": _mnum(m[5])}),
        Element("hc:scaMatrix", {"e1": _mnum(m[0]), "e2": _mnum(m[1]), "e3": 0, "e4": _mnum(m[3]), "e5": _mnum(m[4]),
                                 "e6": 0}),
        _matrix("hc:rotMatrix")])
    if typ == "container":
        for child in spec["children"]:
            # an object taken as it is leaves a placeholder; the adapter puts its copy there (grouping.py)
            el.append(Element("hp:taken") if "from" in child else hwpx_element(child, ctx, level + 1))
    else:
        el.append(hwpx_line(spec["line"]))
        if spec["fill"]:
            el.append(hwpx_fill(spec["fill"]["color"]))
        el.append(S3.shadow_element(spec.get("shadow")))
    if spec.get("text"):
        m_ = spec["text"]["margin"]
        draw = el.sub("hp:drawText", {"lastWidth": w, "name": "", "editable": 0})
        draw.sub("hp:subList", {"id": "", "textDirection": spec["text"].get("textDir", "HORIZONTAL"), "lineWrap": "BREAK",
                                "vertAlign": spec["text"]["vAlign"], **link_attrs(spec["text"].get("link", (0, 0))),
                                "textWidth": 0, "textHeight": 0, "hasTextRef": 0, "hasNumRef": 0})
        draw.sub("hp:textMargin", dict(zip(("left", "right", "top", "bottom"), m_)))
    if typ == "rect":
        x0, y0, x1, y1 = spec.get("box") or (0, 0, ow, oh)
        for k, (x, y) in enumerate([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]):
            el.sub(f"hc:pt{k}", {"x": x, "y": y})
    elif typ == "ellipse":
        if spec.get("ellipse"):
            cx, cy, rx, ry = spec["ellipse"]
            parts = ((cx, cy), (cx + rx, cy), (cx, cy - ry))
        else:
            parts = ((ow // 2, oh // 2), (ow, oh // 2), (ow // 2, 0))
        for tag, (x, y) in zip(("center", "ax1", "ax2", "start1", "end1", "start2", "end2"), (*parts, *[(0, 0)] * 4)):
            el.sub(f"hc:{tag}", {"x": round(x), "y": round(y)})
    elif typ == "polygon":
        # [추정] the outline is closed explicitly: the first point comes again at the end
        for x, y in [*spec["points"], spec["points"][0]]:
            el.sub("hc:pt", {"x": x, "y": y})
    elif typ == "line":
        (x1, y1), (x2, y2) = spec["points"]
        el.sub("hc:startPt", {"x": x1, "y": y1})
        el.sub("hc:endPt", {"x": x2, "y": y2})
    elif typ != "container":
        S3.hwpx_geometry(el, spec)
    if level:
        return el
    el.sub("hp:sz", {"width": w, "widthRelTo": "ABSOLUTE", "height": h, "heightRelTo": "ABSOLUTE", "protect": 0})
    p = spec["pos"]
    el.sub("hp:pos", {"treatAsChar": spec["inline"], "affectLSpacing": 0, "flowWithText": p["flowWithText"],
                      "allowOverlap": p["allowOverlap"], "holdAnchorAndSO": 0, "vertRelTo": p["vertRelTo"],
                      "horzRelTo": p["horzRelTo"], "vertAlign": p["vertAlign"], "horzAlign": p["horzAlign"],
                      "vertOffset": p["vertOffset"], "horzOffset": p["horzOffset"]})
    el.sub("hp:outMargin", dict(zip(("left", "right", "top", "bottom"), spec["outMargin"])))
    el.sub("hp:shapeComment", children=[DC.comment(spec["dropcap"]) if spec.get("dropcap")
                                         else TW.COMMENT if spec.get("wm")
                                         else DESCRIPTIONS["textbox" if spec["text"] else typ]])
    return el


def _mnum(v: float) -> str | int:
    if abs(v - round(v)) < 1e-9:
        return int(round(v))
    return f"{v:.6f}".rstrip("0").rstrip(".")


def hwpx_line(line: dict | None) -> Element:
    line = line or {"color": "#000000", "width": 0, "style": "NONE"}
    el = Element("hp:lineShape", {"color": line["color"].upper(), "width": line["width"], "style": line["style"],
                                    "endCap": "FLAT", "headStyle": "NORMAL", "tailStyle": "NORMAL", "headfill": 1,
                                    "tailfill": 1, "headSz": "MEDIUM_MEDIUM", "tailSz": "MEDIUM_MEDIUM",
                                    "outlineStyle": "NORMAL", "alpha": 0})
    for end in LE.ENDS:
        if end in line:
            el.attrs.update({f"{end}Style": line[end]["style"], f"{end}Sz": line[end]["size"],
                             f"{end}fill": int(line[end]["filled"])})
    return el


def hwpx_fill(color: str) -> Element:
    brush = Element("hc:fillBrush")
    brush.sub("hc:winBrush", {"faceColor": color.upper(), "hatchColor": "#000000", "alpha": 0})
    return brush


def hwpx_apply(el: ET.Element, ch: dict) -> None:
    """Write the changed placement and style parts (``changes``) into a known object element (not its size)."""
    pos = el.find(HP + "pos")
    if pos is None and ({"inline", "pos"} & set(ch)):
        raise EditError("the object has no position element")
    if "inline" in ch:
        pos.set("treatAsChar", "1" if ch["inline"] else "0")
    for k, v in ch.get("pos", {}).items():
        if k == "textWrap" or k == "textFlow":
            el.set(k, v)
        elif k in ("flowWithText", "allowOverlap"):
            pos.set(k, "1" if v else "0")
        else:
            pos.set(k, str(v))
    if "outMargin" in ch:
        out = el.find(HP + "outMargin")
        if out is None:
            out = ET.SubElement(el, HP + "outMargin")
        for k, v in zip(("left", "right", "top", "bottom"), ch["outMargin"]):
            out.set(k, str(v))
    if "link" in ch:
        sub = el.find(f"{HP}drawText/{HP}subList")
        if sub is None:
            raise EditError("only a text box can be linked")
        for k, v in link_attrs(ch["link"]).items():
            sub.set(k, v)
    style = ch.get("style")
    if style is not None:
        _hwpx_style(el, style)
    if "shadow" in ch:
        _hwpx_shadow(el, ch["shadow"]["value"])


def _hwpx_shadow(el: ET.Element, value: dict | None) -> None:
    """Write a shape shadow (None = none) into the ``hp:shadow`` element of a known shape, creating it where 한글 has it."""
    sh = el.find(HP + "shadow")
    if sh is None:
        at = next((i + 1 for i, c in reversed(list(enumerate(el))) if c.tag in (HC + "fillBrush", HP + "lineShape")), None)
        if at is None:
            at = next((i + 1 for i, c in enumerate(el) if c.tag == HP + "renderingInfo"), len(el))
        sh = ET.Element(HP + "shadow")
        el.insert(at, sh)
    if value is None:
        sh.set("type", "NONE")
        sh.set("alpha", "0")
        return
    for k, v in value.items():
        sh.set(k, str(v))


def _hwpx_style(el: ET.Element, style: dict) -> None:
    ls = el.find(HP + "lineShape")
    if style["line_changed"]:
        line = style["line"]
        if ls is None:
            ls = ET.Element(HP + "lineShape")
            for k, v in {"endCap": "FLAT", "headStyle": "NORMAL", "tailStyle": "NORMAL", "headfill": "1",
                         "tailfill": "1", "headSz": "MEDIUM_MEDIUM", "tailSz": "MEDIUM_MEDIUM",
                         "outlineStyle": "NORMAL", "alpha": "0"}.items():
                ls.set(k, v)
            at = next((i for i, c in enumerate(el) if c.tag in (HC + "fillBrush", HP + "shadow", HP + "drawText")),
                      len(el))
            el.insert(at, ls)
        if line is None:
            ls.set("style", "NONE")
        else:
            ls.set("color", line["color"].upper())
            ls.set("width", str(line["width"]))
            ls.set("style", line["style"])
            LE.apply_element(ls, line)
    if not style["fill_changed"]:
        return
    brush = el.find(HC + "fillBrush")
    fill = style["fill"]
    if fill is None:
        if brush is not None:
            el.remove(brush)
        return
    if brush is None:
        brush = ET.Element(HC + "fillBrush")
        at = list(el).index(ls) + 1 if ls is not None else next(
            (i for i, c in enumerate(el) if c.tag == HP + "shadow"), len(el))
        el.insert(at, brush)
    for c in list(brush):
        brush.remove(c)
    ET.SubElement(brush, HC + "winBrush", {"faceColor": fill["color"].upper(), "hatchColor": "#000000", "alpha": "0"})


# ---------------------------------------------------------------------------
# HWP 5.0
# ---------------------------------------------------------------------------

_V_ALIGN = {"TOP": 0, "CENTER": 1, "BOTTOM": 2, "INSIDE": 3, "OUTSIDE": 4}
_H_ALIGN = {"LEFT": 0, "CENTER": 1, "RIGHT": 2, "INSIDE": 3, "OUTSIDE": 4}
_WRAP = {"SQUARE": 0, "TOP_AND_BOTTOM": 1, "BEHIND_TEXT": 2, "IN_FRONT_OF_TEXT": 3}


def _bits(attr: int, shift: int, width: int, value: int) -> int:
    mask = ((1 << width) - 1) << shift
    return (attr & ~mask) | ((value << shift) & mask)


def hwp5_apply_place(data: bytes, ch: dict) -> bytes:
    """CTRL_HEADER data with the changed placement parts written (bit fields and offsets of the object common header)."""
    d = bytearray(data)
    attr, vert, horz = struct.unpack_from("<Iii", d, 4)
    if "inline" in ch:
        attr = _bits(attr, 0, 1, int(ch["inline"]))
    pos = ch.get("pos", {})
    for key, shift, width, table in (("vertRelTo", 3, 2, {"PAPER": 0, "PAGE": 1, "PARA": 2}),
                                     ("vertAlign", 5, 3, _V_ALIGN),
                                     ("horzRelTo", 8, 2, {"PAPER": 0, "PAGE": 1, "COLUMN": 2, "PARA": 3}),
                                     ("horzAlign", 10, 3, _H_ALIGN),
                                     ("textWrap", 21, 3, _WRAP),
                                     ("textFlow", 24, 2, {f: i for i, f in enumerate(FLOWS)})):
        if key in pos:
            attr = _bits(attr, shift, width, table[pos[key]])
    if "flowWithText" in pos:
        attr = _bits(attr, 13, 1, int(pos["flowWithText"]))
    if "allowOverlap" in pos:
        attr = _bits(attr, 14, 1, int(pos["allowOverlap"]))
    vert = pos.get("vertOffset", vert)
    horz = pos.get("horzOffset", horz)
    struct.pack_into("<Iii", d, 4, attr, vert, horz)
    if "outMargin" in ch:
        struct.pack_into("<4H", d, 28, *ch["outMargin"])
    return bytes(d)


def _tail(d: bytes) -> int:
    """Offset in SHAPE_COMPONENT data where the line information begins (after the matrices)."""
    pos = 8 if d[:4] == d[4:8] else 4
    pos += 32 + 10
    (cnt,) = struct.unpack_from("<H", d, pos)
    return pos + 2 + 48 + cnt * 96


def fill_bytes(fill: dict | None) -> bytes:
    if fill is None:
        return struct.pack("<II", 0, 0)
    c = fill["color"]
    face = int(c[1:3], 16) | int(c[3:5], 16) << 8 | int(c[5:7], 16) << 16
    return struct.pack("<IIIiIB", 1, face, 0, -1, 0, 0)


def line_bytes(line: dict | None, old: bytes | None = None) -> bytes:
    """Line information (color, width, attribute, outline style); ``old`` keeps its other attribute bits."""
    if line is None:
        color, width, style = 0, 0, 0
    else:
        c = line["color"]
        color = int(c[1:3], 16) | int(c[3:5], 16) << 8 | int(c[5:7], 16) << 16
        width, style = line["width"], BORDER_TYPES.index(line["style"])
    attr, outline = LINE_ATTR, 0
    if old is not None:
        attr, outline = struct.unpack_from("<IB", old, 8)
    attr = (attr & ~0x3F) | style
    if line is not None:
        attr = LE.apply_attr(attr, line)
    return struct.pack("<IiIB", color, width, attr, outline)


def hwp5_apply_style(data: bytes, style: dict) -> bytes:
    """SHAPE_COMPONENT data with the changed line and fill rewritten; everything else (shadow, ...) is kept."""
    from .hwp5_model import parse_fill  # the reader of the same layout

    at = _tail(data)
    _fill, end = parse_fill(data, at + 13)
    line = data[at:at + 13]
    fill = data[at + 13:end]
    if style["line_changed"]:
        line = line_bytes(style["line"], line)
    if style["fill_changed"]:
        new = fill_bytes(style["fill"])
        if style["fill"] is not None and struct.unpack_from("<I", fill)[0] == 1:
            new = fill[:4] + new[4:8] + fill[8:]  # a solid fill stays solid: keep pattern and alpha
        fill = new
    return data[:at] + line + fill + data[end:]


def hwp5_apply_shadow(data: bytes, value: dict | None) -> bytes:
    """SHAPE_COMPONENT data with the shape shadow block (22 bytes after the fill) rewritten."""
    from .hwp5_model import parse_fill

    at = _tail(data)
    _fill, end = parse_fill(data, at + 13)
    old = data[end:end + 22]
    return data[:end] + SX.shadow_bytes(value, old if len(old) == 22 else None) + data[end + len(old):]


def hwp5_geometry(spec: dict) -> tuple[int, bytes]:
    """(tag, data) of the SHAPE_COMPONENT_RECTANGLE / ELLIPSE / LINE record of a new shape."""
    w, h = spec["width"], spec["height"]
    if spec["type"] == "rect":
        # the corners as (x, y) pairs, clockwise from the top left [관찰: basic_글상자.hwp; the spec lists the x
        # values and then the y values]
        return R.TAG_SHAPE_COMPONENT_RECTANGLE, bytes([spec["radius"]]) + struct.pack("<8i", 0, 0, w, 0, w, h, 0, h)
    if spec["type"] == "ellipse":
        return R.TAG_SHAPE_COMPONENT_ELLIPSE, struct.pack(
            "<I14i", 0, w // 2, h // 2, w, h // 2, w // 2, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    if spec["type"] == "polygon":
        pts = [*spec["points"], spec["points"][0]]
        return R.TAG_SHAPE_COMPONENT_POLYGON, struct.pack("<i", len(pts)) + b"".join(struct.pack("<ii", *p) for p in pts)
    (x1, y1), (x2, y2) = spec["points"]
    return R.TAG_SHAPE_COMPONENT_LINE, struct.pack("<4iI", x1, y1, x2, y2, 0)  # 20 bytes in 한글's files


def hwp5_list_header(count: int, v_align: str, margin: list[int], width: int, direction: str = "HORIZONTAL") -> bytes:
    """LIST_HEADER of a text box [관찰: 33 bytes in 한글's files, 30 before]."""
    attr = {"TOP": 0, "CENTER": 1, "BOTTOM": 2}[v_align] << 5 | text_direction(direction)
    return struct.pack("<HHI4HI", count, 0, attr, *margin, width) + bytes(13)


def hwp5_shape_tail(spec: dict) -> bytes:
    return line_bytes(spec["line"]) + fill_bytes(spec["fill"]) + SX.shadow_bytes(spec.get("shadow"))


# ---------------------------------------------------------------------------
# Rotation, flip, crop, z-order, captions
# ---------------------------------------------------------------------------
#
# [관찰] 한글 stores the size of the rotated object's bounding box in ``sz`` (CTRL_HEADER width/height) and the size
# before rotation in ``curSz`` (SHAPE_COMPONENT current size); the rotation centre is the middle of ``curSz``.
# [추정] positive angles turn clockwise on the page and the object matrix is trans · sca · rot (the last applied first),
# as the editor's reader composes them; a flip is written as the flag *and* as a mirrored rotation matrix.


def rot_bbox(cw: int, ch: int, angle: int) -> tuple[int, int]:
    """Width and height of the bounding box of a ``cw`` x ``ch`` rectangle turned by ``angle`` degrees."""
    th = math.radians(angle)
    c, s = abs(math.cos(th)), abs(math.sin(th))
    return round(cw * c + ch * s), round(cw * s + ch * c)


def mat_mul(a: list[float], b: list[float]) -> list[float]:
    return [a[0] * b[0] + a[1] * b[3], a[0] * b[1] + a[1] * b[4], a[0] * b[2] + a[1] * b[5] + a[2],
            a[3] * b[0] + a[4] * b[3], a[3] * b[1] + a[4] * b[4], a[3] * b[2] + a[4] * b[5] + a[5]]


def mat_inv(m: list[float]) -> list[float]:
    det = m[0] * m[4] - m[1] * m[3]
    if abs(det) < 1e-9:
        raise EditError("this object cannot be rotated (its scale matrix is singular)")
    a, b, d, e = m[4] / det, -m[1] / det, -m[3] / det, m[0] / det
    return [a, b, -(a * m[2] + b * m[5]), d, e, -(d * m[2] + e * m[5])]


def rot_matrix(cur: tuple[int, int], rot: dict, sca: list[float], trans: list[float]) -> tuple[list[float], tuple[int, int]]:
    """(the new rotation matrix, the new bounding box) of an object of size ``cur`` before rotation.

    The object matrix trans · sca · rot maps the object's own coordinates into its bounding box; it turns the object
    (scaled by ``sca`` into ``cur``) about its centre and moves that centre to the middle of the box."""
    cw, ch = cur
    box = rot_bbox(cw, ch, rot["angle"])
    th = math.radians(rot["angle"])
    c, s = math.cos(th), math.sin(th)
    fx = -1.0 if rot["flipH"] else 1.0
    fy = -1.0 if rot["flipV"] else 1.0
    middle = mat_mul([1, 0, box[0] / 2, 0, 1, box[1] / 2], mat_mul([c, -s, 0, s, c, 0], [fx, 0, 0, 0, fy, 0]))
    want = mat_mul(mat_mul(middle, [1, 0, -cw / 2, 0, 1, -ch / 2]), sca)
    return mat_mul(mat_inv(sca), mat_mul(mat_inv(trans), want)), box


def _mat_attrs(m: list[float]) -> dict:
    return {f"e{k + 1}": (f"{v:.6f}".rstrip("0").rstrip(".") if abs(v) > 1e-9 else "0") for k, v in enumerate(m)}


def hwpx_rot_apply(el: ET.Element, rot: dict) -> None:
    """Write angle, flips, the centre, the rotation matrix and the bounding box ``sz`` of a known object."""
    cur = el.find(HP + "curSz")
    org = el.find(HP + "orgSz")
    cw, ch = (int(cur.get("width", 0)), int(cur.get("height", 0))) if cur is not None else (0, 0)
    if not (cw or ch) and org is not None:
        cw, ch = int(org.get("width", 0)), int(org.get("height", 0))
    sz = el.find(HP + "sz")
    if not (cw or ch) and sz is not None:
        cw, ch = int(sz.get("width", 0)), int(sz.get("height", 0))
    info = el.find(HP + "renderingInfo")
    if info is None or sz is None:
        raise EditError("the object cannot be rotated (no rendering information)")

    def read(tag: str) -> list[float]:
        e = info.find(HC + tag)
        if e is None:
            return [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        return [float(e.get(f"e{k}", 1.0 if k in (1, 5) else 0.0)) for k in range(1, 7)]

    if len(info.findall(HC + "scaMatrix")) != 1:
        raise EditError("grouped objects cannot be rotated here")
    rm, box = rot_matrix((cw, ch), rot, read("scaMatrix"), read("transMatrix"))
    rot_el = info.find(HC + "rotMatrix")
    if rot_el is None:
        rot_el = ET.SubElement(info, HC + "rotMatrix")
    for k, v in _mat_attrs(rm).items():
        rot_el.set(k, v)
    flip = el.find(HP + "flip")
    if flip is None:
        flip = ET.Element(HP + "flip")
        el.insert(list(el).index(info), flip)
    flip.set("horizontal", "1" if rot["flipH"] else "0")
    flip.set("vertical", "1" if rot["flipV"] else "0")
    ri = el.find(HP + "rotationInfo")
    if ri is None:
        ri = ET.Element(HP + "rotationInfo", {"rotateimage": "1"})
        el.insert(list(el).index(info), ri)
    ri.set("angle", str(rot["angle"]))
    ri.set("centerX", str(cw // 2))
    ri.set("centerY", str(ch // 2))
    sz.set("width", str(box[0]))
    sz.set("height", str(box[1]))


def hwpx_crop_apply(el: ET.Element, crop: list[int]) -> None:
    clip = el.find(HP + "imgClip")
    if clip is None:
        raise EditError("the picture has no crop rectangle")
    for k, v in zip(("left", "top", "right", "bottom"), crop):
        clip.set(k, str(v))


def hwp5_rot_apply(ctrl_data: bytes, comp_data: bytes, rot: dict) -> tuple[bytes, bytes]:
    """(CTRL_HEADER data, SHAPE_COMPONENT data) with the rotation, flips and bounding box written."""
    d = bytearray(comp_data)
    base = 8 if bytes(d[:4]) == bytes(d[4:8]) else 4
    cw, ch = struct.unpack_from("<II", d, base + 20)
    if not (cw or ch):
        cw, ch = struct.unpack_from("<II", d, base + 12)
    (cnt,) = struct.unpack_from("<H", d, base + 42)
    if cnt != 1 or len(d) < base + 44 + 144:
        raise EditError("grouped objects cannot be rotated here")
    trans = list(struct.unpack_from("<6d", d, base + 44))
    sca = list(struct.unpack_from("<6d", d, base + 92))
    rm, box = rot_matrix((cw, ch), rot, sca, trans)
    (attr,) = struct.unpack_from("<I", d, base + 28)
    struct.pack_into("<I", d, base + 28, (attr & ~3) | int(rot["flipH"]) | int(rot["flipV"]) << 1)
    struct.pack_into("<hii", d, base + 32, rot["angle"], cw // 2, ch // 2)
    struct.pack_into("<6d", d, base + 140, *rm)
    c = bytearray(ctrl_data)
    struct.pack_into("<II", c, 16, *box)
    return bytes(c), bytes(d)


def hwp5_crop_apply(pic_data: bytes, crop: list[int]) -> bytes:
    if len(pic_data) < 73:
        raise EditError("the picture record is too short")
    return pic_data[:44] + struct.pack("<4i", *crop) + pic_data[60:]


def hwp5_apply_z(ctrl_data: bytes, z: int) -> bytes:
    return ctrl_data[:24] + struct.pack("<i", z) + ctrl_data[28:]


def hwpx_caption_element(cap: dict, object_width: int) -> Element:
    """A new ``hp:caption`` (its paragraphs are filled in by the adapter)."""
    last = cap["width"] if cap["side"] in ("LEFT", "RIGHT") else object_width
    el = Element("hp:caption", {"side": cap["side"], "fullSz": 0, "width": cap["width"], "gap": cap["gap"],
                                "lastWidth": last})
    el.sub("hp:subList", {"id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK", "vertAlign": "TOP",
                          "linkListIDRef": 0, "linkListNextIDRef": 0, "textWidth": 0, "textHeight": 0,
                          "hasTextRef": 0, "hasNumRef": 0})
    return el


def hwp5_caption_header(count: int, cap: dict, object_width: int) -> bytes:
    """LIST_HEADER of a caption (30 bytes) [관찰: 한글 and hwp5/writer.py]."""
    last = cap["width"] if cap["side"] in ("LEFT", "RIGHT") else object_width
    return (struct.pack("<hHI", count, 0, 0)
            + struct.pack("<IIHI", CAPTION_SIDES.index(cap["side"]), cap["width"], cap["gap"], last) + bytes(8))
