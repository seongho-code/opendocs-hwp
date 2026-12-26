"""The page in `opendocs-hwp app` and on Windows: file paths with drives and backslashes (js/paths.js, the file dialog)
and the WebSocket that tells the server that the window is there (js/window.js). Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import time

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


@pytest.fixture()
def page(server, chrome, tmp_path):
    path = tmp_path / "창.hwpx"
    doc = HwpxDocument()
    doc.add_paragraph("창")
    doc.save(path)
    yield Page(chrome, server, path)
    chrome.js("document.querySelectorAll('dialog[open]').forEach(d => d.close()); 1")


@pytest.mark.parametrize("path, folder, name", [
    ("/Users/홍길동/문서/가.hwp", "/Users/홍길동/문서", "가.hwp"),
    ("/가.hwp", "/", "가.hwp"),
    ("/tmp/역\\슬래시.hwp", "/tmp", "역\\슬래시.hwp"),  # an ordinary character outside Windows
    ("C:\\Users\\홍길동\\가.hwp", "C:\\Users\\홍길동", "가.hwp"),
    ("C:\\가.hwp", "C:\\", "가.hwp"),
    ("\\\\서버\\공유\\가.hwp", "\\\\서버\\공유", "가.hwp"),
])
def test_paths(page, chrome, path, folder, name):
    got = chrome.js("import('/js/paths.js').then(p => { const s = %s; const d = p.dirName(s), n = p.baseName(s); "
                    "return [d, n, p.joinPath(d, n)]; })" % json.dumps(path))
    assert got == [folder, name, path]


FAKE_WINDOWS = """
window.__asked = []; window.__fetch = window.__fetch || window.fetch;
window.fetch = async (url, o) => {
  if (url === '/api/fs') {
    const { path } = JSON.parse(o.body); window.__asked.push(path ?? null);
    const tree = {
      '': { path: '', parent: null, entries: [{ name: 'C:\\\\', dir: true }, { name: 'D:\\\\', dir: true }] },
      'D:\\\\': { path: 'D:\\\\', parent: '', entries: [{ name: '자료', dir: true }] },
      'D:\\\\자료': { path: 'D:\\\\자료', parent: 'D:\\\\', entries: [{ name: '가.hwp', dir: false, size: 10 }] },
    };
    return new Response(JSON.stringify(tree[path ?? ''] ), { status: 200 });
  }
  if (url === '/api/open' || url.endsWith('/save')) { window.__asked.push(JSON.parse(o.body).path); return new Response('{"error":"x"}', { status: 400 }); }
  return window.__fetch(url, o);
};
1"""


def items(chrome):
    return chrome.js("[...document.querySelectorAll('#fd-list li')].map(li => li.firstChild.textContent)")


def test_the_file_dialog_walks_the_drives_of_windows(page, chrome):
    chrome.js(FAKE_WINDOWS)
    try:
        chrome.js("registry.app.openDialog('save'); 1")
        chrome.js("document.getElementById('fd-path').value = '내 PC'; "
                  "document.getElementById('fd-path').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', cancelable: true})); 1")
        chrome.wait("document.querySelectorAll('#fd-list li').length === 2")
        assert items(chrome) == ["C:\\", "D:\\"] and chrome.js("document.getElementById('fd-path').value") == "내 PC"
        chrome.js("document.getElementById('fd-ok').click(); 1")  # nowhere to save yet: told, and the dialog stays
        assert chrome.js("!!document.querySelector('dialog[open]')") and "드라이브" in chrome.js("document.getElementById('toasts').textContent")
        chrome.js("[...document.querySelectorAll('#fd-list li')][1].click(); 1")
        chrome.wait("document.getElementById('fd-path').value === 'D:\\\\'")
        assert items(chrome) == ["⬑ 상위 폴더", "자료"]
        chrome.js("[...document.querySelectorAll('#fd-list li')][1].click(); 1")
        chrome.wait("document.getElementById('fd-path').value === 'D:\\\\자료'")
        chrome.js("document.getElementById('fd-name').value = '나'; document.getElementById('fd-ok').click(); 1")
        chrome.wait("window.__asked.some(p => p && p.startsWith('D:\\\\자료\\\\나.hwp'))")
    finally:
        chrome.js("window.fetch = window.__fetch; 1")


def test_the_server_knows_the_windows_that_are_open(page, chrome, server):
    srv = getattr(server, "server", server)
    before = srv.windows
    chrome.navigate(f"{srv.url}&w=1")
    chrome.wait("document.body.classList.contains('ready')")
    until(lambda: srv.windows == before + 1 and srv.window_seen)
    chrome.js("location.reload(); 1")  # a reloaded page has lost its ?w=1 but still is the window
    time.sleep(0.5)
    chrome.wait("document.body.classList.contains('ready')")
    until(lambda: srv.windows == before + 1)
    chrome.js("sessionStorage.removeItem('opendocs-window'); 1")
    chrome.navigate("about:blank")
    until(lambda: srv.windows == before)


def until(condition, seconds=10.0):
    deadline = time.time() + seconds
    while not condition():
        assert time.time() < deadline
        time.sleep(0.05)
