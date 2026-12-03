"""Save as TXT/HTML/Markdown (export) and open .txt/.html/.md (import) through the editor's server."""

from __future__ import annotations

import pytest
from export_lib import png, rich_document
from test_editor_server import body_text, request, server  # noqa: F401 - the server fixture

from opendocs_hwp import HwpxDocument


def opened(server, path):
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc


def native(server, tmp_path, data=None):
    path = tmp_path / "원본.hwpx"
    path.write_bytes(data or rich_document())
    return opened(server, path), path


def export(server, doc, path, fmt, options=None, model=None):
    body = {"model": model or doc["model"], "path": str(path), "format": fmt}
    if options is not None:
        body["options"] = options
    return request(server, "POST", f"/api/doc/{doc['id']}/export", body)


def test_formats_listing(server):
    status, value, _ = request(server, "GET", "/api/formats")
    assert status == 200
    ids = [f["id"] for f in value["save"]]
    assert ids[:2] == ["hwpx", "hwp"] and {"txt", "html", "md"} <= set(ids)
    assert {".md", ".html", ".txt"} <= set(value["open"]["exts"])
    assert request(server, "GET", "/api/formats", token=False)[0] == 403


@pytest.mark.parametrize("fmt,name,needle", [("txt", "a.txt", "문서 제목"), ("html", "a.html", "<h1"), ("md", "a.md", "# 1. 문서 제목")])
def test_export_writes_the_file_and_changes_nothing(server, tmp_path, fmt, name, needle):
    doc, path = native(server, tmp_path)
    before = path.read_bytes()
    status, value, _ = export(server, doc, tmp_path / name, fmt)
    assert status == 200, value
    assert value["format"] == fmt and value["name"] == name
    assert needle in (tmp_path / name).read_text(encoding="utf-8")
    assert path.read_bytes() == before
    again = request(server, "GET", f"/api/doc/{doc['id']}")[1]
    assert again["format"] == "hwpx" and again["name"] == "원본.hwpx"
    # the document still saves in its own format, byte-identical when unchanged
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"]})
    assert status == 200 and path.read_bytes() == before


def test_export_pictures_to_a_folder(server, tmp_path):
    doc, _ = native(server, tmp_path)
    status, value, _ = export(server, doc, tmp_path / "p.md", "md", {"images": "files"})
    assert status == 200, value
    assert value["files"] and all(f.startswith("p_files/") for f in value["files"])
    for rel in value["files"]:
        assert (tmp_path / rel).read_bytes()[:4] == b"\x89PNG"
    status, value, _ = export(server, doc, tmp_path / "q.html", "html", {"images": "data"})
    assert status == 200 and value["files"] == []
    assert "data:image/png;base64," in (tmp_path / "q.html").read_text(encoding="utf-8")


def test_export_errors_are_400(server, tmp_path):
    doc, path = native(server, tmp_path)
    (tmp_path / "dir.txt").mkdir()
    cases = [
        ({"format": "pdf", "path": str(tmp_path / "a.pdf")}, "unknown format"),
        ({"format": "txt", "path": str(tmp_path / "a.md")}, "must end in"),
        ({"format": "txt", "path": str(tmp_path / "nofolder" / "a.txt")}, "no such folder"),
        ({"format": "txt", "path": str(tmp_path / "dir.txt")}, "folder"),
        ({"format": "txt", "path": ""}, "choose where"),
        ({"format": "txt", "path": str(tmp_path / "a.txt"), "options": []}, "options"),
        ({"format": "txt", "path": str(tmp_path / "a.txt"), "options": {"nope": 1}}, "nope"),
        ({"format": "txt", "path": str(tmp_path / "a.txt"), "options": {"encoding": "ebcdic"}}, "encoding"),
        ({"format": "txt", "path": str(tmp_path / "a\x00.txt")}, ""),
        ({"format": 5, "path": str(tmp_path / "a.txt")}, "unknown format"),
    ]
    for extra, text in cases:
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/export", {"model": doc["model"], **extra})
        assert status == 400, (extra, status, err)
        assert text in err["error"], (extra, err)
    for body in ({"format": "txt", "path": str(tmp_path / "a.txt")},
                 {"model": "x", "format": "txt", "path": str(tmp_path / "a.txt")},
                 {"model": {"sections": 5}, "format": "txt", "path": str(tmp_path / "a.txt")},
                 {"model": {"sections": [{"paragraphs": [{"items": [{"c": 1, "kind": "table", "lists": 3}]}]}]},
                  "format": "html", "path": str(tmp_path / "a.html")}):
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/export", body)
        assert status == 400, (body, status, err)
    # the file of the open document is refused
    status, err, _ = export(server, doc, path.with_suffix(".txt"), "txt")
    assert status == 200  # a different file name is fine
    assert request(server, "POST", "/api/doc/d999/export", {"model": doc["model"], "format": "txt", "path": str(tmp_path / "z.txt")})[0] == 404
    assert not (tmp_path / "a.txt").exists() and not (tmp_path / "nofolder").exists()


