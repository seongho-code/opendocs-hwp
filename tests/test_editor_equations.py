"""Equations in the editor (server side): the exported eq fields, new equations (new-control protocol), editing known
equations, byte-identical unchanged saves, refused values, HWPX → .hwp. The browser side is in
test_editor_equations_e2e.py."""

from __future__ import annotations

import copy
import io
import zipfile
import os
import struct
import threading
from pathlib import Path

import pytest

from opendocs_hwp.app import equations as EQ
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request, sample_doc
from test_editor_tables import FORMATS, known, open_doc, para, save

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
SAMPLE_HWPX = Path(SAMPLES or "/nonexistent") / "hwpxlib" / "reader_writer_SimpleEquation.hwpx"
SAMPLE_HWP = Path(SAMPLES or "/nonexistent") / "hwplib" / "basic_수식.hwp"


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def make_file(tmp_path, hwp: bool, name: str = "e"):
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


def equations_of(model: dict) -> list[dict]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "equation":
                    out.append(it)
                for lst in it.get("lists", ()):
                    walk(lst["paragraphs"])

    for sec in model["sections"]:
        walk(sec["paragraphs"])
    return out


def new_equation(script="{a} over {b}", tmp="eq1", **over) -> dict:
    eq = {"script": script, "size": 1100, "color": "#000000", "lineMode": "CHAR", "baseLine": 61}
    eq.update(over.pop("eq", {}))
    item = {"tmp": tmp, "cs": 0, "kind": "equation", "inline": True, "width": 2400, "height": 3200, "zOrder": 0,
            "outMargin": [56, 56, 0, 0], "pos": {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "PARA",
                                                  "horzAlign": "LEFT", "vertOffset": 0, "horzOffset": 0,
                                                  "flowWithText": True, "textWrap": "TOP_AND_BOTTOM"},
            "eq": eq}
    item.update(over)
    return item


def with_equation(doc, item, tmp="host"):
    model = copy.deepcopy(doc["model"])
    host = para(tmp=tmp)
    host["items"] = [item]
    model["sections"][0]["paragraphs"].insert(1, host)
    return model


# -- new equations ---------------------------------------------------------------------


