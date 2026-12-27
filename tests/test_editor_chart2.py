"""Charts, second round (server side): the new kinds (100 % stacked, scatter, radar, bubble, stock, combined bar + line with a
second value axis, 3-D read flat), every formatting setting of the 차트 모양 dialog in both formats, edits in place that keep
every element the editor does not know, conversion HWPX <-> HWP, and refused values. The drawing is checked in
test_editor_chart2_draw.py (node), the dialogs in test_editor_chart2_e2e.py (Chrome)."""

from __future__ import annotations

import copy
import io
import os
import re
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import chart as CH
from opendocs_hwp import ole as OLE
from opendocs_hwp.app import ole as OLEA
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_ole import FORMATS, check, first_chart_model, make_file, new_chart, oles_of, saved_chart, server, with_items  # noqa: F401
from test_editor_tables import open_doc, save

C = "{%s}" % CH.C_NS

# A chart part as 한글 writes it, with things this program does not know (an extension, a user shape reference, data of
# another namespace, a vendor attribute on an element) and 한글's own child order (``crossAx`` before ``delete``).
HANCOM = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><c:chartSpace xmlns:r="http://schemas.openxmlformats.org/'
    'officeDocument/2006/relationships" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:c="http://'
    'schemas.openxmlformats.org/drawingml/2006/chart"><c:date1904 val="0"/><c:roundedCorners val="0"/><c:chart><c:title>'
    '<c:layout/><c:overlay val="0"/><c:txPr><a:bodyPr rot="0" vert="horz" wrap="none"/><a:p><a:pPr algn="l"><a:defRPr b="0"/>'
    '</a:pPr><a:endParaRPr/></a:p></c:txPr></c:title><c:autoTitleDeleted val="0"/><c:plotArea><c:layout/><c:barChart>'
    '<c:barDir val="col"/><c:grouping val="clustered"/><c:varyColors val="0"/>'
    '<c:ser><c:idx val="0"/><c:order val="0"/><c:tx><c:strRef><c:f>Sheet1!$B$1</c:f><c:strCache><c:ptCount val="1"/>'
    '<c:pt idx="0"><c:v>계열 1</c:v></c:pt></c:strCache></c:strRef></c:tx><c:invertIfNegative val="0"/>'
    '<c:cat><c:strRef><c:f>Sheet1!$A$2:$A$3</c:f><c:strCache><c:ptCount val="2"/><c:pt idx="0"><c:v>가</c:v></c:pt>'
    '<c:pt idx="1"><c:v>나</c:v></c:pt></c:strCache></c:strRef></c:cat><c:val><c:numRef><c:f>Sheet1!$B$2:$B$3</c:f>'
    '<c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="2"/><c:pt idx="0"><c:v>3</c:v></c:pt><c:pt idx="1">'
    '<c:v>4</c:v></c:pt></c:numCache></c:numRef></c:val><c:extLst><c:ext uri="{X-VENDOR}"><vendor:thing xmlns:vendor="urn:x" a="1"/>'
    '</c:ext></c:extLst></c:ser><c:gapWidth val="150"/><c:overlap val="0"/><c:axId val="111"/><c:axId val="222"/></c:barChart>'
    '<c:catAx><c:axId val="111"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:axPos val="b"/><c:crossAx val="222"/>'
    '<c:delete val="0"/><c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:crosses val="autoZero"/>'
    '<c:auto val="1"/><c:lblAlgn val="ctr"/><c:lblOffset val="100"/><c:tickMarkSkip val="1"/><c:noMultiLvlLbl val="0"/></c:catAx>'
    '<c:valAx><c:axId val="222"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:axPos val="l"/><c:crossAx val="111"/>'
    '<c:delete val="0"/><c:majorGridlines/><c:numFmt formatCode="General" sourceLinked="1"/><c:majorTickMark val="out"/>'
    '<c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/><c:crosses val="autoZero"/><c:crossBetween val="between"/></c:valAx>'
    '<c:spPr><a:noFill/><a:ln w="9525" cap="flat"><a:noFill/><a:prstDash val="solid"/></a:ln></c:spPr></c:plotArea>'
    '<c:legend><c:legendPos val="r"/><c:layout/><c:overlay val="0"/></c:legend><c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/>'
    '</c:chart><c:txPr><a:bodyPr/><a:p><a:pPr><a:defRPr sz="1000"/></a:pPr><a:endParaRPr/></a:p></c:txPr><c:userShapes r:id="rId9"/>'
    '<c:extLst><c:ext uri="CC8EB2C9-7E31-499d-B8F2-F6CE61031016"><ho:hncChartStyle xmlns:ho="http://schemas.haansoft.com/office/8.0" '
    'layoutIndex="-1" colorIndex="0" styleIndex="0"/></c:ext></c:extLst></c:chartSpace>').encode()
