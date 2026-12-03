"""환경 설정 on the server: /api/prefs (backup copy, recent count) and the default font of /api/new.
The settings the browser keeps itself are tested in test_editor_prefs_e2e.py."""

from __future__ import annotations

import os

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_server import body_text, request, sample_doc, server  # noqa: F401  (fixtures)


def test_prefs_default_and_change(server):
    status, value, _ = request(server, "GET", "/api/prefs")
    assert status == 200 and value == {"backup": False, "recent": 8}
    status, value, _ = request(server, "POST", "/api/prefs", {"backup": True})
    assert status == 200 and value == {"backup": True, "recent": 8}
    status, value, _ = request(server, "POST", "/api/prefs", {"recent": 3, "backup": False})
    assert value == {"backup": False, "recent": 3}
    assert request(server, "GET", "/api/prefs")[1] == value


@pytest.mark.parametrize("body", [
    {"backup": "yes"}, {"backup": 1}, {"backup": None}, {"recent": 0}, {"recent": 21}, {"recent": -1}, {"recent": 2.5},
    {"recent": "5"}, {"recent": True}, {"recent": None}, {"unknown": 1}, {"backup": True, "recent": 99}, {"recent": [3]},
])
def test_bad_prefs_are_a_400_and_change_nothing(server, body):
    status, value, _ = request(server, "POST", "/api/prefs", body)
    assert status == 400 and "error" in value
    assert request(server, "GET", "/api/prefs")[1] == {"backup": False, "recent": 8}


def test_prefs_need_a_token_and_a_json_object(server):
    assert request(server, "GET", "/api/prefs", token=False)[0] == 403
    assert request(server, "POST", "/api/prefs", token=False, body={"backup": True})[0] == 403
    status, value, _ = request(server, "POST", "/api/prefs", [1, 2])
    assert status == 400 and "error" in value


def test_recent_list_is_cut_to_the_setting(server, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENDOCS_HWP_CACHE", str(tmp_path / "cache"))
    server.session.store.root = tmp_path / "cache"
    paths = []
    for k in range(5):
        p = tmp_path / f"d{k}.hwpx"
        sample_doc().save(p)
        paths.append(p)
        server.session.store.remember(p)
    assert len(request(server, "GET", "/api/recent")[1]) == 5
    request(server, "POST", "/api/prefs", {"recent": 2})
    names = [r["name"] for r in request(server, "GET", "/api/recent")[1]]
    assert names == ["d4.hwpx", "d3.hwpx"]


def edit_text(model, text):
    item = next((i for p in model["sections"][0]["paragraphs"] for i in p["items"] if "t" in i), None)
    if item is None:
        model["sections"][0]["paragraphs"][0]["items"].append({"t": text, "cs": 0})
    else:
        item["t"] = text
    return model


def open_and_save(server, path, extra=None):
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200
    model = edit_text(doc["model"], "고쳤다")
    return request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model} | (extra or {}))


def test_no_backup_by_default(server, tmp_path):
    path = tmp_path / "a.hwpx"
    sample_doc().save(path)
    assert open_and_save(server, path)[0] == 200
    assert not (tmp_path / "a.hwpx.bak").exists()


def test_backup_copy_holds_the_file_as_it_was(server, tmp_path):
    path = tmp_path / "a.hwpx"
    sample_doc().save(path)
    before = path.read_bytes()
    request(server, "POST", "/api/prefs", {"backup": True})
    status, value, _ = open_and_save(server, path)
    assert status == 200, value
    bak = tmp_path / "a.hwpx.bak"
    assert bak.read_bytes() == before
    assert path.read_bytes() != before
    # the next save replaces the copy with the file as it was just before
    mid = path.read_bytes()
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200
    model = edit_text(doc["model"], "또 고쳤다")
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 200
    assert bak.read_bytes() == mid
    assert not any(p.name.endswith(".bak.bak") for p in tmp_path.iterdir())


