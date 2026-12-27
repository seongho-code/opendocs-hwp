"""Grouping helpers (app/grouping.py): placing an object taken out of a group, and what the server refuses."""

from __future__ import annotations

import pytest

from opendocs_hwp.app import grouping as G
from opendocs_hwp.app.common import EditError
from opendocs_hwp.app.objects import mat_mul


@pytest.mark.parametrize("matrix", [
    [1.0, 0.0, 300.0, 0.0, 1.0, 40.0],
    [2.0, 0.0, 0.0, 0.0, 0.5, 0.0],
    [0.866025, -0.5, 700.0, 0.5, 0.866025, 10.0],
    [-1.0, 0.0, 900.0, 0.0, 1.0, 0.0],
    [-1.0, 0.0, 900.0, 0.0, -1.0, 500.0],
    [1.0, 0.4, 0.0, 0.0, 1.0, 0.0],  # sheared: kept as it is
])
def test_a_part_keeps_its_outline(matrix):
    orig = (800, 400)
    p = G.place(matrix, orig)
    composite = mat_mul(mat_mul(p["trans"], p["sca"]), p["rot"])
    corners = ((0, 0), (800, 0), (800, 400), (0, 400))
    want = sorted((round(x - p["at"][0], -1), round(y - p["at"][1], -1)) for x, y in (G.apply(matrix, *c) for c in corners))
    got = sorted((round(x, -1), round(y, -1)) for x, y in (G.apply(composite, *c) for c in corners))
    assert all(abs(a - b) <= 10 for u, v in zip(want, got) for a, b in zip(u, v)), (want, got)


@pytest.mark.parametrize("child", [{"from": -1, "at": [0, 0]}, {"from": 0}, {"from": 0, "at": [0, "1"]},
                                   {"from": 0, "at": [0, 0], "lists": [-1]}])
def test_bad_sources_are_refused(child):
    with pytest.raises(EditError):
        G.check_from_child(child)


def test_bad_origins_are_refused():
    base = {"width": 10, "height": 10, "pos": {}, "inline": False}
    group = {"kind": "shape", "c": "x1"}
    G.origin_of({"origin": {"group": group, "path": [0], "base": base}})
    for origin in (None, {"group": group, "path": [], "base": base}, {"group": {"kind": "table", "c": "x"}, "path": [0], "base": base},
                   {"group": group, "path": [-1], "base": base}, {"group": group, "path": [0], "base": {**base, "inline": True}},
                   {"group": group, "path": [0], "base": {**base, "pos": {"vertOffset": "0"}}}):
        with pytest.raises(EditError):
            G.origin_of({"origin": origin})
