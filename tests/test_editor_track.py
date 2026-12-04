"""Tracked changes (변경 추적), server side and library: documents with tracked insertions and deletions in both
formats (marks and tables as app/track.py and hwp5/track.py describe them), untouched saves, accepting and
rejecting (marks and unreferenced table entries go), recorded changes by two authors, refused values, the
reader's text policy and the HWPX -> HWP -> HWPX conversions. The browser side is in test_editor_track_e2e.py."""

from __future__ import annotations

import copy
import io
import os
import re
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import track as HTRACK
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

from helpers import read_part
from test_editor_server import request
from test_editor_tables import open_doc, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    srv.session.keep_hwp_track = True  # these tests look at the HWP 5.0 change records; the policy has its own tests below
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
NOW = "2026-12-03T01:02:03Z"


def check(path_or_bytes, hwp: bool) -> dict:
    data = path_or_bytes if isinstance(path_or_bytes, bytes) else path_or_bytes.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def mark(name: str, tc: int, tmp: str, cs: int = 0, paraend: int = 0) -> dict:
    return {"tmp": tmp, "kind": "marker", "name": name, "tc": tc, "id": tc, "paraend": paraend, "cs": cs}


def items_text(items: list[dict]) -> str:
    return "".join(i["t"] if "t" in i else "" for i in items)


def shown(items: list[dict]) -> str:
    """Text with the marks as <insertBegin1> ..."""
    return "".join(i["t"] if "t" in i else f"<{i['name']}{i['tc']}>" for i in items if "t" in i or i.get("kind") == "marker")


def sample_file(tmp_path: Path, hwp: bool, name: str = "tr") -> Path:
    doc = HwpxDocument()
    doc.add_paragraph("안녕하세요 세계")
    doc.add_paragraph("둘째 문단")
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def with_tables(model: dict, authors: list[str], changes: list[tuple[str, int]]) -> dict:
    """The model with authors and changes ((type, author number from 1)) appended."""
    m = copy.deepcopy(model)
    t = m.setdefault("track", {"authors": [], "changes": []})
    for name in authors:
        t["authors"].append({"id": len(t["authors"]), "name": name, "mark": 1})
    for kind, author in changes:
        t["changes"].append({"id": max((c["id"] for c in t["changes"]), default=0) + 1, "type": kind, "date": NOW,
                             "author": author, "hide": 0})
    return m


def tracked_file(server, tmp_path: Path, hwp: bool, name: str = "tr") -> tuple[Path, dict]:
    """A file whose first paragraph reads 안녕<del 하세 by 홍>요 <ins 가나 by 홍> 세계 <del 끝 by 김>, saved
    by the editor protocol. Returns (path, the model as exported)."""
    path = sample_file(tmp_path, hwp, name)
    doc = open_doc(server, path)
    model = with_tables(doc["model"], ["홍길동", "김철수"], [("Delete", 1), ("Insert", 1), ("Delete", 2)])
    p = model["sections"][0]["paragraphs"][0]
    cs = p["items"][-1]["cs"]
    p["items"] = [i for i in p["items"] if "t" not in i] + [
        {"t": "안녕", "cs": cs}, mark("deleteBegin", 1, "a1"), {"t": "하세", "cs": cs}, mark("deleteEnd", 1, "a2"),
        {"t": "요", "cs": cs}, mark("insertBegin", 2, "a3"), {"t": "가나", "cs": cs}, mark("insertEnd", 2, "a4"),
        {"t": " 세계", "cs": cs}, mark("deleteBegin", 3, "a5"), {"t": "끝", "cs": cs}, mark("deleteEnd", 3, "a6"),
    ]
    saved = save(server, doc, model)
    assert len(saved["created"]) == 6
    return path, check(path, hwp)


def known_model(model: dict) -> dict:
    return copy.deepcopy(model)


# -- documents with tracked changes --------------------------------------------------------------------------------


@FORMATS
def test_tracked_document_is_exported_with_marks_and_tables(server, tmp_path, hwp):
    path, model = tracked_file(server, tmp_path, hwp)
    track = model["track"]
    assert [a["name"] for a in track["authors"]] == ["홍길동", "김철수"]
    assert [(c["id"], c["type"], c["author"]) for c in track["changes"]] == [(1, "Delete", 1), (2, "Insert", 1), (3, "Delete", 2)]
    p = model["sections"][0]["paragraphs"][0]
    assert shown(p["items"]) == "안녕<deleteBegin1>하세<deleteEnd1>요<insertBegin2>가나<insertEnd2> 세계<deleteBegin3>끝<deleteEnd3>"
    assert all("tc" in i and "id" in i for i in p["items"] if i.get("kind") == "marker")
    if hwp:
        assert not HwpFile.open(path.read_bytes()).header.flags & (1 << 14)  # the viewer refuses bit 14 [관찰]


