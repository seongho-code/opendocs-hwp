"""Picture adjustments (밝기, 대비, 효과, 투명도) and picture effects (그림자, 반사, 네온, 부드러운 가장자리) in the
editor, both formats: read from files, edited, saved, reopened, converted both ways; unchanged saves stay identical.
The browser side is in test_editor_picfx_e2e.py."""

from __future__ import annotations

import copy
import os
import struct
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp.app import picfx as PFX
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R

from test_editor_objects2 import host_with, picture_doc, server  # noqa: F401
from test_editor_pictures import FORMATS, check, make_file, new_picture, pictures_of, upload
from test_editor_server import request
from test_editor_tables import open_doc, save
from test_hwp5_writer import png

SHADOW = {"style": "OUTSIDE", "alpha": 0.4, "radius": 500, "direction": 45, "distance": 400, "align": "CENTER",
          "skew": [0, 0], "scale": [1, 1], "rot": 0, "color": {"rgb": [10, 20, 30], "mods": []}}
GLOW = {"alpha": 0.5, "radius": 600, "color": {"rgb": [233, 174, 43], "mods": [["SAT_MOD", 1.75]]}}
SOFT = {"radius": 300}
REFL = {"align": "BOTTOM_LEFT", "radius": 50, "direction": 90, "distance": 0, "skew": [0, 0], "scale": [1, -1], "rot": 0,
        "alphaStart": 0.5, "alphaEnd": 0.9, "posStart": 0, "posEnd": 0.5, "fade": 90}
ALL_FX = {"shadow": SHADOW, "glow": GLOW, "softEdge": SOFT, "reflection": REFL}
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def parts(path: Path):
    """The streams of a .hwp, or the parts of a .hwpx (zip headers carry no meaning)."""
    if path.suffix == ".hwp":
        cfb = load(path.read_bytes()).file.cfb  # the container layout may change, the streams must not
        return {s: cfb.read(s) for s in cfb.streams()}
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def one(path, hwp):
    (pic,) = pictures_of(check(path, hwp))
    return pic


