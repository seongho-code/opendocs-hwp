"""메일 머지 on the server: the data readers, merge fields made and edited through the model, merging into one
new document or into one file per record, in HWPX and HWP 5.0, with a table and a picture in the template."""

from __future__ import annotations

import io
import re
import struct
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import merge as MG
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from merge_lib import CSV, PEOPLE, make_template, put_field, text_items
from test_editor_server import request
from test_editor_tables import open_doc, save

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def valid(data: bytes) -> dict:
    hwp = data[:4] != b"PK\x03\x04"
    assert [str(i) for i in (validate_hwp(data) if hwp else validate_hwpx(data)) if i.severity == "error"] == []
    return load(data).export()


def walk(model: dict):
    """Every paragraph of the document, also those in cells, headers and so on."""
    def visit(paragraphs):
        for p in paragraphs:
            yield p
            for it in p["items"]:
                if "t" not in it:
                    for lst in it.get("lists", ()):
                        yield from visit(lst["paragraphs"])
    for sec in model["sections"]:
        yield from visit(sec["paragraphs"])


def controls(model: dict, kind: str) -> list[dict]:
    return [it for p in walk(model) for it in p["items"] if "t" not in it and it.get("kind") == kind]


def all_text(model: dict) -> str:
    return "\n".join(text_items(p) for p in walk(model))


def lines_of(model: dict) -> list[str]:
    return [text_items(p) for p in walk(model)]


def ids_of(data: bytes) -> list:
    """The object ids of a merged file: HWPX id attributes of tables/pictures/fields, HWP 5.0 instance ids."""
    if data[:4] == b"PK\x03\x04":
        z = zipfile.ZipFile(io.BytesIO(data))
        found = []
        for n in z.namelist():
            if n.startswith("Contents/section"):
                found += [m.group(2) for m in re.finditer(rb'<hp:(tbl|pic|fieldBegin)\b[^>]*?\bid="(\d+)"', z.read(n))]
        return found
    f = HwpFile.open(data)
    found = []
    for s in f.cfb.streams():
        if s.startswith("BodyText/Section"):
            for r in f.records(s):
                if r.tag == 0x47 and r.data[:4][::-1] in (b"gso ", b"tbl ") and len(r.data) >= 40:
                    found.append(struct.unpack_from("<I", r.data, 36)[0])
    return found


def merge(server, doc, body):
    return request(server, "POST", f"/api/doc/{doc['id']}/merge", body)


def template(tmp_path, hwp: bool, sections: int = 1, name: str = "t"):
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    make_template(path, hwp=hwp, sections=sections)
    return path


# -- data -----------------------------------------------------------------------------------------


def test_text_sources_encodings_delimiters_and_warnings():
    utf8 = MG.read_text_source(CSV.encode(), "a.csv")
    assert utf8.fields == ["이름", "회사", "금액"] and utf8.records[0] == ["홍길동", "한글상사", "1,200"]
    assert utf8.encoding == "utf-8" and utf8.kind == "csv"
    bom = MG.read_text_source(b"\xef\xbb\xbf" + CSV.encode(), "a.csv")
    assert bom.fields[0] == "이름" and bom.encoding == "utf-8-sig"
    cp = MG.read_text_source(CSV.encode("cp949"), "a.csv")
    assert cp.records == utf8.records and cp.encoding == "cp949"
    u16 = MG.read_text_source(CSV.encode("utf-16"), "a.csv")
    assert u16.records == utf8.records
    tsv = MG.read_text_source('이름\t회사\n홍\t"한글\t상사"\n'.encode(), "a.tsv")
    assert tsv.kind == "tsv" and tsv.records == [["홍", "한글\t상사"]]
    semi = MG.read_text_source("a;b\n1;2\n".encode(), "x.txt")
    assert semi.fields == ["a", "b"] and semi.records == [["1", "2"]]
    # quoted newline, short and long rows, repeated and empty names
    odd = MG.read_text_source('a,a,\n"x\ny",1\n1,2,3,4\n'.encode(), "o.csv")
    assert odd.fields == ["a", "a_2", "열3"]
    assert odd.records == [["x\ny", "1", ""], ["1", "2", "3"]]
    assert len(odd.warnings) == 3
    pasted = MG.read_source(text="이름\t점수\n가\t1\n나\t2")
    assert pasted.records == [["가", "1"], ["나", "2"]] and pasted.kind == "text"


