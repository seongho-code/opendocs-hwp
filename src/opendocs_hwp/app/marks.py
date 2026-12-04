"""Hyperlinks, bookmarks, click-here fields and hidden comments made or edited in the editor.

New controls follow the new-control protocol of app/common.py (``tmp`` + ``kind`` + fields):

``fieldBegin``  ``{fieldType: "HYPERLINK", target, name?}`` or
                ``{fieldType: "CLICK_HERE", guide, memo?, name?, dirty?}``. Always sent together with
``fieldEnd``    ``{begin: <tmp of its fieldBegin, or the key of an existing one>}`` later in the same paragraph
                (hyperlinks and click-here fields hold their text between the two, as in files 한글 writes). A
                click-here field may end in a later paragraph of the same list (한글 keeps one field when Enter is
                pressed in it; files with such fields exist), a hyperlink may not: the editor closes it at the
                paragraph break and opens a new one in the next paragraph, as 한글 does.
``bookmark``    ``{name}`` (a point bookmark; block bookmarks are not made).
``comment``     ``{lists: [{tmp, paragraphs}]}`` (숨은 설명).

Existing controls may be edited through the same fields the adapters export: a hyperlink's ``target``,
a click-here field's ``guide`` / ``memo`` / ``name`` (and ``dirty`` false -> true), a bookmark's ``name``
(and the paragraphs in a comment's list, as for any list). Anything else that differs from the file is
refused. A field's command string is only rewritten when the value changed, so saving an unchanged
model keeps the file byte for byte.

Encodings: HWPX ``hp:fieldBegin``/``hp:fieldEnd`` (type HYPERLINK / CLICK_HERE, command in the
``Command`` parameter, ``hp:bookmark``, ``hp:hiddenComment``); HWP 5.0 ``%hlk`` / ``%clk`` field control
(CTRL_HEADER with the command string, a CTRL_DATA with the field name), field end as an inline control,
``bokm`` (CTRL_DATA with the name), ``tcmt`` (a list). All follow hwp5/writer.py, which converts the HWPX
form to the HWP form.
"""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET

from ..hwp5 import memo5 as M5
from ..hwp5 import records as R
from ..hwp5.writer import FIELD_IDS, SectionWriter, _cid, _ctrl_chars, _wstr
from ..hwpx import namespaces as ns
from .common import EditError
from . import memo as MEMO

HP = "{%s}" % ns.HP
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

MARK_KINDS = {"fieldBegin", "fieldEnd", "bookmark", "comment", "indexMark"}
#: Computed fields (한글's 문서 필드, 계산식, 상호 참조): the text between begin and end is the value shown, the
#: ``command`` says how it is made (js/docfields.js, js/formula.js, js/xref.js). [추정] except ``$author`` of
#: 문서 요약, which basic_필드.hwp has.
GENERIC_FIELDS = ("CROSSREF", "DATE", "DOC_DATE", "PATH", "SUMMERY", "USER_INFO", "FORMULA")
NEW_FIELD_TYPES = ("HYPERLINK", "CLICK_HERE", "MEMO", "MAILMERGE") + GENERIC_FIELDS
COMMAND_MAX = 2000
INDEX_KEY_MAX = 255
#: The ``Prop`` parameter / "other property" byte of a computed field: 8 as in the 문서 요약 field of
#: basic_필드.hwp. [추정] for the other kinds.
GENERIC_PROP = 8
FIELD_DIRTY = 1 << 15
ID_BASE = 1_000_000_000
LINK_SCHEMES = {"http", "https", "ftp", "mailto"}
#: ``fieldid`` attribute 한글 writes for a field type (observed in HWPX files).
FIELD_IDS_HWPX = {"HYPERLINK": "627600491", "CLICK_HERE": "627272811", "MEMO": "", "MAILMERGE": "",  # a memo uses its own id
                  **{t: "" for t in GENERIC_FIELDS}}
DEFAULT_LINK_FLAGS = ";1;0;0;"
NAME_MAX = 255
TARGET_MAX = 2000
TEXT_MAX = 1000
MERGE_NAME_MAX = 100
#: Proofreading-mark fields (교정 부호): only read, shown and kept (see docs/editor-notes.md).
REVISION_TYPES = tuple(k for k in FIELD_IDS if k.startswith("REVISION_"))


# -- command strings ----------------------------------------------------------------------------


def u16len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def split_link(command: str) -> tuple[str, str]:
    """(target, rest) of a hyperlink command ``<target>;<flags>;...``. Backslash escapes the next character
    (한글 writes ``http\\://host/a\\?b=c``); ``rest`` starts at the first unescaped ``;``."""
    out: list[str] = []
    i = 0
    while i < len(command):
        c = command[i]
        if c == "\\" and i + 1 < len(command):
            out.append(command[i + 1])
            i += 2
            continue
        if c == ";":
            return "".join(out), command[i:]
        out.append(c)
        i += 1
    return "".join(out), ""