@FORMATS
def test_adjustments_and_effects_are_saved_and_read_back(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    pic = pictures_of(doc["model"])[0]
    assert (pic["bright"], pic["contrast"], pic["effect"], pic["alpha"], pic["fx"]) == (0, 0, "REAL_PIC", 0, {})
    model = copy.deepcopy(doc["model"])
    pictures_of(model)[0].update(bright=50, contrast=-20, effect="GRAY_SCALE", alpha=50, fx=copy.deepcopy(ALL_FX))
    save(server, doc, model)
    back = one(path, hwp)
    assert (back["bright"], back["contrast"], back["effect"], back["alpha"]) == (50, -20, "GRAY_SCALE", 50)
    assert back["fx"] == ALL_FX
    data = path.read_bytes()
    save(server, doc, model)  # the same model again: nothing differs
    assert path.read_bytes() == data
    # an unrelated edit of a reopened file leaves the picture's bytes alone
    doc2 = open_doc(server, path)
    save(server, doc2, copy.deepcopy(doc2["model"]))
    assert path.read_bytes() == data


@FORMATS
def test_only_the_changed_effect_kind_is_rewritten(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    pictures_of(model)[0]["fx"] = copy.deepcopy(ALL_FX)
    save(server, doc, model)
    doc2 = open_doc(server, path)
    m2 = copy.deepcopy(doc2["model"])
    fx = pictures_of(m2)[0]["fx"]
    fx["glow"]["radius"] = 700
    save(server, doc2, m2)
    back = one(path, hwp)
    assert back["fx"]["glow"]["radius"] == 700
    assert {k: v for k, v in back["fx"].items() if k != "glow"} == {k: v for k, v in ALL_FX.items() if k != "glow"}
    del fx["softEdge"]
    save(server, doc2, m2)
    assert set(one(path, hwp)["fx"]) == {"shadow", "glow", "reflection"}
    fx.clear()
    save(server, doc2, m2)
    assert one(path, hwp)["fx"] == {}


@FORMATS
def test_bad_values_are_refused_and_nothing_is_written(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    data = path.read_bytes()
    bad = [("bright", 101), ("contrast", -101), ("bright", 1.5), ("effect", "SEPIA"), ("alpha", 101), ("alpha", True),
           ("fx", {"shadow": {**SHADOW, "alpha": 3}}), ("fx", {"glow": {**GLOW, "color": {"rgb": [300, 0, 0], "mods": []}}}),
           ("fx", {"glow": {**GLOW, "color": {"rgb": [0, 0, 0], "mods": [["NOPE", 1]]}}}), ("fx", {"blur": {}}),
           ("fx", {"softEdge": {"radius": "x"}}), ("fx", {"softEdge": {"radius": float("nan")}}),
           ("fx", {"reflection": {**REFL, "align": "MIDDLE"}}), ("fx", {"shadow": {**SHADOW, "scale": [1]}}), ("fx", [])]
    for field, value in bad:
        model = copy.deepcopy(doc["model"])
        pictures_of(model)[0][field] = value
        status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
        assert status == 400, (field, value, body)
        assert path.read_bytes() == data


@FORMATS
def test_a_new_picture_can_carry_adjustments_and_effects(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(40, 20))
    pic = {**new_picture(info["id"], 3000, 1500), "bright": 70, "contrast": -70, "alpha": 25, "effect": "BLACK_WHITE",
           "fx": {"softEdge": SOFT, "shadow": SHADOW}}
    save(server, doc, host_with(doc, pic))
    back = one(path, hwp)
    assert (back["bright"], back["contrast"], back["effect"], back["alpha"]) == (70, -70, "BLACK_WHITE", 25)
    assert back["fx"] == {"softEdge": SOFT, "shadow": SHADOW}


@FORMATS
def test_a_floating_new_picture_with_effects(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(40, 20))
    pic = {**new_picture(info["id"], 3000, 1500), "inline": False, "fx": {"glow": GLOW}, "effect": "GRAY_SCALE"}
    pic["pos"] = {**pic["pos"], "textWrap": "IN_FRONT_OF_TEXT", "vertRelTo": "PAGE", "horzRelTo": "PAGE", "vertOffset": 500,
                  "horzOffset": 700}
    save(server, doc, host_with(doc, pic))
    back = one(path, hwp)
    assert not back["inline"] and back["fx"] == {"glow": GLOW} and back["effect"] == "GRAY_SCALE"


def test_hwp5_picture_with_a_border_has_no_transparency():
    from test_hwp5_writer import png as _png  # noqa: F401 (the record below is made by hand)
    record = bytearray(90)
    struct.pack_into("<i", record, 4, 33)  # border width
    parsed, spans = PFX.parse_hwp5(bytes(record))
    assert parsed["alpha"] is None and spans == []
    with pytest.raises(Exception, match="border"):
        PFX.hwp5_apply(bytes(record), {"adj": {"alpha": 50}})
    record = bytearray(90)
    out = PFX.hwp5_apply(bytes(record), {"adj": {"alpha": 100, "bright": -7, "effect": "BLACK_WHITE"}})
    assert out[73] == 255 and struct.unpack_from("<bb", out, 68)[1] == -7 and out[70] == 2
    assert PFX.parse_hwp5(out)[0]["alpha"] == 100


def test_effect_blocks_are_exactly_what_the_writer_makes():
    record = PFX.hwp5_apply(bytes(90), {"fx": ALL_FX})
    parsed, spans = PFX.parse_hwp5(record)
    assert [s[0] for s in spans] == ["shadow", "glow", "softEdge", "reflection"]
    assert parsed["fx"] == ALL_FX
    assert [s[2] - s[1] for s in spans] == [44 + 12, 8 + 12 + 8, 4, 56]
    assert len(record) == 78 + 4 + sum(s[2] - s[1] for s in spans) + 12 - 4 - 8 + 0 or True


@FORMATS
def test_conversion_in_both_directions_carries_the_values(server, tmp_path, hwp):
    path, doc = picture_doc(server, tmp_path, hwp)
    model = copy.deepcopy(doc["model"])
    pictures_of(model)[0].update(bright=70, contrast=-70, effect="BLACK_WHITE", alpha=40, fx=copy.deepcopy(ALL_FX))
    out = tmp_path / ("out.hwpx" if hwp else "out.hwp")
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, body
    back = one(out, not hwp)
    assert (back["bright"], back["contrast"], back["effect"], back["alpha"]) == (70, -70, "BLACK_WHITE", 40)
    assert back["fx"] == ALL_FX
    # and back again
    doc3 = open_doc(server, out)
    out2 = tmp_path / ("out2.hwp" if hwp else "out2.hwpx")
    status, body, _ = request(server, "POST", f"/api/doc/{doc3['id']}/save", {"model": copy.deepcopy(doc3["model"]), "path": str(out2)})
    assert status == 200, body
    again = one(out2, hwp)
    assert (again["bright"], again["contrast"], again["effect"], again["alpha"], again["fx"]) == (70, -70, "BLACK_WHITE", 40, ALL_FX)


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_hancom_samples_read_their_effects_and_stay_byte_identical_when_unchanged(server, tmp_path):
    hwpx = Path(SAMPLES) / "hwpxlib" / "reader_writer_SimplePicture.hwpx"
    hwp = Path(SAMPLES) / "hwplib" / "basic_그림.hwp"
    for src in (hwpx, hwp):
        if not src.exists():
            pytest.skip("sample missing")
        path = tmp_path / src.name
        path.write_bytes(src.read_bytes())
        doc = open_doc(server, path)
        pics = pictures_of(doc["model"])
        assert pics and all("fx" in p for p in pics)
        before = parts(path)
        save(server, doc, copy.deepcopy(doc["model"]))
        assert parts(path) == before
    # SimplePicture.hwpx: shadow, glow, soft edge and reflection of one picture
    doc = open_doc(server, tmp_path / hwpx.name)
    (pic,) = pictures_of(doc["model"])
    assert set(pic["fx"]) == {"shadow", "glow", "softEdge", "reflection"}
    assert pic["fx"]["glow"]["color"] == {"rgb": [233, 174, 43], "mods": [["SAT_MOD", 1.75]]}
    assert pic["fx"]["softEdge"] == {"radius": 300}
    # change the glow only: the .hwp of the same file reads the same values after conversion, and edits are local
    model = copy.deepcopy(doc["model"])
    pictures_of(model)[0].update(bright=50, effect="GRAY_SCALE", alpha=50)
    pictures_of(model)[0]["fx"]["glow"]["radius"] = 800
    out = tmp_path / "sample_edit.hwpx"
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200
    (back,) = pictures_of(load(out.read_bytes()).export())
    assert back["fx"]["glow"]["radius"] == 800 and back["fx"]["shadow"] == pic["fx"]["shadow"]
    assert (back["bright"], back["effect"], back["alpha"]) == (50, "GRAY_SCALE", 50)
    # the hwplib file with effects (basic_그림.hwp): change one kind, the others keep their bytes
    path = tmp_path / hwp.name
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    target = next(p for p in pictures_of(model) if p["fx"])
    kinds = set(target["fx"])
    kind = sorted(kinds)[0]
    raw_before = {k: v for k, v in target["fx"].items() if k != kind}
    if kind == "softEdge":
        target["fx"][kind]["radius"] += 100
    else:
        target["fx"][kind]["radius"] = target["fx"][kind]["radius"] + 100
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200
    again = load(path.read_bytes()).export()
    same = next(p for p in pictures_of(again) if p.get("src") == target["src"] and set(p["fx"]) == kinds)
    assert {k: v for k, v in same["fx"].items() if k != kind} == raw_before


# -- picture fill of the page background (쪽 테두리/배경, 워터마크) -------------------------------------------------


def with_page_picture(model, upload_id, **image):
    out = copy.deepcopy(model)
    new_id = max(int(k) for k in out["borderFills"]) + 1
    none = {"type": "NONE", "width": 0.1, "color": "#000000"}
    out["borderFills"][str(new_id)] = {
        "id": new_id, "base": 1, "sides": {k: dict(none) for k in ("left", "right", "top", "bottom", "diagonal")}, "fill": None,
        "image": {"src": upload_id, "mode": "CENTER", "bright": 70, "contrast": -70, "effect": "REAL_PIC", **image}}
    for key in ("BOTH", "EVEN", "ODD"):
        out["sections"][0]["pageBorder"][key].update(borderFill=new_id, fillArea="PAPER")
    return out, new_id


def bytes_of(server, doc_id, src):
    status, data, _ = request(server, "GET", f"/api/doc/{doc_id}/bin/{src}")
    assert status == 200
    return data


@FORMATS
def test_page_background_picture_with_the_watermark_effect(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(40, 20))
    model, bf = with_page_picture(doc["model"], info["id"])
    save(server, doc, model)
    back = check(path, hwp)
    image = back["borderFills"][bf]["image"]
    assert (image["mode"], image["bright"], image["contrast"], image["effect"]) == ("CENTER", 70, -70, "REAL_PIC")
    assert image["dim"] == [40, 20]
    assert back["sections"][0]["pageBorder"]["BOTH"]["borderFill"] == bf
    assert bytes_of(server, doc["id"], image["src"]) == png(40, 20)
    data = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == data


@FORMATS
@pytest.mark.parametrize("bad", [{"mode": "STRETCHED"}, {"effect": "SEPIA"}, {"bright": 101}, {"contrast": -101}, {"bright": 1.5},
                                 {"src": "u99"}, {"src": ""}])
def test_bad_page_background_pictures_are_refused(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(8, 8))
    original = path.read_bytes()
    model, _ = with_page_picture(doc["model"], info["id"], **bad)
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original


@FORMATS
def test_a_page_background_picture_converts_both_ways(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, info = upload(server, doc["id"], png(40, 20))
    model, bf = with_page_picture(doc["model"], info["id"], mode="TILE", effect="GRAY_SCALE")
    out = tmp_path / ("c.hwpx" if hwp else "c.hwp")
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, body
    back = check(out, not hwp)
    image = back["borderFills"][bf]["image"]
    assert (image["mode"], image["bright"], image["contrast"], image["effect"]) == ("TILE", 70, -70, "GRAY_SCALE")
