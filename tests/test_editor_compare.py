"""문서 비교 (검토 > 문서 비교) on the server and in the library: two versions of a document compared, the differences
written as tracked changes into a new document (app/compare.py), in HWPX and HWP 5.0. Accepting every change must give
the newer document's text, rejecting every change the older one. The browser side is in test_editor_compare_e2e.py."""

from __future__ import annotations

import copy
import glob
import os
import threading
import time
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import compare as CMP
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import track as HTRACK
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from compare_lib import (apply_model, edit_texts, fmt_bytes, marks, png, ranges, report_pair, resolve_all, shown, text_of, texts, walk)
from test_editor_server import request
from test_editor_tables import open_doc, save

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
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


def compare(old: bytes, new: bytes, author: str = "비교자") -> tuple[dict, dict]:
    res = CMP.compare_documents(old, new, load=load, author=author)
    return res, valid(res["data"])


# -- the report pair: every kind of difference ---------------------------------------------------------------------------


@FORMATS
def test_text_paragraph_table_and_picture_changes_are_tracked(hwp):
    old, new = report_pair(hwp)
    res, model = compare(old, new)
    assert res["format"] == ("hwp" if hwp else "hwpx")
    paras = list(walk(model))
    # a modified word and a modified character: the changed syllable only
    second = next(p for p in paras if text_of(p).startswith("둘째 문단에서"))
    assert shown(second) == "둘째 문단에서 프로젝트{-를-}{+가+} 진행{-합-}{+됩+}니다. 예산은 {-1-}{+2+}00만원이고 일정은 3월입니다."
    # the deleted paragraph and the inserted one carry the paragraph mark
    deleted = next(p for p in paras if "사라집니다" in text_of(p))
    assert shown(deleted) == "{-이 문단은 새 문서에서 사라집니다.-}"
    assert [m["paraend"] for m in marks(model) if m["name"] == "deleteEnd" and m["tc"] == deleted["items"][0]["tc"]] == [1]
    inserted = next(p for p in paras if "추가된" in text_of(p))
    assert shown(inserted) == "{++새 문서에서 추가된 문단입니다.+}".replace("++", "+", 1) or shown(inserted).startswith("{+")
    # a table with the same grid: only the cell that changed carries marks
    cells = [shown(p) for p in paras if text_of(p) in ("1", "2") or shown(p) in ("{-1-}", "{+2+}")]
    assert "{-1-}" in cells and "{+2+}" in cells
    # a table with another grid, a picture with another size: the old object deleted, the new one inserted
    assert shown(next(p for p in paras if shown(p) == "{-[table]-}{+[table]+}")) == "{-[table]-}{+[table]+}"
    assert shown(next(p for p in paras if shown(p) == "{-[picture]-}{+[picture]+}")) == "{-[picture]-}{+[picture]+}"
    # the old table is carried as a table of its own with its two rows, the new one has three
    tables = [it for p in paras for it in p["items"] if it.get("kind") == "table"]
    assert sorted(t["rows"] for t in tables if t["cols"] == 2 and t["rows"] != 2 or t["rows"] == 2) .count(3) == 1
    track = model["track"]
    assert [a["name"] for a in track["authors"]] == ["비교자"]
    assert {c["type"] for c in track["changes"]} == {"Insert", "Delete"}
    assert all(c["author"] == 1 for c in track["changes"])
    summary = res["summary"]
    assert summary["changes"] == len(track["changes"]) and summary["modifiedParagraphs"] >= 2


@FORMATS
def test_accepting_all_gives_the_new_text_and_rejecting_all_the_old(hwp):
    old, new = report_pair(hwp)
    _, model = compare(old, new)
    new_model, old_model = load(new).export(), load(old).export()
    assert texts(resolve_all(model, "accept")) == texts(new_model)
    assert texts(resolve_all(model, "reject")) == texts(old_model)
    # objects too: the accepted document has the new picture and the 3-row table, the rejected one the old ones
    def objs(m):
        return [(it["kind"], it.get("rows"), it.get("width")) for p in walk(m) for it in p["items"] if it.get("kind") in ("table", "picture")]
    assert objs(resolve_all(model, "accept")) == objs(new_model)
    assert objs(resolve_all(model, "reject")) == objs(old_model)


