"""한글 ↔ 한자 in the browser (headless Chrome): F9 and the menu, the candidate dialog with the keyboard, the forms of
the result, several words of a selection, cells, tracked changes, read-only documents and 한자 → 한글; what is saved is
read back in both formats. Skipped when Chrome is not installed.

Set OPENDOCS_HANJA_OUT to a folder to keep the saved documents (the files to look at in 한글)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from cdp import find_chrome

from test_editor_convenience_e2e import make, para_text, run
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import caret, closed, kinds, press, read, select

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def keep(path: Path, name: str) -> None:
    out = os.environ.get("OPENDOCS_HANJA_OUT")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        shutil.copy(path, Path(out) / (name + path.suffix))


def start(chrome, server, path) -> Page:
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-hwp.hanja'); 1")
    return page


def dialog(chrome) -> None:
    chrome.wait("!!document.querySelector('#hanja-dialog[open] .hj-item')")


def shown(chrome) -> list[str]:
    return chrome.js("[...document.querySelectorAll('#hj-list .hj-item')].map(e => e.dataset.hanja)")


def word(chrome) -> str:
    return chrome.js("document.getElementById('hj-word').textContent")


def form(chrome, value: str) -> None:
    chrome.js(f"document.getElementById('hj-form-{value}').click(); document.getElementById('hj-list').focus(); 1")


def save(chrome, page, path, hwp) -> dict:
    page.save()
    chrome.wait("editor.dirty === false")
    return read(path, hwp)


def text_of(model: dict, i: int) -> str:
    return "".join(it.get("t", "") for it in model["sections"][0]["paragraphs"][i]["items"])


@FORMATS
def test_f9_changes_the_word_before_the_caret(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("a.hwp" if hwp else "a.hwpx"), hwp, "우리 학교에", "여자")
    page = start(chrome, server, path)
    caret(chrome, 0, 6)
    page.key("F9")
    dialog(chrome)
    assert word(chrome) == "학교" and shown(chrome)[0] == "學校"
    assert "배울 학" in chrome.js("document.querySelector('#hj-list .hj-mean').textContent")
    assert chrome.js("editor.sel.focus.off - editor.sel.anchor.off") == 2  # the word is marked in the document
    chrome.key("Enter")
    closed(chrome, "hanja-dialog")
    assert para_text(chrome, 0) == "우리 學校에"
    chrome.js("editor.undo(); 1")
    assert para_text(chrome, 0) == "우리 학교에"
    chrome.js("editor.redo(); 1")

    # arrows and numbers; the chosen one comes first the next time
    caret(chrome, 1, 2)
    page.key("F9")
    dialog(chrome)
    first, second = shown(chrome)[:2]
    assert first == "女子"
    chrome.key("ArrowDown")
    assert chrome.js("document.querySelector('#hj-list [aria-selected=true]').dataset.hanja") == second
    chrome.key("ArrowUp")
    chrome.key("2")
    closed(chrome, "hanja-dialog")
    assert para_text(chrome, 1) == second
    chrome.js("editor.undo(); 1")
    caret(chrome, 1, 2)
    run(chrome, "edit.hanja")
    dialog(chrome)
    assert shown(chrome)[:2] == [second, first]
    chrome.key("Escape")
    closed(chrome, "hanja-dialog")
    assert para_text(chrome, 1) == "여자"
    assert text_of(save(chrome, page, path, hwp), 0) == "우리 學校에"
    assert page.errors() == []


def test_single_syllable_pages_and_each_syllable(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "s.hwpx", False, "이", "학교"))
    caret(chrome, 0, 1)
    page.key("F9")
    dialog(chrome)
    assert len(shown(chrome)) == 9 and shown(chrome)[0] == "二"
    page_one = shown(chrome)
    chrome.key("PageDown")
    assert shown(chrome) != page_one and "2 /" in chrome.js("document.getElementById('hj-page').textContent")
    chosen = shown(chrome)[2]
    chrome.key("3")
    closed(chrome, "hanja-dialog")
    assert para_text(chrome, 0) == chosen

    caret(chrome, 1, 2)
    page.key("F9")
    dialog(chrome)
    press(chrome, "hj-each")
    assert word(chrome) == "학" and shown(chrome)[0] == "學"
    chrome.key("Enter")
    assert word(chrome) == "교"
    press(chrome, "hj-skip")
    closed(chrome, "hanja-dialog")
    assert para_text(chrome, 1) == "學교"
    assert page.errors() == []


@FORMATS
def test_words_of_a_selection_forms_and_shapes(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("w.hwp" if hwp else "w.hwpx"), hwp, "학교와 여자의 이유를", "한자 한자 한자")
    page = start(chrome, server, path)
    select(chrome, 0, 0, 2)  # 학교 is bold
    chrome.js("editor.toggleChar('bold'); 1")
    select(chrome, 0, 0, 12)
    page.key("F9")
    dialog(chrome)
    seen = []
    while chrome.js("!!document.querySelector('#hanja-dialog[open]')"):
        seen.append(word(chrome))
        chrome.key("Enter")
    closed(chrome, "hanja-dialog")
    assert seen == ["학교", "여자", "이유"]
    assert para_text(chrome, 0) == "學校와 女子의 理由를"
    cs = chrome.js("editor.doc.sections[0].paragraphs[0].items.filter(i => i.t).map(i => [i.t, !!editor.doc.charShapes[i.cs].bold])")
    assert cs[0] == ["學校", True] and not cs[1][1]
    for want in ("學校와 女子의 이유를", "學校와 여자의 이유를", "학교와 여자의 이유를"):  # one step per replacement
        chrome.js("editor.undo(); 1")
        assert para_text(chrome, 0) == want

    select(chrome, 1, 0, 8)
    page.key("F9")
    dialog(chrome)
    for value in ("hanja-hangul", "hangul-hanja", "ruby"):
        form(chrome, value)
        chrome.key("Enter")
    closed(chrome, "hanja-dialog")
    assert para_text(chrome, 1) == "漢字(한자) 한자(漢字) "
    model = save(chrome, page, path, hwp)
    assert text_of(model, 1) == "漢字(한자) 한자(漢字) "
    ruby = [c["dutmal"] for c in kinds(model, "dutmal")]
    assert [(d["main"], d["sub"], d["pos"]) for d in ruby] == [("漢字", "한자", "TOP")]
    assert chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.hanja')).form") == "ruby"
    keep(path, "forms-ruby")
    assert page.errors() == []


@FORMATS
def test_hanja_to_hangul(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("h.hwp" if hwp else "h.hwpx"), hwp, "女子와 男女의 理由", "金氏 樂園 音樂", table=True)
    page = start(chrome, server, path)
    select(chrome, 0, 0, 11)
    run(chrome, "edit.hangul")
    chrome.wait("editor.doc.sections[0].paragraphs[0].items.map(i => i.t ?? '').join('') === '여자와 남녀의 이유'")
    chrome.js("editor.undo(); 1")
    assert para_text(chrome, 0) == "女子와 男女의 理由"  # one step
    chrome.js("editor.redo(); 1")
    caret(chrome, 1, 2)  # F9 behind 한자 goes to 한글
    page.key("F9")
    chrome.wait("editor.doc.sections[0].paragraphs[1].items.map(i => i.t ?? '').join('').startsWith('김씨 ')")
    assert chrome.js("!document.getElementById('hanja-dialog')")
    assert para_text(chrome, 1) == "김씨 樂園 音樂"
    assert chrome.js("editor.sel.focus.off === editor.sel.anchor.off")
    select(chrome, 1, 3, 8)
    page.key("F9")
    chrome.wait("editor.doc.sections[0].paragraphs[1].items.map(i => i.t ?? '').join('') === '김씨 낙원 음악'")
    model = save(chrome, page, path, hwp)
    assert [text_of(model, 0), text_of(model, 1)] == ["여자와 남녀의 이유", "김씨 낙원 음악"]
    assert page.errors() == []


@FORMATS
def test_cell_block(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("t.hwp" if hwp else "t.hwpx"), hwp, "표", table=True)
    page = start(chrome, server, path)
    table = chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').c")
    # type into the first cell and change it from the caret there
    chrome.js(f"""(() => {{ const l = '{table}:0'; editor.setSel({{list: l, para: 0, off: 0}}, {{list: l, para: 0, off: 1}});
      editor.insertInline('학교', {{merge: null}}); }})(); 1""")
    page.key("F9")
    dialog(chrome)
    chrome.key("Enter")
    closed(chrome, "hanja-dialog")
    assert page.texts(f"{table}:0") == ["學校"]
    model = save(chrome, page, path, hwp)
    cell = [c for c in kinds(model, "table")][0]["lists"][0]["paragraphs"][0]
    assert "".join(i.get("t", "") for i in cell["items"]) == "學校"
    assert page.errors() == []


@FORMATS
def test_tracked_changes_and_read_only(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("r.hwp" if hwp else "r.hwpx"), hwp, "우리 학교", "理由와 女子")
    page = start(chrome, server, path)
    chrome.js("editor.trackAuthor = '기록'; editor.setRecording(true); 1")
    caret(chrome, 0, 5)
    page.key("F9")
    dialog(chrome)
    chrome.key("Enter")
    closed(chrome, "hanja-dialog")
    names = "editor.doc.sections[0].paragraphs[0].items.map(i => i.t ?? (i.kind === 'marker' ? i.name : '')).join('|')"
    assert chrome.js(names).endswith("deleteBegin|학교|deleteEnd|insertBegin|學校|insertEnd")
    select(chrome, 1, 0, 6)
    run(chrome, "edit.hangul")
    chrome.wait("editor.doc.sections[0].paragraphs[1].items.some(i => i.t === '여자')")
    text = chrome.js("editor.doc.sections[0].paragraphs[1].items.map(i => i.t ?? (i.kind === 'marker' ? i.name[0] : '')).join('')")
    assert text == "d理由di이유i와 d女子di여자i"
    chrome.js("editor.undo(); 1")
    assert para_text(chrome, 1) == "理由와 女子"
    # deleted text is not offered again
    chrome.js("editor.setRecording(false); const p = editor.doc.sections[0].paragraphs[0]; 1")
    chrome.js("editor.readOnly = true; 1")
    chrome.js("window.__t = 0; 1")
    run(chrome, "edit.hangul")
    run(chrome, "edit.hanja")
    chrome.wait("document.querySelectorAll('.toast').length > 0")
    assert chrome.js("!document.getElementById('hanja-dialog')")
    assert para_text(chrome, 1) == "理由와 女子"
    chrome.js("editor.readOnly = false; 1")
    assert page.errors() == []


def test_menus_character_table_and_font(server, chrome, tmp_path):
    start(chrome, server, make(tmp_path / "m.hwpx", False, "漢字 가나"))
    menus = chrome.js("""(async () => { const L = await import('/js/cmd-layout.js');
      return L.MENUS.filter(m => ['편집', '입력'].includes(m.label)).map(m => ['edit.hanja', 'edit.hangul'].every(c => m.items.includes(c))); })()""")
    assert menus == [True, True]
    assert chrome.js("registry.get('edit.hanja').shortcut") == "F9"
    assert chrome.js("registry.get('field.refresh').shortcut") == "Mod+F9"
    # 한자 are drawn with glyphs of their own (not the same box for every character)
    ink = chrome.js("""(async () => { const F = await import('/js/fonts.js'); await document.fonts.ready;
      const cs = editor.doc.charShapes[0];
      const draw = ch => { const c = document.createElement('canvas'); c.width = c.height = 40; const g = c.getContext('2d');
        g.font = `32px ${F.fontStack(cs.faces?.[2] || '함초롬바탕')}`; g.fillText(ch, 2, 32); return c.toDataURL(); };
      return new Set(['漢', '字', '學', '校', '\\uE000'].map(draw)).size; })()""")
    assert ink == 5
    run(chrome, "insert.charmap")
    chrome.wait("!!document.getElementById('cm-grid')")
    chrome.js("""(() => { const s = document.getElementById('cm-cats'); s.value = String([...s.options].findIndex(o => o.text === '자주 쓰는 한자'));
      s.dispatchEvent(new Event('change')); })(); 1""")
    chrome.wait("[...document.querySelectorAll('#cm-grid .cm-ch')].some(b => b.textContent === '韓' && b.title.includes('나라'))")
    press(chrome, "charmap-dialog-cancel")


def test_f9_while_the_last_syllable_is_composing(server, chrome, tmp_path):
    page = start(chrome, server, make(tmp_path / "i.hwpx", False, "학"))
    caret(chrome, 0, 1)
    chrome.js("editor.focus(); 1")
    chrome.call("Input.imeSetComposition", text="교", selectionStart=1, selectionEnd=1)
    page.key("F9")
    dialog(chrome)


@FORMATS
def test_tracked_ruby_form(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("u.hwp" if hwp else "u.hwpx"), hwp, "우리 학교")
    page = start(chrome, server, path)
    chrome.js("editor.trackAuthor = '기록'; editor.setRecording(true); 1")
    caret(chrome, 0, 5)
    page.key("F9")
    dialog(chrome)
    form(chrome, "ruby")
    chrome.key("Enter")
    closed(chrome, "hanja-dialog")
    names = "editor.doc.sections[0].paragraphs[0].items.map(i => i.t ?? (i.kind === 'marker' ? i.name : i.kind)).join('|')"
    assert chrome.js(names).endswith("deleteBegin|학교|deleteEnd|insertBegin|dutmal|insertEnd")
    if not hwp:  # (.hwp asks for the final or the original text first: tests/test_editor_track_e2e.py)
        model = save(chrome, page, path, hwp)
        assert [c["dutmal"]["main"] for c in kinds(model, "dutmal")] == ["學校"]
    chrome.js("editor.rejectChanges('all'); 1")
    assert para_text(chrome, 0) == "우리 학교" and chrome.js("editor.doc.sections[0].paragraphs[0].items.every(i => i.kind !== 'dutmal')")
    assert page.errors() == []
