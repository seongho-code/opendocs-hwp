"""Hyperlinks, bookmarks, hidden comments and click-here fields of real files (the hwpxlib / hwplib test files
in OPENDOCS_HWP_SAMPLES; skipped when they are not there): unchanged saves keep the file byte for byte, and
edits are written back in the file's own encoding."""

from __future__ import annotations

import copy
import os
import threading
from pathlib import Path

import pytest

from opendocs_hwp.app.server import EditorServer, load

from helpers import read_part
from test_editor_marks import FORMATS, check, of_kind, text_in
from test_editor_server import request
from test_editor_tables import open_doc, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def copy_of(tmp_path, folder: str, name: str) -> Path:
    root = os.environ.get("OPENDOCS_HWP_SAMPLES")
    src = Path(root) / folder / name if root else None
    if src is None or not src.is_file():
        pytest.skip(f"{folder}/{name} is not available")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    return path


def resave(server, doc, path) -> bool:
    """Saving the model as it was exported changes nothing in it (the container of a file 한글 wrote is written
    again, so the bytes are not compared here; test_editor_marks.py does that for files made here)."""
    before = load(path.read_bytes()).export()
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"]})[0] == 200
    return load(path.read_bytes()).export() == before


def test_sample_hyperlink_old_command_and_edit(server, tmp_path):
    path = copy_of(tmp_path, "hwpxlib", "tool_textextractor_Table.hwpx")
    doc = open_doc(server, path)
    hyper = [f for f in of_kind(doc["model"], "fieldBegin") if f["fieldType"] == "HYPERLINK"]
    assert [f["target"] for f in hyper] == ["www.daum.net"]  # "www.daum.net|-;1;0;0" in the file
    assert resave(server, doc, path)
    model = copy.deepcopy(doc["model"])
    next(f for f in of_kind(model, "fieldBegin") if f["fieldType"] == "HYPERLINK")["target"] = "https://www.naver.com/"
    save(server, doc, model)
    back = check(path, False)
    assert [f["target"] for f in of_kind(back, "fieldBegin") if f["fieldType"] == "HYPERLINK"] == ["https://www.naver.com/"]
    assert "https\\://www.naver.com/;1;0;0" in read_part(path.read_bytes(), "Contents/section0.xml").decode()


def test_sample_hyperlink_with_escapes(server, tmp_path):
    path = copy_of(tmp_path, "hwpxlib", "error_20240919_테스트문서.hwpx")
    doc = open_doc(server, path)
    [link] = [f for f in of_kind(doc["model"], "fieldBegin") if f["fieldType"] == "HYPERLINK"]
    assert link["target"] == ("http:///BizRunner/Common/FileDownloadAllPage.bzr?spaceID=0&cabinetID=1165"
                              "&oid=1240814103339101467&fieldID=zzzuser014")
    assert resave(server, doc, path)


def test_sample_bookmark_rename_hwp(server, tmp_path):
    path = copy_of(tmp_path, "hwplib", "basic_책갈피.hwp")
    doc = open_doc(server, path)
    [bm] = of_kind(doc["model"], "bookmark")
    assert bm["name"] == "abc123"
    assert resave(server, doc, path)
    model = copy.deepcopy(doc["model"])
    of_kind(model, "bookmark")[0]["name"] = "새이름"
    save(server, doc, model)
    assert [b["name"] for b in of_kind(check(path, True), "bookmark")] == ["새이름"]


def test_sample_hidden_comment_edit_hwp(server, tmp_path):
    path = copy_of(tmp_path, "hwplib", "basic_숨은설명.hwp")
    doc = open_doc(server, path)
    comments = of_kind(doc["model"], "comment")
    assert comments and comments[0]["lists"][0]["paragraphs"]
    assert resave(server, doc, path)
    model = copy.deepcopy(doc["model"])
    of_kind(model, "comment")[0]["lists"][0]["paragraphs"][0]["items"] = [{"t": "바뀐 설명", "cs": 0}]
    save(server, doc, model)
    back = check(path, True)
    assert text_in(of_kind(back, "comment")[0]["lists"][0]["paragraphs"][0]) == "바뀐 설명"


@FORMATS
def test_sample_click_here_guide_edit(server, tmp_path, hwp):
    path = copy_of(tmp_path, "hwplib" if hwp else "hwpxlib", "setting-fields.hwp" if hwp else "reader_writer_sample1.hwpx")
    doc = open_doc(server, path)
    clicks = [f for f in of_kind(doc["model"], "fieldBegin") if f["fieldType"] == "CLICK_HERE"]
    assert clicks and all("memo" in f for f in clicks)
    assert resave(server, doc, path)
    model = copy.deepcopy(doc["model"])
    next(f for f in of_kind(model, "fieldBegin") if f["fieldType"] == "CLICK_HERE").update(guide="바뀐 안내문", memo="바뀐 메모")
    save(server, doc, model)
    first = next(f for f in of_kind(check(path, hwp), "fieldBegin") if f["fieldType"] == "CLICK_HERE")
    assert (first["guide"], first["memo"]) == ("바뀐 안내문", "바뀐 메모")
