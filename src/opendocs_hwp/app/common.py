"""Shared pieces of the document model sent to the browser editor.

The model is plain JSON, the same for HWPX and HWP 5.0 documents:

    {"format": "hwpx" | "hwp", "name": ..., "charShapes": [...], "paraShapes": [...],
     "borderFills": {id: ...}, "numberings": {id: ...}, "bullets": {id: ...}, "styles": [...],
     "sections": [{"key", "page", "grid", "tabStop", "outline", "pageStart", "paragraphs": [...]}]}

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

Click-here fields (``kind == "fieldBegin"``, ``fieldType == "CLICK_HERE"``) also carry
``"dirty"`` (the user has filled the field in), ``"guide"`` and ``"memo"`` (the guide and help text from
the field's command). The editor may change ``dirty`` from false to true and edit ``guide``, ``memo`` and
``name``. Hyperlinks (``fieldType == "HYPERLINK"``) carry ``"target"``, bookmarks (``kind == "bookmark"``) a
``"name"`` and hidden comments (``kind == "comment"``) their paragraph ``"lists"``; the new ones and the
rules for editing these are in app/marks.py. Anything else that differs from the file is refused.

Keys name the original objects (paragraph elements or records) so that saving
writes back only what changed and moves controls instead of re-creating them.

New controls ("new control protocol")
-------------------------------------
A control made in the editor is an item without ``"c"``::

    {"tmp": "<editor id>", "cs": <char shape>, "kind": "table" | ..., <kind fields>,
     "lists": [{"tmp": "<editor id>", ..., "paragraphs": [{"tmp": ..., "ps", "st", "ecs", "items"}]}]}

``kind`` and its fields are the same ones the adapters export for that kind of
control (for a table: ``rows, cols, width, height, inline, pos, outMargin,
inMargin, borderFill, pageBreak, repeatHeader`` and the cells as ``lists`` with
``row, col, rowSpan, colSpan, width, height, margin, borderFill, vAlign,
header``). Every list and paragraph inside carries a ``tmp`` (a paragraph or
list that already has a ``key`` is moved, not created). On saving, the adapter
builds the control in ``_build_control(item)`` (the one place that dispatches on
``kind``; it raises EditError for kinds it cannot build) and ``created`` maps
every tmp (control, list, paragraph) to the key of the object made for it.
The client keeps that map and sends ``c``/``key`` instead of ``tmp`` from then
on; those objects are then ordinary known ones. Paragraphs of known lists may
likewise be new (``tmp``), and a known table may gain cells (lists with a
``tmp`` and no ``key``), lose cells, or change row/column counts and spans: the
adapter compares the table structure with what it exported (``table_struct``)
and rewrites rows and cells only when it differs.

Border fills made in the editor are appended to ``"borderFills"`` as
``{"id", "base", "sides": {left,right,top,bottom,diagonal: {type, width, color}},
"fill": color | None}`` (a copy of ``base`` with those sides and fill) with
consecutive ids after the document's own; saving adds them in order.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from ..hwp5.writer import TEXT_DIRECTIONS
from ..linenames import LineNames

NUM_FORMATS = ["DIGIT", "CIRCLED_DIGIT", "ROMAN_CAPITAL", "ROMAN_SMALL", "LATIN_CAPITAL", "LATIN_SMALL",
               "CIRCLED_LATIN_CAPITAL", "CIRCLED_LATIN_SMALL", "HANGUL_SYLLABLE", "CIRCLED_HANGUL_SYLLABLE",
               "HANGUL_JAMO", "CIRCLED_HANGUL_JAMO", "HANGUL_PHONETIC", "IDEOGRAPH", "CIRCLED_IDEOGRAPH",
               "DECAGON_CIRCLE", "DECAGON_CIRCLE_HANJA"]
ALIGNS = ["JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE"]
LINE_TYPES = ["PERCENT", "FIXED", "BETWEEN_LINES", "AT_LEAST"]
HEADINGS = ["NONE", "OUTLINE", "NUMBER", "BULLET"]
LANGS = ["hangul", "latin", "hanja", "japanese", "other", "symbol", "user"]
BORDER_TYPES = LineNames(["NONE", "SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE",
                "DOUBLE_SLIM", "SLIM_THICK", "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE",
                "THICK_3D", "THICK_3D_REVERS", "3D", "3D_REVERS"])
BORDER_WIDTHS = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
PAGE_NUMBER_POSITIONS = ["NONE", "TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_CENTER",
                         "BOTTOM_RIGHT", "OUTSIDE_TOP", "OUTSIDE_BOTTOM", "INSIDE_TOP", "INSIDE_BOTTOM"]
AUTO_NUMBER_TYPES = ["PAGE", "FOOTNOTE", "ENDNOTE", "PICTURE", "TABLE", "EQUATION"]

#: Controls that the editor never deletes with text (section/column definitions,
#: headers and footers, page numbering). They stay in their paragraph.
STICKY = {"secd", "cold", "header", "footer", "pageNum", "pageHiding", "newNum"}


def field_guide(command: str) -> str:
    """The guide text (``Direction``) in a click-here field's command string, or ""."""
    marker = "Direction:wstring:"
    at = command.find(marker)
    if at < 0:
        return ""
    pos = at + len(marker)
    colon = command.find(":", pos)
    if colon < 0 or not command[pos:colon].isdigit():
        return ""
    return command[colon + 1: colon + 1 + int(command[pos:colon])]


