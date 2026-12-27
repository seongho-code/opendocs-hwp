"""Structural validator for HWPX packages.

This checks the rules that a writer can get wrong without any XML error:
ZIP layout, manifest/spine consistency, ``itemCnt``/``fontCnt`` counters,
unique ids, and that every ``...IDRef`` in header and body points at an
existing entry. It does not check rendering; a file that passes can still be
rejected by 한글, so treat this as a fast gate in front of a real 한글 check.

It is meant to run on our own output *and* on files saved by 한글 (which
should pass), so that the validator itself stays honest.
"""

from __future__ import annotations

import io
import os
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import BinaryIO, Iterable, Union

from . import namespaces as ns
from .package import MIMETYPE

Source = Union[str, "os.PathLike[str]", bytes, BinaryIO]

HH = "{%s}" % ns.HH
HP = "{%s}" % ns.HP
HS = "{%s}" % ns.HS
OPF = "{%s}" % ns.OPF
OCF = "{%s}" % ns.OCF

_REQUIRED_ENTRIES = ("version.xml", "META-INF/container.xml", "Contents/content.hpf", "Contents/header.xml")
_LANG_ATTRS = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
_LANGS = ("HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER")


@dataclass(frozen=True)
class Issue:
    part: str
    message: str
    severity: str = "error"  # error | warning

    def __str__(self) -> str:
        return f"[{self.severity}] {self.part}: {self.message}"


class _Report:
    def __init__(self) -> None:
        self.issues: list[Issue] = []
        self.parsed: dict[str, ET.Element | None] = {}

    def error(self, part: str, message: str) -> None:
        self.issues.append(Issue(part, message, "error"))

    def warning(self, part: str, message: str) -> None:
        self.issues.append(Issue(part, message, "warning"))


def _open_zip(source: Source) -> zipfile.ZipFile:
    if isinstance(source, (bytes, bytearray)):
        return zipfile.ZipFile(io.BytesIO(source))
    return zipfile.ZipFile(source)  # path or binary file object


def _parse(zf: zipfile.ZipFile, name: str, report: _Report) -> ET.Element | None:
    parsed = report.parsed  # a part is read once, however many checks look at it (a section is checked twice)
    if name in parsed:
        return parsed[name]
    parsed[name] = None
    try:
        data = zf.read(name)
    except KeyError:
        report.error(name, "missing")
        return None
    try:
        parsed[name] = ET.fromstring(data)
    except ET.ParseError as exc:
        report.error(name, f"not well-formed XML: {exc}")
    return parsed[name]


_LOCAL: dict[str, str] = {}


def _local(tag: str) -> str:
    hit = _LOCAL.get(tag)
    if hit is None:
        hit = _LOCAL[tag] = tag.rsplit("}", 1)[-1]
    return hit


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _check_root_namespaces(zf: zipfile.ZipFile, name: str, report: _Report) -> None:
    head = zf.read(name)[:4096].decode("utf-8", "replace")
    start = head.find("<", head.find("?>") + 2 if "?>" in head else 0)
    end = head.find(">", start)
    root_tag = head[start:end]
    missing = [p for p, _ in ns.ROOT_PREFIXES if f'xmlns:{p}="' not in root_tag]
    if missing:
        report.warning(name, f"root does not declare namespace prefixes Hancom always writes: {', '.join(missing)}")


def _ids(items: Iterable[ET.Element], part: str, kind: str, report: _Report) -> set[int]:
    seen: set[int] = set()
    for el in items:
        value = _int(el.get("id"))
        if value is None:
            report.error(part, f"{kind} without a numeric id")
            continue
        if value in seen:
            report.error(part, f"duplicate {kind} id {value}")
        seen.add(value)
    return seen


class _HeaderIndex:
    def __init__(self) -> None:
        self.char_pr: set[int] = set()
        self.para_pr: set[int] = set()
        self.border_fill: set[int] = set()
        self.tab_pr: set[int] = set()
        self.numbering: set[int] = set()
        self.bullet: set[int] = set()
        self.style: set[int] = set()
        self.font_count: dict[str, int] = {}


