"""라벨 문서 만들기: a new document whose pages are sheets of labels.

A sheet is one table laid out to the label grid. The page margins put the table where the first label goes, the label
cells have the label size (fixed row heights and column widths), and when the labels do not touch there are narrow gap
columns and rows between them (no border, a 1 pt empty paragraph so that 한글 does not grow them). Cell margins are the
inner margin of the label. A sheet is its own paragraph, and every sheet after the first starts on a new page.

The layouts are generic ones that only say the sheet's size, the number of labels and their size ("A4 2×5 (99.1×57 mm)");
no brand and no product code. Positions (:meth:`Plan.cells`) are in millimetres from the paper's top left corner and
are what the tests check the written file against.

Request (``POST /api/labels``)::

    {"format": "hwpx" | "hwp",
     "layout": "<layout id>" | null,  "custom": {"paperW", "paperH", "labelW", "labelH", "cols", "rows", "left", "top",
                                                 "gapX", "gapY"}   (millimetres; left/top default to centred)
     "text": "...{{field}}...",  "size": pt, "align": "left|center|right", "valign": "top|center|bottom", "bold": bool,
     "pad": mm (the cell margin), "border": "none" | "dotted",
     "mode": "repeat" | "merge",  "count": n | null (repeat: how many labels; null fills the first sheet),
     "source": {"path"} | {"text"} (merge: the data read as in 메일 머지),
     "start": {"row", "col"}  (1-based position of the first label on the first sheet)}

[추정] the 한글 behaviour that a table exactly as high as the page body fits (the body is made 0.5 mm taller than the table),
that a fixed cell height does not grow for text that fits, and that dotted cell borders print as guide lines.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from ..hwpx.document import HwpxDocument, Table
from ..hwpx.header import BorderFill, BorderLine
from ..hwpx.section import PageSetup
from ..hwpx.table import CellNode, TableNode
from . import merge as MG
from .common import EditError

HWPUNIT_PER_MM = 7200 / 25.4
MAX_COLS = 20
MAX_ROWS = 60
MAX_LABELS = 20000
MAX_SHEETS = 400
MAX_TEXT = 5000
MM_RANGE = (5.0, 1000.0)  # paper and label sizes
FIELD = re.compile(r"\{\{([^{}\n]{1,100})\}\}")

#: (id, paper width mm, paper height mm, columns, rows, label width, label height, gap x, gap y): margins are centred
_RAW = [
    ("a4-2x2", 210, 297, 2, 2, 105, 148.5, 0, 0),
    ("a4-2x4", 210, 297, 2, 4, 99.1, 67.7, 0, 0),
    ("a4-2x5", 210, 297, 2, 5, 99.1, 57, 0, 0),
    ("a4-2x6", 210, 297, 2, 6, 99.1, 46.5, 0, 0),
    ("a4-2x7", 210, 297, 2, 7, 99.1, 38.1, 0, 0),
    ("a4-2x8", 210, 297, 2, 8, 99.1, 34, 0, 0),
    ("a4-2x10", 210, 297, 2, 10, 99.1, 28, 0, 0),
    ("a4-3x7", 210, 297, 3, 7, 63.5, 38.1, 2.5, 0),
    ("a4-3x8", 210, 297, 3, 8, 70, 36, 0, 0),
    ("a4-3x10", 210, 297, 3, 10, 70, 29, 0, 0),
    ("a4-4x12", 210, 297, 4, 12, 48.5, 22, 0, 0),
    ("a4-5x13", 210, 297, 5, 13, 38.1, 21.2, 2.5, 0),
    ("letter-2x5", 215.9, 279.4, 2, 5, 101.6, 50.8, 3.2, 0),
    ("letter-3x10", 215.9, 279.4, 3, 10, 66.7, 25.4, 3.2, 0),
]


def _fmt(v: float) -> str:
    return f"{v:g}"


def _name(r: tuple) -> str:
    _, pw, ph, cols, rows, lw, lh, *_ = r
    paper = {(210, 297): "A4", (215.9, 279.4): "Letter"}.get((pw, ph), f"{_fmt(pw)}×{_fmt(ph)}")
    return f"{paper} {cols}×{rows} ({_fmt(lw)}×{_fmt(lh)} mm)"


LAYOUTS = [{"id": r[0], "name": _name(r), "paperW": r[1], "paperH": r[2], "cols": r[3], "rows": r[4], "labelW": r[5],
            "labelH": r[6], "gapX": r[7], "gapY": r[8]} for r in _RAW]
BY_ID = {x["id"]: x for x in LAYOUTS}


def mm(v: float) -> int:
    return round(v * HWPUNIT_PER_MM)


def _num(body: dict, key: str, lo: float, hi: float, *, default: float | None = None) -> float:
    v = body.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise EditError(f"{key} must be a number from {_fmt(lo)} to {_fmt(hi)}")
    return float(v)


def _count(body: dict, key: str, lo: int, hi: int) -> int:
    v = body.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise EditError(f"{key} must be a whole number from {lo} to {hi}")
    return v


@dataclass(frozen=True)
class Plan:
    """The label grid in HWPUNIT (positions from the paper's top left corner)."""

    paper_w: int
    paper_h: int
    cols: int
    rows: int
    label_w: int
    label_h: int
    gap_x: int
    gap_y: int
    left: int
    top: int

    @property
    def table_w(self) -> int:
        return self.cols * self.label_w + (self.cols - 1) * self.gap_x

    @property
    def table_h(self) -> int:
        return self.rows * self.label_h + (self.rows - 1) * self.gap_y

    @property
    def per_sheet(self) -> int:
        return self.cols * self.rows

    def widths(self) -> list[int]:
        out: list[int] = []
        for c in range(self.cols):
            if c and self.gap_x:
                out.append(self.gap_x)
            out.append(self.label_w)
        return out

    def heights(self) -> list[int]:
        out: list[int] = []
        for r in range(self.rows):
            if r and self.gap_y:
                out.append(self.gap_y)
            out.append(self.label_h)
        return out

    def cells(self) -> list[tuple[int, int, float, float, float, float]]:
        """(row, col, x, y, width, height) of every label in mm from the paper's top left corner (row and col from 0)."""
        k = 1 / HWPUNIT_PER_MM
        return [(r, c, (self.left + c * (self.label_w + self.gap_x)) * k, (self.top + r * (self.label_h + self.gap_y)) * k,
                 self.label_w * k, self.label_h * k) for r in range(self.rows) for c in range(self.cols)]

    def table_cell(self, row: int, col: int) -> tuple[int, int]:
        """The table row and column (gap rows and columns counted) of the label at (row, col)."""
        return (row * 2 if self.gap_y else row), (col * 2 if self.gap_x else col)


def make_plan(body: dict) -> Plan:
    """The grid a request asks for: a preset layout or a custom one; EditError when it does not fit on the paper."""
    layout = body.get("layout")
    custom = body.get("custom")
    if layout is not None and custom is not None:
        raise EditError("name a layout or give a custom one, not both")
    if layout is not None:
        if not isinstance(layout, str) or layout not in BY_ID:
            raise EditError("unknown label layout")
        spec = dict(BY_ID[layout])
    elif isinstance(custom, dict):
        spec = dict(custom)
    else:
        raise EditError("choose a label layout")
    pw = _num(spec, "paperW", *MM_RANGE)
    ph = _num(spec, "paperH", *MM_RANGE)
    if pw > ph:
        raise EditError("enter the paper as portrait (the width is not larger than the height)")
    lw = _num(spec, "labelW", 3.0, pw)
    lh = _num(spec, "labelH", 3.0, ph)
    cols = _count(spec, "cols", 1, MAX_COLS)
    rows = _count(spec, "rows", 1, MAX_ROWS)
    gx = _num(spec, "gapX", 0.0, 100.0, default=0.0)
    gy = _num(spec, "gapY", 0.0, 100.0, default=0.0)
    width = cols * lw + (cols - 1) * gx
    height = rows * lh + (rows - 1) * gy
    # a custom grid may leave the margins out: centred
    left = _num(spec, "left", 0.0, pw, default=(pw - width) / 2) if spec.get("left") is not None else (pw - width) / 2
    top = _num(spec, "top", 0.0, ph, default=(ph - height) / 2) if spec.get("top") is not None else (ph - height) / 2
    plan = Plan(mm(pw), mm(ph), cols, rows, mm(lw), mm(lh), mm(gx), mm(gy), mm(left), mm(top))
    # rounding the millimetres to HWPUNIT may make a grid that fills the paper a few units too big: move it back
    over_x = plan.left + plan.table_w - plan.paper_w
    over_y = plan.top + plan.table_h - plan.paper_h
    if over_x > 0 or over_y > 0:
        if over_x > 3 * cols or over_y > 3 * rows:
            raise EditError("the labels do not fit on the paper")
        # move the grid back; what is left (a grid that touches both edges) is taken off each label's size, a unit at most
        shift_x, shift_y = min(max(over_x, 0), plan.left), min(max(over_y, 0), plan.top)
        trim_x = -(-max(over_x - shift_x, 0) // cols)
        trim_y = -(-max(over_y - shift_y, 0) // rows)
        plan = Plan(plan.paper_w, plan.paper_h, cols, rows, plan.label_w - trim_x, plan.label_h - trim_y, plan.gap_x, plan.gap_y,
                    plan.left - shift_x, plan.top - shift_y)
    if plan.left < 0 or plan.top < 0:
        raise EditError("the labels do not fit on the paper")
    return plan


def _text_options(body: dict) -> dict:
    text = body.get("text", "")
    if not isinstance(text, str) or len(text) > MAX_TEXT or "\x00" in text:
        raise EditError("the label text is too long or has a bad character")
    align = body.get("align", "left")
    valign = body.get("valign", "center")
    if align not in ("left", "center", "right") or valign not in ("top", "center", "bottom"):
        raise EditError("bad alignment")
    size = _num(body, "size", 4.0, 72.0, default=10.0)
    pad = _num(body, "pad", 0.0, 30.0, default=2.0)
    border = body.get("border", "none")
    if border not in ("none", "dotted"):
        raise EditError("border is none or dotted")
    if not isinstance(body.get("bold", False), bool):
        raise EditError("bold is true or false")
    return {"text": text.replace("\r\n", "\n").replace("\r", "\n"), "align": align, "valign": valign, "size": size, "pad": pad,
            "border": border, "bold": body.get("bold", False)}


def label_texts(body: dict, opts: dict, plan: Plan, load) -> tuple[list[str], int, list[str]]:
    """(the text of each label in order, the index of the first label on the first sheet, warnings)."""
    start = body.get("start") or {"row": 1, "col": 1}
    if not isinstance(start, dict):
        raise EditError("bad start position")
    row = _count(start, "row", 1, plan.rows)
    col = _count(start, "col", 1, plan.cols)
    first = (row - 1) * plan.cols + (col - 1)
    mode = body.get("mode", "repeat")
    warnings: list[str] = []
    if mode == "repeat":
        count = body.get("count")
        if count is None:
            count = plan.per_sheet - first
        count = _count({"count": count}, "count", 1, MAX_LABELS)
        if FIELD.search(opts["text"]):
            warnings.append("자료 없이 만드는 라벨의 {{필드}}는 글자 그대로 둡니다.")
        return [opts["text"]] * count, first, warnings
    if mode != "merge":
        raise EditError("mode is repeat or merge")
    source = body.get("source")
    if not isinstance(source, dict):
        raise EditError("choose the data for the labels")
    try:
        data = MG.read_source(path=source.get("path") if isinstance(source.get("path"), str) else None,
                              text=source.get("text") if isinstance(source.get("text"), str) else None, load=load)
    except MG.MergeError as exc:
        raise EditError(str(exc)) from None
    rows = data.records
    if not rows:
        raise EditError("there are no records to make labels from")
    if len(rows) > MAX_LABELS:
        raise EditError(f"too many records ({len(rows)}; at most {MAX_LABELS})")
    warnings.extend(data.warnings)
    names = {m.group(1).strip() for m in FIELD.finditer(opts["text"])}
    missing = sorted(n for n in names if n not in data.fields)
    for n in missing:
        warnings.append(f"자료에 '{n}' 필드가 없어 빈 값으로 채웠습니다.")
    if not names:
        warnings.append("라벨 글에 {{필드}}가 없어 모든 라벨이 같은 글입니다.")
    out = []
    for rec in rows:
        values = MG.record_values(data.fields, rec)
        out.append(FIELD.sub(lambda m: MG.clean_value(values.get(m.group(1).strip(), "")), opts["text"]))
    return out, first, warnings


def build(body: dict, load) -> tuple[bytes, dict]:
    """The label document as HWPX bytes and facts about it ({sheets, labels, perSheet, warnings, plan})."""
    plan = make_plan(body)
    opts = _text_options(body)
    texts, first, warnings = label_texts(body, opts, plan, load)
    sheets = (first + len(texts) + plan.per_sheet - 1) // plan.per_sheet
    if sheets > MAX_SHEETS:
        raise EditError(f"too many sheets ({sheets}; at most {MAX_SHEETS})")
    slack = mm(0.5)
    bottom = max(plan.paper_h - plan.top - plan.table_h - slack, 0)
    page = PageSetup(width=plan.paper_w, height=plan.paper_h, landscape=False, margin_left=plan.left,
                     margin_right=max(plan.paper_w - plan.left - plan.table_w, 0), margin_top=plan.top, margin_bottom=bottom,
                     margin_header=0, margin_footer=0, margin_gutter=0)
    doc = HwpxDocument(page)
    none_fill = doc.header.add_border_fill(BorderFill())
    if opts["border"] == "dotted":
        dot = BorderLine("DASH", "0.12 mm", "#808080")
        label_fill = doc.header.add_border_fill(BorderFill(left=dot, right=dot, top=dot, bottom=dot))
    else:
        label_fill = none_fill
    pad = mm(opts["pad"])
    widths, heights = plan.widths(), plan.heights()
    for sheet in range(sheets):
        node = TableNode(list(widths), len(heights), border_fill_id=none_fill, treat_as_char=True, repeat_header=False,
                         page_break="CELL", in_margin=(pad, pad, pad, pad))
        for r, h in enumerate(heights):
            for c, w in enumerate(widths):
                node.cells[(r, c)] = CellNode(r, c, w, height=h, border_fill_id=none_fill)
        holder = doc.add_paragraph(line_spacing=100, space_before=0, space_after=0, size=1, page_break=sheet > 0)
        holder._last_run().content.append(node)
        table = Table(doc, node)
        for r in range(plan.rows):
            for c in range(plan.cols):
                index = sheet * plan.per_sheet + r * plan.cols + c - first
                tr, tc = plan.table_cell(r, c)
                cell = table.cell(tr, tc)
                cell._node.border_fill_id = label_fill
                cell._node.margin = (pad, pad, pad, pad)
                cell._node.paragraphs.clear()
                cell.vertical_align = opts["valign"]
                text = texts[index] if 0 <= index < len(texts) else ""
                for line in text.split("\n"):
                    cell.add_paragraph(line, align=opts["align"], size=opts["size"], bold=opts["bold"], line_spacing=120)
        # gap cells: nothing in them but a tiny paragraph, so that their rows and columns keep the gap's size
        for (r, c), cn in node.cells.items():
            if (plan.gap_y and r % 2) or (plan.gap_x and c % 2):
                cn.margin = (0, 0, 0, 0)
                cn.paragraphs.clear()
                Table(doc, node).cell(r, c).add_paragraph("", size=1, line_spacing=100)
    return doc.to_bytes(), {"sheets": sheets, "labels": len(texts), "perSheet": plan.per_sheet, "warnings": warnings,
                            "first": first, "cols": plan.cols, "rows": plan.rows}


def listing() -> list[dict]:
    return [dict(x) for x in LAYOUTS]
