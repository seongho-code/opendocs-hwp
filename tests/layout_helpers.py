"""Documents with stored line layouts and column definitions for the layout tests.

Hancom-saved files are not shipped, so a document made by HwpxDocument gets the
line segments (``hp:linesegarray`` / ``PARA_LINE_SEG``) and column definitions
that 한글 would have written, patched in afterwards.
"""

from __future__ import annotations

import re
import struct

from helpers import read_part, rebuild_zip
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile

BODY_WIDTH = 42520  # A4 with the default margins


def hwpx_with_lines(data: bytes, paragraphs: list[list[tuple[int, int]]], *, width: int = BODY_WIDTH) -> bytes:
    """Give the top-level paragraphs a ``hp:linesegarray``: per paragraph (textpos, vertpos) per line."""
    xml = read_part(data, "Contents/section0.xml").decode()
    out: list[str] = []
    depth = k = pos = 0
    for m in re.finditer(r"<hp:p[ >]|</hp:p>", xml):
        if m.group().startswith("</"):
            depth -= 1
            if depth == 0:
                segs = paragraphs[k]
                k += 1
                lines = "".join(
                    f'<hp:lineseg textpos="{t}" vertpos="{v}" vertsize="1000" textheight="1000" baseline="850" '
                    f'spacing="600" horzpos="0" horzsize="{width}" flags="393216"/>' for t, v in segs)
                out.append(xml[pos:m.start()] + f"<hp:linesegarray>{lines}</hp:linesegarray>")
                pos = m.start()
        else:
            depth += 1
    assert k == len(paragraphs), (k, len(paragraphs))
    out.append(xml[pos:])
    return rebuild_zip(data, replace={"Contents/section0.xml": "".join(out).encode()})


def hwpx_with_columns(data: bytes, count: int, gap: int = 2000, line: str | None = "SOLID") -> bytes:
    """Replace the single-column ``hp:colPr`` of the first paragraph with ``count`` equal columns."""
    xml = read_part(data, "Contents/section0.xml").decode()
    colline = f'<hp:colLine type="{line}" width="0.12 mm" color="#000000"/>' if line else ""
    new, n = re.subn(r"<hp:colPr [^>]*/>", (
        f'<hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="{count}" sameSz="1" sameGap="{gap}">'
        f"{colline}</hp:colPr>"), xml, count=1)
    assert n == 1
    return rebuild_zip(data, replace={"Contents/section0.xml": new.encode()})


def hwp_with_lines(data: bytes, paragraphs: list[list[tuple[int, int]]], *, width: int = BODY_WIDTH) -> bytes:
    """HWP 5.0 bytes with real-looking PARA_LINE_SEG records (text positions count 8 per control)."""
    f = HwpFile.open(data)
    paras = f.paragraphs
    assert len(paras) == len(paragraphs), (len(paras), len(paragraphs))
    for p, segs in zip(paras, paragraphs):
        rec = p._own(R.TAG_PARA_LINE_SEG)
        rec.data = b"".join(struct.pack("<9i", t, v, 1000, 1000, 850, 600, 0, width, 0x60000) for t, v in segs)
        fields = list(struct.unpack_from("<IIHBBHHHI", p.header.data))
        fields[7] = len(segs)
        p.header.data = struct.pack("<IIHBBHHHI", *fields) + p.header.data[22:]
        p.section._changed()
    return f.to_bytes()
