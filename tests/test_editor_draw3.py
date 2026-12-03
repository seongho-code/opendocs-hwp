"""Drawing round 3 (server side): arcs, curves, polygons, groups, connect lines, shape shadows and text art (글맵시)
in HWPX and HWP 5.0, byte-identical saves, refused values, HWPX -> .hwp and .hwp -> HWPX. The browser side is in
test_editor_draw3_e2e.py."""

from __future__ import annotations

import copy
import threading

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import shape_ext as SX
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_objects import new_shape, pos, shapes_of, with_shapes
from test_editor_pictures import FORMATS, check, make_file
from test_editor_server import request
from test_editor_tables import known, open_doc, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


LINE = {"color": "#000000", "width": 33, "style": "SOLID"}


def draw(kind: str, tmp: str, width: int = 8000, height: int = 4000, **shape) -> dict:
    """A new shape of the round-3 kinds as the editor makes it (draw3.js)."""
    sh = {"type": kind, "orig": [width, height], "m": [1, 0, 0, 0, 1, 0], "line": dict(LINE)}
    if kind == "arc":
        sh.update({"arcType": "NORMAL", "arc": [0, 0, 0, height, width, 0]})
    elif kind == "curve":
        sh.update({"points": [[0, height], [width // 3, 0], [2 * width // 3, height], [width, 0]], "segs": [1, 1, 1]})
    elif kind == "polygon":
        sh.update({"points": [[0, height], [width // 2, 0], [width, height]], "closed": True,
                   "fill": {"color": "#FFFF00"}})
    elif kind == "connectLine":
        sh.update({"connType": "STRAIGHT_ONEWAY", "points": [[0, 0], [width, height]], "start": None, "end": None,
                   "ctrl": []})
    elif kind == "textart":
        sh.update({"textart": {"text": "글맵시", "fontName": "함초롬돋움", "fontStyle": "BOLD", "fontType": "TTF",
                               "textShape": "ARCH_UP", "lineSpacing": 120, "charSpacing": 100, "align": "CENTER",
                               "pts": None}, "fill": {"color": "#2F5597"}})
        sh.pop("line")
    sh.update(shape)
    return {"tmp": tmp, "cs": 0, "kind": "shape", "inline": False, "width": width, "height": height, "zOrder": 0,
            "outMargin": [0, 0, 0, 0], "pos": pos(vertOffset=500, horzOffset=1000), "shape": sh}


def one(path, hwp, kind):
    got = [s for s in shapes_of(check(path, hwp)) if s["shape"]["type"] == kind]
    assert got, kind
    return got[-1]


def roundtrip_files(path, hwp):
    """The saved file converted to the other format; both must validate and read back the same shape types."""
    data = path.read_bytes()
    other = hwp_to_hwpx(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(other) if hwp else validate_hwp(other)) == []
    return load(other).export()


# -- arcs, curves, polygons ------------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("arc_type", ["NORMAL", "PIE", "CHORD"])
def test_new_arcs_of_each_type(server, tmp_path, hwp, arc_type):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    arc = draw("arc", "a", arcType=arc_type, fill={"color": "#CCE5FF"})
    save(server, doc, with_shapes(doc, arc))
    back = one(path, hwp, "arc")["shape"]
    assert back["arcType"] == arc_type and back["arc"] == [0, 0, 0, 4000, 8000, 0]
    assert back["fill"]["color"].upper() == "#CCE5FF"
    other = shapes_of(roundtrip_files(path, hwp))
    assert other[-1]["shape"]["arcType"] == arc_type and other[-1]["shape"]["arc"] == back["arc"]


@FORMATS
def test_new_curves_and_polygons(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    curve = draw("curve", "c")
    curve["shape"]["segs"] = [1, 0, 1]
    poly = draw("polygon", "p", points=[[0, 4000], [4000, 0], [8000, 4000], [4000, 2000]])
    poly["pos"] = pos(vertOffset=6000)
    save(server, doc, with_shapes(doc, curve, poly))
    got = shapes_of(check(path, hwp))
    c = next(s for s in got if s["shape"]["type"] == "curve")["shape"]
    p = next(s for s in got if s["shape"]["type"] == "polygon")["shape"]
    assert c["points"] == [[0, 4000], [2666, 0], [5333, 4000], [8000, 0]] and c["segs"] == [1, 0, 1]
    assert [list(q) for q in p["points"][:4]] == [[0, 4000], [4000, 0], [8000, 4000], [4000, 2000]]
    other = shapes_of(roundtrip_files(path, hwp))
    assert next(s for s in other if s["shape"]["type"] == "curve")["shape"]["segs"] == [1, 0, 1]


@FORMATS
def test_bad_arcs_curves_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    data = path.read_bytes()
    bad = [draw("arc", "a", arcType="PETAL"), draw("arc", "a", arc=[0, 0, 0, 0, 5, 5]), draw("arc", "a", arc=[1, 2]),
           draw("curve", "c", segs=[1]), draw("curve", "c", points=[[0, 0]], segs=[]),
           draw("curve", "c", points=[[0, 0], [99999, 0]], segs=[1]), draw("curve", "c", segs=[1, 2, 1])]
    for item in bad:
        save(server, doc, with_shapes(doc, item), expect=400)
    assert path.read_bytes() == data


# -- shadows -------------------------------------------------------------------------------------------------


SHADOW = {"type": "PARELLEL_RIGHTBOTTOM", "color": "#808080", "offsetX": 283, "offsetY": 283, "alpha": 40}


@FORMATS
def test_shape_shadow_new_and_edited(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    rect = new_shape("rect", "r")
    rect["shape"]["shadow"] = dict(SHADOW)
    plain = new_shape("ellipse", "e")
    saved = save(server, doc, with_shapes(doc, rect, plain))
    shapes = shapes_of(check(path, hwp))
    assert shapes[0]["shape"]["shadow"] == SHADOW and "shadow" not in shapes[1]["shape"]
    # nothing changed: the file stays as it is
    model = known(with_shapes(doc, rect, plain), saved["created"])
    before = path.read_bytes()
    doc2 = open_doc(server, path)
    save(server, doc2, copy.deepcopy(doc2["model"]))
    assert path.read_bytes() == before
    # edit the shadow of a known shape; give the plain one a shadow; remove the first
    model = copy.deepcopy(doc2["model"])
    first, second = shapes_of(model)
    first["shape"]["shadow"] = {**SHADOW, "type": "SHEAR_LEFTTOP", "color": "#FF0000", "offsetX": -100, "alpha": 0}
    second["shape"]["shadow"] = dict(SHADOW)
    save(server, doc2, model)
    got = shapes_of(check(path, hwp))
    assert got[0]["shape"]["shadow"]["type"] == "SHEAR_LEFTTOP" and got[0]["shape"]["shadow"]["offsetX"] == -100
    assert got[0]["shape"]["shadow"]["color"] == "#FF0000" and got[1]["shape"]["shadow"] == SHADOW
    model = copy.deepcopy(open_doc(server, path)["model"])
    shapes_of(model)[0]["shape"].pop("shadow")
    doc3 = open_doc(server, path)
    save(server, doc3, model)
    got = shapes_of(check(path, hwp))
    assert "shadow" not in got[0]["shape"] and got[1]["shape"]["shadow"] == SHADOW
    other = shapes_of(roundtrip_files(path, hwp))
    assert other[1]["shape"]["shadow"] == SHADOW


@FORMATS
def test_bad_shadows_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    data = path.read_bytes()
    for patch in ({"type": "GLOW"}, {"color": "red"}, {"offsetX": 1.5}, {"alpha": 101}, {"alpha": -1},
                  {"offsetY": 10 ** 9}):
        rect = new_shape("rect", "r")
        rect["shape"]["shadow"] = {**SHADOW, **patch}
        save(server, doc, with_shapes(doc, rect), expect=400)
    assert path.read_bytes() == data


# -- text art ------------------------------------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("preset", ["PLAIN", "ARCH_UP", "ARCH_DOWN", "WAVE", "SLANT_UP", "SLANT_DOWN"])
def test_new_text_art(server, tmp_path, hwp, preset):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    art = draw("textart", "t", width=9000, height=3000)
    art["shape"]["textart"]["textShape"] = preset
    save(server, doc, with_shapes(doc, art))
    back = one(path, hwp, "textart")["shape"]["textart"]
    # HWP 5.0 stores the shape as a number and 한글 knows only the OWPML names, so our own preset names are written
    # (and come back) as those
    canon = SX.TEXTART_ALIAS.get(preset, preset)
    assert (back["text"], back["fontName"], back["fontStyle"], back["textShape"], back["align"]) == \
        ("글맵시", "함초롬돋움", "BOLD", canon, "CENTER")
    assert len(back["pts"]) == 4
    if not hwp:  # [관찰: viewer] 한글 draws shape names it does not know (PLAIN, WAVE ...) sheared
        import re
        import zipfile
        xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode("utf-8")
        assert re.search(r'<hp:textartPr[^>]* textShape="%s"' % canon, xml), xml[-1500:]
    other = one_of(roundtrip_files(path, hwp), "textart")["shape"]["textart"]
    assert other["text"] == "글맵시" and other["textShape"] == canon


def one_of(model, kind):
    return next(s for s in shapes_of(model) if s["shape"]["type"] == kind)


@FORMATS
def test_bad_text_art_is_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    data = path.read_bytes()
    for patch in ({"text": ""}, {"text": "x" * 201}, {"textShape": "SWIRL"}, {"fontStyle": "HEAVY"}, {"align": "TOP"},
                  {"lineSpacing": -1}, {"fontName": ""}, {"pts": [[0, 0]]}):
        art = draw("textart", "t")
        art["shape"]["textart"].update(patch)
        save(server, doc, with_shapes(doc, art), expect=400)
    assert path.read_bytes() == data


# -- connect lines -------------------------------------------------------------------------------------------


@FORMATS
def test_connect_lines_between_shapes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    a = new_shape("rect", "a", width=3000, height=2000)
    a["oid"] = 111111
    b = new_shape("ellipse", "b", width=3000, height=2000)
    b["oid"] = 222222
    b["pos"] = pos(vertOffset=500, horzOffset=9000)
    conn = draw("connectLine", "k", width=3000, height=0, points=[[0, 0], [3000, 0]],
                connType="STROKE_BOTH", start={"ref": 111111, "idx": 3}, end={"ref": 222222, "idx": 1})
    conn["pos"] = pos(vertOffset=1500, horzOffset=4000)
    saved = save(server, doc, with_shapes(doc, a, b, conn))
    back = one(path, hwp, "connectLine")["shape"]
    assert back["connType"] == "STROKE_BOTH" and back["points"] == [[0, 0], [3000, 0]]
    assert back["start"] == {"ref": 111111, "idx": 3} and back["end"] == {"ref": 222222, "idx": 1}
    items = {s["shape"]["type"]: s for s in shapes_of(check(path, hwp))}
    assert items["rect"]["oid"] == 111111 and items["ellipse"]["oid"] == 222222
    # a known file saved again unchanged stays byte for byte
    before = path.read_bytes()
    doc2 = open_doc(server, path)
    save(server, doc2, copy.deepcopy(doc2["model"]))
    assert path.read_bytes() == before
    other = one_of(roundtrip_files(path, hwp), "connectLine")["shape"]
    assert other["start"] == back["start"] and other["end"] == back["end"] and other["connType"] == "STROKE_BOTH"
    assert saved["created"]["k"]


@FORMATS
def test_bad_connect_lines_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    data = path.read_bytes()
    for patch in ({"connType": "WIGGLY"}, {"start": {"ref": 0, "idx": 1}}, {"end": {"ref": 5, "idx": -1}},
                  {"start": {"ref": "x", "idx": 1}}, {"ctrl": [[1, 2]]}, {"points": [[0, 0]]}):
        save(server, doc, with_shapes(doc, draw("connectLine", "k", **patch)), expect=400)
    assert path.read_bytes() == data


# -- groups -------------------------------------------------------------------------------------------------


def child(kind: str, m, **kw) -> dict:
    base = {"type": kind, "orig": [2000, 1000], "m": m, "line": dict(LINE)}
    if kind == "rect":
        base.update({"box": [0, 0, 2000, 1000], "radius": 0, "fill": {"color": "#FFCCCC"}})
    elif kind == "ellipse":
        base.update({"ellipse": [1000, 500, 1000, 500], "fill": {"color": "#CCFFCC"}})
    elif kind == "line":
        base["points"] = [[0, 0], [2000, 1000]]
    base.update(kw)
    return base


def group_item(tmp="g", width=6000, height=3000, children=None) -> dict:
    children = children if children is not None else [child("rect", [1, 0, 0, 0, 1, 0]), child("ellipse", [1, 0, 3500, 0, 1, 1500]),
                            child("line", [1.5, 0, 0, 0, 2, 1000])]
    g = draw("container", tmp, width, height)
    g["shape"] = {"type": "container", "orig": [width, height], "m": [1, 0, 0, 0, 1, 0], "children": children}
    return g


@FORMATS
def test_new_group_and_known_group_moves_and_scales(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_shapes(doc, group_item()))
    group = one(path, hwp, "container")
    kids = group["shape"]["children"]
    assert [k["type"] for k in kids] == ["rect", "ellipse", "line"]
    assert kids[1]["m"][2] == pytest.approx(3500) and kids[2]["m"][0] == pytest.approx(1.5)
    assert kids[0]["fill"]["color"].upper() == "#FFCCCC"
    # a known group is moved and scaled as one object; the children follow through the matrices
    before = path.read_bytes()
    doc2 = open_doc(server, path)
    save(server, doc2, copy.deepcopy(doc2["model"]))
    assert path.read_bytes() == before
    model = copy.deepcopy(doc2["model"])
    g = one_of(model, "container")
    g["pos"]["horzOffset"] = 4000
    g["width"], g["height"] = 12000, 3000
    save(server, doc2, model)
    moved = one(path, hwp, "container")
    assert moved["pos"]["horzOffset"] == 4000 and moved["width"] == 12000
    assert moved["shape"]["m"][0] == pytest.approx(2.0) and moved["shape"]["m"][4] == pytest.approx(1.0)
    other = one_of(roundtrip_files(path, hwp), "container")["shape"]
    assert [k["type"] for k in other["children"]] == ["rect", "ellipse", "line"]


@FORMATS
def test_ungrouped_shapes_keep_their_places(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_shapes(doc, group_item()))
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    host = next(p for p in model["sections"][0]["paragraphs"] if any(i.get("kind") == "shape" for i in p["items"]))
    g = next(i for i in host["items"] if i.get("kind") == "shape")
    # the editor's ungroup: every child becomes an ordinary floating shape at its absolute place
    items = []
    for k, ch in enumerate(g["shape"]["children"]):
        m = ch["m"]
        w, h = ch["orig"]
        xs = [m[0] * x + m[1] * y + m[2] for x, y in ((0, 0), (w, 0), (w, h), (0, h))]
        ys = [m[3] * x + m[4] * y + m[5] for x, y in ((0, 0), (w, 0), (w, h), (0, h))]
        bx, by = min(xs), min(ys)
        shape = {**ch, "m": [m[0], m[1], m[2] - bx, m[3], m[4], m[5] - by], "honorMatrix": True}
        items.append({"tmp": f"u{k}", "cs": 0, "kind": "shape", "inline": False, "width": round(max(xs) - bx),
                      "height": round(max(ys) - by), "zOrder": 0, "outMargin": [0, 0, 0, 0],
                      "pos": pos(horzOffset=round(g["pos"]["horzOffset"] + bx), vertOffset=round(g["pos"]["vertOffset"] + by)),
                      "shape": shape})
    host["items"] = [i for i in host["items"] if i is not g] + items
    save(server, doc, model)
    got = shapes_of(check(path, hwp))
    assert [s["shape"]["type"] for s in got] == ["rect", "ellipse", "line"]
    ellipse = got[1]
    assert (ellipse["pos"]["horzOffset"], ellipse["pos"]["vertOffset"]) == (1000 + 3500, 500 + 1500)
    assert (ellipse["width"], ellipse["height"]) == (2000, 1000)
    line = got[2]
    assert (line["width"], line["height"]) == (3000, 2000) and line["pos"]["vertOffset"] == 500 + 1000


@FORMATS
def test_bad_groups_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    data = path.read_bytes()
    text_kid = child("rect", [1, 0, 0, 0, 1, 0], text={"list": 0, "margin": [1, 1, 1, 1]})
    pic_kid = child("pic", [1, 0, 0, 0, 1, 0])
    for kids in ([], [text_kid], [pic_kid], [child("rect", [1, 2])], [child("rect", [1, 0, 0, 0, 1, 0], orig=[-1, 5])],
                 [child("polygon", [1, 0, 0, 0, 1, 0], points=[[0, 0]])]):
        save(server, doc, with_shapes(doc, group_item(children=kids)), expect=400)
    assert path.read_bytes() == data


# -- writer and converter on every kind --------------------------------------------------------------------


def test_hwpx_with_every_kind_writes_hwp_and_back(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = [draw("arc", "a", arcType="PIE"), draw("curve", "c"), draw("connectLine", "k"), draw("textart", "t"),
             group_item("g")]
    items[0]["shape"]["shadow"] = dict(SHADOW)
    save(server, doc, with_shapes(doc, *items))
    hwp = hwpx_to_hwp(path.read_bytes())
    assert validate_hwp(hwp) == []
    kinds = [s["shape"]["type"] for s in shapes_of(load(hwp).export())]
    assert kinds == ["arc", "curve", "connectLine", "textart", "container"]
    back = hwp_to_hwpx(hwp)
    assert validate_hwpx(back) == []
    again = shapes_of(load(back).export())
    assert [s["shape"]["type"] for s in again] == kinds and again[0]["shape"]["shadow"] == SHADOW