@pytest.mark.parametrize("raw", [b"", b"\n\n", b"\x81", b"\xff\xfe\xff"])
def test_bad_text_sources_are_clean_errors(raw):
    with pytest.raises(MG.MergeError):
        MG.read_text_source(raw, "bad.csv")


def test_header_only_data_warns_and_limits():
    src = MG.read_text_source("a,b\n".encode(), "h.csv")
    assert src.records == [] and src.warnings
    with pytest.raises(MG.MergeError):
        MG.make_source([["x"] * (MG.MAX_FIELDS + 1)], "csv", "")


@FORMATS
def test_table_of_a_document_is_a_source(tmp_path, hwp):
    doc = HwpxDocument()
    doc.add_paragraph("명단")
    doc.add_table(3, 2, data=[["이름", "나이"], ["가", "1"], ["나", "2"]])
    path = tmp_path / ("t.hwp" if hwp else "t.hwpx")
    path.write_bytes(doc.to_hwp_bytes() if hwp else doc.to_bytes())
    src = MG.read_source(path=str(path), load=load)
    assert src.fields == ["이름", "나이"] and src.records == [["가", "1"], ["나", "2"]] and src.kind == "document"
    plain = tmp_path / "p.hwpx"
    d2 = HwpxDocument()
    d2.add_paragraph("표 없음")
    plain.write_bytes(d2.to_bytes())
    with pytest.raises(MG.MergeError):
        MG.read_source(path=str(plain), load=load)


def test_source_endpoint_and_bad_files(server, tmp_path):
    doc = open_doc(server, template(tmp_path, False))
    data = tmp_path / "people.csv"
    data.write_bytes(CSV.encode("cp949"))
    url = f"/api/doc/{doc['id']}/merge/source"
    status, src, _ = request(server, "POST", url, {"path": str(data)})
    assert status == 200 and src["fields"] == PEOPLE[0] and len(src["records"]) == 3 and src["encoding"] == "cp949"
    status, src, _ = request(server, "POST", url, {"text": "a,b\n1,2"})
    assert status == 200 and src["records"] == [["1", "2"]]
    for body in ({}, {"path": str(tmp_path / "missing.csv")}, {"path": str(tmp_path)}, {"text": "  "}, {"path": 5}):
        status, err, _ = request(server, "POST", url, body)
        assert status == 400 and err["error"], body
    broken = tmp_path / "broken.csv"
    broken.write_bytes(b"\x81\x00\x00")
    assert request(server, "POST", url, {"path": str(broken)})[0] == 400
    fake = tmp_path / "fake.hwpx"
    fake.write_bytes(b"PK\x03\x04 not a zip")
    status, err, _ = request(server, "POST", url, {"path": str(fake)})
    assert status == 400 and "error" in err
    assert request(server, "POST", url, {"path": str(data)}, token=False)[0] == 403


def test_file_listing_filters_by_extension(server, tmp_path):
    (tmp_path / "a.csv").write_text("x")
    (tmp_path / "b.hwpx").write_bytes(b"")
    (tmp_path / "sub").mkdir()
    status, res, _ = request(server, "POST", "/api/fs", {"path": str(tmp_path), "exts": [".csv", ".tsv"]})
    assert status == 200 and [e["name"] for e in res["entries"]] == ["sub", "a.csv"]
    status, res, _ = request(server, "POST", "/api/fs", {"path": str(tmp_path), "dirsOnly": True})
    assert [e["name"] for e in res["entries"]] == ["sub"]
    status, res, _ = request(server, "POST", "/api/fs", {"path": str(tmp_path)})
    assert [e["name"] for e in res["entries"]] == ["sub", "b.hwpx"]
    for bad in (["csv"], "x", [1], [".a"] * 20):
        assert request(server, "POST", "/api/fs", {"path": str(tmp_path), "exts": bad})[0] == 400


