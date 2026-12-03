"""문서 이력 관리 in the browser (headless Chrome): the dialog from the 파일 and 보안 menus, saving versions with a description,
reading a version, opening it as a new document, comparing it with the document, deleting one and all (with the second click),
and the file on disk after each step. Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument, history as H
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import closed, fill, press

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def source(tmp_path, hwp: bool):
    d = HwpxDocument()
    d.add_paragraph("첫째 문단입니다")
    d.add_paragraph("둘째 문단")
    path = tmp_path / ("이력" + (".hwp" if hwp else ".hwpx"))
    path.write_bytes(d.to_hwp_bytes() if hwp else d.to_bytes())
    return path


def on_disk(path) -> list[tuple]:
    return [(v.n, v.author, v.desc) for v in H.list_versions(H.open_bytes(path.read_bytes()))]


def rows(chrome) -> list[list[str]]:
    return chrome.js("[...document.querySelectorAll('#hist-list li.hist-item')].map(li => [...li.children].map(c => c.textContent))")


def open_dialog(chrome, command="file.history"):
    chrome.js(f"registry.run({json.dumps(command)}); 1")
    chrome.wait("!!document.getElementById('hist-list') && !!document.getElementById('hist-note').textContent")


def add_version(chrome, desc: str, author: str | None = None) -> None:
    n = len(rows(chrome))
    fill(chrome, "hist-desc", desc)
    if author is not None:
        fill(chrome, "hist-author", author)
    press(chrome, "hist-save")
    chrome.wait(f"document.querySelectorAll('#hist-list li.hist-item').length === {n + 1}")


def type_text(chrome, text: str) -> None:
    chrome.js(f"editor.setSel(editor.firstPos('s0')); editor.insertText({json.dumps(text)}); 1")


@FORMATS
def test_dialog_saves_reads_opens_and_compares_versions(server, chrome, tmp_path, hwp):
    path = source(tmp_path, hwp)
    page = Page(chrome, server, path)
    assert chrome.js("registry.isEnabled('file.history')")
    open_dialog(chrome)
    assert "저장된 이력이 없습니다" in chrome.js("document.getElementById('hist-list').textContent")
    # an empty description is refused in the dialog; the author defaults from the 사용자 정보 / 변경 추적 작성자 / 문서 정보
    press(chrome, "hist-save")
    assert "설명" in chrome.js("document.getElementById('hist-error').textContent")
    assert chrome.js("document.getElementById('hist-author').value") != ""
    add_version(chrome, "처음 상태", "홍길동")
    assert on_disk(path) == [(1, "홍길동", "처음 상태")]
    r = rows(chrome)
    assert r[0][0] == "1" and r[0][2] == "홍길동" and r[0][3] == "처음 상태" and r[0][4] == "이 편집기"
    assert chrome.js("editor.dirty") is False
    # the version is selected after saving and its text is shown
    assert "첫째 문단입니다" in chrome.js("document.getElementById('hist-text').textContent")
    # edit the document (unsaved) and save another version: the dialog saves the document first
    press(chrome, "hist-close")
    closed(chrome, "history-dialog")
    type_text(chrome, "추가")
    assert chrome.js("editor.dirty") is True
    open_dialog(chrome)
    add_version(chrome, "추가 입력", "김철수")
    assert [(n, d) for n, _, d in on_disk(path)] == [(1, "처음 상태"), (2, "추가 입력")]
    assert chrome.js("editor.dirty") is False
    assert load(path.read_bytes()).export()["sections"][0]["paragraphs"]
    # read the first version: it has the old text
    chrome.js("document.querySelector('#hist-list li[data-n=\"1\"]').click(); 1")
    chrome.wait("document.getElementById('hist-text').textContent.startsWith('첫째 문단입니다')")
    chrome.js("document.querySelector('#hist-list li[data-n=\"2\"]').click(); 1")
    chrome.wait("document.getElementById('hist-text').textContent.startsWith('추가첫째 문단입니다')")
    # compare version 1 with the current document: a new unsaved document with the added text as a tracked change
    first = chrome.js("editor.docId")
    chrome.js("document.querySelector('#hist-list li[data-n=\"1\"]').click(); 1")
    press(chrome, "hist-compare")
    chrome.wait(f"editor.docId !== {json.dumps(first)} && !!editor.layout")
    closed(chrome, "history-dialog")
    assert chrome.js("document.getElementById('doc-name').textContent").startswith("문서 비교 (")
    chrome.wait("editor.doc.track && editor.doc.track.changes.length >= 1")
    # back to the document and open version 1 as a new document
    chrome.js(f"location.hash = '#doc={first}'; location.reload(); 1")
    chrome.wait(f"window.editor && editor.layout && editor.docId === {json.dumps(first)} && document.body.classList.contains('ready')")
    open_dialog(chrome)
    chrome.js("document.querySelector('#hist-list li[data-n=\"1\"]').click(); 1")
    press(chrome, "hist-open")
    chrome.wait(f"editor.docId !== {json.dumps(first)} && !!editor.layout")
    closed(chrome, "history-dialog")
    assert "(버전 1)" in chrome.js("document.getElementById('doc-name').textContent")
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.map(i => i.t ?? '').join('')") == "첫째 문단입니다"
    assert chrome.js("editor.dirty") is False
    assert on_disk(path) == [(1, "홍길동", "처음 상태"), (2, "김철수", "추가 입력")]
    assert page.errors() == []


@FORMATS
def test_delete_one_then_clear_all_needs_a_second_click(server, chrome, tmp_path, hwp):
    path = source(tmp_path, hwp)
    page = Page(chrome, server, path)
    open_dialog(chrome)
    add_version(chrome, "하나", "가")
    add_version(chrome, "둘", "나")
    add_version(chrome, "셋", "다")
    assert [d for _, _, d in on_disk(path)] == ["하나", "둘", "셋"]
    chrome.js("document.querySelector('#hist-list li[data-n=\"2\"]').click(); 1")
    chrome.wait("document.getElementById('hist-text').textContent.includes('첫째')")
    assert chrome.js("document.querySelector('#hist-list li.on').dataset.n") == "2"
    press(chrome, "hist-delete")  # the first click only asks
    assert chrome.js("document.getElementById('hist-delete').textContent") == "정말 삭제"
    assert [d for _, _, d in on_disk(path)] == ["하나", "둘", "셋"]
    press(chrome, "hist-delete")
    chrome.wait("document.querySelectorAll('#hist-list li.hist-item').length === 2")
    assert [d for _, _, d in on_disk(path)] == ["하나", "셋"]
    press(chrome, "hist-clear")
    assert chrome.js("document.getElementById('hist-clear').textContent") == "정말 모두 지우기"
    press(chrome, "hist-clear")
    chrome.wait("document.querySelectorAll('#hist-list li.hist-item').length === 0")
    assert on_disk(path) == []
    # a normal save afterwards does not bring them back
    type_text(chrome, "!")
    press(chrome, "hist-close")
    closed(chrome, "history-dialog")
    page.save()
    assert on_disk(path) == []
    assert page.errors() == []


def test_a_new_unsaved_document_cannot_keep_a_version_yet(server, chrome):
    srv_doc = server.session.new()
    chrome.navigate(server.url + f"#doc={srv_doc.id}")
    chrome.wait(f"window.editor && editor.layout && editor.docId === '{srv_doc.id}' && document.body.classList.contains('ready')")
    open_dialog(chrome)
    fill(chrome, "hist-desc", "설명")
    press(chrome, "hist-save")
    chrome.wait("document.getElementById('hist-error').textContent.includes('먼저 저장')")
    assert len(rows(chrome)) == 0


def test_the_command_is_in_the_file_and_security_menus(chrome):
    ids = chrome.js("""(async () => { const L = await import('/js/cmd-layout.js'); const out = {};
      const walk = (items, m) => { for (const i of items) { if (typeof i === 'string') (out[i] ||= []).push(m); else if (i.items) walk(i.items, m); } };
      for (const m of L.MENUS) walk(m.items, m.label); return out; })()""")
    assert ids["file.history"] == ["파일", "보안"]
    assert ids["security.privacy"] == ["보안"] and ids["security.privacy.save"] == ["보안"]
