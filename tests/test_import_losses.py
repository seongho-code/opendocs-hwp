"""What an import must not lose: ruby (덧말) from DOCX/ODT and objects an ODT anchors to the page."""

from __future__ import annotations

import io
import zipfile

from opendocs_hwp.app.server import load
from opendocs_hwp.export import docx as xdocx, odt as xodt
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from opendocs_hwp.importers import docx as idocx, odt as iodt

from office_lib import png

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ODF = " ".join(f'xmlns:{p}="urn:oasis:names:tc:opendocument:xmlns:{n}:1.0"' for p, n in (
    ("office", "office"), ("text", "text"), ("draw", "drawing"), ("svg", "svg-compatible"), ("table", "table"), ("style", "style")))
ODF += ' xmlns:xlink="http://www.w3.org/1999/xlink"'


def package(parts: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


def odt(body: str) -> bytes:
    content = f'<office:document-content {ODF}><office:body><office:text>{body}</office:text></office:body></office:document-content>'
    return package({"mimetype": "application/vnd.oasis.opendocument.text", "content.xml": content, "Pictures/a.png": png()})


def items(data: bytes) -> list[dict]:
    assert [str(i) for i in validate_hwpx(data) if i.severity == "error"] == []
    assert [str(i) for i in validate_hwp(hwpx_to_hwp(data)) if i.severity == "error"] == []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                yield it
                for lst in it.get("lists", ()):
                    yield from visit(lst["paragraphs"])

    return [it for sec in load(data).export()["sections"] for it in visit(sec["paragraphs"])]


def test_docx_ruby_becomes_dutmal_and_comes_back_as_text():
    ruby = ('<w:r><w:ruby><w:rubyPr/><w:rt><w:r><w:t>한자</w:t></w:r></w:rt>'
            '<w:rubyBase><w:r><w:t>漢字</w:t></w:r></w:rubyBase></w:ruby></w:r>')
    doc = f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>앞</w:t></w:r>{ruby}</w:p></w:body></w:document>'
    data = idocx.import_(package({"word/document.xml": doc, "[Content_Types].xml": "<Types/>"}))
    found = [it["dutmal"] for it in items(data) if it.get("kind") == "dutmal"]
    assert [(d["main"], d["sub"]) for d in found] == [("漢字", "한자")]
    for export in (xdocx, xodt):
        out, warnings = export.export_ex(data)
        assert any("덧말" in w for w in warnings)
        back = (idocx if export is xdocx else iodt).import_(out)
        assert "앞漢字" in "".join(i.get("t", "") for i in items(back))


def test_odt_ruby_keeps_the_base_text():
    body = '<text:p><text:ruby><text:ruby-base>漢字</text:ruby-base><text:ruby-text>한자</text:ruby-text></text:ruby></text:p>'
    found = [it for it in items(iodt.import_(odt(body))) if it.get("kind") == "dutmal"]
    assert found and found[0]["dutmal"]["main"] == "漢字"


def test_odt_objects_anchored_to_the_page_are_kept():
    picture = ('<draw:frame text:anchor-type="page" text:anchor-page-number="1" svg:width="2cm" svg:height="1cm">'
               '<draw:image xlink:href="Pictures/a.png"/></draw:frame>')
    box = ('<draw:frame text:anchor-type="page" svg:width="5cm" svg:height="2cm">'
           '<draw:text-box><text:p>boxed words</text:p></draw:text-box></draw:frame>')
    for body in (picture + box + "<text:p>after</text:p>", "<text:p>after</text:p>" + picture + box):
        data, warnings = iodt.import_ex(odt(body))
        got = items(data)
        assert any(i.get("kind") == "picture" for i in got)
        assert "boxed words" in "".join(i.get("t", "") for i in got)
        assert any("쪽에 고정" in w for w in warnings)
    _data, warnings = iodt.import_ex(odt('<draw:custom-shape><text:p>x</text:p></draw:custom-shape><text:p/>'))
    assert any("도형/개체 1개" in w for w in warnings)


# -- comments and first page headers (issue #2) ----------------------------------------------------------------


def docx(body: str, parts: dict | None = None, settings: str = "") -> bytes:
    """A DOCX with ``body``; ``parts`` are word/*.xml by name (header/footer ids are their names)."""
    ns = (f'xmlns:w="{W}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
          'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
          'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"')
    base = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    files = {"[Content_Types].xml": "<Types/>", "word/document.xml": f"<w:document {ns}><w:body>{body}</w:body></w:document>",
             "word/media/a.png": png()}
    rels = [f'<Relationship Id="pic" Type="{base}image" Target="media/a.png"/>']
    for name, xml in (parts or {}).items():
        kind = "header" if name.startswith("h") else "footer" if name.startswith("f") and name != "footnotes" else name
        root = {"header": "hdr", "footer": "ftr"}.get(kind, name)
        files[f"word/{name}.xml"] = xml if xml.startswith("<!") or xml.startswith("junk") else f"<w:{root} {ns}>{xml}</w:{root}>"
        rels.append(f'<Relationship Id="{name}" Type="{base}{kind}" Target="{name}.xml"/>')
        if kind in ("header", "footer"):
            own = rels[0].replace('Id="pic"', 'Id="own"')  # a header names its pictures itself
            files[f"word/_rels/{name}.xml.rels"] = (f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                                   f'relationships">{own}</Relationships>')
    if settings:
        files["word/settings.xml"] = f"<w:settings {ns}>{settings}</w:settings>"
    files["word/_rels/document.xml.rels"] = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                             f'relationships">{"".join(rels)}</Relationships>')
    return package(files)


