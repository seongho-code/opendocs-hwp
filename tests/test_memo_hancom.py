"""메모 in the layout 한글 really writes into HWP 5.0 files (hwp5/memo5.py): reading, editing, adding and deleting them in
the editor, byte-exact unchanged saves, conversion to and from HWPX, and the first guessed layout, which is still read.

The files are built here from the record layout seen in 한글-saved files (the facts are in docs/editor-notes.md): a document
made by our writer whose records are patched. No file of 한글 is needed."""

from __future__ import annotations

import copy
import os
import struct
import threading
import time

import pytest

from opendocs_hwp.app import memo
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import memo5 as M5
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_marks import FORMATS, of_kind, text_in, with_items
from test_editor_memo import memo_items, memos
from test_editor_server import request, sample_doc
from test_editor_tables import check, known, make_file, new_table, open_doc, para, save


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(autouse=True)
def seoul(monkeypatch):
    """The dates of memos are shown in local time: pin it."""
    if not hasattr(time, "tzset"):
        pytest.skip("Windows cannot change the time zone of a process")
    monkeypatch.setenv("TZ", "Asia/Seoul")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


# -- a file as 한글 writes it, from the observed record layout -------------------------------------------------

BEGIN = struct.pack("<H", 3) + bytes.fromhex("656d2525") + b"\x00" * 8 + struct.pack("<H", 3)  # info: "%%me", zeros


def end_chars(n: int) -> bytes:
    return struct.pack("<H", 4) + bytes.fromhex("656d2500" "01ffff00") + struct.pack("<I", n) + struct.pack("<H", 4)


def ctrl_header(n: int, author: str, low: int, high: int, field_id: int) -> bytes:
    cmd = f"MEMO/65535/{n}/{low}/{high}/{author}/\\;;"
    return (bytes.fromhex("6b6e7525") + struct.pack("<IB", 0x00008001, 0) + struct.pack("<H", len(cmd))
            + cmd.encode("utf-16-le") + struct.pack("<II", field_id, n))


LINE_SEG = bytes.fromhex("0000000000000000e8030000e80300005203000058020000000000000000000000000600")
SAMPLE_FILETIME = (3342074896, 31088774)  # 2024-02-16 03:18:14 UTC = 12:18:14 in Seoul
SAMPLE_DATE = "2024-02-16 12:18:14"


def block(n: int, paragraphs: list[str]) -> list[R.Record]:
    """MEMO_LIST, LIST_HEADER and the paragraphs of one memo, as 한글 writes them."""
    out = [R.Record(R.TAG_MEMO_LIST, 1, struct.pack("<I", n)), R.Record(R.TAG_LIST_HEADER, 1, struct.pack("<H", len(paragraphs)) + b"\x00" * 14)]
    for k, text in enumerate(paragraphs):
        last = 0x80000000 if k == len(paragraphs) - 1 else 0
        count = len(text) + 1 if text else 1
        head = struct.pack("<IIHBBHHHI", count | last, 0, 0, 0, 0, 1, 0, 1, 0)  # 22 bytes: 3 shapes in 한글's files, 1 here
        out.append(R.Record(R.TAG_PARA_HEADER, 1, head))
        if text:
            out.append(R.Record(R.TAG_PARA_TEXT, 2, text.encode("utf-16-le") + b"\r\x00"))
        out += [R.Record(R.TAG_PARA_CHAR_SHAPE, 2, bytes(8)), R.Record(R.TAG_PARA_LINE_SEG, 2, LINE_SEG)]
    return out


