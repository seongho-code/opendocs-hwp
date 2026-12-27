"""Tables, pictures, drawing objects, equations and OLE objects of HWP 5.0 -> HWPX (see to_hwpx_body.py).

The functions here are methods of ``Section``; ``install`` attaches them. Layouts are the ones the writer in
writer.py documents (and the files it was checked against): object common attributes (spec table 69),
SHAPE_COMPONENT (tables 82-86), line/fill/shadow, geometry (4.3.9.2) and the picture record (table 107).
"""

from __future__ import annotations

import struct

from .. import dropcap as DC
from ..hwpx.xmlwriter import Element
from . import records as R
from . import formobj as FO
from . import shape_ext as SX
from .to_hwpx_head import Rd, colorhex, fill_brush, pick
from .writer import ALIGN_STYLES, ARROW_SIZES, ARROWS, BORDER_TYPES, COLOR_EFFECTS, WIDTHS

SHAPE_IDS = {"$rec": "rect", "$ell": "ellipse", "$lin": "line", "$pol": "polygon", "$arc": "arc", "$cur": "curve",
             "$con": "container", "$pic": "pic", "$ole": "ole", "$col": "connectLine", "$tat": "textart",
             "$vid": "video"}
GEOMETRY_TAGS = {R.TAG_SHAPE_COMPONENT_LINE: "line", R.TAG_SHAPE_COMPONENT_RECTANGLE: "rect",
                 R.TAG_SHAPE_COMPONENT_ELLIPSE: "ellipse", R.TAG_SHAPE_COMPONENT_ARC: "arc",
                 R.TAG_SHAPE_COMPONENT_POLYGON: "polygon", R.TAG_SHAPE_COMPONENT_CURVE: "curve",
                 R.TAG_SHAPE_COMPONENT_TEXTART: "textart"}
NUMBERING_TYPES = ["NONE", "PICTURE", "TABLE", "EQUATION"]


def num(value: float):
    if value == int(value):
        return int(value)
    return format(value, ".10g")


class Common:
    """CTRL_HEADER data shared by tables, pictures, drawing objects and equations (spec table 69)."""

    def __init__(self, data: bytes) -> None:
        rd = Rd(data, 4)
        self.attr = rd.u32()
        self.vert, self.horz = rd.i32(), rd.i32()
        self.width, self.height = rd.u32(), rd.u32()
        self.z = rd.i32()
        self.margin = [rd.u16() for _ in range(4)] if rd.left() >= 8 else [0, 0, 0, 0]
        self.inst = rd.u32() if rd.left() >= 4 else 0
        self.hold = rd.i32() == 1 if rd.left() >= 4 else False  # 쪽 나눔 방지: holdAnchorAndSO [추정]
        self.comment = rd.wstr() if rd.left() >= 2 else ""

    @property
    def numbering(self) -> str:
        return NUMBERING_TYPES[self.attr >> 26 & 3]

    @property
    def wrap(self) -> str:
        w = self.attr >> 21 & 7
        return ["SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT"][w] if w < 4 else "SQUARE"

    def attrs(self, **extra) -> dict:
        a = self.attr
        return {"id": self.inst, "zOrder": self.z, "numberingType": self.numbering, "textWrap": self.wrap,
                "textFlow": ["BOTH_SIDES", "LEFT_ONLY", "RIGHT_ONLY", "LARGEST_ONLY"][a >> 24 & 3],
                "lock": 0, "dropcapstyle": DC.style_of(None, self.comment) or "None", **extra}

    def tail(self, el: Element, caption: Element | None, comment: bool = True) -> None:
        """hp:sz, hp:pos, hp:outMargin, the caption and hp:shapeComment, which end every object."""
        a = self.attr
        el.sub("hp:sz", {"width": self.width, "widthRelTo": pick(["PAPER", "PAGE", "COLUMN", "PARA", "ABSOLUTE"], a >> 15 & 7, "width reference"),
                         "height": self.height, "heightRelTo": pick(["PAPER", "PAGE", "ABSOLUTE"], a >> 18 & 3, "height reference"),
                         "protect": a >> 20 & 1})
        aligns = ["TOP", "CENTER", "BOTTOM", "INSIDE", "OUTSIDE"]
        h_aligns = ["LEFT", "CENTER", "RIGHT", "INSIDE", "OUTSIDE"]
        el.sub("hp:pos", {"treatAsChar": a & 1, "affectLSpacing": a >> 2 & 1, "flowWithText": a >> 13 & 1,
                          "allowOverlap": a >> 14 & 1, "holdAnchorAndSO": int(self.hold),
                          "vertRelTo": pick(["PAPER", "PAGE", "PARA"], a >> 3 & 3, "vertical reference"),
                          "horzRelTo": ["PAPER", "PAGE", "COLUMN", "PARA"][a >> 8 & 3],
                          "vertAlign": pick(aligns, a >> 5 & 7, "vertical alignment"),
                          "horzAlign": pick(h_aligns, a >> 10 & 7, "horizontal alignment"),
                          "vertOffset": self.vert, "horzOffset": self.horz})
        el.sub("hp:outMargin", dict(zip(("left", "right", "top", "bottom"), self.margin)))
        if caption is not None:
            el.append(caption)
        if comment or self.comment:
            el.sub("hp:shapeComment", children=[self.comment] if self.comment else [])


