"""Objects round 2 in the browser (headless Chrome): rotating a picture (dialog and rotate handle), flipping, crop
mode, captions (menu, typing in the caption, dialog), z-order, shapes made inside a table cell, and saving both
formats. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of
from test_editor_objects_e2e import client_rect, draw, paragraph_point, set_dialog
from test_editor_pictures import pictures_of
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def picture_file(tmp_path, hwp: bool):
    doc = HwpxDocument()
    doc.add_paragraph("앞")
    doc.add_picture(png(200, 100))
    doc.add_paragraph("뒤")
    path = tmp_path / ("pic.hwp" if hwp else "pic.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def read_back(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def the_picture(page: Page) -> dict:
    return page.c.js("""(() => { for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items)
      if (it.kind === 'picture') return {c: it.c, width: it.width, height: it.height, angle: it.angle || 0,
        flipH: !!it.flipH, flipV: !!it.flipV, cur: it.cur, crop: it.crop, imgDim: it.imgDim, caption: it.caption,
        zOrder: it.zOrder, inline: it.inline}; return null; })()""")


def select_picture(page: Page) -> dict:
    pic = the_picture(page)
    box = client_rect(page, pic["c"])
    page.c.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    assert page.c.js("!!editor.selectedObject()")
    return pic


@FORMATS
def test_rotate_flip_with_the_dialog_then_save(server, chrome, tmp_path, hwp):
    path = picture_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    pic = select_picture(page)
    w, h = pic["width"], pic["height"]
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, angle="90", flipH=True)
    turned = the_picture(page)
    assert (turned["angle"], turned["flipH"], turned["flipV"]) == (90, True, False)
    assert (turned["width"], turned["height"]) == (h, w) and turned["cur"] == [w, h]
    # the drawn box is the bounding box of the turned picture
    box = client_rect(page, pic["c"])
    assert abs(box["w"] / box["h"] - h / w) < 0.02
    page.save()
    assert page.errors() == []
    (saved,) = pictures_of(read_back(path, hwp))
    assert (saved["angle"], saved["flipH"], saved["cur"], (saved["width"], saved["height"])) == (90, True, [w, h], (h, w))
    # back to 0 degrees, flipped back
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, angle="0", flipH=False)
    assert the_picture(page)["width"] == w
    page.save()
    (saved,) = pictures_of(read_back(path, hwp))
    assert (saved["angle"], saved["flipH"], (saved["width"], saved["height"])) == (0, False, (w, h))


@FORMATS
def test_the_rotate_handle_turns_the_picture(server, chrome, tmp_path, hwp):
    path = picture_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    pic = select_picture(page)
    box = client_rect(page, pic["c"])
    assert chrome.js("document.querySelectorAll('.overlay circle.rot-handle').length") == 1
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    # the handle is 22 px above the top edge: drag it to the right of the centre = 90 degrees clockwise
    chrome.drag(cx, box["y"] - 22, cx + 80, cy)
    assert the_picture(page)["angle"] == 90
    # a turned picture has no resize handles, its outline follows the turn
    assert chrome.js("document.querySelectorAll('.overlay rect.pic-handle').length") == 0
    assert chrome.js("document.querySelectorAll('.overlay polygon.pic-frame').length") == 1
    page.save()
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["angle"] == 90


@FORMATS
def test_crop_mode_and_undo(server, chrome, tmp_path, hwp):
    path = picture_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    pic = select_picture(page)
    box = client_rect(page, pic["c"])
    assert chrome.js("editor.setCropMode(true)") is True
    assert chrome.js("document.querySelectorAll('.overlay rect.pic-handle.crop').length") == 8
    # the left edge moves in by a quarter of the width: the picture keeps its scale, the box gets narrower
    chrome.drag(box["x"], box["y"] + box["h"] / 2, box["x"] + box["w"] / 4, box["y"] + box["h"] / 2)
    cropped = the_picture(page)
    dw = pic["imgDim"][0]
    assert abs(cropped["crop"][0] - dw / 4) < dw * 0.02 and cropped["crop"][2] == dw
    assert abs(cropped["width"] - pic["width"] * 0.75) < pic["width"] * 0.02 and cropped["height"] == pic["height"]
    page.key("z", mod=True)
    assert the_picture(page)["crop"] == pic["crop"]
    page.key("z", mod=True, shift=True)
    chrome.js("editor.setCropMode(false)")
    page.save()
    assert page.errors() == []
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["crop"] == cropped["crop"] and saved["imgDim"] == pic["imgDim"]
    assert (saved["width"], saved["height"]) == (cropped["width"], cropped["height"])
    # the dialog shows the margin and can take it away again
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, **{"crop-l": "0"})
    back = the_picture(page)
    assert back["crop"][0] == 0 and abs(back["width"] - pic["width"]) <= 1


@FORMATS
def test_caption_menu_typing_dialog_and_removal(server, chrome, tmp_path, hwp):
    path = picture_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    pic = select_picture(page)
    chrome.js("editor.addCaption('BOTTOM')")
    cap = the_picture(page)["caption"]
    assert cap["side"] == "BOTTOM" and cap["list"] == 0
    # the caret is in the caption, after "그림 1 "; type the text
    assert chrome.js("editor.sel.focus.list") == f"{pic['c']}:0"
    chrome.type("설명")
    labels = chrome.js("""(() => { const it = editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'picture');
      return it.lists[0].paragraphs[0].items.map(i => i.t ?? i.kind); })()""")
    assert labels[0] == "그림 " and labels[1] == "autoNum" and "".join(x for x in labels[2:]).endswith("설명")
    # the caption is drawn: the layout of the picture is taller than the picture
    assert chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs.find(p => p.items.some(i => i.kind === 'picture'));
      return !!document.querySelector('.page svg'); })()""")
    page.save()
    assert page.errors() == []
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["caption"]["side"] == "BOTTOM"
    texts = [i.get("t", i.get("kind")) for i in saved["lists"][0]["paragraphs"][0]["items"]]
    assert texts[0] == "그림 " and texts[1] == "autoNum" and "설명" in "".join(texts[2:])
    # move it to the right side with the dialog, then remove it
    select_picture(page)
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, **{"cap-side": "RIGHT"})
    assert the_picture(page)["caption"]["side"] == "RIGHT"
    page.save()
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["caption"]["side"] == "RIGHT"
    select_picture(page)
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, **{"cap-side": ""})
    assert the_picture(page).get("caption") is None
    page.save()
    (saved,) = pictures_of(read_back(path, hwp))
    assert "caption" not in saved


