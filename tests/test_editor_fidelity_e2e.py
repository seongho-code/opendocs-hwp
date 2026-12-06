"""Display fidelity against what 한글 draws (round "fidelity2"): table 바깥 여백, hairlines and the page number
place. The numbers come from the preview images 한글 stores (tests/preview_compare.py).

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import re
import threading

import pytest

from cdp import Chrome, CDPError, find_chrome
from helpers import read_part, rebuild_zip
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer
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


PATCH = """const patch = fn => {
  const sec = editor.doc.sections[0];
  sec.paragraphs = sec.paragraphs.map(p => ({...p, items: p.items.map(it => ('t' in it) ? it : fn(it))}));
  editor.update();
};"""


def table_doc(path):
    doc = HwpxDocument()
    doc.add_table(1, 2, data=[["가", "나"]])
    path.write_bytes(doc.to_bytes())
    return path


def test_left_aligned_table_keeps_its_left_outer_margin(server, chrome, tmp_path):
    """[관찰] 한글-saved files: a left aligned table in the column starts 바깥 여백 왼쪽 right of the column edge
    (283 HWPUNIT = 3 px of the 724 px preview; reader_writer_SimpleTable.hwpx, inserting_image_cell.hwp)."""
    Page(chrome, server, table_doc(tmp_path / "t.hwpx"))
    got = chrome.js(PATCH + """;(async () => {
      patch(it => it.kind === 'table' ? {...it, inline: false, outMargin: [283, 283, 283, 283]} : it);
      const page = editor.layout.pages[0];
      const t = page.items.find(e => e.k === 'table');
      return {x: t.x, body: page.g.body.x};
    })()""")
    assert abs(got["x"] - (got["body"] + 283)) < 0.5


def test_right_aligned_table_ends_before_its_right_outer_margin(server, chrome, tmp_path):
    Page(chrome, server, table_doc(tmp_path / "t.hwpx"))
    got = chrome.js(PATCH + """;(async () => {
      patch(it => it.kind === 'table' ? {...it, inline: false, pos: {...(it.pos || {}), horzAlign: 'RIGHT', horzOffset: 0, horzRelTo: 'COLUMN', vertRelTo: 'PARA'}, outMargin: [100, 700, 283, 283]} : it);
      const page = editor.layout.pages[0];
      const t = page.items.find(e => e.k === 'table');
      return {right: t.x + t.T.w, body: page.g.body.x + page.g.body.w};
    })()""")
    assert abs(got["right"] - (got["body"] - 700)) < 0.5


def test_page_number_sits_on_the_bottom_of_the_footer_area(server, chrome, tmp_path):
    """[관찰] preview of reader_writer_PageFunctions.hwpx: 쪽 번호 가운데 아래 has its digits 6.8 pt above the footer
    area's lower edge (baseline 0.33 em above it); the old place was the middle of the area."""
    Page(chrome, server, table_doc(tmp_path / "t.hwpx"))
    got = chrome.js(PATCH + """;(async () => {
      const L = await import('/js/layout.js');
      const doc = editor.doc;
      const sec = doc.sections[0];
      sec.paragraphs = sec.paragraphs.map((p, k) => k ? p : {...p, items: [...p.items, {kind: 'pageNum', c: 'pn1', cs: 0, pos: 'BOTTOM_CENTER', format: 'DIGIT', sideChar: '-'}]});
      editor.update();
      const page = editor.layout.pages[0];
      const out = L.flatten(page, editor.env);
      const t = out.find(e => e.k === 'text' && /23|1/.test(e.text));
      const g = page.g;
      return {y: t.y, bottom: g.footerBox.y + g.footerBox.h, size: editor.env.cs(t.cs).size, mid: g.footerBox.y + g.footerBox.h / 2};
    })()""")
    assert abs(got["y"] - (got["bottom"] - got["size"] * 0.33)) < 0.5
    assert got["y"] > got["mid"] + got["size"]