def caption(self, node) -> Element | None:
    """The caption: a LIST_HEADER right after the CTRL_HEADER, before the object's own records."""
    own = next((i for i, c in enumerate(node.children)
                if c.tag in (R.TAG_TABLE, R.TAG_SHAPE_COMPONENT, R.TAG_EQEDIT)), len(node.children))
    for header, paras in self.list_groups(node.children[:own]):
        d = header.data
        if len(d) < 18:
            raise R.HwpError("a caption list header is too short")
        attr, width, gap = struct.unpack_from("<IIH", d, 8)
        last = struct.unpack_from("<I", d, 18)[0] if len(d) >= 22 else 0
        el = Element("hp:caption", {"side": ["LEFT", "RIGHT", "TOP", "BOTTOM"][attr & 3], "fullSz": attr >> 2 & 1,
                                    "width": width, "gap": gap, "lastWidth": last})
        el.append(self.sub_list(header, paras))
        return el
    return None


# -- tables --


def table(self, node) -> Element:
    common = Common(node.data)
    common.inst = self.ids.unique(common.inst)
    rec = node.child(R.TAG_TABLE)
    if rec is None:
        raise R.HwpError("a table control has no TABLE record")
    rd = Rd(rec.data)
    attr, rows, cols, spacing = rd.u32(), rd.u16(), rd.u16(), rd.u16()
    margins = [rd.u16() for _ in range(4)]
    row_sizes = [rd.u16() for _ in range(rows)]
    border = rd.u16() if rd.left() >= 2 else 1
    zones = []
    if rd.left() >= 2:
        for _ in range(rd.u16()):
            zones.append([rd.u16() for _ in range(5)])  # start row, column, end row, column, border fill [관찰: 한글 뷰어] (스펙 표 79 names the columns first)
    el = Element("hp:tbl", common.attrs(**{
        "pageBreak": pick(["NONE", "TABLE", "CELL"], attr & 3, "table page break"), "repeatHeader": attr >> 2 & 1,
        "rowCnt": rows, "colCnt": cols, "cellSpacing": spacing, "borderFillIDRef": self.head.border(border),
        "noAdjust": 0}))
    common.tail(el, caption(self, node), comment=False)
    el.sub("hp:inMargin", dict(zip(("left", "right", "top", "bottom"), margins)))
    if zones:
        zl = el.sub("hp:cellzoneList")
        for r0, c0, r1, c1, bf in zones:
            zl.sub("hp:cellzone", {"startRowAddr": r0, "startColAddr": c0, "endRowAddr": r1, "endColAddr": c1,
                                   "borderFillIDRef": self.head.border(bf)})
    after = node.children.index(rec)
    trs = [el.sub("hp:tr") for _ in range(rows)]
    for header, paras in self.list_groups(node.children, after + 1):
        d = header.data
        prop = struct.unpack_from("<I", d, 4)[0]
        col, row, col_span, row_span, w, h = struct.unpack_from("<4HII", d, 8)
        cm = struct.unpack_from("<4H", d, 24)
        bf = struct.unpack_from("<H", d, 32)[0] if len(d) >= 34 else 1
        if row >= rows:
            raise R.HwpError(f"a table cell is in row {row} of {rows}")
        tc = Element("hp:tc", {"name": self.list_name(d, 38), "header": prop >> 18 & 1, "hasMargin": prop >> 16 & 1,
                               "protect": prop >> 17 & 1, "editable": prop >> 19 & 1, "dirty": 0,
                               "borderFillIDRef": self.head.border(bf)})
        tc.append(self.sub_list(header, paras))
        tc.sub("hp:cellAddr", {"colAddr": col, "rowAddr": row})
        tc.sub("hp:cellSpan", {"colSpan": col_span, "rowSpan": row_span})
        tc.sub("hp:cellSz", {"width": w, "height": h})
        tc.sub("hp:cellMargin", dict(zip(("left", "right", "top", "bottom"), cm)))
        trs[row].append(tc)
    return el


