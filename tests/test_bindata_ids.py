"""BIN_DATA references: one rule everywhere.

A picture, a fill or a bullet refers to the *storage id* of a BIN_DATA record (the id field that names the
``BinData/BINnnnn`` stream), never to the record's position in DocInfo. The two are equal in most files; these tests use
a file whose ids do not run 1, 2, 3 ... in record order, in the HWP 5.0 adapter (read, upload, save), in the HWP 5.0 →
HWPX converter and in the reader.
"""

from __future__ import annotations

import copy
import struct

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.hwpx_model import HwpxAdapter
from opendocs_hwp.app.server import Session, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile

from test_editor_pictures import new_picture, pictures_of
from test_editor_tables import para
from test_hwp5_writer import png

IMAGE_A, IMAGE_B, IMAGE_C = png(40, 20), png(8, 8), png(5, 12)


def with_ids(ids: list[int]) -> bytes:
    """A document with one picture per id, whose BIN_DATA records carry ``ids`` (in record order)."""
    doc = HwpxDocument()
    doc.add_paragraph("text")
    for image in (IMAGE_A, IMAGE_B)[: len(ids)]:
        doc.add_picture(image)
    f = HwpFile.open(doc.to_hwp_bytes())
    recs = [r for r in f.docinfo if r.tag == R.TAG_BIN_DATA]
    assert len(recs) == len(ids)
    old = [struct.unpack_from("<H", r.data, 2)[0] for r in recs]
    renamed = {}
    for rec, was, new in zip(recs, old, ids):
        data = bytearray(rec.data)
        struct.pack_into("<H", data, 2, new)
        rec.data = bytes(data)
        name = next(n for n in f.cfb.streams() if n.upper().startswith(f"BINDATA/BIN{was:04X}."))
        renamed[name] = (f"BinData/BIN{new:04X}." + name.rsplit(".", 1)[1], f.cfb.read(name))
    for name in renamed:
        f.cfb.delete(name)
    for name, data in renamed.values():
        f.cfb.write(name, data)
    f.mark_dirty("DocInfo")
    for stream in [s for s in f.cfb.streams() if s.startswith("BodyText/Section")]:
        for rec in f.records(stream):
            if rec.tag == R.TAG_SHAPE_COMPONENT_PICTURE:
                data = bytearray(rec.data)
                (ref,) = struct.unpack_from("<H", data, 71)
                struct.pack_into("<H", data, 71, ids[old.index(ref)])
                rec.data = bytes(data)
        f.mark_dirty(stream)
    return f.to_bytes()


def hwpx_pictures(data: bytes) -> list[bytes]:
    """The image bytes of the pictures of a converted document, in body order."""
    ad = HwpxAdapter(HwpxFile.open(data))
    return [ad.binary(p["src"])[0] for p in pictures_of(ad.export())]


def test_the_adapter_reads_pictures_by_storage_id():
    ad = load(with_ids([5, 3]))
    pics = pictures_of(ad.export())
    assert [p["src"] for p in pics] == ["5", "3"]
    assert ad.binary("5")[0] == IMAGE_A and ad.binary("3")[0] == IMAGE_B


def test_the_converter_resolves_pictures_by_storage_id():
    data = with_ids([5, 3])
    assert validate_hwp(data) == []
    assert hwpx_pictures(convert(data)) == [IMAGE_A, IMAGE_B]


def test_the_reader_and_the_converter_agree_on_a_file_with_the_usual_ids():
    assert hwpx_pictures(convert(with_ids([1, 2]))) == [IMAGE_A, IMAGE_B]


def test_an_uploaded_picture_gets_the_storage_id_not_the_record_index(tmp_path):
    """Records [5, 3]: the third record's position is 3, which is the storage id of the second record. The new
    picture has to name the id of its own record, not 3."""
    path = tmp_path / "ids.hwp"
    path.write_bytes(with_ids([5, 3]))
    session = Session()
    doc = session.open(str(path))
    model = copy.deepcopy(session.payload(doc)["model"])
    up = doc.adapter.uploads.add(IMAGE_C)
    host = para(tmp="host")
    host["items"] = [new_picture(up.id, 750, 750)]
    model["sections"][0]["paragraphs"].append(host)
    session.save(doc, model, None)
    data = path.read_bytes()
    assert validate_hwp(data) == []
    ad = load(data)
    pics = pictures_of(ad.export())
    assert len(pics) == 3
    assert [ad.binary(p["src"])[0] for p in pics] == [IMAGE_A, IMAGE_B, IMAGE_C]
    assert len({p["src"] for p in pics}) == 3
    assert hwpx_pictures(convert(data)) == [IMAGE_A, IMAGE_B, IMAGE_C]


def test_hwpx_to_hwp_to_hwpx_keeps_the_pictures():
    doc = HwpxDocument()
    doc.add_paragraph("text")
    doc.add_picture(IMAGE_A)
    doc.add_picture(IMAGE_B)
    assert hwpx_pictures(convert(doc.to_hwp_bytes())) == [IMAGE_A, IMAGE_B]

