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
from .common import EditError

MAX_TITLE = 200
MAX_NAME = 100
MAX_ABS = 1e15
LEGENDS = ("", "r", "l", "t", "b")
GROUPINGS = ("clustered", "stacked")


def _is_num(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) < MAX_ABS


def _text(v: object, what: str, limit: int) -> str:
    if not isinstance(v, str) or len(v) > limit:
        raise EditError(f"bad {what}")
    if any(ord(c) < 32 and c not in "\n\t" or 0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in v):
        raise EditError(f"{what} has characters that cannot be stored")
    return v


def check_chart(chart: object, old: dict | None = None) -> dict:
    """The chart model as the editor sent it, checked; raises EditError. ``old`` is the exported one (a chart whose kind
    cannot be changed must keep it)."""
    if not isinstance(chart, dict):
        raise EditError("the chart has no data")
    kind = chart.get("type")
    if old is not None and old.get("legacy"):
        if chart != old:
            raise EditError("a chart in the old 한글 format cannot be edited")
        return copy.deepcopy(old)
    if kind not in CH.TYPES and not (old is not None and kind == old.get("type")):
        raise EditError(f"unknown chart type {kind!r}")
    if old is not None and old.get("readonlyType") and (kind != old.get("type") or chart.get("grouping") != old.get("grouping")):
        raise EditError("the kind of this chart cannot be changed")
    grouping = chart.get("grouping", "clustered")
    if grouping not in GROUPINGS:
        raise EditError("bad chart grouping")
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
    out_series = []
    for s in series:
        if not isinstance(s, dict) or not isinstance(s.get("values"), list) or len(s["values"]) != len(cats):
            raise EditError("every series needs one value per category")
        if not all(v is None or _is_num(v) for v in s["values"]):
            raise EditError("chart values must be numbers or empty")
        color = s.get("color")
        if color is not None and not (isinstance(color, str) and len(color) == 7 and color[0] == "#"
                                      and all(c in "0123456789abcdefABCDEF" for c in color[1:])):
            raise EditError("bad series colour")
        entry = {"name": _text(s.get("name", ""), "series name", MAX_NAME), "values": list(s["values"]),
                 "color": color.lower() if color else None}
        if s.get("pointColors") is not None:
            entry["pointColors"] = s["pointColors"]
        out_series.append(entry)
    out = {"type": kind, "grouping": grouping, "title": _text(chart.get("title", ""), "title", MAX_TITLE),
           "legend": legend, "labels": bool(chart.get("labels")),
           "categories": [_text(c, "category name", MAX_NAME) for c in cats], "series": out_series,
           "readonlyType": bool(old.get("readonlyType")) if old else False,
           "xTitle": _text(chart.get("xTitle", ""), "axis title", MAX_TITLE),
           "yTitle": _text(chart.get("yTitle", ""), "axis title", MAX_TITLE)}
    return out


def comparable(chart: dict | None) -> dict | None:
    """The part of a chart model that counts as an edit (what the dialog changes)."""
    if chart is None:
        return None
    return {k: chart.get(k) for k in ("type", "grouping", "title", "legend", "labels", "categories", "xTitle", "yTitle")} | {
        "series": [{"name": s["name"], "values": s["values"], "color": s.get("color")} for s in chart["series"]]}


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