def test_backup_is_not_made_for_a_new_file_or_when_off(server, tmp_path):
    request(server, "POST", "/api/prefs", {"backup": True})
    status, doc, _ = request(server, "POST", "/api/new", {})
    target = tmp_path / "fresh.hwpx"
    status, value, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(target)})
    assert status == 200 and target.exists() and not (tmp_path / "fresh.hwpx.bak").exists()
    request(server, "POST", "/api/prefs", {"backup": False})
    assert open_and_save(server, target)[0] == 200
    assert not (tmp_path / "fresh.hwpx.bak").exists()


def test_a_backup_that_cannot_be_written_refuses_the_save(server, tmp_path):
    path = tmp_path / "a.hwpx"
    sample_doc().save(path)
    before = path.read_bytes()
    (tmp_path / "a.hwpx.bak").mkdir()  # a folder where the copy should go
    request(server, "POST", "/api/prefs", {"backup": True})
    status, value, _ = open_and_save(server, path)
    assert status == 400 and "backup" in value["error"]
    assert path.read_bytes() == before


def new_model(server, body):
    status, doc, _ = request(server, "POST", "/api/new", body)
    return status, doc


def test_new_document_takes_the_default_font(server):
    status, doc = new_model(server, {"face": "맑은 고딕", "size": 11.5})
    assert status == 200
    shapes = doc["model"]["charShapes"]
    assert shapes[0]["faces"] == ["맑은 고딕"] * 7 and shapes[0]["size"] == 1150
    assert shapes[1]["faces"][0] == "함초롬돋움"  # page numbers and the like keep theirs
    assert not [i for i in validate_hwpx(server.session.doc(doc["id"]).base) if i.severity == "error"]
    status, plain = new_model(server, {})
    assert plain["model"]["charShapes"][0]["faces"][0] == "함초롬바탕" and plain["model"]["charShapes"][0]["size"] == 1000
    status, only_size = new_model(server, {"size": 12})
    assert only_size["model"]["charShapes"][0]["size"] == 1200 and only_size["model"]["charShapes"][0]["faces"][0] == "함초롬바탕"


def test_new_document_with_the_font_saves_and_reopens(server, tmp_path):
    status, doc = new_model(server, {"face": "나눔고딕", "size": 9})
    model = doc["model"]
    target = tmp_path / "f.hwpx"
    status, value, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(target)})
    assert status == 200
    status, again, _ = request(server, "POST", "/api/open", {"path": str(target)})
    assert again["model"]["charShapes"][0]["faces"][0] == "나눔고딕" and again["model"]["charShapes"][0]["size"] == 900
    # and as HWP 5.0
    hwp = tmp_path / "f.hwp"
    status, value, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(hwp)})
    assert status == 200


@pytest.mark.parametrize("body", [
    {"face": 5}, {"face": "x" * 81}, {"face": " 맑은"}, {"face": "a\nb"}, {"face": "a<b"}, {"face": "a\"b"}, {"face": ["a"]},
    {"size": 0}, {"size": 0.5}, {"size": 201}, {"size": -3}, {"size": "10"}, {"size": True}, {"size": [10]}, {"face": "ok", "size": 1e9},
])
def test_bad_default_font_is_a_400(server, body):
    status, value = new_model(server, body)
    assert status == 400 and "error" in value
    assert len(server.session.docs) == 0  # nothing was opened


def test_empty_face_and_null_are_the_template(server):
    for body in ({"face": ""}, {"face": None}, {"size": None}):
        status, doc = new_model(server, body)
        assert status == 200 and doc["model"]["charShapes"][0]["faces"][0] == "함초롬바탕"


def test_random_bodies_are_never_a_500(server):
    import random

    rng = random.Random(20261203)
    values = [None, True, False, 0, 1, -1, 7, 20, 21, 1e308, 1e-9, "", "x", "맑은 고딕", "\x00", "a" * 500, [], [1], {}, {"a": 1}, 3.5, -0.0]
    for _ in range(300):
        body = {rng.choice(["backup", "recent", "face", "size", "other"]): rng.choice(values) for _ in range(rng.randint(0, 3))}
        for path in ("/api/prefs", "/api/new"):
            status, value, _ = request(server, "POST", path, body)
            assert status in (200, 400), (path, body, status, value)
            if status == 400:
                assert "error" in value
    assert request(server, "GET", "/api/prefs")[0] == 200
