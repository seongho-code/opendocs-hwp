"""Headers, footers, page numbers, footnotes and endnotes made in the editor.

These are new controls in the sense of app/common.py (``tmp`` + ``kind`` + fields):

``header`` / ``footer``  ``{apply: BOTH|EVEN|ODD, lists: [{tmp, vAlign, width, height, paragraphs}]}``
                         (width/height: the text area, HWPUNIT). A section holds at most one of each
                         kind and ``apply``, in its first paragraph like 한글 writes it.
``pageNum``              ``{pos, format, sideChar}`` (``prefix``/``suffix`` are not written).
``footnote`` / ``endnote``  ``{number, lists: [{tmp, paragraphs}]}``; the first paragraph of the list starts
                         with a new ``autoNum`` control (``numType`` FOOTNOTE/ENDNOTE, ``number``,
                         ``format``, ``suffix``), then the note's text.
``autoNum``              ``{numType, number, format, prefix, suffix, sup}``.

Both adapters call ``build_hwpx`` / ``build_hwp5`` from ``_build_control`` and ``check_model`` from
``apply``. The HWP 5.0 records follow ``hwp5.writer.SectionWriter`` (verified in 한글's viewer for
documents converted from HWPX); the HWPX elements follow ``HwpxDocument``'s own output.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwp5.writer import SectionWriter, _cid, _ctrl_chars
from ..hwpx import namespaces as ns
from .common import (
    AUTO_NUMBER_TYPES, NUM_FORMATS, PAGE_NUMBER_POSITIONS, V_ALIGNS, EditError, _int_in,
)

HP = "{%s}" % ns.HP

FURNITURE_KINDS = {"header", "footer", "pageNum", "footnote", "endnote", "autoNum"}
APPLY_TYPES = ("BOTH", "EVEN", "ODD")
NOTE_ZONES = {"header", "footer", "footnote", "endnote"}
#: Where the id counter of header/footer/note elements starts (as the HWPX writer does).
ID_BASE = 1_000_000_000


# -- checks ---------------------------------------------------------------------


def _char(value: object, what: str) -> str:
    if value is None or value == "":
        return ""
    if not (isinstance(value, str) and len(value) == 1 and 0x20 <= ord(value) <= 0xFFFF):
        raise EditError(f"bad {what}: {value!r}")
    return value


def _one_list(it: dict) -> dict:
    lists = it.get("lists")
    if not (isinstance(lists, list) and len(lists) == 1 and isinstance(lists[0], dict)):
        raise EditError(f"a {it.get('kind')} needs exactly one paragraph list")
    if not lists[0].get("paragraphs"):
        raise EditError(f"a {it.get('kind')} needs a paragraph")
    return lists[0]


def check_item(it: dict) -> None:
    """Fields of a new header/footer/page number/note/auto number."""
    kind = it.get("kind")
    if kind in ("header", "footer"):
        if it.get("apply") not in APPLY_TYPES:
            raise EditError(f"bad {kind} page type {it.get('apply')!r}")
        lst = _one_list(it)
        if lst.get("vAlign", "TOP") not in V_ALIGNS:
            raise EditError("bad header/footer alignment")
        for k in ("width", "height"):
            if not _int_in(lst.get(k), 0, 0xFFFFFFF):
                raise EditError(f"bad {kind} text area {k}")
    elif kind == "pageNum":
        if it.get("pos") not in PAGE_NUMBER_POSITIONS or it.get("pos") == "NONE":
            raise EditError(f"bad page number position {it.get('pos')!r}")
        if it.get("format") not in NUM_FORMATS:
            raise EditError(f"bad page number format {it.get('format')!r}")
        _char(it.get("sideChar"), "page number side character")
    elif kind in ("footnote", "endnote"):
        _one_list(it)
        if not _int_in(it.get("number"), 1, 65535):
            raise EditError(f"bad {kind} number")
        auto = note_auto(it)
        if auto is not None and auto.get("format", "DIGIT") not in NUM_FORMATS:
            raise EditError(f"bad {kind} number format {auto.get('format')!r}")
    elif kind == "autoNum":
        if it.get("numType") not in AUTO_NUMBER_TYPES:
            raise EditError(f"bad auto number type {it.get('numType')!r}")
        if it.get("format", "DIGIT") not in NUM_FORMATS:
            raise EditError(f"bad auto number format {it.get('format')!r}")
        if not _int_in(it.get("number", 1), 0, 65535):
            raise EditError("bad auto number")
        for k in ("prefix", "suffix"):
            _char(it.get(k), f"auto number {k}")


def check_model(model: dict) -> None:
    """Where new furniture may go: headers, footers and page numbers in a section's own paragraphs
    (one per kind and page type), notes anywhere except in headers, footers and notes."""
    for sec in model["sections"]:
        seen: dict[tuple, int] = {}
        new_here: set[tuple] = set()

        def visit(paragraphs: list[dict], zone: str, top: bool) -> None:
            for p in paragraphs:
                for it in p["items"]:
                    if "t" in it:
                        continue
                    is_new = "c" not in it
                    kind = it.get("kind")
                    if top and kind in ("header", "footer", "pageNum"):
                        mark = (kind, it.get("apply") if kind != "pageNum" else None)
                        seen[mark] = seen.get(mark, 0) + 1
                        if is_new:
                            new_here.add(mark)
                    elif is_new and kind in ("header", "footer", "pageNum"):
                        raise EditError(f"a {kind} can only be placed in the body of a section")
                    elif is_new and kind in ("footnote", "endnote") and zone in NOTE_ZONES:
                        raise EditError(f"a {kind} cannot be placed in a {zone}")
                    for lst in it.get("lists", ()):
                        inner = kind if kind in NOTE_ZONES else zone
                        visit(lst["paragraphs"], inner, False)

        visit(sec["paragraphs"], "body", True)
        for mark in new_here:
            if seen[mark] > 1:
                raise EditError(f"a section can hold only one {mark[0]}{' for ' + mark[1] if mark[1] else ''}")


def note_auto(it: dict) -> dict | None:
    """The auto number control that starts a note's text, if its first paragraph has one."""
    lst = it["lists"][0]
    for item in lst["paragraphs"][0]["items"]:
        if "t" not in item and item.get("kind") == "autoNum":
            return item
    return None


