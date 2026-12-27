"""Random valid edits of the features of waves 7-8 (see fuzz_lib.py / fuzz_ops.py for the setting): memos, 덧말,
글자 겹치기, 바탕쪽, 각주/미주 모양, numbering and bullet definitions, form objects, computed fields (날짜, 쪽 번호
쓰기 ... 계산식, 상호 참조), 메일 머지 fields, 찾아보기 marks the drop cap of a text box and
linked text boxes (글상자 연결). Each op is
``op(client, rng) -> bool`` like those of fuzz_ops.py and builds what the editor builds (the new-control protocol of
docs/editor-notes.md), so a save of its result must be accepted, validate, and reopen to the same model."""

from __future__ import annotations

import collections
import copy
import random

from fuzz_lib import POS, Client, para, replace_in_para, walk_items
from fuzz_ops import insert_inline, new_shape_item, pick_offset, pick_para
from opendocs_hwp import dropcap
from opendocs_hwp.app.common import NUM_FORMATS

# -- helpers ---------------------------------------------------------------------------------------------------------


def words(rng: random.Random, limit: int = 10) -> str:
    """Plain text of printable characters (what a field value, a name or a note may hold)."""
    return "".join(rng.choice("가나다라마바사abcXYZ 0123456789-_.") for _ in range(rng.randint(1, limit))).strip() or "값"


def text_para(c: Client, rng: random.Random, limit: int = 8) -> dict:
    return para(words(rng, limit), c.tmp())


def is_hwp(c: Client) -> bool:
    return c.format == "hwp"


# -- 메모 ------------------------------------------------------------------------------------------------------------


def op_new_memo(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng, no_zone=True)
    if not got:
        return False
    paragraphs, i, _o = got
    p = paragraphs[i]
    off = pick_offset(rng, p)
    cs = 0
    b = c.tmp()
    date = rng.choice(["", "2026-12-03 00:00", "2026-12-03 14:05", "2026-01-31 00:00:59"])
    begin = {"tmp": b, "cs": cs, "kind": "fieldBegin", "fieldType": "MEMO", "name": "",
             "author": rng.choice(["", "홍길동", "a b", "x" * 64]), "date": date,
             "lists": [{"tmp": c.tmp(), "vAlign": "TOP",
                        "paragraphs": [text_para(c, rng) for _ in range(rng.randint(1, 3))]}]}
    anchor = [{"t": words(rng, 5), "cs": cs}] if rng.random() < 0.8 else []
    end = {"tmp": c.tmp(), "cs": cs, "kind": "fieldEnd", "begin": b}
    paragraphs[i] = replace_in_para(p, off, off, [begin, *anchor, end])
    return True


def op_edit_memo(c: Client, rng: random.Random) -> bool:
    memos = [it for it in walk_items(c.model) if it.get("kind") == "fieldBegin" and it.get("fieldType") == "MEMO"
             and "c" in it]
    if not memos:
        return False
    m = rng.choice(memos)
    what = rng.choice(["author", "date", "text"])
    if what == "author":
        m["author"] = rng.choice(["김철수", "", "q"])
    elif what == "date":
        m["date"] = rng.choice(["", "2027-02-03 10:11", "2026-12-03 00:00"])
    else:
        lst = m["lists"][0]["paragraphs"]
        k = rng.randrange(len(lst))
        lst[k] = {**lst[k], "items": [{"t": words(rng, 6), "cs": 0}]}
    return True


# -- 덧말, 글자 겹치기 --------------------------------------------------------------------------------------------------


def op_new_dutmal(c: Client, rng: random.Random) -> bool:
    d = {"main": words(rng, 5), "sub": words(rng, 5), "pos": rng.choice(["TOP", "BOTTOM", "CENTER"]),
         "align": rng.choice(["JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE"]),
         "ratio": rng.choice([0, 50, 100, 200]), "option": rng.choice([0, 1, 7]), "style": 0}
    return insert_inline(c, rng, lambda cs: {"tmp": c.tmp(), "cs": cs, "kind": "dutmal", "inline": True, "dutmal": d},
                         no_zone=True)


