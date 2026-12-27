"""Tracked changes (변경 추적) in the editor model.

The model carries ``"track": {"authors": [{id, name, mark}], "changes": [{id, type, author, date, hide}], "flags"}``:
the file's author and change tables. A change is ``type`` "Insert" or "Delete" (other kinds, if a file has them,
are carried but never made here); ``author`` is the change's ``authorID`` value as the file stores it, which is
the author's list position plus one ([관찰]: reader_writer_ChangeTrack.hwpx has one author with id 0 and
changes with authorID 1; [추정] that 한글 counts authors from 1 there).

The text of a change sits between marker items (``kind == "marker"``) of the paragraph::

    {"c": key, "cs": ..., "kind": "marker", "name": "insertBegin" | "insertEnd" | "deleteBegin" | "deleteEnd",
     "tc": <change id>, "id": <mark id>, "paraend": 0 | 1}

Both formats export their marks this way (HWPX: ``hp:insertBegin`` ... elements inside ``hp:t``; HWP 5.0: the
inline controls of hwp5/track.py). The editor appends authors and changes to the tables (ids continue the file's)
and adds new markers (no ``c``, with ``tmp``); existing entries cannot be changed. Accepting or rejecting a
change in the editor removes its markers (and the text it takes out), after which the entries nobody refers to
any more are dropped from the file on saving.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from .common import EditError

MARK_NAMES = ("insertBegin", "insertEnd", "deleteBegin", "deleteEnd")
NEW_TYPES = ("Insert", "Delete")
DATE_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
NAME_MAX = 60


def _int(value: Any, low: int = 0, high: int = 2**31 - 1) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def empty() -> dict:
    return {"authors": [], "changes": [], "flags": 56}


def mark_fields(name: str, tc: int, mark_id: int, paraend: int) -> dict:
    return {"name": name, "tc": tc, "id": mark_id, "paraend": paraend}


def marker_items(model: dict) -> list[dict]:
    """Every tracked-change marker item of the model (bodies and nested lists)."""
    out: list[dict] = []

    def visit(paragraphs: list[dict]) -> None:
        for p in paragraphs:
            for it in p["items"]:
                if "t" in it:
                    continue
                if it.get("kind") == "marker" and it.get("name") in MARK_NAMES:
                    out.append(it)
                for lst in it.get("lists", ()):
                    visit(lst["paragraphs"])

    for sec in model["sections"]:
        visit(sec["paragraphs"])
    return out


def check_tables(model: dict, have_authors: list[dict], have_changes: list[dict]) -> tuple[list[dict], list[dict], set[int]]:
    """The authors and changes the editor added (checked) and the change ids it left out, as
    (new authors, new changes, removed ids).

    The file's authors must come back unchanged and in order, new authors continue the ids from the count. The
    file's changes come back unchanged or are missing (the editor leaves out those nothing refers to any more);
    new changes have ids above all of the file's, in rising order, and one no mark refers to is not written."""
    track = model.get("track")
    if track is None:
        return [], [], set()
    if not isinstance(track, dict):
        raise EditError("track must be an object")
    authors, changes = track.get("authors", []), track.get("changes", [])
    if not isinstance(authors, list) or not isinstance(changes, list):
        raise EditError("track authors and changes must be lists")
    if len(authors) < len(have_authors):
        raise EditError("the track tables are shorter than the document's")
    for k, old in enumerate(have_authors):
        a = authors[k]
        if not isinstance(a, dict) or (a.get("id"), a.get("name")) != (old["id"], old["name"]):
            raise EditError(f"track author {k} cannot be changed")
    new_authors = []
    for k in range(len(have_authors), len(authors)):
        a = authors[k]
        name = a.get("name") if isinstance(a, dict) else None
        if (not isinstance(name, str) or not name.strip() or len(name) > NAME_MAX
                or any(ord(ch) < 32 for ch in name) or a.get("id") != k):
            raise EditError(f"bad track author {k}")
        if any(x["name"] == name for x in authors[:k]):
            raise EditError(f"track author {name!r} is already there")
        new_authors.append({"id": k, "name": name, "mark": 1})
    sent = {c.get("id"): c for c in changes if isinstance(c, dict)}
    if len(sent) != len(changes):
        raise EditError("tracked change ids must be unique")
    removed = set()
    for old in have_changes:
        c = sent.get(old["id"])
        if c is None:
            removed.add(old["id"])
        elif any(c.get(f) != old[f] for f in ("id", "type", "date", "author")):
            raise EditError(f"tracked change {old['id']} cannot be changed")
    top = max((c["id"] for c in have_changes), default=0)
    have_ids = {c["id"] for c in have_changes}
    used = {it["tc"] for it in marker_items(model) if isinstance(it.get("tc"), int)}
    new_changes = []
    for c in changes:
        if c.get("id") in have_ids:
            continue
        if _int(c.get("id"), 1, top) and c["id"] not in used:
            continue  # a change the file no longer has (nothing referred to it when it was saved), still in the editor's table
        if not _int(c.get("id"), top + 1) or (new_changes and c["id"] <= new_changes[-1]["id"]):
            raise EditError(f"bad tracked change {c.get('id')}")
        if c.get("type") not in NEW_TYPES or not isinstance(c.get("date"), str) or not DATE_RE.match(c["date"]):
            raise EditError(f"bad tracked change {c.get('id')}")
        if not _int(c.get("author"), 1, len(authors)):
            raise EditError(f"tracked change {c.get('id')} has no such author")
        new_changes.append({"id": c["id"], "type": c["type"], "date": c["date"], "author": c["author"], "hide": 0})
    return new_authors, [c for c in new_changes if c["id"] in used], removed


