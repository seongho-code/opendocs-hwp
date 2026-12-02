"""Tab definitions (``hh:tabPr`` / ``HWPTAG_TAB_DEF``) for the editor model.

``model["tabDefs"]`` lists the document's tab definitions by id, then the ones made in the editor (append-only,
like the shape tables)::

    {"id", "autoLeft", "autoRight", "items": [{"pos", "type": LEFT|RIGHT|CENTER|DECIMAL, "leader": <border type>}]}

``pos`` is in HWPUNIT, measured like the editor's default tab stops (from the paragraph's left margin) [추정].
A paragraph shape points at one with ``tabDef`` (an editable shape field, see common.py). The table-of-contents
lines use a right tab at the text width with a dot leader.

[관찰] HWPX keeps each item in both branches of an ``hp:switch`` (the ``HwpUnitChar`` case in HWPUNIT, the default
branch with the doubled value); HWP 5.0 stores the doubled value (``<i pos><B type><B leader><H 0>`` after
``<I attr><i count>``, attr bit 0 = auto left tab, bit 1 = auto right tab).
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from typing import Any

from ..hwpx import namespaces as ns
from .common import BORDER_TYPES, EditError

HP = "{%s}" % ns.HP
HH = "{%s}" % ns.HH
TYPES = ["LEFT", "RIGHT", "CENTER", "DECIMAL"]
MAX_NEW = 64
MAX_ITEMS = 16


def _int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def check_new(model: dict, count: int) -> list[dict]:
    """The tab definitions the editor added past the document's ``count``, checked."""
    tabs = model.get("tabDefs")
    if tabs is None:
        return []
    if not isinstance(tabs, list) or len(tabs) < count:
        raise EditError("the tab definition table is shorter than the document's")
    if len(tabs) - count > MAX_NEW:
        raise EditError("too many new tab definitions")
    out = []
    for i in range(count, len(tabs)):
        t = tabs[i]
        if not isinstance(t, dict) or t.get("id") != i:
            raise EditError(f"new tab definition {i} has a wrong id")
        items = t.get("items")
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise EditError(f"tab definition {i} has bad items")
        clean = []
        for it in items:
            ok = (isinstance(it, dict) and isinstance(it.get("pos"), int) and not isinstance(it["pos"], bool)
                  and 0 <= it["pos"] <= 10_000_000 and it.get("type") in TYPES and it.get("leader") in BORDER_TYPES)
            if not ok:
                raise EditError(f"tab definition {i} has a bad item")
            clean.append({"pos": it["pos"], "type": it["type"], "leader": it["leader"]})
        clean.sort(key=lambda x: x["pos"])
        out.append({"id": i, "autoLeft": bool(t.get("autoLeft")), "autoRight": bool(t.get("autoRight")), "items": clean})
    return out


def check_refs(model: dict, count: int) -> None:
    """Paragraph shapes may only use tab definitions that exist."""
    tabs = model.get("tabDefs")
    total = len(tabs) if isinstance(tabs, list) else count
    for ps in model.get("paraShapes") or []:
        if isinstance(ps, dict) and isinstance(ps.get("tabDef"), int) and ps["tabDef"] >= max(total, 1):
            raise EditError(f"a paragraph shape points at tab definition {ps['tabDef']}, which does not exist")


# -- HWPX ---------------------------------------------------------------------------------------------------------

def hwpx_export(tab_prs: list[ET.Element]) -> list[dict]:
    by_id = {}
    for el in tab_prs:
        case = next(iter(el.iter(HP + "case")), None)
        source = case if case is not None else el
        items = []
        for it in source.iter(HH + "tabItem"):
            kind = it.get("type", "LEFT")
            leader = it.get("leader", "NONE")
            items.append({"pos": _int(it.get("pos")), "type": kind if kind in TYPES else "LEFT",
                          "leader": leader if leader in BORDER_TYPES else "NONE"})
        k = _int(el.get("id"))
        by_id[k] = {"id": k, "autoLeft": el.get("autoTabLeft") == "1", "autoRight": el.get("autoTabRight") == "1",
                    "items": items}
    if not by_id:
        return []
    return [by_id.get(k, {"id": k, "autoLeft": False, "autoRight": False, "items": []}) for k in range(max(by_id) + 1)]


def hwpx_add(header, added: list[dict]) -> None:
    if not added:
        return
    container = header._container("tabProperties")
    for t in added:
        el = ET.SubElement(container, HH + "tabPr", {"id": str(t["id"]), "autoTabLeft": "1" if t["autoLeft"] else "0",
                                                      "autoTabRight": "1" if t["autoRight"] else "0"})
        if t["items"]:
            sw = ET.SubElement(el, HP + "switch")
            case = ET.SubElement(sw, HP + "case", {HP + "required-namespace": ns.HWPUNITCHAR})
            default = ET.SubElement(sw, HP + "default")
            for it in t["items"]:
                ET.SubElement(case, HH + "tabItem", {"pos": str(it["pos"]), "type": it["type"], "leader": it["leader"],
                                                      "unit": "HWPUNIT"})
                ET.SubElement(default, HH + "tabItem", {"pos": str(it["pos"] * 2), "type": it["type"],
                                                         "leader": it["leader"]})
    container.set("itemCnt", str(len(container.findall(HH + "tabPr"))))
    header._dirty()


# -- HWP 5.0 ------------------------------------------------------------------------------------------------------

def hwp5_parse(data: bytes) -> dict:
    attr, count = struct.unpack_from("<Ii", data, 0)
    items = []
    for k in range(max(0, min(count, 64))):
        if 8 + 8 * k + 8 > len(data):
            break
        pos, kind, leader = struct.unpack_from("<iBB", data, 8 + 8 * k)
        items.append({"pos": pos // 2, "type": TYPES[kind] if kind < 4 else "LEFT",
                      "leader": BORDER_TYPES[leader] if leader < len(BORDER_TYPES) else "NONE"})
    return {"autoLeft": bool(attr & 1), "autoRight": bool(attr & 2), "items": items}


def hwp5_export(records: list[Any], tag: int) -> list[dict]:
    out = []
    for r in records:
        if r.tag == tag:
            try:
                t = hwp5_parse(r.data)
            except struct.error:
                t = {"autoLeft": False, "autoRight": False, "items": []}
            out.append({"id": len(out)} | t)
    return out


def hwp5_bytes(t: dict) -> bytes:
    data = struct.pack("<Ii", (1 if t["autoLeft"] else 0) | (2 if t["autoRight"] else 0), len(t["items"]))
    for it in t["items"]:
        data += struct.pack("<iBBH", it["pos"] * 2, TYPES.index(it["type"]), BORDER_TYPES.index(it["leader"]), 0)
    return data
