"""Numbering and bullet definitions made and edited in the editor (server side, both formats): app/numbering.py and the
`_add_definitions` of the two adapters. New multi-level numberings, edited existing ones, custom / picture / checkbox
bullets, refused values, unchanged files staying byte-identical and the conversions between the formats. The browser
side is in test_editor_numbering_e2e.py."""

from __future__ import annotations

import copy
import io
import struct
import threading
import zipfile

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_pictures import upload
from test_editor_server import request, sample_doc
from test_hwp5_writer import png


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def open_sample(server, tmp_path, hwp, name="n"):
    path = tmp_path / (f"{name}.hwp" if hwp else f"{name}.hwpx")
    doc = sample_doc()
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    _, opened, _ = request(server, "POST", "/api/open", {"path": str(path)})
    return path, opened, copy.deepcopy(opened["model"])


def save(server, doc, model, expect=200):
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == expect, saved
    return saved


def check(path, hwp):
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def level(k, fmt, num_format="DIGIT", **kw):
    return {"level": k, "start": 1, "align": "LEFT", "numFormat": num_format, "format": fmt, "textOffset": 50,
            "textOffsetPercent": True, "charShape": None, **kw}


def chapter_numbering(new_id):
    """제^1장 / ^1.^2 / (^3) ..."""
    levels = [level(1, "제^1장", "DIGIT", align="CENTER", widthAdjust=300, useInstWidth=False, autoIndent=False),
              level(2, "^1.^2", "DIGIT", textOffset=200, textOffsetPercent=False),
              level(3, "(^3)", "HANGUL_SYLLABLE", start=3),
              *[level(k, f"^{k}", "CIRCLED_DIGIT") for k in range(4, 8)]]
    return {"id": new_id, "start": 1, "levels": levels}


@FORMATS
def test_new_multi_level_numbering(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp)
    n = len(model["numberings"])
    model["numberings"][str(n + 1)] = chapter_numbering(n + 1)
    # a character shape made for the number (the client derives one from shape 0)
    model["charShapes"].append(dict(model["charShapes"][0], id=len(model["charShapes"]), base=0, size=1400, bold=True, color="#ff0000"))
    cs = len(model["charShapes"]) - 1
    model["numberings"][str(n + 1)]["levels"][0]["charShape"] = cs
    ps = model["paraShapes"]
    paras = model["sections"][0]["paragraphs"]
    m = len(ps)
    ps.append(dict(ps[paras[0]["ps"]], id=m, base=paras[0]["ps"], heading={"type": "NUMBER", "id": n + 1, "level": 0}))
    paras[0]["ps"] = m
    save(server, doc, model)
    back = check(path, hwp)
    got = back["numberings"][n + 1]["levels"]
    assert (got[0]["format"], got[0]["numFormat"], got[0]["align"], got[0]["widthAdjust"]) == ("제^1장", "DIGIT", "CENTER", 300)
    assert got[0]["useInstWidth"] is False and got[0]["autoIndent"] is False and got[0]["charShape"] == cs
    assert (got[1]["format"], got[1]["textOffset"], got[1]["textOffsetPercent"]) == ("^1.^2", 200, False)
    assert (got[2]["format"], got[2]["numFormat"], got[2]["start"]) == ("(^3)", "HANGUL_SYLLABLE", 3)
    assert got[0]["useInstWidth"] is False and got[1]["useInstWidth"] is True and got[1]["autoIndent"] is True
    assert back["charShapes"][cs]["size"] == 1400


@FORMATS
def test_edit_existing_numbering_changes_in_place(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp)
    before = path.read_bytes()
    # nothing changed: the same bytes
    save(server, doc, model)
    assert path.read_bytes() == before
    outline = model["sections"][0]["outline"]
    levels = model["numberings"][str(outline)]["levels"]
    count = len(model["numberings"])
    levels[0].update(format="제^1장", numFormat="ROMAN_CAPITAL", start=3, align="RIGHT", widthAdjust=-200)
    levels[2].update(textOffset=400, textOffsetPercent=False, autoIndent=False)
    model["numberings"][str(outline)]["start"] = 2
    save(server, doc, model)
    back = check(path, hwp)
    assert len(back["numberings"]) == count  # edited, not added
    got = back["numberings"][outline]
    assert got["start"] == 2
    assert (got["levels"][0]["format"], got["levels"][0]["numFormat"], got["levels"][0]["start"]) == ("제^1장", "ROMAN_CAPITAL", 3)
    assert (got["levels"][0]["align"], got["levels"][0]["widthAdjust"]) == ("RIGHT", -200)
    assert (got["levels"][2]["textOffset"], got["levels"][2]["textOffsetPercent"], got["levels"][2]["autoIndent"]) == (400, False, False)
    assert got["levels"][1] == model["numberings"][str(outline)]["levels"][1]  # untouched levels stay as they are
    # the same table again: no further change
    after = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == after


