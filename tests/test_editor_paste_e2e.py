"""Copy and paste of objects in the browser (headless Chrome): the same document, table cells and text boxes, another
document tab, cut and paste, change tracking, refusals, and the saved files in both formats. Skipped when Chrome is not
installed."""

from __future__ import annotations

import io
import zipfile

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwpx.validate import validate_hwpx

import paste_lib as P
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

# a clipboard of the page's own: what onCopy writes, onPaste reads
CLIP = """window.clip = (() => { const data = new Map(); return {setData: (k, v) => data.set(k, v),
  getData: k => data.get(k) || '', files: []}; })(); window.notices = []; editor.onNotice = m => window.notices.push(m); 1"""


def copy(c, anchor, focus, *, cut=False):
    c.js(f"""(() => {{ editor.setSel({anchor}, {focus}); editor.onCopy({{preventDefault() {{}}, clipboardData: window.clip}},
      {str(cut).lower()}); return 1; }})()""")


def paste(c, at=None):
    if at:
        c.js(f"editor.setSel({at}, {at}); 1")
    c.js("editor.onPaste({preventDefault() {}, clipboardData: window.clip}); 1")


def pos(list_id: str, para: int, off: str | int = 0) -> str:
    if off == "end":
        return f"{{list: '{list_id}', para: {para}, off: editor.doc.sections[0].paragraphs[{para}].items.reduce(" \
               f"(n, i) => n + (i.t !== undefined ? i.t.length : 1), 0)}}"
    return f"{{list: '{list_id}', para: {para}, off: {off}}}"


KINDS = """(() => { const out = []; const walk = ps => { for (const p of ps) for (const it of p.items) {
  if (it.kind) out.push(it.kind); for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out.filter(k => !['secd', 'cold'].includes(k)); })()"""


def kinds(c) -> list[str]:
    return c.js(KINDS)


OBJECTS = 18  # controls of the copied paragraphs (the rich document also has a table at its end, not copied)


def open_rich(chrome, server, tmp_path, hwp):
    path, _ = P.rich_doc(server, tmp_path, hwp, "rich")
    page = Page(chrome, server, path)
    chrome.js(CLIP)
    return page, path


def saved(path, hwp) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    other = hwp_to_hwpx(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(other) if hwp else validate_hwp(other)) == []
    return load(data).export()


def check_copies(model: dict, times: int) -> None:
    """Every object of the rich document is there 1 + ``times`` times, with identities of its own."""
    top = [c for c in P.controls(model) if c["kind"] not in ("secd", "cold") and not (c["kind"] == "table" and not c.get("caption"))]
    count = lambda k: sum(1 for c in top if c["kind"] == k)
    n = 1 + times
    assert {k: count(k) for k in ("table", "equation", "ole", "form", "footnote", "endnote", "picture", "shape")} == {
        "table": n, "equation": n, "ole": 2 * n, "form": 2 * n, "footnote": 2 * n, "endnote": n, "picture": 2 * n,
        "shape": 4 * n}
    tids = [c["tid"] for c in top if c["kind"] == "table"]
    assert len(set(tids)) == n
    oids = [c["oid"] for c in top if c.get("oid")]
    assert len(set(oids)) == len(oids)
    names = [c["name"] for c in top if c["kind"] == "form"]
    assert len(set(names)) == len(names), names
    for conn in (c for c in top if c["kind"] == "shape" and c["shape"]["type"] == "connectLine"):
        assert {conn["shape"]["start"]["ref"], conn["shape"]["end"]["ref"]} <= set(oids)
    refs = [c["shape"]["start"]["ref"] for c in top if c.get("shape", {}).get("type") == "connectLine"]
    assert len(set(refs)) == n  # each copy is tied to its own rectangles
    tables = [c for c in top if c["kind"] == "table"]
    for t in tables:
        assert P.text_of(t["lists"][t["caption"]["list"]]["paragraphs"]).startswith("표 설명")
        assert [x["kind"] for x in P.walk(t["lists"][0]["paragraphs"])][:2] == ["picture", "footnote"]
    assert [c["chart"]["type"] for c in top if c["kind"] == "ole" and c.get("chart")] == ["col"] * n
    assert [P.text_of(c["lists"][0]["paragraphs"]) for c in top if c["kind"] == "shape" and c.get("lists")] == ["글상자 안|둘째"] * n


