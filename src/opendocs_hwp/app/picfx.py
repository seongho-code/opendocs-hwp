"""Picture adjustments and picture effects of known pictures (and new ones), shared by both adapters.

Model fields of a picture item (all optional, absent = the file has none or could not be read):

* ``bright``, ``contrast``: -100..100 (HWPX ``hc:img@bright/contrast``, HWP 5.0 picture info bytes 1 and 0: contrast comes first [관찰: 한글 viewer])
* ``effect``: ``REAL_PIC`` | ``GRAY_SCALE`` | ``BLACK_WHITE`` | ``PATTERN8x8`` (the watermark is the preset
  ``REAL_PIC`` with ``bright`` 70 and ``contrast`` -70 [추정])
* ``alpha``: transparency in percent 0..100, or null when the file cannot hold one (HWP 5.0 picture with a border)
* ``fx``: ``{"shadow": {...}, "glow": {...}, "softEdge": {...}, "reflection": {...}}``, only the kinds present;
  an item without ``fx`` has effects the editor could not read (it is then left alone)

``fx`` kinds mirror the ``hp:effects`` children (see ``FX_FIELDS``); colors are ``{"rgb": [r, g, b], "mods":
[[type, value], ...]}``. Only the kinds that differ from the exported snapshot are written back, so values of the
other kinds stay byte-exact.
"""

from __future__ import annotations

import copy
import math
import struct
import xml.etree.ElementTree as ET

from ..hwp5.writer import ALIGN_STYLES, COLOR_EFFECTS, SectionWriter
from ..hwpx import namespaces as ns
from .common import EditError

HP = "{%s}" % ns.HP
HC = "{%s}" % ns.HC

EFFECTS = ("REAL_PIC", "GRAY_SCALE", "BLACK_WHITE", "PATTERN8x8")
FX_KINDS = ("shadow", "glow", "softEdge", "reflection")
WATERMARK = (70, -70)  # brightness, contrast of the 워터마크 preset [추정]
POSITION_OFFSET = 78  # HWP 5.0: instance id ends here, the picture effects follow (spec table 107)


def _fmt(v: float) -> str:
    v = round(float(v), 6)
    return str(int(v)) if v == int(v) else repr(v)


def _flt(el: ET.Element | None, key: str, default: float = 0.0) -> float:
    try:
        return float(el.get(key, default)) if el is not None else default
    except ValueError:
        return default


def _pair(parent: ET.Element, tag: str, default: float) -> list[float]:
    el = parent.find(HP + tag)
    return [_flt(el, "x", default), _flt(el, "y", default)]


def _clean(v: float) -> float:
    v = round(float(v), 6)
    return int(v) if v == int(v) else v


# -- adjustments (bright, contrast, effect, alpha) --------------------------------------------------------------

def alpha_pct(raw: int) -> int:
    return round(raw * 100 / 255)


def alpha_raw(pct: int) -> int:
    return round(pct * 255 / 100)


def effect_name(code: int) -> str:
    return EFFECTS[code] if 0 <= code < 3 else "PATTERN8x8" if code >= 3 else "REAL_PIC"


# -- effects: HWPX elements <-> model ------------------------------------------------------------------------

def _color_from(el: ET.Element) -> dict:
    c = el.find(HP + "effectsColor")
    rgb = c.find(HP + "rgb") if c is not None else None
    out = {"rgb": [int(_flt(rgb, k)) for k in ("r", "g", "b")] if rgb is not None else [0, 0, 0], "mods": []}
    if c is not None:
        out["mods"] = [[m.get("type", ""), _clean(_flt(m, "value"))] for m in c.findall(HP + "effect")]
    return out


