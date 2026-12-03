"""Drawing objects and object placement in the editor (server side): new lines, rectangles, ellipses and text
boxes, changing the text wrap / position / size / line / fill of known pictures and shapes, byte-identical
saves, refused values; HWPX and HWP 5.0. The browser side is in test_editor_objects_e2e.py."""

from __future__ import annotations

import copy
import os
import struct
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_pictures import FORMATS, check, make_file, new_picture, pictures_of, upload
from test_editor_server import request
from test_editor_tables import known, open_doc, para, save

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def pos(**kw) -> dict:
    base = {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT", "vertOffset": 0,
            "horzOffset": 0, "flowWithText": True, "textWrap": "IN_FRONT_OF_TEXT", "textFlow": "BOTH_SIDES",
            "allowOverlap": False}
    return base | kw


def new_shape(kind: str, tmp: str = "sh1", width: int = 8000, height: int = 4000, **kw) -> dict:
    """A shape as the editor makes it (objects.js)."""
    shape = {"type": "rect" if kind == "textbox" else kind, "orig": [width, height], "m": [1, 0, 0, 0, 1, 0],
             "line": {"color": "#000000", "width": 33, "style": "SOLID"}}
    if kind in ("rect", "ellipse", "textbox"):
        shape["fill"] = {"color": "#FFFFFF"}
    if kind in ("rect", "textbox"):
        shape.update({"box": [0, 0, width, height], "radius": 0})
    if kind == "ellipse":
        shape["ellipse"] = [width / 2, height / 2, width / 2, height / 2]
    if kind == "line":
        shape["points"] = [[0, height], [width, 0]]
    it = {"tmp": tmp, "cs": 0, "kind": "shape", "inline": False, "width": width, "height": height, "zOrder": 0,
          "outMargin": [0, 0, 0, 0], "pos": pos(vertOffset=500, horzOffset=1000), "shape": shape}
    if kind == "textbox":
        shape["text"] = {"list": 0, "margin": [283, 283, 283, 283]}
        it["lists"] = [{"tmp": tmp + "l", "vAlign": "CENTER", "paragraphs": [para("글상자 안", tmp + "p"), para("둘째", tmp + "q")]}]
    it.update(kw)
    return it


def shapes_of(model: dict) -> list[dict]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "shape":
                    out.append(it)
                for lst in it.get("lists", ()):
                    walk(lst["paragraphs"])

    walk(model["sections"][0]["paragraphs"])
    return out


def with_shapes(doc: dict, *items: dict, at: int = 1) -> dict:
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = list(items)
    model["sections"][0]["paragraphs"].insert(at, host)
    return model


def text_of(it: dict) -> str:
    return "|".join("".join(i.get("t", "") for i in p["items"]) for p in it["lists"][0]["paragraphs"])


# -- new shapes ---------------------------------------------------------------------


