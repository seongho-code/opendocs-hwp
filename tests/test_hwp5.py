"""HWP 5.0: compound file, records and editing existing documents (HwpFile).

Hancom-saved .hwp files are not shipped; see ``hwp5_build`` for the
hand-built documents. Real files are tested when ``OPENDOCS_HWP_SAMPLES``
names a folder with ``*.hwp`` files (for example hwplib's test files).
"""

import os
import struct
from pathlib import Path

import pytest

from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CfbError, CompoundFile, name_key
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp

import hwp5_build as B


# -- compound file -----------------------------------------------------------------


def make_cfb() -> CompoundFile:
    cfb = CompoundFile()
    cfb.write("FileHeader", b"h" * 256)
    cfb.write("DocInfo", bytes(range(256)) * 20)  # 5120 bytes: a regular stream
    cfb.write("BodyText/Section0", b"s" * 4095)  # just under the mini stream cutoff
    cfb.write("BodyText/Section1", b"")
    cfb.write("BinData/BIN0001.png", b"\x89PNG" + b"x" * 70000)  # needs more than one FAT sector? no, but long chains
    for k in range(40):  # enough entries for several directory sectors
        cfb.write(f"Scripts/S{k}", bytes([k]) * (k * 37))
    cfb.write("\x05HwpSummaryInformation", b"summary")
    return cfb


def test_cfb_round_trip():
    cfb = make_cfb()
    data = cfb.to_bytes()
    assert data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    again = CompoundFile.open(data)
    assert again.streams() == cfb.streams()
    for path in cfb.streams():
        assert again.read(path) == cfb.read(path), path
    assert again.to_bytes() == data  # writing is deterministic


def test_cfb_large_file_uses_difat_free_layout():
    cfb = CompoundFile()
    cfb.write("Big", b"\x01" * (8 * 1024 * 1024))  # > 109 FAT sectors needs DIFAT sectors
    again = CompoundFile.open(cfb.to_bytes())
    assert again.read("Big") == b"\x01" * (8 * 1024 * 1024)


def test_cfb_name_order_rule():
    names = ["BodyText", "DocInfo", "FileHeader", "PrvText", "BinData", "\x05HwpSummaryInformation", "a", "B"]
    ordered = sorted(names, key=name_key)
    assert ordered[:2] == ["a", "B"]  # shorter names first
    assert ordered.index("BinData") < ordered.index("DocInfo") < ordered.index("PrvText")


def test_cfb_paths():
    cfb = make_cfb()
    assert "BodyText/Section0" in cfb and "BodyText/Section9" not in cfb and "Nope/x" not in cfb
    with pytest.raises(KeyError):
        cfb.read("BodyText")
    cfb.delete("BodyText/Section1")
    assert "BodyText/Section1" not in cfb


def test_cfb_rejects_garbage():
    with pytest.raises(CfbError):
        CompoundFile.open(b"PK\x03\x04" + b"\x00" * 600)


def test_cfb_agrees_with_olefile():
    olefile = pytest.importorskip("olefile")
    import io

    cfb = make_cfb()
    ole = olefile.OleFileIO(io.BytesIO(cfb.to_bytes()))
    listed = sorted("/".join(p) for p in ole.listdir())
    assert listed == sorted(cfb.streams())
    for path in cfb.streams():
        assert ole.openstream(path).read() == cfb.read(path), path


# -- records -------------------------------------------------------------------------


def test_record_round_trip_and_long_sizes():
    recs = [
        R.Record(R.TAG_PARA_HEADER, 0, b"a" * 24),
        R.Record(R.TAG_PARA_TEXT, 1, b"b" * 0xFFF),  # exactly 0xFFF needs the extra DWORD
        R.Record(R.TAG_PARA_TEXT, 1, b"c" * 70000),
        R.Record(R.TAG_CTRL_DATA, 2, b"d" * 10, long_size=True),  # kept as written by 한글
        R.Record(R.TAG_TABLE, 3, b""),
    ]
    data = R.serialize_records(recs)
    assert R.parse_records(data) == recs
    assert R.serialize_records(R.parse_records(data)) == data
    with pytest.raises(R.HwpError):
        R.parse_records(data[:-1])


