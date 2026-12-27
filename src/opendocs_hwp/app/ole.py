"""OLE objects and charts in the editor, shared by the HWPX and HWP 5.0 adapters.

An OLE object is an object item (``inline``, ``width``, ``height``, ``pos``... as in objects.py) of ``kind == "ole"``
with these extra fields::

    {"kind": "ole", ..., "className": "PBrush", "src": "ole~<id>", "chart": {...}}

``src`` names the picture of the object; ``GET /api/doc/<id>/bin/<src>`` serves it (an image as stored in the object,
an SVG made from its metafile, or a placeholder with the class name). Objects are drawn like pictures, so they are
selected, moved and resized with the picture code of the editor (placement and size follow objects.py; they cannot be
turned, cropped or captioned).

A chart carries ``chart`` (the model of ``opendocs_hwp.chart``: ``type``, ``grouping``, ``title``, ``legend``,
``labels``, ``categories``, ``series``) and is drawn by the editor itself from that data. The editor may change the
whole model; only what differs from the exported value is written back, into the chart part (HWPX) or the chart
stream of the OLE storage (HWP 5.0). A chart read from the old ``Contents`` stream (``legacy``) is shown, not edited.

A new chart follows the new-control protocol (common.py): ``{"tmp", "cs", "kind": "ole", "inline": true, "width",
"height", "chart": {...}}``; the adapter builds a chart object from the model (``hp:switch`` > ``hp:case`` > ``hp:chart``
and the part ``Chart/chartN.xml`` in HWPX; an OLE storage with ``OOXMLChartContents`` in HWP 5.0).
"""

from __future__ import annotations

import copy
import math

from .. import chart as CH
from .. import ole as OLE
from .. import ole_embed as EMB
from .common import EditError

MAX_TITLE = 200
MAX_NAME = 100
MAX_ABS = 1e15
LEGENDS = CH.LEGENDS
GROUPINGS = CH.GROUPINGS
HEX = "0123456789abcdefABCDEF"
#: ``c:dLblPos`` values a series of each kind accepts (Office refuses a file that has another one)
LABEL_POS = {"clustered": ("ctr", "inEnd", "inBase", "outEnd"), "stacked": ("ctr", "inEnd", "inBase"),
             "line": ("ctr", "l", "r", "t", "b"), "pie": ("bestFit", "ctr", "inEnd", "outEnd")}


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) < MAX_ABS


def _text(v: object, what: str, limit: int) -> str:
    if not isinstance(v, str) or len(v) > limit:
        raise EditError(f"bad {what}")
    if any(ord(c) < 32 and c not in "\n\t" or 0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in v):
        raise EditError(f"{what} has characters that cannot be stored")
    return v


def _color(v: object, what: str, none_ok: bool = True, word: bool = True) -> str | None:
    if v is None and none_ok:
        return None
    if word and v == "none":
        return "none"
    if not (isinstance(v, str) and len(v) == 7 and v[0] == "#" and all(c in HEX for c in v[1:])):
        raise EditError(f"bad {what}")
    return v.lower()


def _number(v: object, what: str, lo: float, hi: float, integer: bool = False) -> float | int | None:
    if v is None:
        return None
    if not _is_num(v) or not lo <= v <= hi or (integer and v != int(v)):
        raise EditError(f"bad {what}: a number from {lo:g} to {hi:g} is needed")
    return int(v) if integer or v == int(v) else v


def _bool(v: object, what: str) -> bool:
    if not isinstance(v, bool):
        raise EditError(f"{what} must be true or false")
    return v


def _style(v: object, what: str) -> dict:
    if v is None:
        return CH.empty_style()
    if not isinstance(v, dict):
        raise EditError(f"bad {what}")
    dash = v.get("dash")
    if dash is not None and dash not in CH.DASHES:
        raise EditError(f"bad {what} dash")
    return {"fill": _color(v.get("fill"), f"{what} fill"), "line": _color(v.get("line"), f"{what} line"),
            "lineWidth": _number(v.get("lineWidth"), f"{what} line width", 0, 1584), "dash": dash}


