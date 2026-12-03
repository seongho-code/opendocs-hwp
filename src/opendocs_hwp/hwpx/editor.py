"""Read and edit existing HWPX documents.

    doc = HwpxFile.open("양식.hwpx")
    print(doc.text)
    doc.replace_text("{{이름}}", "홍길동")
    doc.fields["날짜"] = "2026-12-02"           # 누름틀
    doc.tables[0].cell(1, 2).text = "완료"
    doc.sections[0].add_paragraph("추가 문단", bold=True)
    doc.save("결과.hwpx")

Everything the editor does not touch is kept as 한글 wrote it: other ZIP
entries byte for byte, and inside an edited XML part every element and
attribute we did not change (see :mod:`.xmltree`). An edited paragraph loses
its cached line layout (``hp:linesegarray``), as do the paragraphs that
contain it, so 한글 lays them out again; it does the same for files written
by :class:`~opendocs_hwp.HwpxDocument`, which never have that cache.
"""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from collections.abc import Iterator, MutableMapping
from dataclasses import replace as dc_replace
from os import PathLike
from pathlib import Path
from typing import BinaryIO

from . import namespaces as ns
from .archive import HwpxPackage
from .header import BorderFill, Font, WinBrush
from .package import PREVIEW_TEXT_LIMIT, preview_text
from .picture import HWPUNIT_PER_PIXEL_96DPI, PictureNode, image_info
from .section import PageSetup, ParagraphNode, RunNode, WriteContext
from .table import CellNode, TableNode
from .xmlwriter import Element, format_attr

HP = "{%s}" % ns.HP
HH = "{%s}" % ns.HH
HC = "{%s}" % ns.HC
HS = "{%s}" % ns.HS

_PREFIX_URI = dict(ns.ROOT_PREFIXES)

#: Inline elements inside ``hp:t`` that stand for a character.
_TEXT_CHARS = {"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": " ", "hyphen": "-"}
#: Stands for a control or object between pieces of text; never matched.
_OBJECT = "￼"

_ALIGN = {"left": "LEFT", "right": "RIGHT", "center": "CENTER", "justify": "JUSTIFY",
          "distribute": "DISTRIBUTE", "distribute_space": "DISTRIBUTE_SPACE"}
_CHAR_KEYS = {"bold", "italic", "underline", "strikeout", "size", "color", "font", "superscript", "subscript"}
_PARA_KEYS = {"align", "line_spacing", "indent", "margin_left", "margin_right", "space_before", "space_after"}

# Child order of hh:charPr (as 한글 writes it).
_CHAR_PR_ORDER = ["fontRef", "ratio", "spacing", "relSz", "offset", "italic", "bold", "underline", "strikeout",
                  "outline", "shadow", "emboss", "engrave", "supscript", "subscript"]
_LANG_ATTRS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
_LANGS = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")


def _local(tag: object) -> str:
    return tag.split("}", 1)[1] if isinstance(tag, str) and "}" in tag else str(tag)


def _int(value: str | None, default: int = 0) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


def _to_et(element: Element) -> ET.Element:
    """Convert a writer :class:`Element` (``hp:tag`` names) to ElementTree."""

    def qname(name: str) -> str:
        if ":" in name:
            prefix, local = name.split(":", 1)
            return "{%s}%s" % (_PREFIX_URI[prefix], local)
        return name

    out = ET.Element(qname(element.tag), {qname(k): format_attr(v) for k, v in element.attrs.items() if v is not None})
    last: ET.Element | None = None
    for child in element.children:
        if isinstance(child, Element):
            last = _to_et(child)
            out.append(last)
        elif last is None:
            out.text = (out.text or "") + str(child)
        else:
            last.tail = (last.tail or "") + str(child)
    return out


# ---------------------------------------------------------------------------
# Text units: the characters of a paragraph mapped to the XML that holds them
# ---------------------------------------------------------------------------


class _Unit:
    """One character of paragraph text (or an object / zero-width marker).

    ``t`` is the ``hp:t`` holding it (None for objects between texts), ``ch``
    the character ("" for markers such as track-change ranges), ``el`` the
    inline element for tabs, line breaks and markers, and ``obj`` the run
    child (control, table, ...) for objects.
    """

    __slots__ = ("t", "ch", "el", "obj", "deleted")

    def __init__(self, t: ET.Element | None, ch: str, el: ET.Element | None = None, obj: ET.Element | None = None):
        self.t, self.ch, self.el, self.obj = t, ch, el, obj
        self.deleted = False  # inside a tracked deletion (hp:deleteBegin ... hp:deleteEnd)


def _t_units(t: ET.Element) -> list[_Unit]:
    units = [_Unit(t, c) for c in (t.text or "")]
    for child in t:
        units.append(_Unit(t, _TEXT_CHARS.get(_local(child.tag), ""), child))
        units.extend(_Unit(t, c) for c in (child.tail or ""))
    return units


def _paragraph_units(p: ET.Element) -> list[_Unit]:
    units: list[_Unit] = []
    for run in p.findall(HP + "run"):
        for child in run:
            if child.tag == HP + "t":
                units.extend(_t_units(child))
            else:
                units.append(_Unit(None, _OBJECT, obj=child))
    # A deletion may continue from an earlier paragraph (an end without a begin: everything before it is
    # deleted) or into a later one (a begin without an end: everything after it); only these marks are seen.
    deleting = 0
    for k, unit in enumerate(units):
        name = _local(unit.el.tag) if unit.el is not None else ""
        if name == "deleteBegin":
            deleting += 1
        elif name == "deleteEnd":
            if deleting == 0:
                for earlier in units[:k]:
                    earlier.deleted = True
            deleting = max(deleting - 1, 0)
        unit.deleted = unit.deleted or deleting > 0
    return units