def with_memos(specs: list[dict], *, shape: bool = True) -> bytes:
    """The sample document (paragraph 1 and the first table cell commented) with 한글's memo records. ``specs`` are in
    document order: ``{"n", "author", "where": "body" | "cell", "text", "paras", "time"}``."""
    f = HwpFile.open(sample_doc().to_hwp_bytes())
    recs = list(f.records("BodyText/Section0"))
    heads = [i for i, r in enumerate(recs) if r.tag == R.TAG_PARA_HEADER and r.level == 0]
    body_at = heads[1]
    assert recs[body_at + 1].tag == R.TAG_PARA_TEXT
    cell_at = next(i for i, r in enumerate(recs) if r.tag == R.TAG_PARA_HEADER and r.level == 2)

    def patch(at: int, level: int, group: list[dict]) -> int:
        """Replace the text of the paragraph at ``at`` by its original text with the memos around pieces of it."""
        text = recs[at + 1].data[:-2]
        pieces, ctrls, nchars = [], [], 0
        for k, spec in enumerate(group):
            lo, hi = 2 * k, 2 * k + 2
            piece = text[lo:hi] if lo < len(text) else b""
            pieces += [BEGIN, piece, end_chars(spec["n"])]
            low, high = spec.get("time", SAMPLE_FILETIME)
            ctrls.append(R.Record(R.TAG_CTRL_HEADER, level + 1, ctrl_header(spec["n"], spec["author"], low, high, 1_000_000 + spec["n"])))
        rest = text[2 * len(group):]
        data = b"".join(pieces) + rest + b"\r\x00"
        nchars = len(data) // 2
        old = recs[at].data
        mask = struct.unpack_from("<I", old, 4)[0] | 0x18
        recs[at] = R.Record(R.TAG_PARA_HEADER, level, struct.pack("<II", nchars | ((old[3] & 0x80) << 24), mask) + old[8:])
        recs[at + 1] = R.Record(R.TAG_PARA_TEXT, level + 1, data)
        # children: PARA_TEXT, PARA_CHAR_SHAPE, PARA_LINE_SEG, then the controls
        recs[at + 4: at + 4] = ctrls
        return len(ctrls)

    body = [s for s in specs if s["where"] == "body"]
    cell = [s for s in specs if s["where"] == "cell"]
    shifted = 0
    # (the cell comes later in the file: patch it first so that the index of the body paragraph stays)
    if cell:
        patch(cell_at, 2, cell)
    if body:
        shifted = patch(body_at, 0, body)
    # the tail: after the last records of the last level-0 paragraph
    for spec in specs:
        recs += block(spec["n"], spec["paras"])
    f._records["BodyText/Section0"] = recs
    f.mark_dirty("BodyText/Section0")
    if shape:
        info = f.docinfo
        mapping = next(r for r in info if r.tag == R.TAG_ID_MAPPINGS)
        counts = list(struct.unpack("<18i", mapping.data))
        counts[15] = 1
        mapping.data = struct.pack("<18i", *counts)
        at = max(i for i, r in enumerate(info) if r.tag == R.TAG_STYLE) + 1
        info.insert(at, R.Record(R.TAG_MEMO_SHAPE, 1, bytes.fromhex("e73c0000" "01" "01" "00000000" "ccff9900" "ffff9900" "00000000")))
        f.mark_dirty("DocInfo")
    return f.to_bytes()


THREE = [
    {"n": 1, "author": "user", "where": "body", "paras": ["첫 메모", "둘째 줄", ""]},
    {"n": 3, "author": "김철수", "where": "body", "paras": ["셋"], "time": (0, 0)},
    {"n": 2, "author": "lee", "where": "cell", "paras": ["셀 메모"]},
]


def stream(data: bytes, name: str = "BodyText/Section0") -> list[tuple]:
    return [(r.tag, r.level, r.data) for r in HwpFile.open(data).records(name)]


def tail_of(data: bytes) -> list[tuple]:
    recs = HwpFile.open(data).records("BodyText/Section0")
    at = next(i for i, r in enumerate(recs) if r.tag == R.TAG_MEMO_LIST)
    return [(r.tag, r.level, r.data) for r in recs[at:]]


def blocks_of(data: bytes) -> dict[int, list[tuple]]:
    out: dict[int, list] = {}
    for tag, level, d in tail_of(data):
        if tag == R.TAG_MEMO_LIST:
            n = struct.unpack("<I", d)[0]
            out[n] = []
        out[n].append((tag, level, d))
    return out


def open_bytes(server, tmp_path, data: bytes, name: str = "m.hwp"):
    path = tmp_path / name
    path.write_bytes(data)
    return path, open_doc(server, path)


# -- the layout ------------------------------------------------------------------------------------------------


def test_the_built_file_is_what_the_validator_accepts():
    data = with_memos(THREE)
    assert validate_hwp(data) == []
    assert [n for n in blocks_of(data)] == [1, 3, 2]  # in document order, not in number order


def test_reading_memos_of_the_observed_layout(server, tmp_path):
    path, doc = open_bytes(server, tmp_path, with_memos(THREE))
    found = memos(doc["model"])
    assert [(f["author"], f["date"], [text_in(p) for p in f["lists"][0]["paragraphs"]]) for f in found] == [
        ("user", SAMPLE_DATE, ["첫 메모", "둘째 줄", ""]), ("김철수", "", ["셋"]), ("lee", SAMPLE_DATE, ["셀 메모"])]
    assert len(of_kind(doc["model"], "fieldEnd")) == 3
    # the commented text is the text between begin and end; the memo text is not in the body text
    body = doc["model"]["sections"][0]["paragraphs"][1]
    assert text_in(body) == "둘째 문단"
    assert [f["ctrlId"] for f in found] == ["%unk"] * 3


