"""Page breaks of 한글-saved forms the editor used to get wrong (observed numbers, synthetic documents):
a text line above a table of the same paragraph, empty lines past the body bottom, a paragraph of
only a wrapped table, tables cut inside a row, and a page that starts at the previous line's vpos.

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from cdp import Chrome, CDPError, find_chrome
from opendocs_hwp.app.server import EditorServer
from pagebreak_helpers import cell, document, seg, simple_table, table, text
from test_editor_e2e import Page

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

# a folder to keep the test documents in (to open them in 한글 by hand); unset = not kept
OUT = Path(os.environ["OPENDOCS_HWP_PAGEBREAK_OUT"]) if os.environ.get("OPENDOCS_HWP_PAGEBREAK_OUT") else None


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


def open_doc(chrome, server, tmp_path, data: bytes, name: str):
    path = tmp_path / name
    path.write_bytes(data)
    if OUT is not None and OUT.is_dir():
        (OUT / name).write_bytes(data)
    return Page(chrome, server, path)


def flow(chrome) -> dict:
    """pages: count; at[(pi, li)]: (page index, y from the body top) of every line; tables: the same per table entry."""
    return chrome.js("""(() => {
      const at = {}, tables = [];
      editor.layout.pages.forEach((pg, k) => {
        for (const e of pg.items) {
          if (e.k === 'line' && e.list === 's0') at[e.pi + ':' + e.li] = [k, Math.round(e.y - pg.g.body.y)];
          if (e.k === 'table' && e.list === 's0') tables.push([k, e.pi, Math.round(e.y - pg.g.body.y), e.r0, e.r1]);
        }
      });
      return { pages: editor.layout.pages.length, at, tables };
    })()""")


def line(vpos: int, height: int = 1000, spacing: int = 600, **kw) -> list[str]:
    return [seg(vpos, height, spacing=spacing, **kw)]


A4 = (59528, 84186)
M1 = dict(left=4251, right=4251, top=2834, bottom=2834, header=4252, footer=4252)


def test_text_line_stays_above_a_table_of_its_paragraph(server, chrome, tmp_path):
    body_h = A4[1] - 2834 * 2 - 4252 * 2
    tbl = simple_table(3, 11, 50237, 13380, vert_off=1592, margin=141)
    paras = [
        (text("첫"), line(0, 500, 300)),
        (text("앞 문단"), line(23289, 500, 300)),
        (text("제목") + tbl + text("비용"), [seg(24089, 1100, text_height=1100, baseline=935, spacing=660)]),
        (text("다음 문단"), line(39343, 800)),
    ]
    # more lines down the page: 한글's page is nearly full, so a pushed-down flow runs onto another page
    for k in range(1, 19):
        paras.append((text(f"줄{k}"), line(39343 + 1600 * k, 800)))
    paras.append((text("다음 쪽"), line(0, 800)))
    page = open_doc(chrome, server, tmp_path, document(A4, M1, paras), "pagebreak1-text-above-table.hwpx")
    f = flow(chrome)
    assert f["pages"] == 2
    assert f["at"]["2:0"] == [0, 24089]  # the line stays above the table
    assert f["tables"][0][:3] == [0, 2, 24089 + 141 + 1592]
    assert f["at"]["3:0"] == [0, 39343]  # the next paragraph starts after the table
    assert f["at"]["22:0"] == [1, 0]
    assert 39343 + 1600 * 18 + 800 < body_h
    page.c.js("1")


def test_empty_lines_past_the_body_bottom_stay(server, chrome, tmp_path):
    page_size = (59528, 84188)
    margins = dict(left=4251, right=4251, top=4251, bottom=2834, header=2834, footer=2834)
    body_h = 71435
    # the last paragraph of the document is empty and ends 913 past the body
    paras = [
        (text("쪽 첫줄"), line(0, 1000)),
        (text("본문 끝"), line(69060, 1400, 840)),
        ("", line(71300, 1048, 744)),
    ]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak2a-empty-last-line.hwpx")
    f = flow(chrome)
    assert f["pages"] == 1
    assert f["at"]["2:0"] == [0, 71300]
    assert 71300 + 1048 > body_h

    # in the middle: two empty paragraphs in a row, the second one's top already past the body (72848),
    # the next paragraph starts the next page; the stored pagination holds for the rest
    body_h = 72848
    margins = dict(left=4251, right=4251, top=3000, bottom=2834, header=2834, footer=2834)
    page_size = (59528, 3000 + 72848 + 2834)
    paras = [
        (text("쪽 첫줄"), line(0, 1000)),
        ("", line(70671, 1500, 900)),
        ("", line(73071, 1000, 600)),
        (text("둘째 쪽"), line(0, 1000)),
        (text("둘째 쪽 다음"), line(3000, 1000)),
        (text("셋째 쪽"), line(0, 1000)),
    ]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak2b-empty-lines-mid-document.hwpx")
    f = flow(chrome)
    assert f["pages"] == 3
    assert f["at"]["1:0"] == [0, 70671]
    assert f["at"]["2:0"] == [0, 73071]
    assert f["at"]["3:0"] == [1, 0]
    assert f["at"]["4:0"] == [1, 3000]  # the stored layout is not lost after it
    assert f["at"]["5:0"] == [2, 0]


def test_paragraph_of_only_a_wrapped_table_takes_the_tables_room(server, chrome, tmp_path):
    # form A: section start, the table paragraph has no line segments, the next one is stored at 5222 + 2 * 283
    page_size = (61228, 85890)
    margins = dict(left=6519, right=6519, top=6519, bottom=4819, header=3118, footer=3969)
    tbl = simple_table(1, 1, 47907, 5222, wrap="SQUARE", horz_rel="PARA", margin=283)
    paras = [(tbl, None), ("", line(5788, 1000))]
    for k in range(1, 40):
        paras.append((text(f"줄{k}"), line(5788 + 1500 * k, 1000)))
    paras.append((text("다음 쪽"), line(0, 1000)))
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak3a-wrapped-table-section-start.hwpx")
    f = flow(chrome)
    assert f["pages"] == 2
    assert f["tables"][0][:3] == [0, 0, 283]
    assert f["at"]["1:0"] == [0, 5788]
    assert f["at"]["2:0"] == [0, 5788 + 1500]
    assert f["at"]["41:0"] == [1, 0]

    # form B: mid-page; the paragraph before is at 5760 (height 1000, spacing 800), the next one at 62514
    page_size = (59528, 84188)
    margins = dict(left=4251, right=4251, top=4251, bottom=4251, header=2834, footer=0)
    tbl = simple_table(1, 1, 50698, 54386, wrap="SQUARE", horz_rel="PARA", margin=283)
    paras = [
        (text("첫"), line(0, 1000)),
        (text("앞"), line(5760, 1000, 800)),
        (tbl, None),
        (text("뒤"), line(62514, 1000)),
        (text("다음 쪽"), line(0, 1000)),
    ]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak3b-wrapped-table-mid-page.hwpx")
    f = flow(chrome)
    assert f["pages"] == 2
    assert f["at"]["3:0"][0] == 0 and abs(f["at"]["3:0"][1] - 62514) <= 2  # right below the table and its margins
    assert f["at"]["4:0"] == [1, 0]


def test_new_page_at_the_same_vpos(server, chrome, tmp_path):
    page_size = (61228, 85890)
    margins = dict(left=6519, right=6519, top=6519, bottom=4819, header=3118, footer=3969)
    big = simple_table(1, 1, 48188, 67288, inline=True)
    paras = [
        (big, line(0, 67288)),
        (text("둘째"), line(0, 1200)),
        (big, line(0, 67288)),
    ]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak5-same-vpos-new-page.hwpx")
    f = flow(chrome)
    assert f["pages"] == 3
    assert [f["at"][k][0] for k in ("0:0", "1:0", "2:0")] == [0, 1, 2]

    # a stored line without height does not start a page of its own
    paras = [(text("가"), line(0, 0, 0)), (text("나"), line(0, 1000))]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak5b-zero-height-line.hwpx")
    f = flow(chrome)
    assert f["pages"] == 1


def test_line_with_an_inline_table_stays_above_the_block_table_at_section_start(server, chrome, tmp_path):
    big = simple_table(15, 1, 49024, 64872, vert_off=3031, margin=0)
    label = simple_table(1, 1, 5176, 2131, inline=True, margin=141)
    first = big + label
    paras = [(first, [seg(0, 2413, text_height=2413, baseline=2050, spacing=0)]), (text("뒤"), line(64872 + 3031, 1000))]
    open_doc(chrome, server, tmp_path, document(A4, M1, paras), "pagebreak1b-inline-label-above-table.hwpx")
    f = flow(chrome)
    assert f["at"]["0:0"] == [0, 0]  # the line with the label box is at the top of the page
    assert f["tables"][0][:2] == [0, 0] and f["tables"][0][2] == 3031  # paraTop + vertOffset
    # the label box of the inline table is drawn in the line at the top of page 1
    top = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const pg = editor.layout.pages[0];
      return L.flatten(pg, editor.env).filter(e => e.k === 'cell' && Math.round(e.w) === 5176).map(e => Math.round(e.y - pg.g.body.y));
    })()""")
    assert top and top[0] <= 300, top


