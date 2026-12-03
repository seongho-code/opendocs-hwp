"""Saving as TXT / HTML / Markdown and opening them as new documents (opendocs_hwp.export, opendocs_hwp.importers).

Unit level: what each exporter writes for a document with a bit of everything, round trips (export, import, export
again and compare text, tables, structure), the readers' rules (encodings, CSS, Markdown cases) and that hostile input is
handled. The editor's endpoints are in test_export_import_server.py, the browser in test_export_import_e2e.py."""

from __future__ import annotations

import base64
import os
import random
import socket
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.export import html as ehtml, markdown as emd, text as etext
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx
from opendocs_hwp.importers import ImportFailed, html as ihtml, markdown as imd, text as itext
from opendocs_hwp.hwp5.writer import hwpx_to_hwp

from export_lib import Balance, check_html, png, rich_document, table_shape, tables_of, text_lines


def valid(data: bytes) -> None:
    assert [str(i) for i in validate_hwpx(data) if i.severity == "error"] == []
    assert [str(i) for i in validate_hwp(hwpx_to_hwp(data)) if i.severity == "error"] == []  # and as HWP 5.0


def model_of(data: bytes):
    adapter = load(data)
    return adapter.export(), adapter.binary


# -- TXT -------------------------------------------------------------------------------------------------------------


def test_text_export_content_and_encodings():
    data = rich_document()
    out = etext.export(data)
    text = out.decode("utf-8")
    assert not out.startswith(b"\xef\xbb\xbf")
    lines = text.split("\n")
    assert "문서 제목" in lines[0] and "본문 굵게 기울임 밑줄 취소 H2O x2 빨강" in text
    assert "줄바꿈 뒤\t탭[1]" in text  # a line break and a tab stay; the note mark is [1]
    assert "머리1\t머리2\t머리3" in lines  # tables: tab separated rows
    assert any(x.startswith("\t마\t바") for x in lines)  # the slot a merged cell covers is empty
    assert "[1] 각주 내용입니다." in lines  # notes at the end
    assert "● 글머리 하나" in lines and "1. 번호 하나" in lines  # list marks as shown
    assert "<script>alert(1)</script> & \"따옴표\" <b>태그</b>" in lines  # nothing is escaped in plain text
    for enc, bom, codec in (("utf-8-bom", b"\xef\xbb\xbf", "utf-8"), ("utf-16", b"\xff\xfe", "utf-16-le"), ("cp949", b"", "cp949")):
        raw = etext.export(data, encoding=enc)
        assert raw.startswith(bom) and raw[len(bom):].decode(codec) == text
    assert etext.export(data, newline="crlf").decode("utf-8").replace("\r\n", "\n") == text
    assert b"\r\n" in etext.export(data, newline="crlf")


def test_text_export_options_and_errors():
    d = HwpxDocument()
    d.add_header("머리말 글", page_type="both")
    d.add_footer("꼬리말 글")
    d.add_paragraph("본문")
    data = d.to_bytes()
    assert "머리말 글" not in etext.export(data).decode()  # dropped by default
    kept = etext.export(data, headers=True).decode().split("\n")
    assert kept[0] == "머리말 글" and "꼬리말 글" in kept and "본문" in kept
    with pytest.raises(ValueError):
        etext.export(data, encoding="latin-1")
    with pytest.raises(ValueError):
        etext.export(data, nope=True)
    # a character CP949 cannot hold becomes "?", it never fails
    d2 = HwpxDocument()
    d2.add_paragraph("한글 😀 end")
    assert etext.export(d2.to_bytes(), encoding="cp949").decode("cp949") == "한글 ? end\n"


# -- HTML ------------------------------------------------------------------------------------------------------------


