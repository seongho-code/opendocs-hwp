"""Page setup, section breaks, new numbers and page hiding made in the editor (server side, both formats):
app/sections.py. The browser side is in test_editor_pagesetup_e2e.py."""

from __future__ import annotations

import copy
import struct
import threading

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import make_file, open_doc, para


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
A4 = {"width": 59528, "height": 84188}


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def save(server, doc, model, expect=200, path=None):
    body = {"model": model}
    if path:
        body["path"] = str(path)
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", body)
    assert status == expect, saved
    return saved


def current(server, doc) -> dict:
    """The model as the server holds it now (keys of the session's adapter)."""
    status, value, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200
    return value["model"]


def texts(sec: dict) -> list[str]:
    return ["".join(i.get("t", "") for i in p["items"]) for p in sec["paragraphs"]]


def lead(p: dict) -> list[dict]:
    return [it for it in p["items"] if "t" not in it]


def with_page(model: dict, k: int = 0, **changes) -> dict:
    out = copy.deepcopy(model)
    out["sections"][k]["page"].update(changes)
    return out


def split_at(model: dict, si: int, pi: int, tmp: str = "ns") -> dict:
    """The model after 구역 나누기 before paragraph ``pi`` of section ``si`` (what editor.breakSection makes)."""
    out = copy.deepcopy(model)
    sec = out["sections"][si]
    first = sec["paragraphs"][0]
    secd = next(it for it in first["items"] if it.get("kind") == "secd")
    cold = next((it for it in first["items"] if it.get("kind") == "cold"), None)
    tail = sec["paragraphs"][pi:]
    sec["paragraphs"] = sec["paragraphs"][:pi]
    lead_items = [{"tmp": tmp + "d", "cs": 0, "kind": "secd", "from": secd["c"]}]
    if cold:
        lead_items.append({"tmp": tmp + "c", "cs": 0, "kind": "cold", "from": cold["c"]})
    head = tail[0]
    head["items"] = lead_items + head["items"]
    new = {"tmp": tmp, "page": dict(sec["page"]), "tabStop": sec["tabStop"], "outline": sec["outline"],
           "pageStart": 0, "paragraphs": tail}
    out["sections"].insert(si + 1, new)
    return out


def known_sections(model: dict, created: dict) -> dict:
    """The model as the client sends it after a save (section and control tmps replaced by keys)."""
    out = copy.deepcopy(model)
    for sec in out["sections"]:
        if sec.get("tmp") in created:
            sec["key"] = created[sec.pop("tmp")]
        for p in sec["paragraphs"]:
            if p.get("tmp") in created:
                p["key"] = created[p.pop("tmp")]
            for it in p["items"]:
                if "t" not in it and it.get("tmp") in created:
                    it["c"] = created[it.pop("tmp")]
                if "t" not in it and it.get("from") in created:
                    it["from"] = created[it["from"]]
    return out


