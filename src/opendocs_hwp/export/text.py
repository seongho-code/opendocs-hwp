"""Plain text (.txt): ``export(source, **options) -> bytes`` (see ``export/__init__.py``).

One line per paragraph (a paragraph's line breaks stay line breaks), tables as tab separated rows (a merged cell
fills its first slot, the slots it covers are empty), list and outline numbers as 한글 shows them, text boxes as
paragraphs, notes at the end as ``[1] text``. Pictures, shapes and charts have no text and are left out; an equation is
its script. Encodings: UTF-8 (the default), UTF-8 with BOM, UTF-16LE with BOM (한글's "유니코드") and CP949 (한글's ANSI;
a character it cannot hold becomes ``?``).
"""

from __future__ import annotations

from typing import Any

from ..docir import Box, Br, Doc, Equation, Image, Link, NoteRef, Para, Ruby, Table, Text
from . import COMMON_OPTIONS, build_doc, check_options

OPTIONS = [
    {"id": "encoding", "label": "인코딩", "type": "choice", "default": "utf-8",
     "choices": [["utf-8", "UTF-8"], ["utf-8-bom", "UTF-8 (BOM 포함)"], ["utf-16", "유니코드 UTF-16 (BOM 포함)"],
                 ["cp949", "한글 ANSI (CP949)"]]},
    {"id": "newline", "label": "줄 바꿈", "type": "choice", "default": "lf",
     "choices": [["lf", "LF (macOS, Linux)"], ["crlf", "CRLF (Windows)"]]},
    *COMMON_OPTIONS,
]

ENCODERS = {"utf-8": ("utf-8", b""), "utf-8-bom": ("utf-8", b"\xef\xbb\xbf"), "utf-16": ("utf-16-le", b"\xff\xfe"),
            "cp949": ("cp949", b"")}


def inline(items: list, numbers: bool = True) -> str:
    out: list[str] = []
    for it in items:
        if isinstance(it, Text):
            out.append(it.text)
        elif isinstance(it, Br):
            out.append("\n")
        elif isinstance(it, Link):
            out.append(inline(it.children))
        elif isinstance(it, NoteRef):
            out.append(f"[{it.number}]")
        elif isinstance(it, Equation):
            out.append(it.script)
        elif isinstance(it, Ruby):
            out.append(it.base)
        elif isinstance(it, Image):
            pass
    return "".join(out)


def para_line(p: Para, numbers: bool) -> str:
    text = inline(p.inlines)
    if p.list is not None and p.list.label and (numbers or not p.heading):
        pad = "  " * p.list.level if not p.heading else ""
        return f"{pad}{p.list.label} {text}" if text else f"{pad}{p.list.label}"
    return text


def blocks_lines(blocks: list, numbers: bool) -> list[str]:
    lines: list[str] = []
    for b in blocks:
        if isinstance(b, Para):
            lines.append(para_line(b, numbers))
        elif isinstance(b, Box):
            lines.extend(blocks_lines(b.blocks, numbers))
        elif isinstance(b, Table):
            lines.extend(p.text() for p in b.caption)
            for row in b.grid():
                cells = []
                for c in row:
                    cells.append(" ".join(" ".join(blocks_lines(c.blocks, numbers)).split("\n")) if c else "")
                lines.append("\t".join(x.replace("\t", " ") for x in cells))
    return lines


def render(doc: Doc, *, numbers: bool = True) -> str:
    lines: list[str] = []
    if doc.headers:
        lines.extend(blocks_lines(doc.headers, numbers))
        lines.append("")
    lines.extend(blocks_lines(doc.blocks, numbers))
    if doc.notes:
        lines.append("")
        for n in doc.notes:
            lines.append(f"[{n.number}] " + " ".join(blocks_lines(n.blocks, numbers)).replace("\n", " "))
    if doc.footers:
        lines.append("")
        lines.extend(blocks_lines(doc.footers, numbers))
    return "\n".join(lines) + "\n"


def export(source: Any, *, assets: dict | None = None, name: str = "", binary=None,
           warnings: list | None = None, **options) -> bytes:
    opt = check_options(OPTIONS, options)
    doc = build_doc(source, headers=opt["headers"], numbers=opt["numbers"])
    if warnings is not None:
        warnings.extend(doc.warnings)
    text = render(doc, numbers=opt["numbers"])
    if opt["newline"] == "crlf":
        text = text.replace("\n", "\r\n")
    codec, bom = ENCODERS[opt["encoding"]]
    return bom + text.encode(codec, errors="replace")