class EditError(ValueError):
    """The edited model cannot be applied to the document."""


class Registry:
    """Stable keys for the objects behind the model (kept for the whole session).

    ``log`` lists the keys handed out during the last export, one entry per call in call order. A document rebuilt
    from the same bytes (after a refused save, see ``Session.save``) exports in the same order, so ``replay`` of
    that list gives its objects the keys the editor already holds."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._next = 1
        self._by_id: dict[int, str] = {}
        self.objects: dict[str, Any] = {}
        self.log: list[str] = []
        self._log: list[str] | None = None  # the log of an export in progress
        self._replay: list[str] | None = None
        self._pos = 0
        self.diverged = False  # a replayed export asked for keys in another order than the one recorded

    def _assign(self, obj: Any, k: str) -> str:
        self._by_id[id(obj)] = k
        self.objects[k] = obj  # keeps the object alive, so ids are never reused
        return k

    def key(self, obj: Any) -> str:
        k = self._by_id.get(id(obj))
        if self._replay is not None:
            want = self._replay[self._pos] if self._pos < len(self._replay) else None
            self._pos += 1
            if k is None and want is not None and want not in self.objects:
                k = self._assign(obj, want)
            elif k != want:
                self.diverged = True
        if k is None:
            k = self._assign(obj, f"{self._prefix}{self._next}")
            self._next += 1
        if self._log is not None:
            self._log.append(k)
        return k

    def begin_export(self) -> None:
        self._log = []

    def end_export(self) -> None:
        self.log, self._log = self._log or [], None

    def replay(self, log: list[str], next_number: int) -> None:
        """Hand out the keys of ``log`` (in that order) to the next export; new keys continue from ``next_number``."""
        self._replay, self._pos, self.diverged = list(log), 0, False
        self._next = max(self._next, next_number)

    def end_replay(self) -> bool:
        """Stop replaying; True when the replayed export asked for exactly the recorded keys."""
        ok = not self.diverged and self._replay is not None and self._pos == len(self._replay)
        self._replay = None
        return ok

    @property
    def next_number(self) -> int:
        return self._next

    def peek(self, obj: Any) -> str | None:
        """The key of ``obj`` if it has one (no key is made)."""
        return self._by_id.get(id(obj))

    def rebind(self, key: str, obj: Any) -> None:
        """``key`` now stands for ``obj`` (an element that was wrapped in another, or unwrapped again)."""
        self._by_id.pop(id(self.objects[key]), None)
        self._assign(obj, key)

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
    out["items"] = [{"c": it["c"], "cs": it["cs"]} if "c" in it else
                    {"new": it.get("tmp"), "cs": it["cs"]} if "t" not in it else {"t": it["t"], "cs": it["cs"]}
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
    """Join neighbouring text runs of the same shape; drop empty ones. (Linear: a paragraph read from a file can have a
    million one-character runs, and joining them two at a time is quadratic.)"""
    out: list[dict] = []
    parts: list[str] = []  # the text of the run that ``out[-1]`` is being joined into

    def close() -> None:
        if len(parts) > 1:
            out[-1] = {"t": "".join(parts), "cs": out[-1]["cs"]}
        parts.clear()

    for it in items:
        if "t" in it:
            if not it["t"]:
                continue
            if out and "t" in out[-1] and out[-1]["cs"] == it["cs"]:
                if not parts:
                    parts.append(out[-1]["t"])
                parts.append(it["t"])
                continue
        close()
        out.append(it)
    close()
    return out


MAX_NESTING = 32


def check_structure(model: Any) -> None:
    """The model is a tree of the right kinds of values: sections hold paragraph lists, paragraphs hold items,
    controls hold lists of paragraphs; ids are strings, shapes are integers. Everything below this is looked at by
    the checks of each kind of control, which may assume this much."""
    def bad(what: str):
        raise EditError(f"bad model: {what}")

    try:  # a lone surrogate (JSON "\ud800") in any string cannot be written to either format
        json.dumps(model, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        bad("a text holds a lone surrogate (an invalid character)")
    except (TypeError, ValueError, RecursionError):
        bad("the model is not plain JSON data")

    def text(value: Any, what: str) -> None:
        if value is not None and not isinstance(value, str):
            bad(f"{what} must be a string")

    def number(value: Any, what: str) -> None:
        if not isinstance(value, int) or isinstance(value, bool):
            bad(f"{what} must be an integer")

    def visit_list(paragraphs: Any, depth: int) -> None:
        if depth > MAX_NESTING:
            bad("lists nested too deeply")
        if not isinstance(paragraphs, list):
            bad("a paragraph list must be a list")
        for p in paragraphs:
            if not isinstance(p, dict):
                bad("a paragraph must be an object")
            text(p.get("key"), "a paragraph key")
            text(p.get("tmp"), "a paragraph tmp id")
            for f in ("ps", "st"):
                number(p.get(f, 0), f"paragraph {f}")
            if "ecs" in p:
                number(p["ecs"], "paragraph ecs")
            if not isinstance(p.get("items"), list):
                bad("paragraph items must be a list")
            for it in p["items"]:
                if not isinstance(it, dict):
                    bad("a paragraph item must be an object")
                number(it.get("cs"), "item cs")
                if "t" in it:
                    if not isinstance(it["t"], str):
                        bad("item text must be a string")
                    continue
                for f in ("c", "tmp", "kind", "from", "begin"):
                    text(it.get(f), f"item {f}")
                if it.get("lists") is not None:
                    if not isinstance(it["lists"], list):
                        bad("item lists must be a list")
                    for lst in it["lists"]:
                        if not isinstance(lst, dict):
                            bad("a list must be an object")
                        text(lst.get("key"), "a list key")
                        text(lst.get("tmp"), "a list tmp id")
                        visit_list(lst.get("paragraphs"), depth + 1)

    if not isinstance(model, dict):
        bad("the model must be an object")
    sections = model.get("sections")
    if not isinstance(sections, list) or not sections:
        bad("sections must be a non-empty list")
    for sec in sections:
        if not isinstance(sec, dict):
            bad("a section must be an object")
        text(sec.get("key"), "a section key")
        text(sec.get("tmp"), "a section tmp id")
        visit_list(sec.get("paragraphs"), 0)
        masters = sec.get("masterPages")
        if masters is not None:
            if not isinstance(masters, list):
                bad("master pages must be a list")
            for mp in masters:
                if not isinstance(mp, dict):
                    bad("a master page must be an object")
                text(mp.get("key"), "a master page key")
                text(mp.get("tmp"), "a master page tmp id")
                visit_list(mp.get("paragraphs"), 0)


def check_unique_keys(model: dict) -> None:
    """A control or paragraph key may appear once (it names one object)."""
    check_structure(model)
    seen: set[str] = set()

    def visit_list(paragraphs: list[dict]) -> None:
        for p in paragraphs:
            if p.get("key"):
                if p["key"] in seen:
                    raise EditError(f"paragraph {p['key']} appears twice")
                seen.add(p["key"])
            for it in p["items"]:
                if "t" in it:
                    continue
                if "c" in it:
                    if it["c"] in seen:
                        raise EditError(f"control {it['c']} appears twice")
                    seen.add(it["c"])
                elif not it.get("tmp") or not it.get("kind"):
                    raise EditError("a new control needs a tmp id and a kind")
                for lst in it.get("lists", ()):
                    if lst.get("key"):
                        if lst["key"] in seen:
                            raise EditError(f"list {lst['key']} appears twice")
                        seen.add(lst["key"])
                    visit_list(lst["paragraphs"])

    for sec in model["sections"]:
        visit_list(sec["paragraphs"])
        mps = sec.get("masterPages") or ()
        if not isinstance(mps, (list, tuple)):
            raise EditError("bad master pages")
        for mp in mps:
            if not isinstance(mp, dict):
                raise EditError("bad master page")
            paras = mp.get("paragraphs") or []
            if not isinstance(paras, list) or not all(
                    isinstance(p, dict) and isinstance(p.get("items"), list) and all(isinstance(i, dict) for i in p["items"])
                    for p in paras):
                raise EditError("bad master page paragraphs")
            if mp.get("key"):
                if mp["key"] in seen:
                    raise EditError(f"master page {mp['key']} appears twice")
                seen.add(mp["key"])
            visit_list(mp.get("paragraphs") or [])


# -- character and paragraph shapes made in the editor ------------------------
#
# The editor never changes an existing shape. A formatting command derives a
# new one: the client appends {**base shape, **changes, "base": base id} to
# "charShapes"/"paraShapes", so ids stay stable for the whole session. On
# saving, every entry past the document's own shapes is added in order (same
# ids): a copy of its base with the changed fields set.

UNDERLINES = ("NONE", "BOTTOM", "CENTER", "TOP")
#: Underline / strikeout shapes (table 25 of the HWP 5.0 spec, 0 = solid).
LINE_SHAPES = LineNames(("SOLID", "DOT", "DASH", "DASH_DOT", "DASH_DOT_DOT", "LONG_DASH", "CIRCLE", "DOUBLE_SLIM", "SLIM_THICK",
               "THICK_SLIM", "SLIM_THICK_SLIM", "WAVE", "DOUBLEWAVE", "THICK_3D", "THICK_3D_REVERS", "3D", "3D_REVERS"))
OUTLINES = ("NONE", "SOLID", "DOT", "THICK", "DASH", "DASH_DOT", "DASH_DOT_DOT")
SHADOWS = ("NONE", "DROP", "CONTINUOUS")
SYM_MARKS = ("NONE", "DOT_ABOVE", "RING_ABOVE", "CARON", "TILDE", "SIDE", "COLON")
BREAK_LATIN = ("KEEP_WORD", "HYPHENATION", "BREAK_WORD")
BREAK_NON_LATIN = ("KEEP_WORD", "BREAK_WORD")
V_ALIGN_PARA = ("BASELINE", "TOP", "CENTER", "BOTTOM")
LINE_WRAPS = ("BREAK", "SQUEEZE", "KEEP")
TAB_TYPES = ("LEFT", "RIGHT", "CENTER", "DECIMAL")
CHAR_EDITABLE = ("faces", "size", "bold", "italic", "underline", "underlineColor", "strike", "strikeColor",
                 "color", "shade", "sup", "sub", "ratio", "spacing", "borderFill",
                 "relSize", "offset", "outline", "shadow", "shadowColor", "shadowX", "shadowY", "emboss", "engrave",
                 "underlineShape", "strikeShape", "symMark", "useFontSpace", "useKerning")
PARA_EDITABLE = ("align", "left", "right", "indent", "before", "after", "lineType", "lineValue", "heading",
                 "borderFill", "borderOffset", "borderConnect",
                 "breakLatin", "breakNonLatin", "widowOrphan", "keepWithNext", "keepLines", "pageBreakBefore",
                 "condense", "vAlign", "lineWrap", "snapToGrid", "tabDef")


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
    "borderFill": lambda v: _int_in(v, 0, 65535),
    "relSize": lambda v: _per_lang(v, 10, 250), "offset": lambda v: _per_lang(v, -100, 100),
    "outline": lambda v: v in OUTLINES, "shadow": lambda v: v in SHADOWS, "shadowColor": _is_color,
    "shadowX": lambda v: _int_in(v, -100, 100), "shadowY": lambda v: _int_in(v, -100, 100),
    "emboss": lambda v: isinstance(v, bool), "engrave": lambda v: isinstance(v, bool),
    "underlineShape": lambda v: v in LINE_SHAPES, "strikeShape": lambda v: v in LINE_SHAPES,
    "symMark": lambda v: v in SYM_MARKS,
    "useFontSpace": lambda v: isinstance(v, bool), "useKerning": lambda v: isinstance(v, bool),
}
def _is_heading(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == {"type", "id", "level"} and v["type"] in HEADINGS
            and _int_in(v["id"], 0, 65535) and _int_in(v["level"], 0, 9)
            and (v["type"] in ("NONE", "OUTLINE") or v["level"] <= 6))


_PARA_CHECKS = {
    "heading": _is_heading,
    "align": lambda v: v in ALIGNS,
    "left": lambda v: _int_in(v, -1000000, 1000000), "right": lambda v: _int_in(v, -1000000, 1000000),
    "indent": lambda v: _int_in(v, -1000000, 1000000),
    "before": lambda v: _int_in(v, -1000000, 1000000), "after": lambda v: _int_in(v, -1000000, 1000000),
    "lineType": lambda v: v in LINE_TYPES, "lineValue": lambda v: _int_in(v, 0, 1000000),
    "borderFill": lambda v: _int_in(v, 0, 65535),
    "borderOffset": lambda v: isinstance(v, list) and len(v) == 4 and all(_int_in(x, 0, 20000) for x in v),
    "borderConnect": lambda v: isinstance(v, bool),
    "breakLatin": lambda v: v in BREAK_LATIN, "breakNonLatin": lambda v: v in BREAK_NON_LATIN,
    "widowOrphan": lambda v: isinstance(v, bool), "keepWithNext": lambda v: isinstance(v, bool),
    "keepLines": lambda v: isinstance(v, bool), "pageBreakBefore": lambda v: isinstance(v, bool),
    "condense": lambda v: _int_in(v, 0, 75), "vAlign": lambda v: v in V_ALIGN_PARA,
    "lineWrap": lambda v: v in LINE_WRAPS, "snapToGrid": lambda v: isinstance(v, bool),
    "tabDef": lambda v: _int_in(v, 0, 65535),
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
        if kind == "char" and {**old, **changes}.get("emboss") and {**old, **changes}.get("engrave"):
            raise EditError(f"character shape {i} is both embossed and engraved")
        if "lineType" in changes:  # a value only means something with its type
            changes["lineValue"] = e.get("lineValue", old.get("lineValue"))
        out.append((i, base, changes))
    return out


def check_border_refs(added: list[tuple[int, int, dict]], valid: set[int], kind: str) -> None:
    """New shapes may only point at border fills that exist (ids in ``valid``)."""
    for new_id, _base, changes in added:
        ref = changes.get("borderFill")
        if ref is not None and ref not in valid:
            raise EditError(f"{kind} shape {new_id} points at border fill {ref}, which does not exist")


# -- tab definitions made in the editor ----------------------------------------
#
# ``model["tabDefs"]`` is a list indexed by id (a paragraph shape's ``tabDef``). Like the shapes it only grows: the
# editor appends ``{"id", "autoLeft", "autoRight", "tabs": [{"pos", "type", "leader"}]}`` (pos in HWPUNIT from the
# paragraph's left margin (한글 files can hold negative ones), type one of TAB_TYPES, leader a border line type;
# NONE = no fill) and saving adds every entry past the document's own, in order.

MAX_TABS = 64


def new_tab_defs(entries: Any, count: int) -> list[tuple[int, dict]]:
    """(id, definition) of the tab definitions the editor added after the document's ``count``, checked."""
    if entries is None:
        return []
    if not isinstance(entries, list) or len(entries) < count:
        raise EditError("the tab definition table is shorter than the document's")
    out = []
    for i in range(count, len(entries)):
        e = entries[i]
        if not isinstance(e, dict) or not isinstance(e.get("autoLeft"), bool) or not isinstance(e.get("autoRight"), bool):
            raise EditError(f"bad tab definition {i}")
        if e.get("id", i) != i:  # the table is indexed by id (format2.js and toc.js push {id: table.length, ...})
            raise EditError(f"new tab definition {i} has a wrong id")
        tabs = e.get("tabs")
        if not isinstance(tabs, list) or len(tabs) > MAX_TABS:
            raise EditError(f"bad tab list in tab definition {i}")
        seen = set()
        clean = []
        for t in tabs:
            if (not isinstance(t, dict) or not _int_in(t.get("pos"), -2_000_000, 2_000_000) or t.get("type") not in TAB_TYPES
                    or t.get("leader") not in BORDER_TYPES):
                raise EditError(f"bad tab stop in tab definition {i}: {t!r}")
            if t["pos"] in seen:
                raise EditError(f"tab definition {i} has two stops at {t['pos']}")
            seen.add(t["pos"])
            clean.append({"pos": t["pos"], "type": t["type"], "leader": t["leader"]})
        clean.sort(key=lambda t: t["pos"])
        out.append((i, {"autoLeft": e["autoLeft"], "autoRight": e["autoRight"], "tabs": clean}))
    return out


