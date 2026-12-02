"""The browser editor end to end: headless Chrome drives the real page over
the DevTools protocol (typing, Korean IME composition, undo, table cells,
saving), and the saved files are read back and validated.

Skipped when Chrome or Chromium is not installed (set OPENDOCS_HWP_CHROME to
its path if it is somewhere unusual).
"""

from __future__ import annotations

import threading

import pytest

from cdp import Chrome, CDPError, find_chrome

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


@pytest.fixture(scope="module")
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def chrome():
    try:
        c = Chrome(1280, 1000)
    except CDPError as exc:
        pytest.skip(f"Chrome did not start: {exc}")
    yield c
    c.close()


class Page:
    """The editor page for one document."""

    def __init__(self, chrome: Chrome, srv: EditorServer, path) -> None:
        self.c = chrome
        doc = srv.session.open(str(path))
        # a page left with unsaved changes (a failed test) would ask before leaving
        chrome.js("window.editor && editor.markSaved(editor.doc, {}); 1")
        chrome.events.clear()
        chrome.navigate(srv.url + f"#doc={doc.id}")
        chrome.wait("window.editor && window.editor.layout && document.body.classList.contains('ready')"
                    f" && editor.docId === '{doc.id}'")
        self.mac = chrome.js("/Mac/.test(navigator.platform)")

    def texts(self, list_id: str = "s0") -> list[str]:
        return self.c.js(f"""(() => {{
          const find = (ps, id) => {{
            if (id === 'top') return ps;
            for (const p of ps) for (const it of p.items) if (it.c !== undefined)
              for (const [k, l] of (it.lists || []).entries()) {{
                if (`${{it.c}}:${{k}}` === id) return l.paragraphs;
                const r = find(l.paragraphs, id); if (r) return r; }}
            return null; }};
          const ps = '{list_id}'.startsWith('s') ? editor.doc.sections[+'{list_id}'.slice(1)].paragraphs
                                                 : find(editor.doc.sections[0].paragraphs, '{list_id}');
          return ps.map(p => p.items.map(i => i.t ?? '').join(''));
        }})()""")

    def line_point(self, list_id: str, para: int, *, end: bool = False) -> tuple[float, float]:
        p = self.c.js(f"""(async () => {{
          const L = await import('/js/layout.js');
          const r = L.indexLines(editor.layout).byPara.get('{list_id}#{para}')[0];
          const s = editor.scale();
          let el = editor.pageEls[r.pageIndex].getBoundingClientRect();
          const box = editor.scroller.getBoundingClientRect();
          const y = el.top + (r.y + 300) * s;
          if (y < box.top + 20 || y > box.bottom - 20) {{  // scroll the line into view first
            editor.scroller.scrollTop += y - (box.top + box.bottom) / 2;
            el = editor.pageEls[r.pageIndex].getBoundingClientRect();
          }}
          return [el.left + (r.x + {3000 if end else 100}) * s, el.top + (r.y + 300) * s];
        }})()""")
        return p[0], p[1]

    def cells(self) -> list[dict]:
        return self.c.js("""(async () => {
          const L = await import('/js/layout.js');
          const s = editor.scale();
          return [...L.indexLines(editor.layout).cells.entries()].map(([list, [c]]) => {
            const el = editor.pageEls[c.pageIndex].getBoundingClientRect();
            return {list, x: el.left + (c.x + 300) * s, y: el.top + (c.y + c.h / 2) * s};
          });
        })()""")

    def click(self, x: float, y: float) -> None:
        self.c.click(x, y)

    def key(self, key: str, *, shift: bool = False, mod: bool = False) -> None:
        self.c.key(key, shift=shift, meta=mod and self.mac, ctrl=mod and not self.mac)

    def save(self) -> None:
        self.key("s", mod=True)
        self.c.wait("!editor.dirty && !document.querySelector('.toast.error')")

    def errors(self) -> list[str]:
        return self.c.errors()


