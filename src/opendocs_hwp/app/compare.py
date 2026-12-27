"""문서 비교 (검토 > 문서 비교): two versions of a document compared, the differences written as tracked changes.

``compare_documents(old_bytes, new_bytes, load=..., author=...)`` reads both files with the adapters, aligns their
paragraphs and returns the bytes of a **new document**: the *newer* file with the older text put back in as tracked
deletions and everything that is new marked as tracked insertions (the existing 변경 추적 of app/track.py; nothing new
in the file formats). Accepting every change therefore gives the newer document, rejecting every change gives the
older one (as far as the old text can be carried, see the limits below).

How the two are aligned
-----------------------
1. **Paragraphs.** Every paragraph gets a signature (its text, with a private-use stand-in character for each
   object: tables by their grid and cell texts, pictures by their bytes and properties, other objects by their
   properties). The signature lists of the two documents are compared with ``difflib`` after their common head and
   tail were cut off; what is left of a changed block is paired up by text similarity (a dynamic-programming
   alignment of the paragraphs of the old and new block, a pair needs a similarity of at least ``MIN_SIMILAR``).
   A pair is a *modified* paragraph, an unpaired old one a *deleted* paragraph, an unpaired new one an *inserted*
   one. Section borders do not take part: the body paragraphs of all sections are one sequence.
2. **Words, then characters.** A modified paragraph is compared by words (``\\s+|\\w+|punctuation``); a changed run of
   words is compared again by characters when the two sides are alike enough (so ``프로젝트를`` → ``프로젝트가``
   marks one syllable, not the word).
3. **Objects.** Objects (``VISIBLE``) take part in that comparison as one character each. A table that has the same
   grid on both sides (same rows, columns and cell spans) is compared cell by cell, in the same way; so are the
   paragraphs of footnotes and endnotes. Anything else that differs (a table with another grid, a picture with other
   bytes or properties, a shape, an equation ...) is a deletion of the old object and an insertion of the new one.
4. **Formatting.** Text that is the same on both sides but has other character shapes, paragraphs with other
   paragraph shapes or styles, tables with another size are *not* tracked changes (HWPX names change kinds for
   shapes, but how 한글 reads them is not known, so they are not written): they are returned in ``formats``, a list for the editor's changes pane (each with the place to jump to).

What the result holds
---------------------
* The old text and the old objects come back through ``insertfile.Converter`` (the same conversion 문서 끼워 넣기
  uses), so their character/paragraph shapes are matched to or appended to the newer document's own lists and a
  picture becomes an upload. Old styles are not added (a deleted paragraph takes the style of that name, else 바탕글).
* A change is a range between marker items of a paragraph (app/track.py). A range that covers a whole paragraph
  carries ``paraend = 1`` on its end marker; the editor then removes the paragraph with the text when the change is
  accepted (deletion) or rejected (insertion). Objects inside a range are removed with it (``js/trackmodel.js``).
* The author is the name given; an existing author of that name is reused. Dates are the time of the comparison.
* Controls the comparison does not look at (section and column definitions, headers, page numbers, fields, bookmarks,
  memos, auto numbers ...: ``VISIBLE`` is the list that is looked at) stay as the newer document has them and are
  never marked.

Limits (see docs/editor-notes.md): files that already hold tracked changes are refused; blank paragraphs that
differ are not marked; objects of the old document that cannot be carried over are named in ``warnings``; text a
deleted paragraph shows in at the very start of the document goes after the first paragraph (it holds the section
definition); formatting of deleted text is the old document's shapes mapped to the newer document's.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Callable

from .common import CHAR_EDITABLE, PARA_EDITABLE, EditError
from .insertfile import Converter, Definitions, Report
from . import track as TRK

#: Objects that take part in the comparison (everything else stays as the newer document has it).
VISIBLE = frozenset({"table", "picture", "shape", "equation", "ole", "form", "dutmal", "compose", "footnote", "endnote"})
#: Keys of an object that say nothing about its content (identity of the file's own objects).
VOLATILE = frozenset({"c", "key", "tmp", "cs", "lines", "zOrder", "ctrlId", "oid", "instId", "id"})
MIN_SIMILAR = 0.45          # two paragraphs this alike are one modified paragraph
CHAR_REFINE = 0.5           # a changed run of words is compared by characters when it is this alike
PAIR_CAP = 3000             # blocks with more old x new paragraphs than this are paired by position
MAX_FORMATS = 3000
PH_BASE = 0xF0000           # stand-in characters of objects (a private use plane)
TOKEN = re.compile(r"\s+|\w+|[^\w\s]")

CHAR_LABELS = {"faces": "글꼴", "size": "글자 크기", "bold": "진하게", "italic": "기울임", "underline": "밑줄", "underlineColor": "밑줄 색",
               "strike": "취소선", "strikeColor": "취소선 색", "color": "글자 색", "shade": "음영 색", "sup": "위 첨자", "sub": "아래 첨자",
               "ratio": "장평", "spacing": "자간", "relSize": "상대 크기", "offset": "글자 위치", "outline": "외곽선", "shadow": "그림자",
               "shadowColor": "그림자 색", "shadowX": "그림자 방향", "shadowY": "그림자 방향", "emboss": "양각", "engrave": "음각",
               "underlineShape": "밑줄 모양", "strikeShape": "취소선 모양", "symMark": "강조점", "useFontSpace": "글꼴에 어울리는 빈칸",
               "useKerning": "커닝"}
PARA_LABELS = {"align": "정렬", "left": "왼쪽 여백", "right": "오른쪽 여백", "indent": "들여쓰기/내어쓰기", "before": "문단 위 간격",
               "after": "문단 아래 간격", "lineType": "줄 간격 종류", "lineValue": "줄 간격", "heading": "문단 번호/글머리표",
               "borderOffset": "문단 테두리 간격", "borderConnect": "테두리 연결", "breakLatin": "영문 줄 나눔", "breakNonLatin": "한글 줄 나눔",
               "widowOrphan": "외톨이줄 보호", "keepWithNext": "다음 문단과 함께", "keepLines": "문단 보호", "pageBreakBefore": "문단 앞에서 쪽 나눔",
               "condense": "최소 공백", "vAlign": "세로 정렬", "lineWrap": "한 줄로 입력", "snapToGrid": "격자 맞춤"}
ALIGN_NAMES = {"JUSTIFY": "양쪽", "LEFT": "왼쪽", "RIGHT": "오른쪽", "CENTER": "가운데", "DISTRIBUTE": "배분", "DISTRIBUTE_SPACE": "나눔"}


def is_ph(ch: str) -> bool:
    return ord(ch) >= PH_BASE


def u16len(s: str) -> int:
    return sum(2 if ord(c) > 0xFFFF else 1 for c in s)


def mm(units: int) -> float:
    return round(units / 7200 * 25.4, 1)


class Unit:
    """One character or object of a paragraph. ``kind``: t (text), o (object), g (a control the comparison leaves alone)."""

    __slots__ = ("kind", "ch", "cs", "item", "orig", "ocs")

    def __init__(self, kind: str, ch: str | None, cs: int | None, item: dict | None, orig: dict | None = None, ocs: int | None = None) -> None:
        self.kind, self.ch, self.cs, self.item, self.orig, self.ocs = kind, ch, cs, item, orig, ocs


def pack(seq: list) -> list[dict]:
    """The items of a paragraph from a sequence of Units and ready items."""
    items: list[dict] = []
    for x in seq:
        if isinstance(x, Unit):
            if x.kind == "t":
                if items and "t" in items[-1] and items[-1]["cs"] == x.cs:
                    items[-1]["t"] += x.ch
                else:
                    items.append({"t": x.ch, "cs": x.cs})
            else:
                items.append(x.item)
        else:
            items.append(x)
    return items


class NoStyleDefinitions(Definitions):
    """Definitions that never add a style: a paragraph takes the style of the same name, else the one at ``at``."""

    def style_idx(self, i: int) -> int:
        if i in self.m_style:
            return self.m_style[i]
        src = self.o_styles[i] if 0 <= i < len(self.o_styles) else None
        out = self.at["st"]
        if src:
            for t in self.styles:
                if not t.get("deleted") and t.get("name") == src.get("name") and t.get("type") == src.get("type"):
                    out = t["id"]
                    break
        self.m_style[i] = out
        return out


def _link_dicts(node):
    """The "link" of every linked text box under ``node`` (글상자 연결)."""
    if isinstance(node, dict):
        text = node.get("text")
        if isinstance(text, dict) and isinstance(text.get("link"), dict):
            yield text["link"]
        node = list(node.values())
    if isinstance(node, list):
        for v in node:
            yield from _link_dicts(v)


class OldConverter(Converter):
    link_top = 0  # the highest link number of the newer document

    def item(self, it, top, keep_section, depth, stack):
        new = super().item(it, top, keep_section, depth, stack)
        if new is not None and self.link_top and "shape" in new:
            text = new["shape"].get("text")
            if isinstance(text, dict) and isinstance(text.get("link"), dict):  # keep the two documents' chains apart
                text["link"] = {k: v + self.link_top if v else 0 for k, v in text["link"].items()}
        return new

    def _nested_style(self, i: int) -> int:
        return self.d.style_idx(i)


class Comparer:
    def __init__(self, old_ad, new_ad, old_model: dict, new_model: dict, *, author: str, now: str) -> None:
        self.old_ad, self.new_ad = old_ad, new_ad
        self.om, self.nm = old_model, new_model
        self.author, self.now = author, now
        self.ph: dict[str, str] = {}
        self.sigs: dict[int, str] = {}
        self.digests: dict[tuple[int, str], str] = {}
        self.counter = 0
        self.warnings: list[str] = []
        self.formats: list[dict] = []
        self.formats_cut = False
        self.stats = {"insertedParagraphs": 0, "deletedParagraphs": 0, "modifiedParagraphs": 0, "insertedObjects": 0,
                      "deletedObjects": 0, "changes": 0, "insertedChars": 0, "deletedChars": 0}
        self.shape_cache: dict[tuple, list[str]] = {}
        track = new_model.get("track")
        if not isinstance(track, dict):
            track = TRK.empty()
            new_model["track"] = track
        track.setdefault("authors", [])
        track.setdefault("changes", [])
        self.track = track
        self.author_no = 0   # the author joins the table with the first change (a comparison without changes leaves the file alone)
        self.top = max((c["id"] for c in track["changes"]), default=0)
        self.report = Report()
        opts = {"char": True, "para": True, "style": False, "page": False}
        at = {"cs": 0, "ps": 0, "st": 0}
        self.defs = NoStyleDefinitions(new_model, old_model, opts, at, self.report)
        self.conv = OldConverter(self.defs, old_ad, new_ad.uploads, opts, at, set(), self.report, self.new_tmp, new_ad.format)
        self.conv.link_top = max((n for link in _link_dicts(new_model.get("sections")) for n in link.values()), default=0)

    # -- small helpers -------------------------------------------------------------------------------------------

    def new_tmp(self) -> str:
        self.counter += 1
        return f"cmp{self.counter}"

    def new_change(self, kind: str) -> int:
        if not self.author_no:
            known = [i for i, a in enumerate(self.track["authors"]) if a["name"] == self.author]
            if known:
                self.author_no = known[0] + 1
            else:
                self.track["authors"].append({"id": len(self.track["authors"]), "name": self.author, "mark": 1})
                self.author_no = len(self.track["authors"])
        self.top += 1
        self.track["changes"].append({"id": self.top, "type": kind, "date": self.now, "author": self.author_no, "hide": 0})
        self.stats["changes"] += 1
        return self.top

    def marker(self, name: str, tc: int, cs: int, paraend: bool = False) -> dict:
        return {"tmp": self.new_tmp(), "kind": "marker", "name": name, "tc": tc, "id": tc, "paraend": 1 if paraend else 0, "cs": cs}

    def wrap(self, seq: list, kind: str, cs: int, paraend: bool = False) -> list:
        tc = self.new_change(kind)
        word = "insert" if kind == "Insert" else "delete"
        return [self.marker(word + "Begin", tc, cs), *seq, self.marker(word + "End", tc, cs, paraend)]

    def placeholder(self, sig: str) -> str:
        ch = self.ph.get(sig)
        if ch is None:
            ch = chr(PH_BASE + len(self.ph))
            self.ph[sig] = ch
        return ch

    def digest(self, src: str, ad) -> str:
        key = (id(ad), src)
        out = self.digests.get(key)
        if out is None:
            try:
                out = hashlib.sha1(ad.binary(src)[0]).hexdigest()[:20]
            except (KeyError, EditError, ValueError):
                out = "?" + src
            self.digests[key] = out
        return out

    # -- signatures ----------------------------------------------------------------------------------------------

    def strip(self, v: Any, ad) -> Any:
        if isinstance(v, dict):
            out = {}
            for k, x in v.items():
                if k in VOLATILE:
                    continue
                if k == "lists":
                    out[k] = [[self.psig(p, ad) for p in lst["paragraphs"]] for lst in x]
                elif k == "src" and isinstance(x, str):
                    out[k] = self.digest(x, ad)
                else:
                    out[k] = self.strip(x, ad)
            return out
        if isinstance(v, list):
            return [self.strip(x, ad) for x in v]
        return v

    def ctrl_sig(self, it: dict, ad) -> str:
        got = self.sigs.get(id(it))
        if got is not None:
            return got
        kind = it["kind"]
        if kind == "table":
            cells = [((l.get("row"), l.get("col"), l.get("rowSpan"), l.get("colSpan")), tuple(self.psig(p, ad) for p in l["paragraphs"]))
                     for l in it.get("lists", ())]
            sig = "T" + json.dumps([it.get("rows"), it.get("cols"), cells], ensure_ascii=False, default=str)
        elif kind in ("footnote", "endnote"):
            sig = kind[0] + json.dumps([[self.psig(p, ad) for p in l["paragraphs"]] for l in it.get("lists", ())], ensure_ascii=False)
        else:
            sig = kind + json.dumps(self.strip(it, ad), sort_keys=True, ensure_ascii=False, default=str)
        self.sigs[id(it)] = sig
        return sig

    def psig(self, p: dict, ad) -> str:
        out = []
        for it in p["items"]:
            if "t" in it:
                out.append(it["t"])
            elif it.get("kind") in VISIBLE:
                out.append(self.placeholder(self.ctrl_sig(it, ad)))
        return "".join(out)

    def ptext(self, p: dict) -> str:
        """The words of a paragraph for the similarity (objects: the text they hold)."""
        out = []
        for it in p["items"]:
            if "t" in it:
                out.append(it["t"])
            elif it.get("kind") in VISIBLE:
                for lst in it.get("lists", ()):
                    for q in lst["paragraphs"]:
                        out.append(" " + self.ptext(q))
                if it.get("kind") != "table":
                    out.append(" ")
        return "".join(out)

    # -- the paragraphs of a list --------------------------------------------------------------------------------

    def similar(self, a: str, b: str) -> float:
        ta, tb = TOKEN.findall(a), TOKEN.findall(b)
        if not ta or not tb:
            return 0.0
        sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
        if sm.real_quick_ratio() < MIN_SIMILAR or sm.quick_ratio() < MIN_SIMILAR:
            return 0.0
        return sm.ratio()

    def pair_block(self, ob: list[dict], nb: list[dict]) -> list[tuple[str, int | None, int | None]]:
        """Monotone pairing of the old and new paragraphs of a changed block: ('mod', i, j), ('del', i, None), ('ins', None, j)."""
        n, m = len(ob), len(nb)
        ot = [self.ptext(p) for p in ob]
        nt = [self.ptext(p) for p in nb]
        if n * m > PAIR_CAP:
            pairs = []
            for k in range(max(n, m)):
                if k < n and k < m and self.similar(ot[k], nt[k]) >= MIN_SIMILAR:
                    pairs.append(("mod", k, k))
                else:
                    if k < n:
                        pairs.append(("del", k, None))
                    if k < m:
                        pairs.append(("ins", None, k))
            return pairs
        sim = [[0.0] * m for _ in range(n)]
        for i in range(n):
            for j in range(m):
                s = self.similar(ot[i], nt[j])
                sim[i][j] = s if s >= MIN_SIMILAR else 0.0
        best = [[0.0] * (m + 1) for _ in range(n + 1)]
        for i in range(n - 1, -1, -1):
            for j in range(m - 1, -1, -1):
                take = sim[i][j] + best[i + 1][j + 1] if sim[i][j] else -1.0
                best[i][j] = max(best[i + 1][j], best[i][j + 1], take)
        out: list[tuple[str, int | None, int | None]] = []
        i = j = 0
        while i < n and j < m:
            if sim[i][j] and abs(best[i][j] - (sim[i][j] + best[i + 1][j + 1])) < 1e-9:
                out.append(("mod", i, j))
                i += 1
                j += 1
            elif best[i][j] == best[i + 1][j]:
                out.append(("del", i, None))
                i += 1
            else:
                out.append(("ins", None, j))
                j += 1
        out.extend(("del", k, None) for k in range(i, n))
        out.extend(("ins", None, k) for k in range(j, m))
        return out

    def align(self, olds: list[dict], news: list[dict]) -> list[tuple[str, int | None, int | None]]:
        """The paragraphs of two lists as ('same' | 'mod' | 'del' | 'ins', old index, new index) in document order."""
        os_ = [self.psig(p, self.old_ad) for p in olds]
        ns = [self.psig(p, self.new_ad) for p in news]
        ids: dict[str, int] = {}
        a = [ids.setdefault(s, len(ids)) for s in os_]
        b = [ids.setdefault(s, len(ids)) for s in ns]
        head = 0
        limit = min(len(a), len(b))
        while head < limit and a[head] == b[head]:
            head += 1
        tail = 0
        while tail < limit - head and a[len(a) - 1 - tail] == b[len(b) - 1 - tail]:
            tail += 1
        out: list[tuple[str, int | None, int | None]] = [("same", k, k) for k in range(head)]
        ao, bo = a[head:len(a) - tail], b[head:len(b) - tail]
        if ao or bo:
            sm = difflib.SequenceMatcher(None, ao, bo, autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    out.extend(("same", head + i1 + k, head + j1 + k) for k in range(i2 - i1))
                elif tag == "delete":
                    out.extend(("del", head + k, None) for k in range(i1, i2))
                elif tag == "insert":
                    out.extend(("ins", None, head + k) for k in range(j1, j2))
                else:
                    for kind, i, j in self.pair_block(olds[head + i1:head + i2], news[head + j1:head + j2]):
                        out.append((kind, None if i is None else head + i1 + i, None if j is None else head + j1 + j))
        out.extend(("same", len(a) - tail + k, len(b) - tail + k) for k in range(tail))
        return out

    def merge_lists(self, olds: list[dict], news: list[dict], top: bool, secs: list[int] | None = None) -> list[tuple[dict, int | None]]:
        """The result paragraphs of two paragraph lists, each with the section index of its new paragraph (top level)."""
        out: list[tuple[dict, int | None]] = []
        pending: list[tuple[dict, int | None]] = []   # deleted paragraphs before the first paragraph of the new list
        head = top and bool(news) and any("t" not in it and it.get("kind") == "secd" for it in news[0]["items"])
        last_sec = secs[0] if secs else None

        def push(p: dict, sec: int | None) -> None:
            if not out and pending:
                if head:   # the first paragraph holds the section definition: it stays first
                    out.append((p, sec))
                    out.extend(pending)
                else:
                    out.extend(pending)
                    out.append((p, sec))
                pending.clear()
            else:
                out.append((p, sec))

        for kind, i, j in self.align(olds, news):
            if kind == "del":
                p = self.deleted(olds[i], top)
                if p is not None:
                    (out if out else pending).append((p, last_sec))
                continue
            sec = secs[j] if secs else None
            last_sec = sec
            if kind == "same":
                self.same_paragraph(olds[i], news[j])
            elif kind == "mod":
                self.modified(olds[i], news[j], top)
                self.stats["modifiedParagraphs"] += 1
            else:
                self.inserted(news[j])
            push(news[j], sec)
        out.extend(pending)
        return out

    # -- one paragraph -------------------------------------------------------------------------------------------

    def clone(self, op: dict) -> tuple[dict, list[Unit]]:
        """The old paragraph in the shapes of the newer document (a new paragraph) and its units (objects are converted
        when they are needed, see ``materialize``)."""
        d = self.defs
        ps = d.para_idx(op["ps"])
        st = d.style_idx(op["st"])
        ecs = d.char_idx(op["ecs"])
        units: list[Unit] = []
        for it in op["items"]:
            if "t" in it:
                cs = d.char_idx(it["cs"])
                for ch in it["t"]:
                    units.append(Unit("t", ch, cs, None, None, it["cs"]))
            elif it.get("kind") in VISIBLE:
                units.append(Unit("o", self.placeholder(self.ctrl_sig(it, self.old_ad)), d.char_idx(it["cs"]), None, it))
        para = {"tmp": self.new_tmp(), "ps": ps, "st": st, "pageBreak": False, "columnBreak": False, "ecs": ecs, "items": []}
        return para, units

    def materialize(self, units: list[Unit], top: bool) -> list[Unit]:
        """The units with their objects converted into the newer document (an object that cannot be carried over is left out)."""
        out = []
        for u in units:
            if u.kind == "o" and u.item is None:
                new = self.conv.item(u.orig, top, False, 0, [])
                if new is None:
                    self.warnings.append(f"이전 문서의 {self.object_label(u.orig)}을(를) 결과에 싣지 못했습니다.")
                    continue
                u.item = new
            out.append(u)
        return out

    def new_units(self, np: dict) -> list[Unit]:
        units: list[Unit] = []
        for it in np["items"]:
            if "t" in it:
                units.extend(Unit("t", ch, it["cs"], None, None, it["cs"]) for ch in it["t"])
            elif it.get("kind") in VISIBLE:
                units.append(Unit("o", self.placeholder(self.ctrl_sig(it, self.new_ad)), it["cs"], it))
            else:
                units.append(Unit("g", None, it.get("cs"), it))
        return units

    def deleted(self, op: dict, top: bool) -> dict | None:
        para, units = self.clone(op)
        units = self.materialize(units, top)
        if not units:
            return None
        para["items"] = pack(self.wrap(units, "Delete", units[0].cs, True))
        self.stats["deletedParagraphs"] += 1
        self.count_units("deleted", units)
        return para

    def inserted(self, np: dict) -> None:
        units = self.new_units(np)
        diff = [k for k, u in enumerate(units) if u.kind != "g"]
        if not diff:
            return
        first, last = diff[0], diff[-1]
        seq = units[first:last + 1]
        wrapped = self.wrap(seq, "Insert", units[first].cs if units[first].cs is not None else np["ecs"], True)
        np["items"] = pack(units[:first] + wrapped + units[last + 1:])
        self.stats["insertedParagraphs"] += 1
        self.stats["insertedChars"] += sum(1 for u in seq if u.kind == "t")
        self.stats["insertedObjects"] += sum(1 for u in seq if u.kind == "o")

    # -- formatting ----------------------------------------------------------------------------------------------

    def shape_diff(self, kind: str, old: dict, new: dict) -> list[str]:
        keys = CHAR_EDITABLE if kind == "char" else PARA_EDITABLE
        out = []
        for k in keys:
            if k in ("borderFill", "tabDef"):
                if bool(old.get(k)) != bool(new.get(k)):
                    out.append(k)
                continue
            a, b = old.get(k), new.get(k)
            if k == "heading":
                a = (a or {}).get("type"), (a or {}).get("level")
                b = (b or {}).get("type"), (b or {}).get("level")
            if a != b:
                out.append(k)
        return out

    @staticmethod
    def show(key: str, v: Any) -> str:
        if isinstance(v, bool):
            return "함" if v else "안 함"
        if key == "size":
            return f"{v / 100:g}pt"
        if key == "align":
            return ALIGN_NAMES.get(v, str(v))
        if key == "faces" and isinstance(v, list) and v:
            return str(v[0])
        if key in ("left", "right", "indent", "before", "after"):
            return f"{v / 100:g}pt"
        if key == "lineValue":
            return f"{v}"
        if isinstance(v, dict):
            return str(v.get("type", v))
        return "없음" if v is None else str(v)

    def describe(self, kind: str, keys: list[str], old: dict, new: dict) -> str:
        labels = CHAR_LABELS if kind == "char" else PARA_LABELS
        parts = []
        for k in keys[:4]:
            label = labels.get(k, k)
            if k in ("size", "bold", "italic", "strike", "color", "faces", "align", "left", "right", "indent", "before", "after",
                     "lineValue", "underline", "sup", "sub"):
                parts.append(f"{label} {self.show(k, old.get(k))} → {self.show(k, new.get(k))}")
            else:
                parts.append(label)
        if len(keys) > 4:
            parts.append(f"외 {len(keys) - 4}가지")
        return ", ".join(parts)

    def add_format(self, kind: str, desc: str, para: dict, text: str, off: int = 0, length: int = 0) -> None:
        if len(self.formats) >= MAX_FORMATS:
            self.formats_cut = True
            return
        self.formats.append({"kind": kind, "desc": desc, "text": text[:40], "para": para, "off": off, "len": length})

    def same_paragraph(self, op: dict, np: dict) -> None:
        """Equal text: report the paragraph and character shapes that differ."""
        self.para_format(op, np)
        ot = [it for it in op["items"] if it.get("kind") == "table"]
        nt = [it for it in np["items"] if it.get("kind") == "table"]
        if len(ot) == len(nt):
            for a, b in zip(ot, nt):
                if self.same_grid(a, b):
                    self.table_format(a, b)
        olds = [(len(it["t"]), it["cs"]) if "t" in it else (1, None) for it in op["items"] if "t" in it or it.get("kind") in VISIBLE]
        news = [(len(it["t"]), it["cs"]) if "t" in it else (1, None) for it in np["items"] if "t" in it or it.get("kind") in VISIBLE]
        i = j = 0
        io = jo = 0   # consumed in the current old / new run
        pos = 0
        while i < len(olds) and j < len(news):
            ln = min(olds[i][0] - io, news[j][0] - jo)
            oc, nc = olds[i][1], news[j][1]
            if oc is not None and nc is not None:
                keys = self.shape_cached("char", oc, nc)
                if keys:
                    text = self.text_at(np, pos, ln)
                    self.add_format("char", self.describe("char", keys, self.om["charShapes"][oc], self.nm["charShapes"][nc]) + f" ({text[:20]})",
                                    np, text, self.off16(np, pos), ln)
            pos += ln
            io += ln
            jo += ln
            if io == olds[i][0]:
                i += 1
                io = 0
            if jo == news[j][0]:
                j += 1
                jo = 0

    def shape_cached(self, kind: str, a: int, b: int) -> list[str]:
        key = (kind, a, b)
        got = self.shape_cache.get(key)
        if got is None:
            old = (self.om["charShapes"] if kind == "char" else self.om["paraShapes"])[a]
            new = (self.nm["charShapes"] if kind == "char" else self.nm["paraShapes"])[b]
            got = self.shape_diff(kind, old, new)
            self.shape_cache[key] = got
        return got

    def para_format(self, op: dict, np: dict) -> None:
        keys = self.shape_cached("para", op["ps"], np["ps"])
        if keys:
            self.add_format("para", self.describe("para", keys, self.om["paraShapes"][op["ps"]], self.nm["paraShapes"][np["ps"]]),
                            np, self.ptext(np))
        on = self.style_name(self.om, op["st"])
        nn = self.style_name(self.nm, np["st"])
        if on != nn:
            self.add_format("style", f"스타일 {on} → {nn}", np, self.ptext(np))

    @staticmethod
    def style_name(model: dict, i: int) -> str:
        styles = model.get("styles") or []
        return styles[i]["name"] if 0 <= i < len(styles) else ""

    @staticmethod
    def text_at(p: dict, pos: int, ln: int) -> str:
        s = "".join(it["t"] if "t" in it else "￼" for it in p["items"] if "t" in it or it.get("kind") in VISIBLE)
        return s[pos:pos + ln]

    @staticmethod
    def off16(p: dict, pos: int) -> int:
        """The offset (UTF-16 units, every control one) of the ``pos``-th text or visible object of a paragraph."""
        n = 0
        seen = 0
        for it in p["items"]:
            if "t" in it:
                if seen + len(it["t"]) > pos:
                    return n + u16len(it["t"][:pos - seen])
                seen += len(it["t"])
                n += u16len(it["t"])
            else:
                if it.get("kind") in VISIBLE:
                    if seen == pos:
                        return n
                    seen += 1
                n += 1
        return n

    # -- a modified paragraph ------------------------------------------------------------------------------------

    def diff_ops(self, ostr: str, nstr: str) -> list[tuple]:
        """Operations over the diff characters: ('equal'|'delete'|'insert'|'replace', i1, i2, j1, j2) and ('ctrl', i, i+1, j, j+1)."""
        ta, tb = TOKEN.findall(ostr), TOKEN.findall(nstr)
        ostart = [0]
        for t in ta:
            ostart.append(ostart[-1] + len(t))
        nstart = [0]
        for t in tb:
            nstart.append(nstart[-1] + len(t))
        sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
        ops: list[tuple] = []
        for tag, a1, a2, b1, b2 in sm.get_opcodes():
            i1, i2, j1, j2 = ostart[a1], ostart[a2], nstart[b1], nstart[b2]
            if tag == "replace":
                ops.extend(self.refine(ostr, nstr, i1, i2, j1, j2))
            else:
                ops.append((tag, i1, i2, j1, j2))
        return ops

    def refine(self, ostr: str, nstr: str, i1: int, i2: int, j1: int, j2: int) -> list[tuple]:
        oseg, nseg = ostr[i1:i2], nstr[j1:j2]
        ocs = [k for k, c in enumerate(oseg) if is_ph(c)]
        ncs = [k for k, c in enumerate(nseg) if is_ph(c)]
        if ocs and len(ocs) == len(ncs):
            out: list[tuple] = []
            ob = nb = 0
            for a, b in zip(ocs, ncs):
                out.extend(self.refine_text(oseg, nseg, i1, j1, ob, a, nb, b))
                out.append(("ctrl", i1 + a, i1 + a + 1, j1 + b, j1 + b + 1))
                ob, nb = a + 1, b + 1
            out.extend(self.refine_text(oseg, nseg, i1, j1, ob, len(oseg), nb, len(nseg)))
            return out
        return self.refine_text(oseg, nseg, i1, j1, 0, len(oseg), 0, len(nseg))

    def refine_text(self, oseg: str, nseg: str, i1: int, j1: int, a1: int, a2: int, b1: int, b2: int) -> list[tuple]:
        a, b = oseg[a1:a2], nseg[b1:b2]
        if not a and not b:
            return []
        if not a:
            return [("insert", i1 + a1, i1 + a1, j1 + b1, j1 + b2)]
        if not b:
            return [("delete", i1 + a1, i1 + a2, j1 + b1, j1 + b1)]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        if len(a) * len(b) > 4_000_000 or sm.ratio() < CHAR_REFINE:
            return [("replace", i1 + a1, i1 + a2, j1 + b1, j1 + b2)]
        raw = sm.get_opcodes()
        # an equal run of one or two characters between changes is not worth keeping apart
        merged: list[list] = []
        for k, (tag, x1, x2, y1, y2) in enumerate(raw):
            lone = tag == "equal" and 0 < k < len(raw) - 1 and x2 - x1 < 2
            if lone:
                tag = "replace"
            if merged and merged[-1][0] != "equal" and tag != "equal":
                merged[-1][2] = x2
                merged[-1][4] = y2
                merged[-1][0] = "replace"
            else:
                merged.append([tag, x1, x2, y1, y2])
        out = []
        for tag, x1, x2, y1, y2 in merged:
            if tag != "equal":
                tag = "insert" if x1 == x2 else "delete" if y1 == y2 else "replace"
            out.append((tag, i1 + a1 + x1, i1 + a1 + x2, j1 + b1 + y1, j1 + b1 + y2))
        return out

    def modified(self, op: dict, np: dict, top: bool) -> dict:
        _, ou = self.clone(op)
        nu_full = self.new_units(np)
        nfull = [k for k, u in enumerate(nu_full) if u.kind != "g"]
        nd = [nu_full[k] for k in nfull]
        ostr = "".join(u.ch for u in ou)
        nstr = "".join(u.ch for u in nd)
        self.para_format(op, np)
        out: list = []
        pos = 0

        def emit_upto(end: int) -> None:
            nonlocal pos
            out.extend(nu_full[pos:end])
            pos = max(pos, end)

        def full_start(j: int) -> int:
            return nfull[j] if j < len(nfull) else len(nu_full)

        for tag, i1, i2, j1, j2 in self.diff_ops(ostr, nstr):
            fs = full_start(j1)
            emit_upto(fs)
            if tag == "equal":
                fe = nfull[j2 - 1] + 1
                out.extend(nu_full[fs:fe])
                pos = fe
                self.equal_format(ou[i1:i2], nd[j1:j2], np, j1)
            elif tag == "ctrl":
                fe = nfull[j1] + 1
                if self.nested(ou[i1], nd[j1], top):
                    out.append(nu_full[fs])
                else:
                    self.replace_objects(out, ou[i1:i2], nu_full[fs:fe], np, top)
                pos = fe
            elif tag == "delete":
                self.delete_units(out, ou[i1:i2], top)
            else:
                fe = nfull[j2 - 1] + 1
                seq = nu_full[fs:fe]
                if tag == "replace":
                    self.delete_units(out, ou[i1:i2], top)
                out.extend(self.wrap(seq, "Insert", seq[0].cs if seq[0].cs is not None else np["ecs"]))
                self.count_units("inserted", [u for u in seq if u.kind != "g"])
                pos = fe
        emit_upto(len(nu_full))
        np["items"] = pack(out)
        return np

    def delete_units(self, out: list, units: list[Unit], top: bool) -> None:
        units = self.materialize(units, top)
        if units:
            out.extend(self.wrap(units, "Delete", units[0].cs))
            self.count_units("deleted", units)

    def count_units(self, which: str, units: list[Unit]) -> None:
        self.stats[which + "Chars"] += sum(1 for u in units if u.kind == "t")
        self.stats[which + "Objects"] += sum(1 for u in units if u.kind == "o")

    def equal_format(self, ou: list[Unit], nu: list[Unit], np: dict, base: int) -> None:
        k = 0
        n = len(ou)
        while k < n:
            a, b = ou[k], nu[k]
            if a.kind == "t" and b.kind == "t" and a.ocs != b.ocs and self.shape_cached("char", a.ocs, b.ocs):
                e = k + 1
                while e < n and ou[e].kind == "t" and nu[e].kind == "t" and ou[e].ocs == a.ocs and nu[e].ocs == b.ocs:
                    e += 1
                keys = self.shape_cached("char", a.ocs, b.ocs)
                text = "".join(u.ch for u in nu[k:e])
                self.add_format("char", self.describe("char", keys, self.om["charShapes"][a.ocs], self.nm["charShapes"][b.ocs]) + f" ({text[:20]})",
                                np, text, self.off16(np, base + k), e - k)
                k = e
            else:
                k += 1

    # -- objects -------------------------------------------------------------------------------------------------

    def same_grid(self, o: dict, n: dict) -> bool:
        if o.get("rows") != n.get("rows") or o.get("cols") != n.get("cols"):
            return False
        ol, nl = o.get("lists", ()), n.get("lists", ())
        if len(ol) != len(nl):
            return False
        return all((a.get("row"), a.get("col"), a.get("rowSpan"), a.get("colSpan")) == (b.get("row"), b.get("col"), b.get("rowSpan"), b.get("colSpan"))
                   for a, b in zip(ol, nl))

    def nested(self, ou: Unit, nu: Unit, top: bool) -> bool:
        """Compare the two objects from the inside when they are the same kind with the same grid; True when done."""
        o, n = ou.orig, nu.item
        if o is None or o.get("kind") != n.get("kind"):
            return False
        if n["kind"] == "table":
            if not self.same_grid(o, n):
                return False
            self.table_format(o, n)
        elif n["kind"] in ("footnote", "endnote"):
            if len(o.get("lists", ())) != len(n.get("lists", ())):
                return False
        else:
            return False
        for ol, nl in zip(o.get("lists", ()), n.get("lists", ())):
            nl["paragraphs"] = [p for p, _ in self.merge_lists(ol["paragraphs"], nl["paragraphs"], False)]
        return True

    def table_format(self, o: dict, n: dict) -> None:
        bits = []
        if (o.get("width"), o.get("height")) != (n.get("width"), n.get("height")):
            bits.append(f"크기 {mm(o.get('width', 0))}×{mm(o.get('height', 0))}mm → {mm(n.get('width', 0))}×{mm(n.get('height', 0))}mm")
        if any(a.get("width") != b.get("width") or a.get("height") != b.get("height") for a, b in zip(o.get("lists", ()), n.get("lists", ()))):
            bits.append("칸 크기")
        if bits and n.get("lists"):
            self.add_format("table", "표 " + ", ".join(bits), n["lists"][0]["paragraphs"][0], "표")

    def object_label(self, it: dict) -> str:
        return {"table": "표", "picture": "그림", "shape": "도형", "equation": "수식", "ole": "OLE 개체", "form": "양식 개체", "dutmal": "덧말",
                "compose": "글자 겹침", "footnote": "각주", "endnote": "미주"}.get(it.get("kind"), "개체")

    def replace_objects(self, out: list, old: list[Unit], new: list, np: dict, top: bool) -> None:
        """An object that changed in a way the comparison cannot follow from the inside: deleted and inserted."""
        o, n = old[0], new[0]
        self.delete_units(out, [o], top)
        out.extend(self.wrap([n], "Insert", n.cs if n.cs is not None else np["ecs"]))
        self.stats["insertedObjects"] += 1
        label = self.object_label(n.item)
        detail = ""
        oi, ni = o.orig, n.item
        if oi is not None and ni.get("kind") == oi.get("kind"):
            if ni["kind"] == "picture":
                same_bytes = self.digest(oi.get("src", ""), self.old_ad) == self.digest(ni.get("src", ""), self.new_ad)
                if same_bytes and (oi.get("width"), oi.get("height")) != (ni.get("width"), ni.get("height")):
                    detail = f" 크기 {mm(oi.get('width', 0))}×{mm(oi.get('height', 0))}mm → {mm(ni.get('width', 0))}×{mm(ni.get('height', 0))}mm"
                elif same_bytes:
                    detail = " 크기·위치·모양"
                else:
                    detail = " 그림 내용"
            elif ni["kind"] == "table":
                detail = f" 칸 구조 {oi.get('rows')}×{oi.get('cols')} → {ni.get('rows')}×{ni.get('cols')}"
        self.add_format("object", f"{label} 바뀜(삭제 후 삽입으로 표시){detail}", np, label)

    # -- the document --------------------------------------------------------------------------------------------

    def run(self) -> None:
        olds, news, secs = [], [], []
        for s in self.om["sections"]:
            olds.extend(s["paragraphs"])
        for si, s in enumerate(self.nm["sections"]):
            news.extend(s["paragraphs"])
            secs.extend([si] * len(s["paragraphs"]))
        merged = self.merge_lists(olds, news, True, secs)
        rebuilt: list[list[dict]] = [[] for _ in self.nm["sections"]]
        last = 0
        for p, si in merged:
            if si is None:
                si = last
            last = si
            rebuilt[si].append(p)
        for si, sec in enumerate(self.nm["sections"]):
            sec["paragraphs"] = rebuilt[si] or sec["paragraphs"]
        for key, value in self.defs.result().items():
            self.nm[key] = value


def has_marks(model: dict) -> bool:
    found = False

    def visit(paras) -> None:
        nonlocal found
        for p in paras:
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("kind") == "marker" and it.get("name") in TRK.MARK_NAMES:
                    found = True
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    for sec in model["sections"]:
        visit(sec["paragraphs"])
    return found


def locate(model: dict) -> dict[int, tuple[int, list[int]]]:
    """id(paragraph) -> (section, path): the path is [para, k, list, para, ...] where k counts the paragraph's controls."""
    out: dict[int, tuple[int, list[int]]] = {}

    def visit(paras: list[dict], sec: int, prefix: list[int]) -> None:
        for pi, p in enumerate(paras):
            out[id(p)] = (sec, prefix + [pi])
            k = 0
            for it in p["items"]:
                if "t" in it:
                    continue
                for li, lst in enumerate(it.get("lists", ())):
                    visit(lst["paragraphs"], sec, prefix + [pi, k, li])
                k += 1

    for si, sec in enumerate(model["sections"]):
        visit(sec["paragraphs"], si, [])
    return out


