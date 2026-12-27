"""Styles (스타일) and page borders (쪽 테두리/배경) made in the editor.

Styles
------
The model's ``"styles"`` is a list of ``{id, name, engName, type ("PARA" | "CHAR"), next, paraShape,
charShape}`` with ``id == index``. The editor changes it like this (ids never move inside a session, so undo
keeps working):

* an existing style may change ``name``, ``engName``, ``next``, ``paraShape`` and ``charShape``
  (``type`` stays);
* a new style is appended with the next id;
* a deleted style stays in the list with ``"deleted": true``. No paragraph (anywhere in the model) and no
  other style's ``next`` may still point at it: the editor first moves its paragraphs to a replacement style
  (한글 asks for one too). Style 0 (바탕글) cannot be deleted.

Saving rewrites the style table only when the list differs from the file: unchanged styles keep their bytes,
changed ones are updated in place, new ones are appended and deleted ones removed. When something was removed
the styles above it get lower ids; every paragraph in the document (also unchanged ones) is renumbered, and
the save result carries ``styleMap`` (old id → new id) so the editor can reload. HWPX: ``hh:styles`` (and
``itemCnt``), HWP 5.0: ``HWPTAG_STYLE`` records of DocInfo and the style count of ``ID_MAPPINGS``.

Page borders
------------
``sections[k]["pageBorder"]`` maps ``BOTH`` / ``EVEN`` / ``ODD`` to ``{borderFill, textBorder (PAPER |
CONTENT), headerInside, footerInside, fillArea (PAPER | PAGE | BORDER), offset [left, right, top, bottom]}``.
Saving writes it back when it differs from the file (HWPX ``hp:pageBorderFill`` in ``hp:secPr``, HWP 5.0
``PAGE_BORDER_FILL`` records under the ``secd`` control; the three records are in the order BOTH, EVEN, ODD).
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET
from typing import Any, Callable

from ..hwp5 import records as R
from ..hwpx import namespaces as ns
from .common import EditError, _int_in

HH = "{%s}" % ns.HH
HP = "{%s}" % ns.HP

MAX_STYLES = 250       # HWP 5.0 stores a style id and "next style" in one byte
MAX_NAME = 60
STYLE_TYPES = ("PARA", "CHAR")
EXISTING_FIELDS = ("name", "engName", "next", "paraShape", "charShape")


# -- styles ---------------------------------------------------------------------


def paragraphs_of(model: dict):
    """Every paragraph dict of the model (body, cells, headers, notes, text boxes ...)."""

    def visit(paras):
        for p in paras:
            yield p
            for it in p.get("items", ()):
                for lst in it.get("lists", ()) if isinstance(it, dict) else ():
                    yield from visit(lst.get("paragraphs", ()))

    for sec in model.get("sections", ()):
        yield from visit(sec.get("paragraphs", ()))


def _text_ok(v: Any, allow_empty: bool) -> bool:
    return (isinstance(v, str) and (allow_empty or v.strip() != "") and len(v) <= MAX_NAME
            and all(ord(c) >= 32 and ord(c) != 127 for c in v))


class StylePlan:
    """What the saved style table should be: ``entries`` (alive styles, in the new order, each with the
    model id it has now), ``map`` old/model id → new id."""

    def __init__(self, entries: list[dict], deleted: set[int], count_old: int) -> None:
        self.entries = entries
        self.deleted = deleted
        self.count_old = count_old
        self.map = {e["id"]: k for k, e in enumerate(entries)}
        self.renumbers = any(k != i for i, k in self.map.items())

    @property
    def alive(self) -> set[int]:
        return set(self.map)


def plan_styles(model: dict, old: list[dict], para_ids: set[int], char_ids: set[int]) -> StylePlan | None:
    """The checked plan for ``model["styles"]`` against the file's styles ``old`` (as exported), or None when
    the model leaves the table as the file has it. ``EditError`` for anything that cannot be saved."""
    entries = model.get("styles")
    if entries is None:
        return None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise EditError("the style table must be a list")
    if len(entries) < len(old):
        raise EditError("styles cannot be removed from the table (mark them deleted)")
    if entries == old:
        return None
    if [s.get("id") for s in old] != list(range(len(old))):
        raise EditError("this document's style ids are not 0, 1, 2 ...; its styles cannot be changed")
    changed: set[int] = set()
    deleted: set[int] = set()
    for i, e in enumerate(entries):
        if e.get("id") != i:
            raise EditError(f"style {i} has the wrong id {e.get('id')!r}")
        if e.get("deleted") not in (None, True, False):
            raise EditError("bad style deleted flag")
        if e.get("deleted"):
            deleted.add(i)
        if i < len(old):
            if e.get("type") != old[i]["type"]:
                raise EditError(f"the kind of style {i} cannot change")
            if any(e.get(k) != old[i][k] for k in EXISTING_FIELDS):
                changed.add(i)
        else:
            changed.add(i)
            if e.get("type") not in STYLE_TYPES:
                raise EditError(f"bad style kind {e.get('type')!r}")
    if 0 in deleted:
        raise EditError("the default style (바탕글) cannot be deleted")
    alive = [e for i, e in enumerate(entries) if i not in deleted]
    if len(alive) > MAX_STYLES:
        raise EditError(f"a document can have at most {MAX_STYLES} styles")
    alive_ids = {e["id"] for e in alive}

    def dangled(e: dict) -> bool:
        """The next style the file itself already named without having it: 한글 opens such files, so it is kept."""
        i = e["id"]
        return i < len(old) and e["next"] == old[i]["next"] and not (isinstance(e["next"], int) and 0 <= e["next"] < len(old))

    for i in sorted(changed - deleted):
        e = entries[i]
        if not _text_ok(e.get("name"), False):
            raise EditError(f"bad style name {e.get('name')!r}")
        if not _text_ok(e.get("engName", ""), True):
            raise EditError(f"bad English style name {e.get('engName')!r}")
        if not dangled(e) and (not _int_in(e.get("next"), 0, 255) or e["next"] not in alive_ids):
            raise EditError(f"style {e['name']!r} has an unknown next style {e.get('next')!r}")
        if not _int_in(e.get("paraShape"), 0, 65535) or e["paraShape"] not in para_ids:
            raise EditError(f"style {e['name']!r} has an unknown paragraph shape {e.get('paraShape')!r}")
        if not _int_in(e.get("charShape"), 0, 65535) or e["charShape"] not in char_ids:
            raise EditError(f"style {e['name']!r} has an unknown character shape {e.get('charShape')!r}")
    for e in alive:  # unchanged styles may not point at a deleted one either
        if e["next"] not in alive_ids and not dangled(e):
            raise EditError(f"style {e['name']!r} still has the deleted style {e['next']} as its next style")
    names: dict[str, list[int]] = {}
    for e in alive:
        names.setdefault(e["name"], []).append(e["id"])
    for name, ids in names.items():
        if len(ids) > 1 and any(i in changed for i in ids):
            raise EditError(f"the style name {name!r} is already used")
    for p in paragraphs_of(model):
        st = p.get("st", 0)
        if st not in alive_ids:
            raise EditError(f"a paragraph uses the style {st!r}, which does not exist" if st not in deleted
                            else f"a paragraph still uses the deleted style {st}")
    return StylePlan([dict(e) for e in alive], deleted, len(old))


# -- HWPX styles ----------------------------------------------------------------


def hwpx_apply_styles(ad, plan: StylePlan) -> None:
    """Update the ``hh:styles`` table in the header (ids still in the model's numbering; ``hwpx_renumber``
    finishes a deletion after the paragraphs are written)."""
    header = ad.file._header()
    container = header._container("styles")
    by_id = {int(el.get("id", -1)): el for el in container.findall(HH + "style")}
    for e in plan.entries:
        el = by_id.get(e["id"])
        if el is None:
            el = ET.SubElement(container, HH + "style")
            for k, v in (("id", e["id"]), ("type", e["type"]), ("name", e["name"]), ("engName", e.get("engName", "")),
                         ("paraPrIDRef", e["paraShape"]), ("charPrIDRef", e["charShape"]),
                         ("nextStyleIDRef", e["next"]), ("langID", 1042), ("lockForm", 0)):
                el.set(k, str(v))
            by_id[e["id"]] = el
        else:
            for attr, v in (("name", e["name"]), ("engName", e.get("engName", "")), ("paraPrIDRef", e["paraShape"]),
                            ("charPrIDRef", e["charShape"]), ("nextStyleIDRef", e["next"])):
                if el.get(attr) != str(v):
                    el.set(attr, str(v))
    header._dirty()


def hwpx_renumber_part(root: ET.Element, plan: StylePlan) -> None:
    """Renumber the ``styleIDRef`` of every paragraph below ``root`` after styles were deleted."""
    if not plan.renumbers:
        return
    for p in root.iter(HP + "p"):
        cur = p.get("styleIDRef")
        if cur is not None and cur.isdigit() and plan.map.get(int(cur), int(cur)) != int(cur):
            p.set("styleIDRef", str(plan.map[int(cur)]))


def hwpx_renumber(ad, plan: StylePlan) -> None:
    """Finish a save that deleted styles: drop their elements and renumber the rest (``id`` and
    ``nextStyleIDRef``), fix ``itemCnt``."""
    header = ad.file._header()
    container = header._container("styles")
    for el in list(container.findall(HH + "style")):
        old = int(el.get("id", -1))
        if old in plan.deleted:
            container.remove(el)
        else:
            el.set("id", str(plan.map[old]))
            nxt = int(el.get("nextStyleIDRef", 0))
            el.set("nextStyleIDRef", str(plan.map.get(nxt, 0)))
    container.set("itemCnt", str(len(container.findall(HH + "style"))))
    header._dirty()


def hwpx_set_count(ad) -> None:
    header = ad.file._header()
    container = header._container("styles")
    count = str(len(container.findall(HH + "style")))
    if container.get("itemCnt") != count:
        container.set("itemCnt", count)
        header._dirty()


# -- HWP 5.0 styles -------------------------------------------------------------


def _wstr(text: str) -> bytes:
    data = text.encode("utf-16-le")
    return struct.pack("<H", len(data) // 2) + data


def _parse_style(data: bytes) -> tuple[str, str, int, int, int, int, int, bytes]:
    (n,) = struct.unpack_from("<H", data, 0)
    name = data[2: 2 + 2 * n].decode("utf-16-le")
    pos = 2 + 2 * n
    (m,) = struct.unpack_from("<H", data, pos)
    eng = data[pos + 2: pos + 2 + 2 * m].decode("utf-16-le")
    pos += 2 + 2 * m
    kind, nxt, lang, para, char = struct.unpack_from("<BBhHH", data, pos)
    return name, eng, kind, nxt, lang, para, char, data[pos + 8:]


def hwp5_apply_styles(ad, plan: StylePlan, bump: Callable[[int, int], None]) -> None:
    """Rewrite the STYLE records of DocInfo for ``plan`` (``next`` already in the new numbering, deleted
    records removed) and set the style count of ID_MAPPINGS through ``bump(slot, new_count)``."""
    recs = ad.file.docinfo
    where = [i for i, r in enumerate(recs) if r.tag == R.TAG_STYLE]
    if not where and plan.count_old:
        raise EditError("this document has no style records")
    level = recs[where[0]].level if where else 1
    changed = False
    new_recs: dict[int, R.Record] = {}
    for e in plan.entries:
        nxt = plan.map.get(e["next"], e["next"])
        kind_byte = 0 if e["type"] == "PARA" else 1
        if e["id"] < plan.count_old:
            r = recs[where[e["id"]]]
            name, eng, kind, cur_next, lang, para, char, tail = _parse_style(r.data)
            if (name, eng, cur_next, para, char) != (e["name"], e.get("engName", ""), nxt, e["paraShape"], e["charShape"]):
                r.data = (_wstr(e["name"]) + _wstr(e.get("engName", "")) +
                          struct.pack("<BBhHH", kind, nxt, lang, e["paraShape"], e["charShape"]) + tail)
                changed = True
        else:
            data = (_wstr(e["name"]) + _wstr(e.get("engName", "")) +
                    struct.pack("<BBhHH", kind_byte, nxt, 1042, e["paraShape"], e["charShape"]) + b"\x00\x00")
            new_recs[e["id"]] = R.Record(R.TAG_STYLE, level, data)
    for i in sorted(plan.deleted & set(range(plan.count_old)), reverse=True):
        del recs[where[i]]
        changed = True
    if new_recs:
        remaining = [i for i, r in enumerate(recs) if r.tag == R.TAG_STYLE]
        at = remaining[-1] + 1 if remaining else _style_slot(recs)
        for k, rec in sorted(new_recs.items()):
            recs.insert(at, rec)
            at += 1
        changed = True
    if changed:
        bump(14, len(plan.entries))
        ad.file.mark_dirty("DocInfo")


def _style_slot(recs: list) -> int:
    """Where the first STYLE record goes in a DocInfo that has none: after the last paragraph shape."""
    last = max((i for i, r in enumerate(recs) if r.tag == R.TAG_PARA_SHAPE), default=len(recs) - 1)
    return last + 1


def hwp5_renumber(trees, plan: StylePlan) -> set[int]:
    """Renumber the style byte of every paragraph header; returns the indexes of the trees that changed."""
    changed: set[int] = set()

    def visit(nodes, k: int) -> None:
        for n in nodes:
            if n.rec.tag == R.TAG_PARA_HEADER and len(n.rec.data) >= 11:
                cur = n.rec.data[10]
                new = plan.map.get(cur, cur)
                if new != cur:
                    n.rec.data = n.rec.data[:10] + bytes([new]) + n.rec.data[11:]
                    changed.add(k)
            visit(n.children, k)

    for k, roots in enumerate(trees):
        visit(roots, k)
    return changed


# -- page borders ---------------------------------------------------------------

BORDER_KEYS = ("BOTH", "EVEN", "ODD")
TEXT_BORDERS = ("PAPER", "CONTENT")
FILL_AREAS = ("PAPER", "PAGE", "BORDER")
MAX_OFFSET = 60000


def check_page_border(pb: Any, border_ids: set[int]) -> dict:
    """The checked ``pageBorder`` (a copy); ``EditError`` when it cannot be written."""
    if not isinstance(pb, dict) or not pb or not set(pb) <= set(BORDER_KEYS):
        raise EditError(f"bad page border: {pb!r}")
    out = {}
    for key, e in pb.items():
        ok = (isinstance(e, dict) and e.get("borderFill") in border_ids and _int_in(e.get("borderFill"), 0, 65535)
              and e.get("textBorder") in TEXT_BORDERS and isinstance(e.get("headerInside"), bool)
              and isinstance(e.get("footerInside"), bool) and e.get("fillArea") in FILL_AREAS
              and isinstance(e.get("offset"), list) and len(e["offset"]) == 4
              and all(_int_in(v, 0, MAX_OFFSET) for v in e["offset"]))
        if not ok:
            raise EditError(f"bad page border ({key}): {e!r}")
        out[key] = {"borderFill": e["borderFill"], "textBorder": e["textBorder"], "headerInside": e["headerInside"],
                    "footerInside": e["footerInside"], "fillArea": e["fillArea"], "offset": list(e["offset"])}
    return out


def hwpx_page_borders(sec_pr: ET.Element | None) -> dict:
    out = {}
    if sec_pr is None:
        return out

    def num(el, key, default):
        try:
            return int(el.get(key)) if el is not None and el.get(key) not in (None, "") else default
        except ValueError:
            return default

    for pbf in sec_pr.findall(HP + "pageBorderFill"):
        off = pbf.find(HP + "offset")
        out[pbf.get("type", "BOTH")] = {
            "borderFill": num(pbf, "borderFillIDRef", 1), "textBorder": pbf.get("textBorder", "PAPER"),
            "headerInside": pbf.get("headerInside") == "1", "footerInside": pbf.get("footerInside") == "1",
            "fillArea": pbf.get("fillArea", "PAPER"),
            "offset": [num(off, k, 1417) for k in ("left", "right", "top", "bottom")]}
    return out


def hwpx_write_page_borders(sec_pr: ET.Element | None, pb: Any, border_ids: set[int]) -> bool:
    """Write ``pb`` into the section's ``hp:pageBorderFill`` elements when it differs; True when it changed."""
    if sec_pr is None or pb is None or pb == hwpx_page_borders(sec_pr):
        return False
    new = check_page_border(pb, border_ids)
    have = {el.get("type", "BOTH"): el for el in sec_pr.findall(HP + "pageBorderFill")}
    for key in BORDER_KEYS:
        if key not in new:
            if key in have:
                sec_pr.remove(have[key])
            continue
        e = new[key]
        el = have.get(key)
        if el is None:
            anchor = [i for i, c in enumerate(sec_pr) if c.tag in (HP + "pageBorderFill", HP + "endNotePr",
                                                                  HP + "footNotePr", HP + "pagePr")]
            el = ET.Element(HP + "pageBorderFill", {"type": key})
            sec_pr.insert(anchor[-1] + 1 if anchor else len(sec_pr), el)
            have[key] = el
        el.set("type", key)
        el.set("borderFillIDRef", str(e["borderFill"]))
        el.set("textBorder", e["textBorder"])
        el.set("headerInside", "1" if e["headerInside"] else "0")
        el.set("footerInside", "1" if e["footerInside"] else "0")
        el.set("fillArea", e["fillArea"])
        off = el.find(HP + "offset")
        if off is None:
            off = ET.SubElement(el, HP + "offset")
        for k, v in zip(("left", "right", "top", "bottom"), e["offset"]):
            off.set(k, str(v))
    return True


