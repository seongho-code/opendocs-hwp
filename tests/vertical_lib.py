"""Documents with vertical writing (세로쓰기) built for the tests: ``hp:subList textDirection`` is set in the XML of a
document made by the library, and the HWP 5.0 file is converted from that."""

from __future__ import annotations

import io
import re
import zipfile

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.section import PageSetup

MIXED = "가나다 ABC 12「괄호」(안)、끝。"


def with_cell_directions(data: bytes, directions: list[str], *, height: int | None = None) -> bytes:
    """``data`` (HWPX) with textDirection (and the cell height) of the first ``len(directions)`` cells."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if info.filename.endswith("section0.xml"):
                it = iter(directions)

                def cell(m: re.Match) -> str:
                    tc = m.group(0)
                    direction = next(it, None)
                    if direction is None:
                        return tc
                    tc = re.sub(r'textDirection="[A-Z]+"', f'textDirection="{direction}"', tc, count=1)
                    if height:
                        tc = re.sub(r'(<hp:cellSz width="\d+" height=")\d+', rf"\g<1>{height}", tc)
                    return tc

                part = re.sub(r"<hp:tc\b.*?</hp:tc>", cell, part.decode(), flags=re.S).encode()
            z.writestr(info, part)
    return out.getvalue()


def table_document(path, hwp: bool, directions=("VERTICAL", "VERTICALALL", "HORIZONTAL"), *, text=MIXED,
                   height: int = 17000, width: int | None = None) -> None:
    """One table row with a cell per direction, each holding ``text`` (a paragraph per line)."""
    doc = HwpxDocument()
    doc.add_paragraph("머리 문단")
    doc.add_table(1, len(directions), data=[[text] * len(directions)], width=width, treat_as_char=True)
    doc.add_paragraph("끝 문단")
    data = with_cell_directions(doc.to_bytes(), list(directions), height=height)
    path.write_bytes(hwpx_to_hwp(data) if hwp else data)


def with_section_direction(data: bytes, direction: str) -> bytes:
    """``data`` (HWPX) with the whole section (the page) turned."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if info.filename.endswith("section0.xml"):
                part, n = re.subn(rb'(<hp:secPr\b[^>]*textDirection=")[A-Z]+"', rb"\g<1>" + direction.encode() + b'"', part)
                assert n == 1
            z.writestr(info, part)
    return out.getvalue()


MM = 7200 / 25.4


def mm(v: float) -> int:
    return round(v * MM)


def edit_section(data: bytes, *changes: tuple[str, str]) -> bytes:
    """``data`` (HWPX) with each regular expression replaced once in section 0."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if info.filename.endswith("section0.xml"):
                text = part.decode()
                for pattern, new in changes:
                    text, n = re.subn(pattern, new, text, count=1)
                    assert n, pattern
                part = text.encode()
            z.writestr(info, part)
    return out.getvalue()


def geometry_document(kind: str = "plain", *, head: bool = False, columns: bool = False, numbers: bool = False) -> bytes:
    """A vertical section on 200 x 110 mm paper with margins left 20, right 10, top 15, bottom 12, header 6, footer 5 mm:
    header, footer, page number, a footnote and text. ``kind``: "plain" (an inline table), "float" (two floating
    tables, placed against the paper and against their paragraph), "table" (a table standing in the flow)."""
    page = PageSetup(width=mm(200), height=mm(110), margin_left=mm(20), margin_right=mm(10), margin_top=mm(15),
                     margin_bottom=mm(12), margin_header=mm(6), margin_footer=mm(5))
    doc = HwpxDocument(page)
    doc.add_header("머리말 ABC")
    doc.add_footer("꼬리말 ABC")
    doc.set_page_number("bottom_center")
    doc.add_paragraph("첫 문단입니다. ABC 12").add_footnote("각주의 글 ABC")
    if kind == "float":
        for text in ("종이", "문단"):
            doc.add_table(1, 1, data=[[text]], width=mm(30), treat_as_char=False)
    doc.add_paragraph("긴 문단은 끝에서 다음 줄로 넘어갑니다. 가나다라 마바사아 자차카타 파하. " * 6)
    if kind == "table":
        doc.add_table(6, 2, data=[["표", "나"]] * 6, width=mm(40), treat_as_char=False)
    if kind == "plain":
        doc.add_table(2, 2, data=[["표 가", "표 나"], ["표 다", "표 라"]], width=mm(40), treat_as_char=True)
    doc.add_paragraph("끝 문단. " + "이어지는 글입니다. " * 20)
    changes = [(r'(<hp:secPr[^>]*textDirection=")[A-Z]+', r"\g<1>VERTICAL")]
    if head:
        changes.append((r'textVerticalWidthHead="0"', 'textVerticalWidthHead="1"'))
    if columns:
        changes.append((r'colCount="1" sameSz="1" sameGap="0"', f'colCount="2" sameSz="1" sameGap="{mm(8)}"'))
    if numbers:
        changes += [(r'showLineNumber="0"', 'showLineNumber="1"'),
                    (r'(<hp:lineNumberShape[^>]*countBy=")\d+', r"\g<1>1"),
                    (r'(<hp:lineNumberShape[^>]*distance=")\d+', rf"\g<1>{mm(3)}")]
    data = edit_section(doc.to_bytes(), *changes)
    if kind != "float":
        return data
    specs = iter([("PAPER", "PAPER", 40, 60), ("PARA", "COLUMN", 10, 15)])

    def placed(m: re.Match) -> str:
        v, h, down, across = next(specs)
        tbl = re.sub(r'textWrap="[A-Z_]+"', 'textWrap="SQUARE"', m.group(0))
        return re.sub(r"<hp:pos [^>]*/>", f'<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="{int(v == "PARA")}" '
                      f'allowOverlap="0" holdAnchorAndSO="0" vertRelTo="{v}" horzRelTo="{h}" vertAlign="TOP" horzAlign="LEFT" '
                      f'vertOffset="{mm(down)}" horzOffset="{mm(across)}"/>', tbl)

    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if info.filename.endswith("section0.xml"):
                part = re.sub(r"<hp:tbl .*?</hp:tbl>", placed, part.decode(), flags=re.S).encode()
            z.writestr(info, part)
    return out.getvalue()
