"""한글 charts: the DrawingML chart part ↔ an editable model, new charts, formatting, and the old binary chart's data.

A chart of 한글 2018 or later is an OOXML chart document (root ``c:chartSpace``, ISO/IEC 29500-1 DrawingML Chart, the
``c:`` namespace) with the 한글 style extension ``ho:hncChartStyle`` [스펙: HWP 5.0 4.3.9.6 "차트 개체"; 관찰: hwpx-docs
project notes CH02-CH14 on files saved by 한글 2024]. It lives in

* HWPX: the part ``Chart/chartN.xml``, referenced by ``hp:chart@chartIDRef`` (the part is *not* listed in the
  manifest), and
* HWP 5.0: the stream ``OOXMLChartContents`` of the chart's OLE compound file (next to the old ``Contents``).

The data lives in the caches of the part (``c:strCache`` / ``c:numCache``); the formulas (``Sheet1!$B$2:$B$5``)
point at a sheet that is not in the file and 한글 draws from the caches.

The model used by the editor (JSON; every key below is always present, see :func:`normalize`)::

    type        col | bar | line | area | pie | doughnut | scatter | radar | bubble | stock | surface | other
    style       scatter: marker | lineMarker | line | smoothMarker | smooth;  radar: standard | marker | filled; else ""
    grouping    clustered | stacked | percent          (``c:grouping`` standard / stacked / percentStacked);
                3-D columns and bars also "standard" (series one behind the other, with a series axis)
    is3d        a 3-D chart (col, bar, line, area, pie; surface charts are always 3-D)
    view3d      None, or {rotX, rotY, rAngAx, perspective, depthPercent, hPercent (None = fit the space)}
    shape       3-D columns and bars: box | cylinder | cone | coneToMax | pyramid | pyramidToMax; else None
    gapDepth    3-D charts: the space between rows in percent of the depth of one (None = 150)
    link        None, or {table, r0, c0, r1, c1, byRow}: the table (its instance id) and cells the data come from
    title, titleSize (pt | None)
    legend      "" | r | l | t | b | tr,  legendOverlay, legendSize
    labels      data labels on/off;  labelOpts {value, percent, category, series, pos}
    categories  [str]   (the x values of a scatter / bubble chart)
    series      [{name, values, color, line, lineWidth, dash, marker, markerSize, smooth, explosion, kind, axis,
                  pointColors?, sizes?, xs?}]
    xTitle, yTitle, y2Title     the title of the horizontal / vertical / secondary value axis
    axes        {cat, val, val2}: {min, max, major, minor, numFmt, reverse, log, gridMajor, gridMinor, line, hidden,
                  majorTick, minorTick, labelPos, size}        (only the axes the chart has)
    chartArea, plotArea         {fill, line, lineWidth, dash}   (fill / line: "#rrggbb" | "none" | None = automatic)
    gapWidth, overlap (bars), firstSliceAng, holeSize (pie), bubbleScale
    readonlyType                the kind of this chart cannot be changed (surface, "other", unusual combinations)

``surface`` and ``other`` are chart kinds we do not create (pie of pie, odd combinations): their data and formatting
can still be changed in place, their kind cannot. ``legacy`` is set on charts read from the old ``Contents`` stream (never written
back). Combined charts (bars and lines, ...) are ``type`` of the first group with ``series[k].kind`` per series and
``series[k].axis == "secondary"`` for series on the second value axis.
"""

from __future__ import annotations

import copy
import math
import re
import struct
import xml.etree.ElementTree as ET

C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
C = "{%s}" % C_NS
A = "{%s}" % A_NS

TYPES = ("col", "bar", "line", "area", "pie", "doughnut", "scatter", "radar", "bubble", "stock")
LINE_KINDS = ("col", "bar", "line", "area")  # kinds a series of a combined chart can have
STYLES = {"scatter": ("marker", "lineMarker", "line", "smoothMarker", "smooth"), "radar": ("standard", "marker", "filled")}
DEFAULT_STYLE = {"scatter": "lineMarker", "radar": "standard"}
GROUPINGS = ("clustered", "stacked", "percent")
LEGENDS = ("", "r", "l", "t", "b", "tr")
DASHES = ("solid", "dot", "dash", "lgDash", "dashDot", "lgDashDot", "lgDashDotDot", "sysDash", "sysDot", "sysDashDot",
          "sysDashDotDot")
