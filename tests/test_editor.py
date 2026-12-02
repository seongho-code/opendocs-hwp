"""Reading and editing existing HWPX files (HwpxFile, HwpxPackage, xmltree).

Hancom-saved documents are not shipped with the repository. Tests use files
produced by HwpxDocument, hand-written XML that mirrors structures observed in
Hancom output (fields, layout caches), python-hwpx's Skeleton.hwpx when that
package is installed, and any ``*.hwpx`` in the directory named by the
``OPENDOCS_HWP_SAMPLES`` environment variable.
"""

import io
import os
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument, HwpxFile, validate_hwpx
from opendocs_hwp.hwpx import xmltree
from opendocs_hwp.hwpx.archive import HwpxPackage

from helpers import HC, HH, HP, OPF, parse_part, read_part, rebuild_zip


def png(width: int = 4, height: int = 2) -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload))

    raw = b"".join(b"\x00" + b"\x10\x20\x30" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def sample_bytes() -> bytes:
    doc = HwpxDocument()
    p = doc.add_paragraph("가나")
    p.add_run("다라", bold=True)
    p.add_footnote("각주")
    p.add_run("마바")
    table = doc.add_table(3, 3, data=[["A", "B", "C"], ["D", "E", "F"], ["G", "H", "I"]])
    table.merge(0, 0, 1, 1)
    doc.add_paragraph("끝 문단")
    return doc.to_bytes()


def entries(data: bytes) -> list[tuple[str, int, bytes]]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return [(i.filename, i.compress_type, zf.read(i)) for i in zf.infolist()]


def section_xml(data: bytes) -> str:
    return read_part(data, "Contents/section0.xml").decode()


# -- xmltree ---------------------------------------------------------------------


def test_xmltree_round_trip_is_byte_identical_for_our_parts():
    data = sample_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            if name.endswith((".xml", ".hpf", ".rdf")):
                raw = zf.read(name)
                assert xmltree.parse(raw).to_bytes() == raw, name


def test_xmltree_keeps_unused_and_nested_namespace_declarations():
    raw = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
        b'<a:root xmlns:a="urn:a" xmlns:unused="urn:u"><b:x xmlns:b="urn:b" b:k="1">t<a:y/>tail</b:x>'
        b'<a:z xml:space="preserve"> s </a:z></a:root>'
    )
    assert xmltree.parse(raw).to_bytes() == raw


def test_xmltree_new_elements_get_hancom_prefixes():
    part = xmltree.parse(b'<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><x xmlns="urn:x"/>')
    import xml.etree.ElementTree as ET

    ET.SubElement(part.root, HP + "t").text = "a&b"
    out = part.to_bytes().decode()
    assert f'xmlns:hp="{HP[1:-1]}"' in out and "<hp:t>a&amp;b</hp:t>" in out


# -- package ---------------------------------------------------------------------


def test_package_save_without_changes_keeps_every_entry():
    data = sample_bytes()
    pkg = HwpxPackage.open(data)
    pkg.xml("Contents/section0.xml")  # parsing alone must not rewrite the part
    assert entries(pkg.to_bytes()) == entries(data)


def test_package_rewrites_only_dirty_parts_and_keeps_mimetype_first():
    data = rebuild_zip(sample_bytes(), compress_mimetype=True)
    pkg = HwpxPackage.open(data)
    part = pkg.xml("Contents/section0.xml")
    part.root.set("touched", "1")
    pkg.mark_dirty("Contents/section0.xml")
    pkg.write("Custom/extra.bin", b"\x00\x01", compress=False)
    out = pkg.to_bytes()
    before, after = dict((n, d) for n, _, d in entries(data)), dict((n, d) for n, _, d in entries(out))
    changed = {n for n in after if before.get(n) != after[n]}
    assert changed == {"Contents/section0.xml", "Custom/extra.bin"}
    infos = zipfile.ZipFile(io.BytesIO(out)).infolist()
    assert infos[0].filename == "mimetype" and infos[0].compress_type == zipfile.ZIP_STORED
    assert infos[-1].filename == "Custom/extra.bin" and infos[-1].compress_type == zipfile.ZIP_STORED


