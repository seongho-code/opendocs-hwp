"""Save a document as DOCX (Office Open XML, ECMA-376 / ISO 29500, WordprocessingML; public standard).

Interface: ``export(data) -> bytes`` takes the bytes of an HWPX or HWP 5.0 document and returns a ``.docx`` file;
``export_ex(data) -> (bytes, warnings)`` also lists what was approximated or left out; ``from_doc(doc)`` writes an
already read ``office.ir.Doc``.

Written parts: ``[Content_Types].xml``, ``_rels/.rels``, ``word/document.xml`` (+ rels), ``styles.xml``,
``numbering.xml``, ``settings.xml``, ``footnotes.xml``, ``endnotes.xml``, ``header*.xml`` / ``footer*.xml``,
``media/*`` and ``docProps``. The mapping (and what is lost) is described in docs/editor-notes.md.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import datetime, timezone

from ..office import ir
from ..office.from_hwpx import read as read_hwpx
from ..office.ir import hu_to_emu, hu_to_twips
from ..office.safe import attr, esc

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
}
ROOT_NS = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT_XML = "application/xml"
_MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp"}
_JC = {"left": "left", "right": "right", "center": "center", "justify": "both", "distribute": "distribute"}
_BORDER = {"single": "single", "dashed": "dashed", "dotted": "dotted", "double": "double", "none": "nil"}
_UNDERLINE = {"single": "single", "double": "double", "dash": "dash", "dot": "dotted"}
_NUMFMT = {"decimal": "decimal", "upperRoman": "upperRoman", "lowerRoman": "lowerRoman", "upperLetter": "upperLetter",
           "lowerLetter": "lowerLetter", "ganada": "ganada", "chosung": "chosung", "circled": "decimalEnclosedCircle",
           "bullet": "bullet", "none": "none"}
_PAGE_SWITCH = {"decimal": "", "upperRoman": " \\* ROMAN", "lowerRoman": " \\* roman", "upperLetter": " \\* ALPHABETIC",
                "lowerLetter": " \\* alphabetic"}


def _hex(color: str | None) -> str:
    return (color or "#000000").lstrip("#").upper()


class _Part:
    """One XML part with its relationships."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.rels: list[tuple[str, str, str, bool]] = []  # id, type, target, external
        self._by: dict[tuple, str] = {}

    def rel(self, typ: str, target: str, external: bool = False) -> str:
        key = (typ, target, external)
        if key not in self._by:
            rid = f"rId{len(self.rels) + 1}"
            self.rels.append((rid, typ, target, external))
            self._by[key] = rid
        return self._by[key]

    def rels_xml(self) -> bytes:
        body = "".join(f'<Relationship Id="{i}" Type="{t}" Target="{attr(tg)}"{" TargetMode=\"External\"" if ext else ""}/>'
                       for i, t, tg, ext in self.rels)
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{body}</Relationships>').encode()


