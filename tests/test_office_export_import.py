"""DOCX and ODT: export from HWPX/HWP, import into a new HWPX document, the server wiring and hostile input."""

from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import threading
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.export import FORMATS, docx as xdocx, odt as xodt
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from opendocs_hwp.importers import docx as idocx, odt as iodt
from opendocs_hwp.office.safe import OfficeError

from office_lib import build, png
from test_editor_server import request

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
KINDS = pytest.mark.parametrize("kind", ["docx", "odt"])
EXPORT = {"docx": xdocx, "odt": xodt}
IMPORT = {"docx": idocx, "odt": iodt}


@pytest.fixture(scope="module")
def demo() -> bytes:
    return build().to_bytes()


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def walk(model: dict):
    def visit(paragraphs):
        for p in paragraphs:
            yield p
            for it in p["items"]:
                if "t" not in it:
                    for lst in it.get("lists", ()):
                        yield from visit(lst["paragraphs"])
    for sec in model["sections"]:
        yield from visit(sec["paragraphs"])


def text_of(model: dict) -> str:
    return "\n".join("".join(i.get("t", "") for i in p["items"]) for p in walk(model))


def tables(model: dict) -> list[dict]:
    return [it for p in walk(model) for it in p["items"] if "t" not in it and it.get("kind") == "table"]


def valid_hwpx(data: bytes) -> dict:
    assert [str(i) for i in validate_hwpx(data) if i.severity == "error"] == []
    return load(data).export()