def op_new_compose(c: Client, rng: random.Random) -> bool:
    cp = {"text": "".join(rng.choice("가나다①Ab") for _ in range(rng.randint(1, 4))),
          "frame": rng.choice(["CHAR", "SHAPE_CIRCLE", "SHAPE_REVERSAL_RECTANGLE", "SHAPE_TRIANGLE", "SHAPE_RHOMBUS"]),
          "spread": rng.random() < 0.5, "size": rng.choice([-3, 0, 5, -128, 127])}
    return insert_inline(c, rng, lambda cs: {"tmp": c.tmp(), "cs": cs, "kind": "compose", "inline": True, "compose": cp},
                         no_zone=True)


def op_edit_textobj(c: Client, rng: random.Random) -> bool:
    objs = [it for it in walk_items(c.model) if it.get("kind") in ("dutmal", "compose") and "c" in it]
    if not objs:
        return False
    it = rng.choice(objs)
    if it["kind"] == "dutmal":
        d = it["dutmal"]
        key = rng.choice(["main", "sub", "pos", "align", "ratio"])
        d[key] = {"main": words(rng, 4), "sub": words(rng, 4), "pos": rng.choice(["TOP", "BOTTOM", "CENTER"]),
                  "align": rng.choice(["LEFT", "CENTER"]), "ratio": rng.choice([0, 80, 150])}[key]
    else:
        d = it["compose"]
        key = rng.choice(["text", "frame", "spread", "size"])
        d[key] = {"text": "".join(rng.choice("가나다") for _ in range(rng.randint(1, 5))),
                  "frame": rng.choice(["CHAR", "SHAPE_CIRCLE"]), "spread": not d.get("spread"),
                  "size": rng.choice([-3, 2])}[key]
    return True


# -- 바탕쪽, 각주/미주 모양 ----------------------------------------------------------------------------------------------


def op_master_page(c: Client, rng: random.Random) -> bool:
    sec = rng.choice(c.model["sections"])
    masters = sec.setdefault("masterPages", [])
    what = rng.choice(["add", "add", "edit", "delete", "flags", "shape"])
    if what == "add":
        free = [t for t in ("BOTH", "ODD", "EVEN") if t not in [m["type"] for m in masters]]
        if not free:
            return False
        flags = not is_hwp(c)  # HWP 5.0 has nowhere to keep 겹치기/본문 앞 (docs: 바탕쪽)
        masters.append({"tmp": c.tmp(), "type": rng.choice(free), "pageNumber": 0,
                        "pageDuplicate": flags and rng.random() < 0.3, "pageFront": flags and rng.random() < 0.3,
                        "paragraphs": [text_para(c, rng), para("", c.tmp())]})
        return True
    if not masters:
        return False
    mp = rng.choice(masters)
    if what == "edit":
        k = rng.randrange(len(mp["paragraphs"]))
        mp["paragraphs"][k] = {**mp["paragraphs"][k], "items": [{"t": words(rng, 8), "cs": 0}]}
    elif what == "delete":
        masters.remove(mp)
    elif what == "flags":
        if is_hwp(c):
            return False
        mp["pageFront"] = not mp.get("pageFront")
        mp["pageDuplicate"] = not mp.get("pageDuplicate")
    else:
        item = new_shape_item(c, rng, 0)
        item["pos"]["horzOffset"] = 500
        mp["paragraphs"][0]["items"].append(item)
    return True


def op_note_shape(c: Client, rng: random.Random) -> bool:
    sec = rng.choice(c.model["sections"])
    shapes = sec.get("noteShapes")
    if not shapes:
        return False
    kind = rng.choice(["footnote", "endnote"])
    s = shapes[kind]
    key = rng.choice(["format", "prefix", "suffix", "sup", "start", "numbering", "beneath", "lineLength", "lineType",
                      "lineWidth", "lineColor", "above", "below", "between", "place"])
    places = {"footnote": ["EACH_COLUMN", "MERGED_COLUMN", "RIGHT_MOST_COLUMN"],
              "endnote": ["END_OF_DOCUMENT", "END_OF_SECTION"]}[kind]
    s[key] = {"format": rng.choice(NUM_FORMATS[:16]), "prefix": rng.choice(["", "(", "["]),
              "suffix": rng.choice(["", ")", "]", "."]), "sup": not s["sup"], "start": rng.choice([1, 3, 10]),
              "numbering": rng.choice(["CONTINUOUS", "ON_SECTION"] + (["ON_PAGE"] if kind == "footnote" else [])),
              "beneath": not s["beneath"], "lineLength": rng.choice([-1, 0, 5000, 14692344]),
              "lineType": rng.choice(["SOLID", "DASH", "DOT"]), "lineWidth": rng.choice(["0.12 mm", "0.5 mm", "1.0 mm"]),
              "lineColor": rng.choice(["#000000", "#ff0000"]), "above": rng.choice([0, 850, 2000]),
              "below": rng.choice([0, 567]), "between": rng.choice([0, 283, 1000]), "place": rng.choice(places)}[key]
    if rng.random() < 0.3:
        sec["pageStart"] = rng.choice([0, 1, 5, 100])
    return True


