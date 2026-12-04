"""The original image size of an HWP 5.0 picture is read after the picture effects, not from the record's end.

[관찰] 한글 5.1-saved forms (2026-12-04) have 91-byte SHAPE_COMPONENT_PICTURE records with no effects: the effect
flags (u32 0) end at byte 82, the image width and height follow, then one more byte. Reading the last 8 bytes gave
a size off by one byte (millions wide), and the editor drew the picture so large that nothing of it showed.
"""

from __future__ import annotations

import base64
import struct

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.hwp5_model import picture_dim
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.writer import hwpx_to_hwp

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def _with_trailing_byte(data: bytes) -> bytes:
    """Our writer's picture record (90 bytes) with the extra byte 한글 5.1 writes after the image size."""
    cfb = CompoundFile.open(data)
    recs = R.parse_records(R.decompress(cfb.read("BodyText/Section0")))
    hit = 0
    for r in recs:
        if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE:
            assert len(r.data) == 90
            r.data = r.data + b"\x01"
            hit += 1
    assert hit == 1
    cfb.write("BodyText/Section0", R.compress(R.serialize_records(recs)))
    return cfb.to_bytes()


def _picture(model: dict) -> dict:
    for p in model["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if it.get("kind") == "picture":
                return it
    raise AssertionError("no picture")


def _hwp() -> tuple[bytes, tuple[int, int]]:
    doc = HwpxDocument()
    doc.add_paragraph("그림")
    doc.add_picture(PNG, width=3000, height=2000)
    data = hwpx_to_hwp(doc.to_bytes())
    rec = next(r for r in R.parse_records(R.decompress(CompoundFile.open(data).read("BodyText/Section0")))
               if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE)
    return data, struct.unpack_from("<2I", rec.data, 82)


def test_the_size_follows_the_effects_with_or_without_a_trailing_byte():
    data, dim = _hwp()
    assert dim[0] > 0 and dim[1] > 0
    for blob in (data, _with_trailing_byte(data)):
        pic = _picture(load(blob).export())
        assert pic["imgDim"] == list(dim)
        assert pic["crop"] == [0, 0, dim[0], dim[1]]


def test_a_record_without_a_size_or_with_unreadable_effects_has_none():
    rec = bytearray(82)
    assert picture_dim(bytes(rec), []) is None
    assert picture_dim(bytes(rec) + struct.pack("<II", 7500, 7500), []) == (7500, 7500)
    assert picture_dim(bytes(rec) + struct.pack("<II", 7500, 7500) + b"\x00", []) == (7500, 7500)
    assert picture_dim(bytes(rec) + struct.pack("<II", 7500, 7500), None) is None


def test_saving_the_picture_unchanged_keeps_the_trailing_byte():
    data = _with_trailing_byte(_hwp()[0])
    adapter = load(data)
    adapter.export()
    out = adapter.to_bytes()
    recs = R.parse_records(R.decompress(CompoundFile.open(out).read("BodyText/Section0")))
    (rec,) = [r for r in recs if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE]
    assert len(rec.data) == 91 and rec.data[-1] == 1
