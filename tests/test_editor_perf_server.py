"""Server side of the performance work (complexity checks: how often something is done, never how long it takes, so a
busy machine cannot fail them): lists of a big table are looked up once, plain HWP paragraphs are not decoded a character
at a time, XML escaping and validation read each thing once, and a save after one edit rewrites only the part that changed.

The browser side is in test_editor_perf.py, the benchmark in perf_bench.py (OPENDOCS_HWP_PERF=1).
"""

from __future__ import annotations

import copy
import io
import random
import struct
import threading
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import hwp5_model
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import document as H5
from opendocs_hwp.hwp5 import validate as hwp5_validate
from opendocs_hwp.hwpx import validate as hwpx_validate
from opendocs_hwp.hwpx import xmltree
from perf_bench import parts
from perf_heavy import CASES, build_case

FORMATS = pytest.mark.parametrize("fmt", ["hwpx", "hwp"])


@pytest.fixture()
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENDOCS_HWP_CACHE", str(tmp_path / "cache"))
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def open_doc(server, path: Path):
    doc = server.session.open(str(path))
    return doc, copy.deepcopy(server.session.payload(doc)["model"])


def first_text(model: dict) -> dict:
    for sec in model["sections"]:
        for p in sec["paragraphs"]:
            for it in p["items"]:
                if "t" in it:
                    return it
    raise AssertionError("no text")


def test_a_table_of_many_cells_is_applied_without_a_search_per_cell(tmp_path, monkeypatch):
    """HWP: every cell used to look for its owner from the table down and re-read the table's list headers (quadratic)."""
    ad = load(build_case("bigtable", "hwp", 0.3))  # 60 x 20 cells
    model = ad.export()
    calls = {"groups": 0}
    real = hwp5_model.Hwp5Adapter._list_groups

    def counting(self, node):
        calls["groups"] += 1
        return real(self, node)

    monkeypatch.setattr(hwp5_model.Hwp5Adapter, "_list_groups", counting)
    first_text(model)["t"] += "x"
    ad.apply(model)
    assert calls["groups"] < 20, calls  # one per control, not one per cell (1200)
    assert b"x" in ad.to_bytes()


def test_plain_hwp_paragraphs_are_read_without_a_token_per_character(monkeypatch):
    ad = load(build_case("mixed1000", "hwp", 0.05))
    decoded = {"n": 0}
    real = hwp5_model.decode_text

    def counting(data):
        decoded["n"] += 1
        return real(data)

    monkeypatch.setattr(hwp5_model, "decode_text", counting)
    model = ad.export()
    paragraphs = sum(len(s["paragraphs"]) for s in model["sections"])
    assert paragraphs > 50
    # only paragraphs with controls (footnotes, tables, pictures, ...) take the general loop
    assert decoded["n"] < paragraphs // 2, (decoded, paragraphs)


def test_plain_paragraph_fast_path_gives_what_the_general_loop_gives(monkeypatch):
    doc = HwpxDocument()
    doc.add_paragraph("가나다 abc " * 30)
    p = doc.add_paragraph("")
    p.add_run("굵게 ", bold=True)
    p.add_run("😀 emoji and 𠀀 outside the BMP", italic=True)
    p.add_run(" 보통")
    doc.add_paragraph("")
    doc.add_paragraph("tab\there and\nline break")
    data = doc.to_hwp_bytes()
    fast = load(data).export()
    monkeypatch.setattr(hwp5_model.Hwp5Adapter, "_plain_text", staticmethod(lambda node: None))
    slow = load(data).export()
    strip = lambda m: m["sections"]  # noqa: E731  (keys are random per adapter: compare the content)
    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in ("key", "c")}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x
    assert clean(strip(fast)) == clean(strip(slow))


def test_scan_text_says_what_decode_text_says():
    rnd = random.Random(7)
    specials = [0, 9, 10, 13, 24, 30, 1, 2, 3, 11, 12, 21, 23, 4, 5, 8, 14, 15, 17, 18, 22]
    for _ in range(400):
        words = []
        for _ in range(rnd.randint(0, 40)):
            words.append(rnd.choice(specials) if rnd.random() < 0.3 else rnd.randint(32, 0xFFFF))
        data = struct.pack(f"<{len(words)}H", *words) + (b"\x00" if rnd.random() < 0.1 else b"")
        toks = H5.decode_text(data)
        last, extended = H5.scan_text(data)
        assert last == (-1 if not toks else toks[-1].code), (words, last)
        assert extended == sum(1 for t in toks if t.code in H5.EXTENDED_CONTROLS), words