def _check_header(root: ET.Element, section_count: int, report: _Report) -> _HeaderIndex:
    part = "Contents/header.xml"
    index = _HeaderIndex()
    if root.tag != HH + "head":
        report.error(part, f"root element is {root.tag}, expected hh:head")
        return index
    sec_cnt = _int(root.get("secCnt"))
    if sec_cnt != section_count:
        report.error(part, f"secCnt={root.get('secCnt')} but the package has {section_count} section(s)")

    ref_list = root.find(HH + "refList")
    if ref_list is None:
        report.error(part, "missing hh:refList")
        return index

    for container in ref_list:
        declared = _int(container.get("itemCnt"))
        actual = len(list(container))
        if declared != actual:
            report.error(part, f"{_local(container.tag)} itemCnt={container.get('itemCnt')} but has {actual} item(s)")

    fontfaces = ref_list.find(HH + "fontfaces")
    if fontfaces is None:
        report.error(part, "missing hh:fontfaces")
    else:
        for face in fontfaces.findall(HH + "fontface"):
            lang = face.get("lang", "?")
            fonts = face.findall(HH + "font")
            if _int(face.get("fontCnt")) != len(fonts):
                report.error(part, f"fontface {lang} fontCnt={face.get('fontCnt')} but has {len(fonts)} font(s)")
            index.font_count[lang] = len(fonts)
        for lang in _LANGS:
            if lang not in index.font_count:
                report.error(part, f"missing fontface for {lang}")

    index.border_fill = _ids(ref_list.iter(HH + "borderFill"), part, "borderFill", report)
    index.char_pr = _ids(ref_list.iter(HH + "charPr"), part, "charPr", report)
    index.tab_pr = _ids(ref_list.iter(HH + "tabPr"), part, "tabPr", report)
    index.numbering = _ids(ref_list.iter(HH + "numbering"), part, "numbering", report)
    index.bullet = _ids(ref_list.iter(HH + "bullet"), part, "bullet", report)
    index.para_pr = _ids(ref_list.iter(HH + "paraPr"), part, "paraPr", report)
    index.style = _ids(ref_list.iter(HH + "style"), part, "style", report)

    for el in ref_list.iter(HH + "charPr"):
        cid = el.get("id")
        ref = _int(el.get("borderFillIDRef"))
        if ref is not None and ref not in index.border_fill:
            report.error(part, f"charPr {cid} borderFillIDRef={ref} does not exist")
        font_ref = el.find(HH + "fontRef")
        if font_ref is None:
            report.error(part, f"charPr {cid} has no fontRef")
            continue
        for lang, attr in zip(_LANGS, _LANG_ATTRS):
            value = _int(font_ref.get(attr))
            count = index.font_count.get(lang, 0)
            if value is None or not 0 <= value < count:
                report.error(part, f"charPr {cid} fontRef {attr}={font_ref.get(attr)} outside 0..{count - 1}")

    for el in ref_list.iter(HH + "paraPr"):
        pid = el.get("id")
        tab = _int(el.get("tabPrIDRef"))
        if tab is not None and tab not in index.tab_pr:
            report.error(part, f"paraPr {pid} tabPrIDRef={tab} does not exist")
        for border in el.iter(HH + "border"):
            ref = _int(border.get("borderFillIDRef"))
            if ref is not None and ref not in index.border_fill:
                report.error(part, f"paraPr {pid} borderFillIDRef={ref} does not exist")
        for heading in el.iter(HH + "heading"):
            kind = heading.get("type")
            ref = _int(heading.get("idRef"))
            if kind == "NUMBER" and ref not in index.numbering:
                # [관찰: hwpxlib error_20230809_test] 한글 saves a shape of type NUMBER with idRef="0": numberings
                # count from 1, so it names none. 한글 opens it; we only say so.
                say = report.warning if ref == 0 else report.error
                say(part, f"paraPr {pid} heading numbering idRef={ref} does not exist")
            if kind == "BULLET" and ref not in index.bullet:
                report.error(part, f"paraPr {pid} heading bullet idRef={ref} does not exist")

    for el in ref_list.iter(HH + "style"):
        sid = el.get("id")
        for attr, pool, kind in (
            ("paraPrIDRef", index.para_pr, "paraPr"),
            ("charPrIDRef", index.char_pr, "charPr"),
            ("nextStyleIDRef", index.style, "style"),
        ):
            if attr == "paraPrIDRef" and el.get("type") == "CHAR":
                # Character styles have no paragraph shape; 한글 2018 leaves
                # an uninitialized number here, so the value means nothing.
                continue
            ref = _int(el.get(attr))
            if ref is not None and ref not in pool:
                report.error(part, f"style {sid} {attr}={ref} does not exist ({kind})")
    return index


