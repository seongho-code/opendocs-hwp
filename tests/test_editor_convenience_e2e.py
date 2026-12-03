"""Editing conveniences in the browser (headless Chrome): 모양 복사 (Alt+C), 문단 첫 글자 장식, 글자 바꾸기, 골라 붙이기
(Ctrl+Alt+V and HTML from the clipboard), 조판 부호 지우기 and 자동 고침 (빠른 교정). Each runs through its menu command or key,
is one undo step, and what reaches the file is saved and read back in both formats. Skipped when Chrome is not installed.

Set OPENDOCS_EDITCONV_OUT to a folder to keep the saved documents (the files to look at in 한글)."""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_marks_e2e import caret, closed, fill, kinds, press, read, select

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
LONG = ("동해물과 백두산이 마르고 닳도록 하느님이 보우하사 우리나라 만세 무궁화 삼천리 화려강산 대한 사람 대한으로 길이 보전하세 "
        "남산 위에 저 소나무 철갑을 두른 듯 바람서리 불변함은 우리 기상일세 가을 하늘 공활한데 높고 구름 없이 밝은 달은 우리 가슴 일편단심일세")


def make(path: Path, hwp: bool, *paragraphs: str, table: bool = False) -> Path:
    doc = HwpxDocument()
    for text in paragraphs:
        doc.add_paragraph(text)
    if table:
        doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
        doc.add_paragraph("끝")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def keep(path: Path, name: str) -> None:
    out = os.environ.get("OPENDOCS_EDITCONV_OUT")
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        shutil.copy(path, Path(out) / (name + path.suffix))


def run(chrome, command: str) -> None:
    chrome.js(f"registry.run({json.dumps(command)}); 1")


def dialog_ok(chrome, dialog: str) -> None:
    press(chrome, f"{dialog}-ok")
    closed(chrome, dialog)


def para_text(chrome, i: int, list_id: str = "s0") -> str:
    return chrome.js(f"editor.doc.sections[0].paragraphs[{i}].items.map(i => i.t ?? '').join('')")


def shape_of(chrome, cs: int) -> dict:
    return chrome.js(f"editor.doc.charShapes[{cs}]")


def menu_has(chrome, command: str) -> bool:
    return chrome.js(f"""(async () => {{ const L = await import('/js/cmd-layout.js'); const out = [];
      const walk = items => {{ for (const i of items) {{ if (typeof i === 'string') out.push(i); else if (i.items) walk(i.items); }} }};
      for (const m of L.MENUS) walk(m.items); return out.includes({json.dumps(command)}); }})()""")


def test_commands_are_menu_only(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "m.hwpx", False, "가나다"))
    for cmd in ("format.copyshape", "format.changecase", "format.dropcap", "edit.pastespecial", "edit.clearctrl",
                "tools.autocorrect", "tools.autocorrect.toggle"):
        assert menu_has(chrome, cmd), cmd
        assert chrome.js(f"registry.get({json.dumps(cmd)}).noRibbon") is True, cmd
        assert chrome.js(f"!document.getElementById(registry.get({json.dumps(cmd)}).el)"), cmd


# --------------------------------------------------------------------------------------- 모양 복사