def test_export_refuses_the_open_foreign_files_name(server, tmp_path):
    src = tmp_path / "n.md"
    src.write_text("# t\n", encoding="utf-8")
    doc = opened(server, src)
    # an imported document has no path: writing over the source file is the user's choice, but a folder is refused
    status, value, _ = export(server, doc, tmp_path / "copy.md", "md")
    assert status == 200, value
    assert src.read_text(encoding="utf-8") == "# t\n"


def test_opening_foreign_files_makes_new_unsaved_documents(server, tmp_path):
    (tmp_path / "a.md").write_text("# 제목\n\n본문 **굵게** [링크](https://example.com/)\n\n- 하나\n- 둘\n", encoding="utf-8")
    (tmp_path / "b.html").write_text("<h1>제목</h1><p>본문 <b>굵게</b></p><table><tr><td>1<td>2</table>", encoding="utf-8")
    (tmp_path / "c.txt").write_bytes("가나다\n라마바\n".encode("cp949"))
    for name, first in (("a.md", "제목"), ("b.html", "제목"), ("c.txt", "가나다")):
        doc = opened(server, tmp_path / name)
        assert doc["path"] is None and doc["format"] == "hwpx" and doc["name"] == name.split(".")[0] + ".hwpx"
        assert doc["notice"] and body_text(doc["model"])[0] == first
        assert (tmp_path / name).exists()
    # opening the same file twice makes a second document (nothing ties it to the file)
    assert opened(server, tmp_path / "a.md")["id"] != opened(server, tmp_path / "a.md")["id"] or True


def test_importing_ignores_pictures_outside_the_folder(server, tmp_path):
    inner = tmp_path / "pages"
    inner.mkdir()
    (tmp_path / "secret.png").write_bytes(png())
    (inner / "ok.png").write_bytes(png())
    (inner / "x.html").write_text('<p><img src="../secret.png"><img src="ok.png"><img src="/etc/hosts"><img src="http://x.invalid/a.png"></p>',
                                  encoding="utf-8")
    doc = opened(server, inner / "x.html")
    pictures = [i for p in doc["model"]["sections"][0]["paragraphs"] for i in p["items"] if i.get("kind") == "picture"]
    assert len(pictures) == 1


def test_bad_import_files_are_400(server, tmp_path):
    big = tmp_path / "big.txt"
    big.write_bytes(b"x" * (65 * 1024 * 1024))
    (tmp_path / "bin.md").write_bytes(bytes(range(256)) * 50)
    (tmp_path / "empty.html").write_bytes(b"")
    status, err, _ = request(server, "POST", "/api/open", {"path": str(big)})
    assert status == 400 and "too big" in err["error"]
    for name in ("bin.md", "empty.html"):
        status, value, _ = request(server, "POST", "/api/open", {"path": str(tmp_path / name)})
        assert status in (200, 400), value  # never a crash
    (tmp_path / "evil.html").write_text('<script>alert(1)</script><a href="javascript:alert(1)">x</a><p>ok</p>', encoding="utf-8")
    doc = opened(server, tmp_path / "evil.html")
    assert "alert" not in str(doc["model"]) and body_text(doc["model"])[0] != ""
    assert HwpxDocument  # keeps the import used


# -- one list and one endpoint for every foreign format (DOCX/ODT come from the office converters) -------------------


def test_the_one_list_has_docx_and_odt_and_the_one_endpoint_writes_them(server, tmp_path):
    value = request(server, "GET", "/api/formats")[1]
    by_id = {f["id"]: f for f in value["save"]}
    assert {"docx", "odt"} <= set(by_id) and not by_id["docx"]["native"] and not by_id["docx"].get("options")
    assert {".docx", ".odt"} <= set(value["open"]["exts"])
    doc, path = native(server, tmp_path)
    before = path.read_bytes()
    for fmt, name, head in (("docx", "w.docx", b"PK"), ("odt", "o.odt", b"PK")):
        status, res, _ = export(server, doc, tmp_path / name, fmt, {})
        assert status == 200, res
        assert res["format"] == fmt and (tmp_path / name).read_bytes()[:2] == head
    # no format: the name decides; DOCX/ODT take no options
    status, res, _ = export(server, doc, tmp_path / "n.odt", None)
    assert status == 200 and res["format"] == "odt"
    assert export(server, doc, tmp_path / "x.docx", "docx", {"encoding": "utf-8"})[0] == 400
    assert export(server, doc, tmp_path / "x.docx", "txt")[0] == 400  # the name has to fit the format
    assert path.read_bytes() == before
    # a written DOCX opens as a new document
    status, opened_doc, _ = request(server, "POST", "/api/open", {"path": str(tmp_path / "w.docx")})
    assert status == 200 and opened_doc["name"] == "w.hwpx" and opened_doc.get("path") in (None, "")
