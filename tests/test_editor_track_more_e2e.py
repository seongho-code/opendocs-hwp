"""Recording changes that go beyond one paragraph (변경 내용 기록): Enter and joining, deleting across paragraphs,
objects, the notice for what is not recorded, the views, and saving, both formats. Skipped without Chrome."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_track import FORMATS, check, sample_file
from opendocs_hwp import HwpxDocument

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


@pytest.fixture(autouse=True)
def _keep_hwp_records(server):
    server.session.keep_hwp_track = True


# the body as text: marks as <i> </i> <d> </d> (a ¶ inside an end mark: the paragraph mark is part of it)
DUMP = """(ps => ps.map(p => p.items.map(i => {
  if ('t' in i) return i.t;
  if (i.kind === 'marker') { const k = i.name[0], e = i.name.endsWith('End');
    return `<${e ? '/' : ''}${k}${i.paraend ? '¶' : ''}>`; }
  return ['secd', 'cold'].includes(i.kind) ? '' : `[${i.kind}]`;
}).join('')))"""


def body(chrome) -> list[str]:
    return chrome.js(f"{DUMP}(editor.doc.sections[0].paragraphs)")


def resolved(chrome, mode: str) -> list[str]:
    """What accepting ('accept') or rejecting everything would leave, without doing it."""
    return chrome.js(f"""(async () => {{ const T = await import('/js/trackmodel.js');
      return {DUMP}(T.resolve(editor.doc, () => true, '{mode}').doc.sections[0].paragraphs); }})()""")


def caret(chrome, para: int, off: int) -> None:
    """The caret ``off`` characters into the paragraph's text (controls before the text not counted)."""
    chrome.js(f"""(() => {{ const p = editor.doc.sections[0].paragraphs[{para}]; let lead = 0;
      for (const it of p.items) {{ if ('t' in it || !['secd', 'cold'].includes(it.kind)) break; lead += 1; }}
      editor.setSel({{list: 's0', para: {para}, off: lead + {off}}}); return 1; }})()""")


def select(chrome, a: tuple[int, int], b: tuple[int, int]) -> None:
    chrome.js(f"""(() => {{ const at = (para, off) => {{ const p = editor.doc.sections[0].paragraphs[para]; let lead = 0;
        for (const it of p.items) {{ if ('t' in it || !['secd', 'cold'].includes(it.kind)) break; lead += 1; }}
        return {{list: 's0', para, off: lead + off}}; }};
      editor.setSel(at({a[0]}, {a[1]}), at({b[0]}, {b[1]})); return 1; }})()""")