MARKERS = ("circle", "dash", "diamond", "dot", "none", "plus", "square", "star", "triangle", "x", "auto")
TICKS = ("out", "in", "cross", "none")
LABEL_POS = ("nextTo", "low", "high", "none")
DLBL_POS = ("bestFit", "b", "ctr", "inBase", "inEnd", "l", "outEnd", "r", "t")
PALETTE = ["4472c4", "ed7d31", "a5a5a5", "ffc000", "5b9bd5", "70ad47", "264478", "9e480e", "636363", "997300"]
#: A few colour schemes of our own (the same list is in static/js/chart.js); applying one sets the series colours.
PALETTES = {
    "기본": PALETTE,
    "바다": ["1b6ca8", "3fa7d6", "59cd90", "fac05e", "ee6352", "5c4d7d", "2a9d8f", "e9c46a", "8d99ae", "355070"],
    "숲": ["2d6a4f", "52b788", "95d5b2", "b08968", "7f5539", "d4a373", "588157", "a3b18a", "3a5a40", "dad7cd"],
    "노을": ["d1495b", "edae49", "00798c", "30638e", "003d5b", "f4a259", "8cb369", "5b8e7d", "bc4b51", "f4e285"],
    "흑백": ["222222", "555555", "888888", "aaaaaa", "cccccc", "333333", "666666", "999999", "bbbbbb", "444444"],
}
DEFAULT_TITLE = "차트 제목"  # what 한글 draws for a title element without text
MAX_SERIES, MAX_CATEGORIES = 50, 500
TYPES_3D = ("col", "bar", "line", "area", "pie")  # kinds that have a 3-D form we can write
SHAPES = ("box", "cylinder", "cone", "coneToMax", "pyramid", "pyramidToMax")
#: our own extension of a chart part (``c:chartSpace/c:extLst``): the table the data come from. Office applications
#: keep or ignore extensions with a URI they do not know [스펙: ECMA-376 Part 1, CT_Extension].
LINK_URI = "{6F1D0E52-3A7B-4C8E-9B4A-2D5E1C7F8A90}"
LINK_NS = "urn:opendocs-hwp:chart"
MAX_CELL_INDEX = 100000
EMU_PT = 12700

_GROUPS = {"barChart": "bar", "bar3DChart": "bar", "lineChart": "line", "line3DChart": "line", "areaChart": "area",
           "area3DChart": "area", "pieChart": "pie", "pie3DChart": "pie", "doughnutChart": "doughnut",
           "ofPieChart": "pie", "scatterChart": "scatter", "radarChart": "radar", "bubbleChart": "bubble",
           "stockChart": "stock"}
_SURFACE = {"surfaceChart", "surface3DChart"}
_AXES = ("catAx", "valAx", "dateAx", "serAx")


def _local(tag) -> str:
    # (a comment or processing instruction inside a chart part has a function as its tag)
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _val(el: ET.Element | None, default: str = "") -> str:
    return el.get("val", default) if el is not None else default


def _num(text: str | None) -> float | None:
    try:
        v = float(text) if text not in (None, "") else None
    except ValueError:
        return None
    return v if v is None or math.isfinite(v) else None


def _num_json(v: float | None) -> float | int | None:
    if v is None:
        return None
    return int(v) if v == int(v) and abs(v) < 1e15 else v


def _pt(emu: str | None) -> float | None:
    v = _num(emu)
    return None if v is None else round(v / EMU_PT, 2)


def _points(cache: ET.Element | None) -> list[str | None]:
    """The ``c:pt`` values of a string or number cache by index (``None`` for a missing index)."""
    if cache is None:
        return []
    try:
        n = int(_val(cache.find(C + "ptCount"), "0") or 0)
    except ValueError:
        n = 0
    out: list[str | None] = [None] * max(0, min(n, MAX_CATEGORIES * 4))
    for pt in cache.findall(C + "pt"):
        try:
            i = int(pt.get("idx", "-1"))
        except ValueError:
            continue
        if 0 <= i < MAX_CATEGORIES * 4:
            if i >= len(out):
                out.extend([None] * (i + 1 - len(out)))
            v = pt.find(C + "v")
            out[i] = v.text or "" if v is not None else ""
    return out


def _source(holder: ET.Element | None) -> list[str | None]:
    """Points of a ``c:cat`` / ``c:val`` / ``c:tx`` holder: through ``*Ref/*Cache`` or as a literal."""
    if holder is None:
        return []
    for ref, cache in (("strRef", "strCache"), ("numRef", "numCache")):
        r = holder.find(C + ref)
        if r is not None:
            return _points(r.find(C + cache))
    for lit in ("strLit", "numLit"):
        e = holder.find(C + lit)
        if e is not None:
            return _points(e)
    v = holder.find(C + "v")
    return [v.text or ""] if v is not None else []


