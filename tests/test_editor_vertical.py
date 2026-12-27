"""세로쓰기 in the editor's model (server side): the 글자 방향 of cells and text boxes is read from HWPX and HWP 5.0 and
kept when the file is saved or converted. The browser side is in test_editor_vertical_e2e.py."""

from __future__ import annotations

import pytest

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.to_hwpx import convert
from vertical_lib import table_document

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def cells_of(data: bytes) -> list[dict]:
    model = load(data).export()
    return [c for p in model["sections"][0]["paragraphs"] for it in p["items"] if it.get("kind") == "table"
            for c in it["lists"]]


@FORMATS
def test_cell_directions_are_read(tmp_path, hwp):
    path = tmp_path / ("v.hwp" if hwp else "v.hwpx")
    table_document(path, hwp)
    assert [c.get("textDir") for c in cells_of(path.read_bytes())] == ["VERTICAL", "VERTICALALL", None]


def test_the_two_vertical_directions_survive_a_conversion(tmp_path):
    path = tmp_path / "v.hwp"
    table_document(path, True)
    assert [c.get("textDir") for c in cells_of(convert(path))] == ["VERTICAL", "VERTICALALL", None]
