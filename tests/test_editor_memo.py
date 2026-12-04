"""메모, 덧말 and 글자 겹치기 made and edited in the editor (server side, both formats), their conversions between
HWPX and HWP 5.0, and refused values. The browser side is in test_editor_memo_e2e.py.

The memo storage is modelled on the other fields (app/memo.py, [추정]): these tests check that what the editor writes
reads back the same, that unchanged files stay byte for byte, and that the two formats convert into each other."""

from __future__ import annotations

import copy
import os
import struct
import threading
from pathlib import Path

import pytest

from opendocs_hwp.app import memo, textobj
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import memo5 as M5
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from helpers import read_part
from test_editor_marks import FORMATS, of_kind, text_in, with_items
from test_editor_server import request
from test_editor_tables import known, make_file, open_doc, para, save

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def memo_items(text: str = "메모 내용", author: str = "홍길동", date: str = "2026-12-03 14:05", tmp: str = "m",
               anchor: str = "달린 글", lines: list[str] | None = None) -> list[dict]:
    paras = [para(t, f"{tmp}p{k}") for k, t in enumerate(lines if lines is not None else [text])]
    return [{"tmp": tmp, "cs": 0, "kind": "fieldBegin", "fieldType": "MEMO", "name": "", "author": author, "date": date,
             "lists": [{"tmp": tmp + "l", "vAlign": "TOP", "paragraphs": paras}]},
            *([{"t": anchor, "cs": 0}] if anchor else []),
            {"tmp": tmp + "e", "cs": 0, "kind": "fieldEnd", "begin": tmp}]


def dutmal_item(main="본말", sub="덧말", pos="TOP", align="CENTER", ratio=50, tmp="d", **extra) -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "dutmal", "inline": True,
            "dutmal": {"main": main, "sub": sub, "pos": pos, "align": align, "ratio": ratio, "option": 0, "style": 0, **extra}}


def compose_item(text="가", frame="SHAPE_CIRCLE", spread=False, size=-3, tmp="c", **extra) -> dict:
    return {"tmp": tmp, "cs": 0, "kind": "compose", "inline": True,
            "compose": {"text": text, "frame": frame, "spread": spread, "size": size, **extra}}


def memos(model: dict) -> list[dict]:
    return [f for f in of_kind(model, "fieldBegin") if f["fieldType"] == "MEMO"]


# -- memos ----------------------------------------------------------------------------------------


def test_memo_command_round_trip():
    cmd = memo.command("홍길동", "2026-12-03 14:05")
    assert cmd.startswith("Memo:set:") and memo.export_command(cmd) == {"author": "홍길동", "date": "2026-12-03 14:05"}
    assert memo.export_command(memo.command("", "")) == {"author": "", "date": ""}


@FORMATS
def test_new_memos_with_two_authors(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = (memo_items("첫 메모", "홍길동", "2026-12-03 14:05", "m1", "하나")
             + [{"t": " 그리고 ", "cs": 0}]
             + memo_items("", "김철수", "2026-12-04", "m2", "둘", lines=["둘째 메모 첫 줄", "둘째 줄"])
             + [{"t": " 점 메모", "cs": 0}]
             + memo_items("끝", "홍길동", "", "m3", ""))
    saved = save(server, doc, with_items(doc["model"], items))
    for tmp in ("m1", "m1e", "m1l", "m1p0", "m2", "m2e", "m3", "m3e"):
        assert tmp in saved["created"], tmp
    back = check(path, hwp)
    found = memos(back)
    assert [(f["author"], f["date"], [text_in(p) for p in f["lists"][0]["paragraphs"]]) for f in found] == [
        ("홍길동", "2026-12-03 14:05", ["첫 메모"]),
        ("김철수", "2026-12-04 00:00", ["둘째 메모 첫 줄", "둘째 줄"]),  # (the Command has a FILETIME, so a time)
        ("홍길동", "", ["끝"])]
    assert len(of_kind(back, "fieldEnd")) == 3
    assert text_in(back["sections"][0]["paragraphs"][1]).endswith("하나 그리고 둘 점 메모")

    # the client's follow-up save and a fresh load change nothing
    data = path.read_bytes()
    model = known(with_items(doc["model"], items), saved["created"])
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})[0] == 200
    assert path.read_bytes() == data
    again = open_doc(server, path)
    assert request(server, "POST", f"/api/doc/{again['id']}/save", {"model": again["model"]})[0] == 200
    assert path.read_bytes() == data


