"""Page setup (F7), section breaks, new numbers, page hiding, hanging indents of numbered paragraphs and the
right-click menu in the browser (headless Chrome); saved files are read back and validated. Skipped when Chrome
is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def name(tmp_path, stem: str, hwp: bool):
    return tmp_path / (stem + (".hwp" if hwp else ".hwpx"))


def read(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def press(chrome, key: str, vk: int, *, alt=False, shift=False, ctrl=False) -> None:
    """A key the shared CDP helper does not know (F7, F10, ContextMenu)."""
    mods = (1 if alt else 0) | (2 if ctrl else 0) | (8 if shift else 0)
    params = {"key": key, "code": key, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk, "modifiers": mods}
    if key == "Enter":  # a button runs on the keypress, which needs the text
        chrome.call("Input.dispatchKeyEvent", **dict(params, type="keyDown", text="\r"))
    else:
        chrome.call("Input.dispatchKeyEvent", **dict(params, type="rawKeyDown"))
    chrome.call("Input.dispatchKeyEvent", **dict(params, type="keyUp"))


def set_field(chrome, selector: str, value: str) -> None:
    chrome.js(f"""(() => {{ const el = document.querySelector('{selector}'); el.value = '{value}';
      el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def caret_at(chrome, list_id: str, para: int, off: int) -> None:
    chrome.js(f"editor.setSel({{list: '{list_id}', para: {para}, off: {off}}}); 1")


def sizes(chrome) -> list[list[int]]:
    return chrome.js("editor.layout.pages.map(p => [p.width, p.height])")


# -- 편집 용지 --------------------------------------------------------------------------------------------------


@FORMATS
def test_f7_dialog_landscape_repaginates_and_saves(server, chrome, tmp_path, hwp):
    path = name(tmp_path, "ps", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    assert sizes(chrome) == [[59528, 84188]]
    press(chrome, "F7", 118)
    chrome.wait("!!document.querySelector('#page-dialog[open]')")
    assert chrome.js("document.querySelector('#ps-paper').value") == "A4"
    assert chrome.js("document.querySelector('#ps-orient').value") == "portrait"
    assert chrome.js("[+document.querySelector('#ps-width').value, +document.querySelector('#ps-height').value]") == [210, 297]

    set_field(chrome, "#ps-orient", "landscape")
    assert chrome.js("[+document.querySelector('#ps-width').value, +document.querySelector('#ps-height').value]") == [297, 210]
    assert chrome.js("document.querySelector('#ps-paper').value") == "A4"

    # margins that leave no room are refused in the dialog, which stays open
    set_field(chrome, "#ps-left", "150")
    set_field(chrome, "#ps-right", "150")
    click(chrome, "#page-dialog-ok")
    assert chrome.js("document.querySelector('#page-dialog-error').textContent").strip() != ""
    assert chrome.js("!!document.querySelector('#page-dialog[open]')")
    assert sizes(chrome) == [[59528, 84188]]
    set_field(chrome, "#ps-left", "20")
    set_field(chrome, "#ps-right", "20")
    set_field(chrome, "#ps-binding", "LEFT_RIGHT")
    set_field(chrome, "#ps-gutter", "5")
    click(chrome, "#page-dialog-ok")
    chrome.wait("!document.querySelector('#page-dialog')")
    assert sizes(chrome) == [[84188, 59528]]  # laid out again at once
    page_def = chrome.js("editor.doc.sections[0].page")
    assert page_def["landscape"] is True and (page_def["width"], page_def["height"]) == (59528, 84188)
    assert page_def["left"] == 5669 and page_def["gutter"] == 1417 and page_def["binding"] == "LEFT_RIGHT"
    body = chrome.js("(async () => { const L = await import('/js/layout.js'); return L.geometry(editor.doc.sections[0]).body; })()")
    assert body["x"] == 5669 + 1417 and body["w"] == 84188 - 2 * 5669 - 1417

    # the page itself got wider
    assert chrome.js("editor.pageEls[0].style.width") == f"{84188 * 96 / 7200:.2f}px"
    page.save()
    got = read(path, hwp)["sections"][0]["page"]
    assert got["landscape"] is True and (got["width"], got["height"]) == (59528, 84188)
    assert (got["left"], got["right"], got["gutter"], got["binding"]) == (5669, 5669, 1417, "LEFT_RIGHT")

    # undo goes back to portrait; the toolbar button opens the same dialog; a custom paper
    page.key("z", mod=True)
    assert sizes(chrome) == [[59528, 84188]]
    click(chrome, "#pg-setup")
    chrome.wait("!!document.querySelector('#page-dialog[open]')")
    set_field(chrome, "#ps-width", "200")
    assert chrome.js("document.querySelector('#ps-paper').value") == "custom"
    set_field(chrome, "#ps-paper", "B5")
    assert chrome.js("[+document.querySelector('#ps-width').value, +document.querySelector('#ps-height').value]") == [182, 257]
    click(chrome, "#page-dialog-ok")
    chrome.wait("!document.querySelector('#page-dialog')")
    assert sizes(chrome) == [[51591, 72850]]
    assert page.errors() == []


def click(chrome, selector: str) -> None:
    chrome.js(f"document.querySelector('{selector}').click(); 1")


# -- 구역 나누기 ------------------------------------------------------------------------------------------------


@FORMATS
def test_section_break_pages_page_setup_per_section_and_save(server, chrome, tmp_path, hwp):
    path = name(tmp_path, "sb", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    caret_at(chrome, "s0", 1, 0)
    chrome.key("Enter", alt=True, shift=True)
    assert chrome.js("editor.doc.sections.length") == 2
    assert chrome.js("editor.sel.focus.list") == "s1" and chrome.js("editor.sel.focus.para") == 0
    assert page.texts("s0")[:1] == ["첫 문단"] and page.texts("s1")[0] == "둘째 문단"
    assert chrome.js("editor.layout.pages.map(p => p.si)") == [0, 1]  # the new section starts a new page
    assert chrome.js("editor.doc.sections[1].pageStart") == 0

    # page setup of the new section only: landscape
    press(chrome, "F7", 118)
    chrome.wait("!!document.querySelector('#page-dialog[open]')")
    set_field(chrome, "#ps-orient", "landscape")
    click(chrome, "#page-dialog-ok")
    chrome.wait("!document.querySelector('#page-dialog')")
    assert sizes(chrome) == [[59528, 84188], [84188, 59528]]
    page.save()
    out = read(path, hwp)
    assert [s["page"]["landscape"] for s in out["sections"]] == [False, True]
    assert ["".join(i.get("t", "") for i in p["items"]) for p in out["sections"][1]["paragraphs"]][0] == "둘째 문단"

    # undo takes the section break away again, redo brings it back
    page.key("z", mod=True)
    page.key("z", mod=True)
    assert chrome.js("editor.doc.sections.length") == 1 and sizes(chrome) == [[59528, 84188]]
    page.key("z", mod=True, shift=True)
    page.key("z", mod=True, shift=True)
    assert chrome.js("editor.doc.sections.length") == 2

    # the saved new section is known by its key: break again inside it, edit, save a second time
    caret_at(chrome, "s1", 1, 0)
    click(chrome, "#pg-section")
    assert chrome.js("editor.doc.sections.length") == 3
    chrome.type("!")
    page.save()
    out = read(path, hwp)
    assert len(out["sections"]) == 3
    assert [s["page"]["landscape"] for s in out["sections"]] == [False, True, True]
    assert "".join(i.get("t", "") for i in out["sections"][2]["paragraphs"][0]["items"]).startswith("!")
    assert page.errors() == []


def test_section_break_is_not_possible_in_a_table_cell(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "cell.hwpx"))
    cell = [c for c in page.cells()][0]["list"]
    chrome.js(f"editor.setSel(editor.firstPos('{cell}')); 1")
    assert chrome.js("document.querySelector('#pg-section').disabled")
    assert chrome.js("editor.breakSection()") is False
    assert chrome.js("editor.doc.sections.length") == 1


# -- 새 번호로 시작 / 감추기 ------------------------------------------------------------------------------------


def three_pages(page: Page, chrome) -> None:
    for para in (1, 2):
        caret_at(chrome, "s0", para, 0)
        page.key("Enter", mod=True)
    assert chrome.js("editor.layout.pages.length") >= 3


@FORMATS
def test_new_number_restarts_page_numbers_and_hiding_leaves_things_out(server, chrome, tmp_path, hwp):
    path = name(tmp_path, "nn", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    chrome.js("editor.setPageNumber({pos: 'BOTTOM_CENTER', format: 'DIGIT', sideChar: ''}); 1")
    three_pages(page, chrome)
    assert chrome.js("editor.layout.pages.map(p => p.number).slice(0, 3)") == [1, 2, 3]

    # 새 번호로 시작 at the top of page 2: its numbers are 10, 11, ...
    second = chrome.js("(() => { const r = editor.layout.pages[1].items.find(e => e.k === 'line'); return r.pi; })()")
    caret_at(chrome, "s0", second, 0)
    click(chrome, "#pg-newnum")
    chrome.wait("!!document.querySelector('#newnum-dialog[open]')")
    assert chrome.js("document.querySelector('#nn-type').value") == "PAGE"
    set_field(chrome, "#nn-number", "10")
    click(chrome, "#newnum-dialog-ok")
    chrome.wait("!document.querySelector('#newnum-dialog')")
    assert chrome.js("editor.layout.pages.map(p => p.number).slice(0, 3)") == [1, 10, 11]
    texts = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return editor.layout.pages.slice(0, 3).map(p => L.flatten(p, editor.env).filter(e => e.k === 'text').map(e => e.text)); })()""")
    assert texts == [["1"], ["10"], ["11"]]

    # 감추기 on page 3: the page number is left out there only
    third = chrome.js("(() => { const r = editor.layout.pages[2].items.find(e => e.k === 'line'); return r.pi; })()")
    caret_at(chrome, "s0", third, 0)
    click(chrome, "#pg-hide")
    chrome.wait("!!document.querySelector('#hide-dialog[open]')")
    click(chrome, "#hide-dialog-ok")  # nothing chosen: refused, stays open
    assert chrome.js("document.querySelector('#hide-dialog-error').textContent").strip() != ""
    click(chrome, "#hide-pageNum")
    click(chrome, "#hide-border")
    click(chrome, "#hide-dialog-ok")
    chrome.wait("!document.querySelector('#hide-dialog')")
    texts = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return editor.layout.pages.slice(0, 3).map(p => L.flatten(p, editor.env).filter(e => e.k === 'text').map(e => e.text)); })()""")
    assert texts == [["1"], ["10"], []]
    assert chrome.js("editor.layout.pages[2].hide") == {"pageNum": True, "border": True}

    page.save()
    out = read(path, hwp)
    items = [it for p in out["sections"][0]["paragraphs"] for it in p["items"] if "t" not in it]
    assert [(i["numType"], i["number"]) for i in items if i["kind"] == "newNum"] == [("PAGE", 10)]
    assert [i["hide"]["pageNum"] for i in items if i["kind"] == "pageHiding"] == [True]

    # a changed 새 번호 replaces the old one; 지우기 removes it; undo/redo work
    caret_at(chrome, "s0", second, 0)
    click(chrome, "#pg-newnum")
    chrome.wait("!!document.querySelector('#newnum-dialog[open]')")
    assert chrome.js("document.querySelector('#nn-number').value") == "10"
    click(chrome, "#nn-remove")
    chrome.wait("!document.querySelector('#newnum-dialog')")
    assert chrome.js("editor.layout.pages.map(p => p.number).slice(0, 3)") == [1, 2, 3]
    page.key("z", mod=True)
    assert chrome.js("editor.layout.pages.map(p => p.number).slice(0, 3)") == [1, 10, 11]
    assert page.errors() == []


def test_new_number_of_footnotes_restarts_the_note_numbers(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "fn.hwpx"))
    for para in (0, 1):
        chrome.js(f"editor.setSel({{list: 's0', para: {para}, off: 2}}); editor.insertNote('footnote'); 1")
    notes = ("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'footnote')"
             ".map(i => editor.env.labels.get(i.c))")
    assert chrome.js(notes) == ["1)", "2)"]
    caret_at(chrome, "s0", 1, 0)
    chrome.js("editor.insertNewNumber('FOOTNOTE', 5); 1")
    assert chrome.js(notes) == ["1)", "5)"]


# -- 자동 내어쓰기 ----------------------------------------------------------------------------------------------


def numbered_long_paragraph(chrome, page: Page) -> int:
    caret_at(chrome, "s0", 0, 0)
    chrome.js("(async () => { const Lists = await import('/js/lists.js'); Lists.toggleNumber(editor); })(); 1")
    caret_at(chrome, "s0", 0, 3)
    chrome.type(" 아주 긴 문장입니다 " * 12)
    return 0


def line_geometry(chrome, para: int) -> list[dict]:
    return chrome.js(f"""(() => {{
      const out = [];
      for (const pg of editor.layout.pages) for (const e of pg.items) if (e.k === 'line' && e.list === 's0' && e.pi === {para}) {{
        const line = e.L.lines[e.li];
        const first = line.boxes.find(b => b.type === 'ch');
        out.push({{x0: line.x0, prefix: line.prefix ? line.prefix.w : 0, first: first ? first.x : null, left: e.L.ps.left,
                  indent: e.L.ps.indent}});
      }}
      return out; }})()""")


def test_numbered_paragraph_wraps_under_the_text_not_the_number(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "hang.hwpx"))
    numbered_long_paragraph(chrome, page)
    lines = line_geometry(chrome, 0)
    assert len(lines) >= 3 and lines[0]["prefix"] > 0
    text_start = lines[0]["first"]
    assert text_start == pytest.approx(lines[0]["x0"] + lines[0]["prefix"])
    for ln in lines[1:]:
        assert ln["prefix"] == 0 and ln["first"] == pytest.approx(text_start, abs=0.5)  # aligned with the text
    # without autoIndent the wrapped lines go back to the paragraph's margin
    chrome.js("""(() => { const id = editor.env.ps(editor.doc.sections[0].paragraphs[0].ps).heading.id;
      const num = editor.doc.numberings[id]; for (const l of num.levels) l.autoIndent = false;
      editor.update(); })(); 1""")
    lines = line_geometry(chrome, 0)
    assert all(ln["first"] == pytest.approx(lines[0]["left"], abs=0.5) for ln in lines[1:])
    assert page.errors() == []