def check_tab_refs(added: list[tuple[int, int, dict]], total: int) -> None:
    """New paragraph shapes may only point at tab definitions that exist (ids below ``total``)."""
    for new_id, _base, changes in added:
        ref = changes.get("tabDef")
        if ref is not None and ref >= total:
            raise EditError(f"paragraph shape {new_id} points at tab definition {ref}, which does not exist")


# -- bullets and numberings made in the editor --------------------------------
#
# Like shapes, definitions only grow: the client adds ``bullets[id]`` /
# ``numberings[id]`` (ids continue the document's own, 1-based) and a paragraph
# shape's ``heading`` points at them. Saving appends every id past the
# document's highest as a full definition:
#   bullet    {"id", "char"}
#   numbering {"id", "start", "levels": [{"level", "start", "align", "numFormat",
#              "format" ("^1." style), "textOffset", "textOffsetPercent", "charShape": None}]}

_ALIGN3 = ("LEFT", "CENTER", "RIGHT")


def _check_level(h: Any, k: int) -> dict:
    ok = (isinstance(h, dict) and h.get("level") == k + 1 and _int_in(h.get("start"), 0, 65535)
          and h.get("align") in _ALIGN3 and h.get("numFormat") in NUM_FORMATS
          and isinstance(h.get("format"), str) and len(h["format"]) <= 40
          and _int_in(h.get("textOffset"), 0, 1000) and isinstance(h.get("textOffsetPercent"), bool)
          and h.get("charShape") is None)
    if not ok:
        raise EditError(f"bad numbering level {k + 1}: {h!r}")
    return h