def test_file_header_and_compression():
    header = R.FileHeader(version=(5, 1, 0, 1), flags=R.FLAG_COMPRESSED)
    raw = header.to_bytes()
    assert len(raw) == 256 and raw.startswith(b"HWP Document File")
    parsed = R.FileHeader.parse(raw)
    assert parsed.version == (5, 1, 0, 1) and parsed.compressed and parsed.version_str == "5.1.0.1"
    assert parsed.at_least(5, 0, 3, 2) and not parsed.at_least(5, 1, 1)
    assert struct.unpack_from("<I", raw, 32)[0] == 0x05010001
    assert R.decompress(R.compress(b"xyz" * 1000)) == b"xyz" * 1000
    with pytest.raises(R.HwpError):
        R.FileHeader.parse(b"\x00" * 256)


# -- reading -------------------------------------------------------------------------


def test_read_text_tables_fields_styles():
    doc = HwpFile.open(B.build())
    assert [p.text for p in doc.paragraphs] == ["안녕하세요 세계", "이름: 여기에 입력 님", "", "끝 문단"]
    assert doc.paragraphs[0].controls == ["secd", "cold"]
    table = doc.tables[0]
    assert (table.rows, table.cols) == (2, 2)
    assert table.to_list() == [["A1", "B1"], ["A2\nA2 둘째", ""]]  # the caption is not a cell
    assert dict(doc.fields) == {"이름": "여기에 입력"}
    assert [s.name for s in doc.styles] == ["바탕글", "개요 1", "쪽 번호"]
    assert doc.style("Outline 1").para_shape == 2
    assert "표 1" in doc.text and "A2 둘째" in doc.text


def test_uncompressed_documents_are_read_and_saved_uncompressed():
    doc = HwpFile.open(B.build(compressed=False))
    doc.replace_text("세계", "World")
    again = HwpFile.open(doc.to_bytes())
    assert not again.header.compressed and again.paragraphs[0].text == "안녕하세요 World"


@pytest.mark.parametrize("flag", [R.FLAG_ENCRYPTED, R.FLAG_DRM])
def test_protected_documents_are_refused(flag):
    with pytest.raises(R.HwpError, match="not supported"):
        HwpFile.open(B.build(flags=flag))


def test_distribution_flag_without_viewtext_is_refused():
    with pytest.raises(R.HwpError, match="ViewText"):
        HwpFile.open(B.build(flags=R.FLAG_DISTRIBUTION))


def test_save_without_changes_keeps_every_stream():
    data = B.build()
    doc = HwpFile.open(data)
    _ = doc.text, dict(doc.fields)
    before, after = CompoundFile.open(data), CompoundFile.open(doc.to_bytes())
    assert after.streams() == before.streams()
    for path in before.streams():
        assert after.read(path) == before.read(path), path


# -- editing -------------------------------------------------------------------------


def reopen(doc: HwpFile) -> HwpFile:
    """Save, check the structure and open again."""
    data = doc.to_bytes()
    assert validate_hwp(data) == []
    return HwpFile.open(data)


def header_fields(p) -> list[int]:
    return list(struct.unpack_from("<IIHBBHHHI", p.header.data))


def test_replace_moves_char_shapes_and_keeps_controls():
    doc = HwpFile.open(B.build())
    p = doc.paragraphs[0]
    assert p.replace("안녕하세요", "반갑습니다 여러분") == 1
    doc = reopen(doc)
    p = doc.paragraphs[0]
    assert p.text == "반갑습니다 여러분 세계" and p.controls == ["secd", "cold"]
    assert p.char_shapes() == [(0, 0), (16 + 10, 1)]  # "세계" keeps shape 1, three characters later
    nchars, mask, *_ = header_fields(p)
    assert nchars & 0x7FFFFFFF == 16 + 12 + 1 and mask == 0x804  # unexplained 0x800 kept
    assert struct.unpack_from("<9i", p._own(R.TAG_PARA_LINE_SEG).data)[0] == 0


