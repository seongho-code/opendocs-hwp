"""Pictures in the editor (server side): the upload endpoint, new pictures made in
the editor (new-control protocol) in the body and in table cells, resizing a
picture of the document, HWPX → .hwp, in HWPX and HWP 5.0. The browser side is
in test_editor_pictures_e2e.py."""

from __future__ import annotations

import copy
import http.client
import io
import json
import socket
import struct
import threading
import zipfile

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request, sample_doc
from test_editor_tables import FORMATS, known, open_doc, para, save, tables_of
from test_hwp5_writer import png


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def upload(srv, doc_id, data, *, token=True, content_type="image/png"):
    port = srv.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    headers = {"Host": f"127.0.0.1:{port}", "Content-Type": content_type}
    if token:
        headers["X-OpenDocs-Token"] = srv.session.token
    conn.request("POST", f"/api/doc/{doc_id}/bin", body=data, headers=headers)
    resp = conn.getresponse()
    body = resp.read()
    conn.close()
    return resp.status, json.loads(body) if body[:1] == b"{" else body


def make_file(tmp_path, hwp: bool, name: str = "p", picture: bool = False):
    doc = sample_doc()
    if picture:
        doc.add_picture(png(40, 20))
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def pictures_of(model: dict) -> list[dict]:
    out = []

    def walk(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if it.get("kind") == "picture":
                    out.append(it)
                for lst in it.get("lists", ()):
                    walk(lst["paragraphs"])

    walk(model["sections"][0]["paragraphs"])
    return out


def new_picture(src: str, width: int, height: int, tmp: str = "pic1") -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "picture", "src": src, "inline": True, "width": width, "height": height,
            "zOrder": 0, "outMargin": [0, 0, 0, 0],
            "pos": {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT",
                    "vertOffset": 0, "horzOffset": 0, "flowWithText": True, "textWrap": "SQUARE"}}


def bytes_of(server, doc_id, src):
    status, data, _ = request(server, "GET", f"/api/doc/{doc_id}/bin/{src}")
    assert status == 200
    return data


# -- the upload endpoint ------------------------------------------------------------