def fx_from_hwpx(effects: ET.Element | None) -> dict | None:
    """The model ``fx`` of an ``hp:effects`` element, or None when it holds something the editor cannot carry."""
    out: dict = {}
    if effects is None:
        return out
    for e in effects:
        name = e.tag.split("}")[-1]
        if name not in FX_KINDS or name in out:
            return None
        if name == "shadow":
            c = e.find(HP + "effectsColor")
            if c is not None and c.get("type", "RGB") != "RGB":
                return None
            out[name] = {"style": e.get("style", "OUTSIDE"), "alpha": _clean(_flt(e, "alpha")), "radius": _clean(_flt(e, "radius")),
                         "direction": _clean(_flt(e, "direction")), "distance": _clean(_flt(e, "distance")),
                         "align": e.get("alignStyle", "CENTER"), "skew": [_clean(v) for v in _pair(e, "skew", 0.0)],
                         "scale": [_clean(v) for v in _pair(e, "scale", 1.0)], "rot": int(_flt(e, "rotationStyle")),
                         "color": _color_from(e)}
        elif name == "glow":
            c = e.find(HP + "effectsColor")
            if c is not None and c.get("type", "RGB") != "RGB":
                return None
            out[name] = {"alpha": _clean(_flt(e, "alpha")), "radius": _clean(_flt(e, "radius")), "color": _color_from(e)}
        elif name == "softEdge":
            out[name] = {"radius": _clean(_flt(e, "radius"))}
        else:
            a, p = e.find(HP + "alpha"), e.find(HP + "pos")
            out[name] = {"align": e.get("alignStyle", "BOTTOM_LEFT"), "radius": _clean(_flt(e, "radius")),
                         "direction": _clean(_flt(e, "direction")), "distance": _clean(_flt(e, "distance")),
                         "skew": [_clean(v) for v in _pair(e, "skew", 0.0)], "scale": [_clean(v) for v in _pair(e, "scale", 1.0)],
                         "rot": int(_flt(e, "rotationStyle")), "alphaStart": _clean(_flt(a, "start")),
                         "alphaEnd": _clean(_flt(a, "end")), "posStart": _clean(_flt(p, "start")),
                         "posEnd": _clean(_flt(p, "end")), "fade": _clean(_flt(e, "fadeDirection"))}
    return out


def fx_to_hwpx(kind: str, v: dict) -> ET.Element:
    """The ``hp:<kind>`` element of a (checked) model value."""
    def color(parent: ET.Element) -> None:
        c = ET.SubElement(parent, HP + "effectsColor", {"type": "RGB", "schemeIdx": "-1", "systemIdx": "-1", "presetIdx": "-1"})
        ET.SubElement(c, HP + "rgb", dict(zip("rgb", map(str, v["color"]["rgb"]))))
        for t, x in v["color"]["mods"]:
            ET.SubElement(c, HP + "effect", {"type": t, "value": _fmt(x)})

    def pair(parent: ET.Element, tag: str, p: list) -> None:
        ET.SubElement(parent, HP + tag, {"x": _fmt(p[0]), "y": _fmt(p[1])})

    if kind == "shadow":
        e = ET.Element(HP + "shadow", {"style": v["style"], "alpha": _fmt(v["alpha"]), "radius": _fmt(v["radius"]),
                                       "direction": _fmt(v["direction"]), "distance": _fmt(v["distance"]),
                                       "alignStyle": v["align"], "rotationStyle": str(v["rot"])})
        pair(e, "skew", v["skew"])
        pair(e, "scale", v["scale"])
        color(e)
    elif kind == "glow":
        e = ET.Element(HP + "glow", {"alpha": _fmt(v["alpha"]), "radius": _fmt(v["radius"])})
        color(e)
    elif kind == "softEdge":
        e = ET.Element(HP + "softEdge", {"radius": _fmt(v["radius"])})
    else:
        e = ET.Element(HP + "reflection", {"alignStyle": v["align"], "radius": _fmt(v["radius"]), "direction": _fmt(v["direction"]),
                                           "distance": _fmt(v["distance"]), "rotationStyle": str(v["rot"]),
                                           "fadeDirection": _fmt(v["fade"])})
        pair(e, "skew", v["skew"])
        pair(e, "scale", v["scale"])
        ET.SubElement(e, HP + "alpha", {"start": _fmt(v["alphaStart"]), "end": _fmt(v["alphaEnd"])})
        ET.SubElement(e, HP + "pos", {"start": _fmt(v["posStart"]), "end": _fmt(v["posEnd"])})
    return e


# -- export (both formats) -----------------------------------------------------------------------------------

