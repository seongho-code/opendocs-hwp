"""양식 개체 in the browser (headless Chrome): drawing, a click toggling a check box, radio groups, undo, the edit box
and combo box editors, the 입력 → 양식 개체 menu, the properties dialog, and saving to HWPX and HWP 5.0. Skipped when
Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_forms import forms_of

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

FORMS = """(() => { const out = [];
  const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'form') out.push({c: it.c, form: it.form,
    value: it.value, caption: it.caption, text: it.text, selected: it.selected, name: it.name, width: it.width}); for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out; })()"""


def forms(page: Page) -> list[dict]:
    return page.c.js(FORMS)


def read_back(path, hwp: bool) -> list[dict]:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return forms_of(load(data).export())


def center(page: Page, ctrl: str, fx: float = 0.5, fy: float = 0.5) -> tuple[float, float]:
    r = page.c.js(f"""(() => {{ const r = editor.formRect({ctrl!r}); const s = editor.scale(); const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      const box = editor.scroller.getBoundingClientRect(); const y = el.top + (r.y + r.h * {fy}) * s;
      if (y < box.top + 20 || y > box.bottom - 20) editor.scroller.scrollTop += y - (box.top + box.bottom) / 2;
      const e2 = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return [e2.left + (r.x + r.w * {fx}) * s, e2.top + (r.y + r.h * {fy}) * s]; }})()""")
    return r[0], r[1]


def insert_all(page: Page) -> None:
    page.click(*page.line_point("s0", 1, end=True))
    for kind in ("check", "radio", "radio", "button", "edit", "combo"):
        page.c.js(f"editor.insertForm({kind!r}); 1")
        page.c.js("editor.horizontal(1, false); 1")


@FORMATS
def test_insert_draw_toggle_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("f.hwp" if hwp else "f.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert_all(page)
    got = forms(page)
    assert [g["form"] for g in got] == ["check", "radio", "radio", "button", "edit", "combo"]
    assert [g["name"] for g in got][:3] == ["CheckBox1", "RadioButton1", "RadioButton2"]
    # drawn: a form group per object, the check box has a box and a caption
    assert chrome.js("document.querySelectorAll('.page svg.content g.form-object').length") == 6
    assert chrome.js("document.querySelector('g.form-object[data-form=check] text').textContent") == "선택 상자1"

    # a click toggles the check box (one undo step each way)
    check = got[0]["c"]
    page.click(*center(page, check))
    assert forms(page)[0]["value"] == "CHECKED"
    assert chrome.js("document.querySelectorAll('g.form-object[data-form=check] path').length") >= 1  # the tick
    page.key("z", mod=True)
    assert forms(page)[0]["value"] == "UNCHECKED"
    page.key("z", mod=True, shift=True)
    assert forms(page)[0]["value"] == "CHECKED"

    # radio buttons of one group: selecting one clears the other
    r1, r2 = got[1]["c"], got[2]["c"]
    chrome.js(f"editor.setForms([[{r1!r}, {{radioGroupName: 'g1'}}], [{r2!r}, {{radioGroupName: 'g1'}}]]); 1")
    page.click(*center(page, r1))
    assert [f["value"] for f in forms(page)[1:3]] == ["CHECKED", "UNCHECKED"]
    page.click(*center(page, r2))
    assert [f["value"] for f in forms(page)[1:3]] == ["UNCHECKED", "CHECKED"]
    page.key("z", mod=True)  # one undo step restores both
    assert [f["value"] for f in forms(page)[1:3]] == ["CHECKED", "UNCHECKED"]
    page.key("z", mod=True, shift=True)

    # the edit box: an input over it, Enter writes the text
    edit = got[4]["c"]
    page.click(*center(page, edit))
    chrome.wait("!!document.querySelector('#form-popup')")
    chrome.js("document.querySelector('#form-popup').value = '홍길동'; 1")
    chrome.key("Enter")
    chrome.wait("!document.querySelector('#form-popup')")
    assert forms(page)[4]["text"] == "홍길동"
    assert "홍길동" in chrome.js("document.querySelector('g.form-object[data-form=edit]').textContent")

    # the combo box: its list comes from the items; clicking an entry selects it
    combo = got[5]["c"]
    chrome.js(f"editor.setForm({combo!r}, {{items: [{{text: '서울', value: 's'}}, {{text: '부산', value: 'b'}}], selected: ''}}); 1")
    page.click(*center(page, combo))
    chrome.wait("!!document.querySelector('#form-popup .form-opt')")
    assert chrome.js("[...document.querySelectorAll('#form-popup .form-opt')].map(o => o.textContent)") == ["서울", "부산"]
    chrome.js("document.querySelectorAll('#form-popup .form-opt')[1].dispatchEvent(new MouseEvent('mousedown', {bubbles: true, cancelable: true})); 1")
    assert forms(page)[5]["selected"] == "b"
    assert "부산" in chrome.js("document.querySelector('g.form-object[data-form=combo]').textContent")

    page.save()
    saved = read_back(path, hwp)
    assert [(f["form"], f.get("value"), f.get("text"), f.get("selected")) for f in saved] == [
        ("check", "CHECKED", None, None), ("radio", "UNCHECKED", None, None), ("radio", "CHECKED", None, None),
        ("button", "UNCHECKED", None, None), ("edit", None, "홍길동", None), ("combo", None, None, "b")]
    assert saved[1]["radioGroupName"] == saved[2]["radioGroupName"] == "g1"
    assert page.errors() == []

    # reopen: the objects come back drawn the same way
    page2 = Page(chrome, server, path)
    assert [g["value"] for g in forms(page2)[:3]] == ["CHECKED", "UNCHECKED", "CHECKED"]
    chrome.wait("document.querySelectorAll('.page svg.content g.form-object').length === 6")
    assert page2.errors() == []


def test_menu_dialog_and_other_kinds(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "m.hwpx"))
    page.click(*page.line_point("s0", 1, end=True))
    # 입력 → 양식 개체 → 선택 상자
    titles = chrome.js("[...document.querySelectorAll('#menubar .mb-title')].map(t => t.textContent)")
    chrome.js(f"document.querySelectorAll('#menubar .mb-title')[{titles.index('입력')}].click(); 1")
    labels = chrome.js("[...document.querySelectorAll('#mb-popup [role=menuitem]')].map(i => i.textContent)")
    assert any("양식 개체" in x for x in labels)
    chrome.js("menubarUi.close(); 1")
    for kind in ("check", "radio", "button", "edit", "combo", "list", "scroll"):
        assert chrome.js(f"registry.get('insert.form.{kind}') !== undefined")
    chrome.js(f"""(() => {{ document.querySelectorAll('#menubar .mb-title')[{titles.index('입력')}].click();
      const sub = [...document.querySelectorAll('#mb-popup .has-sub')].find(b => b.textContent.includes('양식 개체'));
      sub.click(); sub.dispatchEvent(new MouseEvent('mouseenter')); }})()""")
    chrome.js("document.querySelector('[data-cmd=\"insert.form.check\"]').click(); 1")
    assert [f["form"] for f in forms(page)] == ["check"]
    chrome.js("editor.horizontal(1, false); editor.insertForm('list', {items: [{text: 'a', value: 'a'}, {text: 'b', value: 'b'}], selected: 'b'}); "
              "editor.horizontal(1, false); editor.insertForm('scroll', {value: 40}); 1")
    chrome.wait("document.querySelectorAll('g.form-object[data-form=list] rect').length >= 2")  # drawn on the next frame
    chrome.wait("document.querySelectorAll('g.form-object[data-form=scroll] path').length >= 4")  # drawn on the next frame
    # the properties dialog (Alt+Enter on the selected object) edits caption, name and size
    chrome.js("editor.selectPicture(editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.form === 'check').c); 1")
    chrome.key("Enter", alt=True)
    chrome.wait("!!document.querySelector('#form-dialog[open]')")
    chrome.js("""(() => { const set = (id, v) => { const e = document.querySelector(id); e.value = v; e.dispatchEvent(new Event('input')); };
      set('#fo-caption', '개인정보 동의'); set('#fo-name', 'agree'); set('#fo-width', '40'); set('#fo-value', 'CHECKED');
      document.querySelector('#form-dialog-ok').click(); })()""")
    chrome.wait("!document.querySelector('#form-dialog[open]')")
    (c, *_rest) = forms(page)
    assert (c["caption"], c["name"], c["value"]) == ("개인정보 동의", "agree", "CHECKED") and 11000 < c["width"] < 11500
    assert page.errors() == []
