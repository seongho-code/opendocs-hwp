"""The 바탕쪽 (master page) editing in the browser editor: display behind the body, edit mode, the dialog,
saving to both formats.

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import json
import threading
import zipfile

import pytest

from cdp import Chrome, CDPError, find_chrome
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page
from test_editor_master import check, hwp_master_lists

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
    assert chrome.js("editor.doc.sections[0].masterPages.length === 0")  # [] (a missing list would mean "unchanged" to the server)
    page.save()  # the file really loses it
    assert zipfile.ZipFile(tmp_path / "u.hwpx").namelist() and not [n for n in zipfile.ZipFile(tmp_path / "u.hwpx").namelist() if "masterPage" in n]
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


# -- 각주/미주 모양 -----------------------------------------------------------------------------


def end_of(chrome, para):
    return chrome.js(f"""import('/js/model.js').then(M => ({{ list: 's0', para: {para},
      off: M.paraLen(editor.doc.sections[0].paragraphs[{para}]) }}))""")


def note_at_end(chrome, para, text, kind="footnote"):
    pos = end_of(chrome, para)
    chrome.js(f"editor.setSel({json.dumps(pos)})")
    assert chrome.js(f"editor.insertNote('{kind}')")
    chrome.type(text)


def labels(chrome):
    return chrome.js("[...editor.env.labels.values()]")


def numbers(chrome):
    return chrome.js("[...editor.env.noteText.values()]")


def rule_of(chrome, i=0):
    return chrome.js(f"""import('/js/layout.js').then(L => {{
      const r = L.flatten(editor.layout.pages[{i}], editor.env).find(e => e.k === 'rule'); return r ? [r.w, r.line] : null; }})""")


def test_note_shape_dialog_follows_in_layout_and_saves_hwpx(server, chrome, tmp_path):
    path = two_pages(tmp_path / "n.hwpx")
    page = Page(chrome, server, path)
    note_at_end(chrome, 0, "첫 주석")
    assert labels(chrome)[:2] == ["1)", "1)"]  # the default, in the text and in the note [관찰: 한글 뷰어]
    h0 = chrome.js("editor.layout.pages[0].notesH")
    base = rule_of(chrome)
    assert base[1] is not None  # the section has a shape: its line is drawn by it

    chrome.js("registry.run('page.noteShape')")
    chrome.wait("document.getElementById('noteshape-dialog') !== null")
    chrome.js("""(() => { const set = (id, v) => { const e = document.getElementById(id); e.value = v; };
      set('fn-format', 'ROMAN_CAPITAL'); set('fn-prefix', '['); set('fn-suffix', ']');
      document.getElementById('fn-sup').checked = true;
      set('fn-lineType', 'DASH'); set('fn-lineColor', '#ff0000'); set('fn-lineMode', 'custom'); set('fn-lineMm', '30');
      set('fn-above', '12'); document.getElementById('noteshape-dialog-ok').click(); })()""")
    chrome.wait("!document.getElementById('noteshape-dialog')")
    assert labels(chrome)[:2] == ["[I]", "[I]"]
    w, line = rule_of(chrome)
    assert line["type"] == "DASH" and line["color"] == "#ff0000"
    assert abs(w - 30 * 7200 / 25.4) < 2
    assert chrome.js("editor.layout.pages[0].notesH") > h0  # a wider space above the separator
    assert chrome.js("editor.noteShapes(0).footnote.sup") is True

    page.save()
    assert validate_hwpx(path.read_bytes()) == []
    got = check(path, False)["sections"][0]["noteShapes"]["footnote"]
    assert got["format"] == "ROMAN_CAPITAL" and got["prefix"] == "[" and got["suffix"] == "]" and got["lineType"] == "DASH"
    assert page.errors() == []


def test_the_separator_lengths_of_hangul(server, chrome, tmp_path):
    """-1 .. -4 are 한글's choices: 5 cm, 2 cm, a third of the column, the column [관찰: 한글 뷰어]."""
    page = Page(chrome, server, two_pages(tmp_path / "r.hwpx"))
    note_at_end(chrome, 0, "주석")
    width = chrome.js("(p => p.width - p.left - p.right)(editor.doc.sections[0].page)")
    for value, want in ((-1, 14173), (-2, 5669), (-3, width / 3), (-4, width), (7200, 7200)):
        chrome.js(f"editor.setNoteShapes([0], {{ footnote: {{ ...editor.noteShapes(0).footnote, lineLength: {value} }} }}); 1")
        assert abs(rule_of(chrome)[0] - want) < 3, value
    # the dialog shows the choice and leaves it alone
    chrome.js("editor.setNoteShapes([0], { footnote: { ...editor.noteShapes(0).footnote, lineLength: -4 } }); 1")
    chrome.js("registry.run('page.noteShape')")
    chrome.wait("document.getElementById('noteshape-dialog') !== null")
    assert chrome.js("document.getElementById('fn-lineMode').value") == "full"
    chrome.js("document.getElementById('noteshape-dialog-ok').click(); 1")
    chrome.wait("!document.getElementById('noteshape-dialog')")
    assert chrome.js("editor.noteShapes(0).footnote.lineLength") == -4
    assert page.errors() == []


