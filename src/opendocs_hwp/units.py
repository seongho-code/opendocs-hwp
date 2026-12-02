"""Length units.

HWP/HWPX store lengths in HWPUNIT: 1 inch = 7200 HWPUNIT, so 1 pt = 100
HWPUNIT. Font sizes are stored as HWPUNIT too (10 pt -> ``height="1000"``).
"""

from __future__ import annotations

HWPUNIT_PER_INCH = 7200
HWPUNIT_PER_PT = 100


def pt(value: float) -> int:
    """Points to HWPUNIT."""
    return round(value * HWPUNIT_PER_PT)


def inch(value: float) -> int:
    """Inches to HWPUNIT."""
    return round(value * HWPUNIT_PER_INCH)


def mm(value: float) -> int:
    """Millimetres to HWPUNIT."""
    return round(value * HWPUNIT_PER_INCH / 25.4)


def cm(value: float) -> int:
    """Centimetres to HWPUNIT."""
    return mm(value * 10)


def to_pt(hwpunit: int) -> float:
    return hwpunit / HWPUNIT_PER_PT


def to_mm(hwpunit: int) -> float:
    return hwpunit * 25.4 / HWPUNIT_PER_INCH