def export_hwpx(pic: ET.Element) -> dict:
    """bright, contrast, effect, alpha and fx of an ``hp:pic``."""
    img = pic.find(HC + "img")
    out: dict = {}
    if img is not None:
        out["bright"] = max(-100, min(100, int(_flt(img, "bright"))))
        out["contrast"] = max(-100, min(100, int(_flt(img, "contrast"))))
        eff = img.get("effect", "REAL_PIC")
        out["effect"] = eff if eff in EFFECTS else "REAL_PIC"
        out["alpha"] = max(0, min(100, alpha_pct(int(_flt(img, "alpha")))))
    fx = fx_from_hwpx(pic.find(HP + "effects"))
    if fx is not None:
        out["fx"] = fx
    return out


def parse_hwp5(data: bytes) -> tuple[dict, list[tuple[str, int, int]] | None]:
    """(model fields, the byte span (kind, start, end) of every effect block, or None when unreadable) of a
    SHAPE_COMPONENT_PICTURE record."""
    out: dict = {}
    width = struct.unpack_from("<i", data, 4)[0] if len(data) >= 8 else 0
    contrast, bright, effect = struct.unpack_from("<bbB", data, 68)  # contrast first [관찰: 한글 viewer]
    out["bright"], out["contrast"], out["effect"] = bright, contrast, effect_name(effect)
    out["alpha"] = alpha_pct(data[73]) if width == 0 and len(data) > 73 else None
    spans: list[tuple[str, int, int]] = []
    if len(data) < POSITION_OFFSET + 4:
        out["fx"] = {}
        return out, spans
    (flags,) = struct.unpack_from("<I", data, POSITION_OFFSET)
    pos = POSITION_OFFSET + 4
    fx: dict = {}
    try:
        for bit, kind in enumerate(FX_KINDS):
            if not flags >> bit & 1:
                continue
            start = pos
            if kind == "shadow":
                style, alpha, radius, direction, distance, align = struct.unpack_from("<iffffi", data, pos)
                skx, sky, scx, scy, rot = struct.unpack_from("<ffffi", data, pos + 24)
                pos += 44
                color, pos = _color_block(data, pos)
                fx[kind] = {"style": "INSIDE" if style else "OUTSIDE", "alpha": _clean(alpha), "radius": _clean(radius),
                            "direction": _clean(direction), "distance": _clean(distance), "align": ALIGN_STYLES[align],
                            "skew": [_clean(skx), _clean(sky)], "scale": [_clean(scx), _clean(scy)], "rot": rot, "color": color}
            elif kind == "glow":
                alpha, radius = struct.unpack_from("<ff", data, pos)
                color, pos = _color_block(data, pos + 8)
                fx[kind] = {"alpha": _clean(alpha), "radius": _clean(radius), "color": color}
            elif kind == "softEdge":
                (radius,) = struct.unpack_from("<f", data, pos)
                pos += 4
                fx[kind] = {"radius": _clean(radius)}
            else:
                align, radius, direction, distance, skx, sky, scx, scy, rot, a0, p0, a1, p1, fade = struct.unpack_from("<ifffffffifffff", data, pos)
                pos += 56
                fx[kind] = {"align": ALIGN_STYLES[align], "radius": _clean(radius), "direction": _clean(direction),
                            "distance": _clean(distance), "skew": [_clean(skx), _clean(sky)], "scale": [_clean(scx), _clean(scy)],
                            "rot": rot, "alphaStart": _clean(a0), "alphaEnd": _clean(a1), "posStart": _clean(p0),
                            "posEnd": _clean(p1), "fade": _clean(fade)}
            spans.append((kind, start, pos))
    except (struct.error, IndexError, ValueError):
        return out, None
    out["fx"] = fx
    return out, spans


def _color_block(data: bytes, pos: int) -> tuple[dict, int]:
    kind, rgb, count = struct.unpack_from("<iII", data, pos)
    if kind != 0 or count > 32:
        raise ValueError("unsupported effect color")
    pos += 12
    mods = []
    for _ in range(count):
        t, v = struct.unpack_from("<if", data, pos)
        pos += 8
        if not 500 <= t < 500 + len(COLOR_EFFECTS):
            raise ValueError("unknown color effect")
        mods.append([COLOR_EFFECTS[t - 500], _clean(v)])
    return {"rgb": [rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255], "mods": mods}, pos


