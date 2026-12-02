"""한글 charts: the DrawingML chart part ↔ a small editable model, new charts, and the old binary chart's data.

A chart of 한글 2018 or later is an OOXML chart document (root ``c:chartSpace``, ISO/IEC 29500 DrawingML Chart) with
the 한글 style extension ``ho:hncChartStyle`` [스펙: HWP 5.0 4.3.9.6 "차트 개체"; 관찰: hwpx-docs project notes
CH02-CH11 on files saved by 한글 2024]. It lives in

* HWPX: the part ``Chart/chartN.xml``, referenced by ``hp:chart@chartIDRef`` (the part is *not* listed in the
  manifest), and
* HWP 5.0: the stream ``OOXMLChartContents`` of the chart's OLE compound file (next to the old ``Contents``).

The data lives in the caches of the part (``c:strCache`` / ``c:numCache``); the formulas (``Sheet1!$B$2:$B$5``)
point at a sheet that is not in the file and 한글 draws from the caches.

The model used by the editor (JSON)::

    {"type": "col" | "bar" | "line" | "area" | "pie" | "doughnut" | "other",
     "grouping": "clustered" | "stacked", "title": str ("" = none), "legend": "" | "r" | "l" | "t" | "b",
     "labels": bool (data labels), "categories": [str], "readonlyType": bool,
     "series": [{"name": str, "values": [float | None], "color": "#rrggbb" | None}],
     "xTitle": str, "yTitle": str}

``other`` is a chart kind we do not edit (scatter, radar, bubble, stock, surface): its data can still be changed in
place, its kind cannot. ``legacy`` is set on charts read from the old ``Contents`` stream (never written back).
"""

from __future__ import annotations

import math
import re
import struct
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from .hwpx import xmltree

C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
C = "{%s}" % C_NS
A = "{%s}" % A_NS

TYPES = ("col", "bar", "line", "area", "pie", "doughnut")
PALETTE = ["4472c4", "ed7d31", "a5a5a5", "ffc000", "5b9bd5", "70ad47", "264478", "9e480e", "636363", "997300"]
DEFAULT_TITLE = "차트 제목"  # what 한글 draws for a title element without text
MAX_SERIES, MAX_CATEGORIES = 50, 500

_GROUPS = {"barChart": "bar", "bar3DChart": "bar", "lineChart": "line", "line3DChart": "line", "areaChart": "area",
           "area3DChart": "area", "pieChart": "pie", "pie3DChart": "pie", "doughnutChart": "doughnut",
           "ofPieChart": "pie"}
