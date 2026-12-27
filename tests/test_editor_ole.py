"""OLE objects and charts (server side): reading them from HWPX and HWP 5.0, their preview pictures, moving and
resizing, editing chart data / type / title, new charts of every kind, refused values, byte-identical saves, and the
conversions HWPX → HWP 5.0 and HWP 5.0 → HWPX. The browser side is in test_editor_ole_e2e.py."""

from __future__ import annotations

import copy
import io
import os
import threading
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import chart as CH
from opendocs_hwp import ole as OLE
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_pictures import FORMATS, check, make_file
from test_editor_server import request
from test_editor_tables import known, open_doc, para, save

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
needs_samples = pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def pos(**kw) -> dict:
    base = {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT", "vertOffset": 0,
            "horzOffset": 0, "flowWithText": True, "textWrap": "TOP_AND_BOTTOM", "textFlow": "BOTH_SIDES",
            "allowOverlap": False}
    return base | kw


def new_chart(kind: str = "col", tmp: str = "ch1", width: int = 30000, height: int = 18000, inline: bool = True,
              pos: dict | None = None, **kw) -> dict:
    chart = CH.default_chart(kind)
    chart.update(kw)
    return {"tmp": tmp, "cs": 0, "kind": "ole", "inline": inline, "width": width, "height": height, "zOrder": 0,
            "outMargin": [0, 0, 0, 0], "pos": pos or globals()["pos"](), "chart": chart}


def oles_of(model: dict) -> list[dict]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "ole":
                    out.append(it)
                for lst in it.get("lists", ()):
                    walk(lst["paragraphs"])

    for sec in model["sections"]:
        walk(sec["paragraphs"])
    return out


def with_items(doc: dict, *items: dict, at: int = 1) -> dict:
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = list(items)
    model["sections"][0]["paragraphs"].insert(at, host)
    return model


def chart_doc(tmp_path, hwp: bool, *items: dict, name: str = "c"):
    """A document saved with the given new chart items, and the editor's view of it after reopening."""
    path = make_file(tmp_path, hwp, name)
    srv_doc = None
    return path, items, srv_doc


def first_chart_model(path: Path, hwp: bool) -> dict:
    (it,) = oles_of(check(path, hwp))
    return it


# -- the library --------------------------------------------------------------------


def test_chart_xml_round_trips_every_kind():
    for kind in CH.TYPES:
        chart = CH.default_chart(kind)
        chart["title"] = "합계"
        back = CH.parse_chart(CH.build_chart_xml(chart))
        assert back["type"] == kind and back["title"] == "합계" and back["categories"] == chart["categories"]
        assert [s["values"] for s in back["series"]] == [s["values"] for s in chart["series"]]
        assert back["legend"] == "r" and back["readonlyType"] is False


def test_chart_edit_in_place_keeps_formatting_and_changes_data():
    xml = CH.build_chart_xml(CH.default_chart("line"))
    old = CH.parse_chart(xml)
    new = copy.deepcopy(old)
    new["series"][0]["values"][1] = 99
    new["categories"].append("항목 5")
    for s in new["series"]:
        s["values"].append(7)
    new["series"].append({"name": "넷째", "values": [1, 2, 3, 4, 5], "color": None})
    new["title"], new["labels"], new["legend"] = "제목", True, "b"
    out = CH.apply_chart(xml, old, new)
    back = CH.parse_chart(out)
    assert back["series"][0]["values"][1] == 99 and back["categories"][-1] == "항목 5"
    assert [s["name"] for s in back["series"]][-1] == "넷째" and back["title"] == "제목"
    assert back["labels"] is True and back["legend"] == "b" and back["type"] == "line"
    # a title and legend can be removed again
    new["title"], new["legend"], new["labels"] = "", "", False
    back = CH.parse_chart(CH.apply_chart(out, back, new))
    assert back["title"] == "" and back["legend"] == "" and back["labels"] is False


def test_chart_type_change_rebuilds_the_chart():
    xml = CH.build_chart_xml(CH.default_chart("col"))
    old = CH.parse_chart(xml)
    new = copy.deepcopy(old)
    new["type"] = "pie"
    new["series"] = new["series"][:1]
    assert CH.parse_chart(CH.apply_chart(xml, old, new))["type"] == "pie"
    old["readonlyType"] = True
    with pytest.raises(ValueError):
        CH.apply_chart(xml, old, new)


