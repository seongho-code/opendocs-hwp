"""A rich HWPX document made with the library writer, for the DOCX and ODT export and import tests."""
import struct

import zlib

from opendocs_hwp import HwpxDocument


def png(w=64, h=40, rgb=(200, 60, 60)) -> bytes:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def build() -> HwpxDocument:
    doc = HwpxDocument()
    doc.metadata.title = "내보내기 시험"
    doc.metadata.creator = "시험자"
    doc.add_header("머리말 글자")
    doc.add_footer("")
    doc.set_page_number("bottom_center")
    doc.add_paragraph("프로젝트 계획서", style="개요 1")
    doc.add_paragraph("1. 개요", style="개요 2")
    p = doc.add_paragraph("본문입니다. ")
    p.add_run("굵게", bold=True)
    p.add_run(" 기울임", italic=True)
    p.add_run(" 밑줄", underline=True)
    p.add_run(" 취소선", strikeout=True)
    p.add_run(" 빨강", color="#FF0000")
    p.add_run(" 윗첨자", superscript=True)
    p.add_run(" Hello 世界", size=14, font="맑은 고딕")
    p.add_footnote("각주 내용입니다.")
    doc.add_paragraph("가운데 정렬 문단", align="center", space_before=1000, space_after=1000, line_spacing=200)
    doc.add_paragraph("오른쪽 정렬, 들여쓰기", align="right", margin_left=2000, indent=1000)
    doc.add_bullet("글머리표 하나")
    doc.add_bullet("글머리표 둘", level=1)
    doc.add_numbered("번호 하나")
    doc.add_numbered("번호 둘")
    t = doc.add_table(3, 3, data=[["이름", "값", "비고"], ["가", "1", "a"], ["나", "2", "b"]], header_rows=1)
    t.merge(1, 1, 2, 1)
    t.cell(0, 0).background = "#DDEEFF"
    t.cell(2, 2).text = "병합 시험"
    doc.add_paragraph("표 뒤 문단", page_break=False)
    doc.add_picture(png(), width=6000)
    doc.add_paragraph("쪽 나눔 뒤 문단", page_break=True)
    doc.add_paragraph("마지막 문단 " + "긴 글 " * 40)
    return doc



