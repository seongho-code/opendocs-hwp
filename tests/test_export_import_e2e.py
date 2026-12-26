"""Save as TXT/HTML/Markdown and open .md/.html in the browser (headless Chrome): the format chooser of the save-as dialog, its
options and note, the export that leaves the document as it is, and opening foreign files as new unsaved documents.
Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest
from cdp import find_chrome
from test_convert_losses import source
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def open_save_as(chrome):
    chrome.js("document.querySelector('#btn-saveas').click(); 1")
    chrome.wait("document.querySelector('#file-dialog').open && document.querySelector('#fd-list').children.length > 0")


def choose(chrome, name, fmt=None):
    chrome.js(f"""(() => {{
      document.querySelector('#fd-name').value = {json.dumps(name)};
      {"const f = document.querySelector('#fd-format'); f.value = " + json.dumps(fmt) + "; f.dispatchEvent(new Event('change'));" if fmt else ""}
      return 1; }})()""")


def test_save_as_chooser_and_export(server, chrome, tmp_path):
    path = sample(tmp_path / "doc.hwpx")
    before = path.read_bytes()
    page = Page(chrome, server, path)
    open_save_as(chrome)
    values = chrome.js("[...document.querySelectorAll('#fd-format option')].map(o => o.value)")
    assert values[:2] == ["hwpx", "hwp"] and {"txt", "html", "md"} <= set(values)
    # the options and the note of the chosen format
    choose(chrome, "out", "md")
    note = chrome.js("document.querySelector('#fd-note').textContent")
    assert note and chrome.js("document.querySelectorAll('#fd-options input, #fd-options select').length") > 0
    chrome.js("document.querySelector('#fd-ok').click(); 1")
    chrome.wait("!!document.querySelector('.toast') && /내보냈습니다/.test(document.querySelector('#toasts').textContent)")
    out = tmp_path / "out.md"
    assert out.is_file() and "첫 문단" in out.read_text(encoding="utf-8") and "| 가 | 나 |" in out.read_text(encoding="utf-8")
    # the document is as it was: same file, same name, nothing to save
    assert chrome.js("editor.dirty") is False
    assert chrome.js("document.querySelector('#toasts').textContent").count("바뀌지 않았") >= 1
    assert path.read_bytes() == before
    assert chrome.js("document.title + ' ' + document.body.innerText").find("doc.hwpx") >= 0

    # a typed extension chooses the format
    open_save_as(chrome)
    choose(chrome, "typed.html")
    chrome.js("document.querySelector('#fd-ok').click(); 1")
    chrome.wait("/typed\\.html/.test(document.querySelector('#toasts').textContent)")
    html = (tmp_path / "typed.html").read_text(encoding="utf-8")
    assert html.lstrip().lower().startswith("<!doctype html>") and "<table" in html

    # the native save-as still works
    open_save_as(chrome)
    choose(chrome, "again", "hwpx")
    chrome.js("document.querySelector('#fd-ok').click(); 1")
    chrome.wait("/again\\.hwpx에 저장/.test(document.querySelector('#toasts').textContent)")
    assert (tmp_path / "again.hwpx").is_file()
    assert page.errors() == []


def test_export_error_is_shown(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "e.hwpx"))
    open_save_as(chrome)
    (tmp_path / "x.txt").mkdir()
    choose(chrome, "x.txt")
    chrome.js("document.querySelector('#fd-ok').click(); 1")
    chrome.wait("!!document.querySelector('.toast.error')")
    assert chrome.js("document.querySelector('.toast.error').textContent")
    page.errors()


@pytest.mark.parametrize("name,text,first", [
    ("page.md", "# 큰 제목\n\n본문 **굵게**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n", "큰 제목"),
    ("page.html", "<h1>큰 제목</h1><p>본문 <b>굵게</b></p><table><tr><td>1<td>2</table>", "큰 제목"),
])
def test_open_markdown_and_html(server, chrome, tmp_path, name, text, first):
    page = Page(chrome, server, sample(tmp_path / "base.hwpx"))
    (tmp_path / name).write_text(text, encoding="utf-8")
    chrome.js("document.querySelector('#btn-open').click(); 1")
    chrome.wait("document.querySelector('#file-dialog').open && document.querySelector('#fd-list').children.length > 0")
    names = chrome.js("[...document.querySelectorAll('#fd-list li')].map(li => li.textContent)")
    assert any(name in n for n in names), names
    chrome.js(f"""(() => {{ const li = [...document.querySelectorAll('#fd-list li')].find(l => l.textContent.includes({json.dumps(name)}));
      li.click(); document.querySelector('#fd-ok').click(); return 1; }})()""")
    chrome.wait("/새 문서/.test(document.querySelector('#toasts').textContent)")
    assert chrome.js(f"editor.doc.sections[0].paragraphs[0].items.map(i => i.t || '').join('').includes({json.dumps(first)})")
    assert chrome.js("document.body.innerText").count(name.split(".")[0] + ".hwpx") >= 1
    assert (tmp_path / name).read_text(encoding="utf-8") == text
    assert page.errors() == []


def test_what_a_save_or_export_left_out_is_listed(server, chrome, tmp_path):
    path = tmp_path / "lossy.hwpx"
    path.write_bytes(source())  # a cell with a field name, which HWP 5.0 cannot keep
    page = Page(chrome, server, path)
    for name, said in (("lossy.hwp", "셀 필드 이름 1개"), ("lossy.txt", None)):
        open_save_as(chrome)
        choose(chrome, name)
        chrome.js("document.querySelector('#fd-ok').click(); 1")
        chrome.wait(f"document.querySelector('#toasts').textContent.includes({json.dumps(name)})")
        if said:
            chrome.wait(f"(document.querySelector('.toast.warn') || {{}}).textContent?.includes({json.dumps(said)})")
    assert page.errors() == []
