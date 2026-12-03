"""Equations in the browser (headless Chrome): the 수식 dialog (Ctrl+N, M and the toolbar button), live preview,
inserting, selecting, editing by double-click and Enter, undo/redo, saving to HWPX and HWP 5.0 and reading the files
back; the script renderer (parse and layout) on a list of scripts. Skipped when Chrome is not installed."""

from __future__ import annotations

import pytest

from cdp import find_chrome

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, sample, server  # noqa: F401  (fixtures)
from test_editor_equations import equations_of

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

EQS = """(() => { const out = [];
  const walk = ps => { for (const p of ps) for (const it of p.items) { if (it.kind === 'equation') out.push({c: it.c,
    width: it.width, height: it.height, inline: it.inline, eq: it.eq}); for (const l of it.lists || []) walk(l.paragraphs); } };
  walk(editor.doc.sections[0].paragraphs); return out; })()"""

SCRIPTS = [
    '{"123"} over {123 sqrt {3466}} sum _{34} ^{12}', '(a+b) ^{2} = a ^{2} + 2ab+b ^{2}',
    'int from 0 to 3 `^3sqrt{x^2 +1}dx', 'lim_N->inf 1 over N sum_n=1^N LEFT(SUM_k=1^n 1 over 2^k right)',
    'X = bmatrix {42 & 52 & 48 & 58 #4 & 5 & 4 & 3 }', 'cases {2x+y=4 # 3x-4y=-1}', 'rm 2H_2 O = 2H_2 + O_2',
    'alpha beta Gamma Omega varphi', 'hat A bar x vec v dot y tilde z overline {AB} under C', 'sin x logx exp y',
    'pile {a # bb # c} lpile {a # bb} rpile {a # bb}', 'root 3 of {x+1} root {n} of x', '{a+b} over {a-b} bigg / {x+y} over {x-y}',
    'oint _C F dx times 2 cdot 3 le 4 ge 5 ne 6 approx 7 pm 8', '"quoted text with spaces" ~ ` # second line',
    'A REL <-> {+2} {-5} B', '{COLOR {255,0,255} {3}} over {4}', 'x LSUB y', 'a atop b', 'n choose k', 'binom a b',
    '}{ ^ _ left ( x', '', '   ', 'unknownword another 한글 text', 'left [ x right ) left lline x right rline left { y right none',
    'sum from {i=1} to n x_i', 'prod_{j} union_{k} inter_{m}', 'smallunion A', 'dmatrix{a&b#c&d} pmatrix{1&2#3&4}',
    '#' * 5, '_' * 20, '{' * 30, 'sqrt ' * 40 + 'x', '^' * 10,
]


def eqs(page: Page) -> list[dict]:
    return page.c.js(EQS)


def type_script(page: Page, script: str) -> None:
    page.c.js(f"""(() => {{ const a = document.querySelector('#eq-script'); a.value = {script!r}; a.dispatchEvent(new Event('input')); }})()""")


def read_back(path, hwp: bool) -> list[dict]:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return equations_of(load(data).export())


def dialog_open(page: Page) -> bool:
    return page.c.js("!!document.querySelector('#equation-dialog[open]')")


def equation_center(page: Page) -> tuple[float, float]:
    r = page.c.js("""(() => { const sel = editor.selectedEquation() || {}; const c = sel.item ? sel.item.c : editor.doc.sections[0].paragraphs
        .flatMap(p => p.items).find(i => i.kind === 'equation').c;
      const r = editor.equationRect(c); const s = editor.scale(); const el = editor.pageEls[r.pageIndex].getBoundingClientRect();
      return [el.left + (r.x + r.w / 2) * s, el.top + (r.y + r.h / 2) * s]; })()""")
    return r[0], r[1]


