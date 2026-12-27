"""HWP 3.0 reader and converter, tested with files built from the spec (tests/hwp3_build.py)."""

from __future__ import annotations

import io
import struct
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib

import pytest

import hwp3_build as B
from opendocs_hwp.__main__ import main
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp3 import charset, convert_ex, is_hwp3
from opendocs_hwp.hwp3 import reader as R
from opendocs_hwp.hwp3.convert import to_document
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"


def png(width: int = 4, height: int = 2) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def hwpx_of(data: bytes) -> HwpxFile:
    out, _ = convert_ex(data)
    assert validate_hwpx(out) == []
    return HwpxFile.open(out)


# -- character set -------------------------------------------------------------------------------------------------------


def test_hangul_codes_match_the_johab_codec_for_every_syllable():
    checked = 0
    for hi in range(0x84, 0xD4):
        for lo in list(range(0x41, 0x5B)) + list(range(0x61, 0x7B)) + list(range(0x81, 0xFF)):
            try:
                ref = bytes([hi, lo]).decode("johab")
            except UnicodeDecodeError:
                continue
            if "가" <= ref <= "힣":
                assert charset.hchar(hi << 8 | lo) == ref
                checked += 1
    assert checked == 10773  # initial x medial x final combinations 한글 can compose


def test_charset_spot_checks():
    assert charset.hchar(0x41) == "A" and charset.hchar(0x20) == " "
    assert charset.hchar(0xD065) == "한" and charset.hchar(0x8861) == "가"  # 한 = ㅎ(20) ㅏ(3) ㄴ(5); 가 = ㄱ(2) ㅏ(3) none(1)
    assert charset.hchar(0x4000) == "伽" and charset.hchar(0x5317) == "詰"  # first and last KS C 5601 hanja
    assert charset.hchar(0xA9) == "©" and charset.hchar(0x3590) == "Ⅰ" and charset.hchar(0x36E7) == "①"
    assert charset.hchar(0x1234) == charset.UNKNOWN
    assert charset.hchar(0x5318) == charset.UNKNOWN  # past the hanja table
    # a lone vowel / consonant / incomplete syllable become compatibility jamo
    assert charset.hchar(0x8000 | (1 << 10) | (3 << 5) | 1) == "ㅏ"
    assert charset.hchar(0x8000 | (2 << 10) | (2 << 5) | 1) == "ㄱ"
    assert charset.kchars("한글 3.0".encode("johab") + b"\x00garbage") == "한글 3.0"


def test_hchar_roundtrip_for_all_syllables_and_hanja():
    for code in range(0xAC00, 0xD7A4):
        assert charset.hchar(charset.encode_hchar(chr(code))) == chr(code)
    for ch in "漢字大韓民國":
        assert charset.hchar(charset.encode_hchar(ch)) == ch


# -- reading ----------------------------------------------------------------------------------------------------------