_OTHER = {"scatterChart", "radarChart", "bubbleChart", "stockChart", "surfaceChart", "surface3DChart"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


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


def _points(cache: ET.Element | None) -> list[str | None]:
    """The ``c:pt`` values of a string or number cache by index (``None`` for a missing index)."""
    if cache is None:
        return []
    n = int(_val(cache.find(C + "ptCount"), "0") or 0)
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


def _color(sp: ET.Element | None) -> str | None:
    if sp is None:
        return None
    for path in (A + "solidFill", f"{A}ln/{A}solidFill"):
        fill = sp.find(path)
        clr = fill.find(A + "srgbClr") if fill is not None else None
        if clr is not None and re.fullmatch(r"[0-9a-fA-F]{6}", clr.get("val", "")):
            return "#" + clr.get("val").lower()
    return None


def _groups(plot: ET.Element) -> list[ET.Element]:
    return [g for g in plot if _local(g.tag) in _GROUPS or _local(g.tag) in _OTHER]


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
    kind = _GROUPS.get(name, "other")
    if kind == "bar":
        kind = "bar" if _val(first.find(C + "barDir"), "col") == "bar" else "col"
    grouping = "stacked" if _val(first.find(C + "grouping")) in ("stacked", "percentStacked") else "clustered"
    series, categories = [], []
    labels = False
    for g in groups:
        if first.find(C + "dLbls") is not None or g.find(C + "dLbls") is not None:
            labels |= _show_value(g.find(C + "dLbls"))
        for ser in g.findall(C + "ser"):
            cat = ser.find(C + "cat")
            if cat is None:
                cat = ser.find(C + "xVal")
            vals = ser.find(C + "val")
            if vals is None:
                vals = ser.find(C + "yVal")
            if vals is None:
                vals = ser.find(C + "bubbleSize")
            cats = [c if c is not None else "" for c in _source(cat)]
            if len(cats) > len(categories):
                categories = cats
            tx = _source(ser.find(C + "tx"))
            labels |= _show_value(ser.find(C + "dLbls"))
            entry = {"name": (tx[0] if tx and tx[0] is not None else ""),
                     "values": [_num_json(_num(v)) for v in _source(vals)], "color": _color(ser.find(C + "spPr"))}
            pts = [_color(d.find(C + "spPr")) for d in ser.findall(C + "dPt")]
            if any(pts):
                entry["pointColors"] = pts
            series.append(entry)
    n = max([len(categories)] + [len(s["values"]) for s in series])
    categories += [""] * (n - len(categories))
    for s in series:
        s["values"] += [None] * (n - len(s["values"]))
    legend = chart.find(C + "legend")
    deleted = _val(chart.find(C + "autoTitleDeleted"), "0") == "1"
    title = "" if deleted and chart.find(C + "title") is None else _title_text(chart.find(C + "title"))

    def axis_title(tag: str) -> str:
        ax = plot.find(C + tag)
        t = ax.find(C + "title") if ax is not None else None
        return _rich_text(t.find(C + "tx")) if t is not None and t.find(C + "tx") is not None else ""

    horizontal = kind == "bar"
    cat_ax_title, val_ax_title = axis_title("catAx"), axis_title("valAx")
    return {"type": kind, "grouping": grouping, "title": title,
            "legend": _val(legend.find(C + "legendPos"), "r") if legend is not None else "",
            "labels": labels, "categories": categories, "series": series[:MAX_SERIES],
            "readonlyType": kind == "other" or len(groups) > 1 or name.endswith("3DChart") or name == "ofPieChart",
            "xTitle": val_ax_title if horizontal else cat_ax_title, "yTitle": cat_ax_title if horizontal else val_ax_title}


def _show_value(d: ET.Element | None) -> bool:
    if d is None:
        return False
    return any(_val(d.find(C + k), "0") in ("1", "true") for k in ("showVal", "showPercent"))


# ---------------------------------------------------------------------------
# New charts
# ---------------------------------------------------------------------------


def _cell(col: int, row: int) -> str:
    return f"${chr(ord('A') + col)}${row}"


def _str_cache(values: list[str]) -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{escape(v)}</c:v></c:pt>' for i, v in enumerate(values))
    return f'<c:strCache><c:ptCount val="{len(values)}"/>{pts}</c:strCache>'


def _num_cache(values: list[float | None]) -> str:
    pts = "".join(f'<c:pt idx="{i}"><c:v>{_fmt(v)}</c:v></c:pt>' for i, v in enumerate(values) if v is not None)
    return f'<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="{len(values)}"/>{pts}</c:numCache>'


def _fmt(v: float) -> str:
    return str(int(v)) if v == int(v) and abs(v) < 1e15 else repr(float(v))


def _rich(text: str, size: int | None = None, bold: bool = False) -> str:
    sz = f' sz="{size}"' if size else ""
    b = ' b="1"' if bold else ""
    paras = "".join(
        f'<a:p><a:pPr><a:defRPr{sz}{b}/></a:pPr><a:r><a:rPr lang="ko-KR"{sz}{b}/><a:t>{escape(line)}</a:t></a:r></a:p>'
        for line in (text.split("\n") or [""]))
    return f'<c:tx><c:rich><a:bodyPr/>{paras}</c:rich></c:tx>'


def series_color(chart: dict, k: int) -> str:
    c = chart["series"][k].get("color") if k < len(chart["series"]) else None
    return (c or "#" + PALETTE[k % len(PALETTE)]).lstrip("#").lower()


def _ser_xml(chart: dict, k: int) -> str:
    kind = chart["type"]
    s = chart["series"][k]
    n = len(chart["categories"])
    col = chr(ord("B") + k)
    tx = (f'<c:tx><c:strRef><c:f>Sheet1!{_cell(k + 1, 1)}</c:f>{_str_cache([s["name"]])}</c:strRef></c:tx>')
    color = series_color(chart, k)
    if kind in ("line",):
        sp = (f'<c:spPr><a:ln w="28575" cap="rnd"><a:solidFill><a:srgbClr val="{color}"/></a:solidFill><a:round/></a:ln></c:spPr>'
              f'<c:marker><c:symbol val="circle"/><c:size val="5"/><c:spPr><a:solidFill><a:srgbClr val="{color}"/></a:solidFill>'
              f'</c:spPr></c:marker>')
    else:
        sp = f'<c:spPr><a:solidFill><a:srgbClr val="{color}"/></a:solidFill></c:spPr>'
    extra = ""
    if kind in ("pie", "doughnut"):
        sp = ""
        extra = "".join(f'<c:dPt><c:idx val="{i}"/><c:bubble3D val="0"/><c:spPr><a:solidFill><a:srgbClr val="'
                        f'{PALETTE[i % len(PALETTE)]}"/></a:solidFill></c:spPr></c:dPt>' for i in range(n))
    inv = '<c:invertIfNegative val="0"/>' if kind in ("col", "bar") else ""
    labels = _dlbls() if chart.get("labels") else ""
    cat = (f'<c:cat><c:strRef><c:f>Sheet1!$A$2:$A${n + 1}</c:f>{_str_cache(chart["categories"])}</c:strRef></c:cat>')
    val = (f'<c:val><c:numRef><c:f>Sheet1!${col}$2:${col}${n + 1}</c:f>{_num_cache(s["values"])}</c:numRef></c:val>')
    smooth = '<c:smooth val="0"/>' if kind == "line" else ""
    return (f'<c:ser><c:idx val="{k}"/><c:order val="{k}"/>{tx}{sp}{inv}{extra}{labels}{cat}{val}{smooth}</c:ser>')


def _dlbls() -> str:
    return ('<c:dLbls><c:showLegendKey val="0"/><c:showVal val="1"/><c:showCatName val="0"/><c:showSerName val="0"/>'
            '<c:showPercent val="0"/><c:showBubbleSize val="0"/></c:dLbls>')


def build_chart_xml(chart: dict) -> bytes:
    """A complete chart part for the model (bar/column, line, area, pie, doughnut), in the form 한글 writes."""
    kind = chart["type"]
    if kind not in TYPES:
        raise ValueError(f"cannot write a {kind!r} chart")
    series = "".join(_ser_xml(chart, k) for k in range(len(chart["series"])))
    ax1, ax2 = "209644262", "481900647"
    ids = f'<c:axId val="{ax1}"/><c:axId val="{ax2}"/>'
    stacked = chart.get("grouping") == "stacked"
    if kind in ("col", "bar"):
        group = (f'<c:barChart><c:barDir val="{"bar" if kind == "bar" else "col"}"/>'
                 f'<c:grouping val="{"stacked" if stacked else "clustered"}"/><c:varyColors val="0"/>{series}'
                 f'<c:gapWidth val="150"/><c:overlap val="{100 if stacked else 0}"/>{ids}</c:barChart>')
    elif kind == "line":
        group = (f'<c:lineChart><c:grouping val="{"stacked" if stacked else "standard"}"/><c:varyColors val="0"/>{series}'
                 f'<c:marker val="1"/>{ids}</c:lineChart>')
    elif kind == "area":
        group = (f'<c:areaChart><c:grouping val="{"stacked" if stacked else "standard"}"/><c:varyColors val="0"/>{series}{ids}'
                 f'</c:areaChart>')
    elif kind == "pie":
        group = f'<c:pieChart><c:varyColors val="1"/>{series}<c:firstSliceAng val="0"/></c:pieChart>'
    else:
        group = f'<c:doughnutChart><c:varyColors val="1"/>{series}<c:firstSliceAng val="0"/><c:holeSize val="50"/></c:doughnutChart>'
    axes = ""
    if kind not in ("pie", "doughnut"):
        horizontal = kind == "bar"

        def title(text: str) -> str:
            return f"<c:title>{_rich(text, 1000)}<c:overlay val=\"0\"/></c:title>" if text else ""

        cross = "midCat" if kind == "area" else "between"
        axes = (f'<c:catAx><c:axId val="{ax1}"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/>'
                f'<c:axPos val="{"l" if horizontal else "b"}"/>{title(chart.get("xTitle", ""))}'
                f'<c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>'
                f'<c:crossAx val="{ax2}"/><c:crosses val="autoZero"/><c:auto val="1"/><c:lblAlgn val="ctr"/>'
                f'<c:lblOffset val="100"/><c:noMultiLvlLbl val="0"/></c:catAx>'
                f'<c:valAx><c:axId val="{ax2}"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/>'
                f'<c:axPos val="{"b" if horizontal else "l"}"/><c:majorGridlines/>{title(chart.get("yTitle", ""))}'
                f'<c:numFmt formatCode="General" sourceLinked="1"/><c:majorTickMark val="out"/><c:minorTickMark val="none"/>'
                f'<c:tickLblPos val="nextTo"/><c:crossAx val="{ax1}"/><c:crosses val="autoZero"/>'
                f'<c:crossBetween val="{cross}"/></c:valAx>')
    title_xml = ""
    if chart.get("title"):
        title_xml = f'<c:title>{_rich(chart["title"], 1400, True)}<c:overlay val="0"/></c:title>'
    legend = chart.get("legend") or ""
    legend_xml = f'<c:legend><c:legendPos val="{legend}"/><c:overlay val="0"/></c:legend>' if legend else ""
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
        f'<c:chartSpace xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'xmlns:a="{A_NS}" xmlns:c="{C_NS}"><c:date1904 val="0"/><c:roundedCorners val="0"/>'
        f'<c:chart>{title_xml}<c:autoTitleDeleted val="{0 if title_xml else 1}"/><c:plotArea><c:layout/>{group}{axes}'
        f'<c:spPr><a:noFill/><a:ln w="9525"><a:noFill/></a:ln></c:spPr></c:plotArea>{legend_xml}'
        f'<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart>'
        f'<c:txPr><a:bodyPr/><a:p><a:pPr><a:defRPr sz="1000" b="0" i="0" u="none"><a:latin typeface="함초롬돋움"/>'
        f'<a:ea typeface="함초롬돋움"/><a:cs typeface="함초롬돋움"/><a:sym typeface="함초롬돋움"/></a:defRPr></a:pPr>'
        f'<a:endParaRPr/></a:p></c:txPr>'
        f'<c:extLst><c:ext uri="CC8EB2C9-7E31-499d-B8F2-F6CE61031016"><ho:hncChartStyle '
        f'xmlns:ho="http://schemas.haansoft.com/office/8.0" layoutIndex="-1" colorIndex="0" styleIndex="0"/></c:ext>'
        f'</c:extLst></c:chartSpace>')
    return xml.encode("utf-8")


