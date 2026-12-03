"""문단 첫 글자 장식 (drop cap): how it is stored and recognised, shared by the editor adapters and the converters.

[관찰] HWPX shape objects carry ``dropcapstyle="None"`` (every 한글-saved file); the other values are the enumeration of
the OWPML schema (``DoubleLine``, ``TripleLine``, ``Margin``) [추정: no sample uses them].
HWP 5.0 has no public field for it (spec table 69 describes bits 0..28 of the object attribute only), so both formats
also carry the style in the object description (개체 설명문, ``hp:shapeComment``) [추정], which survives HWPX <-> HWP.
"""

from __future__ import annotations

DROPCAPS = {"DoubleLine": "2줄", "TripleLine": "3줄", "Margin": "여백"}
MARK = "문단 첫 글자 장식"


def comment(style: str) -> str:
    """The object description that marks a drop cap box, e.g. ``문단 첫 글자 장식(2줄)``."""
    return f"{MARK}({DROPCAPS[style]})"


def style_of(attr: str | None, description: str | None) -> str | None:
    """The drop cap style of a shape from its HWPX ``dropcapstyle`` attribute and/or its description."""
    if attr in DROPCAPS:
        return attr
    for key in DROPCAPS:
        if description == comment(key):
            return key
    return None
