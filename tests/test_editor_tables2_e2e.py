"""Tables round 2 in the browser (headless Chrome): resizing by dragging and with the keyboard, equal sizes, the
표/셀 속성 dialog, 표 나누기/붙이기, block formulas, sorting and the conversions between text and table. The saved
files are read back and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

ALL = "editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table')"


def tables(page: Page) -> list[dict]:
    """The body's tables: rows, cols, width, height and (row, col, rowSpan, colSpan, width, height, text) per cell."""
    return page.c.js(f"""(() => {ALL}.map(it => ({{rows: it.rows, cols: it.cols, width: it.width, height: it.height,
        cells: it.lists.filter(l => !l.caption).map(l => [l.row, l.col, l.rowSpan, l.colSpan, l.width, l.height,
          l.paragraphs.map(q => q.items.map(i => i.t ?? '').join('')).join('|')])}})))()""")


def texts(t: dict) -> list[list[str]]:
    grid = [[""] * t["cols"] for _ in range(t["rows"])]
    for r, c, _rs, _cs, _w, _h, text in t["cells"]:
        grid[r][c] = text
    return grid


def read_back(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def saved_tables(path, hwp: bool) -> list[dict]:
    return [it for p in read_back(path, hwp)["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"]


def make_table(page: Page, rows: int, cols: int, values: list[str], *, at_end: bool = True) -> None:
    """A new table at the end of the document with `values` (row-major) typed into its cells."""
    page.c.js("""(() => { const ps = editor.doc.sections[0].paragraphs; const last = ps.length - 1;
      editor.setSel({list: 's0', para: last, off: 0}); return 1; })()""")
    page.c.js(f"editor.insertTable({rows}, {cols}); 1")
    n = len(tables(page)) - 1
    for k, text in enumerate(values):
        if not text:
            continue
        page.c.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':{k}')); return 1; }})()""")
        page.c.type(text)


def select_block(page: Page, n: int, r0: int, c0: int, r1: int, c1: int) -> None:
    page.c.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':' + t.lists.findIndex(l => l.row === {r0} && l.col === {c0})));
      editor.cellSel = {{ctrl: t.c, a: {{row: {r0}, col: {c0}}}, f: {{row: {r1}, col: {c1}}}}}; editor.paintSelection(); return 1; }})()""")


