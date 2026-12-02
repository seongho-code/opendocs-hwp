"""Column definitions (다단) made and changed in the editor (server side, both formats): app/columns.py.
The browser side is in test_editor_columns_e2e.py."""

from __future__ import annotations

import copy
import struct
import threading

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import columns as COLS
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import open_doc


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def make(tmp_path, hwp: bool, count: int = 8):
    doc = HwpxDocument()
    for k in range(count):
        doc.add_paragraph(f"문단 {k}")
    path = tmp_path / ("c.hwp" if hwp else "c.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def save(server, doc, model, expect=200):
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == expect, saved
    return saved


def colds(model: dict) -> list[tuple[int, dict]]:
    return [(pi, it) for sec in model["sections"] for pi, p in enumerate(sec["paragraphs"])
            for it in p["items"] if it.get("kind") == "cold"]


def cols(**kw) -> dict:
    base = {"count": 2, "type": "NEWSPAPER", "layout": "LEFT", "same": True, "gap": 2000, "widths": [], "gaps": [], "line": None}
    return base | kw


def new_cold(tmp: str, c: dict) -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "cold", "cols": c}


def with_new_cold(model: dict, pi: int, c: dict, tmp: str = "nc") -> dict:
    out = copy.deepcopy(model)
    p = out["sections"][0]["paragraphs"][pi]
    p["items"].insert(0, new_cold(tmp, c))
    return out


def with_changed_cold(model: dict, c: dict) -> dict:
    out = copy.deepcopy(model)
    first = out["sections"][0]["paragraphs"][0]
    next(it for it in first["items"] if it.get("kind") == "cold")["cols"] = c
    return out


LINE = {"type": "SOLID", "width": 0.12, "color": "#112233"}


@FORMATS
def test_change_the_column_definition_in_place(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]
    (_, cold), = colds(model)
    assert cold["cols"]["count"] == 1
    save(server, doc, model)
    assert path.read_bytes() == original  # unchanged: byte for byte

    want = cols(count=3, type="BALANCED_NEWSPAPER", gap=1500, line=LINE)
    save(server, doc, with_changed_cold(model, want))
    got = check(path, hwp)
    (_, cold), = colds(got)
    assert cold["cols"] == want | {"line": LINE | {"color": "#112233"}}
    assert cold["c"]


