"""Numbering and bullet definitions made or edited in the editor (문단 번호 / 개요 번호 / 글머리표 모양).

Client model (``model["numberings"]`` / ``model["bullets"]``, id → definition, JSON turns the ids into strings)::

    numbering {"id", "start", "levels": [level, ...]}                      (1..10 levels)
    level     {"level", "start", "align", "numFormat", "format" ("^1." style), "textOffset", "textOffsetPercent",
               "autoIndent", "widthAdjust", "useInstWidth", "charShape" (id or None)}
    bullet    {"id", "char", "checkedChar" ("" = not checkable), "src" (image bullet: an upload id or the id of an
               image in the document, else None), "align", "textOffset", "textOffsetPercent", "autoIndent",
               "widthAdjust", "useInstWidth", "charShape"}

New ids continue the document's (1-based, like shapes, definitions are never removed). An id the document
already has may be *edited*: the entry is compared with what the document holds now (so a save that changes
nothing changes no byte) and the changed definition is rewritten in place. Every paragraph that uses a definition
follows its edit, as in 한글 (a definition is shared by all paragraphs that point at it). The number of levels of an
existing numbering cannot grow (a client may leave the last ones out). Fields a client leaves out keep their value (an edit) or take the default (a new one).

The adapters (hwpx_model.py, hwp5_model.py) write the result; this module only checks and compares.
"""

from __future__ import annotations

from typing import Any

from .common import NUM_FORMATS, EditError, _int_in

ALIGN3 = ("LEFT", "CENTER", "RIGHT")
MAX_FORMAT = 40
MAX_LEVELS = 10
NO_CHAR_SHAPE = 0xFFFFFFFF

# Field defaults of a new level / a new bullet (한글's own: left aligned, text 50 % of the character size away).
LEVEL_DEFAULTS = {"align": "LEFT", "textOffset": 50, "textOffsetPercent": True, "autoIndent": True, "widthAdjust": 0,
                  "useInstWidth": True, "charShape": None}
BULLET_DEFAULTS = {"checkedChar": "", "src": None, "align": "LEFT", "textOffset": 50, "textOffsetPercent": True,
                   "autoIndent": True, "widthAdjust": 0, "useInstWidth": False, "charShape": None}
LEVEL_KEYS = ("start", "align", "numFormat", "format", "textOffset", "textOffsetPercent", "autoIndent",
              "widthAdjust", "useInstWidth", "charShape")
BULLET_KEYS = ("char", "checkedChar", "src", "align", "textOffset", "textOffsetPercent", "autoIndent", "widthAdjust",
               "useInstWidth", "charShape")


def _bool(v: Any) -> bool:
    return isinstance(v, bool)


def _char_ok(v: Any) -> bool:
    return isinstance(v, str) and len(v) == 1 and 0x20 <= ord(v) <= 0xFFFF and not 0xD800 <= ord(v) <= 0xDFFF


def _head_checks(max_char: int) -> dict:
    return {
        "align": lambda v: v in ALIGN3,
        "textOffsetPercent": _bool, "autoIndent": _bool, "useInstWidth": _bool,
        "textOffset": lambda v: _int_in(v, 0, 32767),
        "widthAdjust": lambda v: _int_in(v, -32768, 32767),
        "charShape": lambda v: v is None or _int_in(v, 0, max_char - 1),
    }


def _level_checks(max_char: int, hwp_formats: bool) -> dict:
    top = 15 if hwp_formats else len(NUM_FORMATS) - 1
    return {**_head_checks(max_char),
            "start": lambda v: _int_in(v, 0, 65535),
            "numFormat": lambda v: v in NUM_FORMATS[:top + 1],
            "format": lambda v: isinstance(v, str) and len(v) <= MAX_FORMAT and "\x00" not in v}


def _bullet_checks(max_char: int) -> dict:
    return {**_head_checks(max_char),
            "char": _char_ok, "checkedChar": lambda v: v == "" or _char_ok(v),
            "src": lambda v: v is None or (isinstance(v, str) and 0 < len(v) <= 64)}


def _merged(entry: dict, base: dict, keys: tuple, defaults: dict | None) -> dict:
    """The fields of ``keys``: the entry's, else the current value (edit) or the default (new)."""
    out = {}
    for k in keys:
        if k in entry:
            out[k] = entry[k]
        elif base is not None and k in base:
            out[k] = base[k]
        elif defaults is not None and k in defaults:
            out[k] = defaults[k]
        else:
            raise EditError(f"missing field {k!r}")
    return out


def _level(h: Any, k: int, base: dict | None, checks: dict) -> dict:
    if not (isinstance(h, dict) and h.get("level") == k + 1):
        raise EditError(f"bad numbering level {k + 1}: {h!r}")
    out = {"level": k + 1, **_merged(h, base, LEVEL_KEYS, LEVEL_DEFAULTS if base is None else None)}
    for key, test in checks.items():
        if not test(out[key]):
            raise EditError(f"bad numbering level {k + 1}: {key} = {out[key]!r}")
    return out


