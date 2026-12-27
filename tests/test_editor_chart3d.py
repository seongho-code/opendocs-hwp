"""3-D charts, charts that follow a table and the conversion of old 한글 charts: the model and the files (server side) and,
through node, the drawing geometry and the table data functions (tests/chart3d_check.mjs). The browser side is in
test_editor_chart3d_e2e.py."""

from __future__ import annotations

import copy
import json
import os
import random
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp import chart as CH
from opendocs_hwp import ole as OLE
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_ole import new_chart, oles_of, with_items
from test_editor_server import request  # noqa: F401
from test_editor_table3 import make_file
from test_editor_tables import FORMATS, check, open_doc, save, server, tables_of  # noqa: F401

NODE = shutil.which("node")
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
SCRIPT = Path(__file__).with_name("chart3d_check.mjs")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")
needs_samples = pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def chart3d(kind="col", grouping="clustered", shape="box", **view):
    c = CH.default_chart(kind)
    c.update(is3d=True, grouping=grouping, view3d=CH.default_view3d(kind) | view, gapDepth=None, overlap=None)
    if kind in ("col", "bar"):
        c["shape"] = shape
    if kind == "pie":
        c["series"] = c["series"][:1]
        c["firstSliceAng"] = None
    return CH.normalize(c)


KINDS = [("col", "clustered"), ("col", "standard"), ("col", "stacked"), ("col", "percent"), ("bar", "clustered"),
         ("bar", "standard"), ("bar", "stacked"), ("line", "clustered"), ("area", "clustered"), ("area", "stacked"),
         ("area", "percent"), ("pie", "clustered")]


# -- the chart part ------------------------------------------------------------------


@pytest.mark.parametrize("kind,grouping", KINDS)
def test_a_3d_chart_part_reads_back(kind, grouping):
    chart = chart3d(kind, grouping, rotX=25, rotY=40, perspective=60, depthPercent=150)
    xml = CH.build_chart_xml(chart)
    back = CH.parse_chart(xml)
    assert (back["type"], back["grouping"], back["is3d"]) == (kind, grouping, True)
    assert back["view3d"] == chart["view3d"] and not back.get("readonlyType")
    assert [s["values"] for s in back["series"]] == [s["values"] for s in chart["series"]]
    root = ET.fromstring(xml)
    body = root.find(C + "chart")
    order = [el.tag.split("}")[1] for el in body]
    want = ["title", "autoTitleDeleted", "pivotFmts", "view3D", "floor", "sideWall", "backWall", "plotArea", "legend", "plotVisOnly", "dispBlanksAs"]
    assert order == [t for t in want if t in order] and "view3D" in order and ("floor" in order) is (kind != "pie")
    view = [el.tag.split("}")[1] for el in body.find(C + "view3D")]
    assert view == [t for t in ("rotX", "hPercent", "rotY", "depthPercent", "rAngAx", "perspective") if t in view]
    (group,) = [el for el in body.find(C + "plotArea") if el.tag.endswith("3DChart")]
    axes = [el.tag.split("}")[1] for el in body.find(C + "plotArea") if el.tag.endswith("Ax")]
    deep = kind == "line" or (kind == "area" and grouping == "clustered") or grouping == "standard"
    assert ("serAx" in axes) is (deep and kind != "pie")
    assert len(group.findall(C + "axId")) == (0 if kind == "pie" else 3 if deep else 2)
    assert group.find(C + "overlap") is None and group.find(C + "firstSliceAng") is None


@pytest.mark.parametrize("shape", CH.SHAPES)
def test_the_column_shapes(shape):
    back = CH.parse_chart(CH.build_chart_xml(chart3d("col", shape=shape)))
    assert back["shape"] == shape


def test_odd_view3d_values_of_a_file_become_defaults():
    xml = CH.build_chart_xml(chart3d("col")).decode()
    start, end = xml.index("<c:view3D>"), xml.index("</c:view3D>")
    for junk in ("NaN", "inf", "-1e9", "1e9", "abc", "", "99999999999999999999", "١٢"):
        inner = "".join(f'<c:{k} val="{junk}"/>' for k in ("rotX", "hPercent", "rotY", "depthPercent", "rAngAx", "perspective"))
        back = CH.parse_chart((xml[:start] + "<c:view3D>" + inner + xml[end:]).encode())
        v = back["view3d"]
        for key, (lo, hi) in CH.VIEW_LIMITS.items():
            assert v[key] is None or lo <= v[key] <= hi, (junk, key, v[key])
    assert CH.parse_chart((xml[:start] + xml[end + len("</c:view3D>"):]).encode())["view3d"] == CH.default_view3d("col")


