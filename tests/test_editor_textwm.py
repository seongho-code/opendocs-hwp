"""글자 워터마크 (server side, both formats): the watermark made by app/textwm.py is saved, read back, converted between HWPX and
HWP 5.0, replaced and deleted; bad settings and bad ``wm`` items are a 400. The browser side is test_editor_textwm_e2e.py."""

from __future__ import annotations

import copy
import os
import threading
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import textwm as TW
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import open_doc, para


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
KINDS = pytest.mark.parametrize("kind", list(TW.KINDS))
LAYOUTS = pytest.mark.parametrize("layout", list(TW.LAYOUTS))


def make(tmp_path: Path, hwp: bool, *, landscape: bool = False, name: str = "wm") -> Path:
    from opendocs_hwp.hwpx.section import PageSetup

    doc = HwpxDocument(PageSetup(landscape=landscape))
    doc.add_header("머리말")
    for k in range(3):
        doc.add_paragraph(f"본문 {k} 입니다", page_break=k > 0)
    path = tmp_path / f"{name}.{'hwp' if hwp else 'hwpx'}"
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def check(path_or_bytes) -> dict:
    data = path_or_bytes.read_bytes() if isinstance(path_or_bytes, Path) else path_or_bytes
    hwp = data[:4] != b"PK\x03\x04"
    assert [str(i) for i in (validate_hwp(data) if hwp else validate_hwpx(data))] == []
    return load(data).export()


def save(server, doc, model, path=None, expect=200):
    body = {"model": model}
    if path:
        body["path"] = str(path)
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", body)
    assert status == expect, saved
    return saved


def shape_texts(item: dict) -> str:
    if item["shape"]["type"] == "textart":
        return item["shape"]["textart"]["text"]
    return "".join(i.get("t", "") for p in item["lists"][0]["paragraphs"] for i in p["items"])


SPEC = {"text": "대외비 CONFIDENTIAL"}


# -- the settings -------------------------------------------------------------------------------------------------------


def test_defaults_are_a_pale_diagonal_text_in_the_middle():
    s = TW.check_spec(SPEC)
    assert (s["kind"], s["layout"], s["angle"], s["size"], s["font"], s["transparency"]) == ("textbox", "center", 315, 0, "함초롬돋움", 50)
    assert TW.shown_color("#000000", 50) == "#808080" and TW.shown_color("#FF0000", 100 - 5) == "#FFF2F2"


@pytest.mark.parametrize("bad", [
    None, [], "x", {}, {"text": ""}, {"text": " x"}, {"text": "x" * 61}, {"text": "a\nb"}, {"text": 5}, {"text": "x", "size": 7},
    {"text": "x", "size": 401}, {"text": "x", "size": 1.5}, {"text": "x", "size": True}, {"text": "x", "color": "red"},
    {"text": "x", "color": "#12345"}, {"text": "x", "color": None}, {"text": "x", "transparency": 96}, {"text": "x", "transparency": -1},
    {"text": "x", "transparency": 0.5}, {"text": "x", "angle": 360}, {"text": "x", "angle": -1}, {"text": "x", "angle": "9"},
    {"text": "x", "layout": "grid"}, {"text": "x", "kind": "picture"}, {"text": "x", "bold": 1}, {"text": "x", "font": ""},
    {"text": "x", "font": "a" * 61}, {"text": "x", "font": 3}, {"text": "x", "other": 1}])
def test_bad_settings_are_refused(bad):
    with pytest.raises(EditError):
        TW.check_spec(bad)


# -- saved and read back ----------------------------------------------------------------------------------------------------


