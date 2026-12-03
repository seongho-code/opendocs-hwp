"""줄 격자 / 글자 격자 in layout, the 원고지 dialog (쪽 → 원고지) and saving/reopening both formats in the
browser editor (headless Chrome). Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
LONG = "가나다라마바사아자차카타파하" * 3  # 42 syllables


def make(path, hwp: bool, *paras: str):
    doc = HwpxDocument()
    for t in paras or ("첫 문단",):
        doc.add_paragraph(t)
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def read(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def line_rows(chrome, para=None) -> list[list]:
    """[[y, height, [[ch, x, w], ...]], ...] of the body lines on page 0 (optionally one paragraph)."""
    cond = "" if para is None else f" && e.pi === {para}"
    return chrome.js(f"""editor.layout.pages[0].items.filter(e => e.k === 'line' && e.list === 's0'{cond})
      .map(e => [e.y, e.L.lines[e.li].height, e.L.lines[e.li].boxes.filter(b => b.type === 'ch').map(b => [b.ch, b.x, b.w])])""")


def click(chrome, selector: str) -> None:
    chrome.js(f"document.querySelector('{selector}').click(); 1")


def set_field(chrome, selector: str, value: str) -> None:
    chrome.js(f"""(() => {{ const el = document.querySelector('{selector}'); el.value = '{value}';
      el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def body_box(chrome) -> dict:
    return chrome.js("(async () => { const L = await import('/js/layout.js'); return L.geometry(editor.doc.sections[0]).body; })()")


# -- layout ---------------------------------------------------------------------------------------------------------


def test_char_grid_puts_every_character_in_a_cell(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "g.hwpx", False, LONG, "ab cd", "AB 12"))
    cell = 1134
    chrome.js(f"editor.setGrid({{line: 0, char: {cell}, wonggoji: false}}); 1")
    rows = line_rows(chrome, 0)
    per_line = int(body_box(chrome)["w"] // cell)
    assert len(rows[0][2]) == per_line and len(rows) == -(-len(LONG) // per_line)
    for _, _, boxes in rows:
        assert [round(b[1], 3) for b in boxes] == [k * cell for k in range(len(boxes))]
        assert {b[2] for b in boxes} == {cell}
    # half-width characters (the space too) take half a cell, so two share one
    ab = line_rows(chrome, 1)[0][2]
    assert [(b[0], b[1] / cell, b[2] / cell) for b in ab] == [("a", 0, 0.5), ("b", 0.5, 0.5), (" ", 1, 0.5), ("c", 1.5, 0.5), ("d", 2, 0.5)]
    # a lone half-width character takes the whole cell, the next full-width one starts on the cell boundary
    mix = line_rows(chrome, 2)[0][2]
    assert [(b[0], b[1] / cell, b[2] / cell) for b in mix] == [("A", 0, 0.5), ("B", 0.5, 0.5), (" ", 1, 0.5), ("1", 1.5, 0.5), ("2", 2, 0.5)]


def test_wonggoji_rules_for_latin_text(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "w.hwpx", False, "Ab cd 12 가"))
    cell = 1134
    chrome.js(f"editor.setGrid({{line: 0, char: {cell}, wonggoji: true}}); 1")
    boxes = line_rows(chrome, 0)[0][2]
    assert "".join(b[0] for b in boxes) == "Ab cd 12 가"
    got = [(b[0], b[1] / cell, b[2] / cell) for b in boxes]
    # a capital and the space take a whole cell, lower-case letters and digits go two to a cell
    assert got == [("A", 0, 1), ("b", 1, 1), (" ", 2, 1), ("c", 3, 0.5), ("d", 3.5, 0.5), (" ", 4, 1), ("1", 5, 0.5), ("2", 5.5, 0.5),
                   (" ", 6, 1), ("가", 7, 1)]


def test_line_grid_rounds_rows_up(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "l.hwpx", False, LONG * 2, "둘째"))
    chrome.js("editor.setGrid({line: 2000, char: 0, wonggoji: false}); 1")
    rows = line_rows(chrome)
    assert len(rows) >= 3
    assert all(h % 2000 == 0 and h > 0 for _, h, _ in rows)
    top = rows[0][0]
    assert all((y - top) % 2000 == 0 for y, _, _ in rows)  # every row sits on the grid
    chrome.js("editor.setGrid({line: 0, char: 0, wonggoji: false}); 1")
    assert any(h % 2000 for _, h, _ in line_rows(chrome))  # off: the normal line heights are back


def test_grid_fields_in_page_setup_dialog(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "d.hwpx", False))
    click(chrome, "#pg-setup")
    chrome.wait("!!document.querySelector('#page-dialog[open]')")
    assert chrome.js("document.querySelector('#ps-linegrid').value") == "0"
    set_field(chrome, "#ps-linegrid", "8")
    set_field(chrome, "#ps-chargrid", "4")
    chrome.js("document.querySelector('#ps-wonggoji').checked = true; 1")
    click(chrome, "#page-dialog-ok")
    chrome.wait("!document.querySelector('#page-dialog')")
    grid = chrome.js("editor.doc.sections[0].grid")
    assert grid == {"line": 2268, "char": 1134, "wonggoji": True}


# -- saving ---------------------------------------------------------------------------------------------------------


@FORMATS
def test_grid_survives_save_and_reopen(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("s.hwp" if hwp else "s.hwpx"), hwp, LONG, "둘째")
    page = Page(chrome, server, path)
    chrome.js("editor.setGrid({line: 2268, char: 1134, wonggoji: true}); 1")
    page.save()
    assert read(path, hwp)["sections"][0]["grid"] == {"line": 2268, "char": 1134, "wonggoji": True}
    page = Page(chrome, server, path)
    assert chrome.js("editor.doc.sections[0].grid") == {"line": 2268, "char": 1134, "wonggoji": True}
    # laid out on the grid after reopening
    assert all(b[1] % 1134 == 0 for _, _, boxes in line_rows(chrome, 0) for b in boxes)
    chrome.js("editor.setGrid({line: 0, char: 0, wonggoji: false}); 1")
    page.save()
    assert read(path, hwp)["sections"][0]["grid"] == {"line": 0, "char": 0, "wonggoji": False}
    assert page.errors() == []


# -- 원고지 ----------------------------------------------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("size,cols,rows", [("200", 20, 10), ("400", 20, 20), ("1000", 25, 40)])
def test_manuscript_dialog_layout_draws_squares_and_saves(server, chrome, tmp_path, hwp, size, cols, rows):
    path = make(tmp_path / ("m.hwp" if hwp else "m.hwpx"), hwp, LONG * 2, "Hello world 2026")
    page = Page(chrome, server, path)
    chrome.js("registry.run('page.manuscript'); 1")
    chrome.wait("!!document.querySelector('#manuscript-dialog[open]')")
    set_field(chrome, "#ms-size", size)
    set_field(chrome, "#ms-color", "#2E7D32")
    click(chrome, "#manuscript-dialog-ok")
    chrome.wait("!document.querySelector('#manuscript-dialog')")
    sec = chrome.js("editor.doc.sections[0]")
    cell = sec["grid"]["char"]
    assert sec["grid"] == {"line": cell, "char": cell, "wonggoji": True}
    body = body_box(chrome)
    assert body["w"] == cols * cell and body["h"] == rows * cell
    # one character per square: 'cols' characters on a full line, each on a cell boundary, one row each
    first = line_rows(chrome, 0)
    assert len(first[0][2]) == cols
    for _, h, boxes in first:
        assert h == cell and all(b[1] % cell == 0 for b in boxes)
    # the squares are lines in the 양쪽 바탕쪽, drawn on the page in the chosen colour
    assert [m["type"] for m in sec["masterPages"]] == ["BOTH"]
    chrome.js("editor.visible.add(0); editor.paintPages(); 1")
    svg = chrome.js("editor.pageEls[0].querySelector('svg.content').innerHTML")
    assert svg.count("#2E7D32") >= (cols + 1) + (rows + 1)
    page.save()
    out = read(path, hwp)["sections"][0]
    assert out["grid"] == {"line": cell, "char": cell, "wonggoji": True}
    assert out["page"]["header"] == 0 and out["page"]["left"] == sec["page"]["left"]
    assert [m["type"] for m in out["masterPages"]] == ["BOTH"]
    shapes = [it for p in out["masterPages"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "shape"]
    assert len(shapes) == (cols + 1) + (rows + 1)
    if not hwp:
        # [관찰] 한글 does not draw a HWPX line whose width or height is 0: the grid lines (horizontal, vertical) have a box of 1
        import re
        import zipfile

        with zipfile.ZipFile(path) as z:
            xml = z.read("Contents/masterPage0.xml").decode("utf-8")
        lines = re.findall(r"<hp:line .*?</hp:line>", xml, re.S)
        assert len(lines) == (cols + 1) + (rows + 1)
        for line in lines:
            sizes = re.findall(r'<hp:(?:sz|orgSz|curSz) width="(\d+)"[^>]*?height="(\d+)"', line)
            assert len(sizes) == 3 and all(int(w) >= 1 and int(h) >= 1 for w, h in sizes), sizes
    # reopened: still 원고지, same layout
    Page(chrome, server, path)
    assert chrome.js("editor.manuscriptOn()") is True
    assert len(line_rows(chrome, 0)[0][2]) == cols
    assert page.errors() == []


@FORMATS
def test_manuscript_off_restores_the_normal_page(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("o.hwp" if hwp else "o.hwpx"), hwp, LONG * 3)
    page = Page(chrome, server, path)
    before = chrome.js("editor.doc.sections[0].page")
    chrome.js("editor.setManuscript({size: '400', color: '#000000'}); 1")
    assert chrome.js("editor.manuscriptOn()") is True
    assert chrome.js("editor.doc.sections[0].page.left") != before["left"]
    page.save()
    chrome.js("registry.run('page.manuscript'); 1")
    chrome.wait("!!document.querySelector('#manuscript-dialog[open]')")
    assert chrome.js("document.querySelector('#ms-size').value") == "400"
    set_field(chrome, "#ms-size", "off")
    click(chrome, "#manuscript-dialog-ok")
    chrome.wait("!document.querySelector('#manuscript-dialog')")
    assert chrome.js("editor.manuscriptOn()") is False
    sec = chrome.js("editor.doc.sections[0]")
    assert sec["grid"] == {"line": 0, "char": 0, "wonggoji": False}
    assert not sec["masterPages"]
    assert sec["page"] == before
    assert len(line_rows(chrome, 0)[0][2]) > 20  # the normal page holds more per line
    page.save()
    out = read(path, hwp)["sections"][0]
    assert out["grid"] == {"line": 0, "char": 0, "wonggoji": False}
    assert not out.get("masterPages")
    assert page.errors() == []


def test_manuscript_refuses_a_foreign_master_page(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "f.hwpx", False))
    chrome.js("editor.openMaster(0, {type: 'BOTH'}); editor.leaveMaster(); 1")
    msg = chrome.js("editor.setManuscript({size: '400', color: '#000000'})")
    assert msg and "바탕쪽" in msg


def test_incremental_layout_equals_full_layout_on_a_grid(server, chrome, tmp_path):
    from test_editor_perf import mixed_document, random_edits

    Page(chrome, server, mixed_document(tmp_path / "mixed.hwpx", pages=6))
    chrome.js("editor.setGrid({line: 1700, char: 1000, wonggoji: true}); 1")
    assert random_edits(chrome, seeds=(1, 2), steps=30) > 10