# -- numbering, bullets ----------------------------------------------------------------------------------------------


def _level(k: int, rng: random.Random) -> dict:
    return {"level": k, "start": rng.choice([0, 1, 3]), "align": rng.choice(["LEFT", "CENTER", "RIGHT"]),
            "numFormat": rng.choice(NUM_FORMATS[:16]), "format": rng.choice(["^%d.", "^%d)", "제^%d장", "(^%d)"]) % k,
            "textOffset": rng.choice([0, 50, 200]), "textOffsetPercent": rng.random() < 0.5,
            "autoIndent": rng.random() < 0.5, "widthAdjust": rng.choice([0, 300, -100]),
            "useInstWidth": rng.random() < 0.5, "charShape": None}


def _use_heading(c: Client, rng: random.Random, kind: str, ident: int) -> None:
    got = pick_para(c, rng, body_only=True)
    if not got:
        return
    paragraphs, i, _o = got
    shapes = c.model["paraShapes"]
    base = paragraphs[i]["ps"]
    pid = len(shapes)
    shapes.append({**copy.deepcopy(shapes[base]), "id": pid, "base": base,
                   "heading": {"type": kind, "id": ident, "level": rng.randrange(3)}})
    paragraphs[i] = {**paragraphs[i], "ps": pid}


def op_numbering(c: Client, rng: random.Random) -> bool:
    nums = c.model["numberings"]
    what = rng.choice(["new", "edit", "edit", "use"])
    if what == "new":
        ident = max([int(k) for k in nums] + [0]) + 1
        nums[str(ident)] = {"id": ident, "start": rng.choice([0, 1]),
                            "levels": [_level(k, rng) for k in range(1, rng.randint(2, 7) + 1)]}
        _use_heading(c, rng, "NUMBER", ident)
        return True
    if not nums:
        return False
    d = nums[rng.choice(list(nums))]
    if what == "use":
        _use_heading(c, rng, rng.choice(["NUMBER", "OUTLINE"]), d["id"])
        return True
    lv = rng.choice(d["levels"])
    key = rng.choice(["format", "numFormat", "align", "textOffset", "start", "widthAdjust", "useInstWidth"])
    lv[key] = {"format": f"<^{lv['level']}>", "numFormat": rng.choice(NUM_FORMATS[:16]),
               "align": rng.choice(["LEFT", "RIGHT"]), "textOffset": rng.choice([10, 90]), "start": rng.choice([1, 2]),
               "widthAdjust": rng.choice([0, 100]), "useInstWidth": not lv["useInstWidth"]}[key]
    return True


def op_bullet(c: Client, rng: random.Random) -> bool:
    bullets = c.model["bullets"]
    if bullets and rng.random() < 0.5:
        b = bullets[rng.choice(list(bullets))]
        b["char"] = rng.choice(["●", "■", "※", "★"])
        b["checkedChar"] = rng.choice(["", "✔"])
        return True
    ident = max([int(k) for k in bullets] + [0]) + 1
    bullets[str(ident)] = {"id": ident, "char": rng.choice(["●", "◆", "-", "☞"]), "checkedChar": rng.choice(["", "✔"]),
                           "src": None, "align": "LEFT", "textOffset": 50, "textOffsetPercent": True,
                           "autoIndent": True, "widthAdjust": 0, "useInstWidth": False, "charShape": None}
    _use_heading(c, rng, "BULLET", ident)
    return True


