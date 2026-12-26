"""Document-level features of the editor, server side: tab definitions and table-of-contents paragraphs, the
document information (HWPX content.hpf, HWP 5.0 summary information property set), autosave copies with their
access checks, and the recent-files list. The browser side is in test_editor_docfeat_e2e.py."""

from __future__ import annotations

import copy
import json
import os
import stat
import struct
import threading
import zipfile
import io
from pathlib import Path

import pytest

from opendocs_hwp.app import autosave, docinfo
from opendocs_hwp.app.autosave import Store
from opendocs_hwp.app.server import EditorServer, Session, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import make_file, open_doc, para, save

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def private(path, mode):
    """The mode of a private file or folder. Windows has none: there the user's own folder keeps others out."""
    return os.name == "nt" or stat.S_IMODE(path.stat().st_mode) == mode


def check(path, hwp: bool) -> dict:
    data = Path(path).read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def text_of(p: dict) -> str:
    return "".join(it.get("t", "") for it in p["items"])


# -- tab definitions and table-of-contents paragraphs ----------------------------------------------------------------


def toc_model(model: dict, *, width: int = 42520) -> dict:
    """The model with a table of contents at the end, as toc.js makes it: a RIGHT dot-leader tab definition, a
    paragraph shape using it, a `_Toc` bookmark in paragraph 0, a marker bookmark and hyperlinked entries."""
    out = copy.deepcopy(model)
    tab = len(out["tabDefs"])
    out["tabDefs"].append({"id": tab, "autoLeft": False, "autoRight": False,
                           "tabs": [{"pos": width, "type": "RIGHT", "leader": "DASH"}]})
    base = out["paraShapes"][0]
    out["paraShapes"].append({**base, "id": len(out["paraShapes"]), "base": 0, "tabDef": tab, "left": 0, "right": 0, "indent": 0})
    ps = len(out["paraShapes"]) - 1
    first = out["sections"][0]["paragraphs"][0]["items"]
    at = next((i for i, it in enumerate(first) if it.get("kind") not in ("secd", "cold")), len(first))  # after the section controls
    first.insert(at, {"tmp": "bm0", "cs": 0, "kind": "bookmark", "name": "_Toc000001"})
    for k, (text, page) in enumerate([("첫 문단", 1), ("   둘째 문단", 2)]):
        items = []
        if k == 0:
            items.append({"tmp": "mk", "cs": 0, "kind": "bookmark", "name": "_TocBlock1_H3pld"})
        items += [{"tmp": f"hb{k}", "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": "#_Toc000001", "name": ""},
                  {"t": f"{text}\t{page}", "cs": 0},
                  {"tmp": f"he{k}", "cs": 0, "kind": "fieldEnd", "begin": f"hb{k}"}]
        out["sections"][0]["paragraphs"].append({"tmp": f"tp{k}", "ps": ps, "st": 0, "pageBreak": False, "columnBreak": False,
                                                 "ecs": 0, "items": items})
    return out


