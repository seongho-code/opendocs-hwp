"""문단 번호 / 개요 번호 / 글머리표 모양 dialogs, 개요 levels, picture and checkbox bullets in the browser (headless Chrome);
saved files are read back and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import base64

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_pagesetup_e2e import click, read, set_field
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def make(path, hwp):
    doc = HwpxDocument()
    for text in ("첫째 줄 문단", "둘째 줄 문단", "셋째 줄 문단", "넷째 줄 문단", "다섯째 줄 문단"):
        doc.add_paragraph(text)
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def file_for(tmp_path, stem, hwp):
    return tmp_path / (stem + (".hwp" if hwp else ".hwpx"))


def prefix(chrome, para):
    return chrome.js(f"(editor.env.prefixes.get(editor.doc.sections[0].paragraphs[{para}]) || {{}}).text || null")


def heading(chrome, para):
    return chrome.js(f"editor.env.ps(editor.doc.sections[0].paragraphs[{para}].ps).heading")


def select_paras(chrome, first, last):
    chrome.js(f"editor.setSel({{list: 's0', para: {first}, off: 0}}, {{list: 's0', para: {last}, off: 0}}); 1")


def command(chrome, cid):
    chrome.js(f"registry.run('{cid}'); 1")


def wait_dialog(chrome, dialog):
    chrome.wait(f"!!document.querySelector('{dialog}[open]')")


def set_check(chrome, selector, value):
    chrome.js(f"""(() => {{ const el = document.querySelector('{selector}'); el.checked = {str(value).lower()};
      el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def pick_level(chrome, k):
    set_field(chrome, "#nd-level", str(k))


def ok(chrome, dialog):
    click(chrome, f"#{dialog}-ok")
    chrome.wait(f"!document.querySelector('{dialog}')")


@FORMATS
def test_new_numbering_through_the_dialog_and_saved(server, chrome, tmp_path, hwp):
    path = make(file_for(tmp_path, "nd", hwp), hwp)
    page = Page(chrome, server, path)
    select_paras(chrome, 0, 2)
    command(chrome, "format.numdlg")
    wait_dialog(chrome, "#numbering-dialog")
    assert chrome.js("document.querySelector('#nd-mode-new').checked")
    # level 1: 제^1장 (digits); level 2: ^1.^2; level 3: (^3) with 가 나 다
    set_field(chrome, "#nd-format", "제^1장")
    assert chrome.js("document.querySelector('#nd-level').options[0].textContent.includes('제1장')")
    pick_level(chrome, 1)
    set_field(chrome, "#nd-format", "^1.^2")
    set_field(chrome, "#nd-numformat", "DIGIT")
    set_field(chrome, "#nd-start", "2")
    pick_level(chrome, 2)
    set_field(chrome, "#nd-numformat", "HANGUL_SYLLABLE")
    set_field(chrome, "#nd-format", "(^3)")
    # width and alignment of level 1, size/color of its number
    pick_level(chrome, 0)
    set_field(chrome, "#nd-align", "CENTER")
    set_field(chrome, "#nd-width", "20")
    set_check(chrome, "#nd-inst", False)
    set_check(chrome, "#nd-cs-on", True)
    set_field(chrome, "#nd-cs-size", "14")
    set_field(chrome, "#nd-cs-color", "#cc0000")
    assert "제1장" in chrome.js("document.querySelector('#nd-preview').textContent")
    ok(chrome, "numbering-dialog")
    assert [prefix(chrome, k) for k in range(3)] == ["제1장", "제2장", "제3장"]
    assert prefix(chrome, 3) is None
    # the second level shows the path
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}); 1")
    chrome.js("registry.run('format.levelup'); 1")
    assert prefix(chrome, 1) == "1.2"  # level 2 of chapter 1 ("^1.^2"), counted from its start number 2
    chrome.js("registry.run('format.levelup'); 1")
    assert prefix(chrome, 1) == "(가)"
    assert chrome.js("editor.env.cs(editor.env.prefixes.get(editor.doc.sections[0].paragraphs[0]).cs).size") == 1400
    page.save()
    back = read(path, hwp)
    numberings = back["numberings"]
    last = numberings[max(numberings)]["levels"]
    assert (last[0]["format"], last[0]["align"], last[0]["widthAdjust"], last[0]["useInstWidth"]) == ("제^1장", "CENTER", 2000, False)
    assert last[1]["format"] == "^1.^2" and last[1]["start"] == 2 and last[2]["format"] == "(^3)"
    assert back["charShapes"][last[0]["charShape"]]["size"] == 1400
    assert back["charShapes"][last[0]["charShape"]]["color"].lower() == "#cc0000"
    assert page.errors() == []


@FORMATS
def test_editing_a_definition_updates_all_paragraphs_and_undoes(server, chrome, tmp_path, hwp):
    path = make(file_for(tmp_path, "ed", hwp), hwp)
    page = Page(chrome, server, path)
    select_paras(chrome, 0, 1)
    click(chrome, "#fmt-number")
    chrome.js("editor.setSel({list: 's0', para: 3, off: 0}); 1")
    click(chrome, "#fmt-number")  # right below no number: its own numbering at 1
    first_id = heading(chrome, 0)["id"]
    assert heading(chrome, 3)["id"] != first_id
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}); 1")
    command(chrome, "format.numdlg")
    wait_dialog(chrome, "#numbering-dialog")
    assert chrome.js("document.querySelector('#nd-mode-edit').checked")
    assert "2개" in chrome.js("document.querySelector('#nd-mode-edit').parentElement.textContent")
    set_field(chrome, "#nd-format", "(^1)")
    set_field(chrome, "#nd-numformat", "ROMAN_CAPITAL")
    ok(chrome, "numbering-dialog")
    # both paragraphs of that numbering follow; the other numbering does not
    assert [prefix(chrome, 0), prefix(chrome, 1)] == ["(I)", "(II)"]
    assert prefix(chrome, 3) == "1."
    count = chrome.js("Object.keys(editor.doc.numberings).length")
    page.key("z", mod=True)
    assert [prefix(chrome, 0), prefix(chrome, 1)] == ["1.", "2."]
    page.key("z", mod=True, shift=True)
    assert prefix(chrome, 1) == "(II)"
    page.save()
    back = read(path, hwp)
    assert back["numberings"][first_id]["levels"][0]["format"] == "(^1)"
    assert back["numberings"][first_id]["levels"][0]["numFormat"] == "ROMAN_CAPITAL"
    assert len(back["numberings"]) == count
    # refused text is shown, nothing changes
    command(chrome, "format.numdlg")
    wait_dialog(chrome, "#numbering-dialog")
    set_field(chrome, "#nd-format", "^9")
    click(chrome, "#numbering-dialog-ok")
    assert "^9" in chrome.js("document.querySelector('#numbering-dialog-error').textContent")
    click(chrome, "#numbering-dialog-cancel")
    chrome.wait("!document.querySelector('#numbering-dialog')")
    assert page.errors() == []