def new_definitions(entries: Any, top: int, kind: str) -> list[dict]:
    """The numberings/bullets (``kind``: "numbering" or "bullet") the editor
    added with ids above ``top``, in order and checked. ``entries`` is the
    model's id → definition dict (JSON turns the ids into strings)."""
    if entries is None:
        return []
    if not isinstance(entries, dict):
        raise EditError(f"bad {kind} table")
    by_id = {}
    for k, e in entries.items():
        if not str(k).isdigit():
            raise EditError(f"bad {kind} id {k!r}")
        by_id[int(k)] = e
    out = []
    for i in sorted(by_id):
        if i <= top:
            continue
        e = by_id[i]
        if i != top + len(out) + 1:
            raise EditError(f"new {kind} ids must continue the document's ({top + len(out) + 1}, not {i})")
        if not isinstance(e, dict):
            raise EditError(f"bad {kind} {i}")
        if kind == "bullet":
            ch = e.get("char")
            if not (isinstance(ch, str) and len(ch) == 1 and 0x20 <= ord(ch) <= 0xFFFF):
                raise EditError(f"bad bullet character {ch!r}")
            out.append({"id": i, "char": ch})
        else:
            levels = e.get("levels")
            if not (isinstance(levels, list) and 1 <= len(levels) <= 10 and _int_in(e.get("start"), 0, 65535)):
                raise EditError(f"bad numbering {i}")
            out.append({"id": i, "start": e["start"], "levels": [_check_level(h, k) for k, h in enumerate(levels)]})
    return out


