"""HWP 5.0: new documents written from HwpxDocument (hwp5.writer).

Each feature here was also opened in 한글 (the macOS viewer) while it was
built; these tests pin the record layout that was checked there and make
sure every output passes the validator and reads back with HwpFile.
"""

import io
import os
import struct
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import pytest

from opendocs_hwp import HwpFile, HwpxDocument, PageSetup, units, validate_hwp
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import SIGNATURE, CompoundFile
from opendocs_hwp.hwp5.writer import SectionWriter, _Para, hwpx_to_hwp
from opendocs_hwp.hwpx import namespaces as ns


def png(width: int, height: int) -> bytes:
    rows = b"".join(b"\x00" + bytes((200, 40, 40)) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def written(doc: HwpxDocument) -> tuple[bytes, HwpFile]:
    data = doc.to_hwp_bytes()
    assert validate_hwp(data) == []
    return data, HwpFile.open(data)


def section_records(f: HwpFile) -> list[R.Record]:
    return f.records("BodyText/Section0")


def controls(f: HwpFile) -> list[tuple[bytes, R.Record]]:
    return [(r.data[:4][::-1], r) for r in section_records(f) if r.tag == R.TAG_CTRL_HEADER]


# -- text, formatting, file --------------------------------------------------------


def test_text_document_reads_back():
    doc = HwpxDocument()
    doc.add_paragraph("제목", bold=True, size=16, align="center")
    p = doc.add_paragraph("이름:\t홍길동")
    p.add_run(" 굵게", bold=True)
    doc.add_paragraph("첫 줄\n둘째 줄")
    data, f = written(doc)
    header = R.FileHeader.parse(CompoundFile.open(data).read("FileHeader"))
    assert header.version == (5, 1, 0, 1) and header.flags & R.FLAG_COMPRESSED
    assert [p.text for p in f.paragraphs] == ["제목", "이름:\t홍길동 굵게", "첫 줄\n둘째 줄"]
    assert len(f.paragraphs[1].char_shapes()) == 2  # the bold run has its own shape
    assert "개요 1" in [s.name for s in f.styles]


def test_save_picks_the_format_from_the_suffix(tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("형식 시험")
    doc.save(tmp_path / "a.hwp")
    doc.save(tmp_path / "a.hwpx")
    assert (tmp_path / "a.hwp").read_bytes()[:8] == SIGNATURE
    assert (tmp_path / "a.hwpx").read_bytes()[:2] == b"PK"
    buf = io.BytesIO()
    doc.save(buf, format="hwp")
    assert buf.getvalue()[:8] == SIGNATURE
    with pytest.raises(ValueError):
        doc.save(io.BytesIO(), format="doc")
    assert HwpFile.open(tmp_path / "a.hwp").text == "형식 시험"


def test_uncompressed_output():
    doc = HwpxDocument()
    doc.add_paragraph("압축 안 함")
    data = hwpx_to_hwp(doc.to_bytes(), compress=False)
    assert validate_hwp(data) == []
    assert not R.FileHeader.parse(CompoundFile.open(data).read("FileHeader")).flags & R.FLAG_COMPRESSED
    assert HwpFile.open(data).text == "압축 안 함"


def test_written_document_can_be_edited():
    doc = HwpxDocument()
    doc.add_paragraph("안녕하세요 세계")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    f = HwpFile.open(doc.to_hwp_bytes())
    assert f.replace_text("세계", "World") == 1
    f.tables[0].cell(1, 1).text = "라\n마"
    f.add_paragraph("추가 문단")
    out = f.to_bytes()
    assert validate_hwp(out) == []
    again = HwpFile.open(out)
    assert again.paragraphs[0].text == "안녕하세요 World" and again.paragraphs[-1].text == "추가 문단"
    assert again.tables[0].cell(1, 1).text == "라\n마"


# -- tables ------------------------------------------------------------------------


def test_tables_with_merges_and_header_rows():
    doc = HwpxDocument()
    t = doc.add_table(3, 3, data=[["항목", "수량", "비고"], ["사과", 3, ""], ["배", 5, "제철"]], header_rows=1)
    t.cell(0, 0).background = "#D9E2F3"
    t.merge(1, 2, 2, 2)
    _, f = written(doc)
    table = f.tables[0]
    assert (table.rows, table.cols) == (3, 3)
    assert table.cell(0, 1).text == "수량" and table.cell(2, 0).text == "배"
    attr = struct.unpack_from("<I", table._table_record().data)[0]
    assert attr & 3 == 2 and attr >> 2 & 1  # split by cell, repeat header rows
    spans = {(c._cell_fields()[1], c._cell_fields()[0]): c._cell_fields()[2:4] for c in table.cells()}
    assert spans[(1, 2)] == (1, 2) and (2, 2) not in spans


def test_border_fill_sides_are_interleaved():
    doc = HwpxDocument()
    doc.add_table(1, 1, data=[["x"]])
    _, f = written(doc)
    fills = [r.data for r in f.records("DocInfo") if r.tag == R.TAG_BORDER_FILL]
    solid = [d for d in fills if d[2] == 1]  # left side: type SOLID
    assert solid, "table border fill has solid lines"
    d = solid[0]
    # left, right, top, bottom: (type u8, width u8, color u32) each
    assert [d[2 + 6 * k] for k in range(4)] == [1, 1, 1, 1]


# -- pictures ----------------------------------------------------------------------


def test_pictures_are_stored_once_and_laid_out_like_hancom():
    image = png(40, 20)
    doc = HwpxDocument()
    doc.add_picture(image)
    p = doc.add_paragraph("앞 ")
    p.add_picture(image, height=units.mm(5))
    t = doc.add_table(1, 1)
    t.cell(0, 0).paragraphs[0].add_picture(image, width=units.mm(10))
    data, f = written(doc)
    cfb = CompoundFile.open(data)
    assert R.decompress(cfb.read("BinData/BIN0001.png")) == image
    assert [s for s in cfb.streams() if s.startswith("BinData/")] == ["BinData/BIN0001.png"]
    bin_data = [r.data for r in f.records("DocInfo") if r.tag == R.TAG_BIN_DATA]
    assert bin_data == [struct.pack("<HHH", 1, 1, 3) + "png".encode("utf-16-le")]
    recs = section_records(f)
    pics = [k for k, r in enumerate(recs) if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE]
    assert len(pics) == 3
    for k in pics:
        gso, comp, pic = recs[k - 2], recs[k - 1], recs[k]
        assert gso.data[:4] == b" osg" and comp.data[:8] == b"cip$cip$"
        assert gso.level + 2 == comp.level + 1 == pic.level
        assert len(comp.data) == 196 and len(pic.data) == 90
        assert struct.unpack_from("<I", comp.data, 36)[0] == 0x24080000  # as in 한글's pictures
        assert struct.unpack_from("<H", pic.data, 71)[0] == 1  # binary item id
        assert struct.unpack_from("<II", pic.data, 82) == (40 * 75, 20 * 75)  # image size at 96 DPI
        assert struct.unpack_from("<I", gso.data, 4)[0] & 1  # treated as a character


EFFECTS = f"""<hp:effects xmlns:hp="{ns.HP}">
<hp:shadow style="OUTSIDE" alpha="0.5" radius="600" direction="45" distance="600" alignStyle="CENTER" rotationStyle="0">
<hp:skew x="0" y="0"/><hp:scale x="1" y="1"/>
<hp:effectsColor type="RGB"><hp:rgb r="142" g="142" b="226"/></hp:effectsColor></hp:shadow>
<hp:glow alpha="0.5" radius="500">
<hp:effectsColor type="RGB"><hp:rgb r="233" g="174" b="43"/><hp:effect type="SAT_MOD" value="1.75"/></hp:effectsColor>
</hp:glow>
<hp:softEdge radius="1000"/>
<hp:reflection alignStyle="BOTTOM_LEFT" radius="50" direction="90" distance="0" rotationStyle="0" fadeDirection="90">
<hp:skew x="0" y="0"/><hp:scale x="1" y="-1"/><hp:alpha start="0.5" end="0.997"/><hp:pos start="0" end="0.35"/>
</hp:reflection></hp:effects>"""


def test_picture_effects_layout():
    data = SectionWriter.picture_effects(ET.fromstring(EFFECTS))
    assert len(data) == 234 - 78 - 8  # 한글's record with all four effects, minus the fixed part and image size
    assert struct.unpack_from("<I", data)[0] == 0xF
    assert struct.unpack_from("<iI", data, 48) == (0, 0x8E8EE2)  # shadow color, 0x00rrggbb
    assert struct.unpack_from("<IIif", data, 72) == (0xE9AE2B, 1, 516, 1.75)  # glow color and SAT_MOD + 500
    assert struct.unpack_from("<f", data, 88)[0] == 1000.0
    assert struct.unpack_from("<i", data, 92)[0] == 6  # reflection aligned BOTTOM_LEFT
    assert SectionWriter.picture_effects(None) == b"\x00\x00\x00\x00"
    with pytest.raises(R.HwpError):
        SectionWriter.picture_effects(ET.fromstring(f'<hp:effects xmlns:hp="{ns.HP}"><hp:bevel/></hp:effects>'))


# -- headers, footers, page numbers, notes -----------------------------------------


def test_header_footer_page_number_and_notes():
    doc = HwpxDocument(PageSetup(height=units.mm(100)))
    doc.add_header("머리말 ").paragraphs[0].add_page_number()
    doc.add_footer("홀수", page_type="odd")
    doc.add_footer("짝수", page_type="even")
    doc.set_page_number("bottom_center")
    p = doc.add_paragraph("본문")
    p.add_footnote("각주 내용")
    p.add_endnote("미주 내용")
    _, f = written(doc)
    ctrls = controls(f)
    assert [c for c, _ in ctrls] == [b"secd", b"cold", b"head", b"atno", b"foot", b"foot", b"pgnp",
                                     b"fn  ", b"atno", b"en  ", b"atno"]
    head, foot_odd, foot_even = (struct.unpack_from("<II", r.data, 4) for c, r in ctrls if c in (b"head", b"foot"))
    assert head == (0, 1) and foot_odd == (2, 1) and foot_even == (1, 2)  # page type (verified in 한글), serial
    pgnp = dict(ctrls)[b"pgnp"].data
    assert struct.unpack_from("<IHHHH", pgnp, 4) == (5 << 8, 0, 0, 0, ord("-"))
    atno = [struct.unpack_from("<IH", r.data, 4) for c, r in ctrls if c == b"atno"]
    assert atno == [(0, 1), (1, 1), (2, 1)]  # page, footnote 1, endnote 1
    fn = dict(ctrls)[b"fn  "].data
    assert struct.unpack_from("<IHHI", fn, 4) == (1, 0, ord(")"), 0)
    text = f.text
    assert "머리말" in text and "각주 내용" in text and "미주 내용" in text
    lists = [r for r in section_records(f) if r.tag == R.TAG_LIST_HEADER]
    assert [len(r.data) for r in lists] == [34, 34, 34, 16, 16]


# -- lists ------------------------------------------------------------------------


def test_bullets_numbers_and_outline():
    doc = HwpxDocument()
    doc.add_paragraph("개요", style="개요 1")
    doc.add_bullet("글머리")
    doc.add_bullet("안쪽", level=1, char="■")
    doc.add_numbered("하나")
    doc.add_numbered("다시", restart=True)
    _, f = written(doc)
    info = f.records("DocInfo")
    assert sum(r.tag == R.TAG_BULLET for r in info) == 2
    assert sum(r.tag == R.TAG_NUMBERING for r in info) >= 2
    bullets = [r.data for r in info if r.tag == R.TAG_BULLET]
    assert all(len(b) == 25 for b in bullets)
    assert {struct.unpack_from("<H", b, 12)[0] for b in bullets} == {ord("●"), ord("■")}
    shapes = [r.data for r in info if r.tag == R.TAG_PARA_SHAPE]
    assert all(len(s) == 58 for s in shapes)
    kinds = {struct.unpack_from("<I", s)[0] >> 23 & 3 for s in shapes}
    assert {1, 2, 3} <= kinds  # outline, number, bullet


# -- what is not written yet ---------------------------------------------------------


def test_unknown_elements_raise_instead_of_being_dropped():
    writer = SectionWriter(None, {})  # type: ignore[arg-type]
    for xml in (f'<hp:ole xmlns:hp="{ns.HP}"/>', f'<hp:ctrl xmlns:hp="{ns.HP}"><hp:autoNumBogus/></hp:ctrl>',
                f'<hp:t xmlns:hp="{ns.HP}">a<hp:unknownMark/></hp:t>'):
        with pytest.raises(R.HwpError):
            writer.run_child(_Para(), ET.fromstring(xml), 0)


# -- command line -------------------------------------------------------------------


def test_cli_convert(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    doc = HwpxDocument()
    doc.add_paragraph("명령줄 변환")
    source = tmp_path / "in.hwpx"
    doc.save(source)
    target = tmp_path / "out.hwp"
    assert main(["convert", str(source), str(target)]) == 0
    assert HwpFile.open(target).text == "명령줄 변환"
    assert main(["convert", str(source), str(tmp_path / "out.hwpx")]) == 1
    assert main(["convert", str(target), str(tmp_path / "again.hwp")]) == 1
    assert "already HWP 5.0" in capsys.readouterr().err


# -- 한글-made HWPX (optional) ------------------------------------------------------


def hwpx_samples() -> list[Path]:
    folder = os.environ.get("OPENDOCS_HWP_SAMPLES")
    return sorted(Path(folder).rglob("*.hwpx")) if folder else []


@pytest.mark.parametrize("path", hwpx_samples(), ids=lambda p: p.name)
def test_hancom_hwpx_converts_cleanly_or_says_why(path):
    from opendocs_hwp import HwpxFile

    try:
        data = hwpx_to_hwp(path)
    except R.HwpError as e:
        pytest.skip(str(e))
    assert validate_hwp(data) == []
    ours, theirs = HwpFile.open(data).text, HwpxFile.open(path).text
    # HWP 5.0 stores an object's caption before its text box, 한글's HWPX the other way; and HwpFile.text also reads the
    # empty paragraphs of master pages: the same lines, another order
    assert ours == theirs or sorted(filter(None, ours.split("\n"))) == sorted(filter(None, theirs.split("\n")))
