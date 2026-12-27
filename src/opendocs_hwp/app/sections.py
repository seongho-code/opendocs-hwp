"""Page setup, section breaks, new numbers and page hiding made in the editor.

Page setup is not a control: the model's ``sections[k]["page"]`` is edited and saving writes it back to the
section definition when it differs from the file (HWPX ``hp:secPr/hp:pagePr``, HWP 5.0 ``PAGE_DEF`` under the
``secd`` control)::

    page = {"width", "height", "landscape", "left", "right", "top", "bottom", "header", "footer", "gutter",
            "binding"}

``width``/``height`` are the paper size as 한글 stores it (the portrait size; ``landscape`` rotates it, the
file does not swap them), ``binding`` is the 제본 방식 ``LEFT_ONLY`` / ``LEFT_RIGHT`` / ``TOP_BOTTOM``
(HWPX ``gutterType``, PAGE_DEF attribute bits 1-2). A page that is not as the file has it is checked
(``check_page``) and refused with ``EditError`` when it leaves no room for text.

Grid (줄 격자 / 글자 격자 / 원고지 정서법): ``sections[k]["grid"] = {"line", "char", "wonggoji"}``, the pitches in
HWPUNIT (0 = off) and the 원고지 flag. HWPX ``hp:secPr/hp:grid@lineGrid/charGrid/wonggojiFormat`` [스펙: OWPML],
HWP 5.0 ``secd`` control: HWPUNIT16 세로 줄맞춤 (offset 10), HWPUNIT16 가로 줄맞춤 (offset 12) and attribute bit 22 원고지 정서법
[스펙: HWP 5.0 표 129/130]. A grid that differs from the file is written back, and the stored line layout of the section
is dropped then (한글 lays it out again).

Sections: every exported section has a ``key``; a section made in the editor has a ``tmp`` instead and its
first paragraph starts with a new ``secd`` item (and, when the source section has one, a new ``cold`` item),
both with ``from`` = the key (or tmp) of the control they copy. ``created`` maps the section's ``tmp`` to its new
key. Existing sections cannot be removed or reordered; a model without any section key must have as many
sections as the document (older clients).

New controls (new-control protocol, see common.py):

``secd``       ``{from}`` copy of a section definition (page definition, note shapes, page border/fill; master
               pages are not copied; the start numbers restart at 0 = "continue").
``cold``       ``{from}`` copy of a column definition, or ``{cols}`` a new one (app/columns.py).
``newNum``     ``{numType: PAGE|FOOTNOTE|ENDNOTE|PICTURE|TABLE|EQUATION, number}`` 새 번호로 시작.
``pageHiding`` (alias ``pageHide``) ``{hide: {header, footer, masterPage, border, fill, pageNum}}`` 감추기.

Both adapters call ``hwpx_build`` / ``hwp5_build`` from ``_build_control``.
"""

from __future__ import annotations

import copy
import re
import struct
import xml.etree.ElementTree as ET

from ..hwp5 import records as R
from ..hwp5.writer import _cid, _ctrl_chars, text_direction, text_direction_name
from ..hwpx import namespaces as ns
from .columns import check_cols
from .common import AUTO_NUMBER_TYPES, EditError, _int_in, text_dir

HP = "{%s}" % ns.HP
OPF = "{%s}" % ns.OPF

SECTION_KINDS = {"newNum", "pageHiding", "pageHide", "secd", "cold"}
BINDINGS = ("LEFT_ONLY", "LEFT_RIGHT", "TOP_BOTTOM")
PAGE_FIELDS = ("width", "height", "left", "right", "top", "bottom", "header", "footer", "gutter")
#: Page hiding flags: model name, HWPX attribute, HWP 5.0 attribute bit.
HIDE_FIELDS = (("header", "hideHeader", 0x01), ("footer", "hideFooter", 0x02), ("masterPage", "hideMasterPage", 0x04),
               ("border", "hideBorder", 0x08), ("fill", "hideFill", 0x10), ("pageNum", "hidePageNum", 0x20))
MIN_PAPER = 5000          # about 18 mm
MAX_PAPER = 1_200_000     # about 4.2 m
MAX_MARGIN = 600_000
MIN_BODY = 1000


