"""Mutations of the JSON sent to /api/doc/<id>/save (see test_fuzz_malformed.py): wrong types, missing keys, huge
numbers, unknown kinds, bad tmp/key references and self-referring ones."""

from __future__ import annotations

import copy
import random

KINDS = ["table", "picture", "shape", "equation", "ole", "header", "footer", "pageNum", "footnote", "endnote",
         "autoNum", "fieldBegin", "fieldEnd", "bookmark", "comment", "newNum", "pageHiding", "pageHide", "secd",
         "cold", "marker", "other", "compose", "dutmal", "nonsense", "", None]
VALUES = [None, True, False, 0, 1, -1, 2, 255, 65535, 65536, 2**31 - 1, 2**31, 2**32, 2**63, -(2**31), 10**30, 1.5,
          -0.0, 1e308, float("nan"), float("inf"), "", "x", "0", "-1", "\x00", "a\nb", "한글", "😀", "\ud800", "a\udc00b", "#FFFFFF", "#GGGGGG",
          "x" * 70000, [], [None], [[]], [1, 2, 3], {}, {"a": 1}, {"t": "x", "cs": 0}, {"c": "x1", "cs": 0}]


def paths(node, prefix=()):
    """Every (path) of a JSON tree, containers included."""
    out = [prefix]
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "lines":
                continue
            out += paths(v, prefix + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            out += paths(v, prefix + (i,))
    return out


def get(node, path):
    for k in path:
        node = node[k]
    return node


def collect_keys(model):
    keys = set()
    for p in paths(model):
        v = get(model, p) if p else model
        if isinstance(v, dict):
            for f in ("key", "c", "tmp", "from", "begin"):
                if isinstance(v.get(f), str):
                    keys.add(v[f])
    return sorted(keys)


def mutate(model: dict, rng: random.Random) -> tuple[dict, str]:
    """A damaged copy of ``model`` and a description of the damage."""
    out = copy.deepcopy(model)
    notes = []
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        every = [p for p in paths(out) if p]
        path = rng.choice(every)
        parent = get(out, path[:-1])
        last = path[-1]
        value = get(out, path)
        keys = collect_keys(out)
        how = rng.choice(["replace", "replace", "replace", "delete", "dup", "kind", "ref", "swap", "container", "pairs",
                          "number"])
        label = "/".join(str(p) for p in path)
        if how == "delete":
            if isinstance(parent, dict):
                del parent[last]
            else:
                del parent[last]
        elif how == "dup" and isinstance(parent, list):
            parent.insert(last, copy.deepcopy(value))
        elif how == "kind":
            holder = value if isinstance(value, dict) else parent if isinstance(parent, dict) else None
            if holder is None:
                continue
            holder["kind"] = rng.choice(KINDS)
            label += f" kind={holder['kind']!r}"
        elif how == "ref":
            holder = value if isinstance(value, dict) else parent if isinstance(parent, dict) else None
            if holder is None:
                continue
            field = rng.choice(["key", "c", "tmp", "from", "begin"])
            holder[field] = rng.choice(keys + ["nope", "~x", "", "sec1", "x1", "h1", "t1"]) if keys else "nope"
            label += f" {field}={holder[field]!r}"
        elif how == "swap":
            lists = [p for p in every if isinstance(get(out, p), list)]
            a, b = rng.choice(lists), rng.choice(lists)
            la, lb = get(out, a), get(out, b)
            if la and lb:
                i, j = rng.randrange(len(la)), rng.randrange(len(lb))
                la[i], lb[j] = lb[j], la[i]
                label = f"swap {a}[{i}] <-> {b}[{j}]"
        elif how == "container":
            wrongs = [[], {}, "", 0, None, [None]]
            v = rng.choice(wrongs)
            if isinstance(parent, (dict, list)):
                parent[last] = v
        elif how == "pairs" and isinstance(value, list) and value:
            # cut a list short or repeat it
            if rng.random() < 0.5:
                del value[rng.randrange(len(value)):]
            else:
                value.extend(copy.deepcopy(value))
        elif how == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            parent[last] = rng.choice([value + 1, value - 1, -value, value * 1000, 0, 2**31, -(2**31) - 1, 2**64])
        else:
            parent[last] = copy.deepcopy(rng.choice(VALUES))
            label += f" = {str(parent[last])[:30]!r}"
        notes.append(label)
    return out, "; ".join(notes)
