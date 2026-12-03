"""Enter inside a hyperlink or a click-here field (server side).

* A hyperlink does not run over a paragraph break: the editor closes it at the end of the first paragraph and opens a
  copy in the second (as 한글 does). The new field end may name an existing field begin by its key.
* A click-here field may continue in the next paragraph (files with such fields exist); a new one that begins in one
  paragraph and ends in a later paragraph of the same list is saved. A hyperlink that does that is refused.

The browser side (what Enter does to the model) is in test_editor_marks_e2e.py; ``split_para`` of fuzz_lib is a port
of it, used here.
"""

from __future__ import annotations

import io
import zipfile
import xml.etree.ElementTree as ET

import pytest

from fuzz_lib import Client, Refused, fresh_dir, split_para
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
FORMATS = pytest.mark.parametrize("ext", ["hwpx", "hwp"])
KINDS = pytest.mark.parametrize("kind", ["link", "click"])


def document(ext: str) -> Client:
    doc = HwpxDocument()
    doc.add_paragraph("앞 문단")
    doc.add_paragraph("뒷 문단")
    data = doc.to_hwp_bytes() if ext == "hwp" else doc.to_bytes()
    return Client(data, ext, fresh_dir(), "doc")


def put_field(c: Client, kind: str, para: int = 1) -> None:
    """A new field in the paragraph: 앞 [링크글] 뒤."""
    begin = {"tmp": "fb", "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": "https://a.kr", "name": ""}
    if kind == "click":
        begin = {"tmp": "fb", "cs": 0, "kind": "fieldBegin", "fieldType": "CLICK_HERE", "guide": "안내", "memo": "",
                 "name": "", "dirty": True}
    end = {"tmp": "fe", "cs": 0, "kind": "fieldEnd", "begin": "fb"}
    c.model["sections"][0]["paragraphs"][para]["items"] = [
        {"t": "앞", "cs": 0}, begin, {"t": "링크글", "cs": 0}, end, {"t": "뒤", "cs": 0}]


def enter_at(c: Client, para: int, off: int) -> None:
    paragraphs = c.model["sections"][0]["paragraphs"]
    head, tail = split_para(paragraphs[para], off, f"split{off}")
    paragraphs[para:para + 1] = [head, tail]


def shape(model: dict) -> list[list[str]]:
    """Per paragraph: the text and the field marks, e.g. ['앞', '<', '링', '>']."""
    out = []
    for p in model["sections"][0]["paragraphs"]:
        row = []
        for it in p["items"]:
            if "t" in it:
                row.append(it["t"])
            elif it.get("kind") == "fieldBegin":
                row.append("<")
            elif it.get("kind") == "fieldEnd":
                row.append(">")
        out.append(row)
    return out


