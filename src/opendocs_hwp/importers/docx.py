"""Open a DOCX file (Office Open XML, ECMA-376 / ISO 29500, WordprocessingML) as a new HWPX document.

Interface: ``import_(data) -> bytes`` takes the bytes of a ``.docx`` and returns HWPX bytes (open it as a new, unsaved
document; the user then saves it as .hwpx or .hwp). ``import_ex(data) -> (bytes, warnings)`` also lists what was left
out. ``read(data) -> office.ir.Doc`` is the model before it is written. A damaged or hostile file raises
``office.safe.OfficeError`` (a ``ValueError``): the ZIP limits of the HWPX reader apply, a DOCTYPE is refused,
nothing is fetched from anywhere.

Read: page setup per section, paragraphs and styles (with ``basedOn`` and document defaults resolved), runs (fonts,
size, bold, italic, underline, strike, colour, highlight/shading, super/subscript, spacing), numbering and bullets,
tables (grid, merged cells, borders and fills from the table, its style and the cell, vertical alignment, heading rows),
pictures (inline and anchored; PNG/JPEG/GIF/BMP), headers/footers (default, even, first page), PAGE/NUMPAGES fields,
hyperlinks, bookmarks, comments (as 메모, with replies: ``importers.comments``), footnotes/endnotes, text boxes (as one-cell tables), equations (as their text), breaks. Unknown parts and
elements are skipped.
"""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET

from ..hwpx.picture import image_info
from ..office import ir
from ..office.ir import emu_to_hu, twips_to_hu
from ..office.safe import OfficeError, local, parse_xml, read_zip
from ..office.to_hwpx import build
from . import comments as cm

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
# the strict variants of the namespaces use other URIs; the transitional ones are what Word and LibreOffice write
MAX_DEPTH = 30
MAX_CELLS = 250_000
_HIGHLIGHT = {"yellow": "#FFFF00", "green": "#00FF00", "cyan": "#00FFFF", "magenta": "#FF00FF", "blue": "#0000FF", "red": "#FF0000",
              "darkBlue": "#000080", "darkCyan": "#008080", "darkGreen": "#008000", "darkMagenta": "#800080", "darkRed": "#800000",
              "darkYellow": "#808000", "darkGray": "#808080", "lightGray": "#C0C0C0", "black": "#000000", "white": "#FFFFFF"}
_NUMFMT = {"decimal": "decimal", "upperRoman": "upperRoman", "lowerRoman": "lowerRoman", "upperLetter": "upperLetter",
           "lowerLetter": "lowerLetter", "ganada": "ganada", "chosung": "chosung", "decimalEnclosedCircle": "circled",
           "decimalEnclosedCircleChinese": "circled", "bullet": "bullet", "none": "none", "koreanCounting": "ganada",
           "koreanDigital": "decimal", "ideographDigital": "decimal"}
_BORDER = {"single": "single", "thick": "single", "dashed": "dashed", "dashSmallGap": "dashed", "dotted": "dotted", "dotDash": "dashed",
           "dotDotDash": "dashed", "double": "double", "triple": "double", "thinThickSmallGap": "double", "nil": "none", "none": "none"}
_JC = {"left": "left", "start": "left", "right": "right", "end": "right", "center": "center", "both": "justify",
       "distribute": "distribute", "thaiDistribute": "distribute", "mediumKashida": "justify", "highKashida": "justify"}


def q(name: str, ns: str = W) -> str:
    return "{%s}%s" % (ns, name)


def val(el: ET.Element | None, name: str = "val", ns: str = W) -> str | None:
    return el.get(q(name, ns)) if el is not None else None


def onoff(el: ET.Element | None) -> bool | None:
    """A toggle property: absent -> None, ``w:val`` 0/false/off -> False."""
    if el is None:
        return None
    v = el.get(q("val"))
    return not (v is not None and v.lower() in ("0", "false", "off", "none"))


def num(v, default: int | None = None) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default


def hexcolor(v: str | None) -> str | None:
    if v and re.fullmatch(r"[0-9A-Fa-f]{6}", v):
        return "#" + v.upper()
    return None


def rpr_to_fmt(rpr: ET.Element | None) -> ir.CharFmt:
    f = ir.CharFmt()
    if rpr is None:
        return f
    fonts = rpr.find(q("rFonts"))
    if fonts is not None:
        f.latin = fonts.get(q("ascii")) or fonts.get(q("hAnsi")) or None
        f.ea = fonts.get(q("eastAsia")) or None
    f.bold = onoff(rpr.find(q("b")))
    f.italic = onoff(rpr.find(q("i")))
    st = rpr.find(q("strike"))
    ds = rpr.find(q("dstrike"))
    if st is not None or ds is not None:
        f.strike = bool(onoff(st) or onoff(ds))
    c = rpr.find(q("color"))
    if c is not None:
        f.color = hexcolor(c.get(q("val"))) or ("#000000" if c.get(q("val")) == "auto" else None)
    sz = num(val(rpr.find(q("sz"))))
    if sz:
        f.size = round(sz / 2, 1)
    u = rpr.find(q("u"))
    if u is not None:
        uv = u.get(q("val"), "single")
        f.underline = "none" if uv == "none" else "double" if uv == "double" else "dash" if "dash" in uv.lower() else "dot" if "dot" in uv.lower() else "single"
    hl = rpr.find(q("highlight"))
    shd = rpr.find(q("shd"))
    if hl is not None and hl.get(q("val")) != "none":
        f.shade = _HIGHLIGHT.get(hl.get(q("val")))
    elif shd is not None:
        fill = shd.get(q("fill"))
        f.shade = hexcolor(fill) or ("none" if fill == "auto" else None)
    va = val(rpr.find(q("vertAlign")))
    if va:
        f.vert = {"superscript": "super", "subscript": "sub"}.get(va, "base")
    sp = num(val(rpr.find(q("spacing"))))
    if sp is not None:
        f.spacing = round(sp / 20, 2)
    return f


