"""Objects, round 2 (server side): picture crop, rotation and flip of pictures and shapes, captions on pictures,
shapes and tables, z-order, and objects made inside cells, headers and text boxes; HWPX and HWP 5.0, HWPX → .hwp.
The browser side is in test_editor_objects2_e2e.py."""

from __future__ import annotations

import copy
import math
import struct
import threading
import zipfile

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R

from test_editor_objects import new_shape, pos, shapes_of, with_shapes
from test_editor_pictures import FORMATS, check, make_file, new_picture, pictures_of, upload
from test_editor_server import request
from test_editor_tables import known, open_doc, para, save, tables_of
from test_hwp5_writer import png


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def host_with(doc: dict, *items: dict, at: int = 1) -> dict:
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = list(items)
    model["sections"][0]["paragraphs"].insert(at, host)
    return model


def picture_doc(server, tmp_path, hwp, name="p"):
    path = make_file(tmp_path, hwp, name, picture=True)
    return path, open_doc(server, path)


def caption_list(label: str, tmp: str = "cap", numtype: str = "PICTURE") -> dict:
    auto = {"tmp": tmp + "n", "cs": 0, "kind": "autoNum", "numType": numtype, "number": 1,
            "format": "DIGIT", "prefix": "", "suffix": "", "sup": False}
    return {"tmp": tmp + "l", "caption": True, "vAlign": "TOP",
            "paragraphs": [{**para(tmp=tmp + "p"), "items": [{"t": label + " ", "cs": 0}, auto, {"t": " 설명", "cs": 0}]}]}


def with_caption(it: dict, side="BOTTOM", width=8504, gap=850, label="그림", tmp="cap", numtype="PICTURE") -> dict:
    it = copy.deepcopy(it)
    lists = it.setdefault("lists", [])
    it["caption"] = {"side": side, "width": width, "gap": gap, "list": len(lists)}
    lists.append(caption_list(label, tmp, numtype))
    return it


def caption_text(it: dict) -> str:
    lst = it["lists"][it["caption"]["list"]]
    return "|".join("".join(i.get("t", "") if "t" in i else "#" for i in p["items"]) for p in lst["paragraphs"])


# -- rotation and flip --------------------------------------------------------------------------


def box_of(w, h, angle):
    th = math.radians(angle)
    return round(w * abs(math.cos(th)) + h * abs(math.sin(th))), round(w * abs(math.sin(th)) + h * abs(math.cos(th)))