def _new_units(t: ET.Element, text: str) -> list[_Unit]:
    units = []
    for c in text.replace("\r\n", "\n").replace("\r", "\n"):
        if c == "\t":
            units.append(_Unit(t, c, ET.Element(HP + "tab")))
        elif c == "\n":
            units.append(_Unit(t, c, ET.Element(HP + "lineBreak")))
        else:
            units.append(_Unit(t, c))
    return units


def _rebuild_t(t: ET.Element, units: list[_Unit]) -> None:
    for child in list(t):
        t.remove(child)
    t.text = None
    buf: list[str] = []
    last: ET.Element | None = None

    def flush() -> None:
        value = "".join(buf) or None
        if last is None:
            t.text = value
        else:
            last.tail = value
        buf.clear()

    for unit in units:
        if unit.el is None:
            buf.append(unit.ch)
        else:
            flush()
            unit.el.tail = None
            t.append(unit.el)
            last = unit.el
    flush()


def _replace_span(units: list[_Unit], start: int, end: int, text: str, target: ET.Element) -> None:
    """Replace the characters of ``units[start:end]`` by ``text``, written into ``target``.

    Zero-width markers inside the span are kept; objects are never inside a span.
    """
    per_t: dict[ET.Element, list[_Unit]] = {}
    inserted = False
    for k, unit in enumerate(units):
        if unit.t is None:
            continue
        bucket = per_t.setdefault(unit.t, [])
        if not inserted and k >= start and unit.t is target:
            bucket.extend(_new_units(target, text))
            inserted = True
        if start <= k < end and unit.ch:
            continue
        bucket.append(unit)
    if not inserted:
        per_t.setdefault(target, []).extend(_new_units(target, text))
    for t, bucket in per_t.items():
        _rebuild_t(t, bucket)


# ---------------------------------------------------------------------------
# Header editing (new character / paragraph shapes, border fills, fonts)
# ---------------------------------------------------------------------------


