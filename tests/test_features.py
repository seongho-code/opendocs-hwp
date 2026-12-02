"""Tables, pictures, headers/footers, page numbers, notes and lists.

These check the XML we write; each feature was also opened in 한글 Viewer
(see docs/hwpx-writing-notes.md), which no unit test can replace.
"""

import struct
import zlib

import pytest

from opendocs_hwp import HwpxDocument, PageSetup, units, validate_hwpx
from opendocs_hwp.hwpx.picture import image_info

from helpers import HC, HH, HP, OPF, parse_part, read_part, rebuild_zip


def section(data: bytes, index: int = 0):
    return parse_part(data, f"Contents/section{index}.xml")


def header(data: bytes):
    return parse_part(data, "Contents/header.xml")


def png(width: int = 4, height: int = 2) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def cells_by_addr(tbl):
    out = {}
    for tc in tbl.iter(HP + "tc"):
        addr = tc.find(HP + "cellAddr")
        out[(int(addr.get("rowAddr")), int(addr.get("colAddr")))] = tc
    return out


def cell_text(tc) -> str:
    return "".join(t.text or "" for t in tc.iter(HP + "t"))


# -- tables -------------------------------------------------------------------


def test_table_structure_and_text():
    doc = HwpxDocument()
    table = doc.add_table(2, 3, data=[["a", "b", "c"], ["d", None, 7]], header_rows=1)
    assert (table.rows, table.cols) == (2, 3)
    assert table.cell(1, 2).text == "7"
    data = doc.to_bytes()
    tbl = section(data).find(f".//{HP}tbl")
    assert (tbl.get("rowCnt"), tbl.get("colCnt")) == ("2", "3")
    assert tbl.get("repeatHeader") == "1"
    assert len(tbl.findall(HP + "tr")) == 2
    cells = cells_by_addr(tbl)
    assert {k: cell_text(v) for k, v in cells.items()} == {
        (0, 0): "a", (0, 1): "b", (0, 2): "c", (1, 0): "d", (1, 1): "", (1, 2): "7",
    }
    assert [cells[(0, c)].get("header") for c in range(3)] == ["1"] * 3
    assert cells[(1, 0)].get("header") == "0"
    # Column widths add up to the table width, which defaults to the text width.
    widths = [int(cells[(0, c)].find(HP + "cellSz").get("width")) for c in range(3)]
    assert sum(widths) == int(tbl.find(HP + "sz").get("width")) == doc.page.text_width
    assert validate_hwpx(data) == []


def test_table_merge_omits_covered_cells():
    doc = HwpxDocument()
    table = doc.add_table(3, 3, data=[["A", "B", "C"], ["D", "E", "F"], ["G", "H", "I"]])
    anchor = table.merge(0, 0, 1, 1)
    assert (anchor.row_span, anchor.col_span) == (2, 2)
    assert anchor.text == "A\nB\nD\nE"  # merged text is kept, one paragraph per cell
    with pytest.raises(KeyError):
        table.cell(1, 1)
    with pytest.raises(ValueError):
        table.merge(1, 1, 2, 2)  # overlaps the first merge
    data = doc.to_bytes()
    tbl = section(data).find(f".//{HP}tbl")
    cells = cells_by_addr(tbl)
    assert sorted(cells) == [(0, 0), (0, 2), (1, 2), (2, 0), (2, 1), (2, 2)]
    span = cells[(0, 0)].find(HP + "cellSpan")
    assert (span.get("rowSpan"), span.get("colSpan")) == ("2", "2")
    width = int(cells[(0, 0)].find(HP + "cellSz").get("width"))
    assert width == 2 * int(cells[(2, 0)].find(HP + "cellSz").get("width"))
    assert validate_hwpx(data) == []


def test_cell_background_and_vertical_align():
    doc = HwpxDocument()
    table = doc.add_table(1, 2)
    before = len(doc.header.border_fills)
    table.cell(0, 0).background = "#D9E2F3"
    table.cell(0, 1).background = "#D9E2F3"
    assert len(doc.header.border_fills) == before + 1  # identical fills are shared
    table.cell(0, 1).vertical_align = "bottom"
    with pytest.raises(ValueError):
        table.cell(0, 0).vertical_align = "baseline"
    data = doc.to_bytes()
    cells = cells_by_addr(section(data).find(f".//{HP}tbl"))
    fill_id = cells[(0, 0)].get("borderFillIDRef")
    border_fill = header(data).find(f".//{HH}borderFill[@id='{fill_id}']")
    assert border_fill.find(f"{HC}fillBrush/{HC}winBrush").get("faceColor") == "#D9E2F3"
    assert cells[(0, 1)].find(HP + "subList").get("vertAlign") == "BOTTOM"
    assert table.cell(0, 0).background == "#D9E2F3"