# -- 양식 개체 -----------------------------------------------------------------------------------------------------------

FORMS = [("check", {"caption": "동의", "value": "CHECKED"}), ("radio", {"caption": "남", "radioGroupName": "g"}),
         ("button", {"caption": "보내기"}), ("edit", {"text": "홍길동"}),
         ("combo", {"items": [{"text": "서울", "value": "s"}, {"text": "부산", "value": "b"}], "selected": "b"}),
         ("list", {"items": [{"text": "a", "value": "1"}], "selected": "1"}),
         ("scroll", {"value": 30, "min": 0, "max": 100, "scrollType": "HORIZONTAL"})]


def op_new_form(c: Client, rng: random.Random) -> bool:
    # HWP 5.0 does not get scroll bars (한글 rejects the guessed encoding; the writer refuses with a 400)
    kind, fields = rng.choice([f for f in FORMS if not (is_hwp(c) and f[0] == "scroll")])
    n = rng.randint(0, 9999)

    def make(cs):
        return {"tmp": c.tmp(), "cs": cs, "kind": "form", "form": kind, "inline": True, "zOrder": 0,
                "outMargin": [0, 0, 0, 0], "pos": dict(POS), "width": rng.choice([5000, 9000]),
                "height": rng.choice([1984, 3000]), "name": f"F{n}", **copy.deepcopy(fields)}

    return insert_inline(c, rng, make, no_zone=True)


def op_edit_form(c: Client, rng: random.Random) -> bool:
    fs = [it for it in walk_items(c.model) if it.get("kind") == "form" and "c" in it]
    if not fs:
        return False
    f = rng.choice(fs)
    kind = f["form"]
    opts = ["enabled", "name", "width"]
    if kind in ("check", "radio"):
        opts += ["caption", "value"]
    if kind == "button":
        opts.append("caption")
    if kind == "edit":
        opts.append("text")
    if kind in ("combo", "list"):
        opts.append("items")
    if kind == "scroll":
        opts += ["value", "max"]
    key = rng.choice(opts)
    if key == "enabled":
        f[key] = not f.get("enabled", True)
    elif key == "name":
        f[key] = f"N{rng.randint(0, 9999)}"
    elif key == "width":
        f[key] = rng.choice([4000, 8000])
    elif key == "caption":
        f[key] = words(rng, 6)
    elif key == "value":
        f[key] = rng.randint(0, 100) if kind == "scroll" else rng.choice(["CHECKED", "UNCHECKED"])
    elif key == "text":
        f[key] = words(rng, 10)
    elif key == "items":
        f[key] = [{"text": words(rng, 4), "value": str(k)} for k in range(rng.randint(0, 4))]
        f["selected"] = f[key][0]["value"] if f[key] else ""
    else:
        f[key] = rng.choice([50, 200])
    return True


# -- fields: computed, merge, index marks ------------------------------------------------------------------------------

XREF = "Crossref:set:92:Kind:wstring:5:table Target:wstring:10:_Ref000001 Show:wstring:6:number "
COMPUTED = [("DATE", "yyyy년 M월 d일 dddd", "2026년 12월 3일 목요일"), ("DOC_DATE", "created:yyyy-MM-dd", "2026-01-02"),
            ("PATH", "$path", "/tmp/a.hwpx"), ("SUMMERY", "$author", "홍길동"), ("USER_INFO", "$username", "김철수"),
            ("FORMULA", "=SUM(A1:A3);#,##0.00", "1,234.50"), ("FORMULA", "=(1+2)*3", "9"), ("CROSSREF", XREF, "표 3")]


def _new_field(c: Client, rng: random.Random, begin: dict, shown: str) -> bool:
    got = pick_para(c, rng, no_zone=True)
    if not got:
        return False
    paragraphs, i, _o = got
    p = paragraphs[i]
    off = pick_offset(rng, p)
    b = c.tmp()
    items = [{**begin, "tmp": b, "cs": 0, "kind": "fieldBegin"}, {"t": shown, "cs": 0},
             {"tmp": c.tmp(), "cs": 0, "kind": "fieldEnd", "begin": b}]
    paragraphs[i] = replace_in_para(p, off, off, items)
    return True


