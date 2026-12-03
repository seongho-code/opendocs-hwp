"""양식 개체 (form objects) of HWP 5.0: the ``form`` control, its FORM_OBJECT record and Hancom's property strings.

Facts and how sure they are ([스펙] public spec, [관찰] seen in files / public test code, [추정] a guess):

* [스펙] Only the tag exists: HWPTAG_FORM_OBJECT = HWPTAG_BEGIN + 75 ("양식 개체"); no layout is given.
* [관찰: hwplib reader/writer ``ForFormControl``/``ForControlForm`` (Apache-2.0), 한글 2024 files] The control is a
  CTRL_HEADER with ctrl id ``form`` and the object common attributes (spec table 69, as ``gso ``), with one child
  FORM_OBJECT record:  type id (u32), the same type id (u32), property string length in WCHARs (u16), two zero
  bytes, the length again (u16), then the property string in UTF-16LE. The type id is a four-character name stored
  like ctrl ids: bytes on disk ``tbc+`` read as the name ``+cbt``.
* [관찰: hwplib] type ids ``+pbt`` push button, ``+cbt`` check box, ``+rbt`` radio button, ``+edt`` edit box,
  ``+cob`` combo box. [추정] ``+lsb`` list box and ``+scb`` scroll bar (hwplib has no id for them; reading falls back to
  the name of the property set, ``ListBoxSet``/``ScrollBarSet``).
* [관찰] The property string is Hancom's "set" serialisation: items ``name:type:value`` each followed by one space;
  ``wstring`` is ``len:chars`` (the chars may hold spaces; ``len`` counts UTF-16 units), ``set`` is ``len:items``
  (``len`` counts the nested text including its last space), ``int`` and ``bool`` run to the next space. Example::

      CommonSet:set:216:Name:wstring:9:CheckBox1 GroupName:wstring:0: TabStop:bool:1 ... Printable:bool:1  CharShapeSet:set:72:...

* [관찰] ``CommonSet`` (Name, GroupName, TabStop, TabOrder, Command, Editable, ForeColor, BackColor, Enabled, BorderType,
  DrawFrame, Printable), ``CharShapeSet`` (CharShapeID, FollowContext, AutoSize, WordWrap) and, for a check box,
  ``ButtonSet`` (Caption, Value, TriState, BackStyle) come from a 한글 2024 file. Colours are COLORREF integers
  (0x00BBGGRR). [추정] The sets of the other kinds and ``RadioGroupName`` are named after the HWPX attributes
  (``EditSet``, ``ComboBoxSet``, ``ListBoxSet``, ``ScrollBarSet``); the items of a combo or list box are written as
  ``ItemCount`` and ``ItemText<i>`` / ``ItemValue<i>``.

The module reads and writes the property strings byte-exactly (``parse_props``/``serialize_props``), and maps a
form object to and from the attributes of its HWPX element (``Form``), which the converters and the editor share.
"""

from __future__ import annotations

import struct

from . import records as R

CTRL_ID = "form"
TAG_FORM_OBJECT = R.HWPTAG_BEGIN + 75

# type id (as the name read from the bytes) -> HWPX element name
TYPE_IDS = {"+pbt": "btn", "+cbt": "checkBtn", "+rbt": "radioBtn", "+edt": "edit", "+cob": "comboBox",
            "+lsb": "listBox", "+scb": "scrollBar"}
ID_OF_KIND = {v: k for k, v in TYPE_IDS.items()}
KINDS = tuple(ID_OF_KIND)
SET_OF_KIND = {"btn": "ButtonSet", "checkBtn": "ButtonSet", "radioBtn": "ButtonSet", "edit": "EditSet",
               "comboBox": "ComboBoxSet", "listBox": "ListBoxSet", "scrollBar": "ScrollBarSet"}
#: editor name of each kind
EDITOR_NAME = {"btn": "button", "checkBtn": "check", "radioBtn": "radio", "edit": "edit", "comboBox": "combo",
               "listBox": "list", "scrollBar": "scroll"}
KIND_OF_EDITOR = {v: k for k, v in EDITOR_NAME.items()}


