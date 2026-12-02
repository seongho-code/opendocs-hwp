"""Drawing round 3 in the browser (headless Chrome): the arc, polygon, curve, connect line and text art tools,
grouping and ungrouping, moving and deleting several objects, rubber-band selection and the shadow rows of the
properties dialog, saved and read back in both formats. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of
from test_editor_objects_e2e import FORMATS, client_rect, draw, items, long_document, paragraph_point, read_back, set_dialog

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def open_page(chrome, server, tmp_path, hwp, name="d3"):
    path = long_document(tmp_path / (name + (".hwp" if hwp else ".hwpx")), hwp)
    return path, Page(chrome, server, path)


def full_items(page: Page) -> list[dict]:
    """Every shape item of the document with the model fields these tests look at."""
    return page.c.js("""(() => { const out = [];
      const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'shape') out.push({c: it.c, oid: it.oid,
        type: it.shape.type, shape: it.shape, width: it.width, height: it.height, pos: it.pos}); } };
      walk(editor.doc.sections[0].paragraphs); return out; })()""")


def rect_of(page: Page, ctrl: str) -> dict:
    return client_rect(page, ctrl)


def make_two_rects(chrome, page):
    x0, y0 = paragraph_point(page, 0, 100, 10)
    draw(page, "rect", x0, y0, x0 + 120, y0 + 60)
    draw(page, "ellipse", x0 + 220, y0 + 20, x0 + 340, y0 + 90)
    return x0, y0


# -- tools ---------------------------------------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("arc_type", ["NORMAL", "PIE", "CHORD"])
def test_arc_tool_makes_an_arc_of_the_chosen_kind(server, chrome, tmp_path, hwp, arc_type):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = paragraph_point(page, 0, 150, 12)
    page.c.js("document.querySelector('#sb-arc').click()")
    assert page.c.js("editor.tool") == "arc"
    page.c.drag(x0, y0, x0 + 160, y0 + 80)
    page.c.wait("!!document.querySelector('#draw3-dialog')")
    page.c.js(f"""(() => {{ const s = document.querySelector('#d3-arc'); s.value = '{arc_type}';
      s.dispatchEvent(new Event('change', {{bubbles: true}})); document.querySelector('#draw3-ok').click(); }})()""")
    page.c.wait("!document.querySelector('#draw3-dialog')")
    (arc,) = full_items(page)
    assert arc["type"] == "arc" and arc["shape"]["arcType"] == arc_type and arc["oid"]
    assert arc["shape"]["arc"] == [0, 0, 0, arc["height"], arc["width"], 0]
    box = rect_of(page, arc["c"])
    assert abs(box["w"] - 160) < 3 and abs(box["h"] - 80) < 3
    assert page.c.js("document.querySelectorAll('.page path').length") >= 1
    page.save()
    assert page.errors() == []
    (saved,) = shapes_of(read_back(path, hwp))
    assert saved["shape"]["type"] == "arc" and saved["shape"]["arcType"] == arc_type


@FORMATS
def test_polygon_and_curve_tools(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = paragraph_point(page, 0, 100, 10)
    # a polygon: three clicks, a double click on the fourth point ends it
    page.c.js("document.querySelector('#sb-polygon').click()")
    for dx, dy in ((0, 80), (60, 0), (120, 80)):
        page.c.click(x0 + dx, y0 + dy)
    assert page.c.js("editor.poly.pts.length") == 3
    page.c.click(x0 + 60, y0 + 160)
    page.c.click(x0 + 60, y0 + 160, count=2)
    assert page.c.js("editor.tool") is None and page.c.js("editor.poly") is None
    # the curve: Enter ends it; Esc would cancel
    page.c.js("document.querySelector('#sb-curve').click()")
    cx, cy = x0 + 300, y0
    for dx, dy in ((0, 80), (40, 0), (80, 80), (120, 10)):
        page.c.click(cx + dx, cy + dy)
    page.c.key("Enter")
    assert page.c.js("editor.tool") is None
    page.c.js("document.querySelector('#sb-polygon').click()")
    page.c.click(x0, y0 + 300)
    page.c.key("Escape")
    assert page.c.js("editor.tool") is None and page.c.js("editor.poly") is None
    got = full_items(page)
    assert [g["type"] for g in got] == ["polygon", "curve"]
    assert len(got[0]["shape"]["points"]) == 4 and got[0]["shape"]["closed"]
    assert len(got[1]["shape"]["points"]) == 4 and got[1]["shape"]["segs"] == [1, 1, 1]
    page.save()
    assert page.errors() == []
    saved = shapes_of(read_back(path, hwp))
    assert [s["shape"]["type"] for s in saved] == ["polygon", "curve"]
    assert len(saved[0]["shape"]["points"]) >= 4 and saved[1]["shape"]["segs"] == [1, 1, 1]


@FORMATS
def test_text_art_dialog(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = paragraph_point(page, 0, 100, 10)
    page.c.js("document.querySelector('#sb-textart').click()")
    page.c.drag(x0, y0, x0 + 300, y0 + 90)
    page.c.wait("!!document.querySelector('#draw3-dialog')")
    page.c.js("""(() => { const set = (id, v) => { const e = document.querySelector('#' + id); e.value = v;
      e.dispatchEvent(new Event('change', {bubbles: true})); };
      set('d3-text', '안녕 글맵시'); set('d3-shape', 'ARCH_UP'); set('d3-font', '맑은 고딕');
      document.querySelector('#draw3-ok').click(); })()""")
    page.c.wait("!document.querySelector('#draw3-dialog')")
    (art,) = full_items(page)
    ta = art["shape"]["textart"]
    assert (ta["text"], ta["textShape"], ta["fontName"]) == ("안녕 글맵시", "ARCH_UP", "맑은 고딕")
    assert page.c.js("document.querySelectorAll('.page textPath').length") == 1
    page.save()
    assert page.errors() == []
    (saved,) = shapes_of(read_back(path, hwp))
    back = saved["shape"]["textart"]
    assert (back["text"], back["textShape"], back["fontName"], back["align"]) == ("안녕 글맵시", "ARCH_UP", "맑은 고딕", "CENTER")


@FORMATS
def test_shadow_in_the_properties_dialog(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = paragraph_point(page, 0, 100, 10)
    draw(page, "rect", x0, y0, x0 + 150, y0 + 70)
    (rect,) = items(page, "shape")
    page.c.js(f"editor.selectObject('{rect['c']}'); editor.openObjectDialog()")
    page.c.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, shadow="PARELLEL_RIGHTBOTTOM", **{"shadow-color": "#808080", "shadow-x": "1", "shadow-y": "2", "shadow-a": "30"})
    (got,) = full_items(page)
    sh = got["shape"]["shadow"]
    assert sh["type"] == "PARELLEL_RIGHTBOTTOM" and sh["color"] == "#808080" and sh["alpha"] == 30
    assert abs(sh["offsetX"] - 283) <= 1 and abs(sh["offsetY"] - 567) <= 1
    # drawn twice: the shadow copy first
    assert page.c.js("document.querySelectorAll('.page g[opacity]').length") == 1
    page.save()
    (saved,) = shapes_of(read_back(path, hwp))
    assert saved["shape"]["shadow"]["type"] == "PARELLEL_RIGHTBOTTOM" and saved["shape"]["shadow"]["alpha"] == 30
    # reopened: the dialog shows it; turning it off removes it
    page = Page(chrome, server, path)
    (again,) = items(page, "shape")
    page.c.js(f"editor.selectObject('{again['c']}'); editor.openObjectDialog()")
    page.c.wait("!!document.querySelector('#object-dialog')")
    assert page.c.js("document.querySelector('#od-shadow').value") == "PARELLEL_RIGHTBOTTOM"
    set_dialog(page, shadow="NONE")
    page.save()
    (off,) = shapes_of(read_back(path, hwp))
    assert "shadow" not in off["shape"]


# -- connect lines ------------------------------------------------------------------------------------------


@FORMATS
def test_connect_line_between_two_shapes_follows_when_one_moves(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = make_two_rects(chrome, page)
    a, b = full_items(page)
    ra, rb = rect_of(page, a["c"]), rect_of(page, b["c"])
    page.c.js("document.querySelector('#sb-conn-type').value = 'STRAIGHT_ONEWAY'")
    page.c.js("document.querySelector('#sb-connect').click()")
    assert page.c.js("editor.tool") == "connect"
    # from the right side of the first shape to the left side of the second
    page.c.drag(ra["x"] + ra["w"] - 3, ra["y"] + ra["h"] / 2, rb["x"] + 3, rb["y"] + rb["h"] / 2)
    assert page.c.js("editor.tool") is None
    got = full_items(page)
    (conn,) = [g for g in got if g["type"] == "connectLine"]
    assert conn["shape"]["start"] == {"ref": a["oid"], "idx": 3} and conn["shape"]["end"] == {"ref": b["oid"], "idx": 1}
    assert conn["shape"]["connType"] == "STRAIGHT_ONEWAY"
    assert page.c.js("document.querySelectorAll('.page polygon').length") >= 1  # the arrow head
    page.save()
    assert page.errors() == []
    saved = shapes_of(read_back(path, hwp))
    kinds = {s["shape"]["type"]: s for s in saved}
    assert kinds["connectLine"]["shape"]["start"] == {"ref": kinds["rect"]["oid"], "idx": 3}
    assert kinds["connectLine"]["shape"]["end"] == {"ref": kinds["ellipse"]["oid"], "idx": 1}

    # reopened: moving the ellipse with the arrow keys moves the end of the connect line with it
    page = Page(chrome, server, path)
    got = {g["type"]: g for g in full_items(page)}
    before = got["connectLine"]["height"]
    page.c.js(f"editor.selectObject('{got['ellipse']['c']}')")
    for _ in range(12):
        page.c.key("ArrowDown")
    moved = {g["type"]: g for g in full_items(page)}
    assert moved["connectLine"]["height"] > before
    page.save()
    assert page.errors() == []
    final = {s["shape"]["type"]: s for s in shapes_of(read_back(path, hwp))}
    assert final["connectLine"]["height"] == moved["connectLine"]["height"]
    assert final["connectLine"]["shape"]["end"]["ref"] == final["ellipse"]["oid"]


# -- groups -------------------------------------------------------------------------------------------------


@FORMATS
def test_group_move_and_ungroup(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = make_two_rects(chrome, page)
    a, b = full_items(page)
    ra, rb = rect_of(page, a["c"]), rect_of(page, b["c"])
    # Shift+click selects the second object besides the first; the toolbar group button groups them
    page.c.js(f"editor.selectObject('{a['c']}')")
    page.c.click(rb["x"] + rb["w"] / 2, rb["y"] + 2, shift=True)
    assert page.c.js("editor.multi.length") == 2
    assert page.c.js("document.querySelectorAll('.overlay rect.multi').length") == 2
    page.c.js("document.querySelector('#sb-group').click()")
    (group,) = full_items(page)
    assert group["type"] == "container" and [k["type"] for k in group["shape"]["children"]] == ["rect", "ellipse"]
    box = rect_of(page, group["c"])
    assert box["x"] == pytest.approx(ra["x"], abs=2) and box["x"] + box["w"] == pytest.approx(rb["x"] + rb["w"], abs=2)

    # dragging the group moves both
    before = box
    page.c.drag(box["x"] + 3, box["y"] + box["h"] / 2, box["x"] + 63, box["y"] + box["h"] / 2)
    after = rect_of(page, group["c"])
    assert after["x"] - before["x"] == pytest.approx(60, abs=3)

    # scaling the group scales its children
    page.c.js(f"editor.setObject('{group['c']}', {{width: {group['width'] * 2}, height: {group['height']}}})")
    scaled = full_items(page)[0]["shape"]
    assert scaled["m"][0] == pytest.approx(2.0)
    page.save()
    assert page.errors() == []
    (saved,) = shapes_of(read_back(path, hwp))
    assert saved["shape"]["type"] == "container" and len(saved["shape"]["children"]) == 2
    assert saved["width"] == group["width"] * 2

    # ungroup with U in a reopened document: two ordinary shapes at the places the children were drawn
    page = Page(chrome, server, path)
    (g2,) = full_items(page)
    page.c.js(f"editor.selectObject('{g2['c']}')")
    gbox = rect_of(page, g2["c"])
    page.c.key("u")
    got = full_items(page)
    assert [g["type"] for g in got] == ["rect", "ellipse"]
    r1 = rect_of(page, got[0]["c"])
    r2 = rect_of(page, got[1]["c"])
    assert r1["x"] == pytest.approx(gbox["x"], abs=2) and r2["x"] + r2["w"] == pytest.approx(gbox["x"] + gbox["w"], abs=3)
    assert r2["w"] > rb["w"] * 1.8  # the scaling of the group stayed with the child
    page.save()
    assert page.errors() == []
    final = shapes_of(read_back(path, hwp))
    assert [s["shape"]["type"] for s in final] == ["rect", "ellipse"]


@FORMATS
def test_rubber_band_selection_and_delete_several(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    x0, y0 = make_two_rects(chrome, page)
    page.c.js("editor.setSel({list: 's0', para: 1, off: 0}, {list: 's0', para: 1, off: 0})")
    page.c.js("document.querySelector('#sb-select').click()")
    assert page.c.js("editor.tool") == "select"
    page.c.drag(x0 - 20, y0 - 10, x0 + 420, y0 + 130)
    assert page.c.js("editor.multi.length") == 2 and page.c.js("editor.tool") is None
    # all selected objects move with the arrow keys, and G / the context menu group them
    before = [rect_of(page, c)["y"] for c in page.c.js("editor.multi")]
    page.c.key("ArrowDown")
    page.c.key("ArrowDown")
    after = [rect_of(page, c)["y"] for c in page.c.js("editor.multi")]
    assert all(b - a == pytest.approx(2 * 7200 / 25.4 * page.c.js("editor.scale()"), abs=2) for a, b in zip(before, after))
    page.c.key("Delete")
    assert full_items(page) == []
    page.c.js("editor.undo()")
    assert len(full_items(page)) == 2
    page.save()
    assert page.errors() == []
    assert len(shapes_of(read_back(path, hwp))) == 2
