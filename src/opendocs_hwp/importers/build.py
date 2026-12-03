"""The neutral tree (``opendocs_hwp.docir``) written as an HWPX document through the library's writer.

What the writer has is used directly: styles (``개요 N`` for headings), character options, paragraph options, bullets and
numbering, tables with merges and background colours, pictures, footnotes. What it has no call for is done on the
result through the editor model (the same path the editor uses to save): hyperlinks. They are written while building as
marker characters from the Unicode private use area around the link text, and :func:`add_links` then turns the markers
into ``fieldBegin``/``fieldEnd`` items and applies the model; input text never contains the markers (they are removed).
"""

from __future__ import annotations

import re
from dataclasses import replace

from ..docir import (Br, Doc, Equation, Image, Link, NoteRef, Para, Ruby, Style, Table, Text, block_text, inline_text,
                     merge_runs)
from ..hwpx.document import HwpxDocument
from ..hwpx.picture import HWPUNIT_PER_PIXEL_96DPI, image_info
from ..hwpx.section import split_inline
from . import MAX_IMAGES_TOTAL, ImportFailed

LINK_OPEN, LINK_END, LINK_CLOSE = "", "", ""
_MARK = re.compile("[-]")
_BAD = re.compile("[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff￾￿]")
_SPLIT = re.compile("(\\d+|)")
ALIGN = {"LEFT": "left", "CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify", "DISTRIBUTE": "distribute"}
BULLETS = ["●", "○", "■", "□", "◆", "◇", "▶", "▷", "-", "·"]
MONO_FACE = "Courier New"


def clean_text(text: str) -> str:
    """Characters no HWPX text can hold, and the link markers, removed."""
    return _MARK.sub("", _BAD.sub("", text))


def link_ok(target: str) -> bool:
    """The editor's own rule for a hyperlink target (a link it would refuse is left as plain text)."""
    from ..app.common import EditError
    from ..app.marks import check_target

    try:
        check_target(target)
    except EditError:
        return False
    return True


def flatten_table(t: Table) -> list[Para]:
    """A table where only paragraphs fit (inside a table cell): one paragraph per row, cells joined by `` | ``."""
    out = []
    for row in t.grid():
        cells = [" ".join(block_text(c.blocks, " ").split()) if c else "" for c in row]
        if any(cells):
            out.append(Para([Text(" | ".join(cells))]))
    return out