#: [관찰] 한글 refused (would not open) a file with a scroll bar written with our guessed type id ``+scb`` and
#: ``ScrollBarSet``; hwplib, which reads and writes every other kind, has no scroll bar at all, so the encoding is
#: unknown and the HWP 5.0 writer does not write one.
SCROLLBAR_REFUSED = ("cannot write a scroll bar (스크롤 막대) to HWP 5.0: its record layout is not public and "
                     "한글 rejects a guessed one; save as HWPX instead")


class FormError(R.HwpError):
    pass


# ---------------------------------------------------------------------------
# Property strings
# ---------------------------------------------------------------------------


def to_units(text: str) -> str:
    """A string whose characters are UTF-16 units (an astral character becomes two), so lengths can be counted."""
    data = text.encode("utf-16-le", "surrogatepass")
    return "".join(map(chr, struct.unpack("<%dH" % (len(data) // 2), data)))


def from_units(text: str) -> str:
    data = b"".join(struct.pack("<H", ord(c)) for c in text if ord(c) < 0x10000)
    return data.decode("utf-16-le", "replace")


class Prop:
    """One ``name:type:value`` item; ``value`` is a string, or a list of Prop for a set. Strings are unit strings."""

    __slots__ = ("name", "type", "value")

    def __init__(self, name: str, type_: str, value) -> None:
        self.name, self.type, self.value = name, type_, value

    def __repr__(self) -> str:
        return f"Prop({self.name!r}, {self.type!r}, {self.value!r})"


def parse_props(text: str) -> list[Prop]:
    """The items of a property string (unit string); FormError when it does not follow the grammar."""
    out: list[Prop] = []
    pos, n = 0, len(text)
    try:
        while pos < n:
            i = text.index(":", pos)
            j = text.index(":", i + 1)
            name, typ = text[pos:i], text[i + 1:j]
            pos = j + 1
            if typ in ("set", "wstring"):
                k = text.index(":", pos)
                length = int(text[pos:k])
                pos = k + 1
                if length < 0 or pos + length > n:
                    raise FormError("property length runs past the string")
                body = text[pos:pos + length]
                pos += length
                if pos < n and text[pos] == " ":
                    pos += 1
                elif pos < n:
                    raise FormError("property is not followed by a space")
                out.append(Prop(name, typ, parse_props(body) if typ == "set" else body))
            else:
                k = text.find(" ", pos)
                if k < 0:
                    k = n
                out.append(Prop(name, typ, text[pos:k]))
                pos = k + 1
    except ValueError as exc:
        raise FormError(f"bad form property string: {exc}") from None
    return out


def serialize_props(props: list[Prop]) -> str:
    parts = []
    for p in props:
        if p.type == "set":
            inner = serialize_props(p.value)
            parts.append(f"{p.name}:set:{len(inner)}:{inner} ")
        elif p.type == "wstring":
            parts.append(f"{p.name}:wstring:{len(p.value)}:{p.value} ")
        else:
            parts.append(f"{p.name}:{p.type}:{p.value} ")
    return "".join(parts)


def find(props: list[Prop], name: str) -> Prop | None:
    return next((p for p in props if p.name == name), None)


def set_value(props: list[Prop], name: str, type_: str, value: str) -> None:
    """Change an item (a unit string for wstring), or append it when the set lacks it."""
    p = find(props, name)
    if p is None:
        props.append(Prop(name, type_, value))
    else:
        p.type, p.value = type_, value


# ---------------------------------------------------------------------------
# FORM_OBJECT record
# ---------------------------------------------------------------------------


class Record:
    """A parsed FORM_OBJECT record: the type id, the property string and any bytes after it."""

    def __init__(self, type_name: str, text: str, tail: bytes = b"", id2: bytes | None = None) -> None:
        self.type_name = type_name
        self.text = text  # unit string
        self.tail = tail
        self.id2 = id2

    @property
    def props(self) -> list[Prop]:
        return parse_props(self.text)


def parse_record(data: bytes) -> Record:
    if len(data) < 16:
        raise FormError("a FORM_OBJECT record is too short")
    id1, id2 = data[:4], data[4:8]
    (n1,) = struct.unpack_from("<H", data, 8)
    (n2,) = struct.unpack_from("<H", data, 12)
    if n1 != n2 or 14 + 2 * n2 > len(data):
        raise FormError("a FORM_OBJECT record has a bad property string length")
    units = struct.unpack_from("<%dH" % n2, data, 14)
    return Record(id1[::-1].decode("latin-1"), "".join(map(chr, units)), data[14 + 2 * n2:],
                  None if id1 == id2 else id2)


def build_record(rec: Record) -> bytes:
    ident = rec.type_name.encode("latin-1")[::-1]
    n = len(rec.text)
    return (ident + (rec.id2 if rec.id2 is not None else ident) + struct.pack("<HHH", n, 0, n)
            + struct.pack("<%dH" % n, *map(ord, rec.text)) + rec.tail)


# ---------------------------------------------------------------------------
# The neutral form: HWPX attribute names
# ---------------------------------------------------------------------------

BOOL, INT, STR, COLOR = "bool", "int", "ws", "color"


def _enum(*names: str):
    return ("enum", names)


#: (property name, HWPX attribute, value kind, default)
COMMON = (("Name", "name", STR, ""), ("GroupName", "groupName", STR, ""), ("TabStop", "tabStop", BOOL, "1"),
          ("TabOrder", "tabOrder", INT, "0"), ("Command", "command", STR, ""), ("Editable", "editable", BOOL, "1"),
          ("ForeColor", "foreColor", COLOR, "#000000"), ("BackColor", "backColor", COLOR, "#F0F0F0"),
          ("Enabled", "enabled", BOOL, "1"), ("BorderType", "borderTypeIDRef", INT, "0"),
          ("DrawFrame", "drawFrame", BOOL, "1"), ("Printable", "printable", BOOL, "1"))
CHAR = (("CharShapeID", "charPrIDRef", INT, "0"), ("FollowContext", "followContext", BOOL, "0"),
        ("AutoSize", "autoSz", BOOL, "0"), ("WordWrap", "wordWrap", BOOL, "0"))
BUTTON = (("Caption", "caption", STR, ""), ("Value", "value", _enum("UNCHECKED", "CHECKED", "INDETERMINATE"), "UNCHECKED"),
          ("TriState", "triState", BOOL, "0"), ("BackStyle", "backStyle", _enum("TRANSPARENT", "OPAQUE"), "OPAQUE"),
          ("RadioGroupName", "radioGroupName", STR, ""))
EDIT = (("MultiLine", "multiLine", BOOL, "0"), ("PasswordChar", "passwordChar", STR, ""),
        ("MaxLength", "maxLength", INT, "2147483647"),
        ("ScrollBars", "scrollBars", _enum("NONE", "VERTICAL", "HORIZONTAL", "BOTH"), "NONE"),
        ("TabKeyBehavior", "tabKeyBehavior", _enum("NEXT_OBJECT", "INSERT_TAB"), "NEXT_OBJECT"),
        ("NumOnly", "numOnly", BOOL, "0"), ("ReadOnly", "readOnly", BOOL, "0"),
        ("AlignText", "alignText", _enum("LEFT", "CENTER", "RIGHT"), "LEFT"), ("Text", "text", STR, ""))
COMBO = (("ListBoxRows", "listBoxRows", INT, "10"), ("ListBoxWidth", "listBoxWidth", INT, "0"),
         ("EditEnable", "editEnable", BOOL, "1"), ("SelectedValue", "selectedValue", STR, ""))
LISTBOX = (("ItemHeight", "itemHeight", INT, "0"), ("TopIndex", "topIdx", INT, "0"),
           ("SelectedValue", "selectedValue", STR, ""))
SCROLL = (("Delay", "delay", INT, "0"), ("LargeChange", "largeChange", INT, "0"), ("SmallChange", "smallChange", INT, "0"),
          ("Min", "min", INT, "0"), ("Max", "max", INT, "100"), ("Page", "page", INT, "0"), ("Value", "value", INT, "0"),
          ("Type", "type", _enum("HORIZONTAL", "VERTICAL"), "HORIZONTAL"))
OWN = {"btn": BUTTON, "checkBtn": BUTTON, "radioBtn": BUTTON, "edit": EDIT, "comboBox": COMBO, "listBox": LISTBOX,
       "scrollBar": SCROLL}
#: HWPX attribute order inside an element: the own attributes, then the common ones
COMMON_ATTRS = tuple(a for _, a, _, _ in COMMON)
CHAR_ATTRS = tuple(a for _, a, _, _ in CHAR)


def own_attrs(kind: str) -> tuple[str, ...]:
    return tuple(a for _, a, _, _ in OWN[kind])


def _from_prop(p: Prop, kind) -> str:
    v = p.value
    if kind == STR:
        return from_units(v)
    if kind == BOOL:
        return "1" if v.strip() not in ("0", "") else "0"
    if kind == COLOR:
        c = int(v) & 0xFFFFFF
        return "#%02X%02X%02X" % (c & 0xFF, c >> 8 & 0xFF, c >> 16 & 0xFF)
    if isinstance(kind, tuple):
        i = int(v)
        return kind[1][i] if 0 <= i < len(kind[1]) else kind[1][0]
    return str(int(v))


def _to_prop(name: str, kind, value: str) -> Prop:
    if kind == STR:
        return Prop(name, "wstring", to_units(value))
    if kind == BOOL:
        return Prop(name, "bool", "1" if value in ("1", "true") else "0")
    if kind == COLOR:
        s = value.lstrip("#")
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
        return Prop(name, "int", str(r | g << 8 | b << 16))
    if isinstance(kind, tuple):
        return Prop(name, "int", str(kind[1].index(value) if value in kind[1] else 0))
    return Prop(name, "int", str(int(value)))


class Form:
    """A form object in the terms of HWPX: element name, attributes, ``formCharPr`` and content.

    ``attrs`` holds the common, character shape and own attributes as HWPX writes them (strings); ``items`` is the
    list of ``(displayText, value)`` of a combo or list box; ``text`` is the text of an edit box.
    """

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.attrs: dict[str, str] = {}
        self.items: list[tuple[str, str]] = []
        self.text = ""
        for _, a, _, d in (*COMMON, *CHAR, *OWN[kind]):
            if a != "text":
                self.attrs[a] = d


def _sets(props: list[Prop]) -> dict[str, list[Prop]]:
    return {p.name: p.value for p in props if p.type == "set"}


def kind_of(rec: Record, props: list[Prop]) -> str:
    kind = TYPE_IDS.get(rec.type_name)
    if kind is not None:
        return kind
    names = {p.name for p in props}
    for k, s in (("listBox", "ListBoxSet"), ("scrollBar", "ScrollBarSet"), ("comboBox", "ComboBoxSet"),
                 ("edit", "EditSet")):
        if s in names:
            return k
    raise FormError(f"unknown form object type {rec.type_name!r}")


def form_from_props(kind: str, props: list[Prop]) -> Form:
    form = Form(kind)
    sets = _sets(props)
    for set_name, table in (("CommonSet", COMMON), ("CharShapeSet", CHAR), (SET_OF_KIND[kind], OWN[kind])):
        items = sets.get(set_name, [])
        for name, attr, vk, _ in table:
            p = find(items, name)
            if p is None:
                continue
            try:
                value = _from_prop(p, vk)
            except (ValueError, IndexError):
                continue
            if attr == "text":
                form.text = value
            else:
                form.attrs[attr] = value
    if kind in ("comboBox", "listBox"):
        items = sets.get(SET_OF_KIND[kind], [])
        count = find(items, "ItemCount")
        try:
            n = int(count.value) if count is not None else 0
        except ValueError:
            n = 0
        for i in range(max(n, 0)):
            t, v = find(items, f"ItemText{i}"), find(items, f"ItemValue{i}")
            form.items.append((from_units(t.value) if t is not None else "", from_units(v.value) if v is not None else ""))
    return form


def props_from_form(form: Form, old: list[Prop] | None = None) -> list[Prop]:
    """The property items for ``form``. With ``old`` (the items read from the file) only the values that differ
    from what ``old`` says are changed, so everything else (and the order) stays as 한글 wrote it."""
    kind = form.kind
    props = old if old is not None else []
    sets = {p.name: p for p in props if p.type == "set"}
    before = form_from_props(kind, props) if old is not None else None

    def target(name: str) -> list[Prop]:
        if name not in sets:
            sets[name] = Prop(name, "set", [])
            props.append(sets[name])
        return sets[name].value

    for set_name, table in (("CommonSet", COMMON), ("CharShapeSet", CHAR), (SET_OF_KIND[kind], OWN[kind])):
        for name, attr, vk, _ in table:
            new = form.text if attr == "text" else form.attrs.get(attr)
            if new is None:
                continue
            if before is not None and (before.text if attr == "text" else before.attrs.get(attr)) == new:
                continue  # unchanged: the file keeps its own bytes (even where the item is missing)
            items = target(set_name)
            p = _to_prop(name, vk, new)
            cur = find(items, name)
            if cur is None:
                items.append(p)
            else:
                cur.type, cur.value = p.type, p.value
    if kind in ("comboBox", "listBox") and (before is None or before.items != form.items):
        items = target(SET_OF_KIND[kind])
        items[:] = [p for p in items if not (p.name == "ItemCount" or p.name.startswith(("ItemText", "ItemValue")))]
        items.append(Prop("ItemCount", "int", str(len(form.items))))
        for i, (t, v) in enumerate(form.items):
            items.append(Prop(f"ItemText{i}", "wstring", to_units(t)))
            items.append(Prop(f"ItemValue{i}", "wstring", to_units(v)))
    if kind == "comboBox":
        # [추정] the combo box shows the property ``Text`` like the edit box does (its ``EditSet`` has one, and 한글 drew the
        # combo's name in red italics when it was missing); it is the display text of the selected item
        selected = form.attrs.get("selectedValue", "")
        if before is None or before.items != form.items or before.attrs.get("selectedValue") != selected:
            items = target(SET_OF_KIND[kind])
            text = next((t for t, v in form.items if v == selected), selected)
            cur = find(items, "Text")
            if cur is not None:
                cur.type, cur.value = "wstring", to_units(text)
            else:
                pos = next((k + 1 for k, p in enumerate(items) if p.name == "SelectedValue"), len(items))
                items.insert(pos, Prop("Text", "wstring", to_units(text)))
    return props


def default_props(form: Form) -> list[Prop]:
    """A complete property string for a new object, in the order 한글 writes the sets."""
    return props_from_form(form, None)


def new_record(form: Form) -> bytes:
    text = serialize_props(default_props(form))
    return build_record(Record(ID_OF_KIND[form.kind], text))


def read(data: bytes) -> tuple[Record, Form]:
    """(record, form) of FORM_OBJECT record data."""
    rec = parse_record(data)
    props = rec.props
    return rec, form_from_props(kind_of(rec, props), props)


# ---------------------------------------------------------------------------
# HWPX elements
# ---------------------------------------------------------------------------


def _is_bool(kind: str, attr: str) -> bool:
    return any(a == attr and vk == BOOL for _, a, vk, _ in (*COMMON, *CHAR, *OWN[kind]))


def _bool01(v: str) -> str:
    return "1" if v in ("1", "true") else "0"


def attr_order(kind: str) -> tuple[str, ...]:
    """The attributes of an element in the order 한글 writes them [관찰: hwpxlib SimpleButtons/SimpleEdit]."""
    return (*(a for a in own_attrs(kind) if a != "text"), *COMMON_ATTRS)


def form_from_element(el, ns: str = "") -> Form:
    """The Form of an ``hp:btn``/``hp:edit``/... element (any object with ``tag``, ``get``, ``find``, ``findall``)."""
    kind = el.tag.rsplit("}", 1)[-1]
    if kind not in ID_OF_KIND:
        raise FormError(f"{kind} is not a form object")
    form = Form(kind)
    for a in list(form.attrs):
        v = el.get(a)
        if v is not None and a not in CHAR_ATTRS:
            form.attrs[a] = _bool01(v) if _is_bool(kind, a) else v
    fc = el.find(ns + "formCharPr")
    if fc is not None:
        for a, d in (("charPrIDRef", "0"), ("followContext", "0"), ("autoSz", "0"), ("wordWrap", "0")):
            v = fc.get(a, d)
            form.attrs[a] = v if a == "charPrIDRef" else _bool01(v)
    for li in el.findall(ns + "listItem"):
        form.items.append((li.get("displayText", ""), li.get("value", "")))
    text = el.find(ns + "text")
    if text is not None:
        form.text = text.text or ""
    return form


def element_children(form: Form) -> list[tuple[str, dict[str, str], str | None]]:
    """The children between ``hp:formCharPr`` and ``hp:sz``: (tag, attributes, text)."""
    if form.kind in ("comboBox", "listBox"):
        return [("listItem", {"displayText": t, "value": v}, None) for t, v in form.items]
    if form.kind == "edit":
        return [("text", {}, form.text)]
    return []