def default_chart(kind: str = "col") -> dict:
    """The starting data of a new chart (한글's own default: 4 categories, 3 series)."""
    pie = kind in ("pie", "doughnut")
    cats = ["항목 1", "항목 2", "항목 3", "항목 4"]
    data = [[4.3, 2.5, 3.5, 4.5], [2.4, 4.4, 1.8, 2.8], [2, 2, 3, 5]]
    series = [{"name": f"계열 {k + 1}", "values": v, "color": None} for k, v in enumerate(data[:1] if pie else data)]
    return {"type": kind, "grouping": "clustered", "title": "", "legend": "r", "labels": False, "categories": cats,
            "series": series, "readonlyType": False, "xTitle": "", "yTitle": ""}


# ---------------------------------------------------------------------------
# Edits in place
# ---------------------------------------------------------------------------


def same_form(old: dict, new: dict) -> bool:
    """True when ``new`` differs from ``old`` only in data, title, legend and labels (editable in place)."""
    return old["type"] == new["type"] and old.get("grouping") == new.get("grouping") and (
        old.get("xTitle", "") == new.get("xTitle", "") and old.get("yTitle", "") == new.get("yTitle", ""))


class _Tree:
    def __init__(self, data: bytes) -> None:
        self.part = xmltree.parse(data)
        self.root = self.part.root

    def el(self, parent: ET.Element, local: str, index: int | None = None, ns: str = C_NS, **attrs: str) -> ET.Element:
        tag = "{%s}%s" % (ns, local)
        e = ET.Element(tag, {k: str(v) for k, v in attrs.items()})
        self.part.prefix_for(ns)
        if index is None:
            parent.append(e)
        else:
            parent.insert(index, e)
        return e