# -- equations --


def equation(self, node) -> Element:
    common = Common(node.data)
    common.inst = self.ids.unique(common.inst)
    rec = node.child(R.TAG_EQEDIT)
    if rec is None:
        raise R.HwpError("an equation control has no EQEDIT record")
    rd = Rd(rec.data)
    attr = rd.u32()
    script = rd.wstr()
    base_unit, color, base_line = rd.u32(), rd.u32(), rd.i16()
    version, font = "Equation Version 60", ""
    if rd.left() >= 2:
        save = rd.p
        try:
            rd.u16()  # a zero word 한글 writes; the spec's table 105 lacks it
            version, font = rd.wstr(), rd.wstr()
        except R.HwpError:
            rd.p = save
            try:
                version, font = rd.wstr(), rd.wstr()
            except R.HwpError:
                pass
    el = Element("hp:equation", common.attrs(**{
        "version": version, "baseLine": base_line, "textColor": colorhex(color, "#000000"), "baseUnit": base_unit,
        "lineMode": "LINE" if attr & 1 else "CHAR", "font": font or "HYhwpEQ"}))
    common.tail(el, caption(self, node))
    el.sub("hp:script", children=[script])
    return el


# -- drawing objects and pictures --


def gso(self, node) -> Element:
    common = Common(node.data)
    common.inst = self.ids.unique(common.inst)
    comp = node.child(R.TAG_SHAPE_COMPONENT)
    if comp is None:
        raise R.HwpError("a drawing object has no SHAPE_COMPONENT record")
    return shape_element(self, comp, True, common, caption(self, node))


class Comp:
    """SHAPE_COMPONENT: placement, rotation, matrices and (for drawing objects) line, fill and shadow."""

    def __init__(self, node, top: bool, head, bin_ref) -> None:
        d = node.data
        rd = Rd(d)
        self.cid = rd.raw(4)[::-1].decode("latin-1")
        if top:
            rd.raw(4)
        self.kind = SHAPE_IDS.get(self.cid)
        if self.kind is None:
            raise R.HwpError(f"drawing object type {self.cid!r} cannot be converted to HWPX")
        self.x, self.y = rd.i32(), rd.i32()
        self.group, _version = rd.u16(), rd.u16()
        self.org = (rd.u32(), rd.u32())
        self.cur = (rd.u32(), rd.u32())
        self.flip = rd.u32()
        self.angle, self.cx, self.cy = rd.i16(), rd.i32(), rd.i32()
        count = rd.u16()
        self.trans = list(struct.unpack_from("<6d", d, rd.p))
        rd.p += 48
        self.pairs = []
        for _ in range(count):
            self.pairs.append((list(struct.unpack_from("<6d", d, rd.p)), list(struct.unpack_from("<6d", d, rd.p + 48))))
            rd.p += 96
        self.rd = rd
        self.line = self.fill = self.shadow = None
        if self.kind not in ("pic", "ole", "container", "video") and rd.left() >= 13:
            color, width, attr, outline = rd.u32(), rd.i32(), rd.u32(), rd.u8()
            self.line = line_shape(color, width, attr, outline)
            self.fill = fill_brush(rd, bin_ref) if rd.left() >= 4 else None
            if rd.left() >= 16:
                found = SX.parse_shadow(d, rd.p)
                kind, scolor, sx, sy = rd.u32(), rd.u32(), rd.i32(), rd.i32()
                if kind and found is None:
                    raise R.HwpError(f"shape shadow kind {kind} is not known")
                if found:
                    self.shadow = Element("hp:shadow", {"type": found["type"], "color": found["color"],
                                                        "offsetX": sx, "offsetY": sy, "alpha": found["alpha"]})
                else:
                    self.shadow = Element("hp:shadow", {"type": "NONE", "color": colorhex(scolor, "#B2B2B2"),
                                                        "offsetX": sx, "offsetY": sy, "alpha": 0})
            else:
                self.shadow = Element("hp:shadow", {"type": "NONE", "color": "#B2B2B2", "offsetX": 0, "offsetY": 0, "alpha": 0})


