"""쪽 단위 편집 (server side): the check endpoint the page copy asks before it changes anything (a scratch copy: the open
document and its file stay as they are), and a page copy in both formats written, read back and converted."""

from __future__ import annotations

import copy
import threading

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_pictures import FORMATS, check, make_file
from test_editor_server import request
from test_editor_tables import open_doc, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def copy_of(paragraph: dict, n: int) -> dict:
    """What the page copy makes of a paragraph: no key, a new tmp, the page break in front."""
    p = copy.deepcopy(paragraph)
    p.pop("key", None)
    p["tmp"] = f"pc{n}"
    p["pageBreak"] = True
    p["items"] = [dict(i) for i in p["items"] if "t" in i]
    return p


@FORMATS
def test_check_accepts_a_good_model_and_changes_nothing(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    before = path.read_bytes()
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"].append(copy_of(model["sections"][0]["paragraphs"][-1], 1))
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/check", {"model": model})
    assert status == 200 and out == {"ok": True}
    assert path.read_bytes() == before
    # the real save afterwards still works (the check left the adapter alone)
    save(server, doc, model)
    assert check(path, hwp)


@FORMATS
def test_check_refuses_bad_models_with_400(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    before = path.read_bytes()
    good = copy.deepcopy(doc["model"])
    bad_field = copy.deepcopy(good)
    bad_field["sections"][0]["paragraphs"][-1]["items"].append({"tmp": "x1", "cs": 0, "kind": "fieldBegin", "fieldType": "%unk"})
    bad_kind = copy.deepcopy(good)
    bad_kind["sections"][0]["paragraphs"][-1]["items"].append({"tmp": "x2", "cs": 0, "kind": "footnote", "lists": []})
    for body in ({}, {"model": None}, {"model": []}, {"model": "x"}, {"model": {}}, {"model": {"sections": 5}},
                 {"model": bad_field}, {"model": bad_kind}, [], "x"):
        status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/check", body)
        assert status == 400, (body if not isinstance(body, dict) else list(body), out)
    assert path.read_bytes() == before
    save(server, doc, good)  # nothing was left half done


@FORMATS
def test_copied_paragraphs_are_saved_and_converted(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    paras = model["sections"][0]["paragraphs"]
    texts = ["".join(i.get("t", "") for i in p["items"]) for p in paras]
    paras.extend(copy_of(p, k) for k, p in enumerate(list(paras)))
    save(server, doc, model)
    back = ["".join(i.get("t", "") for i in p["items"]) for p in check(path, hwp)["sections"][0]["paragraphs"]]
    assert back == texts + texts
    data = path.read_bytes()
    other = hwp_to_hwpx(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(other) if hwp else validate_hwp(other)) == []
    assert ["".join(i.get("t", "") for i in p["items"]) for p in load(other).export()["sections"][0]["paragraphs"]] == texts + texts
