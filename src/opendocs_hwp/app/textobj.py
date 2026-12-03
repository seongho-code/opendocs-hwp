"""덧말 (ruby text) and 글자 겹치기 (compose characters) in the editor, shared by the HWPX and HWP 5.0 adapters.

Both are small inline objects whose content lives in the control itself, not in the paragraph text. The model
item is ``{"kind": "dutmal" | "compose", "inline": true, ...}`` plus one field::

    "dutmal":  {"main": "본말", "sub": "덧말", "pos": "TOP" | "BOTTOM" | "CENTER",
                "align": "CENTER" (JUSTIFY LEFT RIGHT CENTER DISTRIBUTE DISTRIBUTE_SPACE),
                "ratio": 0..200 (덧말 size in percent of the 본말; 0 = the file's default [관찰: 한글 writes 0]),
                "option": int, "style": int}
    "compose": {"text": "①", "frame": "CHAR" | "SHAPE_CIRCLE" | ... , "spread": false (펼침) / true,
                "size": -128..127 (the stored inner size step, 한글's default -3), "prs": [char shape ids]}

``prs`` is optional on a new compose item (the server writes the item's own character shape followed by nine
0xFFFFFFFF as 한글 does [관찰: basic_글자겹침.hwp, count 10]). A new item follows the new-control protocol
(``tmp``, ``cs``, ``kind``, ``inline: true``); a known one may change only these fields. Only what differs from the
exported value is written back and checked, so an unchanged control keeps the file byte for byte.

Files: HWPX ``hp:dutmal posType szRatio option styleIDRef align`` with ``hp:mainText`` / ``hp:subText`` and
``hp:compose circleType charSz composeType composeText charPrCnt`` with ``hp:charPr prIDRef``; HWP 5.0 ``tdut``
(spec table 151) and ``tcps`` (table 150) CTRL_HEADERs [스펙]. What the numbers mean visually (inner size step,
the 겹침 vs 펼침 drawing) is [추정]; the editor draws them its own way (js/textobj.js).
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

from ..hwpx import namespaces as ns
from .common import EditError

HP = "{%s}" % ns.HP

FRAMES = ("CHAR", "SHAPE_CIRCLE", "SHAPE_REVERSAL_CIRCLE", "SHAPE_RECTANGLE", "SHAPE_REVERSAL_RECTANGLE",
          "SHAPE_TRIANGLE", "SHAPE_REVERSAL_TIRANGLE", "SHAPE_RHOMBUS", "SHAPE_REVERSAL_RHOMBUS")
POSITIONS = ("TOP", "BOTTOM", "CENTER")
ALIGNS = ("JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE")
TEXT_MAX = 200
COMPOSE_MAX = 10  # one character per stored character shape slot
NONE_ID = 0xFFFFFFFF
DUTMAL_FIELDS = ("main", "sub", "pos", "align", "ratio", "option", "style")
COMPOSE_FIELDS = ("text", "frame", "spread", "size", "prs")


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _text_ok(v: object, low: int, high: int) -> bool:
    if not isinstance(v, str) or not low <= len(v) <= high:
        return False
    return all(ord(c) >= 32 and ord(c) != 127 and not 0xD800 <= ord(c) <= 0xDFFF and ord(c) not in (0xFFFE, 0xFFFF)
               for c in v)


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------


def check_dutmal(d: object) -> dict:
    """The normalized ``dutmal`` fields of an item, or EditError."""
    if not isinstance(d, dict):
        raise EditError("a dutmal needs its dutmal fields")
    for k in ("main", "sub"):
        if not _text_ok(d.get(k), 1, TEXT_MAX):
            raise EditError(f"bad dutmal {k} text")
    if d.get("pos", "TOP") not in POSITIONS:
        raise EditError(f"bad dutmal position: {d.get('pos')!r}")
    if d.get("align", "CENTER") not in ALIGNS:
        raise EditError(f"bad dutmal alignment: {d.get('align')!r}")
    ratio = d.get("ratio", 0)
    if not (_is_int(ratio) and 0 <= ratio <= 200):
        raise EditError(f"bad dutmal size ratio: {ratio!r}")
    for k in ("option", "style"):
        v = d.get(k, 0)
        if not (_is_int(v) and 0 <= v <= 0xFFFF):
            raise EditError(f"bad dutmal {k}: {v!r}")
    return {"main": d["main"], "sub": d["sub"], "pos": d.get("pos", "TOP"), "align": d.get("align", "CENTER"),
            "ratio": ratio, "option": d.get("option", 0), "style": d.get("style", 0)}


def check_compose(c: object, cs: object = 0) -> dict:
    """The normalized ``compose`` fields of an item, or EditError."""
    if not isinstance(c, dict):
        raise EditError("a compose item needs its compose fields")
    if not _text_ok(c.get("text"), 1, COMPOSE_MAX):
        raise EditError(f"bad compose text (1-{COMPOSE_MAX} characters)")
    if c.get("frame", "CHAR") not in FRAMES:
        raise EditError(f"bad compose frame: {c.get('frame')!r}")
    if not isinstance(c.get("spread", False), bool):
        raise EditError("compose spread must be true or false")
    size = c.get("size", -3)
    if not (_is_int(size) and -128 <= size <= 127):
        raise EditError(f"bad compose size: {size!r}")
    prs = c.get("prs")
    if prs is None:
        prs = [cs if _is_int(cs) else 0] + [NONE_ID] * (COMPOSE_MAX - 1)
    if not (isinstance(prs, list) and 1 <= len(prs) <= 255 and all(_is_int(v) and 0 <= v <= NONE_ID for v in prs)):
        raise EditError("bad compose character shapes")
    return {"text": c["text"], "frame": c.get("frame", "CHAR"), "spread": c.get("spread", False), "size": size,
            "prs": list(prs)}


def check_new(it: dict) -> dict:
    if it.get("inline") is not True:
        raise EditError("a dutmal or compose item is inserted as a character")
    if it["kind"] == "dutmal":
        return check_dutmal(it.get("dutmal"))
    return check_compose(it.get("compose"), it.get("cs"))


def snapshot(it: dict) -> tuple:
    """What may change on a known control, as exported."""
    if it.get("kind") == "dutmal":
        d = it.get("dutmal")
        if not isinstance(d, dict):
            raise EditError("a dutmal needs its dutmal fields")
        return tuple(d.get(k) for k in DUTMAL_FIELDS)
    c = it.get("compose")
    if not isinstance(c, dict):
        raise EditError("a compose item needs its compose fields")
    return tuple(tuple(c[k]) if isinstance(c.get(k), list) else c.get(k) for k in COMPOSE_FIELDS)


def changes(base: tuple, it: dict) -> dict | None:
    """The checked new fields when the editor changed the control, else None."""
    if snapshot(it) == base:
        return None
    return check_dutmal(it.get("dutmal")) if it["kind"] == "dutmal" else check_compose(it.get("compose"), it.get("cs"))


# ---------------------------------------------------------------------------
# HWPX
# ---------------------------------------------------------------------------


def _int(v: str | None, default: int = 0) -> int:
    try:
        return int(v) if v not in (None, "") else default
    except ValueError:
        return default


def export_dutmal_hwpx(el: ET.Element) -> dict:
    main, sub = el.find(HP + "mainText"), el.find(HP + "subText")
    return {"main": (main.text or "") if main is not None else "", "sub": (sub.text or "") if sub is not None else "",
            "pos": el.get("posType", "TOP"), "align": el.get("align", "CENTER"), "ratio": _int(el.get("szRatio")),
            "option": _int(el.get("option")), "style": _int(el.get("styleIDRef"))}


def export_compose_hwpx(el: ET.Element) -> dict:
    return {"text": el.get("composeText", ""), "frame": el.get("circleType", "CHAR"),
            "spread": el.get("composeType") == "SPREAD", "size": _int(el.get("charSz"), -3),
            "prs": [_int(c.get("prIDRef"), NONE_ID) for c in el.findall(HP + "charPr")]}


def _set_text(parent: ET.Element, tag: str, text: str) -> None:
    el = parent.find(HP + tag)
    if el is None:
        el = ET.SubElement(parent, HP + tag)
    el.text = text


def hwpx_apply_dutmal(el: ET.Element, d: dict) -> None:
    el.set("posType", d["pos"])
    el.set("szRatio", str(d["ratio"]))
    el.set("option", str(d["option"]))
    el.set("styleIDRef", str(d["style"]))
    el.set("align", d["align"])
    _set_text(el, "mainText", d["main"])
    _set_text(el, "subText", d["sub"])


def hwpx_apply_compose(el: ET.Element, c: dict) -> None:
    el.set("circleType", c["frame"])
    el.set("charSz", str(c["size"]))
    el.set("composeType", "SPREAD" if c["spread"] else "OVERLAP")
    el.set("composeText", c["text"])
    el.set("charPrCnt", str(len(c["prs"])))
    for old in el.findall(HP + "charPr"):
        el.remove(old)
    for ref in c["prs"]:
        ET.SubElement(el, HP + "charPr", {"prIDRef": str(ref)})


def hwpx_build(kind: str, f: dict) -> ET.Element:
    el = ET.Element(HP + kind)
    if kind == "dutmal":
        hwpx_apply_dutmal(el, f)
    else:
        hwpx_apply_compose(el, f)
    return el


# ---------------------------------------------------------------------------
# HWP 5.0 (the data after the control id)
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


def parse_dutmal(data: bytes) -> dict | None:
    """``dutmal`` fields from a ``tdut`` CTRL_HEADER (with its 4-byte id), or None when it is not readable."""
    try:
        main, pos = _wstr_read(data, 4)
        sub, pos = _wstr_read(data, pos)
        p, ratio, option, style, align = struct.unpack_from("<5I", data, pos)
    except struct.error:
        return None
    if p >= len(POSITIONS) or align >= len(ALIGNS):
        return None
    return {"main": main, "sub": sub, "pos": POSITIONS[p], "align": ALIGNS[align], "ratio": ratio, "option": option,
            "style": style}


def dutmal_data(d: dict, old: bytes | None = None) -> bytes:
    """A ``tdut`` CTRL_HEADER for ``d``; anything after the known fields is kept from the old record."""
    tail = b""
    if old:
        try:
            _, pos = _wstr_read(old, 4)
            _, pos = _wstr_read(old, pos)
            tail = old[pos + 20:]
        except struct.error:
            tail = b""
    return (b"tudt" + _wstr_pack(d["main"]) + _wstr_pack(d["sub"])
            + struct.pack("<5I", POSITIONS.index(d["pos"]), d["ratio"], d["option"], d["style"], ALIGNS.index(d["align"]))
            + tail)


def parse_compose(data: bytes) -> dict | None:
    try:
        text, pos = _wstr_read(data, 4)
        frame, size, spread, count = struct.unpack_from("<BbBB", data, pos)
        pos += 4
        prs = list(struct.unpack_from(f"<{count}I", data, pos)) if count else []
    except struct.error:
        return None
    if frame >= len(FRAMES):
        return None
    return {"text": text, "frame": FRAMES[frame], "spread": bool(spread), "size": size, "prs": prs}


def compose_data(c: dict, old: bytes | None = None) -> bytes:
    return (b"spct" + _wstr_pack(c["text"]) + struct.pack("<BbBB", FRAMES.index(c["frame"]), c["size"],
                                                           1 if c["spread"] else 0, len(c["prs"]))
            + b"".join(struct.pack("<I", v) for v in c["prs"]))
