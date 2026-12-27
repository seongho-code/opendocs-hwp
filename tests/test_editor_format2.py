"""Advanced character/paragraph formatting and tab definitions, server side: the 확장 fields of 글자/문단 모양
(new shapes in both formats, read back), new tab definitions (HWPX hh:tabPr, HWP 5.0 TAB_DEF + ID_MAPPINGS), refused
values, unchanged files staying byte-identical, and both conversions between the formats keeping everything."""

from __future__ import annotations

import copy
import struct

import pytest

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request, sample_doc, server  # noqa: F401  (server is a fixture)

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

CHAR = dict(relSize=[80, 70, 60, 90, 100, 110, 120], offset=[10, -20, 30, 0, 5, -5, 15], outline="DASH", shadow="CONTINUOUS",
            shadowColor="#FF0000", shadowX=20, shadowY=-5, emboss=True, underline="BOTTOM", underlineShape="WAVE",
            underlineColor="#0000FF", strike=True, strikeShape="DASH_DOT", strikeColor="#00AA00", symMark="RING_ABOVE",
            useFontSpace=True, useKerning=True)
PARA = dict(breakLatin="HYPHENATION", breakNonLatin="BREAK_WORD", widowOrphan=True, keepWithNext=True, keepLines=True,
            pageBreakBefore=True, condense=30, vAlign="CENTER", lineWrap="SQUEEZE", snapToGrid=False)
TABS = {"autoLeft": True, "autoRight": True, "tabs": [{"pos": 5000, "type": "LEFT", "leader": "NONE"},
                                                      {"pos": 12000, "type": "CENTER", "leader": "DASH"},
                                                      {"pos": 20000, "type": "RIGHT", "leader": "DOT"},
                                                      {"pos": 30000, "type": "DECIMAL", "leader": "SOLID"}]}


def open_sample(server, tmp_path, hwp, name="f"):  # noqa: F811
    path = tmp_path / (f"{name}.hwp" if hwp else f"{name}.hwpx")
    if hwp:
        path.write_bytes(sample_doc().to_hwp_bytes())
    else:
        sample_doc().save(path)
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    return path, doc, copy.deepcopy(doc["model"])


def check(data, hwp):
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []


def add_shapes(model, char=None, para=None, tabs=None):
    """Append a char shape, tab definition and paragraph shape to the model; returns (cs id, ps id, tab id)."""
    p = model["sections"][0]["paragraphs"][1]
    base_cs = next(i["cs"] for i in p["items"] if "t" in i)
    cs_id = ps_id = tab_id = None
    if char is not None:
        cs_id = len(model["charShapes"])
        model["charShapes"].append(dict(model["charShapes"][base_cs], id=cs_id, base=base_cs, **char))
        for it in p["items"]:
            if "t" in it:
                it["cs"] = cs_id
    if tabs is not None:
        tab_id = len(model["tabDefs"])
        model["tabDefs"].append({"id": tab_id, **tabs})
    if para is not None or tabs is not None:
        ps_id = len(model["paraShapes"])
        extra = dict(para or {})
        if tab_id is not None:
            extra["tabDef"] = tab_id
        model["paraShapes"].append(dict(model["paraShapes"][p["ps"]], id=ps_id, base=p["ps"], **extra))
        p["ps"] = ps_id
    return cs_id, ps_id, tab_id


def save(server, doc, model, path=None):  # noqa: F811
    body = {"model": model}
    if path is not None:
        body["path"] = str(path)
    return request(server, "POST", f"/api/doc/{doc['id']}/save", body)


def same_fields(shape, want):
    for k, v in want.items():
        assert shape[k] == v, (k, shape[k], v)


