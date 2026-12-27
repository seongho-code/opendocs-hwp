"""Edits of an existing chart part in place.

``apply_chart(xml, old, new)`` changes the part so that it describes ``new`` where ``new`` differs from ``old`` (the
model that was read from it). Only the elements of the changed settings are touched; everything else, including the
elements and attributes this program does not know (extensions, 한글's ``ho:hncChartStyle``, ``mc:AlternateContent``,
data in other namespaces), stays as it was and unchanged parts of the file are not even re-serialised. A change of the
chart kind (or of the kind or axis of a series) writes the chart again from the model (``build_chart_xml``): the
formatting the model can say survives, other elements do not.

New elements go where the schema (ISO/IEC 29500-1) puts them relative to the elements that are there, so a part in
the order 한글 writes (``crossAx`` before ``delete`` ...) stays in that order.
"""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET

from . import chart as CH
from .chart import A, A_NS, C, C_NS, _local
from .chart_build import _fmt, _num_or_index, build_chart_xml, link_ext, txpr
from .hwpx import xmltree

_AXIS_ORDER = ["axId", "scaling", "delete", "axPos", "majorGridlines", "minorGridlines", "title", "numFmt", "majorTickMark",
               "minorTickMark", "tickLblPos", "spPr", "txPr", "crossAx", "crosses", "crossesAt", "auto", "lblAlgn", "lblOffset",
               "baseTimeUnit", "majorUnit", "minorUnit", "majorTimeUnit", "minorTimeUnit", "tickLblSkip", "tickMarkSkip",
               "noMultiLvlLbl", "crossBetween", "dispUnits", "extLst"]
# crossBetween / majorUnit order of a valAx: crosses, crossBetween, majorUnit, minorUnit, dispUnits
_VALAX_ORDER = ["axId", "scaling", "delete", "axPos", "majorGridlines", "minorGridlines", "title", "numFmt", "majorTickMark",
                "minorTickMark", "tickLblPos", "spPr", "txPr", "crossAx", "crosses", "crossesAt", "crossBetween", "majorUnit",
                "minorUnit", "dispUnits", "extLst"]
_SER_ORDER = ["idx", "order", "tx", "spPr", "invertIfNegative", "pictureOptions", "marker", "explosion", "dPt", "dLbls",
              "trendline", "errBars", "cat", "xVal", "val", "yVal", "shape", "bubbleSize", "bubble3D", "smooth", "extLst"]
ORDER: dict[str, list[str]] = {
    "chartSpace": ["date1904", "lang", "roundedCorners", "AlternateContent", "style", "clrMapOvr", "pivotSource", "protection",
                   "chart", "spPr", "txPr", "externalData", "printSettings", "userShapes", "extLst"],
    "chart": ["title", "autoTitleDeleted", "pivotFmts", "view3D", "floor", "sideWall", "backWall", "plotArea", "legend",
              "plotVisOnly", "dispBlanksAs", "showDLblsOverMax", "extLst"],
    "plotArea": ["layout", "AREA_GROUPS", "AREA_AXES", "dTable", "spPr", "extLst"],
    "view3D": ["rotX", "hPercent", "rotY", "depthPercent", "rAngAx", "perspective", "extLst"],
    "title": ["tx", "layout", "overlay", "spPr", "txPr", "extLst"],
    "legend": ["legendPos", "legendEntry", "layout", "overlay", "spPr", "txPr", "extLst"],
    "ser": _SER_ORDER,
    "dLbls": ["dLbl", "delete", "numFmt", "spPr", "txPr", "dLblPos", "showLegendKey", "showVal", "showCatName", "showSerName",
              "showPercent", "showBubbleSize", "separator", "showLeaderLines", "leaderLines", "extLst"],
    "scaling": ["logBase", "orientation", "max", "min", "extLst"],
    "catAx": _AXIS_ORDER, "dateAx": _AXIS_ORDER, "serAx": _AXIS_ORDER, "valAx": _VALAX_ORDER,
    "barChart": ["barDir", "grouping", "varyColors", "ser", "dLbls", "gapWidth", "overlap", "serLines", "axId", "extLst"],
    "bar3DChart": ["barDir", "grouping", "varyColors", "ser", "dLbls", "gapWidth", "gapDepth", "shape", "axId", "extLst"],
    "line3DChart": ["grouping", "varyColors", "ser", "dLbls", "dropLines", "gapDepth", "axId", "extLst"],
    "area3DChart": ["grouping", "varyColors", "ser", "dLbls", "dropLines", "gapDepth", "axId", "extLst"],
    "lineChart": ["grouping", "varyColors", "ser", "dLbls", "dropLines", "hiLowLines", "upDownBars", "marker", "smooth", "axId",
                  "extLst"],
    "areaChart": ["grouping", "varyColors", "ser", "dLbls", "dropLines", "axId", "extLst"],
    "pieChart": ["varyColors", "ser", "dLbls", "firstSliceAng", "extLst"],
    "doughnutChart": ["varyColors", "ser", "dLbls", "firstSliceAng", "holeSize", "extLst"],
    "bubbleChart": ["varyColors", "ser", "dLbls", "bubble3D", "bubbleScale", "showNegBubbles", "sizeRepresents", "axId", "extLst"],
    "marker": ["symbol", "size", "spPr", "extLst"],
    "dPt": ["idx", "invertIfNegative", "marker", "bubble3D", "explosion", "spPr", "pictureOptions", "extLst"],
    "spPr": ["xfrm", "custGeom", "prstGeom", "noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill", "ln",
             "effectLst", "effectDag", "scene3d", "sp3d", "extLst"],
    "ln": ["noFill", "solidFill", "gradFill", "pattFill", "prstDash", "custDash", "round", "bevel", "miter", "headEnd",
           "tailEnd", "extLst"],
    "numCache": ["formatCode", "ptCount", "pt", "extLst"], "strCache": ["ptCount", "pt", "extLst"],
}
_FILL_TAGS = ("noFill", "solidFill", "gradFill", "pattFill", "blipFill", "grpFill")
_GROUP_NAMES = set(CH._GROUPS) | CH._SURFACE


