"""A text box whose text does not fit is shown taller (screen, print, hit testing), as 한글 shows it, while the file
keeps its size: looking at or saving a document does not change it. What 한글 does with such boxes: docs/editor-notes.md
[관찰]. Skipped when Chrome is not installed."""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path

import pytest

from cdp import find_chrome
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import new_shape, pos, shapes_of
from test_editor_ole import with_items
from test_editor_tables import open_doc, para, save

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

# 10pt lines at 160 %, margins of 283: the height a box of n lines needs
NEED = {n: 283 * 2 + 1600 * (n - 1) + 1000 for n in (2, 6, 7)}
LINES = [f"줄{k}" for k in range(1, 7)]
FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def box(tmp: str, x: int = 500, lines: list[str] = LINES, *, height: int = 3000, valign: str = "TOP", **place) -> dict:
    it = new_shape("textbox", tmp, width=8000, height=height, pos=pos(**{"vertOffset": 0, "horzOffset": x, **place}))
    it["lists"][0]["vAlign"] = valign
    it["lists"][0]["paragraphs"] = [para(t, f"{tmp}p{k}") for k, t in enumerate(lines)]
    return it


def make(server, tmp_path, *boxes, hwp: bool = False):  # noqa: F811
    path = tmp_path / ("grow.hwp" if hwp else "grow.hwpx")
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단")
    doc.add_paragraph("둘째 문단")
    path.write_bytes(doc.to_hwp_bytes() if hwp else doc.to_bytes())
    opened = open_doc(server, path)
    save(server, opened, with_items(opened, *boxes))
    return path


# Per object of the drawn pages: the stored height, the shown one and the drawn outline's; and the body lines' y.
SHOWN = """(async () => {
  const L = await import('/js/layout.js');
  const out = {boxes: [], body: []};
  for (const page of editor.layout.pages) for (const e of L.flatten(page, editor.env)) {
    if (e.k === 'shape') out.boxes.push({c: e.item.c, stored: e.item.height, w: e.w, h: e.h, x: e.x, y: e.y});
    if (e.k === 'line' && e.list === 's0') out.body.push(Math.round(e.y));
  }
  return out;
})()"""


def shown(c) -> dict:
    return c.js(SHOWN)


def outlines(c) -> list[float]:
    """The heights of the drawn rectangles of the first page."""
    return c.js("[...editor.pageEls[0].querySelectorAll('rect[stroke=\"#000000\"]')].map(r => +r.getAttribute('height'))")


@FORMATS
def test_overflowing_box_is_shown_taller_and_looking_changes_nothing(server, chrome, tmp_path, hwp):  # noqa: F811
    path = make(server, tmp_path, box("a"), box("b", 10000, valign="CENTER"), box("c", 19500, valign="BOTTOM"),
                box("d", 29000, ["하나", "둘"], height=12000), hwp=hwp)
    data = path.read_bytes()
    page = Page(chrome, server, path)
    c = page.c
    boxes = shown(c)["boxes"]
    assert [b["h"] for b in boxes] == [NEED[6]] * 3 + [12000]  # grown, never shrunk
    assert [b["stored"] for b in boxes] == [3000] * 3 + [12000]
    assert sorted(outlines(c)) == [NEED[6]] * 3 + [12000]
    assert c.js("[editor.dirty, editor.undoStack.length]") == [False, 0]
    page.save()
    assert page.errors() == []
    assert path.read_bytes() == data  # the file keeps the stored sizes


def test_typing_grows_the_box_pushes_what_follows_and_undo_takes_it_back(server, chrome, tmp_path):  # noqa: F811
    path = make(server, tmp_path, box("a", textWrap="TOP_AND_BOTTOM"))
    page = Page(chrome, server, path)
    c = page.c
    before = shown(c)
    ctrl = before["boxes"][0]["c"]
    c.js(f"""(async () => {{ const lst = '{ctrl}:0';
      editor.setSel({{list: lst, para: 5, off: 2}}); editor.focus(); return 1; }})()""")
    page.key("Enter")
    c.call("Input.insertText", text="일곱째")
    c.wait("editor.dirty")
    after = shown(c)
    assert after["boxes"][0]["h"] == NEED[7] and after["boxes"][0]["stored"] == 3000
    # the paragraphs after the one the box hangs on moved down with it
    assert after["body"][-1] - before["body"][-1] == NEED[7] - NEED[6]
    while c.js("editor.undoStack.length"):
        c.js("editor.undo(); 1")
    assert shown(c) == before
    c.js("editor.redo(); 1")
    while c.js("editor.redoStack.length"):
        c.js("editor.redo(); 1")
    page.save()
    assert page.errors() == []
    saved = shapes_of(load(path.read_bytes()).export())[0]
    assert saved["height"] == 3000 and len(saved["lists"][0]["paragraphs"]) == 7


