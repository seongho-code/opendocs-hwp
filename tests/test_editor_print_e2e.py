"""The 인쇄 dialog options: page range, copies and collating, 모아 찍기, page order, 워터마크, 메모 and 머리말·꼬리말 숨기기.
The print DOM (#print-root) is built and checked; nothing is printed (window.print is replaced in the dialog test, and
the PDF checks use the DevTools print-to-PDF of the built DOM). Skipped when Chrome is not installed."""

from __future__ import annotations

import base64
import re

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def six_pages(path):
    doc = HwpxDocument()
    for k in range(1, 7):
        doc.add_paragraph(f"본문 {k}쪽 입니다", page_break=k > 1)
    doc.save(path)
    return path


def prepare(chrome, **options) -> int:
    import json

    return chrome.js(f"window.printApi.preparePrint({json.dumps(options)})")


def sheets(chrome) -> list[str]:
    return chrome.js("[...document.querySelectorAll('#print-root .print-page:not(.print-memo)')].map(e => e.dataset.pages)")


def plan_error(chrome, **options):
    import json

    return chrome.js(f"window.printApi.planPrint({json.dumps(options)}).error ?? null")


@pytest.fixture()
def doc6(server, chrome, tmp_path):
    page = Page(chrome, server, six_pages(tmp_path / "six.hwpx"))
    assert chrome.js("editor.layout.pages.length") == 6
    yield page
    chrome.js("window.printApi.cleanupPrint(); 1")


def caret_on_page(chrome, k: int, end: int | None = None) -> None:
    """The caret (or a selection from the start of page k's paragraph to paragraph `end`) on page k (1-based)."""
    if end is None:
        chrome.js(f"editor.setSel({{list: 's0', para: {k - 1}, off: 2}}); 1")
    else:
        chrome.js(f"""editor.sel = {{anchor: {{list: 's0', para: {k - 1}, off: 1}}, focus: {{list: 's0', para: {end - 1}, off: 3}}}}; 1""")


# -- 인쇄 범위 ------------------------------------------------------------------------------------------------------


def test_default_prints_every_page_in_order(doc6, chrome):
    assert prepare(chrome) == 6
    assert sheets(chrome) == ["1", "2", "3", "4", "5", "6"]
    assert chrome.js("[...document.querySelectorAll('#print-root .print-page svg')].length") == 6
    assert "본문 3쪽" in chrome.js("document.querySelectorAll('#print-root .print-page')[2].textContent")


def test_range_current_page_pages_and_selection(doc6, chrome):
    caret_on_page(chrome, 4)
    assert prepare(chrome, range="current") == 1 and sheets(chrome) == ["4"]
    assert prepare(chrome, range="pages", pages="1-3,5") == 4 and sheets(chrome) == ["1", "2", "3", "5"]
    assert prepare(chrome, range="pages", pages="5-") == 2 and sheets(chrome) == ["5", "6"]
    assert prepare(chrome, range="pages", pages=" 2 , 2, 6 ") == 2 and sheets(chrome) == ["2", "6"]  # no repeats, ascending
    caret_on_page(chrome, 2, end=3)
    assert prepare(chrome, range="selection") == 2 and sheets(chrome) == ["2", "3"]
    # a collapsed caret is no selection
    caret_on_page(chrome, 2)
    assert "선택" in plan_error(chrome, range="selection")


@pytest.mark.parametrize("pages", ["", "0", "7", "3-1", "1-9", "a", "1,,x", "1-2-3"])
def test_bad_page_ranges_are_refused(doc6, chrome, pages):
    assert plan_error(chrome, range="pages", pages=pages)
    with pytest.raises(Exception):
        prepare(chrome, range="pages", pages=pages)
    assert chrome.js("!document.querySelector('#print-root')")


# -- 매수, 한 부씩, 쪽 순서 ----------------------------------------------------------------------------------------


def test_copies_collate_and_reverse(doc6, chrome):
    assert prepare(chrome, range="pages", pages="1-3", copies=2, collate=True) == 6
    assert sheets(chrome) == ["1", "2", "3", "1", "2", "3"]
    assert prepare(chrome, range="pages", pages="1-3", copies=2, collate=False) == 6
    assert sheets(chrome) == ["1", "1", "2", "2", "3", "3"]
    assert prepare(chrome, range="pages", pages="2-4", reverse=True) == 3 and sheets(chrome) == ["4", "3", "2"]
    assert prepare(chrome, range="pages", pages="1-2", copies=2, collate=True, reverse=True) == 4
    assert sheets(chrome) == ["2", "1", "2", "1"]
    for bad in (0, 100, 1.5 if False else -1):
        assert plan_error(chrome, copies=bad)


# -- 모아 찍기 -----------------------------------------------------------------------------------------------------