def _check_section(
    name: str, root: ET.Element, index: _HeaderIndex, report: _Report, manifest_ids: set[str] = frozenset()
) -> None:
    if root.tag != HS + "sec":
        report.error(name, f"root element is {root.tag}, expected hs:sec")
        return
    paragraphs = root.findall(HP + "p")
    if not paragraphs:
        report.error(name, "section has no paragraphs")
        return
    first_run = paragraphs[0].find(HP + "run")
    if first_run is None or first_run.find(HP + "secPr") is None:
        report.error(name, "first paragraph does not start with a run containing hp:secPr")

    _check_refs(name, root, index, report, manifest_ids)


_MASTER_TYPES = ("BOTH", "EVEN", "ODD", "LAST_PAGE", "OPTIONAL_PAGE")


def _check_master(name: str, root: ET.Element, index: _HeaderIndex, report: _Report, manifest_ids: set[str]) -> None:
    """A master page part: ``masterPage`` with a type and one ``hp:subList`` of paragraphs [OWPML]."""
    if root.tag not in ns.MASTER_PAGE_TAGS:
        report.error(name, f"root element is {root.tag}, expected hm:masterPage")
        return
    if root.get("type") not in _MASTER_TYPES:
        report.error(name, f"master page type {root.get('type')!r} is unknown")
    subs = root.findall(HP + "subList")
    if len(subs) != 1:
        report.error(name, f"master page has {len(subs)} hp:subList, expected 1")
        return
    if not subs[0].findall(HP + "p"):
        report.error(name, "master page has no paragraphs")
    _check_refs(name, root, index, report, manifest_ids)


def _check_refs(name: str, root: ET.Element, index: _HeaderIndex, report: _Report, manifest_ids: set[str]) -> None:
    for el in root.iter():
        tag = _local(el.tag)
        if tag == "p":
            for attr, pool in (("paraPrIDRef", index.para_pr), ("styleIDRef", index.style)):
                ref = _int(el.get(attr))
                if ref is None or ref not in pool:
                    report.error(name, f"hp:p {attr}={el.get(attr)} does not exist")
            if el.find(HP + "run") is None:
                report.warning(name, "hp:p without any hp:run")
        if "charPrIDRef" in el.attrib:
            ref = _int(el.get("charPrIDRef"))
            if ref is None or ref not in index.char_pr:
                report.error(name, f"{tag} charPrIDRef={el.get('charPrIDRef')} does not exist")
        if "borderFillIDRef" in el.attrib:
            ref = _int(el.get("borderFillIDRef"))
            if ref is None or ref not in index.border_fill:
                report.error(name, f"{tag} borderFillIDRef={el.get('borderFillIDRef')} does not exist")
        if tag == "img" and el.get("binaryItemIDRef") not in manifest_ids:
            report.error(name, f"hc:img binaryItemIDRef={el.get('binaryItemIDRef')} is not in the manifest")
        if tag == "video":
            _check_video(name, el, report, manifest_ids)
        if tag == "tbl":
            _check_table(name, el, report)
        if tag == "secPr":
            ref = _int(el.get("outlineShapeIDRef"))
            if ref and ref not in index.numbering:
                report.error(name, f"secPr outlineShapeIDRef={ref} does not exist")