LINK = {"table": 77, "r0": 0, "c0": 0, "r1": 3, "c1": 2, "byRow": True}


def test_the_table_link_of_a_chart_part():
    chart = CH.normalize(CH.default_chart("col") | {"link": dict(LINK)})
    xml = CH.build_chart_xml(chart)
    assert CH.parse_chart(xml)["link"] == LINK
    root = ET.fromstring(xml)
    assert [el.get("uri") for el in root.find(C + "extLst")].count(CH.LINK_URI) == 1 and root[-1].tag == C + "extLst"
    old = CH.parse_chart(xml)
    moved = CH.apply_chart(xml, old, old | {"link": LINK | {"r1": 5}})
    assert CH.parse_chart(moved)["link"]["r1"] == 5
    gone = CH.apply_chart(moved, CH.parse_chart(moved), CH.parse_chart(moved) | {"link": None})
    assert CH.parse_chart(gone).get("link") is None and b"tableLink" not in gone


def test_a_damaged_link_is_no_link():
    xml = CH.build_chart_xml(CH.normalize(CH.default_chart("col") | {"link": dict(LINK)})).decode()
    for old, new in (('table="77"', 'table="0"'), ('table="77"', 'table="x"'), ('table="77"', 'table="99999999999"'),
                     ('r1="3"', 'r1="-1"'), ('c1="2"', 'c1="9999999"'), ('table="77"', "")):
        assert old in xml
        assert CH.parse_chart(xml.replace(old, new).encode()).get("link") is None, new


def test_mutated_3d_parts_never_crash():
    rng = random.Random(1227)
    seeds = [CH.build_chart_xml(chart3d(k, g) | {"link": dict(LINK)}) for k, g in KINDS]
    tokens = [b'val="NaN"', b'val="-1"', b'val="1e400"', b'val=""', b"<c:ser/>", b"", b"</c:view3D>", b"<c:serAx/>"]
    for _ in range(600):
        data = bytearray(rng.choice(seeds))
        for _ in range(rng.randint(1, 4)):
            at = data.find(b'val="', rng.randrange(len(data)))
            if at < 0 or rng.random() < 0.3:
                at = rng.randrange(len(data))
                data[at:at + rng.randint(0, 40)] = rng.choice(tokens)
            else:
                end = data.index(b'"', at + 5)
                data[at:end + 1] = rng.choice(tokens[:4])
        model = CH.parse_chart(bytes(data))
        if model is not None:
            json.dumps(model, allow_nan=False)


# -- through the server, both formats ------------------------------------------------


@FORMATS
def test_3d_charts_are_saved_edited_and_converted(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "d")
    doc = open_doc(server, path)
    items = []
    for i, (kind, grouping) in enumerate([("col", "standard"), ("line", "clustered"), ("pie", "clustered"), ("area", "stacked")]):
        item = new_chart(kind, f"n{i}")
        item["chart"] = chart3d(kind, grouping, rotY=30)
        items.append(item)
    save(server, doc, with_items(doc, *items))
    got = [o["chart"] for o in oles_of(check(path, hwp))]
    assert [(c["type"], c["grouping"], c["is3d"], c["view3d"]["rotY"]) for c in got] == [
        ("col", "standard", True, 30), ("line", "clustered", True, 30), ("pie", "clustered", True, 30), ("area", "stacked", True, 30)]
    converted = convert(path.read_bytes()) if hwp else hwpx_to_hwp(path.read_bytes())
    assert (validate_hwpx(converted) if hwp else validate_hwp(converted)) == []
    assert [o["chart"]["view3d"] for o in oles_of(load(converted).export())] == [c["view3d"] for c in got]
    # a view change, another kind, and back to flat: the rest stays
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    first, second = oles_of(model)[:2]
    first["chart"].update(shape="cylinder", title="원기둥", view3d=first["chart"]["view3d"] | {"rotX": 40, "rAngAx": False})
    second["chart"].update(is3d=False, view3d=None, shape=None, gapDepth=None)
    save(server, doc, model)
    a, b = [o["chart"] for o in oles_of(check(path, hwp))][:2]
    assert (a["shape"], a["title"], a["view3d"]["rotX"], a["view3d"]["rAngAx"]) == ("cylinder", "원기둥", 40, False)
    assert (b["type"], b["is3d"]) == ("line", False) and b["series"][0]["values"] == got[1]["series"][0]["values"]