def check_markers(model: dict, types: dict[int, str]) -> None:
    """Markers refer to known changes of the matching type; new ones carry what the file needs.

    ``types`` maps change id -> type for the file's and the new changes."""
    for it in marker_items(model):
        name = it["name"]
        if not _int(it.get("tc"), 0) or it["tc"] not in types:
            raise EditError(f"{name} refers to the unknown tracked change {it.get('tc')!r}")
        if types[it["tc"]] != ("Insert" if name.startswith("insert") else "Delete"):
            raise EditError(f"{name} does not match the type of tracked change {it['tc']}")
        if "c" not in it:
            if not _int(it.get("id"), 0) or it.get("paraend", 0) not in (0, 1):
                raise EditError("a new tracked-change mark needs an id and paraend 0 or 1")


# -- accepting or rejecting everything (saving as HWP 5.0) --
#
# 한글 refuses an HWP 5.0 file whose FileHeader has the change-tracking bit, and we cannot write the change records
# without it [관찰], so a document with tracked changes made here is saved as its final text ("final": the deleted
# text goes) or its original text ("original": the inserted text goes). This is the Python twin of ``resolve`` in
# js/trackmodel.js with every change picked.

#: What goes with a range (REMOVABLE in js/trackmodel.js): objects and the controls that are only a place in the text.
#: A field goes only when its begin and its end both do.
REMOVABLE = ("table", "picture", "shape", "equation", "ole", "form", "dutmal", "compose", "footnote", "endnote",
             "fieldBegin", "fieldEnd", "bookmark", "indexMark", "comment")
#: What belongs to the section rather than to the text (model.js STICKY): a paragraph holding nothing else is empty.
STICKY = ("secd", "cold", "header", "footer", "pageNum", "pageHiding", "newNum")
#: Controls that take room in the text; every other one has no width (model.js zeroWidth).
_OBJECTS = ("table", "picture", "equation", "ole", "shape", "compose", "dutmal", "form")
_HIDDEN = (*STICKY, "pageOddEven", "fieldBegin", "fieldEnd", "bookmark", "marker", "indexMark", "comment", "other")
CHOICES = ("final", "original")


def _is_mark(it: dict) -> bool:
    return "t" not in it and it.get("kind") == "marker" and it.get("name") in MARK_NAMES


def _drop_last(lst: list[int], tc: int) -> bool:
    if tc not in lst:
        return False
    del lst[len(lst) - 1 - lst[::-1].index(tc)]
    return True


def _states(items: list[dict]) -> list[tuple[list[int], list[int]]]:
    """(open insert changes, open delete changes) at each item: a range that is not closed runs on, an end without a
    begin starts at the paragraph start (trackmodel.js statesOf)."""
    open_: dict[str, list[int]] = {"i": [], "d": []}
    init: dict[str, list[int]] = {"i": [], "d": []}
    for it in items:
        if not _is_mark(it):
            continue
        k = "i" if it["name"].startswith("insert") else "d"
        if it["name"].endswith("Begin"):
            open_[k].append(it["tc"])
        elif not _drop_last(open_[k], it["tc"]):
            init[k].append(it["tc"])
    ins, dele = list(init["i"]), list(init["d"])
    out = []
    for it in items:
        if _is_mark(it):
            lst = ins if it["name"].startswith("insert") else dele
            if it["name"].endswith("Begin"):
                lst.append(it["tc"])
            else:
                _drop_last(lst, it["tc"])
        out.append((list(ins), list(dele)))
    return out


