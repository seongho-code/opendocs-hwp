"""The browser editor's local server (``opendocs-hwp edit``): access checks,
opening, saving edited models and the folder listing.

Documents are made with HwpxDocument (and converted to HWP 5.0); the browser
itself is exercised in test_editor_e2e.py.
"""

from __future__ import annotations

import copy
import http.client
import json
import threading

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.records import HwpError
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx


@pytest.fixture()
def server():
    srv = EditorServer(0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, body=None, *, token=True, host=None):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        headers["X-OpenDocs-Token"] = srv.session.token if token is True else token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    kind = resp.getheader("Content-Type") or ""
    value = json.loads(raw) if kind.startswith("application/json") else raw
    return resp.status, value, resp


def sample_doc() -> HwpxDocument:
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단", bold=True)
    doc.add_paragraph("둘째 문단")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    doc.add_paragraph("끝")
    return doc


def body_text(model) -> list[str]:
    return ["".join(i.get("t", "") for i in p["items"]) for p in model["sections"][0]["paragraphs"]]


def find_table(model) -> dict:
    for p in model["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if it.get("kind") == "table":
                return it
    raise AssertionError("no table")


def set_text(paragraph: dict, text: str) -> None:
    cs = next((i["cs"] for i in paragraph["items"] if "t" in i), 0)
    controls = [i for i in paragraph["items"] if "c" in i]
    paragraph["items"] = controls + [{"t": text, "cs": cs}]


# -- access -------------------------------------------------------------------


def test_api_needs_the_session_token(server):
    assert request(server, "POST", "/api/new", {}, token=False)[0] == 403
    assert request(server, "POST", "/api/new", {}, token="0" * 32)[0] == 403
    status, value, _ = request(server, "POST", "/api/new", {})
    assert status == 200 and value["model"]["sections"]


def test_other_host_names_are_refused(server):
    # a page on another site that rebinds its DNS name to 127.0.0.1 sends its own Host header
    status, _, _ = request(server, "GET", "/", host=f"evil.example:{server.server_address[1]}")
    assert status == 403
    status, _, _ = request(server, "POST", "/api/new", {}, host="evil.example")
    assert status == 403


def test_static_files_and_csp(server):
    status, page, resp = request(server, "GET", "/", token=False)
    assert status == 200 and b"js/app.js" in page
    assert "default-src 'self'" in resp.getheader("Content-Security-Policy")
    status, _, resp = request(server, "GET", "/js/editor.js", token=False)
    assert status == 200 and resp.getheader("Content-Type").startswith("text/javascript")
    for path in ("/../server.py", "/%2e%2e/server.py", "/js/../../server.py", "/nope.js"):
        assert request(server, "GET", path, token=False)[0] == 404, path


def test_keep_alive_connections_stay_in_step(server):
    # every body is read, even where the route ignores it, so the next request
    # on the same connection is parsed from its first byte
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": f"127.0.0.1:{port}", "X-OpenDocs-Token": server.session.token,
               "Content-Type": "application/json"}
    for _ in range(3):
        conn.request("POST", "/api/new", body=b'{"ignored": true}', headers=headers)
        resp = conn.getresponse()
        assert resp.status == 200
        resp.read()
        conn.request("GET", "/js/app.js", headers=headers)
        resp = conn.getresponse()
        assert resp.status == 200 and b"Editor" in resp.read()
    # a refused request closes its connection instead of reading the body
    conn.request("POST", "/api/new", body=b"{}", headers=dict(headers, **{"X-OpenDocs-Token": "x"}))
    resp = conn.getresponse()
    assert resp.status == 403 and resp.getheader("Connection") == "close"
    conn.close()


def test_url_carries_the_token():
    srv = EditorServer(0)
    try:
        assert srv.url.startswith("http://127.0.0.1:")
        assert f"t={srv.session.token}" in srv.url
    finally:
        srv.server_close()


# -- HWPX ---------------------------------------------------------------------


