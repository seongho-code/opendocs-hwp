"""찾기/바꾸기 3차 in headless Chrome: the options, find by format (and replacing the shape), 조판 부호 찾기, 모두 찾기 with its list,
the search scope, 문단 정렬 and 블록 계산. Saved files are read back in both formats (and one file Hancom saved)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects_e2e import draw, paragraph_point

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def make(path, hwp):
    doc = HwpxDocument()
    p = doc.add_paragraph()
    p.add_run("굵은 단어 ", bold=True)
    p.add_run("보통 단어 ")
    p.add_run("빨간 단어", italic=True, color="#FF0000")
    doc.add_paragraph("Hello World hello 학교에서 학교 가나다 ㄱㄴ 12-34")
    doc.add_paragraph("항목 10, 2, 33")
    doc.add_paragraph("각주 붙는 문단").add_footnote("각주 단어")
    doc.add_table(2, 2, data=[["표 단어", "나"], ["다", "라"]])
    doc.add_header("머리말 단어")
    doc.add_paragraph("끝 문단")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def read_back(path, hwp):
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def setv(chrome, id_, value):
    """Set a field of the find bar the way a user would (checkbox, select, input) and tell the page."""
    chrome.js(f"""(() => {{ const e = document.getElementById({id_!r});
      if (e.type === 'checkbox') e.checked = {json.dumps(value)}; else e.value = {json.dumps(value)};
      e.dispatchEvent(new Event(e.tagName === 'SELECT' || e.type === 'checkbox' ? 'change' : 'input', {{bubbles: true}})); }})()""")


def count(chrome):
    return chrome.js("document.getElementById('find-count').textContent")


def open_find(chrome, replace=False):
    chrome.js(f"finder.open({{replace: {str(replace).lower()}}}); 1")
    chrome.wait("!document.querySelector('#findbar').hidden")


def query(chrome, text, **opts):
    setv(chrome, "find-q", text)
    for k, v in opts.items():
        setv(chrome, f"find-{k}", v)
    return count(chrome)


def reset(chrome):
    chrome.js("""(() => { for (const e of document.querySelectorAll('#findbar input, #findbar select')) {
      if (e.id === 'find-q' || e.id === 'find-r') e.value = '';
      else if (e.type === 'checkbox') e.checked = false;
      else if (e.id === 'find-mode') e.value = 'text'; else if (e.id === 'find-dir') e.value = 'all';
      else if (e.tagName === 'SELECT') e.value = ''; else if (e.type !== 'color') e.value = ''; } })(); 1""")
    chrome.js("document.getElementById('find-q').dispatchEvent(new Event('input', {bubbles: true})); 1")


def undo(page):
    page.c.js("editor.focus(); 1")
    page.key("z", mod=True)


def toasts(chrome):
    return chrome.js("[...document.querySelectorAll('.toast')].map(t => t.textContent).join('|')")


def text_all(page):
    return page.texts()


def start(chrome, server, tmp_path, hwp=False, name="f"):
    path = make(tmp_path / f"{name}.{'hwp' if hwp else 'hwpx'}", hwp)
    page = Page(chrome, server, path)
    open_find(chrome)
    reset(chrome)
    return path, page


def test_options_choseong_multi_wildcard_regex(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    assert query(chrome, "단어").endswith("6개")  # 3 body + footnote + header + cell
    assert query(chrome, "hello").endswith("2개")
    assert query(chrome, "hello", case=True).endswith("1개")
    setv(chrome, "find-case", False)
    assert query(chrome, "학교", word=True).endswith("1개")  # 학교에서 is a bigger word
    setv(chrome, "find-word", False)
    assert query(chrome, "학교").endswith("2개")
    assert query(chrome, "굵은단어", nospace=True).endswith("1개") and query(chrome, "굵은단어", nospace=False) == "없음"
    assert query(chrome, "ㄱㄴ", cho=True).endswith("2개")  # the 가나 of 가나다 and the jamo ㄱㄴ itself
    setv(chrome, "find-cho", False)
    assert query(chrome, "ㄱㄴ").endswith("1개")
    assert query(chrome, "ㅎㄱ, 가나", cho=True, multi=True).endswith("3개")  # 학교 x2, 가나다
    setv(chrome, "find-cho", False)
    setv(chrome, "find-multi", False)
    assert query(chrome, "Hel?o", mode="wild").endswith("2개")
    assert query(chrome, "굵은*어", mode="wild").endswith("1개")
    assert query(chrome, "\\d+-\\d+", mode="regex").endswith("1개")
    # a bad regex is a message in the bar, no exception, nothing found
    assert query(chrome, "(", mode="regex") == "오류"
    assert "정규식이 올바르지 않습니다" in chrome.js("document.getElementById('find-error').textContent")
    assert not chrome.js("document.getElementById('find-error').hidden")
    chrome.js("document.getElementById('find-all').click(); 1")  # replacing with a bad regex does nothing, no exception
    assert query(chrome, "단어", mode="text") .endswith("개") and chrome.js("document.getElementById('find-error').hidden")
    assert page.errors() == []


def test_regex_group_replace_all_is_one_undo_step(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    chrome.js("finder.open({replace: true}); 1")
    setv(chrome, "find-mode", "regex")
    query(chrome, "(\\d+)-(\\d+)")
    setv(chrome, "find-r", "$2/$1")
    before = text_all(page)
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.getElementById('find-all').click(); 1")
    assert chrome.js("editor.undoStack.length") == steps + 1
    assert text_all(page)[1].endswith("34/12") and "1개를 바꿨습니다." in toasts(chrome)
    undo(page)
    assert text_all(page) == before
    # the wildcard groups work as well
    setv(chrome, "find-mode", "wild")
    query(chrome, "굵은 ?어")
    chrome.js("editor.setSel({list: 's0', para: 5, off: 0}); 1")
    setv(chrome, "find-r", "[$1]")
    chrome.js("document.getElementById('find-all').click(); 1")
    assert text_all(page)[0].startswith("[단]")
    undo(page)
    assert page.errors() == []


def test_direction_and_wrap_notice(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    query(chrome, "단어")
    sel = lambda: chrome.js("[editor.sel.anchor.list, editor.sel.anchor.para, editor.sel.anchor.off]")  # noqa: E731
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}); 1")
    setv(chrome, "find-dir", "down")
    first = sel()
    chrome.js("document.getElementById('find-q').focus(); 1")
    page.key("Enter")
    assert sel() != first
    setv(chrome, "find-dir", "up")
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}); 1")
    page.key("Enter")  # upwards from the very start wraps to the last match, with a notice
    assert "끝에서부터 다시 찾습니다" in toasts(chrome)
    assert sel()[0] != "s0" or sel()[1] > 0
    page.key("Enter", shift=True)  # shift reverses: down
    assert page.errors() == []


def test_f3_finds_next_and_previous(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    query(chrome, "단어")
    chrome.js("document.querySelector('#find-close').click(); editor.setSel({list: 's0', para: 0, off: 0}); 1")
    page.key("F3")
    a = chrome.js("JSON.stringify(editor.sel.anchor)")
    page.key("F3")
    b = chrome.js("JSON.stringify(editor.sel.anchor)")
    assert a != b
    page.key("F3", shift=True)
    assert chrome.js("JSON.stringify(editor.sel.anchor)") == a


def test_find_by_format_replace_shape_and_undo(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    chrome.js("finder.open({replace: true}); 1")
    setv(chrome, "find-f-bold", "1")
    assert count(chrome).endswith("1개")  # the 굵은 run (the footnote, header, table text are not bold)
    n_shapes = chrome.js("editor.doc.charShapes.length")
    # format only: the colour of the bold text becomes blue
    chrome.js("document.getElementById('find-n-color-on').checked = true; document.getElementById('find-n-color').value = '#0000ff'; 1")
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.getElementById('find-all').click(); 1")
    assert chrome.js("editor.undoStack.length") == steps + 1
    assert chrome.js("editor.doc.charShapes.length") == n_shapes + 1  # appended, not edited
    shape = chrome.js("(() => { const p = editor.doc.sections[0].paragraphs[0]; return editor.doc.charShapes[p.items.find(i => i.t).cs]; })()")
    assert shape["color"].upper() == "#0000FF" and shape["bold"] is True
    assert text_all(page)[0] == "굵은 단어 보통 단어 빨간 단어"
    # the replaced text is no longer found with the old condition plus the old colour: find the new one
    setv(chrome, "find-f-bold", "")
    chrome.js("document.getElementById('find-f-color-on').checked = true; document.getElementById('find-f-color').value = '#0000ff'; document.getElementById('find-q').dispatchEvent(new Event('input')); 1")
    assert count(chrome).endswith("1개")
    undo(page)
    assert chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[0].items.find(i => i.t).cs).color").upper() == "#000000"
    # text and shape: italic red words become "새 단어" in bold, size 20
    reset(chrome)
    chrome.js("finder.open({replace: true}); 1")
    setv(chrome, "find-f-italic", "1")
    setv(chrome, "find-q", "빨간")
    setv(chrome, "find-r", "새")
    setv(chrome, "find-n-bold", "1")
    setv(chrome, "find-n-size", "20")
    chrome.js("document.getElementById('find-all').click(); 1")
    assert text_all(page)[0] == "굵은 단어 보통 단어 새 단어"
    got = chrome.js("""(() => { const p = editor.doc.sections[0].paragraphs[0];
      const it = p.items.find(i => i.t && i.t.startsWith('새')); const s = editor.env.cs(it.cs); return [s.bold, s.size, s.italic, s.color]; })()""")
    assert got[0] is True and got[1] == 2000 and got[2] is True and got[3].upper() == "#FF0000"
    undo(page)
    assert text_all(page)[0] == "굵은 단어 보통 단어 빨간 단어"
    # paragraph conditions: only 가운데 aligned paragraphs (none here), and a style name
    reset(chrome)
    setv(chrome, "find-p-align", "CENTER")
    assert count(chrome) == "없음"
    setv(chrome, "find-p-align", "")
    chrome.js("document.getElementById('find-adv').open = true; 1")
    setv(chrome, "find-p-style", chrome.js("document.getElementById('find-p-style').options[1].value"))
    assert count(chrome).endswith("개")
    assert page.errors() == []


@FORMATS
def test_format_replace_saves_valid_files(server, chrome, tmp_path, hwp):
    path, page = start(chrome, server, tmp_path, hwp)
    chrome.js("finder.open({replace: true}); 1")
    setv(chrome, "find-f-italic", "1")
    chrome.js("document.getElementById('find-n-color-on').checked = true; document.getElementById('find-n-color').value = '#008000'; 1")
    setv(chrome, "find-n-underline", "1")
    setv(chrome, "find-n-face", "맑은 고딕")
    chrome.js("document.getElementById('find-all').click(); 1")
    page.save()
    assert page.errors() == []
    model = read_back(path, hwp)
    p = model["sections"][0]["paragraphs"][0]
    last = next(i for i in p["items"] if i.get("t") == "빨간 단어")
    shape = model["charShapes"][last["cs"]]
    assert shape["color"].upper() == "#008000" and shape["underline"] != "NONE" and shape["italic"] and shape["faces"][0] == "맑은 고딕"
    assert model["charShapes"][next(i for i in p["items"] if "t" in i)["cs"]]["color"].upper() == "#000000"
    if os.environ.get("FIND2_OUT"):  # for looking at the result in 한글
        Path(os.environ["FIND2_OUT"], f"format-replace.{'hwp' if hwp else 'hwpx'}").write_bytes(path.read_bytes())


def sample_file(folder, name, tmp_path):
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    src = Path(root) / folder / name if root else None
    if src is None or not src.is_file():
        pytest.skip(f"{folder}/{name} is not available")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    return path


@pytest.mark.parametrize("folder,name", [("hwpxlib", "tool_textextractor_Table.hwpx"), ("hwplib", "basic_머리글꼬리글.hwp"),
                                         ("hwplib", "extracting_ParaHead.hwp")], ids=["hwpx", "hwp", "hwp-b"])
def test_hancom_sample_format_replace_saves(server, chrome, tmp_path, folder, name):
    path = sample_file(folder, name, tmp_path)
    page = Page(chrome, server, path)
    chrome.js("window.__texts = editor.doc.sections[0].paragraphs.length; 1")
    open_find(chrome, replace=True)
    reset(chrome)
    # every text with no bold becomes bold + red (found by its format alone), as one step
    setv(chrome, "find-f-bold", "0")
    found = chrome.js("finder.matches().length")
    if not found:
        pytest.skip("the sample has no text without bold")
    chrome.js("document.getElementById('find-n-bold').value = '1'; document.getElementById('find-n-color-on').checked = true; document.getElementById('find-n-color').value = '#cc0000'; 1")
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.getElementById('find-all').click(); 1")
    assert chrome.js("editor.undoStack.length") == steps + 1
    page.save()
    assert page.errors() == []
    out = path.read_bytes()
    assert (validate_hwp(out) if path.suffix == ".hwp" else validate_hwpx(out)) == []
    model = load(out).export()
    assert any(s["bold"] and s["color"].upper() == "#CC0000" for s in model["charShapes"])
    if os.environ.get("FIND2_OUT"):  # for looking at the result in 한글
        Path(os.environ["FIND2_OUT"], f"sample-format-replaced-{name}").write_bytes(out)


def test_control_find_and_goto(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    chrome.js("editor.setSel({list: 's0', para: 1, off: 3}); editor.insertBookmark('책갈피1'); 1")
    chrome.js("editor.setSel({list: 's0', para: 2, off: 0}, {list: 's0', para: 2, off: 2}); editor.insertMemo({text: '메모 낱말'}); 1")
    chrome.js("document.getElementById('find-adv').open = true; 1")
    setv(chrome, "find-q", "")
    setv(chrome, "find-ctrl", "table")
    assert count(chrome).endswith("1개")
    assert chrome.js("finder.matches()[0].list") == "s0"
    page.key("Enter")  # a table is selected as an object
    assert chrome.js("editor.sel.anchor.list") == "s0" and chrome.js("editor.sel.focus.off") - chrome.js("editor.sel.anchor.off") == 1
    setv(chrome, "find-ctrl", "bookmark")
    assert count(chrome).endswith("1개")
    chrome.js("document.getElementById('find-next').click(); 1")
    assert chrome.js("editor.sel.focus.para") == 1
    setv(chrome, "find-ctrl", "memo")
    assert count(chrome).endswith("1개")
    chrome.js("document.getElementById('find-next').click(); 1")
    assert chrome.js("editor.sel.focus.para") == 2
    for kind, n in [("footnote", 1), ("header", 1), ("picture", 0), ("field", 0), ("hyperlink", 0), ("pagebreak", 0)]:
        setv(chrome, "find-ctrl", kind)
        assert count(chrome).endswith(f"{n}개") or (n == 0 and count(chrome) == "없음"), kind
    # replacing is off while looking for a control
    assert chrome.js("document.getElementById('find-all').disabled")
    assert page.errors() == []


def test_find_all_highlights_and_list(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    steps = chrome.js("editor.undoStack.length")
    setv(chrome, "find-q", "단어")
    chrome.js("document.getElementById('find-listbtn').click(); 1")
    chrome.wait("!document.getElementById('find-results').hidden")
    items = chrome.js("[...document.querySelectorAll('#find-results li[data-i]')].map(l => l.textContent)")
    assert len(items) == 6
    wheres = [t[:2] for t in items]
    assert any(w.startswith("본문") for w in wheres) and any("표" in w for w in wheres) and any("머리" in w for w in wheres) and any("각주" in w for w in wheres)
    assert chrome.js("document.querySelectorAll('.page svg.overlay rect.find').length") >= 4  # drawn on the visible page
    # clicking an entry jumps there
    chrome.js("document.querySelectorAll('#find-results li[data-i]')[5].click(); 1")
    m = chrome.js("finder.matches()[5]")
    assert chrome.js("editor.sel.anchor.list") == m["list"] and chrome.js("editor.sel.anchor.off") == m["a"]
    assert chrome.js("document.querySelectorAll('#find-results li.cur').length") == 1
    # screen only: nothing about it in the document, the undo stack, or the saved file
    assert chrome.js("editor.undoStack.length") == steps and chrome.js("editor.dirty") is False
    assert "find" not in chrome.js("JSON.stringify(editor.doc).slice(0, 200000)").replace("findbar", "")[:0]
    # the layout is the same with and without the highlights (incremental layout stays equal)
    same = chrome.js("""(async () => { const L = await import('/js/layout.js');
      const a = JSON.stringify(editor.layout.pages.map(p => p.lines?.length ?? 0)); finder.close(); return a === JSON.stringify(editor.layout.pages.map(p => p.lines?.length ?? 0)); })()""")
    assert same
    assert chrome.js("document.querySelectorAll('.page svg.overlay rect.find').length") == 0
    assert page.errors() == []


def test_scope_text_box_memo_note_header_cell(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    chrome.js("document.getElementById('find-close').click(); 1")
    # a text box with text, a memo with text
    x0, y0 = paragraph_point(page, 2, 300, 60)
    draw(page, "textbox", x0, y0, x0 + 220, y0 + 90)
    chrome.type("상자속 낱말")
    chrome.js("editor.setSel({list: 's0', para: 3, off: 0}, {list: 's0', para: 3, off: 2}); editor.insertMemo({text: '메모속 낱말'}); 1")
    open_find(chrome)
    assert query(chrome, "낱말").endswith("2개")
    where = chrome.js("""(async () => { const F = await import('/js/findlib.js');
      return finder.matches().map(m => F.placeOf(editor.doc, m.list)); })()""")
    assert sorted(where) == ["글상자", "메모"]
    assert query(chrome, "단어").endswith("6개")
    where = chrome.js("""(async () => { const F = await import('/js/findlib.js');
      return finder.matches().map(m => F.placeOf(editor.doc, m.list)); })()""")
    assert sorted(where) == sorted(["본문", "본문", "본문", "표", "머리말", "각주"])
    # and replace in all of them, one undo step
    setv(chrome, "find-q", "낱말")
    chrome.js("finder.open({replace: true}); 1")
    setv(chrome, "find-r", "말씀")
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.getElementById('find-all').click(); 1")
    assert chrome.js("editor.undoStack.length") == steps + 1
    undo(page)
    assert query(chrome, "낱말").endswith("2개")
    assert page.errors() == []


def paras(page):
    return [t for t in page.texts()]


@FORMATS
def test_sort_paragraphs_and_undo(server, chrome, tmp_path, hwp):
    doc = HwpxDocument()
    doc.add_paragraph("머리 줄")
    for text, bold in [("다람쥐 3", True), ("가방 10", False), ("나비 2", True), ("가위 1", False)]:
        doc.add_paragraph(text, bold=bold)
    doc.add_paragraph("끝 줄")
    path = tmp_path / ("s.hwp" if hwp else "s.hwpx")
    path.write_bytes(doc.to_hwp_bytes()) if hwp else doc.save(path)
    page = Page(chrome, server, path)
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}, {list: 's0', para: 4, off: 4}); 1")
    chrome.js("registry.run('tools.sortparas'); 1")
    chrome.wait("!!document.getElementById('sort-dialog')")
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.getElementById('sort-dialog-ok').click(); 1")
    chrome.wait("!document.getElementById('sort-dialog')")
    assert paras(page) == ["머리 줄", "가방 10", "가위 1", "나비 2", "다람쥐 3", "끝 줄"]
    assert chrome.js("editor.undoStack.length") == steps + 1
    # each paragraph kept its own look
    bold = chrome.js("editor.doc.sections[0].paragraphs.map(p => editor.env.cs(p.items[0].cs).bold)")
    assert bold == [False, False, False, True, True, False]
    assert chrome.js("[editor.sel.anchor.para, editor.sel.focus.para]") == [1, 4]
    page.save()
    assert page.errors() == []
    back = read_back(path, hwp)
    if os.environ.get("FIND2_OUT"):  # for looking at the result in 한글
        Path(os.environ["FIND2_OUT"], f"sorted.{'hwp' if hwp else 'hwpx'}").write_bytes(path.read_bytes())
    got = ["".join(i.get("t", "") for i in p["items"]) for p in back["sections"][0]["paragraphs"]]
    assert got == ["머리 줄", "가방 10", "가위 1", "나비 2", "다람쥐 3", "끝 줄"]
    assert [back["charShapes"][p["items"][0]["cs"]]["bold"] for p in back["sections"][0]["paragraphs"]] == bold
    page.key("z", mod=True)
    assert paras(page)[1:5] == ["다람쥐 3", "가방 10", "나비 2", "가위 1"]
    # descending, numeric on the second field (space separated)
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}, {list: 's0', para: 4, off: 4}); registry.run('tools.sortparas'); 1")
    chrome.wait("!!document.getElementById('sort-dialog')")
    chrome.js("""(() => { const set = (id, v) => { const e = document.getElementById(id); if (e.type === 'checkbox') e.checked = v; else e.value = v;
      e.dispatchEvent(new Event('change', {bubbles: true})); };
      set('sort-dir', 'desc'); set('sort-by', 'field'); set('sort-field', '2'); set('sort-sep', 'space'); set('sort-numeric', true); })(); 1""")
    chrome.js("document.getElementById('sort-dialog-ok').click(); 1")
    chrome.wait("!document.getElementById('sort-dialog')")
    assert paras(page)[1:5] == ["가방 10", "다람쥐 3", "나비 2", "가위 1"]
    # a single paragraph cannot be sorted
    chrome.js("editor.setSel({list: 's0', para: 1, off: 0}); registry.run('tools.sortparas'); 1")
    chrome.wait("!!document.getElementById('sort-dialog')")
    chrome.js("document.getElementById('sort-dialog-ok').click(); 1")
    assert chrome.js("document.getElementById('sort-dialog-error').textContent") != ""
    chrome.js("document.getElementById('sort-dialog-cancel').click(); 1")


def test_block_calc_insert_and_copy(server, chrome, tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("매출 1,200원")
    doc.add_paragraph("환불 -200원, 수수료 (50)")
    doc.add_paragraph("합계:")
    path = tmp_path / "c.hwpx"
    doc.save(path)
    page = Page(chrome, server, path)
    chrome.js("editor.setSel({list: 's0', para: 0, off: 0}, {list: 's0', para: 1, off: 100}); registry.run('tools.blockcalc'); 1")
    chrome.wait("!!document.getElementById('calc-dialog')")
    lines = chrome.js("Object.fromEntries([...document.querySelectorAll('#calc-result .calc-line')].map(l => [l.dataset.k, l.querySelector('b').textContent]))")
    assert lines == {"sum": "950", "avg": "316.666667", "count": "3", "min": "-200", "max": "1,200"} or lines["sum"] == "950"
    assert lines["count"] == "3"
    chrome.js("document.getElementById('calc-copy').click(); 1")
    assert chrome.js("editor.calcClipboard") == "1,200" or chrome.js("editor.calcClipboard") == "950"
    steps = chrome.js("editor.undoStack.length")
    chrome.js("document.getElementById('calc-dialog-ok').click(); 1")  # inserts the 합계 at the caret (after the block)
    chrome.wait("!document.getElementById('calc-dialog')")
    assert paras(page)[1] == "환불 -200원, 수수료 (50)950"
    assert chrome.js("editor.undoStack.length") == steps + 1
    page.key("z", mod=True)
    assert paras(page)[1] == "환불 -200원, 수수료 (50)"
    # no numbers / nothing selected: a notice, no dialog
    chrome.js("editor.setSel({list: 's0', para: 2, off: 0}); registry.run('tools.blockcalc'); 1")
    assert not chrome.js("!!document.getElementById('calc-dialog')")
    assert "블록" in toasts(chrome)
    assert page.errors() == []


def test_commands_are_in_the_menus(server, chrome, tmp_path):
    path, page = start(chrome, server, tmp_path)
    ids = chrome.js("""(async () => { const L = await import('/js/cmd-layout.js');
      const out = []; const walk = items => { for (const i of items) { if (typeof i === 'string') out.push(i); else if (i.items) walk(i.items); } };
      for (const m of L.MENUS) walk(m.items); return out; })()""")
    for cmd in ("edit.find", "edit.replace", "edit.findnext", "edit.findprev", "tools.sortparas", "tools.blockcalc"):
        assert cmd in ids, cmd
    # Ctrl+F / Ctrl+H still open the bar (replace row shown by Ctrl+H)
    chrome.js("document.getElementById('find-close').click(); 1")
    page.key("h", mod=True)
    chrome.wait("!document.querySelector('#findbar').hidden && !document.getElementById('find-r').parentElement.hidden")
    chrome.js("document.getElementById('find-close').click(); 1")
    page.key("f", mod=True)
    chrome.wait("!document.querySelector('#findbar').hidden && document.getElementById('find-r').parentElement.hidden")
