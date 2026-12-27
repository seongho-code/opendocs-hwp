"""세로쓰기 in the browser (headless Chrome): vertical cells and text boxes are drawn in columns from right to left,
with letters lying or standing as the direction says, on screen and in the print pages. Skipped when Chrome is not
installed."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import new_shape, with_shapes
from test_editor_tables import open_doc, save
from test_hwp5_writer import png
from vertical_lib import table_document, with_cell_directions

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def name(hwp: bool) -> str:
    return "v.hwp" if hwp else "v.hwpx"


def lines(chrome, list_id: str, para: int = 0) -> list[dict]:
    return chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      return (L.indexLines(editor.layout).byPara.get('{list_id}#{para}') || []).map(r => ({{x: r.x, y: r.y, bh: r.bh,
        thick: r.cx1 - r.cx0, vert: r.vert && r.vert.mode, start: r.line.start, end: r.line.end}}));
    }})()""")


def cells(chrome) -> list[dict]:
    return chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      return [...L.indexLines(editor.layout).cells.entries()].map(([list, [c]]) => ({list, x: c.x, y: c.y, w: c.w, h: c.h}));
    })()""")


def turned_back(chrome) -> str:
    """The characters drawn upright (turned back inside their turned line)."""
    return chrome.js("[...document.querySelectorAll('svg.content .vline text[transform*=\"rotate(-90)\"]')]"
                     ".map(t => t.textContent).join('')")


def lying(chrome) -> str:
    return chrome.js("[...document.querySelectorAll('svg.content .vline text:not([transform*=\"rotate(-90)\"])')]"
                     ".map(t => t.textContent).join('')")


@FORMATS
def test_vertical_cells_are_laid_out_in_columns(server, chrome, tmp_path, hwp):
    path = tmp_path / name(hwp)
    table_document(path, hwp, ("VERTICAL",), text="첫 문단\n둘째 문단", width=20000)
    Page(chrome, server, path)
    cell = cells(chrome)[0]
    first, second = lines(chrome, cell["list"], 0)[0], lines(chrome, cell["list"], 1)[0]
    assert first["vert"] == "VERTICAL"
    # the first column is at the right, the next one left of it; both start at the top and run down
    assert second["x"] < first["x"] and second["y"] == first["y"]
    assert first["bh"] > 3 * first["thick"]
    assert cell["x"] <= second["x"] and first["x"] + first["thick"] <= cell["x"] + cell["w"] + 1
    assert cell["y"] <= first["y"] and first["y"] + first["bh"] <= cell["y"] + cell["h"] + 1
    assert chrome.errors() == []


def test_letters_lie_or_stand_as_the_direction_says(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False, ("VERTICAL",), text="가 ABC 12 「나」(다)…、")
    Page(chrome, server, path)
    assert "가" in turned_back(chrome) and "、" in turned_back(chrome)
    assert not set("ABC12「」()…") & set(turned_back(chrome))
    assert set("ABC12「」()…") <= set(lying(chrome))
    path = tmp_path / "standing.hwpx"
    table_document(path, False, ("VERTICALALL",), text="가 ABC 12 「나」(다)…、")
    Page(chrome, server, path)
    assert set("가ABC12나다、") <= set(turned_back(chrome))
    assert set("「」()…") <= set(lying(chrome)) and not set("「」()…") & set(turned_back(chrome))


def test_a_horizontal_document_has_no_turned_text(server, chrome, tmp_path):
    path = tmp_path / "h.hwpx"
    table_document(path, False, ("HORIZONTAL",))
    Page(chrome, server, path)
    assert chrome.js("document.querySelectorAll('svg.content .vline').length") == 0
    assert chrome.js("editor.layout.pages.length") == 1


def test_a_row_grows_until_the_columns_fit_its_width(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False, ("VERTICAL", "HORIZONTAL"), text="세로쓰기로 긴 글을 넣습니다 " * 6, height=3000, width=12000)
    Page(chrome, server, path)
    cell = cells(chrome)[0]
    got = lines(chrome, cell["list"])
    assert len(got) > 1 and cell["h"] > 3000
    assert min(r["x"] for r in got) >= cell["x"] - 1
    assert max(r["y"] + r["bh"] for r in got) <= cell["y"] + cell["h"] + 1


@FORMATS
def test_a_vertical_text_box_and_an_upright_picture(server, chrome, tmp_path, hwp):
    path = tmp_path / "v.hwpx"
    holder = HwpxDocument()
    holder.add_paragraph("본문")
    table = holder.add_table(1, 1, width=20000, treat_as_char=True)
    table.cell(0, 0).paragraphs[0].add_picture(png(40, 20), width=6000, height=3000)
    path.write_bytes(with_cell_directions(holder.to_bytes(), ["VERTICAL"], height=15000))
    opened = open_doc(server, path)
    box = new_shape("textbox", "t", width=12000, height=9000)
    save(server, opened, with_shapes(opened, box, at=2))
    src = zipfile.ZipFile(io.BytesIO(path.read_bytes()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if info.filename.endswith("section0.xml"):
                part = re.sub(rb'(<hp:drawText\b.*?)textDirection="HORIZONTAL"', rb'\1textDirection="VERTICAL"', part,
                              flags=re.S)
            z.writestr(info, part)
    target = tmp_path / ("out.hwp" if hwp else "out.hwpx")  # (a path the session has not opened)
    target.write_bytes(hwpx_to_hwp(out.getvalue()) if hwp else out.getvalue())
    Page(chrome, server, target)
    pic = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return editor.layout.pages.flatMap(p => L.flatten(p, editor.env)).filter(e => e.k === 'picture')
        .map(e => ({x: e.x, y: e.y, w: e.w, h: e.h}))[0]; })()""")
    cell = cells(chrome)[0]
    assert (pic["w"], pic["h"]) == (6000, 3000)  # not turned
    assert cell["x"] <= pic["x"] and pic["x"] + pic["w"] <= cell["x"] + cell["w"]
    assert cell["y"] <= pic["y"] and pic["y"] + pic["h"] <= cell["y"] + cell["h"]
    shape = chrome.js("""(async () => { const L = await import('/js/layout.js');
      const flat = L.flatten(editor.layout.pages[0], editor.env);
      const s = flat.find(e => e.k === 'shape');
      return {x: s.x, y: s.y, w: s.w, h: s.h, lines: flat.filter(e => e.k === 'line' && e.list.startsWith(`${s.item.c}:`))
        .map(e => ({x: e.x, y: e.y, vert: !!e.vert}))}; })()""")
    assert [r["vert"] for r in shape["lines"]] == [True, True]
    right, left = shape["lines"]
    assert shape["x"] < left["x"] < right["x"] < shape["x"] + shape["w"]
    assert chrome.errors() == []


def test_the_print_pages_are_drawn_the_same(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False)
    Page(chrome, server, path)
    count = "document.querySelectorAll('{} .vline').length"
    on_screen = chrome.js(count.format("svg.content"))
    printed = chrome.js("""(async () => { const P = await import('/js/print.js');
      const plan = P.planPrint(editor, {}); P.buildPrint(editor, plan);
      const n = document.querySelectorAll('#print-root .vline').length; document.querySelector('#print-root').remove();
      return n; })()""")
    assert on_screen > 0 and printed == on_screen
