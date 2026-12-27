"""What an export must not lose or bring back without saying so: tracked changes, 메모 and 숨은 설명."""

from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
from xml.etree import ElementTree as ET

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.export import FORMATS
from opendocs_hwp.export.walk import MAX_EMBEDDED
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.importers import docx as idocx, odt as iodt

from helpers import read_part, rebuild_zip
from test_editor_track import mark, with_tables


def reviewed() -> bytes:
    """A deletion inside a paragraph, one across three paragraphs, an insertion, a memo and a hidden comment."""
    d = HwpxDocument()
    for t in ["x", "y", "z", "w"]:
        d.add_paragraph(t)
    adapter = load(d.to_bytes())
    model = adapter.export()
    ps = model["sections"][0]["paragraphs"]
    base = len(ps) - 4
    cs = ps[-1]["items"][-1]["cs"]

    def t(s):
        return {"t": s, "cs": cs}

    def body(n, s):
        return {"tmp": f"l{n}", "paragraphs": [{"tmp": f"p{n}", "ps": 0, "st": 0, "items": [t(s)]}]}

    ps[base]["items"] = [i for i in ps[base]["items"] if "t" not in i] + [
        t("keep "), mark("deleteBegin", 1, "a1"), t("GONE1"), mark("deleteEnd", 1, "a2"),
        mark("insertBegin", 2, "a3"), t("added"), mark("insertEnd", 2, "a4"), mark("deleteBegin", 3, "a5"), t("GONE2")]
    ps[base + 1]["items"] = [t("GONE-middle")]
    ps[base + 2]["items"] = [t("GONE3"), mark("deleteEnd", 3, "a6", paraend=1), t("tail")]
    ps[base + 3]["items"] = [
        t("with "), {"kind": "fieldBegin", "fieldType": "MEMO", "author": "홍길동", "date": "2026-12-03 14:05",
                     "tmp": "f1", "cs": cs, "lists": [body(1, "memo body")]},
        t("noted"), {"kind": "fieldEnd", "tmp": "f2", "begin": "f1", "cs": cs},
        {"kind": "comment", "tmp": "c1", "cs": cs, "lists": [body(2, "hidden words")]}]
    adapter.apply(with_tables(model, ["홍길동"], [("Delete", 1), ("Insert", 1), ("Delete", 1)]))
    return adapter.to_bytes()


def readable(kind: str, data: bytes) -> str:
    if kind not in ("docx", "odt"):
        return data.decode("utf-8")
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            if name.endswith((".xml", ".rels")):
                ET.fromstring(zf.read(name))  # every part is well formed
        xml = zf.read("word/document.xml" if kind == "docx" else "content.xml").decode()
    return re.sub("<[^>]+>", "", xml)


@pytest.mark.parametrize("source", ["hwpx", "hwp"])
@pytest.mark.parametrize("kind", ["docx", "odt", "txt", "html", "md"])
def test_export_is_the_final_version_and_says_what_is_left_out(kind, source):
    data = reviewed()
    if source == "hwp":
        data = hwpx_to_hwp(data)
    out, warnings = FORMATS[kind][4](data)
    text = readable(kind, out)
    assert "GONE" not in text and "hidden words" not in text
    assert all(word in text for word in ("keep", "added", "tail", "noted"))
    assert any("최종본" in w for w in warnings)
    assert any("숨은 설명 1개" in w for w in warnings)
    office = kind in ("docx", "odt")
    assert any("메모 1개" in w for w in warnings) is not office  # an Office file carries the memo as a comment
    assert ("memo body" in text) is (kind == "odt")


def test_memo_becomes_a_word_comment_and_an_annotation():
    data = reviewed()
    with zipfile.ZipFile(io.BytesIO(FORMATS["docx"][3](data))) as zf:
        comments, body = zf.read("word/comments.xml").decode(), zf.read("word/document.xml").decode()
        assert "comments.xml" in zf.read("word/_rels/document.xml.rels").decode()
        assert "/word/comments.xml" in zf.read("[Content_Types].xml").decode()
    assert 'w:author="홍길동" w:date="2026-12-03T14:05:00"' in comments and "memo body" in comments
    at = [body.index(x) for x in ('<w:commentRangeStart w:id="0"/>', "noted", '<w:commentRangeEnd w:id="0"/>',
                                  '<w:commentReference w:id="0"/>')]
    assert at == sorted(at)
    out = FORMATS["odt"][3](data)
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        content = zf.read("content.xml").decode()
    assert '<office:annotation office:name="memo0"><dc:creator>홍길동</dc:creator>' in content
    assert '<office:annotation-end office:name="memo0"/>' in content
    # our own importers read the files back (without the comment)
    for importer, blob in ((iodt, out), (idocx, FORMATS["docx"][3](data))):
        assert "noted" in "".join(i.get("t", "") for p in load(importer.import_(blob)).export()["sections"][0]["paragraphs"]
                                  for i in p["items"])


