"""PDF로 저장 with a real browser (the one the other browser tests use): the command line / library (to_pdf) and the
editor's menu command. The PDF is read back with tests/pdf_lib.py. Skipped when Chrome is not installed."""

from __future__ import annotations

import os
import time

import pytest

from cdp import find_chrome
from office_lib import png
from pdf_lib import Pdf

from opendocs_hwp import HwpxDocument, PageSetup, __main__ as cli
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.pdf import PdfError, to_pdf
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")

A4 = (210.0, 297.0)


@pytest.fixture(autouse=True)
def browser(monkeypatch):
    monkeypatch.setenv("OPENDOCS_HWP_BROWSER", find_chrome())


def close(size, expected, tolerance=0.3):  # (Chromium rounds paper to whole 0.24 pt steps)
    return all(abs(a - b) <= tolerance for a, b in zip(size, expected))


def mixed(path, *, hwp: bool = False):
    """A4 portrait with 머리말 and a picture used many times, then a landscape section and a B5 one."""
    doc = HwpxDocument()
    doc.metadata.title = "섞인 문서"
    doc.add_header("머리말글")
    picture = png(300, 200)
    for k in range(1, 4):
        p = doc.add_paragraph(f"본문 {k}쪽", page_break=k > 1)
        for _ in range(4):
            p.add_picture(picture, width=6000, height=4000)
    doc.add_section(PageSetup(landscape=True))
    doc.add_paragraph("가로 구역")
    doc.add_section(PageSetup(width=51592, height=72852))  # JIS B5
    doc.add_paragraph("작은 종이")
    doc.save(path)
    if hwp:
        target = path.with_suffix(".hwp")
        target.write_bytes(hwpx_to_hwp(path.read_bytes()))
        return target
    return path


def texts(pdf: Pdf) -> list[str]:
    return ["".join(pdf.text(i).split()) for i in range(len(pdf.pages()))]


@pytest.mark.parametrize("hwp", [False, True])
def test_pages_sizes_text_title_and_one_picture_object(tmp_path, hwp):
    source = mixed(tmp_path / "mixed.hwpx", hwp=hwp)
    pdf = Pdf(to_pdf(source, tmp_path / "out.pdf"))
    assert (tmp_path / "out.pdf").read_bytes() == pdf.data
    sizes = pdf.sizes_mm()
    assert len(sizes) == 5
    assert all(close(s, A4) for s in sizes[:3]) and close(sizes[3], A4[::-1]) and close(sizes[4], (182.0, 257.0))
    got = texts(pdf)
    assert all(f"본문{k}쪽" in got[k - 1] and "머리말글" in got[k - 1] for k in (1, 2, 3))
    assert "가로구역" in got[3] and "작은종이" in got[4]
    assert pdf.title() == "섞인 문서"
    assert len(pdf.images()) <= 2  # twelve uses of one picture (and perhaps its mask)
    assert len(pdf.data) < 200_000


def test_options_and_command_line(tmp_path, capsys):
    source = mixed(tmp_path / "mixed.hwpx")
    out = tmp_path / "some.pdf"
    assert cli.main(["convert", str(source), str(out), "--option", "pages=2-3", "--option", "hide-furniture=true"]) == 0
    assert "PDF" in capsys.readouterr().out
    got = texts(Pdf(out.read_bytes()))
    assert len(got) == 2 and "본문2쪽" in got[0] and "머리말글" not in "".join(got)
    pdf = Pdf(to_pdf(source, nup=2, pages="1-3"))
    assert len(pdf.pages()) == 2 and close(pdf.sizes_mm()[0], A4[::-1])
    with pytest.raises(PdfError, match="5쪽까지"):
        to_pdf(source, pages="9")


def test_text_formats_are_converted_too(tmp_path):
    (tmp_path / "a.md").write_text("# 제목줄\n\n본문입니다\n", encoding="utf-8")
    warnings: list[str] = []
    pdf = Pdf(to_pdf(tmp_path / "a.md", warnings=warnings))
    assert "본문입니다" in texts(pdf)[0] and warnings


def test_a_document_that_may_not_be_printed_is_refused(tmp_path):
    source = mixed(tmp_path / "mixed.hwpx")
    assert cli.main(["convert", str(source), str(tmp_path / "locked.hwp"), "--distribution", "--no-print"]) == 0
    with pytest.raises(PdfError, match="인쇄할 수 없"):
        to_pdf(tmp_path / "locked.hwp", tmp_path / "locked.pdf")
    assert not (tmp_path / "locked.pdf").exists()


def test_a_conversion_leaves_no_recent_file(tmp_path, monkeypatch):
    monkeypatch.setattr("opendocs_hwp.app.autosave.Store.remember", lambda self, path: pytest.fail("remembered"))
    to_pdf(mixed(tmp_path / "mixed.hwpx"))


# -- the editor ----------------------------------------------------------------------------------------------------