def _check_video(name: str, el: ET.Element, report: _Report, manifest_ids: set[str]) -> None:
    """hp:video: a local video names a manifest item (fileIDRef), a web video has a tag; the poster (imageIDRef) must
    be in the manifest when given [OWPML attribute names: 추정]."""
    kind = (el.get("videotype") or el.get("videoType") or "").lower()
    if kind not in ("local", "web"):
        report.error(name, f"hp:video videotype={el.get('videotype')!r} is neither Local nor Web")
    elif kind == "local" and el.get("fileIDRef") not in manifest_ids:
        report.error(name, f"hp:video fileIDRef={el.get('fileIDRef')} is not in the manifest")
    elif kind == "web" and not (el.get("tag") or "").strip():
        report.error(name, "hp:video of type Web has no tag")
    image = el.get("imageIDRef")
    if image and image not in manifest_ids:
        report.error(name, f"hp:video imageIDRef={image} is not in the manifest")


def _check_table(name: str, tbl: ET.Element, report: _Report) -> None:
    """Every grid position must be covered by exactly one cell."""
    rows, cols = _int(tbl.get("rowCnt")), _int(tbl.get("colCnt"))
    if not rows or not cols:
        report.error(name, f"hp:tbl with rowCnt={tbl.get('rowCnt')} colCnt={tbl.get('colCnt')}")
        return
    trs = tbl.findall(HP + "tr")
    if len(trs) != rows:
        report.error(name, f"hp:tbl rowCnt={rows} but has {len(trs)} hp:tr")
    seen: dict[tuple[int, int], int] = {}
    for tc in (c for tr in trs for c in tr.findall(HP + "tc")):  # direct cells only, not nested tables
        addr, span = tc.find(HP + "cellAddr"), tc.find(HP + "cellSpan")
        if addr is None or span is None:
            report.error(name, "hp:tc without cellAddr/cellSpan")
            continue
        r0, c0 = _int(addr.get("rowAddr")) or 0, _int(addr.get("colAddr")) or 0
        rs, cs = _int(span.get("rowSpan")) or 1, _int(span.get("colSpan")) or 1
        for r in range(r0, r0 + rs):
            for c in range(c0, c0 + cs):
                seen[(r, c)] = seen.get((r, c), 0) + 1
    holes = [(r, c) for r in range(rows) for c in range(cols) if seen.get((r, c), 0) == 0]
    overlaps = [k for k, v in seen.items() if v > 1]
    outside = [k for k in seen if not (k[0] < rows and k[1] < cols)]
    if holes:
        report.error(name, f"hp:tbl grid positions without a cell: {holes[:5]}")
    if overlaps:
        report.error(name, f"hp:tbl grid positions covered twice: {overlaps[:5]}")
    if outside:
        report.error(name, f"hp:tbl cells outside rowCnt x colCnt: {outside[:5]}")