def parts(path, prefix):
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
        return [n for n in z.namelist() if n.startswith(prefix)]


@FORMATS
def test_copy_everything_and_paste_twice(server, chrome, tmp_path, hwp):
    page, path = open_rich(chrome, server, tmp_path, hwp)
    c = chrome
    before = kinds(c)
    last = c.js("editor.doc.sections[0].paragraphs.length") - 1
    copy(c, pos("s0", 1), pos("s0", 9, "end"))
    paste(c, pos("s0", last, "end"))
    once = kinds(c)
    assert len(once) == len(before) + OBJECTS
    paste(c)  # once more, behind the first copy
    assert len(kinds(c)) == len(before) + 2 * OBJECTS
    page.key("z", mod=True)
    assert kinds(c) == once
    page.key("z", mod=True, shift=True)
    assert len(kinds(c)) == len(before) + 2 * OBJECTS
    page.save()
    assert page.errors() == [] and c.js("window.notices") == []
    check_copies(saved(path, hwp), 2)
    if not hwp:
        assert len(parts(path, "Chart/")) == 3  # each chart has its own data
    # saving again, and after an undo past the save, keeps one of each identity
    page.key("z", mod=True)
    page.save()
    check_copies(saved(path, hwp), 1)
    page.key("z", mod=True, shift=True)
    page.save()
    check_copies(saved(path, hwp), 2)
    assert page.errors() == []


def item_key(c, para: int, index: int = 0) -> str:
    return c.js(f"editor.doc.sections[0].paragraphs[{para}].items[{index}].c")


def one_object(list_id: str, para: int, off: int = 0) -> tuple[str, str]:
    return pos(list_id, para, off), pos(list_id, para, off + 1)


def count(c, kind: str) -> int:
    return kinds(c).count(kind)


def in_list(c, list_id: str) -> list[str]:
    """The control kinds in one paragraph list ("<key>:<n>"), lists below included."""
    return c.js(f"""(async () => {{ const M = await import('/js/model.js'); const out = [];
      const walk = ps => {{ for (const p of ps) for (const it of p.items) {{ if (it.kind) out.push(it.kind);
        for (const l of it.lists || []) walk(l.paragraphs); }} }};
      walk(M.paragraphsOf(editor.doc, '{list_id}')); return out; }})()""")


# paragraphs of the rich document
TABLE, EQUATION, CHART, OLE, FORMS_P, NOTES, BOX, PICTURE, SHAPES = range(1, 10)