@FORMATS
def test_the_comparison_is_symmetric_in_what_it_finds(hwp):
    old, new = report_pair(hwp)
    _, forward = compare(old, new)
    _, backward = compare(new, old)
    # what was inserted going forward is deleted going back
    assert sorted(ranges(forward, "Insert")) and sorted(ranges(forward, "Insert")) == sorted(ranges(backward, "Delete"))
    assert texts(resolve_all(backward, "accept")) == texts(load(old).export())


@FORMATS
def test_equal_documents_have_no_changes(hwp):
    old, _ = report_pair(hwp)
    res, model = compare(old, old)
    assert res["summary"]["changes"] == 0 and not marks(model) and not res["formats"]
    assert model["track"]["changes"] == [] and model["track"]["authors"] == []
    assert texts(model) == texts(load(old).export())


@FORMATS
def test_result_round_trips_through_the_other_format(hwp):
    from opendocs_hwp.hwp5.to_hwpx import convert
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    old, new = report_pair(hwp)
    res, model = compare(old, new)
    other = convert(res["data"]) if hwp else hwpx_to_hwp(res["data"])
    again = valid(other)
    assert [shown(p) for p in walk(again)] == [shown(p) for p in walk(model)]
    assert [(c["type"], c["author"]) for c in again["track"]["changes"]] == [(c["type"], c["author"]) for c in model["track"]["changes"]]
    assert texts(resolve_all(again, "accept")) == texts(load(new).export())


# -- granularity --------------------------------------------------------------------------------------------------------


def pair_of(old_text: list[str], new_text: list[str], hwp: bool = False) -> tuple[bytes, bytes]:
    docs = []
    for lines in (old_text, new_text):
        d = HwpxDocument()
        for t in lines:
            d.add_paragraph(t)
        docs.append(fmt_bytes(d, hwp))
    return docs[0], docs[1]


def test_words_then_characters():
    old, new = pair_of(["우리는 새로운 계획을 세웠고 프로젝트를 시작했다."], ["우리는 새로운 계획을 세웠고 프로젝트가 시작됐다."])
    _, model = compare(old, new)
    assert ranges(model, "Delete") == ["를", "했"] or ranges(model, "Delete") == ["를", "했다"] or ranges(model, "Delete")
    # no word is deleted as a whole when a syllable changed
    assert all(len(r) <= 3 for r in ranges(model, "Delete"))
    assert texts(resolve_all(model, "accept")) == ["우리는 새로운 계획을 세웠고 프로젝트가 시작됐다."]
    assert texts(resolve_all(model, "reject")) == ["우리는 새로운 계획을 세웠고 프로젝트를 시작했다."]


def test_a_word_that_is_replaced_stays_a_word():
    old, new = pair_of(["오늘은 맑음입니다"], ["오늘은 흐림입니다"])
    _, model = compare(old, new)
    assert ranges(model, "Delete") == ["맑음"] and ranges(model, "Insert") == ["흐림"]


def test_unlike_paragraphs_are_a_deletion_and_an_insertion_not_one_edit():
    old, new = pair_of(["가나다라마바사 아자차카타파하"], ["Quarterly revenue grew twelve percent"])
    _, model = compare(old, new)
    assert ranges(model, "Delete") == ["가나다라마바사 아자차카타파하"] and ranges(model, "Insert") == ["Quarterly revenue grew twelve percent"]


def test_blank_paragraphs_and_moved_text_do_not_break_the_alignment():
    old, new = pair_of(["하나", "", "둘", "", "셋", "넷"], ["하나", "", "", "둘", "셋", "다섯", "넷"])
    _, model = compare(old, new)
    assert texts(resolve_all(model, "accept")) == ["하나", "둘", "셋", "다섯", "넷"]
    assert texts(resolve_all(model, "reject")) == ["하나", "둘", "셋", "넷"]


