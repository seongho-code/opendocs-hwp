"""Tables (``hp:tbl``).

Layout facts used here (observed in 한글 output):

* Every row lists only the cells that start in it. A merged cell carries
  ``cellSpan`` and the cells it covers are simply absent.
* ``cellSz@height`` is a minimum. We write the smallest height (282) and let
  한글 grow rows to fit their content, exactly like it does when it opens a
  file whose layout cache is missing.
* A table treated as a character (``treatAsChar=1``) never splits across
  pages; long tables should be created with ``treat_as_char=False``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .section import CaptionNode, ParagraphNode, WriteContext, sub_list
from .xmlwriter import Element

MIN_CELL_HEIGHT = 282  # 1 mm, what 한글 uses for a fresh empty row

# Default cell padding of a new 한글 table: 1.8 mm left/right, 0.5 mm top/bottom.
DEFAULT_CELL_MARGIN = (510, 510, 141, 141)  # left, right, top, bottom


@dataclass
class CellNode:
    row: int
    col: int
    width: int
    row_span: int = 1
    col_span: int = 1
    height: int = MIN_CELL_HEIGHT
    border_fill_id: int = 3
    vertical_align: str = "CENTER"  # TOP | CENTER | BOTTOM
    header: bool = False
    margin: tuple[int, int, int, int] = DEFAULT_CELL_MARGIN
    paragraphs: list[ParagraphNode] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)

    def to_element(self, ctx: WriteContext) -> Element:
        left, right, top, bottom = self.margin
        tc = Element(
            "hp:tc",
            {
                "name": "",
                "header": self.header,
                "hasMargin": self.margin != DEFAULT_CELL_MARGIN,
                "protect": 0,
                "editable": 0,
                "dirty": 0,
                "borderFillIDRef": self.border_fill_id,
            },
        )
        tc.append(sub_list(self.paragraphs, ctx, vertical_align=self.vertical_align))
        tc.sub("hp:cellAddr", {"colAddr": self.col, "rowAddr": self.row})
        tc.sub("hp:cellSpan", {"colSpan": self.col_span, "rowSpan": self.row_span})
        tc.sub("hp:cellSz", {"width": self.width, "height": self.height})
        tc.sub("hp:cellMargin", {"left": left, "right": right, "top": top, "bottom": bottom})
        return tc


@dataclass
class TableNode:
    col_widths: list[int]
    row_count: int
    border_fill_id: int = 3
    treat_as_char: bool = True
    repeat_header: bool = True
    page_break: str = "CELL"  # CELL | TABLE | NONE
    in_margin: tuple[int, int, int, int] = DEFAULT_CELL_MARGIN
    out_margin: tuple[int, int, int, int] = (0, 0, 0, 0)
    cells: dict[tuple[int, int], CellNode] = field(default_factory=dict)  # anchor cells only
    covered: set[tuple[int, int]] = field(default_factory=set)
    caption: CaptionNode | None = None

    @property
    def col_count(self) -> int:
        return len(self.col_widths)

    @property
    def width(self) -> int:
        return sum(self.col_widths)

    def row_heights(self) -> list[int]:
        heights = [MIN_CELL_HEIGHT] * self.row_count
        for cell in self.cells.values():
            if cell.row_span == 1:
                heights[cell.row] = max(heights[cell.row], cell.height)
        return heights

    def merge(self, row1: int, col1: int, row2: int, col2: int) -> CellNode:
        """Merge the rectangle (row1, col1)-(row2, col2), inclusive."""
        if row1 > row2:
            row1, row2 = row2, row1
        if col1 > col2:
            col1, col2 = col2, col1
        if not (0 <= row1 and row2 < self.row_count and 0 <= col1 and col2 < self.col_count):
            raise IndexError(f"merge range ({row1},{col1})-({row2},{col2}) is outside the table")
        area = {(r, c) for r in range(row1, row2 + 1) for c in range(col1, col2 + 1)}
        if area & self.covered:
            raise ValueError("merge range overlaps an existing merged cell")
        for key in area:
            cell = self.cells.get(key)
            if cell is not None and (cell.row_span > 1 or cell.col_span > 1):
                raise ValueError("merge range overlaps an existing merged cell")
        anchor = self.cells[(row1, col1)]
        for key in sorted(area - {(row1, col1)}):
            absorbed = self.cells.pop(key)
            # Keep text from merged cells, like 한글 does.
            if absorbed.text:
                anchor.paragraphs.extend(absorbed.paragraphs)
            self.covered.add(key)
        anchor.row_span = row2 - row1 + 1
        anchor.col_span = col2 - col1 + 1
        anchor.width = sum(self.col_widths[col1 : col2 + 1])
        return anchor

    def to_element(self, ctx: WriteContext) -> Element:
        heights = self.row_heights()
        tbl = Element(
            "hp:tbl",
            {
                "id": ctx.new_id(),
                "zOrder": ctx.new_z(),
                "numberingType": "TABLE",
                "textWrap": "TOP_AND_BOTTOM",
                "textFlow": "BOTH_SIDES",
                "lock": 0,
                "dropcapstyle": "None",
                "pageBreak": self.page_break,
                "repeatHeader": self.repeat_header,
                "rowCnt": self.row_count,
                "colCnt": self.col_count,
                "cellSpacing": 0,
                "borderFillIDRef": self.border_fill_id,
                "noAdjust": 0,
            },
        )
        tbl.sub(
            "hp:sz",
            {"width": self.width, "widthRelTo": "ABSOLUTE", "height": sum(heights), "heightRelTo": "ABSOLUTE", "protect": 0},
        )
        if self.treat_as_char:
            pos = {
                "treatAsChar": 1,
                "affectLSpacing": 0,
                "flowWithText": 1,
                "allowOverlap": 0,
                "holdAnchorAndSO": 0,
                "vertRelTo": "PARA",
                "horzRelTo": "COLUMN",
                "vertAlign": "TOP",
                "horzAlign": "LEFT",
                "vertOffset": 0,
                "horzOffset": 0,
            }
        else:
            pos = {
                "treatAsChar": 0,
                "affectLSpacing": 0,
                "flowWithText": 1,
                "allowOverlap": 0,
                "holdAnchorAndSO": 0,
                "vertRelTo": "PARA",
                "horzRelTo": "PARA",
                "vertAlign": "TOP",
                "horzAlign": "LEFT",
                "vertOffset": 0,
                "horzOffset": 0,
            }
        tbl.sub("hp:pos", pos)
        ol, orr, ot, ob = self.out_margin
        tbl.sub("hp:outMargin", {"left": ol, "right": orr, "top": ot, "bottom": ob})
        if self.caption:
            tbl.append(self.caption.to_element(ctx, self.width))
        il, ir, it, ib = self.in_margin
        tbl.sub("hp:inMargin", {"left": il, "right": ir, "top": it, "bottom": ib})
        for row in range(self.row_count):
            tr = tbl.sub("hp:tr")
            for col in range(self.col_count):
                cell = self.cells.get((row, col))
                if cell is None:
                    continue  # covered by a merged cell
                if cell.row_span > 1:
                    cell.height = max(cell.height, sum(heights[row : row + cell.row_span]))
                tr.append(cell.to_element(ctx))
        return tbl
