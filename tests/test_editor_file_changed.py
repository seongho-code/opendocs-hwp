"""A file another program writes while it is open here: a save asks before it takes the place of what that program saved."""

from __future__ import annotations

import copy

import pytest

from cdp import find_chrome
from opendocs_hwp import HwpxDocument
from opendocs_hwp import history as H
from opendocs_hwp.app.server import load
from test_editor_e2e import Page, chrome, server  # noqa: F401  (fixtures)
from test_editor_server import request
from test_editor_tables import open_doc, para

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
needs_chrome = pytest.mark.skipif(find_chrome() is None, reason="Chrome/Chromium not installed")


def write(path, text: str) -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph(text)
    data = doc.to_hwp_bytes() if path.suffix == ".hwp" else doc.to_bytes()
    path.write_bytes(data)
    return data


def edited(doc: dict, text: str) -> dict:
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"].append(para(text, text))
    return model


def post(server, doc, model, action="save", **body):  # noqa: F811
    status, answer, _ = request(server, "POST", f"/api/doc/{doc['id']}/{action}", {"model": model, **body})
    return status, answer


def text(path) -> str:
    return "\n".join("".join(i.get("t", "") for i in p["items"]) for p in load(path.read_bytes()).export()["sections"][0]["paragraphs"])


@FORMATS
def test_a_save_does_not_take_the_place_of_another_programs_file(server, tmp_path, hwp):  # noqa: F811
    path = tmp_path / ("a.hwp" if hwp else "a.hwpx")
    write(path, "처음 글")
    doc = open_doc(server, path)
    theirs = write(path, "다른 프로그램의 글")
    mine = edited(doc, "여기서 쓴 글")

    status, answer = post(server, doc, mine)
    assert (status, answer["code"]) == (409, "file-changed") and path.read_bytes() == theirs
    status, answer = post(server, doc, mine, "history/save", description="판", author="")
    assert (status, answer["code"]) == (409, "file-changed") and path.read_bytes() == theirs
    # the open document is the answer to opening the file again, and says that the file holds something else
    again = open_doc(server, path)
    assert again["id"] == doc["id"] and again["changedOutside"] is True

    other = tmp_path / ("b" + path.suffix)  # another name asks nothing: nothing is lost
    status, saved = post(server, doc, mine, path=str(other))
    assert status == 200 and "여기서 쓴 글" in text(other) and path.read_bytes() == theirs
    # the document is the copy now: the first file can be opened by itself
    fresh = open_doc(server, path)
    assert fresh["id"] != doc["id"] and "changedOutside" not in fresh and "다른 프로그램의 글" in str(fresh["model"])


@FORMATS
def test_overwriting_on_purpose_and_the_saves_after_it(server, tmp_path, hwp):  # noqa: F811
    path = tmp_path / ("a.hwp" if hwp else "a.hwpx")
    write(path, "처음 글")
    doc = open_doc(server, path)
    write(path, "다른 프로그램의 글")
    assert post(server, doc, edited(doc, "하나"), overwrite="yes")[0] == 409  # only true is a yes
    assert post(server, doc, edited(doc, "하나"), overwrite=True)[0] == 200
    assert "하나" in text(path) and "다른 프로그램의 글" not in text(path)
    again = open_doc(server, path)
    assert "changedOutside" not in again
    assert post(server, again, edited(again, "둘"))[0] == 200  # what this session wrote itself does not ask


def test_times_a_missing_file_and_history_edits_do_not_ask(server, tmp_path):  # noqa: F811
    path = tmp_path / "a.hwpx"
    data = write(path, "처음 글")
    doc = open_doc(server, path)
    path.write_bytes(data)  # written again with the same content, as a cloud folder does
    assert post(server, doc, edited(doc, "하나"), "history/save", description="판", author="")[0] == 200
    status, answer, _ = request(server, "POST", f"/api/doc/{doc['id']}/history/clear", {})
    assert status == 200, answer
    assert not H.list_versions(H.open_bytes(path.read_bytes()))  # this session changed the file itself
    doc = open_doc(server, path)
    assert "changedOutside" not in doc
    path.unlink()
    assert post(server, doc, edited(doc, "둘"))[0] == 200 and "둘" in text(path)


@needs_chrome
def test_the_editor_asks(server, chrome, tmp_path):  # noqa: F811
    path = tmp_path / "바깥.hwpx"
    write(path, "처음 글")
    page = Page(chrome, server, path)
    c = page.c

    def try_to_save(answer: str) -> None:
        c.js("void appApi.save(); 1")
        c.wait("!!document.querySelector('#file-changed-dialog[open]')")
        assert "바깥.hwpx" in c.js("document.getElementById('file-changed-dialog').innerText")
        c.js(f"document.getElementById('file-changed-{answer}').click(); 1")
        c.wait("!document.getElementById('file-changed-dialog')")

    c.js("editor.setSel(editor.firstPos('s0')); editor.insertText('여기서 '); 1")
    theirs = write(path, "다른 프로그램의 글")
    c.js("void appApi.openPath(" + repr(str(path)) + "); 1")
    c.wait("document.body.innerText.includes('다른 프로그램이 파일을 바꾸었습니다')")

    try_to_save("cancel")
    assert path.read_bytes() == theirs and c.js("editor.dirty")
    try_to_save("copy")
    c.wait("!!document.querySelector('#file-dialog[open]')")  # 다른 이름으로 저장
    c.js("document.querySelector('#file-dialog').close(); 1")
    assert path.read_bytes() == theirs and c.js("editor.dirty")
    try_to_save("overwrite")
    c.wait("!editor.dirty")
    assert "여기서 처음 글" in text(path)
    c.js("editor.insertText('또 '); 1")
    page.save()
    assert "또 " in text(path)
    assert [e for e in page.errors() if "409" not in str(e)] == []
