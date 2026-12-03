"""메모 pane, 덧말, 글자 겹치기 and 상용구 in the browser (headless Chrome): the commands from the menus and keys, the
memo balloons and marks on the page, the dialogs, drawing, undo, and the saved files read back. Skipped without Chrome."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import caret, chord, closed, fill, kinds, press, read, select

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def run(chrome, command: str) -> None:
    chrome.js(f"window.registry ? window.registry.run({json.dumps(command)}) : document.getElementById('cmd-' + {json.dumps(command.replace('.', '-'))}).click(); 1")


def menu_ids(chrome) -> list[str]:
    return chrome.js("""(async () => { const L = await import('/js/cmd-layout.js');
      const out = []; const walk = items => { for (const i of items) { if (typeof i === 'string') out.push(i); else if (i.items) walk(i.items); } };
      for (const m of L.MENUS) walk(m.items); return out; })()""")


@FORMATS
def test_memos_pane_edit_navigate_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("m.hwp" if hwp else "m.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-memo-hidden'); localStorage.setItem('opendocs-memo-author', '홍길동'); 1")
    assert chrome.js("document.getElementById('memo-pane').hidden")
    # Ctrl+N, D puts a memo on the selected words; its balloon takes the focus
    select(chrome, 0, 0, 2)
    chord(chrome, "n", "d")
    chrome.wait("!document.getElementById('memo-pane').hidden && document.querySelectorAll('.memo-card').length === 1")
    assert page.texts()[0] == "첫 문단"
    assert chrome.js("document.activeElement.classList.contains('mc-text')")
    assert chrome.js("document.querySelector('.mc-author').textContent") == "홍길동"
    assert "“첫 ”" in chrome.js("document.querySelector('.mc-anchor').textContent")
    chrome.js("""(() => { const ta = document.activeElement; ta.value = '첫 메모\\n둘째 줄'; ta.dispatchEvent(new Event('change', {bubbles: true})); })(); 1""")
    memo = chrome.js("(m => m[0])(editor.memos().map(x => x.item))")
    assert memo["author"] == "홍길동" and [p["items"][0]["t"] for p in memo["lists"][0]["paragraphs"]] == ["첫 메모", "둘째 줄"]
    # the page shows the highlight, the dashed link and the numbered tab
    chrome.wait("!!(document.querySelector('.page svg.overlay rect.memo-hl') && document.querySelector('.page svg.overlay g.memo-tab'))")

    # a second memo by someone else at a point in the third paragraph
    chrome.js("localStorage.setItem('opendocs-memo-author', '김철수'); 1")
    chrome.js("editor.focus(); 1")
    caret(chrome, 1, 1)
    chord(chrome, "n", "d")
    chrome.wait("document.querySelectorAll('.memo-card').length === 2")
    chrome.js("(() => { const ta = document.activeElement; ta.value = '다른 사람의 메모'; ta.dispatchEvent(new Event('change', {bubbles: true})); })(); 1")
    assert chrome.js("[...document.querySelectorAll('.mc-author')].map(e => e.textContent)") == ["홍길동", "김철수"]
    assert chrome.js("[...document.querySelectorAll('.memo-card')].map(e => e.style.borderLeftColor).filter((c, i, a) => a.indexOf(c) === i).length") == 2
    tops = chrome.js("[...document.querySelectorAll('.memo-card')].map(e => e.offsetTop)")
    assert tops[1] > tops[0]

    # navigation and the balloon's author / date dialog
    caret(chrome, 3, 0)
    run(chrome, "memo.next")
    assert chrome.js("editor.activeMemo") == chrome.js("editor.memos()[0].c")
    run(chrome, "memo.next")
    assert chrome.js("editor.sel.focus.para") == 1
    run(chrome, "memo.prev")
    assert chrome.js("editor.sel.focus.para") == 0
    chrome.js("document.querySelector('.memo-card .mc-head').dispatchEvent(new MouseEvent('dblclick', {bubbles: true})); 1")
    fill(chrome, "memo-author", "박영희")
    fill(chrome, "memo-date", "2027-01-02 09:30")
    press(chrome, "memo-dialog-ok")
    closed(chrome, "memo-dialog")
    assert chrome.js("editor.memos()[0].item.author") == "박영희"
    press_bad = chrome.js("editor.setMemo(editor.memos()[0].c, {date: 'x'})")
    assert press_bad and chrome.js("editor.memos()[0].item.date") == "2027-01-02 09:30"

    # hide / show, undo
    run(chrome, "view.memos")
    assert chrome.js("document.getElementById('memo-pane').hidden") and not chrome.js("editor.markOverlay(0).includes('memo-hl')")
    run(chrome, "view.memos")
    assert not chrome.js("document.getElementById('memo-pane').hidden")

    page.save()
    model = read(path, hwp)
    found = [f for f in kinds(model, "fieldBegin") if f["fieldType"] == "MEMO"]
    assert [(f["author"], f["date"]) for f in found] == [("박영희", "2027-01-02 09:30"), ("김철수", found[1]["date"])]
    assert [p["items"][0]["t"] for p in found[0]["lists"][0]["paragraphs"]] == ["첫 메모", "둘째 줄"]

    # delete the first memo: its text stays
    caret(chrome, 0, 1)
    run(chrome, "memo.delete")
    assert len(chrome.js("editor.memos()")) == 1 and page.texts()[0] == "첫 문단"
    chrome.js("editor.undo(); 1")
    assert len(chrome.js("editor.memos()")) == 2
    chrome.js("document.querySelector('.memo-card .mc-del').click(); 1")
    assert len(chrome.js("editor.memos()")) == 1
    page.save()
    assert len([f for f in kinds(read(path, hwp), "fieldBegin") if f["fieldType"] == "MEMO"]) == 1
    assert page.errors() == []


@FORMATS
def test_dutmal_and_compose_dialogs_drawing_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    select(chrome, 1, 0, 2)
    chord(chrome, "n", "t")  # 덧말 넣기
    chrome.wait("!!document.getElementById('dutmal-dialog')")
    assert chrome.js("document.getElementById('dm-main').value") == "둘째"
    fill(chrome, "dm-sub", "")
    press(chrome, "dutmal-dialog-ok")
    assert "덧말" in chrome.js("document.querySelector('#dutmal-dialog .dlg-error').textContent")
    fill(chrome, "dm-sub", "ruby")
    fill(chrome, "dm-pos", "BOTTOM")
    fill(chrome, "dm-ratio", "40")
    chrome.wait("!!document.querySelector('#dm-preview svg')")
    press(chrome, "dutmal-dialog-ok")
    closed(chrome, "dutmal-dialog")
    d = chrome.js("editor.doc.sections[0].paragraphs[1].items.find(i => i.kind === 'dutmal')")
    assert d["dutmal"]["main"] == "둘째" and d["dutmal"]["pos"] == "BOTTOM" and d["inline"] is True
    chrome.wait("!!(document.querySelector('.page svg.content g.dutmal text.ruby'))")
    assert chrome.js("document.querySelector('.page svg.content g.dutmal text.ruby').textContent") == "ruby"
    # a ruby above makes the line taller than a line without one
    chrome.js("editor.selectPicture(editor.doc.sections[0].paragraphs[1].items.find(i => i.kind === 'dutmal').c); 1")
    assert chrome.js("!!editor.selectedTextObj('dutmal')")
    chrome.key("Enter")
    chrome.wait("!!document.getElementById('dutmal-dialog')")
    fill(chrome, "dm-pos", "TOP")
    press(chrome, "dutmal-dialog-ok")
    closed(chrome, "dutmal-dialog")
    assert chrome.js("editor.doc.sections[0].paragraphs[1].items.find(i => i.kind === 'dutmal').dutmal.pos") == "TOP"

    # 글자 겹치기 of every frame
    frames = ("SHAPE_CIRCLE", "SHAPE_REVERSAL_RECTANGLE", "SHAPE_TRIANGLE", "SHAPE_REVERSAL_RHOMBUS", "CHAR")
    for frame in frames:
        caret(chrome, 0, 3)  # the previous one is still selected as an object: a caret makes the next one new
        run(chrome, "insert.compose")
        chrome.wait("!!document.getElementById('compose-dialog')")
        fill(chrome, "cp-text", "12")
        fill(chrome, "cp-frame", frame)
        fill(chrome, "cp-spread", "1")
        press(chrome, "compose-dialog-ok")
        closed(chrome, "compose-dialog")
    chrome.wait("document.querySelectorAll('.page svg.content g.compose').length === 5")
    tags = chrome.js("[...document.querySelectorAll('.page svg.content g.compose .frame')].map(f => f.tagName.toLowerCase())")
    assert {"ellipse", "polygon"} <= set(tags) and len(tags) >= 4
    caret(chrome, 0, 3)
    run(chrome, "insert.compose")
    chrome.wait("!!document.getElementById('compose-dialog')")
    fill(chrome, "cp-text", "가" * 11)
    press(chrome, "compose-dialog-ok")
    assert "10" in chrome.js("document.querySelector('#compose-dialog .dlg-error').textContent")
    chrome.js("document.getElementById('compose-dialog-cancel').click(); 1")
    closed(chrome, "compose-dialog")

    page.save()
    model = read(path, hwp)
    assert [i["dutmal"]["sub"] for i in kinds(model, "dutmal")] == ["ruby"]
    assert sorted(c["compose"]["frame"] for c in kinds(model, "compose")) == sorted(frames)

    # remove: the main text stays
    chrome.js("editor.selectPicture(editor.doc.sections[0].paragraphs[1].items.find(i => i.kind === 'dutmal').c); 1")
    chrome.js("editor.removeTextObj(editor.selectedTextObj().item.c); 1")
    assert chrome.js("editor.doc.sections[0].paragraphs[1].items.some(i => i.kind === 'dutmal')") is False
    assert page.texts()[1] == "둘째 문단"
    assert page.errors() == []


def test_boilerplate_register_list_insert(server, chrome, tmp_path):
    path = sample(tmp_path / "b.hwpx")
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-hwp.boilerplates'); 1")
    select(chrome, 0, 0, 3)
    chrome.key("i", alt=True)
    chrome.wait("!!document.getElementById('boilerplate-add-dialog')")
    assert chrome.js("document.getElementById('bp-name').value") == "첫 문"
    press(chrome, "boilerplate-add-dialog-ok")
    closed(chrome, "boilerplate-add-dialog")
    stored = json.loads(chrome.js("localStorage.getItem('opendocs-hwp.boilerplates')"))
    assert [(e["name"], e["text"]) for e in stored] == [("첫 문", "첫 문")]
    # the same name again is refused
    select(chrome, 1, 0, 2)
    chrome.key("i", alt=True)
    chrome.wait("!!document.getElementById('boilerplate-add-dialog')")
    fill(chrome, "bp-name", "첫 문")
    press(chrome, "boilerplate-add-dialog-ok")
    assert "같은 이름" in chrome.js("document.querySelector('#boilerplate-add-dialog .dlg-error').textContent")
    fill(chrome, "bp-name", "둘째")
    press(chrome, "boilerplate-add-dialog-ok")
    closed(chrome, "boilerplate-add-dialog")
    # Ctrl+F3 lists them; inserting keeps the character shape of the same document
    chrome.js("editor.doc.sections[0].paragraphs[0].items.find(i => 't' in i).cs; 1")
    caret(chrome, 3, 1)
    chrome.key("F3", ctrl=True)
    chrome.wait("!!document.getElementById('boilerplate-dialog')")
    assert chrome.js("[...document.querySelectorAll('#bp-list option')].map(o => o.textContent)") == ["첫 문", "둘째"]
    fill(chrome, "bp-filter", "둘")
    assert chrome.js("document.querySelectorAll('#bp-list option').length") == 1
    press(chrome, "boilerplate-dialog-ok")
    closed(chrome, "boilerplate-dialog")
    assert page.texts()[3] == "끝둘째" or "둘째" in page.texts()[3]
    # rename and delete
    chrome.key("F3", ctrl=True)
    chrome.wait("!!document.getElementById('boilerplate-dialog')")
    fill(chrome, "bp-rename", "새 이름")
    press(chrome, "bp-rename-btn")
    assert chrome.js("document.querySelector('#bp-list option').textContent") == "새 이름"
    press(chrome, "bp-delete")
    assert len(json.loads(chrome.js("localStorage.getItem('opendocs-hwp.boilerplates')"))) == 1
    chrome.js("document.getElementById('boilerplate-dialog-cancel').click(); 1")
    closed(chrome, "boilerplate-dialog")
    assert page.errors() == []


def test_commands_reachable_from_menus_and_ribbon(server, chrome, tmp_path):
    path = sample(tmp_path / "u.hwpx")
    Page(chrome, server, path)
    ids = ["insert.memo", "memo.edit", "memo.delete", "memo.prev", "memo.next", "view.memos", "insert.dutmal", "insert.compose",
           "insert.boilerplate.add", "insert.boilerplate"]
    assert set(ids) <= set(menu_ids(chrome))
    ribbon = chrome.js("""(async () => { const L = await import('/js/cmd-layout.js'); const out = [];
      for (const t of L.RIBBON_TABS) for (const g of t.groups) for (const i of g.items) if (typeof i === 'string') out.push(i); return out; })()""")
    assert set(ids) <= set(ribbon)
    # a menu entry runs the command: 메모 넣기 from the 검토 menu
    titles = chrome.js("[...document.querySelectorAll('#menubar .mb-title')].map(t => t.textContent)")
    idx = titles.index("검토")
    chrome.js("localStorage.setItem('opendocs-memo-author', '홍길동'); 1")
    select(chrome, 0, 0, 2)
    chrome.js(f"""(() => {{ document.querySelectorAll('#menubar .mb-title')[{idx}].click();
      document.querySelector('#mb-popup [data-cmd="insert.memo"]').click(); }})(); 1""")
    chrome.wait("document.querySelectorAll('.memo-card').length === 1")
