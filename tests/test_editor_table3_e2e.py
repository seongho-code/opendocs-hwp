"""Tables round 3 in the browser (headless Chrome): the 표 마당 dialog (preview, options, one undo step), 표 자동 채우기, 뒤집기와
행/열 바꾸기 (also through the command registry), 숫자 서식, 표로 차트 만들기, the context menu. The saved files are read back
and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_ole import oles_of
from test_editor_tables2_e2e import ALL, make_table, read_back, saved_tables, select_block, set_field, tables, texts

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

DATA = ["구분", "1월", "2월", "가", "1234567", "2000", "나", "30", "4.5"]


def cell_info(page: Page, n: int = 0) -> list[list]:
    """[row, col, fill, bold, text] per cell of table n, row-major."""
    return page.c.js(f"""(() => {{ const t = {ALL}[{n}];
      return t.lists.filter(l => !l.caption).map(l => {{
        const bf = editor.doc.borderFills[l.borderFill];
        const cs = l.paragraphs[0].items[0]?.cs ?? l.paragraphs[0].ecs;
        return [l.row, l.col, bf.fill, editor.doc.charShapes[cs].bold, l.paragraphs.map(q => q.items.map(i => i.t ?? '').join('')).join('|')]; }}); }})()""")


def dialog_ok(page: Page, dialog: str) -> None:
    page.c.js(f"document.querySelector('#{dialog}-ok').click(); 1")
    page.c.wait(f"!document.querySelector('#{dialog}')")


def toasts(page: Page) -> list[str]:
    return page.c.js("[...document.querySelectorAll('#toasts .toast')].map(e => e.textContent)")


def in_cell(page: Page, n: int, k: int) -> None:
    page.c.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':{k}')); editor.cellSel = null; return 1; }})()""")


