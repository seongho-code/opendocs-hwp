"""Line ends in the browser (headless Chrome): a drawn connector gets its arrow, the properties dialog sets the two
ends and keeps the connector type in step, undo takes it back, both formats. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from test_editor_draw3_e2e import full_items, make_two_rects, open_page, rect_of
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of
from test_editor_objects_e2e import FORMATS, draw, paragraph_point, read_back, set_dialog

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

HEADS = "document.querySelectorAll('.page .lineend').length"


def only(page, typ):
    (found,) = [g for g in full_items(page) if g["type"] == typ]
    return found


def saved(path, hwp, typ):
    (found,) = [s for s in shapes_of(read_back(path, hwp)) if s["shape"]["type"] == typ]
    return found["shape"]


def dialog(page, ctrl, **values):
    page.c.js(f"editor.selectObject('{ctrl}'); editor.openObjectDialog()")
    set_dialog(page, **values)


@FORMATS
def test_connector_arrow_and_dialog(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp, "ends")
    make_two_rects(chrome, page)
    a, b = full_items(page)
    ra, rb = rect_of(page, a["c"]), rect_of(page, b["c"])
    page.c.js("document.querySelector('#sb-conn-type').value = 'STRAIGHT_ONEWAY'; document.querySelector('#sb-connect').click()")
    page.c.drag(ra["x"] + ra["w"] - 3, ra["y"] + ra["h"] / 2, rb["x"] + 3, rb["y"] + rb["h"] / 2)
    arrow = {"style": "ARROW", "size": "MEDIUM_MEDIUM", "filled": True}
    assert only(page, "connectLine")["shape"]["line"]["tail"] == arrow and page.c.js(HEADS) == 1
    page.save()
    assert page.errors() == []
    assert saved(path, hwp, "connectLine")["line"]["tail"] == arrow

    # changing the type sets the heads
    ctrl = only(page, "connectLine")["c"]
    dialog(page, ctrl, **{"conn": "STRAIGHT_BOTH"})
    assert page.c.js(HEADS) == 2
    # changing the heads keeps the type
    ctrl = only(page, "connectLine")["c"]
    dialog(page, ctrl, **{"head": "NORMAL:1", "tail": "EMPTY_CIRCLE:0", "tail-size": "LARGE_SMALL"})
    sh = only(page, "connectLine")["shape"]
    assert sh["connType"] == "STRAIGHT_ONEWAY" and "head" not in sh["line"]
    assert sh["line"]["tail"] == {"style": "EMPTY_CIRCLE", "size": "LARGE_SMALL", "filled": False}
    page.save()
    assert page.errors() == []
    back = saved(path, hwp, "connectLine")
    assert back["line"]["tail"] == sh["line"]["tail"] and "head" not in back["line"] and back["connType"] == "STRAIGHT_ONEWAY"
    page.c.js("editor.undo()")
    assert page.c.js(HEADS) == 2 and only(page, "connectLine")["shape"]["connType"] == "STRAIGHT_BOTH"
    page.save()
    assert page.errors() == []
    assert set(saved(path, hwp, "connectLine")["line"]) >= {"head", "tail"}
    ctrl = only(page, "connectLine")["c"]
    dialog(page, ctrl, **{"conn": "STRAIGHT_NOARROW"})
    assert page.c.js(HEADS) == 0


@FORMATS
def test_heads_of_a_line(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp, "line")
    x0, y0 = paragraph_point(page, 0, 100, 40)
    draw(page, "line", x0, y0, x0 + 200, y0)
    assert page.c.js(HEADS) == 0
    dialog(page, only(page, "line")["c"], **{"head": "EMPTY_BOX:1", "tail": "SPEAR:1"})
    assert page.c.js(HEADS) == 2
    page.save()
    assert page.errors() == []
    line = saved(path, hwp, "line")["line"]
    assert line["head"]["style"] == "EMPTY_BOX" and line["tail"]["style"] == "SPEAR"
    again = Page(chrome, server, path)
    assert again.c.js(HEADS) == 2
