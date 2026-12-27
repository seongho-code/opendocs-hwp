"""HWPX <-> HWP 5.0: what is carried (문서 정보, cell zones, field names, scripts, ...), what cannot be (개체
하이퍼링크, 줄 번호, ...) is said, and a save in the other format answers with the converter's warnings."""

from __future__ import annotations

import io
import struct
import threading
import zipfile
import xml.etree.ElementTree as ET

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert, convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_objects import new_shape, with_shapes
from test_editor_tables import open_doc
from test_editor_server import request

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
OPF = "{http://www.idpf.org/2007/opf/}"
META = {"title": "분기 보고서", "subject": "매출", "author": "홍길동", "keywords": "보고 매출"}


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def source() -> bytes:
    """A document with 문서 정보, a table with a cell zone and a cell with a field name, and 줄 번호 (which HWP 5.0
    cannot keep)."""
    d = HwpxDocument()
    d.add_table(2, 2)
    pkg = HwpxPackage.open(d.to_bytes())
    hpf = pkg.xml("Contents/content.hpf")
    md = hpf.root.find(OPF + "metadata")
    title = md.find(OPF + "title")
    if title is None:
        title = ET.SubElement(md, OPF + "title")
    title.text = META["title"]
    for key, name in (("subject", "subject"), ("author", "creator"), ("keywords", "keyword")):
        el = next((m for m in md.findall(OPF + "meta") if m.get("name") == name), None)
        if el is None:
            el = ET.SubElement(md, OPF + "meta", {"name": name, "content": "text"})
        el.text = META[key]
    pkg.mark_dirty("Contents/content.hpf")
    name = pkg.section_names()[0]
    tbl = next(pkg.xml(name).root.iter(HP + "tbl"))
    zones = ET.Element(HP + "cellzoneList")
    ET.SubElement(zones, HP + "cellzone", {"startRowAddr": "0", "startColAddr": "0", "endRowAddr": "0", "endColAddr": "1",
                                           "borderFillIDRef": tbl.get("borderFillIDRef")})
    tbl.insert(list(tbl).index(tbl.find(HP + "tr")), zones)
    next(tbl.iter(HP + "tc")).set("name", "amount")
    next(pkg.xml(name).root.iter(HP + "visibility")).set("showLineNumber", "1")
    pkg.mark_dirty(name)
    buf = io.BytesIO()
    pkg.save(buf)
    return buf.getvalue()


def test_summary_information_and_cell_zones_survive_hwp():
    warnings: list[str] = []
    data = hwpx_to_hwp(source(), warnings=warnings)
    assert [str(i) for i in validate_hwp(data) if i.severity == "error"] == []
    assert [w for w in warnings if "줄 번호" in w] == warnings and len(warnings) == 1
    meta = load(data).export()["meta"]
    assert {k: meta[k] for k in META} == META
    # the zone (row 0, columns 0-1) in the TABLE record: rows before columns, as the 한글 viewer reads them
    table = next(r for r in HwpFile.open(data).sections[0].records if r.tag == R.TAG_TABLE)
    assert struct.unpack("<5H", table.data[-10:])[:4] == (0, 0, 0, 1)
    back = convert(data)
    assert [str(i) for i in validate_hwpx(back) if i.severity == "error"] == []
    assert {k: load(back).export()["meta"][k] for k in META} == META
    pkg = HwpxPackage.open(back)
    assert next(pkg.xml(pkg.section_names()[0]).root.iter(HP + "tc")).get("name") == "amount"
    zone = next(pkg.xml(pkg.section_names()[0]).root.iter(HP + "cellzone"))
    assert [zone.get(k) for k in ("startRowAddr", "startColAddr", "endRowAddr", "endColAddr")] == ["0", "0", "0", "1"]


def test_saving_in_the_other_format_answers_with_the_warnings(server, tmp_path):
    path = tmp_path / "a.hwpx"
    path.write_bytes(source())
    doc = open_doc(server, path)
    def save_to(target) -> dict:
        status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(target)})
        assert status == 200, res
        return res

    res = save_to(tmp_path / "a.hwp")
    assert res["count"] >= 1 and any("줄 번호" in w for w in res["warnings"])
    assert "warnings" not in save_to(path)


# -- issue 4 -----------------------------------------------------------------

SCRIPTS = ['var Documents = XHwpDocuments;\r\n', 'function OnDocument_Open()\r\n{\r\n\t// 안녕 \U0001F600\r\n}\r\n', "", ""]