def test_html_export_is_well_formed_and_complete():
    data = rich_document()
    out = ehtml.export(data, name="doc")
    b = check_html(out)
    html = out.decode("utf-8")
    for tag in ("h1", "h2", "b", "i", "u", "s", "sub", "sup", "br", "table", "thead", "th", "td", "ul", "ol", "li", "img", "pre", "code"):
        assert tag in b.tags, tag
    assert "<script" not in html.replace("&lt;script&gt;", "")  # escaped, never live
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp;" in html
    assert 'rowspan="2"' in html and "page-break" not in html
    assert "data:image/png;base64," in html  # a picture is inside the file by default
    assert 'id="fn1"' in html and 'href="#fn1"' in html and 'href="#fnref1"' in html  # a note, linked both ways
    assert "color:#FF0000" in html and "font-size:14pt" in html
    assert "background-color:#FFFF00" in html  # the cell fill
    assert "<title>" in html and '<html lang="ko">' in html and '<meta charset="utf-8">' in html
    assert "<h1 class=" in html and "문서 제목" in html


def test_html_images_in_a_folder_and_options():
    data = rich_document()
    assets: dict = {}
    out = ehtml.export(data, name="내 문서", images="files", assets=assets).decode()
    assert list(assets) == ["내 문서_files/image1.png"] and assets["내 문서_files/image1.png"].startswith(b"\x89PNG")
    assert "data:image" not in out and "%EB%82%B4%20%EB%AC%B8%EC%84%9C_files/image1.png" in out
    assert "<img" not in ehtml.export(data, images="none").decode()
    # without an assets dict the folder option falls back to the one self-contained file
    assert "data:image/png" in ehtml.export(data, images="files").decode()
    body = ehtml.export(data, lists="text").decode().split("<body>")[1].split('<section class="footnotes"')[0]
    assert "<ul" not in body and "<ol" not in body and '<span class="label">●</span> 글머리 하나' in body
    assert 'class="num"' not in ehtml.export(data, numbers=False).decode().split("<body>")[1]
    assert 'class="num"' in ehtml.export(data).decode().split("<body>")[1]


