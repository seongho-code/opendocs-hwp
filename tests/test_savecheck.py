"""Oddities of an opened file that 한글 accepts must not keep the editor from saving it; new defects still do."""

import re

import pytest

from opendocs_hwp import HwpxDocument, validate_hwpx
from opendocs_hwp.app import savecheck
from opendocs_hwp.app.common import new_tab_defs
from opendocs_hwp.app.server import ApiError, Session
from opendocs_hwp.hwpx.archive import HwpxPackage

from helpers import read_part, rebuild_zip


def good() -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("검증용")
    return doc.to_bytes()


def patched(data: bytes, part: str, pattern: str, repl: str, count: int = 1) -> bytes:
    xml = read_part(data, part).decode()
    new = re.sub(pattern, repl, xml, count=count)
    assert new != xml, pattern
    return rebuild_zip(data, replace={part: new.encode()})


def errors(data: bytes) -> list[str]:
    return [f"{i.part}: {i.message}" for i in validate_hwpx(data) if i.severity == "error"]


def open_edit_save(tmp_path, data: bytes, edit=None) -> bytes:
    source = tmp_path / "in.hwpx"
    source.write_bytes(data)
    session = Session()
    doc = session.open(str(source))
    model = doc.adapter.export()
    if edit:
        edit(model)
    session.save(doc, model, str(tmp_path / "out.hwpx"))
    saved = (tmp_path / "out.hwpx").read_bytes()
    Session().open(str(tmp_path / "out.hwpx")).adapter.export()
    return saved