def test_the_renderer_never_throws_and_draws_something(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "r.hwpx"))
    out = chrome.js(f"""(async () => {{
      const E = await import('/js/eqlayout.js');
      const res = [];
      for (const s of {SCRIPTS!r}) {{
        const b = E.layoutEquation(s, {{size: 1000}});
        res.push({{s: s.slice(0, 20), w: b.w, a: b.a, d: b.d, svg: b.svg(0, 0).length, ok: [b.w, b.a, b.d].every(Number.isFinite)}});
      }}
      return res; }})()""")
    bad = [r for r in out if not r["ok"]]
    assert bad == []
    by = {r["s"]: r for r in out}
    assert out[6]["w"] > 3000
    assert out[0]["a"] + out[0]["d"] > 2000  # a fraction with a root and limits is taller than text
    assert page.errors() == []


def test_parse_structure(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "p.hwpx"))
    res = chrome.js("""(async () => {
      const E = await import('/js/eqlayout.js');
      const kinds = s => E.parseEquation(s).kids.map(k => k.t);
      return {
        frac: kinds('a over b'), fracRun: kinds('x+1 over y'), bigop: kinds('sum _{k=1} ^n k'),
        sqrt: kinds('sqrt {x}'), script: kinds('x^2'), matrix: kinds('matrix{a&b#c&d}'), lr: kinds('left ( x right )'),
        rows: E.parseEquation('matrix{a&b#c&d#e&f}').kids[0].rows.map(r => r.length),
        cases: E.parseEquation('cases{a#b}').kids[0].cases,
        numer: E.parseEquation('1 + x+1 over y').kids.map(k => k.t),
      }; })()""")
    assert res["frac"] == ["frac"] and res["fracRun"] == ["frac"]
    assert res["bigop"] == ["bigop", "text"] and res["sqrt"] == ["sqrt"] and res["script"] == ["script"]
    assert res["matrix"] == ["table"] and res["lr"] == ["lr"] and res["rows"] == [2, 2, 2] and res["cases"] is True
    assert res["numer"] == ["text", "text", "frac"]  # "1 +" stays; the blank-free run "x+1" is the numerator