def test_signature_and_detection():
    data = B.build([B.Para(["가"])])
    assert is_hwp3(data) and not is_hwp3(b"PK\x03\x04") and not is_hwp3(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    assert data[:30] == b"HWP Document File V3.00 \x1a\x01\x02\x03\x04\x05"


def test_page_setup_summary_fonts_and_styles():
    data = B.build([B.Para(["가"])], summary={"title": "제목입니다", "author": "홍길동"}, fonts=("바탕", "굴림"),
                   page={"length": 21024, "width": 14880, "top": 2400, "bottom": 1800, "left": 3000, "right": 3000,
                         "header": 1800, "footer": 1800}, styles=2)
    doc = R.read(data)
    assert doc.page["width"] == 14880 and doc.page["length"] == 21024 and doc.page["top"] == 2400
    assert doc.summary["title"] == "제목입니다" and doc.summary["author"] == "홍길동"
    assert doc.fonts[0] == ["바탕", "굴림"] and doc.fonts[1] == []
    assert [s.name for s in doc.styles] == ["바탕글", "스타일1"]
    out, _ = convert_ex(data)
    import io, zipfile

    with zipfile.ZipFile(io.BytesIO(out)) as z:
        section = z.read("Contents/section0.xml").decode()
        content = z.read("Contents/content.hpf").decode()
    assert 'width="59520"' in section and 'height="84096"' in section  # 14880 / 21024 hunit x 4
    assert 'left="12000"' in section  # 3000 hunit x 4
    assert "제목입니다" in content


@pytest.mark.parametrize("compress", [False, True])
@pytest.mark.parametrize("end", ["char", "short", "full"])
def test_paragraphs_text_and_formatting(compress, end):
    big = B.char_shape(size=500, bold=True, italic=True, underline=True, color=4)
    paras = [
        B.Para(["안녕하세요 ", ("굵은 글씨", big), " 漢字 ABC"], pshape=B.para_shape(align=3, left=500, indent=-200, line=130)),
        B.Para(["앞", (B.tab(), b""), "뒤"], page_break=True),
    ]
    data = B.build(paras, compress=compress, end=end)
    src = R.read(data)
    assert len(src.paragraphs) == 2
    first = src.paragraphs[0]
    assert [type(i).__name__ for i in first.items] == ["Text", "Text", "Text"]
    assert first.items[1].shape.bold and first.items[1].shape.italic and first.items[1].shape.underline
    assert first.items[1].shape.size == 500 and first.items[1].shape.color == 4
    assert first.shape.align == 3 and first.shape.indent == -200 and first.shape.line_spacing == 130
    assert src.paragraphs[1].page_break
    assert [type(i).__name__ for i in src.paragraphs[1].items] == ["Text", "Tab", "Text"]
    hx = hwpx_of(data)
    assert hx.text.splitlines() == ["안녕하세요 굵은 글씨 漢字 ABC", "앞\t뒤"]


def test_converted_character_and_paragraph_properties():
    big = B.char_shape(size=500, bold=True, color=4)
    data = B.build([B.Para(["일반 ", ("진하게", big)], pshape=B.para_shape(align=3, left=500))])
    doc, warnings = to_document(data)
    runs = doc.paragraphs[0].runs
    assert [r.text for r in runs] == ["일반 ", "진하게"]
    header = doc.header
    plain, bold = (header.char_prs[r.char_pr_id] for r in runs)
    assert bold.bold and bold.height == 2000 and bold.text_color == "#FF0000"
    assert not plain.bold and plain.height == 1000


def test_tables_with_merged_cells():
    cells = [(0, 0, 3000, 500, [B.Para(["가"])]), (3000, 0, 3000, 500, [B.Para(["나"])]),
             (0, 500, 6000, 500, [B.Para(["합친 칸"])])]
    data = B.build([B.Para(["표 앞"]), B.Para([B.table(cells)]), B.Para(["표 뒤"])])
    src = R.read(data)
    table = src.paragraphs[1].items[0]
    assert isinstance(table, R.Table) and len(table.cells) == 3 and table.cells[2].w == 6000
    doc, _ = to_document(data)
    hx = hwpx_of(data)
    assert hx.text.splitlines() == ["표 앞", "", "가", "나", "합친 칸", "표 뒤"]
    tbl = doc.sections[0].paragraphs[1].runs[0].content[0]
    assert (tbl.row_count, tbl.col_count) == (2, 2)
    assert tbl.cells[(1, 0)].col_span == 2


def test_picture_embedded_image_block():
    image = png(6, 3)
    data = B.build([B.Para(["그림 ", B.picture("BIN0001.PNG", 3600, 1800)])], images={"BIN0001.PNG": ("PNG", image)})
    src = R.read(data)
    assert src.images["BIN0001.PNG"] == ("PNG", image)
    out, warnings = convert_ex(data)
    assert warnings == []
    import io, zipfile

    with zipfile.ZipFile(io.BytesIO(out)) as z:
        assert any(n.startswith("BinData/") and z.read(n) == image for n in z.namelist())
        assert 'width="14400"' in z.read("Contents/section0.xml").decode()  # 3600 hunit x 4


def test_picture_without_data_warns_instead_of_failing():
    data = B.build([B.Para(["x", B.picture("MISSING.BMP", 100, 100, kind=0)])])
    out, warnings = convert_ex(data)
    assert validate_hwpx(out) == [] and any("MISSING.BMP" in w for w in warnings)


def test_header_footer_and_footnote():
    paras = [
        B.Para([B.header_footer([B.Para(["머리말 글"])])]),
        B.Para([B.header_footer([B.Para(["꼬리말 글"])], footer=True)]),
        B.Para(["본문입니다", B.footnote([B.Para(["각주 내용"])])]),
    ]
    data = B.build(paras)
    src = R.read(data)
    kinds = [type(i).__name__ for p in src.paragraphs for i in p.items]
    assert kinds == ["HeaderFooter", "HeaderFooter", "Text", "Note"]
    text = hwpx_of(data).text
    for needle in ("머리말 글", "꼬리말 글", "본문입니다", "각주 내용"):
        assert needle in text


def both_formats(data: bytes) -> tuple[HwpxFile, HwpFile, list]:
    """Convert to HWPX and on to HWP 5.0, both valid."""
    doc, warnings = to_document(data)
    hwpx, hwp = doc.to_bytes(), doc.to_hwp_bytes()
    assert validate_hwpx(hwpx) == [] and validate_hwp(hwp) == []
    return HwpxFile.open(hwpx), HwpFile.open(hwp), warnings


def section_xml(hx: HwpxFile) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(hx.to_bytes())) as z:
        return ET.fromstring(z.read("Contents/section0.xml"))


