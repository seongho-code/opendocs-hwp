"""A document with one of every kind of object, made through the editor's own save, for the paste tests."""

from __future__ import annotations

from fuzz_lib import png
from test_editor_draw3 import draw
from test_editor_equations import new_equation
from test_editor_forms import new_form
from test_editor_furniture import note
from test_editor_objects import new_shape
from test_editor_ole import new_chart, oles_of
from test_editor_oleobj import XLSX, new_object, post_object
from test_editor_pictures import make_file, new_picture, upload
from test_editor_tables import new_table, open_doc, para, save

KINDS = ("table", "picture", "shape", "equation", "ole", "form", "footnote", "endnote")


def walk(paragraphs):
    """Every control below the paragraphs, outermost first."""
    for p in paragraphs:
        for it in p["items"]:
            if "t" in it:
                continue
            yield it
            for lst in it.get("lists", ()):
                yield from walk(lst["paragraphs"])


def controls(model: dict) -> list[dict]:
    return [it for s in model["sections"] for it in walk(s["paragraphs"])]


def text_of(paragraphs) -> str:
    return "|".join("".join(i.get("t", "") for i in p["items"]) for p in paragraphs)


def host(tmp: str, *items: dict) -> dict:
    p = para("", tmp)
    p["items"] = list(items)
    return p


def rich_doc(server, tmp_path, hwp: bool, name: str = "rich"):
    """(path, the document's answer after saving): body paragraphs 1.. hold, in order, a table (a picture and a footnote in
    its first cell, a caption), an equation, a chart, an embedded object, two form objects, a footnote and an endnote, a
    text box, a picture, and two rectangles with a connect line between them."""
    path = make_file(tmp_path, hwp, name)
    doc = open_doc(server, path)
    model = doc["model"]
    src = upload(server, doc["id"], png(40, 20))[1]["id"]
    obj = post_object(server, doc["id"], XLSX)[1]
    border = max(int(k) for k in model["borderFills"])
    table = new_table(2, 2, border)
    table["inline"] = True
    table["tid"] = 7000001
    table["lists"][0]["paragraphs"][0]["items"] += [new_picture(src, 2000, 1000, "cellpic"), note("footnote", "칸 각주", "cellnote")]
    table["caption"] = {"side": "BOTTOM", "width": 8504, "gap": 850, "list": len(table["lists"])}
    table["lists"].append({"tmp": "cap", "caption": True, "vAlign": "TOP", "paragraphs": [para("표 설명", "capp")]})
    a, b = (new_shape("rect", t, 4000, 3000) for t in ("ra", "rb"))
    a["oid"], b["oid"] = 4001, 4002
    line = draw("connectLine", "conn", width=3000, height=0, points=[[0, 0], [3000, 0]],
                start={"ref": 4001, "idx": 3}, end={"ref": 4002, "idx": 1})
    line["oid"] = 4003
    paras = [
        host("h-table", table),
        host("h-eq", new_equation()),
        host("h-chart", new_chart(width=20000, height=12000)),
        host("h-ole", new_object(obj)),
        host("h-form", new_form("check", "f1", name="CheckBox1", caption="동의"), new_form("edit", "f2", name="Edit1", text="값")),
        host("h-note", {"t": "각주", "cs": 0}, note("footnote", "본문 각주", "n1", 2), note("endnote", "미주 글", "e1")),
        host("h-box", new_shape("textbox", "tb", 12000, 5000, inline=True)),
        host("h-pic", new_picture(src, 4000, 2000, "bodypic")),
        host("h-conn", a, b, line),
    ]
    model["sections"][0]["paragraphs"][1:1] = paras
    save(server, doc, model)
    return path, doc
