"""Damage aimed at the features of waves 7-8 (see fuzz_new.py for what they are), for the save endpoint: wrong types,
values out of range, dangling references (numbering ids, character shapes), a missing fieldEnd, a fieldEnd in
another paragraph or list, duplicate names and ids, lists of the wrong shape."""

from __future__ import annotations

import copy
import random

from fuzz_mutate import get, mutate, paths

NEW_KINDS = {"dutmal", "compose", "form", "indexMark"}
NEW_FIELDS = {"MEMO", "MAILMERGE", "CROSSREF", "DATE", "DOC_DATE", "PATH", "SUMMERY", "USER_INFO", "FORMULA"}
BAD = [None, True, 0, -1, 2**31, 2**64, 1.5, float("nan"), "", " ", "x" * 5000, "\x00", "{", "}", "a;b|c\\d",
       "😀", "\ud800", "#12", "<>&\"'", [], {}, [None], {"a": 1}, -(2**31), 10**30, "Crossref:set:", "=", "=((((((((", "$"]
NAMES = ["이름", "x", "책갈피1", "F1"]


def holders(model: dict):
    """(label, dict) of every object the new features keep in the model: new-kind items (with their dutmal/compose
    sub-dict), master pages, note shapes, numbering entries and levels, bullets, the heading of a paragraph shape."""
    out = []
    for p in paths(model):
        v = get(model, p) if p else model
        if not isinstance(v, dict):
            continue
        label = "/".join(str(x) for x in p)
        if v.get("kind") == "ole" and isinstance(v.get("video"), dict):
            out.append((label, v))
            out.append((label + "/video", v["video"]))
        elif v.get("kind") in NEW_KINDS or v.get("fieldType") in NEW_FIELDS:
            out.append((label, v))
            for sub in ("dutmal", "compose"):
                if isinstance(v.get(sub), dict):
                    out.append((label + "/" + sub, v[sub]))
        elif v.get("kind") == "shape" and v.get("dropcap"):
            out.append((label, v))
        elif "type" in v and "paragraphs" in v and "pageDuplicate" in v:
            out.append((label, v))
        elif p and p[0] in ("numberings", "bullets") and len(p) in (2, 4):
            out.append((label, v))
        elif p and p[-1] == "heading":
            out.append((label, v))
        elif p and p[-1] in ("footnote", "endnote") and "noteShapes" in p:
            out.append((label, v))
    return out


def field_end_of(model: dict, begin: dict):
    """(items list, index) of the fieldEnd belonging to ``begin`` in its paragraph (new fields: by tmp)."""
    for p in paths(model):
        v = get(model, p) if p else model
        if isinstance(v, dict) and isinstance(v.get("items"), list) and any(i is begin for i in v["items"]):
            ref = begin.get("tmp") or begin.get("c")
            for k, it in enumerate(v["items"]):
                if it.get("kind") == "fieldEnd" and it.get("begin") == ref:
                    return v["items"], k
    return None


def mutate_new(model: dict, rng: random.Random) -> tuple[dict, str]:
    """A damaged copy of ``model`` (made with the ops of fuzz_new.py): the damage hits the new controls."""
    out = copy.deepcopy(model)
    notes = []
    for _ in range(rng.choice([1, 1, 2])):
        hs = holders(out)
        if not hs:
            return mutate(out, rng)
        label, h = rng.choice(hs)
        how = rng.choice(["field", "field", "field", "delete", "fieldend", "dupname", "dangling", "kind", "list",
                          "copy"])
        if how == "field" and h:
            key = rng.choice(list(h))
            if key in ("tmp", "key", "c", "cs"):
                continue
            h[key] = copy.deepcopy(rng.choice(BAD))
            label += f".{key}={str(h[key])[:20]!r}"
        elif how == "delete" and h:
            key = rng.choice(list(h))
            del h[key]
            label += f" del .{key}"
        elif how == "fieldend" and h.get("kind") == "fieldBegin":
            found = field_end_of(out, h)
            if not found:
                continue
            items, k = found
            what = rng.choice(["remove", "move", "dup", "dangle", "earlier"])
            end = items[k]
            if what == "remove":
                del items[k]
            elif what == "dup":
                items.insert(k, copy.deepcopy(end))
            elif what == "dangle":
                end["begin"] = rng.choice(["nope", "", None, 7])
            elif what == "earlier":
                items.insert(0, items.pop(k))
            else:  # into another paragraph (or list)
                others = [get(out, pp) for pp in paths(out) if pp and pp[-1] == "items"
                          and isinstance(get(out, pp), list) and get(out, pp) is not items]
                if not others:
                    continue
                rng.choice(others).append(items.pop(k))
            label += f" fieldEnd {what}"
        elif how == "dupname" and "name" in h:
            h["name"] = rng.choice(NAMES + [x.get("name") for _, x in hs if isinstance(x.get("name"), str)])
            label += f" name={h['name']!r}"
        elif how == "dangling":
            for key in ("charShape", "id", "src", "begin", "from", "level", "base", "ps", "st"):
                if key in h:
                    h[key] = rng.choice([999, -1, 2**32, "nope"])
                    label += f" {key}={h[key]!r}"
                    break
            else:
                continue
        elif how == "kind":
            h["kind"] = rng.choice(["dutmal", "compose", "form", "indexMark", "fieldBegin", "table", "x"])
            label += f" kind={h['kind']}"
        elif how == "list":
            for key in ("lists", "paragraphs", "levels", "items"):
                if key in h:
                    h[key] = rng.choice([[], [None], {}, "x", [[]], 0])
                    label += f" {key}={h[key]!r}"
                    break
            else:
                continue
        else:  # copy: the same object twice (duplicate key, name or numbering id)
            where = [pp for pp in paths(out) if pp and get(out, pp) is h]
            if not where:
                continue
            pp = where[0]
            parent = get(out, pp[:-1])
            if isinstance(parent, list):
                parent.insert(pp[-1], copy.deepcopy(h))
                label += " duplicated"
            elif isinstance(parent, dict) and pp[0] in ("numberings", "bullets"):
                parent[str(len(parent) + 5)] = copy.deepcopy(h)
                label += " copied under a new id"
        notes.append(label)
    return out, "; ".join(notes) or "unchanged"
