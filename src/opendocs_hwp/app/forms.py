"""양식 개체 (form objects) in the editor, shared by the HWPX and HWP 5.0 adapters.

The model item of a form object is an object item (``inline``, ``width``, ``height``, ``pos``, ... as in
objects.py) of ``kind: "form"`` plus::

    form          "check" | "radio" | "button" | "edit" | "combo" | "list" | "scroll"
    name, groupName, foreColor ("#RRGGBB"), backColor, borderType (int), drawFrame, enabled (bool), charShape (int,
    the form's own character shape id; the item's ``cs`` stays the paragraph's)
    check/radio/button:  caption, value ("UNCHECKED" | "CHECKED" | "INDETERMINATE"), radioGroupName, backStyle
                         ("TRANSPARENT" | "OPAQUE"), triState
    edit:                text, multiLine, align ("LEFT" | "CENTER" | "RIGHT"), readOnly
    combo/list:          items [{"text", "value"}], selected (the selected value)
    scroll:              value (int), min, max, scrollType ("HORIZONTAL" | "VERTICAL")

A new form object follows the new-control protocol (common.py): ``tmp``, ``cs``, ``kind: "form"``, ``form``,
``inline: true``, ``width``, ``height`` and the fields above (missing ones take the defaults of ``NEW``). The editor
may change the fields in ``EDITABLE`` and the size of a known object; only what differs from the exported value is
written back, so an unchanged object stays byte-identical. Files: HWPX ``hp:btn`` ... ``hp:scrollBar`` and HWP 5.0
``form`` CTRL_HEADER + FORM_OBJECT, see hwp5/formobj.py for the formats.
"""

from __future__ import annotations

import secrets
import xml.etree.ElementTree as ET

from ..hwp5 import formobj as FO
from ..hwpx import namespaces as ns
from .common import EditError

HP = "{%s}" % ns.HP

MAX_BOX = 0xFFFFFF
MAX_TEXT = 4000
MAX_ITEMS = 500
EDITABLE = ("name", "groupName", "caption", "value", "radioGroupName", "backStyle", "foreColor", "backColor",
            "borderType", "drawFrame", "enabled", "text", "items", "selected", "min", "max", "scrollType")
BUTTONS = ("btn", "checkBtn", "radioBtn")

#: kind -> (width, height, backColor, borderType, caption prefix, name prefix) of a new object
NEW = {
    "btn": (7087, 1984, "#F0F0F0", 4, "명령 단추", "PushButton"),
    "checkBtn": (9921, 1984, "#FFFFFF", 0, "선택 상자", "CheckBox"),
    "radioBtn": (8504, 1984, "#FFFFFF", 0, "라디오 단추", "RadioButton"),
    "edit": (7087, 1984, "#FFFFFF", 5, "", "Edit"),
    "comboBox": (9921, 1984, "#F0F0F0", 5, "", "ComboBox"),
    "listBox": (9921, 4960, "#FFFFFF", 5, "", "ListBox"),
    "scrollBar": (7087, 1984, "#F0F0F0", 0, "", "ScrollBar"),
}


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _color_ok(v: object) -> bool:
    return isinstance(v, str) and len(v) == 7 and v[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in v[1:])


def _text_ok(v: object, limit: int = MAX_TEXT, multi: bool = False) -> bool:
    if not isinstance(v, str) or len(v) > limit:
        return False
    if any(ord(c) < 32 and not (multi and c in "\n\r\t") for c in v):
        return False
    return not any(0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in v)


# ---------------------------------------------------------------------------
# Form <-> model fields
# ---------------------------------------------------------------------------


def export(f: FO.Form) -> dict:
    a = f.attrs
    d: dict = {"form": FO.EDITOR_NAME[f.kind], "name": a["name"], "groupName": a["groupName"],
               "foreColor": a["foreColor"], "backColor": a["backColor"], "borderType": _int(a["borderTypeIDRef"]),
               "drawFrame": a["drawFrame"] == "1", "enabled": a["enabled"] == "1", "charShape": _int(a["charPrIDRef"])}
    if f.kind in BUTTONS:
        d.update({"caption": a["caption"], "value": a["value"], "radioGroupName": a["radioGroupName"],
                  "backStyle": a["backStyle"], "triState": a["triState"] == "1"})
    elif f.kind == "edit":
        d.update({"text": f.text, "multiLine": a["multiLine"] == "1", "align": a["alignText"], "readOnly": a["readOnly"] == "1"})
    elif f.kind in ("comboBox", "listBox"):
        d.update({"items": [{"text": t, "value": v} for t, v in f.items], "selected": a["selectedValue"]})
    elif f.kind == "scrollBar":
        d.update({"value": _int(a["value"]), "min": _int(a["min"]), "max": _int(a["max"]),
                  "scrollType": a["type"]})
    return d


