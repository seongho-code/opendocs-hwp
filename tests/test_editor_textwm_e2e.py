"""글자 워터마크 in the browser: the 워터마크 넣기 dialog's text tab, the objects it makes, save / reload in both formats,
conversion and 워터마크 지우기. Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import textwm as TW
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_objects2_e2e import read_back

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def fill(chrome, **values) -> None:
    for key, value in values.items():
        el = f"document.querySelector('#wmt-{key}')"
        if isinstance(value, bool):
            chrome.js(f"{el}.checked = {str(value).lower()}; {el}.dispatchEvent(new Event('change', {{bubbles: true}})); 1")
        else:
            chrome.js(f"{el}.value = {json.dumps(str(value))}; {el}.dispatchEvent(new Event('input', {{bubbles: true}})); "
                      f"{el}.dispatchEvent(new Event('change', {{bubbles: true}})); 1")


def open_text_tab(chrome) -> None:
    chrome.js("registry.run('page.watermark'); 1")
    chrome.wait("!!document.querySelector('#wm-dialog')")
    chrome.js("document.querySelector('#wm-dialog-tab1').click(); 1")
    chrome.wait("document.querySelector('#wmt-text').offsetParent !== null")


def marks(chrome) -> int:
    return chrome.js("""(() => { let n = 0; const walk = ps => { for (const p of ps) for (const it of p.items) {
      if (it.wm) n++; for (const l of it.lists || []) walk(l.paragraphs); } };
      for (const s of editor.doc.sections) { walk(s.paragraphs); for (const m of s.masterPages || []) walk(m.paragraphs); } return n; })()""")


def make(path, hwp):
    doc = HwpxDocument()
    doc.add_header("머리말")
    doc.add_paragraph("첫 문단")
    doc.add_paragraph("둘째 문단")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)


@FORMATS
@pytest.mark.parametrize("kind,layout", [("textbox", "center"), ("textart", "center"), ("textbox", "tile"), ("header", "center")])
def test_the_text_tab_saves_and_reloads(server, chrome, tmp_path, hwp, kind, layout):  # noqa: F811
    path = tmp_path / ("w.hwp" if hwp else "w.hwpx")
    make(path, hwp)
    page = Page(chrome, server, path)
    assert chrome.js("registry.get('page.watermarkDel').enabled?.({editor, ts: {}}) ?? null") in (False, None)
    open_text_tab(chrome)
    fill(chrome, text="대외비", kind=kind, layout=layout, angle=30, size=0 if layout == "tile" else 48, bold=True)
    chrome.js("document.querySelector('#wm-dialog-ok').click(); 1")
    chrome.wait("!document.querySelector('#wm-dialog')")
    n = marks(chrome)
    assert n >= 1 and (n > 1) == (layout == "tile")
    assert chrome.js("registry.get('page.watermarkDel').enabled({editor, ts: {}})") is True
    page.save()
    assert page.errors() == []
    got = read_back(path, hwp)
    assert len(TW.find(got)) == n
    # reopened: the dialog shows the saved settings on the text tab, and 지우기 removes them
    page = Page(chrome, server, path)
    assert marks(chrome) == n
    chrome.js("registry.run('page.watermark'); 1")
    chrome.wait("!!document.querySelector('#wmt-text')")
    assert chrome.js("document.querySelector('#wmt-text').value") == "대외비"
    chrome.js("document.querySelector('#wm-dialog').close(); 1")
    chrome.js("registry.run('page.watermarkDel'); 1")
    assert marks(chrome) == 0
    page.save()
    assert TW.find(read_back(path, hwp)) == []


def test_bad_text_is_refused_in_the_dialog(server, chrome, tmp_path):  # noqa: F811
    path = sample(tmp_path / "b.hwpx")
    page = Page(chrome, server, path)
    open_text_tab(chrome)
    fill(chrome, text="")
    chrome.js("document.querySelector('#wm-dialog-ok').click(); 1")
    assert chrome.js("!!document.querySelector('#wm-dialog')") is True
    assert marks(chrome) == 0
    chrome.js("document.querySelector('#wm-dialog').close(); 1")
    assert page.errors() == []