@FORMATS
def test_unequal_widths_are_relative_and_round_trip(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    w, g = COLS.relative_widths([10000, 20000, 10000], [2000, 2000, 0])
    assert sum(w) + sum(g) == 32768
    want = cols(count=3, same=False, gap=0, widths=w, gaps=g, type="PARALLEL", layout="RIGHT")
    save(server, doc, with_changed_cold(doc["model"], want))
    (_, cold), = colds(check(path, hwp))
    assert cold["cols"] == want


@FORMATS
def test_new_column_region_at_a_paragraph(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    want = cols(count=2, gap=1800, line=LINE, type="BALANCED_NEWSPAPER")
    saved = save(server, doc, with_new_cold(doc["model"], 4, want))
    assert "nc" in saved["created"]
    got = check(path, hwp)
    found = colds(got)
    assert [pi for pi, _ in found] == [0, 4]
    assert found[1][1]["cols"] == want
    # it is a known control now: a second save of the session's model changes nothing
    before = path.read_bytes()
    again = load_current(server, doc)
    assert [it["c"] for _, it in colds(again)][1] == saved["created"]["nc"]
    save(server, doc, again)
    assert path.read_bytes() == before
    # and it can be changed in place
    edited = copy.deepcopy(again)
    next(it for pi, it in colds(edited) if pi == 4)["cols"] = cols(count=3, gap=900)
    save(server, doc, edited)
    assert colds(check(path, hwp))[1][1]["cols"]["count"] == 3


@FORMATS
def test_changing_columns_drops_cached_lines_after_the_control(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_new_cold(doc["model"], 3, cols()))
    data = path.read_bytes()
    if hwp:
        from opendocs_hwp.hwp5 import records as R

        recs = load(data).file.records("BodyText/Section0")
        widths = [struct.unpack_from("<i", r.data, 28)[0] for r in recs if r.tag == R.TAG_PARA_LINE_SEG]
        assert widths[3:] and all(w == 0 for w in widths[3:])
    else:
        import re
        import zipfile
        import io

        xml = zipfile.ZipFile(io.BytesIO(data)).read("Contents/section0.xml").decode()
        paras = xml.split("<hp:p ")[1:]
        assert all("linesegarray" not in p or 'horzsize="0"' in p for p in paras[3:])
        assert re.search(r"colCount=\"2\"", xml)


@FORMATS
@pytest.mark.parametrize("bad", [
    cols(count=0), cols(count=256), cols(count=2.5), cols(type="NEWS"), cols(layout="UP"), cols(gap=-1), cols(gap=70000),
    cols(same=False, count=2, widths=[1000], gaps=[0, 0]), cols(same=False, count=2, widths=[0, 1000], gaps=[0, 0]),
    cols(same=False, count=2, widths=[1000, 1000], gaps=[0, -5]), cols(same="no"),
    cols(line={"type": "SOLID", "width": 0.13, "color": "#000000"}), cols(line={"type": "NONE", "width": 0.12, "color": "#000000"}),
    cols(line={"type": "SOLID", "width": 0.12, "color": "red"}), cols(line="solid"), "two",
])
def test_bad_column_definitions_are_refused(server, tmp_path, hwp, bad):
    path = make(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, with_new_cold(doc["model"], 2, bad), expect=400)
    save(server, doc, with_changed_cold(doc["model"], bad), expect=400)
    assert path.read_bytes() == original


@FORMATS
def test_a_column_definition_only_goes_in_the_body(server, tmp_path, hwp):
    from test_editor_tables import new_table, para

    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = model["sections"][0]["paragraphs"][0]  # any paragraph: put a table with a cold in a cell
    table = new_table(1, 1, 1)
    table["lists"][0]["paragraphs"][0]["items"].insert(0, new_cold("inner", cols()))
    model["sections"][0]["paragraphs"][2]["items"].append(table)
    save(server, doc, model, expect=400)
    del bf, para


@FORMATS
def test_hwpx_with_columns_saved_as_hwp(server, tmp_path, hwp):
    if hwp:
        pytest.skip("conversion test")
    path = make(tmp_path, False)
    doc = open_doc(server, path)
    w, g = COLS.relative_widths([5000, 15000], [1500, 0])
    model = with_changed_cold(doc["model"], cols(count=2, same=False, gap=0, widths=w, gaps=g, line=LINE, layout="MIRROR"))
    model = with_new_cold(model, 5, cols(count=3, type="BALANCED_NEWSPAPER", gap=1000))
    save(server, doc, model)
    out = tmp_path / "conv.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": load_current(server, doc), "path": str(out)})
    assert status == 200, saved
    got = check(out, True)
    found = colds(got)
    assert [pi for pi, _ in found] == [0, 5]
    assert found[0][1]["cols"] == cols(count=2, same=False, gap=0, widths=w, gaps=g, line=LINE, layout="MIRROR")
    assert found[1][1]["cols"]["type"] == "BALANCED_NEWSPAPER" and found[1][1]["cols"]["gap"] == 1000


def load_current(server, doc) -> dict:
    status, value, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200
    return value["model"]


@FORMATS
def test_column_break_is_saved(server, tmp_path, hwp):
    path = make(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][3]["columnBreak"] = True
    save(server, doc, model)
    got = check(path, hwp)
    assert [p["columnBreak"] for p in got["sections"][0]["paragraphs"]].count(True) == 1
    assert got["sections"][0]["paragraphs"][3]["columnBreak"] is True


def test_relative_widths_add_up():
    for ws, gs in (([1, 1], [1, 0]), ([7000, 11000, 9000, 3000], [1000, 800, 1200, 0]), ([3, 3, 3], [0, 0, 0])):
        w, g = COLS.relative_widths(ws, gs)
        assert sum(w) + sum(g) == 32768 and g[-1] == 0 and all(x >= 1 for x in w)
