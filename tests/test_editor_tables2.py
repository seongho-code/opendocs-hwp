"""Tables round 2 in the editor's model (server side): placement, margins and page break of a known table, cell
flags (protect, one line, field name), border fills with diagonals, resized columns/rows with merged cells,
tables split and joined, rows sorted (paragraphs moved between cells), and the conversions between HWPX and
HWP 5.0 keeping what was set. The browser side is in test_editor_tables2_e2e.py."""

from __future__ import annotations

import copy
import struct

import pytest

from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.hwp5_model import Hwp5Adapter
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import (FORMATS, check, known, make_file, open_doc, para, save, server, shape,  # noqa: F401
                                tables_of, text_of)


def cells_of(table: dict) -> list[dict]:
    return [c for c in table["lists"] if not c.get("caption")]


def reopen(path):
    return load(path.read_bytes()).export()


# -- placement, margins, page break ---------------------------------------------------------------


@FORMATS
def test_placement_margins_and_page_break_of_a_known_table(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    t = tables_of(model)[0]
    t["pos"].update({"textWrap": "SQUARE", "horzAlign": "RIGHT", "vertOffset": 1000, "horzRelTo": "PAGE", "flowWithText": False})
    t["outMargin"] = [100, 200, 300, 400]
    t["inMargin"] = [11, 22, 33, 44]
    t["pageBreak"] = "NONE"
    t["inline"] = False
    save(server, doc, model)
    back = tables_of(check(path, hwp))[0]
    assert back["pos"]["textWrap"] == "SQUARE" and back["pos"]["horzAlign"] == "RIGHT"
    assert back["pos"]["vertOffset"] == 1000 and back["pos"]["horzRelTo"] == "PAGE" and back["pos"]["flowWithText"] is False
    assert back["outMargin"] == [100, 200, 300, 400] and back["inMargin"] == [11, 22, 33, 44]
    assert back["pageBreak"] == "NONE" and back["inline"] is False
    # 글자처럼 취급 on again, then nothing changed: the same bytes
    model2 = copy.deepcopy(reopen(path))
    tables_of(model2)[0]["inline"] = True
    save(server, doc, model2)
    assert tables_of(check(path, hwp))[0]["inline"] is True
    data = path.read_bytes()
    save(server, doc, copy.deepcopy(reopen(path)))
    assert path.read_bytes() == data


@FORMATS
def test_bad_table_properties_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    for edit in (lambda t: t["pos"].update(textWrap="NOPE"), lambda t: t.update(outMargin=[1, 2, 3]),
                 lambda t: t.update(inMargin=[1, 2, 3, -4]), lambda t: t.update(pageBreak="MAYBE"),
                 lambda t: t.update(inline=0)):
        model = copy.deepcopy(doc["model"])
        edit(tables_of(model)[0])
        save(server, doc, model, expect=400)
    assert path.read_bytes() == original


# -- cell flags ---------------------------------------------------------------------------------


@FORMATS
def test_cell_flags(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    cells = cells_of(tables_of(model)[0])
    cells[0].update(protect=True, oneLine=True, vAlign="BOTTOM", margin=[10, 20, 30, 40])
    cells[1]["header"] = True
    cells[0]["name"] = "합계"
    save(server, doc, model)
    back = cells_of(tables_of(check(path, hwp))[0])
    assert back[0]["protect"] and back[0]["oneLine"] and back[0]["vAlign"] == "BOTTOM" and back[0]["margin"] == [10, 20, 30, 40]
    assert back[1]["header"] and not back[1]["protect"] and not back[1]["oneLine"]
    assert back[0]["name"] == "합계" and back[1]["name"] == ""
    # turned off again
    model2 = copy.deepcopy(reopen(path))
    c2 = cells_of(tables_of(model2)[0])
    c2[0].update(protect=False, oneLine=False)
    save(server, doc, model2)
    again = cells_of(tables_of(check(path, hwp))[0])
    assert not again[0]["protect"] and not again[0]["oneLine"] and again[0]["name"] == "합계"
    # another name, then none
    for name in ("합계 금액", ""):
        model3 = copy.deepcopy(reopen(path))
        cells_of(tables_of(model3)[0])[0]["name"] = name
        save(server, doc, model3)
        assert cells_of(tables_of(check(path, hwp))[0])[0]["name"] == name


def test_a_cell_name_stored_with_other_items_is_kept_not_changed():
    """The parameter set of a cell may hold more than the name (not seen so far): it stays whole, or the save is refused."""
    cell = {"row": 0, "col": 0, "rowSpan": 1, "colSpan": 1, "width": 1000, "height": 500, "borderFill": 1, "name": "가"}
    old = bytearray(Hwp5Adapter._cell_header(cell, {}, None))
    assert len(old) == 38 + 1 + 12 + 2 + 8 and Hwp5Adapter._cell_header(cell, {}, bytes(old)) == old
    struct.pack_into("<h", old, 41, 2)  # two items
    old += b"\1\x40\2\0\5\0"
    assert Hwp5Adapter._cell_header(cell, {}, bytes(old)) == old
    with pytest.raises(EditError):
        Hwp5Adapter._cell_header(cell | {"name": "나"}, {}, bytes(old))


def test_bad_cell_fields_are_refused(server, tmp_path):
    path = make_file(tmp_path, True)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    cells_of(tables_of(model)[0])[0]["name"] = "x" * 256
    save(server, doc, model, expect=400)
    model = copy.deepcopy(doc["model"])
    cells_of(tables_of(model)[0])[0]["protect"] = "yes"
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original


# -- diagonals --------------------------------------------------------------------------------


@FORMATS
def test_border_fill_with_diagonals(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    # bad flags are refused
    bad = copy.deepcopy(doc["model"])
    n = max(int(k) for k in bad["borderFills"])
    bad["borderFills"][str(n + 1)] = {"id": n + 1, "base": 1, "fill": None, "diag": {"slash": "yes"},
                                      "sides": {k: {"type": "SOLID", "width": 0.3, "color": "#0000FF"}
                                                for k in ("left", "right", "top", "bottom", "diagonal")}}
    save(server, doc, bad, expect=400)
    model = copy.deepcopy(doc["model"])
    fills = model["borderFills"]
    count = max(int(k) for k in fills)
    table = tables_of(model)[0]
    assert fills[str(table["borderFill"])]["diag"] == {"slash": False, "backSlash": False}
    solid = {"type": "SOLID", "width": 0.3, "color": "#0000FF"}
    dash = {"type": "DASH", "width": 0.2, "color": "#FF0000"}
    fills[str(count + 1)] = {"id": count + 1, "base": table["borderFill"], "fill": None, "diag": {"slash": True, "backSlash": False},
                             "sides": {"left": solid, "right": dash, "top": dash, "bottom": solid, "diagonal": dash}}
    fills[str(count + 2)] = {"id": count + 2, "base": count + 1, "fill": "#CCFFCC", "diag": {"slash": True, "backSlash": True},
                             "sides": {k: solid for k in ("left", "right", "top", "bottom", "diagonal")}}
    cells = cells_of(table)
    cells[0]["borderFill"], cells[3]["borderFill"] = count + 1, count + 2
    save(server, doc, model)
    back = check(path, hwp)
    got = back["borderFills"]
    assert got[count + 1]["diag"] == {"slash": True, "backSlash": False} and got[count + 1]["sides"]["diagonal"] == dash
    assert got[count + 2]["diag"] == {"slash": True, "backSlash": True} and got[count + 2]["fill"] == "#CCFFCC"
    assert got[count + 1]["sides"]["left"] == solid and got[count + 1]["sides"]["right"] == dash
    # a fill made from a base that had the diagonals can switch them off
    model2 = copy.deepcopy(back)
    model2["borderFills"][count + 3] = {"id": count + 3, "base": count + 2, "fill": None, "diag": {"slash": False, "backSlash": False},
                                        "sides": {k: solid for k in ("left", "right", "top", "bottom", "diagonal")}}
    save(server, doc, model2)
    assert check(path, hwp)["borderFills"][count + 3]["diag"] == {"slash": False, "backSlash": False}


# -- resized columns and rows ---------------------------------------------------------------------


@FORMATS
def test_resized_columns_and_rows_with_a_merged_cell_are_saved_exactly(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    t = tables_of(model)[0]
    cells = cells_of(t)
    # three columns: merge the first row's two cells, then set widths 2000 / 5000 and heights 700 / 1500
    cells[0].update(colSpan=2, width=cells[0]["width"] + cells[1]["width"])
    t["lists"].remove(cells[1])
    t["cols"] = 2
    widths = [2345, 6789]
    heights = [777, 1999]
    top, left, right = cells_of(t)[0], cells_of(t)[1], cells_of(t)[2]
    top["width"] = sum(widths)
    left["width"], right["width"] = widths
    top["height"] = heights[0]
    left["height"] = right["height"] = heights[1]
    t["width"], t["height"] = sum(widths), sum(heights)
    save(server, doc, model)
    back = tables_of(check(path, hwp))[0]
    assert (back["width"], back["height"]) == (sum(widths), sum(heights))
    got = sorted((c["row"], c["col"], c["colSpan"], c["width"], c["height"]) for c in cells_of(back))
    assert got == [(0, 0, 2, sum(widths), 777), (1, 0, 1, 2345, 1999), (1, 1, 1, 6789, 1999)]


# -- split, join, sort ----------------------------------------------------------------------------


def split_model(model: dict, host_index: int = 1) -> tuple[dict, dict]:
    """What tables.js splitTableAt makes of the first table: the top (its cells keep their keys), the bottom
    (new cells, their paragraphs keep their keys) in a paragraph of its own after the table's."""
    paras = model["sections"][0]["paragraphs"]
    at = next(i for i, p in enumerate(paras) if any(it.get("kind") == "table" for it in p["items"]))
    top = paras[at]["items"][0]
    cells = cells_of(top)
    lower = [c for c in cells if c["row"] >= 1]
    top["lists"] = [c for c in cells if c["row"] < 1]
    top["rows"], top["height"] = 1, top["height"] // 2
    bottom = {k: v for k, v in top.items() if k not in ("c", "lists")}
    bottom.update(tmp="bt", rows=1, lists=[])
    for k, c in enumerate(lower):
        nc = {key: v for key, v in c.items() if key != "key"}
        nc.update(tmp=f"bc{k}", row=0)
        bottom["lists"].append(nc)
    host = para(tmp="bh")
    host["items"] = [bottom]
    paras.insert(at + 1, host)
    return top, bottom


@FORMATS
def test_split_and_join_tables_keep_the_texts(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    split_model(model)
    saved = save(server, doc, model)
    back = check(path, hwp)
    tabs = tables_of(back)
    assert [shape(t) for t in tabs] == [[(0, 0, 1, 1, "가"), (0, 1, 1, 1, "나")], [(0, 0, 1, 1, "다"), (0, 1, 1, 1, "라")]]
    assert [t["rows"] for t in tabs] == [1, 1]
    # the file reads back with the same texts after saving again from the reopened model
    data = path.read_bytes()
    model2 = known(model, saved["created"])
    save(server, doc, copy.deepcopy(model2))
    assert path.read_bytes() == data

    # join them again (tables.js joinTables): the second table's cells become new cells of the first
    paras = model2["sections"][0]["paragraphs"]
    idx = [i for i, p in enumerate(paras) if any(it.get("kind") == "table" for it in p["items"])]
    a, b = paras[idx[0]]["items"][0], paras[idx[1]]["items"][0]
    for k, c in enumerate(cells_of(b)):
        nc = {key: v for key, v in c.items() if key != "key"}
        nc.update(tmp=f"j{k}", row=1)
        a["lists"].append(nc)
    a["rows"], a["height"] = 2, a["height"] + b["height"]
    del paras[idx[1]]
    save(server, doc, model2)
    joined = tables_of(check(path, hwp))
    assert len(joined) == 1 and joined[0]["rows"] == 2
    assert shape(joined[0]) == [(0, 0, 1, 1, "가"), (0, 1, 1, 1, "나"), (1, 0, 1, 1, "다"), (1, 1, 1, 1, "라")]


@FORMATS
def test_sorted_rows_move_paragraphs_between_cells(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    cells = cells_of(tables_of(model)[0])
    first, second = cells[0], cells[2]  # the first column, rows 0 and 1
    first["paragraphs"], second["paragraphs"] = second["paragraphs"], first["paragraphs"]
    third, fourth = cells[1], cells[3]
    third["paragraphs"], fourth["paragraphs"] = fourth["paragraphs"], third["paragraphs"]
    save(server, doc, model)
    back = tables_of(check(path, hwp))[0]
    assert shape(back) == [(0, 0, 1, 1, "다"), (0, 1, 1, 1, "라"), (1, 0, 1, 1, "가"), (1, 1, 1, 1, "나")]
    # saved again from the reopened model without changes: same bytes
    data = path.read_bytes()
    save(server, doc, copy.deepcopy(reopen(path)))
    assert path.read_bytes() == data


# -- text written by a formula ------------------------------------------------------------------


@FORMATS
def test_a_formula_result_is_plain_text_in_a_cell(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    cell = cells_of(tables_of(model)[0])[3]
    cell["paragraphs"][0]["items"] = [{"t": "1,234.5", "cs": cell["paragraphs"][0]["items"][0]["cs"]}]
    save(server, doc, model)
    assert text_of(cells_of(tables_of(check(path, hwp))[0])[3]) == "1,234.5"


# -- conversions ---------------------------------------------------------------------------------


def props_of(table: dict) -> dict:
    cells = cells_of(table)
    return {"pageBreak": table["pageBreak"], "inMargin": table["inMargin"], "outMargin": table["outMargin"],
            "textWrap": table["pos"]["textWrap"], "protect": [c["protect"] for c in cells], "oneLine": [c["oneLine"] for c in cells]}


@FORMATS
def test_what_was_set_survives_the_conversion_between_the_formats(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    t = tables_of(model)[0]
    t["pos"]["textWrap"] = "SQUARE"
    t["outMargin"], t["inMargin"], t["pageBreak"] = [100, 200, 300, 400], [11, 22, 33, 44], "TABLE"
    cells = cells_of(t)
    cells[0].update(protect=True, oneLine=True)
    fills = model["borderFills"]
    count = max(int(k) for k in fills)
    line = {"type": "SOLID", "width": 0.3, "color": "#0000FF"}
    fills[str(count + 1)] = {"id": count + 1, "base": t["borderFill"], "fill": None, "diag": {"slash": True, "backSlash": True},
                             "sides": {k: line for k in ("left", "right", "top", "bottom", "diagonal")}}
    cells[1]["borderFill"] = count + 1
    save(server, doc, model)
    want = props_of(tables_of(reopen(path))[0])
    assert want["protect"][0] and want["oneLine"][0]

    data = path.read_bytes()
    converted = convert(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(converted) if hwp else validate_hwp(converted)) == []
    other = load(converted).export()
    got = tables_of(other)[0]
    assert props_of(got) == want
    assert other["borderFills"][cells_of(got)[1]["borderFill"]]["diag"] == {"slash": True, "backSlash": True}