def _set_str_cache(t: _Tree, holder: ET.Element, ref_tag: str, values: list[str], formula: str, kind: str = "str") -> None:
    """Rewrite ``holder`` (c:cat / c:tx / c:val) as ``*Ref`` with the formula and a cache of the values."""
    for child in list(holder):
        holder.remove(child)
    ref = t.el(holder, ref_tag)
    f = t.el(ref, "f")
    f.text = formula
    cache = t.el(ref, "strCache" if kind == "str" else "numCache")
    if kind == "num":
        fc = t.el(cache, "formatCode")
        fc.text = "General"
    t.el(cache, "ptCount", val=len(values))
    for i, v in enumerate(values):
        if v is None:
            continue
        pt = t.el(cache, "pt", idx=i)
        t.el(pt, "v").text = v if kind == "str" else _fmt(v)


def _ser_insert_at(ser: ET.Element, names: tuple[str, ...]) -> int:
    """Index where a child that must come before the first of ``names`` goes."""
    for i, c in enumerate(ser):
        if _local(c.tag) in names:
            return i
    return len(ser)


def apply_chart(xml: bytes, old: dict, new: dict) -> bytes:
    """The chart part with the editor's changes: formatting stays, data, title, legend and labels follow ``new``.

    A different kind or grouping rebuilds the chart from the model (:func:`build_chart_xml`)."""
    if not same_form(old, new):
        if old.get("readonlyType") or new["type"] not in TYPES:
            raise ValueError("this chart's kind cannot be changed")
        return build_chart_xml(new)
    t = _Tree(xml)
    chart = t.root.find(C + "chart")
    plot = chart.find(C + "plotArea")
    groups = _groups(plot)
    sers: list[tuple[ET.Element, ET.Element]] = [(g, s) for g in groups for s in g.findall(C + "ser")]
    # series count: drop from the end, or copy the last one of the last group
    while len(sers) > len(new["series"]) and len(sers) > 1:
        g, s = sers.pop()
        g.remove(s)
    while len(sers) < len(new["series"]):
        g, last = sers[-1]
        s = _clone(last)
        g.insert(list(g).index(last) + 1, s)
        sers.append((g, s))
    n = len(new["categories"])
    pie = new["type"] in ("pie", "doughnut")
    for k, (g, s) in enumerate(sers):
        ser = new["series"][k]
        s.find(C + "idx").set("val", str(k))
        order = s.find(C + "order")
        if order is not None:
            order.set("val", str(k))
        col = chr(ord("B") + k)
        tx = s.find(C + "tx")
        if tx is None:
            tx = t.el(s, "tx", index=_ser_insert_at(s, ("spPr", "invertIfNegative", "pictureOptions", "dPt", "dLbls",
                                                         "marker", "cat", "val", "xVal", "yVal")))
        _set_str_cache(t, tx, "strRef", [ser["name"]], f"Sheet1!{_cell(k + 1, 1)}")
        catname = "xVal" if s.find(C + "xVal") is not None else "cat"
        cat = s.find(C + catname)
        if cat is None:
            cat = t.el(s, "cat", index=_ser_insert_at(s, ("val", "smooth", "yVal")))
        _set_str_cache(t, cat, "strRef", new["categories"], f"Sheet1!$A$2:$A${n + 1}")
        valname = "yVal" if s.find(C + "yVal") is not None else "val"
        val = s.find(C + valname)
        if val is None:
            val = t.el(s, "val", index=_ser_insert_at(s, ("smooth", "shape")))
        _set_str_cache(t, val, "numRef", ser["values"], f"Sheet1!${col}$2:${col}${n + 1}", "num")
        # colours: a new series gets the next palette colour; a changed colour is written
        if ser.get("color") and ser["color"] != _color(s.find(C + "spPr")):
            _set_color(t, s, ser["color"], _local(g.tag) == "lineChart")
        # one colour per slice of a pie when the categories grew
        if pie:
            dpts = s.findall(C + "dPt")
            for d in dpts[n:]:
                s.remove(d)
            for i in range(len(dpts), n):
                have = s.findall(C + "dPt")
                at = list(s).index(have[-1]) + 1 if have else _ser_insert_at(s, ("dLbls", "cat", "val"))
                d = t.el(s, "dPt", index=at)
                t.el(d, "idx", val=i)
                t.el(d, "bubble3D", val=0)
                sp = t.el(d, "spPr")
                fill = t.el(sp, "solidFill", ns=A_NS)
                t.el(fill, "srgbClr", ns=A_NS, val=PALETTE[i % len(PALETTE)])
        _set_labels(t, s, bool(new.get("labels")))
    for g in groups:
        for d in g.findall(C + "dLbls"):
            g.remove(d)
    _set_title(t, chart, new["title"], old["title"])
    _set_legend(t, chart, new.get("legend") or "")
    return t.part.to_bytes()


