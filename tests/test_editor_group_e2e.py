"""Grouping text boxes and pictures with shapes, and ungrouping (headless Chrome): the text and the picture data stay,
both formats, before and after saving, undo across saves, groups inside groups, a group of a 한글 file. Skipped when
Chrome is not installed."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_objects import shapes_of
from test_editor_objects_e2e import FORMATS, LONG, draw, paragraph_point, read_back
from test_editor_pictures import pictures_of
from test_hwp5_writer import png

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

KEYS = """(() => { const out = []; const walk = ps => { for (const p of ps) for (const it of p.items)
  if (it.kind === 'shape' || it.kind === 'picture') out.push(it.c); }; walk(editor.doc.sections[0].paragraphs); return out; })()"""
TOPS = """(() => { const out = []; for (const p of editor.doc.sections[0].paragraphs) for (const it of p.items)
  if (it.kind === 'shape' || it.kind === 'picture') { const r = editor.objectRect(it.c);
    out.push({kind: it.kind, type: it.shape?.type, x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h),
      text: (it.lists || []).map(l => l.paragraphs.map(q => q.items.map(i => i.t || '').join('')).join('/'))}); }
  return out.sort((a, b) => a.x - b.x || a.y - b.y); })()"""


def make(chrome, server, tmp_path, hwp, name="grp"):
    """A document with a floating picture, a text box with text and an ellipse."""
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    doc = HwpxDocument()
    doc.add_paragraph(LONG)
    doc.add_picture(png(200, 100))
    path.write_bytes(doc.to_hwp_bytes()) if hwp else doc.save(path)
    page = Page(chrome, server, path)
    (pic,) = page.c.js(KEYS)
    page.c.js(f"""editor.setObject('{pic}', {{inline: false, width: 9000, height: 4500,
      pos: {{vertRelTo: 'PAGE', horzRelTo: 'PAGE', vertOffset: 20000, horzOffset: 2000, textWrap: 'IN_FRONT_OF_TEXT'}}}})""")
    x0, y0 = paragraph_point(page, 0, 250, 30)
    draw(page, "textbox", x0, y0, x0 + 160, y0 + 80)
    page.c.type("글상자 속의 글")
    page.c.key("Enter")
    page.c.type("둘째 문단")
    draw(page, "ellipse", x0 + 200, y0 + 20, x0 + 300, y0 + 80)
    assert len(page.c.js(KEYS)) == 3
    return path, page


def select_all(page):
    page.c.js(f"(() => {{ editor.multi = {KEYS}; editor.selectObject(editor.multi.at(-1)); editor.paintSelection(); }})()")


def group(page):
    select_all(page)
    assert page.c.js("editor.groupSelected()")


def ungroup(page):
    (key,) = [k for k in page.c.js(KEYS)]
    page.c.js(f"editor.selectObject('{key}')")
    assert page.c.js("editor.ungroupSelected()")


def same(a, b, tolerance=80):
    assert [(x["kind"], x["text"]) for x in a] == [(x["kind"], x["text"]) for x in b], (a, b)
    for x, y in zip(a, b):
        assert all(abs(x[k] - y[k]) <= tolerance for k in ("x", "y", "w", "h")), (x, y)


def check_group(model, n=3):
    (g,) = shapes_of(model)
    assert g["shape"]["type"] == "container" and len(g["shape"]["children"]) == n
    types = sorted(c["type"] for c in g["shape"]["children"])
    assert types == ["ellipse", "pic", "rect"]
    texts = ["".join(i.get("t", "") for i in p["items"]) for lst in g["lists"] for p in lst["paragraphs"]]
    assert texts == ["글상자 속의 글", "둘째 문단"]
    pic = next(c for c in g["shape"]["children"] if c["type"] == "pic")
    assert pic["src"]
    return g


def check_parts(model):
    shapes, pics = shapes_of(model), pictures_of(model)
    assert sorted(s["shape"]["type"] for s in shapes) == ["ellipse", "rect"] and len(pics) == 1
    box = next(s for s in shapes if s["shape"]["type"] == "rect")
    assert ["".join(i.get("t", "") for i in p["items"]) for p in box["lists"][0]["paragraphs"]] == ["글상자 속의 글", "둘째 문단"]


def picture_bytes(path, hwp):
    from opendocs_hwp.app.server import load
    adapter = load(path.read_bytes())
    model = adapter.export()
    found = [c for s in shapes_of(model) for c in s["shape"].get("children", ()) if c["type"] == "pic"]
    src = found[0]["src"] if found else pictures_of(model)[0]["src"]
    return adapter.binary(src)[0]


@FORMATS
@pytest.mark.parametrize("saved_first", [False, True], ids=["new", "saved"])
def test_group_and_ungroup_with_text_box_and_picture(server, chrome, tmp_path, hwp, saved_first):
    path, page = make(chrome, server, tmp_path, hwp)
    if saved_first:
        page.save()
    before = page.c.js(TOPS)
    group(page)
    assert page.c.js("document.querySelectorAll('.page image').length") >= 1
    assert page.c.js("document.querySelector('.page').textContent.includes('둘째')")
    page.save()
    assert page.errors() == []
    check_group(read_back(path, hwp))
    assert picture_bytes(path, hwp) == png(200, 100)
    # undo after the save brings the three back, redo makes the group again
    page.c.js("editor.undo()")
    same(before, page.c.js(TOPS))
    page.save()
    assert page.errors() == []
    check_parts(read_back(path, hwp))
    page.c.js("editor.redo()")
    page.save()
    assert page.errors() == []
    check_group(read_back(path, hwp))
    # the saved group is taken apart again
    ungroup(page)
    same(before, page.c.js(TOPS))
    page.save()
    assert page.errors() == []
    check_parts(read_back(path, hwp))
    assert picture_bytes(path, hwp) == png(200, 100)
    page.c.js("editor.undo()")  # the group again, after a save
    page.save()
    assert page.errors() == []
    check_group(read_back(path, hwp))
    # a fresh window reads the same group and can take it apart
    again = Page(chrome, server, path)
    ungroup(again)
    same(before, again.c.js(TOPS), 150)
    again.save()
    assert again.errors() == []
    check_parts(read_back(path, hwp))


@FORMATS
def test_group_in_a_group_ungroup_before_saving_and_edit_after(server, chrome, tmp_path, hwp):
    path, page = make(chrome, server, tmp_path, hwp, "nested")
    before = page.c.js(TOPS)
    group(page)
    ungroup(page)  # never saved: the parts come out of a group the server builds only to take them out of
    same(before, page.c.js(TOPS))
    page.save()
    assert page.errors() == []
    check_parts(read_back(path, hwp))
    group(page)
    x0, y0 = paragraph_point(page, 0, 120, 150)
    draw(page, "rect", x0, y0, x0 + 60, y0 + 40)
    group(page)  # a group with a group in it
    page.save()
    assert page.errors() == []
    (g,) = shapes_of(read_back(path, hwp))
    assert sorted(c["type"] for c in g["shape"]["children"]) == ["container", "rect"]
    assert len(g["lists"]) == 1
    # resize the group, take it apart, change a part before saving
    key = page.c.js(KEYS)[0]
    page.c.js(f"""editor.setObject('{key}', {{width: Math.round(editor.objectRect('{key}').w * 1.5),
      height: Math.round(editor.objectRect('{key}').h * 1.5)}})""")
    page.c.js(f"editor.selectObject('{key}')")
    parts = page.c.js("editor.ungroupSelected()")
    assert len(parts) == 2
    inner = page.c.js(f"""{KEYS}.find(c => editor.itemOf(c).shape?.type === 'container')""")
    page.c.js(f"editor.selectObject('{inner}')")
    assert len(page.c.js("editor.ungroupSelected()")) == 3
    box = page.c.js(f"""{KEYS}.find(c => (editor.itemOf(c).lists || []).length)""")
    page.c.js(f"editor.setObject('{box}', {{line: {{color: '#FF0000', width: 142, style: 'SOLID'}}}})")
    screen = page.c.js(TOPS)
    page.save()
    assert page.errors() == []
    model = read_back(path, hwp)
    shapes = shapes_of(model)
    assert len(shapes) == 3 and len(pictures_of(model)) == 1
    changed = next(s for s in shapes if s.get("lists"))
    assert changed["shape"]["line"]["color"].upper() == "#FF0000"
    again = Page(chrome, server, path)
    same(screen, again.c.js(TOPS), 250)


@FORMATS
def test_turned_picture_and_refusals(server, chrome, tmp_path, hwp):
    path, page = make(chrome, server, tmp_path, hwp, "turned")
    pic = page.c.js(f"{KEYS}.find(c => editor.itemOf(c).kind === 'picture')")
    page.c.js(f"editor.rotateObject('{pic}', {{angle: 30}})")
    before = page.c.js(TOPS)
    group(page)
    page.save()
    assert page.errors() == []
    ungroup(page)
    same(before, page.c.js(TOPS), 150)
    page.save()
    assert page.errors() == []
    (saved,) = pictures_of(read_back(path, hwp))
    assert saved["angle"] == 30
    # an object with a caption and a 글자처럼 취급 object are not grouped
    pic = page.c.js(f"{KEYS}.find(c => editor.itemOf(c).kind === 'picture')")
    page.c.js(f"editor.setCaption('{pic}', {{side: 'BOTTOM'}})")
    select_all(page)
    assert page.c.js("editor.groupSelected()") is None
    assert page.c.js("document.body.textContent.includes('캡션을 지우고')")


def test_a_group_of_a_hancom_file_is_ungrouped(server, chrome, tmp_path):
    source = Path(os.environ.get("OPENDOCS_HWP_SAMPLES") or "/nonexistent") / "hwplib" / "basic_묶음.hwp"
    if not source.is_file():
        pytest.skip("the samples are not here (OPENDOCS_HWP_SAMPLES)")
    path = tmp_path / "han.hwp"
    path.write_bytes(source.read_bytes())
    page = Page(chrome, server, path)
    before = page.c.js(TOPS)
    ungroup(page)
    page.save()
    assert page.errors() == []
    model = read_back(path, True)
    assert sorted(s["shape"]["type"] for s in shapes_of(model)) == ["rect", "rect"] and len(before) == 1
    group(page)
    page.save()
    assert page.errors() == []
    (g,) = shapes_of(read_back(path, True))
    same(before, Page(chrome, server, path).c.js(TOPS))
    assert len(g["shape"]["children"]) == 2


# -- arc kind, text art settings and connect line ends after creation -------------------------------------------------


def props(page, key, **fields):
    page.c.js(f"editor.selectObject('{key}'); editor.openObjectDialog()")
    page.c.wait("!!document.querySelector('#object-dialog')")
    for name, value in fields.items():
        page.c.js(f"""(() => {{ const el = document.querySelector('#od-{name.replace("_", "-")}');
          if (el.type === 'checkbox') el.checked = true; else el.value = {value!r};
          el.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""")
    page.c.js("document.querySelector('#object-dialog-ok').click()")
    page.c.wait("!document.querySelector('#object-dialog')")


def of_type(model, kind):
    return next(s for s in shapes_of(model) if s["shape"]["type"] == kind)


def key_of(page, kind):
    return page.c.js(f"{KEYS}.find(c => editor.itemOf(c).shape?.type === '{kind}')")


def empty(tmp_path, hwp, chrome, server):
    path = tmp_path / ("s3.hwp" if hwp else "s3.hwpx")
    doc = HwpxDocument()
    doc.add_paragraph(LONG)
    path.write_bytes(doc.to_hwp_bytes()) if hwp else doc.save(path)
    return path, Page(chrome, server, path)


@FORMATS
def test_arc_kind_and_text_art_settings_change(server, chrome, tmp_path, hwp):
    path, page = empty(tmp_path, hwp, chrome, server)
    x0, y0 = paragraph_point(page, 0, 100, 10)
    page.c.js(f"""(() => {{ editor.insertArc({{pageIndex: 0, x: 15000, y: 15000, w: 8000, h: 6000}}, 'NORMAL');
      editor.insertTextArt({{pageIndex: 0, x: 15000, y: 30000, w: 20000, h: 6000}},
        {{text: '처음 글', fontName: '함초롬돋움', fontStyle: 'BOLD', align: 'CENTER', textShape: 'PLAIN', color: '#2F5597'}}); }})()""")
    page.save()
    arc, art = key_of(page, "arc"), key_of(page, "textart")
    steps = page.c.js("editor.undoStack.length")
    props(page, arc, arc="PIE")
    assert page.c.js("editor.undoStack.length") == steps + 1
    props(page, art, ta_text="바뀐 글", ta_font="맑은 고딕", ta_shape="ARCH_UP", ta_align="LEFT", ta_char="120")
    page.save()
    assert page.errors() == []
    model = read_back(path, hwp)
    assert of_type(model, "arc")["shape"]["arcType"] == "PIE" and of_type(model, "arc")["shape"]["fill"]
    ta = of_type(model, "textart")["shape"]["textart"]
    assert (ta["text"], ta["fontName"], ta["textShape"], ta["align"], ta["charSpacing"]) == (
        "바뀐 글", "맑은 고딕", "ARCH_UP", "LEFT", 120)
    page.c.js("editor.undo(); editor.undo()")
    page.save()
    model = read_back(path, hwp)
    assert of_type(model, "textart")["shape"]["textart"]["text"] == "처음 글"
    assert of_type(model, "arc")["shape"]["arcType"] == "NORMAL"


def ends_of(page, key):
    return page.c.js(f"(() => {{ const e = editor.connectorEnds(editor.itemOf('{key}')); return [e.a, e.b]; }})()")


def close(a, b, tolerance=120):
    assert all(abs(p - q) <= tolerance for pa, pb in zip(a, b) for p, q in zip(pa, pb)), (a, b)


@FORMATS
def test_connect_line_ends_and_kind_change(server, chrome, tmp_path, hwp):
    path, page = empty(tmp_path, hwp, chrome, server)
    page.c.js("""(() => { editor.insertDrawn({type: 'rect', orig: [6000, 4000], m: [1,0,0,0,1,0], box: [0,0,6000,4000],
        line: {color: '#000000', width: 33, style: 'SOLID'}}, {pageIndex: 0, x: 30000, y: 30000, w: 6000, h: 4000});
      editor.insertDrawn({type: 'connectLine', orig: [8000, 3000], m: [1,0,0,0,1,0], connType: 'STRAIGHT_ONEWAY',
        line: {color: '#000000', width: 33, style: 'SOLID'}, points: [[0,0],[8000,3000]], start: null, end: null, ctrl: []},
        {pageIndex: 0, x: 12000, y: 15000, w: 8000, h: 3000}); })()""")
    page.save()
    line, rect = key_of(page, "connectLine"), key_of(page, "rect")
    before = ends_of(page, line)
    # drag the end handle onto the rectangle: it attaches to the nearest connection point
    page.c.js(f"editor.selectObject('{line}')")
    page.c.wait("document.querySelectorAll('.overlay circle.conn-end').length === 2")
    at = lambda x, y: page.c.js(f"""(() => {{ const r = editor.pageEls[0].getBoundingClientRect(), s = editor.scale();
      return [r.left + {x} * s, r.top + {y} * s]; }})()""")
    sx, sy = at(*before[1])
    tx, ty = at(30300, 32000)  # just inside the rectangle's left side
    steps = page.c.js("editor.undoStack.length")
    page.c.drag(sx, sy, tx, ty)
    assert page.c.js("editor.undoStack.length") == steps + 1
    oid = page.c.js(f"editor.itemOf('{rect}').oid")
    assert page.c.js(f"editor.itemOf('{line}').shape.end") == {"ref": oid, "idx": 1}
    close(ends_of(page, line), [before[0], [30000, 32000]])
    page.save()
    assert page.errors() == []
    saved = of_type(read_back(path, hwp), "connectLine")
    assert saved["shape"]["end"] == {"ref": oid, "idx": 1} and saved["shape"]["points"][1] == [saved["width"], saved["height"]]
    again = Page(chrome, server, path)
    close(ends_of(again, key_of(again, "connectLine")), [before[0], [30000, 32000]])
    # the dialog (keyboard): the kind, and a typed end point, which detaches
    page, line, rect = again, key_of(again, "connectLine"), key_of(again, "rect")
    oid = page.c.js(f"editor.itemOf('{rect}').oid")
    props(page, line, conn="STROKE_BOTH", end1_x="150", end1_y="40")
    page.save()
    assert page.errors() == []
    saved = of_type(read_back(path, hwp), "connectLine")
    assert saved["shape"]["connType"] == "STROKE_BOTH" and saved["shape"]["end"] is None
    close(ends_of(page, line)[1:], [[150 * 283.465, 40 * 283.465]], 200)
    page.c.js("editor.undo()")
    page.save()
    saved = of_type(read_back(path, hwp), "connectLine")
    assert saved["shape"]["connType"] == "STRAIGHT_ONEWAY" and saved["shape"]["end"] == {"ref": oid, "idx": 1}
    # moving the attached object takes the end along, and that is saved too
    page.c.js(f"(() => {{ const r = editor.objectRect('{rect}'); editor.placeObject('{rect}', r, r.x, r.y + 5000); }})()")
    page.save()
    again = Page(chrome, server, path)
    close(ends_of(again, key_of(again, "connectLine")), [before[0], [30000, 37000]], 200)


def test_captions_inside_a_group_are_exported(server, chrome, tmp_path):
    """A caption on an object inside a group (made here by hand: the editor does not group captioned objects)."""
    import io
    import zipfile

    from opendocs_hwp.export import FORMATS as EXPORTS

    path, page = make(chrome, server, tmp_path, False, "cap")
    group(page)
    page.save()
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    xml = parts["Contents/section0.xml"].decode()
    caption = ('<hp:caption side="BOTTOM" fullSz="0" width="8000" gap="850" lastWidth="9000"><hp:subList>'
               '<hp:p id="0" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>묶음 속 캡션</hp:t></hp:run></hp:p>'
               '</hp:subList></hp:caption>')
    at = xml.index("</hp:pic>")
    parts["Contents/section0.xml"] = (xml[:at] + caption + xml[at:]).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    for key in ("txt", "html", "md", "docx"):
        data = EXPORTS[key][3](out.getvalue())
        if key == "docx":
            data = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")
        assert "묶음 속 캡션" in (data.decode() if isinstance(data, bytes) else data), key


@FORMATS
def test_resize_then_turn_before_saving_keeps_the_size(server, chrome, tmp_path, hwp):
    path, page = make(chrome, server, tmp_path, hwp, "turn")
    pic = page.c.js(f"{KEYS}.find(c => editor.itemOf(c).kind === 'picture')")  # resized to 9000 x 4500, not saved
    page.c.js(f"editor.rotateObject('{pic}', {{angle: 30}})")
    before = page.c.js(TOPS)
    page.save()
    assert page.errors() == []
    same(before, Page(chrome, server, path).c.js(TOPS))
    (saved,) = pictures_of(read_back(path, hwp))
    assert list(saved["cur"]) == [9000, 4500]