# -- page setup -----------------------------------------------------------------


def check_page(page: object) -> dict:
    """The checked page definition (a copy); ``EditError`` when it cannot be a paper."""
    if not isinstance(page, dict):
        raise EditError("bad page setup")
    out = {}
    for k in PAGE_FIELDS:
        v = page.get(k)
        hi = MAX_PAPER if k in ("width", "height") else MAX_MARGIN
        lo = MIN_PAPER if k in ("width", "height") else 0
        if not _int_in(v, lo, hi):
            raise EditError(f"bad page setup: {k} = {v!r}")
        out[k] = v
    if not isinstance(page.get("landscape"), bool):
        raise EditError("bad page setup: landscape must be true or false")
    out["landscape"] = page["landscape"]
    binding = page.get("binding", "LEFT_ONLY")
    if binding not in BINDINGS:
        raise EditError(f"bad page setup: binding = {binding!r}")
    out["binding"] = binding
    w, h = sorted((out["width"], out["height"]))
    if out["landscape"]:
        w, h = h, w
    if w - out["left"] - out["right"] - out["gutter"] < MIN_BODY:
        raise EditError("bad page setup: the margins leave no room for text across the page")
    if h - out["top"] - out["bottom"] - out["header"] - out["footer"] < MIN_BODY:
        raise EditError("bad page setup: the margins leave no room for text down the page")
    return out


def same_page(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in (*PAGE_FIELDS, "landscape", "binding"))


MAX_GRID = 65535  # HWPUNIT16
NO_GRID = {"line": 0, "char": 0, "wonggoji": False}


def check_grid(grid: object) -> dict:
    """The checked grid (a copy); ``EditError`` when it is not ``{line, char, wonggoji}``."""
    if not isinstance(grid, dict) or not set(grid) <= {"line", "char", "wonggoji"}:
        raise EditError("bad grid")
    out = dict(NO_GRID)
    for k in ("line", "char"):
        v = grid.get(k, 0)
        if not _int_in(v, 0, MAX_GRID):
            raise EditError(f"bad grid: {k} = {v!r}")
        out[k] = v
    if not isinstance(grid.get("wonggoji", False), bool):
        raise EditError("bad grid: wonggoji must be true or false")
    out["wonggoji"] = grid.get("wonggoji", False)
    return out


def same_grid(a: dict, b: dict) -> bool:
    return all(a.get(k, NO_GRID[k]) == b.get(k, NO_GRID[k]) for k in NO_GRID)


# -- sections -------------------------------------------------------------------


def assign_keys(ad, count: int) -> list[str]:
    """The adapter's section keys (``sec1``, ``sec2`` ...), one per section in order."""
    keys = getattr(ad, "sec_keys", None)
    if keys is None or len(keys) != count:
        ad.sec_keys = keys = [f"sec{i + 1}" for i in range(count)]
        ad.sec_counter = count
    return keys


def _starts_with_secd(sec: dict) -> bool:
    """[관찰] 한글-saved forms put the column definition before the section definition in the first paragraph
    (cold, secd, ...): the section definition need only come among the leading controls, before any text."""
    paragraphs = sec.get("paragraphs") or []
    for it in (paragraphs[0]["items"] if paragraphs else []):
        if "t" in it:
            break
        if it.get("kind") == "secd":
            return True
    return False


def keyed(ad, key: str, sec: dict) -> dict:
    """The exported section with its key first; remembers its page for ``check_model``."""
    ad.page_base[key] = dict(sec["page"])
    bare = ad.__dict__.setdefault("bare_sections", set())
    bare.discard(key)
    if not _starts_with_secd(sec):
        bare.add(key)
    return {"key": key} | sec


def new_key(ad) -> str:
    ad.sec_counter += 1
    return f"sec{ad.sec_counter}"