def test_text_of_the_file_has_the_memos_after_the_body():
    text = HwpFile.open(with_memos(THREE)).text
    assert text.index("끝") < text.index("첫 메모") < text.index("셀 메모")  # [추정] the memo text is part of .text


def test_unchanged_save_is_byte_identical(server, tmp_path):
    data = with_memos(THREE)
    path, doc = open_bytes(server, tmp_path, data)
    save(server, doc, doc["model"])
    assert path.read_bytes() == data
    # also with a document made without the DocInfo memo shape
    data2 = with_memos(THREE[:1], shape=False)
    path2, doc2 = open_bytes(server, tmp_path, data2, "n.hwp")
    save(server, doc2, doc2["model"])
    assert path2.read_bytes() == data2


def test_editing_a_memo_rewrites_only_its_body(server, tmp_path):
    data = with_memos(THREE)
    path, doc = open_bytes(server, tmp_path, data)
    model = copy.deepcopy(doc["model"])
    second = memos(model)[1]
    second["lists"][0]["paragraphs"][0]["items"] = [{"t": "고친 셋", "cs": 0}]
    second["lists"][0]["paragraphs"].append(para("넷째 줄", "np"))
    save(server, doc, model)
    now = path.read_bytes()
    assert validate_hwp(now) == []
    before, after = blocks_of(data), blocks_of(now)
    assert after[1] == before[1] and after[2] == before[2]
    assert after[3] != before[3]
    assert struct.unpack_from("<H", after[3][1][2])[0] == 2 and len(after[3][1][2]) == 16  # LIST_HEADER: count and 14 zeros
    assert [n for n in after] == [1, 3, 2]
    # nothing outside the tail changed
    cut = lambda d: stream(d)[: stream(d).index(next(r for r in stream(d) if r[0] == R.TAG_MEMO_LIST))]
    assert cut(now) == cut(data)
    again = open_doc(server, path)
    assert [text_in(p) for p in memos(again["model"])[1]["lists"][0]["paragraphs"]] == ["고친 셋", "넷째 줄"]
    # the new paragraph is made like 한글's: a header of 22 bytes, the last one has the last bit
    heads = [d for t, lv, d in after[3] if t == R.TAG_PARA_HEADER]
    assert [len(d) for d in heads] == [22, 22] and struct.unpack_from("<I", heads[1])[0] >> 31 == 1
    assert struct.unpack_from("<I", heads[0])[0] >> 31 == 0


def test_editing_author_and_date_of_a_memo(server, tmp_path):
    data = with_memos(THREE)
    path, doc = open_bytes(server, tmp_path, data)
    model = copy.deepcopy(doc["model"])
    f = memos(model)[0]
    f.update(author="홍길동", date="2025-01-02 03:04")
    save(server, doc, model)
    now = path.read_bytes()
    rec = next(r for r in HwpFile.open(now).records("BodyText/Section0") if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"knu%")
    info = M5.parse_command(M5.command_of(rec.data))
    assert info["author"] == "홍길동" and info["number"] == 1 and info["group"] == 65535
    assert M5.date_of(info["low"], info["high"]) == "2025-01-02 03:04"
    assert struct.unpack_from("<I", rec.data, len(rec.data) - 4)[0] == 1  # the memo number is still the last u32
    assert blocks_of(now) == blocks_of(data)
    again = open_doc(server, path)
    assert memos(again["model"])[0]["date"] == "2025-01-02 03:04"
    # a date without a time that means the time it already has changes nothing
    path3, doc3 = open_bytes(server, tmp_path, data, "d.hwp")
    m = copy.deepcopy(doc3["model"])
    memos(m)[1]["date"] = ""
    save(server, doc3, m)
    assert path3.read_bytes() == data
    for bad in ({"author": "a/b"}, {"author": "a;b"}, {"author": "a\\b"}):
        m = copy.deepcopy(doc3["model"])
        memos(m)[0].update(bad)
        assert request(server, "POST", f"/api/doc/{doc3['id']}/save", {"model": m})[0] == 400
    assert path3.read_bytes() == data


