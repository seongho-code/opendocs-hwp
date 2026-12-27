"""문서 끼워 넣기, second half: try the payload on a scratch copy of the document, drop what cannot be saved, and the
entry point :func:`build` the server calls (the conversion itself is in insertfile.py)."""

from __future__ import annotations

import copy
import struct
from collections import Counter
from typing import Any, Callable

from .common import EditError
from .insertfile import LABELS, OPTIONS, convert_document, count_items

SECTION_EXTRAS = (("masterPages", "바탕쪽"), ("noteShapes", "각주/미주 모양"), ("pageBorder", "쪽 테두리"),
                  ("lineNumbers", "줄 번호"))
MAX_TRIALS = 300  # of groups of controls


def _scratch_model(scratch, payload: dict, keep: bool) -> dict:
    """The model of the scratch document with the payload put at the end of its body (or as new sections)."""
    model = scratch.export()
    d = payload["defs"]
    for key in ("charShapes", "paraShapes", "tabDefs", "borderFills", "numberings", "bullets", "styles"):
        model[key] = copy.deepcopy(d[key])
    first = model["sections"][0]
    lead = [it for it in first["paragraphs"][0]["items"] if "t" not in it]
    secd = next((it for it in lead if it.get("kind") == "secd"), None)
    sections = copy.deepcopy(payload["sections"])
    if not keep:
        for s in sections:
            first["paragraphs"].extend(s["paragraphs"])
        return model
    for n, s in enumerate(sections):
        items = [{"tmp": f"trial-secd-{n}", "cs": 0, "kind": "secd", "from": secd["c"]}]
        if s.get("cols"):
            items.append({"tmp": f"trial-cold-{n}", "cs": 0, "kind": "cold", "cols": s["cols"]})
        paras = s["paragraphs"] or [{"tmp": f"trial-p-{n}", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False,
                                     "ecs": 0, "items": []}]
        paras[0]["items"] = items + paras[0]["items"]
        sec = {"tmp": f"trial-sec-{n}", "paragraphs": paras}
        for k in ("page", "tabStop", "outline", "pageStart", "pageBorder", "noteShapes", "masterPages",
                  "lineNumbers"):
            if k in s:
                sec[k] = s[k]
        model["sections"].append(sec)
    return model


def _try(make_scratch: Callable[[], Any], payload: dict, validate: Callable[[Any], list[str]]) -> str | None:
    """None when the payload applies and saves cleanly, else the reason."""
    try:
        scratch = make_scratch()
        scratch.apply(_scratch_model(scratch, payload, payload["keepPage"]))
        problems = validate(scratch)
    except (EditError, KeyError, TypeError, ValueError, IndexError, AttributeError, struct.error) as exc:
        return f"{type(exc).__name__}: {exc}"
    return "; ".join(problems[:3]) if problems else None


def _controls(paras: list[dict]):
    """(paragraph, item index) of every control that stands on its own (not a field mark or bookmark)."""
    for p in paras:
        for i, it in enumerate(p["items"]):
            if "t" not in it and it.get("kind") not in ("fieldBegin", "fieldEnd", "bookmark"):
                yield p, i


def _drop_orphan_field_ends(payload: dict) -> None:
    for s in payload["sections"]:
        begins = {it["tmp"] for p in s["paragraphs"] for it in p["items"] if "t" not in it and it.get("kind") == "fieldBegin"}
        for p in s["paragraphs"]:
            p["items"] = [it for it in p["items"] if "t" in it or it.get("kind") != "fieldEnd" or it.get("begin") in begins]
        ends = {it.get("begin") for p in s["paragraphs"] for it in p["items"] if "t" not in it and it.get("kind") == "fieldEnd"}
        for p in s["paragraphs"]:
            p["items"] = [it for it in p["items"] if "t" in it or it.get("kind") != "fieldBegin" or it["tmp"] in ends]


def _merge(dropped: list[dict], extra: Counter) -> list[dict]:
    counts: Counter = Counter({(d["what"], d["why"]): d["count"] for d in dropped})
    counts.update(extra)
    return [{"what": w, "why": y, "count": n} for (w, y), n in sorted(counts.items())]


