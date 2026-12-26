"""문서마당 (server side, both formats): the built-in templates (app/templates.py) open, edit, save and validate as HWPX and
HWP 5.0 and convert; the user's own templates (a per-user folder, ids and never paths); bad requests are a 400."""

from __future__ import annotations

import copy
import json
import os
import stat
import threading

import pytest

from opendocs_hwp.app import templates as T
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import para


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
IDS = [t[0] for t in T.TEMPLATES]
EACH = pytest.mark.parametrize("tid", IDS)


def check(data: bytes) -> dict:
    hwp = data[:4] != b"PK\x03\x04"
    assert [str(i) for i in (validate_hwp(data) if hwp else validate_hwpx(data))] == []
    return load(data).export()


def texts(model: dict) -> list[str]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            out.append("".join(i.get("t", "") for i in p["items"]))
            for it in p["items"]:
                for lst in it.get("lists") or ():
                    walk(lst["paragraphs"])

    for sec in model["sections"]:
        walk(sec["paragraphs"])
    return out


def fields(model: dict) -> list[dict]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "fieldBegin":
                    out.append(it)
                for lst in it.get("lists") or ():
                    walk(lst["paragraphs"])

    for sec in model["sections"]:
        walk(sec["paragraphs"])
    return out


# -- the built-in templates -----------------------------------------------------------------------------------------


def test_about_a_dozen_templates_in_categories():
    assert len(T.TEMPLATES) >= 12
    assert len(set(IDS)) == len(IDS)
    assert len(T.CATEGORIES) >= 4
    for tid, cat, name, desc, _ in T.TEMPLATES:
        assert cat in T.CATEGORIES and name and desc


@EACH
@FORMATS
def test_every_template_is_valid_and_has_click_here_blanks(tid, fmt):
    data = T.build(tid, fmt)
    assert data[:4] == (b"PK\x03\x04" if fmt == "hwpx" else b"\xd0\xcf\x11\xe0")
    model = check(data)
    blanks = fields(model)
    assert blanks and all(f["fieldType"] == "CLICK_HERE" and f["guide"] and f["dirty"] is False for f in blanks)
    # the guide text is what the field shows
    assert any(b["guide"] in "|".join(texts(model)) for b in blanks)
    assert "⟦" not in "|".join(texts(model))


@EACH
def test_the_two_formats_hold_the_same_text(tid):
    assert texts(check(T.build(tid, "hwpx"))) == texts(check(T.build(tid, "hwp")))


def test_templates_use_tables_footers_and_page_borders():
    kinds: dict[str, set] = {}
    for tid in IDS:
        model = check(T.build(tid, "hwpx"))
        found = kinds.setdefault(tid, set())
        for sec in model["sections"]:
            bf = {int(k): v for k, v in model["borderFills"].items()}[sec["pageBorder"]["BOTH"]["borderFill"]]
            if bf["sides"]["left"]["type"] != "NONE":
                found.add("border")
            for p in sec["paragraphs"]:
                for it in p["items"]:
                    if it.get("kind") in ("table", "pageNum", "footer", "header"):
                        found.add(it["kind"])
    assert sum("table" in v for v in kinds.values()) >= 10
    assert sum("border" in v for v in kinds.values()) >= 3
    assert sum("pageNum" in v for v in kinds.values()) >= 3
    assert any("header" in v for v in kinds.values())


def test_the_weekly_plan_is_landscape_and_the_report_has_two_sections():
    assert check(T.build("weekly", "hwpx"))["sections"][0]["page"]["landscape"] is True
    assert len(check(T.build("report", "hwp"))["sections"]) == 2