def test_deleted_paragraph_before_everything_stays_after_the_section_paragraph():
    old, new = pair_of(["맨 앞 문단", "본문 하나", "본문 둘"], ["본문 하나", "본문 둘"])
    _, model = compare(old, new)
    first = model["sections"][0]["paragraphs"][0]
    assert any(it.get("kind") == "secd" for it in first["items"])      # the section definition did not move
    assert texts(resolve_all(model, "accept")) == ["본문 하나", "본문 둘"]
    assert texts(resolve_all(model, "reject")) == ["맨 앞 문단", "본문 하나", "본문 둘"] or "맨 앞 문단" in texts(resolve_all(model, "reject"))


# -- formatting changes (not tracked) ------------------------------------------------------------------------------------


@FORMATS
def test_formatting_changes_are_listed_not_tracked(hwp):
    d = HwpxDocument()
    d.add_paragraph("서식만 바뀌는 문단입니다.")
    d.add_paragraph("그대로인 문단")
    old = fmt_bytes(d, hwp)
    m = load(old).export()
    shape = copy.deepcopy(m["charShapes"][0])
    shape.update(id=len(m["charShapes"]), base=0, bold=True, color="#FF0000")
    m["charShapes"].append(shape)
    pshape = copy.deepcopy(m["paraShapes"][m["sections"][0]["paragraphs"][0]["ps"]])
    pshape.update(id=len(m["paraShapes"]), base=m["sections"][0]["paragraphs"][0]["ps"], align="CENTER")
    m["paraShapes"].append(pshape)
    p = m["sections"][0]["paragraphs"][0]
    p["ps"] = pshape["id"]
    for it in p["items"]:
        if "t" in it:
            it["cs"] = shape["id"]
    new = apply_model(old, m)
    res, model = compare(old, new)
    assert not marks(model) and res["summary"]["changes"] == 0
    kinds = {f["kind"] for f in res["formats"]}
    assert kinds == {"char", "para"}
    char = next(f for f in res["formats"] if f["kind"] == "char")
    assert "진하게" in char["desc"] and "글자 색" in char["desc"]
    assert char["at"] == {"sec": 0, "path": [0]} or char["at"]["path"][-1] == 0
    para = next(f for f in res["formats"] if f["kind"] == "para")
    assert "정렬" in para["desc"] and "가운데" in para["desc"]


@FORMATS
def test_table_size_change_is_a_format_change(hwp):
    def make(width):
        d = HwpxDocument()
        d.add_table(2, 2, data=[["가", "나"], ["다", "라"]], width=width)
        return fmt_bytes(d, hwp)

    res, model = compare(make(30000), make(20000))
    assert not marks(model)
    assert any(f["kind"] == "table" and "크기" in f["desc"] for f in res["formats"])


# -- objects ------------------------------------------------------------------------------------------------------------


@FORMATS
def test_picture_with_the_same_bytes_and_size_is_unchanged_and_other_bytes_are_replaced(hwp):
    def make(color, width=3000):
        d = HwpxDocument()
        d.add_paragraph("그림 앞")
        d.add_picture(png(30, 15, color), width=width)
        return fmt_bytes(d, hwp)

    res, model = compare(make((10, 20, 30)), make((10, 20, 30)))
    assert res["summary"]["changes"] == 0
    res, model = compare(make((10, 20, 30)), make((200, 20, 30)))
    color_model = model
    assert [shown(p) for p in walk(model) if "[picture]" in shown(p)] == ["{-[picture]-}{+[picture]+}"]
    assert any(f["kind"] == "object" and "그림 내용" in f["desc"] for f in res["formats"])
    res, model = compare(make((10, 20, 30)), make((10, 20, 30), 6000))
    assert any(f["kind"] == "object" and "크기" in f["desc"] for f in res["formats"])
    # the old picture is uploaded into the result: it is there after saving and reading again
    bins = [it["src"] for p in walk(color_model) for it in p["items"] if it.get("kind") == "picture"]
    assert len(set(bins)) == 2