def plan_sections(keys: list[str], secs: list[dict]) -> list[int | None]:
    """For each model section the index of the existing section it is, or None for a new one."""
    if not secs:
        raise EditError("a document needs a section")
    if not any("key" in s or "tmp" in s for s in secs):
        if len(secs) != len(keys):
            raise EditError("sections cannot be added or removed without section keys")
        return list(range(len(keys)))
    plan: list[int | None] = []
    for s in secs:
        if s.get("key") is not None:
            if s["key"] not in keys:
                raise EditError(f"unknown section {s['key']!r}")
            plan.append(keys.index(s["key"]))
        elif s.get("tmp"):
            plan.append(None)
        else:
            raise EditError("a new section needs a tmp id")
    if [i for i in plan if i is not None] != list(range(len(keys))):
        raise EditError("sections cannot be removed or reordered")
    return plan


def _check_hide(hide: object) -> dict:
    names = {n for n, _, _ in HIDE_FIELDS}
    if not (isinstance(hide, dict) and set(hide) <= names and all(isinstance(v, bool) for v in hide.values())):
        raise EditError(f"bad page hiding: {hide!r}")
    if not any(hide.values()):
        raise EditError("page hiding needs at least one thing to hide")
    return {n: bool(hide.get(n)) for n in names}


def check_item(it: dict) -> None:
    """Fields of a new ``newNum`` / ``pageHiding`` / ``secd`` / ``cold`` control."""
    kind = it.get("kind")
    if kind == "newNum":
        if it.get("numType") not in AUTO_NUMBER_TYPES:
            raise EditError(f"bad new number type {it.get('numType')!r}")
        if not _int_in(it.get("number"), 0, 65535):
            raise EditError(f"bad new number {it.get('number')!r}")
    elif kind in ("pageHiding", "pageHide"):
        _check_hide(it.get("hide"))
    elif kind == "cold" and it.get("from") is None and "cols" in it:
        check_cols(it["cols"])
    elif kind in ("secd", "cold"):
        if not isinstance(it.get("from"), str) or not it["from"]:
            raise EditError(f"a new {kind} needs the control it copies (from)")


def check_model(model: dict, base: dict | None = None, bare: set[str] = frozenset()) -> None:
    """Pages, new sections and where the new controls of this module may go. ``base`` maps section keys to the
    pages as exported: a page that is as the file has it is not checked (an odd file is not the editor's fault).
    ``bare`` names the sections that had no section definition when read: they need not get one."""
    for sec in model["sections"]:
        if "page" in sec and not (base and sec.get("key") in base and isinstance(sec["page"], dict)
                                  and same_page(base[sec["key"]], sec["page"])):
            check_page(sec["page"])
        if "grid" in sec:
            check_grid(sec["grid"])
        if "textDir" in sec:
            text_dir(sec)
        paragraphs = sec.get("paragraphs") or []
        if "key" not in sec and sec.get("tmp"):
            lead = [it for it in paragraphs[0]["items"] if "t" not in it] if paragraphs else []
            if not any(it.get("kind") == "secd" and "c" not in it for it in lead):
                raise EditError("a new section must start with a section definition")
        if not _starts_with_secd(sec) and sec.get("key") not in bare:
            raise EditError("구역의 첫 문단은 구역 정의로 시작해야 합니다. 구역 정의를 지웠거나 그 앞에 내용을 넣었으면 되돌려 주세요.")

        def visit(paras: list[dict], top: bool) -> None:
            for p in paras:
                for it in p["items"]:
                    if "t" in it:
                        continue
                    kind = it.get("kind")
                    if "c" not in it and kind in SECTION_KINDS:
                        check_item(it)
                        if kind in ("newNum", "pageHiding", "pageHide", "cold") and not top:
                            raise EditError(f"a {kind} can only be placed in the body of a section")
                    for lst in it.get("lists", ()):
                        visit(lst["paragraphs"], False)

        visit(paragraphs, True)


def resolve(ad, ref: str) -> str:
    """The key a ``from`` names (it may be the tmp of a control made earlier in this save)."""
    return ad.created.get(ref, ref)


# -- HWPX -----------------------------------------------------------------------