BAD = [
    {"view3d": {"rotX": 91}}, {"view3d": {"rotX": "1"}}, {"view3d": {"rotY": -1}}, {"view3d": {"perspective": 1000}},
    {"view3d": {"depthPercent": 0}}, {"view3d": []}, {"shape": "ball"}, {"gapDepth": 501}, {"gapDepth": "9"},
    {"link": {}}, {"link": LINK | {"table": 0}}, {"link": LINK | {"r0": -1}}, {"link": LINK | {"byRow": 1}},
    {"link": LINK | {"r1": 10 ** 9}}, {"link": "t"}, {"type": "radar"}, {"type": "line", "grouping": "stacked"},
    {"is3d": "yes"},
]


def test_bad_3d_and_link_values_are_refused_and_the_file_is_untouched(server, tmp_path):
    path = make_file(tmp_path, False, "bad")
    doc = open_doc(server, path)
    before = path.read_bytes()
    for change in BAD:
        item = new_chart("col")
        item["chart"] = chart3d("col") | change
        save(server, doc, with_items(doc, item), expect=400)
    assert path.read_bytes() == before


@FORMATS
def test_the_table_id_and_the_link_are_kept_by_saving_and_converting(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "l")
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (t,) = tables_of(model)
    t["tid"] = 123456789
    item = new_chart("col")
    item["chart"] = CH.normalize(CH.default_chart("col") | {"link": LINK | {"table": 123456789}})
    host = copy.deepcopy(with_items(doc, item))
    host["sections"][0]["paragraphs"][1]["items"] = [item]
    tables_of(host)[0]["tid"] = 123456789
    save(server, doc, host)
    for data in (path.read_bytes(), convert(path.read_bytes()) if hwp else hwpx_to_hwp(path.read_bytes())):
        m = load(data).export()
        assert tables_of(m)[0]["tid"] == 123456789
        assert oles_of(m)[0]["chart"]["link"]["table"] == 123456789
    for bad in (0, -1, 2 ** 32, "1"):
        doc = open_doc(server, path)
        model = copy.deepcopy(doc["model"])
        tables_of(model)[0]["tid"] = bad
        save(server, doc, model, expect=400)


def _ole_bytes(path: Path, hwp: bool) -> bytes:
    import io
    import zipfile

    if hwp:
        f = HwpFile.open(path.read_bytes())
        (name,) = [s for s in f.cfb.streams() if s.startswith("BinData/")]
        return f.cfb.read(name)
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
        (name,) = [n for n in z.namelist() if n.startswith("BinData/")]
        return z.read(name)


