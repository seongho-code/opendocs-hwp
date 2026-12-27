"""Linked text boxes (글상자 연결), server side: the link a file has is read, kept, written when the editor changes it,
carried through the conversions with a warning, and no text is lost or doubled. What the editor does with a chain is in
test_editor_textbox_link_e2e.py. What the numbers mean to 한글 is [추정] (docs/editor-notes.md)."""

from __future__ import annotations

import copy
import io
import re
import threading
import zipfile

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_objects import new_shape, shapes_of
from test_editor_server import request
from test_editor_ole import with_items
from test_editor_pictures import check, make_file
from test_editor_tables import FORMATS, open_doc, para, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def text_box_headers(records) -> list:
    """The LIST_HEADER records of text boxes: those right under a SHAPE_COMPONENT."""
    return [r for i, r in enumerate(records) if r.tag == R.TAG_LIST_HEADER and len(r.data) >= 21
            and any(q.tag == R.TAG_SHAPE_COMPONENT and q.level == r.level - 1 for q in records[max(0, i - 3): i])]


def two_boxes(server, tmp_path, hwp: bool):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new_shape("textbox", "a"), new_shape("textbox", "b")))
    return path


def link_hwpx(path, first: tuple[int, int], second: tuple[int, int]):
    """Give the two text boxes the link attributes of a chain 1 -> 2 (the way the OWPML names them)."""
    pkg = HwpxPackage.open(path.read_bytes())
    text = pkg.read("Contents/section0.xml").decode()
    boxes = list(re.finditer(r'(<hp:drawText[^>]*>\s*<hp:subList[^>]*?)linkListIDRef="0" linkListNextIDRef="0"', text))
    assert len(boxes) == 2
    for m, (a, b) in reversed(list(zip(boxes, (first, second)))):
        text = text[: m.start()] + m.group(1) + f'linkListIDRef="{a}" linkListNextIDRef="{b}"' + text[m.end():]
    pkg.write("Contents/section0.xml", text.encode())
    path.write_bytes(pkg.to_bytes())
    return path.rename(path.with_name("linked.hwpx"))  # a new name: the server keeps the document it already opened


def test_a_link_in_hwpx_is_read_kept_and_converted(server, tmp_path):
    path = two_boxes(server, tmp_path, False)
    path = link_hwpx(path, (11, 22), (22, 0))
    assert validate_hwpx(path.read_bytes()) == []
    doc = open_doc(server, path)
    a, b = shapes_of(doc["model"])
    assert a["shape"]["text"]["link"] == {"id": 11, "next": 22} and b["shape"]["text"]["link"] == {"id": 22, "next": 0}
    # an unchanged save keeps every byte
    before = path.read_bytes()
    save(server, doc, doc["model"])
    assert path.read_bytes() == before
    # a text edit and a resize keep the attributes
    model = copy.deepcopy(doc["model"])
    first, _ = shapes_of(model)
    first["lists"][0]["paragraphs"][0]["items"][0]["t"] = "고친 글"
    first["width"], first["height"] = 9000, 4500
    save(server, doc, model)
    text = HwpxPackage.open(path.read_bytes()).read("Contents/section0.xml").decode()
    assert 'linkListIDRef="11" linkListNextIDRef="22"' in text and 'linkListIDRef="22" linkListNextIDRef="0"' in text
    assert validate_hwpx(path.read_bytes()) == []
    a2, b2 = shapes_of(load(path.read_bytes()).export())
    assert a2["shape"]["text"]["link"] == {"id": 11, "next": 22} and b2["shape"]["text"]["link"]["id"] == 22
    # converting to HWP 5.0 (which has no field for it) works and keeps the text
    hwp = hwpx_to_hwp(path.read_bytes())
    assert validate_hwp(hwp) == []
    boxes = shapes_of(load(hwp).export())
    assert len(boxes) == 2 and boxes[0]["lists"][0]["paragraphs"][0]["items"][0]["t"] == "고친 글"
    assert all("link" not in b["shape"]["text"] for b in boxes)


def test_text_boxes_without_a_link_have_no_link_field(server, tmp_path):
    path = two_boxes(server, tmp_path, False)
    assert all("link" not in b["shape"]["text"] for b in shapes_of(open_doc(server, path)["model"]))


def test_the_hwp_text_box_header_keeps_its_unknown_bytes(server, tmp_path):
    """The bytes after the text width in the LIST_HEADER of a text box are not described; they are kept as they are."""
    path = two_boxes(server, tmp_path, True)
    hwp = HwpFile.open(path)
    sec = hwp.sections[0]
    heads = text_box_headers(sec.records)
    assert len(heads) == 2
    for k, r in enumerate(heads):
        r.data = r.data[:20] + bytes(range(1 + k, 1 + k + len(r.data) - 20))
    sec._changed()
    path = path.with_name("tails.hwp")
    path.write_bytes(hwp.to_bytes())
    doc = open_doc(server, path)
    before = path.read_bytes()
    save(server, doc, doc["model"])
    assert path.read_bytes() == before
    model = copy.deepcopy(doc["model"])
    first, _ = shapes_of(model)
    first["lists"][0]["paragraphs"][0]["items"][0]["t"] = "HWP 글"
    first["width"] = 9500
    save(server, doc, model)
    assert validate_hwp(path.read_bytes()) == []
    again = HwpFile.open(path)
    tails = [r.data[20:] for r in text_box_headers(again.sections[0].records)]
    assert tails == [bytes(range(1, 1 + len(tails[0]))), bytes(range(2, 2 + len(tails[1])))]
    data, warnings = convert_ex(path.read_bytes())
    assert validate_hwpx(data) == []


