"""The picture stored beside a chart's OOXML part (chart_picture.py, ole.chart_storage): every kind is drawn without
failing on odd data, it is renewed with every write of the chart, and a converted chart of an HWPX ``hp:ole`` becomes an
``hp:chart``."""

from __future__ import annotations

import copy
import io
import os
import random
import struct
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import chart as CH
from opendocs_hwp import chart_picture, ole_picture
from opendocs_hwp import ole as OLE
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_chart3d import KINDS, chart3d
from test_editor_ole import new_chart, oles_of, with_items
from test_editor_server import request  # noqa: F401
from test_editor_table3 import make_file
from test_editor_tables import FORMATS, check, open_doc, save, server  # noqa: F401

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
needs_samples = pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
PRES = "\x02OlePres000"

CHARTS = {k: CH.default_chart(k) for k in CH.TYPES}
CHARTS |= {f"3d-{k}-{g}": chart3d(k, g) for k, g in KINDS}
CHARTS |= {f"{k}-{g}": CH.normalize(CH.default_chart(k) | {"grouping": g}) for k in ("col", "bar", "line", "area")
           for g in ("stacked", "percent")}
CHARTS["surface"] = CH.normalize(CH.default_chart("col") | {"type": "surface", "is3d": True})
CHARTS["titled"] = CH.normalize(CH.default_chart("col") | {"title": "제목\n둘째 줄", "xTitle": "X", "yTitle": "Y 제목",
                                                           "labels": True, "legend": "b"})


def records_of(wmf: bytes) -> list[int]:
    at, out = 18, []
    while at + 6 <= len(wmf):
        size, fn = struct.unpack_from("<IH", wmf, at)
        out.append(fn)
        at += size * 2
    assert at == len(wmf)
    return out


@pytest.mark.parametrize("name", sorted(CHARTS))
def test_every_kind_has_a_picture(name):
    d = chart_picture.drawing(CHARTS[name], 45000, 22000)
    assert any(op[0] == "text" for op in d.ops) and len(d.ops) > 5
    assert 0x0324 in records_of(ole_picture.to_wmf(d))  # polygons
    assert ole_picture.to_emf(d)[40:44] == b" EMF" and len(ole_picture.to_dib(d)) > 40
    svg = OLE.wmf_to_svg(ole_picture.to_wmf(d))
    assert "<polygon" in svg or "<path" in svg


ODD = [None, 0, -1, 5, 1e14, -1e14, 1e300, float("nan"), float("inf"), "x", True]


def test_odd_data_never_breaks_the_picture():
    rng = random.Random(1228)
    bases = list(CHARTS.values())
    for _ in range(700):
        c = copy.deepcopy(rng.choice(bases))
        n, m = rng.choice([0, 1, 2, 5, 60]), rng.choice([0, 1, 2, 5])
        c["categories"] = [rng.choice(["a", "", "긴 이름 " * 30, "é☃", "\x00\n"]) for _ in range(n)]
        like = c["series"][0] if c["series"] else {"name": "s", "values": []}
        c["series"] = [like | {"name": f"s{k}", "values": [rng.choice(ODD) for _ in range(n)],
                               "explosion": rng.choice([None, 0, 400, 1e9]), "color": rng.choice([None, "none", "#12345", "#zzzzzz"])}
                       for k in range(m)]
        for role in ("val", "cat"):
            c["axes"] = dict(c.get("axes") or {})
            c["axes"][role] = dict(c["axes"].get(role) or {}) | {k: rng.choice(ODD[:8]) for k in ("min", "max", "major")}
        c["view3d"] = {k: rng.choice(ODD) for k in ("rotX", "rotY")} if c.get("is3d") else None
        for k in ("gapWidth", "overlap", "holeSize", "firstSliceAng"):
            c[k] = rng.choice([None, 0, 1e9, -1e9])
        d = chart_picture.drawing(c, rng.choice([0, 100, 45000, 10 ** 8]), rng.choice([0, 100, 22000, 10 ** 8]))
        records_of(ole_picture.to_wmf(d))
    records_of(ole_picture.to_wmf(chart_picture.drawing(None, 45000, 22000)))


def stream(storage: bytes, name: str = PRES) -> bytes:
    return OLE.open_compound(storage).read(name)