def edge_xy(page: Page, n: int, k: int, edge: str) -> tuple[float, float]:
    """Client point on the right or bottom edge (middle) of cell k of table n."""
    p = page.c.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const t = {ALL}[{n}];
      const e = L.indexLines(editor.layout).cells.get(t.c + ':{k}')[0];
      const s = editor.scale();
      const r = editor.pageEls[e.pageIndex].getBoundingClientRect();
      return '{edge}' === 'right' ? [r.left + (e.x + e.w) * s, r.top + (e.y + e.h / 2) * s] : [r.left + (e.x + e.w / 2) * s, r.top + (e.y + e.h) * s];
    }})()""")
    return p[0], p[1]


def consistent(page: Page, n: int = 0) -> bool:
    """Every cell is as wide / tall as the columns / rows it covers (merged cells stay consistent)."""
    return page.c.js(f"""(async () => {{
      const T = await import('/js/tables.js');
      const t = {ALL}[{n}];
      const w = T.colWidths(t); const sum = (a, f, n) => a.slice(f, f + n).reduce((x, y) => x + y, 0);
      const okW = T.cellList(t).every(c => c.width === sum(w, c.col, c.colSpan));
      const okT = t.width === sum(w, 0, w.length);
      return okW && okT;
    }})()""")


# -- dragging -----------------------------------------------------------------------------------


@FORMATS
def test_drag_a_column_border_and_a_row_border(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    before = tables(page)[0]
    x, y = edge_xy(page, 0, 0, "right")
    chrome.js("editor.focus(); 1")
    chrome.drag(x, y, x + 50, y)
    s = chrome.js("editor.scale()")
    d = round(50 / s)
    after = tables(page)[0]
    w0, w1 = before["cells"][0][4], before["cells"][1][4]
    assert [after["cells"][0][4], after["cells"][1][4]] == [w0 + d, w1 - d]  # the two columns trade
    assert after["width"] == before["width"] and consistent(page)
    assert [c[4] for c in after["cells"][2:]] == [w0 + d, w1 - d]  # the second row follows

    # a row border: the row grows and so does the table
    x, y = edge_xy(page, 0, 0, "bottom")
    chrome.drag(x, y, x, y + 40)
    rows = tables(page)[0]
    d2 = round(40 / s)
    assert rows["cells"][0][5] > before["cells"][0][5]
    assert rows["height"] == after["height"] + (rows["cells"][0][5] - after["cells"][0][5]) and rows["height"] > after["height"]
    assert rows["cells"][2][5] == after["cells"][2][5] and d2 > 0  # the other row keeps its stored height
    # one undo step per drag
    page.key("z", mod=True)
    assert tables(page)[0] == after
    page.key("z", mod=True)
    assert tables(page)[0] == before

    # drag again, save and read the exact widths back
    page.key("y", mod=True)
    page.key("y", mod=True)
    final = tables(page)[0]
    page.save()
    back = saved_tables(path, hwp)[0]
    assert (back["width"], back["height"]) == (final["width"], final["height"])
    assert sorted((c["row"], c["col"], c["width"], c["height"]) for c in back["lists"]) == \
        sorted((c[0], c[1], c[4], c[5]) for c in final["cells"])
    assert page.errors() == []


def test_the_pointer_shows_a_resize_cursor_over_a_border(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "cur.hwpx"))
    x, y = edge_xy(page, 0, 0, "right")
    chrome.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    chrome.wait("editor.pagesEl.style.cursor === 'col-resize'")
    x, y = edge_xy(page, 0, 0, "bottom")
    chrome.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
    chrome.wait("editor.pagesEl.style.cursor === 'row-resize'")
    chrome.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y - 300)  # inside a cell
    chrome.wait("editor.pagesEl.style.cursor === ''")


# -- keyboard, equal sizes, merged cells ----------------------------------------------------------


def test_keyboard_resizing_equal_sizes_and_merged_cells(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "k.hwpx"))
    make_table(page, 3, 3, ["a", "b", "c", "d", "e", "f", "g", "h", "i"])
    n = len(tables(page)) - 1
    # merge the first two cells of the first row
    select_block(page, n, 0, 0, 0, 1)
    page.key("m")
    t0 = tables(page)[n]
    assert t0["cells"][0][2:4] == [1, 2]
    select_block(page, n, 1, 0, 1, 0)  # the first cell of row 1 as a block
    widths = [c[4] for c in t0["cells"] if c[0] == 1]
    chrome.key("ArrowRight", ctrl=not page.mac, meta=page.mac)  # Ctrl+→: the block's right border moves 1 mm
    t1 = tables(page)[n]
    now = [c[4] for c in t1["cells"] if c[0] == 1]
    assert now == [widths[0] + 283, widths[1] - 283, widths[2]] and t1["width"] == t0["width"]
    assert consistent(page, n)
    assert t1["cells"][0][4] == now[0] + now[1]  # the merged cell above is as wide as the two columns
    # Shift: 0.1 mm steps
    chrome.key("ArrowLeft", ctrl=not page.mac, meta=page.mac, shift=True)
    assert [c[4] for c in tables(page)[n]["cells"] if c[0] == 1][0] == now[0] - 28
    # rows: Ctrl+↓ grows the row (and the table), Alt+↓ trades with the next row
    h = tables(page)[n]
    chrome.key("ArrowDown", ctrl=not page.mac, meta=page.mac)
    g = tables(page)[n]
    assert g["height"] == h["height"] + 283 and g["cells"][3][5] == h["cells"][3][5] + 283
    chrome.key("ArrowUp", alt=True)
    g2 = tables(page)[n]
    assert g2["height"] == g["height"] and g2["cells"][3][5] == g["cells"][3][5] - 283 and g2["cells"][5][5] == g["cells"][5][5] + 283 and consistent(page, n)

    # W: equal widths of the block's columns; H: equal heights
    select_block(page, n, 0, 0, 2, 2)
    page.key("w")
    cols = [c[4] for c in tables(page)[n]["cells"] if c[0] == 1]
    assert max(cols) - min(cols) <= 2 and sum(cols) == g2["width"] and consistent(page, n)
    page.key("h")
    heights = [c[5] for c in tables(page)[n]["cells"] if c[1] == 0 and c[3] == 1 or c[0] == 2 and c[1] == 0]
    rows = sorted({(c[0], c[5]) for c in tables(page)[n]["cells"] if c[1] == 0})
    assert max(h for _, h in rows) - min(h for _, h in rows) <= 2 and heights
    assert page.errors() == []


# -- properties dialog ------------------------------------------------------------------------------


def set_field(page: Page, field: str, value) -> None:
    v = "true" if value is True else "false" if value is False else repr(value) if isinstance(value, str) else str(value)
    kind = "checked" if isinstance(value, bool) else "value"
    page.c.js(f"""(() => {{ const el = document.querySelector('#{field}'); el.{kind} = {v};
      el.dispatchEvent(new Event('change', {{bubbles: true}})); return 1; }})()""")


@FORMATS
def test_the_table_and_cell_properties_dialog(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("p.hwp" if hwp else "p.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    chrome.js("editor.setSel(editor.firstPos(editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').c + ':0')); 1")
    page.key("p")  # a caret only: P types a letter
    assert chrome.js("!document.querySelector('#tp-dialog')")
    chrome.js("editor.startCellSel(); 1")
    page.key("p")
    chrome.wait("!!document.querySelector('#tp-dialog')")
    before = tables(page)[0]
    # table tab: floating, right aligned, 5 mm from the top, margins, page break, wider
    set_field(page, "tp-inline", False)
    set_field(page, "tp-wrap", "SQUARE")
    set_field(page, "tp-halign", "RIGHT")
    set_field(page, "tp-voff", 5)
    set_field(page, "tp-om0", 4)
    set_field(page, "tp-im2", 2.5)
    set_field(page, "tp-break", "NONE")
    set_field(page, "tp-w", round(before["width"] * 25.4 / 7200 - 10, 2))
    # cell tab
    set_field(page, "tp-cvalign", "BOTTOM")
    set_field(page, "tp-protect", True)
    set_field(page, "tp-oneline", True)
    set_field(page, "tp-cm-own", True)
    set_field(page, "tp-cm0", 3)
    if not hwp:
        set_field(page, "tp-name", "총계")
    # borders: the top line dashed red and thick, a diagonal; background
    set_field(page, "tp-b-top-type", "DASH")
    set_field(page, "tp-b-top-width", "0.5")
    set_field(page, "tp-b-top-color", "#ff0000")
    set_field(page, "tp-diag-slash", True)
    set_field(page, "tp-fill-none", False)
    set_field(page, "tp-fill", "#ccffcc")
    chrome.js("document.querySelector('#tp-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#tp-dialog')")
    t = chrome.js(f"""(() => {{ const t = {ALL}[0]; return {{inline: t.inline, pos: t.pos, om: t.outMargin, im: t.inMargin, pb: t.pageBreak,
        width: t.width, cell: t.lists[0], bf: editor.doc.borderFills[t.lists[0].borderFill]}}; }})()""")
    assert t["inline"] is False and t["pos"]["textWrap"] == "SQUARE" and t["pos"]["horzAlign"] == "RIGHT"
    assert t["pos"]["vertOffset"] == 1417 and t["om"][0] == 1134 and t["im"][2] == 709 and t["pb"] == "NONE"
    assert t["width"] < before["width"] and consistent(page)
    c = t["cell"]
    assert c["vAlign"] == "BOTTOM" and c["protect"] and c["oneLine"] and c["margin"][0] == 850
    assert t["bf"]["fill"] == "#CCFFCC" and t["bf"]["diag"]["slash"] and t["bf"]["sides"]["top"]["type"] == "DASH"
    assert t["bf"]["sides"]["top"]["width"] == 0.5 and t["bf"]["sides"]["top"]["color"] == "#FF0000"
    assert not chrome.js("document.querySelector('#tp-dialog')")
    # the cell below keeps its own look; one undo step brings everything back
    page.key("z", mod=True)
    assert tables(page)[0] == before

    page.key("y", mod=True)
    page.save()
    back = saved_tables(path, hwp)[0]
    assert back["inline"] is False and back["pos"]["textWrap"] == "SQUARE" and back["pos"]["horzAlign"] == "RIGHT"
    assert back["pageBreak"] == "NONE" and back["outMargin"][0] == 1134 and back["inMargin"][2] == 709
    cell = sorted((c for c in back["lists"] if not c.get("caption")), key=lambda c: (c["row"], c["col"]))[0]
    assert cell["protect"] and cell["oneLine"] and cell["vAlign"] == "BOTTOM" and cell["margin"][0] == 850
    assert cell["name"] == ("" if hwp else "총계")
    model = read_back(path, hwp)
    bf = model["borderFills"][cell["borderFill"]]
    assert bf["fill"] == "#CCFFCC" and bf["diag"]["slash"] and not bf["diag"]["backSlash"]
    assert bf["sides"]["top"] == {"type": "DASH", "width": 0.5, "color": "#FF0000"}
    assert page.errors() == []


def test_per_side_borders_of_a_block_and_inside_lines(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "b.hwpx"))
    select_block(page, 0, 0, 0, 1, 1)  # the whole table
    page.key("p")
    chrome.wait("!!document.querySelector('#tp-dialog')")
    set_field(page, "tp-b-insideH-type", "DOUBLE_SLIM")
    set_field(page, "tp-b-insideV-type", "NONE")
    set_field(page, "tp-b-left-type", "SOLID")
    set_field(page, "tp-b-left-width", "1")
    chrome.js("document.querySelector('#tp-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#tp-dialog')")
    sides = chrome.js(f"""(() => {ALL}[0].lists.map(l => {{ const s = editor.doc.borderFills[l.borderFill].sides;
      return [l.row, l.col, s.top.type, s.bottom.type, s.left.type, s.left.width, s.right.type]; }}))()""")
    by = {(r, c): rest for r, c, *rest in sides}
    assert by[(0, 0)][1] == "DOUBLE_SLIM" and by[(1, 0)][0] == "DOUBLE_SLIM"  # the line between the rows, both sides of it
    assert by[(0, 0)][2] == "SOLID" and by[(0, 0)][3] == 1.0 and by[(0, 1)][2] == "NONE" and by[(0, 0)][4] == "NONE"
    assert by[(1, 0)][2] == "SOLID" and by[(1, 1)][2] == "NONE"


# -- split, join, formulas, sort --------------------------------------------------------------------


@FORMATS
def test_split_join_formulas_and_sort(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("f.hwp" if hwp else "f.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    make_table(page, 4, 2, ["이름", "점수", "다", "30", "가", "1,200", "나", "7.5"])
    n = len(tables(page)) - 1
    # sort rows 1..3 by the second column, numbers, descending
    select_block(page, n, 1, 0, 3, 1)
    chrome.js("editor.openSortDialog(); 1")
    chrome.wait("!!document.querySelector('#sort-dialog')")
    set_field(page, "sort-col", "1")
    set_field(page, "sort-order", "desc")
    chrome.js("document.querySelector('#sort-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#sort-dialog')")
    assert texts(tables(page)[n]) == [["이름", "점수"], ["가", "1,200"], ["다", "30"], ["나", "7.5"]]
    # by the first column as text, ascending
    select_block(page, n, 1, 0, 3, 1)
    assert chrome.js("editor.sortBlock(0, {descending: false, numeric: false})") is True
    assert texts(tables(page)[n]) == [["이름", "점수"], ["가", "1,200"], ["나", "7.5"], ["다", "30"]]

    # a new row below, then Ctrl+Shift+S: the sum of the column goes below the block
    chrome.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':6')); editor.addRow(true); return 1; }})()""")
    select_block(page, n, 1, 1, 3, 1)
    page.c.key("s", ctrl=not page.mac, meta=page.mac, shift=True)
    assert texts(tables(page)[n])[4] == ["", "1237.5"]
    select_block(page, n, 1, 1, 3, 1)
    assert chrome.js("editor.calcBlock('avg')") is True
    assert texts(tables(page)[n])[4][1] == "412.5"
    select_block(page, n, 2, 1, 3, 1)
    assert chrome.js("editor.calcBlock('prod')") is True
    assert texts(tables(page)[n])[4][1] == "225"
    # nothing to sum / no room
    select_block(page, n, 1, 0, 3, 0)
    assert "숫자" in chrome.js("editor.calcBlock('sum')")

    # 표 나누기 (Ctrl+N, A) above row 2, and 표 붙이기 (Ctrl+N, Z)
    chrome.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':4')); return 1; }})()""")
    page.c.key("n", ctrl=True)
    page.c.key("a")
    tabs = tables(page)
    assert [(t["rows"], t["cols"]) for t in tabs[n:]] == [(2, 2), (3, 2)]
    assert texts(tabs[n])[1] == ["가", "1,200"] and texts(tabs[n + 1])[0] == ["나", "7.5"]
    assert chrome.js(f"editor.sel.focus.list.startsWith({ALL}[{n + 1}].c)")
    page.save()
    split_back = saved_tables(path, hwp)
    assert [(t["rows"], t["cols"]) for t in split_back[n:]] == [(2, 2), (3, 2)]
    chrome.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':0')); return 1; }})()""")
    page.c.key("n", ctrl=True)
    page.c.key("z")
    tabs = tables(page)
    assert [(t["rows"], t["cols"]) for t in tabs[n:]] == [(5, 2)]
    assert texts(tabs[n])[2:4] == [["나", "7.5"], ["다", "30"]] and consistent(page, n)
    page.save()
    back = saved_tables(path, hwp)
    assert [(t["rows"], t["cols"]) for t in back[n:]] == [(5, 2)]
    got = sorted((c["row"], c["col"], "".join(i.get("t", "") for q in c["paragraphs"] for i in q["items"])) for c in back[n]["lists"])
    assert (2, 0, "나") in got and (3, 0, "다") in got and (4, 1, "225") in got
    assert page.errors() == []