def link_target(command: str) -> str:
    target, _ = split_link(command)
    return target[:-2] if target.endswith("|-") else target  # old files: "www.example.com|-;1;0;0"


def escape_link(target: str) -> str:
    return re.sub(r"([\\:?;])", r"\\\1", target)


def link_command(target: str, rest: str = "") -> str:
    return escape_link(target) + (rest or DEFAULT_LINK_FLAGS)


def link_kind(target: str) -> str:
    if target.startswith("#"):
        return "bookmark"
    if target.lower().startswith("mailto:"):
        return "mail"
    return "url"


def command_param(command: str, key: str) -> str:
    """The ``key:wstring:<n>:<text>`` parameter of a click-here command, or ""."""
    marker = f"{key}:wstring:"
    at = command.find(marker)
    if at < 0:
        return ""
    pos = at + len(marker)
    colon = command.find(":", pos)
    if colon < 0 or not command[pos:colon].isdigit():
        return ""
    return command[colon + 1: colon + 1 + int(command[pos:colon])]


def click_command(guide: str, memo: str) -> str:
    body = f"Direction:wstring:{u16len(guide)}:{guide} HelpState:wstring:{u16len(memo)}:{memo} "
    return f"Clickhere:set:{u16len(body)}:{body} "


# -- checks -------------------------------------------------------------------------------------


def _clean(value: object, what: str, low: int, high: int, strip: bool = True) -> str:
    if not isinstance(value, str):
        raise EditError(f"bad {what}")
    if not low <= len(value) <= high:
        raise EditError(f"bad {what}: {len(value)} characters (allowed {low}-{high})")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise EditError(f"bad {what}: control characters")
    if strip and value != value.strip():
        raise EditError(f"bad {what}: leading or trailing space")
    return value


def check_bookmark_name(name: object) -> str:
    name = _clean(name, "bookmark name", 1, NAME_MAX)
    if any(c in name for c in ";\\|"):
        raise EditError(f"bad bookmark name {name!r}: it may not contain ; \\ or |")
    return name


def check_target(target: object) -> str:
    """A hyperlink target: a web address or other URL (http, https, ftp), ``mailto:`` address, a ``#bookmark``
    in the document, or an address without a scheme (``www.example.com``)."""
    target = _clean(target, "link target", 1, TARGET_MAX)
    if target.startswith("#"):
        check_bookmark_name(target[1:])
        return target
    m = re.match(r"([A-Za-z][A-Za-z0-9+.\-]*):", target)
    if m and m.group(1).lower() not in LINK_SCHEMES:
        raise EditError(f"bad link target: the scheme {m.group(1)!r} is not allowed")
    if m and m.group(1).lower() == "mailto":
        addr = target[7:].split("?", 1)[0]
        if not re.fullmatch(r"[^@\s,]+@[^@\s,]+", addr):
            raise EditError("bad link target: not an e-mail address")
    elif m and not re.match(r"[A-Za-z]+://[^/\s]+", target):
        raise EditError("bad link target: no host name")
    elif not m and re.search(r"\s", target):
        raise EditError("bad link target: spaces in an address")
    return target


def check_merge_name(name: object) -> str:
    """The name of a 메일 머지 field: the heading of a column of the data, 1-100 characters, no braces."""
    name = _clean(name, "merge field name", 1, MERGE_NAME_MAX)
    if any(c in name for c in "{}"):
        raise EditError("bad merge field name: it may not contain { or }")
    return name


def check_command(ftype: str, command: object) -> str:
    """The command string of a computed field: its length and the start every command of its kind has."""
    command = _clean(command, "field command", 1, COMMAND_MAX, strip=False)
    if ftype == "FORMULA" and not command.startswith("="):
        raise EditError("bad formula: it has to start with =")
    if ftype in ("SUMMERY", "USER_INFO") and not command.startswith("$"):
        raise EditError(f"bad {ftype} command: it has to start with $")
    if ftype == "CROSSREF" and not command.startswith("Crossref:set:"):
        raise EditError("bad cross reference command")
    return command


def check_index_key(value: object, what: str, low: int) -> str:
    return _clean(value if value is not None else "", what, low, INDEX_KEY_MAX)


def check_field_name(name: object) -> str:
    return _clean(name or "", "field name", 0, NAME_MAX)


