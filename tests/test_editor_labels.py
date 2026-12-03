"""라벨 문서 만들기 (server side): the layout math against the written file in HWPX and HWP 5.0 (every label cell within
0.1 mm of where the layout puts it), repeated and mail-merge labels, the start position on a partly used sheet,
pages added as needed, HWPX <-> HWP conversion, and bad requests answered with 400."""

from __future__ import annotations

import json

import pytest

from opendocs_hwp.app import labels as LB
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

import threading

from test_editor_server import request

MM = 7200 / 25.4
FORMATS = pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
DATA = "이름,주소,우편\n홍길동,서울시 중구,04500\n김철수,부산시 해운대구,48000\n이영희,대구시 수성구,42000\n박민수,광주시 북구,61000\n"


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def make(server, body: dict, expect: int = 200) -> dict:
    status, res, _ = request(server, "POST", "/api/labels", body)
    assert status == expect, res
    return res


def saved_model(server, res: dict, tmp_path, fmt: str) -> dict:
    """The new document written to a file and read back from it (the file is validated)."""
    path = tmp_path / f"labels.{fmt}"
    status, out, _ = request(server, "POST", f"/api/doc/{res['id']}/save", {"model": res["model"], "path": str(path)})
    assert status == 200, out
    data = path.read_bytes()
    assert (validate_hwp(data) if fmt == "hwp" else validate_hwpx(data)) == []
    return load(data).export()


