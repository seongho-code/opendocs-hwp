"""Layout fidelity in the browser editor: stored line breaks and page breaks of
unedited paragraphs, re-flow after an edit, and multi-column sections.

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import threading

import pytest

from cdp import Chrome, CDPError, find_chrome
from layout_helpers import hwp_with_lines, hwpx_with_columns, hwpx_with_lines
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page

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


LONG = "가나다라마바사아자차카타파하"  # 14 characters: one line when measured


def stored_document(path, fmt: str):
    """Three paragraphs; the first has 3 stored lines (breaks after 5 and 9 characters), the
    third starts again at vpos 0 (한글 began a second page there)."""
    doc = HwpxDocument()
    doc.add_paragraph(LONG)
    doc.add_paragraph("둘째 문단")
    doc.add_paragraph("셋째 문단")
    # secd + cold take 16 text positions in the first paragraph
    segs = [[(0, 0), (16 + 5, 1600), (16 + 9, 3200)], [(0, 4800)], [(0, 0)]]
    if fmt == "hwpx":
        path.write_bytes(hwpx_with_lines(doc.to_bytes(), segs))
    else:
        path.write_bytes(hwp_with_lines(doc.to_hwp_bytes(), segs))
    return path


def breaks(chrome, list_id="s0", para=0):
    return chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      return L.indexLines(editor.layout).byPara.get('{list_id}#{para}').map(r => r.line.start);
    }})()""")


@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_unedited_paragraph_breaks_where_the_file_says(server, chrome, tmp_path, fmt):
    path = stored_document(tmp_path / f"stored.{fmt}", fmt)
    page = Page(chrome, server, path)
    # model offsets: secd 0, cold 1, then the text; breaks after 5 and 9 characters
    assert breaks(chrome) == [0, 7, 11]
    # the stored vpos of the third paragraph goes back to 0: a second page
    assert chrome.js("editor.layout.pages.length") == 2
    assert chrome.js("editor.layout.pages[1].items.some(e => e.k === 'line' && e.pi === 2)") is True

    # typing into it re-flows it with the measuring layout (the paragraph is a new object without lines)
    chrome.js("(() => { const e = {list: 's0', para: 0, off: 16}; editor.setSel(e, e); })()")
    chrome.type("!")
    assert page.texts()[0] == LONG + "!"
    assert breaks(chrome) == [0]
    # the paragraphs after the edit follow the text flow instead of the stored page break
    assert chrome.js("editor.layout.pages.length") == 1
    # undo brings the stored layout back
    page.key("z", mod=True)
    assert page.texts()[0] == LONG
    assert breaks(chrome) == [0, 7, 11]
    assert chrome.js("editor.layout.pages.length") == 2

    # caret moves down through the stored lines and a click lands in the right line
    chrome.js("editor.setSel({list: 's0', para: 0, off: 3}, {list: 's0', para: 0, off: 3})")
    page.key("ArrowDown")
    assert chrome.js("[editor.sel.focus.para, editor.sel.focus.off >= 7 && editor.sel.focus.off <= 11]") == [0, True]
    page.key("ArrowDown")
    page.key("ArrowDown")
    assert chrome.js("editor.sel.focus.para") == 1
    x, y = page.line_point("s0", 0)
    page.click(x, y)
    assert chrome.js("editor.sel.focus.para") == 0 and chrome.js("editor.sel.focus.off") <= 7

    # saving writes the edit; the other paragraphs keep their stored layout
    page.click(*page.line_point("s0", 1))
    page.key("End")
    chrome.type("?")
    page.save()
    data = path.read_bytes()
    assert (validate_hwpx(data) if fmt == "hwpx" else validate_hwp(data)) == []
    text = HwpxFile.open(path).text if fmt == "hwpx" else None
    if text is not None:
        assert "둘째 문단?" in text
    from opendocs_hwp.app.server import load
    saved = load(data).export()["sections"][0]["paragraphs"]
    assert [l["start"] for l in saved[0]["lines"]] == [0, 7, 11]
    assert page.errors() == []


