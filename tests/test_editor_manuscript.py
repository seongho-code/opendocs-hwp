"""Section grid (줄 격자, 글자 격자, 원고지 정서법) in the model, both file formats and the HWPX <-> HWP conversion:
app/sections.py. The browser side is in test_editor_manuscript_e2e.py."""

from __future__ import annotations

import copy
import os
import struct
import threading
from pathlib import Path

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import make_file, open_doc

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
GRID = {"line": 2268, "char": 1134, "wonggoji": True}
OFF = {"line": 0, "char": 0, "wonggoji": False}


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def save(server, doc, model, expect=200, path=None):
    body = {"model": model}
    if path:
        body["path"] = str(path)
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", body)
    assert status == expect, saved
    return saved


def current(server, doc) -> dict:
    status, value, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200
    return value["model"]


def with_grid(model: dict, grid) -> dict:
    out = copy.deepcopy(model)
    out["sections"][0]["grid"] = grid
    return out


@FORMATS
def test_grid_is_exported_saved_and_unchanged_save_is_identical(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    assert doc["model"]["sections"][0]["grid"] == OFF
    save(server, doc, doc["model"])
    assert path.read_bytes() == original
    save(server, doc, with_grid(doc["model"], GRID))
    assert check(path, hwp)["sections"][0]["grid"] == GRID
    again = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == again
    # one pitch alone, then off: zeros are written back
    save(server, doc, with_grid(current(server, doc), {"line": 0, "char": 567, "wonggoji": False}))
    assert check(path, hwp)["sections"][0]["grid"] == {"line": 0, "char": 567, "wonggoji": False}
    save(server, doc, with_grid(current(server, doc), OFF))
    assert check(path, hwp)["sections"][0]["grid"] == OFF


def test_grid_file_facts_hwpx(server, tmp_path):
    """HWPX: hp:grid lineGrid / charGrid / wonggojiFormat."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_grid(doc["model"], GRID))
    root = HwpxFile.open(path.read_bytes()).sections[0].root
    grid = next(e for e in root.iter() if e.tag.endswith("}grid"))
    assert dict(grid.attrib) == {"lineGrid": "2268", "charGrid": "1134", "wonggojiFormat": "1"}


def test_grid_file_facts_hwp(server, tmp_path):
    """HWP 5.0: HWPUNIT16 at the secd control offsets 10 and 12 (the id comes first) and attribute bit 22."""
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_grid(doc["model"], GRID))
    recs = load(path.read_bytes()).file.records("BodyText/Section0")
    secd = next(r for r in recs if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"dces")
    (attr,) = struct.unpack_from("<I", secd.data, 4)
    assert attr >> 22 & 1 == 1
    assert struct.unpack_from("<HH", secd.data, 10) == (2268, 1134)


@pytest.mark.skipif(not os.environ.get("OPENDOCS_HWP_SAMPLES"), reason="OPENDOCS_HWP_SAMPLES is not set")
def test_grid_drops_stored_line_layout_of_a_hancom_sample(server, tmp_path):
    src = Path(os.environ["OPENDOCS_HWP_SAMPLES"]) / "hwpxlib" / "reader_writer_sample1.hwpx"
    path = tmp_path / "s.hwpx"
    path.write_bytes(src.read_bytes())
    doc = open_doc(server, path)
    assert doc["model"]["sections"][0]["grid"] == OFF
    root = HwpxFile.open(path.read_bytes()).sections[0].root
    assert any(e.tag.endswith("}linesegarray") for e in root.iter())
    save(server, doc, with_grid(doc["model"], GRID))
    root = HwpxFile.open(path.read_bytes()).sections[0].root
    top = [p for p in root if p.tag.endswith("}p")]
    assert top and not any(c.tag.endswith("}linesegarray") for p in top for c in p)
    assert check(path, False)["sections"][0]["grid"] == GRID


@FORMATS
@pytest.mark.parametrize("bad", [{"line": -1, "char": 0, "wonggoji": False}, {"line": 70000, "char": 0, "wonggoji": False},
                                 {"line": "x", "char": 0, "wonggoji": False}, {"line": 0, "char": 0, "wonggoji": 1},
                                 {"line": 0, "char": 0, "wonggoji": False, "x": 1}, [1, 2], 5])
def test_bad_grid_is_refused_and_the_file_is_untouched(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, with_grid(doc["model"], bad), expect=400)
    assert path.read_bytes() == original
    save(server, doc, with_grid(doc["model"], GRID))  # the session still works
    assert check(path, hwp)["sections"][0]["grid"] == GRID


@pytest.mark.parametrize("to_hwp", [True, False], ids=["hwpx-to-hwp", "hwp-to-hwpx"])
def test_grid_survives_conversion(server, tmp_path, to_hwp):
    path = make_file(tmp_path, not to_hwp)
    doc = open_doc(server, path)
    target = tmp_path / ("c.hwp" if to_hwp else "c.hwpx")
    save(server, doc, with_grid(doc["model"], GRID), path=target)
    assert check(target, to_hwp)["sections"][0]["grid"] == GRID