def check_item(it: dict) -> None:
    """Fields of a new fieldBegin, fieldEnd, bookmark or comment."""
    kind = it.get("kind")
    if kind == "fieldBegin":
        ftype = it.get("fieldType")
        if ftype not in NEW_FIELD_TYPES:
            raise EditError(f"cannot create a {ftype!r} field")
        if ftype == "HYPERLINK":
            check_target(it.get("target"))
        elif ftype == "MEMO":
            MEMO.check_item(it)
        elif ftype == "MAILMERGE":
            check_merge_name(it.get("name"))
        elif ftype in GENERIC_FIELDS:
            check_command(ftype, it.get("command"))
            check_field_name(it.get("name"))
        else:
            _clean(it.get("guide", ""), "guide text", 0, TEXT_MAX, strip=False)
            _clean(it.get("memo", ""), "memo", 0, TEXT_MAX, strip=False)
            check_field_name(it.get("name"))
            if not isinstance(it.get("dirty", False), bool):
                raise EditError("field dirty must be true or false")
    elif kind == "fieldEnd":
        if not (isinstance(it.get("begin"), str) and it["begin"]):
            raise EditError("a field end needs the tmp id of its field begin")
    elif kind == "bookmark":
        check_bookmark_name(it.get("name"))
    elif kind == "indexMark":
        check_index_key(it.get("first"), "index key", 1)
        check_index_key(it.get("second"), "second index key", 0)
    elif kind == "comment":
        lists = it.get("lists")
        if not (isinstance(lists, list) and len(lists) == 1 and isinstance(lists[0], dict) and lists[0].get("paragraphs")):
            raise EditError("a hidden comment needs one paragraph list with a paragraph")


def check_model(model: dict, names: dict[str, str]) -> None:
    """Where new marks may go and what they may be called. ``names`` are the bookmark names of the file as
    loaded (control key -> name): only new or renamed bookmarks are checked, and they must be unique."""
    counts: dict[str, int] = {}
    fresh: list[tuple[str, str]] = []

    def visit(paragraphs: list[dict], in_comment: bool) -> None:
        # the field begins of this list (new ones by tmp, existing ones by key): ref -> (field type, paragraph index)
        begun: dict[str, tuple[str | None, int]] = {}
        fresh_begins: set[str] = set()
        ended: dict[str, int] = {}
        for pi, p in enumerate(paragraphs):
            for it in p["items"]:
                if "t" in it:
                    continue
                kind = it.get("kind")
                is_new = "c" not in it
                if kind == "bookmark" and isinstance(it.get("name"), str):
                    counts[it["name"]] = counts.get(it["name"], 0) + 1
                    if is_new or it["name"] != names.get(it["c"]):
                        fresh.append((it.get("c") or "new", it["name"]))
                if kind == "fieldBegin":
                    ref = str(it.get("tmp")) if is_new else str(it["c"])
                    if ref in begun:
                        raise EditError("a field begin is used twice")
                    begun[ref] = (it.get("fieldType"), pi)
                    if is_new:
                        fresh_begins.add(ref)
                elif is_new and kind == "fieldEnd":
                    ref = str(it.get("begin"))
                    if ref not in begun:
                        raise EditError("a field end must come after its field begin in the same list")
                    ftype, at = begun[ref]
                    if at != pi and ftype != "CLICK_HERE":
                        raise EditError("a field end must come after its field begin in the same paragraph")
                    ended[ref] = ended.get(ref, 0) + 1
                elif is_new and kind == "comment" and in_comment:
                    raise EditError("a hidden comment cannot be placed in a hidden comment")
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"], in_comment or kind == "comment")
        if (any(n != 1 for n in ended.values()) or fresh_begins - set(ended)
                or any(ref not in begun for ref in ended)):
            raise EditError("every new field needs exactly one field end")

    for sec in model["sections"]:
        visit(sec["paragraphs"], False)
    for _, name in fresh:
        check_bookmark_name(name)
        if counts[name] > 1:
            raise EditError(f"bookmark name {name!r} is already used")


def _edit_fields(it: dict, ftype: str | None) -> tuple[str, ...]:
    """The editor fields an existing control may carry besides the ones the file has. A field of another kind
    (교정 부호, 차례, unknown ones) is exported with its ``command`` to show; it is never written back."""
    known = {"CLICK_HERE": ("dirty", "guide", "memo", "name"), "HYPERLINK": ("target",), "BOOKMARK": ("name", "command"),
             "MEMO": MEMO.FIELDS, "MAILMERGE": ("name",), **{t: ("command",) for t in GENERIC_FIELDS}}
    if not ftype:
        return ()
    return known.get(ftype, ("command",))


def _refuse_extras(it: dict, allowed: tuple[str, ...]) -> None:
    for key in ("dirty", "guide", "memo", "target", "author", "date", "command", "first", "second"):
        if key in it and key not in allowed:
            raise EditError(f"{it.get('c')} cannot carry {key}")


def _wanted(it: dict, key: str, now: str, check) -> str | None:
    """The new value of ``key`` when the item carries one that differs from ``now`` (checked), else None."""
    value = it.get(key)
    if key not in it or (value if value is not None else "") == now:
        return None
    return check(value if value is not None else "")


def _dirty_change(it: dict, dirty: bool) -> bool:
    new = it.get("dirty", dirty)
    if not isinstance(new, bool):
        raise EditError("field dirty must be true or false")
    if dirty and not new:
        raise EditError("a field cannot become untouched again")
    return new and not dirty