def test_long_table_flows_across_pages():
    doc = HwpxDocument()
    short = doc.add_table(3, 2)
    long = doc.add_table(60, 2, header_rows=1)
    assert short._node.treat_as_char and not long._node.treat_as_char
    tbls = section(doc.to_bytes()).iter(HP + "tbl")
    flags = [(t.find(HP + "pos").get("treatAsChar"), t.get("pageBreak")) for t in tbls]
    assert flags == [("1", "CELL"), ("0", "CELL")]


def test_table_argument_checks():
    doc = HwpxDocument()
    with pytest.raises(ValueError):
        doc.add_table(0, 2)
    with pytest.raises(ValueError):
        doc.add_table(1, 2, col_widths=[1000])
    with pytest.raises(IndexError):
        doc.add_table(1, 1).cell(1, 0)


def test_validator_reports_broken_table_grid():
    doc = HwpxDocument()
    doc.add_table(2, 2)
    data = doc.to_bytes()
    xml = read_part(data, "Contents/section0.xml").decode()
    start = xml.index("<hp:tc ")
    end = xml.index("</hp:tc>", start) + len("</hp:tc>")
    broken = rebuild_zip(data, replace={"Contents/section0.xml": (xml[:start] + xml[end:]).encode()})
    messages = [i.message for i in validate_hwpx(broken)]
    assert any("without a cell" in m and "(0, 0)" in m for m in messages)


def test_nested_table_inside_cell_is_written():
    doc = HwpxDocument()
    outer = doc.add_table(1, 1)
    inner_doc_table = doc.add_table(1, 2, data=[["x", "y"]])
    # Move the second table into the outer cell to exercise nesting.
    holder = doc.sections[0].paragraphs.pop()
    outer.cell(0, 0)._node.paragraphs.append(holder)
    data = doc.to_bytes()
    assert len(list(section(data).iter(HP + "tbl"))) == 2
    assert validate_hwpx(data) == []
    assert inner_doc_table.cell(0, 1).text == "y"


# -- pictures -----------------------------------------------------------------


def test_image_info_formats():
    assert image_info(png(5, 3)).format == "png"
    assert (image_info(png(5, 3)).width_px, image_info(png(5, 3)).height_px) == (5, 3)
    gif = b"GIF89a" + struct.pack("<HH", 7, 9) + b"\x00" * 8
    assert (image_info(gif).format, image_info(gif).width_px, image_info(gif).height_px) == ("gif", 7, 9)
    bmp = b"BM" + b"\x00" * 16 + struct.pack("<ii", 11, -6) + b"\x00" * 30
    assert (image_info(bmp).width_px, image_info(bmp).height_px) == (11, 6)
    # SOI, APP0 (skipped), SOF0 with height 20 and width 30
    jpeg = (
        b"\xff\xd8"
        + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
        + b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 20, 30) + b"\x00" * 10
    )
    info = image_info(jpeg)
    assert (info.format, info.width_px, info.height_px, info.media_type) == ("jpg", 30, 20, "image/jpeg")
    with pytest.raises(ValueError):
        image_info(b"not an image")


def test_picture_is_embedded_and_listed():
    doc = HwpxDocument()
    image = png(40, 20)
    doc.add_picture(image, align="center")
    doc.add_paragraph("옆에 ").add_picture(image, height=units.pt(10))  # same bytes: stored once
    data = doc.to_bytes()
    assert read_part(data, "BinData/image1.png") == image
    pics = list(section(data).iter(HP + "pic"))
    assert len(pics) == 2
    assert {p.find(f"{HC}img").get("binaryItemIDRef") for p in pics} == {"image1"}
    # 96 DPI: 40 x 20 px -> 3000 x 1500 HWPUNIT
    cur = pics[0].find(HP + "curSz")
    assert (cur.get("width"), cur.get("height")) == ("3000", "1500")
    small = pics[1].find(HP + "curSz")
    assert (small.get("width"), small.get("height")) == (str(units.pt(10) * 2), str(units.pt(10)))
    manifest = parse_part(data, "Contents/content.hpf")
    items = [i for i in manifest.iter(OPF + "item") if i.get("id") == "image1"]
    assert len(items) == 1
    assert (items[0].get("href"), items[0].get("media-type"), items[0].get("isEmbeded")) == (
        "BinData/image1.png", "image/png", "1",
    )
    assert validate_hwpx(data) == []