def hwp5_block(kind: str, v: dict) -> bytes:
    """The bytes of one effect block as the HWPX→HWP writer makes them."""
    wrapper = ET.Element(HP + "effects")
    wrapper.append(fx_to_hwpx(kind, v))
    return SectionWriter.picture_effects(wrapper)[4:]


def hwp5_apply(data: bytes, ch: dict) -> bytes:
    """The picture record with the changed adjustments (``ch["adj"]``) and effect kinds (``ch["fx"]``) written."""
    d = bytearray(data)
    adj = ch.get("adj", {})
    if "bright" in adj:
        struct.pack_into("<b", d, 69, adj["bright"])
    if "contrast" in adj:
        struct.pack_into("<b", d, 68, adj["contrast"])
    if "effect" in adj:
        d[70] = EFFECTS.index(adj["effect"])
    if "alpha" in adj:
        if struct.unpack_from("<i", d, 4)[0] != 0:
            raise EditError("a picture with a border cannot be made transparent in an HWP 5.0 file")
        d[73] = alpha_raw(adj["alpha"])
    fx = ch.get("fx")
    if fx:
        parsed, spans = parse_hwp5(bytes(d))
        if spans is None:
            raise EditError("the picture effects of this file cannot be changed")
        blocks = {k: bytes(d[s:e]) for k, s, e in spans}
        if len(d) < POSITION_OFFSET + 4:
            raise EditError("the picture record has no effects field")
        end = spans[-1][2] if spans else POSITION_OFFSET + 4
        tail = bytes(d[end:])
        for kind, value in fx.items():
            if value is None:
                blocks.pop(kind, None)
            else:
                blocks[kind] = hwp5_block(kind, value)
        flags = sum(1 << i for i, k in enumerate(FX_KINDS) if k in blocks)
        body = struct.pack("<I", flags) + b"".join(blocks[k] for k in FX_KINDS if k in blocks)
        return bytes(d[:POSITION_OFFSET]) + body + tail
    return bytes(d)


# -- snapshot / changes ----------------------------------------------------------------------------------------

DEFAULT = {"bright": 0, "contrast": 0, "effect": "REAL_PIC", "alpha": 0, "fx": {}}


def snapshot(it: dict) -> dict:
    """What may change on a known picture, as exported (compared with the editor's copy when saving)."""
    return {"bright": it.get("bright"), "contrast": it.get("contrast"), "effect": it.get("effect"),
            "alpha": it.get("alpha"), "fx": copy.deepcopy(it.get("fx"))}


def changes(base: dict, it: dict) -> dict:
    """{"adj": {key: value}, "fx": {kind: value | None}} of the parts that differ from ``base`` (checked)."""
    now = snapshot(it)
    out: dict = {}
    adj = {}
    for key in ("bright", "contrast", "effect", "alpha"):
        if now[key] is not None and now[key] != base.get(key):
            adj[key] = _check_adj(key, now[key])
    if adj:
        out["adj"] = adj
    if now["fx"] is not None and base.get("fx") is not None and now["fx"] != base["fx"]:
        if not isinstance(now["fx"], dict) or set(now["fx"]) - set(FX_KINDS):
            raise EditError("bad picture effects")
        fx = {}
        for kind in FX_KINDS:
            a, b = now["fx"].get(kind), base["fx"].get(kind)
            if a != b:
                fx[kind] = None if a is None else _check_fx(kind, a)
        if fx:
            out["fx"] = fx
    return out


