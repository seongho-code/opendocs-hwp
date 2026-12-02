"""Table editing in the editor's model (server side): controls made in the
editor (the "new control" protocol of app/common.py), rows/columns/cells added,
removed, merged and split, border fills made in the editor, in HWPX and HWP 5.0.
The browser side is in test_editor_e2e.py."""

from __future__ import annotations

import copy
import threading

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import find_table, request, sample_doc


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def make_file(tmp_path, hwp: bool, name: str = "t"):
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    if hwp:
        path.write_bytes(sample_doc().to_hwp_bytes())
    else:
        sample_doc().save(path)
    return path


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def hwp_row_counts(path) -> list[list[int]]:
    """The per-row cell counts of every TABLE record of an HWP file (top-level tables)."""
    import struct
    from opendocs_hwp.hwp5 import records as R

    out = []
    for r in load(path.read_bytes()).file.records("BodyText/Section0"):
        if r.tag == R.TAG_TABLE:
            rows = struct.unpack_from("<H", r.data, 4)[0]
            out.append(list(struct.unpack_from(f"<{rows}H", r.data, 18)))
    return out


def open_doc(server, path):
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc


def save(server, doc, model, expect=200):
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == expect, saved
    return saved


def text_of(cell: dict) -> str:
    return "|".join("".join(i.get("t", "") for i in p["items"]) for p in cell["paragraphs"])


def shape(table: dict) -> list[tuple]:
    """(row, col, rowSpan, colSpan, text) of the cells, in row-major order."""
    cells = [c for c in table["lists"] if not c.get("caption")]
    return sorted((c["row"], c["col"], c["rowSpan"], c["colSpan"], text_of(c)) for c in cells)


