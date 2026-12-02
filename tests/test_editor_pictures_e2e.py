"""Pictures in the browser (headless Chrome): inserting through the file input,
paste and drop (body and table cell), selecting with the mouse, resizing with a
corner handle, deleting, undo/redo, and saving to HWPX and HWP 5.0. Skipped when
Chrome is not installed."""

from __future__ import annotations

import base64
import zipfile

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_pictures import pictures_of
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

PICS = """(() => { const out = [];
  const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'picture') out.push({width: it.width,
    height: it.height, src: it.src, inline: it.inline, c: it.c}); for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out; })()"""


def pics(page: Page) -> list[dict]:
    return page.c.js(PICS)


def make_file(data: bytes) -> str:
    """JS that makes a DataTransfer holding the image."""
    b64 = base64.b64encode(data).decode()
    return f"""const dt = new DataTransfer();
      dt.items.add(new File([Uint8Array.from(atob('{b64}'), c => c.charCodeAt(0))], 'a.png', {{type: 'image/png'}}));"""


def insert_by_input(page: Page, data: bytes) -> None:
    before = len(pics(page))
    page.c.js(f"""(() => {{ {make_file(data)}
      const input = document.querySelector('#pic-file'); input.files = dt.files; input.dispatchEvent(new Event('change')); }})()""")
    page.c.wait(f"({PICS}).length === {before + 1}")


def insert_by_paste(page: Page, data: bytes) -> None:
    before = len(pics(page))
    page.c.js(f"""(() => {{ {make_file(data)}
      editor.input.dispatchEvent(new ClipboardEvent('paste', {{clipboardData: dt, bubbles: true, cancelable: true}})); }})()""")
    page.c.wait(f"({PICS}).length === {before + 1}")


def insert_by_drop(page: Page, data: bytes, x: float, y: float) -> None:
    before = len(pics(page))
    page.c.js(f"""(() => {{ {make_file(data)}
      editor.pagesEl.dispatchEvent(new DragEvent('drop', {{dataTransfer: dt, clientX: {x}, clientY: {y}, bubbles: true, cancelable: true}})); }})()""")
    page.c.wait(f"({PICS}).length === {before + 1}")


def picture_box(page: Page, n: int = 0) -> dict:
    """Client-pixel box of picture n (in reading order of the layout) and its handles."""
    return page.c.js(f"""(() => {{
      const s = editor.scale();
      const out = [];
      const walk = ps => {{ for (const p of ps) for (const it of p.items) {{ if (it.kind === 'picture') out.push(it.c);
        for (const l of it.lists || []) walk(l.paragraphs); }} }};
      walk(editor.doc.sections[0].paragraphs);
      const r = editor.pictureRect(out[{n}]);
      const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return {{x: el.left + r.x * s, y: el.top + r.y * s, w: r.w * s, h: r.h * s}}; }})()""")


def image_loaded(page: Page) -> bool:
    return page.c.js("""[...document.querySelectorAll('.page svg.content image')].some(i => i.getAttribute('href').includes('/bin/'))""")


def read_back(path, hwp: bool) -> list[dict]:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return pictures_of(load(data).export())