@FORMATS
def test_char_effects_and_para_options_round_trip(server, tmp_path, hwp):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, hwp)
    cs_id, ps_id, tab_id = add_shapes(model, CHAR, PARA, TABS)
    status, saved, _ = save(server, doc, model)
    assert status == 200, saved
    data = path.read_bytes()
    check(data, hwp)
    back = load(data).export()
    same_fields(back["charShapes"][cs_id], CHAR)
    same_fields(back["paraShapes"][ps_id], {**PARA, "tabDef": tab_id})
    assert back["tabDefs"][tab_id] == {"id": tab_id, **TABS}
    p = back["sections"][0]["paragraphs"][1]
    assert p["ps"] == ps_id and next(i["cs"] for i in p["items"] if "t" in i) == cs_id

    # saving the same tables again adds nothing
    status, _, _ = save(server, doc, model)
    assert status == 200 and path.read_bytes() == data
    # the existing shapes are unchanged
    assert back["charShapes"][:cs_id] == doc["model"]["charShapes"]
    assert back["tabDefs"][:tab_id] == doc["model"]["tabDefs"]


@FORMATS
def test_unchanged_file_stays_byte_identical(server, tmp_path, hwp):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, hwp)
    before = path.read_bytes()
    status, _, _ = save(server, doc, model)
    assert status == 200 and path.read_bytes() == before
    # a new shape that equals an old one in every field is not what the editor sends, but a shape without changes
    # relative to its base is still added as a copy and validates
    cs_id, ps_id, _ = add_shapes(model, {"useKerning": True})
    assert save(server, doc, model)[0] == 200
    check(path.read_bytes(), hwp)


@FORMATS
def test_each_char_field_alone(server, tmp_path, hwp):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, hwp)
    singles = [{"relSize": [50] * 7}, {"offset": [-100] * 7}, {"outline": "THICK"}, {"shadow": "DROP", "shadowX": -30},
               {"emboss": True}, {"engrave": True}, {"underline": "TOP", "underlineShape": "DOUBLE_SLIM"},
               {"strike": True, "strikeShape": "WAVE"}, {"symMark": "COLON"}, {"useFontSpace": True}, {"useKerning": True},
               {"shadow": "DROP", "shadowColor": "#123456"}]
    base = model["sections"][0]["paragraphs"][1]
    base_cs = next(i["cs"] for i in base["items"] if "t" in i)
    first = len(model["charShapes"])
    for k, change in enumerate(singles):
        model["charShapes"].append(dict(model["charShapes"][base_cs], id=first + k, base=base_cs, **change))
    status, saved, _ = save(server, doc, model)
    assert status == 200, saved
    check(path.read_bytes(), hwp)
    back = load(path.read_bytes()).export()
    for k, change in enumerate(singles):
        same_fields(back["charShapes"][first + k], change)
        # everything the change did not name stayed as in the base shape
        for key, value in model["charShapes"][base_cs].items():
            if key not in change and key not in ("id", "base"):
                assert back["charShapes"][first + k][key] == value, (change, key)


@FORMATS
def test_tab_definitions_are_shared_and_ordered(server, tmp_path, hwp):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, hwp)
    n = len(model["tabDefs"])
    model["tabDefs"].append({"id": n, "autoLeft": False, "autoRight": False, "tabs": [
        {"pos": 9000, "type": "RIGHT", "leader": "DOT"}, {"pos": 3000, "type": "LEFT", "leader": "NONE"}]})
    model["tabDefs"].append({"id": n + 1, "autoLeft": False, "autoRight": True, "tabs": []})
    status, saved, _ = save(server, doc, model)
    assert status == 200, saved
    data = path.read_bytes()
    check(data, hwp)
    back = load(data).export()
    assert len(back["tabDefs"]) == n + 2
    # stops are stored sorted by position
    assert [t["pos"] for t in back["tabDefs"][n]["tabs"]] == [3000, 9000]
    assert back["tabDefs"][n + 1]["autoRight"] is True and back["tabDefs"][n + 1]["tabs"] == []
    if hwp:
        # ID_MAPPINGS counts the tab definitions, the records follow each other in DocInfo
        info = HwpFile.open(path)
        recs = info.docinfo
        mapping = next(r for r in recs if r.tag == R.TAG_ID_MAPPINGS)
        assert struct.unpack_from("<i", mapping.data, 40)[0] == n + 2
        tags = [r.tag for r in recs if r.tag == R.TAG_TAB_DEF]
        assert len(tags) == n + 2
        stop = next(r for r in recs if r.tag == R.TAG_TAB_DEF and struct.unpack_from("<i", r.data, 4)[0] == 2)
        # the file stores positions doubled, like margins
        assert struct.unpack_from("<i", stop.data, 8)[0] == 6000 and stop.data[12] == 0
    else:
        from helpers import parse_part, HH
        header = parse_part(data, "Contents/header.xml")
        tab_props = header.find(f".//{HH}tabProperties")
        assert tab_props.get("itemCnt") == str(n + 2)
        items = list(tab_props)[n].findall(f".//{HH}tabItem")
        assert {i.get("pos") for i in items} == {"3000", "6000", "9000", "18000"}  # unit-based and doubled branch