# -- right-click menu -------------------------------------------------------------------------------------------


def contextmenu(chrome, x: float, y: float) -> None:
    chrome.js(f"""(() => {{ const t = document.elementFromPoint({x}, {y}) || editor.scroller;
      t.dispatchEvent(new MouseEvent('contextmenu', {{bubbles: true, cancelable: true, clientX: {x}, clientY: {y}, button: 2}})); }})(); 1""")
    chrome.wait("!!document.querySelector('#ctxmenu')")


def menu_ids(chrome, enabled_only=False) -> list[str]:
    sel = "button:not(:disabled)" if enabled_only else "button"
    return chrome.js(f"[...document.querySelectorAll('#ctxmenu {sel}')].map(b => b.dataset.id)")


def pick(chrome, item: str) -> None:
    chrome.js(f"document.querySelector('#ctxmenu [data-id=\"{item}\"]').click(); 1")


def test_context_menu_clipboard_dialogs_close_and_keyboard(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "ctx.hwpx"))
    x, y = page.line_point("s0", 1)
    page.click(x, y)
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}, {list: 's0', para: 1, off: 3}); 1")  # "둘째 "
    contextmenu(chrome, x, y)
    ids = menu_ids(chrome)
    assert ids[:5] == ["cut", "copy", "paste", "char", "para"] and "page" in ids and "section" in ids
    assert "row-below" not in ids and "object" not in ids and "furniture-del" not in ids
    assert chrome.js("editor.sel.anchor.off === 0 && editor.sel.focus.off === 3")  # a right click inside keeps the selection

    pick(chrome, "copy")
    chrome.wait("!document.querySelector('#ctxmenu') && !!editor.localClip")
    assert chrome.js("editor.localClip['text/plain']") == "둘째 "
    assert page.texts()[1] == "둘째 문단"
    chrome.js("editor.setSel({list: 's0', para: 3, off: 0}); 1")
    x2, y2 = page.line_point("s0", 3)
    contextmenu(chrome, x2, y2)
    assert "cut" not in menu_ids(chrome, enabled_only=True) and "paste" in menu_ids(chrome, enabled_only=True)
    pick(chrome, "paste")
    chrome.wait("editor.doc.sections[0].paragraphs[3].items.map(i => i.t || '').join('') === '둘째 끝'")
    # cut removes the selection
    chrome.js("editor.setSel({list: 's0', para: 3, off: 0}, {list: 's0', para: 3, off: 3}); 1")
    contextmenu(chrome, x2, y2)
    pick(chrome, "cut")
    chrome.wait("editor.doc.sections[0].paragraphs[3].items.map(i => i.t || '').join('') === '끝'")
    assert chrome.js("editor.localClip['text/plain']") == "둘째 "

    # 글자 모양 opens the dialog; Esc and an outside click close the menu
    contextmenu(chrome, x, y)
    pick(chrome, "char")
    chrome.wait("!!document.querySelector('#char-dialog[open]')")
    chrome.js("document.querySelector('#char-dialog-cancel').click(); 1")
    chrome.wait("!document.querySelector('#char-dialog')")  # its close event (async) gives focus back to the editor
    contextmenu(chrome, x, y)
    chrome.wait("!!document.activeElement.closest('#ctxmenu')")
    press(chrome, "Escape", 27)
    assert chrome.js("!document.querySelector('#ctxmenu')")
    contextmenu(chrome, x, y)
    chrome.click(5, 5)
    chrome.wait("!document.querySelector('#ctxmenu')")

    # the keyboard: Shift+F10 opens it at the caret, arrows move, Enter runs 문단 모양
    caret_at(chrome, "s0", 1, 1)
    chrome.js("editor.focus(); 1")
    press(chrome, "F10", 121, shift=True)
    chrome.wait("!!document.querySelector('#ctxmenu')")
    chrome.wait("document.activeElement.closest('#ctxmenu') !== null")  # focus moves in after the menu opens
    first = chrome.js("document.activeElement.dataset.id")
    press(chrome, "ArrowDown", 40)
    assert chrome.js("document.activeElement.dataset.id") != first
    chrome.js("document.querySelector('#ctxmenu [data-id=\"para\"]').focus(); 1")
    press(chrome, "Enter", 13)
    chrome.wait("!!document.querySelector('#para-dialog[open]')")
    chrome.js("document.querySelector('#para-dialog-cancel').click(); 1")
    assert chrome.js("!document.querySelector('#ctxmenu')")
    assert page.errors() == []


