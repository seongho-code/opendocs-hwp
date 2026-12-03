"""문서 비교 in the browser (headless Chrome): the 검토 > 문서 비교 dialog, the new unsaved document with tracked changes, the
변경 내용 list of the side pane (click to jump, formatting changes listed), and accepting or rejecting every change. Skipped
when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from compare_lib import report_pair, texts as model_texts
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import closed, dialog_open, fill, press

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

TEXTS = """(() => { const out = [];
  const visit = ps => { for (const p of ps) { out.push(p.items.map(i => i.t ?? '').join(''));
    for (const it of p.items) if (!('t' in it) && it.lists) for (const l of it.lists) visit(l.paragraphs); } };
  for (const s of editor.doc.sections) visit(s.paragraphs); return out; })()"""


def doc_texts(chrome) -> list[str]:
    return [t for t in chrome.js(TEXTS) if t]


def files(tmp_path, hwp: bool):
    old, new = report_pair(hwp)
    ext = ".hwp" if hwp else ".hwpx"
    a, b = tmp_path / ("이전" + ext), tmp_path / ("새것" + ext)
    a.write_bytes(old)
    b.write_bytes(new)
    return a, b, old, new


def run_compare(chrome, other, *, author: str = "검토자", newer_current: bool = False) -> None:
    first = chrome.js("editor.docId")
    chrome.js("registry.run('review.compare'); 1")
    assert dialog_open(chrome, "compare-dialog")
    fill(chrome, "cmp-path", str(other))
    fill(chrome, "cmp-author", author)
    if newer_current:
        chrome.js("document.getElementById('cmp-newer-current').click(); 1")
    press(chrome, "cmp-ok")
    chrome.wait(f"editor.docId !== {json.dumps(first)} && !!editor.layout")
    closed(chrome, "compare-dialog")


@FORMATS
def test_compare_dialog_opens_a_new_document_with_the_changes_listed(chrome, server, tmp_path, hwp):
    a, b, old, new = files(tmp_path, hwp)
    page = Page(chrome, server, a)
    run_compare(chrome, b)
    ext = ".hwp" if hwp else ".hwpx"
    name = chrome.js("document.getElementById('doc-name').textContent")
    assert name.startswith("문서 비교 (") and name.endswith(ext)
    assert chrome.js("document.getElementById('doc-name').title") == "저장하지 않은 새 문서"
    assert chrome.js("editor.dirty") is False
    # the side pane shows the list of changes, with the author, and the formatting changes of the comparison
    chrome.wait("!document.getElementById('changes-list').hidden")
    items = chrome.js("[...document.querySelectorAll('#changes-list li.chg:not(.fmt)')].map(li => [li.className, li.textContent])")
    assert len(items) >= 5 and any("ins" in c for c, _ in items) and any("del" in c for c, _ in items)
    assert any("검토자" in t for _, t in items)
    assert "삽입" in chrome.js("document.getElementById('chg-sum').textContent")
    fmts = chrome.js("[...document.querySelectorAll('#changes-list li.fmt')].map(li => li.textContent)")
    assert any("그림 바뀜" in t for t in fmts)
    # the document shows the changes: marked text and framed objects, with the new text in the body
    assert chrome.js("editor.doc.track.changes.length") >= 5
    assert chrome.js("editor.doc.track.authors.map(a => a.name)") == ["검토자"]
    assert page.errors() == []


@FORMATS
def test_clicking_a_change_in_the_list_jumps_to_it(chrome, server, tmp_path, hwp):
    a, b, *_ = files(tmp_path, hwp)
    page = Page(chrome, server, a)
    run_compare(chrome, b)
    chrome.wait("document.querySelectorAll('#changes-list li.chg').length > 3")
    got = chrome.js("""(() => { const li = [...document.querySelectorAll('#changes-list li.chg:not(.fmt)')]
        .find(x => x.textContent.includes('사라집니다')); li.click();
        const s = editor.sel; const p = editor.doc.sections[0].paragraphs[s.para ?? s.focus?.para ?? 0];
        return p ? p.items.map(i => i.t ?? '').join('') : null; })()""")
    assert got and "사라집니다" in got
    # a formatting change jumps too (the picture)
    chrome.js("document.querySelector('#changes-list li.fmt').click(); 1")
    assert chrome.js("editor.sel !== null && editor.sel !== undefined") is True
    assert page.errors() == []


@FORMATS
def test_accept_all_gives_the_new_text_and_reject_all_the_old(chrome, server, tmp_path, hwp):
    a, b, old, new = files(tmp_path, hwp)
    page = Page(chrome, server, a)
    run_compare(chrome, b)
    chrome.js("registry.run('review.rejectAll'); 1")
    chrome.wait("editor.doc.track.changes.length === 0 || !document.querySelector('#changes-list li.chg:not(.fmt)')")
    assert doc_texts(chrome) == model_texts(load(old).export())
    chrome.js("editor.undo(); 1")
    chrome.wait("editor.doc.track.changes.length > 0")
    chrome.js("registry.run('review.acceptAll'); 1")
    chrome.wait("!document.querySelector('#changes-list li.chg:not(.fmt)')")
    assert doc_texts(chrome) == model_texts(load(new).export())
    # what was accepted saves as a plain document, with no tracked change left
    out = tmp_path / ("결과" + a.suffix)
    chrome.js(f"""(async () => {{ const r = await fetch('/api/doc/' + editor.docId + '/save', {{method: 'POST',
      headers: {{'X-OpenDocs-Token': sessionStorage.getItem('opendocs-token'), 'Content-Type': 'application/json'}},
      body: JSON.stringify({{model: editor.serialize(), path: {json.dumps(str(out))}}})}}); window.__saved = r.status; }})(); 1""")
    chrome.wait("window.__saved !== undefined")
    assert chrome.js("window.__saved") == 200
    assert model_texts(load(out.read_bytes()).export()) == model_texts(load(new).export())
    assert page.errors() == []


@FORMATS
def test_the_current_document_can_be_the_newer_one(chrome, server, tmp_path, hwp):
    a, b, old, new = files(tmp_path, hwp)
    page = Page(chrome, server, b)
    run_compare(chrome, a, newer_current=True)
    chrome.js("registry.run('review.acceptAll'); 1")
    chrome.wait("!document.querySelector('#changes-list li.chg:not(.fmt)')")
    assert doc_texts(chrome) == model_texts(load(new).export())
    assert page.errors() == []


def test_the_compare_dialog_reports_problems_and_cancels(chrome, server, tmp_path):
    a, b, *_ = files(tmp_path, False)
    page = Page(chrome, server, a)
    chrome.js("registry.run('review.compare'); 1")
    assert dialog_open(chrome, "compare-dialog")
    press(chrome, "cmp-ok")
    assert "고르세요" in chrome.js("document.getElementById('cmp-error').textContent")
    fill(chrome, "cmp-path", str(tmp_path / "없음.hwpx"))
    press(chrome, "cmp-ok")
    chrome.wait("document.getElementById('cmp-error').textContent.length > 0 && !document.getElementById('cmp-ok').disabled")
    fill(chrome, "cmp-path", str(b))
    fill(chrome, "cmp-author", "  ")
    press(chrome, "cmp-ok")
    assert "작성자" in chrome.js("document.getElementById('cmp-error').textContent")
    docs = chrome.js("editor.docId")
    press(chrome, "cmp-cancel")
    closed(chrome, "compare-dialog")
    assert chrome.js("editor.docId") == docs
    assert page.errors() == []


def test_compare_is_in_the_review_menu_and_the_list_command_opens_the_pane(chrome, server, tmp_path):
    a, *_ = files(tmp_path, False)
    page = Page(chrome, server, a)
    labels = chrome.js("registry.get('review.compare').menuLabel + '|' + registry.get('review.changes').menuLabel")
    assert labels == "문서 비교…|변경 내용 목록"
    chrome.js("registry.run('review.changes'); 1")
    chrome.wait("!document.getElementById('changes-list').hidden")
    assert "변경 내용(변경 추적)이 없습니다" in chrome.js("document.getElementById('changes-list').textContent")
    assert page.errors() == []


@FORMATS
def test_tracked_objects_are_framed_and_hidden_by_the_view(chrome, server, tmp_path, hwp):
    a, b, *_ = files(tmp_path, hwp)
    page = Page(chrome, server, a)
    run_compare(chrome, b)
    frames = "document.querySelectorAll('.page svg.content rect.trk')"
    chrome.wait(f"{frames}.length >= 2")
    assert chrome.js(f"[...{frames}].filter(r => r.getAttribute('stroke-dasharray')).length") >= 1   # the deleted picture is dashed
    assert chrome.js(f"[...{frames}].filter(r => !r.getAttribute('stroke-dasharray')).length") >= 1   # the inserted one is solid

    def view(v):
        chrome.js(f"(() => {{ const el = document.querySelector('#tr-view'); el.value = {v!r}; el.dispatchEvent(new Event('change')); }})(); 1")

    view("final")       # only what the newer document has: no deleted picture, no frames left on it
    chrome.wait(f"{frames}.length === 0 || [...{frames}].every(r => !r.getAttribute('stroke-dasharray'))")
    view("original")
    chrome.wait(f"{frames}.length === 0 || [...{frames}].every(r => r.getAttribute('stroke-dasharray'))")
    assert page.errors() == []
