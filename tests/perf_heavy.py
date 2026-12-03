"""Heavy benchmark documents (OPENDOCS_HWP_PERF=1, tests/perf_bench.py): `build_case(name, fmt, scale)`.

Library features (paragraphs, tables, pictures, footnotes) come from HwpxDocument; the rest (shapes, equations,
fields, tracked changes, memos, nested tables) is put in with the editor's own new-control protocol (export the
model, add `tmp` items, apply), so the file is what the editor itself would save. `scale` shrinks every count
(the fast tests use a small one).
"""

from __future__ import annotations

from opendocs_hwp import HwpxDocument
from perf_docs import build, png, sentence

CASES = {
    "mixed1000": "1000 pages of mixed text",
    "tables300": "300 tables of 10x10",
    "bigtable": "one 200x20 table over many pages",
    "nested": "tables inside table cells",
    "pics200": "200 pictures",
    "shapes300": "300 shapes and text boxes",
    "notes500": "500 footnotes",
    "eq2000": "2000 equations",
    "fields": "bookmarks, hyperlinks, click-here fields",
    "longpara": "one 50,000-character paragraph",
    "tracked": "tracked changes and memos",
    "sections20": "20 sections of 25 pages (a save after one edit touches one section)",
}

_POS = {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT", "vertOffset": 0,
        "horzOffset": 0, "flowWithText": True, "textWrap": "TOP_AND_BOTTOM"}


def _para(text: str = "", tmp: str | None = None) -> dict:
    return {"tmp": tmp, "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0,
            "items": [{"t": text, "cs": 0}] if text else []}


def _equation(k: int) -> dict:
    return {"tmp": f"eq{k}", "cs": 0, "kind": "equation", "inline": True, "width": 2400, "height": 3200, "zOrder": 0,
            "outMargin": [56, 56, 0, 0], "pos": dict(_POS),
            "eq": {"script": "{a+%d} over {b} + sqrt {x}" % k, "size": 1100, "color": "#000000", "lineMode": "CHAR",
                   "baseLine": 61}}


def _shape(k: int) -> dict:
    w, h = 6000, 2400
    shape = {"type": "rect", "orig": [w, h], "m": [1, 0, 0, 0, 1, 0],
             "line": {"color": "#000000", "width": 33, "style": "SOLID"},
             "fill": {"color": "#EEEEFF"}, "box": [0, 0, w, h], "radius": 0}
    it = {"tmp": f"sh{k}", "cs": 0, "kind": "shape", "inline": True, "width": w, "height": h, "zOrder": 0,
          "outMargin": [0, 0, 0, 0], "pos": dict(_POS), "shape": shape}
    if k % 2 == 0:  # text box
        shape["text"] = {"list": 0, "margin": [283, 283, 283, 283]}
        it["lists"] = [{"tmp": f"sh{k}l", "vAlign": "CENTER", "paragraphs": [_para(f"글상자 {k}", f"sh{k}p")]}]
    return it


def _table(rows: int, cols: int, border_fill, prefix: str, inner=None) -> dict:
    width = 9000 // cols * cols
    cells = []
    for r in range(rows):
        for c in range(cols):
            k = r * cols + c
            p = _para(f"{r}{c}", f"{prefix}p{k}")
            if inner is not None and k == 0:
                p["items"] = [inner]
            cells.append({"tmp": f"{prefix}c{k}", "row": r, "col": c, "rowSpan": 1, "colSpan": 1, "width": width // cols,
                          "height": 282, "margin": None, "borderFill": border_fill, "vAlign": "CENTER", "header": False,
                          "paragraphs": [p]})
    return {"tmp": f"{prefix}t", "cs": 0, "kind": "table", "rows": rows, "cols": cols, "width": width,
            "height": 282 * rows, "inline": False, "zOrder": 0, "cellSpacing": 0, "inMargin": [510, 510, 141, 141],
            "borderFill": border_fill, "pageBreak": "CELL", "repeatHeader": False, "pos": dict(_POS),
            "outMargin": [283, 283, 283, 283], "lists": cells}


def _mark(name: str, tc: int, tmp: str) -> dict:
    return {"tmp": tmp, "kind": "marker", "name": name, "tc": tc, "id": tc, "paraend": 0, "cs": 0}


def _inject(data: bytes, edit) -> bytes:
    from opendocs_hwp.app.server import load
    ad = load(data)
    model = ad.export()
    edit(model)
    ad.apply(model)
    return ad.to_bytes()