def tables(model: dict) -> list[dict]:
    return [it for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"]


def cell_text(cell: dict) -> str:
    return "\n".join("".join(i.get("t", "") for i in p["items"]) for p in cell["paragraphs"])


def label_cells(plan: LB.Plan, table: dict) -> dict[tuple[int, int], dict]:
    cells = {(c["row"], c["col"]): c for c in table["lists"] if not c.get("caption")}
    return {(r, c): cells[plan.table_cell(r, c)] for r in range(plan.rows) for c in range(plan.cols)}


def positions(model: dict, plan: LB.Plan, table: dict) -> dict[tuple[int, int], tuple[float, float, float, float]]:
    """(x, y, w, h) in mm of every label cell as the written file places it (page margins + the widths above and left)."""
    page = model["sections"][0]["page"]
    xs, ys = [0], [0]
    by = {(c["row"], c["col"]): c for c in table["lists"] if not c.get("caption")}
    for c in range(len({k[1] for k in by})):
        xs.append(xs[-1] + by[(0, c)]["width"])
    for r in range(len({k[0] for k in by})):
        ys.append(ys[-1] + by[(r, 0)]["height"])
    out = {}
    for r in range(plan.rows):
        for c in range(plan.cols):
            tr, tc = plan.table_cell(r, c)
            out[(r, c)] = ((page["left"] + xs[tc]) / MM, (page["top"] + ys[tr]) / MM, by[(tr, tc)]["width"] / MM,
                           by[(tr, tc)]["height"] / MM)
    return out


def test_layout_list_is_generic_and_well_formed():
    names = [x["name"] for x in LB.LAYOUTS]
    assert "A4 2×5 (99.1×57 mm)" in names and len(names) >= 10 and len(set(names)) == len(names)
    assert not any(w in n for n in names for w in ("Avery", "Herma", "L7", "3L", "Formtec", "폼텍", "한컴", "Hancom"))
    for x in LB.LAYOUTS:
        plan = LB.make_plan({"layout": x["id"]})
        assert plan.left >= 0 and plan.top >= 0
        assert plan.left + plan.table_w <= plan.paper_w + 3 and plan.top + plan.table_h <= plan.paper_h + 3
        # centred: the margins on the two sides are equal within a rounding unit
        assert abs((plan.paper_w - plan.left - plan.table_w) - plan.left) <= 3


@FORMATS
@pytest.mark.parametrize("layout", ["a4-2x5", "a4-3x7", "a4-3x10", "letter-3x10", "a4-5x13"])
def test_cell_positions_match_the_layout_math(server, tmp_path, fmt, layout):
    res = make(server, {"format": fmt, "layout": layout, "text": "라벨", "mode": "repeat", "border": "dotted"})
    model = saved_model(server, res, tmp_path, fmt)
    plan = LB.make_plan({"layout": layout})
    (table,) = tables(model)
    got = positions(model, plan, table)
    for r, c, x, y, w, h in plan.cells():
        gx, gy, gw, gh = got[(r, c)]
        assert abs(gx - x) < 0.1 and abs(gy - y) < 0.1 and abs(gw - w) < 0.1 and abs(gh - h) < 0.1, (layout, r, c)
    # the page: the paper size and the margins that put the table where the layout says
    page = model["sections"][0]["page"]
    assert abs(page["width"] / MM - LB.BY_ID[layout]["paperW"]) < 0.1 and abs(page["height"] / MM - LB.BY_ID[layout]["paperH"]) < 0.1
    assert page["header"] == 0 and page["footer"] == 0 and not page["landscape"]
    # the table is the page's only content, its body fits the table
    body_h = page["height"] - page["top"] - page["bottom"] - page["header"] - page["footer"]
    assert body_h >= table["height"]
    assert abs(table["width"] - plan.table_w) <= 1
    # the repeated content is in every label, and gap cells (when there are gaps) are empty
    cells = label_cells(plan, table)
    assert all(cell_text(c) == "라벨" for c in cells.values())
    assert sum(1 for c in table["lists"] if not c.get("caption")) == len(plan.widths()) * len(plan.heights())


@FORMATS
def test_custom_layout_with_gaps_and_margins(server, tmp_path, fmt):
    custom = {"paperW": 200, "paperH": 280, "labelW": 60, "labelH": 40, "cols": 3, "rows": 6, "left": 8.5, "top": 12.25, "gapX": 4, "gapY": 3}
    res = make(server, {"format": fmt, "custom": custom, "text": "x", "mode": "repeat", "pad": 3.5})
    model = saved_model(server, res, tmp_path, fmt)
    plan = LB.make_plan({"custom": custom})
    (table,) = tables(model)
    got = positions(model, plan, table)
    for r, c, x, y, w, h in plan.cells():
        gx, gy, gw, gh = got[(r, c)]
        assert abs(gx - x) < 0.1 and abs(gy - y) < 0.1 and abs(gw - w) < 0.1 and abs(gh - h) < 0.1, (r, c)
    assert abs(got[(0, 0)][0] - 8.5) < 0.1 and abs(got[(0, 0)][1] - 12.25) < 0.1
    assert abs(got[(1, 2)][0] - (8.5 + 2 * 64)) < 0.1 and abs(got[(2, 1)][1] - (12.25 + 2 * 43)) < 0.1
    # the cell margin is the inner margin of the label
    cell = next(c for c in table["lists"] if (c["row"], c["col"]) == (0, 0))
    assert all(abs(m - 3.5 * MM) < 2 for m in cell["margin"])
    # the gap cells are narrow and empty
    gap = next(c for c in table["lists"] if (c["row"], c["col"]) == (0, 1))
    assert abs(gap["width"] / MM - 4) < 0.1 and cell_text(gap) == ""


@FORMATS
def test_repeat_with_a_start_position_and_count(server, tmp_path, fmt):
    res = make(server, {"format": fmt, "layout": "a4-2x5", "text": "보냄\n우리 집", "mode": "repeat", "start": {"row": 3, "col": 2}})
    model = saved_model(server, res, tmp_path, fmt)
    plan = LB.make_plan({"layout": "a4-2x5"})
    (table,) = tables(model)
    cells = label_cells(plan, table)
    filled = sorted(rc for rc, c in cells.items() if cell_text(c))
    assert filled == [(r, c) for r in range(5) for c in range(2) if r * 2 + c >= 5]  # from row 3, column 2 to the end of the sheet
    assert res["labels"]["sheets"] == 1 and res["labels"]["labels"] == 5
    # a count that goes past the sheet adds pages
    res = make(server, {"format": fmt, "layout": "a4-2x5", "text": "A", "mode": "repeat", "start": {"row": 5, "col": 2}, "count": 13})
    model = saved_model(server, res, tmp_path, fmt)
    ts = tables(model)
    # the first sheet has only its last cell left, the next one is full, 2 labels are left for a third
    assert len(ts) == 3 and res["labels"]["sheets"] == 3 and res["labels"]["labels"] == 13
    filled = [sum(1 for c in label_cells(plan, t).values() if cell_text(c)) for t in ts]
    assert filled == [1, 10, 2], filled


@FORMATS
def test_merge_makes_one_label_per_record_and_adds_pages(server, tmp_path, fmt):
    text = "{{우편}}\n{{주소}}\n{{이름}} 귀하"
    # 4 records on a sheet of 4 starting at the second cell: the 4th record goes to a second sheet
    res = make(server, {"format": fmt, "layout": "a4-2x2", "text": text, "mode": "merge", "source": {"text": DATA}, "start": {"row": 1, "col": 2}})
    assert res["labels"]["labels"] == 4 and res["labels"]["sheets"] == 2
    model = saved_model(server, res, tmp_path, fmt)
    plan = LB.make_plan({"layout": "a4-2x2"})
    t1, t2 = tables(model)
    first = label_cells(plan, t1)
    assert cell_text(first[(0, 0)]) == ""
    assert cell_text(first[(0, 1)]) == "04500\n서울시 중구\n홍길동 귀하"
    assert cell_text(first[(1, 0)]) == "48000\n부산시 해운대구\n김철수 귀하"
    assert cell_text(first[(1, 1)]) == "42000\n대구시 수성구\n이영희 귀하"
    second = label_cells(plan, t2)
    assert cell_text(second[(0, 0)]) == "61000\n광주시 북구\n박민수 귀하" and cell_text(second[(0, 1)]) == ""
    # the second sheet starts on a new page
    paragraphs = model["sections"][0]["paragraphs"]
    assert [p["pageBreak"] for p in paragraphs if any(i.get("kind") == "table" for i in p["items"])] == [False, True]
    # field names that the data lacks are filled with nothing and reported
    res = make(server, {"format": fmt, "layout": "a4-2x2", "text": "{{이름}} {{없는필드}}", "mode": "merge", "source": {"text": DATA}})
    assert any("없는필드" in w for w in res["labels"]["warnings"])
    model = saved_model(server, res, tmp_path, fmt)
    assert cell_text(label_cells(plan, tables(model)[0])[(0, 0)]) == "홍길동 "


@FORMATS
def test_conversion_between_formats_keeps_the_grid(server, tmp_path, fmt):
    res = make(server, {"format": fmt, "layout": "a4-3x8", "text": "{{이름}}", "mode": "merge", "source": {"text": DATA}, "border": "dotted"})
    saved_model(server, res, tmp_path, fmt)
    data = (tmp_path / f"labels.{fmt}").read_bytes()
    other = hwp_to_hwpx(data) if fmt == "hwp" else hwpx_to_hwp(data)
    assert (validate_hwpx(other) if fmt == "hwp" else validate_hwp(other)) == []
    model = load(other).export()
    plan = LB.make_plan({"layout": "a4-3x8"})
    (table,) = tables(model)
    got = positions(model, plan, table)
    for r, c, x, y, w, h in plan.cells():
        assert abs(got[(r, c)][0] - x) < 0.1 and abs(got[(r, c)][1] - y) < 0.1
    assert cell_text(label_cells(plan, table)[(0, 1)]) == "김철수"


def test_dotted_guides_and_plain_borders(server, tmp_path):
    dotted = saved_model(server, make(server, {"layout": "a4-2x5", "text": "a", "border": "dotted"}), tmp_path, "hwpx")
    plain = saved_model(server, make(server, {"layout": "a4-2x5", "text": "a", "border": "none"}), tmp_path, "hwpx")
    def sides(model):
        (t,) = tables(model)
        cell = next(c for c in t["lists"] if (c["row"], c["col"]) == (0, 0))
        return model["borderFills"][cell["borderFill"]]["sides"]
    assert sides(dotted)["left"]["type"] == "DASH" and sides(plain)["left"]["type"] == "NONE"


def test_the_layouts_endpoint(server):
    status, res, _ = request(server, "GET", "/api/labels")
    assert status == 200 and res["layouts"][0]["id"] and any("99.1×57" in x["name"] for x in res["layouts"])


def test_bad_requests_are_400(server):
    base = {"layout": "a4-2x5", "text": "x", "mode": "repeat"}
    bad = [
        {},  # no layout
        {**base, "layout": "nope"},
        {**base, "layout": "a4-2x5", "custom": {"paperW": 210}},
        {**base, "layout": None, "custom": "x"},
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 300, "labelH": 50, "cols": 1, "rows": 1}},  # wider than the paper
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 100, "labelH": 100, "cols": 3, "rows": 1}},  # does not fit
        {**base, "layout": None, "custom": {"paperW": 297, "paperH": 210, "labelW": 50, "labelH": 50, "cols": 1, "rows": 1}},  # landscape
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 50, "labelH": 50, "cols": 0, "rows": 1}},
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 50, "labelH": 50, "cols": 2.5, "rows": 1}},
        {**base, "layout": None, "custom": {"paperW": "210", "paperH": 297, "labelW": 50, "labelH": 50, "cols": 1, "rows": 1}},
        {**base, "layout": None, "custom": {"paperW": float("nan"), "paperH": 297, "labelW": 50, "labelH": 50, "cols": 1, "rows": 1}},
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 50, "labelH": 50, "cols": 1, "rows": 1, "left": 400}},
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 50, "labelH": 50, "cols": 1, "rows": 1, "gapX": -3}},
        {**base, "layout": None, "custom": {"paperW": 210, "paperH": 297, "labelW": 50, "labelH": 50, "cols": 1000, "rows": 1}},
        {**base, "format": "pdf"}, {**base, "text": 5}, {**base, "text": "x" * 6000}, {**base, "text": "a\x00b"},
        {**base, "size": 500}, {**base, "size": "big"}, {**base, "pad": -1}, {**base, "align": "middle"}, {**base, "valign": 1},
        {**base, "border": "dashed"}, {**base, "bold": "yes"}, {**base, "mode": "copy"},
        {**base, "count": 0}, {**base, "count": 10 ** 6}, {**base, "count": "5"}, {**base, "count": True},
        {**base, "start": {"row": 0, "col": 1}}, {**base, "start": {"row": 6, "col": 1}}, {**base, "start": {"row": 1, "col": 3}},
        {**base, "start": "first"}, {**base, "start": {"row": "1", "col": 1}},
        {**base, "count": 10 ** 5 // 2},  # too many sheets
        {**base, "mode": "merge"}, {**base, "mode": "merge", "source": "x"}, {**base, "mode": "merge", "source": {}},
        {**base, "mode": "merge", "source": {"text": ""}}, {**base, "mode": "merge", "source": {"path": "/no/such/file.csv"}},
        {**base, "mode": "merge", "source": {"text": "이름\n"}},
        {**base, "mode": "merge", "source": {"path": "x\x00y"}},
    ]
    for body in bad:
        status, res, _ = request(server, "POST", "/api/labels", body)
        assert status == 400, (body, status, res)
        assert isinstance(res.get("error"), str) and res["error"]
    # nothing was opened by the refused requests
    status, ok, _ = request(server, "POST", "/api/labels", base)
    assert status == 200 and ok["id"] == "d1"
    assert json.dumps(ok["model"])  # a proper model
