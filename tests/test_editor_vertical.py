"""세로쓰기 in the editor's model (server side): the 글자 방향 of cells and text boxes is read from HWPX and HWP 5.0 and
kept when the file is saved or converted. The browser side is in test_editor_vertical_e2e.py."""

from __future__ import annotations

import copy
import threading
from pathlib import Path

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_objects import new_shape, shapes_of, with_shapes
from test_editor_pictures import make_file
from test_editor_tables import known, open_doc, save
from vertical_lib import table_document

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def table_of(model: dict) -> dict:
    return next(it for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table")


def cells_of(data: bytes) -> list[dict]:
    return table_of(load(data).export())["lists"]


@FORMATS
def test_cell_directions_are_read(tmp_path, hwp):
    path = tmp_path / ("v.hwp" if hwp else "v.hwpx")
    table_document(path, hwp)
    assert [c.get("textDir") for c in cells_of(path.read_bytes())] == ["VERTICAL", "VERTICALALL", None]


def test_the_two_vertical_directions_survive_a_conversion(tmp_path):
    path = tmp_path / "v.hwp"
    table_document(path, True)
    assert [c.get("textDir") for c in cells_of(convert(path))] == ["VERTICAL", "VERTICALALL", None]


# -- changing the direction -----------------------------------------------------------


def check(path: Path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


@FORMATS
def test_cells_are_turned_and_turned_back(server, tmp_path, hwp):
    path = tmp_path / ("v.hwp" if hwp else "v.hwpx")
    table_document(path, hwp, ("HORIZONTAL", "VERTICAL"))
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    cells = table_of(model)["lists"]
    cells[0]["textDir"], cells[1]["textDir"] = "VERTICALALL", ""
    saved = save(server, doc, model)
    assert [c.get("textDir") for c in table_of(check(path, hwp))["lists"]] == ["VERTICALALL", None]
    # undo after the save: the old model, without textDir on the first cell
    model = known(copy.deepcopy(doc["model"]), saved["created"])
    save(server, doc, model)
    assert [c.get("textDir") for c in table_of(check(path, hwp))["lists"]] == [None, "VERTICAL"]


@FORMATS
def test_a_text_box_is_made_and_turned(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    box = new_shape("textbox", "t")
    box["lists"][0]["textDir"] = "VERTICALALL"
    model = with_shapes(doc, box)
    saved = save(server, doc, model)
    assert shapes_of(check(path, hwp))[0]["lists"][0]["textDir"] == "VERTICALALL"
    model = known(model, saved["created"])
    for direction, read in (("VERTICAL", "VERTICAL"), ("", None), ("VERTICALALL", "VERTICALALL")):
        shapes_of(model)[0]["lists"][0]["textDir"] = direction
        save(server, doc, model)
        assert shapes_of(check(path, hwp))[0]["lists"][0].get("textDir") == read


def test_an_unknown_direction_is_refused(server, tmp_path):
    path = tmp_path / "v.hwpx"
    table_document(path, False, ("HORIZONTAL",))
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table_of(model)["lists"][0]["textDir"] = "SIDEWAYS"
    before = path.read_bytes()
    with pytest.raises(Exception, match="text direction"):
        save(server, doc, model)
    assert path.read_bytes() == before