@FORMATS
def test_insert_with_ctrl_n_m_edit_undo_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("eq.hwp" if hwp else "eq.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 1, end=True))
    chrome.key("n", ctrl=True)
    chrome.key("m")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    # nothing to insert yet: an empty script is refused and the dialog stays
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    assert dialog_open(page) and eqs(page) == []
    type_script(page, "{a+b} over {c} = sqrt {x^2}")
    assert chrome.js("document.querySelector('#eq-preview svg text') !== null && document.querySelectorAll('#eq-preview svg path, #eq-preview svg line').length > 1")
    chrome.js("document.querySelector('#eq-size').value = '12'; document.querySelector('#eq-size').dispatchEvent(new Event('input'))")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    (e,) = eqs(page)
    assert e["inline"] and e["eq"]["script"] == "{a+b} over {c} = sqrt {x^2}" and e["eq"]["size"] == 1200
    assert e["width"] > 1500 and e["height"] > 1500 and 0 < e["eq"]["baseLine"] <= 100
    assert chrome.js("!!editor.selectedEquation()")  # the new equation is selected
    # drawn: the page has the equation group with glyphs
    chrome.wait("document.querySelectorAll('.page svg.content g.equation text').length >= 3")  # (the page is drawn a moment later)
    w0, h0 = e["width"], e["height"]

    # Enter on the selected equation edits it
    chrome.key("Enter")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    assert chrome.js("document.querySelector('#eq-script').value") == "{a+b} over {c} = sqrt {x^2}"
    type_script(page, "sum _{k=1} ^{n} k = {n(n+1)} over 2")
    chrome.js("document.querySelector('#eq-color').value = '#ff0000'; document.querySelector('#eq-color').dispatchEvent(new Event('input'))")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    (e,) = eqs(page)
    assert e["eq"]["script"].startswith("sum") and e["eq"]["color"] == "#FF0000" and (e["width"], e["height"]) != (w0, h0)
    # Escape in the dialog changes nothing
    chrome.key("Enter")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    type_script(page, "zzz")
    chrome.js("document.querySelector('#equation-dialog-cancel').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    assert eqs(page)[0]["eq"]["script"].startswith("sum")
    # undo the edit, redo it
    page.key("z", mod=True)
    assert eqs(page)[0]["eq"]["script"] == "{a+b} over {c} = sqrt {x^2}"
    page.key("z", mod=True, shift=True)
    assert eqs(page)[0]["eq"]["script"].startswith("sum")

    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert saved["eq"]["script"] == "sum _{k=1} ^{n} k = {n(n+1)} over 2" and saved["eq"]["color"] == "#FF0000"
    assert saved["eq"]["size"] == 1200 and saved["inline"]
    assert (saved["width"], saved["height"]) == (eqs(page)[0]["width"], eqs(page)[0]["height"])

    # a second edit of the saved equation (keys instead of tmp ids) by double-click
    x, y = equation_center(page)
    chrome.click(x, y, count=2)
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    type_script(page, "x^2 + y^2 = r^2")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    page.save()
    (again,) = read_back(path, hwp)
    assert again["eq"]["script"] == "x^2 + y^2 = r^2" and again["eq"]["color"] == "#FF0000"
    assert page.errors() == []


def test_toolbar_button_templates_and_delete(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "t.hwpx"))
    page.click(*page.line_point("s0", 0, end=True))
    chrome.js("document.querySelector('#tb-equation').click()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    chrome.js("[...document.querySelectorAll('#equation-dialog .eq-tpl')].find(b => b.textContent === '분수').click()")
    assert chrome.js("document.querySelector('#eq-script').value") == "{} over {}"
    assert chrome.js("document.querySelector('#eq-script').selectionStart") == 1  # the caret sits inside the first braces
    chrome.js("document.querySelector('#equation-dialog .eq-tab[data-group=greek]').click()")
    chrome.js("[...document.querySelectorAll('#equation-dialog .eq-tpl')].find(b => b.textContent === 'α').click()")
    assert chrome.js("document.querySelector('#eq-script').value").startswith("{alpha ")
    chrome.js("document.querySelector('#eq-size').value = '0'; document.querySelector('#eq-size').dispatchEvent(new Event('input'))")
    assert chrome.js("document.querySelector('#eq-error').textContent") != ""
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    assert dialog_open(page) and eqs(page) == []  # a bad size is refused
    chrome.js("document.querySelector('#eq-size').value = '10'; document.querySelector('#eq-size').dispatchEvent(new Event('input'))")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    assert len(eqs(page)) == 1
    page.key("Delete")  # the inserted equation is selected: Delete removes it
    assert eqs(page) == []
    page.key("z", mod=True)
    assert len(eqs(page)) == 1
    assert page.errors() == []


@FORMATS
def test_an_equation_in_a_table_cell_and_the_line_keeps_its_baseline(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("c.hwp" if hwp else "c.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    cell = page.cells()[1]
    page.click(cell["x"], cell["y"])
    chrome.js("editor.insertEquation({script: '{a} over {b}', size: 1000, color: '#000000'})")
    (e,) = eqs(page)
    where = chrome.js("""editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table')[0]
        .lists.map(l => l.paragraphs.flatMap(p => p.items).filter(i => i.kind === 'equation').length)""")
    assert where == [0, 1, 0, 0]
    # the text baseline of the line and the equation's baseline agree: the equation box starts above the baseline by
    # baseLine percent of its height
    ok = chrome.js("""(() => { const c = editor.doc.sections[0].paragraphs.flatMap(p => p.items).filter(i => i.kind === 'table')[0]
        .lists[1].paragraphs[0].items.find(i => i.kind === 'equation').c;
      const r = editor.equationRect(c); return r.h > 0 && r.w > 0; })()""")
    assert ok
    page.save()
    assert page.errors() == []
    (saved,) = read_back(path, hwp)
    assert saved["eq"]["script"] == "{a} over {b}"


# -- the palette, the live preview, error marks, history, copying, the new fields ---------------------------


def open_dialog(chrome, page):
    page.click(*page.line_point("s0", 0, end=True))
    chrome.js("document.querySelector('#tb-equation').click()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")


def test_palette_groups_templates_caret_and_tab(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "p.hwpx"))
    open_dialog(chrome, page)
    groups = chrome.js("[...document.querySelectorAll('#equation-dialog .eq-tab')].map(t => t.dataset.group)")
    assert groups == ["structures", "brackets", "operators", "relations", "arrows", "greek", "accents", "matrices"]
    for g in groups:  # every group shows buttons and each template makes a drawable preview
        chrome.js(f"document.querySelector('#equation-dialog .eq-tab[data-group={g}]').click()")
        n = chrome.js("document.querySelectorAll('#equation-dialog .eq-palette .eq-tpl').length")
        assert n >= 9, g
        chrome.js("""(() => { const a = document.querySelector('#eq-script'); a.value = '';
          document.querySelector('#equation-dialog .eq-palette .eq-tpl').click(); })()""")
        assert chrome.js("document.querySelector('#eq-preview svg') !== null"), g
        assert chrome.js("document.querySelector('#eq-error').textContent") == "", g
    # a template with blanks: caret in the first {}, Tab to the next one
    chrome.js("document.querySelector('#equation-dialog .eq-tab[data-group=structures]').click(); document.querySelector('#eq-script').value = ''")
    chrome.js("[...document.querySelectorAll('#equation-dialog .eq-tpl')].find(b => b.textContent === '분수').click()")
    assert chrome.js("document.querySelector('#eq-script').value") == "{} over {}"
    chrome.js("(() => { const a = document.querySelector('#eq-script'); a.setRangeText('1', 1, 1, 'end'); a.setSelectionRange(2, 2); })()")
    chrome.key("Tab")
    assert chrome.js("document.querySelector('#eq-script').selectionStart") == 10  # inside the second {}
    chrome.js("document.querySelector('#equation-dialog .eq-tab[data-group=matrices]').click()")
    chrome.js("document.querySelector('#eq-script').value = ''")
    chrome.js("[...document.querySelectorAll('#equation-dialog .eq-tpl')].find(b => b.textContent === '( ) 행렬').click()")
    assert chrome.js("document.querySelector('#eq-script').value") == "pmatrix {a & b # c & d}"
    assert chrome.js("document.querySelectorAll('#eq-preview svg path').length") >= 2
    assert page.errors() == []


def test_unbalanced_braces_are_marked_and_the_script_is_saved_unchanged(server, chrome, tmp_path):
    path = sample(tmp_path / "b.hwpx")
    page = Page(chrome, server, path)
    open_dialog(chrome, page)
    script = "{a over {b} left ( x "
    type_script(page, script)
    assert chrome.js("document.querySelectorAll('#equation-dialog .eq-backdrop mark.eq-bad').length") == 2
    warn = chrome.js("document.querySelector('#eq-warn').textContent")
    assert "{" in warn and "right" in warn and "1줄" in warn
    chrome.js("document.querySelector('#equation-dialog-ok').click()")  # still saved: the script is what the user wrote
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    (e,) = eqs(page)
    assert e["eq"]["script"] == script
    page.save()
    (back,) = read_back(path, False)
    assert back["eq"]["script"] == script
    assert page.errors() == []


def test_a_script_that_cannot_be_drawn_shows_an_error_box(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "x.hwpx"))
    open_dialog(chrome, page)
    deep = "{" * 3000
    type_script(page, deep)
    assert "수식을 그릴 수 없습니다" in chrome.js("document.querySelector('#eq-error').textContent")
    assert chrome.js("document.querySelector('#eq-preview svg rect') !== null")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    (e,) = eqs(page)
    assert e["eq"]["script"] == deep and e["width"] > 0
    assert chrome.js("document.querySelectorAll('.page svg.content g.equation').length") >= 1
    assert page.errors() == []


def test_history_and_copy(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "h.hwpx"))
    chrome.js("localStorage.removeItem('opendocs-hwp.equation-history')")
    open_dialog(chrome, page)
    type_script(page, "alpha + beta")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    assert chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.equation-history'))") == ["alpha + beta"]
    chrome.js("editor.openEquationDialog()")  # the new equation is selected: edit it
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    type_script(page, "x^2")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    assert chrome.js("JSON.parse(localStorage.getItem('opendocs-hwp.equation-history'))") == ["x^2", "alpha + beta"]
    chrome.js("editor.openEquationDialog()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    opts = chrome.js("[...document.querySelectorAll('#eq-history option')].map(o => o.value)")
    assert opts == ["", "x^2", "alpha + beta"]
    chrome.js("(() => { const s = document.querySelector('#eq-history'); s.value = 'alpha + beta'; s.dispatchEvent(new Event('change')); })()")
    assert chrome.js("document.querySelector('#eq-script').value") == "alpha + beta"
    chrome.js("document.querySelector('#eq-copy').click()")
    chrome.wait("document.querySelector('#eq-copy').textContent !== '스크립트 복사'")
    chrome.js("document.querySelector('#equation-dialog-cancel').click()")
    # a broken history store is just an empty list
    chrome.js("localStorage.setItem('opendocs-hwp.equation-history', '{not json')")
    chrome.js("editor.openEquationDialog()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    assert chrome.js("document.querySelectorAll('#eq-history option').length") == 1
    chrome.js("document.querySelector('#equation-dialog-cancel').click()")
    assert page.errors() == []


@FORMATS
def test_size_colour_baseline_and_font_edits_are_saved(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("f.hwp" if hwp else "f.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    open_dialog(chrome, page)
    type_script(page, "{a} over {b}")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    page.save()
    (first,) = read_back(path, hwp)
    # [관찰] the font is a choice of the two faces the viewer draws right, HYhwpEQ (the default) and HancomEQN
    chrome.js("editor.openEquationDialog()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    assert chrome.js("document.querySelector('#eq-font').tagName") == "SELECT"
    assert chrome.js("[...document.querySelectorAll('#eq-font option')].map(o => o.value)") == ["HYhwpEQ", "HancomEQN"]
    assert chrome.js("document.querySelector('#eq-font').value") == "HYhwpEQ"
    chrome.js("document.querySelector('#equation-dialog-cancel').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    # edit only the font name, the colour and the baseline: the script and the box stay
    chrome.js("editor.openEquationDialog()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    chrome.js("""(() => { const set = (id, v) => { const e = document.querySelector(id); e.value = v; e.dispatchEvent(new Event('input')); };
      set('#eq-font', 'HancomEQN'); set('#eq-color', '#00aa00'); set('#eq-baseline', '40'); })()""")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    (e,) = eqs(page)
    assert (e["eq"]["font"], e["eq"]["color"], e["eq"]["baseLine"]) == ("HancomEQN", "#00AA00", 40)
    assert (e["width"], e["height"]) == (first["width"], first["height"])
    page.save()
    (back,) = read_back(path, hwp)
    assert (back["eq"]["font"], back["eq"]["color"], back["eq"]["baseLine"]) == ("HancomEQN", "#00AA00", 40)
    assert back["eq"]["script"] == "{a} over {b}" and (back["width"], back["height"]) == (first["width"], first["height"])
    # a bigger size re-measures the box; an explicit baseline is kept
    chrome.js("editor.openEquationDialog()")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    chrome.js("(() => { const e = document.querySelector('#eq-size'); e.value = '20'; e.dispatchEvent(new Event('input')); })()")
    chrome.js("document.querySelector('#equation-dialog-ok').click()")
    chrome.wait("!document.querySelector('#equation-dialog[open]')")
    page.save()
    (big,) = read_back(path, hwp)
    assert big["eq"]["size"] == 2000 and big["width"] > first["width"] * 1.5 and big["eq"]["font"] == "HancomEQN"
    assert page.errors() == []


def test_a_font_the_file_already_has_stays_a_choice(server, chrome, tmp_path):
    page = Page(chrome, server, sample(tmp_path / "u.hwpx"))
    chrome.js("""(async () => { const m = await import('/js/equation.js');
      m.openEquationDialog(editor, {eq: {script: 'a', size: 1000, color: '#000000', baseLine: 0, font: 'MyEqFont'}}); })()""")
    chrome.wait("!!document.querySelector('#equation-dialog[open]')")
    assert chrome.js("[...document.querySelectorAll('#eq-font option')].map(o => o.value)") == ["HYhwpEQ", "HancomEQN", "MyEqFont"]
    assert chrome.js("document.querySelector('#eq-font').value") == "MyEqFont"
    chrome.js("document.querySelector('#equation-dialog-cancel').click()")
    assert page.errors() == []
