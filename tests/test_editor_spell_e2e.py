"""맞춤법 in the browser (headless Chrome): the underlines and their switch, the word being typed, the F8 dialog through
body and table, the right-click menu, the user dictionary, tracked changes and read-only; what is saved is read back
in both formats. Skipped when Chrome is not installed.

Set OPENDOCS_SPELL_OUT to a folder to keep the saved documents (the files to look at in 한글)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from cdp import find_chrome

from test_editor_convenience_e2e import make, para_text, run
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import caret, closed, press, read

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
MARKS = "document.querySelectorAll('.page svg.spell-layer path').length"


def keep(path: Path, name: str) -> None:
    out = os.environ.get("OPENDOCS_SPELL_OUT")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        shutil.copy(path, Path(out) / (name + path.suffix))


def start(chrome, server, path) -> Page:
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-hwp.spell'); editor.spell.setOn(true); editor.spell.setWords([]); 1")
    return page


def first(chrome, i: int = 0) -> int:
    """The offset of the text of a body paragraph (the first paragraph starts with the section's controls)."""
    return chrome.js(f"(() => {{ const it = editor.doc.sections[0].paragraphs[{i}].items; "
                     "return it.findIndex(x => 't' in x) < 0 ? it.length : it.slice(0, it.findIndex(x => 't' in x)).length; })()")


def checked(chrome, ending: str) -> None:
    chrome.wait(f"[...editor.spell.cache.keys()].some(k => k.endsWith('{ending}'))")


def marks(chrome, n: int) -> None:
    chrome.wait(f"{MARKS} === {n}")


def message(chrome) -> str:
    return chrome.js("document.getElementById('spell-message').textContent")


def found(chrome, word: str) -> None:
    chrome.wait(f"editor.spell.current?.word === '{word}'")


def done(chrome) -> None:
    chrome.wait("document.getElementById('spell-message').textContent === '맞춤법 검사를 마쳤습니다.'")


def test_underlines_show_switch_off_and_are_not_printed(server, chrome, tmp_path):
    start(chrome, server, make(tmp_path / "a.hwpx", False, "몇일 동안 않되었다.", "정상적인 문장입니다.", table=True))
    marks(chrome, 2)
    assert chrome.js("[...document.querySelectorAll('.page')].every(p => p.lastElementChild.classList.contains('overlay'))")
    assert chrome.js("""(() => { const plan = printApi.snapshotPrint({}, 't');
      return JSON.stringify(plan).includes('spell-layer'); })()""") is False
    chrome.js("printApi.cleanupPrint(); 1")
    run(chrome, "tools.spell.toggle")
    marks(chrome, 0)
    assert chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.spell')).on") is False
    run(chrome, "tools.spell.toggle")
    marks(chrome, 2)
    assert chrome.js("editor.dirty") is False  # looking is not a change


def test_the_word_being_typed_is_not_marked(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "t.hwpx", False, "앞 "))
    caret(chrome, 0, first(chrome) + 2)
    chrome.js("editor.insertText('됬다'); 1")
    checked(chrome, '앞 됬다')
    assert chrome.js(MARKS) == 0
    chrome.js("editor.insertText(' '); 1")
    marks(chrome, 1)
    # the mark of an unchanged word stays while the paragraph is checked again
    assert chrome.js(f"editor.insertText('하'); {MARKS}") == 1
    # moving away from the word just typed shows its mark
    chrome.js("editor.insertText(' 몇일'); 1")
    checked(chrome, '앞 됬다 하 몇일')
    marks(chrome, 1)
    caret(chrome, 0, first(chrome))
    marks(chrome, 2)
    assert page.errors() == []


@FORMATS
def test_f8_walks_through_body_and_table_and_replaces(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("w.hwp" if hwp else "w.hwpx"), hwp, "몇일 뒤에 뵈요.", "왠지 웬지 웬지", table=True)
    page = start(chrome, server, path)
    cell = chrome.js("""(async () => { const M = await import('/js/model.js');
      return [...M.indexOf(editor.doc).lists.keys()].find(k => k !== 's0'); })()""")
    chrome.js(f"""(async () => {{ const M = await import('/js/model.js');
      editor.setSel({{list: '{cell}', para: 0, off: 1}}); editor.insertText('책를'); editor.undoStack = []; 1; }})()""")
    caret(chrome, 0, 0)
    page.key("F8")
    found(chrome, "몇일")
    assert chrome.js("[...document.getElementById('spell-list').options].map(o => o.value)") == ["며칠"]
    assert chrome.js("editor.sel.focus.off - editor.sel.anchor.off") == 2
    press(chrome, "spell-replace")
    found(chrome, "뵈요")
    assert para_text(chrome, 0) == "며칠 뒤에 뵈요."
    chrome.js("editor.undo(); 1")
    assert para_text(chrome, 0) == "몇일 뒤에 뵈요."
    chrome.js("editor.redo(); 1")
    press(chrome, "spell-skip")
    found(chrome, "웬지")
    n = chrome.js("editor.undoStack.length")
    press(chrome, "spell-all")
    chrome.wait("editor.spell.current?.word !== '웬지'")
    assert para_text(chrome, 1) == "왠지 왠지 왠지"
    assert chrome.js("editor.undoStack.length") == n + 1  # both in one step
    # the table cell
    chrome.wait("editor.spell.current?.list === " + repr(cell))
    assert "책를" in chrome.js("editor.spell.current.word")
    press(chrome, "spell-skipall")
    done(chrome)
    chrome.js("document.getElementById('spell-input').blur(); editor.spell.close(); 1")
    page.save()
    chrome.wait("editor.dirty === false")
    model = read(path, hwp)
    body = ["".join(it.get("t", "") for it in p["items"]) for p in model["sections"][0]["paragraphs"]]
    assert body[:2] == ["며칠 뒤에 뵈요.", "왠지 왠지 왠지"]
    keep(path, "spell-replaced")
    assert page.errors() == []


