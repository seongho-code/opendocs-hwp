"""문단 첫 글자 장식 (drop cap) in the files (server side): a floating text box with 어울림 wrap that holds the first
letter, marked with the HWPX ``dropcapstyle`` and the object description, in both formats and through the
HWPX <-> HWP converters. The browser side is in test_editor_convenience_e2e.py."""

from __future__ import annotations

import copy
import io
import zipfile

import pytest

from opendocs_hwp import dropcap as DC
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_objects import FORMATS, new_shape, pos, shapes_of, text_of
from test_editor_pictures import check, make_file
from test_editor_server import request
from test_editor_tables import known, open_doc, para, save
from test_editor_objects import server  # noqa: F401  (fixture)


def drop_box(style: str = "DoubleLine", tmp: str = "dc", letter: str = "가") -> dict:
    """A drop cap as the editor makes it: a 글상자 anchored at the start of the paragraph, wrapped by the text."""
    box = new_shape("textbox", tmp, width=2400, height=3200)
    box["pos"] = pos(vertRelTo="PARA", vertAlign="TOP", horzRelTo="PARA", horzAlign="LEFT", vertOffset=0, horzOffset=0,
                     flowWithText=False, textWrap="SQUARE")
    box["outMargin"] = [0, 283, 0, 0]
    box["dropcap"] = style
    box["lists"][0]["paragraphs"] = [para(letter, tmp + "p")]
    return box


def with_drop_cap(doc: dict, box: dict, rest: str = "나다라마바사 아자차카타파하 " * 6) -> dict:
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = [box, {"t": rest, "cs": 0}]
    model["sections"][0]["paragraphs"].insert(1, host)
    return model


@FORMATS
@pytest.mark.parametrize("style", ["DoubleLine", "TripleLine", "Margin"])
def test_drop_cap_is_saved_and_read_back(server, tmp_path, hwp, style):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_drop_cap(doc, drop_box(style))
    saved = save(server, doc, model)
    assert {"dc", "dcl", "dcp"} <= set(saved["created"])
    back = check(path, hwp)
    (box,) = [s for s in shapes_of(back) if s.get("dropcap")]
    assert box["dropcap"] == style
    assert text_of(box) == "가"
    assert box["pos"]["textWrap"] == "SQUARE" and box["inline"] is False
    assert (box["width"], box["height"]) == (2400, 3200) and box["outMargin"][1] == 283
    # an unchanged second save writes nothing
    data = path.read_bytes()
    save(server, doc, known(model, saved["created"]))
    assert path.read_bytes() == data


def test_hwpx_stores_dropcapstyle_and_description(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_drop_cap(doc, drop_box("TripleLine")))
    xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode("utf-8")
    assert 'dropcapstyle="TripleLine"' in xml and DC.comment("TripleLine") in xml


def test_hwp_stores_the_description(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_drop_cap(doc, drop_box("DoubleLine")))
    f = HwpFile.open(path)
    assert DC.comment("DoubleLine").encode("utf-16-le") in f.cfb.read("BodyText/Section0") or \
        DC.comment("DoubleLine").encode("utf-16-le") in b"".join(r.data for r in f.records("BodyText/Section0"))


@pytest.mark.parametrize("src_hwp", [False, True], ids=["hwpx-to-hwp", "hwp-to-hwpx"])
def test_drop_cap_survives_conversion(server, tmp_path, src_hwp):
    from opendocs_hwp.hwp5.to_hwpx import convert
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    path = make_file(tmp_path, src_hwp)
    doc = open_doc(server, path)
    save(server, doc, with_drop_cap(doc, drop_box("DoubleLine")))
    if src_hwp:
        out = convert(path.read_bytes())
        assert validate_hwpx(out) == []
        xml = zipfile.ZipFile(io.BytesIO(out)).read("Contents/section0.xml").decode("utf-8")
        assert 'dropcapstyle="DoubleLine"' in xml
    else:
        out = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(out) == []
    (box,) = [s for s in shapes_of(load(out).export()) if s.get("dropcap")]
    assert box["dropcap"] == "DoubleLine" and text_of(box) == "가"
    assert box["pos"]["textWrap"] == "SQUARE"


@FORMATS
def test_bad_drop_caps_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_drop_cap(doc, drop_box("FourLines"))
    save(server, doc, model, expect=400)
    box = drop_box()
    box["inline"] = True
    save(server, doc, with_drop_cap(doc, box), expect=400)
    plain = new_shape("rect", "r")
    plain["dropcap"] = "DoubleLine"  # no text
    save(server, doc, with_drop_cap(doc, plain), expect=400)
    # nothing was written
    assert [s for s in shapes_of(check(path, hwp)) if s.get("dropcap")] == []


@FORMATS
def test_removing_the_drop_cap_removes_the_box(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_drop_cap(doc, drop_box("DoubleLine"))
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    host = model["sections"][0]["paragraphs"][1]
    host["items"] = [{"t": "가" + host["items"][1]["t"], "cs": 0}]
    save(server, doc, model)
    back = check(path, hwp)
    assert [s for s in shapes_of(back) if s.get("dropcap")] == []
    assert back["sections"][0]["paragraphs"][1]["items"][0]["t"].startswith("가나다")