def edited(change, data: bytes | None = None) -> bytes:
    """``data`` (a new document with a rectangle holding text) after ``change(package, section root)``."""
    pkg = HwpxPackage.open(data or boxed())
    name = pkg.section_names()[0]
    change(pkg, pkg.xml(name).root)
    pkg.mark_dirty(name)
    return pkg.to_bytes()


def boxed() -> bytes:
    """A document with one text box, made by the editor."""
    d = HwpxDocument()
    d.add_paragraph("첫 줄")
    model = load(d.to_bytes())
    model.apply(with_shapes({"model": model.export()}, new_shape("textbox", "a")))
    return model.to_bytes()


def add_scripts(pkg, texts=SCRIPTS):
    for k, name in enumerate(("header", "source")):
        part = f"Scripts/{name}Scripts.js"
        pkg.write(part, texts[k].encode("utf-16-le"))
        pkg.add_manifest_item(f"{name}sc", part, "application/x-javascript ;charset=utf-16")


def script_parts(data: bytes) -> dict:
    pkg = HwpxPackage.open(data)
    return {n: pkg.read(n).decode("utf-16-le") for n in pkg.names() if n.startswith("Scripts/")}


def converted(data: bytes) -> tuple[bytes, list[str], bytes, list[str]]:
    warnings: list[str] = []
    hwp = hwpx_to_hwp(data, warnings=warnings)
    assert [str(i) for i in validate_hwp(hwp) if i.severity == "error"] == []
    back, notes = convert_ex(hwp)
    assert [str(i) for i in validate_hwpx(back) if i.severity == "error"] == []
    return hwp, warnings, back, notes


@pytest.mark.parametrize("compress", [True, False])
def test_scripts_are_carried_both_ways(compress):
    data = edited(lambda pkg, _: add_scripts(pkg))
    warnings: list[str] = []
    hwp = hwpx_to_hwp(data, warnings=warnings, compress=compress)
    assert warnings == []
    f = HwpFile.open(hwp)
    assert f.header.flags & R.FLAG_SCRIPT
    stream, version = f.cfb.read("Scripts/DefaultJScript"), f.cfb.read("Scripts/JScriptVersion")
    if compress:
        stream, version = R.decompress(stream), R.decompress(version)
    assert version == struct.pack("<II", 1, 0) and stream.endswith(b"\xff\xff\xff\xff")
    assert struct.unpack_from("<I", stream)[0] == len(SCRIPTS[0])
    back, notes = convert_ex(hwp)
    assert notes == [] and script_parts(back) == {"Scripts/headerScripts.js": SCRIPTS[0],
                                                  "Scripts/sourceScripts.js": SCRIPTS[1]}


def test_the_empty_script_of_hancom_is_no_script():
    empty = ["var Documents = XHwpDocuments;\r\nvar Document = Documents.Active_XHwpDocument;\r\n",
             "function OnDocument_New()\r\n{\r\n\t//todo : \r\n}\r\n"]
    hwp, warnings, back, notes = converted(edited(lambda pkg, _: add_scripts(pkg, empty)))
    assert warnings == notes == [] and script_parts(back) == {}
    f = HwpFile.open(hwp)
    assert not f.header.flags & R.FLAG_SCRIPT and not [s for s in f.cfb.streams() if s.startswith("Scripts")]


@pytest.mark.parametrize("stream", [b"", b"\x01", struct.pack("<I", 0xFFFFFFFF) + b"ab", struct.pack("<I", 2) + b"a\0"])
def test_a_broken_script_stream_is_said_not_followed(stream):
    f = HwpFile.open(hwpx_to_hwp(source(), compress=False))
    f.cfb.write("Scripts/DefaultJScript", stream)
    f.header.flags &= ~R.FLAG_COMPRESSED
    f.cfb.write("FileHeader", f.header.to_bytes())
    back, notes = convert_ex(f.cfb.to_bytes())
    assert any("문서 스크립트 1개" in w for w in notes) and script_parts(back) == {}


def test_a_script_part_that_is_not_utf16_is_said():
    def change(pkg, _):
        pkg.write("Scripts/sourceScripts.js", b"abc")
    warnings: list[str] = []
    hwpx_to_hwp(edited(change), warnings=warnings)
    assert any("문서 스크립트 파일 1개" in w for w in warnings)