def test_package_rejects_non_hwpx():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", "x")
    with pytest.raises(ValueError):
        HwpxPackage.open(buf.getvalue())


# -- reading -----------------------------------------------------------------------


def test_reading_text_paragraphs_tables():
    doc = HwpxFile.open(sample_bytes())
    assert [p.text for p in doc.paragraphs] == ["가나다라마바", "", "끝 문단"]
    assert "각주" in doc.text and "끝 문단" in doc.text
    (table,) = doc.tables
    assert (table.rows, table.cols) == (3, 3)
    assert table.to_list() == [
        ["A\nB\nD\nE", "A\nB\nD\nE", "C"],
        ["A\nB\nD\nE", "A\nB\nD\nE", "F"],
        ["G", "H", "I"],
    ]
    anchor = table.cell(1, 1)
    assert (anchor.row, anchor.col, anchor.row_span, anchor.col_span) == (0, 0, 2, 2)
    assert doc.sections[0].page.text_width == HwpxDocument().page.text_width
    assert doc.styles[:3] == ["바탕글", "본문", "개요 1"]


# -- replacing text ---------------------------------------------------------------


def test_replace_across_runs_keeps_start_formatting():
    doc = HwpxFile.open(sample_bytes())
    p = doc.paragraphs[0]
    plain, bold = p.runs[1].char_pr_id, p.runs[2].char_pr_id
    assert p.replace("나다", "XY") == 1
    assert p.text == "가XY라마바"
    texts = [(r.char_pr_id, r.text) for r in p.runs if r.text]
    assert texts[:2] == [(plain, "가XY"), (bold, "라")]


def test_replace_never_crosses_a_control():
    doc = HwpxFile.open(sample_bytes())
    # "라" and "마" are separated by the footnote control
    assert doc.paragraphs[0].replace("라마", "?") == 0
    assert doc.replace_text("마바", "MB") == 1
    assert doc.paragraphs[0].text == "가나다라MB"


def test_replace_text_everywhere_and_save():
    doc = HwpxFile.open(sample_bytes())
    assert doc.replace_text("E", "이") == 1  # table cell
    assert doc.replace_text("각주", "주석") == 1  # footnote body
    data = doc.to_bytes()
    assert validate_hwpx(data) == []
    again = HwpxFile.open(data)
    assert again.tables[0].cell(0, 0).text == "A\nB\nD\n이"
    assert "주석" in again.text
    # The preview text is regenerated.
    assert "주석".encode() in read_part(data, "Preview/PrvText.txt")


def test_replacement_with_tab_and_newline_creates_elements():
    doc = HwpxFile.open(sample_bytes())
    doc.paragraphs[2].replace(" ", "\t")
    doc.paragraphs[2].replace("문단", "문\n단")
    xml = section_xml(doc.to_bytes())
    assert "<hp:t>끝<hp:tab/>문<hp:lineBreak/>단</hp:t>" in xml


def test_set_paragraph_text_keeps_section_settings():
    doc = HwpxFile.open(sample_bytes())
    first = doc.paragraphs[0]
    first.text = "새 첫 문단"
    data = doc.to_bytes()
    assert validate_hwpx(data) == []
    reopened = HwpxFile.open(data)
    assert reopened.paragraphs[0].text == "새 첫 문단"
    assert "secPr" in section_xml(data).split("새 첫 문단")[0]
    # The footnote control (an object, not text) stays in the paragraph.
    assert "<hp:footNote" in section_xml(data)


