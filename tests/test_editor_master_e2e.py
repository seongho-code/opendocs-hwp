"""The 바탕쪽 (master page) editing in the browser editor: display behind the body, edit mode, the dialog,
saving to both formats.

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import threading
import zipfile

import pytest

from cdp import Chrome, CDPError, find_chrome
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page
from test_editor_master import hwp_master_lists

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


@pytest.fixture(scope="module")
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def chrome():
    try:
        c = Chrome(1280, 1000)
    except CDPError as exc:
        pytest.skip(f"Chrome did not start: {exc}")
    yield c
    c.close()


def two_pages(path, *, hwp=False):
    doc = HwpxDocument()
    doc.add_paragraph("첫 쪽")
    doc.add_paragraph("둘째 쪽")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def paint(chrome, i):
    chrome.js(f"(() => {{ editor.visible.add({i}); editor.paintPages(); }})()")


def page_text(chrome, i):
    paint(chrome, i)
    return chrome.js(f"editor.pageEls[{i}].querySelector('svg.content').textContent")


def master_texts(chrome, k, si=0):
    return chrome.js(f"editor.masterPagesOf({si})[{k}].paragraphs.map(p => p.items.map(i => i.t ?? '').join(''))")


def force_second_page(chrome):
    # a page break before the second paragraph
    chrome.js("""(() => { const p = editor.firstPos('s0'); editor.setSel({ ...p, para: 1, off: 0 });
      editor.splitParagraph({ pageBreak: true }); })()""")
    chrome.wait("editor.layout.pages.length >= 2")


def type_in_master(chrome, page, text):
    chrome.js("editor.focus()")
    chrome.type(text)


def test_master_edit_mode_and_display_hwpx(server, chrome, tmp_path):
    path = two_pages(tmp_path / "m.hwpx")
    page = Page(chrome, server, path)
    force_second_page(chrome)
    assert chrome.js("editor.openMaster(0, { type: 'ODD' })") is None
    assert chrome.js("editor.masterEdit") == {"si": 0, "k": 0}
    assert chrome.js("editor.sel.focus.list") == "m0:0"
    type_in_master(chrome, page, "홀수바탕")
    assert master_texts(chrome, 0) == ["홀수바탕"]
    # while editing the body is dimmed, the master page is not
    assert chrome.js("editor.pageEls[0].querySelector('svg.content g.dim') !== null")
    assert "홀수바탕" in page_text(chrome, 0)
    assert "홀수바탕" not in page_text(chrome, 1)  # 짝수쪽 has none

    assert chrome.js("editor.openMaster(0, { type: 'EVEN' })") is None
    type_in_master(chrome, page, "짝수바탕")
    assert chrome.js("editor.masterPagesOf(0).length") == 2
    assert "짝수바탕" in page_text(chrome, 1)

    # a rectangle in the master page, drawn at a place on the first page showing it
    chrome.js("editor.enterMaster(0, 0)")
    chrome.js("editor.insertShape('rect', { pageIndex: 0, x: 4000, y: 8000, w: 6000, h: 3000 })")
    assert chrome.js("editor.masterPagesOf(0)[0].paragraphs.some(p => p.items.some(i => i.kind === 'shape'))")

    # body-only controls are refused in a master page
    assert chrome.js("editor.breakSection()") is False
    assert chrome.js("editor.insertNote('footnote')") is False

    # leaving brings the caret back to the body, the dimming goes
    assert chrome.js("editor.leaveMaster()") is True
    assert chrome.js("editor.masterEdit") is None
    assert chrome.js("editor.sel.focus.list") == "s0"
    assert chrome.js("editor.pageEls[0].querySelector('svg.content g.dim') === null")
    assert "홀수바탕" in page_text(chrome, 0)

    page.save()
    data = path.read_bytes()
    assert validate_hwpx(data) == []
    with zipfile.ZipFile(path) as z:
        parts = [n for n in z.namelist() if "masterPage" in n]
        assert len(parts) == 2
        blob = b"".join(z.read(n) for n in parts).decode("utf-8")
    assert "홀수바탕" in blob and "짝수바탕" in blob and "hp:rect" in blob
    assert page.errors() == []


def test_master_undo_leaves_edit_mode_and_delete(server, chrome, tmp_path):
    path = two_pages(tmp_path / "u.hwpx")
    page = Page(chrome, server, path)
    assert chrome.js("editor.openMaster(0, { type: 'BOTH' })") is None
    assert chrome.js("editor.masterEdit") is not None
    page.key("z", mod=True)  # undoes the creation: the page is gone, edit mode ends
    assert chrome.js("editor.masterPagesOf(0).length") == 0
    assert chrome.js("editor.masterEdit") is None
    page.key("z", mod=True, shift=True)
    assert chrome.js("editor.masterPagesOf(0).length") == 1
    assert chrome.js("editor.deleteMaster(0, 0)") is True
    assert chrome.js("editor.masterEdit") is None
    assert chrome.js("editor.doc.sections[0].masterPages === undefined")
    assert chrome.js("editor.openMaster(0, { type: 'OPTIONAL_PAGE', pageNumber: 0 })")  # refused: a reason text
    assert page.errors() == []


def test_master_dialog_and_ribbon_commands(server, chrome, tmp_path):
    path = two_pages(tmp_path / "d.hwpx")
    page = Page(chrome, server, path)
    chrome.js("registry.run('page.master')")
    chrome.wait("document.querySelector('dialog.form') !== null")
    types = chrome.js("[...document.querySelectorAll('dialog.form select[name=type] option')].map(o => o.value)")
    assert types == ["BOTH", "ODD", "EVEN", "LAST_PAGE", "OPTIONAL_PAGE"]
    chrome.js("""(() => { const f = document.querySelector('dialog.form');
      f.querySelector('select[name=type]').value = 'LAST_PAGE';
      f.querySelector('button.primary').click(); })()""")
    chrome.wait("!!editor.masterEdit")
    assert chrome.js("editor.masterPagesOf(0)[0].type") == "LAST_PAGE"
    assert chrome.js("document.getElementById('master-banner').hidden") is False
    assert "마지막 쪽" in chrome.js("document.getElementById('master-banner').textContent")
    assert chrome.js("!document.getElementById('rbtab-master').hidden")
    chrome.js("registry.run('page.masterClose')")
    chrome.wait("!editor.masterEdit")
    assert chrome.js("document.getElementById('master-banner').hidden") is True
    assert page.errors() == []


def test_master_hwp_offers_only_the_three_types_and_saves(server, chrome, tmp_path):
    path = two_pages(tmp_path / "m.hwp", hwp=True)
    page = Page(chrome, server, path)
    chrome.js("registry.run('page.master')")
    chrome.wait("document.querySelector('dialog.form') !== null")
    types = chrome.js("[...document.querySelectorAll('dialog.form select[name=type] option')].map(o => o.value)")
    assert types == ["BOTH", "ODD", "EVEN"]
    chrome.js("document.querySelector('dialog.form button[type=button]').click()")  # cancel
    assert chrome.js("editor.openMaster(0, { type: 'BOTH' })") is None
    type_in_master(chrome, page, "바탕쪽 글")
    chrome.js("editor.leaveMaster()")
    page.save()
    assert validate_hwp(path.read_bytes()) == []
    assert hwp_master_lists(path) == 1
    assert page.errors() == []