@FORMATS
@KINDS
@LAYOUTS
def test_the_watermark_is_saved_and_read_back(server, tmp_path, hwp, kind, layout):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    model = TW.apply(doc["model"], {**SPEC, "kind": kind, "layout": layout})
    save(server, doc, model)
    back = check(path)
    marks = TW.find(back)
    assert len(marks) == (1 if layout == "center" else len(TW.find(model)) > 1 and len(marks)) and marks
    if layout == "tile":
        assert 2 <= len(marks) <= TW.MAX_TILES
    for it in marks:
        assert shape_texts(it) == SPEC["text"] and it["inline"] is False
        # a text art in the middle is turned by its corner points, not by the object rotation (see textwm._add_shapes)
        assert it.get("angle", 0) == (0 if (kind, layout) == ("textart", "center") else 315)
        assert it["pos"]["textWrap"] == "BEHIND_TEXT" and it["pos"]["vertRelTo"] == "PAPER" and it["pos"]["horzRelTo"] == "PAPER"
        assert it["shape"]["type"] == ("textart" if kind == "textart" else "rect")
        if kind != "textart":
            cs = back["charShapes"][it["lists"][0]["paragraphs"][0]["items"][0]["cs"]]
            assert cs["color"] == "#C0C0C0" and cs["bold"] and cs["faces"][0] == "함초롬돋움" and cs["size"] >= 800
            assert it["shape"].get("line") in (None, {}) or it["shape"]["line"]["style"] == "NONE" or it["shape"]["line"]["width"] == 0
    sec = back["sections"][0]
    if kind == "header":
        assert not sec.get("masterPages")
    else:
        assert [m["type"] for m in sec["masterPages"]] == ["BOTH"] and not sec["masterPages"][0]["pageFront"]
    # the text of the document is untouched
    assert [i["t"] for p in back["sections"][0]["paragraphs"] for i in p["items"] if "t" in i] == ["본문 0 입니다", "본문 1 입니다", "본문 2 입니다"]
    # the editor still holds a usable document: it saves again without a change
    status, again, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    save(server, doc, again["model"])
    assert len(TW.find(check(path))) == len(marks)


@FORMATS
@KINDS
def test_conversion_carries_the_watermark(server, tmp_path, hwp, kind):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    model = TW.apply(doc["model"], {**SPEC, "kind": kind, "layout": "tile", "angle": 30, "size": 16})
    other = tmp_path / ("converted.hwpx" if hwp else "converted.hwp")
    save(server, doc, model, other)
    back = check(other)
    marks = TW.find(back)
    assert len(marks) == len(TW.find(model)) > 1
    assert {(m["angle"], shape_texts(m)) for m in marks} == {(30, SPEC["text"])}
    # and back again
    status, doc2, _ = request(server, "POST", "/api/open", {"path": str(other)})
    third = tmp_path / ("third.hwp" if hwp else "third.hwpx")
    save(server, doc2, doc2["model"], third)
    assert len(TW.find(check(third))) == len(marks)


@FORMATS
def test_replacing_and_deleting_the_watermark(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, TW.apply(doc["model"], {"text": "초안", "layout": "tile"}))
    status, doc, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    many = len(TW.find(doc["model"]))
    assert many > 1
    save(server, doc, TW.apply(doc["model"], {"text": "사본", "angle": 0, "size": 60}))
    status, doc, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    marks = TW.find(check(path))
    assert [(shape_texts(m), m.get("angle", 0)) for m in marks] == [("사본", 0)]
    assert len(check(path)["sections"][0]["masterPages"]) == 1
    # 워터마크 지우기: the objects and the 바탕쪽 that only held them are gone
    model = copy.deepcopy(doc["model"])
    assert TW.remove(model) == 1
    save(server, doc, model)
    back = check(path)
    assert TW.find(back) == [] and not back["sections"][0].get("masterPages")