def save_as_pdf(chrome, folder, name, **fields):
    """파일 > PDF로 저장: the options dialog, then the file dialog."""
    chrome.js("registry.run('file.pdf'); 1")
    chrome.wait("!!document.querySelector('#print-dialog[open]')")
    assert chrome.js("document.querySelector('#print-dialog h2').textContent") == "PDF로 저장"
    assert chrome.js("!document.querySelector('#pr-copies')")
    for key, value in fields.items():
        chrome.js(f"""(() => {{ const el = document.querySelector('#pr-{key}'); el.value = '{value}';
          el.dispatchEvent(new Event('change', {{bubbles: true}})); }})(); 1""")
    chrome.js("document.querySelector('#print-dialog-ok').click(); 1")
    chrome.wait("document.querySelector('#file-dialog').open && document.querySelector('#fd-title').textContent === 'PDF로 저장'")
    chrome.wait("!!document.querySelector('#fd-list li')")  # the first folder is shown
    chrome.js(f"""(() => {{ document.querySelector('#fd-list').textContent = ''; const p = document.querySelector('#fd-path'); p.value = {str(folder)!r};
      p.dispatchEvent(new KeyboardEvent('keydown', {{key: 'Enter', bubbles: true}})); }})(); 1""")
    chrome.wait(f"!!document.querySelector('#fd-list li') && document.querySelector('#fd-path').value.endsWith({folder.name!r})")
    chrome.js(f"document.querySelector('#fd-name').value = {name!r}; document.querySelector('#fd-ok').click(); 1")


def arrived(path, toasts=lambda: "", timeout=60):
    deadline = time.time() + timeout
    while not path.exists():
        assert time.time() < deadline, f"no {path.name}: {toasts()}"
        time.sleep(0.1)
    return Pdf(path.read_bytes())


@pytest.mark.parametrize("kind", ["hwpx", "hwp"])
def test_menu_saves_the_unsaved_document_as_it_would_print(server, chrome, tmp_path, kind):  # noqa: F811
    source = mixed(tmp_path / "edit.hwpx", hwp=kind == "hwp")
    Page(chrome, server, source)
    chrome.js("localStorage.removeItem('opendocs-print-options'); editor.setSel(editor.firstPos('s0')); editor.focus(); 1")
    chrome.type("저장안한글 ")
    before = source.read_bytes()
    save_as_pdf(chrome, tmp_path, "editor")
    pdf = arrived(tmp_path / "editor.pdf", lambda: chrome.js("document.querySelector('#toasts').textContent + ' | ' + [...document.querySelectorAll('dialog[open]')].map(d => d.id)"))
    assert source.read_bytes() == before
    got = texts(pdf)
    assert "저장안한글" in got[0] and len(got) == 5 and pdf.title() == "섞인 문서"
    sizes = pdf.sizes_mm()
    assert close(sizes[0], A4) and close(sizes[3], A4[::-1]) and close(sizes[4], (182.0, 257.0))
    assert len(pdf.images()) <= 2
    assert chrome.js("!document.querySelector('#print-root')")
    assert not server.print_jobs
    chrome.wait("document.body.textContent.includes('PDF로 저장했습니다')")

    save_as_pdf(chrome, tmp_path, "two.pdf", range="pages", pages="2-3")
    got = texts(arrived(tmp_path / "two.pdf"))
    assert len(got) == 2 and "본문2쪽" in got[0] and "본문3쪽" in got[1]
    assert chrome.errors() == []


def click_ok(chrome, dialog):
    chrome.wait(f"!!document.querySelector('#{dialog}[open]')")
    chrome.js(f"document.querySelector('#{dialog}-ok').click(); 1")
    chrome.wait(f"!document.querySelector('#{dialog}')")


def test_manuscript_and_text_watermark_are_in_the_file(server, chrome, tmp_path):  # noqa: F811
    doc = HwpxDocument()
    doc.add_paragraph("원고지에 쓰는 글입니다. " * 60)
    doc.save(tmp_path / "w.hwpx")
    Page(chrome, server, tmp_path / "w.hwpx")
    chrome.js("localStorage.removeItem('opendocs-print-options'); registry.run('page.manuscript'); 1")
    click_ok(chrome, "manuscript-dialog")
    pages = chrome.js("editor.layout.pages.length")
    sheet = chrome.js("[editor.layout.pages[0].width, editor.layout.pages[0].height]")
    save_as_pdf(chrome, tmp_path, "manuscript")
    pdf = arrived(tmp_path / "manuscript.pdf")
    assert len(pdf.pages()) == pages
    assert close(pdf.sizes_mm()[0], [v / 7200 * 25.4 for v in sheet])
    assert "원고지에" in "".join(texts(pdf))


def test_without_a_browser_the_print_window_is_offered(server, chrome, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr("opendocs_hwp.app.server.find_browser", lambda: None)
    Page(chrome, server, mixed(tmp_path / "no.hwpx"))
    chrome.js("window.__asked = null; window.__printed = false; window.confirm = m => { window.__asked = m; return true; };"
              " window.print = () => { window.__printed = !!document.querySelector('#print-root'); }; 1")
    save_as_pdf(chrome, tmp_path, "none")
    chrome.wait("window.__printed")
    assert "브라우저" in chrome.js("window.__asked")
    assert not (tmp_path / "none.pdf").exists()