# -- merge fields ---------------------------------------------------------------------------------


@FORMATS
def test_merge_field_saved_read_back_renamed_and_removed(server, tmp_path, hwp):
    path = tmp_path / ("m.hwp" if hwp else "m.hwpx")
    d = HwpxDocument()
    d.add_paragraph("안녕하세요 ")
    path.write_bytes(d.to_hwp_bytes() if hwp else d.to_bytes())
    doc = open_doc(server, path)
    model = doc["model"]
    put_field(next(p for p in model["sections"][0]["paragraphs"] if "안녕" in text_items(p)), "이름")
    assert save(server, doc, model)["created"]
    data = path.read_bytes()
    fields = [it for it in controls(valid(data), "fieldBegin") if it["fieldType"] == "MAILMERGE"]
    assert [f["name"] for f in fields] == ["이름"]
    if hwp:
        f = HwpFile.open(data)
        recs = [r for s in f.cfb.streams() if s.startswith("BodyText") for r in f.records(s) if r.tag == 0x47]
        assert any(r.data[:4] == b"gmm%" for r in recs)
    else:
        assert b'type="MAILMERGE"' in zipfile.ZipFile(path).read("Contents/section0.xml")

    def current():
        status, again, _ = request(server, "GET", f"/api/doc/{doc['id']}")
        assert status == 200
        return again["model"]

    # rename (the placeholder text changes with it, as the editor does)
    model2 = current()
    for it in next(p for p in model2["sections"][0]["paragraphs"] if "안녕" in text_items(p))["items"]:
        if "t" in it and "{{" in it["t"]:
            it["t"] = "{{성함}}"
        elif it.get("fieldType") == "MAILMERGE":
            it["name"] = "성함"
    save(server, doc, model2)
    assert [f["name"] for f in controls(valid(path.read_bytes()), "fieldBegin")] == ["성함"]
    # a name with braces is refused and the file stays as it is
    before = path.read_bytes()
    model3 = current()
    next(it for p in walk(model3) for it in p["items"] if it.get("fieldType") == "MAILMERGE")["name"] = "a{b"
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model3})
    assert status == 400 and path.read_bytes() == before
    # removing the field keeps the text
    model4 = current()
    p4 = next(p for p in model4["sections"][0]["paragraphs"] if "안녕" in text_items(p))
    p4["items"] = [it for it in p4["items"] if "t" in it or it.get("kind") not in ("fieldBegin", "fieldEnd")]
    save(server, doc, model4)
    out = valid(path.read_bytes())
    assert not controls(out, "fieldBegin") and "안녕하세요" in all_text(out)


