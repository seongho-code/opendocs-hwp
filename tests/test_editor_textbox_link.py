"""Linked text boxes (글상자 연결): what the formats say is not public enough to write or lay out a link, so a link a
file has is read, shown in the model (``shape.text.link``) and kept. These tests check exactly that: the attributes
survive text edits, resizing and unchanged saves, an HWP 5.0 text box keeps the bytes of its list header, and the
conversions do not fail. No command makes or breaks a link (docs/editor-notes.md says why)."""

from __future__ import annotations

import copy
import re
import threading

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
from test_editor_ole import with_items
from test_editor_pictures import check, make_file
from test_editor_tables import FORMATS, open_doc, save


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


@FORMATS
def test_link_fields_in_a_new_text_box_are_not_taken_from_the_client(server, tmp_path, hwp):
    """A client cannot make a link: a new text box is written without one whatever the item says."""
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    item = new_shape("textbox", "a")
    item["shape"]["text"]["link"] = {"id": 5, "next": 6}
    save(server, doc, with_items(doc, item))
    check(path, hwp)
    (box,) = shapes_of(load(path.read_bytes()).export())
    assert "link" not in box["shape"]["text"]
    if not hwp:
        text = HwpxPackage.open(path.read_bytes()).read("Contents/section0.xml").decode()
        assert 'linkListIDRef="5"' not in text
