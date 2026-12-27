"""줄 번호 in the browser (headless Chrome): the dialog, the numbers beside the columns on screen and in print,
restart and interval, one undo step, section breaks, .hwp documents. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

# [[text of a number, its right edge from the column's left edge, pageIndex]] of every page's display list
ENTRIES = """(async () => { const L = await import('/js/layout.js');
  return editor.layout.pages.map(p => L.flatten(p, editor.env).filter(e => e.lineNo).map(e => [e.text, Math.round(e.x), Math.round(e.y)])); })()"""


def sample(path, *, hwp: bool, lines: int = 3, table: bool = True):
    doc = HwpxDocument()
    for k in range(lines):
        doc.add_paragraph(f"본문 {k + 1}째 줄")
    if table:
        doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    doc.add_paragraph("끝", page_break=True)
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def click(chrome, selector: str) -> None:
    chrome.js(f"document.querySelector('{selector}').click(); 1")


def set_field(chrome, selector: str, value: str) -> None:
    chrome.js(f"(() => {{ const el = document.querySelector('{selector}'); el.value = '{value}'; }})(); 1")


def dialog(chrome, **fields) -> None:
    click(chrome, "#pg-linenum")
    chrome.wait("!!document.querySelector('#linenumber-dialog[open]')")
    for name, value in fields.items():
        if isinstance(value, bool):
            chrome.js(f"document.querySelector('#ln-{name}').checked = {str(value).lower()}; 1")
        else:
            set_field(chrome, f"#ln-{name}", str(value))
    click(chrome, "#linenumber-dialog-ok")
    chrome.wait("!document.querySelector('#linenumber-dialog')")


def numbers(chrome) -> list[list[str]]:
    return [[e[0] for e in page] for page in chrome.js(ENTRIES)]


@FORMATS
def test_dialog_draws_numbers_undo_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("ln.hwp" if hwp else "ln.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    assert numbers(chrome) == [[], []]
    click(chrome, "#pg-linenum")
    chrome.wait("!!document.querySelector('#linenumber-dialog[open]')")
    assert chrome.js("document.querySelector('#ln-show').checked") is True
    assert chrome.js("!!document.querySelector('#ln-hwp')") is hwp
    click(chrome, "#linenumber-dialog-ok")
    # three body lines, then the paragraph that holds the table (its cells are not numbered); the next page starts over
    first, second = numbers(chrome)
    assert second == ["1"] and first == [str(n) for n in range(1, len(first) + 1)] and len(first) in (3, 4)
    body = chrome.js("editor.layout.pages[0].g.body.x")
    assert {e[1] for e in chrome.js(ENTRIES)[0]} == {body - 1417}
    chrome.wait("[...document.querySelector('.page svg.content').querySelectorAll('text')].some(t => t.textContent === '2')")
    printed = chrome.js("(async () => { const P = await import('/js/print.js'); return P.pageMarkup(editor, 0, {watermark: true}); })()")
    assert 'text-anchor="end"' in printed

    chrome.js("editor.undo(); 1")
    assert numbers(chrome) == [[], []]
    chrome.js("editor.redo(); 1")

    dialog(chrome, restart=3, start=10, count=2)
    first_count = len(first)
    every = [str(n) for n in range(10, 10 + first_count + 1) if n % 2 == 0]
    assert sum(numbers(chrome), []) == every

    # a new line (Enter) renumbers what follows
    dialog(chrome, restart=1, start=1, count=1)
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}); editor.focus(); 1")
    page.key("Enter")
    chrome.wait("editor.doc.sections[0].paragraphs.length === 6")
    assert numbers(chrome)[0] == [str(n) for n in range(1, first_count + 2)]

    page.save()
    model = load(path.read_bytes()).export()
    saved = model["sections"][0].get("lineNumbers")
    if hwp:
        assert saved is None
        chrome.wait("[...document.querySelectorAll('.toast.warn')].some(t => t.textContent.includes('줄 번호'))")
    else:
        assert saved == {"show": True, "restartType": 1, "countBy": 1, "distance": 1417, "startNumber": 1}

    dialog(chrome, show=False)
    assert numbers(chrome) == [[], []]
    assert page.errors() == []


def test_each_column_is_numbered_and_a_new_section_keeps_the_setting(server, chrome, tmp_path):
    path = tmp_path / "cols.hwpx"
    doc = HwpxDocument()
    for k in range(80):
        doc.add_paragraph(f"단 나누기 {k + 1}")
    doc.save(path)
    page = Page(chrome, server, path)
    click(chrome, "#pg-columns")
    chrome.wait("!!document.querySelector('#columns-dialog[open]')")
    set_field(chrome, "#cd-count", "2")
    chrome.js("document.querySelector('#cd-count').dispatchEvent(new Event('input', {bubbles: true})); 1")
    click(chrome, "#columns-dialog-ok")
    chrome.wait("!document.querySelector('#columns-dialog')")
    dialog(chrome, restart=2)
    entries = chrome.js(ENTRIES)[0]
    assert len({e[1] for e in entries}) == 2  # a number column for each text column
    assert [e[0] for e in entries] == [str(n) for n in range(1, len(entries) + 1)]

    chrome.js("editor.setSel({list: 's0', para: 5, off: 0}); editor.breakSection(); 1")
    assert chrome.js("editor.doc.sections.map(s => !!(s.lineNumbers && s.lineNumbers.show))") == [True, True]
    assert numbers(chrome)[1][0] == "1"  # 구역마다 새로
    page.save()
    assert [bool(s.get("lineNumbers")) for s in load(path.read_bytes()).export()["sections"]] == [True, True]
    assert page.errors() == []
