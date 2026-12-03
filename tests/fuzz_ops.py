"""Random edit operations on the editor's JSON model (see fuzz_lib.py). Each op is ``op(client, rng) -> bool``
(False when it did not apply to this document) and mutates ``client.model`` the way the browser does."""

from __future__ import annotations

import copy
import random

from fuzz_lib import (
    POS, STICKY, Client, canonical, delete_range, join_paras, para, para_len, png, random_text, replace_in_para, shape_at,
    slice_items, split_para, walk_items, walk_lists,
)

# -- picking places ----------------------------------------------------------------------------------------------


def pick_list(c: Client, rng: random.Random, *, body_only: bool = False, no_zone: bool = False):
    """(paragraphs, owner) of a random paragraph list. ``no_zone`` leaves out headers, footers and notes."""
    lists = walk_lists(c.model)
    if body_only:
        lists = [x for x in lists if x[1] is None]
    if no_zone:
        lists = [x for x in lists if x[1] is None or x[1].get("kind") in ("table", "shape")]
    lists = [x for x in lists if x[0]]
    if not lists:
        return None
    paragraphs, owner, _si = rng.choice(lists)
    return paragraphs, owner


def pick_para(c: Client, rng: random.Random, **kw):
    got = pick_list(c, rng, **kw)
    if got is None:
        return None
    paragraphs, owner = got
    return paragraphs, rng.randrange(len(paragraphs)), owner


def pick_offset(rng: random.Random, p: dict) -> int:
    return canonical(p, rng.randint(0, para_len(p)))


def text_boundary(p: dict, off: int) -> int:
    """Move ``off`` out of the middle of a surrogate pair (the client never places the caret there; here lengths
    count code points, so this is only a safeguard)."""
    return off


# -- text ---------------------------------------------------------------------------------------------------------


