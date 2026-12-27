"""The shared walker: the editor model (``app/common.py``) -> the format-neutral tree of ``opendocs_hwp.docir``.

Why the editor model is the source of the exporters: it is one JSON shape for HWPX and HWP 5.0, it already carries the
resolved shapes (character, paragraph, border/fill, numbering, bullets, styles), and the browser sends it with the
unsaved edits, so "save as HTML" writes what is on the screen, not what is on disk. Pictures are looked up by the
``binary`` callable (the adapter's ``binary(key)``, which also knows pictures uploaded in this session).

The walker is defensive: it never trusts a field to be there or to have the right type (a model from a browser or a
fuzzed file), and a thing it does not know is skipped and counted in ``Doc.skipped``.
"""

from __future__ import annotations

import base64
import re
import copy
from typing import Any, Callable

from ..app import track as TRACK
from ..docir import (Box, Br, Cell, Doc, Equation, Image, Link, ListInfo, Note, NoteRef, Para, PLAIN, Ruby, Style,
                     Table, Text)

Binary = Callable[[str], "tuple[bytes, str]"]

MAX_DEPTH = 24
#: numbering 0 is 한글's own, which no file defines: 1. / 1.1. / 1.1.1. ... [관찰: 한글 뷰어] (js/lists.js numberingOf)
BUILTIN_NUMBERING = {"id": 0, "start": 1, "levels": [
    {"level": k, "start": 1, "numFormat": "DIGIT", "format": "".join(f"^{i}." for i in range(1, k + 1))} for k in range(1, 11)]}
TRACKED_WARNING = "변경 내용 추적 문서는 최종본으로 내보냈습니다(삭제한 내용은 빼고 넣은 내용은 남겼습니다)"
TRACKED_FAILED = "변경 내용 추적을 정리하지 못해 삭제한 내용이 결과에 들어 있을 수 있습니다"
SAFE_SCHEMES = ("http:", "https:", "mailto:", "ftp:")
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/bmp"}
_CTRL = re.compile("[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")
_MONO = re.compile(r"courier|consolas|mono|d2coding|menlo|monaco|lucida console|fira code|source code|andale", re.I)
_STYLE_LEVEL = re.compile(r"^(?:개요|Outline|제목|Heading)\s*(\d+)$", re.I)

CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
HANGUL_SYLLABLE = "가나다라마바사아자차카타파하"
CIRCLED_HANGUL_SYLLABLE = "㉮㉯㉰㉱㉲㉳㉴㉵㉶㉷㉸㉹㉺㉻"
HANGUL_JAMO = "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎ"
CIRCLED_HANGUL_JAMO = "㉠㉡㉢㉣㉤㉥㉦㉧㉨㉩㉪㉫㉬㉭"
HANGUL_PHONETIC = ["일", "이", "삼", "사", "오", "육", "칠", "팔", "구", "십"]
IDEOGRAPH = "一二三四五六七八九十"
CIRCLED_IDEOGRAPH = "㊀㊁㊂㊃㊄㊅㊆㊇㊈㊉"


#: Picture bytes a single HTML or Markdown file takes as data: URIs before repeats are left out (its own importer
#: refuses 100 MiB, counted per use).
MAX_EMBEDDED = 32 * 1024 * 1024
LEFT_OUT_REPEATS = ("되풀이되는 그림이 많아 파일이 너무 커지므로 {n}곳의 그림은 넣지 않았습니다. "
                    "그림을 '이름_files' 폴더에 따로 저장하면 모두 들어갑니다")


class DataUris:
    """The data: URIs of one HTML or Markdown file. Such a file cannot hold a picture once and show it many times, so
    a picture is encoded once and its repeats stop at ``MAX_EMBEDDED``; the first use of every picture is written."""

    def __init__(self) -> None:
        self.uris: dict[bytes, str] = {}
        self.size = 0
        self.left_out = 0

    def get(self, img: Image) -> str | None:
        uri = self.uris.get(img.data)
        if uri is None:
            uri = self.uris[img.data] = f"data:{img.mime};base64,{base64.b64encode(img.data).decode('ascii')}"
        elif self.size + len(img.data) > MAX_EMBEDDED:
            self.left_out += 1
            return None
        self.size += len(img.data)
        return uri

    def warnings(self) -> list[str]:
        return [LEFT_OUT_REPEATS.format(n=self.left_out)] if self.left_out else []


