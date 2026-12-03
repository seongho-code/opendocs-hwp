"""Tables round 3 (server side and the JS engine through node): 표 마당 presets, 표 자동 채우기, 뒤집기와 행/열 바꾸기, 자릿점과
소수점 자리 맞춤, 표로 차트 만들기. The browser code (js/tables3.js, the code the editor calls) produces the changed model, the
server saves it as an ordinary table / border fills / char shapes / chart, and the files are read back, validated and converted.
The browser side is in test_editor_table3_e2e.py."""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_ole import oles_of
from test_editor_server import request
from test_editor_tables import FORMATS, check, open_doc, save, server, shape, tables_of, text_of  # noqa: F401

NODE = shutil.which("node")
TESTS = Path(__file__).parent
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
needs_samples = pytest.mark.skipif(not SAMPLES or NODE is None, reason="OPENDOCS_HWP_SAMPLES or node missing")
pytestmark = needs_node

DATA = [["구분", "1월", "2월"], ["가", "1234567", "2000"], ["나", "-1234.5", "30"], ["합계", "12", "4"]]


def run_ops(model: dict, ops: list[dict], tmp_path: Path) -> tuple[dict, list]:
    """The model after the table operations of tables3.js (what the editor would send) and each operation's result."""
    src = tmp_path / "ops.json"
    src.write_text(json.dumps({"model": model, "ops": ops}))
    run = subprocess.run([NODE, str(TESTS / "table3_apply.mjs"), str(src)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout)
    for sec in out["model"]["sections"]:
        for p in sec["paragraphs"]:
            for it in p["items"]:
                if str(it.get("c", "")).startswith("~"):  # new controls are sent without the screen-only key
                    del it["c"]
    out["model"]["borderFills"] = {int(k): v for k, v in out["model"]["borderFills"].items()}
    return out["model"], out["results"]


def make_file(tmp_path: Path, hwp: bool, name: str = "t3", data=DATA, merges=()) -> Path:
    doc = HwpxDocument()
    doc.add_paragraph("앞")
    doc.add_table(len(data), len(data[0]), data=data)
    doc.add_paragraph("끝")
    path = tmp_path / (name + (".hwp" if hwp else ".hwpx"))
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    return path


def merge(table: dict, r0: int, c0: int, r1: int, c1: int) -> None:
    """The cells of the rectangle merged into its top left cell (as the editor does)."""
    cells = [c for c in table["lists"] if not c.get("caption")]
    inside = [c for c in cells if r0 <= c["row"] <= r1 and c0 <= c["col"] <= c1]
    first = next(c for c in inside if c["row"] == r0 and c["col"] == c0)
    first["rowSpan"], first["colSpan"] = r1 - r0 + 1, c1 - c0 + 1
    first["width"] = sum(c["width"] for c in inside if c["row"] == r0)
    first["height"] = sum(c["height"] for c in inside if c["col"] == c0)
    gone = {id(c) for c in inside if c is not first}
    table["lists"] = [lst for lst in table["lists"] if id(lst) not in gone]


def reopen(path: Path) -> dict:
    return load(path.read_bytes()).export()


def cells_of(t: dict) -> list[dict]:
    return [c for c in t["lists"] if not c.get("caption")]


def grid(t: dict) -> list[list[str]]:
    out = [[""] * t["cols"] for _ in range(t["rows"])]
    for c in cells_of(t):
        out[c["row"]][c["col"]] = text_of(c)
    return out


def edit_and_save(server, path: Path, hwp: bool, ops: list[dict], tmp_path: Path, *, setup=None):
    """Open `path`, apply the operations, save. -> (saved model, results)."""
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    if setup:
        setup(model)
    model, results = run_ops(model, ops, tmp_path)
    if all(r is True for r in results):
        save(server, doc, model)
    return check(path, hwp), results


def merged_file(server, tmp_path: Path, hwp: bool, merges, name="m", data=DATA) -> Path:
    path = make_file(tmp_path, hwp, name, data)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    for m in merges:
        merge(tables_of(model)[0], *m)
    save(server, doc, model)
    return path


# -- the JS engine --------------------------------------------------------------------


def test_the_series_number_formats_and_chart_data_of_the_engine():
    run = subprocess.run([NODE, str(TESTS / "table3_check.mjs")], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-2000:]
    r = json.loads(run.stdout)
    assert r["num"] == ["3", "4", "5"] and r["num10"] == ["30", "40", "50"] and r["dec"] == ["2.5", "3.0", "3.5"]
    assert r["single"] == ["6", "7", "8"] and r["neg"] == ["-6", "-8"] and r["comma"] == ["3,000", "4,000"]
    assert r["text"] == ["2번", "3번", "4번"] and r["jang"] == ["제3장", "제4장", "제5장"] and r["pad"] == ["002", "003", "004"]
    assert r["days"] == ["화", "수", "목", "금", "토", "일", "월", "화"] and r["daysLong"] == ["일요일", "월요일", "화요일"]
    assert r["months"] == ["12월", "1월", "2월", "3월"] and r["quarters"] == ["4분기", "1분기", "2분기", "3분기"]
    assert r["ganji"] == ["계", "갑", "을"] and r["circled"] == ["③", "④", "⑤"] and r["upper"] == ["C", "D", "E"]
    assert r["lower"] == ["y", "z", "a"] and r["roman"] == ["III", "IV", "V"] and r["romanLower"] == ["v", "vi"]
    assert r["date"] == ["2026-01-02", "2026-01-03", "2026-01-04"]
    assert r["dateEnd"] == ["2026.2.1", "2026.2.2", "2026.2.3"]  # a month end rolls over
    assert r["dateMonthEnd"] == ["2026-03-31", "2026-04-30", "2026-05-31"]  # two month ends: a month step to the month end
    assert r["dateMonth"] == ["2026-03-15", "2026-04-15", "2026-05-15"] and r["dateWeek"][0] == "2026-01-15"
    assert r["dateKo"] == ["2026년 12월 31일", "2027년 1월 1일", "2027년 1월 2일"] and r["leap"] == ["2028-02-29", "2028-03-01"]
    assert r["plainText"] == ["합계"] * 3 and r["cycle"] == ["가", "합계", "가", "합계"] and r["user"] == ["대", "소", "중", "대"]
    assert r["fillDown"] == [["1", "월", ""], ["2", "화", ""], ["3", "수", ""], ["4", "목", ""]]
    assert r["fillRight"][2] == ["3", "4", "5", "6"] and r["fillRight"][0] == ["a1", "a2", "a3", "a4"] and r["fillAuto"][0] == "right"
    assert r["fillEmpty"] == ["1", "2", "x", "4"] and r["fillAll"] == ["1", "2", "3", "4"]
    assert r["fillNoSeed"] and r["fillOne"]
    assert r["fmt"][:3] == ["1,234,567", "-1,234.5", "1234567"] and r["fmt"][3] is None and r["fmt"][4] == "₩1,234,567원"
    assert r["fmt"][5] == "(1,234)" and r["fmt"][7] is None and r["fmt"][8] is None and r["fmt"][9] is None
    assert r["fmt"][10:14] == ["1234.50", "1234.6", "0.01", "3"] and r["fmt"][15] == "0.00" and r["fmt"][18] == "10.00"
    assert r["chart"]["categories"] == ["x", "y"] and r["chart"]["series"][1]["values"] == [2.5, None]
    assert r["chartRow"]["categories"] == ["A", "B"] and r["chartBad"].startswith("숫자가 아닌 값")
    assert r["chartSmall"] and r["chartEmpty"] and r["lists"][1] == "!" and r["lists"][2] == "!"
    assert r["zebra"] == ["#d9d9d9", None, "#f2f2f2", None, "#f2f2f2"] and len(r["presets"]) >= 10


# -- 표 마당 ------------------------------------------------------------------------------


def side(m: dict, cell: dict, name: str) -> dict:
    return m["borderFills"][cell["borderFill"]]["sides"][name]


@FORMATS
def test_a_preset_is_written_as_cell_border_fills_and_bold(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    m, res = edit_and_save(server, path, hwp, [{"op": "preset", "id": "head-shade"}], tmp_path)
    assert res == [True]
    t = tables_of(m)[0]
    by = {(c["row"], c["col"]): c for c in cells_of(t)}
    for q in range(3):
        head, body = by[0, q], by[2, q]
        assert (m["borderFills"][head["borderFill"]]["fill"] or "").lower() == "#e7e6e6"
        assert m["borderFills"][body["borderFill"]]["fill"] is None
        assert side(m, head, "bottom")["width"] == 0.4 and side(m, body, "bottom")["width"] == 0.12
        assert side(m, head, "top")["width"] == 0.4  # the outer line
        assert m["charShapes"][head["paragraphs"][0]["items"][0]["cs"]]["bold"] is True
        assert m["charShapes"][body["paragraphs"][0]["items"][0]["cs"]]["bold"] is False
    # the end-of-paragraph shape follows too, so what is typed into an empty header cell is bold
    assert m["charShapes"][by[0, 0]["paragraphs"][0]["ecs"]]["bold"] is True
    # saved again without a change: the same bytes
    data = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, copy.deepcopy(doc["model"]))
    assert path.read_bytes() == data


@FORMATS
def test_every_preset_with_every_part_on_is_saved_and_valid(server, tmp_path, hwp):
    from_js = subprocess.run([NODE, str(TESTS / "table3_check.mjs")], capture_output=True, text=True, timeout=60)
    ids = json.loads(from_js.stdout)["presets"]
    assert len(ids) >= 10
    all_on = dict(header=True, firstCol=True, lastRow=True, lastCol=True, bandRows=True, bandCols=True, text=True)
    for k, pid in enumerate(ids):
        path = make_file(tmp_path, hwp, f"p{k}")
        m, res = edit_and_save(server, path, hwp, [{"op": "preset", "id": pid, "opts": all_on}], tmp_path)
        assert res == [True], pid
        t = tables_of(m)[0]
        assert {c["borderFill"] for c in cells_of(t)}  # every cell has a valid border fill (the validator checked the ids)


@FORMATS
def test_preset_lines_double_outer_no_inner_verticals_and_three_rules(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "a")
    m, _ = edit_and_save(server, path, hwp, [{"op": "preset", "id": "double-outer"}], tmp_path)
    by = {(c["row"], c["col"]): c for c in cells_of(tables_of(m)[0])}
    assert side(m, by[0, 0], "left")["type"] == "DOUBLE_SLIM" and side(m, by[3, 2], "bottom")["type"] == "DOUBLE_SLIM"
    assert side(m, by[1, 1], "left")["type"] == "SOLID" and side(m, by[1, 1], "left")["width"] == 0.12
    path = make_file(tmp_path, hwp, "b")
    m, _ = edit_and_save(server, path, hwp, [{"op": "preset", "id": "no-vlines"}], tmp_path)
    by = {(c["row"], c["col"]): c for c in cells_of(tables_of(m)[0])}
    assert side(m, by[1, 1], "left")["type"] == "NONE" and side(m, by[1, 0], "left")["type"] == "NONE"
    assert side(m, by[1, 1], "top")["type"] == "SOLID"
    path = make_file(tmp_path, hwp, "c")
    m, _ = edit_and_save(server, path, hwp, [{"op": "preset", "id": "three-rules", "opts": {"lastRow": True}}], tmp_path)
    by = {(c["row"], c["col"]): c for c in cells_of(tables_of(m)[0])}
    assert side(m, by[0, 1], "top")["width"] == 0.5 and side(m, by[0, 1], "bottom")["width"] == 0.25
    assert side(m, by[1, 1], "bottom")["type"] == "NONE" and side(m, by[2, 1], "bottom")["width"] == 0.25
    assert side(m, by[3, 1], "bottom")["width"] == 0.5


@FORMATS
def test_a_preset_on_a_table_with_merged_cells_and_the_accent_colour(server, tmp_path, hwp):
    path = merged_file(server, tmp_path, hwp, [(1, 1, 2, 1)])
    m, _ = edit_and_save(server, path, hwp, [{"op": "preset", "id": "accent", "opts": {"accent": "#c00000", "bandRows": True}}], tmp_path)
    t = tables_of(m)[0]
    big = next(c for c in cells_of(t) if c["rowSpan"] == 2)
    assert side(m, big, "top")["color"].lower() == "#c00000" and side(m, big, "top")["width"] == 0.5  # under the header row
    assert side(m, big, "bottom")["width"] == 0.12  # the merged cell ends above the last row: an inner line
    head = next(c for c in cells_of(t) if c["row"] == 0 and c["col"] == 0)
    assert m["borderFills"][head["borderFill"]]["fill"] is not None


@FORMATS
def test_the_preset_conversion_between_the_formats(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    m, _ = edit_and_save(server, path, hwp, [{"op": "preset", "id": "total", "opts": {"lastRow": True}}], tmp_path)
    data = path.read_bytes()
    converted = convert(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(converted) if hwp else validate_hwp(converted)) == []
    other = load(converted).export()

    def look(model):
        t = tables_of(model)[0]
        return sorted((c["row"], c["col"], (model["borderFills"][c["borderFill"]]["fill"] or "").lower(),
                       model["borderFills"][c["borderFill"]]["sides"]["bottom"]["type"],
                       model["borderFills"][c["borderFill"]]["sides"]["top"]["type"],
                       model["charShapes"][c["paragraphs"][0]["items"][0]["cs"]]["bold"]) for c in cells_of(t))
    assert look(other) == look(m)


# -- 표 자동 채우기 -------------------------------------------------------------------------


@FORMATS
def test_fill_series_down_right_and_user_lists(server, tmp_path, hwp):
    data = [["1", "월", "2026-01-01", "1번"], ["2", "", "", ""], ["", "", "", ""], ["", "", "", ""]]
    path = make_file(tmp_path, hwp, "f", data)
    m, res = edit_and_save(server, path, hwp, [{"op": "fill", "rect": {"r0": 0, "c0": 0, "r1": 3, "c1": 3}}], tmp_path)
    assert res == [True]
    assert grid(tables_of(m)[0]) == [["1", "월", "2026-01-01", "1번"], ["2", "화", "2026-01-02", "2번"], ["3", "수", "2026-01-03", "3번"], ["4", "목", "2026-01-04", "4번"]]
    path = make_file(tmp_path, hwp, "g", [["10", "20", "", ""], ["", "", "", ""], ["가", "", "", ""]])
    m, res = edit_and_save(server, path, hwp, [{"op": "fill", "rect": {"r0": 0, "c0": 0, "r1": 2, "c1": 3}, "opts": {"direction": "right"}}], tmp_path)
    assert grid(tables_of(m)[0]) == [["10", "20", "30", "40"], ["", "", "", ""], ["가", "나", "다", "라"]]


@FORMATS
def test_fill_series_keeps_text_formatting_and_merged_cells_valid(server, tmp_path, hwp):
    path = merged_file(server, tmp_path, hwp, [(2, 0, 3, 0)], data=[["1", "x"], ["2", "x"], ["", "x"], ["", "x"]])
    m, res = edit_and_save(server, path, hwp, [{"op": "fill", "rect": {"r0": 0, "c0": 0, "r1": 3, "c1": 0}}], tmp_path)
    assert res == [True]
    t = tables_of(m)[0]
    merged = next(c for c in cells_of(t) if c["rowSpan"] == 2)
    assert text_of(merged) == "3"  # the merged cell is one cell of the series
    cs = merged["paragraphs"][0]["items"][0]["cs"]
    assert m["charShapes"][cs] is not None


# -- 뒤집기, 행/열 바꾸기 -----------------------------------------------------------------


def shape_of(t: dict):
    return sorted((c["row"], c["col"], c["rowSpan"], c["colSpan"], text_of(c)) for c in cells_of(t))


@FORMATS
def test_flip_left_right_and_top_bottom_with_a_merged_cell(server, tmp_path, hwp):
    data = [["a", "b", "c"], ["d", "e", "f"], ["g", "h", "i"]]
    path = merged_file(server, tmp_path, hwp, [(0, 0, 0, 1), (1, 2, 2, 2)], data=data)
    before = tables_of(reopen(path))[0]
    m, res = edit_and_save(server, path, hwp, [{"op": "turn", "kind": "h"}], tmp_path)
    assert res == [True]
    t = tables_of(m)[0]
    got = {(c["row"], c["col"]): (c["rowSpan"], c["colSpan"], text_of(c)) for c in cells_of(t)}
    assert got[0, 1] == (1, 2, "a") and got[0, 0] == (1, 1, "c") and got[1, 0] == (2, 1, "f") and got[1, 2] == (1, 1, "d")
    assert t["width"] == before["width"]
    m, res = edit_and_save(server, path, hwp, [{"op": "turn", "kind": "v"}], tmp_path)
    got = {(c["row"], c["col"]): (c["rowSpan"], c["colSpan"], text_of(c)) for c in cells_of(tables_of(m)[0])}
    assert got[2, 1] == (1, 2, "a") and got[2, 0] == (1, 1, "c") and got[0, 0] == (2, 1, "f") and got[0, 2] == (1, 1, "g")


@FORMATS
def test_flip_swaps_the_border_sides_with_the_cells(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "s", [["a", "b"], ["c", "d"]])

    def setup(model):
        fills = model["borderFills"]
        n = max(int(k) for k in fills) + 1
        t = tables_of(model)[0]
        line = {"type": "SOLID", "width": 0.5, "color": "#FF0000"}
        base = fills[t["borderFill"]] if t["borderFill"] in fills else fills[str(t["borderFill"])]
        fills[n] = {"id": n, "base": t["borderFill"], "fill": None, "diag": {"slash": False, "backSlash": False},
                    "sides": {**base["sides"], "left": line}}
        cells_of(t)[0]["borderFill"] = n
    m, res = edit_and_save(server, path, hwp, [{"op": "turn", "kind": "h"}], tmp_path, setup=setup)
    cell = next(c for c in cells_of(tables_of(m)[0]) if text_of(c) == "a")
    assert (cell["row"], cell["col"]) == (0, 1)
    assert side(m, cell, "right")["color"].lower() == "#ff0000" and side(m, cell, "left")["color"].lower() != "#ff0000"


@FORMATS
def test_transpose_swaps_rows_and_columns_with_merged_cells(server, tmp_path, hwp):
    data = [["a", "b", "c", "d"], ["e", "f", "g", "h"], ["i", "j", "k", "l"]]
    path = merged_file(server, tmp_path, hwp, [(0, 1, 0, 2), (1, 0, 2, 0)], data=data)
    m, res = edit_and_save(server, path, hwp, [{"op": "turn", "kind": "t"}], tmp_path)
    assert res == [True]
    t = tables_of(m)[0]
    assert (t["rows"], t["cols"]) == (4, 3)
    got = {(c["row"], c["col"]): (c["rowSpan"], c["colSpan"], text_of(c)) for c in cells_of(t)}
    assert got[0, 0] == (1, 1, "a") and got[1, 0] == (2, 1, "b") and got[0, 1] == (1, 2, "e") and got[3, 0][2] == "d"
    assert got[1, 0][:2] == (2, 1) and got[0, 1][:2] == (1, 2)
    assert sum(c["width"] for c in cells_of(t) if c["row"] == 0) == t["width"]
    # twice is the original table
    m2, _ = edit_and_save(server, path, hwp, [{"op": "turn", "kind": "t"}], tmp_path)
    assert shape_of(tables_of(m2)[0]) == shape_of(tables_of(reopen(path))[0])
    assert (tables_of(m2)[0]["rows"], tables_of(m2)[0]["cols"]) == (3, 4)


@FORMATS
def test_a_block_flip_that_would_break_a_merged_cell_is_refused(server, tmp_path, hwp):
    data = [["a", "b", "c"], ["d", "e", "f"], ["g", "h", "i"]]
    path = merged_file(server, tmp_path, hwp, [(0, 0, 0, 1)], data=data)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    # the block (rows 0-1, columns 0-2) has the merge a|b on the left only: mirrored it would need one on the right
    _, res = run_ops(model, [{"op": "turn", "kind": "h", "rect": {"r0": 0, "c0": 0, "r1": 1, "c1": 2}}], tmp_path)
    assert isinstance(res[0], dict) and "합친 셀" in res[0]["error"]
    # a block of single cells is turned by itself, contents and formatting swapping places
    m, res = run_ops(model, [{"op": "turn", "kind": "h", "rect": {"r0": 2, "c0": 0, "r1": 2, "c1": 2}}], tmp_path)
    assert res == [True]
    save(server, doc, m)
    assert grid(tables_of(check(path, hwp))[0])[2] == ["i", "h", "g"]
    # transposing a block needs a square one
    _, res = run_ops(model, [{"op": "turn", "kind": "t", "rect": {"r0": 1, "c0": 0, "r1": 2, "c1": 2}}], tmp_path)
    assert "줄 수와 칸 수가 같은" in res[0]["error"]
    m, res = run_ops(copy.deepcopy(doc["model"]), [{"op": "turn", "kind": "t", "rect": {"r0": 1, "c0": 0, "r1": 2, "c1": 1}}], tmp_path)
    assert res == [True]


@FORMATS
def test_turned_tables_survive_the_conversion(server, tmp_path, hwp):
    data = [["a", "b", "c"], ["d", "e", "f"]]
    path = merged_file(server, tmp_path, hwp, [(0, 1, 0, 2)], data=data)
    m, _ = edit_and_save(server, path, hwp, [{"op": "turn", "kind": "t"}], tmp_path)
    converted = convert(path.read_bytes()) if hwp else hwpx_to_hwp(path.read_bytes())
    assert (validate_hwpx(converted) if hwp else validate_hwp(converted)) == []
    assert shape_of(tables_of(load(converted).export())[0]) == shape_of(tables_of(m)[0])


# -- 자릿점, 소수점 -------------------------------------------------------------------------


@FORMATS
def test_commas_and_decimals(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "n", [["1234567", "-1234.5", "₩9876원"], ["12", "abc", "1,234,567"]])
    m, res = edit_and_save(server, path, hwp, [{"op": "numfmt", "opts": {"commas": "add"}}], tmp_path)
    assert res == [True]
    assert grid(tables_of(m)[0]) == [["1,234,567", "-1,234.5", "₩9,876원"], ["12", "abc", "1,234,567"]]
    m, _ = edit_and_save(server, path, hwp, [{"op": "numfmt", "opts": {"commas": "remove", "decimals": 2}, "rect": {"r0": 0, "c0": 0, "r1": 0, "c1": 1}}], tmp_path)
    assert grid(tables_of(m)[0])[0] == ["1234567.00", "-1234.50", "₩9,876원"]


# -- 표로 차트 만들기 ---------------------------------------------------------------------------


def chart_data_table():
    return [["", "A", "B"], ["x", "1", "2.5"], ["y", "3", ""]]


@FORMATS
def test_a_chart_from_a_table_is_saved_after_the_table(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "c", chart_data_table())
    m, res = edit_and_save(server, path, hwp, [{"op": "chart", "type": "line", "title": "표 차트"}], tmp_path)
    assert res == [True]
    (ole,) = oles_of(m)
    c = ole["chart"]
    assert (c["type"], c["title"], c["categories"]) == ("line", "표 차트", ["x", "y"])
    assert [(s["name"], s["values"]) for s in c["series"]] == [("A", [1, 3]), ("B", [2.5, None])]
    paras = m["sections"][0]["paragraphs"]
    at = next(i for i, p in enumerate(paras) if any(it.get("kind") == "table" for it in p["items"]))
    assert any(it.get("kind") == "ole" for it in paras[at + 1]["items"])  # the paragraph right after the table's
    data = path.read_bytes()
    converted = convert(data) if hwp else hwpx_to_hwp(data)
    assert (validate_hwpx(converted) if hwp else validate_hwp(converted)) == []
    (ole2,) = oles_of(load(converted).export())
    assert ole2["chart"]["categories"] == ["x", "y"] and [s["values"] for s in ole2["chart"]["series"]] == [[1, 3], [2.5, None]]


@FORMATS
def test_pie_and_by_row_charts_and_refused_data(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp, "p", chart_data_table())
    m, res = edit_and_save(server, path, hwp, [{"op": "chart", "type": "pie", "opts": {"byRow": True}}], tmp_path)
    (ole,) = oles_of(m)
    assert ole["chart"]["type"] == "pie" and len(ole["chart"]["series"]) == 1 and ole["chart"]["categories"] == ["A", "B"]
    doc = open_doc(server, make_file(tmp_path, hwp, "q", [["", "A"], ["x", "abc"]]))
    _, res = run_ops(copy.deepcopy(doc["model"]), [{"op": "chart"}], tmp_path)
    assert "숫자가 아닌 값" in res[0]["error"]
    _, res = run_ops(copy.deepcopy(doc["model"]), [{"op": "chart", "rect": {"r0": 0, "c0": 0, "r1": 0, "c1": 1}}], tmp_path)
    assert res[0]["error"]  # a block of one row has nothing to chart


# -- bad input is a 400 ----------------------------------------------------------------------


@FORMATS
@pytest.mark.parametrize("change", ["overlap", "unknown fill", "size swapped", "bad side", "chart text", "chart pie two", "bad char shape", "span out"])
def test_bad_results_are_refused_and_the_next_save_still_works(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model, _ = run_ops(copy.deepcopy(doc["model"]), [{"op": "chart", "type": "col"}, {"op": "preset", "id": "head-shade"},
                                                     {"op": "turn", "kind": "h"}], tmp_path)
    t = tables_of(model)[0]
    cells = cells_of(t)
    if change == "overlap":
        cells[1]["col"] = cells[0]["col"]
        cells[1]["row"] = cells[0]["row"]
    elif change == "unknown fill":
        cells[0]["borderFill"] = 9999
    elif change == "size swapped":
        t["rows"], t["cols"] = t["cols"], t["rows"]
    elif change == "bad side":
        nid = max(model["borderFills"])
        model["borderFills"][nid]["sides"]["left"] = {"type": "WAVY", "width": 0.12, "color": "#000000"}
    elif change == "chart text":
        oles_of(model)[0]["chart"]["series"][0]["values"][0] = "abc"
    elif change == "chart pie two":
        oles_of(model)[0]["chart"]["type"] = "pie"
    elif change == "bad char shape":
        model["charShapes"][-1]["size"] = "big"
    elif change == "span out":
        cells[0]["colSpan"] = 99
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 400, (change, body)
    assert path.read_bytes() == original
    good, _ = run_ops(copy.deepcopy(doc["model"]), [{"op": "preset", "id": "zebra"}], tmp_path)
    save(server, doc, good)
    check(path, hwp)


# -- randomized: any table, any chain of the operations, then bad values ----------------------------------


def random_table(rng, rows: int, cols: int) -> list:
    """Non-overlapping merge rectangles (r0, c0, r1, c1) inside a rows x cols table."""
    taken, out = set(), []
    for _ in range(rng.randint(0, 4)):
        r0, c0 = rng.randrange(rows), rng.randrange(cols)
        r1, c1 = min(rows - 1, r0 + rng.randint(0, 2)), min(cols - 1, c0 + rng.randint(0, 2))
        spots = {(r, c) for r in range(r0, r1 + 1) for c in range(c0, c1 + 1)}
        if len(spots) > 1 and not spots & taken:
            taken |= spots
            out.append((r0, c0, r1, c1))
    return out


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_random_tables_and_operation_chains_save_or_say_no(server, tmp_path, hwp):
    import random

    ids = json.loads(subprocess.run([NODE, str(TESTS / "table3_check.mjs")], capture_output=True, text=True, timeout=60).stdout)["presets"]
    for seed in range(10):
        rng = random.Random(seed * 7 + (3 if hwp else 0))
        rows, cols = rng.randint(1, 6), rng.randint(1, 6)
        data = [[rng.choice(["", "1", "2", "월", "1번", "2026-01-31", "1234", "-5.5", "x"]) for _ in range(cols)] for _ in range(rows)]
        path = make_file(tmp_path, hwp, f"r{seed}", data)
        doc = open_doc(server, path)
        model = copy.deepcopy(doc["model"])
        for m in random_table(rng, rows, cols):
            merge(tables_of(model)[0], *m)
        save(server, doc, model)
        doc = open_doc(server, path)
        ops = []
        for _ in range(rng.randint(2, 6)):
            r0, c0 = rng.randrange(rows), rng.randrange(cols)
            rect = {"r0": r0, "c0": c0, "r1": rng.randrange(r0, rows), "c1": rng.randrange(c0, cols)}
            ops.append(rng.choice([
                {"op": "preset", "id": rng.choice(ids), "opts": {"lastRow": rng.random() < .5, "bandCols": rng.random() < .5, "firstCol": rng.random() < .5}},
                {"op": "turn", "kind": rng.choice("hvt"), "rect": rect if rng.random() < .5 else None},
                {"op": "fill", "rect": rect, "opts": {"mode": rng.choice(["empty", "all"]), "direction": rng.choice(["auto", "down", "right"])}},
                {"op": "numfmt", "opts": {"commas": rng.choice(["add", "remove", None]), "decimals": rng.choice([None, 0, 2])}},
                {"op": "chart", "type": rng.choice(["col", "pie", "line"]), "opts": {"byRow": rng.random() < .5}},
            ]))
        model, results = run_ops(copy.deepcopy(doc["model"]), ops, tmp_path)
        assert all(r is True or (isinstance(r, dict) and r.get("error")) for r in results), (seed, results)
        save(server, doc, model)  # whatever worked is a valid document
        back = check(path, hwp)
        t = tables_of(back)[0]
        owned = sum(c["rowSpan"] * c["colSpan"] for c in cells_of(t))
        assert owned == t["rows"] * t["cols"], seed
        # now damage numbers of the table, the border fills and the chart: a 400 or a save, never a 500
        for _ in range(6):
            bad = copy.deepcopy(model)
            tb = tables_of(bad)[0]
            cell = rng.choice(cells_of(tb))
            what = rng.choice(["row", "col", "rowSpan", "colSpan", "borderFill", "width", "vAlign", "rows", "cols", "cs"])
            value = rng.choice([-1, 0, 10**9, 1.5, "x", None, [], True])
            if what in ("rows", "cols"):
                tb[what] = value
            elif what == "cs":
                cell["paragraphs"][0]["ecs"] = value
            else:
                cell[what] = value
            status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": bad})
            assert status in (200, 400), (seed, what, value, status, body)
            if status == 200:  # the damage happened to be valid: put the good model back
                save(server, doc, model)


# -- Hancom-saved samples ------------------------------------------------------------------------


def sample_paths():
    root = Path(SAMPLES) if SAMPLES else None
    if root is None:
        return []
    names = ["hwplib/basic_표.hwp", "hwplib/merging-cell.hwp", "hwplib/inserting_image_cell.hwp", "hwplib/basic_etc.hwp", "hwpxlib/reader_writer_SimpleTable.hwpx",
             "hwpxlib/error_20250523_프로젝트_계획서.hwpx", "hwpxlib/tool_textextractor_Table.hwpx"]
    return [root / n for n in names if (root / n).exists()]


@needs_samples
@pytest.mark.parametrize("src", sample_paths(), ids=lambda p: p.name)
def test_hancom_saved_tables_take_presets_flips_and_numbers(server, tmp_path, src):
    hwp = src.suffix == ".hwp"
    path = tmp_path / src.name
    path.write_bytes(src.read_bytes())
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    t0 = tables_of(model)[0]
    rows, cols = t0["rows"], t0["cols"]
    full = {"r0": 0, "c0": 0, "r1": rows - 1, "c1": cols - 1}
    model, res = run_ops(model, [{"op": "preset", "id": "accent", "opts": {"lastRow": True}}, {"op": "turn", "kind": "h"},
                                 {"op": "turn", "kind": "v"}, {"op": "numfmt", "opts": {"commas": "add"}, "rect": full},
                                 {"op": "fill", "rect": full}], tmp_path)
    assert res[:3] == [True, True, True]
    save(server, doc, model)
    back = check(path, hwp)
    t = tables_of(back)[0]
    assert (t["rows"], t["cols"]) == (rows, cols)
    # every column and row is covered once (the server checked), and the other content of the document is untouched
    assert len(tables_of(back)) == len(tables_of(doc["model"]))
    again = open_doc(server, path)
    m2, res = run_ops(copy.deepcopy(again["model"]), [{"op": "turn", "kind": "t"}], tmp_path)
    assert res == [True]
    save(server, again, m2)
    t2 = tables_of(check(path, hwp))[0]
    assert (t2["rows"], t2["cols"]) == (cols, rows)
    converted = convert(path.read_bytes()) if hwp else hwpx_to_hwp(path.read_bytes())
    assert (validate_hwpx(converted) if hwp else validate_hwp(converted)) == []
