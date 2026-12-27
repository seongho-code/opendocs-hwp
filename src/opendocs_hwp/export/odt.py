"""Save a document as ODT (OpenDocument text, OASIS ODF 1.2 / ISO 26300; public standard).

Interface: ``export(data) -> bytes`` takes the bytes of an HWPX or HWP 5.0 document and returns an ``.odt`` file;
``export_ex(data) -> (bytes, warnings)`` also lists what was approximated or left out; ``from_doc(doc)`` writes an
already read ``office.ir.Doc``.

Package: ``mimetype`` (first entry, stored), ``META-INF/manifest.xml``, ``content.xml``, ``styles.xml`` (named styles,
page layouts, master pages with headers/footers, outline numbering), ``meta.xml`` and ``Pictures/*``.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone

from ..office import ir
from ..office.from_hwpx import read as read_hwpx
from ..office.ir import hu_to_cm
from ..office.safe import attr, esc

MIMETYPE = "application/vnd.oasis.opendocument.text"
NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0",
    "xlink": "http://www.w3.org/1999/xlink",
    "dc": "http://purl.org/dc/elements/1.1/",
    "meta": "urn:oasis:names:tc:opendocument:xmlns:meta:1.0",
    "svg": "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0",
    "number": "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0",
}
ROOT_NS = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
_NUMFMT = {"decimal": "1", "upperRoman": "I", "lowerRoman": "i", "upperLetter": "A", "lowerLetter": "a",
           "ganada": "가, 나, 다, ...", "chosung": "ㄱ, ㄴ, ㄷ, ...", "circled": "①, ②, ③, ...", "none": ""}
_BORDER = {"single": "solid", "dashed": "dash", "dotted": "dotted", "double": "double"}
_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp"}


def cm(v: int | float) -> str:
    return f"{ir.hu_to_cm(int(v)):.3f}cm"


def odf_text(text: str) -> str:
    """Escaped text, with runs of spaces written the ODF way (``text:s``)."""
    out = []
    for i, tok in enumerate(re.split(r"( +)", text)):
        if not tok:
            continue
        if tok[0] == " ":
            n = len(tok)
            if i == 1 and text.startswith(" "):  # at the start: all of them
                out.append(f'<text:s text:c="{n}"/>' if n > 1 else '<text:s/>')
            else:
                out.append(" " + (f'<text:s text:c="{n - 1}"/>' if n > 1 else ""))
        else:
            out.append(esc(tok))
    return "".join(out)


class _Auto:
    """Automatic styles of one file (content.xml or styles.xml), deduplicated by content."""

    def __init__(self, counter: list[int]) -> None:
        self.items: list[str] = []
        self.by: dict[str, str] = {}
        self.counter = counter

    def add(self, family: str, body: str, prefix: str, parent: str | None = None, attrs: str = "") -> str:
        key = f"{family}|{parent}|{attrs}|{body}"
        if key not in self.by:
            self.counter[0] += 1
            name = f"{prefix}{self.counter[0]}"
            par = f' style:parent-style-name="{attr(parent)}"' if parent else ""
            self.items.append(f'<style:style style:name="{name}" style:family="{family}"{par}{attrs}>{body}</style:style>')
            self.by[key] = name
        return self.by[key]


class _Writer:
    def __init__(self, doc: ir.Doc) -> None:
        self.doc = doc
        self.counter = [0]
        self.content_auto = _Auto(self.counter)
        self.styles_auto = _Auto(self.counter)
        self.auto = self.content_auto
        self.fonts: set[str] = set()
        self.media: dict[bytes, tuple[str, bytes]] = {}
        self.names: dict[str, str] = {}
        self.list_names: dict[str, str] = {}
        self.used_lists: set[str] = set()
        self.note_n = 0
        self.img_n = 0
        self.tbl_n = 0
        self.master_for_next: str | None = None
        self.master_attrs: dict | None = None
        self.outline_list: str | None = None

    # -- properties ------------------------------------------------------------------------------------------

    def tprops(self, f: ir.CharFmt) -> str:
        a = []
        if f.latin:
            self.fonts.add(f.latin)
            a.append(f'style:font-name="{attr(f.latin)}"')
            a.append(f'style:font-name-complex="{attr(f.latin)}"')
        if f.ea:
            self.fonts.add(f.ea)
            a.append(f'style:font-name-asian="{attr(f.ea)}"')
        elif f.latin:
            a.append(f'style:font-name-asian="{attr(f.latin)}"')
        if f.size:
            sz = f"{f.size:g}pt"
            a.append(f'fo:font-size="{sz}" style:font-size-asian="{sz}" style:font-size-complex="{sz}"')
        if f.bold is not None:
            w = "bold" if f.bold else "normal"
            a.append(f'fo:font-weight="{w}" style:font-weight-asian="{w}" style:font-weight-complex="{w}"')
        if f.italic is not None:
            w = "italic" if f.italic else "normal"
            a.append(f'fo:font-style="{w}" style:font-style-asian="{w}" style:font-style-complex="{w}"')
        if f.underline is not None:
            if f.underline == "none":
                a.append('style:text-underline-style="none"')
            else:
                style = {"dash": "dash", "dot": "dotted"}.get(f.underline, "solid")
                typ = "double" if f.underline == "double" else "single"
                a.append(f'style:text-underline-style="{style}" style:text-underline-type="{typ}" '
                         'style:text-underline-width="auto" style:text-underline-color="font-color"')
        if f.strike is not None:
            a.append('style:text-line-through-style="solid" style:text-line-through-type="single"' if f.strike
                     else 'style:text-line-through-style="none"')
        if f.color:
            a.append(f'fo:color="#{f.color.lstrip("#").upper()}"')
        if f.shade is not None:
            a.append('fo:background-color="transparent"' if f.shade == "none" else f'fo:background-color="#{f.shade.lstrip("#").upper()}"')
        if f.vert is not None:
            a.append({"super": 'style:text-position="super 58%"', "sub": 'style:text-position="sub 58%"'}.get(f.vert, 'style:text-position="0% 100%"'))
        if f.spacing is not None:
            a.append(f'fo:letter-spacing="{f.spacing:.2f}pt"')
        return " ".join(a)

    @staticmethod
    def pprops(f: ir.ParaFmt) -> tuple[str, str]:
        """(paragraph-properties attributes, extra style attributes)"""
        a = []
        if f.align:
            a.append(f'fo:text-align="{ {"left": "start", "right": "end", "center": "center", "justify": "justify", "distribute": "justify"}[f.align] }"')
            if f.align == "distribute":
                a.append('style:text-align-last="justify"')
        if f.left is not None:
            a.append(f'fo:margin-left="{cm(f.left)}"')
        if f.right is not None:
            a.append(f'fo:margin-right="{cm(f.right)}"')
        if f.first is not None:
            a.append(f'fo:text-indent="{cm(f.first)}"')
        if f.before is not None:
            a.append(f'fo:margin-top="{cm(f.before)}"')
        if f.after is not None:
            a.append(f'fo:margin-bottom="{cm(f.after)}"')
        if f.line is not None:
            if f.line_kind == "fixed":
                a.append(f'fo:line-height="{cm(f.line)}"')
            elif f.line_kind == "atleast":
                a.append(f'style:line-height-at-least="{cm(f.line)}"')
            else:
                a.append(f'fo:line-height="{f.line}%"')
        if f.keep_next is not None:
            a.append(f'fo:keep-with-next="{"always" if f.keep_next else "auto"}"')
        if f.keep_lines is not None:
            a.append(f'fo:keep-together="{"always" if f.keep_lines else "auto"}"')
        if f.widow is not None:
            n = 2 if f.widow else 0
            a.append(f'fo:orphans="{n}" fo:widows="{n}"')
        if f.break_before:
            a.append(f'fo:break-before="{"column" if f.break_before == "column" else "page"}"')
        return " ".join(a), ""

    # -- inline ----------------------------------------------------------------------------------------------

    def span(self, f: ir.CharFmt, inner: str) -> str:
        props = self.tprops(f)
        if not props:
            return inner
        name = self.auto.add("text", f"<style:text-properties {props}/>", "T")
        return f'<text:span text:style-name="{name}">{inner}</text:span>'

    def inlines(self, items: list) -> str:
        out: list[str] = []
        for it in items:
            if isinstance(it, ir.Text):
                if it.text:
                    out.append(self.span(it.fmt, odf_text(it.text)))
            elif isinstance(it, ir.Tab):
                out.append(self.span(it.fmt, "<text:tab/>"))
            elif isinstance(it, ir.Br):
                if it.kind == "line":
                    out.append(self.span(it.fmt, "<text:line-break/>"))
            elif isinstance(it, ir.Image):
                out.append(self.image(it))
            elif isinstance(it, ir.Note):
                self.note_n += 1
                body = self.blocks(it.blocks, in_note=True)
                cls = "footnote" if it.kind == "footnote" else "endnote"
                out.append(f'<text:note text:id="{cls[:3]}{self.note_n}" text:note-class="{cls}"><text:note-citation>{self.note_n}</text:note-citation>'
                           f'<text:note-body>{body}</text:note-body></text:note>')
            elif isinstance(it, ir.CommentStart):
                master, self.master_for_next = self.master_for_next, None  # (the page style belongs to the body)
                body = self.blocks(it.blocks, in_note=True)
                self.master_for_next = master
                date = f'<dc:date>{attr(it.date.replace(" ", "T") + (":00" if len(it.date) == 16 else ""))}</dc:date>' if len(it.date) >= 16 else ""
                out.append(f'<office:annotation office:name="memo{it.id}"><dc:creator>{esc(it.author)}</dc:creator>{date}{body}</office:annotation>')
            elif isinstance(it, ir.CommentEnd):
                out.append(f'<office:annotation-end office:name="memo{it.id}"/>')
            elif isinstance(it, ir.NoteRef):
                pass
            elif isinstance(it, ir.PageField):
                fmt = {"upperRoman": "I", "lowerRoman": "i", "upperLetter": "A", "lowerLetter": "a"}.get(it.num_format, "1")
                if it.kind == "page":
                    inner = f'<text:page-number style:num-format="{fmt}" text:select-page="current">1</text:page-number>'
                else:
                    inner = '<text:page-count>1</text:page-count>'
                out.append(self.span(it.fmt, inner))
            elif isinstance(it, ir.Link):
                href = it.target
                out.append(f'<text:a xlink:type="simple" xlink:href="{attr(href)}">{self.inlines(it.children)}</text:a>')
            elif isinstance(it, ir.Bookmark):
                out.append(f'<text:bookmark text:name="{attr(it.name)}"/>')
        return "".join(out)

    def image(self, im: ir.Image) -> str:
        if im.data not in self.media:  # one part however often it is used
            self.media[im.data] = (f"Pictures/image{len(self.media) + 1}.{im.ext}", im.data)
        href = self.media[im.data][0]
        self.img_n += 1
        w, h = cm(im.w), cm(im.h)
        if im.inline or not im.anchor:
            style = self.auto.add("graphic", '<style:graphic-properties style:vertical-pos="top" style:vertical-rel="baseline" '
                                  'fo:margin-left="0cm" fo:margin-right="0cm" fo:margin-top="0cm" fo:margin-bottom="0cm"/>', "fr")
            where, pos = "as-char", ""
        else:
            a = im.anchor
            hrel = {"page": "page"}.get(a.get("h_rel"), "paragraph")
            vrel = {"page": "page"}.get(a.get("v_rel"), "paragraph")
            hpos = a.get("h_align") or "from-left"
            vpos = a.get("v_align") or "from-top"
            wrap = {"square": 'style:wrap="parallel" style:number-wrapped-paragraphs="no-limit"', "topbottom": 'style:wrap="none"',
                    "behind": 'style:wrap="run-through" style:run-through="background"',
                    "front": 'style:wrap="run-through" style:run-through="foreground"'}.get(a.get("wrap"), 'style:wrap="none"')
            style = self.auto.add("graphic", f'<style:graphic-properties {wrap} style:horizontal-pos="{hpos}" style:horizontal-rel="{hrel}" '
                                  f'style:vertical-pos="{vpos}" style:vertical-rel="{vrel}" fo:margin-left="0cm" fo:margin-right="0cm" '
                                  'fo:margin-top="0cm" fo:margin-bottom="0cm"/>', "fr")
            where = "page" if hrel == "page" and vrel == "page" else "paragraph"
            pos = (f' svg:x="{cm(a.get("h_off", 0))}"' if hpos == "from-left" else "") + (f' svg:y="{cm(a.get("v_off", 0))}"' if vpos == "from-top" else "")
            if where == "page":
                pos += ' text:anchor-page-number="1"'
        desc = f"<svg:desc>{esc(im.alt)}</svg:desc>" if im.alt else ""
        return (f'<draw:frame draw:style-name="{style}" draw:name="Image{self.img_n}" text:anchor-type="{where}"{pos} svg:width="{w}" svg:height="{h}">'
                f'<draw:image xlink:href="{href}" xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/>{desc}</draw:frame>')

    # -- blocks ----------------------------------------------------------------------------------------------

    def blocks(self, blocks: list, in_note: bool = False) -> str:
        out: list[str] = []
        depth = 0  # open lists
        cur_list: str | None = None

        def close_to(n: int) -> None:
            nonlocal depth
            while depth > n:
                out.append("</text:list-item></text:list>")
                depth -= 1

        for b in blocks:
            if isinstance(b, ir.Paragraph):
                heading = b.outline is not None and not in_note
                lst = b.list_id if (b.list_id and b.list_id in self.doc.lists and not heading) else None
                if lst is None:
                    close_to(0)
                    cur_list = None
                    out.append(self.paragraph(b, heading))
                    continue
                level = min(b.list_level, 8) + 1
                if cur_list != lst:
                    close_to(0)
                    cur_list = lst
                if depth > level:
                    close_to(level)
                if depth == level:
                    out.append("</text:list-item><text:list-item>")
                while depth < level:
                    if depth == 0:
                        cont = ' text:continue-numbering="true"' if lst in self.used_lists else ""
                        out.append(f'<text:list text:style-name="{self.list_name(lst)}"{cont}><text:list-item>')
                        self.used_lists.add(lst)
                    else:
                        out.append("<text:list><text:list-item>")
                    depth += 1
                out.append(self.paragraph(b, False))
            else:
                close_to(0)
                cur_list = None
                out.append(self.table(b))
        close_to(0)
        return "".join(out)

    def list_name(self, lid: str) -> str:
        if lid not in self.list_names:
            self.list_names[lid] = f"L{len(self.list_names) + 1}"
        return self.list_names[lid]

    def paragraph(self, p: ir.Paragraph, heading: bool) -> str:
        fmt = p.fmt
        attrs, _ = self.pprops(fmt)
        extra = ""
        if p.list_id and p.list_id in self.doc.lists:
            eff = (self.doc.styles[p.style].para if p.style in self.doc.styles else ir.ParaFmt()).over(fmt)
            fmt = ir.ParaFmt(**{k: v for k, v in vars(fmt).items()})
            fmt.left, fmt.first = eff.left or 0, eff.first or 0
            attrs, _ = self.pprops(fmt)
        if self.master_for_next:
            extra = f' style:master-page-name="{self.master_for_next}"'
            if self.page_start:
                extra += f' style:page-number="{self.page_start}"'
            self.master_for_next = None
        parent = self.names.get(p.style or "")
        if attrs or extra:
            name = self.auto.add("paragraph", f"<style:paragraph-properties {attrs}/>" if attrs else "", "P", parent, extra)
        else:
            name = parent
        sty = f' text:style-name="{name}"' if name else ""
        inner = self.inlines(p.inlines)
        if heading:
            return f'<text:h{sty} text:outline-level="{min(p.outline or 1, 10)}">{inner}</text:h>'
        return f"<text:p{sty}>{inner}</text:p>"

    def border(self, b: ir.Border | None) -> str:
        if b is None or b.kind == "none":
            return "none"
        return f"{max(b.width, 0.25):.2f}pt {_BORDER.get(b.kind, 'solid')} #{b.color.lstrip('#').upper()}"

    def table(self, t: ir.Table) -> str:
        self.tbl_n += 1
        cols = list(t.cols) or [1000]
        ncols = len(cols)
        total = sum(cols)
        align = {"center": "center", "right": "right"}.get(t.align or "", "left")
        extra = ""
        if self.master_for_next:
            extra = f' style:master-page-name="{self.master_for_next}"'
            self.master_for_next = None
        tstyle = self.auto.add("table", f'<style:table-properties style:width="{cm(total)}" table:align="{align}" '
                               'fo:margin-top="0cm" fo:margin-bottom="0cm" style:may-break-between-rows="true"/>', "Tbl", None, extra)
        out = [f'<table:table table:name="Table{self.tbl_n}" table:style-name="{tstyle}">']
        for w in cols:
            cs = self.auto.add("table-column", f'<style:table-column-properties style:column-width="{cm(w)}"/>', "Col")
            out.append(f'<table:table-column table:style-name="{cs}"/>')
        nrows = len(t.rows)
        starts: list[dict[int, ir.Cell]] = [dict() for _ in range(nrows)]
        covered: list[set[int]] = [set() for _ in range(nrows)]
        for r, row in enumerate(t.rows):
            for c in row.cells:
                if c.col >= ncols:
                    continue
                starts[r][c.col] = c
                for rr in range(r, min(r + c.rowspan, nrows)):
                    for cc in range(c.col, min(c.col + c.colspan, ncols)):
                        if (rr, cc) != (r, c.col):
                            covered[rr].add(cc)
        header_n = 0
        while header_n < nrows and t.rows[header_n].header:
            header_n += 1
        for r, row in enumerate(t.rows):
            if r == 0 and header_n:
                out.append("<table:table-header-rows>")
            rs = ""
            if row.height:
                name = self.auto.add("table-row", f'<style:table-row-properties style:min-row-height="{cm(row.height)}" fo:keep-together="auto"/>', "Row")
                rs = f' table:style-name="{name}"'
            out.append(f"<table:table-row{rs}>")
            for col in range(ncols):
                if col in starts[r]:
                    out.append(self.cell(starts[r][col], ncols))
                elif col in covered[r]:
                    out.append("<table:covered-table-cell/>")
                else:
                    out.append("<table:table-cell><text:p/></table:table-cell>")
            out.append("</table:table-row>")
            if r == header_n - 1 and header_n:
                out.append("</table:table-header-rows>")
        out.append("</table:table>")
        return "".join(out)

    def cell(self, c: ir.Cell, ncols: int) -> str:
        a = []
        sides = {s: self.border(c.borders.get(s)) for s in ("left", "right", "top", "bottom")} if c.borders else {}
        for s, v in sides.items():
            a.append(f'fo:border-{s}="{v}"')
        if c.fill:
            a.append(f'fo:background-color="#{c.fill.lstrip("#").upper()}"')
        a.append(f'style:vertical-align="{ {"center": "middle", "bottom": "bottom"}.get(c.valign, "top") }"')
        if c.margins:
            l, r, t, b = c.margins
            a.append(f'fo:padding-left="{cm(l)}" fo:padding-right="{cm(r)}" fo:padding-top="{cm(t)}" fo:padding-bottom="{cm(b)}"')
        name = self.auto.add("table-cell", f'<style:table-cell-properties {" ".join(a)}/>', "Cell")
        span = ""
        if c.colspan > 1:
            span += f' table:number-columns-spanned="{min(c.colspan, ncols - c.col)}"'
        if c.rowspan > 1:
            span += f' table:number-rows-spanned="{c.rowspan}"'
        body = self.blocks(c.blocks) or "<text:p/>"
        return f'<table:table-cell table:style-name="{name}"{span} office:value-type="string">{body}</table:table-cell>'

    # -- named styles, lists, pages --------------------------------------------------------------------------

    def named_styles(self) -> str:
        doc = self.doc
        out = []
        used: set[str] = set()
        for st in doc.styles.values():
            if st.kind != "para":
                continue
            if st.builtin == "Normal":
                name, display = "Standard", None
            elif st.builtin and st.builtin.startswith("Heading "):
                name, display = "Heading_20_" + st.builtin.split()[1], st.builtin
            else:
                name, display = "S" + "".join(ch for ch in st.id if ch.isalnum()), st.name
            if name in used:
                name = f"{name}_{len(used)}"
            used.add(name)
            self.names[st.id] = name
        for st in doc.styles.values():
            if st.kind != "para":
                continue
            name = self.names[st.id]
            disp = "Standard" if name == "Standard" else (st.builtin if st.builtin and st.builtin.startswith("Heading ") else st.name)
            attrs, _ = self.pprops(st.para)
            if st.para.break_before:
                pass
            tp = self.tprops(st.char)
            level = f' style:default-outline-level="{st.outline}"' if st.outline else ""
            nxt = self.names.get(st.next or "", name)
            out.append(f'<style:style style:name="{name}" style:display-name="{attr(disp)}" style:family="paragraph" '
                       f'style:next-style-name="{nxt}" style:class="text"{level}>'
                       + (f"<style:paragraph-properties {attrs}/>" if attrs else "")
                       + (f"<style:text-properties {tp}/>" if tp else "") + "</style:style>")
        return "".join(out)

    def list_levels(self, ld: ir.ListDef, outline: bool = False) -> str:
        levels = list(ld.levels) or [ir.ListLevel()]
        limit = 10 if outline else 10
        while len(levels) < limit:
            levels.append(levels[-1])
        out = []
        for i, L in enumerate(levels[:limit]):
            pos = ('<style:list-level-properties text:list-level-position-and-space-mode="label-alignment">'
                   '<style:list-level-label-alignment text:label-followed-by="space"/></style:list-level-properties>')
            if L.fmt == "bullet":
                ch = (L.text or "•")[0]
                out.append(f'<text:list-level-style-bullet text:level="{i + 1}" text:bullet-char="{attr(ch)}">{pos}</text:list-level-style-bullet>')
                continue
            ph = list(re.finditer(r"%(\d)", L.text or ""))
            if ph:
                prefix, suffix = L.text[:ph[0].start()], L.text[ph[-1].end():]
                display = len(ph)
            else:
                prefix, suffix, display = "", "", 1
            fmt = _NUMFMT.get(L.fmt, "1")
            nf = f' style:num-format="{attr(fmt)}"'
            pre = (f' style:num-prefix="{attr(prefix)}"' if prefix else "") + (f' style:num-suffix="{attr(suffix)}"' if suffix else "")
            if outline:
                out.append(f'<text:outline-level-style text:level="{i + 1}"{nf}{pre} text:display-levels="{display}" '
                           f'text:start-value="{L.start}">{pos}</text:outline-level-style>')
            else:
                out.append(f'<text:list-level-style-number text:level="{i + 1}"{nf}{pre} text:display-levels="{display}" '
                           f'text:start-value="{L.start}">{pos}</text:list-level-style-number>')
        return "".join(out)

    def list_styles(self) -> str:
        out = []
        for lid, name in self.list_names.items():
            out.append(f'<text:list-style style:name="{name}">{self.list_levels(self.doc.lists[lid])}</text:list-style>')
        return "".join(out)

    def hf(self, kind: str, blocks: list, tag: str) -> str:
        self.auto = self.styles_auto
        try:
            body = self.blocks(blocks) or "<text:p/>"
        finally:
            self.auto = self.content_auto
        return f"<style:{tag}>{body}</style:{tag}>"

    def line_numbering(self, doc: ir.Doc) -> str:
        """줄 번호: OpenDocument has one setting for the whole document."""
        have = [s.line_numbers for s in doc.sections if s.line_numbers]
        if not have:
            return ""
        n = have[0]
        if len(have) != len(doc.sections) or any(x != n for x in have):
            doc.warn("줄 번호 설정이 구역마다 달라 첫 설정을 문서 전체에 적용했습니다")
        if n["restart"] == "section":
            doc.warn("구역마다 새로 시작하는 줄 번호는 앞 번호에 이어지게 저장했습니다")
        if n["start"] != 1:
            doc.warn("줄 번호의 시작 번호는 옮기지 않았습니다")
        return (f'<text:linenumbering-configuration text:number-lines="true" text:count-empty-lines="true" '
                f'text:increment="{n["count_by"]}" text:offset="{cm(n["distance"])}" style:num-format="1" '
                f'text:number-position="left" text:restart-on-page="{"true" if n["restart"] == "page" else "false"}"/>')

    def build(self) -> bytes:
        doc = self.doc
        # list names first (paragraphs need them while they are written), outline numbering
        for s in doc.sections:
            pass
        for sec in doc.sections:
            for b in _all_paragraphs(sec):
                if b.outline and b.list_id and self.outline_list is None:
                    self.outline_list = b.list_id
        styles_named = self.named_styles()
        body: list[str] = []
        masters: list[str] = []
        layouts: list[str] = []
        for i, sec in enumerate(doc.sections):
            pg = sec.page
            has_h = any(sec.headers.values())
            has_f = any(sec.footers.values())
            pm = f"pm{i + 1}"
            mname = "Standard" if i == 0 else f"MP{i + 1}"
            top = pg.top if has_h else pg.top + pg.header
            bottom = pg.bottom if has_f else pg.bottom + pg.footer
            cols = (f'<style:columns fo:column-count="{sec.columns}" fo:column-gap="{cm(sec.column_gap)}"/>' if sec.columns > 1 else "")
            hs = (f'<style:header-style><style:header-footer-properties fo:min-height="{cm(pg.header)}" fo:margin-bottom="0cm"/></style:header-style>' if has_h else "")
            fs = (f'<style:footer-style><style:header-footer-properties fo:min-height="{cm(pg.footer)}" fo:margin-top="0cm"/></style:footer-style>' if has_f else "")
            layouts.append(f'<style:page-layout style:name="{pm}"><style:page-layout-properties fo:page-width="{cm(pg.width)}" '
                           f'fo:page-height="{cm(pg.height)}" style:print-orientation="{"landscape" if pg.width > pg.height else "portrait"}" '
                           f'fo:margin-top="{cm(top)}" fo:margin-bottom="{cm(bottom)}" fo:margin-left="{cm(pg.left + pg.gutter)}" '
                           f'fo:margin-right="{cm(pg.right)}">{cols}</style:page-layout-properties>{hs}{fs}</style:page-layout>')
            parts = []
            if has_h:
                parts.append(self.hf("header", sec.headers.get("default", []), "header"))
                if sec.even_odd:
                    parts.append(self.hf("header", sec.headers.get("even", []), "header-left"))
            if has_f:
                parts.append(self.hf("footer", sec.footers.get("default", []), "footer"))
                if sec.even_odd:
                    parts.append(self.hf("footer", sec.footers.get("even", []), "footer-left"))
            masters.append(f'<style:master-page style:name="{mname}" style:page-layout-name="{pm}">{"".join(parts)}</style:master-page>')
            self.master_for_next = mname if i > 0 else None
            self.page_start = sec.page_start
            if i == 0 and sec.page_start:
                self.master_for_next = "Standard"
            blocks = list(sec.blocks) or [ir.Paragraph(doc.default_style)]
            body.append(self.blocks(blocks))
            self.master_for_next = None
        meta = doc.meta
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        meta_xml = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-meta {ROOT_NS} office:version="1.2"><office:meta>'
                    f'<meta:generator>opendocs-hwp</meta:generator><dc:title>{esc(meta.get("title", ""))}</dc:title>'
                    f'<dc:subject>{esc(meta.get("subject", ""))}</dc:subject><dc:description>{esc(meta.get("description", ""))}</dc:description>'
                    f'<meta:keyword>{esc(meta.get("keywords", ""))}</meta:keyword><meta:initial-creator>{esc(meta.get("creator", ""))}</meta:initial-creator>'
                    f'<dc:creator>{esc(meta.get("creator", ""))}</dc:creator><meta:creation-date>{now}</meta:creation-date>'
                    f'<dc:date>{now}</dc:date></office:meta></office:document-meta>').encode()
        list_styles = self.list_styles()
        faces = sorted(self.fonts)
        face_decls = "".join(f'<style:font-face style:name="{attr(f)}" svg:font-family="{attr(chr(39) + f + chr(39))}" style:font-pitch="variable"/>' for f in faces)
        outline_xml = ""
        if self.outline_list:
            outline_xml = f'<text:outline-style style:name="Outline">{self.list_levels(doc.lists[self.outline_list], True)}</text:outline-style>'
        dflt = self.tprops(doc.default_char)
        default_style = (f'<style:default-style style:family="paragraph"><style:paragraph-properties style:tab-stop-distance="1.4cm"/>'
                         f'<style:text-properties {dflt}/></style:default-style>') if dflt else ""
        content = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ROOT_NS} office:version="1.2">'
                   f'<office:font-face-decls>{face_decls}</office:font-face-decls>'
                   f'<office:automatic-styles>{"".join(self.content_auto.items)}{list_styles}</office:automatic-styles>'
                   f'<office:body><office:text>{"".join(body)}</office:text></office:body></office:document-content>').encode()
        styles = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-styles {ROOT_NS} office:version="1.2">'
                  f'<office:font-face-decls>{face_decls}</office:font-face-decls>'
                  f'<office:styles>{default_style}{styles_named}{outline_xml}{self.line_numbering(doc)}</office:styles>'
                  f'<office:automatic-styles>{"".join(layouts)}{"".join(self.styles_auto.items)}</office:automatic-styles>'
                  f'<office:master-styles>{"".join(masters)}</office:master-styles></office:document-styles>').encode()
        entries = ['<manifest:file-entry manifest:full-path="/" manifest:media-type="%s"/>' % MIMETYPE]
        for name in ("content.xml", "styles.xml", "meta.xml"):
            entries.append(f'<manifest:file-entry manifest:full-path="{name}" manifest:media-type="text/xml"/>')
        for path, data in self.media.values():
            entries.append(f'<manifest:file-entry manifest:full-path="{path}" manifest:media-type="{_MIME[path.rsplit(".", 1)[1]]}"/>')
        manifest = ('<?xml version="1.0" encoding="UTF-8"?><manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
                    'manifest:version="1.2">' + "".join(entries) + "</manifest:manifest>").encode()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE.encode(), zipfile.ZIP_STORED)
            for name, data in (("META-INF/manifest.xml", manifest), ("content.xml", content), ("styles.xml", styles), ("meta.xml", meta_xml)):
                z.writestr(name, data, zipfile.ZIP_DEFLATED)
            for path, data in self.media.values():
                z.writestr(path, data, zipfile.ZIP_STORED)
        return buf.getvalue()

    page_start: int | None = None


def _all_paragraphs(sec: ir.Section):
    stack = list(sec.blocks)
    while stack:
        b = stack.pop(0)
        if isinstance(b, ir.Paragraph):
            yield b
        elif isinstance(b, ir.Table):
            for r in b.rows:
                for c in r.cells:
                    stack.extend(c.blocks)


def from_doc(doc: ir.Doc) -> bytes:
    return _Writer(doc).build()


def export_ex(data: bytes) -> tuple[bytes, list[str]]:
    doc = read_hwpx(data)
    return from_doc(doc), doc.warnings


def export(data: bytes) -> bytes:
    return export_ex(data)[0]