def test_wide_picture_is_shrunk_to_text_width():
    doc = HwpxDocument()
    doc.add_picture(png(2000, 100))
    cur = section(doc.to_bytes()).find(f".//{HP}pic/{HP}curSz")
    assert int(cur.get("width")) == doc.page.text_width
    assert int(cur.get("height")) == round(100 * 75 * doc.page.text_width / (2000 * 75))


def test_validator_reports_missing_image_in_manifest():
    doc = HwpxDocument()
    doc.add_picture(png())
    data = doc.to_bytes()
    hpf = read_part(data, "Contents/content.hpf").decode()
    start = hpf.index('<opf:item id="image1"')
    end = hpf.index("/>", start) + 2
    broken = rebuild_zip(data, replace={"Contents/content.hpf": (hpf[:start] + hpf[end:]).encode()})
    assert any("image1" in i.message for i in validate_hwpx(broken))


# -- headers, footers, page numbers ---------------------------------------------


def test_header_and_footer_live_in_first_run():
    doc = HwpxDocument()
    doc.add_paragraph("본문")
    doc.add_footer("꼬리말")
    doc.add_header("머리말 1")
    doc.add_header("머리말 2")  # replaces the first header for the same pages
    doc.add_header("짝수 쪽", page_type="even")
    data = doc.to_bytes()
    first_run = section(data).find(f"{HP}p/{HP}run")
    kinds = [child[0].tag.split("}")[1] for child in first_run if child.tag == HP + "ctrl"]
    assert kinds == ["colPr", "header", "header", "footer"]
    heads = first_run.findall(f"{HP}ctrl/{HP}header")
    assert [h.get("applyPageType") for h in heads] == ["BOTH", "EVEN"]
    assert cell_text(heads[0]) == "머리말 2"
    body = heads[0].find(HP + "subList")
    assert int(body.get("textWidth")) == doc.page.text_width
    style = doc.header.find_style("머리말")
    assert body.find(HP + "p").get("styleIDRef") == str(style)
    with pytest.raises(ValueError):
        doc.add_header("x", page_type="first")
    assert validate_hwpx(data) == []


def test_page_number_in_footer_and_page_num_control():
    doc = HwpxDocument()
    footer = doc.add_footer(align="center")
    footer.paragraphs[0].add_run("- ")
    footer.paragraphs[0].add_page_number()
    doc.set_page_number("top_right", side_char="")
    data = doc.to_bytes()
    auto = section(data).find(f".//{HP}footer//{HP}autoNum")
    assert auto.get("numType") == "PAGE"
    assert auto.find(HP + "autoNumFormat").get("type") == "DIGIT"
    page_num = section(data).find(f".//{HP}ctrl/{HP}pageNum")
    assert (page_num.get("pos"), page_num.get("formatType")) == ("TOP_RIGHT", "DIGIT")
    with pytest.raises(ValueError):
        doc.set_page_number("middle")
    assert validate_hwpx(data) == []


# -- notes ----------------------------------------------------------------------


def test_footnotes_and_endnotes_are_numbered_separately():
    doc = HwpxDocument()
    p = doc.add_paragraph("가")
    p.add_footnote("각주 하나")
    p.add_run("나")
    p.add_endnote("미주 하나")
    doc.add_paragraph("다").add_footnote("각주 둘")
    data = doc.to_bytes()
    feet = list(section(data).iter(HP + "footNote"))
    ends = list(section(data).iter(HP + "endNote"))
    assert [f.get("number") for f in feet] == ["1", "2"]
    assert [e.get("number") for e in ends] == ["1"]
    assert feet[0].get("suffixChar") == "41"  # ")"
    first_run = feet[0].find(f"{HP}subList/{HP}p/{HP}run")
    auto = first_run.find(f"{HP}ctrl/{HP}autoNum")
    assert (auto.get("num"), auto.get("numType")) == ("1", "FOOTNOTE")
    # The note text follows the number after one space.
    assert first_run.find(HP + "t").text == " 각주 하나"
    note_para = feet[0].find(f"{HP}subList/{HP}p")
    assert note_para.get("styleIDRef") == str(doc.header.find_style("각주"))
    assert validate_hwpx(data) == []