def test_deleting_a_memo_removes_field_and_block(server, tmp_path):
    data = with_memos(THREE)
    path, doc = open_bytes(server, tmp_path, data)
    model = copy.deepcopy(doc["model"])
    items = model["sections"][0]["paragraphs"][1]["items"]
    # the memo 3: its begin, the text and its end go; the text it commented stays
    begins = [k for k, it in enumerate(items) if it.get("kind") == "fieldBegin"]
    ends = [k for k, it in enumerate(items) if it.get("kind") == "fieldEnd"]
    del items[ends[1]]
    del items[begins[1]]
    save(server, doc, model)
    now = path.read_bytes()
    assert validate_hwp(now) == []
    assert list(blocks_of(now)) == [1, 2]
    assert blocks_of(now)[1] == blocks_of(data)[1] and blocks_of(now)[2] == blocks_of(data)[2]
    again = open_doc(server, path)
    assert [f["author"] for f in memos(again["model"])] == ["user", "lee"]
    assert text_in(again["model"]["sections"][0]["paragraphs"][1]) == "둘째 문단"
    # all of them go: no block is left (the DocInfo shape stays, as in 한글's files without memos)
    model = copy.deepcopy(again["model"])
    for p in [model["sections"][0]["paragraphs"][1]]:
        p["items"] = [it for it in p["items"] if it.get("kind") not in ("fieldBegin", "fieldEnd")]
    cell = of_kind(model, "table")[0]["lists"][0]["paragraphs"][0]
    cell["items"] = [it for it in cell["items"] if it.get("kind") not in ("fieldBegin", "fieldEnd")]
    save(server, again, model)
    last = path.read_bytes()
    assert validate_hwp(last) == [] and all(t != R.TAG_MEMO_LIST for t, _, _ in stream(last))
    assert memos(load(last).export()) == []


def test_a_new_memo_gets_the_next_number_and_the_observed_layout(server, tmp_path):
    data = with_memos(THREE)
    path, doc = open_bytes(server, tmp_path, data)
    items = memo_items("새 메모", "tester", "2026-12-04 10:20", "n", "새 글", lines=["새 메모", "둘째"])
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][3]["items"] += items  # the last paragraph: its memo goes after the older ones
    save(server, doc, model)
    now = path.read_bytes()
    assert validate_hwp(now) == []
    assert list(blocks_of(now)) == [1, 3, 2, 4]
    for k in (1, 3, 2):
        assert blocks_of(now)[k] == blocks_of(data)[k]
    again = open_doc(server, path)
    new = memos(again["model"])[-1]
    assert (new["author"], new["date"]) == ("tester", "2026-12-04 10:20")
    assert [text_in(p) for p in new["lists"][0]["paragraphs"]] == ["새 메모", "둘째"]
    # the DocInfo has its one memo shape still
    info = HwpFile.open(now).docinfo
    assert sum(r.tag == R.TAG_MEMO_SHAPE for r in info) == 1
    assert struct.unpack_from("<i", next(r for r in info if r.tag == R.TAG_ID_MAPPINGS).data, 60)[0] == 1