class _HeaderEditor:
    def __init__(self, file: "HwpxFile") -> None:
        self._file = file
        self.name = file.package.header_name()
        self.part = file.package.xml(self.name)
        self.ref_list = self.part.root.find(HH + "refList")
        if self.ref_list is None:
            raise ValueError("header.xml has no hh:refList")

    def _container(self, tag: str) -> ET.Element:
        found = self.ref_list.find(HH + tag)
        if found is None:
            raise ValueError(f"header.xml has no hh:{tag}")
        return found

    def _dirty(self) -> None:
        self._file.package.mark_dirty(self.name)

    # -- lookup --

    def styles(self) -> list[ET.Element]:
        return self._container("styles").findall(HH + "style")

    def style(self, key: str | int) -> ET.Element:
        for style in self.styles():
            if isinstance(key, int) and _int(style.get("id"), -1) == key:
                return style
            if isinstance(key, str) and key in (style.get("name"), style.get("engName")):
                return style
        raise KeyError(f"no style named {key!r}")

    def char_pr(self, char_pr_id: int) -> ET.Element:
        for el in self._container("charProperties").findall(HH + "charPr"):
            if _int(el.get("id"), -1) == char_pr_id:
                return el
        raise KeyError(f"charPr {char_pr_id} does not exist")

    def para_pr(self, para_pr_id: int) -> ET.Element:
        for el in self._container("paraProperties").findall(HH + "paraPr"):
            if _int(el.get("id"), -1) == para_pr_id:
                return el
        raise KeyError(f"paraPr {para_pr_id} does not exist")

    # -- adding with de-duplication --

    def _add(self, container_tag: str, element: ET.Element, *, first_id: int = 0) -> int:
        container = self._container(container_tag)
        items = list(container)

        def signature(el: ET.Element) -> bytes:
            clone = copy.copy(el)
            clone.attrib = {k: v for k, v in el.attrib.items() if k != "id"}
            return ET.tostring(clone)

        wanted = signature(element)
        for item in items:
            if signature(item) == wanted:
                return _int(item.get("id"))
        new_id = max((_int(i.get("id"), first_id - 1) for i in items), default=first_id - 1) + 1
        attrs = {"id": str(new_id), **{k: v for k, v in element.attrib.items() if k != "id"}}
        element.attrib.clear()
        element.attrib.update(attrs)
        container.append(element)
        container.set("itemCnt", str(len(container)))
        self._dirty()
        return new_id

    def ensure_font(self, face: str) -> int:
        """Index of ``face`` in every language list (added where missing)."""
        fontfaces = self._container("fontfaces")
        indexes = set()
        for fontface in fontfaces.findall(HH + "fontface"):
            fonts = fontface.findall(HH + "font")
            for font in fonts:
                if font.get("face") == face:
                    indexes.add(_int(font.get("id")))
                    break
            else:
                new_id = len(fonts)
                fontface.append(_to_et(Font(face).to_element(new_id)))
                fontface.set("fontCnt", str(new_id + 1))
                indexes.add(new_id)
                self._dirty()
        if len(indexes) != 1:
            # Different positions per language: point each language separately.
            raise ValueError(f"font {face!r} has different ids per language; set it in 한글 instead")
        return indexes.pop()

    def derive_char_pr(self, base_id: int, fmt: dict) -> int:
        if not fmt:
            return base_id
        el = copy.deepcopy(self.char_pr(base_id))

        def child(name: str) -> ET.Element | None:
            return el.find(HH + name)

        def set_flag(name: str, on: bool) -> None:
            existing = child(name)
            if on and existing is None:
                rank = _CHAR_PR_ORDER.index(name)
                index = len(el)
                for i, c in enumerate(el):
                    local = _local(c.tag)
                    if local in _CHAR_PR_ORDER and _CHAR_PR_ORDER.index(local) > rank:
                        index = i
                        break
                el.insert(index, ET.Element(HH + name))
            elif not on and existing is not None:
                el.remove(existing)

        for key, value in fmt.items():
            if key == "size":
                size = float(value)
                if not 1 <= size <= 4096:
                    raise ValueError(f"font size out of range: {size}")
                el.set("height", str(round(size * 100)))
            elif key == "color":
                el.set("textColor", _check_color(value))
            elif key in ("bold", "italic"):
                set_flag(key, bool(value))
            elif key in ("superscript", "subscript"):
                set_flag("supscript" if key == "superscript" else "subscript", bool(value))
            elif key == "underline":
                set_flag("underline", True)
                u = child("underline")
                u.set("type", "BOTTOM" if value else "NONE")
                u.attrib.setdefault("shape", "SOLID")
                u.attrib.setdefault("color", "#000000")
            elif key == "strikeout":
                set_flag("strikeout", True)
                s = child("strikeout")
                s.set("shape", "SOLID" if value else "NONE")
                s.attrib.setdefault("color", "#000000")
            elif key == "font":
                index = str(self.ensure_font(str(value)))
                ref = child("fontRef")
                for attr in _LANG_ATTRS:
                    ref.set(attr, index)
        return self._add("charProperties", el)

    def derive_para_pr(self, base_id: int, fmt: dict) -> int:
        if not fmt:
            return base_id
        el = copy.deepcopy(self.para_pr(base_id))
        if "align" in fmt:
            key = str(fmt["align"]).lower()
            if key not in _ALIGN:
                raise ValueError(f"align must be one of {sorted(_ALIGN)}, got {fmt['align']!r}")
            align = el.find(HH + "align")
            if align is None:
                align = ET.Element(HH + "align", {"horizontal": "LEFT", "vertical": "BASELINE"})
                el.insert(0, align)
            align.set("horizontal", _ALIGN[key])
        margin_keys = {"indent": "intent", "margin_left": "left", "margin_right": "right",
                       "space_before": "prev", "space_after": "next"}
        for margin in el.iter(HH + "margin"):
            # Inside hp:switch, the fallback (hp:default) branch holds doubled
            # values, as 한글 writes them.
            in_default = any(margin in list(d) for d in el.iter(HP + "default"))
            for key, local in margin_keys.items():
                if key in fmt:
                    value = int(fmt[key]) * (2 if in_default else 1)
                    item = margin.find(HC + local)
                    if item is not None:
                        item.set("value", str(value))
        if "line_spacing" in fmt:
            for spacing in el.iter(HH + "lineSpacing"):
                spacing.set("type", "PERCENT")
                spacing.set("value", str(int(fmt["line_spacing"])))
        return self._add("paraProperties", el)

    def add_border_fill(self, border_fill: BorderFill) -> int:
        return self._add("borderFills", _to_et(border_fill.to_element(0)), first_id=1)

    def border_fill(self, border_fill_id: int) -> ET.Element:
        for el in self._container("borderFills").findall(HH + "borderFill"):
            if _int(el.get("id"), -1) == border_fill_id:
                return el
        raise KeyError(f"borderFill {border_fill_id} does not exist")

    def with_background(self, border_fill_id: int, color: str | None) -> int:
        el = copy.deepcopy(self.border_fill(border_fill_id))
        for old in el.findall(HC + "fillBrush"):
            el.remove(old)
        if color:
            brush = WinBrush(face_color=_check_color(color), hatch_color="#999999", alpha=0)
            el.append(_to_et(brush.to_element()))  # hc:fillBrush/hc:winBrush
        return self._add("borderFills", el, first_id=1)


def _check_color(value: object) -> str:
    text = str(value)
    if len(text) != 7 or not text.startswith("#") or any(c not in "0123456789abcdefABCDEF" for c in text[1:]):
        raise ValueError(f"color must look like '#RRGGBB', got {value!r}")
    return text.upper()


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


class Run:
    def __init__(self, element: ET.Element) -> None:
        self.element = element

    @property
    def char_pr_id(self) -> int:
        return _int(self.element.get("charPrIDRef"))

    @property
    def text(self) -> str:
        return "".join(u.ch for t in self.element.findall(HP + "t") for u in _t_units(t))  # deleted text too


