"""Documents as PDF files: what the editor's print command would print, made by a browser that is on the computer.

    from opendocs_hwp.pdf import to_pdf
    to_pdf("문서.hwp", "문서.pdf")

Every format the editor opens can be given (.hwpx, .hwp 5.0 and 3.0, .docx, .odt, .txt, .html, .md). The document is
opened in a server of its own on 127.0.0.1, the editor's page is loaded by a headless Chromium browser (Edge, Chrome,
Whale, Brave, Chromium; ``OPENDOCS_HWP_BROWSER`` or the `browser` argument names another), the print pages are built as
파일 > 인쇄 builds them and saved by the browser's PDF printer. Nothing is installed and nothing leaves the computer.
"""

from __future__ import annotations

import json
import tempfile
import threading
from pathlib import Path

from .app.desktop import find_browser
from .app.headless import READY_JS, TIMEOUT, BrowserError, Headless

NO_BROWSER = ("PDF를 만들 브라우저(Edge, Chrome, Whale, Brave, Chromium)를 찾을 수 없습니다. 하나를 설치하거나 --browser 또는 "
              "OPENDOCS_HWP_BROWSER로 실행 파일을 알려 주세요.\n"
              "No Chromium-family browser found to make the PDF: install one, or name it with --browser or "
              "OPENDOCS_HWP_BROWSER.")

_PRINT_JS = """(async () => {
  if (editor.noPrint) throw new Error('이 배포용 문서는 인쇄할 수 없어 PDF로 저장할 수 없습니다.');
  await printApi.preparePrint(%(options)s);
  const meta = editor.doc.meta;
  document.title = (meta && (meta.title || '').trim()) || %(stem)s;
})()"""


class PdfError(RuntimeError):
    """The PDF cannot be made (no browser, the document cannot be opened or printed, the browser failed)."""


def print_options(*, pages: str | None = None, nup: int = 1, reverse: bool = False, watermark: bool = True,
                  memos: bool = False, hide_furniture: bool = False) -> dict:
    """The options of the print dialog (js/print.js) as the page takes them."""
    if nup not in (1, 2, 4, 8):
        raise PdfError("nup must be 1, 2, 4 or 8 (모아 찍기)")
    out = {"nup": nup, "reverse": bool(reverse), "watermark": bool(watermark), "memos": bool(memos),
           "hideFurniture": bool(hide_furniture), "copies": 1}
    if pages:
        out |= {"range": "pages", "pages": str(pages)}
    return out


def to_pdf(source: str | Path, target: str | Path | None = None, *, browser: str | None = None,
           timeout: float = TIMEOUT, warnings: list[str] | None = None, **options) -> bytes:
    """The document `source` as a PDF (the bytes; also written to `target` when given). `options`: see
    :func:`print_options`. What the conversion of another format left out is added to `warnings`. Raises
    :class:`PdfError`."""
    from .app.autosave import Store
    from .app.server import ApiError, EditorServer, _write_atomically

    wanted = print_options(**options)
    source = Path(source)
    if target is not None and Path(target).resolve() == source.resolve():
        raise PdfError("write the PDF to another file than the source")
    browser = browser or find_browser()
    if not browser:
        raise PdfError(NO_BROWSER)
    with tempfile.TemporaryDirectory(prefix="opendocs-pdf-state-", ignore_cleanup_errors=True) as state:
        server = EditorServer(0)
        try:
            # a conversion leaves no trace in the person's editor: no recent file, no autosave copy of theirs is read
            server.session.store = Store(Path(state))
            server.session._remember = lambda path: None
            try:
                doc = server.session.open(str(source.resolve()))
            except ApiError as exc:
                raise PdfError(str(exc)) from None
            if warnings is not None and getattr(doc, "notice", None):
                warnings.append(doc.notice)
            threading.Thread(target=server.serve_forever, name="pdf-server", daemon=True).start()
            try:
                with Headless(browser, timeout=timeout) as page:
                    page.navigate(f"{server.url}#doc={doc.id}")
                    page.wait("!!(window.editor && editor.layout && document.body.classList.contains('ready')"
                              f" && editor.docId === {json.dumps(doc.id)})", "the document's pages")
                    page.js(_PRINT_JS % {"options": json.dumps(wanted), "stem": json.dumps(source.stem)})
                    page.js(READY_JS)
                    data = page.pdf()
            except BrowserError as exc:
                raise PdfError(str(exc)) from None
            finally:
                server.shutdown()
        finally:
            server.server_close()
    if target is not None:
        try:
            _write_atomically(Path(target), data)
        except OSError as exc:
            raise PdfError(f"cannot write {target}: {exc.strerror or exc}") from None
    return data


__all__ = ["PdfError", "print_options", "to_pdf"]