def _rich_text(holder: ET.Element | None) -> str:
    if holder is None:
        return ""
    paragraphs = []
    for p in holder.iter(A + "p"):
        paragraphs.append("".join(t.text or "" for t in p.iter(A + "t")))
    return "\n".join(paragraphs).strip("\n")


def _title_text(title: ET.Element | None) -> str:
    """Title text; a title element without text shows 한글's placeholder."""
    if title is None:
        return ""
    text = _rich_text(title.find(C + "tx"))
    if text:
        return text
    if title.find(C + "tx") is None:
        return DEFAULT_TITLE
    return ""


def _font_size(*holders: ET.Element | None) -> float | None:
    """The first font size (pt) found in ``a:defRPr`` / ``a:rPr`` / ``a:endParaRPr`` below the holders."""
    for h in holders:
        if h is None:
            continue
        for e in h.iter():
            if e.tag in (A + "defRPr", A + "rPr") and e.get("sz"):
                v = _num(e.get("sz"))
                if v:
                    return round(v / 100, 2)
    return None


def _hex(clr: ET.Element | None) -> str | None:
    if clr is None:
        return None
    if clr.tag == A + "srgbClr" and re.fullmatch(r"[0-9a-fA-F]{6}", clr.get("val", "")):
        return "#" + clr.get("val").lower()
    if clr.tag == A + "schemeClr":
        m = re.fullmatch(r"accent([1-6])", clr.get("val", ""))
        if m:
            return "#" + PALETTE[int(m.group(1)) - 1]
    return None


def _fill_value(holder: ET.Element | None) -> str | None:
    """"#rrggbb", "none" or None (automatic / not expressible) for the fill of an ``a:spPr`` / ``a:ln``."""
    if holder is None:
        return None
    for child in holder:
        if child.tag == A + "noFill":
            return "none"
        if child.tag == A + "solidFill":
            return _hex(child[0]) if len(child) else None
        if child.tag in (A + "gradFill", A + "pattFill", A + "blipFill"):
            return None
    return None


def _sp_style(sp: ET.Element | None) -> dict:
    """``{fill, line, lineWidth, dash}`` of an ``a:spPr`` (``c:spPr``)."""
    out = {"fill": None, "line": None, "lineWidth": None, "dash": None}
    if sp is None:
        return out
    out["fill"] = _fill_value(sp)
    ln = sp.find(A + "ln")
    if ln is not None:
        out["line"] = _fill_value(ln)
        out["lineWidth"] = _pt(ln.get("w"))
        d = ln.find(A + "prstDash")
        if d is not None and d.get("val") in DASHES:
            out["dash"] = d.get("val")
    return out


def _groups(plot: ET.Element) -> list[ET.Element]:
    return [g for g in plot if _local(g.tag) in _GROUPS or _local(g.tag) in _SURFACE]


def _show(d: ET.Element | None, key: str) -> bool:
    return d is not None and _val(d.find(C + key), "0") in ("1", "true")


def _show_value(d: ET.Element | None) -> bool:
    return _show(d, "showVal") or _show(d, "showPercent")


def _show_any(d: ET.Element | None) -> bool:
    return any(_show(d, k) for k in ("showVal", "showPercent", "showCatName", "showSerName"))


def _group_kind(g: ET.Element) -> str:
    name = _local(g.tag)
    kind = "surface" if name in _SURFACE else _GROUPS.get(name, "other")
    if kind == "bar":
        kind = "bar" if _val(g.find(C + "barDir"), "col") == "bar" else "col"
    return kind


def _grouping(g: ET.Element) -> str:
    v = _val(g.find(C + "grouping"))
    if v == "standard" and _local(g.tag) == "bar3DChart":
        return "standard"
    return "percent" if v == "percentStacked" else "stacked" if v == "stacked" else "clustered"


def default_view3d(kind: str) -> dict:
    """The view of a new 3-D chart (한글's columns: right angle axes, 15° up, 20° to the side) [관찰]."""
    if kind == "pie":
        return {"rotX": 30, "rotY": 0, "rAngAx": False, "perspective": 30, "depthPercent": 100, "hPercent": None}
    if kind == "surface":
        return {"rotX": 15, "rotY": 20, "rAngAx": False, "perspective": 30, "depthPercent": 100, "hPercent": None}
    return {"rotX": 15, "rotY": 20, "rAngAx": True, "perspective": 30, "depthPercent": 100, "hPercent": None}


#: limits of ``c:view3D`` [스펙: ECMA-376 Part 1, ST_RotX ST_RotY ST_Perspective ST_HPercent ST_DepthPercent]
VIEW_LIMITS = {"rotX": (-90, 90), "rotY": (0, 360), "perspective": (0, 240), "depthPercent": (20, 2000),
               "hPercent": (5, 500)}