def line_shape(color: int, width: int, attr: int, outline: int = 0) -> Element:
    """hp:lineShape from the line information of a shape or a picture border (spec table 87)."""
    style = attr & 0x3F
    sizes = lambda v: ARROW_SIZES[v] if v < len(ARROW_SIZES) else "MEDIUM_MEDIUM"
    head, tail = attr >> 10 & 0x3F, attr >> 16 & 0x3F
    return Element("hp:lineShape", {
        "color": colorhex(color, "#000000"), "width": width, "style": pick(BORDER_TYPES, style, "line type"),
        "endCap": "FLAT" if attr >> 6 & 1 else "ROUND", "headStyle": pick(ARROWS, head, "arrow head"),
        "tailStyle": pick(ARROWS, tail, "arrow tail"), "headfill": attr >> 30 & 1, "tailfill": attr >> 31 & 1,
        "headSz": sizes(attr >> 22 & 15), "tailSz": sizes(attr >> 26 & 15),
        "outlineStyle": ["NORMAL", "OUTER", "INNER"][min(outline, 2)], "alpha": 0})


def matrix(tag: str, m: list[float]) -> Element:
    return Element(tag, {f"e{k + 1}": num(v) for k, v in enumerate(m)})


def shape_element(self, node, top: bool, common: Common | None, cap: Element | None, level: int = 0) -> Element:
    comp = Comp(node, top, self.head, self.head.bin_ref)
    kind = comp.kind
    inst = common.inst if common is not None else self.ids.next_object()
    if common is not None:
        attrs = common.attrs(href="", groupLevel=comp.group, instid=inst)
    else:
        attrs = {"id": inst, "zOrder": 0, "numberingType": "NONE", "textWrap": "TOP_AND_BOTTOM",
                 "textFlow": "BOTH_SIDES", "lock": 0, "dropcapstyle": "None", "href": "", "groupLevel": comp.group,
                 "instid": inst}
    geo = {c.tag: c for c in node.children if c.tag in GEOMETRY_TAGS}
    pic_rec = node.child(R.TAG_SHAPE_COMPONENT_PICTURE)
    ole_rec = node.child(R.TAG_SHAPE_COMPONENT_OLE)
    if kind == "pic":
        if pic_rec is None:
            raise R.HwpError("a picture has no SHAPE_COMPONENT_PICTURE record")
        attrs["instid"] = struct.unpack_from("<I", pic_rec.data, 74)[0] if len(pic_rec.data) >= 78 else inst
        attrs["reverse"] = 0
    if kind == "line":
        attrs["isReverseHV"] = 0
    el_tag = "hp:" + kind
    el = Element(el_tag, attrs)
    if kind == "video":
        video_rec = node.child(R.TAG_VIDEO_DATA)
        if video_rec is None:
            raise R.HwpError("a video object has no VIDEO_DATA record")
        return video_element(self, el, comp, video_rec, common, cap)
    if kind == "ole":
        if ole_rec is None:
            raise R.HwpError("an OLE object has no SHAPE_COMPONENT_OLE record")
        return ole_element(self, el, comp, ole_rec, common, cap)
    flat = kind in ("line", "connectLine")
    if flat and common is not None:  # [관찰] 한글 does not draw a HWPX line whose width or height is 0
        common.width, common.height = max(common.width, 1), max(common.height, 1)
    org = (max(comp.org[0], 1), max(comp.org[1], 1)) if flat else comp.org
    cur = (max(comp.cur[0], 1), max(comp.cur[1], 1)) if flat else comp.cur
    el.sub("hp:offset", {"x": comp.x, "y": comp.y})
    el.sub("hp:orgSz", {"width": org[0], "height": org[1]})
    el.sub("hp:curSz", {"width": cur[0], "height": cur[1]})
    el.sub("hp:flip", {"horizontal": comp.flip & 1, "vertical": comp.flip >> 1 & 1})
    el.sub("hp:rotationInfo", {"angle": comp.angle, "centerX": comp.cx, "centerY": comp.cy, "rotateimage": 1})
    render = el.sub("hp:renderingInfo")
    render.append(matrix("hc:transMatrix", comp.trans))
    for sca, rot in comp.pairs:
        render.append(matrix("hc:scaMatrix", sca))
        render.append(matrix("hc:rotMatrix", rot))
    if kind == "pic":
        picture_body(self, el, comp, pic_rec)
    elif kind == "container":
        rd = comp.rd
        count = rd.u16()
        ids = [rd.raw(4)[::-1].decode("latin-1") for _ in range(count)]
        children = [c for c in node.children if c.tag == R.TAG_SHAPE_COMPONENT]
        if len(children) != count:
            raise R.HwpError(f"a container lists {count} objects but has {len(children)}")
        for c in children:
            el.append(shape_element(self, c, False, None, None))
    else:
        if comp.line is not None:
            el.append(comp.line)
        if comp.fill is not None:
            el.append(comp.fill)
        if comp.shadow is not None:
            el.append(comp.shadow)
        groups = self.list_groups(node.children)
        if groups:
            header, paras = groups[0]
            d = header.data
            margins = struct.unpack_from("<4H", d, 8) if len(d) >= 16 else (283, 283, 283, 283)
            last = struct.unpack_from("<I", d, 16)[0] if len(d) >= 20 else 0
            editable = int(d[28:32] == b"\1\0\0\0")
            draw = Element("hp:drawText", {"lastWidth": last, "name": self.list_name(d, 32), "editable": editable})
            sub = self.sub_list(header, paras)
            own, nxt = struct.unpack_from("<II", d, 20) if len(d) >= 28 else (0, 0)
            if own or nxt:  # 글상자 연결 [관찰: 한글 뷰어, docs/hwp5-notes.md]
                sub.attrs.update({"id": str(own) if own else "", "linkListIDRef": own, "linkListNextIDRef": nxt})
            draw.append(sub)
            draw.sub("hp:textMargin", dict(zip(("left", "right", "top", "bottom"), margins)))
            el.append(draw)
        geometry(self, el, kind, node, geo)
    if common is not None:
        common.tail(el, cap)
    return el


