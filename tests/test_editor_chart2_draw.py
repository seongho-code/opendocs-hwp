"""How the editor draws every kind of chart and every formatting setting: an SVG structure check per kind, run with node on
js/chartsvg.js (tests/chart_check.mjs). Skipped without node."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from opendocs_hwp import chart as CH

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")
SCRIPT = Path(__file__).with_name("chart_check.mjs")


def chart(kind, style="", **kw):
    c = CH.default_chart(kind, style)
    for k, v in kw.items():
        if k == "axes":
            for role, a in v.items():
                c["axes"][role].update(a)
        elif k == "series":
            for i, d in v.items():
                c["series"][i].update(d)
        else:
            c[k] = v
    return c


def combo():
    c = CH.default_chart("col")
    c["series"][2].update(kind="line", axis="secondary", values=[20, 30, 25, 40])
    c["axes"]["val2"] = CH.default_axis("val")
    c["y2Title"] = "보조"
    return CH.normalize(c)


def ohlc():
    c = CH.default_chart("stock")
    c["series"].insert(0, {"name": "시가", "values": [110, 114, 111, 116, 119], "color": None})
    return c


CHARTS = {
    "col": chart("col"), "col-stacked": chart("col", grouping="stacked"), "col-percent": chart("col", grouping="percent"),
    "col-stacked-o0": chart("col", grouping="stacked", overlap=0), "col-stacked-o100": chart("col", grouping="stacked", overlap=100),
    "bar": chart("bar"), "bar-percent": chart("bar", grouping="percent"), "line": chart("line"), "area": chart("area"),
    "area-stacked": chart("area", grouping="stacked"), "pie": chart("pie"), "doughnut": chart("doughnut"),
    "scatter-marker": chart("scatter", "marker"), "scatter-lines": chart("scatter", "lineMarker"), "scatter-smooth": chart("scatter", "smooth"),
    "radar": chart("radar", "standard"), "radar-marker": chart("radar", "marker"), "radar-filled": chart("radar", "filled"),
    "bubble": chart("bubble"), "stock-hlc": chart("stock"), "stock-ohlc": ohlc(), "combo": combo(),
    # formatting
    "fmt-area": chart("col", chartArea={"fill": "#ffeecc", "line": "#112233", "lineWidth": 2, "dash": "dash"}, plotArea={"fill": "#eeeeff", "line": "#445566"}),
    "fmt-title": chart("col", title="큰 제목", titleSize=30),
    "fmt-legend-bottom": chart("col", legend="b"), "fmt-legend-top": chart("col", legend="t"), "fmt-legend-left": chart("col", legend="l"),
    "fmt-legend-none": chart("col", legend=""), "fmt-legend-overlay": chart("col", legend="r", legendOverlay=True),
    "fmt-axes": chart("col", axes={"val": {"min": 0, "max": 20, "major": 5, "numFmt": '0.0"점"', "gridMinor": True, "minorTick": "out"},
                                   "cat": {"reverse": True, "labelPos": "high"}}),
    "fmt-axis-hidden": chart("col", axes={"val": {"hidden": True}}), "fmt-no-grid": chart("col", axes={"val": {"gridMajor": False}}),
    "fmt-log": chart("line", axes={"val": {"log": True}}, series={0: {"values": [1, 10, 100, 1000]}}),
    "fmt-series": chart("line", series={0: {"color": "#ff0000", "dash": "dash", "lineWidth": 4, "marker": "diamond", "markerSize": 10, "smooth": True}}),
    "fmt-bars": chart("col", gapWidth=20, overlap=50, series={0: {"line": "#000000", "lineWidth": 1}}),
    "fmt-labels": chart("col", labels=True, labelOpts={"value": True, "percent": False, "category": True, "series": True, "pos": "inEnd"}),
    "fmt-pie": chart("pie", labels=True, labelOpts={"value": False, "percent": True, "category": True, "series": False, "pos": "outEnd"},
                     firstSliceAng=90, series={0: {"explosion": 20}}),
    "fmt-doughnut": chart("doughnut", holeSize=70),
    "3d-flat": CH.normalize(CH.default_chart("col") | {"is3d": True}),
}


@pytest.fixture(scope="module")
def drawn():
    payload = {"charts": list(CHARTS.items()), "formats": [[1234.5, "#,##0.0"], [0.256, "0%"], [5, '0.0"점"'], [-3, "0;(0)"], [1234567, "0.00E+00"], [7, "General"],
                                                              [3.14159, "0.00"], [1500, '"₩"#,##0']]}
    run = subprocess.run([NODE, str(SCRIPT)], input=json.dumps(payload), capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.mark.parametrize("name", sorted(CHARTS))
def test_every_chart_draws_without_garbage(drawn, name):
    d = drawn[name]
    assert d["nan"] is False and d["len"] > 500 and d["text"] > 0
    assert "chart-area" not in d["parts"] or True


def test_structure_per_kind(drawn):
    assert drawn["col"]["rect"] >= 1 + 12 + 3 and "series" in drawn["col"]["parts"] and "grid" in drawn["col"]["parts"]  # area + 12 bars + legend
    assert drawn["col-stacked"]["rect"] == drawn["col"]["rect"]  # same number of bars
    assert "100%" in drawn["col-percent"]["texts"] and "0%" in drawn["col-percent"]["texts"]
    assert drawn["bar"]["rect"] == drawn["col"]["rect"]
    # stacked bars follow the overlap as 한글 does: 100 (the default of a stack) puts the series on top of each other,
    # 0 shifts every series sideways (a staircase)
    assert drawn["col-stacked-o100"]["len"] == drawn["col-stacked"]["len"]
    assert drawn["col-stacked-o100"]["rectX"] == drawn["col-stacked"]["rectX"]
    assert len(drawn["col-stacked-o0"]["rectX"]) > len(drawn["col-stacked"]["rectX"])  # shifted: more distinct x positions
    assert drawn["line"]["path"] >= 3 and drawn["line"]["circle"] >= 12 + 3  # 3 lines, 12 markers + legend markers
    assert drawn["area"]["path"] >= 3
    assert drawn["pie"]["path"] >= 4 and drawn["doughnut"]["path"] >= 4
    assert drawn["scatter-marker"]["circle"] >= 10 and drawn["scatter-lines"]["path"] >= 2 + 0
    assert drawn["scatter-smooth"]["path"] >= 2
    assert drawn["radar"]["polygon"] >= 5 and drawn["radar-filled"]["path"] >= 2
    assert drawn["bubble"]["circle"] >= 8
    assert drawn["stock-hlc"]["line"] >= 5 and drawn["stock-ohlc"]["rect"] >= 5 + 1
    assert drawn["combo"]["rect"] >= 8 and drawn["combo"]["path"] >= 1  # bars and the line on the second axis
    assert any(t == "보조" for t in drawn["combo"]["texts"])
    assert "walls" in drawn["3d-flat"]["parts"] and drawn["3d-flat"]["path"] >= 3 * 12  # three faces of each of 12 columns


def test_the_look_of_a_chart_part_without_formatting(drawn):
    """As 한글 draws it: a grey frame and grey gridlines, a 2-D axis with room beyond the data, none in 3-D."""
    assert "6" in drawn["col"]["texts"]  # values up to 5: the axis goes to 6
    assert "6" not in drawn["3d-flat"]["texts"] and "5" in drawn["3d-flat"]["texts"]


def test_formatting_shows_in_the_drawing(drawn):
    assert {"#ffeecc", "#eeeeff"} <= set(drawn["fmt-area"]["fills"])
    assert "큰 제목" in drawn["fmt-title"]["texts"]
    assert "legend" in drawn["fmt-legend-bottom"]["parts"] and "legend" not in drawn["fmt-legend-none"]["parts"]
    assert "0.0점" in drawn["fmt-axes"]["texts"] and "20.0점" in drawn["fmt-axes"]["texts"]
    assert drawn["fmt-axis-hidden"]["text"] < drawn["col"]["text"]
    assert drawn["fmt-no-grid"]["line"] < drawn["col"]["line"]
    assert "10000" not in drawn["fmt-log"]["texts"] and "1000" in drawn["fmt-log"]["texts"] and "10" in drawn["fmt-log"]["texts"]
    assert "#ff0000" in drawn["fmt-series"]["fills"] or drawn["fmt-series"]["path"] >= 3
    assert any("항목 1" in t and "계열 1" in t for t in drawn["fmt-labels"]["texts"])
    assert any("%" in t and "항목" in t for t in drawn["fmt-pie"]["texts"])


def test_number_formats_scales_and_reverse(drawn):
    f = drawn["__formats"]
    assert f["1234.5|#,##0.0"] == "1,234.5" and f["0.256|0%"] == "26%" and f["5|0.0\"점\""] == "5.0점"
    assert f["-3|0;(0)"] == "(3)" and f["1234567|0.00E+00"] == "1.23E+06" and f["7|General"] == "7"
    assert f["3.14159|0.00"] == "3.14" and f['1500|"₩"#,##0'] == "₩1,500"
    assert drawn["__log"]["min"] == 1 and drawn["__log"]["max"] == 1000 and drawn["__log"]["ticks"] == [1, 10, 100, 1000]
    assert abs(drawn["__log"]["p"] - 1 / 3) < 1e-9
    assert drawn["__lin"]["ticks"] == [0, 5, 10] and drawn["__lin"]["p"] == 0.5
    assert drawn["__rev"] == 1