def columns_document(path, *, count=2, rows=70, fmt="hwpx"):
    doc = HwpxDocument()
    for k in range(rows):
        doc.add_paragraph(f"줄 {k}")
    data = hwpx_with_columns(doc.to_bytes(), count, 2000)
    if fmt == "hwp":
        from opendocs_hwp.hwp5.writer import hwpx_to_hwp
        data = hwpx_to_hwp(data)
    path.write_bytes(data)
    return path


@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_two_columns(server, chrome, tmp_path, fmt):
    path = columns_document(tmp_path / f"cols.{fmt}", fmt=fmt)
    page = Page(chrome, server, path)
    info = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const recs = L.indexLines(editor.layout).all.filter(r => r.zone === 'body');
      const xs = [...new Set(recs.map(r => Math.round(r.x)))].sort((a, b) => a - b);
      const col2 = recs.filter(r => Math.round(r.x) === xs[1]);
      const seps = editor.layout.pages[0].flat.filter(e => e.k === 'colsep');
      return {pages: editor.layout.pages.length, xs, col1: recs.filter(r => Math.round(r.x) === xs[0]).length,
              col2: col2.length, firstCol2: col2[0].pi, seps: seps.map(s => ({xs: s.xs, y0: s.y0, y1: s.y1})),
              widths: [...new Set(recs.map(r => Math.round(r.cx1 - r.cx0)))]};
    })()""")
    assert info["pages"] == 1
    assert len(info["xs"]) == 2 and info["xs"][0] == 8504 and info["xs"][1] == 8504 + 20260 + 2000
    assert info["widths"] == [20260]
    assert info["col1"] + info["col2"] == 70 and info["col2"] > 0 and info["col1"] > 30
    assert info["firstCol2"] == info["col1"]
    assert len(info["seps"]) == 1 and info["seps"][0]["xs"] == [8504 + 20260 + 1000]
    assert info["seps"][0]["y1"] > info["seps"][0]["y0"]
    chrome.wait("!!document.querySelector('.page svg.content')?.innerHTML.includes('<line')")  # drawn on the next frame

    last1, first2 = info["col1"] - 1, info["col1"]
    # arrow down at the end of the first column continues at the top of the second
    chrome.js(f"editor.setSel({{list: 's0', para: {last1}, off: 4}}, {{list: 's0', para: {last1}, off: 4}})")
    page.key("ArrowDown")
    assert chrome.js("editor.sel.focus.para") == first2
    page.key("ArrowUp")
    assert chrome.js("editor.sel.focus.para") == last1
    # hit testing in the second column
    x, y = page.line_point("s0", first2 + 3)
    page.click(x, y)
    assert chrome.js("editor.sel.focus.para") == first2 + 3
    chrome.type("X")
    assert page.texts()[first2 + 3].endswith("X") or "X" in page.texts()[first2 + 3]
    page.save()
    data = path.read_bytes()
    assert (validate_hwpx(data) if fmt == "hwpx" else validate_hwp(data)) == []
    assert page.errors() == []


def test_stored_positions_decide_where_columns_break(server, chrome, tmp_path):
    """The stored vpos goes back to 0 after 30 lines: 한글 started the second column there
    (measuring alone would fill 41 lines first); an edit before it drops that rule."""
    doc = HwpxDocument()
    for k in range(70):
        doc.add_paragraph(f"줄 {k}")
    data = hwpx_with_columns(doc.to_bytes(), 2, 2000)
    segs = [[(0, (k % 30) * 1600)] for k in range(70)]
    path = tmp_path / "stored_cols.hwpx"
    path.write_bytes(hwpx_with_lines(data, segs, width=20260))
    page = Page(chrome, server, path)

    def column_of(para):
        return chrome.js(f"""(async () => {{
          const L = await import('/js/layout.js');
          const r = L.indexLines(editor.layout).byPara.get('s0#{para}')[0];
          return [Math.round(r.x), Math.round(r.y)];
        }})()""")

    assert column_of(29)[0] == 8504 and column_of(30)[0] == 8504 + 22260
    assert column_of(30)[1] == column_of(0)[1]  # the second column starts level with the first
    assert column_of(60)[0] == 8504  # a third run of 30 lines goes back to a new page, first column
    assert chrome.js("editor.layout.pages.length") == 2
    page.click(*page.line_point("s0", 3))
    page.key("End")
    chrome.type("!")
    # after the edit the lines flow by measure: the first column holds more than 30 lines
    assert column_of(35)[0] == 8504
    assert chrome.js("editor.layout.pages.length") == 1
    page.save()
    assert validate_hwpx(path.read_bytes()) == []
    assert page.errors() == []


def object_and_indent_document(path):
    """A line above, a 글자처럼 취급 table alone in its paragraph, and a paragraph with a first-line indent, with
    the line segments 한글 writes for them: the table line's baseline is 0.85 of its height (the table is drawn
    from the line's top), and the indented paragraph's segments span the whole width (the indent is inside)."""
    import re

    from helpers import read_part, rebuild_zip

    doc = HwpxDocument()
    doc.add_paragraph("위 문단")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]], treat_as_char=True)
    doc.add_paragraph(LONG * 4, indent=2000)
    data = doc.to_bytes()
    xml = read_part(data, "Contents/section0.xml").decode()
    tbl = re.search(r'<hp:tbl .*?<hp:sz width="\d+" widthRelTo="\w+" height="(\d+)".*?<hp:outMargin left="\d+" '
                    r'right="\d+" top="(\d+)" bottom="(\d+)"', xml, re.S)
    height = int(tbl.group(1)) + int(tbl.group(2)) + int(tbl.group(3))

    def seg(t, v, h):
        return (f'<hp:lineseg textpos="{t}" vertpos="{v}" vertsize="{h}" textheight="{h}" baseline="{int(h * 0.85)}" '
                f'spacing="600" horzpos="0" horzsize="42520" flags="393216"/>')

    segs = [[seg(0, 0, 1000)], [seg(0, 1600, height)], [seg(0, 2200 + height, 1000), seg(20, 3800 + height, 1000),
                                                         seg(41, 5400 + height, 1000)]]
    out, depth, k, pos = [], 0, 0, 0
    for m in re.finditer(r"<hp:p[ >]|</hp:p>", xml):
        if m.group().startswith("</"):
            depth -= 1
            if depth == 0:
                out.append(xml[pos:m.start()] + f"<hp:linesegarray>{''.join(segs[k])}</hp:linesegarray>")
                pos = m.start()
                k += 1
        else:
            depth += 1
    out.append(xml[pos:])
    path.write_bytes(rebuild_zip(data, replace={"Contents/section0.xml": "".join(out).encode()}))
    return path, int(tbl.group(2))


def test_inline_table_and_indented_stored_lines(server, chrome, tmp_path):
    path, margin_top = object_and_indent_document(tmp_path / "objects.hwpx")
    Page(chrome, server, path)
    got = chrome.js("""(() => {
      const pg = editor.layout.pages[0];
      const line = pg.flat.find(e => e.k === 'line' && e.pi === 1 && !e.depth);
      const table = pg.flat.find(e => e.k === 'cell');
      const ind = pg.flat.find(e => e.k === 'line' && e.pi === 2 && e.li === 0 && !e.depth);
      return [line.y, table.y, ind.L.stored, ind.line.boxes[0].x, ind.L.lines.map(l => l.start)];
    })()""")
    line_y, table_y, stored, first_x, starts = got
    # the table starts at its line's top (plus its outer margin), not 15% of its height above it
    assert abs(table_y - (line_y + margin_top)) < 2
    # the stored segments that leave the indent inside are used, with the indent applied
    assert stored is True
    assert abs(first_x - 2000) < 1
    assert starts == [0, 20, 41]


def test_symbol_font_codes_are_shown_as_symbols(server, chrome, tmp_path):
    # U+F0FE (Wingdings ☑) as 한글 shows it; other private-use codes and ordinary text are left alone
    path = tmp_path / "plain.hwpx"
    path.write_bytes(HwpxDocument().to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const F = await import('/js/fonts.js');
      return [F.shownChar('\\uf0fe'), F.shownChar('\\uf06e'), F.shownChar('\\uf0b7'), F.shownChar('\\uf001'),
              F.shownChar('가'), F.shownText('선택\\uf0fe 확인')];
    })()""")
    assert got == ["☑", "■", "•", "", "가", "선택☑ 확인"]


