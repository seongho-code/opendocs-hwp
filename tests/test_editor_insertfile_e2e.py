"""입력 > 문서 끼워 넣기 in the browser (headless Chrome): the file chooser, the options dialog, the result (flowing in
at the caret and as new sections), the report of what was left out, one undo step, saving in both formats and reading
the saved file again. Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument, PageSetup
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_insertfile import make_source

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def target(tmp_path, hwp: bool):
    doc = HwpxDocument()
    doc.add_paragraph("앞 문단")
    doc.add_paragraph("가운데 문단")
    doc.add_paragraph("뒤 문단")
    path = tmp_path / ("target.hwp" if hwp else "target.hwpx")
    path.write_bytes(doc.to_hwp_bytes() if hwp else doc.to_bytes())
    return path


def texts(page: Page) -> list[list[str]]:
    return page.c.js("editor.doc.sections.map(s => s.paragraphs.map(p => p.items.map(i => i.t ?? '').join('')))")


def caret_in(page: Page, para: int, off: int) -> None:
    page.c.js(f"(() => {{ const pos = {{list: 's0', para: {para}, off: {off}}}; editor.setSel(pos, pos); }})()")


def choose_file(page: Page, path) -> None:
    """The command, the file dialog (folder, click the file, next)."""
    c = page.c
    c.js("registry.run('insert.file'); 1")
    c.wait("document.querySelector('#file-dialog')?.open && document.querySelector('#fd-title').textContent === '끼워 넣을 문서'")
    c.js(f"""(() => {{ const p = document.querySelector('#fd-path'); p.value = {json.dumps(str(path.parent))};
      p.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); }})()""")
    # (the list is read again after Enter: pick the file until the options dialog is there)
    c.wait(f"""(() => {{ if (document.querySelector('#insert-dialog')) return true;
      const li = [...document.querySelectorAll('#fd-list li.file')].find(l => l.textContent.startsWith({json.dumps(path.name)}));
      if (li) {{ li.click(); document.querySelector('#fd-ok').click(); }}
      return false; }})()""")


def insert_with(pg: Page, path, **options) -> None:
    choose_file(pg, path)
    pg.c.js(f"""(() => {{ const o = {json.dumps(options)};
      for (const [k, v] of Object.entries(o)) document.getElementById('ins-' + k).checked = v;
      document.getElementById('insert-dialog-ok').click(); }})()""")
    pg.c.wait("!!document.querySelector('#insert-report')")


def close_report(page: Page) -> None:
    page.c.js("document.getElementById('insert-report-ok').click(); 1")
    page.c.wait("!document.querySelector('#insert-report')")


def test_command_is_in_the_input_menu(server, chrome, tmp_path):
    Page(chrome, server, target(tmp_path, False))
    assert chrome.js("registry.isEnabled('insert.file')")
    assert chrome.js("[...document.querySelectorAll('#menubar [role=menuitem], #menubar button')].length > 0")
    assert chrome.js("registry.get('insert.file').menuLabel") == "문서 끼워 넣기…"


@FORMATS
def test_flow_in_at_the_caret_one_undo_step_and_save(server, chrome, tmp_path, hwp):
    src = make_source(tmp_path, "hwpx")
    page = Page(chrome, server, target(tmp_path, hwp))
    caret_in(page, 1, 2)  # "가운|데 문단"
    undo_before = chrome.js("editor.undoStack.length")
    insert_with(page, src, char=True, para=True, style=True, page=False)
    report = chrome.js("document.getElementById('insert-summary').textContent")
    assert "끼워 넣었습니다" in report and "source.hwpx" in report
    assert chrome.js("editor.undoStack.length") == undo_before + 1  # one step
    t = texts(page)[0]
    assert t[0] == "앞 문단" and t[1].startswith("가운") and t[-1] == "뒤 문단"
    assert any(s.endswith("데 문단") for s in t)  # the text after the caret follows the inserted body
    assert any("끼워 넣을 제목" in s for s in t)
    # new definitions came with it
    assert chrome.js("editor.doc.charShapes.length") > 7
    close_report(page)
    # the new controls are in the model with editor ids, then undo takes all of it away
    assert chrome.js("""(() => { let n = 0; const walk = ps => { for (const p of ps) for (const it of p.items) {
      if (it.tmp && it.c === '~' + it.tmp) n++; walk(it.lists ? it.lists.flatMap(l => l.paragraphs) : []); } };
      walk(editor.doc.sections[0].paragraphs); return n; })()""") >= 5
    chrome.js("editor.undo(); 1")
    assert texts(page) == [["앞 문단", "가운데 문단", "뒤 문단"]]
    chrome.js("editor.redo(); 1")
    page.save()
    path = tmp_path / ("target.hwp" if hwp else "target.hwpx")
    data = path.read_bytes()
    issues = validate_hwp(data) if hwp else validate_hwpx(data)
    assert [str(i) for i in issues if i.severity == "error"] == []
    model = load(data).export()
    body = ["".join(it["t"] for it in p["items"] if "t" in it) for p in model["sections"][0]["paragraphs"]]
    assert body == t
    kinds = {it["kind"] for p in model["sections"][0]["paragraphs"] for it in p["items"] if "t" not in it}
    assert {"table", "picture", "footnote", "bookmark"} <= kinds
    assert page.errors() == []


def test_options_off_and_the_report_lists_what_was_left_out(server, chrome, tmp_path):
    src = tmp_path / "hf.hwpx"
    doc = HwpxDocument()
    doc.add_header("머리말 글")
    doc.add_footer("꼬리말 글")
    doc.add_paragraph("굵은 본문", bold=True, size=20)
    doc.save(src)
    page = Page(chrome, server, target(tmp_path, False))
    caret_in(page, 2, 0)
    shapes = chrome.js("editor.doc.charShapes.length")
    insert_with(page, src, char=False, para=False, style=False, page=False)
    assert chrome.js("editor.doc.charShapes.length") == shapes  # nothing new: the text takes the caret's shape
    dropped = chrome.js("[...document.querySelectorAll('#insert-dropped li')].map(li => li.textContent)")
    assert any("머리말" in d for d in dropped) and any("꼬리말" in d for d in dropped)
    close_report(page)
    assert any("굵은 본문" in s for s in texts(page)[0])


def test_keeping_the_page_setup_makes_sections(server, chrome, tmp_path):
    src = tmp_path / "land.hwpx"
    d = HwpxDocument()
    d.add_paragraph("가로 용지 본문")
    d.add_header("가로 머리말")
    d.add_section(PageSetup(landscape=True))
    d.add_paragraph("두 번째 구역")
    d.save(src)
    page = Page(chrome, server, target(tmp_path, False))
    caret_in(page, 1, 3)
    insert_with(page, src, page=True)
    assert chrome.js("document.getElementById('insert-dropped')") is None  # the header came along
    close_report(page)
    secs = chrome.js("editor.doc.sections.map(s => ({landscape: s.page.landscape, tmp: !!s.tmp, key: !!s.key}))")
    assert len(secs) == 4  # before the caret, the file's two sections, the rest of the text
    assert [s["landscape"] for s in secs] == [False, False, True, False]
    assert chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join(''))") == ["앞 문단", "가운데"]
    assert chrome.js("editor.doc.sections[3].paragraphs.map(p => p.items.filter(i => 't' in i).map(i => i.t).join(''))")[0] == " 문단"
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.sections.length") == 1
    chrome.js("editor.redo(); 1")
    page.save()
    model = load((tmp_path / "target.hwpx").read_bytes()).export()
    assert [s["page"]["landscape"] for s in model["sections"]] == [False, False, True, False]
    assert any("두 번째 구역" in "".join(it.get("t", "") for it in p["items"]) for s in model["sections"] for p in s["paragraphs"])
    assert page.errors() == []


def test_a_read_only_document_disables_the_command(server, chrome, tmp_path):
    from opendocs_hwp.hwp5.document import HwpFile

    d = HwpxDocument()
    d.add_paragraph("읽기 전용")
    dist = tmp_path / "dist.hwp"
    HwpFile.open(d.to_hwp_bytes()).save_distribution(dist)
    Page(chrome, server, dist)
    assert chrome.js("editor.readOnly") is True
    assert not chrome.js("registry.isEnabled('insert.file')")


def test_an_error_from_the_server_is_a_toast_not_a_change(server, chrome, tmp_path):
    bad = tmp_path / "bad.hwp"
    bad.write_bytes(b"this is not a document" * 30)
    page = Page(chrome, server, target(tmp_path, False))
    before = texts(page)
    choose_file(page, bad)
    chrome.js("document.getElementById('insert-dialog-ok').click(); 1")
    chrome.wait("!!document.querySelector('.toast.error')")
    assert texts(page) == before and not chrome.js("editor.dirty")
