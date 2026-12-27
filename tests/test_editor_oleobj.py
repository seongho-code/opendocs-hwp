"""Embedded OLE objects (server side): what each kind of file becomes, the picture, inserting into both formats, reading
back, taking the file out byte for byte, replacing, moving, deleting, the conversions HWPX <-> HWP 5.0, and hostile
input (never a server error). The browser side is in test_editor_oleobj_e2e.py."""

from __future__ import annotations

import copy
import io
import json
import os
import random
import struct
import threading
import urllib.parse
import uuid
import zipfile
import zlib
from http.client import HTTPConnection
from pathlib import Path

import pytest

from opendocs_hwp import history as H
from opendocs_hwp import ole as OLE
from opendocs_hwp import ole_embed as EMB
from opendocs_hwp import ole_picture as PIC
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CfbError, CompoundFile
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

import ole_lib
from test_editor_ole import oles_of, pos, with_items
from test_editor_pictures import check, make_file
from test_editor_server import request
from test_editor_tables import FORMATS, open_doc, save

XLSX = ole_lib.xlsx()


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def http(srv, method, path, body=b"", headers=None):
    port = srv.server_address[1]
    conn = HTTPConnection("127.0.0.1", port, timeout=60)
    h = {"Host": f"127.0.0.1:{port}", "X-OpenDocs-Token": srv.session.token, **(headers or {})}
    conn.request(method, path, body=body or None, headers=h)
    resp = conn.getresponse()
    data = resp.read()
    out = (resp.status, dict(resp.getheaders()), data)
    conn.close()
    return out


def post_object(srv, doc_id, data, name="표.xlsx"):
    status, _, body = http(srv, "POST", f"/api/doc/{doc_id}/object?name={urllib.parse.quote(name)}", data,
                           {"Content-Type": "application/octet-stream"})
    return status, json.loads(body)


def take_out(srv, doc_id, src):
    return http(srv, "GET", f"/api/doc/{doc_id}/olefile/{urllib.parse.quote(src)}")


def new_object(up: dict, tmp: str = "o1", inline: bool = True, **kw) -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "ole", "inline": inline, "width": up["width"], "height": up["height"], "zOrder": 0,
            "outMargin": [0, 0, 0, 0], "pos": pos(), "className": up["className"], "src": up["id"]} | kw


def saved(server, tmp_path, hwp, data=XLSX, name="표.xlsx", **kw):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    status, up = post_object(server, doc["id"], data, name)
    assert status == 200, up
    save(server, doc, with_items(doc, new_object(up, **kw)))
    return path, doc, up


# -- the object itself -----------------------------------------------------------------


@pytest.mark.parametrize("name,data,kind,prog", [
    ("표.xlsx", XLSX, "xlsx", "Excel.Sheet.12"),
    ("글.docx", ole_lib.docx(), "docx", "Word.Document.12"),
    ("발표.pptx", ole_lib.pptx(), "pptx", "PowerPoint.Show.12"),
    ("옛.xls", ole_lib.old_office("Workbook"), "xls", "Excel.Sheet.8"),
    ("옛.doc", ole_lib.old_office("WordDocument"), "doc", "Word.Document.8"),
    ("옛.ppt", ole_lib.old_office("PowerPoint Document"), "ppt", "PowerPoint.Show.8"),
    ("메모.txt", "안녕하세요".encode(), "package", "Package"),
    ("묶음.zip", ole_lib.zipped({"a.txt": "a"}), "package", "Package"),
])
def test_what_a_file_becomes_and_comes_back(name, data, kind, prog):
    made = EMB.embed(data, name)
    assert made.kind == kind and made.warning == ""
    info = OLE.describe(made.data)
    assert info.prog_id == prog
    assert struct.unpack_from("<I", made.data)[0] == len(made.data) - 4
    cf = OLE.open_compound(made.data)
    assert cf.root.clsid == uuid.UUID(made.cls.clsid).bytes_le
    assert {"\x01Ole", "\x01CompObj", "\x02OlePres000"} <= set(cf.streams())
    picture, mime = OLE.view(made.data)
    assert mime == "image/svg+xml" and b"<text" in picture
    got_name, got = EMB.extract(made.data)
    if kind in ("xls", "doc", "ppt"):
        old, new = CompoundFile.open(data), CompoundFile.open(got)
        assert new.streams() == old.streams()
        assert all(new.read(s) == old.read(s) for s in old.streams())
        assert got_name == f"개체.{kind}"
    else:
        assert got == data
        assert got_name == (name if kind == "package" else f"개체.{kind}")


