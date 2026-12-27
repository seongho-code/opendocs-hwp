"""HWP 5.0 document ⇄ editor model.

Section records are read into a tree by level (a paragraph and its records,
controls and the paragraph lists inside them). Saving rebuilds only the
paragraphs whose own content changed; their controls are moved as whole
subtrees, and every other record is written back as it was.
"""

from __future__ import annotations

import copy
import difflib
import re
import secrets
import struct
from typing import Any, Iterable

from ..hwpx import linenumber as LN
from ..hwp5 import records as R
from ..hwp5.cfb import CompoundFile
from ..hwp5.document import EXTENDED_CONTROLS, HwpFile, _field_name, _Tok, _units, decode_text
from ..hwp5.writer import FIELD_IDS, SectionWriter, _cid, _ctrl_chars, text_direction, text_direction_name, _wstr as _wstr_out
from ..hwpx.editor import _to_et
from ..hwpx.picture import PictureNode
from ..hwpx.section import WriteContext
from ..hwpx import namespaces as ns
from . import clone as CLONE
from . import sections as secs
from . import masterpage as MP
from . import notes as NOTES
from . import columns as COLS
from .furniture import FURNITURE_KINDS, build_hwp5, check_model as check_furniture
from . import marks
from . import numbering as NUM
from . import ole as OLEA
from . import oleobj as OO
from . import video as VID
from .. import chart as CH
from .. import dropcap as DC
from . import textwm as TW
from .. import ole as OLE
import xml.etree.ElementTree as ET
from .hwpx_model import mat_mul, table_shell
from .pictures import fill_dims, UploadStore, check_new_picture, check_resize
from . import grouping as GRP
from . import objects as OBJ
from . import picfx as PFX
from . import tables2 as T2
from . import shapes3 as S3
from ..hwp5 import shape_ext as SX
from . import equations as EQ
from . import textobj as TX
from . import memo as MEMO
from . import forms as FORMS
from ..hwp5 import formobj as FO
from . import cellzones as CZ
from . import styles
from . import track as TRK
from ..hwp5 import track as HTRACK
from ..hwp5 import memo5 as M5
from ..hwp5 import to_hwpx_body as HBODY
from . import docinfo
from . import scriptmodel
from . import lineends as LE
from .common import (
    ALIGNS, AUTO_NUMBER_TYPES, BORDER_TYPES, BORDER_WIDTHS, HEADINGS, LINE_TYPES, NUM_FORMATS,
    PAGE_NUMBER_POSITIONS, UNDERLINES, LINE_SHAPES, OUTLINES, SHADOWS, SYM_MARKS, TAB_TYPES, LINE_WRAPS, V_ALIGN_PARA, BREAK_LATIN,
    EditError, Registry, check_border_refs, check_tab_refs, new_tab_defs, check_heading_refs, check_table, check_unique_keys,
    check_fill_image, color_hex, field_guide, line_list, merged_items, new_border_fills, new_shapes,
    shallow, table_cells, table_id, table_struct, text_dir)

#: Character controls shown as text in the editor, and back.
CHAR_OF_CODE = {9: "\t", 10: "\n", 24: "­", 30: " ", 31: " "}
CODE_OF_CHAR = {v: k for k, v in CHAR_OF_CODE.items()}
ALIGN3 = ("LEFT", "CENTER", "RIGHT")
DEFAULT_TAB = struct.pack("<8H", 9, 0, 0, 0, 0, 0, 0, 9)
DEFAULT_LINE_SEG = struct.pack("<9i", 0, 0, 1000, 1000, 850, 600, 0, 0, 0x60000)
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp",
        "svg": "image/svg+xml", "webp": "image/webp"}

CTRL_KINDS = {"secd": "secd", "cold": "cold", "head": "header", "foot": "footer", "fn  ": "footnote",
              "en  ": "endnote", "atno": "autoNum", "nwno": "newNum", "pgnp": "pageNum", "pghd": "pageHiding",
              "pgct": "pageOddEven", "tbl ": "table", "eqed": "equation", "form": "form", "bokm": "bookmark",
              "idxm": "indexMark", "tdut": "dutmal", "tcps": "compose", "tcmt": "comment"}


# ---------------------------------------------------------------------------
# Record tree
# ---------------------------------------------------------------------------


_MARK_CODES = frozenset((HTRACK.CODE_BEGIN, HTRACK.CODE_END))


def _text_dir(prop: int) -> dict:
    """{"textDir": ...} from the property of a vertical list's header (세로쓰기), {} of a horizontal one."""
    value = prop & 7
    return {"textDir": text_direction_name(value)} if value else {}


def picture_dim(data: bytes, spans: list | None) -> tuple[int, int] | None:
    """The original image size of a SHAPE_COMPONENT_PICTURE record: the two u32 right after the picture effects
    (spec table 116). [관찰] 한글 5.1 writes one more byte after them (91-byte records without effects), so the
    size is not simply the last 8 bytes. None when the record has no size or the effects cannot be read."""
    if spans is None:
        return None
    end = spans[-1][2] if spans else PFX.POSITION_OFFSET + 4
    if len(data) < end + 8:
        return None
    dim = struct.unpack_from("<2I", data, end)
    return dim if dim[0] and dim[1] else None


HP_TAG = "{%s}" % ns.HP


class Node:
    __slots__ = ("rec", "children")

    def __init__(self, rec: R.Record, children: list["Node"] | None = None) -> None:
        self.rec = rec
        self.children = children if children is not None else []

    def child(self, tag: int) -> "Node | None":
        return next((c for c in self.children if c.rec.tag == tag), None)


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


def flatten(nodes: Iterable[Node]) -> list[R.Record]:
    out: list[R.Record] = []

    def visit(n: Node) -> None:
        out.append(n.rec)
        for c in n.children:
            visit(c)

    for n in nodes:
        visit(n)
    return out


def relevel(node: Node, level: int) -> None:
    delta = level - node.rec.level
    if not delta:
        return

    def visit(n: Node) -> None:
        n.rec.level += delta
        for c in n.children:
            visit(c)

    visit(node)


def _parent_of(node: "Node", target: "Node") -> "Node | None":
    for c in node.children:
        if c is target:
            return node
        found = _parent_of(c, target)
        if found is not None:
            return found
    return None


_NOT_PLAIN = re.compile("[\x00-\x1f\ud800-\udfff\U00010000-\U0010ffff]")  # (a pair is two WCHARs: positions differ)


def _parent_map(root: "Node") -> "dict[int, Node]":
    """id(node) -> its parent, for every node below ``root`` (what _parent_of finds, for all nodes at once)."""
    out: dict[int, Node] = {}
    stack = [root]
    while stack:
        n = stack.pop()
        for c in n.children:
            out[id(c)] = n
            stack.append(c)
    return out


