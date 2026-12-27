"""OLE objects and charts in the browser (headless Chrome): drawing the preview of an OLE object and the charts of
every kind, selecting / moving / resizing them, the 차트 dialog (new chart, data table, type, undo), and saving to both
formats and reading the files back. Skipped when Chrome is not installed."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_ole import oles_of

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")

OLES = """(() => { const out = [];
  const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'ole') out.push({c: it.c,
    width: it.width, height: it.height, inline: it.inline, pos: it.pos, chart: it.chart, className: it.className});
    for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out; })()"""


def oles(page: Page) -> list[dict]:
    return page.c.js(OLES)


def read_back(path, hwp: bool) -> list[dict]:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return oles_of(load(data).export())


def rect(page: Page, ctrl: str) -> dict:
    return page.c.js(f"""(() => {{ const r = editor.objectRect('{ctrl}'); const s = editor.scale();
      const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return {{x: el.left + r.x * s, y: el.top + r.y * s, w: r.w * s, h: r.h * s, scale: s}}; }})()""")


def dialog_open(page: Page) -> bool:
    return page.c.js("!!document.querySelector('#chart-dialog[open]')")


def set_value(page: Page, selector: str, value: str) -> None:
    page.c.js(f"""(() => {{ const el = document.querySelector({selector!r}); el.value = {value!r};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); }})()""")


def insert_chart(page: Page, kind: str = "col", title: str = "") -> None:
    page.click(*page.line_point("s0", 1, end=True))
    page.c.js("document.querySelector('#tb-chart').click()")
    page.c.wait("!!document.querySelector('#chart-dialog[open]')")
    set_value(page, "#ch-type", kind)
    if title:
        set_value(page, "#ch-title", title)
    page.c.js("document.querySelector('#chart-dialog-ok').click()")
    page.c.wait("!document.querySelector('#chart-dialog[open]')")


@pytest.mark.parametrize("kind", ["col", "bar", "line", "area", "pie", "doughnut"])
def test_every_chart_kind_is_drawn(server, chrome, tmp_path, kind):
    page = Page(chrome, server, sample(tmp_path / "k.hwpx"))
    insert_chart(page, kind, "제목")
    (c,) = oles(page)
    assert c["chart"]["type"] == kind and c["inline"]
    # drawn: bars / lines / slices of the chart inside the page
    # (the page is redrawn on the next frame after the insert: wait for it, a busy machine shows the empty page first)
    chrome.wait("document.querySelectorAll('.page svg.content svg[data-chart] *, .page svg.content g.chart *').length > 5")
    assert chrome.js("document.querySelector('.page svg.content').innerHTML.includes('제목')")
    assert page.errors() == []


@FORMATS
def test_insert_move_resize_edit_data_undo_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("ch.hwp" if hwp else "ch.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert_chart(page, "col", "매출")
    (c,) = oles(page)
    assert c["chart"]["title"] == "매출" and chrome.js("!!editor.selectedChart()")
    chrome.key("Enter")
    chrome.wait("!!document.querySelector('#chart-dialog[open]')")
    assert chrome.js("document.querySelector('#ch-title').value") == "매출"
    assert chrome.js("document.querySelectorAll('#ch-table input.ch-val').length") == 12
    # a text in a value cell is refused, the dialog stays
    set_value(page, "#ch-table input.ch-val", "abc")
    chrome.js("document.querySelector('#chart-dialog-ok').click()")
    assert dialog_open(page) and chrome.js("document.querySelector('#ch-error').textContent") != ""
    set_value(page, "#ch-table input.ch-val", "9.5")
    chrome.js("document.querySelector('#ch-add-row').click()")
    chrome.js("document.querySelector('#ch-add-col').click()")
    set_value(page, "#ch-title", "새 제목")
    chrome.js("document.querySelector('#ch-labels').checked = true; document.querySelector('#ch-labels').dispatchEvent(new Event('input'))")
    chrome.js("document.querySelector('#chart-dialog-ok').click()")
    chrome.wait("!document.querySelector('#chart-dialog[open]')")
    (c,) = oles(page)
    assert c["chart"]["title"] == "새 제목" and c["chart"]["labels"] is True
    assert len(c["chart"]["categories"]) == 5 and len(c["chart"]["series"]) == 4
    assert c["chart"]["series"][0]["values"][0] == 9.5 and c["chart"]["series"][3]["values"] == [None] * 5
    page.key("z", mod=True)
    assert oles(page)[0]["chart"]["title"] == "매출"
    page.key("z", mod=True, shift=True)
    assert oles(page)[0]["chart"]["title"] == "새 제목"

    # make it float, then move and resize it like a picture
    chrome.js("editor.openObjectDialog()")
    chrome.wait("!!document.querySelector('#object-dialog')")
    chrome.js("""(() => { const i = document.querySelector('#od-inline'); i.checked = false; i.dispatchEvent(new Event('change', {bubbles: true}));
      const w = document.querySelector('#od-wrap'); w.value = 'IN_FRONT_OF_TEXT'; w.dispatchEvent(new Event('change', {bubbles: true}));
      document.querySelector('#object-dialog-ok').click(); })()""")
    chrome.wait("!document.querySelector('#object-dialog')")
    (c,) = oles(page)
    assert not c["inline"]
    box = rect(page, c["c"])
    chrome.drag(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, box["x"] + box["w"] / 2 + 50, box["y"] + box["h"] / 2 + 20)
    (moved,) = oles(page)
    assert moved["pos"]["horzOffset"] > c["pos"]["horzOffset"] and moved["pos"]["vertOffset"] > c["pos"]["vertOffset"]
    box = rect(page, c["c"])
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"], box["x"] + box["w"] - 40, box["y"] + box["h"] - 20)
    (small,) = oles(page)
    assert small["width"] < moved["width"] and small["height"] < moved["height"]
    assert chrome.js("document.querySelectorAll('.overlay .rot-handle, .overlay .rot-stem').length") == 0

    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert saved["chart"]["title"] == "새 제목" and saved["chart"]["labels"] is True
    assert (saved["width"], saved["height"]) == (small["width"], small["height"])
    assert saved["pos"]["horzOffset"] == small["pos"]["horzOffset"] and not saved["inline"]
    assert saved["chart"]["series"][0]["values"][0] == 9.5

    # a saved chart is edited by double-click and the type change is saved
    box = rect(page, small["c"])
    chrome.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2, count=2)
    chrome.wait("!!document.querySelector('#chart-dialog[open]')")
    set_value(page, "#ch-type", "line")
    chrome.js("document.querySelector('#chart-dialog-ok').click()")
    chrome.wait("!document.querySelector('#chart-dialog[open]')")
    page.save()
    (again,) = read_back(path, hwp)
    assert again["chart"]["type"] == "line" and again["chart"]["title"] == "새 제목"
    assert page.errors() == []


def test_pie_dialog_keeps_one_series_and_cancel_changes_nothing(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "p.hwpx"))
    insert_chart(page, "col")
    chrome.key("Enter")
    chrome.wait("!!document.querySelector('#chart-dialog[open]')")
    set_value(page, "#ch-type", "pie")
    assert chrome.js("document.querySelectorAll('#ch-table input.ch-name').length") == 1
    assert chrome.js("document.querySelector('#ch-add-col').disabled") is True
    chrome.js("document.querySelector('#chart-dialog-cancel').click()")
    chrome.wait("!document.querySelector('#chart-dialog[open]')")
    assert oles(page)[0]["chart"]["type"] == "col"
    page.key("Delete")
    assert oles(page) == []
    page.key("z", mod=True)
    assert len(oles(page)) == 1
    assert page.errors() == []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("name", ["hwpxlib/reader_writer_SimpleOLE.hwpx", "hwplib/basic_ole.hwp", "hwplib/basic_차트.hwp"])
def test_ole_samples_are_drawn_selected_and_resized(server, chrome, tmp_path, name):
    path = tmp_path / Path(name).name
    path.write_bytes((Path(SAMPLES) / name).read_bytes())
    hwp = path.suffix == ".hwp"
    page = Page(chrome, server, path)
    (c,) = oles(page)
    box = rect(page, c["c"])
    chrome.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    assert chrome.js("!!editor.selectedObject()")
    assert chrome.js("document.querySelectorAll('.overlay rect.pic-handle').length") == 8
    if c.get("chart"):
        # the old chart format is shown; it is edited only after converting it
        chrome.key("Enter")
        chrome.wait("!!document.querySelector('#chart-dialog[open]')")
        assert chrome.js("document.querySelector('#chart-dialog-ok').hidden") is True  # until it is converted
        chrome.js("document.querySelector('#chart-dialog-cancel').click()")
        chrome.wait("!document.querySelector('#chart-dialog[open]')")
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"], box["x"] + box["w"] - 30, box["y"] + box["h"] - 30)
    (small,) = oles(page)
    assert small["width"] < c["width"]
    page.save()
    (saved,) = read_back(path, hwp)
    assert saved["width"] == small["width"] and saved["height"] == small["height"]
    assert page.errors() == []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
def test_shrinking_an_old_format_chart_below_60_percent_warns(server, chrome, tmp_path):
    """[관찰: 한글 뷰어] at 50 % only the legend of an old-format chart is drawn: a short, non-blocking warning."""
    path = tmp_path / "chart.hwp"
    path.write_bytes((Path(SAMPLES) / "hwplib" / "basic_차트.hwp").read_bytes())
    page = Page(chrome, server, path)
    (c,) = oles(page)
    chrome.js("document.querySelectorAll('.toast').forEach(t => t.remove()); 1")
    chrome.js(f"editor.resizePicture({c['c']!r}, {int(c['width'] * 0.9)}, {int(c['height'] * 0.9)}); 1")
    assert chrome.js("document.querySelectorAll('.toast').length") == 0
    chrome.js(f"editor.resizePicture({c['c']!r}, {int(c['width'] * 0.5)}, {int(c['height'] * 0.5)}); 1")
    assert "그림 영역" in chrome.js("document.querySelector('.toast').textContent")
    assert chrome.js("document.querySelector('.toast').classList.contains('error')") is False
    assert page.errors() == []
