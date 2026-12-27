"""문서 스크립트 of an open HWP 5.0 compound file or HWPX package: show its text, take it out, put it back.

The code is data here: it is read as text and never run. Layout: :mod:`.hwp5.scripts`. 한글's empty stubs
("OnDocument_New ... todo") do not count as a script.
"""

from __future__ import annotations

import copy
import struct
import zlib
import xml.etree.ElementTree as ET

from .hwp5 import records as R
from .hwp5 import scripts as SC
from .hwp5.cfb import CompoundFile

MAX_SCRIPT = 8 * 1024 * 1024  # bytes of one stream or part that are looked at
MAX_SHOWN = 100_000  # characters of one text that are sent to be read
LABELS = ("스크립트 머리 (header)", "스크립트 소스 (source)", "앞 소스 (pre)", "뒤 소스 (post)")
_OPF = "{http://www.idpf.org/2007/opf/}"
HPF = "Contents/content.hpf"


def _names(container) -> list[str]:
    names = container.streams() if isinstance(container, CompoundFile) else container.names()
    return [n for n in names if n.startswith("Scripts/") and not n.endswith("/")]


def _part(label: str, text: str) -> dict:
    return {"label": label, "text": text[:MAX_SHOWN], "length": len(text), "truncated": len(text) > MAX_SHOWN}


def _hwp_texts(cfb: CompoundFile) -> list[str]:
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    data = cfb.read(SC.STREAM)
    if len(data) > MAX_SCRIPT:
        raise ValueError("too big")
    if header.compressed:
        try:
            data = R.decompress(data, MAX_SCRIPT)
        except zlib.error:  # some writers store it uncompressed anyway
            pass
    return SC.parse(data)


def read(container) -> dict:
    """{"has": a script that is not 한글's empty one, "parts": [{"label", "text", "length", "truncated"}],
    "unreadable": [names]}."""
    names, parts, unreadable = _names(container), [], []
    texts = ["", "", "", ""]
    if isinstance(container, CompoundFile):
        others = [n for n in names if n not in (SC.STREAM, SC.VERSION_STREAM)]
        if SC.STREAM in names:
            try:
                texts = _hwp_texts(container)
            except (ValueError, struct.error, R.HwpError, zlib.error):
                unreadable.append(SC.STREAM)
        unreadable += others
    else:
        for name in names:
            data = container.read(name)
            k = SC.part_index(name)
            try:
                if len(data) > MAX_SCRIPT:
                    raise ValueError("too big")
                text = SC.decode_part(data)
            except (UnicodeDecodeError, ValueError):
                unreadable.append(name)
                continue
            if k is None or texts[k]:
                if text.strip():
                    parts.append(_part(name, text))
            else:
                texts[k] = text
    has = bool(unreadable or parts) or not SC.is_default(texts)
    if has:
        parts = [_part(LABELS[k], t) for k, t in enumerate(texts) if t] + parts
    return {"has": has, "parts": parts if has else [], "unreadable": unreadable}


def has(container) -> bool:
    try:
        return read(container)["has"]
    except Exception:  # noqa: BLE001 - a display convenience: never a reason not to open
        return False


def stash(container) -> dict:
    """What :func:`remove` takes away, to put it back (undo after a save)."""
    names = _names(container)
    out: dict = {"data": {n: container.read(n) for n in names}}
    if isinstance(container, CompoundFile):
        out["flag"] = bool(R.FileHeader.parse(container.read("FileHeader")).flags & R.FLAG_SCRIPT)
    elif HPF in container:
        root = container.xml(HPF).root
        items = [el for el in root.iter(_OPF + "item") if el.get("href") in names]
        ids = {el.get("id") for el in items}
        spine = root.find(_OPF + "spine")
        out["items"] = [copy.deepcopy(el) for el in items]
        out["refs"] = [(k, copy.deepcopy(el)) for k, el in enumerate(spine) if el.get("idref") in ids] if spine is not None else []
    return out


def _set_flag(cfb: CompoundFile, on: bool) -> None:
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    header.flags = header.flags | R.FLAG_SCRIPT if on else header.flags & ~R.FLAG_SCRIPT
    cfb.write("FileHeader", header.to_bytes())


def remove(container) -> None:
    """No scripts at all, as in the documents this editor makes."""
    names = _names(container)
    if isinstance(container, CompoundFile):
        for name in names:
            container.delete(name)
        if "Scripts" in container and not _names(container):
            container.delete("Scripts")
        _set_flag(container, False)
        return
    for name in names:
        container.remove(name)
    if HPF not in container:
        return
    part = container.xml(HPF)
    manifest, spine = part.root.find(_OPF + "manifest"), part.root.find(_OPF + "spine")
    ids = set()
    if manifest is not None:
        for el in list(manifest):
            if el.get("href") in names:
                ids.add(el.get("id"))
                manifest.remove(el)
    if spine is not None:
        for el in list(spine):
            if el.get("idref") in ids:
                spine.remove(el)
    container.mark_dirty(HPF)


def restore(container, saved: dict) -> None:
    for name, data in saved["data"].items():
        container.write(name, data)
    if isinstance(container, CompoundFile):
        _set_flag(container, saved.get("flag", False))
        return
    if not saved.get("items"):
        return
    part = container.xml(HPF)
    manifest, spine = part.root.find(_OPF + "manifest"), part.root.find(_OPF + "spine")
    if manifest is not None:
        have = {el.get("href") for el in manifest}
        for el in saved["items"]:
            if el.get("href") not in have:
                manifest.append(copy.deepcopy(el))
    if spine is not None:
        have = {el.get("idref") for el in spine}
        for k, el in saved["refs"]:
            if el.get("idref") not in have:
                spine.insert(min(k, len(spine)), copy.deepcopy(el))
    container.mark_dirty(HPF)
