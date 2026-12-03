"""Model edits of rounds 10-12 for the randomized tests (third fuzz round, test_fuzz_wave3.py).

The client-side features of those rounds hand the server ordinary models, so what is generated here is the *shape* they
produce: the table styler (many new border fills and character shapes, cells swapped around merged ones), text
watermarks (floating text boxes marked ``wm``), equations with brace-soup scripts, linked text boxes and charts.
"""

from __future__ import annotations

import copy
import random
import string

from fuzz_lib import POS, Client, para, random_text, walk_items
from fuzz_ops import cells_of, insert_inline, known_tables, new_shape_item, pick_para
from opendocs_hwp.app.common import BORDER_TYPES, BORDER_WIDTHS

COLORS = ["#000000", "#FFFFFF", "#FF0000", "#1F4E79", "#D9E2F3", "#808080", "#00B050", "#FFC000"]
LINE_KINDS = ["SOLID", "DASH", "DOT", "DOUBLE_SLIM", "SLIM_THICK", "NONE", "WAVE", "3D"]


def new_border_fill(c: Client, rng: random.Random, base: int) -> int:
    """What ``editor.borderFillWith`` appends: ``{id, base, sides, fill, diag}`` after the document's own entries."""
    table = c.model["borderFills"]
    sides = {}
    for k in ("left", "right", "top", "bottom", "diagonal"):
        sides[k] = {"type": rng.choice(LINE_KINDS) if k != "diagonal" else "SOLID", "width": rng.choice(BORDER_WIDTHS[:10]),
                    "color": rng.choice(COLORS)}
    fill = rng.choice([None, None, rng.choice(COLORS)])
    new_id = max(int(k) for k in table) + 1
    table[str(new_id)] = {"id": new_id, "base": base, "sides": sides, "fill": fill, "diag": {"slash": False, "backSlash": False}}
    return new_id


def op_table_soup(c: Client, rng: random.Random) -> bool:
    """A 표 마당 / 표 서식 result: every cell gets a border fill (often a new one), header cells a new bold character
    shape, then two cells that are not merged swap their paragraphs (뒤집기 / 행·열 바꾸기)."""
    tables = known_tables(c)
    if not tables:
        return False
    t, _ = rng.choice(tables)
    cells = cells_of(t)
    base = int(next(iter(c.model["borderFills"])))
    fresh = [new_border_fill(c, rng, base) for _ in range(rng.randint(1, 14))]
    shapes = c.model["charShapes"]
    bold = len(shapes)
    shapes.append({**copy.deepcopy(shapes[0]), "id": bold, "base": 0, "bold": True, "color": rng.choice(COLORS)})
    for x in cells:
        x["borderFill"] = rng.choice(fresh) if rng.random() < 0.8 else int(x["borderFill"])
        if x["row"] == 0 or rng.random() < 0.1:
            for p in x["paragraphs"]:
                for it in p["items"]:
                    if "t" in it:
                        it["cs"] = bold
                p["ecs"] = bold
    if rng.random() < 0.7:
        plain = [x for x in cells if x["rowSpan"] == 1 and x["colSpan"] == 1]
        if len(plain) >= 2:
            a, b = rng.sample(plain, 2)
            a["paragraphs"], b["paragraphs"] = b["paragraphs"], a["paragraphs"]
    if rng.random() < 0.3:
        t["borderFill"] = rng.choice(fresh)
    return True


SOUP_PIECES = ["{", "}", " over ", " sqrt ", "^", "_", "sum", "int", "left (", "right )", "matrix{", "#", "&", "`", "~",
               "alpha", "rm ", "bold ", "{a} over {b}", "\\", '"', "'", "<", ">", "\n", "\t", "  ", "cases{", "pile{", "x", "1",
               "😀", "한글", "\x01", "lim _{x->0}", "root 3 of", "hat ", "overline ", "vec ", "[", "]", "LEFT|", "RIGHT|"]


