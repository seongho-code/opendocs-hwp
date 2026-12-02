"""Synthetic large documents for the editor performance benchmark (tests/test_editor_perf.py)."""

from __future__ import annotations

import struct
import zlib

from opendocs_hwp import HwpxDocument

WORDS = ("한글 문서 편집기 속도 측정을 위한 임의의 문장입니다 가나다라마바사 hello world performance layout "
         "페이지 문단 줄바꿈 표시 확인 테스트 데이터").split()


def png(w: int = 40, h: int = 30) -> bytes:
    raw = b"".join(b"\x00" + b"".join(bytes([(x * 7) % 256, (y * 5) % 256, 200]) for x in range(w)) for y in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def sentence(k: int, n: int) -> str:
    return " ".join(WORDS[(k * 7 + j * 3) % len(WORDS)] for j in range(n)) + f" #{k}."


def build(pages: int, *, fmt: str = "hwpx") -> bytes:
    """About `pages` pages of mixed paragraphs, tables, pictures, footnotes and a header/footer."""
    doc = HwpxDocument()
    doc.add_header("성능 시험 머리말")
    doc.add_footer("꼬리말")
    doc.set_page_number()
    img = png()
    k = 0
    for pg in range(round(pages * 1.43)):  # one loop is about 0.7 of a page
        doc.add_paragraph(f"제 {pg + 1} 쪽 제목", bold=True, size=14)
        for _ in range(9):
            p = doc.add_paragraph(sentence(k, 14 + (k % 5) * 6))
            if k % 23 == 5:
                p.add_footnote(f"각주 {k}")
            k += 1
        if pg % 5 == 2:
            doc.add_table(3, 3, data=[[sentence(k + r * 3 + c, 3) for c in range(3)] for r in range(3)])
        if pg % 17 == 9:
            doc.add_picture(img, width=6000, align="center")
    return doc.to_hwp_bytes() if fmt == "hwp" else doc.to_bytes()
