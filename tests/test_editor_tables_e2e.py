"""Table editing in the browser (headless Chrome): inserting a table, cell
block selection (F5, mouse, Shift+arrows), formatting a block, rows, columns,
merge and split, cell colors; the saved files are read back and validated.
Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

TABLE = "(() => { for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items) if (it.kind === 'table') return it; })()"


def tables(page: Page) -> list[dict]:
    """Summary of the body's tables: rows, cols and (row, col, rowSpan, colSpan, text) of each cell."""
    return page.c.js("""(() => { const out = [];
      for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items) if (it.kind === 'table')
        out.push({rows: it.rows, cols: it.cols, width: it.width, cells: it.lists.filter(l => !l.caption)
          .map(l => [l.row, l.col, l.rowSpan, l.colSpan, l.paragraphs.map(q => q.items.map(i => i.t ?? '').join('')).join('|')])});
      return out; })()""")


def click_cell(page: Page, n: int) -> None:
    cell = page.cells()[n]
    page.click(cell["x"], cell["y"])


def read_tables(path, hwp: bool) -> list[tuple]:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    out = []
    for p in load(data).export()["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if it.get("kind") == "table":
                cells = sorted((c["row"], c["col"], c["rowSpan"], c["colSpan"],
                                "|".join("".join(i.get("t", "") for i in q["items"]) for q in c["paragraphs"]))
                               for c in it["lists"] if not c.get("caption"))
                out.append((it["rows"], it["cols"], cells))
    return out


def test_cell_block_with_keyboard_and_formatting(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "blk.hwpx"))
    click_cell(page, 0)
    assert chrome.js("editor.cellSel") is None
    page.key("F5")
    assert chrome.js("!!editor.cellSel")
    assert chrome.js("document.querySelector('#tb-cellblock').getAttribute('aria-pressed')") == "true"
    page.key("ArrowRight", shift=True)
    page.key("ArrowDown", shift=True)
    sel = chrome.js("editor.cellSel")
    assert (sel["a"], sel["f"]) == ({"row": 0, "col": 0}, {"row": 1, "col": 1})
    # the block is drawn as highlighted cells
    assert chrome.js("document.querySelectorAll('.overlay rect.cell').length") == 4

    page.key("b", mod=True)  # formatting reaches the text of every selected cell
    shapes = chrome.js("""editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table')[0]
        .lists.map(l => l.paragraphs[0].items.map(i => editor.doc.charShapes[i.cs].bold))""")
    assert shapes == [[True]] * 4
    assert chrome.js("!!editor.cellSel")  # the block stays

    page.key("Escape")
    assert chrome.js("editor.cellSel") is None

    # arrows without Shift move a single-cell block; typing leaves the block
    page.key("F5")
    page.key("ArrowRight")
    sel = chrome.js("editor.cellSel")
    assert (sel["a"], sel["f"]) == ({"row": 0, "col": 1}, {"row": 0, "col": 1})
    chrome.type("x")
    assert chrome.js("editor.cellSel") is None
    assert page.errors() == []


def test_cell_block_with_the_mouse_and_merge_undo(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "mouse.hwpx"))
    cells = page.cells()
    page.c.drag(cells[0]["x"], cells[0]["y"], cells[3]["x"], cells[3]["y"])
    sel = chrome.js("editor.cellSel")
    assert sel and (sel["f"]["row"], sel["f"]["col"]) == (1, 1)
    assert chrome.js("document.querySelectorAll('.overlay rect.cell').length") == 4
    # dragging back into the first cell is an ordinary text selection again
    page.c.drag(cells[0]["x"], cells[0]["y"], cells[0]["x"] + 10, cells[0]["y"])
    assert chrome.js("editor.cellSel") is None

    page.c.drag(cells[0]["x"], cells[0]["y"], cells[1]["x"], cells[1]["y"])
    assert chrome.js("!!editor.cellSel")
    before = tables(page)
    page.key("m")  # 한글: M merges the block
    after = tables(page)
    assert after[0]["cells"][0][:4] == [0, 0, 1, 2] and len(after[0]["cells"]) == 3
    assert after[0]["cells"][0][4] == "가|나"
    page.key("z", mod=True)
    assert tables(page) == before
    assert page.errors() == []


