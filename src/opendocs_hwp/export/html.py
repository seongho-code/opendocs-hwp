"""HTML (.html): ``export(source, **options) -> bytes`` (see ``export/__init__.py``).

One self-contained HTML5 file in UTF-8. What is written:

* paragraphs (``<p>``) with alignment, margins, first-line indent, spacing and line height; outline levels as
  ``<h1>``..``<h6>`` (level 7 is ``<h6>``); paragraphs set in a fixed-width face as ``<pre><code>``;
* characters: face, size, colour, highlight, bold, italic, underline, strike-through, superscript, subscript (the
  look is in a ``<style>`` block as classes; bold/italic/... are the elements ``b i u s sup sub``);
* tables with ``rowspan``/``colspan``, ``<th>`` for header cells, column widths, cell borders and fills (the line
  type is approximated by ``solid``/``dashed``/``dotted``/``double``); captions as ``<caption>``;
* lists as ``<ol>``/``<ul>`` when the numbering is the plain ``1.`` / ``a.`` / ``i.`` kind, otherwise the label 한글
  shows (``가.``, ``①``, ``제1조``) is written as text in a list without markers (option ``lists``: ``text`` writes
  every label as text);
* hyperlinks (only http, https, ftp, mailto and in-page targets: nothing like ``javascript:`` is ever written),
  notes as a numbered list with links both ways, page breaks as ``page-break-before: always``, equations as their
  script text in ``<code class="equation">``, text boxes as ``<div class="box">``; shapes and charts are listed in a
  comment at the end;
* pictures as ``data:`` URIs (the default) or files in a ``<name>_files`` folder (option ``images``; the editor
  writes the folder, a caller gets the files in the ``assets`` dict). A data URI is repeated at every use, so the repeats
  of a picture stop at ``walk.MAX_EMBEDDED`` with a warning;

Every text and attribute value is escaped.
"""

from __future__ import annotations

import html
import re
import urllib.parse
from typing import Any

from ..docir import (Box, Br, Doc, Equation, Image, Link, ListInfo, NoteRef, Para, Ruby, Style, Table, Text, merge_runs)
from . import COMMON_OPTIONS, build_doc, check_options
from .walk import DataUris, format_number, safe_target

OPTIONS = [
    {"id": "images", "label": "그림", "type": "choice", "default": "data",
     "choices": [["data", "파일 안에 포함 (data URI)"], ["files", "'이름_files' 폴더에 따로 저장"], ["none", "넣지 않음"]]},
    {"id": "lists", "label": "목록", "type": "choice", "default": "native",
     "choices": [["native", "ol/ul 목록"], ["text", "번호를 글자로"]]},
    *COMMON_OPTIONS,
]

ALIGN_CSS = {"JUSTIFY": "justify", "LEFT": "left", "RIGHT": "right", "CENTER": "center", "DISTRIBUTE": "justify",
             "DISTRIBUTE_SPACE": "justify"}
LINE_CSS = {"SOLID": "solid", "DOT": "dashed", "LONG_DASH": "dashed", "DASH": "dotted", "DASH_DOT": "dashed",
            "DASH_DOT_DOT": "dashed", "CIRCLE": "dotted", "DOUBLE_SLIM": "double", "SLIM_THICK": "double",
            "THICK_SLIM": "double", "SLIM_THICK_SLIM": "double", "WAVE": "solid", "DOUBLEWAVE": "double"}
NATIVE_OL = {"DIGIT": "1", "ROMAN_CAPITAL": "I", "ROMAN_SMALL": "i", "LATIN_CAPITAL": "A", "LATIN_SMALL": "a"}
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/bmp": "bmp"}
PX_PER_HWPUNIT = 96 / 7200


def glue(out: list[str], text: str) -> None:
    """``text`` joined to the last piece of ``out`` (the pieces are written one per line)."""
    if out:
        out[-1] += text
    else:
        out.append(text)


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def attr(text: str) -> str:
    return html.escape(text, quote=True)