def test_what_hwp_has_no_known_place_for_is_said():
    def change(pkg, root):
        next(root.iter(HP + "rect")).set("href", "http://example.com;1;0;0;")
        next(root.iter(HP + "lineNumberShape")).set("countBy", "1")
        next(root.iter(HP + "drawText")).find(HP + "subList").set("linkListNextIDRef", "7")
        ET.SubElement(next(root.iter(HP + "secPr")), HP + "presentation", {"effect": "none"})
        pkg.write("DocHistory/versionlog0.xml", b"<x/>")
        root.append(ET.Comment("a comment is not an element"))
        pkg.write("Custom/bibliography.xml", b"<Sources><Source/><Source/></Sources>")
    warnings: list[str] = []
    assert validate_hwp(hwpx_to_hwp(edited(change), warnings=warnings)) == []
    said = "\n".join(warnings)
    for part in ("개체 하이퍼링크 1개", "구역 1개의 줄 번호", "글상자 연결 1개", "한글 문서 이력 1개", "참고 문헌 자료 2개",
                 "프레젠테이션 설정"):
        assert part in said
    assert len(warnings) == 6 and all(w.endswith("(.hwpx에는 남습니다).") for w in warnings)
    assert converted(boxed())[1::2] == ([], [])


def test_a_broken_part_that_is_not_converted_does_not_stop_the_conversion():
    warnings: list[str] = []
    assert validate_hwp(hwpx_to_hwp(edited(lambda pkg, _: pkg.write("Custom/bibliography.xml", b"<a")),
                                    warnings=warnings)) == []
    assert any("참고 문헌" in w for w in warnings)


def test_text_box_name_and_cell_name_are_carried():
    def change(_, root):
        next(root.iter(HP + "drawText")).set("name", "제목 \U0001F600")
        next(root.iter(HP + "drawText")).set("editable", "1")
    _, warnings, back, notes = converted(edited(change))
    draw = next(HwpxPackage.open(back).xml("Contents/section0.xml").root.iter(HP + "drawText"))
    assert warnings == notes == [] and (draw.get("name"), draw.get("editable")) == ("제목 \U0001F600", "1")


def test_records_that_may_hold_more_are_said():
    """HWP -> HWPX: values in places the spec does not describe, and 한글's history."""
    hwp = HwpFile.open(hwpx_to_hwp(boxed()))
    sec = hwp.sections[0]
    for r in sec.records:
        if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"dces":
            r.data = r.data[:30] + b"\x01" + r.data[31:]
        if r.tag == R.TAG_LIST_HEADER and len(r.data) == 33:
            r.data = r.data[:20] + b"\x01" + r.data[21:]
    at = next(i for i, r in enumerate(sec.records) if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b" osg")
    params = struct.pack("<HhHHHH", 0x21B, 1, 0, 0x4000, 1, 0)
    sec.records.insert(at + 1, R.Record(R.TAG_CTRL_DATA, sec.records[at].level + 1, params))
    sec._changed()
    data = hwp.to_bytes()
    cfb = HwpFile.open(data).cfb
    cfb.write("DocHistory/VersionLog0", b"x")
    back, notes = convert_ex(cfb.to_bytes())
    said = "\n".join(notes)
    for part in ("개체 1개의 추가 설정", "줄 번호", "글상자 연결", "문서 이력 1개"):
        assert part in said
    assert len(notes) == 4 and validate_hwpx(back) == []


def test_outline_levels_8_to_10_keep_their_numbering_and_margins():
    d = HwpxDocument()
    pkg = HwpxPackage.open(d.to_bytes())
    head = pkg.xml(pkg.header_name()).root
    hh = "{http://www.hancom.co.kr/hwpml/2011/head}"
    para = next(head.iter(hh + "paraPr"))
    old = para.find(hh + "heading")
    at = 0
    if old is not None:
        at = list(para).index(old)
        para.remove(old)
    switch = ET.Element(HP + "switch")
    case = ET.SubElement(switch, HP + "case", {HP + "required-namespace": "http://www.hancom.co.kr/hwpml/2016/HwpUnitChar"})
    ET.SubElement(case, hh + "heading", {"type": "OUTLINE", "idRef": "0", "level": "8"})
    para.insert(at, switch)
    hc = "{http://www.hancom.co.kr/hwpml/2011/core}"
    margins = list(para.iter(hh + "margin"))
    assert margins
    for margin in margins:
        left = margin.find(hc + "left")
        if left is None:
            left = ET.SubElement(margin, hc + "left", {"unit": "HWPUNIT"})
        left.set("value", "4000")
    pkg.mark_dirty(pkg.header_name())
    back = HwpxPackage.open(convert(hwpx_to_hwp(pkg.to_bytes())))
    para = next(back.xml(back.header_name()).root.iter(hh + "paraPr"))
    assert [h.get("level") for h in para.iter(hh + "heading")][0] == "8"
    assert "4000" in [e.get("value") for e in para.iter(hc + "left")]