def test_hwpx_encoding_of_a_memo(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc["model"], memo_items("내용", "홍길동", "2026-12-03 14:05")))
    xml = read_part(path.read_bytes(), "Contents/section0.xml").decode()
    assert 'type="MEMO"' in xml and 'editable="1"' in xml
    # the seven parameters of 한글 2024 [관찰, public description]
    assert '<hp:parameters cnt="7"' in xml and '<hp:stringParam name="Author">홍길동<' in xml
    assert '<hp:stringParam name="CreateDateTime">2026-12-03T14:05:00Z<' in xml and '<hp:stringParam name="ID">memo1<' in xml
    assert '<hp:integerParam name="Number">1<' in xml and '<hp:stringParam name="MemoShapeIDRef">65535<' in xml
    assert "<hp:stringParam name=\"Command\">MEMO/65535/1/" in xml and "/홍길동/\\;;<" in xml
    # the memo's paragraphs are the sub list of the field begin
    begin = xml.split("<hp:fieldBegin", 1)[1].split("</hp:fieldBegin>", 1)[0]
    assert "<hp:subList" in begin and "내용" in begin


def test_hwp5_encoding_of_a_memo(server, tmp_path):
    """The layout 한글 writes (hwp5/memo5.py; the details are checked in test_memo_hancom.py)."""
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc["model"], memo_items("내용", "홍길동", "2026-12-03 14:05")))
    recs = HwpFile.open(path.read_bytes()).records("BodyText/Section0")
    at = next(i for i, r in enumerate(recs) if r.tag == 71 and r.data[:4] == b"knu%")  # %unk, not %%me
    info = M5.parse_command(M5.command_of(recs[at].data))
    assert (info["author"], info["number"], M5.date_of(info["low"], info["high"])) == ("홍길동", 1, "2026-12-03 14:05")
    assert not recs[at].data[:4] == b"em%%" and not any(r.data[:4] == b"em%%" for r in recs if r.tag == 71)
    # the memo paragraphs are at the end of the last section, with a MEMO_LIST in front
    tail = next(i for i, r in enumerate(recs) if r.tag == R.TAG_MEMO_LIST)
    assert [r.tag for r in recs[tail: tail + 3]] == [R.TAG_MEMO_LIST, R.TAG_LIST_HEADER, R.TAG_PARA_HEADER]
    assert "내용" in b"".join(r.data for r in recs[tail + 3: tail + 5]).decode("utf-16-le", "ignore")


