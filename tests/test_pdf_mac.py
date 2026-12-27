"""The Mac app's PDF renderer (macos/OpenDocsHWP.swift, PDFRenderer): with OPENDOCS_HWP_MAC_APP=1 on a Mac with the
Swift compiler, the app's program is compiled and run with ODH_PDF_HTML: it writes the PDF of a print page without any
window or server and quits. Skipped otherwise (compiling takes a while)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from pdf_lib import Pdf

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("OPENDOCS_HWP_MAC_APP") != "1" or shutil.which("swiftc") is None,
    reason="set OPENDOCS_HWP_MAC_APP=1 on a Mac with the Swift compiler")

PAGE = """<!doctype html><meta charset="utf-8"><title>두 쪽</title><style></style>
<style>@media screen { #print-root { display: none; } }
@media print { .print-page { position: relative; overflow: hidden; margin: 0; } .print-page svg { display: block; } }
</style><body style="margin:0"><div id="print-root">
<div class="print-page" style="width:8.2677in;height:11.6929in"><svg width="8in" height="1in" viewBox="0 0 800 100"><text x="10" y="50">first page</text></svg></div>
<div class="print-page" style="width:11.6929in;height:8.2677in"><svg width="8in" height="1in" viewBox="0 0 800 100"><text x="10" y="50">second page</text></svg></div>
</div>"""


def test_every_page_has_its_own_paper_and_the_title_is_kept(tmp_path):
    program = tmp_path / "app"
    subprocess.run(["swiftc", "-swift-version", "5", "-o", str(program), str(ROOT / "macos" / "OpenDocsHWP.swift"),
                    "-framework", "Cocoa", "-framework", "WebKit"], check=True, timeout=600)
    (tmp_path / "page.html").write_text(PAGE, encoding="utf-8")
    env = dict(os.environ, ODH_PDF_HTML=str(tmp_path / "page.html"), ODH_PDF_OUT=str(tmp_path / "out.pdf"))
    subprocess.run([str(program)], env=env, check=True, timeout=120)
    pdf = Pdf((tmp_path / "out.pdf").read_bytes())
    sizes = [tuple(round(v) for v in s) for s in pdf.sizes_mm()]
    assert sizes == [(210, 297), (297, 210)]
    assert pdf.title() == "두 쪽"
