"""그리기마당 (server side): every gallery shape (js/shapelib.js, built by node) saved in HWPX and HWP 5.0, read back,
converted both ways, and bad shape models refused with a 400. The browser side is in test_editor_drawlib_e2e.py."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_objects import pos, shapes_of, with_shapes
from test_editor_pictures import FORMATS, check, make_file
from test_editor_tables import known, open_doc, save

DUMP = Path(__file__).with_name("drawlib_dump.mjs")
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def gallery() -> list[dict]:
    out = subprocess.run(["node", str(DUMP)], check=True, capture_output=True, text=True, timeout=60).stdout
    return json.loads(out)


def para(tmp: str, text: str = "") -> dict:
    items = [{"t": text, "cs": 0}] if text else []
    return {"tmp": tmp, "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0, "items": items}


def as_item(entry: dict, n: int, *, inline: bool = False) -> dict:
    """What insertGalleryShape (js/drawlib.js) puts into the document."""
    def with_oid(sh, base):
        sh = dict(sh, oid=base)
        if sh.get("children"):
            sh["children"] = [with_oid(c, base + 1 + i) for i, c in enumerate(sh["children"])]
        return sh

    it = {"tmp": f"g{n}", "cs": 0, "kind": "shape", "inline": inline, "width": entry["width"], "height": entry["height"],
          "zOrder": n, "outMargin": [0, 0, 0, 0], "oid": 5000 + n * 300, "shape": with_oid(copy.deepcopy(entry["shape"]), 5001 + n * 300),
          "pos": pos(vertOffset=100 * (n % 20), horzOffset=200 * (n % 10), textWrap="TOP_AND_BOTTOM" if inline else "IN_FRONT_OF_TEXT")}
    if entry.get("text") and it["shape"]["type"] == "rect":
        it["shape"]["text"] = {"list": 0, "margin": [283, 283, 283, 283]}
        it["lists"] = [{"tmp": f"g{n}l", "vAlign": "CENTER", "paragraphs": [para(f"g{n}p", "글")]}]
    return it


def kinds(shape: dict) -> list:
    if shape["type"] == "container":
        return ["container", [kinds(c) for c in shape["children"]]]
    return [shape["type"]]


def test_gallery_is_big_enough_and_well_formed(gallery):
    cats = {}
    for e in gallery:
        cats.setdefault(e["cat"], []).append(e["id"])
        assert e["width"] > 0 and e["height"] >= 0 and e["name"]
    assert {k: len(v) for k, v in cats.items()}["clip"] == 10
    assert len(cats["basic"]) >= 50 and len(cats["flow"]) >= 20 and len(cats["math"]) >= 6 and len(cats["block"]) >= 10
    assert len({e["id"] for e in gallery}) == len(gallery)
    # no hancom names or product codes in the gallery
    assert not any(w in e["name"] for e in gallery for w in ("한컴", "Hancom", "MS", "Office"))


@FORMATS
def test_every_gallery_shape_is_saved_read_back_and_converted(server, tmp_path, gallery, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = [as_item(e, n, inline=n % 3 == 0) for n, e in enumerate(gallery)]
    # one host paragraph holds a few items; spread them so no paragraph gets the whole gallery
    model = copy.deepcopy(doc["model"])
    for k in range(0, len(items), 6):
        host = para(f"host{k}")
        host["items"] = items[k:k + 6]
        model["sections"][0]["paragraphs"].insert(1 + k // 6, host)
    saved = save(server, doc, model)
    assert saved
    back = shapes_of(check(path, hwp))
    assert len(back) == len(gallery)
    for entry, got in zip(gallery, back):
        assert kinds(got["shape"]) == kinds(entry["shape"]), entry["id"]
        assert got["width"] == entry["width"] and got["inline"] == (gallery.index(entry) % 3 == 0)
        if entry["shape"]["type"] == "container":
            assert len(got["shape"]["children"]) == len(entry["shape"]["children"])
    # the same document converted to the other format keeps every shape
    data = path.read_bytes()
    other = hwp_to_hwpx(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(other) if hwp else validate_hwp(other)) == []
    again = shapes_of(load(other).export())
    assert [kinds(s["shape"]) for s in again] == [kinds(s["shape"]) for s in back]
    # saving the unchanged model again leaves the bytes alone
    before = path.read_bytes()
    save(server, doc, known(model, saved["created"]))
    assert path.read_bytes() == before


@FORMATS
def test_polygon_points_and_children_geometry_survive(server, tmp_path, gallery, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    star = next(e for e in gallery if e["id"] == "star5")
    sun = next(e for e in gallery if e["id"] == "sun")
    save(server, doc, with_shapes(doc, as_item(star, 0), as_item(sun, 1)))
    back = shapes_of(check(path, hwp))
    assert [list(p) for p in back[0]["shape"]["points"]][:len(star["shape"]["points"])] == star["shape"]["points"]  # the file closes the outline
    assert [c["type"] for c in back[1]["shape"]["children"]] == ["polygon"] * 8 + ["ellipse"]


@FORMATS
def test_bad_gallery_shapes_are_refused(server, tmp_path, gallery, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    data = path.read_bytes()
    star = next(e for e in gallery if e["id"] == "star5")
    cal = next(e for e in gallery if e["id"] == "calendar")
    arc = next(e for e in gallery if e["id"] == "pie")
    rounded = next(e for e in gallery if e["id"] == "rect-round")

    def bad(entry, edit):
        it = as_item(entry, 0)
        edit(it)
        return it

    cases = [
        bad(star, lambda it: it["shape"]["points"].append([99999, 5])),  # a point outside the box
        bad(star, lambda it: it["shape"].update(points=[[0, 0], [1, 1]])),  # fewer than three points
        bad(star, lambda it: it["shape"].update(points="x")),
        bad(star, lambda it: it["shape"].update(points=[[0, 0]] * 1001)),
        bad(star, lambda it: it["shape"].update(line={"color": "red", "width": 33, "style": "SOLID"})),
        bad(star, lambda it: it["shape"].update(fill={"color": "#GG0000"})),
        bad(star, lambda it: it["shape"].update(orig=[-5, 10])),
        bad(star, lambda it: it["shape"].update(m=[1, 0, 0])),
        bad(cal, lambda it: it["shape"]["children"][0].update(m=[1, 0, "x", 0, 1, 0])),
        bad(cal, lambda it: it["shape"]["children"][0].update(type="picture")),
        bad(cal, lambda it: it["shape"].update(children=[])),
        bad(cal, lambda it: it["shape"]["children"][0].update(text={"list": 0})),
        bad(arc, lambda it: it["shape"].update(arcType="PETAL")),
        bad(arc, lambda it: it["shape"].update(arc=[0, 0, 0, 0, 5, 5])),
        bad(rounded, lambda it: it["shape"].update(radius=60)),
        bad(star, lambda it: it.update(width=0)),
        bad(star, lambda it: it.update(inline="yes")),
        bad(star, lambda it: it.update(lists=[{"tmp": "x", "paragraphs": [para("xp")]}])),  # only a text box holds text
    ]
    for item in cases:
        save(server, doc, with_shapes(doc, item), expect=400)
    assert path.read_bytes() == data
    # the document still saves a good gallery shape afterwards
    save(server, doc, with_shapes(doc, as_item(star, 0)))
    assert len(shapes_of(check(path, hwp))) == 1