def _check_guide(value: object) -> str:
    return _clean(value, "guide text", 0, TEXT_MAX, strip=False)


def _check_memo(value: object) -> str:
    return _clean(value, "memo", 0, TEXT_MAX, strip=False)


# -- HWPX -----------------------------------------------------------------------------------------


def _hwpx_ids(ad) -> int:
    cur = getattr(ad, "_marks_id", None)
    if cur is None:
        cur = ID_BASE
        for section in ad.file.sections:
            for el in section.root.iter(HP + "fieldBegin"):
                if el.get("id", "").isdigit():
                    cur = max(cur, int(el.get("id")))
    ad._marks_id = cur + 1
    return cur + 1


def _hwpx_memo_number(ad) -> int:
    """The next memo number of an HWPX document (above the ``Number`` of every memo it has)."""
    cur = getattr(ad, "_memo_no", None)
    if cur is None:
        cur = 0
        for section in ad.file.sections:
            for el in section.root.iter(HP + "fieldBegin"):
                if el.get("type") != "MEMO":
                    continue
                cur = max(cur, 1)
                n, c = _param(el, "Number"), _param(el, "Command")
                info = M5.parse_command((c.text or "") if c is not None else "")
                for v in ((n.text or "") if n is not None else "", str(info["number"]) if info else ""):
                    if v.isdigit():
                        cur = max(cur, int(v))
    ad._memo_no = cur + 1
    return cur + 1


def _hwpx_known(ad) -> dict:
    if getattr(ad, "_marks_refs", None) is None:
        ad._marks_refs = {}
    return ad._marks_refs


def _param(field: ET.Element, name: str) -> ET.Element | None:
    for p in field.iter():
        if p.tag in (HP + "stringParam", HP + "integerParam") and p.get("name") == name:
            return p
    return None


def _set_param(field: ET.Element, name: str, text: str, string: bool = True) -> None:
    p = _param(field, name)
    if p is None:
        params = field.find(HP + "parameters")
        if params is None:
            params = ET.SubElement(field, HP + "parameters", {"cnt": "0", "name": ""})
        p = ET.SubElement(params, HP + ("stringParam" if string else "integerParam"), {"name": name})
        params.set("cnt", str(len(params)))
    p.text = text


def _hwpx_begin_of(ad, key: str) -> tuple[str, str] | None:
    """(field id, fieldid) of an existing field begin of the file, by the key the editor holds."""
    try:
        el = ad.reg.get(key)
    except EditError:
        return None
    field = el if isinstance(el, ET.Element) and el.tag == HP + "fieldBegin" else (
        el.find(HP + "fieldBegin") if isinstance(el, ET.Element) else None)
    if field is None:
        return None
    return field.get("id", ""), field.get("fieldid", "")


def hwpx_field(ad, it: dict, fid: int) -> ET.Element:
    ftype = it["fieldType"]
    click = ftype == "CLICK_HERE"
    memo = ftype == "MEMO"
    merge = ftype == "MAILMERGE"
    generic = ftype in GENERIC_FIELDS
    attrs = {"id": str(fid), "type": ftype, "name": it.get("name") or "", "editable": "1" if click or memo else "0",
             "dirty": "1" if it.get("dirty") else "0", "zorder": "-1", "fieldid": FIELD_IDS_HWPX[ftype] or str(fid)}
    if click:
        attrs["metaTag"] = ""
    field = ET.Element(HP + "fieldBegin", attrs)
    params = ET.SubElement(field, HP + "parameters", {"cnt": "0", "name": ""})

    def add(name: str, text: str, string: bool = True) -> None:
        p = ET.SubElement(params, HP + ("stringParam" if string else "integerParam"), {"name": name})
        p.text = text
        return p

    if merge:  # [추정] the command of a merge field is its name (no sample of 한글 has one)
        add("Prop", "0", False)
        add("Command", it["name"])
    elif generic:
        add("Prop", str(GENERIC_PROP), False)
        add("Command", it["command"]).set(XML_SPACE, "preserve")
    elif memo:  # the seven parameters 한글 2024 writes (app/memo.py hwpx_params)
        for name, text, string in MEMO.hwpx_params(_hwpx_memo_number(ad), it.get("author", ""), it.get("date", "")):
            add(name, text, string)
    elif click:
        guide, memo = it.get("guide", ""), it.get("memo", "")
        add("Prop", "9", False)
        add("Command", click_command(guide, memo), True).set(XML_SPACE, "preserve")
        add("Direction", guide)
        if memo:
            add("HelpState", memo)
    else:
        target = it["target"]
        add("Prop", "0", False)
        add("Command", link_command(target))
        add("Path", target)
        add("Category", {"url": "HWPHYPERLINK_TYPE_URL", "mail": "HWPHYPERLINK_TYPE_EMAIL",
                         "bookmark": "HWPHYPERLINK_TYPE_BOOKMARK"}[link_kind(target)])
        add("TargetType", "HWPHYPERLINK_TARGET_BOOKMARK")
        add("DocOpenType", "HWPHYPERLINK_JUMP_NEWTAB")
    params.set("cnt", str(len(params)))
    return field