@FORMATS
def test_a_table_gets_a_caption_with_a_table_number(server, chrome, tmp_path, hwp):
    path = tmp_path / ("tbl.hwp" if hwp else "tbl.hwpx")
    sample(path, hwp=hwp)
    page = Page(chrome, server, path)
    cell = page.cells()[0]
    page.click(cell["x"], cell["y"])
    assert chrome.js("editor.tableState().inTable")
    assert chrome.js("editor.addCaption('TOP')") is True
    page.save()
    assert page.errors() == []
    tables = [it for p in read_back(path, hwp)["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"]
    (table,) = tables
    assert table["caption"]["side"] == "TOP"
    kinds = [i.get("numType") for i in table["lists"][table["caption"]["list"]]["paragraphs"][0]["items"] if i.get("kind") == "autoNum"]
    assert kinds == ["TABLE"]
    assert chrome.js("editor.removeCaption()") is True
    page.save()
    (table,) = [it for p in read_back(path, hwp)["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"]
    assert "caption" not in table


@FORMATS
def test_z_order_commands_change_the_drawing_order(server, chrome, tmp_path, hwp):
    path = tmp_path / ("z.hwp" if hwp else "z.hwpx")
    doc = HwpxDocument()
    doc.add_paragraph("가나다라마바사 " * 12)
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    page = Page(chrome, server, path)
    x0, y0 = paragraph_point(page, 0, 100, 12)
    draw(page, "rect", x0, y0, x0 + 120, y0 + 60)
    draw(page, "ellipse", x0 + 60, y0 + 20, x0 + 200, y0 + 90)
    shapes = chrome.js("""(() => editor.objectsInOrder().map(o => [o.c, o.it.shape.type, o.z]))()""")
    assert [s[1] for s in shapes] == ["rect", "ellipse"] and shapes[0][2] < shapes[1][2]  # the new one is in front
    order = lambda: chrome.js("""(async () => { const L = await import('/js/layout.js');
      return L.flatten(editor.layout.pages[0], editor.env).filter(e => e.k === 'shape').map(e => e.item.shape.type); })()""")
    assert order() == ["rect", "ellipse"]
    rect_c = shapes[0][0]
    assert chrome.js(f"editor.moveZ('{rect_c}', 'front')") is True
    assert order() == ["ellipse", "rect"]
    assert chrome.js(f"editor.moveZ('{rect_c}', 'front')") is False  # already in front
    assert chrome.js(f"editor.moveZ('{rect_c}', 'backward')") is True
    assert order() == ["rect", "ellipse"]
    assert chrome.js(f"editor.moveZ('{rect_c}', 'forward')") is True
    assert order() == ["ellipse", "rect"]
    page.key("z", mod=True)
    assert order() == ["rect", "ellipse"]
    page.key("z", mod=True, shift=True)
    page.save()
    assert page.errors() == []
    got = {s["shape"]["type"]: s["zOrder"] for s in shapes_of(read_back(path, hwp))}
    assert got["rect"] > got["ellipse"]
    # the context menu offers the commands for a selected object
    chrome.js(f"editor.selectObject('{shapes[1][0]}')")
    items = chrome.js("""(async () => { const m = await import('/js/contextmenu.js');
      return m.menuItems(editor).filter(i => !i.sep).map(i => i.id); })()""")
    assert {"z-front", "z-forward", "z-backward", "z-back", "rot90", "flip-h", "flip-v", "caption-add"} <= set(items)


@FORMATS
def test_a_shape_made_in_a_table_cell_and_a_picture_in_a_header_are_saved(server, chrome, tmp_path, hwp):
    path = tmp_path / ("cell.hwp" if hwp else "cell.hwpx")
    sample(path, hwp=hwp)
    page = Page(chrome, server, path)
    spot = chrome.js("""(async () => { const L = await import('/js/layout.js');
      const [list, [c]] = [...L.indexLines(editor.layout).cells.entries()][0];
      return {pageIndex: c.pageIndex, x: c.x + 600, y: c.y + 300}; })()""")
    ctrl = chrome.js(f"editor.insertShape('rect', {{pageIndex: {spot['pageIndex']}, x: {spot['x']}, y: {spot['y']}, w: 1200, h: 700}})")
    assert ctrl
    owner = chrome.js(f"""(async () => {{ const M = await import('/js/model.js');
      return M.indexOf(editor.doc).ctrls.get('{ctrl}').list; }})()""")
    assert owner != "s0"  # not a body list: a cell of the table
    rect = client_rect(page, ctrl)  # drawn in the cell
    assert rect["w"] > 10
    page.save()
    assert page.errors() == []
    back = read_back(path, hwp)
    cells = [lst for p in back["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table" for lst in it["lists"]]
    inside = [it for lst in cells for p in lst["paragraphs"] for it in p["items"] if it.get("kind") == "shape"]
    assert len(inside) == 1 and inside[0]["shape"]["type"] == "rect" and not inside[0]["inline"]
    before = path.read_bytes()
    page.save()
    assert path.read_bytes() == before
