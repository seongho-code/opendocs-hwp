"""메일 머지 (mail merge): the data, the merge fields of a template and the merged documents.

Merge field
-----------
A merge field is the ``MAILMERGE`` field pair of app/marks.py: ``fieldBegin {fieldType: "MAILMERGE", name}`` and
a ``fieldEnd``, with the placeholder text ``{{name}}`` between them (the editor shades it; the text is not used by
the merge, only ``name`` is). HWP 5.0 ``%mmg`` field control, HWPX ``hp:fieldBegin type="MAILMERGE"``.

[스펙] The public spec only lists the control id ``%mmg`` (FIELD_MAILMERGE, table 128) and names mail merge among
the field controls. [추정] Nobody here has a file that 한글 wrote with a merge field, so the parameters are a guess
modelled on the other fields: attribute 0, ``Prop`` 0, ``Command`` = the field name, the field name again in the
CTRL_DATA (HWP 5.0) or the ``name`` attribute (HWPX). 한글 itself may keep the field in another way (its own
merge data file name, field numbers); whether 한글 reads these fields back as merge fields is not verified. The
merged *documents* contain no merge fields (the fields are replaced by their values), so they open in 한글 as
ordinary documents.

Data
----
``read_source`` gives ``Source(fields, records, ...)`` from a CSV/TSV/text file (UTF-8 with or without BOM, UTF-16 with
BOM, otherwise CP949; the delimiter is a comma, tab or semicolon: by the extension, else the first line), from pasted
text, or from the first table of an HWP/HWPX file (its first row holds the names). The first row of a text file holds
the names. Short rows are padded and long rows cut (a warning each), a repeated name gets ``_2`` ... appended.

Merging
-------
Done on the server with the adapters, from the bytes the editor would save (the model of the editor is applied to a
scratch copy of the document, see ``Session.scratch_bytes``):

* ``merge_document``: one document with a copy of the template per record. A template with one section is copied
  paragraph by paragraph, every copy after the first starts with a page break and loses the section and column
  definition (they stay once, at the start). A template with several sections is copied section by section
  (HWPX: new section parts with their master pages; HWP 5.0: new ``BodyText/SectionN`` streams); a new section
  starts a new page by itself. The copies are made on the file structures (XML elements, record trees), so pictures,
  tables, shapes and all other controls are duplicated whole (a picture keeps pointing to the same BinData item);
  object ids (HWPX ``id`` of tables, pictures, shapes, fields; HWP 5.0 instance ids and field ids) are renumbered
  so that no two objects share one. Then the document is read again by the adapter, the merge fields are replaced
  by the values of their record (the text takes the character shape of the field's start) and the model is applied
  like a save, so what is written is what the editor would write.
* ``merge_one``: the template with the values of one record (a file per record).

Limits: header/footer, master page and other lists of a single-section template exist once, so their merge fields
take the first record; a field that starts and ends in different paragraphs is left as it is; bookmark names are
copied as they are (duplicates); connect lines that refer to other objects by id keep the old ids in the copies.
"""

from __future__ import annotations

import copy
import csv
import io
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..hwp5 import records as R
from ..hwp5.document import HwpFile
from ..hwp5.writer import _cid
from ..hwpx import namespaces as ns
from ..hwpx.editor import HwpxFile
from .common import EditError
from .hwp5_model import Hwp5Adapter, Node, flatten
from .hwpx_model import HwpxAdapter
from .objects import HWP5_LINK_AT, hwp5_apply_link
from . import sections as secs

HP = "{%s}" % ns.HP
OPF = "{%s}" % ns.OPF

MAX_SOURCE_BYTES = 20 * 1024 * 1024
MAX_RECORDS = 20000
MAX_FIELDS = 256
MAX_CELL = 20000
MAX_DOCUMENT_RECORDS = 1000  # copies in one document
MAX_FILE_RECORDS = 5000
TEXT_SUFFIXES = {".csv", ".tsv", ".txt"}


class MergeError(ValueError):
    """The data or the template cannot be merged (the server answers 400)."""


# -- data -------------------------------------------------------------------------------------


