"""3-D charts, charts that follow their table and old 한글 charts in the browser (headless Chrome): the dialogs, undo,
read only, and saving to both formats. Skipped when Chrome is not installed."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp.hwp5.to_hwpx import convert

from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_ole_e2e import FORMATS, dialog_open, insert_chart, oles, read_back, set_value
from test_editor_table3_e2e import dialog_ok, in_cell, toasts
from test_editor_tables2_e2e import ALL, make_table, tables

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")

DATA = ["", "서울", "부산", "1분기", "10", "20", "2분기", "30", "40"]


def charts(page: Page) -> list[dict]:
    return [o["chart"] for o in oles(page)]


def values(page: Page) -> list[list]:
    (c,) = charts(page)
    return [s["values"] for s in c["series"]]


def tick(page: Page, selector: str, on: bool) -> None:
    page.c.js(f"""(() => {{ const el = document.querySelector({selector!r}); el.checked = {str(on).lower()};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); }})()""")


def select_chart(page: Page) -> None:
    page.c.js("""(() => { const ps = editor.doc.sections[0].paragraphs;
      const at = ps.findIndex(p => p.items.some(i => i.kind === 'ole'));
      const off = ps[at].items.slice(0, ps[at].items.findIndex(i => i.kind === 'ole')).reduce((a, i) => a + ('t' in i ? i.t.length : 1), 0);
      editor.setSel({list: 's0', para: at, off}, {list: 's0', para: at, off: off + 1}); return 1; })()""")
    assert page.c.js("!!editor.selectedChart()")


def open_dialog(page: Page) -> None:
    select_chart(page)
    page.c.js("editor.openChartDialog(); 1")
    page.c.wait("!!document.querySelector('#chart-dialog[open]')")


def ok(page: Page) -> None:
    page.c.js("document.querySelector('#chart-dialog-ok').click()")
    page.c.wait("!document.querySelector('#chart-dialog[open]')")


def linked_chart(page: Page) -> int:
    """A 3x3 table and a chart made from it. -> the table's number"""
    make_table(page, 3, 3, DATA)
    n = len(tables(page)) - 1
    in_cell(page, n, 0)
    page.c.js("registry.run(registry.get('table.chart')); 1")
    page.c.wait("!!document.querySelector('#tablechart-dialog')")
    assert page.c.js("document.querySelector('#tc-link').checked") is True
    dialog_ok(page, "tablechart-dialog")
    (c,) = charts(page)
    assert c["link"]["table"] > 0 and values(page) == [[10, 30], [20, 40]]
    return n


def type_at_end(page: Page, n: int, cell: int, text: str) -> None:
    in_cell(page, n, cell)
    page.key("End")
    page.c.type(text)


