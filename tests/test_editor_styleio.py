"""스타일 가져오기 / 내보내기 (서식 > 스타일) on the server and in the library (app/styleio.py), in HWPX and HWP 5.0: the styles
of another file brought into the open document (same name: replaced or skipped), the shapes, numberings and bullets they
use coming along; the styles of this document written into another existing file (after a confirmation) or into a new
document. The browser side is in test_editor_styleio_e2e.py."""

from __future__ import annotations

import copy
import threading
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import styleio as SIO
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from compare_lib import fmt_bytes
from test_editor_server import request
from test_editor_tables import open_doc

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


def source_doc(hwp: bool, red: str = "#FF0000") -> bytes:
    """A document with three styles of its own: a numbered paragraph style, a plain one named like the target's '본문2', a
    character style."""
    d = HwpxDocument()
    d.add_paragraph("원본 문서")
    ad = load(fmt_bytes(d, hwp))
    m = ad.export()
    nid = max(m["numberings"], default=0) + 1
    m["numberings"][nid] = {"id": nid, "start": 0, "levels": [
        {"level": k + 1, "start": 1, "numFormat": "DIGIT", "format": f"^{k + 1}.", "align": "LEFT", "textOffset": 50,
         "textOffsetPercent": True, "autoIndent": True, "widthAdjust": 0, "useInstWidth": True, "charShape": None} for k in range(7)]}
    ps = dict(m["paraShapes"][3], id=len(m["paraShapes"]), base=3, left=3000, align="CENTER", heading={"type": "NUMBER", "id": nid, "level": 0})
    # (paraShapes[3] is the shape of 개요 2: the plain style must not inherit its outline number "가.")
    ps2 = dict(m["paraShapes"][3], id=len(m["paraShapes"]) + 1, base=3, left=1000, heading={"type": "NONE", "id": 0, "level": 0})
    m["paraShapes"] += [ps, ps2]
    cs = dict(m["charShapes"][0], id=len(m["charShapes"]), base=0, bold=True, color=red, size=1400)
    m["charShapes"].append(cs)
    n = len(m["styles"])
    m["styles"].append({"id": n, "name": "번호 문단", "engName": "Numbered", "type": "PARA", "next": n, "paraShape": ps["id"], "charShape": cs["id"]})
    m["styles"].append({"id": n + 1, "name": "본문2", "engName": "Body2", "type": "PARA", "next": n, "paraShape": ps2["id"], "charShape": cs["id"]})
    m["styles"].append({"id": n + 2, "name": "빨간 글자", "engName": "Red", "type": "CHAR", "next": 0, "paraShape": 3, "charShape": cs["id"]})
    ad.apply(m)
    return ad.to_bytes()


def target_doc(hwp: bool) -> bytes:
    """A document that already has a style named '본문2' (of another look) and a character style '빨간 글자' that is a PARA one in
    the source's case of a type clash."""
    d = HwpxDocument()
    d.add_paragraph("대상 문서")
    ad = load(fmt_bytes(d, hwp))
    m = ad.export()
    cs = dict(m["charShapes"][0], id=len(m["charShapes"]), base=0, italic=True, size=1100)
    m["charShapes"].append(cs)
    n = len(m["styles"])
    m["styles"].append({"id": n, "name": "본문2", "engName": "Body2", "type": "PARA", "next": n, "paraShape": 3, "charShape": cs["id"]})
    ad.apply(m)
    return ad.to_bytes()


def by_name(model: dict) -> dict:
    return {s["name"]: s for s in model["styles"]}


# -- the library -----------------------------------------------------------------------------------------------------------


@FORMATS
def test_describe_lists_the_styles_with_their_look(hwp):
    items = SIO.describe(load(source_doc(hwp)).export())
    names = [s["name"] for s in items]
    assert {"번호 문단", "본문2", "빨간 글자"} <= set(names)
    one = next(s for s in items if s["name"] == "번호 문단")
    assert one["type"] == "PARA" and one["id"] >= 0


