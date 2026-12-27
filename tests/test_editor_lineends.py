"""Line ends (arrow heads) of lines and connectors: read, written and kept in HWPX and HWP 5.0. The browser side is in
test_editor_lineends_e2e.py."""

from __future__ import annotations

import copy
import xml.etree.ElementTree as ET

import pytest

from opendocs_hwp.app import lineends as LE
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.server import load

from test_editor_draw3 import LINE, draw, one, roundtrip_files, server  # noqa: F401  (fixture)
from test_editor_objects import shapes_of, with_shapes
from test_editor_pictures import FORMATS, make_file
from test_editor_tables import open_doc, save

HEAD = {"style": "EMPTY_DIAMOND", "size": "SMALL_LARGE", "filled": False}
TAIL = {"style": "ARROW", "size": "LARGE_MEDIUM", "filled": True}


def test_attribute_bits_and_kept_attributes():
    attr = LE.apply_attr(0xD1000041, {"head": HEAD, "tail": TAIL})
    assert attr >> 10 & 63 == 4 and attr >> 16 & 63 == 1 and attr >> 22 & 15 == 2 and attr >> 26 & 15 == 7
    assert not attr >> 30 & 1 and attr >> 31 & 1
    assert LE.from_attr(attr) == {"head": HEAD, "tail": TAIL}
    assert LE.apply_attr(attr, {}) & (0x3F << 10 | 0x3F << 16) == 0
    # a filled diamond stored as value 7 is read as the filled "empty" shape, and left as it is when unchanged
    old = 7 << 10 | 4 << 22
    assert LE.from_attr(old)["head"] == {"style": "EMPTY_DIAMOND", "size": "MEDIUM_MEDIUM", "filled": True}
    assert LE.apply_attr(old, LE.from_attr(old)) == old
    el = ET.Element("lineShape", {"headStyle": "NORMAL", "tailStyle": "NORMAL", "headSz": "SMALL_SMALL"})
    LE.apply_element(el, {})
    assert el.get("headSz") == "SMALL_SMALL"


def test_check_and_connector_defaults():
    assert LE.check({"head": None, "tail": {"style": "NORMAL"}, "width": 1}) == {"width": 1}
    for bad in ({"style": "HOOK"}, {"style": "ARROW", "size": "HUGE"}, {"style": "ARROW", "filled": 1}, "ARROW"):
        with pytest.raises(EditError):
            LE.check({"tail": bad})
    assert set(LE.of_connector("STROKE_BOTH", {})) == {"head", "tail"}
    assert set(LE.of_connector("ARC_ONEWAY", {})) == {"tail"}
    assert LE.of_connector("STRAIGHT_NOARROW", {}) == {}


def ends(shape):
    return {k: v for k, v in (shape.get("line") or {}).items() if k in LE.ENDS}


@FORMATS
def test_new_lines_and_connectors_keep_their_heads(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    line = draw("line", "a", line={**LINE, "head": HEAD, "tail": TAIL})
    conn = draw("connectLine", "b")  # no ends given: the type names them
    both = draw("connectLine", "c", connType="STRAIGHT_BOTH")
    none = draw("connectLine", "d", connType="STRAIGHT_NOARROW")
    save(server, doc, with_shapes(doc, line, conn, both, none))

    def found(model):
        return [ends(s["shape"]) for s in shapes_of(model)]

    plain = {"style": "ARROW", "size": "MEDIUM_MEDIUM", "filled": True}
    want = [{"head": HEAD, "tail": TAIL}, {"tail": plain}, {"head": plain, "tail": plain}, {}]
    assert found(load(path.read_bytes()).export()) == want
    assert found(roundtrip_files(path, hwp)) == want


@FORMATS
def test_heads_of_a_known_line_are_changed_and_removed(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    save(server, doc, with_shapes(doc, draw("line", "a")))
    assert ends(one(path, hwp, "line")["shape"]) == {}
    for wanted in ({"head": HEAD}, {"head": HEAD, "tail": TAIL}, {}):
        doc = open_doc(server, path)
        model = copy.deepcopy(doc["model"])
        shapes_of(model)[0]["shape"]["line"] = {**LINE, **wanted}
        save(server, doc, model)
        assert ends(one(path, hwp, "line")["shape"]) == wanted
    before = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == before
