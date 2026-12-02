"""Headers, footers, page numbers and notes made in the editor (server side, both formats):
the new-control protocol of app/common.py with the kinds of app/furniture.py. The browser side is in
test_editor_furniture_e2e.py."""

from __future__ import annotations

import copy
import threading

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import body_text, request
from test_editor_tables import known, make_file, open_doc, para, save, text_of


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def first(model: dict) -> dict:
    return model["sections"][0]["paragraphs"][0]


def of_kind(model: dict, kind: str) -> list[dict]:
    """Controls of ``kind`` anywhere in the body (also inside the lists of other controls)."""
    out = []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("kind") == kind:
                    out.append(it)
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    visit(model["sections"][0]["paragraphs"])
    return out


def after_leading(p: dict) -> int:
    n = 0
    while n < len(p["items"]) and "t" not in p["items"][n] and p["items"][n]["kind"] in ("secd", "cold"):
        n += 1
    return n


def hf(kind: str, apply: str, text: str, tmp: str, height: int = 4252) -> dict:
    body = para(text, tmp + "p")
    return {"tmp": tmp, "cs": 0, "kind": kind, "apply": apply,
            "lists": [{"tmp": tmp + "l", "vAlign": "TOP" if kind == "header" else "BOTTOM", "width": 42520,
                       "height": height, "paragraphs": [body]}]}


def page_num(tmp: str = "pn", pos: str = "BOTTOM_CENTER", fmt: str = "DIGIT", side: str = "-") -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "pageNum", "pos": pos, "format": fmt, "sideChar": side}


def note(kind: str, text: str, tmp: str, number: int = 1) -> dict:
    num_type = "FOOTNOTE" if kind == "footnote" else "ENDNOTE"
    auto = {"tmp": tmp + "a", "cs": 0, "kind": "autoNum", "numType": num_type, "number": number, "format": "DIGIT",
            "prefix": "", "suffix": ")", "sup": False}
    body = para("", tmp + "p")
    body["items"] = [auto, {"t": " " + text, "cs": 0}]
    return {"tmp": tmp, "cs": 0, "kind": kind, "number": number,
            "lists": [{"tmp": tmp + "l", "vAlign": "TOP", "paragraphs": [body]}]}


def put(model: dict, *items: dict) -> None:
    p = first(model)
    at = after_leading(p)
    p["items"][at:at] = list(items)


def tmps(items: list[dict]) -> set[str]:
    out = set()

    def visit(it):
        if it.get("tmp"):
            out.add(it["tmp"])
        for lst in it.get("lists", ()):
            if lst.get("tmp"):
                out.add(lst["tmp"])
            for p in lst["paragraphs"]:
                if p.get("tmp"):
                    out.add(p["tmp"])
                for sub in p["items"]:
                    if "t" not in sub:
                        visit(sub)

    for it in items:
        visit(it)
    return out