def _axis(v: object, role: str, kind: str) -> dict:
    if not isinstance(v, dict):
        raise EditError("bad axis")
    out = {}
    for k in ("min", "max", "major", "minor"):
        out[k] = _number(v.get(k), f"axis {k}", -MAX_ABS, MAX_ABS)
    if out["min"] is not None and out["max"] is not None and out["min"] >= out["max"]:
        raise EditError("the axis minimum must be less than the maximum")
    for k in ("major", "minor"):
        if out[k] is not None and out[k] <= 0:
            raise EditError(f"the axis {k} unit must be positive")
    out["numFmt"] = v.get("numFmt")
    if out["numFmt"] is not None:
        out["numFmt"] = _text(out["numFmt"], "number format", 100)
    base = CH.default_axis(role, kind)
    for k in ("reverse", "log", "gridMajor", "gridMinor", "line", "hidden"):
        out[k] = _bool(v.get(k, base[k]), f"axis {k}")
    if out["log"]:
        if role == "cat" and kind not in ("scatter", "bubble"):
            raise EditError("a category axis cannot be logarithmic")
        if (out["min"] is not None and out["min"] <= 0) or (out["max"] is not None and out["max"] <= 0):
            raise EditError("a logarithmic axis needs a positive range")
    for k, allowed in (("majorTick", CH.TICKS), ("minorTick", CH.TICKS), ("labelPos", CH.LABEL_POS)):
        out[k] = v.get(k, base[k])
        if out[k] not in allowed:
            raise EditError(f"bad axis {k}")
    out["size"] = _number(v.get("size"), "axis font size", 1, 400)
    return out


def _view3d(v: object, kind: str) -> dict:
    if v is None:
        return CH.default_view3d(kind)
    if not isinstance(v, dict):
        raise EditError("bad 3-D view")
    base = CH.default_view3d(kind)
    out = {}
    for key, (lo, hi) in CH.VIEW_LIMITS.items():
        value = _number(v.get(key, base[key]), f"3-D {key}", lo, hi, True)
        out[key] = base[key] if value is None and key != "hPercent" else value
    out["rAngAx"] = _bool(v.get("rAngAx", base["rAngAx"]), "right angle axes")
    return out


def _shape(v: object) -> str:
    if v is None:
        return "box"
    if v not in CH.SHAPES:
        raise EditError("bad bar shape")
    return v


def _link(v: object) -> dict | None:
    if v is None:
        return None
    if not CH.valid_link(v):
        raise EditError("bad table link")
    return dict(v)


