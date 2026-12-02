"""Click-here fields (누름틀) in the browser editor: the model's ``dirty``/``guide`` and how
they are written back (server side), and typing into an untouched field in headless Chrome.

Documents are built here (HWPX by patching section XML, HWP 5.0 with ``hwp5_build``); real files
from ``OPENDOCS_HWP_SAMPLES`` (folders ``hwpxlib/`` and ``hwplib/``) are used when present.
"""

from __future__ import annotations

import copy
import os
import re
import struct
import threading
from pathlib import Path

import pytest

import hwp5_build as B
from cdp import CDPError, Chrome, find_chrome
from helpers import rebuild_zip
from test_editor import with_fields
from test_editor_e2e import Page
from test_editor_server import request

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def section_xml(data: bytes) -> str:
    from helpers import read_part

    return read_part(data, "Contents/section0.xml").decode()


MULTI = (
    '<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
    '<hp:run charPrIDRef="0"><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" '
    'sameGap="0"/><hp:newNum num="1" numType="PAGE"/>'
    '<hp:fieldBegin id="91" type="CLICK_HERE" name="" editable="1" dirty="0" zorder="-1" fieldid="627272811">'
    '<hp:parameters cnt="1" name=""><hp:stringParam name="Command" xml:space="preserve">'
    "Clickhere:set:44:Direction:wstring:2:수학 HelpState:wstring:0:  </hp:stringParam></hp:parameters>"
    "</hp:fieldBegin></hp:ctrl></hp:run>"
    '<hp:run charPrIDRef="1"><hp:t>수학</hp:t></hp:run>'
    '<hp:run charPrIDRef="0"><hp:ctrl><hp:fieldEnd beginIDRef="91" fieldid="627272811"/></hp:ctrl><hp:t/></hp:run>'
    "</hp:p>"
)


def hwpx_multi() -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("앞 문단")
    data = doc.to_bytes()
    xml = section_xml(data).replace("</hs:sec>", MULTI + "</hs:sec>")
    return rebuild_zip(data, replace={"Contents/section0.xml": xml.encode()})


def fields(model) -> list[dict]:
    out = []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "fieldBegin":
                    out.append(it)
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    for sec in model["sections"]:
        visit(sec["paragraphs"])
    return out


def open_doc(server, path):
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc


def save(server, doc, model):
    return request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})


def touch(model, index: int, **changes) -> dict:
    edited = copy.deepcopy(model)
    fields(edited)[index].update(changes)
    return edited


# -- server: model and write-back ----------------------------------------------------------


@pytest.mark.parametrize("kind", ["hwpx", "hwp"])
def test_field_dirty_is_exposed_written_and_guarded(server, tmp_path, kind):
    path = tmp_path / ("f.hwpx" if kind == "hwpx" else "f.hwp")
    path.write_bytes(with_fields() if kind == "hwpx" else B.build())
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]
    flist = [f for f in fields(model) if f["fieldType"] == "CLICK_HERE"]
    assert flist and all(f["dirty"] is False for f in flist)
    assert flist[0]["guide"] == ("날짜" if kind == "hwpx" else "여기에 입력")

    # saving the unchanged model leaves the file as it was
    assert save(server, doc, model)[0] == 200 and path.read_bytes() == original

    # false -> true is written, and only that
    index = fields(model).index(flist[0])
    status, saved, _ = save(server, doc, touch(model, index, dirty=True))
    assert status == 200, saved
    data = path.read_bytes()
    assert (validate_hwp(data) if kind == "hwp" else validate_hwpx(data)) == []
    back = load(data).export()
    assert [f["dirty"] for f in fields(back) if f["fieldType"] == "CLICK_HERE"][0] is True
    if kind == "hwpx":
        assert section_xml(data).count('dirty="1"') == 1
    else:
        attrs = [struct.unpack_from("<I", r.data, 4)[0] for r in HwpFile.open(data).records("BodyText/Section0")
                 if r.tag == 71 and r.data[:4] == b"klc%"]
        assert attrs == [0x8001]

    # a second save of the same model changes nothing; undoing dirty is refused (the guide text can be edited now: test_editor_marks.py)
    assert save(server, doc, touch(model, index, dirty=True))[0] == 200 and path.read_bytes() == data
    for bad in (touch(model, index, dirty=False), touch(model, index, dirty="yes")):
        status, err, _ = save(server, doc, bad)
        assert status == 400 and path.read_bytes() == data, err
    # the already-dirty field cannot go back to untouched
    again = copy.deepcopy(model)
    status, err, _ = save(server, doc, again)
    assert status == 400 and path.read_bytes() == data, err


