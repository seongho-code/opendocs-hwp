"""스타일 가져오기 / 내보내기 in the browser (headless Chrome): the buttons of the 스타일 dialog (F6) and the menu commands, the
list of the other file's styles to tick, replacing or skipping styles of the same name, the shapes and numbering that come
along, saving the result, and exporting into another file after a confirmation or into a new document. Skipped when
Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import closed, dialog_open, fill, press
from test_editor_styleio import by_name, source_doc, target_doc, valid

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def files(tmp_path, hwp: bool):
    ext = ".hwp" if hwp else ".hwpx"
    s, t = tmp_path / ("원본" + ext), tmp_path / ("대상" + ext)
    s.write_bytes(source_doc(hwp))
    t.write_bytes(target_doc(hwp))
    return s, t


def tick(chrome, names: list[str]) -> None:
    chrome.js(f"""(() => {{ for (const li of document.querySelectorAll('#style-import-dialog .sio-list li, #style-export-dialog .sio-list li')) {{
      const box = li.querySelector('input'); box.checked = {names!r}.includes(li.querySelector('.sn').textContent); }} }})(); 1""")


def load_list(chrome, path) -> None:
    fill(chrome, "sio-path", str(path))
    press(chrome, "style-import-dialog-load")
    chrome.wait("document.querySelectorAll('#style-import-dialog .sio-list li').length > 0")


@FORMATS
def test_import_from_the_style_dialog_replaces_and_adds(chrome, server, tmp_path, hwp):
    s, t = files(tmp_path, hwp)
    page = Page(chrome, server, t)
    chrome.js("registry.run('format.style'); 1")
    chrome.wait("!!document.getElementById('style-dialog')")
    press(chrome, "sd-import")
    chrome.wait("!!document.getElementById('style-import-dialog')")
    load_list(chrome, s)
    names = chrome.js("[...document.querySelectorAll('#style-import-dialog .sio-list .sn')].map(e => e.textContent)")
    assert {"번호 문단", "본문2", "빨간 글자"} <= set(names)
    flags = chrome.js("""[...document.querySelectorAll('#style-import-dialog .sio-list li')]
        .filter(li => li.querySelector('.sf')).map(li => li.querySelector('.sn').textContent)""")
    assert "본문2" in flags and "번호 문단" not in flags and "빨간 글자" not in flags
    # nothing ticked: a message, the dialog stays
    tick(chrome, [])
    press(chrome, "style-import-dialog-ok")
    chrome.wait("document.getElementById('style-import-dialog-error').textContent.length > 0")
    assert dialog_open(chrome, "style-import-dialog")
    tick(chrome, ["번호 문단", "본문2", "빨간 글자"])
    press(chrome, "style-import-dialog-ok")
    closed(chrome, "style-import-dialog")
    got = chrome.js("Object.fromEntries(editor.doc.styles.filter(s => !s.deleted).map(s => [s.name, s.type]))")
    assert got["번호 문단"] == "PARA" and got["빨간 글자"] == "CHAR" and got["본문2"] == "PARA"
    assert chrome.js("editor.dirty") is True
    # one undo step takes it all back
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.styles.filter(s => !s.deleted).some(s => s.name === '번호 문단')") is False
    chrome.js("editor.redo(); 1")
    assert chrome.js("editor.doc.styles.filter(s => !s.deleted).some(s => s.name === '번호 문단')") is True
    # the F6 dialog is still open behind: close it, then save in the format of the file and read it back
    chrome.js("document.getElementById('style-dialog')?.close(); 1")
    closed(chrome, "style-dialog")
    page.save()
    model = valid(t.read_bytes())
    styles = by_name(model)
    assert {"번호 문단", "본문2", "빨간 글자"} <= set(styles)
    ps = model["paraShapes"][styles["번호 문단"]["paraShape"]]
    assert ps["heading"]["type"] == "NUMBER" and ps["heading"]["id"] in model["numberings"]
    assert model["paraShapes"][styles["본문2"]["paraShape"]]["left"] == 1000
    assert page.errors() == []


def test_import_skip_keeps_the_existing_style(chrome, server, tmp_path):
    s, t = files(tmp_path, False)
    page = Page(chrome, server, t)
    before = chrome.js("editor.doc.styles.find(s => s.name === '본문2').paraShape")
    chrome.js("registry.run('format.style.import'); 1")
    chrome.wait("!!document.getElementById('style-import-dialog')")
    load_list(chrome, s)
    tick(chrome, ["본문2", "빨간 글자"])
    chrome.js("document.getElementById('sio-skip').click(); 1")
    press(chrome, "style-import-dialog-ok")
    closed(chrome, "style-import-dialog")
    assert chrome.js("editor.doc.styles.find(s => s.name === '본문2').paraShape") == before
    assert chrome.js("editor.doc.styles.some(s => s.name === '빨간 글자')") is True
    assert page.errors() == []


def test_import_dialog_reports_a_bad_file(chrome, server, tmp_path):
    s, t = files(tmp_path, False)
    junk = tmp_path / "junk.hwpx"
    junk.write_bytes(b"not a document")
    page = Page(chrome, server, t)
    chrome.js("registry.run('format.style.import'); 1")
    chrome.wait("!!document.getElementById('style-import-dialog')")
    press(chrome, "style-import-dialog-ok")
    assert "먼저" in chrome.js("document.getElementById('style-import-dialog-error').textContent") or \
        chrome.js("document.getElementById('style-import-dialog-error').textContent.length") > 0
    fill(chrome, "sio-path", str(junk))
    press(chrome, "style-import-dialog-load")
    chrome.wait("document.getElementById('style-import-dialog-error').textContent.length > 0")
    press(chrome, "style-import-dialog-cancel")
    closed(chrome, "style-import-dialog")
    assert chrome.js("editor.dirty") is False
    assert page.errors() == []


@FORMATS
def test_export_into_another_file_after_a_confirmation(chrome, server, tmp_path, hwp):
    s, t = files(tmp_path, hwp)
    page = Page(chrome, server, s)
    before = t.read_bytes()
    chrome.js("registry.run('format.style.export'); 1")
    chrome.wait("!!document.getElementById('style-export-dialog')")
    tick(chrome, ["번호 문단", "본문2", "빨간 글자"])
    fill(chrome, "sx-path", str(t))
    # the confirmation is declined: nothing is written
    chrome.js("window.confirm = () => false; 1")
    press(chrome, "style-export-dialog-ok")
    chrome.wait("document.getElementById('style-export-dialog-error').textContent.includes('취소')")
    assert t.read_bytes() == before and dialog_open(chrome, "style-export-dialog")
    chrome.js("window.confirm = () => true; 1")
    press(chrome, "style-export-dialog-ok")
    closed(chrome, "style-export-dialog")
    chrome.wait("!!document.querySelector('.toast') && document.querySelector('.toast').textContent.includes('스타일을 썼습니다')")
    assert t.read_bytes() != before
    got = by_name(valid(t.read_bytes()))
    assert {"번호 문단", "본문2", "빨간 글자"} <= set(got)
    assert chrome.js("editor.dirty") is False       # this document is untouched
    assert page.errors() == []


@FORMATS
def test_export_to_a_new_document(chrome, server, tmp_path, hwp):
    s, _ = files(tmp_path, hwp)
    page = Page(chrome, server, s)
    first = chrome.js("editor.docId")
    chrome.js("registry.run('format.style.export'); 1")
    chrome.wait("!!document.getElementById('style-export-dialog')")
    tick(chrome, ["번호 문단", "빨간 글자"])
    chrome.js("document.getElementById('sx-to-new').click(); 1")
    assert chrome.js("document.getElementById('sx-path').closest('label').hidden") is True
    press(chrome, "style-export-dialog-ok")
    chrome.wait(f"editor.docId !== {first!r} && !!editor.layout")
    assert chrome.js("document.getElementById('doc-name').textContent").startswith("스타일 (")
    names = chrome.js("editor.doc.styles.filter(s => !s.deleted).map(s => s.name)")
    assert "번호 문단" in names and "빨간 글자" in names and "본문2" not in names
    assert page.errors() == []


def test_style_commands_are_in_the_menu(chrome, server, tmp_path):
    s, t = files(tmp_path, False)
    page = Page(chrome, server, t)
    assert chrome.js("registry.get('format.style.import').menuLabel + '|' + registry.get('format.style.export').menuLabel") == "가져오기…|내보내기…"
    assert page.errors() == []