def test_old_office_keeps_its_own_compobj_and_clsid_matches_the_class():
    mine = EMB.comp_obj_stream(EMB.CLASSES["xls"])
    data = ole_lib.old_office("Workbook", extra={"\x01CompObj": mine + b"tail"})
    cf = OLE.open_compound(EMB.embed(data, "a.xls").data)
    assert cf.read("\x01CompObj") == mine + b"tail"


def test_a_big_package_uses_the_difat_and_comes_back():
    data = random.Random(1).randbytes(8 * 1024 * 1024)
    made = EMB.embed(data, "big.bin")
    assert EMB.extract(made.data) == ("big.bin", data)


def test_the_sheet_picture_shows_values_formats_borders_and_cached_formulas():
    drawing = PIC.sheet_drawing(XLSX)
    texts = [op[3] for op in drawing.ops if op[0] == "text"]
    assert texts == ["품목", "수량", "금액", "사과", "3", "4,500", "배", "12", "36,000", "합계", "40500"]
    assert any(op[0] == "line" and op[6] == 2 for op in drawing.ops)  # the medium bottom border
    assert any(op[0] == "rect" and op[5] == "#ddebf7" for op in drawing.ops)
    assert drawing.width == (14 * 7 + 5) + 2 * (9 * 7 + 5) + 1


def test_number_formats():
    f = PIC.format_number
    assert f(45000, 14, None) == "2023-03-15"
    assert f(0.5, 9, None) == "50%"
    assert f(1234.5, 4, None) == "1,234.50"
    assert f(3.0, 0, None) == "3"
    assert f(1 / 3, 0, None) == "0.3333333333"
    assert f(45000.5, 164, "yyyy\"년\" m\"월\" d\"일\" hh:mm") == "2023-03-15 12:00"
    assert f(1e300, 3, None) == "1e+300"


def test_merged_cells_and_a_big_sheet_stay_small():
    rows = [[f"r{r}c{c}" for c in range(30)] for r in range(400)]
    drawing = PIC.sheet_drawing(ole_lib.xlsx(rows, sheet_extra='<mergeCells><mergeCell ref="A1:C2"/></mergeCells>'))
    assert drawing.width <= PIC.MAX_WIDTH + 1 and drawing.height <= PIC.MAX_HEIGHT + 1
    assert len(drawing.ops) < 2000


def test_an_empty_or_odd_workbook_gets_an_icon():
    for data in (ole_lib.xlsx([]), ole_lib.zipped({"[Content_Types].xml": "<Types/>", "xl/workbook.xml": "<broken"})):
        made = EMB.embed(data, "빈.xlsx")
        assert made.kind == "xlsx" and "빈.xlsx".encode("cp949") in OLE.open_compound(made.data).read("\x02OlePres000")


@pytest.mark.parametrize("form,fmt", [("wmf", OLE.CF_METAFILEPICT), ("emf", OLE.CF_ENHMETAFILE), ("dib", OLE.CF_DIB)])
def test_every_presentation_form_is_read_back(form, fmt):
    made = EMB.embed(XLSX, "a.xlsx", presentation=form)
    got, body = OLE.ole_presentation(OLE.open_compound(made.data))
    assert got == fmt
    picture, mime = OLE.view(made.data)
    if form == "dib":
        assert mime == "image/bmp"
    else:
        assert mime == "image/svg+xml" and "사과".encode() in picture and b'text-anchor="end"' in picture
    if form == "emf":
        assert struct.unpack_from("<I", body, 48)[0] == len(body)  # the header states the size


def test_a_probe_without_picture_or_clsid():
    made = EMB.embed(XLSX, "a.xlsx", presentation=None, clsid=False)
    cf = OLE.open_compound(made.data)
    assert "\x02OlePres000" not in cf.streams() and cf.root.clsid == b"\x00" * 16
    assert OLE.view(made.data)[1] == "image/svg+xml"  # the placeholder