@FORMATS
def test_insert_resize_delete_undo_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("pic.hwp" if hwp else "pic.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 1, end=True))
    image = png(1000, 500)  # 75000 x 37500 HWPUNIT: wider than the text, so it is scaled to fit
    insert_by_input(page, image)
    (pic,) = pics(page)
    assert pic["inline"] and pic["src"].startswith("u")
    assert 0 < pic["width"] <= 42520 and abs(pic["width"] / pic["height"] - 2) < 0.01
    # the new picture is selected, with handles on the overlay, and drawn from the uploaded data
    assert chrome.js("!!editor.selectedPicture()")
    assert chrome.js("document.querySelectorAll('.overlay rect.pic-handle').length") == 4
    chrome.wait("[...document.querySelectorAll('.page svg.content image')].some(i => i.complete !== false)")
    assert image_loaded(page)
    width0 = pic["width"]

    # drag the bottom-right handle: bigger, same aspect ratio; Shift frees the ratio
    box = picture_box(page)
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"], box["x"] + box["w"] - 60, box["y"] + box["h"] - 5)
    (pic,) = pics(page)
    assert pic["width"] < width0 and abs(pic["width"] / pic["height"] - 2) < 0.02
    assert chrome.js("!!editor.selectedPicture()")
    width1 = pic["width"]
    # undo / redo of the resize
    page.key("z", mod=True)
    assert pics(page)[0]["width"] == width0
    page.key("z", mod=True, shift=True)
    assert pics(page)[0]["width"] == width1

    # Delete removes the selected picture, undo brings it back
    page.key("Delete")
    assert pics(page) == []
    page.key("z", mod=True)
    assert len(pics(page)) == 1 and chrome.js("!!editor.selectedPicture()")

    # click elsewhere: not selected; click on the picture selects it again
    page.click(*page.line_point("s0", 0))
    assert not chrome.js("!!editor.selectedPicture()")
    box = picture_box(page)
    page.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    assert chrome.js("!!editor.selectedPicture()")
    # Escape leaves the picture; typing next to it is ordinary text
    page.key("ArrowRight")
    assert not chrome.js("!!editor.selectedPicture()")
    chrome.type("뒤")
    assert chrome.js("editor.doc.sections[0].paragraphs[1].items.map(i => i.t ?? '#').join('')").count("#뒤") == 1

    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert (saved["width"], saved["height"]) == (width1, pics(page)[0]["height"])
    assert saved["inline"]
    # a second save (keys instead of tmp ids) with a resize of the now saved picture
    box = picture_box(page)
    page.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    box = picture_box(page)
    chrome.drag(box["x"], box["y"], box["x"] + 30, box["y"] + 15)
    width2 = pics(page)[0]["width"]
    assert width2 < width1
    page.save()
    (again,) = read_back(path, hwp)
    assert again["width"] == width2
    # the image bytes are in the file
    if hwp:
        from opendocs_hwp.hwp5 import records as R
        assert R.decompress(load(path.read_bytes()).file.cfb.read("BinData/BIN0001.png")) == image
    else:
        assert zipfile.ZipFile(path).read("BinData/image1.png") == image


@FORMATS
def test_paste_and_drop_into_a_table_cell(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("cell.hwp" if hwp else "cell.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    cell = page.cells()[1]
    page.click(cell["x"], cell["y"])
    insert_by_paste(page, png(40, 20))
    (pic,) = pics(page)
    assert (pic["width"], pic["height"]) == (3000, 1500)  # 40 x 20 px at 96 dpi
    cell2 = page.cells()[2]
    insert_by_drop(page, png(16, 16), cell2["x"], cell2["y"])
    assert [(p["width"], p["height"]) for p in pics(page)] == [(3000, 1500), (1200, 1200)]
    where = chrome.js("""editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table')[0]
        .lists.map(l => l.paragraphs.flatMap(p => p.items).filter(i => i.kind === 'picture').length)""")
    assert where == [0, 1, 1, 0]
    page.save()
    assert page.errors() == []
    assert [(p["width"], p["height"]) for p in read_back(path, hwp)] == [(3000, 1500), (1200, 1200)]


def test_wrong_files_are_refused(server, chrome, tmp_path):
    path = sample(tmp_path / "bad.hwpx")
    page = Page(chrome, server, path)
    page.c.js("""(() => { const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array([1, 2, 3, 4])], 'a.png', {type: 'image/png'}));
      const input = document.querySelector('#pic-file'); input.files = dt.files; input.dispatchEvent(new Event('change')); })()""")
    page.c.wait("!!document.querySelector('.toast.error')")
    assert pics(page) == []


@FORMATS
def test_resizing_a_picture_of_the_document(server, chrome, tmp_path, hwp):
    from opendocs_hwp import HwpxDocument

    doc = HwpxDocument()
    doc.add_paragraph("앞")
    doc.add_picture(png(200, 100))
    doc.add_paragraph("뒤")
    path = tmp_path / ("old.hwp" if hwp else "old.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    page = Page(chrome, server, path)
    (before,) = pics(page)
    box = picture_box(page)
    page.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    assert chrome.js("!!editor.selectedPicture()")
    box = picture_box(page)
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"], box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    (after,) = pics(page)
    assert after["width"] < before["width"] * 0.6 and abs(after["width"] / after["height"] - 2) < 0.02
    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert (saved["width"], saved["height"]) == (after["width"], after["height"])
    assert saved["src"] != "" and saved["src"] is not None
