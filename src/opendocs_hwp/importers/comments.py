"""Comments of a DOCX or ODT file put where 한글 can hold a 메모 (shared by ``importers.docx`` and ``importers.odt``).

A reader leaves marks among the inline items of the model, ``ir.CommentStart(key)``, ``ir.CommentEnd(key)`` and
``Ref(key)`` (the place that points at the comment), and collects the comments by key. :func:`place` replaces the marks
with memo ranges the writer can write:

* a memo is a field, so its begin and end must be in one paragraph list: a range that leaves a table cell or a section
  is cut to its first paragraph; crossing ranges are cut so that they nest;
* 한글 has no memo in a note, header or footer: there the comment is written out as text behind the range;
* replies (and their replies) become further paragraphs of the memo they answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from ..app.memo import AUTHOR_MAX, TEXT_MAX
from ..hwp5.memo5 import BAD_AUTHOR
from ..office import ir

MAX_COMMENTS = 5000
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:T(\d{2}:\d{2})(:\d{2})?)?")


@dataclass
class Ref:
    key: str


@dataclass
class Comment:
    author: str = ""
    date: str = ""
    lines: list = field(default_factory=list)  # one str per paragraph
    parent: str | None = None  # key of the comment this one answers
    done: bool = False


def is_mark(item) -> bool:
    return isinstance(item, (ir.CommentStart, ir.CommentEnd, Ref))


def clean_author(name: str | None) -> str:
    """A name both formats can store: HWP 5.0 has no escape for / \\ ; in it."""
    name = "".join("-" if c in BAD_AUTHOR else c for c in name or "" if c >= " " and c != "\x7f" or c == "\t")
    return " ".join(name.split())[:AUTHOR_MAX].strip()


def clean_date(value: str | None) -> str:
    """The wall-clock time the file says, as the editor writes it (Word puts local time here, whatever its suffix)."""
    m = _DATE.match((value or "").strip())
    if not m:
        return ""
    day, hm, sec = m.groups()
    text = day + (f" {hm}{'' if sec in (None, ':00') else sec}" if hm else "")
    try:
        datetime.strptime(day + (" " + hm + (sec or ":00") if hm else " 00:00:00"), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    return text


@dataclass
class _Range:
    key: str
    lst: list  # the paragraph list the memo is in
    start: tuple  # (block index, item index); marks are already taken out
    end: tuple
    memo: bool  # False: a note, header or footer, where it becomes text


class _Placer:
    def __init__(self, doc: ir.Doc, comments: dict[str, Comment]) -> None:
        self.doc = doc
        self.comments = comments
        self.found: dict[str, dict] = {}  # key -> {"start" | "end" | "ref": (list, (block, item), memo allowed)}
        self.seen: set[int] = set()
        self.paragraphs: list[ir.Paragraph] = []

    def walk(self, blocks: list, memo: bool) -> None:
        if id(blocks) in self.seen:  # headers a later section inherits, a note used twice
            return
        self.seen.add(id(blocks))
        for bi, b in enumerate(blocks):
            if isinstance(b, ir.Table):
                for row in b.rows:
                    for cell in row.cells:
                        self.walk(cell.blocks, memo)
                continue
            self.paragraphs.append(b)
            out: list = []
            for it in self.lift(b.inlines):
                if not is_mark(it):
                    out.append(it)
                    if isinstance(it, ir.Note):
                        self.walk(it.blocks, False)
                    continue
                what, key = (("start", it.id) if isinstance(it, ir.CommentStart) else
                             ("end", it.id) if isinstance(it, ir.CommentEnd) else ("ref", it.key))
                self.found.setdefault(key, {}).setdefault(what, (blocks, (bi, len(out)), memo))
            b.inlines = out

    def lift(self, items: list) -> list:
        """Marks inside a hyperlink moved out of it: the two fields must not cross."""
        out: list = []
        for it in items:
            if isinstance(it, ir.Link):
                kids = self.lift(it.children)
                it.children = [k for k in kids if not is_mark(k)]
                out += [k for k in kids if is_mark(k) and not isinstance(k, ir.CommentEnd)]
                out.append(it)
                out += [k for k in kids if isinstance(k, ir.CommentEnd)]
            else:
                out.append(it)
        return out

    def threads(self) -> dict[str, list[str]]:
        """root key -> the keys of the comment and its replies, in file order."""
        roots: dict[str, str] = {}
        for key in self.comments:
            chain, seen = key, {key}
            while True:
                up = self.comments[chain].parent
                if up not in self.comments or up in seen:
                    break
                chain = up
                seen.add(up)
            roots[key] = chain
        out = {root: [root] for root in roots.values()}
        for key, root in roots.items():
            if key != root:
                out[root].append(key)
        return out

    def lines(self, keys: list[str]) -> list[str]:
        out: list[str] = []
        for i, key in enumerate(keys):
            c = self.comments[key]
            body = c.lines or [""]
            if i:
                who = " ".join(x for x in (c.author, f"({c.date})" if c.date else "") if x)
                body = [f"[답글] {who}: {body[0]}" if who else f"[답글] {body[0]}"] + body[1:]
            out += body
        total = 0
        for i, line in enumerate(out):
            if total + len(line) > TEXT_MAX:
                self.doc.warn("너무 긴 메모는 뒷부분을 잘랐습니다")
                return out[:i] + [line[:TEXT_MAX - total]]
            total += len(line)
        return out

    def place(self) -> None:
        for sec in self.doc.sections:
            self.walk(sec.blocks, True)
        for sec in self.doc.sections:
            for store in (sec.headers, sec.footers):
                for blocks in store.values():
                    self.walk(blocks, False)
        threads = self.threads()
        ranges: list[_Range] = []
        lost = cut = done = 0
        for key, keys in threads.items():
            # a reply's marks stand in for a comment whose own were lost
            marks = next((self.found[k] for k in keys if k in self.found), None)
            if marks is None:
                lost += 1
                continue
            start = marks.get("start") or marks.get("end") or marks.get("ref")
            end = marks.get("end") or marks.get("ref") or start
            if end[0] is not start[0]:
                lst, pos, memo = start
                end = (lst, (pos[0], len(lst[pos[0]].inlines)), memo)
                cut += 1
            if end[1] < start[1]:
                end = start
            done += any(self.comments[k].done for k in keys)
            ranges.append(_Range(key, start[0], start[1], end[1], start[2]))
        cut += self.nest(ranges)
        self.insert(ranges, threads)
        if lost:
            self.doc.warn(f"본문에서 자리를 찾지 못한 메모 {lost}개는 가져오지 않았습니다")
        if cut:
            self.doc.warn(f"표 칸·구역 경계를 넘거나 서로 엇갈린 메모 {cut}개는 범위를 줄였습니다")
        if done:
            self.doc.warn(f"메모 {done}개의 '해결됨' 표시는 옮기지 않았습니다")

    @staticmethod
    def nest(ranges: list[_Range]) -> int:
        cut = 0
        by_list: dict[int, list[_Range]] = {}
        for r in ranges:
            by_list.setdefault(id(r.lst), []).append(r)
        for group in by_list.values():
            stack: list[_Range] = []
            for r in sorted(group, key=lambda r: (r.start, (-r.end[0], -r.end[1]))):
                while stack and stack[-1].end <= r.start:
                    stack.pop()
                if stack and r.end > stack[-1].end:
                    r.end = stack[-1].end
                    cut += 1
                stack.append(r)
        return cut

    def insert(self, ranges: list[_Range], threads: dict) -> None:
        # per paragraph: item index -> (ends of earlier ranges, then points and starts)
        todo: dict[int, tuple] = {}
        as_text = 0

        def at(r: _Range, pos: tuple) -> list:
            p = r.lst[pos[0]]
            return todo.setdefault(id(p), (p, {}))[1].setdefault(pos[1], [])

        number = 0
        for r in sorted(ranges, key=lambda r: (r.start, (-r.end[0], -r.end[1]))):
            keys = threads[r.key]
            head = self.comments[r.key]
            lines = self.lines(keys)
            if not r.memo:
                as_text += 1
                label = f"메모({head.author})" if head.author else "메모"
                at(r, r.end).append((1, 0, ir.Text(f" [{label}: {' / '.join(x for x in lines if x)}]")))
                continue
            number += 1
            blocks = [ir.Paragraph(inlines=[ir.Text(x)] if x else []) for x in lines]
            point = r.start == r.end
            at(r, r.start).append((1, number, ir.CommentStart(number, head.author, head.date, blocks)))
            # at one place: the ends of earlier memos (inner first), then starts and points
            at(r, r.end).append((1, number, ir.CommentEnd(number)) if point else (0, -number, ir.CommentEnd(number)))
        for p, places in todo.values():
            out: list = []
            for i in range(len(p.inlines) + 1):
                out += [x[2] for x in sorted(places.get(i, ()), key=lambda x: (x[0], x[1]))]
                if i < len(p.inlines):
                    out.append(p.inlines[i])
            p.inlines = out
        if as_text:
            self.doc.warn(f"각주·머리말·꼬리말 안의 메모 {as_text}개는 메모로 넣을 수 없어 [메모: …] 글로 적었습니다")


def place(doc: ir.Doc, comments: dict[str, Comment]) -> None:
    _Placer(doc, comments).place()
