"""Minimal reproducers of the bugs the fuzzers (test_fuzz_*.py) found."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from fuzz_lib import POS, Client, flat_text, fresh_dir, png, sample_sources, synthetic_sources
from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import ApiError, EditorServer, load
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from test_fuzz_corrupt import raw_request


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def syn(name: str):
    return next(s for s in synthetic_sources() if s[0] == name)


def sample(name: str):
    found = [s for s in sample_sources() if s[0] == name]
    if not found:
        pytest.skip(f"{name} not available")
    return found[0]


def test_hwp_with_astral_characters_opens_and_saves_stable(server):
    doc = HwpxDocument()
    doc.add_paragraph("a😀b")
    folder = fresh_dir()
    path = folder / "astral.hwp"
    path.write_bytes(doc.to_hwp_bytes())
    status, answer = raw_request(server, "POST", "/api/open", json.dumps({"path": str(path)}).encode())
    assert status == 200  # lone surrogates in the model used to give a 500
    assert "a😀b" in flat_text(json.loads(answer)["model"])
    c = Client(path.read_bytes(), "hwp", folder, "again")
    c.save()
    first = c.path.read_bytes()
    c.save()
    assert c.path.read_bytes() == first


def test_unchanged_hwp_export_keys_are_stable():
    name, data, ext = sample("basic_필드-누름틀.hwp")
    adapter = load(data)
    assert json.dumps(adapter.export(), sort_keys=True) == json.dumps(adapter.export(), sort_keys=True)
    c = Client(data, ext, fresh_dir())  # field ends used to get new keys per export: the second save rewrote them
    c.save()
    once = c.path.read_bytes()
    c.save()
    assert c.path.read_bytes() == once


def test_picture_into_hwp_with_orphan_bindata_converts():
    name, data, ext = sample("basic_blank.hwp")
    c = Client(data, ext, fresh_dir())
    up = c.doc.adapter.uploads.add(png(8, 8))
    item = {"tmp": c.tmp(), "cs": 0, "kind": "picture", "src": up.id, "inline": True, "width": 3000, "height": 2000,
            "zOrder": 0, "outMargin": [0, 0, 0, 0], "pos": dict(POS, textWrap="SQUARE")}
    c.model["sections"][0]["paragraphs"][-1]["items"].append(item)
    c.save()
    hwp_to_hwpx(c.path.read_bytes())  # raised "picture refers to BinData 1, which DocInfo does not list"


def test_rewritten_paragraphs_keep_their_keys():
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    for p in c.model["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if "t" in it:
                it["t"] += "x"
                break
    c.save()
    after = c.path.read_bytes()
    c.save()
    assert c.path.read_bytes() == after


@pytest.mark.parametrize("model", [
    {"sections": "x"}, {"sections": [[]]}, {"sections": [{"paragraphs": [[]]}]},
    {"sections": [{"paragraphs": [{"items": [7]}]}]},
    {"sections": [{"paragraphs": [{"items": [{"t": 5, "cs": 0}]}]}]},
    {"sections": [{"paragraphs": [{"ps": 1e30, "st": 0, "items": [{"t": "a", "cs": 0}]}]}]},
])
def test_wrong_typed_models_are_refused_not_crashed(model):
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)


def test_float_style_shape_is_refused():
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    model = c.wire()
    model["styles"] = [dict(s, paraShape=-0.0) for s in model.get("styles", [])]
    assert model["styles"]
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)


def test_failed_open_is_not_left_registered(server):
    path = fresh_dir() / "bad.hwpx"
    path.write_bytes(b"PK\x03\x04" + b"\x00" * 40)
    for _ in range(2):
        status, _ = raw_request(server, "POST", "/api/open", json.dumps({"path": str(path)}).encode())
        assert status == 400
    assert not server.session.docs


def test_section_without_definition_first_is_refused():
    name, data, ext = syn("syn0.hwpx")
    c = Client(data, ext, fresh_dir())
    model = c.wire()
    first = model["sections"][0]["paragraphs"][0]
    first["items"] = [it for it in first["items"] if it.get("kind") != "secd"] or [{"t": "x", "cs": 0}]
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)


def test_null_byte_paths_are_refused(server):
    status, _ = raw_request(server, "POST", "/api/open", json.dumps({"path": "a\x00.hwpx"}).encode())
    assert status == 400


@pytest.mark.parametrize("ext", ["hwp", "hwpx"])
def test_a_new_note_with_a_bad_number_format_is_refused_not_a_500(ext):
    from fuzz_lib import Refused

    doc = HwpxDocument()
    doc.add_paragraph("text")
    c = Client(doc.to_hwp_bytes() if ext == "hwp" else doc.to_bytes(), ext, fresh_dir(), "n")
    auto = {"tmp": "a1", "cs": 0, "kind": "autoNum", "numType": "FOOTNOTE", "number": 1, "format": -1, "prefix": "",
            "suffix": ")", "sup": False}
    body = {"tmp": "p1", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0,
            "items": [auto, {"t": " x", "cs": 0}]}
    note = {"tmp": "n1", "cs": 0, "kind": "footnote", "number": 1,
            "lists": [{"tmp": "l1", "vAlign": "TOP", "paragraphs": [body]}]}
    c.model["sections"][0]["paragraphs"][0]["items"].append(note)
    with pytest.raises(Refused, match="format"):  # used to raise ValueError (a 500) in the HWP 5.0 writer
        c.save()
    c.model["sections"][0]["paragraphs"][0]["items"].pop()
    c.save()  # and the document is as it was


# -- waves 7-8 (found by test_fuzz_new.py / test_fuzz_endpoints.py) ----------------------------------------------------------


@pytest.mark.parametrize("ext", ["hwp", "hwpx"])
@pytest.mark.parametrize("junk", ["\x00", 5, None, [], {"items": 3}])
def test_a_master_page_with_a_junk_paragraph_is_refused_not_a_500(ext, junk):
    """check_structure used to look at the body only: the master pages' paragraphs reached code that calls ``.get``."""
    name, data, _ = next(s for s in synthetic_sources() if s[0] == f"syn0.{ext}")
    c = Client(data, ext, fresh_dir())
    model = c.wire()
    model["sections"][0]["masterPages"] = [{"tmp": "m1", "type": "BOTH", "pageNumber": 0,
                                            "paragraphs": [{"tmp": "mp1", "ps": 0, "st": 0, "pageBreak": False,
                                                            "columnBreak": False, "ecs": 0, "items": []}, junk]}]
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)
    for bad in ("x", 3, [None], [[]]):
        model["sections"][0]["masterPages"] = bad
        with pytest.raises(ApiError):
            c.session.save(c.doc, model, None)
    model["sections"][0]["masterPages"] = []
    c.session.save(c.doc, model, None)  # the document is as it was


