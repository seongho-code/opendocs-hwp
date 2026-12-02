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