def op_insert_text(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    p = paragraphs[i]
    off = pick_offset(rng, p)
    text = random_text(rng)
    paragraphs[i] = replace_in_para(p, off, off, [{"t": text, "cs": shape_at(p, off)}])
    return True


def op_delete_text(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    p = paragraphs[i]
    n = para_len(p)
    if not n:
        return False
    a = rng.randrange(n)
    b = min(n, a + rng.randint(1, 6))
    paragraphs[i] = replace_in_para(p, a, b)
    return True


def op_delete_across(c: Client, rng: random.Random) -> bool:
    """A selection across paragraphs of one list, deleted (joins them)."""
    got = pick_list(c, rng)
    if not got:
        return False
    paragraphs, _owner = got
    if len(paragraphs) < 2:
        return False
    pa = rng.randrange(len(paragraphs) - 1)
    pb = rng.randint(pa + 1, min(len(paragraphs) - 1, pa + 3))
    a = pick_offset(rng, paragraphs[pa])
    b = pick_offset(rng, paragraphs[pb])
    paragraphs[:] = delete_range(paragraphs, pa, a, pb, b)
    return True


def op_enter(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    p = paragraphs[i]
    head, tail = split_para(p, pick_offset(rng, p), c.tmp())
    paragraphs[i:i + 1] = [head, tail]
    return True


def op_backspace_join(c: Client, rng: random.Random) -> bool:
    got = pick_list(c, rng)
    if not got:
        return False
    paragraphs, _owner = got
    if len(paragraphs) < 2:
        return False
    i = rng.randrange(1, len(paragraphs))
    paragraphs[i - 1:i + 1] = [join_paras(paragraphs[i - 1], paragraphs[i])]
    return True


def op_replace_text(c: Client, rng: random.Random) -> bool:
    """Type over a selection (replace [a, b) with new text)."""
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    p = paragraphs[i]
    n = para_len(p)
    a = pick_offset(rng, p)
    b = rng.randint(a, n)
    paragraphs[i] = replace_in_para(p, a, b, [{"t": random_text(rng, 5), "cs": shape_at(p, a)}])
    return True


def op_swap_paragraphs(c: Client, rng: random.Random) -> bool:
    """Move a plain paragraph (no controls) up or down within its list (cut and paste of the whole paragraph)."""
    got = pick_list(c, rng)
    if not got:
        return False
    paragraphs, _owner = got
    plain = [k for k, p in enumerate(paragraphs) if all("t" in it for it in p["items"])]
    if len(plain) < 1 or len(paragraphs) < 2:
        return False
    k = rng.choice(plain)
    j = max(0, min(len(paragraphs) - 1, k + rng.choice((-1, 1))))
    if j == k:
        return False
    other = paragraphs[j]
    if any("t" not in it for it in other["items"]):
        return False
    paragraphs[k], paragraphs[j] = other, paragraphs[k]
    return True


# -- character and paragraph shapes ---------------------------------------------------------------------------------


def new_char_shape(c: Client, rng: random.Random, base: int) -> int:
    shapes = c.model["charShapes"]
    changes = rng.choice([{"bold": True}, {"italic": True}, {"size": rng.choice([800, 1000, 1200, 1800, 2400])},
                          {"color": rng.choice(["#FF0000", "#0000FF", "#00AA00"])}, {"underline": "BOTTOM"},
                          {"strike": True}, {"sup": True}, {"ratio": [90] * 7}, {"spacing": [5] * 7},
                          {"shade": "#FFFF00"}, {"bold": True, "italic": True, "size": 1500}])
    for s in shapes:
        if s.get("base") == base and all(s.get(k) == v for k, v in changes.items()):
            return s["id"]
    new = {**copy.deepcopy(shapes[base]), **changes, "id": len(shapes), "base": base}
    shapes.append(new)
    return new["id"]


def op_set_char(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    p = paragraphs[i]
    n = para_len(p)
    if not n:
        return False
    a = rng.randrange(n)
    b = rng.randint(a + 1, n)
    base = shape_at(p, a)
    new = new_char_shape(c, rng, base)
    items = []
    pos = 0
    for it in p["items"]:
        ln = len(it["t"]) if "t" in it else 1
        s, e = pos, pos + ln
        pos = e
        if "t" not in it or e <= a or s >= b:
            items.append(it if "t" in it or e <= a or s >= b else {**it, "cs": new})
            continue
        if s < a:
            items.append({"t": it["t"][: a - s], "cs": it["cs"]})
        items.append({"t": it["t"][max(a, s) - s: min(b, e) - s], "cs": new})
        if e > b:
            items.append({"t": it["t"][b - s:], "cs": it["cs"]})
    from opendocs_hwp.app.common import merged_items

    paragraphs[i] = {**p, "items": merged_items(items)}
    return True


def op_set_para(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    shapes = c.model["paraShapes"]
    p = paragraphs[i]
    base = p["ps"]
    changes = rng.choice([{"align": rng.choice(["LEFT", "CENTER", "RIGHT", "JUSTIFY"])},
                          {"left": rng.choice([0, 1000, 3000]), "indent": rng.choice([0, -1000, 1000])},
                          {"lineValue": rng.choice([100, 130, 160, 200])},
                          {"before": 300, "after": 300}, {"keepWithNext": True}, {"pageBreakBefore": True},
                          {"right": 800}])
    pid = next((s["id"] for s in shapes if s.get("base") == base and all(s.get(k) == v for k, v in changes.items())), None)
    if pid is None:
        pid = len(shapes)
        shapes.append({**copy.deepcopy(shapes[base]), **changes, "id": pid, "base": base})
    paragraphs[i] = {**p, "ps": pid}
    return True


def op_set_para_flags(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng)
    if not got:
        return False
    paragraphs, i, _owner = got
    flag = rng.choice(["pageBreak", "columnBreak"])
    paragraphs[i] = {**paragraphs[i], flag: not paragraphs[i].get(flag)}
    return True


def op_new_tab_def(c: Client, rng: random.Random) -> bool:
    defs = c.model.get("tabDefs")
    if defs is None:
        return False
    tabs = [{"pos": 2000 * (k + 1), "type": rng.choice(["LEFT", "RIGHT", "CENTER", "DECIMAL"]),
             "leader": rng.choice(["NONE", "DOT", "SOLID"])} for k in range(rng.randint(0, 3))]
    defs.append({"id": len(defs), "autoLeft": rng.random() < 0.3, "autoRight": rng.random() < 0.3, "tabs": tabs})
    got = pick_para(c, rng)
    if got is None:
        return True
    paragraphs, i, _o = got
    shapes = c.model["paraShapes"]
    base = paragraphs[i]["ps"]
    pid = len(shapes)
    shapes.append({**copy.deepcopy(shapes[base]), "tabDef": len(defs) - 1, "id": pid, "base": base})
    paragraphs[i] = {**paragraphs[i], "ps": pid}
    return True


def op_new_style(c: Client, rng: random.Random) -> bool:
    styles = c.model.get("styles")
    if styles is None or not c.model["paraShapes"]:
        return False
    sid = len(styles)
    styles.append({"id": sid, "name": f"스타일{sid}", "engName": f"Style{sid}", "type": "PARA", "next": 0,
                   "paraShape": rng.randrange(len(c.model["paraShapes"])),
                   "charShape": rng.randrange(len(c.model["charShapes"]))})
    got = pick_para(c, rng)
    if got:
        paragraphs, i, _o = got
        paragraphs[i] = {**paragraphs[i], "st": sid}
    return True


def op_set_style(c: Client, rng: random.Random) -> bool:
    styles = c.model.get("styles") or []
    got = pick_para(c, rng)
    if not got or not styles:
        return False
    paragraphs, i, _o = got
    paragraphs[i] = {**paragraphs[i], "st": rng.choice(styles)["id"]}
    return True


# -- inserting controls ----------------------------------------------------------------------------------------------


def insert_inline(c: Client, rng: random.Random, make, **kw) -> bool:
    got = pick_para(c, rng, **kw)
    if not got:
        return False
    paragraphs, i, _owner = got
    p = paragraphs[i]
    off = pick_offset(rng, p)
    item = make(shape_at(p, off))
    paragraphs[i] = replace_in_para(p, off, off, [item])
    return True


def new_table_item(c: Client, rng: random.Random, cs: int, rows: int, cols: int) -> dict:
    bf = rng.choice(list(c.model["borderFills"].keys() or ["1"])) if c.model["borderFills"] else 1
    bf = int(bf)
    width = 9000 // cols * cols
    cells = []
    for r in range(rows):
        for q in range(cols):
            cells.append({"tmp": c.tmp(), "row": r, "col": q, "rowSpan": 1, "colSpan": 1, "width": width // cols,
                          "height": 282, "margin": None, "borderFill": bf, "vAlign": "CENTER", "header": False,
                          "paragraphs": [para(random_text(rng, 4) if rng.random() < 0.6 else "", c.tmp(), cs)]})
    return {"tmp": c.tmp(), "cs": cs, "kind": "table", "rows": rows, "cols": cols, "width": width,
            "height": 282 * rows, "inline": False, "zOrder": 0, "cellSpacing": 0, "inMargin": [510, 510, 141, 141],
            "borderFill": bf, "pageBreak": "CELL", "repeatHeader": True, "pos": dict(POS),
            "outMargin": [283, 283, 283, 283], "lists": cells}


def op_insert_table(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng, no_zone=True)
    if not got:
        return False
    paragraphs, i, owner = got
    if owner is not None and owner.get("kind") == "table" and rng.random() < 0.7:
        return False  # tables in cells are rare
    p = paragraphs[i]
    off = pick_offset(rng, p)
    table = new_table_item(c, rng, shape_at(p, off), rng.randint(1, 4), rng.randint(1, 4))
    head, tail = split_para(p, off, c.tmp())
    if not head["items"]:
        out = [{**head, "items": [table]}, tail]
    else:
        own = {"tmp": c.tmp(), "ps": p["ps"], "st": p["st"], "pageBreak": False, "columnBreak": False,
               "ecs": p.get("ecs", 0), "items": [table]}
        out = [head, own, tail]
    paragraphs[i:i + 1] = out
    return True


def known_tables(c: Client):
    return [(it, paragraphs) for paragraphs, _o, _s in walk_lists(c.model) for p in paragraphs for it in p["items"]
            if it.get("kind") == "table" and "lists" in it]


def cells_of(t: dict) -> list[dict]:
    return [x for x in t["lists"] if not x.get("caption")]


def new_cell(c: Client, like: dict, row: int, col: int, rs: int, cs: int, width: int, height: int) -> dict:
    p = like["paragraphs"][0]
    return {"tmp": c.tmp(), "row": row, "col": col, "rowSpan": rs, "colSpan": cs, "width": width, "height": height,
            "margin": like.get("margin"), "borderFill": like["borderFill"], "vAlign": like.get("vAlign", "TOP"),
            "header": False, "paragraphs": [para("", c.tmp(), p.get("ecs", 0), p["ps"])]}


def reindex_cells(t: dict) -> None:
    """Cells in row-major order, then the captions (the model's list order is the file's record order)."""
    cap = [x for x in t["lists"] if x.get("caption")]
    cells = sorted(cells_of(t), key=lambda x: (x["row"], x["col"]))
    t["lists"] = cells + cap
    if t.get("caption"):
        t["caption"]["list"] = len(cells)


def table_axis(axis: str):
    return ("row", "rowSpan", "rows", "height") if axis == "row" else ("col", "colSpan", "cols", "width")


def table_insert(c: Client, t: dict, axis: str, at: int) -> None:
    pos, span, count, size = table_axis(axis)
    cells = cells_of(t)
    new = []
    cover = {}
    for x in cells:
        if x[pos] < at < x[pos] + x[span]:
            x[span] += 1
        elif x[pos] >= at:
            x[pos] += 1
    other = "col" if axis == "row" else "row"
    ospan = "colSpan" if axis == "row" else "rowSpan"
    for x in cells:
        if x[pos] < at < x[pos] + x[span]:
            for q in range(x[other], x[other] + x[ospan]):
                cover[q] = True
    ref = cells[0]
    n_other = t["cols"] if axis == "row" else t["rows"]
    q = 0
    while q < n_other:
        if cover.get(q):
            q += 1
            continue
        like = next((x for x in cells if x[other] <= q < x[other] + x[ospan]), ref)
        if axis == "row":
            cell = new_cell(c, like, at, q, 1, 1, like["width"] if like[ospan] == 1 else like["width"] // like[ospan], 282)
        else:
            cell = new_cell(c, like, q, at, 1, 1, 1000, like["height"] if like[ospan] == 1 else 282)
        new.append(cell)
        q += 1
    t[count] += 1
    t["lists"] = t["lists"] + new
    if axis == "row":
        t["height"] += 282
    else:
        t["width"] += 1000
    reindex_cells(t)
    fix_table_width(t)


def fix_table_width(t: dict) -> None:
    cells = cells_of(t)
    first_row = [x for x in cells if x["row"] == 0]
    if first_row:
        t["width"] = sum(x["width"] for x in first_row)
    t["height"] = sum(x["height"] for x in cells if x["col"] == 0) if any(x["col"] == 0 for x in cells) else t["height"]


def table_delete(t: dict, axis: str, at: int) -> bool:
    pos, span, count, size = table_axis(axis)
    if t[count] < 2:
        return False
    cells = cells_of(t)
    keep = []
    for x in cells:
        if x[pos] <= at < x[pos] + x[span]:
            if x[span] == 1:
                continue
            x[span] -= 1
        elif x[pos] > at:
            x[pos] -= 1
        keep.append(x)
    cap = [x for x in t["lists"] if x.get("caption")]
    t["lists"] = keep + cap
    t[count] -= 1
    reindex_cells(t)
    fix_table_width(t)
    return True


def op_table_structure(c: Client, rng: random.Random) -> bool:
    tables = known_tables(c)
    if not tables:
        return False
    t, _ps = rng.choice(tables)
    axis = rng.choice(["row", "col"])
    pos, span, count, size = table_axis(axis)
    if rng.random() < 0.5:
        table_insert(c, t, axis, rng.randint(0, t[count]))
        return True
    return table_delete(t, axis, rng.randrange(t[count]))


def op_table_merge(c: Client, rng: random.Random) -> bool:
    tables = known_tables(c)
    if not tables:
        return False
    t, _ps = rng.choice(tables)
    cells = cells_of(t)
    a = rng.choice(cells)
    horizontal = rng.random() < 0.5
    for b in cells:
        if horizontal and b["row"] == a["row"] and b["rowSpan"] == a["rowSpan"] and b["col"] == a["col"] + a["colSpan"]:
            a["colSpan"] += b["colSpan"]
            a["width"] += b["width"]
            break
        if not horizontal and b["col"] == a["col"] and b["colSpan"] == a["colSpan"] and b["row"] == a["row"] + a["rowSpan"]:
            a["rowSpan"] += b["rowSpan"]
            a["height"] += b["height"]
            break
    else:
        return False
    # the merged cell's text: b's paragraphs that hold text move into a
    texty = [p for p in b["paragraphs"] if p["items"]]
    if texty:
        if not a["paragraphs"][-1]["items"]:
            a["paragraphs"] = a["paragraphs"][:-1]
        a["paragraphs"] = a["paragraphs"] + texty
    t["lists"] = [x for x in t["lists"] if x is not b]
    reindex_cells(t)
    return True


def op_table_split_cell(c: Client, rng: random.Random) -> bool:
    """Undo a merge: a spanning cell becomes its 1x1 cells again."""
    tables = known_tables(c)
    if not tables:
        return False
    t, _ps = rng.choice(tables)
    spanning = [x for x in cells_of(t) if x["rowSpan"] > 1 or x["colSpan"] > 1]
    if not spanning:
        return False
    a = rng.choice(spanning)
    rs, cs = a["rowSpan"], a["colSpan"]
    w, h = a["width"] // cs, a["height"] // rs
    new = []
    for r in range(a["row"], a["row"] + rs):
        for q in range(a["col"], a["col"] + cs):
            if (r, q) != (a["row"], a["col"]):
                new.append(new_cell(c, a, r, q, 1, 1, w, h))
    a.update(rowSpan=1, colSpan=1, width=w, height=h)
    t["lists"] = t["lists"] + new
    reindex_cells(t)
    return True


def op_table_props(c: Client, rng: random.Random) -> bool:
    tables = known_tables(c)
    if not tables:
        return False
    t, _ps = rng.choice(tables)
    cells = cells_of(t)
    x = rng.choice(cells)
    what = rng.choice(["vAlign", "header", "height", "repeat"])
    if what == "vAlign":
        x["vAlign"] = rng.choice(["TOP", "CENTER", "BOTTOM"])
    elif what == "header":
        x["header"] = not x.get("header")
    elif what == "height":
        x["height"] = rng.choice([282, 600, 1500])
        fix_table_width(t)
    else:
        t["repeatHeader"] = not t.get("repeatHeader")
    return True


def op_new_picture(c: Client, rng: random.Random) -> bool:
    up = c.doc.adapter.uploads.add(png(rng.randint(4, 30), rng.randint(4, 30), rng.randint(0, 99)))
    w, h = rng.choice([(3000, 2000), (7000, 5000)])

    def make(cs):
        return {"tmp": c.tmp(), "cs": cs, "kind": "picture", "src": up.id, "inline": rng.random() < 0.7, "width": w,
                "height": h, "zOrder": 0, "outMargin": [0, 0, 0, 0], "pos": dict(POS, textWrap="SQUARE")}

    return insert_inline(c, rng, make, no_zone=True)


def new_shape_item(c: Client, rng: random.Random, cs: int) -> dict:
    kind = rng.choice(["line", "rect", "ellipse", "textbox"])
    width, height = rng.choice([(8000, 4000), (3000, 3000), (12000, 2000)])
    shape = {"type": "rect" if kind == "textbox" else kind, "orig": [width, height], "m": [1, 0, 0, 0, 1, 0],
             "line": {"color": "#000000", "width": 33, "style": "SOLID"}}
    if kind in ("rect", "ellipse", "textbox"):
        shape["fill"] = {"color": "#FFFFFF"}
    if kind in ("rect", "textbox"):
        shape.update({"box": [0, 0, width, height], "radius": 0})
    if kind == "ellipse":
        shape["ellipse"] = [width / 2, height / 2, width / 2, height / 2]
    if kind == "line":
        shape["points"] = [[0, height], [width, 0]]
    it = {"tmp": c.tmp(), "cs": cs, "kind": "shape", "inline": False, "width": width, "height": height, "zOrder": 0,
          "outMargin": [0, 0, 0, 0], "pos": dict(POS, vertOffset=500, horzOffset=1000, textWrap="IN_FRONT_OF_TEXT",
                                                  textFlow="BOTH_SIDES", allowOverlap=False), "shape": shape}
    if kind == "textbox":
        shape["text"] = {"list": 0, "margin": [283, 283, 283, 283]}
        it["lists"] = [{"tmp": c.tmp(), "vAlign": "CENTER",
                        "paragraphs": [para(random_text(rng, 6), c.tmp(), cs), para("", c.tmp(), cs)]}]
    return it


def op_new_shape(c: Client, rng: random.Random) -> bool:
    return insert_inline(c, rng, lambda cs: new_shape_item(c, rng, cs), no_zone=True)


def op_new_equation(c: Client, rng: random.Random) -> bool:
    script = rng.choice(["{a} over {b}", "x^2 + y^2 = z^2", "sqrt {2}", "sum _{i=1} ^n i", "a"])

    def make(cs):
        eq = {"script": script, "size": 1100, "color": "#000000", "lineMode": "CHAR", "baseLine": 61}
        return {"tmp": c.tmp(), "cs": cs, "kind": "equation", "inline": True, "width": 2400, "height": 3200,
                "zOrder": 0, "outMargin": [56, 56, 0, 0], "pos": dict(POS), "eq": eq}

    return insert_inline(c, rng, make, no_zone=True)


def op_new_link(c: Client, rng: random.Random) -> bool:
    got = pick_para(c, rng, no_zone=True)
    if not got:
        return False
    paragraphs, i, _o = got
    p = paragraphs[i]
    off = pick_offset(rng, p)
    cs = shape_at(p, off)
    b = c.tmp()
    target = rng.choice(["https://www.hancom.com/a?b=1", "mailto:a@b.kr", "#책갈피", "www.example.org/x"])
    if rng.random() < 0.5:
        begin = {"tmp": b, "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": target, "name": ""}
    else:
        begin = {"tmp": b, "cs": 0, "kind": "fieldBegin", "fieldType": "CLICK_HERE", "guide": "여기에 쓰세요",
                 "memo": "", "name": "", "dirty": False}
    end = {"tmp": c.tmp(), "cs": 0, "kind": "fieldEnd", "begin": b}
    paragraphs[i] = replace_in_para(p, off, off, [begin, {"t": random_text(rng, 4), "cs": cs}, end])
    return True


def op_new_bookmark(c: Client, rng: random.Random) -> bool:
    name = f"책갈피{rng.randint(0, 10**6)}"
    return insert_inline(c, rng, lambda cs: {"tmp": c.tmp(), "cs": cs, "kind": "bookmark", "name": name}, no_zone=True)


def op_new_comment(c: Client, rng: random.Random) -> bool:
    return insert_inline(c, rng, lambda cs: {
        "tmp": c.tmp(), "cs": cs, "kind": "comment",
        "lists": [{"tmp": c.tmp(), "vAlign": "TOP", "paragraphs": [para(random_text(rng, 8), c.tmp())]}]}, body_only=True)


def op_new_note(c: Client, rng: random.Random) -> bool:
    kind = rng.choice(["footnote", "endnote"])
    num = sum(1 for it in walk_items(c.model) if it.get("kind") == kind) + 1

    def make(cs):
        auto = {"tmp": c.tmp(), "cs": 0, "kind": "autoNum", "numType": "FOOTNOTE" if kind == "footnote" else "ENDNOTE",
                "number": num, "format": "DIGIT", "prefix": "", "suffix": ")", "sup": False}
        body = para("", c.tmp())
        body["items"] = [auto, {"t": " " + random_text(rng, 8), "cs": 0}]
        return {"tmp": c.tmp(), "cs": cs, "kind": kind, "number": num,
                "lists": [{"tmp": c.tmp(), "vAlign": "TOP", "paragraphs": [body]}]}

    return insert_inline(c, rng, make, no_zone=True)


def op_new_furniture(c: Client, rng: random.Random) -> bool:
    """A header, footer or page number at the start of a section's first paragraph."""
    secs = c.model["sections"]
    sec = rng.choice(secs)
    p = sec["paragraphs"][0]
    kind = rng.choice(["header", "footer", "pageNum"])
    apply = rng.choice(["BOTH", "EVEN", "ODD"])
    if kind == "pageNum":
        if any(it.get("kind") == "pageNum" for s in secs for q in s["paragraphs"] for it in q["items"]):
            return False
        item = {"tmp": c.tmp(), "cs": 0, "kind": "pageNum", "pos": rng.choice(["BOTTOM_CENTER", "TOP_RIGHT"]),
                "format": "DIGIT", "sideChar": "-"}
    else:
        if any(it.get("kind") == kind and it.get("apply") == apply for q in sec["paragraphs"] for it in q["items"]):
            return False
        item = {"tmp": c.tmp(), "cs": 0, "kind": kind, "apply": apply,
                "lists": [{"tmp": c.tmp(), "vAlign": "TOP" if kind == "header" else "BOTTOM", "width": 42520,
                           "height": 4252, "paragraphs": [para(random_text(rng, 6), c.tmp())]}]}
    lead = 0
    while lead < len(p["items"]) and "t" not in p["items"][lead] and p["items"][lead].get("kind") in ("secd", "cold"):
        lead += 1
    p["items"].insert(lead, item)
    return True


def op_new_number(c: Client, rng: random.Random) -> bool:
    if rng.random() < 0.5:
        item = {"tmp": c.tmp(), "cs": 0, "kind": "newNum", "numType": rng.choice(["PAGE", "TABLE", "PICTURE", "EQUATION"]),
                "number": rng.randint(1, 20)}
    else:
        item = {"tmp": c.tmp(), "cs": 0, "kind": "pageHiding", "hide": {rng.choice(["header", "footer", "pageNum"]): True}}
    sec = rng.choice(c.model["sections"])
    paragraphs = sec["paragraphs"]
    i = rng.randrange(len(paragraphs))
    off = pick_offset(rng, paragraphs[i])
    paragraphs[i] = replace_in_para(paragraphs[i], off, off, [item])
    return True


def op_new_cold(c: Client, rng: random.Random) -> bool:
    sec = rng.choice(c.model["sections"])
    k = rng.randint(1, 3)
    cols = {"count": k, "type": "NEWSPAPER", "layout": "LEFT", "same": True, "gap": 1417,
            "widths": [], "gaps": [], "line": None}
    p = sec["paragraphs"][rng.randrange(len(sec["paragraphs"]))]
    lead = 0
    while lead < len(p["items"]) and "t" not in p["items"][lead] and p["items"][lead].get("kind") in STICKY:
        lead += 1
    p["items"].insert(lead, {"tmp": c.tmp(), "cs": 0, "kind": "cold", "cols": cols})
    return True


def op_break_section(c: Client, rng: random.Random) -> bool:
    si = rng.randrange(len(c.model["sections"]))
    sec = c.model["sections"][si]
    if len(sec["paragraphs"]) < 2:
        return False
    first = sec["paragraphs"][0]
    secd = next((it for it in first["items"] if it.get("kind") == "secd" and "c" in it), None)
    if secd is None:
        return False
    cold = next((it for it in first["items"] if it.get("kind") == "cold" and "c" in it), None)
    pi = rng.randrange(1, len(sec["paragraphs"]))
    tail = sec["paragraphs"][pi:]
    sec["paragraphs"] = sec["paragraphs"][:pi]
    lead = [{"tmp": c.tmp(), "cs": 0, "kind": "secd", "from": secd["c"]}]
    if cold:
        lead.append({"tmp": c.tmp(), "cs": 0, "kind": "cold", "from": cold["c"]})
    head = tail[0]
    tail[0] = {**head, "items": lead + head["items"]}
    new = {"tmp": c.tmp(), "page": dict(sec["page"]), "tabStop": sec["tabStop"], "outline": sec["outline"],
           "pageStart": 0, "paragraphs": tail}
    c.model["sections"].insert(si + 1, new)
    return True


def op_page_setup(c: Client, rng: random.Random) -> bool:
    sec = rng.choice(c.model["sections"])
    page = sec["page"]
    what = rng.choice(["left", "top", "landscape"])
    if what == "landscape":
        page.update(landscape=not page["landscape"], width=page["height"], height=page["width"])
    else:
        page[what] = rng.choice([4000, 5668, 8504])
    return True


# -- changes to objects that exist -----------------------------------------------------------------------------------


def op_delete_control(c: Client, rng: random.Random) -> bool:
    """Remove a non-sticky control (an object, a note, a bookmark) like the Delete key does."""
    cands = []
    for paragraphs, _o, _s in walk_lists(c.model):
        for k, p in enumerate(paragraphs):
            off = 0
            for it in p["items"]:
                if "t" not in it and it.get("kind") in ("table", "picture", "shape", "equation", "footnote", "endnote",
                                                        "bookmark", "comment", "ole") and "autoNum" != it.get("kind"):
                    cands.append((paragraphs, k, off))
                off += len(it["t"]) if "t" in it else 1
    if not cands:
        return False
    paragraphs, k, off = rng.choice(cands)
    paragraphs[k] = replace_in_para(paragraphs[k], off, off + 1)
    return True


def op_resize_object(c: Client, rng: random.Random) -> bool:
    objs = [it for it in walk_items(c.model) if it.get("kind") in ("picture", "shape") and "c" in it]
    if not objs:
        return False
    it = rng.choice(objs)
    if it["kind"] == "shape" and it["shape"].get("type") in ("line",) or it.get("lists") and it["kind"] == "shape":
        return False
    w = rng.choice([2000, 5000, 9000])
    it["width"] = w
    return True


def op_move_object(c: Client, rng: random.Random) -> bool:
    objs = [it for it in walk_items(c.model) if it.get("kind") in ("picture", "shape") and "c" in it and not it.get("inline")]
    if not objs:
        return False
    it = rng.choice(objs)
    it["pos"] = {**it["pos"], "horzOffset": rng.randint(0, 5000), "vertOffset": rng.randint(0, 5000)}
    return True


def op_edit_equation(c: Client, rng: random.Random) -> bool:
    eqs = [it for it in walk_items(c.model) if it.get("kind") == "equation"]
    if not eqs:
        return False
    rng.choice(eqs)["eq"]["script"] = rng.choice(["a over b", "{x} over {y}", "alpha + beta", "x"])
    return True


def op_edit_link(c: Client, rng: random.Random) -> bool:
    ls = [it for it in walk_items(c.model) if it.get("kind") == "fieldBegin" and it.get("fieldType") == "HYPERLINK"]
    if not ls:
        return False
    rng.choice(ls)["target"] = rng.choice(["https://example.org/q", "mailto:x@y.kr"])
    return True


def op_caption(c: Client, rng: random.Random) -> bool:
    objs = [it for it in walk_items(c.model) if it.get("kind") in ("picture", "table") and not it.get("caption")]
    if not objs:
        return False
    it = rng.choice(objs)
    lists = it.setdefault("lists", [])
    tmp = c.tmp()
    auto = {"tmp": c.tmp(), "cs": 0, "kind": "autoNum", "numType": "PICTURE" if it["kind"] == "picture" else "TABLE",
            "number": 1, "format": "DIGIT", "prefix": "", "suffix": "", "sup": False}
    it["caption"] = {"side": rng.choice(["BOTTOM", "TOP", "LEFT", "RIGHT"]), "width": 8504, "gap": 850,
                     "list": len([x for x in lists if not x.get("caption")]) if it["kind"] == "table" else len(lists)}
    cap_para = {**para("", c.tmp()), "items": [{"t": "그림 ", "cs": 0}, auto, {"t": " 설명", "cs": 0}]}
    lists.append({"tmp": tmp, "caption": True, "vAlign": "TOP", "paragraphs": [cap_para]})
    return True


def op_remove_caption(c: Client, rng: random.Random) -> bool:
    objs = [it for it in walk_items(c.model) if it.get("caption") and "c" in it and it.get("kind") != "form"]
    if not objs:
        return False
    it = rng.choice(objs)
    del it["caption"]
    it["lists"] = [x for x in it.get("lists", []) if not x.get("caption")]
    return True


def op_track_marks(c: Client, rng: random.Random) -> bool:
    """A tracked insertion or deletion around some text of a body paragraph."""
    got = pick_para(c, rng, body_only=True)
    if not got:
        return False
    paragraphs, i, _o = got
    p = paragraphs[i]
    n = para_len(p)
    if n < 2:
        return False
    track = c.model.setdefault("track", {"authors": [], "changes": [], "flags": 56})
    if not track["authors"]:
        track["authors"].append({"id": 0, "name": "퍼저", "mark": 1})
    top = max([x["id"] for x in track["changes"]] + [0])
    kind = rng.choice(["Insert", "Delete"])
    tc = top + 1
    track["changes"].append({"id": tc, "type": kind, "date": "2026-12-03T01:02:03Z", "author": len(track["authors"]),
                             "hide": 0})
    a = rng.randrange(n - 1)
    b = rng.randint(a + 1, n)
    base = "insert" if kind == "Insert" else "delete"
    cs = shape_at(p, a)
    m1 = {"tmp": c.tmp(), "kind": "marker", "name": base + "Begin", "tc": tc, "id": tc, "paraend": 0, "cs": cs}
    m2 = {"tmp": c.tmp(), "kind": "marker", "name": base + "End", "tc": tc, "id": tc, "paraend": 0, "cs": cs}
    mid = slice_items(p["items"], a, b)
    if any("t" not in it for it in mid):
        # keep the markers inside plain text: mark only a text-only stretch
        return _undo_track(track, tc)
    from opendocs_hwp.app.common import merged_items

    paragraphs[i] = {**p, "items": merged_items([*slice_items(p["items"], 0, a), m1, *mid, m2,
                                                  *slice_items(p["items"], b, n)])}
    return True


def _undo_track(track: dict, tc: int) -> bool:
    track["changes"] = [x for x in track["changes"] if x["id"] != tc]
    return False


TEXT_OPS = [op_insert_text, op_delete_text, op_delete_across, op_enter, op_backspace_join, op_replace_text,
            op_swap_paragraphs, op_set_char, op_set_para, op_set_para_flags]
STRUCTURE_OPS = [op_insert_table, op_table_structure, op_table_merge, op_table_split_cell, op_table_props,
                 op_new_picture, op_new_shape, op_new_equation, op_new_link, op_new_bookmark, op_new_comment,
                 op_new_note, op_new_furniture, op_new_number, op_new_cold, op_break_section, op_page_setup,
                 op_delete_control, op_resize_object, op_move_object, op_edit_equation, op_edit_link, op_caption,
                 op_remove_caption, op_track_marks, op_new_tab_def, op_new_style, op_set_style]
ALL_OPS = TEXT_OPS * 3 + STRUCTURE_OPS


def new_ops() -> list:
    """The ops of the features added in waves 7-8 (fuzz_new.py); imported late because that module uses this one."""
    import fuzz_new

    return fuzz_new.NEW_OPS


def random_ops(c: Client, rng: random.Random, count: int, pool: list | None = None) -> list[str]:
    """``count`` random edits; ``pool`` replaces the default mix (old ops + a share of the new ones)."""
    done = []
    tries = 0
    pool = pool or ALL_OPS + new_ops() * 2
    while len(done) < count and tries < count * 6:
        tries += 1
        op = rng.choice(pool)
        before = copy.deepcopy(c.model)
        try:
            ok = op(c, rng)
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            raise AssertionError(f"the generator itself failed in {op.__name__}: {exc!r}") from exc
        if ok and not client_would_allow(c.model):
            ok = False
        if ok:
            done.append(op.__name__)
        else:
            c.model = before
    return done


def client_would_allow(model: dict) -> bool:
    """States the browser never produces (it guards them in the editor): a field begin and end split over two
    paragraphs, a control or paragraph key twice, a section whose first paragraph does not start with its section
    definition."""
    seen: set = set()
    for sec in model["sections"]:
        first = sec["paragraphs"][0]["items"] if sec["paragraphs"] else []
        if not first or first[0].get("kind") != "secd":
            return False
        if any(_bad_in_master(mp["paragraphs"]) for mp in sec.get("masterPages") or ()):
            return False
    for paragraphs, _owner, _si in walk_lists(model):
        for p in paragraphs:
            if p.get("key"):
                if p["key"] in seen:
                    return False
                seen.add(p["key"])
            depth = 0
            begun = []
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("c"):
                    if it["c"] in seen:
                        return False
                    seen.add(it["c"])
                if it.get("kind") == "fieldBegin":
                    depth += 1
                    begun.append(it.get("c") or it.get("tmp"))
                elif it.get("kind") == "fieldEnd":
                    depth -= 1
                    if depth < 0:
                        return False
                    top = begun.pop()
                    if it.get("begin") is not None and it["begin"] != top:
                        return False
            if depth:
                return False
    return True


#: what the editor does not let into a master page (app/masterpage.py _NOT_HERE)
NOT_IN_MASTER = {"secd", "cold", "header", "footer", "pageNum", "newNum", "pageHiding", "footnote", "endnote",
                 "fieldBegin", "fieldEnd", "bookmark", "comment"}


def _bad_in_master(paragraphs: list[dict]) -> bool:
    for p in paragraphs:
        for it in p["items"]:
            if "t" in it:
                continue
            if "c" not in it and it.get("kind") in NOT_IN_MASTER:
                return True
            if any(_bad_in_master(lst["paragraphs"]) for lst in it.get("lists", ())):
                return True
    return False