def op_new_computed_field(c: Client, rng: random.Random) -> bool:
    ftype, command, value = rng.choice(COMPUTED)
    return _new_field(c, rng, {"fieldType": ftype, "command": command, "name": ""}, value)


def op_edit_computed_field(c: Client, rng: random.Random) -> bool:
    fs = [it for it in walk_items(c.model) if it.get("kind") == "fieldBegin" and it.get("fieldType") in
          ("DATE", "DOC_DATE", "PATH", "SUMMERY", "USER_INFO", "FORMULA") and "c" in it]
    if not fs:
        return False
    f = rng.choice(fs)
    f["command"] = {"FORMULA": "=AVG(A1:B2)", "SUMMERY": "$title", "USER_INFO": "$company"}.get(
        f["fieldType"], "yyyy-MM-dd")
    return True


def op_new_mailmerge(c: Client, rng: random.Random) -> bool:
    name = rng.choice(["이름", "회사", "금액", "a b", "x" * 100, "필드 " + words(rng, 5), "1"])
    return _new_field(c, rng, {"fieldType": "MAILMERGE", "name": name}, "{{" + name + "}}")


def op_edit_mailmerge(c: Client, rng: random.Random) -> bool:
    fs = [it for it in walk_items(c.model) if it.get("kind") == "fieldBegin" and it.get("fieldType") == "MAILMERGE"
          and "c" in it]
    if not fs:
        return False
    rng.choice(fs)["name"] = rng.choice(["새 이름", "성명", "주소 2"])
    return True


def op_new_index_mark(c: Client, rng: random.Random) -> bool:
    first, second = words(rng, 8), rng.choice(["", words(rng, 6)])
    return insert_inline(c, rng, lambda cs: {"tmp": c.tmp(), "cs": cs, "kind": "indexMark", "first": first,
                                             "second": second}, no_zone=True)


def op_edit_index_mark(c: Client, rng: random.Random) -> bool:
    ms = [it for it in walk_items(c.model) if it.get("kind") == "indexMark" and "c" in it]
    if not ms:
        return False
    m = rng.choice(ms)
    m["first"], m["second"] = words(rng, 8), rng.choice(["", "하위"])
    return True


# -- 문단 첫 글자 장식 -------------------------------------------------------------------------------------------------------


def op_drop_cap(c: Client, rng: random.Random) -> bool:
    """A new text box with a drop cap. (The style of a known box is not editable: the editor takes the box away and
    makes a new one, see docs 문단 첫 글자 장식.)"""
    made = []

    def make(cs):
        item = new_shape_item(c, rng, cs)
        while not item["shape"].get("text"):
            item = new_shape_item(c, rng, cs)
        item["dropcap"] = rng.choice(list(dropcap.DROPCAPS))
        made.append(item)
        return item

    return insert_inline(c, rng, make, no_zone=True)


# -- 동영상 ----------------------------------------------------------------------------------------------------------------


def op_new_video(c: Client, rng: random.Random) -> bool:
    """A new video (a local file of any accepted format with or without a poster, or a web address), inline or floating."""
    import video_lib
    from fuzz_lib import png

    spec: dict
    if rng.random() < 0.7:
        fmt = rng.choice(["mp4", "mp4", "webm", "avi", "wmv", "mov"])
        data = video_lib.tiny_mp4(frames=rng.randint(1, 3)) if fmt == "mp4" else video_lib.fake(fmt)
        spec = {"type": "local", "file": c.doc.adapter.uploads.add_video(data).id, "poster": None}
    else:
        spec = {"type": "web", "tag": rng.choice(["https://example.com/v/%d" % rng.randint(1, 99),
                                                  '<iframe src="https://player.example.org/x?id=%d"></iframe>' % rng.randint(1, 9)]),
                "poster": None}
    if rng.random() < 0.5:
        spec["poster"] = c.doc.adapter.uploads.add(png(rng.randint(4, 30), rng.randint(4, 30), rng.randint(0, 99))).id
    inline = rng.random() < 0.6
    w, h = rng.choice([(8000, 4500), (16000, 9000)])

    def make(cs):
        return {"tmp": c.tmp(), "cs": cs, "kind": "ole", "inline": inline, "width": w, "height": h, "zOrder": 0,
                "outMargin": [0, 0, 0, 0], "className": "동영상", "video": spec,
                "pos": dict(POS, textWrap="SQUARE", horzOffset=500 if not inline else 0)}

    return insert_inline(c, rng, make, no_zone=True)