class _Tree:
    def __init__(self, data: bytes) -> None:
        self.part = xmltree.parse(data)
        self.root = self.part.root

    def new(self, parent: ET.Element, local: str, ns: str = C_NS, index: int | None = None, **attrs: object) -> ET.Element:
        """A new child; with ``index=None`` it goes where the schema puts it among the children that are there."""
        e = ET.Element("{%s}%s" % (ns, local), {k: str(v) for k, v in attrs.items()})
        self.part.prefix_for(ns)
        if index is None:
            index = insert_index(parent, local)
        parent.insert(index, e)
        return e

    def clone(self, el: ET.Element) -> ET.Element:
        """A deep copy that keeps the namespace declarations written on elements below the root."""
        out = copy.deepcopy(el)
        for a, b in zip(el.iter(), out.iter()):
            if a in self.part.nested_namespaces:
                self.part.nested_namespaces[b] = list(self.part.nested_namespaces[a])
        return out

    def ensure(self, parent: ET.Element, local: str, ns: str = C_NS, **attrs: object) -> ET.Element:
        for c in parent:
            if _local(c.tag) == local and c.tag == "{%s}%s" % (ns, local):
                return c
        return self.new(parent, local, ns, **attrs)


def insert_index(parent: ET.Element, local: str) -> int:
    """Where a new child ``local`` goes: after the last child that precedes it in the schema, else before the first that
    follows it, else at the end."""
    order = ORDER.get(_local(parent.tag))
    if not order or local not in order:
        return len(parent)
    pos = order.index(local)
    after = before = None
    for i, c in enumerate(parent):
        n = _local(c.tag)
        if _local(parent.tag) == "plotArea":
            n = "AREA_GROUPS" if n in _GROUP_NAMES else "AREA_AXES" if n in CH._AXES else n
        p = order.index(n) if n in order else None
        if p is None:
            continue
        if p <= pos:
            after = i
        elif before is None:
            before = i
    if after is not None:
        return after + 1
    return before if before is not None else len(parent)


def _child(parent: ET.Element | None, local: str, ns: str = C_NS) -> ET.Element | None:
    if parent is None:
        return None
    return parent.find("{%s}%s" % (ns, local))


def _remove(parent: ET.Element | None, local: str, ns: str = C_NS) -> None:
    if parent is None:
        return
    for c in parent.findall("{%s}%s" % (ns, local)):
        parent.remove(c)


def _set_val(t: _Tree, parent: ET.Element, local: str, value: object | None) -> None:
    """``<c:local val=value/>`` set, created or (``value is None``) removed."""
    if value is None:
        _remove(parent, local)
        return
    e = _child(parent, local)
    if e is None:
        e = t.new(parent, local)
    e.set("val", str(value))


# -- shapes: fill, line --------------------------------------------------------------------


def _set_fill(t: _Tree, holder: ET.Element, value: str | None) -> None:
    for c in list(holder):
        if c.tag.startswith(A) and _local(c.tag) in _FILL_TAGS:
            holder.remove(c)
    if value is None:
        return
    if value == "none":
        t.new(holder, "noFill", A_NS)
        return
    sf = t.new(holder, "solidFill", A_NS)
    ET.SubElement(sf, A + "srgbClr", {"val": value.lstrip("#").lower()})
    t.part.prefix_for(A_NS)


def _ln(t: _Tree, sp: ET.Element) -> ET.Element:
    return t.ensure(sp, "ln", A_NS)


def _set_ln_width(t: _Tree, sp: ET.Element, width: float | None) -> None:
    ln = _ln(t, sp)
    if width is None:
        ln.attrib.pop("w", None)
    else:
        ln.set("w", str(int(round(width * CH.EMU_PT))))


def _set_dash(t: _Tree, sp: ET.Element, dash: str | None) -> None:
    ln = _ln(t, sp)
    for c in list(ln):
        if _local(c.tag) in ("prstDash", "custDash"):
            ln.remove(c)
    if dash:
        t.new(ln, "prstDash", A_NS, val=dash)


