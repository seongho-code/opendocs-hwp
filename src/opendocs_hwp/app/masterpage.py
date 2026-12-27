"""Master pages (바탕쪽) shown and edited in the editor.

A section's master pages are part of the model as ``sections[k]["masterPages"]``, a list of::

    {"key" | "tmp", "type", "pageNumber", "pageDuplicate", "pageFront", "width", "height", "paragraphs": [...]}

``type`` is ``BOTH`` (양쪽), ``ODD`` / ``EVEN`` (홀수/짝수 쪽), ``LAST_PAGE`` (마지막 쪽) or ``OPTIONAL_PAGE``
(임의 쪽, ``pageNumber`` is the page it is for); ``width``/``height`` are the text area (read only). The paragraphs
are an ordinary paragraph list (text, tables, pictures, shapes), edited like a header: the client addresses the list
as ``m<section>:<k>``. A model entry with a ``key`` is a master page of the file, one with a ``tmp`` is new, an
existing one that is missing from the list is deleted. A section without master pages of its own uses the ones of
the section before it (한글's "앞 구역 바탕쪽 사용") [추정: the files have no flag for it].

Where they live:

* HWPX: ``hp:secPr/hp:masterPage@idRef`` names a manifest item, a part ``Contents/masterPageN.xml`` whose root is
  ``hm:masterPage`` (``id``, ``type``, ``pageNumber``, ``pageDuplicate``, ``pageFront``) with one ``hp:subList``
  [스펙: KS X 6101 OWPML; 한글 file names/ids not seen, hwpx/validate.py and archive.py treat ids starting
  with ``masterpage`` as non-sections]. ``masterPageCnt`` counts them.
* HWP 5.0: ``LIST_HEADER`` records (34 bytes, text area width/height at offset 8) with their paragraphs among the
  children of the ``secd`` control, after ``PAGE_BORDER_FILL`` [관찰: basic_바탕쪽.hwp, one 양쪽 page]. The records
  carry no page type: the ``secd`` attribute bits 29 (양쪽), 30 (짝수), 31 (홀수) say which lists exist and
  the lists follow in the order BOTH, EVEN, ODD [관찰: 한글 viewer bisect; 한글 refuses a master page without the
  bits]. A file without the bits is read by position. 마지막 쪽/임의 쪽 (확장 바탕쪽) are not written to HWP 5.0.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwpx import namespaces as ns
from ..hwpx.xmlwriter import Element, to_xml_bytes
from .common import EditError, _int_in

HP = "{%s}" % ns.HP
HM = "{%s}" % ns.HM
OPF = "{%s}" % ns.OPF

TYPES = ("BOTH", "ODD", "EVEN", "LAST_PAGE", "OPTIONAL_PAGE")
HWP5_TYPES = ("BOTH", "EVEN", "ODD")  # the order the lists have in a secd [관찰: 한글 viewer bisect]
HWP5_BITS = {"BOTH": 1 << 29, "EVEN": 1 << 30, "ODD": 1 << 31}  # secd attribute bits that say which lists exist
MAX_MASTERS = 8


# -- checks ---------------------------------------------------------------------


def check_model(model: dict, fmt: str) -> None:
    """The master pages of every section: types, at most one per type (임의 쪽: per page number), a paragraph list."""
    for sec in model["sections"]:
        mps = sec.get("masterPages")
        if mps is None:
            continue
        if not isinstance(mps, list) or len(mps) > MAX_MASTERS:
            raise EditError("bad master pages")
        seen: set = set()
        for mp in mps:
            if not isinstance(mp, dict):
                raise EditError("bad master page")
            if mp.get("type") not in TYPES:
                raise EditError(f"bad master page type {mp.get('type')!r}")
            if not (mp.get("key") or mp.get("tmp")):
                raise EditError("a new master page needs a tmp id")
            page = mp.get("pageNumber", 0)
            if not _int_in(page, 0, 65535):
                raise EditError(f"bad master page number {page!r}")
            if mp["type"] == "OPTIONAL_PAGE" and not page:
                raise EditError("a 임의 쪽 master page needs the page number it is for")
            for flag in ("pageDuplicate", "pageFront"):
                if not isinstance(mp.get(flag, False), bool):
                    raise EditError(f"bad master page {flag}")
            mark = (mp["type"], page if mp["type"] == "OPTIONAL_PAGE" else 0)
            if mark in seen:
                raise EditError(f"a section can hold only one {mp['type']} master page")
            seen.add(mark)
            paras = mp.get("paragraphs")
            if not isinstance(paras, list) or not paras:
                raise EditError("a master page needs a paragraph")
            _check_content(paras)
        if fmt == "hwp":
            types = [mp["type"] for mp in mps]
            if any(t not in HWP5_TYPES for t in types):
                raise EditError("HWP 5.0 files cannot hold 마지막 쪽/임의 쪽 master pages here")


#: New controls that cannot go into a master page (they belong to the section or to the body text).
_NOT_HERE = {"secd", "cold", "header", "footer", "pageNum", "newNum", "pageHiding", "footnote", "endnote",
             "fieldBegin", "fieldEnd", "bookmark", "comment"}


def _check_content(paragraphs: list[dict]) -> None:
    for p in paragraphs:
        for it in p["items"]:
            if "t" in it:
                continue
            if "c" not in it and it.get("kind") in _NOT_HERE:
                raise EditError(f"a {it.get('kind')} cannot be placed in a master page")
            for lst in it.get("lists", ()):
                _check_content(lst["paragraphs"])


def text_area(page: dict) -> tuple[int, int]:
    """The width and height of the text area of a page definition (also what 한글 writes for a master page)."""
    w, h = sorted((page["width"], page["height"]))
    if page.get("landscape"):
        w, h = h, w
    return (max(w - page["left"] - page["right"] - page.get("gutter", 0), 1000),
            max(h - page["top"] - page["bottom"] - page["header"] - page["footer"], 1000))


def _flag(value: bool) -> str:
    return "1" if value else "0"


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# -- HWPX -----------------------------------------------------------------------


def _hwpx_masters(ad, section) -> list[tuple[ET.Element, object, ET.Element]]:
    """(``hp:masterPage`` reference, manifest item, part root) of every master page of the section."""
    from .sections import hwpx_sec_pr

    sec_pr = hwpx_sec_pr(section.root)
    if sec_pr is None:
        return []
    pkg = ad.file.package
    items = {m.id: m for m in pkg.manifest()}
    out = []
    for ref in sec_pr.findall(HP + "masterPage"):
        item = items.get(ref.get("idRef", ""))
        if item is None or item.href not in pkg:
            continue
        root = pkg.xml(item.href).root
        if root.tag in ns.MASTER_PAGE_TAGS and root.find(HP + "subList") is not None:
            out.append((ref, item, root))
    return out


def hwpx_export(ad, section) -> list[dict]:
    out = []
    for _ref, _item, root in _hwpx_masters(ad, section):
        sub = root.find(HP + "subList")
        entry = {"key": ad.reg.key(root), "type": root.get("type", "BOTH"),
                 "pageNumber": _int(root.get("pageNumber")), "pageDuplicate": root.get("pageDuplicate") == "1",
                 "pageFront": root.get("pageFront") == "1",
                 "width": _int(sub.get("textWidth")), "height": _int(sub.get("textHeight")),
                 "paragraphs": [ad._paragraph(p) for p in sub.findall(HP + "p")]}
        if entry["type"] not in TYPES:
            entry["type"] = "BOTH"
        out.append(entry)
    return out


def _next_master(ad) -> tuple[str, str]:
    pkg = ad.file.package
    used = {m.id for m in pkg.manifest()}
    n = 0
    while f"masterpage{n}" in used or f"Contents/masterPage{n}.xml" in pkg:
        n += 1
    return f"masterpage{n}", f"Contents/masterPage{n}.xml"


def hwpx_apply(ad, section, sec: dict, page: dict) -> bool:
    """Write the master pages of ``sec`` into the section ``section``; True when the section part changed.
    New parts are listed in ``ad.master_new`` (undone by ``hwpx_rollback``), parts of deleted pages in
    ``ad.master_gone`` (removed by ``hwpx_finish`` once the whole save went through)."""
    mps = sec.get("masterPages")
    if mps is None:
        return False
    from .sections import hwpx_sec_pr

    pkg = ad.file.package
    have = {ad.reg.key(root): (ref, item, root) for ref, item, root in _hwpx_masters(ad, section)}
    kept = set()
    for mp in mps:
        key = mp.get("key")
        if key:
            if key not in have:
                raise EditError(f"unknown master page {key!r}")
            kept.add(key)
    sec_pr = hwpx_sec_pr(section.root)
    if sec_pr is None:
        if not mps:
            return False
        raise EditError("the section has no section definition")
    changed = False
    for key, (ref, item, root) in have.items():
        if key not in kept:
            sec_pr.remove(ref)
            ad.master_gone.append(item)
            changed = True
    for mp in mps:
        key = mp.get("key")
        if key:
            _ref, item, root = have[key]
            dirty = False
            for attr, want in (("type", mp["type"]), ("pageNumber", str(mp.get("pageNumber", 0))),
                               ("pageDuplicate", _flag(mp.get("pageDuplicate", False))),
                               ("pageFront", _flag(mp.get("pageFront", False)))):
                if root.get(attr, "0" if attr != "type" else "BOTH") != want:
                    root.set(attr, want)
                    dirty = True
            if ad._apply_container(root.find(HP + "subList"), mp["paragraphs"]):
                dirty = True
            if dirty:
                pkg.mark_dirty(item.href)
        else:
            _new_part(ad, sec_pr, mp, page)
            changed = True
    if changed:
        sec_pr.set("masterPageCnt", str(len(sec_pr.findall(HP + "masterPage"))))
    return changed


def _new_part(ad, sec_pr: ET.Element, mp: dict, page: dict) -> None:
    pkg = ad.file.package
    item_id, href = _next_master(ad)
    width, height = text_area(page)
    root = Element("hm:masterPage", {**ns.root_namespace_attrs(), "id": item_id, "type": mp["type"],
                                     "pageNumber": mp.get("pageNumber", 0),
                                     "pageDuplicate": _flag(mp.get("pageDuplicate", False)),
                                     "pageFront": _flag(mp.get("pageFront", False))})
    root.sub("hp:subList", {"id": "", "textDirection": "HORIZONTAL", "lineWrap": "BREAK", "vertAlign": "TOP",
                            "linkListIDRef": 0, "linkListNextIDRef": 0, "textWidth": width, "textHeight": height,
                            "hasTextRef": 0, "hasNumRef": 0})
    pkg.write(href, to_xml_bytes(root))
    ad.master_new.append(href)
    pkg.add_manifest_item(item_id, href, "application/xml", embedded=False)
    hpf = pkg.xml("Contents/content.hpf").root
    spine = hpf.find(OPF + "spine")
    if spine is not None:
        refs = list(spine)
        at = 0
        for i, r in enumerate(refs):
            if r.get("idref") == "header" or str(r.get("idref", "")).startswith("masterpage"):
                at = i + 1
        spine.insert(at, ET.Element(OPF + "itemref", {"idref": item_id, "linear": "yes"}))
    new_root = pkg.xml(href).root
    sub = new_root.find(HP + "subList")
    ad._apply_container(sub, mp["paragraphs"])
    mp["key"] = ad.reg.key(new_root)
    if mp.get("tmp"):
        ad.created[str(mp["tmp"])] = mp["key"]
    pkg.mark_dirty(href)
    # after the page border/fill definitions, where 한글 writes them
    ET.SubElement(sec_pr, HP + "masterPage", {"idRef": item_id})


def hwpx_rollback(ad) -> None:
    """Take back the parts a failed save made."""
    pkg = ad.file.package
    hpf = pkg.xml("Contents/content.hpf").root
    for href in ad.master_new:
        item = next((m for m in pkg.manifest() if m.href == href), None)
        if item is not None:
            for parent in hpf.iter():
                for child in list(parent):
                    if child is item.element or (child.tag == OPF + "itemref" and child.get("idref") == item.id):
                        parent.remove(child)
            pkg.mark_dirty("Contents/content.hpf")
        if href in pkg:
            pkg.remove(href)
    ad.master_new = []
    ad.master_gone = []


def hwpx_finish(ad) -> None:
    """Drop the parts (and manifest/spine entries) of the master pages deleted by this save."""
    pkg = ad.file.package
    hpf = pkg.xml("Contents/content.hpf").root
    for item in ad.master_gone:
        for parent in hpf.iter():
            for child in list(parent):
                if child is item.element or (child.tag == OPF + "itemref" and child.get("idref") == item.id):
                    parent.remove(child)
        pkg.mark_dirty("Contents/content.hpf")
        if item.href in pkg:
            pkg.remove(item.href)
    ad.master_new = []
    ad.master_gone = []


# -- HWP 5.0 --------------------------------------------------------------------


def hwp5_types(secd, count: int) -> list[str]:
    """The types of the ``count`` master-page lists of a secd: the attribute bits 29 (양쪽), 30 (짝수), 31 (홀수) name
    them, in that order [관찰]; a file without the bits is read by position, BOTH, EVEN, ODD."""
    attr = struct.unpack_from("<I", secd.rec.data, 4)[0] if len(secd.rec.data) >= 8 else 0
    types = [t for t in HWP5_TYPES if attr & HWP5_BITS[t]]
    if len(types) != count:
        types = list(HWP5_TYPES[:count]) + ["ODD"] * max(0, count - len(HWP5_TYPES))
    return types[:count]


def hwp5_export(ad, secd) -> list[dict]:
    if secd is None:
        return []
    groups = ad._list_groups(secd)
    types = hwp5_types(secd, len(groups))
    out = []
    for (lh, paras), kind in zip(groups, types):
        d = lh.rec.data
        width, height = struct.unpack_from("<II", d, 8) if len(d) >= 16 else (0, 0)
        out.append({"key": ad.reg.key(lh), "type": kind, "pageNumber": 0,
                    "pageDuplicate": False, "pageFront": False, "width": width, "height": height,
                    "paragraphs": [ad._paragraph(p) for p in paras]})
    return out


def hwp5_apply(ad, secd, sec: dict, page: dict) -> bool:
    """Write the master pages of ``sec`` under ``secd`` (the section definition node); True when changed."""
    from .hwp5_model import Node

    mps = sec.get("masterPages")
    if mps is None or secd is None:
        return False
    groups = ad._list_groups(secd)
    by_key = {ad.reg.key(lh): (lh, paras) for lh, paras in groups}
    for mp in mps:
        if mp.get("key") and mp["key"] not in by_key:
            raise EditError(f"unknown master page {mp['key']!r}")
    # the secd bits say which lists follow, written in the order 양쪽, 짝수, 홀수 [관찰]
    order = sorted(mps, key=lambda mp: HWP5_TYPES.index(mp["type"]))
    level = secd.rec.level + 1
    changed = False
    new_nodes: list = []
    for mp in order:
        if mp.get("key"):
            lh, old = by_key[mp["key"]]
            paras = ad._apply_list(mp["paragraphs"], level, lh)
            if [id(n) for n in paras] != [id(n) for n in old]:
                changed = True
            count = struct.pack("<h", len(paras))
            if lh.rec.data[:2] != count:
                lh.rec.data = count + lh.rec.data[2:]
                changed = True
        else:
            width, height = text_area(page)
            data = struct.pack("<HHI", 1, 0, 0) + struct.pack("<IIBB", width, height, 0, 0) + b"\x00" * 16
            lh = Node(R.Record(R.TAG_LIST_HEADER, level, data))
            paras = ad._apply_list(mp["paragraphs"], level, lh)
            lh.rec.data = struct.pack("<h", len(paras)) + lh.rec.data[2:]
            mp["key"] = ad.reg.key(lh)
            if mp.get("tmp"):
                ad.created[str(mp["tmp"])] = mp["key"]
            changed = True
        new_nodes.append((lh, paras))
    if [id(lh) for lh, _ in new_nodes] != [id(lh) for lh, _ in groups]:
        changed = True
    if changed:
        attr = struct.unpack_from("<I", secd.rec.data, 4)[0] & 0x1FFFFFFF
        for mp in order:
            attr |= HWP5_BITS[mp["type"]]
        secd.rec.data = secd.rec.data[:4] + struct.pack("<I", attr) + secd.rec.data[8:]
        member = {id(n) for lh, ps in groups for n in [lh, *ps]}
        rest = [c for c in secd.children if id(c) not in member]
        secd.children = rest + [n for lh, ps in new_nodes for n in [lh, *ps]]
    return changed
