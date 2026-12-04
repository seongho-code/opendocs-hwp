"""Helpers of the randomized robustness tests (tests/test_fuzz_*.py): a seeded generator of editor edits on the JSON
model (a Python port of the client's pure model operations in static/js/model.js plus factories for every control
the editor can make), a client that saves through the server's ``Session`` the way the browser does, and the
invariants checked after every save. Standard library only (no hypothesis); every run is reproducible from its seed.

Environment:
    OPENDOCS_FUZZ_ITERATIONS  how many seeds (random sessions) to run per source document (default: the test's own)
    OPENDOCS_FUZZ_SEED        run exactly this seed (to reproduce a failure printed by a test)
    OPENDOCS_FUZZ_ROUNDS      save rounds per session (default 3)
    OPENDOCS_HWP_SAMPLES      folder with hwpxlib/ and hwplib/ sample files (the sample sources are skipped without it)
"""

from __future__ import annotations

import copy
import io
import itertools
import json
import os
import random
import struct
import tempfile
import zlib
from pathlib import Path

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import common
from opendocs_hwp.app.server import ApiError, Session, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

STICKY = {"secd", "cold", "header", "footer", "pageNum", "pageHiding", "newNum"}
SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


# -- configuration ---------------------------------------------------------------------------------------------


def seeds(default: int) -> list[int]:
    """The seeds to run: the one in OPENDOCS_FUZZ_SEED, else 0..N-1 with N from OPENDOCS_FUZZ_ITERATIONS."""
    fixed = os.environ.get("OPENDOCS_FUZZ_SEED")
    if fixed is not None:
        return [int(fixed)]
    return list(range(int(os.environ.get("OPENDOCS_FUZZ_ITERATIONS") or default)))


def rounds(default: int = 3) -> int:
    return int(os.environ.get("OPENDOCS_FUZZ_ROUNDS") or default)


# -- source documents ------------------------------------------------------------------------------------------


def png(width: int = 8, height: int = 6, seed: int = 1) -> bytes:
    raw = b"".join(b"\x00" + bytes((x * 7 + y * 13 + seed) % 256 for x in range(width) for _ in range(3))
                   for y in range(height))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def synthetic_doc(kind: int) -> HwpxDocument:
    doc = HwpxDocument()
    if kind == 0:
        doc.add_paragraph("첫 문단입니다.", bold=True)
        doc.add_paragraph("둘째 문단 hello world")
        doc.add_table(2, 3, data=[["가", "나", "다"], ["라", "마", "바"]])
        doc.add_paragraph("끝")
    elif kind == 1:
        for k in range(8):
            doc.add_paragraph(f"문단 {k} 한글 text {k * 7}")
        doc.add_picture(png(40, 20))
        doc.add_paragraph("그림 뒤")
    else:
        doc.add_paragraph("")
    return doc


def synthetic_sources() -> list[tuple[str, bytes, str]]:
    out = []
    for kind in range(3):
        doc = synthetic_doc(kind)
        out.append((f"syn{kind}.hwpx", doc.to_bytes(), "hwpx"))
        out.append((f"syn{kind}.hwp", doc.to_hwp_bytes(), "hwp"))
    return out


def sample_sources() -> list[tuple[str, bytes, str]]:
    if not SAMPLES:
        return []
    out = []
    for sub, ext in (("hwpxlib", ".hwpx"), ("hwplib", ".hwp")):
        for path in sorted((Path(SAMPLES) / sub).glob("*" + ext)):
            out.append((path.name, path.read_bytes(), ext[1:]))
    return out


def all_sources() -> list[tuple[str, bytes, str]]:
    return synthetic_sources() + sample_sources()


def read_only(data: bytes, ext: str) -> bool:
    """A 배포용 문서 with copy/print restrictions opens read-only: saving it is refused by design."""
    if ext != "hwp":
        return False
    from opendocs_hwp.hwp5.document import HwpFile

    try:
        info = HwpFile.open(data).distribution
    except Exception:
        return False
    return info is not None and info.restricted


# -- model walking ---------------------------------------------------------------------------------------------


