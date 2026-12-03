"""글자 워터마크 (text watermark) on the model: a big, pale, diagonal text behind the body text of every page.

Nothing in the public format information says how 한글 stores a text watermark [추정 for every choice below], so the
watermark is made of objects the formats can express and that this editor already reads and writes in both formats:

``textbox`` (default, the most robust)
    a 글상자 (rect with a text paragraph, no line, no fill, text wrapped ``BEHIND_TEXT``, placed relative to the
    paper) in the section's BOTH 바탕쪽. It is turned with the object rotation (``angle``).
``textart``
    the same place and placement, but a 글맵시 (``textart`` shape: the text is a vector fill).
``header``
    the 글상자 in the first paragraph of the section's first 머리말 (it then shows where the header shows).

Each object carries ``wm: true``; it is stored as the object description (개체 설명문) ``글자 워터마크``, the way the
drop cap marks its box (dropcap.py), so it survives HWPX <-> HWP and can be found again to be deleted or changed.

The text has no transparency in the files, so "투명도" lightens the colour towards white (the pale grey of a
watermark) [추정]. Spec (``check_spec``)::

    {"text", "font", "size" (pt, 0 = fit the page), "color" "#RRGGBB", "transparency" 0..95 (%), "bold", "angle" 0..359
     (315 = rising to the right), "layout": "center" | "tile", "kind": "textbox" | "textart" | "header"}
"""

from __future__ import annotations

import copy
import math
import re

from .common import EditError

COMMENT = "글자 워터마크"
KINDS = ("textbox", "textart", "header")
LAYOUTS = ("center", "tile")
DEFAULTS = {"text": "", "font": "함초롬돋움", "size": 0, "color": "#808080", "transparency": 50, "bold": True, "angle": 315,
            "layout": "center", "kind": "textbox"}
MAX_TILES = 30
MIN_PT, MAX_PT = 8, 400
TEXT_MAX = 60
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def is_mark(description: str | None) -> bool:
    return (description or "").strip() == COMMENT


def _int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def check_spec(spec: object) -> dict:
    """The checked and completed watermark settings (a new dict), or EditError."""
    if not isinstance(spec, dict):
        raise EditError("the watermark settings must be an object")
    unknown = set(spec) - set(DEFAULTS)
    if unknown:
        raise EditError(f"unknown watermark setting: {sorted(unknown)[0]}")
    out = {**DEFAULTS, **spec}
    text = out["text"]
    if not (isinstance(text, str) and 1 <= len(text) <= TEXT_MAX and text == text.strip()
            and all(c.isprintable() for c in text)):
        raise EditError(f"the watermark text must be 1 to {TEXT_MAX} characters without line breaks")
    font = out["font"]
    if not (isinstance(font, str) and 1 <= len(font) <= 60 and all(c.isprintable() for c in font)):
        raise EditError("bad watermark font")
    size = out["size"]
    if not (_int(size) and (size == 0 or MIN_PT <= size <= MAX_PT)):
        raise EditError(f"the watermark size is 0 (fit the page) or {MIN_PT} to {MAX_PT} pt")
    if not (isinstance(out["color"], str) and _COLOR.match(out["color"])):
        raise EditError("the watermark colour must look like #RRGGBB")
    t = out["transparency"]
    if not (_int(t) and 0 <= t <= 95):
        raise EditError("the watermark transparency is 0 to 95 percent")
    if not isinstance(out["bold"], bool):
        raise EditError("bold must be true or false")
    if not (_int(out["angle"]) and 0 <= out["angle"] < 360):
        raise EditError("the watermark angle is 0 to 359 degrees")
    if out["layout"] not in LAYOUTS:
        raise EditError("the watermark layout is center or tile")
    if out["kind"] not in KINDS:
        raise EditError(f"the watermark kind is one of {', '.join(KINDS)}")
    out["color"] = out["color"].upper()
    return out


def shown_color(color: str, transparency: int) -> str:
    """The colour the text gets: ``color`` lightened towards white by ``transparency`` percent."""
    rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    mixed = [round(c + (255 - c) * transparency / 100) for c in rgb]
    return "#%02X%02X%02X" % tuple(mixed)


def text_width(text: str, pt: float) -> float:
    """HWPUNIT width of ``text`` at ``pt`` points: about one em for 한글/한자, less for Latin letters (a guess; the
    box is only a frame, 한글 does not wrap a text box that is wide enough)."""
    em = 0.0
    for c in text:
        o = ord(c)
        if c == " ":
            em += 0.32
        elif o < 0x80:
            em += 0.74 if c.isupper() else 0.56
        else:
            em += 1.0
    return em * pt * 100


def paper_size(page: dict) -> tuple[int, int]:
    w, h = int(page["width"]), int(page["height"])
    return (h, w) if page.get("landscape") else (w, h)


def rot_box(w: float, h: float, angle: int) -> tuple[int, int]:
    th = math.radians(angle)
    return (round(abs(w * math.cos(th)) + abs(h * math.sin(th))), round(abs(w * math.sin(th)) + abs(h * math.cos(th))))