@FORMATS
def test_an_existing_master_page_keeps_its_content(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["masterPages"] = [{"tmp": "mp", "type": "BOTH", "pageNumber": 0, "pageDuplicate": False, "pageFront": False,
                                            "paragraphs": [para("바탕쪽 글", "mpp")]}]
    save(server, doc, model)
    status, doc, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    save(server, doc, TW.apply(doc["model"], SPEC))
    back = check(path)
    (mp,) = back["sections"][0]["masterPages"]
    assert mp["paragraphs"][0]["items"][0]["t"] == "바탕쪽 글" and len(TW.find(back)) == 1
    status, doc, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    model = copy.deepcopy(doc["model"])
    TW.remove(model)
    save(server, doc, model)
    back = check(path)
    assert TW.find(back) == [] and back["sections"][0]["masterPages"][0]["paragraphs"][0]["items"][0]["t"] == "바탕쪽 글"


@FORMATS
def test_a_landscape_page_and_the_size_fit(server, tmp_path, hwp):
    path = make(tmp_path, hwp, landscape=True)
    doc = open_doc(server, path)
    page = doc["model"]["sections"][0]["page"]
    paper = TW.paper_size(page)
    assert paper[0] > paper[1]
    m = TW.apply(doc["model"], {"text": "기밀", "angle": 0})
    (it,) = TW.find(m)
    assert it["width"] <= paper[0] * 0.8 and it["height"] <= paper[1] * 0.8 and it["width"] > paper[0] * 0.4
    save(server, doc, m)
    (back,) = TW.find(check(path))
    assert back["width"] == it["width"]
    # a long text is smaller than a short one, an explicit size wins
    long = TW.apply(doc["model"], {"text": "아주 긴 워터마크 글자입니다" * 2, "angle": 0})
    assert TW.find(long)[0]["height"] < it["height"]
    sized = TW.apply(doc["model"], {"text": "기밀", "angle": 0, "size": 20})
    assert TW.find(sized)[0]["height"] == round(20 * 100 * 1.4)


def test_a_watermark_in_the_header_needs_a_header(server, tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("머리말 없음")
    path = tmp_path / "nohead.hwpx"
    doc.save(path)
    d = open_doc(server, path)
    with pytest.raises(EditError, match="머리말"):
        TW.apply(d["model"], {**SPEC, "kind": "header"})


# -- what the server refuses --------------------------------------------------------------------------------------------------


def host_with(doc: dict, item: dict) -> dict:
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = [item]
    model["sections"][0]["paragraphs"].insert(1, host)
    return model


@FORMATS
@pytest.mark.parametrize("change", [
    {"wm": "yes"}, {"wm": 1}, {"wm": False}, {"wm": [True]}, {"inline": True}, {"dropcap": "DoubleLine"},
    {"shape": {"type": "line", "orig": [900, 900], "m": [1, 0, 0, 0, 1, 0], "points": [[0, 0], [900, 900]],
               "line": {"color": "#000000", "width": 33, "style": "SOLID"}}},
    {"shape": {"type": "rect", "orig": [900, 900], "m": [1, 0, 0, 0, 1, 0], "box": [0, 0, 900, 900], "radius": 0,
               "line": None, "fill": None}, "lists": []},
])
def test_a_bad_watermark_object_is_a_400(server, tmp_path, hwp, change):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    good = TW.find(TW.apply(doc["model"], {"text": "x", "angle": 0}))[0]
    item = {**copy.deepcopy(good), **change}
    save(server, doc, host_with(doc, item), expect=400)
    # the refused save changed nothing: a good save still works and the file is as it was
    save(server, doc, TW.apply(doc["model"], SPEC))
    assert len(TW.find(check(path))) == 1


@FORMATS
def test_a_turned_new_text_art_is_turned_once(server, tmp_path, hwp):
    """A new text art whose matrix already holds the turn (the editor's own item after 개체 회전) is written turned once."""
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    item = TW.find(TW.apply(doc["model"], {"text": "한 번만", "kind": "textart", "angle": 90, "size": 40, "layout": "tile"}))[0]
    item["shape"]["m"] = [0, -1, 5000, 1, 0, 0]  # a matrix with the turn in it
    save(server, doc, host_with(doc, item))
    back = TW.find(check(path))[0]
    assert back["angle"] == 90 and back["cur"] == item["cur"]
    m = back["shape"]["m"]
    # a quarter turn: the linear part has no scale left over from a second turn
    assert abs(abs(m[1]) - 1) < 0.02 and abs(abs(m[3]) - 1) < 0.02 and abs(m[0]) < 0.02


# -- 한글-saved samples ---------------------------------------------------------------------------------------------------------


def sample(tmp_path: Path, sub: str, name: str) -> Path:
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    src = Path(root) / sub / name if root else None
    if src is None or not src.is_file():
        pytest.skip(f"{sub}/{name} is not available")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    return path


@pytest.mark.parametrize("sub,name", [("hwplib", "basic_머리글꼬리글.hwp"), ("hwplib", "basic_표.hwp"), ("hwplib", "basic_바탕쪽.hwp"),
                                      ("hwpxlib", "reader_writer_HeaderFooter.hwpx"), ("hwpxlib", "reader_writer_SimpleTable.hwpx")])
@KINDS
def test_a_watermark_on_a_hangul_saved_sample(server, tmp_path, sub, name, kind):
    path = sample(tmp_path, sub, name)
    doc = open_doc(server, path)
    has_header = any(it.get("kind") == "header" for p in doc["model"]["sections"][0]["paragraphs"] for it in p["items"])
    if kind == "header" and not has_header:
        pytest.skip("this sample has no header")
    before = [m for m in doc["model"]["sections"][0].get("masterPages") or []]
    save(server, doc, TW.apply(doc["model"], {**SPEC, "kind": kind}))
    back = check(path)
    assert len(TW.find(back)) == 1
    assert len(back["sections"][0].get("masterPages") or []) >= len(before)
    status, doc, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    model = copy.deepcopy(doc["model"])
    TW.remove(model)
    save(server, doc, model)
    assert TW.find(check(path)) == []