def hwpx_page(page_pr: ET.Element) -> dict:
    margin = page_pr.find(HP + "margin")

    def g(key: str, default: int) -> int:
        try:
            return int(margin.get(key)) if margin is not None and margin.get(key) not in (None, "") else default
        except ValueError:
            return default

    def a(key: str, default: int) -> int:
        try:
            return int(page_pr.get(key)) if page_pr.get(key) not in (None, "") else default
        except ValueError:
            return default

    binding = page_pr.get("gutterType", "LEFT_ONLY")
    return {"width": a("width", 59528), "height": a("height", 84188), "landscape": page_pr.get("landscape") == "NARROWLY",
            "left": g("left", 8504), "right": g("right", 8504), "top": g("top", 5668), "bottom": g("bottom", 4252),
            "header": g("header", 4252), "footer": g("footer", 4252), "gutter": g("gutter", 0),
            "binding": binding if binding in BINDINGS else "LEFT_ONLY"}


def hwpx_sec_pr(root: ET.Element) -> ET.Element | None:
    sec_pr = root.find(f"{HP}p/{HP}run/{HP}secPr")
    return sec_pr if sec_pr is not None else root.find(f".//{HP}secPr")


def hwpx_write_page(root: ET.Element, page: dict, base: dict | None = None) -> bool:
    """Write ``page`` into the section's ``hp:pagePr`` when it differs; True when something changed.
    ``base`` is the page the editor was given (the default one for a section without a page definition)."""
    sec_pr = hwpx_sec_pr(root)
    page_pr = sec_pr.find(HP + "pagePr") if sec_pr is not None else None
    if page_pr is None:
        if base is not None and isinstance(page, dict) and same_page(base, page):
            return False
        raise EditError("이 구역에는 쪽 설정이 없어 용지 설정을 바꿀 수 없습니다.")
    if isinstance(page, dict) and same_page(hwpx_page(page_pr), page):
        return False
    new = check_page(page)
    page_pr.set("landscape", "NARROWLY" if new["landscape"] else "WIDELY")
    page_pr.set("width", str(new["width"]))
    page_pr.set("height", str(new["height"]))
    page_pr.set("gutterType", new["binding"])
    margin = page_pr.find(HP + "margin")
    if margin is None:
        margin = ET.SubElement(page_pr, HP + "margin")
    for key in ("header", "footer", "gutter", "left", "right", "top", "bottom"):
        margin.set(key, str(new[key]))
    return True


def hwpx_grid(sec_pr: ET.Element | None) -> dict:
    grid = sec_pr.find(HP + "grid") if sec_pr is not None else None
    if grid is None:
        return dict(NO_GRID)

    def a(key: str) -> int:
        try:
            return min(max(int(grid.get(key) or 0), 0), MAX_GRID)
        except ValueError:
            return 0

    return {"line": a("lineGrid"), "char": a("charGrid"), "wonggoji": grid.get("wonggojiFormat") == "1"}


def hwpx_write_grid(root: ET.Element, grid: dict) -> bool:
    """Write ``grid`` into ``hp:secPr/hp:grid`` when it differs; True when something changed."""
    sec_pr = hwpx_sec_pr(root)
    if isinstance(grid, dict) and same_grid(hwpx_grid(sec_pr), grid):
        return False
    new = check_grid(grid)
    if sec_pr is None:
        raise EditError("the section has no section definition")
    el = sec_pr.find(HP + "grid")
    if el is None:
        el = ET.Element(HP + "grid")
        sec_pr.insert(0, el)  # first child of secPr [관찰: every sample]
    el.set("lineGrid", str(new["line"]))
    el.set("charGrid", str(new["char"]))
    el.set("wonggojiFormat", "1" if new["wonggoji"] else "0")
    return True


def hwpx_text_dir(sec_pr: ET.Element | None) -> str:
    """The section's 글자 방향 in the model: "" (horizontal), "VERTICAL" or "VERTICALALL"."""
    value = sec_pr.get("textDirection") if sec_pr is not None else None
    return value if value in ("VERTICAL", "VERTICALALL") else ""


def hwpx_write_text_dir(root: ET.Element, sec: dict) -> bool:
    """Write the section's 글자 방향 into ``hp:secPr`` when it differs; True when something changed."""
    value = text_dir(sec)
    sec_pr = hwpx_sec_pr(root)
    head = None
    if "textDirHead" in sec and sec_pr is not None:
        head = "1" if sec["textDirHead"] else "0"
        if head == sec_pr.get("textVerticalWidthHead", "0"):
            head = None
    if (hwpx_text_dir(sec_pr) or "HORIZONTAL") == value and head is None:
        return False
    if sec_pr is None:
        raise EditError("the section has no section definition")
    sec_pr.set("textDirection", value)
    if head is not None:
        sec_pr.set("textVerticalWidthHead", head)
    return True