# -- HWPX -----------------------------------------------------------------------


def _hwpx_next_id(ad) -> int:
    cur = getattr(ad, "_furniture_id", None)
    if cur is None:
        cur = ID_BASE
        for section in ad.file.sections:
            for el in section.root.iter():
                name = el.tag.rsplit("}", 1)[-1]
                for attr in ("id", "instId"):
                    if name in ("header", "footer", "footNote", "endNote") and el.get(attr, "").isdigit():
                        cur = max(cur, int(el.get(attr)))
    cur += 1
    ad._furniture_id = cur
    return cur


def _hwpx_sub(ad, holder: ET.Element, lst: dict, v_align: str, width: int, height: int) -> None:
    sub = ET.SubElement(holder, HP + "subList", {
        "id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK", "vertAlign": v_align,
        "linkListIDRef": "0", "linkListNextIDRef": "0", "textWidth": str(width), "textHeight": str(height),
        "hasTextRef": "0", "hasNumRef": "0"})
    lst["key"] = ad.reg.key(sub)
    if lst.get("tmp"):
        ad.created[str(lst["tmp"])] = lst["key"]
    ad._apply_container(sub, lst["paragraphs"])


def build_hwpx(ad, it: dict) -> ET.Element:
    """The ``hp:ctrl`` element of a new furniture control (``ad`` is the HwpxAdapter)."""
    check_item(it)
    kind = it["kind"]
    ctrl = ET.Element(HP + "ctrl")
    if kind in ("header", "footer"):
        lst = it["lists"][0]
        body = ET.SubElement(ctrl, HP + kind, {"id": str(_hwpx_next_id(ad)), "applyPageType": it["apply"]})
        _hwpx_sub(ad, body, lst, lst.get("vAlign", "TOP"), lst["width"], lst["height"])
    elif kind == "pageNum":
        ET.SubElement(ctrl, HP + "pageNum", {"pos": it["pos"], "formatType": it["format"],
                                             "sideChar": it.get("sideChar") or ""})
    elif kind in ("footnote", "endnote"):
        auto = note_auto(it)
        suffix = (auto or {}).get("suffix") or ")"
        body = ET.SubElement(ctrl, HP + ("footNote" if kind == "footnote" else "endNote"), {
            "number": str(it["number"]), "suffixChar": str(ord(suffix)), "instId": str(_hwpx_next_id(ad))})
        _hwpx_sub(ad, body, it["lists"][0], "TOP", 0, 0)
    else:  # autoNum
        auto = ET.SubElement(ctrl, HP + "autoNum", {"num": str(it.get("number", 1)), "numType": it["numType"]})
        ET.SubElement(auto, HP + "autoNumFormat", {
            "type": it.get("format", "DIGIT"), "userChar": "", "prefixChar": it.get("prefix") or "",
            "suffixChar": it.get("suffix") or "", "supscript": "1" if it.get("sup") else "0"})
    ad.created[str(it["tmp"])] = ad.reg.key(ctrl)
    return ctrl


