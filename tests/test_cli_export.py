"""``opendocs-hwp convert`` to and from the other formats (DOCX, ODT, TXT, HTML, Markdown)."""

from __future__ import annotations

import pytest
from export_lib import rich_document

from opendocs_hwp import HwpxDocument
from opendocs_hwp.__main__ import main
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwpx.editor import HwpxFile


@pytest.fixture()
def source(tmp_path):
    path = tmp_path / "원본.hwpx"
    path.write_bytes(rich_document())
    return path


@pytest.mark.parametrize("ext", [".docx", ".odt", ".txt", ".html", ".md"])
def test_export_and_import_back_in_both_formats(tmp_path, source, ext, capsys):
    out = tmp_path / f"a{ext}"
    assert main(["convert", str(source), str(out)]) == 0
    assert out.stat().st_size > 0
    for back in (".hwpx", ".hwp"):
        target = tmp_path / f"b{back}"
        assert main(["convert", str(out), str(target)]) == 0, capsys.readouterr().err
        text = (HwpFile if back == ".hwp" else HwpxFile).open(target).text
        assert "문서 제목" in text


def test_an_hwp_source_exports_too(tmp_path, source):
    hwp = tmp_path / "x.hwp"
    assert main(["convert", str(source), str(hwp)]) == 0
    assert main(["convert", str(hwp), str(tmp_path / "x.md")]) == 0
    assert "문서 제목" in (tmp_path / "x.md").read_text(encoding="utf-8")


def test_text_options(tmp_path, source, capsys):
    out = tmp_path / "a.txt"
    assert main(["convert", str(source), str(out), "--option", "encoding=utf-16", "--option", "newline=crlf"]) == 0
    data = out.read_bytes()
    assert data[:2] == b"\xff\xfe" and "\r\n" in data[2:].decode("utf-16-le")
    assert main(["convert", str(source), str(tmp_path / "b.txt"), "--option", "bogus=1"]) == 1
    assert "unknown option" in capsys.readouterr().err
    assert main(["convert", str(source), str(tmp_path / "c.docx"), "--option", "a=b"]) == 1
    assert main(["convert", str(source), str(tmp_path / "d.hwp"), "--option", "a=b"]) == 1


def test_refusals(tmp_path, source, capsys):
    md = tmp_path / "a.md"
    md.write_text("# 제목\n\n본문\n", encoding="utf-8")
    assert main(["convert", str(md), str(tmp_path / "b.docx")]) == 1  # an imported file is written as 한글 only
    assert main(["convert", str(md), str(tmp_path / "b.hwp"), "--distribution"]) == 1
    bad = tmp_path / "bad.docx"
    bad.write_bytes(b"PK\x03\x04 not really a zip")
    assert main(["convert", str(bad), str(tmp_path / "c.hwpx")]) == 1
    assert "cannot convert" in capsys.readouterr().err
    doc = HwpxDocument()
    doc.add_paragraph("x")
    doc.save(tmp_path / "plain.hwpx")
    assert main(["convert", str(tmp_path / "plain.hwpx"), str(tmp_path / "plain.hwp")]) == 0  # the old path still works
