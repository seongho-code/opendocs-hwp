"""그리기마당 in the browser (headless Chrome): the gallery dialog, one item of each category inserted at the caret, edited
(resize, fill, text), saved in both formats and read back; the user gallery (save, insert, delete, bad stored data).
Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of
from test_editor_objects_e2e import FORMATS, long_document, read_back

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

ONE_PER_CATEGORY = [("basic", "star5"), ("flow", "decision"), ("math", "divide"), ("block", "right"), ("clip", "calendar"),
                    ("basic", "rect-round")]


def open_page(chrome, server, tmp_path, hwp, name="dl"):
    path = long_document(tmp_path / (name + (".hwp" if hwp else ".hwpx")), hwp)
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs.drawlib.user')")
    return path, page


def shape_items(page: Page) -> list[dict]:
    return page.c.js("""(() => { const out = [];
      const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'shape') out.push({c: it.c, inline: it.inline,
        width: it.width, height: it.height, shape: it.shape, lists: (it.lists || []).length}); } };
      walk(editor.doc.sections[0].paragraphs); return out; })()""")


def insert_item(page: Page, item_id: str, category: str, *, inline=True, mm=30):
    c = page.c
    c.js("registry.run('insert.drawlib'); 1")
    c.wait("!!document.querySelector('#dl-dialog')")
    c.js(f"document.querySelector('#dl-cats [data-cat=\"{category}\"]').click()")
    c.js(f"document.querySelector('#dl-grid [data-id=\"{item_id}\"]').click()")
    c.js(f"""(() => {{ const i = document.querySelector('#dl-inline'); i.checked = {str(inline).lower()};
      const w = document.querySelector('#dl-width'); w.value = '{mm}'; w.dispatchEvent(new Event('input')); }})()""")
    c.js("document.querySelector('#dl-insert').click()")
    c.wait("!document.querySelector('#dl-dialog')")


def test_gallery_has_every_category_and_thumbnails(server, chrome, tmp_path):
    _, page = open_page(chrome, server, tmp_path, False)
    c = chrome
    c.js("registry.run('insert.drawlib'); 1")
    c.wait("!!document.querySelector('#dl-dialog')")
    cats = c.js("[...document.querySelectorAll('#dl-cats li')].map(l => l.textContent)")
    assert cats == ["기본 도형", "순서도", "수학 기호", "블록 화살표", "클립아트", "내 그리기마당"]
    counts = {}
    for cat in ["basic", "flow", "math", "block", "clip"]:
        c.js(f"document.querySelector('#dl-cats [data-cat=\"{cat}\"]').click()")
        counts[cat] = c.js("document.querySelectorAll('#dl-grid .dl-card svg').length")
        assert c.js("document.querySelectorAll('#dl-grid .dl-card').length") == counts[cat]
    assert counts["basic"] >= 50 and counts["flow"] >= 20 and counts["math"] >= 6 and counts["block"] >= 10 and counts["clip"] == 10
    assert c.errors() == []
    c.js("document.querySelector('#dl-close').click()")


@FORMATS
def test_insert_one_of_each_category_edit_and_save(server, chrome, tmp_path, hwp):
    path, page = open_page(chrome, server, tmp_path, hwp)
    c = chrome
    page.click(*page.line_point("s0", 0))
    page.key("End")
    for n, (cat, item) in enumerate(ONE_PER_CATEGORY):
        insert_item(page, item, cat, inline=n % 2 == 0, mm=24 + n)
    got = shape_items(page)
    assert len(got) == len(ONE_PER_CATEGORY)
    assert [s["inline"] for s in got] == [n % 2 == 0 for n in range(len(got))]
    types = [s["shape"]["type"] for s in got]
    assert types == ["polygon", "polygon", "container", "polygon", "container", "rect"]
    # the rounded rectangle is a text box (the caret is in it): type into it
    assert got[5]["lists"] == 1
    c.type("라벨")
    # edit a normal shape: resize through the editor and change the fill of the star
    star = got[0]["c"]
    c.js(f"editor.setObject('{star}', {{width: 6000, height: 6000}})")
    c.js(f"editor.setObject('{star}', {{fill: {{color: '#FF0000'}}}})")
    assert [s for s in shape_items(page) if s["c"] == star][0]["shape"]["fill"]["color"] == "#FF0000"
    assert c.errors() == []
    page.save()
    model = read_back(path, hwp)
    saved = shapes_of(model)
    assert len(saved) == len(ONE_PER_CATEGORY)
    assert [s["shape"]["type"] for s in saved] == types
    assert saved[0]["width"] == 6000 and saved[0]["shape"]["fill"]["color"].upper() == "#FF0000"
    assert len(saved[2]["shape"]["children"]) == 3 and len(saved[4]["shape"]["children"]) > 10
    text_box = [s for s in saved if s["shape"]["type"] == "rect"][0]
    assert "라벨" in json.dumps(text_box, ensure_ascii=False)
    # undo removes the objects one step at a time
    c.js("editor.undo(); editor.undo(); 1")


def test_user_gallery_save_insert_delete_and_bad_data(server, chrome, tmp_path):
    _, page = open_page(chrome, server, tmp_path, False)
    c = chrome
    page.click(*page.line_point("s0", 0))
    page.key("End")
    insert_item(page, "heart", "basic", inline=False)
    (heart,) = shape_items(page)
    c.js(f"editor.selectObject('{heart['c']}')")
    msg = c.js("(async () => editor.drawlibUi.saveSelection('내 하트'))()")
    assert msg is None
    stored = json.loads(c.js("localStorage.getItem('opendocs.drawlib.user')"))
    assert [e["name"] for e in stored] == ["내 하트"] and stored[0]["shape"]["type"] == "polygon" and "oid" not in stored[0]["shape"]
    # a corrupt entry is dropped on load, valid ones stay
    bad = [dict(stored[0], id="bad1", shape={"type": "polygon", "orig": [10, 10], "m": [1, 0, 0, 0, 1, 0], "points": [[0, 0], [99, 99]]}),
           dict(stored[0], id="bad2", name=""), {"id": 5}, "x", dict(stored[0], id="bad3", shape={"type": "textart"})]
    c.js(f"localStorage.setItem('opendocs.drawlib.user', {json.dumps(json.dumps(stored + bad))})")
    assert c.js("editor.drawlibUi.load().map(e => e.name)") == ["내 하트"]
    c.js("localStorage.setItem('opendocs.drawlib.user', '{not json')")
    assert c.js("editor.drawlibUi.load()") == []
    c.js(f"localStorage.setItem('opendocs.drawlib.user', {json.dumps(json.dumps(stored))})")
    # insert from the user gallery (a different width), then delete the entry
    c.js("registry.run('insert.drawlib'); 1")
    c.wait("!!document.querySelector('#dl-dialog')")
    c.js("document.querySelector('#dl-cats [data-cat=\"__user__\"]').click()")
    c.js("document.querySelector('#dl-grid .dl-card').click()")
    c.js("(() => { const w = document.querySelector('#dl-width'); w.value = '50'; w.dispatchEvent(new Event('input')); })()")
    c.js("document.querySelector('#dl-insert').click()")
    c.wait("!document.querySelector('#dl-dialog')")
    shapes = shape_items(page)
    assert len(shapes) == 2 and abs(shapes[1]["width"] - 50 * 7200 / 25.4) < 3
    c.js("window.confirm = () => true")
    c.js("registry.run('insert.drawlib'); 1")
    c.wait("!!document.querySelector('#dl-dialog')")
    c.js("document.querySelector('#dl-cats [data-cat=\"__user__\"]').click()")
    c.js("document.querySelector('#dl-grid .dl-card').click()")
    c.js("document.querySelector('#dl-delete').click()")
    assert c.js("editor.drawlibUi.load()") == []
    c.js("document.querySelector('#dl-close').click()")
    # saving without a shape selected is refused with a message
    c.js("editor.setSel({list: 's0', para: 0, off: 0}, {list: 's0', para: 0, off: 0})")
    assert c.js("editor.galleryEntryOfSelection('x').error").endswith("고르세요.")
    assert c.errors() == []
    page.save()