def test_saving_twice_does_not_change_notes():
    doc = HwpxDocument()
    note = doc.add_paragraph("본문").add_footnote("내용")
    assert note.text == "내용"
    first = doc.to_bytes()
    second = doc.to_bytes()
    assert read_part(first, "Contents/section0.xml") == read_part(second, "Contents/section0.xml")
    assert note.text == "내용"
    assert doc.paragraphs[0].text == "본문"


# -- lists ----------------------------------------------------------------------


def para_pr(data: bytes, para):
    pid = para.get("paraPrIDRef")
    return header(data).find(f"{HH}refList/{HH}paraProperties/{HH}paraPr[@id='{pid}']")


def left_margin(pp) -> int:
    return int(pp.find(f"{HP}switch/{HP}case/{HH}margin/{HC}left").get("value"))


def test_bullets_reference_a_bullet_definition():
    doc = HwpxDocument()
    doc.add_bullet("하나")
    doc.add_bullet("둘", level=1)
    doc.add_bullet("셋", char="■")
    data = doc.to_bytes()
    bullets = header(data).find(f"{HH}refList/{HH}bullets")
    assert bullets.get("itemCnt") == "2"
    chars = {b.get("id"): b.get("char") for b in bullets.findall(HH + "bullet")}
    assert sorted(chars.values()) == ["■", "●"]
    paras = section(data).findall(HP + "p")
    heads = [para_pr(data, p).find(HH + "heading") for p in paras]
    assert [h.get("type") for h in heads] == ["BULLET"] * 3
    assert [chars[h.get("idRef")] for h in heads] == ["●", "●", "■"]
    assert [h.get("level") for h in heads] == ["0", "1", "0"]
    margins = [left_margin(para_pr(data, p)) for p in paras]
    assert margins[1] == margins[0] + 2000  # each level indents 20 pt
    assert validate_hwpx(data) == []


def test_numbered_lists_continue_and_restart():
    doc = HwpxDocument()
    doc.add_numbered("1")
    doc.add_numbered("2")
    doc.add_paragraph("사이 문단")
    doc.add_numbered("3")
    doc.add_numbered("새 1", restart=True)
    data = doc.to_bytes()
    paras = section(data).findall(HP + "p")
    heads = [para_pr(data, p).find(HH + "heading") for p in paras]
    ids = [h.get("idRef") if h.get("type") == "NUMBER" else None for h in heads]
    assert ids[0] == ids[1] == ids[3] != ids[4]
    assert ids[2] is None
    numberings = header(data).find(f"{HH}refList/{HH}numberings")
    assert int(numberings.get("itemCnt")) == 3  # 한글's outline numbering + two lists
    assert validate_hwpx(data) == []


def test_list_level_range_is_checked():
    with pytest.raises(ValueError):
        HwpxDocument().add_bullet("x", level=10)
    with pytest.raises(ValueError):
        HwpxDocument().add_paragraph("x", list_type="dash")


def test_explicit_margin_overrides_list_indent():
    doc = HwpxDocument()
    doc.add_bullet("x", level=2, margin_left=units.pt(5))
    data = doc.to_bytes()
    assert left_margin(para_pr(data, section(data).find(HP + "p"))) == units.pt(5)


def test_feature_sample_validates(tmp_path):
    doc = HwpxDocument(PageSetup(landscape=True))
    doc.add_header("머리말")
    doc.set_page_number()
    doc.add_table(2, 2, data=[["a", "b"], ["c", "d"]]).merge(0, 0, 0, 1)
    doc.add_picture(png())
    doc.add_paragraph("각주").add_footnote("내용")
    doc.add_bullet("목록")
    path = tmp_path / "f.hwpx"
    doc.save(path)
    assert validate_hwpx(path) == []