def run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def para(*inner: str) -> str:
    return f"<w:p>{''.join(inner)}</w:p>"


def start(i) -> str:
    return f'<w:commentRangeStart w:id="{i}"/>'


def end(i) -> str:
    return f'<w:commentRangeEnd w:id="{i}"/>' + ref(i)


def ref(i) -> str:
    return f'<w:r><w:commentReference w:id="{i}"/></w:r>'


def comment(i, text, author="김철수", date="2026-03-01T10:20:00Z", pid="") -> str:
    lines = text.split("\n")
    body = "".join(f'<w:p w14:paraId="{pid if k == len(lines) - 1 else ""}">{run(t)}</w:p>' for k, t in enumerate(lines))
    return f'<w:comment w:id="{i}" w:author="{author}" w:date="{date}">{body}</w:comment>'


def paragraphs_of(data: bytes) -> list:
    items(data)  # both formats validate
    return load(data).export()["sections"]


def text_of(data: bytes) -> str:
    """Body text with ⟨n:author⟩ … ⟨/n⟩ where memos begin and end; paragraphs end with ¶, cells are in [ ]."""
    names: dict = {}
    out: list = []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if "t" in it:
                    out.append(it["t"])
                elif it.get("kind") == "fieldBegin" and it.get("fieldType") == "MEMO":
                    names[it.get("key") or len(names)] = n = len(names) + 1
                    out.append(f"⟨{n}:{it['author']}⟩")
                elif it.get("kind") == "fieldEnd":
                    out.append("⟨/⟩")
                elif it.get("kind") == "table":
                    for lst in it["lists"]:
                        out.append("[")
                        visit(lst["paragraphs"])
                        out.append("]")
            out.append("¶")

    for sec in paragraphs_of(data):
        visit(sec["paragraphs"])
    return "".join(out)


def memos(data: bytes, found: list | None = None) -> list:
    return [(i["author"], i["date"], ["".join(x.get("t", "") for x in p["items"]) for p in i["lists"][0]["paragraphs"]])
            for i in (items(data) if found is None else found) if i.get("kind") == "fieldBegin" and i.get("fieldType") == "MEMO"]


def hwp_items(data: bytes) -> list:
    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                yield it
                for lst in it.get("lists", ()):
                    yield from visit(lst["paragraphs"])

    return [it for sec in load(data).export()["sections"] for it in visit(sec["paragraphs"])]


def hwp_memos(data: bytes) -> list:
    return memos(data, hwp_items(data))