def picture_body(self, el: Element, comp: Comp, rec) -> None:
    rd = Rd(rec.data)
    color, width, lattr = rd.u32(), rd.i32(), rd.u32()
    coords = [rd.i32() for _ in range(8)]
    clip = [rd.i32() for _ in range(4)]  # left, top, right, bottom
    margin = [rd.u16() for _ in range(4)]
    contrast, bright, effect, bin_id = rd.i8(), rd.i8(), rd.u8(), rd.u16()  # contrast first [관찰: 한글 viewer]
    alpha = rd.u8() if rd.left() else 0
    inst = rd.u32() if rd.left() >= 4 else 0
    effects_el = Element("hp:effects")
    dim = (clip[2], clip[3])
    if rd.left() >= 4:
        flags = rd.u32()
        if flags:
            effects(effects_el, rd, flags)
        if rd.left() >= 8:
            dim = (rd.u32(), rd.u32())
    if width > 0:  # a picture without a border has width 0 (and 한글's arrow flag bits in the attribute)
        line = line_shape(color, width, lattr)
        line.attrs["alpha"] = alpha
        el.append(line)
        alpha = 0  # a bordered picture's byte is the border's transparency
    el.sub("hp:imgRect", children=[Element(f"hc:pt{k}", {"x": coords[2 * k], "y": coords[2 * k + 1]}) for k in range(4)])
    el.sub("hp:imgClip", {"left": clip[0], "right": clip[2], "top": clip[1], "bottom": clip[3]})
    el.sub("hp:inMargin", dict(zip(("left", "right", "top", "bottom"), margin)))
    el.sub("hp:imgDim", {"dimwidth": dim[0], "dimheight": dim[1]})
    effects_names = ["REAL_PIC", "GRAY_SCALE", "BLACK_WHITE", "PATTERN8x8"]
    el.sub("hc:img", {"binaryItemIDRef": self.head.bin_ref(bin_id), "bright": bright, "contrast": contrast,
                      "effect": effects_names[effect] if effect < len(effects_names) else "REAL_PIC", "alpha": alpha})
    el.append(effects_el)