@EACH
@FORMATS
def test_open_edit_save_and_reopen_in_both_formats(server, tmp_path, tid, fmt):
    status, doc, _ = request(server, "POST", "/api/new", {"template": tid, "format": fmt})
    assert status == 200, doc
    assert doc["format"] == fmt and doc["saveFormat"] == fmt and doc["path"] is None
    assert doc["name"].endswith("." + fmt) and "누름틀" in doc["notice"]
    model = copy.deepcopy(doc["model"])
    model["sections"][-1]["paragraphs"].append(para("편집한 문단입니다", "edited"))
    for target, ext in ((fmt, fmt), ("hwpx" if fmt == "hwp" else "hwp", "x")):
        path = tmp_path / f"{tid}_{target}.{target}"
        status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(path)})
        assert status == 200, saved
        back = check(path.read_bytes())
        assert texts(back)[-1] == "편집한 문단입니다"
        assert len(fields(back)) == len(fields(doc["model"]))
        model = None if model is None else model
        # after the first save the editor holds the keys the server gave
        status, again, _ = request(server, "GET", f"/api/doc/{doc['id']}")
        model = copy.deepcopy(again["model"])
    # an unchanged save of a fresh copy writes the same document
    status, doc2, _ = request(server, "POST", "/api/new", {"template": tid, "format": fmt})
    path = tmp_path / f"same.{fmt}"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc2['id']}/save", {"model": doc2["model"], "path": str(path)})
    assert status == 200
    assert texts(check(path.read_bytes())) == texts(check(T.build(tid, fmt)))


def test_filling_in_a_blank_makes_it_a_dirty_field(server, tmp_path):
    status, doc, _ = request(server, "POST", "/api/new", {"template": "letter"})
    model = copy.deepcopy(doc["model"])
    begin = next(i for p in model["sections"][0]["paragraphs"] for i in p["items"] if i.get("kind") == "fieldBegin")
    begin["dirty"] = True
    path = tmp_path / "x.hwpx"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(path)})
    assert status == 200, saved
    assert fields(check(path.read_bytes()))[0]["dirty"] is True


def test_gallery_listing_and_thumbnail_model(server):
    status, gallery, _ = request(server, "GET", "/api/templates")
    assert status == 200 and [t["id"] for t in gallery["builtin"]] == IDS and gallery["categories"] == T.CATEGORIES
    assert gallery["user"] == []
    status, res, _ = request(server, "POST", "/api/templates/model", {"template": "quote"})
    assert status == 200 and res["name"] == "견적서" and res["model"]["format"] == "hwpx"
    status, res, _ = request(server, "POST", "/api/templates/model", {"template": "quote", "format": "hwp"})
    assert res["model"]["format"] == "hwp"
    assert request(server, "GET", "/api/docs")[1] == []  # no document was opened for a thumbnail


def test_a_blank_new_document_is_unchanged(server):
    status, doc, _ = request(server, "POST", "/api/new", {})
    assert status == 200 and doc["name"] == "새 문서" and doc["format"] == "hwpx" and "notice" not in doc
    status, doc, _ = request(server, "POST", "/api/new")
    assert status == 200 and doc["name"] == "새 문서"


# -- the user's templates -------------------------------------------------------------------------------------------


def open_template(server, tid="notice"):
    status, doc, _ = request(server, "POST", "/api/new", {"template": tid})
    assert status == 200, doc
    return doc


def store(server, doc, name, **extra):
    return request(server, "POST", f"/api/doc/{doc['id']}/template", {"model": doc["model"], "name": name, **extra})