@FORMATS
def test_edit_and_remove_memo(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = memo_items("처음", "홍길동", "2026-12-03 14:05", "m1", "글")
    saved = save(server, doc, with_items(doc["model"], items))
    base = known(with_items(doc["model"], items), saved["created"])
    data = path.read_bytes()

    def first(m):
        return memos(m)[0]

    # text, author and date
    m = copy.deepcopy(base)
    f = first(m)
    f["lists"][0]["paragraphs"][0]["items"] = [{"t": "고친 메모", "cs": 0}]
    f["lists"][0]["paragraphs"].append(para("둘째 줄", "np"))
    f.update(author="김철수", date="2027-01-02 09:30")
    save(server, doc, m)
    f = first(check(path, hwp))
    assert (f["author"], f["date"]) == ("김철수", "2027-01-02 09:30")
    assert [text_in(p) for p in f["lists"][0]["paragraphs"]] == ["고친 메모", "둘째 줄"]
    assert path.read_bytes() != data

    # the memo goes, its text stays
    cur = open_doc(server, path)
    m = copy.deepcopy(cur["model"])
    items = m["sections"][0]["paragraphs"][1]["items"]
    m["sections"][0]["paragraphs"][1]["items"] = [it for it in items if it.get("kind") not in ("fieldBegin", "fieldEnd")]
    save(server, cur, m)
    back = check(path, hwp)
    assert memos(back) == [] and text_in(back["sections"][0]["paragraphs"][1]).endswith("글")


@FORMATS
def test_bad_memos_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = doc["model"]

    def bad(**kw):
        items = memo_items(**{"tmp": "m", **kw})
        return items

    nolist = memo_items()
    del nolist[0]["lists"]
    twolists = memo_items()
    twolists[0]["lists"].append(copy.deepcopy(twolists[0]["lists"][0]))
    control = memo_items()
    control[0]["lists"][0]["paragraphs"][0]["items"].append({"tmp": "x", "cs": 0, "kind": "bookmark", "name": "a"})
    cases = {
        "author with a newline": bad(author="a\nb"), "long author": bad(author="가" * 65), "padded author": bad(author=" a"),
        "date not a date": bad(date="어제"), "date with seconds only": bad(date="14:05"), "number author": bad(author=5),
        "no list": nolist, "two lists": twolists, "control in the memo": control,
        "memo end missing": memo_items()[:2],
    }
    for name, items in cases.items():
        status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": with_items(model, items)})
        assert status == 400, (name, status, body)
    assert path.read_bytes() == original


@FORMATS
def test_bad_memo_edits_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = memo_items()
    saved = save(server, doc, with_items(doc["model"], items))
    base = known(with_items(doc["model"], items), saved["created"])
    data = path.read_bytes()
    for edit in ({"author": "a\tb"}, {"author": "가" * 65}, {"date": "x"}, {"date": 5}):
        m = copy.deepcopy(base)
        memos(m)[0].update(edit)
        assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": m})[0] == 400, edit
    assert path.read_bytes() == data


def test_memo_conversions(server, tmp_path):
    """Memos survive 'save as' to the other format, in both directions."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = memo_items("변환 메모", "홍길동", "2026-12-03 14:05", "m1", "글") + memo_items("둘", "김철수", "", "m2", "")
    out = tmp_path / "c.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                               {"model": with_items(doc["model"], items), "path": str(out)})
    assert status == 200, saved
    back = check(out, True)
    assert [(f["author"], f["date"], text_in(f["lists"][0]["paragraphs"][0])) for f in memos(back)] == [
        ("홍길동", "2026-12-03 14:05", "변환 메모"), ("김철수", "", "둘")]
    # and back to HWPX
    again = open_doc(server, out)
    out2 = tmp_path / "d.hwpx"
    status, saved, _ = request(server, "POST", f"/api/doc/{again['id']}/save", {"model": again["model"], "path": str(out2)})
    assert status == 200, saved
    back2 = check(out2, False)
    assert [(f["author"], f["date"], text_in(f["lists"][0]["paragraphs"][0])) for f in memos(back2)] == [
        ("홍길동", "2026-12-03 14:05", "변환 메모"), ("김철수", "", "둘")]
    assert len(of_kind(back2, "fieldEnd")) == 2


# -- 덧말 and 글자 겹치기 -----------------------------------------------------------------------------


@FORMATS
def test_new_dutmal_and_compose_of_each_kind(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    ruby = [dutmal_item("위", "ruby", "TOP", "CENTER", 50, tmp="d1"), dutmal_item("아래", "아래덧말", "BOTTOM", "LEFT", 40, tmp="d2"),
            dutmal_item("가운데", "중", "CENTER", "DISTRIBUTE", 0, tmp="d3")]
    frames = list(textobj.FRAMES)
    comps = [compose_item("가나"[:1 + k % 2], f, spread=bool(k % 2), size=-3 + k % 3, tmp=f"c{k}") for k, f in enumerate(frames)]
    ruby2 = [{**copy.deepcopy(r), "tmp": r["tmp"] + "b"} for r in ruby]
    items = [it for pair in zip(ruby + ruby2, [{"t": " ", "cs": 0}] * 6) for it in pair] + comps
    saved = save(server, doc, with_items(doc["model"], items))
    assert "d1" in saved["created"] and "c8" in saved["created"]
    back = check(path, hwp)
    got = of_kind(back, "dutmal")
    assert [(d["dutmal"]["main"], d["dutmal"]["sub"], d["dutmal"]["pos"], d["dutmal"]["align"], d["dutmal"]["ratio"])
            for d in got[:3]] == [("위", "ruby", "TOP", "CENTER", 50), ("아래", "아래덧말", "BOTTOM", "LEFT", 40),
                                  ("가운데", "중", "CENTER", "DISTRIBUTE", 0)]
    assert len(got) == 6 and all(d["inline"] for d in got)
    cp = of_kind(back, "compose")
    assert [c["compose"]["frame"] for c in cp] == frames
    assert [c["compose"]["spread"] for c in cp] == [bool(k % 2) for k in range(9)]
    assert cp[0]["compose"]["prs"][0] == 0 and cp[0]["compose"]["prs"][1:] == [textobj.NONE_ID] * 9
    assert [c["compose"]["text"] for c in cp][:2] == ["가", "가나"]

    data = path.read_bytes()
    model = known(with_items(doc["model"], items), saved["created"])
    res = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert res[0] == 200, res[1]
    assert path.read_bytes() == data
    again = open_doc(server, path)
    assert request(server, "POST", f"/api/doc/{again['id']}/save", {"model": again["model"]})[0] == 200
    assert path.read_bytes() == data


def test_encodings_of_dutmal_and_compose(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc["model"], [dutmal_item(tmp="d"), compose_item(tmp="c")]))
    xml = read_part(path.read_bytes(), "Contents/section0.xml").decode()
    assert '<hp:dutmal posType="TOP" szRatio="50" option="0" styleIDRef="0" align="CENTER">' in xml
    assert "<hp:mainText>본말</hp:mainText>" in xml and "<hp:subText>덧말</hp:subText>" in xml
    assert 'circleType="SHAPE_CIRCLE"' in xml and 'composeType="OVERLAP"' in xml and 'composeText="가"' in xml
    assert xml.count("<hp:charPr prIDRef=") >= 10

    hpath = make_file(tmp_path, True, "h")
    hdoc = open_doc(server, hpath)
    save(server, hdoc, with_items(hdoc["model"], [dutmal_item(tmp="d"), compose_item(tmp="c", frame="SHAPE_RHOMBUS", spread=True)]))
    recs = HwpFile.open(hpath.read_bytes()).records("BodyText/Section0")
    ids = {r.data[:4]: r.data for r in recs if r.tag == 71}
    d = ids[b"tudt"]
    assert textobj.parse_dutmal(d) == {"main": "본말", "sub": "덧말", "pos": "TOP", "align": "CENTER", "ratio": 50,
                                       "option": 0, "style": 0}
    c = ids[b"spct"]
    assert struct.unpack_from("<BbBB", c, 4 + 2 + 2) == (7, -3, 1, 10)  # frame, size, spread, count of character shapes


@FORMATS
def test_edit_and_remove_dutmal_and_compose(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    items = [dutmal_item(tmp="d"), {"t": " ", "cs": 0}, compose_item(tmp="c")]
    saved = save(server, doc, with_items(doc["model"], items))
    base = known(with_items(doc["model"], items), saved["created"])
    data = path.read_bytes()

    m = copy.deepcopy(base)
    of_kind(m, "dutmal")[0]["dutmal"].update(main="바뀐 본말", sub="바뀐 덧말", pos="BOTTOM", align="RIGHT", ratio=70)
    of_kind(m, "compose")[0]["compose"].update(text="12", frame="SHAPE_REVERSAL_RECTANGLE", spread=True, size=0)
    save(server, doc, m)
    back = check(path, hwp)
    assert of_kind(back, "dutmal")[0]["dutmal"] == {"main": "바뀐 본말", "sub": "바뀐 덧말", "pos": "BOTTOM", "align": "RIGHT",
                                                    "ratio": 70, "option": 0, "style": 0}
    comp = of_kind(back, "compose")[0]["compose"]
    assert (comp["text"], comp["frame"], comp["spread"], comp["size"]) == ("12", "SHAPE_REVERSAL_RECTANGLE", True, 0)
    assert path.read_bytes() != data

    # remove both (the client replaces them by their main text)
    cur = open_doc(server, path)
    m = copy.deepcopy(cur["model"])
    p = m["sections"][0]["paragraphs"][1]
    p["items"] = [it for it in p["items"] if it.get("kind") not in ("dutmal", "compose")] + [{"t": "바뀐 본말", "cs": 0}]
    save(server, cur, m)
    back = check(path, hwp)
    assert of_kind(back, "dutmal") == [] and of_kind(back, "compose") == []


@FORMATS
def test_bad_dutmal_and_compose_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)

    def not_inline(it):
        return {**it, "inline": False}

    cases = {
        "empty main": dutmal_item(main=""), "empty sub": dutmal_item(sub=""), "long main": dutmal_item(main="가" * 201),
        "control in sub": dutmal_item(sub="a\x01b"), "bad position": dutmal_item(pos="LEFT"), "bad alignment": dutmal_item(align="MIDDLE"),
        "ratio too big": dutmal_item(ratio=201), "negative ratio": dutmal_item(ratio=-1), "fractional ratio": dutmal_item(ratio=50.5),
        "string ratio": dutmal_item(ratio="50"), "bad style": dutmal_item(style=-1), "not a character": not_inline(dutmal_item()),
        "no dutmal fields": {"tmp": "d", "cs": 0, "kind": "dutmal", "inline": True},
        "empty compose": compose_item(text=""), "eleven characters": compose_item(text="가" * 11), "bad frame": compose_item(frame="STAR"),
        "bad size": compose_item(size=200), "string spread": compose_item(spread="yes"), "newline": compose_item(text="a\nb"),
        "unknown character shape": compose_item(prs=[999999] + [textobj.NONE_ID] * 9), "no shapes": compose_item(prs=[]),
        "compose not inline": not_inline(compose_item()), "no compose fields": {"tmp": "c", "cs": 0, "kind": "compose", "inline": True},
    }
    for name, it in cases.items():
        status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": with_items(doc["model"], [it])})
        assert status == 400, (name, status, body)
    assert path.read_bytes() == original

    # edits of a known one are checked too
    saved = save(server, doc, with_items(doc["model"], [dutmal_item(tmp="d"), compose_item(tmp="c")]))
    base = known(with_items(doc["model"], [dutmal_item(tmp="d"), compose_item(tmp="c")]), saved["created"])
    data = path.read_bytes()
    for kind, field, value in (("dutmal", "pos", "RIGHT"), ("dutmal", "ratio", 999), ("dutmal", "main", ""), ("compose", "frame", "X"),
                               ("compose", "text", "가" * 11), ("compose", "size", "big")):
        m = copy.deepcopy(base)
        of_kind(m, kind)[0][kind][field] = value
        assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": m})[0] == 400, (kind, field)
    assert path.read_bytes() == data


def test_dutmal_and_compose_conversions(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = [dutmal_item("본", "덧", "BOTTOM", "LEFT", 40, tmp="d"), compose_item("ab", "SHAPE_TRIANGLE", True, -2, tmp="c")]
    out = tmp_path / "c.hwp"
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": with_items(doc["model"], items), "path": str(out)})
    assert status == 200, saved
    back = check(out, True)
    assert of_kind(back, "dutmal")[0]["dutmal"]["pos"] == "BOTTOM" and of_kind(back, "dutmal")[0]["dutmal"]["ratio"] == 40
    assert of_kind(back, "compose")[0]["compose"]["frame"] == "SHAPE_TRIANGLE"
    again = open_doc(server, out)
    out2 = tmp_path / "d.hwpx"
    status, saved, _ = request(server, "POST", f"/api/doc/{again['id']}/save", {"model": again["model"], "path": str(out2)})
    assert status == 200, saved
    back2 = check(out2, False)
    assert of_kind(back2, "dutmal")[0]["dutmal"] == of_kind(back, "dutmal")[0]["dutmal"]
    cp = of_kind(back2, "compose")[0]["compose"]
    assert (cp["text"], cp["frame"], cp["spread"], cp["size"]) == ("ab", "SHAPE_TRIANGLE", True, -2)


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("name,kind", [("basic_덧말.hwp", "dutmal"), ("basic_글자겹침.hwp", "compose")])
def test_files_with_dutmal_and_compose_from_hancom(server, tmp_path, name, kind):
    src = Path(SAMPLES) / "hwplib" / name
    if not src.exists():
        pytest.skip("sample missing")
    path = tmp_path / name
    path.write_bytes(src.read_bytes())
    doc = open_doc(server, path)
    ours = of_kind(doc["model"], kind)
    assert len(ours) == 2 and all(it["inline"] and kind in it for it in ours)
    # an unchanged save keeps the control (the container of a file made by another program is rewritten anyway)
    assert request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"]})[0] == 200
    assert [it[kind] for it in of_kind(check(path, True), kind)] == [it[kind] for it in ours]
    # edited in place
    m = copy.deepcopy(doc["model"])
    for it in of_kind(m, kind):
        if kind == "dutmal":
            it["dutmal"]["sub"] = "고침"
            it["dutmal"]["pos"] = "BOTTOM" if it["dutmal"]["pos"] == "TOP" else "TOP"
        else:
            it["compose"]["frame"] = "SHAPE_RHOMBUS"
    save(server, doc, m)
    back = check(path, True)
    if kind == "dutmal":
        assert {it["dutmal"]["sub"] for it in of_kind(back, kind)} == {"고침"}
    else:
        assert {it["compose"]["frame"] for it in of_kind(back, kind)} == {"SHAPE_RHOMBUS"}
    # and the Hancom file converts to HWPX with its 덧말 / 글자 겹침 as read
    out = tmp_path / "x.hwpx"
    again = open_doc(server, path)
    status, saved, _ = request(server, "POST", f"/api/doc/{again['id']}/save", {"model": again["model"], "path": str(out)})
    assert status == 200, saved
    assert [it[kind] for it in of_kind(check(out, False), kind)] == [it[kind] for it in of_kind(back, kind)]


# -- HWP 5.0 does not get new memos (한글 rejected the guessed layout) -------------------------------


def test_hwp5_refuses_new_memos_with_a_message(server, tmp_path, monkeypatch):
    monkeypatch.setattr(memo, "WRITE_HWP5", False)
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    before = path.read_bytes()
    status, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                              {"model": with_items(doc["model"], memo_items())})
    assert status == 400 and "메모는 HWP 5.0" in str(body) and path.read_bytes() == before
    # the adapter is as before: the same save without the memo works
    save(server, doc, with_items(doc["model"], [{"t": "다음", "cs": 0}]))


def test_hwpx_memo_to_hwp_conversion_is_refused_and_hwpx_keeps_memos(server, tmp_path, monkeypatch):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    save(server, doc, with_items(doc["model"], memo_items()))
    assert len(memos(check(path, False))) == 1
    monkeypatch.setattr(memo, "WRITE_HWP5", False)
    from opendocs_hwp.hwp5.records import HwpError
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    with pytest.raises(HwpError, match="메모"):
        hwpx_to_hwp(path.read_bytes())
