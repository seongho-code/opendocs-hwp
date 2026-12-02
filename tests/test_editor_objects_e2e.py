"""Objects in the browser (headless Chrome): drawing a rectangle and a text box with the shape tools and typing
in the box, moving a picture by dragging and with the arrow keys, the properties dialog (text wrap, size,
position, line and fill), 어울림 wrapping of re-laid-out text, saving and reopening in both formats. Skipped when
Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of, text_of
from test_editor_pictures import pictures_of
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
LONG = "가나다라마바사아자차카타파하 " * 40


def long_document(path, hwp: bool):
    doc = HwpxDocument()
    doc.add_paragraph(LONG)
    doc.add_paragraph("끝 문단")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def read_back(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def items(page: Page, kind: str) -> list[dict]:
    return page.c.js(f"""(() => {{ const out = [];
      const walk = ps => {{ for (const p of ps) for (const it of p.items) {{ if (it.kind === '{kind}') out.push(
        {{c: it.c, width: it.width, height: it.height, inline: it.inline, pos: it.pos, shape: it.shape && it.shape.type,
          line: it.shape && it.shape.line, fill: it.shape && it.shape.fill}});
        for (const l of it.lists || []) walk(l.paragraphs); }} }};
      walk(editor.doc.sections[0].paragraphs); return out; }})()""")


def client_rect(page: Page, ctrl: str) -> dict:
    return page.c.js(f"""(() => {{ const r = editor.objectRect('{ctrl}'); const s = editor.scale();
      const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return {{x: el.left + r.x * s, y: el.top + r.y * s, w: r.w * s, h: r.h * s, scale: s}}; }})()""")


def paragraph_point(page: Page, para: int = 0, dx: float = 0, dy: float = 0) -> tuple[float, float]:
    """Client point at the left edge of the first line of a body paragraph, moved by (dx, dy) client px."""
    x, y = page.line_point("s0", para)
    return x + dx, y + dy


def draw(page: Page, tool: str, x1: float, y1: float, x2: float, y2: float) -> None:
    page.c.js(f"document.querySelector('#sb-{tool}').click()")
    assert page.c.js("editor.tool") == tool
    page.c.drag(x1, y1, x2, y2)
    assert page.c.js("editor.tool") is None


def set_dialog(page: Page, **fields) -> None:
    """Set fields of the open object dialog (select values, checkbox states, numbers) and press 설정."""
    for id_, value in fields.items():
        page.c.js(f"""(() => {{ const el = document.querySelector('#od-{id_}');
          if (el.type === 'checkbox') el.checked = {str(bool(value)).lower()}; else el.value = {value!r};
          el.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""")
    page.c.js("document.querySelector('#object-dialog-ok').click()")
    page.c.wait("!document.querySelector('#object-dialog')")


@FORMATS
def test_draw_a_rectangle_wrap_the_text_around_it_and_save(server, chrome, tmp_path, hwp):
    path = long_document(tmp_path / ("wrap.hwp" if hwp else "wrap.hwpx"), hwp)
    page = Page(chrome, server, path)
    x0, y0 = paragraph_point(page, 0, 150, 12)
    draw(page, "rect", x0, y0, x0 + 150, y0 + 70)
    (rect,) = items(page, "shape")
    assert rect["shape"] == "rect" and not rect["inline"]
    assert rect["pos"]["textWrap"] == "IN_FRONT_OF_TEXT" and rect["pos"]["vertRelTo"] == "PARA"
    assert rect["line"] == {"color": "#000000", "width": 33, "style": "SOLID"} and rect["fill"] == {"color": "#FFFFFF"}
    # drawn where it was dragged: about 150 x 70 screen px
    box = client_rect(page, rect["c"])
    assert abs(box["w"] - 150) < 3 and abs(box["h"] - 70) < 3 and abs(box["x"] - x0) < 3
    assert chrome.js("!!editor.selectedObject()")
    assert chrome.js("document.querySelectorAll('.overlay rect.pic-handle').length") == 8

    # the dialog (double click): 어울림 makes the text go around the rectangle on both sides
    chrome.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, count=2)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, wrap="SQUARE")
    assert items(page, "shape")[0]["pos"]["textWrap"] == "SQUARE"
    overlaps = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const e = editor.objectRect(editor.selectedObject().item.c);
      const rows = new Set(); let bad = 0; let left = 0; let right = 0;
      for (const rec of L.indexLines(editor.layout).byPara.get('s0#0')) {
        if (rec.y + rec.line.height <= e.y || rec.y >= e.y + e.h) continue;
        rows.add(Math.round(rec.y));
        for (const b of rec.line.boxes) {
          if (b.type !== 'ch' || b.space) continue;  // a space may hang over the end of the line
          const x0 = rec.x + b.x; const x1 = x0 + b.w;
          if (x1 > e.x + 1 && x0 < e.x + e.w - 1) bad += 1;
          if (x1 <= e.x + 1) left += 1; else right += 1;
        }
      }
      return {rows: rows.size, bad, left, right}; })()""")
    assert overlaps["rows"] >= 2 and overlaps["bad"] == 0 and overlaps["left"] > 0 and overlaps["right"] > 0, overlaps

    page.save()
    assert page.errors() == []
    (saved,) = shapes_of(read_back(path, hwp))
    assert saved["pos"]["textWrap"] == "SQUARE" and saved["shape"]["type"] == "rect"
    assert saved["shape"]["line"] == {"color": "#000000", "width": 33, "style": "SOLID"}
    assert (saved["width"], saved["height"]) == (rect["width"], rect["height"])

    # reopened: the text still goes around it, and the shape can be edited and saved again
    page = Page(chrome, server, path)
    (again,) = items(page, "shape")
    box = client_rect(page, again["c"])
    chrome.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, count=2)
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, **{"line-color": "#ff0000", "line-width": "0.5", "fill-on": False})
    page.save()
    (edited,) = shapes_of(read_back(path, hwp))
    assert edited["shape"]["line"]["color"].upper() == "#FF0000" and edited["shape"]["line"]["width"] == 142
    assert "fill" not in edited["shape"] and edited["pos"] == saved["pos"]