def test_docx_comments_become_memos_in_both_formats():
    body = (para(start(0), run("첫 문단")) + para(run("둘째"), end(0), run(" 뒤")) + para(run("점"), ref(1))
            + f"<w:tbl><w:tblGrid><w:gridCol w:w='4000'/></w:tblGrid><w:tr><w:tc>{para(start(2), run('칸'), end(2))}</w:tc></w:tr></w:tbl>"
            + para(run("끝")))
    comments = (comment(0, "여러 문단\n둘째 줄", author=" Kim/Dev;x ") + comment(1, "범위 없음", date="bad")
                + comment(2, "칸 메모"))
    data, warnings = idocx.import_ex(docx(body, {"comments": comments}))
    assert memos(data) == [("Kim-Dev-x", "2026-03-01 10:20", ["여러 문단", "둘째 줄"]), ("김철수", "", ["범위 없음"]),
                           ("김철수", "2026-03-01 10:20", ["칸 메모"])]
    assert text_of(data) == "⟨1:Kim-Dev-x⟩첫 문단¶둘째⟨/⟩ 뒤¶점⟨2:김철수⟩⟨/⟩¶[⟨3:김철수⟩칸⟨/⟩¶]¶끝¶"
    assert warnings == []
    hwp = hwpx_to_hwp(data)  # and read back from HWP 5.0
    assert [(m[0], m[2]) for m in hwp_memos(hwp)] == [(m[0], m[2]) for m in memos(data)]


def test_docx_comment_replies_join_the_memo():
    body = para(start(0), start(1), run("글"), end(0), end(1))
    comments = comment(1, "답글", author="나", pid="B") + comment(0, "원글", author="너", pid="A")
    extended = ('<w15:commentEx w15:paraId="A" w15:done="1"/><w15:commentEx w15:paraId="B" w15:paraIdParent="A"/>')
    parts = {"comments": comments, "commentsExtended": extended}
    data, warnings = idocx.import_ex(docx(body, parts))
    assert memos(data) == [("너", "2026-03-01 10:20", ["원글", "[답글] 나 (2026-03-01 10:20): 답글"])]
    assert any("해결됨" in w for w in warnings)
    # replies that answer each other do not loop
    loop = '<w15:commentEx w15:paraId="A" w15:paraIdParent="B"/><w15:commentEx w15:paraId="B" w15:paraIdParent="A"/>'
    assert memos(idocx.import_(docx(body, {"comments": comments, "commentsExtended": loop})))


def test_docx_comment_ranges_that_do_not_fit_are_cut():
    cell = f"<w:tbl><w:tblGrid><w:gridCol w:w='4000'/></w:tblGrid><w:tr><w:tc>{para(run('칸'), end(0))}</w:tc></w:tr></w:tbl>"
    link = f'<w:hyperlink w:anchor="x">{run("링")}{start(3)}{run("크")}</w:hyperlink>{run("다")}{end(3)}'
    body = (para(run("가"), start(0), run("나")) + cell + para(start(1), run("A"), start(2), run("B"), end(1), run("C"), end(2))
            + para(link) + f"{start(4)}{para(run('라'))}<w:commentRangeEnd w:id='4'/>")
    comments = "".join(comment(i, f"m{i}", author=f"a{i}") for i in range(5))
    data, warnings = idocx.import_ex(docx(body, {"comments": comments}))
    assert text_of(data) == ("가⟨1:a0⟩나⟨/⟩¶[칸¶]¶⟨2:a1⟩A⟨3:a2⟩B⟨/⟩⟨/⟩C¶⟨4:a3⟩링크⟨/⟩다⟨/⟩¶⟨5:a4⟩라⟨/⟩¶")
    assert any("범위를 줄였습니다" in w and "2개" in w for w in warnings)


