"""글상자 연결 in the browser: the command and picking a box, the text flowing from box to box, caret and selection
across the boxes, resizing, deleting and cutting boxes of a chain, undo, save and reopen. Skipped when Chrome is not
installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_insertfile_e2e import close_report, insert_with
from test_editor_objects import new_shape, pos, shapes_of
from test_editor_ole import with_items
from test_editor_tables import open_doc, para, save

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

TEXT = " ".join(f"낱말{k:02d}" for k in range(1, 25))


def box(tmp: str, x: int, paragraphs: list[str], *, y: int = 6000, width: int = 8000, height: int = 4000) -> dict:
    it = new_shape("textbox", tmp, width=width, height=height, pos=pos(horzOffset=x, vertOffset=y))
    it["lists"][0]["vAlign"] = "TOP"
    it["lists"][0]["paragraphs"] = [para(t, f"{tmp}p{k}") for k, t in enumerate(paragraphs)]
    return it


def make(server, tmp_path, *boxes, name: str = "linked", hwp: bool = False):  # noqa: F811
    path = tmp_path / f"{name}.{'hwp' if hwp else 'hwpx'}"
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단")
    doc.add_paragraph("둘째 문단")
    path.write_bytes(doc.to_hwp_bytes() if hwp else doc.to_bytes())
    opened = open_doc(server, path)
    save(server, opened, with_items(opened, *boxes))
    return path


# What the drawn layout shows: per box (in document order) its lines as [paragraph, start, end], and the chain.
SHOWN = """(async () => {
  const L = await import('/js/layout.js');
  const C = await import('/js/linkbox.js');
  const chains = C.chainsOf(editor.doc).chains.map(c => c.map(b => b.ctrl));
  const out = {chains, boxes: [], text: {}};
  const boxes = [];
  for (const s of editor.doc.sections) for (const p of s.paragraphs) for (const it of p.items) if (it.shape?.text) boxes.push(it.c);
  const lines = [];
  editor.layout.pages.forEach((pg, pageIndex) => { for (const e of L.flatten(pg, editor.env)) if (e.k === 'line') lines.push({...e, pageIndex}); });
  for (const c of boxes) {
    const mine = lines.filter(e => (e.chain ? e.chain === c : e.list.startsWith(c + ':')));
    out.boxes.push({ctrl: c, lines: mine.map(e => [e.pi, e.line.start, e.line.end]), page: mine[0]?.pageIndex ?? null});
  }
  return out;
})()"""


def shown(c) -> dict:
    return c.js(SHOWN)


def ctrls(c) -> list[str]:
    return [b["ctrl"] for b in shown(c)["boxes"]]


def select(c, ctrl: str) -> None:
    c.js(f"editor.selectObject({ctrl!r}); editor.focus(); 1")


def link(c, a: str, b: str) -> bool:
    select(c, a)
    c.js("registry.run('format.textbox.link'); 1")
    return c.js(f"editor.linkTo({b!r})")


def head_text(c, head: str) -> list[str]:
    return c.js(f"""editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(it => it.c === {head!r})
        .flatMap(it => it.lists[0].paragraphs.map(q => q.items.map(i => i.t ?? '').join('')))""")


def box_point(c, ctrl: str, fx: float = 0.5, fy: float = 0.5) -> list[float]:
    return c.js(f"""(() => {{ const r = editor.objectRect({ctrl!r}); const s = editor.scale();
      const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return [el.left + (r.x + r.w * {fx}) * s, el.top + (r.y + r.h * {fy}) * s]; }})()""")


def opened(chrome, server, tmp_path, *boxes):  # noqa: F811
    path = make(server, tmp_path, *boxes)
    return path, Page(chrome, server, path)


def saved_links(path) -> list:
    return [b["shape"]["text"].get("link") for b in shapes_of(load(path.read_bytes()).export())]


def test_link_flows_the_text_undoes_in_one_step_and_saves(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]))
    c = page.c
    a, b = ctrls(c)
    before = shown(c)
    n = len(before["boxes"][0]["lines"])
    assert n > 2 and before["boxes"][1]["lines"] == [[0, 0, 0]] and before["chains"] == []
    assert link(c, a, b)
    after = shown(c)
    first, second = after["boxes"][0]["lines"], after["boxes"][1]["lines"]
    assert after["chains"] == [[a, b]]
    assert first and second and len(first) + len(second) == n
    assert first[-1][2] == second[0][1]  # the second box goes on where the first one stops
    assert head_text(c, a) == [TEXT]
    c.js("editor.undo(); 1")
    assert shown(c) == before
    c.js("editor.redo(); 1")
    assert shown(c) == after
    page.save()
    assert page.errors() == []
    assert saved_links(path) == [{"id": 1, "next": 2}, {"id": 2, "next": 0}]
    again = Page(chrome, server, path)
    assert [x["lines"] for x in shown(again.c)["boxes"]] == [first, second]


def test_clicking_the_second_box_links_and_the_keyboard_does_too(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]), box("d", 23000, [""]))
    c = page.c
    a, b, d = ctrls(c)
    select(c, a)
    c.js("registry.run('format.textbox.link'); 1")
    assert c.js("!!editor.linkPick")
    c.click(*box_point(c, b))  # the inside of the box counts
    assert shown(c)["chains"] == [[a, b]] and c.js("!editor.linkPick")
    # keyboard: from the second box, Tab chooses the only box left, Enter links it
    select(c, b)
    c.js("registry.run('format.textbox.link'); 1")
    page.key("Tab")
    assert c.js("editor.selectedObject().item.c") == d
    page.key("Enter")
    assert shown(c)["chains"] == [[a, b, d]]
    select(c, a)
    assert not c.js("registry.isEnabled(registry.get('format.textbox.link'))")  # it has a next box already
    assert c.js("registry.isEnabled(registry.get('format.textbox.unlink'))")
    # Esc leaves the picking without a change
    c.js("editor.undo(); editor.undo(); 1")
    select(c, a)
    c.js("registry.run('format.textbox.link'); 1")
    page.key("Escape")
    assert c.js("!editor.linkPick") and shown(c)["chains"] == [] and c.js("editor.selectedObject().item.c") == a
    assert page.errors() == []


def test_refusals(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, ["글"]), box("d", 23000, [""]))
    c = page.c
    a, b, d = ctrls(c)
    why = lambda f, t: c.js(f"(async () => (await import('/js/linkbox.js')).linkRefusal(editor.doc, {f!r}, {t!r}))()")  # noqa: E731
    assert "비어" in why(a, b)
    assert "같은" in why(a, a)
    assert why(a, d) is None
    assert link(c, a, d)
    assert "이미" in why(b, d)  # linked already
    assert "이미" in why(a, b)
    assert "고리" in why(d, a)
    c.js(f"editor.setObject({d!r}, {{textDir: 'VERTICAL'}}); 1")  # not in a chain
    assert "textDir" not in c.js(f"JSON.stringify(editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.c === {d!r}).lists[0])")
    c.js("editor.undo(); 1")
    c.js(f"editor.setObject({d!r}, {{textDir: 'VERTICAL'}}); 1")
    assert "글자 방향" in why(a, d)


def test_caret_selection_and_typing_across_the_boxes(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT, "둘째 문단"]), box("b", 12000, [""], width=10000, height=20000))
    c = page.c
    a, b = ctrls(c)
    assert link(c, a, b)
    lines = [x["lines"] for x in shown(c)["boxes"]]
    last_a, first_b = lines[0][-1], lines[1][0]
    rec = "editor.caretBoxRecord()"
    # down from the last line of the first box lands in the second box
    c.js(f"editor.setSel({{list: '{a}:0', para: 0, off: {last_a[1]}}}); editor.focus(); 1")
    assert c.js(f"{rec}.chain") == a
    page.key("ArrowDown")
    assert c.js(f"{rec}.chain") == b and c.js("editor.sel.focus.off") == first_b[1]
    page.key("ArrowUp")
    assert c.js(f"{rec}.chain") == a and c.js("editor.sel.focus.off") == last_a[1]
    # Home and End stay on the line, in its box
    c.js(f"editor.setSel({{list: '{a}:0', para: 0, off: {first_b[1] + 2}}}); 1")
    page.key("Home")
    assert c.js("editor.sel.focus.off") == first_b[1] and c.js(f"{rec}.chain") == b
    page.key("End")
    assert c.js(f"{rec}.chain") == b and c.js("editor.sel.focus.off") > first_b[1]
    assert c.js("editor.status().link") == {"k": 2, "n": 2, "over": False}
    # ArrowRight at the end of the first box goes on into the second
    c.js(f"editor.setSel({{list: '{a}:0', para: 0, off: {first_b[1] - 1}}}); 1")
    page.key("ArrowRight")
    page.key("ArrowRight")
    assert c.js(f"{rec}.chain") == b
    # a selection from one box into the other paints rectangles in both
    c.js(f"editor.setSel({{list: '{a}:0', para: 0, off: 0}}, {{list: '{a}:0', para: 1, off: 2}}); 1")
    rects = c.js("editor.selectionRects().map(r => Math.round(r.x))")
    assert min(rects) < max(rects) - 2000
    # a click in the second box puts the caret into the flow; a click below its text goes to the end of its last line
    page.click(*box_point(c, b, 0.3, 0.1))
    assert c.js("editor.sel.focus.list") == f"{a}:0" and c.js(f"{rec}.chain") == b
    page.click(*box_point(c, b, 0.9, 0.9))
    assert c.js("[editor.sel.focus.para, editor.sel.focus.off]") == [1, len("둘째 문단")]
    # typing there edits the one flow; Esc selects the box that shows the caret
    c.type("!")
    assert head_text(c, a)[1] == "둘째 문단!"
    page.key("Escape")
    assert c.js("editor.selectedObject().item.c") == b
    assert page.errors() == []


def test_a_click_in_a_box_without_text_goes_to_the_end(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, ["짧다"]), box("b", 12000, [""]))
    c = page.c
    a, b = ctrls(c)
    assert link(c, a, b)
    c.js("editor.setSel(editor.firstPos('s0')); 1")
    page.click(*box_point(c, b))
    assert c.js("editor.sel.focus") == {"list": f"{a}:0", "para": 0, "off": 2}


def test_typing_and_resizing_reflow_and_the_last_box_overflows(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, ["가"]), box("b", 12000, [""]))
    c = page.c
    a, b = ctrls(c)
    assert link(c, a, b)
    assert shown(c)["boxes"][1]["lines"] == []
    c.js(f"editor.setSel(editor.lastPos('{a}:0')); editor.focus(); 1")
    c.type(" " + TEXT)
    two = shown(c)["boxes"]
    assert two[1]["lines"]
    assert c.js("editor.status().link.over") is True
    c.js(f"editor.setObject({a!r}, {{height: 30000}}); 1")
    assert shown(c)["boxes"][1]["lines"] == []
    c.js("editor.undo(); 1")
    assert shown(c)["boxes"] == two
    c.js(f"editor.setObject({a!r}, {{width: 16000}}); 1")
    wide = shown(c)["boxes"]
    assert wide[0]["lines"][0][2] > two[0]["lines"][0][2]
    # a box too low for any line passes the text on
    c.js(f"editor.setObject({a!r}, {{height: 800}}); 1")
    low = shown(c)["boxes"]
    assert low[0]["lines"] == [] and low[1]["lines"][0][:2] == [0, 0]
    assert page.errors() == []


def test_unlink_delete_and_cut_keep_the_text(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]), box("d", 23000, [""]))
    c = page.c
    a, b, d = ctrls(c)
    assert link(c, a, b) and link(c, b, d)
    three = shown(c)
    select(c, b)
    c.js("registry.run('format.textbox.unlink'); 1")
    assert shown(c)["chains"] == [[a, b]] and head_text(c, a) == [TEXT]
    c.js("editor.undo(); 1")
    assert shown(c) == three
    # deleting the middle box links its neighbours
    select(c, b)
    page.key("Delete")
    assert shown(c)["chains"] == [[a, d]] and head_text(c, a) == [TEXT]
    c.js("editor.undo(); 1")
    # deleting the first box passes the text on
    select(c, a)
    page.key("Delete")
    assert shown(c)["chains"] == [[b, d]] and head_text(c, b) == [TEXT]
    c.js("editor.undo(); 1")
    assert shown(c) == three
    # deleting all but one leaves a plain box with the text
    select(c, a)
    page.key("Delete")
    select(c, d)
    page.key("Delete")
    assert shown(c)["chains"] == [] and head_text(c, b) == [TEXT]
    assert "link" not in c.js(f"JSON.stringify(editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.c === {b!r}))")
    c.js("editor.undo(); editor.undo(); 1")
    # cutting the first box: the text stays with the chain, the pasted box is empty and unlinked
    select(c, a)
    clip = c.js("""(() => { const data = {}; editor.onCopy({clipboardData: {setData: (t, v) => { data[t] = v; }}, preventDefault() {}}, true); return data; })()""")
    assert shown(c)["chains"] == [[b, d]] and head_text(c, b) == [TEXT]
    assert TEXT.split()[0] not in clip["text/plain"] and '"link"' not in "".join(clip.values())
    page.save()
    assert page.errors() == []
    got = shapes_of(load(path.read_bytes()).export())
    assert [bool(g["shape"]["text"].get("link")) for g in got] == [True, True]
    words = [t["t"] for g in got for p in g["lists"][0]["paragraphs"] for t in p["items"] if "t" in t]
    assert words == [TEXT]  # all the text once, in the box that is the head now


def test_copying_a_linked_box_copies_its_text_without_the_link(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]))
    c = page.c
    a, b = ctrls(c)
    assert link(c, a, b)
    select(c, a)
    clip = c.js("""(() => { const data = {}; editor.onCopy({clipboardData: {setData: (t, v) => { data[t] = v; }}, preventDefault() {}}); return data; })()""")
    assert '"link"' not in "".join(clip.values()) and "낱말01" in "".join(clip.values())
    assert shown(c)["chains"] == [[a, b]]


def test_boxes_on_different_pages(server, chrome, tmp_path):  # noqa: F811
    path = tmp_path / "pages.hwpx"
    doc = HwpxDocument()
    for k in range(60):
        doc.add_paragraph(f"문단 {k}")
    doc.save(path)
    opened_doc = open_doc(server, path)
    model = with_items(opened_doc, box("b", 500, [""], height=20000), at=1)
    host = para(tmp="far")
    host["items"] = [box("a", 500, [TEXT])]
    model["sections"][0]["paragraphs"].insert(55, host)
    save(server, opened_doc, model)
    page = Page(chrome, server, path)
    c = page.c
    b, a = ctrls(c)  # the second box lies on an earlier page than the first
    assert link(c, a, b)
    got = shown(c)["boxes"]
    assert got[0]["page"] == 0 and got[1]["page"] == 1
    c.js(f"editor.setSel(editor.firstPos('{a}:0')); editor.focus(); 1")
    for _ in range(4):
        page.key("ArrowDown")
    assert c.js("editor.caretBoxRecord().chain") == b and c.js("editor.status().page") == 1
    assert page.errors() == []


def test_an_edit_gives_the_same_layout_as_from_scratch(server, chrome, tmp_path):  # noqa: F811
    path = tmp_path / "inc.hwpx"
    doc = HwpxDocument()
    for k in range(80):
        doc.add_paragraph(f"문단 {k} " + "가나다 " * 5)
    doc.save(path)
    opened_doc = open_doc(server, path)
    model = with_items(opened_doc, box("a", 500, [TEXT]), at=70)
    host = para(tmp="early")
    host["items"] = [box("b", 12000, [""], height=20000)]
    model["sections"][0]["paragraphs"].insert(1, host)
    save(server, opened_doc, model)
    page = Page(chrome, server, path)
    c = page.c
    b, a = ctrls(c)
    assert link(c, a, b)
    same = """(async () => { const L = await import('/js/layout.js');
      const sig = layout => layout.pages.map((pg, i) => L.flatten(pg, editor.env).filter(e => e.k === 'line')
        .map(e => `${i}:${e.list}:${e.pi}:${e.line.start}-${e.line.end}@${Math.round(e.x)},${Math.round(e.y)}`).join('|')).join('\\n');
      const inc = sig(editor.layout);
      return inc === sig(L.layoutDocument(editor.doc, L.makeEnv(editor.doc, {binUrl: editor.binUrl}))); })()"""
    for script in (f"editor.setSel(editor.lastPos('{a}:0')); editor.insertText(' 덧붙인 낱말 여럿을 더 씁니다'); 1",
                   "editor.setSel(editor.lastPos('s0')); editor.insertText('끝에 씁니다'); 1",
                   f"editor.setSel(editor.firstPos('{a}:0')); editor.insertText('앞에 '); 1",
                   f"editor.setObject({b!r}, {{width: 5000}}); 1", "editor.undo(); 1"):
        c.js(script)
        assert c.js(same), script
    assert page.errors() == []


def test_a_chain_in_an_hwp_document(server, chrome, tmp_path):  # noqa: F811
    path = make(server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]), box("d", 23000, [""]), hwp=True)
    page = Page(chrome, server, path)
    c = page.c
    a, b, d = ctrls(c)
    assert link(c, a, b) and link(c, b, d)
    assert shown(c)["chains"] == [[a, b, d]] and shown(c)["boxes"][1]["lines"]
    page.save()
    assert page.errors() == []
    assert saved_links(path) == [{"id": 1, "next": 2}, {"id": 2, "next": 3}, {"id": 3, "next": 0}]
    again = Page(chrome, server, path)
    c = again.c
    a, b, d = ctrls(c)
    assert shown(c)["chains"] == [[a, b, d]]
    select(c, b)
    c.js("editor.unlinkBox(); 1")
    assert shown(c)["chains"] == [[a, b]]
    again.save()
    assert again.errors() == []
    assert saved_links(path) == [{"id": 1, "next": 2}, {"id": 2, "next": 0}, None]


def test_a_box_without_its_own_number_does_not_link(server, chrome, tmp_path):  # noqa: F811
    head, tail = box("a", 500, [TEXT]), box("b", 12000, [""])
    head["shape"]["text"]["link"], tail["shape"]["text"]["link"] = {"id": 0, "next": 2}, {"id": 2, "next": 0}
    _path, page = opened(chrome, server, tmp_path, head, tail)
    assert shown(page.c)["chains"] == [] and not shown(page.c)["boxes"][1]["lines"][0][2]


def test_an_inserted_document_keeps_its_chain_apart(server, chrome, tmp_path):  # noqa: F811
    other = make(server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]), name="other")
    theirs = Page(chrome, server, other)
    assert link(theirs.c, *ctrls(theirs.c))
    theirs.save()
    path = make(server, tmp_path, box("a", 500, ["여기 상자"], y=20000), box("b", 12000, [""], y=20000))
    page = Page(chrome, server, path)
    c = page.c
    assert link(c, *ctrls(c))
    c.js("editor.selectObject(null); editor.setSel(editor.lastPos('s0')); 1")  # (a selected box would be replaced)
    insert_with(page, other)
    close_report(page)
    chains = shown(c)["chains"]
    assert [len(x) for x in chains] == [2, 2]
    page.save()
    assert page.errors() == []
    ids = [x["id"] for x in saved_links(path)]
    assert len(ids) == 4 and len(set(ids)) == 4


def test_tables_numbering_vertical_and_inline_boxes(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, ["머리", "하나", "둘", "셋"]), box("b", 12000, [""], height=30000))
    c = page.c
    a, b = ctrls(c)
    # a table in the flow moves to the box it fits in, whole
    c.js(f"editor.setSel(editor.lastPos('{a}:0')); editor.insertTable(3, 2); 1")
    assert link(c, a, b)
    where = c.js(f"""(async () => {{ const L = await import('/js/layout.js');
      return [...L.indexLines(editor.layout).cells.values()].map(([q]) => q.y); }})()""")
    assert len(where) == 6 and min(where) >= c.js(f"editor.objectRect({b!r}).y")
    # numbering goes on across the boxes
    c.js(f"editor.setSel(editor.firstPos('{a}:0'), editor.lastPos('{a}:0')); registry.run('format.number'); 1")
    heads = c.js(f"""(async () => {{ const L = await import('/js/layout.js');
      return [0, 1, 2, 3, 4].map(k => L.indexLines(editor.layout).byPara.get('{a}:0#' + k)?.[0]).filter(Boolean)
        .map(r => [r.line.prefix?.text, r.chain]); }})()""")
    assert [h for h, _ in heads if h][:4] == ["1.", "2.", "3.", "4."] and len({box_ for _, box_ in heads}) == 2
    c.js("editor.undo(); editor.undo(); editor.undo(); 1")
    # vertical boxes: both of the same direction, the text goes on in the left column of the next box
    c.js(f"editor.setObject({a!r}, {{textDir: 'VERTICAL'}}); editor.setObject({b!r}, {{textDir: 'VERTICAL'}}); "
         f"editor.setSel(editor.lastPos('{a}:0')); editor.insertText(' ' + {TEXT!r}); 1")
    assert link(c, a, b)
    got = shown(c)["boxes"]
    assert got[0]["lines"] and got[1]["lines"]
    # inline boxes take part like floating ones
    c.js(f"editor.setObject({b!r}, {{inline: true}}); 1")
    assert shown(c)["chains"] == [[a, b]] and shown(c)["boxes"][1]["lines"]
    page.save()
    assert page.errors() == []
    assert [bool(x) for x in saved_links(path)] == [True, True]


def test_a_paragraph_is_split_at_the_width_of_each_box(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""], width=20000, height=30000))
    c = page.c
    a, b = ctrls(c)
    assert link(c, a, b)
    widths = c.js(f"""(async () => {{ const L = await import('/js/layout.js');
      return L.indexLines(editor.layout).byPara.get('{a}:0#0').map(r => [r.chain, r.line.avail]); }})()""")
    assert {w for k, w in widths if k == a} == {8000 - 566} and {w for k, w in widths if k == b} == {20000 - 566}


# What must hold after any operation: an incremental layout equals a full one, every character of a chain is in exactly
# one line, and the boxes a chain goes on in stay empty.
CHECK = """(async () => {
  const L = await import('/js/layout.js');
  const C = await import('/js/linkbox.js');
  const M = await import('/js/model.js');
  const bad = [];
  const sig = layout => layout.pages.map((pg, i) => L.flatten(pg, editor.env).filter(e => e.k === 'line')
    .map(e => `${i}:${e.list}:${e.pi}:${e.line.start}-${e.line.end}:${e.chain || ''}@${Math.round(e.x)},${Math.round(e.y)}`).join('|')).join('\\n');
  const inc = sig(editor.layout);
  if (inc !== sig(L.layoutDocument(editor.doc, L.makeEnv(editor.doc, {binUrl: editor.binUrl})))) bad.push('incremental');
  for (const chain of C.chainsOf(editor.doc).chains) {
    if (chain.slice(1).some(b => !C.emptyList(b.lst))) bad.push('follower not empty');
    chain[0].lst.paragraphs.forEach((p, pi) => {
      const recs = L.indexLines(editor.layout).byPara.get(`${chain[0].list}#${pi}`) || [];
      let at = 0;
      for (const r of recs) { if (r.line.start !== at) bad.push(`gap ${pi} ${at} ${r.line.start}`); at = r.line.end; }
      if (at !== M.paraLen(p)) bad.push(`not all of paragraph ${pi}: ${at}/${M.paraLen(p)}`);
    });
  }
  return bad;
})()"""


def test_random_operations_on_chains(server, chrome, tmp_path):  # noqa: F811
    import random

    boxes = [box("a", 500, [TEXT, "둘째 문단"], y=6000), box("b", 12000, [""], width=10000), box("d", 24000, [""], width=6000, height=6000),
             box("e", 500, [""], y=20000, width=12000), box("f", 16000, ["따로 있는 글"], y=20000)]
    path, page = opened(chrome, server, tmp_path, *boxes)
    c = page.c
    rng = random.Random(7)
    lengths = []
    for step in range(120):
        alive = ctrls(c)
        heads = c.js("(async () => (await import('/js/linkbox.js')).chainsOf(editor.doc).chains.map(x => x[0].list))()")
        op = rng.choice(["link", "link", "link", "link", "link", "unlink", "type", "type", "enter", "size", "delete", "undo", "undo", "redo", "back"])
        if not alive:
            op = "undo"
        if op == "link":
            c.js(f"""(async () => {{ const C = await import('/js/linkbox.js'); const ids = {alive!r};
              const pairs = ids.flatMap(a => ids.filter(b => !C.linkRefusal(editor.doc, a, b)).map(b => [a, b]));
              if (!pairs.length) return;
              const [a, b] = pairs[{rng.randrange(1000)} % pairs.length]; editor.linkPick = {{from: a}}; editor.linkTo(b); }})()""")
        elif op == "unlink" and alive:
            select(c, rng.choice(alive))
            c.js("editor.linkState().canUnlink && editor.unlinkBox(); 1")
        elif op in ("type", "enter", "back") and heads:
            a = rng.choice(heads)
            script = {"type": f"editor.insertText({rng.choice(['가', ' 여러 낱말을 덧붙입니다 ', 'abc def'])!r})",
                      "enter": "editor.splitParagraph()", "back": "editor.backspace()"}[op]
            where = rng.choice(["firstPos", "lastPos"])
            c.js(f"editor.setSel(editor.{where}({a!r})); {script}; 1")
        elif op == "size" and alive:
            c.js(f"editor.setObject({rng.choice(alive)!r}, {{height: {rng.choice([800, 3000, 6000, 15000])}, "
                 f"width: {rng.choice([3000, 8000, 14000])}}}); 1")
        elif op == "delete" and len(alive) > 2:
            select(c, rng.choice(alive))
            page.key("Delete")
        elif op == "undo":
            c.js("editor.undo(); 1")
        elif op == "redo":
            c.js("editor.redo(); 1")
        assert c.js(CHECK) == [], (step, op)
        lengths += c.js("(async () => (await import('/js/linkbox.js')).chainsOf(editor.doc).chains.map(x => x.length))()")
    assert max(lengths) >= 3 and len(lengths) > 40, lengths  # (the run did build chains)
    assert page.errors() == []
    page.save()
    assert page.errors() == []


def test_linking_while_recording_changes(server, chrome, tmp_path):  # noqa: F811
    path, page = opened(chrome, server, tmp_path, box("a", 500, [TEXT]), box("b", 12000, [""]))
    c = page.c
    a, b = ctrls(c)
    c.js("editor.recording = true; 1")  # (the command asks for the author's name first)
    assert link(c, a, b)
    assert shown(c)["chains"] == [[a, b]]
    c.js(f"editor.setSel(editor.lastPos('{a}:0')); editor.insertText(' 덧붙임'); 1")
    assert head_text(c, a)[0].endswith("덧붙임") and shown(c)["boxes"][1]["lines"]
    page.save()
    assert page.errors() == []
    assert saved_links(path) == [{"id": 1, "next": 2}, {"id": 2, "next": 0}]