@FORMATS
def test_a_new_equation_is_saved_and_read_back(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    script = 'sum _{k=1} ^{n} k = {n(n+1)} over 2 "한글"'
    model = with_equation(doc, new_equation(script, eq={"color": "#FF0000", "lineMode": "LINE", "size": 1300}))
    saved = save(server, doc, model)
    assert {"eq1", "host"} <= set(saved["created"])
    (eq,) = equations_of(check(path, hwp))
    assert eq["eq"]["script"] == script
    assert (eq["eq"]["size"], eq["eq"]["color"], eq["eq"]["lineMode"], eq["eq"]["baseLine"]) == (1300, "#FF0000", "LINE", 61)
    assert (eq["width"], eq["height"], eq["inline"]) == (2400, 3200, True)
    assert eq["eq"]["version"] == EQ.DEFAULT_VERSION and eq["eq"]["font"] == EQ.DEFAULT_FONT
    again = known(model, saved["created"])
    data = path.read_bytes()
    save(server, doc, again)
    assert path.read_bytes() == data  # nothing changed → the same bytes


@FORMATS
def test_an_equation_script_with_markup_characters_survives(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    script = 'a < b & c > d "q" \'s\' #\n x'
    save(server, doc, with_equation(doc, new_equation(script)))
    (eq,) = equations_of(check(path, hwp))
    assert eq["eq"]["script"] == script


def test_hwpx_with_a_new_equation_saved_as_hwp(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = with_equation(doc, new_equation("x^2 + y^2 = r^2"))
    target = tmp_path / "converted.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(target)})
    assert status == 200, saved
    (eq,) = equations_of(check(target, True))
    assert eq["eq"]["script"] == "x^2 + y^2 = r^2"


@FORMATS
@pytest.mark.parametrize("bad", [
    {"eq": {"script": 5}}, {"eq": {"script": "x" * 20001}}, {"eq": {"script": "a\x01b"}}, {"eq": {"script": "\ud800"}},
    {"eq": {"size": 0}}, {"eq": {"size": 10**6}}, {"eq": {"size": "1000"}}, {"eq": {"size": True}},
    {"eq": {"color": "red"}}, {"eq": {"color": "#12345"}}, {"eq": {"lineMode": "BOTH"}}, {"eq": {"baseLine": 101}},
    {"eq": {"baseLine": -1}}, {"eq": {"version": "x" * 100}},
    {"width": 0}, {"height": 10**9}, {"width": "5"}, {"inline": False}, {"eq": None}, {"eq": "x"},
])
def test_bad_new_equations_are_refused_and_leave_the_file_alone(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    before = path.read_bytes()
    item = new_equation()
    for k, v in bad.items():
        if k == "eq" and isinstance(v, dict):
            item["eq"].update(v)
        else:
            item[k] = v
    save(server, doc, with_equation(doc, item), expect=400)
    assert path.read_bytes() == before


# -- known equations -----------------------------------------------------------------------


@FORMATS
def test_editing_a_known_equation_changes_script_size_and_box_only(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_equation(doc, new_equation("a+b", eq={"baseLine": 50}))
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    (it,) = equations_of(model)
    it["eq"].update({"script": "sqrt {x}", "size": 1500, "color": "#0000FF", "baseLine": 40})
    it["width"], it["height"] = 3000, 1800
    save(server, doc, model)
    (eq,) = equations_of(check(path, hwp))
    assert eq["eq"] == {"script": "sqrt {x}", "size": 1500, "color": "#0000FF", "lineMode": "CHAR", "baseLine": 40,
                        "version": EQ.DEFAULT_VERSION, "font": EQ.DEFAULT_FONT}
    assert (eq["width"], eq["height"]) == (3000, 1800)
    assert {k: eq["pos"][k] for k in it["pos"]} == it["pos"] and eq["outMargin"] == it["outMargin"]
    # bad values on a known equation are refused too, and the file stays
    before = path.read_bytes()
    model2 = copy.deepcopy(model)
    equations_of(model2)[0]["eq"]["color"] = "blue"
    save(server, doc, model2, expect=400)
    model3 = copy.deepcopy(model)
    equations_of(model3)[0]["height"] = 0
    save(server, doc, model3, expect=400)
    assert path.read_bytes() == before


@pytest.mark.skipif(not SAMPLE_HWPX.exists(), reason="sample files not available")
@pytest.mark.parametrize("path", [SAMPLE_HWPX, SAMPLE_HWP], ids=["hwpx", "hwp"])
def test_samples_unchanged_and_edited(server, tmp_path, path):
    if not path.exists():
        pytest.skip("no such sample")
    hwp = path.suffix == ".hwp"
    work = tmp_path / path.name
    work.write_bytes(path.read_bytes())
    doc = open_doc(server, work)
    (eq,) = equations_of(doc["model"])
    assert eq["eq"]["script"].strip()
    before = work.read_bytes()
    save(server, doc, copy.deepcopy(doc["model"]))
    assert parts(work.read_bytes(), hwp) == parts(before, hwp)  # an unchanged equation: the same content
    model = copy.deepcopy(doc["model"])
    (it,) = equations_of(model)
    it["eq"]["script"] = "{1} over {2} + alpha"
    it["eq"]["size"] = 1400
    it["width"], it["height"] = 2500, 2600
    save(server, doc, model)
    (back,) = equations_of(load(work.read_bytes()).export())
    assert back["eq"]["script"] == "{1} over {2} + alpha" and back["eq"]["size"] == 1400
    assert (back["width"], back["height"]) == (2500, 2600)
    assert back["eq"]["baseLine"] == eq["eq"]["baseLine"] and back["eq"]["font"] == eq["eq"]["font"]
    assert (validate_hwp(work.read_bytes()) if hwp else validate_hwpx(work.read_bytes())) == []


def parts(data: bytes, hwp: bool) -> dict:
    """The content of every package part (HWPX) or the whole file (HWP; a re-saved CFB keeps its streams)."""
    if hwp:
        cfb = load(data).file.cfb
        return {n: cfb.read(n) for n in cfb.streams()}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_hwp5_eqedit_roundtrip_keeps_the_unknown_tail():
    eq = {"script": "x", "size": 1000, "color": "#102030", "lineMode": "LINE", "baseLine": 61,
          "version": "Equation Version 60", "font": "HYhwpEQ"}
    data = EQ.eqedit_data(eq)
    assert EQ.parse_eqedit(data) == eq
    old = struct.pack("<I", 0x10) + data[4:] + b"\x07\x08"
    new = EQ.eqedit_data({**eq, "script": "yy", "lineMode": "CHAR"}, old)
    assert struct.unpack_from("<I", new)[0] == 0x10 and new.endswith(b"\x07\x08")
    assert EQ.parse_eqedit(new)["script"] == "yy"
    assert EQ.parse_eqedit(b"\x01") is None