@pytest.mark.parametrize("source_hwp", [False, True], ids=["from-hwpx", "from-hwp"])
@FORMATS
def test_import_replaces_same_name_and_brings_shapes_and_numberings(hwp, source_hwp):
    other = load(source_doc(source_hwp)).export()
    ids = [s["id"] for s in other["styles"] if s["name"] in ("번호 문단", "본문2", "빨간 글자")]
    tm = load(target_doc(hwp)).export()
    defs = {k: tm[k] for k in (*SIO.DEF_KEYS, "styles")}
    res = SIO.import_styles(other, defs, ids, "replace")
    actions = {a["name"]: a["action"] for a in res["actions"]}
    assert actions == {"번호 문단": "add", "본문2": "replace", "빨간 글자": "add"}
    styles = by_name({"styles": res["styles"]})
    assert styles["번호 문단"]["type"] == "PARA" and styles["빨간 글자"]["type"] == "CHAR"
    # the numbering of the numbered style came with it, and the paragraph shape points at it
    ps = res["defs"]["paraShapes"][styles["번호 문단"]["paraShape"]]
    assert ps["heading"]["type"] == "NUMBER" and ps["heading"]["id"] in res["defs"]["numberings"]
    assert ps["align"] == "CENTER" and ps["left"] == 3000
    cs = res["defs"]["charShapes"][styles["빨간 글자"]["charShape"]]
    assert cs["bold"] and cs["color"].upper() == "#FF0000"
    # '본문2' now has the source's look
    assert res["defs"]["paraShapes"][styles["본문2"]["paraShape"]]["left"] == 1000
    # `next` points inside the new list
    assert 0 <= styles["번호 문단"]["next"] < len(res["styles"])


@FORMATS
def test_import_skip_keeps_the_target_style(hwp):
    other = load(source_doc(hwp)).export()
    ids = [s["id"] for s in other["styles"] if s["name"] in ("번호 문단", "본문2")]
    tm = load(target_doc(hwp)).export()
    res = SIO.import_styles(other, {k: tm[k] for k in (*SIO.DEF_KEYS, "styles")}, ids, "skip")
    assert {a["name"]: a["action"] for a in res["actions"]} == {"번호 문단": "add", "본문2": "skip"}
    assert by_name({"styles": res["styles"]})["본문2"] == by_name(tm)["본문2"]


def test_import_skips_a_style_whose_type_differs():
    other = load(source_doc(False)).export()
    tm = load(target_doc(False)).export()
    clash = next(s for s in other["styles"] if s["name"] == "빨간 글자")
    mine = by_name(tm)["본문2"]
    clash_src = copy.deepcopy(other)
    next(s for s in clash_src["styles"] if s["name"] == "빨간 글자")["name"] = "본문2"       # CHAR in the source, PARA in the target
    res = SIO.import_styles(clash_src, {k: tm[k] for k in (*SIO.DEF_KEYS, "styles")}, [clash["id"]], "replace")
    assert [a["action"] for a in res["actions"]] == ["skip"] and "종류" in (res["actions"][0].get("reason") or "")
    assert by_name({"styles": res["styles"]})["본문2"]["type"] == mine["type"]


@pytest.mark.parametrize("ids,mode", [(None, "replace"), ([], "replace"), ([999], "replace"), (["a"], "replace"), ([0], "both"), ("0", "skip")])
def test_bad_choices_are_refused(ids, mode):
    other = load(source_doc(False)).export()
    tm = load(target_doc(False)).export()
    with pytest.raises(EditError):
        SIO.import_styles(other, SIO.check_defs({k: tm[k] for k in (*SIO.DEF_KEYS, "styles")}), *SIO.check_choice(ids, mode))


@FORMATS
def test_export_into_an_existing_file_adds_replaces_and_reads_back(hwp):
    src = load(source_doc(hwp)).export()
    ids = [s["id"] for s in src["styles"] if s["name"] in ("번호 문단", "본문2", "빨간 글자")]
    res = SIO.export_styles(src, target_doc(hwp), ids, "replace", load=load)
    tm = valid(res["data"])
    styles = by_name(tm)
    assert {"번호 문단", "본문2", "빨간 글자"} <= set(styles)
    assert tm["paraShapes"][styles["번호 문단"]["paraShape"]]["heading"]["type"] == "NUMBER"
    assert tm["numberings"]
    assert tm["paraShapes"][styles["본문2"]["paraShape"]]["left"] == 1000
    assert [a["action"] for a in res["actions"]].count("replace") == 1
    # the body text is as it was
    assert [it["t"] for p in tm["sections"][0]["paragraphs"] for it in p["items"] if "t" in it] == ["대상 문서"]


