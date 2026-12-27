"""HWP 5.0 BodyText -> HWPX ``Contents/sectionN.xml`` (the reverse of ``SectionWriter`` in writer.py).

Records are first put into a tree by level: a paragraph owns its text, shape, line segment and range tag
records and one CTRL_HEADER per extended control; a control owns the records after it (list headers with their
paragraphs, geometry, ...). Each control becomes the element 한글 writes for it. Whatever has no HWPX
counterpart here raises :class:`HwpError`.
"""

from __future__ import annotations

import struct
from typing import Iterable

from ..hwpx import namespaces as ns
from ..hwpx.xmlwriter import Element
from . import memo5 as M5
from . import records as R
from . import track as TRACK
from .document import EXTENDED_CONTROLS, decode_text
from .to_hwpx_head import Head, Rd, char_of, colorhex, fill_brush, pick
from .writer import text_direction_name
from .writer import (ALIGN_STYLES, ARROW_SIZES, ARROWS, BORDER_TYPES, COLOR_EFFECTS, FIELD_IDS, H_ALIGN, NUM_FORMATS,
                     WIDTHS)

def note_format(code: int) -> str:
    """The OWPML name of a note number shape (0x80 and 0x81 are only for notes [스펙 표 134])."""
    return {0x80: "SYMBOL", 0x81: "USER_CHAR"}.get(code) or pick(NUM_FORMATS, code, "number format")


FIELD_DIRTY = 1 << 15
FIELD_TYPES = {v: k for k, v in reversed(list(FIELD_IDS.items()))}
FIELD_TYPES["%smr"] = "SUMMERY"
NUMBER_KINDS = ["PAGE", "FOOTNOTE", "ENDNOTE", "PICTURE", "TABLE", "EQUATION"]
NUMBERING_TYPES = ["NONE", "PICTURE", "TABLE", "EQUATION"]
SHAPE_IDS = {"$rec": "rect", "$ell": "ellipse", "$lin": "line", "$pol": "polygon", "$arc": "arc", "$cur": "curve",
             "$con": "container", "$pic": "pic", "$ole": "ole"}
GEOMETRY_TAGS = {R.TAG_SHAPE_COMPONENT_LINE: "line", R.TAG_SHAPE_COMPONENT_RECTANGLE: "rect",
                 R.TAG_SHAPE_COMPONENT_ELLIPSE: "ellipse", R.TAG_SHAPE_COMPONENT_ARC: "arc",
                 R.TAG_SHAPE_COMPONENT_POLYGON: "polygon", R.TAG_SHAPE_COMPONENT_CURVE: "curve"}


def param_name(d: bytes) -> str:
    """Item 0x4000 of a parameter set [스펙 표 50-52], or "" """
    try:
        pos = 2 + 2  # set id, item count
        (count,) = struct.unpack_from("<h", d, 2)
        pos = 6
        for _ in range(max(count, 0)):
            item, kind = struct.unpack_from("<HH", d, pos)
            pos += 4
            if kind == 1:
                (n,) = struct.unpack_from("<H", d, pos)
                pos += 2
                text = d[pos: pos + 2 * n].decode("utf-16-le", "replace")
                pos += 2 * n
                if item == 0x4000:
                    return text
            else:
                break
    except struct.error:
        pass
    return ""


class Node:
    __slots__ = ("rec", "children")

    def __init__(self, rec: R.Record) -> None:
        self.rec = rec
        self.children: list[Node] = []

    @property
    def tag(self) -> int:
        return self.rec.tag

    @property
    def data(self) -> bytes:
        return self.rec.data

    def child(self, tag: int) -> "Node | None":
        return next((c for c in self.children if c.rec.tag == tag), None)

    def all(self, tag: int) -> "list[Node]":
        return [c for c in self.children if c.rec.tag == tag]


def build_tree(records: Iterable[R.Record]) -> list[Node]:
    roots: list[Node] = []
    stack: list[Node] = []
    for r in records:
        node = Node(r)
        while stack and stack[-1].rec.level >= r.level:
            stack.pop()
        (stack[-1].children if stack else roots).append(node)
        stack.append(node)
    return roots


def num(value: float) -> str | int:
    """A number as an attribute: integers without a decimal point, floats with up to 10 significant digits."""
    if value == int(value):
        return int(value)
    return format(value, ".10g")


def ctrl_id(data: bytes) -> str:
    return data[:4][::-1].decode("latin-1")


def units_text(units: list[int]) -> str:
    return struct.pack(f"<{len(units)}H", *units).decode("utf-16-le", "replace")