def _wstr(data: bytes, pos: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<H", data, pos)
    pos += 2
    return data[pos: pos + 2 * n].decode("utf-16-le", "replace"), pos + 2 * n


def parse_numbering(d: bytes) -> dict:
    """A NUMBERING record split into its parts (spec 표 38): ``heads`` (per level the raw 12-byte head, the format
    string and the start number), the numbering's ``start``, whether the per-level start numbers are there
    (``has_starts``, 5.0.2.5+; ``ext_starts`` for levels 8-10, 5.1.0.0+) and the bytes after what is known (``tail``).
    A truncated record gives the levels that could be read."""
    heads: list[dict] = []
    out = {"heads": heads, "start": 1, "has_starts": False, "ext_starts": False, "tail": b""}
    pos = 0
    try:
        for _ in range(7):
            raw = d[pos: pos + 12]
            if len(raw) < 12:
                raise struct.error("short head")
            text, nxt = _wstr(d, pos + 12)
            heads.append({"raw": raw, "format": text, "start": 1})
            pos = nxt
        (out["start"],) = struct.unpack_from("<H", d, pos)
        pos += 2
        if pos + 28 <= len(d):
            for lv in range(7):
                heads[lv]["start"] = struct.unpack_from("<I", d, pos + 4 * lv)[0]
            pos += 28
            out["has_starts"] = True
        for _ in range(7, 10):
            if pos + 14 > len(d):
                break
            raw = d[pos: pos + 12]
            text, nxt = _wstr(d, pos + 12)
            heads.append({"raw": raw, "format": text, "start": 1})
            pos = nxt
        if len(heads) > 7 and pos + 4 * (len(heads) - 7) <= len(d):
            for lv in range(7, len(heads)):
                heads[lv]["start"] = struct.unpack_from("<I", d, pos)[0]
                pos += 4
            out["ext_starts"] = True
    except struct.error:
        pass
    out["tail"] = d[pos:]
    return out


def _utf16(text: str) -> bytes:
    data = text.encode("utf-16-le")
    return struct.pack("<H", len(data) // 2) + data


def _head_raw(h: dict, numbering: bool, old: bytes | None = None) -> bytes:
    """The 12-byte paragraph head (표 39) of the head fields ``h``; bits ``h`` does not own are kept from ``old``."""
    attr = struct.unpack_from("<I", old)[0] if old else 0
    return struct.pack("<IhhI", NUM.head_attr(h, numbering, attr), h["widthAdjust"], h["textOffset"],
                       0xFFFFFFFF if h["charShape"] is None else h["charShape"])


FIELD_DIRTY = 1 << 15  # field attribute bit 15: the field's content was modified


#: Field control id -> the field type the model (and HWPX) names it by. Other ids stay as they are in the file.
FIELD_TYPE_OF_ID = {"%clk": "CLICK_HERE", "%hlk": "HYPERLINK", "%%me": "MEMO", "%mmg": "MAILMERGE",
                    **{v: k for k, v in FIELD_IDS.items() if k.startswith("REVISION_")}}


def _field_command(data: bytes) -> str:
    """The command string of a field's CTRL_HEADER (ctrl id, attribute, other byte, WORD length, WCHARs)."""
    if len(data) < 11:
        return ""
    (n,) = struct.unpack_from("<H", data, 9)
    return data[11: 11 + 2 * n].decode("utf-16-le", "replace")


def _ctrl_id(data: bytes) -> str:
    return data[:4][::-1].decode("latin-1")


def _colorref(value: str) -> int:
    return int(value[5:7], 16) << 16 | int(value[3:5], 16) << 8 | int(value[1:3], 16)


# ---------------------------------------------------------------------------
# DocInfo
# ---------------------------------------------------------------------------


class DocInfo:
    """The parts of DocInfo the editor shows (fonts, shapes, numbering, styles, binaries)."""

    def __init__(self, records: list[R.Record]) -> None:
        self.records = records
        by_tag: dict[int, list[R.Record]] = {}
        for r in records:
            by_tag.setdefault(r.tag, []).append(r)
        self.by_tag = by_tag
        counts = [0] * 18
        mapping = by_tag.get(R.TAG_ID_MAPPINGS)
        if mapping:
            data = mapping[0].data
            counts = list(struct.unpack_from(f"<{len(data) // 4}i", data)) + [0] * 18
        faces = [self._face(r.data) for r in by_tag.get(R.TAG_FACE_NAME, [])]
        self.faces: list[list[str]] = []
        start = 0
        for lang in range(7):
            n = counts[1 + lang]
            self.faces.append(faces[start: start + n])
            start += n
        self.bin_items = [self._bin(r.data) for r in by_tag.get(R.TAG_BIN_DATA, [])]

    @staticmethod
    def _face(data: bytes) -> str:
        try:
            return _wstr(data, 1)[0]
        except struct.error:
            return ""

    @staticmethod
    def _bin(data: bytes) -> dict:
        (attr,) = struct.unpack_from("<H", data)
        kind = attr & 0xF
        if kind == 0:
            return {"kind": "link"}
        (bin_id,) = struct.unpack_from("<H", data, 2)
        ext = _wstr(data, 4)[0].lower() if kind == 1 and len(data) > 4 else ""
        return {"kind": "embed" if kind == 1 else "storage", "id": bin_id, "ext": ext, "compress": attr >> 4 & 3}

    def face(self, lang: int, index: int) -> str:
        names = self.faces[lang] if lang < len(self.faces) else []
        return names[index] if 0 <= index < len(names) else (names[0] if names else "")

    def char_shapes(self) -> list[dict]:
        out = []
        for k, r in enumerate(self.by_tag.get(R.TAG_CHAR_SHAPE, [])):
            d = r.data
            faces = struct.unpack_from("<7H", d, 0)
            ratio = struct.unpack_from("<7B", d, 14)
            spacing = struct.unpack_from("<7b", d, 21)
            rel = struct.unpack_from("<7B", d, 28)
            offset = struct.unpack_from("<7b", d, 35)
            height, attr = struct.unpack_from("<iI", d, 42)
            text_color, underline_color, shade_color = struct.unpack_from("<III", d, 52)
            strike_color = struct.unpack_from("<I", d, 70)[0] if len(d) >= 74 else 0
            border_fill = struct.unpack_from("<H", d, 68)[0] if len(d) >= 70 else 0
            underline = UNDERLINES[attr >> 2 & 3]
            line_shapes = LINE_SHAPES
            shadow_x, shadow_y = struct.unpack_from("<bb", d, 50)
            shadow_color = struct.unpack_from("<I", d, 64)[0] if len(d) >= 68 else 0xB2B2B2
            out.append({
                "id": k,
                "faces": [self.face(lang, faces[lang]) for lang in range(7)],
                "size": height, "ratio": list(ratio), "spacing": list(spacing), "relSize": list(rel),
                "offset": list(offset),
                "italic": bool(attr & 1), "bold": bool(attr & 2),
                "underline": underline, "underlineColor": color_hex(underline_color) or "#000000",
                "outline": OUTLINES[attr >> 8 & 7] if (attr >> 8 & 7) < len(OUTLINES) else "NONE",
                "shadow": SHADOWS[attr >> 11 & 3] if (attr >> 11 & 3) < len(SHADOWS) else "NONE",
                "shadowColor": color_hex(shadow_color) or "#B2B2B2", "shadowX": shadow_x, "shadowY": shadow_y,
                "emboss": bool(attr >> 13 & 1), "engrave": bool(attr >> 14 & 1),
                "symMark": SYM_MARKS[attr >> 21 & 15] if (attr >> 21 & 15) < len(SYM_MARKS) else "NONE",
                "useFontSpace": bool(attr >> 25 & 1), "useKerning": bool(attr >> 30 & 1),
                "sup": bool(attr >> 15 & 1), "sub": bool(attr >> 16 & 1),
                "strike": bool(attr >> 18 & 7), "strikeColor": color_hex(strike_color) or "#000000",
                "color": color_hex(text_color) or "#000000", "shade": color_hex(shade_color),
                "underlineShape": line_shapes[attr >> 4 & 15] if (attr >> 4 & 15) < len(line_shapes) else "SOLID",
                "strikeShape": line_shapes[attr >> 26 & 15] if (attr >> 26 & 15) < len(line_shapes) else "SOLID",
                "borderFill": border_fill,
            })
        return out

    def para_shapes(self) -> list[dict]:
        out = []
        for k, r in enumerate(self.by_tag.get(R.TAG_PARA_SHAPE, [])):
            d = r.data
            attr1, left, right, indent, prev, nxt, old_spacing = struct.unpack_from("<Iiiiiii", d, 0)
            tab_def, number_ref, border_fill = struct.unpack_from("<HHH", d, 28)
            if len(d) >= 54:
                line_type = struct.unpack_from("<I", d, 46)[0] & 0x1F
                line_value = struct.unpack_from("<I", d, 50)[0]
            else:
                line_type, line_value = attr1 & 3, old_spacing
            heading = attr1 >> 23 & 3
            level = struct.unpack_from("<I", d, 54)[0] if len(d) >= 58 else attr1 >> 25 & 7
            # Margins are stored doubled (see the HwpUnitChar note in the writer).
            fixed = line_type in (1, 2, 3)
            out.append({
                "id": k, "align": ALIGNS[attr1 >> 2 & 7] if (attr1 >> 2 & 7) < len(ALIGNS) else "JUSTIFY",
                "left": left // 2, "right": right // 2, "indent": indent // 2, "before": prev // 2,
                "after": nxt // 2,
                "lineType": LINE_TYPES[line_type] if line_type < 4 else "PERCENT",
                "lineValue": line_value // 2 if fixed else line_value,
                "heading": {"type": HEADINGS[heading], "id": number_ref, "level": level},
                "breakLatin": ["KEEP_WORD", "HYPHENATION", "BREAK_WORD"][min(attr1 >> 5 & 3, 2)],
                "breakNonLatin": "KEEP_WORD" if attr1 >> 7 & 1 else "BREAK_WORD",
                "widowOrphan": bool(attr1 >> 16 & 1), "keepWithNext": bool(attr1 >> 17 & 1),
                "keepLines": bool(attr1 >> 18 & 1), "pageBreakBefore": bool(attr1 >> 19 & 1),
                "tabDef": tab_def, "borderFill": border_fill,
                "condense": min(attr1 >> 9 & 0x7F, 75), "snapToGrid": bool(attr1 >> 8 & 1),
                "vAlign": V_ALIGN_PARA[attr1 >> 20 & 3],
                "lineWrap": LINE_WRAPS[min(struct.unpack_from("<I", d, 42)[0] & 3, 2)] if len(d) >= 46 else "BREAK",
                "borderOffset": list(struct.unpack_from("<4h", d, 34)) if len(d) >= 42 else [0, 0, 0, 0],
                "borderConnect": bool(attr1 >> 28 & 1),
                # [참조 구현: hwplib] 속성2 bit 6 줄 번호 제거
                **({"noLineNumber": True} if len(d) >= 46 and struct.unpack_from("<I", d, 42)[0] >> 6 & 1 else {}),
            })
        return out

    def tab_defs(self) -> list[dict]:
        """The tab definitions; positions in HWPUNIT (the file stores them doubled, like the margins)."""
        out = []
        for k, r in enumerate(self.by_tag.get(R.TAG_TAB_DEF, [])):
            d = r.data
            attr, count = struct.unpack_from("<Ii", d, 0)
            tabs = []
            for n in range(max(min(count, (len(d) - 8) // 8), 0)):
                pos, kind, leader = struct.unpack_from("<iBB", d, 8 + 8 * n)
                tabs.append({"pos": pos // 2, "type": TAB_TYPES[kind] if kind < len(TAB_TYPES) else "LEFT",
                             "leader": BORDER_TYPES[leader] if leader < len(BORDER_TYPES) else "NONE"})
            out.append({"id": k, "autoLeft": bool(attr & 1), "autoRight": bool(attr & 2), "tabs": tabs})
        return out

    def border_fills(self) -> dict[int, dict]:
        out = {}
        for k, r in enumerate(self.by_tag.get(R.TAG_BORDER_FILL, []), start=1):
            d = r.data
            sides = {}
            for n, side in enumerate(("left", "right", "top", "bottom", "diagonal")):
                kind, width, col = struct.unpack_from("<BBI", d, 2 + 6 * n)
                sides[side] = {"type": BORDER_TYPES[kind] if kind < len(BORDER_TYPES) else "SOLID",
                               "width": BORDER_WIDTHS[width] if width < len(BORDER_WIDTHS) else 0.12,
                               "color": color_hex(col) or "#000000"}
            fill: dict = {}
            if len(d) >= 36:
                try:
                    fill, _ = parse_fill(d, 32)
                except (struct.error, ValueError, IndexError):
                    fill = {}
            (flags,) = struct.unpack_from("<H", d, 0)
            entry = {"id": k, "sides": sides, "fill": fill.get("color"),
                     "diag": {"slash": bool(flags >> 2 & 7), "backSlash": bool(flags >> 5 & 7)}}
            for name in ("gradient", "image"):
                if fill.get(name):
                    entry[name] = fill[name]
            out[k] = entry
        return out

    @staticmethod
    def _para_head(d: bytes, pos: int) -> tuple[dict, int]:
        attr, width_adjust, text_offset, char_shape = struct.unpack_from("<IhhI", d, pos)
        fmt = attr >> 5 & 0xF
        return {"align": ["LEFT", "CENTER", "RIGHT"][min(attr & 3, 2)],
                "numFormat": NUM_FORMATS[fmt] if fmt < len(NUM_FORMATS) else "DIGIT",
                "textOffset": text_offset, "textOffsetPercent": not attr >> 4 & 1,
                "autoIndent": bool(attr >> 3 & 1), "widthAdjust": width_adjust, "useInstWidth": bool(attr >> 2 & 1),
                "charShape": None if char_shape == 0xFFFFFFFF else char_shape}, pos + 12

    def numberings(self) -> dict[int, dict]:
        out = {}
        for k, r in enumerate(self.by_tag.get(R.TAG_NUMBERING, []), start=1):
            parsed = parse_numbering(r.data)
            levels = []
            for lv, h in enumerate(parsed["heads"]):
                head, _ = self._para_head(h["raw"], 0)
                levels.append({**head, "format": h["format"], "level": lv + 1, "start": h["start"]})
            out[k] = {"id": k, "start": parsed["start"], "levels": levels}
        return out

    def bullets(self) -> dict[int, dict]:
        out = {}
        for k, r in enumerate(self.by_tag.get(R.TAG_BULLET, []), start=1):
            d = r.data
            head, _ = self._para_head(d, 0) if len(d) >= 12 else ({"align": "LEFT", "numFormat": "DIGIT", "textOffset": 50,
                                                                    "textOffsetPercent": True, "autoIndent": True,
                                                                    "widthAdjust": 0, "useInstWidth": False, "charShape": None}, 12)
            head.pop("numFormat", None)
            char = chr(struct.unpack_from("<H", d, 12)[0]) if len(d) >= 14 else "●"
            image = struct.unpack_from("<i", d, 14)[0] if len(d) >= 18 else 0
            src = None
            if image:  # picture bullet: the image info (brightness, contrast, effect, BinItem id) follows
                src = str(struct.unpack_from("<H", d, 21)[0] if len(d) >= 23 else image)
            check = chr(struct.unpack_from("<H", d, len(d) - 2)[0]) if len(d) >= 24 and struct.unpack_from("<H", d, len(d) - 2)[0] else ""
            out[k] = {"id": k, "char": char, "checkedChar": check, "src": src, **head}
        return out

    def styles(self) -> list[dict]:
        out = []
        for k, r in enumerate(self.by_tag.get(R.TAG_STYLE, [])):
            d = r.data
            name, pos = _wstr(d, 0)
            eng, pos = _wstr(d, pos)
            kind, nxt, _lang, para, char = struct.unpack_from("<BBhHH", d, pos)
            out.append({"id": k, "name": name, "engName": eng, "type": "CHAR" if kind & 7 else "PARA",
                        "next": nxt, "paraShape": para, "charShape": char})
        return out


# ---------------------------------------------------------------------------
# Objects
# ---------------------------------------------------------------------------


SHAPE_TYPES = {"$rec": "rect", "$ell": "ellipse", "$lin": "line", "$pol": "polygon", "$cur": "curve", "$arc": "arc",
               "$con": "container", "$pic": "pic", "$ole": "ole", "$tat": "textart", "$col": "connectLine"}
GRADIENT_TYPES = {1: "LINEAR", 2: "RADIAL", 3: "CONICAL", 4: "SQUARE"}
IMAGE_MODES = ["TILE", "TILE_HORZ_TOP", "TILE_HORZ_BOTTOM", "TILE_VERT_LEFT", "TILE_VERT_RIGHT", "TOTAL", "CENTER",
               "CENTER_TOP", "CENTER_BOTTOM", "LEFT_CENTER", "LEFT_TOP", "LEFT_BOTTOM", "RIGHT_CENTER", "RIGHT_TOP",
               "RIGHT_BOTTOM", "ZOOM"]


def parse_fill(d: bytes, pos: int) -> tuple[dict, int]:
    """Fill information (solid / gradation / image) → ({"color", "gradient", "image"}, position after it)."""
    (kind,) = struct.unpack_from("<I", d, pos)
    pos += 4
    out: dict = {}
    if kind & 1:
        face, _hatch, _pattern = struct.unpack_from("<IIi", d, pos)
        pos += 12
        if color_hex(face):
            out["color"] = color_hex(face)
    if kind & 4:
        # [관찰] 한글 writes a BYTE type and five INT32 (basic_etc.hwp); the spec's table 28 says six INT16
        gtype, angle, cx, cy, _step, num = struct.unpack_from("<B5i", d, pos) if len(d) >= pos + 21 else (0,) * 6
        if 1 < num <= 64 and -720 <= angle <= 720 and len(d) >= pos + 21 + 4 * num:
            pos += 21
        else:
            gtype, angle, cx, cy, _step, num = struct.unpack_from("<hhhhhh", d, pos)
            pos += 12
        if not 1 < num <= 64:
            raise ValueError("bad gradation")
        if num > 2:
            pos += 4 * num
        colors = [color_hex(c) for c in struct.unpack_from(f"<{num}I", d, pos)]
        pos += 4 * num
        out["gradient"] = {"type": GRADIENT_TYPES.get(gtype, "LINEAR"), "angle": angle, "cx": cx, "cy": cy,
                           "colors": [c for c in colors if c]}
    if kind & 2:
        mode = d[pos]
        contrast, bright, effect, bin_id = struct.unpack_from("<bbBH", d, pos + 1)  # contrast first [관찰: 한글 viewer]
        pos += 6
        out["image"] = {"src": str(bin_id), "mode": IMAGE_MODES[mode] if mode < len(IMAGE_MODES) else "TOTAL",
                        "bright": bright, "contrast": contrast, "effect": PFX.effect_name(effect)}
    (extra,) = struct.unpack_from("<I", d, pos)
    pos += 4 + extra
    pos += bin(kind & 7).count("1")  # an alpha byte per kind of fill
    return out, pos


def object_common(data: bytes) -> dict:
    attr, vert, horz, width, height, z, ml, mr, mt, mb = struct.unpack_from("<IiiIIi4H", data, 4)
    return {
        "inline": bool(attr & 1), "width": width, "height": height, "zOrder": z,
        **({"sizeLocked": True} if attr >> 20 & 1 else {}),  # 크기 보호, as hp:sz protect in HWPX
        "pos": {"vertRelTo": ["PAPER", "PAGE", "PARA", "PARA"][attr >> 3 & 3],
                "vertAlign": ["TOP", "CENTER", "BOTTOM", "INSIDE", "OUTSIDE", "TOP", "TOP", "TOP"][attr >> 5 & 7],
                "horzRelTo": ["PAPER", "PAGE", "COLUMN", "PARA"][attr >> 8 & 3],
                "horzAlign": ["LEFT", "CENTER", "RIGHT", "INSIDE", "OUTSIDE", "LEFT", "LEFT", "LEFT"][attr >> 10 & 7],
                "vertOffset": vert, "horzOffset": horz, "flowWithText": bool(attr >> 13 & 1),
                "allowOverlap": bool(attr >> 14 & 1),
                "textWrap": ["SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT", "SQUARE", "SQUARE",
                             "SQUARE", "SQUARE"][attr >> 21 & 7],
                "textFlow": ["BOTH_SIDES", "LEFT_ONLY", "RIGHT_ONLY", "LARGEST_ONLY"][attr >> 24 & 3]},
        "outMargin": [ml, mr, mt, mb],
    }


SX_ARC_TYPES = ("NORMAL", "PIE", "CHORD")


def _description(data: bytes) -> str:
    """The object description (개체 설명문) of an object CTRL_HEADER: a WORD length and the WCHARs at offset 44."""
    if len(data) < 46:
        return ""
    (n,) = struct.unpack_from("<H", data, 44)
    return data[46:46 + 2 * n].decode("utf-16-le", "replace") if len(data) >= 46 + 2 * n else ""


def _oid(data: bytes) -> int:
    """The instance id of a drawing object (CTRL_HEADER offset 36), which connect lines refer to."""
    return struct.unpack_from("<I", data, 36)[0] if len(data) >= 40 else 0


class _Inline:
    """An inline control (8 WCHARs, no CTRL_HEADER) or a single-WCHAR control kept as is."""

    __slots__ = ("raw", "code")

    def __init__(self, raw: bytes, code: int) -> None:
        self.raw, self.code = raw, code


# ---------------------------------------------------------------------------
# Adapter
# ---------------------------------------------------------------------------


def _column_def(data: bytes) -> dict:
    """CTRL_HEADER of a column definition ("cold") -> {"count", "type", ...} (see common.py)."""
    f = R.parse_column_def(data)
    attr, count, same, gap = f["attr"], f["count"], f["same"], f["gap"]
    widths = [w for w, _g in f["pairs"]]
    gaps = [g for _w, g in f["pairs"]]
    line = None
    ltype, lwidth, lcolor = f["line"]
    if ltype and ltype < len(BORDER_TYPES) and BORDER_TYPES[ltype] != "NONE":
        line = {"type": BORDER_TYPES[ltype], "width": BORDER_WIDTHS[lwidth] if lwidth < len(BORDER_WIDTHS) else 0.12,
                "color": color_hex(lcolor) or "#000000"}
    return {"count": count, "type": ["NEWSPAPER", "BALANCED_NEWSPAPER", "PARALLEL"][min(attr & 3, 2)],
            "layout": ["LEFT", "RIGHT", "MIRROR"][min(attr >> 10 & 3, 2)], "same": same, "gap": gap,
            "widths": widths, "gaps": gaps, "line": line}


_SURROGATE_PAIR = re.compile("([\ud800-\udbff])([\udc00-\udfff])")


def _whole_chars(item: dict) -> dict:
    """Text read from UTF-16 code units has its surrogate pairs joined into characters (a model text must be
    encodable as UTF-8 JSON, and the browser sends characters back whole, so unchanged text compares equal)."""
    text = item.get("t")
    if text is None or text.isascii() or not _SURROGATE_PAIR.search(text):
        return item
    return {**item, "t": _SURROGATE_PAIR.sub(lambda m: chr(0x10000 + ((ord(m[1]) - 0xD800) << 10) + ord(m[2]) - 0xDC00), text)}


class _MemoBlock:
    """The paragraphs of one memo at the end of the last section (hwp5/memo5.py): MEMO_LIST, LIST_HEADER, paragraphs."""

    __slots__ = ("number", "head", "lh", "paras", "shown")

    def __init__(self, number: int, head: Node, lh: Node, paras: list[Node]) -> None:
        self.number, self.head, self.lh, self.paras = number, head, lh, paras
        self.shown = False  # a memo field exported it

    def records(self) -> list[R.Record]:
        return [self.head.rec, self.lh.rec] + flatten(self.paras)


class Hwp5Adapter:
    format = "hwp"

    def __init__(self, file: HwpFile) -> None:
        self._faces: tuple[bytes, list[list[str]]] | None = None  # (ID_MAPPINGS, font names), see _face_id
        self.file = file
        self.reg = Registry("h")
        self.raw: dict[str, bytes] = {}  # control key → its 8 WCHARs in the text
        self.inline_holders: dict[tuple[int, int], _Inline] = {}  # (paragraph node id, text position) → inline control
        self.baseline: dict[str, dict] = {}
        self.created: dict[str, str] = {}  # editor "tmp" id → key of the object made for it
        self.table_base: dict[str, dict] = {}  # table control key → table_struct at export
        self.tprop_base: dict[str, dict] = {}  # table control key → tables2.props_snapshot at export
        self.page_base: dict[str, dict] = {}  # section key → page as exported
        self.pic_base: dict[str, tuple[int, int]] = {}  # picture/shape control key → (width, height) at export
        self.obj_base: dict[str, dict] = {}  # picture/shape control key → objects.snapshot at export
        self.cols_base: dict[str, dict] = {}  # column definition control key → cols as exported (columns.py)
        self.eq_base: dict[str, tuple] = {}  # equation control key → equations.snapshot at export
        self.form_base: dict[str, tuple] = {}  # form object control key → forms.snapshot at export
        self.zone_next = 0  # numbers the cell zones of an export (cellzones.py)
        self.dropped_cells: dict[str, tuple[Node, Node]] = {}  # cell key → (table, its first paragraph) taken out of it
        self.chart_base: dict[str, dict] = {}  # chart control key → chart model at export (app/ole.py)
        self.legacy_kept: dict[str, tuple] = {}  # a converted old chart: (its model, stream name, the stream before)
        self.ole_base: dict[str, str] = {}  # embedded object key → its src at export (app/oleobj.py)
        self.ole_tracked: dict = {}  # data of the embedded objects this session has had: ref → True
        self.ole_stash: dict = {}  # … those taken out of the file at a save (undo brings them back)
        self.meta_base: dict | None = None  # document information at export (docinfo.py)
        self.cap_base: dict[str, tuple | None] = {}  # object/table control key → caption (side, width, gap) at export
        self.uploads = UploadStore()  # images uploaded by the editor (see pictures.py)
        self.upload_bins: dict[str, int] = {}  # upload id → BinData storage id once stored in the file
        names = [s for s in file.cfb.streams() if s.startswith("BodyText/Section")]
        names.sort(key=lambda s: int(s.rsplit("Section", 1)[1] or 0))
        self.streams = names
        self.trees = [build_tree(file.records(s)) for s in names]
        # 한글's memos: their paragraphs are records after the last paragraph of the last section; they are kept apart
        # from the tree (whose last paragraph would otherwise own them) and written back behind it
        self.memo_blocks: dict[int, _MemoBlock] = {}
        self.memo_list: list[_MemoBlock] = []  # in file order
        self.memo_owner: int | None = None  # index of the section that has them
        self.memo_dirty = False
        self.memo_canonical = True
        self._memo_top: int | None = None
        self._memo_new = False  # a memo was made since the last save (marks.build_hwp5)
        if names:
            body, tail = M5.split_tail(file.records(names[-1]))
            if tail:
                self.trees[-1] = build_tree(body)
                for number, head, lh, paras in M5.groups(build_tree(tail)):
                    block = _MemoBlock(number, head, lh, paras)
                    self.memo_blocks[number] = block
                    self.memo_list.append(block)
                self.memo_owner = len(names) - 1
        self.memo_base = [id(b) for b in self.memo_list]

    # -- export --

    def export(self) -> dict:
        self.reg.begin_export()
        # objects that left the document keep their baseline: undo may bring them back after a save
        old_bases = (getattr(self, "obj_base", {}), getattr(self, "pic_base", {}))
        info = DocInfo(self.file.docinfo)
        self.info = info
        self.baseline = {}
        self.table_base = {}
        self.pic_base = {}
        self.mark_names = {}
        self.page_base = {}
        self.note_base = {}
        self.obj_base = {}
        self.chart_base = {}
        self.cols_base = {}
        self.eq_base = {}
        self.form_base = {}
        self.zone_next = 0
        self.cap_base = {}
        self._memo_seen: list[int] = []  # the numbers of the memo fields in document order
        for block in self.memo_list:
            block.shown = False
        model = {
            "format": "hwp",
            "charShapes": info.char_shapes(), "paraShapes": info.para_shapes(),
            "tabDefs": info.tab_defs(), "borderFills": fill_dims(info.border_fills(), self.binary), "numberings": info.numberings(), "bullets": info.bullets(),
            "styles": info.styles(), "track": self.track_tables(), "sections": [],
        }
        self.track_base = self._track_refs()
        self.meta_base = docinfo.hwp5_export(self.file)
        model["meta"] = dict(self.meta_base)
        scriptmodel.export(self, self.file.cfb, model)
        keys = secs.assign_keys(self, len(self.trees))
        for key, roots in zip(keys, self.trees):
            paragraphs = [self._paragraph(n) for n in roots if n.rec.tag == R.TAG_PARA_HEADER]
            sec = self._section(roots, paragraphs)
            secd = secs.hwp5_secd(roots)
            sec["masterPages"] = MP.hwp5_export(self, secd)
            sec["noteShapes"] = NOTES.hwp5_export(secd)
            self.note_base[key] = copy.deepcopy(sec["noteShapes"])
            model["sections"].append(secs.keyed(self, key, sec))
        self.reg.end_export()
        shown = [b.number for b in self.memo_list if b.shown]
        self.memo_canonical = self._memo_seen == shown
        for now, old in zip((self.obj_base, self.pic_base), old_bases):
            for key, value in old.items():
                now.setdefault(key, value)
        return model

    # -- tracked changes (app/track.py, layouts: hwp5/track.py) --

    def track_tables(self) -> dict:
        out = TRK.empty()
        for r in self.file.docinfo:
            if r.tag == R.TAG_TRACK_CHANGE_AUTHOR and len(r.data) >= 10:
                out["authors"].append(HTRACK.decode_author(r.data))
            elif r.tag == R.TAG_TRACK_CHANGE and len(r.data) >= 32:
                out["changes"].append(HTRACK.decode_change(r.data))
        return out

    def _track_refs(self) -> set[int]:
        """Ids of the tracked changes the sections still refer to."""
        refs: set[int] = set()
        for roots in self.trees:
            for rec in flatten(roots):
                if rec.tag != R.TAG_PARA_TEXT:
                    continue
                # a mark is a control of code 5/6: skip the (many) paragraphs without such a word
                data = rec.data
                if not _MARK_CODES.intersection(struct.unpack(f"<{len(data) // 2}H", data[: len(data) // 2 * 2])):
                    continue
                for tok in decode_text(rec.data):
                    mark = HTRACK.decode_mark(tok.raw) if tok.code in (HTRACK.CODE_BEGIN, HTRACK.CODE_END) else None
                    if mark is not None:
                        refs.add(mark["tc"])
        return refs

    def _add_track(self, model: dict) -> None:
        have = self.track_tables()
        authors, changes, removed = TRK.check_tables(model, have["authors"], have["changes"])
        types = {c["id"]: c["type"] for c in have["changes"] if c["id"] not in removed}
        types |= {c["id"]: c["type"] for c in changes}
        TRK.check_markers(model, types)
        self.track_removed = removed
        if not authors and not changes:
            return
        recs = self.file.docinfo
        for tag, entries, encode, slot in (
                (R.TAG_TRACK_CHANGE_AUTHOR, authors, lambda a: HTRACK.encode_author(a["id"], a["name"], a["mark"]), 17),
                (R.TAG_TRACK_CHANGE, changes,
                 lambda c: HTRACK.encode_change(c["id"], c["type"], c["date"], c["author"], c["hide"]), 16)):
            for entry in entries:
                last = max((i for i, r in enumerate(recs) if r.tag in (R.TAG_TRACK_CHANGE, R.TAG_TRACK_CHANGE_AUTHOR,
                                                                      R.TAG_MEMO_SHAPE, R.TAG_STYLE)), default=None)
                if last is None:
                    raise EditError("this document's DocInfo has no place for tracked changes")
                same = [i for i, r in enumerate(recs) if r.tag == tag]
                at = (same[-1] if same else last) + 1
                recs.insert(at, R.Record(tag, 1, encode(entry)))
                self._bump_mapping(slot)
        # FileHeader bit 14 stays clear: the Hancom viewer refuses every file that has it [관찰]
        self.file.mark_dirty("DocInfo")

    def _prune_track(self) -> None:
        """Drop the DocInfo records of changes whose marks are all gone (accepted or rejected in the editor)."""
        gone = (self.track_base - self._track_refs()) | self.track_removed
        if not gone:
            return
        recs = self.file.docinfo
        for r in [r for r in recs if r.tag == R.TAG_TRACK_CHANGE and len(r.data) >= 32
                  and HTRACK.decode_change(r.data)["id"] in gone]:
            recs.remove(r)
            self._bump_mapping(16, -1)
        self.file.mark_dirty("DocInfo")

    def _section(self, roots: list[Node], paragraphs: list[dict]) -> dict:
        sec = {"page": {"width": 59528, "height": 84188, "landscape": False, "left": 8504, "right": 8504,
                        "top": 5668, "bottom": 4252, "header": 4252, "footer": 4252, "gutter": 0,
                        "binding": "LEFT_ONLY"},
               "tabStop": 8000, "outline": 1, "pageStart": 0, "grid": dict(secs.NO_GRID), "textDir": "",
               "textDirHead": False, "paragraphs": paragraphs}
        first = roots[0] if roots else None
        secd = None
        if first is not None:
            secd = next((c for c in first.children if c.rec.tag == R.TAG_CTRL_HEADER
                         and _ctrl_id(c.rec.data) == "secd"), None)
        if secd is not None:
            d = secd.rec.data
            if len(d) >= 22:
                sec["tabStop"] = struct.unpack_from("<I", d, 14)[0] or 8000
                sec["grid"] = secs.hwp5_grid(d)
                sec["textDir"] = secs.hwp5_text_dir(d)
                sec["outline"] = struct.unpack_from("<H", d, 18)[0]
                sec["pageStart"] = struct.unpack_from("<H", d, 20)[0]
            borders = {}
            for name, c in zip(("BOTH", "EVEN", "ODD"), [c for c in secd.children if c.rec.tag == R.TAG_PAGE_BORDER_FILL]):
                if len(c.rec.data) >= 14:
                    attr, ol, orr, ot, ob, bf = struct.unpack_from("<I4HH", c.rec.data)
                    borders[name] = {"borderFill": bf, "textBorder": "PAPER" if attr & 1 else "CONTENT",
                                     "headerInside": bool(attr & 2), "footerInside": bool(attr & 4),
                                     "fillArea": ["PAPER", "PAGE", "BORDER", "PAPER"][attr >> 3 & 3],
                                     "offset": [ol, orr, ot, ob]}
            if borders:
                sec["pageBorder"] = borders
            page = secd.child(R.TAG_PAGE_DEF)
            if page is not None and len(page.rec.data) >= 40:
                sec["page"] = secs.hwp5_page(page.rec.data)
        return sec

    def _tokens(self, node: Node) -> list[_Tok]:
        text = node.child(R.TAG_PARA_TEXT)
        if text is None:
            return [_Tok(13, "", b"\r\x00")]
        return decode_text(text.rec.data)

    @staticmethod
    def _shapes(node: Node) -> list[tuple[int, int]]:
        rec = node.child(R.TAG_PARA_CHAR_SHAPE)
        if rec is None:
            return [(0, 0)]
        d = rec.rec.data
        return [struct.unpack_from("<II", d, 8 * k) for k in range(len(d) // 8)] or [(0, 0)]

    @staticmethod
    def _plain_text(node: Node) -> str | None:
        """The text of a paragraph that holds nothing but characters and its end mark (most of them), else None."""
        rec = node.child(R.TAG_PARA_TEXT)
        if rec is None:
            return ""
        data = rec.rec.data
        text = data[: len(data) // 2 * 2].decode("utf-16-le", "surrogatepass")
        if not text.endswith("\r") or _NOT_PLAIN.search(text, 0, len(text) - 1):
            return None
        return text[:-1]

    def _plain_paragraph(self, text: str, shapes: list[tuple[int, int]]) -> tuple[list[dict], dict[int, int], int]:
        """What the loop of _paragraph makes for plain text, a run at a time: (items, offsets, end shape)."""
        if any(b[0] <= a[0] for a, b in zip(shapes, shapes[1:])):
            return None  # (shape positions that do not increase: the general loop decides)
        n = len(text)
        bounds = [(0, shapes[0][1])] + shapes[1:] if shapes[0][0] > 0 else list(shapes)
        items: list[dict] = []
        for k, (at, cs) in enumerate(bounds):
            if at >= n:
                break
            end = bounds[k + 1][0] if k + 1 < len(bounds) else n
            chunk = text[at: min(end, n)]
            if not chunk:
                continue
            if items and items[-1]["cs"] == cs:
                items[-1] = {"t": items[-1]["t"] + chunk, "cs": cs}
            else:
                items.append({"t": chunk, "cs": cs})
        ecs = bounds[0][1]
        for at, cs in bounds:
            if at > n:
                break
            ecs = cs
        return items, dict(zip(range(n + 1), range(n + 1))), ecs

    def _paragraph(self, node: Node) -> dict:
        key = self.reg.key(node)
        _nchars, _mask, ps, st, brk = struct.unpack_from("<IIHBB", node.rec.data)
        shapes = self._shapes(node)
        plain = self._plain_text(node)
        fast = self._plain_paragraph(plain, shapes) if plain is not None else None
        if fast is not None:
            items, offsets, ecs = fast
            return self._finish_paragraph(node, key, ps, st, brk, items, ecs, offsets)
        toks = self._tokens(node)
        ctrls = [c for c in node.children if c.rec.tag == R.TAG_CTRL_HEADER]

        def shape_at(pos: int) -> int:
            cs = shapes[0][1]
            for p, s in shapes:
                if p > pos:
                    break
                cs = s
            return cs

        items: list[dict] = []
        pos = 0
        ci = 0
        ecs = shape_at(0)
        offsets: dict[int, int] = {}  # text position (as the line segments count) -> model offset
        for tok in toks:
            offsets[pos] = len(items)  # every character and control is one model position
            cs = shape_at(pos)
            if tok.code == 13:
                ecs = cs
                break
            if tok.code is None:
                items.append({"t": tok.ch, "cs": cs})
            elif tok.code in CHAR_OF_CODE:
                items.append({"t": CHAR_OF_CODE[tok.code], "cs": cs})
            elif tok.code in EXTENDED_CONTROLS and ci < len(ctrls):
                items.append(self._control(ctrls[ci], tok.raw, cs))
                ci += 1
            else:
                holder = self.inline_holders.get((id(node), pos))
                if holder is None or holder.raw != tok.raw:  # the same holder keeps its key through every export
                    holder = self.inline_holders[(id(node), pos)] = _Inline(tok.raw, tok.code)
                ckey = self.reg.key(holder)
                self.raw[ckey] = tok.raw
                kind = "fieldEnd" if tok.code == 4 else "marker"
                item = {"c": ckey, "cs": cs, "kind": kind}
                mark = HTRACK.decode_mark(tok.raw) if tok.code in (HTRACK.CODE_BEGIN, HTRACK.CODE_END) else None
                if mark is not None:  # a tracked-change mark (hwp5/track.py)
                    item |= TRK.mark_fields(mark["name"], mark["tc"], mark["id"], mark["paraend"])
                items.append(item)
            pos += tok.width
        return self._finish_paragraph(node, key, ps, st, brk, [_whole_chars(it) for it in merged_items(items)], ecs, offsets)

    def _finish_paragraph(self, node: Node, key: str, ps: int, st: int, brk: int, items: list[dict], ecs: int,
                          offsets: dict[int, int]) -> dict:
        paragraph = {"key": key, "ps": ps, "st": st, "pageBreak": bool(brk & 4), "columnBreak": bool(brk & 8),
                     "ecs": ecs, "items": items}
        self.baseline[key] = shallow(paragraph)
        seg = node.child(R.TAG_PARA_LINE_SEG)
        if seg is not None and len(seg.rec.data) >= 36:
            d = seg.rec.data
            lines = line_list([struct.unpack_from("<8iI", d, 36 * k) for k in range(len(d) // 36)], offsets)
            if lines:
                paragraph["lines"] = lines
        return paragraph

    def _control(self, node: Node, raw: bytes, cs: int) -> dict:
        key = self.reg.key(node)
        self.raw[key] = raw
        data = node.rec.data
        cid = _ctrl_id(data)
        kind = CTRL_KINDS.get(cid)
        item: dict = {"c": key, "cs": cs, "kind": kind or "other", "ctrlId": cid}
        if cid.startswith("%"):
            item["kind"] = "fieldBegin"
            cdata = node.child(R.TAG_CTRL_DATA)
            item["name"] = _field_name(cdata.rec.data) if cdata is not None else None
            item["fieldType"] = {**FIELD_TYPE_OF_ID, **marks.HWP5_GENERIC}.get(cid, cid)
            if item["fieldType"] not in ("CLICK_HERE", "HYPERLINK", "MEMO", "MAILMERGE") and len(data) >= 11:
                item["command"] = _field_command(data)  # shown, never written back (교정 부호, see app/marks.py)
            if cid == "%%me":
                item.update(MEMO.export_hwp5(node, _field_command(data)))
                item["lists"] = self._lists(node)
            elif cid == "%unk" and M5.number_of(data) is not None:
                item["fieldType"] = "MEMO"
                item.pop("command", None)
                item.update(self._memo_field(data))
            if cid == "%clk" and len(data) >= 11:
                item.update({"dirty": bool(struct.unpack_from("<I", data, 4)[0] & FIELD_DIRTY),
                             "guide": field_guide(_field_command(data)),
                             "memo": marks.command_param(_field_command(data), "HelpState")})
            elif cid == "%hlk" and len(data) >= 11:
                item["target"] = marks.link_target(_field_command(data))
        elif kind == "indexMark":
            item["first"], item["second"] = marks.hwp5_index_keys(data)
        elif kind == "bookmark":
            item["name"] = marks.hwp5_name(node) or ""
            self.mark_names[key] = item["name"]
        elif kind == "comment":
            item["lists"] = self._lists(node)
        elif kind in ("dutmal", "compose"):
            fields = (TX.parse_dutmal if kind == "dutmal" else TX.parse_compose)(data)
            if fields is not None:
                item["inline"] = True
                item[kind] = fields
                self.eq_base[key] = TX.snapshot(item)  # (the equation table also holds 덧말 / 글자 겹침 snapshots)
        elif kind == "table":
            item.update(self._table(node))
            if len(data) >= 40 and struct.unpack_from("<I", data, 36)[0]:
                item["tid"] = struct.unpack_from("<I", data, 36)[0]
            self.table_base[key] = table_struct(item)
            self.tprop_base[key] = T2.props_snapshot(item)
        elif cid == "gso ":
            item.update(object_common(data))
            comp = node.child(R.TAG_SHAPE_COMPONENT)
            pic = comp.child(R.TAG_SHAPE_COMPONENT_PICTURE) if comp is not None else None
            if pic is not None and len(pic.rec.data) >= 73:
                item["kind"] = "picture"
                item["src"] = str(struct.unpack_from("<H", pic.rec.data, 71)[0])
                item.update(self._transform(comp))
                fields, spans = PFX.parse_hwp5(pic.rec.data)
                dim = picture_dim(pic.rec.data, spans)
                if dim:
                    item["imgDim"] = list(dim)
                    item["crop"] = list(struct.unpack_from("<4i", pic.rec.data, 44))
                item.update(fields)
                self.pic_base[key] = (item["width"], item["height"])
                self.obj_base[key] = OBJ.snapshot(item)
            elif comp is not None and comp.child(R.TAG_SHAPE_COMPONENT_OLE) is not None \
                    and len(comp.child(R.TAG_SHAPE_COMPONENT_OLE).rec.data) >= 14:
                item["kind"] = "ole"
                bin_id = struct.unpack_from("<H", comp.child(R.TAG_SHAPE_COMPONENT_OLE).rec.data, 12)[0]
                item.update(self._transform(comp))
                item.update(self._ole_item(bin_id))
                self.pic_base[key] = (item["width"], item["height"])
                self.obj_base[key] = OBJ.snapshot(item)
                if item.get("chart"):
                    self.chart_base[key] = copy.deepcopy(item["chart"])
                else:
                    self.ole_base[key] = item["src"]
            elif comp is not None and self._video_record(node, comp) is not None:
                item["kind"] = "ole"
                item.update(self._transform(comp))
                item.update(self._video_item(self._video_record(node, comp)))
                self.pic_base[key] = (item["width"], item["height"])
                self.obj_base[key] = OBJ.snapshot(item)
            else:
                item["kind"] = "shape"
                lists: list[dict] = []
                if comp is not None:
                    try:
                        item["shape"] = self._shape(comp, lists)
                    except (struct.error, ValueError, IndexError):
                        lists = []
                if lists:
                    item["lists"] = lists
                dropcap = DC.style_of(None, _description(data))
                if dropcap and item.get("shape", {}).get("text"):
                    item["dropcap"] = dropcap
                shp = item.get("shape", {})
                if TW.is_mark(_description(data)) and (shp.get("text") or shp.get("type") == "textart"):
                    item["wm"] = True
                if comp is not None:
                    try:
                        xf = self._transform(comp)
                    except (struct.error, ValueError, IndexError):
                        xf = {}
                    xf.pop("m", None)
                    xf.pop("orig", None)
                    item.update(xf)
                self.pic_base[key] = (item["width"], item["height"])
                self.obj_base[key] = OBJ.snapshot(item)
                if item.get("shape", {}).get("type") in OBJ.DRAWN:
                    item["oid"] = _oid(data)  # connect lines refer to it
        elif kind == "equation":
            item.update(object_common(data))
            rec = node.child(R.TAG_EQEDIT)
            item["eq"] = (EQ.parse_eqedit(rec.rec.data) if rec is not None else None) or {
                "script": "", "size": 1000, "color": "#000000", "lineMode": "CHAR", "baseLine": 0,
                "version": EQ.DEFAULT_VERSION, "font": EQ.DEFAULT_FONT}
            self.eq_base[key] = EQ.snapshot(item)
        elif kind == "form":
            rec = node.child(FO.TAG_FORM_OBJECT)
            try:
                form = FO.read(rec.rec.data)[1]
            except (FO.FormError, struct.error, AttributeError, ValueError):
                form = None
            if form is None:  # not readable: shown as an unknown object
                item["kind"] = "other"
            else:
                item.update(object_common(data))
                item.update(FORMS.export(form))
                self.form_base[key] = FORMS.snapshot(item)
        elif kind == "cold":
            item["cols"] = _column_def(data)
            self.cols_base[key] = copy.deepcopy(item["cols"])
        if item["kind"] in ("table", "picture", "shape", "equation", "ole"):
            self._caption(node, item)
            self.cap_base[key] = OBJ.caption_sig(item)
        elif kind in ("header", "footer"):
            (attr,) = struct.unpack_from("<I", data, 4)
            item["apply"] = ["BOTH", "EVEN", "ODD", "BOTH"][attr & 3]
            item["lists"] = self._lists(node)
        elif kind in ("footnote", "endnote"):
            item["number"] = struct.unpack_from("<I", data, 4)[0] if len(data) >= 8 else 1
            item["lists"] = self._lists(node)
        elif kind == "autoNum" and len(data) >= 16:
            attr, number, user, prefix, suffix = struct.unpack_from("<IHHHH", data, 4)
            item.update({"numType": AUTO_NUMBER_TYPES[attr & 0xF] if (attr & 0xF) < 6 else "PAGE",
                         "format": NUM_FORMATS[attr >> 4 & 0xFF] if (attr >> 4 & 0xFF) < len(NUM_FORMATS) else "DIGIT",
                         "number": number, "prefix": chr(prefix) if prefix else "",
                         "suffix": chr(suffix) if suffix else "", "sup": bool(attr >> 12 & 1)})
        elif kind == "newNum" and len(data) >= 10:
            attr, number = struct.unpack_from("<IH", data, 4)
            item.update({"numType": AUTO_NUMBER_TYPES[attr & 0xF] if (attr & 0xF) < 6 else "PAGE", "number": number})
        elif kind == "pageHiding" and len(data) >= 8:
            (attr,) = struct.unpack_from("<I", data, 4)
            item["hide"] = {name: bool(attr & bit) for name, _, bit in secs.HIDE_FIELDS}
        elif kind == "pageNum" and len(data) >= 16:
            attr, _user, prefix, suffix, side = struct.unpack_from("<IHHHH", data, 4)
            pos = attr >> 8 & 0xF
            item.update({"format": NUM_FORMATS[attr & 0xFF] if (attr & 0xFF) < len(NUM_FORMATS) else "DIGIT",
                         "pos": PAGE_NUMBER_POSITIONS[pos] if pos < len(PAGE_NUMBER_POSITIONS) else "BOTTOM_CENTER",
                         "sideChar": chr(side) if side else "", "prefix": chr(prefix) if prefix else "",
                         "suffix": chr(suffix) if suffix else ""})
        return item

    @staticmethod
    def _transform(comp: Node) -> dict:
        """angle, flips, the size before rotation (``cur``) and the matrix into the box of a picture or shape."""
        d = comp.rec.data
        base = 8 if d[:4] == d[4:8] else 4
        ow, oh, cw, ch, attr = struct.unpack_from("<4II", d, base + 12)
        (angle,) = struct.unpack_from("<h", d, base + 32)
        (cnt,) = struct.unpack_from("<H", d, base + 42)
        at = base + 44
        m = list(struct.unpack_from("<6d", d, at))
        at += 48
        for _ in range(cnt):
            sca = list(struct.unpack_from("<6d", d, at))
            rot = list(struct.unpack_from("<6d", d, at + 48))
            at += 96
            m = mat_mul(mat_mul(m, sca), rot)
        return {"angle": angle % 360, "flipH": bool(attr & 1), "flipV": bool(attr & 2),
                "cur": [cw or ow, ch or oh], "orig": [ow or cw, oh or ch], "m": m}

    def _caption(self, node: Node, item: dict) -> None:
        """A caption is the paragraph list placed before the object's own records."""
        own = next((i for i, c in enumerate(node.children)
                    if c.rec.tag in (R.TAG_TABLE, R.TAG_SHAPE_COMPONENT, R.TAG_EQEDIT)), len(node.children))
        for lh, paragraphs in self._list_groups(node):
            if node.children.index(lh) > own:
                break
            d = lh.rec.data
            if len(d) < 18:
                break
            attr, width, gap = struct.unpack_from("<IIH", d, 8)
            lists = item.setdefault("lists", [])
            item["caption"] = {"side": ["LEFT", "RIGHT", "TOP", "BOTTOM"][attr & 3], "width": width, "gap": gap,
                               "list": len(lists)}
            lists.append({"key": self.reg.key(lh), "caption": True, "vAlign": "TOP",
                          "paragraphs": [self._paragraph(p) for p in paragraphs]})
            break

    def _shape(self, comp: Node, lists: list[dict]) -> dict:
        """A SHAPE_COMPONENT: geometry in its own coordinates, the matrix into
        its parent's (or the object's) box, line, fill, text box list."""
        d = comp.rec.data
        top = d[:4] == d[4:8]  # the top object repeats its id
        cid = d[:4][::-1].decode("latin-1")
        pos = 8 if top else 4
        _ox, _oy, _grp, _ver, ow, oh, _cw, _ch, _attr = struct.unpack_from("<iiHHIIIII", d, pos)
        pos += 32 + 10
        (cnt,) = struct.unpack_from("<H", d, pos)
        pos += 2
        m = list(struct.unpack_from("<6d", d, pos))
        pos += 48
        for _ in range(cnt):
            sca = list(struct.unpack_from("<6d", d, pos))
            rot = list(struct.unpack_from("<6d", d, pos + 48))
            pos += 96
            m = mat_mul(mat_mul(m, sca), rot)
        kind = SHAPE_TYPES.get(cid, "other")
        shape: dict = {"type": kind, "orig": [ow, oh], "m": m}
        if kind not in ("pic", "ole", "container") and pos + 13 <= len(d):
            color, width, lattr, _outline = struct.unpack_from("<IiIB", d, pos)
            pos += 13
            style = BORDER_TYPES[lattr & 0x3F] if (lattr & 0x3F) < len(BORDER_TYPES) else "SOLID"
            if style != "NONE":
                shape["line"] = {"color": color_hex(color) or "#000000", "width": width, "style": style,
                                 **LE.from_attr(lattr)}
            try:
                fill, pos = parse_fill(d, pos)
            except (struct.error, ValueError, IndexError):
                fill = {}
            if fill:
                shape["fill"] = fill
            shadow = SX.parse_shadow(d, pos)
            if shadow:
                shape["shadow"] = shadow
        geo = {c.rec.tag: c.rec.data for c in comp.children}
        if R.TAG_SHAPE_COMPONENT_RECTANGLE in geo and len(geo[R.TAG_SHAPE_COMPONENT_RECTANGLE]) >= 33:
            g = geo[R.TAG_SHAPE_COMPONENT_RECTANGLE]
            xy = struct.unpack_from("<8i", g, 1)
            xs, ys = xy[0::2], xy[1::2]
            shape["box"] = [min(xs), min(ys), max(xs), max(ys)] if max(xs) or max(ys) else [0, 0, ow, oh]
            shape["radius"] = g[0]
        for tag in (R.TAG_SHAPE_COMPONENT_ELLIPSE, R.TAG_SHAPE_COMPONENT_ARC):
            if tag in geo:
                g = geo[tag]
                at = 4 if tag == R.TAG_SHAPE_COMPONENT_ELLIPSE else (1 if len(g) % 4 == 1 else 4 if len(g) >= 28 else 0)
                if len(g) >= at + 24:
                    cx, cy, a1x, a1y, a2x, a2y = struct.unpack_from("<6i", g, at)
                    rx = ((a1x - cx) ** 2 + (a1y - cy) ** 2) ** 0.5
                    ry = ((a2x - cx) ** 2 + (a2y - cy) ** 2) ** 0.5
                    shape["ellipse"] = [cx, cy, rx or ow / 2, ry or oh / 2]
                    if tag == R.TAG_SHAPE_COMPONENT_ARC:
                        shape["arc"] = [cx, cy, a1x, a1y, a2x, a2y]
                        shape["arcType"] = SX_ARC_TYPES[g[0]] if at == 1 and g[0] < 3 else "NORMAL"
        if kind == "connectLine":
            conn = SX.parse_connect(geo.get(R.TAG_SHAPE_COMPONENT_LINE, b""))
            if conn:
                shape.update(conn)
        elif kind == "textart":
            ta = SX.parse_textart(geo.get(R.TAG_SHAPE_COMPONENT_TEXTART, b""))
            if ta:
                shape["textart"] = ta
        elif R.TAG_SHAPE_COMPONENT_LINE in geo and len(geo[R.TAG_SHAPE_COMPONENT_LINE]) >= 16:
            x1, y1, x2, y2 = struct.unpack_from("<4i", geo[R.TAG_SHAPE_COMPONENT_LINE])
            shape["points"] = [[x1, y1], [x2, y2]]
        for tag in (R.TAG_SHAPE_COMPONENT_POLYGON, R.TAG_SHAPE_COMPONENT_CURVE):
            g = geo.get(tag)
            if g and len(g) >= 4:
                (n,) = struct.unpack_from("<i", g)
                if 0 < n < 100000 and len(g) >= 4 + 8 * n:
                    shape["points"] = [list(struct.unpack_from("<2i", g, 4 + 8 * k)) for k in range(n)]
                    shape["closed"] = tag == R.TAG_SHAPE_COMPONENT_POLYGON
                    if tag == R.TAG_SHAPE_COMPONENT_CURVE:
                        kinds = g[4 + 8 * n:4 + 8 * n + n - 1]
                        shape["segs"] = [1 if v else 0 for v in kinds] + [1] * (n - 1 - len(kinds))
        if kind == "container":
            shape["children"] = [self._shape(c, lists) for c in comp.children if c.rec.tag == R.TAG_SHAPE_COMPONENT]
        if kind == "pic":
            pic = geo.get(R.TAG_SHAPE_COMPONENT_PICTURE)
            if pic and len(pic) >= 73:
                shape["src"] = str(struct.unpack_from("<H", pic, 71)[0])
                dim = picture_dim(pic, PFX.parse_hwp5(pic)[1])
                if dim:
                    shape["imgDim"] = list(dim)
                    shape["crop"] = list(struct.unpack_from("<4i", pic, 44))
        for lh, paragraphs in self._list_groups(comp):
            ld = lh.rec.data
            prop = struct.unpack_from("<I", ld, 4)[0] if len(ld) >= 8 else 0
            margin = list(struct.unpack_from("<4H", ld, 8)) if len(ld) >= 16 else [283] * 4
            shape["text"] = {"list": len(lists), "margin": margin}
            link, nxt = struct.unpack_from("<II", ld, OBJ.HWP5_LINK_AT) if len(ld) >= OBJ.HWP5_LINK_AT + 8 else (0, 0)
            if link or nxt:  # a linked text box (글상자 연결) [관찰: 한글 뷰어, docs/hwp5-notes.md]
                shape["text"]["link"] = {"id": link, "next": nxt}
            lists.append({"key": self.reg.key(lh), "vAlign": ["TOP", "CENTER", "BOTTOM", "TOP"][prop >> 5 & 3],
                          **_text_dir(prop), "paragraphs": [self._paragraph(p) for p in paragraphs]})
            break
        return shape

    def _list_groups(self, node: Node) -> list[tuple[Node, list[Node]]]:
        """(LIST_HEADER, its paragraphs) pairs among a control's children."""
        groups: list[tuple[Node, list[Node]]] = []
        children = node.children
        i = 0
        while i < len(children):
            c = children[i]
            if c.rec.tag == R.TAG_LIST_HEADER:
                paragraphs = []
                j = i + 1
                while j < len(children) and children[j].rec.tag == R.TAG_PARA_HEADER:
                    paragraphs.append(children[j])
                    j += 1
                    if struct.unpack_from("<I", paragraphs[-1].rec.data)[0] & 0x80000000:
                        break
                groups.append((c, paragraphs))
                i = j
            else:
                i += 1
        return groups

    def _memo_field(self, data: bytes) -> dict:
        """The editor's fields of a 한글 memo: author, date and its paragraph list (the block at the end of the file)."""
        info = M5.parse_command(M5.command_of(data))
        number = M5.number_of(data)
        out = {"author": info["author"], "date": M5.date_of(info["low"], info["high"]), "lists": []}
        self._memo_seen.append(number)
        block = self.memo_blocks.get(number)
        if block is not None and not block.shown:
            block.shown = True
            out["lists"] = [{"key": self.reg.key(block.lh), "vAlign": "TOP",
                             "paragraphs": [self._paragraph(p) for p in block.paras]}]
        return out

    def _lists(self, node: Node) -> list[dict]:
        out = []
        for lh, paragraphs in self._list_groups(node):
            d = lh.rec.data
            prop = struct.unpack_from("<I", d, 4)[0] if len(d) >= 8 else 0
            entry = {"key": self.reg.key(lh), "vAlign": ["TOP", "CENTER", "BOTTOM", "TOP"][prop >> 5 & 3],
                     **_text_dir(prop), "paragraphs": [self._paragraph(p) for p in paragraphs]}
            if len(d) >= 16:
                entry["width"], entry["height"] = struct.unpack_from("<II", d, 8)
            out.append(entry)
        return out

    def _table(self, node: Node) -> dict:
        item = object_common(node.rec.data)
        table = node.child(R.TAG_TABLE)
        if table is None:
            return item
        d = table.rec.data
        attr, rows, cols, spacing, ml, mr, mt, mb = struct.unpack_from("<IHHH4H", d)
        pos = 18 + 2 * rows
        border_fill = struct.unpack_from("<H", d, pos)[0] if pos + 2 <= len(d) else 1
        item.update({"rows": rows, "cols": cols, "cellSpacing": spacing, "inMargin": [ml, mr, mt, mb],
                     "borderFill": border_fill, "pageBreak": ["NONE", "TABLE", "CELL", "CELL"][attr & 3],
                     "repeatHeader": bool(attr >> 2 & 1)})
        cells = []
        after_table = False
        for lh, paragraphs in self._list_groups(node):
            # A caption's list comes before the TABLE record; cells follow it.
            after_table = after_table or node.children.index(lh) > node.children.index(table)
            if not after_table:
                continue
            cd = lh.rec.data
            prop = struct.unpack_from("<I", cd, 4)[0]
            col, row, col_span, row_span, w, h, cl, cr, ct, cb, bf = struct.unpack_from("<4HII4HH", cd, 8)
            cells.append({"key": self.reg.key(lh), "row": row, "col": col, "rowSpan": row_span, "colSpan": col_span,
                          "width": w, "height": h, "margin": [cl, cr, ct, cb] if prop >> 16 & 1 else None,
                          "borderFill": bf, "vAlign": ["TOP", "CENTER", "BOTTOM", "TOP"][prop >> 5 & 3], **_text_dir(prop),
                          "header": bool(prop >> 18 & 1), "protect": bool(prop >> 17 & 1),
                          "oneLine": (prop >> 3 & 3) == 1, "name": HBODY.Section.list_name(cd, 38),
                          "paragraphs": [self._paragraph(p) for p in paragraphs]})
        end = pos + 4  # border fill, zone count, then 5 WORDs a zone: rows before columns [관찰: 한글 뷰어]
        count = struct.unpack_from("<H", d, pos + 2)[0] if end <= len(d) else 0
        zones = [struct.unpack_from("<5H", d, at) for at in range(end, min(end + 10 * count, len(d) - 9), 10)]
        self.zone_next = CZ.mark(cells, zones, self.zone_next)
        item["lists"] = cells
        return item

    # -- binaries --

    # -- OLE objects and charts (app/ole.py) --

    def _ole_storage(self, bin_id: int) -> tuple[str, bytes] | None:
        """(stream name, the OLE item's bytes) of a BinData storage, or None."""
        if bin_id in self.ole_stash:
            name, raw = self.ole_stash[bin_id]
            return name, self._ole_inflate(bin_id, raw)
        want = f"bindata/bin{bin_id:04x}."
        name = next((n for n in self.file.cfb.streams() if n.lower().startswith(want)), None)
        if name is None:
            return None
        return name, self._ole_inflate(bin_id, self.file.cfb.read(name))

    def _ole_compressed(self, bin_id: int) -> bool:
        info = DocInfo(self.file.docinfo)
        item = next((b for b in info.bin_items if b.get("id") == bin_id), {"compress": 0})
        return item.get("compress") == 1 or (item.get("compress") == 0 and self.file.header.compressed)

    def _ole_inflate(self, bin_id: int, data: bytes) -> bytes:
        if self._ole_compressed(bin_id):
            try:
                return R.decompress(data)
            except Exception:  # some writers store it uncompressed anyway
                pass
        return data

    @staticmethod
    def _video_record(node: Node, comp: Node) -> dict | None:
        """The parsed HWPTAG_VIDEO_DATA of a ``$vid`` object (under its SHAPE_COMPONENT, or the control), else None."""
        if comp.rec.data[:4] != b"div$":
            return None
        rec = comp.child(R.TAG_VIDEO_DATA) or node.child(R.TAG_VIDEO_DATA)
        return VID.parse_record(rec.rec.data) if rec is not None else None

    def _video_item(self, rec: dict) -> dict:
        """``video`` of a video object (see app/video.py): BinData ids as keys; ids the file does not list are dropped."""
        info = getattr(self, "info", None) or DocInfo(self.file.docinfo)
        listed = {b.get("id"): b for b in info.bin_items if b.get("kind") != "link"}
        file_item = listed.get(rec["file"]) if rec["type"] == "local" else None
        poster = rec["poster"] if rec["poster"] in listed else None
        video = {"type": rec["type"], "file": str(rec["file"]) if file_item is not None else None,
                 "poster": str(poster) if poster is not None else None, "tag": rec["tag"],
                 "format": file_item.get("ext", "") if file_item else "",
                 "mime": VID.mime_of(file_item.get("ext", ""), None) if file_item else ""}
        return {"video": VID.info(video), "className": "동영상", "src": video["poster"]}

    def _ole_item(self, bin_id: int) -> dict:
        found = self._ole_storage(bin_id)
        out = OLEA.view_fields(found[1]) if found else {}
        out["src"] = f"ole~{bin_id}"
        return out

    def _apply_chart(self, ctrl: Node, it: dict) -> bool:
        """A known chart whose data, title, legend or kind the editor changed: its OOXMLChartContents stream is rewritten."""
        old = self.chart_base[it["c"]]
        kept = self.legacy_kept.get(it["c"])
        if kept is not None and it.get("chart") == kept[0]:  # undone past the conversion of an old chart
            if old.get("legacy"):
                return False
            self.file.cfb.write(kept[1], kept[2])
            self.chart_base[it["c"]] = copy.deepcopy(kept[0])
            self._changed = True
            return True
        new = OLEA.check_chart(it.get("chart"), old)
        if not OLEA.chart_edited(old, new):
            return False
        comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
        rec = comp.child(R.TAG_SHAPE_COMPONENT_OLE) if comp is not None else None
        if rec is None or len(rec.rec.data) < 14:
            raise EditError(f"{it['c']} is not an OLE object")
        bin_id = struct.unpack_from("<H", rec.rec.data, 12)[0]
        found = self._ole_storage(bin_id)
        info = OLE.describe(found[1]) if found else None
        converting = bool(old.get("legacy")) and info is not None and info.legacy_chart is not None
        if not converting and (info is None or info.chart_xml is None):
            raise EditError("this OLE object is not a chart that can be edited")
        try:
            if converting:
                self.legacy_kept[it["c"]] = (old, found[0], self.file.cfb.read(found[0]))
            xml = CH.build_chart_xml(new) if converting else CH.apply_chart(info.chart_xml, old, new)
        except ValueError as exc:
            raise EditError(str(exc)) from None
        name, data = found
        data = OLE.chart_storage(xml, data, (int(it["width"]), int(it["height"])))
        bins = getattr(self, "info", None) or DocInfo(self.file.docinfo)
        item = next((b for b in bins.bin_items if b.get("id") == bin_id), {"compress": 0})
        compressed = item.get("compress") == 1 or (item.get("compress") == 0 and self.file.header.compressed)
        self.file.cfb.write(name, R.compress(data) if compressed else data)
        self.chart_base[it["c"]] = copy.deepcopy(new)
        self._changed = True
        return True

    def _add_storage(self, data: bytes) -> int:
        """Store an OLE item as a BinData storage (stream, BIN_DATA record, ID_MAPPINGS count); its storage id, which is
        what the object's records refer to (the id of the BIN_DATA record, not its position in the list)."""
        recs = self.file.docinfo
        where = [i for i, r in enumerate(recs) if r.tag == R.TAG_BIN_DATA]
        used = {struct.unpack_from("<H", recs[i].data, 2)[0] for i in where
                if len(recs[i].data) >= 4 and struct.unpack_from("<H", recs[i].data)[0] & 0xF != 0}
        index = len(where) + 1
        storage = index
        names = [n.lower() for n in self.file.cfb.streams()]
        while storage in used or any(n.startswith(f"bindata/bin{storage:04x}.") for n in names):
            storage += 1
        if storage > 0xFFFF:
            raise EditError("too many embedded objects")
        mapping = next((i for i, r in enumerate(recs) if r.tag == R.TAG_ID_MAPPINGS), None)
        if mapping is None:
            raise EditError("this document has no ID_MAPPINGS record")
        # STORAGE (type 2), default compression, storage id, extension "OLE" [관찰: basic_ole.hwp]
        rec = R.Record(R.TAG_BIN_DATA, 1, struct.pack("<HH", 0x0002, storage) + _wstr_out("OLE"))
        recs.insert(where[-1] + 1 if where else mapping + 1, rec)
        self._bump_mapping(0)
        self.file.cfb.write(f"BinData/BIN{storage:04X}.OLE", R.compress(data) if self.file.header.compressed else data)
        self.file.mark_dirty("DocInfo")
        return storage

    def _build_chart(self, it: dict, level: int) -> tuple[bytes, Node]:
        """A new chart: an OLE storage with ``OOXMLChartContents`` and the gso records of an OLE object."""
        chart, width, height = OLEA.new_chart_item(it)
        try:
            xml = CH.build_chart_xml(chart)
        except ValueError as exc:
            raise EditError(str(exc)) from None
        index = self._add_storage(OLE.chart_storage(xml, None, (width, height)))
        HPN = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
        el = ET.Element(HPN + "chart", {"id": str(1_000_000_001 + secrets.randbelow(1_000_000_000)),
                                        "zOrder": str(1000 + len(self.created)), "numberingType": "PICTURE",
                                        "textWrap": "TOP_AND_BOTTOM", "textFlow": "BOTH_SIDES", "lock": "0"})
        ET.SubElement(el, HPN + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                       "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(el, HPN + "pos", {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
                                        "vertRelTo": "PARA", "horzRelTo": "COLUMN", "vertAlign": "TOP",
                                        "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(el, HPN + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        sw = SectionWriter(None, {})
        records = [R.Record(R.TAG_CTRL_HEADER, 0, sw.object_common(el, _cid("gso "), 1))]
        records += [R.Record(r.tag, r.level + 1, r.data) for r in sw.ole_component(el, True, index, 0)]
        ctrl = build_tree([R.Record(r.tag, level + r.level, r.data) for r in records])[0]
        raw = _ctrl_chars(11, _cid("gso "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        self.chart_base[key] = copy.deepcopy(chart)
        if not it["inline"]:
            self._apply_object(ctrl, {**it, "c": key})
        self.obj_base[key] = OBJ.snapshot(it)
        self._new_caption(ctrl, it, key)
        return raw, ctrl

    # -- embedded objects (app/oleobj.py) --

    def ole_item_bytes(self, ref: str) -> bytes | None:
        """The OLE item (size and compound file) of a BinData storage id."""
        try:
            found = self._ole_storage(int(ref))
        except ValueError:
            return None
        return found[1] if found else None

    def _track_objects(self) -> None:
        for src in self.ole_base.values():
            ref = int(src[4:]) if src.startswith("ole~") else self.upload_bins.get(src)
            if ref is not None:
                self.ole_tracked[ref] = True

    def _restore_objects(self) -> None:
        for name, raw in self.ole_stash.values():
            self.file.cfb.write(name, raw)
        self.ole_stash.clear()

    def _purge_objects(self) -> None:
        """A tracked object's data that no OLE object refers to any more is replaced by an empty compound file. Its
        stream and BIN_DATA record stay, so no other item's number moves."""
        if not self.ole_tracked:
            return
        used = {struct.unpack_from("<H", r.data, 12)[0] for name in self.streams for r in self.file.records(name)
                if r.tag == R.TAG_SHAPE_COMPONENT_OLE and len(r.data) >= 14}
        empty = OLE.with_size(CompoundFile().to_bytes())
        for bin_id in [b for b in self.ole_tracked if b not in used]:
            found = self._ole_storage(bin_id)
            if found is None or found[1] == empty:
                continue
            name = found[0]
            self.ole_stash[bin_id] = (name, self.file.cfb.read(name))
            self.file.cfb.write(name, R.compress(empty) if self._ole_compressed(bin_id) else empty)

    def _store_object(self, up) -> int:
        if up.id not in self.upload_bins:
            self.upload_bins[up.id] = self._add_storage(up.storage)
        return self.upload_bins[up.id]

    def _build_object(self, it: dict, level: int) -> tuple[bytes, Node]:
        """A new embedded object: a STORAGE BinData item and the gso records of an OLE object, the records the HWPX
        converter writes for an ``hp:ole`` [관찰: basic_ole.hwp has the same ones]."""
        up, width, height = OO.check_new(it, self.uploads)
        index = self._store_object(up)
        HPN = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
        HCN = "{http://www.hancom.co.kr/hwpml/2011/core}"
        el = ET.Element(HPN + "ole", {"id": str(1_000_000_001 + secrets.randbelow(1_000_000_000)),
                                      "zOrder": str(1000 + len(self.created)), "numberingType": "PICTURE",
                                      "textWrap": "TOP_AND_BOTTOM", "textFlow": "BOTH_SIDES", "lock": "0"})
        ET.SubElement(el, HPN + "orgSz", {"width": str(width), "height": str(height)})
        ET.SubElement(el, HCN + "extent", {"x": str(width), "y": str(height)})
        ET.SubElement(el, HPN + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                       "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(el, HPN + "pos", {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
                                        "vertRelTo": "PARA", "horzRelTo": "COLUMN", "vertAlign": "TOP",
                                        "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(el, HPN + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        ET.SubElement(el, HPN + "shapeComment").text = OO.comment(up.class_name)
        sw = SectionWriter(None, {})
        records = [R.Record(R.TAG_CTRL_HEADER, 0, sw.object_common(el, _cid("gso "), 1))]
        records += [R.Record(r.tag, r.level + 1, r.data) for r in sw.ole_component(el, True, index, 1)]
        ctrl = build_tree([R.Record(r.tag, level + r.level, r.data) for r in records])[0]
        raw = _ctrl_chars(11, _cid("gso "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        self.ole_base[key] = it["src"]
        if not it["inline"]:
            self._apply_object(ctrl, {**it, "c": key})
        self.obj_base[key] = OBJ.snapshot(it)
        self._new_caption(ctrl, it, key)
        return raw, ctrl

    def _apply_ole(self, ctrl: Node, it: dict) -> None:
        """바꾸기 (or its undo): the object refers to another storage; the old one stays in the file."""
        src, old = it.get("src"), self.ole_base[it["c"]]
        if src == old:
            return
        comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
        rec = comp.child(R.TAG_SHAPE_COMPONENT_OLE) if comp is not None else None
        if rec is None or len(rec.rec.data) < 14 or not OO.is_object_key(src):
            raise EditError(f"{it['c']} is not an embedded object")
        up = self.uploads.get_object(src)
        if up is not None:
            bin_id = self._store_object(up)
        elif src.startswith("ole~") and self.ole_item_bytes(src[4:]) is not None:
            bin_id = int(src[4:])
        else:
            raise EditError(f"the object refers to a file that was not uploaded: {src!r}")
        data = rec.rec.data
        rec.rec.data = data[:12] + struct.pack("<H", bin_id) + data[14:]
        self.ole_base[it["c"]] = src
        self._changed = True

    def binary(self, key: str) -> tuple[bytes, str]:
        up = self.uploads.any(key)
        if up is not None:
            return up.data, up.media_type
        if key.startswith("ole~"):  # the picture of an OLE object
            try:
                found = self._ole_storage(int(key[4:]))
            except ValueError:
                raise KeyError(key) from None
            if found is None:
                raise KeyError(key)
            return OLE.view(found[1])
        info = getattr(self, "info", None) or DocInfo(self.file.docinfo)
        try:
            bin_id = int(key)
        except ValueError:
            raise KeyError(key) from None
        item = next((b for b in info.bin_items if b.get("id") == bin_id), None)
        if item is None:
            raise KeyError(key)
        name = f"BinData/BIN{bin_id:04X}.{item['ext']}"
        if name not in self.file.cfb:
            raise KeyError(key)
        data = self.file.cfb.read(name)
        compressed = item["compress"] == 1 or (item["compress"] == 0 and self.file.header.compressed)
        if compressed:
            try:
                data = R.decompress(data)
            except Exception:  # some writers store it uncompressed anyway
                pass
        return data, MIME.get(item["ext"]) or VID.mime_of(item["ext"], None)

    # -- apply --

    def apply(self, model: dict) -> None:
        """Write ``model`` into the document. Embedded files of objects the user deleted or replaced leave it."""
        self._restore_objects()
        self._track_objects()
        self._apply_model(CLONE.expand(self, model))  # pasted copies (clone.py)
        self._track_objects()
        self._purge_objects()

    def _apply_model(self, model: dict) -> None:
        self.style_map = {}
        self._faces = None
        check_unique_keys(model)
        check_furniture(model)
        marks.check_model(model, self.mark_names)
        secs.check_model(model, self.page_base, getattr(self, "bare_sections", frozenset()))
        MP.check_model(model, "hwp")
        NOTES.check_model(model, self.note_base)
        for k, s in enumerate(model["sections"]):  # not written (no known place); the server converts with it
            if "lineNumbers" in s:
                try:
                    LN.check(s["lineNumbers"])
                except ValueError as exc:
                    raise EditError(f"section {k + 1}: {exc}") from None
        secs.check_refs(model, self, lambda o: isinstance(o, Node) and o.rec.tag == R.TAG_CTRL_HEADER and o.rec.data[:4] == _cid("secd"),
                        lambda o: isinstance(o, Node) and o.rec.tag == R.TAG_CTRL_HEADER and o.rec.data[:4] == _cid("cold"))
        keys = secs.assign_keys(self, len(self.trees))
        plan = secs.plan_sections(keys, model["sections"])
        reflow = COLS.first_changed(model, self.cols_base)
        self._add_definitions(model)
        self._add_border_fills(model)
        self._add_tab_defs(model)
        docinfo.hwp5_apply(self.file, model.get("meta"), self.meta_base)
        scriptmodel.apply(self, self.file.cfb, model)
        if "script" in model:  # the header bit for scripts may have changed
            self.file.header = R.FileHeader.parse(self.file.cfb.read("FileHeader"))
        self._add_shapes(model)
        self._add_track(model)
        self.border_count = sum(1 for r in self.file.docinfo if r.tag == R.TAG_BORDER_FILL)
        self.char_count = len(DocInfo(self.file.docinfo).by_tag.get(R.TAG_CHAR_SHAPE, []))
        self.para_count = len(DocInfo(self.file.docinfo).by_tag.get(R.TAG_PARA_SHAPE, []))
        style_plan = styles.plan_styles(model, DocInfo(self.file.docinfo).styles(), set(range(self.para_count)),
                                  set(range(self.char_count)))
        if style_plan is not None:
            styles.hwp5_apply_styles(self, style_plan, self._set_mapping)
        # (old index or None, section tree, changed) in the model's order
        final: list[tuple[int | None, list[Node], bool]] = []
        new_keys: list[str] = []
        saved = [list(r) for r in self.trees]
        # the memo numbers the file's fields have (a block no field has is kept as it is): before anything changes
        self._memo_present = {n for roots in self.trees for rec in flatten(roots) if rec.tag == R.TAG_CTRL_HEADER
                              and (n := M5.number_of(rec.data)) is not None} if self.memo_list else set()
        try:
            for si, (index, sec) in enumerate(zip(plan, model["sections"])):
                self._changed = False
                if index is None:
                    prev = final[-1][1] if final else self.trees[0]
                    roots: list[Node] = []
                    new_roots = self._apply_list(sec["paragraphs"], 0, prev[0])
                    roots[:] = new_roots
                    new_keys.append(secs.new_key(self))
                    self.created[str(sec["tmp"])] = new_keys[-1]
                    self._changed = True
                else:
                    roots = self.trees[index]
                    new_keys.append(keys[index])
                    new_roots = self._apply_list(sec["paragraphs"], 0, roots[0])
                    if [id(n) for n in new_roots] != [id(n) for n in roots]:
                        self._changed = True
                    roots[:] = new_roots
                if si in reflow:  # a column definition changed: 한글 lays the paragraphs from there out again
                    for node in roots[reflow[si]:]:
                        self._reset_lines(node)
                    self._changed = True
                if "page" in sec and secs.hwp5_write_page(roots, sec["page"]):
                    self._changed = True
                if "grid" in sec and secs.hwp5_write_grid(roots, sec["grid"]):
                    for node in roots:  # 줄/글자 격자 changed: 한글 lays every paragraph out again
                        self._reset_lines(node)
                    self._changed = True
                if "textDir" in sec and secs.hwp5_write_text_dir(roots, sec):
                    for node in roots:  # 글자 방향 changed: every paragraph is laid out again
                        self._reset_lines(node)
                    self._changed = True
                if "pageBorder" in sec and styles.hwp5_write_page_borders(
                        secs.hwp5_secd(roots), sec["pageBorder"], set(range(self.border_count + 1))):
                    self._changed = True
                secd = secs.hwp5_secd(roots)
                page = sec.get("page") or self.page_base.get(new_keys[-1]) or {}
                base = self.note_base.get(new_keys[-1])
                if MP.hwp5_apply(self, secd, sec, page):
                    self._changed = True
                if NOTES.hwp5_apply(secd, sec, base) | NOTES.hwp5_sync(roots, sec, base) | NOTES.hwp5_start(secd, sec):
                    self._changed = True
                final.append((index, roots, self._changed))
        except Exception:
            for roots, old in zip(self.trees, saved):  # the sections keep their paragraphs
                roots[:] = old
            raise
        if style_plan is not None and style_plan.deleted:
            self.style_map = dict(style_plan.map)
        if style_plan is not None and style_plan.renumbers:
            # styles were deleted: every paragraph header (also in unchanged sections) takes its new id
            memo_paras = [b.paras for b in self.memo_blocks.values()]  # (the memo paragraphs too)
            moved = styles.hwp5_renumber([roots for _, roots, _ in final] + memo_paras, style_plan)
            if any(k >= len(final) for k in moved):
                self.memo_dirty = True
            final = [(i, roots, changed or k in moved) for k, (i, roots, changed) in enumerate(final)]
        final, memo_records = self._finish_memos(model, final)
        names = [f"BodyText/Section{i}" for i in range(len(final))]
        pending = {}
        for k, (name, (index, roots, changed)) in enumerate(zip(names, final)):
            if changed or (index is not None and self.streams[index] != name):
                pending[name] = flatten(roots) + (memo_records if k == len(final) - 1 else [])
        for name, recs in pending.items():
            self.file._records[name] = recs
            self.file.mark_dirty(name)
            self.file._text_changed = True
        if len(final) != len(self.trees):
            secs.hwp5_set_section_count(self.file, len(final))
        self.streams = names
        self.trees = [roots for _, roots, _ in final]
        self._prune_track()
        header = self.file.header
        if header.flags & R.FLAG_TRACK_CHANGES and self.file._dirty:
            # a file we changed is saved without bit 14 (변경 추적 문서): the viewer refuses it otherwise [관찰]
            header.flags &= ~R.FLAG_TRACK_CHANGES
            self.file.cfb.write("FileHeader", header.to_bytes())
        self.sec_keys = new_keys

    # -- new character / paragraph shapes --

    def _bump_mapping(self, index: int, by: int = 1) -> None:
        recs = self.file.docinfo
        rec = next(r for r in recs if r.tag == R.TAG_ID_MAPPINGS)
        data = bytearray(rec.data)
        if len(data) < 4 * (index + 1):
            raise EditError("this document's ID_MAPPINGS record is too old to add shapes")
        (n,) = struct.unpack_from("<i", data, 4 * index)
        struct.pack_into("<i", data, 4 * index, n + by)
        rec.data = bytes(data)

    def _set_mapping(self, index: int, value: int) -> None:
        rec = next(r for r in self.file.docinfo if r.tag == R.TAG_ID_MAPPINGS)
        if len(rec.data) < 4 * (index + 1):
            raise EditError("this document's ID_MAPPINGS record is too old to hold the style count")
        data = bytearray(rec.data)
        struct.pack_into("<i", data, 4 * index, value)
        rec.data = bytes(data)

    def _face_id(self, lang: int, face: str) -> int:
        recs = self.file.docinfo
        # the names are parsed once per save: an inserted document adds hundreds of character shapes, seven fonts each
        counts = next((r.data[4:32] for r in recs if r.tag == R.TAG_ID_MAPPINGS), b"")  # of the fonts, per language
        if self._faces is None or self._faces[0] != counts:
            self._faces = (counts, DocInfo(recs).faces)
        names = self._faces[1][lang]
        if face in names:
            return names.index(face)
        faces = [i for i, r in enumerate(recs) if r.tag == R.TAG_FACE_NAME]
        if not faces:
            raise EditError("the document has no font list")
        mapping = next(r for r in recs if r.tag == R.TAG_ID_MAPPINGS).data
        before = sum(struct.unpack_from(f"<{lang + 1}i", mapping, 4))  # fonts of this and the earlier languages
        at = faces[before - 1] + 1 if before else faces[0]
        enc = face.encode("utf-16-le")
        data = struct.pack("<BH", 1, len(enc) // 2) + enc  # 1 = TrueType, name only
        recs.insert(at, R.Record(R.TAG_FACE_NAME, recs[faces[0]].level, data))
        self._bump_mapping(1 + lang)
        names.append(face)
        self._faces = (next(r for r in recs if r.tag == R.TAG_ID_MAPPINGS).data[4:32], self._faces[1])
        return len(names) - 1

    # -- new and edited bullets and numberings (app/numbering.py) --

    @staticmethod
    def _numbering_bytes(d: dict) -> bytes:
        heads = {h["level"]: h for h in d["levels"]}
        plain = struct.pack("<IhhI", 0x0C, 0, 50, 0xFFFFFFFF)  # a level the definition does not have

        def head(lv: int) -> bytes:
            h = heads.get(lv)
            return (_head_raw(h, True) + _utf16(h["format"])) if h else plain + _utf16("")

        data = b"".join(head(lv) for lv in range(1, 8))
        data += struct.pack("<H", d["start"])
        data += b"".join(struct.pack("<I", heads[lv]["start"] if lv in heads else 1) for lv in range(1, 8))
        data += b"".join(head(lv) for lv in range(8, 11))  # 5.1.0.0 and later
        return data + b"".join(struct.pack("<I", heads[lv]["start"] if lv in heads else 1) for lv in range(8, 11))

    @staticmethod
    def _edit_numbering(data: bytes, d: dict) -> bytes:
        """The NUMBERING record ``data`` with the levels and the start number of ``d``; the layout stays."""
        parsed = parse_numbering(data)
        heads = parsed["heads"]
        if len(heads) != len(d["levels"]):
            raise EditError("this numbering record does not have the levels the model has")
        for h, lv in zip(heads, d["levels"]):
            h["raw"] = _head_raw(lv, True, h["raw"])
            h["format"] = lv["format"]
            h["start"] = lv["start"]
        out = b"".join(h["raw"] + _utf16(h["format"]) for h in heads[:7])
        out += struct.pack("<H", d["start"])
        if parsed["has_starts"]:
            out += b"".join(struct.pack("<I", h["start"]) for h in heads[:7])
        out += b"".join(h["raw"] + _utf16(h["format"]) for h in heads[7:])
        if parsed["ext_starts"]:
            out += b"".join(struct.pack("<I", h["start"]) for h in heads[7:])
        return out + parsed["tail"]

    def _bullet_bytes(self, d: dict, old: bytes | None = None) -> bytes:
        """A BULLET record (표 42, as 한글 writes it: 25 bytes): head, character, picture flag, image info
        (contrast, brightness, effect, BinItem id) and the checked character. ``old``: the record to edit."""
        data = bytearray(old if old is not None else b"\x00" * 25)
        if len(data) < 25:
            data += b"\x00" * (25 - len(data))
        data[0:12] = _head_raw(d, False, bytes(data[0:12]) if old is not None else None)
        struct.pack_into("<H", data, 12, ord(d["char"]))
        if d["src"]:
            index = self._bullet_image(d["src"])
            struct.pack_into("<i", data, 14, index)
            struct.pack_into("<bbBH", data, 18, 0, 0, 0, index)
        else:
            struct.pack_into("<i", data, 14, 0)
            data[18:23] = b"\x00" * 5
        struct.pack_into("<H", data, len(data) - 2, ord(d["checkedChar"]) if d["checkedChar"] else 0)
        return bytes(data)

    def _stored_sources(self, entries: Any) -> Any:
        """The bullets with the pictures stored by an earlier save named by their BinItem id (the client keeps the
        upload id it was given)."""
        if not isinstance(entries, dict):
            return entries
        return {k: ({**e, "src": str(self.upload_bins[e["src"]])} if isinstance(e, dict) and e.get("src") in self.upload_bins else e)
                for k, e in entries.items()}

    def _bullet_image(self, src: str) -> int:
        """The BinItem id written into a picture bullet: an upload is stored in the file, anything else must be an
        image the file already has (its id as the pictures of this model show it)."""
        up = self.uploads.get(src)
        if up is not None:
            return self._add_binary(up)
        try:
            self.binary(src)
            return int(src)
        except (KeyError, ValueError):
            raise EditError(f"the picture bullet refers to an image the document does not have: {src!r}") from None

    def _add_definitions(self, model: dict) -> None:
        recs = self.file.docinfo
        before = {R.TAG_NUMBERING: (R.TAG_TAB_DEF, R.TAG_CHAR_SHAPE, R.TAG_BORDER_FILL),
                  R.TAG_BULLET: (R.TAG_NUMBERING, R.TAG_TAB_DEF, R.TAG_CHAR_SHAPE, R.TAG_BORDER_FILL)}
        counts = {}
        info = DocInfo(recs)
        current = {"numbering": info.numberings(), "bullet": info.bullets()}
        chars = max(sum(1 for r in recs if r.tag == R.TAG_CHAR_SHAPE), len(model.get("charShapes") or []))
        for kind, key, tag, slot in (("numbering", "numberings", R.TAG_NUMBERING, 11),
                                     ("bullet", "bullets", R.TAG_BULLET, 12)):
            count = sum(1 for r in recs if r.tag == tag)
            edited, added = NUM.plan(self._stored_sources(model.get(key)), current[kind], kind, chars, hwp_formats=True)
            for i, d in edited.items():
                rec = [r for r in recs if r.tag == tag][i - 1]
                data = self._edit_numbering(rec.data, d) if kind == "numbering" else self._bullet_bytes(d, rec.data)
                # (a picture bullet may have added a BIN_DATA record: find the position only now)
                where = [k for k, r in enumerate(recs) if r.tag == tag][i - 1]
                recs[where] = R.Record(tag, rec.level, data)
                self.file.mark_dirty("DocInfo")
            for d in added:
                # (a picture bullet adds a BIN_DATA record: make the bytes first, then find the place)
                data = self._numbering_bytes(d) if kind == "numbering" else self._bullet_bytes(d)
                level = next((r.level for r in recs if r.tag == tag), 1)
                last = max((i for i, r in enumerate(recs) if r.tag == tag), default=None)
                for earlier in before[tag]:
                    if last is not None:
                        break
                    last = max((i for i, r in enumerate(recs) if r.tag == earlier), default=None)
                if last is None:
                    raise EditError("this document's DocInfo has no place for a new numbering or bullet")
                recs.insert(last + 1, R.Record(tag, level, data))
                self._bump_mapping(slot)
                self.file.mark_dirty("DocInfo")
            counts[kind] = count + len(added)
        self._ref_ids = {k: set(range(1, n + 1)) for k, n in counts.items()}

    def _add_shapes(self, model: dict) -> None:
        recs = self.file.docinfo
        changed = False
        for kind, tag, slot in (("char", R.TAG_CHAR_SHAPE, 9), ("para", R.TAG_PARA_SHAPE, 13)):
            count = sum(1 for r in recs if r.tag == tag)
            added = new_shapes(model.get(f"{kind}Shapes"), count, kind)
            if kind == "para":
                check_heading_refs(added, self._ref_ids["numbering"], self._ref_ids["bullet"])
            check_border_refs(added, set(range(sum(1 for r in recs if r.tag == R.TAG_BORDER_FILL) + 1)), kind)
            if kind == "para":
                check_tab_refs(added, sum(1 for r in recs if r.tag == R.TAG_TAB_DEF))
            where = [i for i, r in enumerate(recs) if r.tag == tag]
            for _new_id, base, changes in added:
                source = recs[where[base]]
                data = bytearray(source.data)
                size = len(recs)
                if kind == "char":
                    self._set_char(data, changes)
                else:
                    self._set_para(data, changes)
                if len(recs) != size:  # new fonts moved them
                    where = [i for i, r in enumerate(recs) if r.tag == tag]
                where.append(where[-1] + 1)
                recs.insert(where[-1], R.Record(tag, source.level, bytes(data)))
                self._bump_mapping(slot)
                changed = True
        if changed:
            self.file.mark_dirty("DocInfo")

    def _add_tab_defs(self, model: dict) -> None:
        recs = self.file.docinfo
        count = sum(1 for r in recs if r.tag == R.TAG_TAB_DEF)
        added = new_tab_defs(model.get("tabDefs"), count)
        for _new_id, d in added:
            where = [i for i, r in enumerate(recs) if r.tag == R.TAG_TAB_DEF]
            if where:
                at, level = where[-1] + 1, recs[where[-1]].level
            else:
                before = [i for i, r in enumerate(recs) if r.tag in (R.TAG_CHAR_SHAPE, R.TAG_BORDER_FILL)]
                if not before:
                    raise EditError("this document's DocInfo has no place for a tab definition")
                at, level = max(before) + 1, recs[max(before)].level
            data = struct.pack("<Ii", (1 if d["autoLeft"] else 0) | (2 if d["autoRight"] else 0), len(d["tabs"]))
            for t in d["tabs"]:
                data += struct.pack("<iBBH", t["pos"] * 2, TAB_TYPES.index(t["type"]), BORDER_TYPES.index(t["leader"]), 0)
            recs.insert(at, R.Record(R.TAG_TAB_DEF, level, data))
            self._bump_mapping(10)
        if added:
            self.file.mark_dirty("DocInfo")

    def _add_border_fills(self, model: dict) -> None:
        recs = self.file.docinfo
        count = sum(1 for r in recs if r.tag == R.TAG_BORDER_FILL)
        added = new_border_fills(model.get("borderFills"), count)
        for _new_id, base, entry in added:
            image = check_fill_image(entry["image"]) if entry.get("image") else None
            bin_id = self._bullet_image(image["src"]) if image else 0  # (may add a BIN_DATA record: before the places)
            where = [i for i, r in enumerate(recs) if r.tag == R.TAG_BORDER_FILL]
            source = recs[where[base - 1]]
            data = bytearray(source.data[:32].ljust(32, b"\0"))
            for n, side in enumerate(("left", "right", "top", "bottom", "diagonal")):
                s = entry["sides"][side]
                struct.pack_into("<BBI", data, 2 + 6 * n, BORDER_TYPES.index(s["type"]), BORDER_WIDTHS.index(s["width"]),
                                 _colorref(s["color"]))
            if entry.get("diag") is not None:
                (flags,) = struct.unpack_from("<H", data, 0)
                flags = flags & ~0xFC | (2 << 2 if entry["diag"].get("slash") else 0) | (2 << 5 if entry["diag"].get("backSlash") else 0)
                struct.pack_into("<H", data, 0, flags)
            if entry.get("fill") or image:
                kind = (1 if entry.get("fill") else 0) | (2 if image else 0)
                fill = struct.pack("<I", kind)
                if entry.get("fill"):
                    fill += struct.pack("<IIi", _colorref(entry["fill"]), 0x999999, -1)
                if image:
                    fill += struct.pack("<BbbBH", IMAGE_MODES.index(image["mode"]), image["contrast"], image["bright"],
                                        PFX.EFFECTS.index(image["effect"]), bin_id)
                fill += struct.pack("<I", 0) + bytes(bin(kind).count("1"))
            else:
                fill = struct.pack("<II", 0, 0)
            recs.insert(where[-1] + 1, R.Record(R.TAG_BORDER_FILL, source.level, bytes(data) + fill))
            self._bump_mapping(8)
        if added:
            self.file.mark_dirty("DocInfo")

    def _set_char(self, d: bytearray, changes: dict) -> None:
        (attr,) = struct.unpack_from("<I", d, 46)

        def bit(n: int, on: bool) -> None:
            nonlocal attr
            attr = attr | (1 << n) if on else attr & ~(1 << n)

        def colorref(value: str | None) -> int:
            if value is None:
                return 0xFFFFFFFF
            r, g, b = int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)
            return b << 16 | g << 8 | r

        for key, value in changes.items():
            if key == "faces":
                struct.pack_into("<7H", d, 0, *(self._face_id(k, face) for k, face in enumerate(value)))
            elif key == "ratio":
                struct.pack_into("<7B", d, 14, *value)
            elif key == "spacing":
                struct.pack_into("<7b", d, 21, *value)
            elif key == "relSize":
                struct.pack_into("<7B", d, 28, *value)
            elif key == "offset":
                struct.pack_into("<7b", d, 35, *value)
            elif key == "size":
                struct.pack_into("<i", d, 42, value)
            elif key == "italic":
                bit(0, value)
            elif key == "bold":
                bit(1, value)
            elif key == "underline":
                attr = attr & ~(3 << 2) | UNDERLINES.index(value) << 2
            elif key == "underlineShape":
                attr = attr & ~(15 << 4) | LINE_SHAPES.index(value) << 4
            elif key == "outline":
                attr = attr & ~(7 << 8) | OUTLINES.index(value) << 8
            elif key == "shadow":
                attr = attr & ~(3 << 11) | SHADOWS.index(value) << 11
            elif key == "shadowColor":
                if len(d) < 68:
                    raise EditError("this document's character shapes have no shadow color")
                struct.pack_into("<I", d, 64, colorref(value))
            elif key in ("shadowX", "shadowY"):
                struct.pack_into("<b", d, 50 if key == "shadowX" else 51, value)
            elif key == "emboss":
                bit(13, value)
            elif key == "engrave":
                bit(14, value)
            elif key == "sup":
                bit(15, value)
            elif key == "sub":
                bit(16, value)
            elif key == "symMark":
                attr = attr & ~(15 << 21) | SYM_MARKS.index(value) << 21
            elif key == "useFontSpace":
                bit(25, value)
            elif key == "useKerning":
                bit(30, value)
            elif key in ("strike", "strikeShape"):
                if key == "strikeShape" and "strike" in changes:
                    continue
                on = changes["strike"] if "strike" in changes else bool(attr >> 18 & 7)
                shape = changes.get("strikeShape", LINE_SHAPES[attr >> 26 & 15] if (attr >> 26 & 15) < len(LINE_SHAPES) else "SOLID")
                kept = attr >> 18 & 7 or 1
                attr &= ~(15 << 26)
                attr &= ~(7 << 18)
                if on:
                    attr |= kept << 18 | LINE_SHAPES.index(shape) << 26
            elif key == "color":
                struct.pack_into("<I", d, 52, colorref(value))
            elif key == "underlineColor":
                struct.pack_into("<I", d, 56, colorref(value))
            elif key == "shade":
                struct.pack_into("<I", d, 60, colorref(value))
            elif key == "borderFill":
                if len(d) < 70:
                    raise EditError("this document's character shapes have no border fill")
                struct.pack_into("<H", d, 68, value)
            elif key == "strikeColor":
                if len(d) < 74:
                    raise EditError("this document's character shapes have no strikeout color")
                struct.pack_into("<I", d, 70, colorref(value))
        struct.pack_into("<I", d, 46, attr)

    @staticmethod
    def _set_para(d: bytearray, changes: dict) -> None:
        (attr1,) = struct.unpack_from("<I", d, 0)
        if "align" in changes:
            attr1 = attr1 & ~(7 << 2) | ALIGNS.index(changes["align"]) << 2
        if "heading" in changes:
            h = changes["heading"]
            kind = HEADINGS.index(h["type"])
            attr1 = attr1 & ~(3 << 23) & ~(7 << 25) | kind << 23 | min(h["level"], 6) << 25
            struct.pack_into("<H", d, 30, h["id"] if kind in (2, 3) else 0)
            if len(d) >= 58:
                struct.pack_into("<I", d, 54, h["level"])
        for key, bit_no in (("widowOrphan", 16), ("keepWithNext", 17), ("keepLines", 18), ("pageBreakBefore", 19),
                            ("snapToGrid", 8)):
            if key in changes:
                attr1 = attr1 & ~(1 << bit_no) | (1 << bit_no if changes[key] else 0)
        if "breakLatin" in changes:
            attr1 = attr1 & ~(3 << 5) | BREAK_LATIN.index(changes["breakLatin"]) << 5
        if "breakNonLatin" in changes:
            attr1 = attr1 & ~(1 << 7) | (1 << 7 if changes["breakNonLatin"] == "KEEP_WORD" else 0)
        if "condense" in changes:
            attr1 = attr1 & ~(0x7F << 9) | changes["condense"] << 9
        if "vAlign" in changes:
            attr1 = attr1 & ~(3 << 20) | V_ALIGN_PARA.index(changes["vAlign"]) << 20
        if "lineWrap" in changes:
            if len(d) < 46:
                raise EditError("this document's paragraph shapes have no second attribute field")
            (a2,) = struct.unpack_from("<I", d, 42)
            struct.pack_into("<I", d, 42, a2 & ~3 | LINE_WRAPS.index(changes["lineWrap"]))
        if "tabDef" in changes:
            struct.pack_into("<H", d, 28, changes["tabDef"])
        if "borderFill" in changes:
            struct.pack_into("<H", d, 32, changes["borderFill"])
        if "borderOffset" in changes:
            if len(d) < 42:
                raise EditError("this document's paragraph shapes have no border offsets")
            struct.pack_into("<4h", d, 34, *changes["borderOffset"])
        if "borderConnect" in changes:
            attr1 = attr1 & ~(1 << 28) | (1 << 28 if changes["borderConnect"] else 0)
        # margins are stored doubled
        for key, at in (("left", 4), ("right", 8), ("indent", 12), ("before", 16), ("after", 20)):
            if key in changes:
                struct.pack_into("<i", d, at, changes[key] * 2)
        if "lineType" in changes or "lineValue" in changes:
            if len(d) >= 54:
                kind = LINE_TYPES[struct.unpack_from("<I", d, 46)[0] & 0x1F] if (
                    struct.unpack_from("<I", d, 46)[0] & 0x1F) < 4 else "PERCENT"
            else:
                kind = LINE_TYPES[attr1 & 3]
            kind = changes.get("lineType", kind)
            code = LINE_TYPES.index(kind)
            stored = changes.get("lineValue")
            if stored is not None and kind != "PERCENT":
                stored *= 2
            attr1 = attr1 & ~3 | min(code, 2)  # the 한글 2007 field knows three kinds
            if stored is not None:
                struct.pack_into("<i", d, 24, stored)
            if len(d) >= 54:
                (old,) = struct.unpack_from("<I", d, 46)
                struct.pack_into("<I", d, 46, old & ~0x1F | code)
                if stored is not None:
                    struct.pack_into("<I", d, 50, stored)
        struct.pack_into("<I", d, 0, attr1)

    def _check_shape(self, cs: int) -> int:
        if not isinstance(cs, int) or not 0 <= cs < self.char_count:
            raise EditError(f"unknown character shape {cs!r}")
        return cs

    def _apply_list(self, paragraphs: list[dict], level: int, template: Node) -> list[Node]:
        if not paragraphs:
            raise EditError("a paragraph list needs at least one paragraph")
        out = []
        for k, pj in enumerate(paragraphs):
            node = self.reg.get(pj["key"]) if pj.get("key") else None
            if node is not None and not (isinstance(node, Node) and node.rec.tag == R.TAG_PARA_HEADER):
                raise EditError(f"{pj['key']} is not a paragraph")
            if node is not None and node.rec.level != level:  # moved into or out of a group, a cell, ...
                relevel(node, level)
                self._changed = True
            if node is None:
                node = Node(R.Record(R.TAG_PARA_HEADER, level, self._blank_header(template)))
                self._rebuild(node, pj, level, template)
                if pj.get("tmp"):
                    self.created[str(pj["tmp"])] = self.reg.key(node)
            elif shallow(pj) != self.baseline.get(pj["key"]):
                self._rebuild(node, pj, level, template)
            self._apply_fields(pj)
            self._apply_nested(pj, node)
            self._set_last(node, k == len(paragraphs) - 1)
            out.append(node)
        return out

    def _apply_memo(self, ctrl: Node, it: dict) -> None:
        """Write back the paragraphs of a memo field of 한글's layout (the block of its number)."""
        block = self.memo_blocks.get(M5.number_of(ctrl.rec.data) or -1)
        lists = it.get("lists") or []
        if block is None or not lists:
            return
        lst = lists[0]
        if not lst.get("key") or self.reg.get(lst["key"]) is not block.lh:
            raise EditError(f"list {lst.get('key')} is not the list of memo {it['c']}")
        outer, self._changed = self._changed, False
        try:
            new = self._apply_list(lst["paragraphs"], 1, block.paras[0] if block.paras else block.lh)
            if [id(n) for n in new] != [id(n) for n in block.paras]:
                block.paras = new
                block.lh.rec.data = struct.pack("<H", len(new)) + block.lh.rec.data[2:]
                self._changed = True
            if self._changed:
                self.memo_dirty = True
        finally:
            self._changed = outer

    def memo_number(self) -> int:
        """The next free memo number: above every number in the file."""
        if self._memo_top is None:
            top = max(self.memo_blocks, default=0)
            for roots in self.trees:
                for rec in flatten(roots):
                    if rec.tag == R.TAG_CTRL_HEADER and rec.data[:4] == M5.CTRL_ID:
                        top = max(top, M5.number_of(rec.data) or 0)
            self._memo_top = top
        self._memo_top += 1
        return self._memo_top

    def _memo_node(self, it: dict) -> Node | None:
        key = it.get("c") or self.created.get(str(it.get("tmp")))
        try:
            node = self.reg.get(key) if key else None
        except EditError:
            return None
        return node if isinstance(node, Node) and node.rec.tag == R.TAG_CTRL_HEADER else None

    def _memo_order(self, model: dict) -> list[int]:
        """Numbers of the memos (of 한글's layout) in the model in document order."""
        order: list[int] = []

        def visit(o: Any) -> None:
            if isinstance(o, dict):
                if o.get("kind") == "fieldBegin" and o.get("fieldType") == "MEMO":
                    node = self._memo_node(o)
                    n = M5.number_of(node.rec.data) if node is not None else None
                    if n is not None and n not in order:
                        order.append(n)
                    return
                for v in o.values():
                    visit(v)
            elif isinstance(o, list):
                for v in o:
                    visit(v)

        visit(model.get("sections", ()))
        return order

    def _finish_memos(self, model: dict, final: list) -> tuple[list, list[R.Record]]:
        """Decide which memo blocks the file keeps and in which order; mark the sections that must be written again.
        Returns (final, the records of the memo blocks that follow the last section's own records)."""
        if not self.memo_list and not self._memo_new:
            return final, []
        self._memo_new = False
        order = self._memo_order(model)
        original = {id(b) for b in self.memo_list}
        orphans = {id(b) for b in self.memo_list if b.number not in self._memo_present}
        used = [self.memo_blocks[n] for n in order if n in self.memo_blocks]
        used_ids = {id(b) for b in used}
        kept = [b for b in self.memo_list if id(b) in used_ids or id(b) in orphans]
        added = [b for b in used if id(b) not in original]
        deleted = any(id(b) not in used_ids and id(b) not in orphans for b in self.memo_list)
        moved = self.memo_canonical and ([b for b in kept if id(b) in used_ids]
                                        != [b for b in used if id(b) in original])
        want = used + [b for b in self.memo_list if id(b) in orphans] if added or deleted or moved else kept
        dirty = self.memo_dirty or [id(b) for b in want] != self.memo_base
        last = len(final) - 1
        if want and last >= 0 and final[last][0] != self.memo_owner:
            dirty = True
        if dirty and last >= 0:
            final = [(i, roots, changed or (k == last and bool(want)) or (i is not None and i == self.memo_owner))
                     for k, (i, roots, changed) in enumerate(final)]
        if added:
            self._ensure_memo_shape()
        self.memo_list = want
        self.memo_blocks = {b.number: b for b in want}
        self.memo_base = [id(b) for b in want]
        self.memo_owner = last if want else None
        self.memo_dirty = False
        self.memo_canonical = self.memo_canonical or bool(added or deleted or moved)
        return final, [rec for b in want for rec in b.records()]

    def _ensure_memo_shape(self) -> None:
        """DocInfo needs one MEMO_SHAPE and the ID_MAPPINGS count for it (한글 has them in every file with a memo)."""
        recs = self.file.docinfo
        if any(r.tag == R.TAG_MEMO_SHAPE for r in recs):
            return
        mapping = next((r for r in recs if r.tag == R.TAG_ID_MAPPINGS), None)
        if mapping is None:
            raise EditError("this document's DocInfo has no ID_MAPPINGS record to count the memo shape in")
        data = bytearray(mapping.data.ljust(4 * (M5.SHAPE_MAPPING + 1), b"\x00"))
        struct.pack_into("<i", data, 4 * M5.SHAPE_MAPPING, struct.unpack_from("<i", data, 4 * M5.SHAPE_MAPPING)[0] + 1)
        mapping.data = bytes(data)
        styles_at = [i for i, r in enumerate(recs) if r.tag == R.TAG_STYLE]
        if not styles_at:
            raise EditError("this document's DocInfo has no place for a memo shape")
        recs.insert(styles_at[-1] + 1, R.Record(R.TAG_MEMO_SHAPE, 1, M5.DEFAULT_SHAPE))
        self.file.mark_dirty("DocInfo")

    def _apply_fields(self, pj: dict) -> None:
        """Write back what the editor changed in the fields and bookmarks of a paragraph (app/marks.py)."""
        for it in pj["items"]:
            if "c" not in it or it.get("kind") not in ("fieldBegin", "bookmark", "indexMark"):
                continue
            if marks.hwp5_edit(self, it, self.reg.get(it["c"])):
                self._changed = True

    @staticmethod
    def _blank_header(template: Node) -> bytes:
        tail = len(template.rec.data) - 22 if template.rec.tag == R.TAG_PARA_HEADER else 2
        return struct.pack("<IIHBBHHHI", 0x80000001, 0, 0, 0, 0, 1, 0, 1, 0) + bytes(max(tail, 0))

    def _set_last(self, node: Node, last: bool) -> None:
        (nchars,) = struct.unpack_from("<I", node.rec.data)
        want = (nchars & 0x7FFFFFFF) | (0x80000000 if last else 0)
        if want != nchars:
            node.rec.data = struct.pack("<I", want) + node.rec.data[4:]
            self._changed = True

    def _apply_nested(self, pj: dict, para: Node | None = None) -> None:
        for it in pj["items"]:
            if "c" not in it:
                continue  # a new control was built (with its lists) by _rebuild
            ctrl = self.reg.get(it["c"])
            if not isinstance(ctrl, Node):
                continue
            if it.get("kind") == "fieldBegin" and it.get("fieldType") == "MEMO" and ctrl.rec.data[:4] == M5.CTRL_ID:
                self._apply_memo(ctrl, it)  # 한글's layout: the paragraphs are at the end of the last section
                continue
            if it["c"] in self.cap_base and self._apply_caption(ctrl, it) and para:
                self._reset_lines(para)
            if it.get("kind") in ("picture", "shape", "ole") and it["c"] in self.obj_base and self._apply_object(ctrl, it) and para:
                self._reset_lines(para)
            if it.get("kind") == "ole" and it["c"] in self.chart_base:
                self._apply_chart(ctrl, it)
            if it.get("kind") == "ole" and it["c"] in self.ole_base:
                self._apply_ole(ctrl, it)
            if it.get("kind") == "cold" and COLS.changed(self.cols_base.get(it["c"]), it):
                if ctrl.rec.tag != R.TAG_CTRL_HEADER or ctrl.rec.data[:4] != _cid("cold"):
                    raise EditError(f"{it['c']} is not a column definition")
                ctrl.rec.data = COLS.hwp5_data(it["cols"], ctrl.rec.data)
                self.cols_base[it["c"]] = copy.deepcopy(it["cols"])
                self._changed = True
            if it.get("kind") == "equation" and it["c"] in self.eq_base and self._apply_equation(ctrl, it) and para:
                self._reset_lines(para)
            if it.get("kind") in ("dutmal", "compose") and it["c"] in self.eq_base and self._apply_textobj(ctrl, it) and para:
                self._reset_lines(para)
            if it.get("kind") == "form" and it["c"] in self.form_base and self._apply_form(ctrl, it) and para:
                self._reset_lines(para)
            if it.get("kind") == "table" and table_struct(it) != self.table_base.get(it["c"], table_struct(it)):
                self._apply_table(ctrl, it)
            tid = table_id(it) if it.get("kind") == "table" else None
            if tid is not None and ctrl.rec.tag == R.TAG_CTRL_HEADER and len(ctrl.rec.data) >= 40 \
                    and struct.unpack_from("<I", ctrl.rec.data, 36)[0] != tid:
                ctrl.rec.data = ctrl.rec.data[:36] + struct.pack("<I", tid) + ctrl.rec.data[40:]
                self._changed = True
            if it.get("kind") == "table" and it["c"] in self.tprop_base:
                ch = T2.props_changes(self.tprop_base[it["c"]], it)
                if ch:
                    T2.hwp5_apply_props(ctrl, ch)
                    self.tprop_base[it["c"]] = T2.props_snapshot(it)
                    self._changed = True
            parents = None  # (built on the first list) node -> its parent below this control: a table has thousands of lists
            owners: dict[int, tuple[dict, dict]] = {}  # owner -> (its list groups by header, child positions)
            for lst in it.get("lists", ()):
                if lst.pop("_built", False):
                    continue  # a caption made just now, its paragraphs are done
                lh = self.reg.get(lst["key"])
                if parents is None:
                    parents = _parent_map(ctrl)
                owner = parents.get(id(lh))  # the control, or a drawing object inside it
                info = None
                if owner is not None:
                    info = owners.get(id(owner))
                    if info is None:
                        info = owners[id(owner)] = ({id(g[0]): g for g in self._list_groups(owner)},
                                                    {id(c): i for i, c in enumerate(owner.children)})
                group = info[0].get(id(lh)) if info else None
                if group is None:
                    raise EditError(f"list {lst['key']} is not in control {it['c']}")
                _, old = group
                start = info[1][id(lh)] + 1
                new = self._apply_list(lst["paragraphs"], lh.rec.level, old[0] if old else lh)
                if [id(n) for n in new] != [id(n) for n in old]:
                    owner.children[start: start + len(old)] = new
                    lh.rec.data = struct.pack("<H", len(new)) + lh.rec.data[2:]
                    self._changed = True
                    owners.pop(id(owner), None)  # its children moved: look again

    @staticmethod
    def _caption_bit(ctrl: Node, on: bool) -> None:
        """Bit 29 of the object's common attribute is set exactly when it has a caption [관찰: hwplib samples]."""
        d = ctrl.rec.data
        if len(d) < 8:
            return
        (attr,) = struct.unpack_from("<I", d, 4)
        attr = attr | (1 << 29) if on else attr & ~(1 << 29)
        ctrl.rec.data = d[:4] + struct.pack("<I", attr) + d[8:]

    def _apply_caption(self, ctrl: Node, it: dict) -> bool:
        """Add, remove or change the caption of a known picture, shape or table (side, width, gap)."""
        now = OBJ.check_caption(it)
        base = self.cap_base[it["c"]]
        own = next((i for i, c in enumerate(ctrl.children)
                    if c.rec.tag in (R.TAG_TABLE, R.TAG_SHAPE_COMPONENT, R.TAG_EQEDIT)), len(ctrl.children))
        old = next(((lh, ps) for lh, ps in self._list_groups(ctrl) if ctrl.children.index(lh) < own), None)
        if now is None:
            if old is None:
                return False
            lh, ps = old
            at = ctrl.children.index(lh)
            del ctrl.children[at: at + 1 + len(ps)]
            self._caption_bit(ctrl, False)
            self.cap_base[it["c"]] = None
            self._changed = True
            return True
        lst = now["list"]
        sig = OBJ.caption_sig(it)
        if old is None or not lst.get("key"):
            if old is not None:
                at = ctrl.children.index(old[0])
                del ctrl.children[at: at + 1 + len(old[1])]
                own -= 1 + len(old[1])
            lh = Node(R.Record(R.TAG_LIST_HEADER, ctrl.rec.level + 1,
                               OBJ.hwp5_caption_header(1, now, it.get("width") or 0)))
            paras = self._apply_list(lst["paragraphs"], lh.rec.level, lh)
            lh.rec.data = struct.pack("<H", len(paras)) + lh.rec.data[2:]
            ctrl.children[own:own] = [lh] + paras
            lst["key"] = self.reg.key(lh)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            lst["_built"] = True
            self._caption_bit(ctrl, True)
            self.cap_base[it["c"]] = sig
            self._changed = True
            return True
        if sig == base:
            return False
        lh = old[0]
        d = bytearray(lh.rec.data)
        (attr,) = struct.unpack_from("<I", d, 8)
        struct.pack_into("<IIH", d, 8, (attr & ~3) | OBJ.CAPTION_SIDES.index(now["side"]), now["width"], now["gap"])
        if now["side"] in ("LEFT", "RIGHT"):
            struct.pack_into("<I", d, 18, now["width"])
        lh.rec.data = bytes(d)
        self.cap_base[it["c"]] = sig
        self._changed = True
        return True

    # -- tables --

    @staticmethod
    def _cell_header(cell: dict, table: dict, old: bytes | None) -> bytes:
        """LIST_HEADER data of a table cell (changed fields set in a copy of ``old``)."""
        margin = cell.get("margin")
        prop_bits = ["TOP", "CENTER", "BOTTOM"].index(cell.get("vAlign", "TOP")) << 5
        prop_bits |= (1 << 16 if margin else 0) | (1 << 18 if cell.get("header") else 0)
        prop_bits |= 1 << 17 if cell.get("protect") else 0
        prop_bits |= text_direction(text_dir(cell))
        mask = 7 | 3 << 5 | 1 << 16 | 1 << 17 | 1 << 18
        if cell.get("oneLine"):
            prop_bits |= 1 << 3  # 줄바꿈 1: 자간을 조종하여 한 줄을 유지 [스펙]
        if old is None or (struct.unpack_from("<I", old, 4)[0] >> 3 & 3) in (0, 1):
            mask |= 3 << 3
        if old is None or len(old) < 38:
            fallback = margin or table.get("inMargin") or [510, 510, 141, 141]
            data = bytearray(struct.pack("<hHI", len(cell.get("paragraphs", ())), 0, prop_bits))
            data += struct.pack("<4H", cell["col"], cell["row"], cell["colSpan"], cell["rowSpan"])
            data += struct.pack("<II", cell["width"], cell["height"]) + struct.pack("<4H", *fallback)
            data += struct.pack("<HI", cell["borderFill"], cell["width"])
            return bytes(data) + SectionWriter.list_name(cell.get("name") or "") + bytes(8)
        data = bytearray(old)
        (prop,) = struct.unpack_from("<I", data, 4)
        struct.pack_into("<I", data, 4, prop & ~mask | prop_bits)
        old_width = struct.unpack_from("<I", data, 16)[0]
        struct.pack_into("<4H", data, 8, cell["col"], cell["row"], cell["colSpan"], cell["rowSpan"])
        struct.pack_into("<II", data, 16, cell["width"], cell["height"])
        if margin:
            struct.pack_into("<4H", data, 24, *margin)
        struct.pack_into("<H", data, 32, cell["borderFill"])
        if struct.unpack_from("<I", data, 34)[0] == old_width:
            struct.pack_into("<I", data, 34, cell["width"])
        name, was = cell.get("name"), HBODY.Section.list_name(old, 38)
        if name is not None and name != was:
            field, rest = SectionWriter.list_name(was), bytes(data[38:]) or bytes(9)
            if not rest.startswith(field):  # a parameter set with more than the name
                raise EditError("this cell's field name cannot be changed")
            data[38:] = SectionWriter.list_name(name) + rest[len(field):]
        return bytes(data)

    @staticmethod
    def _table_data(it: dict, old: bytes | None, zones: list[tuple] | None = None) -> bytes:
        """TABLE record data: the old one with the structure fields replaced, or a new one. ``zones`` (r0, c0, r1, c1,
        borderFill) replace the cell zones; None keeps the old record's."""
        cells = table_cells(it)
        area = None if zones is None else struct.pack("<H", len(zones)) + b"".join(struct.pack("<5H", *z) for z in zones)
        counts = b"".join(struct.pack("<H", sum(1 for c in cells if c["row"] == r)) for r in range(it["rows"]))
        repeat = 1 << 2 if it.get("repeatHeader") else 0
        if old is None:
            attr = {"NONE": 0, "TABLE": 1, "CELL": 2}.get(it.get("pageBreak", "CELL"), 2) | repeat
            head = struct.pack("<IHHH4H", attr, it["rows"], it["cols"], int(it.get("cellSpacing") or 0),
                               *(it.get("inMargin") or [510, 510, 141, 141]))
            return head + counts + struct.pack("<H", it["borderFill"]) + (area or b"\0\0")
        (attr,) = struct.unpack_from("<I", old)
        old_rows = struct.unpack_from("<H", old, 4)[0]
        pos = 18 + 2 * old_rows
        rest = old[pos + 2:]  # the zone count, the zones and whatever a later version puts after them
        if area is not None and len(rest) >= 2:
            rest = area + rest[2 + 10 * struct.unpack_from("<H", rest)[0]:]
        elif area is not None and zones:
            rest = area
        return (struct.pack("<IHH", attr & ~4 | repeat, it["rows"], it["cols"]) + old[8:18] + counts
                + struct.pack("<H", it["borderFill"]) + rest)

    def _check_border(self, ref: object) -> int:
        if not isinstance(ref, int) or not 1 <= ref <= self.border_count:
            raise EditError(f"unknown border fill {ref!r}")
        return ref

    def _has_border(self, ref: int) -> bool:
        return 1 <= ref <= self.border_count

    def _check_table_borders(self, it: dict) -> None:
        self._check_border(it["borderFill"])
        for cell in table_cells(it):
            self._check_border(cell["borderFill"])

    @staticmethod
    def _reset_lines(para: Node) -> None:
        """Cached line layout is for the old cell width: keep one segment so 한글 lays the text out again."""
        seg = para.child(R.TAG_PARA_LINE_SEG)
        if seg is None or len(seg.rec.data) < 36:
            return
        seg.rec.data = struct.pack("<i", 0) + seg.rec.data[4:36]
        d = bytearray(para.rec.data)
        struct.pack_into("<H", d, 16, 1)
        para.rec.data = bytes(d)

    def _apply_table(self, ctrl: Node, it: dict) -> None:
        """A known table whose rows, columns or cells changed."""
        table = ctrl.child(R.TAG_TABLE)
        if table is None:
            raise EditError(f"{it['c']} is not a table")
        check_table(it)
        self._check_table_borders(it)
        index = ctrl.children.index(table)
        prefix, rest = ctrl.children[: index + 1], ctrl.children[index + 1:]
        in_rest = {id(c) for c in rest}
        groups = {id(lh): paras for lh, paras in self._list_groups(ctrl) if id(lh) in in_rest}
        grouped = set(groups) | {id(p) for paras in groups.values() for p in paras}
        old = set()
        for lh in (c for c in rest if id(c) in groups):
            col, row, col_span, row_span = struct.unpack_from("<4H", lh.rec.data, 8)
            old.add((self.reg.peek(lh), row, col, row_span, col_span))
        children = list(prefix)
        new: set[int] = set()
        kept: set[int] = set()
        for lst in sorted(table_cells(it), key=lambda c: (c["row"], c["col"])):
            if lst.get("key"):
                lh = self.reg.get(lst["key"])
                paras = groups.get(id(lh))
                if paras is None:  # deleted by an earlier save, and undone in the editor
                    home, blank = self.dropped_cells.get(lst["key"], (None, None))
                    if home is not ctrl:
                        raise EditError(f"list {lst['key']} is not a cell of {it['c']}")
                    paras = [copy.deepcopy(blank)]  # a stand-in: the paragraphs are written from the model next
                    self._set_last(paras[0], True)
                width, height = struct.unpack_from("<II", lh.rec.data, 16)
                direction = struct.unpack_from("<I", lh.rec.data, 4)[0] & 7
                lh.rec.data = self._cell_header(lst, it, lh.rec.data)
                # (the height is the length of the lines of a vertical cell)
                if (width != lst["width"] or direction != text_direction(text_dir(lst))
                        or direction and height != lst["height"]):
                    for para in paras:
                        self._reset_lines(para)
            else:
                lh = Node(R.Record(R.TAG_LIST_HEADER, ctrl.rec.level + 1, self._cell_header(lst, it, None)))
                paras = []
                new.add(id(lst))
                lst["key"] = self.reg.key(lh)
                if lst.get("tmp"):
                    self.created[str(lst["tmp"])] = lst["key"]
            kept.add(id(lh))
            children += [lh] + paras
        for lh in (c for c in rest if id(c) in groups and id(c) not in kept):
            if groups[id(lh)]:
                self.dropped_cells[self.reg.key(lh)] = (ctrl, groups[id(lh)][0])
        ctrl.children = children + [c for c in rest if id(c) not in grouped]
        zones = None  # an unchanged layout keeps its zones
        if old != {(c["key"], *CZ.layout(c)) for c in table_cells(it)}:
            zones = CZ.zones_of(table_cells(it), new, self._has_border)
        table.rec.data = self._table_data(it, table.rec.data, zones)
        if len(ctrl.rec.data) >= 24:
            ctrl.rec.data = ctrl.rec.data[:16] + struct.pack("<II", it["width"], it["height"]) + ctrl.rec.data[24:]
        self._changed = True

    def _build_control(self, it: dict, level: int, depth: int = 0) -> tuple[bytes, Node]:
        """The 8 WCHARs and the record tree (at ``level``) for a control made in the editor (see common.py)."""
        if it.get("kind") == "table":
            return self._build_table(it, level)
        if it.get("origin") is not None and it.get("kind") in ("picture", "shape"):
            return self._build_ungrouped(it, level, depth)
        if it.get("kind") == "picture":
            return self._build_picture(it, level)
        if it.get("kind") == "shape":
            return self._build_shape(it, level, depth)
        if it.get("kind") == "equation":
            return self._build_equation(it, level)
        if it.get("kind") == "form":
            return self._build_form(it, level)
        if it.get("kind") == "ole":
            if it.get("video") is not None:
                return self._build_video(it, level)
            if it.get("chart") is None and "src" in it:
                return self._build_object(it, level)
            return self._build_chart(it, level)
        if it.get("kind") in ("dutmal", "compose"):
            return self._build_textobj(it, level)
        if it.get("kind") in FURNITURE_KINDS:
            return build_hwp5(self, it, level)
        if it.get("kind") in secs.SECTION_KINDS:
            return secs.hwp5_build(self, it, level)
        if it.get("kind") in marks.MARK_KINDS:
            return marks.build_hwp5(self, it, level)
        if it.get("kind") == "marker":
            raw = HTRACK.encode_mark(it["name"], it["tc"], it["id"], bool(it.get("paraend")))
            key = self.reg.key(_Inline(raw, struct.unpack_from("<H", raw)[0]))
            self.raw[key] = raw
            self.created[str(it["tmp"])] = key
            return raw, None
        raise EditError(f"cannot create a {it.get('kind')!r} control yet")

    # -- pictures --

    def _add_binary(self, up) -> int:
        """Store an uploaded image as a BinData item (stream, BIN_DATA record, ID_MAPPINGS count); its storage id, which
        is what pictures refer to: the id field of the BIN_DATA record, not its position in the list (they differ when
        a file's ids are not 1, 2, 3 ... in record order)."""
        if up.id in self.upload_bins:
            return self.upload_bins[up.id]
        recs = self.file.docinfo
        where = [i for i, r in enumerate(recs) if r.tag == R.TAG_BIN_DATA]
        used = {struct.unpack_from("<H", recs[i].data, 2)[0] for i in where
                if len(recs[i].data) >= 4 and struct.unpack_from("<H", recs[i].data)[0] & 0xF != 0}
        index = len(where) + 1
        storage = index
        while storage in used:
            storage += 1
        if storage > 0xFFFF:
            raise EditError("too many embedded images")
        # a stream no BIN_DATA record refers to (left behind in some files) is replaced
        for ext in ("png", "jpg", "gif", "bmp"):
            if f"BinData/BIN{storage:04X}.{ext}" in self.file.cfb:
                self.file.cfb.delete(f"BinData/BIN{storage:04X}.{ext}")
        mapping = next((i for i, r in enumerate(recs) if r.tag == R.TAG_ID_MAPPINGS), None)
        if mapping is None:
            raise EditError("this document has no ID_MAPPINGS record")
        # EMBEDDING (type 1), default compression (follows the file), storage id, extension; as the writer does.
        rec = R.Record(R.TAG_BIN_DATA, 1, struct.pack("<HH", 0x0001, storage) + _wstr_out(up.format))
        recs.insert(where[-1] + 1 if where else mapping + 1, rec)
        self._bump_mapping(0)
        data = R.compress(up.data) if self.file.header.compressed else up.data
        self.file.cfb.write(f"BinData/BIN{storage:04X}.{up.format}", data)
        self.file.mark_dirty("DocInfo")
        self.upload_bins[up.id] = storage
        return storage

    def _add_video_file(self, up) -> int:
        """Store an uploaded video as a BinData item (EMBEDDING, not compressed: bits 4-5 = 2); its storage id."""
        if up.id in self.upload_bins:
            return self.upload_bins[up.id]
        recs = self.file.docinfo
        where = [i for i, r in enumerate(recs) if r.tag == R.TAG_BIN_DATA]
        used = {struct.unpack_from("<H", recs[i].data, 2)[0] for i in where
                if len(recs[i].data) >= 4 and struct.unpack_from("<H", recs[i].data)[0] & 0xF != 0}
        storage = len(where) + 1
        names = [n.lower() for n in self.file.cfb.streams()]
        while storage in used or any(n.startswith(f"bindata/bin{storage:04x}.") for n in names):
            storage += 1
        if storage > 0xFFFF:
            raise EditError("too many embedded files")
        mapping = next((i for i, r in enumerate(recs) if r.tag == R.TAG_ID_MAPPINGS), None)
        if mapping is None:
            raise EditError("this document has no ID_MAPPINGS record")
        rec = R.Record(R.TAG_BIN_DATA, 1, struct.pack("<HH", 0x0021, storage) + _wstr_out(up.format))
        recs.insert(where[-1] + 1 if where else mapping + 1, rec)
        self._bump_mapping(0)
        self.file.cfb.write(f"BinData/BIN{storage:04X}.{up.format}", up.data)
        self.file.mark_dirty("DocInfo")
        self.upload_bins[up.id] = storage
        return storage

    def _build_video(self, it: dict, level: int) -> tuple[bytes, Node]:
        """A new video: BinData items for the file and the poster, and the gso records of a video object (spec 4.3.9.8).
        FileHeader bit 16 (video control included) is set."""
        spec, up, poster, width, height = VID.check_new(it, self.uploads)
        if poster is None:
            poster = self.uploads.add(VID.default_poster())
        file_id = self._add_video_file(up) if up is not None else 0
        poster_id = self._add_binary(poster)
        HPN = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
        el = ET.Element(HPN + "video", {"id": str(1_000_000_001 + secrets.randbelow(1_000_000_000)),
                                        "zOrder": str(1000 + len(self.created)), "numberingType": "PICTURE",
                                        "textWrap": "TOP_AND_BOTTOM", "textFlow": "BOTH_SIDES", "lock": "0",
                                        "videotype": "Local" if spec["type"] == "local" else "Web", "tag": spec["tag"]})
        for tag in ("orgSz", "curSz"):
            ET.SubElement(el, HPN + tag, {"width": str(width), "height": str(height)})
        ET.SubElement(el, HPN + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                       "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(el, HPN + "pos", {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
                                        "vertRelTo": "PARA", "horzRelTo": "COLUMN", "vertAlign": "TOP",
                                        "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(el, HPN + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        sw = SectionWriter(None, {})
        records = [R.Record(R.TAG_CTRL_HEADER, 0, sw.object_common(el, _cid("gso "), 1))]
        records += [R.Record(r.tag, r.level + 1, r.data) for r in sw.video_component(el, True, file_id, poster_id)]
        ctrl = build_tree([R.Record(r.tag, level + r.level, r.data) for r in records])[0]
        raw = _ctrl_chars(11, _cid("gso "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        header = self.file.header
        if not header.flags & R.FLAG_VIDEO:
            header.flags |= R.FLAG_VIDEO
            self.file.cfb.write("FileHeader", header.to_bytes())
        self._apply_object(ctrl, {**it, "c": key})  # every placement field the editor sent is written, like a picture's
        self.obj_base[key] = OBJ.snapshot(it)
        return raw, ctrl

    def _build_picture(self, it: dict, level: int) -> tuple[bytes, Node]:
        up, width, height = check_new_picture(it, self.uploads)
        turned = OBJ.is_turned(it)
        if turned:
            width, height = OBJ.unturned_size(it)
        index = self._add_binary(up)
        native_w, native_h = up.native
        # The same element 한글 gets from HWPX; the writer turns it into the gso records (see hwp5/writer.py).
        ctx = WriteContext()
        ctx._next_id = 1_000_000_001 + secrets.randbelow(1_000_000_000)  # instance id: only has to be unlikely to clash
        ctx._next_z = 1000 + len(self.created)
        pic = _to_et(PictureNode("image", width, height, native_w, native_h).to_element(ctx))
        records = SectionWriter(None, {"image": index}).picture(pic)
        ctrl = build_tree([R.Record(r.tag, level + r.level, r.data) for r in records])[0]
        raw = _ctrl_chars(11, _cid("gso "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        if turned:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            ctrl.rec.data, comp.rec.data = OBJ.hwp5_rot_apply(ctrl.rec.data, comp.rec.data, OBJ.check_rot(it))
        if not it["inline"]:
            self._apply_object(ctrl, {**it, "c": key})
        if OBJ.new_crop(it):
            pic = ctrl.child(R.TAG_SHAPE_COMPONENT).child(R.TAG_SHAPE_COMPONENT_PICTURE)
            pic.rec.data = OBJ.hwp5_crop_apply(pic.rec.data, OBJ.new_crop(it))
        if OBJ.new_z(it) is not None:
            ctrl.rec.data = OBJ.hwp5_apply_z(ctrl.rec.data, OBJ.new_z(it))
        self._apply_object(ctrl, {**it, "c": key})  # adjustments and effects of the new picture (nothing else differs)
        self._new_caption(ctrl, it, key)
        return raw, ctrl

    def _build_equation(self, it: dict, level: int) -> tuple[bytes, Node]:
        """A new inline equation: the eqed CTRL_HEADER and EQEDIT record as the writer makes them from HWPX."""
        eq, width, height = EQ.check_new(it)
        el = EQ.hwpx_build(eq, width, height, 1000 + len(self.created))
        records = SectionWriter(None, {}).equation(el)
        ctrl = build_tree([R.Record(r.tag, level + r.level, r.data) for r in records])[0]
        raw = _ctrl_chars(11, _cid("eqed"))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.eq_base[key] = EQ.snapshot({**it, "eq": eq})
        return raw, ctrl

    def _apply_equation(self, ctrl: Node, it: dict) -> bool:
        """A known equation: EQEDIT record and the box in the CTRL_HEADER, only when the editor changed them."""
        if not isinstance(ctrl, Node) or ctrl.rec.tag != R.TAG_CTRL_HEADER or _ctrl_id(ctrl.rec.data) != "eqed":
            raise EditError(f"{it['c']} is not an equation")
        ch = EQ.changes(self.eq_base[it["c"]], it)
        if ch is None:
            return False
        eq, width, height = ch
        rec = ctrl.child(R.TAG_EQEDIT)
        if rec is None or len(ctrl.rec.data) < 24:
            raise EditError(f"{it['c']} has no equation record")
        rec.rec.data = EQ.eqedit_data(eq, rec.rec.data)
        if (width, height) != struct.unpack_from("<II", ctrl.rec.data, 16):
            ctrl.rec.data = ctrl.rec.data[:16] + struct.pack("<II", width, height) + ctrl.rec.data[24:]
        self.eq_base[it["c"]] = EQ.snapshot({**it, "eq": eq})
        self._changed = True
        return True

    def _build_textobj(self, it: dict, level: int) -> tuple[bytes, Node]:
        """A new 덧말 or 글자 겹치기: a CTRL_HEADER only (spec tables 150, 151)."""
        kind = it["kind"]
        fields = TX.check_new(it)
        if kind == "compose":
            self._check_compose_shapes(fields)
        cid = _cid("tdut" if kind == "dutmal" else "tcps")
        data = (TX.dutmal_data if kind == "dutmal" else TX.compose_data)(fields)
        ctrl = Node(R.Record(R.TAG_CTRL_HEADER, level, data))
        raw = _ctrl_chars(23, cid)
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.eq_base[key] = TX.snapshot({**it, kind: fields})
        return raw, ctrl

    def _check_compose_shapes(self, c: dict) -> None:
        count = len(DocInfo(self.file.docinfo).by_tag.get(R.TAG_CHAR_SHAPE, []))
        for v in c["prs"]:
            if v != TX.NONE_ID and v >= count:
                raise EditError(f"unknown character shape {v!r}")

    def _apply_textobj(self, ctrl: Node, it: dict) -> bool:
        """A known 덧말 / 글자 겹치기: rewritten only when the editor changed a field."""
        want = b"tudt" if it["kind"] == "dutmal" else b"spct"
        if not isinstance(ctrl, Node) or ctrl.rec.tag != R.TAG_CTRL_HEADER or ctrl.rec.data[:4] != want:
            raise EditError(f"{it['c']} is not a {it['kind']}")
        fields = TX.changes(self.eq_base[it["c"]], it)
        if fields is None:
            return False
        if it["kind"] == "compose":
            self._check_compose_shapes(fields)
        ctrl.rec.data = (TX.dutmal_data if it["kind"] == "dutmal" else TX.compose_data)(fields, ctrl.rec.data)
        self.eq_base[it["c"]] = TX.snapshot({**it, it["kind"]: fields})
        self._changed = True
        return True

    def _build_form(self, it: dict, level: int) -> tuple[bytes, Node]:
        """A new inline form object: the form CTRL_HEADER and FORM_OBJECT record as the writer makes them from HWPX."""
        f, width, height = FORMS.new_form(it, len(self.form_base) + len(self.created) + 1)
        if f.kind == "scrollBar":
            raise EditError("스크롤 막대는 HWP 5.0 파일에 넣을 수 없습니다(레코드 구조가 공개되어 있지 않고 한글이 열지 못합니다). "
                            "HWPX로 저장한 문서에서 사용하세요.")
        el = FORMS.hwpx_element(f, width, height, 1000 + len(self.created))
        records = SectionWriter(None, {}).form(el)
        ctrl = build_tree([R.Record(r.tag, level + r.level, r.data) for r in records])[0]
        raw = _ctrl_chars(11, _cid("form"))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.form_base[key] = FORMS.snapshot({**it, **FORMS.export(f)})
        return raw, ctrl

    def _apply_form(self, ctrl: Node, it: dict) -> bool:
        """A known form object: the FORM_OBJECT property string and the box, only when the editor changed them."""
        if not isinstance(ctrl, Node) or ctrl.rec.tag != R.TAG_CTRL_HEADER or _ctrl_id(ctrl.rec.data) != "form":
            raise EditError(f"{it['c']} is not a form object")
        rec = ctrl.child(FO.TAG_FORM_OBJECT)
        if rec is None or len(ctrl.rec.data) < 24:
            raise EditError(f"{it['c']} has no form object record")
        record, form = FO.read(rec.rec.data)
        ch = FORMS.changes(self.form_base[it["c"]], it, form.kind)
        if ch is None:
            return False
        fields, width, height = ch
        FORMS.apply_fields(form, fields)
        props = record.props
        FO.props_from_form(form, props)
        record.text = FO.serialize_props(props)
        rec.rec.data = FO.build_record(record)
        if (width, height) != struct.unpack_from("<II", ctrl.rec.data, 16):
            ctrl.rec.data = ctrl.rec.data[:16] + struct.pack("<II", width, height) + ctrl.rec.data[24:]
        self.form_base[it["c"]] = FORMS.snapshot(it)
        self._changed = True
        return True

    # -- grouping (grouping.py) --

    def _source_ctrl(self, desc: dict, lists: list[dict], depth: int) -> Node:
        """A copy of the control of a source object, with the editor's pending changes; its text is applied later."""
        GRP.check_source(desc, depth)
        if desc.get("c"):
            ctrl = self.reg.get(desc["c"])
            if not (isinstance(ctrl, Node) and ctrl.rec.tag == R.TAG_CTRL_HEADER and _ctrl_id(ctrl.rec.data) == "gso "):
                raise EditError(f"{desc['c']} is not a picture or a shape")
            if desc["c"] in self.obj_base:
                self._apply_object(ctrl, desc)
        else:
            tmp = str(desc["tmp"])
            _raw, ctrl = self._build_control({**desc, "lists": GRP.placeholder_lists(lists)}, 1, depth + 1)
            self.created.pop(tmp, None)
        comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
        if comp is None or comp.rec.data[:4] not in GRP.COMP_IDS:
            raise EditError("this kind of object cannot be grouped")
        if ctrl.child(R.TAG_LIST_HEADER) is not None:
            raise EditError("an object with a caption cannot be grouped or ungrouped")
        return copy.deepcopy(ctrl)

    def _text_groups(self, comp: Node) -> list[tuple[Node, Node]]:
        """(component, LIST_HEADER) of every text box in an object, in the order of the model's lists."""
        out = [g for c in GRP.comp_kids(comp, R.TAG_SHAPE_COMPONENT) for g in self._text_groups(c)]
        return out + [(comp, lh) for lh, _ in self._list_groups(comp)[:1]]

    def _apply_lists(self, comp: Node, lists: list[dict]) -> None:
        found = self._text_groups(comp)
        if len(found) != len(lists):
            raise EditError("the text boxes of a grouped object do not match its text")
        for (owner, lh), lst in zip(found, lists):
            old = self._list_groups(owner)[0][1]
            start = next(i for i, c in enumerate(owner.children) if c is lh) + 1
            lst["key"] = self.reg.key(lh)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            new = self._apply_list(lst["paragraphs"], lh.rec.level, old[0] if old else lh)
            owner.children[start: start + len(old)] = new
            lh.rec.data = struct.pack("<H", len(new)) + lh.rec.data[2:]

    def _group_control(self, it: dict, spec: dict, el: ET.Element, level: int, depth: int) -> Node:
        """A group that holds objects taken as they are: our group component around copies of their components."""
        writer = SectionWriter(None, {})
        ctrl = Node(R.Record(R.TAG_CTRL_HEADER, level, writer.object_common(el, _cid("gso "), 1)))
        sources, used, parts = it.get("sources") or [], set(), []
        children = iter(spec["children"])
        for node in el:
            if node.tag == HP_TAG + "taken":
                child = next(c for c in children if "from" in c)
                if child["from"] >= len(sources) or child["from"] in used:
                    raise EditError("bad source of a grouped object")
                used.add(child["from"])
                lists = GRP.child_lists(it, child)
                part = self._source_ctrl(sources[child["from"]], lists, depth + 1).child(R.TAG_SHAPE_COMPONENT)
                part.children = [c for c in part.children if c.rec.tag != R.TAG_CTRL_DATA]
                relevel(part, level + 2)
                self._apply_lists(part, lists)
                GRP.comp_to_child(part, R.TAG_SHAPE_COMPONENT, child["at"])
                parts.append(part)
            elif node.tag.split("}")[-1] in GRP.TAGS:
                part = build_tree(writer.shape_records(node, False))[0]
                relevel(part, level + 2)
                parts.append(part)
        data = writer.shape_component(el, _cid("$con"), True) + struct.pack("<H", len(parts))
        data += b"".join(p.rec.data[:4] for p in parts) + bytes(4)
        comp = Node(R.Record(R.TAG_SHAPE_COMPONENT, level + 1, data))
        comp.children = parts
        ctrl.children.append(comp)
        return ctrl

    def _build_ungrouped(self, it: dict, level: int, depth: int) -> tuple[bytes, Node]:
        """An object taken out of a group: a gso control around a copy of the child's component."""
        group, path, base = GRP.origin_of(it)
        whole = self._source_ctrl(group, group.get("lists") or [], depth + 1).child(R.TAG_SHAPE_COMPONENT)
        node, m = GRP.walk(whole, lambda n: GRP.Component(n.rec.data).matrix(),
                           lambda n: GRP.comp_kids(n, R.TAG_SHAPE_COMPONENT), path)
        comp = copy.deepcopy(node)
        relevel(comp, level + 1)
        p = GRP.comp_to_top(comp, R.TAG_SHAPE_COMPONENT, m)
        pos = base.get("pos") or {}
        z = base.get("zOrder")
        attrs = {"id": str(base.get("oid") or 1_000_000_001 + secrets.randbelow(1_000_000_000)),
                 "zOrder": str(z if isinstance(z, int) and 0 <= z <= 0x7FFFFFFF else 1000 + len(self.created)),
                 "textWrap": pos.get("textWrap", "IN_FRONT_OF_TEXT"), "textFlow": pos.get("textFlow", "BOTH_SIDES")}
        shell = ET.Element(HP_TAG + "rect", attrs)
        ET.SubElement(shell, HP_TAG + "sz", {"width": str(p["box"][0]), "height": str(p["box"][1])})
        ET.SubElement(shell, HP_TAG + "pos", {k: ("1" if v is True else "0" if v is False else str(v))
                                              for k, v in pos.items()})
        ET.SubElement(shell, HP_TAG + "outMargin", dict(zip(("left", "right", "top", "bottom"),
                                                           map(str, base.get("outMargin", [0, 0, 0, 0])))))
        ctrl = Node(R.Record(R.TAG_CTRL_HEADER, level, SectionWriter(None, {}).object_common(shell, _cid("gso "), 1)))
        if comp.rec.data[:4] == _cid("$rec"):
            comp.children.insert(0, Node(R.Record(R.TAG_CTRL_DATA, level + 2, b"\x00" * 6)))
        ctrl.children.append(comp)
        self._apply_lists(comp, [lst for lst in it.get("lists") or [] if not lst.get("caption")])
        raw = _ctrl_chars(11, _cid("gso "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (base["width"], base["height"])
        self.obj_base[key] = OBJ.snapshot(base)
        self._apply_object(ctrl, {**it, "c": key})  # what was changed since it was taken out
        self._new_caption(ctrl, it, key)
        return raw, ctrl

    def _build_shape(self, it: dict, level: int, depth: int = 0) -> tuple[bytes, Node]:
        """A new line, rectangle, ellipse or text box: gso CTRL_HEADER, SHAPE_COMPONENT (+ text list) and the
        geometry record, as 한글 stores them [관찰: basic_글상자.hwp, basic_선-사각형-타원.hwp]."""
        spec = OBJ.check_new_shape(it)
        ctx = WriteContext()
        ctx._next_id = 1_000_000_001 + secrets.randbelow(1_000_000_000)
        ctx._next_z = 1000 + len(self.created)
        el = _to_et(OBJ.hwpx_element(spec, ctx))
        writer = SectionWriter(None, {})
        if spec["type"] == "container" and any("from" in c for c in spec["children"]):
            ctrl = self._group_control(it, spec, el, level, depth)
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
        elif spec["type"] in S3.NEW_TYPES:
            # arcs, curves, connect lines, text art and groups: the records the HWPX -> HWP writer makes
            ctrl = build_tree(writer.drawing_object(el))[0]
            relevel(ctrl, level)
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
        else:
            ctrl = Node(R.Record(R.TAG_CTRL_HEADER, level, writer.object_common(el, _cid("gso "), 1)))
            comp_id = _cid({"rect": "$rec", "ellipse": "$ell", "line": "$lin", "polygon": "$pol"}[spec["type"]])
            comp = Node(R.Record(R.TAG_SHAPE_COMPONENT, level + 1,
                                 writer.shape_component(el, comp_id, text=bool(spec["text"])) + OBJ.hwp5_shape_tail(spec)))
            ctrl.children.append(comp)
        if spec["text"]:
            lst = it["lists"][0]
            lh = Node(R.Record(R.TAG_LIST_HEADER, level + 2, OBJ.hwp5_list_header(
                1, spec["text"]["vAlign"], spec["text"]["margin"], spec["width"], spec["text"].get("textDir", "HORIZONTAL"))))
            lst["key"] = self.reg.key(lh)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            paras = self._apply_list(lst["paragraphs"], level + 2, lh)
            lh.rec.data = struct.pack("<H", len(paras)) + lh.rec.data[2:]
            if "link" in spec["text"]:
                lh.rec.data = OBJ.hwp5_apply_link(lh.rec.data, spec["text"]["link"])
            comp.children += [lh] + paras
        if spec["type"] not in S3.NEW_TYPES:
            tag, data = OBJ.hwp5_geometry(spec)
            comp.children.append(Node(R.Record(tag, level + 2, data)))
        raw = _ctrl_chars(11, _cid("gso "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        if OBJ.is_turned(it):
            ctrl.rec.data, comp.rec.data = OBJ.hwp5_rot_apply(ctrl.rec.data, comp.rec.data, OBJ.check_rot(it))
        if OBJ.new_z(it) is not None:
            ctrl.rec.data = OBJ.hwp5_apply_z(ctrl.rec.data, OBJ.new_z(it))
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.snapshot(it)
        self._new_caption(ctrl, it, key)
        return raw, ctrl

    def _apply_object(self, ctrl: Node, it: dict) -> bool:
        """A known picture or shape: size, placement and (shapes) line and fill, only what the editor changed."""
        if not isinstance(ctrl, Node) or ctrl.rec.tag != R.TAG_CTRL_HEADER or _ctrl_id(ctrl.rec.data) != "gso ":
            raise EditError(f"{it['c']} is not a picture or a shape")
        ch = OBJ.changes(self.obj_base[it["c"]], it)
        if not ch:
            return False
        if "textDir" in ch:
            self._turn_text_boxes(ctrl, it, ch["textDir"])
        if "link" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            lh = comp.child(R.TAG_LIST_HEADER) if comp is not None else None
            if lh is None:
                raise EditError("only a text box can be linked")
            lh.rec.data = OBJ.hwp5_apply_link(lh.rec.data, ch["link"])
        if "size" in ch:
            self._resize_picture(ctrl, it, ch["size"])
        if {"inline", "pos", "outMargin"} & set(ch):
            ctrl.rec.data = OBJ.hwp5_apply_place(ctrl.rec.data, ch)
        if "style" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            if comp is None:
                raise EditError(f"{it['c']} has no shape component")
            comp.rec.data = OBJ.hwp5_apply_style(comp.rec.data, ch["style"])
        if "shadow" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            if comp is None:
                raise EditError(f"{it['c']} has no shape component")
            comp.rec.data = OBJ.hwp5_apply_shadow(comp.rec.data, ch["shadow"]["value"])
        if "rot" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            if comp is None:
                raise EditError(f"{it['c']} has no shape component")
            d = comp.rec.data
            at = 28 if d[:4] == d[4:8] else 24  # the current size, in a top-level object or a child of a group
            old = struct.unpack_from("<II", d, at) if len(d) >= at + 8 else (0, 0)
            new = ch["rot"].get("cur")
            if new and all(old) and all(new) and new != old:
                self.pic_base[it["c"]] = old
                self._resize_picture(ctrl, it, new)
            ctrl.rec.data, comp.rec.data = OBJ.hwp5_rot_apply(ctrl.rec.data, comp.rec.data, ch["rot"])
            self.pic_base[it["c"]] = (it["width"], it["height"])
        if "crop" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            pic = comp.child(R.TAG_SHAPE_COMPONENT_PICTURE) if comp is not None else None
            if pic is None:
                raise EditError(f"{it['c']} is not a picture")
            pic.rec.data = OBJ.hwp5_crop_apply(pic.rec.data, ch["crop"])
        if "pic" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            pic = comp.child(R.TAG_SHAPE_COMPONENT_PICTURE) if comp is not None else None
            if pic is None:
                raise EditError(f"{it['c']} is not a picture")
            pic.rec.data = PFX.hwp5_apply(pic.rec.data, ch["pic"])
        if "z" in ch:
            ctrl.rec.data = OBJ.hwp5_apply_z(ctrl.rec.data, ch["z"])
        if "geo" in ch:
            comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
            if comp is None:
                raise EditError(f"{it['c']} has no shape component")
            S3.hwp5_apply_geometry(ctrl, comp, ch["geo"])
            if "box" in ch["geo"]:
                self.pic_base[it["c"]] = (it["width"], it["height"])
        self.obj_base[it["c"]] = OBJ.snapshot(it)
        self._changed = True
        return True

    def _turn_text_boxes(self, ctrl: Node, it: dict, directions: dict[int, str]) -> None:
        """Set the 글자 방향 of the text boxes of an object (a group: by the order of their lists)."""
        boxes: list[tuple[Node, list[Node]]] = []

        def visit(comp: Node) -> None:
            for c in comp.children:
                if c.rec.tag == R.TAG_SHAPE_COMPONENT:
                    visit(c)
            boxes.extend(self._list_groups(comp)[:1])

        for comp in ctrl.children:
            if comp.rec.tag == R.TAG_SHAPE_COMPONENT:
                visit(comp)
        for k, direction in directions.items():
            if k >= len(boxes) or len(boxes[k][0].rec.data) < 8:
                raise EditError(f"{it['c']} has no such text box")
            lh, paragraphs = boxes[k]
            data = bytearray(lh.rec.data)
            (prop,) = struct.unpack_from("<I", data, 4)
            struct.pack_into("<I", data, 4, prop & ~7 | text_direction(direction))
            lh.rec.data = bytes(data)
            for para in paragraphs:  # cached lines were for the other direction
                self._reset_lines(para)

    def _resize_picture(self, ctrl: Node, it: dict, size: tuple[int, int] | None = None) -> bool:
        """A known picture or shape whose size changed: CTRL_HEADER size, SHAPE_COMPONENT current size, centre and
        scale matrix (and the text width of a text box)."""
        width, height = size or check_resize(it)
        old_w, old_h = self.pic_base[it["c"]]
        if (width, height) == (old_w, old_h):
            return False
        comp = ctrl.child(R.TAG_SHAPE_COMPONENT)
        if len(ctrl.rec.data) < 24 or comp is None:
            raise EditError(f"{it['c']} is not a picture or a shape")
        ctrl.rec.data = ctrl.rec.data[:16] + struct.pack("<II", width, height) + ctrl.rec.data[24:]
        kw = width / old_w if old_w and width else 1.0
        kh = height / old_h if old_h and height else 1.0
        lh = comp.child(R.TAG_LIST_HEADER)
        if lh is not None and len(lh.rec.data) >= 20:
            lh.rec.data = lh.rec.data[:16] + struct.pack("<I", width) + lh.rec.data[20:]
        d = bytearray(comp.rec.data)
        # a top-level object repeats its control id (8 bytes), a child of a group has it once
        base = 0 if bytes(d[:4]) == bytes(d[4:8]) else -4
        if len(d) >= 148 + base:
            # the current size (before rotation) and the scale matrix follow by the same factors as the object
            cw, ch = struct.unpack_from("<II", d, 28 + base)
            cw, ch = (round(cw * kw), round(ch * kh)) if cw and ch else (width, height)
            struct.pack_into("<II", d, 28 + base, cw, ch)
            struct.pack_into("<i", d, 42 + base, cw // 2)
            struct.pack_into("<i", d, 46 + base, ch // 2)
            for at, k in ((100, kw), (132, kh)):
                (value,) = struct.unpack_from("<d", d, at + base)
                struct.pack_into("<d", d, at + base, value * k)
            comp.rec.data = bytes(d)
        self.pic_base[it["c"]] = (width, height)
        self._changed = True
        return True

    def _build_table(self, it: dict, level: int) -> tuple[bytes, Node]:
        check_table(it)
        self._check_table_borders(it)
        shell = table_shell(it)
        ctrl = Node(R.Record(R.TAG_CTRL_HEADER, level, SectionWriter(None, {}).object_common(shell, _cid("tbl "), 2)))
        zones = CZ.zones_of(table_cells(it), set(), self._has_border)  # (a split off or copied table brings its zones)
        ctrl.children.append(Node(R.Record(R.TAG_TABLE, level + 1, self._table_data(it, None, zones))))
        for lst in sorted(table_cells(it), key=lambda c: (c["row"], c["col"])):
            lh = Node(R.Record(R.TAG_LIST_HEADER, level + 1, self._cell_header(lst, it, None)))
            lst["key"] = self.reg.key(lh)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            paras = self._apply_list(lst["paragraphs"], level + 1, lh)
            lh.rec.data = struct.pack("<h", len(paras)) + lh.rec.data[2:]
            ctrl.children += [lh] + paras
        raw = _ctrl_chars(11, _cid("tbl "))
        key = self.reg.key(ctrl)
        self.raw[key] = raw
        self.created[str(it["tmp"])] = key
        self._new_caption(ctrl, it, key)
        return raw, ctrl

    def _new_caption(self, ctrl: Node, it: dict, key: str) -> None:
        """The caption of an object made in the editor (it comes with its paragraph list)."""
        self.cap_base[key] = None
        if it.get("caption"):
            self._apply_caption(ctrl, {**it, "c": key})

    def _rebuild(self, node: Node, pj: dict, level: int, template: Node) -> None:
        self._changed = True
        old_toks = self._tokens(node) if node.children else []
        old_header = node.rec.data
        _nchars, old_mask, _ps, _st, old_brk = struct.unpack_from("<IIHBB", old_header)
        toks: list[_Tok] = []
        shapes: list[tuple[int, int]] = []
        ctrl_nodes: list[Node] = []
        pos = 0

        def shape(cs: int) -> None:
            cs = self._check_shape(cs)
            if shapes and shapes[-1][0] == pos:
                shapes[-1] = (pos, cs)
                if len(shapes) > 1 and shapes[-2][1] == cs:
                    shapes.pop()
            elif not shapes or shapes[-1][1] != cs:
                shapes.append((pos, cs))

        for it in pj["items"]:
            shape(it["cs"])
            if "t" in it:
                for u in _units(it["t"]):
                    code = CODE_OF_CHAR.get(u)
                    if code == 9:
                        tok = _Tok(9, u, DEFAULT_TAB)
                    elif code is not None:
                        tok = _Tok(code, u, struct.pack("<H", code))
                    elif ord(u) < 32:
                        continue
                    else:
                        tok = _Tok(None, u, struct.pack("<H", ord(u)))
                    toks.append(tok)
                    pos += tok.width
            elif "c" not in it:
                raw, obj = self._build_control(it, level + 1)
                toks.append(_Tok(struct.unpack_from("<H", raw)[0], "", raw))
                pos += len(raw) // 2
                if obj is not None:  # a field end is an inline control with no record
                    ctrl_nodes.append(obj)
            else:
                raw = self.raw.get(it["c"])
                obj = self.reg.get(it["c"])
                if raw is None:
                    raise EditError(f"unknown control {it['c']!r}")
                code = struct.unpack_from("<H", raw)[0]
                toks.append(_Tok(code, "", raw))
                pos += len(raw) // 2
                if isinstance(obj, Node):
                    relevel(obj, level + 1)
                    ctrl_nodes.append(obj)
        shape(pj.get("ecs", shapes[-1][1] if shapes else 0))
        toks.append(_Tok(13, "", b"\r\x00"))
        nchars = pos + 1

        def codes(ts: list[_Tok]) -> int:
            m = 0
            for t in ts:
                if t.code is not None and t.code != 13:
                    m |= 1 << t.code
            return m

        mask = (old_mask & ~codes(old_toks)) | codes(toks)
        brk = (old_brk & 3) | (4 if pj.get("pageBreak") else 0) | (8 if pj.get("columnBreak") else 0)
        if any(it.get("kind") == "secd" for it in pj["items"] if "t" not in it):
            brk |= 3  # the paragraph that starts a section (as hwp5.writer writes it)
        ranges = self._remap_ranges(node, old_toks, toks)
        ps = pj.get("ps", 0)
        if not isinstance(ps, int) or not 0 <= ps < self.para_count:
            raise EditError(f"unknown paragraph shape {ps!r}")
        header = struct.pack("<IIHBBHHHI", nchars, mask, ps, pj.get("st", 0) & 0xFF, brk, len(shapes),
                             len(ranges) // 12, 1, struct.unpack_from("<I", old_header, 18)[0])
        node.rec.data = header + old_header[22:]
        node.rec.level = level
        source = node if node.children else (template if template.rec.tag == R.TAG_PARA_HEADER else None)
        seg = source.child(R.TAG_PARA_LINE_SEG) if source is not None else None
        seg_data = seg.rec.data[:36] if seg is not None and len(seg.rec.data) >= 36 else DEFAULT_LINE_SEG
        seg_data = struct.pack("<i", 0) + seg_data[4:]
        known = {R.TAG_PARA_TEXT, R.TAG_PARA_CHAR_SHAPE, R.TAG_PARA_LINE_SEG, R.TAG_PARA_RANGE_TAG, R.TAG_CTRL_HEADER}
        others = [c for c in node.children if c.rec.tag not in known]
        children = []
        if nchars > 1:
            children.append(Node(R.Record(R.TAG_PARA_TEXT, level + 1, b"".join(t.raw for t in toks))))
        children.append(Node(R.Record(R.TAG_PARA_CHAR_SHAPE, level + 1,
                                      b"".join(struct.pack("<II", p, s) for p, s in shapes))))
        children.append(Node(R.Record(R.TAG_PARA_LINE_SEG, level + 1, seg_data)))
        if ranges:
            children.append(Node(R.Record(R.TAG_PARA_RANGE_TAG, level + 1, ranges)))
        for o in others:
            relevel(o, level + 1)
        node.children = children + others + ctrl_nodes

    @staticmethod
    def _remap_ranges(node: Node, old: list[_Tok], new: list[_Tok]) -> bytes:
        rec = node.child(R.TAG_PARA_RANGE_TAG)
        if rec is None or not rec.rec.data:
            return b""

        def starts(ts: list[_Tok]) -> list[int]:
            out, p = [], 0
            for t in ts:
                out.append(p)
                p += t.width
            out.append(p)
            return out

        old_pos, new_pos = starts(old), starts(new)
        matcher = difflib.SequenceMatcher(a=[t.raw for t in old], b=[t.raw for t in new], autojunk=False)
        index_map: dict[int, int] = {}
        for a, b, n in matcher.get_matching_blocks():
            for k in range(n):
                index_map[a + k] = b + k

        def remap(p: int) -> int:
            # the token starting at or before p, mapped; unmatched tokens fall back to the nearest earlier match
            i = max(k for k in range(len(old_pos)) if old_pos[k] <= p)
            for k in range(i, -1, -1):
                if k in index_map:
                    return new_pos[index_map[k]] + (p - old_pos[k]) if k == i else new_pos[index_map[k] + 1]
            return 0

        d = rec.rec.data
        out = b""
        for k in range(len(d) // 12):
            start, end, tag = struct.unpack_from("<III", d, 12 * k)
            s, e = remap(start), remap(end)
            if e > s:
                out += struct.pack("<III", s, e, tag)
        return out

    # -- saving --

    def to_bytes(self) -> bytes:
        return self.file.to_bytes()


__all__ = ["Hwp5Adapter", "DocInfo", "Node", "build_tree", "flatten"]