@pytest.mark.parametrize("ext", ["hwp", "hwpx"])
@pytest.mark.parametrize("where", ["text", "bookmark", "style", "merge", "memo", "index", "meta"])
def test_a_lone_surrogate_anywhere_in_the_model_is_refused_not_a_500(ext, where):
    """JSON "\\ud800" gives a str that neither UTF-8 nor UTF-16 can write: the writers raised UnicodeEncodeError."""
    name, data, _ = next(s for s in synthetic_sources() if s[0] == f"syn0.{ext}")
    c = Client(data, ext, fresh_dir())
    model = c.wire()
    p = model["sections"][0]["paragraphs"][1]
    bad = "a\ud800b"
    if where == "text":
        p["items"][0]["t"] = bad
    elif where == "bookmark":
        p["items"].append({"tmp": "b1", "cs": 0, "kind": "bookmark", "name": bad})
    elif where == "style":
        model["styles"][0]["name"] = bad
    elif where == "merge":
        p["items"] += [{"tmp": "f1", "cs": 0, "kind": "fieldBegin", "fieldType": "MAILMERGE", "name": bad},
                       {"tmp": "f2", "cs": 0, "kind": "fieldEnd", "begin": "f1"}]
    elif where == "memo":
        p["items"] += [{"tmp": "f1", "cs": 0, "kind": "fieldBegin", "fieldType": "MEMO", "name": "", "author": bad,
                        "date": "", "lists": [{"tmp": "l1", "paragraphs": [{"tmp": "q1", "ps": 0, "st": 0, "pageBreak": False,
                                                                           "columnBreak": False, "ecs": 0, "items": [{"t": "x", "cs": 0}]}]}]},
                       {"tmp": "f2", "cs": 0, "kind": "fieldEnd", "begin": "f1"}]
    elif where == "index":
        p["items"].append({"tmp": "i1", "cs": 0, "kind": "indexMark", "first": bad, "second": ""})
    else:
        model["meta"] = {"title": bad}
    before = c.path.read_bytes()
    with pytest.raises(ApiError):
        c.session.save(c.doc, model, None)
    assert c.path.read_bytes() == before
    c.save()  # the session still works


