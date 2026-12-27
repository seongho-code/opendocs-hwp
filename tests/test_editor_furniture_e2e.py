"""Headers, footers, page numbers and notes made in the browser (headless Chrome): the toolbar, the
page number dialog, Ctrl+N N / Ctrl+N E, typing into the new parts, drawing on every page, undo, and the
saved files read back and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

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


def click(chrome, selector: str) -> None:
    chrome.js(f"document.querySelector('{selector}').click(); 1")


def text_of(item: dict) -> str:
    return "|".join("".join(i.get("t", "") for i in p["items"]) for p in item["lists"][0]["paragraphs"])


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


def end_of(chrome, para: int) -> None:
    """The caret at the end of paragraph ``para`` of the body (clicking would depend on the scroll position)."""
    chrome.js(f"""(() => {{ const p = editor.doc.sections[0].paragraphs[{para}];
      editor.setSel({{list: 's0', para: {para}, off: p.items.reduce((n, i) => n + ('t' in i ? i.t.length : 1), 0)}}); }})(); 1""")


def two_pages(page: Page, chrome) -> None:
    page.click(*page.line_point("s0", 1))
    page.key("Enter", mod=True)  # a page break
    assert chrome.js("editor.layout.pages.length") == 2


@FORMATS
def test_header_footer_typed_drawn_on_every_page_and_saved(server, chrome, tmp_path, hwp):
    page = Page(chrome, server, sample(tmp_path / ("hf.hwp" if hwp else "hf.hwpx"), hwp=hwp))
    two_pages(page, chrome)
    assert chrome.js("editor.furnitureState().inHeaderFooter") is False
    assert chrome.js("document.querySelector('#fb-remove').disabled")

    click(chrome, "#fb-header")
    assert chrome.js("editor.sel.focus.list.endsWith(':0') && editor.sel.focus.list.startsWith('~')")
    assert chrome.js("editor.furnitureState().inHeaderFooter")
    chrome.type("머리말 글")
    assert chrome.js("editor.layout.pages.every(p => !!p.header)")
    chrome.wait("[...document.querySelectorAll('.page svg.content')].every(s => s.textContent.includes('머리말'))")

    # a footer for odd pages only: the second page (even) has none
    chrome.js("editor.setSel(editor.firstPos('s0')); document.querySelector('#fb-apply').value = 'ODD'; 1")
    click(chrome, "#fb-footer")
    chrome.type("홀수 꼬리말")
    assert chrome.js("editor.layout.pages.map(p => !!p.footer)") == [True, False]

    # asking again for a header that exists only moves the caret into it
    chrome.js("editor.setSel(editor.firstPos('s0')); document.querySelector('#fb-apply').value = 'BOTH'; 1")
    before = chrome.js(f"{KINDS}('header').length")
    click(chrome, "#fb-header")
    assert chrome.js(f"{KINDS}('header').length") == before == 1
    assert chrome.js("editor.furnitureState().inHeaderFooter")

    page.save()
    model = read(tmp_path / ("hf.hwp" if hwp else "hf.hwpx"), hwp)
    assert [text_of(h) for h in kinds(model, "header")] == ["머리말 글"]
    assert [(f["apply"], text_of(f)) for f in kinds(model, "footer")] == [("ODD", "홀수 꼬리말")]

    # edit the saved header again (keys instead of tmps), then save once more
    chrome.js("editor.setSel(editor.lastPos(editor.sel.focus.list)); 1")
    chrome.type("!")
    page.save()
    assert [text_of(h) for h in kinds(read(tmp_path / ("hf.hwp" if hwp else "hf.hwpx"), hwp), "header")] == ["머리말 글!"]

    # delete the header from inside; undo brings it back, redo removes it
    click(chrome, "#fb-remove")
    assert chrome.js(f"{KINDS}('header').length") == 0
    assert chrome.js("!editor.furnitureState().inHeaderFooter")
    page.key("z", mod=True)
    assert chrome.js(f"{KINDS}('header').length") == 1
    page.key("z", mod=True, shift=True)
    assert chrome.js(f"{KINDS}('header').length") == 0
    page.save()
    assert kinds(read(tmp_path / ("hf.hwp" if hwp else "hf.hwpx"), hwp), "header") == []
    assert page.errors() == []


def test_insert_header_is_undone_in_two_steps(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "undo.hwpx"))
    click(chrome, "#fb-header")
    chrome.type("가나")
    page.key("z", mod=True)
    assert chrome.js(f"{KINDS}('header').length") == 1 and "가나" not in chrome.js(f"{KINDS}('header')[0].lists[0].paragraphs[0].items.map(i => i.t || '').join('')")
    page.key("z", mod=True)
    assert chrome.js(f"{KINDS}('header').length") == 0
    assert chrome.js("editor.sel.focus.list") == "s0"
    page.key("z", mod=True, shift=True)
    assert chrome.js(f"{KINDS}('header').length") == 1


@FORMATS
def test_page_number_dialog_replaces_and_saves(server, chrome, tmp_path, hwp):
    path = tmp_path / ("pn.hwp" if hwp else "pn.hwpx")
    page = Page(chrome, server, sample(path, hwp=hwp))
    two_pages(page, chrome)

    def fill(pos: str, fmt: str, side: str) -> None:
        click(chrome, "#fb-pagenum")
        chrome.wait("!!document.querySelector('dialog.form')")
        chrome.js(f"""(() => {{ const d = document.querySelector('dialog.form');
          d.querySelector('[name=pos]').value = '{pos}'; d.querySelector('[name=format]').value = '{fmt}';
          d.querySelector('[name=side]').value = '{side}'; d.querySelector('button.primary').click(); }})(); 1""")
        chrome.wait("!document.querySelector('dialog.form')")

    fill("TOP_RIGHT", "ROMAN_CAPITAL", "dash")
    pn = chrome.js(f"{KINDS}('pageNum')")
    assert len(pn) == 1 and (pn[0]["pos"], pn[0]["format"], pn[0]["sideChar"]) == ("TOP_RIGHT", "ROMAN_CAPITAL", "-")
    assert chrome.js("editor.layout.pages.every(p => !!p.pageNum)")
    texts = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return editor.layout.pages.map(p => L.flatten(p, editor.env).filter(e => e.k === 'text').map(e => e.text)); })()""")
    assert texts == [["- I -"], ["- II -"]]
    # the caret did not move into the control
    assert chrome.js("editor.sel.focus.list") == "s0"

    fill("BOTTOM_LEFT", "DIGIT", "none")  # replaces the first one
    pn = chrome.js(f"{KINDS}('pageNum')")
    assert len(pn) == 1 and (pn[0]["pos"], pn[0]["format"], pn[0]["sideChar"]) == ("BOTTOM_LEFT", "DIGIT", "")
    page.save()
    pn = kinds(read(path, hwp), "pageNum")
    assert len(pn) == 1 and (pn[0]["pos"], pn[0]["format"], pn[0]["sideChar"]) == ("BOTTOM_LEFT", "DIGIT", "")

    # undo goes back to the roman number; "쪽 번호 없음" removes it
    page.key("z", mod=True)
    assert chrome.js(f"{KINDS}('pageNum')[0].format") == "ROMAN_CAPITAL"
    fill("NONE", "DIGIT", "none")
    assert chrome.js(f"{KINDS}('pageNum').length") == 0
    page.save()
    assert kinds(read(path, hwp), "pageNum") == []
    assert page.errors() == []


