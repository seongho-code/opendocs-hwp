"""HWP 5.0 columns, connectors, gradients, text art, form objects and memos (14th round, viewer findings).

Record layouts follow the Apache-2.0 hwplib reader code (read for layouts only) and 한글-saved samples.
"""

import io
import os
import re
import struct
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpFile, HwpxDocument, validate_hwp
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.writer import hwpx_to_hwp

RUN = '<hp:run charPrIDRef="0"><hp:t>MARK</hp:t></hp:run>'


def convert(snippet: str, *, valid: bool = True) -> tuple[bytes, HwpFile]:
    doc = HwpxDocument()
    doc.add_paragraph("MARK")
    buf = io.BytesIO()
    doc.save(buf, format="hwpx")
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "Contents/section0.xml":
                text = data.decode("utf-8")
                assert RUN in text
                data = text.replace(RUN, snippet).encode("utf-8")
            dst.writestr(info, data)
    hwp = hwpx_to_hwp(out.getvalue())
    if valid:
        assert validate_hwp(hwp) == []
    return hwp, HwpFile.open(hwp)


def ctrl_records(f: HwpFile, ctrl: str) -> list[R.Record]:
    cid = ctrl.encode("latin-1")[::-1]
    return [r for r in f.records("BodyText/Section0") if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == cid]


def hwpx_section(hwpx: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(hwpx)) as z:
        return z.read("Contents/section0.xml").decode("utf-8")


# -- columns --------------------------------------------------------------------

UNEQUAL = ('<hp:run charPrIDRef="0"><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="3" sameSz="0" '
           'sameGap="0"><hp:colSz width="6552" gap="873"/><hp:colSz width="12234" gap="873"/>'
           '<hp:colSz width="12236" gap="0"/><hp:colLine type="SOLID" width="0.12 mm" color="#FF0000"/></hp:colPr>'
           '</hp:ctrl><hp:t>MARK</hp:t></hp:run>')
EQUAL = ('<hp:run charPrIDRef="0"><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="2" sameSz="1" '
         'sameGap="1134"><hp:colLine type="DASH" width="0.2 mm" color="#0000FF"/></hp:colPr>'
         '</hp:ctrl><hp:t>MARK</hp:t></hp:run>')


def test_unequal_columns_layout():
    # attr, attr2, then (width, gap) per column, then the separator line; no gap word [관찰: hwplib]
    _hwp, f = convert(UNEQUAL)
    rec = ctrl_records(f, "cold")[-1]
    attr = struct.unpack_from("<H", rec.data, 4)[0]
    assert attr >> 12 & 1 == 0 and attr >> 2 & 0xFF == 3
    assert struct.unpack_from("<H", rec.data, 6)[0] == 0
    assert struct.unpack_from("<6H", rec.data, 8) == (6552, 873, 12234, 873, 12236, 0)
    ltype, lwidth, lcolor = struct.unpack_from("<BBI", rec.data, 20)
    assert ltype == 1 and lcolor == 0x0000FF and len(rec.data) == 26


def test_equal_columns_layout():
    _hwp, f = convert(EQUAL)
    rec = ctrl_records(f, "cold")[-1]
    attr, gap, attr2 = struct.unpack_from("<HHH", rec.data, 4)
    assert attr >> 12 & 1 == 1 and gap == 1134 and attr2 == 0 and len(rec.data) == 16


def test_columns_round_trip_through_hwpx():
    hwp, _f = convert(UNEQUAL)
    back = hwpx_section(HwpFile.open(hwp).to_hwpx())
    sizes = re.findall(r'<hp:colSz width="(\d+)" gap="(\d+)"/>', back)
    assert sizes == [("6552", "873"), ("12234", "873"), ("12236", "0")]
    assert 'sameSz="0"' in back and 'color="#FF0000"' in back
    hwp2 = hwpx_to_hwp(HwpFile.open(hwp).to_hwpx())
    assert ctrl_records(HwpFile.open(hwp2), "cold")[-1].data == ctrl_records(HwpFile.open(hwp), "cold")[-1].data


def test_parse_build_column_def_inverse():
    for data in (ctrl_records(convert(UNEQUAL)[1], "cold")[-1].data, ctrl_records(convert(EQUAL)[1], "cold")[-1].data):
        f = R.parse_column_def(data)
        assert R.build_column_def(f["attr"], f["same"], f["gap"], f["attr2"], f["pairs"], f["line"]) == data