@FORMATS
def test_copy_shape_with_alt_c_to_text_and_cell_block(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp, "빨강 굵게", "받는 문단 하나", "또 하나", table=True)
    page = Page(chrome, server, path)
    # a look worth copying: bold, red, 14pt, centred
    select(chrome, 0, 0, 2)
    chrome.js("editor.setChar({bold: true, color: '#FF0000', size: 1400}); editor.setPara({align: 'CENTER'}); 1")
    n_shapes = chrome.js("editor.doc.charShapes.length")
    # Alt+C with nothing selected asks what to copy; an applied copy without one says so
    caret(chrome, 0, 1)
    chrome.key("c", alt=True)
    chrome.wait("!!document.getElementById('shapecopy-dialog')")
    assert chrome.js("document.querySelector('input[name=\"sc-mode\"]:checked').value") == "both"
    dialog_ok(chrome, "shapecopy-dialog")
    clip = chrome.js("editor.shapeClip")
    assert clip["cs"] is not None and clip["ps"] is not None and clip["st"] is None
    assert chrome.js("editor.env.cs(editor.shapeClip.cs).bold") and chrome.js("editor.env.cs(editor.shapeClip.cs).color") == "#FF0000"

    # a selection (Alt+C again) takes the shapes: no dialog, one undo step, no new shape (the copied ones are reused)
    select(chrome, 1, 0, 2)
    undo_before = chrome.js("editor.undoStack.length")
    chrome.key("c", alt=True)
    assert not chrome.js("!!document.getElementById('shapecopy-dialog')")
    assert chrome.js("editor.undoStack.length") == undo_before + 1
    p1 = chrome.js("editor.doc.sections[0].paragraphs[1]")
    assert p1["ps"] == clip["ps"] and p1["items"][0]["cs"] == clip["cs"]
    assert p1["items"][0]["t"] == "받는" and p1["items"][1]["t"] == " 문단 하나"
    assert chrome.js("editor.doc.charShapes.length") == n_shapes
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.sections[0].paragraphs[1].ps") != clip["ps"]

    # the cell block: every cell takes the character shape (and the paragraph shape)
    table_key = chrome.js("editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table').c")
    chrome.js(f"editor.setSel(editor.firstPos({json.dumps(table_key + ':0')})); editor.startCellSel(true); 1")
    chrome.key("c", alt=True)
    cells = chrome.js("""editor.doc.sections[0].paragraphs.flatMap(p => p.items).find(i => i.kind === 'table')
        .lists.map(l => [l.paragraphs[0].items[0].cs, l.paragraphs[0].ps])""")
    assert cells == [[clip["cs"], clip["ps"]]] * 4
    assert chrome.js("!!editor.cellSel")

    # only the character shape: the paragraph shape stays
    caret(chrome, 0, 1)
    chrome.key("c", alt=True)
    chrome.js("document.getElementById('sc-mode-char').click(); 1")
    dialog_ok(chrome, "shapecopy-dialog")
    assert chrome.js("editor.shapeClip.ps") is None
    ps2 = chrome.js("editor.doc.sections[0].paragraphs[2].ps")
    select(chrome, 2, 0, 2)
    chrome.key("c", alt=True)
    assert chrome.js("editor.doc.sections[0].paragraphs[2].ps") == ps2
    assert chrome.js("editor.doc.sections[0].paragraphs[2].items[0].cs") == clip["cs"]
    page.save()
    back = read(path, hwp)
    paras = back["sections"][0]["paragraphs"]
    cs = back["charShapes"][paras[2]["items"][0]["cs"]]  # applied by the second Alt+C of the character shape only
    assert cs["bold"] and cs["color"].upper() == "#FF0000" and cs["size"] == 1400
    (table,) = kinds(back, "table")
    cell_ps = {c["paragraphs"][0]["ps"] for c in table["lists"] if not c.get("caption")}
    assert cell_ps == {paras[0]["ps"]} and back["paraShapes"][paras[0]["ps"]]["align"] == "CENTER"
    assert paras[2]["ps"] != paras[0]["ps"]
    keep(path, f"copyshape-{'hwp' if hwp else 'hwpx'}")


def test_copy_shape_without_a_copy_or_with_style(server, chrome, tmp_path):
    page = Page(chrome, server, make(tmp_path / "s.hwpx", False, "가나다", "라마바"))
    select(chrome, 1, 0, 2)
    chrome.key("c", alt=True)  # nothing copied yet
    assert chrome.js("editor.doc.sections[0].paragraphs[1].items.length") == 1
    chrome.wait("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('복사할 모양'))")
    # the style of the paragraph can be copied too
    chrome.js("editor.applyStyle(editor.doc.styles.find(s => s.type === 'PARA' && s.id !== editor.doc.sections[0].paragraphs[1].st)?.id ?? 0); 1")
    caret(chrome, 1, 1)
    chrome.key("c", alt=True)
    chrome.js("document.getElementById('sc-style').click(); 1")
    dialog_ok(chrome, "shapecopy-dialog")
    assert chrome.js("editor.shapeClip.st") == chrome.js("editor.doc.sections[0].paragraphs[1].st")
    page.save()


# ---------------------------------------------------------------------------------- 문단 첫 글자 장식


def dropcap_box(chrome, para: int = 0):
    return chrome.js(f"""(() => {{ const it = editor.doc.sections[0].paragraphs[{para}].items.find(i => i.dropcap); return it || null; }})()""")


def set_dropcap(chrome, style: str, **opts) -> None:
    run(chrome, "format.dropcap")
    chrome.wait("!!document.getElementById('dropcap-dialog')")
    chrome.js(f"document.getElementById('dc-style-{style or 'none'}').click(); 1")
    for key, value in opts.items():
        fill(chrome, f"dc-{key}", value)
    dialog_ok(chrome, "dropcap-dialog")