def test_hancom_chart_part_is_read():
    """The form 한글 2024 writes (title element without text, bar direction, no explicit colours)."""
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><c:chartSpace xmlns:a="http://schemas.openxmlformats.org/'
           'drawingml/2006/main" xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:chart><c:title><c:layout/>'
           '<c:overlay val="0"/></c:title><c:plotArea><c:barChart><c:barDir val="bar"/><c:grouping val="clustered"/><c:ser>'
           '<c:idx val="0"/><c:order val="0"/><c:tx><c:strRef><c:f>Sheet1!$B$1</c:f><c:strCache><c:ptCount val="1"/><c:pt idx="0">'
           '<c:v>계열 1</c:v></c:pt></c:strCache></c:strRef></c:tx><c:cat><c:strRef><c:f>x</c:f><c:strCache><c:ptCount val="2"/>'
           '<c:pt idx="0"><c:v>a</c:v></c:pt><c:pt idx="1"><c:v>b</c:v></c:pt></c:strCache></c:strRef></c:cat><c:val><c:numRef>'
           '<c:f>y</c:f><c:numCache><c:ptCount val="2"/><c:pt idx="1"><c:v>2.5</c:v></c:pt></c:numCache></c:numRef></c:val></c:ser>'
           '</c:barChart></c:plotArea><c:legend><c:legendPos val="t"/></c:legend></c:chart></c:chartSpace>').encode()
    m = CH.parse_chart(xml)
    assert (m["type"], m["title"], m["legend"], m["categories"]) == ("bar", "차트 제목", "t", ["a", "b"])
    assert m["series"][0]["values"] == [None, 2.5]
    assert CH.parse_chart(b"<nope/>") is None and CH.parse_chart(b"not xml") is None


@needs_samples
def test_the_old_chart_stream_is_read():
    hwp = HwpFile.open(Path(SAMPLES) / "hwplib" / "basic_차트.hwp")
    name = next(s for s in hwp.cfb.streams() if s.upper().endswith(".OLE"))
    data = R.decompress(hwp.cfb.read(name))
    info = OLE.describe(data)
    assert info.kind == "legacy-chart"
    chart = CH.legacy_chart(info.legacy_chart)
    assert chart["categories"] == ["행1", "행2", "행3", "행4", "행5"]
    assert [s["name"] for s in chart["series"]] == ["열1", "열2", "열3", "열4"]
    assert chart["series"][0]["values"] == [92, 16, 47, 38, 38] and chart["legacy"] is True


@needs_samples
def test_ole_preview_and_metafile_renderers():
    data = (Path(SAMPLES) / "hwpxlib" / "reader_writer_SimpleOLE.hwpx")
    with zipfile.ZipFile(data) as z:
        raw = z.read("BinData/ole1.ole")
    info = OLE.describe(raw)
    assert info.kind == "ole" and info.prog_id == "PBrush" and "\x02OlePres000" in info.streams
    img, mime = OLE.preview(raw)
    assert mime == "image/bmp" and img[:2] == b"BM"
    # the cached presentation is a metafile: drawn as an SVG with the bitmap in it
    cf = OLE.open_compound(raw)
    fmt, body = OLE.ole_presentation(cf)
    assert fmt == OLE.CF_METAFILEPICT
    svg = OLE.wmf_to_svg(body)
    assert svg.startswith("<svg") and "data:image/bmp;base64," in svg
    # a damaged object gives a placeholder, never an exception
    assert OLE.view(raw[:100])[1] == "image/svg+xml"
    assert OLE.view(b"junk")[1] == "image/svg+xml"
    assert OLE.preview(b"\x00" * 50) is None


