"""스타일 가져오기 / 내보내기 (서식 > 스타일, F6): styles of one file brought into another.

**Import.** ``import_styles(source_model, defs, ids, mode)`` takes the exported model of the other file, the editor's own
definitions (``charShapes``, ``paraShapes``, ``tabDefs``, ``borderFills``, ``numberings``, ``bullets``, ``styles``, as
the editor holds them right now) and the ids of the styles to bring in. The shapes a style points at come along through
``insertfile.Definitions``, the same matching 문서 끼워 넣기 uses: an equal shape of the editor is reused, a missing one is
appended in the form the editor itself appends new ones (``{**shape, "base": 0}``, so the next save writes it), and the
numbering or bullet a paragraph shape points at is appended as a new numbering/bullet definition (numbering.py checks it
at save time). Styles are matched **by name**:

* a name the document does not have: the style is appended (``add``), its next style is the imported style of that name
  (or, when the next style was not chosen, the document's own style of that name, else the style itself);
* a name it has: ``mode == "replace"`` gives the document's style the other file's shapes (``replace``; the editor then
  moves the paragraphs that follow the style, as in a style edit), ``mode == "skip"`` keeps it (``skip``);
* the same name with another kind (paragraph/character style) is never replaced (``skip``, with a reason), because the
  kind of a style cannot change.

The answer is ``{"defs": <the extended definitions>, "styles": <the new style list>, "actions": [...], "added": {...}}``;
nothing is kept on the server.

**Export.** ``export_styles(source_model, target_bytes, ids, mode, load=...)`` does the same the other way round on a file
read from disk: the target's model gets the extended definitions and styles, the styles that were replaced move the
target's paragraphs along, and the result is the bytes of the changed target (only what changed is written; an unchanged
part keeps its bytes). The server writes it into the file after the person confirmed (``Session.styles_export``), or into a
new empty document when no file was chosen.
"""

from __future__ import annotations

import copy
from typing import Any, Callable

from .common import EditError
from .insertfile import Definitions, Report
from .styles import MAX_STYLES, paragraphs_of

DEF_KEYS = ("charShapes", "paraShapes", "tabDefs", "borderFills", "numberings", "bullets")
MODES = ("replace", "skip")
ALIGN_LABEL = {"JUSTIFY": "양쪽", "LEFT": "왼쪽", "RIGHT": "오른쪽", "CENTER": "가운데", "DISTRIBUTE": "배분", "DISTRIBUTE_SPACE": "나눔"}
HEADING_LABEL = {"OUTLINE": "개요", "NUMBER": "문단 번호", "BULLET": "글머리표"}


def check_choice(ids: Any, mode: Any) -> tuple[list[int], str]:
    if mode not in MODES:
        raise EditError("mode must be replace or skip")
    if not isinstance(ids, list) or not ids or len(ids) > MAX_STYLES or not all(
            isinstance(i, int) and not isinstance(i, bool) and i >= 0 for i in ids):
        raise EditError("choose the styles")
    return list(dict.fromkeys(ids)), mode


def check_defs(defs: Any) -> dict:
    if not isinstance(defs, dict):
        raise EditError("the document's definitions are needed (defs)")
    for k in ("charShapes", "paraShapes"):
        if not isinstance(defs.get(k), list) or not defs[k]:
            raise EditError(f"the document's {k} are needed")
    for k in ("tabDefs", "styles"):
        if not isinstance(defs.get(k) or [], list):
            raise EditError(f"bad {k}")
    for k in ("borderFills", "numberings", "bullets"):
        if not isinstance(defs.get(k) or {}, dict):
            raise EditError(f"bad {k}")
    if not isinstance(defs.get("styles"), list) or not defs["styles"]:
        raise EditError("the document's styles are needed")
    return defs


def _pt(v: Any) -> str:
    try:
        return f"{float(v) / 100:g}pt"
    except (TypeError, ValueError):
        return "?"


def describe(model: dict) -> list[dict]:
    """The styles of a model for the import dialog: id, names, kind, next style and a short look of its shapes."""
    out = []
    shapes_p, shapes_c = model.get("paraShapes") or [], model.get("charShapes") or []
    styles = model.get("styles") or []
    for st in styles:
        if st.get("deleted"):
            continue
        ps = shapes_p[st["paraShape"]] if 0 <= st.get("paraShape", -1) < len(shapes_p) else {}
        cs = shapes_c[st["charShape"]] if 0 <= st.get("charShape", -1) < len(shapes_c) else {}
        head = (ps.get("heading") or {}).get("type", "NONE")
        para = "" if st["type"] == "CHAR" else (
            f"{ALIGN_LABEL.get(ps.get('align'), ps.get('align', ''))} · 왼쪽 {_pt(ps.get('left'))} · 들여쓰기 {_pt(ps.get('indent'))} · "
            f"줄 간격 {ps.get('lineValue')}{'%' if ps.get('lineType') == 'PERCENT' else 'pt'}")
        char = f"{(cs.get('faces') or [''])[0]} {_pt(cs.get('size'))}{' · 진하게' if cs.get('bold') else ''}{' · 기울임' if cs.get('italic') else ''} · {cs.get('color', '')}"
        nxt = styles[st["next"]]["name"] if 0 <= st.get("next", -1) < len(styles) else ""
        out.append({"id": st["id"], "name": st["name"], "engName": st.get("engName", ""), "type": st["type"], "next": nxt, "para": para,
                    "char": char, "heading": HEADING_LABEL.get(head, "")})
    return out