def test_font_type_information_survives():
    hh = "{http://www.hancom.co.kr/hwpml/2011/head}"
    pkg = HwpxPackage.open(HwpxDocument().to_bytes())
    font = next(pkg.xml(pkg.header_name()).root.iter(hh + "font"))
    for child in list(font):
        font.remove(child)
    sub = {"face": "바탕", "type": "TTF", "isEmbedded": "0", "binaryItemIDRef": ""}
    info = {"familyType": "FCAT_GOTHIC", "weight": "6", "proportion": "4", "contrast": "0", "strokeVariation": "1",
            "armStyle": "1", "letterform": "1", "midline": "1", "xHeight": "1"}
    ET.SubElement(font, hh + "substFont", sub)
    ET.SubElement(font, hh + "typeInfo", info)
    pkg.mark_dirty(pkg.header_name())
    back = HwpxPackage.open(convert(hwpx_to_hwp(pkg.to_bytes())))
    font = next(back.xml(back.header_name()).root.iter(hh + "font"))
    assert font.find(hh + "substFont").attrib == sub and font.find(hh + "typeInfo").attrib == info


def with_settings(change) -> bytes:
    """A document with a table and a tab, with ``change(header, section, settings)`` applied to its XML."""
    d = HwpxDocument()
    d.add_paragraph("가\t나")
    d.add_table(1, 1)
    pkg = HwpxPackage.open(d.to_bytes())
    names = (pkg.header_name(), pkg.section_names()[0], "settings.xml")
    change(*(pkg.xml(n).root for n in names))
    for n in names:
        pkg.mark_dirty(n)
    buf = io.BytesIO()
    pkg.save(buf)
    return buf.getvalue()


HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
CONFIG = "{urn:oasis:names:tc:opendocument:xmlns:config:1.0}"


def print_info(settings, method: str) -> None:
    items = ET.SubElement(settings, CONFIG + "config-item-set", {"name": "PrintInfo"})
    for name, value in (("PrintMethod", method), ("ZoomX", "100"), ("PrintCropMark", "0")):
        ET.SubElement(items, CONFIG + "config-item", {"name": name, "type": "short"}).text = value


def test_small_settings_at_their_defaults_say_nothing():
    def change(header, section, settings):
        print_info(settings, "0")
        ET.SubElement(ET.SubElement(header, HH + "forbiddenWordList"), HH + "forbiddenWord").text = "IAA="  # a space
        next(section.iter(HP + "tbl")).set("noAdjust", "0")

    warnings: list[str] = []
    hwpx_to_hwp(with_settings(change), warnings=warnings)
    assert warnings == []


def test_small_settings_without_a_place_in_hwp_are_said():
    def change(header, section, settings):
        print_info(settings, "4")
        ET.SubElement(ET.SubElement(header, HH + "forbiddenWordList"), HH + "forbiddenWord").text = "IQA="  # "!"
        next(header.iter(HH + "style")).set("lockForm", "1")
        tbl = next(section.iter(HP + "tbl"))
        tbl.set("noAdjust", "1")
        tbl.set("lock", "1")
        ET.SubElement(tbl, HP + "label", {"labelcols": "2"})
        next(section.iter(HP + "tab")).set("leader", "3")

    warnings: list[str] = []
    data = hwpx_to_hwp(with_settings(change), warnings=warnings)
    assert [str(i) for i in validate_hwp(data) if i.severity == "error"] == []
    for words in ("금칙 문자", "인쇄 설정", "양식 모드 보호", "크기 고정", "라벨 용지", "채움 모양", "잠금"):
        assert any(words in w for w in warnings), words
    assert len(warnings) == 7


def test_caret_and_anchor_hold_survive_hwp():
    def change(header, section, settings):
        caret = next(e for e in settings.iter() if e.tag.endswith("}CaretPosition"))
        caret.set("listIDRef", "0"), caret.set("paraIDRef", "1"), caret.set("pos", "3")
        next(section.iter(HP + "tbl")).find(HP + "pos").set("holdAnchorAndSO", "1")

    with zipfile.ZipFile(io.BytesIO(convert(hwpx_to_hwp(with_settings(change))))) as z:
        assert 'listIDRef="0" paraIDRef="1" pos="3"' in z.read("settings.xml").decode()
        assert 'holdAnchorAndSO="1"' in z.read("Contents/section0.xml").decode()