@FORMATS
def test_conversions_keep_the_new_fields(server, tmp_path, hwp):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, hwp)
    cs_id, ps_id, tab_id = add_shapes(model, CHAR, PARA, TABS)
    out = tmp_path / ("converted.hwpx" if hwp else "converted.hwp")
    status, saved, _ = save(server, doc, model, out)
    assert status == 200, saved
    if hwp:
        # .hwp opened and saved as .hwpx: the server converts (see test_hwp5_to_hwpx for the converter itself)
        check(out.read_bytes(), False)
        data = out.read_bytes()
    else:
        check(out.read_bytes(), True)
        data = out.read_bytes()
    back = load(data).export()
    same_fields(back["charShapes"][cs_id], CHAR)
    same_fields(back["paraShapes"][ps_id], {**PARA, "tabDef": tab_id})
    assert back["tabDefs"][tab_id]["tabs"] == TABS["tabs"]
    assert back["tabDefs"][tab_id]["autoLeft"] and back["tabDefs"][tab_id]["autoRight"]


def test_hwp_to_hwpx_converter_keeps_the_new_fields(server, tmp_path):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, True)
    cs_id, ps_id, tab_id = add_shapes(model, CHAR, PARA, TABS)
    assert save(server, doc, model)[0] == 200
    hwpx = convert(path.read_bytes())
    check(hwpx, False)
    back = load(hwpx).export()
    same_fields(back["charShapes"][cs_id], CHAR)
    same_fields(back["paraShapes"][ps_id], {**PARA, "tabDef": tab_id})
    assert back["tabDefs"][tab_id]["tabs"] == TABS["tabs"]


BAD_CHARS = [
    ({"outline": "WAVY"}, "outline"), ({"shadow": "BLUR"}, "shadow"), ({"shadowX": 101}, "shadowX"),
    ({"shadowY": True}, "shadowY"), ({"shadowColor": "red"}, "shadowColor"), ({"relSize": [9] * 7}, "relSize"),
    ({"relSize": [100] * 6}, "relSize"), ({"offset": [101] * 7}, "offset"), ({"symMark": "STAR"}, "symMark"),
    ({"underlineShape": "ZIGZAG"}, "underlineShape"), ({"strikeShape": 3}, "strikeShape"),
    ({"useKerning": 1}, "useKerning"), ({"emboss": True, "engrave": True}, "embossed and engraved"),
]
BAD_PARAS = [
    ({"breakLatin": "ANY"}, "breakLatin"), ({"breakNonLatin": "HYPHENATION"}, "breakNonLatin"),
    ({"condense": 76}, "condense"), ({"condense": -1}, "condense"), ({"vAlign": "MIDDLE"}, "vAlign"),
    ({"lineWrap": "WRAP"}, "lineWrap"), ({"widowOrphan": "yes"}, "widowOrphan"), ({"snapToGrid": 0}, "snapToGrid"),
    ({"tabDef": 9999}, "tab definition"), ({"tabDef": "1"}, "tabDef"),
]
BAD_TABS = [
    ({"autoLeft": 1, "autoRight": False, "tabs": []}, "tab definition"),
    ({"autoLeft": False, "autoRight": False, "tabs": [{"pos": -3_000_000, "type": "LEFT", "leader": "NONE"}]}, "tab stop"),
    ({"autoLeft": False, "autoRight": False, "tabs": [{"pos": 100, "type": "MIDDLE", "leader": "NONE"}]}, "tab stop"),
    ({"autoLeft": False, "autoRight": False, "tabs": [{"pos": 100, "type": "LEFT", "leader": "WIGGLY"}]}, "tab stop"),
    ({"autoLeft": False, "autoRight": False, "tabs": [{"pos": 100, "type": "LEFT", "leader": "NONE"},
                                                       {"pos": 100, "type": "RIGHT", "leader": "NONE"}]}, "two stops"),
    ({"autoLeft": False, "autoRight": False, "tabs": [{"pos": k * 10, "type": "LEFT", "leader": "NONE"} for k in range(65)]}, "tab list"),
    ({"autoLeft": False, "autoRight": False, "tabs": "none"}, "tab list"),
]