class Paragraph:
    """A ``hp:p`` anywhere in a section (body, cell, note, header...)."""

    def __init__(self, section: "Section", element: ET.Element) -> None:
        self.section = section
        self.element = element

    def __repr__(self) -> str:
        return f"<Paragraph {self.text[:30]!r}>"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Paragraph) and other.element is self.element

    def __hash__(self) -> int:
        return id(self.element)

    # -- reading --

    @property
    def text(self) -> str:
        """The paragraph text as it reads with every tracked change accepted: text inside a tracked deletion
        (``hp:deleteBegin`` ... ``hp:deleteEnd``) is left out, tracked insertions are included. See
        :attr:`text_with_deleted`. Setting the text replaces everything, marks and deleted text included."""
        return "".join(u.ch for u in _paragraph_units(self.element) if u.t is not None and not u.deleted)

    @property
    def text_with_deleted(self) -> str:
        """The text including what tracked changes mark as deleted."""
        return "".join(u.ch for u in _paragraph_units(self.element) if u.t is not None)

    @property
    def runs(self) -> list[Run]:
        return [Run(r) for r in self.element.findall(HP + "run")]

    @property
    def style_name(self) -> str:
        style = self.section.file._header().style(_int(self.element.get("styleIDRef")))
        return style.get("name", "")

    @property
    def tables(self) -> list["Table"]:
        return [Table(self.section, t) for run in self.element.findall(HP + "run") for t in run.findall(HP + "tbl")]

    # -- editing --

    @text.setter
    def text(self, value: str) -> None:
        runs = self.element.findall(HP + "run")
        texts = [t for run in runs for t in run.findall(HP + "t")]
        target = next((t for t in texts if t.text or len(t)), texts[0] if texts else None)
        if target is None and runs and len(runs[-1]) == 0:
            target = ET.SubElement(runs[-1], HP + "t")  # an empty paragraph's bare run
        elif target is None:
            char_pr = runs[-1].get("charPrIDRef", "0") if runs else "0"
            run = ET.Element(HP + "run", {"charPrIDRef": char_pr})
            target = ET.SubElement(run, HP + "t")
            self.element.insert(list(self.element).index(runs[-1]) + 1 if runs else 0, run)
        # Drop all text (markers included) and write the new text into the target.
        for t in texts:
            _rebuild_t(t, [])
        _rebuild_t(target, _new_units(target, str(value)))
        self.section._changed(self.element)

    def replace(self, old: str, new: str, count: int | None = None) -> int:
        """Replace ``old`` by ``new`` in this paragraph, across runs.

        A match may span runs with different formatting; the new text takes the
        formatting of the run where the match starts. Matches never span a
        control or object (table, note, field boundary...). Returns the count.
        """
        if not old:
            raise ValueError("old must not be empty")
        units = _paragraph_units(self.element)
        full = "".join(u.ch for u in units)
        matches = []
        pos = full.find(old)
        while pos >= 0 and (count is None or len(matches) < count):
            matches.append(pos)
            pos = full.find(old, pos + len(old))
        if not matches:
            return 0
        for start in reversed(matches):
            units = _paragraph_units(self.element)
            first, last = _span(units, start, start + len(old))
            _replace_span(units, first, last, new, units[first].t)
        self.section._changed(self.element)
        return len(matches)

    def add_run(self, text: str, **char_format) -> Run:
        """Append text with its own character shape (based on the last run's)."""
        unknown = set(char_format) - _CHAR_KEYS
        if unknown:
            raise TypeError(f"unknown character option(s): {', '.join(sorted(unknown))}")
        runs = self.element.findall(HP + "run")
        base = _int(runs[-1].get("charPrIDRef")) if runs else 0
        char_pr = self.section.file._header().derive_char_pr(base, char_format)
        run = ET.Element(HP + "run", {"charPrIDRef": str(char_pr)})
        t = ET.SubElement(run, HP + "t")
        _rebuild_t(t, _new_units(t, text))
        index = list(self.element).index(runs[-1]) + 1 if runs else 0
        self.element.insert(index, run)
        self.section._changed(self.element)
        return Run(run)

    def delete(self) -> None:
        parent = self.section._parent(self.element)
        if self.element.find(f"{HP}run/{HP}secPr") is not None:
            raise ValueError("the first paragraph of a section holds the section settings and cannot be deleted")
        siblings = parent.findall(HP + "p")
        if len(siblings) == 1:
            raise ValueError("a paragraph list must keep at least one paragraph; set its text to '' instead")
        parent.remove(self.element)
        self.section._changed(parent)


def _span(units: list[_Unit], start: int, end: int) -> tuple[int, int]:
    """Unit indices covering characters ``start``..``end`` of the joined text."""
    pos = 0
    first = last = None
    for k, unit in enumerate(units):
        if unit.ch:
            if pos == start and first is None:
                first = k
            pos += len(unit.ch)
            if pos == end:
                last = k + 1
                break
    if first is None or last is None:
        raise RuntimeError("text span not found")
    return first, last


class Cell:
    def __init__(self, table: "Table", element: ET.Element) -> None:
        self.table = table
        self.element = element

    @property
    def row(self) -> int:
        return _int(self.element.find(HP + "cellAddr").get("rowAddr"))

    @property
    def col(self) -> int:
        return _int(self.element.find(HP + "cellAddr").get("colAddr"))

    @property
    def row_span(self) -> int:
        span = self.element.find(HP + "cellSpan")
        return _int(span.get("rowSpan"), 1) if span is not None else 1

    @property
    def col_span(self) -> int:
        span = self.element.find(HP + "cellSpan")
        return _int(span.get("colSpan"), 1) if span is not None else 1

    @property
    def paragraphs(self) -> list[Paragraph]:
        sub = self.element.find(HP + "subList")
        return [Paragraph(self.table.section, p) for p in sub.findall(HP + "p")] if sub is not None else []

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs)

    @text.setter
    def text(self, value: str) -> None:
        """Set the cell text; each line becomes a paragraph shaped like the first one."""
        sub = self.element.find(HP + "subList")
        paragraphs = sub.findall(HP + "p")
        first = paragraphs[0]
        for extra in paragraphs[1:]:
            sub.remove(extra)
        lines = str(value).replace("\r\n", "\n").split("\n")
        Paragraph(self.table.section, first).text = lines[0]
        template_run = next((r for r in first.findall(HP + "run") if r.find(HP + "t") is not None), None)
        char_pr = template_run.get("charPrIDRef", "0") if template_run is not None else "0"
        for line in lines[1:]:
            p = ET.SubElement(sub, HP + "p", _paragraph_attrs(first))
            run = ET.SubElement(p, HP + "run", {"charPrIDRef": char_pr})
            t = ET.SubElement(run, HP + "t")
            _rebuild_t(t, _new_units(t, line))
        self.table.section._changed(first)

    @property
    def background(self) -> str | None:
        header = self.table.section.file._header()
        el = header.border_fill(_int(self.element.get("borderFillIDRef")))
        brush = el.find(f"{HC}fillBrush/{HC}winBrush")
        return brush.get("faceColor") if brush is not None else None

    @background.setter
    def background(self, color: str | None) -> None:
        header = self.table.section.file._header()
        new_id = header.with_background(_int(self.element.get("borderFillIDRef")), color)
        self.element.set("borderFillIDRef", str(new_id))
        self.table.section._changed(self.element)


