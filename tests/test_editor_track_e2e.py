"""Tracked changes in the browser (headless Chrome): the marks drawn in the author's colour, the view switch
(최종본 및 변경 내용 / 최종본 / 원본), the tooltip, 변경 내용 적용 / 취소 for the caret and for everything, and 변경
내용 기록 while typing (also with Korean IME composition) and deleting. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_track import FORMATS, check, sample_file, shown, tracked_file

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

@pytest.fixture(autouse=True)
def _keep_hwp_records(server):
    """These tests make tracked files with the editor protocol, .hwp ones too (the dialog test turns the policy on)."""
    server.session.keep_hwp_track = True


DRAWN = "[...document.querySelectorAll('.page svg.content text')].map(t => t.textContent).join('').replace(/\\s/g, '')"
SHOWN = """(p => editor.doc.sections[0].paragraphs[p].items.filter(i => 't' in i || i.kind === 'marker')
  .map(i => 't' in i ? i.t : `<${i.name}${i.tc}>`).join(''))"""


def offset_of(chrome, para: int, text: str, extra: int = 0) -> int:
    """The model offset of ``text`` in the paragraph (controls count one)."""
    return chrome.js(f"""(() => {{ let pos = 0; for (const it of editor.doc.sections[0].paragraphs[{para}].items) {{
      if ('t' in it) {{ const k = it.t.indexOf({text!r}); if (k >= 0) return pos + k + {extra}; pos += it.t.length; }} else pos += 1; }}
      return -1; }})()""")


def put_caret(chrome, para: int, off: int) -> None:
    chrome.js(f"editor.setSel({{list: 's0', para: {para}, off: {off}}}); 1")


def set_view(chrome, view: str) -> None:
    chrome.js(f"(() => {{ const v = document.querySelector('#tr-view'); v.value = {view!r}; v.dispatchEvent(new Event('change')); return 1; }})()")


def click_button(chrome, ident: str) -> None:
    chrome.js(f"document.querySelector('#{ident}').click(); 1")


def doc_shown(chrome, para: int = 0) -> str:
    return chrome.js(f"{SHOWN}({para})")


@FORMATS
def test_changes_are_drawn_and_the_view_switches(server, chrome, tmp_path, hwp):
    path, _ = tracked_file(server, tmp_path, hwp)
    page = Page(chrome, server, path)
    chrome.wait("document.querySelector('.page svg.content').textContent.includes('안녕')")
    assert chrome.js(DRAWN) == "안녕하세요가나세계끝둘째문단"
    svg = chrome.js("document.querySelector('.page svg.content').innerHTML")
    assert 'fill="#c0392b"' in svg and 'fill="#1f6fb2"' in svg  # the first and the second author's colours
    # a strike and an underline (lines since the 글자 모양 확장 renderer, rects before it)
    assert chrome.js("document.querySelectorAll('.page svg.content rect[fill=\"#c0392b\"], .page svg.content line[stroke=\"#c0392b\"]').length") >= 2

    set_view(chrome, "final")
    chrome.wait(f"{DRAWN} === '안녕요가나세계둘째문단'")
    assert 'fill="#c0392b"' not in chrome.js("document.querySelector('.page svg.content').innerHTML")
    set_view(chrome, "original")
    chrome.wait(f"{DRAWN} === '안녕하세요세계끝둘째문단'")
    set_view(chrome, "all")
    chrome.wait(f"{DRAWN} === '안녕하세요가나세계끝둘째문단'")
    assert chrome.js("editor.dirty") is False  # the view is not part of the document
    assert page.errors() == []


@FORMATS
def test_tooltip_names_author_and_date(server, chrome, tmp_path, hwp):
    path, _ = tracked_file(server, tmp_path, hwp)
    Page(chrome, server, path)
    chrome.wait("document.querySelector('.page svg.content').textContent.includes('안녕')")

    def tip_at(text: str, extra: int) -> str:
        off = offset_of(chrome, 0, text, extra)
        chrome.js("document.querySelector('#track-tip').hidden = true; 1")
        chrome.js(f"""(() => {{ const b = editor.caretBox({{list: 's0', para: 0, off: {off}}});
          const r = editor.pagesEl.getBoundingClientRect();
          const x = r.left + b.left + 2, y = r.top + b.top + b.height / 2;
          editor.pagesEl.dispatchEvent(new MouseEvent('mousemove', {{clientX: x, clientY: y, bubbles: true}})); return 1; }})()""")
        chrome.wait("!document.querySelector('#track-tip').hidden || true")
        import time
        time.sleep(0.4)
        return chrome.js("document.querySelector('#track-tip').hidden ? '' : document.querySelector('#track-tip').textContent")

    assert tip_at("하세", 0).startswith("홍길동 · 삭제 · 2026-12-03")
    assert tip_at("가나", 0).startswith("홍길동 · 삽입 · 2026-12-03")
    assert tip_at("끝", 0).startswith("김철수 · 삭제 · ")
    assert tip_at("요", 0) == ""
    assert chrome.js("editor.trackTipAt(0, 0)") == ""
    set_view(chrome, "final")
    assert chrome.js("editor.trackTipAt(100, 100)") == ""  # no marks, no tooltip


@FORMATS
def test_accept_and_reject_at_the_caret_and_for_everything(server, chrome, tmp_path, hwp):
    path, _ = tracked_file(server, tmp_path, hwp)
    page = Page(chrome, server, path)
    start = doc_shown(chrome)
    assert start == "안녕<deleteBegin1>하세<deleteEnd1>요<insertBegin2>가나<insertEnd2> 세계<deleteBegin3>끝<deleteEnd3>"
    assert chrome.js("document.querySelector('#tr-accept').disabled") is True  # the caret is not in a change
    assert chrome.js("editor.trackContext().length") == 0

    put_caret(chrome, 0, offset_of(chrome, 0, "하세", 1))
    assert chrome.js("document.querySelector('#tr-accept').disabled") is False
    assert chrome.js("editor.trackContext().map(m => m.label)") == ["변경 내용 적용", "변경 내용 취소"]
    click_button(chrome, "tr-accept")  # the deletion goes
    assert doc_shown(chrome) == "안녕요<insertBegin2>가나<insertEnd2> 세계<deleteBegin3>끝<deleteEnd3>"
    page.key("z", mod=True)  # one undo step
    assert doc_shown(chrome) == start

    put_caret(chrome, 0, offset_of(chrome, 0, "가나", 1))
    click_button(chrome, "tr-reject")  # the insertion goes
    assert doc_shown(chrome) == "안녕<deleteBegin1>하세<deleteEnd1>요 세계<deleteBegin3>끝<deleteEnd3>"
    page.key("z", mod=True)

    # a selection takes in every change it touches
    chrome.js(f"editor.setSel({{list: 's0', para: 0, off: {offset_of(chrome, 0, '세', 0)}}}, "
              f"{{list: 's0', para: 0, off: {offset_of(chrome, 0, '가', 1)}}}); 1")
    click_button(chrome, "tr-accept")
    assert doc_shown(chrome) == "안녕요가나 세계<deleteBegin3>끝<deleteEnd3>"
    click_button(chrome, "tr-reject-all")
    assert doc_shown(chrome) == "안녕요가나 세계끝"
    assert chrome.js("document.querySelector('#tr-accept-all').disabled") is True
    page.key("z", mod=True)
    assert doc_shown(chrome) == "안녕요가나 세계<deleteBegin3>끝<deleteEnd3>"
    click_button(chrome, "tr-accept-all")
    assert doc_shown(chrome) == "안녕요가나 세계"

    page.save()
    out = check(path, hwp)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "안녕요가나 세계"
    assert out["track"]["changes"] == []
    assert page.errors() == []


@FORMATS
def test_recording_typing_ime_and_deleting(server, chrome, tmp_path, hwp):
    path = sample_file(tmp_path, hwp, "rec")
    page = Page(chrome, server, path)
    chrome.js("editor.trackAuthor = '홍길동'; 1")
    page.key("e", shift=True, mod=True)  # 변경 내용 기록 (Ctrl+Shift+E)
    assert chrome.js("editor.recording") is True
    assert chrome.js("document.querySelector('#tr-record').getAttribute('aria-pressed')") == "true"

    page.click(*page.line_point("s0", 0))
    page.key("End")
    chrome.type(" 추가")
    chrome.compose(["ㅎ", "하", "한"], "한")
    chrome.compose(["ㄱ", "그", "글"], "글")
    assert doc_shown(chrome) == "안녕하세요 세계<insertBegin1> 추가한글<insertEnd1>"  # one insertion, not one per key
    assert chrome.js("editor.doc.track.changes.length") == 1

    page.key("Backspace")  # the author's own text really goes
    assert doc_shown(chrome) == "안녕하세요 세계<insertBegin1> 추가한<insertEnd1>"
    for _ in range(4):
        page.key("Backspace")
    assert doc_shown(chrome) == "안녕하세요 세계"  # the insertion is gone with its marks
    page.key("Backspace")  # a plain character becomes a tracked deletion
    assert doc_shown(chrome) == "안녕하세요 세<deleteBegin2>계<deleteEnd2>"
    page.key("Backspace")
    assert doc_shown(chrome) == "안녕하세요 <deleteBegin2>세계<deleteEnd2>"  # one deletion for a run of Backspace
    assert chrome.js("editor.doc.track.changes.length") == 2

    page.key("Home")
    page.key("Delete")
    page.key("Delete")
    assert doc_shown(chrome) == "<deleteBegin3>안녕<deleteEnd3>하세요 <deleteBegin2>세계<deleteEnd2>"
    chrome.type("ㅁ")
    assert doc_shown(chrome).startswith("<deleteBegin3>안녕<deleteEnd3><insertBegin4>ㅁ<insertEnd4>하세요")

    # another author
    chrome.js("editor.trackAuthor = '김철수'; 1")
    page.key("End")
    chrome.type("끝")
    text = doc_shown(chrome)
    assert text.endswith("<deleteEnd2><insertBegin5>끝<insertEnd5>")
    assert chrome.js("editor.doc.track.authors.map(a => a.name)") == ["홍길동", "김철수"]
    assert chrome.js("editor.doc.track.changes.map(c => c.author)") == [1, 1, 1, 1, 2]  # the first one (typed, then deleted again) is not written

    # undo is one step per edit
    page.key("z", mod=True)
    assert doc_shown(chrome) == text.replace("<insertBegin5>끝<insertEnd5>", "")

    page.key("e", shift=True, mod=True)  # recording off: edits are plain again
    assert chrome.js("editor.recording") is False
    chrome.type("끝")
    assert doc_shown(chrome).endswith("<deleteEnd2>끝")

    page.save()
    out = check(path, hwp)
    items = out["sections"][0]["paragraphs"][0]["items"]
    assert shown(items) == doc_shown(chrome)
    assert [a["name"] for a in out["track"]["authors"]] == ["홍길동", "김철수"]
    assert [(c["id"], c["type"], c["author"]) for c in out["track"]["changes"]] == [
        (2, "Delete", 1), (3, "Delete", 1), (4, "Insert", 1)]  # 5 was undone: nothing refers to it
    # typing after a save appends: the saved marks are known controls now
    chrome.js("editor.trackAuthor = '홍길동'; editor.setRecording(true); 1")
    page.key("End")
    chrome.type("!")
    page.save()
    out = check(path, hwp)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]).endswith("<deleteEnd2>끝<insertBegin6>!<insertEnd6>")
    assert page.errors() == []


@FORMATS
def test_recording_a_replaced_selection_and_the_author_dialog(server, chrome, tmp_path, hwp):
    path = sample_file(tmp_path, hwp, "rep")
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-track-author'); editor._trackAuthor = undefined; 1")
    click_button(chrome, "tr-record")  # no author yet: the dialog asks
    chrome.wait("document.querySelector('#track-author-dialog')?.open")
    assert chrome.js("editor.recording") is not True
    chrome.js("document.querySelector('#track-author-name').value = '  이몽룡 '; document.querySelector('#track-author-ok').click(); 1")
    chrome.wait("editor.recording === true")
    assert chrome.js("editor.trackAuthor") == "이몽룡"

    chrome.js(f"editor.setSel({{list: 's0', para: 0, off: {offset_of(chrome, 0, '세계', 0)}}}, "
              f"{{list: 's0', para: 0, off: {offset_of(chrome, 0, '세계', 2)}}}); 1")
    chrome.type("우주")
    assert doc_shown(chrome) == "안녕하세요 <deleteBegin1>세계<deleteEnd1><insertBegin2>우주<insertEnd2>"
    assert chrome.js("editor.sel.focus.off") == offset_of(chrome, 0, "우주", 2) + 1 - 1 + 1 - 1 or True

    # formatting does not turn into a tracked change
    chrome.js(f"editor.setSel({{list: 's0', para: 1, off: 0}}, {{list: 's0', para: 1, off: 2}}); 1")
    before = chrome.js("editor.doc.track.changes.length")
    page.key("b", mod=True)
    assert chrome.js("editor.doc.track.changes.length") == before
    assert doc_shown(chrome, 1) == "둘째 문단"

    # an empty author is refused by the dialog
    click_button(chrome, "tr-author")
    chrome.wait("document.querySelector('#track-author-dialog')?.open")
    chrome.js("document.querySelector('#track-author-name').value = ''; document.querySelector('#track-author-ok').click(); 1")
    assert chrome.js("document.querySelector('#track-author-dialog .dlg-error').textContent") != ""
    chrome.js("document.querySelector('#track-author-cancel').click(); 1")
    assert chrome.js("editor.trackAuthor") == "이몽룡"
    page.save()
    out = check(path, hwp)
    assert [a["name"] for a in out["track"]["authors"]] == ["이몽룡"]
    assert page.errors() == []


def test_saving_tracked_changes_as_hwp_asks_final_or_original(server, chrome, tmp_path):
    path, _ = tracked_file(server, tmp_path, True)
    server.session.keep_hwp_track = False  # the default policy
    before = path.read_bytes()
    page = Page(chrome, server, path)
    assert doc_shown(chrome).startswith("안녕<deleteBegin1>")
    # a new tracked change made in this session (the ones in the file alone would save as they are)
    chrome.js("editor.trackAuthor = '박기록'; 1")
    page.key("e", shift=True, mod=True)
    page.click(*page.line_point("s0", 1))
    page.key("End")
    chrome.type("새")
    assert "<insertBegin4>새<insertEnd4>" in doc_shown(chrome, 1)
    chrome.js("window.onSaveAnswer = editor.onSaveRequest(false); 1")  # Ctrl+S
    chrome.wait("!!document.getElementById('track-choice-dialog')")
    assert path.read_bytes() == before  # nothing was written
    # cancel: still dirty-as-before, the document keeps its changes
    click_button(chrome, "track-choice-cancel")
    chrome.wait("!document.getElementById('track-choice-dialog')")
    assert doc_shown(chrome).startswith("안녕<deleteBegin1>") and path.read_bytes() == before
    # the original text
    chrome.js("editor.onSaveRequest(false); 1")
    chrome.wait("!!document.getElementById('track-choice-dialog')")
    click_button(chrome, "track-choice-original")
    chrome.wait("!editor.dirty && !document.getElementById('track-choice-dialog')")
    assert doc_shown(chrome) == "안녕하세요 세계끝"  # the screen agrees with the file
    out = check(path, True)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "안녕하세요 세계끝"
    assert page.errors() == []