@FORMATS
def test_save_list_open_and_delete_a_user_template(server, tmp_path, fmt):
    doc = open_template(server, "minutes")
    if fmt == "hwp":
        status, doc, _ = request(server, "POST", "/api/new", {"template": "minutes", "format": "hwp"})
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"].append(para("내 틀의 문단", "mine"))
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/template", {"model": model, "name": "우리 팀 회의록"})
    assert status == 200, saved
    assert saved["name"] == "우리 팀 회의록" and saved["format"] == fmt and len(saved["id"]) == 16
    root = T.user_root()
    assert sorted(p.suffix for p in root.iterdir()) == sorted([".json", "." + fmt])
    if os.name != "nt":  # (Windows has no modes: the user's own folder keeps others out)
        assert stat.S_IMODE(root.stat().st_mode) == 0o700
        assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in root.iterdir())
    # the open document is untouched
    assert request(server, "GET", f"/api/doc/{doc['id']}")[1]["path"] is None
    status, gallery, _ = request(server, "GET", "/api/templates")
    assert [(u["id"], u["name"], u["format"]) for u in gallery["user"]] == [(saved["id"], "우리 팀 회의록", fmt)]
    status, new, _ = request(server, "POST", "/api/new", {"user": saved["id"]})
    assert status == 200 and new["format"] == fmt and new["path"] is None and new["name"] == f"우리 팀 회의록.{fmt}"
    assert texts(new["model"])[-1] == "내 틀의 문단"
    status, thumb, _ = request(server, "POST", "/api/templates/model", {"user": saved["id"]})
    assert status == 200 and thumb["name"] == "우리 팀 회의록"
    # it saves in both formats
    for target in ("hwpx", "hwp"):
        out = tmp_path / f"from_user.{target}"
        status, res, _ = request(server, "POST", f"/api/doc/{new['id']}/save", {"model": new["model"], "path": str(out)})
        assert status == 200, res
        assert texts(check(out.read_bytes()))[-1] == "내 틀의 문단"
    status, res, _ = request(server, "POST", "/api/templates/delete", {"user": saved["id"]})
    assert status == 200 and res["deleted"] is True
    assert list(root.iterdir()) == []
    assert request(server, "GET", "/api/templates")[1]["user"] == []
    assert request(server, "POST", "/api/new", {"user": saved["id"]})[0] == 400
    assert request(server, "POST", "/api/templates/delete", {"user": saved["id"]})[1]["deleted"] is False


def test_same_name_needs_replace_and_replaces(server):
    doc = open_template(server)
    first = store(server, doc, "공지")[1]
    status, err, _ = store(server, doc, "공지")
    assert status == 400 and "같은 이름" in err["error"]
    status, second, _ = store(server, doc, "공지", replace=True)
    assert status == 200 and second["id"] != first["id"]
    assert [u["name"] for u in request(server, "GET", "/api/templates")[1]["user"]] == ["공지"]
    assert len(list(T.user_root().iterdir())) == 2


def test_the_count_of_user_templates_is_limited(server, monkeypatch):
    monkeypatch.setattr(T, "MAX_TEMPLATES", 3)
    doc = open_template(server)
    for k in range(3):
        assert store(server, doc, f"틀 {k}")[0] == 200
    status, err, _ = store(server, doc, "틀 넘침")
    assert status == 400 and "3개" in err["error"]


def test_names_are_labels_never_paths(server):
    doc = open_template(server)
    for name in ("../../evil", "/etc/passwd", "a/b", "..", "con:x"):
        status, saved, _ = store(server, doc, name)
        assert status == 200, (name, saved)
    root = T.user_root()
    names = sorted(p.name for p in root.iterdir())
    assert all(len(p.split(".")[0]) == 16 for p in names)  # only <16 hex>.<ext> files, all in the folder
    assert len(names) == 10
    assert not (root.parent / "evil").exists() and not (root.parent.parent / "evil.hwpx").exists()
    assert sorted(u["name"] for u in request(server, "GET", "/api/templates")[1]["user"]) == sorted(["../../evil", "/etc/passwd", "a/b", "..", "con:x"])


def test_the_folder_is_the_one_named_by_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENDOCS_HWP_TEMPLATES", str(tmp_path / "mine"))
    assert T.user_root() == tmp_path / "mine"
    monkeypatch.delenv("OPENDOCS_HWP_TEMPLATES")
    assert T.user_root().parts[-2:] == (".opendocs-hwp", "templates")


