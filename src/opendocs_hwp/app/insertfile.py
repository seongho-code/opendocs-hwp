"""문서 끼워 넣기 (입력 > 문서 끼워 넣기, Ctrl+O in 한글): the body of another file inserted at the caret.

The server reads the other document (HWPX, HWP 5.0 or HWP 3.0) with the adapter that opens it, exports its model
and turns it into what the editor can put into its own document *in one undoable step*:

* **Definitions.** The other document's character shapes, paragraph shapes, tab definitions, border fills,
  numberings, bullets and styles are matched against the editor's own (equal ones are reused) and the missing
  ones are appended, in the form the editor itself appends new ones (``{**shape, "base": 0}``, a border fill with
  ``base``, a numbering with the next id, a style with the next id; see common.py / numbering.py / styles.py).
  The request carries the editor's current definitions and the answer carries the extended lists, so nothing
  is kept on the server and the next save writes them like any other new shape.
* **Paragraphs.** Paragraphs and controls come back in the new-control protocol (common.py): every paragraph, list
  and control has a ``tmp`` and no key. A picture is uploaded into the document's uploads (the same store as 그림
  넣기) and refers to the upload. Bookmarks whose names are taken get a suffix (``name_2``) and links to them follow.
* **Options.** 글자 모양 / 문단 모양 / 스타일 유지: when off, the top-level paragraphs and text take the shapes at
  the caret (``at``). 쪽 모양 유지: on = every section of the file becomes a new section with its own page setup,
  headers/footers, page numbers, master pages and note shapes; off = the bodies flow into the current section
  and the section-scoped parts are dropped.
* **What cannot come along** is dropped and listed in ``dropped`` (the dialog shows it). Nothing is trusted: the
  result is applied to a scratch copy of the document and saved there; a control that fails (builder refusal or
  validator error) is dropped and listed.

Request: ``{"path" | "data", "options": {char, para, style, page}, "at": {cs, ps, st}, "defs": {...},
"bookmarks": [...]}``; the editor side is static/js/insertfile.js.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets
from collections import Counter
from typing import Any, Callable

from .common import CHAR_EDITABLE, PARA_EDITABLE, BORDER_TYPES, BORDER_WIDTHS, EditError, _CHAR_CHECKS, _PARA_CHECKS, _is_color
from .common import TAB_TYPES
from . import marks as MARKS
from . import track as TRK
from .styles import MAX_STYLES

OPTIONS = ("char", "para", "style", "page")
#: Controls that belong to the page layout of a section (kept only with 쪽 모양 유지).
SECTION_KINDS_KEPT = ("header", "footer", "pageNum")
#: Kinds the editor builds (every other kind is dropped).
BUILDABLE = {"table", "picture", "shape", "equation", "ole", "form", "dutmal", "compose", "footnote", "endnote",
             "autoNum", "bookmark", "comment", "newNum", "pageHiding", "header", "footer", "pageNum", "fieldBegin",
             "fieldEnd"}
FIELD_TYPES = ("HYPERLINK", "CLICK_HERE", "MEMO")
MAX_DEPTH = 40
LABELS = {"table": "표", "picture": "그림", "shape": "도형·글상자", "equation": "수식", "ole": "OLE 개체", "form": "양식 개체",
          "dutmal": "덧말", "compose": "글자 겹침", "footnote": "각주", "endnote": "미주", "autoNum": "자동 번호",
          "bookmark": "책갈피", "comment": "숨은 설명", "newNum": "새 번호", "pageHiding": "감추기", "header": "머리말",
          "footer": "꼬리말", "pageNum": "쪽 번호", "fieldBegin": "필드", "fieldEnd": "필드", "marker": "변경 추적 표시",
          "other": "알 수 없는 개체", "indexMark": "찾아보기 표시", "cold": "단 정의", "secd": "구역 정의",
          "pageOddEven": "홀짝 조정"}


class Report:
    """What was dropped or approximated, counted by (what, why)."""

    def __init__(self) -> None:
        self.counts: Counter = Counter()

    def drop(self, what: str, why: str, n: int = 1) -> None:
        self.counts[(what, why)] += n

    def items(self) -> list[dict]:
        return [{"what": w, "why": y, "count": n} for (w, y), n in sorted(self.counts.items())]


def _sig(d: dict, keys) -> str:
    return json.dumps({k: d.get(k) for k in keys}, sort_keys=True, ensure_ascii=False)


# -- definitions ----------------------------------------------------------------------------------------------------


class Definitions:
    """The editor's definitions plus the ones the other document needs, with index maps from the other document."""

    def __init__(self, defs: dict, other: dict, options: dict, at: dict, report: Report) -> None:
        self.opt, self.at, self.report = options, at, report
        self.char: list[dict] = copy.deepcopy(defs.get("charShapes") or [])
        self.para: list[dict] = copy.deepcopy(defs.get("paraShapes") or [])
        self.tabs: list[dict] = copy.deepcopy(defs.get("tabDefs") or [])
        self.borders: dict[int, dict] = {int(k): copy.deepcopy(v) for k, v in (defs.get("borderFills") or {}).items()}
        self.nums: dict[int, dict] = {int(k): copy.deepcopy(v) for k, v in (defs.get("numberings") or {}).items()}
        self.bullets: dict[int, dict] = {int(k): copy.deepcopy(v) for k, v in (defs.get("bullets") or {}).items()}
        self.styles: list[dict] = copy.deepcopy(defs.get("styles") or [])
        self.defs_in = defs
        self.o = other
        self.o_char = other.get("charShapes") or []
        self.o_para = other.get("paraShapes") or []
        self.o_tabs = other.get("tabDefs") or []
        self.o_borders = {int(k): v for k, v in (other.get("borderFills") or {}).items()}
        self.o_nums = {int(k): v for k, v in (other.get("numberings") or {}).items()}
        self.o_bullets = {int(k): v for k, v in (other.get("bullets") or {}).items()}
        self.o_styles = other.get("styles") or []
        self.m_char: dict[int, int] = {}
        self.m_para: dict[int, int] = {}
        self.m_tab: dict[int, int] = {0: 0}
        self.m_border: dict[int, int] = {0: 0}
        self.m_num: dict[int, int] = {0: 0}
        self.m_bullet: dict[int, int] = {0: 0}
        self.m_style: dict[int, int] = {}
        self.added = Counter()
        self.lossy_fill = 0

    # border fills

    def _border_entry(self, e: dict) -> dict:
        sides = {}
        for name in ("left", "right", "top", "bottom", "diagonal"):
            s = (e.get("sides") or {}).get(name) or {}
            typ = s.get("type") if s.get("type") in BORDER_TYPES else "SOLID"
            width = s.get("width")
            if width not in BORDER_WIDTHS:
                try:
                    width = min(BORDER_WIDTHS, key=lambda w: abs(w - float(width)))
                except (TypeError, ValueError):
                    width = 0.12
            color = s.get("color") if _is_color(s.get("color")) else "#000000"
            sides[name] = {"type": typ, "width": width, "color": color}
        diag = e.get("diag") or {}
        return {"sides": sides, "fill": e.get("fill") if _is_color(e.get("fill")) else None,
                "diag": {"slash": bool(diag.get("slash")), "backSlash": bool(diag.get("backSlash"))}}

    def border(self, i: int) -> int:
        if i in self.m_border:
            return self.m_border[i]
        src = self.o_borders.get(i)
        if src is None:
            self.m_border[i] = 0
            return 0
        entry = self._border_entry(src)
        if src.get("gradient") or src.get("image"):
            self.lossy_fill += 1
        sig = json.dumps(entry, sort_keys=True)
        # the same number first: a paste between two copies of a form keeps its shape numbers
        for tid, t in sorted(self.borders.items(), key=lambda x: x[0] != i):
            if t.get("gap"):
                continue
            if json.dumps(self._border_entry(t), sort_keys=True) == sig:
                self.m_border[i] = tid
                return tid
        new_id = max(self.borders, default=0) + 1
        base = 1 if 1 in self.borders and new_id > 1 else None
        if base is None:
            self.m_border[i] = 0
            return 0
        self.borders[new_id] = {"id": new_id, "base": base, **entry}
        self.added["borderFills"] += 1
        self.m_border[i] = new_id
        return new_id

    # tab definitions

    def tab(self, i: int) -> int:
        if i in self.m_tab:
            return self.m_tab[i]
        src = self.o_tabs[i] if 0 <= i < len(self.o_tabs) else None
        if not isinstance(src, dict):
            self.m_tab[i] = 0
            return 0
        entry = {"autoLeft": bool(src.get("autoLeft")), "autoRight": bool(src.get("autoRight")),
                 "tabs": [{"pos": int(t["pos"]), "type": t["type"] if t.get("type") in TAB_TYPES else "LEFT",
                           "leader": t["leader"] if t.get("leader") in BORDER_TYPES else "NONE"}
                          for t in (src.get("tabs") or [])[:64]]}
        sig = json.dumps(entry, sort_keys=True)
        for k, t in enumerate(self.tabs):
            if isinstance(t, dict) and json.dumps({"autoLeft": bool(t.get("autoLeft")), "autoRight": bool(t.get("autoRight")),
                                                    "tabs": [{"pos": x["pos"], "type": x["type"], "leader": x["leader"]}
                                                             for x in t.get("tabs") or []]}, sort_keys=True) == sig:
                self.m_tab[i] = k
                return k
        self.tabs.append({"id": len(self.tabs), **entry})
        self.added["tabDefs"] += 1
        self.m_tab[i] = len(self.tabs) - 1
        return len(self.tabs) - 1

    # character shapes

    def _char_entry(self, s: dict) -> dict:
        e = {k: copy.deepcopy(s.get(k)) for k in CHAR_EDITABLE if k in s}
        e["borderFill"] = self.border(int(s.get("borderFill") or 0)) if s.get("borderFill") else 0
        return e

    def char_idx(self, i: int) -> int:
        """The editor's index for the other document's character shape ``i``."""
        if i in self.m_char:
            return self.m_char[i]
        if not (0 <= i < len(self.o_char)):
            self.m_char[i] = 0
            return 0
        entry = self._char_entry(self.o_char[i])
        sig = _sig(entry, CHAR_EDITABLE)
        for k, t in sorted(enumerate(self.char), key=lambda x: x[0] != i):
            if not t.get("gap") and _sig(t, CHAR_EDITABLE) == sig:
                self.m_char[i] = k
                return k
        base = self.char[0]
        for k in CHAR_EDITABLE:  # a value the editor would refuse stays what the base shape has
            if k in entry and k in _CHAR_CHECKS and not _CHAR_CHECKS[k](entry[k]):
                entry[k] = base.get(k)
        if entry.get("emboss") and entry.get("engrave"):
            entry["engrave"] = False
        new = {**{k: v for k, v in base.items() if k in CHAR_EDITABLE}, **entry, "id": len(self.char), "base": 0}
        self.char.append(new)
        self.added["charShapes"] += 1
        self.m_char[i] = len(self.char) - 1
        return len(self.char) - 1

    # numberings, bullets

    def _level_chars(self, d: dict) -> dict:
        d = copy.deepcopy(d)
        d.pop("id", None)
        for lv in d.get("levels") or []:
            if lv.get("charShape") is not None:
                lv["charShape"] = self.char_idx(lv["charShape"]) if self.opt["char"] else None
        if d.get("charShape") is not None:
            d["charShape"] = self.char_idx(d["charShape"]) if self.opt["char"] else None
        return d

    def number(self, i: int) -> int:
        if i in self.m_num:
            return self.m_num[i]
        src = self.o_nums.get(i)
        if src is None:
            self.m_num[i] = 0
            return 0
        entry = self._level_chars(src)
        sig = json.dumps(entry, sort_keys=True)
        for tid, t in self.nums.items():
            t = {k: v for k, v in t.items() if k != "id"}
            if json.dumps(t, sort_keys=True) == sig:
                self.m_num[i] = tid
                return tid
        new_id = max(self.nums, default=0) + 1
        self.nums[new_id] = {"id": new_id, **entry}
        self.added["numberings"] += 1
        self.m_num[i] = new_id
        return new_id

    def bullet(self, i: int) -> int:
        if i in self.m_bullet:
            return self.m_bullet[i]
        src = self.o_bullets.get(i)
        if src is None:
            self.m_bullet[i] = 0
            return 0
        entry = self._level_chars(src)
        if entry.get("src"):  # a picture bullet: the image would have to be copied too
            entry["src"] = None
            self.report.drop("그림 글머리표", "글머리표 문자로 바꿨습니다")
        sig = json.dumps(entry, sort_keys=True)
        for tid, t in self.bullets.items():
            t = {k: v for k, v in t.items() if k != "id"}
            if json.dumps(t, sort_keys=True) == sig:
                self.m_bullet[i] = tid
                return tid
        new_id = max(self.bullets, default=0) + 1
        self.bullets[new_id] = {"id": new_id, **entry}
        self.added["bullets"] += 1
        self.m_bullet[i] = new_id
        return new_id

    # paragraph shapes

    def _para_entry(self, s: dict) -> dict:
        e = {k: copy.deepcopy(s.get(k)) for k in PARA_EDITABLE if k in s}
        e["borderFill"] = self.border(int(s.get("borderFill") or 0)) if s.get("borderFill") else 0
        e["tabDef"] = self.tab(int(s.get("tabDef") or 0)) if s.get("tabDef") else 0
        head = dict(s.get("heading") or {"type": "NONE", "id": 0, "level": 0})
        if head.get("type") in ("NUMBER", "OUTLINE") and head.get("id"):
            head["id"] = self.number(int(head["id"]))
        elif head.get("type") == "BULLET" and head.get("id"):
            head["id"] = self.bullet(int(head["id"]))
        e["heading"] = head
        return e

    def para_idx(self, i: int) -> int:
        if i in self.m_para:
            return self.m_para[i]
        if not (0 <= i < len(self.o_para)):
            self.m_para[i] = 0
            return 0
        entry = self._para_entry(self.o_para[i])
        sig = _sig(entry, PARA_EDITABLE)
        for k, t in sorted(enumerate(self.para), key=lambda x: x[0] != i):
            if not t.get("gap") and _sig(t, PARA_EDITABLE) == sig:
                self.m_para[i] = k
                return k
        base = self.para[0]
        for k in PARA_EDITABLE:
            if k in entry and k in _PARA_CHECKS and not _PARA_CHECKS[k](entry[k]):
                entry[k] = copy.deepcopy(base.get(k))
        new = {**{k: v for k, v in base.items() if k in PARA_EDITABLE}, **entry, "id": len(self.para), "base": 0}
        self.para.append(new)
        self.added["paraShapes"] += 1
        self.m_para[i] = len(self.para) - 1
        return len(self.para) - 1

    # styles

    def style_idx(self, i: int) -> int:
        if not self.opt["style"]:
            return self.at["st"]
        if i in self.m_style:
            return self.m_style[i]
        if not (0 <= i < len(self.o_styles)):
            self.m_style[i] = self.at["st"]
            return self.m_style[i]
        src = self.o_styles[i]
        for t in self.styles:
            if not t.get("deleted") and t.get("name") == src.get("name") and t.get("type") == src.get("type"):
                self.m_style[i] = t["id"]
                return t["id"]
        if len(self.styles) >= MAX_STYLES or not src.get("name"):
            self.report.drop("스타일", "스타일 수가 한도에 이르러 끼워 넣는 자리의 스타일로 바꿨습니다")
            self.m_style[i] = self.at["st"]
            return self.m_style[i]
        new_id = len(self.styles)
        self.m_style[i] = new_id
        entry = {"id": new_id, "name": self._free_style_name(src["name"]), "engName": src.get("engName") or "", "type": src["type"], "next": new_id,
                 "paraShape": self.para_idx(int(src.get("paraShape") or 0)),
                 "charShape": self.char_idx(int(src.get("charShape") or 0))}
        self.styles.append(entry)
        nxt = int(src.get("next") or 0)
        if nxt != i:
            entry["next"] = self.style_idx(nxt)
        self.added["styles"] += 1
        return new_id

    def _free_style_name(self, name: str) -> str:
        """``name``, or ``name (2)`` ... when a style of the other kind has it: 한글 files may give a paragraph style
        and a character style one name [관찰: hwpxlib error_20250808], the editor does not make such a pair."""
        used = {t.get("name") for t in self.styles if not t.get("deleted")}
        new, n = name, 1
        while new in used:
            n += 1
            new = f"{name} ({n})"
        return new

    def result(self) -> dict:
        return {"charShapes": self.char, "paraShapes": self.para, "tabDefs": self.tabs, "borderFills": self.borders,
                "numberings": self.nums, "bullets": self.bullets, "styles": self.styles}


