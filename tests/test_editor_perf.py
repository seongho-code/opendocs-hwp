"""Large documents in the browser editor: the incremental layout equals a full layout after random edits, the
virtualised page drawing still hit-tests / finds / prints, and (slow, opt in with OPENDOCS_HWP_PERF=1) the benchmark.

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import glob
import json
import os
import threading
from pathlib import Path

import pytest

from cdp import Chrome, CDPError, find_chrome
from layout_helpers import hwpx_with_columns, hwpx_with_lines
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer
from perf_bench import Bench
from perf_docs import build, sentence
from perf_heavy import CASES, build_case
from test_editor_e2e import Page

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

CHECK = (Path(__file__).parent / "incremental_check.js").read_text(encoding="utf-8")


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


def random_edits(chrome, seeds=(1, 2), steps=40):
    chrome.js("window.__chk = " + CHECK)
    total = 0
    for seed in seeds:
        r = chrome.js(f"window.__chk.then(k => k.run({seed}, {steps}))")
        assert r["bad"] == [], r["bad"][0]
        total += r["incremental"]
    return total


def mixed_document(path: Path, pages: int = 12) -> Path:
    path.write_bytes(build(pages))
    return path


def stored_lines_document(path: Path, rows: int = 160) -> Path:
    doc = HwpxDocument()
    for k in range(rows):
        doc.add_paragraph(sentence(k, 30))
    segs = [[(0, 0), (60, 1600), (120, 3200)] for _ in range(rows)]
    path.write_bytes(hwpx_with_lines(doc.to_bytes(), segs))
    return path


def columns_document(path: Path, rows: int = 200) -> Path:
    doc = HwpxDocument()
    for k in range(rows):
        doc.add_paragraph(sentence(k, 10 + k % 7), page_break=(k % 60 == 59))
    path.write_bytes(hwpx_with_columns(doc.to_bytes(), 2, 2000))
    return path


@pytest.mark.parametrize("make", [mixed_document, stored_lines_document, columns_document])
def test_incremental_layout_equals_full_layout(server, chrome, tmp_path, make):
    path = make(tmp_path / f"{make.__name__}.hwpx")
    Page(chrome, server, path)
    n = random_edits(chrome)
    assert n > 20  # the edits really went through the incremental path


def test_incremental_layout_on_hwp(server, chrome, tmp_path):
    path = tmp_path / "mixed.hwp"
    path.write_bytes(build(10, fmt="hwp"))
    Page(chrome, server, path)
    random_edits(chrome, seeds=(3,))


def test_incremental_layout_on_samples(server, chrome):
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    files = sorted(glob.glob(f"{root}/**/*.hwp*", recursive=True))[::4] if root else []
    if not files:
        pytest.skip("no sample files (OPENDOCS_HWP_SAMPLES)")
    for f in files:
        try:
            Page(chrome, server, f)
        except Exception:  # not a document the editor opens
            continue
        random_edits(chrome, seeds=(5,), steps=25)


@pytest.mark.parametrize("case", [c for c in CASES if c != "mixed1000"])
def test_incremental_layout_on_heavy_documents(server, chrome, tmp_path, case):
    """The heavy benchmark documents (tests/perf_heavy.py, a small copy of each): incremental = from scratch."""
    path = tmp_path / f"{case}.hwpx"
    path.write_bytes(build_case(case, "hwpx", 0.1))
    Page(chrome, server, path)
    n = random_edits(chrome, seeds=(1,), steps=30)
    assert n > 5, n


def test_incremental_layout_on_a_heavy_hwp(server, chrome, tmp_path):
    path = tmp_path / "heavy.hwp"
    path.write_bytes(build_case("tables300", "hwp", 0.05))
    Page(chrome, server, path)
    random_edits(chrome, seeds=(2,), steps=30)


def test_table_page_slices_look_at_their_own_rows(server, chrome, tmp_path):
    """A table of 100 rows over many pages: drawing a page reads the cells of the rows on it, not all 2000 cells
    (that made a keystroke in a big table cost pages x cells)."""
    path = tmp_path / "bigtable.hwpx"
    path.write_bytes(build_case("bigtable", "hwpx", 0.5))
    Page(chrome, server, path)
    r = chrome.js("""(async () => {
      const L = await import('/js/layout.js');
      let reads = 0, cellEntries = 0, expected = 0, slices = 0;
      for (const page of editor.layout.pages) {
        for (const e of page.items) {
          if (e.k !== 'table') continue;
          slices += 1;
          const T = e.T;
          const real = T.cells;
          // what a slice must show: the cells that overlap the rows r0..r1 (and the repeated header rows)
          const rows = [[e.r0, e.r1]];
          if (e.repeat) rows.unshift([0, e.repeat]);
          for (const [a, b] of rows) expected += real.filter(pc => pc.cell.row + pc.cell.rowSpan > a && pc.cell.row < b).length;
          T.cells = new Proxy(real, { get(t, k) { if (typeof k === 'string' && /^\\d+$/.test(k)) reads += 1; return t[k]; } });
          delete page.idx; delete page.flat;
          cellEntries += L.flatten(page, editor.layout.env).filter(x => x.k === 'cell' && x.ctrl === T.item.c).length;
          T.cells = real;
        }
      }
      return { reads, cellEntries, expected, slices, cells: editor.layout.pages.flatMap(p => p.items).find(e => e.k === 'table').T.cells.length };
    })()""")
    assert r["slices"] >= 5, r
    assert r["cellEntries"] == r["expected"], r
    assert r["reads"] <= 2 * r["expected"] + 200, r  # was slices x cells


def test_typing_in_a_document_with_memos_does_not_rebuild_the_memo_cards(server, chrome, tmp_path):
    path = tmp_path / "memos.hwpx"
    path.write_bytes(build_case("tracked", "hwpx", 0.1))
    page = Page(chrome, server, path)
    n = chrome.js("document.querySelectorAll('.memo-card').length")
    assert n >= 10, n
    chrome.js("document.querySelectorAll('.memo-card').forEach(el => { el.__same = true; }); 1")
    chrome.js("""(() => { const pg = editor.layout.pages[0];
      const e = pg.items.find(x => x.k === 'line' && x.zone === 'body');
      const pos = {list: e.list, para: e.pi, off: 1};
      editor.setSel(pos, pos); editor.insertInline('x'); editor.insertInline('y'); })()""")
    assert chrome.js("document.querySelectorAll('.memo-card').length") == n
    assert chrome.js("[...document.querySelectorAll('.memo-card')].filter(el => !el.__same).length") == 0
    assert page.errors() == []


def test_unchanged_pages_are_kept(server, chrome, tmp_path):
    """Typing in a paragraph keeps the page objects (and their drawing) before and after it."""
    path = mixed_document(tmp_path / "keep.hwpx", 20)
    page = Page(chrome, server, path)
    r = chrome.js("""(() => {
      const before = editor.layout.pages.slice();
      const p = before[8].items.find(e => e.k === 'line' && e.zone === 'body');
      const pos = {list: p.list, para: p.pi, off: 3};
      editor.setSel(pos, pos);
      editor.insertInline('x');
      const after = editor.layout.pages;
      return [before.length === after.length, before.map((pg, i) => pg === after[i])];
    })()""")
    assert r[0]
    same = r[1]
    assert all(same[:7]) and all(same[10:]) and not same[8], same
    assert page.errors() == []


def test_virtual_pages_hit_test_caret_find_and_print(server, chrome, tmp_path):
    path = tmp_path / "big.hwpx"
    path.write_bytes(build(120))
    page = Page(chrome, server, path)
    n = chrome.js("editor.layout.pages.length")
    assert n > 100
    # scroll through everything: drawn pages stay bounded, the ones near the window are drawn
    chrome.js("""(async () => { const sc = editor.scroller;
      for (let y = 0; y < sc.scrollHeight; y += sc.clientHeight * 3) { sc.scrollTop = y; await new Promise(r => setTimeout(r, 30)); }
      sc.scrollTop = sc.scrollHeight; await new Promise(r => setTimeout(r, 120)); })()""")
    drawn = chrome.js("editor.drawn.size")
    assert drawn <= 60
    assert chrome.js("editor.pageEls[editor.layout.pages.length - 1].querySelector('svg.content').childElementCount") > 0
    assert chrome.js("editor.pageEls[2].querySelector('svg.content').childElementCount") == 0  # far away: not in the DOM
    # hit testing on the last page (visible) and on a page that is not drawn
    for target in (n - 1, 2):
        pos = chrome.js(f"""(() => {{
          const pg = editor.layout.pages[{target}];
          const e = pg.items.find(x => x.k === 'line' && x.zone === 'body');
          return editor.hitPage({target}, e.x + 200, e.y + 100);
        }})()""")
        assert pos and pos["list"] == "s0"
    # caret in a page that is not drawn, then moving it brings the page into view and draws it
    chrome.js("editor.setSel({list: 's0', para: 5, off: 2}, {list: 's0', para: 5, off: 2})")
    page.key("ArrowDown")
    assert chrome.js("editor.sel.focus.para") >= 5
    # find-all marks matches on pages that are drawn later
    chrome.js("finder.open(); finder.q.value = '한글'; finder.search()")
    chrome.js("editor.scroller.scrollTop = 0")
    chrome.wait("editor.pageEls[0].querySelector('svg.overlay').childElementCount > 0")
    chrome.js("finder.close()")
    # printing renders every page, drawn or not
    count = chrome.js("""(async () => { await window.printApi.preparePrint();
      const c = document.querySelectorAll('#print-root .print-page').length; window.printApi.cleanupPrint(); return c; })()""")
    assert count == n
    assert page.errors() == []


def test_hwp_save_of_a_big_document_is_not_quadratic(tmp_path):
    """The preview text of a saved HWP only reads the beginning of the document."""
    import time
    from opendocs_hwp.app.server import load
    ad = load(build(60, fmt="hwp"))
    model = ad.export()
    model["sections"][0]["paragraphs"][3]["items"][0]["t"] += "x"
    ad.apply(model)
    t = time.perf_counter()
    ad.to_bytes()
    assert time.perf_counter() - t < 2


# ----------------------------------------------------------------------------------------------- benchmark --

slow = pytest.mark.skipif(not os.environ.get("OPENDOCS_HWP_PERF"), reason="benchmark: set OPENDOCS_HWP_PERF=1")


@slow
@pytest.mark.parametrize("what,fmt", [(50, "hwpx"), (300, "hwpx"), (300, "hwp"), (1000, "hwpx"), (1000, "hwp")]
                         + [(c, f) for c in CASES if c != "mixed1000" for f in ("hwpx", "hwp")])
def test_benchmark(tmp_path, what, fmt):
    import shutil
    from perf_bench import make_doc, summary
    src = make_doc(tmp_path, what, fmt)
    run = tmp_path / "run"
    run.mkdir()
    path = run / src.name
    shutil.copy(src, path)
    bench = Bench(path)
    try:
        out = bench.run()
    finally:
        bench.close()
    print(json.dumps(out, ensure_ascii=False))
    print(summary({f"{what}.{fmt}": out}))
    assert out["errors"] == [] and not out.get("failed"), out.get("failed")
    if what in (300, 1000) and fmt == "hwpx":
        assert out["open_total"] < 3000
    typed = [v for k, v in out.items() if k.startswith("typing_p") and v]
    assert typed and max(t["sync"]["median"] for t in typed) < 60, typed
    assert out["save_unchanged"]["identical_bytes"] and out["save_unchanged"]["parts_changed"] == 0
    assert out["save_edit"]["parts_changed"] <= 4, out["save_edit"]