def ppr_to_fmt(ppr: ET.Element | None) -> tuple[ir.ParaFmt, dict]:
    """(format, extras): extras has ``style``, ``numId``, ``ilvl``, ``outline``, ``sect``."""
    f = ir.ParaFmt()
    x: dict = {}
    if ppr is None:
        return f, x
    x["style"] = val(ppr.find(q("pStyle")))
    f.keep_next = onoff(ppr.find(q("keepNext")))
    f.keep_lines = onoff(ppr.find(q("keepLines")))
    f.widow = onoff(ppr.find(q("widowControl")))
    if onoff(ppr.find(q("suppressLineNumbers"))):
        f.suppress_ln = True
    if onoff(ppr.find(q("pageBreakBefore"))):
        f.break_before = "page"
    np_ = ppr.find(q("numPr"))
    if np_ is not None:
        x["numId"] = num(val(np_.find(q("numId"))))
        x["ilvl"] = num(val(np_.find(q("ilvl"))), 0)
    sp = ppr.find(q("spacing"))
    if sp is not None:
        if sp.get(q("before")) is not None:
            f.before = twips_to_hu(num(sp.get(q("before")), 0))
        if sp.get(q("after")) is not None:
            f.after = twips_to_hu(num(sp.get(q("after")), 0))
        line = num(sp.get(q("line")))
        if line:
            rule = sp.get(q("lineRule"), "auto")
            if rule == "auto":
                f.line_kind, f.line = "percent", max(50, min(500, round(line / 240 * 100)))
            else:
                f.line_kind, f.line = ("fixed" if rule == "exact" else "atleast"), twips_to_hu(line)
    ind = ppr.find(q("ind"))
    if ind is not None:
        left = ind.get(q("left"), ind.get(q("start")))
        right = ind.get(q("right"), ind.get(q("end")))
        if left is not None:
            f.left = twips_to_hu(num(left, 0))
        if right is not None:
            f.right = twips_to_hu(num(right, 0))
        if ind.get(q("hanging")) is not None:
            f.first = -twips_to_hu(num(ind.get(q("hanging")), 0))
        elif ind.get(q("firstLine")) is not None:
            f.first = twips_to_hu(num(ind.get(q("firstLine")), 0))
    jc = val(ppr.find(q("jc")))
    if jc:
        f.align = _JC.get(jc, "left")
    ol = num(val(ppr.find(q("outlineLvl"))))
    if ol is not None and 0 <= ol <= 8:
        x["outline"] = ol + 1
    x["sect"] = ppr.find(q("sectPr"))
    return f, x


class _Styles:
    """styles.xml: document defaults and the style chain."""

    def __init__(self, root: ET.Element | None) -> None:
        self.raw: dict[str, ET.Element] = {}
        self.default_para = ir.ParaFmt(align="left", before=0, after=0, first=0, left=0, right=0, line_kind="percent", line=100)
        self.default_char = ir.CharFmt()
        self.default_id: str | None = None
        self.table_default: str | None = None
        self.cache: dict[str, tuple] = {}
        if root is None:
            return
        dd = root.find(q("docDefaults"))
        if dd is not None:
            pd = dd.find(q("pPrDefault"))
            if pd is not None:
                self.default_para = self.default_para.over(ppr_to_fmt(pd.find(q("pPr")))[0])
            rd = dd.find(q("rPrDefault"))
            if rd is not None:
                self.default_char = rpr_to_fmt(rd.find(q("rPr")))
        for st in root.findall(q("style")):
            sid = st.get(q("styleId"))
            if sid:
                self.raw[sid] = st
                if st.get(q("default")) == "1":
                    if st.get(q("type")) == "paragraph":
                        self.default_id = sid
                    elif st.get(q("type")) == "table":
                        self.table_default = sid

    def resolve(self, sid: str | None, depth: int = 0) -> tuple[ir.ParaFmt, ir.CharFmt, dict]:
        """Effective (paragraph format, char format, extras) of a style, ``basedOn`` chain included."""
        if not sid or sid not in self.raw or depth > 20:
            return ir.ParaFmt(), ir.CharFmt(), {}
        if sid in self.cache and depth == 0:
            return self.cache[sid]
        st = self.raw[sid]
        base_id = val(st.find(q("basedOn")))
        pf, cf, ex = self.resolve(base_id, depth + 1) if base_id else (ir.ParaFmt(), ir.CharFmt(), {})
        own_p, own_x = ppr_to_fmt(st.find(q("pPr")))
        own_c = rpr_to_fmt(st.find(q("rPr")))
        pf, cf = pf.over(own_p), cf.over(own_c)
        ex = dict(ex)
        for k in ("numId", "ilvl", "outline"):
            if own_x.get(k) is not None:
                ex[k] = own_x[k]
        if depth == 0:
            self.cache[sid] = (pf, cf, ex)
        return pf, cf, ex

    def table_borders(self, sid: str | None, depth: int = 0) -> dict:
        if not sid or sid not in self.raw or depth > 20:
            return {}
        st = self.raw[sid]
        out = self.table_borders(val(st.find(q("basedOn"))), depth + 1)
        tp = st.find(q("tblPr"))
        if tp is not None:
            out.update(read_borders(tp.find(q("tblBorders"))))
        return out


def read_borders(el: ET.Element | None) -> dict:
    out: dict[str, ir.Border] = {}
    if el is None:
        return out
    for child in el:
        name = local(child.tag)
        v = child.get(q("val"), "single")
        kind = _BORDER.get(v, "single")
        sz = num(child.get(q("sz")), 4) or 4
        out[{"start": "left", "end": "right"}.get(name, name)] = ir.Border(kind, round(sz / 8, 2) if kind != "none" else 0.0,
                                                                              hexcolor(child.get(q("color"))) or "#000000")
    return out