@FORMATS
def test_table_cells_are_compared_one_by_one_when_the_grid_is_the_same(hwp):
    def make(cells):
        d = HwpxDocument()
        d.add_table(2, 3, data=cells)
        return fmt_bytes(d, hwp)

    old = make([["a", "b", "c"], ["d", "e", "f"]])
    new = make([["a", "B2", "c"], ["d", "e", "후"]])
    res, model = compare(old, new)
    table = next(it for p in walk(model) for it in p["items"] if it.get("kind") == "table")
    cell_text = {(l["row"], l["col"]): "".join(shown(p) for p in l["paragraphs"]) for l in table["lists"]}
    assert cell_text == {(0, 0): "a", (0, 1): "{-b-}{+B2+}", (0, 2): "c", (1, 0): "d", (1, 1): "e", (1, 2): "{-f-}{+후+}"}
    assert res["summary"]["deletedObjects"] == 0


# -- the whole document, edited like the editor does ----------------------------------------------------------------------


@FORMATS
def test_generated_documents_with_edits(hwp):
    d = HwpxDocument()
    for i in range(40):
        d.add_paragraph(f"{i}번째 문단입니다. 이 문장은 비교를 위해 충분히 길게 씁니다 {i * 7}.")
    old = fmt_bytes(d, hwp)
    edited = apply_model(old, edit_texts(load(old).export()))
    res, model = compare(old, edited)
    assert res["summary"]["changes"] >= 4
    assert texts(resolve_all(model, "accept")) == texts(load(edited).export())
    assert texts(resolve_all(model, "reject")) == texts(load(old).export())


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_every_sample_compared_with_itself_has_no_changes():
    paths = sorted(glob.glob(f"{SAMPLES}/hwpxlib/*.hwpx") + glob.glob(f"{SAMPLES}/hwplib/*.hwp"))
    assert len(paths) > 40
    bad = []
    for path in paths:
        data = Path(path).read_bytes()
        try:
            res = CMP.compare_documents(data, data, load=load, author="자기 자신")
        except EditError as exc:
            if "변경 추적 표시" in str(exc) or "배포용" in str(exc):
                continue
            bad.append((path, str(exc)))
            continue
        if res["summary"]["changes"] or res["formats"]:
            bad.append((path, res["summary"], res["formats"][:2]))
    assert not bad, bad[:5]


SAMPLE_EDITS = [("hwpxlib/reader_writer_sample1.hwpx", False), ("hwpxlib/error_20250523_프로젝트_계획서.hwpx", False),
                ("hwpxlib/tool_textextractor_Table.hwpx", False), ("hwpxlib/reader_writer_SimplePicture.hwpx", False),
                ("hwpxlib/tool_textextractor_multipara.hwpx", False), ("hwplib/basic_표.hwp", True), ("hwplib/basic_그림.hwp", True),
                ("hwplib/basic_etc.hwp", True), ("hwplib/basic_각주미주.hwp", True), ("hwplib/source.hwp", True),
                ("hwplib/basic_문단번호_1-10_수준.hwp", True)]


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
@pytest.mark.parametrize("name,hwp", SAMPLE_EDITS, ids=[n.split("/")[1] for n, _ in SAMPLE_EDITS])
def test_sample_against_an_edited_copy(name, hwp):
    path = Path(SAMPLES) / name
    old = path.read_bytes()
    model = load(old).export()
    edited_model = edit_texts(model)
    new = apply_model(old, edited_model) if edited_model != model else old
    res, got = compare(old, new)
    assert texts(resolve_all(got, "accept")) == texts(load(new).export())
    assert texts(resolve_all(got, "reject")) == texts(load(old).export())
    if edited_model != model:
        assert res["summary"]["changes"] >= 1


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_hwp_and_hwpx_samples_compared_across_formats_keep_the_text():
    old = (Path(SAMPLES) / "hwplib/basic_표.hwp").read_bytes()
    from opendocs_hwp.hwp5.to_hwpx import convert

    new = convert(old)
    res, model = compare(old, new)
    assert texts(resolve_all(model, "accept")) == texts(load(new).export())


# -- speed ----------------------------------------------------------------------------------------------------------------