@FORMATS
def test_untouched_save_keeps_the_file(server, tmp_path, hwp):
    path, _ = tracked_file(server, tmp_path, hwp)
    before = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    after = path.read_bytes()
    if hwp:
        assert after == before
    else:
        for part in ("Contents/header.xml", "Contents/section0.xml"):
            assert read_part(after, part) == read_part(before, part)


@FORMATS
def test_typed_marks_are_known_after_a_save(server, tmp_path, hwp):
    """The saved marks get keys, so the next save sends them as known controls (c) and changes nothing."""
    path = sample_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_tables(doc["model"], ["홍길동"], [("Insert", 1)])
    p = model["sections"][0]["paragraphs"][0]
    cs = p["items"][-1]["cs"]
    p["items"] += [mark("insertBegin", 1, "n1", cs), {"t": "추가", "cs": cs}, mark("insertEnd", 1, "n2", cs)]
    saved = save(server, doc, model)
    again = copy.deepcopy(model)
    for it in again["sections"][0]["paragraphs"][0]["items"]:
        if it.get("tmp") in saved["created"]:
            it["c"] = saved["created"][it.pop("tmp")]
    before = path.read_bytes()
    save(server, doc, again)
    if hwp:
        assert path.read_bytes() == before
    check(path, hwp)


# -- accept and reject ---------------------------------------------------------------------------------------------


def resolved(model: dict, pick, mode: str) -> dict:
    """What the editor sends after 변경 내용 적용 ('accept') / 취소 ('reject') of the picked changes."""
    m = copy.deepcopy(model)
    for p in m["sections"][0]["paragraphs"]:
        out, deleted, inserted = [], [], []
        for it in p["items"]:
            if it.get("kind") == "marker" and it["name"] in ("insertBegin", "insertEnd", "deleteBegin", "deleteEnd"):
                stack = inserted if it["name"].startswith("insert") else deleted
                if it["name"].endswith("Begin"):
                    stack.append(it["tc"])
                else:
                    stack.remove(it["tc"])
                if pick(it["tc"]):
                    continue
            elif "t" in it:
                if (mode == "accept" and any(map(pick, deleted))) or (mode == "reject" and any(map(pick, inserted))):
                    continue
            out.append(it)
        p["items"] = out
    return m


@FORMATS
def test_accept_all_and_reject_all_are_saved_as_plain_text(server, tmp_path, hwp):
    path, model = tracked_file(server, tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, resolved(doc["model"], lambda tc: True, "accept"))
    out = check(path, hwp)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "안녕요가나 세계"
    assert out["track"]["changes"] == []  # nothing refers to them any more
    assert [a["name"] for a in out["track"]["authors"]] == ["홍길동", "김철수"]

    path, model = tracked_file(server, tmp_path, hwp, "again")
    doc = open_doc(server, path)
    save(server, doc, resolved(doc["model"], lambda tc: True, "reject"))
    out = check(path, hwp)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "안녕하세요 세계끝"
    assert out["track"]["changes"] == []


@FORMATS
def test_resolving_one_change_keeps_the_others(server, tmp_path, hwp):
    path, model = tracked_file(server, tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, resolved(doc["model"], lambda tc: tc == 2, "reject"))  # reject the insertion by 홍길동
    out = check(path, hwp)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "안녕<deleteBegin1>하세<deleteEnd1>요 세계<deleteBegin3>끝<deleteEnd3>"
    assert [c["id"] for c in out["track"]["changes"]] == [1, 3]
    if hwp:
        mapping = [r for r in HwpFile.open(path.read_bytes()).docinfo if r.tag == 0x11][0].data
        import struct
        assert struct.unpack_from("<i", mapping, 4 * 16)[0] == 2  # the DocInfo count follows


# -- recording -----------------------------------------------------------------------------------------------------