def test_xml_escaping_fast_path_is_the_slow_path():
    slow_illegal = xmltree._ILLEGAL_XML_CHARS

    def slow_text(v):
        v = slow_illegal.sub("", v)
        return v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")

    def slow_attr(v):
        v = slow_illegal.sub("", v)
        v = v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
        return v.replace("\n", "&#10;").replace("\r", "&#13;").replace("\t", "&#9;")

    rnd = random.Random(3)
    alphabet = list("가나abc &<>\"'\n\r\t\x00\x01\x0b\x1f￾￿😀") + ["plain"]
    for _ in range(500):
        v = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 12)))
        assert xmltree._escape_text(v) == slow_text(v), repr(v)
        assert xmltree._escape_attr(v) == slow_attr(v), repr(v)


def test_hwpx_validation_reads_each_part_once(monkeypatch):
    data = build_case("sections20", "hwpx", 0.1)
    calls = []
    real = hwpx_validate.ET.fromstring

    def counting(text, *a, **k):
        calls.append(1)
        return real(text, *a, **k)

    monkeypatch.setattr(hwpx_validate.ET, "fromstring", counting)
    assert [i for i in hwpx_validate.validate_hwpx(data) if i.severity == "error"] == []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml_parts = [n for n in z.namelist() if n.endswith((".xml", ".hpf", ".rdf"))]
    assert len(calls) <= len(xml_parts), (len(calls), len(xml_parts))  # was: every section twice


@FORMATS
@pytest.mark.parametrize("case", list(CASES))
def test_unchanged_save_of_a_heavy_document_is_byte_identical(server, tmp_path, case, fmt):
    path = tmp_path / f"{case}.{fmt}"
    path.write_bytes(build_case(case, fmt, 0.05))
    before = path.read_bytes()
    doc, model = open_doc(server, path)
    server.session.save(doc, model, None)
    assert path.read_bytes() == before
    # the baseline of a saved file is read again after the answer (bigger files); a second save still works
    server.session.save(doc, copy.deepcopy(model), None)
    assert path.read_bytes() == before


@FORMATS
def test_a_save_after_one_edit_rewrites_only_the_section_that_changed(server, tmp_path, monkeypatch, fmt):
    path = tmp_path / f"s.{fmt}"
    path.write_bytes(build_case("sections20", fmt, 0.25))  # 5 sections
    before = path.read_bytes()
    doc, model = open_doc(server, path)
    assert len(model["sections"]) == 5
    serialized = []
    if fmt == "hwpx":
        real = xmltree.serialize
        monkeypatch.setattr(xmltree, "serialize", lambda part: (serialized.append(1), real(part))[1])
    sec = model["sections"][2]
    next(it for p in sec["paragraphs"] for it in p["items"] if "t" in it)["t"] += "x"
    server.session.save(doc, model, None)
    changed = {k for k, v in parts(path.read_bytes()).items() if parts(before).get(k) != v}
    sections = {k for k in changed if "section" in k.lower() or k.startswith("BodyText")}
    assert len(sections) == 1, changed
    if fmt == "hwpx":
        assert len(serialized) <= 3, len(serialized)  # the section, and at most the package's small bookkeeping parts


def test_a_refused_save_of_a_big_table_rolls_back(server, tmp_path):
    path = tmp_path / "t.hwp"
    path.write_bytes(build_case("bigtable", "hwp", 0.2))
    before = path.read_bytes()
    doc, model = open_doc(server, path)
    broken = copy.deepcopy(model)
    first_text(broken)["cs"] = 99999  # a character shape that does not exist
    with pytest.raises(Exception):
        server.session.save(doc, broken, None)
    assert path.read_bytes() == before
    server.session.save(doc, copy.deepcopy(model), None)  # the adapter is as before: the good model saves
    assert path.read_bytes() == before