def build_hwpx(ad, it: dict) -> ET.Element:
    """The ``hp:ctrl`` element of a new field begin/end, bookmark or hidden comment (``ad`` is the HwpxAdapter)."""
    from .furniture import _hwpx_sub

    check_item(it)
    kind = it["kind"]
    ctrl = ET.Element(HP + "ctrl")
    refs = _hwpx_known(ad)
    if kind == "bookmark":
        ET.SubElement(ctrl, HP + "bookmark", {"name": it["name"]})
    elif kind == "indexMark":
        mark = ET.SubElement(ctrl, HP + "indexmark")
        ET.SubElement(mark, HP + "firstKey").text = it["first"]
        ET.SubElement(mark, HP + "secondKey").text = it.get("second") or ""
    elif kind == "comment":
        holder = ET.SubElement(ctrl, HP + "hiddenComment")
        _hwpx_sub(ad, holder, it["lists"][0], "TOP", 0, 0)
    elif kind == "fieldBegin":
        fid = _hwpx_ids(ad)
        field = hwpx_field(ad, it, fid)
        ctrl.append(field)
        if it["fieldType"] == "MEMO":
            _hwpx_sub(ad, field, it["lists"][0], "TOP", 0, 0)
        refs[str(it["tmp"])] = (fid, field.get("fieldid"))
    else:
        ref = refs.get(str(it["begin"])) or _hwpx_begin_of(ad, str(it["begin"]))
        if ref is None:
            raise EditError("a field end must come after its field begin")
        ET.SubElement(ctrl, HP + "fieldEnd", {"beginIDRef": str(ref[0]), "fieldid": ref[1]})
    ad.created[str(it["tmp"])] = ad.reg.key(ctrl)
    return ctrl


def hwpx_edit(ad, it: dict, el: object) -> bool:
    """Write back what the editor changed in an existing field or bookmark (see the module docstring)."""
    if not isinstance(el, ET.Element):
        _refuse_extras(it, ())
        return False
    bm = el if el.tag == HP + "bookmark" else el.find(HP + "bookmark")
    if bm is not None:
        _refuse_extras(it, ())
        new = _wanted(it, "name", bm.get("name", ""), check_bookmark_name)
        if new is not None:
            bm.set("name", new)
            return True
        return False
    mark = el if el.tag == HP + "indexmark" else el.find(HP + "indexmark")
    if mark is not None:
        _refuse_extras(it, ("first", "second"))
        changed = False
        for key, tag, low in (("first", "firstKey", 1), ("second", "secondKey", 0)):
            sub = mark.find(HP + tag)
            now = (sub.text or "") if sub is not None else ""
            new = _wanted(it, key, now, lambda v, low=low, key=key: check_index_key(v, "index key", low))
            if new is not None:
                if sub is None:
                    sub = ET.SubElement(mark, HP + tag)
                sub.text = new
                changed = True
        return changed
    field = el if el.tag == HP + "fieldBegin" else el.find(HP + "fieldBegin")
    if field is None:
        _refuse_extras(it, ())
        return False
    ftype = field.get("type")
    _refuse_extras(it, _edit_fields(it, ftype))
    changed = False
    command = ad._command(field)
    if ftype == "CLICK_HERE":
        guide, memo = command_param(command, "Direction"), command_param(command, "HelpState")
        if _dirty_change(it, field.get("dirty") == "1"):
            field.set("dirty", "1")
            changed = True
        new_guide = _wanted(it, "guide", guide, _check_guide)
        new_memo = _wanted(it, "memo", memo, _check_memo)
        if new_guide is not None or new_memo is not None:
            g = guide if new_guide is None else new_guide
            m = memo if new_memo is None else new_memo
            cmd = _param(field, "Command")
            if cmd is not None:
                cmd.text = click_command(g, m)
                cmd.set(XML_SPACE, "preserve")
            _set_param(field, "Direction", g)
            if m or _param(field, "HelpState") is not None:
                _set_param(field, "HelpState", m)
            changed = True
        new_name = _wanted(it, "name", field.get("name", ""), check_field_name)
        if new_name is not None:
            field.set("name", new_name)
            changed = True
    elif ftype == "MAILMERGE":
        new = _wanted(it, "name", field.get("name", ""), check_merge_name)
        if new is not None:
            field.set("name", new)
            _set_param(field, "Command", new)
            changed = True
    elif ftype in GENERIC_FIELDS:
        new = _wanted(it, "command", command, lambda v, t=ftype: check_command(t, v))
        if new is not None:
            _set_param(field, "Command", new)
            _param(field, "Command").set(XML_SPACE, "preserve")
            changed = True
    elif ftype == "MEMO":
        now = MEMO.export_hwpx(field)
        author = _wanted(it, "author", now["author"], MEMO.check_author)
        date = _wanted(it, "date", now["date"], MEMO.check_date)
        if author is not None or date is not None:
            who = now["author"] if author is None else author
            when = now["date"] if date is None else date
            cmd = _param(field, "Command")
            info = M5.parse_command((cmd.text or "") if cmd is not None else "")
            if info is not None:  # the Command keeps its number, group and (when the date is not changed) its time
                low, high = (info["low"], info["high"]) if date is None else M5.filetime_of(when)
                cmd.text = M5.make_command(info["number"], low, high, who, info["group"])
            _set_param(field, "Author", who)
            seven = info is not None or _param(field, "ID") is not None
            _set_param(field, "CreateDateTime", MEMO.iso_of(when) if seven else when)
            changed = True
    elif ftype == "HYPERLINK":
        new = _wanted(it, "target", link_target(command), check_target)
        if new is not None:
            cmd = _param(field, "Command")
            _, rest = split_link(command)
            if cmd is not None:
                cmd.text = link_command(new, rest)
            if _param(field, "Path") is not None:
                _set_param(field, "Path", new)
            if _param(field, "Category") is not None:
                _set_param(field, "Category", {"url": "HWPHYPERLINK_TYPE_URL", "mail": "HWPHYPERLINK_TYPE_EMAIL",
                                               "bookmark": "HWPHYPERLINK_TYPE_BOOKMARK"}[link_kind(new)])
            changed = True
    return changed


