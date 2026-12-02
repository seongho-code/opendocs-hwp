import pytest

from opendocs_hwp import HwpxDocument, PageSetup, units, validate_hwpx
from opendocs_hwp.hwpx import namespaces as ns

from helpers import HH, HP, parse_part, read_part


def section(data: bytes, index: int = 0):
    return parse_part(data, f"Contents/section{index}.xml")


def header(data: bytes):
    return parse_part(data, "Contents/header.xml")


def test_blank_document_matches_hancom_defaults():
    doc = HwpxDocument()
    data = doc.to_bytes()
    h = header(data)
    counts = {el.tag.split("}")[1]: el.get("itemCnt") for el in h.find(HH + "refList")}
    assert counts == {
        "fontfaces": "7",
        "borderFills": "2",
        "charProperties": "7",
        "tabProperties": "3",
        "numberings": "1",
        "paraProperties": "20",
        "styles": "23",
    }
    sec = section(data)
    paragraphs = sec.findall(HP + "p")
    assert len(paragraphs) == 1
    assert paragraphs[0].find(f"{HP}run/{HP}secPr") is not None
    assert validate_hwpx(data) == []


def test_style_lookup_by_korean_and_english_name():
    doc = HwpxDocument()
    assert doc.header.find_style("본문") == doc.header.find_style("Body") == 1
    assert doc.header.find_style("개요 1") == 2
    assert doc.header.find_style("개요 10") == 11
    with pytest.raises(KeyError):
        doc.header.find_style("없는 스타일")
    with pytest.raises(ValueError):
        doc.add_paragraph("x", style="쪽 번호")  # a character style


def test_text_runs_and_secpr_placement():
    doc = HwpxDocument()
    p = doc.add_paragraph("가나다 ")
    p.add_run("굵게", bold=True)
    doc.add_paragraph("둘째 문단", style="본문")
    data = doc.to_bytes()
    paras = section(data).findall(HP + "p")
    assert len(paras) == 2
    first_runs = paras[0].findall(HP + "run")
    # run 0: secPr + colPr only; then the two text runs
    assert first_runs[0].find(HP + "secPr") is not None
    assert first_runs[0].find(f"{HP}ctrl/{HP}colPr") is not None
    assert first_runs[0].find(HP + "t") is None
    assert [r.find(HP + "t").text for r in first_runs[1:]] == ["가나다 ", "굵게"]
    assert paras[1].get("styleIDRef") == "1"
    assert paras[1].findall(HP + "run")[0].find(HP + "secPr") is None
    # No cached layout is written; 한글 recomputes it.
    assert b"linesegarray" not in read_part(data, "Contents/section0.xml")


def test_identical_formatting_is_deduplicated():
    doc = HwpxDocument()
    before = len(doc.header.char_prs)
    p = doc.add_paragraph()
    a = p.add_run("a", bold=True, size=12)
    b = p.add_run("b", bold=True, size=12)
    c = p.add_run("c", bold=True, size=13)
    assert a.char_pr_id == b.char_pr_id != c.char_pr_id
    assert len(doc.header.char_prs) == before + 2
    h = header(doc.to_bytes())
    bold = h.find(f"{HH}refList/{HH}charProperties/{HH}charPr[@id='{a.char_pr_id}']")
    assert bold.get("height") == "1200"
    assert bold.find(HH + "bold") is not None
    # bold must come after offset and before underline (schema/Hancom order)
    tags = [child.tag.split("}")[1] for child in bold]
    assert tags.index("offset") < tags.index("bold") < tags.index("underline")


def test_font_is_registered_for_every_language():
    doc = HwpxDocument()
    run = doc.add_paragraph().add_run("x", font="맑은 고딕")
    h = header(doc.to_bytes())
    for face in h.iter(HH + "fontface"):
        assert face.get("fontCnt") == "3"
        assert face.findall(HH + "font")[2].get("face") == "맑은 고딕"
    char_pr = h.find(f"{HH}refList/{HH}charProperties/{HH}charPr[@id='{run.char_pr_id}']")
    assert set(char_pr.find(HH + "fontRef").attrib.values()) == {"2"}