def many_paragraphs(tmp_path, hwp: bool):
    doc = HwpxDocument()
    for k in range(6):
        doc.add_paragraph(f"문단 {k}")
    path = tmp_path / ("m.hwp" if hwp else "m.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


# -- page setup -----------------------------------------------------------------------------


@FORMATS
def test_page_setup_is_saved_and_unchanged_save_is_identical(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]
    page = model["sections"][0]["page"]
    assert page["landscape"] is False and page["binding"] == "LEFT_ONLY" and (page["width"], page["height"]) == (59528, 84188)
    assert model["sections"][0]["key"]
    save(server, doc, model)
    assert path.read_bytes() == original

    edited = with_page(model, width=51591, height=72850, landscape=True, left=5000, right=6000, top=7000, bottom=3000,
                       header=2000, footer=2500, gutter=1500, binding="LEFT_RIGHT")
    save(server, doc, edited)
    got = check(path, hwp)["sections"][0]["page"]
    assert got == edited["sections"][0]["page"]
    # saving it again, unchanged, writes nothing new
    again = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == again

    # back to portrait A4
    save(server, doc, with_page(current(server, doc), **A4, landscape=False, binding="LEFT_ONLY"))
    assert check(path, hwp)["sections"][0]["page"]["landscape"] is False


def test_page_setup_file_facts(server, tmp_path):
    """HWPX landscape="NARROWLY" + gutterType; PAGE_DEF keeps the paper size and sets attribute bit 0 and bits 1-2."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_page(doc["model"], landscape=True, binding="TOP_BOTTOM", gutter=500))
    xml = HwpxFile.open(path.read_bytes()).sections[0].root
    pr = next(e for e in xml.iter() if e.tag.endswith("}pagePr"))
    assert pr.get("landscape") == "NARROWLY" and pr.get("gutterType") == "TOP_BOTTOM"
    assert (pr.get("width"), pr.get("height")) == ("59528", "84188")
    assert next(e for e in pr if e.tag.endswith("}margin")).get("gutter") == "500"

    path = make_file(tmp_path, True, "h")
    doc = open_doc(server, path)
    save(server, doc, with_page(doc["model"], landscape=True, binding="LEFT_RIGHT", gutter=500))
    f = HwpFile.open(path.read_bytes())
    from opendocs_hwp.hwp5 import records as R

    rec = next(r for r in f.records("BodyText/Section0") if r.tag == R.TAG_PAGE_DEF)
    w, h, *_rest, gutter, attr = struct.unpack_from("<10I", rec.data)
    assert (w, h, gutter, attr) == (59528, 84188, 500, 0b011)


@FORMATS
@pytest.mark.parametrize("changes", [
    {"width": 0}, {"width": -5}, {"height": 10 ** 9}, {"left": -1}, {"top": "10"}, {"landscape": "yes"},
    {"binding": "RIGHT_ONLY"}, {"left": 30000, "right": 30000}, {"top": 50000, "bottom": 40000},
    {"header": 80000}, {"width": 3.5}, {"gutter": None},
])
def test_bad_page_setup_is_refused(server, tmp_path, hwp, changes):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, with_page(doc["model"], **changes), expect=400)
    assert path.read_bytes() == original
    # the session still saves
    save(server, doc, doc["model"])


# -- sections -------------------------------------------------------------------------------


@FORMATS
def test_section_break_makes_a_second_section(server, tmp_path, hwp):
    path = many_paragraphs(tmp_path, hwp)
    doc = open_doc(server, path)
    model = doc["model"]
    assert len(model["sections"]) == 1
    edited = split_at(model, 0, 3)
    edited["sections"][1]["page"].update(landscape=True, left=2000)
    saved = save(server, doc, edited)
    assert saved["created"]["ns"].startswith("sec")
    out = check(path, hwp)
    assert len(out["sections"]) == 2
    assert texts(out["sections"][0]) == ["문단 0", "문단 1", "문단 2"]
    assert texts(out["sections"][1])[-3:] == ["문단 3", "문단 4", "문단 5"] or texts(out["sections"][1])[-2:] == ["문단 4", "문단 5"]
    assert [k["kind"] for k in lead(out["sections"][1]["paragraphs"][0])][:1] == ["secd"]
    assert out["sections"][0]["page"]["landscape"] is False
    assert out["sections"][1]["page"]["landscape"] is True and out["sections"][1]["page"]["left"] == 2000
    assert out["sections"][1]["pageStart"] == 0
    if hwp:
        assert HwpFile.open(path.read_bytes()).cfb.streams().count("BodyText/Section1") == 1
    else:
        names = HwpxFile.open(path.read_bytes()).package.section_names()
        assert len(names) == 2

    # the next save knows the new section by its key; unchanged saves are byte-identical
    now = path.read_bytes()
    reread = known_sections(edited, saved["created"])
    save(server, doc, reread)
    assert path.read_bytes() == now

    # a paragraph of the second section changes; the first stays as it was
    reread["sections"][1]["paragraphs"][-1]["items"] = [{"t": "바뀐 끝", "cs": 0}]
    save(server, doc, reread)
    out = check(path, hwp)
    assert texts(out["sections"][1])[-1] == "바뀐 끝" and texts(out["sections"][0]) == ["문단 0", "문단 1", "문단 2"]


@FORMATS
def test_third_section_in_the_middle_keeps_order(server, tmp_path, hwp):
    path = many_paragraphs(tmp_path, hwp)
    doc = open_doc(server, path)
    first = save(server, doc, split_at(doc["model"], 0, 4, "a"))
    model = known_sections(split_at(doc["model"], 0, 4, "a"), first["created"])
    # split the first section again: the new one goes between the two
    again = split_at(model, 0, 2, "b")
    save(server, doc, again)
    out = check(path, hwp)
    assert [len(s["paragraphs"]) for s in out["sections"]] == [2, 2, len(model["sections"][1]["paragraphs"])]
    assert texts(out["sections"][0]) == ["문단 0", "문단 1"]
    assert texts(out["sections"][1])[0] == "문단 2" or texts(out["sections"][1])[0] == ""
    assert "문단 5" in texts(out["sections"][2])
    keys = [s["key"] for s in out["sections"]]
    assert len(set(keys)) == 3


@FORMATS
def test_bad_section_edits_are_refused(server, tmp_path, hwp):
    path = many_paragraphs(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]
    # a new section without a section definition
    bad = split_at(model, 0, 3)
    bad["sections"][1]["paragraphs"][0]["items"] = [it for it in bad["sections"][1]["paragraphs"][0]["items"] if it.get("kind") != "secd"]
    save(server, doc, bad, expect=400)
    # copying something that is not a section definition
    bad = split_at(model, 0, 3)
    bad["sections"][1]["paragraphs"][0]["items"][0]["from"] = "nope"
    save(server, doc, bad, expect=400)
    # removing the only section / an unknown key / a section without key or tmp
    for mutate in (lambda m: m["sections"].clear(), lambda m: m["sections"][0].update(key="sec99"),
                   lambda m: m["sections"].append({"page": m["sections"][0]["page"], "paragraphs": [para("x", "q")]})):
        bad = copy.deepcopy(model)
        mutate(bad)
        save(server, doc, bad, expect=400)
    # a page that does not fit in a new section
    bad = split_at(model, 0, 3)
    bad["sections"][1]["page"]["left"] = 10 ** 6
    save(server, doc, bad, expect=400)
    assert path.read_bytes() == original
    # keyless models still work when the section count is the same (older clients)
    plain = copy.deepcopy(model)
    for s in plain["sections"]:
        s.pop("key")
    save(server, doc, plain)
    assert path.read_bytes() == original


# -- newNum and pageHiding ------------------------------------------------------------------


def lead_end(p: dict) -> int:
    n = 0
    while n < len(p["items"]) and "t" not in p["items"][n] and p["items"][n]["kind"] in ("secd", "cold"):
        n += 1
    return n


@FORMATS
def test_new_number_and_page_hiding(server, tmp_path, hwp):
    path = many_paragraphs(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    p = model["sections"][0]["paragraphs"][3]
    p["items"][0:0] = [{"tmp": "n1", "cs": 0, "kind": "newNum", "numType": "PAGE", "number": 7},
                       {"tmp": "h1", "cs": 0, "kind": "pageHiding",
                        "hide": {"header": True, "footer": False, "masterPage": False, "border": True, "fill": False,
                                 "pageNum": True}}]
    q = model["sections"][0]["paragraphs"][4]
    q["items"].insert(0, {"tmp": "n2", "cs": 0, "kind": "newNum", "numType": "TABLE", "number": 3})
    r = model["sections"][0]["paragraphs"][5]
    r["items"].insert(0, {"tmp": "h2", "cs": 0, "kind": "pageHide", "hide": {"footer": True}})
    saved = save(server, doc, model)
    assert set(saved["created"]) >= {"n1", "h1", "n2", "h2"}
    out = check(path, hwp)
    items = [it for p in out["sections"][0]["paragraphs"] for it in p["items"] if "t" not in it]
    news = [it for it in items if it["kind"] == "newNum"]
    hides = [it for it in items if it["kind"] == "pageHiding"]
    assert [(n["numType"], n["number"]) for n in news] == [("PAGE", 7), ("TABLE", 3)]
    assert hides[0]["hide"] == {"header": True, "footer": False, "masterPage": False, "border": True, "fill": False,
                                "pageNum": True}
    assert hides[1]["hide"]["footer"] and not hides[1]["hide"]["header"]
    # known controls save again without change
    now = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == now


@FORMATS
@pytest.mark.parametrize("item", [
    {"kind": "newNum", "numType": "CHAPTER", "number": 1}, {"kind": "newNum", "numType": "PAGE", "number": -1},
    {"kind": "newNum", "numType": "PAGE", "number": 70000}, {"kind": "newNum", "numType": "PAGE"},
    {"kind": "pageHiding", "hide": {}}, {"kind": "pageHiding", "hide": {"header": False}},
    {"kind": "pageHiding", "hide": {"header": 1}}, {"kind": "pageHiding", "hide": {"title": True}},
    {"kind": "pageHiding"}, {"kind": "secd"}, {"kind": "cold", "from": ""},
])
def test_bad_new_number_and_hiding_are_refused(server, tmp_path, hwp, item):
    path = many_paragraphs(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][2]["items"].insert(0, {"tmp": "x", "cs": 0, **item})
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original


@FORMATS
def test_new_number_is_not_allowed_inside_a_table_or_note(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table = next(it for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table")
    cell = table["lists"][0]["paragraphs"][0]
    cell["items"].insert(0, {"tmp": "x", "cs": 0, "kind": "newNum", "numType": "PAGE", "number": 2})
    save(server, doc, model, expect=400)


# -- HWPX saved as HWP 5.0 ------------------------------------------------------------------


def test_hwpx_with_sections_saved_as_hwp(server, tmp_path):
    path = many_paragraphs(tmp_path, False)
    doc = open_doc(server, path)
    model = split_at(doc["model"], 0, 3)
    model["sections"][1]["page"].update(landscape=True)
    target = tmp_path / "converted.hwp"
    saved = save(server, doc, model, path=target)
    assert saved["saveFormat"] == "hwp"
    out = check(target, True)
    assert len(out["sections"]) == 2
    assert out["sections"][1]["page"]["landscape"] is True and out["sections"][0]["page"]["landscape"] is False
    assert texts(out["sections"][0]) == ["문단 0", "문단 1", "문단 2"]


@pytest.mark.xfail(reason="the HWPX -> HWP 5.0 converter (hwp5/writer.py) does not write newNum/pageHiding yet",
                   strict=False)
def test_hwpx_with_new_number_and_hiding_saved_as_hwp(server, tmp_path):
    path = many_paragraphs(tmp_path, False)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][2]["items"].insert(0, {"tmp": "n", "cs": 0, "kind": "newNum", "numType": "PAGE", "number": 5})
    model["sections"][0]["paragraphs"][3]["items"].insert(0, {"tmp": "h", "cs": 0, "kind": "pageHiding", "hide": {"pageNum": True}})
    target = tmp_path / "converted.hwp"
    save(server, doc, model, path=target)
    out = check(target, True)
    kinds = {it["kind"] for s in out["sections"] for p in s["paragraphs"] for it in p["items"] if "t" not in it}
    assert {"newNum", "pageHiding"} <= kinds
