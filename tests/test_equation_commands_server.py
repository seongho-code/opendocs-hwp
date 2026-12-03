"""Equation saving and conversion with the full command set (server side, both formats): every command script is written
and read back unchanged (bad and unbalanced scripts too), edits of only the font / colour / base line / size of a
known equation change only that field, 한글-saved samples keep their other fields, and HWPX <-> HWP conversion carries
an edited equation."""

from __future__ import annotations

import copy
import os
from pathlib import Path

import pytest

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from test_editor_equations import (SAMPLE_HWP, SAMPLE_HWPX, check, equations_of, make_file, new_equation, request, server,  # noqa: F401
                                   with_equation)
from test_editor_tables import FORMATS, known, open_doc, save

SCRIPTS = [
    "a over b", "a atop b", "sqrt {x^2+1}", "root 3 of {x+1}", "x_i^2 x^2_i x sub 1 sup 2", "sum _{k=1} ^{n} k^2",
    "prod from {i=1} to n a_i", "int _0 ^1 f(x) dx oint dint tint odint otint", "lim _{x -> 0} sin x over x",
    "left ( a over b right ) left [ x right ] left lbrace y right rbrace left | z right | bigg / bigg (",
    "matrix {a & b # c & d} pmatrix {1 & 2 # 3 & 4} bmatrix {x & y # z & w} dmatrix {a & b # c & d}",
    "matrix {col {a # b} lcol {c # d} rcol {e # f}}", "cases {x+1 # y} pile {a # bb} lpile {a # bb} rpile {a # bb}",
    "eqalign {x &= 1 # y &= 2}", "hat A bar x vec v dot y ddot z tilde w acute a grave b check c under d dyad e arch AB",
    "rm abc it def bold ghi", 'a~b a`b "quoted  text"', "alpha beta gamma Delta Omega varphi varepsilon",
    "a LEQ b GEQ c NEQ d APPROX e EQUIV f SIM g SUBSET h SUPSET i IN j NOTIN k FORALL EXIST INF PARTIAL NABLA",
    "a larrow b rarrow c lrarrow d LARROW e RARROW f LRARROW g", "sin x cos y tan z log w ln v exp u det A max min", "f' f''",
    "overbrace {a+b} ^{n} underbrace {x+y} _{m}", "not = {COLOR {255,0,255} {3}} over {4}", "x LSUB y x LSUP 2 y",
    "A REL <-> {+2} {-5} B", "n choose k binom n k", "SMALLUNION A SMALLINTER B", "LADDER {2&12&28#2&6&14#3&7&}",
    # bad scripts are written as typed
    "{a over {b} left ( x ", "}{ ^ _", "left ( x", 'open "quote', "matrix {a & b #", "한글 수식 ✓ text", "{" * 200, " lead and trail ",
    "line1\nline2\n\tindented", "a < b & c > d",
]


@FORMATS
def test_every_command_script_is_written_and_read_back_unchanged(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    for i, script in enumerate(SCRIPTS):
        model = with_equation(dict(doc, model=model), new_equation(script, tmp=f"eq{i}"), tmp=f"host{i}")
    saved = save(server, doc, model)
    assert len(saved["created"]) >= len(SCRIPTS)
    got = [e["eq"]["script"] for e in equations_of(check(path, hwp))]
    assert sorted(got) == sorted(SCRIPTS)
    # saving what was read back changes nothing
    again = known(model, saved["created"])
    data = path.read_bytes()
    save(server, doc, again)
    assert path.read_bytes() == data


@FORMATS
def test_editing_one_field_changes_only_that_field(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_equation(doc, new_equation("{a} over {b}", eq={"baseLine": 61, "color": "#112233"}))
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    (base,) = equations_of(check(path, hwp))
    for field, value in (("font", "MyEqFont"), ("color", "#00AA00"), ("baseLine", 33), ("size", 1700), ("lineMode", "LINE"),
                         ("version", "Equation Version 70")):
        m = copy.deepcopy(model)
        (it,) = equations_of(m)
        it["eq"][field] = value
        save(server, doc, m)
        (back,) = equations_of(check(path, hwp))
        assert back["eq"][field] == value, field
        assert {k: v for k, v in back["eq"].items() if k != field} == {k: v for k, v in base["eq"].items() if k != field}, field
        assert (back["width"], back["height"]) == (base["width"], base["height"])
        save(server, doc, known(model, saved["created"]))  # back to the original for the next field
        (reset,) = equations_of(check(path, hwp))
        assert reset["eq"] == base["eq"]


@pytest.mark.skipif(not SAMPLE_HWPX.exists(), reason="sample files not available")
@pytest.mark.parametrize("path", [SAMPLE_HWPX, SAMPLE_HWP], ids=["hwpx", "hwp"])
def test_hancom_samples_edited_font_colour_baseline_and_converted(server, tmp_path, path):
    if not path.exists():
        pytest.skip("no such sample")
    hwp = path.suffix == ".hwp"
    work = tmp_path / path.name
    work.write_bytes(path.read_bytes())
    doc = open_doc(server, work)
    model = copy.deepcopy(doc["model"])
    (it,) = equations_of(model)
    orig = copy.deepcopy(it)
    it["eq"].update({"font": "Batang", "color": "#CC0000", "baseLine": 55, "size": orig["eq"]["size"] + 200})
    it["width"], it["height"] = orig["width"] + 300, orig["height"] + 100
    save(server, doc, model)
    data = work.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    (back,) = equations_of(load(data).export())
    assert (back["eq"]["font"], back["eq"]["color"], back["eq"]["baseLine"], back["eq"]["size"]) == ("Batang", "#CC0000", 55, orig["eq"]["size"] + 200)
    assert back["eq"]["script"] == orig["eq"]["script"] and back["eq"]["lineMode"] == orig["eq"]["lineMode"]
    assert (back["width"], back["height"]) == (orig["width"] + 300, orig["height"] + 100)
    # converted to the other format by "save as": the edited equation arrives intact
    target = tmp_path / ("conv.hwpx" if hwp else "conv.hwp")
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": load(data).export(), "path": str(target)})
    assert status == 200, saved
    out = target.read_bytes()
    assert (validate_hwpx(out) if hwp else validate_hwp(out)) == []
    (conv,) = equations_of(load(out).export())
    assert conv["eq"]["script"] == orig["eq"]["script"]
    assert (conv["eq"]["font"], conv["eq"]["color"], conv["eq"]["baseLine"]) == ("Batang", "#CC0000", 55)
    assert (conv["width"], conv["height"]) == (back["width"], back["height"])


@FORMATS
def test_bad_field_values_on_a_known_equation_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = with_equation(doc, new_equation("a+b"))
    saved = save(server, doc, model)
    model = known(model, saved["created"])
    before = path.read_bytes()
    for field, value in (("font", "x" * 100), ("font", 5), ("baseLine", 150), ("baseLine", 2.5), ("color", "#GGGGGG"), ("size", 0)):
        m = copy.deepcopy(model)
        equations_of(m)[0]["eq"][field] = value
        save(server, doc, m, expect=400)
        assert path.read_bytes() == before
