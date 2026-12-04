"""Synthetic HWPX documents for the page-break tests: hand-written paragraphs with stored line
segments (``hp:linesegarray``), tables with the position properties 한글 writes, and a chosen page.

The numbers follow what 한글-saved forms were observed to hold (see docs/editor-notes.md); no text or
bytes of those forms are used.
"""

from __future__ import annotations

import re

from helpers import read_part, rebuild_zip
from opendocs_hwp import HwpxDocument

P_OPEN = '<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'


def seg(vpos: int, height: int, *, text_height: int | None = None, baseline: int | None = None, spacing: int = 600,
        textpos: int = 0, width: int | str = "__W__") -> str:
    th = height if text_height is None else text_height
    bl = int(th * 0.85) if baseline is None else baseline
    return (f'<hp:lineseg textpos="{textpos}" vertpos="{vpos}" vertsize="{height}" textheight="{th}" baseline="{bl}" '
            f'spacing="{spacing}" horzpos="0" horzsize="{width}" flags="393216"/>')


def para(content: str = "", segs: list[str] | None = None, *, first: str = "") -> str:
    """A paragraph: ``first`` (the section definition run) + ``content`` (runs) + stored lines (None: no array)."""
    arr = f"<hp:linesegarray>{''.join(segs)}</hp:linesegarray>" if segs is not None else ""
    return f"{P_OPEN}{first}{content}{arr}</hp:p>"


def text(t: str) -> str:
    return f'<hp:run charPrIDRef="0"><hp:t>{t}</hp:t></hp:run>'


def cell(row: int, col: int, w: int, h: int, *, rowspan: int = 1, colspan: int = 1, lines: list[str] | None = None) -> str:
    inner = "".join(para(text(t)) for t in lines) if lines else para('<hp:run charPrIDRef="0"/>')
    return (f'<hp:tc name="" header="0" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="3">'
            f'<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="TOP" linkListIDRef="0" '
            f'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">{inner}</hp:subList>'
            f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/><hp:cellSpan colSpan="{colspan}" rowSpan="{rowspan}"/>'
            f'<hp:cellSz width="{w}" height="{h}"/><hp:cellMargin left="510" right="510" top="141" bottom="141"/></hp:tc>')


def table(rows: list[list[str]], w: int, h: int, *, wrap: str = "TOP_AND_BOTTOM", inline: bool = False,
          vert_rel: str = "PARA", vert_off: int = 0, horz_rel: str = "COLUMN", margin: int = 0,
          page_break: str = "CELL", cols: int = 1, header_rows: int = 0, row_count: int | None = None) -> str:
    """``rows``: per row, the ``cell()`` strings. A run holding the table."""
    trs = "".join(f"<hp:tr>{''.join(r)}</hp:tr>" for r in rows)
    return (f'<hp:run charPrIDRef="0"><hp:tbl id="1000000001" zOrder="0" numberingType="TABLE" textWrap="{wrap}" '
            f'textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" pageBreak="{page_break}" '
            f'repeatHeader="{1 if header_rows else 0}" rowCnt="{row_count or len(rows)}" colCnt="{cols}" cellSpacing="0" '
            f'borderFillIDRef="3" noAdjust="0"><hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" '
            f'heightRelTo="ABSOLUTE" protect="0"/><hp:pos treatAsChar="{1 if inline else 0}" affectLSpacing="0" '
            f'flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="{vert_rel}" horzRelTo="{horz_rel}" '
            f'vertAlign="TOP" horzAlign="LEFT" vertOffset="{vert_off}" horzOffset="0"/>'
            f'<hp:outMargin left="{margin}" right="{margin}" top="{margin}" bottom="{margin}"/>'
            f'<hp:inMargin left="510" right="510" top="141" bottom="141"/>{trs}</hp:tbl></hp:run>')


def simple_table(nrows: int, ncols: int, w: int, h: int, **kw) -> str:
    cw = [w // ncols] * ncols
    cw[-1] += w - sum(cw)
    rh = [h // nrows] * nrows
    rh[-1] += h - sum(rh)
    return table([[cell(r, c, cw[c], rh[r]) for c in range(ncols)] for r in range(nrows)], w, h, cols=ncols, **kw)


def document(page: tuple[int, int], margins: dict[str, int], paragraphs: list[tuple[str, list[str] | None]]) -> bytes:
    """HWPX bytes. ``paragraphs``: (content xml, stored segments). The first paragraph gets the section definition."""
    data = HwpxDocument().to_bytes()
    xml = read_part(data, "Contents/section0.xml").decode()
    m = re.search(r'<hp:run charPrIDRef="0"><hp:secPr.*?</hp:run>', xml, re.S)
    assert m
    first = m.group()
    first = re.sub(r'(<hp:pagePr [^>]*?)width="\d+" height="\d+"', rf'\1width="{page[0]}" height="{page[1]}"', first)
    full = {"header": 4252, "footer": 4252, "left": 8504, "right": 8504, "top": 5668, "bottom": 4252, **margins}
    first = re.sub(r"<hp:margin [^>]*/>", "<hp:margin header=\"{header}\" footer=\"{footer}\" gutter=\"0\" left=\"{left}\" "
                   "right=\"{right}\" top=\"{top}\" bottom=\"{bottom}\"/>".format(**full), first)
    head = xml[:xml.index("<hp:p ")]
    body = []
    for k, (content, segs) in enumerate(paragraphs):
        body.append(para(content, segs, first=first if k == 0 else ""))
    out = (head + "".join(body) + "</hs:sec>").replace("__W__", str(page[0] - full["left"] - full["right"]))
    return rebuild_zip(data, replace={"Contents/section0.xml": out.encode()})
