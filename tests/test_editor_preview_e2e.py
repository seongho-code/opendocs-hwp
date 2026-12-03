"""미리 보기 (print preview) in the browser: pages, zoom, navigation, print options, 인쇄 and closing. Skipped without Chrome."""

from __future__ import annotations

import pytest

from cdp import find_chrome
from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


@pytest.fixture()
def page6(server, chrome, tmp_path):  # noqa: F811
    doc = HwpxDocument()
    doc.add_header("머리말글")
    for k in range(1, 7):
        doc.add_paragraph(f"본문 {k}쪽 입니다", page_break=k > 1)
    path = tmp_path / "six.hwpx"
    doc.save(path)
    page = Page(chrome, server, path)
    assert chrome.js("editor.layout.pages.length") == 6
    yield page
    chrome.js("window.closePreviewForTest?.(); document.querySelector('#preview')?.remove(); 1")


def open_preview(chrome) -> None:
    chrome.js("registry.run('file.preview'); 1")
    chrome.wait("!!document.querySelector('#preview .pv-page')")


def current(chrome) -> str:
    return chrome.js("document.querySelector('#pv-count').textContent")


def shown(chrome) -> list[int]:
    return chrome.js("[...document.querySelectorAll('#pv-pages .pv-page')].filter(e => e.offsetParent !== null).map(e => +e.dataset.page)")


def click(chrome, sel: str) -> None:
    chrome.js(f"document.querySelector('{sel}').click(); 1")


def zoom(chrome, mode: str) -> None:
    chrome.js(f"(() => {{ const z = document.querySelector('#pv-zoom'); z.value = '{mode}'; z.dispatchEvent(new Event('change', {{bubbles: true}})); 1 }})()")


def test_menu_and_shortcut_open_and_esc_closes(page6, chrome):
    assert chrome.js("registry.get('file.preview').label") == "미리 보기"
    assert chrome.js("registry.get('file.preview').shortcut") == "Mod+Alt+P"
    assert chrome.js("!document.querySelector('#preview')")
    chrome.js("editor.scroller.scrollTop = 1500; 1")
    top = chrome.js("editor.scroller.scrollTop")
    chrome.key("p", meta=page6.mac, ctrl=not page6.mac, alt=True)
    chrome.wait("!!document.querySelector('#preview .pv-page')")
    assert chrome.js("!!editor.previewOpen") is True
    chrome.key("Escape")
    chrome.wait("!document.querySelector('#preview')")
    assert chrome.js("!!editor.previewOpen") is False
    assert chrome.js("editor.scroller.scrollTop") == top
    assert page6.errors() == []


def test_navigation_and_go_to(page6, chrome):
    open_preview(chrome)
    zoom(chrome, "page")
    assert shown(chrome) == [1] and "6" in current(chrome) and chrome.js("document.querySelector('#pv-goto').value") == "1"
    click(chrome, "#pv-next")
    assert shown(chrome) == [2]
    click(chrome, "#pv-last")
    assert shown(chrome) == [6]
    click(chrome, "#pv-prev")
    assert shown(chrome) == [5]
    click(chrome, "#pv-first")
    assert shown(chrome) == [1]
    chrome.js("const g = document.querySelector('#pv-goto'); g.value = '4'; g.dispatchEvent(new Event('change', {bubbles: true})); 1")
    assert shown(chrome) == [4]
    chrome.key("PageDown")
    assert shown(chrome) == [5]
    chrome.key("End")
    assert shown(chrome) == [6]
    chrome.key("Home")
    assert shown(chrome) == [1]
    assert "본문 1쪽" in chrome.js("document.querySelector('#pv-pages .pv-page[data-page=\"1\"]').textContent")
    assert page6.errors() == []


def test_zoom_modes(page6, chrome):
    open_preview(chrome)
    zoom(chrome, "two")
    assert shown(chrome) == [1, 2]
    click(chrome, "#pv-next")
    assert shown(chrome) == [3, 4]
    zoom(chrome, "width")
    chrome.wait("document.querySelectorAll('#pv-pages svg').length > 0")
    w = chrome.js("document.querySelector('#pv-pages .pv-page').getBoundingClientRect().width")
    zoom(chrome, "100")
    w100 = chrome.js("document.querySelector('#pv-pages .pv-page').getBoundingClientRect().width")
    zoom(chrome, "75")
    w75 = chrome.js("document.querySelector('#pv-pages .pv-page').getBoundingClientRect().width")
    assert w75 < w100 and w > 0
    zoom(chrome, "multi")
    assert chrome.js("document.querySelectorAll('#pv-pages .pv-page').length") == 6
    assert page6.errors() == []


def test_options_and_print(page6, chrome):
    open_preview(chrome)
    zoom(chrome, "page")
    assert "머리말글" in chrome.js("document.querySelector('#pv-pages .pv-page').textContent")
    chrome.js("const c = document.querySelector('#pv-hide'); c.checked = true; c.dispatchEvent(new Event('change', {bubbles: true})); 1")
    chrome.wait("!document.querySelector('#pv-pages .pv-page').textContent.includes('머리말글')")
    # the editor's own pages are not touched by the preview options
    chrome.js("window.print = () => { window.__printed = (window.__printed || 0) + 1; }; 1")
    click(chrome, "#pv-print")
    chrome.wait("!!document.querySelector('#print-dialog')")
    chrome.js("document.querySelector('#print-dialog').close(); 1")
    click(chrome, "#pv-close")
    chrome.wait("!document.querySelector('#preview')")
    assert page6.errors() == []
