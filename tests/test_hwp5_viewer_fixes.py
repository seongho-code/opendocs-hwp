"""HWP 5.0 encodings the Hancom viewer proved wrong (docs/editor-notes.md, "한글 뷰어로 확인한 HWP 5.0 인코딩")."""

from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert

from test_editor_objects import new_shape, with_shapes
from test_editor_objects2 import host_with, server, with_caption  # noqa: F401
from test_editor_pictures import new_picture, upload
from test_editor_server import request
from test_editor_tables import make_file, open_doc, save
from test_hwp5_writer import png

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def section_records(path):
    return load(path.read_bytes()).file.records("BodyText/Section0")


def pictures(model: dict) -> list[dict]:
    return [i for s in model["sections"] for para in s["paragraphs"] for i in para["items"] if i.get("kind") == "picture"]


# -- 1. 바탕쪽 ----------------------------------------------------------------------------------------------


@pytest.mark.skipif(not SAMPLES, reason="needs the hwplib samples")
def test_sample_master_page_bits_name_the_type():
    path = Path(SAMPLES, "hwplib", "basic_바탕쪽.hwp")
    f = HwpFile.open(str(path))
    secd = next(r for r in f.sections[0].records if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"dces")
    assert struct.unpack_from("<I", secd.data, 4)[0] >> 29 == 0b001  # BOTH only
    model = load(path.read_bytes()).export()
    assert [m["type"] for m in model["sections"][0]["masterPages"]] == ["BOTH"]


@pytest.mark.skipif(not SAMPLES, reason="needs the hwplib samples")
def test_sample_with_two_master_pages_reads_both_and_odd():
    data = Path(SAMPLES, "hwplib", "basic_etc.hwp").read_bytes()
    model = load(data).export()
    assert [m["type"] for m in model["sections"][0]["masterPages"]] == ["BOTH", "ODD"]  # bits 29 and 31
    back = load(convert(data)).export()
    assert [m["type"] for m in back["sections"][0]["masterPages"]] == ["BOTH", "ODD"]


# -- 2. SHAPE_COMPONENT bit 24 -------------------------------------------------------------------------------


def test_a_new_text_box_sets_bit_24_and_a_33_byte_list_header(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_shapes(doc, new_shape("textbox", "t"), new_shape("rect", "r")))
    recs = section_records(path)
    flags = []
    for k, r in enumerate(recs):
        if r.tag != R.TAG_SHAPE_COMPONENT:
            continue
        has_list = recs[k + 1].tag == R.TAG_LIST_HEADER
        (attr,) = struct.unpack_from("<I", r.data, 36)  # ids 8, x y 8, level+index 4, org 8, cur 8
        flags.append((has_list, bool(attr & 0x1000000)))
        if has_list:
            assert len(recs[k + 1].data) == 33
    assert sorted(flags) == [(False, False), (True, True)]


# -- 3. picture contrast first, then brightness ----------------------------------------------------------------


def test_picture_info_is_contrast_then_brightness(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(40, 20))
    save(server, doc, host_with(doc, {**new_picture(info["id"], 3000, 1500), "bright": -30, "contrast": 40}))
    rec = next(r for r in section_records(path) if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE)
    assert struct.unpack_from("<bb", rec.data, 68) == (40, -30)  # contrast, brightness [관찰: 한글 viewer]
    (p,) = pictures(load(path.read_bytes()).export())
    assert (p["bright"], p["contrast"]) == (-30, 40)
    (q,) = pictures(load(convert(path.read_bytes())).export())  # and through HWPX
    assert (q["bright"], q["contrast"]) == (-30, 40)


# -- 5. caption flag: bit 29 of the object's common attribute --------------------------------------------------


def gso_attrs(path):
    return [struct.unpack_from("<I", r.data, 4)[0] for r in section_records(path)
            if r.tag == R.TAG_CTRL_HEADER and r.data[:4] in (b" osg", b" lbt")]


def test_caption_sets_and_removal_clears_bit_29(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(40, 20))
    pic = with_caption(new_picture(info["id"], 3000, 1500, "p1"), "BOTTOM", 5000, 400, "그림", "c1")
    plain = new_picture(info["id"], 3000, 1500, "p2")
    saved = save(server, doc, host_with(doc, pic, plain))
    attrs = gso_attrs(path)
    assert sum(bool(a >> 29 & 1) for a in attrs) == 1 and len(attrs) >= 2
    # removing the caption clears the bit again
    status, value, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200
    model = value["model"]
    for s in model["sections"]:
        for para in s["paragraphs"]:
            for it in para["items"]:
                if it.get("kind") == "picture" and it.get("caption"):
                    del it["caption"]
                    it["lists"] = [lst for lst in it.get("lists", []) if not lst.get("caption")]
    save(server, doc, model)
    assert not any(a >> 29 & 1 for a in gso_attrs(path))


@pytest.mark.skipif(not SAMPLES, reason="needs the hwplib samples")
def test_samples_with_a_caption_have_bit_29_and_those_without_do_not():
    seen = {True: 0, False: 0}
    for name in ("basic_글상자.hwp", "basic_표.hwp"):
        recs = HwpFile.open(str(Path(SAMPLES, "hwplib", name))).sections[0].records
        for i, r in enumerate(recs):
            if r.tag == R.TAG_CTRL_HEADER and r.data[:4] in (b" osg", b" lbt"):
                caption = recs[i + 1].tag == R.TAG_LIST_HEADER and recs[i + 1].level == r.level + 1
                assert bool(struct.unpack_from("<I", r.data, 4)[0] >> 29 & 1) == caption
                seen[caption] += 1
    assert seen[True] >= 2


# -- 4. change tracking: no FileHeader bit 14 -----------------------------------------------------------------


@pytest.mark.skipif(not SAMPLES, reason="needs the hwpxlib samples")
def test_converted_change_tracking_does_not_set_header_bit_14():
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    hwp = hwpx_to_hwp(Path(SAMPLES, "hwpxlib", "reader_writer_ChangeTrack.hwpx").read_bytes())
    f = HwpFile.open(hwp)
    assert struct.unpack_from("<I", f.cfb.read("FileHeader"), 36)[0] & 0x4000 == 0
