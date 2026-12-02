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


def snapshot(value: Any) -> Any:
    return copy.deepcopy(value)
