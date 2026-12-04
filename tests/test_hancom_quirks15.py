"""Things 한글-saved forms do that our own files never did (seen in public notices and forms, 2026-12-04).

* a lone field end (character 4) in a body paragraph with no field start anywhere: 한글 shows the paragraph as if
  it were not there; HWP -> HWPX conversion drops it with a warning instead of refusing the file;
* a shape's ``hp:offset y="4294967295"`` (-1 written unsigned) in HWPX: HWPX -> HWP writes it as a signed number;
* ``cold`` before ``secd`` in a section's first paragraph: the editor saves such a file as it is.
"""

from __future__ import annotations

import base64
import re
import struct

import pytest

from helpers import read_part, rebuild_zip
from opendocs_hwp import HwpFile, HwpxDocument, validate_hwp
from opendocs_hwp.app import sections
from opendocs_hwp.app.common import EditError
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def _patch_section(data: bytes, fn) -> bytes:
    xml = read_part(data, "Contents/section0.xml").decode("utf-8")
    new = fn(xml)
    assert new != xml
    return rebuild_zip(data, replace={"Contents/section0.xml": new.encode("utf-8")})


def test_a_lone_field_end_is_dropped_in_conversion_with_a_warning():
    doc = HwpxDocument()
    doc.add_paragraph("앞")
    doc.add_paragraph("뒤")
    hwpx = _patch_section(doc.to_bytes(), lambda s: s.replace(
        "<hp:t>뒤</hp:t>", '<hp:t>뒤</hp:t></hp:run><hp:run charPrIDRef="0"><hp:ctrl>'
        '<hp:fieldEnd beginIDRef="777" fieldid="0"/></hp:ctrl>', 1))
    hwp = hwpx_to_hwp(hwpx)
    texts = [r.data for r in HwpFile.open(hwp).records("BodyText/Section0") if r.tag == R.TAG_PARA_TEXT]
    assert any(struct.unpack_from("<H", t, k)[0] == 4 for t in texts for k in range(0, len(t) - 1, 2))
    data, warnings = convert_ex(hwp)
    assert any("field end without a field start" in w for w in warnings)
    assert not [i for i in validate_hwpx(data) if i.severity == "error"]
    xml = read_part(data, "Contents/section0.xml").decode("utf-8")
    assert "fieldEnd" not in xml and "뒤" in xml


def test_a_shape_offset_written_unsigned_is_signed_in_hwp():
    doc = HwpxDocument()
    doc.add_paragraph("그림")
    doc.add_picture(PNG, width=2000, height=2000)
    hwpx = _patch_section(doc.to_bytes(), lambda s: re.sub(r'<hp:offset x="0" y="0"/>',
                                                          '<hp:offset x="0" y="4294967295"/>', s, count=1))
    hwp = hwpx_to_hwp(hwpx)
    assert not [i for i in validate_hwp(hwp) if i.severity == "error"]
    comps = [r.data for r in HwpFile.open(hwp).records("BodyText/Section0") if r.tag == R.TAG_SHAPE_COMPONENT]
    assert comps and struct.unpack_from("<i", comps[0], 12)[0] == -1  # $pic twice, then x, y


def _section(first_items: list[dict]) -> dict:
    return {"key": "s0", "paragraphs": [{"key": "p0", "items": first_items + [{"t": "글"}]}]}


def test_the_column_definition_may_come_before_the_section_definition():
    sections.check_model({"sections": [_section([{"kind": "cold", "c": "c1"}, {"kind": "secd", "c": "c0"}])]})
    sections.check_model({"sections": [_section([{"kind": "secd", "c": "c0"}, {"kind": "cold", "c": "c1"}])]})
    with pytest.raises(EditError):
        sections.check_model({"sections": [_section([{"kind": "cold", "c": "c1"}])]})
    with pytest.raises(EditError):  # after text it is not the section's definition
        sections.check_model({"sections": [{"key": "s0", "paragraphs": [
            {"key": "p0", "items": [{"t": "글"}, {"kind": "secd", "c": "c0"}]}]}]})
