"""Shared pieces of the document model sent to the browser editor.

The model is plain JSON, the same for HWPX and HWP 5.0 documents:

    {"format": "hwpx" | "hwp", "name": ..., "charShapes": [...], "paraShapes": [...],
     "borderFills": {id: ...}, "numberings": {id: ...}, "bullets": {id: ...}, "styles": [...],
     "sections": [{"key", "page", "tabStop", "outline", "pageStart", "paragraphs": [...]}]}

A paragraph is ``{"key", "ps", "st", "pageBreak", "columnBreak", "ecs", "items"}``
(a paragraph made in the editor has no key but a ``"tmp"`` id; after saving,
the adapter's ``created`` maps that id to the new key);
``items`` are text runs ``{"t": text, "cs": charShape}`` and controls
``{"c": key, "cs": charShape, "kind": ...}``. Controls that hold paragraph
lists (table cells, headers, notes) carry ``"lists": [{"key", "paragraphs", ...}]``.
Special characters inside text: tab "\\t", line break "\\n", non-breaking space
U+00A0, fixed-width space U+2007, hyphen U+00AD.

A paragraph that still has its stored line layout also carries ``"lines"``: one
``{"start", "vpos", "height", "textHeight", "baseline", "spacing", "x", "width", "flags"}``
per stored line segment (``start`` as a model offset, the rest in HWPUNIT). It is read-only
display information: not part of ``shallow()`` and never sent back. Control items
``kind == "cold"`` carry ``"cols"`` (the column definition: ``count``, ``type``, ``layout``,
``same``, ``gap``, ``widths``, ``gaps``, ``line``).

Keys name the original objects (paragraph elements or records) so that saving
writes back only what changed and moves controls instead of re-creating them.
"""

from __future__ import annotations

import copy
import itertools
from typing import Any

NUM_FORMATS = ["DIGIT", "CIRCLED_DIGIT", "ROMAN_CAPITAL", "ROMAN_SMALL", "LATIN_CAPITAL", "LATIN_SMALL",
               "CIRCLED_LATIN_CAPITAL", "CIRCLED_LATIN_SMALL", "HANGUL_SYLLABLE", "CIRCLED_HANGUL_SYLLABLE",
               "HANGUL_JAMO", "CIRCLED_HANGUL_JAMO", "HANGUL_PHONETIC", "IDEOGRAPH", "CIRCLED_IDEOGRAPH",
               "DECAGON_CIRCLE", "DECAGON_CIRCLE_HANJA"]
ALIGNS = ["JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE"]
LINE_TYPES = ["PERCENT", "FIXED", "BETWEEN_LINES", "AT_LEAST"]
HEADINGS = ["NONE", "OUTLINE", "NUMBER", "BULLET"]
LANGS = ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]
BORDER_TYPES = ["NONE", "SOLID", "DASH", "DOT", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE",
                "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLE_WAVE",
                "THICK_3D", "THICK_3D_REVERS", "3D", "3D_REVERS"]
BORDER_WIDTHS = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
PAGE_NUMBER_POSITIONS = ["NONE", "TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_CENTER",
                         "BOTTOM_RIGHT", "OUTSIDE_TOP", "OUTSIDE_BOTTOM", "INSIDE_TOP", "INSIDE_BOTTOM"]
AUTO_NUMBER_TYPES = ["PAGE", "FOOTNOTE", "ENDNOTE", "PICTURE", "TABLE", "EQUATION"]

#: Controls that the editor never deletes with text (section/column definitions,
#: headers and footers, page numbering). They stay in their paragraph.
STICKY = {"secd", "cold", "header", "footer", "pageNum", "pageHiding", "newNum"}


class EditError(ValueError):
    """The edited model cannot be applied to the document."""