def _int(v: str | None, default: int = 0) -> int:
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


def snapshot(it: dict) -> tuple:
    """What may change on a known form object, as exported."""
    return (tuple(repr(it.get(k)) for k in EDITABLE), it.get("width"), it.get("height"))


def check_fields(it: dict, kind: str) -> None:
    """EditError unless the editable fields of ``it`` are valid for the kind (only the present ones are checked)."""
    for k in ("name", "groupName", "caption", "radioGroupName", "selected"):
        if k in it and not _text_ok(it[k], 255):
            raise EditError(f"bad form object {k}: {it[k]!r}")
    if "text" in it and not _text_ok(it["text"], MAX_TEXT, True):
        raise EditError("bad form object text")
    if "value" in it:
        if kind == "scrollBar":
            if not _is_int(it["value"]):
                raise EditError("bad scroll bar value")
        elif it["value"] not in ("UNCHECKED", "CHECKED", "INDETERMINATE"):
            raise EditError(f"bad form object value: {it['value']!r}")
    if "backStyle" in it and it["backStyle"] not in ("TRANSPARENT", "OPAQUE"):
        raise EditError("bad form object back style")
    for k in ("foreColor", "backColor"):
        if k in it and not _color_ok(it[k]):
            raise EditError(f"bad form object {k}: {it[k]!r}")
    if "borderType" in it and not (_is_int(it["borderType"]) and 0 <= it["borderType"] <= 31):
        raise EditError("bad form object border type")
    for k in ("drawFrame", "enabled"):
        if k in it and not isinstance(it[k], bool):
            raise EditError(f"bad form object {k}")
    if "items" in it:
        items = it["items"]
        if not isinstance(items, list) or len(items) > MAX_ITEMS or not all(
                isinstance(i, dict) and _text_ok(i.get("text"), 255) and _text_ok(i.get("value"), 255) for i in items):
            raise EditError("bad form object items")
    for k in ("min", "max"):
        if k in it and not _is_int(it[k]):
            raise EditError(f"bad scroll bar {k}")
    if "scrollType" in it and it["scrollType"] not in ("HORIZONTAL", "VERTICAL"):
        raise EditError("bad scroll bar type")


def check_box(it: dict) -> tuple[int, int]:
    w, h = it.get("width"), it.get("height")
    if not (_is_int(w) and _is_int(h) and 1 <= w <= MAX_BOX and 1 <= h <= MAX_BOX):
        raise EditError("bad form object size")
    return w, h


def kind_of(it: dict) -> str:
    kind = FO.KIND_OF_EDITOR.get(it.get("form"))
    if kind is None:
        raise EditError(f"unknown form object kind {it.get('form')!r}")
    return kind


def changes(base: tuple, it: dict, kind: str) -> tuple[dict, int, int] | None:
    """(fields, width, height) when the editor changed the object, else None; values are checked only then."""
    if snapshot(it) == base:
        return None
    check_fields(it, kind)
    w, h = check_box(it)
    return {k: it[k] for k in EDITABLE if k in it}, w, h


def apply_fields(f: FO.Form, fields: dict) -> None:
    """Write the editor's fields into the Form."""
    a = f.attrs
    simple = {"name": "name", "groupName": "groupName", "caption": "caption", "radioGroupName": "radioGroupName",
              "backStyle": "backStyle", "foreColor": "foreColor", "backColor": "backColor",
              "selected": "selectedValue", "scrollType": "type"}
    for k, attr in simple.items():
        if k in fields and attr in a:
            a[attr] = fields[k].upper() if k in ("foreColor", "backColor") else fields[k]
    if "value" in fields and "value" in a:
        a["value"] = str(fields["value"])
    for k, attr in (("min", "min"), ("max", "max")):
        if k in fields and attr in a:
            a[attr] = str(fields[k])
    if "borderType" in fields:
        a["borderTypeIDRef"] = str(fields["borderType"])
    for k, attr in (("drawFrame", "drawFrame"), ("enabled", "enabled")):
        if k in fields:
            a[attr] = "1" if fields[k] else "0"
    if "text" in fields and f.kind == "edit":
        f.text = fields["text"]
    if "items" in fields and f.kind in ("comboBox", "listBox"):
        f.items = [(i["text"], i["value"]) for i in fields["items"]]