def check_chart(chart: object, old: dict | None = None) -> dict:
    """The chart model as the editor sent it, checked and complete (``chart.normalize``); raises EditError. ``old`` is the
    exported one (a chart whose kind cannot be changed must keep it)."""
    if not isinstance(chart, dict):
        raise EditError("the chart has no data")
    kind = chart.get("type")
    if old is not None and old.get("legacy"):
        if chart == old:
            return copy.deepcopy(old)
        if chart.get("legacy"):
            raise EditError("a chart in the old 한글 format is edited by converting it to the new format")
        old = None  # converted: it becomes a new chart (the old ``Contents`` stream is dropped)
    if kind not in CH.TYPES and not (old is not None and kind == old.get("type")):
        raise EditError(f"unknown chart type {kind!r}")
    style = chart.get("style") or CH.DEFAULT_STYLE.get(kind, "")
    if kind in CH.STYLES:
        if style not in CH.STYLES[kind]:
            raise EditError("bad chart style")
    else:
        style = ""
    grouping = chart.get("grouping", "clustered")
    if old is not None and old.get("is3d") and kind == old.get("type") and kind not in CH.TYPES:
        is3d = True
    else:
        is3d = _bool(chart.get("is3d", False), "3-D")
        if is3d and kind not in CH.TYPES_3D:
            raise EditError("this kind of chart has no 3-D form")
    if grouping not in GROUPINGS and not (grouping == "standard" and is3d and kind in ("col", "bar")):
        raise EditError("bad chart grouping")
    if is3d and kind == "line" and grouping != "clustered":
        raise EditError("3-D lines are not stacked")
    if grouping != "clustered" and kind not in ("col", "bar", "line", "area") and not (old is not None and old.get("type") == kind):
        raise EditError("this kind of chart has no stacking")
    legend = chart.get("legend", "")
    if legend not in LEGENDS:
        raise EditError("bad legend position")
    cats, series = chart.get("categories"), chart.get("series")
    if not isinstance(cats, list) or not isinstance(series, list):
        raise EditError("the chart needs categories and series")
    if not 1 <= len(cats) <= CH.MAX_CATEGORIES or not 1 <= len(series) <= CH.MAX_SERIES:
        raise EditError("a chart needs 1 to %d categories and 1 to %d series" % (CH.MAX_CATEGORIES, CH.MAX_SERIES))
    if kind in ("pie", "doughnut") and len(series) != 1:
        raise EditError("a pie chart has one series")
    if kind == "stock" and len(series) not in (3, 4):
        raise EditError("a stock chart has 3 (high, low, close) or 4 (open, high, low, close) series")
    xy = kind in ("scatter", "bubble")
    cat_names = [_text(c, "category name", MAX_NAME) for c in cats]
    if xy:
        for c in cat_names:
            try:
                float(c)
            except ValueError:
                raise EditError("the x values of this chart must be numbers") from None
    secondary = False
    out_series = []
    for s in series:
        if not isinstance(s, dict) or not isinstance(s.get("values"), list) or len(s["values"]) != len(cats):
            raise EditError("every series needs one value per category")
        if not all(v is None or _is_num(v) for v in s["values"]):
            raise EditError("chart values must be numbers or empty")
        entry = {"name": _text(s.get("name", ""), "series name", MAX_NAME), "values": list(s["values"]),
                 "color": _color(s.get("color"), "series colour"), "line": _color(s.get("line"), "series line colour"),
                 "lineWidth": _number(s.get("lineWidth"), "series line width", 0, 1584)}
        dash = s.get("dash")
        if dash is not None and dash not in CH.DASHES:
            raise EditError("bad line dash")
        entry["dash"] = dash
        marker = s.get("marker")
        if marker is not None and marker not in CH.MARKERS:
            raise EditError("bad marker")
        entry["marker"] = marker
        entry["markerSize"] = _number(s.get("markerSize"), "marker size", 2, 72, True)
        entry["smooth"] = None if s.get("smooth") is None else _bool(s["smooth"], "smooth")
        entry["explosion"] = _number(s.get("explosion"), "explosion", 0, 400, True)
        axis = s.get("axis")
        if axis not in (None, "secondary"):
            raise EditError("bad series axis")
        if axis == "secondary":
            if kind not in ("col", "bar", "line", "area", "scatter", "bubble"):
                raise EditError("this kind of chart has no second value axis")
            secondary = True
        entry["axis"] = axis
        sk = s.get("kind")
        if sk is not None and sk not in CH.LINE_KINDS:
            raise EditError("bad series kind")
        if kind in CH.LINE_KINDS:
            if old is not None and old.get("type") != kind and sk == old.get("type"):
                sk = kind  # the kind of the whole chart changed (columns <-> bars): its series follow
            entry["kind"] = sk or kind
            if entry["kind"] != kind and (kind == "bar" or entry["kind"] == "bar"):
                raise EditError("a horizontal bar chart cannot be combined with other kinds")
        pcs = s.get("pointColors")
        if pcs is not None:
            if not isinstance(pcs, list) or len(pcs) > CH.MAX_CATEGORIES * 4:
                raise EditError("bad point colours")
            entry["pointColors"] = [_color(c, "point colour", word=False) for c in pcs]
            while entry["pointColors"] and entry["pointColors"][-1] is None:
                entry["pointColors"].pop()
            if not entry["pointColors"]:
                del entry["pointColors"]
        if kind == "bubble":
            sizes = s.get("sizes", s["values"])
            if (not isinstance(sizes, list) or len(sizes) != len(cats)
                    or not all(v is None or (_is_num(v) and v >= 0) for v in sizes)):
                raise EditError("bubble sizes must be numbers, one per x value")
            entry["sizes"] = list(sizes)
        xs = s.get("xs")
        if xs is not None:
            if not xy or not isinstance(xs, list) or len(xs) != len(cats):
                raise EditError("bad x values of a series")
            entry["xs"] = [_text(x, "x value", MAX_NAME) for x in xs]
            for x in entry["xs"]:
                try:
                    float(x)
                except ValueError:
                    raise EditError("the x values of this chart must be numbers") from None
        out_series.append(entry)
    if is3d and kind in CH.TYPES_3D:
        if secondary or any(s.get("kind", kind) != kind for s in out_series):
            raise EditError("a 3-D chart has one kind of series and one value axis")
    if secondary and all(s["axis"] == "secondary" for s in out_series):
        raise EditError("at least one series stays on the first value axis")
    # label options and the position they allow
    lo = chart.get("labelOpts") or {}
    if not isinstance(lo, dict):
        raise EditError("bad data label options")
    label_opts = {k: _bool(lo.get(k, d), f"data label {k}") for k, d in (("value", True), ("percent", False), ("category", False),
                                                                          ("series", False))}
    pos = lo.get("pos", "")
    if pos not in ("",) + CH.DLBL_POS:
        raise EditError("bad data label position")
    if is3d and kind != "pie":  # 3-D columns, lines and areas have no label positions (Office refuses one)
        pos = ""
    label_opts["pos"] = pos
    if pos and bool(chart.get("labels")):
        for s in out_series:
            sk = s.get("kind", kind)
            ok = (LABEL_POS["clustered" if grouping == "clustered" else "stacked"] if sk in ("col", "bar")
                  else LABEL_POS["line"] if sk in ("line", "scatter", "bubble") else LABEL_POS["pie"] if sk == "pie" else ())
            if pos not in ok:
                raise EditError("this data label position does not exist for this kind of chart")
    axes_in = chart.get("axes")
    if axes_in is None:
        axes_in = CH.default_axes(kind, secondary)
    if not isinstance(axes_in, dict):
        raise EditError("bad axes")
    allowed_roles = {"cat", "val"} | ({"val2"} if secondary else set())
    if old is not None:
        allowed_roles |= set(old.get("axes", {}))
    axes = {}
    for role, ax in axes_in.items():
        if role not in ("cat", "val", "val2"):
            raise EditError("bad axis")
        if kind in ("pie", "doughnut") or role not in allowed_roles:
            continue
        axes[role] = _axis(ax, role, kind)
    out = {"type": kind, "style": style, "grouping": grouping, "is3d": is3d,
           "view3d": _view3d(chart.get("view3d"), kind) if is3d else None,
           "shape": _shape(chart.get("shape")) if is3d and kind in ("col", "bar") else None,
           "gapDepth": _number(chart.get("gapDepth"), "gap depth", 0, 500, True) if is3d else None,
           "link": _link(chart.get("link")),
           "title": _text(chart.get("title", ""), "title", MAX_TITLE),
           "titleSize": _number(chart.get("titleSize"), "title size", 1, 400),
           "legend": legend, "legendOverlay": _bool(chart.get("legendOverlay", False), "legend overlay"),
           "legendSize": _number(chart.get("legendSize"), "legend size", 1, 400),
           "labels": bool(chart.get("labels")), "labelOpts": label_opts,
           "categories": cat_names, "series": out_series,
           "readonlyType": bool(old.get("readonlyType")) if old else False,
           "xTitle": _text(chart.get("xTitle", ""), "axis title", MAX_TITLE),
           "yTitle": _text(chart.get("yTitle", ""), "axis title", MAX_TITLE),
           "y2Title": _text(chart.get("y2Title", ""), "axis title", MAX_TITLE),
           "axes": axes, "chartArea": _style(chart.get("chartArea"), "chart area"),
           "plotArea": _style(chart.get("plotArea"), "plot area"),
           "gapWidth": _number(chart.get("gapWidth"), "gap width", 0, 500, True),
           "overlap": _number(chart.get("overlap"), "overlap", -100, 100, True),
           "firstSliceAng": _number(chart.get("firstSliceAng"), "first slice angle", 0, 360, True),
           "holeSize": _number(chart.get("holeSize"), "hole size", 10, 90, True),
           "bubbleScale": _number(chart.get("bubbleScale"), "bubble scale", 0, 300, True)}
    if is3d:
        out["overlap"] = None  # (bar3DChart has no overlap)
        if kind == "pie":
            out["firstSliceAng"] = None  # (pie3DChart has none: the view's rotY turns the pie)
    elif old is not None and kind in ("col", "bar") and out["overlap"] == old.get("overlap") and out["grouping"] != old.get("grouping"):
        # the grouping changed and the overlap was left alone: stacked bars need 100 to sit on top of each other (with 0
        # 한글 shifts every series sideways, a staircase); back to clustered the default returns
        was = old.get("grouping") in ("stacked", "percent")
        now = out["grouping"] in ("stacked", "percent")
        if now and not was:
            out["overlap"] = 100
        elif was and not now and old.get("overlap") == 100:
            out["overlap"] = None
    if not out["legend"]:  # no legend: its overlay and font size have nowhere to go (a reread gives the defaults)
        out["legendOverlay"], out["legendSize"] = False, None
    if old is not None and old.get("readonlyType"):
        for k in ("type", "style", "grouping", "is3d"):
            if out[k] != old.get(k):
                raise EditError("the kind of this chart cannot be changed")
        mine = [(s.get("kind"), s.get("axis")) for s in out_series]
        theirs = [(s.get("kind"), s.get("axis")) for s in old["series"]]
        if mine[:len(theirs)] != theirs[:len(mine)]:
            raise EditError("the kind of this chart cannot be changed")
    return CH.normalize(out)