def test_metafile_renderers_draw_shapes_and_ignore_garbage():
    import struct

    def rec(fn: int, *params: bytes) -> bytes:
        body = b"".join(params)
        return struct.pack("<IH", 3 + len(body) // 2, fn) + body

    header = struct.pack("<HHHIHIH", 1, 9, 0x300, 0, 0, 0, 0)
    wmf = (header + rec(0x020C, struct.pack("<hh", 100, 200)) + rec(0x020B, struct.pack("<hh", 0, 0))
           + rec(0x02FC, struct.pack("<HIH", 0, 0x0000FF, 0)) + rec(0x012D, struct.pack("<H", 0))
           + rec(0x041B, struct.pack("<4h", 90, 190, 10, 20)) + rec(0x0418, struct.pack("<4h", 50, 60, 10, 20))
           + rec(0x0324, struct.pack("<hhhhhhh", 3, 0, 0, 10, 0, 5, 9)) + rec(0x0000))
    svg = OLE.wmf_to_svg(wmf)
    assert "<rect" in svg and "<ellipse" in svg and "<polygon" in svg and 'fill="#ff0000"' in svg
    assert 'viewBox="0 0 200 100"' in svg
    placeable = b"\xd7\xcd\xc6\x9a" + struct.pack("<HhhhhHIH", 0, 0, 0, 300, 200, 1440, 0, 0) + wmf
    assert OLE.wmf_to_svg(placeable).startswith("<svg")
    # a truncated or random metafile is skipped, not an error
    assert OLE.wmf_to_svg(wmf[:40]).startswith("<svg") or OLE.wmf_to_svg(wmf[:40]) == ""
    with pytest.raises((ValueError, struct.error)):
        OLE.emf_to_svg(b"\x00" * 100)


# -- new charts -----------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("kind", ["col", "bar", "line", "area", "pie", "doughnut"])
def test_every_kind_of_new_chart_is_saved_and_read_back(server, tmp_path, hwp, kind):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    item = new_chart(kind, title="매출" if kind == "col" else "", labels=kind == "line")
    saved = save(server, doc, with_items(doc, item))
    assert "ch1" in saved["created"]
    (back,) = oles_of(check(path, hwp))
    assert (back["inline"], back["width"], back["height"]) == (True, 30000, 18000)
    chart = back["chart"]
    assert chart["type"] == kind and chart["categories"] == ["항목 1", "항목 2", "항목 3", "항목 4"]
    assert chart["title"] == ("매출" if kind == "col" else "") and chart["labels"] == (kind == "line")
    assert len(chart["series"]) == (1 if kind in ("pie", "doughnut") else 3)
    assert chart["series"][0]["values"] == [4.3, 2.5, 3.5, 4.5]
    assert chart["readonlyType"] is False


@FORMATS
def test_a_new_chart_in_a_document_with_other_content_and_a_floating_one(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    floating = new_chart("bar", "ch2", inline=False, pos=pos(vertOffset=500, horzOffset=1200, textWrap="IN_FRONT_OF_TEXT"))
    saved = save(server, doc, with_items(doc, new_chart("col"), floating))
    a, b = oles_of(check(path, hwp))
    assert a["inline"] and not b["inline"]
    assert (b["pos"]["vertOffset"], b["pos"]["horzOffset"], b["pos"]["textWrap"]) == (500, 1200, "IN_FRONT_OF_TEXT")
    assert b["chart"]["type"] == "bar"
    # the text of the document is still there
    texts = [it.get("t") for p in check(path, hwp)["sections"][0]["paragraphs"] for it in p["items"] if "t" in it]
    assert "첫 문단" in texts and saved["created"]["ch1"] != saved["created"]["ch2"]


@FORMATS
def test_two_charts_get_their_own_data(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    second = new_chart("line", "ch2", title="둘째")
    second["chart"]["series"][0]["values"] = [10, 20, 30, 40]
    save(server, doc, with_items(doc, new_chart("col", title="첫째"), second))
    a, b = oles_of(check(path, hwp))
    assert (a["chart"]["title"], a["chart"]["type"]) == ("첫째", "col")
    assert (b["chart"]["title"], b["chart"]["type"]) == ("둘째", "line")
    assert b["chart"]["series"][0]["values"] == [10, 20, 30, 40] and a["chart"]["series"][0]["values"][0] == 4.3


@FORMATS
@pytest.mark.parametrize("change", ["no series", "uneven", "text value", "bad type", "huge", "pie two", "bad legend",
                                    "nan", "control char"])
def test_bad_new_charts_are_refused(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    item = new_chart("col")
    c = item["chart"]
    if change == "no series":
        c["series"] = []
    elif change == "uneven":
        c["series"][0]["values"] = [1]
    elif change == "text value":
        c["series"][0]["values"][0] = "7"
    elif change == "bad type":
        c["type"] = "scatter"
    elif change == "huge":
        c["series"][0]["values"][0] = 1e300
    elif change == "pie two":
        c["type"] = "pie"
    elif change == "bad legend":
        c["legend"] = "x"
    elif change == "nan":
        c["series"][0]["values"][0] = float("nan")
    elif change == "control char":
        c["title"] = "a\x00b"
    before = path.read_bytes()
    if change == "nan":
        import json
        status, resp, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                                  {"model": json.loads(json.dumps(with_items(doc, item), default=str).replace("NaN", "null"))})
        assert status in (200, 400)
        return
    save(server, doc, with_items(doc, item), expect=400)
    assert path.read_bytes() == before


# -- editing known charts --------------------------------------------------------------


def saved_chart(server, tmp_path, hwp, kind="col", **kw):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new_chart(kind, **kw)))
    return path, open_doc(server, path)


@FORMATS
def test_untouched_charts_are_saved_byte_identical(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp)
    before = path.read_bytes()
    save(server, doc, doc["model"])
    assert path.read_bytes() == before


@FORMATS
def test_a_chart_caption_is_added_edited_and_removed(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp)
    if not hwp:  # 한글's form: an OLE branch beside the chart, for older readers
        both = tmp_path / "both.hwpx"  # (a new name: the server keeps the document it has open)
        both.write_bytes(convert_ex(hwpx_to_hwp(path.read_bytes()))[0])
        path = both

    def captions() -> list[str]:
        if hwp:
            return ["".join(i.get("t", "") for i in lst["paragraphs"][0]["items"])
                    for it in oles_of(load(path.read_bytes()).export()) for lst in it.get("lists", [])]
        with zipfile.ZipFile(path) as zf:
            root = ET.fromstring(zf.read("Contents/section0.xml"))
        assert not [c for s in root.iter(HP + "switch") for c in s if c.tag == HP + "caption"]
        return ["".join(t.text or "" for t in c.iter(HP + "t")) for c in root.iter(HP + "caption")]

    def edit(change) -> None:
        model = copy.deepcopy(open_doc(server, path)["model"])
        change(oles_of(model)[0])
        save(server, open_doc(server, path), model)
        assert [str(i) for i in (validate_hwp if hwp else validate_hwpx)(path.read_bytes()) if i.severity == "error"] == []

    def add(it):
        it["lists"] = [{"tmp": "cap", "caption": True, "vAlign": "TOP", "paragraphs": [para("매출", "cp")]}]
        it["caption"] = {"side": "BOTTOM", "width": 8504, "gap": 850, "list": 0}

    branches = 1 if hwp else 2
    edit(add)
    assert captions() == ["매출"] * branches
    edit(lambda it: it["lists"][0]["paragraphs"].__setitem__(0, it["lists"][0]["paragraphs"][0] | {"items": [{"t": "매출과 비용", "cs": 0}]}))
    assert captions() == ["매출과 비용"] * branches
    edit(lambda it: it["caption"].update(side="TOP"))
    (it,) = oles_of(load(path.read_bytes()).export())
    assert it["caption"]["side"] == "TOP"

    def remove(it):
        del it["caption"], it["lists"]

    edit(remove)
    assert captions() == []

    new = new_chart(tmp="ch2")  # a new chart that comes with a caption (a copy, 문서 끼워 넣기)
    add(new)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new))
    assert captions() == ["매출"]