def test_selection_and_clicks_use_the_grown_box_and_sizing_keeps_the_stored_height(server, chrome, tmp_path):  # noqa: F811
    path = make(server, tmp_path, box("a", vertRelTo="PAGE", horzRelTo="PAGE", vertOffset=2000))
    page = Page(chrome, server, path)
    c = page.c
    ctrl = shown(c)["boxes"][0]["c"]
    rect = c.js(f"editor.objectRect({ctrl!r})")
    assert rect["h"] == NEED[6]
    c.js(f"editor.selectObject({ctrl!r}); editor.focus(); 1")

    def point(fx: float, fy: float) -> list[float]:
        return c.js(f"""(() => {{ const r = editor.objectRect({ctrl!r}); const s = editor.scale();
          const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
          return [el.left + (r.x + r.w * {fx}) * s, el.top + (r.y + r.h * {fy}) * s]; }})()""")

    def item() -> list[int]:
        return c.js(f"(() => {{ const i = editor.selectedObject().item; return [i.width, i.height]; }})()")

    # a press and release on the bottom handle changes nothing
    x, y = point(0.5, 1)
    c.drag(x, y, x, y)
    assert item() == [8000, 3000] and not c.js("editor.dirty")
    # the side handle changes the width only
    x, y = point(1, 0.5)
    c.drag(x, y, x + 60, y)
    width, height = item()
    assert width > 8000 and height == 3000
    # the bottom handle gives the box the height it is dragged to
    x, y = point(0.5, 1)
    c.drag(x, y, x, y + 80)
    assert item()[1] > NEED[6]
    assert shown(c)["boxes"][0]["h"] == item()[1]
    assert page.errors() == []


def test_boxes_that_keep_their_size(server, chrome, tmp_path):  # noqa: F811
    vertical = box("v", 500, ["세로"] * 8)
    vertical["lists"][0]["textDir"] = "VERTICAL"
    first, last = box("a", 10000, ["낱말 " * 60]), box("b", 19500, [""])
    first["shape"]["text"]["link"] = {"id": 1, "next": 2}
    last["shape"]["text"]["link"] = {"id": 2, "next": 0}
    path = make(server, tmp_path, vertical, first, last, box("p", 29000))
    # 크기 보호 (hp:sz protect): the last box
    with zipfile.ZipFile(path) as z:
        parts = [(i, z.read(i.filename)) for i in z.infolist()]
    path = tmp_path / "protected.hwpx"  # a new name: the server keeps the document it has open
    with zipfile.ZipFile(path, "w") as z:
        for info, data in parts:
            if info.filename == "Contents/section0.xml":
                head, sep, tail = data.decode().rpartition('protect="0"')
                data = (head + 'protect="1"' + tail).encode()
            z.writestr(info, data)
    page = Page(chrome, server, path)
    boxes = shown(page.c)["boxes"]
    # vertical text, a linked box with a next one and a box of protected size keep 3000; the chain's last box grows
    assert [b["h"] for b in boxes if b["h"] == 3000] == [3000] * 3
    assert boxes[2]["h"] > 3000 and boxes[2]["stored"] == 3000
    assert page.errors() == []


def test_round_and_turned_outlines_stretch_with_the_box(server, chrome, tmp_path):  # noqa: F811
    turned = box("t", 12000)
    turned.update(angle=180, cur=[8000, 3000])
    round_box = box("r", 500)
    round_box["shape"]["radius"] = 50
    page = Page(chrome, server, make(server, tmp_path, round_box, turned))
    c = page.c
    assert [b["h"] for b in shown(c)["boxes"]] == [NEED[6]] * 2
    heights = c.js("""[...editor.pageEls[0].querySelectorAll('rect[stroke="#000000"], polygon[stroke="#000000"]')]
        .map(e => Math.round(e.getBBox().height))""")
    assert heights == [NEED[6]] * 2
    assert page.errors() == []


def test_print_uses_the_grown_box(server, chrome, tmp_path):  # noqa: F811
    page = Page(chrome, server, make(server, tmp_path, box("a")))
    c = page.c
    c.js("window.printApi.preparePrint({})")
    drawn = c.js("[...document.querySelectorAll('#print-root rect[stroke=\"#000000\"]')].map(r => +r.getAttribute('height'))")
    c.js("window.printApi.cleanupPrint(); 1")
    assert drawn == [NEED[6]]


def test_text_boxes_of_the_sample_documents_keep_their_size(server, chrome):  # noqa: F811
    """한글 saved these: their boxes already fit (or are already stretched), so no drawing may be stretched."""
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    if not root or not Path(root).is_dir():
        pytest.skip("OPENDOCS_HWP_SAMPLES not set")
    seen = 0
    for path in sorted(Path(root).rglob("*.hwp*")):
        data = path.read_bytes()
        try:
            if data[:2] == b"PK":
                with zipfile.ZipFile(path) as z:
                    if not any(re.search(rb"drawText", z.read(n)) for n in z.namelist() if "section" in n):
                        continue
            elif "글상자" not in path.name:
                continue
        except zipfile.BadZipFile:
            continue
        page = Page(chrome, server, path)
        grown = page.c.js("""(async () => {
          const L = await import('/js/layout.js');
          return editor.layout.pages.flatMap(p => L.flatten(p, editor.env)).filter(e => e.k === 'shape' && e.grow > 1.001).length; })()""")
        assert grown == 0, path.name
        seen += 1
    assert seen
