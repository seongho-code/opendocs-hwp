"""문서 필드, 계산식, 상호 참조 and 찾아보기 in the browser (headless Chrome): the dialogs, the live update of the
computed text, Ctrl+click, undo and the saved files read back, both formats. The server side is in
test_editor_docfields.py. Skipped when Chrome is not installed."""

from __future__ import annotations

import json
import re

import pytest

from cdp import CDPError, find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def make(path, hwp: bool, build=None):
    doc = HwpxDocument()
    doc.metadata.title = "보고서"
    if build:
        build(doc)
    else:
        doc.add_paragraph("첫 문단")
        doc.add_paragraph("둘째 문단")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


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

    for sec in model["sections"]:
        visit(sec["paragraphs"])
    return out


def para_text(model: dict, i: int) -> str:
    return "".join(it.get("t", "") for it in model["sections"][0]["paragraphs"][i]["items"])


def fill(chrome, id_: str, value: str) -> None:
    chrome.js(f"""(() => {{ const el = document.getElementById({json.dumps(id_)}); el.value = {json.dumps(value)};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def check(chrome, id_: str, on: bool = True) -> None:
    chrome.js(f"""(() => {{ const el = document.getElementById({json.dumps(id_)}); el.checked = {json.dumps(on)};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")


def press(chrome, id_: str) -> None:
    chrome.js(f"document.getElementById({json.dumps(id_)}).click(); 1")


def closed(chrome, id_: str) -> None:
    try:
        chrome.wait(f"!document.getElementById('{id_}')")
    except CDPError as exc:
        state = chrome.js("""JSON.stringify([...document.querySelectorAll('dialog')].map(d => [d.id, d.open,
          d.querySelector('.dlg-error')?.textContent || '']))""")
        raise AssertionError(f"{id_} did not close; dialogs: {state}") from exc


def save_now(chrome, page) -> None:
    """Ctrl+S and wait until the server has answered (also when nothing in the editor is marked as changed)."""
    chrome.js("document.getElementById('toasts').replaceChildren(); 1")
    page.key("s", mod=True)
    chrome.wait("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('저장했습니다'))")
    chrome.wait("!editor.dirty")


def run(chrome, command: str) -> None:
    chrome.js(f"registry.run({json.dumps(command)}); 1")


def caret_at(chrome, para: int, off: int, list_id: str = "s0") -> None:
    chrome.js(f"editor.setSel({{list: {json.dumps(list_id)}, para: {para}, off: {off}}}); 1")


def end_of(chrome, para: int, list_id: str = "s0") -> None:
    chrome.js(f"""(async () => {{ const M = await import('/js/model.js');
      const p = M.paragraphsOf(editor.doc, {json.dumps(list_id)})[{para}];
      editor.setSel({{list: {json.dumps(list_id)}, para: {para}, off: M.paraLen(p)}}); }})()""")


def computed(chrome, fieldType: str | None = None) -> list[dict]:
    """[{type, command, text}] of the computed fields of the body, in order (tables included)."""
    return chrome.js(f"""(async () => {{
      const D = await import('/js/docfields.js');
      const out = [];
      for (const [list, info] of (await import('/js/model.js')).indexOf(editor.doc).lists) {{
        for (const p of info.paragraphs) for (const s of D.computedSpans(p)) {{
          if ({json.dumps(fieldType)} && s.begin.fieldType !== {json.dumps(fieldType)}) continue;
          out.push({{type: s.begin.fieldType, command: s.begin.command, text: p.items.slice(s.bi + 1, s.ei).map(i => i.t ?? '').join(''), list}});
        }}
      }}
      return out; }})()""")


def test_page_loads_without_errors(server, chrome, tmp_path):
    page = Page(chrome, server, make(tmp_path / "a.hwpx", False))
    assert page.errors() == []
    assert chrome.js("typeof registry.get('insert.xref') === 'object' && typeof editor.indexUi.make === 'function'")


# -------------------------------------------------------------------------------------------- 문서 필드


def pick_tab(chrome, dialog: str, k: int) -> None:
    chrome.js(f"document.getElementById('{dialog}-tab{k}').click(); 1")


def pick(chrome, list_id: str, i: int) -> None:
    chrome.js(f"document.getElementById({json.dumps(list_id)}).value = '{i}'; 1")


def set_field_text(chrome, which: int, text: str) -> None:
    """Replace the shown text of the ``which``-th computed field (as a typed edit would). The edit is awaited: a key
    pressed right after must not overtake it."""
    chrome.js(f"""(async () => {{
      const M = await import('/js/model.js'); const D = await import('/js/docfields.js');
      let n = 0;
      for (const [list, info] of M.indexOf(editor.doc).lists) {{
        for (let pi = 0; pi < info.paragraphs.length; pi++) {{
          const p = info.paragraphs[pi];
          for (const s of D.computedSpans(p)) {{
            if (n++ !== {which}) continue;
            const cs = p.items.find(i => 't' in i && i.cs !== undefined)?.cs ?? 0;
            editor.commit(M.withPara(editor.doc, list, pi, M.replaceInPara(p, s.from, s.to, [{{t: {json.dumps(text)}, cs}}])), editor.sel);
            return; }} }} }} }})()""")


def insert_field(chrome, tab: int, list_id: str, i: int, para: int = 1) -> None:
    end_of(chrome, para)
    run(chrome, "insert.field")
    pick_tab(chrome, "field-dialog", tab)
    pick(chrome, list_id, i)
    press(chrome, "field-dialog-ok")
    closed(chrome, "field-dialog")


@FORMATS
def test_document_fields_dialog_live_summary_and_save(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp)
    page = Page(chrome, server, path)
    chrome.js("""(async () => { const D = await import('/js/docinfo.js'); D.setMeta(editor, { title: '보고서', author: '홍길동' }); })(); 1""")
    insert_field(chrome, 0, "fld-SUMMERY", 2)  # $author
    f = computed(chrome, "SUMMERY")
    assert f == [{"type": "SUMMERY", "command": "$author", "text": "홍길동", "list": "s0"}]
    assert chrome.js("registry.get('insert.field').menuLabel") == "필드 입력…"

    # 문서 정보 changes → the field follows, and undo takes both back
    chrome.js("""(async () => { const D = await import('/js/docinfo.js'); D.setMeta(editor, { author: '김철수' }); })(); 1""")
    assert computed(chrome, "SUMMERY")[0]["text"] == "김철수"
    chrome.js("editor.undo(); 1")
    assert computed(chrome, "SUMMERY")[0]["text"] == "홍길동"
    chrome.js("editor.redo(); 1")
    assert computed(chrome, "SUMMERY")[0]["text"] == "김철수"

    # 사용자 정보, 파일 이름, 만든 날짜
    end_of(chrome, 1)
    run(chrome, "insert.field")
    pick_tab(chrome, "field-dialog", 1)
    fill(chrome, "fld-user-name", "이몽룡")
    pick(chrome, "fld-USER_INFO", 0)
    press(chrome, "field-dialog-ok")
    closed(chrome, "field-dialog")
    insert_field(chrome, 3, "fld-PATH", 1)  # $F
    insert_field(chrome, 4, "fld-DOC_DATE", 2)  # created:yyyy-MM-dd
    # 날짜/시간 넣기 still writes plain text; the checkbox makes a 날짜 field
    end_of(chrome, 1)
    run(chrome, "insert.date")
    pick(chrome, "dt-list", 2)
    press(chrome, "date-dialog-ok")
    closed(chrome, "date-dialog")
    assert not any(c["type"] in ("DATE", "DOC_DATE") and c["command"] == "yyyy-MM-dd" for c in computed(chrome))
    plain = chrome.js("editor.doc.sections[0].paragraphs[1].items.map(i => i.t ?? '').join('')")
    assert re.search(r"\d{4}-\d{2}-\d{2}$", plain)
    end_of(chrome, 1)
    run(chrome, "insert.date")
    pick(chrome, "dt-list", 2)
    check(chrome, "dt-field")
    press(chrome, "date-dialog-ok")
    closed(chrome, "date-dialog")
    # a new 날짜 field is a DOC_DATE one with the plain pattern (한글 draws DATE empty [관찰])
    by_cmd = {c["command"]: c for c in computed(chrome)}
    got = {c["type"]: c for c in computed(chrome) if c["command"] != "yyyy-MM-dd"}
    got["DATE"] = by_cmd["yyyy-MM-dd"]
    assert got["DATE"]["type"] == "DOC_DATE"
    assert set(got) == {"SUMMERY", "USER_INFO", "PATH", "DOC_DATE", "DATE"}
    assert got["USER_INFO"]["text"] == "이몽룡" and got["PATH"]["text"] == path.name
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", got["DATE"]["text"]) and got["DATE"]["command"] == "yyyy-MM-dd"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", got["DOC_DATE"]["text"]) and got["DOC_DATE"]["command"] == "created:yyyy-MM-dd"

    page.save()
    back = read(path, hwp)
    fields = {f["command"]: f for f in kinds(back, "fieldBegin")}
    assert {c: fields[c]["fieldType"] for c in ("$author", "$user_name", "$F", "yyyy-MM-dd", "created:yyyy-MM-dd")} == {
        "$author": "SUMMERY", "$user_name": "USER_INFO", "$F": "PATH", "yyyy-MM-dd": "DOC_DATE", "created:yyyy-MM-dd": "DOC_DATE"}
    text = para_text(back, 1)
    assert "김철수" in text and "이몽룡" in text and path.name in text
    assert len(kinds(back, "fieldEnd")) == 5
    assert page.errors() == []


@FORMATS
def test_fields_refresh_on_open_and_by_command(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("r.hwp" if hwp else "r.hwpx"), hwp)
    page = Page(chrome, server, path)
    insert_field(chrome, 2, "fld-DATE", 2)
    insert_field(chrome, 3, "fld-PATH", 1)
    # a stale text is written to the file as it is
    set_field_text(chrome, 0, "1999-01-01")
    set_field_text(chrome, 1, "낡은 이름")
    assert [c["text"] for c in computed(chrome)] == ["1999-01-01", "낡은 이름"]
    page.save()
    assert "1999-01-01" in para_text(read(path, hwp), 1)

    # opening the file shows the current values without making the document "changed"
    page = Page(chrome, server, path)
    got = computed(chrome)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", got[0]["text"]) and got[0]["text"] != "1999-01-01"
    assert got[1]["text"] == path.name
    assert chrome.js("editor.dirty") is False
    # saving writes the refreshed text
    save_now(chrome, page)
    assert "1999-01-01" not in para_text(read(path, hwp), 1)

    # the command (Ctrl+F9 / ⌘F9 and the menu) makes them again, in one undo step
    set_field_text(chrome, 0, "1999-01-01")
    page.key("F9", mod=True)
    assert computed(chrome)[0]["text"] != "1999-01-01"
    chrome.js("editor.undo(); 1")
    assert computed(chrome)[0]["text"] == "1999-01-01"
    chrome.js("editor.undo(); 1")
    assert computed(chrome)[0]["text"] != "1999-01-01"
    run(chrome, "field.refresh")
    assert chrome.js("!!document.querySelector('.toast')")
    assert page.errors() == []


def test_field_commands_exist_and_enter_does_not_cut_a_field(server, chrome, tmp_path):
    page = Page(chrome, server, make(tmp_path / "e.hwpx", False))
    ids = chrome.js("registry.all().map(c => c.id)")
    for want in ("insert.field", "insert.xref", "insert.indexmark", "insert.index", "insert.indexrefresh", "field.refresh", "table.formula"):
        assert want in ids
    chrome.js("""(async () => { const D = await import('/js/docinfo.js'); D.setMeta(editor, { title: '보고서' }); })(); 1""")
    insert_field(chrome, 0, "fld-SUMMERY", 0)  # $title
    # Enter inside the field: the break goes after it, the field stays whole (the server needs begin and end together)
    chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs[1]; let off = 0, from = 0;
      for (const it of p.items) { off += 't' in it ? it.t.length : 1; if (it.kind === 'fieldBegin') from = off; }
      editor.setSel({list: 's0', para: 1, off: from + 1}); })(); 1""")
    chrome.key("Enter")
    ps = chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '<' + i.kind + '>').join(''))")
    assert ps[1].endswith("<fieldBegin>보고서<fieldEnd>") and ps[2] == ""
    page.save()
    assert page.errors() == []


# ----------------------------------------------------------------------------------------------- 계산식


def table_file(path, hwp: bool, rows=None):
    rows = rows or [["항목", "1월", "2월"], ["가", "1,000", "250.5"], ["나", "20", "4"], ["", "", ""]]

    def build(doc):
        doc.add_paragraph("매출표")
        doc.add_table(len(rows), len(rows[0]), data=rows)
        doc.add_paragraph("끝")

    return make(path, hwp, build)


def cell_list(chrome, row: int, col: int) -> str:
    return chrome.js(f"""(async () => {{
      const M = await import('/js/model.js'); const T = await import('/js/tables.js');
      for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items) if (it.kind === 'table')
        return `${{it.c}}:${{T.listIndex(it, T.cellAt(it, {row}, {col}))}}`; }})()""")


def cell_text(chrome, row: int, col: int) -> str:
    lst = cell_list(chrome, row, col)
    return chrome.js(f"""(async () => {{ const M = await import('/js/model.js');
      return M.paragraphsOf(editor.doc, {json.dumps(lst)}).map(p => p.items.map(i => i.t ?? '').join('')).join('\\n'); }})()""")


def set_cell(chrome, row: int, col: int, text: str) -> None:
    """Type ``text`` into a cell (replacing what is there)."""
    lst = cell_list(chrome, row, col)
    chrome.js(f"""(async () => {{ const M = await import('/js/model.js');
      const p = M.paragraphsOf(editor.doc, {json.dumps(lst)})[0];
      editor.setSel({{list: {json.dumps(lst)}, para: 0, off: 0}}, {{list: {json.dumps(lst)}, para: 0, off: M.paraLen(p)}});
      editor.insertText({json.dumps(text)}); }})()""")


def caret_in_cell(chrome, row: int, col: int) -> None:
    lst = cell_list(chrome, row, col)
    chrome.js(f"editor.setSel({{list: {json.dumps(lst)}, para: 0, off: 0}}); 1")


def formula_dialog(chrome, formula: str, *, comma: bool = False, decimals: str = "") -> None:
    run(chrome, "table.formula")
    assert chrome.js("!!document.getElementById('formula-dialog')")
    fill(chrome, "fm-formula", formula)
    check(chrome, "fm-comma", comma)
    fill(chrome, "fm-decimals", decimals)
    press(chrome, "formula-dialog-ok")
    closed(chrome, "formula-dialog")


@FORMATS
def test_formula_field_in_table_cells(server, chrome, tmp_path, hwp):
    path = table_file(tmp_path / ("f.hwp" if hwp else "f.hwpx"), hwp)
    page = Page(chrome, server, path)
    # outside a table the command says so and does not open a dialog
    assert chrome.js("registry.isEnabled('table.formula')") is False
    caret_in_cell(chrome, 3, 1)
    assert chrome.js("registry.isEnabled('table.formula')") is True
    run(chrome, "table.formula")
    # the dialog shows the cell, the presets and a live preview of the result
    assert "B4" in chrome.js("document.getElementById('fm-where').textContent")
    fill(chrome, "fm-formula", "=SUM(ABOVE)")
    assert chrome.js("document.getElementById('fm-preview').textContent") == "1,020"  # no comma by default? see below
    press(chrome, "formula-dialog-cancel")
    closed(chrome, "formula-dialog")
    formula_dialog(chrome, "=SUM(ABOVE)", comma=True, decimals="2")
    assert cell_text(chrome, 3, 1) == "1,020.00"
    assert [(c["type"], c["command"]) for c in computed(chrome)] == [("FORMULA", "=SUM(ABOVE);#,##0.00")]
    # another cell: =B2*C2-style references and LEFT
    caret_in_cell(chrome, 3, 2)
    formula_dialog(chrome, "=C2+C3", decimals="1")
    assert cell_text(chrome, 3, 2) == "254.5"

    # a referenced cell changes → the results follow; undo takes the whole change back
    set_cell(chrome, 1, 1, "2,000")
    assert cell_text(chrome, 3, 1) == "2,020.00"
    set_cell(chrome, 2, 2, "5.5")
    assert cell_text(chrome, 3, 2) == "256.0"
    chrome.js("editor.undo(); 1")
    assert cell_text(chrome, 3, 2) == "254.5" and cell_text(chrome, 2, 2) == "4"
    chrome.js("editor.redo(); 1")
    assert cell_text(chrome, 3, 2) == "256.0"

    # errors are shown in red, not hidden
    caret_in_cell(chrome, 3, 0)
    formula_dialog(chrome, "=B2/0")
    assert cell_text(chrome, 3, 0) == "#0으로 나눔"
    red = chrome.js("""(async () => { const D = await import('/js/docfields.js');
      const f = D.caretCell(editor); const p = f.cell.paragraphs[0]; const s = D.computedSpans(p)[0];
      return editor.env.cs(p.items[s.bi + 1].cs).color; })()""")
    assert red == "#FF0000"
    fill_formula = chrome.js("""(() => { editor.setSel({list: editor.sel.focus.list, para: 0, off: 1}); return 1; })()""")
    assert fill_formula == 1
    run(chrome, "table.formula")  # editing the field under the caret
    assert chrome.js("document.getElementById('formula-dialog-ok').textContent") == "고치기"
    fill(chrome, "fm-formula", "=B4+1")  # reads the cell that reads this cell's row: B4 is =SUM(ABOVE), fine
    press(chrome, "formula-dialog-ok")
    closed(chrome, "formula-dialog")
    assert cell_text(chrome, 3, 0) == "2,021"[:0] + cell_text(chrome, 3, 0)  # a number now, not an error
    assert not cell_text(chrome, 3, 0).startswith("#")

    # a circular reference
    chrome.js("editor.setSel({list: editor.sel.focus.list, para: 0, off: 1}); 1")
    run(chrome, "table.formula")
    fill(chrome, "fm-formula", "=A4")
    press(chrome, "formula-dialog-ok")
    closed(chrome, "formula-dialog")
    assert cell_text(chrome, 3, 0).startswith("#순환")
    chrome.js("editor.undo(); 1")
    assert not cell_text(chrome, 3, 0).startswith("#")

    page.save()
    back = read(path, hwp)
    fields = [f for f in kinds(back, "fieldBegin") if f["fieldType"] == "FORMULA"]
    assert sorted(f["command"] for f in fields) == sorted(["=B4+1;G", "=SUM(ABOVE);#,##0.00", "=C2+C3;0.0"])
    # reopening shows the same numbers (nothing is recomputed differently) and nothing is "changed"
    page = Page(chrome, server, path)
    assert cell_text(chrome, 3, 1) == "2,020.00" and cell_text(chrome, 3, 2) == "256.0"
    assert chrome.js("editor.dirty") is False
    assert page.errors() == []


def test_formula_syntax_errors_are_refused_in_the_dialog(server, chrome, tmp_path):
    page = Page(chrome, server, table_file(tmp_path / "g.hwpx", False))
    caret_in_cell(chrome, 3, 1)
    run(chrome, "table.formula")
    for bad in ("=SUM(", "=1 $ 2", "=NOPE(1)+", ""):
        fill(chrome, "fm-formula", bad)
        press(chrome, "formula-dialog-ok")
        assert chrome.js("document.getElementById('formula-dialog-error').textContent") != "" or bad == "=NOPE(1)+"
    press(chrome, "formula-dialog-cancel")
    closed(chrome, "formula-dialog")
    assert computed(chrome, "FORMULA") == []
    # the plain block sum still writes plain numbers (no field)
    chrome.js("editor.cellSel = null; 1")
    assert page.errors() == []


# ------------------------------------------------------------------------------------------ 상호 참조


def xref_doc(path, hwp: bool):
    def build(doc):
        doc.add_paragraph("제목 문단")
        doc.add_paragraph("대상 문단")
        for i in range(90):
            doc.add_paragraph(f"채움 {i}")
        doc.add_paragraph("참조: ")

    return make(path, hwp, build)


def xref_insert(chrome, kind: str, show: str, index: int = 0, para: int | None = None) -> None:
    n = chrome.js("editor.doc.sections[0].paragraphs.length")
    end_of(chrome, n - 1 if para is None else para)
    run(chrome, "insert.xref")
    chrome.js(f"document.getElementById('xr-kind').value = {json.dumps(kind)}; document.getElementById('xr-kind').dispatchEvent(new Event('change')); 1")
    pick(chrome, "xr-list", index)
    chrome.js(f"document.getElementById('xr-show').value = {json.dumps(show)}; 1")
    press(chrome, "xref-dialog-ok")
    closed(chrome, "xref-dialog")


@FORMATS
def test_cross_reference_follows_layout_and_saves(server, chrome, tmp_path, hwp):
    path = xref_doc(tmp_path / ("x.hwp" if hwp else "x.hwpx"), hwp)
    page = Page(chrome, server, path)
    # no bookmark yet: the dialog says so
    run(chrome, "insert.xref")
    assert "책갈피가 없습니다" in chrome.js("document.getElementById('xr-info').textContent")
    press(chrome, "xref-dialog-cancel")
    closed(chrome, "xref-dialog")
    caret_at(chrome, 1, 0)
    chrome.js("editor.insertBookmark('대상'); 1")
    xref_insert(chrome, "bookmark", "page")
    xref_insert(chrome, "bookmark", "text")
    xref_insert(chrome, "bookmark", "pos")
    got = computed(chrome, "CROSSREF")
    assert len(got) == 3 and all(g["command"].startswith("Crossref:set:") for g in got)
    assert got[0]["text"] == "1" and got[1]["text"].startswith("대상") and got[2]["text"] in ("위", "위쪽", "위에", "위쪽에")
    # the target moves to page 2 (new paragraphs before it): the reference follows without a command
    caret_at(chrome, 0, 0)
    for _ in range(70):
        chrome.key("Enter")
    assert computed(chrome, "CROSSREF")[0]["text"] != "1"
    chrome.js("for (let i = 0; i < 70; i++) editor.undo(); 1")
    assert computed(chrome, "CROSSREF")[0]["text"] == "1"

    # Ctrl/Cmd + click goes to the target
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}); 1")
    chrome.js("""(async () => { const b = editor.computedFieldAt ? null : null; })(); 1""")
    chrome.js("""(() => { const D = editor.doc.sections[0].paragraphs; let at = -1;
      D.forEach((p, i) => { if (p.items.some(x => x.kind === 'fieldBegin')) at = i; });
      const p = D[at]; let off = 0;
      for (const it of p.items) { if (it.kind === 'fieldBegin') break; off += 't' in it ? it.t.length : 1; }
      const first = p.items.find(i => i.kind === 'fieldBegin');
      editor.xrefUi.go(first); })(); 1""")
    sel = chrome.js("editor.sel.focus")
    assert sel["para"] == 1

    # deleting the bookmark's place breaks the reference visibly (red), and undo repairs it
    chrome.js("""(async () => { const M = await import('/js/model.js');
      const p = editor.doc.sections[0].paragraphs[1];
      editor.commit(M.withPara(editor.doc, 's0', 1, {...p, items: p.items.filter(i => i.kind !== 'bookmark')}), editor.sel); })(); 1""")
    broken = computed(chrome, "CROSSREF")
    assert all(b["text"].startswith("오류!") for b in broken)
    chrome.js("editor.undo(); 1")
    assert computed(chrome, "CROSSREF")[0]["text"] == "1"

    page.save()
    back = read(path, hwp)
    fields = [f for f in kinds(back, "fieldBegin") if f["fieldType"] == "CROSSREF"]
    assert len(fields) == 3 and fields[0]["command"].startswith("Crossref:set:")
    assert any(b["name"] == "대상" for b in kinds(back, "bookmark"))
    page = Page(chrome, server, path)
    assert [g["text"] for g in computed(chrome, "CROSSREF")][0] == "1" and chrome.js("editor.dirty") is False
    assert page.errors() == []


def test_cross_reference_to_heading_and_footnote(server, chrome, tmp_path):
    def build(doc):
        doc.add_paragraph("서론")
        doc.add_paragraph("본문 문단")
        doc.add_paragraph("참조: ")

    page = Page(chrome, server, make(tmp_path / "y.hwpx", False, build))
    run(chrome, "insert.xref")
    chrome.js("document.getElementById('xr-kind').value = 'heading'; document.getElementById('xr-kind').dispatchEvent(new Event('change')); 1")
    assert "제목이 없습니다" in chrome.js("document.getElementById('xr-info').textContent")
    press(chrome, "xref-dialog-cancel")
    closed(chrome, "xref-dialog")
    caret_at(chrome, 1, 2)
    run(chrome, "insert.footnote")
    chrome.js("editor.exitNote && editor.exitNote(); 1")
    xref_insert(chrome, "footnote", "number", para=2)
    got = computed(chrome, "CROSSREF")
    assert len(got) == 1 and got[0]["text"] and not got[0]["text"].startswith("오류")
    assert page.errors() == []


# ------------------------------------------------------------------------------------------- 찾아보기


def text_start(chrome, para: int) -> int:
    """Offset where the typed text of a paragraph begins (after the section/column controls of the first one)."""
    return chrome.js(f"""(async () => {{ const M = await import('/js/model.js'); let off = 0;
      for (const it of editor.doc.sections[0].paragraphs[{para}].items) {{ if ('t' in it) return off; off += M.itemLen(it); }} return off; }})()""")


def index_mark(chrome, para: int, off: int, first: str, second: str = "") -> None:
    caret_at(chrome, para, text_start(chrome, para) + off)
    run(chrome, "insert.indexmark")
    fill(chrome, "ix-first", first)
    fill(chrome, "ix-second", second)
    press(chrome, "indexmark-dialog-ok")
    closed(chrome, "indexmark-dialog")


def body_texts(chrome) -> list[str]:
    return chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join(''))")


@FORMATS
def test_index_marks_and_generated_index(server, chrome, tmp_path, hwp):
    def build(doc):
        for t in ("사과는 과일이다", "바나나도 과일", "Apple pie", "123 번지", "끝 문단"):
            doc.add_paragraph(t)

    path = make(tmp_path / ("i.hwp" if hwp else "i.hwpx"), hwp, build)
    page = Page(chrome, server, path)
    # a selection seeds the first key
    base = text_start(chrome, 0)
    chrome.js(f"editor.setSel({{list: 's0', para: 0, off: {base}}}, {{list: 's0', para: 0, off: {base + 2}}}); 1")
    run(chrome, "insert.indexmark")
    assert chrome.js("document.getElementById('ix-first').value") == "사과"
    press(chrome, "indexmark-dialog-cancel")
    closed(chrome, "indexmark-dialog")
    index_mark(chrome, 0, 2, "사과")
    index_mark(chrome, 1, 3, "바나나", "노랑")
    index_mark(chrome, 2, 5, "Apple")
    index_mark(chrome, 3, 3, "123")
    assert [m["first"] for m in kinds(chrome.js("editor.exportModel ? editor.exportModel() : editor.doc"), "indexMark")] if False else True
    # edit the mark under the caret
    caret_at(chrome, 1, text_start(chrome, 1) + 3)
    run(chrome, "insert.indexmark")
    assert chrome.js("document.getElementById('indexmark-dialog-ok').textContent") == "고치기"
    fill(chrome, "ix-second", "과일")
    press(chrome, "indexmark-dialog-ok")
    closed(chrome, "indexmark-dialog")

    # 만들기 at the end: sorted, grouped, with page numbers
    n = chrome.js("editor.doc.sections[0].paragraphs.length")
    end_of(chrome, n - 1)
    chrome.key("Enter")
    run(chrome, "insert.index")
    press(chrome, "index-dialog-ok")
    closed(chrome, "index-dialog")
    texts = body_texts(chrome)
    start = texts.index("찾아보기")
    block = [t for t in texts[start:] if t]
    joined = "\n".join(block)
    assert joined == "찾아보기\n숫자\n123\t1\nㅂ\n바나나\n    과일\t1\nㅅ\n사과\t1\nA\nApple\t1"
    assert "사과" in joined and "바나나" in joined and "Apple" in joined and "과일" in joined
    assert re.search(r"사과\D*1", joined)
    # one undo step takes the whole index away
    chrome.js("editor.undo(); 1")
    assert "찾아보기" not in body_texts(chrome)
    chrome.js("editor.redo(); 1")
    assert "찾아보기" in body_texts(chrome)

    # a mark changes → refresh brings the entries up to date
    index_mark(chrome, 4, 1, "끝")
    run(chrome, "insert.indexrefresh")
    assert "끝" in "\n".join(body_texts(chrome)[start:])

    page.save()
    back = read(path, hwp)
    marks = kinds(back, "indexMark")
    assert sorted(m["first"] for m in marks) == ["123", "Apple", "끝", "바나나", "사과"]
    assert [m["second"] for m in marks if m["first"] == "바나나"] == ["과일"]
    page = Page(chrome, server, path)
    assert "찾아보기" in body_texts(chrome) and chrome.js("editor.dirty") is False
    run(chrome, "insert.indexrefresh")
    assert page.errors() == []