@FORMATS
def test_recorded_insertion_and_deletion_by_two_authors(server, tmp_path, hwp):
    path = sample_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_tables(doc["model"], ["홍길동"], [("Insert", 1)])
    p = model["sections"][0]["paragraphs"][0]
    cs = p["items"][-1]["cs"]
    p["items"] = [i for i in p["items"] if "t" not in i] + [
        {"t": "안녕하세요", "cs": cs}, mark("insertBegin", 1, "r1", cs), {"t": "가나다", "cs": cs}, mark("insertEnd", 1, "r2", cs),
        {"t": " 세계", "cs": cs}]
    saved = save(server, doc, model)
    # the second author deletes part of the first one's insertion and of the plain text
    doc = open_doc(server, path)
    m = with_tables(doc["model"], ["김철수"], [("Delete", 2), ("Delete", 2)])
    items = m["sections"][0]["paragraphs"][0]["items"]
    marks_only = [i for i in items if "t" not in i]
    cs = items[-1]["cs"]
    m["sections"][0]["paragraphs"][0]["items"] = marks_only[:2] + [
        {"t": "안", "cs": cs}, mark("deleteBegin", 2, "d1", cs), {"t": "녕", "cs": cs}, mark("deleteEnd", 2, "d2", cs),
        {"t": "하세요", "cs": cs}, items[[k for k, i in enumerate(items) if i.get("name") == "insertBegin"][0]],
        {"t": "가", "cs": cs}, mark("deleteBegin", 3, "d3", cs), {"t": "나", "cs": cs}, mark("deleteEnd", 3, "d4", cs),
        {"t": "다", "cs": cs}, items[[k for k, i in enumerate(items) if i.get("name") == "insertEnd"][0]], {"t": " 세계", "cs": cs}]
    save(server, doc, m)
    out = check(path, hwp)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == (
        "안<deleteBegin2>녕<deleteEnd2>하세요<insertBegin1>가<deleteBegin3>나<deleteEnd3>다<insertEnd1> 세계")
    assert [(a["id"], a["name"]) for a in out["track"]["authors"]] == [(0, "홍길동"), (1, "김철수")]
    assert [(c["id"], c["type"], c["author"]) for c in out["track"]["changes"]] == [(1, "Insert", 1), (2, "Delete", 2), (3, "Delete", 2)]
    # accepting everything leaves the final text
    doc = open_doc(server, path)
    save(server, doc, resolved(doc["model"], lambda tc: True, "accept"))
    assert shown(check(path, hwp)["sections"][0]["paragraphs"][0]["items"]) == "안하세요가다 세계"


# -- refused values ------------------------------------------------------------------------------------------------


def refuse(server, doc, model, text: str) -> None:
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400 and text in body["error"], body


@FORMATS
def test_bad_tables_and_marks_are_refused(server, tmp_path, hwp):
    path, _ = tracked_file(server, tmp_path, hwp)
    doc = open_doc(server, path)
    base = doc["model"]

    def edit(fn) -> dict:
        m = copy.deepcopy(base)
        fn(m)
        return m

    refuse(server, doc, edit(lambda m: m["track"]["authors"].clear()), "shorter")
    refuse(server, doc, edit(lambda m: m["track"]["authors"][0].update(name="다른 이름")), "cannot be changed")
    refuse(server, doc, edit(lambda m: m["track"]["changes"][0].update(type="Insert")), "cannot be changed")
    refuse(server, doc, edit(lambda m: m["track"]["changes"][0].update(date="2000-01-01T00:00:00Z")), "cannot be changed")
    refuse(server, doc, with_tables(base, ["홍길동"], []), "already there")
    refuse(server, doc, with_tables(base, ["x" * 61], []), "bad track author")
    refuse(server, doc, with_tables(base, ["줄\n바꿈"], []), "bad track author")
    refuse(server, doc, with_tables(base, [""], []), "bad track author")
    refuse(server, doc, with_tables(base, [], [("Replace", 1)]), "bad tracked change")
    refuse(server, doc, with_tables(base, [], [("Insert", 3)]), "no such author")
    bad_date = with_tables(base, [], [("Insert", 1)])
    bad_date["track"]["changes"][-1]["date"] = "yesterday"
    refuse(server, doc, bad_date, "bad tracked change")
    skipped = with_tables(base, [], [("Insert", 1)])
    skipped["track"]["changes"][-1]["id"] = 0  # not above the file's ids
    refuse(server, doc, skipped, "bad tracked change")

    def stray(m, **fields):
        p = m["sections"][0]["paragraphs"][0]
        p["items"].append(mark("insertBegin", 2, "z1") | fields)

    refuse(server, doc, edit(lambda m: stray(m, tc=99)), "unknown tracked change")
    refuse(server, doc, edit(lambda m: stray(m, tc=1)), "does not match")  # change 1 is a deletion
    refuse(server, doc, edit(lambda m: stray(m, id=-1)), "needs an id")
    refuse(server, doc, edit(lambda m: stray(m, paraend=2)), "needs an id")
    # nothing was written by the refused saves
    assert check(path, hwp)["track"] == base["track"]


# -- reader and converters -----------------------------------------------------------------------------------------


@FORMATS
def test_reader_text_leaves_out_deleted_text(server, tmp_path, hwp):
    path, _ = tracked_file(server, tmp_path, hwp)
    if hwp:
        paragraph = HwpFile.open(path.read_bytes()).paragraphs[0]
    else:
        paragraph = HwpxFile.open(path).paragraphs[0]
    assert paragraph.text == "안녕요가나 세계"
    assert paragraph.text_with_deleted == "안녕하세요가나 세계끝"