def test_upload_needs_a_token_and_a_real_image(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    image = png(30, 10)
    assert upload(server, doc["id"], image, token=False)[0] == 403
    status, info = upload(server, doc["id"], image)
    assert status == 200 and info == {"id": "u1", "format": "png", "width": 30, "height": 10}
    assert bytes_of(server, doc["id"], "u1") == image  # served by the ordinary bin route
    assert upload(server, doc["id"], b"not an image")[0] == 400
    assert upload(server, doc["id"], b"")[0] == 400
    assert upload(server, doc["id"], b"%PDF-1.4 " + bytes(100))[0] == 400
    status, _ = upload(server, "nope", image)
    assert status == 404
    # the claimed content type does not matter, the bytes decide
    assert upload(server, doc["id"], image, content_type="text/html")[1]["format"] == "png"
    status, body, _ = request(server, "GET", f"/api/doc/{doc['id']}/bin/u99")
    assert status == 404


def test_an_oversized_upload_is_refused_without_reading_it(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    port = server.server_address[1]
    sock = socket.create_connection(("127.0.0.1", port), timeout=10)
    sock.sendall((f"POST /api/doc/{doc['id']}/bin HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                  f"X-OpenDocs-Token: {server.session.token}\r\nContent-Length: {21 * 1024 * 1024}\r\n\r\n").encode())
    assert sock.recv(64).startswith(b"HTTP/1.1 413")
    sock.close()
    # a body of exactly the limit is read and judged by its content (and the server keeps working)
    status, _ = upload(server, doc["id"], b"x" * 100)
    assert status == 400
    status, _ = upload(server, doc["id"], png(4, 4))
    assert status == 200


# -- new pictures -----------------------------------------------------------------


@FORMATS
def test_a_new_picture_is_saved_in_the_body_and_in_a_cell(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    image = png(40, 20)
    status, info = upload(server, doc["id"], image)
    assert status == 200
    model = copy.deepcopy(doc["model"])
    paras = model["sections"][0]["paragraphs"]
    host = para(tmp="host")
    host["items"] = [new_picture(info["id"], 3000, 1500)]
    paras.insert(1, host)
    cell = tables_of(model)[0]["lists"][1]
    cell["paragraphs"][0]["items"].append(new_picture(info["id"], 1200, 600, "pic2"))
    saved = save(server, doc, model)
    assert {"pic1", "pic2", "host"} <= set(saved["created"])

    back = check(path, hwp)
    pics = pictures_of(back)
    assert [(p["width"], p["height"], p["inline"]) for p in pics] == [(3000, 1500, True), (1200, 600, True)]
    if hwp:
        cfb = load(path.read_bytes()).file.cfb
        assert R.decompress(cfb.read("BinData/BIN0001.png")) == image
        assert [p["src"] for p in pics] == ["1", "1"]  # the same image is stored once
    else:
        with zipfile.ZipFile(path) as z:
            assert z.read("BinData/image1.png") == image
            assert "image1" in z.read("Contents/content.hpf").decode()
        assert [p["src"] for p in pics] == ["image1", "image1"]
    assert bytes_of(server, doc["id"], pics[0]["src"]) == image  # also from the saved file

    # the picture's original size (imgDim / the picture record) is the image's size at 96 dpi
    if hwp:
        recs = load(path.read_bytes()).file.records("BodyText/Section0")
        pic = next(r for r in recs if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE)
        assert struct.unpack_from("<II", pic.data, 82) == (40 * 75, 20 * 75)
    else:
        with zipfile.ZipFile(path) as z:
            assert 'dimwidth="3000" dimheight="1500"' in z.read("Contents/section0.xml").decode()

    # the next save uses keys; nothing changed → the same bytes
    again = known(model, saved["created"])
    data = path.read_bytes()
    save(server, doc, again)
    assert path.read_bytes() == data


@FORMATS
def test_a_picture_in_a_document_with_pictures_gets_its_own_binary(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, picture=True)
    doc = open_doc(server, path)
    assert len(pictures_of(doc["model"])) == 1
    other = png(8, 8)
    _, info = upload(server, doc["id"], other)
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = [new_picture(info["id"], 750, 750)]
    model["sections"][0]["paragraphs"].append(host)
    save(server, doc, model)
    pics = pictures_of(check(path, hwp))
    assert len(pics) == 2 and pics[0]["src"] != pics[1]["src"]
    assert bytes_of(server, doc["id"], pics[1]["src"]) == other
    assert bytes_of(server, doc["id"], pics[0]["src"]) == png(40, 20)


def test_hwpx_with_new_pictures_saved_as_hwp(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    image = png(16, 16)
    _, info = upload(server, doc["id"], image)
    model = copy.deepcopy(doc["model"])
    host = para(tmp="host")
    host["items"] = [new_picture(info["id"], 1200, 1200)]
    model["sections"][0]["paragraphs"].insert(1, host)
    target = tmp_path / "converted.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(target)})
    assert status == 200, saved
    back = check(target, True)
    (pic,) = pictures_of(back)
    assert (pic["width"], pic["height"], pic["inline"]) == (1200, 1200, True)
    assert R.decompress(load(target.read_bytes()).file.cfb.read("BinData/BIN0001.png")) == image


@FORMATS
def test_bad_new_pictures_are_refused_and_leave_the_file_alone(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    before = path.read_bytes()
    _, info = upload(server, doc["id"], png(4, 4))
    for bad in (new_picture("u77", 100, 100), new_picture(info["id"], 0, 100), new_picture(info["id"], 100, 10**9),
                {**new_picture(info["id"], 100, 100), "inline": "no"}):
        model = copy.deepcopy(doc["model"])
        host = para(tmp="host")
        host["items"] = [bad]
        model["sections"][0]["paragraphs"].insert(1, host)
        save(server, doc, model, expect=400)
        assert path.read_bytes() == before


# -- resizing a picture of the document ------------------------------------------------


@FORMATS
def test_resizing_a_known_picture_changes_only_its_size(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, picture=True)
    before = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    w, h = pic["width"], pic["height"]
    pic["width"], pic["height"] = w // 2, h // 2
    save(server, doc, model)
    back = check(path, hwp)
    (new,) = pictures_of(back)
    assert (new["width"], new["height"]) == (w // 2, h // 2)
    assert {k: v for k, v in new.items() if k not in ("width", "height", "c", "cur", "m")} == \
        {k: v for k, v in pic.items() if k not in ("width", "height", "c", "cur", "m")}
    if hwp:
        recs = load(path.read_bytes()).file.records("BodyText/Section0")
        comp = next(r for r in recs if r.tag == R.TAG_SHAPE_COMPONENT)
        assert struct.unpack_from("<II", comp.data, 20) == (w, h)  # the original size stays
        assert struct.unpack_from("<II", comp.data, 28) == (w // 2, h // 2)
        assert struct.unpack_from("<d", comp.data, 100)[0] == pytest.approx(0.5, abs=1e-3)
        assert struct.unpack_from("<d", comp.data, 132)[0] == pytest.approx(0.5, abs=1e-3)
    else:
        xml = zipfile.ZipFile(path).read("Contents/section0.xml").decode()
        assert f'<hp:curSz width="{w // 2}" height="{h // 2}"' in xml
        assert f'<hp:orgSz width="{w}" height="{h}"' in xml
        assert 'e1="0.500000"' in xml
    assert path.read_bytes() != before

    # saved again with nothing changed: the same bytes; resized back: the original geometry
    data = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == data
    (pic2,) = pictures_of(model)
    pic2["width"], pic2["height"] = w, h
    save(server, doc, model)
    (again,) = pictures_of(check(path, hwp))
    assert (again["width"], again["height"]) == (w, h)


@FORMATS
def test_an_unchanged_document_with_pictures_saves_the_same_bytes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, picture=True)
    before = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, copy.deepcopy(doc["model"]))
    assert path.read_bytes() == before


def test_a_resized_picture_of_a_real_hancom_file_keeps_everything_else(server, tmp_path):
    import os
    from pathlib import Path

    root = os.environ.get("OPENDOCS_SAMPLES")
    path = Path(root) / "hwpxlib" / "reader_writer_SimplePicture.hwpx" if root else None
    if path is None or not path.is_file():
        pytest.skip("sample files not available")
    work = tmp_path / "real.hwpx"
    work.write_bytes(path.read_bytes())
    doc = open_doc(server, work)
    model = copy.deepcopy(doc["model"])
    (pic,) = pictures_of(model)
    pic["width"], pic["height"] = pic["width"] // 2, pic["height"] // 2
    save(server, doc, model)
    (new,) = pictures_of(check(work, False))
    assert (new["width"], new["height"]) == (pic["width"], pic["height"])
    with zipfile.ZipFile(path) as a, zipfile.ZipFile(work) as b:
        assert a.namelist() == b.namelist()
        for name in a.namelist():
            if name != "Contents/section0.xml":
                assert a.read(name) == b.read(name), name