def test_the_walk_wraps_round_and_keeps_letter_shapes(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "s.hwpx", False, "어의없다", "금새 끝"))
    a = first(chrome)
    chrome.js(f"editor.setSel({{list: 's0', para: 0, off: {a}}}, {{list: 's0', para: 0, off: {a + 2}}}); editor.toggleChar('bold'); 1")
    caret(chrome, 1, 0)
    page.key("F8")
    found(chrome, "금새")
    chrome.key("Enter")
    found(chrome, "어의없다")
    chrome.key("Enter")
    done(chrome)
    runs = chrome.js("""editor.doc.sections[0].paragraphs[0].items.filter(i => 't' in i)
      .map(i => [i.t, !!editor.env.cs(i.cs).bold])""")
    assert runs == [["어이", True], ["없다", False]]
    chrome.key("Escape")
    assert chrome.js("document.getElementById('spellbar').hidden") is True
    assert page.errors() == []


def test_right_click_suggests_and_adds_to_the_dictionary(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "r.hwpx", False, "책를 읽고 챗봇이랑 쀍뛟"))
    marks(chrome, 2)
    x, y = page.line_point("s0", 0)  # on 책를
    chrome.js(f"""document.querySelector('#workspace').dispatchEvent(
      new MouseEvent('contextmenu', {{clientX: {x}, clientY: {y}, bubbles: true}})); 1""")
    chrome.wait("!!document.querySelector('#ctxmenu [data-id=spell-0]')")
    assert chrome.js("document.querySelector('#ctxmenu [data-id=spell-0]').textContent") == "책을"
    press_menu(chrome, "spell-0")
    chrome.wait("editor.doc.sections[0].paragraphs[0].items.some(i => i.t?.startsWith('책을'))")
    marks(chrome, 1)
    caret(chrome, 0, first(chrome) + 12)
    chrome.js("editor.input.dispatchEvent(new KeyboardEvent('keydown', {key: 'F10', shiftKey: true, bubbles: true, cancelable: true})); 1")
    chrome.wait("!!document.querySelector('#ctxmenu [data-id=spell-add]')")
    press_menu(chrome, "spell-add")
    marks(chrome, 0)
    assert chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.spell')).words") == ["쀍뛟"]
    run(chrome, "tools.spell.words")
    chrome.wait("!!document.querySelector('#spell-words-dialog[open]')")
    assert chrome.js("document.getElementById('spell-words').value") == "쀍뛟"
    chrome.js("document.getElementById('spell-words').value = 'abc'; 1")
    press(chrome, "spell-words-dialog-ok")
    assert "1개" in chrome.js("document.querySelector('#spell-words-dialog .dlg-error').textContent")
    chrome.js("document.getElementById('spell-words').value = ''; 1")
    press(chrome, "spell-words-dialog-ok")
    closed(chrome, "spell-words-dialog")
    marks(chrome, 1)


def press_menu(chrome, id_: str) -> None:
    chrome.js(f"document.querySelector('#ctxmenu [data-id={id_}]').click(); 1")


def test_tracked_changes_record_the_replacement(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "c.hwpx", False, "몇일"))
    chrome.js("localStorage.setItem('opendocs-track-author', '검토자'); editor._trackAuthor = undefined; 1")
    run(chrome, "review.record")
    chrome.wait("editor.recording")
    caret(chrome, 0, 0)
    page.key("F8")
    found(chrome, "몇일")
    press(chrome, "spell-replace")
    done(chrome)
    kinds = chrome.js("(editor.doc.track?.changes || []).map(c => c.type).sort()")
    assert len(kinds) == 2
    marks(chrome, 0)  # what was deleted is not checked
    assert page.errors() == []


def test_a_read_only_document_is_checked_but_not_changed(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "ro.hwpx", False, "몇일"))
    chrome.js("editor.readOnly = true; editor.setSel({list: 's0', para: 0, off: 0}); 1")
    marks(chrome, 1)
    run(chrome, "tools.spell")
    found(chrome, "몇일")
    assert chrome.js("['spell-replace', 'spell-all', 'spell-input'].every(id => document.getElementById(id).disabled)")
    press(chrome, "spell-skip")
    done(chrome)
    assert para_text(chrome, 0) == "몇일" and page.errors() == []