# -- HWP 5.0 --------------------------------------------------------------------


def _hwp5_scan(ad) -> None:
    """Serial numbers of the headers and footers and the highest note instance id in the file."""
    serial = {"head": 0, "foot": 0}
    inst = ID_BASE

    def visit(nodes) -> None:
        nonlocal inst
        for n in nodes:
            if n.rec.tag == R.TAG_CTRL_HEADER and len(n.rec.data) >= 4:
                cid = n.rec.data[:4][::-1].decode("latin-1")
                if cid in ("head", "foot"):
                    serial[cid] += 1
                elif cid in ("fn  ", "en  ") and len(n.rec.data) >= 20:
                    inst = max(inst, struct.unpack_from("<I", n.rec.data, 16)[0])
            visit(n.children)

    for roots in ad.trees:
        visit(roots)
    ad._furniture = {"serial": serial, "inst": inst}


def _hwp5_state(ad) -> dict:
    if getattr(ad, "_furniture", None) is None:
        _hwp5_scan(ad)
    return ad._furniture


def _hwp5_list(ad, node, lst: dict, level: int, head: bytes):
    """A LIST_HEADER (``head`` is its data after the paragraph count) and its paragraphs under ``node``."""
    from .hwp5_model import Node

    lh = Node(R.Record(R.TAG_LIST_HEADER, level + 1, struct.pack("<h", 1) + head))
    lst["key"] = ad.reg.key(lh)
    if lst.get("tmp"):
        ad.created[str(lst["tmp"])] = lst["key"]
    paras = ad._apply_list(lst["paragraphs"], level + 1, lh)
    lh.rec.data = struct.pack("<h", len(paras)) + lh.rec.data[2:]
    node.children += [lh] + paras


def build_hwp5(ad, it: dict, level: int):
    """(the control's 8 WCHARs, its record tree at ``level``) of a new furniture control."""
    from .hwp5_model import Node

    check_item(it)
    kind = it["kind"]
    state = _hwp5_state(ad)
    if kind in ("header", "footer"):
        cid = "head" if kind == "header" else "foot"
        state["serial"][cid] += 1
        page = {"BOTH": 0, "EVEN": 1, "ODD": 2}[it["apply"]]
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, _cid(cid) + struct.pack("<II", page, state["serial"][cid])))
        lst = it["lists"][0]
        prop = {"TOP": 0, "CENTER": 1, "BOTTOM": 2}[lst.get("vAlign", "TOP")] << 5
        # text area size, reference flags and 16 zero bytes follow the list property (as 한글 writes them)
        head = struct.pack("<HI", 0, prop) + struct.pack("<IIBB", lst["width"], lst["height"], 0, 0) + b"\x00" * 16
        _hwp5_list(ad, node, lst, level, head)
        code = 16
    elif kind == "pageNum":
        c = ET.Element(HP + "pageNum", {"pos": it["pos"], "formatType": it["format"], "sideChar": it.get("sideChar") or ""})
        cid = "pgnp"
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, _cid(cid) + SectionWriter.page_number(c)))
        code = 21
    elif kind in ("footnote", "endnote"):
        cid = "fn  " if kind == "footnote" else "en  "
        auto = note_auto(it) or {}
        state["inst"] += 1
        data = _cid(cid) + struct.pack("<IHHII", it["number"], ord(auto.get("prefix") or "\0"),
                                       ord(auto.get("suffix") or ")"),
                                       NUM_FORMATS.index(auto.get("format", "DIGIT")), state["inst"] & 0xFFFFFFFF)
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, data))
        _hwp5_list(ad, node, it["lists"][0], level, struct.pack("<HI", 0, 0) + b"\x00" * 8)
        code = 17
    else:  # autoNum
        c = ET.Element(HP + "autoNum", {"num": str(it.get("number", 1)), "numType": it["numType"]})
        ET.SubElement(c, HP + "autoNumFormat", {
            "type": it.get("format", "DIGIT"), "userChar": "", "prefixChar": it.get("prefix") or "",
            "suffixChar": it.get("suffix") or "", "supscript": "1" if it.get("sup") else "0"})
        cid = "atno"
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, _cid(cid) + SectionWriter.auto_number(c)))
        code = 18
    raw = _ctrl_chars(code, _cid(cid))
    key = ad.reg.key(node)
    ad.raw[key] = raw
    ad.created[str(it["tmp"])] = key
    return raw, node
