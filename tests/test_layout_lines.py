"""Stored line layouts and column definitions in the editor model (read-only
display information, in both formats)."""

from __future__ import annotations

import json

import pytest

from layout_helpers import hwp_with_lines, hwpx_with_columns, hwpx_with_lines
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.common import shallow
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

# secd + cold take 8 positions each, the footnote 8 more: text "가나다라" starts at 16,
# the footnote at 20, "마바사아자" at 28. Model offsets: secd 0, cold 1, text 2-5, note 6, text 7-11.
STARTS = [(0, 0), (28, 1600), (30, 3200)]
MODEL_STARTS = [0, 7, 9]


def document() -> HwpxDocument:
    doc = HwpxDocument()
    p = doc.add_paragraph("가나다라")
    p.add_footnote("각주")
    p.add_run("마바사아자")
    doc.add_paragraph("둘째 문단")
    return doc


def body(model: dict) -> list[dict]:
    return model["sections"][0]["paragraphs"]


@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_stored_lines_are_exported_with_model_offsets(fmt):
    doc = document()
    segs = [STARTS, [(0, 4800)]]
    data = hwpx_with_lines(doc.to_bytes(), segs) if fmt == "hwpx" else hwp_with_lines(doc.to_hwp_bytes(), segs)
    first, second = body(load(data).export())
    assert [l["start"] for l in first["lines"]] == MODEL_STARTS
    assert [l["vpos"] for l in first["lines"]] == [0, 1600, 3200]
    assert first["lines"][0] == {"start": 0, "vpos": 0, "height": 1000, "textHeight": 1000, "baseline": 850,
                                 "spacing": 600, "x": 0, "width": 42520, "flags": 393216}
    assert second["lines"][0]["vpos"] == 4800


@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_documents_written_by_the_library_carry_no_usable_lines(fmt):
    """HwpxDocument writes no line cache and to_hwp_bytes a placeholder segment (width 0)."""
    doc = document()
    data = doc.to_bytes() if fmt == "hwpx" else doc.to_hwp_bytes()
    assert all("lines" not in p for p in body(load(data).export()))


def test_lines_are_not_part_of_the_comparison_or_the_saved_file():
    doc = document()
    data = hwpx_with_lines(doc.to_bytes(), [STARTS, [(0, 4800)]])
    adapter = load(data)
    model = adapter.export()
    p = body(model)[0]
    assert "lines" in p and "lines" not in shallow(p)
    # the page sends the model back with the lines still on it (the old server ignores them) ...
    adapter.apply(json.loads(json.dumps(model)))
    out = adapter.to_bytes()
    assert validate_hwpx(out) == []
    # ... and an unedited paragraph keeps its stored layout
    assert [l["start"] for l in body(load(out).export())[0]["lines"]] == MODEL_STARTS


@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_edited_paragraph_loses_its_lines_on_save(fmt):
    doc = document()
    segs = [STARTS, [(0, 4800)]]
    data = hwpx_with_lines(doc.to_bytes(), segs) if fmt == "hwpx" else hwp_with_lines(doc.to_hwp_bytes(), segs)
    adapter = load(data)
    model = adapter.export()
    paras = body(model)
    paras[1]["items"] = [{"t": "둘째 문단을 고침", "cs": paras[1]["items"][0]["cs"]}]
    adapter.apply(json.loads(json.dumps(model)))
    out = adapter.to_bytes()
    assert (validate_hwpx(out) if fmt == "hwpx" else validate_hwp(out)) == []
    again = body(load(out).export())
    assert [l["start"] for l in again[0]["lines"]] == MODEL_STARTS  # untouched
    # HWPX: no cache; HWP 5.0: one segment, 한글 lays it out again
    assert "lines" not in again[1] or len(again[1]["lines"]) == 1


@pytest.mark.parametrize("fmt", ["hwpx", "hwp"])
def test_column_definition_is_exported(fmt):
    doc = document()
    data = hwpx_with_columns(doc.to_bytes(), 2, 2000)
    if fmt == "hwp":
        from opendocs_hwp.hwp5.writer import hwpx_to_hwp
        data = hwpx_to_hwp(data)
    cold = [it for it in body(load(data).export())[0]["items"] if it.get("kind") == "cold"]
    assert len(cold) == 1
    assert cold[0]["cols"] == {"count": 2, "type": "NEWSPAPER", "layout": "LEFT", "same": True, "gap": 2000,
                               "widths": [], "gaps": [], "line": {"type": "SOLID", "width": 0.12, "color": "#000000"}}