@FORMATS
def test_into_and_out_of_cells_and_text_boxes(server, chrome, tmp_path, hwp):
    page, path = open_rich(chrome, server, tmp_path, hwp)
    c = chrome
    table, box = item_key(c, TABLE), item_key(c, BOX)
    cell, inside = f"{table}:1", f"{box}:0"
    # every object from the body into an empty cell, and into the text box
    for k, para in enumerate((TABLE, EQUATION, CHART, OLE, PICTURE)):
        copy(c, *one_object("s0", para))
        paste(c, pos(cell, 0))
        paste(c, pos(inside, 1))
    copy(c, pos("s0", FORMS_P), pos("s0", FORMS_P, 2))
    paste(c, pos(cell, 0))
    paste(c, pos(inside, 1))
    copy(c, pos("s0", SHAPES), pos("s0", SHAPES, 3))
    paste(c, pos(cell, 0))
    for where in (cell, inside):
        got = in_list(c, where)
        for kind in ("table", "equation", "ole", "picture", "form"):
            assert kind in got, (where, kind, got)
    # from the cell (a picture with its footnote's cell text) and from the text box back into the body
    before = count(c, "picture")
    copy(c, pos(f"{table}:0", 0), f"""{{list: '{table}:0', para: 0, off: 4}}""")
    paste(c, pos("s0", NOTES, 0))
    assert count(c, "picture") == before + 1
    first = c.js(f"""(async () => {{ const M = await import('/js/model.js');
      return M.paragraphsOf(editor.doc, '{inside}')[1].items.findIndex(i => i.kind === 'equation'); }})()""")
    equations = count(c, "equation")
    off = c.js(f"""(async () => {{ const M = await import('/js/model.js');
      return M.offsetOfItem(M.paragraphsOf(editor.doc, '{inside}')[1], {first}); }})()""")
    copy(c, *one_object(inside, 1, off))
    paste(c, pos("s0", NOTES, 0))
    assert count(c, "equation") == equations + 1
    # the table with all it now holds (nested tables), once more
    tables = count(c, "table")
    copy(c, *one_object("s0", TABLE))
    paste(c, pos("s0", NOTES, 0))
    assert count(c, "table") >= tables + 2
    total = kinds(c)
    page.save()
    assert page.errors() == [] and c.js("window.notices") == []
    model = saved(path, hwp)
    assert sorted(x["kind"] for x in P.controls(model) if x["kind"] not in ("secd", "cold")) == sorted(total)


@FORMATS
def test_cut_moves_copy_keeps_what_was_copied_and_refusals(server, chrome, tmp_path, hwp):
    page, path = open_rich(chrome, server, tmp_path, hwp)
    c = chrome
    before = kinds(c)
    # cut and paste moves: nothing is added, and pasting again makes a copy
    key = item_key(c, TABLE)
    copy(c, *one_object("s0", TABLE), cut=True)
    paste(c, pos("s0", EQUATION, 0))
    assert sorted(kinds(c)) == sorted(before) and key in c.js("JSON.stringify(editor.doc)")
    paste(c)
    assert count(c, "table") == before.count("table") + 1
    page.key("z", mod=True)
    # copied, then changed and deleted: the paste gives what was copied
    copy(c, *one_object("s0", BOX))
    box = item_key(c, BOX)
    c.js(f"editor.setSel({pos(box + ':0', 0)}, {pos(box + ':0', 0)}); editor.insertText('바뀐 '); 1")
    page.save()
    c.js(f"editor.setSel({pos('s0', BOX, 0)}, {pos('s0', BOX, 1)}); 1")
    page.key("Delete")
    page.save()
    assert count(c, "shape") == before.count("shape") - 1
    paste(c, pos("s0", PICTURE, 0))
    page.save()
    model = saved(path, hwp)
    boxes = [x for x in P.controls(model) if x["kind"] == "shape" and x.get("lists")]
    assert [P.text_of(b["lists"][0]["paragraphs"]) for b in boxes] == ["글상자 안|둘째"]
    # a footnote does not go into a footnote
    note = c.js(f"editor.doc.sections[0].paragraphs[{NOTES}].items.find(i => i.kind === 'footnote').c")
    off = c.js(f"""(async () => {{ const M = await import('/js/model.js'); const p = editor.doc.sections[0].paragraphs[{NOTES}];
      return M.offsetOfItem(p, p.items.findIndex(i => i.kind === 'footnote')); }})()""")
    copy(c, *one_object("s0", NOTES, off))
    now = kinds(c)
    paste(c, pos(note + ":0", 0, 1))
    assert kinds(c) == now and "각주" in c.js("window.notices[window.notices.length - 1]")
    assert page.errors() == []