def test_hwpx_to_hwp_keeps_or_resolves_tracked_changes(server, tmp_path):
    path, _ = tracked_file(server, tmp_path, False)
    data = path.read_bytes()
    kept = hwpx_to_hwp(data)
    out = check(kept, True)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == (
        "안녕<deleteBegin1>하세<deleteEnd1>요<insertBegin2>가나<insertEnd2> 세계<deleteBegin3>끝<deleteEnd3>")
    assert [a["name"] for a in out["track"]["authors"]] == ["홍길동", "김철수"] and len(out["track"]["changes"]) == 3
    final = check(hwpx_to_hwp(data, track_changes="final"), True)
    assert shown(final["sections"][0]["paragraphs"][0]["items"]) == "안녕요가나 세계" and final["track"]["changes"] == []
    original = check(hwpx_to_hwp(data, track_changes="original"), True)
    assert shown(original["sections"][0]["paragraphs"][0]["items"]) == "안녕하세요 세계끝"
    with pytest.raises(ValueError):
        hwpx_to_hwp(data, track_changes="both")


def test_hwp_to_hwpx_converts_the_tables_and_marks(server, tmp_path):
    path, model = tracked_file(server, tmp_path, True)
    back = hwp_to_hwpx(path.read_bytes())
    out = check(back, False)
    assert out["track"]["authors"] == model["track"]["authors"]
    assert out["track"]["changes"] == model["track"]["changes"]
    assert (shown(out["sections"][0]["paragraphs"][0]["items"]) ==
            shown(model["sections"][0]["paragraphs"][0]["items"]))
    header = read_part(back, "Contents/header.xml").decode()
    assert re.search(r'<hh:trackChange type="Delete" date="2026-12-03T01:02:03Z" authorID="1" hide="0" id="1"/>', header)
    assert '<hh:trackChangeAuthor name="김철수" mark="1" id="1"/>' in header
    assert 'TcId="2"' in read_part(back, "Contents/section0.xml").decode()


def test_hwp5_track_records_round_trip():
    assert HTRACK.decode_author(HTRACK.encode_author(3, "이름", 1)) == {"id": 3, "name": "이름", "mark": 1}
    change = HTRACK.decode_change(HTRACK.encode_change(7, "Delete", "2023-02-07T10:21:00Z", 2, 1))
    assert change == {"id": 7, "type": "Delete", "date": "2023-02-07T10:21:00Z", "author": 2, "hide": 1}
    raw = HTRACK.encode_mark("deleteEnd", 4, 9, True)
    assert len(raw) == 16 and HTRACK.decode_mark(raw) == {"name": "deleteEnd", "tc": 4, "id": 9, "paraend": 1}
    assert HTRACK.decode_mark(b"\x09\x00" + b"\x00" * 14) is None
    with pytest.raises(ValueError):
        HTRACK.encode_change(1, "CharShape", "2023-02-07T10:21:00Z", 1)


# -- files from 한글 -----------------------------------------------------------------------------------------------


def sample_copy(tmp_path: Path, name: str) -> Path:
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    src = Path(root) / "hwpxlib" / name if root else None
    if src is None or not src.is_file():
        pytest.skip(f"{name} is not available")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    return path


def test_sample_with_tracked_changes_is_read_and_saved_unchanged(server, tmp_path):
    path = sample_copy(tmp_path, "reader_writer_ChangeTrack.hwpx")
    before = path.read_bytes()
    doc = open_doc(server, path)
    track = doc["model"]["track"]
    assert [a["name"] for a in track["authors"]] == ["fff"]
    assert [(c["id"], c["type"], c["author"]) for c in track["changes"]] == [(1, "Insert", 1), (2, "Delete", 1)]
    items = doc["model"]["sections"][0]["paragraphs"][0]["items"]
    assert shown(items) == "변경<deleteBegin2> 추적<deleteEnd2> \t<insertBegin1>인간은<insertEnd1>"
    save(server, doc, doc["model"])
    after = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(before)) as a, zipfile.ZipFile(io.BytesIO(after)) as b:
        assert a.namelist() == b.namelist()
        for name in a.namelist():
            assert a.read(name) == b.read(name), name
    assert HwpxFile.open(path).paragraphs[0].text == "변경 \t인간은"


def test_sample_converts_to_hwp_and_back(server, tmp_path):
    path = sample_copy(tmp_path, "reader_writer_ChangeTrack.hwpx")
    hwp = hwpx_to_hwp(path.read_bytes())
    out = check(hwp, True)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "변경<deleteBegin2> 추적<deleteEnd2> \t<insertBegin1>인간은<insertEnd1>"
    back = check(hwp_to_hwpx(hwp), False)
    assert back["track"] == load(path.read_bytes()).export()["track"]
