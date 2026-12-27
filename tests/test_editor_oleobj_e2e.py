"""Embedded OLE objects in the browser (headless Chrome): 입력 > OLE 개체, the picture in the page and in the print
layout, moving, resizing, cut and paste, undo, 포함된 파일 저장, 개체 파일 바꾸기, and saving to both formats. Skipped when
Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

import ole_lib
from opendocs_hwp import ole_embed as EMB
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_ole import oles_of
from test_editor_ole_e2e import read_back, rect
from test_editor_video_e2e import put_file

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
XLSX = ole_lib.xlsx()
ITEMS = """(() => { const out = [];
  const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'ole') out.push({c: it.c,
    width: it.width, height: it.height, inline: it.inline, src: it.src, embed: it.embed, className: it.className});
    for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out; })()"""
DOWNLOADS = """(() => { window.downloads = []; window.blobs = [];
  const make = URL.createObjectURL.bind(URL); URL.createObjectURL = b => { window.blobs.push(b); return make(b); };
  HTMLAnchorElement.prototype.click = function () { if (this.download) window.downloads.push(this.download); }; return 1; })()"""


def items(page: Page) -> list[dict]:
    return page.c.js(ITEMS)


def submit(page: Page) -> None:
    page.c.js("document.querySelector('#ole-dialog-ok').click()")
    page.c.wait("!document.querySelector('#ole-dialog[open]')")


def insert(page: Page, name: str, data: bytes) -> None:
    page.click(*page.line_point("s0", 1, end=True))
    page.c.js("registry.run('insert.ole')")
    page.c.wait("!!document.querySelector('#ole-dialog[open]')")
    put_file(page, "#ole-file", name, data, "application/octet-stream")
    submit(page)


def saved_file(page: Page) -> tuple[str, int]:
    page.c.js(DOWNLOADS)
    page.c.js("registry.run('ole.save')")
    page.c.wait("window.downloads.length === 1")
    name, size = page.c.js("[window.downloads[0], window.blobs[window.blobs.length - 1].size]")
    return name, size


@FORMATS
def test_insert_move_cut_paste_undo_save_and_take_out(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("o.hwp" if hwp else "o.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    assert chrome.js("registry.get('insert.ole').menuLabel") == "OLE 개체…"
    insert(page, "표.xlsx", XLSX)
    (o,) = items(page)
    assert o["embed"] == {"name": "표.xlsx", "type": "xlsx", "size": len(XLSX)} and o["src"] == "o1" and o["inline"]
    assert chrome.js("!!editor.selectedEmbedded()")
    chrome.wait("!!document.querySelector('.page svg.content image[href*=\"/bin/o1\"]')")
    page.key("z", mod=True)
    assert items(page) == []
    page.key("z", mod=True, shift=True)
    assert len(items(page)) == 1

    # resize like a picture
    box = rect(page, o["c"])
    chrome.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    box = rect(page, o["c"])
    chrome.drag(box["x"] + box["w"], box["y"] + box["h"], box["x"] + box["w"] + 40, box["y"] + box["h"] + 20)
    (big,) = items(page)
    assert big["width"] > o["width"] and big["height"] > o["height"]

    assert saved_file(page) == ("표.xlsx", len(XLSX))
    # cut it and paste it at the start of the first paragraph
    chrome.js("""(() => { const data = new Map(); window.clip = {setData: (k, v) => data.set(k, v), getData: k => data.get(k) || '',
      files: []}; editor.onCopy({preventDefault() {}, clipboardData: window.clip}, true); return 1; })()""")
    assert items(page) == []
    page.click(*page.line_point("s0", 0))
    page.key("Home")
    chrome.js("editor.onPaste({preventDefault() {}, clipboardData: window.clip}); 1")
    assert [(i["embed"]["name"], i["width"]) for i in items(page)] == [("표.xlsx", big["width"])]
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.some(i => i.kind === 'ole')")
    box = rect(page, items(page)[0]["c"])
    chrome.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    page.save()
    assert page.errors() == []
    (back,) = read_back(path, hwp)
    assert back["embed"]["type"] == "xlsx" and (back["width"], back["height"]) == (big["width"], big["height"])

    # delete and undo
    page.key("Delete")
    assert items(page) == []
    page.key("z", mod=True)
    assert len(items(page)) == 1
    assert page.errors() == []


@FORMATS
def test_replace_the_file_and_the_context_menu(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("r.hwp" if hwp else "r.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    insert(page, "a.txt", b"first")
    page.save()
    (o,) = items(page)
    chrome.js("registry.run('ole.replace')")
    chrome.wait("!!document.querySelector('#ole-dialog[open]')")
    assert chrome.js("document.querySelector('#ole-inline')") is None
    put_file(page, "#ole-file", "b.txt", b"second file", "text/plain")
    submit(page)
    (n,) = items(page)
    assert n["src"] != o["src"] and n["embed"]["name"] == "b.txt" and (n["width"], n["height"]) == (o["width"], o["height"])
    assert saved_file(page) == ("b.txt", 11)
    # a document that may not be copied from gives no file either
    chrome.js("editor.noCopy = true; window.downloads = []; registry.run('ole.save'); editor.noCopy = false; 1")
    assert chrome.js("window.downloads.length") == 0
    page.key("z", mod=True)
    assert items(page)[0]["embed"]["name"] == "a.txt"
    page.key("z", mod=True, shift=True)
    page.save()
    assert page.errors() == []
    (back,) = read_back(path, hwp)
    doc = load(path.read_bytes())
    doc.export()
    assert EMB.extract(doc.ole_item_bytes(back["src"][4:])) == ("b.txt", b"second file")

    box = rect(page, n["c"])
    labels = chrome.js(f"""(() => {{ document.elementFromPoint({box['x'] + box['w'] / 2}, {box['y'] + box['h'] / 2})
      .dispatchEvent(new MouseEvent('contextmenu', {{bubbles: true, cancelable: true, clientX: {box['x'] + box['w'] / 2},
      clientY: {box['y'] + box['h'] / 2}}}));
      return [...document.querySelectorAll('[role=menuitem]')].map(e => e.textContent); }})()""")
    assert any("포함된 파일 저장" in t for t in labels) and any("개체 파일 바꾸기" in t for t in labels)


def test_refused_files_say_why_and_change_nothing(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "x.hwpx"))
    page.click(*page.line_point("s0", 1, end=True))
    chrome.js("registry.run('insert.ole')")
    chrome.wait("!!document.querySelector('#ole-dialog[open]')")
    note = chrome.js("document.querySelector('#ole-note').textContent")
    assert "20.0 MB" in note and "실행 파일" in note
    chrome.js("document.querySelector('#ole-dialog-ok').click()")
    assert chrome.js("document.querySelector('#ole-error').textContent") == "파일을 고르세요."
    put_file(page, "#ole-file", "virus.exe", b"MZ\x90\x00", "application/octet-stream")
    chrome.js("document.querySelector('#ole-dialog-ok').click()")
    chrome.wait("document.querySelector('#ole-error').textContent.includes('실행 파일')")
    assert chrome.js("!!document.querySelector('#ole-dialog[open]')") and items(page) == []
    chrome.js("document.querySelector('#ole-dialog-cancel').click()")