class _Num:
    """numbering.xml."""

    def __init__(self, root: ET.Element | None, doc: ir.Doc) -> None:
        self.doc = doc
        self.abstract: dict[str, ET.Element] = {}
        self.nums: dict[str, str] = {}
        self.levels: dict[str, dict[int, tuple]] = {}
        if root is None:
            return
        for a in root.findall(q("abstractNum")):
            if a.get(q("abstractNumId")) is not None:
                self.abstract[a.get(q("abstractNumId"))] = a
        for n in root.findall(q("num")):
            aid = val(n.find(q("abstractNumId")))
            if n.get(q("numId")) and aid in self.abstract:
                self.nums[n.get(q("numId"))] = aid

    def list_for(self, num_id: int | None, ilvl: int) -> tuple[str | None, int, tuple | None]:
        """(list id, level, (left, hanging) of the level) for a paragraph's numPr."""
        if num_id is None or str(num_id) not in self.nums:
            return None, 0, None
        key = f"n{num_id}"
        a = self.abstract[self.nums[str(num_id)]]
        if key not in self.doc.lists:
            levels: dict[int, ir.ListLevel] = {}
            for lvl in a.findall(q("lvl")):
                i = num(lvl.get(q("ilvl")), 0)
                fmt = _NUMFMT.get(val(lvl.find(q("numFmt"))) or "decimal", "decimal")
                text = val(lvl.find(q("lvlText"))) or ""
                if fmt == "bullet":
                    text = text[:1] if text and not (0xE000 <= ord(text[0]) <= 0xF8FF) else "•"
                ind = lvl.find(q("pPr") + "/" + q("ind")) if lvl.find(q("pPr")) is not None else None
                left = hang = None
                if ind is not None:
                    left = twips_to_hu(num(ind.get(q("left"), ind.get(q("start"))), 0))
                    hang = twips_to_hu(num(ind.get(q("hanging")), 0)) if ind.get(q("hanging")) else (
                        -twips_to_hu(num(ind.get(q("firstLine")), 0)) if ind.get(q("firstLine")) else 0)
                levels[i] = ir.ListLevel(fmt, text, num(val(lvl.find(q("start"))), 1) or 1, left, hang)
            maxl = max(levels) if levels else 0
            lst = [levels.get(i, levels.get(i - 1, ir.ListLevel())) for i in range(min(maxl + 1, 9))] or [ir.ListLevel()]
            self.doc.lists[key] = ir.ListDef(key, lst)
        ld = self.doc.lists[key]
        L = ld.levels[min(ilvl, len(ld.levels) - 1)]
        return key, max(0, min(ilvl, 8)), (L.left, L.hanging) if L.left is not None else None


class _Cx:
    def __init__(self) -> None:
        self.base: list = []
        self.links: list = []
        self.suppress = 0

    def add(self, item) -> None:
        if self.suppress:
            return
        (self.links[-1][1] if self.links else self.base).append(item)

    def open(self, target) -> None:
        self.links.append((target, []))

    def close(self) -> None:
        if self.links:
            target, kids = self.links.pop()
            if target:
                self.add(ir.Link(target, kids))
            else:
                for k in kids:
                    self.add(k)

    def close_all(self) -> None:
        while self.links:
            self.close()


