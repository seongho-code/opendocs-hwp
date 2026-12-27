"""Cell zones (셀 영역: a background/border laid over a rectangle of cells) of both table adapters.

The model holds them on the cells, ``cell["zones"] = [[zone, borderFill], ...]``, so they move with the cells through
every edit of the editor, and undo (also after a save) brings them back: the adapters need no memory of their own.
``zone`` is the order in the file (a later zone lies over an earlier one). When the layout of a table changes, its zone
records are made again from the cells; otherwise they stay as they were in the file. The browser's side of the rule
for inserted rows and columns is ``stampZones`` in static/js/tables.js.
"""

from __future__ import annotations

from typing import Callable

from .common import EditError

MAX_ZONES = 64  # zones of one table (a file or a model with more is not a real table)
MAX_RECTS = 256  # rectangles written for one table

Rect = tuple[int, int, int, int]  # start row, start column, end row, end column (inclusive)


def layout(cell: dict) -> tuple:
    return cell["row"], cell["col"], cell["rowSpan"], cell["colSpan"]


def mark(cells: list[dict], zones: list[tuple], first: int) -> int:
    """Put a table's zones ((r0, c0, r1, c1, borderFill) as in the file) on its cells; a zone covers every cell it
    touches, a zone outside the table none. Numbered from ``first``; returns the next free number."""
    zones = zones[:MAX_ZONES]
    for n, (r0, c0, r1, c1, fill) in enumerate(zones, first):
        for c in cells:
            if (r0 <= r1 and c0 <= c1 and c["row"] <= r1 and c["row"] + c["rowSpan"] > r0
                    and c["col"] <= c1 and c["col"] + c["colSpan"] > c0):
                c.setdefault("zones", []).append([n, fill])
    return first + len(zones)


def _box(cells: list[dict]) -> Rect:
    return (min(c["row"] for c in cells), min(c["col"] for c in cells),
            max(c["row"] + c["rowSpan"] for c in cells) - 1, max(c["col"] + c["colSpan"] for c in cells) - 1)


def cover(cells: list[dict]) -> list[Rect]:
    """Rectangles that cover exactly the cells: one when they fill their bounding box, else the runs of each row,
    joined downwards while they repeat."""
    r0, c0, r1, c1 = box = _box(cells)
    if sum(c["rowSpan"] * c["colSpan"] for c in cells) == (r1 - r0 + 1) * (c1 - c0 + 1):
        return [box]
    rows: dict[int, set[int]] = {}
    for c in cells:
        for r in range(c["row"], c["row"] + c["rowSpan"]):
            rows.setdefault(r, set()).update(range(c["col"], c["col"] + c["colSpan"]))
    out: list[list[int]] = []
    open_runs: dict[tuple[int, int], list[int]] = {}
    for r in sorted(rows):
        runs: list[list[int]] = []
        for q in sorted(rows[r]):
            if runs and q == runs[-1][1] + 1:
                runs[-1][1] = q
            else:
                runs.append([q, q])
        now = {}
        for a, b in runs:
            rect = open_runs.get((a, b))
            if rect is not None and rect[2] == r - 1:
                rect[2] = r
            else:
                rect = [r, a, r, b]
                out.append(rect)
            now[a, b] = rect
        open_runs = now
    return [tuple(x) for x in out]


def _entries(cell: dict) -> list:
    value = cell.get("zones")
    if value is None:
        return []
    if not (isinstance(value, list) and len(value) <= MAX_ZONES and all(
            isinstance(z, list) and len(z) == 2 and all(type(v) is int and 0 <= v <= 0x7FFFFFFF for v in z)
            for z in value)):
        raise EditError("bad cell zones")
    return value


def zones_of(cells: list[dict], new: set[int], known: Callable[[int], bool]) -> list[tuple]:
    """The zone records (r0, c0, r1, c1, borderFill) of a table's model cells, in zone order. ``new`` holds the ids of
    the cell dicts the document does not have yet: such a cell that says nothing about zones (a row or column inserted
    by another client than the editor, which marks its own) belongs to the zones whose rectangle it falls into.
    ``known`` tells whether a border fill exists (a zone that refers to none is left out)."""
    members: dict[tuple[int, int], list[dict]] = {}
    for c in cells:
        for n, fill in _entries(c):
            if known(fill):
                members.setdefault((n, fill), []).append(c)
    loose = [c for c in cells if id(c) in new and c.get("zones") is None]
    out: list[tuple] = []
    for key in sorted(members)[:MAX_ZONES]:
        mine = members[key]
        r0, c0, r1, c1 = _box(mine)
        mine = mine + [c for c in loose if r0 <= c["row"] and c["row"] + c["rowSpan"] - 1 <= r1
                       and c0 <= c["col"] and c["col"] + c["colSpan"] - 1 <= c1]
        out += [(*rect, key[1]) for rect in cover(mine)]
    return out[:MAX_RECTS]