def walk_lists(model: dict):
    """Every paragraph list of the model: (paragraphs, owner item or None, section index)."""
    out = []

    def visit(paragraphs, owner, si):
        out.append((paragraphs, owner, si))
        for p in paragraphs:
            for it in p["items"]:
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"], it, si)

    for si, sec in enumerate(model["sections"]):
        visit(sec["paragraphs"], None, si)
        for mp in sec.get("masterPages") or ():  # 바탕쪽: lists of their own, owned by a pseudo item
            visit(mp["paragraphs"], {"kind": "masterPage", "type": mp.get("type")}, si)
    return out


def walk_items(model: dict):
    for paragraphs, _owner, _si in walk_lists(model):
        for p in paragraphs:
            for it in p["items"]:
                if "t" not in it:
                    yield it


# -- the client's pure model operations (a port of static/js/model.js) --------------------------------------------


def item_len(it: dict) -> int:
    return len(it["t"]) if "t" in it else 1


def para_len(p: dict) -> int:
    return sum(item_len(it) for it in p["items"])


def slice_items(items: list[dict], a: int, b: int) -> list[dict]:
    out, pos = [], 0
    for it in items:
        n = item_len(it)
        start = pos
        pos += n
        if pos <= a or start >= b:
            continue
        if "t" in it:
            out.append({"t": it["t"][max(a - start, 0): min(b, pos) - start], "cs": it["cs"]})
        else:
            out.append(it)
    return common.merged_items(out)


def replace_in_para(p: dict, a: int, b: int, ins: list[dict] = ()) -> dict:
    kept = [it for it in slice_items(p["items"], a, b) if "t" not in it and it.get("kind") in STICKY]
    items = common.merged_items([*slice_items(p["items"], 0, a), *kept, *ins, *slice_items(p["items"], b, para_len(p))])
    return {**p, "items": items}


def zero_width(it: dict) -> bool:
    hidden = {"secd", "cold", "header", "footer", "pageNum", "pageHiding", "newNum", "pageOddEven", "fieldBegin",
              "fieldEnd", "bookmark", "marker", "indexMark", "comment", "other"}
    objects = {"table", "picture", "equation", "ole", "shape", "compose", "dutmal"}
    if "t" in it:
        return False
    return it.get("kind") in hidden or (it.get("kind") in objects and not it.get("inline"))


def canonical(p: dict, off: int) -> int:
    """The caret offset the editor really uses: after zero-width controls that follow ``off`` (but not past a field end)."""
    pos, o = 0, off
    for it in p["items"]:
        n = item_len(it)
        if pos + n <= o:
            pos += n
            continue
        if pos == o and zero_width(it) and it.get("kind") != "fieldEnd":
            o += 1
            pos += 1
            continue
        break
    return o


def shape_at(p: dict, off: int) -> int:
    pos, before, after = 0, None, None
    for it in p["items"]:
        if pos < off:
            if "t" in it or not zero_width(it):
                before = it["cs"]
        elif after is None and "t" in it:
            after = it["cs"]
        pos += item_len(it)
    for v in (before, after, p.get("ecs")):
        if v is not None:
            return v
    return 0


def field_spans(p: dict) -> list[dict]:
    """The fields whose begin and end are in the paragraph (innermost first), as the client's fieldSpans."""
    spans, stack, pos = [], [], 0
    for i, it in enumerate(p["items"]):
        if "t" not in it:
            if it.get("kind") == "fieldBegin":
                stack.append({"bi": i, "from": pos + 1, "begin": it})
            elif it.get("kind") == "fieldEnd" and stack:
                b = stack.pop()
                spans.append({**b, "ei": i, "to": pos})
        pos += item_len(it)
    return spans


_FRESH = itertools.count(1)


def _fresh_tmp() -> str:
    return f"fz{next(_FRESH)}"


def link_split(p: dict, off: int) -> tuple[int, list[dict]]:
    """The client's linkSplit: the split offset (out of a link when at its very start or end) and the links it cuts."""
    links = [s for s in field_spans(p) if s["begin"].get("fieldType") == "HYPERLINK"]
    o = off
    for _ in range(len(links) + 1):
        hit = next((s for s in links if o in (s["to"], s["from"])), None)
        if hit is None:
            break
        o = hit["to"] + 1 if o == hit["to"] else hit["from"] - 1
    return o, [{**s, "end": p["items"][s["ei"]]} for s in links if s["from"] < o < s["to"]]