def test_tabs_and_line_breaks_inside_text():
    doc = HwpxDocument()
    doc.add_paragraph("a\tb\nc\r\nd")
    xml = read_part(doc.to_bytes(), "Contents/section0.xml").decode()
    # Tab width is layout output; 한글 recomputes it, so we write a bare <hp:tab/>.
    assert '<hp:t>a<hp:tab/>b<hp:lineBreak/>c<hp:lineBreak/>d</hp:t>' in xml
    assert doc.add_paragraph("x\ty").text == "x\ty"


def test_special_characters_round_trip():
    text = "<태그> & \"q\" '작' © ① 漢字 😀"
    doc = HwpxDocument()
    doc.add_paragraph(text + "\x01")  # control char is dropped
    data = doc.to_bytes()
    texts = [t.text for t in section(data).iter(HP + "t") if t.text]
    assert texts == [text]


def test_paragraph_formatting():
    doc = HwpxDocument()
    p = doc.add_paragraph(
        "문단", align="center", line_spacing=200, indent=units.pt(10), margin_left=units.pt(20),
        space_before=units.pt(5), keep_with_next=True,
    )
    data = doc.to_bytes()
    para = section(data).find(HP + "p")
    pid = para.get("paraPrIDRef")
    pp = header(data).find(f"{HH}refList/{HH}paraProperties/{HH}paraPr[@id='{pid}']")
    assert pp.find(HH + "align").get("horizontal") == "CENTER"
    assert pp.find(HH + "breakSetting").get("keepWithNext") == "1"
    case, default = pp.find(HP + "switch")
    assert case.get(f"{{{ns.HP}}}required-namespace") == ns.HWPUNITCHAR

    def margins(branch):
        return {m.tag.split("}")[1]: int(m.get("value")) for m in branch.find(HH + "margin")}

    assert margins(case) == {"intent": 1000, "left": 2000, "right": 0, "prev": 500, "next": 0}
    # The fallback branch carries doubled values, exactly like Hancom.
    assert margins(default) == {"intent": 2000, "left": 4000, "right": 0, "prev": 1000, "next": 0}
    assert case.find(HH + "lineSpacing").get("value") == "200"
    assert p.text == "문단"


def test_page_break_and_page_setup():
    doc = HwpxDocument(PageSetup(landscape=True, margin_left=units.mm(10)))
    doc.add_paragraph("1쪽")
    doc.add_paragraph("2쪽", page_break=True)
    data = doc.to_bytes()
    paras = section(data).findall(HP + "p")
    assert paras[1].get("pageBreak") == "1"
    page_pr = section(data).find(f".//{HP}pagePr")
    assert page_pr.get("landscape") == "NARROWLY"
    assert page_pr.get("width") == "59528" and page_pr.get("height") == "84188"
    assert page_pr.find(HP + "margin").get("left") == str(units.mm(10))


def test_empty_paragraph_gets_one_run():
    doc = HwpxDocument()
    doc.add_paragraph("첫")
    doc.add_paragraph("")
    paras = section(doc.to_bytes()).findall(HP + "p")
    runs = paras[1].findall(HP + "run")
    assert len(runs) == 1 and len(list(runs[0])) == 0


@pytest.mark.parametrize(
    "kwargs, error",
    [
        ({"color": "red"}, ValueError),
        ({"align": "middle"}, ValueError),
        ({"size": 0}, ValueError),
        ({"blod": True}, TypeError),
    ],
)
def test_invalid_options_are_rejected(kwargs, error):
    with pytest.raises(error):
        HwpxDocument().add_paragraph("x", **kwargs)


def test_save_to_path_and_file(tmp_path):
    doc = HwpxDocument()
    doc.add_paragraph("저장")
    path = tmp_path / "a.hwpx"
    doc.save(path)
    with open(tmp_path / "b.hwpx", "wb") as fh:
        doc.save(fh)
    assert validate_hwpx(path) == []
    assert validate_hwpx(tmp_path / "b.hwpx") == []
