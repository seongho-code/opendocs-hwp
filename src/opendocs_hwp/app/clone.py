"""Copies of controls made in the editor (붙여넣기, 쪽 복제), shared by the HWPX and HWP 5.0 adapters.

An item without ``"c"`` but with ``"copyOf"`` (the key of a control of this document) is not built from the model, which
does not show everything a file holds: the stored element (HWPX) or records (HWP 5.0) of that control are copied, given
new identities, and then treated like a control of the file that has moved here. The ordinary apply writes what differs
between the copy and the item, so what was copied is what arrives, also when the original was edited or deleted since.
The paragraphs, lists and controls inside carry ``copyOf`` too and are matched with those of the copy.

When there is nothing to copy from (the document was read again since), the item is built from the model like any other
new one; the files it refers to are uploaded again first.
"""

from __future__ import annotations

import copy
import secrets
import struct
from typing import Any
from xml.etree import ElementTree as ET

from .. import ole as OLE
from ..hwp5 import records as R
from ..hwpx import namespaces as ns
from .common import EditError, check_structure

HP = "{%s}" % ns.HP

#: elements of an HWPX object that carry an id of their own
OBJECT_TAGS = {"tbl", "pic", "rect", "ellipse", "line", "polygon", "curve", "arc", "connectLine", "textart", "container",
               "ole", "equation", "chart", "video", "btn", "checkBtn", "radioBtn", "comboBox", "edit", "listBox",
               "scrollBar"}
#: HWP 5.0 controls whose common object header ends with an instance id
_WITH_ID = (b" osg", b" lbt", b"deqe", b"mrof")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _new_id() -> int:
    return 1_000_000_001 + secrets.randbelow(1_000_000_000)


def _given(it: dict, name: str) -> int | None:
    """The instance id the editor chose for a copy (other objects refer to it), if it is a usable one."""
    v = it.get(name)
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 0x7FFFFFFF else None


def _wanted(model: Any) -> bool:
    """Whether any item asks to be copied (walked without trusting the model's shape)."""
    todo = [model.get("sections")] if isinstance(model, dict) else []
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            if "copyOf" in x:
                return True
            todo.extend(v for v in x.values() if isinstance(v, (dict, list)))
        elif isinstance(x, list):
            todo.extend(v for v in x if isinstance(v, (dict, list)))
    return False


def expand(adapter, model: dict) -> dict:
    """``model`` with every ``copyOf`` item turned into a control of the document (the model itself is not changed)."""
    if not _wanted(model):
        return model
    check_structure(model)
    used: set[str] = set()  # a copy's paragraph, list or control is taken by one item only

    def take(obj: dict, field: str, mapping: dict) -> str | None:
        key = mapping.get(obj.get("copyOf")) if field not in obj else None
        if key is None or key in used:
            return None
        used.add(key)
        obj[field] = key
        if obj.get("tmp"):
            adapter.created[str(obj.pop("tmp"))] = key
        del obj["copyOf"]
        return key

    def paragraph(p: dict, mapping: dict) -> dict:
        out = dict(p)
        if isinstance(out.get("copyOf"), str):
            take(out, "key", mapping)
        out["items"] = [item(it, mapping) for it in p["items"]]
        return out

    def lst(entry: dict, mapping: dict) -> dict:
        out = dict(entry)
        if isinstance(out.get("copyOf"), str):
            take(out, "key", mapping)
        out["paragraphs"] = [paragraph(p, mapping) for p in entry["paragraphs"]]
        return out

    def item(it: dict, mapping: dict) -> dict:
        if "t" in it:
            return it
        out = dict(it)
        if "c" not in out and isinstance(out.get("copyOf"), str):
            if not take(out, "c", mapping):
                mapping = _clone(adapter, out) or {}
                if mapping:
                    take(out, "c", mapping)
                else:
                    _from_model(adapter, out)
        if isinstance(out.get("begin"), str):
            out["begin"] = adapter.created.get(out["begin"], out["begin"])
        if isinstance(out.get("lists"), list):
            out["lists"] = [lst(x, mapping) for x in out["lists"]]
        if isinstance(out.get("sources"), list):  # grouping.py: what a new group is made of
            out["sources"] = [item(x, mapping) if isinstance(x, dict) else x for x in out["sources"]]
        origin = out.get("origin")
        if isinstance(origin, dict) and isinstance(origin.get("group"), dict):
            out["origin"] = {**origin, "group": item(origin["group"], mapping)}
        return out

    out = dict(model)
    sections = []
    for sec in model["sections"]:
        s = {**sec, "paragraphs": [paragraph(p, {}) for p in sec["paragraphs"]]}
        if isinstance(sec.get("masterPages"), list):
            s["masterPages"] = [{**mp, "paragraphs": [paragraph(p, {}) for p in mp["paragraphs"]]} for mp in sec["masterPages"]]
        sections.append(s)
    out["sections"] = sections
    return out