@FORMATS
def test_custom_checkbox_and_picture_bullets(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp)
    nb = len(model["bullets"])
    status, info = upload(server, doc["id"], png(16, 16))
    assert status == 200
    model["bullets"][str(nb + 1)] = {"id": nb + 1, "char": "☐", "checkedChar": "☑", "textOffset": 30, "align": "CENTER"}
    model["bullets"][str(nb + 2)] = {"id": nb + 2, "char": "●", "src": info["id"], "widthAdjust": 100, "autoIndent": False}
    save(server, doc, model)
    back = check(path, hwp)
    box, pic = back["bullets"][nb + 1], back["bullets"][nb + 2]
    assert (box["char"], box["checkedChar"], box["src"], box["textOffset"], box["align"]) == ("☐", "☑", None, 30, "CENTER")
    assert pic["src"] and pic["checkedChar"] == "" and pic["widthAdjust"] == 100 and pic["autoIndent"] is False
    # the editor keeps the upload id in its model: saving again changes nothing
    stable = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == stable
    # edit the checkbox bullet and the picture bullet
    model["bullets"][str(nb + 1)].update(char="□", checkedChar="☒")
    model["bullets"][str(nb + 2)].update(src=None, char="◆")
    save(server, doc, model)
    back = check(path, hwp)
    assert (back["bullets"][nb + 1]["char"], back["bullets"][nb + 1]["checkedChar"]) == ("□", "☒")
    assert back["bullets"][nb + 2]["src"] is None and back["bullets"][nb + 2]["char"] == "◆"
    assert len(back["bullets"]) == nb + 2


@FORMATS
def test_picture_bullet_edit_of_an_existing_bullet_and_reload(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp)
    nb = len(model["bullets"])
    model["bullets"][str(nb + 1)] = {"id": nb + 1, "char": "●"}
    save(server, doc, model)
    _, info = upload(server, doc["id"], png(8, 8))
    model["bullets"][str(nb + 1)]["src"] = info["id"]
    save(server, doc, model)
    # a fresh session sees the picture bullet and can draw its image
    _, opened, _ = request(server, "POST", "/api/open", {"path": str(path)})
    bullet = opened["model"]["bullets"][str(nb + 1)]
    assert bullet["src"]
    status, data, _ = request(server, "GET", f"/api/doc/{opened['id']}/bin/{bullet['src']}")
    assert status == 200 and data[:4] == b"\x89PNG"


@FORMATS
def test_refused_definitions(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp)
    original = path.read_bytes()
    nb, nn = len(model["bullets"]), len(model["numberings"])
    outline = str(model["sections"][0]["outline"])

    def attempt(mutate, words):
        m = copy.deepcopy(model)
        mutate(m)
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": m})
        assert status == 400 and words in err["error"], err
        assert path.read_bytes() == original

    def new_level(**kw):
        def mutate(m):
            n = chapter_numbering(nn + 1)
            n["levels"][0].update(kw)
            m["numberings"][str(nn + 1)] = n
        return mutate

    attempt(new_level(align="JUSTIFY"), "numbering level 1")
    attempt(new_level(textOffset=-1), "numbering level 1")
    attempt(new_level(widthAdjust=40000), "numbering level 1")
    attempt(new_level(autoIndent="yes"), "numbering level 1")
    attempt(new_level(charShape=9999), "numbering level 1")
    attempt(new_level(format="x" * 41), "numbering level 1")
    attempt(new_level(numFormat="WINGDING"), "numbering level 1")
    if hwp:
        attempt(new_level(numFormat="DECAGON_CIRCLE_HANJA"), "numbering level 1")
    attempt(lambda m: m["bullets"].update({str(nb + 1): {"id": nb + 1, "char": "●", "checkedChar": "ab"}}), "checkedChar")
    attempt(lambda m: m["bullets"].update({str(nb + 1): {"id": nb + 1, "char": "●", "align": "TOP"}}), "align")
    attempt(lambda m: m["bullets"].update({str(nb + 1): {"id": nb + 1, "char": "●", "src": "nope"}}), "picture bullet")
    attempt(lambda m: m["bullets"].update({str(nb + 1): {"id": nb + 1, "char": "●", "src": 7}}), "src")
    # existing definitions: too many levels, bad edits
    attempt(lambda m: m["numberings"][outline]["levels"].append(level(99, "^1")), "grow")
    attempt(lambda m: m["numberings"][outline]["levels"][0].update(align="TOP"), "numbering level 1")
    attempt(lambda m: m["numberings"][outline]["levels"][1].update(textOffset=70000), "numbering level 2")
    attempt(lambda m: m["numberings"][outline].update(start=-1), "numbering")
    attempt(lambda m: m["numberings"][outline]["levels"][0].update(level=2), "numbering level 1")