@FORMATS
def test_drop_cap_make_wrap_change_remove_and_save(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("d.hwp" if hwp else "d.hwpx"), hwp, LONG, "다음 문단")
    page = Page(chrome, server, path)
    caret(chrome, 0, 5)
    undo_before = chrome.js("editor.undoStack.length")
    set_dropcap(chrome, "DoubleLine", face="HY헤드라인M", fill="#fff2cc", linecolor="#c00000", gap="3")
    assert chrome.js("editor.undoStack.length") == undo_before + 1
    box = dropcap_box(chrome)
    assert box["dropcap"] == "DoubleLine" and box["pos"]["textWrap"] == "SQUARE" and box["inline"] is False
    assert box["pos"]["horzRelTo"] == "PARA" and box["pos"]["vertRelTo"] == "PARA" and box["pos"]["horzOffset"] == 0
    letter = box["lists"][0]["paragraphs"][0]["items"][0]
    assert letter["t"] == "동"
    assert para_text(chrome, 0) == LONG[1:]
    assert box["shape"]["fill"]["color"] == "#FFF2CC" and box["shape"]["line"]["color"] == "#C00000"
    assert box["outMargin"][1] == round(3 * 7200 / 25.4)
    big = chrome.js(f"editor.env.cs({letter['cs']})")
    assert big["faces"][0] == "HY헤드라인M" and big["size"] > 2000
    # the text runs around the box: the first two lines start to the right of it, the third at the left edge
    xs = chrome.js("""(async () => { const L = await import('/js/layout.js');
      const recs = L.indexLines(editor.layout).byPara.get('s0#0'); return recs.map(r => [r.line.x0 ?? 0, r.line.boxes?.[0]?.x ?? 0]); })()""")
    assert xs[0][1] > xs[2][1] and xs[1][1] > xs[2][1], xs
    assert abs(xs[0][1] - xs[1][1]) < 1 and abs(xs[2][1] - xs[3][1]) < 1
    # three lines
    set_dropcap(chrome, "TripleLine")
    xs = chrome.js("""(async () => { const L = await import('/js/layout.js');
      return L.indexLines(editor.layout).byPara.get('s0#0').map(r => r.line.boxes?.[0]?.x ?? 0); })()""")
    assert xs[0] > xs[3] and xs[1] > xs[3] and xs[2] > xs[3], xs
    assert dropcap_box(chrome)["dropcap"] == "TripleLine" and para_text(chrome, 0) == LONG[1:]
    page.save()
    back = read(path, hwp)
    (saved,) = [b for b in kinds(back, "shape") if b.get("dropcap")]
    assert saved["dropcap"] == "TripleLine" and saved["lists"][0]["paragraphs"][0]["items"][0]["t"] == "동"
    if not hwp:
        xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode("utf-8")
        assert 'dropcapstyle="TripleLine"' in xml
    keep(path, f"dropcap-triple-{'hwp' if hwp else 'hwpx'}")

    # open the saved file again: the drop cap is recognised, and takes the letter back
    page = Page(chrome, server, path)
    caret(chrome, 0, 3)
    assert dropcap_box(chrome)["dropcap"] == "TripleLine"
    assert chrome.js("editor.dropCapOptions().style") == "TripleLine"
    set_dropcap(chrome, "")
    assert dropcap_box(chrome) is None and para_text(chrome, 0) == LONG
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.filter(i => i.kind === 'shape').length") == 0
    chrome.js("editor.undo(); 1")
    assert dropcap_box(chrome)["dropcap"] == "TripleLine"
    chrome.js("editor.redo(); 1")
    page.save()
    assert [b for b in kinds(read(path, hwp), "shape") if b.get("dropcap")] == []
    assert text_after(path, hwp).startswith("동해물과")


def text_after(path: Path, hwp: bool) -> str:
    back = read(path, hwp)
    return "".join(it.get("t", "") for it in back["sections"][0]["paragraphs"][0]["items"])


@FORMATS
def test_drop_cap_in_the_margin_and_refusals(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("e.hwp" if hwp else "e.hwpx"), hwp, LONG, "  ", "")
    page = Page(chrome, server, path)
    caret(chrome, 0, 2)
    set_dropcap(chrome, "Margin")
    box = dropcap_box(chrome)
    assert box["dropcap"] == "Margin" and box["pos"]["horzOffset"] < 0
    # no letter / no body list: refused with a message and nothing changes
    caret(chrome, 2, 0)
    run(chrome, "format.dropcap")
    chrome.wait("!!document.getElementById('dropcap-dialog')")
    chrome.js("document.getElementById('dc-style-DoubleLine').click(); 1")
    press(chrome, "dropcap-dialog-ok")
    assert "글자" in chrome.js("document.querySelector('#dropcap-dialog .dlg-error').textContent")
    press(chrome, "dropcap-dialog-cancel")
    closed(chrome, "dropcap-dialog")
    assert dropcap_box(chrome, 2) is None
    page.save()
    (saved,) = [b for b in kinds(read(path, hwp), "shape") if b.get("dropcap")]
    assert saved["dropcap"] == "Margin"
    keep(path, f"dropcap-margin-{'hwp' if hwp else 'hwpx'}")