def _matches(it: dict, made: dict) -> bool:
    if made.get("kind") != it.get("kind"):
        return False
    if it.get("kind") == "shape":
        return (made.get("shape") or {}).get("type") == (it.get("shape") or {}).get("type")
    if it.get("kind") == "ole":
        return bool(made.get("chart")) == bool(it.get("chart")) and bool(made.get("video")) == bool(it.get("video"))
    return True


def _clone(adapter, it: dict) -> dict | None:
    """Copy the control ``it["copyOf"]``: {old key: new key} of it and everything inside, None when it cannot be done."""
    key = it["copyOf"]
    try:
        copied = (_clone_hwpx if adapter.format == "hwpx" else _clone_hwp5)(adapter, key, it)
    except (EditError, KeyError, ValueError, TypeError, IndexError, AttributeError, struct.error):
        return None
    if copied is None:
        return None
    made, mapping = copied
    if not _matches(it, made):
        return None
    mapping[key] = made["c"]
    # a text box must find its list in the copy (cells and captions may be new)
    if it.get("kind") != "table" and any(not x.get("caption") and x.get("copyOf") not in mapping for x in it.get("lists") or ()):
        return None
    return mapping


def _from_model(adapter, it: dict) -> None:
    """Make ``it`` buildable: the builders want pictures and files that were uploaded."""
    it.pop("copyOf", None)
    up, kind, src = adapter.uploads, it.get("kind"), it.get("src")
    try:
        if kind == "picture" and isinstance(src, str) and up.get(src) is None:
            it["src"] = up.add(adapter.binary(src)[0]).id
        elif kind == "ole" and isinstance(it.get("video"), dict):
            video = dict(it["video"])
            if isinstance(video.get("file"), str) and up.get_video(video["file"]) is None:
                video["file"] = up.add_video(adapter.binary(video["file"])[0]).id
            if isinstance(video.get("poster"), str) and up.get(video["poster"]) is None:
                video["poster"] = up.add(adapter.binary(video["poster"])[0]).id
            it["video"] = video
        elif kind == "ole" and it.get("chart") is None and isinstance(src, str) and src.startswith("ole~"):
            data = adapter.ole_item_bytes(src[4:])
            if data:
                it["src"] = up.add_storage(data, it.get("className") or "").id
    except (EditError, KeyError, ValueError):
        pass  # the builder says what is missing


def _has_chart(data: bytes | None) -> bool:
    info = OLE.describe(data) if data else None
    return info is not None and (info.chart_xml is not None or info.legacy_chart is not None)


# -- HWPX -------------------------------------------------------------------------------------------------------------


def _clone_hwpx(adapter, key: str, it: dict):
    el = adapter.reg.objects.get(key)
    if not isinstance(el, ET.Element) or el.tag in (HP + "p", HP + "subList", HP + "secPr"):
        return None
    new = copy.deepcopy(el)
    new.tail = None
    _hwpx_ids(adapter, new, it)
    _hwpx_charts(adapter, new)
    wrapper = adapter.split.get(key)  # one child of an hp:ctrl that had several
    if wrapper is not None:
        holder = ET.Element(wrapper.tag, dict(wrapper.attrib))
        holder.append(new)
        made = adapter._control(holder, it.get("cs", 0), new)
    else:
        made = adapter._control(new, it.get("cs", 0))
    mapping = {}
    for a, b in zip(el.iter(), new.iter()):
        old, fresh = adapter.reg.peek(a), adapter.reg.peek(b)
        if old and fresh:
            mapping[old] = fresh
    return made, mapping


