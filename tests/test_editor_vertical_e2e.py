"""세로쓰기 in the browser (headless Chrome): vertical cells and text boxes are drawn in columns from right to left,
with letters lying or standing as the direction says, on screen and in the print pages. Skipped when Chrome is not
installed."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import new_shape, shapes_of, with_shapes
from test_editor_vertical import table_of
from test_editor_tables import open_doc, save
from test_hwp5_writer import png
from vertical_lib import geometry_document, table_document, with_cell_directions, with_section_direction

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def name(hwp: bool) -> str:
    return "v.hwp" if hwp else "v.hwpx"


def lines(chrome, list_id: str, para: int = 0) -> list[dict]:
    return chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      return (L.indexLines(editor.layout).byPara.get('{list_id}#{para}') || []).map(r => ({{x: r.x, y: r.y, bh: r.bh,
        thick: r.cx1 - r.cx0, vert: r.vert && r.vert.mode, start: r.line.start, end: r.line.end}}));
    }})()""")


def cells(chrome) -> list[dict]:
    return chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      return [...L.indexLines(editor.layout).cells.entries()].map(([list, [c]]) => ({list, x: c.x, y: c.y, w: c.w, h: c.h}));
    })()""")


def turned_back(chrome) -> str:
    """The characters drawn upright (turned back inside their turned line)."""
    return chrome.js("[...document.querySelectorAll('svg.content .vline text[transform*=\"rotate(-90)\"]')]"
                     ".map(t => t.textContent).join('')")


def lying(chrome) -> str:
    return chrome.js("[...document.querySelectorAll('svg.content .vline text:not([transform*=\"rotate(-90)\"])')]"
                     ".map(t => t.textContent).join('')")


@FORMATS
def test_vertical_cells_are_laid_out_in_columns(server, chrome, tmp_path, hwp):
    path = tmp_path / name(hwp)
    table_document(path, hwp, ("VERTICAL",), text="첫 문단\n둘째 문단", width=20000)
    Page(chrome, server, path)
    cell = cells(chrome)[0]
    first, second = lines(chrome, cell["list"], 0)[0], lines(chrome, cell["list"], 1)[0]
    assert first["vert"] == "VERTICAL"
    # the first column is at the right, the next one left of it; both start at the top and run down
    assert second["x"] < first["x"] and second["y"] == first["y"]
    assert first["bh"] > 3 * first["thick"]
    assert cell["x"] <= second["x"] and first["x"] + first["thick"] <= cell["x"] + cell["w"] + 1
    assert cell["y"] <= first["y"] and first["y"] + first["bh"] <= cell["y"] + cell["h"] + 1
    assert chrome.errors() == []


def test_letters_lie_or_stand_as_the_direction_says(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False, ("VERTICAL",), text="가 ABC 12 「나」(다)…、")
    Page(chrome, server, path)
    assert "가" in turned_back(chrome) and "、" in turned_back(chrome)
    assert not set("ABC12「」()…") & set(turned_back(chrome))
    assert set("ABC12「」()…") <= set(lying(chrome))
    path = tmp_path / "standing.hwpx"
    table_document(path, False, ("VERTICALALL",), text="가 ABC 12 「나」(다)…、")
    Page(chrome, server, path)
    assert set("가ABC12나다、") <= set(turned_back(chrome))
    assert set("「」()") <= set(lying(chrome)) and not set("「」()") & set(turned_back(chrome))
    assert "…" in turned_back(chrome)


def test_a_horizontal_document_has_no_turned_text(server, chrome, tmp_path):
    path = tmp_path / "h.hwpx"
    table_document(path, False, ("HORIZONTAL",))
    Page(chrome, server, path)
    assert chrome.js("document.querySelectorAll('svg.content .vline').length") == 0
    assert chrome.js("editor.layout.pages.length") == 1


def test_a_row_grows_until_the_columns_fit_its_width(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False, ("VERTICAL", "HORIZONTAL"), text="세로쓰기로 긴 글을 넣습니다 " * 6, height=3000, width=12000)
    Page(chrome, server, path)
    cell = cells(chrome)[0]
    got = lines(chrome, cell["list"])
    assert len(got) > 1 and cell["h"] > 3000
    assert min(r["x"] for r in got) >= cell["x"] - 1
    assert max(r["y"] + r["bh"] for r in got) <= cell["y"] + cell["h"] + 1


@FORMATS
def test_a_vertical_text_box_and_an_upright_picture(server, chrome, tmp_path, hwp):
    path = tmp_path / "v.hwpx"
    holder = HwpxDocument()
    holder.add_paragraph("본문")
    table = holder.add_table(1, 1, width=20000, treat_as_char=True)
    table.cell(0, 0).paragraphs[0].add_picture(png(40, 20), width=6000, height=3000)
    path.write_bytes(with_cell_directions(holder.to_bytes(), ["VERTICAL"], height=15000))
    opened = open_doc(server, path)
    box = new_shape("textbox", "t", width=12000, height=9000)
    save(server, opened, with_shapes(opened, box, at=2))
    src = zipfile.ZipFile(io.BytesIO(path.read_bytes()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            part = src.read(info)
            if info.filename.endswith("section0.xml"):
                part = re.sub(rb'(<hp:drawText\b.*?)textDirection="HORIZONTAL"', rb'\1textDirection="VERTICAL"', part,
                              flags=re.S)
            z.writestr(info, part)
    target = tmp_path / ("out.hwp" if hwp else "out.hwpx")  # (a path the session has not opened)
    target.write_bytes(hwpx_to_hwp(out.getvalue()) if hwp else out.getvalue())
    Page(chrome, server, target)
    pic = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return editor.layout.pages.flatMap(p => L.flatten(p, editor.env)).filter(e => e.k === 'picture')
        .map(e => ({x: e.x, y: e.y, w: e.w, h: e.h}))[0]; })()""")
    cell = cells(chrome)[0]
    assert (pic["w"], pic["h"]) == (6000, 3000)  # not turned
    assert cell["x"] <= pic["x"] and pic["x"] + pic["w"] <= cell["x"] + cell["w"]
    assert cell["y"] <= pic["y"] and pic["y"] + pic["h"] <= cell["y"] + cell["h"]
    shape = chrome.js("""(async () => { const L = await import('/js/layout.js');
      const flat = L.flatten(editor.layout.pages[0], editor.env);
      const s = flat.find(e => e.k === 'shape');
      return {x: s.x, y: s.y, w: s.w, h: s.h, lines: flat.filter(e => e.k === 'line' && e.list.startsWith(`${s.item.c}:`))
        .map(e => ({x: e.x, y: e.y, vert: !!e.vert}))}; })()""")
    assert [r["vert"] for r in shape["lines"]] == [True, True]
    right, left = shape["lines"]
    assert shape["x"] < left["x"] < right["x"] < shape["x"] + shape["w"]
    assert chrome.errors() == []