def record(chrome, server, tmp_path, hwp: bool, texts=("하나 둘 셋", "넷 다섯", "여섯")):
    doc = HwpxDocument()
    for t in texts:
        doc.add_paragraph(t)
    path = tmp_path / ("more.hwp" if hwp else "more.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    page = Page(chrome, server, path)
    chrome.js("window.notices = []; editor.onTrackNotice = m => window.notices.push(m); "
              "editor.trackAuthor = '홍길동'; editor.setRecording(true); 1")
    return path, page


def paragraphs(model: dict) -> list[str]:
    return ["".join(i.get("t", "") for i in p["items"]) for p in model["sections"][0]["paragraphs"]]


@FORMATS
def test_enter_and_joining_are_recorded(server, chrome, tmp_path, hwp):
    path, page = record(chrome, server, tmp_path, hwp)
    start = body(chrome)
    start = [t for t in start]
    caret(chrome, 0, 3)
    page.key("Enter")
    assert body(chrome)[-4:] == ["하나 <i></i¶>", "둘 셋", "넷 다섯", "여섯"]
    chrome.type("새")  # typed at the start of the new paragraph: the same change
    assert body(chrome)[1] == "<i>새</i>둘 셋"
    assert resolved(chrome, "reject") == start
    assert resolved(chrome, "accept") == ["하나 ", "새둘 셋", "넷 다섯", "여섯"]
    page.key("z", mod=True)
    page.key("z", mod=True)  # one step each
    assert body(chrome) == start

    page.key("Enter")
    page.key("Backspace")  # the author's own paragraph mark really goes
    assert body(chrome) == start

    caret(chrome, 1, 0)
    page.key("Backspace")  # joining: the paragraph mark becomes a deletion, the paragraphs stay
    assert body(chrome) == ["하나 둘 셋<d></d¶>", "넷 다섯", "여섯"]
    assert chrome.js("editor.sel.focus.para") == 0
    assert resolved(chrome, "accept") == ["하나 둘 셋넷 다섯", "여섯"]
    assert resolved(chrome, "reject") == start
    chrome.wait("document.querySelector('.page svg.content text.pmark.trk') !== null")  # the struck ¶
    page.key("z", mod=True)

    caret(chrome, 1, 4)
    page.key("Delete")  # joining from the end of a paragraph
    assert body(chrome) == ["하나 둘 셋", "넷 다섯<d></d¶>", "여섯"]
    assert chrome.js("editor.sel.focus.para") == 2
    page.save()
    out = check(path, hwp)
    ends = [i for p in out["sections"][0]["paragraphs"] for i in p["items"] if i.get("name") == "deleteEnd"]
    assert [e["paraend"] for e in ends] == [1]
    assert chrome.js("window.notices") == []
    assert page.errors() == []


@FORMATS
def test_deleting_across_paragraphs(server, chrome, tmp_path, hwp):
    path, page = record(chrome, server, tmp_path, hwp)
    start = body(chrome)
    select(chrome, (0, 3), (2, 1))
    page.key("Delete")
    assert body(chrome) == ["하나 <d>둘 셋</d¶>", "<d>넷 다섯</d¶>", "<d>여</d>섯"]
    assert chrome.js("editor.doc.track.changes.length") == 1
    assert resolved(chrome, "accept") == ["하나 섯"]
    assert resolved(chrome, "reject") == start
    # 최종본 takes the paragraph that is wholly deleted out of the layout
    height = "(async () => (await import('/js/layout.js')).indexLines(editor.layout).byPara.get('s0#1')[0].line.height)()"
    assert chrome.js(height) > 0
    chrome.js("editor.setTrackView('final'); 1")
    assert chrome.js(height) == 0
    chrome.js("editor.setTrackView('all'); 1")
    # copying leaves the deleted text out
    select(chrome, (0, 0), (2, 4))
    assert chrome.js("editor.selectedFragment().text") == "하나 \n\n섯"

    page.save()
    again = Page(chrome, server, path)
    assert body(chrome) == ["하나 <d>둘 셋</d¶>", "<d>넷 다섯</d¶>", "<d>여</d>섯"]
    chrome.js("editor.acceptChanges('all'); 1")
    assert body(chrome) == ["하나 섯"]
    again.save()
    out = check(path, hwp)
    assert paragraphs(out) == ["하나 섯"] and out["track"]["changes"] == []
    assert again.errors() == []


@FORMATS
def test_pasted_lines_and_moved_paragraphs(server, chrome, tmp_path, hwp):
    path, page = record(chrome, server, tmp_path, hwp)
    start = body(chrome)
    caret(chrome, 2, 2)
    chrome.js("editor.insertText('가\\n나\\n다'); 1")
    assert body(chrome)[2:] == ["여섯<i>가</i¶>", "<i>나</i¶>", "<i>다</i>"]
    assert resolved(chrome, "reject") == start
    # two paragraphs change places: deleted where they were, inserted where they are now
    chrome.js("""(async () => { const M = await import('/js/model.js'); const ps = editor.doc.sections[0].paragraphs;
      editor.commit(M.withList(editor.doc, 's0', [ps[0], ps[2], ps[1], ...ps.slice(3)]), editor.sel); return 1; })()""")
    keys = chrome.js("editor.doc.sections[0].paragraphs.map(p => p.key || p.tmp)")
    assert len(set(keys)) == len(keys)
    page.save()
    out = check(path, hwp)
    assert len(out["sections"][0]["paragraphs"]) == len(keys)
    assert page.errors() == []


@FORMATS
def test_objects_are_recorded_and_the_rest_is_told(server, chrome, tmp_path, hwp):
    path = sample_file(tmp_path, hwp, "obj")
    doc = HwpxDocument()
    doc.add_paragraph("앞")
    doc.add_table(1, 2, data=[["가", "나"]])
    doc.add_paragraph("뒤")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    page = Page(chrome, server, path)
    chrome.js("window.notices = []; editor.onTrackNotice = m => window.notices.push(m); "
              "editor.trackAuthor = '홍길동'; editor.setRecording(true); 1")
    start = body(chrome)
    host = next(k for k, t in enumerate(start) if "[table]" in t)

    # typing in a cell is recorded in the cell
    cell = chrome.js(f"editor.doc.sections[0].paragraphs[{host}].items.find(i => i.kind === 'table').c + ':0'")
    chrome.js(f"editor.setSel({{list: '{cell}', para: 0, off: 1}}); 1")
    chrome.type("x")
    text = f"(() => {DUMP}(editor.doc.sections[0].paragraphs[{host}].items.find(i => i.kind === 'table').lists[0].paragraphs))()"
    assert chrome.js(text) == ["가<i>x</i>"]

    # adding a row is not: said once
    chrome.js(f"editor.setSel({{list: '{cell}', para: 0, off: 0}}); 1")
    chrome.js("editor.addRow(true); 1")
    chrome.js("editor.addRow(true); 1")
    assert chrome.js("window.notices") == ["표의 줄·칸·속성 변경은 변경 내용으로 기록되지 않습니다."]
    assert chrome.js("editor.doc.track.changes.length") == 1

    # so is formatting, once
    chrome.js(f"editor.setSel({{list: 's0', para: {host + 1}, off: 0}}, {{list: 's0', para: {host + 1}, off: 1}}); 1")
    page.key("b", mod=True)
    page.key("i", mod=True)
    assert chrome.js("window.notices")[1:] == ["글자 모양 변경은 변경 내용으로 기록되지 않습니다."]

    # deleting the table: it stays, inside a deletion
    chrome.js(f"""(() => {{ const p = editor.doc.sections[0].paragraphs[{host}];
      const at = p.items.findIndex(i => i.kind === 'table'); let off = 0;
      for (let k = 0; k < at; k++) off += 't' in p.items[k] ? p.items[k].t.length : 1;
      editor.setSel({{list: 's0', para: {host}, off}}, {{list: 's0', para: {host}, off: off + 1}}); return 1; }})()""")
    page.key("Delete")
    assert body(chrome)[host].count("[table]") == 1 and "<d" in body(chrome)[host]
    assert "[table]" not in "".join(resolved(chrome, "accept"))
    assert "[table]" in "".join(resolved(chrome, "reject"))
    page.save()
    out = check(path, hwp)
    names = [i["name"] for p in out["sections"][0]["paragraphs"] for i in p["items"] if i.get("kind") == "marker"]
    assert names == ["deleteBegin", "deleteEnd"]
    chrome.js("editor.acceptChanges('all'); 1")
    page.save()
    out = check(path, hwp)
    assert not [i for p in out["sections"][0]["paragraphs"] for i in p["items"] if i.get("kind") == "table"]
    assert page.errors() == []


@FORMATS
def test_a_cut_object_is_moved_by_pasting(server, chrome, tmp_path, hwp):
    path = sample_file(tmp_path, hwp, "cut")
    doc = HwpxDocument()
    doc.add_paragraph("앞")
    doc.add_table(1, 1, data=[["가"]])
    doc.add_paragraph("뒤")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    page = Page(chrome, server, path)
    chrome.js("window.notices = []; editor.onTrackNotice = m => window.notices.push(m); "
              "editor.trackAuthor = '홍길동'; editor.setRecording(true); 1")
    start = body(chrome)
    host = next(k for k, t in enumerate(start) if "[table]" in t)
    chrome.js(f"""(() => {{ const p = editor.doc.sections[0].paragraphs[{host}];
      const at = p.items.findIndex(i => i.kind === 'table'); let off = 0;
      for (let k = 0; k < at; k++) off += 't' in p.items[k] ? p.items[k].t.length : 1;
      editor.setSel({{list: 's0', para: {host}, off}}, {{list: 's0', para: {host}, off: off + 1}}); return 1; }})()""")
    chrome.js("""(() => { const data = new DataTransfer(); window.clip = data;
      editor.onCopy({clipboardData: data, preventDefault() {}}, true); return 1; })()""")
    assert "<d" in body(chrome)[host]
    chrome.js(f"editor.setSel({{list: 's0', para: {host + 1}, off: 1}}); 1")
    chrome.js("editor.onPaste({clipboardData: window.clip, preventDefault() {}}); 1")
    assert "".join(body(chrome)).count("[table]") == 1 and "[table]" in body(chrome)[-1]
    assert chrome.js("window.notices") == ["개체를 옮긴 것은 변경 내용으로 기록되지 않습니다."]
    page.save()
    check(path, hwp)
    assert page.errors() == []
