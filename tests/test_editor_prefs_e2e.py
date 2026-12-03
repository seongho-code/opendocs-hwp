"""환경 설정, 단축키 사용자 설정 and 보기 options (문단 부호, 투명 선, 격자) in the browser (headless Chrome).
Nothing here changes a document file; the settings live in localStorage and the one server setting
(backup copy) is checked through /api/prefs. Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import time

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def make(path, *, border=True):
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단 입니다")
    doc.add_paragraph("둘째 문단 입니다")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]], border=border)
    doc.add_paragraph("끝")
    doc.save(path)
    return path


def fresh(chrome, server, path) -> Page:
    """The page for `path` with no settings stored, loaded for real (not only a changed hash)."""
    page = Page(chrome, server, path)
    chrome.js("localStorage.clear(); 1")
    reload(chrome)
    return page


def reload(chrome) -> None:
    chrome.js("window.editor && editor.markSaved(editor.doc, {}); 1")
    chrome.js("location.reload(); 1", wait=False)
    time.sleep(0.3)
    chrome.wait("window.editor && editor.layout && document.body.classList.contains('ready')")


def prefs(chrome) -> dict:
    return json.loads(chrome.js("localStorage.getItem('opendocs-hwp.prefs')") or "null")


def server_prefs(chrome) -> dict:
    return chrome.js("""fetch('/api/prefs', {headers: {'X-OpenDocs-Token': sessionStorage.getItem('opendocs-token')}}).then(r => r.json())""")


def open_prefs(chrome):
    chrome.js("registry.run('tools.prefs'); 1")
    chrome.wait("!!document.querySelector('#prefs-dialog')")


def field(chrome, id_: str, value) -> None:
    chrome.js(f"""(() => {{ const el = document.querySelector('#{id_}');
      if (el.type === 'checkbox') el.checked = {json.dumps(bool(value))}; else el.value = {json.dumps(str(value))};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def apply_prefs(chrome) -> str:
    chrome.js("document.querySelector('#prefs-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#prefs-dialog') || !!document.querySelector('#prefs-dialog-error').textContent")
    return chrome.js("document.querySelector('#prefs-dialog-error')?.textContent || ''")


def set_prefs(chrome, **fields) -> str:
    open_prefs(chrome)
    for k, v in fields.items():
        field(chrome, f"pf-{k}", v)
    return apply_prefs(chrome)


def texts(chrome) -> list[str]:
    return chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join(''))")


# -- 환경 설정 -----------------------------------------------------------------------------------------------------------


def test_settings_persist_across_reload_and_apply(server, chrome, tmp_path):
    page = fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert prefs(chrome) is None  # nothing is stored until something changes
    err = set_prefs(chrome, face="맑은 고딕", size="12", unit="cm", zoom="150", sel="#cc3300", undo="7", interval="30",
                    backup=True, recent="4", format="hwp", move="line", ruler=True)
    assert err == ""
    stored = prefs(chrome)
    assert stored["version"] == 1
    assert stored["edit"]["face"] == "맑은 고딕" and stored["edit"]["size"] == 12 and stored["edit"]["undoSteps"] == 7
    assert stored["file"] == {"autosave": True, "interval": 30, "backup": True, "recent": 4, "format": "hwp", "newTab": True}
    assert stored["view"]["unit"] == "cm" and stored["view"]["zoom"] == "150" and stored["view"]["selColor"] == "#cc3300"
    # applied at once
    assert chrome.js("editor.zoom") == 1.5
    assert chrome.js("editor.undoLimit") == 7 and chrome.js("editor.moveUnit") == "line"
    assert chrome.js("getComputedStyle(document.documentElement).getPropertyValue('--sel-color').trim()") == "#cc3300"
    assert chrome.js("!!registry.app.rulerOn")
    assert chrome.js("window.autosaveUi.interval") == 30000
    # the server learned the two settings it needs
    assert server_prefs(chrome) == {"backup": True, "recent": 4}
    # and a reload brings everything back
    reload(chrome)
    assert prefs(chrome) == stored
    assert chrome.js("editor.zoom") == 1.5 and chrome.js("editor.undoLimit") == 7 and chrome.js("window.autosaveUi.interval") == 30000
    assert chrome.js("!!registry.app.rulerOn")
    open_prefs(chrome)
    assert chrome.js("document.querySelector('#pf-face').value") == "맑은 고딕" and chrome.js("document.querySelector('#pf-unit').value") == "cm"
    chrome.js("document.querySelector('#prefs-dialog-cancel').click(); 1")
    # reset to defaults
    open_prefs(chrome)
    chrome.js("document.querySelector('#pf-reset').click(); 1")
    chrome.wait("!document.querySelector('#prefs-dialog')")
    assert prefs(chrome)["edit"]["face"] == "" and prefs(chrome)["view"]["unit"] == "mm" and prefs(chrome)["file"]["recent"] == 8
    assert chrome.js("editor.undoLimit") == 500
    assert server_prefs(chrome) == {"backup": False, "recent": 8}
    # the server's setting is a convenience: put it back for the other tests
    del page


def test_bad_values_are_refused_in_the_dialog(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    # the number fields carry min/max/step, so the browser itself refuses most of these; the dialog's own check is the second net
    for field_id, value in [("size", "0"), ("size", "500"), ("undo", "0"), ("undo", "2.5"), ("interval", "1"), ("recent", "99")]:
        open_prefs(chrome)
        field(chrome, f"pf-{field_id}", value)
        chrome.js("document.querySelector('#prefs-dialog-ok').click(); 1")
        time.sleep(0.15)
        assert chrome.js("!!document.querySelector('#prefs-dialog')"), (field_id, value)
        assert prefs(chrome) is None
        chrome.js("document.querySelector('#prefs-dialog-cancel').click(); 1")
        chrome.wait("!document.querySelector('#prefs-dialog')")
    # without the browser's check (a form that skips validation) the dialog's own message shows
    open_prefs(chrome)
    field(chrome, "pf-undo", "0")
    chrome.js("document.querySelector('#prefs-dialog form').noValidate = true; document.querySelector('#prefs-dialog-ok').click(); 1")
    chrome.wait("!!document.querySelector('#prefs-dialog-error').textContent")
    assert prefs(chrome) is None
    chrome.js("document.querySelector('#prefs-dialog-cancel').click(); 1")


def test_corrupt_stored_settings_fall_back_to_defaults(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    for raw in ['{"version": 99, "edit": {"undoSteps": 3}}', "not json", '{"version": 1, "edit": {"undoSteps": -4, "face": "<b>"}, "view": {"unit": "furlong", "selColor": "red"}}']:
        chrome.js(f"localStorage.setItem('opendocs-hwp.prefs', {json.dumps(raw)}); 1")
        reload(chrome)
        assert chrome.js("editor.undoLimit") == 500 and chrome.js("document.title").endswith("opendocs-hwp")
        assert chrome.js("import('/js/units.js').then(u => u.unitName())") == "mm"
        assert chrome.js("getComputedStyle(document.documentElement).getPropertyValue('--sel-color').trim()") == "#2463eb"


def test_default_font_is_used_for_a_new_document(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert set_prefs(chrome, face="나눔고딕", size="11") == ""
    chrome.js("registry.app.newDoc(); 1")
    chrome.wait("editor.fileName === '새 문서' && editor.doc.charShapes[0].faces[0] === '나눔고딕'")
    assert chrome.js("editor.doc.charShapes[0].size") == 1100
    assert chrome.js("editor.doc.charShapes[0].faces.every(f => f === '나눔고딕')")
    # typing in it uses that font
    chrome.js("editor.focus(); 1")
    chrome.type("가나")
    assert chrome.js("editor.status().face") == "나눔고딕" and chrome.js("editor.status().size") == 11
    # without the setting the template is used
    chrome.js("document.querySelector('#undo-noop'); 1")
    chrome.js("editor.markSaved(editor.doc, {}); 1")
    assert set_prefs(chrome, face="", size="10") == ""
    chrome.js("registry.app.newDoc(); 1")
    chrome.wait("editor.doc.charShapes[0].faces[0] === '함초롬바탕'")


def test_units_in_dialogs_follow_the_setting(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))

    def width_field() -> str:
        chrome.js("registry.run('page.setup'); 1")
        chrome.wait("!!document.querySelector('#page-dialog')")
        value = chrome.js("document.querySelector('#ps-width').value")
        label = chrome.js("document.querySelector('#ps-width').closest('label').textContent")
        chrome.js("document.querySelector('#page-dialog-cancel').click(); 1")
        chrome.wait("!document.querySelector('#page-dialog')")
        return value, label

    assert width_field() == ("210", "너비 (mm)")
    for unit, expected in [("cm", ("21", "너비 (cm)")), ("inch", ("8.268", "너비 (inch)")), ("pt", ("595.3", "너비 (pt)")),
                           ("hwpunit", ("59528", "너비 (HWPUNIT)"))]:
        assert set_prefs(chrome, unit=unit) == ""
        assert width_field() == expected
    # a value typed in the chosen unit is stored in HWPUNIT: A4 landscape width in inch
    assert set_prefs(chrome, unit="inch") == ""
    chrome.js("registry.run('page.setup'); 1")
    chrome.wait("!!document.querySelector('#page-dialog')")
    field(chrome, "ps-width", "8.5")
    field(chrome, "ps-height", "11")
    chrome.js("document.querySelector('#page-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#page-dialog')")
    page = chrome.js("editor.doc.sections[0].page")
    assert abs(page["width"] - 61200) <= 3 and abs(page["height"] - 79200) <= 3
    assert chrome.js("editor.status().pages") >= 1


def test_default_save_format_and_recent_count(server, chrome, tmp_path, monkeypatch):
    monkeypatch.setattr(server.session.store, "root", tmp_path / "cache")  # not the real recent list
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert set_prefs(chrome, format="hwp", recent="2") == ""
    chrome.js("registry.app.newDoc(); 1")
    chrome.wait("editor.fileName === '새 문서'")
    chrome.js("registry.run('file.saveas'); 1")
    chrome.wait("document.querySelector('#fd-format') && document.querySelector('#file-dialog')?.open || document.querySelector('dialog[open]')")
    assert chrome.js("document.querySelector('#fd-format').value") == "hwp"
    chrome.js("document.querySelector('#fd-cancel').click(); 1")
    # a document that has a file keeps the format it has
    page = Page(chrome, server, make(tmp_path / "b.hwpx"))
    chrome.js("registry.run('file.saveas'); 1")
    chrome.wait("!!document.querySelector('dialog[open]')")
    assert chrome.js("document.querySelector('#fd-format').value") == "hwpx"
    chrome.js("document.querySelector('#fd-cancel').click(); 1")
    del page
    # the open dialog lists at most the recent count the server was told
    names = []
    for k in range(4):
        p = make(tmp_path / f"r{k}.hwpx")
        server.session.store.remember(p)
        names.append(p.name)
    chrome.js("registry.run('file.open'); 1")
    chrome.wait("document.querySelectorAll('#fd-recent li.recent').length > 0")
    assert chrome.js("document.querySelectorAll('#fd-recent li.recent').length") == 2
    chrome.js("document.querySelector('#fd-cancel').click(); 1")


def test_autosave_follows_the_interval_and_the_switch(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert set_prefs(chrome, interval="5") == ""
    assert chrome.js("autosaveUi.interval") == 5000 and chrome.js("autosaveUi.enabled")
    chrome.js("editor.focus(); 1")
    chrome.type("고침")
    chrome.wait("document.querySelector('#st-autosave').textContent.startsWith('자동 저장')", timeout=12)
    # off: nothing is kept any more
    chrome.js("document.querySelector('#st-autosave').textContent = ''; autosaveUi.reset(); 1")
    assert set_prefs(chrome, autosave=False) == ""
    assert chrome.js("autosaveUi.enabled") is False
    chrome.type("더")
    time.sleep(6.5)
    assert chrome.js("document.querySelector('#st-autosave').textContent") == ""
    assert chrome.js("autosaveUi.flush()") is False
    chrome.js("editor.markSaved(editor.doc, {}); 1")


def test_edit_options(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    chrome.js("editor.focus(); 1")
    # 수정 (overwrite) mode with the Insert key
    chrome.js("editor.setSel(editor.firstPos('s0')); 1")
    chrome.key("Insert")
    assert chrome.js("editor.overwrite") is True and chrome.js("document.querySelector('#st-ins').textContent") == "수정"
    chrome.type("XY")
    assert texts(chrome)[0] == "XY문단 입니다"
    chrome.key("z", ctrl=not _mac(chrome), meta=_mac(chrome))
    assert texts(chrome)[0] != "XY문단 입니다"
    chrome.key("Insert")
    assert chrome.js("editor.overwrite") is False
    # the default mode is a setting
    assert set_prefs(chrome, overwrite="true") == ""
    assert chrome.js("editor.overwrite") is True
    assert set_prefs(chrome, overwrite="false") == ""
    # 줄 단위: the arrow keys go to the edge of the line
    chrome.js("editor.markSaved(editor.doc, {}); editor.setSel({list: 's0', para: 1, off: 3}); 1")
    assert set_prefs(chrome, move="line") == ""
    chrome.js("editor.focus(); 1")
    chrome.key("ArrowRight")
    n = len(texts(chrome)[1])
    assert chrome.js("editor.sel.focus.off") == n
    chrome.key("ArrowLeft")
    assert chrome.js("editor.sel.focus.off") == 0
    assert set_prefs(chrome, move="char") == ""
    chrome.js("editor.focus(); 1")
    chrome.key("ArrowRight")
    assert chrome.js("editor.sel.focus.off") == 1


def _mac(chrome) -> bool:
    return chrome.js("/Mac/.test(navigator.platform)")


def test_enter_on_an_empty_bullet_ends_the_list(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    chrome.js("editor.focus(); editor.setSel({list: 's0', para: 3, off: 1}); registry.run('format.bullet'); 1")
    assert chrome.js("editor.status().paraShape.heading.type") == "BULLET"
    chrome.key("Enter")
    assert chrome.js("editor.status().paraShape.heading.type") == "BULLET" and len(texts(chrome)) == 5  # a new bullet
    chrome.key("Enter")  # the empty one: the list ends, no paragraph is added
    assert chrome.js("editor.status().paraShape.heading.type") == "NONE" and len(texts(chrome)) == 5
    # off: Enter on an empty bullet adds another one
    assert set_prefs(chrome, endlist=False) == ""
    chrome.js("editor.focus(); registry.run('format.bullet'); 1")
    chrome.key("Enter")
    assert len(texts(chrome)) == 6 and chrome.js("editor.status().paraShape.heading.type") == "BULLET"


def test_undo_steps_are_limited(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert set_prefs(chrome, undo="3") == ""
    chrome.js("editor.focus(); 1")
    for _ in range(6):
        chrome.key("Enter")
    assert chrome.js("editor.undoStack.length") == 3
    assert set_prefs(chrome, undo="2") == ""
    assert chrome.js("editor.undoStack.length") == 2  # a smaller limit trims at once


def test_autocorrect_switch_is_linked(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    open_prefs(chrome)
    assert chrome.js("document.querySelector('#pf-autocorrect').checked") is True
    chrome.js("document.querySelector('#prefs-dialog-cancel').click(); 1")
    chrome.js("registry.run('tools.autocorrect.toggle'); 1")
    open_prefs(chrome)
    assert chrome.js("document.querySelector('#pf-autocorrect').checked") is False
    field(chrome, "pf-autocorrect", True)
    assert apply_prefs(chrome) == ""
    assert chrome.js("registry.isChecked('tools.autocorrect.toggle')") is True


def test_font_substitution_and_the_faces_listed_first(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    inst = chrome.js("""import('/js/fonts.js').then(f => ['Helvetica', 'Arial', 'Apple SD Gothic Neo', 'DejaVu Sans', 'Times New Roman', 'Liberation Sans']
        .filter(n => f.isInstalled(n)))""")
    if not inst:
        pytest.skip("no known font is installed here")
    use = inst[0]
    before = chrome.js("import('/js/fonts.js').then(f => f.fontStack('없는글꼴체'))")
    assert use not in before.split(", ")[:1]
    open_prefs(chrome)
    chrome.js("document.querySelector('#prefs-dialog-panel3'); 1")
    field(chrome, "pf-sub-from", "없는글꼴체")
    field(chrome, "pf-sub-to", use)
    chrome.js("document.querySelector('#pf-sub-add').click(); 1")
    assert "없는글꼴체" in chrome.js("document.querySelector('#pf-subst').textContent")
    field(chrome, "pf-first", "첫째글꼴\n둘째글꼴")
    assert apply_prefs(chrome) == ""
    stack = chrome.js("import('/js/fonts.js').then(f => f.fontStack('없는글꼴체'))")
    assert stack.split(", ")[1] == f'"{use}"' or f'"{use}"' in stack.split(", ")[:3]
    assert prefs(chrome)["fonts"]["subst"] == {"없는글꼴체": use}
    options = chrome.js("[...document.querySelectorAll('#fmt-faces option')].map(o => o.value).slice(0, 3)")
    assert options[:2] == ["첫째글꼴", "둘째글꼴"]
    # a substitute that is not installed is refused in the dialog
    open_prefs(chrome)
    field(chrome, "pf-sub-from", "또없는글꼴")
    field(chrome, "pf-sub-to", "그것도없는글꼴")
    chrome.js("document.querySelector('#pf-sub-add').click(); 1")
    assert "또없는글꼴" not in chrome.js("document.querySelector('#pf-subst').textContent")
    chrome.js("document.querySelector('#prefs-dialog-cancel').click(); 1")
    # the text is drawn again with the new stack and the document still names the old face
    reload(chrome)
    assert chrome.js("import('/js/fonts.js').then(f => f.fontStack('없는글꼴체'))") == stack


# -- 단축키 --------------------------------------------------------------------------------------------------------------


def open_keys(chrome):
    chrome.js("registry.run('tools.shortcuts'); 1")
    chrome.wait("!!document.querySelector('#shortcuts-dialog')")


def rebind(chrome, cmd: str, key: str, **mods) -> None:
    """Choose 변경 for `cmd` in the open list and press a key."""
    chrome.js(f"document.getElementById('sc-set-{cmd}').click(); 1")
    assert chrome.js(f"document.querySelector('.sc-row[data-cmd=\"{cmd}\"] kbd').classList.contains('waiting')")
    chrome.key(key, **mods)


def close_keys(chrome):
    chrome.js("document.querySelector('#sc-close').click(); 1")
    chrome.wait("!document.querySelector('#shortcuts-dialog')")


def bold(chrome) -> bool:
    return chrome.js("!!editor.status().charShape.bold")


def test_rebind_a_key_it_works_and_survives_a_reload(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    mac = _mac(chrome)
    mod = {"meta": mac, "ctrl": not mac}
    chrome.js("editor.focus(); (p => editor.setSel(p, {...p, off: p.off + 2}))(editor.firstPos('s0')); 1")
    open_keys(chrome)
    assert chrome.js("document.querySelector('.sc-row[data-cmd=\"format.bold\"] kbd').textContent") in ("Ctrl+B", "⌘B")
    rebind(chrome, "format.bold", "j", alt=True)
    assert chrome.js("document.querySelector('.sc-row[data-cmd=\"format.bold\"] kbd').textContent") in ("Alt+J", "⌥J")
    assert chrome.js("!document.querySelector('.sc-row[data-cmd=\"format.bold\"] .sc-reset').hidden")
    close_keys(chrome)
    assert json.loads(chrome.js("localStorage.getItem('opendocs-hwp.keys')")) == {"version": 1, "bindings": {"format.bold": "Alt+J"}}
    # menus, tooltips and the command show the new key
    assert chrome.js("registry.get('format.bold').shortcut") == "Alt+J"
    assert "Alt+J" in chrome.js("document.querySelector('#fmt-bold').title") or "⌥J" in chrome.js("document.querySelector('#fmt-bold').title")
    chrome.js("menubarUi.open(4); 1")
    chrome.wait("!!document.querySelector('.mb-item[data-cmd=\"format.bold\"]')")
    assert chrome.js("document.querySelector('.mb-item[data-cmd=\"format.bold\"] kbd').textContent") in ("Alt+J", "⌥J")
    chrome.js("menubarUi.close(); 1")
    # the new key makes the text bold and the old one does nothing now
    assert not bold(chrome)
    chrome.js("editor.focus(); 1")
    chrome.key("j", alt=True)
    assert bold(chrome)
    chrome.key("b", **mod)
    assert bold(chrome)  # unchanged: the old key is swallowed
    chrome.key("j", alt=True)
    assert not bold(chrome)
    # it survives a reload
    reload(chrome)
    assert chrome.js("registry.get('format.bold').shortcut") == "Alt+J"
    chrome.js("editor.focus(); (p => editor.setSel(p, {...p, off: p.off + 2}))(editor.firstPos('s0')); 1")
    chrome.key("j", alt=True)
    assert bold(chrome)
    chrome.key("b", **mod)
    assert bold(chrome)
    # restoring the default brings the old key back
    open_keys(chrome)
    chrome.js("document.getElementById('sc-reset-format.bold').click(); 1")
    close_keys(chrome)
    assert chrome.js("localStorage.getItem('opendocs-hwp.keys')") is None
    chrome.js("editor.focus(); 1")
    chrome.key("b", **mod)
    assert not bold(chrome)


def test_conflicts_are_found_and_can_be_replaced(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    open_keys(chrome)
    rebind(chrome, "format.bold", "j", alt=True)
    rebind(chrome, "format.italic", "j", alt=True)
    msg = chrome.js("document.querySelector('#sc-msg').textContent")
    assert "이미" in msg and "굵게" in msg or "이미" in msg
    assert chrome.js("!!document.querySelector('#sc-replace')")
    assert chrome.js("registry.get('format.italic').shortcut") != "Alt+J"  # nothing changed yet
    chrome.js("document.querySelector('#sc-keep').click(); 1")
    assert chrome.js("registry.get('format.bold').shortcut") == "Alt+J"
    rebind(chrome, "format.italic", "j", alt=True)
    chrome.js("document.querySelector('#sc-replace').click(); 1")
    assert chrome.js("registry.get('format.italic').shortcut") == "Alt+J"
    assert chrome.js("registry.get('format.bold').shortcut") in (None, "")
    stored = json.loads(chrome.js("localStorage.getItem('opendocs-hwp.keys')"))["bindings"]
    assert stored == {"format.italic": "Alt+J", "format.bold": ""}
    # an old default of another command is a conflict too
    rebind(chrome, "format.underline", "z", ctrl=not _mac(chrome), meta=_mac(chrome))
    assert chrome.js("!!document.querySelector('#sc-replace')")
    chrome.js("document.querySelector('#sc-keep').click(); 1")
    # all defaults again
    chrome.js("document.querySelector('#sc-reset-all').click(); 1")
    assert chrome.js("localStorage.getItem('opendocs-hwp.keys')") is None
    assert chrome.js("registry.get('format.bold').shortcut") in ("Mod+B", "Ctrl+B")
    close_keys(chrome)


def test_plain_letters_and_reserved_keys_are_refused(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    open_keys(chrome)
    for key, mods in [("j", {}), ("5", {}), ("j", {"shift": True}), (" ", {})]:
        rebind(chrome, "format.bold", key, **mods)
        assert chrome.js("document.querySelector('#sc-msg').textContent") != "", (key, mods)
        assert chrome.js("document.querySelector('.sc-row[data-cmd=\"format.bold\"] kbd').classList.contains('waiting')")
        assert chrome.js("localStorage.getItem('opendocs-hwp.keys')") is None
    # Esc cancels, Backspace removes the key
    chrome.key("Escape")
    assert chrome.js("!!document.querySelector('#shortcuts-dialog')")
    assert not chrome.js("document.querySelector('.sc-row[data-cmd=\"format.bold\"] kbd').classList.contains('waiting')")
    rebind(chrome, "format.bold", "Backspace")
    assert chrome.js("registry.get('format.bold').shortcut") in (None, "")
    close_keys(chrome)


def test_no_binding_fires_while_an_ime_composes(server, chrome, tmp_path):
    page = fresh(chrome, server, make(tmp_path / "a.hwpx"))
    chrome.js("editor.focus(); (p => editor.setSel(p, {...p, off: p.off + 2}))(editor.firstPos('s0')); 1")
    assert chrome.js("import('/js/shortcuts.js').then(s => s.setBinding('format.bold', 'Alt+J'))") is None
    chrome.js("editor.focus(); 1")
    fire = """(init) => { const e = new KeyboardEvent('keydown', Object.assign({key: 'j', code: 'KeyJ', altKey: true, bubbles: true, cancelable: true}, init));
      editor.input.dispatchEvent(e); return e.defaultPrevented; }"""
    assert chrome.js(f"({fire})({{isComposing: true}})") is False
    assert chrome.js(f"({fire})({{keyCode: 229, key: 'Process'}})") is False
    assert not bold(chrome)
    # a real composition in progress
    page.click(*page.line_point("s0", 0))
    chrome.call("Input.imeSetComposition", text="ㅎ", selectionStart=1, selectionEnd=1)
    chrome.wait("editor.composing === true")
    assert chrome.js(f"({fire})({{}})") is False
    assert not bold(chrome)
    chrome.call("Input.insertText", text="한")
    chrome.wait("editor.composing === false")
    # a composition and a binding that the person made in the dialog are both fine afterwards
    # and while capturing a new key in the dialog
    open_keys(chrome)
    chrome.js("document.getElementById('sc-set-format.italic').click(); 1")
    chrome.js("window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Process', code: 'KeyK', altKey: true, keyCode: 229, isComposing: true, bubbles: true}))")
    assert "한글 입력" in chrome.js("document.querySelector('#sc-msg').textContent")
    assert chrome.js("localStorage.getItem('opendocs-hwp.keys')") is not None and "format.italic" not in chrome.js("localStorage.getItem('opendocs-hwp.keys')")
    close_keys(chrome)


def test_export_and_import_bindings(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    open_keys(chrome)
    rebind(chrome, "format.bold", "j", alt=True)
    rebind(chrome, "format.underline", "Backspace")
    text = chrome.js("import('/js/shortcuts.js').then(s => s.exportJson())")
    data = json.loads(text)
    assert data == {"format": "opendocs-hwp-keys", "version": 1, "bindings": {"format.bold": "Alt+J", "format.underline": ""}}
    chrome.js("document.querySelector('#sc-reset-all').click(); 1")
    assert chrome.js("registry.get('format.bold').shortcut") in ("Mod+B", "Ctrl+B")
    res = chrome.js(f"import('/js/shortcuts.js').then(s => s.importJson({json.dumps(text)}))")
    assert res is None and chrome.js("registry.get('format.bold').shortcut") == "Alt+J"
    assert chrome.js("registry.get('format.underline').shortcut") in (None, "")
    for bad in ["nope", json.dumps({"format": "x"}), json.dumps({"format": "opendocs-hwp-keys", "version": 2, "bindings": {}}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": {"no.such": "Alt+K"}}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": {"format.bold": "J"}}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": {"format.bold": "Alt+K", "format.italic": "Alt+K"}}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": {"format.bold": "Mod+W"}}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": {"format.bold": 5}}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": []}),
                json.dumps({"format": "opendocs-hwp-keys", "version": 1, "bindings": {"format.italic": "Mod+B"}})]:
        err = chrome.js(f"import('/js/shortcuts.js').then(s => s.importJson({json.dumps(bad)}))")
        assert isinstance(err, str) and err, bad
        assert chrome.js("registry.get('format.bold').shortcut") == "Alt+J"  # a refused file changes nothing
    close_keys(chrome)


def test_corrupt_stored_bindings_are_ignored(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    good = '{"version": 1, "bindings": {"format.bold": "Alt+J", "no.such": "Alt+K", "format.italic": "k", "format.underline": "Alt+J", "edit.undo": 5}}'
    chrome.js(f"localStorage.setItem('opendocs-hwp.keys', {json.dumps(good)}); 1")
    reload(chrome)
    assert chrome.js("registry.get('format.bold').shortcut") == "Alt+J"
    assert chrome.js("registry.get('format.italic').shortcut") in ("Mod+I", "Ctrl+I")  # a plain letter is not accepted
    assert chrome.js("registry.get('format.underline').shortcut") in ("Mod+U", "Ctrl+U")  # the second user of a key loses it
    for raw in ["not json", '{"version": 3, "bindings": {"format.bold": "Alt+J"}}', "[]"]:
        chrome.js(f"localStorage.setItem('opendocs-hwp.keys', {json.dumps(raw)}); 1")
        reload(chrome)
        assert chrome.js("registry.get('format.bold').shortcut") in ("Mod+B", "Ctrl+B")


# -- 보기: 문단 부호, 투명 선, 격자 -------------------------------------------------------------------------------------


def print_root(chrome) -> dict:
    chrome.js("window.printApi.preparePrint({}); 1")
    out = chrome.js("""({pmarks: document.querySelectorAll('#print-root .pmark').length, guides: document.querySelectorAll('#print-root .guide').length,
        grid: document.querySelectorAll('#print-root .grid, #print-root pattern').length, text: document.querySelector('#print-root').textContent})""")
    chrome.js("window.printApi.cleanupPrint(); 1")
    return out


def page_marks(chrome, sel: str) -> int:
    return chrome.js(f"editor.pageEls[0].querySelectorAll('{sel}').length")


def test_paragraph_marks_are_drawn_on_screen_and_not_printed(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    before = chrome.js("editor.layout")  # noqa: F841
    layout = chrome.js("window.__l = editor.layout; editor.layout.pages.map(p => p.items.length)")
    assert page_marks(chrome, ".pmark") == 0
    assert chrome.js("registry.isChecked('view.parabreaks')") is False
    chrome.js("registry.run('view.parabreaks'); 1")
    n = len(texts(chrome))
    assert chrome.js("registry.isChecked('view.parabreaks')") is True
    chrome.wait("editor.pageEls[0].querySelectorAll('.pmark.para').length > 0")
    # one ¶ per paragraph line end that is a paragraph end: 3 text paragraphs, one per cell and the table paragraph's own
    assert page_marks(chrome, ".pmark.para") >= 3
    assert chrome.js("editor.pageEls[0].querySelector('.pmark.para').textContent") == "¶"
    # they do not change the layout
    assert chrome.js("window.__l === editor.layout") is True
    assert chrome.js("editor.layout.pages.map(p => p.items.length)") == layout
    # not printed
    root = print_root(chrome)
    assert root["pmarks"] == 0 and "¶" not in root["text"]
    # not in the file: the model is the same and the document is not changed
    assert chrome.js("editor.dirty") is False
    # a line break shows ↵
    chrome.js("editor.focus(); editor.setSel({list: 's0', para: 0, off: 2}); 1")
    chrome.key("Enter", shift=True)
    chrome.wait("editor.pageEls[0].querySelectorAll('.pmark.br').length === 1")
    assert chrome.js("editor.pageEls[0].querySelector('.pmark.br').textContent") == "↵"
    # off again, and it stays off after a reload (the choice is a setting)
    reload(chrome)
    assert prefs(chrome)["view"]["paraMarks"] is True
    chrome.wait("editor.pageEls[0].querySelectorAll('.pmark.para').length > 0")
    chrome.js("registry.run('view.parabreaks'); 1")
    assert page_marks(chrome, ".pmark") == 0
    chrome.js("editor.markSaved(editor.doc, {}); 1")


def test_transparent_lines_are_a_screen_only_toggle(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "b.hwpx", border=False))
    # 한글 shows them by default
    assert chrome.js("registry.isChecked('view.transparent')") is True
    chrome.wait("editor.pageEls[0].querySelectorAll('.guide').length === 4")
    assert chrome.js("editor.pageEls[0].querySelector('.guide').getAttribute('stroke-dasharray')") == "8 24"
    assert print_root(chrome)["guides"] == 0
    chrome.js("registry.run('view.transparent'); 1")
    assert page_marks(chrome, ".guide") == 0
    assert prefs(chrome)["view"]["transparent"] is False
    chrome.js("registry.run('view.transparent'); 1")
    assert page_marks(chrome, ".guide") == 4
    # a table that has lines gets no dotted lines
    page = Page(chrome, server, make(tmp_path / "c.hwpx", border=True))
    assert page_marks(chrome, ".guide") == 0
    del page


def test_grid_is_drawn_on_screen_and_objects_snap_to_it(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert page_marks(chrome, ".overlay .grid") == 0
    chrome.js("registry.run('view.grid'); 1")
    chrome.wait("editor.pageEls[0].querySelectorAll('.overlay .grid').length === 1")
    assert chrome.js("editor.pageEls[0].querySelectorAll('.overlay pattern').length") == 2
    root = print_root(chrome)
    assert root["grid"] == 0
    # the spacing is a setting: 5 mm = 1417 HWPUNIT
    size = chrome.js("editor.viewOpts.gridSize")
    assert size == 1417 and chrome.js("registry.isChecked('view.gridsnap')") is True
    # draw a rectangle: its corner and size are on the grid
    page = Page(chrome, server, make(tmp_path / "a2.hwpx"))
    chrome.js("localStorage.clear(); 1")
    chrome.js("setTimeout(() => 0); 1")
    reload(chrome)
    chrome.js("registry.run('view.grid'); 1")
    x0, y0 = page.line_point("s0", 0)
    chrome.js("document.querySelector('#sb-rect').click(); 1")
    chrome.drag(x0 + 37, y0 + 13, x0 + 37 + 151, y0 + 13 + 77)
    rect = chrome.js("""(() => { const it = editor.selectedObject().item; const r = editor.objectRect(it.c);
        return {x: r.x, y: r.y, w: it.width, h: it.height}; })()""")
    for key in ("w", "h"):
        assert abs(rect[key] / 1417 - round(rect[key] / 1417)) < 0.002, rect
    for key in ("x", "y"):
        assert abs(rect[key] / 1417 - round(rect[key] / 1417)) < 0.003, rect
    # resizing the east edge too
    box = chrome.js("""(() => { const it = editor.selectedObject().item; const r = editor.objectRect(it.c); const s = editor.scale();
        const el = editor.pageEls[r.pageIndex].getBoundingClientRect(); return {x: el.left + r.x * s, y: el.top + r.y * s, w: r.w * s, h: r.h * s}; })()""")
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"] / 2, box["x"] + box["w"] + 29, box["y"] + box["h"] / 2)
    resized = chrome.js("editor.selectedObject().item.width")
    assert abs(resized / 1417 - round(resized / 1417)) < 0.002 and resized != rect["w"]
    # without snapping the size is whatever was dragged
    chrome.js("registry.run('view.gridsnap'); 1")
    assert chrome.js("editor.viewOpts.snap") is False
    box = chrome.js("""(() => { const it = editor.selectedObject().item; const r = editor.objectRect(it.c); const s = editor.scale();
        const el = editor.pageEls[r.pageIndex].getBoundingClientRect(); return {x: el.left + r.x * s, y: el.top + r.y * s, w: r.w * s, h: r.h * s}; })()""")
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"] / 2, box["x"] + box["w"] + 11, box["y"] + box["h"] / 2)
    free = chrome.js("editor.selectedObject().item.width")
    assert abs(free / 1417 - round(free / 1417)) > 0.002
    # moving it by dragging keeps it on the grid
    chrome.js("registry.run('view.gridsnap'); 1")
    box = chrome.js("""(() => { const it = editor.selectedObject().item; const r = editor.objectRect(it.c); const s = editor.scale();
        const el = editor.pageEls[r.pageIndex].getBoundingClientRect(); return {x: el.left + r.x * s, y: el.top + r.y * s, w: r.w * s, h: r.h * s}; })()""")
    chrome.drag(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, box["x"] + box["w"] / 2 + 33, box["y"] + box["h"] / 2 + 21)
    moved = chrome.js("(() => { const r = editor.objectRect(editor.selectedObject().item.c); return {x: r.x, y: r.y}; })()")
    assert moved != {"x": rect["x"], "y": rect["y"]}
    for key in ("x", "y"):
        assert abs(moved[key] / 1417 - round(moved[key] / 1417)) < 0.003, moved
    # the document file is not part of this: the grid is a setting
    chrome.js("editor.markSaved(editor.doc, {}); 1")
    assert prefs(chrome)["view"]["grid"] is True


def test_grid_spacing_dialog(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    chrome.js("registry.run('view.gridsize'); 1")
    chrome.wait("!!document.querySelector('#grid-dialog')")
    assert chrome.js("document.querySelector('#grid-size').value") == "5"
    chrome.js("document.querySelector('#grid-size').value = '0.1'; document.querySelector('#grid-ok').click(); 1")
    assert chrome.js("document.querySelector('#grid-error').textContent") != ""
    chrome.js("document.querySelector('#grid-size').value = '10'; document.querySelector('#grid-ok').click(); 1")
    chrome.wait("!document.querySelector('#grid-dialog')")
    assert chrome.js("editor.viewOpts.gridSize") == 2835 and prefs(chrome)["view"]["gridSize"] == 2835
    chrome.js("registry.run('view.grid'); 1")
    chrome.wait("editor.pageEls[0].querySelectorAll('.overlay pattern').length === 2")
    assert chrome.js("editor.pageEls[0].querySelector('.overlay pattern').getAttribute('width')") == "2835"


def test_view_menu_has_the_new_items_next_to_the_old_ones(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    chrome.js("menubarUi.open(2); 1")
    chrome.wait("!!document.querySelector('.mb-item[data-cmd=\"view.parabreaks\"]')")
    ids = chrome.js("[...document.querySelectorAll('.mb-item[data-cmd]')].map(b => b.dataset.cmd)")
    for cmd in ("view.pageoutline", "view.marks", "view.parabreaks", "view.transparent", "view.grid", "view.gridsnap", "view.gridsize", "view.zoom.100"):
        assert cmd in ids, cmd
    assert ids.index("view.marks") < ids.index("view.parabreaks") < ids.index("view.grid")
    assert chrome.js("document.querySelector('.mb-item[data-cmd=\"view.transparent\"]').getAttribute('aria-checked')") == "true"
    chrome.js("menubarUi.close(); 1")