# -- HWP 5.0 --------------------------------------------------------------------------------------


def _hwp5_state(ad) -> dict:
    if getattr(ad, "_marks", None) is None:
        top = ID_BASE

        def visit(nodes) -> None:
            nonlocal top
            for n in nodes:
                d = n.rec.data
                if n.rec.tag == R.TAG_CTRL_HEADER and len(d) >= 15 and d[3:4] == b"%":
                    (length,) = struct.unpack_from("<H", d, 9)
                    if len(d) >= 11 + 2 * length + 4:
                        top = max(top, struct.unpack_from("<I", d, 11 + 2 * length)[0])
                visit(n.children)

        for roots in ad.trees:
            visit(roots)
        ad._marks = {"id": top, "begin": {}}
    return ad._marks


#: HWP 5.0 control id -> field type of the computed fields (the ids of hwp5/writer.py FIELD_IDS).
HWP5_GENERIC = {"%smr": "SUMMERY", "%usr": "USER_INFO", "%dte": "DATE", "%ddt": "DOC_DATE", "%pat": "PATH",
                "%fmu": "FORMULA", "%xrf": "CROSSREF",
                "%cpr": "PRIVATE_INFO_SECURITY"}  # 개인 정보 보호 필드 [스펙 표 128]; the HWPX type name follows the FIELD_* naming [추정]


def hwp5_index_keys(data: bytes) -> tuple[str, str]:
    """(first key, second key) of an ``idxm`` CTRL_HEADER (spec table 149)."""
    try:
        (n1,) = struct.unpack_from("<H", data, 4)
        first = data[6: 6 + 2 * n1].decode("utf-16-le", "replace")
        (n2,) = struct.unpack_from("<H", data, 6 + 2 * n1)
        return first, data[8 + 2 * n1: 8 + 2 * n1 + 2 * n2].decode("utf-16-le", "replace")
    except struct.error:
        return "", ""


def hwp5_command(data: bytes) -> str:
    if len(data) < 11:
        return ""
    (n,) = struct.unpack_from("<H", data, 9)
    return data[11: 11 + 2 * n].decode("utf-16-le", "replace")


def _with_command(data: bytes, command: str) -> bytes:
    (n,) = struct.unpack_from("<H", data, 9)
    return data[:9] + _wstr(command) + data[11 + 2 * n:]


def _data_child(node, level: int):
    """The CTRL_DATA child of a control node (None when it has none)."""
    return next((c for c in node.children if c.rec.tag == R.TAG_CTRL_DATA), None)


def hwp5_name(node) -> str | None:
    from ..hwp5.document import _field_name

    cdata = _data_child(node, 0)
    return _field_name(cdata.rec.data) if cdata is not None else None


def _set_hwp5_name(node, name: str) -> None:
    from .hwp5_model import Node

    cdata = _data_child(node, 0)
    if cdata is None:
        if name:
            node.children.insert(0, Node(R.Record(R.TAG_CTRL_DATA, node.rec.level + 1, SectionWriter.param_set(name))))
    else:
        cdata.rec.data = SectionWriter.param_set(name)


def _hwp5_begin_of(ad, key: str) -> tuple[bytes, int, int] | None:
    """(ctrl id, property byte, attributes) of an existing field begin of the file, by its key."""
    try:
        node = ad.reg.get(key)
    except EditError:
        return None
    data = node.rec.data if hasattr(node, "rec") and node.rec.tag == R.TAG_CTRL_HEADER else b""
    if len(data) < 9 or data[3:4] != b"%":
        return None
    return data[:4], data[8], struct.unpack_from("<I", data, 4)[0]