def _sp(t: _Tree, holder: ET.Element) -> ET.Element:
    return t.ensure(holder, "spPr")


def _patch_style(t: _Tree, sp: ET.Element, old: dict, new: dict) -> None:
    """The ``a:spPr`` (``c:spPr``) changed from the style ``old`` to ``new`` (``{fill, line, lineWidth, dash}``)."""
    if old.get("fill") != new.get("fill"):
        _set_fill(t, sp, new.get("fill"))
    if old.get("line") != new.get("line"):
        _set_fill(t, _ln(t, sp), new.get("line"))
    if old.get("lineWidth") != new.get("lineWidth"):
        _set_ln_width(t, sp, new.get("lineWidth"))
    if old.get("dash") != new.get("dash"):
        _set_dash(t, sp, new.get("dash"))


# -- text size -------------------------------------------------------------------------------


def _set_size(t: _Tree, holder: ET.Element, size: float | None, create: bool = True) -> None:
    """The font size of the text of ``holder`` (a title, legend, axis): every run and default of its text properties."""
    found = False
    for e in holder.iter():
        if e.tag in (A + "defRPr", A + "rPr"):
            found = True
            if size is None:
                e.attrib.pop("sz", None)
            else:
                e.set("sz", str(int(round(size * 100))))
    if found or size is None or not create:
        return
    sz = str(int(round(size * 100)))
    tx = _child(holder, "txPr")
    if tx is None:
        tx = ET.fromstring(txpr(size).replace("<c:txPr>", f'<c:txPr xmlns:c="{C_NS}" xmlns:a="{A_NS}">', 1))
        t.part.prefix_for(C_NS)
        t.part.prefix_for(A_NS)
        holder.insert(insert_index(holder, "txPr"), tx)
        return
    p = tx.find(A + "p")
    if p is None:
        p = ET.SubElement(tx, A + "p")
    ppr = p.find(A + "pPr")
    if ppr is None:
        ppr = ET.Element(A + "pPr")
        p.insert(0, ppr)
    ET.SubElement(ppr, A + "defRPr", {"sz": sz})


# -- data ---------------------------------------------------------------------------------------


def _rows(formula: str, n: int) -> str:
    """``Sheet1!$A$2:$A$5`` for ``n`` points: the last row follows the count when the formula is such a range."""
    m = re.fullmatch(r"(.*!\$[A-Z]+\$(\d+):\$[A-Z]+\$)(\d+)", formula)
    if m:
        return f"{m.group(1)}{int(m.group(2)) + n - 1}"
    return formula


def _set_points(t: _Tree, holder: ET.Element, values: list, numeric: bool, formula: str | None = None) -> None:
    """The points of ``c:cat`` / ``c:val`` / ``c:tx`` ...: kept as a reference with its formula when it is one; the cache
    is rewritten, as a number or a string cache as the values need."""
    ref_tag, cache_tag = ("numRef", "numCache") if numeric else ("strRef", "strCache")
    ref = _child(holder, ref_tag)
    if ref is None:
        old_f = None
        for other in ("strRef", "numRef"):
            r = _child(holder, other)
            if r is not None and _child(r, "f") is not None:
                old_f = _child(r, "f").text
        for c in list(holder):
            holder.remove(c)
        ref = t.new(holder, ref_tag)
        f = t.new(ref, "f")
        f.text = formula or old_f or ""
        cache = t.new(ref, cache_tag)
        if numeric:
            t.new(cache, "formatCode").text = "General"
    else:
        cache = _child(ref, cache_tag)
        if cache is None:
            cache = t.new(ref, cache_tag)
            if numeric:
                t.new(cache, "formatCode").text = "General"
        f = _child(ref, "f")
        if f is not None and formula is None and f.text:
            f.text = _rows(f.text, len(values))
        elif f is not None and formula is not None:
            f.text = formula
    for pt in cache.findall(C + "pt"):
        cache.remove(pt)
    count = _child(cache, "ptCount")
    if count is None:
        count = t.new(cache, "ptCount")
    count.set("val", str(len(values)))
    at = list(cache).index(count) + 1
    for i, v in enumerate(values):
        if v is None:
            continue
        pt = ET.Element(C + "pt", {"idx": str(i)})
        ET.SubElement(pt, C + "v").text = v if not numeric else _fmt(v)
        cache.insert(at, pt)
        at += 1


def _set_name(t: _Tree, ser: ET.Element, name: str, k: int, new_series: bool = False) -> None:
    tx = _child(ser, "tx")
    if tx is None:
        tx = t.new(ser, "tx")
    ref = _child(tx, "strRef")
    cache = _child(ref, "strCache") if ref is not None else None
    if cache is not None and _child(cache, "ptCount") is not None:
        if new_series and _child(ref, "f") is not None:
            _child(ref, "f").text = f"Sheet1!${CH_col(k + 1)}$1"
        pt = next((p for p in cache.findall(C + "pt") if p.get("idx") == "0"), None)
        if pt is None:
            pt = ET.Element(C + "pt", {"idx": "0"})
            ET.SubElement(pt, C + "v")
            cache.insert(list(cache).index(_child(cache, "ptCount")) + 1, pt)
        v = _child(pt, "v")
        if v is None:
            v = ET.SubElement(pt, C + "v")
        v.text = name
        _child(cache, "ptCount").set("val", "1")
        return
    for c in list(tx):
        tx.remove(c)
    r = t.new(tx, "strRef")
    t.new(r, "f").text = f"Sheet1!${CH_col(k + 1)}$1"
    c = t.new(r, "strCache")
    t.new(c, "ptCount", val=1)
    p = t.new(c, "pt", idx=0)
    t.new(p, "v").text = name


