"""Line ends (arrow heads) of drawing lines: ``line.head`` (the start of the line) and ``line.tail`` (its end) in the
model, each ``{"style", "size", "filled"}``; an end without a head has no key.

HWPX: ``hp:lineShape`` ``headStyle`` / ``tailStyle``, ``headSz`` / ``tailSz``, ``headfill`` / ``tailfill``. HWP 5.0: bits
10-31 of the line attribute [스펙 표 87]. 한글 draws heads from these only, not from the type of a connector [관찰: 한글 뷰어].
The nine sizes are ``hwp5.writer.ARROW_SIZES``; the shapes are the first seven names of ``ARROWS`` (the OWPML list), and
a filled diamond, circle or box is the "empty" name with the fill flag. ``DIAMOND`` / ``CIRCLE`` / ``BOX`` (values 7-9,
read as such from a file) mean the same as their filled ``EMPTY_`` shapes [추정].
"""

from __future__ import annotations

from ..hwp5.writer import ARROW_SIZES, ARROWS
from .common import EditError

ENDS = ("head", "tail")
SHAPES = ARROWS[:7]
_SOLID = {"DIAMOND": "EMPTY_DIAMOND", "CIRCLE": "EMPTY_CIRCLE", "BOX": "EMPTY_BOX"}
MEDIUM = "MEDIUM_MEDIUM"
#: the attribute bits of one end: (shape shift, size shift, fill bit)
_BITS = {"head": (10, 22, 30), "tail": (16, 26, 31)}


def _end(style: str, size: str, filled: bool) -> dict | None:
    if style in _SOLID:
        style, filled = _SOLID[style], True
    if style == "NORMAL" or style not in SHAPES:
        return None
    return {"style": style, "size": size if size in ARROW_SIZES else MEDIUM, "filled": bool(filled)}


def check(line: dict) -> dict:
    """``line`` with its ends checked; an end that is None or NORMAL is left out."""
    out = {k: v for k, v in line.items() if k not in ENDS}
    for end in ENDS:
        v = line.get(end)
        if v is None:
            continue
        if not (isinstance(v, dict) and v.get("style") in SHAPES and v.get("size", MEDIUM) in ARROW_SIZES
                and isinstance(v.get("filled", True), bool)):
            raise EditError(f"bad line end of a shape: {v!r}")
        found = _end(v["style"], v.get("size", MEDIUM), v.get("filled", True))
        if found:
            out[end] = found
    return out


def from_element(ls) -> dict:
    """{"head"?, "tail"?} of an ``hp:lineShape``."""
    out = {}
    for end in ENDS:
        found = _end(ls.get(f"{end}Style", "NORMAL"), ls.get(f"{end}Sz", MEDIUM), ls.get(f"{end}fill", "1") != "0")
        if found:
            out[end] = found
    return out


def from_attr(attr: int) -> dict:
    """{"head"?, "tail"?} of a HWP 5.0 line attribute."""
    out = {}
    for end, (shape, size, fill) in _BITS.items():
        s, z = attr >> shape & 0x3F, attr >> size & 15
        found = _end(ARROWS[s] if s < len(ARROWS) else "NORMAL", ARROW_SIZES[z] if z < len(ARROW_SIZES) else MEDIUM,
                     bool(attr >> fill & 1))
        if found:
            out[end] = found
    return out


def apply_element(ls, line: dict) -> None:
    """Write the ends that differ from the element's; the others keep their attributes as they are."""
    old = from_element(ls)
    for end in ENDS:
        new = line.get(end)
        if new == old.get(end):
            continue
        ls.set(f"{end}Style", new["style"] if new else "NORMAL")
        if new:
            ls.set(f"{end}Sz", new["size"])
            ls.set(f"{end}fill", "1" if new["filled"] else "0")


def apply_attr(attr: int, line: dict) -> int:
    """The line attribute with the ends that differ from it written."""
    old = from_attr(attr)
    for end, (shape, size, fill) in _BITS.items():
        new = line.get(end)
        if new == old.get(end):
            continue
        attr &= ~(0x3F << shape)
        if new:
            attr &= ~(15 << size | 1 << fill)
            attr |= ARROWS.index(new["style"]) << shape | ARROW_SIZES.index(new["size"]) << size | int(new["filled"]) << fill
    return attr & 0xFFFFFFFF


def of_connector(kind: str, line: dict) -> dict:
    """The line of a new connector given without any end: the heads its type names."""
    if any(end in line for end in ENDS):
        return line
    head = {"style": "ARROW", "size": MEDIUM, "filled": True}
    if kind.endswith("BOTH"):
        return {**line, "head": dict(head), "tail": dict(head)}
    return {**line, "tail": head} if kind.endswith("ONEWAY") else line