def _read_view3d(el: ET.Element | None, kind: str) -> dict:
    """The model of ``c:view3D``; values out of range or missing become the defaults."""
    out = default_view3d(kind)
    if el is None:
        return out
    for key, (lo, hi) in VIEW_LIMITS.items():
        v = _num(_val(el.find(C + key))) if el.find(C + key) is not None else None
        if v is not None:
            out[key] = _num_json(min(hi, max(lo, v)))
    if el.find(C + "rAngAx") is not None:
        out["rAngAx"] = _on(el.find(C + "rAngAx"), True)
    return out


def _read_link(root: ET.Element) -> dict | None:
    """The table link of our extension (see ``LINK_URI``), or None; a damaged one is no link."""
    for ext in root.iterfind(f"{C}extLst/{C}ext"):
        if ext.get("uri") != LINK_URI:
            continue
        el = ext.find("{%s}tableLink" % LINK_NS)
        if el is None:
            return None
        out: dict = {}
        for key in ("table", "r0", "c0", "r1", "c1"):
            text = el.get(key, "")
            if not re.fullmatch(r"[0-9]{1,10}", text):
                return None
            out[key] = int(text)
        out["byRow"] = el.get("byRow") == "1"
        return out if valid_link(out) else None
    return None


def valid_link(v: object) -> bool:
    if not isinstance(v, dict) or set(v) != {"table", "r0", "c0", "r1", "c1", "byRow"} or not isinstance(v["byRow"], bool):
        return False
    if not all(isinstance(v[k], int) and not isinstance(v[k], bool) and v[k] >= 0 for k in ("table", "r0", "c0", "r1", "c1")):
        return False
    return 1 <= v["table"] <= 0xFFFFFFFF and v["r0"] <= v["r1"] < MAX_CELL_INDEX and v["c0"] <= v["c1"] < MAX_CELL_INDEX


def _on(el: ET.Element | None, default: bool = True) -> bool:
    """A ``CT_Boolean`` element: absent = ``default`` (given by the caller), present without val = true."""
    if el is None:
        return default
    return el.get("val", "1") in ("1", "true")


# ---------------------------------------------------------------------------
# The model: defaults and normalisation
# ---------------------------------------------------------------------------


def default_axis(role: str = "val", kind: str = "col") -> dict:
    return {"min": None, "max": None, "major": None, "minor": None, "numFmt": None, "reverse": False, "log": False,
            "gridMajor": role != "cat" or kind in ("scatter", "bubble"), "gridMinor": False, "line": True,
            "hidden": False, "majorTick": "out", "minorTick": "none", "labelPos": "nextTo", "size": None}


def default_axes(kind: str, secondary: bool = False) -> dict:
    if kind in ("pie", "doughnut"):
        return {}
    axes = {"cat": default_axis("cat", kind), "val": default_axis("val", kind)}
    if kind in ("scatter", "bubble"):
        axes["cat"]["gridMajor"] = False
    if secondary:
        axes["val2"] = default_axis("val", kind)
        axes["val2"]["gridMajor"] = False
    return axes


def empty_style() -> dict:
    return {"fill": None, "line": None, "lineWidth": None, "dash": None}


def series_kind(chart: dict, k: int) -> str:
    kind = chart["series"][k].get("kind") if k < len(chart["series"]) else None
    return kind if kind in LINE_KINDS and chart["type"] in LINE_KINDS else chart["type"]