def CH_col(k: int) -> str:
    return chr(ord("A") + k) if k < 26 else "A" + chr(ord("A") + k - 26)


def _x_text(chart: dict, s: dict) -> list:
    return s.get("xs") or chart["categories"]


# -- series formatting --------------------------------------------------------------------


def _is_lineish(kind: str, style: str) -> bool:
    return kind in ("line", "scatter", "stock") or (kind == "radar" and style != "filled")


def _patch_series_style(t: _Tree, ser: ET.Element, o: dict, n: dict, kind: str, style: str, solid: bool = False) -> None:
    keys = ("color", "line", "lineWidth", "dash")
    if all(o.get(k) == n.get(k) for k in keys):
        return
    sp = _sp(t, ser)
    if _is_lineish(kind, style) and not solid:
        ln = _ln(t, sp)
        if o.get("color") != n.get("color") or (o.get("lineWidth") == 0 and n.get("lineWidth") != 0):
            if n.get("lineWidth") != 0 and not (kind == "stock"):
                _set_fill(t, ln, n.get("color") if n.get("color") not in (None, "none") else None)
            if kind != "stock":
                _marker_color(t, ser, n.get("color"))
        if o.get("lineWidth") != n.get("lineWidth"):
            if n.get("lineWidth") == 0:
                _set_fill(t, ln, "none")
            else:
                _set_ln_width(t, sp, n.get("lineWidth"))
                if o.get("lineWidth") == 0:
                    _set_fill(t, ln, n.get("color") if n.get("color") not in (None, "none") else None)
        if o.get("dash") != n.get("dash"):
            _set_dash(t, sp, n.get("dash"))
    else:
        _patch_style(t, sp, {"fill": o.get("color"), "line": o.get("line"), "lineWidth": o.get("lineWidth"), "dash": o.get("dash")},
                     {"fill": n.get("color"), "line": n.get("line"), "lineWidth": n.get("lineWidth"), "dash": n.get("dash")})


def _marker_color(t: _Tree, ser: ET.Element, color: str | None) -> None:
    mk = _child(ser, "marker")
    if mk is None or color in (None, "none"):
        return
    if _child(mk, "symbol") is not None and _child(mk, "symbol").get("val") == "none":
        return
    sp = _sp(t, mk)
    _set_fill(t, sp, color)
    _set_fill(t, _ln(t, sp), color)


def _patch_marker(t: _Tree, ser: ET.Element, o: dict, n: dict) -> None:
    if o.get("marker") == n.get("marker") and o.get("markerSize") == n.get("markerSize"):
        return
    mk = _child(ser, "marker")
    if mk is None:
        mk = t.new(ser, "marker")
    if o.get("marker") != n.get("marker"):
        sym = _child(mk, "symbol")
        if n.get("marker") is None:
            if sym is not None:
                mk.remove(sym)
        else:
            if sym is None:
                sym = t.new(mk, "symbol")
            sym.set("val", n["marker"])
    if o.get("markerSize") != n.get("markerSize"):
        _set_val(t, mk, "size", n.get("markerSize"))
    if len(mk) == 0:
        ser.remove(mk)


def _patch_point_colors(t: _Tree, ser: ET.Element, o: list, n: list, kind: str) -> None:
    o, n = list(o or []), list(n or [])
    count = max(len(o), len(n))
    for i in range(count):
        a = o[i] if i < len(o) else None
        b = n[i] if i < len(n) else None
        if a == b:
            continue
        d = next((x for x in ser.findall(C + "dPt") if (_child(x, "idx") is not None and _child(x, "idx").get("val") == str(i))), None)
        if b is None:
            if d is not None:
                sp = _child(d, "spPr")
                if sp is not None:
                    _set_fill(t, sp, None)
                    if len(sp) == 0:
                        d.remove(sp)
                if _child(d, "spPr") is None and all(_local(c.tag) in ("idx", "invertIfNegative", "bubble3D") for c in d):
                    ser.remove(d)
            continue
        if d is None:
            d = ET.Element(C + "dPt")
            t.part.prefix_for(C_NS)
            ET.SubElement(d, C + "idx", {"val": str(i)})
            if kind in ("col", "bar"):
                ET.SubElement(d, C + "invertIfNegative", {"val": "0"})
            ET.SubElement(d, C + "bubble3D", {"val": "0"})
            at = None
            for j, c in enumerate(ser):
                if c.tag == C + "dPt":
                    ci = _child(c, "idx")
                    if ci is not None and int(ci.get("val", "0")) < i:
                        at = j + 1
            ser.insert(at if at is not None else insert_index(ser, "dPt"), d)
        sp = _child(d, "spPr")
        if sp is None:
            sp = t.new(d, "spPr")
        _set_fill(t, sp, b)