def test_the_print_pages_are_drawn_the_same(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False)
    Page(chrome, server, path)
    count = "document.querySelectorAll('{} .vline').length"
    on_screen = chrome.js(count.format("svg.content"))
    printed = chrome.js("""(async () => { const P = await import('/js/print.js');
      const plan = P.planPrint(editor, {}); P.buildPrint(editor, plan);
      const n = document.querySelectorAll('#print-root .vline').length; document.querySelector('#print-root').remove();
      return n; })()""")
    assert on_screen > 0 and printed == on_screen


# -- caret, keys, mouse, selection, composition ------------------------------------

THREE = "가나다라\n마바사아\n자차카타"


def focus(chrome) -> list:
    return chrome.js("[editor.sel.focus.list, editor.sel.focus.para, editor.sel.focus.off]")


def set_caret(chrome, list_id: str, para: int, off: int) -> None:
    chrome.js(f"(() => {{ const p = {{list: '{list_id}', para: {para}, off: {off}}}; editor.setSel(p, p); }})()")


def caret(chrome) -> dict:
    return chrome.js("""(() => { const r = editor.caretEl.getBoundingClientRect();
      return {x: r.left, y: r.top, w: r.width, h: r.height}; })()""")


def client_point(chrome, list_id: str, para: int, off: int) -> tuple[float, float]:
    """The middle of the character after ``off`` on the screen."""
    return tuple(chrome.js(f"""(async () => {{ const L = await import('/js/layout.js');
      const r = L.indexLines(editor.layout).byPara.get('{list_id}#{para}')[0];
      const b = r.line.boxes[{off}]; const s = editor.scale();
      const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return [el.left + (r.x + r.bh * 0 + (r.cx1 - r.cx0) / 2) * s, el.top + (r.y + b.x - r.vert.cx0 + b.w / 4) * s]; }})()"""))