def build_case(name: str, fmt: str = "hwpx", scale: float = 1.0) -> bytes:
    n = lambda v: max(int(v * scale), 2)  # noqa: E731
    if name == "mixed1000":
        return build(n(1000), fmt=fmt)
    doc = HwpxDocument()
    edit = None
    if name == "tables300":
        for k in range(n(300)):
            doc.add_paragraph(sentence(k, 12))
            doc.add_table(10, 10, data=[[f"{k}-{r}{c}" for c in range(10)] for r in range(10)])
    elif name == "bigtable":
        doc.add_paragraph("큰 표")
        doc.add_table(n(200), 20, data=[[sentence(r * 20 + c, 2) for c in range(20)] for r in range(n(200))],
                      header_rows=1)
        doc.add_paragraph("끝")
    elif name == "pics200":
        img = png()
        for k in range(n(200)):
            doc.add_paragraph(sentence(k, 10))
            doc.add_picture(img, width=6000, align="center")
    elif name == "notes500":
        for k in range(n(500)):
            p = doc.add_paragraph(sentence(k, 20))
            p.add_footnote(f"각주 {k} " + sentence(k, 6))
    elif name == "sections20":
        for sec in range(n(20)):
            if sec:
                doc.add_section()
            for k in range(n(180)):
                doc.add_paragraph(sentence(sec * 1000 + k, 16))
    elif name == "longpara":
        text = " ".join(sentence(k, 8) for k in range(1200))[:50000]
        doc.add_paragraph("앞 문단")
        doc.add_paragraph(text)
        doc.add_paragraph("뒤 문단")
    else:
        for k in range(n(400) if name == "eq2000" else n(300)):
            doc.add_paragraph(sentence(k, 16))

        def edit(model):
            paras = model["sections"][0]["paragraphs"]
            body = [p for p in paras if p.get("key") and any("t" in i for i in p["items"])]
            bf = next(iter(model.get("borderFills") or {1: 1}))
            if name == "eq2000":
                for k in range(n(2000)):
                    p = body[k % len(body)]
                    p["items"].append(_equation(k))
                    p["items"].append({"t": " 식 ", "cs": 0})
            elif name == "shapes300":
                for k in range(n(300)):
                    body[k % len(body)]["items"].append(_shape(k))
            elif name == "nested":
                for k in range(n(60)):
                    outer = _table(3, 3, bf, f"o{k}", inner=_table(3, 3, bf, f"i{k}"))
                    host = _para("", f"host{k}")
                    host["items"] = [outer]
                    paras.insert(1 + k * 3, host)
            elif name == "fields":
                for k in range(n(900)):
                    p = body[k % len(body)]
                    t = f"f{k}"
                    end = {"tmp": t + "e", "cs": 0, "kind": "fieldEnd", "begin": t}
                    if k % 3 == 0:
                        p["items"] += [{"tmp": t, "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK",
                                        "target": f"https://example.com/{k}", "name": ""}, {"t": f"링크{k}", "cs": 0}, end]
                    elif k % 3 == 1:
                        p["items"].append({"tmp": t, "cs": 0, "kind": "bookmark", "name": f"bm{k}"})
                    else:
                        p["items"] += [{"tmp": t, "cs": 0, "kind": "fieldBegin", "fieldType": "CLICK_HERE", "guide": "입력",
                                        "memo": "", "name": "", "dirty": False}, {"t": "입력", "cs": 0}, end]
            elif name == "tracked":
                tr = model.setdefault("track", {"authors": [], "changes": []})
                tr["authors"] += [{"id": 0, "name": "홍길동", "mark": 1}, {"id": 1, "name": "김철수", "mark": 1}]
                for k in range(n(400)):
                    p = body[k % len(body)]
                    tc = k + 1
                    tr["changes"].append({"id": tc, "type": "Insert" if k % 2 else "Delete", "date": "2026-12-03T01:02:03Z",
                                          "author": 1 + k % 2, "hide": 0})
                    b, e = ("insertBegin", "insertEnd") if k % 2 else ("deleteBegin", "deleteEnd")
                    p["items"] += [_mark(b, tc, f"t{k}a"), {"t": f"변경 {k}", "cs": 0}, _mark(e, tc, f"t{k}b")]
                for k in range(n(200)):
                    p = body[(k * 2) % len(body)]
                    t = f"m{k}"
                    p["items"] += [{"tmp": t, "cs": 0, "kind": "fieldBegin", "fieldType": "MEMO", "name": "",
                                    "author": "홍길동", "date": "2026-12-03 14:05",
                                    "lists": [{"tmp": t + "l", "vAlign": "TOP", "paragraphs": [_para(f"메모 {k}", t + "p")]}]},
                                   {"t": "메모대상", "cs": 0}, {"tmp": t + "e", "cs": 0, "kind": "fieldEnd", "begin": t}]
    data = doc.to_hwp_bytes() if fmt == "hwp" else doc.to_bytes()
    return _inject(data, edit) if edit else data