def test_hwp5_records_of_new_definitions(server, tmp_path):
    path, doc, model = open_sample(server, tmp_path, True)
    nb, nn = len(model["bullets"]), len(model["numberings"])
    model["numberings"][str(nn + 1)] = chapter_numbering(nn + 1)
    model["bullets"][str(nb + 1)] = {"id": nb + 1, "char": "☐", "checkedChar": "☑"}
    save(server, doc, model)
    recs = HwpFile.open(path.read_bytes()).docinfo
    bullet = [r.data for r in recs if r.tag == R.TAG_BULLET][nb]
    assert len(bullet) == 25
    assert struct.unpack_from("<H", bullet, 12)[0] == ord("☐") and struct.unpack_from("<H", bullet, 23)[0] == ord("☑")
    numbering = [r.data for r in recs if r.tag == R.TAG_NUMBERING][nn]
    attr, width_adjust, offset, char_shape = struct.unpack_from("<IhhI", numbering, 0)
    # center (1), no instance width (bit 2 off), no auto indent (bit 3 off), percent, numFormat 0
    assert attr == 1 and width_adjust == 300 and offset == 50 and char_shape == 0xFFFFFFFF
    # ID_MAPPINGS counts follow the records
    mapping = struct.unpack_from("<18i", next(r.data for r in recs if r.tag == R.TAG_ID_MAPPINGS))
    assert mapping[11] == nn + 1 and mapping[12] == nb + 1


def test_conversions_keep_picture_bullets_and_checkboxes(server, tmp_path):
    # HWPX -> HWP
    path, doc, model = open_sample(server, tmp_path, False)
    nb = len(model["bullets"])
    _, info = upload(server, doc["id"], png(12, 12))
    model["bullets"][str(nb + 1)] = {"id": nb + 1, "char": "●", "src": info["id"]}
    model["bullets"][str(nb + 2)] = {"id": nb + 2, "char": "☐", "checkedChar": "☑", "textOffset": 25}
    model["numberings"][str(len(model["numberings"]) + 1)] = chapter_numbering(len(model["numberings"]) + 1)
    save(server, doc, model)
    hwp = hwpx_to_hwp(path.read_bytes())
    assert validate_hwp(hwp) == []
    a = load(hwp).export()
    assert a["bullets"][nb + 1]["src"] and a["bullets"][nb + 1]["char"] == "●"
    assert (a["bullets"][nb + 2]["char"], a["bullets"][nb + 2]["checkedChar"], a["bullets"][nb + 2]["textOffset"]) == ("☐", "☑", 25)
    nn = len(a["numberings"])
    assert a["numberings"][nn]["levels"][0]["format"] == "제^1장" and a["numberings"][nn]["levels"][0]["align"] == "CENTER"
    # HWP -> HWPX
    result = convert(hwp)
    hwpx = result[0] if isinstance(result, tuple) else result
    assert validate_hwpx(hwpx) == []
    b = load(hwpx).export()
    assert b["bullets"][nb + 1]["src"] and b["bullets"][nb + 2]["checkedChar"] == "☑"
    assert b["numberings"][nn]["levels"][1]["textOffsetPercent"] is False
    with zipfile.ZipFile(io.BytesIO(hwpx)) as z:
        header = z.read("Contents/header.xml").decode()
    assert 'useImage="1"' in header and "<hc:img" in header and 'checkedChar="☑"' in header
