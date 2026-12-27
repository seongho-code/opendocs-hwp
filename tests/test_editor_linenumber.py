"""줄 번호 (line numbers), server side: hwpx/linenumber.py through the adapters, saving, conversion and the DOCX /
ODT exports and DOCX import. The browser side is in test_editor_linenumber_e2e.py."""

from __future__ import annotations

import io
import threading
import zipfile

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.export import docx as export_docx, odt as export_odt
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx import linenumber as LN
from opendocs_hwp.hwpx.validate import validate_hwpx
from opendocs_hwp.importers import docx as import_docx

from test_editor_server import request

ON = {"show": True, "restartType": 2, "countBy": 5, "distance": 850, "startNumber": 3}


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def document(path, hwp: bool = False):
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단")
    doc.add_paragraph("둘째 문단")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def open_doc(server, path):
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc


def save(server, doc, model, path=None, expect=200):
    body = {"model": model} | ({"path": str(path)} if path else {})
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", body)
    assert status == expect, saved
    return saved


def settings(path) -> list:
    data = path.read_bytes()
    assert validate_hwpx(data) == []
    return [s.get("lineNumbers") for s in load(data).export()["sections"]]


def test_hwpx_read_write_and_undo(server, tmp_path):
    path = document(tmp_path / "a.hwpx")
    doc = open_doc(server, path)
    model = doc["model"]
    assert "lineNumbers" not in model["sections"][0]
    model["sections"][0]["lineNumbers"] = ON
    save(server, doc, model)
    assert settings(path) == [ON]
    xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode()
    assert 'showLineNumber="1"' in xml
    assert '<hp:lineNumberShape restartType="2" countBy="5" distance="850" startNumber="3"/>' in xml
    del model["sections"][0]["lineNumbers"]  # undone to before it was ever set
    save(server, doc, model)
    assert settings(path) == [None]
    assert 'showLineNumber="0"' in zipfile.ZipFile(path).read("Contents/section0.xml").decode()


def test_bad_values_are_refused(server, tmp_path):
    for hwp in (False, True):
        path = document(tmp_path / ("b.hwp" if hwp else "b.hwpx"), hwp)
        doc = open_doc(server, path)
        for bad in ({**ON, "countBy": -1}, {**ON, "restartType": 9}, {**ON, "show": 1}, {**ON, "distance": 1.5}):
            model = doc["model"]
            model["sections"][0]["lineNumbers"] = bad
            save(server, doc, model, expect=400)


def test_hwp_document_warns_on_hwp_and_keeps_it_in_hwpx_and_exports(server, tmp_path):
    path = document(tmp_path / "c.hwp", hwp=True)
    doc = open_doc(server, path)
    model = doc["model"]
    assert not save(server, doc, model).get("warnings")
    model["sections"][0]["lineNumbers"] = ON
    res = save(server, doc, model)
    assert any("줄 번호" in w for w in res["warnings"])
    assert "lineNumbers" not in load(path.read_bytes()).export()["sections"][0]
    for name, part, needle in (("c.docx", "word/document.xml", 'w:lnNumType w:countBy="5"'),
                               ("c.odt", "styles.xml", 'text:increment="5"')):
        status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/export",
                                 {"model": model, "path": str(tmp_path / name)})
        assert status == 200, out
        assert needle in zipfile.ZipFile(tmp_path / name).read(part).decode()
    copy = tmp_path / "c2.hwpx"
    res = save(server, doc, model, path=copy)
    assert not any("줄 번호" in w for w in res.get("warnings", []))
    assert settings(copy) == [ON]


def with_lines(tmp_path) -> bytes:
    data = document(tmp_path / "d.hwpx").read_bytes()
    return LN.carry(data, [{"lineNumbers": ON}])


def test_hwpx_to_hwp_warns(tmp_path):
    warnings: list[str] = []
    hwp = hwpx_to_hwp(with_lines(tmp_path), warnings=warnings)
    assert any("줄 번호" in w for w in warnings)
    assert convert_ex(hwp)[0][:2] == b"PK"


def test_suppressed_paragraph_shape_survives_both_formats(tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("번호 없음")
    data = doc.to_bytes()
    z = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as w:
        for info in z.infolist():
            part = z.read(info)
            if info.filename == "Contents/header.xml":
                part = part.replace(b'suppressLineNumbers="0"', b'suppressLineNumbers="1"')
            w.writestr(info, part)
    data = out.getvalue()
    assert load(data).export()["paraShapes"][0]["noLineNumber"] is True
    hwp = hwpx_to_hwp(data)
    assert load(hwp).export()["paraShapes"][0]["noLineNumber"] is True
    assert load(convert_ex(hwp)[0]).export()["paraShapes"][0]["noLineNumber"] is True


def test_docx_and_odt_export_and_docx_import(tmp_path):
    data = with_lines(tmp_path)
    word = export_docx.export(data)
    xml = zipfile.ZipFile(io.BytesIO(word)).read("word/document.xml").decode()
    assert '<w:lnNumType w:countBy="5" w:start="3" w:distance="170" w:restart="newSection"/>' in xml
    back = load(import_docx.import_(word)).export()
    assert back["sections"][0]["lineNumbers"] == {**ON, "distance": back["sections"][0]["lineNumbers"]["distance"]}
    assert abs(back["sections"][0]["lineNumbers"]["distance"] - 850) <= 5
    styles = zipfile.ZipFile(io.BytesIO(export_odt.export(data))).read("styles.xml").decode()
    assert "text:linenumbering-configuration" in styles and 'text:restart-on-page="false"' in styles

