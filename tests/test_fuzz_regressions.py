"""Minimal reproducers of the bugs the fuzzers (test_fuzz_*.py) found."""

from __future__ import annotations

import json
import threading

import pytest

from fuzz_lib import POS, Client, flat_text, fresh_dir, png, sample_sources, synthetic_sources
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import ApiError, EditorServer, load
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from test_fuzz_corrupt import raw_request


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def syn(name: str):
    return next(s for s in synthetic_sources() if s[0] == name)


def sample(name: str):
    found = [s for s in sample_sources() if s[0] == name]
    if not found:
        pytest.skip(f"{name} not available")
    return found[0]


def test_hwp_with_astral_characters_opens_and_saves_stable(server):
    doc = HwpxDocument()
    doc.add_paragraph("a😀b")
    folder = fresh_dir()
    path = folder / "astral.hwp"
    path.write_bytes(doc.to_hwp_bytes())
    status, answer = raw_request(server, "POST", "/api/open", json.dumps({"path": str(path)}).encode())
    assert status == 200  # lone surrogates in the model used to give a 500
    assert "a😀b" in flat_text(json.loads(answer)["model"])
    c = Client(path.read_bytes(), "hwp", folder, "again")
    c.save()
    first = c.path.read_bytes()
    c.save()
    assert c.path.read_bytes() == first


def test_unchanged_hwp_export_keys_are_stable():
    name, data, ext = sample("basic_필드-누름틀.hwp")
    adapter = load(data)
    assert json.dumps(adapter.export(), sort_keys=True) == json.dumps(adapter.export(), sort_keys=True)
    c = Client(data, ext, fresh_dir())  # field ends used to get new keys per export: the second save rewrote them
    c.save()
    once = c.path.read_bytes()
    c.save()
    assert c.path.read_bytes() == once


def test_picture_into_hwp_with_orphan_bindata_converts():
    name, data, ext = sample("basic_blank.hwp")
    c = Client(data, ext, fresh_dir())
    up = c.doc.adapter.uploads.add(png(8, 8))
    item = {"tmp": c.tmp(), "cs": 0, "kind": "picture", "src": up.id, "inline": True, "width": 3000, "height": 2000,
            "zOrder": 0, "outMargin": [0, 0, 0, 0], "pos": dict(POS, textWrap="SQUARE")}
    c.model["sections"][0]["paragraphs"][-1]["items"].append(item)
    c.save()
    hwp_to_hwpx(c.path.read_bytes())  # raised "picture refers to BinData 1, which DocInfo does not list"


def test_rewritten_paragraphs_keep_their_keys():
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    for p in c.model["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if "t" in it:
                it["t"] += "x"
                break
    c.save()
    after = c.path.read_bytes()
    c.save()
    assert c.path.read_bytes() == after


@pytest.mark.parametrize("model", [
    {"sections": "x"}, {"sections": [[]]}, {"sections": [{"paragraphs": [[]]}]},
    {"sections": [{"paragraphs": [{"items": [7]}]}]},
    {"sections": [{"paragraphs": [{"items": [{"t": 5, "cs": 0}]}]}]},
    {"sections": [{"paragraphs": [{"ps": 1e30, "st": 0, "items": [{"t": "a", "cs": 0}]}]}]},
])
def test_wrong_typed_models_are_refused_not_crashed(model):
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)


def test_float_style_shape_is_refused():
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    model = c.wire()
    model["styles"] = [dict(s, paraShape=-0.0) for s in model.get("styles", [])]
    assert model["styles"]
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)


def test_failed_open_is_not_left_registered(server):
    path = fresh_dir() / "bad.hwpx"
    path.write_bytes(b"PK\x03\x04" + b"\x00" * 40)
    for _ in range(2):
        status, _ = raw_request(server, "POST", "/api/open", json.dumps({"path": str(path)}).encode())
        assert status == 400
    assert not server.session.docs


def test_section_without_definition_first_is_refused():
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    model = c.wire()
    first = model["sections"][0]["paragraphs"][0]
    first["items"] = [it for it in first["items"] if it.get("kind") != "secd"] or [{"t": "x", "cs": 0}]
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)


def test_null_byte_paths_are_refused(server):
    status, _ = raw_request(server, "POST", "/api/open", json.dumps({"path": "a\x00.hwpx"}).encode())
    assert status == 400


@pytest.mark.parametrize("ext", ["hwp", "hwpx"])
def test_a_new_note_with_a_bad_number_format_is_refused_not_a_500(ext):
    from fuzz_lib import Refused

    doc = HwpxDocument()
    doc.add_paragraph("text")
    c = Client(doc.to_hwp_bytes() if ext == "hwp" else doc.to_bytes(), ext, fresh_dir(), "n")
    auto = {"tmp": "a1", "cs": 0, "kind": "autoNum", "numType": "FOOTNOTE", "number": 1, "format": -1, "prefix": "",
            "suffix": ")", "sup": False}
    body = {"tmp": "p1", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0,
            "items": [auto, {"t": " x", "cs": 0}]}
    note = {"tmp": "n1", "cs": 0, "kind": "footnote", "number": 1,
            "lists": [{"tmp": "l1", "vAlign": "TOP", "paragraphs": [body]}]}
    c.model["sections"][0]["paragraphs"][0]["items"].append(note)
    with pytest.raises(Refused, match="format"):  # used to raise ValueError (a 500) in the HWP 5.0 writer
        c.save()
    c.model["sections"][0]["paragraphs"][0]["items"].pop()
    c.save()  # and the document is as it was