def texts(el: ET.Element) -> str:
    return "".join("".join(t.itertext()) for t in el.iter(HP + "t"))


def two_cells(width: int = 3000) -> list:
    return [(0, 0, width, 500, [B.Para(["가"])]), (width, 0, width, 500, [B.Para(["나"])])]


@pytest.mark.parametrize("pos, side", [(0, "BOTTOM"), (1, "TOP")])
def test_table_and_picture_captions(pos, side):
    number = B.fixed(18, struct.pack("<HH", 4, 7))  # [스펙] table 53: 표 번호 7
    data = B.build([
        B.Para([B.table(two_cells(), caption=[B.Para(["표 ", number, " 제목"])], caption_pos=pos)]),
        B.Para([B.picture("A.PNG", 3600, 1800, caption=[B.Para(["그림 설명"])], caption_pos=pos)]),
    ], images={"A.PNG": ("PNG", png())})
    hx, hwp, warnings = both_formats(data)
    assert warnings == []
    root = section_xml(hx)
    for tag, text in (("tbl", "표  제목"), ("pic", "그림 설명")):
        cap = root.find(f".//{HP}{tag}/{HP}caption")
        assert cap.get("side") == side and texts(cap) == text
    auto = root.find(f".//{HP}tbl/{HP}caption//{HP}autoNum")
    assert auto.get("numType") == "TABLE" and auto.get("num") == "7"
    assert "제목" in hwp.text and "그림 설명" in hwp.text


@pytest.mark.parametrize("kind", [1, 2, 3])
def test_captions_of_text_boxes_equations_and_buttons_are_kept(kind):
    cells = [(0, 0, 3000, 500, [B.Para(["속"])])]
    hx, _, _ = both_formats(B.build([B.Para([B.table(cells, kind=kind, caption=[B.Para(["상자 설명"])])])]))
    assert "속" in hx.text + texts(section_xml(hx)) and "상자 설명" in texts(section_xml(hx))


def test_caption_of_a_picture_that_cannot_be_converted_is_kept():
    data = B.build([B.Para([B.picture("MISSING.BMP", 100, 100, kind=0, caption=[B.Para(["남는 설명"])])])])
    hx, _, warnings = both_formats(data)
    assert "남는 설명" in hx.text and any("MISSING.BMP" in w for w in warnings)