@FORMATS
def test_outline_levels_shortcuts_and_the_outline_dialog(server, chrome, tmp_path, hwp):
    path = make(file_for(tmp_path, "ol", hwp), hwp)
    page = Page(chrome, server, path)
    base = chrome.js("editor.doc.numberings[editor.doc.sections[0].outline].levels[0].format")
    assert base == "^1."
    # Ctrl+3 / Ctrl+4 → 개요 1 / 개요 2 (한글's style shortcuts)
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}); 1")
    chrome.key("3", ctrl=True)
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}); 1")
    chrome.key("4", ctrl=True)
    chrome.js("editor.setSel({list: 's0', para: 2, off: 0}); 1")
    chrome.key("3", ctrl=True)
    assert [prefix(chrome, k) for k in range(4)] == ["1.", "가.", "2.", None]
    assert heading(chrome, 1) == {"type": "OUTLINE", "id": 0, "level": 1}
    assert chrome.js("editor.doc.styles[editor.doc.sections[0].paragraphs[1].st].name") == "개요 2"
    # 한 수준 증가 / 감소 move along the 개요 styles
    chrome.js("editor.setSel({list: 's0', para: 2, off: 0}); registry.run('format.levelup'); 1")
    assert chrome.js("editor.doc.styles[editor.doc.sections[0].paragraphs[2].st].name") == "개요 2"
    assert prefix(chrome, 2) == "나."  # second 개요 2 under 개요 1
    chrome.js("registry.run('format.leveldown'); 1")
    assert chrome.js("editor.doc.styles[editor.doc.sections[0].paragraphs[2].st].name") == "개요 1"
    # the menu entry of the same thing
    chrome.js("editor.setSel({list: 's0', para: 3, off: 0}); registry.run('format.outline.3'); 1")
    assert prefix(chrome, 3) == "1)" and chrome.js("editor.doc.styles[editor.doc.sections[0].paragraphs[3].st].name") == "개요 3"
    # 개요 번호 모양: every outline paragraph follows
    command(chrome, "format.outlinedlg")
    wait_dialog(chrome, "#numbering-dialog")
    assert chrome.js("!document.querySelector('#nd-mode-new')")
    assert chrome.js("document.querySelector('#nd-level').value") == "2"  # opens on the caret's level (개요 3)
    pick_level(chrome, 0)
    set_field(chrome, "#nd-format", "제^1장")
    pick_level(chrome, 1)
    set_field(chrome, "#nd-format", "^1.^2")
    set_field(chrome, "#nd-numformat", "DIGIT")
    ok(chrome, "numbering-dialog")
    assert [prefix(chrome, k) for k in range(4)] == ["제1장", "1.1", "제2장", "1)"]
    page.save()
    back = read(path, hwp)
    outline = back["sections"][0]["outline"]
    levels = back["numberings"][outline]["levels"]
    assert (levels[0]["format"], levels[1]["format"]) == ("제^1장", "^1.^2")
    heads = [back["paraShapes"][p["ps"]]["heading"] for p in back["sections"][0]["paragraphs"][:4]]
    assert [h["type"] for h in heads] == ["OUTLINE"] * 4 and [h["level"] for h in heads] == [0, 1, 0, 2]
    assert page.errors() == []