@FORMATS
def test_the_table_style_dialog_previews_applies_in_one_step_and_saves(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("s.hwp" if hwp else "s.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    make_table(page, 3, 3, DATA)
    n = len(tables(page)) - 1
    in_cell(page, n, 4)
    before = cell_info(page, n)
    assert chrome.js("registry.isEnabled('table.style')") is True
    chrome.js("registry.run(registry.get('table.style')); 1")
    chrome.wait("!!document.querySelector('#tablestyle-dialog')")
    # the list has the presets, the preview is a table drawn from the chosen one
    assert chrome.js("document.querySelector('#ts-list').options.length") >= 10
    assert chrome.js("document.querySelectorAll('#ts-sample tr').length") == 3
    set_field(page, "ts-list", "head-shade")
    assert chrome.js("document.querySelector('#ts-header').checked") is True
    assert chrome.js("getComputedStyle(document.querySelector('#ts-sample tr td')).backgroundColor") == "rgb(231, 230, 230)"
    assert chrome.js("document.querySelector('#ts-sample tr td').style.fontWeight") == "bold"
    set_field(page, "ts-header", False)
    assert chrome.js("document.querySelector('#ts-sample tr td').style.fontWeight") == ""
    set_field(page, "ts-header", True)
    set_field(page, "ts-list", "double-outer")
    assert "double" in chrome.js("document.querySelector('#ts-sample tr td').style.borderTop")
    set_field(page, "ts-list", "head-shade")
    dialog_ok(page, "tablestyle-dialog")
    after = cell_info(page, n)
    assert [c[2:4] for c in after[:3]] == [["#e7e6e6", True]] * 3
    assert [c[2:4] for c in after[3:]] == [[None, False]] * 6
    assert [c[4] for c in after] == [c[4] for c in before]  # the text did not change
    # one undo step
    page.key("z", mod=True)
    assert cell_info(page, n) == before
    page.key("y", mod=True)
    assert cell_info(page, n) == after
    page.save()
    back = read_back(path, hwp)
    t = [it for p in back["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"][n]
    cells = {(c["row"], c["col"]): c for c in t["lists"]}
    assert (back["borderFills"][cells[0, 1]["borderFill"]]["fill"] or "").lower() == "#e7e6e6"
    assert back["charShapes"][cells[0, 1]["paragraphs"][0]["items"][0]["cs"]]["bold"] is True
    assert back["charShapes"][cells[2, 1]["paragraphs"][0]["items"][0]["cs"]]["bold"] is False
    assert page.errors() == []


def test_every_preset_applies_and_the_accent_colour_is_used(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "a.hwpx"))
    make_table(page, 4, 3, DATA + ["합", "1", "2"])
    n = len(tables(page)) - 1
    in_cell(page, n, 4)
    ids = chrome.js("(async () => (await import('/js/tables3.js')).PRESETS.map(p => p.id))()")
    assert len(ids) >= 10
    for pid in ids:
        assert chrome.js(f"editor.applyTablePreset('{pid}', {{header: true, firstCol: true, lastRow: true, lastCol: true, bandRows: true, bandCols: true, text: true, accent: '#00aa00'}})") in (True, "이미 이 모양입니다.")
    chrome.js("registry.run(registry.get('table.style')); 1")
    chrome.wait("!!document.querySelector('#tablestyle-dialog')")
    set_field(page, "ts-list", "accent")
    set_field(page, "ts-accent", "#aa0000")
    assert "170, 0, 0" in chrome.js("document.querySelector('#ts-sample tr td').style.borderTop")
    dialog_ok(page, "tablestyle-dialog")
    info = cell_info(page, n)
    assert info[0][2] == "#dd9999"  # the header's tint of the red accent
    assert page.errors() == []


@FORMATS
def test_the_fill_dialog_and_user_lists(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("f.hwp" if hwp else "f.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    make_table(page, 4, 3, ["1", "월", "2026-01-31", "2", "", "", "", "", "", "", "", ""])
    n = len(tables(page)) - 1
    assert chrome.js("registry.isEnabled('table.fill')") is False  # needs a cell block
    select_block(page, n, 0, 0, 3, 2)
    assert chrome.js("registry.isEnabled('table.fill')") is True
    chrome.js("registry.run(registry.get('table.fill')); 1")
    chrome.wait("!!document.querySelector('#fill-dialog')")
    dialog_ok(page, "fill-dialog")
    assert texts(tables(page)[n]) == [["1", "월", "2026-01-31"], ["2", "화", "2026-02-01"], ["3", "수", "2026-02-02"], ["4", "목", "2026-02-03"]]
    page.key("z", mod=True)
    assert texts(tables(page)[n])[2] == ["", "", ""]
    # the user's own list; the choice of the list is kept in this browser
    chrome.js("localStorage.removeItem('opendocs-hwp.fillLists'); 1")
    make_table(page, 3, 1, ["소", "", ""])
    m = len(tables(page)) - 1
    select_block(page, m, 0, 0, 2, 0)
    chrome.js("editor.openFillDialog(); 1")
    chrome.wait("!!document.querySelector('#fill-dialog')")
    chrome.js("document.querySelector('#fill-lists').value = '소, 중, 대'; 1")
    dialog_ok(page, "fill-dialog")
    assert [r[0] for r in texts(tables(page)[m])] == ["소", "중", "대"]
    assert chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.fillLists'))") == [["소", "중", "대"]]
    # a list with one item is refused with a message and nothing is changed
    select_block(page, m, 0, 0, 2, 0)
    chrome.js("editor.openFillDialog(); 1")
    chrome.wait("!!document.querySelector('#fill-dialog')")
    chrome.js("document.querySelector('#fill-lists').value = 'a'; document.querySelector('#fill-dialog-ok').click(); 1")
    assert "둘 이상" in chrome.js("document.querySelector('#fill-dialog-error').textContent")
    chrome.js("document.querySelector('#fill-dialog-cancel').click(); 1")
    chrome.wait("!document.querySelector('#fill-dialog')")
    page.save()
    back = saved_tables(path, hwp)
    assert any([lst["paragraphs"][0]["items"][0]["t"] for lst in t["lists"] if lst["col"] == 0 and lst["paragraphs"][0]["items"]] == ["소", "중", "대"] for t in back)
    assert page.errors() == []


@FORMATS
def test_flip_and_transpose_through_the_menu_commands(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("t.hwp" if hwp else "t.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    make_table(page, 2, 3, ["a", "b", "c", "d", "e", "f"])
    n = len(tables(page)) - 1
    in_cell(page, n, 0)
    chrome.js("registry.run(registry.get('table.flipH')); 1")
    assert texts(tables(page)[n]) == [["c", "b", "a"], ["f", "e", "d"]]
    chrome.js("registry.run(registry.get('table.flipV')); 1")
    assert texts(tables(page)[n]) == [["f", "e", "d"], ["c", "b", "a"]]
    page.key("z", mod=True)
    assert texts(tables(page)[n]) == [["c", "b", "a"], ["f", "e", "d"]]
    chrome.js("registry.run(registry.get('table.transpose')); 1")
    t = tables(page)[n]
    assert (t["rows"], t["cols"]) == (3, 2) and texts(t) == [["c", "f"], ["b", "e"], ["a", "d"]]
    assert sum(c[4] for c in t["cells"] if c[0] == 0) == t["width"]
    page.key("z", mod=True)
    assert texts(tables(page)[n]) == [["c", "b", "a"], ["f", "e", "d"]]
    page.key("y", mod=True)
    page.save()
    back = saved_tables(path, hwp)[n]
    assert (back["rows"], back["cols"]) == (3, 2)
    assert sorted((c["row"], c["col"], c["paragraphs"][0]["items"][0]["t"]) for c in back["lists"]) == \
        [(0, 0, "c"), (0, 1, "f"), (1, 0, "b"), (1, 1, "e"), (2, 0, "a"), (2, 1, "d")]
    assert page.errors() == []


def test_a_merge_that_a_block_flip_would_break_gives_a_message(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "m.hwpx"))
    make_table(page, 3, 3, ["a", "b", "c", "d", "e", "f", "g", "h", "i"])
    n = len(tables(page)) - 1
    chrome.js(f"""(() => {{ const t = {ALL}[{n}]; editor.setSel(editor.firstPos(t.c + ':0'));
      editor.cellSel = {{ctrl: t.c, a: {{row: 0, col: 0}}, f: {{row: 0, col: 1}}}}; return editor.mergeCells(); }})()""")
    select_block(page, n, 0, 0, 1, 2)
    msg = chrome.js("editor.turnTableCells('h')")
    assert isinstance(msg, str) and "합친 셀" in msg
    assert texts(tables(page)[n])[1] == ["d", "e", "f"]
    chrome.js("registry.run(registry.get('table.flipH')); 1")  # the same through the command: a toast, no change
    chrome.wait("document.querySelectorAll('#toasts .toast').length > 0")
    assert any("합친 셀" in t for t in toasts(page))
    # the whole table can be turned with its merged cell
    in_cell(page, n, 0)
    assert chrome.js("editor.turnTableCells('h')") is True
    t = tables(page)[n]
    merged = [c for c in t["cells"] if c[3] == 2]
    assert merged and merged[0][1] == 1 and merged[0][6].startswith("a")
    assert page.errors() == []


@FORMATS
def test_the_number_format_dialog_and_commands(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("n.hwp" if hwp else "n.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    make_table(page, 2, 3, ["1234567", "-1234.5", "₩9876원", "12", "abc", "1234.567"])
    n = len(tables(page)) - 1
    select_block(page, n, 0, 0, 1, 2)
    chrome.js("registry.run(registry.get('table.comma')); 1")
    assert texts(tables(page)[n]) == [["1,234,567", "-1,234.5", "₩9,876원"], ["12", "abc", "1,234.567"]]
    chrome.js("registry.run(registry.get('table.uncomma')); 1")
    assert texts(tables(page)[n]) == [["1234567", "-1234.5", "9876원".join(["₩", ""])], ["12", "abc", "1234.567"]]
    select_block(page, n, 0, 0, 1, 2)
    chrome.js("registry.run(registry.get('table.numfmt')); 1")
    chrome.wait("!!document.querySelector('#numfmt-dialog')")
    set_field(page, "nf-commas", "add")
    set_field(page, "nf-use-dec", True)
    set_field(page, "nf-dec", "2")
    dialog_ok(page, "numfmt-dialog")
    assert texts(tables(page)[n]) == [["1,234,567.00", "-1,234.50", "₩9,876.00원"], ["12.00", "abc", "1,234.57"]]
    page.key("z", mod=True)
    assert texts(tables(page)[n])[0][0] == "1234567"
    # nothing to do and no numbers are said in words
    in_cell(page, n, 4)
    assert "숫자가 없습니다" in chrome.js("editor.formatTableNumbers({commas: 'add'})")
    page.key("y", mod=True)
    page.save()
    back = saved_tables(path, hwp)[n]
    assert "1,234,567.00" in {lst["paragraphs"][0]["items"][0]["t"] for lst in back["lists"] if lst["paragraphs"][0]["items"]}
    assert page.errors() == []


@FORMATS
def test_a_chart_from_the_table_goes_after_it(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    make_table(page, 3, 3, ["", "서울", "부산", "1분기", "10", "20", "2분기", "30", "40"])
    n = len(tables(page)) - 1
    in_cell(page, n, 0)
    chrome.js("registry.run(registry.get('table.chart')); 1")
    chrome.wait("!!document.querySelector('#tablechart-dialog')")
    assert "항목 2개, 계열 2개" in chrome.js("document.querySelector('#tc-info').textContent")
    set_field(page, "tc-type", "line")
    set_field(page, "tc-title", "분기별")
    dialog_ok(page, "tablechart-dialog")
    items = chrome.js("""(() => { const ps = editor.doc.sections[0].paragraphs;
      const at = ps.findIndex(p => p.items.some(i => i.kind === 'table' && i.lists.some(l => l.paragraphs.some(q => q.items.some(it => it.t === '서울')))));
      return ps[at + 1].items.map(i => i.kind); })()""")
    assert items == ["ole"]  # in the paragraph right after the table's
    assert chrome.js("editor.selectedChart() !== null")
    page.key("z", mod=True)
    assert chrome.js("(" + ALL.replace("editor.doc.sections[0].paragraphs.flatMap(p => p.items)", "editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'ole')") + ").length") == 0
    page.key("y", mod=True)
    page.save()
    (ole,) = oles_of(read_back(path, hwp))
    c = ole["chart"]
    assert (c["type"], c["title"], c["categories"]) == ("line", "분기별", ["1분기", "2분기"])
    assert [(s["name"], s["values"]) for s in c["series"]] == [("서울", [10, 30]), ("부산", [20, 40])]
    assert page.errors() == []


def test_a_table_with_text_in_the_data_is_refused_with_a_message(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "r.hwpx"))
    make_table(page, 2, 2, ["", "A", "x", "abc"])
    n = len(tables(page)) - 1
    in_cell(page, n, 0)
    chrome.js("registry.run(registry.get('table.chart')); 1")
    chrome.wait("document.querySelectorAll('#toasts .toast').length > 0")
    assert any("숫자가 아닌 값" in t for t in toasts(page))
    assert chrome.js("!document.querySelector('#tablechart-dialog')")
    assert chrome.js("editor.chartFromTable({})").startswith("숫자가 아닌 값")
    # a table with one row has nothing to chart
    make_table(page, 1, 3, ["a", "b", "c"])
    m = len(tables(page)) - 1
    in_cell(page, m, 0)
    assert "데이터" in chrome.js("editor.chartFromTable({})")
    assert chrome.js("editor.chartFromTable({type: 'radar'})")  # an unknown kind is a message too
    assert page.errors() == []


def test_the_context_menu_and_the_ribbon_offer_the_new_commands(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "x.hwpx"))
    make_table(page, 2, 2, ["a", "b", "c", "d"])
    n = len(tables(page)) - 1
    in_cell(page, n, 0)
    ids = chrome.js("(async () => (await import('/js/contextmenu.js')).menuItems(editor).map(i => i.id))()")
    for want in ("table-style", "table-fill", "table-flip-h", "table-flip-v", "table-transpose", "table-numfmt", "table-chart"):
        assert want in ids
    # the 표 tab shows the 모양 group when the caret is in a table
    chrome.wait("!!document.querySelector('#cmd-table-style, #tb-style')")
    assert chrome.js("document.querySelector('[id=\"cmd-table-style\"]')?.disabled") is False
    # 뒤집기 and 숫자 서식 are submenus of the 표 menu
    labels = chrome.js("(async () => { const L = await import('/js/cmd-layout.js'); const t = L.MENUS.find(m => m.label === '표');"
                       " return t.items.filter(i => typeof i === 'object').map(i => i.label); })()")
    assert labels == ["뒤집기", "숫자 서식"]
    assert page.errors() == []