def soup_script(rng: random.Random) -> str:
    r = rng.random()
    if r < 0.25:
        return "".join(rng.choice("{}") for _ in range(rng.randint(1, 400)))
    if r < 0.4:
        return " over ".join("{x}" for _ in range(rng.randint(1, 300)))
    if r < 0.5:
        return "{" * rng.randint(1, 300) + "x" + "}" * rng.randint(0, 300)
    if r < 0.6:
        return "sqrt " * rng.randint(1, 200) + "x"
    if r < 0.7:
        return "".join(rng.choice(string.printable) for _ in range(rng.randint(0, 600)))
    return "".join(rng.choice(SOUP_PIECES) for _ in range(rng.randint(0, 80)))


def clean(script: str) -> str:
    """What the server accepts as a script (no control characters but line breaks and tabs)."""
    return "".join(ch for ch in script if ord(ch) >= 32 or ch in "\n\r\t")


def op_equation_soup(c: Client, rng: random.Random) -> bool:
    script = clean(soup_script(rng))
    eqs = [it for it in walk_items(c.model) if it.get("kind") == "equation" and "eq" in it]
    if eqs and rng.random() < 0.5:
        rng.choice(eqs)["eq"]["script"] = script
        return True

    def make(cs):
        return {"tmp": c.tmp(), "cs": cs, "kind": "equation", "inline": True, "width": 2400, "height": 3200, "zOrder": 0,
                "outMargin": [56, 56, 0, 0], "pos": dict(POS),
                "eq": {"script": script, "size": rng.choice([800, 1000, 1500, 4000]), "color": rng.choice(COLORS),
                       "lineMode": "CHAR", "baseLine": rng.choice([0, 50, 61, 100])}}

    return insert_inline(c, rng, make, no_zone=True)


def op_watermark(c: Client, rng: random.Random) -> bool:
    """A text watermark of every kind (``textwm.apply`` is what the editor's command produces): a text box or 글맵시 in
    the 바탕쪽, or a text box in the 머리말, centred or tiled, any angle; an earlier one is replaced."""
    from opendocs_hwp.app import textwm as TW
    from opendocs_hwp.app.common import EditError

    spec = {"text": rng.choice(["대외비", "DRAFT", "초안 " * 5, "x", "😀한글", "A" * 60]), "size": rng.choice([0, 0, 12, 40, 400]),
            "color": rng.choice(COLORS), "transparency": rng.choice([0, 50, 95]), "bold": rng.random() < 0.5,
            "angle": rng.choice([0, 45, 90, 315, 359]), "layout": rng.choice(["center", "tile"]),
            "kind": rng.choice(["textbox", "textbox", "textart", "header"])}
    if rng.random() < 0.2:
        return False
    try:
        out = TW.apply(c.model, spec, rng.randrange(len(c.model["sections"])))
    except EditError:
        return False
    c.model = out
    return True


def op_linked_textbox(c: Client, rng: random.Random) -> bool:
    """A text box of a file with linked boxes (글상자 연결): ``shape.text.link = {id, next}`` is kept as read."""
    boxes = [it for it in walk_items(c.model) if it.get("kind") == "shape" and it.get("shape", {}).get("text") and "c" in it]
    if not boxes:
        return False
    box = rng.choice(boxes)
    text = box["shape"]["text"]
    if "link" in text and rng.random() < 0.5:
        del text["link"]
    else:
        text["link"] = {"id": rng.randint(0, 5), "next": rng.randint(0, 5)}
    return True


WAVE3_OPS = [op_table_soup, op_equation_soup, op_watermark, op_linked_textbox]


def random_scripts(rng: random.Random, count: int) -> list[str]:
    return [soup_script(rng) for _ in range(count)]


__all__ = ["WAVE3_OPS", "op_table_soup", "op_equation_soup", "op_watermark", "op_linked_textbox", "soup_script", "random_text",
           "pick_para", "BORDER_TYPES"]