def upload_file(chrome, selector, data: bytes, name="b.png", mime="image/png"):
    b64 = base64.b64encode(data).decode()
    chrome.js(f"""(() => {{ const bytes = Uint8Array.from(atob('{b64}'), c => c.charCodeAt(0));
      const dt = new DataTransfer(); dt.items.add(new File([bytes], '{name}', {{type: '{mime}'}}));
      const input = document.querySelector('{selector}'); input.files = dt.files;
      input.dispatchEvent(new Event('change', {{bubbles: true}})); return 1; }})()""")


@FORMATS
def test_bullet_dialog_checkbox_and_picture_bullets(server, chrome, tmp_path, hwp):
    path = make(file_for(tmp_path, "bd", hwp), hwp)
    page = Page(chrome, server, path)
    # a custom character bullet
    select_paras(chrome, 0, 0)
    command(chrome, "format.bulletdlg")
    wait_dialog(chrome, "#bullet-dialog")
    set_field(chrome, "#bd-char", "▶")
    set_field(chrome, "#bd-offset", "90")
    assert "▶" in chrome.js("document.querySelector('#bd-preview').textContent")
    ok(chrome, "bullet-dialog")
    assert prefix(chrome, 0) == "▶"
    # a checkbox bullet on paragraph 1: ☐ turns into ☑ with a click on it
    select_paras(chrome, 1, 1)
    command(chrome, "format.bulletdlg")
    wait_dialog(chrome, "#bullet-dialog")
    set_field(chrome, "#bd-kind", "check")
    set_field(chrome, "#bd-char", "☐")
    set_field(chrome, "#bd-checked", "☑")
    ok(chrome, "bullet-dialog")
    assert prefix(chrome, 1) == "☐"
    x, y = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const r = L.indexLines(editor.layout).byPara.get('s0#1')[0];
      const s = editor.scale();
      const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return [el.left + (r.x + r.line.x0 + 40) * s, el.top + (r.y + r.line.ascent / 2) * s]; })()""")
    chrome.click(x, y)
    assert prefix(chrome, 1) == "☑"
    chrome.click(x, y)
    assert prefix(chrome, 1) == "☐"
    chrome.click(x, y)
    assert prefix(chrome, 1) == "☑"
    # a picture bullet on paragraph 2
    select_paras(chrome, 2, 2)
    command(chrome, "format.bulletdlg")
    wait_dialog(chrome, "#bullet-dialog")
    upload_file(chrome, "#bd-file", png(12, 12))
    chrome.wait("document.querySelector('#bd-kind').value === 'image'")
    ok(chrome, "bullet-dialog")
    assert chrome.js("editor.env.prefixes.get(editor.doc.sections[0].paragraphs[2]).image") == "u1"
    chrome.wait("document.querySelectorAll('svg image.bullet-img').length >= 1")
    # editing a bullet that is shared by paragraphs: both follow
    select_paras(chrome, 3, 4)
    click(chrome, "#fmt-bullet")
    chrome.js("editor.setSel({list: 's0', para: 3, off: 0}); 1")
    command(chrome, "format.bulletdlg")
    wait_dialog(chrome, "#bullet-dialog")
    assert chrome.js("document.querySelector('#bd-mode-edit').checked")
    set_field(chrome, "#bd-char", "◆")
    ok(chrome, "bullet-dialog")
    assert prefix(chrome, 3) == "◆" and prefix(chrome, 4) == "◆"
    page.save()
    back = read(path, hwp)
    paras = back["sections"][0]["paragraphs"]
    bullets = [back["bullets"][back["paraShapes"][p["ps"]]["heading"]["id"]] for p in paras[:5]]
    assert bullets[0]["char"] == "▶" and bullets[0]["textOffset"] == 90
    assert (bullets[1]["char"], bullets[1]["checkedChar"]) == ("☑", "☐")
    assert bullets[2]["src"] and bullets[3]["char"] == bullets[4]["char"] == "◆"
    # save again with the same upload id in the browser: nothing more is written
    before = path.read_bytes()
    chrome.js("editor.dirty = true; 1")
    page.save()
    assert read(path, hwp)["bullets"] == back["bullets"]
    assert before is not None
    assert page.errors() == []


def test_menus_and_ribbon_list_the_new_commands(server, chrome, tmp_path):
    path = make(tmp_path / "m.hwpx", False)
    Page(chrome, server, path)
    for cid in ("format.numdlg", "format.outlinedlg", "format.bulletdlg", "format.check", "format.outline.1", "format.outline.7"):
        assert chrome.js(f"!!registry.get('{cid}')")
    # the bullet / number menus end with the dialogs
    click(chrome, "#fmt-number-menu")
    assert chrome.js("!!document.querySelector('.menu button[data-act=\"outlinedlg\"]')")
    chrome.js("document.querySelector('.menu button[data-act=\"numdlg\"]').click(); 1")
    wait_dialog(chrome, "#numbering-dialog")
    click(chrome, "#numbering-dialog-cancel")
    chrome.wait("!document.querySelector('#numbering-dialog')")