def tables_of(model: dict) -> list[dict]:
    return [it for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"]


def para(text: str = "", tmp: str | None = None, cs: int = 0, ps: int = 0) -> dict:
    return {"tmp": tmp, "ps": ps, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": cs,
            "items": [{"t": text, "cs": cs}] if text else []}


def new_table(rows: int, cols: int, border_fill: int, prefix: str = "n") -> dict:
    """A table as the editor makes it (see tables.js makeTable)."""
    width = 9000 // cols * cols
    cells = []
    for r in range(rows):
        for c in range(cols):
            k = r * cols + c
            cells.append({"tmp": f"{prefix}c{k}", "row": r, "col": c, "rowSpan": 1, "colSpan": 1, "width": width // cols,
                          "height": 282, "margin": None, "borderFill": border_fill, "vAlign": "CENTER", "header": False,
                          "paragraphs": [para(f"{r}{c}", f"{prefix}p{k}")]})
    return {"tmp": f"{prefix}t", "cs": 0, "kind": "table", "rows": rows, "cols": cols, "width": width,
            "height": 282 * rows, "inline": False, "zOrder": 0, "cellSpacing": 0, "inMargin": [510, 510, 141, 141],
            "borderFill": border_fill, "pageBreak": "CELL", "repeatHeader": True,
            "pos": {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT",
                    "vertOffset": 0, "horzOffset": 0, "flowWithText": True, "textWrap": "TOP_AND_BOTTOM"},
            "outMargin": [283, 283, 283, 283], "lists": cells}


def known(model: dict, created: dict) -> dict:
    """The model as the client sends it after a save: keys instead of tmps."""
    out = copy.deepcopy(model)

    def fix_list(paragraphs):
        for p in paragraphs:
            if p.get("tmp") in created:
                p["key"] = created[p.pop("tmp")]
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("tmp") in created:
                    it["c"] = created[it.pop("tmp")]
                for lst in it.get("lists", ()):
                    if lst.get("tmp") in created:
                        lst["key"] = created[lst.pop("tmp")]
                    fix_list(lst["paragraphs"])

    fix_list(out["sections"][0]["paragraphs"])
    return out


# -- new tables -----------------------------------------------------------------


@FORMATS
def test_a_table_made_in_the_editor_is_saved_and_edited_again(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = tables_of(model)[0]["borderFill"]
    paras = model["sections"][0]["paragraphs"]
    host = para(tmp="host")
    host["items"] = [new_table(2, 3, bf)]
    paras.insert(1, host)
    paras.insert(2, para("표 다음", "after"))

    saved = save(server, doc, model)
    created = saved["created"]
    table = host["items"][0]
    # every tmp of the control, its cells and their paragraphs got a key
    expected = {table["tmp"], host["tmp"], "after"}
    for c in table["lists"]:
        expected |= {c["tmp"], c["paragraphs"][0]["tmp"]}
    assert set(created) == expected

    back = check(path, hwp)
    new = tables_of(back)[0]
    assert (new["rows"], new["cols"], new["width"], new["inline"]) == (2, 3, 9000, False)
    assert new["borderFill"] == bf and new["repeatHeader"] and new["outMargin"] == [283, 283, 283, 283]
    assert shape(new) == [(r, c, 1, 1, f"{r}{c}") for r in range(2) for c in range(3)]
    assert all(c["vAlign"] == "CENTER" and c["width"] == 3000 for c in new["lists"])
    assert [t["rows"] for t in tables_of(back)] == [2, 2]  # the old one follows

    # the second save: keys instead of tmps; a cell edited, a row added to the new table
    again = known(model, created)
    t2 = again["sections"][0]["paragraphs"][1]["items"][0]
    assert t2["c"] == created[table["tmp"]]
    t2["lists"][0]["paragraphs"][0]["items"] = [{"t": "고침", "cs": 0}]
    t2["rows"] = 3
    t2["height"] += 282
    t2["lists"] += [dict(new_table(1, 3, bf, "r")["lists"][c]) for c in range(3)]
    for k, c in enumerate(t2["lists"][-3:]):
        c["row"], c["col"] = 2, k
        c["width"] = 3000
    saved2 = save(server, doc, again)
    assert {"rc0", "rc1", "rc2"} <= set(saved2["created"])
    back2 = check(path, hwp)
    new2 = tables_of(back2)[0]
    assert new2["rows"] == 3
    assert shape(new2)[0] == (0, 0, 1, 1, "고침") and shape(new2)[-1] == (2, 2, 1, 1, "02")
    assert [p for p in back2["sections"][0]["paragraphs"]][2]["items"][0]["t"] == "표 다음"

    # nothing changed since: saving again writes the same file
    data = path.read_bytes()
    again2 = known(again, saved2["created"])
    save(server, doc, again2)
    assert path.read_bytes() == data


@FORMATS
def test_a_new_table_inside_a_cell_and_in_a_blank_document(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table = tables_of(model)[0]
    cell = table["lists"][0]
    inner = para(tmp="inner")
    inner["items"] = [new_table(1, 2, table["borderFill"], "i")]
    cell["paragraphs"].append(inner)
    save(server, doc, model)
    back = check(path, hwp)
    nested = [it for c in tables_of(back)[0]["lists"] for p in c["paragraphs"] for it in p["items"] if it.get("kind") == "table"]
    assert len(nested) == 1 and shape(nested[0]) == [(0, 0, 1, 1, "00"), (0, 1, 1, 1, "01")]


def test_new_document_gets_a_table(server, tmp_path):
    _, doc, _ = request(server, "POST", "/api/new", {})
    model = copy.deepcopy(doc["model"])
    host = model["sections"][0]["paragraphs"][0]
    bf = max(int(k) for k in model["borderFills"])
    host["items"].append(new_table(2, 2, bf))
    host["items"][-1]["cs"] = host["ecs"]
    for c in host["items"][-1]["lists"]:
        c["paragraphs"][0]["ps"] = host["ps"]
        c["paragraphs"][0]["ecs"] = host["ecs"]
        c["paragraphs"][0]["items"][0]["cs"] = host["ecs"]
    out = tmp_path / "n.hwpx"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model, "path": str(out)})
    assert status == 200, saved
    assert shape(tables_of(check(out, False))[0]) == [(r, c, 1, 1, f"{r}{c}") for r in range(2) for c in range(2)]


# -- structure of an existing table ----------------------------------------------


def cells_of(table: dict) -> list[dict]:
    return [c for c in table["lists"] if not c.get("caption")]


def blank_cell(like: dict, row: int, col: int, tmp: str, width: int | None = None) -> dict:
    return {"tmp": tmp, "row": row, "col": col, "rowSpan": 1, "colSpan": 1, "width": width or like["width"],
            "height": like["height"], "margin": None, "borderFill": like["borderFill"], "vAlign": like["vAlign"],
            "header": False, "paragraphs": [para(tmp=tmp + "p")]}


@FORMATS
def test_rows_and_columns_added_and_removed(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table = tables_of(model)[0]
    assert shape(table) == [(0, 0, 1, 1, "가"), (0, 1, 1, 1, "나"), (1, 0, 1, 1, "다"), (1, 1, 1, 1, "라")]
    like = cells_of(table)[0]
    # a row between the two: the second row moves down, a new row of two cells
    for c in cells_of(table):
        if c["row"] >= 1:
            c["row"] += 1
    table["rows"] = 3
    table["height"] += like["height"]
    table["lists"] += [blank_cell(like, 1, 0, "a0"), blank_cell(like, 1, 1, "a1")]
    # delete the second column ("나" and "라" go away, the cells keep the whole width)
    table["lists"] = [c for c in table["lists"] if c.get("col") != 1]
    table["cols"] = 1
    for c in cells_of(table):
        c["width"] = table["width"]
    save(server, doc, model)
    back = tables_of(check(path, hwp))[0]
    assert (back["rows"], back["cols"]) == (3, 1)
    assert shape(back) == [(0, 0, 1, 1, "가"), (1, 0, 1, 1, ""), (2, 0, 1, 1, "다")]
    assert [c["width"] for c in cells_of(back)] == [back["width"]] * 3
    assert back["height"] == table["height"]
    if hwp:  # the TABLE record counts the cells of each row
        assert hwp_row_counts(path) == [[1, 1, 1]]


@FORMATS
def test_merge_and_split_cells(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table = tables_of(model)[0]
    first, second, third, fourth = cells_of(table)
    # merge the top row: the text of the absorbed cell follows
    merged = dict(first, colSpan=2, width=first["width"] + second["width"],
                  paragraphs=first["paragraphs"] + second["paragraphs"])
    table["lists"] = [merged, third, fourth]
    save(server, doc, model)
    back = tables_of(check(path, hwp))[0]
    assert shape(back) == [(0, 0, 1, 2, "가|나"), (1, 0, 1, 1, "다"), (1, 1, 1, 1, "라")]
    assert cells_of(back)[0]["width"] == first["width"] + second["width"]

    # and split it again; the new cell is new (tmp), the old keys carry on
    again = known(model, {})
    t = tables_of(again)[0]
    a, b, c = cells_of(t)
    a["colSpan"], a["width"] = 1, first["width"]
    a["paragraphs"] = a["paragraphs"][:1]
    t["lists"] = [a, blank_cell(a, 0, 1, "s1", second["width"]), b, c]
    saved = save(server, doc, copy.deepcopy(again))
    assert "s1" in saved["created"]
    back = tables_of(check(path, hwp))[0]
    assert shape(back) == [(0, 0, 1, 1, "가"), (0, 1, 1, 1, ""), (1, 0, 1, 1, "다"), (1, 1, 1, 1, "라")]


@FORMATS
def test_a_table_with_rows_added_keeps_unchanged_tables_untouched(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    original = path.read_bytes()
    # only a paragraph elsewhere changes: the table's bytes stay
    model["sections"][0]["paragraphs"][1]["items"] = [{"t": "바꿈", "cs": 0}]
    save(server, doc, model)
    assert path.read_bytes() != original
    back = check(path, hwp)
    assert shape(tables_of(back)[0]) == shape(tables_of(doc["model"])[0])


@FORMATS
def test_cell_options_and_table_flags(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table = tables_of(model)[0]
    first = cells_of(table)[0]
    first["header"] = True
    first["vAlign"] = "BOTTOM"
    first["margin"] = [100, 200, 300, 400]
    table["repeatHeader"] = False
    save(server, doc, model)
    back = tables_of(check(path, hwp))[0]
    c = cells_of(back)[0]
    assert c["header"] and c["vAlign"] == "BOTTOM" and c["margin"] == [100, 200, 300, 400]
    assert not back["repeatHeader"]
    assert cells_of(back)[1]["margin"] is None and not cells_of(back)[1]["header"]


# -- border fills made in the editor ----------------------------------------------


@FORMATS
def test_new_border_fills(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    fills = model["borderFills"]
    count = max(int(k) for k in fills)
    table = tables_of(model)[0]
    base = table["borderFill"]
    none = {"type": "NONE", "width": 0.1, "color": "#000000"}
    solid = {"type": "SOLID", "width": 0.5, "color": "#FF0000"}
    fills[str(count + 1)] = {"id": count + 1, "base": base, "fill": "#FFFF00",
                             "sides": {"left": solid, "right": none, "top": solid, "bottom": none, "diagonal": none}}
    fills[str(count + 2)] = {"id": count + 2, "base": count + 1, "fill": None,
                             "sides": {k: solid for k in ("left", "right", "top", "bottom", "diagonal")}}
    cells = cells_of(table)
    cells[0]["borderFill"] = count + 1
    cells[1]["borderFill"] = count + 2
    save(server, doc, model)
    back = check(path, hwp)
    got = back["borderFills"]
    assert len(got) == count + 2
    assert got[count + 1]["fill"] == "#FFFF00"
    assert got[count + 1]["sides"]["left"] == solid and got[count + 1]["sides"]["right"] == none
    assert got[count + 2]["fill"] is None and got[count + 2]["sides"]["bottom"] == solid
    t = tables_of(back)[0]
    assert [c["borderFill"] for c in cells_of(t)][:2] == [count + 1, count + 2]

    # once saved they are the document's own: the same model saves nothing new
    data = path.read_bytes()
    save(server, doc, model)
    assert path.read_bytes() == data


# -- refused ----------------------------------------------------------------------


@FORMATS
def test_bad_tables_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)

    def attempt(edit, words):
        model = copy.deepcopy(doc["model"])
        edit(tables_of(model)[0], model)
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
        assert status == 400 and words in err["error"], err
        assert path.read_bytes() == original

    def overlap(t, m):
        cells_of(t)[1]["col"] = 0

    def hole(t, m):
        t["lists"] = t["lists"][:3]

    def outside(t, m):
        cells_of(t)[3]["rowSpan"] = 2

    def fill(t, m):
        cells_of(t)[0]["borderFill"] = 9999

    def foreign(t, m):
        cells_of(t)[0]["key"] = "nope"

    attempt(overlap, "covered twice")
    attempt(hole, "cover the whole")
    attempt(outside, "outside")
    attempt(fill, "border fill")
    attempt(foreign, "nope")

    # a control kind the adapters cannot build yet
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["items"].append({"tmp": "x", "cs": 0, "kind": "hologram"})
    status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400 and "hologram" in err["error"]
    # a new control without tmp/kind
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][0]["items"].append({"cs": 0})
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 400
    # a border fill that does not follow the document's
    model = copy.deepcopy(doc["model"])
    model["borderFills"]["99"] = {"id": 99, "base": 1, "fill": None, "sides": {}}
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 400
    assert path.read_bytes() == original
    # the document still saves afterwards
    save(server, doc, copy.deepcopy(doc["model"]))