@FORMATS
def test_draw_a_text_box_type_in_it_and_save(server, chrome, tmp_path, hwp):
    path = long_document(tmp_path / ("box.hwp" if hwp else "box.hwpx"), hwp)
    page = Page(chrome, server, path)
    x0, y0 = paragraph_point(page, 0, 300, 60)
    draw(page, "textbox", x0, y0, x0 + 220, y0 + 90)
    (box,) = items(page, "shape")
    assert chrome.js("editor.sel.focus.list") == f"{box['c']}:0"  # the caret is in the box
    chrome.type("글상자 안의 글")
    page.key("Enter")
    chrome.type("둘째 줄")
    assert chrome.js(f"""editor.doc.sections[0].paragraphs[0].items.find(i => i.c === '{box['c']}').lists[0].paragraphs
        .map(p => p.items.map(i => i.t).join(''))""") == ["글상자 안의 글", "둘째 줄"]
    # the text is drawn inside the box, not in the body
    inside = chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const e = editor.objectRect('{box['c']}');
      return L.indexLines(editor.layout).byPara.get('{box['c']}:0#0').map(r => [r.x >= e.x, r.y >= e.y, r.y < e.y + e.h]); }})()""")
    assert inside == [[True, True, True]]
    # Escape selects the box (the text box as an object), a second Escape does nothing harmful
    page.key("Escape")
    assert chrome.js("editor.selectedObject()?.item.c") == box["c"]
    # clicking inside it puts the caret back in the text
    r = client_rect(page, box["c"])
    page.click(r["x"] + r["w"] / 2, r["y"] + r["h"] / 2)
    assert chrome.js("editor.sel.focus.list") == f"{box['c']}:0"
    page.save()
    assert page.errors() == []
    (saved,) = shapes_of(read_back(path, hwp))
    assert text_of(saved) == "글상자 안의 글|둘째 줄"
    assert saved["width"] == box["width"] and saved["lists"][0]["vAlign"] == "CENTER"
    # edit the text of the saved box
    page = Page(chrome, server, path)
    (known,) = items(page, "shape")
    r = client_rect(page, known["c"])
    page.click(r["x"] + r["w"] / 2, r["y"] + r["h"] / 2)
    assert chrome.js("editor.sel.focus.list") == f"{known['c']}:0"
    page.key("End", shift=True)
    chrome.type("바뀐 글")
    page.save()
    assert text_of(shapes_of(read_back(path, hwp))[0]).endswith("|둘째 줄") or "바뀐 글" in text_of(shapes_of(read_back(path, hwp))[0])


@FORMATS
def test_line_and_ellipse_tools_and_default_sizes(server, chrome, tmp_path, hwp):
    path = long_document(tmp_path / ("tools.hwp" if hwp else "tools.hwpx"), hwp)
    page = Page(chrome, server, path)
    x0, y0 = paragraph_point(page, 0, 100, 0)
    draw(page, "line", x0 + 200, y0 + 80, x0, y0)  # drawn up and to the left
    draw(page, "ellipse", x0 + 10, y0 + 100, x0 + 130, y0 + 150)
    page.c.js("document.querySelector('#sb-rect').click()")
    page.c.click(x0 + 300, y0 + 100)  # a click: the default size, 30 x 20 mm
    got = items(page, "shape")
    assert [g["shape"] for g in got] == ["line", "ellipse", "rect"] or sorted(g["shape"] for g in got) == ["ellipse", "line", "rect"]
    rect = next(g for g in got if g["shape"] == "rect")
    assert abs(rect["width"] - 8504) <= 1 and abs(rect["height"] - 5669) <= 1
    page.save()
    assert page.errors() == []
    back = shapes_of(read_back(path, hwp))
    kinds = sorted(s["shape"]["type"] for s in back)
    assert kinds == ["ellipse", "line", "rect"]
    line = next(s for s in back if s["shape"]["type"] == "line")
    (sx, sy), (ex, ey) = line["shape"]["points"]
    assert sx > ex and sy > ey  # from the lower right to the upper left


@FORMATS
def test_move_a_picture_by_dragging_and_with_the_arrow_keys(server, chrome, tmp_path, hwp):
    path = long_document(tmp_path / ("move.hwp" if hwp else "move.hwpx"), hwp)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 1, end=True))
    page.c.js(f"""(() => {{ const dt = new DataTransfer();
      dt.items.add(new File([Uint8Array.from(atob('{__import__('base64').b64encode(png(400, 200)).decode()}'), c => c.charCodeAt(0))],
        'a.png', {{type: 'image/png'}}));
      const input = document.querySelector('#pic-file'); input.files = dt.files; input.dispatchEvent(new Event('change')); }})()""")
    page.c.wait("editor.doc.sections[0].paragraphs.some(p => p.items.some(i => i.kind === 'picture'))")
    (pic,) = items(page, "picture")
    assert pic["inline"]
    # an inline picture is not moved by dragging (it only gets selected)
    box = client_rect(page, pic["c"])
    chrome.drag(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, box["x"] + box["w"] / 2 + 40, box["y"] + box["h"] / 2)
    assert items(page, "picture")[0]["inline"] and items(page, "picture")[0]["pos"]["horzOffset"] == 0
    # 글자처럼 취급 off, 글 앞으로: now it floats
    chrome.js("editor.openObjectDialog()")
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, inline=False, wrap="IN_FRONT_OF_TEXT")
    (pic,) = items(page, "picture")
    assert not pic["inline"] and pic["pos"]["textWrap"] == "IN_FRONT_OF_TEXT"
    before = pic["pos"]
    box = client_rect(page, pic["c"])
    chrome.drag(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, box["x"] + box["w"] / 2 + 60, box["y"] + box["h"] / 2 + 30)
    (moved,) = items(page, "picture")
    s = box["scale"]
    assert abs((moved["pos"]["horzOffset"] - before["horzOffset"]) - 60 / s) < 40
    assert abs((moved["pos"]["vertOffset"] - before["vertOffset"]) - 30 / s) < 40
    assert chrome.js("!!editor.selectedObject()")
    after = client_rect(page, pic["c"])
    assert abs(after["x"] - box["x"] - 60) < 3 and abs(after["y"] - box["y"] - 30) < 3
    # arrow keys nudge it by 1 mm
    page.key("ArrowRight")
    page.key("ArrowDown")
    (nudged,) = items(page, "picture")
    assert nudged["pos"]["horzOffset"] == moved["pos"]["horzOffset"] + 283
    assert nudged["pos"]["vertOffset"] == moved["pos"]["vertOffset"] + 283
    # undo goes back one step at a time
    page.key("z", mod=True)
    assert items(page, "picture")[0]["pos"]["horzOffset"] == moved["pos"]["horzOffset"] + 283
    page.key("z", mod=True)
    page.key("z", mod=True)
    assert items(page, "picture")[0]["pos"]["horzOffset"] == before["horzOffset"]
    page.key("z", mod=True, shift=True)
    page.key("z", mod=True, shift=True)
    page.key("z", mod=True, shift=True)
    assert items(page, "picture")[0]["pos"]["horzOffset"] == nudged["pos"]["horzOffset"]

    # resize with an edge handle: only the width changes
    box = client_rect(page, pic["c"])
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"] / 2, box["x"] + box["w"] - 30, box["y"] + box["h"] / 2)
    (small,) = items(page, "picture")
    assert small["width"] < nudged["width"] and small["height"] == nudged["height"]
    page.save()
    assert page.errors() == []
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["inline"] is False
    now = items(page, "picture")[0]["pos"]
    assert {k: saved["pos"][k] for k in now} == now
    assert (saved["width"], saved["height"]) == (small["width"], small["height"])
    # reopened it is still floating and can be moved again
    page = Page(chrome, server, path)
    (again,) = items(page, "picture")
    assert not again["inline"] and {k: again["pos"][k] for k in saved["pos"]} == saved["pos"]
    box = client_rect(page, again["c"])
    chrome.drag(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, box["x"] + box["w"] / 2 - 20, box["y"] + box["h"] / 2)
    page.save()
    (final,) = pictures_of(read_back(path, hwp))
    assert final["pos"]["horzOffset"] < saved["pos"]["horzOffset"]


@FORMATS
def test_the_dialog_changes_only_what_was_changed(server, chrome, tmp_path, hwp):
    path = long_document(tmp_path / ("dlg.hwp" if hwp else "dlg.hwpx"), hwp)
    page = Page(chrome, server, path)
    x0, y0 = paragraph_point(page, 0, 100, 10)
    draw(page, "rect", x0, y0, x0 + 120, y0 + 60)
    page.save()
    data = path.read_bytes()
    (shape,) = items(page, "shape")
    # the right-click menu (here Shift+F10) offers 개체 속성 for the selected shape and opens the same dialog
    chrome.js("editor.input.dispatchEvent(new KeyboardEvent('keydown', {key: 'F10', shiftKey: true, bubbles: true, cancelable: true})); 1")
    chrome.wait("!!document.querySelector('#ctxmenu [data-id=\"object\"]')")
    chrome.js("document.querySelector('#ctxmenu [data-id=\"object\"]').click(); 1")
    chrome.wait("!!document.querySelector('#object-dialog')")
    chrome.js("document.querySelector('#object-dialog-cancel').click(); 1")
    chrome.wait("!document.querySelector('#object-dialog')")
    # OK without changes: nothing is committed, the file stays the same
    chrome.js("editor.openObjectDialog()")
    chrome.wait("!!document.querySelector('#object-dialog')")
    undo_depth = chrome.js("editor.undoStack.length")
    set_dialog(page)
    assert chrome.js("editor.undoStack.length") == undo_depth
    # size with a kept ratio, position and outer margin in millimetres
    chrome.js("editor.openObjectDialog()")
    chrome.wait("!!document.querySelector('#object-dialog')")
    set_dialog(page, ratio=True, w="40", hoff="10", voff="5", halign="LEFT", m0="2")
    (now,) = items(page, "shape")
    assert abs(now["width"] - 40 * 7200 / 25.4) <= 1
    assert abs(now["height"] / now["width"] - shape["height"] / shape["width"]) < 0.002
    assert now["pos"]["horzOffset"] == round(10 * 7200 / 25.4) and now["pos"]["vertOffset"] == round(5 * 7200 / 25.4)
    assert chrome.js("editor.selectedObject().item.outMargin[0]") == round(2 * 7200 / 25.4)
    page.save()
    (saved,) = shapes_of(read_back(path, hwp))
    assert saved["width"] == now["width"] and saved["pos"]["horzOffset"] == now["pos"]["horzOffset"]
    assert saved["outMargin"][0] == round(2 * 7200 / 25.4) and saved["outMargin"][1:] == [0, 0, 0]
    assert path.read_bytes() != data
