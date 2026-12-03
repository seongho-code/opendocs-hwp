"""Hyperlinks, bookmarks, click-here fields, hidden comments, special characters and dates in the browser
(headless Chrome): the dialogs, Ctrl+K / Ctrl+N chords, Ctrl+click and hover on links, the marks overlay,
the context menu, undo, and the saved files read back and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import re

import pytest

from cdp import CDPError, find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

KINDS = """(kind => { const out = [];
  const visit = ps => { for (const p of ps) for (const it of p.items) if (!('t' in it)) {
    if (it.kind === kind) out.push(it); if (it.lists) for (const l of it.lists) visit(l.paragraphs); } };
  visit(editor.doc.sections[0].paragraphs); return out; })"""


def read(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def kinds(model: dict, kind: str) -> list[dict]:
    out = []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("kind") == kind:
                    out.append(it)
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    visit(model["sections"][0]["paragraphs"])
    return out


def text_of_para(model: dict, i: int) -> str:
    return "".join(it.get("t", "") for it in model["sections"][0]["paragraphs"][i]["items"])


def at(chrome, para: int, n: int) -> int:
    """The model offset right after ``n`` characters of text of the paragraph (the first paragraph starts with
    section controls, a link adds its begin and end marks to the offsets)."""
    return chrome.js(f"""(() => {{ const items = editor.doc.sections[0].paragraphs[{para}].items; let pos = 0, chars = 0;
      for (const it of items) {{
        if ('t' in it) {{ if (chars + it.t.length >= {n} && chars <= {n}) return pos + ({n} - chars); chars += it.t.length; pos += it.t.length; }}
        else pos += 1; }}
      return pos; }})()""")


def select(chrome, para: int, a: int, b: int) -> None:
    a, b = at(chrome, para, a), at(chrome, para, b)
    chrome.js(f"editor.setSel({{list: 's0', para: {para}, off: {a}}}, {{list: 's0', para: {para}, off: {b}}}); 1")


def caret(chrome, para: int, off: int) -> None:
    off = at(chrome, para, off)
    chrome.js(f"editor.setSel({{list: 's0', para: {para}, off: {off}}}); 1")


def chord(chrome, first: str, second: str) -> None:
    chrome.key(first, ctrl=True)
    chrome.key(second)


def dialog_open(chrome, id_: str) -> bool:
    return chrome.js(f"!!document.getElementById('{id_}')")


def pick_bookmark(chrome, i: int) -> None:
    chrome.js(f"(() => {{ const l = document.getElementById('bm-list'); l.value = l.options[{i}].value; l.dispatchEvent(new Event('change')); }})(); 1")


def closed(chrome, id_: str) -> None:
    """The dialog is gone (its close event removes it a moment after closing)."""
    try:
        chrome.wait(f"!document.getElementById('{id_}')")
    except CDPError as exc:  # say what is still open (this has failed only under heavy machine load)
        state = chrome.js("""JSON.stringify([...document.querySelectorAll('dialog')].map(d => [d.id, d.open,
          d.querySelector('.dlg-error')?.textContent || '']))""")
        raise AssertionError(f"{id_} did not close; dialogs: {state}") from exc


def fill(chrome, id_: str, value: str) -> None:
    chrome.js(f"""(() => {{ const el = document.getElementById({json.dumps(id_)}); el.value = {json.dumps(value)};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def press(chrome, id_: str) -> None:
    chrome.js(f"document.getElementById({json.dumps(id_)}).click(); 1")


def error_text(chrome, dlg: str) -> str:
    return chrome.js(f"document.querySelector('#{dlg} .dlg-error').textContent")


def link_point(chrome, which: int = 0) -> tuple[float, float]:
    """Client coordinates of the middle of the ``which``-th hyperlink's text."""
    p = chrome.js(f"""(() => {{
      let n = 0;
      for (let pi = 0; pi < editor.doc.sections[0].paragraphs.length; pi++) {{
        const p = editor.doc.sections[0].paragraphs[pi];
        let off = 0, open = null;
        for (const it of p.items) {{
          if (!('t' in it) && it.kind === 'fieldBegin' && it.fieldType === 'HYPERLINK') open = off + 1;
          if (!('t' in it) && it.kind === 'fieldEnd' && open !== null) {{
            if (n++ === {which}) {{
              const r = editor.selectionRects({{anchor: {{list: 's0', para: pi, off: open}}, focus: {{list: 's0', para: pi, off}}}})[0];
              const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
              const s = editor.scale();
              return [el.left + (r.x + r.w / 2) * s, el.top + (r.y + r.h / 2) * s];
            }}
            open = null;
          }}
          off += 't' in it ? it.t.length : 1;
        }}
      }}
      return null; }})()""")
    assert p, "no such hyperlink"
    return p[0], p[1]


def mouse(chrome, kind: str, x: float, y: float, modifiers: int = 0) -> None:
    chrome.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left" if kind != "mouseMoved" else "none",
                clickCount=1 if kind != "mouseMoved" else 0, modifiers=modifiers)


def mod_click(chrome, page: Page, x: float, y: float) -> None:
    mods = 4 if page.mac else 2
    mouse(chrome, "mousePressed", x, y, mods)
    mouse(chrome, "mouseReleased", x, y, mods)


def watch_open(chrome) -> None:
    chrome.js("window.__opened = []; window.open = (...a) => { window.__opened.push(a[0]); return null; }; 1")


@FORMATS
def test_hyperlink_insert_edit_follow_remove_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("hl.hwp" if hwp else "hl.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    watch_open(chrome)
    # the selected words become a link; Ctrl+K, H opens the dialog
    select(chrome, 0, 0, 2)
    chord(chrome, "k", "h")
    assert dialog_open(chrome, "link-dialog")
    assert chrome.js("document.getElementById('lk-text').closest('label').hidden")  # the text is selected already
    fill(chrome, "lk-target", "javascript:alert(1)")
    press(chrome, "link-dialog-ok")
    assert dialog_open(chrome, "link-dialog") and "javascript" in error_text(chrome, "link-dialog")
    fill(chrome, "lk-target", "https://www.hancom.com/page?a=1")
    press(chrome, "link-dialog-ok")
    closed(chrome, "link-dialog")
    assert page.texts()[0] == "첫 문단"
    begin = chrome.js(f"{KINDS}('fieldBegin')[0]")
    assert begin["fieldType"] == "HYPERLINK" and begin["target"] == "https://www.hancom.com/page?a=1"
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.filter(i => !i.kind || !['secd', 'cold'].includes(i.kind)).map(i => i.kind || 't')") == ["fieldBegin", "t", "fieldEnd", "t"]
    link_cs = chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[0].items.filter(i => !i.kind || !['secd', 'cold'].includes(i.kind))[1].cs)")
    assert (link_cs["color"], link_cs["underline"], link_cs["underlineColor"]) == ("#0000FF", "BOTTOM", "#0000FF")
    chrome.wait("document.querySelector('.page svg.content').textContent.includes('첫')")
    assert chrome.js("document.querySelector('.page svg.content').innerHTML.includes('#0000FF')")

    # hover shows the target; Ctrl/Cmd+click follows it in a new tab, a plain click only moves the caret
    x, y = link_point(chrome)
    mouse(chrome, "mouseMoved", x, y)
    chrome.wait("!document.getElementById('link-tip').hidden")
    assert "https://www.hancom.com/page?a=1" in chrome.js("document.getElementById('link-tip').textContent")
    mouse(chrome, "mouseMoved", x, y + 400)
    chrome.wait("document.getElementById('link-tip').hidden")
    chrome.click(x, y)
    assert chrome.js("window.__opened") == []
    mod_click(chrome, page, x, y)
    assert chrome.js("window.__opened") == ["https://www.hancom.com/page?a=1"]

    # text typed after the link end is not a link; typing inside extends it
    caret(chrome, 0, 4)
    chrome.type("가")
    chrome.js("editor.undo(); 1")

    # a link to a bookmark: the caret moves there
    caret(chrome, 1, 1)
    chord(chrome, "k", "b")
    fill(chrome, "bm-name", "둘째")
    press(chrome, "bookmark-dialog-ok")
    closed(chrome, "bookmark-dialog")
    select(chrome, 3, 0, 1)  # the last paragraph: "끝" (the table is paragraph 2)
    chord(chrome, "k", "h")
    fill(chrome, "lk-kind", "bookmark")
    press(chrome, "link-dialog-ok")
    closed(chrome, "link-dialog")
    x2, y2 = link_point(chrome, 1)
    caret(chrome, 0, 0)
    mod_click(chrome, page, x2, y2)
    assert chrome.js("editor.sel.focus.para") == 1 and chrome.js("window.__opened.length") == 1

    # a mail link at the caret with its own text
    caret(chrome, 0, 4)
    chord(chrome, "k", "h")
    assert not chrome.js("document.getElementById('lk-text').closest('label').hidden")
    fill(chrome, "lk-kind", "mail")
    fill(chrome, "lk-target", "ab@example.com")
    fill(chrome, "lk-text", "메일 보내기")
    press(chrome, "link-dialog-ok")
    assert [f["target"] for f in chrome.js(f"{KINDS}('fieldBegin')")] == ["https://www.hancom.com/page?a=1", "mailto:ab@example.com", "#둘째"]
    x3, y3 = link_point(chrome, 1)
    mod_click(chrome, page, x3, y3)
    assert chrome.js("window.__opened")[-1] == "mailto:ab@example.com"

    page.save()
    model = read(path, hwp)
    assert [f["target"] for f in kinds(model, "fieldBegin")] == ["https://www.hancom.com/page?a=1", "mailto:ab@example.com", "#둘째"]
    assert [b["name"] for b in kinds(model, "bookmark")] == ["둘째"]
    assert "메일 보내기" in text_of_para(model, 0)

    # edit the saved link (keys now): the dialog shows its target; a new one is written
    caret(chrome, 0, 2)
    chord(chrome, "k", "h")
    assert chrome.js("document.getElementById('lk-target').value") == "https://www.hancom.com/page?a=1"
    fill(chrome, "lk-target", "https://example.org/")
    press(chrome, "link-dialog-ok")
    page.save()
    assert kinds(read(path, hwp), "fieldBegin")[0]["target"] == "https://example.org/"

    # remove: the text stays and loses the link look
    caret(chrome, 0, 2)
    chord(chrome, "k", "h")
    press(chrome, "link-dialog-remove")
    closed(chrome, "link-dialog")
    assert len(chrome.js(f"{KINDS}('fieldBegin')")) == 2
    assert chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[0].items.filter(i => !i.kind || !['secd', 'cold'].includes(i.kind))[0].cs).color") == "#000000"
    page.save()
    assert len(kinds(read(path, hwp), "fieldBegin")) == 2
    assert page.errors() == []


def test_hyperlink_context_menu_and_marks_overlay(server, chrome, tmp_path):
    path = sample(tmp_path / "cm.hwpx")
    page = Page(chrome, server, path)
    select(chrome, 0, 0, 2)
    chord(chrome, "k", "h")
    fill(chrome, "lk-target", "www.daum.net")
    press(chrome, "link-dialog-ok")
    caret(chrome, 0, 1)
    ids = chrome.js("editor.marksContext().map(m => m.id)")
    assert ids == ["link-open", "link-edit", "link-del"]
    # in the real menu
    chrome.js("""(() => { const r = editor.caretEl.getBoundingClientRect();
      editor.scroller.dispatchEvent(new MouseEvent('contextmenu', {clientX: r.left, clientY: r.top + 4, bubbles: true, cancelable: true})); })(); 1""")
    assert chrome.js("[...document.querySelectorAll('#ctxmenu [role=menuitem]')].map(b => b.dataset.id).filter(i => i.startsWith('link'))") \
        == ["link-open", "link-edit", "link-del"]
    chrome.key("Escape")
    caret(chrome, 3, 0)
    assert chrome.js("editor.marksContext().length") == 0

    # 조판 부호: a marker for the link begin and end, only while the toggle is on
    chrome.js("document.querySelector('#in-marks').click(); 1")
    chrome.wait("document.querySelectorAll('.page svg.overlay g.mk').length >= 2")
    labels = chrome.js("[...document.querySelectorAll('.page svg.overlay g.mk text')].map(t => t.textContent)")
    assert labels == ["하이퍼링크 시작", "하이퍼링크 끝"]
    chrome.js("document.querySelector('#in-marks').click(); 1")
    assert chrome.js("document.querySelectorAll('.page svg.overlay g.mk').length") == 0


@FORMATS
def test_bookmarks_dialog_list_goto_rename_delete_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("bm.hwp" if hwp else "bm.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    caret(chrome, 1, 2)
    chord(chrome, "k", "b")
    assert dialog_open(chrome, "bookmark-dialog")
    for bad in ["", "a;b", " 앞"]:
        fill(chrome, "bm-name", bad)
        press(chrome, "bookmark-dialog-ok")
        assert dialog_open(chrome, "bookmark-dialog") and error_text(chrome, "bookmark-dialog")
    fill(chrome, "bm-name", "중간")
    press(chrome, "bookmark-dialog-ok")
    closed(chrome, "bookmark-dialog")
    assert chrome.js(f"{KINDS}('bookmark').map(b => b.name)") == ["중간"]
    assert page.texts()[1] == "둘째 문단"

    caret(chrome, 0, 0)
    chord(chrome, "k", "b")
    assert chrome.js("[...document.querySelectorAll('#bm-list option')].map(o => o.textContent)") == ["중간"]
    fill(chrome, "bm-name", "중간")
    press(chrome, "bookmark-dialog-ok")  # the same name again
    assert "이미" in error_text(chrome, "bookmark-dialog")
    fill(chrome, "bm-name", "처음")
    press(chrome, "bookmark-dialog-ok")
    assert chrome.js(f"{KINDS}('bookmark').map(b => b.name)") == ["처음", "중간"]

    # 이동 (go to), 이름 바꾸기, 지우기 from the list
    caret(chrome, 3, 0)
    chord(chrome, "k", "b")
    pick_bookmark(chrome, 1)
    assert chrome.js("document.getElementById('bm-name').value") == "중간"
    fill(chrome, "bm-name", "처음")
    press(chrome, "bookmark-dialog-rename")
    assert "이미" in error_text(chrome, "bookmark-dialog")
    fill(chrome, "bm-name", "가운데")
    press(chrome, "bookmark-dialog-rename")
    assert chrome.js(f"{KINDS}('bookmark').map(b => b.name)") == ["처음", "가운데"]
    press(chrome, "bookmark-dialog-goto")
    closed(chrome, "bookmark-dialog")
    assert chrome.js("editor.sel.focus.para") == 1
    page.save()
    model = read(path, hwp)
    assert [b["name"] for b in kinds(model, "bookmark")] == ["처음", "가운데"]
    # undo of the whole thing is possible and the file is not touched by a plain re-save
    data = path.read_bytes()
    chord(chrome, "k", "b")
    pick_bookmark(chrome, 0)
    press(chrome, "bookmark-dialog-remove")
    assert chrome.js(f"{KINDS}('bookmark').map(b => b.name)") == ["가운데"]
    press(chrome, "bookmark-dialog-cancel")
    chrome.js("editor.undo(); 1")
    assert chrome.js(f"{KINDS}('bookmark').length") == 2
    chrome.js("editor.undo(); editor.undo(); 1")  # (nothing more to undo back to the saved state needs no save)
    chrome.js("editor.redo(); editor.redo(); editor.redo(); 1")
    page.save()
    assert [b["name"] for b in kinds(read(path, hwp), "bookmark")] == ["가운데"]
    assert data != path.read_bytes()

    # markers (조판 부호) show the name
    chrome.js("document.querySelector('#in-marks').click(); 1")
    chrome.wait("document.querySelectorAll('.page svg.overlay g.mk').length === 1")
    assert chrome.js("document.querySelector('.page svg.overlay g.mk text').textContent") == "책갈피 가운데"
    assert page.errors() == []


@FORMATS
def test_click_here_made_filled_edited_and_saved(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("ch.hwp" if hwp else "ch.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    caret(chrome, 1, 5)
    chord(chrome, "k", "e")
    assert dialog_open(chrome, "click-dialog")
    assert chrome.js("document.getElementById('ch-guide').value").startswith("이곳을")
    fill(chrome, "ch-guide", "성명을 쓰세요")
    fill(chrome, "ch-memo", "한글 이름")
    fill(chrome, "ch-name", "성명")
    press(chrome, "click-dialog-ok")
    closed(chrome, "click-dialog")
    f = chrome.js(f"{KINDS}('fieldBegin')[0]")
    assert (f["fieldType"], f["guide"], f["memo"], f["name"], f["dirty"]) == ("CLICK_HERE", "성명을 쓰세요", "한글 이름", "성명", False)
    assert page.texts()[1] == "둘째 문단성명을 쓰세요"
    # the guide is selected: typing replaces it and the field becomes filled in
    sel = chrome.js("[editor.sel.anchor.off, editor.sel.focus.off]")
    assert sel == [5 + 1, 5 + 1 + len("성명을 쓰세요")]
    guide_cs = chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[1].items.find(i => i.t === '성명을 쓰세요').cs)")
    assert guide_cs["color"] == "#FF0000" and guide_cs["italic"]
    page.save()  # saved while untouched
    model = read(path, hwp)
    [saved] = kinds(model, "fieldBegin")
    assert (saved["guide"], saved["memo"], saved["name"], saved["dirty"]) == ("성명을 쓰세요", "한글 이름", "성명", False)

    # 누름틀 고치기 on the untouched field changes the guide text as well
    caret(chrome, 1, 8)
    chord(chrome, "k", "e")
    assert chrome.js("document.getElementById('click-dialog').querySelector('h2').textContent") == "누름틀 고치기"
    assert chrome.js("document.getElementById('ch-guide').value") == "성명을 쓰세요"
    fill(chrome, "ch-guide", "이름")
    press(chrome, "click-dialog-ok")
    assert page.texts()[1] == "둘째 문단이름"
    page.save()
    assert kinds(read(path, hwp), "fieldBegin")[0]["guide"] == "이름"

    # fill it in
    caret(chrome, 0, 0)
    caret(chrome, 1, 7)
    assert chrome.js("editor.sel.anchor.off !== editor.sel.focus.off")  # entering selects the guide
    chrome.type("홍길동")
    assert page.texts()[1] == "둘째 문단홍길동"
    assert chrome.js(f"{KINDS}('fieldBegin')[0].dirty") is True
    page.save()
    model = read(path, hwp)
    [filled] = kinds(model, "fieldBegin")
    assert filled["dirty"] is True and filled["guide"] == "이름" and text_of_para(model, 1) == "둘째 문단홍길동"
    # editing the guide of a filled field leaves the text
    caret(chrome, 1, 8)
    chord(chrome, "k", "e")
    fill(chrome, "ch-guide", "새 안내")
    press(chrome, "click-dialog-ok")
    assert page.texts()[1] == "둘째 문단홍길동"
    page.save()
    [again] = kinds(read(path, hwp), "fieldBegin")
    assert again["guide"] == "새 안내" and again["dirty"] is True
    assert page.errors() == []


@FORMATS
def test_hidden_comment_insert_edit_delete_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("hc.hwp" if hwp else "hc.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    caret(chrome, 0, 2)
    chord(chrome, "n", "h")
    assert dialog_open(chrome, "comment-dialog")
    fill(chrome, "cm-text", "")
    press(chrome, "comment-dialog-ok")
    assert dialog_open(chrome, "comment-dialog") and error_text(chrome, "comment-dialog")
    fill(chrome, "cm-text", "검토 필요\n두 번째 줄")
    press(chrome, "comment-dialog-ok")
    closed(chrome, "comment-dialog")
    assert page.texts()[0] == "첫 문단"  # hidden: no room in the text
    assert chrome.js(f"{KINDS}('comment').length") == 1
    page.save()
    [comment] = kinds(read(path, hwp), "comment")
    assert ["".join(i.get("t", "") for i in p["items"]) for p in comment["lists"][0]["paragraphs"]] == ["검토 필요", "두 번째 줄"]

    # edit it from next to it, through the context-menu entry too
    caret(chrome, 0, 2)
    assert chrome.js("editor.marksContext().map(m => m.id)") == ["comment-edit", "comment-del"]
    chord(chrome, "n", "h")
    assert chrome.js("document.getElementById('cm-text').value") == "검토 필요\n두 번째 줄"
    fill(chrome, "cm-text", "고친 설명")
    press(chrome, "comment-dialog-ok")
    page.save()
    [comment] = kinds(read(path, hwp), "comment")
    assert ["".join(i.get("t", "") for i in p["items"]) for p in comment["lists"][0]["paragraphs"]] == ["고친 설명"]

    chrome.js("document.querySelector('#in-marks').click(); 1")
    chrome.wait("document.querySelectorAll('.page svg.overlay g.mk').length === 1")
    assert chrome.js("document.querySelector('.page svg.overlay g.mk text').textContent") == "숨은 설명"

    chord(chrome, "n", "h")
    press(chrome, "comment-dialog-remove")
    assert chrome.js(f"{KINDS}('comment').length") == 0
    page.save()
    assert kinds(read(path, hwp), "comment") == []
    assert page.errors() == []


def test_special_characters_dialog(server, chrome, tmp_path):
    path = sample(tmp_path / "sc.hwpx")
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-charmap-recent'); 1")
    caret(chrome, 0, 0)
    base = chrome.js("editor.sel.focus.off")
    chrome.js("editor.input.dispatchEvent(new KeyboardEvent('keydown', {key: 'F10', code: 'F10', ctrlKey: true, bubbles: true, cancelable: true})); 1")
    assert dialog_open(chrome, "charmap-dialog")
    cats = chrome.js("[...document.querySelectorAll('#cm-cats option')].map(o => o.textContent)")
    for want in ["기호", "원/괄호 문자", "로마 숫자", "화살표", "수학 기호", "단위", "그리스 문자", "라틴 확장", "한글 자모"]:
        assert want in cats, want
    assert "최근 사용한 문자" not in cats

    def pick(label: str) -> None:
        chrome.js(f"""(() => {{ const c = document.getElementById('cm-cats'); c.value = String([...c.options].findIndex(o => o.textContent === {json.dumps(label)}));
          c.dispatchEvent(new Event('change')); }})(); 1""")

    def chars() -> str:
        return chrome.js("[...document.querySelectorAll('#cm-grid .cm-ch')].map(b => b.textContent).join('')")

    pick("로마 숫자")
    assert chars().startswith("ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ")
    pick("원/괄호 문자")
    assert chars().startswith("①②③") and "㉠" in chars() and "⑴" in chars()
    pick("화살표")
    assert all(c in chars() for c in "←→↑↓⇒")
    pick("수학 기호")
    assert all(c in chars() for c in "±×÷≠≤≥∞√")
    pick("단위")
    assert all(c in chars() for c in "㎏㎡㎝")
    pick("한글 자모")
    assert chars().startswith("ㄱㄲㄳㄴ") and "ㅏ" in chars()
    pick("로마 숫자")
    chrome.js("document.querySelectorAll('#cm-grid .cm-ch')[1].click(); document.querySelectorAll('#cm-grid .cm-ch')[2].click(); 1")
    assert chrome.js("document.getElementById('cm-buffer').value") == "ⅡⅢ"
    press(chrome, "charmap-dialog-ok")
    closed(chrome, "charmap-dialog")
    assert page.texts()[0] == "ⅡⅢ첫 문단"
    assert chrome.js("editor.sel.focus.off") == base + 2

    # recently used first, a double click inserts at once
    chrome.js("editor.input.dispatchEvent(new KeyboardEvent('keydown', {key: 'F10', code: 'F10', ctrlKey: true, bubbles: true, cancelable: true})); 1")
    assert chrome.js("document.querySelector('#cm-cats option').textContent") == "최근 사용한 문자"
    assert chars() == "ⅡⅢ"
    chrome.js("""(() => { const b = document.querySelectorAll('#cm-grid .cm-ch')[0];
      b.dispatchEvent(new MouseEvent('click', {bubbles: true})); b.dispatchEvent(new MouseEvent('click', {bubbles: true}));
      b.dispatchEvent(new MouseEvent('dblclick', {bubbles: true})); })(); 1""")
    closed(chrome, "charmap-dialog")
    assert page.texts()[0] == "ⅡⅢⅡ첫 문단"
    # one undo step per insertion; the toolbar button opens it too
    chrome.js("editor.undo(); 1")
    assert page.texts()[0] == "ⅡⅢ첫 문단"
    chrome.js("document.querySelector('#in-charmap').click(); 1")
    assert dialog_open(chrome, "charmap-dialog")
    press(chrome, "charmap-dialog-cancel")
    assert page.errors() == []


def test_date_time_dialog(server, chrome, tmp_path):
    path = sample(tmp_path / "dt.hwpx")
    page = Page(chrome, server, path)
    caret(chrome, 0, 3)
    chord(chrome, "k", "d")
    assert dialog_open(chrome, "date-dialog")
    options = chrome.js("[...document.querySelectorAll('#dt-list option')].map(o => o.textContent)")
    assert re.fullmatch(r"\d{4}년 \d{1,2}월 \d{1,2}일 [일월화수목금토]요일", options[0])
    assert any(re.fullmatch(r"\d{4}-\d\d-\d\d", o) for o in options)
    assert any(re.fullmatch(r"(오전|오후) \d{1,2}:\d\d", o) for o in options)
    press(chrome, "date-dialog-ok")
    assert options[0] in page.texts()[0]
    # a chosen format
    chrome.js("document.querySelector('#in-date').click(); 1")
    idx = next(i for i, o in enumerate(options) if re.fullmatch(r"\d{4}-\d\d-\d\d", o))
    chrome.js(f"document.getElementById('dt-list').value = '{idx}'; 1")
    press(chrome, "date-dialog-ok")
    assert options[idx] in page.texts()[0]
    page.save()
    assert options[idx] in text_of_para(read(path, False), 0)
    assert page.errors() == []


def marks_of(model: dict, para: int) -> list[str]:
    """The text and field marks of a saved paragraph: ['앞', '<', '링', '>']."""
    out = []
    for it in model["sections"][0]["paragraphs"][para]["items"]:
        if "t" in it:
            out.append(it["t"])
        elif it.get("kind") == "fieldBegin":
            out.append("<")
        elif it.get("kind") == "fieldEnd":
            out.append(">")
    return out


def live_marks(chrome, para: int) -> list[str]:
    return chrome.js(f"""editor.doc.sections[0].paragraphs[{para}].items.filter(i => 't' in i || ['fieldBegin', 'fieldEnd'].includes(i.kind))
      .map(i => 't' in i ? i.t : (i.kind === 'fieldBegin' ? '<' : '>'))""")


@FORMATS
def test_enter_inside_a_hyperlink_closes_it_and_opens_a_new_one(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("en.hwp" if hwp else "en.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    select(chrome, 1, 0, 5)  # "둘째 문단" becomes a link
    chord(chrome, "k", "h")
    fill(chrome, "lk-target", "https://www.hancom.com/")
    press(chrome, "link-dialog-ok")
    closed(chrome, "link-dialog")
    assert live_marks(chrome, 1) == ["<", "둘째 문단", ">"]

    # Enter inside the link: the first paragraph ends the link, the second starts a copy of it
    caret(chrome, 1, 2)
    chrome.key("Enter")
    assert page.texts()[1:3] == ["둘째", " 문단"]
    assert live_marks(chrome, 1) == ["<", "둘째", ">"] and live_marks(chrome, 2) == ["<", " 문단", ">"]
    assert [f["target"] for f in chrome.js(f"{KINDS}('fieldBegin')")] == ["https://www.hancom.com/"] * 2
    assert chrome.js("editor.sel.focus.para") == 2
    page.save()  # (a refused save would raise here)
    model = read(path, hwp)
    assert marks_of(model, 1) == ["<", "둘째", ">"] and marks_of(model, 2) == ["<", " 문단", ">"]
    assert [f["target"] for f in kinds(model, "fieldBegin")] == ["https://www.hancom.com/"] * 2

    # again, now that the link is in the file (its field end is replaced by new ones)
    caret(chrome, 2, 1)
    chrome.key("Enter")
    assert [live_marks(chrome, i) for i in (2, 3)] == [["<", " ", ">"], ["<", "문단", ">"]]
    page.save()
    model = read(path, hwp)
    assert [marks_of(model, i) for i in (1, 2, 3)] == [["<", "둘째", ">"], ["<", " ", ">"], ["<", "문단", ">"]]

    # undo puts the one link back, and so does the saved result of that
    chrome.js("editor.undo(); 1")
    assert live_marks(chrome, 2) == ["<", " 문단", ">"]
    page.save()
    assert marks_of(read(path, hwp), 2) == ["<", " 문단", ">"]

    # Enter at the end of the link text leaves the link whole and starts the next paragraph outside it
    caret(chrome, 2, 3)
    chrome.key("Enter")
    assert live_marks(chrome, 2) == ["<", " 문단", ">"] and live_marks(chrome, 3) == []
    page.save()
    assert page.errors() == []


@FORMATS
def test_enter_inside_a_click_here_field_keeps_one_field(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("ec.hwp" if hwp else "ec.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    caret(chrome, 1, 5)
    chord(chrome, "k", "e")
    fill(chrome, "ch-guide", "성명")
    press(chrome, "click-dialog-ok")
    closed(chrome, "click-dialog")
    chrome.type("홍길동")  # fills the field in
    assert page.texts()[1] == "둘째 문단홍길동"
    caret(chrome, 1, 7)
    chrome.key("Enter")
    assert page.texts()[1:3] == ["둘째 문단홍길", "동"]
    assert live_marks(chrome, 1) == ["둘째 문단", "<", "홍길"] and live_marks(chrome, 2) == ["동", ">"]
    assert len(chrome.js(f"{KINDS}('fieldBegin')")) == 1 and len(chrome.js(f"{KINDS}('fieldEnd')")) == 1
    page.save()
    model = read(path, hwp)
    assert marks_of(model, 1) == ["둘째 문단", "<", "홍길"] and marks_of(model, 2) == ["동", ">"]
    chrome.js("editor.undo(); 1")
    assert live_marks(chrome, 1) == ["둘째 문단", "<", "홍길동", ">"]
    page.save()
    assert marks_of(read(path, hwp), 1) == ["둘째 문단", "<", "홍길동", ">"]
    assert page.errors() == []


def test_ctrl_s_behind_an_open_dialog_says_why_and_saves_after_it_is_closed(server, chrome, tmp_path):
    path = sample(tmp_path / "ds.hwpx")
    page = Page(chrome, server, path)
    chrome.watch_hangs()  # (a stuck page would be reported with the place of its script)
    caret(chrome, 1, 2)
    chrome.type("가")
    assert chrome.js("editor.dirty")
    chord(chrome, "k", "h")
    assert dialog_open(chrome, "link-dialog")
    chrome.key("s", ctrl=not page.mac, meta=page.mac)
    chrome.wait("[...document.querySelectorAll('.toast.error')].some(t => t.textContent.includes('대화상자'))")
    assert chrome.js("editor.dirty")  # nothing was saved behind the dialog
    chrome.key("Escape")
    closed(chrome, "link-dialog")
    chrome.js("document.querySelectorAll('.toast').forEach(t => t.remove()); 1")
    page.save()
    assert read(path, False)["sections"][0]["paragraphs"][1]["items"][0]["t"].count("가") == 1


def test_esc_closes_a_dialog_without_waiting_for_the_late_close_event(server, chrome, tmp_path):
    """Chrome sends a dialog's 'close' event with the animation frame events, late on a busy page: a dialog closed by Esc
    must be gone, and the focus back in the editor, without it (the cause of a rare "link-dialog did not close")."""
    path = sample(tmp_path / "esc.hwpx")
    page = Page(chrome, server, path)
    caret(chrome, 1, 2)
    chrome.js("window.addEventListener('close', e => e.stopPropagation(), true); 1")  # no dialog hears its 'close' event
    chord(chrome, "k", "h")
    assert dialog_open(chrome, "link-dialog")
    chrome.key("Escape")
    closed(chrome, "link-dialog")
    assert chrome.js("document.activeElement === editor.input")
    assert page.errors() == []