def open_vertical(server, chrome, tmp_path, hwp=False) -> tuple[Page, str]:
    path = tmp_path / name(hwp)
    table_document(path, hwp, ("VERTICAL", "HORIZONTAL"), text=THREE)
    page = Page(chrome, server, path)
    return page, cells(chrome)[0]["list"]


@FORMATS
def test_the_arrows_follow_what_is_seen(server, chrome, tmp_path, hwp):
    page, cell = open_vertical(server, chrome, tmp_path, hwp)
    set_caret(chrome, cell, 0, 1)
    before = caret(chrome)
    assert before["w"] > 4 * before["h"]  # a flat caret across the column
    page.key("ArrowDown")
    assert focus(chrome) == [cell, 0, 2]
    assert caret(chrome)["y"] > before["y"] and caret(chrome)["x"] == pytest.approx(before["x"], abs=1)
    page.key("ArrowLeft")
    assert focus(chrome) == [cell, 1, 2]
    assert caret(chrome)["x"] < before["x"]
    page.key("ArrowRight")
    page.key("ArrowUp")
    assert focus(chrome) == [cell, 0, 1]
    # past the last column: nothing lies left of the first cell
    set_caret(chrome, cell, 2, 0)
    page.key("ArrowLeft")
    assert focus(chrome) == [cell, 2, 4]
    # right of the first column is the next cell
    set_caret(chrome, cell, 0, 0)
    page.key("ArrowRight")
    assert focus(chrome)[0] == cells(chrome)[1]["list"]


def test_clicking_selecting_and_composing(server, chrome, tmp_path):
    page, cell = open_vertical(server, chrome, tmp_path)
    x, y = client_point(chrome, cell, 1, 2)
    chrome.click(x, y)
    assert focus(chrome) == [cell, 1, 2]
    x2, y2 = client_point(chrome, cell, 2, 3)
    chrome.drag(x, y, x2, y2)
    assert focus(chrome) == [cell, 2, 3]
    rects = chrome.js("editor.selectionRects().map(r => [r.x, r.y, r.w, r.h])")
    assert len(rects) == 2 and rects[1][0] < rects[0][0]  # the second column is further left
    assert all(h > w for _, _, w, h in rects)
    # the empty part of the cell, left of its columns, is still the cell
    box = chrome.js("""(async () => { const L = await import('/js/layout.js');
      const c = [...L.indexLines(editor.layout).cells.values()][0][0]; const s = editor.scale();
      const el = editor.pageEls[c.pageIndex].getBoundingClientRect();
      return [el.left + (c.x + 1500) * s, el.top + (c.y + 2000) * s]; })()""")
    chrome.click(*box)
    assert focus(chrome)[0] == cell and focus(chrome)[1] == 2
    set_caret(chrome, cell, 0, 4)
    chrome.js("editor.compositionStart(); editor.compositionUpdate('한')")
    line = chrome.js("""(() => { const l = document.querySelector('svg.overlay line.composing');
      return ['x1', 'y1', 'x2', 'y2'].map(k => +l.getAttribute(k)); })()""")
    assert line[0] == line[2] and line[3] > line[1]  # down the side of the column
    chrome.js("editor.compositionEnd('한')")
    assert page.texts(cell)[0] == "가나다라한"


# -- the commands and dialogs ------------------------------------------------------


@FORMATS
def test_the_menu_command_turns_a_cell_in_one_undo_step(server, chrome, tmp_path, hwp):
    path = tmp_path / name(hwp)
    table_document(path, hwp, ("HORIZONTAL", "HORIZONTAL"))
    page = Page(chrome, server, path)
    cell = cells(chrome)[0]["list"]
    set_caret(chrome, cell, 0, 0)
    assert chrome.js("editor.textDirection()") == ""
    chrome.js("(async () => { const C = await import('/js/commands.js'); C.registry.run('format.textdir.verticalall'); })()")
    assert chrome.js("editor.textDirection()") == "VERTICALALL"
    assert lines(chrome, cell)[0]["vert"] == "VERTICALALL" and lines(chrome, cells(chrome)[1]["list"])[0].get("vert") is None
    page.save()
    got = load(path.read_bytes()).export()
    assert [c.get("textDir") for c in table_of(got)["lists"]] == ["VERTICALALL", None]
    page.key("z", mod=True)
    assert lines(chrome, cell)[0].get("vert") is None
    page.save()
    assert [c.get("textDir") for c in table_of(load(path.read_bytes()).export())["lists"]] == [None, None]
    assert page.errors() == []