def check_heading_refs(added: list[tuple[int, int, dict]], numberings: set[int], bullets: set[int]) -> None:
    """New paragraph shapes may only point at numberings/bullets that exist (ids in the given sets)."""
    for _id, _base, changes in added:
        h = changes.get("heading")
        if not h:
            continue
        if h["type"] == "NUMBER" and h["id"] not in numberings:
            raise EditError(f"paragraph shape points at numbering {h['id']}, which does not exist")
        if h["type"] == "BULLET" and h["id"] not in bullets:
            raise EditError(f"paragraph shape points at bullet {h['id']}, which does not exist")


# -- border fills made in the editor -------------------------------------------

BORDER_ENTRY_SIDES = ("left", "right", "top", "bottom", "diagonal")


FILL_IMAGE_MODES = ("TILE", "TILE_HORZ_TOP", "TILE_HORZ_BOTTOM", "TILE_VERT_LEFT", "TILE_VERT_RIGHT", "TOTAL", "CENTER",
                    "CENTER_TOP", "CENTER_BOTTOM", "LEFT_CENTER", "LEFT_TOP", "LEFT_BOTTOM", "RIGHT_CENTER", "RIGHT_TOP",
                    "RIGHT_BOTTOM", "ZOOM")
FILL_IMAGE_EFFECTS = ("REAL_PIC", "GRAY_SCALE", "BLACK_WHITE", "PATTERN8x8")