def test_hidden_comment():
    data = B.build([B.Para(["앞", B.hidden_comment([B.Para(["숨은 말"]), B.Para(["둘째"])]), "뒤"])])
    hx, hwp, warnings = both_formats(data)
    assert warnings == []
    comment = section_xml(hx).find(f".//{HP}hiddenComment")
    assert [texts(p) for p in comment.iter(HP + "p")] == ["숨은 말", "둘째"]
    back = HwpxFile.open(hwp.to_hwpx())
    assert texts(section_xml(back).find(f".//{HP}hiddenComment")) == "숨은 말둘째"


def test_tables_inside_cells_headers_and_notes_stay_tables():
    inner = B.table(two_cells(1000), caption=[B.Para(["안쪽 설명"])])
    outer = B.table([(0, 0, 4000, 800, [B.Para(["바깥 ", inner])])])
    data = B.build([
        B.Para([outer]),
        B.Para([B.header_footer([B.Para([B.table(two_cells())])])]),
        B.Para(["본문", B.footnote([B.Para([B.table(two_cells())])])]),
    ])
    hx, _, warnings = both_formats(data)
    assert warnings == []
    root = section_xml(hx)
    assert len(list(root.iter(HP + "tbl"))) == 4
    nested = root.find(f".//{HP}tc//{HP}tbl")
    assert texts(nested.find(HP + "caption")) == "안쪽 설명"


def grid_cells(rows: int, cols: int) -> list:
    return [(c * 100, r * 100, 100, 100, [B.Para([f"{r}.{c}"])]) for r in range(rows) for c in range(cols)]


def test_a_table_over_4096_cells_is_still_a_table():
    hx, _, warnings = both_formats(B.build([B.Para([B.table(grid_cells(520, 10))])]))
    tbl = section_xml(hx).find(f".//{HP}tbl")
    assert warnings == [] and (tbl.get("rowCnt"), tbl.get("colCnt")) == ("520", "10")
    assert "519.9" in hx.text


@pytest.mark.parametrize("cells", [
    grid_cells(2, 300),  # more columns than 한글 takes
    [(i * 100, i * 100, 100, 100, [B.Para([f"{i}.{i}"])]) for i in range(150)],  # 150 cells claiming 22,500 places
    [(0, 0, 100, 100, [B.Para(["0.0"])]), (0, 0, 100, 100, [B.Para(["0.1"])])],  # one on top of the other
])
def test_a_refused_table_is_kept_as_lines_with_a_warning(cells):
    cells = [*cells[:-1], (*cells[-1][:4], [B.Para(["끝 ", B.hidden_comment([B.Para(["칸 설명"])])])])]
    hx, _, warnings = both_formats(B.build([B.Para([B.table(cells, caption=[B.Para(["표 이름"])])])]))
    root = section_xml(hx)
    assert root.find(f".//{HP}tbl") is None and any("탭으로 나눈" in w for w in warnings)
    text = texts(root)
    for needle in ("0.0", "끝", "표 이름", "칸 설명"):
        assert needle in text