def css_font(name: str) -> str:
    return "'" + re.sub(r"[^\w .\-가-힣]", "", name).replace("'", "") + "'"


class Writer:
    def __init__(self, doc: Doc, *, images: str, lists: str, numbers: bool, assets: dict | None, name: str) -> None:
        self.doc = doc
        self.images = images
        self.lists = lists
        self.numbers = numbers
        self.assets = assets
        self.folder = f"{name}_files" if name else "files"
        self.classes: dict[str, str] = {}
        self.stored: dict[bytes, str] = {}
        self.embedded = DataUris()
        self.out: list[str] = []

    # -- helpers ------------------------------------------------------------------------------------------------

    def cls(self, css: str) -> str:
        if not css:
            return ""
        if css not in self.classes:
            self.classes[css] = f"c{len(self.classes) + 1}"
        return self.classes[css]

    def class_attr(self, css: str, *extra: str) -> str:
        names = [n for n in (*extra, self.cls(css)) if n]
        return f' class="{" ".join(names)}"' if names else ""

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

    def style_css(self, st: Style) -> str:
        parts = []
        if st.face:
            parts.append(f"font-family:{css_font(st.face)}")
        if st.size:
            parts.append(f"font-size:{st.size:g}pt")
        if st.color:
            parts.append(f"color:{st.color}")
        if st.shade:
            parts.append(f"background-color:{st.shade}")
        return ";".join(parts)

    def inline(self, items: list, *, bold_implied: bool = False, in_link: bool = False) -> str:
        out: list[str] = []
        for it in merge_runs(items):
            if isinstance(it, Text):
                body = esc(it.text).replace("\n", "<br>")
                st = it.style
                css = self.style_css(st)
                if css:
                    body = f"<span{self.class_attr(css)}>{body}</span>"
                for on, tag in ((st.sub, "sub"), (st.sup, "sup"), (st.strike, "s"), (st.underline, "u"),
                                (st.italic, "i"), (st.bold and not bold_implied, "b")):
                    if on:
                        body = f"<{tag}>{body}</{tag}>"
                out.append(body)
            elif isinstance(it, Br):
                out.append("<br>")
            elif isinstance(it, Link):
                href = safe_target(it.target)
                inner = self.inline(it.children, bold_implied=bold_implied, in_link=True)
                if href and not in_link:
                    out.append(f'<a href="{attr(href)}">{inner}</a>')
                else:
                    out.append(inner)
            elif isinstance(it, Image):
                src = self.image_src(it)
                if src is None:
                    out.append("<!-- 그림 -->")
                    continue
                size = ""
                if it.width and it.height:
                    size = f' width="{max(1, round(it.width * PX_PER_HWPUNIT))}" height="{max(1, round(it.height * PX_PER_HWPUNIT))}"'
                out.append(f'<img src="{attr(src)}" alt="{attr(it.alt or "그림")}"{size}>')
            elif isinstance(it, NoteRef):
                n = it.number
                out.append(f'<sup class="fnref"><a id="fnref{n}" href="#fn{n}" role="doc-noteref">[{n}]</a></sup>')
            elif isinstance(it, Equation):
                out.append(f'<code class="equation" title="수식">{esc(it.script)}</code>')
            elif isinstance(it, Ruby):
                out.append(f"<ruby>{esc(it.base)}<rt>{esc(it.text)}</rt></ruby>")
        return "".join(out)

    # -- blocks -------------------------------------------------------------------------------------------------

    def para_css(self, p: Para, *, in_list: bool = False) -> str:
        parts = []
        if p.align and p.align in ALIGN_CSS and ALIGN_CSS[p.align] != "left":
            parts.append(f"text-align:{ALIGN_CSS[p.align]}")
        if not in_list:
            if p.left > 0:
                parts.append(f"margin-left:{p.left / 100:g}pt")
            if p.indent:
                parts.append(f"text-indent:{p.indent / 100:g}pt")
        if p.right > 0:
            parts.append(f"margin-right:{p.right / 100:g}pt")
        if p.before > 0:
            parts.append(f"margin-top:{p.before / 100:g}pt")
        if p.after > 0:
            parts.append(f"margin-bottom:{p.after / 100:g}pt")
        if p.line_percent and p.line_percent != 160 and 50 <= p.line_percent <= 500:
            parts.append(f"line-height:{p.line_percent / 100:g}")
        if p.page_break:
            parts.append("page-break-before:always;break-before:page")
        return ";".join(parts)

    def label_span(self, p: Para) -> str:
        if p.list is not None and p.list.label and self.numbers and p.heading:
            return f'<span class="num">{esc(p.list.label)}</span> '
        return ""

    def blocks(self, blocks: list, out: list[str]) -> None:
        i = 0
        open_lists: list[list] = []  # [tag, level, expected next number, li open]

        def close_lists(to_level: int = -1) -> None:
            while open_lists and open_lists[-1][1] > to_level:
                tag, _, _, li_open, _ = open_lists.pop()
                glue(out, ("</li>" if li_open else "") + f"</{tag}>")

        while i < len(blocks):
            b = blocks[i]
            if isinstance(b, Para) and b.list is not None and not b.heading and self.lists == "native":
                self.list_item(b, open_lists, out, close_lists)
                i += 1
                continue
            close_lists()
            if isinstance(b, Para) and b.kind == "code" and not b.heading:
                j = i
                lines = []
                while j < len(blocks) and isinstance(blocks[j], Para) and blocks[j].kind == "code":
                    lines.append(esc(self.plain(blocks[j].inlines)))
                    j += 1
                out.append("<pre><code>" + "\n".join(lines) + "</code></pre>")
                i = j
                continue
            if isinstance(b, Para):
                self.para(b, out)
            elif isinstance(b, Table):
                self.table(b, out)
            elif isinstance(b, Box):
                out.append(f'<!-- {self.comment(b.what)} --><div class="box">')
                self.blocks(b.blocks, out)
                out.append("</div>")
            i += 1
        close_lists()

    @staticmethod
    def comment(text: str) -> str:
        return text.replace("-", " ").replace("<", " ").replace(">", " ")

    def plain(self, items: list) -> str:
        from ..docir import inline_text

        return inline_text(items)

    def para(self, p: Para, out: list[str]) -> None:
        css = self.para_css(p)
        if p.heading:
            level = min(p.heading, 6)
            out.append(f"<h{level}{self.class_attr(css)}>{self.label_span(p)}{self.inline(p.inlines, bold_implied=True)}</h{level}>")
            return
        body = self.inline(p.inlines)
        if p.kind == "caption":
            out.append(f'<p{self.class_attr(css, "caption")}>{body}</p>')
        elif not p.inlines:
            out.append(f"<p{self.class_attr(css)}><br></p>")
        else:
            label = ""
            if p.list is not None and p.list.label:
                label = f'<span class="label">{esc(p.list.label)}</span> '
            out.append(f"<p{self.class_attr(css)}>{label}{body}</p>")

    # lists

    def native_tag(self, info: ListInfo) -> tuple[str, str]:
        """("ol"|"ul", attributes) of the list a paragraph starts, or ("ul", ' class="lb"') for text labels."""
        if info.ordered:
            kind = NATIVE_OL.get(info.numfmt)
            if kind and info.label == format_number(info.start, info.numfmt) + ".":
                return "ol", ("" if kind == "1" else f' type="{kind}"') + (f' start="{info.start}"' if info.start != 1 else "")
            return "ul", ' class="lb"'
        return "ul", ""

    def list_item(self, p: Para, open_lists: list, out: list[str], close_lists) -> None:
        info = p.list
        assert info is not None
        level = info.level
        tag, extra = self.native_tag(info)
        lb = "lb" in extra
        close_lists(level)  # deeper lists end here
        if open_lists and open_lists[-1][1] == level and (open_lists[-1][0] != tag or open_lists[-1][4] != lb):
            close_lists(level - 1)  # another kind of list at this level
        value = ""
        if not open_lists or open_lists[-1][1] < level:
            # a deeper level opens inside the item above (no line break before it: a break inside <li> would show)
            glue(out, f"<{tag}{extra}>") if open_lists else out.append(f"<{tag}{extra}>")
            open_lists.append([tag, level, info.start, False, lb])
        else:
            if open_lists[-1][3]:
                glue(out, "</li>")
            if tag == "ol" and info.start != open_lists[-1][2]:
                value = f' value="{info.start}"'
        top = open_lists[-1]
        top[3] = True
        top[2] = info.start + 1
        css = self.para_css(p, in_list=True)
        label = f'<span class="label">{esc(info.label)}</span> ' if lb and info.label else ""
        out.append(f"<li{value}{self.class_attr(css)}>{label}{self.inline(p.inlines)}")

    # tables

    def cell_css(self, c, table: Table) -> str:
        parts = []
        if c.borders:
            for side, (typ, width, color) in c.borders.items():
                parts.append(f"border-{side}:{max(width, 0.1):g}mm {LINE_CSS.get(typ, 'solid')} {color}")
        elif table.border and c.borders is None:
            parts.append("border:1px solid #000")
        if c.fill:
            parts.append(f"background-color:{c.fill}")
        if c.valign:
            parts.append(f"vertical-align:{ {'TOP': 'top', 'CENTER': 'middle', 'BOTTOM': 'bottom'}[c.valign] }")
        return ";".join(parts)

    def table(self, t: Table, out: list[str]) -> None:
        grid = t.grid()
        out.append(f"<table{self.class_attr('')}>")
        if t.caption:
            out.append("<caption>" + "<br>".join(self.inline(p.inlines) for p in t.caption) + "</caption>")
        widths: dict[int, int] = {}
        for c in t.cells:
            if c.colspan == 1 and c.width:
                widths.setdefault(c.col, c.width)
        if len(widths) == t.cols and sum(widths.values()) > 0:
            total = sum(widths.values())
            out.append("<colgroup>" + "".join(
                f'<col{self.class_attr(f"width:{widths[k] * 100 / total:.1f}%")}>' for k in range(t.cols)) + "</colgroup>")
        head = min(t.header_rows, len(grid))
        for r, row in enumerate(grid):
            if head and r == 0:
                out.append("<thead>")
            if head and r == head:
                out.append("<tbody>")
            out.append("<tr>")
            for c in row:
                if c is None:
                    continue
                tag = "th" if c.header or r < head else "td"
                span = (f' colspan="{c.colspan}"' if c.colspan > 1 else "") + (f' rowspan="{c.rowspan}"' if c.rowspan > 1 else "")
                if len(c.blocks) == 1 and isinstance(c.blocks[0], Para) and not c.blocks[0].heading \
                        and c.blocks[0].list is None and c.blocks[0].kind != "code":
                    p = c.blocks[0]
                    css = self.cell_css(c, t)
                    if p.align in ALIGN_CSS and ALIGN_CSS[p.align] != "left":
                        css += (";" if css else "") + f"text-align:{ALIGN_CSS[p.align]}"
                    out.append(f"<{tag}{span}{self.class_attr(css)}>{self.inline(p.inlines, bold_implied=tag == 'th')}</{tag}>")
                    continue
                inner: list[str] = []
                self.blocks(c.blocks, inner)
                out.append(f"<{tag}{span}{self.class_attr(self.cell_css(c, t))}>{''.join(inner)}</{tag}>")
            out.append("</tr>")
            if head and r == head - 1:
                out.append("</thead>")
        if head and head < len(grid):
            out.append("</tbody>")
        out.append("</table>")

    # document

    def notes(self, out: list[str]) -> None:
        if not self.doc.notes:
            return
        out.append('<section class="footnotes" role="doc-endnotes"><hr><ol>')
        for n in self.doc.notes:
            inner: list[str] = []
            self.blocks(n.blocks, inner)
            out.append(f'<li id="fn{n.number}" role="doc-endnote">{"".join(inner)}'
                       f' <a href="#fnref{n.number}" role="doc-backlink">↩</a></li>')
        out.append("</ol></section>")

    def render(self, title: str) -> str:
        body: list[str] = []
        if self.doc.headers:
            body.append('<header class="page-header">')
            self.blocks(self.doc.headers, body)
            body.append("</header>")
        self.blocks(self.doc.blocks, body)
        self.notes(body)
        if self.doc.footers:
            body.append('<footer class="page-footer">')
            self.blocks(self.doc.footers, body)
            body.append("</footer>")
        if self.doc.skipped:
            counts: dict[str, int] = {}
            for k in self.doc.skipped:
                counts[k] = counts.get(k, 0) + 1
            listing = ", ".join(f"{self.comment(k)} {n}" for k, n in sorted(counts.items()))
            body.append(f"<!-- 내보내지 못한 개체: {listing} -->")
        face = css_font(self.doc.base_face) + ", " if self.doc.base_face else ""
        base = (f"body{{font-family:{face}'Malgun Gothic','Apple SD Gothic Neo',sans-serif;font-size:{self.doc.base_size:g}pt;"
                "line-height:1.6;max-width:48em;margin:2em auto;padding:0 1em}"
                "p,h1,h2,h3,h4,h5,h6{margin:0;white-space:pre-wrap;tab-size:4}"
                "li,td,th{white-space:pre-wrap;tab-size:4}"
                "table{border-collapse:collapse;margin:.5em 0}td,th{padding:2px 6px;vertical-align:top;text-align:left}"
                "caption,.caption{font-size:.9em;color:#444}"
                "ul.lb{list-style:none;padding-left:1.5em}.label,.num{margin-right:.2em}"
                "img{max-width:100%;height:auto}code.equation{font-family:'Times New Roman',serif;font-style:italic}"
                "pre{margin:.5em 0;padding:.5em;background:#f5f5f5;overflow:auto}"
                ".box{border:1px solid #999;padding:4px 8px;margin:.5em 0}"
                ".footnotes{font-size:.9em;margin-top:2em}sup.fnref{font-size:.75em}")
        rules = "".join(f".{name}{{{css}}}" for css, name in self.classes.items())
        parts = ["<!DOCTYPE html>", '<html lang="ko">', "<head>", '<meta charset="utf-8">',
                 '<meta name="viewport" content="width=device-width, initial-scale=1">',
                 '<meta name="generator" content="opendocs-hwp">', f"<title>{esc(title)}</title>",
                 f"<style>{base}{rules}</style>", "</head>", "<body>"]
        return "\n".join(parts + [x for x in body if x] + ["</body>", "</html>", ""])


def export(source: Any, *, assets: dict | None = None, name: str = "", binary=None,
           warnings: list | None = None, **options) -> bytes:
    opt = check_options(OPTIONS, options)
    doc = build_doc(source, binary=binary, headers=opt["headers"], numbers=opt["numbers"])
    if warnings is not None:
        warnings.extend(doc.warnings)
    stem = re.sub(r"[^\w.\-가-힣 ]", "_", name).strip() or "document"
    title = doc.title or name or "문서"
    writer = Writer(doc, images=opt["images"], lists=opt["lists"], numbers=opt["numbers"], assets=assets, name=stem)
    text = writer.render(title)
    if warnings is not None:
        warnings.extend(writer.embedded.warnings())
    return text.encode("utf-8", errors="replace")