def test_the_cell_and_object_dialogs_set_the_direction(server, chrome, tmp_path):
    path = tmp_path / "d.hwpx"
    table_document(path, False, ("HORIZONTAL",))
    opened = open_doc(server, path)
    save(server, opened, with_shapes(opened, new_shape("textbox", "t", width=12000, height=9000), at=2))
    target = tmp_path / "dialogs.hwpx"
    target.write_bytes(path.read_bytes())
    page = Page(chrome, server, target)
    cell = cells(chrome)[0]["list"]
    set_caret(chrome, cell, 0, 0)
    chrome.js("editor.openTableProps(); const s = document.querySelector('#tp-cdir'); s.value = 'VERTICAL';")
    chrome.js("document.querySelector('#tp-dialog-ok, #tp-dialog button.primary').click()")
    assert lines(chrome, cell)[0]["vert"] == "VERTICAL"
    box = chrome.js("""(() => { for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items)
      if (it.kind === 'shape') return it.c; })()""")
    set_caret(chrome, f"{box}:0", 0, 0)
    assert chrome.js("editor.textDirection()") == ""
    chrome.js(f"""(async () => {{ const M = await import('/js/model.js'); const O = await import('/js/objects.js');
      const at = M.indexOf(editor.doc).ctrls.get('{box}');
      O.openObjectDialog(editor, M.paragraphsOf(editor.doc, at.list)[at.para].items[at.item]);
      document.querySelector('#od-textdir').value = 'VERTICALALL';
      document.querySelector('#object-dialog-ok').click(); }})()""")
    assert lines(chrome, f"{box}:0")[0]["vert"] == "VERTICALALL"
    page.save()
    shapes = shapes_of(load(target.read_bytes()).export())
    assert shapes[0]["lists"][0]["textDir"] == "VERTICALALL"
    assert page.errors() == []