@pytest.mark.parametrize("ext", ["hwp", "hwpx"])
def test_renaming_only_a_merge_field_is_saved(ext):
    """The MAILMERGE branch of the field editors did not report a change: a rename alone was dropped on save (HWPX)."""
    from fuzz_lib import walk_items

    name, data, _ = next(s for s in synthetic_sources() if s[0] == f"syn1.{ext}")
    c = Client(data, ext, fresh_dir())
    c.model["sections"][0]["paragraphs"][1]["items"] += [
        {"tmp": "m1", "cs": 0, "kind": "fieldBegin", "fieldType": "MAILMERGE", "name": "회사"},
        {"t": "{{회사}}", "cs": 0}, {"tmp": "m2", "cs": 0, "kind": "fieldEnd", "begin": "m1"}]
    c.save()
    [field] = [it for it in walk_items(c.model) if it.get("fieldType") == "MAILMERGE"]
    field["name"] = "성명"  # nothing else changes
    c.save()
    reopened = load(c.path.read_bytes()).export()
    assert [it["name"] for it in walk_items(reopened) if it.get("fieldType") == "MAILMERGE"] == ["성명"]


@pytest.mark.parametrize("password", ["\ud800", "a\udc00", 5, [], {"a": 1}, True])
def test_distribution_password_that_cannot_be_hashed_is_a_400(server, password):
    name, data, ext = syn("syn0.hwpx")
    folder = fresh_dir()
    c = Client(data, ext, folder, "d", session=server.session)
    body = json.dumps({"model": c.wire(), "path": str(folder / "out.hwp"), "password": password}).encode()
    status, answer = raw_request(server, "POST", f"/api/doc/{c.doc.id}/distribution", body)
    assert status == 400 and json.loads(answer)["error"], (status, answer[:200])
    assert not (folder / "out.hwp").exists()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_very_deep_or_long_formula_is_a_formula_error_not_a_stack_overflow():
    """``=((((...1...))))`` and a chain of 100000 terms overflowed the stack (a RangeError, which the editor did not
    catch): such formulas are refused with a FormulaError."""
    script = """
    import * as F from %r;
    const out = [];
    for (const text of ['='+'('.repeat(100000)+'1'+')'.repeat(100000), '='+'-'.repeat(100000)+'1', '='+Array(100000).fill('1').join('+'),
                        '='+'SUM('.repeat(5000)+'1'+')'.repeat(5000), '='+'2^'.repeat(30000)+'2']) {
      try { F.resultText(text, {rows: 1, cols: 1, row: 0, col: 0, number: () => 0}); out.push('shown'); }
      catch (e) { out.push(e.constructor.name); }
      out.push(F.checkSyntax(text) === null ? 'ok' : 'error');
    }
    console.log(JSON.stringify(out));
    """ % str(Path(__file__).parent.parent / "src/opendocs_hwp/app/static/js/formula.js")
    run = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr[-400:]
    assert json.loads(run.stdout.strip().splitlines()[-1]) == ["shown", "error"] * 5
    # a formula of sane size and depth still works
    ok = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script.split("const out")[0] +
                         "console.log(F.evaluate('=(((1+2)*3))', {rows: 1, cols: 1, row: 0, col: 0, number: () => 0}));"],
                        capture_output=True, text=True, timeout=60)
    assert ok.stdout.strip() == "9", ok.stderr[-300:]


