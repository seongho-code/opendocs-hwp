"""In the browser: a file with oddities 한글 accepts opens, takes typing and saves.

Skipped when Chrome or Chromium is not installed (see test_editor_e2e.py).
"""

from __future__ import annotations

import threading

import pytest

from cdp import Chrome, CDPError, find_chrome
from helpers import read_part, rebuild_zip
from opendocs_hwp.app.server import EditorServer
from test_editor_e2e import Page
from test_savecheck import dangling_style, errors, good, patched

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


def empty_second_section() -> bytes:
    data = good()
    hpf = read_part(data, "Contents/content.hpf").decode()
    hpf = hpf.replace("</opf:manifest>",
                      '<opf:item id="section1" href="Contents/section1.xml" media-type="application/xml"/></opf:manifest>')
    hpf = hpf.replace("</opf:spine>", '<opf:itemref idref="section1" linear="yes"/></opf:spine>')
    first = read_part(data, "Contents/section0.xml").decode()
    start = first.index("<hs:sec")
    empty = first[:first.index(">", start)] + "/>"
    data = rebuild_zip(data, replace={"Contents/content.hpf": hpf.encode()},
                       add={"Contents/section1.xml": empty.encode()})
    return patched(data, "Contents/header.xml", 'secCnt="1"', 'secCnt="2"')


@pytest.mark.parametrize("make", [
    dangling_style,
    lambda: patched(good(), "Contents/section0.xml", r"(?s)<hp:secPr[ >].*?</hp:secPr>", ""),
    empty_second_section,
], ids=["dangling-style", "no-section-definition", "empty-section"])
def test_an_odd_document_opens_takes_typing_and_saves(server, chrome, tmp_path, make):
    data = make()
    path = tmp_path / "odd.hwpx"
    path.write_bytes(data)
    page = Page(chrome, server, path)
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.insertText('새 '); 1")
    page.save()
    saved = path.read_bytes()
    assert "새 " in read_part(saved, "Contents/section0.xml").decode()
    assert errors(saved) == errors(data)
    assert page.errors() == []