UNKNOWN = [b'<vendor:thing xmlns:vendor="urn:x" a="1"/>', b'<c:userShapes r:id="rId9"/>', b"<ho:hncChartStyle", b'<c:tickMarkSkip val="1"/>']

FIXTURES = os.environ.get("OPENDOCS_CHART_FIXTURES")  # a folder of 한글-saved .hwpx files that have a Chart/chart1.xml


def same(got, want) -> bool:
    """``got`` has everything ``want`` says; a ``None`` of ``want`` means "automatic" and matches what the writer chose."""
    if want is None:
        return True
    if isinstance(want, dict):
        return isinstance(got, dict) and all(same(got.get(k), v) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(same(g, w) for g, w in zip(got, want))
    return got == want


def model_of(xml: bytes) -> dict:
    m = CH.parse_chart(xml)
    assert m is not None
    return m


def edit(xml: bytes, fn) -> tuple[bytes, dict, dict]:
    old = model_of(xml)
    new = copy.deepcopy(old)
    fn(new)
    new = OLEA.check_chart(new, old)
    out = CH.apply_chart(xml, old, new)
    return out, old, new


def chart_xml(path: Path, hwp: bool) -> bytes:
    if not hwp:
        with zipfile.ZipFile(path) as z:
            return z.read(next(n for n in z.namelist() if n.startswith("Chart/")))
    h = HwpFile.open(path)
    name = next(s for s in h.cfb.streams() if s.startswith("BinData/") and s.endswith(".OLE"))
    return OLE.describe(R.decompress(h.cfb.read(name))).chart_xml


# -- the library: kinds ----------------------------------------------------------------------


@pytest.mark.parametrize("kind,style", [("col", ""), ("bar", ""), ("line", ""), ("area", ""), ("pie", ""), ("doughnut", ""),
                                        ("scatter", "marker"), ("scatter", "lineMarker"), ("scatter", "smoothMarker"),
                                        ("scatter", "line"), ("scatter", "smooth"), ("radar", "standard"), ("radar", "marker"),
                                        ("radar", "filled"), ("bubble", ""), ("stock", "")])
def test_every_kind_is_written_and_read_back_identically(kind, style):
    chart = CH.default_chart(kind, style)
    chart["title"], chart["labels"] = "제목", True
    if kind not in ("pie", "doughnut", "area", "radar", "stock"):
        chart["labelOpts"]["pos"] = "t" if kind in ("line", "scatter", "bubble") else "outEnd"
    xml = CH.build_chart_xml(chart)
    back = CH.parse_chart(xml)
    assert same(back, OLEA.check_chart(chart))
    assert back["type"] == kind and back["style"] == (style or CH.DEFAULT_STYLE.get(kind, ""))
    assert re.search(rb"<c:(bar|line|area|pie|doughnut|scatter|radar|bubble|stock)Chart>", xml)


@pytest.mark.parametrize("grouping", ["stacked", "percent"])
@pytest.mark.parametrize("kind", ["col", "bar", "line", "area"])
def test_stacked_and_100_percent_stacked(kind, grouping):
    chart = CH.default_chart(kind)
    chart["grouping"] = grouping
    xml = CH.build_chart_xml(chart)
    want = b"percentStacked" if grouping == "percent" else b"stacked"
    assert b'<c:grouping val="%s"/>' % want in xml
    back = CH.parse_chart(xml)
    assert back["grouping"] == grouping
    if kind in ("col", "bar"):
        assert b'<c:overlap val="100"/>' in xml


def test_combined_bar_and_line_with_a_second_value_axis():
    chart = CH.default_chart("col")
    chart["series"][2].update(kind="line", axis="secondary", marker="diamond")
    chart["axes"]["val2"] = CH.default_axis("val")
    chart["axes"]["val2"].update(min=0, max=50, numFmt="0%")
    chart["y2Title"] = "비율"
    chart = OLEA.check_chart(chart)
    xml = CH.build_chart_xml(chart)
    plot = re.search(rb"<c:plotArea>.*</c:plotArea>", xml).group(0)
    assert plot.count(b"<c:barChart>") == 1 and plot.count(b"<c:lineChart>") == 1
    assert plot.count(b"<c:valAx>") == 2 and b'<c:crosses val="max"/>' in plot and b'<c:axPos val="r"/>' in plot
    back = CH.parse_chart(xml)
    assert same(back, chart) and back["readonlyType"] is False
    assert [(s["kind"], s["axis"]) for s in back["series"]] == [("col", None), ("col", None), ("line", "secondary")]
    assert back["axes"]["val2"]["numFmt"] == "0%" and back["y2Title"] == "비율"


def test_stock_chart_with_open_has_up_down_bars():
    chart = CH.default_chart("stock")
    assert b"<c:upDownBars>" not in CH.build_chart_xml(chart) and b"<c:hiLowLines/>" in CH.build_chart_xml(chart)
    chart["series"].insert(0, {"name": "시가", "values": [1, 2, 3, 4, 5], "color": None})
    xml = CH.build_chart_xml(chart)
    assert b"<c:upDownBars>" in xml and len(CH.parse_chart(xml)["series"]) == 4


def test_a_surface_chart_keeps_its_kind_and_a_3d_column_chart_can_change():
    xml = CH.build_chart_xml(CH.default_chart("col"))
    xml3 = xml.replace(b"barChart>", b"bar3DChart>").replace(b"<c:varyColors", b"<c:varyColors", 1)
    m = CH.parse_chart(xml3)
    assert m["type"] == "col" and m["is3d"] is True and m["readonlyType"] is False
    new = copy.deepcopy(m)
    new["title"] = "입체"
    out = CH.apply_chart(xml3, m, OLEA.check_chart(new, m))
    assert b"bar3DChart" in out and CH.parse_chart(out)["title"] == "입체"
    surface = xml.replace(b"<c:barChart>", b"<c:surfaceChart>").replace(b"</c:barChart>", b"</c:surfaceChart>")
    s = CH.parse_chart(surface)
    assert s["type"] == "surface" and s["is3d"] is True and s["readonlyType"] is True
    with pytest.raises(Exception):
        OLEA.check_chart(dict(s, type="line"), s)


# -- the library: formatting settings, in place ----------------------------------------------


def test_untouched_part_is_returned_as_is():
    old = model_of(HANCOM)
    assert CH.apply_chart(HANCOM, old, copy.deepcopy(old)) == HANCOM
    assert OLEA.check_chart(copy.deepcopy(old), old) == old


def set_axis(**kw):
    def f(c):
        c["axes"]["val"].update(kw)
    return f


SETTINGS = {
    "chart area": lambda c: c.update(chartArea={"fill": "#ffeedd", "line": "#336699", "lineWidth": 2, "dash": "dash"}),
    "plot area": lambda c: c.update(plotArea={"fill": "#eeeeff", "line": "none", "lineWidth": None, "dash": None}),
    "title": lambda c: c.update(title="새 제목", titleSize=18),
    "title size": lambda c: c.update(title="크기", titleSize=22),
    "legend position": lambda c: c.update(legend="b"),
    "legend overlay and size": lambda c: c.update(legendOverlay=True, legendSize=8),
    "no legend": lambda c: c.update(legend=""),
    "axis min max major": set_axis(min=0, max=10, major=2),
    "axis minor unit": set_axis(minor=0.5),
    "axis number format": set_axis(numFmt='#,##0.0"점"'),
    "axis reverse": set_axis(reverse=True),
    "axis log": lambda c: (c["axes"]["val"].update(log=True, min=1, max=1000)),
    "axis grid": set_axis(gridMajor=False, gridMinor=True),
    "axis line off": set_axis(line=False),
    "axis ticks": set_axis(majorTick="in", minorTick="cross"),
    "axis label position": lambda c: c["axes"]["cat"].update(labelPos="low"),
    "axis font size": set_axis(size=12),
    "axis hidden": lambda c: c["axes"]["cat"].update(hidden=True),
    "axis titles": lambda c: c.update(xTitle="가로", yTitle="세로"),
    "series fill and line": lambda c: c["series"][0].update(color="#ff0000", line="#00ff00", lineWidth=1.5, dash="sysDot"),
    "series no fill": lambda c: c["series"][0].update(color="none"),
    "series name and values": lambda c: c["series"][0].update(name="매출", values=[7, None]),
    "gap and overlap": lambda c: c.update(gapWidth=40, overlap=-20),
    "labels value": lambda c: c.update(labels=True, labelOpts={"value": True, "percent": False, "category": False, "series": False, "pos": "outEnd"}),
    "labels category and series": lambda c: c.update(labels=True, labelOpts={"value": False, "percent": False, "category": True, "series": True, "pos": "inEnd"}),
    "stacked": lambda c: c.update(grouping="stacked"),
    "percent": lambda c: c.update(grouping="percent"),
    "point colours": lambda c: c["series"][0].update(pointColors=["#112233", None]),
    "bars": lambda c: c.update(type="bar"),
}


@pytest.mark.parametrize("name", sorted(SETTINGS))
def test_each_setting_is_patched_in_place_and_keeps_unknown_elements(name):
    out, old, new = edit(HANCOM, SETTINGS[name])
    assert out != HANCOM
    back = CH.parse_chart(out)
    if name in ("stacked", "percent"):  # stacking without an overlap of its own writes 100 (bars sit on top of each other)
        assert back["overlap"] == 100
    assert back == new, [k for k in new if new[k] != back[k]]
    for piece in UNKNOWN:
        assert piece in out, piece
    # the elements that the setting does not concern are as they were: the part is the old one with a small difference
    assert len(out) < len(HANCOM) + 1400
    for pat in (rb"<c:crossAx val=\"222\"/><c:delete val=\"0\"/>",):
        assert re.search(pat, out) or name in ("axis hidden", "axis min max major")
    # and one more edit of the result changes nothing else
    again = CH.apply_chart(out, back, copy.deepcopy(back))
    assert again == out


def test_adding_removing_series_and_categories_keeps_the_rest():
    def grow(c):
        c["categories"].append("다")
        for s in c["series"]:
            s["values"].append(5)
        c["series"].append({"name": "둘째", "values": [1, 2, 3], "color": None})
    out, old, new = edit(HANCOM, grow)
    back = CH.parse_chart(out)
    assert back == new and b"Sheet1!$C$1" in out and b"Sheet1!$A$2:$A$4" in out
    for piece in UNKNOWN:
        assert piece in out
    # the copy does not carry the first series' extension... it does (a clone); the first one still has its own
    assert out.count(b"vendor:thing") >= 1

    def shrink(c):
        c["series"].pop()
        c["categories"].pop()
        for s in c["series"]:
            s["values"].pop()
    out2, _, new2 = edit(out, shrink)
    assert CH.parse_chart(out2) == new2


def test_kind_change_rebuilds_from_the_model_and_keeps_the_modelled_formatting():
    def to_line(c):
        c["type"] = "line"
        c["series"][0].update(color="#ff0000", marker="square", markerSize=9, smooth=True, dash="dash", lineWidth=3)
        for s in c["series"]:
            s["kind"] = "line"
        c["axes"]["val"].update(min=0, max=9)
        c["title"] = "줄"
    out, old, new = edit(HANCOM, to_line)
    back = CH.parse_chart(out)
    assert back["series"][0]["marker"] == "square" and back["axes"]["val"]["max"] == 9 and back["title"] == "줄"
    assert [s["values"] for s in back["series"]] == [s["values"] for s in new["series"]] and back["series"][0]["color"] == "#ff0000"
    assert b"lineChart" in out and b"userShapes" not in out  # a rebuild: unknown elements are gone (documented)


def test_old_chart_kind_cannot_change_when_it_is_readonly():
    old = model_of(HANCOM)
    old["readonlyType"] = True
    new = copy.deepcopy(old)
    new["type"] = "line"
    for s in new["series"]:
        s["kind"] = "line"
    with pytest.raises(ValueError):
        CH.apply_chart(HANCOM, old, OLEA.check_chart(new))


@pytest.mark.skipif(not FIXTURES, reason="OPENDOCS_CHART_FIXTURES not set")
def test_hancom_saved_charts_read_round_trip_and_keep_everything_on_one_change():
    files = sorted(Path(FIXTURES).glob("chart_*.hwpx"))
    assert files
    for f in files:
        with zipfile.ZipFile(f) as z:
            xml = z.read("Chart/chart1.xml")
        m = model_of(xml)
        assert OLEA.check_chart(copy.deepcopy(m), m) == m and CH.apply_chart(xml, m, copy.deepcopy(m)) == xml
        new = copy.deepcopy(m)
        new["legend"] = "b"
        new["titleSize"] = 20
        out = CH.apply_chart(xml, m, OLEA.check_chart(new, m))
        # every element of the original is still there: compare the tag sequence without the changed parts
        tags = lambda x: [t for t in re.findall(rb"<([\w:]+)[ />]", x) if t not in (b"c:txPr",)]  # noqa: E731
        assert [t for t in tags(xml) if t != b"c:legendPos"] == [t for t in tags(out) if t != b"c:legendPos"]
        assert b'<c:legendPos val="b"/>' in out


# -- the editor: both formats ----------------------------------------------------------------


def saved(server, tmp_path, hwp, kind="col", style="", **kw):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    item = new_chart(kind, **kw)
    if style:
        item["chart"] = CH.default_chart(kind, style) | {k: v for k, v in kw.items()}
    save(server, doc, with_items(doc, item))
    return path, open_doc(server, path)


@FORMATS
@pytest.mark.parametrize("kind,style", [("scatter", "lineMarker"), ("scatter", "smooth"), ("radar", "filled"), ("bubble", ""),
                                        ("stock", ""), ("area", ""), ("col", "")])
def test_new_charts_of_the_new_kinds_are_saved_in_both_formats(server, tmp_path, hwp, kind, style):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    item = new_chart(kind)
    item["chart"] = CH.default_chart(kind, style)
    item["chart"]["title"] = "새 차트"
    item["chart"]["axes"]["val"].update(min=0, numFmt="0.0")
    save(server, doc, with_items(doc, item))
    (back,) = oles_of(check(path, hwp))
    assert same(back["chart"], OLEA.check_chart(item["chart"]))
    assert CH.parse_chart(chart_xml(path, hwp)) == back["chart"]


@FORMATS
@pytest.mark.parametrize("name", sorted(SETTINGS))
def test_every_setting_is_saved_in_both_formats(server, tmp_path, hwp, name):
    path, doc = saved(server, tmp_path, hwp, "col")
    before = chart_xml(path, hwp)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    SETTINGS[name](it["chart"])
    if name == "series name and values":
        it["chart"]["series"][0]["values"] = [7, None, 1, 2]
    if name == "point colours":
        it["chart"]["series"][0]["pointColors"] = ["#112233", None, None, None]
    save(server, doc, model)
    back = first_chart_model(path, hwp)["chart"]
    want = OLEA.check_chart(it["chart"], doc["model"] and oles_of(doc["model"])[0]["chart"])
    assert same(back, want), [k for k in want if not same(back.get(k), want[k])]
    assert chart_xml(path, hwp) != before
    # saved again without changes: byte-identical
    again = open_doc(server, path)
    snapshot = path.read_bytes()
    save(server, again, again["model"])
    assert path.read_bytes() == snapshot


@FORMATS
def test_series_axis_and_kind_make_a_combined_chart(server, tmp_path, hwp):
    path, doc = saved(server, tmp_path, hwp, "col")
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    c = it["chart"]
    c["series"][2].update(kind="line", axis="secondary")
    c["axes"]["val2"] = CH.default_axis("val")
    c["y2Title"] = "보조"
    save(server, doc, model)
    back = first_chart_model(path, hwp)["chart"]
    assert [(s["kind"], s["axis"]) for s in back["series"]] == [("col", None), ("col", None), ("line", "secondary")]
    assert back["y2Title"] == "보조" and "val2" in back["axes"] and back["readonlyType"] is False
    # and the data of the combined chart can be edited in place
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["series"][2]["values"][0] = 99
    it["chart"]["axes"]["val2"]["max"] = 120
    save(server, doc, model)
    again = first_chart_model(path, hwp)["chart"]
    assert again["series"][2]["values"][0] == 99 and again["axes"]["val2"]["max"] == 120


@FORMATS
def test_charts_of_the_new_kinds_convert_between_the_formats(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = []
    for i, (kind, style) in enumerate([("scatter", "smooth"), ("radar", "filled"), ("bubble", ""), ("stock", "")]):
        it = new_chart(kind, tmp=f"c{i}")
        it["chart"] = CH.default_chart(kind, style)
        it["chart"]["chartArea"] = {"fill": "#ffffee", "line": None, "lineWidth": None, "dash": None}
        items.append(it)
    save(server, doc, with_items(doc, *items))
    src = [o["chart"] for o in oles_of(load(path.read_bytes()).export())]
    assert len(src) == 4
    if hwp:
        data, warnings = convert_ex(path.read_bytes())
        assert validate_hwpx(data) == [] and warnings == []
    else:
        data = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(data) == []
    dst = [o["chart"] for o in oles_of(load(data).export())]
    assert dst == src, [(i, k) for i, (a, b) in enumerate(zip(dst, src)) for k in a if a[k] != b[k]]


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
@pytest.mark.parametrize("change", [
    ("type", "hexagon"), ("grouping", "diagonal"), ("legend", "x"), ("titleSize", 0), ("titleSize", "big"),
    ("legendSize", 1000), ("gapWidth", 600), ("overlap", 101), ("firstSliceAng", 400), ("holeSize", 5), ("bubbleScale", -1),
    ("chartArea", {"fill": "red"}), ("plotArea", {"lineWidth": -3}), ("chartArea", {"dash": "wiggle"}), ("chartArea", "red"),
    ("labelOpts", {"pos": "sideways"}), ("labelOpts", {"value": "yes"}), ("axes", {"val": {"min": 5, "max": 1}}),
    ("axes", {"val": {"major": 0}}), ("axes", {"val": {"majorTick": "up"}}), ("axes", {"val": {"labelPos": "left"}}),
    ("axes", {"cat": {"log": True}}), ("axes", {"val": {"log": True, "min": -1}}), ("axes", {"val": {"size": 0}}),
    ("axes", {"val": {"numFmt": "x" * 200}}), ("axes", {"val": {"reverse": "no"}}), ("axes", {"left": {}}), ("axes", "none"),
    ("legendOverlay", "yes"), ("y2Title", "x" * 500),
])
def test_bad_formatting_values_are_refused_with_400(server, tmp_path, hwp, change):
    path, doc = saved_chart(server, tmp_path, hwp)
    before = path.read_bytes()
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    key, value = change
    if key == "axes" and isinstance(value, dict):
        base = it["chart"]["axes"]
        it["chart"]["axes"] = {role: {**base.get(role, {}), **v} if role in base else v for role, v in value.items()} | {
            r: a for r, a in base.items() if r not in value}
    else:
        it["chart"][key] = value
    save(server, doc, model, expect=400)
    assert path.read_bytes() == before


@FORMATS
@pytest.mark.parametrize("change", [
    "scatter text x", "stock two series", "bubble no sizes", "pie two series", "secondary all", "bar combo", "marker", "explosion",
    "series dash", "series width", "label pos stacked", "point colours", "kind", "xs on column",
])
def test_bad_series_settings_are_refused_with_400(server, tmp_path, hwp, change):
    kind = {"scatter text x": "scatter", "stock two series": "stock", "bubble no sizes": "bubble", "pie two series": "pie"}.get(change, "col")
    path, doc = saved(server, tmp_path, hwp, kind)
    before = path.read_bytes()
    model = copy.deepcopy(doc["model"])
    c = oles_of(model)[0]["chart"]
    s0 = c["series"][0]
    if change == "scatter text x":
        c["categories"][0] = "abc"
    elif change == "stock two series":
        c["series"].pop()
        c["series"].pop()
    elif change == "bubble no sizes":
        s0["sizes"] = [1]
    elif change == "pie two series":
        c["series"].append(copy.deepcopy(s0))
    elif change == "secondary all":
        for s in c["series"]:
            s["axis"] = "secondary"
    elif change == "bar combo":
        c["type"] = "bar"
        c["series"][1]["kind"] = "line"
    elif change == "marker":
        s0.update(marker="blob")
    elif change == "explosion":
        s0.update(explosion=900)
    elif change == "series dash":
        s0.update(dash="zigzag")
    elif change == "series width":
        s0.update(lineWidth=-1)
    elif change == "label pos stacked":
        c.update(grouping="stacked", labels=True, labelOpts={"value": True, "pos": "outEnd"})
    elif change == "point colours":
        s0.update(pointColors=["red"])
    elif change == "kind":
        s0.update(kind="radar")
    elif change == "xs on column":
        s0.update(xs=["1", "2", "3", "4"])
    save(server, doc, model, expect=400)
    assert path.read_bytes() == before


@FORMATS
def test_3d_chart_in_a_file_is_patched_and_can_change_its_kind(server, tmp_path, hwp):
    path, doc = saved(server, tmp_path, hwp, "col")
    server.shutdown()
    server.server_close()
    server = EditorServer(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    xml = chart_xml(path, hwp)
    xml3 = xml.replace(b"<c:barChart>", b"<c:bar3DChart>").replace(b"</c:barChart>", b"</c:bar3DChart>")
    assert xml3 != xml
    if hwp:
        h = HwpFile.open(path)
        name = next(s for s in h.cfb.streams() if s.startswith("BinData/") and s.endswith(".OLE"))
        data = OLE.chart_storage(xml3, R.decompress(h.cfb.read(name)))
        h.cfb.write(name, R.compress(data))
        path.write_bytes(h.to_bytes()) if hasattr(h, "to_bytes") else None
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(path) as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                zout.writestr(info, xml3 if info.filename.startswith("Chart/") else zin.read(info.filename))
        path.write_bytes(buf.getvalue())
    if hwp and not hasattr(HwpFile, "to_bytes"):
        pytest.skip("cannot rewrite the compound file here")
    doc = open_doc(server, path)
    c = oles_of(doc["model"])[0]["chart"]
    assert c["type"] == "col" and c["is3d"] is True and c["readonlyType"] is False
    model = copy.deepcopy(doc["model"])
    oles_of(model)[0]["chart"].update(title="평면", legend="b")
    save(server, doc, model)
    assert b"bar3DChart" in chart_xml(path, hwp)
    c = first_chart_model(path, hwp)["chart"]
    assert (c["title"], c["legend"], c["is3d"]) == ("평면", "b", True)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    oles_of(model)[0]["chart"]["type"] = "line"  # the series follow; it becomes 3-D lines
    save(server, doc, model)
    assert b"line3DChart" in chart_xml(path, hwp)
    c = first_chart_model(path, hwp)["chart"]
    assert (c["type"], c["is3d"], c["title"]) == ("line", True, "평면")


def test_stacking_a_clustered_chart_sets_overlap_100_and_going_back_clears_it():
    out, old, new = edit(HANCOM, lambda c: c.update(grouping="stacked"))
    assert b'<c:overlap val="100"/>' in out
    back = CH.parse_chart(out)
    out2 = CH.apply_chart(out, back, OLEA.check_chart(dict(back, grouping="clustered"), back))
    assert b'<c:overlap val="100"/>' not in out2
    # an overlap the user set at the same time wins
    out3, _, _ = edit(HANCOM, lambda c: c.update(grouping="stacked", overlap=30))
    assert b'<c:overlap val="30"/>' in out3
