"""HWPX document ⇄ editor model.

Paragraph elements and controls are referenced by key. Saving rewrites the
runs of paragraphs whose own content changed (controls are the original
elements, moved into the new runs) and the paragraph lists that changed;
every other element and part stays as it was.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import copy

from ..hwpx import namespaces as ns
from ..hwpx.editor import _CHAR_PR_ORDER, _LANG_ATTRS, HwpxFile, _to_et
from ..hwpx.header import Bullet, Font, Numbering, ParaHead
from .common import (
    BORDER_TYPES, LANGS, EditError, Registry, check_heading_refs, check_unique_keys, line_list, merged_items,
    new_definitions, new_shapes, shallow, field_guide, field_change,
)

HP = "{%s}" % ns.HP
HH = "{%s}" % ns.HH
HC = "{%s}" % ns.HC
HP10 = "{%s}" % ns.HP10 if hasattr(ns, "HP10") else None

CHAR_OF_ELEMENT = {"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": " ", "hyphen": "­"}
ELEMENT_OF_CHAR = {v: k for k, v in CHAR_OF_ELEMENT.items()}
CTRL_KINDS = {"colPr": "cold", "header": "header", "footer": "footer", "footNote": "footnote", "endNote": "endnote",
              "autoNum": "autoNum", "newNum": "newNum", "pageNum": "pageNum", "pageHiding": "pageHiding",
              "pageNumCtrl": "pageOddEven", "fieldBegin": "fieldBegin", "fieldEnd": "fieldEnd",
              "bookmark": "bookmark", "indexmark": "indexMark", "hiddenComment": "comment"}
OBJECT_KINDS = {"tbl": "table", "pic": "picture", "equation": "equation", "ole": "ole", "rect": "shape",
                "line": "shape", "ellipse": "shape", "arc": "shape", "polygon": "shape", "curve": "shape",
                "connectLine": "shape", "container": "shape", "textart": "shape", "compose": "compose",
                "dutmal": "dutmal", "chart": "ole", "video": "ole", "btn": "shape", "radioBtn": "shape",
                "checkBtn": "shape", "comboBox": "shape", "edit": "shape", "listBox": "shape", "scrollBar": "shape"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _int(value: str | None, default: int = 0) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        try:
            return int(float(value))  # type: ignore[arg-type]
        except ValueError:
            return default


def _color(value: str | None) -> str | None:
    if not value or value.lower() == "none" or not value.startswith("#") or len(value) < 7:
        return None
    return value[:7].upper()


def _width_mm(value: str | None) -> float:
    try:
        return float((value or "0.12").split()[0])
    except ValueError:
        return 0.12


def _fill_brush(brush: ET.Element | None) -> dict | None:
    """hc:fillBrush → {"color", "alpha", "gradient", "image"} (only what is present)."""
    if brush is None:
        return None
    out: dict = {}
    win = brush.find(HC + "winBrush")
    if win is not None and _color(win.get("faceColor")):
        out["color"] = _color(win.get("faceColor"))
        if _int(win.get("alpha")):
            out["alpha"] = _int(win.get("alpha"))
    grad = brush.find(HC + "gradation")
    if grad is not None:
        colors = [c for c in (_color(e.get("value")) for e in grad.findall(HC + "color")) if c]
        if colors:
            out["gradient"] = {"type": grad.get("type", "LINEAR"), "angle": _int(grad.get("angle")),
                               "cx": _int(grad.get("centerX"), 50), "cy": _int(grad.get("centerY"), 50),
                               "colors": colors}
    img_brush = brush.find(HC + "imgBrush")
    if img_brush is not None:
        img = img_brush.find(HC + "img")
        if img is not None and img.get("binaryItemIDRef"):
            out["image"] = {"src": img.get("binaryItemIDRef"), "mode": img_brush.get("mode", "TOTAL")}
    return out or None


def _matrix(el: ET.Element) -> list[float]:
    def f(k: str, d: float) -> float:
        try:
            return float(el.get(k, d))
        except ValueError:
            return d
    return [f("e1", 1), f("e2", 0), f("e3", 0), f("e4", 0), f("e5", 1), f("e6", 0)]


def mat_mul(a: list[float], b: list[float]) -> list[float]:
    """a·b for 2×3 affine matrices [a b c; d e f] (x' = a·x + b·y + c)."""
    return [a[0] * b[0] + a[1] * b[3], a[0] * b[1] + a[1] * b[4], a[0] * b[2] + a[1] * b[5] + a[2],
            a[3] * b[0] + a[4] * b[3], a[3] * b[1] + a[4] * b[4], a[3] * b[2] + a[4] * b[5] + a[5]]


SHAPE_TAGS = {"rect", "ellipse", "line", "polygon", "curve", "arc", "container", "pic", "textart", "connectLine",
              "ole", "equation"}


def _branch(parent: ET.Element, tag: str) -> tuple[ET.Element | None, int]:
    """``tag`` inside ``parent``, preferring the HwpUnitChar case of an hp:switch.

    Returns the element and the divisor that turns its values into HWPUNIT
    (the legacy default branch and a bare element hold doubled values).
    """
    for switch in parent.findall(HP + "switch"):
        for case in switch.findall(HP + "case"):
            el = case.find(HH + tag)
            if el is not None:
                return el, 1
        default = switch.find(HP + "default")
        if default is not None and default.find(HH + tag) is not None:
            return default.find(HH + tag), 2
    el = parent.find(HH + tag)
    return el, 2


class HwpxAdapter:
    format = "hwpx"

    def __init__(self, file: HwpxFile) -> None:
        self.file = file
        self.reg = Registry("x")
        self.baseline: dict[str, dict] = {}
        self.markers: set[str] = set()
        self.split: dict[str, ET.Element] = {}  # key of a child of a multi-child hp:ctrl -> that hp:ctrl
        self.created: dict[str, str] = {}  # editor "tmp" id → key of the paragraph made for it

    # -- header --

    def _ref(self, tag: str) -> list[ET.Element]:
        ref_list = self.file._header().ref_list
        container = ref_list.find(HH + tag)
        return list(container) if container is not None else []

    def _fonts(self) -> dict[str, dict[int, str]]:
        out: dict[str, dict[int, str]] = {}
        for face in self._ref("fontfaces"):
            lang = face.get("lang", "").lower()
            out[lang] = {_int(f.get("id")): f.get("face", "") for f in face.findall(HH + "font")}
        return out

    def char_shapes(self) -> list[dict]:
        fonts = self._fonts()
        shapes = {}
        for cp in self._ref("charProperties"):
            def per_lang(tag: str, default: int) -> list[int]:
                el = cp.find(HH + tag)
                return [_int(el.get(lang), default) if el is not None else default for lang in LANGS]

            refs = per_lang("fontRef", 0)
            underline = cp.find(HH + "underline")
            strike = cp.find(HH + "strikeout")
            outline = cp.find(HH + "outline")
            shadow = cp.find(HH + "shadow")
            cid = _int(cp.get("id"))
            shapes[cid] = {
                "id": cid,
                "faces": [fonts.get(lang, {}).get(refs[k], "") for k, lang in enumerate(LANGS)],
                "size": _int(cp.get("height"), 1000), "ratio": per_lang("ratio", 100),
                "spacing": per_lang("spacing", 0), "relSize": per_lang("relSz", 100), "offset": per_lang("offset", 0),
                "italic": cp.find(HH + "italic") is not None, "bold": cp.find(HH + "bold") is not None,
                "underline": underline.get("type", "NONE") if underline is not None else "NONE",
                "underlineColor": _color(underline.get("color")) if underline is not None else "#000000",
                "outline": outline is not None and outline.get("type", "NONE") != "NONE",
                "shadow": shadow is not None and shadow.get("type", "NONE") != "NONE",
                "emboss": cp.find(HH + "emboss") is not None, "engrave": cp.find(HH + "engrave") is not None,
                "sup": cp.find(HH + "supscript") is not None, "sub": cp.find(HH + "subscript") is not None,
                "strike": strike is not None and strike.get("shape", "NONE") not in ("NONE", "3D"),
                "strikeColor": _color(strike.get("color")) if strike is not None else "#000000",
                "color": _color(cp.get("textColor")) or "#000000", "shade": _color(cp.get("shadeColor")),
                "underlineShape": underline.get("shape", "SOLID") if underline is not None else "SOLID",
                "strikeShape": strike.get("shape", "SOLID") if strike is not None else "SOLID",
                "borderFill": _int(cp.get("borderFillIDRef")),
            }
        # ids missing from the document are shown as the first shape ("gap": not a real id)
        return [shapes[k] if k in shapes else next(iter(shapes.values())) | {"id": k, "gap": True}
                for k in range(max(shapes) + 1)] if shapes else []

    def para_shapes(self) -> list[dict]:
        shapes = {}
        for pp in self._ref("paraProperties"):
            align = pp.find(HH + "align")
            heading, _ = _branch(pp, "heading")
            brk = pp.find(HH + "breakSetting")
            border = pp.find(HH + "border")
            margin, div = _branch(pp, "margin")
            spacing, sdiv = _branch(pp, "lineSpacing")

            def m(tag: str) -> int:
                el = margin.find(HC + tag) if margin is not None else None
                return _int(el.get("value")) // div if el is not None else 0

            line_type = spacing.get("type", "PERCENT") if spacing is not None else "PERCENT"
            line_value = _int(spacing.get("value"), 160) if spacing is not None else 160
            if line_type != "PERCENT":
                line_value //= sdiv
            pid = _int(pp.get("id"))
            shapes[pid] = {
                "id": pid, "align": align.get("horizontal", "JUSTIFY") if align is not None else "JUSTIFY",
                "left": m("left"), "right": m("right"), "indent": m("intent"), "before": m("prev"), "after": m("next"),
                "lineType": line_type, "lineValue": line_value,
                "heading": {"type": heading.get("type", "NONE") if heading is not None else "NONE",
                            "id": _int(heading.get("idRef")) if heading is not None else 0,
                            "level": _int(heading.get("level")) if heading is not None else 0},
                "breakLatin": brk.get("breakLatinWord", "KEEP_WORD") if brk is not None else "KEEP_WORD",
                "breakNonLatin": brk.get("breakNonLatinWord", "KEEP_WORD") if brk is not None else "KEEP_WORD",
                "widowOrphan": brk is not None and brk.get("widowOrphan") == "1",
                "keepWithNext": brk is not None and brk.get("keepWithNext") == "1",
                "keepLines": brk is not None and brk.get("keepLines") == "1",
                "pageBreakBefore": brk is not None and brk.get("pageBreakBefore") == "1",
                "tabDef": _int(pp.get("tabPrIDRef")),
                "borderFill": _int(border.get("borderFillIDRef")) if border is not None else 0,
            }
        if not shapes:
            return []
        return [shapes[k] if k in shapes else shapes[min(shapes)] | {"id": k, "gap": True}
                for k in range(max(shapes) + 1)]

    def border_fills(self) -> dict[int, dict]:
        out = {}
        for bf in self._ref("borderFills"):
            sides = {}
            for side in ("left", "right", "top", "bottom", "diagonal"):
                el = bf.find(HH + side + "Border") if side != "diagonal" else bf.find(HH + "diagonal")
                kind = el.get("type", "NONE") if el is not None else "NONE"
                sides[side] = {"type": kind if kind in BORDER_TYPES else "SOLID",
                               "width": _width_mm(el.get("width")) if el is not None else 0.12,
                               "color": _color(el.get("color")) if el is not None else "#000000"}
            brush = _fill_brush(bf.find(HC + "fillBrush")) or {}
            entry = {"id": _int(bf.get("id")), "sides": sides, "fill": brush.get("color")}
            if brush.get("gradient"):
                entry["gradient"] = brush["gradient"]
            if brush.get("image"):
                entry["image"] = brush["image"]
            out[_int(bf.get("id"))] = entry
        return out

    def numberings(self) -> dict[int, dict]:
        out = {}
        for num in self._ref("numberings"):
            levels = []
            for head in num.findall(HH + "paraHead"):
                levels.append({"level": _int(head.get("level"), len(levels) + 1), "start": _int(head.get("start"), 1),
                               "align": head.get("align", "LEFT"), "numFormat": head.get("numFormat", "DIGIT"),
                               "format": head.text or "", "textOffset": _int(head.get("textOffset"), 50),
                               "textOffsetPercent": head.get("textOffsetType", "PERCENT") == "PERCENT",
                               "charShape": None if head.get("charPrIDRef") in (None, "4294967295")
                               else _int(head.get("charPrIDRef"))})
            levels.sort(key=lambda h: h["level"])
            out[_int(num.get("id"))] = {"id": _int(num.get("id")), "start": _int(num.get("start"), 1),
                                         "levels": levels}
        return out

    def bullets(self) -> dict[int, dict]:
        return {_int(b.get("id")): {"id": _int(b.get("id")), "char": b.get("char", "●")} for b in self._ref("bullets")}

    def styles(self) -> list[dict]:
        out = []
        for st in self._ref("styles"):
            out.append({"id": _int(st.get("id")), "name": st.get("name", ""), "engName": st.get("engName", ""),
                        "type": st.get("type", "PARA"), "next": _int(st.get("nextStyleIDRef")),
                        "paraShape": _int(st.get("paraPrIDRef")), "charShape": _int(st.get("charPrIDRef"))})
        return out

    # -- export --

    def export(self) -> dict:
        self.baseline = {}
        model = {"format": "hwpx", "charShapes": self.char_shapes(), "paraShapes": self.para_shapes(),
                 "borderFills": self.border_fills(), "numberings": self.numberings(), "bullets": self.bullets(),
                 "styles": self.styles(), "sections": []}
        for section in self.file.sections:
            root = section.root
            paragraphs = [self._paragraph(p) for p in root.findall(HP + "p")]
            model["sections"].append(self._section(root, paragraphs))
        return model

    @staticmethod
    def _section(root: ET.Element, paragraphs: list[dict]) -> dict:
        sec = {"page": {"width": 59528, "height": 84188, "landscape": False, "left": 8504, "right": 8504,
                        "top": 5668, "bottom": 4252, "header": 4252, "footer": 4252, "gutter": 0},
               "tabStop": 8000, "outline": 1, "pageStart": 0, "paragraphs": paragraphs}
        sec_pr = root.find(f"{HP}p/{HP}run/{HP}secPr")
        if sec_pr is None:
            sec_pr = root.find(f".//{HP}secPr")
        if sec_pr is not None:
            sec["tabStop"] = _int(sec_pr.get("tabStop"), 8000) or 8000
            sec["outline"] = _int(sec_pr.get("outlineShapeIDRef"), 1)
            start = sec_pr.find(HP + "startNum")
            if start is not None:
                sec["pageStart"] = _int(start.get("page"))
            borders = {}
            for pbf in sec_pr.findall(HP + "pageBorderFill"):
                off = pbf.find(HP + "offset")
                borders[pbf.get("type", "BOTH")] = {
                    "borderFill": _int(pbf.get("borderFillIDRef"), 1), "textBorder": pbf.get("textBorder", "PAPER"),
                    "headerInside": pbf.get("headerInside") == "1", "footerInside": pbf.get("footerInside") == "1",
                    "fillArea": pbf.get("fillArea", "PAPER"),
                    "offset": [_int(off.get(k), 1417) if off is not None else 1417 for k in ("left", "right", "top", "bottom")]}
            if borders:
                sec["pageBorder"] = borders
            page = sec_pr.find(HP + "pagePr")
            if page is not None:
                margin = page.find(HP + "margin")
                g = (lambda k, d: _int(margin.get(k), d)) if margin is not None else (lambda k, d: d)
                sec["page"] = {"width": _int(page.get("width"), 59528), "height": _int(page.get("height"), 84188),
                               "landscape": page.get("landscape") == "NARROWLY",
                               "left": g("left", 8504), "right": g("right", 8504), "top": g("top", 5668),
                               "bottom": g("bottom", 4252), "header": g("header", 4252),
                               "footer": g("footer", 4252), "gutter": g("gutter", 0)}
        return sec

    def _paragraph(self, p: ET.Element) -> dict:
        key = self.reg.key(p)
        items: list[dict] = []
        ecs = 0
        for run in p.findall(HP + "run"):
            cs = _int(run.get("charPrIDRef"))
            ecs = cs
            for child in run:
                name = _local(child.tag)
                if name == "t":
                    if child.text:
                        items.append({"t": child.text, "cs": cs})
                    for sub in child:
                        sub_name = _local(sub.tag)
                        if sub_name in CHAR_OF_ELEMENT:
                            items.append({"t": CHAR_OF_ELEMENT[sub_name], "cs": cs})
                        else:
                            mkey = self.reg.key(sub)
                            self.markers.add(mkey)
                            items.append({"c": mkey, "cs": cs, "kind": "marker", "name": sub_name})
                        if sub.tail:
                            items.append({"t": sub.tail, "cs": cs})
                elif name == "ctrl" and len(child) > 1:
                    for inner in list(child):  # each child of the hp:ctrl is its own item
                        items.append(self._control(child, cs, inner))
                else:
                    items.append(self._control(child, cs))
        paragraph = {"key": key, "ps": _int(p.get("paraPrIDRef")), "st": _int(p.get("styleIDRef")),
                     "pageBreak": p.get("pageBreak") == "1", "columnBreak": p.get("columnBreak") == "1",
                     "ecs": ecs, "items": merged_items(items)}
        self.baseline[key] = shallow(paragraph)
        cache = p.find(HP + "linesegarray")
        if cache is not None and len(cache):
            # text positions count like HWP 5.0: a tab or any control takes 8
            offsets: dict[int, int] = {}
            wpos = moff = 0
            for it in items:
                if "c" in it:
                    offsets[wpos] = moff
                    wpos += 8
                    moff += 1
                else:
                    for ch in it["t"]:
                        offsets[wpos] = moff
                        n = 2 if ord(ch) > 0xFFFF else 1
                        wpos += 8 if ch == "\t" else n
                        moff += n
            offsets[wpos] = moff
            segs = [tuple(_int(s.get(k)) for k in ("textpos", "vertpos", "vertsize", "textheight", "baseline",
                                                   "spacing", "horzpos", "horzsize", "flags")) for s in cache]
            lines = line_list(segs, offsets)
            if lines:
                paragraph["lines"] = lines
        return paragraph

    @staticmethod
    def _column_def(cp: ET.Element) -> dict:
        sizes = cp.findall(HP + "colSz")
        same = cp.get("sameSz", "1") == "1" or not sizes
        line = cp.find(HP + "colLine")
        ltype = line.get("type", "NONE") if line is not None else "NONE"
        return {"count": max(_int(cp.get("colCount"), 1), 1), "type": cp.get("type", "NEWSPAPER"),
                "layout": cp.get("layout", "LEFT"), "same": same, "gap": _int(cp.get("sameGap")),
                "widths": [] if same else [_int(c.get("width")) for c in sizes],
                "gaps": [] if same else [_int(c.get("gap")) for c in sizes],
                "line": {"type": ltype, "width": _width_mm(line.get("width")), "color": _color(line.get("color")) or "#000000"}
                if line is not None and ltype != "NONE" else None}

    def _control(self, el: ET.Element, cs: int, only: ET.Element | None = None) -> dict:
        key = self.reg.key(only if only is not None else el)
        if only is not None:
            self.split[key] = el
        name = _local(el.tag)
        item: dict = {"c": key, "cs": cs}
        if name == "secPr":
            item["kind"] = "secd"
            return item
        if name == "ctrl":
            inner = only if only is not None else (el[0] if len(el) else None)
            inner_name = _local(inner.tag) if inner is not None else ""
            kind = CTRL_KINDS.get(inner_name, "other")
            item["kind"] = kind
            if inner is None:
                return item
            if kind == "cold":
                item["cols"] = self._column_def(inner)
            elif kind in ("header", "footer"):
                item["apply"] = inner.get("applyPageType", "BOTH")
                item["lists"] = self._lists(inner)
            elif kind in ("footnote", "endnote"):
                item["number"] = _int(inner.get("number"), 1)
                item["lists"] = self._lists(inner)
            elif kind == "autoNum":
                fmt = inner.find(HP + "autoNumFormat")
                g = (lambda k, d="": fmt.get(k, d)) if fmt is not None else (lambda k, d="": d)
                item.update({"numType": inner.get("numType", "PAGE"), "number": _int(inner.get("num"), 1),
                             "format": g("type", "DIGIT"), "prefix": g("prefixChar"), "suffix": g("suffixChar"),
                             "sup": g("supscript") == "1"})
            elif kind == "pageNum":
                item.update({"pos": inner.get("pos", "BOTTOM_CENTER"), "format": inner.get("formatType", "DIGIT"),
                             "sideChar": inner.get("sideChar", ""), "prefix": "", "suffix": ""})
            elif kind == "fieldBegin":
                item.update({"name": inner.get("name"), "fieldType": inner.get("type", "")})
                if inner.get("type") == "CLICK_HERE":
                    item.update({"dirty": inner.get("dirty") == "1", "guide": field_guide(self._command(inner))})
            return item
        kind = OBJECT_KINDS.get(name, "other")
        item["kind"] = kind
        item.update(self._object_common(el))
        if kind == "table":
            item.update(self._table(el))
        elif kind == "picture":
            img = el.find(HC + "img")
            item["src"] = img.get("binaryItemIDRef") if img is not None else None
        elif kind == "shape":
            lists: list[dict] = []
            item["shape"] = self._shape(el, lists)
            if lists:
                item["lists"] = lists
        cap = el.find(HP + "caption")
        sub = cap.find(HP + "subList") if cap is not None else None
        if sub is not None:
            lists = item.setdefault("lists", [])
            item["caption"] = {"side": cap.get("side", "BOTTOM"), "width": _int(cap.get("width"), 8504),
                               "gap": _int(cap.get("gap"), 850), "list": len(lists)}
            lists.append({"key": self.reg.key(sub), "caption": True, "vAlign": sub.get("vertAlign", "TOP"),
                          "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]})
        return item

    @staticmethod
    def _command(field: ET.Element) -> str:
        for param in field.iter(HP + "stringParam"):
            if param.get("name") == "Command":
                return param.text or ""
        return ""

    def _apply_fields(self, pj: dict) -> bool:
        """Write back ``dirty`` (false -> true only) of the click-here fields in a paragraph."""
        changed = False
        for it in pj["items"]:
            if it.get("kind") != "fieldBegin" or "c" not in it:
                continue
            el = self.reg.get(it["c"])
            field = el if isinstance(el, ET.Element) and el.tag == HP + "fieldBegin" else (
                el.find(HP + "fieldBegin") if isinstance(el, ET.Element) else None)
            if field is None or field.get("type") != "CLICK_HERE":
                if "dirty" in it or "guide" in it:
                    raise EditError(f"{it['c']} is not a click-here field")
                continue
            if field_change(it, field.get("dirty") == "1", field_guide(self._command(field))):
                field.set("dirty", "1")
                changed = True
        return changed

    def _shape(self, el: ET.Element, lists: list[dict]) -> dict:
        """Geometry of a drawing object in its own (original size) coordinates,
        the matrix that maps them into the object's box, line, fill, text."""
        name = _local(el.tag)
        org = el.find(HP + "orgSz")
        cur = el.find(HP + "curSz")
        ow = _int(org.get("width")) if org is not None else 0
        oh = _int(org.get("height")) if org is not None else 0
        if not ow and cur is not None:
            ow, oh = _int(cur.get("width")), _int(cur.get("height"))
        m = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        info = el.find(HP + "renderingInfo")
        if info is not None:
            mats = list(info)
            if mats:
                m = _matrix(mats[0])
                for mat in mats[1:]:
                    m = mat_mul(m, _matrix(mat))
        shape: dict = {"type": name, "orig": [ow, oh], "m": m}
        ls = el.find(HP + "lineShape")
        if ls is not None and ls.get("style", "SOLID") != "NONE" and _int(ls.get("width"), 1) >= 0:
            shape["line"] = {"color": _color(ls.get("color")) or "#000000", "width": _int(ls.get("width"), 33),
                             "style": ls.get("style", "SOLID")}
        fill = _fill_brush(el.find(HC + "fillBrush"))
        if fill:
            shape["fill"] = fill

        def pt(tag: str) -> list[int]:
            e = el.find(HC + tag)
            return [_int(e.get("x")), _int(e.get("y"))] if e is not None else [0, 0]

        if name == "rect":
            xs = [pt(f"pt{k}") for k in range(4)]
            shape["box"] = [min(p[0] for p in xs), min(p[1] for p in xs), max(p[0] for p in xs), max(p[1] for p in xs)]
            if not shape["box"][2] and not shape["box"][3]:
                shape["box"] = [0, 0, ow, oh]
            shape["radius"] = _int(el.get("ratio"))
        elif name in ("ellipse", "arc"):
            c, a1, a2 = pt("center"), pt("ax1"), pt("ax2")
            rx = ((a1[0] - c[0]) ** 2 + (a1[1] - c[1]) ** 2) ** 0.5
            ry = ((a2[0] - c[0]) ** 2 + (a2[1] - c[1]) ** 2) ** 0.5
            shape["ellipse"] = [c[0], c[1], rx or ow / 2, ry or oh / 2] if c != [0, 0] or rx else [ow / 2, oh / 2, ow / 2, oh / 2]
        elif name in ("line", "connectLine"):
            shape["points"] = [pt("startPt"), pt("endPt")]
        elif name == "polygon":
            shape["points"] = [[_int(e.get("x")), _int(e.get("y"))] for e in el.findall(HC + "pt")]
            shape["closed"] = True
        elif name == "curve":
            points: list[list[int]] = []
            for seg in el.findall(HP + "seg"):
                if not points:
                    points.append([_int(seg.get("x1")), _int(seg.get("y1"))])
                points.append([_int(seg.get("x2")), _int(seg.get("y2"))])
            shape["points"] = points
        elif name == "container":
            shape["children"] = [self._shape(c, lists) for c in el if _local(c.tag) in SHAPE_TAGS]
        elif name == "pic":
            img = el.find(HC + "img")
            shape["src"] = img.get("binaryItemIDRef") if img is not None else None
        dt = el.find(HP + "drawText")
        sub = dt.find(HP + "subList") if dt is not None else None
        if sub is not None:
            tm = dt.find(HP + "textMargin")
            shape["text"] = {"list": len(lists),
                             "margin": [_int(tm.get(k)) if tm is not None else 283 for k in ("left", "right", "top", "bottom")]}
            lists.append({"key": self.reg.key(sub), "vAlign": sub.get("vertAlign", "TOP"),
                          "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]})
        return shape

    @staticmethod
    def _object_common(el: ET.Element) -> dict:
        sz = el.find(HP + "sz")
        pos = el.find(HP + "pos")
        out = el.find(HP + "outMargin")
        g = (lambda e, k, d="0": e.get(k, d) if e is not None else d)
        width, height = _int(g(sz, "width")), _int(g(sz, "height"))
        if not width:
            cur = el.find(HP + "curSz")
            width, height = _int(g(cur, "width")), _int(g(cur, "height"))
        return {
            "inline": g(pos, "treatAsChar") == "1", "width": width, "height": height,
            "zOrder": _int(el.get("zOrder")),
            "pos": {"vertRelTo": g(pos, "vertRelTo", "PARA"), "vertAlign": g(pos, "vertAlign", "TOP"),
                    "horzRelTo": g(pos, "horzRelTo", "COLUMN"), "horzAlign": g(pos, "horzAlign", "LEFT"),
                    "vertOffset": _int(g(pos, "vertOffset")), "horzOffset": _int(g(pos, "horzOffset")),
                    "flowWithText": g(pos, "flowWithText") == "1",
                    "textWrap": el.get("textWrap", "TOP_AND_BOTTOM")},
            "outMargin": [_int(g(out, k)) for k in ("left", "right", "top", "bottom")],
        }

    def _lists(self, holder: ET.Element) -> list[dict]:
        out = []
        for sub in holder.findall(HP + "subList"):
            entry = {"key": self.reg.key(sub), "vAlign": sub.get("vertAlign", "TOP"),
                     "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]}
            if sub.get("textWidth"):
                entry["width"], entry["height"] = _int(sub.get("textWidth")), _int(sub.get("textHeight"))
            out.append(entry)
        return out

    def _table(self, tbl: ET.Element) -> dict:
        inner = tbl.find(HP + "inMargin")
        cells = []
        for tr in tbl.findall(HP + "tr"):
            for tc in tr.findall(HP + "tc"):
                sub = tc.find(HP + "subList")
                if sub is None:
                    continue
                addr, span, size, margin = (tc.find(HP + k) for k in ("cellAddr", "cellSpan", "cellSz", "cellMargin"))
                g = (lambda e, k, d=0: _int(e.get(k), d) if e is not None else d)
                cells.append({
                    "key": self.reg.key(sub), "row": g(addr, "rowAddr"), "col": g(addr, "colAddr"),
                    "rowSpan": g(span, "rowSpan", 1), "colSpan": g(span, "colSpan", 1),
                    "width": g(size, "width"), "height": g(size, "height"),
                    "margin": [g(margin, k) for k in ("left", "right", "top", "bottom")]
                    if tc.get("hasMargin") == "1" else None,
                    "borderFill": _int(tc.get("borderFillIDRef"), 1), "vAlign": sub.get("vertAlign", "TOP"),
                    "header": tc.get("header") == "1",
                    "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]})
        return {"rows": _int(tbl.get("rowCnt")), "cols": _int(tbl.get("colCnt")),
                "cellSpacing": _int(tbl.get("cellSpacing")),
                "inMargin": [_int(inner.get(k)) if inner is not None else 0 for k in ("left", "right", "top", "bottom")],
                "borderFill": _int(tbl.get("borderFillIDRef"), 1), "pageBreak": tbl.get("pageBreak", "CELL"),
                "repeatHeader": tbl.get("repeatHeader") == "1", "lists": cells}

    # -- binaries --

    def binary(self, key: str) -> tuple[bytes, str]:
        for item in self.file.package.manifest():
            if item.id == key and item.href in self.file.package:
                return self.file.package.read(item.href), item.media_type or "application/octet-stream"
        raise KeyError(key)

    # -- apply --

    def apply(self, model: dict) -> None:
        check_unique_keys(model)
        sections = self.file.sections
        if len(model["sections"]) != len(sections):
            raise EditError("sections cannot be added or removed yet")
        self._add_definitions(model)
        self._add_shapes(model)
        self.char_ids = {_int(cp.get("id")) for cp in self._ref("charProperties")}
        self.para_ids = {_int(pp.get("id")) for pp in self._ref("paraProperties")}
        self.style_ids = {_int(st.get("id")) for st in self._ref("styles")}
        for section, sec in zip(sections, model["sections"]):
            if self._apply_container(section.root, sec["paragraphs"]):
                self.file.package.mark_dirty(section.name)
                self.file._sections_changed = True

    # -- new bullets and numberings --

    def _add_definitions(self, model: dict) -> None:
        header = self.file._header()
        ref = header.ref_list
        ids = {}
        for kind, tag, child in (("numbering", "numberings", "numbering"), ("bullet", "bullets", "bullet")):
            container = ref.find(HH + tag)
            items = container.findall(HH + child) if container is not None else []
            have = {_int(el.get("id")) for el in items}
            added = new_definitions(model.get(tag), max(have, default=0), kind)
            if added and container is None:
                container = ET.Element(HH + tag, {"itemCnt": "0"})
                # refList order: ... tabProperties, numberings, bullets, paraProperties ...
                later = ("bullets", "paraProperties") if tag == "numberings" else ("paraProperties",)
                index = next((i for i, c in enumerate(ref) if c.tag in {HH + t for t in later}), len(ref))
                ref.insert(index, container)
            for d in added:
                if kind == "bullet":
                    el = Bullet(char=d["char"]).to_element(d["id"])
                else:
                    heads = tuple(ParaHead(h["level"], h["numFormat"], h["format"] or None, start=h["start"],
                                           align=h["align"], text_offset_type="PERCENT" if h["textOffsetPercent"] else "HWPUNIT",
                                           text_offset=h["textOffset"], checkable=h["numFormat"].startswith("CIRCLED"))
                                  for h in d["levels"])
                    el = Numbering(start=d["start"], heads=heads).to_element(d["id"])
                container.append(_to_et(el))
                have.add(d["id"])
            if added:
                container.set("itemCnt", str(len(container.findall(HH + child))))
                header._dirty()
            ids[kind] = have
        self._ref_ids = ids

    # -- new character / paragraph shapes --

    def _add_shapes(self, model: dict) -> None:
        header = self.file._header()
        for kind, tag, child in (("char", "charProperties", "charPr"), ("para", "paraProperties", "paraPr")):
            container = header._container(tag)
            by_id = {_int(el.get("id")): el for el in container.findall(HH + child)}
            count = max(by_id) + 1 if by_id else 0
            added = new_shapes(model.get("charShapes" if kind == "char" else "paraShapes"), count, kind)
            if kind == "para":
                check_heading_refs(added, self._ref_ids["numbering"], self._ref_ids["bullet"])
            for new_id, base, changes in added:
                # ids missing from the document were shown as the first shape (see char_shapes)
                el = copy.deepcopy(by_id.get(base, next(iter(by_id.values()))))
                el.set("id", str(new_id))
                if kind == "char":
                    self._set_char(el, changes)
                else:
                    self._set_para(el, changes)
                container.append(el)
                by_id[new_id] = el
            if added:
                container.set("itemCnt", str(len(container.findall(HH + child))))
                header._dirty()

    def _font_id(self, lang: int, face: str) -> int:
        header = self.file._header()
        for fontface in header._container("fontfaces").findall(HH + "fontface"):
            if fontface.get("lang", "").lower() != LANGS[lang]:
                continue
            fonts = fontface.findall(HH + "font")
            for font in fonts:
                if font.get("face") == face:
                    return _int(font.get("id"))
            new_id = max((_int(f.get("id")) for f in fonts), default=-1) + 1
            fontface.append(_to_et(Font(face).to_element(new_id)))
            fontface.set("fontCnt", str(len(fonts) + 1))
            header._dirty()
            return new_id
        raise EditError(f"the document has no {LANGS[lang]} font list")

    def _set_char(self, el: ET.Element, changes: dict) -> None:
        def child(name: str, create: bool = False, attrs: dict | None = None) -> ET.Element | None:
            found = el.find(HH + name)
            if found is None and create:
                found = ET.Element(HH + name, attrs or {})
                rank = _CHAR_PR_ORDER.index(name)
                index = len(el)
                for i, c in enumerate(el):
                    local = _local(c.tag)
                    if local in _CHAR_PR_ORDER and _CHAR_PR_ORDER.index(local) > rank:
                        index = i
                        break
                el.insert(index, found)
            return found

        def flag(name: str, on: bool) -> None:
            if on:
                child(name, create=True)
            elif child(name) is not None:
                el.remove(child(name))

        for key, value in changes.items():
            if key == "size":
                el.set("height", str(value))
            elif key == "color":
                el.set("textColor", value.upper())
            elif key == "shade":
                el.set("shadeColor", value.upper() if value else "none")
            elif key in ("bold", "italic"):
                flag(key, value)
            elif key == "sup":
                flag("supscript", value)
            elif key == "sub":
                flag("subscript", value)
            elif key in ("underline", "underlineColor"):
                u = child("underline", create=True, attrs={"type": "NONE", "shape": "SOLID", "color": "#000000"})
                if key == "underline":
                    u.set("type", value)
                    u.attrib.setdefault("shape", "SOLID")
                else:
                    u.set("color", value.upper())
            elif key in ("strike", "strikeColor"):
                st = child("strikeout", create=True, attrs={"shape": "NONE", "color": "#000000"})
                if key == "strike":
                    st.set("shape", "SOLID" if value else "NONE")
                else:
                    st.set("color", value.upper())
            elif key in ("ratio", "spacing"):
                holder = child(key, create=True)
                for attr, v in zip(_LANG_ATTRS, value):
                    holder.set(attr, str(v))
            elif key == "faces":
                ref = child("fontRef", create=True)
                for k, (attr, face) in enumerate(zip(_LANG_ATTRS, value)):
                    ref.set(attr, str(self._font_id(k, face)))

    @staticmethod
    def _set_para(el: ET.Element, changes: dict) -> None:
        # inside hp:switch the HwpUnitChar case holds HWPUNIT, the default branch
        # (and a bare element) doubled values
        cases = {id(x) for case in el.iter(HP + "case") for x in case.iter()}
        if "align" in changes:
            align = el.find(HH + "align")
            if align is None:
                align = ET.Element(HH + "align", {"horizontal": "JUSTIFY", "vertical": "BASELINE"})
                el.insert(0, align)
            align.set("horizontal", changes["align"])
        if "heading" in changes:
            h = changes["heading"]
            headings = list(el.iter(HH + "heading"))
            if not headings:
                at = 1 if el.find(HH + "align") is not None else 0
                el.insert(at, ET.Element(HH + "heading", {"type": "NONE", "idRef": "0", "level": "0"}))
                headings = [el.find(HH + "heading")]
            for heading in headings:
                heading.set("type", h["type"])
                heading.set("idRef", str(h["id"]))
                heading.set("level", str(h["level"]))
        names = {"left": "left", "right": "right", "indent": "intent", "before": "prev", "after": "next"}
        for margin in el.iter(HH + "margin"):
            factor = 1 if id(margin) in cases else 2
            for key, local in names.items():
                if key in changes:
                    item = margin.find(HC + local)
                    if item is None:
                        item = ET.SubElement(margin, HC + local, {"value": "0", "unit": "HWPUNIT"})
                    item.set("value", str(changes[key] * factor))
        if "lineType" in changes or "lineValue" in changes:
            for spacing in el.iter(HH + "lineSpacing"):
                kind = changes.get("lineType", spacing.get("type", "PERCENT"))
                factor = 1 if id(spacing) in cases or kind == "PERCENT" else 2
                spacing.set("type", kind)
                if "lineValue" in changes:
                    spacing.set("value", str(changes["lineValue"] * factor))

    def _apply_container(self, container: ET.Element, paragraphs: list[dict]) -> bool:
        if not paragraphs:
            raise EditError("a paragraph list needs at least one paragraph")
        old = [c for c in container if c.tag == HP + "p"]
        new = []
        changed = False
        for pj in paragraphs:
            el = self.reg.get(pj["key"]) if pj.get("key") else None
            if el is not None and (not isinstance(el, ET.Element) or el.tag != HP + "p"):
                raise EditError(f"{pj['key']} is not a paragraph")
            if el is None:
                template = old[0] if old else None
                el = ET.Element(HP + "p", {"id": "0", "paraPrIDRef": "0", "styleIDRef": "0", "pageBreak": "0",
                                           "columnBreak": "0", "merged": "0"})
                if template is not None and template.get("merged") is None:
                    del el.attrib["merged"]
                self._rebuild(el, pj)
                if pj.get("tmp"):
                    self.created[str(pj["tmp"])] = self.reg.key(el)
                changed = True
            elif shallow(pj) != self.baseline.get(pj["key"]):
                self._rebuild(el, pj)
                changed = True
            changed |= self._apply_fields(pj)
            if self._apply_nested(pj):
                for cache in el.findall(HP + "linesegarray"):
                    el.remove(cache)
                changed = True
            new.append(el)
        if [id(e) for e in new] != [id(e) for e in old]:
            children = list(container)
            at = children.index(old[0]) if old else len(children)
            for e in old:
                container.remove(e)
            for k, e in enumerate(new):
                container.insert(at + k, e)
            changed = True
        return changed

    def _apply_nested(self, pj: dict) -> bool:
        changed = False
        for it in pj["items"]:
            for lst in it.get("lists", ()) if "c" in it else ():
                sub = self.reg.get(lst["key"])
                if not isinstance(sub, ET.Element) or sub.tag != HP + "subList":
                    raise EditError(f"{lst['key']} is not a paragraph list")
                changed |= self._apply_container(sub, lst["paragraphs"])
        return changed

    def _rebuild(self, p: ET.Element, pj: dict) -> None:
        for name, ids in (("ps", self.para_ids), ("st", self.style_ids)):
            if pj.get(name, 0) not in ids:
                raise EditError(f"unknown {'paragraph shape' if name == 'ps' else 'style'} {pj.get(name)!r}")
        p.set("paraPrIDRef", str(pj.get("ps", 0)))
        p.set("styleIDRef", str(pj.get("st", 0)))
        p.set("pageBreak", "1" if pj.get("pageBreak") else "0")
        p.set("columnBreak", "1" if pj.get("columnBreak") else "0")
        children = list(p)
        firsts = [k for k, c in enumerate(children) if c.tag in (HP + "run", HP + "linesegarray")]
        at = firsts[0] if firsts else len(children)
        for c in children:
            if c.tag in (HP + "run", HP + "linesegarray"):
                p.remove(c)
        runs = self._runs(pj)
        for k, run in enumerate(runs):
            p.insert(at + k, run)

    def _check_cs(self, cs: object) -> str:
        if not isinstance(cs, int) or cs not in self.char_ids:
            raise EditError(f"unknown character shape {cs!r}")
        return str(cs)

    def _runs(self, pj: dict) -> list[ET.Element]:
        runs: list[ET.Element] = []
        state: dict = {"run": None, "t": None, "last": None}

        def new_run(cs: str) -> None:
            state["run"] = ET.Element(HP + "run", {"charPrIDRef": cs})
            runs.append(state["run"])
            state["t"] = state["last"] = None

        def ensure_t() -> ET.Element:
            if state["t"] is None:
                state["t"] = ET.SubElement(state["run"], HP + "t")
                state["last"] = None
            return state["t"]

        def add_text(text: str) -> None:
            t = ensure_t()
            last = state["last"]
            if last is None:
                t.text = (t.text or "") + text
            else:
                last.tail = (last.tail or "") + text

        def add_child(el: ET.Element) -> None:
            t = ensure_t()
            el.tail = None
            t.append(el)
            state["last"] = el

        for it in pj["items"]:
            cs = self._check_cs(it["cs"])
            if state["run"] is None or state["run"].get("charPrIDRef") != cs:
                new_run(cs)
            if "t" in it:
                buf = []
                for ch in it["t"]:
                    name = ELEMENT_OF_CHAR.get(ch)
                    if name is None:
                        if ord(ch) >= 32:
                            buf.append(ch)
                        continue
                    if buf:
                        add_text("".join(buf))
                        buf = []
                    add_child(ET.Element(HP + name))
                if buf:
                    add_text("".join(buf))
            else:
                el = self.reg.get(it["c"])
                if not isinstance(el, ET.Element):
                    raise EditError(f"unknown control {it['c']!r}")
                if it["c"] in self.markers:
                    add_child(el)
                elif it["c"] in self.split:
                    old = self.split[it["c"]]
                    wrap = ET.Element(old.tag, dict(old.attrib))
                    wrap.append(el)
                    state["run"].append(wrap)
                    state["t"] = state["last"] = None
                else:
                    el.tail = None
                    state["run"].append(el)
                    state["t"] = state["last"] = None
        ecs = self._check_cs(pj.get("ecs", 0))
        if state["run"] is None or state["run"].get("charPrIDRef") != ecs:
            new_run(ecs)
        return runs

    # -- saving --

    def to_bytes(self) -> bytes:
        return self.file.to_bytes()


__all__ = ["HwpxAdapter"]