def _patch_labels(t: _Tree, ser: ET.Element, on: bool, opts: dict, kind: str) -> None:
    d = _child(ser, "dLbls")
    if not on:
        _remove(ser, "dLbls")
        return
    if d is None:
        d = t.new(ser, "dLbls")
        for tag in ("showLegendKey", "showVal", "showCatName", "showSerName", "showPercent", "showBubbleSize"):
            t.new(d, tag, val=0)
    elif _child(d, "delete") is not None and CH._on(_child(d, "delete"), False):
        for c in list(d):
            d.remove(c)
        for tag in ("showLegendKey", "showVal", "showCatName", "showSerName", "showPercent", "showBubbleSize"):
            t.new(d, tag, val=0)
    for tag, key in (("showVal", "value"), ("showPercent", "percent"), ("showCatName", "category"), ("showSerName", "series")):
        e = _child(d, tag)
        want = "1" if opts.get(key) else "0"
        if e is None:
            e = t.new(d, tag)
        if e.get("val") != want:
            e.set("val", want)
    pos = opts.get("pos") or None
    cur = _child(d, "dLblPos")
    if pos is None:
        if cur is not None:
            d.remove(cur)
    else:
        if cur is None:
            cur = t.new(d, "dLblPos")
        cur.set("val", pos)


def _labels_equal(o: dict, n: dict) -> bool:
    return o["labels"] == n["labels"] and (not n["labels"] or o["labelOpts"] == n["labelOpts"])


# -- the chart as a whole ---------------------------------------------------------------------


def needs_rebuild(old: dict, new: dict) -> bool:
    """True when the kind of the chart (or of a series) changes: that is a different set of elements."""
    flip = {old["type"], new["type"]} == {"col", "bar"}
    if old["type"] != new["type"] and not flip:
        return True
    if old["style"] != new["style"] or old["is3d"] != new["is3d"]:
        return True
    if new["is3d"] and old["grouping"] != new["grouping"]:  # the series axis comes and goes with the grouping
        if new["type"] in ("line", "area") or "standard" in (old["grouping"], new["grouping"]):
            return True
    ko = [(s.get("kind"), s.get("axis")) for s in old["series"]]
    kn = [(s.get("kind"), s.get("axis")) for s in new["series"]]
    if flip:
        ko = [(new["type"] if a == old["type"] else a, b) for a, b in ko]
    if kn[:len(ko)] != ko[:len(kn)]:
        return True
    if len(kn) > len(ko) and ko and any(x != ko[-1] for x in kn[len(ko):]):
        return True
    return False


def same_form(old: dict, new: dict) -> bool:
    return not needs_rebuild(CH.normalize(old), CH.normalize(new))


def _title_role(chart_type: str, role: str) -> str:
    """The model field that holds the title of an axis role."""
    if role == "val2":
        return "y2Title"
    horizontal = chart_type == "bar"
    return ("yTitle" if horizontal else "xTitle") if role == "cat" else ("xTitle" if horizontal else "yTitle")


