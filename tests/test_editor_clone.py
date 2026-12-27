"""Copies of controls (server side, app/clone.py and app/clip.py): a copy keeps what the model does not show, has data and
identities of its own, is built from the model when its source is not there, and hostile requests are refused."""

from __future__ import annotations

import copy
import struct
import threading

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

import paste_lib as P
from test_editor_pictures import FORMATS
from test_editor_server import request
from test_editor_tables import open_doc, para, save

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
MARK = "설명문"


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def copied(it: dict, n: list[int]) -> dict:
    """What js/clone.js makes of an item."""
    def new() -> str:
        n[0] += 1
        return f"cp{n[0]}"

    def of(x: dict, field: str) -> dict:
        out = {k: copy.deepcopy(v) for k, v in x.items() if k not in (field, "lines", "lists", "paragraphs", "items")}
        out["tmp"] = new()
        if x.get(field):
            out["copyOf"] = x[field]
        return out

    def paragraph(p):
        out = of(p, "key")
        out["items"] = [dict(i) if "t" in i else copied(i, n) for i in p["items"]]
        return out

    out = of(it, "c")
    if "lists" in it:
        out["lists"] = [{**of(x, "key"), "paragraphs": [paragraph(p) for p in x["paragraphs"]]} for x in it["lists"]]
    return out


def host(model: dict, *items: dict) -> None:
    p = para("", f"h{len(model['sections'][0]['paragraphs'])}")
    p["items"] = list(items)
    model["sections"][0]["paragraphs"].append(p)


def find(model: dict, kind: str) -> list[dict]:
    return [c for c in P.controls(model) if c["kind"] == kind]


def mark(adapter, key: str) -> None:
    """Give a stored object a description, which the model does not carry."""
    obj = adapter.reg.objects[key]
    if adapter.format == "hwpx":
        obj.set("noAdjust", "1")
    else:
        text = MARK.encode("utf-16-le")
        obj.rec.data = obj.rec.data[:44] + struct.pack("<H", len(MARK)) + text


def marked(adapter, key: str) -> bool:
    obj = adapter.reg.objects[key]
    if adapter.format == "hwpx":
        return obj.get("noAdjust") == "1"
    return MARK.encode("utf-16-le") in obj.rec.data


@FORMATS
def test_a_copy_keeps_what_the_model_does_not_show(server, tmp_path, hwp):
    path, _ = P.rich_doc(server, tmp_path, hwp)
    doc = open_doc(server, path)
    adapter = server.session.docs[doc["id"]].adapter
    table = find(doc["model"], "table")[0]
    mark(adapter, table["c"])
    model = copy.deepcopy(doc["model"])
    host(model, {**copied(table, [0]), "tid": 7000099})
    out = save(server, doc, model)
    adapter = server.session.docs[doc["id"]].adapter
    new = out["created"]["cp1"]
    assert new != table["c"] and marked(adapter, new)
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    back = load(data)
    tables = [t for t in find(back.export(), "table") if t.get("caption")]
    assert len(tables) == 2 and tables[0]["tid"] != tables[1]["tid"]
    assert all(marked(back, t["c"]) for t in tables)
    assert P.text_of(tables[1]["lists"][0]["paragraphs"]) == P.text_of(tables[0]["lists"][0]["paragraphs"])


@FORMATS
def test_a_copied_chart_has_data_of_its_own(server, tmp_path, hwp):
    path, _ = P.rich_doc(server, tmp_path, hwp)
    doc = open_doc(server, path)
    chart = next(c for c in find(doc["model"], "ole") if c.get("chart"))
    model = copy.deepcopy(doc["model"])
    second = copied(chart, [0])
    second["chart"]["title"] = "복사본"
    host(model, second)
    save(server, doc, model)
    titles = [c["chart"].get("title") for c in find(load(path.read_bytes()).export(), "ole") if c.get("chart")]
    assert titles == [chart["chart"].get("title"), "복사본"]


@FORMATS
def test_what_cannot_be_copied_is_built_from_the_model(server, tmp_path, hwp):
    path, _ = P.rich_doc(server, tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    n = [0]
    items = []
    for kind in ("picture", "equation", "table", "form", "footnote"):
        item = copied(find(doc["model"], kind)[0], n)
        item["copyOf"] = "nothing"
        if kind == "form":
            item["name"] = "CheckBox9"
        items.append(item)
    items[2]["tid"] = 7000099
    host(model, *items)
    save(server, doc, model)
    back = load(path.read_bytes()).export()
    assert [len(find(back, k)) for k in ("equation", "form", "footnote")] == [2, 3, 4]  # (the copied table brings its cell note)


@FORMATS
def test_hostile_copy_requests_never_break_the_server(server, tmp_path, hwp):
    path, _ = P.rich_doc(server, tmp_path, hwp)
    doc = open_doc(server, path)
    good = doc["model"]
    paragraph = good["sections"][0]["paragraphs"][1]
    cell = find(good, "table")[0]["lists"][0]
    for source in (paragraph["key"], cell["key"], find(good, "equation")[0]["c"], "zz", "", 5, None, ["x"], {"a": 1}):
        model = copy.deepcopy(good)
        host(model, {"tmp": "bad", "cs": 0, "kind": "picture", "copyOf": source})
        status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/check", {"model": model})
        assert status in (200, 400), (source, out)
    for bad in ({"sections": [{"paragraphs": [{"copyOf": 1}]}]}, {"sections": 4, "copyOf": 1}):
        assert request(server, "POST", f"/api/doc/{doc['id']}/check", {"model": bad})[0] == 400
    save(server, doc, good)

    url = f"/api/doc/{doc['id']}"
    defs = {k: good[k] for k in ("charShapes", "paraShapes", "tabDefs", "borderFills", "numberings", "bullets", "styles")}
    paras = [{"ps": 0, "st": 0, "ecs": 0, "items": [{"t": "가", "cs": 0}]}]
    name = "ab" * 16
    for body in ({}, {"clip": name}, {"clip": "../x", "paragraphs": paras, "defs": defs},
                 {"clip": name, "paragraphs": [], "defs": defs}, {"clip": name, "paragraphs": "x", "defs": defs},
                 {"clip": name, "paragraphs": [{"items": [5]}], "defs": defs}, {"clip": name, "paragraphs": paras, "defs": 3}):
        assert request(server, "POST", url + "/clip", body)[0] == 400, body
    at = {"cs": 0, "ps": 0, "st": 0}
    assert request(server, "POST", url + "/paste", {"clip": name, "at": at, "defs": defs})[0] == 404
    assert request(server, "POST", url + "/clip", {"clip": name, "paragraphs": paras, "defs": defs})[0] == 200
    for body in ({"clip": name}, {"clip": name, "at": at}, {"clip": name, "at": at, "defs": {}}):
        assert request(server, "POST", url + "/paste", body)[0] == 400, body
    status, out, _ = request(server, "POST", url + "/paste", {"clip": name, "at": at, "defs": defs})
    assert status == 200 and out["sections"][0]["paragraphs"][0]["items"] == [{"t": "가", "cs": 0}]
    # a damaged fragment or damaged definitions: refused, not a server error
    broken = {"clip": name, "paragraphs": [{"ps": 9, "st": 9, "ecs": 9, "items": [{"cs": 0, "kind": "table", "lists": [{}]}]}],
              "defs": {"charShapes": [1]}}
    status, out, _ = request(server, "POST", url + "/clip", broken)
    assert status == 400, out