def hwp5_page_borders(secd) -> dict:
    out = {}
    if secd is None:
        return out
    nodes = [c for c in secd.children if c.rec.tag == R.TAG_PAGE_BORDER_FILL]
    for name, c in zip(BORDER_KEYS, nodes):
        if len(c.rec.data) >= 14:
            attr, ol, orr, ot, ob, bf = struct.unpack_from("<I4HH", c.rec.data)
            out[name] = {"borderFill": bf, "textBorder": "PAPER" if attr & 1 else "CONTENT",
                         "headerInside": bool(attr & 2), "footerInside": bool(attr & 4),
                         "fillArea": ["PAPER", "PAGE", "BORDER", "PAPER"][attr >> 3 & 3],
                         "offset": [ol, orr, ot, ob]}
    return out


def hwp5_write_page_borders(secd, pb: Any, border_ids: set[int]) -> bool:
    """Write ``pb`` into the ``PAGE_BORDER_FILL`` records under ``secd`` when it differs."""
    from .hwp5_model import Node  # the node class lives with the adapter

    if secd is None or pb is None or pb == hwp5_page_borders(secd):
        return False
    new = check_page_border(pb, border_ids)
    nodes = [c for c in secd.children if c.rec.tag == R.TAG_PAGE_BORDER_FILL]
    if nodes and len(nodes) != 3:
        raise EditError("this section's page border records are not the usual three")
    if len(new) != 3:
        raise EditError("a page border needs the BOTH, EVEN and ODD entries")
    if not nodes:
        level = secd.rec.level + 1
        after = max((i for i, c in enumerate(secd.children)
                     if c.rec.tag in (R.TAG_PAGE_DEF, R.TAG_FOOTNOTE_SHAPE)), default=-1)
        nodes = [Node(R.Record(R.TAG_PAGE_BORDER_FILL, level, b"\x00" * 14)) for _ in BORDER_KEYS]
        secd.children[after + 1: after + 1] = nodes
    for key, node in zip(BORDER_KEYS, nodes):
        e = new[key]
        data = node.rec.data
        (attr,) = struct.unpack_from("<I", data, 0)
        attr = attr & ~0x1F | (1 if e["textBorder"] == "PAPER" else 0) | (2 if e["headerInside"] else 0) \
            | (4 if e["footerInside"] else 0) | FILL_AREAS.index(e["fillArea"]) << 3
        node.rec.data = struct.pack("<I4HH", attr, *e["offset"], e["borderFill"]) + data[14:]
    return True