def check_payload(payload: dict, make_scratch: Callable[[], Any], validate: Callable[[Any], list[str]]) -> None:
    """Apply the payload to scratch copies of the document; drop what cannot be saved (and say so in ``dropped``)."""
    if _try(make_scratch, payload, validate) is None:
        return
    extra: Counter = Counter()
    # 1. the section extras first: master pages and note shapes are the likeliest to be refused
    for s in payload["sections"]:
        for k, label in SECTION_EXTRAS:
            if s.get(k):
                saved = s.pop(k)
                if _try(make_scratch, payload, validate) is None:
                    extra[(label, "끼워 넣을 수 없어 빼고 끼워 넣었습니다")] += 1
                    payload["dropped"] = _merge(payload["dropped"], extra)
                    return
                s[k] = saved
    for s in payload["sections"]:
        for k, label in SECTION_EXTRAS:
            if s.pop(k, None):
                extra[(label, "끼워 넣을 수 없어 빼고 끼워 넣었습니다")] += 1
    if _try(make_scratch, payload, validate) is None:
        payload["dropped"] = _merge(payload["dropped"], extra)
        return
    # 2. the controls, each in a paragraph of its own: groups of them, and a group that fails in halves down to one
    keep = payload["keepPage"]
    bad: set[int] = set()
    tried = 0
    for s in payload["sections"]:
        shell = {k: v for k, v in s.items() if k not in ("paragraphs", "masterPages")}
        found = [(p, p["items"][i]) for p, i in _controls(s["paragraphs"])]
        groups = [found] if found else []
        while groups:
            group = groups.pop()
            tried += 1
            why = "끼워 넣을 개체가 너무 많아 확인하지 못했습니다" if tried > MAX_TRIALS else _try(make_scratch, {
                "defs": payload["defs"], "keepPage": keep, "dropped": [],
                "sections": [{**shell, "paragraphs": [{**{k: v for k, v in p.items() if k != "items"}, "items": [it]}
                                                      for p, it in group]}]}, validate)
            if why is None:
                continue
            if len(group) > 1 and tried <= MAX_TRIALS:
                half = len(group) // 2
                groups += [group[half:], group[:half]]  # the first half is next
                continue
            for _p, it in group:
                payload.setdefault("reasons", []).append(f"{it.get('kind')}: {why}")
                bad.add(id(it))
                extra[(LABELS.get(it.get("kind"), str(it.get("kind"))), "이 문서에 넣을 수 없어 빼고 끼워 넣었습니다")] += 1
        for p in s["paragraphs"]:
            p["items"] = [it for it in p["items"] if "t" in it or id(it) not in bad]
    _drop_orphan_field_ends(payload)
    if _try(make_scratch, payload, validate) is not None:
        # something none of the single controls explains: the text only
        for s in payload["sections"]:
            for p in s["paragraphs"]:
                p["items"] = [it for it in p["items"] if "t" in it]
        extra[("개체", "저장할 수 없는 내용이 있어 글만 끼워 넣었습니다")] += 1
        why = _try(make_scratch, payload, validate)
        if why is not None:
            raise EditError(f"the document cannot be inserted: {why}")
    payload["dropped"] = _merge(payload["dropped"], extra)


def check_request(req: dict) -> tuple[dict, dict, dict, set[str]]:
    options = req.get("options") or {}
    if not isinstance(options, dict):
        raise EditError("bad options")
    options = {k: bool(options.get(k, True)) for k in OPTIONS}
    at = req.get("at") or {}
    if not isinstance(at, dict) or not all(isinstance(at.get(k), int) and not isinstance(at.get(k), bool) and at[k] >= 0
                                           for k in ("cs", "ps", "st")):
        raise EditError("the shapes at the caret are needed (at: cs, ps, st)")
    defs = req.get("defs")
    if not isinstance(defs, dict) or not isinstance(defs.get("charShapes"), list) or not defs["charShapes"] \
            or not isinstance(defs.get("paraShapes"), list) or not defs["paraShapes"]:
        raise EditError("the document's definitions are needed (defs)")
    for k in ("tabDefs", "styles"):
        if not isinstance(defs.get(k) or [], list):
            raise EditError(f"bad {k}")
    for k in ("borderFills", "numberings", "bullets"):
        if not isinstance(defs.get(k) or {}, dict):
            raise EditError(f"bad {k}")
    names = req.get("bookmarks") or []
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise EditError("bad bookmark names")
    return options, at, defs, set(names)


def build(raw: bytes, req: dict, *, load: Callable[[bytes], Any], uploads, make_scratch: Callable[[], Any],
          validate: Callable[[Any], list[str]], new_tmp: Callable[[], str], name: str = "", fmt: str = "hwpx") -> dict:
    """The payload the editor inserts for the file ``raw`` (see insertfile.py)."""
    options, at, defs, names = check_request(req)
    other = load(raw)
    dist = getattr(getattr(other, "file", None), "distribution", None)
    if dist is not None and getattr(dist, "restricted", False):
        raise EditError("복사 제한이 있는 배포용 문서는 끼워 넣을 수 없습니다.")
    model = other.export()
    payload = convert_document(other, model, uploads, options=options, at=at, defs=defs, names=names, new_tmp=new_tmp, fmt=fmt)
    check_payload(payload, make_scratch, validate)
    payload["stats"] = count_items(payload["sections"])
    payload["name"] = name
    payload["format"] = other.format
    payload["sectionCount"] = len(model["sections"])
    return payload