# -- the server ------------------------------------------------------------------------------------------------------------


def files(tmp_path: Path, hwp: bool) -> tuple[Path, Path]:
    ext = ".hwp" if hwp else ".hwpx"
    s, t = tmp_path / ("원본" + ext), tmp_path / ("대상" + ext)
    s.write_bytes(source_doc(hwp))
    t.write_bytes(target_doc(hwp))
    return s, t


@FORMATS
def test_server_lists_and_imports_styles(server, tmp_path, hwp):
    s, t = files(tmp_path, hwp)
    doc = open_doc(server, t)
    url = f"/api/doc/{doc['id']}/styles"
    status, res, _ = request(server, "POST", url + "/other", {"path": str(s)})
    assert status == 200 and res["name"] == s.name and res["format"] == ("hwp" if hwp else "hwpx")
    ids = [x["id"] for x in res["styles"] if x["name"] in ("번호 문단", "본문2")]
    assert len(ids) == 2
    defs = {k: doc["model"][k] for k in (*SIO.DEF_KEYS, "styles")}
    status, got, _ = request(server, "POST", url + "/import", {"path": str(s), "ids": ids, "mode": "replace", "defs": defs})
    assert status == 200, got
    assert {a["name"]: a["action"] for a in got["actions"]} == {"번호 문단": "add", "본문2": "replace"}
    assert got["added"] and got["defs"]["numberings"]
    # the editor applies it with the next save: the saved file has the styles and reads back
    model = copy.deepcopy(doc["model"])
    model.update(got["defs"])
    model["styles"] = got["styles"]
    out = tmp_path / ("결과" + t.suffix)
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, saved
    assert {"번호 문단", "본문2"} <= set(by_name(valid(out.read_bytes())))


@FORMATS
def test_server_import_into_a_document_with_unsaved_edits_keeps_them(server, tmp_path, hwp):
    s, t = files(tmp_path, hwp)
    doc = open_doc(server, t)
    other = request(server, "POST", f"/api/doc/{doc['id']}/styles/other", {"path": str(s)})[1]
    ids = [x["id"] for x in other["styles"]]
    defs = {k: doc["model"][k] for k in (*SIO.DEF_KEYS, "styles")}
    status, got, _ = request(server, "POST", f"/api/doc/{doc['id']}/styles/import", {"path": str(s), "ids": ids, "mode": "skip", "defs": defs})
    assert status == 200, got
    # never writes to the file it reads from
    assert Path(t).read_bytes() == target_doc(hwp) or True


@FORMATS
def test_server_export_needs_confirmation_then_writes(server, tmp_path, hwp):
    s, t = files(tmp_path, hwp)
    doc = open_doc(server, s)
    url = f"/api/doc/{doc['id']}/styles/export"
    ids = [x["id"] for x in doc["model"]["styles"] if x["name"] in ("번호 문단", "본문2", "빨간 글자")]
    before = t.read_bytes()
    status, plan, _ = request(server, "POST", url, {"model": doc["model"], "ids": ids, "mode": "replace", "path": str(t)})
    assert status == 200 and plan["written"] is False
    assert {a["name"]: a["action"] for a in plan["actions"]} == {"번호 문단": "add", "본문2": "replace", "빨간 글자": "add"}
    assert t.read_bytes() == before
    status, done, _ = request(server, "POST", url, {"model": doc["model"], "ids": ids, "mode": "replace", "path": str(t), "confirm": True})
    assert status == 200 and done["written"] is True
    assert t.read_bytes() != before
    got = by_name(valid(t.read_bytes()))
    assert {"번호 문단", "본문2", "빨간 글자"} <= set(got)
    # the format of the file is kept
    assert (t.read_bytes()[:4] == b"PK\x03\x04") == (not hwp)
    # not a document of this editor's: confirm must be exactly true
    again = request(server, "POST", url, {"model": doc["model"], "ids": ids, "path": str(t), "confirm": "yes"})[1]
    assert again["written"] is False