# --------------------------------------------------------------------------------------- 글자 바꾸기


def first_text_item(chrome, para: int):
    return chrome.js(f"editor.doc.sections[0].paragraphs[{para}].items.find(i => 't' in i)")


def test_change_case_and_width(server, chrome, tmp_path):
    page = Page(chrome, server, make(tmp_path / "w.hwpx", False, "hello world ABC 123 straße", "ＡＢＣ　ｘｙｚ ｱｲｳ ｶﾞ ㄱ ﾡ ～"))
    # the first word is bold: the shapes stay
    select(chrome, 0, 0, 5)
    chrome.js("editor.setChar({bold: true}); 1")
    select(chrome, 0, 0, 26)

    def convert(kind: str) -> None:
        run(chrome, "format.changecase")
        chrome.wait("!!document.getElementById('changecase-dialog')")
        chrome.js(f"document.getElementById('cc-{kind}').click(); 1")
        dialog_ok(chrome, "changecase-dialog")

    def bold_words() -> list[bool]:
        return chrome.js("editor.doc.sections[0].paragraphs[0].items.filter(i => 't' in i).map(i => !!editor.env.cs(i.cs).bold)")

    undo_before = chrome.js("editor.undoStack.length")
    convert("upper")
    assert para_text(chrome, 0) == "HELLO WORLD ABC 123 STRAßE"  # ß stays: its capital would be two letters
    assert chrome.js("editor.undoStack.length") == undo_before + 1
    assert bold_words() == [True, False]
    # the selection still covers the converted text
    assert chrome.js("Math.abs(editor.sel.focus.off - editor.sel.anchor.off)") == 26
    convert("lower")
    assert para_text(chrome, 0) == "hello world abc 123 straße"
    convert("title")
    assert para_text(chrome, 0) == "Hello World Abc 123 Straße"
    convert("full")
    assert para_text(chrome, 0) == "Ｈｅｌｌｏ　Ｗｏｒｌｄ　Ａｂｃ　１２３　Ｓｔｒａßｅ"
    assert bold_words() == [True, False]
    convert("half")
    assert para_text(chrome, 0) == "Hello World Abc 123 Straße"
    chrome.js("editor.undo(); editor.undo(); 1")
    assert para_text(chrome, 0) == "Hello World Abc 123 Straße"  # (title again after two undos of full / half)
    # katakana, Hangul letters, voiced marks: half-width <-> full-width
    n = chrome.js("editor.doc.sections[0].paragraphs[1].items.map(i => i.t.length).reduce((a, b) => a + b, 0)")
    select(chrome, 1, 0, n)
    convert("half")
    assert para_text(chrome, 1) == "ABC xyz ｱｲｳ ｶﾞ ﾡ ﾡ ~"
    convert("full")
    assert para_text(chrome, 1) == "ＡＢＣ　ｘｙｚ　アイウ　ガ　ㄱ　ㄱ　～"
    # nothing selected: said, not done
    caret(chrome, 1, 0)
    run(chrome, "format.changecase")
    chrome.wait("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('먼저 선택'))")
    assert not chrome.js("!!document.getElementById('changecase-dialog')")
    page.save()


def test_text_conversions_unit(server, chrome, tmp_path):
    Page(chrome, server, make(tmp_path / "u.hwpx", False, "x"))
    got = chrome.js("""(async () => { const T = await import('/js/textconv.js');
      return [T.toHalf('ＡＢＣ　ａｂｃ１２３！～'), T.toFull('ABC abc 123!~'), T.toHalf('ガギグパヴ'), T.toFull('ｶﾞｷﾞｸﾞﾊﾟｳﾞ'),
        T.toHalf('ㄱㅏ'), T.toFull('\\uffa1\\uffc2'), T.title("it's a don't-stop mcDONALD"), T.upper('ǆ ß'), T.toHalf('￥￡'), T.toFull('¥£')]; })()""")
    assert got[0] == "ABC abc123!~"
    assert got[1] == "ＡＢＣ　ａｂｃ　１２３！～"
    assert got[2] == "ｶﾞｷﾞｸﾞﾊﾟｳﾞ"
    assert got[3] == "ガギグパヴ"
    assert got[4] == "ﾡￂ"
    assert got[5] == "ㄱㅏ"
    assert got[6] == "It's A Don't-Stop Mcdonald"
    assert got[7] == "Ǆ ß"
    assert got[8] == "¥£" and got[9] == "￥￡"


# ---------------------------------------------------------------------------------- 조판 부호 지우기