def test_hwpx_ctrl_with_several_children_is_split(server, tmp_path):
    path = tmp_path / "multi.hwpx"
    path.write_bytes(hwpx_multi())
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]
    last = model["sections"][0]["paragraphs"][-1]
    kinds = [it.get("kind") for it in last["items"] if "c" in it]
    assert kinds == ["cold", "newNum", "fieldBegin", "fieldEnd"], kinds
    field = fields(model)[0]
    assert field["dirty"] is False and field["guide"] == "수학"
    assert save(server, doc, model)[0] == 200 and path.read_bytes() == original

    # dirty only: the paragraph is not rebuilt, the three children stay in one hp:ctrl
    status, saved, _ = save(server, doc, touch(model, 0, dirty=True))
    assert status == 200, saved
    xml = section_xml(path.read_bytes())
    assert 'dirty="1"' in xml and "<hp:newNum" in xml and "<hp:colPr" in xml
    assert xml.count("<hp:ctrl>") == section_xml(original).count("<hp:ctrl>")

    # editing the text rebuilds the paragraph: each child gets its own hp:ctrl, all stay valid
    edited = touch(model, 0, dirty=True)
    para = edited["sections"][0]["paragraphs"][-1]
    for it in para["items"]:
        if it.get("t") == "수학":
            it["t"] = "수학 문제"
    status, saved, _ = save(server, doc, edited)
    assert status == 200, saved
    data = path.read_bytes()
    assert validate_hwpx(data) == []
    again = load(data).export()
    last = again["sections"][0]["paragraphs"][-1]
    assert [it.get("kind") for it in last["items"] if "c" in it] == ["cold", "newNum", "fieldBegin", "fieldEnd"]
    assert "수학 문제" in HwpxFile.open(data).text
    assert save(server, doc, edited)[0] == 200 and path.read_bytes() == data


def test_non_field_item_cannot_carry_dirty(server, tmp_path):
    path = tmp_path / "plain.hwpx"
    HwpxDocument().save(path)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["items"].append({"c": "nope", "cs": 0, "kind": "fieldBegin", "dirty": True})
    status, _, _ = save(server, doc, model)
    assert status == 400


# -- samples (when present) ----------------------------------------------------------------


def sample(folder: str, name: str) -> Path | None:
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    path = Path(root) / folder / name if root else None
    return path if path and path.is_file() else None


@pytest.mark.parametrize("folder,name", [("hwpxlib", "reader_writer_sample1.hwpx"),
                                        ("hwplib", "basic_필드-누름틀.hwp"), ("hwplib", "setting-fields.hwp")])
def test_sample_fields_round_trip(server, tmp_path, folder, name):
    src = sample(folder, name)
    if src is None:
        pytest.skip("sample not present")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    doc = open_doc(server, path)
    clicks = [f for f in fields(doc["model"]) if f["fieldType"] == "CLICK_HERE"]
    assert clicks and all("dirty" in f and "guide" in f for f in clicks)
    # (real files are not byte-identical after a save with no edits: the library normalises the container)
    assert save(server, doc, doc["model"])[0] == 200
    after = [f for f in fields(load(path.read_bytes()).export()) if f["fieldType"] == "CLICK_HERE"]
    assert [(f["dirty"], f["guide"]) for f in after] == [(f["dirty"], f["guide"]) for f in clicks]


# -- headless Chrome -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def chrome():
    if find_chrome() is None:
        pytest.skip("Chrome/Chromium not installed")
    try:
        c = Chrome(1280, 1000)
    except CDPError as exc:
        pytest.skip(f"Chrome did not start: {exc}")
    yield c
    c.close()