def test_notes_numbered_per_page_and_endnotes_at_section_end(server, chrome, tmp_path):
    path = two_pages(tmp_path / "p.hwpx")
    page = Page(chrome, server, path)
    force_second_page(chrome)
    note_at_end(chrome, 0, "가")
    note_at_end(chrome, 2, "나")
    assert numbers(chrome) == ["1", "2"]
    chrome.js("editor.setNoteShapes([0], { footnote: { ...editor.noteShapes(0).footnote, numbering: 'ON_PAGE' } })")
    assert numbers(chrome) == ["1", "1"]  # each page starts over

    # a second section: its endnotes stay at the end of the first section when the place says so
    chrome.js("editor.setSel({ list: 's0', para: 1, off: 0 }); editor.breakSection()")
    chrome.wait("editor.doc.sections.length === 2")
    note_at_end(chrome, 0, "미주 글", kind="endnote")
    zone_pages = """import('/js/layout.js').then(L => editor.layout.pages.map((p, i) => L.flatten(p, editor.env)
      .some(e => e.k === 'line' && e.zone === 'endnote') ? i : -1).filter(i => i >= 0))"""
    last = chrome.js("editor.layout.pages.length") - 1
    assert chrome.js(zone_pages) == [last]
    chrome.js("editor.setNoteShapes([0, 1], { endnote: { ...editor.noteShapes(0).endnote, place: 'END_OF_SECTION' } })")
    got = chrome.js(zone_pages)
    assert len(got) == 1 and got[0] <= chrome.js("editor.layout.pages.findIndex(p => p.si === 1)")
    assert page.errors() == []


def test_note_shape_saves_hwp(server, chrome, tmp_path):
    path = two_pages(tmp_path / "n.hwp", hwp=True)
    page = Page(chrome, server, path)
    note_at_end(chrome, 0, "주석")
    chrome.js("""editor.setNoteShapes([0], { footnote: { ...editor.noteShapes(0).footnote, format: 'HANGUL_SYLLABLE',
      suffix: '.', start: 3, lineType: 'DOT' } })""")
    assert labels(chrome)[:1] == ["다."]
    page.save()
    got = check(path, True)["sections"][0]["noteShapes"]["footnote"]
    assert got["format"] == "HANGUL_SYLLABLE" and got["suffix"] == "." and got["start"] == 3 and got["lineType"] == "DOT"
    assert page.errors() == []


# -- 쪽 번호: every number shape, the first page number of a section ------------------------------


def test_page_number_dialog_formats_and_section_start(server, chrome, tmp_path):
    path = two_pages(tmp_path / "pn.hwpx")
    page = Page(chrome, server, path)
    force_second_page(chrome)
    chrome.js("registry.run('page.number')")
    chrome.wait("document.querySelector('dialog.form') !== null")
    formats = chrome.js("[...document.querySelectorAll('dialog.form select[name=format] option')].map(o => o.value)")
    assert len(formats) == 15 and "CIRCLED_HANGUL_JAMO" in formats and "IDEOGRAPH" in formats
    chrome.js("""(() => { const f = document.querySelector('dialog.form');
      f.querySelector('select[name=format]').value = 'HANGUL_SYLLABLE';
      f.querySelector('input[name=start]').value = '3';
      f.querySelector('button.primary').click(); })()""")
    chrome.wait("editor.doc.sections[0].pageStart === 3")
    assert chrome.js("editor.layout.pages.map(p => p.number)") == [3, 4]
    text = page_text(chrome, 0) + page_text(chrome, 1)
    assert "다" in text and "라" in text  # 3 and 4 written as 가나다라
    page.save()
    model = check(path, False)["sections"][0]
    assert model["pageStart"] == 3
    # 0 gives the continuation back
    assert chrome.js("editor.setPageStart(0, 0)") is True
    assert chrome.js("editor.layout.pages.map(p => p.number)") == [1, 2]
    assert page.errors() == []
