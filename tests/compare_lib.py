"""Helpers for the 문서 비교 and 스타일 가져오기/내보내기 tests (server and browser): documents with known differences,
and the accept-all / reject-all of tracked changes done on a model (what js/trackmodel.js does in the editor)."""

from __future__ import annotations

import copy
import struct
import zlib
from typing import Any

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load

TRACKED = {"table", "picture", "shape", "equation", "ole", "form", "dutmal", "compose", "footnote", "endnote"}


def png(width: int, height: int, color=(200, 40, 40)) -> bytes:
    rows = b"".join(b"\x00" + bytes(color) * width for _ in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def fmt_bytes(doc: HwpxDocument, hwp: bool) -> bytes:
    return doc.to_hwp_bytes() if hwp else doc.to_bytes()


def report_pair(hwp: bool) -> tuple[bytes, bytes]:
    """(older, newer): text modified (한 단어, 한 글자), a paragraph deleted, one inserted, a table cell changed (same grid), a
    table that got a row, a picture that got bigger."""
    def make(newer: bool) -> bytes:
        d = HwpxDocument()
        d.add_paragraph("2025년 사업 보고서")
        d.add_paragraph("첫째 문단은 바뀌지 않습니다.")
        d.add_paragraph("둘째 문단에서 프로젝트를 진행합니다. 예산은 100만원이고 일정은 3월입니다." if not newer
                        else "둘째 문단에서 프로젝트가 진행됩니다. 예산은 200만원이고 일정은 3월입니다.")
        if not newer:
            d.add_paragraph("이 문단은 새 문서에서 사라집니다.")
        d.add_table(2, 2, data=[["항목", "값"], ["가", "1"]] if not newer else [["항목", "값"], ["가", "2"]])
        d.add_table(2 if not newer else 3, 2, data=[["이름", "나이"], ["철수", "10"]] if not newer else [["이름", "나이"], ["철수", "10"], ["영희", "11"]])
        d.add_picture(png(40, 20), width=3000 if not newer else 5000)
        d.add_paragraph("마지막 문단입니다.")
        if newer:
            d.add_paragraph("새 문서에서 추가된 문단입니다.")
        return fmt_bytes(d, hwp)

    return make(False), make(True)


# -- reading a model --------------------------------------------------------------------------------------------------


def walk(model: dict):
    def visit(paragraphs):
        for p in paragraphs:
            yield p
            for it in p["items"]:
                if "t" not in it:
                    for lst in it.get("lists", ()):
                        yield from visit(lst["paragraphs"])

    for sec in model["sections"]:
        yield from visit(sec["paragraphs"])


def text_of(p: dict) -> str:
    return "".join(it["t"] for it in p["items"] if "t" in it)


def texts(model: dict, skip_blank: bool = True) -> list[str]:
    out = [text_of(p) for p in walk(model)]
    return [t for t in out if t] if skip_blank else out


def marks(model: dict) -> list[dict]:
    return [it for p in walk(model) for it in p["items"] if "t" not in it and it.get("kind") == "marker"]


def shown(p: dict) -> str:
    """Text with the marks as <+ ... +> (insertion) and <- ... -> (deletion), objects as [kind]."""
    out = []
    for it in p["items"]:
        if "t" in it:
            out.append(it["t"])
        elif it.get("kind") == "marker":
            out.append({"insertBegin": "{+", "insertEnd": "+}", "deleteBegin": "{-", "deleteEnd": "-}"}[it["name"]])
        elif it.get("kind") in TRACKED:
            out.append(f"[{it['kind']}]")
    return "".join(out)


def ranges(model: dict, kind: str) -> list[str]:
    """The texts of the tracked ranges of one kind ('Insert' or 'Delete') in document order."""
    word = "insert" if kind == "Insert" else "delete"
    out = []
    for p in walk(model):
        depth, cur = 0, ""
        for it in p["items"]:
            if "t" not in it and it.get("kind") == "marker":
                if it["name"] == word + "Begin":
                    depth += 1
                elif it["name"] == word + "End":
                    depth -= 1
                    out.append(cur)
                    cur = ""
            elif depth and "t" in it:
                cur += it["t"]
            elif depth and it.get("kind") in TRACKED:
                cur += f"[{it['kind']}]"
    return out


# -- accept / reject all (what js/trackmodel.js resolve does) ------------------------------------------------------


def resolve_paragraphs(paras: list[dict], mode: str) -> list[dict]:
    out = []
    for p in paras:
        depth = {"insert": 0, "delete": 0}
        items, ended = [], False
        for it in p["items"]:
            if "t" not in it and it.get("kind") == "marker":
                word = "insert" if it["name"].startswith("insert") else "delete"
                if it["name"].endswith("Begin"):
                    depth[word] += 1
                else:
                    depth[word] -= 1
                    if it.get("paraend") and word == ("delete" if mode == "accept" else "insert"):
                        ended = True
                continue
            gone = depth["delete"] > 0 if mode == "accept" else depth["insert"] > 0
            if gone and ("t" in it or it.get("kind") in TRACKED):
                continue
            items.append(it)
        q = {**p, "items": items}
        if not items and ended and len(paras) > 1:
            continue
        for it in items:
            if "t" not in it and it.get("lists"):
                it["lists"] = [{**lst, "paragraphs": resolve_paragraphs(lst["paragraphs"], mode)} for lst in it["lists"]]
        out.append(q)
    return out


def resolve_all(model: dict, mode: str) -> dict:
    """A copy of the model with every tracked change accepted ('accept') or rejected ('reject')."""
    m = copy.deepcopy(model)
    for sec in m["sections"]:
        sec["paragraphs"] = resolve_paragraphs(sec["paragraphs"], mode)
    return m


# -- editing a model like the editor does ------------------------------------------------------------------------


def edit_texts(model: dict) -> dict:
    """A copy with the text of some body paragraphs changed, as many of these as the document has paragraphs for: the last
    two characters of the 1st text paragraph replaced, a word appended to the last one, the 2nd deleted, a paragraph
    inserted after the 3rd. Unchanged when there are no text paragraphs."""
    m = copy.deepcopy(model)
    paras = m["sections"][0]["paragraphs"]
    plain = lambda p: all("t" in it for it in p["items"])  # noqa: E731
    long = [i for i, p in enumerate(paras) if len(text_of(p)) >= 4 and any("t" in it for it in p["items"])]
    if not long:
        return m
    a = long[0]
    last = [it for it in paras[a]["items"] if "t" in it][-1]
    last["t"] = last["t"][:-2] + "수정"
    if len(long) >= 2:
        b = long[-1]
        tail = [it for it in paras[b]["items"] if "t" in it][-1]
        tail["t"] += " 추가어"
    ins = long[2] if len(long) >= 4 else None
    if ins is not None:
        cs = [it for it in paras[ins]["items"] if "t" in it][0]["cs"]
        new = {"tmp": "ed1", "ps": paras[ins]["ps"], "st": paras[ins]["st"], "pageBreak": False, "columnBreak": False,
               "ecs": paras[ins]["ecs"], "items": [{"t": "편집으로 넣은 새 문단", "cs": cs}]}
        paras.insert(ins + 1, new)
    if len(long) >= 3 and plain(paras[long[1]]):
        del paras[long[1]]
    return m


def apply_model(data: bytes, model: dict) -> bytes:
    ad = load(data)
    ad.export()
    ad.apply(model)
    return ad.to_bytes()
