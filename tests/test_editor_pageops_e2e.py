"""쪽 단위 편집 in the browser (headless Chrome): 현재 쪽 복제 and 현재 쪽 지우기 on a document of several pages (a table, a
picture, a paragraph that goes on to the next page), each one undo step, the refusals, and the result saved in both formats.
Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.hwpx.document import HwpxDocument

from fuzz_lib import png
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects_e2e import FORMATS, read_back
from test_editor_server import request

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

LONG = "가나다라마바사아자차카타파하 " * 700  # (a paragraph of more than two pages)


def build(path, hwp: bool, *, picture=False, spill=False):
    doc = HwpxDocument()
    doc.add_paragraph("첫째 쪽 A")
    doc.add_paragraph("첫째 쪽 B")
    doc.add_paragraph("둘째 쪽 A", page_break=True)
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]], treat_as_char=True)
    if picture:
        doc.add_picture(png(40, 20))
    doc.add_paragraph("둘째 쪽 B")
    doc.add_paragraph("셋째 쪽", page_break=True)
    if spill:
        doc.add_paragraph(LONG)
    doc.add_paragraph("끝")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def open_page(chrome, server, path):
    page = Page(chrome, server, path)
    chrome.js("window.confirm = () => true; 1")
    return page


def go_to_page(c, n: int):
    """Put the caret on the first line of page n (1-based)."""
    c.js(f"""(() => {{ const pg = editor.layout.pages[{n - 1}]; const it = pg.items.find(i => i.k === 'line' && /^s\\d+$/.test(i.list));
      const p = editor.doc.sections[0].paragraphs[it.pi]; const pos = {{list: it.list, para: it.pi, off: 0}};
      editor.setSel(pos, pos); }})()""")


def summary(c) -> list[str]:
    return c.js("""editor.doc.sections[0].paragraphs.map(p => (p.pageBreak ? '|' : '') +
      p.items.filter(i => i.t !== undefined || !['secd', 'cold'].includes(i.kind)).map(i => i.t ?? '<' + i.kind + '>').join('').slice(0, 14))""")


def page_count(c) -> int:
    return c.js("editor.layout.pages.length")


def tables(c) -> int:
    return c.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table').length")


def run_async(c, expression: str):
    c.js(f"window.__r = undefined; Promise.resolve({expression}).then(r => window.__r = r === undefined ? 'done' : r); 1")
    c.wait("window.__r !== undefined")
    return c.js("window.__r")


@FORMATS
def test_duplicate_page_with_table_is_one_undo_step_and_saves(server, chrome, tmp_path, hwp):
    page = open_page(chrome, server, build(tmp_path / ("p.hwp" if hwp else "p.hwpx"), hwp))
    c = chrome
    assert page_count(c) == 3
    before = summary(c)
    go_to_page(c, 2)
    undo_depth = c.js("editor.undoStack.length")
    assert run_async(c, "editor.duplicatePageContent()") is True
    after = summary(c)
    assert page_count(c) == 4 and tables(c) == 2
    assert [s.lstrip("|") for s in after].count("둘째 쪽 A") == 2 and [s.lstrip("|") for s in after].count("둘째 쪽 B") == 2
    # the copy follows the original, behind a page break, and the third page follows the copy
    i = after.index("둘째 쪽 B")
    assert after[i + 1].startswith("|둘째 쪽 A") and after[i + 4].startswith("|셋째 쪽")
    assert c.js("editor.undoStack.length") == undo_depth + 1
    keys = c.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table').map(i => i.c)")
    assert len(set(keys)) == 2  # the copy is a table of its own (a new control)
    path = tmp_path / ("copy.hwp" if hwp else "copy.hwpx")
    status, out, _ = request(server, "POST", f"/api/doc/{c.js('editor.docId')}/save", {"model": c.js("editor.serialize()"), "path": str(path)})
    assert status == 200, out
    model = read_back(path, hwp)
    paras = model["sections"][0]["paragraphs"]
    assert sum(1 for p in paras for it in p["items"] if it.get("kind") == "table") == 2
    texts = ["".join(i.get("t", "") for i in p["items"]) for p in paras]
    assert texts.count("둘째 쪽 A") == 2 and texts.count("셋째 쪽") == 1
    # undo brings the document back as it was
    c.js("editor.undo(); 1")
    assert summary(c) == before and page_count(c) == 3
    assert c.errors() == []


@FORMATS
def test_duplicate_page_with_picture(server, chrome, tmp_path, hwp):
    page = open_page(chrome, server, build(tmp_path / ("p.hwp" if hwp else "p.hwpx"), hwp, picture=True))
    c = chrome
    go_to_page(c, 2)
    assert run_async(c, "editor.duplicatePageContent()") is True
    srcs = c.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'picture').map(i => i.src)")
    assert len(srcs) == 2 and srcs[0] == srcs[1]  # the server copies the control: nothing is uploaded again
    path = tmp_path / ("pic.hwp" if hwp else "pic.hwpx")
    status, out, _ = request(server, "POST", f"/api/doc/{c.js('editor.docId')}/save", {"model": c.js("editor.serialize()"), "path": str(path)})
    assert status == 200, out
    paras = read_back(path, hwp)["sections"][0]["paragraphs"]
    assert sum(1 for p in paras for it in p["items"] if it.get("kind") == "picture") == 2
    assert c.errors() == []


@FORMATS
def test_delete_page_content_asks_and_undoes_in_one_step(server, chrome, tmp_path, hwp):
    page = open_page(chrome, server, build(tmp_path / ("p.hwp" if hwp else "p.hwpx"), hwp))
    c = chrome
    before = summary(c)
    go_to_page(c, 2)
    depth = c.js("editor.undoStack.length")
    c.js("window.confirm = m => { window.__asked = m; return false; }; registry.run('page.delete'); 1")
    assert c.js("window.__asked").startswith("2쪽에서 시작하는 문단 ") and summary(c) == before  # declined: nothing changes
    c.js("window.confirm = m => { window.__asked = m; return true; }; registry.run('page.delete'); 1")
    assert "문단 3개" in c.js("window.__asked")
    assert page_count(c) == 2 and tables(c) == 0
    assert [s.lstrip("|") for s in summary(c)] == ["첫째 쪽 A", "첫째 쪽 B", "셋째 쪽", "끝"]
    assert c.js("editor.undoStack.length") == depth + 1
    path = tmp_path / ("del.hwp" if hwp else "del.hwpx")
    status, out, _ = request(server, "POST", f"/api/doc/{c.js('editor.docId')}/save", {"model": c.js("editor.serialize()"), "path": str(path)})
    assert status == 200, out
    paras = read_back(path, hwp)["sections"][0]["paragraphs"]
    assert not any(it.get("kind") == "table" for p in paras for it in p["items"])
    c.js("editor.undo(); 1")
    assert summary(c) == before and page_count(c) == 3 and tables(c) == 1
    c.js("editor.redo(); 1")
    assert page_count(c) == 2
    assert c.errors() == []


def test_a_paragraph_that_goes_on_to_the_next_page_is_taken_whole(server, chrome, tmp_path):
    page = open_page(chrome, server, build(tmp_path / "p.hwpx", False, spill=True))
    c = chrome
    n = page_count(c)
    assert n >= 5
    go_to_page(c, 3)  # the third page: "셋째 쪽" and the start of the long paragraph
    block = c.js("(() => { const b = editor.pageBlock(); return {from: b.from, to: b.to, n: b.paragraphs.length}; })()")
    assert block["n"] == 2
    # the pages the long paragraph runs into start no paragraph: refused, nothing changes
    before = summary(c)
    msg = c.js("(() => { const r = editor.pageBlock(3); return r.error || null; })()")
    assert msg and "시작하는 문단이 없습니다" in msg
    assert summary(c) == before
    # a copy of page 3 carries the whole long paragraph
    go_to_page(c, 3)
    assert run_async(c, "editor.duplicatePageContent()") is True
    texts = c.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join('').length)")
    assert texts.count(len("가나다라마바사아자차카타파하 " * 700)) == 2
    c.js("editor.undo(); 1")
    assert summary(c) == before
    assert c.errors() == []


def test_refused_cases_leave_the_document_alone(server, chrome, tmp_path):
    page = open_page(chrome, server, build(tmp_path / "p.hwpx", False, spill=True))
    c = chrome
    before = summary(c)
    depth = c.js("editor.undoStack.length")
    # a page that only continues a paragraph
    msg = c.js("editor.pageBlock(3).error")
    assert msg and "이어지는" in msg
    # no change in the document and no undo step
    assert summary(c) == before and c.js("editor.undoStack.length") == depth
    # read-only
    c.js("editor.readOnly = true; 1")
    assert run_async(c, "editor.duplicatePageContent()") == "읽기 전용 문서입니다."
    assert c.js("editor.deletePageContent()") == "읽기 전용 문서입니다."
    c.js("editor.readOnly = false; 1")
    assert summary(c) == before and c.js("editor.undoStack.length") == depth
    assert c.errors() == []


def test_copy_refuses_what_cannot_be_made_again(server, chrome, tmp_path):
    page = open_page(chrome, server, build(tmp_path / "p.hwpx", False))
    c = chrome
    go_to_page(c, 1)
    # a control the editor does not know in the block: the copy is refused and says why
    c.js("""(() => { const p = editor.doc.sections[0].paragraphs[0];
      const doc = {...editor.doc, sections: [{...editor.doc.sections[0], paragraphs: [{...p, items: [...p.items, {c: 'x1', kind: 'other', cs: 0}]},
        ...editor.doc.sections[0].paragraphs.slice(1)]}]}; editor.doc = doc; editor.update(); })()""")
    go_to_page(c, 1)
    r = run_async(c, "editor.duplicatePageContent()")
    assert isinstance(r, str) and "알 수 없는" in r
    # the document is unchanged (still 3 pages)
    assert page_count(c) == 3 and c.errors() == []


@FORMATS
def test_deleting_the_first_page_keeps_the_section_settings(server, chrome, tmp_path, hwp):
    page = open_page(chrome, server, build(tmp_path / ("p.hwp" if hwp else "p.hwpx"), hwp))
    c = chrome
    go_to_page(c, 1)
    c.js("registry.run('page.delete'); 1")
    assert c.js("editor.doc.sections[0].paragraphs[0].items.some(i => i.kind === 'secd')")
    assert page_count(c) == 2
    path = tmp_path / ("first.hwp" if hwp else "first.hwpx")
    status, out, _ = request(server, "POST", f"/api/doc/{c.js('editor.docId')}/save", {"model": c.js("editor.serialize()"), "path": str(path)})
    assert status == 200, out
    paras = read_back(path, hwp)["sections"][0]["paragraphs"]
    assert any(it.get("kind") == "secd" for it in paras[0]["items"])
    assert c.errors() == []
