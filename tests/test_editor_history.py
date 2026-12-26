"""문서 이력 관리 (파일 > 문서 이력): the versions kept in a file (history.py), in HWPX and HWP 5.0: read, save a new version, look at
a version's text, open it, compare it with the document, delete one / all, conversion, and what a refused save leaves. The
browser side is in test_editor_history_e2e.py. 한글's own DocHistory entries are read-only metadata (their format is not public)."""

from __future__ import annotations

import io
import json
import os
import struct
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument, history as H
from opendocs_hwp.app.server import EditorServer, Session, container, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from compare_lib import fmt_bytes, texts
from test_editor_server import request

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def make(hwp: bool, *lines: str) -> bytes:
    d = HwpxDocument()
    for line in lines or ("첫 문단", "둘째 문단"):
        d.add_paragraph(line)
    return fmt_bytes(d, hwp)


def ok(data: bytes) -> None:
    errs = validate_hwp(data) if data[:4] != b"PK\x03\x04" else validate_hwpx(data)
    assert [str(i) for i in errs if i.severity == "error"] == []


def opened(server, tmp_path, hwp: bool, name: str = "문서", *lines: str):
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    path.write_bytes(make(hwp, *lines))
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc, path


def with_text(model: dict, text: str) -> dict:
    model = json.loads(json.dumps(model))
    for p in model["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if "t" in it:
                it["t"] = text
                return model
    raise AssertionError("no text")


def post(server, doc, name, body=None, expect=200):
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/{name}", body if body is not None else {})
    assert status == expect, out
    return out


def save_version(server, doc, desc="버전", author="홍길동", model=None, expect=200):
    return post(server, doc, "save", {"model": model or doc["model"], "description": desc, "author": author}, expect)


# -- the library -------------------------------------------------------------------------------------------------------


@FORMATS
def test_versions_are_kept_listed_read_and_removed(hwp):
    data = make(hwp)
    c = H.open_bytes(data)
    assert H.list_versions(c) == [] and not H.has_history(c)
    a = H.add_version(c, data, author="가", desc="하나", date="2026-01-02T03:04:05Z")
    b = H.add_version(c, make(hwp, "다른"), author="나", desc="둘")
    assert (a.n, b.n) == (1, 2) and a.format == ("hwp" if hwp else "hwpx") and a.date == "2026-01-02T03:04:05Z"
    out = H.to_bytes(c)
    ok(out)
    again = H.open_bytes(out)
    assert [(v.n, v.author, v.desc, v.kind) for v in H.list_versions(again)] == [(1, "가", "하나", "opendocs"), (2, "나", "둘", "opendocs")]
    snap, v = H.read_snapshot(again, 2)
    assert texts(load(snap).export()) == texts(load(make(hwp, "다른")).export())
    # a document loads with its history (the editor does not see it) and a version never holds the earlier ones
    assert texts(load(out).export()) == texts(load(data).export())
    assert not H.has_history(H.open_bytes(H.strip(out))) and H.strip(data) is data
    H.remove_version(again, 1)
    assert [v.n for v in H.list_versions(again)] == [2]
    assert H.add_version(again, data, author="", desc="셋").n == 3  # numbers are not reused
    assert H.clear(again) == 2 and H.list_versions(again) == []


@pytest.mark.parametrize("bad", [
    {"author": "a" * 201, "desc": "x"}, {"author": "a", "desc": "x" * 2001}, {"author": 5, "desc": "x"}, {"author": "a", "desc": None},
    {"author": "a\x00", "desc": "x"}, {"author": "a", "desc": "\ud800"}, {"author": "a", "desc": "x\x07"},
])
def test_bad_texts_are_refused(bad):
    c = H.open_bytes(make(False))
    with pytest.raises(H.HistoryError):
        H.add_version(c, make(False), **bad)
    assert H.list_versions(c) == []


def test_only_documents_are_versions_and_the_count_is_limited():
    c = H.open_bytes(make(False))
    for junk in (b"", b"hello", b"PK\x03\x04junk"[:3]):
        with pytest.raises(H.HistoryError):
            H.add_version(c, junk, author="a", desc="b")
    data = make(False)
    for _ in range(H.MAX_VERSIONS):
        H.add_version(c, data, author="a", desc="b")
    with pytest.raises(H.HistoryError):
        H.add_version(c, data, author="a", desc="b")
    for n in (0, -1, 10**9, True, 1.5, "1", None):
        with pytest.raises((H.HistoryError, TypeError)):
            H.remove_version(c, n)


def test_a_damaged_version_is_listed_unreadable_and_does_not_break_the_file():
    data = make(True)
    c = H.open_bytes(data)
    H.add_version(c, data, author="a", desc="b")
    c.write(c.ours(1), b"ODHV1\xff\xff\xff\xffxx")
    assert [(v.n, v.readable) for v in H.list_versions(c)] == [(1, False)]
    with pytest.raises(H.HistoryError):
        H.read_snapshot(c, 1)
    out = H.to_bytes(c)
    assert texts(load(out).export())


# -- 한글's own history (read only) ------------------------------------------------------------------------------------


def hancom_log(n: int, author: str, desc: str, *, encrypted: bool = False) -> bytes:
    recs = [R.Record(0x10, 0, struct.pack("<HI", 0x1F, 0)), R.Record(0x20, 1, struct.pack("<I", n)),
            R.Record(0x21, 1, struct.pack("<8H", 2026, 3, 2, 4, 12, 30, 15, 0)),
            R.Record(0x22, 1, struct.pack("<H", len(author)) + author.encode("utf-16-le")),
            R.Record(0x23, 1, struct.pack("<H", len(desc)) + desc.encode("utf-16-le")), R.Record(0x11, 0, b"")]
    blob = R.compress(R.serialize_records(recs))
    return bytes(b ^ 0x5A for b in blob) if encrypted else blob


def with_hancom_history(data: bytes) -> bytes:
    cfb = CompoundFile.open(data)
    cfb.write("DocHistory/VersionLog0", hancom_log(0, "한글 사용자", "처음"))
    cfb.write("DocHistory/VersionLog1", hancom_log(1, "x", "y", encrypted=True))
    cfb.write("DocHistory/HistoryLastDoc", b"\x01\x02\x03")
    h = R.FileHeader.parse(cfb.read("FileHeader"))
    h.flags |= R.FLAG_HISTORY
    cfb.write("FileHeader", h.to_bytes())
    return cfb.to_bytes()


def test_hancom_history_streams_are_listed_when_readable_and_kept_byte_for_byte(server, tmp_path):
    path = tmp_path / "한글.hwp"
    path.write_bytes(with_hancom_history(make(True)))
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200
    listing = post(server, doc, "list")
    got = [(v["n"], v["kind"], v["readable"], v["author"], v["desc"], v["date"]) for v in listing["versions"]]
    assert got == [(0, "hancom", True, "한글 사용자", "처음", "2026-03-04T12:30:15"), (1, "hancom", False, "", "", "")]
    assert all(not v["restorable"] for v in listing["versions"])
    for n in (0, 1):
        assert "복원" in post(server, doc, "text", {"n": n}, 400)["error"]
        post(server, doc, "open", {"n": n}, 400)
        post(server, doc, "delete", {"n": n}, 400)
    # a normal save and a new version keep 한글's streams as they were; header bit 6 stays
    save_version(server, doc)
    cfb = CompoundFile.open(path.read_bytes())
    assert cfb.read("DocHistory/VersionLog0") == hancom_log(0, "한글 사용자", "처음")
    assert cfb.read("DocHistory/HistoryLastDoc") == b"\x01\x02\x03"
    assert R.FileHeader.parse(cfb.read("FileHeader")).flags & R.FLAG_HISTORY
    assert len(post(server, doc, "list")["versions"]) == 3
    # clear removes everything, 한글's entries and bit 6 too
    cleared = post(server, doc, "clear")
    assert cleared["versions"] == []
    cfb = CompoundFile.open(path.read_bytes())
    assert not any(n.startswith(("DocHistory", "OpenDocsHistory")) for n in cfb.streams())
    assert not R.FileHeader.parse(cfb.read("FileHeader")).flags & R.FLAG_HISTORY
    ok(path.read_bytes())


def test_hhs_history_parts_of_a_package_are_listed(server, tmp_path):
    data = make(False)
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            z.writestr(info, src.read(info.filename), compress_type=info.compress_type)
        z.writestr("DocHistory/versionlog0.xml", '<?xml version="1.0"?><hhs:history xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history" version="1.0">'
                   '<hhs:historyEntry revisionNumber="3" revisionDate="2025-05-06T07:08:09Z" revisionAuthor="누구" revisionDesc="설명" revisionLock="1" autoSave="0"/>'
                   "</hhs:history>")
    path = tmp_path / "h.hwpx"
    path.write_bytes(out.getvalue())
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200
    v = post(server, doc, "list")["versions"]
    assert [(x["n"], x["kind"], x["author"], x["desc"], x["lock"], x["date"]) for x in v] == [(3, "hancom", "누구", "설명", True, "2025-05-06T07:08:09Z")]
    save_version(server, doc)
    with zipfile.ZipFile(path) as z:  # closed again: Windows does not let a file that is open be replaced
        assert "DocHistory/versionlog0.xml" in z.namelist() and "OpenDocsHistory/Version1.bin" in z.namelist()
    ok(path.read_bytes())
    assert post(server, doc, "clear")["versions"] == []
    assert not [n for n in zipfile.ZipFile(path).namelist() if "istory" in n]


# -- the editor's endpoints --------------------------------------------------------------------------------------------


@FORMATS
def test_save_versions_list_text_open_compare_delete_clear(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    first = save_version(server, doc, "처음 모습", "홍길동")
    assert [(v["n"], v["author"], v["desc"]) for v in first["history"]] == [(1, "홍길동", "처음 모습")]
    ok(path.read_bytes())
    edited = with_text(doc["model"], "바뀐 첫 문단")
    second = save_version(server, doc, "수정", "김철수", model=edited)
    assert [v["n"] for v in second["history"]] == [1, 2]
    # the file has both versions, the editor's text is the current one, version 1 still holds the first text
    assert texts(load(path.read_bytes()).export())[0] == "바뀐 첫 문단"
    listing = post(server, doc, "list")
    assert listing["canSave"] and listing["hasPath"] and [v["desc"] for v in listing["versions"]] == ["처음 모습", "수정"]
    assert post(server, doc, "text", {"n": 1})["text"].split("\n")[0] == "첫 문단"
    assert post(server, doc, "text", {"n": 2})["text"].split("\n")[0] == "바뀐 첫 문단"
    # open a version as a new unsaved document: no history inside it
    opened_v = post(server, doc, "open", {"n": 1})
    assert opened_v["path"] is None and "(버전 1)" in opened_v["name"] and texts(opened_v["model"])[0] == "첫 문단"
    ext = ".hwp" if hwp else ".hwpx"
    assert opened_v["name"].endswith(ext)
    status, listing2, _ = request(server, "POST", f"/api/doc/{opened_v['id']}/history/list", {})
    assert status == 200 and listing2["versions"] == []
    # compare with the current document: the older version against what the editor holds
    res = post(server, doc, "compare", {"n": 1, "model": edited, "author": "비교자"})
    assert res["compare"]["summary"]["changes"] >= 1 and res["compare"]["summary"]["author"] == "비교자"
    assert res["path"] is None and not H.has_history(H.open_bytes(_bytes_of(server, res)))
    # delete one, then all; the file on disk follows
    after = post(server, doc, "delete", {"n": 1})
    assert [v["n"] for v in after["versions"]] == [2]
    assert [v.n for v in H.list_versions(H.open_bytes(path.read_bytes()))] == [2]
    post(server, doc, "delete", {"n": 1}, 400)
    assert post(server, doc, "clear")["versions"] == []
    assert H.list_versions(H.open_bytes(path.read_bytes())) == []
    post(server, doc, "clear", expect=400)  # nothing to clear
    # and a later normal save does not bring them back
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": edited})
    assert status == 200 and "history" not in saved
    assert H.list_versions(H.open_bytes(path.read_bytes())) == []


def _bytes_of(server, payload: dict) -> bytes:
    """The bytes an opened document would save as (to look at what a comparison result carries)."""
    return server.session.doc(payload["id"]).adapter.to_bytes()


@FORMATS
def test_history_survives_normal_saves_and_reopening(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    save_version(server, doc, "하나")
    save_version(server, doc, "둘")
    before = [v.n for v in H.list_versions(H.open_bytes(path.read_bytes()))]
    edited = with_text(doc["model"], "고침")
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": edited})
    assert status == 200
    assert [v.n for v in H.list_versions(H.open_bytes(path.read_bytes()))] == before == [1, 2]
    # a fresh session reads it back and keeps it through its own save
    s2 = Session()
    d2 = s2.open(str(path))
    assert [v["desc"] for v in s2.history_list(d2)["versions"]] == ["하나", "둘"]
    s2.save(d2, d2.adapter.export(), None)
    assert [v.n for v in H.list_versions(H.open_bytes(path.read_bytes()))] == [1, 2]
    ok(path.read_bytes())


@FORMATS
def test_an_unchanged_file_stays_identical_and_gets_no_history(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    first = path.read_bytes()
    assert post(server, doc, "list")["versions"] == []
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"]})
    assert status == 200
    assert not H.has_history(H.open_bytes(path.read_bytes()))
    # saving twice with no change gives the same bytes
    second = path.read_bytes()
    request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"]})
    assert path.read_bytes() == second
    assert load(first).export() == load(second).export()


@FORMATS
def test_a_refused_version_save_changes_nothing_and_the_next_one_works(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    save_version(server, doc, "하나")
    before = path.read_bytes()
    bad = json.loads(json.dumps(doc["model"]))
    bad["sections"][0]["paragraphs"][0]["items"] = [{"t": "x", "cs": 99999}]
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/save", {"model": bad, "description": "깨짐", "author": "a"})
    assert status == 400, out
    assert path.read_bytes() == before
    assert [v["desc"] for v in post(server, doc, "list")["versions"]] == ["하나"]
    assert server.session.doc(doc["id"]).restore_failures == 0
    again = save_version(server, doc, "둘")
    assert [v["n"] for v in again["history"]] == [1, 2]


@FORMATS
def test_bad_bodies_are_a_400(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    base = {"model": doc["model"], "description": "d", "author": "a"}
    for patch in ({"model": None}, {"model": []}, {"description": ""}, {"description": "   "}, {"description": 5}, {"description": "x" * 2001},
                  {"description": "a\x00b"}, {"author": 5}, {"author": "a" * 201}, {"author": ["x"]}, {"path": 7}):
        status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/save", base | patch)
        if patch.get("path") == 7:
            assert status == 200  # a path that is no string means "the document's own"
            post(server, doc, "clear")
        else:
            assert status == 400 and "error" in out, (patch, status, out)
    assert not H.has_history(H.open_bytes(path.read_bytes()))
    for n in (None, True, 0, -1, 1.5, "1", [1], {"a": 1}, 10**7, 99):
        for name in ("text", "open", "delete"):
            post(server, doc, name, {"n": n}, 400)
        post(server, doc, "compare", {"n": n, "model": doc["model"]}, 400)
    post(server, doc, "compare", {"n": 1, "model": None}, 400)
    post(server, doc, "nothing", {}, 404)
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/save", None)
    assert status == 400


def test_a_new_document_needs_a_place_to_save_first(server):
    status, doc, _ = request(server, "POST", "/api/new", {})
    out = post(server, doc, "save", {"model": doc["model"], "description": "d", "author": "a"}, 400)
    assert "save" in out["error"]


def test_the_number_of_versions_is_limited(server, tmp_path):
    doc, path = opened(server, tmp_path, False)
    c = server.session.doc(doc["id"])
    cont = container(c.adapter)
    data = make(False)
    for _ in range(H.MAX_VERSIONS):
        H.add_version(cont, data, author="a", desc="b")
    out = save_version(server, doc, "넘침", expect=400)
    assert "too many" in out["error"]
    assert c.restore_failures == 0


# -- conversion --------------------------------------------------------------------------------------------------------


def test_history_goes_through_hwpx_to_hwp_and_back():
    data = make(False)
    c = H.open_bytes(data)
    H.add_version(c, data, author="가", desc="하나")
    H.add_version(c, make(False, "다른"), author="나", desc="둘")
    hwpx = H.to_bytes(c)
    hwp = hwpx_to_hwp(hwpx)
    ok(hwp)
    assert [(v.n, v.author, v.format) for v in H.list_versions(H.open_bytes(hwp))] == [(1, "가", "hwpx"), (2, "나", "hwpx")]
    back = hwp_to_hwpx(hwp)
    ok(back)
    assert [(v.n, v.desc) for v in H.list_versions(H.open_bytes(back))] == [(1, "하나"), (2, "둘")]
    snap, _ = H.read_snapshot(H.open_bytes(back), 2)
    assert texts(load(snap).export())[0] == "다른"
    assert texts(load(back).export()) == texts(load(data).export())


@FORMATS
def test_save_as_the_other_format_keeps_the_history(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    save_version(server, doc, "하나")
    target = tmp_path / ("다른" + (".hwpx" if hwp else ".hwp"))
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(target)})
    assert status == 200, out
    ok(target.read_bytes())
    assert [(v.n, v.desc) for v in H.list_versions(H.open_bytes(target.read_bytes()))] == [(1, "하나")]
    assert [v["desc"] for v in post(server, doc, "list")["versions"]] == ["하나"]


@FORMATS
def test_a_comparison_or_merge_result_does_not_carry_the_history(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, hwp)
    save_version(server, doc, "하나")
    other = tmp_path / ("다른" + path.suffix)
    other.write_bytes(make(hwp, "다른 문단", "둘째 문단"))
    status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/compare", {"model": doc["model"], "path": str(other), "author": "비교"})
    assert status == 200
    assert not H.has_history(H.open_bytes(_bytes_of(server, res)))


# -- 한글-saved samples ------------------------------------------------------------------------------------------------


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
@pytest.mark.parametrize("pattern", ["hwplib/*.hwp", "hwpxlib/*.hwpx"])
def test_a_version_can_be_added_to_the_saved_samples(tmp_path, pattern):
    import glob

    files = sorted(glob.glob(os.path.join(SAMPLES, pattern)))
    assert files
    problems = []
    for name in files[:12]:
        path = tmp_path / Path(name).name
        path.write_bytes(Path(name).read_bytes())
        try:
            s = Session()
            doc = s.open(str(path))
            model = doc.adapter.export()
            before = texts(model)
            res = s.history_save(doc, {"model": model, "description": "시험", "author": "시험자"})
            if len(res["history"]) != 1:
                problems.append(f"{path.name}: history {res['history']}")
            again = Session().open(str(path))
            if texts(again.adapter.export()) != before:
                problems.append(f"{path.name}: text changed")
            if "시험" not in str(Session().history_list(again)["versions"]):
                problems.append(f"{path.name}: version lost on reopen")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{path.name}: {type(exc).__name__}: {exc}")
    assert not problems, "\n".join(problems)


@FORMATS
def test_a_comparison_sees_letters_added_or_removed_inside_a_word(hwp):
    """Regression (found with the history compare): a changed word that gained or lost letters only was reported as unchanged."""
    from opendocs_hwp.app import compare as CMP

    for a, b, ins, dele in (("첫째 문단입니다", "추가첫째 문단입니다", 2, 0), ("추가첫째 문단입니다", "첫째 문단입니다", 0, 2)):
        res = CMP.compare_documents(make(hwp, a, "끝"), make(hwp, b, "끝"), load=load, author="비교")
        s = res["summary"]
        assert (s["insertedChars"], s["deletedChars"]) == (ins, dele), (a, b, s)
        ok(res["data"])