class _Writer:
    def __init__(self, doc: ir.Doc) -> None:
        self.doc = doc
        self.media: dict[bytes, tuple[str, bytes]] = {}  # data -> (name, data)
        self.footnotes: list[list] = []
        self.endnotes: list[list] = []
        self.bookmarks: dict[str, str] = {}
        self.bm_id = 0
        self.draw_id = 0
        self.parts: list[tuple[_Part, bytes, str]] = []  # part, xml, content type
        self.style_ids: dict[str, str] = {}
        self.list_nums: dict[str, int] = {}
        self.text_width = 0
        self.note_ids = {"footnote": 0, "endnote": 0}
        self.hf_count = 0
        self.comments: list[ir.CommentStart] = []
        self.has_even_odd = False

    # -- names -----------------------------------------------------------------------------------------------

    def style_id(self, sid: str | None) -> str | None:
        return self.style_ids.get(sid) if sid else None

    def bookmark_name(self, name: str) -> str:
        if name not in self.bookmarks:
            clean = "".join(c if (c.isalnum() or c == "_") else "_" for c in name)[:36] or "bm"
            if not (clean[0].isalpha() or clean[0] == "_"):
                clean = "_" + clean
            used = set(self.bookmarks.values())
            base, n = clean, 1
            while clean in used:
                n += 1
                clean = f"{base[:32]}_{n}"
            self.bookmarks[name] = clean
        return self.bookmarks[name]

    # -- run / paragraph properties --------------------------------------------------------------------------

    @staticmethod
    def rpr(f: ir.CharFmt | None, extra: str = "") -> str:
        if f is None:
            f = ir.CharFmt()
        out = []
        if f.ea or f.latin:
            latin = f.latin or f.ea
            ea = f.ea or f.latin
            out.append(f'<w:rFonts w:ascii="{attr(latin)}" w:hAnsi="{attr(latin)}" w:eastAsia="{attr(ea)}" w:cs="{attr(latin)}"/>')
        if f.bold is not None:
            out.append("<w:b/><w:bCs/>" if f.bold else '<w:b w:val="0"/><w:bCs w:val="0"/>')
        if f.italic is not None:
            out.append("<w:i/><w:iCs/>" if f.italic else '<w:i w:val="0"/><w:iCs w:val="0"/>')
        if f.strike is not None:
            out.append("<w:strike/>" if f.strike else '<w:strike w:val="0"/>')
        if f.color:
            out.append(f'<w:color w:val="{_hex(f.color)}"/>')
        if f.spacing is not None:
            out.append(f'<w:spacing w:val="{round(f.spacing * 20)}"/>')
        if f.size:
            hs = max(2, min(round(f.size * 2), 3276))
            out.append(f'<w:sz w:val="{hs}"/><w:szCs w:val="{hs}"/>')
        if f.underline is not None:
            out.append(f'<w:u w:val="{_UNDERLINE.get(f.underline, "none") if f.underline != "none" else "none"}"/>')
        if f.shade is not None:
            out.append('<w:shd w:val="clear" w:color="auto" w:fill="auto"/>' if f.shade == "none"
                       else f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(f.shade)}"/>')
        if f.vert is not None:
            out.append(f'<w:vertAlign w:val="{ {"super": "superscript", "sub": "subscript"}.get(f.vert, "baseline") }"/>')
        body = "".join(out) + extra
        return f"<w:rPr>{body}</w:rPr>" if body else ""

    def ppr(self, f: ir.ParaFmt, style: str | None = None, outline: int | None = None, num: tuple | None = None,
            rpr: str = "", sect: str = "") -> str:
        out = []
        if style:
            out.append(f'<w:pStyle w:val="{attr(style)}"/>')
        if f.keep_next is not None:
            out.append("<w:keepNext/>" if f.keep_next else '<w:keepNext w:val="0"/>')
        if f.keep_lines is not None:
            out.append("<w:keepLines/>" if f.keep_lines else '<w:keepLines w:val="0"/>')
        if f.break_before == "page":
            out.append("<w:pageBreakBefore/>")
        if f.widow is not None:
            out.append("<w:widowControl/>" if f.widow else '<w:widowControl w:val="0"/>')
        if num:
            out.append(f'<w:numPr><w:ilvl w:val="{num[1]}"/><w:numId w:val="{num[0]}"/></w:numPr>')
        if f.suppress_ln:
            out.append("<w:suppressLineNumbers/>")
        if f.before is not None or f.after is not None or f.line is not None:
            sp = []
            if f.before is not None:
                sp.append(f'w:before="{hu_to_twips(f.before)}"')
            if f.after is not None:
                sp.append(f'w:after="{hu_to_twips(f.after)}"')
            if f.line is not None:
                if f.line_kind in ("fixed", "atleast"):
                    sp.append(f'w:line="{max(20, hu_to_twips(f.line))}" w:lineRule="{"exact" if f.line_kind == "fixed" else "atLeast"}"')
                else:
                    sp.append(f'w:line="{max(20, round(240 * f.line / 100))}" w:lineRule="auto"')
            out.append("<w:spacing " + " ".join(sp) + "/>")
        if f.left is not None or f.right is not None or f.first is not None:
            ind = []
            if f.left is not None:
                ind.append(f'w:left="{hu_to_twips(f.left)}"')
            if f.right is not None:
                ind.append(f'w:right="{hu_to_twips(f.right)}"')
            if f.first is not None:
                ind.append(f'w:hanging="{hu_to_twips(-f.first)}"' if f.first < 0 else f'w:firstLine="{hu_to_twips(f.first)}"')
            out.append("<w:ind " + " ".join(ind) + "/>")
        if f.align:
            out.append(f'<w:jc w:val="{_JC.get(f.align, "left")}"/>')
        if outline:
            out.append(f'<w:outlineLvl w:val="{min(outline, 9) - 1}"/>')
        out.append(rpr)
        out.append(sect)
        body = "".join(out)
        return f"<w:pPr>{body}</w:pPr>" if body else ""

    # -- inline ----------------------------------------------------------------------------------------------

    def inlines(self, part: _Part, items: list, base: ir.CharFmt | None = None) -> str:
        out: list[str] = []
        for it in items:
            if isinstance(it, ir.Text):
                if it.text:
                    out.append(f'<w:r>{self.rpr(it.fmt)}<w:t xml:space="preserve">{esc(it.text)}</w:t></w:r>')
            elif isinstance(it, ir.Tab):
                out.append(f"<w:r>{self.rpr(it.fmt)}<w:tab/></w:r>")
            elif isinstance(it, ir.Br):
                typ = {"page": ' w:type="page"', "column": ' w:type="column"'}.get(it.kind, "")
                out.append(f"<w:r>{self.rpr(it.fmt)}<w:br{typ}/></w:r>")
            elif isinstance(it, ir.Image):
                out.append(self.image(part, it))
            elif isinstance(it, ir.Note):
                out.append(self.note(it))
            elif isinstance(it, ir.CommentStart):
                self.comments.append(it)
                out.append(f'<w:commentRangeStart w:id="{it.id}"/>')
            elif isinstance(it, ir.CommentEnd):
                out.append(f'<w:commentRangeEnd w:id="{it.id}"/><w:r><w:commentReference w:id="{it.id}"/></w:r>')
            elif isinstance(it, ir.NoteRef):
                tag = "footnoteRef" if self._in_note == "footnote" else "endnoteRef"
                out.append(f'<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:{tag}/></w:r>')
            elif isinstance(it, ir.PageField):
                sw = _PAGE_SWITCH.get(it.num_format, "")
                instr = ("PAGE" if it.kind == "page" else "NUMPAGES") + sw
                out.append(f'<w:fldSimple w:instr=" {instr} "><w:r>{self.rpr(it.fmt)}<w:t>1</w:t></w:r></w:fldSimple>')
            elif isinstance(it, ir.Link):
                inner = self.inlines(part, it.children)
                if it.target.startswith("#"):
                    out.append(f'<w:hyperlink w:anchor="{attr(self.bookmark_name(it.target[1:]))}" w:history="1">{inner}</w:hyperlink>')
                else:
                    rid = part.rel(REL + "hyperlink", it.target, True)
                    out.append(f'<w:hyperlink r:id="{rid}" w:history="1">{inner}</w:hyperlink>')
            elif isinstance(it, ir.Bookmark):
                self.bm_id += 1
                out.append(f'<w:bookmarkStart w:id="{self.bm_id}" w:name="{attr(self.bookmark_name(it.name))}"/><w:bookmarkEnd w:id="{self.bm_id}"/>')
        return "".join(out)

    _in_note = "footnote"

    def note(self, n: ir.Note) -> str:
        store = self.footnotes if n.kind == "footnote" else self.endnotes
        store.append(n.blocks)
        nid = len(store)
        tag = "footnoteReference" if n.kind == "footnote" else "endnoteReference"
        return f'<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:{tag} w:id="{nid}"/></w:r>'

    def image(self, part: _Part, im: ir.Image) -> str:
        if im.data not in self.media:  # one part however often it is used
            self.media[im.data] = (f"image{len(self.media) + 1}.{im.ext}", im.data)
        rid = part.rel(REL + "image", "media/" + self.media[im.data][0])
        self.draw_id += 1
        cx, cy = max(hu_to_emu(im.w), 1), max(hu_to_emu(im.h), 1)
        n = self.draw_id
        graphic = (f'<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
                   f'<pic:nvPicPr><pic:cNvPr id="{n}" name="Picture {n}" descr="{attr(im.alt)}"/><pic:cNvPicPr/></pic:nvPicPr>'
                   f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                   f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                   f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>')
        common = (f'<wp:extent cx="{cx}" cy="{cy}"/>')
        doc_pr = f'<wp:docPr id="{n}" name="Picture {n}" descr="{attr(im.alt)}"/><wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
        if im.inline or not im.anchor:
            return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">{common}'
                    f'<wp:effectExtent l="0" t="0" r="0" b="0"/>{doc_pr}{graphic}</wp:inline></w:drawing></w:r>')
        a = im.anchor

        def pos(axis: str, rel: str, align: str | None, off: int) -> str:
            inner = f"<wp:align>{align}</wp:align>" if align else f"<wp:posOffset>{hu_to_emu(off)}</wp:posOffset>"
            return f'<wp:position{axis} relativeFrom="{rel}">{inner}</wp:position{axis}>'

        wrap = {"square": '<wp:wrapSquare wrapText="bothSides"/>', "topbottom": "<wp:wrapTopAndBottom/>"}.get(a.get("wrap"), "<wp:wrapNone/>")
        behind = "1" if a.get("wrap") == "behind" else "0"
        return (f'<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="114300" distR="114300" simplePos="0" relativeHeight="{n}" '
                f'behindDoc="{behind}" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                f'{pos("H", {"page": "page", "margin": "margin"}.get(a.get("h_rel"), "column"), a.get("h_align"), a.get("h_off", 0))}'
                f'{pos("V", {"page": "page", "margin": "margin"}.get(a.get("v_rel"), "paragraph"), a.get("v_align"), a.get("v_off", 0))}'
                f'{common}<wp:effectExtent l="0" t="0" r="0" b="0"/>{wrap}{doc_pr}{graphic}</wp:anchor></w:drawing></w:r>')

    # -- blocks ----------------------------------------------------------------------------------------------

    def blocks(self, part: _Part, blocks: list, last_para: bool = False, sect: str = "", width: int = 0) -> str:
        out = []
        for b in blocks:
            if isinstance(b, ir.Paragraph):
                out.append(self.paragraph(part, b))
            elif isinstance(b, ir.Table):
                out.append(self.table(part, b, width))
        if last_para and (not blocks or isinstance(blocks[-1], ir.Table)):
            out.append("<w:p/>")
        return "".join(out)

    def effective(self, p: ir.Paragraph) -> ir.ParaFmt:
        st = self.doc.styles.get(p.style or "")
        return (st.para if st else ir.ParaFmt()).over(p.fmt)

    def paragraph(self, part: _Part, p: ir.Paragraph, sect: str = "") -> str:
        fmt = ir.ParaFmt(**{k: v for k, v in vars(p.fmt).items()})
        num = None
        if p.list_id and p.list_id in self.list_nums:
            num = (self.list_nums[p.list_id], min(p.list_level, 8))
            eff = self.effective(p)
            fmt.left, fmt.first = (eff.left or 0), (eff.first or 0)
        outline = p.outline if p.outline and not (self.doc.styles.get(p.style or "") and self.doc.styles[p.style].outline == p.outline) else None
        pre = '<w:r><w:br w:type="column"/></w:r>' if p.fmt.break_before == "column" else ""
        ppr = self.ppr(fmt, self.style_id(p.style), outline, num, sect=sect)
        return f"<w:p>{ppr}{pre}{self.inlines(part, p.inlines)}</w:p>"

    def border(self, tag: str, b: ir.Border | None) -> str:
        if b is None:
            return ""
        if b.kind == "none":
            return f'<w:{tag} w:val="nil"/>'
        sz = max(2, min(96, round(b.width * 8)))
        return f'<w:{tag} w:val="{_BORDER.get(b.kind, "single")}" w:sz="{sz}" w:space="0" w:color="{_hex(b.color)}"/>'

    def table(self, part: _Part, t: ir.Table, width: int) -> str:
        cols = list(t.cols) or [1000]
        total = sum(cols)
        if width and total > width:
            cols = [max(1, round(c * width / total)) for c in cols]
            total = sum(cols)
        ncols = len(cols)
        # occupancy: for every row the cells starting there and the ones continued from above
        nrows = len(t.rows)
        starts: list[dict[int, ir.Cell]] = [dict() for _ in range(nrows)]
        cont: list[dict[int, ir.Cell]] = [dict() for _ in range(nrows)]
        for r, row in enumerate(t.rows):
            for c in row.cells:
                if c.col < ncols:
                    starts[r][c.col] = c
                    for rr in range(r + 1, min(r + c.rowspan, nrows)):
                        cont[rr][c.col] = c
        jc = {"center": '<w:jc w:val="center"/>', "right": '<w:jc w:val="right"/>'}.get(t.align or "", "")
        out = [f'<w:tbl><w:tblPr><w:tblW w:w="{hu_to_twips(total)}" w:type="dxa"/>{jc}<w:tblLayout w:type="fixed"/>'
               f'<w:tblCellMar><w:left w:w="102" w:type="dxa"/><w:right w:w="102" w:type="dxa"/></w:tblCellMar>'
               f'<w:tblLook w:val="0000"/></w:tblPr><w:tblGrid>']
        out += [f'<w:gridCol w:w="{hu_to_twips(c)}"/>' for c in cols]
        out.append("</w:tblGrid>")
        for r, row in enumerate(t.rows):
            trpr = ""
            if row.height:
                trpr += f'<w:trHeight w:val="{hu_to_twips(row.height)}" w:hRule="atLeast"/>'
            if row.header:
                trpr += "<w:tblHeader/>"
            out.append(f"<w:tr>{'<w:trPr>' + trpr + '</w:trPr>' if trpr else ''}")
            col = 0
            while col < ncols:
                if col in starts[r]:
                    c = starts[r][col]
                    span = max(1, min(c.colspan, ncols - col))
                    out.append(self.cell(part, c, cols, col, span, "restart" if c.rowspan > 1 else None))
                    col += span
                elif col in cont[r]:
                    c = cont[r][col]
                    span = max(1, min(c.colspan, ncols - col))
                    out.append(self.cell(part, c, cols, col, span, "continue"))
                    col += span
                else:  # a hole in the grid: an empty cell keeps the row complete
                    out.append(f'<w:tc><w:tcPr><w:tcW w:w="{hu_to_twips(cols[col])}" w:type="dxa"/></w:tcPr><w:p/></w:tc>')
                    col += 1
            out.append("</w:tr>")
        out.append("</w:tbl>")
        return "".join(out)

    def cell(self, part: _Part, c: ir.Cell, cols: list, col: int, span: int, vmerge: str | None) -> str:
        w = sum(cols[col:col + span])
        pr = [f'<w:tcW w:w="{hu_to_twips(w)}" w:type="dxa"/>']
        if span > 1:
            pr.append(f'<w:gridSpan w:val="{span}"/>')
        if vmerge:
            pr.append('<w:vMerge w:val="restart"/>' if vmerge == "restart" else "<w:vMerge/>")
        if c.borders:
            pr.append("<w:tcBorders>" + "".join(self.border(tag, c.borders.get(side)) for tag, side in
                                              (("top", "top"), ("left", "left"), ("bottom", "bottom"), ("right", "right"))) + "</w:tcBorders>")
        if c.fill:
            pr.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{_hex(c.fill)}"/>')
        if c.margins:
            l, r, t, b = (hu_to_twips(x) for x in c.margins)
            pr.append(f'<w:tcMar><w:top w:w="{t}" w:type="dxa"/><w:left w:w="{l}" w:type="dxa"/>'
                      f'<w:bottom w:w="{b}" w:type="dxa"/><w:right w:w="{r}" w:type="dxa"/></w:tcMar>')
        pr.append(f'<w:vAlign w:val="{ {"center": "center", "bottom": "bottom"}.get(c.valign, "top") }"/>')
        body = "" if vmerge == "continue" else self.blocks(part, c.blocks, last_para=True)
        if vmerge == "continue" or not body:
            body = "<w:p/>"
        return f"<w:tc><w:tcPr>{''.join(pr)}</w:tcPr>{body}</w:tc>"

    # -- parts -----------------------------------------------------------------------------------------------

    def styles_xml(self) -> bytes:
        doc = self.doc
        base = doc.default_char
        out = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {ROOT_NS}>'
               f'<w:docDefaults><w:rPrDefault>{self.rpr(base)}</w:rPrDefault><w:pPrDefault/></w:docDefaults>']
        used: set[str] = set()
        for st in doc.styles.values():
            if st.kind != "para":
                continue
            if st.builtin == "Normal":
                sid, name = "Normal", "Normal"
            elif st.builtin and st.builtin.startswith("Heading "):
                sid, name = st.builtin.replace(" ", ""), st.builtin.lower()
            else:
                sid, name = "S" + "".join(ch for ch in st.id if ch.isalnum()), st.name
            if sid in used:
                sid = f"{sid}_{len(used)}"
            used.add(sid)
            self.style_ids[st.id] = sid
        for st in doc.styles.values():
            if st.kind != "para":
                continue
            sid = self.style_ids[st.id]
            name = "Normal" if sid == "Normal" else (st.builtin.lower() if st.builtin and st.builtin.startswith("Heading ") else st.name)
            nxt = self.style_ids.get(st.next or "", sid)
            default = ' w:default="1"' if sid == "Normal" else ""
            out.append(f'<w:style w:type="paragraph"{default} w:styleId="{attr(sid)}"><w:name w:val="{attr(name)}"/>'
                       f'<w:next w:val="{attr(nxt)}"/><w:qFormat/>'
                       f'{self.ppr(st.para, outline=st.outline)}{self.rpr(st.char)}</w:style>')
        out.append("</w:styles>")
        return "".join(out).encode()

    def numbering_xml(self) -> bytes | None:
        used = {}
        # only lists that paragraphs use (anywhere, notes and headers included)
        self._collect_lists(used)
        if not used:
            return None
        abstracts, nums = [], []
        for n, (lid, ld) in enumerate(used.items()):
            self.list_nums[lid] = n + 1
            levels = list(ld.levels) or [ir.ListLevel()]
            while len(levels) < 9:
                levels.append(levels[-1])
            lv = []
            for i, L in enumerate(levels[:9]):
                fmt = _NUMFMT.get(L.fmt, "decimal")
                text = L.text if L.fmt != "none" else ""
                left = 400 * (i + 1)
                lv.append(f'<w:lvl w:ilvl="{i}"><w:start w:val="{L.start}"/><w:numFmt w:val="{fmt}"/><w:suff w:val="space"/>'
                          f'<w:lvlText w:val="{attr(text)}"/><w:lvlJc w:val="left"/>'
                          f'<w:pPr><w:ind w:left="{left}" w:hanging="400"/></w:pPr></w:lvl>')
            abstracts.append(f'<w:abstractNum w:abstractNumId="{n}"><w:multiLevelType w:val="multilevel"/>{"".join(lv)}</w:abstractNum>')
            nums.append(f'<w:num w:numId="{n + 1}"><w:abstractNumId w:val="{n}"/></w:num>')
        return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {ROOT_NS}>'
                + "".join(abstracts) + "".join(nums) + "</w:numbering>").encode()

    def _collect_lists(self, used: dict) -> None:
        def walk(blocks: list) -> None:
            for b in blocks:
                if isinstance(b, ir.Paragraph):
                    if b.list_id and b.list_id in self.doc.lists:
                        used.setdefault(b.list_id, self.doc.lists[b.list_id])
                    for it in ir.walk_inlines(b.inlines):
                        if isinstance(it, ir.Note):
                            walk(it.blocks)
                elif isinstance(b, ir.Table):
                    for r in b.rows:
                        for c in r.cells:
                            walk(c.blocks)

        for s in self.doc.sections:
            walk(s.blocks)
            for d in (s.headers, s.footers):
                for bl in d.values():
                    walk(bl)

    def hf_part(self, kind: str, blocks: list, width: int) -> tuple[str, _Part]:
        self.hf_count += 1
        name = f"word/{kind}{self.hf_count}.xml"
        part = _Part(name)
        tag = "hdr" if kind == "header" else "ftr"
        body = self.blocks(part, blocks, last_para=True, width=width)
        xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} {ROOT_NS}>{body}</w:{tag}>'.encode()
        self.parts.append((part, xml, f"application/vnd.openxmlformats-officedocument.wordprocessingml.{kind}+xml"))
        return name.rsplit("/", 1)[1], part

    def sect_pr(self, doc_part: _Part, sec: ir.Section, width: int) -> str:
        refs = []
        for kind, store in (("header", sec.headers), ("footer", sec.footers)):
            for typ in ("default", "even", "first"):
                if typ in store:
                    fname, _p = self.hf_part(kind, store[typ], width)
                    rid = doc_part.rel(REL + kind, fname)
                    refs.append(f'<w:{kind}Reference w:type="{typ}" r:id="{rid}"/>')
        if sec.even_odd:
            self.has_even_odd = True
        pg = sec.page
        w, h = pg.width, pg.height
        orient = ' w:orient="landscape"' if w > h else ""
        cols = ""
        if sec.columns > 1:
            cols = f'<w:cols w:num="{sec.columns}" w:space="{hu_to_twips(sec.column_gap)}"/>'
        start = f'<w:pgNumType w:start="{sec.page_start}"/>' if sec.page_start else ""
        lines = ""
        if n := sec.line_numbers:
            restart = {"page": "newPage", "section": "newSection", "continuous": "continuous"}[n["restart"]]
            lines = (f'<w:lnNumType w:countBy="{n["count_by"]}" w:start="{n["start"]}" '
                     f'w:distance="{hu_to_twips(n["distance"])}" w:restart="{restart}"/>')
        return (f'<w:sectPr>{"".join(refs)}<w:pgSz w:w="{hu_to_twips(w)}" w:h="{hu_to_twips(h)}"{orient}/>'
                f'<w:pgMar w:top="{hu_to_twips(pg.top + pg.header)}" w:right="{hu_to_twips(pg.right)}" '
                f'w:bottom="{hu_to_twips(pg.bottom + pg.footer)}" w:left="{hu_to_twips(pg.left)}" '
                f'w:header="{hu_to_twips(pg.top)}" w:footer="{hu_to_twips(pg.bottom)}" w:gutter="{hu_to_twips(pg.gutter)}"/>'
                f'{lines}{start}{cols}</w:sectPr>')

    def notes_xml(self, kind: str, notes: list[list]) -> tuple[bytes, _Part]:
        part = _Part(f"word/{kind}s.xml")
        tag = kind + "s"
        self._in_note = kind
        items = [f'<w:{kind} w:type="separator" w:id="-1"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:separator/></w:r></w:p></w:{kind}>',
                 f'<w:{kind} w:type="continuationSeparator" w:id="0"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:continuationSeparator/></w:r></w:p></w:{kind}>']
        i = 0
        while i < len(notes):  # (notes inside notes are not possible: the reader writes them into the outer one)
            blocks = notes[i]
            i += 1
            body = self.blocks(part, blocks, last_para=True)
            items.append(f'<w:{kind} w:id="{i}">{body}</w:{kind}>')
        xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} {ROOT_NS}>{"".join(items)}</w:{tag}>'.encode()
        return xml, part

    def comments_xml(self) -> tuple[bytes, _Part]:
        part = _Part("word/comments.xml")
        items = []
        for c in self.comments:
            date = f' w:date="{attr(c.date.replace(" ", "T") + (":00" if len(c.date) == 16 else ""))}"' if len(c.date) >= 16 else ""
            items.append(f'<w:comment w:id="{c.id}" w:author="{attr(c.author)}"{date}>{self.blocks(part, c.blocks) or "<w:p/>"}</w:comment>')
        xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments {ROOT_NS}>{"".join(items)}</w:comments>'.encode()
        return xml, part

    def build(self) -> bytes:
        doc = self.doc
        styles = self.styles_xml()
        numbering = self.numbering_xml()
        main = _Part("word/document.xml")
        body: list[str] = []
        nsec = len(doc.sections)
        for i, sec in enumerate(doc.sections):
            pg = sec.page
            width = pg.width - pg.left - pg.right - pg.gutter
            self.text_width = width
            last = i == nsec - 1
            sp = self.sect_pr(main, sec, width)
            blocks = list(sec.blocks) or [ir.Paragraph(doc.default_style)]
            if last:
                body.append(self.blocks(main, blocks, width=width))
                body.append(sp)
            else:
                # a section break lives in the last paragraph of the section
                if isinstance(blocks[-1], ir.Paragraph):
                    body.append(self.blocks(main, blocks[:-1], width=width))
                    body.append(self.paragraph(main, blocks[-1], sect=sp))
                else:
                    body.append(self.blocks(main, blocks, width=width))
                    body.append(f"<w:p><w:pPr>{sp}</w:pPr></w:p>")
        doc_xml = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {ROOT_NS}><w:body>'
                   + "".join(body) + "</w:body></w:document>").encode()
        extra: list[tuple[str, bytes, str]] = []
        if self.footnotes:
            xml, p = self.notes_xml("footnote", self.footnotes)
            main.rel(REL + "footnotes", "footnotes.xml")
            extra.append((p.name, xml, "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"))
            self.parts.append((p, b"", ""))
        if self.endnotes:
            xml, p = self.notes_xml("endnote", self.endnotes)
            main.rel(REL + "endnotes", "endnotes.xml")
            extra.append((p.name, xml, "application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"))
            self.parts.append((p, b"", ""))
        if self.comments:
            xml, p = self.comments_xml()
            main.rel(REL + "comments", "comments.xml")
            extra.append((p.name, xml, "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"))
            self.parts.append((p, b"", ""))
        main.rel(REL + "styles", "styles.xml")
        if numbering:
            main.rel(REL + "numbering", "numbering.xml")
        main.rel(REL + "settings", "settings.xml")
        main.rel(REL + "fontTable", "fontTable.xml")
        faces = sorted(set(re.findall(r'w:(?:ascii|eastAsia)="([^"]+)"', doc_xml.decode() + styles.decode())))
        font_table = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:fonts {ROOT_NS}>' + "".join(
            f'<w:font w:name="{f}"><w:charset w:val="81"/><w:family w:val="auto"/><w:pitch w:val="variable"/></w:font>' for f in faces)
            + "</w:fonts>").encode()
        settings = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:settings {ROOT_NS}>'
                    + ("<w:evenAndOddHeaders/>" if self.has_even_odd else "") + '<w:defaultTabStop w:val="800"/>'
                    + ('<w:footnotePr><w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr>' if self.footnotes else "")
                    + ('<w:endnotePr><w:endnote w:id="-1"/><w:endnote w:id="0"/></w:endnotePr>' if self.endnotes else "")
                    + '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>'
                    + "</w:settings>").encode()
        meta = doc.meta
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
                'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
                'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                f'<dc:title>{esc(meta.get("title", ""))}</dc:title><dc:subject>{esc(meta.get("subject", ""))}</dc:subject>'
                f'<dc:creator>{esc(meta.get("creator", ""))}</dc:creator><cp:keywords>{esc(meta.get("keywords", ""))}</cp:keywords>'
                f'<dc:description>{esc(meta.get("description", ""))}</dc:description>'
                f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
                f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified></cp:coreProperties>').encode()
        app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties '
               'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
               '<Application>opendocs-hwp</Application></Properties>').encode()

        files: list[tuple[str, bytes]] = []
        overrides: list[tuple[str, str]] = []
        files.append(("word/document.xml", doc_xml))
        overrides.append(("/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"))
        files.append(("word/styles.xml", styles))
        overrides.append(("/word/styles.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"))
        if numbering:
            files.append(("word/numbering.xml", numbering))
            overrides.append(("/word/numbering.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"))
        files.append(("word/settings.xml", settings))
        overrides.append(("/word/settings.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"))
        files.append(("word/fontTable.xml", font_table))
        overrides.append(("/word/fontTable.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"))
        for name, xml, ct in extra:
            files.append((name, xml))
            overrides.append(("/" + name, ct))
        for part, xml, ct in self.parts:
            if xml:
                files.append((part.name, xml))
                overrides.append(("/" + part.name, ct))
            if part.rels:
                rn = part.name.rsplit("/", 1)
                files.append((f"{rn[0]}/_rels/{rn[1]}.rels", part.rels_xml()))
        files.append(("word/_rels/document.xml.rels", main.rels_xml()))
        for name, data in self.media.values():
            files.append((f"word/media/{name}", data))
        files.append(("docProps/core.xml", core))
        files.append(("docProps/app.xml", app))
        overrides.append(("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"))
        overrides.append(("/docProps/app.xml", "application/vnd.openxmlformats-officedocument.extended-properties+xml"))
        exts = sorted({n.rsplit(".", 1)[1] for n, _ in self.media.values()})
        ctypes = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                  '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                  '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                  f'<Default Extension="xml" ContentType="{CT_XML}"/>'
                  + "".join(f'<Default Extension="{e}" ContentType="{_MIME[e]}"/>' for e in exts)
                  + "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides) + "</Types>").encode()
        root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                     '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                     f'<Relationship Id="rId1" Type="{REL}officeDocument" Target="word/document.xml"/>'
                     '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                     f'<Relationship Id="rId3" Type="{REL}extended-properties" Target="docProps/app.xml"/>'
                     '</Relationships>').encode()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", ctypes)
            z.writestr("_rels/.rels", root_rels)
            for name, data in files:
                z.writestr(name, data, zipfile.ZIP_STORED if name.startswith("word/media/") else zipfile.ZIP_DEFLATED)
        return buf.getvalue()


def from_doc(doc: ir.Doc) -> bytes:
    return _Writer(doc).build()


def export_ex(data: bytes) -> tuple[bytes, list[str]]:
    doc = read_hwpx(data)
    return from_doc(doc), doc.warnings


def export(data: bytes) -> bytes:
    return export_ex(data)[0]