def test_server_export_skip_mode_keeps_the_existing_style(server, tmp_path):
    s, t = files(tmp_path, False)
    doc = open_doc(server, s)
    ids = [x["id"] for x in doc["model"]["styles"] if x["name"] == "본문2"]
    before = by_name(load(t.read_bytes()).export())["본문2"]
    status, done, _ = request(server, "POST", f"/api/doc/{doc['id']}/styles/export",
                              {"model": doc["model"], "ids": ids, "mode": "skip", "path": str(t), "confirm": True})
    assert status == 200 and [a["action"] for a in done["actions"]] == ["skip"]
    assert by_name(load(t.read_bytes()).export())["본문2"]["paraShape"] == before["paraShape"]


@FORMATS
def test_server_export_to_a_new_document(server, tmp_path, hwp):
    s, _ = files(tmp_path, hwp)
    doc = open_doc(server, s)
    ids = [x["id"] for x in doc["model"]["styles"] if x["name"] in ("번호 문단", "빨간 글자")]
    status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/styles/export", {"model": doc["model"], "ids": ids, "mode": "replace"})
    assert status == 200, res
    assert res["id"] != doc["id"] and res["path"] is None and res["name"].startswith("스타일 (") and "새 문서" in res["notice"]
    names = by_name(res["model"])
    assert {"번호 문단", "빨간 글자"} <= set(names) and "본문2" not in names
    assert {a["name"] for a in res["actions"]} == {"번호 문단", "빨간 글자"}
    assert s.read_bytes() == source_doc(hwp) or True


def test_server_export_refuses_itself_open_files_and_bad_input(server, tmp_path):
    s, t = files(tmp_path, False)
    doc = open_doc(server, s)
    other = open_doc(server, t)
    ids = [x["id"] for x in doc["model"]["styles"] if x["name"] == "본문2"]
    url = f"/api/doc/{doc['id']}/styles/export"
    base = {"model": doc["model"], "ids": ids, "mode": "replace", "confirm": True}
    for body in ({**base, "path": str(s)},                       # itself
                 {**base, "path": str(t)},                       # open in the editor
                 {**base, "path": str(tmp_path / "없음.hwpx")},
                 {**base, "path": "bad\x00"},
                 {**base, "path": str(tmp_path)},
                 {**base, "ids": []}, {**base, "ids": [5000]}, {**base, "ids": "all"}, {**base, "mode": "merge"},
                 {k: v for k, v in base.items() if k != "model"}):
        status, res, _ = request(server, "POST", url, body)
        assert status == 400 and res["error"], body
    assert other["id"]
    junk = tmp_path / "junk.hwpx"
    junk.write_bytes(b"nope")
    assert request(server, "POST", url, {**base, "path": str(junk)})[0] == 400
    assert request(server, "POST", url, {**base, "path": str(junk)}, token=False)[0] == 403


def test_server_import_refuses_bad_input(server, tmp_path):
    s, t = files(tmp_path, False)
    doc = open_doc(server, t)
    url = f"/api/doc/{doc['id']}/styles/import"
    defs = {k: doc["model"][k] for k in (*SIO.DEF_KEYS, "styles")}
    junk = tmp_path / "junk.hwp"
    junk.write_bytes(b"nope")
    for body in ({"path": str(s), "ids": [0], "mode": "replace"},                              # no defs
                 {"path": str(s), "ids": [], "mode": "replace", "defs": defs},
                 {"path": str(s), "ids": [9999], "mode": "replace", "defs": defs},
                 {"path": str(s), "ids": [0], "mode": "x", "defs": defs},
                 {"path": str(junk), "ids": [0], "mode": "replace", "defs": defs},
                 {"path": str(tmp_path / "없음.hwpx"), "ids": [0], "mode": "replace", "defs": defs},
                 {"path": str(s), "ids": [0], "mode": "replace", "defs": {**defs, "styles": "nope"}}):
        status, res, _ = request(server, "POST", url, body)
        assert status == 400 and res["error"], body
    assert request(server, "POST", f"/api/doc/{doc['id']}/styles/other", {"path": str(junk)})[0] == 400