def new_form(it: dict, tab_order: int) -> tuple[FO.Form, int, int]:
    """(Form, width, height) of a new item, with the defaults for what the item leaves out."""
    kind = kind_of(it)
    if it.get("inline") is not True:
        raise EditError("a form object is inserted as a character")
    w0, h0, back, border, cap, prefix = NEW[kind]
    f = FO.Form(kind)
    f.attrs.update({"backColor": back, "borderTypeIDRef": str(border), "tabOrder": str(tab_order),
                    "name": f"{prefix}{tab_order}"})
    if kind in BUTTONS:
        f.attrs["caption"] = f"{cap}{tab_order}"
    if kind == "scrollBar":
        f.attrs.update({"min": "0", "max": "100", "value": "0", "smallChange": "1", "largeChange": "10"})
    it = {"width": w0, "height": h0, **it}
    check_fields(it, kind)
    w, h = check_box(it)
    apply_fields(f, {k: it[k] for k in EDITABLE if k in it})
    if "charShape" in it and _is_int(it["charShape"]) and it["charShape"] >= 0:
        f.attrs["charPrIDRef"] = str(it["charShape"])
    return f, w, h


# ---------------------------------------------------------------------------
# HWPX elements
# ---------------------------------------------------------------------------


def hwpx_element(f: FO.Form, width: int, height: int, z_order: int = 0) -> ET.Element:
    """A new inline form element the way 한글 writes one [관찰: hwpxlib SimpleButtons/SimpleComboBox/SimpleEdit]."""
    attrs = {"id": str(1_000_000_001 + secrets.randbelow(1_000_000_000)), "zOrder": str(z_order),
             "numberingType": "NONE", "textWrap": "TOP_AND_BOTTOM", "textFlow": "BOTH_SIDES", "lock": "0",
             "dropcapstyle": "None"}
    attrs.update({a: f.attrs[a] for a in FO.attr_order(f.kind)})
    el = ET.Element(HP + f.kind, attrs)
    ET.SubElement(el, HP + "formCharPr", {a: f.attrs[a] for a in FO.CHAR_ATTRS})
    for tag, a, text in FO.element_children(f):
        child = ET.SubElement(el, HP + tag, a)
        if text is not None:
            child.text = text
    ET.SubElement(el, HP + "sz", {"width": str(width), "widthRelTo": "ABSOLUTE", "height": str(height),
                                  "heightRelTo": "ABSOLUTE", "protect": "0"})
    ET.SubElement(el, HP + "pos", {
        "treatAsChar": "1", "affectLSpacing": "0", "flowWithText": "1", "allowOverlap": "1", "holdAnchorAndSO": "0",
        "vertRelTo": "PARA", "horzRelTo": "COLUMN", "vertAlign": "TOP", "horzAlign": "LEFT", "vertOffset": "0",
        "horzOffset": "0"})
    ET.SubElement(el, HP + "outMargin", {"left": "0", "right": "0", "top": "0", "bottom": "0"})
    return el


def hwpx_apply(el: ET.Element, f: FO.Form, width: int, height: int) -> bool:
    """Write the changed attributes, items and text of ``f`` into the element (what is equal stays as it is)."""
    old = FO.form_from_element(el, HP)
    changed = False
    for a, v in f.attrs.items():
        if old.attrs.get(a) == v:
            continue
        target = el.find(HP + "formCharPr") if a in FO.CHAR_ATTRS else el
        if target is None:
            target = ET.Element(HP + "formCharPr")
            el.insert(0, target)
        target.set(a, v)
        changed = True
    if old.text != f.text and f.kind == "edit":
        t = el.find(HP + "text")
        if t is None:
            t = ET.SubElement(el, HP + "text")
        t.text = f.text
        changed = True
    if old.items != f.items and f.kind in ("comboBox", "listBox"):
        first = None
        for k, child in enumerate(list(el)):
            if child.tag == HP + "listItem":
                if first is None:
                    first = k
                el.remove(child)
        fc = el.find(HP + "formCharPr")
        at = first if first is not None else (list(el).index(fc) + 1 if fc is not None else 0)
        for n, (t, v) in enumerate(f.items):
            el.insert(at + n, ET.Element(HP + "listItem", {"displayText": t, "value": v}))
        changed = True
    sz = el.find(HP + "sz")
    if sz is not None and (sz.get("width"), sz.get("height")) != (str(width), str(height)):
        sz.set("width", str(width))
        sz.set("height", str(height))
        changed = True
    return changed
