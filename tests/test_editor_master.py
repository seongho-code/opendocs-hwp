"""Master pages (바탕쪽), 각주/미주 모양 and the section's first page number made in the editor (server side, both
formats): app/masterpage.py, app/notes.py. The browser side is in test_editor_master_e2e.py."""

from __future__ import annotations

import copy
import os
import struct
import threading
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_objects import new_shape
from test_editor_pictures import new_picture, png, upload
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


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def save(server, doc, model, expect=200):
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == expect, saved
    return saved


def current(server, doc) -> dict:
    status, value, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200
    return value["model"]


def text(paragraphs: list[dict]) -> str:
    return "|".join("".join(i.get("t", "") for i in p["items"]) for p in paragraphs)


def master(kind: str, words: str, tmp: str = "m1", **kw) -> dict:
    return {"tmp": tmp, "type": kind, "pageNumber": 0, "pageDuplicate": False, "pageFront": False,
            "paragraphs": [para(words, tmp + "p")], **kw}


def with_masters(model: dict, *masters: dict, sec: int = 0) -> dict:
    out = copy.deepcopy(model)
    out["sections"][sec]["masterPages"] = [copy.deepcopy(m) for m in masters]
    return out


def hwp_master_lists(path) -> int:
    """How many master page LIST_HEADER records the first section definition of an HWP file has (level 2)."""
    recs = HwpFile.open(path.read_bytes()).records("BodyText/Section0")
    return sum(1 for r in recs if r.tag == R.TAG_LIST_HEADER and r.level == 2 and len(r.data) == 34
               and struct.unpack_from("<I", r.data, 4)[0] == 0 and _after_secd(recs, r))


def _after_secd(recs, rec) -> bool:
    seen = False
    for r in recs:
        if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"dces":
            seen = True
        if r is rec:
            return seen
        if r.tag == R.TAG_CTRL_HEADER and r.level == 1 and r.data[:4] != b"dces":
            seen = False
    return False


def masters_of(model: dict, sec: int = 0) -> dict[str, dict]:
    return {m["type"]: m for m in model["sections"][sec]["masterPages"]}


# -- master pages ---------------------------------------------------------------------------