def op_edit_video(c: Client, rng: random.Random) -> bool:
    """Move and resize a video the file already has."""
    vs = [it for it in walk_items(c.model) if it.get("kind") == "ole" and it.get("video") and "c" in it]
    if not vs:
        return False
    v = rng.choice(vs)
    v["width"], v["height"] = rng.choice([(6000, 3375), (12000, 6750), (v["width"], v["height"])])
    v["inline"] = rng.random() < 0.5
    if not v["inline"]:
        v["pos"] = dict(v["pos"], horzOffset=rng.choice([0, 700, 3000]), vertOffset=rng.choice([0, 400]), textWrap="SQUARE")
    return True


def plain_boxes(c: Client) -> list[dict]:
    return [it for it in walk_items(c.model) if it.get("kind") == "shape" and (it.get("shape") or {}).get("text")
            and not it.get("dropcap") and not it.get("wm") and it.get("lists")]


def op_link_textboxes(c: Client, rng: random.Random) -> bool:
    """글상자 연결: give one box a link to another, emptied, box, as the editor does it (all the text stays first)."""
    boxes = plain_boxes(c)
    if len(boxes) < 2:
        return False
    head, tail = rng.sample(boxes, 2)
    if (head["shape"]["text"].get("link") or {}).get("next") or tail["shape"]["text"].get("link"):
        return False
    lst = tail["lists"][tail["shape"]["text"]["list"]]
    if any(it.get("t") or "t" not in it for p in lst["paragraphs"] for it in p["items"]):
        return False
    top = max((v for b in boxes for v in (b["shape"]["text"].get("link") or {}).values()), default=0)
    own = (head["shape"]["text"].get("link") or {}).get("id") or top + 1
    head["shape"]["text"]["link"] = {"id": own, "next": max(top, own) + 1}
    tail["shape"]["text"]["link"] = {"id": max(top, own) + 1, "next": 0}
    return True


def op_unlink_textbox(c: Client, rng: random.Random) -> bool:
    linked = [b for b in plain_boxes(c) if b["shape"]["text"].get("link")]
    if not linked:
        return False
    del rng.choice(linked)["shape"]["text"]["link"]
    return True


def op_new_empty_textbox(c: Client, rng: random.Random) -> bool:
    """A text box with nothing in it: what a box can be linked to."""
    def make(cs):
        item = new_shape_item(c, rng, cs)
        while "lists" not in item:
            item = new_shape_item(c, rng, cs)
        lst = item["lists"][0]
        lst["paragraphs"] = [para("", c.tmp())]
        return item

    return insert_inline(c, rng, make, no_zone=True)


NEW_OPS = [op_new_empty_textbox, op_link_textboxes, op_unlink_textbox, op_new_video, op_edit_video, op_new_memo, op_edit_memo, op_new_dutmal, op_new_compose, op_edit_textobj, op_master_page, op_note_shape,
           op_numbering, op_bullet, op_new_form, op_edit_form, op_new_computed_field, op_edit_computed_field,
           op_new_mailmerge, op_edit_mailmerge, op_new_index_mark, op_edit_index_mark, op_drop_cap]


def inventory(model: dict) -> collections.Counter:
    """How many of each new control a model holds (what a HWPX <-> HWP conversion must keep)."""
    out: collections.Counter = collections.Counter()
    for it in walk_items(model):
        k = it.get("kind")
        if k == "fieldBegin":
            out["field:" + str(it.get("fieldType"))] += 1
        elif k == "ole" and it.get("video"):
            out["video:" + it["video"]["type"]] += 1
        elif k in ("dutmal", "compose", "form", "indexMark"):
            out[k + (":" + it["form"] if k == "form" else "")] += 1
        elif k == "shape" and it.get("dropcap"):
            out["dropcap"] += 1
    for sec in model["sections"]:  # (HWP 5.0 fills in empty lists before a present master page: not counted)
        out["masters"] += sum(1 for mp in sec.get("masterPages") or [] if any(p["items"] for p in mp["paragraphs"]))
    return out