def test_the_picture_is_renewed_with_the_chart_and_only_then():
    a = CH.build_chart_xml(CH.default_chart("col"))
    b = CH.build_chart_xml(CH.default_chart("col") | {"title": "바뀐 제목"})
    first = OLE.chart_storage(a, None, (45000, 22000))
    assert OLE.chart_storage(a, first) == first  # the same chart: the same bytes
    second = OLE.chart_storage(b, first)
    assert stream(second) != stream(first) and "바뀐".encode("cp949") in stream(second)
    # the size of the picture is the size the chart is shown at (0.01 mm)
    assert struct.unpack_from("<II", stream(first), 28) == (45000 * 2540 // 7200, 22000 * 2540 // 7200)
    assert OLE.describe(second).kind == "chart"


def test_old_pictures_and_the_old_class_are_dropped():
    cf = OLE.CompoundFile()
    cf.write("Contents", b"old chart")
    cf.write("\x02OlePres000", b"old picture")
    cf.write("\x02OlePres001", b"older")
    cf.root.clsid = bytes.fromhex("8015725af05ace1183840020af2337f2")  # VtChart, as 한글's old chart storages have it
    out = OLE.open_compound(OLE.chart_storage(CH.build_chart_xml(CH.default_chart("col")), OLE.with_size(cf.to_bytes())))
    assert sorted(out.root.children) == [PRES, "OOXMLChartContents"] and out.root.clsid == bytes(16)
    assert out.read(PRES) != b"old picture"


def _hwp_storages(data: bytes) -> list[bytes]:
    f = HwpFile.open(data)
    return [R.decompress(f.cfb.read(s)) for s in f.cfb.streams() if s.upper().endswith(".OLE")]


def test_hwp_files_carry_the_picture(server, tmp_path):
    path = make_file(tmp_path, True, "p")
    doc = open_doc(server, path)
    item = new_chart("col")
    item["chart"]["categories"][0] = "서울특별"
    save(server, doc, with_items(doc, item))
    (first,) = _hwp_storages(path.read_bytes())
    assert "서울특별".encode("cp949") in stream(first)
    # an edit renews it
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    it["chart"]["categories"][0] = "부산광역"
    save(server, doc, model)
    assert validate_hwp(path.read_bytes()) == []
    (second,) = _hwp_storages(path.read_bytes())
    assert "부산광역".encode("cp949") in stream(second) and "서울특별".encode("cp949") not in stream(second)


def test_a_conversion_without_the_editor_draws_the_picture(server, tmp_path):
    path = make_file(tmp_path, False, "c")
    doc = open_doc(server, path)
    item = new_chart("pie")
    item["chart"]["title"] = "점유율"
    save(server, doc, with_items(doc, item))
    data = hwpx_to_hwp(path.read_bytes())
    (storage,) = _hwp_storages(data)
    assert "점유율".encode("cp949") in stream(storage)
    # read back as HWPX it is the chart, not the picture
    back = convert(data)
    assert validate_hwpx(back) == []
    assert oles_of(load(back).export())[0]["chart"]["title"] == "점유율"


@needs_samples
def test_a_converted_old_chart_of_hwpx_becomes_an_hp_chart_and_undo_brings_the_ole_back(server, tmp_path):
    path = tmp_path / "o.hwpx"
    path.write_bytes(convert((Path(SAMPLES) / "hwplib" / "basic_차트.hwp").read_bytes()))

    def parts() -> tuple[list[str], str, bytes]:
        with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
            ole = next(n for n in z.namelist() if n.startswith("BinData/"))
            return [n for n in z.namelist() if n.startswith("Chart/")], z.read("Contents/section0.xml").decode(), z.read(ole)

    charts, section, original = parts()
    assert not charts and "<hp:switch>" not in section
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    (it,) = oles_of(model)
    chart = CH.normalize({k: v for k, v in it["chart"].items() if k != "legacy"})
    chart["readonlyType"] = False
    it["chart"] = chart
    save(server, doc, model)
    charts, converted, _ = parts()
    assert charts == ["Chart/chart1.xml"] and 'chartIDRef="Chart/chart1.xml"' in converted
    case, default = converted.index("<hp:case"), converted.index("<hp:default")
    assert case < converted.index("<hp:chart ") < default < converted.index("<hp:ole ")
    check(path, False)
    # moved and resized while it is a chart, then undone and redone
    moved = copy.deepcopy(model)
    oles_of(moved)[0]["width"] = 20000
    save(server, doc, moved)
    assert oles_of(check(path, False))[0]["width"] == 20000
    save(server, doc, copy.deepcopy(doc["model"]))  # everything undone
    charts, section, ole = parts()
    assert not charts and "<hp:switch>" not in section and ole == original
    assert oles_of(check(path, False))[0]["chart"]["legacy"] is True
    save(server, doc, model)
    assert parts()[0] == ["Chart/chart1.xml"]
    # opened again, the chart is edited in its part
    again = open_doc(server, path)
    model = copy.deepcopy(again["model"])
    oles_of(model)[0]["chart"]["title"] = "다시"
    save(server, again, model)
    assert oles_of(check(path, False))[0]["chart"]["title"] == "다시"


def test_the_look_of_the_picture():
    texts = lambda c: [op[3] for op in chart_picture.drawing(c, 45000, 22000).ops if op[0] == "text"]
    assert "50" in texts(CH.normalize(CH.default_chart("col") | {"categories": ["a"], "series": [{"name": "s", "values": [40]}]}))
    assert "6" not in texts(chart3d("col")) and "5" in texts(chart3d("col"))
    area = texts(CHARTS["area-stacked"])
    assert area.index("계열 3") < area.index("계열 1")  # stacked areas: the legend from the top one down
    frame = chart_picture.drawing(CHARTS["col"], 45000, 22000).ops[0]
    assert frame[0] == "rect" and frame[6] == chart_picture.GREY
