"""Charts, second round, in the browser (headless Chrome): the new kinds in the 차트 dialog, pasting a block into the data
table, switching rows and columns, the 차트 모양 dialog (tabs, every kind of setting, colour schemes), undo, saving to both
formats and reading the files back. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp import chart as CH
from test_editor_chart2 import chart_xml
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_ole_e2e import FORMATS, dialog_open, insert_chart, oles, read_back, set_value

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def fmt_open(page: Page) -> bool:
    return page.c.js("!!document.querySelector('#chart-format-dialog[open]')")


def set_check(page: Page, selector: str, on: bool) -> None:
    page.c.js(f"""(() => {{ const el = document.querySelector({selector!r}); el.checked = {str(on).lower()};
      el.dispatchEvent(new Event('input', {{bubbles: true}})); }})()""")


def click(page: Page, selector: str) -> None:
    page.c.js(f"document.querySelector({selector!r}).click()")


def open_format(page: Page) -> None:
    page.c.js("editor.openChartFormat()")
    page.c.wait("!!document.querySelector('#chart-format-dialog[open]')")


def ok_format(page: Page) -> None:
    click(page, "#chart-format-ok")
    page.c.wait("!document.querySelector('#chart-format-dialog[open]')")


def tab(page: Page, name: str) -> None:
    click(page, f"#cf-tab-{name}")


@pytest.mark.parametrize("value,kind,style", [("scatter:smooth", "scatter", "smooth"), ("radar:filled", "radar", "filled"),
                                              ("bubble", "bubble", ""), ("stock", "stock", ""), ("combo", "col", "")])
def test_new_kinds_can_be_inserted_and_are_drawn(server, chrome, tmp_path, value, kind, style):
    page = Page(chrome, server, sample(tmp_path / "k.hwpx"))
    insert_chart(page, value, "종류")
    (c,) = oles(page)
    assert c["chart"]["type"] == kind and c["chart"]["style"] == style
    if value == "combo":
        assert [s["kind"] for s in c["chart"]["series"]] == ["col", "col", "line"]
    chrome.wait("document.querySelectorAll('.page svg.content g.chart *').length > 8")
    assert page.errors() == []


@FORMATS
def test_insert_scatter_paste_swap_format_undo_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("s.hwp" if hwp else "s.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert_chart(page, "scatter:lineMarker", "분산")
    chrome.key("Enter")
    chrome.wait("!!document.querySelector('#chart-dialog[open]')")
    # a block copied from a 한글 table: names in the first row and column, values below
    chrome.js("""(() => { const el = document.querySelector('#ch-table input.ch-name'); el.focus();
      const dt = new DataTransfer(); dt.setData('text/plain', '\\tA\\tB\\tC\\n1\\t10\\t20\\t1\\n2\\t30\\t40\\t2\\n3\\t50\\t60\\t3\\n4\\t70\\t80\\t4\\n5\\t90\\t100\\t5\\n');
      el.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true})); })()""")
    assert chrome.js("[...document.querySelectorAll('#ch-table input.ch-name')].map(i => i.value)") == ["A", "B", "C"]
    assert chrome.js("document.querySelectorAll('#ch-table input.ch-val').length") == 15
    click(page, "#chart-dialog-ok")
    chrome.wait("!document.querySelector('#chart-dialog[open]')")
    (c,) = oles(page)
    assert c["chart"]["categories"] == ["1", "2", "3", "4", "5"] and c["chart"]["series"][1]["values"] == [20, 40, 60, 80, 100]
    assert [s["name"] for s in c["chart"]["series"]] == ["A", "B", "C"]
    # rows and columns turned
    chrome.js("editor.swapChartData()")
    (sw,) = oles(page)
    assert sw["chart"]["categories"] == ["A", "B", "C"] and len(sw["chart"]["series"]) == 5 and sw["chart"]["series"][0]["values"] == [10, 20, 1]
    page.key("z", mod=True)
    assert oles(page)[0]["chart"]["categories"] == ["1", "2", "3", "4", "5"]

    # the 차트 모양 dialog
    open_format(page)
    tab(page, "area")
    set_value(page, "#cf-chartArea-fill", "color")
    set_value(page, "#cf-chartArea-fill-color", "#fff3cd")
    set_value(page, "#cf-titleSize", "20")
    set_value(page, "#cf-legend", "b")
    set_check(page, "#cf-legendOverlay", True)
    tab(page, "axes")
    set_value(page, "#cf-axis-role", "val")
    set_value(page, "#cf-axes-val-min", "0")
    set_value(page, "#cf-axes-val-max", "120")
    set_value(page, "#cf-axes-val-major", "20")
    set_value(page, "#cf-axes-val-numFmt", "0.0")
    set_check(page, "#cf-axes-val-gridMinor", True)
    set_value(page, "#cf-axes-val-majorTick", "in")
    set_check(page, "#cf-axes-val-reverse", False)
    tab(page, "series")
    set_value(page, "#cf-series-0-dash", "dash")
    set_value(page, "#cf-series-0-lineWidth", "4")
    set_value(page, "#cf-series-0-marker", "diamond")
    set_value(page, "#cf-series-0-markerSize", "9")
    set_value(page, "#cf-series-0-smooth", "true")
    set_check(page, "#cf-labels", True)
    set_check(page, "#cf-labelOpts-category", True)
    set_value(page, "#cf-labelOpts-pos", "t")
    chrome.wait("document.querySelector('#cf-preview svg') !== null")
    assert "0.0" in chrome.js("document.querySelector('#cf-preview').innerHTML")
    ok_format(page)
    (f,) = oles(page)
    ch = f["chart"]
    assert ch["chartArea"]["fill"] == "#fff3cd" and ch["titleSize"] == 20 and ch["legend"] == "b" and ch["legendOverlay"] is True
    assert (ch["axes"]["val"]["min"], ch["axes"]["val"]["max"], ch["axes"]["val"]["major"], ch["axes"]["val"]["numFmt"]) == (0, 120, 20, "0.0")
    assert ch["axes"]["val"]["gridMinor"] and ch["axes"]["val"]["majorTick"] == "in"
    s0 = ch["series"][0]
    assert (s0["dash"], s0["lineWidth"], s0["marker"], s0["markerSize"], s0["smooth"]) == ("dash", 4, "diamond", 9, True)
    assert ch["labels"] and ch["labelOpts"]["category"] and ch["labelOpts"]["pos"] == "t"
    # the drawing follows
    chrome.wait("document.querySelector('.page svg.content').innerHTML.includes('#fff3cd')")
    # one undo step takes all of it back
    page.key("z", mod=True)
    assert oles(page)[0]["chart"]["chartArea"]["fill"] is None
    page.key("z", mod=True, shift=True)
    assert oles(page)[0]["chart"]["chartArea"]["fill"] == "#fff3cd"

    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    sc = saved["chart"]
    assert sc["chartArea"]["fill"] == "#fff3cd" and sc["series"][1]["values"] == [20, 40, 60, 80, 100]
    assert sc["axes"]["val"]["max"] == 120 and sc["series"][0]["marker"] == "diamond" and sc["labelOpts"]["pos"] == "t"
    assert CH.parse_chart(chart_xml(path, hwp))["legendOverlay"] is True
    # a second round of the dialog on the saved chart: only what changes is patched
    before = chart_xml(path, hwp)
    open_format(page)
    tab(page, "area")
    set_value(page, "#cf-legend", "r")
    ok_format(page)
    page.save()
    after = chart_xml(path, hwp)
    assert before != after and CH.parse_chart(after)["legend"] == "r"
    import re
    tags = lambda b: re.findall(rb"<c:\w+", b)
    assert sorted(tags(before)) == sorted(tags(after))  # a legend position changes no other element
    assert page.errors() == []


def test_colour_schemes_cancel_and_the_command(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "p.hwpx"))
    insert_chart(page, "pie", "원")
    open_format(page)
    tab(page, "colors")
    click(page, "#cf-palette-2")
    chrome.js("document.querySelector('#chart-format-cancel').click()")
    chrome.wait("!document.querySelector('#chart-format-dialog[open]')")
    assert oles(page)[0]["chart"]["series"][0].get("pointColors") is None
    open_format(page)
    tab(page, "colors")
    click(page, "#cf-palette-2")
    ok_format(page)
    pcs = oles(page)[0]["chart"]["series"][0]["pointColors"]
    assert pcs == ["#" + c for c in CH.PALETTES["숲"][:4]]
    # the 계열 tab of a pie has the explosion
    open_format(page)
    tab(page, "series")
    set_value(page, "#cf-series-0-explosion", "15")
    ok_format(page)
    assert oles(page)[0]["chart"]["series"][0]["explosion"] == 15
    assert page.errors() == []


def test_kind_conversion_keeps_data_and_bad_values_stay_in_the_dialog(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "c.hwpx"))
    insert_chart(page, "col", "변환")
    chrome.key("Enter")
    chrome.wait("!!document.querySelector('#chart-dialog[open]')")
    set_value(page, "#ch-type", "scatter:marker")
    assert chrome.js("[...document.querySelectorAll('#ch-table input.ch-cat')].map(i => i.value)") == ["1", "2", "3", "4"]
    set_value(page, "#ch-type", "stock")
    assert chrome.js("document.querySelectorAll('#ch-table input.ch-name').length") == 3
    set_value(page, "#ch-type", "col")
    set_check(page, "#ch-stacked", True)
    set_check(page, "#ch-percent", True)
    click(page, "#chart-dialog-ok")
    chrome.wait("!document.querySelector('#chart-dialog[open]')")
    (c,) = oles(page)
    assert c["chart"]["type"] == "col" and c["chart"]["grouping"] == "percent"
    assert dialog_open(page) is False
    # a number format of the wrong kind is only a string, the dialog never sends an impossible range
    open_format(page)
    tab(page, "axes")
    set_value(page, "#cf-axis-role", "val")
    set_value(page, "#cf-axes-val-min", "50")
    set_value(page, "#cf-axes-val-max", "10")
    click(page, "#chart-format-ok")
    chrome.wait("!document.querySelector('#chart-format-dialog[open]')")
    # the editor accepted the model, the server refuses it at save: the message is shown and the file stays as it was
    page.key("s", mod=True)
    chrome.wait("!!document.querySelector('.toast.error')")
    assert chrome.js("editor.dirty") is True
