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


# -- connect lines ---------------------------------------------------------------------------


def test_connect_record_layout_is_points_kind_ids_controlpoints_zero():
    from opendocs_hwp.hwp5 import shape_ext as SX

    spec = {"connType": "STROKE_ONEWAY", "points": [[100, 200], [3000, 400]], "start": {"ref": 7, "idx": 1},
            "end": {"ref": 9, "idx": 3}, "ctrl": [[10, 20, 2], [30, 40, 3]]}
    d = SX.connect_record(spec)
    # [관찰: hwplib] start x y, end x y, kind, start id, start point, end id, end point, count, points, 4 zero bytes
    assert struct.unpack_from("<4i", d, 0) == (100, 200, 3000, 400)
    assert struct.unpack_from("<I4I", d, 16) == (4, 7, 1, 9, 3)
    assert struct.unpack_from("<I", d, 36)[0] == 2
    assert struct.unpack_from("<iiH", d, 40) == (10, 20, 2) and struct.unpack_from("<iiH", d, 50) == (30, 40, 3)
    assert len(d) == 40 + 20 + 4 and d[-4:] == bytes(4)
    assert SX.parse_connect(d) == spec


# -- text art --------------------------------------------------------------------------------


def test_textart_record_layout_is_corners_strings_then_int32_fields():
    from opendocs_hwp.hwp5 import shape_ext as SX

    ta = {"text": "글맵시", "fontName": "함초롬돋움", "fontStyle": "BOLD", "fontType": "TTF", "textShape": "ARCH_UP",
          "lineSpacing": 120, "charSpacing": 100, "align": "CENTER",
          "pts": [[0, 0], [9000, 0], [9000, 3000], [0, 3000]]}
    d = SX.textart_record(ta, (9000, 3000))
    assert struct.unpack_from("<8i", d, 0) == (0, 0, 9000, 0, 9000, 3000, 0, 3000)
    assert struct.unpack_from("<H", d, 32)[0] == 3 and d[34:40].decode("utf-16-le") == "글맵시"
    pos = 34 + 6
    for text in ("함초롬돋움", "BOLD"):
        n = struct.unpack_from("<H", d, pos)[0]
        assert d[pos + 2:pos + 2 + 2 * n].decode("utf-16-le") == text
        pos += 2 + 2 * n
    # font kind (1 TTF), shape (48 ARCH_UP), line spacing, character spacing, alignment (2 center), shadow kind,
    # shadow offset x and y, shadow colour, outline point count
    assert struct.unpack_from("<5i", d, pos) == (1, 48, 120, 100, 2)
    assert struct.unpack_from("<iiiIi", d, pos + 20) == (0, 0, 0, 0xB2B2B2, 0) and len(d) == pos + 40
    back = SX.parse_textart(d)
    assert back["text"] == "글맵시" and back["textShape"] == "ARCH_UP" and back["align"] == "CENTER"
    assert back["pts"] == ta["pts"]


def test_textart_names_and_numbers():
    from opendocs_hwp.hwp5 import shape_ext as SX

    assert len(SX.TEXTART_OWPML_SHAPES) == 55 and SX.TEXTART_OWPML_SHAPES[42] == "RECTANGLE"
    assert SX.TEXTART_OWPML_SHAPES[48:50] == ("ARCH_UP", "ARCH_DOWN") and SX.TEXTART_OWPML_SHAPES[16] == "WAVE1"
    assert SX.TEXTART_ALIGNS[:3] == ("LEFT", "RIGHT", "CENTER")
    for legacy, name in SX.TEXTART_ALIAS.items():
        ta = {"text": "t", "fontName": "f", "fontStyle": "REGULAR", "fontType": "TTF", "textShape": legacy,
              "lineSpacing": 100, "charSpacing": 100, "align": "LEFT", "pts": None}
        assert SX.parse_textart(SX.textart_record(ta, (100, 50)))["textShape"] == name


def test_shadow_transparency_is_the_last_of_the_six_bytes():
    from opendocs_hwp.hwp5 import shape_ext as SX

    d = SX.shadow_bytes({"type": "PARELLEL_RIGHTBOTTOM", "color": "#808080", "offsetX": 283, "offsetY": 283, "alpha": 40})
    assert len(d) == 22 and d[16:21] == bytes(5) and d[21] == 40
    assert SX.parse_shadow(d, 0)["alpha"] == 40


# -- gradient --------------------------------------------------------------------------------


def test_gradient_fill_is_a_byte_and_five_int32():
    from xml.etree import ElementTree as ET
    from opendocs_hwp.hwp5.writer import fill_bytes
    from opendocs_hwp.hwpx import namespaces as ns

    brush = ET.fromstring('<hc:fillBrush xmlns:hc="%s"><hc:gradation type="LINEAR" angle="90" centerX="0" centerY="0" '
                          'step="50" colorNum="2" stepCenter="50" alpha="0"><hc:color value="#FF0000"/>'
                          '<hc:color value="#0000FF"/></hc:gradation></hc:fillBrush>' % ns.HC)
    d = fill_bytes(brush)
    assert struct.unpack_from("<I", d, 0)[0] == 4
    assert d[4] == 1 and struct.unpack_from("<5i", d, 5) == (90, 0, 0, 50, 2)
    assert struct.unpack_from("<II", d, 25) == (0x0000FF, 0xFF0000)  # COLORREF: red, blue
    assert struct.unpack_from("<I", d, 33)[0] == 1 and d[37] == 50  # extra size 1: the blur centre


# -- form objects ----------------------------------------------------------------------------


def test_combo_box_gets_the_selected_text_property():
    from opendocs_hwp.hwp5 import formobj as FO

    f = FO.Form("comboBox")
    f.attrs["selectedValue"] = "busan"
    f.items = [("서울", "seoul"), ("부산", "busan")]
    rec = FO.parse_record(FO.new_record(f))
    names = [p.name for p in dict((p.name, p) for p in rec.props)["ComboBoxSet"].value]
    assert names[:5] == ["ListBoxRows", "ListBoxWidth", "EditEnable", "SelectedValue", "Text"] and "ItemCount" in names
    form = FO.form_from_props("comboBox", rec.props)
    assert form.items == f.items and form.attrs["selectedValue"] == "busan"
    # a change of the selection updates the text; an untouched object keeps its bytes
    form.attrs["selectedValue"] = "seoul"
    props = FO.props_from_form(form, rec.props)
    combo = dict((p.name, p) for p in props)["ComboBoxSet"].value
    assert FO.from_units(next(p for p in combo if p.name == "Text").value) == "서울"