def _hwp5_memo_block(ad, lst: dict, number: int) -> None:
    """The paragraphs of a new memo as a block at the end of the last section (hwp5/memo5.py)."""
    from .hwp5_model import Node, _MemoBlock

    lh = Node(R.Record(R.TAG_LIST_HEADER, 1, M5.list_header(1)))
    lst["key"] = ad.reg.key(lh)
    if lst.get("tmp"):
        ad.created[str(lst["tmp"])] = lst["key"]
    template = Node(R.Record(R.TAG_PARA_HEADER, 1, b"\x00" * 22))  # 한글's memo paragraph headers have 22 bytes
    paras = ad._apply_list(lst["paragraphs"], 1, template)
    lh.rec.data = M5.list_header(len(paras))
    head = Node(R.Record(R.TAG_MEMO_LIST, 1, struct.pack("<I", number)))
    ad.memo_blocks[number] = _MemoBlock(number, head, lh, paras)


def build_hwp5(ad, it: dict, level: int):
    """(the control's WCHARs, its record tree at ``level`` or None) of a new field begin/end, bookmark or
    hidden comment."""
    from .furniture import _hwp5_list
    from .hwp5_model import Node, _Inline

    check_item(it)
    kind = it["kind"]
    state = _hwp5_state(ad)
    if kind == "bookmark":
        cid = _cid("bokm")
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, cid))
        node.children.append(Node(R.Record(R.TAG_CTRL_DATA, level + 1, SectionWriter.param_set(it["name"]))))
        raw = _ctrl_chars(22, cid)
    elif kind == "indexMark":
        cid = _cid("idxm")
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, cid + _wstr(it["first"]) + _wstr(it.get("second") or "") + b"\x00\x00"))
        raw = _ctrl_chars(22, cid)
    elif kind == "comment":
        cid = _cid("tcmt")
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, cid))
        _hwp5_list(ad, node, it["lists"][0], level, struct.pack("<HI", 0, 0) + b"\x00" * 8)
        raw = _ctrl_chars(15, cid)
    elif kind == "fieldBegin" and it["fieldType"] == "MEMO":  # 한글's layout (hwp5/memo5.py)
        if not MEMO.WRITE_HWP5:
            raise EditError(MEMO.HWP5_REFUSED)
        author = it.get("author", "")
        M5.check_author(author)
        number = ad.memo_number()
        state["id"] += 1
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, M5.header_data(number, author, it.get("date", ""), state["id"])))
        _hwp5_memo_block(ad, it["lists"][0], number)
        state["begin"][str(it["tmp"])] = (M5.CTRL_ID, 0, M5.ATTR)
        state.setdefault("memo", {})[str(it["tmp"])] = number
        ad._memo_new = True
        raw = M5.begin_chars()
    elif kind == "fieldBegin":
        ftype = it["fieldType"]
        cid = _cid(FIELD_IDS[ftype])
        click = ftype == "CLICK_HERE"
        attr = (1 if click else 0) | (FIELD_DIRTY if it.get("dirty") else 0)
        prop = 9 if click else GENERIC_PROP if ftype in GENERIC_FIELDS else 0
        if ftype == "MAILMERGE":
            command = it["name"]  # [추정] see the docstring of app/merge.py
        elif ftype in GENERIC_FIELDS:
            command = it["command"]
        else:
            command = click_command(it.get("guide", ""), it.get("memo", "")) if click else link_command(it["target"])
        state["id"] += 1
        data = cid + struct.pack("<IB", attr, prop) + _wstr(command) + struct.pack("<II", state["id"], 0)
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, data))
        if it.get("name"):
            node.children.append(Node(R.Record(R.TAG_CTRL_DATA, level + 1, SectionWriter.param_set(it["name"]))))
        state["begin"][str(it["tmp"])] = (cid, prop, attr)
        raw = _ctrl_chars(3, cid)
    else:  # fieldEnd: an inline control (no CTRL_HEADER)
        ref = state["begin"].get(str(it["begin"])) or _hwp5_begin_of(ad, str(it["begin"]))
        if ref is None:
            raise EditError("a field end must come after its field begin")
        cid, prop, attr = ref
        if cid == M5.CTRL_ID:  # the end of a memo carries its number
            number = state.get("memo", {}).get(str(it["begin"]))
            if number is None:
                number = M5.number_of(ad.reg.get(it["begin"]).rec.data)
            if number is None:
                raise EditError("a memo end must come after its memo begin")
            raw = M5.end_chars(number)
        else:
            flag = 1 if attr & (FIELD_DIRTY | 1) else 0
            info = cid[:3] + bytes([prop & 0xFF]) + struct.pack("<I", flag)
            raw = struct.pack("<H", 4) + info.ljust(12, b"\x00")[:12] + struct.pack("<H", 4)
        key = ad.reg.key(_Inline(raw, 4))
        ad.raw[key] = raw
        ad.created[str(it["tmp"])] = key
        return raw, None
    key = ad.reg.key(node)
    ad.raw[key] = raw
    ad.created[str(it["tmp"])] = key
    return raw, node


