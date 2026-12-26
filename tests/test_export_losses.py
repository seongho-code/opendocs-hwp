"""What an export must not lose or bring back without saying so: tracked changes, 메모 and 숨은 설명."""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree as ET

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.export import FORMATS
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.importers import docx as idocx, odt as iodt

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
