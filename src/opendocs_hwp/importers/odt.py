"""Open an ODT file (OpenDocument text, OASIS ODF 1.2 / ISO 26300) as a new HWPX document.

Interface: ``import_(data) -> bytes`` takes the bytes of an ``.odt`` and returns HWPX bytes (open it as a new, unsaved
document; the user then saves it as .hwpx or .hwp). ``import_ex(data) -> (bytes, warnings)`` also lists what was left
out. ``read(data) -> office.ir.Doc`` is the model before it is written. A damaged or hostile file raises
``office.safe.OfficeError`` (a ``ValueError``): the ZIP limits of the HWPX reader apply, a DOCTYPE is refused,
nothing is fetched from anywhere.

Read: master pages and page layouts (size, margins, header/footer, columns; a paragraph that switches the master page
starts a new section), paragraphs and headings with their styles (parent chain resolved), text properties, lists
(``text:list-style`` and the outline numbering), tables (spans, repeated columns/rows, borders, backgrounds, vertical
alignment, heading rows), frames with pictures (as-char and anchored), text boxes (as one-cell tables), footnotes and
endnotes, hyperlinks, bookmarks, comments (as 메모, with replies: ``importers.comments``), first page headers/footers,
page-number fields, tabs, line breaks, spaces. Unknown elements are skipped (their
text is kept where it is a field or a container).
"""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET

from ..hwpx.picture import image_info
from ..office import ir
from ..office.ir import cm_to_hu
from ..office.safe import OfficeError, local, parse_xml, read_zip
from ..office.to_hwpx import build
from . import comments as cm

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
}
MAX_DEPTH = 30
MAX_REPEAT = 1024
MAX_CELLS = 250_000
_CONTAINERS = {"section", "index-body", "index-title", "table-of-content", "illustration-index", "table-index", "alphabetical-index",
               "bibliography", "user-index", "object-index", "title", "table-rows", "table-columns", "table-column-group",
               "table-row-group", "list-header", "text-box", "span", "p-container"}


def q(prefix: str, name: str) -> str:
    return "{%s}%s" % (NS[prefix], name)


def length_hu(v: str | None) -> int | None:
    """An ODF length (cm, mm, in, pt, pc, px) in HWPUNIT; percentages and unknown units give None."""
    if not v:
        return None
    m = re.fullmatch(r"\s*(-?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*(cm|mm|in|pt|pc|px|em)?\s*", v)
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2) or "cm"
    if unit == "cm":
        return round(n / 2.54 * 7200)
    if unit == "mm":
        return round(n / 25.4 * 7200)
    if unit == "in":
        return round(n * 7200)
    if unit == "pt":
        return round(n * 100)
    if unit == "pc":
        return round(n * 1200)
    if unit == "px":
        return round(n / 96 * 7200)
    return None


def length_pt(v: str | None) -> float | None:
    hu = length_hu(v)
    return None if hu is None else hu / 100


def color(v: str | None) -> str | None:
    return v.upper() if v and re.fullmatch(r"#[0-9A-Fa-f]{6}", v) else None


def border_of(v: str | None) -> ir.Border | None:
    if v is None:
        return None
    if v.strip() in ("none", "hidden", "0"):
        return ir.Border("none", 0.0)
    parts = v.split()
    width, kind, col = 0.5, "single", "#000000"
    for p in parts:
        if p in ("solid", "dashed", "dotted", "double", "groove", "ridge", "inset", "outset"):
            kind = {"dashed": "dashed", "dotted": "dotted", "double": "double"}.get(p, "single")
        elif color(p):
            col = color(p)
        else:
            w = length_pt(p)
            if w is not None:
                width = round(w, 2)
    return ir.Border(kind, width, col)