class Registry:
    """Stable keys for the objects behind the model (kept for the whole session)."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._counter = itertools.count(1)
        self._by_id: dict[int, str] = {}
        self.objects: dict[str, Any] = {}

    def key(self, obj: Any) -> str:
        k = self._by_id.get(id(obj))
        if k is None:
            k = f"{self._prefix}{next(self._counter)}"
            self._by_id[id(obj)] = k
            self.objects[k] = obj  # keeps the object alive, so ids are never reused
        return k

    def get(self, key: str) -> Any:
        try:
            return self.objects[key]
        except KeyError:
            raise EditError(f"unknown object {key!r}") from None


def color_hex(value: int | None) -> str | None:
    """COLORREF (0x00BBGGRR) → "#RRGGBB"; 0xFFFFFFFF (none) → None."""
    if value is None or value == 0xFFFFFFFF or value >> 24:
        return None
    return "#%02X%02X%02X" % (value & 0xFF, value >> 8 & 0xFF, value >> 16 & 0xFF)


PARAGRAPH_FIELDS = ("ps", "st", "pageBreak", "columnBreak", "ecs")


def shallow(paragraph: dict) -> dict:
    """What the paragraph's own record/XML holds: its fields and items, not the
    paragraph lists of its controls (nor anything else the editor attaches)."""
    out = {k: paragraph.get(k) for k in PARAGRAPH_FIELDS}
    out["items"] = [{"c": it["c"], "cs": it["cs"]} if "c" in it else {"t": it["t"], "cs": it["cs"]}
                    for it in paragraph["items"]]
    return out


def line_list(segs: list[tuple], offsets: dict[int, int]) -> list[dict] | None:
    """Stored line segments as model lines, or None when they cannot be trusted.

    ``segs`` are (start, vpos, height, textHeight, baseline, spacing, x, width, flags)
    with ``start`` counted like the file counts text (an extended control or tab
    takes 8 positions); ``offsets`` maps each such position that begins an item (and
    the paragraph end) to its model offset. Segments written by this library's
    writers (width 0: a placeholder that 한글 lays out again) are not trusted.
    """
    if not segs:
        return None
    ordered = sorted(offsets)
    out: list[dict] = []
    last = -1
    for k, (start, vpos, height, text_h, base, spacing, x, width, flags) in enumerate(segs):
        if width <= 0 or height <= 0 or (k == 0 and start != 0):
            return None
        at = offsets.get(start)
        if at is None:
            nxt = next((w for w in ordered if w >= start), None)
            if nxt is None:
                return None
            at = offsets[nxt]
        if at <= last:
            return None
        last = at
        out.append({"start": at, "vpos": vpos, "height": height, "textHeight": text_h, "baseline": base,
                    "spacing": spacing, "x": x, "width": width, "flags": flags})
    return out


def merged_items(items: list[dict]) -> list[dict]:
    """Join neighbouring text runs of the same shape; drop empty ones."""
    out: list[dict] = []
    for it in items:
        if "t" in it:
            if not it["t"]:
                continue
            if out and "t" in out[-1] and out[-1]["cs"] == it["cs"]:
                out[-1] = {"t": out[-1]["t"] + it["t"], "cs": it["cs"]}
                continue
        out.append(it)
    return out


def check_unique_keys(model: dict) -> None:
    """A control or paragraph key may appear once (it names one object)."""
    seen: set[str] = set()

    def visit_list(paragraphs: list[dict]) -> None:
        for p in paragraphs:
            if p.get("key"):
                if p["key"] in seen:
                    raise EditError(f"paragraph {p['key']} appears twice")
                seen.add(p["key"])
            for it in p["items"]:
                if "c" in it:
                    if it["c"] in seen:
                        raise EditError(f"control {it['c']} appears twice")
                    seen.add(it["c"])
                    for lst in it.get("lists", ()):
                        visit_list(lst["paragraphs"])

    for sec in model["sections"]:
        visit_list(sec["paragraphs"])


# -- character and paragraph shapes made in the editor ------------------------
#
# The editor never changes an existing shape. A formatting command derives a
# new one: the client appends {**base shape, **changes, "base": base id} to
# "charShapes"/"paraShapes", so ids stay stable for the whole session. On
# saving, every entry past the document's own shapes is added in order (same
# ids): a copy of its base with the changed fields set.

UNDERLINES = ("NONE", "BOTTOM", "CENTER", "TOP")
CHAR_EDITABLE = ("faces", "size", "bold", "italic", "underline", "underlineColor", "strike", "strikeColor",
                 "color", "shade", "sup", "sub", "ratio", "spacing")
PARA_EDITABLE = ("align", "left", "right", "indent", "before", "after", "lineType", "lineValue")


def _is_color(value: Any) -> bool:
    return (isinstance(value, str) and len(value) == 7 and value[0] == "#"
            and all(c in "0123456789abcdefABCDEF" for c in value[1:]))


def _per_lang(value: Any, low: int, high: int) -> bool:
    return (isinstance(value, list) and len(value) == 7
            and all(isinstance(v, int) and not isinstance(v, bool) and low <= v <= high for v in value))


def _int_in(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


_CHAR_CHECKS = {
    "faces": lambda v: isinstance(v, list) and len(v) == 7 and all(isinstance(f, str) and 0 < len(f) <= 64 for f in v),
    "size": lambda v: _int_in(v, 100, 409600),
    "bold": lambda v: isinstance(v, bool), "italic": lambda v: isinstance(v, bool),
    "sup": lambda v: isinstance(v, bool), "sub": lambda v: isinstance(v, bool),
    "strike": lambda v: isinstance(v, bool),
    "underline": lambda v: v in UNDERLINES,
    "underlineColor": _is_color, "strikeColor": _is_color, "color": _is_color,
    "shade": lambda v: v is None or _is_color(v),
    "ratio": lambda v: _per_lang(v, 50, 200), "spacing": lambda v: _per_lang(v, -50, 50),
}
_PARA_CHECKS = {
    "align": lambda v: v in ALIGNS,
    "left": lambda v: _int_in(v, -1000000, 1000000), "right": lambda v: _int_in(v, -1000000, 1000000),
    "indent": lambda v: _int_in(v, -1000000, 1000000),
    "before": lambda v: _int_in(v, -1000000, 1000000), "after": lambda v: _int_in(v, -1000000, 1000000),
    "lineType": lambda v: v in LINE_TYPES, "lineValue": lambda v: _int_in(v, 0, 1000000),
}


def new_shapes(entries: Any, count: int, kind: str) -> list[tuple[int, int, dict]]:
    """(id, base id, changed fields) of the shapes the editor added past
    ``count``, checked. ``kind`` is "char" or "para"."""
    editable, checks = (CHAR_EDITABLE, _CHAR_CHECKS) if kind == "char" else (PARA_EDITABLE, _PARA_CHECKS)
    if entries is None:
        return []
    if not isinstance(entries, list) or len(entries) < count:
        raise EditError(f"the {kind} shape table is shorter than the document's")
    out = []
    for i in range(count, len(entries)):
        e = entries[i]
        base = e.get("base") if isinstance(e, dict) else None
        if not _int_in(base, 0, i - 1) or not isinstance(entries[base], dict) or entries[base].get("gap"):
            raise EditError(f"new {kind} shape {i} has no base shape")
        old = entries[base]
        changes = {}
        for k, v in e.items():
            if k in ("id", "base", "gap") or v == old.get(k):
                continue
            if k not in editable:
                raise EditError(f"{kind} shape field {k!r} cannot be changed")
            if not checks[k](v):
                raise EditError(f"bad value for {kind} shape field {k!r}: {v!r}")
            changes[k] = v
        if "lineType" in changes:  # a value only means something with its type
            changes["lineValue"] = e.get("lineValue", old.get("lineValue"))
        out.append((i, base, changes))
    return out


def snapshot(value: Any) -> Any:
    return copy.deepcopy(value)