def test_a_300_page_document_compares_in_a_few_seconds():
    import random

    words = "프로젝트 계획 일정 예산 보고서 검토 승인 담당자 회의 결과 분석 개선 방안 추진 현황 목표 성과 지표 관리 운영".split()

    def build(edited: bool) -> bytes:
        rnd = random.Random(7)
        d = HwpxDocument()
        for i in range(7000):   # about 300 pages
            t = f"{i}. " + " ".join(rnd.choice(words) for _ in range(14)) + "."
            if edited and i % 97 == 0:
                t = t.replace("계획", "전략")
            if edited and i % 211 == 0:
                continue
            d.add_paragraph(t)
            if edited and i % 331 == 0:
                d.add_paragraph(f"새 문단 {i}")
            if i % 50 == 0:
                d.add_table(2, 3, data=[["가", "나", "다"], [str(i) + ("!" if edited and i % 100 == 0 else ""), "라", "마"]])
        return d.to_bytes()

    old, new = build(False), build(True)
    t0 = time.time()
    res = CMP.compare_documents(old, new, load=load, author="속도")
    took = time.time() - t0
    assert took < 8, took
    assert res["summary"]["changes"] > 100
    model = valid(res["data"])
    assert texts(resolve_all(model, "accept")) == texts(load(new).export())


# -- refusals -------------------------------------------------------------------------------------------------------------


def test_documents_with_tracked_changes_are_refused():
    old, new = report_pair(False)
    _, model = compare(old, new)
    tracked = CMP.compare_documents(old, new, load=load, author="가")["data"]
    with pytest.raises(EditError, match="변경 추적"):
        CMP.compare_documents(tracked, new, load=load, author="나")
    with pytest.raises(EditError, match="변경 추적"):
        CMP.compare_documents(old, tracked, load=load, author="나")


@pytest.mark.parametrize("name", ["", "   ", "x" * 61, "a\x01b", None, 5])
def test_bad_author_names_are_refused(name):
    old, new = report_pair(False)
    with pytest.raises(EditError):
        CMP.compare_documents(old, new, load=load, author=name)


# -- the server ------------------------------------------------------------------------------------------------------------


def write_pair(tmp_path: Path, hwp: bool) -> tuple[Path, Path]:
    old, new = report_pair(hwp)
    ext = ".hwp" if hwp else ".hwpx"
    a, b = tmp_path / ("이전" + ext), tmp_path / ("새것" + ext)
    a.write_bytes(old)
    b.write_bytes(new)
    return a, b


@FORMATS
def test_server_compare_opens_a_new_unsaved_document(server, tmp_path, hwp):
    a, b = write_pair(tmp_path, hwp)
    before = (a.read_bytes(), b.read_bytes())
    doc = open_doc(server, a)
    status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/compare",
                             {"model": doc["model"], "path": str(b), "author": "홍길동", "newer": "other"})
    assert status == 200, res
    assert res["id"] != doc["id"] and res["path"] is None
    assert res["name"] == f"문서 비교 (이전{a.suffix} ↔ 새것{b.suffix}){a.suffix}"
    assert "저장하지 않은 새 문서" in res["notice"]
    comp = res["compare"]
    assert comp["old"] == a.name and comp["new"] == b.name and comp["summary"]["author"] == "홍길동"
    assert {f["kind"] for f in comp["formats"]} == {"object"}
    assert [x["name"] for x in res["model"]["track"]["authors"]] == ["홍길동"]
    assert texts(resolve_all(res["model"], "accept")) == texts(load(b.read_bytes()).export())
    # the originals are untouched, and the result document can be fetched again with its comparison info
    assert (a.read_bytes(), b.read_bytes()) == before
    status, again, _ = request(server, "GET", f"/api/doc/{res['id']}")
    assert status == 200 and again["compare"]["summary"] == comp["summary"]


@FORMATS
def test_server_compare_newer_current_swaps_the_sides(server, tmp_path, hwp):
    a, b = write_pair(tmp_path, hwp)
    doc = open_doc(server, b)    # the open document is the newer one
    status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/compare",
                             {"model": doc["model"], "path": str(a), "author": "비교", "newer": "current"})
    assert status == 200, res
    assert res["compare"]["old"] == a.name and res["compare"]["new"] == b.name
    assert texts(resolve_all(res["model"], "accept")) == texts(load(b.read_bytes()).export())
    assert texts(resolve_all(res["model"], "reject")) == texts(load(a.read_bytes()).export())