@FORMATS
def test_header_footer_and_page_number_are_created_saved_and_edited(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    items = [hf("header", "BOTH", "머리말 글", "h1"), hf("footer", "ODD", "홀수 꼬리말", "f1"),
             hf("footer", "EVEN", "짝수 꼬리말", "f2"), page_num("pn", "TOP_RIGHT", "ROMAN_CAPITAL")]
    put(model, *items)
    saved = save(server, doc, model)
    assert set(saved["created"]) == tmps(items)

    back = check(path, hwp)
    headers, footers = of_kind(back, "header"), of_kind(back, "footer")
    assert [(h["apply"], text_of(h["lists"][0])) for h in headers] == [("BOTH", "머리말 글")]
    assert sorted((f["apply"], text_of(f["lists"][0])) for f in footers) == [("EVEN", "짝수 꼬리말"), ("ODD", "홀수 꼬리말")]
    assert headers[0]["lists"][0]["vAlign"] == "TOP"
    assert {f["lists"][0]["vAlign"] for f in footers} == {"BOTTOM"}
    assert (headers[0]["lists"][0]["width"], headers[0]["lists"][0]["height"]) == (42520, 4252)
    (pn,) = of_kind(back, "pageNum")
    assert (pn["pos"], pn["format"], pn["sideChar"]) == ("TOP_RIGHT", "ROMAN_CAPITAL", "-")
    # they sit in the first paragraph, after the section and column definitions
    kinds = [i["kind"] for i in first(back)["items"] if "t" not in i]
    assert kinds[:2] == ["secd", "cold"] and set(kinds[2:]) == {"header", "footer", "pageNum"}
    # the text of the document is untouched
    assert body_text(back)[1:] == body_text(doc["model"])[1:]

    # second save with keys: the header text is edited, a footer removed, the page number replaced
    again = known(model, saved["created"])
    its = first(again)["items"]
    h = next(i for i in its if i.get("kind") == "header")
    h["lists"][0]["paragraphs"][0]["items"] = [{"t": "고친 머리말", "cs": 0}]
    first(again)["items"] = [i for i in its if i.get("apply") != "EVEN" and i.get("kind") != "pageNum"]
    put(again, page_num("pn2", "BOTTOM_LEFT", "DIGIT", ""))
    saved2 = save(server, doc, again)
    assert set(saved2["created"]) == {"pn2"}
    back2 = check(path, hwp)
    assert [text_of(h["lists"][0]) for h in of_kind(back2, "header")] == ["고친 머리말"]
    assert [f["apply"] for f in of_kind(back2, "footer")] == ["ODD"]
    (pn2,) = of_kind(back2, "pageNum")
    assert (pn2["pos"], pn2["format"], pn2["sideChar"]) == ("BOTTOM_LEFT", "DIGIT", "")

    # nothing changed since: the same bytes
    data = path.read_bytes()
    save(server, doc, known(again, saved2["created"]))
    assert path.read_bytes() == data


@FORMATS
def test_footnotes_and_endnotes_are_created_numbered_and_removed(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    paras = model["sections"][0]["paragraphs"]
    paras[1]["items"] += [note("footnote", "첫 각주", "n1", 1)]
    paras[-1]["items"] += [{"t": " 뒤", "cs": 0}, note("footnote", "둘째 각주", "n2", 2), note("endnote", "미주 하나", "e1", 1)]
    saved = save(server, doc, model)
    assert set(saved["created"]) == tmps([i for p in paras for i in p["items"] if "tmp" in i])

    back = check(path, hwp)
    foot, end = of_kind(back, "footnote"), of_kind(back, "endnote")
    assert [n["number"] for n in foot] == [1, 2] and [n["number"] for n in end] == [1]
    for n, text in zip(foot + end, ["첫 각주", "둘째 각주", "미주 하나"]):
        body = n["lists"][0]["paragraphs"][0]["items"]
        assert body[0]["kind"] == "autoNum" and body[0]["numType"] in ("FOOTNOTE", "ENDNOTE")
        assert body[0]["suffix"] == ")" and body[0]["format"] == "DIGIT"
        assert "".join(i.get("t", "") for i in body).strip() == text

    # edit a note's text and delete the second footnote (its mark leaves the text)
    again = known(model, saved["created"])
    n1 = next(i for i in again["sections"][0]["paragraphs"][1]["items"] if i.get("kind") == "footnote")
    n1["lists"][0]["paragraphs"][0]["items"][1] = {"t": " 고친 각주", "cs": 0}
    last = again["sections"][0]["paragraphs"][-1]
    gone = saved["created"]["n2"]
    last["items"] = [i for i in last["items"] if i.get("c") != gone]
    save(server, doc, again)
    back2 = check(path, hwp)
    foot2 = of_kind(back2, "footnote")
    assert len(foot2) == 1 and "고친 각주" in "".join(i.get("t", "") for i in foot2[0]["lists"][0]["paragraphs"][0]["items"])
    assert len(of_kind(back2, "endnote")) == 1


@FORMATS
def test_an_untouched_document_saves_to_the_same_bytes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == before


def test_new_controls_in_a_hwpx_survive_saving_as_hwp(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][1]["items"].append(note("footnote", "각주", "n1"))
    put(model, hf("header", "BOTH", "머리", "h1"), hf("footer", "BOTH", "꼬리", "f1"), page_num())
    out = tmp_path / "converted.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, saved
    back = check(out, True)
    assert text_of(of_kind(back, "header")[0]["lists"][0]) == "머리"
    assert text_of(of_kind(back, "footer")[0]["lists"][0]) == "꼬리"
    assert of_kind(back, "pageNum")[0]["pos"] == "BOTTOM_CENTER"
    n = of_kind(back, "footnote")[0]
    assert n["lists"][0]["paragraphs"][0]["items"][0]["kind"] == "autoNum"


@FORMATS
@pytest.mark.parametrize("bad", [
    "duplicate header", "bad apply", "bad position", "no position", "bad format", "bad side", "no list",
    "empty list", "bad area", "note in header", "header in cell", "bad note number", "bad auto number",
    "duplicate page number",
])
def test_invalid_furniture_is_refused_and_the_file_is_untouched(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    item = hf("header", "BOTH", "x", "h")
    extra = []
    if bad == "duplicate header":
        extra = [hf("header", "BOTH", "y", "h2")]
    elif bad == "bad apply":
        item["apply"] = "LEFT"
    elif bad == "bad position":
        item = page_num(pos="MIDDLE")
    elif bad == "no position":
        item = page_num(pos="NONE")
    elif bad == "bad format":
        item = page_num(fmt="ROMAN_HUGE")
    elif bad == "bad side":
        item = page_num(side="--")
    elif bad == "no list":
        item["lists"] = []
    elif bad == "empty list":
        item["lists"][0]["paragraphs"] = []
    elif bad == "bad area":
        item["lists"][0]["width"] = -1
    elif bad == "note in header":
        item["lists"][0]["paragraphs"][0]["items"].append(note("footnote", "n", "n"))
    elif bad == "header in cell":
        table = next(i for p in model["sections"][0]["paragraphs"] for i in p["items"] if i.get("kind") == "table")
        table["lists"][0]["paragraphs"][0]["items"].append(item)
        item = None
    elif bad == "bad note number":
        item = note("footnote", "x", "n", 0)
    elif bad == "bad auto number":
        item = note("footnote", "x", "n")
        item["lists"][0]["paragraphs"][0]["items"][0]["numType"] = "CHAPTER"
    elif bad == "duplicate page number":
        extra = [page_num("pn")]
        item = page_num("pn2")
    if item is not None:
        put(model, item, *extra)
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400, body
    assert path.read_bytes() == before
    # the document is still usable
    assert save(server, doc, doc["model"])["created"] == {}