class Builder:
    def __init__(self, title: str = "") -> None:
        self.d = HwpxDocument()
        if title:
            self.d.metadata.title = clean_text(title)[:200]
        self.links: list[str] = []
        self.images_total = 0
        self.last_list: Para | None = None  # the previous block when it was a list item
        self.notes: list = []

    # -- paragraphs ---------------------------------------------------------------------------------------------

    def style_options(self, st: Style) -> dict:
        o: dict = {}
        if st.bold:
            o["bold"] = True
        if st.italic:
            o["italic"] = True
        if st.underline:
            o["underline"] = True
        if st.strike:
            o["strikeout"] = True
        if st.sup:
            o["superscript"] = True
        if st.sub:
            o["subscript"] = True
        if st.size and 1 <= st.size <= 200:
            o["size"] = round(st.size * 2) / 2
        if st.color:
            o["color"] = st.color.upper()
        if st.face and len(st.face) <= 80:
            o["font"] = clean_text(st.face).strip() or None
            if o["font"] is None:
                del o["font"]
        return o

    def add_text(self, p, text: str, st: Style, mono: bool = False) -> None:
        text = clean_text(text)
        if not text:
            return
        opts = self.style_options(st)
        if mono and "font" not in opts:
            opts["font"] = MONO_FACE
        node = p._run_for(opts)
        if st.shade and re.fullmatch(r"#[0-9A-Fa-f]{6}", st.shade):
            node.char_pr_id = self.d.header.add_char_pr(replace(self.d.header.char_prs[node.char_pr_id], shade_color=st.shade.upper()))
        node.content.extend(split_inline(text))

    def add_inlines(self, p, inlines: list, *, mono: bool = False, max_width: int | None = None, in_link: bool = False) -> None:
        for it in merge_runs(inlines):
            if isinstance(it, Text):
                self.add_text(p, it.text, it.style, mono)
            elif isinstance(it, Br):
                self.add_text(p, "\n", Style(), mono)
            elif isinstance(it, Link):
                if in_link or not link_ok(it.target) or not inline_text(it.children).strip():
                    self.add_inlines(p, it.children, mono=mono, max_width=max_width, in_link=in_link)
                    continue
                self.links.append(it.target)
                self.add_text_raw(p, f"{LINK_OPEN}{len(self.links) - 1}{LINK_END}")
                self.add_inlines(p, it.children, mono=mono, max_width=max_width, in_link=True)
                self.add_text_raw(p, LINK_CLOSE)
            elif isinstance(it, Image):
                self.add_image(p, it, max_width)
            elif isinstance(it, Equation):
                self.add_text(p, it.script, Style(italic=True), mono)
            elif isinstance(it, Ruby):
                self.add_text(p, it.base, Style(), mono)
            elif isinstance(it, NoteRef):
                note = self.notes[it.number - 1] if 0 < it.number <= len(self.notes) else None
                if note is not None:
                    self.add_note(p, note)

    def add_text_raw(self, p, text: str) -> None:
        node = p._run_for({})
        node.content.append(text)

    def add_note(self, p, note) -> None:
        paras = [b for b in note.blocks]
        lines = [(block_text([b], " ").strip() if not isinstance(b, Para) else b.text().strip()) for b in paras]
        lines = [x for x in lines if x] or [""]
        n = p.add_footnote(clean_text(lines[0].replace("\n", " ")))
        for extra in lines[1:]:
            n.add_paragraph(clean_text(extra.replace("\n", " ")))

    def add_image(self, p, img: Image, max_width: int | None) -> None:
        self.images_total += len(img.data)
        if self.images_total > MAX_IMAGES_TOTAL:
            raise ImportFailed("the pictures in the file are too big together")
        try:
            info = image_info(img.data)
            w = img.width or info.width_px * HWPUNIT_PER_PIXEL_96DPI
            h = img.height or info.height_px * HWPUNIT_PER_PIXEL_96DPI
            if img.width and not img.height:
                h = round(info.height_px * img.width / max(info.width_px, 1))
            elif img.height and not img.width:
                w = round(info.width_px * img.height / max(info.height_px, 1))
            limit = max_width or self.d.page.text_width
            if w > limit:
                h, w = round(h * limit / w), limit
            w, h = max(int(w), 75), max(int(h), 75)
            p.add_picture(img.data, width=w, height=h)
        except (ValueError, KeyError, OverflowError):
            if img.alt:
                self.add_text(p, img.alt, Style())

    def para(self, container, p: Para, *, max_width: int | None = None) -> None:
        opts: dict = {}
        if p.align in ALIGN:
            opts["align"] = ALIGN[p.align]
        if p.left > 0:
            opts["margin_left"] = min(int(p.left), 20_000_000)
        if p.right > 0:
            opts["margin_right"] = min(int(p.right), 20_000_000)
        if p.indent:
            opts["indent"] = max(-20_000_000, min(int(p.indent), 20_000_000))
        if p.before > 0:
            opts["space_before"] = int(p.before)
        if p.after > 0:
            opts["space_after"] = int(p.after)
        if p.line_percent:
            opts["line_spacing"] = int(p.line_percent)
        if p.quote and "margin_left" not in opts:
            opts["margin_left"] = 2000 * min(p.quote, 10)
        style = f"개요 {min(p.heading, 10)}" if p.heading else None
        info = p.list
        if info is not None:
            level = min(info.level, 9)
            if info.ordered:
                opts.update(list_type="number", list_level=level,
                            restart_numbering=level == 0 and info.start == 1)
            else:
                opts.update(list_type="bullet", list_level=level, bullet_char=BULLETS[level % len(BULLETS)] if not info.label else info.label[:1])
        if p.page_break:
            opts["page_break"] = True
        para = container.add_paragraph("", style=style, **opts)
        if p.heading:  # the outline style, without the automatic outline number (a heading of a Markdown or HTML file has its own text)
            node = para._node
            pr = self.d.header.para_prs[node.para_pr_id]
            if pr.heading_type != "NONE":
                node.para_pr_id = self.d.header.add_para_pr(replace(pr, heading_type="NONE", heading_id_ref=0, heading_level=0))
        self.add_inlines(para, p.inlines, mono=p.kind == "code", max_width=max_width)

    # -- blocks -------------------------------------------------------------------------------------------------

    def blocks(self, container, blocks: list, *, max_width: int | None = None) -> None:
        for b in blocks:
            if isinstance(b, Para):
                self.para(container, b, max_width=max_width)
            elif isinstance(b, Table):
                if container is self.d:
                    self.table(b)
                else:
                    for fp in flatten_table(b):
                        self.para(container, fp, max_width=max_width)

    def table(self, t: Table) -> None:
        rows, cols = t.rows, t.cols
        widths = [0] * cols
        total = self.d.page.text_width
        known = {c.col: c.width for c in t.cells if c.colspan == 1 and c.width}
        if len(known) == cols and sum(known.values()) > 0:
            s = sum(known.values())
            widths = [max(int(known[k] * total / s), 1000) for k in range(cols)]
            col_widths = widths
        else:
            col_widths = None
        tb = self.d.add_table(rows, cols, border=t.border, header_rows=min(t.header_rows, rows), col_widths=col_widths)
        for c in t.cells:
            if c.rowspan > 1 or c.colspan > 1:
                tb.merge(c.row, c.col, c.row + c.rowspan - 1, c.col + c.colspan - 1)
        for c in t.cells:
            cell = tb.cell(c.row, c.col)
            cell._node.paragraphs.clear()
            if c.fill and re.fullmatch(r"#[0-9A-Fa-f]{6}", c.fill):
                cell.background = c.fill
            if c.valign:
                cell.vertical_align = c.valign.lower()
            width = cell._node.width
            self.blocks(cell, c.blocks, max_width=max(width - 1200, 2000))
            if not cell._node.paragraphs:
                cell.add_paragraph("")

    def build(self, doc: Doc) -> bytes:
        self.notes = doc.notes
        self.blocks(self.d, doc.blocks)
        data = self.d.to_bytes()
        return add_links(data, self.links) if self.links else data


