"""Arranging several objects in the browser (headless Chrome): align, equal gaps, same size, mixed anchors, objects
that are left out (글자처럼 취급, locked), one undo step, the context menu; saved and read back in both formats.
Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of
from test_editor_objects_e2e import FORMATS, draw, long_document, paragraph_point, read_back

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

BOXES = """(() => editor.multiRects().map(m => ({c: m.c, x: m.rect.x, y: m.rect.y, w: m.rect.w, h: m.rect.h})))()"""


def make_three(chrome, server, tmp_path, hwp):
    path = long_document(tmp_path / ("arrange.hwp" if hwp else "arrange.hwpx"), hwp)
    page = Page(chrome, server, path)
    x0, y0 = paragraph_point(page, 0, 100, 10)
    draw(page, "rect", x0, y0, x0 + 80, y0 + 40)
    draw(page, "ellipse", x0 + 130, y0 + 60, x0 + 250, y0 + 120)
    draw(page, "rect", x0 + 400, y0 + 140, x0 + 460, y0 + 210)
    keys = page.c.js("""(() => { const out = []; for (const p of editor.doc.sections[0].paragraphs)
      for (const it of p.items) if (it.kind === 'shape') out.push(it.c); return out; })()""")
    assert len(keys) == 3
    select(page, keys)
    return path, page, keys


def select(page, keys):
    page.c.js(f"(() => {{ editor.multi = {keys}; editor.selectObject(editor.multi.at(-1)); editor.paintSelection(); }})()")


def boxes(page):
    return {b["c"]: b for b in page.c.js(BOXES)}


def run(page, how):
    page.c.js(f"editor.arrangeObjects('{how}')")


def near(values, tolerance=2):
    return max(values) - min(values) <= tolerance


@FORMATS
def test_align_distribute_size_undo_and_save(server, chrome, tmp_path, hwp):
    path, page, keys = make_three(chrome, server, tmp_path, hwp)
    before = boxes(page)
    steps = page.c.js("editor.undoStack.length")
    for how, value in (("left", lambda b: b["x"]), ("right", lambda b: b["x"] + b["w"]),
                       ("center", lambda b: b["x"] + b["w"] / 2), ("top", lambda b: b["y"]),
                       ("middle", lambda b: b["y"] + b["h"] / 2), ("bottom", lambda b: b["y"] + b["h"])):
        run(page, how)
        assert near([value(b) for b in boxes(page).values()]), how
        assert page.c.js("editor.undoStack.length") == steps + 1, how
        page.c.js("editor.undo()")
        assert boxes(page) == before, how
    run(page, "hspace")
    got = sorted(boxes(page).values(), key=lambda b: b["x"])
    assert near([got[1]["x"] - got[0]["x"] - got[0]["w"], got[2]["x"] - got[1]["x"] - got[1]["w"]])
    page.c.js("editor.undo()")
    # the drawn gaps are already equal: move the lowest one down first
    page.c.js(f"""(() => {{ const r = editor.objectRect('{keys[2]}'); editor.placeObject('{keys[2]}', r, r.x, r.y + 3000); }})()""")
    moved = boxes(page)
    steps = page.c.js("editor.undoStack.length")
    run(page, "vspace")
    got = sorted(boxes(page).values(), key=lambda b: b["y"])
    assert near([got[1]["y"] - got[0]["y"] - got[0]["h"], got[2]["y"] - got[1]["y"] - got[1]["h"]])
    assert page.c.js("editor.undoStack.length") == steps + 1 and boxes(page) != moved
    page.c.js("editor.undo()")
    assert boxes(page) == moved
    before, steps = moved, page.c.js("editor.undoStack.length")
    run(page, "samesize")  # the object clicked last gives the size
    ref = before[keys[-1]]
    assert near([b["w"] for b in boxes(page).values()]) and near([b["h"] for b in boxes(page).values()])
    assert abs(boxes(page)[keys[0]]["w"] - ref["w"]) < 2
    assert page.c.js("editor.undoStack.length") == steps + 1
    run(page, "left")
    want = boxes(page)
    page.save()
    assert page.errors() == []
    saved = shapes_of(read_back(path, hwp))
    assert len(saved) == 3 and len({(s["width"], s["height"]) for s in saved}) == 1
    again = Page(chrome, server, path)
    reopened = again.c.js("""(() => { const k = []; for (const p of editor.doc.sections[0].paragraphs)
      for (const it of p.items) if (it.kind === 'shape') k.push(it.c); return k; })()""")
    select(again, reopened)
    assert near([b["x"] for b in boxes(again).values()], 3)
    assert len(want) == 3


@FORMATS
def test_mixed_anchors_and_left_out_objects(server, chrome, tmp_path, hwp):
    path, page, keys = make_three(chrome, server, tmp_path, hwp)
    # one anchored to the paper, one to the page, one stays with its paragraph: they end up on one line
    page.c.js(f"""(() => {{ const r = [editor.objectRect('{keys[0]}'), editor.objectRect('{keys[1]}')];
      editor.setObject('{keys[0]}', {{pos: {{vertRelTo: 'PAPER', horzRelTo: 'PAPER', vertOffset: Math.round(r[0].y), horzOffset: Math.round(r[0].x)}}}});
      editor.setObject('{keys[1]}', {{pos: {{vertRelTo: 'PAGE', horzRelTo: 'PAGE', vertOffset: 5000, horzOffset: 9000}}}}); }})()""")
    select(page, keys)
    run(page, "left")
    assert near([b["x"] for b in boxes(page).values()])
    run(page, "top")
    assert near([b["y"] for b in boxes(page).values()])
    # 글자처럼 취급: left out and told
    page.c.js(f"editor.setObject('{keys[2]}', {{inline: true}})")
    select(page, keys)
    before = boxes(page)
    run(page, "right")
    after = boxes(page)
    assert after[keys[2]] == before[keys[2]]
    assert near([after[k]["x"] + after[k]["w"] for k in keys[:2]])
    assert page.c.js("document.body.textContent.includes('글자처럼 취급하는 개체 1개')")
    # equal gaps need three
    steps = page.c.js("editor.undoStack.length")
    run(page, "hspace")
    assert page.c.js("editor.undoStack.length") == steps
    page.save()
    assert page.errors() == []


def test_locked_object_stays_and_context_menu(server, chrome, tmp_path):
    path, page, keys = make_three(chrome, server, tmp_path, False)
    page.c.js(f"""(() => {{ const at = editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.c === '{keys[0]}');
      at.locked = true; }})()""")
    before = boxes(page)
    run(page, "right")
    after = boxes(page)
    assert after[keys[0]] == before[keys[0]]
    assert near([after[k]["x"] + after[k]["w"] for k in keys[1:]])
    assert page.c.js("document.body.textContent.includes('보호된 개체 1개')")
    b = page.c.js(f"""(() => {{ const r = editor.objectRect('{keys[1]}'), p = editor.pageEls[r.pageIndex].getBoundingClientRect(), s = editor.scale();
      return {{x: p.left + (r.x + r.w / 2) * s, y: p.top + (r.y + r.h / 2) * s}}; }})()""")
    page.c.js(f"""editor.scroller.dispatchEvent(new MouseEvent('contextmenu', {{clientX: {b['x']}, clientY: {b['y']}, bubbles: true, cancelable: true}}))""")
    page.c.wait("!!document.querySelector('#ctxmenu [data-id=arrange-left]')")
    page.c.js("document.querySelector('#ctxmenu [data-id=arrange-left]').click()")
    assert page.errors() == []