@FORMATS
def test_toc_paragraphs_and_tab_definition(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = doc["model"]
    assert model["tabDefs"] and all({"id", "autoLeft", "autoRight", "tabs"} <= set(t) for t in model["tabDefs"])
    count = len(model["tabDefs"])
    save(server, doc, toc_model(model))
    got = check(path, hwp)
    # the tab definition survives with its position, type and leader
    assert got["tabDefs"][count] == {"id": count, "autoLeft": False, "autoRight": False,
                                     "tabs": [{"pos": 42520, "type": "RIGHT", "leader": "DASH"}]}
    ps = got["sections"][0]["paragraphs"]
    entry = ps[-2]
    assert got["paraShapes"][entry["ps"]]["tabDef"] == count
    assert [it.get("kind") for it in entry["items"] if "t" not in it] == ["bookmark", "fieldBegin", "fieldEnd"]
    assert text_of(entry) == "첫 문단\t1" and text_of(ps[-1]) == "   둘째 문단\t2"
    link = next(it for it in entry["items"] if it.get("kind") == "fieldBegin")
    assert link["fieldType"] == "HYPERLINK" and link["target"] == "#_Toc000001"
    names = [it["name"] for p in ps for it in p["items"] if it.get("kind") == "bookmark"]
    assert names == ["_Toc000001", "_TocBlock1_H3pld"]


def test_tab_definition_bytes_hwp5(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    count = len(doc["model"]["tabDefs"])
    save(server, doc, toc_model(doc["model"], width=10000))
    recs = [r for r in HwpFile.open(path.read_bytes()).docinfo if r.tag == R.TAG_TAB_DEF]
    assert len(recs) == count + 1
    # attr u32, count i32, then pos (doubled) i32, type u8 (1 = RIGHT), leader u8 (3 = DASH, fine dots in 한글), reserved u16
    assert recs[-1].data == struct.pack("<IiiBBH", 0, 1, 20000, 1, 3, 0)
    ids = next(r for r in HwpFile.open(path.read_bytes()).docinfo if r.tag == R.TAG_ID_MAPPINGS)
    assert struct.unpack_from("<i", ids.data, 40)[0] == count + 1  # slot 10: tab definitions


def test_tab_definition_xml_hwpx(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    count = len(doc["model"]["tabDefs"])
    save(server, doc, toc_model(doc["model"], width=10000))
    with zipfile.ZipFile(path) as z:
        header = z.read("Contents/header.xml").decode()
    assert f'itemCnt="{count + 1}"' in header.split("<hh:tabProperties", 1)[1].split(">", 1)[0]
    assert (f'<hh:tabPr id="{count}" autoTabLeft="0" autoTabRight="0"><hp:switch>'
            '<hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">'
            '<hh:tabItem pos="10000" type="RIGHT" leader="DASH" unit="HWPUNIT"/></hp:case><hp:default>'
            '<hh:tabItem pos="20000" type="RIGHT" leader="DASH"/></hp:default></hp:switch></hh:tabPr>') in header


@FORMATS
def test_hwpx_tab_definition_survives_conversion_to_hwp(server, tmp_path, hwp):
    """A tab definition made in an HWPX document is the same one in the .hwp written from it."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    count = len(doc["model"]["tabDefs"])
    target = tmp_path / "out.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": toc_model(doc["model"]), "path": str(target)})
    assert status == 200, saved
    got = check(target, True)
    assert got["tabDefs"][count]["tabs"] == [{"pos": 42520, "type": "RIGHT", "leader": "DASH"}]


@FORMATS
@pytest.mark.parametrize("what", ["missing tab", "bad item", "wrong id"])
def test_bad_tab_definitions_are_refused(server, tmp_path, hwp, what):
    path = make_file(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    model = toc_model(doc["model"])
    count = len(doc["model"]["tabDefs"])
    if what == "missing tab":
        model["paraShapes"][-1]["tabDef"] = count + 5
    elif what == "bad item":
        model["tabDefs"][-1]["tabs"][0]["type"] = "UP"
    else:
        model["tabDefs"][-1]["id"] = count + 3
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400, body
    assert path.read_bytes() == before  # nothing was written


@FORMATS
def test_unchanged_model_keeps_the_bytes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == before


# -- document information ------------------------------------------------------------------------------------------


@FORMATS
def test_document_information_round_trip(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    meta = dict(doc["model"]["meta"])
    assert set(meta) == {"title", "subject", "author", "keywords", "comments", "lastAuthor", "created", "modified"}
    model = copy.deepcopy(doc["model"])
    model["meta"].update(title="분기 보고서", subject="주제", author="홍길동", keywords="가, 나, 다", comments="첫 줄\n둘째 줄")
    save(server, doc, model)
    got = check(path, hwp)["meta"]
    assert (got["title"], got["subject"], got["author"], got["keywords"], got["comments"]) == (
        "분기 보고서", "주제", "홍길동", "가, 나, 다", "첫 줄\n둘째 줄")
    assert got["modified"] and got["modified"] >= meta["modified"]
    assert got["created"] == meta["created"] or not meta["created"]  # a new summary gets a created date
    # editing again changes only what differs
    doc2 = open_doc(server, path)
    model2 = copy.deepcopy(doc2["model"])
    model2["meta"]["title"] = "바뀐 제목"
    save(server, doc2, model2)
    after = check(path, hwp)["meta"]
    assert after["title"] == "바뀐 제목" and after["author"] == "홍길동"


@FORMATS
def test_document_information_unchanged_keeps_the_bytes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["items"][-1]["t"] = "첫 문단 고침"  # a real edit elsewhere
    first = path.read_bytes()
    save(server, doc, model)
    edited = path.read_bytes()
    assert edited != first
    # the summary part is the same bytes as before the text edit
    if hwp:
        assert CompoundFile.open(first).streams() and (
            docinfo.SUMMARY not in CompoundFile.open(first) or
            CompoundFile.open(first).read(docinfo.SUMMARY) == CompoundFile.open(edited).read(docinfo.SUMMARY))
    else:
        with zipfile.ZipFile(io.BytesIO(first)) as a, zipfile.ZipFile(io.BytesIO(edited)) as b:
            assert a.read("Contents/content.hpf") == b.read("Contents/content.hpf")


@FORMATS
@pytest.mark.parametrize("change", [("created", "2020-01-01T00:00:00Z"), ("title", "x" * 1001), ("title", 5),
                                    ("unknown", "x"), ("subject", "a\x00b")])
def test_bad_document_information_is_refused(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["meta"][change[0]] = change[1]
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400, body
    assert path.read_bytes() == before


def test_hwpx_metadata_elements(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["meta"].update(title="T <&> 제목", author="A", subject="S", keywords="K", comments="C")
    save(server, doc, model)
    with zipfile.ZipFile(path) as z:
        hpf = z.read("Contents/content.hpf").decode()
    assert "<opf:title>T &lt;&amp;&gt; 제목</opf:title>" in hpf
    for name, value in (("creator", "A"), ("subject", "S"), ("keyword", "K"), ("description", "C")):
        assert f'<opf:meta name="{name}" content="text">{value}</opf:meta>' in hpf
    assert 'name="ModifiedDate" content="text">20' in hpf


# the property set exactly as 한글 lays it out: 0x30 header bytes, then the section


def expected_summary(props: list[tuple[int, bytes]]) -> bytes:
    head = (b"\xfe\xff\x00\x00\x06\x01\x02\x00" + bytes.fromhex("60b6a29f6110d411b4c6006097c09d8c") + struct.pack("<I", 1)
            + bytes.fromhex("60b6a29f6110d411b4c6006097c09d8c") + struct.pack("<I", 0x30))
    table = 8 + 8 * len(props)
    pairs, body, at = b"", b"", table
    for pid, raw in props:
        pairs += struct.pack("<II", pid, at)
        body += raw
        at += len(raw)
    return head + struct.pack("<II", table + len(body), len(props)) + pairs + body


def test_new_summary_information_bytes():
    ps = docinfo.new_summary()
    ps.set(2, docinfo.encode_string("제목"))
    ps.set(4, docinfo.encode_string("A"))
    ps.set(12, docinfo.encode_time("2026-12-03T01:02:03Z"))
    # "제목" = U+C81C U+BAA9: type 0x1F, 3 characters with the NUL, 6 bytes, padded to 8
    str_title = struct.pack("<II", 0x1F, 3) + "제목".encode("utf-16-le") + b"\0\0" + b"\0\0"
    str_a = struct.pack("<II", 0x1F, 2) + "A".encode("utf-16-le") + b"\0\0"
    ft = struct.pack("<IQ", 0x40, int((docinfo.datetime.datetime(2026, 12, 3, 1, 2, 3, tzinfo=docinfo.datetime.timezone.utc)
                                       - docinfo.EPOCH).total_seconds()) * 10_000_000)
    assert ps.to_bytes() == expected_summary([(2, str_title), (4, str_a), (12, ft)])
    assert len(str_title) % 4 == 0 and len(str_a) % 4 == 0
    again = docinfo.PropertySet.parse(ps.to_bytes())
    assert again.get(2) == "제목" and again.get(4) == "A" and again.get(12) == "2026-12-03T01:02:03Z"
    assert again.to_bytes() == ps.to_bytes()


def test_hwp5_summary_is_created_and_edited(server, tmp_path):
    path = make_file(tmp_path, True)
    had = docinfo.SUMMARY in CompoundFile.open(path.read_bytes())
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["meta"].update(title="제목", author="지은이", comments="설명")
    save(server, doc, model)
    cfb = CompoundFile.open(path.read_bytes())
    data = cfb.read(docinfo.SUMMARY)
    ps = docinfo.PropertySet.parse(data)
    assert (ps.get(2), ps.get(4), ps.get(6)) == ("제목", "지은이", "설명")
    assert ps.to_bytes() == data                                       # layout is canonical
    assert data[:2] == b"\xfe\xff" and struct.unpack_from("<I", data, 24)[0] == 1
    assert data[28:44] == bytes.fromhex("60b6a29f6110d411b4c6006097c09d8c")
    assert struct.unpack_from("<I", data, 44)[0] == 0x30
    assert struct.unpack_from("<I", data, 0x30)[0] == len(data) - 0x30  # section size
    assert ps.get(13) and (had or ps.get(12))
    assert validate_hwp(path.read_bytes()) == []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
def test_summary_information_of_hancom_files_round_trips_and_keeps_unknown_properties(server, tmp_path):
    found = 0
    for sample in sorted(Path(SAMPLES, "hwplib").glob("*.hwp")):
        cfb = CompoundFile.open(sample.read_bytes())
        if docinfo.SUMMARY not in cfb:
            continue
        try:
            opened = HwpFile.open(sample.read_bytes())
        except Exception:
            continue
        if opened.distribution is not None:
            continue  # 배포용 문서 open read-only: they are never saved
        data = cfb.read(docinfo.SUMMARY)
        ps = docinfo.PropertySet.parse(data)
        assert ps.to_bytes() == data, sample.name
        found += 1
        # editing the title rewrites the stream but keeps every other property's bytes
        copy_path = tmp_path / sample.name
        copy_path.write_bytes(sample.read_bytes())
        doc = open_doc(server, copy_path)
        model = copy.deepcopy(doc["model"])
        model["meta"]["title"] = "새 제목"
        save(server, doc, model)
        new = docinfo.PropertySet.parse(CompoundFile.open(copy_path.read_bytes()).read(docinfo.SUMMARY))
        old_raw = dict(ps.props)
        for pid, raw in new.props:
            if pid not in (2, 13):
                assert raw == old_raw[pid], (sample.name, pid)
        assert new.get(2) == "새 제목" and set(old_raw) <= {p for p, _ in new.props}
        assert validate_hwp(copy_path.read_bytes()) == []
    assert found >= 5


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
def test_hancom_files_save_unchanged_with_document_information(server, tmp_path):
    for sample in [Path(SAMPLES, "hwplib", "blank.hwp"), Path(SAMPLES, "hwpxlib", "reader_writer_sample1.hwpx")]:
        copy_path = tmp_path / sample.name
        copy_path.write_bytes(sample.read_bytes())
        doc = open_doc(server, copy_path)
        assert doc["model"]["meta"]["modified"]
        save(server, doc, doc["model"])
        if sample.suffix == ".hwpx":  # the zip is written again; every part keeps its bytes
            with zipfile.ZipFile(sample) as a, zipfile.ZipFile(copy_path) as b:
                assert a.namelist() == b.namelist() and all(a.read(n) == b.read(n) for n in a.namelist())
        else:  # the compound file is laid out again; every stream keeps its bytes
            old, new = CompoundFile.open(sample.read_bytes()), CompoundFile.open(copy_path.read_bytes())
            assert old.streams() == new.streams() and all(old.read(n) == new.read(n) for n in old.streams())


# -- autosave -------------------------------------------------------------------------------------------------------


def post(srv, path, body=None, **kw):
    return request(srv, "POST", path, {} if body is None else body, **kw)


def test_autosave_store_and_recover_flow(server, tmp_path):
    path = make_file(tmp_path, False)
    before = path.read_bytes()
    doc = open_doc(server, path)
    base = f"/api/doc/{doc['id']}/autosave"
    status, body, _ = request(server, "GET", base)
    assert (status, body) == (200, {"exists": False})
    status, body, _ = post(server, base, {"payload": {"doc": {"marker": "가나다"}, "keyOfTmp": []}})
    assert status == 200 and body["size"] > 0
    status, body, _ = request(server, "GET", base)
    assert body["exists"] and body["usable"] and body["sameSession"] and body["name"] == "t.hwpx"
    status, body, _ = request(server, "GET", base + "/payload")
    assert status == 200 and body["payload"]["doc"]["marker"] == "가나다"
    # the real file was not touched
    assert path.read_bytes() == before
    # clearing
    assert post(server, base + "/clear")[1] == {"cleared": True}
    assert request(server, "GET", base)[1] == {"exists": False}
    assert request(server, "GET", base + "/payload")[0] == 404


def test_autosave_is_cleared_by_saving(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    base = f"/api/doc/{doc['id']}/autosave"
    post(server, base, {"payload": {"doc": {}}})
    save(server, doc, doc["model"])
    assert request(server, "GET", base)[1] == {"exists": False}


@pytest.mark.parametrize("payload", [None, [], "x", 5])
def test_autosave_payload_must_be_an_object(server, tmp_path, payload):
    doc = open_doc(server, make_file(tmp_path, False))
    status, body, _ = post(server, f"/api/doc/{doc['id']}/autosave", {"payload": payload})
    assert status == 400 and "payload" in body["error"]


def test_autosave_endpoints_need_the_token_and_the_local_host(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    base = f"/api/doc/{doc['id']}/autosave"
    assert post(server, base, {"payload": {}}, token=False)[0] == 403
    assert post(server, base, {"payload": {}}, token="wrong")[0] == 403
    assert request(server, "GET", base, token=False)[0] == 403
    assert request(server, "GET", base + "/payload", token=False)[0] == 403
    assert post(server, base + "/clear", token=False)[0] == 403
    assert post(server, base, {"payload": {}}, host="evil.example:80")[0] == 403
    assert request(server, "GET", "/api/recent", token=False)[0] == 403
    assert request(server, "GET", "/api/recent", host="evil.example")[0] == 403
    assert post(server, "/api/recent/clear", token=False)[0] == 403
    assert request(server, "GET", "/api/doc/nope/autosave")[0] == 404  # unknown documents
    assert not list(Path(autosave.cache_root()).glob("autosave/*.json"))  # nothing was stored by the refused calls


def test_autosave_too_large_is_refused_without_reading(server, tmp_path):
    import http.client

    doc = open_doc(server, make_file(tmp_path, False))
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    conn.putrequest("POST", f"/api/doc/{doc['id']}/autosave")
    conn.putheader("Host", f"127.0.0.1:{server.server_address[1]}")
    conn.putheader("X-OpenDocs-Token", server.session.token)
    conn.putheader("Content-Length", str(autosave.MAX_PAYLOAD + 1))
    conn.endheaders()
    assert conn.getresponse().status == 413
    conn.close()


def test_autosave_files_are_private(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    post(server, f"/api/doc/{doc['id']}/autosave", {"payload": {"doc": {}}})
    root = autosave.cache_root()
    files = list((root / "autosave").glob("*.json"))
    assert len(files) == 1 and not list((root / "autosave").glob(".~*"))
    assert private(files[0], 0o600)
    assert private((root / "autosave"), 0o700)
    assert private(root, 0o700)
    # the name is a hash: no path of the document in it, and nothing client-chosen
    assert len(files[0].stem) == 40 and all(c in "0123456789abcdef" for c in files[0].stem)
    assert "t.hwpx" not in files[0].name


def test_autosave_is_per_document(server, tmp_path):
    a = open_doc(server, make_file(tmp_path, False, "a"))
    b = open_doc(server, make_file(tmp_path, False, "b"))
    post(server, f"/api/doc/{a['id']}/autosave", {"payload": {"who": "a"}})
    assert request(server, "GET", f"/api/doc/{b['id']}/autosave")[1] == {"exists": False}
    assert request(server, "GET", f"/api/doc/{a['id']}/autosave/payload")[1]["payload"] == {"who": "a"}


def test_autosave_after_a_restart_needs_an_untouched_file(tmp_path):
    path = make_file(tmp_path, False)
    first = Session()
    doc = first.open(str(path))
    key = first.autosave_key(doc)
    first.store.write(key, name=doc.name, path=doc.path, session=first.sid, saves=doc.saves, payload={"doc": {}})
    # a new server session (after a crash): same file, never saved in between → usable
    second = Session()
    doc2 = second.open(str(path))
    record = second.store.read(second.autosave_key(doc2))
    assert record is not None
    assert second.store.usable(record, session=second.sid, path=doc2.path, saves=doc2.saves) == (True, "")
    # the file changed on disk since → not usable
    path.write_bytes(path.read_bytes() + b"\0")
    ok, why = second.store.usable(record, session=second.sid, path=doc2.path, saves=0)
    assert not ok and "파일" in why
    # a copy made after a save of the crashed session is not recoverable (its keys belong to that session)
    record["saves"] = 1
    assert not second.store.usable(record, session=second.sid, path=doc2.path, saves=0)[0]
    # a new document has no path to come back to
    record["saves"] = 0
    assert not second.store.usable(record, session=second.sid, path=None, saves=0)[0]


# -- recent files ---------------------------------------------------------------------------------------------------


def test_recent_files(server, tmp_path):
    assert request(server, "GET", "/api/recent")[1] == []
    a = make_file(tmp_path, False, "a")
    b = make_file(tmp_path, True, "b")
    open_doc(server, a)
    open_doc(server, b)
    names = [r["name"] for r in request(server, "GET", "/api/recent")[1]]
    assert names == ["b.hwp", "a.hwpx"]
    # saving as a new name puts that name first
    doc = open_doc(server, a)
    target = tmp_path / "c.hwpx"
    request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(target)})
    assert [r["name"] for r in request(server, "GET", "/api/recent")[1]][:3] == ["c.hwpx", "b.hwp", "a.hwpx"]
    # a file that is gone drops out of the list; the file itself is private
    b.unlink()
    assert [r["name"] for r in request(server, "GET", "/api/recent")[1]] == ["c.hwpx", "a.hwpx"]
    recent = autosave.cache_root() / "recent.json"
    assert private(recent, 0o600)
    assert post(server, "/api/recent/clear")[1] == {"ok": True}
    assert request(server, "GET", "/api/recent")[1] == []


def test_recent_files_are_capped(tmp_path):
    store = Store(tmp_path / "cache")
    files = []
    for k in range(autosave.MAX_RECENT + 5):
        f = tmp_path / f"f{k}.hwpx"
        f.write_bytes(b"x")
        store.remember(f)
        files.append(f)
    items = store.recent(100)
    assert len(items) == autosave.MAX_RECENT and items[0]["name"] == files[-1].name
    store.remember(files[-3])
    assert store.recent(100)[0]["name"] == files[-3].name and len(store.recent(100)) == autosave.MAX_RECENT


def test_cache_root_override_and_default(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENDOCS_HWP_CACHE", str(tmp_path / "x"))
    assert autosave.cache_root() == tmp_path / "x"
    monkeypatch.delenv("OPENDOCS_HWP_CACHE")
    assert autosave.cache_root().name == "opendocs-hwp"
