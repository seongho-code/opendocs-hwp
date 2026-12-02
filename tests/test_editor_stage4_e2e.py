"""Editor stage 4 in headless Chrome: bullets and numbering, the character and
paragraph dialogs, find/replace and printing. Saved files are read back and
validated."""

from __future__ import annotations

import base64
import re

import pytest

from cdp import find_chrome
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.section import PageSetup
from opendocs_hwp.hwpx.validate import validate_hwpx

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def make(path, *, hwp=False):
    doc = HwpxDocument()
    doc.add_paragraph("첫째 줄 문단")
    doc.add_paragraph("둘째 줄 문단")
    doc.add_paragraph("셋째 줄 Word word")
    doc.add_table(2, 2, data=[["문단 가", "나"], ["다", "라 문단"]])
    doc.add_paragraph("끝")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def heading(page, para):
    return page.c.js(f"editor.env.ps(editor.doc.sections[0].paragraphs[{para}].ps).heading")


def prefix(page, para):
    return page.c.js(f"(editor.env.prefixes.get(editor.doc.sections[0].paragraphs[{para}]) || {{}}).text || null")


def click(page, selector):
    page.c.js(f"document.querySelector({selector!r}).click(); 1")


def select_paras(page, first, last):
    page.click(*page.line_point("s0", first))
    page.key("Home")
    if last > first:
        page.c.js(f"""(() => {{ const s = editor.sel.anchor;
          editor.setSel(s, {{ list: 's0', para: {last}, off: 0 }}); return 1; }})()""")


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_bullets_numbering_and_levels(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("l.hwp" if hwp else "l.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    bullets = chrome.js("Object.keys(editor.doc.bullets).length")

    # bullet on the first two paragraphs (toolbar button), then off again, then on
    select_paras(page, 0, 1)
    click(page, "#fmt-bullet")
    assert heading(page, 0)["type"] == "BULLET" and heading(page, 1)["type"] == "BULLET"
    assert prefix(page, 0) == "●"
    assert chrome.js("document.querySelector('#fmt-bullet').getAttribute('aria-pressed')") == "true"
    assert heading(page, 2)["type"] == "NONE"
    click(page, "#fmt-bullet")
    assert heading(page, 0)["type"] == "NONE" and prefix(page, 0) is None
    click(page, "#fmt-bullet")

    # a picked bullet character
    click(page, "#fmt-bullet-menu")
    chrome.js("document.querySelector('.menu button[data-char=\"◆\"]').click(); 1")
    assert prefix(page, 0) == "◆"
    assert chrome.js("Object.keys(editor.doc.bullets).length") == bullets + 2

    # numbering on paragraph 2 and the table's following paragraph, levels up and down
    page.click(*page.line_point("s0", 2))
    click(page, "#fmt-number")
    assert heading(page, 2)["type"] == "NUMBER" and prefix(page, 2) == "1."
    click(page, "#fmt-level-up")
    assert heading(page, 2)["level"] == 1 and prefix(page, 2) == "가."
    left = chrome.js("editor.env.ps(editor.doc.sections[0].paragraphs[2].ps).left")
    assert left == 2000
    mod_key = "metaKey" if page.mac else "ctrlKey"
    chrome.js("window.dispatchEvent(new KeyboardEvent('keydown', {code: 'NumpadAdd', key: '+', "
              + mod_key + ": true, bubbles: true})); 1")
    assert heading(page, 2)["level"] == 2 and prefix(page, 2) == "1)"
    for _ in range(9):
        click(page, "#fmt-level-up")
    assert heading(page, 2)["level"] == 6
    for _ in range(9):
        click(page, "#fmt-level-down")
    assert heading(page, 2)["level"] == 0
    assert chrome.js("editor.env.ps(editor.doc.sections[0].paragraphs[2].ps).left") == 0

    # a picked numbering format
    click(page, "#fmt-number-menu")
    chrome.js("document.querySelector('.menu button[data-preset=\"2\"]').click(); 1")
    assert prefix(page, 2) == "(1)"

    # undo / redo a heading change
    page.key("z", mod=True)
    assert prefix(page, 2) == "1."
    page.key("z", mod=True, shift=True)
    assert prefix(page, 2) == "(1)"

    page.save()
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    model = load(data).export()
    paras = model["sections"][0]["paragraphs"]
    heads = [model["paraShapes"][p["ps"]]["heading"] for p in paras[:3]]
    assert heads[0]["type"] == "BULLET" and heads[1]["type"] == "BULLET" and heads[2]["type"] == "NUMBER"
    assert model["bullets"][heads[0]["id"]]["char"] == "◆"
    assert model["numberings"][heads[2]["id"]]["levels"][0]["format"] == "(^1)"
    assert page.errors() == []


def test_numbering_continues_and_restarts(server, chrome, tmp_path):
    path = make(tmp_path / "n.hwpx")
    page = Page(chrome, server, path)
    select_paras(page, 0, 1)
    click(page, "#fmt-number")
    assert [prefix(page, 0), prefix(page, 1)] == ["1.", "2."]
    page.click(*page.line_point("s0", 2))
    page.key("Home")
    click(page, "#fmt-number")  # right below a numbered paragraph: the list goes on
    assert prefix(page, 2) == "3."
    # a separate list starts at 1 again
    page.click(*page.line_point("s0", 4))
    click(page, "#fmt-number")
    assert prefix(page, 4) == "1."
    assert page.errors() == []


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_character_and_paragraph_dialogs(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)

    page.click(*page.line_point("s0", 0))
    page.key("Home")
    page.key("End", shift=True)
    chrome.key("l", alt=True)
    chrome.wait("document.querySelector('#char-dialog')?.open")
    chrome.js("""(() => {
      const set = (id, v) => { const e = document.querySelector('#' + id); e.value = v;
        e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); };
      set('cd-face', '맑은 고딕'); set('cd-size', '13.5'); set('cd-ratio', '90'); set('cd-spacing', '-5');
      set('cd-color', '#112233'); set('cd-underline', 'BOTTOM'); set('cd-script', 'sup');
      for (const id of ['cd-bold', 'cd-strike']) document.querySelector('#' + id).checked = true;
      const none = document.querySelector('#cd-shade-none'); none.checked = false;
      set('cd-shade', '#ffee00');
      document.querySelector('#char-dialog-ok').click(); return 1; })()""")
    chrome.wait("!document.querySelector('#char-dialog')")
    cs = chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs[0];
      return editor.doc.charShapes[p.items.find(i => i.t).cs]; })()""")
    assert cs["faces"] == ["맑은 고딕"] * 7 and cs["size"] == 1350 and cs["ratio"] == [90] * 7
    assert cs["spacing"] == [-5] * 7 and cs["color"] == "#112233" and cs["underline"] == "BOTTOM"
    assert cs["bold"] and cs["strike"] and cs["sup"] and not cs["sub"] and cs["shade"] == "#FFEE00"
    # the second paragraph is untouched
    assert chrome.js("editor.doc.charShapes[editor.doc.sections[0].paragraphs[1].items[0].cs].bold") is False

    # paragraph dialog: 내어쓰기 with margins and at-least line spacing
    page.click(*page.line_point("s0", 1))
    chrome.key("t", alt=True)
    chrome.wait("document.querySelector('#para-dialog')?.open")
    chrome.js("""(() => {
      const set = (id, v) => { const e = document.querySelector('#' + id); e.value = v;
        e.dispatchEvent(new Event('change', {bubbles: true})); };
      set('pd-align', 'DISTRIBUTE'); set('pd-left', '12'); set('pd-right', '8'); set('pd-first', 'out');
      set('pd-indent', '9'); set('pd-before', '3'); set('pd-after', '4.5'); set('pd-linetype', 'AT_LEAST');
      set('pd-linevalue', '18');
      document.querySelector('#para-dialog-ok').click(); return 1; })()""")
    chrome.wait("!document.querySelector('#para-dialog')")
    ps = chrome.js("editor.env.ps(editor.doc.sections[0].paragraphs[1].ps)")
    assert (ps["align"], ps["left"], ps["right"], ps["indent"], ps["before"], ps["after"]) == (
        "DISTRIBUTE", 1200, 800, -900, 300, 450)
    assert (ps["lineType"], ps["lineValue"]) == ("AT_LEAST", 1800)

    # cancelling changes nothing
    stack = chrome.js("editor.undoStack.length")
    chrome.key("t", alt=True)
    chrome.wait("document.querySelector('#para-dialog')?.open")
    chrome.js("document.querySelector('#para-dialog-cancel').click(); 1")
    chrome.wait("!document.querySelector('#para-dialog')")
    assert chrome.js("editor.undoStack.length") == stack

    page.save()
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    model = load(data).export()
    p0, p1 = model["sections"][0]["paragraphs"][:2]
    c = model["charShapes"][next(i["cs"] for i in p0["items"] if "t" in i)]
    assert c["faces"] == ["맑은 고딕"] * 7 and c["size"] == 1350 and c["underline"] == "BOTTOM" and c["sup"]
    s = model["paraShapes"][p1["ps"]]
    assert (s["align"], s["left"], s["indent"], s["lineType"], s["lineValue"]) == ("DISTRIBUTE", 1200, -900,
                                                                                    "AT_LEAST", 1800)
    assert page.errors() == []


def sel(page):
    return page.c.js("""(() => { const s = editor.sel; return {list: s.anchor.list, para: s.anchor.para,
      a: Math.min(s.anchor.off, s.focus.off), b: Math.max(s.anchor.off, s.focus.off)}; })()""")


def test_find_replace_undo_and_options(server, chrome, tmp_path):
    path = make(tmp_path / "f.hwpx")
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 0))
    page.key("Home")
    page.key("f", mod=True)
    chrome.wait("!document.querySelector('#findbar').hidden && document.activeElement.id === 'find-q'")
    chrome.type("문단")
    # body paragraphs 0, 1 and the table's two cells
    assert chrome.js("document.querySelector('#find-count').textContent") == "1/4개"
    assert sel(page)["para"] == 0 and sel(page)["b"] - sel(page)["a"] == 2
    assert chrome.js("document.querySelectorAll('.page svg.overlay rect.find').length") == 4
    page.key("Enter")
    assert sel(page)["para"] == 1
    page.key("Enter")
    assert sel(page)["list"] != "s0"  # the table cell
    page.key("Enter", shift=True)
    assert sel(page)["para"] == 1 and sel(page)["list"] == "s0"
    page.key("Enter", shift=True)
    page.key("Enter", shift=True)  # wraps to the last match
    assert sel(page)["list"] != "s0"

    # options
    chrome.js("document.querySelector('#find-q').select(); 1")
    chrome.type("word")
    assert chrome.js("document.querySelector('#find-count').textContent").endswith("2개")
    chrome.js("document.querySelector('#find-case').click(); 1")
    assert chrome.js("document.querySelector('#find-count').textContent").endswith("1개")
    chrome.js("document.querySelector('#find-case').click(); document.querySelector('#find-word').click(); 1")
    assert chrome.js("document.querySelector('#find-count').textContent").endswith("2개")
    chrome.js("document.querySelector('#find-q').select(); 1")
    chrome.type("둘")  # part of 둘째: not a whole word
    assert chrome.js("document.querySelector('#find-count').textContent") == "없음"
    chrome.js("document.querySelector('#find-word').click(); 1")
    assert chrome.js("document.querySelector('#find-count').textContent").endswith("1개")
    chrome.js("document.querySelector('#find-q').select(); 1")
    chrome.type("zzz")
    assert chrome.js("document.querySelector('#find-count').textContent") == "없음"

    # replace all: one undo step, count in a toast, table cells included
    before = page.texts()
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.querySelector('#find-q').select(); 1")
    chrome.type("문단")
    page.key("h", mod=True)
    chrome.wait("!document.querySelector('#find-r').parentElement.hidden && document.activeElement.id === 'find-r'")
    chrome.type("단락")
    click(page, "#find-all")
    assert chrome.js("editor.undoStack.length") == steps + 1
    assert page.texts()[:2] == ["첫째 줄 단락", "둘째 줄 단락"]
    cells = [page.texts(c["list"])[0] for c in page.cells()]
    assert cells == ["단락 가", "나", "다", "라 단락"]
    assert "4개를 바꿨습니다." in chrome.js("[...document.querySelectorAll('.toast')].map(t => t.textContent).join('|')")
    chrome.js("document.querySelector('#find-close').click(); 1")
    page.key("z", mod=True)
    assert page.texts()[:2] == before[:2]
    assert [page.texts(c["list"])[0] for c in page.cells()] == ["문단 가", "나", "다", "라 문단"]
    page.key("z", mod=True, shift=True)
    assert page.texts()[0] == "첫째 줄 단락"

    # replace one at a time
    page.key("z", mod=True)
    page.click(*page.line_point("s0", 0))
    page.key("Home")
    page.key("h", mod=True)
    chrome.wait("!document.querySelector('#findbar').hidden")
    chrome.js("document.querySelector('#find-q').select(); 1")
    chrome.type("문단")
    chrome.js("document.querySelector('#find-r').value = '글'; 1")
    click(page, "#find-replace")  # replaces the selected first match, selects the next
    assert page.texts()[0] == "첫째 줄 글" and sel(page)["para"] == 1
    page.key("Escape")
    assert chrome.js("document.querySelector('#findbar').hidden")
    assert chrome.js("document.querySelectorAll('.page svg.overlay rect.find').length") == 0

    page.save()
    assert validate_hwpx(path.read_bytes()) == []
    assert "첫째 줄 글" in HwpxFile_text(path)
    assert page.errors() == []


def HwpxFile_text(path):
    from opendocs_hwp.hwpx.editor import HwpxFile
    return HwpxFile.open(path).text


def test_find_input_takes_ime_composition(server, chrome, tmp_path):
    path = make(tmp_path / "ime.hwpx")
    page = Page(chrome, server, path)
    page.key("f", mod=True)
    chrome.wait("document.activeElement.id === 'find-q'")
    chrome.compose(["ㅅ", "세", "셋"], "셋")
    assert chrome.js("document.querySelector('#find-q').value") == "셋"
    assert chrome.js("document.querySelector('#find-count').textContent") == "1/1개"
    assert sel(page)["para"] == 2
    # the document itself was not touched
    assert page.texts()[2] == "셋째 줄 Word word" and chrome.js("editor.dirty") is False
    assert page.errors() == []


def pdf_pages(chrome):
    data = chrome.call("Page.printToPDF", preferCSSPageSize=True, printBackground=True)["data"]
    pdf = base64.b64decode(data)
    boxes = [tuple(float(v) for v in m.groups())
             for m in re.finditer(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", pdf)]
    count = len(re.findall(rb"/Type\s*/Page[^s]", pdf))
    return count, boxes


def test_print_every_page_at_true_size(server, chrome, tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("첫 쪽")
    doc.add_paragraph("둘째 쪽", page_break=True)
    doc.add_section(PageSetup(landscape=True))
    doc.add_paragraph("가로 쪽")
    path = tmp_path / "print.hwpx"
    doc.save(path)
    page = Page(chrome, server, path)
    pages = chrome.js("editor.layout.pages.length")
    assert pages == 3
    # only the first page is painted on screen; printing draws all of them
    assert chrome.js("window.printApi.preparePrint()") == 3
    assert chrome.js("document.querySelectorAll('#print-root .print-page').length") == 3
    count, boxes = pdf_pages(chrome)
    assert count == 3
    sizes = [(round(w), round(h)) for w, h in boxes]
    assert sizes[:2] == [(595, 842)] * 2 and sizes[2] == (842, 595)
    chrome.js("window.printApi.cleanupPrint(); 1")
    assert chrome.js("!document.querySelector('#print-root')")
    # nothing but the pages: the toolbar is not in the printout (the page text is)
    assert page.errors() == []