def apply_chart(xml: bytes, old: dict, new: dict) -> bytes:
    """The chart part with the editor's changes (see the module text). A kind change needs ``old["readonlyType"]`` false."""
    old, new = CH.normalize(old), CH.normalize(new)
    # A model made by the editor says "not set" (None) where the file, read back, says what the application then does
    # (a circle marker of size 5, a straight line, "General"). Those are the same chart: do not rewrite them.
    for s, o in zip(new["series"], old["series"]):
        for key in ("marker", "markerSize", "smooth"):
            if s.get(key) is None and o.get(key) is not None:
                s[key] = o[key]
    for role, ax in new["axes"].items():
        if ax.get("numFmt") is None and (old["axes"].get(role) or {}).get("numFmt") == "General":
            ax["numFmt"] = "General"
    comparable_old, comparable_new = dict(old, readonlyType=False), dict(new, readonlyType=False)
    if comparable_old == comparable_new:
        return xml
    if needs_rebuild(old, new):
        if old.get("readonlyType") or new["type"] not in CH.TYPES:
            raise ValueError("this chart's kind cannot be changed")
        return build_chart_xml(new)
    t = _Tree(xml)
    root = t.root
    chart = _child(root, "chart")
    plot = _child(chart, "plotArea")
    groups = CH._groups(plot)
    sers: list[tuple[ET.Element, ET.Element]] = [(g, s) for g in groups for s in g.findall(C + "ser")]
    if not sers:
        raise ValueError("the chart has no series")
    old_n = len(old["series"])
    flip = old["type"] != new["type"]
    # -- the number of series: drop from the end, or copy the last one
    while len(sers) > len(new["series"]) and len(sers) > 1:
        g, s = sers.pop()
        g.remove(s)
    added = set()
    while len(sers) < len(new["series"]):
        g, last = sers[-1]
        s = t.clone(last)
        _remove(s, "dPt")
        for d in s.findall(C + "spPr"):  # the new series has its own colour: the palette, not the one it was copied from
            if _fill_has_color(d):
                s.remove(d)
        mk = _child(s, "marker")
        if mk is not None:
            _remove(mk, "spPr")
        g.insert(list(g).index(last) + 1, s)
        sers.append((g, s))
        added.add(len(sers) - 1)
    ncat_changed = len(old["categories"]) != len(new["categories"])
    cats_changed = old["categories"] != new["categories"]
    style = new["style"]
    for k, (g, s) in enumerate(sers):
        o = old["series"][k] if k < old_n and k not in added else None
        nw = new["series"][k]
        kind = CH._group_kind(g)
        _set_val(t, s, "idx", k)
        _set_val(t, s, "order", k)
        if o is None:
            o = {"name": None, "values": None, "color": None, "line": None, "lineWidth": None, "dash": None, "marker": None,
                 "markerSize": None, "smooth": None, "explosion": None, "pointColors": None, "sizes": None, "xs": None}
            if k in added:
                o["color"] = _auto_color(s)
        # name and data
        if o["name"] != nw["name"]:
            _set_name(t, s, nw["name"], k, k in added)
        xy = kind in ("scatter", "bubble")
        cat_el = _child(s, "xVal" if xy else "cat")
        if cat_el is None and (cats_changed or o["values"] is None):
            cat_el = t.new(s, "xVal" if xy else "cat")
        if cat_el is not None and (cats_changed or ncat_changed or k in added or o.get("xs") != nw.get("xs")):
            if xy:
                xs = _x_text(new, nw)
                _set_points(t, cat_el, [_num_or_index(x, i) for i, x in enumerate(xs)], True,
                            f"Sheet1!$A$2:$A${len(xs) + 1}" if k in added else None)
            else:
                _set_points(t, cat_el, new["categories"], False,
                            f"Sheet1!$A$2:$A${len(new['categories']) + 1}" if k in added else None)
        val_el = _child(s, "yVal" if xy else "val")
        if val_el is None and (o["values"] != nw["values"] or o["values"] is None):
            val_el = t.new(s, "yVal" if xy else "val")
        if val_el is not None and (o["values"] != nw["values"] or ncat_changed or k in added):
            n = len(new["categories"])
            col = CH_col(k + 1)
            _set_points(t, val_el, nw["values"], True, f"Sheet1!${col}$2:${col}${n + 1}" if k in added else None)
        if kind == "bubble" and (o.get("sizes") != nw.get("sizes") or ncat_changed or k in added) and nw.get("sizes") is not None:
            sz = _child(s, "bubbleSize")
            if sz is None:
                sz = t.new(s, "bubbleSize")
            _set_points(t, sz, nw["sizes"], True)
        # formatting
        _patch_series_style(t, s, o, nw, kind, style if kind == CH._group_kind(groups[0]) else "", new["is3d"])
        if kind in ("line", "scatter", "radar", "stock") and not new["is3d"]:
            _patch_marker(t, s, o, nw)
        if o.get("smooth") != nw.get("smooth") and kind in ("line", "scatter", "stock"):
            _set_val(t, s, "smooth", None if nw.get("smooth") is None else int(bool(nw["smooth"])))
        if o.get("explosion") != nw.get("explosion") and kind in ("pie", "doughnut"):
            _set_val(t, s, "explosion", None if nw.get("explosion") is None else int(nw["explosion"]))
        if o.get("pointColors") != nw.get("pointColors"):
            _patch_point_colors(t, s, o.get("pointColors"), nw.get("pointColors"), kind)
        if kind in ("pie", "doughnut") and ncat_changed:  # slices that are gone lose their own colours
            nn = len(new["categories"])
            for d in s.findall(C + "dPt"):
                di = _child(d, "idx")
                if di is not None and int(di.get("val", "0")) >= nn:
                    s.remove(d)
        if not _labels_equal(old, new) or k in added:
            _patch_labels(t, s, new["labels"], new["labelOpts"], kind)
    if not _labels_equal(old, new):
        for g in groups:
            _remove(g, "dLbls")
    # -- groups: kind of bars, grouping, gaps, angles
    for g in groups:
        name = _local(g.tag)
        if flip and name in ("barChart", "bar3DChart"):
            _set_val(t, g, "barDir", "bar" if new["type"] == "bar" else "col")
        if old["grouping"] != new["grouping"] and name in ("barChart", "bar3DChart", "areaChart", "lineChart", "area3DChart", "line3DChart"):
            if name not in ("lineChart", "line3DChart") or new["type"] == "line":
                bar = name.startswith("bar")
                v = {"stacked": "stacked", "percent": "percentStacked", "standard": "standard"}.get(
                    new["grouping"], "clustered" if bar else "standard")
                _set_val(t, g, "grouping", v)
        if name in ("barChart", "bar3DChart"):
            if old["gapWidth"] != new["gapWidth"]:
                _set_val(t, g, "gapWidth", new["gapWidth"] if new["gapWidth"] is None else _fmt(new["gapWidth"]))
            if old["overlap"] != new["overlap"] and name == "barChart":
                _set_val(t, g, "overlap", new["overlap"] if new["overlap"] is None else _fmt(new["overlap"]))
        if name in ("pieChart", "doughnutChart", "pie3DChart"):
            if old["firstSliceAng"] != new["firstSliceAng"]:
                _set_val(t, g, "firstSliceAng", None if new["firstSliceAng"] is None else _fmt(new["firstSliceAng"]))
            if old["holeSize"] != new["holeSize"] and name == "doughnutChart":
                _set_val(t, g, "holeSize", None if new["holeSize"] is None else _fmt(new["holeSize"]))
        if name in ("bar3DChart", "line3DChart", "area3DChart") and old["gapDepth"] != new["gapDepth"]:
            _set_val(t, g, "gapDepth", None if new["gapDepth"] is None else _fmt(new["gapDepth"]))
        if name == "bar3DChart" and old["shape"] != new["shape"]:
            _set_val(t, g, "shape", new["shape"])
            for ser in g.findall(C + "ser"):
                _remove(ser, "shape")
        if name == "bubbleChart" and old["bubbleScale"] != new["bubbleScale"]:
            _set_val(t, g, "bubbleScale", None if new["bubbleScale"] is None else _fmt(new["bubbleScale"]))
    if flip:  # columns <-> bars: the axes swap sides
        swap = {"l": "b", "b": "l", "r": "t", "t": "r"}
        for ax in plot:
            if _local(ax.tag) in CH._AXES and _local(ax.tag) != "serAx" and _child(ax, "axPos") is not None:
                pos = _child(ax, "axPos")
                pos.set("val", swap.get(pos.get("val"), pos.get("val")))
    if new["is3d"] and old["view3d"] != new["view3d"]:
        _patch_view3d(t, chart, old["view3d"] or {}, new["view3d"])
    if old["link"] != new["link"]:
        _patch_link(t, root, new["link"])
    # -- title, legend
    _patch_title(t, chart, old, new)
    _patch_legend(t, chart, old, new)
    # -- axes
    roles = CH.axis_roles(plot, groups)
    for role, ax in roles.items():
        if role not in new["axes"]:
            continue
        _patch_axis(t, ax, old["axes"].get(role, {}), new["axes"][role])
        field = _title_role(new["type"], role)
        o_title = old[_title_role(old["type"], role)]
        if o_title != new[field]:
            _set_axis_title(t, ax, new[field])
    # -- chart area and plot area
    if old["chartArea"] != new["chartArea"]:
        _patch_style(t, t.ensure(root, "spPr"), old["chartArea"], new["chartArea"])
    if old["plotArea"] != new["plotArea"]:
        _patch_style(t, t.ensure(plot, "spPr"), old["plotArea"], new["plotArea"])
    return t.part.to_bytes()