def heavy_title_boxes(chrome, edited: bool):
    """Layout of the first paragraph with a 120 pt heavy face and 자간 -10%, stored lines or reflowed."""
    return chrome.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const M = await import('/js/model.js');
      const doc = editor.doc;
      const base = doc.charShapes[0];
      const id = doc.charShapes.length;
      doc.charShapes.push({{...base, id, size: 12000, bold: true, faces: Array(7).fill('HY견고딕'),
                            spacing: Array(7).fill(-10), ratio: Array(7).fill(100)}});
      const p0 = doc.sections[0].paragraphs[0];  // (a copy: a paragraph's layout is cached by the object)
      const p = {{...p0, items: p0.items.map(it => ('t' in it ? {{...it, cs: id}} : it))}};
      if (!{str(edited).lower()}) p.lineSig = M.paraSig(p);
      const env = L.makeEnv(doc);
      const r = L.layoutParagraph(p, 42520, env);
      return r.lines.map(line => ({{stored: !!line.stored, avail: line.avail, x0: line.x0,
        right: Math.max(...line.boxes.filter(b => b.type === 'ch').map(b => b.x + b.w)) - line.x0,
        sq: Math.min(...line.boxes.filter(b => b.type === 'ch').map(b => b.sq || 1))}}));
    }})()""")


def test_stored_line_is_squeezed_into_its_width(server, chrome, tmp_path):
    """A heavy title (wide substitute font, negative 자간) of an unedited paragraph is compressed to the stored
    line width, with the glyphs scaled; an edited paragraph is not compressed but breaks normally."""
    path = stored_document(tmp_path / "heavy.hwpx", "hwpx")
    Page(chrome, server, path)
    stored = heavy_title_boxes(chrome, edited=False)
    assert [l["stored"] for l in stored] == [True, True, True]
    assert all(l["right"] <= l["avail"] + 1 for l in stored)
    assert any(l["sq"] < 1 for l in stored) and all(l["sq"] >= 0.6 for l in stored)
    Page(chrome, server, path)
    free = heavy_title_boxes(chrome, edited=True)
    assert all(not l["stored"] and l["sq"] == 1 for l in free)


def test_cell_ignores_the_after_spacing_of_its_last_paragraph(server, chrome, tmp_path):
    """[관찰] 한글 sizes a cell and centres its text without the 문단 아래 간격 of the last paragraph: a one-line cell
    with 10 pt after-spacing stays centred, and a two-line one keeps the row height the file stores."""
    path = tmp_path / "cell.hwpx"
    doc = HwpxDocument()
    doc.add_table(1, 2, data=[["가", "나"]])
    path.write_bytes(doc.to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const doc = editor.doc;
      const base = doc.paraShapes[doc.sections[0].paragraphs[0].ps];
      const id = doc.paraShapes.length;
      doc.paraShapes.push({...base, id, after: 1000, before: 0});
      const tbl = doc.sections[0].paragraphs.flatMap(p => p.items).find(it => it.kind === 'table');
      const lists = tbl.lists.map((c, k) => ({...c, vAlign: 'CENTER', height: 3000,
        paragraphs: c.paragraphs.map(p => ({...p, ps: id, lines: undefined, lineSig: undefined}))}));
      const env = L.makeEnv(doc);
      const T = L.layoutTable({...tbl, lists}, env);
      const pc = T.cells[0];
      return {rowH: T.yb[1] - T.yb[0], dy: pc.dy, m: pc.m, inner: pc.content.inner, height: pc.content.height};
    })()""")
    assert got["height"] - got["inner"] == 1000
    assert got["rowH"] == 3000
    free = 3000 - got["m"][2] - got["m"][3] - got["inner"]
    assert abs(got["dy"] - (got["m"][2] + free / 2)) < 0.5