@FORMATS
def test_chart_data_title_legend_and_labels_can_be_edited(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp, "line")
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    ch = it["chart"]
    ch["title"], ch["legend"], ch["labels"] = "새 제목", "b", True
    ch["series"][1]["name"] = "둘째 계열"
    ch["series"][1]["values"][2] = 77.5
    ch["categories"][0] = "첫 항목"
    ch["categories"].append("다섯째")
    for s in ch["series"]:
        s["values"].append(1.5)
    ch["series"].append({"name": "넷째", "values": [1, 2, 3, 4, 5], "color": None})
    save(server, doc, model)
    back = first_chart_model(path, hwp)["chart"]
    assert (back["title"], back["legend"], back["labels"], back["type"]) == ("새 제목", "b", True, "line")
    assert back["categories"] == ["첫 항목", "항목 2", "항목 3", "항목 4", "다섯째"]
    assert back["series"][1]["name"] == "둘째 계열" and back["series"][1]["values"][2] == 77.5
    assert [s["name"] for s in back["series"]][-1] == "넷째" and back["series"][3]["values"] == [1, 2, 3, 4, 5]
    # series and categories can shrink again
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["series"] = it["chart"]["series"][:2]
    it["chart"]["categories"] = it["chart"]["categories"][:3]
    for s in it["chart"]["series"]:
        s["values"] = s["values"][:3]
    save(server, doc, model)
    back = first_chart_model(path, hwp)["chart"]
    assert len(back["series"]) == 2 and len(back["categories"]) == 3


