"""보안 > 개인 정보 보호 in the browser (headless Chrome): finding personal information in the body, a table cell, the header and a
footnote, the kinds that can be switched off, the user's own patterns (kept in localStorage), the result list (masked text and
place; a click selects the item in the document), masking one or all items as one undoable edit, and 보안 문서로 저장 (the
FileHeader bit of an .hwp file). Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument, privacy as PV
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5 import records as R
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import closed, fill, press

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
RRN = "900101-1234567"


def source(tmp_path, hwp: bool):
    d = HwpxDocument()
    d.add_header("머리말 연락처 02-123-4567")
    d.add_paragraph(f"주민등록번호 {RRN} 와 휴대전화 010-1234-5678 입니다.")
    d.add_paragraph("메일은 hong@example.com, 카드 4111-1111-1111-1111, 일반 숫자 2024-0001 과 1234567890123.")
    d.add_table(2, 2, data=[["이름", "계좌"], ["홍길동", "110-123-456789"]])
    d.add_paragraph("끝")
    path = tmp_path / ("개인" + (".hwp" if hwp else ".hwpx"))
    path.write_bytes(d.to_hwp_bytes() if hwp else d.to_bytes())
    return path


def fresh(chrome, server, path) -> Page:
    """The page with no remembered settings (localStorage is shared by the pages of the same address)."""
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-privacy'); 1")
    doc_id = chrome.js("editor.docId")
    chrome.js("location.reload(); 1")
    chrome.wait(f"window.editor && editor.layout && editor.docId === {json.dumps(doc_id)} && document.body.classList.contains('ready')")
    return page


def open_dialog(chrome):
    chrome.js("registry.run('security.privacy'); 1")
    chrome.wait("!!document.getElementById('privacy-dialog') && !!document.getElementById('pv-find')")


def find(chrome):
    press(chrome, "pv-find")
    chrome.wait("document.getElementById('pv-status').textContent.length > 0 && !document.getElementById('pv-status').textContent.startsWith('찾을')")


def items(chrome) -> list[dict]:
    return chrome.js("""[...document.querySelectorAll('#pv-results li.pv-item')].map(li => ({
      kind: li.dataset.kind, text: li.querySelector('.pv-text').textContent, where: li.querySelector('.pv-where').textContent,
      label: li.querySelector('.pv-kind').textContent.trim() }))""")


def all_text(chrome) -> str:
    return chrome.js("""(() => { const out = [];
      const visit = ps => { for (const p of ps) { out.push(p.items.map(i => i.t ?? '').join(''));
        for (const it of p.items) if (!('t' in it) && it.lists) for (const l of it.lists) visit(l.paragraphs); } };
      for (const s of editor.doc.sections) visit(s.paragraphs); return out.join('\\n'); })()""")


@FORMATS
def test_find_lists_every_kind_masked_with_its_place_and_a_click_selects_it(server, chrome, tmp_path, hwp):
    page = fresh(chrome, server, source(tmp_path, hwp))
    open_dialog(chrome)
    find(chrome)
    got = items(chrome)
    kinds = sorted(i["kind"] for i in got)
    assert kinds == sorted(["rrn", "mobile", "email", "card", "account", "phone"]), got
    by = {i["kind"]: i for i in got}
    assert by["rrn"]["text"] == "******-*******" and by["rrn"]["label"] == "주민등록번호"
    assert by["mobile"]["text"] == "***-****-****" and by["email"]["text"] == "****@*******.***"
    assert RRN not in chrome.js("document.getElementById('pv-results').textContent")  # the originals are not shown in the list
    assert "표" in by["account"]["where"] and "머리말" in by["phone"]["where"] and "1구역 1문단" in by["rrn"]["where"]
    assert "6건" in chrome.js("document.getElementById('pv-status').textContent")
    # plain numbers are not found: the date-like id, the 13 digits without a check
    assert "2024-0001" in all_text(chrome) and "1234567890123" in all_text(chrome)
    # a click on a result selects the item in the document (also inside the table and the header)
    for kind, expect in (("rrn", RRN), ("account", "110-123-456789"), ("phone", "02-123-4567")):
        chrome.js(f"document.querySelector('#pv-results li[data-kind={kind}]').click(); 1")
        selected = chrome.js("""(async () => { const M = await import('/js/model.js'); const [s, e] = M.orderedSel(editor.sel);
          return M.textOf(M.paraAt(editor.doc, s), s.off, e.off, true); })()""")
        assert selected == expect, (kind, selected)
    assert page.errors() == []


@FORMATS
def test_kinds_can_be_switched_off_and_custom_patterns_are_kept(server, chrome, tmp_path, hwp):
    page = fresh(chrome, server, source(tmp_path, hwp))
    open_dialog(chrome)
    for kind in ("email", "card", "account", "phone", "mobile"):
        chrome.js(f"document.getElementById('pv-kind-{kind}').click(); 1")
    find(chrome)
    assert [i["kind"] for i in items(chrome)] == ["rrn"]
    # the switches are remembered
    stored = json.loads(chrome.js("localStorage.getItem('opendocs-privacy')"))
    assert stored["kinds"]["email"] is False and stored["kinds"]["rrn"] is True
    # an own literal and an own regex; a bad regex and an empty-matching one are refused with a message
    fill(chrome, "pv-cname", "이름")
    fill(chrome, "pv-cpat", "홍길동")
    press(chrome, "pv-add")
    fill(chrome, "pv-cname", "문서번호")
    chrome.js("document.getElementById('pv-ctype').value = 'regex'; 1")
    fill(chrome, "pv-cpat", r"2024-\d{4}")
    press(chrome, "pv-add")
    for bad in ("(", "a*", "(a+)+$"):
        fill(chrome, "pv-cpat", bad)
        press(chrome, "pv-add")
        assert chrome.js("document.getElementById('pv-error').textContent") != "", bad
    assert chrome.js("document.querySelectorAll('#pv-custom li').length") == 2
    find(chrome)
    assert sorted(i["kind"] for i in items(chrome)) == ["custom", "custom", "rrn"]
    texts = [i["text"] for i in items(chrome) if i["kind"] == "custom"]
    assert sorted(len(t) for t in texts) == [3, 9]  # 홍길동 and 2024-0001, masked
    assert json.loads(chrome.js("localStorage.getItem('opendocs-privacy')"))["custom"][0]["pattern"] == "홍길동"
    # closing and opening again keeps the patterns
    press(chrome, "pv-close")
    closed(chrome, "privacy-dialog")
    open_dialog(chrome)
    assert chrome.js("document.querySelectorAll('#pv-custom li').length") == 2
    assert chrome.js("document.getElementById('pv-kind-email').checked") is False
    assert page.errors() == []


@FORMATS
def test_masking_all_is_one_undoable_edit_and_keeps_leading_characters(server, chrome, tmp_path, hwp):
    path = source(tmp_path, hwp)
    page = fresh(chrome, server, path)
    before = all_text(chrome)
    open_dialog(chrome)
    fill(chrome, "pv-char", "#")
    fill(chrome, "pv-keep", "6")
    find(chrome)
    depth = chrome.js("editor.undoStack.length")
    press(chrome, "pv-mask-all")
    chrome.wait(f"editor.undoStack.length === {depth + 1}")
    after = all_text(chrome)
    assert "900101-#######" in after and RRN not in after
    # the first 6 letters or digits stay; separators stay
    for masked in ("hong@ex#####.###", "010-123#-####", "4111-11##-####-####", "110-123-######", "02-123-4###"):
        assert masked in after, masked
    assert "2024-0001" in after and "1234567890123" in after  # not personal information: untouched
    assert chrome.js("editor.undoStack.length") == depth + 1  # one step
    assert chrome.js("editor.dirty") is True
    # the user can undo it
    chrome.js("editor.undo(); 1")
    assert all_text(chrome) == before
    chrome.js("editor.redo(); 1")
    assert RRN not in all_text(chrome)
    # saved, the masked text is in the file and the original is nowhere in it
    press(chrome, "pv-close")
    closed(chrome, "privacy-dialog")
    page.save()
    data = path.read_bytes()
    from opendocs_hwp.app.server import load

    blob = json.dumps(load(data).export(), ensure_ascii=False)
    assert RRN not in blob and "900101-#######" in blob and "hong@example" not in blob and "4111-1111" not in blob
    assert page.errors() == []


@FORMATS
def test_masking_only_the_ticked_items_and_bad_mask_settings(server, chrome, tmp_path, hwp):
    page = fresh(chrome, server, source(tmp_path, hwp))
    open_dialog(chrome)
    find(chrome)
    assert chrome.js("document.getElementById('pv-mask-sel').disabled") is True
    chrome.js("document.querySelector('#pv-results li[data-kind=rrn] .pv-pick').click(); 1")
    assert chrome.js("document.getElementById('pv-mask-sel').disabled") is False
    for bad_char, bad_keep in (("", "0"), ("a", "0"), ("*", "-1"), ("*", "99")):
        fill(chrome, "pv-char", bad_char)
        fill(chrome, "pv-keep", bad_keep)
        press(chrome, "pv-mask-sel")
        assert chrome.js("document.getElementById('pv-error').textContent") != "", (bad_char, bad_keep)
        assert RRN in all_text(chrome)
    fill(chrome, "pv-char", "*")
    fill(chrome, "pv-keep", "0")
    press(chrome, "pv-mask-sel")
    chrome.wait("!document.getElementById('pv-status').textContent.startsWith('6건')")
    after = all_text(chrome)
    assert RRN not in after and "010-1234-5678" in after  # only the ticked one
    # editing the document after a find makes the old results stale: they are refused until the next find
    chrome.js("editor.setSel(editor.firstPos('s0')); editor.insertText('x'); 1")
    press(chrome, "pv-mask-all")
    assert "다시 찾으세요" in chrome.js("document.getElementById('pv-error').textContent")
    assert page.errors() == []


def test_the_security_save_sets_the_bit_only_for_hwp(server, chrome, tmp_path):
    hwp_path = source(tmp_path, True)
    page = Page(chrome, server, hwp_path)
    chrome.js("registry.run('security.privacy.save'); 1")
    chrome.wait("!!document.getElementById('pps-ok')")
    assert "표시되어 있지 않습니다" in chrome.js("document.getElementById('pps-state').textContent")
    press(chrome, "pps-ok")
    closed(chrome, "privacysave-dialog")
    chrome.wait("document.getElementById('doc-banner').textContent.includes('개인 정보 보안 문서')")
    flags = R.FileHeader.parse(CompoundFile.open(hwp_path.read_bytes()).read("FileHeader")).flags
    assert flags & PV.FLAG
    # reopening shows it, with the banner and the state in the dialog
    chrome.js("location.reload(); 1")
    chrome.wait("window.editor && editor.layout && document.body.classList.contains('ready')")
    assert "개인 정보 보안 문서" in chrome.js("document.getElementById('doc-banner').textContent")
    chrome.js("registry.run('security.privacy.save'); 1")
    chrome.wait("!!document.getElementById('pps-ok')")
    assert "표시되어 있습니다" in chrome.js("document.getElementById('pps-state').textContent")
    chrome.js("document.getElementById('pps-on').click(); document.getElementById('pps-ok').click(); 1")
    closed(chrome, "privacysave-dialog")
    chrome.wait("!document.getElementById('doc-banner').textContent.includes('개인 정보 보안')")
    assert not R.FileHeader.parse(CompoundFile.open(hwp_path.read_bytes()).read("FileHeader")).flags & PV.FLAG
    # a HWPX document says why it cannot
    x = source(tmp_path, False)
    Page(chrome, server, x)
    chrome.js("registry.run('security.privacy.save'); 1")
    chrome.wait("!!document.getElementById('pps-ok')")
    press(chrome, "pps-ok")
    chrome.wait("document.getElementById('pps-error').textContent.includes('.hwp')")
    press(chrome, "pps-cancel")
    closed(chrome, "privacysave-dialog")
    assert page.errors() == []