def effects(parent: Element, rd: Rd, flags: int) -> None:
    """Picture effects (spec tables 108-115), the reverse of ``picture_effects`` in writer.py."""

    def color_block() -> Element:
        kind, rgb, count = rd.i32(), rd.u32(), rd.u32()
        if kind != 0:
            raise R.HwpError(f"picture effect color type {kind} cannot be converted")
        c = Element("hp:effectsColor", {"type": "RGB", "schemeIdx": -1, "systemIdx": -1, "presetIdx": -1})
        c.sub("hp:rgb", {"r": rgb >> 16 & 255, "g": rgb >> 8 & 255, "b": rgb & 255})
        for _ in range(count):
            t, v = rd.i32(), rd.f32()
            c.sub("hp:effect", {"type": pick(COLOR_EFFECTS, t - 500, "color effect"), "value": num(round(v, 6))})
        return c

    def f(v: float):
        return num(round(v, 6))

    if flags & 1:
        style, alpha, radius, direction, distance, align = rd.i32(), rd.f32(), rd.f32(), rd.f32(), rd.f32(), rd.i32()
        skx, sky, scx, scy, rot = rd.f32(), rd.f32(), rd.f32(), rd.f32(), rd.i32()
        e = parent.sub("hp:shadow", {"style": "INSIDE" if style else "OUTSIDE", "alpha": f(alpha), "radius": f(radius),
                                     "direction": f(direction), "distance": f(distance),
                                     "alignStyle": pick(ALIGN_STYLES, align, "shadow alignment"), "rotationStyle": rot})
        e.sub("hp:skew", {"x": f(skx), "y": f(sky)})
        e.sub("hp:scale", {"x": f(scx), "y": f(scy)})
        e.append(color_block())
    if flags & 2:
        alpha, radius = rd.f32(), rd.f32()
        e = parent.sub("hp:glow", {"alpha": f(alpha), "radius": f(radius)})
        e.append(color_block())
    if flags & 4:
        parent.sub("hp:softEdge", {"radius": f(rd.f32())})
    if flags & 8:
        align, radius, direction, distance = rd.i32(), rd.f32(), rd.f32(), rd.f32()
        skx, sky, scx, scy, rot = rd.f32(), rd.f32(), rd.f32(), rd.f32(), rd.i32()
        a_start, p_start, a_end, p_end, fade = rd.f32(), rd.f32(), rd.f32(), rd.f32(), rd.f32()
        e = parent.sub("hp:reflection", {"alignStyle": pick(ALIGN_STYLES, align, "reflection alignment"),
                                         "radius": f(radius), "direction": f(direction), "distance": f(distance),
                                         "rotationStyle": rot, "fadeDirection": f(fade)})
        e.sub("hp:skew", {"x": f(skx), "y": f(sky)})
        e.sub("hp:scale", {"x": f(scx), "y": f(scy)})
        e.sub("hp:alpha", {"start": f(a_start), "end": f(a_end)})
        e.sub("hp:pos", {"start": f(p_start), "end": f(p_end)})