def test_substituted_ks_fonts_have_an_em_wide_dot_and_a_half_em_space(server, chrome, tmp_path):
    """[관찰] In HY/휴먼 fonts the middle dot is em wide and the space half an em; a substitute keeps those widths."""
    path = tmp_path / "plain.hwpx"
    path.write_bytes(HwpxDocument().to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const F = await import('/js/fonts.js');
      const L = await import('/js/layout.js');
      if (F.isInstalled('HY견고딕')) return null;
      const doc = editor.doc;
      const shape = {...doc.charShapes[0], size: 1000, faces: Array(7).fill('HY견고딕'), spacing: Array(7).fill(0),
                     ratio: Array(7).fill(100), relSize: Array(7).fill(100)};
      return [F.ksWidth('HY견고딕', '·'), F.ksWidth('휴먼고딕', ' '), F.ksWidth('맑은 고딕', '·'), F.ksWidth('HY견고딕', '가'),
              L.textWidth('·', shape), L.textWidth(' ', shape)];
    })()""")
    if got is None:
        pytest.skip("HY견고딕 is installed: its own widths are used")
    assert got == [1, 0.5, None, 1, 1000, 500]  # a syllable fills its em cell too


def test_substituted_fixed_pitch_ks_faces_have_half_em_ascii_and_em_wide_quotes(server, chrome, tmp_path):
    """[관찰] 굴림체 lays out ASCII in half-em cells and ‘ ’ in full cells (the quote against the word); 굴림 keeps
    proportional Latin but em-wide KS symbols."""
    path = tmp_path / "plain.hwpx"
    path.write_bytes(HwpxDocument().to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const F = await import('/js/fonts.js');
      const L = await import('/js/layout.js');
      if (F.isInstalled('굴림체') || F.isInstalled('GulimChe') || F.isInstalled('굴림') || F.isInstalled('Gulim')) return null;
      const shape = {...editor.doc.charShapes[0], size: 1000, faces: Array(7).fill('굴림체'), spacing: Array(7).fill(0),
                     ratio: Array(7).fill(100), relSize: Array(7).fill(100)};
      return [F.ksWidth('굴림체', '2'), F.ksWidth('굴림체', 'W'), F.ksWidth('굴림', '2'), F.ksWidth('굴림', '‘'),
              F.ksWidth('굴림체', '※'), F.ksWidth('맑은 고딕', '‘'), F.ksAlign('‘'), F.ksAlign('’'), F.ksAlign('※'),
              L.textWidth('1234.5.6', shape), L.textWidth('‘가’', shape)];
    })()""")
    if got is None:
        pytest.skip("굴림 is installed: its own widths are used")
    assert got == [0.5, 0.5, None, 1, 1, None, 1, -1, 0, 4000, 3000]