def type_text(model) -> None:
    for p in model["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if it.get("t"):
                it["t"] += " 더"
                return
    raise AssertionError("no text")


def dangling_style() -> bytes:
    return patched(good(), "Contents/header.xml", r'nextStyleIDRef="\d+"', 'nextStyleIDRef="124"')


def test_a_dangling_reference_of_the_opened_file_does_not_block_saving(tmp_path):
    data = dangling_style()
    assert errors(data)
    saved = open_edit_save(tmp_path, data, type_text)
    assert errors(saved) == errors(data)
    assert b'nextStyleIDRef="124"' in read_part(saved, "Contents/header.xml")


def test_only_new_problems_are_refused():
    data = dangling_style()
    worse = patched(data, "Contents/section0.xml", r'charPrIDRef="\d+"', 'charPrIDRef="99"')
    assert savecheck.refusals(data, data) == []
    found = savecheck.refusals(worse, data)
    assert found and all("charPrIDRef=99" in f for f in found)
    assert savecheck.refusals(data, good())
    assert savecheck.refusals(data)  # a document the library creates has no original: everything counts


def test_a_structural_problem_is_counted():
    data = patched(good(), "Contents/header.xml", r'<hh:styles itemCnt="\d+"', '<hh:styles itemCnt="99"')
    twice = patched(data, "Contents/header.xml", r'<hh:charProperties itemCnt="\d+"', '<hh:charProperties itemCnt="99"')
    assert savecheck.refusals(data, data) == []
    assert len(savecheck.refusals(twice, data)) == 1


def test_number_heading_without_a_numbering_is_only_a_warning():
    data = good()
    zero = patched(data, "Contents/header.xml", r'<hh:heading type="NONE" idRef="0"', '<hh:heading type="NUMBER" idRef="0"')
    assert errors(zero) == []
    assert any(i.severity == "warning" and "numbering idRef=0" in i.message for i in validate_hwpx(zero))
    other = patched(data, "Contents/header.xml", r'<hh:heading type="NONE" idRef="0"', '<hh:heading type="NUMBER" idRef="77"')
    assert any("numbering idRef=77" in e for e in errors(other))


def test_another_xml_part_in_the_spine_is_not_a_section(tmp_path):
    data = good()
    hpf = read_part(data, "Contents/content.hpf").decode()
    hpf = hpf.replace("</opf:manifest>",
                      '<opf:item id="bibliography" href="Custom/bibliography.xml" media-type="application/xml"/></opf:manifest>')
    hpf = hpf.replace("</opf:spine>", '<opf:itemref idref="bibliography" linear="yes"/></opf:spine>')
    data = rebuild_zip(data, replace={"Contents/content.hpf": hpf.encode()},
                       add={"Custom/bibliography.xml": b'<b:Sources xmlns:b="urn:example:bib"/>'})
    assert errors(data) == []
    assert HwpxPackage.open(data).section_names() == ["Contents/section0.xml"]
    saved = open_edit_save(tmp_path, data, type_text)
    assert read_part(saved, "Custom/bibliography.xml") == read_part(data, "Custom/bibliography.xml")


def test_a_master_page_need_not_be_in_the_spine():
    data = good()
    hpf = read_part(data, "Contents/content.hpf").decode().replace(
        "</opf:manifest>",
        '<opf:item id="masterpage0" href="Contents/masterpage0.xml" media-type="application/xml"/></opf:manifest>')
    master = (b'<hm:masterPage xmlns:hm="http://www.hancom.co.kr/hwpml/2011/master-page" '
              b'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" type="BOTH">'
              b'<hp:subList><hp:p paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"/></hp:p></hp:subList></hm:masterPage>')
    data = rebuild_zip(data, replace={"Contents/content.hpf": hpf.encode()}, add={"Contents/masterpage0.xml": master})
    data = patched(data, "Contents/section0.xml", r"</hp:secPr>", '<hp:masterPage idRef="masterpage0"/></hp:secPr>')
    assert errors(data) == []


def test_a_section_that_never_had_a_definition_can_be_saved(tmp_path):
    data = patched(good(), "Contents/section0.xml", r"(?s)<hp:secPr[ >].*?</hp:secPr>", "")
    assert errors(data)
    saved = open_edit_save(tmp_path, data, type_text)
    assert b"secPr" not in read_part(saved, "Contents/section0.xml")
    assert "검증용 더".encode() in read_part(saved, "Contents/section0.xml")


def test_taking_the_section_definition_out_is_still_refused(tmp_path):
    def drop(model):
        first = model["sections"][0]["paragraphs"][0]
        first["items"] = [it for it in first["items"] if it.get("kind") != "secd"]

    with pytest.raises(ApiError, match="구역 정의"):
        open_edit_save(tmp_path, good(), drop)


def test_a_negative_tab_stop_is_accepted():
    entry = {"autoLeft": False, "autoRight": False, "tabs": [{"pos": -1200, "type": "LEFT", "leader": "NONE"}]}
    assert new_tab_defs([entry], 0)[0][1]["tabs"][0]["pos"] == -1200


def test_inserting_styles_that_share_a_name_renames_the_second(tmp_path):
    # 한글 files may name a paragraph style and a character style alike
    source = good()
    source = patched(source, "Contents/header.xml", r"(?s)</hh:styles>",
                     '<hh:style id="23" type="PARA" name="겹침" engName="" paraPrIDRef="0" charPrIDRef="0" nextStyleIDRef="24" '
                     'langID="1042" lockForm="0"/><hh:style id="24" type="CHAR" name="겹침" engName="" paraPrIDRef="0" '
                     'charPrIDRef="0" nextStyleIDRef="0" langID="1042" lockForm="0"/></hh:styles>')
    source = patched(source, "Contents/header.xml", r'<hh:styles itemCnt="23"', '<hh:styles itemCnt="25"')
    source = patched(source, "Contents/section0.xml", r'styleIDRef="0"', 'styleIDRef="23"')
    (tmp_path / "source.hwpx").write_bytes(source)
    (tmp_path / "target.hwpx").write_bytes(good())
    session = Session()
    doc = session.open(str(tmp_path / "target.hwpx"))
    model = session.payload(doc)["model"]
    payload = session.insert_document(doc, {
        "path": str(tmp_path / "source.hwpx"), "options": {"char": True, "para": True, "style": True, "page": False},
        "at": {"cs": 0, "ps": 0, "st": 0}, "bookmarks": [],
        "defs": {k: model[k] for k in ("charShapes", "paraShapes", "tabDefs", "borderFills", "numberings", "bullets",
                                       "styles")}})
    names = [s["name"] for s in payload["defs"]["styles"]]
    assert "겹침" in names and "겹침 (2)" in names


@pytest.mark.parametrize("target", ["hwpx", "hwp"])
def test_styles_can_be_changed_although_the_file_has_a_dangling_next_style(tmp_path, target):
    def rename_and_add(model):
        styles = model["styles"]
        styles[0]["engName"] = "Body"
        styles.append(dict(styles[1], id=len(styles), name="새 스타일", next=0))

    source = tmp_path / "in.hwpx"
    source.write_bytes(dangling_style())
    session = Session()
    doc = session.open(str(source))
    model = doc.adapter.export()
    rename_and_add(model)
    session.save(doc, model, str(tmp_path / f"out.{target}"))
    saved = Session().open(str(tmp_path / f"out.{target}")).adapter.export()
    assert saved["styles"][-1]["name"] == "새 스타일"
    assert saved["styles"][0]["next"] == (124 if target == "hwpx" else 0)  # the HWP writer picks 바탕글