def sample(path, *, hwp: bool = False):
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단")
    doc.add_paragraph("둘째 문단")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    doc.add_paragraph("끝")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def test_typing_ime_undo_and_save_hwpx(server, chrome, tmp_path):
    path = sample(tmp_path / "e2e.hwpx")
    page = Page(chrome, server, path)
    assert page.texts()[:2] == ["첫 문단", "둘째 문단"]
    assert chrome.js("document.querySelectorAll('.page').length") == 1
    chrome.wait("document.querySelector('.page svg.content').textContent.includes('첫')")  # pages paint lazily

    page.click(*page.line_point("s0", 0))
    page.key("End")
    chrome.type(" 추가")
    chrome.compose(["ㅎ", "하", "한"], "한")
    chrome.compose(["ㄱ", "그", "글"], "글")
    assert page.texts()[0] == "첫 문단 추가한글"
    assert chrome.js("editor.dirty") is True

    page.key("Enter")
    chrome.type("새 줄")
    assert page.texts()[:3] == ["첫 문단 추가한글", "새 줄", "둘째 문단"]

    before = page.texts()
    page.key("z", mod=True)
    assert page.texts() != before
    page.key("z", mod=True, shift=True)
    assert page.texts() == before

    chrome.type("X")
    page.key("Backspace")
    assert page.texts() == before

    # select to the start of the line and replace it
    page.key("Home", shift=True)
    chrome.type("바꾼 줄")
    assert page.texts()[1] == "바꾼 줄"

    page.save()
    assert validate_hwpx(path.read_bytes()) == []
    text = HwpxFile.open(path).text
    assert "첫 문단 추가한글" in text and "바꾼 줄" in text and "새 줄" not in text

    # typing after a save writes only the new change; the new paragraph keeps its key
    page.key("End")
    chrome.type("!")
    page.save()
    assert "바꾼 줄!" in HwpxFile.open(path).text
    assert page.errors() == []


def test_table_cells_and_paragraph_split_hwp(server, chrome, tmp_path):
    path = sample(tmp_path / "e2e.hwp", hwp=True)
    page = Page(chrome, server, path)
    cells = page.cells()
    assert len(cells) == 4
    first = cells[0]
    page.click(first["x"], first["y"])
    assert chrome.js("editor.sel.focus.list") == first["list"]
    page.key("End")
    chrome.type("1")
    page.key("Tab")  # to the start of the next cell, nothing selected
    chrome.type("2")
    page.key("Tab", shift=True)
    page.key("End")
    chrome.type("!")
    assert page.texts(first["list"]) == ["가1!"]
    assert page.texts(cells[1]["list"]) == ["2나"]

    # split the second body paragraph in the middle
    page.click(*page.line_point("s0", 1))
    page.key("Home")
    for _ in range(2):
        page.key("ArrowRight")
    page.key("Enter")
    assert page.texts()[1:3] == ["둘째", " 문단"]

    page.save()
    assert validate_hwp(path.read_bytes()) == []
    text = HwpFile.open(path).text
    assert "가1!" in text and "2나" in text
    assert [line for line in text.splitlines() if "둘째" in line or "문단" in line][-2:] == ["둘째", " 문단"]
    assert page.errors() == []


def test_new_paragraphs_in_hwp_survive_a_second_save(server, chrome, tmp_path):
    path = sample(tmp_path / "again.hwp", hwp=True)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 0, end=True))
    page.key("End")
    page.key("Enter")
    chrome.compose(["ㅅ", "새"], "새")
    page.save()
    page.key("End")
    chrome.type(" 문단")
    page.save()
    assert validate_hwp(path.read_bytes()) == []
    paragraphs = [p for p in HwpFile.open(path).text.splitlines() if p.strip()]
    assert paragraphs[:3] == ["첫 문단", "새 문단", "둘째 문단"]
    assert page.errors() == []