def test_missing_malgun_gothic_lays_hangul_in_em_cells_and_serif_faces_take_narrow_punctuation(server, chrome, tmp_path):
    """[관찰] 한글's previews: 맑은 고딕 syllables are a full em (the stretched look-alike reached 0.969), and the
    punctuation of a proportional serif face such as 함초롬바탕 is narrow where AppleMyungjo draws it a full em."""
    path = tmp_path / "plain.hwpx"
    path.write_bytes(HwpxDocument().to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const F = await import('/js/fonts.js');
      const L = await import('/js/layout.js');
      if (['맑은 고딕', 'Malgun Gothic', '함초롬바탕', 'HCR Batang'].some(n => F.isInstalled(n))) return null;
      await document.fonts.ready;
      const shape = face => ({...editor.doc.charShapes[0], size: 1000, faces: Array(7).fill(face), spacing: Array(7).fill(0),
                              ratio: Array(7).fill(100), relSize: Array(7).fill(100), bold: false, italic: false});
      const order = face => { const s = F.fontStack(face); const p = s.indexOf('odh-punct-serif'); return p < 0 ? 0 : p < s.indexOf('AppleMyungjo') ? 1 : -1; };
      return [F.ksWidth('맑은 고딕', '가'), F.ksWidth('맑은 고딕', '漢'), F.ksWidth('맑은 고딕', 'a'), F.ksWidth('맑은 고딕', ' '),
              L.textWidth('가나다', shape('맑은 고딕')), order('함초롬바탕'), order('휴먼명조'), order('맑은 고딕'),
              L.textWidth('(•).', shape('함초롬바탕')) < 1500];
    })()""")
    if got is None:
        pytest.skip("맑은 고딕 or 함초롬바탕 is installed: its own widths are used")
    assert got == [1, 1, None, None, 3000, 1, 0, 0, True]


def test_missing_hcr_faces_take_their_own_widths(server, chrome, tmp_path):
    """함초롬바탕/함초롬돋움 lay out with the fonts' own advances (hangul 0.97 em, hanja 1 em, narrow punctuation);
    [관찰] U+2024 in a KS face is the full-em middle dot."""
    path = tmp_path / "plain.hwpx"
    path.write_bytes(HwpxDocument().to_bytes())
    Page(chrome, server, path)
    got = chrome.js("""(async () => {
      const F = await import('/js/fonts.js');
      const L = await import('/js/layout.js');
      if (['함초롬바탕', 'HCR Batang', '함초롬돋움', 'HCR Dotum', '휴먼명조', 'HYMyeongJo'].some(n => F.isInstalled(n))) return null;
      const shape = (face, ratio) => ({...editor.doc.charShapes[0], size: 1000, faces: Array(7).fill(face), spacing: Array(7).fill(0),
                                       ratio: Array(7).fill(ratio), relSize: Array(7).fill(100), bold: false, italic: false, useFontSpace: false});
      return [F.ksWidth('함초롬바탕', '가'), F.ksWidth('함초롬바탕', '漢'), F.ksWidth('함초롬바탕', 'a'), F.ksWidth('함초롬돋움', '.'),
              F.ksWidth('함초롬바탕', '①'), F.ksWidth('함초롬바탕', '「'), F.ksWidth('함초롬바탕', ' '),
              F.ksWidth('휴먼명조', '\u2024'), F.shownChar('\u2024', '휴먼명조'), F.shownChar('\u2024', '함초롬바탕'),
              Math.round(L.textWidth('가 가', shape('함초롬바탕', 50))), Math.round(L.textWidth('가 가', shape('함초롬바탕', 100)))];
    })()""")
    if got is None:
        pytest.skip("a 함초롬 face or 휴먼명조 is installed: its own widths are used")
    assert got == [0.97, 1, 0.569, 0.27, 0.97, 0.5, None, 1, "·", "\u2024", 1220, 2440]


SPACE_JS = """(async () => {
  const F = await import('/js/fonts.js');
  const R = await import('/js/render.js');
  const doc = editor.doc;
  const face = %(face)s;
  const p0 = doc.sections[0].paragraphs[0];  // (a copy: a paragraph's layout is cached by the object)
  const id = doc.charShapes.length;
  doc.charShapes.push({...doc.charShapes[p0.items.find(it => 't' in it).cs], id, size: 2000, bold: true, italic: false,
    faces: Array(7).fill(face), spacing: Array(7).fill(-14), ratio: Array(7).fill(100), relSize: Array(7).fill(100),
    useFontSpace: %(ufs)s});
  doc.sections[0].paragraphs[0] = {...p0, items: p0.items.map(it => ('t' in it ? {...it, cs: id} : it)), lines: undefined, lineSig: undefined};
  editor.layout = null;
  editor.update({scroll: false});
  const line = editor.layout.pages[0].items.find(e => e.k === 'line');
  const boxes = line.L.lines[line.li].boxes.filter(b => b.type === 'ch');
  const advance = k => boxes[k + 1].x - boxes[k].x;
  const svg = R.renderPage(editor.layout.pages[0], editor.env, {binUrl: ''});
  // the drawing puts each word in its own <text> whose x list is the glyph positions, divided by the run's horizontal
  // scale; the space advance is what is left between the last glyph of a word and the first of the next
  const words = [...svg.matchAll(/<text x="([^"]+)" y="[^"]*"(?: transform="scale\\(([0-9.]+) 1\\)")?[^>]*>(가+)<\\/text>/g)]
    .map(m => ({xs: m[1].split(' ').map(Number).map(v => v * (m[2] ? Number(m[2]) : 1)), t: m[3]}))
    .filter((w, i, all) => all.findIndex(o => o.t === w.t && o.xs[0] === w.xs[0]) === i);
  const gap = k => { const a = words[k].xs, b = words[k + 1].xs; return b[0] - a[a.length - 1] - (a[a.length - 1] - a[a.length - 2]); };
  return {text: boxes.map(b => b.ch).join(''), layout: advance(4), layout2: advance(7), words: words.map(w => w.t), draw: words.length >= 2 ? gap(0) : null, draw2: words.length >= 3 ? gap(1) : null,
          own: F.width100(face, true, false, ' ') / 100 * 2000 - 280, installed: F.isInstalled(face)};
})()"""


def space_page(chrome, server, tmp_path):
    path = tmp_path / "space.hwpx"
    doc = HwpxDocument()
    doc.add_paragraph("가가가가 가가 가가가")
    path.write_bytes(doc.to_bytes())
    Page(chrome, server, path)


def test_space_is_half_an_em_plus_jagan_when_the_font_space_is_off(server, chrome, tmp_path):
    """[관찰] 맑은 고딕 bold 20pt, 자간 -14 %, 글꼴에 어울리는 빈칸 off: the space advances 720 (0.5 em - 0.14 em), in the
    layout and in the drawing, whatever the substitute's own space glyph is. NBSP and the fixed-width space follow."""
    space_page(chrome, server, tmp_path)
    got = chrome.js(SPACE_JS % {"face": "'맑은 고딕'", "ufs": "false"})
    assert got["words"] == ["가가가가", "가가", "가가가"]
    assert got["draw2"] == pytest.approx(720, abs=0.3)
    assert got["text"] == "가가가가 가가 가가가"
    assert got["layout"] == pytest.approx(720, abs=0.01) and got["layout2"] == pytest.approx(720, abs=0.01)
    assert got["draw"] == pytest.approx(720, abs=0.3)
    widths = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const s = editor.doc.charShapes[editor.doc.charShapes.length - 1];
      return [' ', '\\u00a0', '\\u2007', '\\u00ad'].map(c => L.textWidth(c, s));
    })()""")
    assert widths == [720, 720, 720, 0]


def test_font_space_uses_the_installed_faces_own_width(server, chrome, tmp_path):
    """[추정] With 글꼴에 어울리는 빈칸 on, an installed face's own space width applies; a missing face keeps 0.5 em."""
    space_page(chrome, server, tmp_path)
    face = chrome.js("""(async () => {
      const F = await import('/js/fonts.js');
      return ['Helvetica', 'Arial', 'Menlo', 'Courier New', 'Times New Roman', 'Georgia'].find(f => F.isInstalled(f)) || null;
    })()""")
    if face is None:
        pytest.skip("no known installed face to measure")
    on = chrome.js(SPACE_JS % {"face": repr(face), "ufs": "true"})
    assert on["installed"] and on["layout"] == pytest.approx(on["own"], abs=0.01) and on["draw"] == pytest.approx(on["own"], abs=0.3)
    off = chrome.js(SPACE_JS % {"face": repr(face), "ufs": "false"})
    assert off["layout"] == pytest.approx(720, abs=0.01) and off["draw"] == pytest.approx(720, abs=0.3)
    missing = chrome.js(SPACE_JS % {"face": "'없는글꼴XYZ'", "ufs": "true"})
    assert missing["layout"] == pytest.approx(720, abs=0.01)