def _merge(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    for it in items:
        if "t" in it:
            if not it["t"]:
                continue
            if out and "t" in out[-1] and out[-1].get("cs") == it.get("cs"):
                out[-1] = {**out[-1], "t": out[-1]["t"] + it["t"]}
                continue
        out.append(it)
    return out


def _zero_width(it: dict) -> bool:
    if "t" in it:
        return False
    return it.get("kind") in _HIDDEN or (it.get("kind") in _OBJECTS and not it.get("inline"))


def _mark_ends_paragraph(items: list[dict], word: str) -> bool:
    """Was the paragraph mark inserted or deleted (``word``)? The end of such a range carries ``paraend`` and only
    zero-width things follow it (paraMarkState in js/trackmodel.js)."""
    for it in reversed(items):
        if not _zero_width(it):
            break
        if _is_mark(it) and it["name"] == word + "End" and it.get("paraend"):
            return True
    return False


def _bare(p: dict) -> bool:
    return all("t" not in it and it.get("kind") in STICKY for it in p["items"])


def _gone(paragraphs: list[dict], mode: str) -> list[set[int]]:
    """The indices of the items resolving takes out, for each paragraph of a list."""
    gone: list[set[int]] = [set() for _ in paragraphs]
    fields: list[tuple[int, int, bool]] = []
    for pi, p in enumerate(paragraphs):
        items = p["items"]
        st = _states(items) if any(_is_mark(it) for it in items) else None
        for i, it in enumerate(items):
            if _is_mark(it):
                continue
            hit = bool(st and (st[i][1] if mode == "final" else st[i][0]))
            kind = None if "t" in it else it.get("kind")
            if kind == "fieldBegin":
                fields.append((pi, i, hit))
            elif kind == "fieldEnd":
                begin = fields.pop() if fields else None
                if hit and begin and begin[2]:
                    gone[pi].add(i)
                    gone[begin[0]].add(begin[1])
            elif hit and ("t" in it or kind in REMOVABLE):
                gone[pi].add(i)
    return gone


def _resolve_list(paragraphs: list[dict], mode: str) -> list[dict]:
    for p in paragraphs:  # nested lists (cells, text boxes, notes) are done first
        for it in p["items"]:
            if "t" not in it:
                for lst in it.get("lists", ()):
                    lst["paragraphs"] = _resolve_list(lst["paragraphs"], mode)
    gone = _gone(paragraphs, mode)
    word = "delete" if mode == "final" else "insert"
    out: list[dict] = []
    carry = None  # a paragraph whose mark went: it joins the next one
    for pi, p in enumerate(paragraphs):
        q, ends = p, False
        if gone[pi] or any(_is_mark(it) for it in p["items"]):
            ends = _mark_ends_paragraph(p["items"], word)
            q = {**p, "items": _merge([it for i, it in enumerate(p["items"])
                                       if i not in gone[pi] and not _is_mark(it)])}
        if carry is not None:
            items = _merge([*carry["items"], *q["items"]])
            q = {**q, "items": items} if _bare(carry) else {**carry, "items": items, "ecs": q.get("ecs")}
            carry = None
        if ends and pi + 1 < len(paragraphs):
            carry = q
        elif ends and _bare(q) and out:
            if q["items"]:
                out[-1] = {**out[-1], "items": _merge([*out[-1]["items"], *q["items"]])}
        else:
            out.append(q)
    return out


def has_changes(model: dict) -> bool:
    return bool(marker_items(model))


def has_new_changes(model: dict) -> bool:
    """Markers made in this session (no ``c`` key: the file has no control for them yet)."""
    return any("c" not in it for it in marker_items(model))


def resolve_all(model: dict, mode: str) -> dict:
    """A copy of ``model`` with every tracked change accepted (``mode`` "final": deleted text and objects go) or
    rejected ("original": inserted ones go); the marks are removed either way (the adapter drops the change records
    nothing refers to any more)."""
    if mode not in CHOICES:
        raise EditError("trackChanges must be 'final' or 'original'")
    out = copy.deepcopy(model)
    for sec in out["sections"]:
        sec["paragraphs"] = _resolve_list(sec["paragraphs"], mode)
    return out