class _Docx:
    def __init__(self, files: dict[str, bytes], doc: ir.Doc) -> None:
        self.files = files
        self.doc = doc
        self.skipped: dict[str, int] = {}
        self.images_seen = 0
        self.cells = 0
        self.xml_cache: dict[str, ET.Element] = {}
        self.footnotes: dict[str, dict[str, ET.Element]] = {}
        self.note_cache: dict[tuple, list] = {}
        self.note_parts: dict[str, str] = {}
        self.in_note = False
        self.bookmarks: set[str] = set()
        self.comments: dict[str, cm.Comment] = {}
        self.marks: list = []  # comment marks between blocks, for the next paragraph

    # -- package ---------------------------------------------------------------------------------------------

    def xml(self, name: str) -> ET.Element | None:
        if name not in self.files:
            return None
        if name not in self.xml_cache:
            self.xml_cache[name] = parse_xml(self.files[name], name)
        return self.xml_cache[name]

    def rels(self, part: str) -> dict[str, tuple[str, str, bool]]:
        base, fn = posixpath.split(part)
        root = self.xml(posixpath.join(base, "_rels", fn + ".rels"))
        out: dict[str, tuple[str, str, bool]] = {}
        if root is None:
            return out
        for r in root:
            if local(r.tag) != "Relationship" or not r.get("Id"):
                continue
            external = r.get("TargetMode") == "External"
            target = r.get("Target", "")
            if not external:
                target = posixpath.normpath(target[1:] if target.startswith("/") else posixpath.join(base, target))
            out[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], target, external)
        return out

    def skip(self, what: str) -> None:
        self.skipped[what] = self.skipped.get(what, 0) + 1

    # -- reading ---------------------------------------------------------------------------------------------

    def read(self) -> None:
        root_rels = self.xml("_rels/.rels")
        main = "word/document.xml"
        if root_rels is not None:
            for r in root_rels:
                if r.get("Type", "").endswith("/officeDocument") and r.get("Target"):
                    t = r.get("Target")
                    main = posixpath.normpath(t[1:] if t.startswith("/") else t)
        body_root = self.xml(main)
        if body_root is None or local(body_root.tag) != "document":
            raise OfficeError("not a DOCX file: no word/document.xml")
        body = body_root.find(q("body"))
        if body is None:
            raise OfficeError("not a DOCX file: the document has no body")
        self.main = main
        self.rel = self.rels(main)
        doc = self.doc
        self.styles = _Styles(self.xml(self._part("styles")))
        self.numbering = _Num(self.xml(self._part("numbering")), doc)
        settings = self.xml(self._part("settings"))
        self.even_odd = settings is not None and settings.find(q("evenAndOddHeaders")) is not None
        self.load_notes("footnotes", "footnote")
        self.load_notes("endnotes", "endnote")
        self.read_meta()
        self.make_styles()
        self.load_comments()
        # body: blocks, cut into sections at the paragraphs that carry a sectPr
        sections: list[tuple[list, ET.Element | None]] = []
        cur: list = []
        for kind, item, sect in self.body_items(list(body), 0):
            if kind == "block":
                cur.append(item)
                if sect is not None:
                    sections.append((cur, sect))
                    cur = []
        final = body.find(q("sectPr"))
        if cur or not sections:
            sections.append((cur, final))
        elif final is not None and len(sections) == 1 and not sections[0][1]:
            sections[0] = (sections[0][0], final)
        if self.marks:  # comment marks after the last paragraph (before the headers are read, which would take them)
            last = next((b for blocks, _ in reversed(sections) for b in reversed(blocks) if isinstance(b, ir.Paragraph)), None)
            if last is not None:
                last.inlines += self.marks
            self.marks = []
        prev: ir.Section | None = None
        for blocks, sect in sections:
            sec = self.section(sect, prev)
            sec.blocks = blocks
            doc.sections.append(sec)
            prev = sec
        cm.place(doc, self.comments)
        for what, n in self.skipped.items():
            doc.warn(f"{what} {n}개는 가져오지 않았습니다")

    def _part(self, kind: str) -> str:
        for t, target, ext in self.rel.values():
            if t == kind and not ext:
                return target
        return f"word/{kind}.xml"

    def read_meta(self) -> None:
        core = self.xml("docProps/core.xml")
        if core is None:
            return
        names = {"title": "title", "creator": "creator", "subject": "subject", "description": "description", "keywords": "keywords"}
        for el in core:
            n = local(el.tag)
            if n in names and el.text:
                self.doc.meta[names[n]] = el.text

    def make_styles(self) -> None:
        doc, st = self.doc, self.styles
        base_p = st.default_para
        for sid, el in st.raw.items():
            if el.get(q("type")) != "paragraph":
                continue
            pf, cf, ex = st.resolve(sid)
            name = val(el.find(q("name"))) or sid
            style = ir.Style(sid, name, "para", base_p.over(pf), st.default_char.over(cf))
            low = name.lower()
            if low == "normal":
                style.builtin = "Normal"
            m = re.fullmatch(r"heading (\d)", low)
            if m:
                style.builtin = f"Heading {m.group(1)}"
                style.outline = int(m.group(1))
            elif ex.get("outline"):
                style.outline = ex["outline"]
            nxt = val(el.find(q("next")))
            style.next = nxt if nxt in st.raw else sid
            doc.styles[sid] = style
        if st.default_id is None or st.default_id not in doc.styles:
            doc.styles["Normal"] = ir.Style("Normal", "Normal", "para", base_p, st.default_char, builtin="Normal")
            st.default_id = "Normal"
        doc.default_style = st.default_id
        doc.default_char = st.default_char.over(doc.styles[st.default_id].char)

    # -- sections --------------------------------------------------------------------------------------------

    def section(self, sect: ET.Element | None, prev: ir.Section | None) -> ir.Section:
        sec = ir.Section()
        pg = sec.page
        if sect is not None:
            sz = sect.find(q("pgSz"))
            if sz is not None:
                w, h = num(sz.get(q("w"))), num(sz.get(q("h")))
                if w and h:
                    pg.width, pg.height = twips_to_hu(w), twips_to_hu(h)
                if sz.get(q("orient")) == "landscape" and pg.width < pg.height:
                    pg.width, pg.height = pg.height, pg.width
                pg.landscape = pg.width > pg.height
            mar = sect.find(q("pgMar"))
            if mar is not None:
                g = lambda k, d: twips_to_hu(num(mar.get(q(k)), d))  # noqa: E731
                pg.left, pg.right, pg.gutter = g("left", 1440), g("right", 1440), g("gutter", 0)
                top, header, bottom, footer = g("top", 1440), g("header", 720), g("bottom", 1440), g("footer", 720)
                # 한글: the header area sits below the top margin; Word: w:top is the body start, w:header the header start
                pg.top, pg.header = (header, max(top - header, 0)) if top >= header else (top, 0)
                pg.bottom, pg.footer = (footer, max(bottom - footer, 0)) if bottom >= footer else (bottom, 0)
            cols = sect.find(q("cols"))
            if cols is not None and (num(cols.get(q("num")), 1) or 1) > 1:
                sec.columns = min(num(cols.get(q("num")), 1), 16)
                sec.column_gap = twips_to_hu(num(cols.get(q("space")), 720))
            ln = sect.find(q("lnNumType"))
            if ln is not None and num(ln.get(q("countBy"))):  # without countBy Word shows no numbers
                sec.line_numbers = {
                    "restart": {"newSection": "section", "continuous": "continuous"}.get(ln.get(q("restart")), "page"),
                    "count_by": max(1, min(num(ln.get(q("countBy"))), 100)),
                    # no distance is Word's automatic one (0.25 in)
                    "distance": min(max(0, twips_to_hu(num(ln.get(q("distance")), 360))), 56692),
                    "start": max(1, min(num(ln.get(q("start")), 1), 65535))}
            pn = sect.find(q("pgNumType"))
            if pn is not None and num(pn.get(q("start"))):
                sec.page_start = num(pn.get(q("start")))
            for tag, store in (("headerReference", sec.headers), ("footerReference", sec.footers)):
                for ref in sect.findall(q(tag)):
                    typ = ref.get(q("type"), "default")
                    rid = ref.get(q("id", R))
                    rel = self.rel.get(rid)
                    if not rel:
                        continue
                    part = self.xml(rel[1])
                    if part is None:
                        continue
                    blocks = self.part_blocks(rel[1], list(part), 0)
                    store[typ if typ in ("default", "first") else "even"] = blocks
            sec.even_odd = self.even_odd
            sec.title_page = bool(onoff(sect.find(q("titlePg"))))
        if prev is not None:  # each kind a section does not name is the previous section's (ECMA-376 17.10.5)
            for store, old in ((sec.headers, prev.headers), (sec.footers, prev.footers)):
                for typ, blocks in old.items():
                    store.setdefault(typ, blocks)
        return sec

    # -- blocks ----------------------------------------------------------------------------------------------

    def part_blocks(self, part: str, elements: list[ET.Element], depth: int) -> list:
        """The blocks of a header, footer or note: its pictures and links are named in its own relationships."""
        main, self.rel = self.rel, self.rels(part)
        try:
            return [b for k, b, _s in self.body_items(elements, depth) if k == "block"]
        finally:
            self.rel = main

    def body_items(self, elements: list[ET.Element], depth: int):
        """Yield ("block", Paragraph|Table, sectPr or None) for the block-level children."""
        if depth > MAX_DEPTH:
            self.skip("너무 깊게 중첩된 내용")
            return
        last: ir.Paragraph | None = None
        for el in elements:
            name = local(el.tag)
            if name == "p":
                for item in self.paragraph(el, depth):
                    if isinstance(item[1], ir.Paragraph):
                        last = item[1]
                    yield item
            elif name == "tbl":
                t = self.table(el, depth)
                if t is not None:
                    last = None
                    yield ("block", t, None)
            elif name in ("commentRangeStart", "commentRangeEnd"):
                mark = self.mark(el, name)
                if name == "commentRangeEnd" and last is not None:
                    last.inlines.append(mark)
                else:
                    self.marks.append(mark)
            elif name in ("sdt", "sdtContent", "customXml", "ins", "smartTag"):
                content = el.find(q("sdtContent")) if name == "sdt" else el
                if content is not None:
                    yield from self.body_items(list(content), depth + 1)
            elif name == "AlternateContent":
                choice = el.find(q("Choice", MC))
                if choice is not None:
                    yield from self.body_items(list(choice), depth + 1)

    def paragraph(self, p: ET.Element, depth: int):
        ppr = p.find(q("pPr"))
        fmt, x = ppr_to_fmt(ppr)
        sid = x.get("style") or self.styles.default_id
        style = self.doc.styles.get(sid or "")
        st_p, st_c, st_x = self.styles.resolve(sid)
        num_id, ilvl = x.get("numId"), x.get("ilvl")
        if num_id is None and st_x.get("numId") is not None:
            num_id, ilvl = st_x["numId"], st_x.get("ilvl", 0)
        if num_id == 0:
            num_id = None
        list_id, level, lvl_ind = self.numbering.list_for(num_id, ilvl or 0)
        if list_id and lvl_ind:  # the level's indent applies unless the paragraph or its style says otherwise
            left, hang = lvl_ind
            if fmt.left is None and style is not None and (st_p.left is None):
                fmt.left = left
            if fmt.first is None and (style is None or st_p.first is None):
                fmt.first = -hang if hang else 0
            if fmt.left is None:
                fmt.left = left
        outline = x.get("outline") or (style.outline if style else None)
        cx = _Cx()
        cx.base, self.marks = self.marks, []
        pending: list = []  # blocks that come after the paragraph (text boxes)
        fields: list[dict] = []
        self.inline_children(list(p), cx, fields, pending, depth, st_c)
        cx.close_all()
        style_id = sid if style is not None else self.doc.default_style
        # a page or column break inside the paragraph starts a new paragraph on the next page/column
        pieces: list[tuple[list, str | None]] = [([], None)]
        for it in cx.base:
            if isinstance(it, ir.Br) and it.kind in ("page", "column"):
                pieces.append(([], it.kind))
            else:
                pieces[-1][0].append(it)
        if len(pieces) > 1 and all(cm.is_mark(it) for it in pieces[0][0]):
            marks = pieces.pop(0)[0]  # nothing before the break: the break belongs to the next piece
            pieces[0] = (marks + pieces[0][0], pieces[0][1])
        paras: list[ir.Paragraph] = []
        for i, (inl, brk) in enumerate(pieces):
            pf = fmt if i == 0 else ir.ParaFmt(**{k: v for k, v in vars(fmt).items() if k not in ("break_before",)})
            if i == 0 and len(pieces) < len(cx.base) + 1 and brk is None and pieces[0][1] is None:
                pass
            if brk:
                pf = ir.ParaFmt(**{**vars(pf), "break_before": brk})
            paras.append(ir.Paragraph(style_id, pf, inl, list_id if i == 0 else None, level, (outline or None) if i == 0 else None))
        for i, para in enumerate(paras):
            yield ("block", para, x.get("sect") if i == len(paras) - 1 else None)
        for b in pending:
            yield ("block", b, None)

    def inline_children(self, children: list, cx: _Cx, fields: list, pending: list, depth: int, st_c: ir.CharFmt, rfmt: ir.CharFmt | None = None) -> None:
        for ch in children:
            n = local(ch.tag)
            if n == "r":
                self.run(ch, cx, fields, pending, depth, st_c)
            elif n == "hyperlink":
                target = None
                rid = ch.get(q("id", R))
                if ch.get(q("anchor")):
                    target = "#" + ch.get(q("anchor"))
                elif rid and rid in self.rel:
                    target = self.rel[rid][1] if self.rel[rid][2] else None
                if target and re.match(r"(?i)^(javascript|data|file|vbscript):", target):
                    target = None
                cx.open(target)
                self.inline_children(list(ch), cx, fields, pending, depth, st_c)
                cx.close()
            elif n == "fldSimple":
                instr = (ch.get(q("instr")) or "").strip()
                kind = _field_kind(instr)
                if kind:
                    cx.add(ir.PageField(kind[0], kind[1], self.run_fmt(ch, st_c)))
                else:
                    target = _hyperlink_target(instr)
                    cx.open(target)
                    self.inline_children(list(ch), cx, fields, pending, depth, st_c)
                    cx.close()
            elif n == "bookmarkStart":
                name = ch.get(q("name"))
                if name and not name.startswith("_") and name not in self.bookmarks:
                    self.bookmarks.add(name)
                    cx.add(ir.Bookmark(name))
            elif n in ("ins", "smartTag", "customXml", "sdtContent", "moveTo"):
                self.inline_children(list(ch), cx, fields, pending, depth, st_c)
            elif n == "sdt":
                c = ch.find(q("sdtContent"))
                if c is not None:
                    self.inline_children(list(c), cx, fields, pending, depth, st_c)
            elif n in ("oMath", "oMathPara"):
                text = "".join(t.text or "" for t in ch.iter(q("t", M)))
                if text:
                    cx.add(ir.Text(text, ir.CharFmt()))
            elif n == "AlternateContent":
                choice = ch.find(q("Choice", MC))
                if choice is not None:
                    self.inline_children(list(choice), cx, fields, pending, depth, st_c)
            elif n in ("commentRangeStart", "commentRangeEnd"):
                cx.add(self.mark(ch, n))
            elif n in ("del", "moveFrom", "pPr", "proofErr", "bookmarkEnd", "permStart", "permEnd"):
                pass

    def run_fmt(self, r: ET.Element, st_c: ir.CharFmt) -> ir.CharFmt:
        rpr = r.find(q("rPr"))
        fmt = rpr_to_fmt(rpr)
        cs = val(rpr.find(q("rStyle"))) if rpr is not None else None
        if cs and cs in self.styles.raw:
            _p, cf, _x = self.styles.resolve(cs)
            fmt = cf.over(fmt)
        return fmt.diff(st_c) if not fmt.empty() else fmt

    def run(self, r: ET.Element, cx: _Cx, fields: list, pending: list, depth: int, st_c: ir.CharFmt) -> None:
        fmt = self.run_fmt(r, st_c)
        for ch in r:
            n = local(ch.tag)
            if n == "t":
                if ch.text:
                    cx.add(ir.Text(ch.text, fmt))
            elif n == "tab":
                cx.add(ir.Tab(fmt))
            elif n in ("br", "cr"):
                typ = ch.get(q("type"), "textWrapping")
                cx.add(ir.Br("page" if typ == "page" else "column" if typ == "column" else "line", fmt))
            elif n == "ruby":
                def said(name: str) -> str:
                    part = ch.find(q(name))
                    return "".join(t.text or "" for t in part.iter(q("t"))) if part is not None else ""

                base_run = ch.find(q("rubyBase") + "/" + q("r"))
                for item in ir.ruby_or_text(said("rubyBase"), said("rt"), self.run_fmt(base_run, st_c) if base_run is not None else fmt):
                    cx.add(item)
            elif n == "noBreakHyphen":
                cx.add(ir.Text("‑", fmt))
            elif n == "softHyphen":
                cx.add(ir.Text("­", fmt))
            elif n == "sym":
                c = ch.get(q("char"))
                try:
                    cx.add(ir.Text(chr(int(c, 16) & 0xFFFF) if c else "", fmt))
                except ValueError:
                    pass
            elif n in ("footnoteReference", "endnoteReference"):
                kind = "footnote" if n == "footnoteReference" else "endnote"
                blocks = self.note_blocks(kind, ch.get(q("id")))
                if blocks is not None:
                    cx.add(ir.Note(kind, blocks))
            elif n == "commentReference":
                cx.add(cm.Ref(ch.get(q("id")) or ""))
            elif n in ("footnoteRef", "endnoteRef"):
                cx.add(ir.NoteRef())
            elif n in ("drawing", "pict", "object"):
                self.drawing(ch, cx, pending, depth)
            elif n == "AlternateContent":
                choice = ch.find(q("Choice", MC))
                if choice is not None:
                    for sub in choice:
                        if local(sub.tag) in ("drawing", "pict"):
                            self.drawing(sub, cx, pending, depth)
            elif n == "fldChar":
                t = ch.get(q("fldCharType"))
                if t == "begin":
                    fields.append({"instr": "", "sep": False, "link": False, "page": False})
                elif t == "separate" and fields:
                    f = fields[-1]
                    f["sep"] = True
                    instr = f["instr"].strip()
                    kind = _field_kind(instr)
                    if kind:
                        f["page"] = kind
                        cx.add(ir.PageField(kind[0], kind[1], fmt))
                        cx.suppress += 1
                    else:
                        target = _hyperlink_target(instr)
                        cx.open(target)
                        f["link"] = True
                elif t == "end" and fields:
                    f = fields.pop()
                    if f["page"]:
                        cx.suppress -= 1
                    elif f["link"]:
                        cx.close()
            elif n == "instrText":
                if fields and not fields[-1]["sep"]:
                    fields[-1]["instr"] += ch.text or ""

    # -- notes -----------------------------------------------------------------------------------------------

    def load_notes(self, part: str, kind: str) -> None:
        root = self.xml(self._part(part))
        self.footnotes[kind] = {}
        self.note_parts[kind] = self._part(part)
        if root is None:
            return
        for n in root:
            if local(n.tag) == kind and n.get(q("id")) is not None and n.get(q("type")) in (None, "normal"):
                self.footnotes[kind][n.get(q("id"))] = n

    def note_blocks(self, kind: str, nid: str | None) -> list | None:
        el = self.footnotes.get(kind, {}).get(nid or "")
        if el is None or self.in_note:
            return None
        key = (kind, nid)
        if key not in self.note_cache:
            self.in_note = True
            try:
                self.note_cache[key] = self.part_blocks(self.note_parts[kind], list(el), 1)
            finally:
                self.in_note = False
        return self.note_cache[key]

    # -- comments --------------------------------------------------------------------------------------------

    @staticmethod
    def mark(el: ET.Element, name: str):
        key = el.get(q("id")) or ""
        return ir.CommentStart(key) if name == "commentRangeStart" else ir.CommentEnd(key)

    def load_comments(self) -> None:
        try:
            root = self.xml(self._part("comments"))
        except OfficeError:
            self.doc.warn("메모 파일(comments.xml)이 손상되어 메모를 가져오지 못했습니다")
            return
        if root is None:
            return
        by_para: dict[str, str] = {}  # w14:paraId of a comment's paragraphs -> its id
        for el in root:
            key = el.get(q("id"))
            if local(el.tag) != "comment" or key is None or key in self.comments:
                continue
            if len(self.comments) >= cm.MAX_COMMENTS:
                self.doc.warn(f"메모는 {cm.MAX_COMMENTS}개까지만 가져왔습니다")
                break
            lines = []
            for p in el.iter(q("p")):
                by_para[p.get(q("paraId", W14)) or ""] = key
                lines += _plain_lines(p)
            if any(True for tag in ("drawing", "pict", "object") for _ in el.iter(q(tag))):
                self.doc.warn("메모 안의 그림·개체는 가져오지 않았습니다")
            self.comments[key] = cm.Comment(cm.clean_author(el.get(q("author"))), cm.clean_date(el.get(q("date"))), lines)
        by_para.pop("", None)
        try:
            ext = self.xml(self._part("commentsExtended"))
        except OfficeError:
            ext = None
            self.doc.warn("commentsExtended.xml이 손상되어 메모의 답글 관계를 알 수 없습니다")
        for el in ext if ext is not None else ():
            key = by_para.get(el.get(q("paraId", W15)) or "")
            if key is None:
                continue
            c = self.comments[key]
            c.parent = by_para.get(el.get(q("paraIdParent", W15)) or "")
            c.done = el.get(q("done", W15)) in ("1", "true", "on")

    # -- drawings --------------------------------------------------------------------------------------------

    def drawing(self, el: ET.Element, cx: _Cx, pending: list, depth: int) -> None:
        # text boxes first (their text is content), then pictures
        for tb in el.iter(q("txbxContent")):
            blocks = [b for k, b, _s in self.body_items(list(tb), depth + 1) if k == "block"]
            if blocks:
                w = 0
                for e in el.iter(q("extent", WP)):
                    w = emu_to_hu(num(e.get("cx"), 0) or 0)
                    break
                w = w or 20000
                border = ir.Border("single", 0.5, "#000000")
                cell = ir.Cell(blocks, 0, 0, 1, 1, w, "top", {s: border for s in ("left", "right", "top", "bottom")})
                pending.append(ir.Table([w], [ir.Row([cell])]))
                self.doc.warn("글상자는 한 칸짜리 표로 바꾸었습니다")
        found = False
        for blip in el.iter(q("blip", A)):
            rid = blip.get(q("embed", R))
            rel = self.rel.get(rid or "")
            found = True
            data = self.files.get(rel[1]) if rel and not rel[2] else None
            if data is None:
                self.skip("그림(파일 없음)")
                continue
            try:
                info = image_info(data)
            except ValueError:
                self.skip("그림(PNG/JPEG/GIF/BMP가 아닌 형식)")
                continue
            self.images_seen += 1
            if self.images_seen > 5000:
                self.skip("그림(너무 많음)")
                continue
            holder = None
            for tag in ("inline", "anchor"):
                for h in el.iter(q(tag, WP)):
                    holder = h
                    break
                if holder is not None:
                    break
            w = h = 0
            if holder is not None:
                ext = holder.find(q("extent", WP))
                if ext is not None:
                    w, h = emu_to_hu(num(ext.get("cx"), 0) or 0), emu_to_hu(num(ext.get("cy"), 0) or 0)
            if w <= 0 or h <= 0:
                w, h = info.width_px * 75, info.height_px * 75
            img = ir.Image(data, info.format, w, h, True)
            dp = holder.find(q("docPr", WP)) if holder is not None else None
            if dp is not None:
                img.alt = dp.get("descr") or ""
            if holder is not None and local(holder.tag) == "anchor":
                img.inline = False
                img.anchor = self.anchor(holder)
            cx.add(img)
        if not found and not list(el.iter(q("txbxContent"))):
            self.skip("도형/개체")

    @staticmethod
    def anchor(a: ET.Element) -> dict:
        def pos(tag: str) -> tuple[str, str | None, int]:
            p = a.find(q(tag, WP))
            if p is None:
                return "column", None, 0
            rel = p.get("relativeFrom", "column")
            al = p.find(q("align", WP))
            off = p.find(q("posOffset", WP))
            return rel, (al.text.strip() if al is not None and al.text else None), emu_to_hu(num(off.text if off is not None else 0, 0) or 0)

        hr, ha, ho = pos("positionH")
        vr, va, vo = pos("positionV")
        wrap = "none"
        for ch in a:
            n = local(ch.tag)
            if n in ("wrapSquare", "wrapTight", "wrapThrough"):
                wrap = "square"
            elif n == "wrapTopAndBottom":
                wrap = "topbottom"
        if wrap == "none":
            wrap = "behind" if a.get("behindDoc") == "1" else "front"
        return {"h_rel": "page" if hr in ("page", "margin", "leftMargin", "rightMargin", "insideMargin", "outsideMargin") and hr == "page" else "column",
                "h_align": ha if ha in ("left", "center", "right") else None, "h_off": ho,
                "v_rel": "page" if vr == "page" else "paragraph", "v_align": va if va in ("top", "center", "bottom") else None,
                "v_off": vo, "wrap": wrap}

    # -- tables ----------------------------------------------------------------------------------------------

    def table(self, tbl: ET.Element, depth: int) -> ir.Table | None:
        if depth > MAX_DEPTH:
            self.skip("너무 깊게 중첩된 표")
            return None
        tpr = tbl.find(q("tblPr"))
        grid = [twips_to_hu(num(g.get(q("w")), 0) or 0) for g in (tbl.find(q("tblGrid")) if tbl.find(q("tblGrid")) is not None else [])]
        style_id = val(tpr.find(q("tblStyle"))) if tpr is not None else None
        sid = style_id or self.styles.table_default
        tb = dict(self.styles.table_borders(sid))
        if tpr is not None:
            tb.update(read_borders(tpr.find(q("tblBorders"))))
        rows_el = [r for r in tbl if local(r.tag) == "tr"]
        nrows = len(rows_el)
        table = ir.Table()
        jc = val(tpr.find(q("jc"))) if tpr is not None else None
        table.align = {"center": "center", "right": "right", "end": "right"}.get(jc or "")
        cells: list[list[ir.Cell]] = []
        open_v: dict[int, ir.Cell] = {}  # column -> the cell a vMerge continues
        ncols = len(grid)
        for ri, tr in enumerate(rows_el):
            row = ir.Row()
            trpr = tr.find(q("trPr"))
            if trpr is not None:
                h = trpr.find(q("trHeight"))
                if h is not None and num(h.get(q("val"))):
                    row.height = twips_to_hu(num(h.get(q("val"))))
                row.header = trpr.find(q("tblHeader")) is not None
            col = num(val(trpr.find(q("gridBefore"))), 0) if trpr is not None else 0
            for tc in tr:
                n = local(tc.tag)
                content = tc
                if n == "sdt":
                    content = tc.find(q("sdtContent"))
                    if content is None:
                        continue
                    for sub in content:
                        if local(sub.tag) == "tc":
                            tc = sub
                            break
                    else:
                        continue
                elif n != "tc":
                    continue
                self.cells += 1
                if self.cells > MAX_CELLS:
                    raise OfficeError("the document has too many table cells")
                tcpr = tc.find(q("tcPr"))
                span = num(val(tcpr.find(q("gridSpan"))), 1) if tcpr is not None else 1
                span = max(1, min(span or 1, 200))
                vm = tcpr.find(q("vMerge")) if tcpr is not None else None
                if vm is not None and vm.get(q("val"), "continue") == "continue":
                    top = open_v.get(col)
                    if top is not None:
                        top.rowspan += 1
                    col += span
                    continue
                cell = ir.Cell(col=col, row=ri, colspan=span)
                if vm is not None:
                    open_v[col] = cell
                else:
                    open_v.pop(col, None)
                w = num(val(tcpr.find(q("tcW"))), 0) if tcpr is not None else 0
                cell.width = twips_to_hu(w or 0)
                va = val(tcpr.find(q("vAlign"))) if tcpr is not None else None
                cell.valign = {"center": "center", "bottom": "bottom"}.get(va or "", "top")
                tcb = read_borders(tcpr.find(q("tcBorders"))) if tcpr is not None else {}
                cell.borders = {}
                for side in ("left", "right", "top", "bottom"):
                    if side in tcb:
                        cell.borders[side] = tcb[side]
                    else:
                        inside = {"left": "insideV", "right": "insideV", "top": "insideH", "bottom": "insideH"}[side]
                        edge = (side == "left" and col == 0) or (side == "top" and ri == 0) or \
                               (side == "right" and col + span >= max(ncols, 1)) or (side == "bottom" and ri == nrows - 1)
                        b = tb.get(side) if edge else tb.get(inside)
                        if b is not None:
                            cell.borders[side] = b
                shd = tcpr.find(q("shd")) if tcpr is not None else None
                if shd is not None:
                    cell.fill = hexcolor(shd.get(q("fill")))
                mar = tcpr.find(q("tcMar")) if tcpr is not None else None
                if mar is not None:
                    g = lambda k: twips_to_hu(num(val(mar.find(q(k)), "w"), 108) or 0)  # noqa: E731
                    cell.margins = (g("left") if mar.find(q("left")) is not None else 510, g("right") if mar.find(q("right")) is not None else 510,
                                    g("top") if mar.find(q("top")) is not None else 141, g("bottom") if mar.find(q("bottom")) is not None else 141)
                cell.blocks = [b for k, b, _s in self.body_items(list(tc), depth + 1) if k == "block"] or [ir.Paragraph(self.doc.default_style)]
                row.cells.append(cell)
                col += span
            table.rows.append(row)
            ncols = max(ncols, col)
        if not table.rows:
            return None
        # columns: the grid, or what the first row's cells say
        if not grid or len(grid) < ncols:
            widths = list(grid)
            first = table.rows[0].cells
            for c in first:
                while len(widths) < c.col + c.colspan:
                    widths.append((c.width // c.colspan) if c.width else 2000)
            while len(widths) < ncols:
                widths.append(2000)
            grid = widths
        table.cols = [g if g > 0 else 2000 for g in grid]
        for row in table.rows:
            for c in row.cells:
                if not c.width:
                    c.width = sum(table.cols[c.col:c.col + c.colspan])
        lead = 0
        while lead < len(table.rows) and table.rows[lead].header:
            lead += 1
        for r in table.rows[lead:]:
            r.header = False
        return table


def _plain_lines(p: ET.Element) -> list[str]:
    """The text of one paragraph of a comment, cut at its line breaks."""
    out: list[str] = [""]
    stack = list(p)[::-1]
    while stack:
        el = stack.pop()
        n = local(el.tag)
        if n == "t":
            out[-1] += el.text or ""
        elif n == "tab" and not len(el):
            out[-1] += " "
        elif n in ("br", "cr"):
            out.append("")
        elif n == "noBreakHyphen":
            out[-1] += "‑"
        elif n not in ("del", "moveFrom", "pPr", "rPr", "Fallback", "txbxContent", "p"):
            stack.extend(list(el)[::-1])
    return out


def _field_kind(instr: str) -> tuple[str, str] | None:
    m = re.match(r"(?i)^(PAGE|NUMPAGES)\b(.*)$", instr.strip())
    if not m:
        return None
    sw = m.group(2)
    fmt = "decimal"
    if re.search(r"\\\*\s*ROMAN", sw):
        fmt = "upperRoman"
    elif re.search(r"\\\*\s*roman", sw):
        fmt = "lowerRoman"
    elif re.search(r"\\\*\s*ALPHABETIC", sw):
        fmt = "upperLetter"
    elif re.search(r"\\\*\s*alphabetic", sw):
        fmt = "lowerLetter"
    return ("page" if m.group(1).upper() == "PAGE" else "pages", fmt)


def _hyperlink_target(instr: str) -> str | None:
    m = re.match(r'(?i)^\s*HYPERLINK\s+(?:\\l\s+"([^"]*)"|"([^"]*)")', instr)
    if not m:
        return None
    if m.group(1) is not None:
        return "#" + m.group(1)
    t = m.group(2)
    return None if re.match(r"(?i)^(javascript|data|file|vbscript):", t) else t


def read(data: bytes) -> ir.Doc:
    """The model of a DOCX file."""
    files = read_zip(data)
    if "[Content_Types].xml" not in files:
        raise OfficeError("not a DOCX file: no [Content_Types].xml")
    doc = ir.Doc()
    _Docx(files, doc).read()
    return doc


def import_ex(data: bytes) -> tuple[bytes, list[str]]:
    doc = read(data)
    try:
        return build(doc), doc.warnings
    except OfficeError:
        raise
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise OfficeError(f"cannot convert the document: {exc}") from None


def import_(data: bytes) -> bytes:
    """HWPX bytes for the DOCX file ``data``."""
    return import_ex(data)[0]