def test_tracked_changes_that_cannot_be_settled_are_told(monkeypatch):
    from opendocs_hwp.export import walk

    monkeypatch.setattr(walk.TRACK, "has_changes", lambda model: True)
    monkeypatch.setattr(walk.TRACK, "resolve_all", lambda model, how: model["missing"])
    assert walk.final_version({"sections": []}) == ({"sections": []}, walk.TRACKED_FAILED)


# -- captions of any object, and notes inside notes (issue #1) ------------------------------------------------------


def _p(body: str, extra: str = "") -> str:
    return f'<hp:p paraPrIDRef="0" styleIDRef="0"{extra}><hp:run charPrIDRef="0">{body}</hp:run></hp:p>'


def _t(text: str) -> str:
    return _p(f"<hp:t>{text}</hp:t>")


def _list(tag: str, body: str, attrs: str = "") -> str:
    return f"<hp:{tag}{attrs}><hp:subList>{body}</hp:subList></hp:{tag}>"


def _cap(word: str, side: str = "BOTTOM", note: str = "") -> str:
    return _list("caption", _p(f"<hp:t>{word}</hp:t>{note}"), f' side="{side}" width="8504" gap="850"')


def _obj(tag: str, inner: str) -> str:
    return (f'<hp:{tag}><hp:sz width="10000" height="3000"/><hp:pos treatAsChar="1"/>{inner}</hp:{tag}>')


def _note(tag: str, body: str) -> str:
    auto = f'<hp:ctrl><hp:autoNum num="1" numType="{tag.upper()}"/></hp:ctrl>'
    return "<hp:ctrl>" + _list(tag, _p(auto + body)) + "</hp:ctrl>"


def document(*paragraphs: str) -> bytes:
    data = HwpxDocument().to_bytes()
    name = "Contents/section0.xml"
    section = read_part(data, name).decode()
    return rebuild_zip(data, replace={name: section.replace("</hs:sec>", "".join(paragraphs) + "</hs:sec>").encode()})


def objects_with_captions() -> bytes:
    box = _obj("rect", _list("drawText", _t("inside")) + _cap("capbox"))
    empty = _obj("rect", "<hp:drawText><hp:subList/></hp:drawText>" + _cap("capempty"))
    equation = _obj("equation", "<hp:script>a over b</hp:script>" + _cap("capeq"))
    group = _obj("container", _obj("rect", _list("drawText", _t("grouped")) + _cap("capchild"))
                 + _obj("line", _cap("capline")) + _cap("capgroup"))
    chart = ('<hp:switch><hp:case hp:required-namespace="x">' + _obj("chart", _cap("capchart")) + "</hp:case><hp:default>"
             + _obj("ole", _cap("capchart")) + "</hp:default></hp:switch>")
    cell = ('<hp:tbl rowCnt="1" colCnt="1"><hp:tr><hp:tc><hp:subList>' + _p(_obj("ellipse", _cap("capcell")))
            + '</hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSz width="30000" height="1000"/></hp:tc></hp:tr></hp:tbl>')
    head = "<hp:ctrl>" + _list("header", _p(_obj("equation", "<hp:script>x</hp:script>" + _cap("caphead")))) + "</hp:ctrl>"
    return document(_p(head), _p(box), _p(empty), _p(equation), _p(group), _p(chart),
                    _p(_obj("ole", _cap("capole"))), _p(_obj("video", _cap("capvideo"))), _p(cell))


CAPTIONS = ["capbox", "capempty", "capeq", "capgroup", "capchart", "capole", "capvideo", "capcell"]


@pytest.mark.parametrize("kind", ["docx", "odt"])
def test_every_object_keeps_its_caption_in_office_files(kind):
    out, warnings = FORMATS[kind][4](objects_with_captions())
    text = readable(kind, out)
    if kind == "odt":  # headers live in the styles part
        with zipfile.ZipFile(io.BytesIO(out)) as zf:
            text += zf.read("styles.xml").decode()
    else:
        with zipfile.ZipFile(io.BytesIO(out)) as zf:
            text += "".join(zf.read(n).decode() for n in zf.namelist() if n.startswith("word/header"))
    for word in CAPTIONS + ["capchild", "capline", "caphead", "inside", "grouped"]:
        assert text.count(word) == 1, word
    assert text.index("inside") < text.index("capbox") and text.index("a over b") < text.index("capeq")
    assert any("차트/개체" in w for w in warnings)  # what is left out is still told


@pytest.mark.parametrize("kind", ["txt", "html", "md"])
def test_every_object_keeps_its_caption_in_text_files(kind):
    out, _ = FORMATS[kind][4](objects_with_captions(), headers=True)
    text = out.decode()
    # not yet: captions of grouped children and of a chart in hp:switch never reach the editor model (app/hwpx_model.py)
    for word in [w for w in CAPTIONS if w != "capchart"] + ["caphead", "inside", "grouped"]:
        assert text.count(word) == 1, word