@FORMATS
def test_every_kind_of_new_shape_is_saved_and_read_back(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = [new_shape("rect", "r", radius=0), new_shape("ellipse", "e"), new_shape("line", "l"),
             new_shape("textbox", "t")]
    items[0]["shape"]["radius"] = 20
    model = with_shapes(doc, *items)
    saved = save(server, doc, model)
    assert {"r", "e", "l", "t", "tl", "tp", "tq"} <= set(saved["created"])
    back = check(path, hwp)
    got = shapes_of(back)
    assert [s["shape"]["type"] for s in got] == ["rect", "ellipse", "line", "rect"]
    rect, ell, line, box = got
    for s in got:
        assert (s["inline"], s["pos"]["textWrap"], s["pos"]["vertOffset"], s["pos"]["horzOffset"]) == \
            (False, "IN_FRONT_OF_TEXT", 500, 1000)
        assert s["shape"]["line"] == {"color": "#000000", "width": 33, "style": "SOLID"}
        assert (s["width"], s["height"]) == (8000, 4000)
    assert rect["shape"]["radius"] == 20 and rect["shape"]["fill"]["color"].upper() == "#FFFFFF"
    assert ell["shape"]["fill"]["color"].upper() == "#FFFFFF" and ell["shape"]["ellipse"][2:] == [4000, 2000]
    assert "fill" not in line["shape"] and line["shape"]["points"] == [[0, 4000], [8000, 0]]
    assert "lists" not in rect and "lists" not in ell and "lists" not in line
    assert text_of(box) == "글상자 안|둘째" and box["shape"]["text"]["margin"] == [283, 283, 283, 283]
    assert box["lists"][0]["vAlign"] == "CENTER"
    # the next save with keys writes nothing new
    data = path.read_bytes()
    save(server, doc, known(model, saved["created"]))
    assert path.read_bytes() == data


@FORMATS
def test_text_inside_a_new_text_box_can_be_edited_later(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_shapes(doc, new_shape("textbox", "t"))
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    box = shapes_of(model)[0]
    box["lists"][0]["paragraphs"][0]["items"] = [{"t": "고친 글", "cs": 0}]
    box["lists"][0]["paragraphs"].append(para("셋째", "t3"))
    save(server, doc, model)
    (back,) = shapes_of(check(path, hwp))
    assert text_of(back) == "고친 글|둘째|셋째"


def test_a_new_text_box_has_the_records_of_a_rectangle_with_a_list(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_shapes(doc, new_shape("textbox", "t")))
    recs = load(path.read_bytes()).file.records("BodyText/Section0")
    i = next(k for k, r in enumerate(recs) if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b" osg")
    ctrl, comp = recs[i], recs[i + 1]
    assert comp.tag == R.TAG_SHAPE_COMPONENT and comp.level == ctrl.level + 1
    assert comp.data[:8] == b"$rec$rec"[::-1][:0] + b"cer$cer$"  # the control id twice, as 한글 writes it
    assert recs[i + 2].tag == R.TAG_LIST_HEADER and recs[i + 2].level == ctrl.level + 2
    assert struct.unpack_from("<H", recs[i + 2].data)[0] == 2  # two paragraphs
    kinds = [r.tag for r in recs[i + 2:i + 40] if r.level == ctrl.level + 2]
    assert R.TAG_SHAPE_COMPONENT_RECTANGLE in kinds
    # object common header: not treated as a character, in front of the text, size and offsets as given
    attr, vert, horz, width, height = struct.unpack_from("<IiiII", ctrl.data, 4)
    assert not attr & 1 and attr >> 21 & 7 == 3 and (vert, horz, width, height) == (500, 1000, 8000, 4000)


def test_a_new_shape_in_hwpx_has_the_elements_hancom_writes(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_shapes(doc, new_shape("textbox", "t"), new_shape("ellipse", "e"), new_shape("line", "l")))
    with zipfile.ZipFile(path) as z:
        xml = z.read("Contents/section0.xml").decode()
    assert xml.count("<hp:rect ") == 1 and xml.count("<hp:ellipse ") == 1 and xml.count("<hp:line ") == 1
    rect = xml[xml.index("<hp:rect "):xml.index("</hp:rect>")]
    order = ["<hp:offset", "<hp:orgSz", "<hp:curSz", "<hp:flip", "<hp:rotationInfo", "<hp:renderingInfo",
             "<hp:lineShape", "<hc:fillBrush", "<hp:shadow", "<hp:drawText", "<hc:pt0", "<hp:sz", "<hp:pos",
             "<hp:outMargin", "<hp:shapeComment"]
    at = [rect.index(tag) for tag in order]
    assert at == sorted(at)
    assert 'textWrap="IN_FRONT_OF_TEXT"' in rect and 'treatAsChar="0"' in rect and 'vertOffset="500"' in rect
    assert "글상자 안" in rect and 'lastWidth="8000"' in rect


@FORMATS
def test_a_shape_that_is_treated_as_a_character_is_inline(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    it = new_shape("ellipse", "e", inline=True)
    it["pos"] = pos(textWrap="TOP_AND_BOTTOM")
    save(server, doc, with_shapes(doc, it))
    (back,) = shapes_of(check(path, hwp))
    assert back["inline"] is True and back["pos"]["textWrap"] == "TOP_AND_BOTTOM"


@FORMATS
def test_the_default_style_edits_and_line_end_points_survive(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    it = new_shape("rect", "r")
    it["shape"]["line"] = {"color": "#FF0000", "width": 100, "style": "DASH"}
    it["shape"]["fill"] = {"color": "#00FF00"}
    flat = new_shape("line", "l", width=0, height=3000)
    flat["shape"]["points"] = [[0, 0], [0, 3000]]
    nofill = new_shape("rect", "n")
    nofill["shape"].pop("fill")
    nofill["shape"]["line"] = None
    save(server, doc, with_shapes(doc, it, flat, nofill))
    a, b, c = shapes_of(check(path, hwp))
    assert a["shape"]["line"] == {"color": "#FF0000", "width": 100, "style": "DASH"}
    assert a["shape"]["fill"]["color"].upper() == "#00FF00"
    # [관찰] 한글 does not draw a line whose width or height is 0: a straight line gets a box of at least 1 (the end points stay)
    assert (b["width"], b["height"], b["shape"]["points"]) == (1, 3000, [[0, 0], [0, 3000]])
    assert "line" not in c["shape"] and "fill" not in c["shape"]


# -- refused values -----------------------------------------------------------------


@FORMATS
def test_bad_new_shapes_are_refused_and_leave_the_file_alone(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    before = path.read_bytes()

    def mutate(fn, kind="rect"):
        it = new_shape(kind, "x")
        fn(it)
        return it

    bad = [
        mutate(lambda i: i["shape"].update(type="polygon")),
        mutate(lambda i: i.update(width=0)),
        mutate(lambda i: i.update(height=10**9)),
        mutate(lambda i: i.update(width="8000")),
        mutate(lambda i: i["pos"].update(textWrap="TIGHT")),
        mutate(lambda i: i["pos"].update(vertRelTo="SKY")),
        mutate(lambda i: i["pos"].update(horzOffset=1.5)),
        mutate(lambda i: i["pos"].update(horzOffset=2**40)),
        mutate(lambda i: i["pos"].pop("textWrap")),
        mutate(lambda i: i.update(pos=None)),
        mutate(lambda i: i.update(inline="yes")),
        mutate(lambda i: i.update(outMargin=[1, 2, 3])),
        mutate(lambda i: i["shape"].update(line={"color": "red", "width": 33, "style": "SOLID"})),
        mutate(lambda i: i["shape"].update(line={"color": "#000000", "width": -1, "style": "SOLID"})),
        mutate(lambda i: i["shape"].update(line={"color": "#000000", "width": 33, "style": "WAVY"})),
        mutate(lambda i: i["shape"].update(fill={"color": "#GG0000"})),
        mutate(lambda i: i["shape"].update(fill={"gradient": {"colors": ["#000000"]}})),
        mutate(lambda i: i["shape"].update(radius=51)),
        mutate(lambda i: i["shape"].update(radius=-1)),
        mutate(lambda i: i["shape"].update(points=[[0, 0], [99999, 0]]), "line"),
        mutate(lambda i: i["shape"].update(text={"list": 0, "margin": [1, 2]}), "textbox"),
        mutate(lambda i: i.update(lists=[]), "textbox"),
        mutate(lambda i: i["shape"].update(text={"list": 0, "margin": [283] * 4}), "ellipse"),
        mutate(lambda i: i.update(lists=[{"tmp": "l", "paragraphs": [para("x", "p")]}]), "ellipse"),
    ]
    for it in bad:
        save(server, doc, with_shapes(doc, it), expect=400)
        assert path.read_bytes() == before


# -- known objects ---------------------------------------------------------------------


def saved_shapes(server, tmp_path, hwp, *kinds):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_shapes(doc, *[new_shape(k, f"s{i}") for i, k in enumerate(kinds)])
    saved = save(server, doc, model)
    return path, doc, known(model, saved["created"])


@FORMATS
def test_unchanged_known_shapes_and_pictures_save_byte_identical(server, tmp_path, hwp):
    path, doc, model = saved_shapes(server, tmp_path, hwp, "rect", "textbox", "line")
    data = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == data
    # reopened: the exported model saves back to the same bytes, with a picture in the document too
    path2 = make_file(tmp_path, hwp, "withpic", picture=True)
    doc2 = open_doc(server, path2)
    data2 = path2.read_bytes()
    save(server, doc2, copy.deepcopy(doc2["model"]))
    assert path2.read_bytes() == data2


@FORMATS
def test_wrap_position_and_inline_of_a_known_shape_change(server, tmp_path, hwp):
    path, doc, model = saved_shapes(server, tmp_path, hwp, "rect", "ellipse")
    before = check(path, hwp)
    a, b = shapes_of(model)
    a["pos"].update(textWrap="SQUARE", vertRelTo="PAGE", horzRelTo="PAPER", vertOffset=-250, horzOffset=3000,
                    vertAlign="CENTER", horzAlign="RIGHT", flowWithText=False, textFlow="LEFT_ONLY")
    a["outMargin"] = [100, 200, 300, 400]
    b["inline"] = True
    b["pos"]["textWrap"] = "TOP_AND_BOTTOM"
    save(server, doc, model)
    after = check(path, hwp)
    x, y = shapes_of(after)
    assert x["pos"] == a["pos"] | {} and x["outMargin"] == [100, 200, 300, 400]
    assert y["inline"] is True and y["pos"]["textWrap"] == "TOP_AND_BOTTOM"
    # nothing else moved
    ox, oy = shapes_of(before)
    assert {k: v for k, v in x.items() if k not in ("pos", "outMargin", "c")} == \
        {k: v for k, v in ox.items() if k not in ("pos", "outMargin", "c")}
    assert {k: v for k, v in y.items() if k not in ("pos", "inline", "c")} == \
        {k: v for k, v in oy.items() if k not in ("pos", "inline", "c")}
    assert {k: v for k, v in y["pos"].items() if k != "textWrap"} == {k: v for k, v in oy["pos"].items() if k != "textWrap"}
    # and back again to the original is a change too (the file now differs from the first one only by that)
    a["pos"].update(ox["pos"])
    a["outMargin"] = ox["outMargin"]
    save(server, doc, model)
    assert shapes_of(check(path, hwp))[0]["pos"] == ox["pos"]


@FORMATS
def test_wrap_modes_all_round_trip(server, tmp_path, hwp):
    path, doc, model = saved_shapes(server, tmp_path, hwp, "rect")
    (a,) = shapes_of(model)
    for wrap in ("SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT"):
        a["pos"]["textWrap"] = wrap
        save(server, doc, model)
        assert shapes_of(check(path, hwp))[0]["pos"]["textWrap"] == wrap


@FORMATS
def test_size_of_a_known_text_box_and_line_and_fill(server, tmp_path, hwp):
    path, doc, model = saved_shapes(server, tmp_path, hwp, "textbox")
    (box,) = shapes_of(model)
    box["width"], box["height"] = 12000, 2000
    box["shape"]["line"] = {"color": "#0000FF", "width": 70, "style": "DOT"}
    box["shape"]["fill"] = {"color": "#FFFF00"}
    save(server, doc, model)
    (back,) = shapes_of(check(path, hwp))
    assert (back["width"], back["height"]) == (12000, 2000)
    assert back["shape"]["line"] == {"color": "#0000FF", "width": 70, "style": "DOT"}
    assert back["shape"]["fill"]["color"].upper() == "#FFFF00"
    assert text_of(back) == "글상자 안|둘째"  # the text is untouched
    # the shape is scaled (the original size stays) and the text box follows its width
    if hwp:
        recs = load(path.read_bytes()).file.records("BodyText/Section0")
        i = next(k for k, r in enumerate(recs) if r.tag == R.TAG_SHAPE_COMPONENT)
        assert struct.unpack_from("<II", recs[i].data, 20) == (8000, 4000)
        assert struct.unpack_from("<II", recs[i].data, 28) == (12000, 2000)
        lh = next(r for r in recs[i:] if r.tag == R.TAG_LIST_HEADER)
        assert struct.unpack_from("<I", lh.data, 16)[0] == 12000
    else:
        with zipfile.ZipFile(path) as z:
            xml = z.read("Contents/section0.xml").decode()
        assert 'lastWidth="12000"' in xml and '<hp:orgSz width="8000" height="4000"/>' in xml
        assert '<hp:curSz width="12000" height="2000"/>' in xml
    # remove line and fill
    box["shape"]["line"] = None
    box["shape"]["fill"] = None
    save(server, doc, model)
    (back,) = shapes_of(check(path, hwp))
    assert "line" not in back["shape"] and "fill" not in back["shape"]
    # and a fill again where there was none
    box["shape"]["fill"] = {"color": "#123456"}
    box["shape"]["line"] = {"color": "#654321", "width": 33, "style": "SOLID"}
    save(server, doc, model)
    (back,) = shapes_of(check(path, hwp))
    assert back["shape"]["fill"]["color"].upper() == "#123456" and back["shape"]["line"]["color"].upper() == "#654321"


@FORMATS
def test_placement_of_a_known_picture_changes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, picture=True)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    assert pic["inline"] is True
    pic["inline"] = False
    pic["pos"].update(textWrap="SQUARE", vertOffset=1200, horzOffset=-300, horzRelTo="PARA", textFlow="LARGEST_ONLY")
    pic["width"], pic["height"] = pic["width"] * 2, pic["height"] * 2
    save(server, doc, model)
    (back,) = pictures_of(check(path, hwp))
    assert back["inline"] is False and back["pos"] == pic["pos"]
    assert (back["width"], back["height"]) == (pic["width"], pic["height"])
    # unchanged afterwards
    data = path.read_bytes()
    save(server, doc, known(model, {}))
    assert path.read_bytes() == data


@FORMATS
def test_bad_changes_to_known_objects_are_refused(server, tmp_path, hwp):
    path, doc, model = saved_shapes(server, tmp_path, hwp, "rect")
    before = path.read_bytes()
    bad = [lambda a: a["pos"].update(textWrap="TIGHT"), lambda a: a["pos"].update(vertAlign="MIDDLE"),
           lambda a: a["pos"].update(horzOffset=2**31), lambda a: a["pos"].update(flowWithText="no"),
           lambda a: a.update(inline=1), lambda a: a.update(width=-5), lambda a: a.update(height=2**30),
           lambda a: a.update(outMargin=[0, 0, 0, -1]), lambda a: a.update(outMargin=[0, 0, 0, 1 << 20]),
           lambda a: a["shape"].update(line={"color": "#12", "width": 33, "style": "SOLID"}),
           lambda a: a["shape"].update(line={"color": "#000000", "width": 10**7, "style": "SOLID"}),
           lambda a: a["shape"].update(fill={"color": 5})]
    for fn in bad:
        m = copy.deepcopy(model)
        fn(shapes_of(m)[0])
        save(server, doc, m, expect=400)
        assert path.read_bytes() == before


def test_hwpx_with_shapes_is_converted_to_hwp(server, tmp_path):
    """An HWPX document with new shapes saved under a .hwp name goes through the library's HWPX -> HWP 5.0
    converter, which writes drawing objects and text boxes: the shapes come back from the converted file."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = with_shapes(doc, new_shape("rect", "r"), new_shape("ellipse", "e"), new_shape("line", "l"),
                        new_shape("textbox", "t"))
    target = tmp_path / "converted.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(target)})
    assert status == 200, saved
    back = shapes_of(check(target, True))
    assert [s["shape"]["type"] for s in back] == ["rect", "ellipse", "line", "rect"]
    assert [(s["width"], s["height"]) for s in back] == [(8000, 4000)] * 4
    assert text_of(back[3]) == "글상자 안|둘째"


# -- real 한글 files --------------------------------------------------------------------

REAL = [("hwplib/basic_글상자.hwp", True), ("hwplib/basic_선-사각형-타원.hwp", True)]


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("name", [n for n, _ in REAL])
def test_real_files_save_identically_and_take_placement_and_style_edits(server, tmp_path, name):
    src = Path(SAMPLES) / name
    path = tmp_path / "real.hwp"
    path.write_bytes(src.read_bytes())
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    shapes = [s for s in shapes_of(model) if s["shape"]["type"] in ("rect", "ellipse", "line")]
    assert shapes
    save(server, doc, copy.deepcopy(model))  # the container is rewritten once; its records are what must not move
    before = path.read_bytes()
    save(server, doc, copy.deepcopy(model))
    assert path.read_bytes() == before
    assert shapes_of(check(path, True)) == shapes_of(doc["model"])
    first = shapes[0]
    first["pos"].update(textWrap="SQUARE", horzOffset=first["pos"]["horzOffset"] + 1000)
    first["shape"]["line"] = {"color": "#FF0000", "width": 66, "style": "DASH"}
    save(server, doc, model)
    back = check(path, True)
    got = [s for s in shapes_of(back) if s["shape"]["type"] in ("rect", "ellipse", "line")]
    assert got[0]["pos"]["textWrap"] == "SQUARE" and got[0]["pos"]["horzOffset"] == first["pos"]["horzOffset"]
    assert got[0]["shape"]["line"] == {"color": "#FF0000", "width": 66, "style": "DASH"}
    # the others are as they were
    old = [s for s in shapes_of(doc["model"]) if s["shape"]["type"] in ("rect", "ellipse", "line")]
    assert [s["pos"] for s in got[1:]] == [s["pos"] for s in old[1:]]
    assert [s["shape"].get("line") for s in got[1:]] == [s["shape"].get("line") for s in old[1:]]


def test_straight_lines_never_get_a_zero_box_in_hwpx(server, tmp_path):
    """[관찰] 한글 does not draw a HWPX line whose sz, orgSz or curSz width or height is 0 (the 원고지 grid lines)."""
    import zipfile
    import re

    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    horizontal = new_shape("line", "h", width=8000, height=0)
    horizontal["shape"]["points"] = [[0, 0], [8000, 0]]
    vertical = new_shape("line", "v", width=0, height=3000)
    vertical["shape"]["points"] = [[0, 0], [0, 3000]]
    save(server, doc, with_shapes(doc, horizontal, vertical))
    with zipfile.ZipFile(path) as z:
        xml = "".join(z.read(n).decode("utf-8") for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n))
    boxes = re.findall(r'<hp:(?:sz|orgSz|curSz) width="(\d+)"[^>]*? height="(\d+)"', xml)
    lines = re.findall(r"<hp:line .*?</hp:line>", xml, re.S)
    assert len(lines) == 2
    for line in lines:
        for w, h in re.findall(r'<hp:(?:sz|orgSz|curSz) width="(\d+)"[^>]*?height="(\d+)"', line):
            assert int(w) >= 1 and int(h) >= 1, line[:200]
    assert boxes
    # the end points keep the real direction
    assert 'x="8000" y="0"' in lines[0] and 'x="0" y="3000"' in lines[1]


@pytest.mark.skipif(not os.environ.get("OPENDOCS_HWP_SAMPLES"), reason="OPENDOCS_HWP_SAMPLES is not set")
def test_hwp_to_hwpx_gives_zero_extent_lines_a_box_of_one():
    """[관찰] 한글 does not draw a HWPX line with a width or height of 0."""
    import io
    import re
    import struct
    import zipfile

    from opendocs_hwp.hwp5 import records as R
    from opendocs_hwp.hwp5.document import HwpFile

    f = HwpFile.open(Path(os.environ["OPENDOCS_HWP_SAMPLES"], "hwplib", "basic_선-사각형-타원.hwp"))
    lines = 0
    for rec in f.records("BodyText/Section0"):
        if rec.tag == R.TAG_SHAPE_COMPONENT and rec.data[:4] == b"nil$":  # a line, first record of its object
            d = bytearray(rec.data)
            struct.pack_into("<IIII", d, 20, 0, 0, 0, 0)  # orgSz and curSz
            rec.data = bytes(d)
            lines += 1
        elif rec.tag == R.TAG_CTRL_HEADER and rec.data[:4] == b" osg" and len(rec.data) >= 28:
            d = bytearray(rec.data)
            struct.pack_into("<II", d, 20, 0, 0)  # the box of the object
            rec.data = bytes(d)
    f.mark_dirty("BodyText/Section0")
    assert lines
    z = zipfile.ZipFile(io.BytesIO(HwpFile.open(f.to_bytes()).to_hwpx()))
    xml = "".join(z.read(n).decode("utf-8") for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n))
    found = re.findall(r"<hp:line .*?</hp:line>", xml, re.S)
    assert found
    for line in found:
        sizes = re.findall(r'<hp:(?:sz|orgSz|curSz) width="(\d+)"[^>]*?height="(\d+)"', line)
        assert len(sizes) == 3 and all(int(w) >= 1 and int(h) >= 1 for w, h in sizes), sizes