class Section:
    """Converts the records of one BodyText section."""

    def __init__(self, head: Head, warnings: list[str], ids: "Ids", chart_part=None) -> None:
        self.head = head
        self.warnings = warnings
        self.ids = ids
        self.fields: list[tuple[str, str, str]] = []  # open fields: (control id as stored, our id, fieldid)
        self.masters: list[tuple[Element, int]] = []  # (hm:masterPage element, ...) collected from the secPr
        self.chart_part = chart_part
        self.memos: dict[int, tuple[Node, list[Node]]] = {}  # 한글's memos: number -> (LIST_HEADER, paragraphs)

    # -- sections and lists --

    def element(self, roots: list[Node], index: int) -> tuple[Element, list[Element]]:
        root = Element("hs:sec", ns.root_namespace_attrs())
        self.masters = []
        self.section_index = index
        paragraphs = [n for n in roots if n.tag == R.TAG_PARA_HEADER]
        if len(paragraphs) != len(roots):
            raise R.HwpError(f"Section{index} has records outside paragraphs")
        for p in paragraphs:
            root.append(self.paragraph(p))
        if self.fields:
            self.warnings.append(f"Section{index}: a field was never closed")
            self.fields = []
        return root, [m for m, _ in self.masters]

    def list_groups(self, children: list[Node], start: int = 0) -> list[tuple[Node, list[Node]]]:
        """(LIST_HEADER, its paragraphs) pairs among the records of a control."""
        groups: list[tuple[Node, list[Node]]] = []
        i = start
        while i < len(children):
            c = children[i]
            if c.tag == R.TAG_LIST_HEADER:
                paras = []
                j = i + 1
                while j < len(children) and children[j].tag == R.TAG_PARA_HEADER:
                    paras.append(children[j])
                    j += 1
                    if struct.unpack_from("<I", paras[-1].data)[0] & 0x80000000:
                        break
                groups.append((c, paras))
                i = j
            else:
                i += 1
        return groups

    def sub_list(self, header: Node, paras: list[Node], *, text_width: int | None = None, text_height: int = 0,
                 refs: tuple[int, int] = (0, 0)) -> Element:
        prop = struct.unpack_from("<I", header.data, 4)[0] if len(header.data) >= 8 else 0
        el = Element("hp:subList", {
            "id": "", "textDirection": text_direction_name(prop & 7),
            "lineWrap": ["BREAK", "SQUEEZE", "KEEP"][min(prop >> 3 & 3, 2)],
            "vertAlign": ["TOP", "CENTER", "BOTTOM"][min(prop >> 5 & 3, 2)],
            "linkListIDRef": 0, "linkListNextIDRef": 0, "textWidth": text_width or 0, "textHeight": text_height,
            "hasTextRef": refs[0], "hasNumRef": refs[1]})
        for p in paras:
            el.append(self.paragraph(p))
        if not paras:
            raise R.HwpError("a paragraph list has no paragraphs")
        return el

    # -- paragraphs --

    def paragraph(self, node: Node) -> Element:
        d = node.data
        if len(d) < 18:
            raise R.HwpError("PARA_HEADER is too short")
        nchars, _mask, ps, st, brk, n_shapes, n_ranges, n_lines = struct.unpack_from("<IIHBBHHH", d)
        inst = struct.unpack_from("<I", d, 18)[0] if len(d) >= 22 else 0
        if ps >= max(self.head.n_para, 1):
            raise R.HwpError(f"paragraph uses paragraph shape {ps}, which does not exist")
        if st >= max(self.head.n_style, 1):
            raise R.HwpError(f"paragraph uses style {st}, which does not exist")
        text = node.child(R.TAG_PARA_TEXT)
        toks = decode_text(text.data) if text is not None else []
        if not toks or toks[-1].code != 13:
            toks.append(_end_token())
        shape_rec = node.child(R.TAG_PARA_CHAR_SHAPE)
        shapes: list[tuple[int, int]] = []
        if shape_rec is not None:
            shapes = [struct.unpack_from("<II", shape_rec.data, 8 * k) for k in range(len(shape_rec.data) // 8)]
        if not shapes or shapes[0][0] != 0:
            shapes.insert(0, (0, shapes[0][1] if shapes else 0))
        for _, cs in shapes:
            if cs >= max(self.head.n_char, 1):
                raise R.HwpError(f"paragraph uses character shape {cs}, which does not exist")
        ctrls = node.all(R.TAG_CTRL_HEADER)
        ranges: list[tuple[int, int, int]] = []
        range_rec = node.child(R.TAG_PARA_RANGE_TAG)
        if range_rec is not None:
            ranges = [struct.unpack_from("<III", range_rec.data, 12 * k) for k in range(len(range_rec.data) // 12)]
            for a, b, tag in ranges:
                if tag >> 24 != 2:
                    raise R.HwpError(f"range tag type {tag >> 24} (only the highlighter, 2, is converted)")
        p = Element("hp:p", {"id": inst, "paraPrIDRef": ps, "styleIDRef": st, "pageBreak": 1 if brk & 4 else 0,
                             "columnBreak": 1 if brk & 8 else 0, "merged": 0})
        self.runs(p, toks, shapes, ctrls, ranges)
        seg = node.child(R.TAG_PARA_LINE_SEG)
        if seg is not None and len(seg.data) >= 36:
            array = Element("hp:linesegarray")
            for k in range(len(seg.data) // 36):
                pos, vpos, height, text_h, base, spacing, x, width, flags = struct.unpack_from("<I7iI", seg.data, 36 * k)
                array.sub("hp:lineseg", {"textpos": pos, "vertpos": vpos, "vertsize": height, "textheight": text_h,
                                         "baseline": base, "spacing": spacing, "horzpos": x, "horzsize": width,
                                         "flags": flags & 0xFFFFFFFF})
            p.append(array)
        return p

    def runs(self, p: Element, toks: list, shapes: list[tuple[int, int]], ctrls: list[Node],
             ranges: list[tuple[int, int, int]]) -> None:
        st = _RunState(p, shapes[0][1])
        shape_at = 1
        pos = 0
        used = 0
        starts: dict[int, list[int]] = {}
        ends: dict[int, list[int]] = {}
        for a, b, tag in ranges:
            starts.setdefault(a, []).append(tag & 0xFFFFFF)
            ends.setdefault(b, []).append(0)
        for tok in toks:
            while shape_at < len(shapes) and shapes[shape_at][0] <= pos:
                if shapes[shape_at][1] != st.cs:
                    st.new_run(shapes[shape_at][1])
                shape_at += 1
            for _ in ends.pop(pos, []):
                st.inline(Element("hp:markpenEnd"))
            for color in starts.pop(pos, []):
                st.inline(Element("hp:markpenBegin", {"color": colorhex(color, "#FFFF00")}))
            code = tok.code
            if code is None:
                st.units.append(ord(tok.ch))
                st.has_text = True
            elif code == 13:
                pass
            elif code == 10:
                st.inline(Element("hp:lineBreak"))
            elif code == 24:
                st.inline(Element("hp:hyphen"))
            elif code == 30:
                st.inline(Element("hp:nbSpace"))
            elif code == 31:
                st.inline(Element("hp:fwSpace"))
            elif code == 9:
                info = tok.raw[2:14]
                width = struct.unpack_from("<I", info)[0]
                # [추정] leader and kind are the next two words, as 한글's HWPX shows them (leader, type)
                leader, kind = struct.unpack_from("<HH", info, 4)
                st.inline(Element("hp:tab", {"width": width, "leader": leader if leader < 20 else 0,
                                             "type": kind if kind < 8 else 0}))
            elif code == 8:
                st.inline(Element("hp:titleMark", {"ignore": 0}))
            elif code in (TRACK.CODE_BEGIN, TRACK.CODE_END) and TRACK.decode_mark(tok.raw) is not None:
                mark = TRACK.decode_mark(tok.raw)
                attrs = {"Id": mark["id"], "TcId": mark["tc"]}
                if mark["name"].endswith("End"):
                    attrs["paraend"] = mark["paraend"]
                st.inline(Element("hp:" + mark["name"], attrs))
            elif code == 4:
                end = self.field_end(tok.raw)
                if end is not None:
                    st.flush()
                    st.run.append(Element("hp:ctrl", children=[end]))
            elif code in EXTENDED_CONTROLS:
                if used >= len(ctrls):
                    raise R.HwpError("paragraph text has more controls than CTRL_HEADER records")
                node = ctrls[used]
                used += 1
                for el, is_object in self.control(node, code):
                    st.flush()
                    st.run.append(el)
                    st.after_object = is_object
            else:
                raise R.HwpError(f"control character {code} cannot be converted")
            pos += len(tok.raw) // 2
        for _ in ends.pop(pos, []):
            st.inline(Element("hp:markpenEnd"))
        if starts or ends:
            raise R.HwpError("a range tag does not start or end inside the paragraph text")
        if used != len(ctrls):
            raise R.HwpError("paragraph has more CTRL_HEADER records than controls in its text")
        st.finish()

    # -- controls --

    def control(self, node: Node, code: int) -> list[tuple[Element, bool]]:
        """The run children for one extended control: (element, is it an object that ends in an empty hp:t)."""
        cid = ctrl_id(node.data)
        d = node.data
        if cid == "secd":
            return [(self.section_def(node), False)]

        def wrap(el: Element) -> list[tuple[Element, bool]]:
            return [(Element("hp:ctrl", children=[el]), False)]

        if cid == "cold":
            return wrap(self.column_def(d))
        if cid in ("head", "foot"):
            return wrap(self.header_footer(node, cid))
        if cid in ("fn  ", "en  "):
            return wrap(self.note(node, cid))
        if cid == "atno":
            return wrap(self.auto_number(d))
        if cid == "nwno":
            rd = Rd(d, 4)
            attr, number = rd.u32(), rd.u16()
            return wrap(Element("hp:newNum", {"num": number, "numType": pick(NUMBER_KINDS, attr & 15, "number type")}))
        if cid == "pghd":
            attr = Rd(d, 4).u32()
            names = ("hideHeader", "hideFooter", "hideMasterPage", "hideBorder", "hideFill", "hidePageNum")
            return wrap(Element("hp:pageHiding", {n: attr >> k & 1 for k, n in enumerate(names)}))
        if cid == "pgct":
            attr = Rd(d, 4).u32()
            return wrap(Element("hp:pageNumCtrl", {"pageStartsOn": pick(["BOTH", "EVEN", "ODD"], attr & 3, "page parity")}))
        if cid == "pgnp":
            return wrap(self.page_number(d))
        if cid == "bokm":
            return wrap(Element("hp:bookmark", {"name": self.ctrl_name(node)}))
        if cid == "idxm":
            rd = Rd(d, 4)
            first, second = rd.wstr(), rd.wstr()
            return wrap(Element("hp:indexmark", children=[Element("hp:firstKey", children=[first]),
                                                          Element("hp:secondKey", children=[second])]))
        if cid == "tcmt":
            return wrap(self.hidden_comment(node))
        if cid == "tdut":
            return [(self.dutmal(d), False)]
        if cid == "tcps":
            return [(self.compose(d), False)]
        if cid.startswith("%"):
            return wrap(self.field_begin(node, cid))
        if cid == "tbl ":
            return [(self.table(node), True)]
        if cid == "eqed":
            return [(self.equation(node), True)]
        if cid == "gso ":
            return [(self.gso(node), True)]
        if cid == "form":
            return [(self.form(node), True)]
        raise R.HwpError(f"control {cid!r} cannot be converted to HWPX")

    @staticmethod
    def ctrl_name(node: Node) -> str:
        """The name in a CTRL_DATA parameter set (item 0x4000), as the field and bookmark writers store it."""
        data = node.child(R.TAG_CTRL_DATA)
        return "" if data is None else param_name(data.data)

    @staticmethod
    def list_name(header: bytes, pos: int) -> str:
        """The field name of a cell or text box: at ``pos`` of its LIST_HEADER, 0xff and a parameter set
        [관찰: hwplib setting-celltext-by-field.hwp]."""
        if header[pos:pos + 3] != b"\xff\x1b\x02":
            return ""
        return param_name(header[pos + 1:])

    def field_begin(self, node: Node, cid: str) -> Element:
        d = node.data
        rd = Rd(d, 4)
        attr, prop = rd.u32(), rd.u8()
        command = rd.wstr()
        inst = rd.u32() if rd.left() >= 4 else 0
        kind = FIELD_TYPES.get(cid)
        memo = M5.number_of(d) if cid == "%unk" else None
        if memo is not None:
            return self.memo_begin(node, memo, attr, inst)
        if kind is None:
            raise R.HwpError(f"field type {cid!r} cannot be converted to HWPX")
        fid = self.ids.next_field()
        self.fields.append((cid, fid, str(inst)))
        name = self.ctrl_name(node)
        el = Element("hp:fieldBegin", {"id": fid, "type": kind, "name": name, "editable": attr & 1,
                                       "dirty": attr >> 15 & 1, "zorder": -1, "fieldid": inst})
        if kind == "MEMO":  # [추정] see app/memo.py: author and date as parameters, the paragraphs as a subList
            def part(key: str) -> str:
                marker = f"{key}:wstring:"
                at = command.find(marker)
                colon = command.find(":", at + len(marker)) if at >= 0 else -1
                if colon < 0 or not command[at + len(marker): colon].isdigit():
                    return ""
                return command[colon + 1: colon + 1 + int(command[at + len(marker): colon])]

            params = Element("hp:parameters", {"cnt": 4, "name": ""})
            params.sub("hp:integerParam", {"name": "Prop"}, [str(prop)])
            params.sub("hp:stringParam", {"name": "Command"}, [])
            params.sub("hp:stringParam", {"name": "Author"}, [part("Author")])
            params.sub("hp:stringParam", {"name": "CreateDateTime"}, [part("Date")])
            el.append(params)
            groups = self.list_groups(node.children)
            if groups:
                el.append(self.sub_list(groups[0][0], groups[0][1]))
            return el
        params = Element("hp:parameters", {"cnt": 2, "name": ""})
        params.sub("hp:integerParam", {"name": "Prop"}, [str(prop)])
        params.sub("hp:stringParam", {"name": "Command"}, [command])
        el.append(params)
        return el

    def memo_begin(self, node: Node, number: int, attr: int, inst: int) -> Element:
        """한글's memo as the editor writes it to HWPX (app/memo.py, [추정]): author and creation time as parameters and
        the memo's paragraphs as the sub list of the field begin."""
        info = M5.parse_command(M5.command_of(node.data))
        fid = self.ids.next_field()
        self.fields.append(("%%me", fid, str(inst)))
        el = Element("hp:fieldBegin", {"id": fid, "type": "MEMO", "name": "", "editable": attr & 1,
                                       "dirty": attr >> 15 & 1, "zorder": -1, "fieldid": inst})
        from ..app import memo as MEMO

        params = Element("hp:parameters", {"cnt": 7, "name": ""})
        date = M5.date_of(info["low"], info["high"])
        for name, text, string in MEMO.hwpx_params(number, info["author"], date):  # [관찰, public description]
            if name == "Command":  # the file's own command, byte for byte
                text = M5.command_of(node.data)
            params.sub("hp:stringParam" if string else "hp:integerParam", {"name": name}, [text] if text else [])
        el.append(params)
        group = self.memos.pop(number, None)  # (a number used twice keeps its text once)
        if group is not None:
            el.append(self.sub_list(group[0], group[1]))
        else:
            self.warnings.append(f"memo {number} has no text in the file")
        return el

    def field_end(self, raw: bytes) -> "Element | None":
        info = raw[2:14]
        if not self.fields:
            # [관찰] a 한글-saved notice has a lone field end in a body paragraph, with no field start anywhere in the
            # section; 한글 opens and shows it as if it were not there. OWPML has no lone fieldEnd, so it is dropped.
            self.warnings.append(f"Section{getattr(self, 'section_index', 0)}: a field end without a field start was dropped")
            return None
        key = info[:3].decode("latin-1")
        k = len(self.fields) - 1
        while k >= 0 and self.fields[k][0][::-1][:3] != key:
            k -= 1
        if k < 0:
            k = len(self.fields) - 1
        _, fid, inst = self.fields.pop(k)
        return Element("hp:fieldEnd", {"beginIDRef": fid, "fieldid": inst})

    def hidden_comment(self, node: Node) -> Element:
        groups = self.list_groups(node.children)
        if not groups:
            raise R.HwpError("a hidden comment has no text")
        header, paras = groups[0]
        return Element("hp:hiddenComment", children=[self.sub_list(header, paras)])

    @staticmethod
    def auto_number(d: bytes) -> Element:
        rd = Rd(d, 4)
        attr, number, user, prefix, suffix = rd.u32(), rd.u16(), rd.u16(), rd.u16(), rd.u16()
        fmt = attr >> 4 & 0xFF
        el = Element("hp:autoNum", {"num": number, "numType": pick(NUMBER_KINDS, attr & 15, "auto number type")})
        el.sub("hp:autoNumFormat", {"type": note_format(fmt), "userChar": char_of(user),
                                    "prefixChar": char_of(prefix), "suffixChar": char_of(suffix),
                                    "supscript": attr >> 12 & 1})
        return el

    @staticmethod
    def page_number(d: bytes) -> Element:
        positions = ["NONE", "TOP_LEFT", "TOP_CENTER", "TOP_RIGHT", "BOTTOM_LEFT", "BOTTOM_CENTER", "BOTTOM_RIGHT",
                     "OUTSIDE_TOP", "OUTSIDE_BOTTOM", "INSIDE_TOP", "INSIDE_BOTTOM"]
        rd = Rd(d, 4)
        attr, _user, _prefix, _suffix, side = rd.u32(), rd.u16(), rd.u16(), rd.u16(), rd.u16()
        return Element("hp:pageNum", {"pos": pick(positions, attr >> 8 & 15, "page number position"),
                                      "formatType": pick(NUM_FORMATS, attr & 0xFF, "number format"),
                                      "sideChar": char_of(side)})

    @staticmethod
    def dutmal(d: bytes) -> Element:
        rd = Rd(d, 4)
        main, sub = rd.wstr(), rd.wstr()
        pos, ratio, option, style, align = (rd.u32() for _ in range(5))
        names = list(H_ALIGN)
        el = Element("hp:dutmal", {"posType": pick(["TOP", "BOTTOM", "CENTER"], pos, "dutmal position"),
                                   "szRatio": ratio, "option": option, "styleIDRef": style,
                                   "align": pick(names, align, "dutmal alignment")})
        el.sub("hp:mainText", children=[main])
        el.sub("hp:subText", children=[sub])
        return el

    def compose(self, d: bytes) -> Element:
        frames = ["CHAR", "SHAPE_CIRCLE", "SHAPE_REVERSAL_CIRCLE", "SHAPE_RECTANGLE", "SHAPE_REVERSAL_RECTANGLE",
                  "SHAPE_TRIANGLE", "SHAPE_REVERSAL_TIRANGLE", "SHAPE_RHOMBUS", "SHAPE_REVERSAL_RHOMBUS"]
        rd = Rd(d, 4)
        text = rd.wstr()
        frame, size, spread, count = rd.u8(), rd.i8(), rd.u8(), rd.u8()
        el = Element("hp:compose", {"circleType": pick(frames, frame, "compose frame"), "charSz": size,
                                    "composeType": "SPREAD" if spread else "OVERLAP", "composeText": text,
                                    "charPrCnt": count})
        for _ in range(count):
            ref = rd.u32()
            if ref != 0xFFFFFFFF and ref >= max(self.head.n_char, 1):
                raise R.HwpError(f"compose refers to character shape {ref}, which does not exist")
            el.sub("hp:charPr", {"prIDRef": ref})
        return el

    def header_footer(self, node: Node, cid: str) -> Element:
        d = node.data
        rd = Rd(d, 4)
        page, serial = rd.u32(), rd.u32() if rd.left() >= 4 else 0
        groups = self.list_groups(node.children)
        if not groups:
            raise R.HwpError("a header or footer has no text")
        header, paras = groups[0]
        ld = header.data
        width = height = refs = refn = 0
        if len(ld) >= 18:
            width, height, refs, refn = struct.unpack_from("<IIBB", ld, 8)
        el = Element("hp:header" if cid == "head" else "hp:footer",
                     {"id": self.ids.next_object(), "applyPageType": pick(["BOTH", "EVEN", "ODD"], page & 3, "page type")})
        el.append(self.sub_list(header, paras, text_width=width, text_height=height, refs=(refs, refn)))
        return el

    def note(self, node: Node, cid: str) -> Element:
        rd = Rd(node.data, 4)
        number, _prefix, suffix, _shape = rd.u32(), rd.u16(), rd.u16(), rd.u32()
        inst = rd.u32() if rd.left() >= 4 else 0
        groups = self.list_groups(node.children)
        if not groups:
            raise R.HwpError("a note has no text")
        header, paras = groups[0]
        el = Element("hp:footNote" if cid == "fn  " else "hp:endNote",
                     {"number": number, "suffixChar": suffix, "instId": inst})
        el.append(self.sub_list(header, paras))
        return el

    # -- section and column definitions --

    def column_def(self, d: bytes) -> Element:
        f = R.parse_column_def(d)
        attr, count, same, gap = f["attr"], f["count"], f["same"], f["gap"]
        widths = [w for w, _g in f["pairs"]]
        gaps = [g for _w, g in f["pairs"]]
        el = Element("hp:colPr", {"id": "", "type": pick(["NEWSPAPER", "BALANCED_NEWSPAPER", "PARALLEL"], attr & 3, "column type"),
                                  "layout": pick(["LEFT", "RIGHT", "MIRROR"], attr >> 10 & 3, "column layout"),
                                  "colCount": count, "sameSz": 1 if same else 0, "sameGap": gap})
        for w, g in zip(widths, gaps):
            el.sub("hp:colSz", {"width": w, "gap": g})
        ltype, lwidth, lcolor = f["line"]
        if ltype:
            el.sub("hp:colLine", {"type": pick(BORDER_TYPES, ltype, "column line type"),
                                  "width": WIDTHS[lwidth] if lwidth < len(WIDTHS) else WIDTHS[0],
                                  "color": colorhex(lcolor, "#000000")})
        return el

    def section_def(self, node: Node) -> Element:
        rd = Rd(node.data, 4)
        attr, space, line_grid, char_grid, tab_stop = rd.u32(), rd.u16(), rd.u16(), rd.u16(), rd.u32()
        outline, page, pic, tbl, eq = (rd.u16() if rd.left() >= 2 else 0 for _ in range(5))
        if outline and outline > self.head.n_numbering:
            raise R.HwpError(f"section refers to outline numbering {outline}, which does not exist")
        masters = self.list_groups(node.children)
        el = Element("hp:secPr", {"id": "", "textDirection": text_direction_name(attr >> 16 & 7),
                                  "spaceColumns": space, "tabStop": tab_stop, "tabStopVal": tab_stop // 2,
                                  "tabStopUnit": "HWPUNIT", "outlineShapeIDRef": outline, "memoShapeIDRef": 0,
                                  "textVerticalWidthHead": 0, "masterPageCnt": len(masters)})
        el.sub("hp:grid", {"lineGrid": line_grid, "charGrid": char_grid, "wonggojiFormat": attr >> 22 & 1})
        el.sub("hp:startNum", {"pageStartsOn": "BOTH", "page": page, "pic": pic, "tbl": tbl, "equation": eq})
        border = "HIDE_FIRST" if attr >> 3 & 1 else "SHOW_FIRST" if attr >> 8 & 1 else "SHOW_ALL"
        fill = "HIDE_FIRST" if attr >> 4 & 1 else "SHOW_FIRST" if attr >> 9 & 1 else "SHOW_ALL"
        el.sub("hp:visibility", {"hideFirstHeader": attr & 1, "hideFirstFooter": attr >> 1 & 1,
                                 "hideFirstMasterPage": attr >> 2 & 1, "border": border, "fill": fill,
                                 "hideFirstPageNum": attr >> 5 & 1, "hideFirstEmptyLine": attr >> 19 & 1,
                                 "showLineNumber": 0})
        el.sub("hp:lineNumberShape", {"restartType": 0, "countBy": 0, "distance": 0, "startNumber": 0})
        page_def = node.child(R.TAG_PAGE_DEF)
        if page_def is None:
            raise R.HwpError("a section definition has no PAGE_DEF")
        el.append(self.page_pr(page_def.data))
        notes = node.all(R.TAG_FOOTNOTE_SHAPE)
        for k, tag in enumerate(("hp:footNotePr", "hp:endNotePr")):
            if k < len(notes):
                el.append(self.note_pr(tag, notes[k].data, endnote=bool(k)))
        for kind, rec in zip(("BOTH", "EVEN", "ODD"), node.all(R.TAG_PAGE_BORDER_FILL)):
            el.append(self.page_border_fill(kind, rec.data))
        kinds = [t for t, bit in (("BOTH", 29), ("EVEN", 30), ("ODD", 31)) if attr >> bit & 1]
        if len(kinds) != len(masters):  # no (or wrong) bits: by position
            kinds = (["BOTH", "EVEN", "ODD"] + ["ODD"] * len(masters))[:len(masters)]
        for k, (header, paras) in enumerate(masters):
            mid = self.ids.next_master()
            el.sub("hp:masterPage", {"idRef": mid})
            kind = kinds[k]  # secd bits 29/30/31, lists in the order BOTH, EVEN, ODD [관찰]
            master = Element("hm:masterPage", {**ns.root_namespace_attrs(), "id": mid, "type": kind, "pageNumber": 0,
                                               "pageDuplicate": 0, "pageFront": 0})
            width = struct.unpack_from("<I", header.data, 8)[0] if len(header.data) >= 12 else 0
            height = struct.unpack_from("<I", header.data, 12)[0] if len(header.data) >= 16 else 0
            master.append(self.sub_list(header, paras, text_width=width, text_height=height if height < 0x100000 else height & 0xFFFF))
            self.masters.append((master, k))
        return el

    @staticmethod
    def page_pr(d: bytes) -> Element:
        rd = Rd(d)
        width, height, left, right, top, bottom, header, footer, gutter = (rd.i32() for _ in range(9))
        attr = rd.u32() if rd.left() >= 4 else 0
        el = Element("hp:pagePr", {"landscape": "NARROWLY" if attr & 1 else "WIDELY", "width": width, "height": height,
                                   "gutterType": pick(["LEFT_ONLY", "LEFT_RIGHT", "TOP_BOTTOM"], attr >> 1 & 3, "gutter type")})
        el.sub("hp:margin", {"header": header, "footer": footer, "gutter": gutter, "left": left, "right": right,
                             "top": top, "bottom": bottom})
        return el

    @staticmethod
    def note_pr(tag: str, d: bytes, endnote: bool) -> Element:
        rd = Rd(d)
        attr, user, prefix, suffix, new_num = rd.u32(), rd.u16(), rd.u16(), rd.u16(), rd.u16()
        length = rd.i32()
        above, below, between = rd.u16(), rd.u16(), rd.u16()
        ltype, lwidth, lcolor = rd.u8(), rd.u8(), rd.u32()
        places = ["END_OF_DOCUMENT", "END_OF_SECTION"] if endnote else ["EACH_COLUMN", "MERGED_COLUMN", "RIGHT_MOST_COLUMN"]
        el = Element(tag)
        el.sub("hp:autoNumFormat", {"type": note_format(attr & 0xFF), "userChar": char_of(user),
                                    "prefixChar": char_of(prefix), "suffixChar": char_of(suffix),
                                    "supscript": attr >> 12 & 1})
        el.sub("hp:noteLine", {"length": length, "type": pick(BORDER_TYPES, ltype, "note line type"),
                               "width": WIDTHS[lwidth] if lwidth < len(WIDTHS) else WIDTHS[0],
                               "color": colorhex(lcolor, "#000000")})
        el.sub("hp:noteSpacing", {"betweenNotes": between, "belowLine": below, "aboveLine": above})
        el.sub("hp:numbering", {"type": pick(["CONTINUOUS", "ON_SECTION", "ON_PAGE"], attr >> 10 & 3, "note numbering"),
                                "newNum": new_num})
        el.sub("hp:placement", {"place": pick(places, attr >> 8 & 3, "note placement"), "beneathText": attr >> 13 & 1})
        return el

    def page_border_fill(self, kind: str, d: bytes) -> Element:
        rd = Rd(d)
        attr, left, right, top, bottom, ref = rd.u32(), rd.u16(), rd.u16(), rd.u16(), rd.u16(), rd.u16()
        el = Element("hp:pageBorderFill", {"type": kind, "borderFillIDRef": self.head.border(ref),
                                           "textBorder": "PAPER" if attr & 1 else "CONTENT", "headerInside": attr >> 1 & 1,
                                           "footerInside": attr >> 2 & 1,
                                           "fillArea": pick(["PAPER", "PAGE", "BORDER"], attr >> 3 & 3, "fill area")})
        el.sub("hp:offset", {"left": left, "right": right, "top": top, "bottom": bottom})
        return el


class _RunState:
    """Builds the runs of one paragraph: text between controls goes into hp:t, a new run starts at each shape change."""

    def __init__(self, p: Element, cs: int) -> None:
        self.p = p
        self.cs = cs
        self.units: list[int] = []
        self.mixed: list = []  # children of the pending hp:t
        self.has_text = False
        self.after_object = False
        self.run = p.sub("hp:run", {"charPrIDRef": cs})

    def _take_units(self) -> None:
        if self.units:
            self.mixed.append(units_text(self.units))
            self.units = []

    def inline(self, el: Element) -> None:
        self._take_units()
        self.mixed.append(el)
        self.has_text = True

    def flush(self) -> None:
        """Close the pending hp:t before a control is added."""
        self._take_units()
        if self.mixed:
            self.run.sub("hp:t", children=self.mixed)
            self.mixed = []
            self.after_object = False
        self.has_text = False

    def new_run(self, cs: int) -> None:
        self.flush_all()
        self.cs = cs
        self.run = self.p.sub("hp:run", {"charPrIDRef": cs})

    def flush_all(self) -> None:
        self.flush()
        if self.after_object:
            self.run.sub("hp:t")  # 한글 closes a run that ends in a table or picture with an empty hp:t
            self.after_object = False

    def finish(self) -> None:
        self.flush_all()


class Ids:
    """Counters for ids that HWP 5.0 does not store."""

    def __init__(self) -> None:
        self.field = 0
        self.object = 0
        self.master = 0
        self.seen: set[int] = set()

    def unique(self, inst: int) -> int:
        """An object id that is not 0 and not used before (HWP 5.0 files repeat or zero them)."""
        if inst == 0 or inst in self.seen:
            inst = int(self.next_object())
        self.seen.add(inst)
        return inst

    def next_field(self) -> str:
        self.field += 1
        return str(1633046000 + self.field)

    def next_object(self) -> str:
        self.object += 1
        return str(1000000000 + self.object)

    def next_master(self) -> str:
        self.master += 1
        return f"masterpage{self.master - 1}"


class _EndToken:
    code = 13
    ch = ""
    raw = b"\r\x00"


def _end_token() -> _EndToken:
    return _EndToken()


from .to_hwpx_objects import install  # noqa: E402  (adds table, equation and drawing object methods)

install(Section)