def hwpx_pairs(data: bytes) -> list[tuple[str, str, bool]]:
    """(begin id, end's beginIDRef, both in the same paragraph) of every field of an HWPX file."""
    root = ET.fromstring(zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml"))
    owner = {}
    for p in root.iter(HP + "p"):
        for el in p.iter():
            if el.tag in (HP + "fieldBegin", HP + "fieldEnd"):
                owner[id(el)] = p
    begins = {el.get("id"): el for el in root.iter(HP + "fieldBegin")}
    out = []
    for end in root.iter(HP + "fieldEnd"):
        ref = end.get("beginIDRef")
        assert ref in begins, "a field end without a begin"
        out.append((ref, ref, owner[id(begins[ref])] is owner[id(end)]))
    assert sorted(begins) == sorted(r for r, _, _ in out), "every field begin has exactly one end"
    return out


def check_file(c: Client, ext: str) -> bytes:
    data = c.path.read_bytes()
    assert (validate_hwp(data) if ext == "hwp" else validate_hwpx(data)) == []
    return data


@FORMATS
@pytest.mark.parametrize("saved", [False, True], ids=["new", "existing"])
def test_enter_inside_a_hyperlink_closes_and_reopens_it(ext, saved):
    c = document(ext)
    put_field(c, "link")
    if saved:
        c.save()
    # inside the link text: 앞 <링 | 크글> 뒤
    enter_at(c, 1, 3)
    assert shape(c.model)[1:3] == [["앞", "<", "링", ">"], ["<", "크글", ">", "뒤"]]
    c.save()
    data = check_file(c, ext)
    assert shape(load(data).export())[1:3] == [["앞", "<", "링", ">"], ["<", "크글", ">", "뒤"]]
    if ext == "hwpx":
        pairs = hwpx_pairs(data)
        assert len(pairs) == 2 and all(same for _, _, same in pairs)
    else:
        hwpx = convert(data)
        assert validate_hwpx(hwpx) == []
        assert all(same for _, _, same in hwpx_pairs(hwpx))
    # the editor can keep going: the same document saves again unchanged, and the new link edits like any other
    c.save()
    assert c.path.read_bytes() == data


@FORMATS
def test_enter_at_the_edges_of_a_hyperlink_does_not_cut_it(ext):
    for off in (2, 5, 6):  # just after the begin, just before the end, after the end
        c = document(ext)
        put_field(c, "link")
        enter_at(c, 1, off)
        marks = shape(c.model)[1:3]
        assert sum(row.count("<") for row in marks) == 1 and sum(row.count(">") for row in marks) == 1
        c.save()
        check_file(c, ext)


@FORMATS
def test_enter_in_two_nested_hyperlinks(ext):
    c = document(ext)
    outer = {"tmp": "ob", "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": "https://o.kr", "name": ""}
    inner = {"tmp": "ib", "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": "https://i.kr", "name": ""}
    c.model["sections"][0]["paragraphs"][1]["items"] = [
        outer, {"t": "가", "cs": 0}, inner, {"t": "나다", "cs": 0},
        {"tmp": "ie", "cs": 0, "kind": "fieldEnd", "begin": "ib"}, {"t": "라", "cs": 0},
        {"tmp": "oe", "cs": 0, "kind": "fieldEnd", "begin": "ob"}]
    enter_at(c, 1, 4)  # 가 <나 | 다> 라
    assert shape(c.model)[1:3] == [["<", "가", "<", "나", ">", ">"], ["<", "<", "다", ">", "라", ">"]]
    c.save()
    data = check_file(c, ext)
    assert shape(load(data).export())[1:3] == [["<", "가", "<", "나", ">", ">"], ["<", "<", "다", ">", "라", ">"]]


@FORMATS
@pytest.mark.parametrize("saved", [False, True], ids=["new", "existing"])
def test_enter_inside_a_click_here_field_continues_the_field(ext, saved):
    c = document(ext)
    put_field(c, "click")
    if saved:
        c.save()
    enter_at(c, 1, 3)
    assert shape(c.model)[1:3] == [["앞", "<", "링"], ["크글", ">", "뒤"]]
    c.save()
    data = check_file(c, ext)
    assert shape(load(data).export())[1:3] == [["앞", "<", "링"], ["크글", ">", "뒤"]]
    if ext == "hwpx":
        pairs = hwpx_pairs(data)
        assert len(pairs) == 1 and not pairs[0][2]  # one field across two paragraphs
    else:
        hwpx = convert(data)
        assert validate_hwpx(hwpx) == []
        assert [same for _, _, same in hwpx_pairs(hwpx)] == [False]
    c.save()
    assert c.path.read_bytes() == data


def test_a_multi_paragraph_click_here_field_saved_as_hwp():
    c = document("hwpx")
    put_field(c, "click")
    enter_at(c, 1, 3)
    c.save()
    out = c.path.with_suffix(".hwp")
    c.save(out)
    data = out.read_bytes()
    assert validate_hwp(data) == []
    assert shape(load(data).export())[1:3] == [["앞", "<", "링"], ["크글", ">", "뒤"]]


@FORMATS
def test_a_new_hyperlink_over_two_paragraphs_is_refused_and_nothing_changes(ext):
    c = document(ext)
    put_field(c, "link")
    paragraphs = c.model["sections"][0]["paragraphs"]
    first, second = split_para({**paragraphs[1], "items": [
        {"t": "앞", "cs": 0}, paragraphs[1]["items"][1], {"t": "링", "cs": 0}, {"t": "크글", "cs": 0},
        paragraphs[1]["items"][3], {"t": "뒤", "cs": 0}]}, 3, "x")
    # a plain split that keeps the end in the second paragraph (what the client no longer makes)
    first["items"] = [paragraphs[1]["items"][0], paragraphs[1]["items"][1], {"t": "링", "cs": 0}]
    second["items"] = [{"t": "크글", "cs": 0}, paragraphs[1]["items"][3], {"t": "뒤", "cs": 0}]
    paragraphs[1:2] = [first, second]
    before = c.path.read_bytes()
    with pytest.raises(Refused, match="same paragraph"):
        c.save()
    assert c.path.read_bytes() == before
    assert c.doc.restore_failures == 0


@FORMATS
def test_a_field_end_without_a_begin_in_the_list_is_refused(ext):
    c = document(ext)
    c.model["sections"][0]["paragraphs"][1]["items"] = [
        {"t": "앞", "cs": 0}, {"tmp": "fe", "cs": 0, "kind": "fieldEnd", "begin": "nowhere"}]
    with pytest.raises(Refused):
        c.save()