def _clone(el: ET.Element) -> ET.Element:
    import copy
    return copy.deepcopy(el)


def _set_color(t: _Tree, ser: ET.Element, color: str, line: bool) -> None:
    sp = ser.find(C + "spPr")
    if sp is None:
        sp = t.el(ser, "spPr", index=_ser_insert_at(ser, ("invertIfNegative", "marker", "dPt", "dLbls", "cat", "val")))
    holder = sp
    if line:
        holder = sp.find(A + "ln")
        if holder is None:
            holder = t.el(sp, "ln", ns=A_NS)
    for old in holder.findall(A + "solidFill"):
        holder.remove(old)
    fill = t.el(holder, "solidFill", ns=A_NS, index=0)
    t.el(fill, "srgbClr", ns=A_NS, val=color.lstrip("#").lower())


def _set_labels(t: _Tree, ser: ET.Element, on: bool) -> None:
    for d in ser.findall(C + "dLbls"):
        if on and _show_value(d):
            return
        ser.remove(d)
    if on:
        d = t.el(ser, "dLbls", index=_ser_insert_at(ser, ("trendline", "errBars", "cat", "val", "xVal", "yVal")))
        for tag, v in (("showLegendKey", 0), ("showVal", 1), ("showCatName", 0), ("showSerName", 0), ("showPercent", 0),
                       ("showBubbleSize", 0)):
            t.el(d, tag, val=v)