def clean(text: Any) -> str:
    """A text safe to write: control characters (but tab and newline) and lone surrogates removed."""
    return _CTRL.sub("", text) if isinstance(text, str) else ""


def roman(n: int) -> str:
    if n <= 0 or n >= 4000:
        return str(n)
    out = ""
    for value, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                       (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out += sym
            n -= value
    return out


def latin(n: int) -> str:
    s = ""
    while n > 0:
        n -= 1
        s = chr(65 + n % 26) + s
        n //= 26
    return s or "A"


def format_number(n: int, fmt: str) -> str:
    """The number as the numbering shape writes it (same table as ``formatNumber`` in js/layout.js)."""
    def cyc(chars: str) -> str:
        return chars[(n - 1) % len(chars)] if n >= 1 else str(n)

    if fmt == "CIRCLED_DIGIT":
        return CIRCLED[n - 1] if 1 <= n <= len(CIRCLED) else str(n)
    if fmt == "ROMAN_CAPITAL":
        return roman(n)
    if fmt == "ROMAN_SMALL":
        return roman(n).lower()
    if fmt == "LATIN_CAPITAL":
        return latin(n)
    if fmt == "LATIN_SMALL":
        return latin(n).lower()
    if fmt == "CIRCLED_LATIN_CAPITAL":
        return chr(0x24B6 + n - 1) if 1 <= n <= 26 else latin(n)
    if fmt == "CIRCLED_LATIN_SMALL":
        return chr(0x24D0 + n - 1) if 1 <= n <= 26 else latin(n).lower()
    if fmt == "HANGUL_SYLLABLE":
        return cyc(HANGUL_SYLLABLE)
    if fmt == "CIRCLED_HANGUL_SYLLABLE":
        return cyc(CIRCLED_HANGUL_SYLLABLE)
    if fmt == "HANGUL_JAMO":
        return cyc(HANGUL_JAMO)
    if fmt == "CIRCLED_HANGUL_JAMO":
        return cyc(CIRCLED_HANGUL_JAMO)
    if fmt == "HANGUL_PHONETIC":
        return HANGUL_PHONETIC[n - 1] if 1 <= n <= 10 else str(n)
    if fmt == "IDEOGRAPH":
        return IDEOGRAPH[n - 1] if 1 <= n <= 10 else str(n)
    if fmt == "CIRCLED_IDEOGRAPH":
        return CIRCLED_IDEOGRAPH[n - 1] if 1 <= n <= 10 else str(n)
    return str(n)


def lookup(table: Any, key: Any) -> Any:
    """``table[key]`` for a dict keyed by ints (a model straight from an adapter) or strings (after JSON); lists by index."""
    if isinstance(table, dict):
        for k in (key, str(key)):
            if k in table:
                return table[k]
        if isinstance(key, str) and key.lstrip("-").isdigit() and int(key) in table:
            return table[int(key)]
        return None
    if isinstance(table, list) and isinstance(key, int) and not isinstance(key, bool) and 0 <= key < len(table):
        return table[key]
    return None


def safe_target(target: Any) -> str | None:
    """A link target that may be written as an href: a web/mail address or an in-page anchor; anything else is None."""
    if not isinstance(target, str):
        return None
    t = clean(target).strip()
    if not t or len(t) > 2000:
        return None
    low = t.lower()
    if low.startswith(SAFE_SCHEMES) or low.startswith("#"):
        return t
    if re.match(r"^[a-z][a-z0-9+.-]*:", low) or low.startswith("//"):
        return None  # javascript:, data:, file:, ... and protocol-relative addresses
    return t if " " not in t and "\\" not in t and len(t) < 300 and re.match(r"^[\w./?=&%#:+~@,;-]+$", t) else None


def _num(value: Any, default: float = 0) -> float:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _delete_ranges(paragraphs: list) -> None:
    """Close each paragraph of a deletion that runs over several (app/track.py looks at one paragraph at a time): the
    paragraphs between the begin and the end mark are deleted as a whole."""
    ends: dict = {}
    for i, p in enumerate(paragraphs):
        for it in p["items"]:
            if "t" not in it:
                if it.get("kind") == "marker" and it.get("name") == "deleteEnd":
                    ends[it["tc"]] = i
                for lst in it.get("lists", ()):
                    _delete_ranges(lst["paragraphs"])
    carried: list = []
    for i, p in enumerate(paragraphs):
        state = list(carried)
        for it in p["items"]:
            if "t" not in it and it.get("kind") == "marker":
                if it.get("name") == "deleteBegin":
                    state.append(it["tc"])
                elif it.get("name") == "deleteEnd" and it["tc"] in state:
                    state.remove(it["tc"])
        state = [tc for tc in state if ends.get(tc, -1) > i]
        p["items"] = ([{"kind": "marker", "name": "deleteBegin", "tc": tc} for tc in carried] + p["items"]
                      + [{"kind": "marker", "name": "deleteEnd", "tc": tc, "paraend": 1} for tc in state])
        carried = state


def final_version(model: dict) -> tuple[dict, str | None]:
    """(the model with every tracked change accepted, what to tell about it): an export shows the final text, never the
    deleted one as if it were still there. A damaged model is left as it is (the walker skips what it cannot read), and
    when it had changes the warning says that deleted text may be in the result."""
    tracked = False
    try:
        tracked = TRACK.has_changes(model)
        if not tracked:
            return model, None
        out = copy.deepcopy(model)
        for sec in out["sections"]:
            _delete_ranges(sec["paragraphs"])
        return TRACK.resolve_all(out, "final"), TRACKED_WARNING
    except (KeyError, TypeError, AttributeError, RecursionError):
        return model, TRACKED_FAILED if tracked else None


class Walker:
    def __init__(self, model: dict, binary: Binary | None = None, *, headers: bool = False, numbers: bool = True) -> None:
        self.model = model if isinstance(model, dict) else {}
        self.binary = binary
        self._binaries: dict[str, tuple] = {}  # a picture used many times is read once and shared
        self.want_headers = headers
        self.numbers = numbers
        self.doc = Doc()
        m = self.model
        self.cshapes = {c.get("id", i): c for i, c in enumerate(m.get("charShapes") or []) if isinstance(c, dict)}
        self.pshapes = {c.get("id", i): c for i, c in enumerate(m.get("paraShapes") or []) if isinstance(c, dict)}
        self.styles = {s.get("id", i): s for i, s in enumerate(m.get("styles") or []) if isinstance(s, dict)}
        self.numberings = m.get("numberings") or {}
        self.bullets = m.get("bullets") or {}
        self.fills = m.get("borderFills") or {}
        base_style = self.styles.get(0) or {}
        self.base = self.cshapes.get(base_style.get("charShape", 0)) or next(iter(self.cshapes.values()), {})
        self.base_size = _num(self.base.get("size"), 1000) / 100
        self.doc.base_size = self.base_size
        faces = self.base.get("faces")
        self.doc.base_face = faces[0] if isinstance(faces, list) and faces and isinstance(faces[0], str) else ""
        self._style_cache: dict[Any, Style] = {}
        self._mono_cache: dict[Any, bool] = {}
        self.objects = {"TABLE": 0, "PICTURE": 0, "EQUATION": 0}
        self.section: dict = {}
        self.left_out = {"메모": 0, "숨은 설명": 0}
        meta = m.get("meta")
        if isinstance(meta, dict) and isinstance(meta.get("title"), str):
            self.doc.title = clean(meta["title"]).strip()

    # -- shapes -------------------------------------------------------------------------------------------------

    def style_of(self, cs: Any) -> Style:
        if cs in self._style_cache:
            return self._style_cache[cs]
        c = self.cshapes.get(cs)
        if c is None:
            out = PLAIN
        else:
            size = _num(c.get("size"), 1000) / 100
            color = c.get("color") if isinstance(c.get("color"), str) else None
            shade = c.get("shade") if isinstance(c.get("shade"), str) else None
            faces = c.get("faces") if isinstance(c.get("faces"), list) else []
            face = faces[0] if faces and isinstance(faces[0], str) else None
            base_faces = self.base.get("faces") if isinstance(self.base.get("faces"), list) else []
            out = Style(
                bold=bool(c.get("bold")), italic=bool(c.get("italic")),
                underline=c.get("underline") not in (None, "", "NONE"), strike=bool(c.get("strike")),
                sup=bool(c.get("sup")), sub=bool(c.get("sub")),
                size=round(size, 1) if abs(size - self.base_size) >= 0.05 else None,
                color=color if color and color.upper() != str(self.base.get("color", "#000000")).upper() else None,
                shade=shade if shade and shade.upper() not in ("#FFFFFF", "NONE") and re.fullmatch(r"#[0-9A-Fa-f]{6}", shade) else None,
                face=face if face and (not base_faces or base_faces[0] != face) else None)
        self._style_cache[cs] = out
        return out

    def is_mono(self, cs: Any) -> bool:
        if cs not in self._mono_cache:
            c = self.cshapes.get(cs) or {}
            faces = [f for f in (c.get("faces") or [])[:2] if isinstance(f, str)]
            self._mono_cache[cs] = bool(faces) and any(_MONO.search(f) for f in faces) and not _MONO.search(self.doc.base_face)
        return self._mono_cache[cs]

    def outline_level(self, p: dict, ps: dict) -> int:
        heading = ps.get("heading") if isinstance(ps.get("heading"), dict) else {}
        if heading.get("type") == "OUTLINE":
            return min(int(_num(heading.get("level"))) + 1, 7)
        st = self.styles.get(p.get("st"))
        if st:
            for name in (st.get("name"), st.get("engName")):
                m = _STYLE_LEVEL.match(name) if isinstance(name, str) else None
                if m:
                    return min(max(int(m.group(1)), 1), 7)
        return 0

    # -- numbering ----------------------------------------------------------------------------------------------

    def list_info(self, p: dict, ps: dict, counters: dict) -> ListInfo | None:
        h = ps.get("heading") if isinstance(ps.get("heading"), dict) else {}
        typ = h.get("type")
        if typ == "BULLET":
            b = lookup(self.bullets, h.get("id"))
            ch = clean(b.get("char")) if isinstance(b, dict) else ""
            return ListInfo(False, min(int(_num(h.get("level"))), 9), ch or "●")
        if typ not in ("NUMBER", "OUTLINE"):
            return None
        nid = self.section.get("outline") if typ == "OUTLINE" else h.get("id")
        num = lookup(self.numberings, nid) or (BUILTIN_NUMBERING if nid == 0 else None)
        levels = num.get("levels") if isinstance(num, dict) else None
        if not isinstance(levels, list) or not levels:
            return None
        level = min(int(_num(h.get("level"))), len(levels) - 1)
        head = levels[level] if isinstance(levels[level], dict) else {}
        c = counters.setdefault(str(nid), [])
        while len(c) <= level:
            c.append(None)
        c[level] = (int(_num(head.get("start"), 1)) if c[level] is None else c[level] + 1)
        del c[level + 1:]

        def shown(m: re.Match) -> str:
            lv = int(m.group(1)) - 1
            lh = levels[lv] if 0 <= lv < len(levels) and isinstance(levels[lv], dict) else None
            if lh is None:
                return ""
            n = c[lv] if lv < len(c) and c[lv] is not None else int(_num(lh.get("start"), 1))
            return format_number(n, str(lh.get("numFormat")))

        label = re.sub(r"\^(\d+)", shown, clean(head.get("format")))
        return ListInfo(True, level, label, str(head.get("numFormat") or "DIGIT"), c[level])

    # -- structure ----------------------------------------------------------------------------------------------

    def run(self) -> Doc:
        self.model, tracked = final_version(self.model)
        if tracked:
            self.doc.warnings.append(tracked)
        sections = self.model.get("sections")
        for sec in sections if isinstance(sections, list) else []:
            if not isinstance(sec, dict):
                continue
            self.section = sec
            self.doc.blocks.extend(self.blocks(sec.get("paragraphs"), {}, 0, None))
        self.doc.warnings.extend(f"{what} {n}개는 내보내지 않았습니다" for what, n in self.left_out.items() if n)
        return self.doc

    def blocks(self, paragraphs: Any, counters: dict, depth: int, note: Note | None) -> list:
        out: list = []
        if depth > MAX_DEPTH or not isinstance(paragraphs, list):
            return out
        for p in paragraphs:
            if isinstance(p, dict):
                out.extend(self.paragraph(p, counters, depth, note))
        return out

    def paragraph(self, p: dict, counters: dict, depth: int, note: Note | None) -> list:
        ps = self.pshapes.get(p.get("ps")) or {}
        heading = self.outline_level(p, ps)
        info = self.list_info(p, ps, counters)
        h = ps.get("heading") if isinstance(ps.get("heading"), dict) else {}
        line = ps.get("lineValue") if ps.get("lineType") == "PERCENT" else None

        def new_para() -> Para:
            return Para(align=ps.get("align") if isinstance(ps.get("align"), str) else None,
                        left=int(_num(ps.get("left"))), right=int(_num(ps.get("right"))), indent=int(_num(ps.get("indent"))),
                        before=int(_num(ps.get("before"))), after=int(_num(ps.get("after"))),
                        line_percent=int(line) if isinstance(line, (int, float)) and not isinstance(line, bool) else None,
                        heading=heading,
                        list=info if info is not None and (info.ordered or h.get("type") == "BULLET") else None,
                        page_break=bool(p.get("pageBreak")))

        out: list = []
        extra: list = []  # blocks that follow the text (captions)
        cur = new_para()
        first = True
        # open fields: [inlines collected, link target or None]; the bottom entry is the paragraph itself
        stack: list[list] = [[cur.inlines, None]]
        mono_runs = 0
        text_runs = 0

        def captions(it: dict) -> None:
            """A top caption goes ahead of the paragraph still being collected, any other follows it."""
            (out if self.caption_on_top(it) else extra).extend(self.captions(it, depth))

        def flush(force: bool = False) -> None:
            nonlocal cur, first, mono_runs, text_runs
            while len(stack) > 1:
                close_field()
            if cur.inlines or force:
                self._finish_code(cur, mono_runs, text_runs)
                out.append(cur)
                first = False
            cur = new_para()
            cur.page_break = False
            cur.list = None
            cur.heading = 0
            mono_runs = text_runs = 0
            stack[:] = [[cur.inlines, None]]

        def close_field() -> None:
            inl, target = stack.pop()
            if target is not None and inl:
                stack[-1][0].append(Link(target, inl))
            elif inl:
                stack[-1][0].extend(inl)

        for it in p.get("items") if isinstance(p.get("items"), list) else []:
            if not isinstance(it, dict):
                continue
            if "t" in it:
                text = clean(it["t"])
                if text:
                    stack[-1][0].append(Text(text, self.style_of(it.get("cs"))))
                    text_runs += 1
                    mono_runs += 1 if self.is_mono(it.get("cs")) and text.strip() else 0
                continue
            kind = it.get("kind")
            if kind == "fieldBegin":
                self.left_out["메모"] += it.get("fieldType") == "MEMO"
                target = safe_target(it.get("target")) if it.get("fieldType") == "HYPERLINK" else None
                stack.append([[], target])
            elif kind == "fieldEnd":
                if len(stack) > 1:
                    close_field()
            elif kind == "table":
                flush()
                t = self.table(it, depth)
                if t is not None:
                    out.append(t)
                    first = False
            elif kind in ("picture", "ole"):
                img = self.image(it)
                if img is not None:
                    stack[-1][0].append(img)
                else:
                    self.doc.skipped.append("OLE 개체" if kind == "ole" else "그림")
                captions(it)
            elif kind == "equation":
                eq = it.get("eq") if isinstance(it.get("eq"), dict) else {}
                script = clean(eq.get("script")).strip()
                if script:
                    stack[-1][0].append(Equation(script))
                captions(it)
            elif kind in ("footnote", "endnote"):
                n = Note(len(self.doc.notes) + 1, [], kind)
                self.doc.notes.append(n)
                for lst in it.get("lists") or []:
                    if isinstance(lst, dict):
                        n.blocks.extend(self.blocks(lst.get("paragraphs"), {}, depth + 1, n))
                self._trim_note(n.blocks)
                stack[-1][0].append(NoteRef(n.number))
            elif kind == "autoNum":
                label = self.auto_number(it, note)
                if label:
                    stack[-1][0].append(Text(label, self.style_of(it.get("cs"))))
            elif kind == "newNum":
                if it.get("numType") in self.objects:
                    self.objects[it["numType"]] = int(_num(it.get("number"), 1)) - 1
            elif kind == "dutmal":
                d = it.get("dutmal") if isinstance(it.get("dutmal"), dict) else {}
                if clean(d.get("main")):
                    stack[-1][0].append(Ruby(clean(d["main"]), clean(d.get("sub"))))
            elif kind == "compose":
                c = it.get("compose") if isinstance(it.get("compose"), dict) else {}
                if clean(c.get("text")):
                    stack[-1][0].append(Text(clean(c["text"]), self.style_of(it.get("cs"))))
            elif kind == "shape":
                flush()
                top = self.caption_on_top(it)
                if top:
                    out.extend(self.captions(it, depth))
                box = self.box(it, depth)
                if box is not None:
                    out.append(box)
                    first = False
                else:
                    self.doc.skipped.append("도형")
                if not top:
                    out.extend(self.captions(it, depth))
                for b in self.blocks(it.get("innerCaptions") or [], {}, depth + 1, None):  # objects in a group
                    if isinstance(b, Para):
                        b.kind = "caption"
                    out.append(b)
            elif kind in ("header", "footer"):
                if self.want_headers and depth == 0:
                    target = self.doc.headers if kind == "header" else self.doc.footers
                    if not target:
                        for lst in it.get("lists") or []:
                            if isinstance(lst, dict):
                                target.extend(self.blocks(lst.get("paragraphs"), {}, depth + 1, None))
                                break
            elif kind == "comment":
                self.left_out["숨은 설명"] += 1
            elif kind in ("secd", "cold", "pageNum", "pageHiding", "bookmark", "indexMark", "marker"):
                pass
            elif kind is not None:
                self.doc.skipped.append(str(kind))
                captions(it)
        if cur.inlines or not out:
            flush(force=True)
        out.extend(extra)
        if p.get("pageBreak") and out and isinstance(out[0], Para) and out[0].kind == "caption":
            for b in out[1:]:
                if isinstance(b, Para):
                    b.page_break = False
            out[0].page_break = True
        return out

    @staticmethod
    def _trim_note(blocks: list) -> None:
        """The note's text starts after the space 한글 leaves for the note mark."""
        for b in blocks[:1]:
            if isinstance(b, Para) and b.inlines and isinstance(b.inlines[0], Text):
                t = b.inlines[0]
                b.inlines[0] = Text(t.text.lstrip(" "), t.style)
                if not b.inlines[0].text:
                    b.inlines.pop(0)

    @staticmethod
    def _finish_code(para: Para, mono_runs: int, text_runs: int) -> None:
        if text_runs and mono_runs == text_runs and not para.heading and para.list is None:
            para.kind = "code"

    # -- controls -----------------------------------------------------------------------------------------------

    def auto_number(self, it: dict, note: Note | None) -> str:
        typ = it.get("numType")
        if typ in ("FOOTNOTE", "ENDNOTE") and note is not None:
            return ""  # the note's own mark: the exporters write their own
        if typ == "PAGE":
            return ""
        n = int(_num(it.get("number"), 1)) or 1
        if typ in self.objects:
            self.objects[typ] += 1
            n = self.objects[typ]
        return f"{clean(it.get('prefix'))}{format_number(n, str(it.get('format') or 'DIGIT'))}{clean(it.get('suffix'))}"

    @staticmethod
    def caption_on_top(it: dict) -> bool:
        cap = it.get("caption")
        return isinstance(cap, dict) and cap.get("side") == "TOP"

    def captions(self, it: dict, depth: int) -> list:
        out = []
        for lst in it.get("lists") or []:
            if isinstance(lst, dict) and lst.get("caption"):
                for b in self.blocks(lst.get("paragraphs"), {}, depth + 1, None):
                    if isinstance(b, Para):
                        b.kind = "caption"
                    out.append(b)
        return out

    def image(self, it: dict) -> Image | None:
        src = it.get("src")
        if self.binary is None or not isinstance(src, str):
            return None
        if src not in self._binaries:
            try:
                data, mime = self.binary(src)
            except Exception:  # noqa: BLE001 - a picture that cannot be found is left out, not a failed export
                return None
            self._binaries[src] = (bytes(data) if isinstance(data, bytearray) else data, mime)
        data, mime = self._binaries[src]
        mime = {"image/jpg": "image/jpeg", "image/x-ms-bmp": "image/bmp"}.get(mime, mime)
        if mime not in IMAGE_TYPES or not isinstance(data, bytes) or not data:
            return None
        w, h = it.get("width"), it.get("height")
        return Image(data, mime, int(w) if isinstance(w, (int, float)) and w > 0 else None,
                     int(h) if isinstance(h, (int, float)) and h > 0 else None)

    def box(self, it: dict, depth: int) -> Box | None:
        blocks: list = []
        for lst in it.get("lists") or []:
            if isinstance(lst, dict) and not lst.get("caption"):
                blocks.extend(self.blocks(lst.get("paragraphs"), {}, depth + 1, None))
        if not any(isinstance(b, Table) or (isinstance(b, Para) and b.inlines) for b in blocks):
            return None
        shape = it.get("shape") if isinstance(it.get("shape"), dict) else {}
        return Box(blocks, "글상자" if shape.get("type") in (None, "rect", "ellipse") else "도형")

    def sides(self, fill_id: Any) -> tuple[dict | None, str | None]:
        bf = lookup(self.fills, fill_id)
        if not isinstance(bf, dict):
            return None, None
        sides = bf.get("sides") if isinstance(bf.get("sides"), dict) else {}
        borders: dict = {}
        for name in ("left", "right", "top", "bottom"):
            s = sides.get(name)
            if isinstance(s, dict) and s.get("type") not in (None, "NONE"):
                color = s.get("color") if isinstance(s.get("color"), str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", s.get("color")) else "#000000"
                borders[name] = (str(s.get("type")), float(_num(s.get("width"), 0.12)), color)
        fill = bf.get("fill")
        if isinstance(fill, dict):
            fill = fill.get("color") or fill.get("face")
        if not (isinstance(fill, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", fill)) or fill.upper() == "#FFFFFF":
            fill = None
        return borders, fill

    def table(self, it: dict, depth: int) -> Table | None:
        if depth > MAX_DEPTH:
            return None
        rows = int(_num(it.get("rows")))
        cols = int(_num(it.get("cols")))
        lists = [lst for lst in it.get("lists") or [] if isinstance(lst, dict)]
        cell_lists = [lst for lst in lists if "row" in lst and not lst.get("caption")]
        if not cell_lists or rows < 1 or cols < 1 or rows * cols > 100_000:
            return None
        table = Table(rows, cols, width=int(_num(it.get("width"))) or None)
        table_borders, _ = self.sides(it.get("borderFill"))
        table.border = bool(table_borders)
        any_border = False
        for lst in cell_lists:
            r, c = int(_num(lst.get("row"))), int(_num(lst.get("col")))
            if not (0 <= r < rows and 0 <= c < cols):
                continue
            rs = max(1, min(int(_num(lst.get("rowSpan"), 1)), rows - r))
            cs = max(1, min(int(_num(lst.get("colSpan"), 1)), cols - c))
            borders, fill = self.sides(lst.get("borderFill"))
            any_border = any_border or bool(borders)
            table.cells.append(Cell(self.blocks(lst.get("paragraphs"), {}, depth + 1, None), r, c, rs, cs,
                                    bool(lst.get("header")), borders, fill, lst.get("vAlign") if lst.get("vAlign") in ("TOP", "CENTER", "BOTTOM") else None,
                                    int(_num(lst.get("width"))) or None))
        table.border = table.border or any_border
        if it.get("repeatHeader"):
            n = 0
            while n < rows and all(c.header for c in table.cells if c.row == n) and any(c.row == n for c in table.cells):
                n += 1
            table.header_rows = n
        table.caption = [b for b in self.captions(it, depth)]
        return table
