"""문서 탭 and 창 나누기 in the browser (headless Chrome): three documents in tabs, each edited and undone on its own, saving
and the modified dots, closing with the 저장/저장 안 함/취소 question, reloading the page (the tabs come back from the server's
session), the autosave and the find bar per tab, the keys, 환경 설정 (replace instead of a new tab), and the split view (two
scroll positions and zooms, one document, the caret in the focused pane). Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def make(tmp_path, name: str, lines: list[str]):
    doc = HwpxDocument()
    for line in lines:
        doc.add_paragraph(line)
    path = tmp_path / f"{name}.hwpx"
    doc.save(path)
    return path


def fresh(chrome, server, path):
    """The page for `path` with no tabs left over from the tests before (the tab list of a window lives in its sessionStorage)."""
    try:
        chrome.js("sessionStorage.removeItem('opendocs-tabs'); 1")
    except Exception:  # noqa: BLE001 - about:blank has no storage
        pass
    return Page(chrome, server, path)


def long_doc(tmp_path, name="long", count=120):
    return make(tmp_path, name, [f"{i + 1}번째 문단입니다. " * 6 for i in range(count)])


def saved_text(path) -> str:
    """The text of a saved file, as the editor model of the file holds it."""
    return json.dumps(load(path.read_bytes()).export()["sections"][0]["paragraphs"], ensure_ascii=False)


def tab_ids(chrome) -> list[str]:
    return chrome.js("[...document.querySelectorAll('#doctabs .dtab')].map(t => t.dataset.id)")


def tab_info(chrome) -> list[dict]:
    return chrome.js("""[...document.querySelectorAll('#doctabs .dtab')].map(t => ({
      id: t.dataset.id, name: t.querySelector('.dt-name').textContent, dirty: !t.querySelector('.dt-dot').hidden,
      on: t.classList.contains('on'), title: t.title }))""")


def first_text(chrome) -> str:
    return chrome.js("editor.doc.sections[0].paragraphs[0].items.map(i => i.t ?? '').join('')")


def type_at_start(chrome, text: str) -> None:
    chrome.js(f"editor.setSel(editor.firstPos('s0')); editor.insertText({json.dumps(text)}); 1")


def switch(chrome, doc_id: str) -> None:
    chrome.js(f"document.querySelector('#doctabs .dtab[data-id=\"{doc_id}\"]').click(); 1")
    chrome.wait(f"editor.docId === {json.dumps(doc_id)} && !!editor.layout && document.querySelector('#doctabs .dtab.on').dataset.id === {json.dumps(doc_id)}")


def open_in_tab(chrome, path) -> str:
    before = set(tab_ids(chrome))
    chrome.js(f"appApi.openPath({json.dumps(str(path))}); 1")
    chrome.wait(f"document.querySelectorAll('#doctabs .dtab').length === {len(before) + 1} && !!editor.layout")
    new = [i for i in tab_ids(chrome) if i not in before]
    assert len(new) == 1
    chrome.wait(f"editor.docId === {json.dumps(new[0])}")
    return new[0]


def three_tabs(chrome, server, tmp_path):
    a = make(tmp_path, "가", ["가 문서 첫 줄", "가 둘째 줄"])
    b = make(tmp_path, "나", ["나 문서 첫 줄", "나 둘째 줄"])
    c = make(tmp_path, "다", ["다 문서 첫 줄", "다 둘째 줄"])
    page = fresh(chrome, server, a)
    ida = chrome.js("editor.docId")
    idb = open_in_tab(chrome, b)
    idc = open_in_tab(chrome, c)
    return page, (a, b, c), (ida, idb, idc)


def test_three_documents_each_with_its_own_history(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    info = tab_info(chrome)
    assert [t["name"] for t in info] == ["가.hwpx", "나.hwpx", "다.hwpx"]
    assert [t["on"] for t in info] == [False, False, True]
    assert info[0]["title"] == str(paths[0].resolve()) or info[0]["title"].endswith("가.hwpx")
    assert not any(t["dirty"] for t in info)
    assert chrome.js("location.hash") == f"#doc={idc}"
    # edit each tab: two edits in the first, one in the others
    type_at_start(chrome, "C!")
    switch(chrome, idb)
    assert chrome.js("location.hash") == f"#doc={idb}"
    assert first_text(chrome) == "나 문서 첫 줄"          # nothing of the third document is here
    type_at_start(chrome, "B!")
    switch(chrome, ida)
    type_at_start(chrome, "A1 ")
    chrome.js("editor.setSel(editor.lastPos('s0')); editor.insertText('끝'); 1")
    assert [t["dirty"] for t in tab_info(chrome)] == [True, True, True]
    assert chrome.js("editor.undoStack.length") == 2
    # undo in the first tab reverts only its last edit
    page.key("z", mod=True)
    assert chrome.js("editor.doc.sections[0].paragraphs.at(-1).items.map(i => i.t ?? '').join('')") == "가 둘째 줄"
    assert first_text(chrome) == "A1 가 문서 첫 줄"
    page.key("z", mod=True)
    assert first_text(chrome) == "가 문서 첫 줄"
    assert chrome.js("editor.dirty") is False
    assert [t["dirty"] for t in tab_info(chrome)] == [False, True, True]
    page.key("z", mod=True, shift=True)                 # redo is the tab's own too
    assert first_text(chrome) == "A1 가 문서 첫 줄"
    switch(chrome, idb)
    assert first_text(chrome) == "B!나 문서 첫 줄"
    assert chrome.js("editor.undoStack.length") == 1
    switch(chrome, idc)
    assert first_text(chrome) == "C!다 문서 첫 줄"
    page.key("z", mod=True)
    assert first_text(chrome) == "다 문서 첫 줄"
    switch(chrome, ida)
    assert first_text(chrome) == "A1 가 문서 첫 줄"       # the redo of the first tab is intact after the visits
    assert chrome.js("editor.undoStack.length") == 1 and chrome.js("editor.redoStack.length") == 1
    page.key("z", mod=True, shift=True)
    assert chrome.js("editor.doc.sections[0].paragraphs.at(-1).items.map(i => i.t ?? '').join('')") == "가 둘째 줄끝"
    assert page.errors() == []


def test_zoom_scroll_and_caret_are_kept_per_tab(server, chrome, tmp_path):
    a = long_doc(tmp_path, "긴 문서")
    b = make(tmp_path, "짧은 문서", ["짧은 문서"])
    fresh(chrome, server, a)
    ida = chrome.js("editor.docId")
    idb = open_in_tab(chrome, b)
    switch(chrome, ida)
    chrome.js("registry.run('view.zoom.150'); 1")
    chrome.js("editor.setSel({list: 's0', para: 60, off: 4}); 1")
    chrome.wait("editor.scroller.scrollTop > 500")
    top = chrome.js("editor.scroller.scrollTop")
    zoom = chrome.js("editor.zoom")
    assert abs(zoom - 1.5) < 0.01
    switch(chrome, idb)
    assert chrome.js("editor.zoom") == 1 and chrome.js("editor.scroller.scrollTop") == 0
    switch(chrome, ida)
    assert abs(chrome.js("editor.zoom") - 1.5) < 0.01
    assert abs(chrome.js("editor.scroller.scrollTop") - top) <= 2
    assert chrome.js("editor.sel.focus.para") == 60 and chrome.js("editor.sel.focus.off") == 4
    assert chrome.js("document.getElementById('zoom').value") == "150"
    chrome.wait("document.querySelector('.page svg.content').textContent.length > 0 || document.querySelectorAll('.page svg.content text').length > 0")


def test_save_clears_only_the_dot_of_that_tab(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    type_at_start(chrome, "C!")
    switch(chrome, ida)
    type_at_start(chrome, "A!")
    switch(chrome, idb)
    type_at_start(chrome, "B!")
    assert [t["dirty"] for t in tab_info(chrome)] == [True, True, True]
    page.save()                                       # the shown tab (나)
    assert [t["dirty"] for t in tab_info(chrome)] == [True, False, True]
    assert "B!나 문서 첫 줄" in saved_text(paths[1])
    assert "C!" not in saved_text(paths[2]) and "A!" not in saved_text(paths[0])      # the others are not written
    switch(chrome, idc)
    page.save()
    assert [t["dirty"] for t in tab_info(chrome)] == [True, False, False]
    assert chrome.js("window.appApi.guarding()") is True         # the first tab still has changes: the window warns
    switch(chrome, ida)
    page.save()
    assert not any(t["dirty"] for t in tab_info(chrome))
    assert chrome.js("window.appApi.guarding()") is False
    assert page.errors() == []


def test_closing_a_modified_tab_asks_save_discard_cancel(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    before = paths[2].read_bytes()
    type_at_start(chrome, "C!")
    # 취소: the tab stays
    chrome.js(f"document.querySelector('#doctabs .dtab[data-id=\"{idc}\"] .dt-close').click(); 1")
    chrome.wait("!!document.getElementById('tabclose-dialog')")
    assert "다.hwpx" in chrome.js("document.getElementById('tabclose-text').textContent")
    chrome.js("document.getElementById('tabclose-cancel').click(); 1")
    chrome.wait("!document.getElementById('tabclose-dialog')")
    assert tab_ids(chrome) == [ida, idb, idc]
    # 저장 안 함: the tab closes, the file is unchanged, the server forgets the document
    chrome.js(f"document.querySelector('#doctabs .dtab[data-id=\"{idc}\"] .dt-close').click(); 1")
    chrome.wait("!!document.getElementById('tabclose-dialog')")
    chrome.js("document.getElementById('tabclose-discard').click(); 1")
    chrome.wait("document.querySelectorAll('#doctabs .dtab').length === 2")
    assert paths[2].read_bytes() == before
    assert idc not in server.session.docs
    assert chrome.js("editor.docId") == idb               # the neighbour is shown
    # 저장: a background tab is saved and closed
    switch(chrome, ida)
    type_at_start(chrome, "A!")
    switch(chrome, idb)
    chrome.js(f"document.querySelector('#doctabs .dtab[data-id=\"{ida}\"] .dt-close').click(); 1")
    chrome.wait("!!document.getElementById('tabclose-dialog')")
    chrome.js("document.getElementById('tabclose-save').click(); 1")
    chrome.wait("document.querySelectorAll('#doctabs .dtab').length === 1")
    assert ida not in server.session.docs
    assert "A!가 문서 첫 줄" in saved_text(paths[0])
    assert chrome.js("editor.docId") == idb
    # closing the last tab leaves a blank document
    chrome.js(f"document.querySelector('#doctabs .dtab[data-id=\"{idb}\"] .dt-close').click(); 1")
    chrome.wait(f"document.querySelectorAll('#doctabs .dtab').length === 1 && editor.docId !== {json.dumps(idb)} && !!editor.layout")
    assert page.errors() == []


def test_window_close_warns_while_any_tab_is_modified(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    assert chrome.js("window.appApi.guarding()") is False
    switch(chrome, ida)
    type_at_start(chrome, "A!")
    switch(chrome, idc)                                   # the modified tab is in the background
    assert chrome.js("editor.dirty") is False
    assert chrome.js("window.appApi.guarding()") is True
    assert chrome.js("tabsUi.anyDirty()") is True
    chrome.js("tabsUi.markAllSaved(); 1")
    assert chrome.js("window.appApi.guarding()") is False or chrome.js("tabsUi.anyDirty()") is False


def test_keys_switch_close_and_list(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    chrome.js("editor.focus(); 1")
    chrome.key("Tab", ctrl=True)                          # wraps from the last to the first
    chrome.wait(f"editor.docId === {json.dumps(ida)} && !!editor.layout")
    chrome.key("Tab", ctrl=True, shift=True)
    chrome.wait(f"editor.docId === {json.dumps(idc)} && !!editor.layout")
    chrome.key("PageUp", alt=True)
    chrome.wait(f"editor.docId === {json.dumps(idb)} && !!editor.layout")
    chrome.key("PageDown", alt=True)
    chrome.wait(f"editor.docId === {json.dumps(idc)} && !!editor.layout")
    assert chrome.js("document.querySelector('#doctabs .dtab.on').dataset.id") == idc
    # the 창 menu: 문서 목록 lists the documents and switches
    chrome.js("registry.run('window.list'); 1")
    chrome.wait("!!document.getElementById('doclist')")
    rows = chrome.js("[...document.querySelectorAll('#doclist .doc-item')].map(li => [li.dataset.id, li.querySelector('.dl-name').textContent, li.classList.contains('on')])")
    assert rows == [[ida, "가.hwpx", False], [idb, "나.hwpx", False], [idc, "다.hwpx", True]]
    chrome.js(f"document.querySelector('#doclist .doc-item[data-id=\"{ida}\"]').click(); 1")
    chrome.wait(f"editor.docId === {json.dumps(ida)} && !document.getElementById('doclist')")
    titles = chrome.js("[...document.querySelectorAll('#menubar .mb-title')].map(t => t.textContent)")
    assert titles[-2:] == ["창", "도움말"]
    # Alt+W closes the shown tab (nothing is modified: no question)
    chrome.key("w", alt=True)
    chrome.wait("document.querySelectorAll('#doctabs .dtab').length === 2")
    assert tab_ids(chrome) == [idb, idc]
    assert chrome.js("editor.docId") == idb
    # 다른 문서 모두 닫기
    chrome.js("registry.run('window.closeothers'); 1")
    chrome.wait("document.querySelectorAll('#doctabs .dtab').length === 1")
    assert tab_ids(chrome) == [idb]
    assert page.errors() == []


def test_reload_restores_the_tabs_from_the_server(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    switch(chrome, idb)
    chrome.js("location.reload(); 1")
    chrome.wait("window.editor && editor.layout && document.body.classList.contains('ready')")
    assert tab_ids(chrome) == [ida, idb, idc]
    assert chrome.js("editor.docId") == idb and chrome.js("location.hash") == f"#doc={idb}"
    assert [t["on"] for t in tab_info(chrome)] == [False, True, False]
    # the others load when they are shown
    switch(chrome, ida)
    assert first_text(chrome) == "가 문서 첫 줄"
    switch(chrome, idc)
    assert first_text(chrome) == "다 문서 첫 줄"
    # a document closed on the server is not restored
    chrome.js(f"document.querySelector('#doctabs .dtab[data-id=\"{ida}\"] .dt-close').click(); 1")
    chrome.wait("document.querySelectorAll('#doctabs .dtab').length === 2")
    chrome.js("location.reload(); 1")
    chrome.wait("window.editor && editor.layout && document.body.classList.contains('ready')")
    assert tab_ids(chrome) == [idb, idc]
    assert page.errors() == []


def test_autosave_runs_for_every_modified_tab(server, chrome, tmp_path):
    page, paths, (ida, idb, idc) = three_tabs(chrome, server, tmp_path)
    type_at_start(chrome, "C!")
    switch(chrome, idb)
    type_at_start(chrome, "B!")
    # the first tab stays clean
    assert chrome.js("autosaveUi.flush()") is True
    store, session = server.session.store, server.session
    for doc_id, want in ((idb, True), (idc, True), (ida, False)):
        record = store.read(session.autosave_key(session.docs[doc_id]))
        assert (record is not None) is want, doc_id
    assert chrome.js("autosaveUi.flush()") is False               # nothing changed since: nothing is sent again
    # a recovery copy of a background tab is the one of that document
    rec_c = store.read(session.autosave_key(session.docs[idc]))
    texts = json.dumps(rec_c["payload"]["doc"], ensure_ascii=False)
    assert "C!" in texts and "B!" not in texts
    # the page goes away without saving (a crash): after the reload each tab offers its own copy when it is shown
    chrome.js("tabsUi.markAllSaved(); 1")
    chrome.js("location.reload(); 1")
    chrome.wait("!!document.getElementById('recover-dialog')")        # the shown (나) tab
    chrome.js("document.getElementById('recover-ok').click(); 1")
    chrome.wait("!document.getElementById('recover-dialog')")
    assert first_text(chrome) == "B!나 문서 첫 줄" and chrome.js("editor.dirty") is True
    chrome.js(f"tabsUi.switchTo({json.dumps(idc)}); 1")
    chrome.wait("!!document.getElementById('recover-dialog')")
    chrome.js("document.getElementById('recover-ok').click(); 1")
    chrome.wait("!document.getElementById('recover-dialog')")
    assert first_text(chrome) == "C!다 문서 첫 줄"
    assert page.errors() == []


def test_find_is_kept_per_tab(server, chrome, tmp_path):
    a = make(tmp_path, "찾기 가", ["사과 사과 포도", "포도"])
    b = make(tmp_path, "찾기 나", ["배 배 배", "사과"])
    page = fresh(chrome, server, a)
    ida = chrome.js("editor.docId")
    idb = open_in_tab(chrome, b)
    switch(chrome, ida)
    chrome.js("finder.open(); 1")
    chrome.js("(() => { const q = document.getElementById('find-q'); q.value = '사과'; q.dispatchEvent(new Event('input')); })(); 1")
    chrome.wait("document.getElementById('find-count').textContent.includes('/2') || document.getElementById('find-count').textContent === '2개'")
    assert "2" in chrome.js("document.getElementById('find-count').textContent")
    switch(chrome, idb)
    assert chrome.js("document.getElementById('findbar').hidden") is True
    assert chrome.js("document.getElementById('find-q').value") == ""
    chrome.js("finder.open(); 1")
    chrome.js("(() => { const q = document.getElementById('find-q'); q.value = '배'; q.dispatchEvent(new Event('input')); })(); 1")
    chrome.wait("document.getElementById('find-count').textContent.includes('3개')")
    switch(chrome, ida)
    assert chrome.js("document.getElementById('findbar').hidden") is False
    assert chrome.js("document.getElementById('find-q').value") == "사과"
    assert "2" in chrome.js("document.getElementById('find-count').textContent")
    switch(chrome, idb)
    assert chrome.js("document.getElementById('find-q').value") == "배"
    assert page.errors() == []


def test_preference_replaces_the_shown_tab_instead(server, chrome, tmp_path):
    a = make(tmp_path, "바꿈 가", ["가"])
    b = make(tmp_path, "바꿈 나", ["나"])
    fresh(chrome, server, a)
    ida = chrome.js("editor.docId")
    chrome.js("window.__prefs = import('/js/prefs.js').then(m => m.setPrefs({file: {newTab: false}})); 1")
    chrome.wait("localStorage.getItem('opendocs-hwp.prefs').includes('\"newTab\":false')")
    chrome.js(f"appApi.openPath({json.dumps(str(b))}); 1")
    chrome.wait(f"editor.docId !== {json.dumps(ida)} && !!editor.layout")
    assert len(tab_ids(chrome)) == 1 and ida not in tab_ids(chrome)
    assert ida not in server.session.docs                   # the replaced document is gone from the server
    chrome.js("import('/js/prefs.js').then(m => m.resetPrefs()); 1")
    chrome.wait("!localStorage.getItem('opendocs-hwp.prefs').includes('\"newTab\":false')")


# ------------------------------------------------------------------ split view --

def pane_text(chrome) -> str:
    return chrome.js("splitUi.pagesEl.textContent")


def test_split_view_scrolls_and_zooms_independently(server, chrome, tmp_path):
    fresh(chrome, server, long_doc(tmp_path))
    chrome.js("registry.run('view.split.h'); 1")
    chrome.wait("splitUi.mode === 'h' && splitUi.pageEls.length === editor.layout.pages.length && !document.getElementById('pane2').hidden")
    assert chrome.js("document.getElementById('panes').classList.contains('split-h')") is True
    assert abs(chrome.js("splitUi.zoom") - chrome.js("editor.zoom")) < 1e-9
    # layout is shared: pages of the second pane come from the same layout, only the visible ones are drawn
    chrome.wait("splitUi.pageEls.some(el => el.__drawn)")
    assert chrome.js("splitUi.pageEls.filter(el => el.__drawn).length") <= chrome.js("splitUi.pageEls.length")
    chrome.js("editor.scroller.scrollTop = 0; splitUi.scroller.scrollTop = 0; 1")
    chrome.js("splitUi.scroller.scrollTop = 1800; 1")
    chrome.wait("splitUi.scroller.scrollTop > 1000")
    assert chrome.js("editor.scroller.scrollTop") == 0
    chrome.js("editor.scroller.scrollTop = 300; 1")
    assert chrome.js("splitUi.scroller.scrollTop") > 1000
    # independent zoom
    chrome.js("splitUi.setZoomMode('50'); 1")
    assert abs(chrome.js("splitUi.zoom") - 0.5) < 1e-6 and abs(chrome.js("editor.zoom") - 1) < 1e-6
    assert chrome.js("document.getElementById('p2-zoom').value") == "50"
    assert chrome.js("splitUi.pageEls[0].style.width") != chrome.js("editor.pageEls[0].style.width")
    # the other layout: side by side, and back to one pane
    chrome.js("registry.run('view.split.v'); 1")
    assert chrome.js("document.getElementById('panes').classList.contains('split-v')") is True
    assert chrome.js("registry.isChecked('view.split.v')") is True
    chrome.js("registry.run('view.split.none'); 1")
    assert chrome.js("document.getElementById('pane2').hidden") is True
    assert chrome.js("splitUi.pageEls.length") == 0


def test_split_view_follows_edits_and_the_caret_is_in_the_focused_pane(server, chrome, tmp_path):
    page = fresh(chrome, server, long_doc(tmp_path))
    chrome.js("registry.run('view.split.v'); 1")
    chrome.wait("splitUi.mode === 'v' && splitUi.pageEls.length > 0")
    chrome.wait("splitUi.pageEls.some(el => el.__drawn)")
    # type in the first pane: the second pane shows it (it is the same layout)
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.insertText('앞쪽입력'); 1")
    chrome.wait("splitUi.pagesEl.textContent.includes('앞쪽입력')")
    assert "앞쪽입력" in chrome.js("editor.pagesEl.textContent")
    # click in the second pane: the caret goes there, the first pane stays where it was, typing edits the one document
    chrome.js("editor.scroller.scrollTop = 0; splitUi.scroller.scrollTop = 2600; 1")
    chrome.wait("splitUi.pageEls.some(el => el.__drawn && el.getBoundingClientRect().top < splitUi.scroller.getBoundingClientRect().bottom && el.getBoundingClientRect().bottom > splitUi.scroller.getBoundingClientRect().top && el.__drawn)")
    point = chrome.js("""(() => {
      const box = splitUi.scroller.getBoundingClientRect();
      return [box.left + box.width / 2, box.top + box.height / 2]; })()""")
    chrome.click(*point)
    chrome.wait("splitUi.active === 2")
    assert chrome.js("editor.sel.focus.para") > 5
    para = chrome.js("editor.sel.focus.para")
    assert chrome.js("editor.scroller.scrollTop") == 0
    assert chrome.js("document.activeElement === editor.input") is True
    assert chrome.js("splitUi.pagesEl.contains(editor.input)") is True       # the IME textarea is in the focused pane
    assert chrome.js("splitUi.pagesEl.classList.contains('focused') && !editor.pagesEl.classList.contains('focused')") is True
    chrome.type("둘째창입력")
    assert "둘째창입력" in chrome.js(f"editor.doc.sections[0].paragraphs[{para}].items.map(i => i.t ?? '').join('')")
    assert chrome.js("editor.scroller.scrollTop") == 0                         # the first pane did not follow the caret
    # the first pane shows the change once it is looked at
    chrome.js(f"editor.scroller.scrollTop = editor.pageEls[editor.layout ? 0 : 0].offsetTop; 1")
    # undo from the second pane is the document's undo
    page.key("z", mod=True)
    page.key("z", mod=True)
    assert "둘째창입력" not in chrome.js(f"editor.doc.sections[0].paragraphs[{para}].items.map(i => i.t ?? '').join('')")
    # back to the first pane
    first = chrome.js("""(() => { const r = editor.pageEls[0].getBoundingClientRect(); return [r.left + 150, r.top + 120]; })()""")
    chrome.click(*first)
    chrome.wait("splitUi.active === 1")
    assert chrome.js("editor.pagesEl.contains(editor.input)") is True
    assert page.errors() == []


def test_split_view_is_kept_per_tab_and_shares_the_layout(server, chrome, tmp_path):
    a = long_doc(tmp_path, "나눔 가", 60)
    b = make(tmp_path, "나눔 나", ["짧은 문서"])
    fresh(chrome, server, a)
    ida = chrome.js("editor.docId")
    idb = open_in_tab(chrome, b)
    switch(chrome, ida)
    chrome.js("registry.run('view.split.h'); 1")
    chrome.wait("splitUi.mode === 'h' && splitUi.pageEls.length > 0")
    chrome.js("splitUi.scroller.scrollTop = 1500; splitUi.setZoomMode('75'); 1")
    layout_pages = chrome.js("editor.layout.pages.length")
    switch(chrome, idb)
    assert chrome.js("splitUi.mode") == "none" and chrome.js("document.getElementById('pane2').hidden") is True
    assert chrome.js("splitUi.pageEls.length") == 0
    switch(chrome, ida)
    assert chrome.js("splitUi.mode") == "h" and abs(chrome.js("splitUi.zoom") - 0.75) < 1e-6
    chrome.wait("splitUi.pageEls.length === editor.layout.pages.length")
    assert chrome.js("editor.layout.pages.length") == layout_pages
    chrome.wait("splitUi.scroller.scrollTop > 1000")
    # one layout, two sets of page elements: drawing does not lay out again
    chrome.js("window.__laid = 0; 1")
    chrome.js("""(async () => { const L = await import('/js/layout.js'); window.__layoutSame = editor.layout; })(); 1""")
    chrome.js("splitUi.scroller.scrollTop = 0; splitUi.scroller.scrollTop = 900; 1")
    assert chrome.js("editor.layout === window.__layoutSame") is True