def hwpx_build(ad, it: dict) -> ET.Element:
    """The element of a new ``newNum`` / ``pageHiding`` / ``secd`` / ``cold`` control."""
    check_item(it)
    kind = it["kind"]
    if kind == "newNum":
        el = ET.Element(HP + "ctrl")
        ET.SubElement(el, HP + "newNum", {"num": str(it["number"]), "numType": it["numType"]})
    elif kind in ("pageHiding", "pageHide"):
        hide = _check_hide(it["hide"])
        el = ET.Element(HP + "ctrl")
        ET.SubElement(el, HP + "pageHiding", {attr: "1" if hide[name] else "0" for name, attr, _ in HIDE_FIELDS})
    elif kind == "cold" and it.get("from") is None:
        from .columns import hwpx_build as build_cols

        return build_cols(ad, it)
    else:
        src = ad.reg.get(resolve(ad, it["from"]))
        if not isinstance(src, ET.Element):
            raise EditError(f"cannot copy {it['from']!r}")
        if kind == "secd":
            if src.tag != HP + "secPr":
                raise EditError(f"{it['from']!r} is not a section definition")
            el = copy.deepcopy(src)
            for master in el.findall(HP + "masterPage"):
                el.remove(master)
            start = el.find(HP + "startNum")
            if start is not None:
                for attr in ("page", "pic", "tbl", "equation"):
                    if start.get(attr) is not None:
                        start.set(attr, "0")
        else:
            inner = src if src.tag == HP + "colPr" else src.find(HP + "colPr")
            if inner is None:
                raise EditError(f"{it['from']!r} is not a column definition")
            el = ET.Element(HP + "ctrl")
            el.append(copy.deepcopy(inner))
    ad.created[str(it["tmp"])] = ad.reg.key(el)
    return el


def hwpx_new_section(ad, template: str, after: str | None) -> str:
    """Add an empty section part shaped like ``template`` after the section part ``after`` (first when None).
    Returns its part name. Manifest, spine and ``secCnt`` follow."""
    pkg = ad.file.package
    numbers = [int(m.group(1)) for n in pkg.names() if (m := re.fullmatch(r"Contents/section(\d+)\.xml", n))]
    n = max(numbers, default=-1) + 1
    used = {m.id for m in pkg.manifest()}
    while f"section{n}" in used or f"Contents/section{n}.xml" in pkg:
        n += 1
    name = f"Contents/section{n}.xml"
    item_id = f"section{n}"
    pkg.write(name, pkg.read(template))
    root = pkg.xml(name).root
    for child in list(root):
        root.remove(child)
    pkg.mark_dirty(name)
    src = next(m for m in pkg.manifest() if m.href == template)
    pkg.add_manifest_item(item_id, name, src.media_type, embedded=src.element.get("isEmbeded") is not None)
    hpf = pkg.xml("Contents/content.hpf").root
    spine = hpf.find(OPF + "spine")
    if spine is None:
        raise EditError("content.hpf has no opf:spine")
    by_href = {m.href: m.id for m in pkg.manifest()}
    refs = list(spine)
    ref = ET.Element(OPF + "itemref", {"idref": item_id, "linear": "yes"})
    anchor = by_href.get(after) if after else None
    at = next((i + 1 for i, r in enumerate(refs) if r.get("idref") == anchor), None) if anchor else None
    if at is None:
        first = next((i for i, r in enumerate(refs) if r.get("idref") in by_href.values() and r.get("idref") != "header"), len(refs))
        at = first
    spine.insert(at, ref)
    pkg.mark_dirty("Contents/content.hpf")
    header = ad.file._header()
    header.part.root.set("secCnt", str(len(pkg.section_names())))
    header._dirty()
    return name


