"""매크로 (도구 > 매크로 정의 / 실행) in the browser (headless Chrome): record typing (also Korean IME composition), movement, formatting
commands and the 글자/문단 모양 dialogs, replay at another place and N times, one undo step per run, the store, import/export, the
refusals and the stops. Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import time

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def make(path, lines=("첫 문단", "둘째 문단", "셋째 문단", "넷째 문단")):
    doc = HwpxDocument()
    for line in lines:
        doc.add_paragraph(line)
    doc.save(path)
    return path


READY = "window.editor && editor.layout && document.body.classList.contains('ready') && !!window.macros"


def fresh(chrome, server, path) -> Page:
    page = Page(chrome, server, path)
    chrome.js("localStorage.clear(); 1")
    chrome.js("window.editor && editor.markSaved(editor.doc, {}); 1")
    chrome.js("location.reload(); 1", wait=False)
    time.sleep(0.3)
    chrome.wait(READY)
    return page


def texts(chrome):
    return chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join(''))")


def home(chrome):
    chrome.js("editor.focus(); editor.docEdge(-1, false); 1")


def record(chrome, slot=1, name="테스트"):
    assert chrome.js(f"macros.startRecording({slot}, {json.dumps(name)})") is None
    chrome.js("editor.focus(); 1")


def stop(chrome):
    return chrome.js("macros.stopRecording()")


def play(chrome, slot=1, n=1):
    return chrome.js(f"macros.runSlot({slot}, {n})")


def test_recording_is_off_by_default_and_plain_typing_records_nothing(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    chrome.type("abc")
    chrome.key("Enter")
    assert chrome.js("macros.state.recording") is None
    # the editor methods are the prototype's own: nothing is hooked while nobody records
    assert chrome.js("['insertInline','horizontal','backspace','splitParagraph'].every(n => !Object.hasOwn(editor, n)) && !Object.hasOwn(registry, 'run')")
    assert chrome.js("localStorage.getItem('opendocs-hwp.macros')") is None


def test_record_typing_ime_moves_and_replay_elsewhere(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome)
    chrome.type("가")
    chrome.compose(["ㅎ", "하", "한"], "한")
    chrome.compose(["ㄱ", "그", "글"], "글")
    chrome.key("ArrowRight", shift=True)
    chrome.key("ArrowRight", shift=True)
    chrome.key("Backspace")
    chrome.key("Tab")
    chrome.key("Enter")
    chrome.key("ArrowDown")
    chrome.key("End")
    mac = chrome.js("/Mac/.test(navigator.platform)")
    chrome.key("ArrowLeft", ctrl=not mac, alt=mac)  # the word key of the platform
    out = stop(chrome)
    assert not out.get("error")
    steps = chrome.js("macros.getMacro(1).steps")
    kinds = [s["k"] for s in steps]
    # typed text as text (never raw key events), then the keys
    assert steps[0] == {"k": "text", "text": "가한글"}
    assert kinds[1:] == ["move", "move", "back", "char", "enter", "move", "move", "move"]
    assert steps[1]["ext"] is True and steps[1]["m"] == "h"
    assert steps[-1]["word"] is True
    # replay at another place: start of the second paragraph
    chrome.js("editor.docEdge(-1, false); editor.vertical(1, false); editor.lineEdge(-1, false); 1")
    before = texts(chrome)
    res = play(chrome)
    assert res["ok"], res
    after = texts(chrome)
    assert "가한글" in "".join(after)
    assert len(after) == len(before) + 1


def test_replay_n_times_and_one_undo_step(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome)
    chrome.type("★")
    chrome.key("Enter")
    chrome.key("ArrowDown")
    stop(chrome)
    home(chrome)
    base = texts(chrome)
    depth = chrome.js("editor.undoStack.length")
    res = play(chrome, 1, 3)
    assert res["ok"] and res["done"] == 3
    after = texts(chrome)
    assert sum(t.startswith("★") for t in after) >= 1 and "".join(after).count("★") == "".join(base).count("★") + 3
    assert len(after) == len(base) + 3
    # the whole run (three rounds) is a single undo step
    assert chrome.js("editor.undoStack.length") == depth + 1
    chrome.js("editor.undo(); 1")
    assert texts(chrome) == base


def test_format_commands_and_char_para_dialogs_replay_with_values(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome, 2, "서식")
    chrome.key("ArrowRight", shift=True)
    chrome.key("ArrowRight", shift=True)
    chrome.js("registry.run('format.bold'); 1")
    chrome.js("registry.run('format.char'); 1")
    chrome.wait("!!document.querySelector('#char-dialog')")
    chrome.js("""(() => { const q = id => document.querySelector('#' + id);
      q('cd-size').value = '17'; q('cd-italic').checked = true; q('cd-color').value = '#ff0000';
      document.querySelector('#char-dialog form').requestSubmit(); })(); 1""")
    chrome.wait("!document.querySelector('#char-dialog')")
    chrome.js("registry.run('format.para'); 1")
    chrome.wait("!!document.querySelector('#para-dialog')")
    chrome.js("""(() => { const q = id => document.querySelector('#' + id);
      q('pd-align').value = 'CENTER'; q('pd-after').value = '6';
      document.querySelector('#para-dialog form').requestSubmit(); })(); 1""")
    chrome.wait("!document.querySelector('#para-dialog')")
    stop(chrome)
    steps = chrome.js("macros.getMacro(2).steps")
    dlg = [s for s in steps if s.get("changes") and s["k"] == "cmd"]
    assert [s["id"] for s in dlg] == ["format.char", "format.para"], steps
    assert dlg[0]["changes"]["size"] == 1700 and dlg[0]["changes"]["italic"] is True and dlg[0]["changes"]["color"] == "#FF0000"
    assert dlg[1]["changes"]["align"] == "CENTER"
    assert not any(s.get("ui") for s in steps)
    # replay on another paragraph, without any dialog opening
    chrome.js("editor.docEdge(1, false); editor.lineEdge(-1, false); 1")
    res = play(chrome, 2)
    assert res["ok"], res
    assert not chrome.js("!!document.querySelector('dialog[open]')")
    assert chrome.js("editor.status().paraShape.align") == "CENTER"
    # the two selected characters of the last paragraph got the character shape
    chrome.js("editor.docEdge(1, false); editor.lineEdge(-1, false); editor.horizontal(1, false, false); 1")
    assert chrome.js("editor.status().charShape.size") == 1700


def test_a_dialog_without_clean_values_is_flagged_for_the_user(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome, 3, "대화상자")
    chrome.js("registry.run('tools.shortcuts'); 1")
    chrome.wait("!!document.querySelector('#shortcuts-dialog')")
    time.sleep(0.2)
    chrome.js("document.querySelector('#shortcuts-dialog').close(); 1")
    stop(chrome)
    steps = chrome.js("macros.getMacro(3).steps")
    assert steps == [{"k": "cmd", "id": "tools.shortcuts", "ui": True}]
    # replay opens the dialog for the person and goes on when it is closed
    chrome.js("window.__r = macros.runSlot(3, 1).then(r => { window.__res = r; }); 1")
    chrome.wait("!!document.querySelector('#shortcuts-dialog[open]')")
    assert chrome.js("window.__res") is None
    chrome.js("document.querySelector('#shortcuts-dialog').close(); 1")
    chrome.wait("!!window.__res")
    assert chrome.js("window.__res.ok")


def test_persistence_across_reload_and_corrupt_store(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome, 4, "남는 것")
    chrome.type("x")
    stop(chrome)
    chrome.js("editor.markSaved(editor.doc, {}); location.reload(); 1", wait=False)
    time.sleep(0.3)
    chrome.wait(READY)
    assert chrome.js("macros.getMacro(4).name") == "남는 것"
    stored = json.loads(chrome.js("localStorage.getItem('opendocs-hwp.macros')"))
    assert stored["version"] == 1 and "4" in stored["slots"]
    assert "남는 것" in chrome.js("registry.get('macro.slot4').menuLabel")
    # a corrupt store never breaks the editor
    for bad in ["{not json", "[]", '{"version": 9}']:
        chrome.js(f"localStorage.setItem('opendocs-hwp.macros', {json.dumps(bad)}); macros.loadStore(); 1")
        assert chrome.js("macros.allMacros().every(m => m === null)")
    mixed = ('{"version":1,"slots":{"1":{"name":"x","steps":[{"k":"js","code":"alert(1)"}]},"99":1,'
             '"2":{"name":"ok","steps":[{"k":"text","text":"a"}]}}}')
    chrome.js(f"localStorage.setItem('opendocs-hwp.macros', {json.dumps(mixed)}); macros.loadStore(); 1")
    assert chrome.js("macros.getMacro(1)") is None
    assert chrome.js("macros.getMacro(2).name") == "ok"
    assert chrome.js("editor.layout !== null")


def test_import_export_and_bad_json_is_refused(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome, 1, "내보낼 것")
    chrome.type("hi")
    chrome.key("Enter")
    stop(chrome)
    text = chrome.js("macros.exportJson()")
    data = json.loads(text)
    assert data["format"] == "opendocs-hwp-macros" and data["macros"][0]["slot"] == 1
    chrome.js("macros.deleteMacro(1); 1")
    assert chrome.js(f"macros.importJson({json.dumps(text)})") is None
    assert chrome.js("macros.getMacro(1).name") == "내보낼 것"

    def bad(obj):
        t = obj if isinstance(obj, str) else json.dumps(obj)
        msg = chrome.js(f"macros.importJson({json.dumps(t)})")
        assert isinstance(msg, str) and msg, t
        return msg

    ok_step = {"k": "text", "text": "a"}

    def mk(steps, **kw):
        return {"format": "opendocs-hwp-macros", "version": 1, "macros": [{"slot": 2, "name": "x", "steps": steps, **kw}]}

    before = chrome.js("macros.allMacros()")
    bad("not json")
    bad({"format": "other", "version": 1, "macros": []})
    bad({"format": "opendocs-hwp-macros", "version": 2, "macros": []})
    assert "알 수 없는 단계" in bad(mk([{"k": "js", "code": "alert(1)"}]))
    bad(mk([{"k": "eval", "text": "1"}]))
    assert "알 수 없는 명령" in bad(mk([{"k": "cmd", "id": "no.such.command"}]))
    bad(mk([{"k": "cmd", "id": "file.save"}]))
    bad(mk([{"k": "cmd", "id": "macro.run"}]))  # a macro does not run a macro
    bad(mk([{"k": "cmd", "id": "macro.slot2"}]))
    bad(mk([{"k": "cmd", "id": "edit.undo"}]))
    bad(mk([{"k": "move", "m": "h", "dir": 1, "extra": 1}]))
    bad(mk([{"k": "fmt", "op": "char", "changes": {"borderFill": 3}}]))
    bad(mk([{"k": "fmt", "op": "char", "changes": {"__proto__": {}, "size": 1000}}]))
    bad(mk([{"k": "cmd", "id": "format.char", "changes": {"size": "big"}}]))
    bad(mk([{"k": "text", "text": "x\u0007"}]))
    bad(mk([ok_step] * 2001))
    bad(mk([ok_step], slot=11))
    bad(mk([]))
    bad({"format": "opendocs-hwp-macros", "version": 1, "macros": [{"slot": 2, "name": "x", "steps": [ok_step]}, {"slot": 2, "name": "y", "steps": [ok_step]}]})
    # a file with one bad macro changes nothing (all or nothing)
    bad({"format": "opendocs-hwp-macros", "version": 1, "macros": [{"slot": 5, "name": "ok", "steps": [ok_step]}, {"slot": 6, "name": "no", "steps": [{"k": "x"}]}]})
    assert chrome.js("macros.allMacros()") == before


def test_disabled_command_stops_with_a_message(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    # 복사하기 needs a selection
    assert chrome.js("macros.setMacro(1, {name: '복사', steps: [{k: 'text', text: 'ab'}, {k: 'cmd', id: 'edit.copy'}, {k: 'text', text: 'zz'}]})") is None
    res = play(chrome)
    assert not res["ok"] and "복사하기" in res["message"] and "2번째 단계" in res["message"]
    assert "zz" not in "".join(texts(chrome))
    assert "ab" in texts(chrome)[0]
    # the part that ran is still one undo step
    chrome.js("editor.undo(); 1")
    assert "ab" not in "".join(texts(chrome))


def test_stops_at_end_of_document_and_when_the_document_changes(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx", lines=("하나", "둘")))
    home(chrome)
    assert chrome.js("macros.setMacro(1, {name: '내리기', steps: [{k: 'move', m: 'v', dir: 1, ext: false, word: false}]})") is None
    res = play(chrome, 1, 50)
    assert not res["ok"] and res["done"] < 50 and "문서" in res["message"]
    # the document changes behind the macro's back
    assert chrome.js("macros.setMacro(2, {name: '바꿈', steps: [{k: 'text', text: 'a'}, {k: 'enter'}]})") is None
    res = chrome.js("""(async () => {
      setTimeout(() => { editor.doc = {...editor.doc}; }, 60);
      return await macros.runSlot(2, 5000);
    })()""")
    assert not res["ok"] and "문서가 바뀌어" in res["message"]


def test_esc_stops_a_long_repeat(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    assert chrome.js("macros.setMacro(1, {name: '길게', steps: [{k: 'text', text: 'x'}, {k: 'enter'}]})") is None
    chrome.js("window.__p = macros.runSlot(1, 3000).then(r => { window.__res = r; }); 1")
    time.sleep(0.15)
    chrome.key("Escape")
    chrome.wait("!!window.__res", timeout=30)
    res = chrome.js("window.__res")
    assert not res["ok"] and "Esc" in res["message"] and 0 < res["done"] < 3000


def test_a_macro_cannot_run_a_macro_and_slot_shortcuts_are_free(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    assert chrome.js("macros.setMacro(1, {name: 'm', steps: [{k: 'cmd', id: 'macro.slot2'}]})")
    keys = chrome.js("""(async () => {
      const S = await import('/js/shortcuts.js');
      const mine = registry.all().filter(c => /^macro\\.slot/.test(c.id)).map(c => S.normalize(c.shortcut));
      const others = registry.all().filter(c => !/^macro\\.slot/.test(c.id)).flatMap(c => (c.shortcut || '').split(', ').map(S.normalize).filter(Boolean));
      return {mine, clash: mine.filter(k => others.includes(k)), problems: mine.map(k => S.problemWith(k)).filter(Boolean), uniq: new Set(mine).size};
    })()""")
    assert keys["clash"] == [] and keys["problems"] == [] and keys["uniq"] == 10
    # the key runs the slot
    home(chrome)
    assert chrome.js("macros.setMacro(3, {name: '키', steps: [{k: 'text', text: 'KEY'}]})") is None
    mac = chrome.js("/Mac/.test(navigator.platform)")
    mods = 1 | (4 if mac else 2)
    chrome.js("editor.focus(); 1")
    chrome.call("Input.dispatchKeyEvent", type="rawKeyDown", key="3", code="Digit3", windowsVirtualKeyCode=51, modifiers=mods)
    chrome.call("Input.dispatchKeyEvent", type="keyUp", key="3", code="Digit3", windowsVirtualKeyCode=51, modifiers=mods)
    chrome.wait("editor.doc.sections[0].paragraphs[0].items.some(i => (i.t || '').includes('KEY'))")


def test_menu_status_bar_and_ui(server, chrome, tmp_path):
    fresh(chrome, server, make(tmp_path / "a.hwpx"))
    chrome.js("registry.run('macro.record'); 1")
    chrome.wait("!!document.querySelector('#macro-record-dialog')")
    assert "마우스" in chrome.js("document.querySelector('#macro-record-dialog .macro-note').textContent")
    chrome.js("document.querySelector('#mc-name').value = '화면'; document.querySelector('#mc-start').click(); 1")
    chrome.wait("macros.state.recording !== null")
    assert chrome.js("!document.querySelector('#st-macro').hidden") and "기록" in chrome.js("document.querySelector('#st-macro-text').textContent")
    chrome.js("editor.focus(); 1")
    chrome.type("ui")
    chrome.js("document.querySelector('#st-macro-stop').click(); 1")
    chrome.wait("macros.state.recording === null")
    assert chrome.js("macros.getMacro(1).name") == "화면"
    assert chrome.js("document.querySelector('#st-macro').hidden")
    # the list, then the step editor: change the text and the name
    chrome.js("registry.run('macro.run'); 1")
    chrome.wait("!!document.querySelector('#macro-dialog')")
    chrome.js("document.querySelector('#mc-edit-1').click(); 1")
    chrome.wait("!!document.querySelector('#macro-edit-dialog')")
    chrome.js("""(() => { const t = document.querySelector('.ms-text'); t.value = 'ZZ'; t.dispatchEvent(new Event('input', {bubbles: true}));
      document.querySelector('#me-name').value = '바뀐 이름'; document.querySelector('#me-save').click(); })(); 1""")
    chrome.wait("!document.querySelector('#macro-edit-dialog')")
    assert chrome.js("macros.getMacro(1)") == {"name": "바뀐 이름", "steps": [{"k": "text", "text": "ZZ"}]}
    # run it twice from the list
    home(chrome)
    chrome.js("registry.run('macro.run'); 1")
    chrome.wait("!!document.querySelector('#macro-dialog')")
    chrome.js("document.querySelector('#mc-repeat').value = '2'; document.querySelector('#mc-run-1').click(); 1")
    chrome.wait("editor.doc.sections[0].paragraphs[0].items.some(i => (i.t || '').includes('ZZZZ'))")
    # reorder and delete in the editor
    chrome.js("macros.setMacro(1, {name: 'r', steps: [{k: 'text', text: 'a'}, {k: 'enter'}, {k: 'text', text: 'b'}]}); registry.run('macro.run'); 1")
    chrome.wait("!!document.querySelector('#macro-dialog')")
    chrome.js("document.querySelector('#mc-edit-1').click(); 1")
    chrome.wait("!!document.querySelector('#macro-edit-dialog')")
    chrome.js("document.querySelectorAll('.macro-step')[2].querySelector('.ms-up').click(); 1")
    chrome.js("document.querySelectorAll('.macro-step')[0].querySelector('.ms-del').click(); 1")
    chrome.js("document.querySelector('#me-save').click(); 1")
    chrome.wait("!document.querySelector('#macro-edit-dialog')")
    assert chrome.js("macros.getMacro(1).steps") == [{"k": "text", "text": "b"}, {"k": "enter"}]


def test_formatting_keys_delete_and_legacy_buttons_are_recorded(server, chrome, tmp_path):
    page = fresh(chrome, server, make(tmp_path / "a.hwpx"))
    home(chrome)
    record(chrome, 6, "키들")
    chrome.key("ArrowRight", shift=True)
    chrome.key("b", meta=page.mac, ctrl=not page.mac)  # 진하게
    chrome.key("Delete")
    chrome.key("Enter", shift=True)
    chrome.js("document.querySelector('#in-marks')?.click(); 1")  # a legacy button: no run() of its own
    stop(chrome)
    steps = chrome.js("macros.getMacro(6).steps")
    assert steps[0]["k"] == "move" and steps[0]["ext"] is True
    assert steps[1] == {"k": "fmt", "op": "toggle", "field": "bold"}
    assert steps[2] == {"k": "del"}
    assert steps[3] == {"k": "char", "c": "\n"}
    assert steps[4] == {"k": "cmd", "id": "view.marks"}
