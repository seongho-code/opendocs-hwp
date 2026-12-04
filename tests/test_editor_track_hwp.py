"""Tracked changes saved as HWP 5.0: the file header bit that 한글 needs is refused by the Hancom viewer, so the
request has to say whether the final or the original text is saved (``trackChanges``); 한글's own change records stay."""

from __future__ import annotations

import copy
import threading

import pytest

from opendocs_hwp.app import track as TRK
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.document import HwpFile

from test_editor_server import request
from test_editor_tables import open_doc
from test_editor_track import check, mark, sample_file, shown, with_tables

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


@pytest.fixture()
def server():
    srv = EditorServer(0)  # the default policy: no tracked changes in an .hwp
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def tracked_model(doc: dict) -> dict:
    """안녕<del 하세>요<ins 가나> 세계<del 끝>: three changes by two authors on the first paragraph."""
    model = with_tables(doc["model"], ["홍길동", "김철수"], [("Delete", 1), ("Insert", 1), ("Delete", 2)])
    p = model["sections"][0]["paragraphs"][0]
    cs = p["items"][-1]["cs"]
    p["items"] = [i for i in p["items"] if "t" not in i] + [
        {"t": "안녕", "cs": cs}, mark("deleteBegin", 1, "a1"), {"t": "하세", "cs": cs}, mark("deleteEnd", 1, "a2"),
        {"t": "요", "cs": cs}, mark("insertBegin", 2, "a3"), {"t": "가나", "cs": cs}, mark("insertEnd", 2, "a4"),
        {"t": " 세계", "cs": cs}, mark("deleteBegin", 3, "a5"), {"t": "끝", "cs": cs}, mark("deleteEnd", 3, "a6"),
    ]
    return model


def post(server, doc, model, **extra):
    return request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, **extra})


def first_text(path) -> str:
    return shown(check(path, path.suffix == ".hwp")["sections"][0]["paragraphs"][0]["items"])


def test_hwp_save_of_tracked_changes_is_refused_and_leaves_everything_as_it_was(server, tmp_path):
    path = sample_file(tmp_path, True)
    before = path.read_bytes()
    doc = open_doc(server, path)
    model = tracked_model(doc)
    status, body, _ = post(server, doc, model)
    assert status == 400
    assert "HWP 5.0" in body["error"] and "최종본" in body["error"] and "원본" in body["error"]
    assert path.read_bytes() == before
    # the adapter is as before: a plain save of the unchanged document writes the same bytes ...
    status, saved, _ = post(server, doc, doc["model"])
    assert status == 200, saved
    assert path.read_bytes() == before
    # ... and the choice is still possible afterwards
    status, saved, _ = post(server, doc, model, trackChanges="final")
    assert status == 200, saved
    assert first_text(path) == "안녕요가나 세계"


def test_final_and_original_choices(server, tmp_path):
    path = sample_file(tmp_path, True)
    doc = open_doc(server, path)
    status, saved, _ = post(server, doc, tracked_model(doc), trackChanges="final")
    assert status == 200, saved
    out = check(path, True)
    assert shown(out["sections"][0]["paragraphs"][0]["items"]) == "안녕요가나 세계"
    assert out["track"]["changes"] == []
    assert not HwpFile.open(path.read_bytes()).header.flags & R.FLAG_TRACK_CHANGES

    path = sample_file(tmp_path, True, "second")
    doc = open_doc(server, path)
    status, saved, _ = post(server, doc, tracked_model(doc), trackChanges="original")
    assert status == 200, saved
    assert first_text(path) == "안녕하세요 세계끝"


def test_other_values_are_refused(server, tmp_path):
    path = sample_file(tmp_path, True)
    before = path.read_bytes()
    doc = open_doc(server, path)
    for bad in ("keep", "", "FINAL", 3, ["final"]):
        status, body, _ = post(server, doc, tracked_model(doc), trackChanges=bad)
        assert status == 400, bad
        assert "trackChanges" in body["error"]
    assert path.read_bytes() == before


def test_reopened_hwp_with_change_records_saves_without_asking(server, tmp_path):
    """Markers that are already in the file are not new: an edit elsewhere (or none) saves as before, byte-identical when unchanged."""
    path = sample_file(tmp_path, True)
    doc = open_doc(server, path)
    server.session.keep_hwp_track = True
    assert post(server, doc, tracked_model(doc))[0] == 200
    server.session.keep_hwp_track = False
    path2 = tmp_path / "own.hwp"
    path2.write_bytes(path.read_bytes())
    before = path2.read_bytes()
    doc = open_doc(server, path2)
    status, saved, _ = post(server, doc, doc["model"])
    assert status == 200, saved
    assert path2.read_bytes() == before
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][1]["items"][-1]["t"] = "둘째를 고침"
    status, saved, _ = post(server, doc, model)
    assert status == 200, saved
    assert first_text(path2).startswith("안녕<deleteBegin1>하세<deleteEnd1>요")
    # a new tracked change made in this session still asks
    model2 = copy.deepcopy(doc["model"])
    items = model2["sections"][0]["paragraphs"][1]["items"]
    items += [mark("insertBegin", 2, "z1"), {"t": "추가", "cs": items[-1]["cs"]}, mark("insertEnd", 2, "z2")]
    status, body, _ = post(server, doc, model2)
    assert status == 400 and "track-changes-choice" in body["error"]