def split_para(p: dict, off: int, tmp: str, new_tmp=_fresh_tmp) -> tuple[dict, dict]:
    """The client's splitPara. A hyperlink cut by the split is closed in the first paragraph and reopened in the
    second (new items with new tmps); a click-here field is left to continue in the second paragraph."""
    off, open_links = link_split(p, off)
    head, tail = slice_items(p["items"], 0, off), slice_items(p["items"], off, para_len(p))
    end_shape = shape_at(p, off) if off > 0 else next((it["cs"] for it in tail if "t" in it), p.get("ecs", 0))
    reopened = {id(s["begin"]): new_tmp() for s in open_links}

    def new_end(s, begin_ref):
        t = new_tmp()
        return {"tmp": t, "cs": s["end"]["cs"], "kind": "fieldEnd", "begin": begin_ref}

    closers = [new_end(s, s["begin"].get("tmp") or s["begin"].get("c")) for s in open_links]
    openers = [{**{k: v for k, v in s["begin"].items() if k != "c"}, "tmp": reopened[id(s["begin"])]}
               for s in reversed(open_links)]
    ends = {id(s["end"]): new_end(s, reopened[id(s["begin"])]) for s in open_links}
    head = common.merged_items([*head, *closers])
    tail = common.merged_items([*openers, *[ends.get(id(it), it) for it in tail]])
    first = {**p, "items": head, "ecs": end_shape}
    second = {"tmp": tmp, "ps": p["ps"], "st": p["st"], "pageBreak": False, "columnBreak": False,
              "ecs": p.get("ecs", 0), "items": tail}
    return first, second


def join_paras(a: dict, b: dict) -> dict:
    return {**a, "items": common.merged_items([*a["items"], *b["items"]]), "ecs": b["ecs"] if b["items"] else a["ecs"]}


def delete_range(paras: list[dict], pa: int, oa: int, pb: int, ob: int) -> list[dict]:
    """The paragraph list after deleting from (pa, oa) to (pb, ob) (the client's deleteRange)."""
    if pa == pb:
        out = list(paras)
        out[pa] = replace_in_para(paras[pa], oa, ob)
        return out
    first, last = paras[pa], paras[pb]
    kept = [it for i in range(pa + 1, pb) for it in paras[i]["items"] if "t" not in it and it.get("kind") in STICKY]
    head = replace_in_para(first, oa, para_len(first), kept)
    tail = replace_in_para(last, 0, ob)
    return [*paras[:pa], join_paras(head, tail), *paras[pb + 1:]]


# -- control factories (the shapes the editor makes) ---------------------------------------------------------------


def para(text: str = "", tmp: str | None = None, cs: int = 0, ps: int = 0) -> dict:
    return {"tmp": tmp, "ps": ps, "st": 0, "pageBreak": False, "columnBreak": False, "ecs": cs,
            "items": [{"t": text, "cs": cs}] if text else []}


POS = {"vertRelTo": "PARA", "vertAlign": "TOP", "horzRelTo": "COLUMN", "horzAlign": "LEFT", "vertOffset": 0,
       "horzOffset": 0, "flowWithText": True, "textWrap": "TOP_AND_BOTTOM"}

ALPHABET = ("가나다라마바사아자차카타파하 한글 편집기 문서 값 힣 abc XYZ 0123 ,.;!? ()-_ "
            "ㄱㅏ 漢字 é ñ ü \t 😀 𠀀 ").split(" ")


def random_text(rng: random.Random, limit: int = 12) -> str:
    n = rng.randint(1, limit)
    pieces = []
    for _ in range(n):
        r = rng.random()
        if r < 0.6:
            pieces.append(chr(rng.randint(0xAC00, 0xD7A3)))
        elif r < 0.75:
            pieces.append(rng.choice("abcxyz XYZ019"))
        elif r < 0.8:
            pieces.append(" ")
        elif r < 0.84:
            pieces.append("\t")
        elif r < 0.87:
            pieces.append(rng.choice(["😀", "𠀀", "é", "漢", "ㄱ"]))
        elif r < 0.89:
            pieces.append("\n")
        elif r < 0.91:
            pieces.append(" ")
        else:
            pieces.append(rng.choice(".,;!?()-"))
    return "".join(pieces)


# -- the client ------------------------------------------------------------------------------------------------


class Refused(Exception):
    """The server answered a save with a clean 400 (the message is the server's)."""