def all_xml_parts(data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            if name.endswith((".xml", ".rels")):
                yield name, ET.fromstring(zf.read(name))


# -- package layout -----------------------------------------------------------------------------------------------

@KINDS
def test_exported_package_is_well_formed(kind, demo):
    data = EXPORT[kind].export(demo)
    parts = dict(all_xml_parts(data))
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.testzip() is None
        names = zf.namelist()
        if kind == "odt":
            assert names[0] == "mimetype"
            info = zf.getinfo("mimetype")
            assert info.compress_type == zipfile.ZIP_STORED
            assert zf.read("mimetype") == b"application/vnd.oasis.opendocument.text"
            assert {"content.xml", "styles.xml", "meta.xml", "META-INF/manifest.xml"} <= set(names)
            assert any(n.startswith("Pictures/") for n in names)
        else:
            assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/styles.xml"} <= set(names)
            assert any(n.startswith("word/media/") for n in names)
            assert "word/footnotes.xml" in names
    assert parts


def test_registry_lists_both_formats():
    assert {"docx", "odt"} <= set(FORMATS)
    for key in ("docx", "odt"):
        label, ext, mime, fn, fn_ex = FORMATS[key][:5]
        assert ext == "." + key and callable(fn) and callable(fn_ex)


# -- round trips --------------------------------------------------------------------------------------------------

@KINDS
def test_round_trip_text_table_image(kind, demo):
    first = EXPORT[kind].export(demo)
    model = valid_hwpx(IMPORT[kind].import_(first))
    text = text_of(model)
    for needle in ("프로젝트 계획서", "1. 개요", "본문입니다.", "굵게", "각주 내용입니다.", "글머리표 하나", "번호 둘",
                   "병합 시험", "쪽 나눔 뒤 문단", "머리말 글자"):
        assert needle in text, needle
    (tbl,) = tables(model)
    cells = [c for c in tbl["lists"] if not c.get("caption")]
    assert max(c["rowSpan"] for c in cells) == 2  # the merged cell survives
    assert {"이름", "값", "비고"} <= {"".join(i.get("t", "") for p in c["paragraphs"] for i in p["items"]) for c in cells}
    pics = [it for p in walk(model) for it in p["items"] if "t" not in it and it.get("kind") == "picture"]
    assert pics


@KINDS
def test_round_trip_formatting(kind, demo):
    model = valid_hwpx(IMPORT[kind].import_(EXPORT[kind].export(demo)))
    hwpx = IMPORT[kind].import_(EXPORT[kind].export(demo))
    with zipfile.ZipFile(io.BytesIO(hwpx)) as zf:
        header = zf.read("Contents/header.xml").decode("utf8")
    assert 'bold="1"' in header or "<hh:bold" in header
    assert "italic" in header and "underline" in header and "strikeout" in header
    assert model["sections"]


@KINDS
def test_second_export_is_stable(kind, demo):
    """Export, import, export again: the text does not change."""
    once = IMPORT[kind].import_(EXPORT[kind].export(demo))
    twice = IMPORT[kind].import_(EXPORT[kind].export(once))
    squeeze = lambda m: re.sub(r"\s+", " ", text_of(m))  # a footnote's leading blank may differ by one
    assert squeeze(load(once).export()) == squeeze(load(twice).export())


def test_cross_format(demo):
    """DOCX -> HWPX -> ODT -> HWPX keeps the words."""
    a = idocx.import_(xdocx.export(demo))
    b = iodt.import_(xodt.export(a))
    assert "병합 시험" in text_of(valid_hwpx(b))


def test_hwp_input_exports(demo):
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp
    hwp = hwpx_to_hwp(demo)
    for kind in ("docx", "odt"):
        out, _ = EXPORT[kind].export_ex(hwp)
        assert "본문입니다." in text_of(valid_hwpx(IMPORT[kind].import_(out)))


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
@KINDS
def test_every_sample_exports(kind):
    seen = 0
    for path in sorted(Path(SAMPLES).glob("*/*.hwp*")):
        try:
            out = EXPORT[kind].export(path.read_bytes())
        except Exception as exc:  # noqa: BLE001
            assert path.name == "distribution.hwp", (path.name, exc)
            continue
        list(all_xml_parts(out))
        seen += 1
    assert seen > 20


# -- hostile input ------------------------------------------------------------------------------------------------

def zipped(files: dict[str, bytes], stored_first: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in files.items():
            zf.writestr(name, body)
    return buf.getvalue()


@KINDS
def test_not_a_zip(kind):
    with pytest.raises(OfficeError):
        IMPORT[kind].import_(b"plain text, not a package")


def test_docx_without_document_part():
    with pytest.raises(OfficeError):
        idocx.import_(zipped({"[Content_Types].xml": b"<Types/>"}))


def test_odt_with_wrong_mimetype():
    with pytest.raises(OfficeError):
        iodt.import_(zipped({"mimetype": b"application/zip", "content.xml": b"<x/>"}))


def test_doctype_and_entities_refused():
    evil = b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>&a;</w:body></w:document>'
    with pytest.raises(OfficeError):
        idocx.import_(zipped({"[Content_Types].xml": b"<Types/>", "word/document.xml": evil}))
    with pytest.raises(OfficeError):
        iodt.import_(zipped({"mimetype": b"application/vnd.oasis.opendocument.text", "content.xml": evil}))


def test_zip_bomb_refused():
    bomb = zipped({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<a>" + b"0" * (300 * 1024 * 1024) + b"</a>"})
    with pytest.raises(OfficeError):
        idocx.import_(bomb)


def test_deeply_nested_xml_refused():
    deep = b"<w:document xmlns:w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'><w:body>" + b"<w:p>" * 5000
    with pytest.raises(OfficeError):
        idocx.import_(zipped({"[Content_Types].xml": b"<Types/>", "word/document.xml": deep}))


def test_huge_table_refused():
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    cells = '<w:tc><w:p/></w:tc>' * 600
    body = f'<w:document {ns}><w:body><w:tbl>' + f'<w:tr>{cells}</w:tr>' * 600 + '</w:tbl></w:body></w:document>'
    with pytest.raises(OfficeError):
        idocx.import_(zipped({"[Content_Types].xml": b"<Types/>", "word/document.xml": body.encode()}))


# -- the editor ---------------------------------------------------------------------------------------------------

@KINDS
def test_server_opens_office_file_as_new_document(kind, demo, server, tmp_path):
    src = tmp_path / f"in.{kind}"
    src.write_bytes(EXPORT[kind].export(demo))
    before = src.read_bytes()
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(src)})
    assert status == 200, doc
    assert doc["info"]["path"] is None if "info" in doc else doc.get("path") is None
    assert "본문입니다." in text_of(doc["model"])
    assert (doc.get("notice") or doc.get("info", {}).get("notice"))
    assert src.read_bytes() == before


def test_server_rejects_broken_office_file(server, tmp_path):
    for name, body in (("a.docx", b"PK\x03\x04 broken"), ("b.odt", b"not a zip at all"),
                       ("c.docx", zipped({"x": b"y"}))):
        f = tmp_path / name
        f.write_bytes(body)
        status, res, _ = request(server, "POST", "/api/open", {"path": str(f)})
        assert status == 400, (name, res)


@KINDS
def test_server_export_keeps_document(kind, demo, server, tmp_path):
    src = tmp_path / "doc.hwpx"
    src.write_bytes(demo)
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(src)})
    assert status == 200
    info = doc.get("info", doc)
    out = tmp_path / f"copy.{kind}"
    status, res, _ = request(server, "POST", f"/api/doc/{info['id']}/export", {"model": doc["model"], "path": str(out)})
    assert status == 200, res
    assert res["format"] == kind and out.is_file()
    assert "본문입니다." in text_of(valid_hwpx(IMPORT[kind].import_(out.read_bytes())))
    assert src.read_bytes() == demo  # the original file is untouched
    status, again, _ = request(server, "GET", f"/api/doc/{info['id']}")
    assert status == 200
    status, res, _ = request(server, "POST", f"/api/doc/{info['id']}/export",
                             {"model": doc["model"], "path": str(tmp_path / "x.txt")})
    assert status == 400
    status, res, _ = request(server, "POST", f"/api/doc/{info['id']}/export",
                             {"model": doc["model"], "path": str(tmp_path / "nofolder" / f"x.{kind}")})
    assert status == 400