def validate_hwpx(source: Source) -> list[Issue]:
    """Return all problems found in an HWPX package (empty list = clean)."""
    report = _Report()
    try:
        zf = _open_zip(source)
    except zipfile.BadZipFile as exc:
        return [Issue("(package)", f"not a ZIP file: {exc}")]

    with zf:
        infos = zf.infolist()
        names = {i.filename for i in infos}
        if not infos or infos[0].filename != "mimetype":
            report.error("mimetype", "must be the first ZIP entry")
        if "mimetype" in names:
            info = zf.getinfo("mimetype")
            if info.compress_type != zipfile.ZIP_STORED:
                report.error("mimetype", "must be stored without compression")
            if zf.read("mimetype") != MIMETYPE.encode("ascii"):
                report.error("mimetype", f"content must be exactly {MIMETYPE!r}")
        else:
            report.error("mimetype", "missing")
        for info in infos:
            if info.flag_bits & 0x08:
                report.warning(info.filename, "uses a ZIP data descriptor (Hancom never writes these)")
        for required in _REQUIRED_ENTRIES:
            if required not in names:
                report.error(required, "missing")

        container = _parse(zf, "META-INF/container.xml", report) if "META-INF/container.xml" in names else None
        if container is not None:
            rootfiles = [
                rf.get("full-path")
                for rf in container.iter(OCF + "rootfile")
                if rf.get("media-type") == "application/hwpml-package+xml"
            ]
            if not rootfiles:
                report.error("META-INF/container.xml", "no rootfile with media-type application/hwpml-package+xml")
            for path in rootfiles:
                if path not in names:
                    report.error("META-INF/container.xml", f"rootfile {path} is not in the package")

        sections: list[str] = []
        masters: list[str] = []
        masterpage_ids: set[str] = set()
        manifest_ids: set[str] = set()
        hpf = _parse(zf, "Contents/content.hpf", report) if "Contents/content.hpf" in names else None
        if hpf is not None:
            items = {item.get("id"): item.get("href") for item in hpf.iter(OPF + "item")}
            manifest_ids = {i for i in items if i}
            # isEmbeded="0" with a path outside the package is a linked file (한글 writes this for a linked
            # video: href is the absolute path on the author's computer); 한글 also writes 0 for OLE parts that are inside.
            linked = {item.get("id") for item in hpf.iter(OPF + "item") if item.get("isEmbeded") == "0"}
            for item_id, href in items.items():
                if href not in names and item_id not in linked:
                    report.error("Contents/content.hpf", f"manifest item {item_id} -> {href} is not in the package")
            media = {item.get("id"): item.get("media-type", "") for item in hpf.iter(OPF + "item")}
            for ref in hpf.iter(OPF + "itemref"):
                idref = ref.get("idref")
                if idref not in items:
                    report.error("Contents/content.hpf", f"spine itemref {idref} is not in the manifest")
                elif idref != "header" and not idref.startswith("masterpage") and "xml" in media[idref]:
                    # The spine can also list scripts (Scripts/headerScripts, JavaScript) and other XML parts
                    # [관찰: hwpxlib error_20240305_2022, Custom/bibliography.xml]: only hs:sec parts are sections.
                    href = items[idref]
                    if not idref.startswith("section"):
                        root = _parse(zf, href, report) if href in names else None
                        if root is not None and root.tag != HS + "sec":
                            continue
                    sections.append(href)
            # A master page is a manifest item; 한글 does not always list it in the spine
            # [관찰: hwpxlib error_20250808, error_20260806].
            for item_id, href in items.items():
                if item_id and item_id.startswith("masterpage"):
                    masters.append(href)
                    masterpage_ids.add(item_id)
            if not sections:
                report.error("Contents/content.hpf", "spine lists no section")

        # Well-formedness of every other XML part.
        parsed_below = {"META-INF/container.xml", "Contents/content.hpf", "Contents/header.xml", *sections, *masters}
        for name in sorted(names):
            if name.endswith((".xml", ".hpf", ".rdf")) and name not in parsed_below:
                _parse(zf, name, report)

        header = _parse(zf, "Contents/header.xml", report) if "Contents/header.xml" in names else None
        if header is not None:
            _check_root_namespaces(zf, "Contents/header.xml", report)
            index = _check_header(header, len(sections), report)
            for name in sections:
                if name not in names:
                    continue
                root = _parse(zf, name, report)
                if root is not None:
                    _check_root_namespaces(zf, name, report)
                    _check_section(name, root, index, report, manifest_ids)
            for name in masters:
                root = _parse(zf, name, report) if name in names else None
                if root is not None:
                    _check_master(name, root, index, report, manifest_ids)
            used = set()
            for name in sections:
                root = _parse(zf, name, report) if name in names else None
                if root is not None:
                    used |= {ref.get("idRef") for ref in root.iter(HP + "masterPage")}
            for item_id in sorted(i for i in masterpage_ids if i not in used):
                report.warning("Contents/content.hpf", f"master page {item_id} is not used by any section")
            for ref_id in sorted(i for i in used if i not in masterpage_ids):
                report.error("Contents/content.hpf", f"hp:masterPage idRef={ref_id} is not a master page in the manifest")

    return report.issues