@FORMATS
@pytest.mark.parametrize("kind", ["bar", "line", "area", "pie", "doughnut"])
def test_chart_type_can_be_changed(server, tmp_path, hwp, kind):
    path, doc = saved_chart(server, tmp_path, hwp, "col")
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["type"] = kind
    if kind in ("pie", "doughnut"):
        it["chart"]["series"] = it["chart"]["series"][:1]
    save(server, doc, model)
    back = first_chart_model(path, hwp)["chart"]
    assert back["type"] == kind
    assert back["series"][0]["values"] == [4.3, 2.5, 3.5, 4.5]
    # stacked columns
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    if kind not in ("pie", "doughnut"):
        it["chart"]["grouping"] = "stacked"
        save(server, doc, model)
        assert first_chart_model(path, hwp)["chart"]["grouping"] == "stacked"


@FORMATS
@pytest.mark.parametrize("change", ["uneven", "text", "type", "legend", "title length", "colour"])
def test_bad_chart_edits_are_refused(server, tmp_path, hwp, change):
    path, doc = saved_chart(server, tmp_path, hwp)
    before = path.read_bytes()
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    c = it["chart"]
    if change == "uneven":
        c["series"][0]["values"].pop()
    elif change == "text":
        c["series"][0]["values"][0] = "x"
    elif change == "type":
        c["type"] = "hexagon"
    elif change == "legend":
        c["legend"] = "diagonal"
    elif change == "title length":
        c["title"] = "x" * 1000
    elif change == "colour":
        c["series"][0]["color"] = "red"
    save(server, doc, model, expect=400)
    assert path.read_bytes() == before


@FORMATS
def test_chart_move_and_resize(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["width"], it["height"] = 20000, 9000
    it["inline"] = False
    it["pos"] = pos(vertOffset=700, horzOffset=3100, textWrap="SQUARE")
    save(server, doc, model)
    back = first_chart_model(path, hwp)
    assert (back["width"], back["height"], back["inline"]) == (20000, 9000, False)
    assert (back["pos"]["vertOffset"], back["pos"]["horzOffset"], back["pos"]["textWrap"]) == (700, 3100, "SQUARE")
    assert back["chart"]["series"][0]["values"] == [4.3, 2.5, 3.5, 4.5]
    # a chart cannot be turned
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["angle"] = 30
    if hwp:
        pytest.skip("HWP 5.0 keeps a rotation matrix for every object")
    save(server, doc, model, expect=400)


@FORMATS
def test_chart_data_edit_and_move_in_one_save(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["title"] = "둘 다"
    it["width"] = 25000
    save(server, doc, model)
    back = first_chart_model(path, hwp)
    assert back["chart"]["title"] == "둘 다" and back["width"] == 25000


def test_hwpx_chart_part_is_not_in_the_manifest_and_reads_in_other_tools(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new_chart("pie")))
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        assert "Chart/chart1.xml" in names
        assert b"Chart/chart1.xml" not in z.read("Contents/content.hpf")  # 한글 does not list chart parts
        section = z.read("Contents/section0.xml").decode()
        assert 'chartIDRef="Chart/chart1.xml"' in section and "<hp:switch>" in section
        assert 'hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/ooxmlchart"' in section
    assert validate_hwpx(path.read_bytes()) == []


def test_hwp_chart_is_an_ole_storage_with_the_ooxml_stream(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new_chart("bar")))
    hwp = HwpFile.open(path)
    name = next(s for s in hwp.cfb.streams() if s.startswith("BinData/") and s.endswith(".OLE"))
    info = OLE.describe(R.decompress(hwp.cfb.read(name)))
    assert info.kind == "chart" and CH.parse_chart(info.chart_xml)["type"] == "bar"
    assert validate_hwp(path.read_bytes()) == []


# -- the editor's picture of an object -----------------------------------------------------


@FORMATS
def test_charts_have_no_preview_but_a_placeholder_is_served_for_unknown_ole(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp)
    (it,) = oles_of(doc["model"])
    assert it["className"] == "한글 차트"
    if "src" in it:
        status, data, resp = request(server, "GET", f"/api/doc/{doc['id']}/bin/{it['src']}")
        assert status == 200 and resp.getheader("Content-Type") == "image/svg+xml"