def build_controls(chrome) -> None:
    """A bookmark, a hyperlink, a hidden comment, an equation, a footnote and the table the sample has."""
    caret(chrome, 0, 0)
    chrome.js("editor.insertBookmark('mark1'); 1")
    select(chrome, 0, 0, 2)
    chrome.js("editor.applyHyperlink({target: 'https://example.com/'}); 1")
    caret(chrome, 1, 2)
    chrome.js("editor.insertComment('숨은 설명 글'); 1")
    chrome.js("editor.insertEquation({script: 'a+b', size: 1000, color: '#000000'}); 1")
    caret(chrome, 1, 1)
    chrome.js("editor.insertNote('footnote'); 1")
    chrome.js("editor.setSel(editor.firstPos('s0')); 1")


@FORMATS
def test_clear_controls_dialog_choice_scope_and_undo(server, chrome, tmp_path, hwp):
    path = make(tmp_path / ("x.hwp" if hwp else "x.hwpx"), hwp, "첫 문단", "둘째 문단", table=True)
    page = Page(chrome, server, path)
    build_controls(chrome)
    have = chrome.js("""(() => { const out = {}; const visit = ps => { for (const p of ps) for (const it of p.items) if (!('t' in it)) {
      out[it.kind] = (out[it.kind] || 0) + 1; if (it.lists) for (const l of it.lists) visit(l.paragraphs); } };
      visit(editor.doc.sections[0].paragraphs); return out; })()""")
    assert have["table"] == 1 and have["bookmark"] == 1 and have["comment"] == 1 and have["equation"] == 1 and have["footnote"] == 1
    assert have["fieldBegin"] == 1
    # nothing selected: the whole list is the scope, the dialog counts each kind
    run(chrome, "edit.clearctrl")
    chrome.wait("!!document.getElementById('clearctrl-dialog')")
    assert chrome.js("document.getElementById('cc-scope').textContent") == "현재 목록 전체"
    counts = chrome.js("Object.fromEntries([...document.querySelectorAll('.ctl-list input')].map(i => [i.value, [i.checked, i.disabled, i.parentElement.querySelector('.ctl-count').textContent]]))")
    assert counts["table"] == [True, False, "(1)"] and counts["link"] == [True, False, "(1)"] and counts["note"] == [True, False, "(1)"]
    assert counts["picture"] == [False, True, "(0)"]
    # keep the table and the equation, clear the rest in one step
    chrome.js("document.getElementById('cc-ctl-table').click(); document.getElementById('cc-ctl-equation').click(); 1")
    undo_before = chrome.js("editor.undoStack.length")
    dialog_ok(chrome, "clearctrl-dialog")
    assert chrome.js("editor.undoStack.length") == undo_before + 1
    left = chrome.js("""(() => { const out = {}; const visit = ps => { for (const p of ps) for (const it of p.items) if (!('t' in it)) {
      out[it.kind] = (out[it.kind] || 0) + 1; if (it.lists) for (const l of it.lists) visit(l.paragraphs); } };
      visit(editor.doc.sections[0].paragraphs); return out; })()""")
    assert left["table"] == 1 and left["equation"] == 1
    assert not any(k in left for k in ("bookmark", "comment", "footnote", "fieldBegin", "fieldEnd"))
    assert para_text(chrome, 0) == "첫 문단"  # the hyperlink's text stays
    # the link text is plain again (no link colour)
    assert chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[0].items[0].cs).color") != "#0000FF"
    chrome.js("editor.undo(); 1")
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.some(i => i.kind === 'fieldBegin')")
    assert chrome.js("editor.doc.sections[0].paragraphs[0].items.some(i => i.kind === 'bookmark')")
    chrome.js("editor.redo(); 1")
    page.save()
    back = read(path, hwp)
    assert len(kinds(back, "table")) == 1 and len(kinds(back, "equation")) == 1
    assert not kinds(back, "bookmark") and not kinds(back, "comment") and not kinds(back, "footnote")
    assert not [f for f in kinds(back, "fieldBegin")]
    keep(path, f"clearctrl-{'hwp' if hwp else 'hwpx'}")


def test_clear_controls_in_a_selection_only(server, chrome, tmp_path):
    page = Page(chrome, server, make(tmp_path / "y.hwpx", False, "가나다라", "마바사아"))
    caret(chrome, 0, 2)
    chrome.js("editor.insertBookmark('one'); 1")
    caret(chrome, 1, 2)
    chrome.js("editor.insertBookmark('two'); 1")
    select(chrome, 1, 0, 4)
    run(chrome, "edit.clearctrl")
    chrome.wait("!!document.getElementById('clearctrl-dialog')")
    assert chrome.js("document.getElementById('cc-scope').textContent") == "선택한 부분"
    assert chrome.js("document.querySelector('#cc-ctl-bookmark ~ .ctl-count').textContent") == "(1)"
    dialog_ok(chrome, "clearctrl-dialog")
    assert [b["name"] for b in kinds_js(chrome, "bookmark")] == ["one"]
    # a selection with nothing to clear is said, not opened
    select(chrome, 1, 0, 2)
    run(chrome, "edit.clearctrl")
    chrome.wait("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('지울 조판 부호가 없습니다'))")
    page.save()


