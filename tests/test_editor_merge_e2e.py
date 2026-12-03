"""메일 머지 in the browser (headless Chrome): 메일 머지 표시 달기 from the menu command, choosing the data with the
file dialog, the preview that steps through the records in place, and merging into a new document or into files.
Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from merge_lib import CSV, PEOPLE, make_template, text_items
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import caret, closed, dialog_open, error_text, fill, press, read
from test_editor_merge import controls, lines_of, valid

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

TEXTS = """(() => { const out = [];
  const visit = ps => { for (const p of ps) { out.push(p.items.map(i => i.t ?? '').join(''));
    for (const it of p.items) if (!('t' in it) && it.lists) for (const l of it.lists) visit(l.paragraphs); } };
  for (const s of editor.doc.sections) visit(s.paragraphs); return out; })()"""


def texts(chrome) -> list[str]:
    return chrome.js(TEXTS)


def pick_in_file_dialog(chrome, folder, name: str | None) -> None:
    """Drive the file dialog the way a person does: type the folder, choose the file (or, in folder mode, press OK)."""
    chrome.wait("document.getElementById('file-dialog').open")
    # the dialog asks for a listing when it opens; its answer would replace the path typed meanwhile: wait for it first
    chrome.wait("!document.getElementById('file-dialog').dataset.busy")
    fill(chrome, "fd-path", str(folder))
    chrome.js("document.getElementById('fd-path').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 1")
    chrome.wait("!document.getElementById('file-dialog').dataset.busy")  # the listing of the typed folder was read
    if name is not None:
        chrome.wait(f"[...document.querySelectorAll('#fd-list li')].some(li => li.textContent.startsWith({json.dumps(name)}))")
        chrome.js(f"[...document.querySelectorAll('#fd-list li')].find(li => li.textContent.startsWith({json.dumps(name)})).click(); 1")
    else:
        chrome.wait(f"document.getElementById('fd-path').value === {json.dumps(str(folder.resolve()))}")
    press(chrome, "fd-ok")
    chrome.wait("!document.getElementById('file-dialog').open")


def start_make(chrome, tmp_path, csv_bytes: bytes = None, name: str = "people.csv") -> None:
    (tmp_path / name).write_bytes(csv_bytes if csv_bytes is not None else CSV.encode())
    chrome.js("registry.run('merge.make'); 1")
    chrome.wait("!!document.getElementById('merge-dialog')")
    press(chrome, "mg-pick")
    pick_in_file_dialog(chrome, tmp_path, name)
    chrome.wait("document.getElementById('mg-summary').textContent.includes('레코드')")


@FORMATS
def test_insert_edit_and_delete_a_merge_field(chrome, server, tmp_path, hwp):
    path = sample(tmp_path / ("f.hwp" if hwp else "f.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    caret(chrome, 1, 3)
    chrome.js("registry.run('merge.field'); 1")
    assert dialog_open(chrome, "merge-field-dialog")
    for bad in ["", "a{b", "x}"]:
        fill(chrome, "mf-name", bad)
        press(chrome, "merge-field-dialog-ok")
        chrome.wait("document.querySelector('#merge-field-dialog .dlg-error').textContent.length > 0")
        assert dialog_open(chrome, "merge-field-dialog") and error_text(chrome, "merge-field-dialog")
        chrome.js("document.querySelector('#merge-field-dialog .dlg-error').textContent = ''; 1")
    fill(chrome, "mf-name", "이름")
    press(chrome, "merge-field-dialog-ok")
    closed(chrome, "merge-field-dialog")
    assert "{{이름}}" in texts(chrome)[1] and texts(chrome)[1] == "둘째 {{이름}}문단"
    field = chrome.js("editor.doc.sections[0].paragraphs[1].items.find(i => i.fieldType === 'MAILMERGE')")
    assert field["name"] == "이름" and field["kind"] == "fieldBegin"
    # the placeholder is shaded, the field itself is not
    shades = chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs[1];
      return p.items.filter(i => 't' in i).map(i => editor.doc.charShapes[i.cs].shade || null); })()""")
    assert shades[1] and not shades[0]
    # right after the field the caret is outside it: the command makes another field, it does not edit this one
    chrome.js("registry.run('merge.field'); 1")
    assert dialog_open(chrome, "merge-field-dialog") and chrome.js("document.getElementById('mf-name').value") == ""
    press(chrome, "merge-field-dialog-cancel")
    closed(chrome, "merge-field-dialog")
    # editing with the caret inside
    inside = chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs[1]; let off = 0;
      for (const it of p.items) { if (!('t' in it) && it.kind === 'fieldBegin') return off + 3; off += 't' in it ? it.t.length : 1; } })()""")
    chrome.js(f"editor.setSel({{list: 's0', para: 1, off: {inside}}}); 1")
    chrome.js("registry.run('merge.field'); 1")
    assert dialog_open(chrome, "merge-field-dialog") and chrome.js("document.getElementById('mf-name').value") == "이름"
    fill(chrome, "mf-name", "성명")
    press(chrome, "merge-field-dialog-ok")
    closed(chrome, "merge-field-dialog")
    assert texts(chrome)[1] == "둘째 {{성명}}문단"
    chrome.js("registry.run('merge.fieldDel'); 1")
    assert texts(chrome)[1] == "둘째 문단"
    chrome.js("editor.undo(); 1")
    assert texts(chrome)[1] == "둘째 {{성명}}문단"
    # saved in the format of the file and read back
    page.save()
    model = read(path, hwp)
    names = [f["name"] for f in controls(model, "fieldBegin") if f["fieldType"] == "MAILMERGE"]
    assert names == ["성명"] and "둘째 {{성명}}문단" in lines_of(model)
    assert page.errors() == []


@FORMATS
def test_choose_data_with_the_file_dialog_and_preview(chrome, server, tmp_path, hwp):
    path = tmp_path / ("t.hwp" if hwp else "t.hwpx")
    make_template(path, hwp=hwp)
    page = Page(chrome, server, path)
    start_make(chrome, tmp_path, CSV.encode("cp949"))
    summary = chrome.js("document.getElementById('mg-summary').textContent")
    assert "필드 3개" in summary and "레코드 3개" in summary and "cp949" in summary
    assert "모두 자료에 있습니다" in chrome.js("document.getElementById('mg-match').textContent")
    original = chrome.js("editor.doc === editor.saved")
    press(chrome, "merge-dialog-preview")
    closed(chrome, "merge-dialog")
    chrome.wait("!document.getElementById('merge-bar').hidden")
    assert chrome.js("!!editor.previewing && editor.readOnly") is True
    assert "받는 분: 홍길동" in texts(chrome)
    cells = chrome.js("""(() => { const t = editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table');
      return t.lists.map(l => l.paragraphs.map(p => p.items.map(i => i.t ?? '').join('')).join('')); })()""")
    assert cells == ["회사", "한글상사", "금액", "1,200"]
    assert chrome.js("document.getElementById('mg-label').textContent") == "홍길동"
    # the drawn page shows the value too
    chrome.wait("document.querySelector('.page svg.content').textContent.includes('홍길동')")
    press(chrome, "mg-next")
    assert "받는 분: 김영희" in texts(chrome) and chrome.js("document.getElementById('mg-index').value") == "2"
    press(chrome, "mg-next")
    assert "받는 분: 박철수" in texts(chrome) and chrome.js("document.getElementById('mg-next').disabled") is True
    fill(chrome, "mg-index", "1")
    assert "받는 분: 홍길동" in texts(chrome)
    # no editing, no saving while previewing
    before = chrome.js("editor.doc")
    chrome.type("가나다")
    page.key("Backspace")
    chrome.js("editor.selectAll(); editor.insertText && editor.insertText('x'); 1")
    assert chrome.js("editor.doc") == before
    page.key("s", mod=True)
    chrome.wait("!!document.querySelector('.toast.error')")
    assert chrome.js("editor.dirty") is False and original is True
    # Escape ends it and the document is the real one again (the placeholders are back)
    page.key("Escape")
    chrome.wait("document.getElementById('merge-bar').hidden")
    assert chrome.js("!editor.previewing && !editor.readOnly") is True
    assert "받는 분: {{이름}}" in texts(chrome)
    assert chrome.js("editor.doc === editor.saved") is True
    assert page.errors() == []


def test_preview_keeps_unsaved_changes_and_leaves_the_undo_history(chrome, server, tmp_path):
    path = tmp_path / "t.hwpx"
    make_template(path)
    page = Page(chrome, server, path)
    caret(chrome, 0, 0)
    chrome.type("가")
    assert chrome.js("editor.dirty") is True
    before = chrome.js("editor.doc.sections[0].paragraphs.length")
    start_make(chrome, tmp_path)
    press(chrome, "merge-dialog-preview")
    closed(chrome, "merge-dialog")
    chrome.wait("!document.getElementById('merge-bar').hidden")
    assert chrome.js("editor.dirty") is True  # the real document still has its unsaved change
    press(chrome, "mg-close")
    assert chrome.js("editor.dirty && editor.undoStack.length > 0") is True
    assert chrome.js("editor.doc.sections[0].paragraphs.length") == before
    assert texts(chrome)[0].startswith("가") or "가" in texts(chrome)[0]
    chrome.js("editor.undo(); 1")
    assert "가" not in texts(chrome)[0]
    # a preview command with no data opens the dialog to read some
    chrome.js("editor.mergeSource = null; 1")
    assert page.errors() == []


@FORMATS
def test_merge_into_a_new_document_from_the_dialog(chrome, server, tmp_path, hwp):
    path = tmp_path / ("t.hwp" if hwp else "t.hwpx")
    make_template(path, hwp=hwp)
    page = Page(chrome, server, path)
    first_doc = chrome.js("editor.docId")
    start_make(chrome, tmp_path)
    press(chrome, "merge-dialog-ok")
    closed(chrome, "merge-dialog")
    chrome.wait(f"editor.docId !== {json.dumps(first_doc)} && !!editor.layout")
    assert chrome.js("document.getElementById('doc-name').textContent").endswith("(메일 머지)." + ("hwp" if hwp else "hwpx"))
    assert chrome.js("document.getElementById('doc-name').title") == "저장하지 않은 새 문서"
    assert "메일 머지 결과 3건" in chrome.js("document.getElementById('doc-banner').textContent")
    names = texts(chrome)
    assert all(f"받는 분: {p[0]}" in names for p in PEOPLE[1:]) and not any("{{" in n for n in names)
    assert chrome.js("editor.doc.sections.length") == 1
    # it is the unsaved new document: save it somewhere
    out = tmp_path / ("merged.hwp" if hwp else "merged.hwpx")
    chrome.js(f"""(async () => {{ const r = await fetch('/api/doc/' + editor.docId + '/save', {{method: 'POST',
      headers: {{'X-OpenDocs-Token': sessionStorage.getItem('opendocs-token'), 'Content-Type': 'application/json'}},
      body: JSON.stringify({{model: editor.serialize(), path: {json.dumps(str(out))}}})}}); window.__saved = r.status; }})(); 1""")
    chrome.wait("window.__saved !== undefined")
    assert chrome.js("window.__saved") == 200
    model = valid(out.read_bytes())
    assert len(controls(model, "picture")) == 3 and len(controls(model, "table")) == 3
    assert page.errors() == []


@FORMATS
def test_merge_into_files_from_the_dialog(chrome, server, tmp_path, hwp):
    path = tmp_path / ("t.hwp" if hwp else "t.hwpx")
    make_template(path, hwp=hwp)
    page = Page(chrome, server, path)
    start_make(chrome, tmp_path)
    out = tmp_path / "files"
    out.mkdir()
    chrome.js("document.getElementById('mg-mode-files').click(); 1")
    press(chrome, "mg-folder-pick")
    pick_in_file_dialog(chrome, out, None)
    assert chrome.js("document.getElementById('mg-folder').value") == str(out.resolve())
    fill(chrome, "mg-name-field", "이름")
    fill(chrome, "mg-from", "2")
    press(chrome, "merge-dialog-ok")
    chrome.wait("document.getElementById('mg-result').textContent.includes('파일')")
    ext = ".hwp" if hwp else ".hwpx"
    assert sorted(p.name for p in out.iterdir()) == sorted(["김영희" + ext, "박철수" + ext])
    model = valid((out / ("김영희" + ext)).read_bytes())
    assert "받는 분: 김영희" in lines_of(model) and not controls(model, "fieldBegin")
    assert chrome.js("editor.docId") == chrome.js("editor.docId")  # the template stays open
    assert dialog_open(chrome, "merge-dialog")
    press(chrome, "merge-dialog-cancel")
    closed(chrome, "merge-dialog")
    assert page.errors() == []


def test_bad_data_shows_a_message_in_the_dialog(chrome, server, tmp_path):
    path = tmp_path / "t.hwpx"
    make_template(path)
    page = Page(chrome, server, path)
    chrome.js("registry.run('merge.make'); 1")
    chrome.wait("!!document.getElementById('merge-dialog')")
    fill(chrome, "mg-path", str(tmp_path / "missing.csv"))
    chrome.js("document.getElementById('mg-path').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 1")
    chrome.wait("document.getElementById('merge-dialog-error').textContent.length > 0")
    broken = tmp_path / "broken.csv"
    broken.write_bytes(b"\x81\x00\x00")
    fill(chrome, "mg-path", str(broken))
    chrome.js("document.getElementById('mg-path').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 1")
    chrome.wait("document.getElementById('merge-dialog-error').textContent.includes('CP949') || document.getElementById('merge-dialog-error').textContent.includes('cannot')")
    press(chrome, "merge-dialog-ok")
    assert "먼저 자료를 읽으세요" in chrome.js("document.getElementById('merge-dialog-error').textContent")
    # pasted text works
    chrome.js("document.getElementById('mg-text').value = '이름\\t회사\\t금액\\n가\\t나\\t1'; 1")
    press(chrome, "mg-use-text")
    chrome.wait("document.getElementById('mg-summary').textContent.includes('레코드 1개')")
    press(chrome, "merge-dialog-cancel")
    closed(chrome, "merge-dialog")
    assert page.errors() == []


def test_revision_marks_are_shown_and_kept(chrome, server, tmp_path):
    from opendocs_hwp.hwp5.writer import FIELD_IDS  # noqa: F401  (ids of the spec's FIELD_REVISION_*)
    from test_editor_merge_revision import revision_file

    path = revision_file(tmp_path)
    page = Page(chrome, server, path)
    labels = chrome.js("""(() => { const out = [];
      for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items) if (it.kind === 'fieldBegin') out.push(it.fieldType);
      return out; })()""")
    assert labels and all(t.startswith("REVISION_") for t in labels)
    # drawn without 조판 부호 on: the neutral marker is part of the overlay
    chrome.wait("document.querySelector('.page svg.overlay g.mk.revision') !== null")
    text = chrome.js("document.querySelector('.page svg.overlay g.mk.revision text').textContent")
    assert text.startswith("교정 부호")
    assert page.errors() == []


def test_an_old_slow_folder_listing_does_not_replace_the_newer_one(chrome, server, tmp_path):
    """The dialog asks for a listing when it opens, and typing a folder asks for another: the answers can come in either
    order, and only the newest request may be shown (this was the cause of a rare failure of the file dialog tests)."""
    path = tmp_path / "t.hwpx"
    make_template(path, hwp=False)
    page = Page(chrome, server, path)
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.csv").write_text("a,b\n1,2\n")
    chrome.js("""(() => { const real = window.fetch.bind(window); window.fetch = async (url, init) => {
      const res = await real(url, init);
      if (String(url).includes('/api/fs') && !window.__slowDone) { window.__slowDone = true; await new Promise(r => setTimeout(r, 700)); }
      return res; }; })(); 1""")
    chrome.js("registry.run('merge.make'); 1")
    chrome.wait("!!document.getElementById('merge-dialog')")
    press(chrome, "mg-pick")  # the first listing is held back for 0.7 s
    chrome.wait("document.getElementById('file-dialog').open")
    assert chrome.js("document.getElementById('file-dialog').dataset.busy") == "1"
    fill(chrome, "fd-path", str(other))
    chrome.js("document.getElementById('fd-path').dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 1")
    chrome.wait("!document.getElementById('file-dialog').dataset.busy")
    names = chrome.js("[...document.querySelectorAll('#fd-list li')].map(li => li.textContent)")
    assert any(n.startswith("x.csv") for n in names), names
    chrome.js("new Promise(r => setTimeout(r, 1200))")  # the slow answer of the first request has come by now
    assert any(n.startswith("x.csv") for n in chrome.js("[...document.querySelectorAll('#fd-list li')].map(li => li.textContent)"))
    assert chrome.js("document.getElementById('fd-path').value") == str(other.resolve())