def test_edits_drop_stale_layout_cache_only_where_needed():
    data = sample_bytes()
    xml = section_xml(data)
    cache = "<hp:linesegarray><hp:lineseg textpos=\"0\"/></hp:linesegarray>"
    xml = xml.replace("</hp:p>", cache + "</hp:p>")  # every paragraph gets a (fake) cache
    data = rebuild_zip(data, replace={"Contents/section0.xml": xml.encode()})
    doc = HwpxFile.open(data)
    doc.tables[0].cell(2, 2).text = "바뀜"
    out = section_xml(doc.to_bytes())
    sec = HwpxFile.open(doc.to_bytes()).sections[0]
    with_cache = [p.text for p in sec.iter_paragraphs() if p.element.find(HP + "linesegarray") is not None]
    # The edited cell paragraph and the paragraph holding the table lost their cache...
    assert "바뀜" not in with_cache and "" not in with_cache[1:2]
    # ...the others kept it.
    assert "가나다라마바" in with_cache and "끝 문단" in with_cache and "G" in with_cache
    assert out.count("<hp:linesegarray>") == xml.count("<hp:linesegarray>") - 2


# -- adding content -----------------------------------------------------------------


def test_add_paragraph_with_style_and_format():
    data = sample_bytes()
    before = parse_part(data, "Contents/header.xml")
    char_count = len(before.find(f"{HH}refList/{HH}charProperties"))
    doc = HwpxFile.open(data)
    sec = doc.sections[0]
    a = sec.add_paragraph("새 문단", bold=True, size=14, color="#FF0000")
    b = sec.add_paragraph("같은 모양", bold=True, size=14, color="#FF0000")
    c = sec.add_paragraph("개요", style="개요 1", after=doc.paragraphs[0], align="center")
    assert a.runs[0].char_pr_id == b.runs[0].char_pr_id  # deduplicated
    out = doc.to_bytes()
    assert validate_hwpx(out) == []
    header = parse_part(out, "Contents/header.xml")
    char_props = header.find(f"{HH}refList/{HH}charProperties")
    assert int(char_props.get("itemCnt")) == len(char_props) == char_count + 1
    new = char_props.find(f"{HH}charPr[@id='{a.runs[0].char_pr_id}']")
    assert new.get("height") == "1400" and new.get("textColor") == "#FF0000"
    tags = [child.tag.split("}")[1] for child in new]
    assert tags.index("offset") < tags.index("bold") < tags.index("underline")
    texts = [p.text for p in HwpxFile.open(out).paragraphs]
    assert texts == ["가나다라마바", "개요", "", "끝 문단", "새 문단", "같은 모양"]
    assert c.style_name == "개요 1"
    pp = header.find(f".//{HH}paraPr[@id='{c.element.get('paraPrIDRef')}']")
    assert pp.find(HH + "align").get("horizontal") == "CENTER"
    assert pp.find(HH + "heading").get("type") == "OUTLINE"


def test_add_paragraph_copies_neighbour_shape_and_margins_follow_hancom_rule():
    doc = HwpxFile.open(sample_bytes())
    sec = doc.sections[0]
    last = doc.paragraphs[-1]
    p = sec.add_paragraph("이웃 모양", after=last)
    assert p.element.get("paraPrIDRef") == last.element.get("paraPrIDRef")
    q = sec.add_paragraph("여백", margin_left=1000)
    out = doc.to_bytes()
    pp = parse_part(out, "Contents/header.xml").find(f".//{HH}paraPr[@id='{q.element.get('paraPrIDRef')}']")
    case = pp.find(f"{HP}switch/{HP}case/{HH}margin/{HC}left")
    default = pp.find(f"{HP}switch/{HP}default/{HH}margin/{HC}left")
    assert (case.get("value"), default.get("value")) == ("1000", "2000")


def test_add_run_and_unknown_option():
    doc = HwpxFile.open(sample_bytes())
    p = doc.paragraphs[-1]
    run = p.add_run(" 굵게", bold=True, font="맑은 고딕")
    assert p.text == "끝 문단 굵게" and run.text == " 굵게"
    with pytest.raises(TypeError):
        p.add_run("x", blod=True)
    out = doc.to_bytes()
    assert validate_hwpx(out) == []
    faces = [f.get("face") for f in parse_part(out, "Contents/header.xml").iter(HH + "font")]
    assert faces.count("맑은 고딕") == 7  # one per language list