def test_hostile_grids_are_cheap():
    # thousands of cells that all claim nearly the whole grid, and cells on a diagonal (a grid of their square)
    big = [(i % 100, i // 100, 20000, 20000, [B.Para(["x"])]) for i in range(3000)]
    diagonal = [(i * 10, i * 10, 10, 10, [B.Para(["y"])]) for i in range(3000)]
    data = B.build([B.Para([B.table(big)]), B.Para([B.table(diagonal)])])
    start = time.time()
    convert_ex(data)
    assert time.time() - start < 20


def test_many_small_tables_cannot_each_claim_a_large_grid():
    few = [(i * 10, i * 10, 10, 10, [B.Para(["y"])]) for i in range(32)]  # 32 cells claiming 1,024 places
    doc, warnings = to_document(B.build([B.Para([B.table(few)]) for _ in range(60)], compress=True))
    tables = section_xml(HwpxFile.open(doc.to_bytes())).findall(f".//{HP}tbl")
    assert 0 < len(tables) <= 25 and any("탭으로 나눈" in w for w in warnings)


def test_deeply_nested_lists_fail_cleanly():
    para = B.Para(["바닥"])
    for _ in range(200):
        para = B.Para([B.hidden_comment([para])])
    with pytest.raises(R.Hwp3Error):
        convert_ex(B.build([para]))


def test_special_characters_with_data_do_not_derail_the_paragraph():
    cross = bytes([1]) + bytes(39) + struct.pack("<HI", 4, 0) + B.hchars("3쪽")  # [스펙] table 63
    data = B.build([B.Para(["가", B.reserved(5, bytes(46)), "나", B.reserved(6, bytes(34)), "다", B.reserved(29, cross), "라",
                            B.fixed(23, B.hchars("o1\0")), "마"]), B.Para(["다음 문단"])])
    hx, _, warnings = both_formats(data)
    assert hx.text.splitlines() == ["가나다3쪽라o1마", "다음 문단"]
    assert len(warnings) == 4


def test_every_loss_is_said_once():
    line = (struct.pack("<HIH", 14, 0, 14), bytes(84))
    shape = B.para_shape(columns=2, border=1)
    hf = lambda text: B.header_footer([B.Para([text])])
    data = B.build([B.Para(["a", line, line, ("그림자", B.char_shape()[:26] + b"\x10" + bytes(4))], pshape=shape),
                    B.Para([hf("첫 머리말")]), B.Para([hf("둘째 머리말")]),
                    B.Para([B.fixed(19, bytes(4)), B.fixed(25, bytes(2)), "b"])])
    _, warnings = convert_ex(data)
    assert len(warnings) == len(set(warnings)) == 7, warnings


def test_a_page_break_before_a_table_or_picture_is_kept():
    data = B.build([B.Para(["앞"]), B.Para([B.table(two_cells())], page_break=True),
                    B.Para([B.picture("A.PNG", 100, 100)], page_break=True)], images={"A.PNG": ("PNG", png())})
    paras = section_xml(hwpx_of(data)).findall(HP + "p")
    assert [p.get("pageBreak") for p in paras] == ["0", "1", "1"]


def test_unknown_special_characters_are_skipped_by_their_length():
    data = B.build([B.Para(["앞", B.reserved(3, b"abcdefg"), "뒤"])])  # only the 8-byte header counts as characters
    out, warnings = convert_ex(data)
    assert HwpxFile.open(out).text == "앞뒤" and any("알 수 없는" in w for w in warnings)


def test_corrupt_and_unsupported_files():
    good = B.build([B.Para(["가"])])
    with pytest.raises(R.Hwp3Error):
        R.read(b"not hwp")
    with pytest.raises(R.Hwp3Error):
        R.read(good[:600])
    with pytest.raises(R.Hwp3Error):
        R.read(B.build([B.Para(["가"])], hwp3_encrypted=True))
    with pytest.raises(R.Hwp3Error):
        R.read(good[: len(good) - 40])


# -- converting to HWP 5.0 and the command line -------------------------------------------------------------------------------


def test_hwp3_to_hwp5_through_the_writer(tmp_path):
    cells = [(0, 0, 3000, 500, [B.Para(["가"])]), (3000, 0, 3000, 500, [B.Para(["나"])])]
    data = B.build([B.Para(["첫 줄"]), B.Para([B.table(cells)]), B.Para(["끝"])], compress=True)
    src = tmp_path / "old.hwp"
    src.write_bytes(data)
    out = tmp_path / "new.hwp"
    assert main(["convert", str(src), str(out)]) == 0
    assert validate_hwp(out.read_bytes()) == []
    text = HwpFile.open(out.read_bytes()).text
    assert "첫 줄" in text and "가" in text and "끝" in text


def test_cli_converts_by_signature_not_by_extension(tmp_path, capsys):
    src = tmp_path / "old.hwp"
    src.write_bytes(B.build([B.Para(["옛 문서"])]))
    out = tmp_path / "new.hwpx"
    assert main(["convert", str(src), str(out)]) == 0
    assert validate_hwpx(out.read_bytes()) == []
    assert HwpxFile.open(out.read_bytes()).text == "옛 문서"
    assert main(["convert", str(src), str(tmp_path / "bad.xyz")]) == 1
    assert main(["text", str(src)]) == 0
    assert "옛 문서" in capsys.readouterr().out


# -- the editor --------------------------------------------------------------------------------------------------------------


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_editor_opens_hwp3_as_a_new_unsaved_hwpx_document(server, tmp_path):
    path = tmp_path / "옛글.hwp"
    original = B.build([B.Para(["옛 문서 본문"]), B.Para(["둘째"])])
    path.write_bytes(original)
    doc = server.session.open(str(path))
    payload = server.session.payload(doc)
    assert payload["format"] == "hwpx" and payload["saveFormat"] == "hwpx"
    assert payload["path"] is None and payload["name"] == "옛글.hwpx"
    assert "HWP 3.0" in payload["notice"]
    assert "distribution" not in payload
    assert payload["model"]["sections"]
    with pytest.raises(Exception):
        server.session.save(doc, payload["model"], None)  # no path yet: Save As is required
    res = server.session.save(doc, payload["model"], str(tmp_path / "옛글-변환.hwpx"))
    assert res["saveFormat"] == "hwpx"
    assert "옛 문서 본문" in HwpxFile.open((tmp_path / "옛글-변환.hwpx").read_bytes()).text
    assert path.read_bytes() == original  # the original is never touched


def test_editor_keeps_captions_and_hidden_comments_on_save(server, tmp_path):
    path = tmp_path / "old.hwp"
    path.write_bytes(B.build([B.Para(["앞", B.hidden_comment([B.Para(["숨은 말"])])]),
                              B.Para([B.table(two_cells(), caption=[B.Para(["표 설명"])])])]))
    for name in ("new.hwpx", "new.hwp"):
        doc = server.session.open(str(path))
        server.session.save(doc, server.session.payload(doc)["model"], str(tmp_path / name))
        blob = (tmp_path / name).read_bytes()
        hx = HwpxFile.open(blob if name.endswith("x") else HwpFile.open(blob).to_hwpx())
        root = section_xml(hx)
        assert texts(root.find(f".//{HP}hiddenComment")) == "숨은 말"
        assert texts(root.find(f".//{HP}tbl/{HP}caption")) == "표 설명"


def test_cell_alignment_lines_and_diagonals():
    # [스펙] table 42: byte 19 centre, 20-23 left/right/top/bottom line, 25 diagonal
    looks = {0: {19: 0, 20: 0, 21: 2, 22: 3, 23: 4, 25: 1}, 1: {25: 2}}
    doc, warnings = to_document(B.build([B.Para([B.table(two_cells(), looks=looks)])]))
    assert warnings == [] and validate_hwp(doc.to_hwp_bytes()) == []
    with zipfile.ZipFile(io.BytesIO(doc.to_bytes())) as z:
        head = ET.fromstring(z.read("Contents/header.xml"))
        section = ET.fromstring(z.read("Contents/section0.xml"))
    fills = {el.get("id"): el for el in head.iter() if el.tag.endswith("}borderFill")}
    first, second = section.iter(HP + "tc")
    assert [c.find(HP + "subList").get("vertAlign") for c in (first, second)] == ["TOP", "CENTER"]
    a, b = (({el.tag.split("}")[1]: el for el in fills[c.get("borderFillIDRef")]}) for c in (first, second))
    assert [a[k + "Border"].get("type") for k in ("left", "right", "top", "bottom")] == ["NONE", "SOLID", "DOT",
                                                                                       "DOUBLE_SLIM"]
    assert a["rightBorder"].get("width") == "0.4 mm"
    assert (a["backSlash"].get("type"), a["slash"].get("type")) == ("CENTER", "NONE")
    assert (b["backSlash"].get("type"), b["slash"].get("type")) == ("NONE", "CENTER")


@pytest.mark.parametrize("style, warned", [(0, False), (1, True)])
def test_only_a_used_style_of_the_users_own_is_reported(style, warned):
    # the file defines 바탕글 and 스타일1; only using the second is a loss
    _, warnings = to_document(B.build([B.Para(["가"], style=style)], styles=2))
    assert any("스타일" in w for w in warnings) == warned and len(warnings) == int(warned)
