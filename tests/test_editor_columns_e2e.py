"""The 다단 설정 dialog, 단 나누기 and the column layout in the browser (headless Chrome); saved files are read back
and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_pagesetup_e2e import caret_at, click, read, set_field

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
BODY = 59528 - 2 * 8504  # the default text width


def document(tmp_path, hwp: bool, rows: int = 90) -> Path:
    doc = HwpxDocument()
    for k in range(rows):
        doc.add_paragraph(f"줄 {k}")
    path = tmp_path / ("c.hwp" if hwp else "c.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def open_dialog(chrome) -> None:
    click(chrome, "#pg-columns")
    chrome.wait("!!document.querySelector('#columns-dialog[open]')")


def fill(chrome, **fields) -> None:
    for key, value in fields.items():
        set_field(chrome, f"#cd-{key.replace('_', '-')}", str(value))


def check_same(chrome, on: bool) -> None:
    chrome.js(f"""(() => {{ const el = document.querySelector('#cd-same'); el.checked = {str(on).lower()};
      el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def lines(chrome) -> list[dict]:
    """Body lines in document order: paragraph, x, y, column serial."""
    return chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      return L.indexLines(editor.layout).all.filter(r => r.zone === 'body')
        .map(r => ({pi: r.pi, x: Math.round(r.x), y: Math.round(r.y), cs: r.cs, w: Math.round(r.cx1 - r.cx0)}));
    })()""")


def first_line(rows: list[dict], pi: int) -> dict:
    return next(r for r in rows if r["pi"] == pi)


@FORMATS
def test_dialog_starts_a_new_region_at_the_caret(server, chrome, tmp_path, hwp):
    page = Page(chrome, server, document(tmp_path, hwp))
    caret_at(chrome, "s0", 10, 0)
    open_dialog(chrome)
    assert chrome.js("document.querySelector('#cd-scope').value") == "current"
    fill(chrome, count=2, gap=10, line_type="SOLID", scope="new", type="NEWSPAPER")
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")

    cold = chrome.js("editor.doc.sections[0].paragraphs[10].items.find(i => i.kind === 'cold')")
    assert cold["cols"]["count"] == 2 and cold["cols"]["type"] == "NEWSPAPER" and cold["cols"]["line"]["type"] == "SOLID"
    assert abs(cold["cols"]["gap"] - 2835) <= 1 and cold["cols"]["same"] is True
    rows = lines(chrome)
    assert {r["w"] for r in rows if r["pi"] < 10} == {BODY}
    gap = cold["cols"]["gap"]
    width = (BODY - gap) // 2
    after = [r for r in rows if r["pi"] >= 10]
    assert sorted({r["x"] for r in after}) == [8504, 8504 + width + gap] or \
        sorted({r["x"] for r in after})[1] - 8504 - width - gap in (-1, 0, 1)
    assert first_line(rows, 10)["y"] > first_line(rows, 9)["y"]  # the region starts below the single-column text
    assert chrome.js("editor.layout.pages[0].flat.filter(e => e.k === 'colsep').length") == 1

    # one undo takes it all back
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.sections[0].paragraphs[10].items.some(i => i.kind === 'cold')") is False
    assert {r["w"] for r in lines(chrome)} == {BODY}
    chrome.js("editor.redo(); 1")

    page.save()
    got = read(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp)
    found = [(pi, it["cols"]) for pi, p in enumerate(got["sections"][0]["paragraphs"]) for it in p["items"] if it.get("kind") == "cold"]
    assert [pi for pi, _ in found] == [0, 10] and found[1][1]["count"] == 2 and found[1][1]["line"]["type"] == "SOLID"
    assert page.errors() == []


@FORMATS
def test_dialog_unequal_widths_and_whole_section(server, chrome, tmp_path, hwp):
    page = Page(chrome, server, document(tmp_path, hwp))
    caret_at(chrome, "s0", 3, 0)
    open_dialog(chrome)
    fill(chrome, count=2, scope="section")
    check_same(chrome, False)
    assert chrome.js("!!document.querySelector('#cd-w0') && !!document.querySelector('#cd-g0') && !document.querySelector('#cd-g1')")
    fill(chrome, w0=40, g0=10, w1=100)
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")
    cols = chrome.js("editor.doc.sections[0].paragraphs[0].items.find(i => i.kind === 'cold').cols")
    assert cols["same"] is False and sum(cols["widths"]) + cols["gaps"][0] == 32768 and cols["gaps"][1] == 0
    # whole section: still one definition, in the first paragraph
    assert chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'cold').length") == 1
    rows = lines(chrome)
    k = BODY / 32768
    assert first_line(rows, 0)["x"] == 8504
    assert abs(first_line(rows, 0)["w"] - cols["widths"][0] * k) <= 2
    second = next(r for r in rows if r["x"] != 8504)
    assert abs(second["x"] - (8504 + (cols["widths"][0] + cols["gaps"][0]) * k)) <= 2
    assert abs(second["w"] - cols["widths"][1] * k) <= 2
    page.save()
    got = read(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp)
    saved = next(it for it in got["sections"][0]["paragraphs"][0]["items"] if it.get("kind") == "cold")["cols"]
    assert saved["widths"] == cols["widths"] and saved["gaps"] == cols["gaps"] and saved["same"] is False
    assert page.errors() == []


def test_dialog_refuses_bad_values(server, chrome, tmp_path):
    Page(chrome, server, document(tmp_path, False))
    open_dialog(chrome)
    fill(chrome, count=2, gap=200)
    click(chrome, "#columns-dialog-ok")
    assert "간격" in chrome.js("document.querySelector('#columns-dialog-error').textContent")
    assert chrome.js("!!document.querySelector('#columns-dialog[open]')")
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.find(i => i.kind === 'cold').cols.count") == 1
    click(chrome, "#columns-dialog-cancel")


def test_balanced_columns_end_level_and_text_follows_below(server, chrome, tmp_path):
    doc = HwpxDocument()
    for k in range(22):
        doc.add_paragraph(f"줄 {k}")
    path = tmp_path / "b.hwpx"
    doc.save(path)
    page = Page(chrome, server, path)
    caret_at(chrome, "s0", 1, 0)
    open_dialog(chrome)
    fill(chrome, count=2, type="BALANCED_NEWSPAPER", scope="new")
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")
    # a single column again for the last paragraph (한글's 다단 설정 > 새 다단으로 with 1 column)
    caret_at(chrome, "s0", 21, 0)
    open_dialog(chrome)
    fill(chrome, count=1, scope="new")
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")
    rows = lines(chrome)
    left = [r for r in rows if 1 <= r["pi"] <= 20 and r["x"] == 8504]
    right = [r for r in rows if 1 <= r["pi"] <= 20 and r["x"] != 8504]
    assert len(left) == 10 and len(right) == 10  # 20 lines, spread evenly (not 20 + 0 as a filled first column)
    assert max(r["y"] for r in left) == max(r["y"] for r in right)
    assert first_line(rows, 1)["y"] == min(r["y"] for r in right)
    assert first_line(rows, 21)["y"] > max(r["y"] for r in left) and first_line(rows, 21)["x"] == 8504
    assert page.errors() == []


@FORMATS
def test_column_break_key(server, chrome, tmp_path, hwp):
    page = Page(chrome, server, document(tmp_path, hwp, rows=20))
    caret_at(chrome, "s0", 0, 0)
    open_dialog(chrome)
    fill(chrome, count=2, scope="section")
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")
    assert {r["x"] for r in lines(chrome)} == {8504}  # 20 lines fit in the first column
    page.click(*page.line_point("s0", 5))
    page.key("End")
    chrome.key("Enter", ctrl=True, shift=True)
    texts = page.texts()
    assert texts[5] == "줄 5" and texts[6] == "" and chrome.js("editor.doc.sections[0].paragraphs[6].columnBreak") is True
    rows = lines(chrome)
    assert first_line(rows, 6)["x"] != 8504 and first_line(rows, 6)["y"] == first_line(rows, 0)["y"]
    assert first_line(rows, 5)["x"] == 8504
    page.save()
    got = read(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp)
    assert [p["columnBreak"] for p in got["sections"][0]["paragraphs"]].count(True) == 1
    assert page.errors() == []


def test_region_break_key_and_context_menu(server, chrome, tmp_path):
    page = Page(chrome, server, document(tmp_path, False, rows=10))
    caret_at(chrome, "s0", 4, 0)
    chrome.key("Enter", ctrl=True, alt=True)  # 다단 나누기
    assert chrome.js("editor.doc.sections[0].paragraphs[4].items.some(i => i.kind === 'cold')") is True
    labels = chrome.js("""(async () => { const C = await import('/js/contextmenu.js');
      return C.menuItems(editor).filter(i => !i.sep).map(i => i.label); })()""")
    assert "다단 설정…" in labels and "단 나누기" in labels
    assert page.errors() == []


def test_parallel_columns_are_displayed_and_right_to_left_starts_at_the_right(server, chrome, tmp_path):
    page = Page(chrome, server, document(tmp_path, False, rows=45))
    open_dialog(chrome)
    fill(chrome, count=2, type="NEWSPAPER", layout="RIGHT", scope="section")
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")
    rows = lines(chrome)
    assert first_line(rows, 0)["x"] > 8504 + 10000  # the first column is the right one
    assert min(r["x"] for r in rows) == 8504
    chrome.js("editor.setColumns({...editor.columnState().cols, type: 'PARALLEL'}, 'current'); 1")
    assert chrome.js("editor.layout.pages.length") >= 1 and page.errors() == []


SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


@pytest.mark.skipif(not SAMPLES or not (Path(SAMPLES) / "hwpxlib" / "reader_writer_MultiColumn.hwpx").exists(),
                    reason="sample file not available")
def test_relative_widths_of_a_file_match_the_stored_lines(server, chrome):
    """[관찰] reader_writer_MultiColumn.hwpx: widths 6552/12234/12236 + gaps 873 are relative sizes (total 32768)."""
    page = Page(chrome, server, Path(SAMPLES) / "hwpxlib" / "reader_writer_MultiColumn.hwpx")
    info = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const g = L.geometry(editor.doc.sections[0]);
      const c = L.columnsOf(editor.doc.sections[0].paragraphs[0].items.find(i => i.kind === 'cold').cols, g);
      return {ws: c.ws.map(Math.round), xs: c.xs.map(Math.round), body: g.body.w};
    })()""")
    assert info["ws"][0] == 8502 and sum(info["ws"]) + 2 * (info["xs"][1] - info["xs"][0] - info["ws"][0]) <= info["body"] + 3
    assert page.errors() == []