BAD_IDS = ["../x", "/etc/passwd", "0" * 15, "0" * 17, "ZZZZZZZZZZZZZZZZ", "0123456789abcdeg", "", " " * 16, "0123456789abcdef/../..",
           "0123456789ABCDEF", 5, ["0123456789abcdef"], {"a": 1}, True]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_bad_user_template_ids_are_a_400(server, bad):
    for path, body in (("/api/new", {"user": bad}), ("/api/templates/model", {"user": bad}), ("/api/templates/delete", {"user": bad})):
        status, err, _ = request(server, "POST", path, body)
        assert status == 400 and "error" in err, (path, bad, status, err)


def test_a_missing_but_wellformed_id_is_a_400(server):
    assert request(server, "POST", "/api/new", {"user": "0123456789abcdef"})[0] == 400
    assert request(server, "POST", "/api/templates/delete", {"user": "0123456789abcdef"})[0] == 200


@pytest.mark.parametrize("body", [
    {"template": "nope"}, {"template": 5}, {"template": ["official"]}, {"template": "official", "format": "pdf"},
    {"template": "official", "format": 3}, {"template": "official", "user": "0123456789abcdef"}, {"template": "../official"},
    {"template": "official", "format": None}, {"template": {"a": 1}}, {"template": True}, {"template": ""}])
def test_bad_new_requests_are_a_400(server, body):
    for path in ("/api/new", "/api/templates/model"):
        status, err, _ = request(server, "POST", path, body)
        assert status == 400 and "error" in err, (path, body, status, err)


@pytest.mark.parametrize("name", [None, 5, [], {}, "", " ", " x", "x ", "a\nb", "a\x00b", "x" * 61, "‮x", "tab\there", True])
def test_bad_template_names_are_a_400(server, name):
    doc = open_template(server)
    status, err, _ = store(server, doc, name)
    assert status == 400 and "error" in err, (name, status, err)
    assert list(T.user_root().iterdir()) == [] if T.user_root().exists() else True


@pytest.mark.parametrize("body", [{}, {"name": "x"}, {"model": 5, "name": "x"}, {"model": [], "name": "x"}, {"model": None, "name": "x"},
                                  {"model": {"format": "hwpx"}, "name": "x"}, {"model": {"sections": 5}, "name": "x"},
                                  {"model": {"charShapes": [], "sections": []}, "name": "x"}])
def test_bad_save_template_requests_are_a_400(server, body):
    doc = open_template(server)
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/template", body)
    assert status == 400, (body, status, err)
    assert request(server, "GET", f"/api/doc/{doc['id']}")[0] == 200  # the document is still there and usable
    assert request(server, "GET", "/api/templates")[1]["user"] == []


def test_a_broken_stored_template_is_skipped_or_refused(server):
    doc = open_template(server)
    saved = store(server, doc, "깨질 틀")[1]
    root = T.user_root()
    (root / f"{saved['id']}.hwpx").write_bytes(b"not a document")
    (root / "ffffffffffffffff.json").write_text("{not json")
    (root / "eeeeeeeeeeeeeeee.json").write_text(json.dumps({"name": "x", "format": "hwpx"}))  # no file
    (root / "notanid.json").write_text(json.dumps({"name": "x", "format": "hwpx"}))
    assert [u["id"] for u in request(server, "GET", "/api/templates")[1]["user"]] == [saved["id"]]
    for path in ("/api/new", "/api/templates/model"):
        status, err, _ = request(server, "POST", path, {"user": saved["id"]})
        assert status == 400 and "error" in err
    assert request(server, "POST", "/api/templates/delete", {"user": saved["id"]})[0] == 200


def test_a_user_template_cannot_be_stored_from_a_distribution_document(server, tmp_path):
    from opendocs_hwp import HwpxDocument

    d = HwpxDocument()
    d.add_paragraph("배포")
    path = tmp_path / "dist.hwp"
    d.save_distribution(path, no_print=True)
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200
    status, err, _ = store(server, doc, "배포용")
    assert status == 400
    assert os.listdir(T.user_root()) == [] if T.user_root().exists() else True
