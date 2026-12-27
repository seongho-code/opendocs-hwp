"""The neutral model in ``office.ir`` -> HWPX bytes, through the library's writer (``HwpxDocument`` and its nodes).

The result is a new unsaved document: the editor opens it and the user saves it as .hwpx or .hwp. Styles of the source
become styles of the document (under their own names), lists become 문단 번호 / 글머리표 definitions, hyperlinks become
HYPERLINK fields, comments 메모 (MEMO fields), bookmarks 책갈피, footnotes/endnotes 각주/미주, headers/footers 머리말/꼬리말
(page numbers as 쪽 번호 auto numbers). A different first page header/footer, which 한글 does not have, becomes "첫 쪽
감추기" plus a borderless text box on that page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from ..hwpx import linenumber as LN
from ..hwpx.document import HwpxDocument
from ..hwpx.header import Bullet, BorderFill, BorderLine, Numbering, ParaHead, ParaPr, Strikeout, Style, Underline, WinBrush, LANGS, per_lang
from ..hwpx.notes import NoteNode
from ..hwpx.picture import PictureNode
from ..hwpx.section import (AutoNumber, HeaderFooterNode, LineBreak, PageSetup, ParagraphNode, RunNode, Tab, WriteContext,
                            sub_list)
from ..hwpx.table import CellNode, DEFAULT_CELL_MARGIN, MIN_CELL_HEIGHT, TableNode
from ..hwpx.xmlwriter import Element
from . import ir

_BORDER_WIDTHS = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
_NUM_FORMATS = {"decimal": "DIGIT", "upperRoman": "ROMAN_CAPITAL", "lowerRoman": "ROMAN_SMALL", "upperLetter": "LATIN_CAPITAL",
                "lowerLetter": "LATIN_SMALL", "ganada": "HANGUL_SYLLABLE", "chosung": "HANGUL_JAMO", "circled": "CIRCLED_DIGIT",
                "none": "DIGIT"}
_LINE = {"single": "SOLID", "dashed": "DOT", "dotted": "DASH", "double": "DOUBLE_SLIM", "none": "NONE"}
_ALIGN = {"left": "LEFT", "right": "RIGHT", "center": "CENTER", "justify": "JUSTIFY", "distribute": "DISTRIBUTE"}
MAX_DEPTH = 30


class _Bookmark:
    def __init__(self, name: str) -> None:
        self.name = name

    def to_element(self, ctx: WriteContext) -> Element:
        return Element("hp:ctrl", children=[Element("hp:bookmark", {"name": self.name})])


class _FieldBegin:
    def __init__(self, fid: int, target: str) -> None:
        self.fid, self.target = fid, target

    def to_element(self, ctx: WriteContext) -> Element:
        from ..app.marks import FIELD_IDS_HWPX, escape_link, DEFAULT_LINK_FLAGS

        low = self.target.lower()
        cat = "HWPHYPERLINK_TYPE_BOOKMARK" if self.target.startswith("#") else "HWPHYPERLINK_TYPE_EMAIL" if low.startswith("mailto:") else "HWPHYPERLINK_TYPE_URL"
        params = Element("hp:parameters", {"cnt": 5, "name": ""}, [
            Element("hp:integerParam", {"name": "Prop"}, ["0"]),
            Element("hp:stringParam", {"name": "Command"}, [escape_link(self.target) + DEFAULT_LINK_FLAGS]),
            Element("hp:stringParam", {"name": "Path"}, [self.target]),
            Element("hp:stringParam", {"name": "Category"}, [cat]),
            Element("hp:stringParam", {"name": "TargetType"}, ["HWPHYPERLINK_TARGET_BOOKMARK"]),
        ])
        begin = Element("hp:fieldBegin", {"id": self.fid, "type": "HYPERLINK", "name": "", "editable": 0, "dirty": 0, "zorder": -1,
                                          "fieldid": FIELD_IDS_HWPX["HYPERLINK"]}, [params])
        return Element("hp:ctrl", children=[begin])


class _Dutmal:
    def __init__(self, base: str, text: str) -> None:
        self.base, self.text = base, text

    def to_element(self, ctx: WriteContext) -> Element:
        return Element("hp:dutmal", {"posType": "TOP", "szRatio": 0, "option": 0, "styleIDRef": 0, "align": "CENTER"},
                       [Element("hp:mainText", children=[self.base]), Element("hp:subText", children=[self.text])])


class _FieldEnd:
    def __init__(self, fid: int) -> None:
        self.fid = fid

    def to_element(self, ctx: WriteContext) -> Element:
        from ..app.marks import FIELD_IDS_HWPX

        return Element("hp:ctrl", children=[Element("hp:fieldEnd", {"beginIDRef": self.fid, "fieldid": FIELD_IDS_HWPX["HYPERLINK"]})])


class _MemoBegin:
    """A memo as the editor writes it (app/marks.py, app/memo.py)."""

    def __init__(self, fid: int, number: int, author: str, date: str, paragraphs: list) -> None:
        self.fid, self.number, self.author, self.date, self.paragraphs = fid, number, author, date, paragraphs

    def to_element(self, ctx: WriteContext) -> Element:
        from ..app.memo import hwpx_params

        params = [Element("hp:stringParam" if string else "hp:integerParam", {"name": name}, [text])
                  for name, text, string in hwpx_params(self.number, self.author, self.date)]
        begin = Element("hp:fieldBegin", {"id": self.fid, "type": "MEMO", "name": "", "editable": 1, "dirty": 0, "zorder": -1,
                                          "fieldid": self.fid},
                        [Element("hp:parameters", {"cnt": len(params), "name": ""}, params), sub_list(self.paragraphs, ctx)])
        return Element("hp:ctrl", children=[begin])


class _MemoEnd:
    def __init__(self, fid: int) -> None:
        self.fid = fid

    def to_element(self, ctx: WriteContext) -> Element:
        return Element("hp:ctrl", children=[Element("hp:fieldEnd", {"beginIDRef": self.fid, "fieldid": self.fid})])


@dataclass
class _PageBox:
    """A borderless text box at a fixed place of the paper (the first page header or footer)."""

    paragraphs: list
    x: int
    y: int
    width: int
    height: int
    valign: str
    wrap: str

    def to_element(self, ctx: WriteContext) -> Element:
        from ..app.objects import hwpx_element

        pos = {"textWrap": self.wrap, "textFlow": "BOTH_SIDES", "flowWithText": False, "allowOverlap": True, "vertRelTo": "PAPER",
               "horzRelTo": "PAPER", "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": self.y, "horzOffset": self.x}
        box = hwpx_element({"type": "rect", "width": self.width, "height": self.height, "inline": False, "pos": pos,
                            "outMargin": [0, 0, 0, 0], "line": None, "fill": None, "radius": 0, "orig": (self.width, self.height),
                            "text": {"margin": [0, 0, 0, 0], "vAlign": self.valign}}, ctx)
        draw = next(c for c in box.children if c.tag == "hp:drawText")
        holder = next(c for c in draw.children if c.tag == "hp:subList")
        for p in self.paragraphs:
            holder.append(p.to_element(ctx))
        return box


@dataclass
class _AnchoredPicture(PictureNode):
    anchor: dict | None = None

    def to_element(self, ctx: WriteContext) -> Element:
        pic = super().to_element(ctx)
        a = self.anchor
        if not a:
            return pic
        pic.attrs["textWrap"] = {"square": "SQUARE", "topbottom": "TOP_AND_BOTTOM", "behind": "BEHIND_TEXT", "front": "IN_FRONT_OF_TEXT"}.get(a.get("wrap"), "SQUARE")
        for child in pic.children:
            if isinstance(child, Element) and child.tag == "hp:pos":
                page_h, page_v = a.get("h_rel") == "page", a.get("v_rel") == "page"
                child.attrs.update({
                    "treatAsChar": 0, "vertRelTo": "PAPER" if page_v else "PARA", "horzRelTo": "PAPER" if page_h else "COLUMN",
                    "horzAlign": _ALIGN.get(a.get("h_align") or "left", "LEFT"), "vertAlign": {"top": "TOP", "center": "CENTER", "bottom": "BOTTOM"}.get(a.get("v_align") or "top", "TOP"),
                    "horzOffset": int(a.get("h_off") or 0), "vertOffset": int(a.get("v_off") or 0), "allowOverlap": 1})
        return pic


class _Builder:
    def __init__(self, doc: ir.Doc) -> None:
        self.doc = doc
        self.hd = HwpxDocument()
        self.hdr = self.hd.header
        self.style_ids: dict[str, int] = {}
        self.fid = 100
        self.list_ids: dict[tuple, tuple] = {}
        self.numbering_ids: dict[str, int] = {}
        self.text_width = 0
        self.cur_page = PageSetup()
        self.note_style = {"footnote": "각주", "endnote": "미주"}
        self.memos: dict[int, int] = {}  # comment id -> field id of the open memo
        self.memo_count = 0

    # -- fonts, char and paragraph shapes --------------------------------------------------------------------

    def font_refs(self, ea: str | None, latin: str | None, base: tuple) -> tuple:
        if not (ea or latin):
            return base
        e = self.hdr.ensure_font(ea or latin)
        l = self.hdr.ensure_font(latin or ea)
        return tuple((e if lang in ("HANGUL", "HANJA", "JAPANESE") else l)[i] for i, lang in enumerate(LANGS))

    def char_pr(self, base_id: int, f: ir.CharFmt) -> int:
        if f.empty():
            return base_id
        base = self.hdr.char_prs[base_id]
        ch: dict = {}
        if f.ea or f.latin:
            ch["font_ref"] = self.font_refs(f.ea, f.latin, base.font_ref)
        if f.size:
            ch["height"] = max(100, min(round(f.size * 100), 409600))
        if f.bold is not None:
            ch["bold"] = f.bold
        if f.italic is not None:
            ch["italic"] = f.italic
        if f.underline is not None:
            ch["underline"] = Underline() if f.underline == "none" else Underline(
                "BOTTOM", {"double": "DOUBLE_SLIM", "dash": "DOT", "dot": "DASH"}.get(f.underline, "SOLID"), "#000000")
        if f.strike is not None:
            ch["strikeout"] = Strikeout("SOLID") if f.strike else Strikeout()
        if f.color:
            ch["text_color"] = f.color.upper()
        if f.shade is not None:
            ch["shade_color"] = "none" if f.shade == "none" else f.shade.upper()
        if f.vert is not None:
            ch["supscript"], ch["subscript"] = f.vert == "super", f.vert == "sub"
        if f.spacing is not None:
            size = (f.size or base.height / 100) or 10
            ch["spacing"] = per_lang(max(-50, min(50, round(f.spacing / size * 100))))
        return self.hdr.add_char_pr(replace(base, **ch))

    def para_pr(self, f: ir.ParaFmt, size: float | None = None, heading: tuple | None = None) -> int:
        base = self.hdr.para_prs[0]
        ch: dict = {}
        if f.align:
            ch["align"] = _ALIGN.get(f.align, "JUSTIFY")
        if f.first is not None:
            ch["indent"] = f.first
        if f.left is not None:
            ch["margin_left"] = f.left
        if f.right is not None:
            ch["margin_right"] = f.right
        if f.before is not None:
            ch["space_before"] = max(0, f.before)
        if f.after is not None:
            ch["space_after"] = max(0, f.after)
        if f.line is not None:
            if f.line_kind in ("fixed", "atleast"):
                ch["line_spacing"] = max(50, min(500, round(f.line / ((size or 10) * 100 * 1.2) * 100)))
            else:
                ch["line_spacing"] = max(50, min(500, f.line))
        if f.keep_next is not None:
            ch["keep_with_next"] = f.keep_next
        if f.keep_lines is not None:
            ch["keep_lines"] = f.keep_lines
        if f.widow is not None:
            ch["widow_orphan"] = f.widow
        if f.suppress_ln:
            ch["suppress_line_numbers"] = True
        if heading:
            ch["heading_type"], ch["heading_id_ref"], ch["heading_level"] = heading
        return self.hdr.add_para_pr(replace(base, **ch))

    # -- lists -----------------------------------------------------------------------------------------------

    def heading_for(self, lid: str | None, level: int) -> tuple | None:
        if not lid or lid not in self.doc.lists:
            return None
        key = (lid, level)
        if key in self.list_ids:
            return self.list_ids[key]
        ld = self.doc.lists[lid]
        levels = ld.levels or [ir.ListLevel()]
        L = levels[min(level, len(levels) - 1)]
        if L.fmt == "bullet":
            ch = (L.text or "•")[:1] or "•"
            res = ("BULLET", self.hdr.add_bullet(Bullet(char=ch)), min(level, 9))
        else:
            if lid not in self.numbering_ids:
                heads = []
                for i in range(10):
                    lv = levels[min(i, len(levels) - 1)]
                    text = re.sub(r"%(\d)", r"^\1", lv.text) if lv.fmt != "none" and lv.text else None
                    heads.append(ParaHead(i + 1, _NUM_FORMATS.get(lv.fmt, "DIGIT"), text, start=max(1, lv.start)))
                self.numbering_ids[lid] = self.hdr.add_numbering(Numbering(heads=tuple(heads)))
            res = ("NUMBER", self.numbering_ids[lid], min(level, 9))
        self.list_ids[key] = res
        return res

    # -- styles ----------------------------------------------------------------------------------------------

    def styles(self) -> None:
        base_style = self.hdr.styles
        names = {s.name for s in base_style}
        ids: dict[str, int] = {}
        order = [s for s in self.doc.styles.values() if s.kind == "para"]
        for i, st in enumerate(order):
            ids[st.id] = len(base_style) + i
        for st in order:
            name = st.name or st.id
            while name in names:
                name += "'"
            names.add(name)
            cp = self.char_pr(0, self.doc.default_char.over(st.char))
            size = (self.doc.default_char.over(st.char)).size
            pp = self.para_pr(st.para, size)
            nxt = ids.get(st.next or "", ids[st.id])
            self.hdr.add_style(Style(name, name, pp, cp, nxt))
        self.style_ids = ids

    # -- paragraphs ------------------------------------------------------------------------------------------

    def style_of(self, p: ir.Paragraph) -> tuple[int, ir.Style | None]:
        sid = p.style if p.style in self.style_ids else self.doc.default_style
        st = self.doc.styles.get(sid or "")
        return self.style_ids.get(sid or "", 0), st

    def paragraph(self, p: ir.Paragraph, default_style: int | None = None) -> ParagraphNode:
        hwp_style, st = self.style_of(p)
        if p.style not in self.style_ids and default_style is not None:
            hwp_style, st = default_style, None
        base_fmt = st.para if st else ir.ParaFmt()
        eff = base_fmt.over(p.fmt)
        size = (self.doc.default_char.over(st.char if st else ir.CharFmt())).size
        heading = self.heading_for(p.list_id, p.list_level)
        para_pr = self.para_pr(eff, size, heading)
        base_char = self.hdr.styles[hwp_style].char_pr_id
        node = ParagraphNode(para_pr_id=para_pr, style_id=hwp_style, char_pr_id=base_char,
                             page_break=p.fmt.break_before == "page", column_break=p.fmt.break_before == "column")
        run_base = self.doc.default_char.over(st.char) if st else self.doc.default_char
        self.inlines(node, p.inlines, base_char, run_base)
        return node

    def inlines(self, node: ParagraphNode, items: list, base_char: int, base_fmt: ir.CharFmt) -> None:
        def run_for(fmt: ir.CharFmt) -> RunNode:
            cid = self.char_pr(base_char, fmt)
            if node.runs and node.runs[-1].char_pr_id == cid:
                return node.runs[-1]
            r = RunNode(cid)
            node.runs.append(r)
            return r

        for it in items:
            if isinstance(it, ir.Text):
                if it.text:
                    run_for(it.fmt).content.append(it.text)
            elif isinstance(it, ir.Ruby):
                run_for(it.fmt).content.append(_Dutmal(it.base, it.text))
            elif isinstance(it, ir.Tab):
                run_for(it.fmt).content.append(Tab())
            elif isinstance(it, ir.Br):
                if it.kind == "line":
                    run_for(it.fmt).content.append(LineBreak())
            elif isinstance(it, ir.Image):
                w, h = max(it.w, 100), max(it.h, 100)
                try:
                    pic = self.hd._picture_node(it.data, w, h)
                except ValueError:
                    continue
                if not it.inline and it.anchor:
                    pic = _AnchoredPicture(pic.binary_item_id, pic.width, pic.height, pic.image_width, pic.image_height, False, anchor=it.anchor)
                run_for(ir.CharFmt()).content.append(pic)
            elif isinstance(it, ir.Note):
                note = NoteNode(it.kind)
                default = self.hdr.find_style(self.note_style[it.kind])
                for b in it.blocks:
                    if isinstance(b, ir.Paragraph):
                        note.paragraphs.append(self.paragraph(b, default))
                    else:  # a table in a note: its text becomes paragraphs
                        note.paragraphs.extend(self.flatten_table(b, default))
                run_for(ir.CharFmt()).content.append(note)
            elif isinstance(it, ir.NoteRef):
                pass
            elif isinstance(it, ir.PageField):
                fmt = {"upperRoman": "ROMAN_CAPITAL", "lowerRoman": "ROMAN_SMALL", "upperLetter": "LATIN_CAPITAL",
                       "lowerLetter": "LATIN_SMALL"}.get(it.num_format, "DIGIT")
                run_for(it.fmt).content.append(AutoNumber("PAGE" if it.kind == "page" else "TOTAL_PAGE", 1, fmt))
            elif isinstance(it, ir.Link):
                self.fid += 1
                fid = self.fid
                r = run_for(ir.CharFmt())
                r.content.append(_FieldBegin(fid, it.target))
                self.inlines(node, it.children, base_char, base_fmt)
                run_for(ir.CharFmt()).content.append(_FieldEnd(fid))
            elif isinstance(it, ir.Bookmark):
                run_for(ir.CharFmt()).content.append(_Bookmark(it.name))
            elif isinstance(it, ir.CommentStart):
                self.fid += 1
                self.memo_count += 1
                self.memos[it.id] = self.fid
                run_for(ir.CharFmt()).content.append(
                    _MemoBegin(self.fid, self.memo_count, it.author, it.date, self.memo_paragraphs(it.blocks)))
            elif isinstance(it, ir.CommentEnd):
                fid = self.memos.pop(it.id, None)
                if fid is not None:
                    run_for(ir.CharFmt()).content.append(_MemoEnd(fid))

    def memo_paragraphs(self, blocks: list) -> list[ParagraphNode]:
        """A memo holds plain text, in 한글's 메모 style."""
        sid = self.hdr.find_style("메모")
        st = self.hdr.styles[sid]
        out = []
        for b in blocks:
            text = "".join(i.text for i in b.inlines if isinstance(i, ir.Text)) if isinstance(b, ir.Paragraph) else ""
            out.append(ParagraphNode(para_pr_id=st.para_pr_id, style_id=sid, char_pr_id=st.char_pr_id,
                                     runs=[RunNode(st.char_pr_id, [text])] if text else []))
        return out

    def flatten_table(self, t: ir.Table, default: int) -> list[ParagraphNode]:
        out: list[ParagraphNode] = []
        for r in t.rows:
            for c in r.cells:
                for b in c.blocks:
                    if isinstance(b, ir.Paragraph):
                        out.append(self.paragraph(b, default))
        return out

    # -- tables ----------------------------------------------------------------------------------------------

    def border_fill(self, c: ir.Cell) -> int:
        def line(side: str) -> BorderLine:
            b = c.borders.get(side)
            if b is None or b.kind == "none":
                return BorderLine()
            mm = b.width * 25.4 / 72
            w = min(_BORDER_WIDTHS, key=lambda x: abs(x - mm))
            return BorderLine(_LINE.get(b.kind, "SOLID"), f"{w} mm", (b.color or "#000000").upper())

        fill = WinBrush(face_color=c.fill.upper(), hatch_color="#999999", alpha=0) if c.fill else None
        return self.hdr.add_border_fill(BorderFill(left=line("left"), right=line("right"), top=line("top"), bottom=line("bottom"),
                                                  diagonal=BorderLine("SOLID"), fill=fill))

    def table(self, t: ir.Table, depth: int, top: bool) -> ParagraphNode:
        cols = [max(int(c), 200) for c in t.cols] or [2000]
        nrows = len(t.rows)
        total = sum(cols)
        limit = self.text_width if top else 0
        if limit and total > limit > 0:
            cols = [max(200, round(c * limit / total)) for c in cols]
        tn = TableNode(cols, nrows, border_fill_id=self.hdr.add_border_fill(BorderFill()), treat_as_char=True,
                       repeat_header=any(r.header for r in t.rows))
        if top and nrows * 1900 >= self._body_height():
            tn.treat_as_char = False
        for r, row in enumerate(t.rows):
            for c in row.cells:
                if c.col >= len(cols) or r >= nrows:
                    continue
                span_c = max(1, min(c.colspan, len(cols) - c.col))
                span_r = max(1, min(c.rowspan, nrows - r))
                width = sum(cols[c.col:c.col + span_c])
                cell = CellNode(r, c.col, width, span_r, span_c, row.height or MIN_CELL_HEIGHT, self.border_fill(c),
                                {"center": "CENTER", "bottom": "BOTTOM"}.get(c.valign, "TOP"), row.header,
                                tuple(max(0, min(int(x), 5000)) for x in c.margins) if c.margins else DEFAULT_CELL_MARGIN)
                cell.paragraphs = self.blocks_to_paragraphs(c.blocks, depth + 1)
                tn.cells[(r, c.col)] = cell
                for rr in range(r, r + span_r):
                    for cc in range(c.col, c.col + span_c):
                        if (rr, cc) != (r, c.col):
                            tn.covered.add((rr, cc))
        # every grid position must be an anchor or covered; fill holes with empty cells
        for r in range(nrows):
            for c in range(len(cols)):
                if (r, c) not in tn.cells and (r, c) not in tn.covered:
                    tn.cells[(r, c)] = CellNode(r, c, cols[c], 1, 1, MIN_CELL_HEIGHT, self.hdr.add_border_fill(BorderFill()), "TOP", False,
                                                DEFAULT_CELL_MARGIN, [ParagraphNode()])
        holder = ParagraphNode(para_pr_id=self.para_pr(ir.ParaFmt(align=t.align or "left", first=0, left=0, right=0, before=0, after=0)),
                               style_id=0, char_pr_id=self.hdr.styles[0].char_pr_id)
        holder.runs.append(RunNode(holder.char_pr_id, [tn]))
        return holder

    def _body_height(self) -> int:
        p = self.cur_page
        paper = p.width if p.landscape else p.height
        return paper - p.margin_top - p.margin_bottom - p.margin_header - p.margin_footer

    def blocks_to_paragraphs(self, blocks: list, depth: int, top: bool = False) -> list[ParagraphNode]:
        out: list[ParagraphNode] = []
        if depth > MAX_DEPTH:
            return [ParagraphNode()]
        for b in blocks:
            if isinstance(b, ir.Paragraph):
                out.append(self.paragraph(b))
            elif isinstance(b, ir.Table):
                out.append(self.table(b, depth, top))
        return out or [ParagraphNode(para_pr_id=0, style_id=self.style_ids.get(self.doc.default_style or "", 0),
                                     char_pr_id=self.hdr.styles[self.style_ids.get(self.doc.default_style or "", 0)].char_pr_id)]

    # -- first page header / footer --------------------------------------------------------------------------

    def first_page(self, sec: ir.Section, ps: PageSetup, anchor: ParagraphNode) -> None:
        """한글 can only hide the header and footer on a section's first page. What Word shows there instead goes into a
        text box in the header or footer area, anchored to the section's first paragraph; floating pictures keep their
        own place on the paper. [추정]: that 한글 counts a page number inside such a box."""
        paper_h = ps.width if ps.landscape else ps.height
        left = ps.margin_left + ps.margin_gutter
        runs: list[RunNode] = []
        for kind, store in (("머리말", sec.headers), ("꼬리말", sec.footers)):
            blocks = store.get("first") or []
            top = kind == "머리말"
            area = ps.margin_header if top else ps.margin_footer
            area_y = ps.margin_top if top else paper_h - ps.margin_bottom - ps.margin_footer
            kept, floats = [], []
            for b in blocks:
                if isinstance(b, ir.Paragraph):
                    moved = [i for i in b.inlines if isinstance(i, ir.Image) and not i.inline and i.anchor]
                    floats += moved
                    if moved:
                        b = replace(b, inlines=[i for i in b.inlines if not any(i is m for m in moved)])
                kept.append(b)
            for img in floats:
                holder = ParagraphNode()
                self.inlines(holder, [replace(img, anchor=self.on_paper(img, left, area_y))], anchor.char_pr_id, ir.CharFmt())
                runs += holder.runs
            if not _visible(kept):
                continue
            default = self.hdr.find_style("머리말")
            paragraphs = [self.paragraph(b, default) if isinstance(b, ir.Paragraph) else self.table(b, 1, False) for b in kept]
            need = self.height_of(kept, ps.text_width)
            height = max(area, need, 500)
            over = need > area + 300
            if over:
                self.doc.warn(f"첫 쪽 {kind}이 {kind} 영역보다 커서 본문이 밀리거나 겹칠 수 있습니다")
            y = area_y if top else max(0, area_y + area - height)
            runs.append(RunNode(anchor.char_pr_id, [_PageBox(paragraphs, left, y, max(ps.text_width, 1000), height,
                                                               "TOP" if top else "BOTTOM",
                                                               "TOP_AND_BOTTOM" if over else "IN_FRONT_OF_TEXT")]))
            self.doc.warn(f"첫 쪽 {kind}은 첫 쪽에 놓은 글상자로 옮겼습니다")
        anchor.runs[:0] = runs

    def on_paper(self, img: ir.Image, left: int, area_y: int) -> dict:
        """The anchor of a floating picture of a header, measured from the paper."""
        a = dict(img.anchor)
        if a.get("h_rel") != "page":
            spare = self.text_width - img.w
            a["h_off"] = left + {"center": spare // 2, "right": spare}.get(a.get("h_align"), a.get("h_off") or 0)
            a["h_rel"], a["h_align"] = "page", None
        if a.get("v_rel") != "page":
            a["v_off"] = area_y + (a.get("v_off") or 0)
            a["v_rel"], a["v_align"] = "page", None
        return a

    def height_of(self, blocks: list, width: int, depth: int = 0) -> int:
        """A rough height of header content, to see whether it fits its area."""
        total = 0
        for b in blocks if depth <= MAX_DEPTH else ():
            if isinstance(b, ir.Table):
                for row in b.rows:
                    total += max([row.height or 0] + [self.height_of(c.blocks, max(c.width, 1000), depth + 1) + 282
                                                      for c in row.cells])
                continue
            _sid, st = self.style_of(b)
            char = self.doc.default_char.over(st.char if st else ir.CharFmt())
            fmt = (st.para if st else ir.ParaFmt()).over(b.fmt)
            size, used, lines, tallest = char.size or 10, 0.0, 1, 0
            for it in ir.walk_inlines(b.inlines):
                if isinstance(it, ir.Text):
                    own = it.fmt.size or size
                    used += sum(own * (100 if ord(c) > 0x2E7F else 55) for c in it.text)
                elif isinstance(it, ir.Br):
                    lines += 1
                elif isinstance(it, ir.Image) and it.inline:
                    tallest = max(tallest, it.h)
            lines += int(used // max(width, 1000))
            line = fmt.line if fmt.line and fmt.line_kind in ("fixed", "atleast") else round(size * (fmt.line or 100))
            total += max(lines * line, tallest) + (fmt.before or 0) + (fmt.after or 0)
        return total

    # -- document --------------------------------------------------------------------------------------------

    def build(self) -> bytes:
        doc, hd = self.doc, self.hd
        self.styles()
        meta = hd.metadata
        meta.title, meta.creator = doc.meta.get("title", ""), doc.meta.get("creator", "")
        meta.subject, meta.description, meta.keywords = (doc.meta.get("subject", ""), doc.meta.get("description", ""),
                                                         doc.meta.get("keywords", ""))
        for i, sec in enumerate(doc.sections or [ir.Section()]):
            pg = sec.page
            w, h = pg.width, pg.height
            if pg.landscape or w > h:
                w, h, land = min(w, h), max(w, h), True
            else:
                land = False
            ps = PageSetup(width=w, height=h, landscape=land, margin_left=pg.left, margin_right=pg.right, margin_top=pg.top,
                           margin_bottom=pg.bottom, margin_header=pg.header, margin_footer=pg.footer, margin_gutter=pg.gutter)
            self.cur_page = ps
            self.text_width = ps.text_width
            node = hd.sections[0] if i == 0 else hd.add_section(ps)
            node.page = ps
            node.paragraphs[:] = self.blocks_to_paragraphs(sec.blocks, 0, top=True)
            for kind, store in (("header", sec.headers), ("footer", sec.footers)):
                for typ, apply in (("default", "BOTH"), ("even", "EVEN")):
                    if typ in store and store[typ] and (typ == "default" or sec.even_odd):  # else Word ignores it
                        if typ == "default" and sec.even_odd:
                            apply = "ODD"
                        hf = HeaderFooterNode(kind, apply)
                        default = self.hdr.find_style("머리말")
                        hf.paragraphs = [self.paragraph(b, default) if isinstance(b, ir.Paragraph) else self.table(b, 1, False)
                                         for b in store[typ]]
                        node.headers.append(hf)
            if sec.title_page:
                node.hide_first = True
                self.first_page(sec, ps, node.paragraphs[0])
            node.headers.sort(key=lambda x: x.kind != "header")
        kinds = {"page": 1, "section": 2, "continuous": 3}
        settings = [{"lineNumbers": {"show": True, "restartType": kinds[n["restart"]], "countBy": n["count_by"],
                                     "distance": n["distance"], "startNumber": n["start"]}} if (n := s.line_numbers) else {}
                    for s in doc.sections]
        data = hd.to_bytes()
        return LN.carry(data, settings) if any(settings) else data


def _visible(blocks: list) -> bool:
    """Whether header content shows anything."""
    return any(isinstance(b, ir.Table) or any(
        isinstance(i, (ir.Image, ir.PageField, ir.Ruby)) or isinstance(i, ir.Text) and i.text.strip()
        for i in ir.walk_inlines(b.inlines)) for b in blocks)


def build(doc: ir.Doc) -> bytes:
    """HWPX bytes for the model."""
    return _Builder(doc).build()