def hwpx_drop_section(ad, name: str) -> None:
    """Undo ``hwpx_new_section`` (the part, its manifest item and spine entry, ``secCnt``)."""
    pkg = ad.file.package
    hpf = pkg.xml("Contents/content.hpf").root
    item = next((m for m in pkg.manifest() if m.href == name), None)
    if item is not None:
        for parent in hpf.iter():
            for child in list(parent):
                if child is item.element or (child.tag == OPF + "itemref" and child.get("idref") == item.id):
                    parent.remove(child)
        pkg.mark_dirty("Contents/content.hpf")
    if name in pkg:
        pkg.remove(name)
    header = ad.file._header()
    header.part.root.set("secCnt", str(len(pkg.section_names())))
    header._dirty()


# -- HWP 5.0 --------------------------------------------------------------------


def hwp5_page(data: bytes) -> dict | None:
    if len(data) < 40:
        return None
    w, h, left, right, top, bottom, header, footer, gutter, attr = struct.unpack_from("<10I", data)
    return {"width": w, "height": h, "landscape": bool(attr & 1), "left": left, "right": right, "top": top,
            "bottom": bottom, "header": header, "footer": footer, "gutter": gutter,
            "binding": BINDINGS[attr >> 1 & 3] if (attr >> 1 & 3) < len(BINDINGS) else "LEFT_ONLY"}


def hwp5_grid(data: bytes) -> dict:
    """The grid of a ``secd`` control header (with its control id)."""
    if len(data) < 14:
        return dict(NO_GRID)
    (attr,) = struct.unpack_from("<I", data, 4)
    line, char = struct.unpack_from("<HH", data, 10)
    return {"line": line, "char": char, "wonggoji": bool(attr >> 22 & 1)}


def hwp5_text_dir(data: bytes) -> str:
    """The 글자 방향 of a ``secd`` control header (with its control id): bits 16-18 of its properties."""
    if len(data) < 8:
        return ""
    value = struct.unpack_from("<I", data, 4)[0] >> 16 & 7
    return text_direction_name(value) if value else ""


def hwp5_write_text_dir(roots, sec: dict) -> bool:
    value = text_direction(text_dir(sec))
    secd = hwp5_secd(roots)
    have = text_direction(hwp5_text_dir(secd.rec.data)) if secd is not None else 0
    if have == value:
        return False
    if secd is None or len(secd.rec.data) < 8:
        raise EditError("the section has no section definition")
    d = bytearray(secd.rec.data)
    (attr,) = struct.unpack_from("<I", d, 4)
    struct.pack_into("<I", d, 4, attr & ~(7 << 16) | value << 16)
    secd.rec.data = bytes(d)
    return True


def hwp5_secd(roots) -> object | None:
    """The section definition control node in the section's first paragraph."""
    first = roots[0] if roots else None
    if first is None:
        return None
    for c in first.children:
        if c.rec.tag == R.TAG_CTRL_HEADER and c.rec.data[:4] == _cid("secd"):
            return c
    return None


def hwp5_write_page(roots, page: dict) -> bool:
    secd = hwp5_secd(roots)
    node = secd.child(R.TAG_PAGE_DEF) if secd is not None else None
    if node is None or len(node.rec.data) < 40:
        raise EditError("the section has no page definition")
    if isinstance(page, dict) and same_page(hwp5_page(node.rec.data), page):
        return False
    new = check_page(page)
    data = node.rec.data
    (attr,) = struct.unpack_from("<I", data, 36)
    attr = (attr & ~0b111) | (1 if new["landscape"] else 0) | BINDINGS.index(new["binding"]) << 1
    node.rec.data = struct.pack("<9I", *(new[k] for k in PAGE_FIELDS)) + struct.pack("<I", attr) + data[40:]
    return True


def hwp5_write_grid(roots, grid: dict) -> bool:
    secd = hwp5_secd(roots)
    have = hwp5_grid(secd.rec.data) if secd is not None else dict(NO_GRID)
    if isinstance(grid, dict) and same_grid(have, grid):
        return False
    new = check_grid(grid)
    if secd is None or len(secd.rec.data) < 14:
        raise EditError("the section has no section definition")
    d = bytearray(secd.rec.data)
    (attr,) = struct.unpack_from("<I", d, 4)
    attr = (attr & ~(1 << 22)) | (1 << 22 if new["wonggoji"] else 0)
    struct.pack_into("<I", d, 4, attr)
    struct.pack_into("<HH", d, 10, new["line"], new["char"])
    secd.rec.data = bytes(d)
    return True