def check_fill_image(img: Any) -> dict:
    """The picture of a new border fill ({src, mode, bright, contrast, effect}), checked."""
    if not (isinstance(img, dict) and isinstance(img.get("src"), str) and img["src"]):
        raise EditError("a picture fill needs an image")
    mode = img.get("mode", "TOTAL")
    effect = img.get("effect", "REAL_PIC")
    bright, contrast = img.get("bright", 0), img.get("contrast", 0)
    if mode not in FILL_IMAGE_MODES or effect not in FILL_IMAGE_EFFECTS:
        raise EditError("bad picture fill mode or effect")
    if not all(_int_in(v, -100, 100) for v in (bright, contrast)):
        raise EditError("the brightness and contrast of a picture fill are -100..100")
    return {"src": img["src"], "mode": mode, "bright": bright, "contrast": contrast, "effect": effect}


def new_border_fills(entries: Any, count: int) -> list[tuple[int, int, dict]]:
    """(id, base id, entry) of the border fills the editor added after the
    document's ``count`` (ids ``count + 1`` ...), checked."""
    if entries is None:
        return []
    if not isinstance(entries, dict):
        raise EditError("borderFills must be an object")
    try:
        ids = sorted(int(k) for k in entries)
    except ValueError:
        raise EditError("bad border fill id") from None
    by_id = {int(k): v for k, v in entries.items()}
    out = []
    for new_id in ids:
        if new_id <= count:
            continue
        if new_id != count + len(out) + 1:
            raise EditError("new border fill ids must follow the document's")
        e = by_id[new_id]
        base = e.get("base") if isinstance(e, dict) else None
        if not _int_in(base, 1, new_id - 1):
            raise EditError(f"new border fill {new_id} has no base")
        sides = e.get("sides")
        if not isinstance(sides, dict) or set(sides) != set(BORDER_ENTRY_SIDES):
            raise EditError("a border fill needs left, right, top, bottom and diagonal sides")
        for name, side in sides.items():
            if (not isinstance(side, dict) or side.get("type") not in BORDER_TYPES
                    or side.get("width") not in BORDER_WIDTHS or not _is_color(side.get("color"))):
                raise EditError(f"bad {name} border")
        if e.get("fill") is not None and not _is_color(e["fill"]):
            raise EditError("bad border fill color")
        if e.get("image") is not None:
            check_fill_image(e["image"])
        diag = e.get("diag")
        if diag is not None and not (isinstance(diag, dict) and set(diag) <= {"slash", "backSlash"}
                                     and all(isinstance(v, bool) for v in diag.values())):
            raise EditError("bad diagonal flags")
        out.append((new_id, base, e))
    return out


