"""Helpers for the export/import tests: a document with a bit of everything, a PNG, an HTML balance checker."""

from __future__ import annotations

import re
import struct
import zlib
from html.parser import HTMLParser

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


def png(width: int = 3, height: int = 2, color=(200, 30, 30)) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(color) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def rich_document() -> bytes:
    """HWPX bytes: heading, formatted text, lists, a table with a merged cell, a picture, a note, code lines."""
    d = HwpxDocument()
    d.add_paragraph("문서 제목", style="개요 1")
    d.add_paragraph("소제목", style="개요 2")
    p = d.add_paragraph("본문 ")
    p.add_run("굵게", bold=True)
    p.add_run(" ")
    p.add_run("기울임", italic=True)
    p.add_run(" ")
    p.add_run("밑줄", underline=True)
    p.add_run(" ")
    p.add_run("취소", strikeout=True)
    p.add_run(" H")
    p.add_run("2", subscript=True)
    p.add_run("O x")
    p.add_run("2", superscript=True)
    p.add_run(" ")
    p.add_run("빨강", color="#FF0000", size=14)
    p.add_run("\n줄바꿈 뒤\t탭")
    p.add_footnote("각주 내용입니다.")
    d.add_paragraph("가운데 정렬", align="center")
    d.add_bullet("글머리 하나")
    d.add_bullet("글머리 둘")
    d.add_numbered("번호 하나")
    d.add_numbered("번호 둘")
    t = d.add_table(3, 3, data=[["머리1", "머리2", "머리3"], ["가", "나", "다"], ["라", "마", "바"]], header_rows=1)
    t.merge(1, 0, 2, 0)
    t.cell(1, 1).background = "#FFFF00"
    d.add_picture(png())
    d.add_paragraph("<script>alert(1)</script> & \"따옴표\" <b>태그</b>")
    d.add_paragraph("print('코드')", font="Courier New")
    d.add_paragraph("    return 1 * 2", font="Courier New")
    d.add_paragraph("마지막 문단")
    return d.to_bytes()


class Balance(HTMLParser):
    """Checks that the tags of a page balance (the page is ours: every non-void tag is closed, in order)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.errors: list[str] = []
        self.tags: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            self.errors.append(f"end tag of void element {tag}")
        elif not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1] if self.stack else None}")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
        else:
            self.stack.pop()


def check_html(data: bytes) -> Balance:
    text = data.decode("utf-8")  # valid UTF-8
    assert text.startswith("<!DOCTYPE html>")
    b = Balance()
    b.feed(text)
    b.close()
    assert not b.errors, b.errors[:5]
    assert not b.stack, b.stack
    return b


def text_lines(data: bytes) -> list[str]:
    """The text of an HWPX document as non-empty stripped lines (what a round trip must keep)."""
    from opendocs_hwp.export import text

    return [x.strip() for x in text.export(data).decode("utf-8").split("\n") if x.strip()]


def tables_of(model: dict) -> list[dict]:
    out = []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "table":
                    out.append(it)
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    for sec in model["sections"]:
        visit(sec["paragraphs"])
    return out


def table_shape(data: bytes) -> list[tuple]:
    """[(rows, cols, [(row, col, rowSpan, colSpan, text)])] of the tables of an HWPX document."""
    model = load(data).export()
    result = []
    for t in tables_of(model):
        cells = []
        for lst in t["lists"]:
            if "row" in lst:
                txt = " ".join("".join(i.get("t", "") for i in p["items"]) for p in lst["paragraphs"]).strip()
                cells.append((lst["row"], lst["col"], lst["rowSpan"], lst["colSpan"], txt))
        result.append((t["rows"], t["cols"], sorted(cells)))
    return result


def strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)