@FORMATS
def test_template_with_fields_reads_the_same_after_a_plain_save(server, tmp_path, hwp):
    path = template(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == before or load(path.read_bytes()).export()["sections"] == load(before).export()["sections"]


# -- merging --------------------------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("sections", [1, 2])
def test_merge_to_one_document(server, tmp_path, hwp, sections):
    doc = open_doc(server, template(tmp_path, hwp, sections))
    status, res, _ = merge(server, doc, {"model": doc["model"], "source": {"text": CSV}, "mode": "document"})
    assert status == 200, res
    assert res["count"] == 3 and res["path"] is None and res["name"].endswith("(메일 머지)." + ("hwp" if hwp else "hwpx"))
    assert res["id"] != doc["id"] and "메일 머지 결과 3건" in res["notice"]
    model = res["model"]
    names = lines_of(model)
    for person in PEOPLE[1:]:
        assert f"받는 분: {person[0]}" in names
        assert f"위와 같이{person[0]} 청구합니다." in names
    assert not controls(model, "fieldBegin") and "{{" not in all_text(model)
    # a picture and a table per copy, with the values in the cells
    assert len(controls(model, "picture")) == 3 and len(controls(model, "table")) == 3
    cells = [[text_items(p) for c in t["lists"] for p in c["paragraphs"]] for t in controls(model, "table")]
    assert [c[1] for c in cells] == [r[1] for r in PEOPLE[1:]] and [c[3] for c in cells] == [r[2] for r in PEOPLE[1:]]
    # what the server holds is valid, unsaved and in the template's format
    data = server.session.doc(res["id"]).base
    valid(data)
    assert (data[:4] == b"PK\x03\x04") == (not hwp)
    assert len(ids_of(data)) == len(set(ids_of(data)))
    if sections == 1:
        assert len(model["sections"]) == 1
        starts = [p["pageBreak"] for p in model["sections"][0]["paragraphs"] if text_items(p).startswith("받는 분")]
        assert starts == [False, True, True]
        assert len(controls(model, "secd")) == 1  # the section definition stays once
    else:
        assert len(model["sections"]) == 6 and len(controls(model, "secd")) == 6
    # the template is untouched, and the merged document can be saved
    status, again, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert len([f for f in controls(again["model"], "fieldBegin") if f["fieldType"] == "MAILMERGE"]) == 4 + (sections - 1)
    target = tmp_path / ("out.hwp" if hwp else "out.hwpx")
    status, saved, _ = request(server, "POST", f"/api/doc/{res['id']}/save", {"model": res["model"], "path": str(target)})
    assert status == 200, saved
    valid(target.read_bytes())


@FORMATS
def test_merge_uses_unsaved_edits_and_selected_records(server, tmp_path, hwp):
    doc = open_doc(server, template(tmp_path, hwp))
    model = doc["model"]
    model["sections"][0]["paragraphs"][-1]["items"].append({"t": " 감사합니다.", "cs": 0})
    status, res, _ = merge(server, doc, {"model": model, "source": {"text": CSV}, "range": {"from": 2, "to": 3}})
    assert status == 200, res
    names = lines_of(res["model"])
    assert "받는 분: 김영희" in names and "받는 분: 박철수" in names and "받는 분: 홍길동" not in names
    assert any(n.endswith("청구합니다. 감사합니다.") for n in names)
    status, same, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert all("감사합니다" not in n for n in lines_of(same["model"]))  # the template itself was not edited
    status, one, _ = merge(server, doc, {"model": doc["model"], "source": {"text": CSV}, "range": {"from": 1, "to": 1}})
    assert status == 200 and one["count"] == 1 and len(controls(one["model"], "picture")) == 1


@FORMATS
def test_merge_missing_field_gives_empty_value_and_warning(server, tmp_path, hwp):
    doc = open_doc(server, template(tmp_path, hwp))
    status, res, _ = merge(server, doc, {"model": doc["model"], "source": {"text": "이름\n홍\n"}})
    assert status == 200, res
    assert any("회사" in w for w in res["warnings"]) and any("금액" in w for w in res["warnings"])
    cells = [text_items(p) for c in controls(res["model"], "table")[0]["lists"] for p in c["paragraphs"]]
    assert cells == ["회사", "", "금액", ""]
    assert "받는 분: 홍" in lines_of(res["model"])


@FORMATS
def test_merge_to_files(server, tmp_path, hwp):
    doc = open_doc(server, template(tmp_path, hwp))
    out = tmp_path / "out"
    out.mkdir()
    csv = CSV + '홍길동,중복,1\n"a/b:c",슬래시,2\n,빈,3\n'
    status, res, _ = merge(server, doc, {"model": doc["model"], "source": {"text": csv}, "mode": "files",
                                         "folder": str(out), "nameField": "이름"})
    assert status == 200, res
    ext = ".hwp" if hwp else ".hwpx"
    names = sorted(f["name"] for f in res["files"])
    assert names == sorted(["홍길동" + ext, "김영희" + ext, "박철수" + ext, "홍길동_2" + ext, "a_b_c" + ext, "레코드6" + ext])
    assert sorted(p.name for p in out.iterdir()) == names
    first = valid((out / ("홍길동" + ext)).read_bytes())
    assert "받는 분: 홍길동" in lines_of(first)
    assert len(controls(first, "picture")) == 1 and len(controls(first, "table")) == 1
    assert not controls(first, "fieldBegin")
    # a second run does not overwrite what is there
    status, res2, _ = merge(server, doc, {"model": doc["model"], "source": {"text": CSV}, "mode": "files",
                                          "folder": str(out), "nameField": "이름"})
    assert status == 200 and not {f["name"] for f in res2["files"]} & set(names)
    # the other format
    other = tmp_path / "other"
    other.mkdir()
    status, res3, _ = merge(server, doc, {"model": doc["model"], "source": {"text": CSV}, "mode": "files",
                                          "folder": str(other), "nameField": "이름", "format": "hwpx" if hwp else "hwp"})
    assert status == 200, res3
    for f in res3["files"]:
        data = Path(f["path"]).read_bytes()
        assert (data[:4] == b"PK\x03\x04") == hwp
        valid(data)


def test_merge_errors_are_400(server, tmp_path):
    doc = open_doc(server, template(tmp_path, False))
    ok = {"model": doc["model"], "source": {"text": CSV}}
    cases = [
        {"source": {"text": CSV}},
        {"model": doc["model"]},
        {**ok, "mode": "zip"},
        {**ok, "mode": "files"},
        {**ok, "mode": "files", "folder": str(tmp_path / "nope")},
        {**ok, "mode": "files", "folder": str(tmp_path), "nameField": "없음"},
        {**ok, "mode": "files", "folder": str(tmp_path), "format": "doc"},
        {**ok, "range": {"from": 0, "to": 2}},
        {**ok, "range": {"from": 5, "to": 9}},
        {**ok, "source": {"path": str(tmp_path / "x.csv")}},
        {**ok, "source": {"text": "a,b\n"}},
        {**ok, "model": {"sections": []}},
        {**ok, "model": {"nope": 1}},
    ]
    for body in cases:
        status, err, _ = merge(server, doc, body)
        assert status == 400 and err["error"], (list(body), err)
    plain = tmp_path / "plain.hwpx"
    d = HwpxDocument()
    d.add_paragraph("필드 없음")
    plain.write_bytes(d.to_bytes())
    pdoc = open_doc(server, plain)
    status, err, _ = merge(server, pdoc, {"model": pdoc["model"], "source": {"text": CSV}})
    assert status == 400 and "merge fields" in err["error"]
    status, again, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200 and len(controls(again["model"], "table")) == 1


def test_merge_many_records_in_one_document(tmp_path):
    data = template(tmp_path, False).read_bytes()
    rows = [[f"사람{i}", "회사", str(i)] for i in range(60)]
    out = MG.merge_document(data, load, PEOPLE[0], rows, set())
    model = valid(out)
    assert len(controls(model, "picture")) == 60 and len(ids_of(out)) == len(set(ids_of(out)))
    with pytest.raises(MG.MergeError):
        MG.merge_document(data, load, PEOPLE[0], [["x", "y", "z"]] * (MG.MAX_DOCUMENT_RECORDS + 1), set())


def test_field_values_are_cleaned(tmp_path):
    data = template(tmp_path, False).read_bytes()
    out = MG.merge_one(data, load, PEOPLE[0], ["가\x00나\r\n다", "회\x07사", "\x00"], set())
    text = all_text(valid(out))
    assert "받는 분: 가나\n다" in text and "회사" in text