def geometry(self, el: Element, kind: str, node, geo: dict) -> None:
    wanted = {"line": R.TAG_SHAPE_COMPONENT_LINE, "rect": R.TAG_SHAPE_COMPONENT_RECTANGLE,
              "ellipse": R.TAG_SHAPE_COMPONENT_ELLIPSE, "arc": R.TAG_SHAPE_COMPONENT_ARC,
              "polygon": R.TAG_SHAPE_COMPONENT_POLYGON, "curve": R.TAG_SHAPE_COMPONENT_CURVE,
              "connectLine": R.TAG_SHAPE_COMPONENT_LINE, "textart": R.TAG_SHAPE_COMPONENT_TEXTART}[kind]
    rec = geo.get(wanted)
    if rec is None:
        raise R.HwpError(f"a {kind} has no geometry record")
    rd = Rd(rec.data)

    def pt(tag: str) -> Element:
        return Element("hc:" + tag, {"x": rd.i32(), "y": rd.i32()})

    arc_types = ["NORMAL", "PIE", "CHORD"]
    if kind == "connectLine":
        conn = SX.parse_connect(rec.data)
        if conn is None:
            raise R.HwpError("a connect line record could not be read")
        el.attrs["type"] = conn["connType"]
        for tag, p, ref in (("startPt", conn["points"][0], conn["start"]), ("endPt", conn["points"][1], conn["end"])):
            el.sub("hp:" + tag, {"x": p[0], "y": p[1], "subjectIDRef": ref["ref"] if ref else 0,
                                 "subjectIdx": ref["idx"] if ref else 0})
        if conn["ctrl"]:
            cp = el.sub("hp:controlPoints")
            for x, y, t in conn["ctrl"]:
                cp.sub("hp:point", {"x": x, "y": y, "type": t})
    elif kind == "textart":
        ta = SX.parse_textart(rec.data)
        if ta is None:
            raise R.HwpError("a text art record could not be read")
        el.attrs["text"] = ta["text"]
        for k, (x, y) in enumerate(ta["pts"]):
            el.sub(f"hc:pt{k}", {"x": x, "y": y})
        el.sub("hp:textartPr", {"fontName": ta["fontName"], "fontStyle": ta["fontStyle"], "fontType": ta["fontType"],
                                "textShape": ta["textShape"], "lineSpacing": ta["lineSpacing"],
                                "charSpacing": ta["charSpacing"], "align": ta["align"]})
    elif kind == "line":
        a, b = pt("startPt"), pt("endPt")
        el.attrs["isReverseHV"] = rd.u32() & 1 if rd.left() >= 4 else 0
        el.children.extend([a, b])
    elif kind == "rect":
        el.attrs["ratio"] = rd.u8()
        for k in range(4):
            el.append(pt(f"pt{k}"))
    elif kind == "ellipse":
        attr = rd.u32()
        el.attrs.update({"intervalDirty": attr & 1, "hasArcPr": attr >> 1 & 1,
                         "arcType": pick(arc_types, attr >> 2 & 0xFF, "arc type")})
        for tag in ("center", "ax1", "ax2", "start1", "end1", "start2", "end2"):
            el.append(pt(tag))
    elif kind == "arc":
        # 25 bytes: kind, center, axes (the spec says 28, with a leading attribute word)
        if len(rec.data) % 4 == 0 and len(rec.data) >= 28:
            rd.u32()
            arc = 0
        else:
            arc = rd.u8()
        el.attrs["type"] = pick(arc_types, arc, "arc type")
        for tag in ("center", "ax1", "ax2"):
            el.append(pt(tag))
    elif kind == "polygon":
        n = rd.i32()
        if not 0 <= n < 100000:
            raise R.HwpError("a polygon with an impossible number of points")
        for _ in range(n):
            el.append(Element("hc:pt", {"x": rd.i32(), "y": rd.i32()}))
    elif kind == "curve":
        n = rd.i32()
        if not 0 <= n < 100000:
            raise R.HwpError("a curve with an impossible number of points")
        points = [(rd.i32(), rd.i32()) for _ in range(n)]
        kinds = list(rd.raw(max(n - 1, 0)))
        for k in range(max(n - 1, 0)):
            el.sub("hp:seg", {"type": "CURVE" if kinds[k] else "LINE", "x1": points[k][0], "y1": points[k][1],
                              "x2": points[k + 1][0], "y2": points[k + 1][1]})


def ole_element(self, el: Element, comp: Comp, rec, common: Common | None, cap: Element | None) -> Element:
    rd = Rd(rec.data)
    attr = rd.u32()
    ex, ey, bin_id = rd.i32(), rd.i32(), rd.u16()
    color, width, lattr = (rd.u32(), rd.i32(), rd.u32()) if rd.left() >= 12 else (0, 0, 0)
    kinds = ["UNKNOWN", "EMBEDDED", "LINK", "STATIC", "EQUATION"]
    aspects = {1: "CONTENT", 2: "THUMB_NAIL", 4: "ICON", 8: "DOC_PRINT"}
    el.attrs.update({"objectType": pick(kinds, attr >> 16 & 63, "OLE object type"),
                     "binaryItemIDRef": self.head.bin_ref(bin_id), "hasMoniker": attr >> 8 & 1,
                     "drawAspect": aspects.get(attr & 0xFF, "CONTENT"), "eqBaseLine": attr >> 9 & 0x7F})
    el.sub("hp:offset", {"x": comp.x, "y": comp.y})
    el.sub("hp:orgSz", {"width": comp.org[0], "height": comp.org[1]})
    el.sub("hp:curSz", {"width": comp.cur[0], "height": comp.cur[1]})
    el.sub("hp:flip", {"horizontal": comp.flip & 1, "vertical": comp.flip >> 1 & 1})
    el.sub("hp:rotationInfo", {"angle": comp.angle, "centerX": comp.cx, "centerY": comp.cy, "rotateimage": 1})
    render = el.sub("hp:renderingInfo")
    render.append(matrix("hc:transMatrix", comp.trans))
    for sca, rot in comp.pairs:
        render.append(matrix("hc:scaMatrix", sca))
        render.append(matrix("hc:rotMatrix", rot))
    el.sub("hc:extent", {"x": ex, "y": ey})
    el.append(line_shape(color, width, lattr))
    if common is not None:
        common.tail(el, cap)
        part = self.chart_part(bin_id) if self.chart_part is not None else None
        if part is not None:
            return chart_switch(el, part)
    return el