def _hwpx_ids(adapter, root: ET.Element, it: dict) -> None:
    ctx = adapter.file._context()
    fields: dict[str, str] = {}
    objects: dict[str, str] = {}
    first = True
    for el in root.iter():
        name = _local(el.tag)
        if name in OBJECT_TAGS and el.get("id") is not None:
            old = el.get("id")
            chosen = (_given(it, "tid") if name == "tbl" else _given(it, "oid")) if first else None
            fresh = str(chosen or ctx.new_id())
            first = False
            objects[old] = fresh
            if el.get("instid") is not None:
                el.set("instid", fresh if el.get("instid") == old else str(ctx.new_id()))
            el.set("id", fresh)
        elif name in ("footNote", "endNote") and el.get("instId") is not None:
            el.set("instId", str(ctx.new_id()))
        elif name == "fieldBegin":
            fresh = str(ctx.new_id())
            fields[el.get("id")] = fresh
            el.set("id", fresh)
            if el.get("fieldid") is not None:
                el.set("fieldid", str(ctx.new_id()))
        elif name == "fieldEnd" and el.get("beginIDRef") in fields:
            el.set("beginIDRef", fields[el.get("beginIDRef")])
    for el in root.iter():  # connect lines between objects that were copied together
        if el.get("subjectIDRef") in objects:
            el.set("subjectIDRef", objects[el.get("subjectIDRef")])


def _hwpx_charts(adapter, root: ET.Element) -> None:
    """A copied chart gets data of its own: editing one must not change the other."""
    pkg = adapter.file.package
    for el in root.iter():
        name = _local(el.tag)
        if name == "chart" and el.get("chartIDRef", "") in pkg:
            el.set("chartIDRef", adapter._new_chart_part(pkg.read(el.get("chartIDRef"))))
        elif name == "ole":
            ref = el.get("binaryItemIDRef", "")
            data = adapter._ole_bytes(ref)
            item = adapter._manifest_item(ref)
            if item is None or not _has_chart(data):
                continue
            used = {m.id for m in pkg.manifest()}
            n = 1
            while f"ole{n}" in used or f"BinData/ole{n}.ole" in pkg:
                n += 1
            href = f"BinData/ole{n}.ole"
            pkg.write(href, data)
            attrs = dict(item.element.attrib)
            pkg.add_manifest_item(f"ole{n}", href, attrs.get("media-type", "application/ole"), embedded=False)
            added = next(m for m in pkg.manifest() if m.id == f"ole{n}").element
            added.attrib.update({k: v for k, v in attrs.items() if k not in ("id", "href")})
            el.set("binaryItemIDRef", f"ole{n}")


# -- HWP 5.0 ----------------------------------------------------------------------------------------------------------


def _walk(node):
    yield node
    for c in node.children:
        yield from _walk(c)


def _clone_hwp5(adapter, key: str, it: dict):
    node = adapter.reg.objects.get(key)
    raw = adapter.raw.get(key)
    if raw is None or getattr(node, "rec", None) is None or node.rec.tag != R.TAG_CTRL_HEADER:
        return None
    new = copy.deepcopy(node)
    _hwp5_ids(new, it)
    for n in _walk(new):
        d = n.rec.data
        if n.rec.tag != R.TAG_SHAPE_COMPONENT_OLE or len(d) < 14:
            continue
        found = adapter._ole_storage(struct.unpack_from("<H", d, 12)[0])
        if found is not None and _has_chart(found[1]):
            n.rec.data = d[:12] + struct.pack("<H", adapter._add_storage(found[1])) + d[14:]
    made = adapter._control(new, raw, it.get("cs", 0))
    holders: dict[int, dict[int, Any]] = {}  # field ends and other controls without records, by paragraph and position
    for (node_id, pos), holder in adapter.inline_holders.items():
        holders.setdefault(node_id, {})[pos] = holder
    mapping = {}
    for a, b in zip(_walk(node), _walk(new)):
        pairs = [(a, b)]
        if a.rec.tag == R.TAG_PARA_HEADER:
            theirs = holders.get(id(b), {})
            pairs += [(h, theirs[pos]) for pos, h in holders.get(id(a), {}).items() if pos in theirs]
        for x, y in pairs:
            old, fresh = adapter.reg.peek(x), adapter.reg.peek(y)
            if old and fresh:
                mapping[old] = fresh
    return made, mapping


def _hwp5_ids(root, it: dict) -> None:
    first = True
    for n in _walk(root):
        d = n.rec.data
        if n.rec.tag != R.TAG_CTRL_HEADER or len(d) < 4:
            continue
        if d[:4] in _WITH_ID:
            chosen = (_given(it, "tid") if d[:4] == b" lbt" else _given(it, "oid")) if first else None
            first = False
            if len(d) >= 40:
                n.rec.data = d[:36] + struct.pack("<I", chosen or _new_id()) + d[40:]
        elif d[3:4] == b"%" and len(d) >= 11:  # a field: ctrl id, attribute, etc, command, id
            at = 11 + 2 * struct.unpack_from("<H", d, 9)[0]
            if len(d) >= at + 4:
                n.rec.data = d[:at] + struct.pack("<I", _new_id()) + d[at + 4:]