def fit_size(text: str, angle: int, paper: tuple[int, int]) -> int:
    """The point size (a multiple of 2) at which the turned text fills about 80 percent of the paper."""
    pw, ph = paper
    unit = text_width(text, 1) or 100
    th = math.radians(angle)
    best = MIN_PT
    for pt in range(MIN_PT, MAX_PT + 1, 2):
        w, h = unit * pt * 1.08 + 400, pt * 100 * 1.4
        bw = abs(w * math.cos(th)) + abs(h * math.sin(th))
        bh = abs(w * math.sin(th)) + abs(h * math.cos(th))
        if bw <= pw * 0.8 and bh <= ph * 0.8:
            best = pt
        else:
            break
    return best


def tile_size(text: str, paper: tuple[int, int]) -> int:
    """The size of a tiled text: the text is about 1/4 of the paper width."""
    unit = text_width(text, 1) or 100
    return max(MIN_PT, min(MAX_PT, int(paper[0] / 4 / unit) // 2 * 2 or MIN_PT))


def _pos(**kw) -> dict:
    return {"vertRelTo": "PAPER", "horzRelTo": "PAPER", "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": 0,
            "horzOffset": 0, "flowWithText": False, "allowOverlap": True, "textWrap": "BEHIND_TEXT", "textFlow": "BOTH_SIDES",
            **kw}


def _turned_corners(cw: int, ch: int, angle: int) -> tuple[int, int, list[list[int]]]:
    """The turned box (width, height) and the four corners (top left, top right, bottom right, bottom left) in it."""
    bw, bh = rot_box(cw, ch, angle)
    th = math.radians(angle)
    c, s = math.cos(th), math.sin(th)
    out = []
    for x, y in ((-cw / 2, -ch / 2), (cw / 2, -ch / 2), (cw / 2, ch / 2), (-cw / 2, ch / 2)):
        out.append([round(bw / 2 + x * c - y * s), round(bh / 2 + x * s + y * c)])
    return bw, bh, out


def _new_shape(spec: dict, n: int, cw: int, ch: int, place: dict, cs: int, ps: int, tmp: str, corners: bool = False) -> dict:
    angle = spec["angle"]
    bw, bh = rot_box(cw, ch, angle) if angle else (cw, ch)
    pts = None
    if corners:
        bw, bh, pts = _turned_corners(cw, ch, angle)
        angle = 0
        cw, ch = bw, bh
    it = {"tmp": tmp, "cs": 0, "kind": "shape", "inline": False, "width": bw, "height": bh, "zOrder": n,
          "outMargin": [0, 0, 0, 0], "pos": _pos(**place), "wm": True}
    if angle:
        it.update(angle=angle, flipH=False, flipV=False, cur=[cw, ch])
    color = shown_color(spec["color"], spec["transparency"])
    if spec["kind"] == "textart":
        it["shape"] = {"type": "textart", "orig": [cw, ch], "m": [1, 0, 0, 0, 1, 0], "fill": {"color": color},
                       "textart": {"text": spec["text"], "fontName": spec["font"],
                                   "fontStyle": "BOLD" if spec["bold"] else "REGULAR", "fontType": "TTF",
                                   "textShape": "PLAIN", "lineSpacing": 120, "charSpacing": 100, "align": "CENTER",
                                   "pts": pts}}
        return it
    it["shape"] = {"type": "rect", "orig": [cw, ch], "m": [1, 0, 0, 0, 1, 0], "line": None, "fill": None,
                   "box": [0, 0, cw, ch], "radius": 0, "text": {"list": 0, "margin": [0, 0, 0, 0]}}
    it["lists"] = [{"tmp": tmp + "l", "vAlign": "CENTER", "paragraphs": [
        {"tmp": tmp + "p", "ps": ps, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": cs,
         "items": [{"t": spec["text"], "cs": cs}]}]}]
    return it


def _add_shapes(model: dict, spec: dict, paper: tuple[int, int]) -> list[dict]:
    """The new shape items for ``spec`` (the character / paragraph shapes they use are added to ``model``)."""
    pt = spec["size"] or (tile_size(spec["text"], paper) if spec["layout"] == "tile" else fit_size(spec["text"], spec["angle"], paper))
    shapes = model["charShapes"]
    base = copy.deepcopy(shapes[0])
    base.update(faces=[spec["font"]] * 7, size=pt * 100, color=shown_color(spec["color"], spec["transparency"]),
                bold=spec["bold"], italic=False, id=len(shapes), base=0)
    shapes.append(base)
    cs = base["id"]
    paras = model["paraShapes"]
    ps = next((p["id"] for p in paras if p["align"] == "CENTER" and p["lineType"] == "PERCENT" and p["left"] == 0
               and p["right"] == 0 and p["indent"] == 0 and p["heading"]["type"] == "NONE"), None)
    if ps is None:
        like = copy.deepcopy(paras[0])
        like.update(align="CENTER", id=len(paras), base=0, lineValue=100)
        paras.append(like)
        ps = like["id"]
    cw = round(text_width(spec["text"], pt) * 1.08) + 400
    ch = round(pt * 100 * 1.4)
    pw, ph = paper
    items: list[dict] = []
    if spec["layout"] == "center":
        place = {"vertAlign": "CENTER", "horzAlign": "CENTER"}
        if spec["kind"] == "textart" and spec["angle"]:
            # [관찰: 뷰어] a turned text art (turned by a rotation matrix) landed off the middle whatever the offsets
            # (한글 seems to put the unturned box at the offset and then turn it). The turn is kept in the four corner
            # points of an unturned box that is the turned box, which sits in the middle with CENTER/CENTER
            items.append(_new_shape(spec, 0, cw, ch, place, cs, ps, "wm0", corners=True))
            return items
        items.append(_new_shape(spec, 0, cw, ch, place, cs, ps, "wm0"))
        return items
    bw, bh = rot_box(cw, ch, spec["angle"])
    gx, gy = round(bw * 1.15), round(bh * 1.9)
    cols = max(1, (pw - bw) // gx + 1)
    rows = max(1, (ph - bh) // gy + 1)
    while cols * rows > MAX_TILES and (cols > 1 or rows > 1):
        if cols >= rows and cols > 1:
            cols -= 1
        else:
            rows -= 1
    x0 = max(0, (pw - ((cols - 1) * gx + bw)) // 2)
    y0 = max(0, (ph - ((rows - 1) * gy + bh)) // 2)
    n = 0
    for r in range(rows):
        for c in range(cols):
            shift = gx // 2 if r % 2 and cols > 1 and x0 + (cols - 1) * gx + gx // 2 + bw <= pw else 0
            place = {"horzOffset": x0 + c * gx + shift, "vertOffset": y0 + r * gy}
            items.append(_new_shape(spec, n, cw, ch, place, cs, ps, f"wm{n}"))
            n += 1
    return items


def _walk_wm(paragraphs: list[dict]):
    for p in paragraphs:
        for it in p["items"]:
            if it.get("wm"):
                yield p, it
            for lst in it.get("lists") or ():
                yield from _walk_wm(lst.get("paragraphs") or [])


def find(model: dict) -> list[dict]:
    """Every text watermark object of the model (body, headers and 바탕쪽 of every section)."""
    out = []
    for sec in model["sections"]:
        out.extend(it for _, it in _walk_wm(sec["paragraphs"]))
        for mp in sec.get("masterPages") or []:
            out.extend(it for _, it in _walk_wm(mp["paragraphs"]))
    return out


def remove(model: dict) -> int:
    """Delete every text watermark object (and a 바탕쪽 that only held them). Returns how many were removed."""
    count = 0

    def clean(paragraphs: list[dict]) -> None:
        nonlocal count
        for p in paragraphs:
            keep = []
            for it in p["items"]:
                if it.get("wm"):
                    count += 1
                    continue
                for lst in it.get("lists") or ():
                    clean(lst.get("paragraphs") or [])
                keep.append(it)
            p["items"] = keep

    for sec in model["sections"]:
        clean(sec["paragraphs"])
        pages = sec.get("masterPages")
        if pages:
            kept = []
            for mp in pages:
                had = count
                clean(mp["paragraphs"])
                if not (count > had and all(not p["items"] for p in mp["paragraphs"])):
                    kept.append(mp)
            if len(kept) != len(pages):
                sec["masterPages"] = kept
    return count


def apply(model: dict, spec: object, section: int = 0) -> dict:
    """``model`` (a new dict) with the text watermark ``spec`` in ``section``, replacing an earlier one."""
    spec = check_spec(spec)
    out = copy.deepcopy(model)
    remove(out)
    if not 0 <= section < len(out["sections"]):
        raise EditError("no such section")
    sec = out["sections"][section]
    items = _add_shapes(out, spec, paper_size(sec["page"]))
    if spec["kind"] == "header":
        head = next((it for p in sec["paragraphs"] for it in p["items"] if it.get("kind") == "header" and it.get("lists")), None)
        if head is None:
            raise EditError("a text watermark in the header needs a 머리말")
        head["lists"][0]["paragraphs"][0]["items"].extend(items)
        return out
    pages = sec.setdefault("masterPages", [])
    mp = next((m for m in pages if m["type"] == "BOTH"), None)
    if mp is None:
        pw, ph = paper_size(sec["page"])
        mp = {"tmp": "wmmaster", "type": "BOTH", "pageNumber": 0, "pageDuplicate": False, "pageFront": False,
              "width": pw - sec["page"]["left"] - sec["page"]["right"], "height": ph - sec["page"]["top"] - sec["page"]["bottom"],
              "paragraphs": [{"tmp": "wmmasterp", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": 0, "items": []}]}
        pages.append(mp)
    mp["paragraphs"][0]["items"].extend(items)
    return out