def test_replace_never_crosses_a_control_and_counts():
    doc = HwpFile.open(B.build())
    assert doc.replace_text("입력 님", "x") == 0  # the field end lies in between
    assert doc.replace_text("문단", "단락") == 1
    assert doc.paragraphs[0].replace("x", "y") == 0
    with pytest.raises(ValueError):
        doc.paragraphs[0].replace("", "y")


def test_set_text_tabs_and_line_breaks():
    doc = HwpFile.open(B.build())
    last = doc.paragraphs[-1]
    last.text = "가\t나\n다"
    doc = reopen(doc)
    last = doc.paragraphs[-1]
    assert last.text == "가\t나\n다" and last.is_last
    nchars, mask, *_ = header_fields(last)
    assert nchars & 0x7FFFFFFF == 1 + 8 + 1 + 1 + 1 + 1  # tab is 8 WCHARs, line break 1
    assert mask == (1 << 9) | (1 << 10)


def test_emptying_a_paragraph_removes_its_text_record():
    doc = HwpFile.open(B.build())
    doc.paragraphs[-1].text = ""
    doc = reopen(doc)
    last = doc.paragraphs[-1]
    assert last.text == "" and last._own(R.TAG_PARA_TEXT) is None and last.nchars == 1
    first = doc.paragraphs[0]
    first.text = ""  # the section controls stay
    assert first.controls == ["secd", "cold"] and first.nchars == 17


def test_records_are_edited_by_identity_not_equality():
    # Identical paragraphs have equal records; emptying the second must not
    # touch the first (list.remove would take the first equal record).
    body = B.section()[:-4] + B.paragraph(["같은 문단"]) + B.paragraph(["같은 문단"], last=True)
    doc = HwpFile.open(B.build(body=body))
    doc.paragraphs[-1].text = ""
    doc = reopen(doc)
    assert [p.text for p in doc.paragraphs][-2:] == ["같은 문단", ""]


def test_built_document_is_clean_and_validator_catches_damage():
    assert validate_hwp(B.build()) == []
    body = B.section()
    header = body[-4]  # the last paragraph's PARA_HEADER
    header.data = struct.pack("<I", 99) + header.data[4:]  # wrong nchars, bit 31 lost
    messages = [i.message for i in validate_hwp(B.build(body=body))]
    assert any("nchars is 99" in m for m in messages)
    assert any("bit 31" in m for m in messages)


def test_fill_field_uses_the_shape_before_the_guide_text():
    doc = HwpFile.open(B.build())
    doc.fields["이름"] = "홍길동"
    doc = reopen(doc)
    p = doc.paragraphs[1]
    assert p.text == "이름: 홍길동 님" and doc.fields["이름"] == "홍길동"
    assert p.char_shapes() == [(0, 0)]  # the red guide shape is gone
    ctrl = p._controls()[0][1]
    assert struct.unpack_from("<I", ctrl.data, 4)[0] & 0x8000  # content modified
    doc.fields["이름"] = "김\t철수"  # a filled field keeps its own shape from now on
    assert reopen(doc).fields["이름"] == "김\t철수"
    with pytest.raises(KeyError):
        doc.fields["없음"] = "x"
    with pytest.raises(TypeError):
        del doc.fields["이름"]


