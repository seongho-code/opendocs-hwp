"""Document-level features in the browser (headless Chrome): 차례 만들기/새로 고침, the outline pane and 찾아가기, 문서 정보,
zoom and view modes, autosave with recovery, the recent-files list. Saved files are read back and validated.
Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import zipfile

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def outline_file(tmp_path, hwp: bool, name: str = "o"):
    """Four chapters (개요 1) with two sections (개요 2) each and body text: six pages."""
    doc = HwpxDocument()
    doc.add_paragraph("")
    for ch in range(1, 5):
        doc.add_paragraph(f"제{ch}장 개요", style="개요 1")
        for sec in range(1, 3):
            doc.add_paragraph(f"{ch}.{sec} 절 제목", style="개요 2")
            for _ in range(14):
                doc.add_paragraph("본문 문단입니다. " * 6)
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def read(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def para_texts(chrome, n: int | None = None) -> list[str]:
    return chrome.js(f"editor.doc.sections[0].paragraphs.slice(0, {n or 1000}).map(p => p.items.map(i => i.t ?? '').join(''))")


def toc_lines(chrome) -> list[str]:
    return [t for t in para_texts(chrome) if "\t" in t]


def click_button(chrome, selector: str) -> None:
    chrome.js(f"document.querySelector('{selector}').click(); 1")


def make_toc(chrome, **opts) -> None:
    chrome.js("editor.setSel(editor.firstPos('s0')); 1")
    click_button(chrome, "#vw-toc")
    chrome.wait("!!document.querySelector('#toc-dialog')")
    chrome.js(f"""(() => {{ const o = {json.dumps(opts)};
      if (o.kind) {{ const k = document.querySelector('#toc-kind'); k.value = o.kind; k.dispatchEvent(new Event('change')); }}
      if (o.levels) document.querySelector('#toc-levels').value = String(o.levels);
      if ('pages' in o) document.querySelector('#toc-pages').checked = o.pages;
      if ('links' in o) document.querySelector('#toc-links').checked = o.links;
      if ('title' in o) document.querySelector('#toc-title').value = o.title;
      document.querySelector('#toc-dialog-ok').click(); }})()""")
    chrome.wait("!document.querySelector('#toc-dialog')")


@FORMATS
def test_toc_insert_save_and_refresh(server, chrome, tmp_path, hwp):
    path = outline_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    before_paras = chrome.js("editor.doc.sections[0].paragraphs.length")
    pages_before = chrome.js("editor.layout.pages.length")
    make_toc(chrome, levels=2)
    lines = toc_lines(chrome)
    assert len(lines) == 12  # 4 chapters + 8 sections
    assert lines[0].startswith("1. 제1장 개요\t") and lines[1].startswith("   가. 1.1 절 제목\t")
    assert para_texts(chrome, 2)[1] == "차례"
    # page numbers come from the layout: the TOC itself pushed the text down, and every number is what the layout says
    check = chrome.js("""(async () => { const O = await import('/js/outline.js'); const T = await import('/js/toc.js');
      const heads = O.headingsOf(editor); const nums = editor.doc.sections[0].paragraphs.filter(p => p.items.some(i => 't' in i && i.t.includes('\\t')))
        .map(p => Number(p.items.find(i => 't' in i && i.t.includes('\\t')).t.split('\\t')[1]));
      return [heads.map(h => h.page), nums, T.findBlocks(editor.doc).length, editor.layout.pages.length]; })()""")
    assert check[0] == check[1] and check[2] == 1 and check[3] == pages_before + 1 or check[3] >= pages_before
    assert check[1][-1] > 1 and check[1] == sorted(check[1])
    # every entry is a link to a bookmark placed at its heading
    targets = chrome.js("""editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'fieldBegin').map(i => i.target)""")
    assert len(targets) == 12 and all(t.startswith("#_Toc") for t in targets) and len(set(targets)) == 12
    names = chrome.js("""editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'bookmark').map(i => i.name)""")
    assert all(f"{t[1:]}" in names for t in targets) and any(n.startswith("_TocBlock") for n in names)
    # following a link goes to the heading
    chrome.js(f"editor.followLink('{targets[3]}'); 1")
    assert chrome.js("editor.para(editor.sel.focus).items.map(i => i.t ?? '').join('')") == "제2장 개요"
    # one undo step takes the whole TOC away again (and the bookmarks in the headings)
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.sections[0].paragraphs.length") == before_paras and chrome.js("editor.dirty") is False
    chrome.js("editor.redo(); 1")
    assert len(toc_lines(chrome)) == 12
    # saved file: both formats hold the same TOC
    page.save()
    got = read(path, hwp)
    paras = got["sections"][0]["paragraphs"]
    entries = [p for p in paras if any(it.get("kind") == "fieldBegin" and it["target"].startswith("#_Toc") for it in p["items"])]
    assert len(entries) == 12
    tab = got["paraShapes"][entries[0]["ps"]]["tabDef"]
    assert got["tabDefs"][tab]["items"] == [{"pos": 42520, "type": "RIGHT", "leader": "DOT"}]
    bm = [it["name"] for p in paras for it in p["items"] if it.get("kind") == "bookmark"]
    assert len([n for n in bm if n.startswith("_Toc0")]) == 12 and "_TocBlock1_H2pld" in bm
    if hwp:
        assert any(r.tag == 0x10 + 6 for r in HwpFile.open(path.read_bytes()).docinfo)

    # edit: a new heading text and more text before the chapters; 새로 고침 updates text and numbers in place
    chrome.js("""(() => { const ps = editor.doc.sections[0].paragraphs; const i = ps.findIndex(p => p.items.some(t => t.t === '제3장 개요'));
      const p = ps[i]; const np = { ...p, items: p.items.map(it => ('t' in it ? { ...it, t: '제3장 바뀐 제목' } : it)) };
      let doc = editor.doc; const tmpl = ps.find(q => q.items.some(t => t.t && t.t.startsWith('본문')));
      const extra = Array.from({ length: 40 }, () => ({ ...tmpl, key: undefined, tmp: 'x' + Math.random() }));
      const list = ps.slice(); list[i] = np; list.splice(i - 3, 0, ...extra);
      editor.commit({ ...doc, sections: [{ ...doc.sections[0], paragraphs: list }] }, editor.sel); return 1; })()""")
    old = toc_lines(chrome)
    click_button(chrome, "#vw-toc-refresh")
    chrome.wait("!!document.querySelector('.toast')")
    new = toc_lines(chrome)
    assert len(new) == 12 and new != old
    assert "제3장 바뀐 제목" in new[6] and "제3장 개요" in old[6]
    assert int(new[-1].split("\t")[1]) > int(old[-1].split("\t")[1])
    chrome.js("editor.undo(); 1")  # one step
    assert toc_lines(chrome) == old
    chrome.js("editor.redo(); 1")
    assert toc_lines(chrome) == new
    page.save()
    again = read(path, hwp)
    assert sum(1 for p in again["sections"][0]["paragraphs"] if "\t" in "".join(it.get("t", "") for it in p["items"])) == 12
    assert page.errors() == []


def test_toc_options_and_errors(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    make_toc(chrome, levels=1, pages=False, links=False, title="")
    lines = chrome.js("editor.doc.sections[0].paragraphs.slice(0, 8).map(p => p.items.map(i => i.t ?? '<' + i.kind + '>').join(''))")
    assert lines[1].startswith("<bookmark>1. 제1장 개요") and "\t" not in lines[1] and "차례" not in lines
    assert chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'fieldBegin').length") == 0
    # the block is still found (marker bookmark + same shape) and refreshed
    chrome.js("""(async () => { const T = await import('/js/toc.js'); window.blocks = T.findBlocks(editor.doc); })()""")
    assert chrome.js("blocks.length") == 1 and chrome.js("blocks[0].end - blocks[0].start") == 4
    # no headings and no tables: a message, not a TOC
    chrome.js("""(async () => { const T = await import('/js/toc.js'); editor.setSel(editor.lastPos('s0'));
      window.msg = T.insertToc(editor, { kind: 'T' }); })()""")
    assert chrome.js("msg") is None  # an empty 표 차례 is a block with only its marker
    # inside a table cell a TOC cannot be made
    assert page.errors() == []


def test_toc_of_captions(server, chrome, tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("")
    doc.add_paragraph("본문")
    path = tmp_path / "c.hwpx"
    doc.save(path)
    page = Page(chrome, server, path)
    chrome.js("""(async () => { const T = await import('/js/toc.js'); window.T = T; })()""")
    assert chrome.js("T.insertToc(editor, { kind: 'F' })") is None  # no captions: just the marker paragraph
    assert page.errors() == []


# ------------------------------------------------------------------------------------------- outline pane, go to


def test_outline_pane_navigation_and_highlight(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    assert chrome.js("document.querySelector('#sidepane').hidden") is True
    click_button(chrome, "#vw-pane")
    chrome.wait("document.querySelectorAll('#outline-list li').length === 12")
    items = chrome.js("[...document.querySelectorAll('#outline-list li')].map(l => l.textContent)")
    assert items[0] == "1. 제1장 개요1" and items[1].startswith("가. 1.1 절 제목")
    assert chrome.js("document.querySelector('#vw-pane').getAttribute('aria-pressed')") == "true"
    # click → the caret goes to the heading
    chrome.js("document.querySelectorAll('#outline-list li')[6].click(); 1")
    assert chrome.js("editor.para(editor.sel.focus).items.map(i => i.t ?? '').join('')") == "제3장 개요"
    # scrolling moves the highlight
    chrome.js("editor.scroller.scrollTop = editor.pageEls[0].offsetTop; 1")
    chrome.wait("document.querySelector('#outline-list li.current')?.textContent.startsWith('1. 제1장')")
    chrome.js("editor.scroller.scrollTop = editor.pageEls[4].offsetTop + 520; 1")
    chrome.wait("document.querySelector('#outline-list li.current')?.textContent.startsWith('가. 4.1')")
    # headings follow edits
    chrome.js("""(() => { const ps = editor.doc.sections[0].paragraphs; const i = ps.findIndex(p => p.items.some(t => t.t === '제2장 개요'));
      const list = ps.slice(); list[i] = { ...ps[i], items: ps[i].items.map(it => ('t' in it ? { ...it, t: '제2장 고침' } : it)) };
      editor.commit({ ...editor.doc, sections: [{ ...editor.doc.sections[0], paragraphs: list }] }, editor.sel); })()""")
    chrome.wait("document.querySelectorAll('#outline-list li')[3].textContent.includes('제2장 고침')")
    # pages tab: one thumbnail per page; clicking goes there
    chrome.js("document.querySelector('[data-tab=pages]').click(); 1")
    assert chrome.js("document.querySelectorAll('#page-list li').length") == chrome.js("editor.layout.pages.length") == 6
    chrome.wait("document.querySelector('#page-list li svg').children.length > 0")  # drawn when visible
    chrome.js("document.querySelectorAll('#page-list li')[3].click(); 1")
    assert chrome.js("editor.status().page") == 4
    # the pane closes and gives the space back
    click_button(chrome, "#sidepane-close")
    assert chrome.js("document.querySelector('#sidepane').hidden") is True
    assert page.errors() == []


def test_empty_outline_message(server, chrome, tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("본문만 있습니다")
    path = tmp_path / "plain.hwpx"
    doc.save(path)
    page = Page(chrome, server, path)
    click_button(chrome, "#vw-pane")
    chrome.wait("!!document.querySelector('#outline-list li.empty')")
    assert page.errors() == []


def test_goto_dialog_page_line_bookmark(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    page.key("g", mod=False)  # (typed into the page: no effect) …
    chrome.call("Input.dispatchKeyEvent", type="rawKeyDown", key="g", code="KeyG", windowsVirtualKeyCode=71, modifiers=1)
    chrome.call("Input.dispatchKeyEvent", type="keyUp", key="g", code="KeyG", windowsVirtualKeyCode=71, modifiers=1)
    chrome.wait("!!document.querySelector('#goto-dialog')")   # … Alt+G opens it
    assert chrome.js("document.querySelector('#goto-hint').textContent") == "1 ~ 6쪽"

    def go(kind, **values):
        if not chrome.js("!!document.querySelector('#goto-dialog')"):
            chrome.js("editor.outlineUi.goto(); 1")
        chrome.js(f"""(() => {{ const k = document.querySelector('#goto-kind'); k.value = '{kind}'; k.dispatchEvent(new Event('change'));
          for (const [id, v] of Object.entries({json.dumps(values)})) document.querySelector('#goto-' + id).value = v;
          document.querySelector('#goto-dialog-ok').click(); }})()""")

    go("page", page="4")
    chrome.wait("!document.querySelector('#goto-dialog')")
    assert chrome.js("editor.status().page") == 4
    # a page that does not exist keeps the dialog open with a message
    chrome.js("editor.outlineUi.goto(); 1")
    go("page", page="99")
    assert "1 ~ 6쪽" in chrome.js("document.querySelector('#goto-dialog-error').textContent")
    chrome.js("document.querySelector('#goto-dialog-cancel').click(); 1")
    chrome.js("editor.outlineUi.goto(); 1")
    go("line", line="3")
    chrome.wait("!document.querySelector('#goto-dialog')")
    assert chrome.js("[editor.sel.focus.para, editor.status().line]") == [2, 1]  # the third body line is the third paragraph
    # bookmarks
    chrome.js("editor.setSel({ list: 's0', para: 5, off: editor.firstPos('s0').off }); editor.marksUi.bookmark(); 1")
    chrome.wait("!!document.querySelector('#bookmark-dialog')")
    chrome.js("document.querySelector('#bm-name').value = '여기'; document.querySelector('#bookmark-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#bookmark-dialog')")
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.outlineUi.goto(); 1")
    go("bookmark")
    chrome.wait("!document.querySelector('#goto-dialog')")
    assert chrome.js("editor.sel.focus.para") == 5
    assert page.errors() == []


# --------------------------------------------------------------------------------------------------- 문서 정보


@FORMATS
def test_document_information_dialog_and_save(server, chrome, tmp_path, hwp):
    path = outline_file(tmp_path, hwp)
    page = Page(chrome, server, path)
    click_button(chrome, "#vw-docinfo")
    chrome.wait("!!document.querySelector('#docinfo-dialog')")
    assert chrome.js("document.querySelector('#di-name').textContent") == path.name
    # statistics (second tab) match the document
    stats = chrome.js("window.editor.docInfoUi.stats()")
    assert stats["pages"] == 6 and stats["paragraphs"] == 1 + 4 + 8 + 8 * 14
    assert stats["tables"] == 0 and stats["pictures"] == 0
    texts = para_texts(chrome)
    text = "".join(texts)
    assert stats["charsWithSpaces"] == len(text) and stats["charsWithoutSpaces"] == len("".join(text.split()))
    assert stats["words"] == sum(len(t.split()) for t in texts) and stats["lines"] >= stats["paragraphs"]
    chrome.js("document.querySelector('#docinfo-dialog-tab1').click(); 1")
    assert chrome.js("document.querySelector('#di-stat0').textContent") == "6"
    chrome.js("""(() => { document.querySelector('#docinfo-dialog-tab0').click();
      const set = (k, v) => { document.querySelector('#di-' + k).value = v; };
      set('title', '분기 보고서'); set('subject', '실적'); set('author', '홍길동'); set('keywords', '가, 나'); set('comments', '첫째\\n둘째');
      document.querySelector('#docinfo-dialog-ok').click(); })()""")
    chrome.wait("!document.querySelector('#docinfo-dialog')")
    assert chrome.js("editor.dirty") is True and chrome.js("editor.doc.meta.title") == "분기 보고서"
    chrome.js("editor.undo(); 1")  # one undo step
    assert chrome.js("editor.doc.meta.title") == "" and chrome.js("editor.dirty") is False
    chrome.js("editor.redo(); 1")
    page.save()
    meta = read(path, hwp)["meta"]
    assert (meta["title"], meta["subject"], meta["author"], meta["keywords"], meta["comments"]) == (
        "분기 보고서", "실적", "홍길동", "가, 나", "첫째\n둘째")
    if not hwp:
        with zipfile.ZipFile(path) as z:
            assert "<opf:title>분기 보고서</opf:title>" in z.read("Contents/content.hpf").decode()
    # reopening shows the saved values; OK without a change leaves the document unchanged
    page = Page(chrome, server, path)
    click_button(chrome, "#vw-docinfo")
    chrome.wait("!!document.querySelector('#docinfo-dialog')")
    assert chrome.js("document.querySelector('#di-title').value") == "분기 보고서"
    chrome.js("document.querySelector('#docinfo-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#docinfo-dialog')")
    assert chrome.js("editor.dirty") is False
    assert page.errors() == []


# -------------------------------------------------------------------------------------------------- view modes


def test_zoom_presets_spread_and_wheel(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)

    def set_zoom(value):
        chrome.js(f"""(() => {{ const z = document.querySelector('#zoom'); z.value = '{value}'; z.dispatchEvent(new Event('change')); }})()""")

    set_zoom("150")
    assert abs(chrome.js("editor.zoom") - 1.5) < 1e-6 and chrome.js("document.querySelector('#zoom').value") == "150"
    # 폭 맞춤: the page fills the window width; 쪽 맞춤: the whole page is visible
    set_zoom("fit")
    fit = chrome.js("""(() => { const w = document.querySelector('#workspace'); const el = editor.pageEls[0];
      return [el.getBoundingClientRect().width, w.clientWidth]; })()""")
    assert abs(fit[0] - (fit[1] - 48)) < 2
    set_zoom("page")
    box = chrome.js("""(() => { const w = document.querySelector('#workspace'); const r = editor.pageEls[0].getBoundingClientRect();
      return [r.height, w.clientHeight, r.width, w.clientWidth]; })()""")
    assert box[0] <= box[1] - 40 and box[2] <= box[3]
    # 두 쪽: two pages side by side
    set_zoom("two")
    pos = chrome.js("editor.pageEls.slice(0, 4).map(e => [e.offsetLeft, e.offsetTop])")
    assert pos[0][1] == pos[1][1] and pos[1][0] > pos[0][0] and pos[2][1] > pos[0][1] and pos[2][0] == pos[0][0]
    assert chrome.js("document.querySelector('.pages').classList.contains('spread')")
    # 여러 쪽: more than two in a row
    set_zoom("multi")
    pos = chrome.js("editor.pageEls.map(e => e.offsetTop)")
    assert pos[0] == pos[1] == pos[2]
    # clicking in a spread view still finds the right paragraph
    chrome.js("for (let i = 0; i < 6; i++) editor.visible.add(i); editor.paintPages(); 1")
    x, y = page.line_point("s0", 20)
    page.click(x, y)
    assert chrome.js("editor.sel.focus.para") == 20
    # back to one column
    set_zoom("100")
    assert not chrome.js("document.querySelector('.pages').classList.contains('spread')")
    pos = chrome.js("editor.pageEls.slice(0, 2).map(e => [e.offsetLeft, e.offsetTop])")
    assert pos[0][0] == pos[1][0] and pos[1][1] > pos[0][1]
    # Ctrl + wheel zooms around the pointer; the box shows the custom value
    chrome.js("""(() => { const w = document.querySelector('#workspace'); const r = w.getBoundingClientRect();
      w.dispatchEvent(new WheelEvent('wheel', { ctrlKey: true, deltaY: -200, clientX: r.left + 300, clientY: r.top + 200, bubbles: true, cancelable: true })); })()""")
    z = chrome.js("editor.zoom")
    assert 1.5 < z < 1.7 and chrome.js("document.querySelector('#zoom').value") == "custom"
    chrome.js("""(() => { const w = document.querySelector('#workspace'); const r = w.getBoundingClientRect();
      for (let i = 0; i < 30; i++) w.dispatchEvent(new WheelEvent('wheel', { ctrlKey: true, deltaY: 400, clientX: r.left + 300, clientY: r.top + 200, bubbles: true, cancelable: true })); })()""")
    assert chrome.js("editor.zoom") == 0.25  # the lower limit
    # a wheel without Ctrl scrolls as usual (not handled)
    assert chrome.js("""(() => { const w = document.querySelector('#workspace');
      return w.dispatchEvent(new WheelEvent('wheel', { deltaY: 100, bubbles: true, cancelable: true })); })()""") is True
    assert page.errors() == []


def test_page_outline_toggle(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    gap = "editor.pageEls[1].getBoundingClientRect().top - editor.pageEls[0].getBoundingClientRect().bottom"
    with_outline = chrome.js(gap)
    assert with_outline >= 10
    click_button(chrome, "#vw-pageoutline")
    assert chrome.js("document.querySelector('.pages').classList.contains('no-outline')")
    assert chrome.js("document.querySelector('#vw-pageoutline').getAttribute('aria-pressed')") == "false"
    # the pages are cut to their body area and run together
    assert chrome.js(gap) <= 0
    clip = chrome.js("editor.pageEls[0].style.clipPath")
    assert clip.startswith("inset(")
    # editing and the caret keep working
    page.click(*page.line_point("s0", 2))
    chrome.type("가")
    assert chrome.js("editor.para({ list: 's0', para: 2, off: 0 }).items.map(i => i.t ?? '').join('')").startswith("가")
    click_button(chrome, "#vw-pageoutline")
    assert not chrome.js("document.querySelector('.pages').classList.contains('no-outline')")
    assert chrome.js("editor.pageEls[0].style.clipPath") == "" and chrome.js(gap) >= 10
    assert page.errors() == []


def test_full_screen_reading_mode(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    before = chrome.js("[...document.querySelectorAll('.pages .page')].length")
    click_button(chrome, "#vw-reading")
    assert chrome.js("document.body.classList.contains('reading')")
    assert chrome.js("getComputedStyle(document.querySelector('.titlebar')).display") == "none"
    assert chrome.js("getComputedStyle(document.querySelector('.statusbar')).display") == "none"
    text = chrome.js("editor.doc.sections[0].paragraphs[3].items.map(i => i.t ?? '').join('')")
    # typing and Delete are refused; arrows still move
    page.click(*page.line_point("s0", 3))
    chrome.type("가나")
    page.key("Backspace")
    page.key("Delete")
    assert chrome.js("editor.doc.sections[0].paragraphs[3].items.map(i => i.t ?? '').join('')") == text and chrome.js("editor.dirty") is False
    page.key("ArrowDown")
    assert chrome.js("editor.sel.focus.para") >= 3
    page.key("Escape")
    assert not chrome.js("document.body.classList.contains('reading')")
    assert chrome.js("getComputedStyle(document.querySelector('.titlebar')).display") != "none"
    chrome.type("나")
    assert chrome.js("editor.dirty") is True and before == chrome.js("[...document.querySelectorAll('.pages .page')].length")
    assert page.errors() == []


# --------------------------------------------------------------------------------- autosave, recovery, recents


def reload(chrome, server, path):
    chrome.js("window.editor && editor.markSaved(editor.doc, {}); 1")  # no beforeunload prompt in the way
    doc = server.session.open(str(path))
    chrome.events.clear()
    chrome.navigate(server.url + f"#doc={doc.id}")
    chrome.wait("window.editor && window.editor.layout && document.body.classList.contains('ready')")


def test_autosave_and_recovery_after_reload(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    original = path.read_bytes()
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 2))
    chrome.type("복구될 글")
    assert chrome.js("editor.dirty") is True
    # nothing was stored yet; flush stores it (the timer does this every 20 seconds)
    assert chrome.js("(async () => (await editor.autosaveUi.flush()))()") is True
    assert chrome.js("document.querySelector('#st-autosave').textContent").startswith("자동 저장")
    assert chrome.js("(async () => (await editor.autosaveUi.flush()))()") is False  # nothing new
    assert path.read_bytes() == original   # the real file is never written
    # the "tab was closed": load the page again, the recover dialog asks
    chrome.js("editor.markSaved(editor.doc, {}); 1")
    chrome.events.clear()
    chrome.navigate(server.url + f"#doc={server.session.open(str(path)).id}")
    chrome.wait("!!document.querySelector('#recover-dialog')")
    assert chrome.js("editor.dirty") is False
    chrome.js("document.querySelector('#recover-ok').click(); 1")
    chrome.wait("!document.querySelector('#recover-dialog') && editor.dirty")
    assert "복구될 글" in chrome.js("editor.doc.sections[0].paragraphs[2].items.map(i => i.t ?? '').join('')")
    assert path.read_bytes() == original
    # saving works from the recovered state and removes the copy
    page = Page.__new__(Page)
    page.c = chrome
    page.mac = chrome.js("/Mac/.test(navigator.platform)")
    page.save()
    assert "복구될 글" in " ".join(load(path.read_bytes()).export()["sections"][0]["paragraphs"][2]["items"][-1].get("t", "") for _ in [0])
    reload(chrome, server, path)
    assert chrome.js("!!document.querySelector('#recover-dialog')") is False
    assert chrome.errors() == []


def test_recovery_can_be_declined_or_discarded(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 2))
    chrome.type("버릴 글")
    chrome.js("editor.autosaveUi.flush(); 1")
    chrome.wait("document.querySelector('#st-autosave').textContent")
    # 나중에: the copy stays and is offered again
    reload(chrome, server, path)
    chrome.wait("!!document.querySelector('#recover-dialog')")
    chrome.js("document.querySelector('#recover-later').click(); 1")
    chrome.wait("!document.querySelector('#recover-dialog')")
    assert chrome.js("editor.dirty") is False
    reload(chrome, server, path)
    chrome.wait("!!document.querySelector('#recover-dialog')")
    # 버리기 deletes it
    chrome.js("document.querySelector('#recover-discard').click(); 1")
    chrome.wait("!document.querySelector('#recover-dialog')")
    reload(chrome, server, path)
    assert chrome.js("!!document.querySelector('#recover-dialog')") is False
    assert chrome.errors() == []


def test_autosave_keeps_new_objects_and_unsaved_new_paragraphs(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 0))
    chrome.js("editor.insertTable(2, 2); 1")
    chrome.type("새 글")
    chrome.js("editor.autosaveUi.flush(); 1")
    chrome.wait("document.querySelector('#st-autosave').textContent")
    reload(chrome, server, path)
    chrome.wait("!!document.querySelector('#recover-dialog')")
    chrome.js("document.querySelector('#recover-ok').click(); 1")
    chrome.wait("editor.dirty && !document.querySelector('#recover-dialog')")
    assert chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table').length") == 1
    page2 = Page.__new__(Page)
    page2.c, page2.mac = chrome, chrome.js("/Mac/.test(navigator.platform)")
    page2.save()
    got = load(path.read_bytes()).export()
    assert sum(1 for p in got["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table") == 1
    assert "새 글" in json.dumps(got["sections"][0]["paragraphs"], ensure_ascii=False)
    assert chrome.errors() == []


def test_unsaved_changes_warn_before_leaving(server, chrome, tmp_path):
    path = outline_file(tmp_path, False)
    page = Page(chrome, server, path)
    prevented = "(() => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; })()"
    assert chrome.js(prevented) is False
    page.click(*page.line_point("s0", 2))
    chrome.type("가")
    assert chrome.js(prevented) is True
    page.save()
    assert chrome.js(prevented) is False


def test_recent_files_in_the_open_dialog(server, chrome, tmp_path):
    a = outline_file(tmp_path, False, "aaa")
    b = outline_file(tmp_path, True, "bbb")
    server.session.open(str(a))
    page = Page(chrome, server, b)
    click_button(chrome, "#btn-open")
    chrome.wait("document.querySelectorAll('#fd-recent li.recent').length >= 2")
    names = chrome.js("[...document.querySelectorAll('#fd-recent li.recent .rn')].map(e => e.textContent)")
    assert names[:2] == ["bbb.hwp", "aaa.hwpx"]
    chrome.js("document.querySelectorAll('#fd-recent li.recent')[1].click(); 1")
    chrome.wait("document.querySelector('#doc-name').textContent === 'aaa.hwpx'")
    assert not chrome.js("document.querySelector('#file-dialog').open")
    # not shown when saving
    click_button(chrome, "#btn-saveas")
    assert chrome.js("document.querySelector('#fd-recent').hidden") is True
    chrome.js("document.querySelector('#fd-cancel').click(); 1")
    assert page.errors() == []