def normalize(chart: dict) -> dict:
    """A deep copy of the model with every key present. The editor, the checks and the writers all go through this,
    so a model made by hand (``default_chart(...)`` plus a few changes) is as good as one that was read."""
    c = copy.deepcopy(chart)
    kind = c.get("type", "col")
    c.setdefault("type", kind)
    c["style"] = c.get("style") or DEFAULT_STYLE.get(kind, "")
    if kind not in STYLES:
        c["style"] = ""
    c.setdefault("grouping", "clustered")
    c.setdefault("is3d", False)
    c.setdefault("link", None)
    if c["is3d"]:
        c["view3d"] = {**default_view3d(kind), **(c.get("view3d") or {})}
        c["shape"] = (c.get("shape") or "box") if kind in ("col", "bar") else None
        c.setdefault("gapDepth", None)
    else:
        c["view3d"], c["shape"], c["gapDepth"] = None, None, None
    c.setdefault("title", "")
    c.setdefault("titleSize", None)
    c.setdefault("legend", "")
    c.setdefault("legendOverlay", False)
    c.setdefault("legendSize", None)
    c["labels"] = bool(c.get("labels"))
    lo = c.get("labelOpts") or {}
    c["labelOpts"] = {"value": lo.get("value", True), "percent": lo.get("percent", False),
                      "category": lo.get("category", False), "series": lo.get("series", False), "pos": lo.get("pos", "")}
    c.setdefault("categories", [])
    c.setdefault("series", [])
    for k in ("xTitle", "yTitle", "y2Title"):
        c.setdefault(k, "")
    secondary = any(s.get("axis") == "secondary" for s in c["series"])
    axes = c.get("axes")
    if axes is None:
        axes = default_axes(kind, secondary)
    out_axes = {}
    for role, ax in axes.items():
        out_axes[role] = {**default_axis("cat" if role == "cat" else "val", kind), **(ax or {})}
    c["axes"] = out_axes
    for key in ("chartArea", "plotArea"):
        c[key] = {**empty_style(), **(c.get(key) or {})}
    for k, v in (("gapWidth", None), ("overlap", None), ("firstSliceAng", None), ("holeSize", None), ("bubbleScale", None),
                 ("readonlyType", False)):
        c.setdefault(k, v)
    for k, s in enumerate(c["series"]):
        s.setdefault("name", "")
        s.setdefault("color", None)
        for key in ("line", "lineWidth", "dash", "marker", "markerSize", "smooth", "explosion", "axis"):
            s.setdefault(key, None)
        if c["type"] in LINE_KINDS:
            s["kind"] = series_kind(c, k)
        else:
            s.pop("kind", None)
    return c


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _read_axis(ax: ET.Element) -> dict:
    sc = ax.find(C + "scaling")
    out = default_axis("val", "col")
    if sc is not None:
        out["min"] = _num_json(_num(_val(sc.find(C + "min")))) if sc.find(C + "min") is not None else None
        out["max"] = _num_json(_num(_val(sc.find(C + "max")))) if sc.find(C + "max") is not None else None
        out["reverse"] = _val(sc.find(C + "orientation"), "minMax") == "maxMin"
        out["log"] = sc.find(C + "logBase") is not None
    out["major"] = _num_json(_num(_val(ax.find(C + "majorUnit")))) if ax.find(C + "majorUnit") is not None else None
    out["minor"] = _num_json(_num(_val(ax.find(C + "minorUnit")))) if ax.find(C + "minorUnit") is not None else None
    nf = ax.find(C + "numFmt")
    out["numFmt"] = nf.get("formatCode") if nf is not None and nf.get("formatCode") is not None else None
    out["gridMajor"] = ax.find(C + "majorGridlines") is not None
    out["gridMinor"] = ax.find(C + "minorGridlines") is not None
    out["hidden"] = _on(ax.find(C + "delete"), False)
    out["majorTick"] = _val(ax.find(C + "majorTickMark"), "cross") if _val(ax.find(C + "majorTickMark")) in TICKS else "cross"
    out["minorTick"] = _val(ax.find(C + "minorTickMark"), "cross") if _val(ax.find(C + "minorTickMark")) in TICKS else "cross"
    lp = _val(ax.find(C + "tickLblPos"), "nextTo")
    out["labelPos"] = lp if lp in LABEL_POS else "nextTo"
    sp = ax.find(C + "spPr")
    ln = sp.find(A + "ln") if sp is not None else None
    out["line"] = not (ln is not None and ln.find(A + "noFill") is not None)
    out["size"] = _font_size(ax.find(C + "txPr"))
    return out


def axis_roles(plot: ET.Element, groups: list[ET.Element]) -> dict[str, ET.Element]:
    """``{"cat": el, "val": el, "val2": el}`` of the axes of a plot area, by the axes the chart groups use."""
    by_id = {}
    for ax in plot:
        if _local(ax.tag) in _AXES:
            i = _val(ax.find(C + "axId"))
            if i:
                by_id[i] = ax
    roles: dict[str, ET.Element] = {}
    for gi, g in enumerate(groups):
        ids = [_val(a) for a in g.findall(C + "axId")]
        axes = [by_id[i] for i in ids if i in by_id]
        if not axes:
            continue
        if gi == 0 or "cat" not in roles:
            roles.setdefault("cat", axes[0])
            if len(axes) > 1:
                roles.setdefault("val", axes[1])
        elif len(axes) > 1 and axes[1] is not roles.get("val") and axes[0] is not roles.get("cat"):
            roles.setdefault("val2", axes[1])
    return roles


def _is_secondary(roles: dict[str, ET.Element], g: ET.Element) -> bool:
    ids = {_val(a) for a in g.findall(C + "axId")}
    val = roles.get("val")
    return val is not None and _val(val.find(C + "axId")) not in ids and bool(ids)


