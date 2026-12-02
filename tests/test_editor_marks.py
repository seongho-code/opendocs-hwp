"""Hyperlinks, bookmarks, click-here fields and hidden comments made and edited in the editor (server side,
both formats): the new-control protocol of app/common.py with the kinds of app/marks.py. The browser side
is in test_editor_marks_e2e.py."""

from __future__ import annotations

import copy
import struct
import threading

import pytest

from opendocs_hwp.app import marks
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from helpers import read_part
from test_editor_server import request
from test_editor_tables import known, make_file, open_doc, para, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def of_kind(model: dict, kind: str) -> list[dict]:
    out = []

    def visit(paragraphs):
        for p in paragraphs:
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("kind") == kind:
                    out.append(it)
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    for sec in model["sections"]:
        visit(sec["paragraphs"])
    return out


def link_items(target: str, text: str, tmp: str = "h", cs: int = 0) -> list[dict]:
    return [{"tmp": tmp, "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": target, "name": ""},
            {"t": text, "cs": cs},
            {"tmp": tmp + "e", "cs": 0, "kind": "fieldEnd", "begin": tmp}]


def click_items(guide: str, memo: str = "", name: str = "", tmp: str = "k", dirty: bool = False) -> list[dict]:
    return [{"tmp": tmp, "cs": 0, "kind": "fieldBegin", "fieldType": "CLICK_HERE", "guide": guide, "memo": memo,
             "name": name, "dirty": dirty},
            {"t": guide, "cs": 0},
            {"tmp": tmp + "e", "cs": 0, "kind": "fieldEnd", "begin": tmp}]


def comment_item(text: str, tmp: str = "m") -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "comment",
            "lists": [{"tmp": tmp + "l", "vAlign": "TOP", "paragraphs": [para(text, tmp + "p")]}]}


def with_items(model: dict, items: list[dict], index: int = 1) -> dict:
    """The model with ``items`` appended to the end of paragraph ``index``."""
    out = copy.deepcopy(model)
    out["sections"][0]["paragraphs"][index]["items"].extend(copy.deepcopy(items))
    return out


def text_in(p: dict) -> str:
    return "".join(it.get("t", "") for it in p["items"])


# -- the command string ---------------------------------------------------------------------------


def test_link_command_round_trip():
    assert marks.link_command("http://a.example/x?y=1&z=2") == "http\\://a.example/x\\?y=1&z=2;1;0;0;"
    # as 한글 wrote it in a test file
    cmd = "http\\:///BizRunner/Common/F.bzr\\?spaceID=0&cabinetID=1165;1;0;1;"
    assert marks.link_target(cmd) == "http:///BizRunner/Common/F.bzr?spaceID=0&cabinetID=1165"
    assert marks.link_target("www.daum.net|-;1;0;0") == "www.daum.net"
    assert marks.split_link(cmd)[1] == ";1;0;1;"
    assert marks.link_target(marks.link_command("a;b\\c:d")) == "a;b\\c:d"


def test_click_command_matches_hancom():
    guide = "이곳을 마우스로 누르고 내용을 입력하세요."
    assert marks.click_command(guide, "") == ("Clickhere:set:66:Direction:wstring:23:" + guide
                                              + " HelpState:wstring:0:  ")
    assert marks.command_param(marks.click_command("가나", "도움말"), "HelpState") == "도움말"
    assert marks.command_param(marks.click_command("가나", "도움말"), "Direction") == "가나"


@pytest.mark.parametrize("target", ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "", " a",
                                    "mailto:nobody", "http://", "a b", "#", "x" * 2001, "a\nb", "vbscript:x"])
def test_bad_targets(target):
    with pytest.raises(Exception):
        marks.check_target(target)


@pytest.mark.parametrize("target", ["https://www.hancom.com/a?b=c#d", "http://127.0.0.1:8080", "mailto:a@b.kr",
                                    "mailto:a@b.kr?subject=x", "www.daum.net", "#책갈피", "ftp://f.example/x"])
def test_good_targets(target):
    assert marks.check_target(target) == target


# -- new marks ------------------------------------------------------------------------------------