def test_names():
    assert EMB.safe_name("..\\..\\a/b/보고서.xlsx") == "보고서.xlsx"
    assert EMB.safe_name("a‮fdp.txt") == "afdp.txt"
    assert EMB.safe_name("con.txt") == "_con.txt"
    assert EMB.safe_name("\x00<>:. . ") == "개체"
    assert len(EMB.safe_name("가" * 500 + ".xlsx")) <= 100
    assert EMB.download_name("x.exe") == "x.exe.bin" and EMB.download_name("x.exe. ") == "x.exe.bin"


@pytest.mark.parametrize("name,data", [
    ("a.exe", b"MZ\x90\x00"), ("a.txt", b"MZ\x90\x00"), ("run.sh", b"echo"), ("run", b"#!/bin/sh\n"),
    ("a.EXE .", b"x"), ("page.html", b"<script>"), ("a.lnk", b"x"), ("a.bin", b"\x7fELF\x02"),
    ("fake.xlsx", b"not a workbook"), ("fake.doc", ole_lib.old_office("Workbook")[:600]), ("empty.txt", b""),
])
def test_refused_files(name, data):
    with pytest.raises(EMB.EmbedError):
        EMB.embed(data, name)


def test_macro_documents_warn():
    with_vba = ole_lib.xlsx(extra={"xl/vbaProject.bin": b"x"})
    made = EMB.embed(with_vba, "m.xlsm")
    assert made.kind == "xlsm" and "매크로" in made.warning
    assert EMB.embed(with_vba, "m.xlsx").kind == "xlsm"
    old = EMB.embed(ole_lib.old_office("Workbook", extra={"_VBA_PROJECT_CUR/x": b"y"}), "m.xls")
    assert old.kind == "xls" and "매크로" in old.warning


def test_an_encrypted_document_is_a_package():
    data = ole_lib.old_office("EncryptedPackage")
    made = EMB.embed(data, "s.xlsx")
    assert made.kind == "package" and "암호" in made.warning and EMB.extract(made.data) == ("s.xlsx", data)


def test_bombs_and_dtds_are_refused():
    big = ole_lib.xlsx(extra={f"xl/media/z{i}.bin": b"\x00" * (50 * 1024 * 1024) for i in range(9)})
    with pytest.raises(EMB.EmbedError, match="너무 큰"):
        EMB.embed(big, "bomb.xlsx")
    laugh = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa">]><worksheet>&a;</worksheet>'
    with pytest.raises(EMB.EmbedError, match="DOCTYPE"):
        EMB.embed(ole_lib.xlsx(extra={"xl/worksheets/sheet1.xml": laugh}), "x.xlsx")


def test_a_huge_cell_reference_or_width_does_no_harm():
    sheet = ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<cols><col min="1" max="999999999" width="1e999"/></cols><sheetData>'
             '<row r="999999999" ht="nan"><c r="ZZZ9999999"><v>1e999</v></c></row>'
             '<row r="1"><c r="A1"><v>9e99999</v></c></row></sheetData>'
             '<mergeCells><mergeCell ref="A1:ZZZ9999999"/></mergeCells></worksheet>')
    assert EMB.embed(ole_lib.xlsx(extra={"xl/worksheets/sheet1.xml": sheet}), "a.xlsx").kind == "xlsx"


# -- broken compound files ---------------------------------------------------------------


def _patched(data: bytes, at: int, value: int) -> bytes:
    out = bytearray(data)
    struct.pack_into("<I", out, at, value)
    return bytes(out)


def hostile_cfbs():
    good = ole_lib.old_office("Workbook")
    yield _patched(good, 0x30, 0xFFFFFFF0)  # no directory
    yield _patched(good, 0x2C, 0xFFFFFF)  # huge number of FAT sectors
    yield _patched(_patched(good, 0x48, 0xFFFFFFF0), 0x44, 0)  # DIFAT count and start
    yield good[:30] + struct.pack("<H", 40) + good[32:]  # sector size 1 TB
    fat_at = 512  # the first sector after the header is the FAT
    looping = bytearray(good)
    for i in range(1, 64):
        struct.pack_into("<I", looping, fat_at + 4 * i, 1)
    yield bytes(looping)
    yield good[:600]
    rng = random.Random(7)
    for _ in range(300):
        out = bytearray(good)
        for _ in range(rng.randrange(1, 12)):
            out[rng.randrange(0, len(out))] = rng.randrange(256)
        yield bytes(out)