@dataclass
class Source:
    fields: list[str]
    records: list[list[str]]
    kind: str = "text"  # "csv" | "tsv" | "text" | "document"
    encoding: str = ""
    warnings: list[str] = field(default_factory=list)

    def json(self) -> dict:
        return {"fields": self.fields, "records": self.records, "kind": self.kind, "encoding": self.encoding,
                "warnings": self.warnings}


def decode_text(raw: bytes) -> tuple[str, str]:
    """(text, encoding name): UTF-8 (BOM or not), UTF-16 with BOM, else CP949."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8"), "utf-8-sig"
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError as exc:
            raise MergeError(f"the file is not valid UTF-16 text: {exc.reason}") from None
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp949"), "cp949"
    except UnicodeDecodeError:
        raise MergeError("cannot read the text: it is neither UTF-8 nor CP949") from None


def sniff_delimiter(text: str, suffix: str = "") -> str:
    if suffix == ".tsv":
        return "\t"
    if suffix == ".csv":
        return ","
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    counts = {d: first.count(d) for d in ("\t", ",", ";")}
    best = max(counts, key=lambda d: (counts[d], d == "\t"))
    return best if counts[best] else ","


def parse_table(text: str, delimiter: str) -> list[list[str]]:
    try:
        rows = [row for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=False)]
    except csv.Error as exc:
        raise MergeError(f"cannot read the table: {exc}") from None
    return [row for row in rows if any(c.strip() for c in row)]


def make_source(rows: list[list[str]], kind: str, encoding: str, warnings: list[str] | None = None) -> Source:
    warnings = list(warnings or [])
    if not rows:
        raise MergeError("the data has no rows: the first row has to hold the field names")
    names: list[str] = []
    seen: dict[str, int] = {}
    for n, head in enumerate(rows[0], 1):
        name = " ".join(head.replace("﻿", "").split()) or f"열{n}"
        name = re.sub(r"[{}]", "", name) or f"열{n}"
        name = name[:100]
        if name in seen:
            seen[name] += 1
            new = f"{name}_{seen[name]}"
            warnings.append(f"필드 이름 '{name}'이(가) 겹쳐 '{new}'(으)로 바꿨습니다.")
            name = new
        seen.setdefault(name, 1)
        names.append(name)
    if len(names) > MAX_FIELDS:
        raise MergeError(f"too many fields ({len(names)}; at most {MAX_FIELDS})")
    body = rows[1:]
    if len(body) > MAX_RECORDS:
        raise MergeError(f"too many records ({len(body)}; at most {MAX_RECORDS})")
    short = long = 0
    records = []
    for row in body:
        if len(row) < len(names):
            short += 1
            row = row + [""] * (len(names) - len(row))
        elif len(row) > len(names):
            long += 1
            row = row[: len(names)]
        records.append([c[:MAX_CELL] for c in row])
    if short:
        warnings.append(f"칸이 모자란 줄 {short}개는 빈 값으로 채웠습니다.")
    if long:
        warnings.append(f"칸이 넘치는 줄 {long}개는 넘는 칸을 버렸습니다.")
    if not records:
        warnings.append("자료에 이름 줄만 있고 레코드가 없습니다.")
    return Source(names, records, kind, encoding, warnings)


def read_text_source(raw: bytes, name: str = "") -> Source:
    if len(raw) > MAX_SOURCE_BYTES:
        raise MergeError("the data file is too large")
    text, enc = decode_text(raw)
    suffix = Path(name).suffix.lower()
    delimiter = sniff_delimiter(text, suffix)
    kind = "tsv" if delimiter == "\t" else "csv"
    return make_source(parse_table(text, delimiter), kind, enc)


def table_rows(model: dict) -> list[list[str]] | None:
    """The first table of a document (a grid of cell texts), or None."""
    found: list[dict] = []

    def visit(paragraphs: list[dict]) -> None:
        for p in paragraphs:
            for it in p["items"]:
                if found:
                    return
                if "t" in it:
                    continue
                if it.get("kind") == "table":
                    found.append(it)
                    return
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    for sec in model["sections"]:
        visit(sec["paragraphs"])
        if found:
            break
    if not found:
        return None
    table = found[0]
    grid = [[""] * max(table.get("cols", 0), 1) for _ in range(max(table.get("rows", 0), 1))]
    for cell in table.get("lists", ()):
        r, c = cell.get("row", 0), cell.get("col", 0)
        if 0 <= r < len(grid) and 0 <= c < len(grid[0]):
            grid[r][c] = "\n".join("".join(it.get("t", "") for it in p["items"] if "t" in it)
                                   for p in cell["paragraphs"]).strip()
    return grid


def read_document_source(raw: bytes, load) -> Source:
    try:
        model = load(raw).export()
    except Exception as exc:  # noqa: BLE001 - whatever a damaged file does is "cannot read"
        raise MergeError(f"cannot read the document: {exc}") from None
    rows = table_rows(model)
    if rows is None:
        raise MergeError("the document has no table: put the field names in the first row of a table")
    return make_source(rows, "document", "")


def read_source(*, path: str | None = None, text: str | None = None, load=None) -> Source:
    """The data: a file (CSV/TSV/text or an HWP/HWPX document with a table) or pasted text."""
    if text is not None:
        if not isinstance(text, str) or not text.strip():
            raise MergeError("the pasted text is empty")
        if len(text) > MAX_SOURCE_BYTES:
            raise MergeError("the pasted text is too large")
        return make_source(parse_table(text, sniff_delimiter(text)), "text", "")
    if not isinstance(path, str) or not path or "\x00" in path:
        raise MergeError("choose the data file")
    target = Path(path).expanduser()
    if not target.is_file():
        raise MergeError(f"no such file: {target}")
    try:
        if target.stat().st_size > MAX_SOURCE_BYTES * 3:
            raise MergeError("the data file is too large")
        raw = target.read_bytes()
    except OSError as exc:
        raise MergeError(f"cannot read {target.name}: {exc.strerror or exc}") from None
    if raw[:4] == b"PK\x03\x04" or raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        if load is None:
            raise MergeError("documents are not accepted here")
        return read_document_source(raw, load)
    return read_text_source(raw, target.name)


# -- merge fields in a model ---------------------------------------------------------------------


def _is_merge(it: dict) -> bool:
    return "t" not in it and it.get("kind") == "fieldBegin" and it.get("fieldType") == "MAILMERGE"


def _spans(items: list[dict]) -> list[tuple[int, int]]:
    """(begin index, end index) of every field pair of a paragraph."""
    out, stack = [], []
    for i, it in enumerate(items):
        if "t" in it:
            continue
        if it.get("kind") == "fieldBegin":
            stack.append(i)
        elif it.get("kind") == "fieldEnd" and stack:
            out.append((stack.pop(), i))
    return out


def _walk(node, fn) -> None:
    """Call ``fn(paragraphs)`` for every paragraph list below ``node`` (sections, cells, headers, master pages ...)."""
    if isinstance(node, dict):
        paragraphs = node.get("paragraphs")
        if isinstance(paragraphs, list) and paragraphs and isinstance(paragraphs[0], dict) and "items" in paragraphs[0]:
            fn(paragraphs)
        for key, value in node.items():
            if key != "lines":
                _walk(value, fn)
    elif isinstance(node, list):
        for value in node:
            _walk(value, fn)


def field_names(model: dict) -> list[str]:
    """The merge field names of the template, in document order, each once."""
    names: list[str] = []

    def visit(paragraphs: list[dict]) -> None:
        for p in paragraphs:
            for it in p["items"]:
                if _is_merge(it) and it.get("name") and it["name"] not in names:
                    names.append(it["name"])

    for sec in model["sections"]:
        _walk(sec, visit)
    return names


def clean_value(value: str) -> str:
    value = value.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in value if c in "\n\t" or ord(c) >= 32 and ord(c) != 127)


def fill_paragraphs(paragraphs: list[dict], values: dict[str, str], missing: set[str]) -> None:
    """Replace the content of every merge field of the paragraphs by its value and drop the field marks."""
    for p in paragraphs:
        items = p["items"]
        if not any(_is_merge(it) for it in items if "t" not in it):
            continue
        spans = [(b, e) for b, e in _spans(items) if _is_merge(items[b])]
        drop: set[int] = set()
        edits: list[tuple[int, int, list[dict]]] = []
        for b, e in spans:
            name = items[b].get("name") or ""
            if name in values:
                value = clean_value(values[name])
            else:
                value = ""
                missing.add(name)
            edits.append((b, e, [{"t": value, "cs": items[b]["cs"]}] if value else []))
        for b, e, new in sorted(edits, key=lambda x: -x[0]):
            # nested fields inside a merge field go with its old content; a nested merge field was handled above
            items[b: e + 1] = new
        p["items"] = _merge_text(items)


def _merge_text(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    for it in items:
        if out and "t" in it and "t" in out[-1] and out[-1]["cs"] == it["cs"]:
            out[-1] = {**out[-1], "t": out[-1]["t"] + it["t"]}
        else:
            out.append(it)
    return out


def fill_model(model: dict, values: dict[str, str], missing: set[str], *, sections: slice | None = None) -> None:
    for sec in model["sections"][sections or slice(None)]:
        fill_tree(sec, values, missing)


def fill_tree(node, values: dict[str, str], missing: set[str]) -> None:
    _walk(node, lambda ps: fill_paragraphs(ps, values, missing))


# -- copying the template on the file structures --------------------------------------------------


def _numeric(value: str | None) -> int | None:
    return int(value) if value is not None and value.isdigit() else None


HWPX_OBJECTS = {"tbl", "pic", "rect", "ellipse", "line", "arc", "polygon", "curve", "connectLine", "textart", "ole",
                "container", "equation", "chart", "video", "compose", "dutmal", "btn", "checkBtn", "radioBtn",
                "comboBox", "listBox", "edit", "scrollBar", "fieldBegin"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _hwpx_top(root: ET.Element) -> int:
    top = 1_000_000_000
    for el in root.iter():
        if _local(el.tag) in HWPX_OBJECTS:
            for attr in ("id", "instid"):
                n = _numeric(el.get(attr))
                if n is not None:
                    top = max(top, n)
    return top


def _hwpx_links(el: ET.Element) -> list[ET.Element]:
    """The hp:subList of the linked text boxes (글상자 연결) under ``el``."""
    return [s for s in el.iterfind(f".//{HP}drawText/{HP}subList")
            if any((_numeric(s.get(k)) or 0) > 0 for k in ("linkListIDRef", "linkListNextIDRef"))]


def _hwpx_shift_links(el: ET.Element, offset: int) -> None:
    """Move the link numbers of a copy past those already used, so that the copies stay chains of their own."""
    for s in _hwpx_links(el):
        for k in ("id", "linkListIDRef", "linkListNextIDRef"):
            n = _numeric(s.get(k)) or 0
            if n > 0:
                s.set(k, str(n + offset))


def _hwpx_renumber(el: ET.Element, counter: list[int]) -> None:
    """New ids for the objects and fields of a copied element (``id`` and ``instid``; a field end follows its begin)."""
    ids: dict[str, str] = {}
    insts: dict[str, str] = {}
    for sub in el.iter():
        if _local(sub.tag) not in HWPX_OBJECTS:
            continue
        if _numeric(sub.get("id")) is not None:
            counter[0] += 1
            old = sub.get("id")
            ids[old] = str(counter[0])
            sub.set("id", str(counter[0]))
            if _local(sub.tag) == "fieldBegin" and sub.get("fieldid") == old:  # fields made here: fieldid = id
                sub.set("fieldid", str(counter[0]))
        if _numeric(sub.get("instid")) is not None:
            if sub.get("instid") not in insts:
                counter[0] += 1
                insts[sub.get("instid")] = str(counter[0])
            sub.set("instid", insts[sub.get("instid")])
    for sub in el.iter():
        if _local(sub.tag) == "fieldEnd" and sub.get("beginIDRef") in ids:
            sub.set("beginIDRef", ids[sub.get("beginIDRef")])
            if sub.get("fieldid") is not None and sub.get("fieldid") in ids:
                sub.set("fieldid", ids[sub.get("fieldid")])


def _copy_master_pages(ad: HwpxAdapter, root: ET.Element) -> None:
    """Give a copied section parts of its own for its master pages (the copy points at the same parts otherwise)."""
    from .masterpage import _next_master

    sec_pr = secs.hwpx_sec_pr(root)
    if sec_pr is None:
        return
    pkg = ad.file.package
    items = {m.id: m for m in pkg.manifest()}
    for ref in sec_pr.findall(HP + "masterPage"):
        item = items.get(ref.get("idRef", ""))
        if item is None or item.href not in pkg:
            sec_pr.remove(ref)
            continue
        new_id, href = _next_master(ad)
        data = pkg.read(item.href)
        data = re.sub(rb'(<[\w:]*masterPage\b[^>]*?\bid=")[^"]*(")', lambda m: m.group(1) + new_id.encode() + m.group(2),
                      data, count=1)
        pkg.write(href, data)
        pkg.add_manifest_item(new_id, href, "application/xml", embedded=False)
        hpf = pkg.xml("Contents/content.hpf").root
        spine = hpf.find(OPF + "spine")
        if spine is not None:
            at = 0
            for i, r in enumerate(list(spine)):
                if r.get("idref") == "header" or str(r.get("idref", "")).startswith("masterpage"):
                    at = i + 1
            spine.insert(at, ET.Element(OPF + "itemref", {"idref": new_id, "linear": "yes"}))
        ref.set("idRef", new_id)
        pkg.mark_dirty(href)


def _hwpx_link_top(roots: list[ET.Element]) -> int:
    return max((_numeric(s.get(k)) or 0 for root in roots for s in _hwpx_links(root)
                for k in ("linkListIDRef", "linkListNextIDRef")), default=0)


def copy_hwpx(data: bytes, count: int) -> tuple[bytes, int, int]:
    """The template with ``count`` copies of its content (see the module docstring): (bytes, sections per copy,
    top-level paragraphs per copy). ``count`` >= 1."""
    ad = HwpxAdapter(HwpxFile.open(data))
    sections = ad.file.sections
    pkg = ad.file.package
    counter = [_hwpx_top(sections[0].root)]
    for s in sections[1:]:
        counter[0] = max(counter[0], _hwpx_top(s.root))
    per_sections = len(sections)
    top = _hwpx_link_top([s.root for s in sections])
    if per_sections == 1:
        root = sections[0].root
        originals = [p for p in root if p.tag == HP + "p"]
        for k in range(1, count):
            for p in originals:
                clone = copy.deepcopy(p)
                _hwpx_renumber(clone, counter)
                _hwpx_shift_links(clone, k * top)
                root.append(clone)
        pkg.mark_dirty(sections[0].name)
        ad.file._sections_changed = True
        return ad.file.to_bytes(), 1, len(originals)
    last = sections[-1].name
    originals = [(s.name, list(s.root)) for s in sections]
    for k in range(1, count):
        for name, children in originals:
            new = secs.hwpx_new_section(ad, name, last)
            last = new
            new_root = pkg.xml(new).root
            for child in children:
                clone = copy.deepcopy(child)
                _hwpx_renumber(clone, counter)
                _hwpx_shift_links(clone, k * top)
                new_root.append(clone)
            _copy_master_pages(ad, new_root)
            pkg.mark_dirty(new)
    ad.file._sections_changed = True
    return ad.file.to_bytes(), per_sections, 0


HWP5_OBJECT_IDS = {b"gso ", b"tbl ", b"eqed"}


def _hwp5_top(trees: list[list[Node]]) -> int:
    top = 1_000_000_000

    def visit(n: Node) -> None:
        nonlocal top
        d = n.rec.data
        if n.rec.tag == R.TAG_CTRL_HEADER and len(d) >= 4:
            cid = d[:4][::-1]
            if cid in HWP5_OBJECT_IDS and len(d) >= 40:
                top = max(top, struct.unpack_from("<I", d, 36)[0])
            elif cid[:1] == b"%" and len(d) >= 15:
                (length,) = struct.unpack_from("<H", d, 9)
                if len(d) >= 11 + 2 * length + 4:
                    top = max(top, struct.unpack_from("<I", d, 11 + 2 * length)[0])
        for c in n.children:
            visit(c)

    for roots in trees:
        for n in roots:
            visit(n)
    return top


def _hwp5_renumber(node: Node, counter: list[int]) -> None:
    d = node.rec.data
    if node.rec.tag == R.TAG_CTRL_HEADER and len(d) >= 4:
        cid = d[:4][::-1]
        if cid in HWP5_OBJECT_IDS and len(d) >= 40:
            counter[0] += 1
            node.rec.data = d[:36] + struct.pack("<I", counter[0] & 0xFFFFFFFF) + d[40:]
        elif cid[:1] == b"%" and len(d) >= 15:
            (length,) = struct.unpack_from("<H", d, 9)
            at = 11 + 2 * length
            if len(d) >= at + 4:
                counter[0] += 1
                node.rec.data = d[:at] + struct.pack("<I", counter[0] & 0xFFFFFFFF) + d[at + 4:]
    for c in node.children:
        _hwp5_renumber(c, counter)


def _hwp5_links(node: Node) -> list[Node]:
    """The LIST_HEADER nodes of the linked text boxes under ``node``."""
    out = []
    if node.rec.tag == R.TAG_SHAPE_COMPONENT:
        out = [c for c in node.children if c.rec.tag == R.TAG_LIST_HEADER
               and len(c.rec.data) >= HWP5_LINK_AT + 8 and any(c.rec.data[HWP5_LINK_AT:HWP5_LINK_AT + 8])]
    for c in node.children:
        out += _hwp5_links(c)
    return out


def _hwp5_shift_links(node: Node, offset: int) -> None:
    for lh in _hwp5_links(node):
        link = struct.unpack_from("<II", lh.rec.data, HWP5_LINK_AT)
        lh.rec.data = hwp5_apply_link(lh.rec.data, tuple((n + offset) & 0xFFFFFFFF if n else 0 for n in link))


def _clear_last(node: Node) -> None:
    (n,) = struct.unpack_from("<I", node.rec.data)
    if n & 0x80000000:
        node.rec.data = struct.pack("<I", n & 0x7FFFFFFF) + node.rec.data[4:]


def copy_hwp5(data: bytes, count: int) -> tuple[bytes, int, int]:
    """Like ``copy_hwpx`` for an HWP 5.0 document."""
    ad = Hwp5Adapter(HwpFile.open(data))
    if ad.memo_list:  # 한글's memos keep their paragraphs at the end of the last section: copies would share them
        raise MergeError("a template with memos (메모) cannot be copied for a merge: delete the memos first")
    trees = ad.trees
    counter = [_hwp5_top(trees)]
    per_sections = len(trees)
    top = max((n for roots in trees for root in roots for lh in _hwp5_links(root)
               for n in struct.unpack_from("<II", lh.rec.data, HWP5_LINK_AT)), default=0)
    if per_sections == 1:
        originals = list(trees[0])
        roots = list(originals)
        for k in range(1, count):
            for n in originals:
                clone = copy.deepcopy(n)
                _hwp5_renumber(clone, counter)
                _hwp5_shift_links(clone, k * top)
                roots.append(clone)
        paragraphs_per_copy = sum(1 for n in originals if n.rec.tag == R.TAG_PARA_HEADER)
        new_trees = [roots]
        # the last paragraph of the section is flagged: only the very last one stays flagged
        for n in roots[:-1]:
            if n.rec.tag == R.TAG_PARA_HEADER:
                _clear_last(n)
    else:
        originals_all = [list(t) for t in trees]
        new_trees = [list(t) for t in trees]
        for k in range(1, count):
            for tree in originals_all:
                copies = [_renumbered(n, counter) for n in tree]
                for n in copies:
                    _hwp5_shift_links(n, k * top)
                new_trees.append(copies)
        paragraphs_per_copy = 0
    names = [f"BodyText/Section{i}" for i in range(len(new_trees))]
    for name, roots in zip(names, new_trees):
        ad.file._records[name] = flatten(roots)
        ad.file.mark_dirty(name)
    ad.file._text_changed = True
    if len(new_trees) != len(trees):
        secs.hwp5_set_section_count(ad.file, len(new_trees))
    return ad.file.to_bytes(), per_sections, paragraphs_per_copy


def _renumbered(node: Node, counter: list[int]) -> Node:
    clone = copy.deepcopy(node)
    _hwp5_renumber(clone, counter)
    return clone


# -- merging --------------------------------------------------------------------------------------


def _format_of(data: bytes) -> str:
    return "hwpx" if data[:4] == b"PK\x03\x04" else "hwp"


def _adapter(load, data: bytes):
    try:
        return load(data)
    except Exception as exc:  # noqa: BLE001
        raise MergeError(f"cannot read the template: {exc}") from None


def record_values(fields: list[str], row: list[str]) -> dict[str, str]:
    return {name: (row[i] if i < len(row) else "") for i, name in enumerate(fields)}


def merge_one(template: bytes, load, fields: list[str], row: list[str], missing: set[str]) -> bytes:
    """The template with the values of one record."""
    ad = _adapter(load, template)
    model = ad.export()
    fill_model(model, record_values(fields, row), missing)
    try:
        ad.apply(model)
        return ad.to_bytes()
    except (EditError, KeyError, TypeError, ValueError) as exc:
        raise MergeError(f"cannot merge: {exc}") from None


def merge_document(template: bytes, load, fields: list[str], rows: list[list[str]], missing: set[str]) -> bytes:
    """One document: the template once per record."""
    if not rows:
        raise MergeError("there are no records to merge")
    if len(rows) > MAX_DOCUMENT_RECORDS:
        raise MergeError(f"too many records for one document ({len(rows)}; at most {MAX_DOCUMENT_RECORDS}): "
                         "merge to files or choose a range")
    if len(rows) == 1:
        return merge_one(template, load, fields, rows[0], missing)
    try:
        if _format_of(template) == "hwpx":
            data, per_sections, per_paragraphs = copy_hwpx(template, len(rows))
        else:
            data, per_sections, per_paragraphs = copy_hwp5(template, len(rows))
    except MergeError:
        raise
    except Exception as exc:  # noqa: BLE001 - a template the copy cannot handle
        raise MergeError(f"cannot copy the template: {exc}") from None
    ad = _adapter(load, data)
    model = ad.export()
    count = len(rows)
    if per_sections == 1:
        sec = model["sections"][0]
        paragraphs = sec["paragraphs"]
        if per_paragraphs <= 0 or len(paragraphs) != per_paragraphs * count:
            raise MergeError("the copies of the template do not have the expected shape")
        for k, row in enumerate(rows):
            part = paragraphs[k * per_paragraphs:(k + 1) * per_paragraphs]
            if k:
                first = part[0]
                first["items"] = [it for it in first["items"] if "t" in it or it.get("kind") not in ("secd", "cold")]
                first["pageBreak"] = True
            fill_tree({"paragraphs": part}, record_values(fields, row), missing)
        # the lists of the section itself (master pages ...) exist once: the first record owns them
        fill_tree({k2: v for k2, v in sec.items() if k2 != "paragraphs"}, record_values(fields, rows[0]), missing)
    else:
        if len(model["sections"]) != per_sections * count:
            raise MergeError("the copies of the template do not have the expected shape")
        for k, row in enumerate(rows):
            fill_model(model, record_values(fields, row), missing, sections=slice(k * per_sections, (k + 1) * per_sections))
    try:
        ad.apply(model)
        return ad.to_bytes()
    except (EditError, KeyError, TypeError, ValueError) as exc:
        raise MergeError(f"cannot merge: {exc}") from None


_BAD_NAME = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


def file_name(value: str, index: int, used: set[str]) -> str:
    """A file name (without extension) from a data value: no path or reserved characters, unique within ``used``."""
    name = _BAD_NAME.sub("_", " ".join(value.split())).strip(" .")[:80]
    if not name:
        name = f"레코드{index + 1}"
    base, n = name, 1
    while name.lower() in used:
        n += 1
        name = f"{base}_{n}"
    used.add(name.lower())
    return name