def _fill_has_color(sp: ET.Element) -> bool:
    return any(c.tag == A + "solidFill" for c in sp) or (sp.find(A + "ln") is not None and sp.find(A + "ln").find(A + "solidFill") is not None)


def _auto_color(ser: ET.Element) -> str | None:
    return None


def _patch_view3d(t: _Tree, chart: ET.Element, old: dict, new: dict) -> None:
    view = _child(chart, "view3D")
    if view is None:
        view = t.new(chart, "view3D")
        old = {}
    for key in ("rotX", "hPercent", "rotY", "depthPercent", "rAngAx", "perspective"):
        if old.get(key) != new.get(key) or (not old and new.get(key) is not None):
            v = new.get(key)
            _set_val(t, view, key, None if v is None else int(v) if isinstance(v, bool) else _fmt(v))


def _patch_link(t: _Tree, root: ET.Element, link: dict | None) -> None:
    """Our table link extension set, replaced or removed; the other extensions stay."""
    holder = _child(root, "extLst")
    if holder is not None:
        for ext in holder.findall(C + "ext"):
            if ext.get("uri") == CH.LINK_URI:
                holder.remove(ext)
        if link is None and len(holder) == 0:
            root.remove(holder)
    if link is None:
        return
    holder = _child(root, "extLst")
    if holder is None:
        holder = t.new(root, "extLst")
    ext = ET.fromstring(f'<x xmlns:c="{C_NS}">{link_ext(link)}</x>')[0]
    t.part.prefix_for(C_NS)
    t.part.nested_namespaces[ext[0]] = [("od", CH.LINK_NS)]
    holder.append(ext)


