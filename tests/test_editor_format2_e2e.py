"""Advanced character/paragraph formatting, tab settings and the ruler in the browser (headless Chrome): the 확장 tabs
of the dialogs, tab stops and fills in the layout, line-break modes, keep-with-next / widow-orphan / page break before,
and the ruler markers. Saved files are read back and validated. Skipped when Chrome is not installed."""

from __future__ import annotations

import json

import pytest

from cdp import find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_pagesetup_e2e import caret_at, click, name, read, set_field
from test_editor_styles_e2e import check_field, close, open_dialog, tab

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
LINE = {"lineType": "FIXED", "lineValue": 2000, "before": 0, "after": 0}
PAGE_LINES = 33  # lines of 2000 HWPUNIT on the default A4 page (what the layout fits; the last one needs only its height)


_serial = [0]


def build(path, hwp, specs, tabdefs=()):
    """A document whose paragraphs have the given text runs, char and paragraph changes (and tab definitions).
    Written to a fresh file next to `path` (the server keeps one open document per path)."""
    _serial[0] += 1
    path = path.with_name(f"{path.stem}-{_serial[0]}{path.suffix}")
    doc = HwpxDocument()
    for _ in specs:
        doc.add_paragraph("x")
    data = doc.to_hwp_bytes() if hwp else doc.to_bytes()
    ad = load(data)
    m = ad.export()
    paras = m["sections"][0]["paragraphs"]
    cs, ps = m["charShapes"], m["paraShapes"]
    base_cs = next(i["cs"] for i in paras[0]["items"] if "t" in i)
    base_ps = paras[0]["ps"]
    tab_base = len(m["tabDefs"])
    for d in tabdefs:
        m["tabDefs"].append({"id": len(m["tabDefs"]), **d})
    cache = {}

    def shape(table, base, changes):
        key = (id(table), json.dumps(changes, sort_keys=True))
        if key not in cache:
            if not changes:
                cache[key] = base
            else:
                table.append(dict(table[base], id=len(table), base=base, **changes))
                cache[key] = len(table) - 1
        return cache[key]

    for p, spec in zip(paras, specs):
        runs = spec.get("runs") or [(spec.get("text", ""), {})]
        p["items"] = [i for i in p["items"] if "t" not in i] + [{"t": t, "cs": shape(cs, base_cs, c)} for t, c in runs]
        pc = dict(spec.get("para", {}))
        if "tab" in spec:
            pc["tabDef"] = tab_base + spec["tab"]
        p["ps"] = shape(ps, base_ps, pc)
        if spec.get("pageBreak"):
            p["pageBreak"] = True
    ad.apply(m)
    path.write_bytes(ad.to_bytes())
    return path


def fill(n, label):
    return [{"text": f"{label} {k}", "para": LINE, "pageBreak": k == 0} for k in range(n)]


def open_measured(chrome_, server_, path):
    """Open a built document and lay it out by measuring (the writer's stored line segments are only a rough guess)."""
    page = Page(chrome_, server_, path)
    chrome_.js("""(async () => { const L = await import('/js/layout.js'); L.options.useStored = false; editor.update(); })()""")
    return page


def page_of(chrome_, para, li=0):
    return chrome_.js(f"""editor.layout.pages.findIndex(p => p.items.some(e => e.k === 'line' && e.list === 's0' && e.pi === {para} && e.li === {li}))""")


def line_counts(chrome_):
    return chrome_.js("editor.layout.pages.map(p => p.items.filter(e => e.k === 'line').length)")


# -- 글자 모양 확장 -----------------------------------------------------------------------------------------------


