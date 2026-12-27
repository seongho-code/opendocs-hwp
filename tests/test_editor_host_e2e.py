"""The page's side of the Mac app (js/host.js): with the app's message handler (window.webkit.messageHandlers.odhHost,
stood in for here) printing goes to the app and the print root stays until it answers, and the page tells the app
its title, file and unsaved state and the files to list under 최근 문서. Without it nothing changes (the other print
tests). Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FAKE_HOST = """
window.__host = []; window.__hostReply = null; window.__browserPrint = 0;
window.print = () => { window.__browserPrint++; };
window.webkit = { messageHandlers: { odhHost: { postMessage(m) {
  window.__host.push(m);
  if (m.op === 'print') return new Promise(r => { window.__hostReply = r; });
  return Promise.resolve(null);
} } } };
1"""


def two_pages(path, text="첫 쪽"):
    doc = HwpxDocument()
    doc.add_paragraph(text)
    doc.add_paragraph("둘째 쪽", page_break=True)
    doc.save(path)
    return path


@pytest.fixture()
def app_page(server, chrome, tmp_path):
    page = Page(chrome, server, two_pages(tmp_path / "앱 문서.hwpx"))
    chrome.js(FAKE_HOST)
    yield page
    chrome.js("window.printApi.cleanupPrint(); editor.markSaved(editor.doc, {}); delete window.webkit; 1")


def messages(chrome, op):
    return chrome.js(f"window.__host.filter(m => m.op === '{op}')")


def test_printing_goes_to_the_app_and_the_print_root_stays_until_it_answers(app_page, chrome):
    chrome.js("window.__printed = window.printApi.printDocument({}).then(() => 'done'); 1")
    chrome.wait("window.__host.some(m => m.op === 'print')")
    assert chrome.js("document.querySelectorAll('#print-root .print-page').length") == 2
    assert chrome.js("window.__browserPrint") == 0  # not the browser's print
    # WebKit sends afterprint when it has drawn the pages, before the print panel is closed: the root stays
    chrome.js("window.dispatchEvent(new Event('afterprint')); 1")
    assert chrome.js("!!document.getElementById('print-root')")
    chrome.js("window.__hostReply(true); 1")
    assert chrome.js("window.__printed") == "done"
    assert chrome.js("!document.getElementById('print-root')")
    # outside a print the afterprint clean-up still works as before
    chrome.js("window.printApi.preparePrint({}).then(() => window.dispatchEvent(new Event('afterprint')))")
    assert chrome.js("!document.getElementById('print-root')")


def test_the_print_dialog_names_the_app_print_panel(app_page, chrome):
    chrome.js("registry.run('file.print'); 1")
    chrome.wait("document.querySelector('#print-dialog')")
    note = chrome.js("document.getElementById('print-note').textContent")
    assert "PDF 단추" in note and "브라우저" not in note
    chrome.js("document.querySelector('#print-dialog').remove(); 1")


def test_title_file_and_unsaved_state_are_told_to_the_app(app_page, chrome, tmp_path):
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}); editor.insertText('가'); 1")
    chrome.wait("window.__host.some(m => m.op === 'state' && m.dirty)")
    last = messages(chrome, "state")[-1]
    assert last == {"op": "state", "name": "앱 문서.hwpx", "path": str(tmp_path / "앱 문서.hwpx"), "dirty": True}
    count = len(messages(chrome, "state"))
    chrome.js("editor.insertText('나'); 1")  # the same state again is not sent again
    chrome.wait("editor.doc.sections[0].paragraphs[0].items.map(i => i.t ?? '').join('').startsWith('가나')")
    assert len(messages(chrome, "state")) == count
    # saved, then another file opened: its name in the title bar and in 최근 문서
    chrome.js("editor.markSaved(editor.doc, {}); 1")
    other = two_pages(tmp_path / "다른 문서.hwpx", "다른")
    chrome.js(f"window.appApi.openPath({str(other)!r}).then(() => 1)")
    chrome.wait("window.__host.some(m => m.op === 'recent')")
    assert messages(chrome, "recent") == [{"op": "recent", "path": str(other)}]
    chrome.wait("window.__host.filter(m => m.op === 'state').at(-1).name === '다른 문서.hwpx'")
    assert messages(chrome, "state")[-1] == {"op": "state", "name": "다른 문서.hwpx", "path": str(other), "dirty": False}


# -- PDF로 저장 ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("app_works", [True, False])
def test_pdf_goes_to_the_app_and_falls_back_to_the_server(app_page, chrome, server, tmp_path, monkeypatch, app_works):
    rendered = []
    monkeypatch.setattr(server, "print_pdf", lambda page: rendered.append(page) or b"%PDF-1.4 from the server")
    chrome.js("""(() => { const post = window.webkit.messageHandlers.odhHost.postMessage;
      window.webkit.messageHandlers.odhHost.postMessage = m => m.op === 'pdf'
        ? (window.__host.push(m), Promise.resolve(%s)) : post(m); })(); 1""" % ("{ok: true}" if app_works else "{ok: false, error: 'x'}"))
    chrome.js("localStorage.removeItem('opendocs-print-options'); registry.run('file.pdf'); 1")
    chrome.wait("!!document.querySelector('#print-dialog[open]')")
    chrome.js("document.querySelector('#print-dialog-ok').click(); 1")
    chrome.wait("document.querySelector('#file-dialog').open && !!document.querySelector('#fd-list li')")
    chrome.js("document.querySelector('#fd-name').value = 'app'; document.querySelector('#fd-ok').click(); 1")
    chrome.wait("document.querySelector('#toasts').textContent.includes('PDF로 저장했습니다')")
    sent = messages(chrome, "pdf")[0]
    assert sent["path"].endswith("app.pdf") and ">첫</text>" in sent["html"] and 'href="style.css"' in sent["html"]
    target = tmp_path / "app.pdf"
    assert bool(rendered) is (not app_works) and target.exists() is (not app_works)
    assert chrome.js("!document.getElementById('print-root')") and chrome.js("window.__browserPrint") == 0
