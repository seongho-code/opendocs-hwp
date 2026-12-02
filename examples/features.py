"""Generate a sample exercising tables, pictures, headers/footers, notes and lists.

    python examples/features.py out/features.hwpx
    python examples/features.py out/features.hwp     # HWP 5.0
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

from opendocs_hwp import HwpxDocument, units, validate_hwp, validate_hwpx


def gradient_png(width: int = 160, height: int = 80) -> bytes:
    """A small RGB gradient PNG built with the standard library."""
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            row += bytes((40 + 200 * x // width, 80 + 150 * y // height, 200))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + chunk(b"IEND", b"")
    )


def build() -> HwpxDocument:
    doc = HwpxDocument()
    doc.metadata.title = "opendocs-hwp 기능 예제"

    header = doc.add_header("opendocs-hwp 기능 예제", align="right", size=9, color="#666666")
    footer = doc.add_footer(align="center")
    footer.paragraphs[0].add_run("- ")
    footer.paragraphs[0].add_page_number()
    footer.paragraphs[0].add_run(" -")
    _ = header

    doc.add_paragraph("표", style="개요 1")
    table = doc.add_table(
        3,
        3,
        data=[["항목", "수량", "비고"], ["사과", "3", ""], ["배", "5", "제철"]],
        header_rows=1,
        align="center",
    )
    for c in range(3):
        table.cell(0, c).background = "#D9E2F3"
    table.cell(2, 2).vertical_align = "bottom"
    p = table.cell(1, 2).paragraphs[0]
    p.add_run("굵게", bold=True)

    doc.add_paragraph("셀 병합", style="개요 1")
    merged = doc.add_table(3, 4, data=[["A", "B", "C", "D"], ["E", "F", "G", "H"], ["I", "J", "K", "L"]])
    merged.merge(0, 0, 0, 1).background = "#FFF2CC"  # A+B
    merged.merge(1, 2, 2, 3)  # G H / K L
    merged.cell(1, 2).add_paragraph("셀 안의 둘째 문단", italic=True)

    doc.add_paragraph("그림", style="개요 1")
    doc.add_picture(gradient_png(), align="center")
    p = doc.add_paragraph("글자처럼 취급한 작은 그림: ")
    p.add_picture(gradient_png(32, 16), height=units.pt(10))
    p.add_run(" 뒤 문장")

    doc.add_paragraph("각주와 미주", style="개요 1")
    p = doc.add_paragraph("각주가 달린 문장입니다")
    p.add_footnote("첫 번째 각주 내용입니다.")
    p.add_run(". 미주도 있습니다")
    p.add_endnote("미주 내용입니다.")
    p.add_run(".")
    doc.add_paragraph("두 번째 각주").add_footnote("두 번째 각주 내용입니다.")

    doc.add_paragraph("목록", style="개요 1")
    doc.add_bullet("글머리표 1")
    doc.add_bullet("글머리표 2 (수준 2)", level=1)
    doc.add_bullet("글머리표 3")
    doc.add_numbered("번호 1")
    doc.add_numbered("번호 2")
    doc.add_numbered("번호 2-1", level=1)
    doc.add_numbered("번호 3")
    doc.add_numbered("새 목록 1", restart=True)

    doc.add_paragraph("쪽을 넘는 긴 표", style="개요 1", page_break=True)
    long_rows = 45
    doc.add_table(long_rows, 2, data=[[f"{i + 1}행", f"값 {i + 1}"] for i in range(long_rows)], header_rows=1)
    doc.add_paragraph("긴 표 다음 문단")
    return doc


def main() -> int:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "out/features.hwpx")
    target.parent.mkdir(parents=True, exist_ok=True)
    build().save(target)
    issues = validate_hwp(target) if target.suffix.lower() == ".hwp" else validate_hwpx(target)
    for issue in issues:
        print(issue)
    print(f"wrote {target} ({target.stat().st_size} bytes, {len(issues)} issue(s))")
    return 1 if any(i.severity == "error" for i in issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