def test_page_number_hangs_below_a_footer_area_too_short_for_it(server, chrome, tmp_path):
    """[관찰] a 한글-saved form with a 0 footer margin: 쪽 번호 가운데 아래 is drawn below the body, baseline 1.45 em under
    the footer area's top (not on the last text line); its spaces are 0.5 em moves, not the substitute's space glyph."""
    path = table_doc(tmp_path / "t.hwpx")
    xml = read_part(path.read_bytes(), "Contents/section0.xml").decode("utf-8")
    xml, n = re.subn(r'(<hp:margin [^>]*?)footer="\d+"', r'\1footer="0"', xml)
    assert n == 1
    path.write_bytes(rebuild_zip(path.read_bytes(), replace={"Contents/section0.xml": xml.encode("utf-8")}))
    Page(chrome, server, path)
    got = chrome.js(PATCH + """;(async () => {
      const L = await import('/js/layout.js');
      const doc = editor.doc;
      const sec = doc.sections[0];
      sec.paragraphs = sec.paragraphs.map((p, k) => k ? p : {...p, items: [...p.items, {kind: 'pageNum', c: 'pn1', cs: 0, pos: 'BOTTOM_CENTER', format: 'DIGIT', sideChar: '-'}]});
      editor.update();
      const page = editor.layout.pages[0];
      const out = L.flatten(page, editor.env);
      const t = out.find(e => e.k === 'text');
      const g = page.g;
      editor.visible.add(0);
      editor.paintPages();
      const html = editor.pageEls[0].innerHTML;
      return {y: t.y, text: t.text, top: g.footerBox.y, h: g.footerBox.h, body: g.body.y + g.body.h,
              size: editor.env.cs(t.cs).size, dx: [...html.matchAll(/<tspan dx="([0-9.]+)"/g)].map(m => +m[1])};
    })()""")
    assert got["h"] == 0 and got["text"] == "- 1 -"
    assert abs(got["y"] - (got["top"] + got["size"] * 1.45)) < 0.5
    assert got["y"] > got["body"] + got["size"]
    assert got["dx"] == [got["size"] * 0.5] * 2