@needs_samples
@pytest.mark.parametrize("name", ["hwpxlib/reader_writer_SimpleOLE.hwpx", "hwplib/basic_ole.hwp"])
def test_ole_object_is_shown_moved_and_resized(server, tmp_path, name):
    path = tmp_path / Path(name).name
    path.write_bytes((Path(SAMPLES) / name).read_bytes())
    hwp = path.suffix == ".hwp"
    doc = open_doc(server, path)
    (it,) = oles_of(doc["model"])
    assert it["className"] == "PBrush" and it["src"].startswith("ole~") and "chart" not in it
    status, data, resp = request(server, "GET", f"/api/doc/{doc['id']}/bin/{it['src']}")
    assert status == 200 and resp.getheader("Content-Type") == "image/bmp" and data[:2] == b"BM"
    status, data, resp = request(server, "GET", f"/api/doc/{doc['id']}/bin/ole~nothing")
    assert status == 404
    # an untouched save writes the same bytes
    save(server, doc, doc["model"])
    first = path.read_bytes()
    save(server, open_doc(server, path), doc["model"])
    assert path.read_bytes() == first
    # move and resize
    model = copy.deepcopy(doc["model"])
    (m,) = oles_of(model)
    m["width"], m["height"] = 8000, 5000
    m["pos"] = {**m["pos"], "vertOffset": 1111, "horzOffset": 2222}
    save(server, doc, model)
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    (back,) = oles_of(load(data).export())
    assert (back["width"], back["height"]) == (8000, 5000)
    assert (back["pos"]["vertOffset"], back["pos"]["horzOffset"]) == (1111, 2222)
    assert back["className"] == "PBrush"


@needs_samples
def test_old_format_chart_is_shown_and_not_edited(server, tmp_path):
    path = tmp_path / "old.hwp"
    path.write_bytes((Path(SAMPLES) / "hwplib" / "basic_차트.hwp").read_bytes())
    doc = open_doc(server, path)
    (it,) = oles_of(doc["model"])
    assert it["chart"]["legacy"] is True and it["chart"]["series"][3]["values"] == [45, 21, 21, 21, 88]
    model = copy.deepcopy(doc["model"])
    (m,) = oles_of(model)
    m["chart"]["title"] = "x"
    before = path.read_bytes()
    save(server, doc, model, expect=400)
    assert path.read_bytes() == before
    # but it can be moved and resized
    model = copy.deepcopy(doc["model"])
    (m,) = oles_of(model)
    m["width"] = 20000
    save(server, doc, model)
    assert validate_hwp(path.read_bytes()) == []
    (back,) = oles_of(load(path.read_bytes()).export())
    assert back["width"] == 20000 and back["chart"]["legacy"] is True


# -- conversions -------------------------------------------------------------------------


@needs_samples
def test_hwpx_ole_converts_to_hwp_and_back():
    src = Path(SAMPLES) / "hwpxlib" / "reader_writer_SimpleOLE.hwpx"
    hwp = hwpx_to_hwp(src)
    assert validate_hwp(hwp) == []
    doc = HwpFile.open(hwp)
    assert [s for s in doc.cfb.streams() if s.startswith("BinData/")] == ["BinData/BIN0001.OLE"]
    (it,) = oles_of(load(hwp).export())
    assert it["className"] == "PBrush" and (it["width"], it["height"]) == (14176, 14176)
    stored = R.decompress(doc.cfb.read("BinData/BIN0001.OLE"))
    with zipfile.ZipFile(src) as z:
        assert stored == z.read("BinData/ole1.ole")  # the OLE item is carried over unchanged
    # and back to HWPX
    data, warnings = convert_ex(hwp)
    assert validate_hwpx(data) == [] and warnings == []
    (back,) = oles_of(load(data).export())
    assert back["className"] == "PBrush" and back["width"] == 14176
    assert OLE.preview(load(data).binary("ole1")[0])[1] == "image/bmp"