@FORMATS
def test_no_master_pages_and_unchanged_save_is_identical(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    assert doc["model"]["sections"][0]["masterPages"] == []
    save(server, doc, doc["model"])
    assert path.read_bytes() == original


@FORMATS
def test_make_edit_and_delete_a_master_page(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    saved = save(server, doc, with_masters(doc["model"], master("BOTH", "바탕쪽 글")))
    got = check(path, hwp)["sections"][0]["masterPages"]
    assert len(got) == 1 and got[0]["type"] == "BOTH" and text(got[0]["paragraphs"]) == "바탕쪽 글"
    assert (got[0]["width"], got[0]["height"]) == (42520, 65764)  # the text area of the page
    assert saved["created"]["m1"]
    if not hwp:
        pkg = HwpxFile.open(path.read_bytes()).package
        assert "Contents/masterPage0.xml" in pkg.names()
        assert [m.id for m in pkg.manifest() if m.id.startswith("masterpage")] == ["masterpage0"]
        assert pkg.section_names() == ["Contents/section0.xml"]  # still not a section
    else:
        assert hwp_master_lists(path) == 1

    # saving it unchanged again writes nothing
    after = path.read_bytes()
    model = current(server, doc)
    save(server, doc, model)
    assert path.read_bytes() == after

    # edit the text
    edited = copy.deepcopy(model)
    edited["sections"][0]["masterPages"][0]["paragraphs"][0]["items"] = [{"t": "고친 글", "cs": 0}]
    save(server, doc, edited)
    again = check(path, hwp)["sections"][0]["masterPages"]
    assert text(again[0]["paragraphs"]) == "고친 글"

    # delete it: the file is as it was before
    save(server, doc, with_masters(current(server, doc)))
    assert check(path, hwp)["sections"][0]["masterPages"] == []
    if not hwp:
        pkg = HwpxFile.open(path.read_bytes()).package
        assert not [n for n in pkg.names() if "aster" in n]
        assert not [m for m in pkg.manifest() if m.id.startswith("masterpage")]
        sec = pkg.xml("Contents/section0.xml").root
        assert not [e for e in sec.iter() if e.tag.endswith("}masterPage")]
        assert next(e for e in sec.iter() if e.tag.endswith("}secPr")).get("masterPageCnt") == "0"
    else:
        assert hwp_master_lists(path) == 0


@FORMATS
def test_odd_and_even_master_pages(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_masters(doc["model"], master("BOTH", "양쪽", "a"), master("ODD", "홀수", "b"), master("EVEN", "짝수", "c"))
    save(server, doc, model)
    got = masters_of(check(path, hwp))
    assert {k: text(v["paragraphs"]) for k, v in got.items()} == {"BOTH": "양쪽", "ODD": "홀수", "EVEN": "짝수"}
    # delete the odd one: the others stay in both formats (HWP 5.0 names the lists by secd bits, no placeholders)
    out = current(server, doc)
    out["sections"][0]["masterPages"] = [m for m in out["sections"][0]["masterPages"] if m["type"] != "ODD"]
    save(server, doc, out)
    got = masters_of(check(path, hwp))
    assert text(got["EVEN"]["paragraphs"]) == "짝수" and text(got["BOTH"]["paragraphs"]) == "양쪽"
    assert "ODD" not in got
    if hwp:
        assert hwp_secd_bits(path) == 0b011  # BOTH and EVEN [관찰: bits 29/30/31 = BOTH/EVEN/ODD]


def hwp_secd_bits(path) -> int:
    f = HwpFile.open(str(path))
    for r in f.sections[0].records:
        if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"dces":
            return struct.unpack_from("<I", r.data, 4)[0] >> 29
    return -1


def test_hwp_master_page_bits_and_order(server, tmp_path):
    """한글 viewer bisect: bits 29/30/31 say which lists exist; the lists come as BOTH, EVEN, ODD."""
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_masters(doc["model"], master("ODD", "홀수", "b"), master("EVEN", "짝수", "c")))
    assert hwp_secd_bits(path) == 0b110
    got = masters_of(check(path, True))
    assert {k: text(v["paragraphs"]) for k, v in got.items()} == {"EVEN": "짝수", "ODD": "홀수"}
    f = HwpFile.open(str(path))
    texts = [r.data.decode("utf-16le") for r in f.sections[0].records if r.tag == R.TAG_PARA_TEXT]
    assert [t.strip() for t in texts if t.strip() in ("짝수", "홀수")] == ["짝수", "홀수"]
    # the same through HWPX
    back = masters_of(load(convert(str(path))).export())
    assert {k: text(v["paragraphs"]) for k, v in back.items()} == {"EVEN": "짝수", "ODD": "홀수"}


def test_extended_master_pages_in_hwpx(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = with_masters(doc["model"], master("LAST_PAGE", "마지막", "a"),
                         master("OPTIONAL_PAGE", "임의", "b", pageNumber=3, pageDuplicate=True, pageFront=True))
    save(server, doc, model)
    got = masters_of(check(path, False))
    assert got["OPTIONAL_PAGE"]["pageNumber"] == 3 and got["OPTIONAL_PAGE"]["pageDuplicate"] is True
    assert got["OPTIONAL_PAGE"]["pageFront"] is True and got["LAST_PAGE"]["pageNumber"] == 0
    # and they do not go to HWP 5.0
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                              {"model": current(server, doc), "path": str(tmp_path / "x.hwp")})
    assert status == 400, body


def test_hwp_refuses_extended_master_pages(server, tmp_path):
    path = make_file(tmp_path, True)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, with_masters(doc["model"], master("LAST_PAGE", "x")), expect=400)
    assert path.read_bytes() == original


@FORMATS
@pytest.mark.parametrize("bad", [
    {"type": "MIDDLE"}, {"type": "LEFT"}, {"paragraphs": []}, {"paragraphs": None}, {"pageNumber": -1},
    {"pageNumber": "3"}, {"pageDuplicate": "yes"}, {"tmp": None},
])
def test_bad_master_pages_are_refused(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    m = master("BOTH", "x")
    m.update(bad)
    save(server, doc, with_masters(doc["model"], m), expect=400)
    assert path.read_bytes() == original
    save(server, doc, doc["model"])  # the session still works


@FORMATS
def test_master_page_rules(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]
    # two of a type
    save(server, doc, with_masters(model, master("BOTH", "a", "a"), master("BOTH", "b", "b")), expect=400)
    # 임의 쪽 needs its page number
    save(server, doc, with_masters(model, master("OPTIONAL_PAGE", "a", "a")), expect=400)
    # no header, footnote, page number, new number, field in a master page
    for kind in ("header", "footnote", "pageNum", "newNum", "secd", "bookmark"):
        m = master("BOTH", "a")
        m["paragraphs"][0]["items"].append({"tmp": "bad", "cs": 0, "kind": kind})
        save(server, doc, with_masters(model, m), expect=400)
    # an unknown master page key
    m = master("BOTH", "a")
    m["key"] = "x999"
    del m["tmp"]
    save(server, doc, with_masters(model, m), expect=400)
    assert path.read_bytes() == original


@FORMATS
def test_picture_and_shape_in_a_master_page(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    status, info = upload(server, doc["id"], png(40, 20))
    assert status == 200
    m = master("BOTH", "그림과 도형", "a")
    m["paragraphs"][0]["items"] += [new_picture(info["id"], 4000, 2000, "pic"), new_shape("rect", "shp", 3000, 2000)]
    save(server, doc, with_masters(doc["model"], m))
    got = check(path, hwp)["sections"][0]["masterPages"][0]
    kinds = [it["kind"] for it in got["paragraphs"][0]["items"] if "kind" in it]
    assert "picture" in kinds and "shape" in kinds
    if not hwp:
        pkg = HwpxFile.open(path.read_bytes()).package
        assert any(e.tag.endswith("}pic") for e in pkg.xml("Contents/masterPage0.xml").root.iter())
    # the picture is a real binary of the document
    pic = next(it for it in got["paragraphs"][0]["items"] if it.get("kind") == "picture")
    status, data, _ = request(server, "GET", f"/api/doc/{doc['id']}/bin/{pic['src']}")
    assert status == 200 and data[:4] == b"\x89PNG"


@FORMATS
def test_text_in_a_master_page_table(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    from test_editor_tables import new_table

    m = master("BOTH", "표", "a")
    m["paragraphs"][0]["items"].append(new_table(1, 2, 1, "t"))
    save(server, doc, with_masters(doc["model"], m))
    got = check(path, hwp)["sections"][0]["masterPages"][0]
    assert any(it.get("kind") == "table" for it in got["paragraphs"][0]["items"])


@FORMATS
def test_master_pages_of_the_second_section(server, tmp_path, hwp):
    from test_editor_pagesetup import many_paragraphs, split_at

    path = many_paragraphs(tmp_path, hwp)
    doc = open_doc(server, path)
    saved = save(server, doc, split_at(doc["model"], 0, 3))
    model = current(server, doc)
    assert len(model["sections"]) == 2 and model["sections"][1]["masterPages"] == []
    save(server, doc, with_masters(model, master("BOTH", "둘째 구역", "a"), sec=1))
    got = check(path, hwp)
    assert got["sections"][0]["masterPages"] == []
    assert text(got["sections"][1]["masterPages"][0]["paragraphs"]) == "둘째 구역"


# -- the files' own master pages ---------------------------------------------------------------


def same_streams(a: bytes, b: bytes) -> bool:
    """The record streams of two HWP files are equal (the compound file around them is written anew)."""
    fa, fb = HwpFile.open(a), HwpFile.open(b)
    names = [n for n in fa.cfb.streams() if n.startswith("BodyText/") or n == "DocInfo"]
    return names == [n for n in fb.cfb.streams() if n.startswith("BodyText/") or n == "DocInfo"] and all(
        [(r.tag, r.level, r.data) for r in fa.records(n)] == [(r.tag, r.level, r.data) for r in fb.records(n)] for n in names)


def sample(tmp_path, name: str) -> Path:
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    src = Path(root) / "hwplib" / name if root else None
    if src is None or not src.is_file():
        pytest.skip(f"hwplib/{name} is not available")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    return path


def test_sample_master_page_is_read_and_edited(server, tmp_path):
    path = sample(tmp_path, "basic_바탕쪽.hwp")
    original = path.read_bytes()
    doc = open_doc(server, path)
    mp = doc["model"]["sections"][0]["masterPages"]
    assert len(mp) == 1 and mp[0]["type"] == "BOTH" and text(mp[0]["paragraphs"]) == "바타아 쪼옥"
    save(server, doc, doc["model"])
    assert same_streams(path.read_bytes(), original)
    edited = copy.deepcopy(doc["model"])
    edited["sections"][0]["masterPages"][0]["paragraphs"][0]["items"] = [{"t": "다른 글", "cs": 0}]
    save(server, doc, edited)
    got = load(path.read_bytes()).export()["sections"][0]["masterPages"]
    assert text(got[0]["paragraphs"]) == "다른 글"
    assert validate_hwp(path.read_bytes()) == []
    # the body is as it was
    before = load(original).export()["sections"][0]["paragraphs"]
    assert text(before) == text(load(path.read_bytes()).export()["sections"][0]["paragraphs"])


def test_sample_master_page_converts_to_hwpx_and_back(tmp_path):
    path = sample(tmp_path, "basic_바탕쪽.hwp")
    data = convert(str(path))
    assert validate_hwpx(data) == []
    pkg = HwpxFile.open(data).package
    root = pkg.xml("Contents/masterPage0.xml").root
    assert root.get("type") == "BOTH" and root.tag.endswith("}masterPage")
    model = load(data).export()["sections"][0]["masterPages"]
    assert [m["type"] for m in model] == ["BOTH"] and text(model[0]["paragraphs"]) == "바타아 쪼옥"
    # and HWPX -> HWP 5.0 again
    hwp = HwpxFile.open(data).to_hwp_bytes() if hasattr(HwpxFile, "to_hwp_bytes") else None
    if hwp is None:
        from opendocs_hwp.hwp5.writer import hwpx_to_hwp

        hwp = hwpx_to_hwp(data)
    assert validate_hwp(hwp) == []
    back = load(hwp).export()["sections"][0]["masterPages"]
    assert [m["type"] for m in back] == ["BOTH"] and text(back[0]["paragraphs"]) == "바타아 쪼옥"


@FORMATS
def test_edited_master_pages_survive_conversion(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_masters(doc["model"], master("BOTH", "하나", "a"), master("ODD", "둘", "b")))
    out = tmp_path / ("to.hwpx" if hwp else "to.hwp")
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": current(server, doc), "path": str(out)})
    assert status == 200, body
    got = masters_of(check(out, not hwp))
    assert text(got["BOTH"]["paragraphs"]) == "하나" and text(got["ODD"]["paragraphs"]) == "둘"


# -- 각주/미주 모양 ---------------------------------------------------------------------------


def shapes(model: dict, sec: int = 0) -> dict:
    return model["sections"][sec]["noteShapes"]


def with_note_shape(model: dict, kind: str, **changes) -> dict:
    out = copy.deepcopy(model)
    out["sections"][0]["noteShapes"][kind].update(changes)
    return out


@FORMATS
def test_note_shape_is_read_and_unchanged_save_is_identical(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    s = shapes(doc["model"])
    assert s["footnote"]["format"] == "DIGIT" and s["footnote"]["suffix"] == ")" and s["footnote"]["start"] == 1
    assert s["footnote"]["numbering"] == "CONTINUOUS" and s["footnote"]["place"] == "EACH_COLUMN"
    assert s["endnote"]["place"] == "END_OF_DOCUMENT"
    save(server, doc, doc["model"])
    assert path.read_bytes() == original


FOOT = {"format": "ROMAN_SMALL", "prefix": "[", "suffix": "]", "sup": True, "start": 3, "numbering": "ON_SECTION",
        "place": "MERGED_COLUMN", "beneath": True, "lineLength": 7200, "lineType": "DASH", "lineWidth": "0.4 mm",
        "lineColor": "#ff0000", "above": 1000, "below": 700, "between": 400}
END = {"format": "HANGUL_SYLLABLE", "prefix": "", "suffix": ".", "sup": False, "start": 2, "numbering": "ON_SECTION",
       "place": "END_OF_SECTION", "beneath": False, "lineLength": 3000, "lineType": "SOLID", "lineWidth": "0.5 mm",
       "lineColor": "#0000ff", "above": 600, "below": 600, "between": 100}


@FORMATS
def test_note_shapes_are_saved(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_note_shape(with_note_shape(doc["model"], "footnote", **FOOT), "endnote", **END)
    save(server, doc, model)
    got = shapes(check(path, hwp))
    assert got["footnote"] == {**model["sections"][0]["noteShapes"]["footnote"]}
    assert got["endnote"] == {**model["sections"][0]["noteShapes"]["endnote"]}
    after = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == after
    # one field at a time keeps the others
    save(server, doc, with_note_shape(current(server, doc), "footnote", above=1234))
    got = shapes(check(path, hwp))["footnote"]
    assert got["above"] == 1234 and got["format"] == "ROMAN_SMALL" and got["lineColor"] == "#ff0000"


@FORMATS
def test_note_shape_other_formats(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    for fmt in ("CIRCLED_DIGIT", "LATIN_CAPITAL", "HANGUL_JAMO", "IDEOGRAPH", "SYMBOL", "USER_CHAR"):
        change = {"format": fmt, "userChar": "*" if fmt == "USER_CHAR" else ""}
        save(server, doc, with_note_shape(current(server, doc), "footnote", **change))
        got = shapes(check(path, hwp))["footnote"]
        assert got["format"] == fmt and got["userChar"] == change["userChar"]


@FORMATS
@pytest.mark.parametrize("kind,change", [
    ("footnote", {"format": "ROMAN"}), ("footnote", {"prefix": "ab"}), ("footnote", {"suffix": "\n"}),
    ("footnote", {"start": 0}), ("footnote", {"start": 70000}), ("footnote", {"start": "1"}),
    ("footnote", {"numbering": "EVERY"}), ("footnote", {"place": "END_OF_DOCUMENT"}),
    ("endnote", {"place": "EACH_COLUMN"}), ("endnote", {"numbering": "ON_PAGE"}),
    ("footnote", {"lineType": "WIGGLY"}), ("footnote", {"lineWidth": "9 mm"}), ("footnote", {"lineColor": "red"}),
    ("footnote", {"lineLength": "short"}), ("footnote", {"lineLength": 10 ** 10}),
    ("footnote", {"above": -1}), ("footnote", {"below": 40000}), ("footnote", {"between": 1.5}),
    ("footnote", {"sup": "yes"}), ("footnote", {"beneath": 1}), ("footnote", {"format": "USER_CHAR", "userChar": ""}),
])
def test_bad_note_shapes_are_refused(server, tmp_path, hwp, kind, change):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, with_note_shape(doc["model"], kind, **change), expect=400)
    assert path.read_bytes() == original
    save(server, doc, doc["model"])


def _note(kind: str, tmp: str, words: str) -> dict:
    auto = {"tmp": tmp + "a", "cs": 0, "kind": "autoNum", "numType": kind.upper(), "number": 1, "format": "DIGIT",
            "prefix": "", "suffix": ")", "sup": False}
    p = para("", tmp + "p")
    p["items"] = [auto, {"t": " " + words, "cs": 0}]
    return {"tmp": tmp, "cs": 0, "kind": kind, "number": 1, "lists": [{"tmp": tmp + "l", "paragraphs": [p]}]}


@FORMATS
def test_changing_the_note_shape_updates_the_notes_of_the_section(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][1]["items"].append(_note("footnote", "n1", "각주 글"))
    save(server, doc, model)
    model = current(server, doc)
    note = next(it for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "footnote")
    auto = next(it for it in note["lists"][0]["paragraphs"][0]["items"] if it.get("kind") == "autoNum")
    assert (auto["format"], auto["suffix"], auto["sup"]) == ("DIGIT", ")", False)
    save(server, doc, with_note_shape(model, "footnote", format="CIRCLED_DIGIT", prefix="<", suffix=">", sup=True))
    out = check(path, hwp)
    note = next(it for p in out["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "footnote")
    auto = next(it for it in note["lists"][0]["paragraphs"][0]["items"] if it.get("kind") == "autoNum")
    assert (auto["format"], auto["prefix"], auto["suffix"], auto["sup"]) == ("CIRCLED_DIGIT", "<", ">", True)
    assert text(note["lists"][0]["paragraphs"]).endswith("각주 글")


@FORMATS
def test_note_shape_of_a_section_is_its_own(server, tmp_path, hwp):
    from test_editor_pagesetup import many_paragraphs, split_at

    path = many_paragraphs(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, split_at(doc["model"], 0, 3))
    model = current(server, doc)
    model["sections"][1]["noteShapes"]["footnote"]["format"] = "LATIN_SMALL"
    save(server, doc, model)
    got = check(path, hwp)
    assert got["sections"][0]["noteShapes"]["footnote"]["format"] == "DIGIT"
    assert got["sections"][1]["noteShapes"]["footnote"]["format"] == "LATIN_SMALL"


def test_sample_note_shape_and_hwp_file_facts(server, tmp_path):
    path = sample(tmp_path, "basic_각주미주.hwp")
    original = path.read_bytes()
    doc = open_doc(server, path)
    foot = shapes(doc["model"])["footnote"]
    assert (foot["format"], foot["prefix"], foot["suffix"], foot["lineLength"], foot["lineType"]) == \
        ("ROMAN_CAPITAL", "<", ">", -4, "DASH_DOT_DOT")
    save(server, doc, doc["model"])
    assert same_streams(path.read_bytes(), original)
    save(server, doc, with_note_shape(doc["model"], "footnote", start=5, numbering="ON_PAGE", between=100))
    recs = [r for r in HwpFile.open(path.read_bytes()).records("BodyText/Section0") if r.tag == R.TAG_FOOTNOTE_SHAPE]
    attr, user, prefix, suffix, start, length, above, below, between = struct.unpack_from("<IHHHHiHHH", recs[0].data)
    assert (attr & 0xFF, attr >> 10 & 3, prefix, suffix, start, length, between) == (2, 2, ord("<"), ord(">"), 5, -4, 100)
    assert len(recs[0].data) == 28 and recs[1].data == HwpFile.open(original).records("BodyText/Section0")[
        [i for i, r in enumerate(HwpFile.open(original).records("BodyText/Section0")) if r.tag == R.TAG_FOOTNOTE_SHAPE][1]].data
    assert validate_hwp(path.read_bytes()) == []


def test_note_shape_converts_both_ways(server, tmp_path):
    path = sample(tmp_path, "basic_각주미주.hwp")
    data = convert(str(path))
    assert validate_hwpx(data) == []
    got = load(data).export()["sections"][0]["noteShapes"]["footnote"]
    assert (got["format"], got["prefix"], got["suffix"], got["lineLength"], got["lineType"]) == \
        ("ROMAN_CAPITAL", "<", ">", -4, "DASH_DOT_DOT")
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    back = load(hwpx_to_hwp(data)).export()["sections"][0]["noteShapes"]["footnote"]
    assert back == got
    # the symbol and user-character shapes (0x80, 0x81) survive the round trip too
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    for fmt, user in (("SYMBOL", ""), ("USER_CHAR", "#")):
        save(server, doc, with_note_shape(current(server, doc), "endnote", format=fmt, userChar=user))
        hwp = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(hwp) == []
        assert load(hwp).export()["sections"][0]["noteShapes"]["endnote"]["format"] == fmt
        hwpx = convert_bytes(hwp)
        assert load(hwpx).export()["sections"][0]["noteShapes"]["endnote"]["format"] == fmt


def convert_bytes(hwp: bytes) -> bytes:
    from opendocs_hwp.hwp5.to_hwpx import convert

    return convert(hwp)


# -- 쪽 번호: the first page number of a section ----------------------------------------------


@FORMATS
def test_first_page_number_of_a_section(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    assert doc["model"]["sections"][0]["pageStart"] == 0
    out = copy.deepcopy(doc["model"])
    out["sections"][0]["pageStart"] = 7
    save(server, doc, out)
    assert check(path, hwp)["sections"][0]["pageStart"] == 7
    out["sections"][0]["pageStart"] = 0
    save(server, doc, out)
    assert path.read_bytes() == original or check(path, hwp)["sections"][0]["pageStart"] == 0
    for bad in (-1, 70000, "3", 1.5):
        out["sections"][0]["pageStart"] = bad
        save(server, doc, out, expect=400)