@FORMATS
def test_new_hyperlinks_bookmark_click_here_and_comment(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = doc["model"]
    items = (link_items("https://www.hancom.com/a?b=1", "웹", "h1")
             + [{"t": " ", "cs": 0}] + link_items("mailto:a@b.kr", "메일", "h2")
             + [{"t": " ", "cs": 0}] + link_items("#차례", "이동", "h3")
             + [{"tmp": "b1", "cs": 0, "kind": "bookmark", "name": "차례"}]
             + click_items("이름을 쓰세요", "도움말", "성명", "k1") + [comment_item("보이지 않는 설명")])
    saved = save(server, doc, with_items(model, items))
    created = saved["created"]
    for tmp in ("h1", "h1e", "h2", "h3e", "b1", "k1", "k1e", "m", "ml", "mp"):
        assert tmp in created, tmp
    back = check(path, hwp)
    p = back["sections"][0]["paragraphs"][1]
    assert text_in(p) == model["sections"][0]["paragraphs"][1]["items"][0]["t"] + "웹 메일 이동이름을 쓰세요"
    links = [(f["fieldType"], f.get("target")) for f in of_kind(back, "fieldBegin") if f["fieldType"] == "HYPERLINK"]
    assert links == [("HYPERLINK", "https://www.hancom.com/a?b=1"), ("HYPERLINK", "mailto:a@b.kr"),
                     ("HYPERLINK", "#차례")]
    assert [b["name"] for b in of_kind(back, "bookmark")] == ["차례"]
    click = [f for f in of_kind(back, "fieldBegin") if f["fieldType"] == "CLICK_HERE"][0]
    assert (click["guide"], click["memo"], click["name"], click["dirty"]) == ("이름을 쓰세요", "도움말", "성명", False)
    [comment] = of_kind(back, "comment")
    assert text_in(comment["lists"][0]["paragraphs"][0]) == "보이지 않는 설명"
    assert len(of_kind(back, "fieldEnd")) == 4

    # saving what was just loaded changes nothing, nor does the client's follow-up save
    data = path.read_bytes()
    again = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": known(with_items(model, items), created)})
    assert again[0] == 200, again[1]
    assert path.read_bytes() == data
    reopened = open_doc(server, path)
    assert request(server, "POST", f"/api/doc/{reopened['id']}/save", {"model": reopened["model"]})[0] == 200
    assert path.read_bytes() == data


def test_hwpx_encoding_of_new_marks(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = (link_items("https://x.example/a?b=1", "웹", "h1") + click_items("안내", "", "n", "k1")
             + [{"tmp": "b1", "cs": 0, "kind": "bookmark", "name": "책갈피"}, comment_item("설명")])
    save(server, doc, with_items(doc["model"], items))
    xml = read_part(path.read_bytes(), "Contents/section0.xml").decode()
    assert 'type="HYPERLINK"' in xml and 'name="Command">https\\://x.example/a\\?b=1;1;0;0;<' in xml
    assert '<hp:stringParam name="Path">https://x.example/a?b=1<' in xml
    assert "HWPHYPERLINK_TYPE_URL" in xml
    assert 'type="CLICK_HERE"' in xml and 'name="n"' in xml and "Clickhere:set:" in xml
    assert '<hp:bookmark name="책갈피"' in xml and "<hp:hiddenComment>" in xml
    ids = {tag.split('"')[1] for tag in xml.split("<hp:fieldBegin id=")[1:]}
    refs = {tag.split('"')[1] for tag in xml.split('<hp:fieldEnd beginIDRef=')[1:]}
    assert len(ids) == 2 and ids == refs


def test_hwp5_encoding_of_new_marks(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    items = (link_items("https://x.example/", "웹", "h1") + click_items("안내", "", "n", "k1")
             + [{"tmp": "b1", "cs": 0, "kind": "bookmark", "name": "책갈피"}, comment_item("설명")])
    save(server, doc, with_items(doc["model"], items))
    recs = HwpFile.open(path.read_bytes()).records("BodyText/Section0")
    ids = [r.data[:4][::-1] for r in recs if r.tag == 71]
    assert b"%hlk" in ids and b"%clk" in ids and b"bokm" in ids and b"tcmt" in ids
    hlk = next(r for r in recs if r.tag == 71 and r.data[:4] == b"klh%")
    n = struct.unpack_from("<H", hlk.data, 9)[0]
    assert hlk.data[11: 11 + 2 * n].decode("utf-16-le") == "https\\://x.example/;1;0;0;"
    text = next(r for r in recs if r.tag == 67 and b"\x03\x00" in r.data)  # PARA_TEXT with a field begin
    assert text.data.count(b"\x04\x00") >= 2  # field ends


def test_converted_hwpx_marks_to_hwp(server, tmp_path):
    """Fields, bookmarks and comments made in a HWPX document survive 'save as .hwp' (hwp5/writer.py)."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = (link_items("https://x.example/", "웹", "h1") + click_items("안내", "메모", "n", "k1")
             + [{"tmp": "b1", "cs": 0, "kind": "bookmark", "name": "책갈피"}, comment_item("설명")])
    out = tmp_path / "c.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                               {"model": with_items(doc["model"], items), "path": str(out)})
    assert status == 200, saved
    back = check(out, True)
    assert [f.get("target") for f in of_kind(back, "fieldBegin") if f["fieldType"] == "HYPERLINK"] == ["https://x.example/"]
    click = [f for f in of_kind(back, "fieldBegin") if f["fieldType"] == "CLICK_HERE"][0]
    assert (click["guide"], click["memo"], click["name"]) == ("안내", "메모", "n")
    assert [b["name"] for b in of_kind(back, "bookmark")] == ["책갈피"]
    assert text_in(of_kind(back, "comment")[0]["lists"][0]["paragraphs"][0]) == "설명"


# -- editing existing marks -------------------------------------------------------------------------


@FORMATS
def test_edit_hyperlink_bookmark_click_here_and_comment(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = (link_items("https://a.example/", "링크", "h1") + [{"tmp": "b1", "cs": 0, "kind": "bookmark", "name": "하나"}]
             + click_items("안내", "", "", "k1") + [comment_item("설명")])
    saved = save(server, doc, with_items(doc["model"], items))
    model = known(with_items(doc["model"], items), saved["created"])
    # after the client's own follow-up save everything is the same file
    data = path.read_bytes()

    def edit(fn) -> dict:
        m = copy.deepcopy(model)
        fn(m)
        return m

    def first(m, kind, **match):
        return next(f for f in of_kind(m, kind) if all(f.get(k) == v for k, v in match.items()))

    # hyperlink target
    save(server, doc, edit(lambda m: first(m, "fieldBegin", fieldType="HYPERLINK").update(target="#하나")))
    back = check(path, hwp)
    assert [f["target"] for f in of_kind(back, "fieldBegin") if f["fieldType"] == "HYPERLINK"] == ["#하나"]
    # bookmark rename
    model = known(with_items(doc["model"], items), saved["created"])
    first(model, "fieldBegin", fieldType="HYPERLINK")["target"] = "#하나"
    save(server, doc, edit(lambda m: first(m, "bookmark").update(name="둘")))
    assert [b["name"] for b in of_kind(check(path, hwp), "bookmark")] == ["둘"]
    # click-here guide, memo and name; the text inside is the client's business
    model = known(with_items(doc["model"], items), saved["created"])
    first(model, "fieldBegin", fieldType="HYPERLINK")["target"] = "#하나"
    first(model, "bookmark")["name"] = "둘"

    def retitle(m):
        k = first(m, "fieldBegin", fieldType="CLICK_HERE")
        k.update(guide="새 안내", memo="새 메모", name="새이름")

    save(server, doc, edit(retitle))
    click = first(check(path, hwp), "fieldBegin", fieldType="CLICK_HERE")
    assert (click["guide"], click["memo"], click["name"], click["dirty"]) == ("새 안내", "새 메모", "새이름", False)
    # the text of the comment
    model = known(with_items(doc["model"], items), saved["created"])
    first(model, "fieldBegin", fieldType="HYPERLINK")["target"] = "#하나"
    first(model, "bookmark")["name"] = "둘"
    first(model, "fieldBegin", fieldType="CLICK_HERE").update(guide="새 안내", memo="새 메모", name="새이름")

    def recomment(m):
        c = first(m, "comment")
        c["lists"][0]["paragraphs"][0]["items"] = [{"t": "고친 설명", "cs": 0}]
        c["lists"][0]["paragraphs"].append(para("둘째 줄", "np"))

    save(server, doc, edit(recomment))
    [comment] = of_kind(check(path, hwp), "comment")
    assert [text_in(p) for p in comment["lists"][0]["paragraphs"]] == ["고친 설명", "둘째 줄"]
    assert data != path.read_bytes()


@FORMATS
def test_unchanged_edit_fields_keep_the_file(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = (link_items("https://a.example/", "링크", "h1") + [{"tmp": "b1", "cs": 0, "kind": "bookmark", "name": "하나"}]
             + click_items("안내", "", "", "k1"))
    saved = save(server, doc, with_items(doc["model"], items))
    data = path.read_bytes()
    model = known(with_items(doc["model"], items), saved["created"])
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 200
    assert path.read_bytes() == data
    # the same, from a fresh load of the file
    again = open_doc(server, path)
    assert request(server, "POST", f"/api/doc/{again['id']}/save", {"model": again["model"]})[0] == 200
    assert path.read_bytes() == data
    # dirty false -> true on a new click-here field is written
    m = copy.deepcopy(again["model"])
    of_kind(m, "fieldBegin")[1]["dirty"] = True
    assert request(server, "POST", f"/api/doc/{again['id']}/save", {"model": m})[0] == 200
    click = [f for f in of_kind(check(path, hwp), "fieldBegin") if f["fieldType"] == "CLICK_HERE"][0]
    assert click["dirty"] is True


# -- refusals ---------------------------------------------------------------------------------------


@FORMATS
def test_bad_marks_are_refused_with_400(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]

    def bookmark(name, tmp="b"):
        return [{"tmp": tmp, "cs": 0, "kind": "bookmark", "name": name}]

    cases = {
        "empty bookmark name": bookmark(""),
        "bookmark name with a semicolon": bookmark("a;b"),
        "bookmark name with a newline": bookmark("a\nb"),
        "padded bookmark name": bookmark(" a"),
        "long bookmark name": bookmark("가" * 256),
        "non-string name": [{"tmp": "b", "cs": 0, "kind": "bookmark", "name": 5}],
        "same name twice": bookmark("x", "b1") + bookmark("x", "b2"),
        "javascript link": link_items("javascript:alert(1)", "a"),
        "data link": link_items("data:text/html,<b>", "a"),
        "link without target": link_items("", "a"),
        "begin without end": link_items("http://a.example/", "a")[:2],
        "end without begin": [{"tmp": "e", "cs": 0, "kind": "fieldEnd", "begin": "nope"}],
        "end before begin": [link_items("http://a.example/", "a")[2], link_items("http://a.example/", "a")[0]],
        "end without a begin reference": [{"tmp": "e", "cs": 0, "kind": "fieldEnd"}],
        "unknown field type": [{"tmp": "u", "cs": 0, "kind": "fieldBegin", "fieldType": "FORMULA"},
                               {"tmp": "ue", "cs": 0, "kind": "fieldEnd", "begin": "u"}],
        "huge guide": click_items("x" * 1001),
        "control character in a guide": click_items("a\x01b"),
        "comment without list": [{"tmp": "m", "cs": 0, "kind": "comment"}],
        "comment inside a comment": [{"tmp": "m", "cs": 0, "kind": "comment", "lists": [
            {"tmp": "ml", "paragraphs": [{"tmp": "mp", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False,
                                          "ecs": 0, "items": [comment_item("x", "in")]}]}]}],
    }
    for label, items in cases.items():
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": with_items(model, items)})
        assert status == 400 and path.read_bytes() == original, (label, err)

    # a name that exists is refused on rename and on a second insert
    ok = with_items(model, bookmark("x", "b1") + bookmark("y", "b2"))
    saved = save(server, doc, ok)
    current = known(ok, saved["created"])
    data = path.read_bytes()
    dup = copy.deepcopy(current)
    of_kind(dup, "bookmark")[1]["name"] = "x"
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": dup})[0] == 400
    third = with_items(current, bookmark("y", "b3"))
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": third})[0] == 400
    bad = copy.deepcopy(current)
    of_kind(bad, "bookmark")[0]["name"] = ""
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": bad})[0] == 400
    assert path.read_bytes() == data


@FORMATS
def test_bad_edits_of_existing_marks_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = link_items("https://a.example/", "링크", "h1") + click_items("안내", "", "", "k1")
    saved = save(server, doc, with_items(doc["model"], items))
    model = known(with_items(doc["model"], items), saved["created"])
    data = path.read_bytes()

    def tried(**changes):
        m = copy.deepcopy(model)
        which = changes.pop("which")
        of_kind(m, "fieldBegin")[which].update(changes)
        return request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": m})[0]

    assert tried(which=0, target="javascript:x") == 400
    assert tried(which=0, target="") == 400
    assert tried(which=0, dirty=True) == 400  # a hyperlink is not a click-here field
    assert tried(which=0, guide="x") == 400
    assert tried(which=1, target="http://a.example/") == 400
    assert tried(which=1, guide="a\nb") == 400
    assert tried(which=1, dirty="yes") == 400
    assert tried(which=1, name="x" * 300) == 400
    assert path.read_bytes() == data