def kinds_js(chrome, kind: str):
    return chrome.js(f"""(() => {{ const out = []; const visit = ps => {{ for (const p of ps) for (const it of p.items) if (!('t' in it)) {{
      if (it.kind === {json.dumps(kind)}) out.push(it); if (it.lists) for (const l of it.lists) visit(l.paragraphs); }} }};
      visit(editor.doc.sections[0].paragraphs); return out; }})()""")


# ----------------------------------------------------------------------------------------- 골라 붙이기

HTML = ('<html><body><!--StartFragment--><p>Plain <b>bold</b> <i>italic</i> <u>under</u> '
        '<span style="color: rgb(255, 0, 0); font-size: 20pt;">big red</span> <s>gone</s> x<sup>2</sup></p>'
        '<p style="text-align:center">second</p>'
        '<table><tr><th>머리</th><td>값1</td></tr><tr><td>가</td><td><b>나</b></td></tr></table>'
        '<ul><li>하나</li><li>둘</li></ul><!--EndFragment--></body></html>')


def paste_event(chrome, target: str, html: str = "", text: str = "", raw: str = "") -> None:
    chrome.js(f"""(() => {{ const dt = new DataTransfer();
      if ({json.dumps(html)}) dt.setData('text/html', {json.dumps(html)});
      if ({json.dumps(text)}) dt.setData('text/plain', {json.dumps(text)});
      if ({json.dumps(raw)}) dt.setData('application/x-opendocs-hwp', {json.dumps(raw)});
      const e = new ClipboardEvent('paste', {{clipboardData: dt, bubbles: true, cancelable: true}});
      ({target}).dispatchEvent(e); }})(); 1""")


def runs(chrome, para: int):
    """[(text, bold, italic, underline, strike, sup, size pt, color)] of a body paragraph."""
    return chrome.js(f"""editor.doc.sections[0].paragraphs[{para}].items.filter(i => 't' in i).map(i => {{
      const s = editor.env.cs(i.cs); return [i.t, !!s.bold, !!s.italic, s.underline !== 'NONE', !!s.strike, !!s.sup, s.size / 100, s.color]; }})""")


def test_pasting_html_keeps_bold_italic_underline_size_colour_and_tables(server, chrome, tmp_path):
    path = make(tmp_path / "h.hwpx", False, "앞", "뒤")
    page = Page(chrome, server, path)
    caret(chrome, 0, chrome.js("editor.doc.sections[0].paragraphs[0].items.reduce((n, i) => n + ('t' in i ? i.t.length : 1), 0)"))
    n_before = chrome.js("editor.undoStack.length")
    paste_event(chrome, "editor.input", html=HTML, text="Plain bold italic under big red gone x2\nsecond")
    assert chrome.js("editor.undoStack.length") == n_before + 1
    r = runs(chrome, 0)
    texts = [x[0] for x in r]
    assert texts[0].startswith("앞Plain ") or texts[0] == "앞Plain "
    by = {x[0]: x for x in r}
    assert by["bold"][1] and not by["bold"][2]
    assert by["italic"][2]
    assert by["under"][3]
    assert by["big red"][6] == 20 and by["big red"][7].upper() == "#FF0000"
    assert by["gone"][4]
    assert by["2"][5]
    # the second HTML paragraph is centred
    assert chrome.js("editor.env.ps(editor.doc.sections[0].paragraphs[1].ps).align") == "CENTER"
    assert para_text(chrome, 1) == "second"
    # the table is a table
    tables = kinds_js(chrome, "table")
    assert len(tables) == 1 and tables[0]["rows"] == 2 and tables[0]["cols"] == 2
    cells = {(c["row"], c["col"]): "".join(i["t"] for i in c["paragraphs"][0]["items"]) for c in tables[0]["lists"] if not c.get("caption")}
    assert cells == {(0, 0): "머리", (0, 1): "값1", (1, 0): "가", (1, 1): "나"}
    assert any(p.startswith("• 하나") or p == "• 하나" for p in chrome.js("editor.doc.sections[0].paragraphs.map(p => p.items.map(i => i.t ?? '').join(''))"))
    assert para_text(chrome, chrome.js("editor.doc.sections[0].paragraphs.length") - 1) == "뒤"
    chrome.js("editor.undo(); 1")
    assert para_text(chrome, 0) == "앞" and not kinds_js(chrome, "table")
    chrome.js("editor.redo(); 1")
    page.save()
    back = read(path, False)
    assert len(kinds(back, "table")) == 1
    cs_big = [back["charShapes"][i["cs"]] for i in back["sections"][0]["paragraphs"][0]["items"] if i.get("t") == "big red"][0]
    assert cs_big["size"] == 2000 and cs_big["color"].upper() == "#FF0000"
    keep(path, "pastehtml-hwpx")
    # plain pastes (no style in the HTML) stay plain text
    caret(chrome, 0, 0)
    paste_event(chrome, "editor.input", html="<meta charset='utf-8'><span>just text</span>", text="just text")
    assert para_text(chrome, 0).startswith("just text")