def test_split_refuses_where_a_merged_cell_reaches_over(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "s.hwpx"))
    make_table(page, 3, 2, ["a", "b", "c", "d", "e", "f"])
    n = len(tables(page)) - 1
    select_block(page, n, 0, 0, 1, 0)
    page.key("m")  # (0,0) spans rows 0-1
    chrome.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':' + t.lists.findIndex(l => l.row === 1 && l.col === 1))); return 1; }})()""")
    assert "합쳐진" in chrome.js("editor.splitTable()")
    assert chrome.js("editor.splitTable.call(editor) !== true")
    # the first row cannot be cut off either
    chrome.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':0')); return 1; }})()""")
    assert "첫째" in chrome.js("editor.splitTable()")
    assert chrome.js("editor.joinTable()") == "아래에 붙일 표가 없습니다."


def test_grid_size_dialog(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "g.hwpx"))
    chrome.js("editor.setSel(editor.firstPos(editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').c + ':0')); editor.openGridDialog(); 1")
    chrome.wait("!!document.querySelector('#grid-dialog')")
    set_field(page, "grid-rows", 3)
    set_field(page, "grid-cols", 4)
    chrome.js("document.querySelector('#grid-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#grid-dialog')")
    t = tables(page)[0]
    assert (t["rows"], t["cols"], len(t["cells"])) == (3, 4, 12) and consistent(page)
    chrome.js("editor.setTableGrid(1, 2); 1")
    t = tables(page)[0]
    assert (t["rows"], t["cols"], len(t["cells"])) == (1, 2, 2) and texts(t) == [["가", "나"]] and consistent(page)


