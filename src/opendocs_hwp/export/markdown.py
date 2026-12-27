"""Markdown (.md): ``export(source, **options) -> bytes`` (see ``export/__init__.py``).

CommonMark with GFM tables, strike-through and footnotes. Outline levels are ``#`` headings (level 7 is ``######``);
lists are ``-`` or ``1.`` (a numbering whose label is not a plain number, like ``가.``, is written as a ``-`` list with
the label as text); bold ``**``, italic ``*``, strike ``~~``; underline, superscript and subscript are the HTML
elements ``<u> <sup> <sub>`` (CommonMark allows inline HTML); colours, sizes and faces are dropped. Links and pictures
are ``[text](url)`` and ``![alt](src)`` (pictures as files in ``<name>_files`` or as ``data:`` URIs, option
``images``; repeated ``data:`` URIs stop at ``walk.MAX_EMBEDDED`` with a warning); notes are ``[^1]`` with ``[^1]: text`` at the end; an equation is a code span with its script.
Paragraphs set in a fixed-width face are fenced code blocks whose text is written untouched (no escaping).

A table's first row is its header row (GFM needs one). A merged cell is written in its first slot and the slots it
covers stay empty; an HTML comment after the table says so. Text boxes follow their anchor as paragraphs.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from ..docir import (Box, Br, Doc, Equation, Image, Link, NoteRef, Para, Ruby, Table, Text, block_text, inline_text,
                     merge_runs)
from . import COMMON_OPTIONS, build_doc, check_options
from .walk import DataUris, format_number, safe_target

OPTIONS = [
    {"id": "images", "label": "그림", "type": "choice", "default": "files",
     "choices": [["files", "'이름_files' 폴더에 따로 저장"], ["data", "파일 안에 포함 (data URI)"], ["none", "넣지 않음"]]},
    *COMMON_OPTIONS,
]

EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/bmp": "bmp"}
_SPECIAL = re.compile(r"([\\`*_\[\]<>~&])")
_BLOCK_START = [
    (re.compile(r"^(\s*)(#{1,6})(\s|$)"), r"\1\\\2\3"),
    (re.compile(r"^(\s*)([-+])(\s|$)"), r"\1\\\2\3"),
    (re.compile(r"^(\s*)(-{3,}|={1,})\s*$"), lambda m: m.group(1) + "\\" + m.group(2)),
    (re.compile(r"^(\s*)(\d{1,9})([.)])(\s|$)"), r"\1\2\\\3\4"),
]


def escape(text: str, table: bool = False) -> str:
    text = _SPECIAL.sub(r"\\\1", text)
    return text.replace("|", "\\|") if table else text


def block_escape(line: str) -> str:
    line = line.lstrip(" \t")
    for pattern, repl in _BLOCK_START:
        line = pattern.sub(repl, line, count=1)
    return line


def code_span(text: str) -> str:
    ticks = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * (ticks + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


class Writer:
    def __init__(self, doc: Doc, *, images: str, numbers: bool, assets: dict | None, name: str) -> None:
        self.doc = doc
        self.images = images
        self.numbers = numbers
        self.assets = assets
        self.folder = f"{name}_files" if name else "files"
        self.stored: dict[bytes, str] = {}
        self.embedded = DataUris()
        self.merged = 0

    def image_src(self, img: Image) -> str | None:
        if self.images == "none":
            return None
        if self.images == "files" and self.assets is not None:
            if img.data not in self.stored:
                path = f"{self.folder}/image{len(self.stored) + 1}.{EXT.get(img.mime, 'bin')}"
                self.assets[path] = img.data
                self.stored[img.data] = path
            return urllib.parse.quote(self.stored[img.data])
        return self.embedded.get(img)

    # -- inline -------------------------------------------------------------------------------------------------

    def run(self, text: str, st, *, heading: bool, table: bool) -> str:
        core = text.strip(" \t")
        if not core:
            return text
        lead, trail = text[: len(text) - len(text.lstrip(" \t"))], text[len(text.rstrip(" \t")):]
        out = escape(core, table)
        if st.sub:
            out = f"<sub>{out}</sub>"
        if st.sup:
            out = f"<sup>{out}</sup>"
        if st.underline:
            out = f"<u>{out}</u>"
        if st.strike:
            out = f"~~{out}~~"
        if st.italic and not heading:
            out = f"*{out}*"
        if st.bold and not heading:
            out = f"**{out}**"
        return lead + out + trail

    def inline(self, items: list, *, heading: bool = False, table: bool = False, in_link: bool = False) -> str:
        out: list[str] = []
        br = "<br>" if table else ("\u0001" if not heading else " ")
        for it in merge_runs(items):
            if isinstance(it, Text):
                segs = it.text.split("\n")
                out.append(br.join(self.run(s, it.style, heading=heading, table=table) for s in segs))
            elif isinstance(it, Br):
                out.append(br)
            elif isinstance(it, Link):
                href = safe_target(it.target)
                inner = self.inline(it.children, heading=heading, table=table, in_link=True)
                if href and not in_link and inner.strip():
                    dest = f"<{href}>" if re.search(r"[\s()<>]", href) else href
                    out.append(f"[{inner}]({dest})")
                else:
                    out.append(inner)
            elif isinstance(it, Image):
                src = self.image_src(it)
                if src is not None:
                    out.append(f"![{escape(it.alt or '그림', table)}]({src})")
            elif isinstance(it, NoteRef):
                out.append(f"[^{it.number}]")
            elif isinstance(it, Equation):
                out.append(code_span(it.script.replace("\n", " ")))
            elif isinstance(it, Ruby):
                out.append(escape(it.base, table))
        return "".join(out)

    def lines(self, text: str) -> str:
        """The inline text of a paragraph as lines (a hard break is a backslash at the line end)."""
        parts = text.split("\u0001")
        parts = [block_escape(x) for x in parts]
        return "\\\n".join(parts)

    # -- blocks -------------------------------------------------------------------------------------------------

    def render_blocks(self, blocks: list) -> list[str]:
        chunks: list[str] = []
        i = 0
        run_levels: list[int] | None = None  # effective levels of the list items being written
        run_kind: bool | None = None  # ordered or not, for the items of level 0
        while i < len(blocks):
            b = blocks[i]
            if isinstance(b, Para) and b.list is not None and not b.heading:
                if run_levels is not None and b.list.level == 0 and b.list.ordered != run_kind:
                    run_levels = None  # a bullet list after a numbered one (or the other way) is a list of its own
                item, levels = self.list_item(b, run_levels)
                if run_levels is not None and chunks:
                    chunks[-1] += "\n" + item  # a tight list: no blank line between the items
                else:
                    chunks.append(item)
                if run_levels is None or b.list.level == 0:
                    run_kind = b.list.ordered
                run_levels = levels
                i += 1
                continue
            run_levels = None
            if isinstance(b, Para) and b.kind == "code" and not b.heading:
                j = i
                lines = []
                while j < len(blocks) and isinstance(blocks[j], Para) and blocks[j].kind == "code":
                    lines.append(inline_text(blocks[j].inlines))
                    j += 1
                body = "\n".join(lines)
                ticks = max((len(m) for m in re.findall(r"`+", body)), default=0)
                fence = "`" * max(3, ticks + 1)
                chunks.append(f"{fence}\n{body}\n{fence}")
                i = j
                continue
            if isinstance(b, Para):
                text = self.para(b)
                if text:
                    chunks.append(text)
            elif isinstance(b, Table):
                chunks.extend(self.table(b))
            elif isinstance(b, Box):
                inner = self.render_blocks(b.blocks)
                if inner:
                    chunks.append(f"<!-- {b.what.replace('-', ' ')} -->")
                    chunks.extend(inner)
            i += 1
        return chunks

    def para(self, p: Para) -> str:
        if p.heading:
            level = min(p.heading, 6)
            label = f"{p.list.label} " if p.list is not None and p.list.label and self.numbers else ""
            text = (escape(label) if label else "") + self.inline(p.inlines, heading=True)
            text = " ".join(text.split())
            return f"{'#' * level} {text}" if text else ""
        text = self.inline(p.inlines)
        if not text.replace("\u0001", "").strip():
            return ""
        if p.kind == "caption":
            return "\\\n".join(f"*{x.strip()}*" if x.strip() else "" for x in text.split("\u0001"))
        if p.list is not None and p.list.label:  # (not reached for native lists: kept for a label-only paragraph)
            text = escape(p.list.label) + " " + text
        return self.lines(text)

    def list_item(self, p: Para, levels: list[int] | None) -> tuple[str, list[int]]:
        info = p.list
        assert info is not None
        levels = levels or []
        eff = min(info.level, (levels[-1] + 1) if levels else 0)
        levels = [lv for lv in levels if lv < eff] + [eff]
        if info.ordered and info.label == format_number(info.start, info.numfmt) + "." and info.numfmt == "DIGIT":
            marker = f"{info.start}. "
            label = ""
        else:
            marker = "- "
            label = escape(info.label) + " " if info.label and info.ordered else ""
        text = self.inline(p.inlines)
        indent = "    " * eff
        body = (label + text).split("\u0001")
        first = block_escape(body[0]) if not label else body[0]
        rest = [(" " * len(marker)) + indent + block_escape(x) for x in body[1:]]
        return "\n".join([indent + marker + first] + [r.rstrip() for r in rest]) if text or label else indent + marker.rstrip(), levels

    def table(self, t: Table) -> list[str]:
        out: list[str] = []
        for p in t.caption:
            text = self.para(p)
            if text:
                out.append(text)
        grid = t.grid()
        if not grid or not grid[0]:
            return out
        merged = sum(1 for c in t.cells if c.rowspan > 1 or c.colspan > 1)

        def cell_text(c) -> str:
            if c is None:
                return ""
            parts = []
            for b in c.blocks:
                if isinstance(b, Para):
                    s = self.inline(b.inlines, table=True)
                    if b.list is not None and b.list.label:
                        s = escape(b.list.label, True) + " " + s
                    if s.strip():
                        parts.append(s.strip())
                else:
                    flat = block_text([b], " / ") if not isinstance(b, Box) else block_text(b.blocks, " / ")
                    if flat.strip():
                        parts.append(escape(" ".join(flat.split()), True))
            return "<br>".join(parts)

        rows = [[cell_text(c) for c in row] for row in grid]
        width = t.cols
        lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        out.append("\n".join(lines))
        if merged:
            out.append(f"<!-- 병합된 셀 {merged}개를 펼쳐서 나타냈습니다: 합쳐진 칸의 내용은 첫 칸에 있고 나머지 칸은 비어 있습니다 -->")
        return out

    def render(self) -> str:
        chunks: list[str] = []
        if self.doc.headers:
            chunks.extend(self.render_blocks(self.doc.headers))
            chunks.append("---")
        chunks.extend(self.render_blocks(self.doc.blocks))
        if self.doc.footers:
            chunks.append("---")
            chunks.extend(self.render_blocks(self.doc.footers))
        for n in self.doc.notes:
            inner = self.render_blocks(n.blocks)
            if not inner:
                inner = [""]
            body = ("\n\n" + "    ").join(c.replace("\n", "\n    ") for c in inner)
            chunks.append(f"[^{n.number}]: {body}".rstrip())
        # note definitions follow each other without a blank line between them being needed; keep one for clarity
        text = "\n\n".join(c for c in chunks if c is not None)
        if self.doc.skipped:
            counts: dict[str, int] = {}
            for k in self.doc.skipped:
                counts[k] = counts.get(k, 0) + 1
            text += "\n\n<!-- 내보내지 못한 개체: " + ", ".join(
                f"{k.replace('-', ' ').replace('<', ' ').replace('>', ' ')} {n}" for k, n in sorted(counts.items())) + " -->"
        return text.strip("\n") + "\n"


def export(source: Any, *, assets: dict | None = None, name: str = "", binary=None,
           warnings: list | None = None, **options) -> bytes:
    opt = check_options(OPTIONS, options)
    doc = build_doc(source, binary=binary, headers=opt["headers"], numbers=opt["numbers"])
    if warnings is not None:
        warnings.extend(doc.warnings)
    stem = re.sub(r"[^\w.\-가-힣 ]", "_", name).strip() or "document"
    writer = Writer(doc, images=opt["images"], numbers=opt["numbers"], assets=assets, name=stem)
    text = writer.render()
    if warnings is not None:
        warnings.extend(writer.embedded.warnings())
    return text.encode("utf-8", errors="replace")