def test_new_memo_records_in_a_new_hwp_document(server, tmp_path):
    path = make_file(tmp_path, True)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    para1 = model["sections"][0]["paragraphs"][1]
    para1["items"] += memo_items("첫 메모", "tester", "2026-12-04 10:20", "a", "달린 글", lines=["한 줄", "두 줄"])
    table = new_table(1, 1, 1)
    table["lists"][0]["paragraphs"][0]["items"] += memo_items("셀", "tester", "2026-12-04 10:21", "b", "셀 글")
    model["sections"][0]["paragraphs"].insert(2, {"tmp": "tp", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False,
                                                  "ecs": 0, "items": [table]})
    save(server, doc, model)
    data = path.read_bytes()
    assert validate_hwp(data) == []
    recs = HwpFile.open(data).records("BodyText/Section0")
    # the commented text in the paragraph: begin and end characters with the observed info, mask bits 3 and 4
    texts = [r for r in recs if r.tag == R.TAG_PARA_TEXT and bytes.fromhex("656d2525") in r.data]
    assert len(texts) == 2
    t = texts[0].data
    at = t.index(struct.pack("<H", 3) + bytes.fromhex("656d2525"))
    assert t[at: at + 16] == BEGIN
    end = t.index(struct.pack("<H", 4) + b"em%\x00")
    assert t[end + 2: end + 14] == bytes.fromhex("656d2500" "01ffff00" "01000000")
    header = recs[recs.index(texts[0]) - 1]
    assert struct.unpack_from("<I", header.data, 4)[0] & 0x18 == 0x18
    # the %unk control header: no children, the command, the field id and the number
    ctrls = [(i, r) for i, r in enumerate(recs) if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"knu%"]
    assert len(ctrls) == 2
    for k, (i, r) in enumerate(ctrls, start=1):
        assert struct.unpack_from("<IB", r.data, 4) == (0x8001, 0)
        cmd = M5.command_of(r.data)
        assert cmd.startswith(f"MEMO/65535/{k}/") and cmd.endswith("/tester/\\;;")
        assert struct.unpack_from("<I", r.data, len(r.data) - 4)[0] == k
        assert recs[i + 1].level <= r.level or recs[i + 1].tag not in (R.TAG_CTRL_DATA, R.TAG_LIST_HEADER)
    # the blocks at the end of the last section
    tail = tail_of(data)
    assert [(t, lv) for t, lv, _ in tail[:3]] == [(R.TAG_MEMO_LIST, 1), (R.TAG_LIST_HEADER, 1), (R.TAG_PARA_HEADER, 1)]
    assert tail[0][2] == struct.pack("<I", 1) and tail[1][2] == struct.pack("<H", 2) + bytes(14)
    assert all(len(d) == 22 for t, lv, d in tail if t == R.TAG_PARA_HEADER and lv == 1)
    assert all(lv == 2 for t, lv, d in tail if t in (R.TAG_PARA_TEXT, R.TAG_PARA_CHAR_SHAPE, R.TAG_PARA_LINE_SEG))
    # the last level-0 paragraph keeps its 0x80000000 bit and the blocks follow its own records
    top = [i for i, r in enumerate(recs) if r.tag == R.TAG_PARA_HEADER and r.level == 0][-1]
    assert struct.unpack_from("<I", recs[top].data)[0] >> 31 == 1
    assert [r.tag for r in recs[top + 1: top + 4]] == [R.TAG_PARA_TEXT, R.TAG_PARA_CHAR_SHAPE, R.TAG_PARA_LINE_SEG]
    # DocInfo: one MEMO_SHAPE of 22 bytes and the count at index 15
    info = HwpFile.open(data).docinfo
    shapes = [r for r in info if r.tag == R.TAG_MEMO_SHAPE]
    assert [r.data for r in shapes] == [bytes.fromhex("e73c0000" "01" "01" "00000000" "ccff9900" "ffff9900" "00000000")]
    mapping = next(r for r in info if r.tag == R.TAG_ID_MAPPINGS).data
    assert len(mapping) == 72 and struct.unpack_from("<i", mapping, 60)[0] == 1
    back = load(data).export()
    assert [(f["author"], f["date"], [text_in(p) for p in f["lists"][0]["paragraphs"]]) for f in memos(back)] == [
        ("tester", "2026-12-04 10:20", ["한 줄", "두 줄"]), ("tester", "2026-12-04 10:21", ["셀"])]
    # a second load and save of the new file changes nothing
    doc2 = open_doc(server, path)
    save(server, doc2, doc2["model"])
    assert path.read_bytes() == data


def test_author_with_a_slash_is_refused_only_for_hwp(server, tmp_path):
    for hwp, status in ((True, 400), (False, 200)):
        path = make_file(tmp_path, hwp, "s" + str(hwp))
        original = path.read_bytes()
        doc = open_doc(server, path)
        code, body, _ = request(server, "POST", f"/api/doc/{doc['id']}/save",
                                {"model": with_items(doc["model"], memo_items(author="a/b"))})
        assert code == status, body
        if not hwp is False:
            assert path.read_bytes() == original


# -- the first guessed layout is still read -----------------------------------------------------------------