def test_paste_special_dialog_modes(server, chrome, tmp_path):
    path = make(tmp_path / "p.hwpx", False, "굵은 글", "목표")
    page = Page(chrome, server, path)
    select(chrome, 0, 0, 2)
    chrome.js("editor.setChar({bold: true, color: '#0000FF'}); 1")
    assert menu_has(chrome, "edit.pastespecial")

    def special(mode: str, html: str = HTML, text: str = "Plain bold\nsecond") -> None:
        chrome.js("editor.focus(); 1")
        chrome.key("v", ctrl=True, alt=True)
        chrome.wait("!!document.getElementById('pastespecial-dialog')")
        paste_event(chrome, "document.getElementById('pastespecial-dialog')", html=html, text=text)
        chrome.wait("document.getElementById('ps-info').textContent.includes('HTML')")
        chrome.js(f"document.querySelector('input[name=\"ps-mode\"][value=\"{mode}\"]').click(); 1")
        dialog_ok(chrome, "pastespecial-dialog")

    # 텍스트만: the words, in the shape at the caret (blue bold)
    caret(chrome, 1, 0)
    special("text")
    assert para_text(chrome, 1).startswith("Plain bold")
    assert not kinds_js(chrome, "table")
    chrome.js("editor.undo(); 1")
    # 현재 모양에 맞춤: structure kept (the table), but every run takes the caret's shape
    caret(chrome, 1, 0)
    special("fit")
    assert len(kinds_js(chrome, "table")) == 1
    r = runs(chrome, 1)
    assert all(x[1] == r[0][1] and x[7] == r[0][7] and x[6] == r[0][6] for x in r) and not any(x[2] or x[3] for x in r)
    chrome.js("editor.undo(); 1")
    # 원본 형식 유지: the source's look
    caret(chrome, 1, 0)
    special("keep")
    assert any(x[0] == "italic" and x[2] for x in runs(chrome, 1))
    assert len(kinds_js(chrome, "table")) == 1
    page.save()
    keep(path, "pastespecial-hwpx")


def test_paste_special_with_the_editors_own_copy(server, chrome, tmp_path):
    page = Page(chrome, server, make(tmp_path / "o.hwpx", False, "가나다", "라마바"))
    select(chrome, 0, 0, 2)
    chrome.js("editor.setChar({bold: true}); 1")
    select(chrome, 0, 0, 2)
    raw = chrome.js("""(() => { const dt = new DataTransfer(); const e = new ClipboardEvent('copy', {clipboardData: dt, bubbles: true, cancelable: true});
      editor.input.dispatchEvent(e); return dt.getData('application/x-opendocs-hwp'); })()""")
    assert raw and chrome.js("editor.lastCopy.text") == "가나"
    caret(chrome, 1, 3)
    chrome.key("v", ctrl=True, alt=True)
    chrome.wait("!!document.getElementById('pastespecial-dialog')")
    chrome.wait("document.getElementById('ps-info').textContent.includes('편집기') || document.getElementById('ps-info').textContent.includes('글 2자')")
    chrome.js("document.querySelector('input[name=\"ps-mode\"][value=\"keep\"]').click(); 1")
    dialog_ok(chrome, "pastespecial-dialog")
    assert para_text(chrome, 1) == "라마바가나"
    assert chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[1].items[1].cs).bold")
    chrome.js("editor.undo(); 1")
    chrome.js("editor.focus(); 1")
    chrome.key("v", ctrl=True, alt=True)
    chrome.wait("!!document.getElementById('pastespecial-dialog')")
    chrome.wait("document.getElementById('ps-info').textContent.includes('글 2자')")
    chrome.js("document.querySelector('input[name=\"ps-mode\"][value=\"fit\"]').click(); 1")
    dialog_ok(chrome, "pastespecial-dialog")
    assert para_text(chrome, 1).endswith("가나")
    assert not chrome.js("editor.env.cs(editor.doc.sections[0].paragraphs[1].items.at(-1).cs).bold")
    page.save()