def test_docx_comments_where_no_memo_fits_become_text_and_bad_input_is_survived():
    notes = f'<w:footnote w:id="1">{para(start(0), run("각주"), end(0))}</w:footnote>'
    body = para(run("본문"), '<w:r><w:footnoteReference w:id="1"/></w:r>', ref(99), '<w:commentRangeEnd w:id="7"/>')
    data, warnings = idocx.import_ex(docx(body, {"footnotes": notes, "comments": comment(0, "주의") + comment(5, "갈 곳 없음")}))
    assert "각주 [메모(김철수): 주의]" in "".join(i.get("t", "") for i in items(data)) and memos(data) == []
    assert any("[메모: …]" in w for w in warnings) and any("자리를 찾지 못한 메모 1개" in w for w in warnings)
    for broken in ("junk <", '<!DOCTYPE x [<!ENTITY a "b">]><x/>'):
        data, warnings = idocx.import_ex(docx(para(start(0), run("글"), end(0)), {"comments": broken}))
        assert memos(data) == [] and any("손상" in w for w in warnings)
    data, warnings = idocx.import_ex(docx(para(start(0), run("글"), end(0))))  # no comments.xml at all
    assert text_of(data) == "글¶"
    many = "".join(comment(i, "x" * 30) for i in range(5100))
    data, warnings = idocx.import_ex(docx(para(*(ref(i) for i in range(5100))), {"comments": many}))
    assert any("5000개까지만" in w for w in warnings)


def test_memos_survive_the_way_out_to_word_and_odf_and_back():
    body = para(run("앞 "), start(0), run("대상"), end(0)) + para(run("점"), ref(1))
    data = idocx.import_(docx(body, {"comments": comment(0, "하나\n둘", date="2026-03-01T10:20:30Z") + comment(1, "점 메모")}))
    for export, back in ((xdocx, idocx), (xodt, iodt)):
        out, _ = export.export_ex(data)
        again = back.import_(out)
        assert memos(again) == memos(data) and text_of(again) == text_of(data)


def sect(refs: str, title: bool = True) -> str:
    return (f'<w:sectPr>{refs}<w:pgSz w:w="8000" w:h="6000"/><w:pgMar w:top="1700" w:bottom="1400" w:left="1000" '
            f'w:right="1000" w:header="500" w:footer="500"/>{"<w:titlePg/>" if title else ""}</w:sectPr>')


def hf(kind: str, typ: str, name: str) -> str:
    return f'<w:{kind}Reference w:type="{typ}" r:id="{name}"/>'


def sections_of(data: bytes) -> list:
    """Per section: (first header/footer hidden, text of the boxes on its first page, header and footer text)."""
    import xml.etree.ElementTree as ET

    hp = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
    z = zipfile.ZipFile(io.BytesIO(data))
    out = []
    for name in sorted(n for n in z.namelist() if n.startswith("Contents/section")):
        root = ET.fromstring(z.read(name))
        vis = next(root.iter(hp + "visibility"))
        said = lambda el: "".join("".join(t.itertext()) for t in el.iter(hp + "t"))  # noqa: E731
        out.append((vis.get("hideFirstHeader") + vis.get("hideFirstFooter"), [said(r) for r in root.iter(hp + "rect")],
                    [said(h) for tag in ("header", "footer") for h in root.iter(hp + tag)]))
    return out


def test_docx_first_page_header_and_footer():
    parts = {"h1": para(run("보통 머리말")), "h2": para(run("첫 쪽 머리말")),
             "f2": para(run("첫 쪽 "), '<w:fldSimple w:instr=" PAGE "><w:r><w:t>1</w:t></w:r></w:fldSimple>')}
    refs = hf("header", "default", "h1") + hf("header", "first", "h2") + hf("footer", "first", "f2")
    body = (para(f"<w:pPr>{sect(refs)}</w:pPr>", run("하나"))
            + para(f"<w:pPr>{sect('')}</w:pPr>", run("둘: 물려받음"))
            + para(run("셋")) + sect(hf("header", "first", "h1"), title=False))
    data, warnings = idocx.import_ex(docx(body, parts))
    got = sections_of(data)
    assert [g[0] for g in got] == ["11", "11", "00"]
    assert got[0][1] == got[1][1] == ["첫 쪽 머리말", "첫 쪽 "] and got[2][1] == []
    assert [g[2] for g in got] == [["보통 머리말"]] * 3
    assert any("첫 쪽 머리말은" in w for w in warnings) and any("첫 쪽 꼬리말은" in w for w in warnings)
    found = items(data)
    assert any(i.get("kind") == "autoNum" for i in found) and sum(i.get("kind") == "shape" for i in found) == 4
    assert sum(i.get("kind") == "shape" for i in hwp_items(hwpx_to_hwp(data))) == 4
    # titlePg without a first page header anywhere: nothing on the first page, and nothing to say
    data, warnings = idocx.import_ex(docx(para(run("x")) + sect(hf("header", "default", "h1")), parts))
    assert sections_of(data) == [("11", [], ["보통 머리말"])] and warnings == []
    # without titlePg Word ignores the first page header
    data, warnings = idocx.import_ex(docx(para(run("x")) + sect(hf("header", "first", "h2"), title=False), parts))
    assert sections_of(data) == [("00", [], [])] and warnings == []


