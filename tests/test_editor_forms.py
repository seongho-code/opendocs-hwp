"""양식 개체 (form objects): the property-string parser, the FORM_OBJECT record, HWPX <-> HWP 5.0 conversion and the
editor model (server side): new objects, toggling a value, editing caption and text, byte-identical unchanged saves,
refused values. The browser side is in test_editor_forms_e2e.py."""

from __future__ import annotations

import copy
import io
import os
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import formobj as FO
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request, sample_doc
from test_editor_tables import FORMATS, known, open_doc, para, save

#: the property string of a check box saved by 한글 2024 (the task's observation), 412 characters
CHECK_PROPS = (
    "CommonSet:set:216:Name:wstring:9:CheckBox1 GroupName:wstring:0: TabStop:bool:1 TabOrder:int:3 Command:wstring:0: "
    "Editable:bool:1 ForeColor:int:0 BackColor:int:15921906 Enabled:bool:1 BorderType:int:0 DrawFrame:bool:1 "
    "Printable:bool:1  CharShapeSet:set:72:CharShapeID:int:40 FollowContext:bool:0 AutoSize:bool:0 WordWrap:bool:0  "
    "ButtonSet:set:66:Caption:wstring:3:동의함 Value:int:0 TriState:bool:0 BackStyle:int:1  ")

SAMPLES = os.environ.get("OPENDOCS_HWP_FORM_SAMPLES")  # a folder with hwpxlib's SimpleButtons/SimpleComboBox/SimpleEdit


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


# -- property strings and the record --------------------------------------------------------


def test_the_observed_property_string_round_trips_byte_exactly():
    units = FO.to_units(CHECK_PROPS)
    assert len(units) == 0x19C
    props = FO.parse_props(units)
    assert [p.name for p in props] == ["CommonSet", "CharShapeSet", "ButtonSet"]
    assert FO.serialize_props(props) == units
    assert FO.find(FO.find(props, "ButtonSet").value, "Caption").value == FO.to_units("동의함")


def test_a_wstring_may_hold_spaces_colons_and_astral_characters():
    inner = [FO.Prop("Caption", "wstring", FO.to_units("a b: c 😀 x")), FO.Prop("Value", "int", "1")]
    text = FO.serialize_props([FO.Prop("A", "set", inner)])
    assert "Caption:wstring:11:a b: c 😀 x".replace("😀", "\ud83d\ude00") in text  # 11 UTF-16 units
    props = FO.parse_props(text)
    assert FO.serialize_props(props) == text
    cap = FO.find(props[0].value, "Caption")
    assert FO.from_units(cap.value) == "a b: c 😀 x"


@pytest.mark.parametrize("bad", ["Name", "Name:wstring:9:abc", "A:set:5:x", "A:wstring:x:y ", "A:wstring:3:abcd "])
def test_malformed_property_strings_are_refused(bad):
    with pytest.raises(FO.FormError):
        FO.parse_props(FO.to_units(bad))


def test_the_record_layout_matches_what_was_observed():
    data = FO.build_record(FO.Record("+cbt", FO.to_units(CHECK_PROPS)))
    assert data[:8] == b"tbc+tbc+"
    assert data[8:12] == (0x19C).to_bytes(4, "little") and data[12:16] == (0x0043019C).to_bytes(4, "little")
    rec, form = FO.read(data)
    assert FO.build_record(rec) == data
    assert form.kind == "checkBtn" and form.attrs["caption"] == "동의함" and form.attrs["backColor"] == "#F2F2F2"
    assert form.attrs["charPrIDRef"] == "40" and form.attrs["value"] == "UNCHECKED"


def test_editing_a_form_changes_only_what_differs():
    rec, form = FO.read(FO.build_record(FO.Record("+cbt", FO.to_units(CHECK_PROPS))))
    props = rec.props
    FO.props_from_form(form, props)
    assert FO.serialize_props(props) == rec.text  # nothing changed
    form.attrs["value"] = "CHECKED"
    form.attrs["caption"] = "동의 안 함"
    FO.props_from_form(form, props)
    text = FO.from_units(FO.serialize_props(props))
    assert "Value:int:1 " in text and "Caption:wstring:6:동의 안 함 " in text
    assert text.replace("Value:int:1", "Value:int:0").replace("동의 안 함", "동의함").replace("wstring:6", "wstring:3") \
        .replace("set:69", "set:66") == CHECK_PROPS  # the set lengths follow
    assert FO.parse_props(FO.serialize_props(props))