# ----------------------------------------------------------------------------------------- 자동 고침


def type_chars(chrome, text: str) -> None:
    for ch in text:
        chrome.type(ch)


def end_of(chrome, para: int) -> None:
    chrome.js(f"""editor.setSel({{list: 's0', para: {para}, off: editor.doc.sections[0].paragraphs[{para}].items.reduce((n, i) => n + ('t' in i ? i.t.length : 1), 0)}});
      editor.focus(); 1""")


def test_auto_correct_table_toggle_and_dialog(server, chrome, tmp_path):
    path = make(tmp_path / "a.hwpx", False, "", "")
    page = Page(chrome, server, path)
    chrome.js("localStorage.removeItem('opendocs-hwp.autocorrect'); 1")
    try:
        chrome.js("editor.focus(); 1")
        end_of(chrome, 0)
        type_chars(chrome, "(c) 2027 a-->b 1/2 3/4. 11/2 ")
        assert para_text(chrome, 0) == "© 2027 a→b ½ ¾. 11/2 "
        # one undo step per typed group, words untouched
        end_of(chrome, 1)
        type_chars(chrome, "Hello wrold (r)(tm)")
        assert para_text(chrome, 1) == "Hello wrold ®™"
        # the double space is an option: off by default
        end_of(chrome, 1)
        type_chars(chrome, "  x")
        assert para_text(chrome, 1) == "Hello wrold ®™  x"

        # the dialog: switch the double space on, add a rule, delete one
        run(chrome, "tools.autocorrect")
        chrome.wait("!!document.getElementById('autocorrect-dialog')")
        assert chrome.js("document.getElementById('ac-on').checked") and not chrome.js("document.getElementById('ac-double').checked")
        assert chrome.js("document.querySelectorAll('#ac-rows tr').length") >= 10
        chrome.js("document.getElementById('ac-double').click(); document.getElementById('ac-add').click(); 1")
        chrome.js("""(() => { const rows = document.querySelectorAll('#ac-rows tr'); const last = rows[rows.length - 1];
          last.querySelector('.ac-from').value = '(k)'; last.querySelector('.ac-to').value = '킹'; })(); 1""")
        chrome.js("[...document.querySelectorAll('#ac-rows tr')].find(r => r.querySelector('.ac-from').value === '1/3').querySelector('.ac-del').click(); 1")
        press(chrome, "autocorrect-dialog-ok")
        closed(chrome, "autocorrect-dialog")
        saved = chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.autocorrect'))")
        assert saved["on"] and saved["doubleSpace"] and {"from": "(k)", "to": "킹"} in saved["rules"]
        assert not any(r["from"] == "1/3" for r in saved["rules"])
        end_of(chrome, 1)
        type_chars(chrome, "  (k) 1/3 ")
        assert para_text(chrome, 1) == "Hello wrold ®™  x 킹 1/3 "  # the double space typed now collapses; the old one stays

        # a bad rule is refused with a message
        run(chrome, "tools.autocorrect")
        chrome.wait("!!document.getElementById('autocorrect-dialog')")
        chrome.js("document.getElementById('ac-add').click(); 1")
        press(chrome, "autocorrect-dialog-ok")
        # (an empty rule is either refused with a message or dropped and the dialog closes: both are fine)
        msg = chrome.js("(document.querySelector('#autocorrect-dialog .dlg-error') || {textContent: ''}).textContent")
        assert msg == "" or "빈" in msg
        if chrome.js("!!document.getElementById('autocorrect-dialog')"):
            press(chrome, "autocorrect-dialog-cancel")
        closed(chrome, "autocorrect-dialog")

        # the toggle: off means nothing is replaced (and stays off after a reload of the page)
        assert chrome.js("registry.isChecked('tools.autocorrect.toggle')")
        run(chrome, "tools.autocorrect.toggle")
        assert not chrome.js("registry.isChecked('tools.autocorrect.toggle')")
        end_of(chrome, 0)
        type_chars(chrome, "(c)")
        assert para_text(chrome, 0).endswith("(c)")
        page = Page(chrome, server, path)
        assert not chrome.js("registry.isChecked('tools.autocorrect.toggle')")
        run(chrome, "tools.autocorrect.toggle")
        assert chrome.js("registry.isChecked('tools.autocorrect.toggle')")
        # selected text and pasted text are never corrected
        chrome.js("editor.focus(); 1")
        end_of(chrome, 0)
        paste_event(chrome, "editor.input", text=" (c)")
        assert para_text(chrome, 0).endswith(" (c)")
    finally:
        chrome.js("localStorage.removeItem('opendocs-hwp.autocorrect'); 1")