# -- paragraphs and controls ----------------------------------------------------------------------------------------


def _middle_color(gradient: dict) -> str:
    """One colour for a gradient: between its first and its last."""
    colors = [c for c in gradient.get("colors") or () if _is_color(c)] or ["#FFFFFF"]
    a, b = ([int(c[k:k + 2], 16) for k in (1, 3, 5)] for c in (colors[0], colors[-1]))
    return "#" + "".join(f"{(x + y) // 2:02X}" for x, y in zip(a, b))


class Converter:
    def __init__(self, defs: Definitions, other_adapter, uploads, options: dict, at: dict, taken: set[str],
                 report: Report, new_tmp: Callable[[], str], fmt: str = "hwpx") -> None:
        self.fmt = fmt
        self.d, self.adapter, self.uploads = defs, other_adapter, uploads
        self.opt, self.at, self.report, self.tmp = options, at, report, new_tmp
        self.taken = set(taken)
        self.renames: dict[str, str] = {}
        self.fields: dict[str, str] = {}  # the other document's field begin key -> the new control's tmp
        self.pictures: dict[str, str] = {}  # the other document's image id -> upload id
        self.images = {u.data: u.id for u in uploads.items.values()}
        self.oids: dict[int, int] = {}  # the other document's instance ids of drawing objects -> new ones

    # names

    def prepare(self, sections: list[dict]) -> None:
        """Choose the new names of the bookmarks whose names are taken (before anything refers to them)."""
        names: list[str] = []

        def visit(paras):
            for p in paras:
                for it in p["items"]:
                    if "t" in it:
                        continue
                    if it.get("kind") == "bookmark" and it.get("name"):
                        names.append(it["name"])
                    for lst in it.get("lists") or ():
                        visit(lst["paragraphs"])

        for s in sections:
            visit(s["paragraphs"])
        used = set(self.taken)
        for name in names:
            if name in self.renames:
                continue
            new = name
            n = 2
            while new in used:
                new = f"{name}_{n}"
                n += 1
            used.add(new)
            if new != name:
                self.renames[name] = new
        self.taken = used

    # one paragraph

    def paragraph(self, p: dict, top: bool, keep_section: bool, depth: int = 0, stack: list | None = None) -> dict:
        stack = [] if stack is None else stack
        d = self.d
        if top:
            ps = d.para_idx(p["ps"]) if self.opt["para"] else self.at["ps"]
            st = d.style_idx(p["st"])
            ecs = d.char_idx(p["ecs"]) if self.opt["char"] else self.at["cs"]
        else:
            ps, st, ecs = d.para_idx(p["ps"]), self._nested_style(p["st"]), d.char_idx(p["ecs"])
        items: list[dict] = []
        for it in p["items"]:
            new = self.item(it, top, keep_section, depth, stack)
            if new is not None:
                items.append(new)
        return {"tmp": self.tmp(), "ps": ps, "st": st, "pageBreak": bool(p.get("pageBreak")) if top else bool(p.get("pageBreak")),
                "columnBreak": bool(p.get("columnBreak")), "ecs": ecs, "items": items}

    def master_page(self, mp: dict) -> dict:
        out = {k: copy.deepcopy(v) for k, v in mp.items() if k not in ("key", "paragraphs")}
        out["tmp"] = self.tmp()
        inner: list = []
        out["paragraphs"] = [self.paragraph(q, False, False, 1, inner) for q in mp["paragraphs"]]
        return out

    def _nested_style(self, i: int) -> int:
        """Paragraphs inside a table, note or text box keep their own style even when 스타일 유지 is off for the body:
        the editor's own style of that name (or 바탕글 when there is none)."""
        saved = self.d.opt["style"]
        self.d.opt["style"] = True
        try:
            return self.d.style_idx(i)
        finally:
            self.d.opt["style"] = saved

    def cs(self, i: int, top: bool) -> int:
        return self.d.char_idx(i) if (self.opt["char"] or not top) else self.at["cs"]

    def item(self, it: dict, top: bool, keep_section: bool, depth: int, stack: list) -> dict | None:
        if "t" in it:
            return {"t": it["t"], "cs": self.cs(it["cs"], top)}
        kind = it.get("kind")
        label = LABELS.get(kind, str(kind))
        if kind in ("secd", "cold"):
            return None  # handled with the section
        if kind not in BUILDABLE:
            self.report.drop(label, "끼워 넣을 수 없는 종류입니다")
            return None
        if kind in SECTION_KINDS_KEPT and not (keep_section and top):
            self.report.drop(label, "쪽 모양을 유지하지 않아서 끼워 넣지 않았습니다")
            return None
        if depth > MAX_DEPTH:
            self.report.drop(label, "너무 깊게 들어 있습니다")
            return None
        new = {k: copy.deepcopy(v) for k, v in it.items() if k not in ("c", "ctrlId", "oid", "lines", "key")}
        new["cs"] = self.cs(it["cs"], top)
        new["tmp"] = self.tmp()
        if kind == "bookmark":
            try:
                MARKS.check_bookmark_name(it.get("name"))
            except EditError:
                self.report.drop(label, "이름이 올바르지 않아 끼워 넣지 않았습니다")
                return None
            new["name"] = self.renames.get(it.get("name"), it.get("name"))
        elif kind == "fieldBegin":
            if it.get("fieldType") not in FIELD_TYPES:
                self.report.drop("필드", f"{it.get('fieldType')} 필드는 끼워 넣을 수 없어 글만 남겼습니다")
                stack.append("")  # the matching end goes too
                return None
            if it.get("fieldType") == "HYPERLINK":
                try:
                    MARKS.check_target(it.get("target"))
                except EditError:
                    self.report.drop("하이퍼링크", "연결 대상이 올바르지 않거나 허용하지 않는 종류라 글만 남겼습니다")
                    stack.append("")
                    return None
                if it["target"].startswith("#"):
                    new["target"] = "#" + self.renames.get(it["target"][1:], it["target"][1:])
            stack.append(new["tmp"])
        elif kind == "fieldEnd":
            begin = stack.pop() if stack else ""
            if not begin:
                return None
            new["begin"] = begin
        elif kind == "picture":
            src = self.upload(it)
            if src is None:
                self.report.drop(label, "이미지 형식을 읽을 수 없습니다 (PNG·JPEG·GIF·BMP만 가능)")
                return None
            new["src"] = src
        elif kind == "ole":
            if it.get("chart"):
                new.pop("src", None)
            elif it.get("video") is not None:
                if not self.upload_video(new):
                    self.report.drop("동영상", "동영상 파일을 읽을 수 없습니다")
                    return None
            else:
                src = self.upload_object(it)
                if src is None:
                    self.report.drop(label, "OLE 개체의 내용을 읽을 수 없습니다")
                    return None
                new["src"] = src
        elif kind == "compose" and isinstance(new.get("compose"), dict):
            prs = new["compose"].get("prs")
            if isinstance(prs, list):
                new["compose"]["prs"] = [v if v == 0xFFFFFFFF else self.d.char_idx(v) for v in prs]
        elif kind == "form" and isinstance(new.get("charShape"), int):
            new["charShape"] = self.d.char_idx(new["charShape"])
        elif kind == "shape":
            if not self.scrub_shape(new):
                self.report.drop(label, "그림이나 OLE가 들어 있는 묶음 개체는 끼워 넣을 수 없습니다")
                return None
        if kind == "shape":
            self.renumber(it, new)
        if kind in ("table", "shape"):
            self.remap_borders(new)
        if "lists" in new:
            lists = []
            for lst in new["lists"]:
                nl = {k: copy.deepcopy(v) for k, v in lst.items() if k not in ("key", "paragraphs")}
                nl["tmp"] = self.tmp()
                inner: list = []  # one field stack per list: a click-here field may run over its paragraphs
                nl["paragraphs"] = [self.paragraph(q, False, False, depth + 1, inner) for q in lst["paragraphs"]]
                lists.append(nl)
            new["lists"] = lists
        return new

    def _oid(self, old: int) -> int:
        return self.oids.setdefault(old, 1_000_000 + secrets.randbelow(2_000_000_000))

    def renumber(self, old: dict, new: dict) -> None:
        """New instance ids for a drawing object and the ones in it (connect lines name their ends by them)."""
        if old.get("oid"):
            new["oid"] = self._oid(old["oid"])

        def visit(sh: dict) -> None:
            if sh.get("oid"):
                sh["oid"] = self._oid(sh["oid"])
            for child in sh.get("children") or ():
                visit(child)

        if isinstance(new.get("shape"), dict):
            visit(new["shape"])

    def link_connectors(self, sections: list[dict]) -> None:
        """Point the connect lines at the new ids; an end whose object did not come along is let go."""
        def shape(sh: dict) -> None:
            if sh.get("type") == "connectLine":
                for end in ("start", "end"):
                    ref = sh.get(end)
                    if isinstance(ref, dict) and ref.get("ref"):
                        sh[end] = {**ref, "ref": self.oids[ref["ref"]]} if ref["ref"] in self.oids else None
            for child in sh.get("children") or ():
                shape(child)

        def paragraphs(paras: list[dict]) -> None:
            for p in paras:
                for it in p["items"]:
                    if "t" in it:
                        continue
                    if isinstance(it.get("shape"), dict):
                        shape(it["shape"])
                    for lst in it.get("lists") or ():
                        paragraphs(lst["paragraphs"])

        for s in sections:
            paragraphs(s["paragraphs"])

    def upload_object(self, it: dict) -> str | None:
        src = it.get("src")
        if not isinstance(src, str):
            return None
        if src not in self.pictures:
            try:
                data = self.adapter.ole_item_bytes(src[4:] if src.startswith("ole~") else src)
                if not data:
                    return None
                self.pictures[src] = self.uploads.add_storage(data, it.get("className") or "").id
            except (KeyError, EditError, ValueError):
                return None
        return self.pictures[src]

    def upload_video(self, new: dict) -> bool:
        video = dict(new["video"])
        try:
            if video.get("type") == "local":
                if not isinstance(video.get("file"), str):  # (a file that lost its video data)
                    return False
                video["file"] = self.uploads.add_video(self.adapter.binary(video["file"])[0]).id
            poster = video.get("poster")
            video["poster"] = self.upload({"src": poster}) if poster else None
        except (KeyError, EditError, ValueError, TypeError):
            return False
        new["video"], new["src"] = video, video["poster"]
        return True

    def remap_borders(self, it: dict) -> None:
        d = self.d
        if it.get("kind") == "table":
            if it.get("borderFill"):
                it["borderFill"] = d.border(int(it["borderFill"]))
            for lst in it.get("lists") or ():
                if lst.get("borderFill"):
                    lst["borderFill"] = d.border(int(lst["borderFill"]))
                if lst.get("zones"):  # cell zones (cellzones.py) refer to border fills too
                    lst["zones"] = [[n, d.border(int(fill))] for n, fill in lst["zones"]]

    def scrub_shape(self, it: dict) -> bool:
        """False when the shape holds something that needs the other document's binary data."""
        bad = False

        def visit(sh: dict) -> None:
            nonlocal bad
            if sh.get("type") in ("pic", "ole"):
                bad = True
            fill = sh.get("fill")
            if isinstance(fill, dict) and fill.get("image"):
                fill.pop("image", None)
                self.report.drop("그림 채우기", "도형의 그림 채우기는 빼고 끼워 넣었습니다")
            if isinstance(fill, dict) and fill.get("gradient"):  # new shapes are filled with one colour (objects.py)
                self.report.drop("그러데이션 채우기", "도형의 그러데이션은 가운데 색 하나로 바꿨습니다")
                sh["fill"] = {"color": _middle_color(fill["gradient"])}
            for ch in sh.get("children") or ():
                visit(ch)

        sh = it.get("shape")
        if isinstance(sh, dict):
            visit(sh)
            sh["honorMatrix"] = True  # keep the stored box and matrix (the editor's own shapes are plain boxes)
            if sh.get("text") and sh.get("type") != "rect":
                sh.pop("text", None)
                it["lists"] = [lst for lst in it.get("lists") or () if lst.get("caption")]
                if isinstance(it.get("caption"), dict):
                    it["caption"]["list"] = 0
                self.report.drop("도형 안의 글", "글을 넣을 수 있는 것은 사각형(글상자)뿐이라 글은 빼고 끼워 넣었습니다")
        return not bad

    def upload(self, it: dict) -> str | None:
        key = it.get("src")
        if not isinstance(key, str):
            return None
        if key in self.pictures:
            return self.pictures[key]
        try:
            data, _kind = self.adapter.binary(key)
            if data in self.images:
                up_id = self.images[data]
            else:
                up = self.uploads.add(data)
                self.images[data] = up_id = up.id
        except (KeyError, EditError, ValueError):
            return None
        self.pictures[key] = up_id
        return up_id


