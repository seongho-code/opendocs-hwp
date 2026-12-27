"""HWPX document ⇄ editor model.

Paragraph elements and controls are referenced by key. Saving rewrites the
runs of paragraphs whose own content changed (controls are the original
elements, moved into the new runs) and the paragraph lists that changed;
every other element and part stays as it was.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

import copy
import secrets

from ..hwpx import linenumber as LN
from ..hwpx import namespaces as ns
from ..linenames import canon
from ..hwpx.editor import _CHAR_PR_ORDER, _LANG_ATTRS, HwpxFile, Section, _to_et
from ..hwpx.header import Font, Numbering, ParaHead
from ..hwpx.picture import PictureNode
from . import clone as CLONE
from . import lineends as LE
from .common import (
    BORDER_TYPES, LANGS, LINE_WRAPS, SYM_MARKS, V_ALIGN_PARA, EditError, Registry, check_border_refs, check_heading_refs, check_table, check_unique_keys,
    check_fill_image, field_guide, line_list, merged_items, new_border_fills, new_shapes, new_tab_defs, check_tab_refs, shallow, table_cells,
    table_id, table_struct, text_dir)
from .pictures import fill_dims, UploadStore, check_new_picture, check_resize
from . import grouping as GRP
from . import shapes3 as S3
from . import objects as OBJ
from . import picfx as PFX
from . import tables2 as T2
from ..hwp5 import shape_ext as SX
from . import equations as EQ
from . import forms as FORMS
from ..hwp5 import formobj as FO

from .furniture import FURNITURE_KINDS, build_hwpx, check_model as check_furniture
from . import marks
from . import numbering as NUM
from . import ole as OLEA
from . import oleobj as OO
from . import video as VID
from .. import chart as CH
from .. import dropcap as DC
from . import textwm as TW
from .. import ole as OLE
from . import sections as secs
from . import masterpage as MP
from . import notes as NOTES
from . import columns as COLS
from . import cellzones as CZ
from . import styles
from . import track as TRK
from . import docinfo
from . import scriptmodel
from . import memo as MEMO
from . import textobj as TX

HP = "{%s}" % ns.HP
HH = "{%s}" % ns.HH
HC = "{%s}" % ns.HC
HP10 = "{%s}" % ns.HP10 if hasattr(ns, "HP10") else None

CHAR_OF_ELEMENT = {"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": " ", "hyphen": "­"}
ELEMENT_OF_CHAR = {v: k for k, v in CHAR_OF_ELEMENT.items()}
CTRL_KINDS = {"colPr": "cold", "header": "header", "footer": "footer", "footNote": "footnote", "endNote": "endnote",
              "autoNum": "autoNum", "newNum": "newNum", "pageNum": "pageNum", "pageHiding": "pageHiding",
              "pageNumCtrl": "pageOddEven", "fieldBegin": "fieldBegin", "fieldEnd": "fieldEnd",
              "bookmark": "bookmark", "indexmark": "indexMark", "hiddenComment": "comment"}
OPF = "{http://www.idpf.org/2007/opf/}"
OBJECT_KINDS = {"tbl": "table", "pic": "picture", "equation": "equation", "ole": "ole", "rect": "shape",
                "line": "shape", "ellipse": "shape", "arc": "shape", "polygon": "shape", "curve": "shape",
                "connectLine": "shape", "container": "shape", "textart": "shape", "compose": "compose",
                "dutmal": "dutmal", "chart": "ole", "video": "ole", "btn": "form", "radioBtn": "form",
                "checkBtn": "form", "comboBox": "form", "edit": "form", "listBox": "form", "scrollBar": "form"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _s32(value: str | None) -> int:
    """A signed offset: [관찰] 한글 writes a negative one as an unsigned number (-3738 as 4294963558) in some files."""
    return (_int(value) + 0x80000000) % 0x100000000 - 0x80000000


def _int(value: str | None, default: int = 0) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        try:
            return int(float(value))  # type: ignore[arg-type]
        except ValueError:
            return default


def _color(value: str | None) -> str | None:
    if not value or value.lower() == "none" or not value.startswith("#") or len(value) < 7:
        return None
    return value[:7].upper()


def _width_mm(value: str | None) -> float:
    try:
        return float((value or "0.12").split()[0])
    except ValueError:
        return 0.12


def _fill_brush(brush: ET.Element | None) -> dict | None:
    """hc:fillBrush → {"color", "alpha", "gradient", "image"} (only what is present)."""
    if brush is None:
        return None
    out: dict = {}
    win = brush.find(HC + "winBrush")
    if win is not None and _color(win.get("faceColor")):
        out["color"] = _color(win.get("faceColor"))
        if _int(win.get("alpha")):
            out["alpha"] = _int(win.get("alpha"))
    grad = brush.find(HC + "gradation")
    if grad is not None:
        colors = [c for c in (_color(e.get("value")) for e in grad.findall(HC + "color")) if c]
        if colors:
            out["gradient"] = {"type": grad.get("type", "LINEAR"), "angle": _int(grad.get("angle")),
                               "cx": _int(grad.get("centerX"), 50), "cy": _int(grad.get("centerY"), 50),
                               "colors": colors}
    img_brush = brush.find(HC + "imgBrush")
    if img_brush is not None:
        img = img_brush.find(HC + "img")
        if img is not None and img.get("binaryItemIDRef"):
            out["image"] = {"src": img.get("binaryItemIDRef"), "mode": img_brush.get("mode", "TOTAL"),
                            "bright": _int(img.get("bright")), "contrast": _int(img.get("contrast")),
                            "effect": img.get("effect", "REAL_PIC")}
    return out or None


def _matrix(el: ET.Element) -> list[float]:
    def f(k: str, d: float) -> float:
        try:
            return float(el.get(k, d))
        except ValueError:
            return d
    return [f("e1", 1), f("e2", 0), f("e3", 0), f("e4", 0), f("e5", 1), f("e6", 0)]


def mat_mul(a: list[float], b: list[float]) -> list[float]:
    """a·b for 2×3 affine matrices [a b c; d e f] (x' = a·x + b·y + c)."""
    return [a[0] * b[0] + a[1] * b[3], a[0] * b[1] + a[1] * b[4], a[0] * b[2] + a[1] * b[5] + a[2],
            a[3] * b[0] + a[4] * b[3], a[3] * b[1] + a[4] * b[4], a[3] * b[2] + a[4] * b[5] + a[5]]


SHAPE_TAGS = {"rect", "ellipse", "line", "polygon", "curve", "arc", "container", "pic", "textart", "connectLine",
              "ole", "equation", "chart", "video"}


def _branch(parent: ET.Element, tag: str) -> tuple[ET.Element | None, int]:
    """``tag`` inside ``parent``, preferring the HwpUnitChar case of an hp:switch.

    Returns the element and the divisor that turns its values into HWPUNIT
    (the legacy default branch and a bare element hold doubled values).
    """
    for switch in parent.findall(HP + "switch"):
        for case in switch.findall(HP + "case"):
            el = case.find(HH + tag)
            if el is not None:
                return el, 1
        default = switch.find(HP + "default")
        if default is not None and default.find(HH + tag) is not None:
            return default.find(HH + tag), 2
    el = parent.find(HH + tag)
    return el, 2


POS_ENUMS = {"vertRelTo": ("PAPER", "PAGE", "PARA"), "horzRelTo": ("PAPER", "PAGE", "COLUMN", "PARA"),
             "vertAlign": ("TOP", "CENTER", "BOTTOM", "INSIDE", "OUTSIDE"),
             "horzAlign": ("LEFT", "CENTER", "RIGHT", "INSIDE", "OUTSIDE"),
             "textWrap": ("SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT", "TIGHT", "THROUGH")}


ZONE_ATTRS = ("startRowAddr", "startColAddr", "endRowAddr", "endColAddr")


def table_shell(item: dict) -> ET.Element:
    """An ``hp:tbl`` for a table made in the editor: attributes, size, position,
    margins; no rows (the adapters add rows/cells or records themselves)."""
    pos = item.get("pos") or {}
    for k, allowed in POS_ENUMS.items():
        if pos.get(k, allowed[0] if k != "textWrap" else "TOP_AND_BOTTOM") not in allowed:
            raise EditError(f"bad table position field {k}")
    out_margin = item.get("outMargin") or [283, 283, 283, 283]
    in_margin = item.get("inMargin") or [510, 510, 141, 141]
    for m in (out_margin, in_margin):
        if not (isinstance(m, list) and len(m) == 4 and all(isinstance(v, int) and 0 <= v <= 65535 for v in m)):
            raise EditError("bad table margins")
    if item.get("pageBreak", "CELL") not in ("CELL", "TABLE", "NONE"):
        raise EditError("bad table page break")
    for k in ("vertOffset", "horzOffset"):
        if not isinstance(pos.get(k, 0), int):
            raise EditError(f"bad table position field {k}")
    tbl = ET.Element(HP + "tbl", {
        "id": str(table_id(item) or secrets.randbelow(2 ** 31 - 2) + 1), "zOrder": str(int(item.get("zOrder") or 0)),
        "numberingType": "TABLE", "textWrap": pos.get("textWrap", "TOP_AND_BOTTOM"), "textFlow": "BOTH_SIDES",
        "lock": "0", "dropcapstyle": "None", "pageBreak": item.get("pageBreak", "CELL"),
        "repeatHeader": "1" if item.get("repeatHeader") else "0", "rowCnt": str(item["rows"]),
        "colCnt": str(item["cols"]), "cellSpacing": str(int(item.get("cellSpacing") or 0)),
        "borderFillIDRef": str(item["borderFill"]), "noAdjust": "0"})
    ET.SubElement(tbl, HP + "sz", {"width": str(item["width"]), "widthRelTo": "ABSOLUTE",
                                    "height": str(item["height"]), "heightRelTo": "ABSOLUTE", "protect": "0"})
    ET.SubElement(tbl, HP + "pos", {
        "treatAsChar": "1" if item.get("inline") else "0", "affectLSpacing": "0",
        "flowWithText": "1" if pos.get("flowWithText", True) else "0", "allowOverlap": "0", "holdAnchorAndSO": "0",
        "vertRelTo": pos.get("vertRelTo", "PARA"), "horzRelTo": pos.get("horzRelTo", "COLUMN"),
        "vertAlign": pos.get("vertAlign", "TOP"), "horzAlign": pos.get("horzAlign", "LEFT"),
        "vertOffset": str(pos.get("vertOffset", 0)), "horzOffset": str(pos.get("horzOffset", 0))})
    ET.SubElement(tbl, HP + "outMargin", dict(zip(("left", "right", "top", "bottom"), map(str, out_margin))))
    ET.SubElement(tbl, HP + "inMargin", dict(zip(("left", "right", "top", "bottom"), map(str, in_margin))))
    return tbl


# hp:t children that take no text position in a line segment's textpos
ZERO_WIDTH_MARKS = frozenset({"markpenBegin", "markpenEnd"})

class HwpxAdapter:
    format = "hwpx"

    def __init__(self, file: HwpxFile) -> None:
        self.file = file
        self.reg = Registry("x")
        self.baseline: dict[str, dict] = {}
        self.markers: set[str] = set()
        self.split: dict[str, ET.Element] = {}  # key of a child of a multi-child hp:ctrl -> that hp:ctrl
        self.created: dict[str, str] = {}  # editor "tmp" id → key of the object made for it
        self.table_base: dict[str, dict] = {}  # table control key → table_struct at export
        self.tprop_base: dict[str, dict] = {}  # table control key → tables2.props_snapshot at export
        self.page_base: dict[str, dict] = {}  # section key → page as exported
        self.pic_base: dict[str, tuple[int, int]] = {}  # picture/shape control key → (width, height) at export
        self.obj_base: dict[str, dict] = {}  # picture/shape control key → objects.snapshot at export
        self.cols_base: dict[str, dict] = {}  # column definition control key → cols as exported (columns.py)
        self.eq_base: dict[str, tuple] = {}  # equation control key → equations.snapshot at export
        self.form_base: dict[str, tuple] = {}  # form object control key → forms.snapshot at export
        self.chart_base: dict[str, dict] = {}  # chart control key → chart model at export (app/ole.py)
        # a chart edited in a bare hp:ole: (its model, part name, the OLE bytes before, the hp:ole element)
        self.legacy_kept: dict[str, tuple] = {}
        self.ole_base: dict[str, str] = {}  # embedded object key → its src at export (app/oleobj.py)
        self.ole_tracked: dict = {}  # data of the embedded objects this session has had: ref → True
        self.ole_stash: dict = {}  # … those taken out of the file at a save (undo brings them back)
        self.meta_base: dict | None = None  # document information at export (docinfo.py)
        self.cap_base: dict[str, tuple | None] = {}  # object/table control key → caption (side, width, gap) at export
        self.uploads = UploadStore()  # images uploaded by the editor (see pictures.py)
        self.upload_items: dict[str, str] = {}  # upload id → manifest item id once stored in the package
        self.zone_next = 0  # numbers the cell zones of an export (cellzones.py)
        self.dropped_cells: dict[str, tuple[ET.Element, ET.Element]] = {}  # cell key → (table, hp:tc) taken out of it

    # -- header --

    def _ref(self, tag: str) -> list[ET.Element]:
        ref_list = self.file._header().ref_list
        container = ref_list.find(HH + tag)
        return list(container) if container is not None else []

    def _fonts(self) -> dict[str, dict[int, str]]:
        out: dict[str, dict[int, str]] = {}
        for face in self._ref("fontfaces"):
            lang = face.get("lang", "").lower()
            out[lang] = {_int(f.get("id")): f.get("face", "") for f in face.findall(HH + "font")}
        return out

    def char_shapes(self) -> list[dict]:
        fonts = self._fonts()
        shapes = {}
        for cp in self._ref("charProperties"):
            def per_lang(tag: str, default: int) -> list[int]:
                el = cp.find(HH + tag)
                return [_int(el.get(lang), default) if el is not None else default for lang in LANGS]

            refs = per_lang("fontRef", 0)
            underline = cp.find(HH + "underline")
            strike = cp.find(HH + "strikeout")
            outline = cp.find(HH + "outline")
            shadow = cp.find(HH + "shadow")
            cid = _int(cp.get("id"))
            shapes[cid] = {
                "id": cid,
                "faces": [fonts.get(lang, {}).get(refs[k], "") for k, lang in enumerate(LANGS)],
                "size": _int(cp.get("height"), 1000), "ratio": per_lang("ratio", 100),
                "spacing": per_lang("spacing", 0), "relSize": per_lang("relSz", 100), "offset": per_lang("offset", 0),
                "italic": cp.find(HH + "italic") is not None, "bold": cp.find(HH + "bold") is not None,
                "underline": underline.get("type", "NONE") if underline is not None else "NONE",
                "underlineColor": _color(underline.get("color")) if underline is not None else "#000000",
                "outline": outline.get("type", "NONE") if outline is not None else "NONE",
                "shadow": shadow.get("type", "NONE") if shadow is not None else "NONE",
                "shadowColor": (_color(shadow.get("color")) if shadow is not None else None) or "#B2B2B2",
                "shadowX": _int(shadow.get("offsetX"), 10) if shadow is not None else 10,
                "shadowY": _int(shadow.get("offsetY"), 10) if shadow is not None else 10,
                "emboss": cp.find(HH + "emboss") is not None, "engrave": cp.find(HH + "engrave") is not None,
                "sup": cp.find(HH + "supscript") is not None, "sub": cp.find(HH + "subscript") is not None,
                "strike": strike is not None and strike.get("shape", "NONE") not in ("NONE", "3D"),
                "strikeColor": _color(strike.get("color")) if strike is not None else "#000000",
                "color": _color(cp.get("textColor")) or "#000000", "shade": _color(cp.get("shadeColor")),
                "underlineShape": canon(underline.get("shape", "SOLID")) if underline is not None else "SOLID",
                "strikeShape": (canon(strike.get("shape", "SOLID")) if strike is not None else "SOLID")
                if strike is None or strike.get("shape") != "NONE" else "SOLID",
                "symMark": cp.get("symMark", "NONE") if cp.get("symMark", "NONE") in SYM_MARKS else "NONE",
                "useFontSpace": cp.get("useFontSpace") == "1", "useKerning": cp.get("useKerning") == "1",
                "borderFill": _int(cp.get("borderFillIDRef")),
            }
        # ids missing from the document are shown as the first shape ("gap": not a real id)
        return [shapes[k] if k in shapes else next(iter(shapes.values())) | {"id": k, "gap": True}
                for k in range(max(shapes) + 1)] if shapes else []

    def para_shapes(self) -> list[dict]:
        shapes = {}
        for pp in self._ref("paraProperties"):
            align = pp.find(HH + "align")
            heading, _ = _branch(pp, "heading")
            brk = pp.find(HH + "breakSetting")
            border = pp.find(HH + "border")
            margin, div = _branch(pp, "margin")
            spacing, sdiv = _branch(pp, "lineSpacing")

            def m(tag: str) -> int:
                el = margin.find(HC + tag) if margin is not None else None
                return _int(el.get("value")) // div if el is not None else 0

            line_type = spacing.get("type", "PERCENT") if spacing is not None else "PERCENT"
            line_value = _int(spacing.get("value"), 160) if spacing is not None else 160
            if line_type != "PERCENT":
                line_value //= sdiv
            pid = _int(pp.get("id"))
            shapes[pid] = {
                "id": pid, "align": align.get("horizontal", "JUSTIFY") if align is not None else "JUSTIFY",
                "left": m("left"), "right": m("right"), "indent": m("intent"), "before": m("prev"), "after": m("next"),
                "lineType": line_type, "lineValue": line_value,
                "heading": {"type": heading.get("type", "NONE") if heading is not None else "NONE",
                            "id": _int(heading.get("idRef")) if heading is not None else 0,
                            "level": _int(heading.get("level")) if heading is not None else 0},
                "breakLatin": brk.get("breakLatinWord", "KEEP_WORD") if brk is not None else "KEEP_WORD",
                "breakNonLatin": brk.get("breakNonLatinWord", "KEEP_WORD") if brk is not None else "KEEP_WORD",
                "widowOrphan": brk is not None and brk.get("widowOrphan") == "1",
                "keepWithNext": brk is not None and brk.get("keepWithNext") == "1",
                "keepLines": brk is not None and brk.get("keepLines") == "1",
                "pageBreakBefore": brk is not None and brk.get("pageBreakBefore") == "1",
                "tabDef": _int(pp.get("tabPrIDRef")),
                "condense": min(_int(pp.get("condense")), 75), "snapToGrid": pp.get("snapToGrid", "1") == "1",
                "vAlign": align.get("vertical", "BASELINE") if align is not None and align.get("vertical") in V_ALIGN_PARA
                else "BASELINE",
                "lineWrap": brk.get("lineWrap", "BREAK") if brk is not None and brk.get("lineWrap") in LINE_WRAPS else "BREAK",
                **({"noLineNumber": True} if pp.get("suppressLineNumbers") in ("1", "true") else {}),
                "borderFill": _int(border.get("borderFillIDRef")) if border is not None else 0,
                "borderOffset": [_int(border.get(k)) if border is not None else 0
                                 for k in ("offsetLeft", "offsetRight", "offsetTop", "offsetBottom")],
                "borderConnect": border is not None and border.get("connect") == "1",
            }
        if not shapes:
            return []
        return [shapes[k] if k in shapes else shapes[min(shapes)] | {"id": k, "gap": True}
                for k in range(max(shapes) + 1)]

    def tab_defs(self) -> list[dict]:
        """The tab definitions as a list indexed by id; tab positions in HWPUNIT (the unit-based case of 한글's switch)."""
        found: dict[int, dict] = {}
        for tp in self._ref("tabProperties"):
            tabs = []
            holder = tp
            for switch in tp.findall(HP + "switch"):
                case = switch.find(HP + "case")
                holder, div = (case, 1) if case is not None else (switch.find(HP + "default"), 2)
                if holder is None:
                    continue
                for it in holder.findall(HH + "tabItem"):
                    tabs.append({"pos": _int(it.get("pos")) // div, "type": it.get("type", "LEFT"),
                                 "leader": canon(it.get("leader", "NONE"))})
            # [관찰: 15차 뷰어] a bare tabItem (no switch) is read by 한글 as HWPUNIT; only the default branch is doubled
            for it in tp.findall(HH + "tabItem"):
                tabs.append({"pos": _int(it.get("pos")),
                             "type": it.get("type", "LEFT"), "leader": canon(it.get("leader", "NONE"))})
            tid = _int(tp.get("id"))
            found[tid] = {"id": tid, "autoLeft": tp.get("autoTabLeft") == "1", "autoRight": tp.get("autoTabRight") == "1",
                          "tabs": tabs}
        if not found:
            return []
        return [found.get(k) or {**next(iter(found.values())), "id": k, "gap": True} for k in range(max(found) + 1)]

    def border_fills(self) -> dict[int, dict]:
        out = {}
        for bf in self._ref("borderFills"):
            sides = {}
            for side in ("left", "right", "top", "bottom", "diagonal"):
                el = bf.find(HH + side + "Border") if side != "diagonal" else bf.find(HH + "diagonal")
                kind = el.get("type", "NONE") if el is not None else "NONE"
                sides[side] = {"type": canon(kind) if kind in BORDER_TYPES else "SOLID",
                               "width": _width_mm(el.get("width")) if el is not None else 0.12,
                               "color": _color(el.get("color")) if el is not None else "#000000"}
            brush = _fill_brush(bf.find(HC + "fillBrush")) or {}
            entry = {"id": _int(bf.get("id")), "sides": sides, "fill": brush.get("color"),
                     "diag": {"slash": (bf.find(HH + "slash") is not None and bf.find(HH + "slash").get("type", "NONE") != "NONE"),
                              "backSlash": (bf.find(HH + "backSlash") is not None
                                            and bf.find(HH + "backSlash").get("type", "NONE") != "NONE")}}
            if brush.get("gradient"):
                entry["gradient"] = brush["gradient"]
            if brush.get("image"):
                entry["image"] = brush["image"]
            out[_int(bf.get("id"))] = entry
        return out

    @staticmethod
    def _head_fields(head: ET.Element | None) -> dict:
        """The fields every paragraph head (number level or bullet) has: see app/numbering.py."""
        g = head.get if head is not None else (lambda k, d=None: d)
        return {"align": g("align", "LEFT") if g("align", "LEFT") in ("LEFT", "CENTER", "RIGHT") else "LEFT",
                "textOffset": _int(g("textOffset"), 50), "textOffsetPercent": g("textOffsetType", "PERCENT") == "PERCENT",
                "autoIndent": g("autoIndent", "1") != "0", "widthAdjust": _int(g("widthAdjust")),
                "useInstWidth": g("useInstWidth", "1") != "0",
                "charShape": None if g("charPrIDRef") in (None, "4294967295") else _int(g("charPrIDRef"))}

    def numberings(self) -> dict[int, dict]:
        out = {}
        for num in self._ref("numberings"):
            levels = []
            for head in num.findall(HH + "paraHead"):
                levels.append({"level": _int(head.get("level"), len(levels) + 1), "start": _int(head.get("start"), 1),
                               "numFormat": head.get("numFormat", "DIGIT"), "format": head.text or "",
                               **self._head_fields(head)})
            levels.sort(key=lambda h: h["level"])
            out[_int(num.get("id"))] = {"id": _int(num.get("id")), "start": _int(num.get("start"), 1),
                                         "levels": levels}
        return out

    def bullets(self) -> dict[int, dict]:
        out = {}
        for b in self._ref("bullets"):
            img = b.find(HC + "img")
            src = img.get("binaryItemIDRef") if img is not None and b.get("useImage") == "1" else None
            out[_int(b.get("id"))] = {"id": _int(b.get("id")), "char": b.get("char", "●"), "checkedChar": b.get("checkedChar", ""),
                                      "src": src, **self._head_fields(b.find(HH + "paraHead"))}
        return out

    def styles(self) -> list[dict]:
        out = []
        for st in self._ref("styles"):
            out.append({"id": _int(st.get("id")), "name": st.get("name", ""), "engName": st.get("engName", ""),
                        "type": st.get("type", "PARA"), "next": _int(st.get("nextStyleIDRef")),
                        "paraShape": _int(st.get("paraPrIDRef")), "charShape": _int(st.get("charPrIDRef"))})
        return out

    # -- tracked changes (app/track.py) --

    def track_tables(self) -> dict:
        ref = self.file._header().ref_list
        out = TRK.empty()
        box = ref.find(HH + "trackChangeAuthors")
        for a in box.findall(HH + "trackChangeAuthor") if box is not None else []:
            out["authors"].append({"id": _int(a.get("id")), "name": a.get("name", ""), "mark": _int(a.get("mark"), 1)})
        box = ref.find(HH + "trackChanges")
        for c in box.findall(HH + "trackChange") if box is not None else []:
            out["changes"].append({"id": _int(c.get("id")), "type": c.get("type", "Insert"), "date": c.get("date", ""),
                                   "author": _int(c.get("authorID")), "hide": _int(c.get("hide"))})
        config = self.file._header().part.root.find(HH + "trackchageConfig")
        if config is not None:
            out["flags"] = _int(config.get("flags"), 56)
        return out

    def _track_refs(self) -> set[int]:
        """Ids of the tracked changes the section parts still refer to."""
        refs = set()
        for section in self.file.sections:
            for el in section.root.iter():
                if _local(el.tag) in TRK.MARK_NAMES:
                    refs.add(_int(el.get("TcId")))
        return refs

    def _add_track(self, model: dict) -> None:
        tables = self.track_tables()
        authors, changes, removed = TRK.check_tables(model, tables["authors"], tables["changes"])
        types = {c["id"]: c["type"] for c in tables["changes"] if c["id"] not in removed}
        types |= {c["id"]: c["type"] for c in changes}
        TRK.check_markers(model, types)
        self.track_removed = removed
        if not authors and not changes:
            return
        header = self.file._header()
        ref = header.ref_list

        def container(tag: str, before: tuple[str, ...]) -> ET.Element:
            box = ref.find(HH + tag)
            if box is None:
                box = ET.Element(HH + tag, {"itemCnt": "0"})
                # refList order: ... styles, memoProperties, trackChanges, trackChangeAuthors
                at = next((i for i, c in enumerate(ref) if c.tag in {HH + t for t in before}), len(ref))
                ref.insert(at, box)
            return box

        if changes:
            box = container("trackChanges", ("trackChangeAuthors",))
            for c in changes:
                ET.SubElement(box, HH + "trackChange", {"type": c["type"], "date": c["date"],
                                                         "authorID": str(c["author"]), "hide": "0", "id": str(c["id"])})
            box.set("itemCnt", str(len(box.findall(HH + "trackChange"))))
        if authors:
            box = container("trackChangeAuthors", ())
            for a in authors:
                ET.SubElement(box, HH + "trackChangeAuthor", {"name": a["name"], "mark": "1", "id": str(a["id"])})
            box.set("itemCnt", str(len(box.findall(HH + "trackChangeAuthor"))))
        if self.file._header().part.root.find(HH + "trackchageConfig") is None:
            ET.SubElement(self.file._header().part.root, HH + "trackchageConfig", {"flags": "56"})
        header._dirty()

    def _prune_track(self) -> None:
        """Drop the table entries of changes whose marks are all gone (accepted or rejected in the editor)."""
        gone = (self.track_base - self._track_refs()) | self.track_removed
        if not gone:
            return
        header = self.file._header()
        box = header.ref_list.find(HH + "trackChanges")
        if box is None:
            return
        for c in box.findall(HH + "trackChange"):
            if _int(c.get("id")) in gone:
                box.remove(c)
        if len(box):
            box.set("itemCnt", str(len(box)))
        else:
            header.ref_list.remove(box)
        header._dirty()

    # -- export --

    def export(self) -> dict:
        self.reg.begin_export()
        # objects that left the document keep their baseline: undo may bring them back after a save
        old_bases = (getattr(self, "obj_base", {}), getattr(self, "pic_base", {}))
        self.baseline = {}
        self.table_base = {}
        self.pic_base = {}
        self.mark_names = {}
        self.page_base = {}
        self.note_base = {}
        self.line_base = {}
        self.obj_base = {}
        self.cols_base = {}
        self.eq_base = {}
        self.form_base = {}
        self.chart_base = {}
        self.cap_base = {}
        self.zone_next = 0
        self.master_new = []
        self.master_gone = []
        model = {"format": "hwpx", "charShapes": self.char_shapes(), "paraShapes": self.para_shapes(),
                 "tabDefs": self.tab_defs(), "borderFills": fill_dims(self.border_fills(), self.binary), "numberings": self.numberings(), "bullets": self.bullets(),
                 "styles": self.styles(), "track": self.track_tables(), "sections": []}
        self.track_base = self._track_refs()
        self.meta_base = docinfo.hwpx_export(self.file)
        if self.meta_base is not None:
            model["meta"] = dict(self.meta_base)
        scriptmodel.export(self, self.file.package, model)
        sections = self.file.sections
        keys = secs.assign_keys(self, len(sections))
        for key, section in zip(keys, sections):
            root = section.root
            paragraphs = [self._paragraph(p) for p in root.findall(HP + "p")]
            sec = self._section(root, paragraphs)
            sec["masterPages"] = MP.hwpx_export(self, section)
            sec["noteShapes"] = NOTES.hwpx_export(root)
            self.note_base[key] = copy.deepcopy(sec["noteShapes"])
            if "lineNumbers" in sec:
                self.line_base[key] = dict(sec["lineNumbers"])
            model["sections"].append(secs.keyed(self, key, sec))
        self.reg.end_export()
        for now, old in zip((self.obj_base, self.pic_base), old_bases):
            for key, value in old.items():
                now.setdefault(key, value)
        return model

    @staticmethod
    def _section(root: ET.Element, paragraphs: list[dict]) -> dict:
        sec = {"page": {"width": 59528, "height": 84188, "landscape": False, "left": 8504, "right": 8504,
                        "top": 5668, "bottom": 4252, "header": 4252, "footer": 4252, "gutter": 0,
                        "binding": "LEFT_ONLY"},
               "tabStop": 8000, "outline": 1, "pageStart": 0, "grid": dict(secs.NO_GRID), "textDir": "",
               "textDirHead": False, "paragraphs": paragraphs}
        sec_pr = root.find(f"{HP}p/{HP}run/{HP}secPr")
        if sec_pr is None:
            sec_pr = root.find(f".//{HP}secPr")
        if sec_pr is not None:
            sec["tabStop"] = _int(sec_pr.get("tabStop"), 8000) or 8000
            sec["grid"] = secs.hwpx_grid(sec_pr)
            sec["textDir"] = secs.hwpx_text_dir(sec_pr)
            sec["textDirHead"] = sec_pr.get("textVerticalWidthHead") == "1"
            sec["outline"] = _int(sec_pr.get("outlineShapeIDRef"), 1)
            lines = LN.read(sec_pr)
            if lines != LN.OFF:
                sec["lineNumbers"] = lines
            start = sec_pr.find(HP + "startNum")
            if start is not None:
                sec["pageStart"] = _int(start.get("page"))
            borders = {}
            for pbf in sec_pr.findall(HP + "pageBorderFill"):
                off = pbf.find(HP + "offset")
                borders[pbf.get("type", "BOTH")] = {
                    "borderFill": _int(pbf.get("borderFillIDRef"), 1), "textBorder": pbf.get("textBorder", "PAPER"),
                    "headerInside": pbf.get("headerInside") == "1", "footerInside": pbf.get("footerInside") == "1",
                    "fillArea": pbf.get("fillArea", "PAPER"),
                    "offset": [_int(off.get(k), 1417) if off is not None else 1417 for k in ("left", "right", "top", "bottom")]}
            if borders:
                sec["pageBorder"] = borders
            page = sec_pr.find(HP + "pagePr")
            if page is not None:
                sec["page"] = secs.hwpx_page(page)
        return sec

    def _paragraph(self, p: ET.Element) -> dict:
        key = self.reg.key(p)
        items: list[dict] = []
        ecs = 0
        for run in p.findall(HP + "run"):
            cs = _int(run.get("charPrIDRef"))
            ecs = cs
            for child in run:
                name = _local(child.tag)
                if name == "t":
                    if child.text:
                        items.append({"t": child.text, "cs": cs})
                    for sub in child:
                        sub_name = _local(sub.tag)
                        if sub_name in CHAR_OF_ELEMENT:
                            items.append({"t": CHAR_OF_ELEMENT[sub_name], "cs": cs})
                        else:
                            mkey = self.reg.key(sub)
                            self.markers.add(mkey)
                            marker = {"c": mkey, "cs": cs, "kind": "marker", "name": sub_name}
                            if sub_name in TRK.MARK_NAMES:
                                marker |= TRK.mark_fields(sub_name, _int(sub.get("TcId")), _int(sub.get("Id")),
                                                          _int(sub.get("paraend")))
                            items.append(marker)
                        if sub.tail:
                            items.append({"t": sub.tail, "cs": cs})
                elif name == "ctrl" and (len(child) > 1 or (len(child) == 1 and self.reg.peek(child[0]) in self.split)):
                    # each child of the hp:ctrl is its own item (a wrapper made for one of them by an earlier save
                    # keeps that child's key)
                    for inner in list(child):
                        items.append(self._control(child, cs, inner))
                else:
                    items.append(self._control(child, cs))
        paragraph = {"key": key, "ps": _int(p.get("paraPrIDRef")), "st": _int(p.get("styleIDRef")),
                     "pageBreak": p.get("pageBreak") == "1", "columnBreak": p.get("columnBreak") == "1",
                     "ecs": ecs, "items": merged_items(items)}
        self.baseline[key] = shallow(paragraph)
        cache = p.find(HP + "linesegarray")
        if cache is not None and len(cache):
            # text positions count like HWP 5.0: a tab or any control takes 8, except the highlighter's begin and end
            # marks, which take none ([관찰] a 한글-saved form: the line after "<markpenBegin/>…<markpenEnd/>…" starts
            # at the text length; in HWP 5.0 the highlighter is a range tag outside the text)
            offsets: dict[int, int] = {}
            wpos = moff = 0
            for it in items:
                if "c" in it and it.get("kind") == "marker" and it.get("name") in ZERO_WIDTH_MARKS:
                    if it["name"] == "markpenBegin":  # a line that starts here starts with it; an end mark stays behind
                        offsets.setdefault(wpos, moff)
                    moff += 1
                elif "c" in it:
                    offsets.setdefault(wpos, moff)
                    wpos += 8
                    moff += 1
                else:
                    for ch in it["t"]:
                        offsets.setdefault(wpos, moff)
                        n = 2 if ord(ch) > 0xFFFF else 1
                        wpos += 8 if ch == "\t" else n
                        moff += n
            offsets.setdefault(wpos, moff)
            segs = [tuple(_int(s.get(k)) for k in ("textpos", "vertpos", "vertsize", "textheight", "baseline",
                                                   "spacing", "horzpos", "horzsize", "flags")) for s in cache]
            lines = line_list(segs, offsets)
            if lines:
                paragraph["lines"] = lines
        return paragraph

    @staticmethod
    def _column_def(cp: ET.Element) -> dict:
        sizes = cp.findall(HP + "colSz")
        same = cp.get("sameSz", "1") == "1" or not sizes
        line = cp.find(HP + "colLine")
        ltype = line.get("type", "NONE") if line is not None else "NONE"
        return {"count": max(_int(cp.get("colCount"), 1), 1), "type": cp.get("type", "NEWSPAPER"),
                "layout": cp.get("layout", "LEFT"), "same": same, "gap": _int(cp.get("sameGap")),
                "widths": [] if same else [_int(c.get("width")) for c in sizes],
                "gaps": [] if same else [_int(c.get("gap")) for c in sizes],
                "line": {"type": ltype, "width": _width_mm(line.get("width")), "color": _color(line.get("color")) or "#000000"}
                if line is not None and ltype != "NONE" else None}

    def _control(self, el: ET.Element, cs: int, only: ET.Element | None = None) -> dict:
        key = self.reg.key(only if only is not None else el)
        if only is not None:
            self.split[key] = el
        name = _local(el.tag)
        item: dict = {"c": key, "cs": cs}
        if name == "secPr":
            item["kind"] = "secd"
            return item
        if name == "ctrl":
            inner = only if only is not None else (el[0] if len(el) else None)
            inner_name = _local(inner.tag) if inner is not None else ""
            kind = CTRL_KINDS.get(inner_name, "other")
            item["kind"] = kind
            if inner is None:
                return item
            if kind == "cold":
                item["cols"] = self._column_def(inner)
                self.cols_base[key] = copy.deepcopy(item["cols"])
            elif kind in ("header", "footer"):
                item["apply"] = inner.get("applyPageType", "BOTH")
                item["lists"] = self._lists(inner)
            elif kind in ("footnote", "endnote"):
                item["number"] = _int(inner.get("number"), 1)
                item["lists"] = self._lists(inner)
            elif kind == "autoNum":
                fmt = inner.find(HP + "autoNumFormat")
                g = (lambda k, d="": fmt.get(k, d)) if fmt is not None else (lambda k, d="": d)
                item.update({"numType": inner.get("numType", "PAGE"), "number": _int(inner.get("num"), 1),
                             "format": g("type", "DIGIT"), "prefix": g("prefixChar"), "suffix": g("suffixChar"),
                             "sup": g("supscript") == "1"})
            elif kind == "pageNum":
                item.update({"pos": inner.get("pos", "BOTTOM_CENTER"), "format": inner.get("formatType", "DIGIT"),
                             "sideChar": inner.get("sideChar", ""), "prefix": "", "suffix": ""})
            elif kind == "newNum":
                item.update({"numType": inner.get("numType", "PAGE"), "number": _int(inner.get("num"))})
            elif kind == "pageHiding":
                item["hide"] = {name: inner.get(attr) == "1" for name, attr, _ in secs.HIDE_FIELDS}
            elif kind == "fieldBegin":
                item.update({"name": inner.get("name"), "fieldType": inner.get("type", "")})
                command = self._command(inner)
                if inner.get("type") == "CLICK_HERE":
                    item.update({"dirty": inner.get("dirty") == "1", "guide": field_guide(command),
                                 "memo": marks.command_param(command, "HelpState")})
                elif inner.get("type") == "HYPERLINK":
                    item["target"] = marks.link_target(command)
                elif inner.get("type") == "MEMO":
                    item.update(MEMO.export_hwpx(inner))
                    item["lists"] = self._lists(inner)
                elif inner.get("type") != "MAILMERGE":
                    item["command"] = command  # shown, never written back (교정 부호, see app/marks.py)
            elif kind == "indexMark":
                keys = [inner.find(HP + k) for k in ("firstKey", "secondKey")]
                item.update({"first": (keys[0].text or "") if keys[0] is not None else "",
                             "second": (keys[1].text or "") if keys[1] is not None else ""})
            elif kind == "bookmark":
                item["name"] = inner.get("name", "")
                self.mark_names[key] = item["name"]
            elif kind == "comment":
                item["lists"] = self._lists(inner)
            return item
        target = el
        if name == "switch":  # a chart: hp:case > hp:chart, with hp:default > hp:ole for older readers
            target = next((c for c in el.iter() if _local(c.tag) == "chart"), None)
            if target is None:
                target = next((c for c in el.iter() if _local(c.tag) in ("ole", "pic", "rect")), el)
            name = _local(target.tag)
        kind = OBJECT_KINDS.get(name, "other")
        item["kind"] = kind
        item.update(self._object_common(target))
        if kind == "table":
            item.update(self._table(el))
            self.table_base[key] = table_struct(item)
            self.tprop_base[key] = T2.props_snapshot(item)
        elif kind == "picture":
            img = el.find(HC + "img")
            item["src"] = img.get("binaryItemIDRef") if img is not None else None
            item.update(self._transform(el))
            clip, dim = el.find(HP + "imgClip"), el.find(HP + "imgDim")
            if clip is not None and dim is not None and _int(dim.get("dimwidth")) and _int(dim.get("dimheight")):
                item["imgDim"] = [_int(dim.get("dimwidth")), _int(dim.get("dimheight"))]
                item["crop"] = [_int(clip.get(k)) for k in ("left", "top", "right", "bottom")]
            item.update(PFX.export_hwpx(el))
            self.pic_base[key] = (item["width"], item["height"])
            self.obj_base[key] = OBJ.snapshot(item)
        elif kind == "ole":
            item.update(self._ole_item(target))
            self.pic_base[key] = (item["width"], item["height"])
            self.obj_base[key] = OBJ.snapshot(item)
            if item.get("chart"):
                self.chart_base[key] = copy.deepcopy(item["chart"])
            elif "video" not in item and OO.is_object_key(item.get("src")) and _local(target.tag) == "ole":
                self.ole_base[key] = item["src"]
        elif kind == "equation":
            item["eq"] = EQ.export_hwpx(el)
            self.eq_base[key] = EQ.snapshot(item)
        elif kind in ("dutmal", "compose"):
            item["inline"] = True
            item[kind] = (TX.export_dutmal_hwpx if kind == "dutmal" else TX.export_compose_hwpx)(el)
            self.eq_base[key] = TX.snapshot(item)  # (the equation table also holds 덧말 / 글자 겹침 snapshots)
        elif kind == "form":
            item.update(FORMS.export(FO.form_from_element(target, HP)))
            self.form_base[key] = FORMS.snapshot(item)
        elif kind == "shape":
            lists: list[dict] = []
            item["shape"] = self._shape(el, lists)
            # captions of the objects in a group: not drawn or edited, but their text is exported (export/walk.py)
            inner = [p for child in GRP.descendants(el) for p in child.findall(f"{HP}caption/{HP}subList/{HP}p")]
            if inner:
                item["innerCaptions"] = [self._paragraph(p) for p in inner]
            note = el.find(HP + "shapeComment")
            dropcap = DC.style_of(el.get("dropcapstyle"), note.text if note is not None else None)
            if dropcap and item["shape"].get("text"):
                item["dropcap"] = dropcap
            if note is not None and TW.is_mark(note.text) and (item["shape"].get("text") or item["shape"]["type"] == "textart"):
                item["wm"] = True
            xf = self._transform(el)
            del xf["m"], xf["orig"]  # a shape carries its matrix in ``shape.m``
            item.update(xf)
            if lists:
                item["lists"] = lists
            self.pic_base[key] = (item["width"], item["height"])
            self.obj_base[key] = OBJ.snapshot(item)
            if item["shape"]["type"] in OBJ.DRAWN:
                item["oid"] = _int(el.get("id"))  # connect lines refer to it
        cap = target.find(HP + "caption")  # (of a chart: inside its hp:switch)
        sub = cap.find(HP + "subList") if cap is not None else None
        if sub is not None:
            lists = item.setdefault("lists", [])
            item["caption"] = {"side": cap.get("side", "BOTTOM"), "width": _int(cap.get("width"), 8504),
                               "gap": _int(cap.get("gap"), 850), "list": len(lists)}
            lists.append({"key": self.reg.key(sub), "caption": True, "vAlign": sub.get("vertAlign", "TOP"),
                          "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]})
        if kind in ("picture", "shape", "table", "equation", "ole"):
            self.cap_base[key] = OBJ.caption_sig(item)
        return item

    @staticmethod
    def _transform(el: ET.Element) -> dict:
        """angle, flips, the size before rotation (``cur``) and the matrix into the box of a picture or shape."""
        rot, flip, cur, org = (el.find(HP + k) for k in ("rotationInfo", "flip", "curSz", "orgSz"))
        sz = el.find(HP + "sz")
        cw, ch = (_int(cur.get("width")), _int(cur.get("height"))) if cur is not None else (0, 0)
        ow, oh = (_int(org.get("width")), _int(org.get("height"))) if org is not None else (0, 0)
        # a zero side (a straight line) falls back to the original size, then the box, side by side as in hwp5_model
        if not (cw and ch):
            bw, bh = (_int(sz.get("width")), _int(sz.get("height"))) if sz is not None else (0, 0)
            cw, ch = cw or ow or bw, ch or oh or bh
        m = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        info = el.find(HP + "renderingInfo")
        if info is not None and len(info):
            m = _matrix(info[0])
            for mat in list(info)[1:]:
                m = mat_mul(m, _matrix(mat))
        return {"angle": _int(rot.get("angle")) % 360 if rot is not None else 0,
                "flipH": flip is not None and flip.get("horizontal") == "1",
                "flipV": flip is not None and flip.get("vertical") == "1",
                "cur": [cw, ch], "orig": [ow or cw, oh or ch], "m": m}

    @staticmethod
    def _command(field: ET.Element) -> str:
        for param in field.iter(HP + "stringParam"):
            if param.get("name") == "Command":
                return param.text or ""
        return ""

    def _apply_fields(self, pj: dict) -> bool:
        """Write back what the editor changed in the fields and bookmarks of a paragraph (app/marks.py)."""
        changed = False
        for it in pj["items"]:
            if "c" not in it or it.get("kind") not in ("fieldBegin", "bookmark", "indexMark"):
                continue
            changed |= marks.hwpx_edit(self, it, self.reg.get(it["c"]))
        return changed

    def _shape(self, el: ET.Element, lists: list[dict]) -> dict:
        """Geometry of a drawing object in its own (original size) coordinates,
        the matrix that maps them into the object's box, line, fill, text."""
        name = _local(el.tag)
        org = el.find(HP + "orgSz")
        cur = el.find(HP + "curSz")
        ow = _int(org.get("width")) if org is not None else 0
        oh = _int(org.get("height")) if org is not None else 0
        if not ow and cur is not None:
            ow, oh = _int(cur.get("width")), _int(cur.get("height"))
        m = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
        info = el.find(HP + "renderingInfo")
        if info is not None:
            mats = list(info)
            if mats:
                m = _matrix(mats[0])
                for mat in mats[1:]:
                    m = mat_mul(m, _matrix(mat))
        shape: dict = {"type": name, "orig": [ow, oh], "m": m}
        ls = el.find(HP + "lineShape")
        if ls is not None and ls.get("style", "SOLID") != "NONE" and _int(ls.get("width"), 1) >= 0:
            shape["line"] = {"color": _color(ls.get("color")) or "#000000", "width": _int(ls.get("width"), 33),
                             "style": ls.get("style", "SOLID"), **LE.from_element(ls)}
        fill = _fill_brush(el.find(HC + "fillBrush"))
        if fill:
            shape["fill"] = fill
        shadow = SX.shadow_from_element(el.find(HP + "shadow"))
        if shadow:
            shape["shadow"] = shadow

        def pt(tag: str) -> list[int]:
            e = el.find(HC + tag)
            return [_int(e.get("x")), _int(e.get("y"))] if e is not None else [0, 0]

        if name == "rect":
            xs = [pt(f"pt{k}") for k in range(4)]
            shape["box"] = [min(p[0] for p in xs), min(p[1] for p in xs), max(p[0] for p in xs), max(p[1] for p in xs)]
            if not shape["box"][2] and not shape["box"][3]:
                shape["box"] = [0, 0, ow, oh]
            shape["radius"] = _int(el.get("ratio"))
        elif name in ("ellipse", "arc"):
            c, a1, a2 = pt("center"), pt("ax1"), pt("ax2")
            rx = ((a1[0] - c[0]) ** 2 + (a1[1] - c[1]) ** 2) ** 0.5
            ry = ((a2[0] - c[0]) ** 2 + (a2[1] - c[1]) ** 2) ** 0.5
            shape["ellipse"] = [c[0], c[1], rx or ow / 2, ry or oh / 2] if c != [0, 0] or rx else [ow / 2, oh / 2, ow / 2, oh / 2]
            if name == "arc":
                shape["arcType"] = el.get("type", "NORMAL")
                shape["arc"] = [*c, *a1, *a2]
        elif name == "line":
            shape["points"] = [pt("startPt"), pt("endPt")]
        elif name == "connectLine":
            shape.update(SX.connect_from_element(el))
        elif name == "textart":
            ta = SX.textart_from_element(el)
            ta["pts"] = ta["pts"] or SX.textart_corners(ta["textShape"], ow, oh)
            shape["textart"] = ta
        elif name == "polygon":
            shape["points"] = [[_int(e.get("x")), _int(e.get("y"))] for e in el.findall(HC + "pt")]
            shape["closed"] = True
        elif name == "curve":
            points: list[list[int]] = []
            segs: list[int] = []
            for seg in el.findall(HP + "seg"):
                if not points:
                    points.append([_int(seg.get("x1")), _int(seg.get("y1"))])
                points.append([_int(seg.get("x2")), _int(seg.get("y2"))])
                segs.append(0 if seg.get("type") == "LINE" else 1)
            shape["points"] = points
            shape["segs"] = segs
        elif name == "container":
            shape["children"] = [self._shape(c, lists) for c in el if _local(c.tag) in SHAPE_TAGS]
        elif name == "pic":
            img = el.find(HC + "img")
            shape["src"] = img.get("binaryItemIDRef") if img is not None else None
            clip, dim = el.find(HP + "imgClip"), el.find(HP + "imgDim")
            if clip is not None and dim is not None and _int(dim.get("dimwidth")) and _int(dim.get("dimheight")):
                shape["imgDim"] = [_int(dim.get("dimwidth")), _int(dim.get("dimheight"))]
                shape["crop"] = [_int(clip.get(k)) for k in ("left", "top", "right", "bottom")]
        dt = el.find(HP + "drawText")
        sub = dt.find(HP + "subList") if dt is not None else None
        if sub is not None:
            tm = dt.find(HP + "textMargin")
            shape["text"] = {"list": len(lists),
                             "margin": [_int(tm.get(k)) if tm is not None else 283 for k in ("left", "right", "top", "bottom")]}
            link, nxt = _int(sub.get("linkListIDRef")), _int(sub.get("linkListNextIDRef"))
            if link or nxt:  # a linked text box (글상자 연결) [관찰: app/objects.py, link_attrs]
                shape["text"]["link"] = {"id": link, "next": nxt}
            lists.append({"key": self.reg.key(sub), "vAlign": sub.get("vertAlign", "TOP"), **self._text_dir(sub),
                          "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]})
        return shape

    @staticmethod
    def _object_common(el: ET.Element) -> dict:
        sz = el.find(HP + "sz")
        pos = el.find(HP + "pos")
        out = el.find(HP + "outMargin")
        g = (lambda e, k, d="0": e.get(k, d) if e is not None else d)
        width, height = _int(g(sz, "width")), _int(g(sz, "height"))
        if not width:
            cur = el.find(HP + "curSz")
            width, height = _int(g(cur, "width")), _int(g(cur, "height"))
        locks = {}
        if el.get("lock") == "1":
            locks["locked"] = True
        if g(sz, "protect") == "1":
            locks["sizeLocked"] = True
        return {
            **locks,
            "inline": g(pos, "treatAsChar") == "1", "width": width, "height": height,
            "zOrder": _int(el.get("zOrder")),
            "pos": {"vertRelTo": g(pos, "vertRelTo", "PARA"), "vertAlign": g(pos, "vertAlign", "TOP"),
                    "horzRelTo": g(pos, "horzRelTo", "COLUMN"), "horzAlign": g(pos, "horzAlign", "LEFT"),
                    "vertOffset": _s32(g(pos, "vertOffset")), "horzOffset": _s32(g(pos, "horzOffset")),
                    "flowWithText": g(pos, "flowWithText") == "1", "allowOverlap": g(pos, "allowOverlap") == "1",
                    "textWrap": el.get("textWrap", "TOP_AND_BOTTOM"), "textFlow": el.get("textFlow", "BOTH_SIDES")},
            "outMargin": [_int(g(out, k)) for k in ("left", "right", "top", "bottom")],
        }

    @staticmethod
    def _text_dir(sub: ET.Element) -> dict:
        """{"textDir": ...} of a vertical list (세로쓰기), {} of a horizontal one."""
        value = sub.get("textDirection", "HORIZONTAL")
        return {"textDir": value} if value in ("VERTICAL", "VERTICALALL") else {}

    def _lists(self, holder: ET.Element) -> list[dict]:
        out = []
        for sub in holder.findall(HP + "subList"):
            entry = {"key": self.reg.key(sub), "vAlign": sub.get("vertAlign", "TOP"),
                     "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]}
            if sub.get("textWidth"):
                entry["width"], entry["height"] = _int(sub.get("textWidth")), _int(sub.get("textHeight"))
            out.append(entry)
        return out

    def _table(self, tbl: ET.Element) -> dict:
        inner = tbl.find(HP + "inMargin")
        cells = []
        for tr in tbl.findall(HP + "tr"):
            for tc in tr.findall(HP + "tc"):
                sub = tc.find(HP + "subList")
                if sub is None:
                    continue
                addr, span, size, margin = (tc.find(HP + k) for k in ("cellAddr", "cellSpan", "cellSz", "cellMargin"))
                g = (lambda e, k, d=0: _int(e.get(k), d) if e is not None else d)
                cells.append({
                    "key": self.reg.key(sub), "row": g(addr, "rowAddr"), "col": g(addr, "colAddr"),
                    "rowSpan": g(span, "rowSpan", 1), "colSpan": g(span, "colSpan", 1),
                    "width": g(size, "width"), "height": g(size, "height"),
                    "margin": [g(margin, k) for k in ("left", "right", "top", "bottom")]
                    if tc.get("hasMargin") == "1" else None,
                    "borderFill": _int(tc.get("borderFillIDRef"), 1), "vAlign": sub.get("vertAlign", "TOP"),
                    **self._text_dir(sub),
                    "header": tc.get("header") == "1", "protect": tc.get("protect") == "1",
                    "oneLine": sub.get("lineWrap") == "SQUEEZE", "name": tc.get("name", ""),
                    "paragraphs": [self._paragraph(p) for p in sub.findall(HP + "p")]})
        zones = [(*(_int(z.get(k), -1) for k in ZONE_ATTRS), _int(z.get("borderFillIDRef"), 1))
                 for z in tbl.findall(HP + "cellzoneList/" + HP + "cellzone")]
        self.zone_next = CZ.mark(cells, zones, self.zone_next)
        tid = _int(tbl.get("id"))
        return {**({"tid": tid} if 1 <= tid <= 0xFFFFFFFF else {}),
                "rows": _int(tbl.get("rowCnt")), "cols": _int(tbl.get("colCnt")),
                "cellSpacing": _int(tbl.get("cellSpacing")),
                "inMargin": [_int(inner.get(k)) if inner is not None else 0 for k in ("left", "right", "top", "bottom")],
                "borderFill": _int(tbl.get("borderFillIDRef"), 1), "pageBreak": tbl.get("pageBreak", "CELL"),
                "repeatHeader": tbl.get("repeatHeader") == "1", "lists": cells}

    # -- binaries --

    def binary(self, key: str) -> tuple[bytes, str]:
        up = self.uploads.any(key)
        if up is not None:
            return up.data, up.media_type
        if key.startswith("ole~"):  # the picture of an OLE object (app/ole.py)
            data = self._ole_bytes(key[4:])
            if data is None:
                raise KeyError(key)
            return OLE.view(data)
        for item in self.file.package.manifest():
            if item.id == key and item.href in self.file.package:
                media = item.media_type or "application/octet-stream"
                if VID.is_video_name(item.href):  # a video is served with a video type whatever the manifest says
                    media = VID.mime_of(item.href, item.media_type)
                return self.file.package.read(item.href), media
        raise KeyError(key)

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
        check_unique_keys(model)
        check_furniture(model)
        marks.check_model(model, self.mark_names)
        secs.check_model(model, self.page_base, getattr(self, "bare_sections", frozenset()))
        MP.check_model(model, "hwpx")
        NOTES.check_model(model, self.note_base)
        for k, s in enumerate(model["sections"]):
            if "lineNumbers" in s:
                try:
                    LN.check(s["lineNumbers"])
                except ValueError as exc:
                    raise EditError(f"section {k + 1}: {exc}") from None
        secs.check_refs(model, self, lambda o: isinstance(o, ET.Element) and o.tag == HP + "secPr",
                        lambda o: isinstance(o, ET.Element) and (o.tag == HP + "colPr" or o.find(HP + "colPr") is not None))
        sections = self.file.sections
        keys = secs.assign_keys(self, len(sections))
        plan = secs.plan_sections(keys, model["sections"])
        reflow = COLS.first_changed(model, self.cols_base)
        self._add_definitions(model)
        self._add_border_fills(model)
        self._add_tab_defs(model)
        docinfo.hwpx_apply(self.file, model.get("meta"), self.meta_base)
        scriptmodel.apply(self, self.file.package, model)
        self._add_shapes(model)
        self._add_track(model)
        self.char_ids = {_int(cp.get("id")) for cp in self._ref("charProperties")}
        self.para_ids = {_int(pp.get("id")) for pp in self._ref("paraProperties")}
        self.border_ids = {_int(bf.get("id")) for bf in self._ref("borderFills")}
        style_plan = styles.plan_styles(model, self.styles(), self.para_ids, self.char_ids)
        if style_plan is not None:
            styles.hwpx_apply_styles(self, style_plan)
        self.style_ids = {_int(st.get("id")) for st in self._ref("styles")} - (style_plan.deleted if style_plan else set())
        # sections made in the editor become new parts (after the section before them)
        final: list[Section] = []
        new_keys: list[str] = []
        added: list[str] = []
        try:
            for index, sec in zip(plan, model["sections"]):
                if index is None:
                    before = final[-1].name if final else None
                    name = secs.hwpx_new_section(self, final[-1].name if final else sections[0].name, before)
                    added.append(name)
                    final.append(Section(self.file, name))
                    new_keys.append(secs.new_key(self))
                    self.created[str(sec["tmp"])] = new_keys[-1]
                else:
                    final.append(sections[index])
                    new_keys.append(keys[index])
            for si, (section, sec) in enumerate(zip(final, model["sections"])):
                # a section that came without any paragraph stays without one
                if (sec["paragraphs"] or section.root.find(HP + "p") is not None) \
                        and self._apply_container(section.root, sec["paragraphs"]):
                    self.file.package.mark_dirty(section.name)
                    self.file._sections_changed = True
                if si in reflow:  # a column definition changed: 한글 lays the paragraphs from there out again
                    for p in section.root.findall(HP + "p")[reflow[si]:]:
                        for cache in p.findall(HP + "linesegarray"):
                            p.remove(cache)
                    self.file.package.mark_dirty(section.name)
                if "page" in sec and secs.hwpx_write_page(section.root, sec["page"], self.page_base.get(new_keys[si])):
                    self.file.package.mark_dirty(section.name)
                if "grid" in sec and secs.hwpx_write_grid(section.root, sec["grid"]):
                    # 줄/글자 격자 changed: 한글 lays every paragraph of the section out again
                    for p in section.root.findall(HP + "p"):
                        for cache in p.findall(HP + "linesegarray"):
                            p.remove(cache)
                    self.file.package.mark_dirty(section.name)
                    self.file._sections_changed = True
                if "textDir" in sec and secs.hwpx_write_text_dir(section.root, sec):
                    # 글자 방향 changed: every paragraph of the section is laid out again
                    for p in section.root.findall(HP + "p"):
                        for cache in p.findall(HP + "linesegarray"):
                            p.remove(cache)
                    self.file.package.mark_dirty(section.name)
                    self.file._sections_changed = True
                if "pageBorder" in sec and styles.hwpx_write_page_borders(
                        secs.hwpx_sec_pr(section.root), sec["pageBorder"], self.border_ids):
                    self.file.package.mark_dirty(section.name)
                page = sec.get("page") or self.page_base.get(new_keys[si]) or {}
                if MP.hwpx_apply(self, section, sec, page):
                    self.file.package.mark_dirty(section.name)
                if NOTES.hwpx_apply(section.root, sec, self.note_base.get(new_keys[si])):
                    self.file.package.mark_dirty(section.name)
                if NOTES.hwpx_start(section.root, sec):
                    self.file.package.mark_dirty(section.name)
                # a section without the key keeps what it has, unless the file had a setting that was undone
                lines = sec.get("lineNumbers") or (LN.OFF if new_keys[si] in self.line_base else None)
                if lines and LN.write(secs.hwpx_sec_pr(section.root), lines):
                    self.file.package.mark_dirty(section.name)
                    self.file._sections_changed = True
            if style_plan is not None:
                self._finish_styles(style_plan, final)
        except Exception:
            MP.hwpx_rollback(self)
            for name in added:  # no half-made sections stay behind
                secs.hwpx_drop_section(self, name)
            raise
        MP.hwpx_finish(self)
        self._prune_track()
        if added:
            self.file._sections_changed = True
        self.sec_keys = new_keys

    def _finish_styles(self, plan, final: list) -> None:
        """Remove deleted styles and renumber (the paragraphs of every part, also unchanged ones)."""
        if plan.deleted:
            self.style_map = dict(plan.map)
        if not plan.deleted & set(range(plan.count_old)) and not plan.renumbers:
            styles.hwpx_set_count(self)
            return
        pkg = self.file.package
        names = [s.name for s in final]
        for name in pkg.names():
            if (name.startswith("Contents/") and name.endswith(".xml") and name != "Contents/header.xml"
                    and name not in names):
                names.append(name)
        roots = []
        for name in names:
            before = ET.tostring(pkg.xml(name).root)
            roots.append(pkg.xml(name).root)
            styles.hwpx_renumber_part(pkg.xml(name).root, plan)
            if ET.tostring(pkg.xml(name).root) != before:
                pkg.mark_dirty(name)
                if name in [s.name for s in final]:
                    self.file._sections_changed = True
        styles.hwpx_renumber(self, plan)

    # -- new bullets and numberings --

    @staticmethod
    def _set_head(el: ET.Element, h: dict) -> None:
        """Write the head fields of ``h`` (app/numbering.py) onto a ``hh:paraHead``."""
        el.set("align", h["align"])
        el.set("useInstWidth", "1" if h["useInstWidth"] else "0")
        el.set("autoIndent", "1" if h["autoIndent"] else "0")
        el.set("widthAdjust", str(h["widthAdjust"]))
        el.set("textOffsetType", "PERCENT" if h["textOffsetPercent"] else "HWPUNIT")
        el.set("textOffset", str(h["textOffset"]))
        el.set("charPrIDRef", "4294967295" if h["charShape"] is None else str(h["charShape"]))

    def _stored_sources(self, entries: Any) -> Any:
        """The bullets with the pictures stored by an earlier save named as the package names them (the client keeps
        the upload id it was given)."""
        if not isinstance(entries, dict):
            return entries
        return {k: ({**e, "src": self.upload_items[e["src"]]} if isinstance(e, dict) and e.get("src") in self.upload_items else e)
                for k, e in entries.items()}

    def _bullet_image(self, src: str) -> str:
        """The manifest id of the image of a picture bullet: an upload is stored, anything else must be an image the
        package already has."""
        up = self.uploads.get(src)
        if up is not None:
            item = self.upload_items.get(up.id)
            if item is None:
                item = self.upload_items[up.id] = self.file._add_binary(up.data, up.format, up.media_type)
            return item
        for item in self.file.package.manifest():
            if item.id == src and item.href in self.file.package and (item.media_type or "").startswith("image/"):
                return src
        raise EditError(f"the picture bullet refers to an image the document does not have: {src!r}")

    def _write_bullet(self, el: ET.Element, d: dict) -> None:
        el.set("char", d["char"])
        if d["checkedChar"]:
            el.set("checkedChar", d["checkedChar"])
        elif "checkedChar" in el.attrib:
            del el.attrib["checkedChar"]
        img = el.find(HC + "img")
        if d["src"]:
            el.set("useImage", "1")
            ref = self._bullet_image(d["src"])
            if img is None:
                img = ET.Element(HC + "img", {"binaryItemIDRef": ref, "bright": "0", "contrast": "0", "effect": "REAL_PIC", "alpha": "0"})
                el.insert(0, img)
            else:
                img.set("binaryItemIDRef", ref)
        else:
            el.set("useImage", "0")
            if img is not None:
                el.remove(img)
        head = el.find(HH + "paraHead")
        if head is None:
            head = ET.SubElement(el, HH + "paraHead", {"level": "0", "numFormat": "DIGIT", "checkable": "0"})
        self._set_head(head, d)

    def _edit_numbering(self, el: ET.Element, d: dict) -> None:
        el.set("start", str(d["start"]))
        heads = {_int(h.get("level"), k + 1): h for k, h in enumerate(el.findall(HH + "paraHead"))}
        for h in d["levels"]:
            head = heads[h["level"]]
            head.set("start", str(h["start"]))
            head.set("numFormat", h["numFormat"])
            head.text = h["format"] or None
            self._set_head(head, h)

    def _add_definitions(self, model: dict) -> None:
        header = self.file._header()
        ref = header.ref_list
        ids = {}
        # character shapes the saved document will have (a number or bullet may point at a new one)
        box = ref.find(HH + "charProperties")
        chars = max(len(box.findall(HH + "charPr")) if box is not None else 0, len(model.get("charShapes") or []))
        current = {"numbering": self.numberings(), "bullet": self.bullets()}
        for kind, tag, child in (("numbering", "numberings", "numbering"), ("bullet", "bullets", "bullet")):
            container = ref.find(HH + tag)
            items = container.findall(HH + child) if container is not None else []
            have = {_int(el.get("id")) for el in items}
            edited, added = NUM.plan(self._stored_sources(model.get(tag)), current[kind], kind, chars)
            for el in items:
                d = edited.get(_int(el.get("id")))
                if d is None:
                    continue
                if kind == "bullet":
                    self._write_bullet(el, d)
                else:
                    self._edit_numbering(el, d)
                header._dirty()
            if added and container is None:
                container = ET.Element(HH + tag, {"itemCnt": "0"})
                # refList order: ... tabProperties, numberings, bullets, paraProperties ...
                later = ("bullets", "paraProperties") if tag == "numberings" else ("paraProperties",)
                index = next((i for i, c in enumerate(ref) if c.tag in {HH + t for t in later}), len(ref))
                ref.insert(index, container)
            for d in added:
                if kind == "bullet":
                    el = ET.Element(HH + "bullet", {"id": str(d["id"]), "char": d["char"], "useImage": "0"})
                    ET.SubElement(el, HH + "paraHead", {"level": "0", "numFormat": "DIGIT", "checkable": "0"})
                    self._write_bullet(el, d)
                else:
                    heads = tuple(ParaHead(h["level"], h["numFormat"], h["format"] or None, start=h["start"],
                                           checkable=h["numFormat"].startswith("CIRCLED")) for h in d["levels"])
                    el = _to_et(Numbering(start=d["start"], heads=heads).to_element(d["id"]))
                    for head, h in zip(el.findall(HH + "paraHead"), d["levels"]):
                        self._set_head(head, h)
                container.append(el)
                have.add(d["id"])
            if added:
                container.set("itemCnt", str(len(container.findall(HH + child))))
                header._dirty()
            ids[kind] = have
        self._ref_ids = ids

    # -- new character / paragraph shapes --

    def _add_shapes(self, model: dict) -> None:
        header = self.file._header()
        for kind, tag, child in (("char", "charProperties", "charPr"), ("para", "paraProperties", "paraPr")):
            container = header._container(tag)
            by_id = {_int(el.get("id")): el for el in container.findall(HH + child)}
            count = max(by_id) + 1 if by_id else 0
            added = new_shapes(model.get("charShapes" if kind == "char" else "paraShapes"), count, kind)
            if kind == "para":
                check_heading_refs(added, self._ref_ids["numbering"], self._ref_ids["bullet"])
            check_border_refs(added, {_int(b.get("id")) for b in header._container("borderFills")}, kind)
            if kind == "para":
                check_tab_refs(added, len(header._container("tabProperties").findall(HH + "tabPr")))
            for new_id, base, changes in added:
                # ids missing from the document were shown as the first shape (see char_shapes)
                el = copy.deepcopy(by_id.get(base, next(iter(by_id.values()))))
                el.set("id", str(new_id))
                if kind == "char":
                    self._set_char(el, changes)
                else:
                    self._set_para(el, changes)
                container.append(el)
                by_id[new_id] = el
            if added:
                container.set("itemCnt", str(len(container.findall(HH + child))))
                header._dirty()

    def _add_tab_defs(self, model: dict) -> None:
        header = self.file._header()
        container = header._container("tabProperties")
        have = container.findall(HH + "tabPr")
        ids = {_int(el.get("id")) for el in have}
        added = new_tab_defs(model.get("tabDefs"), max(ids, default=-1) + 1)
        for new_id, d in added:
            el = ET.SubElement(container, HH + "tabPr", {"id": str(new_id), "autoTabLeft": "1" if d["autoLeft"] else "0",
                                                         "autoTabRight": "1" if d["autoRight"] else "0"})
            if d["tabs"]:
                # 한글 keeps each stop twice: the unit-based value in the HwpUnitChar case, the binary (doubled) one in the default
                switch = ET.SubElement(el, HP + "switch")
                case = ET.SubElement(switch, HP + "case", {HP + "required-namespace": ns.HWPUNITCHAR})
                default = ET.SubElement(switch, HP + "default")
                for t in d["tabs"]:
                    ET.SubElement(case, HH + "tabItem", {"pos": str(t["pos"]), "type": t["type"], "leader": t["leader"],
                                                         "unit": "HWPUNIT"})
                    ET.SubElement(default, HH + "tabItem", {"pos": str(t["pos"] * 2), "type": t["type"], "leader": t["leader"]})
        if added:
            container.set("itemCnt", str(len(container.findall(HH + "tabPr"))))
            header._dirty()

    def _add_border_fills(self, model: dict) -> None:
        header = self.file._header()
        container = header._container("borderFills")
        by_id = {_int(el.get("id")): el for el in container.findall(HH + "borderFill")}
        added = new_border_fills(model.get("borderFills"), max(by_id, default=0))
        for new_id, base, entry in added:
            el = copy.deepcopy(by_id[base])
            el.set("id", str(new_id))
            for side, tag in (("left", "leftBorder"), ("right", "rightBorder"), ("top", "topBorder"),
                              ("bottom", "bottomBorder"), ("diagonal", "diagonal")):
                line = el.find(HH + tag)
                if line is None:
                    line = ET.SubElement(el, HH + tag)
                s = entry["sides"][side]
                line.set("type", s["type"])
                line.set("width", f"{s['width']:g} mm")
                line.set("color", s["color"])
            if entry.get("diag") is not None:
                for tag, on in (("slash", entry["diag"].get("slash", False)), ("backSlash", entry["diag"].get("backSlash", False))):
                    node = el.find(HH + tag)
                    if node is None:
                        node = ET.Element(HH + tag, {"Crooked": "0", "isCounter": "0"})
                        el.insert(0 if tag == "slash" else min(1, len(el)), node)
                    node.set("type", "CENTER" if on else "NONE")
            for brush in el.findall(HC + "fillBrush"):
                el.remove(brush)
            if entry.get("fill") or entry.get("image"):
                brush = ET.SubElement(el, HC + "fillBrush")
                if entry.get("fill"):
                    ET.SubElement(brush, HC + "winBrush", {"faceColor": entry["fill"], "hatchColor": "#999999", "alpha": "0"})
                if entry.get("image"):
                    image = check_fill_image(entry["image"])
                    img_brush = ET.SubElement(brush, HC + "imgBrush", {"mode": image["mode"]})
                    ET.SubElement(img_brush, HC + "img", {"binaryItemIDRef": self._bullet_image(image["src"]), "bright": str(image["bright"]),
                                                          "contrast": str(image["contrast"]), "effect": image["effect"], "alpha": "0"})
            container.append(el)
            by_id[new_id] = el
        if added:
            container.set("itemCnt", str(len(container.findall(HH + "borderFill"))))
            header._dirty()

    def _font_id(self, lang: int, face: str) -> int:
        header = self.file._header()
        for fontface in header._container("fontfaces").findall(HH + "fontface"):
            if fontface.get("lang", "").lower() != LANGS[lang]:
                continue
            fonts = fontface.findall(HH + "font")
            for font in fonts:
                if font.get("face") == face:
                    return _int(font.get("id"))
            new_id = max((_int(f.get("id")) for f in fonts), default=-1) + 1
            fontface.append(_to_et(Font(face).to_element(new_id)))
            fontface.set("fontCnt", str(len(fonts) + 1))
            header._dirty()
            return new_id
        raise EditError(f"the document has no {LANGS[lang]} font list")

    def _set_char(self, el: ET.Element, changes: dict) -> None:
        def child(name: str, create: bool = False, attrs: dict | None = None) -> ET.Element | None:
            found = el.find(HH + name)
            if found is None and create:
                found = ET.Element(HH + name, attrs or {})
                rank = _CHAR_PR_ORDER.index(name)
                index = len(el)
                for i, c in enumerate(el):
                    local = _local(c.tag)
                    if local in _CHAR_PR_ORDER and _CHAR_PR_ORDER.index(local) > rank:
                        index = i
                        break
                el.insert(index, found)
            return found

        def flag(name: str, on: bool) -> None:
            if on:
                child(name, create=True)
            elif child(name) is not None:
                el.remove(child(name))

        for key, value in changes.items():
            if key == "size":
                el.set("height", str(value))
            elif key == "color":
                el.set("textColor", value.upper())
            elif key == "shade":
                el.set("shadeColor", value.upper() if value else "none")
            elif key == "borderFill":
                el.set("borderFillIDRef", str(value))
            elif key in ("bold", "italic"):
                flag(key, value)
            elif key == "sup":
                flag("supscript", value)
            elif key == "sub":
                flag("subscript", value)
            elif key in ("underline", "underlineColor", "underlineShape"):
                u = child("underline", create=True, attrs={"type": "NONE", "shape": "SOLID", "color": "#000000"})
                if key == "underline":
                    u.set("type", value)
                    u.attrib.setdefault("shape", "SOLID")
                elif key == "underlineShape":
                    u.set("shape", value)
                else:
                    u.set("color", value.upper())
            elif key in ("strike", "strikeShape", "strikeColor"):
                st = child("strikeout", create=True, attrs={"shape": "NONE", "color": "#000000"})
                if key == "strikeColor":
                    st.set("color", value.upper())
                    continue
                if key == "strikeShape" and "strike" in changes:
                    continue  # set together with the flag below
                was = st.get("shape", "NONE")
                on = changes["strike"] if "strike" in changes else was not in ("NONE", "3D")
                shape = changes.get("strikeShape") or (was if was not in ("NONE", "3D") else "SOLID")
                st.set("shape", shape if on else "NONE")
            elif key in ("ratio", "spacing", "relSize", "offset"):
                holder = child({"relSize": "relSz"}.get(key, key), create=True)
                for attr, v in zip(_LANG_ATTRS, value):
                    holder.set(attr, str(v))
            elif key == "faces":
                ref = child("fontRef", create=True)
                for k, (attr, face) in enumerate(zip(_LANG_ATTRS, value)):
                    ref.set(attr, str(self._font_id(k, face)))
            elif key == "outline":
                o = child("outline", create=True, attrs={"type": "NONE"})
                o.set("type", value)
            elif key in ("shadow", "shadowColor", "shadowX", "shadowY"):
                sh = child("shadow", create=True, attrs={"type": "NONE", "color": "#B2B2B2", "offsetX": "10", "offsetY": "10"})
                if key == "shadow":
                    sh.set("type", value)
                elif key == "shadowColor":
                    sh.set("color", value.upper())
                else:
                    sh.set("offsetX" if key == "shadowX" else "offsetY", str(value))
            elif key in ("emboss", "engrave"):
                flag(key, value)
            elif key == "symMark":
                el.set("symMark", value)
            elif key in ("useFontSpace", "useKerning"):
                el.set(key, "1" if value else "0")

    @staticmethod
    def _set_para(el: ET.Element, changes: dict) -> None:
        # inside hp:switch the HwpUnitChar case holds HWPUNIT, the default branch
        # (and a bare element) doubled values
        cases = {id(x) for case in el.iter(HP + "case") for x in case.iter()}
        if "align" in changes:
            align = el.find(HH + "align")
            if align is None:
                align = ET.Element(HH + "align", {"horizontal": "JUSTIFY", "vertical": "BASELINE"})
                el.insert(0, align)
            align.set("horizontal", changes["align"])
        if "vAlign" in changes:
            align = el.find(HH + "align")
            if align is None:
                align = ET.Element(HH + "align", {"horizontal": "JUSTIFY", "vertical": "BASELINE"})
                el.insert(0, align)
            align.set("vertical", changes["vAlign"])
        if "condense" in changes:
            el.set("condense", str(changes["condense"]))
        if "snapToGrid" in changes:
            el.set("snapToGrid", "1" if changes["snapToGrid"] else "0")
        if "tabDef" in changes:
            el.set("tabPrIDRef", str(changes["tabDef"]))
        brk_keys = {"breakLatin": "breakLatinWord", "breakNonLatin": "breakNonLatinWord", "widowOrphan": "widowOrphan",
                    "keepWithNext": "keepWithNext", "keepLines": "keepLines", "pageBreakBefore": "pageBreakBefore",
                    "lineWrap": "lineWrap"}
        if set(brk_keys) & set(changes):
            brk = el.find(HH + "breakSetting")
            if brk is None:
                brk = ET.Element(HH + "breakSetting", {"breakLatinWord": "KEEP_WORD", "breakNonLatinWord": "KEEP_WORD",
                                                       "widowOrphan": "0", "keepWithNext": "0", "keepLines": "0",
                                                       "pageBreakBefore": "0", "lineWrap": "BREAK"})
                at = 1 + sum(1 for c in el[:2] if c.tag in (HH + "align", HH + "heading"))
                el.insert(min(at, len(el)), brk)
            for key, attr in brk_keys.items():
                if key in changes:
                    v = changes[key]
                    brk.set(attr, ("1" if v else "0") if isinstance(v, bool) else v)
        if "heading" in changes:
            h = changes["heading"]
            headings = list(el.iter(HH + "heading"))
            if not headings:
                at = 1 if el.find(HH + "align") is not None else 0
                el.insert(at, ET.Element(HH + "heading", {"type": "NONE", "idRef": "0", "level": "0"}))
                headings = [el.find(HH + "heading")]
            for heading in headings:
                heading.set("type", h["type"])
                heading.set("idRef", str(h["id"]))
                heading.set("level", str(h["level"]))
        if {"borderFill", "borderOffset", "borderConnect"} & set(changes):
            border = el.find(HH + "border")
            if border is None:
                border = ET.SubElement(el, HH + "border", {"borderFillIDRef": "2", "offsetLeft": "0", "offsetRight": "0",
                                                           "offsetTop": "0", "offsetBottom": "0", "connect": "0",
                                                           "ignoreMargin": "0"})
            if "borderFill" in changes:
                border.set("borderFillIDRef", str(changes["borderFill"]))
            if "borderOffset" in changes:
                for attr, v in zip(("offsetLeft", "offsetRight", "offsetTop", "offsetBottom"), changes["borderOffset"]):
                    border.set(attr, str(v))
            if "borderConnect" in changes:
                border.set("connect", "1" if changes["borderConnect"] else "0")
        if "tabDef" in changes:
            el.set("tabPrIDRef", str(changes["tabDef"]))
        names = {"left": "left", "right": "right", "indent": "intent", "before": "prev", "after": "next"}
        for margin in el.iter(HH + "margin"):
            factor = 1 if id(margin) in cases else 2
            for key, local in names.items():
                if key in changes:
                    item = margin.find(HC + local)
                    if item is None:
                        item = ET.SubElement(margin, HC + local, {"value": "0", "unit": "HWPUNIT"})
                    item.set("value", str(changes[key] * factor))
        if "lineType" in changes or "lineValue" in changes:
            for spacing in el.iter(HH + "lineSpacing"):
                kind = changes.get("lineType", spacing.get("type", "PERCENT"))
                factor = 1 if id(spacing) in cases or kind == "PERCENT" else 2
                spacing.set("type", kind)
                if "lineValue" in changes:
                    spacing.set("value", str(changes["lineValue"] * factor))

    def _apply_container(self, container: ET.Element, paragraphs: list[dict]) -> bool:
        if not paragraphs:
            raise EditError("a paragraph list needs at least one paragraph")
        old = [c for c in container if c.tag == HP + "p"]
        new = []
        changed = False
        for pj in paragraphs:
            el = self.reg.get(pj["key"]) if pj.get("key") else None
            if el is not None and (not isinstance(el, ET.Element) or el.tag != HP + "p"):
                raise EditError(f"{pj['key']} is not a paragraph")
            if el is None:
                template = old[0] if old else None
                el = ET.Element(HP + "p", {"id": "0", "paraPrIDRef": "0", "styleIDRef": "0", "pageBreak": "0",
                                           "columnBreak": "0", "merged": "0"})
                if template is not None and template.get("merged") is None:
                    del el.attrib["merged"]
                self._rebuild(el, pj)
                if pj.get("tmp"):
                    self.created[str(pj["tmp"])] = self.reg.key(el)
                changed = True
            elif shallow(pj) != self.baseline.get(pj["key"]):
                self._rebuild(el, pj)
                changed = True
            changed |= self._apply_fields(pj)
            if self._apply_nested(pj):
                for cache in el.findall(HP + "linesegarray"):
                    el.remove(cache)
                changed = True
            new.append(el)
        if [id(e) for e in new] != [id(e) for e in old]:
            children = list(container)
            at = children.index(old[0]) if old else len(children)
            for e in old:
                container.remove(e)
            for k, e in enumerate(new):
                container.insert(at + k, e)
            changed = True
        return changed

    def _apply_nested(self, pj: dict) -> bool:
        changed = False
        for it in pj["items"]:
            if "c" not in it:
                continue  # a new control was built (with its lists) by _runs
            if it.get("kind") == "table" and table_struct(it) != self.table_base.get(it["c"], table_struct(it)):
                self._apply_table(it)
                changed = True
            if it.get("kind") == "table" and it["c"] in self.tprop_base:
                changed |= self._apply_table_props(it)
            if it.get("kind") == "table" and table_id(it) is not None:
                tbl = self.reg.get(it["c"])
                if isinstance(tbl, ET.Element) and tbl.tag == HP + "tbl" and _int(tbl.get("id")) != table_id(it):
                    tbl.set("id", str(table_id(it)))
                    changed = True
            if it["c"] in self.cap_base:
                changed |= self._apply_caption(it)
            if it.get("kind") in ("picture", "shape", "ole") and it["c"] in self.obj_base:
                changed |= self._apply_object(it)
            if it.get("kind") == "ole" and it["c"] in self.chart_base:
                changed |= self._apply_chart(it)
            if it.get("kind") == "ole" and it["c"] in self.ole_base:
                changed |= self._apply_ole(it)
            if it.get("kind") == "cold" and COLS.changed(self.cols_base.get(it["c"]), it):
                colpr = COLS.hwpx_colpr(self.reg.get(it["c"]))
                if colpr is None:
                    raise EditError(f"{it['c']} is not a column definition")
                COLS.hwpx_fill(colpr, it["cols"])
                self.cols_base[it["c"]] = copy.deepcopy(it["cols"])
                changed = True
            if it.get("kind") == "equation" and it["c"] in self.eq_base:
                changed |= self._apply_equation(it)
            if it.get("kind") in ("dutmal", "compose") and it["c"] in self.eq_base:
                changed |= self._apply_textobj(it)
            if it.get("kind") == "form" and it["c"] in self.form_base:
                changed |= self._apply_form(it)
            for lst in it.get("lists", ()):
                if lst.pop("_built", False):
                    continue  # a caption made just now, its paragraphs are done
                sub = self.reg.get(lst["key"])
                if not isinstance(sub, ET.Element) or sub.tag != HP + "subList":
                    raise EditError(f"{lst['key']} is not a paragraph list")
                changed |= self._apply_container(sub, lst["paragraphs"])
            if changed and it.get("kind") == "ole":
                self._mirror_caption(it["c"])
        return changed

    def _caption_holder(self, key: str) -> ET.Element:
        """The element that has the caption of an object: itself, or the chart of an hp:switch (else its OLE object)."""
        el = self.reg.get(key)
        if not isinstance(el, ET.Element):
            raise EditError(f"{key} is not an object")
        if _local(el.tag) != "switch":
            return el
        return next(iter(sorted(self._object_els(key), key=lambda c: _local(c.tag) != "chart")), el)

    def _mirror_caption(self, key: str) -> None:
        """The OLE branch of a chart's hp:switch (for older readers) gets the caption of the chart."""
        if _local(self.reg.get(key).tag) != "switch":
            return
        first = self._caption_holder(key)
        cap = first.find(HP + "caption")
        for el in self._object_els(key):
            if el is first:
                continue
            for old in el.findall(HP + "caption"):
                el.remove(old)
            if cap is not None:
                self._insert_caption(el, copy.deepcopy(cap))

    @staticmethod
    def _insert_caption(el: ET.Element, cap: ET.Element) -> None:
        at = next((i + 1 for i, c in enumerate(el) if c.tag == HP + "outMargin"), None)
        if at is None:
            at = next((i for i, c in enumerate(el) if c.tag in (HP + "inMargin", HP + "shapeComment", HP + "tr")), len(el))
        el.insert(at, cap)

    def _new_caption(self, it: dict, key: str) -> None:
        """The caption of an object made in the editor (it comes with its paragraph list)."""
        if it.get("caption"):
            self.cap_base[key] = None
            self._apply_caption({**it, "c": key})
        elif it.get("kind") in ("picture", "shape", "table", "ole"):
            self.cap_base[key] = None

    def _apply_caption(self, it: dict) -> bool:
        """Add, remove or change the caption of a known picture, shape or table (side, width, gap)."""
        el = self._caption_holder(it["c"])
        now = OBJ.check_caption(it)
        base = self.cap_base[it["c"]]
        sig = OBJ.caption_sig(it) if now else None
        old = el.find(HP + "caption")
        if now is None:
            if base is None and old is None:
                return False
            if old is not None:
                el.remove(old)
            self.cap_base[it["c"]] = None
            return True
        lst = now["list"]
        if old is None or not lst.get("key"):
            if old is not None:
                el.remove(old)
            cap = _to_et(OBJ.hwpx_caption_element(now, it.get("width") or 0))
            self._insert_caption(el, cap)
            sub = cap.find(HP + "subList")
            lst["key"] = self.reg.key(sub)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            self._apply_container(sub, lst["paragraphs"])
            lst["_built"] = True
            self.cap_base[it["c"]] = sig
            return True
        if sig == base:
            return False
        old.set("side", now["side"])
        old.set("width", str(now["width"]))
        old.set("gap", str(now["gap"]))
        if now["side"] in ("LEFT", "RIGHT") and old.get("lastWidth") is not None:
            old.set("lastWidth", str(now["width"]))
        self.cap_base[it["c"]] = sig
        return True

    # -- tables --

    def _check_border(self, ref: object) -> str:
        if not isinstance(ref, int) or ref not in self.border_ids:
            raise EditError(f"unknown border fill {ref!r}")
        return str(ref)

    @staticmethod
    def _new_tc() -> ET.Element:
        tc = ET.Element(HP + "tc", {"name": "", "header": "0", "hasMargin": "0", "protect": "0", "editable": "0",
                                    "dirty": "0", "borderFillIDRef": "1"})
        ET.SubElement(tc, HP + "subList", {
            "id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK", "vertAlign": "TOP", "linkListIDRef": "0",
            "linkListNextIDRef": "0", "textWidth": "0", "textHeight": "0", "hasTextRef": "0", "hasNumRef": "0"})
        return tc

    def _set_tc(self, tc: ET.Element, cell: dict, table: dict) -> bool:
        """Cell attributes and geometry from the model. True if the width changed."""
        sub = tc.find(HP + "subList")
        margin = cell.get("margin")
        tc.set("header", "1" if cell.get("header") else "0")
        tc.set("hasMargin", "1" if margin else "0")
        tc.set("borderFillIDRef", self._check_border(cell["borderFill"]))
        sub.set("vertAlign", cell.get("vAlign", "TOP"))
        direction = text_dir(cell)
        turned = sub.get("textDirection", "HORIZONTAL") != direction
        if turned:
            sub.set("textDirection", direction)
        tc.set("protect", "1" if cell.get("protect") else "0")
        if "name" in cell or tc.get("name") is None:
            tc.set("name", cell.get("name") or "")
        wrap = sub.get("lineWrap", "BREAK")
        if cell.get("oneLine") and wrap != "SQUEEZE":
            sub.set("lineWrap", "SQUEEZE")
        elif not cell.get("oneLine") and wrap == "SQUEEZE":
            sub.set("lineWrap", "BREAK")

        def child(tag: str, attrs: dict) -> ET.Element:
            el = tc.find(HP + tag)
            if el is None:
                el = ET.SubElement(tc, HP + tag)
            for k, v in attrs.items():
                el.set(k, str(v))
            return el

        child("cellAddr", {"colAddr": cell["col"], "rowAddr": cell["row"]})
        child("cellSpan", {"colSpan": cell["colSpan"], "rowSpan": cell["rowSpan"]})
        old = tc.find(HP + "cellSz")
        resized = turned or old is not None and (_int(old.get("width")) != cell["width"]
                                                 # the height is the length of the lines of a vertical cell
                                                 or direction != "HORIZONTAL" and _int(old.get("height")) != cell["height"])
        child("cellSz", {"width": cell["width"], "height": cell["height"]})
        old_margin = tc.find(HP + "cellMargin")
        values = margin or ([_int(old_margin.get(k)) for k in ("left", "right", "top", "bottom")]
                            if old_margin is not None else table.get("inMargin") or [510, 510, 141, 141])
        child("cellMargin", dict(zip(("left", "right", "top", "bottom"), values)))
        return resized

    def _fill_table(self, tbl: ET.Element, it: dict, cells: list[tuple[dict, ET.Element]]) -> None:
        """(Re)build the rows from the cells: one tr per row, cells in column order."""
        rows = it["rows"]
        trs = tbl.findall(HP + "tr")
        at = list(tbl).index(trs[0]) if trs else len(tbl)
        for tr in trs:
            tbl.remove(tr)
        for r in range(rows):
            tr = trs[r] if r < len(trs) else ET.Element(HP + "tr")
            for c in list(tr):
                tr.remove(c)
            for cell, tc in sorted((x for x in cells if x[0]["row"] == r), key=lambda x: x[0]["col"]):
                tr.append(tc)
            tbl.insert(at + r, tr)
        tbl.set("rowCnt", str(rows))
        tbl.set("colCnt", str(it["cols"]))
        tbl.set("repeatHeader", "1" if it.get("repeatHeader") else "0")
        tbl.set("borderFillIDRef", self._check_border(it["borderFill"]))
        sz = tbl.find(HP + "sz")
        if sz is None:
            sz = ET.Element(HP + "sz", {"widthRelTo": "ABSOLUTE", "heightRelTo": "ABSOLUTE", "protect": "0"})
            tbl.insert(0, sz)
        sz.set("width", str(it["width"]))
        sz.set("height", str(it["height"]))

    def _apply_table(self, it: dict) -> None:
        """A known table whose rows, columns or cells changed."""
        tbl = self.reg.get(it["c"])
        if not isinstance(tbl, ET.Element) or tbl.tag != HP + "tbl":
            raise EditError(f"{it['c']} is not a table")
        check_table(it)
        owner = {id(tc.find(HP + "subList")): tc for tr in tbl.findall(HP + "tr") for tc in tr.findall(HP + "tc")
                 if tc.find(HP + "subList") is not None}
        old = {(self.reg.peek(tc.find(HP + "subList")), *(
            _int(tc.find(HP + tag).get(k), d) if tc.find(HP + tag) is not None else d
            for tag, k, d in (("cellAddr", "rowAddr", 0), ("cellAddr", "colAddr", 0),
                              ("cellSpan", "rowSpan", 1), ("cellSpan", "colSpan", 1)))) for tc in owner.values()}
        cells = []
        new: set[int] = set()
        for lst in table_cells(it):
            if lst.get("key"):
                tc = owner.get(id(self.reg.get(lst["key"])))
                if tc is None:  # deleted by an earlier save, and undone in the editor
                    home, tc = self.dropped_cells.get(lst["key"], (None, None))
                    tc = tc if home is tbl else None
                if tc is None:
                    raise EditError(f"list {lst['key']} is not a cell of {it['c']}")
            else:
                tc = self._new_tc()
                new.add(id(lst))
                lst["key"] = self.reg.key(tc.find(HP + "subList"))
                if lst.get("tmp"):
                    self.created[str(lst["tmp"])] = lst["key"]
            if self._set_tc(tc, lst, it):
                for para in tc.find(HP + "subList").findall(HP + "p"):  # cached lines are for the old width
                    for cache in para.findall(HP + "linesegarray"):
                        para.remove(cache)
            cells.append((lst, tc))
        kept = {id(tc) for _, tc in cells}
        for tc in owner.values():
            if id(tc) not in kept:
                self.dropped_cells[self.reg.key(tc.find(HP + "subList"))] = (tbl, tc)
        self._fill_table(tbl, it, cells)
        if old != {(lst["key"], *CZ.layout(lst)) for lst, _ in cells}:  # an unchanged layout keeps its zones
            self._write_zones(tbl, table_cells(it), new)

    def _write_zones(self, tbl: ET.Element, cells: list[dict], new: set[int]) -> None:
        """hp:cellzoneList (before the rows) made again from the cells' zones (cellzones.py)."""
        zones = CZ.zones_of(cells, new, self.border_ids.__contains__)
        lists = tbl.findall(HP + "cellzoneList")
        first_tr = tbl.find(HP + "tr")
        at = list(tbl).index(lists[0] if lists else first_tr) if lists or first_tr is not None else len(tbl)
        for el in lists:
            tbl.remove(el)
        if zones:
            el = ET.Element(HP + "cellzoneList")
            for *rect, fill in zones:
                ET.SubElement(el, HP + "cellzone", {**{k: str(v) for k, v in zip(ZONE_ATTRS, rect)},
                                                    "borderFillIDRef": str(fill)})
            tbl.insert(at, el)

    def _apply_table_props(self, it: dict) -> bool:
        """Placement, outer/inner margins and page break of a known table, only what the editor changed."""
        tbl = self.reg.get(it["c"])
        if not isinstance(tbl, ET.Element) or tbl.tag != HP + "tbl":
            raise EditError(f"{it['c']} is not a table")
        ch = T2.props_changes(self.tprop_base[it["c"]], it)
        if not ch:
            return False
        T2.hwpx_apply_props(tbl, ch)
        self.tprop_base[it["c"]] = T2.props_snapshot(it)
        return True

    def _build_control(self, it: dict, depth: int = 0) -> ET.Element:
        """The element for a control made in the editor (see common.py)."""
        if it.get("kind") == "table":
            return self._build_table(it)
        if it.get("origin") is not None and it.get("kind") in ("picture", "shape"):
            return self._build_ungrouped(it, depth)
        if it.get("kind") == "picture":
            return self._build_picture(it)
        if it.get("kind") == "shape":
            return self._build_shape(it, depth)
        if it.get("kind") == "equation":
            return self._build_equation(it)
        if it.get("kind") == "form":
            return self._build_form(it)
        if it.get("kind") == "ole":
            if it.get("video") is not None:
                return self._build_video(it)
            return self._build_object(it) if it.get("chart") is None and "src" in it else self._build_chart(it)
        if it.get("kind") in ("dutmal", "compose"):
            return self._build_textobj(it)
        if it.get("kind") in FURNITURE_KINDS:
            return build_hwpx(self, it)
        if it.get("kind") in secs.SECTION_KINDS:
            return secs.hwpx_build(self, it)
        if it.get("kind") in marks.MARK_KINDS:
            return marks.build_hwpx(self, it)
        raise EditError(f"cannot create a {it.get('kind')!r} control yet")

    def _build_table(self, it: dict) -> ET.Element:
        check_table(it)
        tbl = table_shell(it)
        cells = []
        for lst in table_cells(it):
            tc = self._new_tc()
            self._set_tc(tc, lst, it)
            sub = tc.find(HP + "subList")
            lst["key"] = self.reg.key(sub)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            self._apply_container(sub, lst["paragraphs"])
            cells.append((lst, tc))
        self._fill_table(tbl, it, cells)
        self._write_zones(tbl, table_cells(it), set())  # (a table split off another one, or a copy, brings its zones)
        self.created[str(it["tmp"])] = self.reg.key(tbl)
        self._new_caption(it, self.reg.key(tbl))
        return tbl

    # -- pictures --

    def _build_picture(self, it: dict) -> ET.Element:
        up, width, height = check_new_picture(it, self.uploads)
        turned = OBJ.is_turned(it)
        if turned:
            width, height = OBJ.unturned_size(it)
        item_id = self.upload_items.get(up.id)
        if item_id is None:
            item_id = self.upload_items[up.id] = self.file._add_binary(up.data, up.format, up.media_type)
        native_w, native_h = up.native
        pic = _to_et(PictureNode(item_id, width, height, native_w, native_h).to_element(self.file._context()))
        key = self.reg.key(pic)
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        if turned:
            OBJ.hwpx_rot_apply(pic, OBJ.check_rot(it))
        if not it["inline"]:
            self._apply_object({**it, "c": key})
        if OBJ.new_crop(it):
            OBJ.hwpx_crop_apply(pic, OBJ.new_crop(it))
        if OBJ.new_z(it) is not None:
            pic.set("zOrder", str(OBJ.new_z(it)))
        self._apply_object({**it, "c": key})  # adjustments and effects of the new picture (nothing else differs)
        self._new_caption(it, key)
        return pic

    def _build_equation(self, it: dict) -> ET.Element:
        eq, width, height = EQ.check_new(it)
        el = EQ.hwpx_build(eq, width, height)
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        self.eq_base[key] = EQ.snapshot({**it, "eq": eq})
        return el

    def _apply_equation(self, it: dict) -> bool:
        """A known equation: script, size and attributes, only when the editor changed them."""
        el = self.reg.get(it["c"])
        if not isinstance(el, ET.Element) or el.tag != HP + "equation":
            raise EditError(f"{it['c']} is not an equation")
        ch = EQ.changes(self.eq_base[it["c"]], it)
        if ch is None:
            return False
        EQ.hwpx_apply(el, *ch)
        self.eq_base[it["c"]] = EQ.snapshot({**it, "eq": ch[0]})
        return True

    def _build_textobj(self, it: dict) -> ET.Element:
        """A new 덧말 or 글자 겹치기 (``hp:dutmal`` / ``hp:compose``, see textobj.py)."""
        fields = TX.check_new(it)
        if it["kind"] == "compose":
            self._check_compose_shapes(fields)
        el = TX.hwpx_build(it["kind"], fields)
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        self.eq_base[key] = TX.snapshot({**it, it["kind"]: fields})
        return el

    def _check_compose_shapes(self, c: dict) -> None:
        for v in c["prs"]:
            if v != TX.NONE_ID and v not in self.char_ids:
                raise EditError(f"unknown character shape {v!r}")

    def _apply_textobj(self, it: dict) -> bool:
        el = self.reg.get(it["c"])
        if not isinstance(el, ET.Element) or el.tag != HP + it["kind"]:
            raise EditError(f"{it['c']} is not a {it['kind']}")
        fields = TX.changes(self.eq_base[it["c"]], it)
        if fields is None:
            return False
        if it["kind"] == "compose":
            self._check_compose_shapes(fields)
            TX.hwpx_apply_compose(el, fields)
        else:
            TX.hwpx_apply_dutmal(el, fields)
        self.eq_base[it["c"]] = TX.snapshot({**it, it["kind"]: fields})
        return True

    def _build_form(self, it: dict) -> ET.Element:
        f, width, height = FORMS.new_form(it, len(self.form_base) + len(self.created) + 1)
        el = FORMS.hwpx_element(f, width, height, 1000 + len(self.created))
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        self.form_base[key] = FORMS.snapshot({**it, **FORMS.export(f)})
        return el

    def _apply_form(self, it: dict) -> bool:
        """A known form object: attributes, items, text and size, only when the editor changed them."""
        el = self.reg.get(it["c"])
        if not isinstance(el, ET.Element) or _local(el.tag) not in FO.ID_OF_KIND:
            raise EditError(f"{it['c']} is not a form object")
        f = FO.form_from_element(el, HP)
        ch = FORMS.changes(self.form_base[it["c"]], it, f.kind)
        if ch is None:
            return False
        fields, width, height = ch
        FORMS.apply_fields(f, fields)
        FORMS.hwpx_apply(el, f, width, height)
        self.form_base[it["c"]] = FORMS.snapshot(it)
        return True

    # -- grouping (grouping.py) --

    def _source_element(self, desc: dict, lists: list[dict], depth: int) -> ET.Element:
        """A copy of the element of a source object, with the editor's pending changes; its text is applied later."""
        GRP.check_source(desc, depth)
        if desc.get("c"):
            el = self.reg.get(desc["c"])
            if not isinstance(el, ET.Element) or _local(el.tag) not in GRP.TAGS:
                raise EditError(f"{desc['c']} is not a picture or a shape")
            if desc["c"] in self.obj_base:
                self._apply_object(desc)
        else:
            tmp = str(desc["tmp"])
            el = self._build_control({**desc, "lists": GRP.placeholder_lists(lists)}, depth + 1)
            self.created.pop(tmp, None)
        if el.find(HP + "caption") is not None:
            raise EditError("an object with a caption cannot be grouped or ungrouped")
        return copy.deepcopy(el)

    def _apply_lists(self, el: ET.Element, lists: list[dict]) -> None:
        """Give the text boxes of a copied object the editor's paragraph lists."""
        subs = GRP.text_lists(el)
        if len(subs) != len(lists):
            raise EditError("the text boxes of a grouped object do not match its text")
        for sub, lst in zip(subs, lists):
            lst["key"] = self.reg.key(sub)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            self._apply_container(sub, lst["paragraphs"])

    def _fill_group(self, el: ET.Element, it: dict, spec: dict, depth: int) -> None:
        sources, used = it.get("sources") or [], set()
        spots = [k for k, c in enumerate(el) if c.tag == HP + "taken"]
        taken = [c for c in spec.get("children", ()) if "from" in c]
        for spot, child in zip(spots, taken):
            if child["from"] >= len(sources) or child["from"] in used:
                raise EditError("bad source of a grouped object")
            used.add(child["from"])
            lists = GRP.child_lists(it, child)
            part = self._source_element(sources[child["from"]], lists, depth + 1)
            self._apply_lists(part, lists)
            GRP.to_child(part, child["at"])
            el[spot] = part

    def _build_ungrouped(self, it: dict, depth: int) -> ET.Element:
        """An object taken out of a group: a copy of the child element, placed on its own."""
        group, path, base = GRP.origin_of(it)
        whole = self._source_element(group, group.get("lists") or [], depth + 1)
        node, m = GRP.walk(whole, GRP.matrix_of, GRP.kids, path)
        el = copy.deepcopy(node)
        GRP.to_top(el, m, base, self.file._context())
        lists = [lst for lst in it.get("lists") or [] if not lst.get("caption")]
        self._apply_lists(el, lists)
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (base["width"], base["height"])
        self.obj_base[key] = OBJ.snapshot(base)
        self._apply_object({**it, "c": key})  # what was changed since it was taken out
        self._new_caption(it, key)
        return el

    def _build_shape(self, it: dict, depth: int = 0) -> ET.Element:
        """A new line, rectangle, ellipse, text box, ... or group (see objects.py)."""
        spec = OBJ.check_new_shape(it)
        el = _to_et(OBJ.hwpx_element(spec, self.file._context()))
        if spec["type"] == "container":
            self._fill_group(el, it, spec, depth)
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        if spec["text"]:
            lst = it["lists"][0]
            sub = el.find(f"{HP}drawText/{HP}subList")
            lst["key"] = self.reg.key(sub)
            if lst.get("tmp"):
                self.created[str(lst["tmp"])] = lst["key"]
            self._apply_container(sub, lst["paragraphs"])
        if OBJ.is_turned(it):
            OBJ.hwpx_rot_apply(el, OBJ.check_rot(it))
        if OBJ.new_z(it) is not None:
            el.set("zOrder", str(OBJ.new_z(it)))
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.snapshot(it)
        self._new_caption(it, key)
        return el

    def _object_els(self, key: str) -> list[ET.Element]:
        """The elements that carry the size and placement of an object: itself, or both branches of an hp:switch."""
        el = self.reg.get(key)
        if isinstance(el, ET.Element) and _local(el.tag) == "switch":
            return [c for c in el.iter() if _local(c.tag) in ("chart", "ole")]
        if not isinstance(el, ET.Element) or _local(el.tag) not in SHAPE_TAGS:
            raise EditError(f"{key} is not a picture or a shape")
        return [el]

    def _apply_object(self, it: dict) -> bool:
        """A known picture, shape, OLE object or chart: size, placement and (shapes) line and fill, only what the
        editor changed."""
        els = self._object_els(it["c"])
        ch = OBJ.changes(self.obj_base[it["c"]], it)
        if not ch:
            return False
        if "size" in ch:
            self._resize_picture(it, ch["size"])
        if "textDir" in ch:
            subs = [d.find(HP + "subList") for el in els for d in el.iter(HP + "drawText")]
            for k, direction in ch["textDir"].items():
                if k >= len(subs) or subs[k] is None:
                    raise EditError(f"{it['c']} has no such text box")
                subs[k].set("textDirection", direction)
                for p in subs[k].findall(HP + "p"):  # cached lines were for the other direction
                    for cache in p.findall(HP + "linesegarray"):
                        p.remove(cache)
        for el in els:
            OBJ.hwpx_apply(el, ch)
            if "rot" in ch:
                if el.find(HP + "rotationInfo") is None:
                    raise EditError("this object cannot be turned")
                cur = el.find(HP + "curSz")
                old = (_int(cur.get("width")), _int(cur.get("height"))) if cur is not None else (0, 0)
                new = ch["rot"].get("cur")
                if new and all(old) and all(new) and new != old:
                    self._resize_element(el, *new, new[0] / old[0], new[1] / old[1])
                OBJ.hwpx_rot_apply(el, ch["rot"])
            if "crop" in ch:
                OBJ.hwpx_crop_apply(el, ch["crop"])
            if "pic" in ch:
                PFX.hwpx_apply(el, ch["pic"])
            if "z" in ch:
                el.set("zOrder", str(ch["z"]))
            if "geo" in ch:
                S3.hwpx_apply_geometry(el, ch["geo"])
        if "geo" in ch and "box" in ch["geo"]:
            self.pic_base[it["c"]] = (it["width"], it["height"])
        if "rot" in ch:
            self.pic_base[it["c"]] = (it["width"], it["height"])
        self.obj_base[it["c"]] = OBJ.snapshot(it)
        return True

    def _resize_picture(self, it: dict, size: tuple[int, int] | None = None) -> bool:
        """A known picture or shape whose size changed: size fields only (sz, curSz, rotation centre, scale matrix,
        the text width of a text box)."""
        width, height = size or check_resize(it)
        old_w, old_h = self.pic_base[it["c"]]
        if (width, height) == (old_w, old_h):
            return False
        kw = width / old_w if old_w and width else 1.0
        kh = height / old_h if old_h and height else 1.0
        for pic in self._object_els(it["c"]):
            self._resize_element(pic, width, height, kw, kh)
        self.pic_base[it["c"]] = (width, height)
        return True

    @staticmethod
    def _resize_element(pic: ET.Element, width: int, height: int, kw: float, kh: float) -> None:
        draw = pic.find(HP + "drawText")
        if draw is not None and draw.get("lastWidth") is not None:
            draw.set("lastWidth", str(width))
        sz = pic.find(HP + "sz")
        if sz is not None:
            sz.set("width", str(width))
            sz.set("height", str(height))
        cur = pic.find(HP + "curSz")  # the size before rotation: scaled by the same factors as the object
        cw, ch = (_int(cur.get("width")), _int(cur.get("height"))) if cur is not None else (0, 0)
        if cur is not None:
            cw, ch = (round(cw * kw), round(ch * kh)) if cw and ch else (width, height)
            cur.set("width", str(cw))
            cur.set("height", str(ch))
        rot = pic.find(HP + "rotationInfo")
        if rot is not None:
            rot.set("centerX", str(cw // 2))
            rot.set("centerY", str(ch // 2))
        scale = pic.find(f"{HP}renderingInfo/{HC}scaMatrix")
        if scale is not None:
            for key, k in (("e1", kw), ("e5", kh)):
                scale.set(key, f"{float(scale.get(key, 1)) * k:.6f}")

    # -- OLE objects and charts (app/ole.py) --

    def _ole_bytes(self, ref: str) -> bytes | None:
        if ref in self.ole_stash:
            return self.ole_stash[ref][1]
        for m in self.file.package.manifest():
            if m.id == ref and m.href in self.file.package:
                return self.file.package.read(m.href)
        return None

    def _ole_item(self, el: ET.Element) -> dict:
        """class name, picture and chart data of an hp:ole or hp:chart; the transform fields of pictures."""
        out = dict(self._transform(el))
        if _local(el.tag) == "video":
            return self._video_item(el, out)
        if _local(el.tag) == "chart":
            ref = el.get("chartIDRef", "")
            chart = CH.parse_chart(self.file.package.read(ref)) if ref in self.file.package else None
            out["className"] = "한글 차트"
            if chart is not None:
                out["chart"] = chart
            return out
        ref = el.get("binaryItemIDRef", "")
        out.update(OLEA.view_fields(self._ole_bytes(ref)))
        out["src"] = f"ole~{ref}"
        return out

    def _manifest_item(self, ref: str):
        return next((m for m in self.file.package.manifest() if m.id == ref and m.href in self.file.package), None)

    def _video_item(self, el: ET.Element, out: dict) -> dict:
        """``video`` of an hp:video (see app/video.py): the type, the file and poster as manifest ids, the web tag."""
        web = (el.get("videotype") or el.get("videoType") or "").lower() == "web"
        file_ref, poster = el.get("fileIDRef", ""), el.get("imageIDRef", "")
        item = self._manifest_item(file_ref) if not web else None
        fmt = item.href.rsplit(".", 1)[-1].lower() if item is not None and "." in item.href else ""
        video = {"type": "web" if web else "local", "file": file_ref if item is not None else None,
                 "poster": poster if self._manifest_item(poster) is not None else None, "tag": el.get("tag", "") if web else "",
                 "format": fmt, "mime": VID.mime_of(item.href, item.media_type) if item is not None else ""}
        out["video"] = VID.info(video)
        out["className"] = "동영상"
        out["src"] = video["poster"]
        return out

    def _build_video(self, it: dict) -> ET.Element:
        """A new video: the file (and a poster) as BinData parts and an ``hp:video`` [OWPML names: 추정]."""
        spec, up, poster, width, height = VID.check_new(it, self.uploads)
        if poster is None:
            poster = self.uploads.add(VID.default_poster())
        pkg_id = lambda u, prefix: self.upload_items.get(u.id) or self.upload_items.setdefault(
            u.id, self.file._add_binary(u.data, u.format, u.media_type, prefix))
        image_ref = pkg_id(poster, "image")
        attrs = {"videotype": "Local" if spec["type"] == "local" else "Web", "fileIDRef": "", "imageIDRef": image_ref,
                 "tag": spec["tag"]}
        if up is not None:
            attrs["fileIDRef"] = pkg_id(up, "video")
        oid = str(self.file._context().new_id())
        el = ET.Element(HP + "video", {
            "id": oid, "zOrder": str(OBJ.new_z(it) or 0), "numberingType": "PICTURE", "textWrap": "TOP_AND_BOTTOM",
            "textFlow": "BOTH_SIDES", "lock": "0", "dropcapstyle": "None", "href": "", "groupLevel": "0", "instid": oid, **attrs})
        ET.SubElement(el, HP + "offset", {"x": "0", "y": "0"})
        for tag in ("orgSz", "curSz"):
            ET.SubElement(el, HP + tag, {"width": str(width), "height": str(height)})
        ET.SubElement(el, HP + "flip", {"horizontal": "0", "vertical": "0"})
        ET.SubElement(el, HP + "rotationInfo", {"angle": "0", "centerX": str(width // 2), "centerY": str(height // 2),
                                                "rotateimage": "1"})
        render = ET.SubElement(el, HP + "renderingInfo")
        for tag in ("transMatrix", "scaMatrix", "rotMatrix"):
            ET.SubElement(render, HC + tag, {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"})
        ET.SubElement(el, HP + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                      "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(el, HP + "pos", {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
                                       "holdAnchorAndSO": "0", "vertRelTo": "PARA", "horzRelTo": "COLUMN",
                                       "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(el, HP + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        self._apply_object({**it, "c": key})  # every placement field the editor sent is written, like a picture's
        self.obj_base[key] = OBJ.snapshot(it)
        return el

    # -- embedded objects (app/oleobj.py) --

    def ole_item_bytes(self, ref: str) -> bytes | None:
        """The OLE item (size and compound file) of a manifest id."""
        return self._ole_bytes(ref)

    def _track_objects(self) -> None:
        for src in self.ole_base.values():
            ref = src[4:] if src.startswith("ole~") else self.upload_items.get(src)
            if ref:
                self.ole_tracked[ref] = True

    def _restore_objects(self) -> None:
        pkg = self.file.package
        for ref, (href, data, attrs) in list(self.ole_stash.items()):
            pkg.write(href, data)
            if not any(m.id == ref for m in pkg.manifest()):
                pkg.add_manifest_item(ref, href, attrs.get("media-type", "application/ole"), embedded=False)
                next(m for m in pkg.manifest() if m.id == ref).element.attrib.update(attrs)
        self.ole_stash.clear()

    def _referenced_binaries(self) -> set[str] | None:
        """Every ``binaryItemIDRef`` of the XML parts; None when a part cannot be read (then nothing is removed)."""
        pkg = self.file.package
        used: set[str] = set()
        for name in pkg.names():
            if name.startswith("Contents/") and name.endswith(".xml"):
                try:
                    root = pkg.xml(name).root
                except Exception:  # noqa: BLE001
                    return None
                used.update(v for el in root.iter() for k, v in el.attrib.items() if _local(k) == "binaryItemIDRef")
        return used

    def _purge_objects(self) -> None:
        """A tracked object's data that nothing refers to any more leaves the package and the manifest."""
        used = self._referenced_binaries()
        if used is None:
            return
        pkg = self.file.package
        for ref in [r for r in self.ole_tracked if r not in used]:
            item = self._manifest_item(ref)
            if item is None:
                continue
            self.ole_stash[ref] = (item.href, pkg.read(item.href), dict(item.element.attrib))
            pkg.xml("Contents/content.hpf").root.find(OPF + "manifest").remove(item.element)
            pkg.mark_dirty("Contents/content.hpf")
            if not any(m.href == item.href for m in pkg.manifest()):
                pkg.remove(item.href)

    def _store_object(self, up) -> str:
        """The upload's OLE item as ``BinData/oleN.ole`` (한글 lists it with isEmbeded="0"); its manifest id."""
        item_id = self.upload_items.get(up.id)
        if item_id is None:
            pkg = self.file.package
            used = {m.id for m in pkg.manifest()}
            n = 1
            while f"ole{n}" in used or f"BinData/ole{n}.ole" in pkg:
                n += 1
            item_id = f"ole{n}"
            pkg.write(f"BinData/{item_id}.ole", up.storage)
            pkg.add_manifest_item(item_id, f"BinData/{item_id}.ole", "application/ole", embedded=False)
            next(m for m in pkg.manifest() if m.id == item_id).element.set("isEmbeded", "0")  # sic
            self.upload_items[up.id] = item_id
        return item_id

    def _build_object(self, it: dict) -> ET.Element:
        """A new ``hp:ole`` in the shape of 한글's [관찰: reader_writer_SimpleOLE.hwpx]."""
        up, width, height = OO.check_new(it, self.uploads)
        ref = self._store_object(up)
        ctx = self.file._context()
        oid = str(ctx.new_id())
        el = ET.Element(HP + "ole", {
            "id": oid, "zOrder": str(OBJ.new_z(it) or 0), "numberingType": "PICTURE", "textWrap": "TOP_AND_BOTTOM",
            "textFlow": "BOTH_SIDES", "lock": "0", "dropcapstyle": "None", "href": "", "groupLevel": "0", "instid": oid,
            "objectType": "EMBEDDED", "binaryItemIDRef": ref, "hasMoniker": "0", "drawAspect": "CONTENT",
            "eqBaseLine": "0"})
        ET.SubElement(el, HP + "offset", {"x": "0", "y": "0"})
        for tag in ("orgSz", "curSz"):
            ET.SubElement(el, HP + tag, {"width": str(width), "height": str(height)})
        ET.SubElement(el, HP + "flip", {"horizontal": "0", "vertical": "0"})
        ET.SubElement(el, HP + "rotationInfo", {"angle": "0", "centerX": str(width // 2), "centerY": str(height // 2),
                                                "rotateimage": "1"})
        render = ET.SubElement(el, HP + "renderingInfo")
        for tag in ("transMatrix", "scaMatrix", "rotMatrix"):
            ET.SubElement(render, HC + tag, {"e1": "1", "e2": "0", "e3": "0", "e4": "0", "e5": "1", "e6": "0"})
        ET.SubElement(el, HC + "extent", {"x": str(width), "y": str(height)})
        ET.SubElement(el, HP + "lineShape", {
            "color": "#000000", "width": "0", "style": "NONE", "endCap": "ROUND", "headStyle": "NORMAL",
            "tailStyle": "NORMAL", "headfill": "0", "tailfill": "0", "headSz": "SMALL_SMALL", "tailSz": "SMALL_SMALL",
            "outlineStyle": "OUTER", "alpha": "0"})
        ET.SubElement(el, HP + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                      "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(el, HP + "pos", {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
                                       "holdAnchorAndSO": "0", "vertRelTo": "PARA", "horzRelTo": "COLUMN",
                                       "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(el, HP + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        ET.SubElement(el, HP + "shapeComment").text = OO.comment(up.class_name)
        key = self.reg.key(el)
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        self._apply_object({**it, "c": key})
        self.obj_base[key] = OBJ.snapshot(it)
        self.ole_base[key] = it["src"]
        return el

    def _apply_ole(self, it: dict) -> bool:
        """바꾸기 (or its undo): the object refers to other data; the old part stays in the package."""
        key, src = it["c"], it.get("src")
        old = self.ole_base[key]
        if src == old:
            return False
        el = self.reg.get(key)
        if not isinstance(el, ET.Element) or _local(el.tag) != "ole" or not OO.is_object_key(src):
            raise EditError(f"{key} is not an embedded object")
        up = self.uploads.get_object(src)
        if up is not None:
            ref = self._store_object(up)
        elif src.startswith("ole~") and self._ole_bytes(src[4:]) is not None:
            ref = src[4:]
        else:
            raise EditError(f"the object refers to a file that was not uploaded: {src!r}")
        el.set("binaryItemIDRef", ref)
        comment = el.find(HP + "shapeComment")
        if up is not None and comment is not None and (comment.text or "").startswith("OLE 개체입니다."):
            comment.text = OO.comment(up.class_name)
        self.ole_base[key] = src
        return True

    def _chart_els(self, key: str) -> tuple[ET.Element | None, ET.Element | None]:
        """(hp:chart, hp:ole) of a chart control: the chart part's holder and the OLE storage that may carry the data."""
        el = self.reg.get(key)
        if not isinstance(el, ET.Element):
            raise EditError(f"{key} is not a chart")
        found = {_local(c.tag): c for c in el.iter() if _local(c.tag) in ("chart", "ole")}
        return found.get("chart"), found.get("ole")

    def _apply_chart(self, it: dict) -> bool:
        """A known chart whose data, title, legend or kind the editor changed: the chart part is rewritten."""
        key = it["c"]
        old = self.chart_base[key]
        kept = self.legacy_kept.get(key)
        if kept is not None and it.get("chart") == kept[0]:  # undone past the edit that took the chart out of its OLE
            if old == kept[0]:
                return False
            self._unwrap_chart(key, kept[3])
            self.file.package.write(kept[1], kept[2])
            return self._chart_done(key, kept[0])
        new = OLEA.check_chart(it.get("chart"), old)
        if not OLEA.chart_edited(old, new):
            return False
        chart_el, ole_el = self._chart_els(key)
        pkg = self.file.package
        size = (int(it["width"]), int(it["height"]))
        try:
            if chart_el is not None:
                name = chart_el.get("chartIDRef", "")
                if name not in pkg:
                    raise EditError("the chart part is missing")
                xml = CH.apply_chart(pkg.read(name), old, new)
                pkg.write(name, xml)
            elif ole_el is not None:  # an OLE storage that holds the chart: it becomes a chart part, as 한글 reads it
                m = next((m for m in pkg.manifest() if m.id == ole_el.get("binaryItemIDRef")), None)
                data = pkg.read(m.href) if m is not None else None
                info = OLE.describe(data) if data else None
                converting = bool(old.get("legacy")) and info is not None and info.legacy_chart is not None
                if converting:
                    xml = CH.build_chart_xml(new)
                elif info is None or info.chart_xml is None:
                    raise EditError("this OLE object is not a chart that can be edited")
                else:
                    xml = CH.apply_chart(info.chart_xml, old, new)
                if ole_el is self.reg.get(key):
                    self.legacy_kept[key] = (old, m.href, data, ole_el)
                    self._wrap_chart(key, ole_el, xml)
                pkg.write(m.href, OLE.chart_storage(xml, data, size))
                return self._chart_done(key, new)
            else:
                raise EditError("this object is not a chart")
        except ValueError as exc:
            raise EditError(str(exc)) from None
        if ole_el is not None:  # keep the OLE branch of the hp:switch in step
            m = next((m for m in pkg.manifest() if m.id == ole_el.get("binaryItemIDRef")), None)
            if m is not None and m.href in pkg:
                data = pkg.read(m.href)
                info = OLE.describe(data)
                if info is not None and info.chart_xml is not None:
                    pkg.write(m.href, OLE.chart_storage(xml, data, size))
        return self._chart_done(key, new)

    def _parent_of(self, el: ET.Element) -> tuple[str, ET.Element]:
        """(part name, parent element) of an element of the document's XML parts."""
        pkg = self.file.package
        for name in pkg.names():
            if name.startswith("Contents/") and name.endswith(".xml"):
                for parent in pkg.xml(name).root.iter():
                    if any(c is el for c in parent):
                        return name, parent
        raise EditError("the object is not in the document")

    def _swap_element(self, old: ET.Element, new: ET.Element) -> None:
        name, parent = self._parent_of(old)
        at = next(i for i, c in enumerate(parent) if c is old)
        new.tail, old.tail = old.tail, None
        parent[at] = new
        self.file.package.mark_dirty(name)

    def _new_chart_part(self, xml: bytes) -> str:
        pkg = self.file.package
        n = 1
        while f"Chart/chart{n}.xml" in pkg:
            n += 1
        pkg.write(f"Chart/chart{n}.xml", xml)
        return f"Chart/chart{n}.xml"

    def _wrap_chart(self, key: str, ole: ET.Element, xml: bytes) -> None:
        """A bare ``hp:ole`` with a chart becomes ``hp:switch`` > ``hp:case`` > ``hp:chart`` (with the chart part) and
        ``hp:default`` > the ``hp:ole``. 한글 draws nothing for the bare OLE object of an HWPX file [관찰: 한글 뷰어]."""
        name = self._new_chart_part(xml)
        switch = ET.Element(HP + "switch")
        case = ET.SubElement(switch, HP + "case", {HP + "required-namespace": "http://www.hancom.co.kr/hwpml/2016/ooxmlchart"})
        attrs = {k: ole.get(k, v) for k, v in (("id", "0"), ("zOrder", "0"), ("numberingType", "PICTURE"),
                                               ("textWrap", "TOP_AND_BOTTOM"), ("textFlow", "BOTH_SIDES"), ("lock", "0"),
                                               ("dropcapstyle", "None"))}
        chart = ET.SubElement(case, HP + "chart", {**attrs, "chartIDRef": name})
        for tag in ("sz", "pos", "outMargin", "caption", "shapeComment"):
            child = ole.find(HP + tag)
            if child is None:
                continue
            if tag == "caption":  # the chart gets the element the caption's paragraphs are known by
                at = next(i for i, c in enumerate(ole) if c is child)
                ole[at] = copy.deepcopy(child)
                chart.append(child)
            else:
                chart.append(copy.deepcopy(child))
        self._swap_element(ole, switch)
        ET.SubElement(switch, HP + "default").append(ole)
        self.reg.rebind(key, switch)

    def _unwrap_chart(self, key: str, ole: ET.Element) -> None:
        """Back to the bare ``hp:ole`` (undo)."""
        switch = self.reg.get(key)
        chart = switch.find(f"{HP}case/{HP}chart")
        cap = chart.find(HP + "caption")
        if cap is not None:
            for old in ole.findall(HP + "caption"):
                ole.remove(old)
            self._insert_caption(ole, cap)
        self.file.package.remove(chart.get("chartIDRef", ""))
        self._swap_element(switch, ole)
        self.reg.rebind(key, ole)

    def _chart_done(self, key: str, new: dict) -> bool:
        self.chart_base[key] = copy.deepcopy(new)
        return True

    def _build_chart(self, it: dict) -> ET.Element:
        """A new chart: the part ``Chart/chartN.xml`` and ``hp:switch`` > ``hp:case`` > ``hp:chart`` as 한글 writes it
        (no OLE branch: 한글 2024 opens that form without a prompt; see docs/editor-notes.md)."""
        chart, width, height = OLEA.new_chart_item(it)
        try:
            name = self._new_chart_part(CH.build_chart_xml(chart))
        except ValueError as exc:
            raise EditError(str(exc)) from None
        ctx = self.file._context()
        oid = str(ctx.new_id())
        switch = ET.Element(HP + "switch")
        case = ET.SubElement(switch, HP + "case", {HP + "required-namespace": "http://www.hancom.co.kr/hwpml/2016/ooxmlchart"})
        el = ET.SubElement(case, HP + "chart", {
            "id": oid, "zOrder": str(OBJ.new_z(it) or 0), "numberingType": "PICTURE", "textWrap": "TOP_AND_BOTTOM",
            "textFlow": "BOTH_SIDES", "lock": "0", "dropcapstyle": "None", "chartIDRef": name})
        ET.SubElement(el, HP + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                      "heightRelTo": "ABSOLUTE", "protect": "0"})
        ET.SubElement(el, HP + "pos", {"treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "0",
                                       "holdAnchorAndSO": "0", "vertRelTo": "PARA", "horzRelTo": "COLUMN",
                                       "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": "0", "horzOffset": "0"})
        ET.SubElement(el, HP + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
        key = self.reg.key(switch)
        self.created[str(it["tmp"])] = key
        self.pic_base[key] = (it["width"], it["height"])
        self.obj_base[key] = OBJ.new_base(it)
        self.chart_base[key] = copy.deepcopy(chart)
        if not it["inline"]:
            self._apply_object({**it, "c": key})
        self.obj_base[key] = OBJ.snapshot(it)
        self._new_caption(it, key)
        return switch

    def _rebuild(self, p: ET.Element, pj: dict) -> None:
        for name, ids in (("ps", self.para_ids), ("st", self.style_ids)):
            if pj.get(name, 0) not in ids:
                raise EditError(f"unknown {'paragraph shape' if name == 'ps' else 'style'} {pj.get(name)!r}")
        p.set("paraPrIDRef", str(pj.get("ps", 0)))
        p.set("styleIDRef", str(pj.get("st", 0)))
        p.set("pageBreak", "1" if pj.get("pageBreak") else "0")
        p.set("columnBreak", "1" if pj.get("columnBreak") else "0")
        children = list(p)
        firsts = [k for k, c in enumerate(children) if c.tag in (HP + "run", HP + "linesegarray")]
        at = firsts[0] if firsts else len(children)
        for c in children:
            if c.tag in (HP + "run", HP + "linesegarray"):
                p.remove(c)
        runs = self._runs(pj)
        for k, run in enumerate(runs):
            p.insert(at + k, run)

    def _check_cs(self, cs: object) -> str:
        if not isinstance(cs, int) or cs not in self.char_ids:
            raise EditError(f"unknown character shape {cs!r}")
        return str(cs)

    def _runs(self, pj: dict) -> list[ET.Element]:
        runs: list[ET.Element] = []
        state: dict = {"run": None, "t": None, "last": None}

        def new_run(cs: str) -> None:
            state["run"] = ET.Element(HP + "run", {"charPrIDRef": cs})
            runs.append(state["run"])
            state["t"] = state["last"] = None

        def ensure_t() -> ET.Element:
            if state["t"] is None:
                state["t"] = ET.SubElement(state["run"], HP + "t")
                state["last"] = None
            return state["t"]

        def add_text(text: str) -> None:
            t = ensure_t()
            last = state["last"]
            if last is None:
                t.text = (t.text or "") + text
            else:
                last.tail = (last.tail or "") + text

        def add_child(el: ET.Element) -> None:
            t = ensure_t()
            el.tail = None
            t.append(el)
            state["last"] = el

        for it in pj["items"]:
            cs = self._check_cs(it["cs"])
            if state["run"] is None or state["run"].get("charPrIDRef") != cs:
                new_run(cs)
            if "t" in it:
                buf = []
                for ch in it["t"]:
                    name = ELEMENT_OF_CHAR.get(ch)
                    if name is None:
                        if ord(ch) >= 32:
                            buf.append(ch)
                        continue
                    if buf:
                        add_text("".join(buf))
                        buf = []
                    add_child(ET.Element(HP + name))
                if buf:
                    add_text("".join(buf))
            elif "c" not in it and it.get("kind") == "marker":
                el = ET.Element(HP + it["name"], {"Id": str(it["id"]), "TcId": str(it["tc"])})
                if it["name"].endswith("End"):
                    el.set("paraend", str(it.get("paraend", 0)))
                key = self.reg.key(el)
                self.markers.add(key)
                self.created[str(it["tmp"])] = key
                add_child(el)
            elif "c" not in it:
                el = self._build_control(it)
                el.tail = None
                state["run"].append(el)
                state["t"] = ET.SubElement(state["run"], HP + "t")  # Hancom closes a table's run with an empty hp:t
                state["last"] = None
            else:
                el = self.reg.get(it["c"])
                if not isinstance(el, ET.Element):
                    raise EditError(f"unknown control {it['c']!r}")
                if it["c"] in self.markers:
                    add_child(el)
                elif it["c"] in self.split:
                    old = self.split[it["c"]]
                    wrap = ET.Element(old.tag, dict(old.attrib))
                    wrap.append(el)
                    state["run"].append(wrap)
                    state["t"] = state["last"] = None
                else:
                    el.tail = None
                    state["run"].append(el)
                    state["t"] = state["last"] = None
        ecs = self._check_cs(pj.get("ecs", 0))
        if state["run"] is None or state["run"].get("charPrIDRef") != ecs:
            new_run(ecs)
        return runs

    # -- saving --

    def to_bytes(self) -> bytes:
        return self.file.to_bytes()


__all__ = ["HwpxAdapter"]
