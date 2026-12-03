"""라벨 문서 만들기 in the browser (headless Chrome): the dialog (layout list, custom layout, repeat, mail-merge data pasted
in, start position), the new document it opens (one page per sheet, no spare pages), edited and saved in both formats.
Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects_e2e import FORMATS, long_document
from test_editor_server import request

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

DATA = "이름,주소\n가나다,서울 1\n라마바,서울 2\n사아자,서울 3\n차카타,서울 4\n파하갸,서울 5\n"


def set_value(c, sel: str, value, event="input"):
    c.js(f"""(() => {{ const e = document.querySelector({json.dumps(sel)}); e.value = {json.dumps(str(value))};
      e.dispatchEvent(new Event('{event}', {{bubbles: true}})); }})()""")


def open_dialog(page: Page):
    page.c.js("registry.run('tools.labels'); 1")
    page.c.wait("!!document.querySelector('#lb-dialog #lb-layout') && document.querySelectorAll('#lb-layout option').length > 5")


def new_doc_ready(c, old_id: str):
    c.wait(f"editor.docId !== '{old_id}' && !document.querySelector('#lb-dialog') && !!editor.layout")


def page_count(c) -> int:
    return c.js("editor.layout.pages.length")


def table_texts(c) -> list[list[str]]:
    return c.js("""(() => editor.doc.sections[0].paragraphs.flatMap(p => p.items.filter(it => it.kind === 'table')).map(t =>
      t.lists.filter(l => !l.caption).map(l => l.paragraphs.map(p => p.items.map(i => i.t ?? '').join('')).join('/'))))()""")


def test_dialog_lists_layouts_and_previews_the_sheet(server, chrome, tmp_path):
    page = Page(chrome, server, long_document(tmp_path / "base.hwpx", False))
    open_dialog(page)
    c = chrome
    names = c.js("[...document.querySelectorAll('#lb-layout option')].map(o => o.textContent)")
    assert "A4 2×5 (99.1×57 mm)" in names and names[-1] == "직접 입력…"
    assert c.js("document.querySelectorAll('#lb-sheet-box svg rect').length") == 10
    set_value(c, "#lb-layout", "a4-3x7", "change")
    assert c.js("document.querySelectorAll('#lb-sheet-box svg rect').length") == 21
    set_value(c, "#lb-start-row", 2)
    set_value(c, "#lb-start-col", 2)
    assert c.js("document.querySelectorAll('#lb-sheet-box svg rect[fill=\"#eee\"]').length") == 4
    set_value(c, "#lb-layout", "__custom__", "change")
    assert c.js("document.querySelector('#lb-custom').hidden") is False
    assert "한 쪽에" in c.js("document.querySelector('#lb-note').textContent")
    c.js("document.querySelector('#lb-cancel').click()")
    assert c.errors() == []


@FORMATS
def test_repeat_labels_new_document_edit_and_save(server, chrome, tmp_path, hwp):
    page = Page(chrome, server, long_document(tmp_path / "base.hwpx", False))
    c = chrome
    old = c.js("editor.docId")
    open_dialog(page)
    set_value(c, "#lb-layout", "a4-2x5", "change")
    set_value(c, "#lb-text", "보내는 사람\n홍길동")
    set_value(c, "#lb-format", "hwp" if hwp else "hwpx", "change")
    c.js("document.querySelector('#lb-guide').click()")
    c.js("document.querySelector('#lb-ok').click()")
    new_doc_ready(c, old)
    assert page_count(c) == 1
    texts = table_texts(c)
    assert len(texts) == 1 and texts[0].count("보내는 사람/홍길동") == 10
    # a label can be edited like any table cell; the document saves as a new file
    c.js("(() => { const t = editor.doc.sections[0].paragraphs[0].items.find(i => i.kind === 'table');"
         " const l = editor.firstPos(`${t.c}:0`); editor.setSel(l, l); })()")
    c.type("[수정]")
    assert "[수정]" in table_texts(c)[0][0]
    path = tmp_path / ("labels.hwp" if hwp else "labels.hwpx")
    # an unsaved document asks for a name on Ctrl+S (the app's save-as dialog): the test saves what the editor holds through the API
    status, out, _ = request(server, "POST", f"/api/doc/{c.js('editor.docId')}/save", {"model": c.js("editor.serialize()"), "path": str(path)})
    assert status == 200, out
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    model = load(data).export()
    (table,) = [it for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"]
    cells = [c for c in table["lists"] if not c.get("caption")]
    assert len(cells) == 10
    assert "[수정]" in "".join(i.get("t", "") for p in cells[0]["paragraphs"] for i in p["items"])
    assert c.errors() == []


def test_merge_labels_from_pasted_data_with_start_position(server, chrome, tmp_path):
    page = Page(chrome, server, long_document(tmp_path / "base.hwpx", False))
    c = chrome
    old = c.js("editor.docId")
    open_dialog(page)
    set_value(c, "#lb-layout", "a4-2x2", "change")
    c.js("document.querySelector('#lb-mode-merge').click()")
    assert c.js("document.querySelector('#lb-merge').hidden") is False
    set_value(c, "#lb-paste", DATA)
    c.js("document.querySelector('#lb-read').click()")
    c.wait("document.querySelector('#lb-data-info').textContent.includes('레코드 5개')")
    # the field list puts {{필드}} into the text
    set_value(c, "#lb-field", "이름", "change")
    c.js("(() => { const t = document.querySelector('#lb-text'); t.value += ' / '; })()")
    set_value(c, "#lb-field", "주소", "change")
    assert c.js("document.querySelector('#lb-text').value") == "{{이름}} / {{주소}}"
    set_value(c, "#lb-start-row", 2)
    set_value(c, "#lb-start-col", 1)
    c.js("document.querySelector('#lb-ok').click()")
    new_doc_ready(c, old)
    # 5 records starting at the third cell of a sheet of 4: 2 + 4 -> 2 sheets of labels ... 3 sheets in all (2, 4, 0 left)
    texts = table_texts(c)
    assert len(texts) == 2 and page_count(c) == 2
    assert [t for t in texts[0] if t] == ["가나다 / 서울 1", "라마바 / 서울 2"]
    assert [t for t in texts[1] if t] == ["사아자 / 서울 3", "차카타 / 서울 4", "파하갸 / 서울 5"]
    assert c.errors() == []


def test_bad_values_stay_in_the_dialog_with_a_message(server, chrome, tmp_path):
    page = Page(chrome, server, long_document(tmp_path / "base.hwpx", False))
    c = chrome
    open_dialog(page)
    set_value(c, "#lb-layout", "__custom__", "change")
    set_value(c, "#lb-labelW", 500)
    c.js("document.querySelector('#lb-ok').click()")
    c.wait("document.querySelector('#lb-error').textContent.length > 0")
    assert c.js("!!document.querySelector('#lb-dialog')")
    set_value(c, "#lb-labelW", 99.1)
    c.js("document.querySelector('#lb-mode-merge').click()")
    c.js("document.querySelector('#lb-ok').click()")
    c.wait("document.querySelector('#lb-error').textContent.includes('자료')")
    c.js("document.querySelector('#lb-cancel').click()")