def char_of(page: Page, list_id: str, para: int, text: str) -> dict:
    """The character shape of the run holding `text`."""
    return page.c.js(f"""(() => {{
      const ps = editor.doc.sections[0].paragraphs;
      const p = ps[{para}];
      const it = p.items.find(i => i.t !== undefined && i.t.includes({text!r}));
      return it ? editor.doc.charShapes[it.cs] : null;
    }})()""")


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_formatting_toolbar_and_save(server, chrome, tmp_path, hwp):
    path = sample(tmp_path / ("fmt.hwp" if hwp else "fmt.hwpx"), hwp=hwp)
    page = Page(chrome, server, path)
    base_count = chrome.js("editor.doc.charShapes.length")

    # select "첫" and make it bold, 16pt, red
    page.click(*page.line_point("s0", 0))
    page.key("Home")
    page.key("ArrowRight", shift=True)
    page.key("b", mod=True)
    chrome.js("document.querySelector('#fmt-size').value = '16'; "
              "document.querySelector('#fmt-size').dispatchEvent(new Event('change')); 1")
    chrome.js("document.querySelector('#fmt-color').value = '#c00000'; "
              "document.querySelector('#fmt-color').dispatchEvent(new Event('change')); 1")
    first = char_of(page, "s0", 0, "첫")
    assert first["bold"] and first["size"] == 1600 and first["color"] == "#C00000"
    rest = char_of(page, "s0", 0, " 문단")
    assert not rest["bold"] and rest["size"] != 1600
    assert chrome.js("document.querySelector('#fmt-bold').getAttribute('aria-pressed')") == "true"

    # nothing selected: italic applies to what is typed next
    page.key("End")
    page.key("i", mod=True)
    chrome.type("기울임")
    assert char_of(page, "s0", 0, "기울임")["italic"]
    assert not char_of(page, "s0", 0, " 문단")["italic"]

    # undo the typing and the italic, redo
    page.key("z", mod=True)
    assert "기울임" not in page.texts()[0]
    page.key("z", mod=True, shift=True)
    assert "기울임" in page.texts()[0]

    # paragraph: centered, 200% line spacing, via the toolbar
    chrome.js("document.querySelector('#fmt-center').click(); 1")
    chrome.js("document.querySelector('#fmt-line').value = '200'; "
              "document.querySelector('#fmt-line').dispatchEvent(new Event('change')); 1")
    ps = chrome.js("editor.doc.paraShapes[editor.doc.sections[0].paragraphs[0].ps]")
    assert ps["align"] == "CENTER" and ps["lineType"] == "PERCENT" and ps["lineValue"] == 200

    # the same format again reuses the shape instead of adding one
    count = chrome.js("editor.doc.charShapes.length")
    page.click(*page.line_point("s0", 1))
    page.key("Home")
    page.key("ArrowRight", shift=True)
    page.key("b", mod=True)
    page.key("b", mod=True)
    assert chrome.js("editor.doc.charShapes.length") <= count + 1

    page.save()
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    from opendocs_hwp.app.server import load
    model = load(data).export()
    p0 = model["sections"][0]["paragraphs"][0]
    shapes = {i["t"]: model["charShapes"][i["cs"]] for i in p0["items"] if "t" in i}
    assert shapes["첫"]["bold"] and shapes["첫"]["size"] == 1600 and shapes["첫"]["color"] == "#C00000"
    italic = next(sh for t, sh in shapes.items() if "기울임" in t)
    assert italic["italic"]
    assert model["paraShapes"][p0["ps"]]["align"] == "CENTER"
    assert model["paraShapes"][p0["ps"]]["lineValue"] == 200
    assert len(model["charShapes"]) > base_count

    # a second save after more formatting adds the newer shapes only
    page.click(*page.line_point("s0", 1))
    page.key("End")
    page.key("Home", shift=True)
    page.key("u", mod=True)
    page.save()
    model = load(path.read_bytes()).export()
    p1 = model["sections"][0]["paragraphs"][1]
    assert all(model["charShapes"][i["cs"]]["underline"] == "BOTTOM" for i in p1["items"] if "t" in i)
    assert page.errors() == []


def test_save_an_hwp_document_as_hwpx(server, chrome, tmp_path):
    path = sample(tmp_path / "from.hwp", hwp=True)
    page = Page(chrome, server, path)
    page.click(*page.line_point("s0", 0, end=True))
    page.key("End")
    chrome.type(" 고침")
    chrome.js("document.querySelector('#btn-saveas').click(); 1")
    chrome.wait("document.querySelector('#file-dialog').open && document.querySelector('#fd-list').children.length > 0")
    # the HWPX choice is offered for an HWP document, too
    assert chrome.js("!document.querySelector('#fd-format option[value=hwpx]').disabled")
    chrome.js("""(() => {
      document.querySelector('#fd-name').value = 'converted';
      document.querySelector('#fd-format').value = 'hwpx';
      document.querySelector('#fd-ok').click();
      return 1;
    })()""")
    chrome.wait("!editor.dirty && !document.querySelector('.toast.error')")
    out = tmp_path / "converted.hwpx"
    assert out.is_file() and validate_hwpx(out.read_bytes()) == []
    text = HwpxFile.open(out).text
    assert "첫 문단 고침" in text and "둘째 문단" in text and "가" in text
    assert HwpFile.open(path).text.startswith("첫 문단\n")
    assert page.errors() == []