def _ser_model(ser: ET.Element, g: ET.Element, kind: str, style: str) -> dict:
    cat = ser.find(C + "cat")
    if cat is None:
        cat = ser.find(C + "xVal")
    vals = ser.find(C + "val")
    if vals is None:
        vals = ser.find(C + "yVal")
    tx = _source(ser.find(C + "tx"))
    sp = ser.find(C + "spPr")
    st = _sp_style(sp)
    mk = ser.find(C + "marker")
    mk_style = _sp_style(mk.find(C + "spPr")) if mk is not None else empty_style()
    lineish = kind in ("line", "scatter", "stock") or (kind == "radar" and style != "filled")
    entry: dict = {"name": tx[0] if tx and tx[0] is not None else "",
                   "values": [_num_json(_num(v)) for v in _source(vals)]}
    if lineish:
        entry["color"] = st["line"] if st["line"] not in (None, "none") else mk_style["fill"] or mk_style["line"]
        if entry["color"] == "none":
            entry["color"] = None
        entry["line"] = None
        entry["lineWidth"] = 0 if st["line"] == "none" else st["lineWidth"]
    else:
        entry["color"] = st["fill"]
        entry["line"] = st["line"]
        entry["lineWidth"] = st["lineWidth"]
    entry["dash"] = st["dash"]
    sym = _val(mk.find(C + "symbol")) if mk is not None else ""
    entry["marker"] = sym if sym in MARKERS else None
    entry["markerSize"] = int(_num(_val(mk.find(C + "size"))) or 0) or None if mk is not None else None
    sm = ser.find(C + "smooth")
    entry["smooth"] = _on(sm, True) if sm is not None else None
    ex = ser.find(C + "explosion")
    entry["explosion"] = _num_json(_num(_val(ex))) if ex is not None else None
    entry["axis"] = None
    pts: dict[int, str] = {}
    for d in ser.findall(C + "dPt"):
        try:
            i = int(_val(d.find(C + "idx"), "-1"))
        except ValueError:
            continue
        col = _sp_style(d.find(C + "spPr"))["fill"]
        if col and 0 <= i < MAX_CATEGORIES * 4:
            pts[i] = col
    if pts:
        entry["pointColors"] = [pts.get(i) for i in range(max(pts) + 1)]
    if kind == "bubble":
        entry["sizes"] = [_num_json(_num(v)) for v in _source(ser.find(C + "bubbleSize"))]
    return entry


def _label_model(groups: list[ET.Element]) -> tuple[bool, dict]:
    holders = []
    for g in groups:
        holders += [s.find(C + "dLbls") for s in g.findall(C + "ser")] + [g.find(C + "dLbls")]
    holders = [h for h in holders if h is not None]
    on = any(_show_any(h) for h in holders)
    opts = {"value": True, "percent": False, "category": False, "series": False, "pos": ""}
    first = next((h for h in holders if _show_any(h)), None)
    if first is not None:
        opts = {"value": _show(first, "showVal"), "percent": _show(first, "showPercent"),
                "category": _show(first, "showCatName"), "series": _show(first, "showSerName"),
                "pos": _val(first.find(C + "dLblPos")) if _val(first.find(C + "dLblPos")) in DLBL_POS else ""}
    return on, opts