def import_styles(source: dict, defs: dict, ids: list[int], mode: str) -> dict:
    """The definitions of the target with the styles ``ids`` of ``source`` brought in (see the module docstring)."""
    src_styles = source.get("styles") or []
    for i in ids:
        if not (0 <= i < len(src_styles)) or src_styles[i].get("deleted"):
            raise EditError(f"the other file has no style {i}")
    report = Report()
    opts = {"char": True, "para": True, "style": True, "page": False}
    d = Definitions(defs, source, opts, {"cs": 0, "ps": 0, "st": 0}, report)
    styles = copy.deepcopy(defs["styles"])
    alive = {s["name"]: s for s in styles if not s.get("deleted")}
    plan: dict[int, dict] = {}
    next_id = len(styles)
    adds = 0
    for sid in ids:
        s = src_styles[sid]
        cur = alive.get(s["name"])
        if cur is None:
            plan[sid] = {"action": "add", "id": next_id, "name": s["name"], "type": s["type"]}
            next_id += 1
            adds += 1
        elif cur["type"] != s["type"]:
            plan[sid] = {"action": "skip", "id": cur["id"], "name": s["name"], "type": s["type"],
                         "reason": "같은 이름의 스타일이 있는데 종류(문단/글자)가 달라 건너뜀"}
        elif mode == "replace":
            plan[sid] = {"action": "replace", "id": cur["id"], "name": s["name"], "type": s["type"]}
        else:
            plan[sid] = {"action": "skip", "id": cur["id"], "name": s["name"], "type": s["type"], "reason": "같은 이름의 스타일이 있어 건너뜀"}
    if len(alive) + adds > MAX_STYLES:
        raise EditError(f"a document can have at most {MAX_STYLES} styles")
    for sid in ids:
        p = plan[sid]
        if p["action"] == "skip":
            continue
        s = src_styles[sid]
        tid = p["id"]
        nxt = s.get("next", sid)
        if nxt in plan:
            target_next = plan[nxt]["id"]
        else:
            other = src_styles[nxt] if 0 <= nxt < len(src_styles) else None
            same = alive.get(other["name"]) if other else None
            target_next = same["id"] if same and same["type"] == "PARA" else tid
        if s["type"] == "CHAR":
            target_next = tid if p["action"] == "add" else alive[s["name"]]["next"]
        entry = {"id": tid, "name": s["name"], "engName": s.get("engName") or "", "type": s["type"], "next": target_next,
                 "paraShape": d.para_idx(int(s.get("paraShape") or 0)), "charShape": d.char_idx(int(s.get("charShape") or 0))}
        if p["action"] == "add":
            styles.append(entry)
        else:
            styles[tid] = {**styles[tid], "engName": entry["engName"], "next": entry["next"], "paraShape": entry["paraShape"],
                           "charShape": entry["charShape"]}
        p["shapes"] = [entry["paraShape"], entry["charShape"]]
    result = d.result()
    result["styles"] = styles
    return {"defs": result, "styles": styles, "actions": [plan[i] for i in ids], "added": dict(d.added),
            "dropped": report.items()}


def restyle(model: dict, old: dict, new: dict, style_id: int) -> int:
    """Move the paragraphs of style ``style_id`` along when its shapes changed (as the editor does for a style edit):
    a paragraph follows when its shape is still the old style's, a run when its character shape is. Returns the count."""
    moved = 0
    if old["type"] != "PARA":
        return 0
    for p in paragraphs_of(model):
        if p.get("st") != style_id:
            continue
        if new["paraShape"] != old["paraShape"] and p["ps"] == old["paraShape"]:
            p["ps"] = new["paraShape"]
            moved += 1
        if new["charShape"] != old["charShape"]:
            for it in p["items"]:
                if it.get("cs") == old["charShape"]:
                    it["cs"] = new["charShape"]
            if p.get("ecs") == old["charShape"]:
                p["ecs"] = new["charShape"]
    return moved


def export_styles(source: dict, target_bytes: bytes, ids: list[int], mode: str, *, load: Callable[[bytes], Any]) -> dict:
    """The bytes of the target file with the styles ``ids`` of ``source`` written into it."""
    target = load(target_bytes)
    dist = getattr(getattr(target, "file", None), "distribution", None)
    if dist is not None:
        raise EditError("배포용 문서에는 스타일을 내보낼 수 없습니다.")
    model = target.export()
    res = import_styles(source, {k: model[k] for k in (*DEF_KEYS, "styles")}, ids, mode)
    old_styles = model["styles"]
    for k, v in res["defs"].items():
        model[k] = v
    model["styles"] = res["styles"]
    for act in res["actions"]:
        if act["action"] == "replace":
            restyle(model, old_styles[act["id"]], res["styles"][act["id"]], act["id"])
    target.apply(model)
    return {"data": target.to_bytes(), "actions": res["actions"], "added": res["added"]}