def body_lines(chrome, list_id: str = "s0") -> list[dict]:
    return chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const all = L.indexLines(editor.layout).all.filter(r => r.list === '{list_id}');
      return all.map(r => ({{pi: r.pi, page: r.pageIndex, x: r.x, y: r.y, bh: r.bh, thick: r.cx1 - r.cx0, vert: r.vert && r.vert.mode}}));
    }})()""")


def page_body(chrome) -> dict:
    return chrome.js("({...editor.layout.pages[0].g.body, width: editor.layout.pages[0].width})")


@FORMATS
def test_a_vertical_page_runs_from_the_right(server, chrome, tmp_path, hwp):
    path = tmp_path / name(hwp)
    doc = HwpxDocument()
    for text in ("가로로 시작한 첫 문단 ABC 12", "둘째 문단", "긴 문단 " * 60):
        doc.add_paragraph(text)
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]], width=14000, treat_as_char=False)
    doc.add_paragraph("각주가 있는 문단").add_footnote("각주 글")
    data = with_section_direction(doc.to_bytes(), "VERTICAL")
    path.write_bytes(hwpx_to_hwp(data) if hwp else data)
    Page(chrome, server, path)
    body = page_body(chrome)
    got = body_lines(chrome)
    assert got and all(r["vert"] == "VERTICAL" for r in got)
    first, second = got[0], got[1]
    assert abs(first["x"] + first["thick"] - (body["x"] + body["w"])) < 1500 and first["y"] >= body["y"] - 1
    assert second["x"] < first["x"] and second["y"] == first["y"]
    for r in got:
        assert r["x"] >= body["x"] - 1 and r["x"] + r["thick"] <= body["x"] + body["w"] + 1
        assert r["y"] >= body["y"] - 1 and r["y"] + r["bh"] <= body["y"] + body["h"] + 1
    # the table is upright in the flow, inside the page's text area
    boxes = cells(chrome)
    assert len(boxes) == 4 and len({round(c["y"]) for c in boxes}) == 2
    assert all(body["x"] - 1 <= c["x"] and c["x"] + c["w"] <= body["x"] + body["w"] + 1 for c in boxes)
    note = [r for r in chrome.js("""(async () => { const L = await import('/js/layout.js');
      return L.indexLines(editor.layout).all.filter(r => r.zone === 'footnote').map(r => ({x: r.x, vert: !!r.vert})); })()""")]
    assert note and note[0]["vert"] and note[0]["x"] < min(r["x"] for r in got)
    assert chrome.errors() == []


def test_a_page_is_turned_from_the_page_setup(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    doc = HwpxDocument()
    doc.add_paragraph("가나다라마바사")
    doc.add_paragraph("아자차카타파하")
    path.write_bytes(doc.to_bytes())
    page = Page(chrome, server, path)
    before = body_lines(chrome)
    chrome.js("""(async () => { const P = await import('/js/pagesetup.js'); P.openPageSetupDialog(editor);
      document.querySelector('#ps-textdir').value = 'VERTICALALL';
      document.querySelector('#page-dialog-ok').click(); })()""")
    after = body_lines(chrome)
    assert [r["vert"] for r in after] == ["VERTICALALL"] * 2 and after[1]["x"] < after[0]["x"]
    # the arrows follow what is seen: down is the next letter, left the next column
    at = "[editor.sel.focus.para, editor.sel.focus.off]"
    chrome.js("editor.setSel(editor.firstPos('s0'), editor.firstPos('s0')); editor.focus()")
    start = chrome.js(at)[1]  # (after the section and column definitions)
    page.key("ArrowDown")
    assert chrome.js(at) == [0, start + 1]
    page.key("ArrowLeft")
    assert chrome.js(at)[0] == 1
    page.key("ArrowRight")
    assert chrome.js(at)[0] == 0
    page.key("ArrowUp")
    assert chrome.js(at)[0] == 0
    chrome.js("editor.undo()")
    assert body_lines(chrome) == before
    assert chrome.errors() == []


def test_the_glyphs_of_vertical_punctuation(server, chrome, tmp_path):
    """What is drawn, as seen in the Hancom viewer; the text itself is not changed."""
    path = tmp_path / "v.hwpx"
    doc = HwpxDocument()
    doc.add_paragraph("머리")
    path.write_bytes(doc.to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const V = await import('/js/vertical.js');
      const up = m => [...'.,…→=_;"\\'/（）〜：；，．-–—ー~:()[]<>〈〉《》【】「」『』“”‘’'].filter(c => V.upright(c, m)).join('');
      return {glyphs: [...'.,“”‘’'].map(V.verticalGlyph).join(''), lying: up(V.VERTICAL), standing: up(V.VERTICAL_ALL)};
    })()""")
    assert got == {"glyphs": "。、『』「」", "lying": ".,（）〜：；，．", "standing": ".,…→=_;\"'/（）〜：；，．"}


def test_a_full_stop_takes_a_square_and_stays_a_full_stop(server, chrome, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False, ("VERTICAL",), text="3.14 “가”")
    Page(chrome, server, path)
    assert "。" in turned_back(chrome) and "." not in turned_back(chrome) + lying(chrome)
    assert "『" in lying(chrome) and "』" in lying(chrome)
    cell = cells(chrome)[0]["list"]
    width = chrome.js(f"""(async () => {{ const L = await import('/js/layout.js');
      const b = L.indexLines(editor.layout).byPara.get('{cell}#0')[0].line.boxes;
      return [b[1].w / b[1].size, b[0].w < b[0].size, b[5].w / b[5].size]; }})()""")
    assert width == [1, True, 1]
    assert "3.14 “가”" in chrome.js(f"""(async () => {{ const M = await import('/js/model.js');
      return M.paragraphsOf(editor.doc, '{cell}')[0].items.map(i => i.t || '').join(''); }})()""")


# -- the geometry of a vertical section, as measured in the Hancom viewer -------------------------------------------