def test_cell_text_adds_and_removes_paragraphs():
    doc = HwpFile.open(B.build())
    table = doc.tables[0]
    table.cell(1, 0).text = "하나"
    table.cell(1, 1).text = "첫째\n둘째\n셋째"
    doc = reopen(doc)
    table = doc.tables[0]
    assert table.to_list() == [["A1", "B1"], ["하나", "첫째\n둘째\n셋째"]]
    a2, b2 = table.cell(1, 0), table.cell(1, 1)
    assert [p.is_last for p in a2.paragraphs] == [True]
    assert [p.is_last for p in b2.paragraphs] == [False, False, True]
    assert struct.unpack_from("<h", b2.list_header.data)[0] == 3
    with pytest.raises(IndexError):
        table.cell(5, 5)


def test_add_and_delete_paragraphs():
    doc = HwpFile.open(B.build())
    added = doc.add_paragraph("추가 문단")
    titled = doc.add_paragraph("제목", style="개요 1")
    doc = reopen(doc)
    texts = [p.text for p in doc.paragraphs]
    assert texts[-3:] == ["끝 문단", "추가 문단", "제목"]
    assert [p.is_last for p in doc.paragraphs] == [False] * 5 + [True]
    assert doc.paragraphs[-1].style_id == 1 and doc.paragraphs[-1].para_shape_id == 2
    with pytest.raises(ValueError, match="character style"):
        doc.add_paragraph("x", style="쪽 번호")
    doc.paragraphs[-1].delete()
    doc.paragraphs[1].delete()
    doc = reopen(doc)
    assert [p.text for p in doc.paragraphs] == ["안녕하세요 세계", "", "끝 문단", "추가 문단"]
    assert doc.paragraphs[-1].is_last and not doc.fields
    with pytest.raises(ValueError, match="page settings"):
        doc.paragraphs[0].delete()
    cell = doc.tables[0].cell(0, 0)
    with pytest.raises(ValueError, match="at least one"):
        cell.paragraphs[0].delete()
    assert added is not None and titled is not None


def test_preview_text_follows_edits():
    doc = HwpFile.open(B.build())
    doc.replace_text("끝 문단", "마지막")
    out = CompoundFile.open(doc.to_bytes())
    assert "마지막" in out.read("PrvText").decode("utf-16-le")


# -- real documents (optional) ------------------------------------------------------------


def external_samples() -> list[Path]:
    folder = os.environ.get("OPENDOCS_HWP_SAMPLES")
    return sorted(Path(folder).glob("*.hwp")) if folder else []


@pytest.mark.parametrize("path", external_samples(), ids=lambda p: p.name)
def test_external_hwp_round_trip_and_edit(path):
    data = path.read_bytes()
    try:
        doc = HwpFile.open(data)
    except R.HwpError as e:
        pytest.skip(str(e))
    before = CompoundFile.open(data)
    after = CompoundFile.open(doc.to_bytes())
    for stream in before.streams():
        assert after.read(stream) == before.read(stream), stream
    doc = HwpFile.open(data)
    text = doc.text
    doc.add_paragraph("opendocs-hwp 편집 시험")
    for p in doc.iter_paragraphs():
        if p.text.strip():
            ch = p.text.strip()[0]
            p.replace(ch, ch)
            break
    out = doc.to_bytes()
    assert validate_hwp(data) == [] and validate_hwp(out) == []
    again = HwpFile.open(out)
    assert again.text.startswith(text[: len(text) // 2]) and "opendocs-hwp 편집 시험" in again.text


# -- command line --------------------------------------------------------------------------


def test_cli_text_and_fill_hwp(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    source = tmp_path / "form.hwp"
    source.write_bytes(B.build())
    assert main(["text", "--fields", str(source)]) == 0
    out = capsys.readouterr().out
    assert "안녕하세요 세계" in out and "[이름] 여기에 입력" in out
    target = tmp_path / "filled.hwp"
    assert main(["fill", str(source), str(target), "이름=홍길동", "--replace", "세계=World"]) == 0
    doc = HwpFile.open(target)
    assert doc.fields["이름"] == "홍길동" and doc.paragraphs[0].text == "안녕하세요 World"
    assert main(["fill", str(source), str(target), "없음=x"]) == 1
    assert main(["validate", str(target)]) == 0