@needs_samples
@FORMATS
def test_an_old_chart_is_converted_and_undo_brings_the_bytes_back(server, tmp_path, hwp):
    source = (Path(SAMPLES) / "hwplib" / "basic_차트.hwp").read_bytes()
    path = tmp_path / ("old.hwp" if hwp else "old.hwpx")
    path.write_bytes(source if hwp else convert(source))
    original = _ole_bytes(path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    assert it["chart"]["legacy"] is True
    chart = CH.normalize({k: v for k, v in it["chart"].items() if k != "legacy"})
    chart.update(readonlyType=False, title="새 형식")
    chart["series"][0]["values"][0] = 93
    it["chart"] = chart
    save(server, doc, model)
    (back,) = oles_of(check(path, hwp))
    assert not back["chart"].get("legacy") and back["chart"]["title"] == "새 형식"
    assert back["chart"]["series"][0]["values"][0] == 93 and len(back["chart"]["series"]) == 4
    info = OLE.describe(R.decompress(_ole_bytes(path, hwp)) if hwp else _ole_bytes(path, hwp))
    assert info.chart_xml is not None and info.legacy_chart is None
    # undone in the editor: the old model is sent again, and the stored object is the one that was there
    save(server, doc, copy.deepcopy(doc["model"]))
    assert _ole_bytes(path, hwp) == original
    assert oles_of(check(path, hwp))[0]["chart"]["legacy"] is True
    # and redone
    save(server, doc, model)
    assert oles_of(check(path, hwp))[0]["chart"]["title"] == "새 형식"


# -- the drawing (node) ---------------------------------------------------------------


DRAWN = {f"{k}-{g}": chart3d(k, g) for k, g in KINDS}
DRAWN |= {f"shape-{s}": chart3d("col", shape=s) for s in CH.SHAPES}
DRAWN |= {f"bar-{s}": chart3d("bar", "stacked", shape=s) for s in ("cylinder", "coneToMax")}
DRAWN["perspective"] = chart3d("col", rAngAx=False, rotX=30, rotY=200, perspective=100)
DRAWN["labels"] = chart3d("col") | {"labels": True}
DRAWN["pie-exploded"] = chart3d("pie")
DRAWN["pie-exploded"]["series"][0]["explosion"] = 25
DRAWN["negative"] = chart3d("col")
DRAWN["negative"]["series"][0]["values"] = [-5, 3, None, -1]
DRAWN["order"] = chart3d("col", rotY=30)
DRAWN["order"]["series"] = DRAWN["order"]["series"][:1]
DRAWN["order"]["series"][0]["color"] = "#123456"
DRAWN["deep"] = chart3d("col", "standard")
for i, color in enumerate(("#aa0000", "#00aa00", "#0000aa")):
    DRAWN["deep"]["series"][i]["color"] = color
DRAWN["surface"] = CH.normalize(CH.default_chart("col") | {"type": "surface", "is3d": True, "view3d": CH.default_view3d("surface"), "overlap": None})


@pytest.fixture(scope="module")
def drawn():
    styled = CH.default_chart("col")
    for i, s in enumerate(styled["series"]):
        s["color"] = ["#111111", "#222222", "#333333"][i]
    payload = {"charts": list(DRAWN.items()), "bases": list(DRAWN.values()), "rounds": 1500, "styled": styled}
    run = subprocess.run([NODE, str(SCRIPT)], input=json.dumps(payload), capture_output=True, text=True, timeout=90)
    assert run.returncode == 0, run.stderr[-3000:]
    return json.loads(run.stdout)


@needs_node
@pytest.mark.parametrize("name", sorted(DRAWN))
def test_every_3d_chart_draws_inside_its_box(drawn, name):
    d = drawn["charts"][name]
    assert "error" not in d, d
    assert d["nan"] is False and d["outside"] == 0 and d["paths"] >= 3 and d["texts"]


@needs_node
def test_3d_structure_and_painting_order(drawn):
    c = drawn["charts"]
    assert c["col-clustered"]["paths"] >= 3 * 12 + 3  # three faces of every column and the walls
    assert c["shape-cylinder"]["paths"] > c["shape-box"]["paths"]
    assert c["pie-clustered"]["rim"] >= 1 and c["pie-exploded"]["cut"] >= 1
    assert "10" in c["labels"]["texts"] or len(c["labels"]["texts"]) > len(c["col-clustered"]["texts"])
    # seen from the right: the leftmost column is painted first
    xs = [float(part.split(" ")[0]) for part in c["order"]["series"].split('d="M')[1:]]
    assert xs[0] < xs[-1]
    # rows one behind the other: the last series (the back row) is painted first
    s = c["deep"]["series"]
    first = min(range(3), key=lambda i: s.find(["#aa0000", "#00aa00", "#0000aa"][i]) % (len(s) + 1))
    assert first == 2


@needs_node
def test_odd_views_and_data_never_draw_garbage(drawn):
    assert drawn["fuzz"] == [], json.dumps(drawn["fuzz"])[:3000]


@needs_node
def test_the_projector(drawn):
    near, far = drawn["oblique"]
    assert near == [10, -20] and far[0] > near[0] and far[1] < near[1]  # the front stays flat; depth goes up and right
    front, back, behind = drawn["perspective"]
    assert front > back > 0 and behind
    assert abs(drawn["parallel"][0] - drawn["parallel"][1]) < 1e-3
    v = drawn["view"]
    assert (v["rotX"], v["rotY"], v["rAngAx"], v["perspective"], v["depthPercent"], v["hPercent"]) == (15, 360, True, 0, 2000, None)
    assert drawn["shade"] == ["#402010", "#ffffff", "none"]


@needs_node
def test_the_data_of_a_linked_table(drawn):
    d = drawn["data"]
    assert d["categories"] == ["1월", "2월", "항목 3"] and [s["name"] for s in d["series"]] == ["서울", "부산"]
    assert [s["values"] for s in d["series"]] == [[1234, None, -5], [45, 3000, None]]
    assert drawn["byRow"]["categories"] == ["서울", "부산"] and drawn["byRow"]["series"][0]["values"] == [1234, 45]
    assert drawn["beyond"] == 3 and drawn["small"] is None
    assert drawn["merged"] == [[1], [None]]
    # the series with a known name keeps its colour; the other takes the settings at its place
    assert drawn["applied"]["series"][0] == ["계열 2", "#222222", [1, 2]] and drawn["applied"]["series"][1][0] == "새것"
    assert drawn["pie"] == 1 and drawn["stock"] == 3
    assert drawn["xy"] == [["1000", "2"], [4, None]]
    a, b, c, above, below, nothing = drawn["follow"]
    assert (a, b, c) == (5, 5, 3)
    assert (above["r0"], above["r1"]) == (2, 4) and (below["r0"], below["r1"]) == (1, 3)
    assert (nothing["r0"], nothing["r1"]) == (1, 3)
    assert drawn["newId"]