def parse_chart(xml: bytes) -> dict | None:
    """The editor model of an OOXML chart part, or ``None`` when it is not a chart we can read."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None
    if root.tag != C + "chartSpace":
        return None
    chart = root.find(C + "chart")
    plot = chart.find(C + "plotArea") if chart is not None else None
    if chart is None or plot is None:
        return None
    groups = _groups(plot)
    if not groups:
        return None
    first = groups[0]
    name = _local(first.tag)
    kind = _group_kind(first)
    style = ""
    if kind == "scatter":
        style = _val(first.find(C + "scatterStyle"), "lineMarker")
        style = style if style in STYLES["scatter"] else "lineMarker"
    elif kind == "radar":
        style = _val(first.find(C + "radarStyle"), "standard")
        style = style if style in STYLES["radar"] else "standard"
    roles = axis_roles(plot, groups)
    series: list[dict] = []
    categories: list[str] = []
    xs_all: list[list[str]] = []
    kinds_seen = set()
    for g in groups:
        gk = _group_kind(g)
        kinds_seen.add(gk)
        for ser in g.findall(C + "ser"):
            entry = _ser_model(ser, g, gk, style if gk == kind else "")
            cat = ser.find(C + "cat") if ser.find(C + "cat") is not None else ser.find(C + "xVal")
            cats = [c if c is not None else "" for c in _source(cat)]
            xs_all.append(cats)
            if len(cats) > len(categories):
                categories = cats
            if kind in LINE_KINDS:
                entry["kind"] = gk
            if _is_secondary(roles, g):
                entry["axis"] = "secondary"
            series.append(entry)
    series = series[:MAX_SERIES]
    n = max([len(categories)] + [len(s["values"]) for s in series])
    categories = categories + [""] * (n - len(categories))
    for s, xs in zip(series, xs_all):
        s["values"] += [None] * (n - len(s["values"]))
        if "sizes" in s:
            s["sizes"] += [None] * (n - len(s["sizes"]))
        if kind in ("scatter", "bubble") and xs and xs + [""] * (n - len(xs)) != categories:
            s["xs"] = xs + [""] * (n - len(xs))
    legend = chart.find(C + "legend")
    deleted = _val(chart.find(C + "autoTitleDeleted"), "0") == "1"
    title_el = chart.find(C + "title")
    title = "" if deleted and title_el is None else _title_text(title_el)

    def axis_title(role: str) -> str:
        ax = roles.get(role)
        t = ax.find(C + "title") if ax is not None else None
        return _rich_text(t.find(C + "tx")) if t is not None and t.find(C + "tx") is not None else ""

    horizontal = kind == "bar"
    cat_t, val_t = axis_title("cat"), axis_title("val")
    labels, label_opts = _label_model(groups)
    axes = {role: _read_axis(ax) for role, ax in roles.items() if role in ("cat", "val", "val2")}
    bar = next((g for g in groups if _local(g.tag) in ("barChart", "bar3DChart")), None)
    pie = next((g for g in groups if _local(g.tag) in ("pieChart", "doughnutChart", "pie3DChart")), None)
    bub = next((g for g in groups if _local(g.tag) == "bubbleChart"), None)

    def opt(el: ET.Element | None, tag: str) -> float | int | None:
        e = el.find(C + tag) if el is not None else None
        return _num_json(_num(_val(e))) if e is not None else None

    sp_area = _sp_style(root.find(C + "spPr"))
    sp_plot = _sp_style(plot.find(C + "spPr"))
    # a combination the editor can write again: bars / lines / areas, at most one secondary axis, one bar direction
    bar_dirs = {_group_kind(g) for g in groups if _local(g.tag) == "barChart"}
    representable = (kind in LINE_KINDS and kinds_seen <= set(LINE_KINDS) and len(bar_dirs) <= 1
                     and not any(_local(g.tag).endswith("3DChart") for g in groups)
                     and not (kind == "bar" and kinds_seen != {"bar"})) or (len(groups) == 1 and kind in TYPES)
    is3d = any(_local(g.tag).endswith("3DChart") or _local(g.tag) in _SURFACE for g in groups)
    shape = None
    if kind in ("col", "bar") and is3d:
        found = first.find(C + "shape")
        if found is None:
            found = first.find(f"{C}ser/{C}shape")
        shape = _val(found) if _val(found) in SHAPES else "box"
    gap_depth = first.find(C + "gapDepth")
    model = {"type": kind, "style": style, "grouping": _grouping(first) if kind in LINE_KINDS or kind == "stock" else "clustered",
             "is3d": is3d, "view3d": _read_view3d(chart.find(C + "view3D"), kind) if is3d else None, "shape": shape,
             "gapDepth": _num_json(_num(_val(gap_depth))) if is3d and gap_depth is not None else None,
             "link": _read_link(root), "title": title, "titleSize": _font_size(title_el),
             "legend": _val(legend.find(C + "legendPos"), "r") if legend is not None else "",
             "legendOverlay": _on(legend.find(C + "overlay"), False) if legend is not None else False,
             "legendSize": _font_size(legend.find(C + "txPr")) if legend is not None else None,
             "labels": labels, "labelOpts": label_opts, "categories": categories, "series": series,
             "readonlyType": (kind in ("other", "surface") or not representable or name == "ofPieChart"
                              or (is3d and (len(groups) != 1 or kind not in TYPES_3D))),
             "xTitle": val_t if horizontal else cat_t, "yTitle": cat_t if horizontal else val_t,
             "y2Title": axis_title("val2"), "axes": axes,
             "chartArea": sp_area, "plotArea": sp_plot,
             "gapWidth": opt(bar, "gapWidth"), "overlap": opt(bar, "overlap"),
             "firstSliceAng": opt(pie, "firstSliceAng"), "holeSize": opt(pie, "holeSize"),
             "bubbleScale": opt(bub, "bubbleScale")}
    return normalize(model)


# ---------------------------------------------------------------------------
# Writing: the API of the other modules (kept lazy: the modules below import this one)
# ---------------------------------------------------------------------------


def build_chart_xml(chart: dict) -> bytes:
    """A complete chart part for the model, in the form 한글 writes (see ``chart_build``)."""
    from .chart_build import build_chart_xml as f
    return f(chart)


def default_chart(kind: str = "col", style: str = "") -> dict:
    """The starting data of a new chart (한글's own default: 4 categories, 3 series)."""
    from .chart_build import default_chart as f
    return f(kind, style)


def apply_chart(xml: bytes, old: dict, new: dict) -> bytes:
    """The chart part with the editor's changes, in place (see ``chart_patch``)."""
    from .chart_patch import apply_chart as f
    return f(xml, old, new)


def same_form(old: dict, new: dict) -> bool:
    """True when ``new`` differs from ``old`` without a change of the kind of chart (so it can be patched in place)."""
    from .chart_patch import same_form as f
    return f(old, new)


# ---------------------------------------------------------------------------
# The old binary chart (한글 Neo ``Contents`` stream)
# ---------------------------------------------------------------------------


def legacy_chart(contents: bytes) -> dict | None:
    """The data grid of an old-style chart, or ``None``.

    [추정] The published chart document only lists the properties of the chart objects; how a ``Contents`` stream
    is laid out comes from looking at ``basic_차트.hwp``: after the class names (``VtDataGrid``, ``VtString``,
    ``VtInteger``...) the grid is a flat list of cells ``u32 kind`` + payload: kind 5 = string
    (``u16 length`` + the text as ANSI, NUL, UTF-16 NUL...), kind 7 = integer (``i32``), each cell followed by
    ``06 00 00 00 04 00 00 00 <u32 serial>``. The first strings are the column labels, then every row is its
    label followed by one integer per column. The chart kind is not read; it is shown as columns.
    """
    start = contents.find(b"VtString\x00")
    if start < 0:
        return None
    tokens: list[tuple[str, object]] = []
    d = contents
    at = start + len(b"VtString\x00") + 2  # the class version; the first string follows without its kind word

    def string(pos: int) -> int | None:
        (n,) = struct.unpack_from("<H", d, pos)
        raw = d[pos + 2:pos + 2 + n]
        if n == 0 or len(raw) < n:
            return None
        tokens.append(("s", raw.split(b"\x00")[0].decode("cp949", "replace")))
        return pos + 2 + n

    try:
        nxt = string(at)
        if nxt is None:
            return None
        at = nxt
        while at + 8 <= len(d) and len(tokens) < 100000:
            (kind,) = struct.unpack_from("<I", d, at)
            if kind == 5:
                nxt = string(at + 4)
                if nxt is None:
                    break
                at = nxt
            elif kind == 7:
                if d[at + 6:at + 8] == b"Vt":  # the first integer comes with its class name and version
                    (n,) = struct.unpack_from("<H", d, at + 4)
                    at += 2 + n + 2
                tokens.append(("i", struct.unpack_from("<i", d, at + 4)[0]))
                at += 8
            elif kind == 6:
                (ref,) = struct.unpack_from("<I", d, at + 4)
                if ref == 4:
                    at += 12  # a known class: id 4 and a serial number
                else:
                    (n,) = struct.unpack_from("<H", d, at + 4)  # a first use: class name and version, then 4 + serial
                    at += 4 + 2 + n + 2 + 8 if 0 < n < 64 else 1
            else:
                at += 1  # the stray byte after a string, or data we do not know: look at the next byte
    except (struct.error, IndexError):
        return None
    lead = 0
    while lead < len(tokens) and tokens[lead][0] == "s":
        lead += 1
    rows, cur = [], None
    for kind, value in tokens[max(lead - 1, 0):]:  # the last leading string is the first row's label
        if kind == "s":
            cur = [value, []]
            rows.append(cur)
        elif cur is not None:
            cur[1].append(value)
    strings_first = [v for _, v in tokens[:max(lead - 1, 0)]]
    if not rows or not any(r[1] for r in rows):
        return None
    ncols = max(len(r[1]) for r in rows)
    if ncols == 0 or ncols > MAX_SERIES or len(rows) > MAX_CATEGORIES:
        return None
    names = strings_first[:ncols] if len(strings_first) >= ncols else [f"계열 {k + 1}" for k in range(ncols)]
    # columns as series, rows as categories
    series = [{"name": names[k], "values": [r[1][k] if k < len(r[1]) else None for r in rows], "color": None}
              for k in range(ncols)]
    return {"type": "col", "grouping": "clustered", "title": "", "legend": "r", "labels": False,
            "categories": [r[0] for r in rows], "series": series, "readonlyType": True, "legacy": True,
            "xTitle": "", "yTitle": ""}