def test_a_document_without_changes_needs_no_choice(server, tmp_path):
    path = sample_file(tmp_path, True)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["items"][-1]["t"] = "고침"
    status, saved, _ = post(server, doc, model)
    assert status == 200, saved
    status, saved, _ = post(server, doc, model, trackChanges="final")
    assert status == 200, saved


def test_hwpx_keeps_the_changes_and_a_hwpx_document_saved_as_hwp_asks(server, tmp_path):
    path = sample_file(tmp_path, False)
    doc = open_doc(server, path)
    model = tracked_model(doc)
    status, saved, _ = post(server, doc, model)
    assert status == 200, saved
    assert first_text(path).startswith("안녕<deleteBegin1>하세<deleteEnd1>요")
    # the same document saved as a new .hwp file
    target = tmp_path / "copy.hwp"
    doc = open_doc(server, path)
    status, body, _ = post(server, doc, doc["model"], path=str(target))
    assert status == 400 and "track-changes-choice" in body["error"] and not target.exists()
    status, saved, _ = post(server, doc, doc["model"], path=str(target), trackChanges="original")
    assert status == 200, saved
    assert first_text(target) == "안녕하세요 세계끝"
    assert first_text(path).startswith("안녕<deleteBegin1>")  # the .hwpx on disk is as it was


def test_changes_that_come_from_hancom_are_kept(server, tmp_path):
    """A file whose FileHeader has the change-tracking bit (한글 wrote the records) is saved with its changes."""
    path = sample_file(tmp_path, True)
    doc = open_doc(server, path)
    server.session.keep_hwp_track = True
    assert post(server, doc, tracked_model(doc))[0] == 200
    server.session.keep_hwp_track = False
    cfb = CompoundFile.open(path.read_bytes())
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    header.flags |= R.FLAG_TRACK_CHANGES
    cfb.write("FileHeader", header.to_bytes())
    path = tmp_path / "hancom.hwp"  # (a new name: the first one is open in the server)
    path.write_bytes(cfb.to_bytes())
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][1]["items"][-1]["t"] = "둘째를 고침"
    status, saved, _ = post(server, doc, model)
    assert status == 200, saved
    assert first_text(path).startswith("안녕<deleteBegin1>하세<deleteEnd1>요")
    # (the adapter writes a changed file without the header bit, the viewer refuses it: that is older behaviour)
    status, saved, _ = post(server, doc, model)  # and a second save does not ask either
    assert status == 200, saved
    assert first_text(path).startswith("안녕<deleteBegin1>하세<deleteEnd1>요")


# -- the model transform ---------------------------------------------------------------------------------------------


def para(*items):
    return {"items": list(items)}


def txt(t, cs=0):
    return {"t": t, "cs": cs}


def m(name, tc, paraend=0):
    return {"kind": "marker", "name": name, "tc": tc, "id": tc, "paraend": paraend, "cs": 0}


def texts(paragraphs):
    return ["".join(i.get("t", "") for i in p["items"]) for p in paragraphs]


def test_resolve_all_text_and_paragraph_marks():
    model = {"sections": [{"paragraphs": [
        para(txt("가"), m("deleteBegin", 1), txt("나"), m("deleteEnd", 1), txt("다")),
        para(m("deleteBegin", 2), txt("지워질 문단"), m("deleteEnd", 2, 1)),  # the whole paragraph is deleted
        para(m("insertBegin", 3), txt("넣은 문단"), m("insertEnd", 3, 1)),
        para(txt("끝")),
    ]}], "track": {}}
    final = TRK.resolve_all(model, "final")
    assert texts(final["sections"][0]["paragraphs"]) == ["가다", "넣은 문단", "끝"]
    original = TRK.resolve_all(model, "original")
    assert texts(original["sections"][0]["paragraphs"]) == ["가나다", "지워질 문단", "끝"]
    assert not TRK.has_changes(final) and not TRK.has_changes(original)
    assert TRK.has_changes(model)  # the input is not changed
    with pytest.raises(EditError):
        TRK.resolve_all(model, "keep")


def test_resolve_all_nested_lists_objects_and_open_ranges():
    cell = {"paragraphs": [para(txt("셀 "), m("deleteBegin", 5), txt("지움"), m("deleteEnd", 5))]}
    table = {"kind": "table", "c": "k1", "lists": [cell]}
    picture = {"kind": "picture", "c": "k2"}
    model = {"sections": [{"paragraphs": [
        para(m("insertBegin", 1), table, picture, m("insertEnd", 1), txt("뒤")),   # an inserted table and picture
        para(txt("열린"), m("deleteBegin", 2), txt("끝까지")),                      # a range that runs to the paragraph end
        para(txt("앞까지"), m("insertEnd", 3), txt("뒤")),                          # an end without a begin
    ]}]}
    final = TRK.resolve_all(model, "final")
    paras = final["sections"][0]["paragraphs"]
    assert [i.get("kind", "t") for i in paras[0]["items"]] == ["table", "picture", "t"]
    assert texts(paras[0]["items"][0]["lists"][0]["paragraphs"]) == ["셀 "]
    assert texts(paras)[1:] == ["열린", "앞까지뒤"]
    original = TRK.resolve_all(model, "original")
    paras = original["sections"][0]["paragraphs"]
    assert texts(paras) == ["뒤", "열린끝까지", "뒤"]
    assert [i.get("kind", "t") for i in paras[0]["items"]] == ["t"]