@pytest.mark.parametrize("kind", ["docx", "odt", "txt", "html", "md"])
def test_a_top_caption_goes_before_its_object(kind):
    box = _obj("rect", _list("drawText", _t("inside")) + _cap("boxtop", "TOP"))
    equation = _obj("equation", "<hp:script>a over b</hp:script>" + _cap("eqtop", "TOP"))
    data = document(_p("<hp:t>start </hp:t>" + box), _p(equation, ' pageBreak="1"'))
    out, _ = FORMATS[kind][4](data)
    text = readable(kind, out)
    at = [text.index(w) for w in ("start", "boxtop", "inside", "eqtop", "a over b")]
    assert at == sorted(at)
    if kind == "docx":  # the page break stays ahead of the caption
        with zipfile.ZipFile(io.BytesIO(out)) as zf:
            xml = zf.read("word/document.xml").decode()
        assert xml.count("<w:pageBreakBefore/>") == 1 and xml.index("<w:pageBreakBefore/>") < xml.index("eqtop")


@pytest.mark.parametrize("kind", ["docx", "odt", "txt", "html", "md"])
def test_a_note_inside_a_note_keeps_its_text(kind):
    deepest = _note("footNote", "<hp:t> deepest</hp:t>")
    inner = _note("endNote", "<hp:t> innerword</hp:t>" + deepest)
    outer = _note("footNote", "<hp:t> outer </hp:t>" + inner + "<hp:t> after</hp:t>")
    data = document(_p("<hp:t>body</hp:t>" + outer))
    out, warnings = FORMATS[kind][4](data)
    if kind not in ("docx", "odt"):  # these have their own list of notes: every note is in it
        assert all(w in out.decode() for w in ("outer", "innerword", "deepest", "after"))
        return
    with zipfile.ZipFile(io.BytesIO(out)) as zf:
        part = "content.xml"
        if kind == "docx":
            part = "word/footnotes.xml"
            assert "word/endnotes.xml" not in zf.namelist()
        text = re.sub("<[^>]+>", "", zf.read(part).decode().replace("<text:s/>", " "))
    assert "outer (innerword(deepest)) after" in text
    assert any("각주·미주 2개" in w and "괄호" in w for w in warnings)


# -- one picture used thousands of times ------------------------------------------------------------------------------


def repeated_picture(uses: int) -> tuple[bytes, bytes]:
    """(a document showing one picture of about 50 KB ``uses`` times, the picture)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\x00" + bytes((x * 7 + y) % 256 for x in range(128 * 3)) for y in range(128))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 128, 128, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(rows, 0)) + chunk(b"IEND", b""))
    doc = HwpxDocument()
    doc.add_picture(png)
    data = doc.to_bytes()
    name = "Contents/section0.xml"
    section = read_part(data, name).decode()
    start = section.rindex("<hp:p ", 0, section.index("<hp:pic "))
    paragraph = section[start:section.index("</hp:pic>", start)] + section[section.index("</hp:pic>", start):-len("</hs:sec>")]
    return rebuild_zip(data, replace={name: section.replace(paragraph, paragraph * uses).encode()}), png


@pytest.mark.parametrize("kind", ["docx", "odt", "html", "md"])
def test_a_repeated_picture_does_not_make_a_huge_file(kind):
    data, png = repeated_picture(2000)
    out, warnings = FORMATS[kind][4](data)  # (no assets: HTML and Markdown embed the pictures)
    assert 45_000 < len(png) < 60_000
    if kind in ("docx", "odt"):
        with zipfile.ZipFile(io.BytesIO(out)) as zf:
            assert [zf.read(n) == png for n in zf.namelist() if n.endswith(".png")] == [True]
        assert len(out) < 2 * 1024 * 1024 and not any("되풀이" in w for w in warnings)
        return
    written = out.count(b"data:image/png;base64,")
    assert written == MAX_EMBEDDED // len(png) and len(out) < MAX_EMBEDDED * 1.5  # 2000 copies would be 130 MB
    assert any(f"{2000 - written}곳" in w for w in warnings)


@pytest.mark.parametrize("kind", ["html", "md"])
def test_repeated_pictures_saved_as_files_are_all_kept(kind):
    data, png = repeated_picture(2000)
    assets: dict = {}
    out, warnings = FORMATS[kind][4](data, assets=assets, images="files", name="doc")
    assert list(assets.values()) == [png] and out.count(b"doc_files/image1.png") == 2000
    assert not any("되풀이" in w for w in warnings)


def test_every_distinct_picture_is_written_once_even_over_the_limit(monkeypatch):
    from opendocs_hwp.docir import Image
    from opendocs_hwp.export import walk

    monkeypatch.setattr(walk, "MAX_EMBEDDED", 10)
    uris = walk.DataUris()
    first, second = Image(b"a" * 20), Image(b"b" * 20)
    assert uris.get(first) and uris.get(second)
    assert uris.get(first) is None and uris.get(second) is None and uris.left_out == 2