@FORMATS
def test_the_dialog_makes_a_3d_chart_changes_its_kind_and_flattens_it(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert_chart(page, "col", "입체")
    open_dialog(page)
    tick(page, "#ch-3d", True)
    set_value(page, "#ch-shape", "cylinder")
    assert chrome.js("document.querySelector('#ch-preview').innerHTML.includes('data-part=\"walls\"')")
    ok(page)
    (c,) = charts(page)
    assert (c["is3d"], c["shape"], c["type"]) == (True, "cylinder", "col")
    chrome.wait("document.querySelector('.page svg.content').innerHTML.includes('data-part=\"walls\"')")
    # the view in the format dialog
    select_chart(page)
    chrome.js("editor.openChartFormat(); 1")
    chrome.wait("!!document.querySelector('#chart-format-dialog')")
    chrome.js("document.querySelector('#cf-tab-view').click()")
    set_value(page, "#cf-view3d-rotX", "35")
    chrome.js("document.querySelector('#chart-format-ok').click()")
    chrome.wait("!document.querySelector('#chart-format-dialog')")
    assert charts(page)[0]["view3d"]["rotX"] == 35
    # another kind keeps 3-D and the data
    open_dialog(page)
    set_value(page, "#ch-type", "line")
    ok(page)
    (c,) = charts(page)
    assert (c["type"], c["is3d"], c["title"]) == ("line", True, "입체")
    page.save()
    (saved,) = [o["chart"] for o in read_back(path, hwp)]
    assert (saved["type"], saved["is3d"]) == ("line", True)
    # and flat again, in one undo step
    open_dialog(page)
    tick(page, "#ch-3d", False)
    ok(page)
    assert charts(page)[0]["is3d"] is False and charts(page)[0]["type"] == "line"
    page.key("z", mod=True)
    assert charts(page)[0]["is3d"] is True
    page.key("y", mod=True)
    page.save()
    (saved,) = [o["chart"] for o in read_back(path, hwp)]
    assert saved["is3d"] is False and saved["series"][0]["values"] == c["series"][0]["values"]
    assert page.errors() == []


@FORMATS
def test_the_chart_follows_its_table_in_the_same_undo_step(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("l.hwp" if hwp else "l.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    n = linked_chart(page)
    type_at_end(page, n, 4, "5")  # 10 -> 105
    assert values(page) == [[105, 30], [20, 40]]
    type_at_end(page, n, 1, "시")
    assert charts(page)[0]["series"][0]["name"] == "서울시"
    type_at_end(page, n, 5, "가")  # not a number: a gap
    assert values(page)[1] == [None, 40]
    page.key("z", mod=True)
    assert values(page) == [[105, 30], [20, 40]]
    # a row inside the block, then the row goes again
    in_cell(page, n, 3)
    chrome.js("registry.run(registry.get('table.rowBelow')); 1")
    assert len(charts(page)[0]["categories"]) == 3 and values(page)[0] == [105, None, 30]
    page.key("z", mod=True)
    assert len(charts(page)[0]["categories"]) == 2
    in_cell(page, n, 3)
    chrome.js("registry.run(registry.get('table.delRow')); 1")
    assert charts(page)[0]["categories"] == ["2분기"] and values(page) == [[30], [40]]
    page.key("z", mod=True)
    page.save()
    (saved,) = [o["chart"] for o in read_back(path, hwp)]
    assert saved["link"]["r1"] == 2 and [s["values"] for s in saved["series"]] == [[105, 30], [20, 40]]
    # the dialog of a linked chart does not take typed data
    open_dialog(page)
    assert chrome.js("document.querySelector('#ch-table input.ch-val').disabled") is True
    assert chrome.js("!document.querySelector('#ch-unlink').hidden && !document.querySelector('#ch-refresh').hidden")
    chrome.js("document.querySelector('#chart-dialog-cancel').click()")
    assert page.errors() == []


def test_a_deleted_table_leaves_the_data_unlinking_and_linking_again(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "u.hwpx"))
    n = linked_chart(page)
    in_cell(page, n, 0)
    chrome.js("registry.run(registry.get('table.delTable')); 1")
    assert any("연결이 끊겼" in t for t in toasts(page)) and values(page) == [[10, 30], [20, 40]]
    open_dialog(page)
    assert "찾을 수 없" in chrome.js("document.querySelector('#ch-link-note').textContent")
    chrome.js("document.querySelector('#chart-dialog-cancel').click()")
    page.key("z", mod=True)
    type_at_end(page, n, 4, "0")
    assert values(page)[0] == [100, 30]  # the table is back, and so is the link
    # unlinked: the table no longer changes the chart
    select_chart(page)
    assert chrome.js("registry.isEnabled('chart.unlink')") is True
    chrome.js("registry.run(registry.get('chart.unlink')); 1")
    assert not charts(page)[0].get("link") and chrome.js("registry.isEnabled('chart.refresh')") is False
    type_at_end(page, n, 4, "0")
    assert values(page)[0] == [100, 30]
    # connected again in the dialog: the data of the table, in one step
    open_dialog(page)
    chrome.js(f"document.querySelector('#ch-link-table').value = {ALL}[{n}].c; 1")
    chrome.js("document.querySelector('#ch-link').click()")
    ok(page)
    assert values(page)[0] == [1000, 30] and charts(page)[0]["link"]
    page.key("z", mod=True)
    assert values(page)[0] == [100, 30] and not charts(page)[0].get("link")
    assert page.errors() == []


def test_read_only_changes_nothing(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "ro.hwpx"))
    linked_chart(page)
    select_chart(page)
    chrome.js("editor.readOnly = true; 1")
    try:
        before = charts(page)
        assert chrome.js("editor.unlinkChart()") is False and chrome.js("editor.refreshChart()") is False
        open_dialog(page)
        assert chrome.js("document.querySelector('#chart-dialog-ok').hidden && document.querySelector('#ch-link-row').hidden")
        chrome.js("document.querySelector('#chart-dialog-cancel').click()")
        assert not dialog_open(page) and charts(page) == before
    finally:
        chrome.js("editor.readOnly = false; 1")
    assert page.errors() == []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@FORMATS
def test_an_old_chart_is_converted_in_the_dialog_saved_and_undone(server, chrome, tmp_path, hwp):
    source = (Path(SAMPLES) / "hwplib" / "basic_차트.hwp").read_bytes()
    path = tmp_path / ("o.hwp" if hwp else "o.hwpx")
    path.write_bytes(source if hwp else convert(source))
    page = Page(chrome, server, path)
    open_dialog(page)
    assert chrome.js("document.querySelector('#chart-dialog-ok').hidden && document.querySelector('#ch-type').disabled !== null")
    chrome.js("document.querySelector('#ch-convert').click()")
    set_value(page, "#ch-table input.ch-val", "93")
    ok(page)
    (c,) = charts(page)
    assert not c.get("legacy") and c["series"][0]["values"][0] == 93
    page.save()
    (saved,) = [o["chart"] for o in read_back(path, hwp)]
    assert not saved.get("legacy") and saved["series"][0]["values"][0] == 93
    page.key("z", mod=True)
    assert charts(page)[0]["legacy"] is True
    page.save()
    (saved,) = [o["chart"] for o in read_back(path, hwp)]
    assert saved["legacy"] is True and saved["series"][0]["values"][0] == 92
    assert page.errors() == []


def test_a_copied_table_gets_its_own_id_and_the_chart_stays_with_the_first(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "cp.hwpx"))
    n = linked_chart(page)
    tid = charts(page)[0]["link"]["table"]
    # the table's paragraph once more, as a copy that comes in with the same id (inserting a document can do this)
    chrome.js("""(async () => { const M = await import('/js/model.js'); const ps = editor.doc.sections[0].paragraphs.slice();
      const at = ps.findIndex(p => p.items.some(i => i.kind === 'table' && i.tid === editor.doc.sections[0].paragraphs.flatMap(q => q.items).find(o => o.kind === 'ole').chart.link.table));
      const copy = JSON.parse(JSON.stringify(ps[at])); copy.tmp = M.newTmp(); delete copy.key;
      for (const it of copy.items) if (it.kind === 'table') { delete it.c; it.tmp = M.newTmp(); it.c = '~copy';
        for (const l of it.lists) for (const q of l.paragraphs) { delete q.key; q.tmp = M.newTmp(); } delete copy.key; }
      ps.splice(ps.length, 0, copy);
      editor.commit(M.withList(editor.doc, 's0', ps), editor.sel); return 1; })()""")
    ids = chrome.js(f"{ALL}.filter(t => t.tid).map(t => t.tid)")
    assert ids.count(tid) == 1 and len(ids) == len(set(ids)) and charts(page)[0]["link"]["table"] == tid
    type_at_end(page, n, 4, "1")
    assert values(page)[0] == [101, 30]
    assert page.errors() == []