class _Styles:
    """The style:style elements of content.xml and styles.xml, by (family, name)."""

    def __init__(self) -> None:
        self.by: dict[tuple[str, str], ET.Element] = {}
        self.defaults: dict[str, ET.Element] = {}
        self.fonts: dict[str, str] = {}
        self.lists: dict[str, ET.Element] = {}
        self.page_layouts: dict[str, ET.Element] = {}
        self.masters: dict[str, ET.Element] = {}
        self.master_order: list[str] = []
        self.outline: ET.Element | None = None
        self.auto: set[tuple[str, str]] = set()  # styles of office:automatic-styles

    def add_tree(self, root: ET.Element) -> None:
        for holder in root.iter(q("office", "automatic-styles")):
            for st in holder.findall(q("style", "style")):
                self.auto.add((st.get(q("style", "family"), ""), st.get(q("style", "name"), "")))
        for fd in root.iter(q("style", "font-face")):
            name = fd.get(q("style", "name"))
            fam = fd.get(q("svg", "font-family"))
            if name:
                self.fonts[name] = (fam or name).strip("'\" ")
        for st in root.iter(q("style", "style")):
            if st.get(q("style", "name")) and st.get(q("style", "family")):
                self.by[(st.get(q("style", "family")), st.get(q("style", "name")))] = st
        for st in root.iter(q("style", "default-style")):
            self.defaults[st.get(q("style", "family"), "")] = st
        for ls in root.iter(q("text", "list-style")):
            if ls.get(q("style", "name")):
                self.lists[ls.get(q("style", "name"))] = ls
        for pl in root.iter(q("style", "page-layout")):
            self.page_layouts[pl.get(q("style", "name"), "")] = pl
        for mp in root.iter(q("style", "master-page")):
            n = mp.get(q("style", "name"), "")
            self.masters[n] = mp
            self.master_order.append(n)
        for o in root.iter(q("text", "outline-style")):
            self.outline = o

    def chain(self, family: str, name: str | None) -> list[ET.Element]:
        """The style and its parents, base first."""
        out: list[ET.Element] = []
        seen: set[str] = set()
        while name and (family, name) in self.by and name not in seen:
            seen.add(name)
            st = self.by[(family, name)]
            out.append(st)
            name = st.get(q("style", "parent-style-name"))
        out.reverse()
        d = self.defaults.get(family)
        return ([d] if d is not None else []) + out

    def para_fmt(self, name: str | None) -> ir.ParaFmt:
        f = ir.ParaFmt()
        for st in self.chain("paragraph", name):
            f = f.over(read_ppr(st.find(q("style", "paragraph-properties"))))
        return f

    def char_fmt(self, family: str, name: str | None) -> ir.CharFmt:
        f = ir.CharFmt()
        for st in self.chain(family, name):
            f = f.over(self.read_tpr(st.find(q("style", "text-properties"))))
        return f

    def read_tpr(self, tp: ET.Element | None) -> ir.CharFmt:
        f = ir.CharFmt()
        if tp is None:
            return f
        g = lambda ns, n: tp.get(q(ns, n))  # noqa: E731

        def font(*attrs: str) -> str | None:
            for a in attrs:
                ns, n = a.split(":")
                v = g(ns, n)
                if v:
                    return self.fonts.get(v, v) if "font-name" in a else v.strip("'\" ")
            return None

        f.latin = font("style:font-name", "fo:font-family", "style:font-family")
        f.ea = font("style:font-name-asian", "style:font-family-asian")
        w = g("fo", "font-weight")
        if w:
            f.bold = w == "bold" or (w.isdigit() and int(w) >= 600)
        s = g("fo", "font-style")
        if s:
            f.italic = s in ("italic", "oblique")
        sz = length_pt(g("fo", "font-size"))
        if sz and not (g("fo", "font-size") or "").endswith("%"):
            f.size = round(sz, 1)
        us = g("style", "text-underline-style")
        if us:
            f.underline = "none" if us == "none" else ("double" if g("style", "text-underline-type") == "double" else
                                                       "dash" if "dash" in us else "dot" if "dot" in us else "single")
        ls = g("style", "text-line-through-style")
        if ls:
            f.strike = ls != "none"
        f.color = color(g("fo", "color"))
        bg = g("fo", "background-color")
        if bg:
            f.shade = "none" if bg == "transparent" else color(bg)
        pos = g("style", "text-position")
        if pos:
            first = pos.split()[0]
            if first == "super":
                f.vert = "super"
            elif first == "sub":
                f.vert = "sub"
            else:
                try:
                    f.vert = "super" if float(first.rstrip("%")) > 0 else "sub" if float(first.rstrip("%")) < 0 else "base"
                except ValueError:
                    pass
        sp = length_pt(g("fo", "letter-spacing"))
        if sp is not None:
            f.spacing = round(sp, 2)
        return f


def read_ppr(pp: ET.Element | None) -> ir.ParaFmt:
    f = ir.ParaFmt()
    if pp is None:
        return f
    g = lambda n: pp.get(q("fo", n))  # noqa: E731
    ta = g("text-align")
    if ta:
        f.align = {"start": "left", "left": "left", "end": "right", "right": "right", "center": "center", "justify": "justify"}.get(ta)
        if f.align == "justify" and pp.get(q("style", "text-align-last")) == "justify":
            f.align = "distribute"
    for key, attr in (("left", "margin-left"), ("right", "margin-right"), ("first", "text-indent"), ("before", "margin-top"), ("after", "margin-bottom")):
        v = length_hu(g(attr))
        if v is not None:
            setattr(f, key, v)
    lh = g("line-height")
    if lh:
        if lh.endswith("%"):
            try:
                f.line_kind, f.line = "percent", max(50, min(500, round(float(lh[:-1]))))
            except ValueError:
                pass
        else:
            v = length_hu(lh)
            if v:
                f.line_kind, f.line = "fixed", v
    al = length_hu(pp.get(q("style", "line-height-at-least")))
    if al:
        f.line_kind, f.line = "atleast", al
    kn = g("keep-with-next")
    if kn:
        f.keep_next = kn == "always"
    kt = g("keep-together")
    if kt:
        f.keep_lines = kt == "always"
    w = g("widows")
    if w and w.isdigit():
        f.widow = int(w) > 0
    br = g("break-before")
    if br in ("page", "column"):
        f.break_before = br
    return f