def linked_items():
    """Two new boxes as the editor sends a chain: all the text in the first one."""
    head, tail = new_shape("textbox", "a"), new_shape("textbox", "b")
    head["shape"]["text"]["link"] = {"id": 1, "next": 2}
    tail["shape"]["text"]["link"] = {"id": 2, "next": 0}
    tail["lists"][0]["paragraphs"] = [para(tmp="be")]
    return head, tail


def reopen(server, path, name: str) -> dict:
    """The document the server now holds, opened from a copy (a second open of one path gives the same document)."""
    copied = path.with_name(name + path.suffix)
    copied.write_bytes(path.read_bytes())
    return open_doc(server, copied)


def sub_lists(path) -> list[dict]:
    text = HwpxPackage.open(path.read_bytes()).read("Contents/section0.xml").decode()
    return [dict(re.findall(r'(\w+)="([^"]*)"', m)) for m in re.findall(r"<hp:drawText[^>]*>\s*<hp:subList([^>]*)>", text)]


def test_new_linked_boxes_are_written_and_reopened(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, *linked_items()))
    assert validate_hwpx(path.read_bytes()) == []
    a, b = sub_lists(path)
    assert (a["id"], a["linkListIDRef"], a["linkListNextIDRef"]) == ("1", "1", "2")
    assert (b["id"], b["linkListIDRef"], b["linkListNextIDRef"]) == ("2", "2", "0")
    first, second = shapes_of(load(path.read_bytes()).export())
    assert first["shape"]["text"]["link"] == {"id": 1, "next": 2} and second["shape"]["text"]["link"] == {"id": 2, "next": 0}


def test_linking_and_unlinking_known_boxes_changes_only_the_links(server, tmp_path):
    path = two_boxes(server, tmp_path, False)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    a, b = shapes_of(model)
    a["shape"]["text"]["link"], b["shape"]["text"]["link"] = {"id": 3, "next": 4}, {"id": 4, "next": 0}
    b["lists"][0]["paragraphs"] = [b["lists"][0]["paragraphs"][0] | {"items": []}]
    save(server, doc, model)
    assert [x["linkListNextIDRef"] for x in sub_lists(path)] == ["4", "0"]
    model = copy.deepcopy(load(path.read_bytes()).export())
    for box in shapes_of(model):
        del box["shape"]["text"]["link"]
    again = open_doc(server, path.rename(path.with_name("again.hwpx")))
    model = copy.deepcopy(again["model"])
    for box in shapes_of(model):
        del box["shape"]["text"]["link"]
    save(server, again, model)
    target = path.with_name("again.hwpx")
    assert [(x["id"], x["linkListIDRef"], x["linkListNextIDRef"]) for x in sub_lists(target)] == [("", "0", "0")] * 2
    assert validate_hwpx(target.read_bytes()) == []


@pytest.mark.parametrize("bad", [5, {"id": 1}, {"id": -1, "next": 0}, {"id": "1", "next": 0}, {"id": 1, "next": 2**31},
                                 {"id": True, "next": 0}])
def test_a_bad_link_is_refused(server, tmp_path, bad):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    before = path.read_bytes()
    item = new_shape("textbox", "a")
    item["shape"]["text"]["link"] = bad
    save(server, doc, with_items(doc, item), expect=400)
    assert path.read_bytes() == before


def test_saving_as_hwp_keeps_all_the_text_and_says_so(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, *linked_items()))
    target = path.with_name("as.hwp")
    doc = reopen(server, path, "copy")
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(target)})
    assert status == 200, saved
    assert any("글상자 연결 1개" in w and "첫 글상자" in w for w in saved["warnings"])
    assert validate_hwp(target.read_bytes()) == []
    a, b = shapes_of(load(target.read_bytes()).export())
    assert [t["t"] for p in a["lists"][0]["paragraphs"] for t in p["items"]] == ["글상자 안", "둘째"]
    assert [t for p in b["lists"][0]["paragraphs"] for t in p["items"]] == []
    assert "link" not in a["shape"]["text"] and "link" not in b["shape"]["text"]


@pytest.mark.parametrize("fmt", ["txt", "md", "html", "docx", "odt"])
def test_exports_hold_the_text_of_a_chain_once_and_in_order(server, tmp_path, fmt):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    head, tail = linked_items()
    head["lists"][0]["paragraphs"] = [para("사슬첫머리", "c1"), para("사슬꼬리말", "c2")]
    save(server, doc, with_items(doc, head, tail))
    target = tmp_path / f"out.{fmt}"
    doc = reopen(server, path, "copy")
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/export",
                             {"model": doc["model"], "path": str(target), "format": fmt})
    assert status == 200, out
    data = target.read_bytes()
    if fmt in ("docx", "odt"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = b"".join(z.read(n) for n in ("word/document.xml", "content.xml") if n in z.namelist())
    text = data.decode("utf-8-sig")
    assert text.count("사슬첫머리") == 1 and text.count("사슬꼬리말") == 1
    assert text.index("사슬첫머리") < text.index("사슬꼬리말")


@FORMATS
def test_a_new_text_box_without_a_link_has_none(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc, new_shape("textbox", "a")))
    check(path, hwp)
    (box,) = shapes_of(load(path.read_bytes()).export())
    assert "link" not in box["shape"]["text"]