def _reset_cell(tc: ET.Element) -> None:
    """Leave one empty paragraph (shaped like the first) in a copied cell.

    Objects in the copied cell (pictures, nested tables, notes) are dropped so
    that their ids are not duplicated.
    """
    sub = tc.find(HP + "subList")
    paragraphs = sub.findall(HP + "p")
    first = paragraphs[0]
    for extra in paragraphs[1:]:
        sub.remove(extra)
    runs = first.findall(HP + "run")
    text_run = next((r for r in runs if r.find(HP + "t") is not None), runs[0] if runs else None)
    char_pr = text_run.get("charPrIDRef", "0") if text_run is not None else "0"
    for child in list(first):
        first.remove(child)
    ET.SubElement(first, HP + "run", {"charPrIDRef": char_pr})


def _paragraph_attrs(template: ET.Element) -> dict[str, str]:
    return {
        "id": "0",
        "paraPrIDRef": template.get("paraPrIDRef", "0"),
        "styleIDRef": template.get("styleIDRef", "0"),
        "pageBreak": "0",
        "columnBreak": "0",
        "merged": "0",
    }


class Table:
    def __init__(self, section: "Section", element: ET.Element) -> None:
        self.section = section
        self.element = element

    def __repr__(self) -> str:
        return f"<Table {self.rows}x{self.cols}>"

    @property
    def rows(self) -> int:
        return _int(self.element.get("rowCnt"))

    @property
    def cols(self) -> int:
        return _int(self.element.get("colCnt"))

    @property
    def cells(self) -> list[Cell]:
        return [Cell(self, tc) for tr in self.element.findall(HP + "tr") for tc in tr.findall(HP + "tc")]

    def cell(self, row: int, col: int) -> Cell:
        """The cell covering grid position (row, col); merged cells answer for all their positions."""
        if not (0 <= row < self.rows and 0 <= col < self.cols):
            raise IndexError(f"cell ({row}, {col}) is outside the {self.rows}x{self.cols} table")
        for cell in self.cells:
            if cell.row <= row < cell.row + cell.row_span and cell.col <= col < cell.col + cell.col_span:
                return cell
        raise KeyError(f"no cell covers ({row}, {col})")

    def to_list(self) -> list[list[str]]:
        """Cell texts as rows; positions covered by a merged cell repeat its text."""
        return [[self.cell(r, c).text for c in range(self.cols)] for r in range(self.rows)]

    def add_row(self, values: list[object] | None = None) -> list[Cell]:
        """Append a row shaped like the last one (cell sizes, borders, shapes).

        Only possible when no merged cell reaches into the last row.
        """
        trs = self.element.findall(HP + "tr")
        last_row = self.rows - 1
        last = trs[-1]
        for cell in self.cells:
            spans_into_last = cell.row < last_row < cell.row + cell.row_span
            if spans_into_last or (cell.row == last_row and cell.row_span > 1):
                raise ValueError("the last row has merged cells; add rows in 한글 for this table")
        new_tr = copy.deepcopy(last)
        cells = []
        for tc in new_tr.findall(HP + "tc"):
            tc.find(HP + "cellAddr").set("rowAddr", str(last_row + 1))
            tc.set("header", "0")
            _reset_cell(tc)
            cells.append(Cell(self, tc))
        index = list(self.element).index(last) + 1
        self.element.insert(index, new_tr)
        self.element.set("rowCnt", str(self.rows + 1))
        sz = self.element.find(HP + "sz")
        if sz is not None and cells:
            row_height = _int(cells[0].element.find(HP + "cellSz").get("height"))
            sz.set("height", str(_int(sz.get("height")) + row_height))
        for i, cell in enumerate(cells):
            value = values[i] if values is not None and i < len(values) else ""
            cell.text = "" if value is None else str(value)
        self.section._changed(self.element)
        return cells