# -- tables -----------------------------------------------------------------

V_ALIGNS = ("TOP", "CENTER", "BOTTOM")
MAX_ROWS, MAX_COLS = 1000, 256


def table_cells(item: dict) -> list[dict]:
    """The cell lists of a table item (captions are lists too, not cells)."""
    return [lst for lst in item.get("lists", ()) if not lst.get("caption")]


def table_id(item: dict) -> int | None:
    """The instance id the editor gave or kept for a table (``tid``; charts linked to the table refer to it)."""
    v = item.get("tid")
    if v is None:
        return None
    if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 0xFFFFFFFF:
        raise EditError("bad table id")
    return v


def table_struct(item: dict) -> dict:
    """What a table's records/elements hold about its structure; compared with
    the same summary taken at export to tell whether a table changed."""
    return {
        "rows": item.get("rows"), "cols": item.get("cols"), "width": item.get("width"),
        "height": item.get("height"), "repeatHeader": bool(item.get("repeatHeader")),
        "borderFill": item.get("borderFill"),
        "cells": [[c.get("key") or c.get("tmp"), c.get("row"), c.get("col"), c.get("rowSpan"), c.get("colSpan"),
                   c.get("width"), c.get("height"), c.get("margin"), c.get("borderFill"), c.get("vAlign"), c.get("textDir") or "",
                   bool(c.get("header")), bool(c.get("protect")), bool(c.get("oneLine")), c.get("name") or ""]
                  for c in table_cells(item)],
    }