@FORMATS
def test_char_extension_tab_applies_draws_and_saves(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "cx", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    page.click(*page.line_point("s0", 1))
    chrome.js("editor.sel = {anchor: {list: 's0', para: 1, off: 0}, focus: {list: 's0', para: 1, off: 5}}; editor.paintSelection(); 1")
    open_dialog(chrome, "#fmt-chardlg", "#char-dialog")
    tab(chrome, "char-dialog", 2)
    # per-language settings: the Latin font, the Latin size, the Hangul raise
    set_field(chrome, "#cx-face-1", "Arial")
    set_field(chrome, "#cx-rel-1", "70")
    set_field(chrome, "#cx-off-0", "20")
    set_field(chrome, "#cx-ratio-2", "80")
    set_field(chrome, "#cx-ushape", "WAVE")
    set_field(chrome, "#cx-ucolor", "#0000ff")
    set_field(chrome, "#cx-outline", "SOLID")
    set_field(chrome, "#cx-shadow", "CONTINUOUS")
    set_field(chrome, "#cx-shadow-color", "#ff0000")
    set_field(chrome, "#cx-shadow-x", "15")
    set_field(chrome, "#cx-shadow-y", "-10")
    set_field(chrome, "#cx-relief", "engrave")
    set_field(chrome, "#cx-symmark", "RING_ABOVE")
    set_field(chrome, "#cx-sshape", "DASH")
    check_field(chrome, "#cx-kerning", True)
    check_field(chrome, "#cx-fontspace", True)
    click(chrome, "#char-dialog-ok")
    close(chrome, "#char-dialog")
    cs = chrome.js("(() => { const p = editor.doc.sections[0].paragraphs[1]; return editor.env.cs(p.items.find(i => 't' in i).cs); })()")
    assert cs["faces"][1] == "Arial" and cs["faces"][0] != "Arial"
    assert cs["relSize"][1] == 70 and cs["relSize"][0] == 100
    assert cs["offset"][0] == 20 and cs["ratio"][2] == 80 and cs["ratio"][0] == 100
    assert (cs["underline"], cs["underlineShape"], cs["underlineColor"]) == ("BOTTOM", "WAVE", "#0000FF")
    assert (cs["outline"], cs["shadow"], cs["shadowColor"], cs["shadowX"], cs["shadowY"]) == ("SOLID", "CONTINUOUS", "#FF0000", 15, -10)
    assert cs["engrave"] and not cs["emboss"] and cs["symMark"] == "RING_ABOVE"
    assert cs["strike"] and cs["strikeShape"] == "DASH"  # choosing a shape turns the line on
    assert cs["useKerning"] and cs["useFontSpace"]
    # drawn: outline stroke, the wave path under the text, the ring marks
    chrome.wait("document.querySelector('.page svg.content path') !== null && document.querySelector('.page svg.content circle') !== null")
    svg = chrome.js("document.querySelector('.page svg.content').innerHTML")
    assert 'stroke="#000000"' in svg or "stroke=" in svg
    assert "<path" in svg and "<circle" in svg
    assert chrome.js("editor.undoStack.length") == 1
    page.save()
    back = read(path, hwp)
    q = back["sections"][0]["paragraphs"][1]
    saved = back["charShapes"][next(i["cs"] for i in q["items"] if "t" in i)]
    for key in ("underlineShape", "outline", "shadow", "shadowColor", "shadowX", "shadowY", "engrave", "symMark",
                "strikeShape", "useKerning", "useFontSpace", "relSize", "offset", "ratio", "faces"):
        assert saved[key] == cs[key], key
    assert not page.errors()


def test_char_extension_untouched_leaves_the_shape_alone(server, chrome, tmp_path):  # noqa: F811
    path = name(tmp_path, "cn", False)
    page = Page(chrome, server, sample(path))
    page.click(*page.line_point("s0", 1))
    chrome.js("editor.sel = {anchor: {list: 's0', para: 1, off: 0}, focus: {list: 's0', para: 1, off: 3}}; editor.paintSelection(); 1")
    n = chrome.js("editor.doc.charShapes.length")
    open_dialog(chrome, "#fmt-chardlg", "#char-dialog")
    tab(chrome, "char-dialog", 2)
    click(chrome, "#char-dialog-ok")
    close(chrome, "#char-dialog")
    assert chrome.js("editor.doc.charShapes.length") == n and not chrome.js("editor.dirty")


# -- 문단 모양 확장 + 탭 설정 -----------------------------------------------------------------------------------------


@FORMATS
def test_para_extension_tab_and_tab_dialog(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "px", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    page.click(*page.line_point("s0", 1))
    n_tabs = chrome.js("editor.doc.tabDefs.length")
    open_dialog(chrome, "#fmt-paradlg", "#para-dialog")
    tab(chrome, "para-dialog", 2)
    set_field(chrome, "#px-break-nonlatin", "BREAK_WORD")
    set_field(chrome, "#px-break-latin", "HYPHENATION")
    set_field(chrome, "#px-minspace", "70")
    check_field(chrome, "#px-widow", True)
    check_field(chrome, "#px-keepnext", True)
    check_field(chrome, "#px-keeplines", True)
    check_field(chrome, "#px-pagebreak", True)
    set_field(chrome, "#px-linewrap", "SQUEEZE")
    set_field(chrome, "#px-valign", "BOTTOM")
    check_field(chrome, "#px-grid", False)
    # the 탭 설정 button opens the tab dialog on top; two stops and the auto tabs
    click(chrome, "#px-tabs")
    chrome.wait("!!document.querySelector('#tab-dialog[open]')")
    click(chrome, "#td-add")
    set_field(chrome, "#td-pos-0", "40")
    set_field(chrome, "#td-type-0", "RIGHT")
    set_field(chrome, "#td-leader-0", "DOT")
    click(chrome, "#td-add")
    set_field(chrome, "#td-pos-1", "100")
    set_field(chrome, "#td-type-1", "CENTER")
    check_field(chrome, "#td-auto-left", True)
    click(chrome, "#tab-dialog-ok")
    close(chrome, "#tab-dialog")
    assert chrome.js("document.querySelector('#px-tabs-info').textContent").startswith("탭 2개")
    click(chrome, "#para-dialog-ok")
    close(chrome, "#para-dialog")
    ps = chrome.js("editor.env.ps(editor.doc.sections[0].paragraphs[1].ps)")
    assert (ps["breakNonLatin"], ps["breakLatin"], ps["condense"], ps["lineWrap"], ps["vAlign"]) == ("BREAK_WORD", "HYPHENATION", 30, "SQUEEZE", "BOTTOM")
    assert ps["widowOrphan"] and ps["keepWithNext"] and ps["keepLines"] and ps["pageBreakBefore"] and ps["snapToGrid"] is False
    assert ps["tabDef"] == n_tabs
    assert chrome.js("editor.doc.tabDefs.length") == n_tabs + 1
    assert chrome.js("editor.doc.tabDefs[%d]" % n_tabs) == {
        "id": n_tabs, "autoLeft": True, "autoRight": False,
        "tabs": [{"pos": 4000, "type": "RIGHT", "leader": "DOT"}, {"pos": 10000, "type": "CENTER", "leader": "NONE"}]}
    assert chrome.js("editor.undoStack.length") == 1
    page.save()
    back = read(path, hwp)
    q = back["sections"][0]["paragraphs"][1]
    saved = back["paraShapes"][q["ps"]]
    for key in ("breakNonLatin", "breakLatin", "condense", "lineWrap", "vAlign", "widowOrphan", "keepWithNext", "keepLines",
                "pageBreakBefore", "snapToGrid", "tabDef"):
        assert saved[key] == ps[key], key
    assert back["tabDefs"][n_tabs]["tabs"][0] == {"pos": 4000, "type": "RIGHT", "leader": "DOT"}
    assert back["tabDefs"][n_tabs]["autoLeft"] is True
    assert not page.errors()


def test_tab_dialog_refuses_duplicates_and_reuses_definitions(server, chrome, tmp_path):  # noqa: F811
    path = name(tmp_path, "td", False)
    page = Page(chrome, server, sample(path))
    page.click(*page.line_point("s0", 0))
    click(chrome, "#fmt-tabdlg")
    chrome.wait("!!document.querySelector('#tab-dialog[open]')")
    click(chrome, "#td-add")
    click(chrome, "#td-add")
    set_field(chrome, "#td-pos-0", "30")
    set_field(chrome, "#td-pos-1", "30")
    click(chrome, "#tab-dialog-ok")
    assert "같은 위치" in chrome.js("document.querySelector('#tab-dialog-error').textContent")
    set_field(chrome, "#td-pos-1", "60")
    click(chrome, "#tab-dialog-ok")
    close(chrome, "#tab-dialog")
    n = chrome.js("editor.doc.tabDefs.length")
    # the same stops again find the definition made before
    page.click(*page.line_point("s0", 1))
    click(chrome, "#fmt-tabdlg")
    chrome.wait("!!document.querySelector('#tab-dialog[open]')")
    click(chrome, "#td-add")
    click(chrome, "#td-add")
    set_field(chrome, "#td-pos-0", "30")
    set_field(chrome, "#td-pos-1", "60")
    click(chrome, "#tab-dialog-ok")
    close(chrome, "#tab-dialog")
    assert chrome.js("editor.doc.tabDefs.length") == n
    assert chrome.js("editor.env.ps(editor.doc.sections[0].paragraphs[1].ps).tabDef") == n - 1


# -- 탭 위치 ----------------------------------------------------------------------------------------------------------


def line_boxes(chrome_, para):
    """[(char, left x, right x)] of the first line of body paragraph `para` (x from the text area's left edge)."""
    return chrome_.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const r = L.indexLines(editor.layout).byPara.get('s0#{para}')[0];
      return r.line.boxes.map(b => [b.ch ?? (b.type === 'tab' ? '\\t' : ''), r.x + b.x - r.cx0, r.x + b.x + b.w - r.cx0, b.leader ?? null]);
    }})()""")


@FORMATS
def test_tab_stops_place_text(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "tabs", hwp)
    tabs = [
        {"autoLeft": False, "autoRight": False, "tabs": [{"pos": 20000, "type": "RIGHT", "leader": "DOT"}]},
        {"autoLeft": False, "autoRight": False, "tabs": [{"pos": 10000, "type": "LEFT", "leader": "SOLID"},
                                                          {"pos": 25000, "type": "CENTER", "leader": "NONE"}]},
        {"autoLeft": False, "autoRight": False, "tabs": [{"pos": 15000, "type": "DECIMAL", "leader": "NONE"}]},
        {"autoLeft": True, "autoRight": False, "tabs": []},
        {"autoLeft": False, "autoRight": True, "tabs": []},
    ]
    specs = [
        {"text": "제목\t17", "tab": 0},
        {"text": "가\t나나나나나", "tab": 1},
        {"text": "가\t나\t다다다", "tab": 1},
        {"text": "\t12.50", "tab": 2},
        {"text": "1.\t본문", "tab": 3, "para": {"left": 0, "indent": -3000}},
        {"text": "왼쪽\t끝", "tab": 4},
        {"text": "기본\t탭"},
    ]
    open_measured(chrome, server, build(path, hwp, specs, tabs))
    tol = 3
    # 오른쪽: the text after the tab ends at the stop, and the gap carries a leader
    b = line_boxes(chrome, 0)
    assert abs(b[-1][2] - 20000) < tol, b
    assert [x for x in b if x[0] == "\t"][0][3] == "DOT"
    # 왼쪽 stop at 10000, then 가운데 at 25000: the text is centred on it
    b = line_boxes(chrome, 1)
    assert abs(b[2][1] - 10000) < tol  # first char after the left tab
    b = line_boxes(chrome, 2)
    assert abs(b[2][1] - 10000) < tol
    mid = (b[4][1] + b[-1][2]) / 2
    assert abs(mid - 25000) < tol * 2, (mid, b)
    # 소수점: the "." sits at the stop
    b = line_boxes(chrome, 3)
    dot = next(x for x in b if x[0] == ".")
    assert abs(dot[1] - 15000) < tol * 2, b
    # 내어쓰기용 자동 탭: the first line's text starts where the later lines would
    b = line_boxes(chrome, 4)
    assert abs([x for x in b if x[0] == "본"][0][1] - 3000) < tol
    # 문단 오른쪽 끝 자동 탭: right aligned at the right margin
    b = line_boxes(chrome, 5)
    width = chrome.js("editor.layout.pages[0].g.body.w")
    assert abs(b[-1][2] - width) < tol
    # no custom stop: the default interval (8000)
    b = line_boxes(chrome, 6)
    assert abs([x for x in b if x[0] == "탭"][0][1] % 8000) < tol
    # the leader is drawn
    chrome.js("editor.visible.add(0); editor.paintPages(); 1")
    assert chrome.js("document.querySelectorAll('.page svg.content line').length") >= 2


# -- 줄 나눔, 쪽 나눔 --------------------------------------------------------------------------------------------------


def line_starts_after_space(chrome_, para):
    """[(first chars of the line, last char of the line before it, that line's hyphen flag)] for the lines after the first."""
    return chrome_.js(f"""(async () => {{
      const L = await import('/js/layout.js');
      const recs = L.indexLines(editor.layout).byPara.get('s0#{para}');
      const chars = r => r.line.boxes.filter(b => b.type === 'ch').map(b => b.ch);
      return recs.slice(1).map((r, k) => {{ const prev = recs[k]; const pc = chars(prev); return [chars(r).slice(0, 2).join(''), pc[pc.length - 1], !!prev.line.hyphen, pc.slice(-2).join('')]; }});
    }})()""")


@FORMATS
def test_line_break_modes(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "brk", hwp)
    ko = "가나다라 마바사아자 차카타파하 가나다라마바사 아자차카타파하 대한민국의 아름다운 금수강산 삼천리 화려강산"
    en = "Internationalization of extraordinarily long-winded documentation supercalifragilisticexpialidocious words"
    narrow = {"right": 30000}
    specs = [
        {"text": ko, "para": {**narrow, "breakNonLatin": "BREAK_WORD"}},
        {"text": ko, "para": {**narrow, "breakNonLatin": "KEEP_WORD"}},
        {"text": en, "para": {**narrow, "breakLatin": "KEEP_WORD"}},
        {"text": en, "para": {**narrow, "breakLatin": "HYPHENATION"}},
        {"text": en, "para": {**narrow, "breakLatin": "BREAK_WORD"}},
    ]
    open_measured(chrome, server, build(path, hwp, specs))
    # BREAK_WORD = 어절: every later line starts after a space; KEEP_WORD = 글자: some line starts inside a word
    assert all(c == " " for _, c, *_ in line_starts_after_space(chrome, 0))
    assert any(c != " " for _, c, *_ in line_starts_after_space(chrome, 1))
    # 단어: lines break at spaces (or the over-long word is cut where it does not fit);
    # 하이픈: a word is split with a hyphen at the line end; 글자: split anywhere, no hyphen
    word = line_starts_after_space(chrome, 2)
    hyph = line_starts_after_space(chrome, 3)
    char = line_starts_after_space(chrome, 4)
    assert not any(r[2] for r in word) and not any(r[2] for r in char)
    assert any(r[2] for r in hyph)
    assert any(r[1] not in " -" for r in char)
    # a hyphenated word keeps at least two letters on each side
    for first, last, hy, tail in hyph:
        if hy:
            assert first.isalpha() and len(first) == 2 and tail.isalpha() and len(tail) == 2


@FORMATS
def test_keep_with_next(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "kn", hwp)
    for on in (False, True):
        specs = fill(PAGE_LINES - 1, "채움")
        specs += [{"text": "제목", "para": {**LINE, "keepWithNext": on}}, {"text": "본문", "para": LINE}]
        open_measured(chrome, server, build(path, hwp, specs))
        head, body = PAGE_LINES - 1, PAGE_LINES
        assert page_of(chrome, head) == (1 if on else 0)  # the heading follows its text to the next page
        assert page_of(chrome, body) == 1
    # a chain of two keep-with-next paragraphs moves together
    specs = fill(PAGE_LINES - 2, "채움")
    specs += [{"text": "대제목", "para": {**LINE, "keepWithNext": True}}, {"text": "소제목", "para": {**LINE, "keepWithNext": True}},
              {"text": "본문", "para": LINE}]
    open_measured(chrome, server, build(path, hwp, specs))
    assert [page_of(chrome, k) for k in (PAGE_LINES - 2, PAGE_LINES - 1, PAGE_LINES)] == [1, 1, 1]


@FORMATS
def test_widow_orphan_and_keep_lines(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "wo", hwp)
    four = "첫째 줄\n둘째 줄\n셋째 줄\n넷째 줄"

    def counts(fills, **opts):
        specs = fill(fills, "채움") + [{"text": four, "para": {**LINE, **opts}}]
        open_measured(chrome, server, build(path, hwp, specs))
        return chrome.js(f"editor.layout.pages.map(p => p.items.filter(e => e.k === 'line' && e.pi === {fills}).length)")

    # three lines fit, one is left over (a widow): without the option the layout splits 3 + 1
    assert counts(PAGE_LINES - 3) == [3, 1]
    assert counts(PAGE_LINES - 3, widowOrphan=True) == [2, 2]
    # only one line fits (an orphan): the paragraph moves as a whole
    assert counts(PAGE_LINES - 1) == [1, 3]
    assert counts(PAGE_LINES - 1, widowOrphan=True) == [0, 4]
    # two lines fit: already fine for widow/orphan control, but 문단 보호 keeps the paragraph together
    assert counts(PAGE_LINES - 2, widowOrphan=True) == [2, 2]
    assert counts(PAGE_LINES - 2, keepLines=True) == [0, 4]
    # a paragraph taller than a page is split anyway
    long = "\n".join(f"{k}줄" for k in range(PAGE_LINES + 5))
    open_measured(chrome, server, build(path, hwp, [{"text": long, "para": {**LINE, "keepLines": True, "widowOrphan": True}}]))
    assert chrome.js("editor.layout.pages.map(p => p.items.filter(e => e.k === 'line').length)") == [PAGE_LINES, 5]


@FORMATS
def test_page_break_before(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "pb", hwp)
    specs = [{"text": "가"}, {"text": "나", "para": {"pageBreakBefore": True}}, {"text": "다"}, {"text": "라", "para": {"pageBreakBefore": True}}]
    open_measured(chrome, server, build(path, hwp, specs))
    assert [page_of(chrome, k) for k in range(4)] == [0, 1, 1, 2]


@FORMATS
def test_one_line_condense_and_valign(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "ol", hwp)
    long = "이 문장은 아주 길어서 한 줄에 다 들어가지 않을 수도 있는 문장입니다 가나다라마바사아자차카타파하 "
    spaced = "가 나 다 라 마 바 사 아 자 차 카 타 파 하 거 너 더 러 머 버 서 어 저 처 커 터 퍼 허 " * 2
    specs = [
        {"text": long, "para": {"right": 20000, "lineWrap": "BREAK"}},
        {"text": long, "para": {"right": 20000, "lineWrap": "SQUEEZE"}},
        {"text": long, "para": {"right": 20000, "lineWrap": "KEEP"}},
        {"text": spaced, "para": {"right": 25000, "condense": 0}},
        {"text": spaced, "para": {"right": 25000, "condense": 75}},
    ]
    open_measured(chrome, server, build(path, hwp, specs))
    n = lambda k: chrome.js(f"""(async () => {{ const L = await import('/js/layout.js'); return L.indexLines(editor.layout).byPara.get('s0#{k}').length; }})()""")
    assert n(0) > 1 and n(1) == 1 and n(2) == 1
    avail = chrome.js("editor.layout.pages[0].g.body.w") - 20000
    right = lambda k: chrome.js(f"""(async () => {{ const L = await import('/js/layout.js');
      const r = L.indexLines(editor.layout).byPara.get('s0#{k}')[0]; const b = r.line.boxes.filter(x => x.type === 'ch' && !x.space); const l = b[b.length - 1];
      return l.x + l.w; }})()""")
    assert right(1) <= avail + 5  # squeezed to fit
    assert right(2) > avail  # kept as is: runs over the margin
    # a smaller minimum space fits more text on a line
    assert n(4) <= n(3)
    first = lambda k: chrome.js(f"""(async () => {{ const L = await import('/js/layout.js');
      return L.indexLines(editor.layout).byPara.get('s0#{k}')[0].line.end; }})()""")
    assert first(4) >= first(3)


# -- 눈금자 -----------------------------------------------------------------------------------------------------------


def marker(chrome_, role, i=None):
    sel = f"#ruler [data-role='{role}']" + (f"[data-i='{i}']" if i is not None else "")
    r = chrome_.js(f"(() => {{ const r = document.querySelector(\"{sel}\").getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")
    return r


def ps_of(chrome_, para):
    return chrome_.js(f"editor.env.ps(editor.doc.sections[0].paragraphs[{para}].ps)")


@FORMATS
def test_ruler_markers_drag_and_tabs(server, chrome, tmp_path, hwp):  # noqa: F811
    path = name(tmp_path, "rl", hwp)
    page = Page(chrome, server, sample(path, hwp=hwp))
    assert chrome.js("document.querySelector('#ruler').hidden") is True
    click(chrome, "#fmt-ruler")
    assert chrome.js("document.querySelector('#ruler').hidden") is False
    assert chrome.js("document.querySelector('#fmt-ruler').getAttribute('aria-pressed')") == "true"
    page.click(*page.line_point("s0", 1))
    s = chrome.js("editor.scale()")
    roles = chrome.js("[...document.querySelectorAll('#ruler [data-role]')].map(g => g.dataset.role)")
    assert sorted(roles) == ["first", "left", "right"]
    # at rest the markers sit at the paragraph's margins (left 0, right 0 → text area edges)
    x0 = chrome.js("ruler.geometry.x0")
    width = chrome.js("ruler.geometry.width")
    assert abs(marker(chrome, "left")[0] - x0) < 1.5 and abs(marker(chrome, "right")[0] - (x0 + width * s)) < 1.5

    undo = chrome.js("editor.undoStack.length")
    # drag the left marker: the whole paragraph moves, indent stays
    mx, my = marker(chrome, "left")
    chrome.drag(mx, my, mx + 100, my)
    ps = ps_of(chrome, 1)
    assert abs(ps["left"] - 100 / s) < 400 and ps["indent"] == 0 and ps["left"] % 100 == 0
    assert chrome.js("editor.undoStack.length") == undo + 1
    # drag the first-line marker right: 들여쓰기, later lines stay
    left = ps["left"]
    mx, my = marker(chrome, "first")
    chrome.drag(mx, my, mx + 60, my)
    ps = ps_of(chrome, 1)
    assert ps["left"] == left and ps["indent"] > 0
    # ... and left of the other marker: 내어쓰기 (the margin follows the first line)
    mx, my = marker(chrome, "first")
    mx2 = marker(chrome, "left")[0]
    chrome.drag(mx, my, mx2 - 40, my)
    ps = ps_of(chrome, 1)
    assert ps["indent"] < 0 and ps["left"] + max(-ps["indent"], 0) == left
    # the right marker
    mx, my = marker(chrome, "right")
    chrome.drag(mx, my, mx - 80, my)
    ps = ps_of(chrome, 1)
    assert abs(ps["right"] - 80 / s) < 400 and ps["right"] > 0
    # one undo step each; undoing the drags restores the shape
    assert chrome.js("editor.undoStack.length") == undo + 4
    for _ in range(4):
        page.key("z", mod=True)
    assert ps_of(chrome, 1)["left"] == 0 and ps_of(chrome, 1)["right"] == 0
    assert chrome.js("editor.undoStack.length") == undo

    # a click on the ruler adds a left tab stop there
    ry = chrome.js("document.querySelector('#ruler').getBoundingClientRect().top") + 8
    chrome.click(x0 + 3000 * s, ry)
    tabs = chrome.js("editor.currentTabs()")
    assert len(tabs["tabs"]) == 1 and abs(tabs["tabs"][0]["pos"] - 3000) <= 100 and tabs["tabs"][0]["type"] == "LEFT"
    assert chrome.js("document.querySelectorAll('#ruler [data-role=tab]').length") == 1
    # drag it along; a second click adds another one
    tx, ty = marker(chrome, "tab", 0)
    chrome.drag(tx, ty, tx + 2000 * s, ty)
    assert abs(chrome.js("editor.currentTabs().tabs[0].pos") - 5000) <= 200
    chrome.click(x0 + 12000 * s, ry)
    assert len(chrome.js("editor.currentTabs().tabs")) == 2
    # dragging a stop off the ruler removes it
    tx, ty = marker(chrome, "tab", 1)
    chrome.drag(tx, ty, tx, ty - 120)
    assert len(chrome.js("editor.currentTabs().tabs")) == 1
    # the typed tab now lands on the stop
    page.save()
    back = read(path, hwp)
    ps = back["paraShapes"][back["sections"][0]["paragraphs"][1]["ps"]]
    assert len(back["tabDefs"][ps["tabDef"]]["tabs"]) == 1
    assert not page.errors()


def test_ruler_follows_the_caret_and_scroll(server, chrome, tmp_path):  # noqa: F811
    path = name(tmp_path, "rf", False)
    page = Page(chrome, server, build(name(tmp_path, "rf0", False), False, [
        {"text": "가", "para": {"left": 4000}}, {"text": "나", "para": {"left": 8000, "indent": 2000, "right": 3000}}]))
    click(chrome, "#fmt-ruler")
    page.click(*page.line_point("s0", 0))
    s = chrome.js("editor.scale()")
    x0 = chrome.js("ruler.geometry.x0")
    assert abs(marker(chrome, "left")[0] - (x0 + 4000 * s)) < 1.5
    page.click(*page.line_point("s0", 1))
    chrome.wait("Math.abs(document.querySelector('#ruler [data-role=first]').getBoundingClientRect().left + 5 - (ruler.geometry.x0 + 10000 * editor.scale())) < 2")
    assert abs(marker(chrome, "left")[0] - (x0 + 8000 * s)) < 1.5
    assert abs(marker(chrome, "right")[0] - (x0 + (chrome.js("ruler.geometry.width") - 3000) * s)) < 1.5
    # zoom changes the scale of the ruler too
    set_field(chrome, "#zoom", "150")
    chrome.wait("Math.abs(ruler.geometry.s - editor.scale()) < 1e-9")
    s2 = chrome.js("editor.scale()")
    assert s2 > s and abs(marker(chrome, "left")[0] - (chrome.js("ruler.geometry.x0") + 8000 * s2)) < 1.5
    click(chrome, "#fmt-ruler")
    assert chrome.js("document.querySelector('#ruler').hidden") is True
    assert not page.errors()