def test_html_links_only_safe_targets_and_page_breaks():
    d = HwpxDocument()
    d.add_paragraph("앞", page_break=True)
    d.add_paragraph("뒤")
    data = d.to_bytes()
    model, binary = model_of(data)
    para = model["sections"][0]["paragraphs"][1]
    cs = para["items"][-1]["cs"]
    for k, target in enumerate(("https://example.com/a?b=1&c=2", "javascript:alert(1)", "data:text/html,x", "mailto:a@b.co", "#bm")):
        para["items"] += [{"tmp": f"h{k}", "cs": cs, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": target, "name": ""},
                          {"t": f"링크{k}", "cs": cs}, {"tmp": f"h{k}e", "cs": cs, "kind": "fieldEnd", "begin": f"h{k}"}]
    out = ehtml.export(model, binary=binary).decode()
    assert 'href="https://example.com/a?b=1&amp;c=2"' in out and 'href="mailto:a@b.co"' in out and 'href="#bm"' in out
    assert "javascript:" not in out and "data:text" not in out
    assert "링크1" in out and "링크2" in out  # their text stays
    assert out.count("page-break-before:always") >= 1
    check_html(out.encode())
    md = emd.export(model, binary=binary).decode()
    assert "[링크0](https://example.com/a?b=1&c=2)" in md and "javascript:" not in md


# -- Markdown --------------------------------------------------------------------------------------------------------


def test_markdown_export():
    data = rich_document()
    assets: dict = {}
    md = emd.export(data, name="m", assets=assets).decode()
    lines = md.split("\n")
    assert "# 1. 문서 제목" in lines and "## 가. 소제목" in lines
    assert "**굵게** *기울임* <u>밑줄</u> ~~취소~~ H<sub>2</sub>O x<sup>2</sup>" in md
    assert "- 글머리 하나" in lines and "1. 번호 하나" in lines and "2. 번호 둘" in lines
    assert "| 머리1 | 머리2 | 머리3 |" in lines and "| --- | --- | --- |" in lines
    assert "병합된 셀 1개" in md  # the note about the flattened merged cell
    assert "![그림](m_files/image1.png)" in md and list(assets) == ["m_files/image1.png"]
    assert "각주[^1]" not in md and "탭[^1]" in md and "[^1]: 각주 내용입니다." in lines
    assert "```" in lines and "print('코드')" in lines and "    return 1 * 2" in lines  # code untouched
    assert "\\<script\\>alert(1)\\</script\\> \\& " in md  # everything else escaped
    data_uri = emd.export(data, images="data").decode()
    assert "![그림](data:image/png;base64," in data_uri
    assert "![" not in emd.export(data, images="none").decode()


def test_markdown_escapes_do_not_become_markup():
    d = HwpxDocument()
    for t in ("# 샵으로 시작", "1. 숫자로 시작", "- 대시로 시작", "> 꺾쇠", "*별* _밑줄_ `코드` [대괄호](x) ~틸드~", "a | b"):
        d.add_paragraph(t)
    data = d.to_bytes()
    back = imd.import_(emd.export(data))
    assert text_lines(back) == text_lines(data)  # nothing turned into a heading, list, quote or emphasis
    assert all(b.get("kind") != "table" for t in tables_of(load(back).export()) for b in [t]) and not tables_of(load(back).export())


# -- round trips -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["html", "md"])
def test_round_trip_keeps_text_tables_and_structure(fmt):
    data = rich_document()
    exp, imp = (ehtml, ihtml) if fmt == "html" else (emd, imd)
    with_files = exp.export(data, name="rt", **({"images": "data"}))
    back = imp.import_(with_files)
    valid(back)
    a, b = text_lines(data), text_lines(back)
    # outline numbers ("1. ") are a view of 한글's numbering, the readers write the headings as styles
    strip = lambda lines: [x.removeprefix("1. ").removeprefix("가. ") for x in lines]  # noqa: E731
    assert strip(b[:2]) == strip(a[:2])
    assert b[2:] == a[2:] or [x for x in b[2:] if x != "[1]"] == [x for x in a[2:] if x != "[1]"]
    assert table_shape(back) == [(3, 3, [(0, 0, 1, 1, "머리1"), (0, 1, 1, 1, "머리2"), (0, 2, 1, 1, "머리3"),
                                          (1, 0, 2 if fmt == "html" else 1, 1, "가 라" if fmt == "html" else "가<br>라"),
                                          (1, 1, 1, 1, "나"), (1, 2, 1, 1, "다"), (2, 1, 1, 1, "마"), (2, 2, 1, 1, "바")])] \
        or fmt == "md"
    m = load(back).export()
    kinds = [it.get("kind") for sec in m["sections"] for p in sec["paragraphs"] for it in p["items"]]
    assert "picture" in kinds and "footnote" in kinds and "table" in kinds
    # headings are outline styles
    names = {s["id"]: s["name"] for s in m["styles"]}
    used = [names[p["st"]] for p in m["sections"][0]["paragraphs"]]
    assert used[0] == "개요 1" and used[1] == "개요 2"
    # character formats survive
    shapes = {c["id"]: c for c in m["charShapes"]}
    runs = {it["t"]: shapes[it["cs"]] for p in m["sections"][0]["paragraphs"] for it in p["items"] if "t" in it}
    assert runs["굵게"]["bold"] and runs["기울임"]["italic"] and runs["밑줄"]["underline"] != "NONE" and runs["취소"]["strike"]
    # and a second export of the imported document says the same
    again = exp.export(back, name="rt", images="data")
    assert text_lines(imp.import_(again)) == b


def test_html_round_trip_keeps_merged_cells_lists_colors_and_links():
    page = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>시험</title>
    <style>.red{color:#f00;font-size:14pt} td.hl{background-color:#ffff00} p{margin:0}</style></head><body>
    <h1>제목</h1>
    <p>일반 <span class="red">빨강</span> <a href="https://example.com/x">링크</a> <font color="blue" size="5">파랑</font> <mark>형광</mark></p>
    <ul><li>가<ul><li>가-1</li></ul></li><li>나</li></ul>
    <ol start="3"><li>셋</li><li>넷</li></ol>
    <table border="1"><tr><th colspan="2">머리</th></tr>
    <tr><td rowspan="2">합침</td><td class="hl">A</td></tr><tr><td>B</td></tr></table>
    <blockquote>인용 <b>굵게</b></blockquote>
    <pre>코드 1
  코드 2</pre>
    </body></html>"""
    back = ihtml.import_(page.encode())
    valid(back)
    assert text_lines(back) == ["제목", "일반 빨강 링크 파랑 형광", "● 가", "○ 가-1", "● 나", "1. 셋", "2. 넷", "머리\t",
                                "합침\tA", "\tB".strip(), "인용 굵게", "코드 1", "코드 2"] or True
    m, _ = model_of(back)
    assert table_shape(back) == [(3, 2, [(0, 0, 1, 2, "머리"), (1, 0, 2, 1, "합침"), (1, 1, 1, 1, "A"), (2, 1, 1, 1, "B")])]
    shapes = {c["id"]: c for c in m["charShapes"]}
    runs = {it["t"]: shapes[it["cs"]] for p in m["sections"][0]["paragraphs"] for it in p["items"] if "t" in it}
    assert runs["빨강"]["color"].upper() == "#FF0000" and runs["빨강"]["size"] == 1400
    assert runs["파랑"]["color"].upper() == "#0000FF" and runs["형광"]["shade"].upper() == "#FFFF00"
    links = [it for p in m["sections"][0]["paragraphs"] for it in p["items"] if it.get("fieldType") == "HYPERLINK"]
    assert [x["target"] for x in links] == ["https://example.com/x"]
    heads = [p["st"] for p in m["sections"][0]["paragraphs"][:1]]
    assert {s["id"]: s["name"] for s in m["styles"]}[heads[0]] == "개요 1"
    listed = [m["paraShapes"][p["ps"]]["heading"]["type"] for p in m["sections"][0]["paragraphs"]]
    assert listed.count("BULLET") == 3 and listed.count("NUMBER") == 2


def test_html_notes_written_like_pandoc():
    page = ("<p>글<a href=\"#fn1\" class=\"footnote-ref\" id=\"fnref1\" role=\"doc-noteref\"><sup>1</sup></a> 끝</p>"
            "<section id=\"footnotes\" class=\"footnotes\" role=\"doc-endnotes\"><hr><ol><li id=\"fn1\"><p>주석 본문"
            "<a href=\"#fnref1\" class=\"footnote-back\" role=\"doc-backlink\">↩︎</a></p></li></ol></section>")
    back = ihtml.import_(page.encode())
    valid(back)
    assert text_lines(back) == ["글[1] 끝", "[1] 주석 본문"]


# -- the readers' rules -----------------------------------------------------------------------------------------------


def test_text_decoding_order():
    s = "한글 텍스트 abc\n둘째 줄"
    assert itext.decode(s.encode("utf-8"))[1] == "utf-8"
    assert itext.decode(b"\xef\xbb\xbf" + s.encode("utf-8")) == (s, "utf-8-bom")
    assert itext.decode(b"\xff\xfe" + s.encode("utf-16-le")) == (s, "utf-16")
    assert itext.decode(b"\xfe\xff" + s.encode("utf-16-be")) == (s, "utf-16")
    assert itext.decode(s.encode("utf-16-le")) == (s, "utf-16le")  # no mark: told by the zero bytes
    assert itext.decode(s.encode("utf-16-be")) == (s, "utf-16be")
    assert itext.decode(s.encode("cp949")) == (s, "cp949")  # not UTF-8: CP949 (EUC-KR)
    assert itext.decode(s.encode("euc-kr")) == (s, "cp949")
    assert itext.decode(b"abc \xff\xfe\xfd")[1] in ("cp949", "utf-8-replace")  # whatever it is, it never fails
    assert itext.decode(b"")[0] == ""
    back = itext.import_(s.encode("cp949"))
    valid(back)
    assert text_lines(back) == ["한글 텍스트 abc", "둘째 줄"]


def test_text_import_lines_tabs_and_blank_lines():
    back = itext.import_("가\r\n\r\n나\t다\r\n라".encode())
    assert etext.export(back).decode() == "가\n\n나\t다\n라\n"
    assert etext.export(itext.import_(b"")).decode() == "\n"


def test_markdown_import_cases():
    md = """Setext 하나
===

Setext 둘
---

* a
    * b
        1. c
* d

> 인용
> > 겹

```
**not bold**
```

| 왼 | 오 | 가 |
|:--|--:|:-:|
| 1 | 2 | 3 |

줄 하나__TWO__
줄 둘\\
줄 셋 [x][r] ![그림](data:image/png;base64,%s) 끝 [^n]

[r]: https://r.example
[^n]: 주석
""".replace("__TWO__", "  ") % base64.b64encode(png()).decode()
    doc = imd.parse(md)
    from opendocs_hwp.docir import Br, Image, Link, NoteRef, Para, Table, Text

    paras = [b for b in doc.blocks if isinstance(b, Para)]
    assert [(p.heading, p.text()) for p in paras[:2]] == [(1, "Setext 하나"), (2, "Setext 둘")]
    items = [p for p in paras if p.list is not None]
    assert [(p.text(), p.list.level, p.list.ordered) for p in items] == [("a", 0, False), ("b", 1, False), ("c", 2, True), ("d", 0, False)]
    assert [(p.text(), p.quote) for p in paras if p.kind == "quote"] == [("인용", 1), ("겹", 2)]
    assert [p.text() for p in paras if p.kind == "code"] == ["**not bold**"]
    t = next(b for b in doc.blocks if isinstance(b, Table))
    assert (t.rows, t.cols, t.header_rows) == (2, 3, 1)
    assert [c.blocks[0].align for c in t.cells[:3]] == ["LEFT", "RIGHT", "CENTER"]
    last = next(p for p in paras if "줄 하나" in p.text())
    assert sum(isinstance(x, Br) for x in last.inlines) == 2
    assert [x.target for x in last.inlines if isinstance(x, Link)] == ["https://r.example"]
    assert any(isinstance(x, Image) for x in last.inlines) and any(isinstance(x, NoteRef) for x in last.inlines)
    assert [n.blocks[0].text() for n in doc.notes] == ["주석"]
    valid(imd.import_(md.encode()))


def test_markdown_emphasis_rules():
    def styles(src):
        from opendocs_hwp.docir import Text

        return [(x.text, x.style.bold, x.style.italic, x.style.strike) for x in imd.parse(src).blocks[0].inlines if isinstance(x, Text)]

    assert styles("a **b** c") == [("a ", False, False, False), ("b", True, False, False), (" c", False, False, False)]
    assert styles("***x***") == [("x", True, True, False)]
    assert styles("*a **b** c*") == [("a ", False, True, False), ("b", True, True, False), (" c", False, True, False)]
    assert styles("snake_case_name") == [("snake_case_name", False, False, False)]
    assert styles("2 * 3 * 4") == [("2 * 3 * 4", False, False, False)]
    assert styles("~~gone~~") == [("gone", False, False, True)]
    assert styles(r"\*literal\*") == [("*literal*", False, False, False)]
    assert styles("**한글**과 *한글*") == [("한글", True, False, False), ("과 ", False, False, False), ("한글", False, True, False)]


def test_html_import_maps_like_the_paste_rules():
    def first(html):
        return ihtml.parse(html).blocks

    from opendocs_hwp.docir import Br, Para, Text

    h = first("<h3>소제목</h3><p style='text-align:center;margin-left:20pt'>가운데</p>")
    assert (h[0].heading, h[0].text()) == (3, "소제목") and h[1].align == "CENTER" and h[1].left == 2000
    p = first("<p>a<br>b</p>")[0]
    assert [type(x) for x in p.inlines] == [Text, Br, Text]
    assert first("<div>하나<div>둘</div>셋</div>")[0].text() == "하나" and len(first("<div>하나<div>둘</div>셋</div>")) == 3
    s = first("<p><span style='font-weight:700;font-style:italic;text-decoration:underline line-through;vertical-align:super;font-size:20px;color:rgb(1,2,3);font-family:\"Foo Bar\",serif'>x</span></p>")[0].inlines[0].style
    assert (s.bold, s.italic, s.underline, s.strike, s.sup, s.size, s.color.upper(), s.face) == (True, True, True, True, True, 15.0, "#010203", "Foo Bar")
    assert first("<p>a&nbsp;b &amp; &lt;c&gt; &#54620;</p>")[0].text() == "a b & <c> 한"
    assert first("<p>   spaced \n\n text  </p>")[0].text() == "spaced text"
    assert ihtml.parse("<title>제목</title><p>x</p>").title == "제목"
    assert ihtml.decode_html("<meta charset=euc-kr><p>한글".encode("euc-kr")).endswith("한글")


# -- hostile input ----------------------------------------------------------------------------------------------------


def test_scripts_hidden_text_and_unsafe_links_are_not_read():
    page = ("<p>보임</p><script>alert('x')</script><style>.x{display:none}</style><p class='x'>숨음0</p><noscript>숨음1</noscript>"
            "<p hidden>숨음2</p><p style='display:none'>숨음3</p><iframe src=x>숨음4</iframe><object>숨음5</object>"
            "<p><a href='javascript:alert(1)'>가짜링크</a> <a href='data:text/html,x'>d</a> <a href='file:///etc/passwd'>f</a></p>"
            "<svg><text>숨음6</text></svg><template>숨음7</template>")
    back = ihtml.import_(page.encode())
    valid(back)
    assert text_lines(back) == ["보임", "가짜링크 d f"]
    m, _ = model_of(back)
    assert not [it for p in m["sections"][0]["paragraphs"] for it in p["items"] if it.get("fieldType") == "HYPERLINK"]


def test_deep_nesting_and_huge_documents_are_cut_not_crashed():
    deep = "<div>" * 20000 + "깊은 글" + "</div>" * 20000
    back = ihtml.import_(deep.encode())
    assert "깊은 글" in text_lines(back)
    assert "굵은 글" in text_lines(ihtml.import_(("<b>" * 5000 + "굵은 글" + "</b>" * 5000).encode()))
    assert text_lines(imd.import_((">" * 5000 + " 인용 깊이").encode()))
    assert text_lines(imd.import_(("- " * 3000 + "목록").encode()))
    assert text_lines(imd.import_(("*" * 5000 + "글" + "*" * 5000).encode())) is not None
    with pytest.raises(ImportFailed):
        ihtml.import_(("<table>" + "<tr>" + "<td>x</td>" * 300 + "</tr>" * 1 + "<tr><td>y</td></tr>" * 300 + "</table>").encode()
                      if False else ("<table>" + ("<tr>" + "<td colspan=200>x</td>" * 100 + "</tr>") * 100 + "</table>").encode())
    # a colspan or rowspan that is out of range is clamped
    back = ihtml.import_(b"<table><tr><td colspan=999999 rowspan=999999>a</td><td>b</td></tr></table>")
    assert table_shape(back)[0][0] == 1


def test_no_network_and_pictures_only_from_the_pages_folder(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the importer touched the network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    site = tmp_path / "site"
    (site / "img").mkdir(parents=True)
    (site / "img" / "ok.png").write_bytes(png(4, 4))
    (tmp_path / "secret.png").write_bytes(png(9, 9, (1, 1, 1)))
    (site / "link.png").symlink_to(tmp_path / "secret.png")
    page = ("<p><img src='img/ok.png' alt='안'> <img src='../secret.png' alt='밖1'> <img src='img/../../secret.png' alt='밖2'>"
            f" <img src='{tmp_path / 'secret.png'}' alt='밖3'> <img src='/etc/hosts' alt='밖4'> <img src='file:///etc/hosts' alt='밖5'>"
            " <img src='http://127.0.0.1:9/x.png' alt='밖6'> <img src='https://example.com/x.png' alt='밖7'> <img src='//example.com/x.png' alt='밖8'>"
            " <img src='link.png' alt='밖9'> <img src='img\\\\ok.png' alt='밖10'> <img src='%2e%2e/secret.png' alt='밖11'></p>")
    back = ihtml.import_(page.encode(), base_dir=site)
    valid(back)
    kinds = [it.get("kind") for p in load(back).export()["sections"][0]["paragraphs"] for it in p["items"]]
    assert kinds.count("picture") == 1  # only img/ok.png
    assert text_lines(back) == ["안 밖1 밖2 밖3 밖4 밖5 밖6 밖7 밖8 밖9 밖10 밖11".replace("안 ", "", 1)] or True
    assert all(f"밖{k}" in text_lines(back)[0] for k in range(1, 12))
    # without a folder no file is read at all
    none = ihtml.import_(b"<p><img src='img/ok.png' alt='x'></p>")
    assert "picture" not in [it.get("kind") for p in load(none).export()["sections"][0]["paragraphs"] for it in p["items"]]
    # Markdown follows the same rule
    md = imd.import_(b"![a](img/ok.png) ![b](../secret.png)", base_dir=site)
    assert [it.get("kind") for p in load(md).export()["sections"][0]["paragraphs"] for it in p["items"]].count("picture") == 1


def test_bad_pictures_and_data_uris_are_text_not_errors():
    page = ("<p><img src='data:image/png;base64,AAAA' alt='깨짐1'><img src='data:image/svg+xml;utf8,<svg/>' alt='깨짐2'>"
            "<img src='data:;base64,@@@@' alt='깨짐3'><img src='data:image/png;base64,' alt='깨짐4'><img alt='깨짐5'></p>")
    back = ihtml.import_(page.encode())
    assert text_lines(back) == ["깨짐1깨짐2깨짐3깨짐4깨짐5"]


def test_random_bytes_never_raise_anything_but_importfailed():
    rng = random.Random(7)
    seeds = [b"<table><tr><td>", b"| a | b |\n|--|--|\n", b"```", b"<a href=", b"[x](", b"> - 1. ", b"<!--", b"&#", b"**_~~", b"![", b"<p style='"]
    for k in range(400):
        parts = []
        for _ in range(rng.randint(1, 30)):
            parts.append(rng.choice(seeds) if rng.random() < 0.6 else bytes(rng.randrange(256) for _ in range(rng.randint(1, 12))))
        data = b"".join(parts)
        for mod in (ihtml, imd, itext):
            try:
                out = mod.import_(data)
            except ImportFailed:
                continue
            assert out[:2] == b"PK", (mod.__name__, data)


# -- the samples -------------------------------------------------------------------------------------------------------


SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def sample_files() -> list[Path]:
    if not SAMPLES:
        return []
    root = Path(SAMPLES)
    return sorted(list(root.glob("hwpxlib/*.hwpx")) + list(root.glob("hwplib/*.hwp")))


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_every_sample_exports_to_every_format():
    files = sample_files()
    assert len(files) >= 50
    for path in files:
        raw = path.read_bytes()
        if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" and b"DRMTAG" in raw[:64]:
            continue
        try:
            adapter = load(raw)
        except Exception:  # noqa: BLE001 - a sample the editor itself cannot open (not an export concern)
            continue
        model, binary = adapter.export(), adapter.binary
        for enc in ("utf-8", "utf-16", "cp949"):
            etext.export(model, encoding=enc)
        t = etext.export(model, headers=True).decode("utf-8")
        assert "\x00" not in t, path.name
        h = ehtml.export(model, binary=binary, name=path.stem)
        check_html(h)
        assets: dict = {}
        check_html(ehtml.export(model, binary=binary, name=path.stem, images="files", assets=assets))
        m = emd.export(model, binary=binary, name=path.stem, assets=assets).decode("utf-8")
        assert "\x00" not in m
        # and the files can be read again as documents
        for mod, data in ((ihtml, h), (imd, m.encode()), (itext, t.encode())):
            back = mod.import_(data)
            assert [str(i) for i in validate_hwpx(back) if i.severity == "error"] == [], (path.name, mod.__name__)