def test_broken_compound_files_never_crash():
    for data in hostile_cfbs():
        try:
            EMB.embed(data, "a.xls")
        except EMB.EmbedError:
            pass
        item = OLE.with_size(data)
        EMB.extract(item)
        OLE.view(item)


def test_streams_that_share_sectors_are_bounded():
    cf = CompoundFile()
    cf.write("big", b"a" * 200_000)
    for i in range(200):
        cf.write(f"s{i}", b"b" * 5000)
    data = bytearray(cf.to_bytes())
    dir_start = struct.unpack_from("<I", data, 0x30)[0]
    base = (dir_start + 1) * 512
    entries = [base + 128 * k for k in range(202)]
    big = next(e for e in entries if data[e:e + 6] == "big".encode("utf-16-le"))
    for e in entries[1:]:  # every stream claims the big chain
        data[e + 0x74:e + 0x80] = data[big + 0x74:big + 0x80]
    with pytest.raises(CfbError):
        CompoundFile.open(bytes(data))


def test_mutated_items_never_crash_extract_or_view():
    rng = random.Random(3)
    base = EMB.embed(b"hello" * 2000, "a.txt").data
    for _ in range(400):
        out = bytearray(base)
        for _ in range(rng.randrange(1, 16)):
            out[rng.randrange(4, len(out))] = rng.randrange(256)
        EMB.extract(bytes(out))
        OLE.view(bytes(out))
    for n in range(0, 200, 7):
        EMB.parse_native(EMB.native_stream("a.txt", b"xyz")[:n])


# -- in documents -------------------------------------------------------------------------


@FORMATS
def test_a_new_object_is_saved_and_read_back_and_taken_out(server, tmp_path, hwp):
    path, doc, up = saved(server, tmp_path, hwp)
    assert up["name"] == "표.xlsx" and up["type"] == "xlsx" and up["className"] == "Microsoft Excel Worksheet"
    (back,) = oles_of(check(path, hwp))
    assert back["embed"] == {"name": "개체.xlsx", "type": "xlsx", "size": len(XLSX)}
    assert back["className"] == "Microsoft Excel Worksheet" and back["src"].startswith("ole~")
    assert (back["inline"], back["width"], back["height"]) == (True, up["width"], up["height"])
    fresh = open_doc(server, path)
    status, headers, body = take_out(server, fresh["id"], back["src"])
    assert status == 200 and body == XLSX
    assert headers["Content-Type"] == "application/octet-stream" and headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Content-Disposition"] == "attachment; filename*=UTF-8''%EA%B0%9C%EC%B2%B4.xlsx"
    # before and after saving, the upload is served too, under the name it came with
    status, headers, body = take_out(server, doc["id"], up["id"])
    assert status == 200 and body == XLSX and "%ED%91%9C.xlsx" in headers["Content-Disposition"]
    status, headers, body = http(server, "GET", f"/api/doc/{doc['id']}/bin/{up['id']}")
    assert status == 200 and headers["Content-Type"] == "image/svg+xml"
    if hwp:
        hf = HwpFile.open(path.read_bytes())
        names = [n for n in hf.cfb.streams() if n.upper().endswith(".OLE")]
        assert names == ["BinData/BIN0001.OLE"]
    else:
        pkg = HwpxPackage.open(path.read_bytes())
        item = next(m for m in pkg.manifest() if m.href.endswith(".ole"))
        assert item.media_type == "application/ole" and item.element.get("isEmbeded") == "0"
        section = pkg.read("Contents/section0.xml").decode()
        assert 'objectType="EMBEDDED"' in section and f'binaryItemIDRef="{item.id}"' in section


@FORMATS
def test_an_untouched_object_is_saved_byte_identical(server, tmp_path, hwp):
    path, _, _ = saved(server, tmp_path, hwp)
    before = path.read_bytes()
    again = open_doc(server, path)
    save(server, again, again["model"])
    assert path.read_bytes() == before