class Client:
    """What the browser does: holds the model, edits it, saves through the session, keeps the created keys."""

    def __init__(self, data: bytes, ext: str, folder: Path, name: str = "doc", session: Session | None = None) -> None:
        self.session = session or Session()
        self.session.keep_hwp_track = True  # the fuzzer makes tracked changes in .hwp files too (the ask-first policy has its own tests)
        self.path = folder / f"{name}.{ext}"
        self.path.write_bytes(data)
        self.doc = self.session.open(str(self.path))
        self.model = json.loads(json.dumps(self.session.payload(self.doc)["model"]))
        self.format = self.doc.adapter.format
        self._n = itertools.count(1)
        self.baseline = copy.deepcopy(self.model)  # the model as last exported by the server
        self.log: list[str] = []

    def tmp(self) -> str:
        return f"t{next(self._n)}"

    # -- saving --

    def wire(self) -> dict:
        """The model as sent: JSON, without the display-only line information."""
        model = json.loads(json.dumps(self.model))
        for paragraphs, _o, _s in walk_lists(model):
            for p in paragraphs:
                p.pop("lines", None)
                p.pop("lineSig", None)
        return model

    def save(self, path: Path | None = None) -> dict:
        sent = self.wire()
        try:
            result = self.session.save(self.doc, sent, str(path) if path else None)
        except ApiError as exc:
            raise Refused(str(exc)) from None
        self.sent = sent
        self.model = adopt(self.model, result["created"])
        style_map = result.get("styleMap")
        if style_map:
            self.model = remap_styles(self.model, {int(k): v for k, v in style_map.items()})
        self.baseline = json.loads(json.dumps(self.session.payload(self.doc)["model"]))
        return result


def adopt(model: dict, created: dict) -> dict:
    """The model after a save: tmp ids replaced by the keys the server made (the client's ``keyOfTmp``)."""
    out = copy.deepcopy(model)

    def key_in(p):
        return created.get(p) if isinstance(p, str) else None

    for sec in out["sections"]:
        if sec.get("tmp") in created:
            sec["key"] = created[sec.pop("tmp")]
        for mp in sec.get("masterPages") or ():
            if mp.get("tmp") in created:
                mp["key"] = created[mp.pop("tmp")]
    for paragraphs, _o, _s in walk_lists(out):
        for p in paragraphs:
            if p.get("tmp") in created:
                p["key"] = created[p.pop("tmp")]
            elif "tmp" in p and p["tmp"] is None:
                del p["tmp"]
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("tmp") in created:
                    it["c"] = created[it.pop("tmp")]
                for f in ("from", "begin"):
                    if key_in(it.get(f)):
                        it[f] = created[it[f]]
                for lst in it.get("lists", ()):
                    if lst.get("tmp") in created:
                        lst["key"] = created[lst.pop("tmp")]
    return out


def remap_styles(model: dict, mapping: dict[int, int]) -> dict:
    for paragraphs, _o, _s in walk_lists(model):
        for p in paragraphs:
            p["st"] = mapping.get(p["st"], p["st"])
    return model


# -- skeletons: what has to survive a save/reopen ------------------------------------------------------------------


def skel_items(items: list[dict]) -> list:
    out = []
    for it in common.merged_items(items):
        if "t" in it:
            out.append(("t", it["t"], it["cs"]))
        else:
            out.append(("c", it.get("kind"), it["cs"], extra(it), [skel_list(lst) for lst in it.get("lists", ())]))
    return out