@FORMATS
def test_recording_marks_the_copy_as_inserted(server, chrome, tmp_path, hwp):
    page, path = open_rich(chrome, server, tmp_path, hwp)
    c = chrome
    c.js("editor.trackAuthor = '시험'; editor.recording = true; 1")
    copy(c, *one_object("s0", PICTURE))
    paste(c, pos("s0", EQUATION, 0))
    states = c.js(f"""(async () => {{ const T = await import('/js/trackmodel.js'); const p = editor.doc.sections[0].paragraphs[{EQUATION}];
      const st = T.itemStates(p); return p.items.map((it, i) => [it.kind, st[i].ins.length > 0, st[i].del.length > 0])
      .filter(x => x[0] === 'picture' || x[0] === 'equation'); }})()""")
    assert states == [["picture", True, False], ["equation", False, False]]
    # cut while recording, then pasted: the object moves (one copy of it stays)
    n = count(c, "picture")
    copy(c, *one_object("s0", CHART), cut=True)
    paste(c, pos("s0", OLE, 0))
    assert count(c, "ole") == 2 and count(c, "picture") == n
    assert page.errors() == []


@pytest.mark.parametrize("to_hwp", [False, True], ids=["to-hwpx", "to-hwp"])
def test_paste_into_another_document(server, chrome, tmp_path, to_hwp):
    path, _ = P.rich_doc(server, tmp_path, False, "from")
    other = P.make_file(tmp_path, to_hwp, "to")
    try:
        chrome.js("sessionStorage.removeItem('opendocs-tabs'); 1")
    except Exception:  # noqa: BLE001 - about:blank has no storage
        pass
    page = Page(chrome, server, path)
    c = chrome
    c.js(CLIP)
    source = c.js("editor.docId")
    copy(c, pos("s0", 1), pos("s0", SHAPES, "end"))
    c.js(f"appApi.openPath({str(other)!r}); 1")
    c.wait(f"editor.docId !== '{source}' && !!editor.layout && document.querySelectorAll('#doctabs .dtab').length === 2")
    # the tab the copy came from may be closed: the server has what was copied
    c.js(f"document.querySelector('#doctabs .dtab[data-id=\"{source}\"] .dt-close').click(); 1")
    c.wait("document.querySelectorAll('#doctabs .dtab').length === 1")
    c.js("window.notices = []; editor.onNotice = m => window.notices.push(m); 1")
    before = kinds(c)
    last = c.js("editor.doc.sections[0].paragraphs.length") - 1
    paste(c, pos("s0", last, 0))
    c.wait("editor.doc.sections[0].paragraphs.length > %d" % (last + 5))
    assert len(kinds(c)) == len(before) + OBJECTS, (kinds(c), c.js("window.notices"))
    page.key("z", mod=True)
    assert kinds(c) == before
    page.key("z", mod=True, shift=True)
    paste(c, pos("s0", 0, 0))  # twice
    c.wait(f"({KINDS}).length === {len(before) + 2 * OBJECTS}")
    page.save()
    assert page.errors() == []
    model = saved(other, to_hwp)
    got = [x for x in P.controls(model) if x["kind"] not in ("secd", "cold")]
    assert len(got) == len(before) + 2 * OBJECTS
    top = [x for x in got if x["kind"] == "shape" and x["shape"]["type"] == "connectLine"]
    oids = [x["oid"] for x in got if x.get("oid")]
    assert len(set(oids)) == len(oids) and all(x["shape"]["start"]["ref"] in oids for x in top) and len(top) == 2
    assert [x["chart"]["type"] for x in got if x["kind"] == "ole" and x.get("chart")] == ["col", "col"]
    loaded = load(other.read_bytes())
    loaded.export()
    for x in got:
        if x["kind"] == "picture":
            assert loaded.binary(x["src"])[0][:4] == b"\x89PNG"
        if x["kind"] == "ole" and not x.get("chart"):
            assert loaded.ole_item_bytes(x["src"][4:])