def lines_text(n: int) -> list[str]:
    return [f"줄{k}" for k in range(n)]


def cut_table() -> str:
    W = [10000, 10000, 10000, 10000, 8000]
    rows: list[list[str]] = [[cell(0, c, W[c], 2131) for c in range(5)]]
    rows.append([cell(1, 0, sum(W), 61601, rowspan=12, colspan=5, lines=lines_text(36))])
    rows.append([cell(13, 0, W[0], 65554, rowspan=16, lines=lines_text(38)),
                 *[cell(13, c, W[c], 22782, lines=lines_text(3)) for c in range(1, 5)]])
    per = [2851] * 14 + [42772 - 2851 * 14]
    for k, h in enumerate(per):
        rows.append([cell(14 + k, c, W[c], h) for c in range(1, 5)])
    rows.append([cell(29, c, W[c], 3495) for c in range(5)])
    return table(rows, sum(W), 71190, cols=5, vert_off=3767, page_break="CELL", row_count=30)


def test_table_with_cell_page_break_is_cut_inside_a_row(server, chrome, tmp_path):
    page_size = (59528, 76932 + 5668 + 4252 + 4252 + 4252)
    margins = dict(left=4251, right=4251, top=5668, bottom=4252, header=4252, footer=4252)
    paras = [(text("앞"), line(0, 1000)), (cut_table(), None), (text("뒤"), None)]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak4-cell-cut-inside-row.hwpx")
    f = flow(chrome)
    t = f["tables"]
    assert [p[0] for p in t] == [0, 1]
    first = chrome.js("editor.layout.pages[0].items.find(e => e.k === 'table')")
    second = chrome.js("editor.layout.pages[1].items.find(e => e.k === 'table')")
    # the first page takes rows 0-12 and a part of row 13; the rest goes on from the cut
    assert first["r0"] == 0 and first["r1"] == 14 and 63732 < first["t1"] < 63732 + 22782
    assert second["r0"] == 13 and second["t0"] == first["t1"] and second["r1"] == 30
    assert f["pages"] == 2
    # the next paragraph follows the rest of the table (not 69049 as when row 13 moves whole)
    assert abs(f["at"]["2:0"][1] - (132781 - first["t1"])) < 400
    # both parts have the cut cell's frame, and its lines are split between them
    parts = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      return editor.layout.pages.map(pg => {
        const out = L.flatten(pg, editor.env);
        const cut = out.filter(e => e.k === 'cell' && e.w === 10000 && e.h > 5000 && e.h < 62000);
        const texts = out.filter(e => e.k === 'line' && e.depth > 0).length;
        return { cut: cut.map(e => Math.round(e.h)), texts };
      });
    })()""")
    assert parts[0]["cut"] and parts[1]["cut"]
    assert parts[0]["texts"] > 0 and parts[1]["texts"] > 0


def test_header_rows_repeat_on_the_piece_after_a_cut(server, chrome, tmp_path):
    page_size = (59528, 30000 + 5668 + 4252 + 4252 + 4252)
    margins = dict(left=4251, right=4251, top=5668, bottom=4252, header=4252, footer=4252)
    W = [20000, 20000]
    rows = [[cell(0, 0, W[0], 2000), cell(0, 1, W[1], 2000)],
            [cell(1, 0, W[0], 60000, lines=lines_text(30)), cell(1, 1, W[1], 60000, lines=lines_text(10))]]
    rows[0] = [c.replace('header="0"', 'header="1"') for c in rows[0]]
    tbl = table(rows, 40000, 62000, cols=2, page_break="CELL", header_rows=1)
    open_doc(chrome, server, tmp_path, document(page_size, margins, [(tbl, None)]), "pagebreak4b-cell-cut-header-repeat.hwpx")
    f = flow(chrome)
    assert f["pages"] >= 3
    pieces = [(p[0], p[3]) for p in f["tables"]]
    assert pieces[0][1] == 0 and all(r == 1 for _, r in pieces[1:])
    reps = chrome.js("editor.layout.pages.map(pg => pg.items.filter(e => e.k === 'table').map(e => e.repeat))")
    assert reps[0] == [0] and all(r == [1] for r in reps[1:])


def test_block_table_first_then_text_line_stays_above_and_object_only_paragraph_adds_no_line(server, chrome, tmp_path):
    page_size = (59528, 84188)
    margins = dict(left=4251, right=4251, top=4251, bottom=4251, header=2834, footer=2834)
    t27 = simple_table(4, 1, 46696, 16940, vert_off=1585, margin=284, page_break="NONE")
    t30 = simple_table(6, 1, 46404, 22700, vert_off=120, margin=284, page_break="NONE")
    paras = [
        (text("앞"), line(0, 1000)),
        (text("P26"), line(12668, 1500, 900)),
        (t27 + text("가나 다라 마바사아자차카타파하"), [seg(15068, 1400, text_height=1400, spacing=420)]),
        (text("P28"), line(33875, 1400, 420)),
        (text("P29"), line(35695, 1400, 420)),
        (t30, None),
        (text("P31"), line(60903, 1400, 420)),
        (text("P32"), line(62723, 1400, 420)),
        (text("다음 쪽"), line(0, 1000)),
    ]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak1c-table-first-then-line.hwpx")
    f = flow(chrome)
    assert f["at"]["2:0"] == [0, 15068]
    assert abs(f["tables"][0][2] - (15068 + 1585 + 284)) <= 3
    assert abs(f["at"]["3:0"][1] - 33875) <= 3
    # the paragraph with only a table gets no line height of its own: the next paragraph is at the table bottom
    assert f["tables"][1][1] == 5 and abs(f["tables"][1][2] - (37515 + 120 + 284)) <= 3
    assert abs(f["at"]["4:0"][1] - 35695) <= 3
    assert abs(f["at"]["6:0"][1] - 60903) <= 3
    assert f["pages"] == 2


def test_page_that_starts_with_a_line_above_a_block_table(server, chrome, tmp_path):
    page_size = (59528, 84188)
    margins = dict(left=4251, right=4251, top=4252, bottom=4252, header=2836, footer=0)
    t24 = simple_table(4, 1, 46038, 7966, vert_off=2340, margin=141, page_break="TABLE")
    t27 = simple_table(4, 1, 46696, 16940, vert_off=1585, margin=284, page_break="NONE")
    paras = [(text("쪽 첫줄"), line(0, 1000))]
    for k in range(1, 20):
        paras.append((text(f"줄{k}"), line(3400 * k, 1000)))
    paras += [
        ("", line(70671, 1500, 900)),
        ("", line(73071, 1000, 600)),
        (t24 + text("가나다라마바사아자차카타파하가나다라"), [seg(0, 1600, text_height=1600, baseline=1360, spacing=960)]),
        (text("P25"), line(10588, 1000)),
        (text("P26"), line(12668, 1400, 420)),
        (t27 + text("가나 다라 마바사아자차카타파하"), [seg(15068, 1400, text_height=1400, spacing=420)]),
        (text("P28"), line(33875, 1400, 420)),
    ]
    open_doc(chrome, server, tmp_path, document(page_size, margins, paras), "pagebreak1d-page-starts-with-line-above-table.hwpx")
    f = flow(chrome)
    assert f["pages"] == 2
    assert f["at"]["20:0"] == [0, 70671] and f["at"]["21:0"] == [0, 73071]
    assert f["at"]["22:0"] == [1, 0]
    first = [t for t in f["tables"] if t[1] == 22][0]
    assert first[0] == 1 and first[2] == 2340 + 141
    assert f["at"]["23:0"] == [1, 10588]
    assert f["at"]["24:0"] == [1, 12668]
    assert f["at"]["25:0"] == [1, 15068]
    assert [t for t in f["tables"] if t[1] == 25][0][2] == 15068 + 1585 + 284
    assert abs(f["at"]["26:0"][1] - 33875) <= 3