@FORMATS
def test_floating_move_resize_delete(server, tmp_path, hwp):
    path, doc, up = saved(server, tmp_path, hwp, inline=False)
    fresh = open_doc(server, path)
    model = copy.deepcopy(fresh["model"])
    (it,) = oles_of(model)
    assert it["inline"] is False
    it.update(width=20000, height=9000)
    it["pos"] = pos(horzRelTo="PAGE", vertRelTo="PAGE", horzOffset=3000, vertOffset=4000, textWrap="BEHIND_TEXT")
    save(server, fresh, model)
    (back,) = oles_of(check(path, hwp))
    assert (back["width"], back["height"], back["pos"]["horzOffset"]) == (20000, 9000, 3000)
    assert load(path.read_bytes()).export()
    for p in model["sections"][0]["paragraphs"]:
        p["items"] = [i for i in p["items"] if i.get("kind") != "ole"]
    save(server, fresh, model)
    assert oles_of(check(path, hwp)) == []


@FORMATS
def test_replace_and_undo(server, tmp_path, hwp):
    path, _, _ = saved(server, tmp_path, hwp)
    doc = open_doc(server, path)
    original = doc["model"]
    (it,) = oles_of(original)
    other = ole_lib.xlsx([["바뀐 값", 1]])
    _, up = post_object(server, doc["id"], other, "새.xlsx")
    model = copy.deepcopy(original)
    (changed,) = oles_of(model)
    changed.update(src=up["id"], className=up["className"])
    save(server, doc, model)
    (back,) = oles_of(check(path, hwp))
    assert EMB.extract(load(path.read_bytes()).ole_item_bytes(back["src"][4:]))[1] == other
    assert (back["width"], back["height"]) == (it["width"], it["height"])
    save(server, doc, original)  # undo, then save again
    (back,) = oles_of(check(path, hwp))
    assert EMB.extract(load(path.read_bytes()).ole_item_bytes(back["src"][4:]))[1] == XLSX