class Section:
    def __init__(self, file: "HwpxFile", name: str) -> None:
        self.file = file
        self.name = name

    def __repr__(self) -> str:
        return f"<Section {self.name}>"

    @property
    def root(self) -> ET.Element:
        return self.file.package.xml(self.name).root

    @property
    def paragraphs(self) -> list[Paragraph]:
        """Top-level paragraphs of the body."""
        return [Paragraph(self, p) for p in self.root.findall(HP + "p")]

    def iter_paragraphs(self) -> Iterator[Paragraph]:
        """Every paragraph in document order, including those in tables, notes, headers..."""
        for p in self.root.iter(HP + "p"):
            yield Paragraph(self, p)

    @property
    def tables(self) -> list[Table]:
        return [Table(self, t) for t in self.root.iter(HP + "tbl")]

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.iter_paragraphs())

    @property
    def page(self) -> PageSetup:
        page_pr = self.root.find(f".//{HP}secPr/{HP}pagePr")
        if page_pr is None:
            return PageSetup()
        margin = page_pr.find(HP + "margin")
        m = (lambda key, default: _int(margin.get(key), default)) if margin is not None else (lambda k, d: d)
        base = PageSetup()
        return PageSetup(
            width=_int(page_pr.get("width"), base.width),
            height=_int(page_pr.get("height"), base.height),
            landscape=page_pr.get("landscape") == "NARROWLY",
            margin_left=m("left", base.margin_left),
            margin_right=m("right", base.margin_right),
            margin_top=m("top", base.margin_top),
            margin_bottom=m("bottom", base.margin_bottom),
            margin_header=m("header", base.margin_header),
            margin_footer=m("footer", base.margin_footer),
            margin_gutter=m("gutter", 0),
        )

    # -- adding content -----------------------------------------------------

    def add_paragraph(
        self, text: str = "", *, style: str | int | None = None, after: Paragraph | None = None, **options
    ) -> Paragraph:
        """Insert a paragraph after ``after`` (default: at the end of the body).

        Without ``style`` the new paragraph copies the shape of the paragraph
        it follows, so text added to a template looks like its neighbours.
        Options are the character options of :meth:`Paragraph.add_run` plus
        ``align``, ``line_spacing``, ``indent``, ``margin_left``,
        ``margin_right``, ``space_before`` and ``space_after``.
        """
        para_fmt = {k: v for k, v in options.items() if k in _PARA_KEYS}
        char_fmt = {k: v for k, v in options.items() if k not in _PARA_KEYS}
        unknown = set(char_fmt) - _CHAR_KEYS
        if unknown:
            raise TypeError(f"unknown option(s): {', '.join(sorted(unknown))}")
        para_pr, style_id, char_pr = self._shape_for(style, after)
        header = self.file._header()
        p = ET.Element(HP + "p", {
            "id": "0",
            "paraPrIDRef": str(header.derive_para_pr(para_pr, para_fmt)),
            "styleIDRef": str(style_id),
            "pageBreak": "0",
            "columnBreak": "0",
            "merged": "0",
        })
        run = ET.SubElement(p, HP + "run", {"charPrIDRef": str(header.derive_char_pr(char_pr, char_fmt))})
        if text:
            t = ET.SubElement(run, HP + "t")
            _rebuild_t(t, _new_units(t, text))
        self._insert(p, after)
        return Paragraph(self, p)

    def add_table(
        self,
        rows: int,
        cols: int,
        *,
        data: list[list[object]] | None = None,
        col_widths: list[int] | None = None,
        width: int | None = None,
        header_rows: int = 0,
        border_color: str = "#000000",
        align: str | None = None,
        after: Paragraph | None = None,
    ) -> Table:
        """Insert a new table (in its own paragraph) built like :meth:`HwpxDocument.add_table`."""
        if rows < 1 or cols < 1:
            raise ValueError("a table needs at least one row and one column")
        page = self.page
        if col_widths is not None:
            if len(col_widths) != cols:
                raise ValueError(f"col_widths has {len(col_widths)} entries for {cols} columns")
            widths = [int(w) for w in col_widths]
        else:
            total = int(width) if width is not None else page.text_width
            widths = [total // cols] * cols
            widths[-1] += total - sum(widths)
        header = self.file._header()
        border_id = header.add_border_fill(BorderFill.box(color=_check_color(border_color)))
        body = header.style(0)  # 바탕글 for the cell text
        cell_para = ParagraphNode(_int(body.get("paraPrIDRef")), 0, _int(body.get("charPrIDRef")))
        body_height = (page.width if page.landscape else page.height) - page.margin_top - page.margin_bottom
        table = TableNode(widths, rows, border_fill_id=border_id, treat_as_char=rows * 1900 < body_height,
                          repeat_header=header_rows > 0)
        for r in range(rows):
            for c in range(cols):
                value = data[r][c] if data is not None and r < len(data) and c < len(data[r]) else ""
                text = "" if value is None else str(value)
                paragraphs = []
                for line in text.split("\n"):
                    node = dc_replace(cell_para, runs=[RunNode(cell_para.char_pr_id, [line] if line else [])])
                    paragraphs.append(node)
                table.cells[(r, c)] = CellNode(r, c, widths[c], border_fill_id=border_id, header=r < header_rows,
                                               paragraphs=paragraphs)
        p = self._object_paragraph(table, after, {"align": align} if align else {})
        return Table(self, p.element.find(f"{HP}run/{HP}tbl"))

    def add_picture(
        self,
        image: bytes | str | PathLike,
        *,
        width: int | None = None,
        height: int | None = None,
        align: str | None = None,
        after: Paragraph | None = None,
    ) -> Paragraph:
        """Insert a picture (treated as a character) in its own paragraph."""
        data = bytes(image) if isinstance(image, (bytes, bytearray)) else Path(image).read_bytes()
        info = image_info(data)
        native_w = max(1, info.width_px * HWPUNIT_PER_PIXEL_96DPI)
        native_h = max(1, info.height_px * HWPUNIT_PER_PIXEL_96DPI)
        if width is None and height is None:
            width, height = native_w, native_h
            limit = self.page.text_width
            if width > limit:
                width, height = limit, round(native_h * limit / native_w)
        elif width is None:
            width = round(native_w * int(height) / native_h)
        elif height is None:
            height = round(native_h * int(width) / native_w)
        item_id = self.file._add_binary(data, info.format, info.media_type)
        node = PictureNode(item_id, int(width), int(height), native_w, native_h)
        return self._object_paragraph(node, after, {"align": align} if align else {})

    # -- internals ----------------------------------------------------------

    def _shape_for(self, style: str | int | None, after: Paragraph | None) -> tuple[int, int, int]:
        header = self.file._header()
        if style is not None:
            st = header.style(style)
            if st.get("type", "PARA") != "PARA":
                raise ValueError(f"style {st.get('name')!r} is a character style")
            return _int(st.get("paraPrIDRef")), _int(st.get("id")), _int(st.get("charPrIDRef"))
        reference = after.element if after is not None else (self.root.findall(HP + "p") or [None])[-1]
        if reference is None:
            st = header.style(0)
            return _int(st.get("paraPrIDRef")), 0, _int(st.get("charPrIDRef"))
        text_runs = [r for r in reference.findall(HP + "run") if (r.findtext(HP + "t") or "")]
        if text_runs:
            char_pr = _int(text_runs[-1].get("charPrIDRef"))
        else:
            # An empty paragraph's shape is invisible (often left over from a
            # guide text or a deleted heading): use its style's shape instead.
            try:
                char_pr = _int(header.style(_int(reference.get("styleIDRef"))).get("charPrIDRef"))
            except KeyError:
                runs = reference.findall(HP + "run")
                char_pr = _int(runs[-1].get("charPrIDRef")) if runs else 0
        return _int(reference.get("paraPrIDRef")), _int(reference.get("styleIDRef")), char_pr

    def _object_paragraph(self, node, after: Paragraph | None, para_fmt: dict) -> Paragraph:
        para_pr, style_id, char_pr = self._shape_for(None, after)
        header = self.file._header()
        heading = header.para_pr(para_pr).find(HH + "heading")
        if heading is not None and heading.get("type", "NONE") != "NONE":
            # The neighbour is a list item or an outline heading; the object
            # paragraph must not get a number, so start from 바탕글.
            body = header.style(0)
            para_pr, style_id = _int(body.get("paraPrIDRef")), 0
        para_pr = header.derive_para_pr(para_pr, para_fmt)
        paragraph = ParagraphNode(para_pr, style_id, char_pr, runs=[RunNode(char_pr, [node])])
        element = _to_et(paragraph.to_element(self.file._context()))
        self._insert(element, after)
        return Paragraph(self, element)

    def _insert(self, p: ET.Element, after: Paragraph | None) -> None:
        if after is None:
            self.root.append(p)
            self._changed(p)
            return
        parent = self._parent(after.element)
        parent.insert(list(parent).index(after.element) + 1, p)
        self._changed(p)

    def _parent(self, element: ET.Element) -> ET.Element:
        for parent in self.root.iter():
            for child in parent:
                if child is element:
                    return parent
        raise ValueError("element is not in this section")

    def _changed(self, element: ET.Element) -> None:
        """Drop stale line layout of ``element``'s paragraph and every paragraph around it."""
        parents = {child: parent for parent in self.root.iter() for child in parent}
        node: ET.Element | None = element
        while node is not None:
            if node.tag == HP + "p":
                for cache in node.findall(HP + "linesegarray"):
                    node.remove(cache)
            node = parents.get(node)
        self.file.package.mark_dirty(self.name)
        self.file._sections_changed = True


class Fields(MutableMapping):
    """누름틀 (click-here fields) by name: ``doc.fields["이름"] = "홍길동"``."""

    def __init__(self, file: "HwpxFile") -> None:
        self._file = file

    def _find(self) -> list[tuple[str, Paragraph, ET.Element]]:
        found = []
        for section in self._file.sections:
            for p in section.root.iter(HP + "p"):
                # Only fields that start in this paragraph itself, not in a
                # table cell or note nested inside it.
                for begin in p.findall(f"{HP}run/{HP}ctrl/{HP}fieldBegin"):
                    if begin.get("type") == "CLICK_HERE" and begin.get("name"):
                        found.append((begin.get("name"), Paragraph(section, p), begin))
        return found

    @staticmethod
    def _span_of(paragraph: Paragraph, begin: ET.Element) -> tuple[list[_Unit], int, int]:
        units = _paragraph_units(paragraph.element)
        begin_id = begin.get("id")
        start = None
        for k, unit in enumerate(units):
            if unit.obj is None:
                continue
            if start is None and any(b is begin for b in unit.obj.iter(HP + "fieldBegin")):
                start = k + 1
            elif start is not None and any(e.get("beginIDRef") == begin_id for e in unit.obj.iter(HP + "fieldEnd")):
                return units, start, k
        raise ValueError(f"field {begin.get('name')!r} spans several paragraphs; edit it in 한글")

    def __getitem__(self, name: str) -> str:
        for field_name, paragraph, begin in self._find():
            if field_name == name:
                units, start, end = self._span_of(paragraph, begin)
                return "".join(u.ch for u in units[start:end] if u.t is not None)
        raise KeyError(name)

    def __setitem__(self, name: str, value: str) -> None:
        """Set every field called ``name`` (한글 allows the same name more than once)."""
        matches = [(p, b) for field_name, p, b in self._find() if field_name == name]
        if not matches:
            raise KeyError(name)
        for paragraph, begin in matches:
            self._set(paragraph, begin, str(value))

    def _set(self, paragraph: Paragraph, begin: ET.Element, value: str) -> None:
        units, start, end = self._span_of(paragraph, begin)
        ctrl = units[start - 1].obj
        begin_run = paragraph.section._parent(ctrl)
        target = next((u.t for u in units[start:end] if u.t is not None), None)
        if target is None:
            # Empty field: put a text element right after the field start.
            target = ET.Element(HP + "t")
            begin_run.insert(list(begin_run).index(ctrl) + 1, target)
            units = _paragraph_units(paragraph.element)
            start = end = next(k for k, u in enumerate(units) if u.obj is ctrl) + 1
        _replace_span(units, start, end, value, target)
        if begin.get("dirty", "0") == "0":
            # The field still held its guide text (안내문), stored with the
            # guide's red shape. Typed content uses the shape around the field.
            target_run = paragraph.section._parent(target)
            if target_run is not begin_run and all(c.tag == HP + "t" for c in target_run):
                target_run.set("charPrIDRef", begin_run.get("charPrIDRef", "0"))
        begin.set("dirty", "1")  # HWP 5.0 field attribute bit 15: content was modified
        paragraph.section._changed(paragraph.element)

    def __delitem__(self, name: str) -> None:
        raise TypeError("fields cannot be deleted here; set the value to '' instead")

    def __iter__(self) -> Iterator[str]:
        seen = []
        for name, _, _ in self._find():
            if name not in seen:
                seen.append(name)
        return iter(seen)

    def __len__(self) -> int:
        return len(list(iter(self)))


class HwpxFile:
    """An existing HWPX document opened for reading and editing."""

    def __init__(self, package: HwpxPackage) -> None:
        self.package = package
        self._header_editor: _HeaderEditor | None = None
        self._ctx: WriteContext | None = None
        self._sections_changed = False

    @classmethod
    def open(cls, source: str | PathLike | bytes | BinaryIO) -> "HwpxFile":
        return cls(HwpxPackage.open(source))

    # -- reading --

    @property
    def sections(self) -> list[Section]:
        return [Section(self, name) for name in self.package.section_names()]

    @property
    def paragraphs(self) -> list[Paragraph]:
        """Top-level body paragraphs of all sections."""
        return [p for s in self.sections for p in s.paragraphs]

    def iter_paragraphs(self) -> Iterator[Paragraph]:
        for section in self.sections:
            yield from section.iter_paragraphs()

    @property
    def tables(self) -> list[Table]:
        return [t for s in self.sections for t in s.tables]

    @property
    def text(self) -> str:
        """All text in document order, one line per paragraph (tables, notes and headers included)."""
        return "\n".join(s.text for s in self.sections)

    @property
    def fields(self) -> Fields:
        return Fields(self)

    @property
    def styles(self) -> list[str]:
        return [s.get("name", "") for s in self._header().styles()]

    # -- editing --

    def replace_text(self, old: str, new: str) -> int:
        """Replace ``old`` everywhere (body, tables, notes, headers). Returns the count."""
        return sum(p.replace(old, new) for p in list(self.iter_paragraphs()) if old in p.text)

    # -- saving --

    def save_distribution(self, path, *, password: str | None = None, no_print: bool = False,
                          no_copy: bool = False) -> None:
        """Write the document as an HWP 5.0 배포용 문서 (converted first; see hwp5/distribution.py)."""
        from pathlib import Path as _Path
        from ..hwp5.distribution import make_distribution
        from ..hwp5.writer import hwpx_to_hwp

        _Path(path).write_bytes(make_distribution(hwpx_to_hwp(self.to_bytes()), password=password,
                                                  no_print=no_print, no_copy=no_copy))

    def to_bytes(self) -> bytes:
        if self._sections_changed and "Preview/PrvText.txt" in self.package:
            lines: list[str] = []
            size = 0
            for p in self.iter_paragraphs():
                line = p.text
                lines.append(line)
                size += len(line) + 2
                if size > PREVIEW_TEXT_LIMIT:  # only the beginning is kept
                    break
            self.package.write("Preview/PrvText.txt", preview_text(lines))
        return self.package.to_bytes()

    def save(self, target: str | PathLike | BinaryIO) -> None:
        data = self.to_bytes()
        if hasattr(target, "write"):
            target.write(data)  # type: ignore[union-attr]
        else:
            Path(target).write_bytes(data)

    # -- internals --

    def _header(self) -> _HeaderEditor:
        if self._header_editor is None:
            self._header_editor = _HeaderEditor(self)
        return self._header_editor

    def _context(self) -> WriteContext:
        """Ids and z-orders for new objects that cannot clash with existing ones."""
        if self._ctx is None:
            max_id = max_z = 0
            for section in self.sections:
                for el in section.root.iter():
                    for key in ("id", "instId", "instid"):
                        max_id = max(max_id, _int(el.get(key)))
                    max_z = max(max_z, _int(el.get("zOrder")))
            ctx = WriteContext()
            ctx._next_id = max(ctx._next_id, max_id + 1)
            ctx._next_z = max_z + 1
            self._ctx = ctx
        return self._ctx

    def _add_binary(self, data: bytes, extension: str, media_type: str, prefix: str = "image") -> str:
        manifest = self.package.manifest()
        for item in manifest:
            if item.href in self.package and self.package.read(item.href) == data:
                return item.id
        used = {m.id for m in manifest}
        n = 1
        while f"{prefix}{n}" in used or f"BinData/{prefix}{n}.{extension}" in self.package:
            n += 1
        item_id = f"{prefix}{n}"
        href = f"BinData/{item_id}.{extension}"
        self.package.write(href, data, compress=extension not in ("png", "jpg", "gif", "mp4", "webm", "mov", "avi", "wmv"))
        self.package.add_manifest_item(item_id, href, media_type)
        return item_id