def _patch_title(t: _Tree, chart: ET.Element, old: dict, new: dict) -> None:
    title = _child(chart, "title")
    deleted = _child(chart, "autoTitleDeleted")
    if old["title"] != new["title"]:
        text = new["title"]
        if not text:
            if title is not None:
                chart.remove(title)
            if deleted is None:
                deleted = t.new(chart, "autoTitleDeleted")
            deleted.set("val", "1")
            return
        if title is None:
            title = t.new(chart, "title")
            t.new(title, "overlay", val=0)
        for child in list(title):
            if _local(child.tag) in ("tx",):
                title.remove(child)
        tx = t.new(title, "tx")
        rich = t.new(tx, "rich")
        t.new(rich, "bodyPr", A_NS)
        size = new["titleSize"]
        for line in text.split("\n"):
            p = t.new(rich, "p", A_NS)
            r = t.new(p, "r", A_NS)
            attrs = {"lang": "ko-KR"}
            if size:
                attrs["sz"] = str(int(round(size * 100)))
            t.new(r, "rPr", A_NS, **attrs)
            t.new(r, "t", A_NS).text = line
        if deleted is not None:
            deleted.set("val", "0")
    if old["titleSize"] != new["titleSize"] and title is not None and new["title"]:
        _set_size(t, title, new["titleSize"])


def _patch_legend(t: _Tree, chart: ET.Element, old: dict, new: dict) -> None:
    legend = _child(chart, "legend")
    if old["legend"] != new["legend"]:
        pos = new["legend"]
        if not pos:
            if legend is not None:
                chart.remove(legend)
            return
        if legend is None:
            legend = t.new(chart, "legend")
            t.new(legend, "legendPos", val=pos)
            t.new(legend, "overlay", val=int(new["legendOverlay"]))
            if new["legendSize"]:
                _set_size(t, legend, new["legendSize"])
            return
        _set_val(t, legend, "legendPos", pos)
    if legend is None:
        return
    if old["legendOverlay"] != new["legendOverlay"]:
        _set_val(t, legend, "overlay", int(new["legendOverlay"]))
    if old["legendSize"] != new["legendSize"]:
        _set_size(t, legend, new["legendSize"])


def _set_axis_title(t: _Tree, ax: ET.Element, text: str) -> None:
    title = _child(ax, "title")
    if not text:
        if title is not None:
            ax.remove(title)
        return
    if title is None:
        title = t.new(ax, "title")
        t.new(title, "overlay", val=0)
    for child in list(title):
        if _local(child.tag) == "tx":
            title.remove(child)
    tx = t.new(title, "tx")
    rich = t.new(tx, "rich")
    t.new(rich, "bodyPr", A_NS)
    for line in text.split("\n"):
        p = t.new(rich, "p", A_NS)
        r = t.new(p, "r", A_NS)
        t.new(r, "rPr", A_NS, lang="ko-KR")
        t.new(r, "t", A_NS).text = line


def _patch_axis(t: _Tree, ax: ET.Element, o: dict, n: dict) -> None:
    def changed(*keys: str) -> bool:
        return any(o.get(k) != n.get(k) for k in keys)

    if changed("min", "max", "log", "reverse"):
        sc = _child(ax, "scaling")
        if sc is None:
            sc = t.new(ax, "scaling")
        if changed("log"):
            if n["log"]:
                if _child(sc, "logBase") is None:
                    t.new(sc, "logBase", val=10)
            else:
                _remove(sc, "logBase")
        if changed("reverse"):
            _set_val(t, sc, "orientation", "maxMin" if n["reverse"] else "minMax")
        if changed("max"):
            _set_val(t, sc, "max", None if n["max"] is None else _fmt(n["max"]))
        if changed("min"):
            _set_val(t, sc, "min", None if n["min"] is None else _fmt(n["min"]))
    if changed("major") and _local(ax.tag) in ("valAx", "dateAx"):
        _set_val(t, ax, "majorUnit", None if n["major"] is None else _fmt(n["major"]))
    if changed("minor") and _local(ax.tag) in ("valAx", "dateAx"):
        _set_val(t, ax, "minorUnit", None if n["minor"] is None else _fmt(n["minor"]))
    if changed("numFmt"):
        nf = _child(ax, "numFmt")
        if n["numFmt"] is None:
            if nf is not None:
                ax.remove(nf)
        else:
            if nf is None:
                nf = t.new(ax, "numFmt")
            nf.set("formatCode", n["numFmt"])
            nf.set("sourceLinked", "0")
    for key, tag in (("gridMajor", "majorGridlines"), ("gridMinor", "minorGridlines")):
        if changed(key):
            if n[key]:
                if _child(ax, tag) is None:
                    t.new(ax, tag)
            else:
                _remove(ax, tag)
    if changed("hidden"):
        _set_val(t, ax, "delete", int(bool(n["hidden"])))
    for key, tag in (("majorTick", "majorTickMark"), ("minorTick", "minorTickMark"), ("labelPos", "tickLblPos")):
        if changed(key):
            _set_val(t, ax, tag, n[key])
    if changed("line"):
        sp = t.ensure(ax, "spPr")
        ln = _ln(t, sp)
        if n["line"]:
            for c in list(ln):
                if c.tag == A + "noFill":
                    ln.remove(c)
            if not any(c.tag == A + "solidFill" for c in ln):
                _set_fill(t, ln, "#7f7f7f")
        else:
            _set_fill(t, ln, "none")
    if changed("size"):
        _set_size(t, ax, n["size"])