def test_server_file_list_shows_office_files(server, tmp_path):
    for n in ("a.docx", "b.odt", "c.hwpx", "d.txt"):
        (tmp_path / n).write_bytes(b"x")
    status, res, _ = request(server, "POST", "/api/fs", {"path": str(tmp_path)})
    names = {e["name"] for e in res["entries"] if not e.get("dir")}
    assert names == {"a.docx", "b.odt", "c.hwpx"}


# -- LibreOffice (optional, slow: OPENDOCS_HWP_SOFFICE=1) ---------------------------------------------------------------------------------

SOFFICE = shutil.which("soffice") or ("/opt/homebrew/bin/soffice" if Path("/opt/homebrew/bin/soffice").exists() else None)


@pytest.mark.skipif(SOFFICE is None or not os.environ.get("OPENDOCS_HWP_SOFFICE"),
                    reason="set OPENDOCS_HWP_SOFFICE=1 (and install LibreOffice) to run the slow LibreOffice checks")
@KINDS
def test_libreoffice_reads_the_export_and_we_read_its_output(kind, demo, tmp_path):
    src = tmp_path / f"demo.{kind}"
    src.write_bytes(EXPORT[kind].export(demo))
    profile = tmp_path / "profile"
    other = "odt" if kind == "docx" else "docx"
    outdir = tmp_path / "out"
    proc = subprocess.run([SOFFICE, f"-env:UserInstallation=file://{profile}", "--headless", "--convert-to", other,
                           "--outdir", str(outdir), str(src)], capture_output=True, timeout=240)
    produced = outdir / f"demo.{other}"
    assert produced.is_file(), proc.stderr
    model = valid_hwpx(IMPORT[other].import_(produced.read_bytes()))
    assert "본문입니다." in text_of(model)
    assert tables(model)