@FORMATS
def test_footnote_and_endnote_with_the_keyboard(server, chrome, tmp_path, hwp):
    path = tmp_path / ("fn.hwp" if hwp else "fn.hwpx")
    page = Page(chrome, server, sample(path, hwp=hwp))
    page.click(*page.line_point("s0", 1, end=True))
    chrome.key("n", ctrl=True)
    assert chrome.js(f"{KINDS}('footnote').length") == 0  # the first key of the chord does nothing by itself
    chrome.key("n")
    notes = chrome.js(f"{KINDS}('footnote')")
    assert len(notes) == 1 and notes[0]["number"] == 1
    assert chrome.js("editor.sel.focus.list").endswith(":0") and chrome.js("editor.sel.focus.list").startswith("~")
    chrome.type("첫 각주")
    assert text_of(chrome.js(f"{KINDS}('footnote')[0]")).endswith("첫 각주")
    # the note is drawn at the bottom of the page, numbered 1)
    flat = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return L.flatten(editor.layout.pages[0], editor.env).filter(e => e.k === 'line' && e.zone === 'footnote').length; })()""")
    assert flat >= 1
    assert chrome.js("[...editor.env.labels.values()].includes('1)')")

    # a second footnote placed before the first one takes number 1; the old one becomes 2
    end_of(chrome, 0)
    chrome.key("n", ctrl=True)
    chrome.key("n")
    chrome.type("앞 각주")
    nums = chrome.js(f"{KINDS}('footnote').map(n => n.number)")
    assert nums == [1, 1] or nums == [1, 2]
    assert chrome.js("[...editor.env.labels.values()].filter(v => v === '2)').length") == 2  # in the text and in the note

    # an endnote: Ctrl+N, E
    end_of(chrome, 3)
    chrome.key("n", ctrl=True)
    chrome.key("e")
    chrome.type("미주 글")
    assert [text_of(n) for n in chrome.js(f"{KINDS}('endnote')")][0].endswith("미주 글")
    # no note inside a note
    click(chrome, "#fb-footnote")
    assert chrome.js(f"{KINDS}('footnote').length") == 2
    assert chrome.js("document.querySelector('#fb-footnote').disabled")

    page.save()
    model = read(path, hwp)
    foot, end = kinds(model, "footnote"), kinds(model, "endnote")
    assert [text_of(n).split(" ", 1)[1] for n in foot] == ["앞 각주", "첫 각주"] and len(end) == 1
    assert foot[0]["number"] == 1  # the older note keeps its stored number; 한글 renumbers when it lays out the page
    assert text_of(end[0]).endswith("미주 글")
    first = foot[0]["lists"][0]["paragraphs"][0]["items"][0]
    assert (first["kind"], first["numType"], first["suffix"]) == ("autoNum", "FOOTNOTE", ")")

    # delete a note mark in the text: the note goes with it; undo restores it
    end_of(chrome, 3)
    count = chrome.js(f"{KINDS}('endnote').length")
    chrome.js("editor.setSel(editor.lastPos('s0')); 1")
    page.key("Backspace")
    assert chrome.js(f"{KINDS}('endnote').length") == count - 1
    page.key("z", mod=True)
    page.save()
    assert page.errors() == []