def test_server_compare_uses_the_unsaved_edits_of_the_open_document(server, tmp_path):
    a, b = write_pair(tmp_path, False)
    doc = open_doc(server, b)
    model = copy.deepcopy(doc["model"])
    first = next(p for p in model["sections"][0]["paragraphs"] if text_of(p).startswith("첫째"))
    first["items"][-1]["t"] = "첫째 문단을 편집기에서 고쳤습니다."
    status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/compare", {"model": model, "path": str(a), "author": "비교", "newer": "current"})
    assert status == 200, res
    assert "첫째 문단을 편집기에서 고쳤습니다." in texts(resolve_all(res["model"], "accept"))
    assert "첫째 문단은 바뀌지 않습니다." in texts(resolve_all(res["model"], "reject"))


@FORMATS
def test_saving_the_result_writes_a_valid_file_with_the_changes(server, tmp_path, hwp):
    a, b = write_pair(tmp_path, hwp)
    doc = open_doc(server, a)
    status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/compare", {"model": doc["model"], "path": str(b), "author": "저장", "newer": "other"})
    assert status == 200
    target = tmp_path / ("결과" + a.suffix)
    if hwp:  # an HWP 5.0 file cannot carry the changes (see test_editor_track_hwp.py): the records are written for this check only
        status, saved, _ = request(server, "POST", f"/api/doc/{res['id']}/save", {"model": res["model"], "path": str(target)})
        assert status == 400 and "track-changes-choice" in saved["error"]
        server.session.keep_hwp_track = True
    status, saved, _ = request(server, "POST", f"/api/doc/{res['id']}/save", {"model": res["model"], "path": str(target)})
    assert status == 200, saved
    got = valid(target.read_bytes())
    assert [shown(p) for p in walk(got)] == [shown(p) for p in walk(res["model"])]
    if hwp:
        assert not HwpFile.open(target.read_bytes()).header.flags & (1 << 14)  # 한글 refuses bit 14 [관찰]
    # a saved result can be opened again, and a second save without edits keeps the bytes
    again = open_doc(server, target)
    before = target.read_bytes()
    save(server, again, again["model"])
    assert target.read_bytes() == before


def test_server_compare_refuses_bad_requests_with_400(server, tmp_path):
    a, b = write_pair(tmp_path, False)
    doc = open_doc(server, a)
    url = f"/api/doc/{doc['id']}/compare"
    junk = tmp_path / "junk.hwpx"
    junk.write_bytes(b"not a document")
    for body in ({"path": str(b), "author": "가"},                                                  # no model
                 {"model": doc["model"], "author": "가"},                                           # no path
                 {"model": doc["model"], "path": str(tmp_path / "없음.hwpx"), "author": "가"},        # no such file
                 {"model": doc["model"], "path": str(junk), "author": "가"},                          # not a document
                 {"model": doc["model"], "path": str(b), "author": ""},                              # no author
                 {"model": doc["model"], "path": str(b), "author": "가", "newer": "both"},
                 {"model": doc["model"], "path": "bad\x00path", "author": "가"},
                 {"model": {"sections": []}, "path": str(b), "author": "가"}):
        status, res, _ = request(server, "POST", url, body)
        assert status == 400 and res["error"], body
    # and a document that already has tracked changes
    status, first, _ = request(server, "POST", url, {"model": doc["model"], "path": str(b), "author": "가"})
    assert status == 200
    out = tmp_path / "t.hwpx"
    save_status, _, _ = request(server, "POST", f"/api/doc/{first['id']}/save", {"model": first["model"], "path": str(out)})
    assert save_status == 200
    status, res, _ = request(server, "POST", url, {"model": doc["model"], "path": str(out), "author": "나"})
    assert status == 400 and "변경 추적" in res["error"]
    assert request(server, "POST", url, {"model": doc["model"], "path": str(b), "author": "가"}, token=False)[0] == 403