@pytest.mark.parametrize("kind", FO.KINDS)
def test_every_kind_survives_hwpx_to_properties_and_back(kind):
    f = FO.Form(kind)
    f.attrs.update({"name": "n 1", "backColor": "#112233", "foreColor": "#FF0000", "tabOrder": "4"})
    if kind in ("comboBox", "listBox"):
        f.items = [("가", "1"), ("나 다", "2")]
        f.attrs["selectedValue"] = "2"
    if kind == "edit":
        f.text = "본문 text"
    if kind in ("btn", "checkBtn", "radioBtn"):
        f.attrs.update({"caption": "캡션", "value": "CHECKED", "radioGroupName": "g"})
    text = FO.serialize_props(FO.default_props(f))
    rec = FO.Record(FO.ID_OF_KIND[kind], text)
    back = FO.read(FO.build_record(rec))[1]
    assert back.kind == kind and back.attrs == f.attrs and back.items == f.items and back.text == f.text


# -- editor model ---------------------------------------------------------------------------


def make_file(tmp_path, hwp: bool, name: str = "f"):
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    if hwp:
        path.write_bytes(sample_doc().to_hwp_bytes())
    else:
        sample_doc().save(path)
    return path


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def forms_of(model: dict) -> list[dict]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "form":
                    out.append(it)
                for lst in it.get("lists", ()):
                    walk(lst["paragraphs"])

    for sec in model["sections"]:
        walk(sec["paragraphs"])
    return out


def new_form(form: str, tmp: str, **over) -> dict:
    item = {"tmp": tmp, "cs": 0, "kind": "form", "form": form, "inline": True, "zOrder": 0, "outMargin": [0, 0, 0, 0],
            "pos": {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT",
                    "vertOffset": 0, "horzOffset": 0, "flowWithText": True, "textWrap": "TOP_AND_BOTTOM"},
            "width": 9000, "height": 1984}
    item.update(over)
    return item


def with_forms(doc, items, tmp="host"):
    model = copy.deepcopy(doc["model"])
    host = para(tmp=tmp)
    host["items"] = items
    model["sections"][0]["paragraphs"].insert(1, host)
    return model


ALL = [("check", {"caption": "동의함", "value": "CHECKED", "name": "CheckBox1"}),
       ("radio", {"caption": "남", "radioGroupName": "sex", "value": "UNCHECKED", "name": "R1"}),
       ("button", {"caption": "보내기", "name": "B1"}),
       ("edit", {"text": "홍길동", "name": "E1"}),
       ("combo", {"items": [{"text": "서울", "value": "s"}, {"text": "부산", "value": "b"}], "selected": "b", "name": "C1"}),
       ("list", {"items": [{"text": "a", "value": "1"}], "selected": "1", "name": "L1"}),
       ("scroll", {"value": 30, "min": 0, "max": 100, "name": "S1"})]
#: what HWP 5.0 can hold: 한글 rejects a scroll bar written with a guessed encoding, so the writer refuses it
ALL_HWP = ALL[:-1]


