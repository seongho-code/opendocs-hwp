"""Documents with vertical writing (세로쓰기) built for the tests: ``hp:subList textDirection`` is set in the XML of a
document made by the library, and the HWP 5.0 file is converted from that."""

from __future__ import annotations

import io
import re
import zipfile

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwp5.writer import hwpx_to_hwp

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