def build_hwpx(doc: Doc) -> bytes:
    return Builder(doc.title).build(doc)


def add_links(data: bytes, targets: list[str]) -> bytes:
    """Turn the link markers of ``Builder`` into hyperlink fields (through the editor's model)."""
    from ..app.hwpx_model import HwpxAdapter
    from ..hwpx.editor import HwpxFile

    adapter = HwpxAdapter(HwpxFile.open(data))
    model = adapter.export()
    counter = [0]

    def fix(paragraphs: list) -> None:
        for p in paragraphs:
            items = []
            for it in p["items"]:
                if "t" in it and (LINK_OPEN in it["t"] or LINK_CLOSE in it["t"]):
                    for part in _SPLIT.split(it["t"]):
                        if not part:
                            continue
                        if part.startswith(LINK_OPEN):
                            k = int(part[1:-1])
                            counter[0] += 1
                            items.append({"tmp": f"lk{k}b{counter[0]}", "cs": it["cs"], "kind": "fieldBegin",
                                          "fieldType": "HYPERLINK", "target": targets[k], "name": ""})
                            open_ids.append(items[-1]["tmp"])
                        elif part == LINK_CLOSE:
                            if open_ids:
                                items.append({"tmp": f"{open_ids[-1]}e", "cs": it["cs"], "kind": "fieldEnd", "begin": open_ids.pop()})
                        else:
                            items.append({"t": part, "cs": it["cs"]})
                    continue
                items.append(it)
                for lst in it.get("lists") or []:
                    fix(lst["paragraphs"])
            p["items"] = items
            open_ids.clear()

    open_ids: list[str] = []
    for sec in model["sections"]:
        fix(sec["paragraphs"])
    adapter.apply(model)
    return adapter.to_bytes()