def comparable(chart: dict | None) -> dict | None:
    """The part of a chart model that counts as an edit (everything the editor can change)."""
    if chart is None:
        return None
    c = CH.normalize(chart)
    c["readonlyType"] = False
    return c


def chart_edited(old: dict, new: dict) -> bool:
    return comparable(old) != comparable(new)


def view_fields(data: bytes | None) -> dict:
    """``className``, ``chart`` (and ``legacy``) of an OLE item from its storage bytes."""
    info = OLE.describe(data) if data else None
    if info is None:
        return {}
    out: dict = {"className": info.class_name}
    chart = None
    if info.kind == "chart" and info.chart_xml is not None:
        chart = CH.parse_chart(info.chart_xml)
    elif info.kind == "legacy-chart" and info.legacy_chart is not None:
        chart = CH.legacy_chart(info.legacy_chart)
    if chart is not None:
        out["chart"] = chart
        out["className"] = "한글 차트"
    else:
        embed = EMB.describe_file(data)
        if embed is not None:
            out["embed"] = embed
    return out


def new_chart_item(it: dict) -> tuple[dict, int, int]:
    """(checked chart model, width, height) of a new chart item."""
    chart = check_chart(it.get("chart"))
    for k in ("width", "height"):
        v = it.get(k)
        if not (isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 0xFFFFFF):
            raise EditError("bad chart size")
    if not isinstance(it.get("inline"), bool):
        raise EditError("inline must be true or false")
    return chart, it["width"], it["height"]