def _set_title(t: _Tree, chart: ET.Element, text: str, old: str) -> None:
    title = chart.find(C + "title")
    deleted = chart.find(C + "autoTitleDeleted")
    if text == old:
        return
    if not text:
        if title is not None:
            chart.remove(title)
        if deleted is None:
            deleted = t.el(chart, "autoTitleDeleted", index=_ser_insert_at(chart, ("pivotFmts", "view3D", "floor", "sideWall",
                                                                                   "backWall", "plotArea")))
        deleted.set("val", "1")
        return
    if title is None:
        title = t.el(chart, "title", index=0)
        t.el(title, "overlay", val=0)
    for child in list(title):
        if _local(child.tag) in ("tx", "txPr"):
            title.remove(child)
    tx = t.el(title, "tx", index=0)
    rich = t.el(tx, "rich")
    t.el(rich, "bodyPr", ns=A_NS)
    for line in text.split("\n"):
        p = t.el(rich, "p", ns=A_NS)
        r = t.el(p, "r", ns=A_NS)
        t.el(r, "rPr", ns=A_NS, lang="ko-KR")
        t.el(r, "t", ns=A_NS).text = line
    if deleted is not None:
        deleted.set("val", "0")


def _set_legend(t: _Tree, chart: ET.Element, pos: str) -> None:
    legend = chart.find(C + "legend")
    if not pos:
        if legend is not None:
            chart.remove(legend)
        return
    if legend is None:
        plot = chart.find(C + "plotArea")
        legend = t.el(chart, "legend", index=list(chart).index(plot) + 1)
        t.el(legend, "legendPos", val=pos)
        t.el(legend, "overlay", val=0)
        return
    lp = legend.find(C + "legendPos")
    if lp is None:
        lp = t.el(legend, "legendPos", index=0)
    lp.set("val", pos)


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
