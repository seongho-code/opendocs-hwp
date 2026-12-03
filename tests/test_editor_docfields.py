"""Computed fields (상호 참조 %xrf, 문서 필드 %dte %ddt %pat %smr %usr, 계산식 %fmu) and index marks (찾아보기 표시)
made and edited in the editor, server side, both formats. The browser side is in test_editor_docfields_e2e.py."""

from __future__ import annotations

import copy
import struct
import threading

import pytest

from opendocs_hwp.app import marks
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from helpers import read_part
from test_editor_server import request
from test_editor_tables import known, make_file, open_doc, save
from test_editor_marks import of_kind, text_in, with_items


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])

XREF = ("Crossref:set:92:Kind:wstring:5:table Target:wstring:10:_Ref000001 Show:wstring:6:number ")
FIELDS = [
    ("DATE", "yyyy년 M월 d일 dddd", "2026년 12월 3일 목요일", "%dte"),
    ("DOC_DATE", "created:yyyy-MM-dd", "2026-01-02", "%ddt"),
    ("PATH", "$path", "/tmp/a.hwpx", "%pat"),
    ("SUMMERY", "$author", "홍길동", "%smr"),
    ("USER_INFO", "$username", "김철수", "%usr"),
    ("FORMULA", "=SUM(A1:A3);#,##0.00", "1,234.50", "%fmu"),
    ("CROSSREF", XREF, "표 3", "%xrf"),
]


def field_items(ftype: str, command: str, value: str, tmp: str, name: str = "") -> list[dict]:
    return [{"tmp": tmp, "cs": 0, "kind": "fieldBegin", "fieldType": ftype, "command": command, "name": name},
            {"t": value, "cs": 0},
            {"tmp": tmp + "e", "cs": 0, "kind": "fieldEnd", "begin": tmp}]


def index_item(first: str, second: str = "", tmp: str = "i") -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "indexMark", "first": first, "second": second}


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def generic(model: dict) -> dict[str, dict]:
    return {f["fieldType"]: f for f in of_kind(model, "fieldBegin") if f["fieldType"] in marks.GENERIC_FIELDS}


def all_items() -> list[dict]:
    items: list[dict] = []
    for k, (ftype, command, value, _) in enumerate(FIELDS):
        items += field_items(ftype, command, value, f"f{k}") + [{"t": " ", "cs": 0}]
    return items


# -- new fields -------------------------------------------------------------------------------------


@FORMATS
def test_new_computed_fields_and_index_marks(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = all_items() + [index_item("한글", "문서"), index_item("Alpha", "", "i2")]
    saved = save(server, doc, with_items(doc["model"], items))
    for k in range(len(FIELDS)):
        assert f"f{k}" in saved["created"] and f"f{k}e" in saved["created"]
    assert "i" in saved["created"]
    back = check(path, hwp)
    got = generic(back)
    for ftype, command, value, _ in FIELDS:
        assert got[ftype]["command"] == command, ftype
    texts = text_in(back["sections"][0]["paragraphs"][1])
    for _, _, value, _ in FIELDS:
        assert value in texts
    marks_ = of_kind(back, "indexMark")
    assert [(m["first"], m["second"]) for m in marks_] == [("한글", "문서"), ("Alpha", "")]
    assert len(of_kind(back, "fieldEnd")) == len(FIELDS)

    # nothing changes when the client saves what it has again, nor when the file is reopened and saved
    data = path.read_bytes()
    again = request(server, "POST", f"/api/doc/{doc['id']}/save",
                    {"model": known(with_items(doc["model"], items), saved["created"])})
    assert again[0] == 200, again[1]
    assert path.read_bytes() == data
    reopened = open_doc(server, path)
    assert request(server, "POST", f"/api/doc/{reopened['id']}/save", {"model": reopened["model"]})[0] == 200
    assert path.read_bytes() == data


def test_hwpx_encoding(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc["model"], all_items() + [index_item("한글", "문서")]))
    xml = read_part(path.read_bytes(), "Contents/section0.xml").decode()
    for ftype, command, _, _ in FIELDS:
        assert f'type="{ftype}"' in xml, ftype
        assert f'name="Command" xml:space="preserve">{command}<' in xml or f'name="Command">{command}<' in xml, ftype
    assert "<hp:indexmark><hp:firstKey>한글</hp:firstKey><hp:secondKey>문서</hp:secondKey></hp:indexmark>" in xml
    ids = {tag.split('"')[1] for tag in xml.split("<hp:fieldBegin id=")[1:]}
    refs = {tag.split('"')[1] for tag in xml.split("<hp:fieldEnd beginIDRef=")[1:]}
    assert len(ids) == len(FIELDS) and ids == refs


def test_hwp5_encoding(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc["model"], all_items() + [index_item("한글", "문서")]))
    recs = HwpFile.open(path.read_bytes()).records("BodyText/Section0")
    heads = {r.data[:4][::-1]: r for r in recs if r.tag == 71}
    for _, command, _, cid in FIELDS:
        rec = heads[cid.encode()]
        n = struct.unpack_from("<H", rec.data, 9)[0]
        assert rec.data[11: 11 + 2 * n].decode("utf-16-le") == command
        assert rec.data[8] == marks.GENERIC_PROP
    idx = heads[b"idxm"]
    n1 = struct.unpack_from("<H", idx.data, 4)[0]
    assert idx.data[6: 6 + 2 * n1].decode("utf-16-le") == "한글"
    n2 = struct.unpack_from("<H", idx.data, 6 + 2 * n1)[0]
    assert idx.data[8 + 2 * n1: 8 + 2 * n1 + 2 * n2].decode("utf-16-le") == "문서"
    assert len(idx.data) == 4 + 2 + 2 * n1 + 2 + 2 * n2 + 2  # spec table 149: the dummy WORD at the end


def test_converted_to_hwp_and_back(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = all_items() + [index_item("한글", "문서")]
    out = tmp_path / "c.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                               {"model": with_items(doc["model"], items), "path": str(out)})
    assert status == 200, saved
    back = check(out, True)
    got = generic(back)
    for ftype, command, _, _ in FIELDS:
        assert got[ftype]["command"] == command
    assert [(m["first"], m["second"]) for m in of_kind(back, "indexMark")] == [("한글", "문서")]
    # and the HWP 5.0 file converted to HWPX keeps them
    from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx

    data = hwp_to_hwpx(out.read_bytes())
    assert validate_hwpx(data) == []
    again = load(data).export()
    got = generic(again)
    for ftype, command, _, _ in FIELDS:
        assert got[ftype]["command"] == command
    assert [(m["first"], m["second"]) for m in of_kind(again, "indexMark")] == [("한글", "문서")]