def test_open_edit_and_save_hwpx(server, tmp_path):
    path = tmp_path / "문서.hwpx"
    sample_doc().save(path)
    original = path.read_bytes()

    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    assert doc["format"] == "hwpx" and doc["name"] == "문서.hwpx"
    model = doc["model"]
    assert body_text(model)[:2] == ["첫 문단", "둘째 문단"]

    # opening the same file again gives the same document
    assert request(server, "POST", "/api/open", {"path": str(path)})[1]["id"] == doc["id"]

    # saving the unchanged model leaves the file as it was
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200, saved
    assert path.read_bytes() == original

    edited = copy.deepcopy(model)
    paras = edited["sections"][0]["paragraphs"]
    set_text(paras[1], "둘째 문단 (고침)")
    new_para = {"tmp": "n1", "ps": paras[1]["ps"], "st": paras[1]["st"], "items": [{"t": "새 문단", "cs": 0}]}
    paras.insert(2, new_para)
    table = find_table(edited)
    set_text(table["lists"][3]["paragraphs"][0], "라라")
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": edited})
    assert status == 200, saved
    assert set(saved["created"]) == {"n1"}

    assert validate_hwpx(path.read_bytes()) == []
    text = HwpxFile.open(path).text
    assert "둘째 문단 (고침)" in text and "새 문단" in text and "라라" in text

    # the new paragraph is now known by its key: a second save edits it in place
    again = copy.deepcopy(edited)
    paras = again["sections"][0]["paragraphs"]
    paras[2] = {k: v for k, v in paras[2].items() if k != "tmp"} | {"key": saved["created"]["n1"]}
    set_text(paras[2], "새 문단 두 번째")
    status, saved2, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": again})
    assert status == 200 and saved2["created"] == {}
    text = HwpxFile.open(path).text
    assert "새 문단 두 번째" in text and text.count("새 문단") == 1


def test_save_as_hwp_converts(server, tmp_path):
    src = tmp_path / "a.hwpx"
    sample_doc().save(src)
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(src)})
    model = copy.deepcopy(doc["model"])
    set_text(model["sections"][0]["paragraphs"][0], "한글 문서로")
    out = tmp_path / "a.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, saved
    assert saved["saveFormat"] == "hwp" and saved["name"] == "a.hwp"
    assert validate_hwp(out.read_bytes()) == []
    assert "한글 문서로" in HwpFile.open(out).text


def test_new_document_needs_a_path_then_saves(server, tmp_path):
    _, doc, _ = request(server, "POST", "/api/new", {})
    assert doc["path"] is None and doc["saveFormat"] == "hwpx"
    model = copy.deepcopy(doc["model"])
    set_text(model["sections"][0]["paragraphs"][0], "새 문서 내용")
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400 and "error" in err
    out = tmp_path / "new.hwpx"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, saved
    assert "새 문서 내용" in HwpxFile.open(out).text


def test_bad_models_do_not_touch_the_file(server, tmp_path):
    path = tmp_path / "b.hwpx"
    sample_doc().save(path)
    original = path.read_bytes()
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["key"] = "x999"
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400 and "x999" in err["error"]
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["items"] = [{"t": "글자 모양 없음", "cs": 99999}]
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400
    assert path.read_bytes() == original
    # and the document still saves normally afterwards
    model = copy.deepcopy(doc["model"])
    set_text(model["sections"][0]["paragraphs"][0], "정상")
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 200
    assert "정상" in HwpxFile.open(path).text


# -- HWP 5.0 ------------------------------------------------------------------


def test_open_edit_and_save_hwp(server, tmp_path):
    path = tmp_path / "문서.hwp"
    path.write_bytes(sample_doc().to_hwp_bytes())
    original = path.read_bytes()
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert doc["format"] == "hwp" and doc["saveFormat"] == "hwp"
    model = doc["model"]
    assert body_text(model)[:2] == ["첫 문단", "둘째 문단"]

    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 200
    assert path.read_bytes() == original

    edited = copy.deepcopy(model)
    paras = edited["sections"][0]["paragraphs"]
    set_text(paras[0], "첫 문단 — 고침")
    paras.insert(1, {"tmp": "a", "ps": paras[1]["ps"], "st": paras[1]["st"], "items": [{"t": "끼운 문단", "cs": 0}]})
    set_text(find_table(edited)["lists"][0]["paragraphs"][0], "가나다")
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": edited})
    assert status == 200, saved
    assert set(saved["created"]) == {"a"}
    assert validate_hwp(path.read_bytes()) == []
    text = HwpFile.open(path).text
    assert "첫 문단 — 고침" in text and "끼운 문단" in text and "가나다" in text

    # reopening in a fresh adapter shows the same paragraphs
    reread = load(path.read_bytes()).export()
    assert body_text(reread)[:3] == ["첫 문단 — 고침", "끼운 문단", "둘째 문단"]


def test_hwp_saved_as_hwpx(server, tmp_path):
    path = tmp_path / "c.hwp"
    path.write_bytes(sample_doc().to_hwp_bytes())
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    model = copy.deepcopy(doc["model"])
    set_text(model["sections"][0]["paragraphs"][0], "HWPX로 저장")
    out = tmp_path / "c.hwpx"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, saved
    assert saved["saveFormat"] == "hwpx" and saved["name"] == "c.hwpx"
    assert validate_hwpx(out.read_bytes()) == []
    text = HwpxFile.open(out).text
    assert "HWPX로 저장" in text and "둘째 문단" in text
    # the original HWP file is untouched, and a second save keeps writing HWPX
    assert HwpFile.open(path).text.startswith("첫 문단")
    set_text(model["sections"][0]["paragraphs"][1], "두 번째 저장")
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200, saved
    assert "두 번째 저장" in HwpxFile.open(out).text
    # reopening the HWPX shows what the HWP showed
    reread = load(out.read_bytes()).export()
    assert body_text(reread)[:2] == ["HWPX로 저장", "두 번째 저장"]