def test_rows_columns_and_split(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "rc.hwpx"))
    click_cell(page, 0)
    page.key("Enter", mod=True)  # Ctrl+Enter inside a table adds a row below
    t = tables(page)[0]
    assert t["rows"] == 3 and len(t["cells"]) == 6
    assert chrome.js("editor.sel.focus.list.endsWith(':2')")  # the caret is in the new row
    # Ctrl+Enter elsewhere is still a page break
    page.click(*page.line_point("s0", 1))
    page.key("Enter", mod=True)
    assert chrome.js("editor.doc.sections[0].paragraphs.some(p => p.pageBreak)")

    click_cell(page, 0)
    chrome.js("document.querySelector('#tb-col-right').click(); 1")
    assert tables(page)[0]["cols"] == 3
    widths = chrome.js(TABLE + ".lists.map(l => l.width)")
    assert len(set(widths)) <= 2 and sum(widths[:3]) == tables(page)[0]["width"]

    click_cell(page, 0)
    chrome.js("document.querySelector('#tb-del-col').click(); 1")
    chrome.js("document.querySelector('#tb-del-row').click(); 1")
    t = tables(page)[0]
    assert (t["rows"], t["cols"]) == (2, 2)

    # split the first cell into 2 x 2: the rest of the table spans the new rows and columns
    click_cell(page, 0)
    chrome.js("editor.splitCell(2, 2); 1")
    t = tables(page)[0]
    assert (t["rows"], t["cols"], len(t["cells"])) == (3, 3, 7)
    assert sum(c[2] * c[3] for c in t["cells"]) == 9  # the cells still tile the table
    assert page.errors() == []

    # F5 twice selects the whole table; delete empties the cells, the table stays
    click_cell(page, 0)
    page.key("F5")
    page.key("F5")
    sel = chrome.js("editor.cellSel")
    assert sel["a"] == {"row": 0, "col": 0} and sel["f"] == {"row": 2, "col": 2}
    page.key("Delete")
    assert all(c[4] == "" for c in tables(page)[0]["cells"])
    chrome.js("document.querySelector('#tb-del-table').click(); 1")
    assert tables(page) == []
    assert page.errors() == []


def test_insert_table_dialog_and_alt_insert(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "dlg.hwpx"))
    page.click(*page.line_point("s0", 1, end=True))
    chrome.js("document.querySelector('#tb-insert').click(); 1")
    chrome.wait("!!document.querySelector('dialog.form[open]')")
    chrome.js("""(() => { const d = document.querySelector('dialog.form');
        d.querySelector('[name=rows]').value = '3'; d.querySelector('[name=cols]').value = '4';
        d.querySelector('button[type=submit]').click(); return 1; })()""")
    chrome.wait("!document.querySelector('dialog.form')")
    ts = tables(page)
    assert len(ts) == 2
    new = next(t for t in ts if (t["rows"], t["cols"]) == (3, 4))
    # as wide as the text area minus the outer margins, split evenly
    assert new["width"] == 42520 - 566
    assert chrome.js("editor.sel.focus.list.startsWith('~')")  # the caret is in the new table's first cell

    # Alt+Insert asks what to add
    chrome.key("Insert", alt=True)
    chrome.wait("!!document.querySelector('dialog.form[open]')")
    chrome.js("""(() => { const d = document.querySelector('dialog.form');
        d.querySelector('[name=where]').value = 'row-above'; d.querySelector('[name=count]').value = '2';
        d.querySelector('button[type=submit]').click(); return 1; })()""")
    chrome.wait("!document.querySelector('dialog.form')")
    assert next(t for t in tables(page) if t["cols"] == 4)["rows"] == 5
    assert page.errors() == []


@FORMATS
def test_insert_edit_merge_save_and_save_again(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("sv.hwp" if hwp else "sv.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 3))  # the last paragraph ("끝")
    page.key("Home")
    chrome.js("editor.insertTable(2, 3); 1")
    chrome.type("A")
    page.key("Tab")
    chrome.type("B")
    page.key("Tab")
    chrome.type("C")
    page.key("Tab")
    chrome.type("D")
    # merge A and B, give the merged cell a background, add a column and a row
    chrome.js("""(() => { const l = editor.sel.focus.list; const ctrl = l.split(':')[0];
        editor.setSel(editor.firstPos(ctrl + ':0')); editor.startCellSel(); editor.stepCell('right', true);
        editor.mergeCells(); editor.setCellFill('#FFFF00'); editor.addRow(true); return 1; })()""")
    expected = [t for t in tables(page) if t["cols"] == 3][0]
    assert expected["cells"][0][:4] == [0, 0, 1, 2] and expected["cells"][0][4] == "A|B"
    page.save()
    back = read_tables(path, hwp)
    assert (3, 3) in [(r, c) for r, c, _ in back]
    new = next(t for t in back if t[1] == 3)
    assert new[2][0] == (0, 0, 1, 2, "A|B") and (0, 2, 1, 1, "C") in new[2] and (2, 0, 1, 1, "D") in new[2]
    # the background color is the document's own border fill now
    model = load(path.read_bytes()).export()
    bf = next(it for p in model["sections"][0]["paragraphs"] for it in p["items"]
              if it.get("kind") == "table" and it["cols"] == 3)["lists"][0]["borderFill"]
    assert model["borderFills"][bf]["fill"] == "#FFFF00"

    # a second save: text typed in the saved table, then its middle column removed
    click_cell_in(page, 4)
    chrome.type("Z")
    click_cell_in(page, 3)
    chrome.js("editor.removeColumns(); 1")
    page.save()
    back = read_tables(path, hwp)
    new = next(t for t in back if (t[0], t[1]) == (3, 2))
    assert (1, 1, 1, 1, "Z") in new[2] and new[2][0] == (0, 0, 1, 1, "A|B")
    assert page.errors() == []


def click_cell_in(page: Page, n: int) -> None:
    """Click the n-th cell of the (last) table with three columns."""
    page.c.js("""(() => { const t = editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table' && i.cols === 3)[0];
      editor.setSel(editor.firstPos(t.c + ':' + %d)); return 1; })()""" % n)
