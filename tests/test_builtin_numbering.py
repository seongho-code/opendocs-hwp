"""Numbering 0 is 한글's own numbering, which no file defines: 1. / 1.1. / 1.1.1. ... Paragraphs of type NUMBER with idRef 0
and the outline paragraphs of a section with outlineShapeIDRef 0 share it and count on [관찰: 한글 뷰어]."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from cdp import find_chrome
from helpers import read_part, rebuild_zip
from opendocs_hwp import HwpxDocument
from opendocs_hwp.export import text as txt
from opendocs_hwp.export import docx
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)

LABELS = [("1.", "가"), ("1.1.", "나"), ("1.2.", "다"), ("1.2.1.", "라"), ("2.", "마")]


def document() -> bytes:
    """Outline paragraphs in a section with outline numbering 0; level 3 is a NUMBER paragraph with idRef 0."""
    doc = HwpxDocument()
    for level, text in ((1, "가"), (2, "나"), (2, "다"), (3, "라"), (1, "마")):
        doc.add_paragraph(text, style=f"개요 {level}")
    data = doc.to_bytes()
    section = re.sub(r'outlineShapeIDRef="\d+"', 'outlineShapeIDRef="0"', read_part(data, "Contents/section0.xml").decode())
    header = read_part(data, "Contents/header.xml").decode()
    header, n = re.subn(r'<hh:heading type="OUTLINE" idRef="0" level="2"', '<hh:heading type="NUMBER" idRef="0" level="2"', header)
    assert n
    return rebuild_zip(data, replace={"Contents/section0.xml": section.encode(), "Contents/header.xml": header.encode()})


def test_reference_zero_is_valid_and_stays_in_a_hwp_file():
    data = document()
    assert validate_hwpx(data) == []
    lines = [ln for ln in txt.export(hwpx_to_hwp(data)).decode().splitlines() if ln.strip()]
    assert [ln.split() for ln in lines] == [list(pair) for pair in LABELS]


def test_text_and_word_exports_number_the_paragraphs():
    data = document()
    lines = [ln for ln in txt.export(data).decode().splitlines() if ln.strip()]
    assert [ln.split() for ln in lines] == [list(pair) for pair in LABELS]
    with zipfile.ZipFile(io.BytesIO(docx.export(data))) as zf:
        numbering = zf.read("word/numbering.xml").decode()
    assert 'w:val="%1."' in numbering and 'w:val="%1.%2.%3."' in numbering


@pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")
@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_the_editor_draws_the_numbers(server, chrome, tmp_path, hwp):  # noqa: F811
    path = tmp_path / ("zero.hwp" if hwp else "zero.hwpx")
    path.write_bytes(hwpx_to_hwp(document()) if hwp else document())
    page = Page(chrome, server, path)
    shown = chrome.js("document.querySelector('.page').textContent")
    at = -1
    for label, text in LABELS:
        found = shown.find(label + text, at + 1)
        found = found if found >= 0 else shown.find(label, at + 1)
        assert found > at, (label, shown)
        at = found
    assert page.errors() == []