def old_layout(data: bytes) -> bytes:
    """The memos of ``data`` as the first version of this editor wrote them: a ``%%me`` field with the memo paragraphs as
    child records, and nothing at the end of the section."""
    f = HwpFile.open(data)
    recs = list(f.records("BodyText/Section0"))
    at = next(i for i, r in enumerate(recs) if r.tag == R.TAG_MEMO_LIST)
    tail, recs = recs[at:], recs[:at]
    groups, cur = {}, None
    for r in tail:
        if r.tag == R.TAG_MEMO_LIST:
            cur = groups[struct.unpack("<I", r.data)[0]] = []
        elif r.tag != R.TAG_LIST_HEADER or cur:
            cur.append(r)
        else:
            cur.append(r)
    out = []
    for r in recs:
        if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == b"knu%":
            n = M5.number_of(r.data)
            info = M5.parse_command(M5.command_of(r.data))
            cmd = memo.command(info["author"], M5.date_of(info["low"], info["high"]))
            out.append(R.Record(R.TAG_CTRL_HEADER, r.level, b"em%%" + struct.pack("<IB", 1, 0) + struct.pack("<H", len(cmd))
                                + cmd.encode("utf-16-le") + struct.pack("<II", 5000 + n, 0)))
            lst = groups[n]
            head = struct.pack("<hHI", len(lst) and sum(1 for x in lst if x.tag == R.TAG_PARA_HEADER), 0, 0) + b"\x00" * 8
            out.append(R.Record(R.TAG_LIST_HEADER, r.level + 1, head))
            out += [R.Record(x.tag, x.level + r.level, x.data) for x in lst if x.tag != R.TAG_LIST_HEADER]
        else:
            out.append(r)
    f._records["BodyText/Section0"] = out
    f.mark_dirty("BodyText/Section0")
    info = f.docinfo
    f._records["DocInfo"] = [r for r in info if r.tag != R.TAG_MEMO_SHAPE]
    f.mark_dirty("DocInfo")
    return f.to_bytes()


def fix_ends(data: bytes) -> bytes:
    """(the old layout's field end: the id with the property byte, then 1)"""
    f = HwpFile.open(data)
    recs = []
    for r in f.records("BodyText/Section0"):
        if r.tag == R.TAG_PARA_TEXT and bytes.fromhex("656d2500") in r.data:
            d = bytearray(r.data)
            at = 0
            while (at := d.find(struct.pack("<H", 4) + b"em%\x00", at)) >= 0:
                d[at + 6: at + 14] = struct.pack("<I", 1) + b"\x00" * 4
                at += 2
            r = R.Record(r.tag, r.level, bytes(d))
        recs.append(r)
    f._records["BodyText/Section0"] = recs
    f.mark_dirty("BodyText/Section0")
    return f.to_bytes()


def test_the_old_layout_is_still_read_and_edited(server, tmp_path):
    data = old_layout(with_memos(THREE[:1] + THREE[2:]))
    assert all(t != R.TAG_MEMO_LIST for t, _, _ in stream(data))
    path, doc = open_bytes(server, tmp_path, data)
    found = memos(doc["model"])
    assert [(f["author"], [text_in(p) for p in f["lists"][0]["paragraphs"]]) for f in found] == [
        ("user", ["첫 메모", "둘째 줄", ""]), ("lee", ["셀 메모"])]
    assert found[0]["ctrlId"] == "%%me"
    save(server, doc, doc["model"])
    assert path.read_bytes() == data
    model = copy.deepcopy(doc["model"])
    memos(model)[1]["lists"][0]["paragraphs"][0]["items"] = [{"t": "옛 모양 고침", "cs": 0}]
    memos(model)[0]["author"] = "새 이름"
    save(server, doc, model)
    again = open_doc(server, path)
    got = memos(again["model"])
    assert (got[0]["author"], text_in(got[1]["lists"][0]["paragraphs"][0])) == ("새 이름", "옛 모양 고침")
    assert all(t != R.TAG_MEMO_LIST for t, _, _ in stream(path.read_bytes()))


# -- conversion ------------------------------------------------------------------------------------------------


def test_hwp_to_hwpx_keeps_the_memos_of_the_observed_layout():
    hwpx, warnings = hwp_to_hwpx(with_memos(THREE))
    assert validate_hwpx(hwpx) == []
    model = load(hwpx).export()
    found = memos(model)
    assert [(f["author"], f["date"], [text_in(p) for p in f["lists"][0]["paragraphs"]]) for f in found] == [
        ("user", SAMPLE_DATE, ["첫 메모", "둘째 줄", ""]), ("김철수", "", ["셋"]), ("lee", SAMPLE_DATE, ["셀 메모"])]
    assert len(of_kind(model, "fieldEnd")) == 3
    assert not [w for w in warnings if "memo" in w]