def test_add_table_and_picture_to_existing_document():
    doc = HwpxFile.open(sample_bytes())
    existing_ids = {el.get("id") for el in doc.sections[0].root.iter() if el.get("id") not in (None, "", "0")}
    sec = doc.sections[0]
    table = sec.add_table(2, 2, data=[["k", "v"], [1, 2]], header_rows=1)
    sec.add_picture(png(), align="center")
    sec.add_picture(png())  # same image: one BinData entry
    table.cell(0, 0).background = "#D9E2F3"
    out = doc.to_bytes()
    assert validate_hwpx(out) == []
    reopened = HwpxFile.open(out)
    assert reopened.tables[-1].to_list() == [["k", "v"], ["1", "2"]]
    assert reopened.tables[-1].cell(0, 0).background == "#D9E2F3"
    new_ids = {el.get("id") for el in reopened.sections[0].root.iter() if el.get("id") not in (None, "", "0")}
    assert len(new_ids - existing_ids) >= 2 and not (existing_ids & (new_ids - existing_ids))
    manifest = parse_part(out, "Contents/content.hpf")
    images = [i for i in manifest.iter(OPF + "item") if i.get("href", "").startswith("BinData/")]
    assert len(images) == 1 and read_part(out, images[0].get("href")) == png()


def test_table_add_row_and_merged_last_row():
    doc = HwpxFile.open(sample_bytes())
    table = doc.tables[0]
    cells = table.add_row(["x", None, 3])
    assert [c.text for c in cells] == ["x", "", "3"]
    assert table.rows == 4 and table.to_list()[3] == ["x", "", "3"]
    out = doc.to_bytes()
    assert validate_hwpx(out) == []
    merged = HwpxDocument()
    merged.add_table(2, 2).merge(0, 0, 1, 0)
    with pytest.raises(ValueError):
        HwpxFile.open(merged.to_bytes()).tables[0].add_row()


def test_delete_paragraph_rules():
    doc = HwpxFile.open(sample_bytes())
    with pytest.raises(ValueError):
        doc.paragraphs[0].delete()  # holds secPr
    doc.paragraphs[-1].delete()
    assert [p.text for p in doc.paragraphs] == ["가나다라마바", ""]
    cell = doc.tables[0].cell(2, 2)
    with pytest.raises(ValueError):
        cell.paragraphs[0].delete()  # last paragraph of the cell
    assert validate_hwpx(doc.to_bytes()) == []


# -- fields (누름틀) ------------------------------------------------------------------

FIELD_PARAGRAPH = (
    '<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
    '<hp:run charPrIDRef="0"><hp:ctrl><hp:fieldBegin id="77" type="CLICK_HERE" name="날짜" editable="1" '
    'dirty="0" zorder="-1" fieldid="627272811"><hp:parameters cnt="1" name="">'
    '<hp:stringParam name="Command" xml:space="preserve">Clickhere:set:44:Direction:wstring:2:날짜 </hp:stringParam>'
    "</hp:parameters></hp:fieldBegin></hp:ctrl></hp:run>"
    '<hp:run charPrIDRef="1"><hp:t>날짜</hp:t></hp:run>'
    '<hp:run charPrIDRef="0"><hp:ctrl><hp:fieldEnd beginIDRef="77" fieldid="627272811"/></hp:ctrl><hp:t/></hp:run>'
    '<hp:linesegarray><hp:lineseg textpos="0"/></hp:linesegarray></hp:p>'
    '<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
    '<hp:run charPrIDRef="0"><hp:t>이름: </hp:t><hp:ctrl><hp:fieldBegin id="78" type="CLICK_HERE" name="이름" '
    'editable="1" dirty="0" zorder="-1" fieldid="627272811"/></hp:ctrl>'
    '<hp:ctrl><hp:fieldEnd beginIDRef="78" fieldid="627272811"/></hp:ctrl><hp:t/></hp:run></hp:p>'
)