@FORMATS
def test_new_form_objects_are_saved_and_read_back(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    kinds = ALL_HWP if hwp else ALL
    items = [new_form(f, f"t{i}", **fields) for i, (f, fields) in enumerate(kinds)]
    model = with_forms(doc, items)
    saved = save(server, doc, model)
    assert {"host", *(f"t{i}" for i in range(len(kinds)))} <= set(saved["created"])
    got = forms_of(check(path, hwp))
    assert [g["form"] for g in got] == [f for f, _ in kinds]
    for g, (_, fields) in zip(got, kinds):
        for k, v in fields.items():
            assert g[k] == v, (g["form"], k)
        assert g["inline"] is True and g["width"] == 9000 and g["height"] == 1984
    again = known(model, saved["created"])
    data = path.read_bytes()
    save(server, doc, again)
    assert path.read_bytes() == data  # nothing changed -> the same bytes


@FORMATS
def test_toggling_a_value_and_editing_caption_and_text_are_saved(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_forms(doc, [new_form("check", "a", caption="동의", value="UNCHECKED"),
                             new_form("edit", "b", text="x"), new_form("combo", "c", items=[], selected="")])
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    check_box, edit, combo = forms_of(model)
    check_box.update({"value": "CHECKED", "caption": "동의함", "width": 5000})
    edit["text"] = "두 줄\n입니다"
    combo.update({"items": [{"text": "하나", "value": "1"}], "selected": "1"})
    save(server, doc, model)
    c, e, o = forms_of(check(path, hwp))
    assert (c["value"], c["caption"], c["width"]) == ("CHECKED", "동의함", 5000)
    assert e["text"] == "두 줄\n입니다"
    assert o["items"] == [{"text": "하나", "value": "1"}] and o["selected"] == "1"


@FORMATS
@pytest.mark.parametrize("bad", [
    {"value": "MAYBE"}, {"caption": "x" * 300}, {"caption": "a\x01"}, {"backColor": "red"}, {"foreColor": "#12"},
    {"borderType": -1}, {"borderType": "5"}, {"drawFrame": 1}, {"items": "x"}, {"items": [{"text": 1, "value": ""}]},
    {"width": 0}, {"height": 10**9}, {"inline": False}, {"form": "nope"}, {"backStyle": "CLEAR"},
])
def test_bad_form_objects_are_refused_and_leave_the_file_alone(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    before = path.read_bytes()
    item = new_form("check", "a", caption="c")
    item.update(bad)
    save(server, doc, with_forms(doc, [item]), expect=400)
    assert path.read_bytes() == before


@FORMATS
def test_bad_edits_of_a_known_form_object_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_forms(doc, [new_form("check", "a")])
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    before = path.read_bytes()
    for bad in ({"value": "x"}, {"width": 0}, {"name": "x" * 300}):
        m = copy.deepcopy(model)
        forms_of(m)[0].update(bad)
        save(server, doc, m, expect=400)
    assert path.read_bytes() == before


def test_hwpx_saved_as_hwp_keeps_the_form_objects(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = with_forms(doc, [new_form(f, f"t{i}", **fields) for i, (f, fields) in enumerate(ALL_HWP)])
    target = tmp_path / "converted.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(target)})
    assert status == 200, saved
    got = forms_of(check(target, True))
    assert [(g["form"], g.get("caption"), g.get("text")) for g in got][:4] == [
        ("check", "동의함", None), ("radio", "남", None), ("button", "보내기", None), ("edit", None, "홍길동")]


# -- conversion -----------------------------------------------------------------------------


def hwpx_with_forms(tmp_path, server) -> bytes:
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_forms(doc, [new_form(f, f"t{i}", **fields) for i, (f, fields) in enumerate(ALL_HWP)]))
    return path.read_bytes()


def form_elements(hwpx: bytes) -> list[tuple[str, dict]]:
    import xml.etree.ElementTree as ET
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(hwpx)).read("Contents/section0.xml"))
    return [(e.tag.rsplit("}", 1)[-1], dict(e.attrib)) for e in root.iter() if e.tag.rsplit("}", 1)[-1] in FO.ID_OF_KIND]


def test_hwpx_to_hwp_to_hwpx_keeps_the_form_objects(server, tmp_path):
    hwpx = hwpx_with_forms(tmp_path, server)
    hwp = hwpx_to_hwp(hwpx)
    assert validate_hwp(hwp) == []
    back = convert(hwp)
    assert validate_hwpx(back) == []
    keep = ("caption", "value", "name", "radioGroupName", "backColor", "foreColor", "borderTypeIDRef", "selectedValue",
            "min", "max")
    a, b = form_elements(hwpx), form_elements(back)
    assert [t for t, _ in a] == [t for t, _ in b] == ["checkBtn", "radioBtn", "btn", "edit", "comboBox", "listBox"]
    for (_, x), (_, y) in zip(a, b):
        assert {k: x[k] for k in keep if k in x} == {k: y[k] for k in keep if k in x}


def test_hwp_to_hwpx_converts_a_form_control_instead_of_failing(server, tmp_path):
    hwpx = hwpx_with_forms(tmp_path, server)
    hwp = hwpx_to_hwp(hwpx)
    out = convert(hwp)
    assert len(form_elements(out)) == 6


@pytest.mark.skipif(not SAMPLES or not (Path(SAMPLES) / "SimpleButtons.hwpx").exists(), reason="no hwpxlib form samples")
@pytest.mark.parametrize("name", ["SimpleButtons", "SimpleComboBox", "SimpleEdit"])
def test_hwpxlib_samples_open_convert_and_stay_unchanged(server, tmp_path, name):
    src = Path(SAMPLES) / f"{name}.hwpx"
    work = tmp_path / src.name
    work.write_bytes(src.read_bytes())
    doc = open_doc(server, work)
    got = forms_of(doc["model"])
    assert got and all(g["form"] for g in got)
    save(server, doc, copy.deepcopy(doc["model"]))
    assert [e for e in form_elements(work.read_bytes())] == form_elements(src.read_bytes())
    hwp = hwpx_to_hwp(src.read_bytes())
    assert validate_hwp(hwp) == []
    assert [t for t, _ in form_elements(convert(hwp))] == [t for t, _ in form_elements(src.read_bytes())]


# -- scroll bars are not written to HWP 5.0 ----------------------------------------------------


def test_scroll_bar_is_refused_in_hwp_with_a_message(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    before = path.read_bytes()
    model = with_forms(doc, [new_form("scroll", "t0", value=30, min=0, max=100)])
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400 and "스크롤 막대" in str(body) and path.read_bytes() == before
    # the adapter is as before: a fine change still saves
    save(server, doc, with_forms(doc, [new_form("check", "t0", caption="a")]))
    assert [g["form"] for g in forms_of(check(path, True))] == ["check"]


def test_hwpx_scroll_bar_to_hwp_conversion_says_why(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_forms(doc, [new_form("scroll", "t0", value=30, min=0, max=100)]))
    with pytest.raises(R.HwpError, match="스크롤 막대"):
        hwpx_to_hwp(path.read_bytes())