def text_dir(lst: dict) -> str:
    """The 글자 방향 of a cell or a text box list as the files name it; absent or "" is horizontal."""
    value = lst.get("textDir") or "HORIZONTAL"
    if value not in TEXT_DIRECTIONS:
        raise EditError(f"bad text direction: {value!r}")
    return value


def check_table(item: dict) -> None:
    """The table's cells must tile rows × cols exactly (each position covered once)."""
    rows, cols = item.get("rows"), item.get("cols")
    if not _int_in(rows, 1, MAX_ROWS) or not _int_in(cols, 1, MAX_COLS):
        raise EditError(f"bad table size {rows!r} x {cols!r}")
    for k in ("width", "height"):
        if not _int_in(item.get(k), 0, 0xFFFFFFF):
            raise EditError(f"bad table {k}")
    if not _int_in(item.get("borderFill"), 0, 65535):
        raise EditError("bad table border fill")
    cells = table_cells(item)
    if not cells:
        raise EditError("a table needs cells")
    owner: set[tuple[int, int]] = set()
    for c in cells:
        row, col, rs, cs = c.get("row"), c.get("col"), c.get("rowSpan"), c.get("colSpan")
        if not (_int_in(row, 0, rows - 1) and _int_in(col, 0, cols - 1) and _int_in(rs, 1, rows)
                and _int_in(cs, 1, cols) and row + rs <= rows and col + cs <= cols):
            raise EditError(f"cell ({row!r}, {col!r}) is outside the table")
        if not _int_in(c.get("width"), 1, 0xFFFFFFF) or not _int_in(c.get("height"), 0, 0xFFFFFFF):
            raise EditError("bad cell size")
        if c.get("vAlign", "TOP") not in V_ALIGNS:
            raise EditError("bad cell alignment")
        text_dir(c)
        if not _int_in(c.get("borderFill"), 0, 65535):
            raise EditError("bad cell border fill")
        m = c.get("margin")
        if m is not None and not (isinstance(m, list) and len(m) == 4 and all(_int_in(v, 0, 65535) for v in m)):
            raise EditError("bad cell margin")
        for k in ("protect", "oneLine"):
            if k in c and not isinstance(c[k], bool):
                raise EditError(f"cell {k} must be true or false")
        name = c.get("name")
        if name is not None and not (isinstance(name, str) and len(name) <= 255 and "\x00" not in name):
            raise EditError("bad cell field name")
        if not c.get("paragraphs"):
            raise EditError("a cell needs a paragraph")
        for r in range(row, row + rs):
            for q in range(col, col + cs):
                if (r, q) in owner:
                    raise EditError(f"table position ({r}, {q}) is covered twice")
                owner.add((r, q))
    if len(owner) != rows * cols:
        raise EditError("the cells do not cover the whole table")


def snapshot(value: Any) -> Any:
    return copy.deepcopy(value)