def with_fields() -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("앞 문단")
    data = doc.to_bytes()
    xml = section_xml(data).replace("</hs:sec>", FIELD_PARAGRAPH + "</hs:sec>")
    return rebuild_zip(data, replace={"Contents/section0.xml": xml.encode()})


def test_fields_read_and_fill():
    doc = HwpxFile.open(with_fields())
    assert dict(doc.fields) == {"날짜": "날짜", "이름": ""}
    doc.fields["날짜"] = "2026-12-02"
    doc.fields["이름"] = "홍길동"
    with pytest.raises(KeyError):
        doc.fields["없음"] = "x"
    out = doc.to_bytes()
    assert validate_hwpx(out) == []
    again = HwpxFile.open(out)
    assert dict(again.fields) == {"날짜": "2026-12-02", "이름": "홍길동"}
    assert [p.text for p in again.paragraphs][-2:] == ["2026-12-02", "이름: 홍길동"]
    xml = section_xml(out)
    # Guide text had its own (red) shape; the value takes the shape around the field.
    assert '<hp:run charPrIDRef="0"><hp:t>2026-12-02</hp:t></hp:run>' in xml
    assert xml.count('dirty="1"') == 2
    assert "linesegarray" not in xml


# -- other files ----------------------------------------------------------------------


def skeleton_path() -> Path | None:
    try:
        import hwpx  # python-hwpx
    except ImportError:
        return None
    path = Path(hwpx.__file__).parent / "data" / "Skeleton.hwpx"
    return path if path.exists() else None


@pytest.mark.skipif(skeleton_path() is None, reason="python-hwpx (Skeleton.hwpx, saved by 한글 2024) not installed")
def test_edit_hancom_2024_blank_document():
    data = skeleton_path().read_bytes()
    pkg = HwpxPackage.open(data)
    assert entries(pkg.to_bytes()) == entries(data)
    doc = HwpxFile.open(data)
    doc.paragraphs[0].text = "첫 문단"
    doc.sections[0].add_paragraph("개요", style="개요 1")
    doc.sections[0].add_table(2, 2, data=[["a", "b"], ["c", "d"]])
    out = doc.to_bytes()
    assert validate_hwpx(out) == []
    import hwpx

    other = hwpx.HwpxDocument.open(io.BytesIO(out))
    assert "첫 문단" in other.text.plain() and "개요" in other.text.plain()


def external_samples() -> list[Path]:
    folder = os.environ.get("OPENDOCS_HWP_SAMPLES")
    return sorted(Path(folder).glob("*.hwpx")) if folder else []


@pytest.mark.parametrize("path", external_samples(), ids=lambda p: p.name)
def test_external_sample_round_trip_and_edit(path):
    data = path.read_bytes()
    errors_before = [i for i in validate_hwpx(data) if i.severity == "error"]
    assert entries(HwpxPackage.open(data).to_bytes())[1:] == entries(data)[1:]  # mimetype may be re-stored
    doc = HwpxFile.open(data)
    text = doc.text
    doc.sections[0].add_paragraph("opendocs-hwp 편집 시험")
    for p in doc.iter_paragraphs():
        if p.text.strip():
            p.replace(p.text.strip()[0], p.text.strip()[0])  # touch a real paragraph
            break
    out = doc.to_bytes()
    errors_after = [i for i in validate_hwpx(out) if i.severity == "error"]
    assert len(errors_after) <= len(errors_before)
    assert HwpxFile.open(out).text.startswith(text[: len(text) // 2])


def test_cli_text_and_fill(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    source = tmp_path / "form.hwpx"
    source.write_bytes(with_fields())
    assert main(["text", "--fields", str(source)]) == 0
    assert "[날짜] 날짜" in capsys.readouterr().out
    target = tmp_path / "filled.hwpx"
    assert main(["fill", str(source), str(target), "이름=홍길동", "--replace", "앞=뒤"]) == 0
    doc = HwpxFile.open(target)
    assert doc.fields["이름"] == "홍길동" and doc.paragraphs[0].text == "뒤 문단"
    assert main(["fill", str(source), str(target), "없음=x"]) == 1