@FORMATS
def test_refused_values_leave_the_file_alone(server, tmp_path, hwp):  # noqa: F811
    path, doc, model = open_sample(server, tmp_path, hwp)
    original = path.read_bytes()
    n_cs, n_ps = len(model["charShapes"]), len(model["paraShapes"])
    for change, words in BAD_CHARS:
        bad = copy.deepcopy(model)
        bad["charShapes"].append(dict(bad["charShapes"][0], id=n_cs, base=0, **change))
        status, err, _ = save(server, doc, bad)
        assert status == 400 and words in err["error"], (change, err)
    for change, words in BAD_PARAS:
        bad = copy.deepcopy(model)
        bad["paraShapes"].append(dict(bad["paraShapes"][0], id=n_ps, base=0, **change))
        status, err, _ = save(server, doc, bad)
        assert status == 400 and words in err["error"], (change, err)
    for definition, words in BAD_TABS:
        bad = copy.deepcopy(model)
        bad["tabDefs"].append({"id": len(bad["tabDefs"]), **definition})
        status, err, _ = save(server, doc, bad)
        assert status == 400 and words in err["error"], (definition, err)
    bad = copy.deepcopy(model)
    bad["tabDefs"] = bad["tabDefs"][:-1]
    status, err, _ = save(server, doc, bad)
    assert status == 400 and "tab definition table" in err["error"]
    assert path.read_bytes() == original


def test_hwpx_tab_items_without_a_switch_and_hwp_double_branch_read(tmp_path):
    """한글 keeps each stop twice (HwpUnitChar case: unit-based, default: binary = doubled); the HWPX→HWP writer
    must store one stop, with the doubled value."""
    from opendocs_hwp import HwpxDocument
    from opendocs_hwp.hwp5.document import HwpFile

    doc = HwpxDocument()
    doc.add_paragraph("x")
    model = load(doc.to_bytes())
    m = model.export()
    m["tabDefs"].append({"id": len(m["tabDefs"]), "autoLeft": False, "autoRight": False,
                         "tabs": [{"pos": 4321, "type": "RIGHT", "leader": "DOT"}]})
    p = m["sections"][0]["paragraphs"][0]
    ps = len(m["paraShapes"])
    m["paraShapes"].append(dict(m["paraShapes"][p["ps"]], id=ps, base=p["ps"], tabDef=len(m["tabDefs"]) - 1))
    p["ps"] = ps
    model.apply(m)
    hwp_path = tmp_path / "t.hwp"
    # the HWPX package as .hwp through the writer used by "save as .hwp"
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp  # noqa: PLC0415
    hwp_path.write_bytes(hwpx_to_hwp(model.to_bytes()))
    stops = [r for r in HwpFile.open(hwp_path).docinfo if r.tag == R.TAG_TAB_DEF and struct.unpack_from("<i", r.data, 4)[0]]
    assert len(stops) == 1 and struct.unpack_from("<i", stops[0].data, 4)[0] == 1
    assert struct.unpack_from("<i", stops[0].data, 8)[0] == 8642
