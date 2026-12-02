"""Styles (F6), paragraph/character borders and page borders in the browser (headless Chrome); saved files are
read back and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_pagesetup_e2e import click, name, press, read, set_field

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def check_field(chrome, selector: str, value: bool) -> None:
    chrome.js(f"""(() => {{ const el = document.querySelector('{selector}'); el.checked = {str(value).lower()};
      el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def open_dialog(chrome, selector: str, dialog: str) -> None:
    click(chrome, selector)
    chrome.wait(f"!!document.querySelector('{dialog}[open]')")


def close(chrome, dialog: str) -> None:
    chrome.wait(f"!document.querySelector('{dialog}')")


def tab(chrome, dialog_id: str, k: int) -> None:
    click(chrome, f"#{dialog_id}-tab{k}")


def text_cs(p: dict) -> int:
    return next(i["cs"] for i in p["items"] if "t" in i)


def many(path, hwp: bool, count: int = 90):
    doc = HwpxDocument()
    for k in range(count):
        doc.add_paragraph(f"문단 {k} " + "가나다라마바사 " * 6)
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def pbox_count(chrome, page: int = 0) -> int:
    return chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      return L.flatten(editor.layout.pages[{page}], editor.env).filter(e => e.k === 'pbox').length; }})()""")


# -- 스타일 -----------------------------------------------------------------------------------------------------


@FORMATS
def test_style_dialog_add_apply_edit_delete(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "st", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    n = chrome.js("editor.doc.styles.length")
    page.click(*page.line_point("s0", 0))
    press(chrome, "F6", 117)
    chrome.wait("!!document.querySelector('#style-dialog[open]')")
    assert chrome.js("document.querySelectorAll('#sd-list option').length") == n
    assert chrome.js("document.querySelector('#sd-list').value") == "0"
    assert chrome.js("document.querySelector('#sd-delete').disabled") is True  # 바탕글 stays

    # 스타일 추가: name, centred paragraph, bold characters
    click(chrome, "#sd-add")
    chrome.wait("!!document.querySelector('#style-edit-dialog[open]')")
    click(chrome, "#style-edit-dialog-ok")  # no name yet
    assert chrome.js("document.querySelector('#style-edit-dialog-error').textContent") != ""
    set_field(chrome, "#se-name", "바탕글")  # taken
    click(chrome, "#style-edit-dialog-ok")
    assert "이미" in chrome.js("document.querySelector('#style-edit-dialog-error').textContent")
    set_field(chrome, "#se-name", "내 스타일")
    set_field(chrome, "#se-eng", "My Style")
    click(chrome, "#se-para")
    chrome.wait("!!document.querySelector('#para-dialog[open]')")
    set_field(chrome, "#pd-align", "CENTER")
    set_field(chrome, "#pd-left", "10")
    click(chrome, "#para-dialog-ok")
    close(chrome, "#para-dialog")
    click(chrome, "#se-char")
    chrome.wait("!!document.querySelector('#char-dialog[open]')")
    check_field(chrome, "#cd-bold", True)
    set_field(chrome, "#cd-size", "14")
    click(chrome, "#char-dialog-ok")
    close(chrome, "#char-dialog")
    assert "가운데" in chrome.js("document.querySelector('#se-para-info').textContent")
    click(chrome, "#style-edit-dialog-ok")
    close(chrome, "#style-edit-dialog")
    assert chrome.js("editor.doc.styles.length") == n + 1
    new = chrome.js("editor.doc.styles[editor.doc.styles.length - 1]")
    assert new["name"] == "내 스타일" and new["engName"] == "My Style" and new["type"] == "PARA" and new["next"] == n
    assert chrome.js("document.querySelector('#sd-list').options.length") == n + 1
    # apply it to the paragraph at the caret
    set_field(chrome, "#sd-list", str(n))
    click(chrome, "#sd-apply")
    close(chrome, "#style-dialog")
    p0 = chrome.js("editor.doc.sections[0].paragraphs[0]")
    assert p0["st"] == n
    ps = chrome.js(f"editor.doc.paraShapes[{p0['ps']}]")
    cs = chrome.js(f"editor.doc.charShapes[{text_cs(p0)}]")
    assert ps["align"] == "CENTER" and ps["left"] == 1000 and cs["bold"] is True and cs["size"] == 1400
    assert chrome.js("document.querySelector('#fmt-style').value") == str(n)  # the format bar knows it
    page.save()
    got = read(path, hwp)
    assert got["styles"][n]["name"] == "내 스타일" and got["sections"][0]["paragraphs"][0]["st"] == n

    # 스타일 편집: a bigger font follows into the paragraph that uses it (it never overrode the shape)
    press(chrome, "F6", 117)
    chrome.wait("!!document.querySelector('#style-dialog[open]')")
    assert chrome.js("document.querySelector('#sd-list').value") == str(n)
    click(chrome, "#sd-edit")
    chrome.wait("!!document.querySelector('#style-edit-dialog[open]')")
    assert chrome.js("document.querySelector('#se-kind').disabled") is True
    set_field(chrome, "#se-name", "내 스타일 2")
    click(chrome, "#se-char")
    chrome.wait("!!document.querySelector('#char-dialog[open]')")
    set_field(chrome, "#cd-size", "20")
    click(chrome, "#char-dialog-ok")
    close(chrome, "#char-dialog")
    click(chrome, "#style-edit-dialog-ok")
    close(chrome, "#style-edit-dialog")
    click(chrome, "#sd-close")
    close(chrome, "#style-dialog")
    assert chrome.js("editor.doc.styles[%d].name" % n) == "내 스타일 2"
    p0 = chrome.js("editor.doc.sections[0].paragraphs[0]")
    assert chrome.js(f"editor.doc.charShapes[{text_cs(p0)}].size") == 2000
    # a paragraph with its own character shape keeps it (direct formatting wins)
    page.click(*page.line_point("s0", 1))
    chrome.js(f"editor.applyStyle({n}); 1")
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}, {list: 's0', para: 1, off: 5}); 1")
    chrome.js("editor.setChar({size: 900}); 1")
    press(chrome, "F6", 117)
    chrome.wait("!!document.querySelector('#style-dialog[open]')")
    click(chrome, "#sd-edit")
    chrome.wait("!!document.querySelector('#style-edit-dialog[open]')")
    click(chrome, "#se-char")
    chrome.wait("!!document.querySelector('#char-dialog[open]')")
    set_field(chrome, "#cd-size", "24")
    click(chrome, "#char-dialog-ok")
    close(chrome, "#char-dialog")
    click(chrome, "#style-edit-dialog-ok")
    close(chrome, "#style-edit-dialog")
    click(chrome, "#sd-close")
    close(chrome, "#style-dialog")
    sizes = chrome.js("editor.doc.sections[0].paragraphs.slice(0, 2).map(p => editor.doc.charShapes[p.items.find(i => 't' in i).cs].size)")
    assert sizes == [2400, 900]

    # 스타일 지우기: the paragraphs move to the replacement; 바탕글 has no delete
    press(chrome, "F6", 117)
    chrome.wait("!!document.querySelector('#style-dialog[open]')")
    set_field(chrome, "#sd-list", str(n))
    click(chrome, "#sd-delete")
    chrome.wait("!!document.querySelector('#style-delete-dialog[open]')")
    assert "2개" in chrome.js("document.querySelector('#style-delete-dialog .note').textContent")
    set_field(chrome, "#sdel-repl", "1")
    click(chrome, "#style-delete-dialog-ok")
    close(chrome, "#style-delete-dialog")
    click(chrome, "#sd-close")
    close(chrome, "#style-dialog")
    sts = chrome.js("editor.doc.sections[0].paragraphs.slice(0, 2).map(p => p.st)")
    assert sts == [1, 1]
    assert chrome.js(f"editor.doc.styles[{n}].deleted") is True
    assert chrome.js("[...document.querySelectorAll('#fmt-style option')].every(o => o.value !== '%d')" % n)
    page.save()
    got = read(path, hwp)
    assert len(got["styles"]) == n and [p["st"] for p in got["sections"][0]["paragraphs"][:2]] == [1, 1]
    # the editor read the document again: no deleted entries, saved and clean
    chrome.wait(f"editor.doc.styles.length === {n}")
    assert chrome.js("editor.dirty") is False
    assert page.errors() == []


# -- 문단 테두리/배경 --------------------------------------------------------------------------------------------


@FORMATS
def test_paragraph_border_dialog_draws_and_saves(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "pb", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    assert pbox_count(chrome) == 0
    page.click(*page.line_point("s0", 0))
    page.key("ArrowDown", shift=True)  # paragraphs 0 and 1
    open_dialog(chrome, "#fmt-paradlg", "#para-dialog")
    tab(chrome, "para-dialog", 1)
    set_field(chrome, "#pdb-all-type", "DASH")
    set_field(chrome, "#pdb-all-width", "0.5")
    set_field(chrome, "#pdb-all-color", "#0000ff")
    click(chrome, "#pdb-all-set")
    set_field(chrome, "#pdb-fill", "#ffffcc")
    set_field(chrome, "#pd-off-left", "2")
    set_field(chrome, "#pd-off-top", "1")
    check_field(chrome, "#pd-connect", True)
    click(chrome, "#para-dialog-ok")
    close(chrome, "#para-dialog")
    ps = chrome.js("editor.doc.paraShapes[editor.doc.sections[0].paragraphs[0].ps]")
    assert ps["borderConnect"] is True and ps["borderOffset"][0] == 567 and ps["borderOffset"][2] == 283
    bf = chrome.js(f"editor.doc.borderFills[{ps['borderFill']}]")
    assert bf["fill"] == "#FFFFCC" and bf["sides"]["left"] == {"type": "DASH", "width": 0.5, "color": "#0000FF"}
    assert chrome.js("editor.doc.sections[0].paragraphs[1].ps") == chrome.js("editor.doc.sections[0].paragraphs[0].ps")
    # two connected paragraphs make one box (a table follows, which has none)
    assert pbox_count(chrome) == 1
    chrome.wait("document.querySelector('.page svg.content').innerHTML.includes('#FFFFCC')")
    # the dialog shows what is there now, and none removes it again
    open_dialog(chrome, "#fmt-paradlg", "#para-dialog")
    tab(chrome, "para-dialog", 1)
    assert chrome.js("document.querySelector('#pdb-left-type').value") == "DASH"
    assert chrome.js("document.querySelector('#pd-connect').checked") is True
    set_field(chrome, "#pdb-all-type", "NONE")
    click(chrome, "#pdb-all-set")
    check_field(chrome, "#pdb-fill-none", True)
    click(chrome, "#para-dialog-ok")
    close(chrome, "#para-dialog")
    assert pbox_count(chrome) == 0
    page.key("z", mod=True)
    assert pbox_count(chrome) == 1
    page.save()
    got = read(path, hwp)
    ps = got["paraShapes"][got["sections"][0]["paragraphs"][0]["ps"]]
    assert ps["borderConnect"] is True and ps["borderOffset"] == [567, 0, 283, 0]
    assert got["borderFills"][ps["borderFill"]]["fill"] == "#FFFFCC"
    assert page.errors() == []


# -- 글자 테두리/음영 --------------------------------------------------------------------------------------------


@FORMATS
def test_character_border_and_shade(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "cb", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}, {list: 's0', para: 0, off: 3}); 1")
    open_dialog(chrome, "#fmt-chardlg", "#char-dialog")
    tab(chrome, "char-dialog", 1)
    set_field(chrome, "#cdb-all-type", "SOLID")
    set_field(chrome, "#cdb-all-width", "0.4")
    set_field(chrome, "#cdb-all-color", "#ff0000")
    click(chrome, "#cdb-all-set")
    click(chrome, "#char-dialog-tab0")
    check_field(chrome, "#cd-shade-none", False)
    set_field(chrome, "#cd-shade", "#99ccff")
    click(chrome, "#char-dialog-ok")
    close(chrome, "#char-dialog")
    cs = chrome.js("editor.doc.charShapes[editor.doc.sections[0].paragraphs[0].items.find(i => 't' in i).cs]")
    assert cs["shade"] == "#99CCFF" and cs["borderFill"] > 0
    bf = chrome.js(f"editor.doc.borderFills[{cs['borderFill']}]")
    assert bf["sides"]["top"] == {"type": "SOLID", "width": 0.4, "color": "#FF0000"}
    # drawn: a red box and the shade colour
    chrome.wait("document.querySelector('.page svg.content').innerHTML.includes('stroke=\"#FF0000\"')")
    assert "#99CCFF" in chrome.js("document.querySelector('.page svg.content').innerHTML")
    # the second tab starts from what the text has now
    chrome.js("editor.setSel({list: 's0', para: 0, off: 1}, {list: 's0', para: 0, off: 1}); 1")
    open_dialog(chrome, "#fmt-chardlg", "#char-dialog")
    tab(chrome, "char-dialog", 1)
    assert chrome.js("document.querySelector('#cdb-top-color').value") == "#ff0000"
    click(chrome, "#char-dialog-cancel")
    close(chrome, "#char-dialog")
    page.save()
    got = read(path, hwp)
    saved = got["charShapes"][text_cs(got["sections"][0]["paragraphs"][0])]
    assert saved["shade"] == "#99CCFF" and got["borderFills"][saved["borderFill"]]["sides"]["left"]["color"] == "#FF0000"
    assert page.errors() == []


# -- 쪽 테두리/배경 ---------------------------------------------------------------------------------------------


@FORMATS
def test_page_border_dialog(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "pg", hwp)
    page = Page(chrome, server, many(path, hwp))
    assert chrome.js("editor.layout.pages.length") >= 3
    flat = """(async (i) => { const L = await import('/js/layout.js');
      return L.flatten(editor.layout.pages[i], editor.env).filter(e => e.k === 'pageBorder').length; })"""
    open_dialog(chrome, "#pg-border", "#pageborder-dialog")
    set_field(chrome, "#pb-all-type", "DOUBLE_SLIM")
    set_field(chrome, "#pb-all-width", "0.5")
    set_field(chrome, "#pb-all-color", "#008000")
    click(chrome, "#pb-all-set")
    set_field(chrome, "#pb-fill", "#eeffee")
    tab(chrome, "pageborder-dialog", 1)
    set_field(chrome, "#pb-pos", "CONTENT")
    check_field(chrome, "#pb-header", True)
    set_field(chrome, "#pb-off-left", "3")
    set_field(chrome, "#pb-area", "BORDER")
    set_field(chrome, "#pb-off-top", "-1")
    click(chrome, "#pageborder-dialog-ok")
    assert chrome.js("!!document.querySelector('#pageborder-dialog[open]')")  # the browser refuses a negative gap
    assert chrome.js("editor.doc.sections[0].pageBorder.BOTH.borderFill") == 1
    set_field(chrome, "#pb-off-top", "4")
    click(chrome, "#pageborder-dialog-ok")
    close(chrome, "#pageborder-dialog")
    pb = chrome.js("editor.doc.sections[0].pageBorder")
    for key in ("BOTH", "EVEN", "ODD"):
        e = pb[key]
        assert (e["textBorder"], e["headerInside"], e["fillArea"], e["offset"][0], e["offset"][2]) == ("CONTENT", True, "BORDER", 850, 1134)
    bf = chrome.js(f"editor.doc.borderFills[{pb['BOTH']['borderFill']}]")
    assert bf["fill"] == "#EEFFEE" and bf["sides"]["bottom"]["type"] == "DOUBLE_SLIM"
    assert [chrome.js(f"({flat})({i})") for i in range(3)] == [1, 1, 1]
    chrome.wait("document.querySelector('.page svg.content').innerHTML.includes('#EEFFEE')")

    # odd pages only get another look; the first page can be left out
    open_dialog(chrome, "#pg-border", "#pageborder-dialog")
    set_field(chrome, "#pb-apply", "ODD")
    set_field(chrome, "#pb-all-type", "SOLID")
    set_field(chrome, "#pb-all-color", "#ff00ff")
    click(chrome, "#pb-all-set")
    check_field(chrome, "#pb-first", False)
    click(chrome, "#pageborder-dialog-ok")
    close(chrome, "#pageborder-dialog")
    pb = chrome.js("editor.doc.sections[0].pageBorder")
    assert pb["ODD"]["borderFill"] != pb["BOTH"]["borderFill"] and pb["EVEN"]["borderFill"] == pb["BOTH"]["borderFill"]
    hiding = chrome.js("editor.doc.sections[0].paragraphs[0].items.filter(i => i.kind === 'pageHiding').map(i => i.hide)")
    assert hiding and hiding[0]["border"] is True and hiding[0]["fill"] is True
    assert [chrome.js(f"({flat})({i})") for i in range(3)] == [0, 1, 1]  # page 1 hides border and background
    page.save()
    got = read(path, hwp)
    gb = got["sections"][0]["pageBorder"]
    assert gb["ODD"]["borderFill"] == pb["ODD"]["borderFill"] and gb["EVEN"]["borderFill"] == pb["EVEN"]["borderFill"]
    assert got["borderFills"][gb["ODD"]["borderFill"]]["sides"]["top"]["color"] == "#FF00FF"
    assert any(i.get("kind") == "pageHiding" for i in got["sections"][0]["paragraphs"][0]["items"])
    # the dialog starts from the first page's setting (not shown)
    open_dialog(chrome, "#pg-border", "#pageborder-dialog")
    assert chrome.js("document.querySelector('#pb-first').checked") is False
    click(chrome, "#pageborder-dialog-cancel")
    close(chrome, "#pageborder-dialog")
    assert page.errors() == []