@pytest.mark.parametrize("ext", ["hwp", "hwpx"])
@pytest.mark.parametrize("bad", [[1, 2], "덧말", 5, None])
def test_dutmal_or_compose_fields_that_are_not_an_object_are_a_400(ext, bad):
    """A known 덧말 / 글자 겹침 whose ``dutmal`` / ``compose`` became a list or a string was a 500 (AttributeError)."""
    from fuzz_lib import walk_items

    _, data, _ = next(s for s in synthetic_sources() if s[0] == f"syn1.{ext}")
    c = Client(data, ext, fresh_dir())
    c.model["sections"][0]["paragraphs"][1]["items"] += [
        {"tmp": "d1", "cs": 0, "kind": "dutmal", "inline": True,
         "dutmal": {"main": "본말", "sub": "덧말", "pos": "TOP", "align": "CENTER", "ratio": 0, "option": 0, "style": 0}},
        {"tmp": "k1", "cs": 0, "kind": "compose", "inline": True, "compose": {"text": "12", "frame": "SHAPE_CIRCLE"}}]
    c.save()
    before = c.path.read_bytes()
    for kind in ("dutmal", "compose"):
        model = json.loads(json.dumps(c.model))
        [it] = [i for i in walk_items(model) if i.get("kind") == kind]
        it[kind] = bad
        with pytest.raises(ApiError):
            c.session.save(c.doc, model, None)
        assert c.path.read_bytes() == before
    c.save()  # the session still works


# -- third fuzz round (test_fuzz_wave3.py) -----------------------------------------------------------------------


@pytest.mark.parametrize("ext", ["hwpx", "hwp"])
def test_equation_script_with_a_carriage_return_is_kept_in_both_formats_and_through_conversion(ext):
    """A raw CR in XML text is read back as LF: the HWPX equation script lost it, and so did a HWP -> HWPX conversion."""
    from fuzz_lib import POS, walk_items
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    script = "a\rb\nc\r\r{d}"
    _, data, _ = next(s for s in synthetic_sources() if s[0] == f"syn0.{ext}")
    c = Client(data, ext, fresh_dir())
    c.model["sections"][0]["paragraphs"][-1]["items"].append(
        {"tmp": "q", "cs": 0, "kind": "equation", "inline": True, "width": 2400, "height": 3200, "zOrder": 0, "outMargin": [0, 0, 0, 0],
         "pos": dict(POS), "eq": {"script": script, "size": 1000, "color": "#000000", "lineMode": "CHAR", "baseLine": 61}})
    c.save()

    def scripts(blob):
        return [it["eq"]["script"] for it in walk_items(load(blob).export()) if it.get("kind") == "equation"]

    out = c.path.read_bytes()
    assert scripts(out)[-1] == script
    other = hwpx_to_hwp(out) if ext == "hwpx" else hwp_to_hwpx(out)
    assert scripts(other)[-1] == script
    assert scripts(hwp_to_hwpx(other) if ext == "hwpx" else hwpx_to_hwp(other))[-1] == script


def test_a_file_name_the_file_system_refuses_is_a_400_not_a_500(server):
    folder = fresh_dir()
    doc = HwpxDocument()
    doc.add_paragraph("가")
    path = folder / "a.hwpx"
    path.write_bytes(doc.to_bytes())
    status, answer = raw_request(server, "POST", "/api/open", json.dumps({"path": str(path)}).encode())
    payload = json.loads(answer)
    long_name = str(folder / ("x" * 300))
    for kind, extra in (("save", {"path": long_name + ".hwpx"}), ("export", {"path": long_name + ".docx", "format": "docx"}),
                        ("export", {"path": long_name + ".txt", "format": "txt"})):
        before = sorted(p.name for p in folder.iterdir())
        status, answer = raw_request(server, "POST", f"/api/doc/{payload['id']}/{kind}", json.dumps({"model": payload["model"], **extra}).encode())
        assert status == 400, (kind, status, answer[:200])
        assert sorted(p.name for p in folder.iterdir()) == before
    status, answer = raw_request(server, "POST", f"/api/doc/{payload['id']}/save", json.dumps({"model": payload["model"]}).encode())
    assert status == 200  # the session still saves


