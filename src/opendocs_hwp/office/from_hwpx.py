"""HWPX (or HWP 5.0, converted first) -> the neutral model in ``office.ir``.

What is read: page setup, paragraphs (alignment, indents, spacing, line spacing, breaks), runs (fonts, size, bold,
italic, underline, strike, colour, shade, super/subscript, character spacing), styles, 글머리표/문단 번호/개요 번호,
tables (merged cells, widths, borders, fills, vertical alignment, heading rows), pictures (inline and floating),
머리말/꼬리말, 쪽 번호, 각주/미주, 하이퍼링크, 책갈피, 다단, 수식 (as its script text), 글상자 (as a one-cell table).
메모 (as comments). Captions of any object are paragraphs before (side TOP) or after it; a note inside a note is written
into the outer note in parentheses, since Word and ODF have no nested notes. Tracked changes are read as the final version (deleted text left out, inserted text kept).
Everything else (other drawing shapes, OLE objects, charts, forms, 숨은 설명 ...) is left out and counted in ``Doc.warnings``.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from dataclasses import replace

from ..hwpx.archive import HwpxPackage
from ..hwpx.picture import image_info
from ..hwpx import linenumber as LN
from . import ir
from .safe import OfficeError, local, parse_xml

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HH = "http://www.hancom.co.kr/hwpml/2011/head"
HC = "http://www.hancom.co.kr/hwpml/2011/core"
HS = "http://www.hancom.co.kr/hwpml/2011/section"
OPF = "http://www.idpf.org/2007/opf/"
DC = "http://purl.org/dc/elements/1.1/"

MAX_DEPTH = 24
TRACKED_WARNING = "변경 내용 추적 문서는 최종본으로 내보냈습니다(삭제한 내용은 빼고 넣은 내용은 남겼습니다)"
_ALIGN = {"JUSTIFY": "justify", "LEFT": "left", "RIGHT": "right", "CENTER": "center", "DISTRIBUTE": "distribute",
          "DISTRIBUTE_SPACE": "distribute"}
_NUM_FORMATS = {"DIGIT": "decimal", "CIRCLED_DIGIT": "circled", "ROMAN_CAPITAL": "upperRoman", "ROMAN_SMALL": "lowerRoman",
                "LATIN_CAPITAL": "upperLetter", "LATIN_SMALL": "lowerLetter", "HANGUL_SYLLABLE": "ganada",
                "CIRCLED_HANGUL_SYLLABLE": "ganada", "HANGUL_JAMO": "chosung", "CIRCLED_HANGUL_JAMO": "chosung",
                "CIRCLED_LATIN_CAPITAL": "upperLetter", "CIRCLED_LATIN_SMALL": "lowerLetter"}
_BORDER = {"NONE": "none", "SOLID": "single", "DOT": "dashed", "LONG_DASH": "dashed", "DASH_DOT": "dashed",
           "DASH_DOT_DOT": "dashed", "DASH": "dotted", "CIRCLE": "dotted", "DOUBLE_SLIM": "double",
           "SLIM_THICK": "double", "THICK_SLIM": "double", "SLIM_THICK_SLIM": "double"}
_UNDERLINE = {"SOLID": "single", "DOUBLE_SLIM": "double", "DOT": "dash", "LONG_DASH": "dash", "DASH": "dot"}
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _int(v, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default


def _color(v) -> str | None:
    return v.upper() if isinstance(v, str) and _COLOR.match(v) else None


def _mm(v: str | None) -> float:
    try:
        return float(str(v).split()[0])
    except (TypeError, ValueError, IndexError):
        return 0.12


def _first(el: ET.Element, name: str, ns: str = HH) -> ET.Element | None:
    """First descendant ``name`` in document order (for ``hp:switch`` that is the ``hp:case`` branch)."""
    for e in el.iter("{%s}%s" % (ns, name)):
        return e
    return None


def hwpx_bytes(data: bytes) -> bytes:
    """HWPX bytes for HWPX or HWP 5.0 input."""
    if data[:4] == b"PK\x03\x04":
        return data
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        from ..hwp5.to_hwpx import convert

        return convert(data)
    raise OfficeError("not an HWP or HWPX document")


class _Head:
    """The reference tables of ``header.xml``."""

    def __init__(self, root: ET.Element) -> None:
        self.fonts: dict[str, dict[int, str]] = {}
        for ff in root.iter("{%s}fontface" % HH):
            self.fonts[ff.get("lang", "")] = {_int(f.get("id")): f.get("face", "") for f in ff.findall("{%s}font" % HH)}
        self.border_fills: dict[int, ET.Element] = {_int(b.get("id")): b for b in root.iter("{%s}borderFill" % HH)}
        self.char_prs: dict[int, ET.Element] = {_int(c.get("id")): c for c in root.iter("{%s}charPr" % HH)}
        self.para_prs: dict[int, ET.Element] = {_int(c.get("id")): c for c in root.iter("{%s}paraPr" % HH)}
        self.numberings: dict[int, ET.Element] = {_int(c.get("id")): c for c in root.iter("{%s}numbering" % HH)}
        self.bullets: dict[int, ET.Element] = {_int(c.get("id")): c for c in root.iter("{%s}bullet" % HH)}
        self.styles: list[ET.Element] = list(root.iter("{%s}style" % HH))
        self._cfmt: dict[int, ir.CharFmt] = {}
        self._pfmt: dict[int, tuple] = {}

    def face(self, lang: str, ref) -> str | None:
        return self.fonts.get(lang, {}).get(_int(ref)) or None

    def char(self, cid: int) -> ir.CharFmt:
        if cid in self._cfmt:
            return self._cfmt[cid]
        el = self.char_prs.get(cid)
        f = ir.CharFmt()
        if el is not None:
            ref = el.find("{%s}fontRef" % HH)
            if ref is not None:
                f.ea = self.face("HANGUL", ref.get("hangul"))
                f.latin = self.face("LATIN", ref.get("latin"))
            rel = el.find("{%s}relSz" % HH)
            scale = _int(rel.get("hangul"), 100) / 100 if rel is not None else 1.0
            f.size = round(_int(el.get("height"), 1000) / 100 * scale, 1)
            f.bold = el.find("{%s}bold" % HH) is not None
            f.italic = el.find("{%s}italic" % HH) is not None
            u = el.find("{%s}underline" % HH)
            f.underline = _UNDERLINE.get(u.get("shape", "SOLID"), "single") if u is not None and u.get("type") == "BOTTOM" else "none"
            s = el.find("{%s}strikeout" % HH)
            f.strike = s is not None and s.get("shape", "NONE") != "NONE"
            f.color = _color(el.get("textColor")) or "#000000"
            f.shade = _color(el.get("shadeColor")) or "none"
            f.vert = "super" if el.find("{%s}supscript" % HH) is not None else "sub" if el.find("{%s}subscript" % HH) is not None else "base"
            sp = el.find("{%s}spacing" % HH)
            f.spacing = round(_int(sp.get("hangul")) / 100 * f.size, 2) if sp is not None else 0.0
        self._cfmt[cid] = f
        return f

    def para(self, pid: int) -> tuple[ir.ParaFmt, str, int, int]:
        """(format, heading type, heading id, heading level) of a paraPr."""
        if pid in self._pfmt:
            return self._pfmt[pid]
        el = self.para_prs.get(pid)
        f = ir.ParaFmt()
        htype, hid, hlevel = "NONE", 0, 0
        if el is not None:
            if el.get("suppressLineNumbers") in ("1", "true"):
                f.suppress_ln = True
            a = el.find("{%s}align" % HH)
            f.align = _ALIGN.get(a.get("horizontal", "JUSTIFY"), "justify") if a is not None else "justify"
            h = _first(el, "heading")
            if h is not None:
                htype, hid, hlevel = h.get("type", "NONE"), _int(h.get("idRef")), _int(h.get("level"))
            m = _first(el, "margin")
            if m is not None:
                def val(name: str) -> int:
                    e = m.find("{%s}%s" % (HC, name))
                    return _int(e.get("value")) if e is not None else 0

                f.first, f.left, f.right, f.before, f.after = val("intent"), val("left"), val("right"), val("prev"), val("next")
            ls = _first(el, "lineSpacing")
            if ls is not None:
                kind = ls.get("type", "PERCENT")
                f.line_kind = {"PERCENT": "percent", "FIXED": "fixed", "AT_LEAST": "atleast"}.get(kind, "percent")
                f.line = _int(ls.get("value"), 160)
            b = el.find("{%s}breakSetting" % HH)
            if b is not None:
                f.keep_next = b.get("keepWithNext") == "1"
                f.keep_lines = b.get("keepLines") == "1"
                f.widow = b.get("widowOrphan") == "1"
        self._pfmt[pid] = (f, htype, hid, hlevel)
        return self._pfmt[pid]


class _Cx:
    """The inline content of one paragraph; a hyperlink field collects its text into a Link."""

    def __init__(self) -> None:
        self.base: list = []
        self.links: list = []
        self.after: list = []

    def add(self, item) -> None:
        (self.links[-1][1] if self.links else self.base).append(item)

    def open(self, target) -> None:
        self.links.append((target, []))

    def close(self) -> None:
        if not self.links:
            return
        target, kids = self.links.pop()
        if target:
            self.add(ir.Link(target, kids))
        else:
            for k in kids:
                self.add(k)

    def close_all(self) -> None:
        while self.links:
            self.close()


#: Run children that are part of the text: a tracked deletion takes them along (app/track.py TRACKED_CONTROLS).
_TRACKED_OBJECTS = ("tbl", "pic", "equation", "rect", "ellipse", "arc", "polygon", "curve", "line", "connectLine", "textart",
                    "container", "ole", "chart", "switch", "dutmal", "compose", "btn", "radioBtn", "checkBtn", "comboBox",
                    "listBox", "edit", "scrollBar", "video")
#: Drawing objects a run (or a group, ``hp:container``) holds.
_SHAPES = ("rect", "ellipse", "arc", "polygon", "curve", "line", "connectLine", "textart", "container", "ole", "chart")
_TRACK_MARKS = ("insertBegin", "insertEnd", "deleteBegin", "deleteEnd")


def drop_deleted(root: ET.Element, word: str = "delete") -> bool:
    """Make ``root`` (a section) read as its final version: everything inside a tracked deletion is removed (with
    ``word`` "insert": as its original version, the inserted content removed).
    True when the section had tracked changes at all (the reader says so in its warnings)."""
    if not any(local(e.tag) in _TRACK_MARKS for e in root.iter()):
        return False
    for holder in [e for e in root.iter() if e.find("{%s}p" % HP) is not None]:
        _final_list(holder, word)
    return True


def _marks(p: ET.Element, word: str) -> list[ET.Element]:
    return [m for run in p.findall("{%s}run" % HP) for t in run.findall("{%s}t" % HP) for m in t
            if local(m.tag) in (word + "Begin", word + "End")]


def _ends_with_break(p: ET.Element, word: str) -> bool:
    """Is the paragraph mark part of a ``word`` range: its end mark has ``paraend`` and no text or object follows it."""
    for run in reversed(p.findall("{%s}run" % HP)):
        for child in reversed(run):
            if local(child.tag) != "t":
                if local(child.tag) in _TRACKED_OBJECTS:
                    return False
                continue
            for el in reversed(child):
                if el.tail or local(el.tag) not in _TRACK_MARKS:
                    return False
                if local(el.tag) == word + "End" and el.get("paraend") == "1":
                    return True
            if child.text:
                return False
    return False


def _join(holder: ET.Element, p: ET.Element) -> None:
    """A paragraph whose mark was removed: what is left of it starts the next one, which takes its shape."""
    paragraphs = holder.findall("{%s}p" % HP)
    at = paragraphs.index(p)
    if at + 1 >= len(paragraphs):
        return
    nxt = paragraphs[at + 1]
    for k, run in enumerate(p.findall("{%s}run" % HP)):
        nxt.insert(k, run)
    for name in ("paraPrIDRef", "styleIDRef"):
        if p.get(name) is not None:
            nxt.set(name, p.get(name))
    holder.remove(p)


def _final_list(holder: ET.Element, word: str) -> None:
    """The paragraphs of one list. A deletion that runs over several paragraphs is carried on only while its end is
    still to come, so a stray begin mark takes no more than the rest of its own paragraph."""
    paragraphs = holder.findall("{%s}p" % HP)
    ends: dict[str, int] = {}
    for i, p in enumerate(paragraphs):
        for m in _marks(p, word):
            if local(m.tag) == word + "End":
                ends[m.get("TcId", "")] = i
    carried: list[str] = []
    left = len(paragraphs)
    joins: list[ET.Element] = []
    for i, p in enumerate(paragraphs):
        state = list(carried)
        begun = list(carried)
        for m in _marks(p, word):  # an end without a begin: deleted from the start of the paragraph
            tc = m.get("TcId", "")
            if local(m.tag) == word + "Begin":
                begun.append(tc)
            elif tc in begun:
                begun.remove(tc)
            else:
                state.append(tc)
        touched, took_end = bool(state), False
        for run in p.findall("{%s}run" % HP):
            for child in list(run):
                if local(child.tag) != "t":
                    if state and (local(child.tag) in _TRACKED_OBJECTS or (local(child.tag) == "ctrl" and any(
                            local(c.tag) in ("footNote", "endNote", "autoNum") for c in child))):
                        run.remove(child)
                    continue
                if state:
                    child.text = None
                for el in list(child):
                    name = local(el.tag)
                    if name == word + "Begin":
                        state.append(el.get("TcId", ""))
                        touched = True
                    elif name == word + "End":
                        if el.get("TcId", "") in state:
                            state.remove(el.get("TcId", ""))
                        took_end = took_end or el.get("paraend") == "1"
                    elif state and name not in _TRACK_MARKS:
                        child.remove(el)  # (its tail goes with it)
                        continue
                    if state:
                        el.tail = None
        carried = [tc for tc in state if ends.get(tc, -1) > i]
        if touched and (took_end or carried) and left > 1 and _is_bare(p):
            holder.remove(p)
            left -= 1
        elif touched and (carried or _ends_with_break(p, word)):
            joins.append(p)
    for p in reversed(joins):
        _join(holder, p)


def _is_bare(p: ET.Element) -> bool:
    """No text and no object left (a paragraph whose mark was deleted with its contents disappears)."""
    for run in p.findall("{%s}run" % HP):
        for child in run:
            if local(child.tag) != "t" or child.text or any(local(e.tag) not in _TRACK_MARKS or e.tail for e in child):
                return False
    return True


class _Reader:
    def __init__(self, files: dict[str, bytes], doc: ir.Doc) -> None:
        self.files = files
        self.doc = doc
        self.head = _Head(parse_xml(files["Contents/header.xml"], "header.xml"))
        self.manifest: dict[str, str] = {}
        self.outline_id = 1
        self.skipped: dict[str, int] = {}
        self.images: dict[str, ir.Image | None] = {}
        self.note_depth = 0
        self.aside = 0  # inside a header, footer, note or memo, where Office files take no comment
        self.memo_ids: set[str] = set()  # field ids of memos (their fieldEnd closes no hyperlink)
        self.open_memos: dict[str, int] = {}
        self.comments = 0
        self.tracked = False
        self.nested_notes = 0

    # -- package -----------------------------------------------------------------------------------------------

    def read_manifest(self) -> None:
        hpf = self.files.get("Contents/content.hpf")
        if hpf is None:
            return
        root = parse_xml(hpf, "content.hpf")
        for item in root.iter("{%s}item" % OPF):
            if item.get("id") and item.get("href"):
                self.manifest[item.get("id")] = item.get("href")
        meta = self.doc.meta
        for t in root.iter("{%s}title" % OPF):
            if t.text:
                meta["title"] = t.text
        for m in root.iter("{%s}meta" % OPF):
            name, text = m.get("name"), (m.text or "")
            if text and name in ("creator", "subject", "description", "keyword"):
                meta["keywords" if name == "keyword" else name] = text

    def picture_data(self, ref: str | None) -> tuple[bytes, str] | None:
        if not ref:
            return None
        href = self.manifest.get(ref)
        data = self.files.get(href) if href else None
        if data is None:
            for name in self.files:
                if name.startswith("BinData/") and name.rsplit("/", 1)[-1].rsplit(".", 1)[0] == ref:
                    data = self.files[name]
                    break
        if data is None:
            return None
        try:
            info = image_info(data)
        except ValueError:
            return None
        return data, info.format

    # -- styles, lists -----------------------------------------------------------------------------------------

    def read_styles(self) -> None:
        doc, head = self.doc, self.head
        for st in head.styles:
            if st.get("type", "PARA") != "PARA":
                continue
            sid = _int(st.get("id"))
            name = st.get("name", f"style{sid}")
            pf, htype, _hid, hlevel = head.para(_int(st.get("paraPrIDRef")))
            style = ir.Style(f"S{sid}", name, "para", para=pf, char=head.char(_int(st.get("charPrIDRef"))))
            if htype == "OUTLINE":
                style.outline = min(hlevel + 1, 9)
                style.builtin = f"Heading {min(hlevel + 1, 9)}"
            if sid == 0:
                style.builtin = "Normal"
            nxt = _int(st.get("nextStyleIDRef"), sid)
            style.next = f"S{nxt}"
            doc.styles[style.id] = style
        doc.default_style = "S0" if "S0" in doc.styles else next(iter(doc.styles), None)
        if doc.default_style is None:  # a header without styles: invent one
            doc.styles["S0"] = ir.Style("S0", "Normal", builtin="Normal", para=ir.ParaFmt(align="justify"), char=head.char(0))
            doc.default_style = "S0"
        doc.default_char = doc.styles[doc.default_style].char

    def list_for(self, htype: str, hid: int, level: int) -> tuple[str | None, int]:
        """(list id, level) for a paragraph heading, defining the list on first use."""
        doc = self.doc
        if htype in ("NUMBER", "OUTLINE"):
            nid = hid if htype == "NUMBER" else self.outline_id
            key = f"n{nid}"
            if key not in doc.lists:
                el = self.head.numberings.get(nid)
                if el is None and nid != 0:
                    return None, 0
                levels = []
                if el is None:  # 한글's own numbering: 1. / 1.1. / 1.1.1. ... [관찰: 한글 뷰어]
                    levels = [ir.ListLevel("decimal", "".join(f"%{i}." for i in range(1, k + 1)), 1) for k in range(1, 11)]
                    el = ET.Element("numbering")
                for ph in sorted(el.findall("{%s}paraHead" % HH), key=lambda e: _int(e.get("level"))):
                    text = (ph.text or "").strip()
                    fmt = _NUM_FORMATS.get(ph.get("numFormat", "DIGIT"), "decimal")
                    text = re.sub(r"\^(\d)", lambda m: "%" + m.group(1), text) if text else f"%{_int(ph.get('level'), 1)}."
                    if not text.strip():
                        fmt = "none"
                    levels.append(ir.ListLevel(fmt, text, _int(ph.get("start"), 1)))
                doc.lists[key] = ir.ListDef(key, levels)
            return key, max(0, min(level, 9))
        if htype == "BULLET":
            key = f"b{hid}"
            if key not in doc.lists:
                el = self.head.bullets.get(hid)
                ch = (el.get("char") if el is not None else "") or "•"
                if not ch or 0xE000 <= ord(ch[0]) <= 0xF8FF:
                    ch = "•"
                doc.lists[key] = ir.ListDef(key, [ir.ListLevel("bullet", ch)] * 10)
            return key, max(0, min(level, 9))
        return None, 0

    # -- borders ---------------------------------------------------------------------------------------------------

    def border_fill(self, bid: int) -> tuple[dict, str | None]:
        el = self.head.border_fills.get(bid)
        borders: dict[str, ir.Border] = {}
        fill = None
        if el is not None:
            for side, tag in (("left", "leftBorder"), ("right", "rightBorder"), ("top", "topBorder"), ("bottom", "bottomBorder")):
                b = el.find("{%s}%s" % (HH, tag))
                if b is not None:
                    kind = _BORDER.get(b.get("type", "NONE"), "single")
                    borders[side] = ir.Border(kind, round(_mm(b.get("width")) * 72 / 25.4, 2) if kind != "none" else 0.0,
                                              _color(b.get("color")) or "#000000")
            brush = el.find("{%s}fillBrush" % HC)
            win = brush.find("{%s}winBrush" % HC) if brush is not None else None
            if win is not None:
                fill = _color(win.get("faceColor"))
        return borders, fill

    # -- body ------------------------------------------------------------------------------------------------------

    def section(self, root: ET.Element, first: bool) -> ir.Section:
        sec = ir.Section()
        sec_pr = _first(root, "secPr", HP)
        if sec_pr is not None:
            self.outline_id = _int(sec_pr.get("outlineShapeIDRef"), 1)
            pp = sec_pr.find("{%s}pagePr" % HP)
            if pp is not None:
                w, h = _int(pp.get("width"), sec.page.width), _int(pp.get("height"), sec.page.height)
                land = pp.get("landscape") == "NARROWLY"
                if land and w < h:
                    w, h = h, w
                m = pp.find("{%s}margin" % HP)
                pg = ir.Page(width=w, height=h, landscape=land)
                if m is not None:
                    g = lambda k, d: _int(m.get(k), d)  # noqa: E731
                    pg.left, pg.right, pg.top, pg.bottom = g("left", pg.left), g("right", pg.right), g("top", pg.top), g("bottom", pg.bottom)
                    pg.header, pg.footer, pg.gutter = g("header", 0), g("footer", 0), g("gutter", 0)
                sec.page = pg
            sn = sec_pr.find("{%s}startNum" % HP)
            if sn is not None and _int(sn.get("page")) > 0:
                sec.page_start = _int(sn.get("page"))
        lines = LN.read(sec_pr)
        if lines["show"]:
            sec.line_numbers = {"restart": {2: "section", 3: "continuous"}.get(lines["restartType"], "page"),
                                "count_by": lines["countBy"] or 1, "distance": lines["distance"],
                                "start": lines["startNumber"] or 1}
        col = _first(root, "colPr", HP)
        if col is not None:
            sec.columns = max(1, min(_int(col.get("colCount"), 1), 16))
            sec.column_gap = _int(col.get("sameGap"))
        self._sec = sec
        self._page_num: tuple | None = None
        sec.blocks = self.paragraphs(list(root.findall("{%s}p" % HP)), 0, top=True)
        self.page_number_into(sec)
        return sec

    def page_number_into(self, sec: ir.Section) -> None:
        pn = self._page_num
        if not pn or pn[0] == "NONE":
            return
        pos, fmt, side = pn
        align = "left" if pos.endswith("LEFT") else "center" if pos.endswith("CENTER") else "right"
        if pos.startswith(("OUTSIDE", "INSIDE")):
            align = "center"
        nf = {"ROMAN_CAPITAL": "upperRoman", "ROMAN_SMALL": "lowerRoman", "LATIN_CAPITAL": "upperLetter",
              "LATIN_SMALL": "lowerLetter"}.get(fmt, "decimal")
        inl: list = []
        if side:
            inl.append(ir.Text(side + " "))
        inl.append(ir.PageField("page", nf))
        if side:
            inl.append(ir.Text(" " + side))
        target = sec.headers if "TOP" in pos else sec.footers
        kinds = ["default", "even"] if sec.even_odd else ["default"]
        for k in kinds:
            para = ir.Paragraph(self.doc.default_style, ir.ParaFmt(align=align), list(inl))
            target.setdefault(k, []).append(para)

    def paragraphs(self, elements: list[ET.Element], depth: int, top: bool = False) -> list:
        blocks: list = []
        for p in elements:
            self.paragraph(p, depth, blocks, top)
        return blocks

    def _skip(self, what: str) -> None:
        self.skipped[what] = self.skipped.get(what, 0) + 1

    def paragraph(self, p: ET.Element, depth: int, out: list, top: bool) -> None:
        if depth > MAX_DEPTH:
            self._skip("너무 깊게 중첩된 내용")
            return
        head, doc = self.head, self.doc
        sid = _int(p.get("styleIDRef"))
        style_id = f"S{sid}" if f"S{sid}" in doc.styles else doc.default_style
        style = doc.styles[style_id]
        pf, htype, hid, hlevel = head.para(_int(p.get("paraPrIDRef")))
        fmt = pf.diff(style.para)
        if p.get("pageBreak") == "1":
            fmt.break_before = "page"
        elif p.get("columnBreak") == "1":
            fmt.break_before = "column"
        list_id, list_level = self.list_for(htype, hid, hlevel)
        outline = min(hlevel + 1, 9) if htype == "OUTLINE" else None
        cx = _Cx()
        start = len(out)
        state = {"first": True, "blocks": False, "own": None}

        def emit(inlines: list) -> None:
            if state["first"]:
                state["own"] = ir.Paragraph(style_id, fmt, inlines, list_id, list_level, outline)
                out.append(state["own"])
                state["first"] = False
            else:
                out.append(ir.Paragraph(style_id, pf.diff(style.para), inlines))

        def blocks(items: list) -> None:
            """A table (or other block) in the middle of the paragraph: what came before it is its own paragraph."""
            if cx.base:
                emit(cx.base)
                cx.base = []
            state["blocks"] = True
            out.extend(items)

        def captions(before: list, after: list) -> None:
            """Captions of an object in the text: a top one goes ahead of the paragraph still being collected."""
            out.extend(before)
            cx.after.extend(after)

        for run in p.findall("{%s}run" % HP):
            cf = head.char(_int(run.get("charPrIDRef"))).diff(style.char)
            for child in run:
                name = local(child.tag)
                if name == "t":
                    self.text(child, cf, cx.add)
                elif name == "ctrl":
                    for inner in child:
                        self.control(inner, cf, cx, top, depth)
                elif name == "tbl":
                    items = self.table(child, depth + 1)
                    if items:
                        blocks(items)
                elif name == "pic":
                    self.picture(child, cx.add)
                    captions(*self.caption(child, depth))
                elif name == "equation":
                    sc = _first(child, "script", HP)
                    if sc is not None and sc.text:
                        cx.add(ir.Text(sc.text, cf))
                    captions(*self.caption(child, depth))
                elif name in _SHAPES or name == "switch":
                    before, items, after = self.shape(child, cx.add, depth)
                    if items:
                        blocks(items)
                    captions(before, after)
                elif name == "dutmal":
                    cx.add(ir.Text(child.findtext("{%s}mainText" % HP) or "", cf))
                    self.doc.warn("덧말은 본말만 남겼습니다")
                elif name == "compose":
                    cx.add(ir.Text(child.get("composeText", ""), cf))
                    self.doc.warn("글자 겹침은 글자만 남겼습니다")
                elif name in ("secPr", "linesegarray"):
                    pass
                else:  # a video, a form object ...: left out, but not the caption it may have
                    self._skip(name)
                    captions(*self.caption(child, depth))
        cx.close_all()
        if cx.base or not state["blocks"]:
            emit(cx.base)
        out.extend(cx.after)
        if fmt.break_before and out[start] is not state["own"]:
            # a table or a top caption comes first: the break moves there
            head = out[start]
            if isinstance(head, ir.Table):
                cell = head.rows[0].cells[0] if head.rows and head.rows[0].cells else None
                head = cell.blocks[0] if cell and cell.blocks else None
            if isinstance(head, ir.Paragraph):
                head.fmt.break_before = fmt.break_before
                if state["own"] is not None:
                    state["own"].fmt = replace(state["own"].fmt, break_before=None)

    # -- inline content -------------------------------------------------------------------------------------------

    def text(self, t: ET.Element, cf: ir.CharFmt, add) -> None:
        if t.text:
            add(ir.Text(t.text, cf))
        for sub in t:
            n = local(sub.tag)
            if n == "tab":
                add(ir.Tab(cf))
            elif n == "lineBreak":
                add(ir.Br("line", cf))
            elif n in ("nbSpace", "fwSpace"):
                add(ir.Text(" " if n == "nbSpace" else " ", cf))
            elif n == "hyphen":
                add(ir.Text("­", cf))
            if sub.tail:
                add(ir.Text(sub.tail, cf))

    def control(self, c: ET.Element, cf: ir.CharFmt, cx: "_Cx", top: bool, depth: int) -> None:
        n = local(c.tag)
        sec = self._sec
        if n in ("header", "footer"):
            if not top:
                return
            apply = c.get("applyPageType", "BOTH")
            sub = c.find("{%s}subList" % HP)
            self.aside += 1
            try:
                blocks = self.paragraphs(list(sub.findall("{%s}p" % HP)), depth + 1) if sub is not None else []
            finally:
                self.aside -= 1
            target = sec.headers if n == "header" else sec.footers
            if apply == "BOTH":
                target["default"] = blocks
            elif apply == "ODD":
                target["default"] = blocks
                sec.even_odd = True
            else:
                target["even"] = blocks
                sec.even_odd = True
        elif n in ("footNote", "endNote"):
            nested = self.note_depth > 0
            sub = c.find("{%s}subList" % HP)
            self.note_depth += 1
            self.aside += 1
            try:
                blocks = self.paragraphs(list(sub.findall("{%s}p" % HP)), depth + 1) if sub is not None else []
            finally:
                self.note_depth -= 1
                self.aside -= 1
            if not nested:
                cx.add(ir.Note("footnote" if n == "footNote" else "endnote", blocks))
                return
            items = _in_parentheses(blocks, cf)
            self.nested_notes += bool(items)
            for item in items:
                cx.add(item)
        elif n == "autoNum":
            nt = c.get("numType", "PAGE")
            fmt_el = c.find("{%s}autoNumFormat" % HP)
            ftype = fmt_el.get("type", "DIGIT") if fmt_el is not None else "DIGIT"
            nf = {"ROMAN_CAPITAL": "upperRoman", "ROMAN_SMALL": "lowerRoman", "LATIN_CAPITAL": "upperLetter",
                  "LATIN_SMALL": "lowerLetter"}.get(ftype, "decimal")
            if nt == "PAGE":
                cx.add(ir.PageField("page", nf, cf))
            elif nt == "TOTAL_PAGE":
                cx.add(ir.PageField("pages", nf, cf))
            elif nt in ("FOOTNOTE", "ENDNOTE") and self.note_depth:
                cx.add(ir.NoteRef())
            else:
                cx.add(ir.Text(str(_int(c.get("num"), 1)), cf))
        elif n == "pageNum":
            if top:
                self._page_num = (c.get("pos", "BOTTOM_CENTER"), c.get("formatType", "DIGIT"), c.get("sideChar", ""))
        elif n == "colPr":
            if top:
                sec.columns = max(1, min(_int(c.get("colCount"), 1), 16))
                sec.column_gap = _int(c.get("sameGap"))
        elif n == "bookmark":
            if c.get("name"):
                cx.add(ir.Bookmark(c.get("name")))
        elif n == "fieldBegin" and c.get("type") == "MEMO":
            self.memo(c, cx, depth)
        elif n == "fieldBegin":
            target = None
            if c.get("type") == "HYPERLINK":
                cmd = ""
                for sp in c.iter("{%s}stringParam" % HP):
                    if sp.get("name") == "Command":
                        cmd = sp.text or ""
                target = _link_target(cmd) or None
            cx.open(target)
        elif n == "fieldEnd":
            ref = c.get("beginIDRef", "")
            if ref not in self.memo_ids:
                cx.close()
            elif ref in self.open_memos:
                cx.add(ir.CommentEnd(self.open_memos.pop(ref)))
        elif n == "hiddenComment":
            self._skip("숨은 설명")
        elif n in ("newNum", "pageHiding", "pageNumCtrl", "indexmark"):
            pass
        else:
            self._skip(n)

    def memo(self, c: ET.Element, cx: "_Cx", depth: int) -> None:
        """A 메모 becomes a comment over the same text; where Office files take no comment it is counted as left out."""
        from ..app.memo import export_hwpx

        ref = c.get("id", "")
        self.memo_ids.add(ref)
        if self.aside:
            self._skip("메모")
            return
        sub = c.find("{%s}subList" % HP)
        self.aside += 1
        try:
            blocks = self.paragraphs(list(sub.findall("{%s}p" % HP)), depth + 1) if sub is not None else []
        finally:
            self.aside -= 1
        info = export_hwpx(c)
        self.open_memos[ref] = self.comments
        cx.add(ir.CommentStart(self.comments, info.get("author") or "", info.get("date") or "",
                               [b for b in blocks if isinstance(b, ir.Paragraph)]))
        self.comments += 1

    # -- objects ---------------------------------------------------------------------------------------------------

    def caption(self, el: ET.Element, depth: int) -> tuple[list, list]:
        """(paragraphs before the object, paragraphs after it) of its caption; only a top caption goes before."""
        cap = el.find("{%s}caption" % HP)
        sub = cap.find("{%s}subList" % HP) if cap is not None else None
        if sub is None:
            return [], []
        blocks = self.paragraphs(list(sub.findall("{%s}p" % HP)), depth + 1)
        return (blocks, []) if cap.get("side", "BOTTOM") == "TOP" else ([], blocks)

    def picture(self, el: ET.Element, add) -> None:
        """Add the picture to the paragraph (its caption is the caller's)."""
        img = el.find("{%s}img" % HC)
        got = self.picture_data(img.get("binaryItemIDRef") if img is not None else None)
        if got is None:
            self._skip("그림(지원하지 않는 형식이거나 파일이 없음)")
            return
        data, ext = got
        sz = el.find("{%s}sz" % HP)
        cur = el.find("{%s}curSz" % HP)
        w = _int(sz.get("width")) if sz is not None else 0
        h = _int(sz.get("height")) if sz is not None else 0
        if not (w and h) and cur is not None:
            w, h = _int(cur.get("width")), _int(cur.get("height"))
        if w <= 0 or h <= 0:
            info = image_info(data)
            w, h = info.width_px * 75, info.height_px * 75
        pos = el.find("{%s}pos" % HP)
        image = ir.Image(data, ext, w, h, True)
        cm = el.find("{%s}shapeComment" % HP)
        if cm is not None and cm.text and cm.text.strip():
            first = cm.text.strip().splitlines()[0]
            image.alt = "" if first.startswith("그림입니다") else first
        if pos is not None and pos.get("treatAsChar") != "1":
            horz, vert = pos.get("horzRelTo", "COLUMN"), pos.get("vertRelTo", "PARA")
            wrap = {"SQUARE": "square", "TIGHT": "square", "THROUGH": "square", "TOP_AND_BOTTOM": "topbottom",
                    "BEHIND_TEXT": "behind", "IN_FRONT_OF_TEXT": "front"}.get(el.get("textWrap", "SQUARE"), "square")
            ho, vo = _int(pos.get("horzOffset")), _int(pos.get("vertOffset"))
            image.inline = False
            image.anchor = {
                "h_rel": "page" if horz in ("PAPER", "PAGE") else "column",
                "h_align": {"LEFT": "left", "CENTER": "center", "RIGHT": "right"}.get(pos.get("horzAlign", "LEFT")) if ho == 0 else None,
                "h_off": ho,
                "v_rel": "page" if vert in ("PAPER", "PAGE") else "paragraph",
                "v_align": {"TOP": "top", "CENTER": "center", "BOTTOM": "bottom"}.get(pos.get("vertAlign", "TOP"))
                if vert in ("PAPER", "PAGE") and vo == 0 else None,
                "v_off": vo, "wrap": wrap}
        add(image)

    def shape(self, el: ET.Element, add, depth: int) -> tuple[list, list, list]:
        """(caption before, blocks, caption after) of a drawing object. Text boxes become one-cell tables (the blocks,
        with their captions around them); pictures inside shapes are added inline."""
        name = local(el.tag)
        if name == "switch":  # a chart / OLE with a fallback picture
            captioned = next((o for branch in el for o in branch if o.find("{%s}caption" % HP) is not None), None)
            before, after = self.caption(captioned, depth) if captioned is not None else ([], [])
            pic = next(el.iter("{%s}pic" % HP), None)
            if pic is not None:
                self.picture(pic, add)
            else:
                self._skip("차트/개체")
            return before, [], after
        before, items, after, drew = self.shape_parts(el, add, depth)
        if not drew:
            self._skip({"line": "선", "rect": "도형", "ellipse": "도형"}.get(name, "도형/개체"))
        return before, items, after

    def shape_parts(self, el: ET.Element, add, depth: int) -> tuple[list, list, list, bool]:
        """``shape`` of an object and, for a group, of what is in it; the last value says whether any of it was written."""
        before: list = []
        items: list = []
        after: list = []
        drew = False
        if depth > MAX_DEPTH:
            self._skip("너무 깊게 중첩된 내용")
            return before, items, after, drew
        if local(el.tag) == "pic":
            self.picture(el, add)
            drew = True
        sub = el.find("{%s}drawText/{%s}subList" % (HP, HP))
        blocks = self.paragraphs(list(sub.findall("{%s}p" % HP)), depth + 1) if sub is not None else []
        if blocks:
            sz = el.find("{%s}sz" % HP)
            width = _int(sz.get("width")) if sz is not None else 0
            if width <= 0:
                width = 20000
            border = ir.Border("single", 0.5, "#000000")
            cell = ir.Cell(blocks, 0, 0, 1, 1, width, "top", {s: border for s in ("left", "right", "top", "bottom")}, None)
            items.append(ir.Table([width], [ir.Row([cell])]))
            drew = True
            self.doc.warn("글상자는 한 칸짜리 표로 바꾸었습니다")
        for child in el:
            if local(child.tag) in _SHAPES or local(child.tag) == "pic":
                b, i, a, d = self.shape_parts(child, add, depth + 1)
                before += b
                items += i
                after += a
                drew = drew or d
        top, bottom = self.caption(el, depth)
        if items:  # the caption stays with its boxes, in the middle of the paragraph
            return [], top + before + items + after + bottom, [], drew
        return top + before, items, after + bottom, drew

    # -- tables ----------------------------------------------------------------------------------------------------

    def table(self, tbl: ET.Element, depth: int):
        if depth > MAX_DEPTH:
            self._skip("너무 깊게 중첩된 표")
            return None
        rows_el = tbl.findall("{%s}tr" % HP)
        raw: list[tuple[int, int, int, int, int, ET.Element]] = []
        for ri, tr in enumerate(rows_el):
            for tc in tr.findall("{%s}tc" % HP):
                addr = tc.find("{%s}cellAddr" % HP)
                span = tc.find("{%s}cellSpan" % HP)
                sz = tc.find("{%s}cellSz" % HP)
                col = _int(addr.get("colAddr")) if addr is not None else 0
                row = _int(addr.get("rowAddr")) if addr is not None else ri
                cs = max(1, _int(span.get("colSpan"), 1)) if span is not None else 1
                rs = max(1, _int(span.get("rowSpan"), 1)) if span is not None else 1
                raw.append((row, col, rs, cs, _int(sz.get("width")) if sz is not None else 0, tc))
        if not raw:
            return None
        ncols = max(_int(tbl.get("colCnt")), max(c + s for _r, c, _rs, s, _w, _t in raw))
        nrows = max(_int(tbl.get("rowCnt")), max(r + s for r, _c, s, _cs, _w, _t in raw))
        if ncols > 200 or nrows > 5000:
            self._skip("너무 큰 표")
            return sum(self.caption(tbl, depth), [])
        widths = _column_widths(raw, ncols)
        table = ir.Table(widths, [ir.Row() for _ in range(nrows)])
        sz = tbl.find("{%s}sz" % HP)
        pos = tbl.find("{%s}pos" % HP)
        if pos is not None:
            table.inline = pos.get("treatAsChar") == "1"
            ha = pos.get("horzAlign", "LEFT")
            table.align = {"CENTER": "center", "RIGHT": "right"}.get(ha)
        header_rows = set()
        for row, col, rs, cs, width, tc in raw:
            sub = tc.find("{%s}subList" % HP)
            blocks = self.paragraphs(list(sub.findall("{%s}p" % HP)), depth + 1) if sub is not None else []
            borders, fill = self.border_fill(_int(tc.get("borderFillIDRef")))
            va = (sub.get("vertAlign", "TOP") if sub is not None else "TOP")
            mar = tc.find("{%s}cellMargin" % HP)
            cell = ir.Cell(blocks, col, row, cs, rs, width or sum(widths[col:col + cs]), {"CENTER": "center", "BOTTOM": "bottom"}.get(va, "top"),
                           borders, fill, tuple(_int(mar.get(k)) for k in ("left", "right", "top", "bottom")) if mar is not None else None)
            if row < nrows:
                table.rows[row].cells.append(cell)
            sz_el = tc.find("{%s}cellSz" % HP)
            if rs == 1 and sz_el is not None and _int(sz_el.get("height")) > 0:
                r = table.rows[row]
                r.height = max(r.height or 0, _int(sz_el.get("height")))
            if tc.get("header") == "1":
                header_rows.add(row)
        for r in range(nrows):
            cells = table.rows[r].cells
            cells.sort(key=lambda c: c.col)
            if r in header_rows and cells and all(c.row == r for c in cells):
                table.rows[r].header = True
        # a header row only counts from the first row on (Word repeats a leading run of heading rows)
        lead = 0
        while lead < nrows and table.rows[lead].header:
            lead += 1
        for r in range(lead, nrows):
            table.rows[r].header = False
        before, after = self.caption(tbl, depth)
        return before + [table] + after


def _in_parentheses(blocks: list, cf: ir.CharFmt) -> list:
    """The inline content of a note that sits inside a note, its paragraphs (and table cells) joined, in parentheses."""
    parts: list[list] = []

    def collect(items: list) -> None:
        for b in items:
            if isinstance(b, ir.Table):
                for row in b.rows:
                    for cell in row.cells:
                        collect(cell.blocks)
                continue
            inl = [i for i in b.inlines if not isinstance(i, (ir.NoteRef, ir.CommentStart, ir.CommentEnd))]
            if inl and isinstance(inl[0], ir.Text):  # the space 한글 leaves after the note mark
                inl[0] = ir.Text(inl[0].text.lstrip(" "), inl[0].fmt)
            if any(not isinstance(i, ir.Text) or i.text for i in inl):
                parts.append(inl)

    collect(blocks)
    if not parts:
        return []
    out: list = [ir.Text("(", cf)]
    for n, inl in enumerate(parts):
        out += [ir.Text(" ", cf)] * bool(n) + inl
    return out + [ir.Text(")", cf)]


def _column_widths(raw: list, ncols: int) -> list[int]:
    widths: list[int | None] = [None] * ncols
    for _r, col, _rs, cs, w, _t in raw:
        if cs == 1 and col < ncols and w > 0 and widths[col] is None:
            widths[col] = w
    # spanned cells give the rest: distribute what is left of a span over its unknown columns
    for _ in range(3):
        for _r, col, _rs, cs, w, _t in raw:
            if cs > 1 and w > 0 and col + cs <= ncols:
                known = sum(x or 0 for x in widths[col:col + cs])
                unknown = [i for i in range(col, col + cs) if widths[i] is None]
                if unknown and w > known:
                    share = (w - known) // len(unknown)
                    for i in unknown:
                        widths[i] = share
    return [x if x else 2000 for x in widths]


def _link_target(command: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(command):
        c = command[i]
        if c == "\\" and i + 1 < len(command):
            out.append(command[i + 1])
            i += 2
            continue
        if c == ";":
            break
        out.append(c)
        i += 1
    target = "".join(out)
    return target[:-2] if target.endswith("|-") else target


def read(data: bytes) -> ir.Doc:
    """The model of an HWPX (or HWP 5.0) document."""
    from .safe import read_zip

    package = hwpx_bytes(data)
    try:
        files = read_zip(package)
    except OfficeError:
        raise
    if "Contents/header.xml" not in files:
        raise OfficeError("not an HWPX package: no Contents/header.xml")
    doc = ir.Doc()
    r = _Reader(files, doc)
    r.read_manifest()
    r.read_styles()
    names = sorted((n for n in files if re.fullmatch(r"Contents/section\d+\.xml", n)),
                   key=lambda n: int(re.findall(r"\d+", n)[0]))
    for i, name in enumerate(names):
        root = parse_xml(files[name], name)
        r.tracked = drop_deleted(root) or r.tracked
        doc.sections.append(r.section(root, i == 0))
    if not doc.sections:
        doc.sections.append(ir.Section())
    if r.open_memos:  # a memo whose end is nowhere to be found: close it at the end of the document
        ends = [ir.CommentEnd(n) for n in r.open_memos.values()]
        doc.sections[-1].blocks.append(ir.Paragraph(doc.default_style, ir.ParaFmt(), ends))
    if r.tracked:
        doc.warn(TRACKED_WARNING)
    if r.nested_notes:
        doc.warn(f"각주·미주 안의 각주·미주 {r.nested_notes}개는 바깥 각주·미주의 글에 괄호로 넣었습니다")
    for what, n in r.skipped.items():
        doc.warn(f"{what} {n}개는 내보내지 않았습니다")
    return doc