def test_docx_first_page_header_with_pictures_a_table_and_a_comment():
    inline = ('<w:r><w:drawing><wp:inline><wp:extent cx="1440000" cy="900000"/><a:blip r:embed="own"/></wp:inline>'
              "</w:drawing></w:r>")
    floating = ('<w:r><w:drawing><wp:anchor behindDoc="1"><wp:positionH relativeFrom="page"><wp:posOffset>36000</wp:posOffset>'
                '</wp:positionH><wp:positionV relativeFrom="paragraph"><wp:posOffset>36000</wp:posOffset></wp:positionV>'
                '<wp:extent cx="360000" cy="180000"/><a:blip r:embed="own"/></wp:anchor></w:drawing></w:r>')
    table = f"<w:tbl><w:tblGrid><w:gridCol w:w='3000'/></w:tblGrid><w:tr><w:tc>{para(run('표 칸'))}</w:tc></w:tr></w:tbl>"
    parts = {"h2": para(inline, floating, start(0), run("머리"), end(0)) + table, "comments": comment(0, "머리 메모")}
    data, warnings = idocx.import_ex(docx(para(run("본문")) + sect(hf("header", "first", "h2")), parts))
    assert [i.get("kind") for i in items(data)].count("picture") == 2 and memos(data) == []
    assert "머리 [메모(김철수): 머리 메모]" in sections_of(data)[0][1][0]
    assert any("보다 커서" in w for w in warnings) and any("[메모: …]" in w for w in warnings)
    assert [i.get("kind") for i in hwp_items(hwpx_to_hwp(data))].count("picture") == 2


def test_odt_comments_and_first_page_header():
    note = ('<office:annotation office:name="{0}" {1}><dc:creator>{2}</dc:creator><dc:date>2026-03-01T10:20:00</dc:date>'
            '<text:p>{3}<text:s/>끝<text:line-break/>둘</text:p></office:annotation>')
    body = ('<text:p>' + note.format("r", 'loext:parent-name="a"', "나", "답") + note.format("a", "", "너", "원")
            + '<text:span>대상</text:span></text:p><text:p>더<office:annotation-end office:name="a"/>'
            '<office:annotation-end office:name="r"/> 뒤<office:annotation><text:p>점</text:p></office:annotation></text:p>')
    master = ('<office:master-styles><style:master-page style:name="Standard"><style:header><text:p>보통</text:p></style:header>'
              '<style:header-first><text:p>처음</text:p></style:header-first><style:footer><text:p>발</text:p></style:footer>'
              '</style:master-page></office:master-styles>')
    ns = ODF + ' xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:loext="urn:x-loext"'
    data = iodt.import_(package({
        "mimetype": "application/vnd.oasis.opendocument.text",
        "content.xml": f"<office:document-content {ns}><office:body><office:text>{body}</office:text></office:body></office:document-content>",
        "styles.xml": f"<office:document-styles {ns}>{master}</office:document-styles>"}))
    assert memos(data) == [("너", "2026-03-01 10:20", ["원 끝", "둘", "[답글] 나 (2026-03-01 10:20): 답 끝", "둘"]),
                           ("", "", ["점"])]
    assert sections_of(data) == [("11", ["처음", "발"], ["보통", "발"])]