def drawn(chrome) -> dict:
    """Page 1 in millimetres: the lines of each zone, the cells, the rules and the texts (page number, line numbers)."""
    return chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const mm = v => v * 25.4 / 7200;
      const flat = L.flatten(editor.layout.pages[0], editor.env);
      const page = (e, x, y) => (e.vert ? [mm(e.vert.X - y), mm(e.vert.Y + x)] : [mm(x), mm(y)]);
      const box = e => ({x: mm(e.x), y: mm(e.y), w: mm(e.w), h: mm(e.h)});
      return {
        size: [mm(editor.layout.pages[0].width), mm(editor.layout.pages[0].height)],
        lines: flat.filter(e => e.k === 'line').map(e => ({zone: e.zone, vert: !!e.vert, x: mm(e.x), y: mm(e.y),
          right: mm(e.cx1), bottom: e.vert ? mm(e.y + e.bh) : mm(e.y + e.line.height), end: e.line.end - e.line.start,
          // the characters of a vertical line: from, to (down the page)
          glyphs: e.vert ? e.line.boxes.filter(b => b.type === 'ch' && b.ch.trim()).map(b => [mm(e.vert.Y + e.vert.x + b.x), mm(e.vert.Y + e.vert.x + b.x + b.w)]) : []})),
        cells: flat.filter(e => e.k === 'cell').map(box),
        rules: flat.filter(e => e.k === 'rule').map(e => ({a: page(e, e.x, e.y), b: page(e, e.x + e.w, e.y)})),
        texts: flat.filter(e => e.k === 'text').map(e => ({text: e.text, at: page(e, e.x, e.y), turned: !!e.vert, no: !!e.lineNo})),
      };
    })()""")


def about(got: float, want: float, within: float = 1.0) -> bool:
    return abs(got - want) <= within


def show_geometry(server, chrome, tmp_path, **kw) -> dict:
    path = tmp_path / "g.hwpx"
    path.write_bytes(geometry_document(**kw))
    Page(chrome, server, path)
    got = drawn(chrome)
    assert chrome.errors() == []
    assert about(got["size"][0], 200) and about(got["size"][1], 110)  # the paper keeps its shape
    return got


def zone(got: dict, name: str) -> list[dict]:
    return [r for r in got["lines"] if r["zone"] == name]


def test_the_margins_turn_with_the_text(server, chrome, tmp_path):
    got = show_geometry(server, chrome, tmp_path)
    body = [r for r in zone(got, "body") if r["vert"]]
    # first column 15 mm from the right edge; from 20 + 6 mm below the top to 110 - 10 - 5
    assert about(body[0]["right"], 185) and about(body[0]["y"], 26)
    assert about(max(r["bottom"] for r in body), 95)
    header, footer = zone(got, "header")[0], zone(got, "footer")[0]
    assert not header["vert"] and about(header["x"], 12) and about(header["y"], 20)
    assert not footer["vert"] and about(footer["x"], 12) and 95 - 1 <= footer["y"] <= 100
    number = next(t for t in got["texts"] if "1" in t["text"])
    assert not number["turned"] and about(number["at"][0], (12 + 185) / 2) and 95 < number["at"][1] <= 101
    # the footnote at the left end of the body: a vertical separator of 5 cm from the body's top, the text left of it
    rule, note = got["rules"][0], zone(got, "footnote")[0]
    assert about(rule["a"][0], rule["b"][0], 0.1) and about(rule["a"][1], 26) and about(rule["b"][1], 76)
    assert about(rule["a"][0], 17.1, 1.2) and about(note["x"], 12) and note["right"] < rule["a"][0]
    assert len({round(c["x"]) for c in got["cells"]}) == 2 and about(min(c["y"] for c in got["cells"]), 26)


def test_header_and_footer_turn_when_the_section_asks_for_it(server, chrome, tmp_path):
    got = show_geometry(server, chrome, tmp_path, head=True)
    header, footer = zone(got, "header")[0], zone(got, "footer")[0]
    assert header["vert"] and about(header["right"], 185) and about(header["y"], 20)
    assert footer["vert"] and about(footer["y"], 20) and footer["right"] <= 17 + 1
    body = [r for r in zone(got, "body") if r["vert"]]
    assert about(body[0]["right"], 179) and about(body[0]["y"], 20) and about(max(r["bottom"] for r in body), 100)
    number = next(t for t in got["texts"] if "1" in t["text"])
    assert number["turned"] and about(number["at"][0], 13, 1.5) and about(number["at"][1], 60)


def test_columns_lie_below_each_other_and_keep_their_footnotes(server, chrome, tmp_path):
    got = show_geometry(server, chrome, tmp_path, columns=True)
    body = [r for r in zone(got, "body") if r["vert"]]
    top = [r for r in body if r["y"] < 50]
    low = [r for r in body if r["y"] > 50]
    assert about(top[0]["right"], 185) and about(low[0]["y"], (26 + 95 + 8) / 2)
    assert about(max(r["bottom"] for r in top), (26 + 95 - 8) / 2)
    # the separator runs down the whole first column; only that column is shorter
    rule = got["rules"][0]
    assert about(rule["a"][1], 26) and about(rule["b"][1], (26 + 95 - 8) / 2)
    assert min(r["x"] for r in top) > rule["a"][0] > min(r["x"] for r in low)


def test_floating_objects_are_placed_in_the_turned_frame(server, chrome, tmp_path):
    got = show_geometry(server, chrome, tmp_path, kind="float")
    paper, para = sorted(got["cells"], key=lambda c: -c["y"])
    # 30 mm wide tables, upright: right edge and top are where the offsets say
    assert about(paper["w"], 30) and about(paper["x"] + paper["w"], 200 - 40) and about(paper["y"], 60)
    assert about(para["x"] + para["w"], 163.7) and about(para["y"], 26 + 15)
    # SQUARE: columns are cut above and below the object
    cut = [r for r in zone(got, "body") if r["vert"] and paper["x"] < r["x"] < paper["x"] + paper["w"] - 4]
    spans = [g for r in cut for g in r["glyphs"]]
    assert all(b <= paper["y"] + 0.5 or a >= paper["y"] + paper["h"] - 0.5 for a, b in spans)
    assert any(b <= paper["y"] + 0.5 for _, b in spans) and any(a >= paper["y"] + paper["h"] - 0.5 for a, _ in spans)


def test_line_numbers_stand_at_the_top_of_the_lines(server, chrome, tmp_path):
    got = show_geometry(server, chrome, tmp_path, numbers=True)
    numbers = [t for t in got["texts"] if t["no"]]
    assert [t["text"] for t in numbers[:3]] == ["1", "2", "3"]
    assert all(t["turned"] and about(t["at"][1], 26 - 3) for t in numbers)  # the end of the digits, 3 mm above the text
    table = next(c for c in got["cells"])
    middle = (min(c["x"] for c in got["cells"]) + max(c["x"] + c["w"] for c in got["cells"])) / 2
    assert table and any(about(t["at"][0], middle, 2) for t in numbers)


def test_a_table_stands_in_the_flow(server, chrome, tmp_path):
    got = show_geometry(server, chrome, tmp_path, kind="table")
    left = min(c["x"] for c in got["cells"])
    right = max(c["x"] + c["w"] for c in got["cells"])
    assert about(right - left, 40) and about(min(c["y"] for c in got["cells"]), 26)
    body = [r for r in zone(got, "body") if r["glyphs"]]
    assert not any(left - 2 < r["x"] < right - 2 for r in body) and any(r["right"] <= left + 1.5 for r in body)


def test_the_page_setup_turns_header_and_footer(server, chrome, tmp_path):
    path = tmp_path / "g.hwpx"
    path.write_bytes(geometry_document())
    page = Page(chrome, server, path)
    chrome.js("""(async () => { const P = await import('/js/pagesetup.js'); P.openPageSetupDialog(editor);
      document.querySelector('#ps-texthead').click(); document.querySelector('#page-dialog-ok').click(); })()""")
    assert zone(drawn(chrome), "header")[0]["vert"]
    page.save()
    assert b'textVerticalWidthHead="1"' in zipfile.ZipFile(path).read("Contents/section0.xml")
    chrome.js("editor.undo()")
    assert not zone(drawn(chrome), "header")[0]["vert"]


def test_saving_a_vertical_section_as_hwp_says_that_the_viewer_shows_it_horizontally(server, chrome, tmp_path):
    path = tmp_path / "g.hwp"
    path.write_bytes(hwpx_to_hwp(geometry_document(), warnings=(said := [])))
    assert any("구역 세로쓰기" in w for w in said)
    doc = open_doc(server, path)
    assert any("구역 세로쓰기" in w for w in save(server, doc, doc["model"])["warnings"])