@FORMATS
def test_rotating_and_flipping_a_known_picture(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    before = path.read_bytes()
    save(server, doc, copy.deepcopy(doc["model"]))
    assert path.read_bytes() == before  # nothing changed: byte for byte
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    cw, ch = pic["cur"]
    assert (pic["angle"], pic["flipH"], pic["flipV"]) == (0, False, False) and (cw, ch) == (pic["width"], pic["height"])
    pic.update(angle=30, flipH=True, width=box_of(cw, ch, 30)[0], height=box_of(cw, ch, 30)[1])
    save(server, doc, model)
    (back,) = pictures_of(check(path, hwp))
    assert (back["angle"], back["flipH"], back["flipV"]) == (30, True, False)
    assert back["cur"] == [cw, ch] and (back["width"], back["height"]) == box_of(cw, ch, 30)
    # the matrix turns the picture about the middle of the bounding box: the middle of the picture stays there
    m = back["m"]
    ox, oy = back["orig"]
    mid = (m[0] * ox / 2 + m[1] * oy / 2 + m[2], m[3] * ox / 2 + m[4] * oy / 2 + m[5])
    assert mid == pytest.approx((back["width"] / 2, back["height"] / 2), abs=2)
    # saving the same model again changes nothing; turning back restores the matrix of an unrotated picture
    again = path.read_bytes()
    save(server, doc, known(model, {}))
    assert path.read_bytes() == again
    model = copy.deepcopy(load(path.read_bytes()).export())
    (pic,) = pictures_of(model)
    pic.update(angle=0, flipH=False, width=cw, height=ch)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    pic.update(angle=0, flipH=False, width=cw, height=ch)
    save(server, doc, model)
    (back,) = pictures_of(check(path, hwp))
    assert (back["angle"], back["flipH"], (back["width"], back["height"])) == (0, False, (cw, ch))
    assert back["m"] == pytest.approx([1, 0, 0, 0, 1, 0], abs=1e-3)


@FORMATS
def test_rotation_values_are_checked(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    data = path.read_bytes()
    for patch in ({"angle": 400}, {"angle": -5}, {"angle": 1.5}, {"angle": "9"}, {"flipH": 1}):
        model = copy.deepcopy(doc["model"])
        (pic,) = pictures_of(model)
        pic.update(patch)
        save(server, doc, model, expect=400)
        assert path.read_bytes() == data
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    pic.update(angle=90, width=pic["width"] + 100)  # turning and resizing in one step is not allowed
    save(server, doc, model, expect=400)
    assert path.read_bytes() == data


@FORMATS
def test_a_new_rotated_shape_and_picture(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    status, info = upload(server, doc["id"], png(40, 20))[0], upload(server, doc["id"], png(40, 20))[1]
    w, h = 3000, 1500
    bw, bh = box_of(w, h, 90)
    pic = new_picture(info["id"], bw, bh, "pic")
    pic.update(angle=90, flipV=True, cur=[w, h])
    rect = new_shape("rect", "r", width=bw, height=bh)
    rect.update(angle=90, cur=[8000, 4000])
    save(server, doc, host_with(doc, pic, rect))
    back = check(path, hwp)
    (p,) = pictures_of(back)
    (r,) = shapes_of(back)
    assert (p["angle"], p["flipV"], p["cur"], (p["width"], p["height"])) == (90, True, [w, h], (bw, bh))
    assert (r["angle"], r["cur"], (r["width"], r["height"])) == (90, [8000, 4000], (4000, 8000))
    # a unit square corner of the rotated rectangle lands inside its bounding box
    x, y = (r["shape"]["m"][0] * 0 + r["shape"]["m"][2], r["shape"]["m"][5])
    assert -2 <= x <= 4002 and -2 <= y <= 8002


def test_hwp5_rotation_fields(server, tmp_path):
    path, doc = picture_doc(server, tmp_path, True)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    cw, ch = pic["cur"]
    pic.update(angle=45, flipH=True, flipV=True, width=box_of(cw, ch, 45)[0], height=box_of(cw, ch, 45)[1])
    save(server, doc, model)
    recs = load(path.read_bytes()).file.records("BodyText/Section0")
    i = next(k for k, r in enumerate(recs) if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b" osg")
    comp = next(r for r in recs[i:] if r.tag == R.TAG_SHAPE_COMPONENT)
    attr, angle, cx, cy = struct.unpack_from("<Ihii", comp.data, 8 + 28)
    assert attr & 3 == 3 and angle == 45 and (cx, cy) == (cw // 2, ch // 2)
    assert struct.unpack_from("<II", recs[i].data, 16) == box_of(cw, ch, 45)


def test_hwpx_rotation_elements(server, tmp_path):
    path, doc = picture_doc(server, tmp_path, False)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    cw, ch = pic["cur"]
    pic.update(angle=90, flipV=True, width=ch, height=cw)
    save(server, doc, model)
    xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode()
    assert '<hp:flip horizontal="0" vertical="1"/>' in xml
    assert f'<hp:rotationInfo angle="90" centerX="{cw // 2}" centerY="{ch // 2}"' in xml
    assert f'<hp:sz width="{ch}" widthRelTo="ABSOLUTE" height="{cw}"' in xml
    assert f'<hp:curSz width="{cw}" height="{ch}"/>' in xml  # the size before rotation stays


# -- crop -----------------------------------------------------------------------------------------


@FORMATS
def test_cropping_a_picture(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    dw, dh = pic["imgDim"]
    assert pic["crop"] == [0, 0, dw, dh]
    # take the left quarter and the bottom fifth away; the object shrinks by the same share (the scale stays)
    left, bottom = dw // 4, dh // 5
    sx = pic["width"] / dw
    sy = pic["height"] / dh
    pic["crop"] = [left, 0, dw, dh - bottom]
    pic["width"] = round((dw - left) * sx)
    pic["height"] = round((dh - bottom) * sy)
    save(server, doc, model)
    (back,) = pictures_of(check(path, hwp))
    assert back["crop"] == [left, 0, dw, dh - bottom] and back["imgDim"] == [dw, dh]
    assert (back["width"], back["height"]) == (pic["width"], pic["height"])
    data = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == data


@FORMATS
def test_bad_crops_are_refused(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    data = path.read_bytes()
    dw, dh = pictures_of(doc["model"])[0]["imgDim"]
    for crop in ([10, 0, 10, dh], [0, 0, dw + 1, dh], [-1, 0, dw, dh], [0, 0, dw], [0, 0, dw, dh, 1], [0.5, 0, dw, dh],
                 [0, 5, dw, 5]):
        model = copy.deepcopy(doc["model"])
        (pic,) = pictures_of(model)
        pic["crop"] = crop
        save(server, doc, model, expect=400)
        assert path.read_bytes() == data


def test_hwp5_crop_fields_are_those_of_the_picture_record(server, tmp_path):
    path, doc = picture_doc(server, tmp_path, True)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    dw, dh = pic["imgDim"]
    pic["crop"] = [100, 200, dw - 300, dh - 400]
    save(server, doc, model)
    recs = load(path.read_bytes()).file.records("BodyText/Section0")
    rec = next(r for r in recs if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE)
    assert struct.unpack_from("<4i", rec.data, 44) == (100, 200, dw - 300, dh - 400)
    assert struct.unpack_from("<II", rec.data, len(rec.data) - 8) == (dw, dh)


def test_hwpx_crop_is_img_clip(server, tmp_path):
    path, doc = picture_doc(server, tmp_path, False)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    dw, dh = pic["imgDim"]
    pic["crop"] = [0, 100, dw - 50, dh]
    save(server, doc, model)
    xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode()
    assert f'<hp:imgClip left="0" right="{dw - 50}" top="100" bottom="{dh}"/>' in xml


# -- z-order ----------------------------------------------------------------------------------------


@FORMATS
def test_z_order_is_written_only_when_set(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    a, b = new_shape("rect", "a"), new_shape("ellipse", "b")
    model = host_with(doc, a, b)
    saved = save(server, doc, model)
    z = {s["shape"]["type"]: s["zOrder"] for s in shapes_of(check(path, hwp))}
    model = known(model, saved["created"])
    data = path.read_bytes()
    save(server, doc, model)  # the provisional zOrder (0) of both is not written
    assert path.read_bytes() == data
    ra, rb = shapes_of(model)
    ra["zOrder"], ra["zSet"] = max(z.values()) + 5, True
    save(server, doc, model)
    got = {s["shape"]["type"]: s["zOrder"] for s in shapes_of(check(path, hwp))}
    assert got["rect"] == max(z.values()) + 5 and got["ellipse"] == z["ellipse"]
    ra["zOrder"] = -3
    save(server, doc, model, expect=400)


# -- captions ---------------------------------------------------------------------------------------


@FORMATS
def test_a_caption_on_a_known_picture_can_be_added_changed_and_removed(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    pic2 = with_caption(pic, "BOTTOM", 8504, 850)
    model["sections"][0]["paragraphs"] = [
        {**p, "items": [pic2 if it is pic else it for it in p["items"]]} for p in model["sections"][0]["paragraphs"]]
    saved = save(server, doc, model)
    assert {"capl", "capp", "capn"} <= set(saved["created"])
    (back,) = pictures_of(check(path, hwp))
    assert back["caption"]["side"] == "BOTTOM" and back["caption"]["gap"] == 850
    assert caption_text(back) == "그림 #| 설명".replace("|", "", 1) or caption_text(back).startswith("그림 ")
    assert any(i.get("kind") == "autoNum" and i["numType"] == "PICTURE" for i in back["lists"][0]["paragraphs"][0]["items"])
    # the same model again: nothing to write
    model = copy.deepcopy(load(path.read_bytes()).export())
    data = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, copy.deepcopy(doc["model"]))
    assert path.read_bytes() == data
    # change side, gap and the text of the caption
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    pic["caption"].update(side="LEFT", gap=300, width=5000)
    pic["lists"][0]["paragraphs"][0]["items"][-1] = {"t": " 바뀐 설명", "cs": 0}
    save(server, doc, model)
    (back,) = pictures_of(check(path, hwp))
    assert (back["caption"]["side"], back["caption"]["gap"], back["caption"]["width"]) == ("LEFT", 300, 5000)
    assert caption_text(back).endswith(" 바뀐 설명")
    # remove it
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    del pic["caption"]
    pic["lists"] = []
    save(server, doc, model)
    (back,) = pictures_of(check(path, hwp))
    assert "caption" not in back and not back.get("lists")


@FORMATS
@pytest.mark.parametrize("side", ["TOP", "BOTTOM", "LEFT", "RIGHT"])
def test_captions_on_a_new_picture_shape_and_table(server, tmp_path, hwp, side):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    info = upload(server, doc["id"], png(40, 20))[1]
    pic = with_caption(new_picture(info["id"], 3000, 1500, "pic"), side, 5000, 400, "그림", "c1")
    rect = with_caption(new_shape("rect", "r"), side, 5000, 400, "그림", "c2")
    box = with_caption(new_shape("textbox", "t"), side, 5000, 400, "그림", "c3")
    table = {"tmp": "tb", "cs": 0, "kind": "table", "rows": 1, "cols": 1, "width": 8000, "height": 1000, "inline": False,
             "pos": pos(textWrap="TOP_AND_BOTTOM", vertRelTo="PARA", horzRelTo="COLUMN"), "outMargin": [283] * 4,
             "inMargin": [510, 510, 141, 141], "borderFill": 1, "pageBreak": "CELL", "repeatHeader": False,
             "lists": [{"tmp": "cell", "row": 0, "col": 0, "rowSpan": 1, "colSpan": 1, "width": 8000, "height": 1000,
                        "margin": None, "borderFill": 1, "vAlign": "CENTER", "header": False,
                        "paragraphs": [para("셀", "cellp")]}]}
    table = with_caption(table, side, 5000, 400, "표", "c4", "TABLE")
    # a caption comes after the cells in the model
    save(server, doc, host_with(doc, pic, rect, box, table))
    back = check(path, hwp)
    capped = [it for it in tables_of(back) if "caption" in it]
    assert len(capped) == 1
    for it in (*pictures_of(back), *shapes_of(back), *capped):
        assert it["caption"]["side"] == side and it["caption"]["width"] == 5000 and it["caption"]["gap"] == 400
        assert it["lists"][it["caption"]["list"]].get("caption")
    (t,) = capped
    assert [c["row"] for c in t["lists"] if not c.get("caption")] == [0]
    assert any(i.get("numType") == "TABLE" for p in t["lists"][t["caption"]["list"]]["paragraphs"] for i in p["items"]
               if "numType" in i)


@FORMATS
def test_bad_captions_are_refused(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    data = path.read_bytes()
    for cap in ({"side": "MIDDLE", "width": 1, "gap": 1}, {"side": "TOP", "width": -1, "gap": 1},
                {"side": "TOP", "width": 1, "gap": 70000}, {"side": "TOP", "width": 1, "gap": 1, "list": 5}, "x"):
        model = copy.deepcopy(doc["model"])
        (pic,) = pictures_of(model)
        pic2 = with_caption(pic)
        pic2["caption"] = {**pic2["caption"], **cap} if isinstance(cap, dict) else cap
        model["sections"][0]["paragraphs"] = [
            {**p, "items": [pic2 if it is pic else it for it in p["items"]]} for p in model["sections"][0]["paragraphs"]]
        save(server, doc, model, expect=400)
        assert path.read_bytes() == data


# -- objects in cells, headers and text boxes ---------------------------------------------------------


def cell_of(model: dict) -> dict:
    (t,) = tables_of(model)
    return next(c for c in t["lists"] if not c.get("caption"))


@FORMATS
def test_pictures_and_shapes_inside_a_cell_and_a_text_box(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    info = upload(server, doc["id"], png(40, 20))[1]
    model = copy.deepcopy(doc["model"])
    cell = cell_of(model)
    cell["paragraphs"][0]["items"] += [new_picture(info["id"], 3000, 1500, "cp"), new_shape("ellipse", "ce", width=2000, height=1000)]
    cell["paragraphs"][0]["items"][-1]["pos"] = pos(vertRelTo="PARA", horzRelTo="COLUMN")
    box = new_shape("textbox", "tb")
    inner = new_shape("rect", "ir", width=1500, height=800)
    inner["pos"] = pos(vertRelTo="PARA", horzRelTo="COLUMN")
    inner_pic = new_picture(info["id"], 1000, 500, "ip")
    box["lists"][0]["paragraphs"][0]["items"] += [inner, inner_pic]
    model["sections"][0]["paragraphs"].insert(1, {**para(tmp="host"), "items": [box]})
    saved = save(server, doc, model)
    assert {"cp", "ce", "tb", "ir", "ip"} <= set(saved["created"])
    back = check(path, hwp)
    got = {it["kind"] + str(it["width"]): it for c in [cell_of(back)] for p in c["paragraphs"] for it in p["items"]
           if it.get("kind") in ("picture", "shape")}
    assert set(got) == {"picture3000", "shape2000"} and got["shape2000"]["shape"]["type"] == "ellipse"
    (text_box,) = [s for s in shapes_of(back) if s.get("lists")]
    items = text_box["lists"][0]["paragraphs"][0]["items"]
    assert [it["kind"] for it in items if it.get("kind")] == ["shape", "picture"]
    data = path.read_bytes()
    save(server, doc, known(model, saved["created"]))
    assert path.read_bytes() == data


@FORMATS
def test_a_picture_and_a_shape_inside_a_header(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    info = upload(server, doc["id"], png(40, 20))[1]
    model = copy.deepcopy(doc["model"])
    first = model["sections"][0]["paragraphs"][0]
    header = {"tmp": "hd", "cs": 0, "kind": "header", "apply": "BOTH",
              "lists": [{"tmp": "hl", "vAlign": "TOP", "width": 42000, "height": 4000,
                         "paragraphs": [{**para("머리말", "hp"), "items": [
                             {"t": "머리말", "cs": 0}, new_picture(info["id"], 2000, 1000, "hpic"),
                             {**new_shape("rect", "hr", width=1200, height=600), "pos": pos(vertRelTo="PARA", horzRelTo="COLUMN")}]}]}]}
    first["items"].append(header)
    saved = save(server, doc, model)
    assert {"hd", "hpic", "hr"} <= set(saved["created"])
    back = check(path, hwp)
    found = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "header":
                    found.extend(i["kind"] for i in it["lists"][0]["paragraphs"][0]["items"] if i.get("kind"))
                for lst in it.get("lists", ()):
                    walk(lst["paragraphs"])

    walk(back["sections"][0]["paragraphs"])
    assert found == ["picture", "shape"]


# -- HWPX → .hwp ---------------------------------------------------------------------------------------


def test_hwpx_objects_with_captions_rotation_and_crop_convert_to_hwp(server, tmp_path):
    path, doc = picture_doc(server, tmp_path, False)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    cw, ch = pic["cur"]
    dw, dh = pic["imgDim"]
    pic2 = with_caption(pic, "TOP", 6000, 500)
    pic2.update(angle=60, flipH=True, width=box_of(cw, ch, 60)[0], height=box_of(cw, ch, 60)[1],
                crop=[dw // 10, 0, dw, dh], zOrder=9, zSet=True)
    model["sections"][0]["paragraphs"] = [
        {**p, "items": [pic2 if it is pic else it for it in p["items"]]} for p in model["sections"][0]["paragraphs"]]
    out = tmp_path / "out.hwp"
    status, converted, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200 and out.exists(), converted
    back = check(out, True)
    (p,) = pictures_of(back)
    assert (p["angle"], p["flipH"]) == (60, True) and p["crop"][0] == dw // 10 and p["zOrder"] == 9
    assert p["caption"]["side"] == "TOP" and p["caption"]["width"] == 6000


@FORMATS
def test_a_new_polygon(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    poly = new_shape("line", "pg")
    pts = [[0, 4000], [4000, 0], [8000, 4000], [4000, 3000]]
    poly["shape"] = {"type": "polygon", "orig": [8000, 4000], "m": [1, 0, 0, 0, 1, 0], "points": pts,
                     "fill": {"color": "#FFFF00"}, "line": {"color": "#000000", "width": 33, "style": "SOLID"}}
    save(server, doc, host_with(doc, poly))
    back = check(path, hwp)
    (s,) = shapes_of(back)
    assert s["shape"]["type"] == "polygon" and len(s["shape"]["points"]) >= 4
    # fewer than 3 points, or points outside the box, are refused
    for bad in ([[0, 0], [1, 1]], [[0, 0], [1, 1], [99999, 5]]):
        poly["shape"]["points"] = bad
        status = request(server, "POST", "/save", {"id": doc["id"], "model": host_with(doc, poly)})[0]
        assert status >= 400


def test_a_captioned_new_shape_has_bit_29_in_the_hwp_common_attribute(server, tmp_path):
    """[관찰] every captioned object 한글 saved has bit 29 set in its CTRL_HEADER attribute, none without a caption has (the
    viewer refused rebuilt captioned tables that lacked it [관찰: 한글 뷰어])."""
    from opendocs_hwp.hwp5.document import HwpFile

    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    plain = new_shape("rect", "r1")
    capt = with_caption(new_shape("rect", "r2"), "BOTTOM", 8504, 850, "그림", "c2")
    save(server, doc, with_shapes(doc, plain, capt))
    bits = []
    for rec in HwpFile.open(path).records("BodyText/Section0"):
        if rec.tag == R.TAG_CTRL_HEADER and rec.data[:4] == b" osg":
            bits.append(bool(struct.unpack_from("<I", rec.data, 4)[0] >> 29 & 1))
    assert sorted(bits) == [False, True]