def hwp5_edit(ad, it: dict, node: object) -> bool:
    """Write back what the editor changed in an existing field or bookmark."""
    data = node.rec.data if hasattr(node, "rec") and node.rec.tag == R.TAG_CTRL_HEADER else b""
    cid = data[:4][::-1].decode("latin-1") if len(data) >= 4 else ""
    if cid == "bokm":
        _refuse_extras(it, ())
        new = _wanted(it, "name", hwp5_name(node) or "", check_bookmark_name)
        if new is not None:
            _set_hwp5_name(node, new)
            return True
        return False
    if cid == "idxm":
        _refuse_extras(it, ("first", "second"))
        first, second = hwp5_index_keys(data)
        new_first = _wanted(it, "first", first, lambda v: check_index_key(v, "index key", 1))
        new_second = _wanted(it, "second", second, lambda v: check_index_key(v, "index key", 0))
        if new_first is not None or new_second is not None:
            tail = data[4 + 2 + 2 * len(first.encode("utf-16-le")) // 2 + 2 + 2 * len(second.encode("utf-16-le")) // 2:]
            node.rec.data = (data[:4] + _wstr(first if new_first is None else new_first)
                             + _wstr(second if new_second is None else new_second) + (tail or b"\x00\x00"))
            return True
        return False
    if not cid.startswith("%") or len(data) < 11:
        _refuse_extras(it, ())
        return False
    ftype = {"%clk": "CLICK_HERE", "%hlk": "HYPERLINK", "%%me": "MEMO", "%mmg": "MAILMERGE", **HWP5_GENERIC}.get(cid, cid)
    memo5 = cid == "%unk" and M5.number_of(data) is not None
    if memo5:
        ftype = "MEMO"
    _refuse_extras(it, _edit_fields(it, ftype))  # other kinds (교정 부호 ...) keep the id: their command is shown only
    command = hwp5_command(data)
    (attr,) = struct.unpack_from("<I", data, 4)
    changed = False
    if ftype == "CLICK_HERE":
        guide, memo = command_param(command, "Direction"), command_param(command, "HelpState")
        if _dirty_change(it, bool(attr & FIELD_DIRTY)):
            data = data[:4] + struct.pack("<I", attr | FIELD_DIRTY) + data[8:]
            changed = True
        new_guide = _wanted(it, "guide", guide, _check_guide)
        new_memo = _wanted(it, "memo", memo, _check_memo)
        if new_guide is not None or new_memo is not None:
            data = _with_command(data, click_command(guide if new_guide is None else new_guide,
                                                     memo if new_memo is None else new_memo))
            changed = True
        new_name = _wanted(it, "name", hwp5_name(node) or "", check_field_name)
        if new_name is not None:
            _set_hwp5_name(node, new_name)
            changed = True
    elif ftype == "MAILMERGE":
        new = _wanted(it, "name", hwp5_name(node) or command, check_merge_name)
        if new is not None:
            data = _with_command(data, new)
            _set_hwp5_name(node, new)
            changed = True
    elif ftype in GENERIC_FIELDS:
        new = _wanted(it, "command", command, lambda v, t=ftype: check_command(t, v))
        if new is not None:
            data = _with_command(data, new)
            changed = True
    elif ftype == "MEMO" and memo5:
        info = M5.parse_command(command)
        now = {"author": info["author"], "date": M5.date_of(info["low"], info["high"])}
        author = _wanted(it, "author", now["author"], MEMO.check_author)
        date = _wanted(it, "date", now["date"], MEMO.check_date)
        if date is not None and M5.filetime_of(date) == (info["low"], info["high"]):
            date = None  # the same time, written another way (a date without a time)
        if author is not None or date is not None:
            who = now["author"] if author is None else author
            M5.check_author(who)
            low, high = (info["low"], info["high"]) if date is None else M5.filetime_of(date)
            data = _with_command(data, M5.make_command(info["number"], low, high, who, info["group"]))
            changed = True
    elif ftype == "MEMO":
        now = MEMO.export_command(command)
        author = _wanted(it, "author", now["author"], MEMO.check_author)
        date = _wanted(it, "date", now["date"], MEMO.check_date)
        if author is not None or date is not None:
            data = _with_command(data, MEMO.command(now["author"] if author is None else author,
                                                    now["date"] if date is None else date))
            changed = True
    elif ftype == "HYPERLINK":
        new = _wanted(it, "target", link_target(command), check_target)
        if new is not None:
            data = _with_command(data, link_command(new, split_link(command)[1]))
            changed = True
    if data != node.rec.data:
        node.rec.data = data
    return changed
