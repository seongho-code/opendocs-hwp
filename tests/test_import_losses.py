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