def test_a_paper_page_border_is_drawn_around_the_body(server, chrome, tmp_path):
    """[관찰] reader_writer_PageFunctions.hwpx (textBorder="PAPER", offsets 1417) and a 한글-saved HWP form (bit 0 = 1):
    the preview draws the border 1417 outside the body on every side, not 1417 in from the paper edge."""
    Page(chrome, server, table_doc(tmp_path / "t.hwpx"))
    got = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      const id = editor.borderFillWith(Number(Object.keys(editor.doc.borderFills)[0]) || 1,
        { sides: Object.fromEntries(['left', 'right', 'top', 'bottom'].map(k => [k, { type: 'SOLID', width: 0.4, color: '#000000' }])), fill: null });
      const out = {};
      for (const tb of ['PAPER', 'CONTENT']) {
        editor.setPageBorder('BOTH', { textBorder: tb, headerInside: false, footerInside: false, fillArea: 'PAPER',
          offset: [1417, 1417, 1417, 1417], borderFill: id });
        editor.update();
        const page = editor.layout.pages[0];
        const e = L.flatten(page, editor.env).find(x => x.k === 'pageBorder');
        out[tb] = {border: e.border, body: page.g.body, width: page.g.width, height: page.g.height};
      }
      return out;
    })()""")
    p, b = got["PAPER"]["border"], got["PAPER"]["body"]
    assert (p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"]) == (
        b["x"] - 1417, b["y"] - 1417, b["x"] + b["w"] + 1417, b["y"] + b["h"] + 1417)
    c = got["CONTENT"]["border"]
    assert (c["x"], c["y"], c["w"]) == (1417, 1417, got["CONTENT"]["width"] - 2834)


def test_a_paragraph_of_only_a_table_takes_no_paragraph_spacing(server, chrome, tmp_path):
    """[관찰] 한글-saved forms: a paragraph holding only a 자리 차지 table (no stored lines) puts the table at the
    paragraph's top without its 문단 위 간격, and the next paragraph's first line right below the table's 바깥 여백,
    without its 문단 위 간격 (the stored line after the table is exactly table + margins below the line above)."""
    doc = HwpxDocument()
    doc.add_paragraph("위")
    doc.add_table(3, 1, data=[["표"], ["표"], ["표"]])
    doc.add_paragraph("아래")
    path = tmp_path / "t.hwpx"
    path.write_bytes(doc.to_bytes())
    Page(chrome, server, path)
    got = chrome.js(PATCH + """;(async () => {
      patch(it => it.kind === 'table' ? {...it, inline: false, outMargin: [141, 141, 141, 141],
        pos: {...(it.pos || {}), textWrap: 'TOP_AND_BOTTOM', vertRelTo: 'PARA', vertOffset: 0}} : it);
      const shapes = editor.doc.paraShapes;
      const sec = editor.doc.sections[0];
      const at = before => {
        // a paragraph shape of its own for the three body paragraphs (the cells keep theirs)
        editor.doc.paraShapes = [...shapes, {...shapes[sec.paragraphs[0].ps], before}];
        sec.paragraphs = sec.paragraphs.map(p => ({...p, ps: shapes.length}));
        editor.update();
        const page = editor.layout.pages[0];
        const paras = sec.paragraphs;
        const pi = paras.findIndex(p => p.items.some(it => it.t === '아래'));
        const t = page.items.find(e => e.k === 'table');
        const below = page.items.find(e => e.k === 'line' && e.pi === pi);
        const above = page.items.find(e => e.k === 'line' && e.pi === pi - 2);
        return {table: t.y, below: below.y, above: above.y, h: t.T.h};
      };
      return {zero: at(0), five: at(500)};
    })()""")
    z, f = got["zero"], got["five"]
    assert f["above"] - z["above"] == 500  # the line above keeps its own spacing
    assert f["table"] - z["table"] == 500  # the table: no 문단 위 간격 of its own
    assert f["below"] - z["below"] == 500  # the line below: none either
    assert abs(z["below"] - (z["table"] + z["h"] + 141)) < 1

def test_hairline_borders_are_one_device_pixel(server, chrome, tmp_path):
    """[관찰] 한글 draws 0.1/0.12 mm borders as one solid pixel (the stored previews have black 1 px lines)."""
    Page(chrome, server, table_doc(tmp_path / "t.hwpx"))
    got = chrome.js("""(() => {
      editor.visible.add(0);
      editor.paintPages();
      const html = editor.pageEls[0].innerHTML;
      return (html.match(/vector-effect="non-scaling-stroke"/g) || []).length;
    })()""")
    assert got >= 4  # the sides of the cells


def test_multiple_lines_split_the_width_as_the_viewer_does(server, chrome, tmp_path):
    """[관찰] Cell borders of 1-5 mm in the viewer: the band is the line's width, centred on the edge, and split
    이중선 1/4 1/2 1/4, 얇고 굵은 1/4 1/4 1/2, 굵고 얇은 1/2 1/4 1/4, 삼중선 1/6 1/6 1/3 1/6 1/6 from the top / left."""
    Page(chrome, server, table_doc(tmp_path / "t.hwpx"))
    got = chrome.js("""(async () => {
      const R = await import('/js/render.js');
      return ['DOUBLE_SLIM', 'SLIM_THICK', 'THICK_SLIM', 'SLIM_THICK_SLIM', 'SOLID'].map(t => R.multiLineParts(t, 1200));
    })()""")
    assert got == [
        [[-450, 300], [450, 300]],
        [[-450, 300], [300, 600]],
        [[-300, 600], [450, 300]],
        [[-500, 200], [0, 400], [500, 200]],
        None,
    ]