def test_n_up_groups_scales_and_fits_the_sheet(doc6, chrome):
    assert prepare(chrome, nup=2) == 3
    assert sheets(chrome) == ["1,2", "3,4", "5,6"]
    # a portrait page: two side by side on a landscape sheet of the same paper
    first = chrome.js("""(() => { const s = document.querySelector('#print-root .print-page');
      return [s.style.width, s.style.height, s.querySelectorAll('.nup-cell').length]; })()""")
    assert abs(float(first[0][:-2]) - 11.6929) < 1e-3 and abs(float(first[1][:-2]) - 8.2677) < 1e-3 and first[2] == 2
    scale = chrome.js("[...document.querySelectorAll('#print-root .nup-cell')].map(c => +c.dataset.scale)")
    assert all(0.3 < s < 0.8 for s in scale)
    css = chrome.js("document.getElementById('print-style').textContent")
    assert re.search(r"@page pg\d+ \{ size: 297\.01mm 209\.99mm|size: 29\d\.\d+mm 2\d\d\.\d+mm", css) or "297" in css
    # the cells stay inside the sheet and do not overlap
    ok = chrome.js("""(() => { const px = v => parseFloat(v);
      return [...document.querySelectorAll('#print-root .print-page')].every(s => {
        const W = px(s.style.width), H = px(s.style.height);
        const cs = [...s.querySelectorAll('.nup-cell')].map(c => [px(c.style.left), px(c.style.top), px(c.style.width), px(c.style.height)]);
        return cs.every(([x, y, w, h]) => x >= 0 && y >= 0 && x + w <= W + 1e-6 && y + h <= H + 1e-6)
          && cs.every((a, i) => cs.every((b, j) => i >= j || a[0] + a[2] <= b[0] + 1e-6 || b[0] + b[2] <= a[0] + 1e-6 || a[1] + a[3] <= b[1] || b[1] + b[3] <= a[1]));
      }); })()""")
    assert ok
    assert prepare(chrome, nup=4) == 2 and sheets(chrome) == ["1,2,3,4", "5,6"]
    assert abs(float(chrome.js("document.querySelector('#print-root .print-page').style.width")[:-2]) - 8.2677) < 1e-3  # 4-up keeps the paper
    assert prepare(chrome, nup=8) == 1 and sheets(chrome) == ["1,2,3,4,5,6"]
    assert chrome.js("document.querySelectorAll('#print-root .nup-cell').length") == 6
    # page order: the sheets come last first, the pages on one sheet stay in reading order
    assert prepare(chrome, nup=2, reverse=True) == 3 and sheets(chrome) == ["5,6", "3,4", "1,2"]
    assert prepare(chrome, nup=2, range="pages", pages="1-3", copies=2) == 4
    assert sheets(chrome) == ["1,2", "3", "1,2", "3"]
    assert plan_error(chrome, nup=3)


def test_n_up_prints_to_the_right_number_of_pdf_sheets(doc6, chrome):
    for nup, sheets_n in ((1, 6), (2, 3), (4, 2), (8, 1)):
        prepare(chrome, nup=nup)
        data = chrome.call("Page.printToPDF", preferCSSPageSize=True, printBackground=True)["data"]
        pdf = base64.b64decode(data)
        assert len(re.findall(rb"/Type\s*/Page[^s]", pdf)) == sheets_n, nup


# -- 워터마크 ------------------------------------------------------------------------------------------------------


def set_background(chrome) -> None:
    chrome.js("""(() => { const id = editor.borderFillWith(Number(Object.keys(editor.doc.borderFills)[0]) || 1,
        { sides: Object.fromEntries(['left', 'right', 'top', 'bottom'].map(k => [k, { type: 'NONE', width: 0.1, color: '#000000' }])), fill: '#E8F5E9' });
      editor.setPageBorder('BOTH', { textBorder: 'PAPER', headerInside: false, footerInside: false, fillArea: 'PAPER',
        offset: [1417, 1417, 1417, 1417], borderFill: id }); })(); 1""")


def test_watermark_can_be_left_out(doc6, chrome):
    assert chrome.js("window.printApi.planPrint({}).error ?? 'ok'") == "ok"
    facts = chrome.js("(async () => { const P = await import('/js/print.js'); return P.printFacts(editor); })()")
    assert facts["background"] is False and facts["memos"] == 0
    set_background(chrome)
    assert chrome.js("(async () => { const P = await import('/js/print.js'); return P.printFacts(editor).background; })()") is True
    prepare(chrome)
    assert chrome.js("document.getElementById('print-root').innerHTML.toUpperCase().includes('#E8F5E9')")
    prepare(chrome, watermark=False)
    html = chrome.js("document.getElementById('print-root').innerHTML.toUpperCase()")
    assert "#E8F5E9" not in html and "본문 1쪽" in chrome.js("document.getElementById('print-root').textContent")
    # the page on screen is untouched
    assert chrome.js("editor.doc.sections[0].pageBorder.BOTH.borderFill") >= 0


# -- 메모 ----------------------------------------------------------------------------------------------------------


def add_memo(chrome, page_no: int, text: str) -> None:
    caret_on_page(chrome, page_no)
    assert chrome.js(f"editor.insertMemo({{text: {text!r}, author: '검토자', date: '2026-12-03 10:00'}})") is None


