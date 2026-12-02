"""Tables round 2: table placement and margins of known tables, cell flags, border diagonals.

The structure of a table (rows, columns, cells, sizes, border fills) is handled by ``common.table_struct`` and the
adapters' ``_apply_table``. What this module adds:

* the *properties* of a known table that are not structure: ``inline`` (글자처럼 취급), ``pos``, ``outMargin``,
  ``inMargin`` (default cell margin) and ``pageBreak``. As for pictures, only what differs from the exported value
  (``props_snapshot``) is checked and written, so an untouched table stays byte-identical.
* the cell flags (checked in common.check_table) ``protect`` (셀 보호), ``oneLine`` (한 줄로 입력) and ``name`` (field name, HWPX only).
* the diagonal flags of a border fill (``diag``: {slash, backSlash}).
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwpx import namespaces as ns
from . import objects as OBJ
from .common import EditError

HP = "{%s}" % ns.HP

PAGE_BREAKS = ("CELL", "TABLE", "NONE")
#: HWP5 TABLE attribute bits 0-1, the inverse of the adapters' export mapping (0 NONE, 1 TABLE, 2 CELL)
HWP5_BREAK_BITS = {"NONE": 0, "TABLE": 1, "CELL": 2}


def props_snapshot(it: dict) -> dict:
    """The placement part of a table item that the editor may change."""
    snap = OBJ.snapshot({k: it.get(k) for k in ("inline", "pos", "outMargin", "width", "height")})
    snap.pop("size", None)
    for k in ("rot", "z"):
        snap.pop(k, None)
    snap["inMargin"] = list(it.get("inMargin") or [0, 0, 0, 0])
    snap["pageBreak"] = it.get("pageBreak", "CELL")
    return snap


def props_changes(base: dict, it: dict) -> dict:
    """{"inline", "pos", "outMargin", "inMargin", "pageBreak"} the editor changed (checked)."""
    now = props_snapshot(it)
    out: dict = {}
    if now["inline"] != base["inline"]:
        if not isinstance(it.get("inline"), bool):
            raise EditError("inline must be true or false")
        out["inline"] = now["inline"]
    pos = {}
    for k, v in now["pos"].items():
        if base["pos"].get(k, v) != v:
            OBJ._check_pos_value(k, v)
            pos[k] = v
    if pos:
        out["pos"] = pos
    if now["outMargin"] != base["outMargin"]:
        out["outMargin"] = OBJ._check_margin(it.get("outMargin"))
    if now["inMargin"] != base["inMargin"]:
        out["inMargin"] = OBJ._check_margin(it.get("inMargin"), "table cell margin")
    if now["pageBreak"] != base["pageBreak"]:
        if now["pageBreak"] not in PAGE_BREAKS:
            raise EditError(f"bad table page break: {now['pageBreak']!r}")
        out["pageBreak"] = now["pageBreak"]
    return out


def hwpx_apply_props(tbl: ET.Element, ch: dict) -> None:
    OBJ.hwpx_apply(tbl, ch)
    if "inMargin" in ch:
        el = tbl.find(HP + "inMargin")
        if el is None:
            el = ET.SubElement(tbl, HP + "inMargin")
        for k, v in zip(("left", "right", "top", "bottom"), ch["inMargin"]):
            el.set(k, str(v))
    if "pageBreak" in ch:
        tbl.set("pageBreak", ch["pageBreak"])


def hwp5_apply_props(ctrl, ch: dict) -> None:
    """Write the changes into the CTRL_HEADER and TABLE records of a table control node."""
    if {"inline", "pos", "outMargin"} & set(ch):
        ctrl.rec.data = OBJ.hwp5_apply_place(ctrl.rec.data, ch)
    table = ctrl.child(R.TAG_TABLE)
    if table is None:
        raise EditError("the control is not a table")
    d = bytearray(table.rec.data)
    if "inMargin" in ch:
        struct.pack_into("<4H", d, 10, *ch["inMargin"])
    if "pageBreak" in ch:
        (attr,) = struct.unpack_from("<I", d)
        struct.pack_into("<I", d, 0, (attr & ~3) | HWP5_BREAK_BITS[ch["pageBreak"]])
    table.rec.data = bytes(d)