class _Odt:
    def __init__(self, files: dict[str, bytes], doc: ir.Doc) -> None:
        self.files = files
        self.doc = doc
        self.st = _Styles()
        self.skipped: dict[str, int] = {}
        self.cells = 0
        self.images = 0
        self.list_defs: dict[str, str] = {}
        self.comments: dict[str, cm.Comment] = {}

    def skip(self, what: str) -> None:
        self.skipped[what] = self.skipped.get(what, 0) + 1

    # -- reading ---------------------------------------------------------------------------------------------

    def read(self) -> None:
        if "content.xml" not in self.files:
            raise OfficeError("not an ODT file: no content.xml")
        mt = self.files.get("mimetype", b"").strip()
        if mt and mt != b"application/vnd.oasis.opendocument.text" and mt != b"application/vnd.oasis.opendocument.text-template":
            raise OfficeError(f"not an ODT file (mimetype {mt[:60].decode('latin-1')!r})")
        content = parse_xml(self.files["content.xml"], "content.xml")
        if "styles.xml" in self.files:
            self.st.add_tree(parse_xml(self.files["styles.xml"], "styles.xml"))
        self.st.add_tree(content)
        if "meta.xml" in self.files:
            self.read_meta(parse_xml(self.files["meta.xml"], "meta.xml"))
        text = content.find(q("office", "body") + "/" + q("office", "text"))
        if text is None:
            raise OfficeError("not an ODT file: the document has no text body")
        doc = self.doc
        self.make_styles()
        self.outline_list()
        # sections: a paragraph/table whose style names another master page starts a new section
        first_master = None
        sections: list[tuple[str | None, list]] = [(None, [])]
        for block, master in self.blocks(list(text), 0):
            if master is not None:
                if first_master is None and not sections[0][1]:
                    sections[0] = (master, [])
                    first_master = master
                elif master != sections[-1][0]:
                    sections.append((master, []))
                elif isinstance(block, ir.Paragraph):
                    block.fmt.break_before = block.fmt.break_before or "page"
            sections[-1][1].append(block)
        for master, blocks in sections:
            sec = self.section(master or (self.st.master_order[0] if self.st.master_order else None))
            sec.blocks = blocks
            doc.sections.append(sec)
        cm.place(doc, self.comments)
        for what, n in self.skipped.items():
            doc.warn(f"{what} {n}개는 가져오지 않았습니다")

    def read_meta(self, root: ET.Element) -> None:
        names = {("dc", "title"): "title", ("dc", "creator"): "creator", ("meta", "initial-creator"): "creator", ("dc", "subject"): "subject",
                 ("dc", "description"): "description", ("meta", "keyword"): "keywords"}
        kw = []
        for el in root.iter():
            for (ns, n), key in names.items():
                if el.tag == q(ns, n) and el.text:
                    if key == "keywords":
                        kw.append(el.text)
                    elif key == "creator" and "creator" in self.doc.meta:
                        pass
                    else:
                        self.doc.meta[key] = el.text
        if kw:
            self.doc.meta["keywords"] = ", ".join(kw)

    def make_styles(self) -> None:
        doc, st = self.doc, self.st
        default_p = ir.ParaFmt(align="left", before=0, after=0, first=0, left=0, right=0, line_kind="percent", line=100)
        base_c = self.st.char_fmt("paragraph", None)
        for (family, name), el in list(st.by.items()):
            if family != "paragraph" or el.get(q("style", "name")) is None or (family, name) in st.auto:
                continue
            disp = el.get(q("style", "display-name")) or name
            pf = default_p.over(st.para_fmt(name))
            cf = base_c.over(st.char_fmt("paragraph", name))
            style = ir.Style(name, disp, "para", pf, cf)
            if name == "Standard":
                style.builtin = "Normal"
            m = re.fullmatch(r"(?i)heading[_ ]?(?:20_)?(\d+)", name) or re.fullmatch(r"(?i)heading (\d+)", disp)
            lvl = el.get(q("style", "default-outline-level"))
            if m:
                style.builtin = f"Heading {m.group(1)}"
                style.outline = int(m.group(1))
            elif lvl and lvl.isdigit():
                style.outline = int(lvl)
            nxt = el.get(q("style", "next-style-name"))
            style.next = nxt if nxt else name
            doc.styles[name] = style
        # automatic paragraph styles are folded into paragraphs, but a named base style must exist
        if "Standard" not in doc.styles:
            doc.styles["Standard"] = ir.Style("Standard", "Normal", "para", default_p.over(st.para_fmt(None)), base_c, builtin="Normal")
        doc.default_style = "Standard"
        doc.default_char = base_c

    def outline_list(self) -> None:
        o = self.st.outline
        if o is None:
            return
        levels = [self.level_of(lv, True) for lv in sorted(o, key=lambda e: int(e.get(q("text", "level"), "1")))]
        if levels and any(lv.fmt != "none" for lv in levels):
            self.doc.lists["outline"] = ir.ListDef("outline", levels[:9])

    # -- lists -----------------------------------------------------------------------------------------------

    def level_of(self, lv: ET.Element, outline: bool = False) -> ir.ListLevel:
        name = local(lv.tag)
        if name == "list-level-style-bullet":
            ch = lv.get(q("text", "bullet-char")) or "•"
            if 0xE000 <= ord(ch[0]) <= 0xF8FF:
                ch = "•"
            return ir.ListLevel("bullet", ch[0])
        if name == "list-level-style-image":
            return ir.ListLevel("bullet", "•")
        fmt_attr = lv.get(q("style", "num-format"), "1")
        fmt = {"1": "decimal", "a": "lowerLetter", "A": "upperLetter", "i": "lowerRoman", "I": "upperRoman", "": "none"}.get(fmt_attr)
        if fmt is None:
            fmt = "ganada" if "가" in fmt_attr else "chosung" if "ㄱ" in fmt_attr else "circled" if "①" in fmt_attr else "decimal"
        try:
            level = int(lv.get(q("text", "level"), "1"))
            disp = max(1, int(lv.get(q("text", "display-levels"), "1")))
        except ValueError:
            level, disp = 1, 1
        nums = ".".join(f"%{i}" for i in range(max(1, level - disp + 1), level + 1))
        text = (lv.get(q("style", "num-prefix")) or "") + nums + (lv.get(q("style", "num-suffix")) or "")
        try:
            start = int(lv.get(q("text", "start-value"), "1"))
        except ValueError:
            start = 1
        return ir.ListLevel(fmt if fmt_attr != "" or text else "none", text, start)

    def list_id(self, style_name: str | None) -> str | None:
        if not style_name or style_name not in self.st.lists:
            return None
        key = "l_" + style_name
        if key not in self.doc.lists:
            ls = self.st.lists[style_name]
            lvls = [self.level_of(lv) for lv in sorted(ls, key=lambda e: int(e.get(q("text", "level"), "1") or 1))
                    if local(lv.tag).startswith("list-level-style")]
            if not lvls:
                return None
            self.doc.lists[key] = ir.ListDef(key, lvls[:9])
        return key

    # -- page setup ------------------------------------------------------------------------------------------

    def section(self, master: str | None) -> ir.Section:
        sec = ir.Section()
        mp = self.st.masters.get(master or "")
        if mp is None:
            return sec
        pl = self.st.page_layouts.get(mp.get(q("style", "page-layout-name"), ""))
        has_h = any(local(c.tag).startswith("header") for c in mp)
        has_f = any(local(c.tag).startswith("footer") for c in mp)
        pg = sec.page
        if pl is not None:
            lp = pl.find(q("style", "page-layout-properties"))
            if lp is not None:
                g = lambda n, d: length_hu(lp.get(q("fo", n))) if lp.get(q("fo", n)) else d  # noqa: E731
                pg.width, pg.height = g("page-width", pg.width), g("page-height", pg.height)
                pg.landscape = pg.width > pg.height
                pg.left, pg.right = g("margin-left", pg.left), g("margin-right", pg.right)
                if lp.get(q("fo", "margin")):
                    m = length_hu(lp.get(q("fo", "margin"))) or 0
                    pg.left = pg.right = m
                    pg.top = pg.bottom = m
                pg.top, pg.bottom = g("margin-top", pg.top), g("margin-bottom", pg.bottom)
                cols = lp.find(q("style", "columns"))
                if cols is not None and (cols.get(q("fo", "column-count")) or "1").isdigit() and int(cols.get(q("fo", "column-count"))) > 1:
                    sec.columns = min(int(cols.get(q("fo", "column-count"))), 16)
                    sec.column_gap = length_hu(cols.get(q("fo", "column-gap"))) or 0
            for tag, flag, key in (("header-style", has_h, "header"), ("footer-style", has_f, "footer")):
                hs = pl.find(q("style", tag))
                hp = hs.find(q("style", "header-footer-properties")) if hs is not None else None
                size = 0
                if hp is not None and flag:
                    size = (length_hu(hp.get(q("fo", "min-height"))) or length_hu(hp.get(q("svg", "height"))) or 0)
                    size += length_hu(hp.get(q("fo", "margin-bottom" if key == "header" else "margin-top"))) or 0
                setattr(pg, key, size)
        sec.even_odd = False
        first: dict[str, ET.Element] = {}  # ODF 1.3 (and LibreOffice's loext) header-first / footer-first
        for c in mp:
            n = local(c.tag)
            if n in ("header", "footer", "header-left", "footer-left"):
                blocks = [b for b, _m in self.blocks(list(c), 1)]
                store = sec.headers if n.startswith("header") else sec.footers
                if n.endswith("-left"):
                    store["even"] = blocks
                    sec.even_odd = True
                else:
                    store["default"] = blocks
            elif n in ("header-first", "footer-first") and c.get(q("style", "display")) != "false":
                first[n[:6]] = c
        if first:  # one of the two differs: the other is shown on the first page as on the others
            sec.title_page = True
            for kind, store in (("header", sec.headers), ("footer", sec.footers)):
                if kind in first:
                    store["first"] = [b for b, _m in self.blocks(list(first[kind]), 1)]
                elif "default" in store:
                    store["first"] = store["default"]
        return sec

    # -- blocks ----------------------------------------------------------------------------------------------

    def blocks(self, elements: list[ET.Element], depth: int, list_id: str | None = None, level: int = -1):
        """Yield (block, master page name or None)."""
        if depth > MAX_DEPTH:
            self.skip("너무 깊게 중첩된 내용")
            return
        held: list = []  # pictures anchored to the page: they stand between the paragraphs and join the next one
        for el in elements:
            name = local(el.tag)
            if name in ("p", "h"):
                for block, master in self.paragraph(el, depth, list_id, level):
                    if held and isinstance(block, ir.Paragraph):
                        block.inlines[:0], held = held, []
                    yield block, master
            elif name == "list":
                lid = el.get(q("text", "style-name")) or list_id
                lvl = level + 1
                for item in el:
                    if local(item.tag) in ("list-item", "list-header"):
                        yield from self.blocks(list(item), depth + 1, lid, lvl)
            elif name == "table":
                t = self.table(el, depth)
                if t is not None:
                    yield t, self.table_master(el)
            elif name in _CONTAINERS:
                yield from self.blocks(list(el), depth + 1, list_id, level)
            elif name in ("tracked-changes", "sequence-decls", "variable-decls", "user-field-decls", "forms", "soft-page-break",
                          "alphabetical-index-auto-mark-file", "dde-connection-decls"):
                pass
            elif name in ("frame", "g", "a"):  # anchored to the page: outside every paragraph
                frames = [el] if name == "frame" else [f for f in el if local(f.tag) == "frame"]
                if len(frames) < len(el) and name == "g":
                    self.skip("도형/개체")
                for frame in frames:
                    pending: list = []
                    before = len(held)
                    self.frame(frame, held, pending, depth, ir.CharFmt(), anchored="page")
                    if pending or len(held) > before:
                        self.doc.warn("쪽에 고정한 그림·글상자는 가까운 문단에 놓았습니다(위치가 다를 수 있습니다)")
                    for block in pending:
                        yield block, None
            elif name in ("rect", "custom-shape", "ellipse", "line", "connector", "polygon", "polyline", "path", "control"):
                self.skip("도형/개체")

        if held:  # nothing follows: a paragraph of their own
            yield ir.Paragraph(self.doc.default_style, ir.ParaFmt(), held), None

    def table_master(self, el: ET.Element) -> str | None:
        st = self.st.by.get(("table", el.get(q("table", "style-name"), "")))
        return st.get(q("style", "master-page-name")) if st is not None else None

    def paragraph(self, p: ET.Element, depth: int, list_id: str | None, level: int):
        sname = p.get(q("text", "style-name"))
        auto = self.st.by.get(("paragraph", sname or ""))
        # an automatic style is a delta on a named parent: find the nearest named ancestor
        named = sname
        guard = 0
        while named and ("paragraph", named) in self.st.auto and guard < 20:
            st = self.st.by.get(("paragraph", named))
            named = st.get(q("style", "parent-style-name")) if st is not None else None
            guard += 1
        style_id = named if named in self.doc.styles else self.doc.default_style
        style = self.doc.styles[style_id]
        direct = self.st.para_fmt(sname).diff(style.para)
        base_c = self.doc.default_char.over(style.char)
        own_c = self.st.char_fmt("paragraph", sname)
        master = auto.get(q("style", "master-page-name")) if auto is not None else None
        if master == "":
            master = None
        inl: list = []
        pending: list = []
        self.inline(list(p), p.text, inl, pending, depth, base_c)
        outline = None
        lid, lvl = None, 0
        if local(p.tag) == "h":
            try:
                outline = max(1, min(int(p.get(q("text", "outline-level"), "1")), 9))
            except ValueError:
                outline = 1
            if "outline" in self.doc.lists:
                lid, lvl = "outline", outline - 1
        if list_id:
            key = self.list_id(list_id)
            if key:
                lid, lvl = key, max(0, min(level, 8))
        elif lid is None and auto is not None:
            ls = auto.get(q("style", "list-style-name"))
            for st in self.st.chain("paragraph", sname):
                ls = st.get(q("style", "list-style-name")) or ls
            key = self.list_id(ls)
            if key:
                lid, lvl = key, 0
        # the paragraph's own character properties (paragraph style) beyond its named parent: apply to runs lacking them
        extra = own_c.diff(self.doc.default_char.over(style.char)) if ("paragraph", sname or "") in self.st.auto else ir.CharFmt()
        if not extra.empty():
            for it in ir_inlines(inl):
                if isinstance(it, (ir.Text, ir.Tab, ir.Br, ir.PageField, ir.Ruby)):
                    it.fmt = extra.over(it.fmt)
        brk = None
        if direct.break_before:
            brk = direct.break_before
        para = ir.Paragraph(style_id, direct, inl, lid, lvl, outline)
        if brk:
            para.fmt.break_before = brk
        yield para, master
        for b in pending:
            yield b, None

    # -- inline ----------------------------------------------------------------------------------------------

    def inline(self, children: list, lead: str | None, out: list, pending: list, depth: int, base_c: ir.CharFmt,
               fmt: ir.CharFmt | None = None) -> None:
        fmt = fmt or ir.CharFmt()
        if lead:
            out.append(ir.Text(lead, fmt))
        for ch in children:
            n = local(ch.tag)
            if n == "span":
                sn = ch.get(q("text", "style-name"))
                f = self.st.char_fmt("text", sn) if sn else ir.CharFmt()
                inner = fmt.over(f)
                self.inline(list(ch), ch.text, out, pending, depth, base_c, inner)
            elif n == "s":
                try:
                    c = min(int(ch.get(q("text", "c"), "1")), 1000)
                except ValueError:
                    c = 1
                out.append(ir.Text(" " * c, fmt))
            elif n == "tab":
                out.append(ir.Tab(fmt))
            elif n == "line-break":
                out.append(ir.Br("line", fmt))
            elif n == "a":
                href = ch.get(q("xlink", "href")) or ""
                if re.match(r"(?i)^(javascript|data|file|vbscript):", href):
                    href = ""
                kids: list = []
                self.inline(list(ch), ch.text, kids, pending, depth, base_c, fmt)
                if href:
                    out.append(ir.Link(href, kids))
                else:
                    out.extend(kids)
            elif n in ("bookmark", "bookmark-start"):
                if ch.get(q("text", "name")):
                    out.append(ir.Bookmark(ch.get(q("text", "name"))))
            elif n == "note":
                self.note(ch, out, depth)
            elif n == "page-number":
                nf = ch.get(q("style", "num-format"), "1")
                out.append(ir.PageField("page", {"I": "upperRoman", "i": "lowerRoman", "A": "upperLetter", "a": "lowerLetter"}.get(nf, "decimal"), fmt))
            elif n == "page-count":
                out.append(ir.PageField("pages", "decimal", fmt))
            elif n == "frame":
                self.frame(ch, out, pending, depth, fmt)
            elif n == "annotation":
                self.annotation(ch, out)
            elif n == "annotation-end":
                out.append(ir.CommentEnd(ch.get(q("office", "name")) or ""))
            elif n == "ruby":
                said = ["".join(part.itertext()) if part is not None else ""
                        for part in (ch.find(q("text", "ruby-base")), ch.find(q("text", "ruby-text")))]
                out.extend(ir.ruby_or_text(said[0], said[1], fmt))
            elif n in ("tracked-changes", "change", "change-start", "change-end", "soft-page-break",
                       "bookmark-end", "reference-mark", "reference-mark-start", "reference-mark-end", "index-mark", "toc-mark"):
                pass
            elif n in ("line-break", "tab"):
                pass
            else:
                # fields and other inline containers: keep their text
                self.inline(list(ch), ch.text, out, pending, depth, base_c, fmt)
            if ch.tail and n not in ():
                out.append(ir.Text(ch.tail, fmt))
        return

    def annotation(self, el: ET.Element, out: list) -> None:
        """A comment: it starts its range (an ``annotation-end`` of the same name closes it) and points at itself."""
        if len(self.comments) >= cm.MAX_COMMENTS:
            self.doc.warn(f"메모는 {cm.MAX_COMMENTS}개까지만 가져왔습니다")
            return
        key = el.get(q("office", "name")) or f"#{len(self.comments)}"
        if key in self.comments:
            return
        ext = {local(k): v for k, v in el.attrib.items()}  # parent-name, resolved: LibreOffice's extension attributes
        author, date = el.find(q("dc", "creator")), el.find(q("dc", "date"))
        lines: list[str] = []
        for p in el.iter():
            if p.tag in (q("text", "p"), q("text", "h")):
                lines += _plain_lines(p)
        if any(True for _ in el.iter(q("draw", "frame"))):
            self.doc.warn("메모 안의 그림·개체는 가져오지 않았습니다")
        self.comments[key] = cm.Comment(cm.clean_author(author.text if author is not None else ""),
                                        cm.clean_date(date.text if date is not None else ""), lines,
                                        ext.get("parent-name"), ext.get("resolved") == "true")
        out += [ir.CommentStart(key), cm.Ref(key)]

    def note(self, el: ET.Element, out: list, depth: int) -> None:
        cls = el.get(q("text", "note-class"), "footnote")
        body = el.find(q("text", "note-body"))
        blocks = [b for b, _m in self.blocks(list(body), depth + 1)] if body is not None and depth < MAX_DEPTH else []
        out.append(ir.Note("endnote" if cls == "endnote" else "footnote", blocks))

    def frame(self, fr: ET.Element, out: list, pending: list, depth: int, fmt: ir.CharFmt, anchored: str = "as-char") -> None:
        w = length_hu(fr.get(q("svg", "width"))) or 0
        h = length_hu(fr.get(q("svg", "height"))) or 0
        tb = fr.find(q("draw", "text-box"))
        if tb is not None:
            blocks = [b for b, _m in self.blocks(list(tb), depth + 1)]
            if blocks:
                w = w or 20000
                border = ir.Border("single", 0.5, "#000000")
                cell = ir.Cell(blocks, 0, 0, 1, 1, w, "top", {s: border for s in ("left", "right", "top", "bottom")})
                pending.append(ir.Table([w], [ir.Row([cell])]))
                self.doc.warn("글상자는 한 칸짜리 표로 바꾸었습니다")
            return
        img = fr.find(q("draw", "image"))
        if img is None:
            self.skip("도형/개체")
            return
        href = img.get(q("xlink", "href")) or ""
        path = posixpath.normpath(href[2:] if href.startswith("./") else href)
        data = self.files.get(path)
        if data is None:
            self.skip("그림(파일 없음)")
            return
        try:
            info = image_info(data)
        except ValueError:
            self.skip("그림(PNG/JPEG/GIF/BMP가 아닌 형식)")
            return
        self.images += 1
        if self.images > 5000:
            self.skip("그림(너무 많음)")
            return
        if w <= 0 or h <= 0:
            w, h = info.width_px * 75, info.height_px * 75
        image = ir.Image(data, info.format, w, h, True)
        desc = fr.find(q("svg", "desc"))
        if desc is None:
            desc = fr.find(q("svg", "title"))
        if desc is not None and desc.text:
            image.alt = desc.text
        anchor = fr.get(q("text", "anchor-type"), anchored)
        if anchor != "as-char":
            gs = self.st.by.get(("graphic", fr.get(q("draw", "style-name"), "")))
            gp = gs.find(q("style", "graphic-properties")) if gs is not None else None
            hp = gp.get(q("style", "horizontal-pos"), "from-left") if gp is not None else "from-left"
            vp = gp.get(q("style", "vertical-pos"), "from-top") if gp is not None else "from-top"
            hr = gp.get(q("style", "horizontal-rel"), "paragraph") if gp is not None else "paragraph"
            vr = gp.get(q("style", "vertical-rel"), "paragraph") if gp is not None else "paragraph"
            wrap = gp.get(q("style", "wrap"), "none") if gp is not None else "none"
            rt = gp.get(q("style", "run-through"), "foreground") if gp is not None else "foreground"
            image.inline = False
            image.anchor = {
                "h_rel": "page" if anchor == "page" or hr.startswith("page") else "column",
                "h_align": hp if hp in ("left", "center", "right") else None, "h_off": length_hu(fr.get(q("svg", "x"))) or 0,
                "v_rel": "page" if anchor == "page" or vr.startswith("page") else "paragraph",
                "v_align": {"top": "top", "middle": "center", "bottom": "bottom"}.get(vp),
                "v_off": length_hu(fr.get(q("svg", "y"))) or 0,
                "wrap": "square" if wrap in ("parallel", "dynamic", "left", "right") else ("behind" if wrap == "run-through" and rt == "background"
                                                                                           else "front" if wrap == "run-through" else "topbottom")}
        out.append(image)

    # -- tables ----------------------------------------------------------------------------------------------

    def table(self, tbl: ET.Element, depth: int) -> ir.Table | None:
        if depth > MAX_DEPTH:
            self.skip("너무 깊게 중첩된 표")
            return None
        ts = self.st.by.get(("table", tbl.get(q("table", "style-name"), "")))
        tp = ts.find(q("style", "table-properties")) if ts is not None else None
        table = ir.Table()
        if tp is not None:
            al = tp.get(q("table", "align"))
            table.align = {"center": "center", "right": "right"}.get(al or "")
        widths: list[int] = []
        rows_el: list[tuple[ET.Element, bool]] = []

        def collect(el: ET.Element, header: bool) -> None:
            for c in el:
                n = local(c.tag)
                if n == "table-column":
                    cs = self.st.by.get(("table-column", c.get(q("table", "style-name"), "")))
                    cp = cs.find(q("style", "table-column-properties")) if cs is not None else None
                    w = (length_hu(cp.get(q("style", "column-width"))) if cp is not None else None) or 2000
                    try:
                        rep = min(int(c.get(q("table", "number-columns-repeated"), "1")), MAX_REPEAT)
                    except ValueError:
                        rep = 1
                    widths.extend([w] * rep)
                elif n == "table-row":
                    rows_el.append((c, header))
                elif n in ("table-header-rows",):
                    collect(c, True)
                elif n in ("table-columns", "table-rows", "table-column-group", "table-row-group"):
                    collect(c, header)

        collect(tbl, False)
        if len(widths) > 200:
            self.skip("너무 큰 표")
            return None
        ncols = len(widths)
        occupied: dict[tuple[int, int], bool] = {}
        owners: dict[tuple[int, int], ir.Cell] = {}
        r = 0
        for tr, header in rows_el:
            try:
                rrep = min(int(tr.get(q("table", "number-rows-repeated"), "1")), 100)
            except ValueError:
                rrep = 1
            rs_name = tr.get(q("table", "style-name"), "")
            rsty = self.st.by.get(("table-row", rs_name))
            rp = rsty.find(q("style", "table-row-properties")) if rsty is not None else None
            height = None
            if rp is not None:
                height = length_hu(rp.get(q("style", "min-row-height"))) or length_hu(rp.get(q("style", "row-height")))
            for _ in range(rrep):
                row = ir.Row(height=height, header=header)
                col = 0
                for tc in tr:
                    n = local(tc.tag)
                    if n not in ("table-cell", "covered-table-cell"):
                        continue
                    try:
                        crep = min(int(tc.get(q("table", "number-columns-repeated"), "1")), MAX_REPEAT)
                    except ValueError:
                        crep = 1
                    for _c in range(crep):
                        if n == "covered-table-cell":
                            col += 1
                            continue
                        self.cells += 1
                        if self.cells > MAX_CELLS:
                            raise OfficeError("the document has too many table cells")
                        try:
                            cs = max(1, min(int(tc.get(q("table", "number-columns-spanned"), "1")), 200))
                            rs = max(1, min(int(tc.get(q("table", "number-rows-spanned"), "1")), 1000))
                        except ValueError:
                            cs = rs = 1
                        cell = ir.Cell(col=col, row=r, colspan=cs, rowspan=rs)
                        self.cell_props(cell, tc)
                        cell.blocks = [b for b, _m in self.blocks(list(tc), depth + 1)] or [ir.Paragraph(self.doc.default_style)]
                        row.cells.append(cell)
                        for rr in range(r, r + rs):
                            for cc in range(col, col + cs):
                                occupied[(rr, cc)] = True
                        col += cs
                        ncols = max(ncols, col)
                table.rows.append(row)
                r += 1
        if not table.rows:
            return None
        while len(widths) < ncols:
            widths.append(2000)
        table.cols = widths
        for row in table.rows:
            for c in row.cells:
                c.width = sum(widths[c.col:c.col + c.colspan])
                c.rowspan = min(c.rowspan, len(table.rows) - c.row)
        lead = 0
        while lead < len(table.rows) and table.rows[lead].header:
            lead += 1
        for row in table.rows[lead:]:
            row.header = False
        return table

    def cell_props(self, cell: ir.Cell, tc: ET.Element) -> None:
        cs = self.st.by.get(("table-cell", tc.get(q("table", "style-name"), "")))
        cp = cs.find(q("style", "table-cell-properties")) if cs is not None else None
        if cp is None:
            return
        allb = border_of(cp.get(q("fo", "border")))
        for side in ("left", "right", "top", "bottom"):
            b = border_of(cp.get(q("fo", f"border-{side}"))) or allb
            if b is not None:
                cell.borders[side] = b
        bg = cp.get(q("fo", "background-color"))
        if bg and bg != "transparent":
            cell.fill = color(bg)
        va = cp.get(q("style", "vertical-align"))
        cell.valign = {"middle": "center", "bottom": "bottom"}.get(va or "", "top")
        pads = [length_hu(cp.get(q("fo", f"padding-{s}"))) for s in ("left", "right", "top", "bottom")]
        allp = length_hu(cp.get(q("fo", "padding")))
        if allp is not None:
            pads = [p if p is not None else allp for p in pads]
        if any(p is not None for p in pads):
            d = (510, 510, 141, 141)
            cell.margins = tuple(p if p is not None else d[i] for i, p in enumerate(pads))


def ir_inlines(items: list):
    for it in items:
        yield it
        if isinstance(it, ir.Link):
            yield from ir_inlines(it.children)


def _plain_lines(p: ET.Element) -> list[str]:
    """The text of one paragraph of a comment, cut at its line breaks."""
    out = [p.text or ""]
    stack: list = list(p)[::-1]
    while stack:
        el = stack.pop()
        if isinstance(el, str):
            out[-1] += el
            continue
        n = local(el.tag)
        stack.append(el.tail or "")
        if n == "s":
            try:
                out[-1] += " " * max(0, min(int(el.get(q("text", "c"), "1")), 1000))
            except ValueError:
                out[-1] += " "
        elif n == "tab":
            out[-1] += " "
        elif n == "line-break":
            out.append("")
        elif n not in ("note", "annotation", "frame"):
            stack.extend(list(el)[::-1])
            stack.append(el.text or "")
    return out


def read(data: bytes) -> ir.Doc:
    """The model of an ODT file."""
    files = read_zip(data)
    doc = ir.Doc()
    _Odt(files, doc).read()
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
    """HWPX bytes for the ODT file ``data``."""
    return import_ex(data)[0]