def _is_num(v: object, lo: float, hi: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi


def _check_adj(key: str, v: object) -> object:
    if key in ("bright", "contrast"):
        if not (isinstance(v, int) and not isinstance(v, bool) and -100 <= v <= 100):
            raise EditError(f"bad picture {key}: {v!r}")
    elif key == "effect":
        if v not in EFFECTS:
            raise EditError(f"bad picture effect: {v!r}")
    elif not (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100):
        raise EditError(f"bad picture transparency: {v!r}")
    return v


def _check_pair(v: object, lo: float, hi: float, what: str) -> list:
    if not (isinstance(v, (list, tuple)) and len(v) == 2 and all(_is_num(x, lo, hi) for x in v)):
        raise EditError(f"bad {what}")
    return list(v)


def _check_color(v: object) -> dict:
    if not isinstance(v, dict) or not (isinstance(v.get("rgb"), list) and len(v["rgb"]) == 3
                                       and all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 255 for x in v["rgb"])):
        raise EditError("bad effect color")
    mods = v.get("mods", [])
    if not (isinstance(mods, list) and len(mods) <= 8 and all(
            isinstance(m, list) and len(m) == 2 and m[0] in COLOR_EFFECTS and _is_num(m[1], -1e4, 1e4) for m in mods)):
        raise EditError("bad effect color changes")
    return {"rgb": list(v["rgb"]), "mods": [list(m) for m in mods]}


def _check_fx(kind: str, v: object) -> dict:
    if not isinstance(v, dict):
        raise EditError(f"bad {kind} effect")
    big = 100000
    if kind == "softEdge":
        if not _is_num(v.get("radius"), 0, big):
            raise EditError("bad soft edge radius")
        return {"radius": v["radius"]}
    if kind == "glow":
        if not (_is_num(v.get("alpha"), 0, 1) and _is_num(v.get("radius"), 0, big)):
            raise EditError("bad glow")
        return {"alpha": v["alpha"], "radius": v["radius"], "color": _check_color(v.get("color"))}
    common = (_is_num(v.get("radius"), 0, big) and _is_num(v.get("direction"), -360, 720) and _is_num(v.get("distance"), 0, big)
              and v.get("align") in ALIGN_STYLES and isinstance(v.get("rot"), int) and not isinstance(v.get("rot"), bool)
              and 0 <= v["rot"] <= 16)
    skew, scale = _check_pair(v.get("skew"), -89, 89, "skew"), _check_pair(v.get("scale"), -100, 100, "scale")
    if kind == "shadow":
        if not (common and _is_num(v.get("alpha"), 0, 1) and v.get("style") in ("OUTSIDE", "INSIDE")):
            raise EditError("bad shadow")
        return {"style": v["style"], "alpha": v["alpha"], "radius": v["radius"], "direction": v["direction"],
                "distance": v["distance"], "align": v["align"], "skew": skew, "scale": scale, "rot": v["rot"],
                "color": _check_color(v.get("color"))}
    if not (common and all(_is_num(v.get(k), 0, 1) for k in ("alphaStart", "alphaEnd", "posStart", "posEnd"))
            and _is_num(v.get("fade"), -360, 720)):
        raise EditError("bad reflection")
    return {"align": v["align"], "radius": v["radius"], "direction": v["direction"], "distance": v["distance"],
            "skew": skew, "scale": scale, "rot": v["rot"], "alphaStart": v["alphaStart"], "alphaEnd": v["alphaEnd"],
            "posStart": v["posStart"], "posEnd": v["posEnd"], "fade": v["fade"]}


def hwpx_apply(pic: ET.Element, ch: dict) -> None:
    """Write the changed adjustments and effect kinds into an ``hp:pic``."""
    adj = ch.get("adj")
    if adj:
        img = pic.find(HC + "img")
        if img is None:
            raise EditError("the picture has no image element")
        for k, v in adj.items():
            img.set(k, str(alpha_raw(v)) if k == "alpha" else str(v))
    fx = ch.get("fx")
    if fx:
        effects = pic.find(HP + "effects")
        if effects is None:
            effects = ET.Element(HP + "effects")
            img = pic.find(HC + "img")
            kids = list(pic)
            pic.insert(kids.index(img) + 1 if img in kids else len(kids), effects)
        for kind, value in fx.items():
            for old in effects.findall(HP + kind):
                effects.remove(old)
            if value is None:
                continue
            new = fx_to_hwpx(kind, value)
            # keep 한글's order: shadow, glow, softEdge, reflection
            after = [i for i, c in enumerate(list(effects)) if c.tag.split("}")[-1] in FX_KINDS[: FX_KINDS.index(kind)]]
            effects.insert(after[-1] + 1 if after else 0, new)