def test_hwp_that_cannot_be_converted_is_not_written(server, tmp_path, monkeypatch):
    from opendocs_hwp.app import server as server_module

    def refuse(data):
        raise HwpError("nothing to convert")

    monkeypatch.setattr(server_module, "hwp_to_hwpx_ex", refuse)
    path = tmp_path / "d.hwp"
    path.write_bytes(sample_doc().to_hwp_bytes())
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    out = tmp_path / "d.hwpx"
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(out)})
    assert status == 400 and "nothing to convert" in err["error"]
    assert not out.exists()


# -- files --------------------------------------------------------------------


def test_folder_listing(server, tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "b.hwpx").write_bytes(HwpxDocument().to_bytes())
    (tmp_path / "A.hwp").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / ".hidden.hwp").write_bytes(b"x")
    status, listing, _ = request(server, "POST", "/api/fs", {"path": str(tmp_path)})
    assert status == 200
    assert [e["name"] for e in listing["entries"]] == ["sub", "A.hwp", "b.hwpx"]
    assert listing["entries"][0]["dir"] and listing["entries"][1]["size"] == 1
    assert listing["path"] == str(tmp_path.resolve())


def test_open_errors(server, tmp_path):
    status, err, _ = request(server, "POST", "/api/open", {"path": str(tmp_path / "missing.hwp")})
    assert status == 400 and "no such file" in err["error"]
    junk = tmp_path / "junk.hwp"
    junk.write_bytes(b"not a document")
    status, err, _ = request(server, "POST", "/api/open", {"path": str(junk)})
    assert status == 400
    assert request(server, "GET", "/api/doc/d999")[0] == 404


# -- formatting: shapes made in the editor -----------------------------------


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_new_shapes_are_added_on_save(server, tmp_path, hwp):
    path = tmp_path / ("f.hwp" if hwp else "f.hwpx")
    if hwp:
        path.write_bytes(sample_doc().to_hwp_bytes())
    else:
        sample_doc().save(path)
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    model = copy.deepcopy(doc["model"])
    cs, ps = model["charShapes"], model["paraShapes"]
    p = model["sections"][0]["paragraphs"][1]
    base = next(i["cs"] for i in p["items"] if "t" in i)
    n, m = len(cs), len(ps)
    cs.append(dict(cs[base], id=n, base=base, bold=True, size=1500, faces=["새 글꼴"] * 7, color="#0000FF"))
    cs.append(dict(cs[n], id=n + 1, base=n, underline="BOTTOM", shade="#00FF00"))
    ps.append(dict(ps[p["ps"]], id=m, base=p["ps"], align="RIGHT", lineType="FIXED", lineValue=2000, left=1000))
    p["items"] = [{"t": "굵게", "cs": n}, {"t": " 밑줄", "cs": n + 1}]
    p["ps"] = m
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200, saved
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    back = load(data).export()
    q = back["sections"][0]["paragraphs"][1]
    got = [(i["t"], back["charShapes"][i["cs"]]) for i in q["items"]]
    assert got[0][0] == "굵게" and got[0][1]["bold"] and got[0][1]["size"] == 1500
    assert got[0][1]["faces"] == ["새 글꼴"] * 7 and got[0][1]["color"] == "#0000FF"
    assert got[1][1]["underline"] == "BOTTOM" and got[1][1]["shade"] == "#00FF00" and got[1][1]["bold"]
    shape = back["paraShapes"][q["ps"]]
    assert (shape["align"], shape["lineType"], shape["lineValue"], shape["left"]) == ("RIGHT", "FIXED", 2000, 1000)
    # the ids the editor chose are the ids in the file
    assert q["items"][0]["cs"] == n and q["ps"] == m

    # saving the same tables again adds nothing
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200 and path.read_bytes() == data


def test_bad_new_shapes_are_refused(server, tmp_path):
    path = tmp_path / "g.hwpx"
    sample_doc().save(path)
    original = path.read_bytes()
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    cs = doc["model"]["charShapes"]
    n = len(cs)
    for bad, words in ((dict(cs[0], id=n, base=0, blink=True), "blink"),
                       (dict(cs[0], id=n, base=0, size=0), "size"),
                       (dict(cs[0], id=n, base=0, color="red"), "color"),
                       (dict(cs[0], id=n, base=n + 5, bold=True), "base"),
                       (dict(cs[0], id=n, bold=True), "base")):
        model = copy.deepcopy(doc["model"])
        model["charShapes"].append(bad)
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
        assert status == 400 and words in err["error"], err
    assert path.read_bytes() == original