# -- text <-> table -------------------------------------------------------------------------------


@FORMATS
def test_text_to_table_and_back(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 3))  # the last paragraph ("끝")
    page.key("End")
    page.key("Enter")
    chrome.type("a,b,c")
    page.key("Enter")
    chrome.type("1,,3")
    page.key("Enter")
    chrome.type("x")
    start = chrome.js("editor.doc.sections[0].paragraphs.findIndex(p => p.items.some(i => i.t === 'a,b,c'))")
    chrome.js(f"""(() => {{ editor.setSel({{list: 's0', para: {start}, off: 0}}); editor.extendTo({{list: 's0', para: {start + 2}, off: 1}}); return 1; }})()""")
    assert chrome.js("editor.textToTable('comma')") is True
    t = tables(page)[-1]
    assert (t["rows"], t["cols"]) == (3, 3) and texts(t) == [["a", "b", "c"], ["1", "", "3"], ["x", "", ""]]
    assert chrome.js("editor.doc.sections[0].paragraphs.filter(p => p.items.some(i => i.t === 'a,b,c')).length") == 0
    page.save()
    back = saved_tables(path, hwp)
    assert [(b["rows"], b["cols"]) for b in back] == [(2, 2), (3, 3)]

    # back to text, cells separated by a tab
    chrome.js(f"""(() => {{ const t = {ALL}[1]; editor.setSel(editor.firstPos(t.c + ':0')); return 1; }})()""")
    assert chrome.js("editor.tableToText('tab')") is True
    lines = page.texts()
    assert "a\tb\tc" in lines and "1\t\t3" in lines and "x\t\t" in lines
    assert len(tables(page)) == 1
    page.save()
    assert len(saved_tables(path, hwp)) == 1
    final = read_back(path, hwp)["sections"][0]["paragraphs"]
    flat = ["".join(i.get("t", "") for i in p["items"]) for p in final]
    assert "a\tb\tc" in flat and "1\t\t3" in flat
    assert page.errors() == []


def test_space_separated_text_and_a_block_in_a_table_is_refused(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "sp.hwpx"))
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}); editor.extendTo({list: 's0', para: 1, off: 4}); 1")
    assert chrome.js("editor.textToTable('space')") is True  # "둘째 문단" -> two cells
    t = tables(page)[0]
    assert texts(t) == [["둘째", "문단"]]
    chrome.js(f"""(() => {{ const t = {ALL}[0]; editor.setSel(editor.firstPos(t.c + ':0')); editor.startCellSel(); return 1; }})()""")
    assert "블록" in chrome.js("editor.textToTable('tab')")