def extra(it: dict):
    k = it.get("kind")
    if k == "table":
        return (it["rows"], it["cols"], tuple(sorted((c["row"], c["col"], c["rowSpan"], c["colSpan"])
                                                     for c in it["lists"] if not c.get("caption"))))
    if k == "equation":
        return it["eq"]["script"]
    if k == "bookmark":
        return it.get("name")
    if k == "fieldBegin":
        new = it.get("fieldType") in ("MEMO", "MAILMERGE", "CROSSREF", "DATE", "DOC_DATE", "PATH", "SUMMERY",
                                      "USER_INFO", "FORMULA")
        return (it.get("fieldType"), it.get("target"), it.get("guide"),
                (it.get("command") or "", it.get("name") or "", it.get("author") or "", it.get("date") or "") if new else None)
    if k == "indexMark":
        return (it.get("first"), it.get("second"))
    if k == "dutmal":
        return tuple(sorted((it.get("dutmal") or {}).items()))
    if k == "compose":
        return tuple(sorted((x, tuple(v) if isinstance(v, list) else v) for x, v in (it.get("compose") or {}).items()
                            if x != "prs"))
    if k == "form":
        keys = [x for x in FORM_KEYS if x in it and not (x == "value" and (
            it.get("form") in ("button", "edit") or it.get(x) == "UNCHECKED"))]  # UNCHECKED: what a file gives by default
        return tuple((x, repr(it.get(x))) for x in keys)
    if k in ("picture", "shape"):
        return (it.get("inline"), it.get("width"), it.get("height"), it.get("dropcap"))
    if k == "marker":
        return (it.get("name"), it.get("tc"))
    if k == "newNum":
        return (it.get("numType"), it.get("number"))
    if k in ("header", "footer"):
        return it.get("apply")
    if k == "pageNum":
        return (it.get("pos"), it.get("format"))
    return None


def skel_list(lst: dict):
    cell = (lst.get("row"), lst.get("col"), lst.get("rowSpan"), lst.get("colSpan"), bool(lst.get("caption")))
    return (cell, [skel_para(p) for p in lst["paragraphs"]])


def skel_para(p: dict):
    return (p["ps"], p["st"], bool(p.get("pageBreak")), bool(p.get("columnBreak")), skel_items(p["items"]))


FORM_KEYS = ("form", "name", "caption", "value", "text", "selected", "items", "min", "max", "width", "height")


def blank_master(mp: dict) -> bool:
    """HWP 5.0 stores no flags and fills the lists before a present one with empty ones (docs: 바탕쪽)."""
    return all(not p["items"] for p in mp["paragraphs"])


def skel_master(mp: dict):
    return (mp["type"], mp.get("pageNumber", 0), bool(mp.get("pageDuplicate")), bool(mp.get("pageFront")),
            [skel_para(p) for p in mp["paragraphs"]])


def skel_model(model: dict, like: dict | None = None):
    """What has to survive. Section extras (master pages, note shapes, first page number) are compared for the
    sections ``like`` (default: the model itself) has them in: a section the client made lacks them until saved."""
    like = like or model
    out = []
    for k, sec in enumerate(model["sections"]):
        out.append([skel_para(p) for p in sec["paragraphs"]])
        want = like["sections"][k] if k < len(like["sections"]) else sec
        masters = sec.get("masterPages") or []
        if want.get("masterPages") is not None:
            out.append(sorted((skel_master(mp) for mp in masters if not blank_master(mp)), key=str))
        if want.get("noteShapes"):
            out.append(sec.get("noteShapes"))
        if "pageStart" in want:
            out.append(sec.get("pageStart", 0))
    return out


def flat_text(model: dict) -> list[str]:
    """The text of every paragraph of the model, in document order."""
    out, masters = [], []
    for paragraphs, owner, _s in walk_lists(model):
        is_master = bool(owner and owner.get("kind") == "masterPage")
        if is_master and all(not p["items"] for p in paragraphs):
            continue  # the empty lists HWP 5.0 fills in before a present master page
        for p in paragraphs:
            (masters if is_master else out).append("".join(it["t"] for it in p["items"] if "t" in it))
    return out + sorted(masters)  # HWP 5.0 keeps master pages in the order 양쪽, 홀수, 짝수


def first_diff(a, b, path: str = "") -> str | None:
    if type(a) is not type(b):
        return f"{path}: {a!r} != {b!r}"
    if isinstance(a, (list, tuple)):
        if len(a) != len(b):
            return f"{path}: length {len(a)} != {len(b)}: {str(a)[:200]} | {str(b)[:200]}"
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, f"{path}[{i}]")
            if d:
                return d
        return None
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                return f"{path}.{k}: {'missing' if k not in a else 'present'} in the first"
            d = first_diff(a[k], b[k], f"{path}.{k}")
            if d:
                return d
        return None
    return None if a == b else f"{path}: {str(a)[:200]!r} != {str(b)[:200]!r}"


def validate(data: bytes, fmt: str) -> list[str]:
    issues = validate_hwpx(data) if fmt == "hwpx" else validate_hwp(data)
    return [str(i) for i in issues if i.severity == "error"]


def reopen(data: bytes):
    return load(data)


def fresh_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="fuzz-"))