def _first_controls(paragraph: dict) -> tuple[dict | None, dict | None]:
    secd = cold = None
    for it in paragraph["items"]:
        if "t" in it:
            break
        if it.get("kind") == "secd" and secd is None:
            secd = it
        elif it.get("kind") == "cold" and cold is None:
            cold = it
    return secd, cold


def convert_document(other_adapter, other_model: dict, uploads, *, options: dict, at: dict, defs: dict, names: set[str],
                     new_tmp: Callable[[], str], fmt: str = "hwpx") -> dict:
    """The insert payload for ``other_model`` (the export of ``other_adapter``): see the module docstring."""
    report = Report()
    if TRK.has_changes(other_model):  # the marks cannot be carried, so the text the file finally has goes in
        other_model = TRK.resolve_all(other_model, "final")
        report.drop("변경 추적 표시", "변경 내용을 모두 적용한 최종본을 끼워 넣었습니다")
    d = Definitions(defs, other_model, options, at, report)
    conv = Converter(d, other_adapter, uploads, options, at, names, report, new_tmp, fmt)
    conv.prepare(other_model["sections"])
    keep = bool(options["page"])
    sections = []
    for si, sec in enumerate(other_model["sections"]):
        paras = sec["paragraphs"]
        secd, cold = _first_controls(paras[0]) if paras else (None, None)
        stack: list = []
        out = [conv.paragraph(p, True, keep, 0, stack) for p in paras]
        if not keep and si > 0 and out:
            out[0]["pageBreak"] = True  # the other file's next section started on a new page
        s: dict[str, Any] = {"paragraphs": out}
        if keep:
            s["page"] = copy.deepcopy(sec.get("page"))
            s["tabStop"] = sec.get("tabStop", 8000)
            s["outline"] = sec.get("outline", 1)
            s["pageStart"] = 0
            if cold is not None and cold.get("cols"):
                s["cols"] = copy.deepcopy(cold["cols"])
            if sec.get("pageBorder"):
                pb = copy.deepcopy(sec["pageBorder"])
                for v in pb.values():
                    v["borderFill"] = d.border(int(v.get("borderFill") or 0)) or 0
                if any(v["borderFill"] for v in pb.values()):  # (a border fill 0 is "no border": nothing to carry)
                    s["pageBorder"] = pb
            if sec.get("noteShapes"):
                s["noteShapes"] = copy.deepcopy(sec["noteShapes"])
            if sec.get("lineNumbers"):
                s["lineNumbers"] = dict(sec["lineNumbers"])
            if sec.get("masterPages"):
                s["masterPages"] = [conv.master_page(mp) for mp in sec["masterPages"]]
        else:
            if sec.get("masterPages"):
                report.drop("바탕쪽", "쪽 모양을 유지하지 않아서 끼워 넣지 않았습니다", len(sec["masterPages"]))
            if cold is not None and (cold.get("cols") or {}).get("count", 1) > 1:
                report.drop("단 정의", "쪽 모양을 유지하지 않아서 끼워 넣지 않았습니다")
        sections.append(s)
    conv.link_connectors(sections)
    if d.lossy_fill:
        report.drop("채우기", "그러데이션·그림 채우기는 단색 또는 없음으로 바꿨습니다", d.lossy_fill)
    return {"defs": d.result(), "added": dict(d.added), "sections": sections, "dropped": report.items(),
            "keepPage": keep}


def count_items(sections: list[dict]) -> dict:
    """How many paragraphs, characters and controls the payload holds."""
    out = Counter()

    def visit(paras):
        for p in paras:
            out["paragraphs"] += 1
            for it in p["items"]:
                if "t" in it:
                    out["chars"] += len(it["t"])
                else:
                    out["controls"] += 1
                    for lst in it.get("lists") or ():
                        visit(lst["paragraphs"])

    for s in sections:
        visit(s["paragraphs"])
    return dict(out)