def test_comments_and_processing_instructions_in_a_chart_part_do_not_stop_an_edit():
    import copy
    import xml.etree.ElementTree as ET

    from opendocs_hwp import chart as CH
    from opendocs_hwp.app import ole as OLEA
    from test_editor_chart2 import HANCOM

    xml = HANCOM.replace(b"</c:ser>", b"<!-- a comment --><?pi data?></c:ser>", 1).replace(b"</c:plotArea>", b"<!-- c --></c:plotArea>", 1)
    old = CH.parse_chart(xml)
    new = copy.deepcopy(old)
    new["series"][0].update(color="#ff0000", line="#00ff00", lineWidth=1.5)  # (this went through ``ensure`` on every child)
    new["chartArea"] = {"fill": "#ffeedd", "line": "#336699", "lineWidth": 2, "dash": "dash"}
    out = CH.apply_chart(xml, old, OLEA.check_chart(new, old))
    ET.fromstring(out)
    assert CH.parse_chart(out)["series"][0]["color"] == "#ff0000"


def test_a_chart_without_a_legend_has_no_legend_overlay_or_size():
    from opendocs_hwp import chart as CH
    from opendocs_hwp.app import ole as OLEA

    chart = CH.default_chart("col")
    chart.update(legend="", legendOverlay=True, legendSize=8)
    checked = OLEA.check_chart(chart)
    assert checked["legendOverlay"] is False and checked["legendSize"] is None
    back = CH.parse_chart(CH.build_chart_xml(checked))
    assert (back["legend"], back["legendOverlay"], back["legendSize"]) == ("", False, None)


def test_pathological_markdown_emphasis_does_not_take_quadratic_time():
    import time

    from opendocs_hwp.importers import markdown as MD

    t0 = time.time()
    for text in ("*a *" * 20000 + "___", "*" * 20000 + "text" + "*" * 20000, "_a*" * 15000, "**a_" * 15000 + "b" * 100):
        MD.import_(text.encode())
    assert time.time() - t0 < 25, "emphasis parsing is quadratic again"  # (it took 35 s for the second text alone)
    out = MD.import_(("*" * 200 + "x" + "*" * 200).encode())  # still a document
    assert load(out).export()["sections"]


def test_a_paragraph_of_many_runs_is_merged_in_linear_time():
    """merged_items joined runs two at a time: 100k one-character runs took over a second, and a hostile file hung the export."""
    import time

    from opendocs_hwp.app.common import merged_items

    def took(n):
        runs = [{"t": "x", "cs": 0} for _ in range(n)]
        t0 = time.perf_counter()
        out = merged_items(runs)
        assert out == [{"t": "x" * n, "cs": 0}]
        return time.perf_counter() - t0

    small = min(took(50000) for _ in range(3))
    big = min(took(400000) for _ in range(2))
    assert big < small * 8 * 4, (small, big)  # 8 times the runs: about 8 times the time (quadratic: about 64)
    assert merged_items([{"t": "a", "cs": 0}, {"t": "", "cs": 1}, {"t": "b", "cs": 1}, {"k": 1}, {"t": "c", "cs": 1}]) == [{"t": "a", "cs": 0}, {"t": "b", "cs": 1}, {"k": 1}, {"t": "c", "cs": 1}]


def test_a_manifest_item_for_a_linked_file_is_not_a_missing_part():
    import io
    import zipfile

    from opendocs_hwp.hwpx.validate import validate_hwpx

    doc = HwpxDocument()
    doc.add_paragraph("x")
    src = zipfile.ZipFile(io.BytesIO(doc.to_bytes()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            blob = src.read(info.filename)
            if info.filename == "Contents/content.hpf":
                blob = blob.replace(b"</opf:manifest>", b"<opf:item id=\"v1\" href=\"C:\\\\x\\\\a.avi\" media-type=\"video/avi\" isEmbeded=\"0\"/></opf:manifest>", 1)
            z.writestr(info, blob)
    assert not [i for i in validate_hwpx(out.getvalue()) if i.severity == "error" and "not in the package" in i.message]