@pytest.fixture(scope="module")
def live():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def field_state(page: Page) -> list[dict]:
    return page.c.js("""(() => {
      const out = [];
      const walk = ps => ps.forEach((p, pi) => p.items.forEach(it => {
        if (it.kind === 'fieldBegin' && it.fieldType === 'CLICK_HERE') {
          let text = ''; let on = false; let cs = null;
          for (const j of p.items) {
            if (j === it) { on = true; continue; }
            if (on && j.kind === 'fieldEnd') break;
            if (on && 't' in j) { text += j.t; cs = j.cs; }
          }
          out.push({para: pi, dirty: it.dirty, guide: it.guide, text, cs, beginCs: it.cs});
        }
        for (const l of it.lists || []) walk(l.paragraphs);
      }));
      walk(editor.doc.sections[0].paragraphs);
      return out;
    })()""")


def click_field(page: Page, index: int = 0) -> None:
    x, y = page.c.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const f = editor.doc.sections[0].paragraphs;
      let n = 0;
      for (let pi = 0; pi < f.length; pi++) {{
        const p = f[pi];
        const bi = p.items.findIndex(it => it.kind === 'fieldBegin' && it.fieldType === 'CLICK_HERE');
        if (bi < 0) continue;
        if (n++ !== {index}) continue;
        const M = await import('/js/model.js');
        const span = M.untouchedFieldAt(p, M.offsetOfItem(p, bi) + 1);
        const pos = {{list: 's0', para: pi, off: span.from + 1}};
        const box = L.caretRect(editor.layout, pos);
        const el = editor.pageEls[box.pageIndex].getBoundingClientRect();
        const s = editor.scale();
        return [el.left + (box.x + 20) * s, el.top + (box.y + box.h / 2) * s];
      }}
    }})()""")
    page.click(x, y)


def type_into_first_field(live, chrome, path, *, composed: bool, para_check=None):
    page = Page(chrome, live, path)
    chrome.wait("!!document.querySelector('.page svg.content')")
    before = field_state(page)[0]
    assert before["dirty"] is False and before["text"] == before["guide"]
    # (a document that opens with its caret in the field has the guide selected already)
    opening = chrome.js("[editor.sel.anchor.off, editor.sel.focus.off]")
    assert opening[0] == opening[1] or opening[1] - opening[0] == len(before["guide"])
    chrome.js("editor.setSel({list: 's0', para: editor.doc.sections[0].paragraphs.length - 1, off: 0}); 1")
    click_field(page)
    sel = chrome.js("[editor.sel.anchor.off, editor.sel.focus.off, editor.sel.focus.para]")
    assert sel[0] < sel[1] and sel[1] - sel[0] == len(before["guide"]), sel  # the whole guide is selected
    if composed:
        chrome.compose(["ㅎ", "하", "한"], "한")
        chrome.compose(["ㄱ", "그", "글"], "글")
    else:
        chrome.type("한글")
    after = field_state(page)[0]
    assert after["text"] == "한글" and after["dirty"] is True
    assert after["cs"] == after["beginCs"]  # not the guide text's (red, italic) shape
    return page, before, after


@pytest.mark.parametrize("composed", [False, True], ids=["insert", "ime"])
def test_typing_into_an_untouched_field_hwpx(live, chrome, tmp_path, composed):
    path = tmp_path / "multi.hwpx"
    path.write_bytes(hwpx_multi())
    page, before, _ = type_into_first_field(live, chrome, path, composed=composed)

    # undo brings the guide text and the untouched state back (typed text, if composed in two
    # steps, takes one undo per step)
    page.key("z", mod=True)
    if composed:
        page.key("z", mod=True)
    state = field_state(page)[0]
    assert state["text"] == before["guide"] and state["dirty"] is False and state["cs"] == before["cs"]
    page.key("z", mod=True, shift=True)
    if composed:
        page.key("z", mod=True, shift=True)
    assert field_state(page)[0]["text"] == "한글"

    page.save()
    data = path.read_bytes()
    assert validate_hwpx(data) == []
    again = load(data).export()
    field = fields(again)[0]
    assert field["dirty"] is True
    assert "한글" in HwpxFile.open(data).text and "수학" not in HwpxFile.open(data).text.split("앞 문단")[-1]
    assert re.search(r'dirty="1"', section_xml(data))

    # undoing past the save and saving again keeps the file's field marked as filled in
    for _ in range(2 if composed else 1):
        page.key("z", mod=True)
    assert field_state(page)[0]["dirty"] is False
    page.save()
    assert validate_hwpx(path.read_bytes()) == []
    assert fields(load(path.read_bytes()).export())[0]["dirty"] is True
    assert page.errors() == []


def test_deleting_a_dirty_fields_content_keeps_the_field(live, chrome, tmp_path):
    path = tmp_path / "multi.hwpx"
    path.write_bytes(hwpx_multi())
    page, _, _ = type_into_first_field(live, chrome, path, composed=False)
    page.key("Backspace")
    page.key("Backspace")
    state = field_state(page)[0]
    assert state["text"] == "" and state["dirty"] is True
    page.key("Backspace")  # stops at the field's beginning, the field marks stay
    assert field_state(page)[0]["dirty"] is True
    page.save()
    data = path.read_bytes()
    assert validate_hwpx(data) == []
    xml = section_xml(data)
    assert xml.count("<hp:fieldBegin") == 1 and xml.count("<hp:fieldEnd") == 1 and 'dirty="1"' in xml
    assert page.errors() == []


@pytest.mark.parametrize("composed", [False, True], ids=["insert", "ime"])
def test_typing_into_an_untouched_field_hwp(live, chrome, tmp_path, composed):
    path = tmp_path / "field.hwp"
    path.write_bytes(B.build())
    page, before, _ = type_into_first_field(live, chrome, path, composed=composed)
    page.key("z", mod=True)
    if composed:
        page.key("z", mod=True)
    state = field_state(page)[0]
    assert state["text"] == before["guide"] and state["dirty"] is False
    page.key("z", mod=True, shift=True)
    if composed:
        page.key("z", mod=True, shift=True)
    page.save()
    data = path.read_bytes()
    assert validate_hwp(data) == []
    field = fields(load(data).export())[0]
    assert field["dirty"] is True
    assert "한글" in HwpFile.open(data).text and "여기에 입력" not in HwpFile.open(data).text
    assert page.errors() == []


def keep(path: Path) -> None:
    """Copy a saved file to $OPENDOCS_HWP_KEEP (for looking at it in 한글 by hand)."""
    folder = os.environ.get("OPENDOCS_HWP_KEEP")
    if folder:
        Path(folder, path.name).write_bytes(path.read_bytes())


def test_a_real_hwp_field_sample(live, chrome, tmp_path):
    src = sample("hwplib", "setting-fields.hwp")
    if src is None:
        pytest.skip("sample not present")
    path = tmp_path / "fields-typed.hwp"
    path.write_bytes(src.read_bytes())
    page, _, _ = type_into_first_field(live, chrome, path, composed=True)
    page.save()
    data = path.read_bytes()
    assert validate_hwp(data) == []
    after = [f for f in fields(load(data).export()) if f["fieldType"] == "CLICK_HERE"]
    assert after[0]["dirty"] is True and all(f["dirty"] is False for f in after[1:])
    assert page.errors() == []
    keep(path)


def test_a_real_hwpx_field_sample(live, chrome, tmp_path):
    src = sample("hwpxlib", "reader_writer_sample1.hwpx")
    if src is None:
        pytest.skip("sample not present")
    path = tmp_path / "sample1-typed.hwpx"
    path.write_bytes(src.read_bytes())
    page, before, _ = type_into_first_field(live, chrome, path, composed=True)
    page.save()
    data = path.read_bytes()
    assert validate_hwpx(data) == []
    xml = section_xml(data)
    # the field's colPr / newNum siblings survive the paragraph being rebuilt
    assert xml.count("<hp:colPr") == section_xml(src.read_bytes()).count("<hp:colPr")
    assert xml.count("<hp:newNum") == section_xml(src.read_bytes()).count("<hp:newNum")
    after = [f for f in fields(load(data).export()) if f["fieldType"] == "CLICK_HERE"]
    assert after[0]["dirty"] is True and after[1]["dirty"] is False
    assert "한글" in HwpxFile.open(data).text
    assert page.errors() == []
    keep(path)