@FORMATS
def test_copy_of_the_selected_object_and_of_a_linked_chart(server, chrome, tmp_path, hwp):
    page, path = open_rich(chrome, server, tmp_path, hwp)
    c = chrome
    # 선택한 개체를 복사해 그대로 붙이면 하나가 더 생긴다 (the selected one is not replaced)
    c.js(f"editor.selectPicture('{item_key(c, PICTURE)}'); 1")
    n = count(c, "picture")
    c.js("editor.onCopy({preventDefault() {}, clipboardData: window.clip}); 1")
    paste(c)
    paste(c)
    assert count(c, "picture") == n + 2
    # a chart copied with its table follows the copy; alone it keeps following the table it followed
    c.js(f"""(async () => {{ const M = await import('/js/model.js'); const p = editor.doc.sections[0].paragraphs[{CHART}];
      const it = p.items[0]; const chart = {{...it.chart, link: {{table: 7000001, r0: 0, c0: 0, r1: 1, c1: 1, byRow: false}}}};
      editor.commit(M.withPara(editor.doc, 's0', {CHART}, {{...p, items: [{{...it, chart}}]}}), editor.sel); return 1; }})()""")
    copy(c, pos("s0", TABLE), pos("s0", CHART, 1))
    last = c.js("editor.doc.sections[0].paragraphs.length") - 1
    paste(c, pos("s0", last, "end"))
    copy(c, *one_object("s0", CHART))
    paste(c, pos("s0", BOX, 0))
    page.save()
    assert page.errors() == []
    got = P.controls(saved(path, hwp))
    links = sorted(x["chart"]["link"]["table"] for x in got if x["kind"] == "ole" and x.get("chart"))
    tids = sorted(x["tid"] for x in got if x["kind"] == "table" and x.get("caption"))
    assert len(tids) == 2 and len(links) == 3 and set(links) == set(tids) and links.count(7000001) == 2


@FORMATS
def test_page_duplication_copies_every_kind(server, chrome, tmp_path, hwp):
    page, path = open_rich(chrome, server, tmp_path, hwp)
    c = chrome
    before = count(c, "footnote"), count(c, "ole"), count(c, "form"), count(c, "shape")
    c.js(f"editor.setSel({pos('s0', TABLE)}, {pos('s0', TABLE)}); window.__r = undefined; "
         "editor.duplicatePageContent().then(r => window.__r = r); 1")
    c.wait("window.__r !== undefined")
    assert c.js("window.__r") is True
    assert count(c, "ole") > before[1] and count(c, "form") > before[2] and count(c, "footnote") > before[0]
    total = kinds(c)
    page.save()
    assert page.errors() == []
    model = saved(path, hwp)
    assert sorted(x["kind"] for x in P.controls(model) if x["kind"] not in ("secd", "cold")) == sorted(total)
    oids = [x["oid"] for x in P.controls(model) if x.get("oid")]
    assert len(set(oids)) == len(oids)


def test_hostile_clipboard(server, chrome, tmp_path):
    page, _ = open_rich(chrome, server, tmp_path, False)
    c = chrome
    before = c.js("JSON.stringify(editor.doc.sections)")
    for raw in ("not json", "null", '{"chunks": 5}', '{"doc": "x", "chunks": [[{"kind": "table", "cs": 0, "lists": [{}]}]]}',
                '{"clip": "../../x"}', '{"chunks": [[{"t": 1, "cs": -1}]]}'):
        c.js(f"""editor.onPaste({{preventDefault() {{}}, clipboardData: {{files: [],
          getData: k => k === 'application/x-opendocs-hwp' ? {raw!r} : ''}}}}); 1""")
    assert c.js("JSON.stringify(editor.doc.sections)") == before
    # another page's entry that names this document but not its secret is not taken: the plain text is pasted
    c.js("""(() => { const raw = JSON.stringify({doc: editor.docId, origin: 'guess', shapes: 1,
      chunks: [[{kind: 'table', cs: 0, c: 'x1'}]], paraShapes: [{ps: 0, st: 0}]});
      editor.setSel(editor.firstPos('s0'), editor.firstPos('s0'));
      editor.onPaste({preventDefault() {}, clipboardData: {files: [], getData: k => k === 'text/plain' ? '바깥 글'
        : k === 'application/x-opendocs-hwp' ? raw : ''}}); return 1; })()""")
    assert "바깥 글" in page.texts()[0] and count(c, "table") == 2
    assert page.errors() == []