def test_hwpx_to_hwp_writes_the_observed_layout(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = (memo_items("하나", "홍길동", "2026-12-03 14:05", "m1", "글", lines=["하나", "둘"])
             + memo_items("셋", "tester", "", "m2", "다른 글"))
    save(server, doc, with_items(doc["model"], items))
    hwp = hwpx_to_hwp(path.read_bytes())
    assert validate_hwp(hwp) == []
    assert list(blocks_of(hwp)) == [1, 2]
    assert blocks_of(hwp)[1][1][2] == struct.pack("<H", 2) + bytes(14)
    info = HwpFile.open(hwp).docinfo
    assert len([r for r in info if r.tag == R.TAG_MEMO_SHAPE]) == 1
    assert struct.unpack_from("<i", next(r for r in info if r.tag == R.TAG_ID_MAPPINGS).data, 60)[0] == 1
    model = load(hwp).export()
    assert [(f["author"], f["date"], [text_in(p) for p in f["lists"][0]["paragraphs"]]) for f in memos(model)] == [
        ("홍길동", "2026-12-03 14:05", ["하나", "둘"]), ("tester", "", ["셋"])]
    assert len(of_kind(model, "fieldEnd")) == 2
    # and back to HWPX
    back = load(hwp_to_hwpx(hwp)[0]).export()
    assert [f["author"] for f in memos(back)] == ["홍길동", "tester"]


def test_both_conversions_round_trip_the_memos(server, tmp_path):
    hwp = with_memos(THREE)
    hwpx = hwp_to_hwpx(hwp)[0]
    again = hwpx_to_hwp(hwpx)
    assert validate_hwp(again) == []
    a, b = load(hwp).export(), load(again).export()

    def digest(m: dict) -> list:
        return [(f["author"], f["date"] if f["date"] else "", [text_in(p) for p in f["lists"][0]["paragraphs"]])
                for f in memos(m)]

    assert digest(a) == digest(b)
    assert list(blocks_of(again)) == [1, 2, 3]  # numbered again in document order: 1, 3, 2 -> 1, 2, 3 by position
    assert HwpFile.open(again).text.count("셀 메모") == 1


def test_a_section_added_after_the_memos_takes_the_blocks_along(server, tmp_path):
    data = with_memos(THREE)
    path, doc = open_bytes(server, tmp_path, data)
    model = copy.deepcopy(doc["model"])
    secd = next(it for it in model["sections"][0]["paragraphs"][0]["items"] if it.get("kind") == "secd")
    first = {"tmp": "px", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0,
             "items": [{"tmp": "sx", "cs": 0, "kind": "secd", "from": secd["c"]}, {"t": "둘째 구역", "cs": 0}]}
    model["sections"].append({"tmp": "sec2", "paragraphs": [first]})
    save(server, doc, model)
    now = path.read_bytes()
    assert validate_hwp(now) == []
    assert all(t != R.TAG_MEMO_LIST for t, _, _ in stream(now, "BodyText/Section0"))
    last = stream(now, "BodyText/Section1")
    assert [d for t, lv, d in last if t == R.TAG_MEMO_LIST] == [struct.pack("<I", n) for n in (1, 3, 2)]
    assert [(t, lv, d) for t, lv, d in last if lv == 1 and t in (R.TAG_MEMO_LIST, R.TAG_LIST_HEADER)] == [
        x for x in tail_of_stream(last) if x[1] == 1 and x[0] in (R.TAG_MEMO_LIST, R.TAG_LIST_HEADER)]
    again = open_doc(server, path)
    assert [f["author"] for f in memos(again["model"])] == ["user", "김철수", "lee"]
    # and with one more memo in the new section, then a save that changes nothing
    m2 = copy.deepcopy(again["model"])
    m2["sections"][1]["paragraphs"][0]["items"] += memo_items("끝 메모", "z", "2026-12-04 10:20", "q", "끝")
    save(server, again, m2)
    third = path.read_bytes()
    assert list(blocks_of_stream(stream(third, "BodyText/Section1"))) == [1, 3, 2, 4]
    doc3 = open_doc(server, path)
    save(server, doc3, doc3["model"])
    assert path.read_bytes() == third


def tail_of_stream(recs: list[tuple]) -> list[tuple]:
    at = next(i for i, r in enumerate(recs) if r[0] == R.TAG_MEMO_LIST)
    return recs[at:]


def blocks_of_stream(recs: list[tuple]) -> dict[int, list]:
    out: dict[int, list] = {}
    for tag, level, d in tail_of_stream(recs):
        if tag == R.TAG_MEMO_LIST:
            n = struct.unpack("<I", d)[0]
            out[n] = []
        out[n].append((tag, level, d))
    return out


# -- the HWPX form 한글 2024 writes: seven parameters [관찰, public description] --------------------------------------


def hwpx_xml(data: bytes) -> str:
    from helpers import read_part

    return read_part(data, "Contents/section0.xml").decode()


def test_hwp_to_hwpx_writes_the_seven_parameters():
    hwpx, _ = hwp_to_hwpx(with_memos(THREE))
    xml = hwpx_xml(hwpx)
    assert xml.count('<hp:parameters cnt="7"') == 3
    assert "<hp:stringParam name=\"Command\">MEMO/65535/1/3342074896/31088774/user/\\;;<" in xml
    assert '<hp:stringParam name="ID">memo1<' in xml and '<hp:integerParam name="Number">3<' in xml
    assert '<hp:stringParam name="MemoShapeIDRef">65535<' in xml
    assert '<hp:stringParam name="CreateDateTime">2024-02-16T12:18:14Z<' in xml  # local time, the Z is not UTC
    assert '<hp:stringParam name="CreateDateTime"/>' in xml or '<hp:stringParam name="CreateDateTime"></hp:stringParam>' in xml  # memo 3 has no time


def test_hwpx_memos_read_from_the_command_first_and_from_the_old_form(server, tmp_path):
    hwpx, _ = hwp_to_hwpx(with_memos(THREE[:1]))
    path = tmp_path / "a.hwpx"
    path.write_bytes(hwpx)
    doc = open_doc(server, path)
    assert [(f["author"], f["date"]) for f in memos(doc["model"])] == [("user", SAMPLE_DATE)]
    save(server, doc, doc["model"])
    assert path.read_bytes() == hwpx  # unchanged
    # the old four-parameter form with an empty Command, and a Command that disagrees with the parameters
    from helpers import read_part  # noqa: F401
    import re
    import zipfile
    import io

    def rewrite(sub) -> bytes:
        src, out = zipfile.ZipFile(io.BytesIO(hwpx)), io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for item in src.infolist():
                data = src.read(item.filename)
                if item.filename == "Contents/section0.xml":
                    data = sub(data.decode()).encode()
                z.writestr(item, data, compress_type=item.compress_type)
        return out.getvalue()

    old = rewrite(lambda x: re.sub(r'<hp:parameters cnt="7".*?</hp:parameters>',
                                   '<hp:parameters cnt="4" name=""><hp:integerParam name="Prop">0</hp:integerParam>'
                                   '<hp:stringParam name="Command"/><hp:stringParam name="Author">옛</hp:stringParam>'
                                   '<hp:stringParam name="CreateDateTime">2026-12-03 14:05</hp:stringParam></hp:parameters>', x, flags=re.S))
    p2 = tmp_path / "b.hwpx"
    p2.write_bytes(old)
    d2 = open_doc(server, p2)
    assert [(f["author"], f["date"]) for f in memos(d2["model"])] == [("옛", "2026-12-03 14:05")]
    save(server, d2, d2["model"])
    assert p2.read_bytes() == old
    disagree = rewrite(lambda x: x.replace('name="Author">user<', 'name="Author">다른<'))
    p3 = tmp_path / "c.hwpx"
    p3.write_bytes(disagree)
    assert memos(open_doc(server, p3)["model"])[0]["author"] == "user"
    # HWPX -> HWP takes the Command's time and author
    assert validate_hwp(hwpx_to_hwp(disagree)) == []
    back = load(hwpx_to_hwp(disagree)).export()
    assert [(f["author"], f["date"]) for f in memos(back)] == [("user", SAMPLE_DATE)]
    # editing the author in the 7-parameter form keeps the number and the time
    model = copy.deepcopy(doc["model"])
    memos(model)[0]["author"] = "새"
    save(server, doc, model)
    xml = hwpx_xml(path.read_bytes())
    assert "MEMO/65535/1/3342074896/31088774/새/\\;;" in xml and 'name="Author">새<' in xml
    assert 'name="CreateDateTime">2024-02-16T12:18:14Z<' in xml


def test_a_second_new_memo_in_hwpx_gets_the_next_number(server, tmp_path):
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    items = memo_items("하나", "a", "2026-12-03 14:05", "m1", "글") + memo_items("둘", "b", "", "m2", "다른")
    save(server, doc, with_items(doc["model"], items))
    xml = hwpx_xml(path.read_bytes())
    assert '<hp:integerParam name="Number">1<' in xml and '<hp:integerParam name="Number">2<' in xml
    assert '<hp:stringParam name="ID">memo2<' in xml