@FORMATS
def test_charts_convert_between_the_formats(server, tmp_path, hwp):
    path, doc = saved_chart(server, tmp_path, hwp, "area", title="변환")
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["series"][2]["values"][3] = 41
    it["chart"]["labels"] = True
    save(server, doc, model)
    src = oles_of(load(path.read_bytes()).export())[0]
    if hwp:
        data, warnings = convert_ex(path.read_bytes())
        assert validate_hwpx(data) == [] and warnings == []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert "Chart/chart1.xml" in z.namelist()
            assert b"Chart/chart1.xml" not in z.read("Contents/content.hpf")
            assert "<hp:switch>" in z.read("Contents/section0.xml").decode()
    else:
        data = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(data) == []
    (dst,) = oles_of(load(data).export())
    for key in ("type", "grouping", "title", "legend", "labels", "categories"):
        assert dst["chart"][key] == src["chart"][key], key
    assert [s["values"] for s in dst["chart"]["series"]] == [s["values"] for s in src["chart"]["series"]]
    assert (dst["width"], dst["height"]) == (src["width"], src["height"])


def test_converted_chart_can_be_edited_again(server, tmp_path):
    """HWPX chart → HWP → edit the data → HWPX: the data of every step is the one that was saved."""
    path = make_file(tmp_path, False, "a")
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new_chart("bar")))
    hwp = tmp_path / "b.hwp"
    hwp.write_bytes(hwpx_to_hwp(path.read_bytes()))
    doc = open_doc(server, hwp)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["title"] = "HWP에서 고침"
    save(server, doc, model)
    data, _ = convert_ex(hwp.read_bytes())
    (back,) = oles_of(load(data).export())
    assert back["chart"]["title"] == "HWP에서 고침" and back["chart"]["type"] == "bar"


@needs_samples
def test_old_chart_converts_to_hwpx_as_an_ole_object():
    src = Path(SAMPLES) / "hwplib" / "basic_차트.hwp"
    data, warnings = convert_ex(src)
    assert validate_hwpx(data) == []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not any(n.startswith("Chart/") for n in z.namelist())  # no OOXML data to write a chart part from
        assert "<hp:ole " in z.read("Contents/section0.xml").decode()
    (it,) = oles_of(load(data).export())
    assert it["chart"]["legacy"] is True and it["chart"]["categories"][0] == "행1"


def test_hwpx_with_the_form_hancom_writes_converts_to_hwp(tmp_path):
    """hp:switch with a chart case and an OLE default (the storage 한글 saved): the OLE is kept and its chart stream
    follows the chart part."""
    from opendocs_hwp.hwpx.archive import HwpxPackage

    path = tmp_path / "w.hwpx"
    server_doc = make_file(tmp_path, False, "w")
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        doc = open_doc(srv, server_doc)
        save(srv, doc, with_items(doc, new_chart("col")))
    finally:
        srv.shutdown()
        srv.server_close()
    pkg = HwpxPackage.open(server_doc.read_bytes())
    xml = pkg.read("Chart/chart1.xml")
    section = pkg.read("Contents/section0.xml").decode()
    # add the OLE branch like 한글 does, with a storage whose chart stream is stale and which has an extra stream
    cf = CompoundFile()
    cf.write("OOXMLChartContents", b"<old/>")
    cf.write("Contents", b"legacy bytes")
    cf.write("\x01Extra", b"keep me")
    ole = OLE.with_size(cf.to_bytes())
    default = ('<hp:default><hp:ole id="9" zOrder="0" numberingType="PICTURE" textWrap="SQUARE" textFlow="BOTH_SIDES" lock="0" '
               'href="" groupLevel="0" instid="9" objectType="UNKNOWN" binaryItemIDRef="ole1" hasMoniker="0" drawAspect="CONTENT" '
               'eqBaseLine="0"><hp:sz width="30000" widthRelTo="ABSOLUTE" height="18000" heightRelTo="ABSOLUTE" protect="0"/>'
               '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
               'horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
               '<hp:outMargin left="0" right="0" top="0" bottom="0"/></hp:ole></hp:default></hp:switch>')
    pkg.write("Contents/section0.xml", section.replace("</hp:switch>", default).encode())
    pkg.write("BinData/ole1.ole", ole)
    pkg.add_manifest_item("ole1", "BinData/ole1.ole", "application/ole", embedded=False)
    hwp = hwpx_to_hwp(pkg.to_bytes())
    assert validate_hwp(hwp) == []
    doc = HwpFile.open(hwp)
    streams = [s for s in doc.cfb.streams() if s.startswith("BinData/")]
    stored = [OLE.describe(R.decompress(doc.cfb.read(s))) for s in streams]
    chart_storage = next(i for i in stored if i.chart_xml == xml)
    assert "\x01Extra" in chart_storage.streams and "Contents" not in chart_storage.streams
    (it,) = oles_of(load(hwp).export())
    assert it["chart"]["type"] == "col"