def video_element(self, el: Element, comp: Comp, rec, common: Common | None, cap: Element | None) -> Element:
    """``hp:video`` from a ``$vid`` object and its VIDEO_DATA record (spec 4.3.9.8; the attribute names are [추정])."""
    from ..app import video as VID

    data = VID.parse_record(rec.data)
    if data is None:
        raise R.HwpError("the VIDEO_DATA record cannot be read")
    web = data["type"] == "web"
    el.attrs.update({"videotype": "Web" if web else "Local", "fileIDRef": "" if web else self.head.bin_ref(data["file"]),
                     "imageIDRef": self.head.bin_ref(data["poster"]) if data["poster"] in self.head.bins else "",
                     "tag": data["tag"]})
    el.sub("hp:offset", {"x": comp.x, "y": comp.y})
    el.sub("hp:orgSz", {"width": comp.org[0], "height": comp.org[1]})
    el.sub("hp:curSz", {"width": comp.cur[0], "height": comp.cur[1]})
    el.sub("hp:flip", {"horizontal": comp.flip & 1, "vertical": comp.flip >> 1 & 1})
    el.sub("hp:rotationInfo", {"angle": comp.angle, "centerX": comp.cx, "centerY": comp.cy, "rotateimage": 1})
    render = el.sub("hp:renderingInfo")
    render.append(matrix("hc:transMatrix", comp.trans))
    for sca, rot in comp.pairs:
        render.append(matrix("hc:scaMatrix", sca))
        render.append(matrix("hc:rotMatrix", rot))
    if common is not None:
        common.tail(el, cap)
    return el


OOXMLCHART = "http://www.hancom.co.kr/hwpml/2016/ooxmlchart"


def chart_switch(ole: Element, href: str) -> Element:
    """The form 한글 2018+ writes for a chart: ``hp:switch`` > ``hp:case`` (hp:chart) and ``hp:default`` (the OLE object).

    ``hp:chart`` has the common object attributes and the size, position and margins; its data is the part ``href``
    [관찰: files saved by 한글 2024, see docs/editor-notes.md]."""
    keep = ("id", "zOrder", "numberingType", "textWrap", "textFlow", "lock", "dropcapstyle")
    chart = Element("hp:chart", {**{k: ole.attrs[k] for k in keep if k in ole.attrs}, "chartIDRef": href})
    for child in ole.children:
        if getattr(child, "tag", "") in ("hp:sz", "hp:pos", "hp:outMargin", "hp:caption"):
            chart.append(child)
    switch = Element("hp:switch")
    case = switch.sub("hp:case", {"hp:required-namespace": OOXMLCHART})
    case.append(chart)
    default = switch.sub("hp:default")
    default.append(ole)
    return switch


# -- form objects --


def form(self, node) -> Element:
    """양식 개체: ``form`` CTRL_HEADER (object common) + FORM_OBJECT -> hp:btn / hp:checkBtn / ... (see formobj.py)."""
    common = Common(node.data)
    common.inst = self.ids.unique(common.inst)
    rec = node.child(FO.TAG_FORM_OBJECT)
    if rec is None:
        raise R.HwpError("a form object control has no FORM_OBJECT record")
    try:
        _, f = FO.read(rec.data)
    except (struct.error, ValueError) as exc:
        raise R.HwpError(f"unreadable form object: {exc}") from None
    el = Element("hp:" + f.kind, {**common.attrs(), **{a: f.attrs[a] for a in FO.attr_order(f.kind)}})
    el.sub("hp:formCharPr", {a: f.attrs[a] for a in FO.CHAR_ATTRS})
    for tag, attrs, text in FO.element_children(f):
        el.sub("hp:" + tag, attrs, children=[text] if text else [])
    common.tail(el, None, comment=False)
    return el


def install(cls) -> None:
    cls.form = form
    cls.table = table
    cls.equation = equation
    cls.gso = gso