def test_memos_are_listed_on_extra_sheets(doc6, chrome):
    add_memo(chrome, 2, "둘째 쪽 메모 내용")
    add_memo(chrome, 5, "다섯째 쪽 메모\n두 줄")
    assert prepare(chrome) == 6  # memos are not printed unless asked
    assert chrome.js("document.querySelectorAll('#print-root .print-memo').length") == 0
    assert prepare(chrome, memos=True) == 7
    memo = chrome.js("[...document.querySelectorAll('#print-root .print-memo')].map(e => e.textContent)")
    assert len(memo) == 1 and "둘째 쪽 메모 내용" in memo[0] and "다섯째 쪽 메모" in memo[0] and "검토자" in memo[0]
    assert "(2쪽" in memo[0] and "(5쪽" in memo[0]
    assert sheets(chrome) == ["1", "2", "3", "4", "5", "6"]
    # only the memos of the printed pages
    assert prepare(chrome, memos=True, range="pages", pages="5") == 2
    memo = chrome.js("[...document.querySelectorAll('#print-root .print-memo')].map(e => e.textContent)")
    assert "다섯째" in memo[0] and "둘째" not in memo[0]
    assert prepare(chrome, memos=True, range="pages", pages="1,3") == 2 and sheets(chrome) == ["1", "3"]
    assert chrome.js("document.querySelectorAll('#print-root .print-memo').length") == 0
    # the memo sheet is one more PDF page
    prepare(chrome, memos=True)
    pdf = base64.b64decode(chrome.call("Page.printToPDF", preferCSSPageSize=True, printBackground=True)["data"])
    assert len(re.findall(rb"/Type\s*/Page[^s]", pdf)) == 7


# -- 머리말·꼬리말 숨기기 ------------------------------------------------------------------------------------------


def test_header_and_footer_can_be_hidden_for_one_print(doc6, chrome):
    chrome.js("editor.insertHeaderFooter('header'); 1")
    chrome.type("머리말입니다")
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.insertHeaderFooter('footer'); 1")
    chrome.type("꼬리말입니다")
    chrome.js("editor.setSel(editor.firstPos('s0')); 1")
    prepare(chrome)
    text = chrome.js("document.getElementById('print-root').textContent")
    assert text.count("머리말입니다") == 6 and text.count("꼬리말입니다") == 6
    prepare(chrome, hideFurniture=True)
    text = chrome.js("document.getElementById('print-root').textContent")
    assert "머리말입니다" not in text and "꼬리말입니다" not in text and text.count("입니다") == 6  # the body stays
    # the document keeps them
    assert chrome.js("editor.layout.pages.every(p => !!p.header && !!p.footer)")
    chrome.js("editor.visible.add(0); editor.paintPages(); 1")
    assert "머리말입니다" in chrome.js("editor.pageEls[0].querySelector('svg.content').textContent")


# -- the dialog ----------------------------------------------------------------------------------------------------


def test_print_dialog_builds_the_options_and_prints(doc6, chrome):
    chrome.js("window.__printed = null; window.print = () => { window.__printed = [...document.querySelectorAll('#print-root .print-page')].map(e => e.dataset.pages); }; localStorage.removeItem('opendocs-print-options'); 1")
    chrome.js("registry.run('file.print'); 1")
    chrome.wait("!!document.querySelector('#print-dialog[open]')")
    assert chrome.js("[...document.querySelectorAll('#pr-range option')].map(o => o.value)") == ["all", "current", "pages"]
    assert chrome.js("document.querySelector('#pr-pages').disabled") is True
    assert chrome.js("document.querySelector('#pr-watermark').disabled") is True  # no page background
    assert chrome.js("document.querySelector('#pr-memos').disabled") is True  # no memos
    assert chrome.js("document.querySelector('#pr-collate').disabled") is True  # one copy
    assert "PDF" in chrome.js("document.querySelector('#print-note').textContent")

    def field(sel, value):
        chrome.js(f"""(() => {{ const el = document.querySelector('{sel}'); el.value = '{value}';
          el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")

    field("#pr-range", "pages")
    assert chrome.js("document.querySelector('#pr-pages').disabled") is False
    field("#pr-pages", "9")
    chrome.js("document.querySelector('#print-dialog-ok').click(); 1")
    assert chrome.js("document.querySelector('#print-dialog-error').textContent").strip() != ""
    assert chrome.js("!!document.querySelector('#print-dialog[open]')")
    field("#pr-pages", "1-4")
    field("#pr-copies", "2")
    assert chrome.js("document.querySelector('#pr-collate').disabled") is False
    field("#pr-nup", "2")
    field("#pr-order", "reverse")
    chrome.js("document.querySelector('#print-dialog-ok').click(); 1")
    chrome.wait("window.__printed !== null")
    assert chrome.js("window.__printed") == ["3,4", "1,2", "3,4", "1,2"]
    # the choices are remembered (not the range)
    stored = chrome.js("JSON.parse(localStorage.getItem('opendocs-print-options'))")
    assert stored["copies"] == 2 and stored["nup"] == 2 and stored["reverse"] is True and stored["range"] == "all"
    chrome.js("window.printApi.cleanupPrint(); localStorage.removeItem('opendocs-print-options'); 1")