def check_author(author: Any) -> str:
    if not isinstance(author, str) or not author.strip():
        raise EditError("작성자 이름을 쓰세요.")
    author = author.strip()
    if len(author) > TRK.NAME_MAX or any(ord(c) < 32 or ord(c) == 127 for c in author):
        raise EditError(f"작성자 이름은 {TRK.NAME_MAX}자까지이고 제어 문자를 쓸 수 없습니다.")
    return author


def compare_documents(old_bytes: bytes, new_bytes: bytes, *, load: Callable[[bytes], Any], author: str,
                      now: str | None = None) -> dict:
    """Compare ``old_bytes`` with ``new_bytes``. Returns ``{"data": bytes (the newer document with the changes marked),
    "format", "summary", "formats", "warnings"}``; ``EditError`` when the files cannot be compared."""
    author = check_author(author)
    when = now or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_ad, new_ad = load(old_bytes), load(new_bytes)
    for label, ad in (("이전", old_ad), ("새", new_ad)):
        dist = getattr(getattr(ad, "file", None), "distribution", None)
        if dist is not None and not getattr(dist, "convert_allowed", True):
            raise EditError(f"{label} 문서는 복사·인쇄 제한이 있는 배포용 문서라 비교할 수 없습니다.")
    old_model, new_model = old_ad.export(), new_ad.export()
    for label, model in (("이전", old_model), ("새", new_model)):
        if has_marks(model):
            raise EditError(f"{label} 문서에 이미 변경 추적 표시가 있습니다. 변경 내용을 모두 적용하거나 취소한 뒤 비교하세요.")
    cmp = Comparer(old_ad, new_ad, old_model, new_model, author=author, now=when)
    cmp.run()
    where = locate(new_model)
    formats = []
    for f in cmp.formats:
        loc = where.get(id(f["para"]))
        formats.append({"kind": f["kind"], "desc": f["desc"], "text": f["text"], "off": f["off"], "len": f["len"],
                        "at": {"sec": loc[0], "path": loc[1]} if loc else None})
    new_ad.apply(new_model)
    data = new_ad.to_bytes()
    summary = dict(cmp.stats)
    summary["formats"] = len(formats)
    summary["formatsCut"] = cmp.formats_cut
    summary["author"] = author
    warnings = sorted(set(cmp.warnings))
    return {"data": data, "format": new_ad.format, "summary": summary, "formats": formats, "warnings": warnings}