@FORMATS
def test_two_objects_and_the_same_upload_twice(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, a = post_object(server, doc["id"], XLSX)
    _, b = post_object(server, doc["id"], b"text", "a.txt")
    save(server, doc, with_items(doc, new_object(a, "o1"), new_object(a, "o2"), new_object(b, "o3")))
    items = oles_of(check(path, hwp))
    assert [i["embed"]["type"] for i in items] == ["xlsx", "xlsx", "txt"]
    assert items[2]["embed"]["name"] == "a.txt" and items[0]["src"] == items[1]["src"]


@FORMATS
def test_conversion_keeps_the_embedded_bytes(server, tmp_path, hwp):
    path, _, _ = saved(server, tmp_path, hwp, data=ole_lib.docx(), name="a.docx")
    before = load(path.read_bytes())
    (src,) = oles_of(before.export())
    item = before.ole_item_bytes(src["src"][4:])
    if hwp:
        data, warnings = convert_ex(path.read_bytes())
        assert validate_hwpx(data) == [] and warnings == []
    else:
        data = hwpx_to_hwp(path.read_bytes())
        assert validate_hwp(data) == []
    after = load(data)
    (dst,) = oles_of(after.export())
    assert after.ole_item_bytes(dst["src"][4:]) == item
    assert dst["embed"] == src["embed"] and (dst["width"], dst["height"]) == (src["width"], src["height"])


@FORMATS
def test_bad_new_objects_write_nothing(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, up = post_object(server, doc["id"], b"text", "a.txt")
    before = path.read_bytes()
    for change in ({"src": "o99"}, {"src": "u1"}, {"width": 0}, {"height": "1"}, {"inline": 1}, {"src": None}):
        save(server, doc, with_items(doc, new_object(up, **change)), expect=400)
    assert path.read_bytes() == before


def test_upload_refusals_are_400_with_a_message(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    for name, data in [("a.exe", b"MZ"), ("a.xlsx", b"PK\x03\x04junk"), ("a.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"),
                       ("x", b"")]:
        status, body = post_object(server, doc["id"], data, name)
        assert status == 400 and body["error"], (name, body)
    status, _, _ = http(server, "POST", f"/api/doc/{doc['id']}/object?name=a", b"", {"Content-Length": str(21 * 1024 * 1024)})
    assert status == 413
    status, _, _ = http(server, "POST", f"/api/doc/{doc['id']}/object?name=a", b"x", {"X-OpenDocs-Token": "no"})
    assert status == 403
    for src in ("o9", "ole~999", "ole~x", "u1", "ole~", "..%2F..", "ole~-1"):
        status, _, body = take_out(server, doc["id"], src)
        assert status == 404, (src, status, body)


def test_hostile_uploads_over_http_never_500(server, tmp_path):
    doc = open_doc(server, make_file(tmp_path, False))
    for i, data in enumerate(hostile_cfbs()):
        if i % 6:
            continue
        status, body = post_object(server, doc["id"], data, "a.xls" if i % 12 else "a.bin")
        assert status in (200, 400), body
    rng = random.Random(5)
    for _ in range(40):
        data = bytearray(XLSX)
        for _ in range(rng.randrange(1, 20)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        status, body = post_object(server, doc["id"], bytes(data), "a.xlsx")
        assert status in (200, 400), body


@FORMATS
def test_exports_do_not_break(server, tmp_path, hwp):
    path, doc, _ = saved(server, tmp_path, hwp)
    for fmt in ("txt", "md", "html", "docx", "odt"):
        status, _, body = http(server, "POST", f"/api/doc/{doc['id']}/export",
                               json.dumps({"format": fmt, "model": load(path.read_bytes()).export()}).encode(),
                               {"Content-Type": "application/json"})
        assert status < 500, (fmt, body[:300])


SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("name", ["hwplib/basic_ole.hwp", "hwpxlib/reader_writer_SimpleOLE.hwpx"])
def test_the_paint_object_of_a_sample_gives_its_bitmap_and_stays(server, tmp_path, name):
    source = Path(SAMPLES) / name
    path = tmp_path / source.name
    path.write_bytes(source.read_bytes())
    doc = open_doc(server, path)
    (it,) = oles_of(doc["model"])
    assert it["embed"]["name"] == "개체.bmp"
    status, _, body = take_out(server, doc["id"], it["src"])
    native = OLE.open_compound(load(path.read_bytes()).ole_item_bytes(it["src"][4:])).read("\x01Ole10Native")
    assert status == 200 and body[:2] == b"BM" and body == native[4:4 + struct.unpack_from("<I", native)[0]]
    before = load(path.read_bytes())
    before.export()
    item = before.ole_item_bytes(it["src"][4:])
    save(server, doc, doc["model"])
    after = load(path.read_bytes())
    (again,) = oles_of(after.export())
    assert after.ole_item_bytes(again["src"][4:]) == item  # the object's data is not touched


# -- what was deleted or replaced leaves the file ---------------------------------------


SECRET = b"SECRET-ROW-" * 500  # does not compress to itself: looked for after unpacking everything


def everything(data: bytes) -> bytes:
    """All the bytes a file holds, with every ZIP member, stream and deflated stream unpacked."""
    out = [data]
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = [z.read(n) for n in z.namelist()]
    else:
        cf = CompoundFile.open(data)
        parts = [cf.read(s) for s in cf.streams()]
    for part in parts:
        try:
            part = zlib.decompress(part, -15)
        except zlib.error:
            pass
        out.append(part)
    return b"".join(out)


def objects_of(model):
    return [i["embed"]["name"] for i in oles_of(model)]


@FORMATS
def test_a_deleted_file_leaves_the_document_and_undo_brings_it_back(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, keep = post_object(server, doc["id"], b"keep me " * 100, "keep.txt")
    _, gone = post_object(server, doc["id"], SECRET, "gone.txt")
    both = with_items(doc, new_object(keep, "o1"), new_object(gone, "o2"))
    save(server, doc, both)
    assert SECRET in everything(path.read_bytes())
    doc = open_doc(server, path)
    with_both = doc["model"]
    without = copy.deepcopy(with_both)
    for p in without["sections"][0]["paragraphs"]:
        p["items"] = [i for i in p["items"] if i.get("kind") != "ole" or i["embed"]["name"] != "gone.txt"]
    save(server, doc, without)
    data = path.read_bytes()
    assert SECRET not in everything(data) and b"keep me " * 100 in everything(data)
    assert objects_of(check(path, hwp)) == ["keep.txt"]
    # the editor can still show and save what it can undo to
    src = next(i["src"] for i in oles_of(with_both) if i["embed"]["name"] == "gone.txt")
    assert take_out(server, doc["id"], src)[2] == SECRET
    assert http(server, "GET", f"/api/doc/{doc['id']}/bin/{src}")[0] == 200
    save(server, doc, with_both)  # undo
    assert objects_of(check(path, hwp)) == ["keep.txt", "gone.txt"] and SECRET in everything(path.read_bytes())
    save(server, doc, without)  # redo
    assert SECRET not in everything(path.read_bytes())
    # a later object gets its own place, and a second save changes nothing
    _, more = post_object(server, doc["id"], b"more", "more.txt")
    newer = copy.deepcopy(without)
    host = next(p for p in newer["sections"][0]["paragraphs"] if any(i.get("kind") == "ole" for i in p["items"]))
    host["items"].append(new_object(more, "o9"))
    save(server, doc, newer)
    assert objects_of(check(path, hwp)) == ["keep.txt", "more.txt"] and SECRET not in everything(path.read_bytes())


@FORMATS
def test_a_replaced_file_leaves_the_document_also_after_a_failed_save(server, tmp_path, hwp):
    path, _, _ = saved(server, tmp_path, hwp, data=SECRET, name="old.txt")
    doc = open_doc(server, path)
    original = doc["model"]
    _, up = post_object(server, doc["id"], b"new", "new.txt")
    replaced = copy.deepcopy(original)
    (it,) = oles_of(replaced)
    it.update(src=up["id"], className=up["className"])
    bad = copy.deepcopy(replaced)
    oles_of(bad)[0]["width"] = 0
    save(server, doc, bad, expect=400)
    assert SECRET in everything(path.read_bytes())
    save(server, doc, replaced)
    assert SECRET not in everything(path.read_bytes()) and objects_of(check(path, hwp)) == ["new.txt"]
    save(server, doc, bad, expect=400)
    save(server, doc, original)
    assert SECRET in everything(path.read_bytes()) and objects_of(check(path, hwp)) == ["old.txt"]


@FORMATS
def test_a_shared_file_stays_until_its_last_object_goes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    _, up = post_object(server, doc["id"], SECRET, "a.txt")
    two = with_items(doc, new_object(up, "o1"), new_object(up, "o2"))
    save(server, doc, two)
    doc = open_doc(server, path)
    one = copy.deepcopy(doc["model"])
    host = next(p for p in one["sections"][0]["paragraphs"] if len([i for i in p["items"] if i.get("kind") == "ole"]) == 2)
    del host["items"][next(k for k, i in enumerate(host["items"]) if i.get("kind") == "ole")]
    save(server, doc, one)
    assert SECRET in everything(path.read_bytes()) and objects_of(check(path, hwp)) == ["a.txt"]
    host["items"] = [i for i in host["items"] if i.get("kind") != "ole"]
    save(server, doc, one)
    assert SECRET not in everything(path.read_bytes())


@FORMATS
def test_versions_and_unreferenced_data_of_the_file_are_left_alone(server, tmp_path, hwp):
    path, doc, _ = saved(server, tmp_path, hwp, data=SECRET, name="old.txt")
    doc = open_doc(server, path)
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/save",
                              {"model": doc["model"], "author": "a", "description": "with the file"})
    assert status == 200, body
    without = copy.deepcopy(doc["model"])
    for p in without["sections"][0]["paragraphs"]:
        p["items"] = [i for i in p["items"] if i.get("kind") != "ole"]
    save(server, doc, without)
    adapter = load(path.read_bytes())
    c = H.open_bytes(path.read_bytes())
    assert H.has_history(c)
    assert SECRET not in everything(H.strip(path.read_bytes()))
    assert SECRET in everything(H.read_snapshot(c, 1)[0])  # the version still holds the file
    assert objects_of(adapter.export()) == []