def _clone(node, level: int):
    from .hwp5_model import Node

    rec = R.Record(node.rec.tag, level, node.rec.data, node.rec.long_size)
    return Node(rec, [_clone(c, level + 1) for c in node.children])


def hwp5_build(ad, it: dict, level: int):
    """(the control's 8 WCHARs, its record tree at ``level``) of a new control of this module."""
    from .hwp5_model import Node

    check_item(it)
    kind = it["kind"]
    if kind == "newNum":
        cid = "nwno"
        number = it["number"]
        data = _cid(cid) + struct.pack("<IH", AUTO_NUMBER_TYPES.index(it["numType"]), number)
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, data))
        code = 21
    elif kind in ("pageHiding", "pageHide"):
        cid = "pghd"
        hide = _check_hide(it["hide"])
        bits = sum(bit for name, _, bit in HIDE_FIELDS if hide[name])
        node = Node(R.Record(R.TAG_CTRL_HEADER, level, _cid(cid) + struct.pack("<I", bits)))
        code = 21
    elif kind == "cold" and it.get("from") is None:
        from .columns import hwp5_build as build_cols

        return build_cols(ad, it, level)
    else:
        cid = kind
        src = ad.reg.get(resolve(ad, it["from"]))
        if not isinstance(src, Node) or src.rec.tag != R.TAG_CTRL_HEADER or src.rec.data[:4] != _cid(cid):
            raise EditError(f"{it['from']!r} is not a {'section' if kind == 'secd' else 'column'} definition")
        node = _clone(src, level)
        if kind == "secd":
            # no master pages (their paragraph lists would be shared), the start numbers restart
            keep = (R.TAG_PAGE_DEF, R.TAG_FOOTNOTE_SHAPE, R.TAG_PAGE_BORDER_FILL)
            node.children = [c for c in node.children if c.rec.tag in keep]
            d = bytearray(node.rec.data)
            if len(d) >= 28:
                d[20:28] = b"\x00" * 8
            node.rec.data = bytes(d)
        code = 2
    raw = _ctrl_chars(code, _cid(cid))
    key = ad.reg.key(node)
    ad.raw[key] = raw
    ad.created[str(it["tmp"])] = key
    return raw, node


def hwp5_set_section_count(file, count: int) -> None:
    """DOCUMENT_PROPERTIES: the number of sections."""
    rec = next((r for r in file.docinfo if r.tag == R.TAG_DOCUMENT_PROPERTIES), None)
    if rec is None or len(rec.data) < 2:
        raise EditError("this document has no document properties record")
    if struct.unpack_from("<H", rec.data)[0] != count:
        rec.data = struct.pack("<H", count) + rec.data[2:]
        file.mark_dirty("DocInfo")


def check_refs(model: dict, ad, is_secd, is_cold) -> None:
    """New ``secd`` / ``cold`` items must copy a control of the right kind that exists (or one made in this save);
    checked before anything is changed. ``is_secd`` / ``is_cold`` tell the adapter's objects apart."""
    made: dict[str, str] = {}
    for sec in model["sections"]:
        for p in sec["paragraphs"]:
            for it in p["items"]:
                if "t" not in it and "c" not in it and it.get("kind") in ("secd", "cold") and it.get("from") is not None:
                    made[str(it.get("tmp"))] = it["kind"]
    for sec in model["sections"]:
        for p in sec["paragraphs"]:
            for it in p["items"]:
                if "t" in it or "c" in it or it.get("kind") not in ("secd", "cold") or it.get("from") is None:
                    continue
                ref = it["from"]
                if ref in made:
                    ok = made[ref] == it["kind"]
                else:
                    obj = ad.reg.objects.get(ref)
                    ok = obj is not None and (is_secd(obj) if it["kind"] == "secd" else is_cold(obj))
                if not ok:
                    raise EditError(f"a new {it['kind']} cannot copy {ref!r}")