def test_context_menu_in_a_table_object_hook_and_header(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "ctx2.hwpx"))
    cells = page.cells()
    chrome.js(f"editor.setSel(editor.firstPos('{cells[0]['list']}')); 1")
    contextmenu(chrome, cells[0]["x"], cells[0]["y"])
    ids = menu_ids(chrome)
    for want in ("row-above", "row-below", "col-left", "col-right", "row-del", "col-del", "merge", "split", "table-del"):
        assert want in ids
    assert "merge" not in menu_ids(chrome, enabled_only=True) and "split" in menu_ids(chrome, enabled_only=True)
    rows = chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').rows")
    pick(chrome, "row-below")
    chrome.wait("!document.querySelector('#ctxmenu')")
    assert chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').rows") == rows + 1
    # cell block: merge is possible
    chrome.js("editor.cycleCellSel(); editor.cycleCellSel(); 1")
    contextmenu(chrome, cells[0]["x"], cells[0]["y"])
    assert "merge" in menu_ids(chrome, enabled_only=True)
    pick(chrome, "merge")
    chrome.wait("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').lists.some(c => c.rowSpan > 1 || c.colSpan > 1)")
    chrome.js("editor.undo(); editor.undo(); 1")

    # 개체 속성: only offered when a hook exists and an object is selected
    chrome.js("editor.setSel(editor.firstPos('s0')); 1")
    x, y = page.line_point("s0", 0)
    assert chrome.js("typeof editor.onObjectProperties") == "function"  # objects.js opens its dialog
    chrome.js("window.objectCalls = 0; editor.onObjectProperties = () => { window.objectCalls += 1; }; editor.selectedObject = () => ({ item: {} }); 1")
    contextmenu(chrome, x, y)
    assert "object" in menu_ids(chrome)
    pick(chrome, "object")
    assert chrome.js("window.objectCalls") == 1
    chrome.js("delete editor.selectedObject; delete editor.onObjectProperties; 1")

    # 머리말/꼬리말 지우기 inside a header
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.insertHeaderFooter('header', 'BOTH'); 1")
    chrome.type("머리")
    assert chrome.js("!!editor.furnitureAround()")
    cx = chrome.js("editor.caretEl.getBoundingClientRect().left")
    cy = chrome.js("editor.caretEl.getBoundingClientRect().top + 4")
    contextmenu(chrome, cx, cy)
    assert "furniture-del" in menu_ids(chrome)
    pick(chrome, "furniture-del")
    chrome.wait("!document.querySelector('#ctxmenu')")
    assert chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'header').length") == 0
    assert page.errors() == []