def _same(a: dict, b: dict, keys: tuple) -> bool:
    return all(a.get(k) == b.get(k) for k in keys)


def _unchanged_level(h: Any, cur: dict) -> bool:
    """True when the client sent the document's own level untouched (it need not pass the checks of a new one)."""
    return isinstance(h, dict) and all(h.get(k, cur.get(k)) == cur.get(k) for k in LEVEL_KEYS) and h.get("level") == cur.get("level")


def plan(entries: Any, current: dict[int, dict], kind: str, max_char: int, hwp_formats: bool = False
         ) -> tuple[dict[int, dict], list[dict]]:
    """(edited, added): the definitions of ``kind`` ("numbering" or "bullet") that differ from ``current``
    (id → definition as the adapter read it) and the new ones with ids past the document's highest, checked and
    complete. ``max_char``: how many character shapes the saved document will have (the ones a number or bullet
    may point at). Returns normalized dicts; unchanged definitions appear nowhere."""
    if entries is None:
        return {}, []
    if not isinstance(entries, dict):
        raise EditError(f"bad {kind} table")
    by_id: dict[int, Any] = {}
    for k, e in entries.items():
        if not str(k).isdigit():
            raise EditError(f"bad {kind} id {k!r}")
        by_id[int(k)] = e
    top = max(current, default=0)
    edited: dict[int, dict] = {}
    added: list[dict] = []
    lvl_checks = _level_checks(max_char, hwp_formats)
    b_checks = _bullet_checks(max_char)
    for i in sorted(by_id):
        e = by_id[i]
        if not isinstance(e, dict):
            raise EditError(f"bad {kind} {i}")
        if i in current:
            cur = current[i]
            if kind == "bullet":
                new = {"id": i, **_merged(e, cur, BULLET_KEYS, None)}
                if _same(new, cur, BULLET_KEYS):
                    continue
                for key, test in b_checks.items():
                    if new[key] != cur.get(key) and not test(new[key]):
                        raise EditError(f"bad bullet {i}: {key} = {new[key]!r}")
                edited[i] = new
            else:
                levels = e.get("levels")
                if not isinstance(levels, list) or len(levels) > len(cur["levels"]):
                    raise EditError(f"numbering {i}: the number of levels cannot grow past {len(cur['levels'])}")
                start = e.get("start", cur["start"])
                out_levels = []
                for k, h in enumerate(levels):
                    if _unchanged_level(h, cur["levels"][k]):
                        out_levels.append(cur["levels"][k])
                    else:
                        out_levels.append(_level(h, k, cur["levels"][k], lvl_checks))
                out_levels += cur["levels"][len(out_levels):]  # levels the client left out stay as they are
                if start == cur["start"] and out_levels == cur["levels"]:
                    continue
                if not _int_in(start, 0, 65535):
                    raise EditError(f"bad numbering {i}")
                edited[i] = {"id": i, "start": start, "levels": out_levels}
            continue
        if i != top + len(added) + 1:
            raise EditError(f"new {kind} ids must continue the document's ({top + len(added) + 1}, not {i})")
        if kind == "bullet":
            new = {"id": i, **_merged(e, None, BULLET_KEYS, {**BULLET_DEFAULTS})}
            for key, test in b_checks.items():
                if not test(new[key]):
                    raise EditError(f"bad bullet character {new['char']!r}" if key == "char" else f"bad bullet {i}: {key} = {new[key]!r}")
            added.append(new)
        else:
            levels = e.get("levels")
            if not (isinstance(levels, list) and 1 <= len(levels) <= MAX_LEVELS and _int_in(e.get("start", 1), 0, 65535)):
                raise EditError(f"bad numbering {i}")
            added.append({"id": i, "start": e.get("start", 1),
                          "levels": [_level(h, k, None, lvl_checks) for k, h in enumerate(levels)]})
    return edited, added


# -- the head of a level / a bullet as the formats store it -----------------------------------------------

def head_attr(h: dict, numbering: bool, old: int = 0) -> int:
    """HWP 5.0 paragraph-head attribute (표 40) of the head fields ``h``, over the bits of ``old`` this does not
    own: bits 0-1 align, 2 useInstWidth, 3 autoIndent, 4 offset type (1 = HWPUNIT), 5-8 number format."""
    attr = old & ~0x1FF
    attr |= ALIGN3.index(h["align"]) | (4 if h.get("useInstWidth", numbering) else 0) | (8 if h["autoIndent"] else 0)
    attr |= (0 if h["textOffsetPercent"] else 1) << 4
    if numbering:
        attr |= NUM_FORMATS.index(h["numFormat"]) << 5
    else:
        attr |= (old >> 5 & 0xF) << 5
    return attr
