"""Markdown (.md, .markdown) as an HWPX document: ``import_(data, base_dir=None, **options) -> bytes``.

A careful CommonMark subset, written for this editor (no Markdown library is used). Block structure: ATX and setext
headings (outline styles 개요 1..6), paragraphs with hard breaks (two spaces or a backslash at the line end), block
quotes (indented paragraphs, nested), bullet and ordered lists with nesting, fenced and indented code blocks (a
fixed-width face, one paragraph per line, the text untouched), thematic breaks (dropped), GFM tables with column
alignment, footnote definitions ``[^x]: text`` and link reference definitions. Inline: backslash escapes, entities,
code spans, ``*``/``_`` emphasis by the CommonMark delimiter algorithm, GFM ``~~strike~~``, links (inline, reference,
``<autolink>`` and bare ``http(s)://`` addresses), pictures, footnote references, the inline HTML that the exporter
writes (``<u> <sup> <sub> <br>``, other tags and comments are dropped, their text stays).

Pictures: ``data:`` URIs, or files inside the folder of the Markdown file (``base_dir``; relative paths only, no way out
of the folder; nothing is fetched from a network). Tabs are 4 columns. Not supported (kept as plain text): HTML blocks
other than comments, link titles, setext headings inside list items' lazy lines, tables inside lists.
"""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

from ..docir import (PLAIN, Br, Cell, Doc, Image, Link, ListInfo, Note, NoteRef, Para, Style, Table, Text, merge_runs)
from ..export.walk import safe_target
from . import MAX_CELLS, MAX_DEPTH, MAX_PARAGRAPHS, ImportFailed, check_size
from .build import MONO_FACE, build_hwpx, clean_text
from .html import Converter, Node
from .text import decode

OPTIONS: list[dict] = []

ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
HR = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
BULLET = re.compile(r"^( {0,3})([-+*])(?:([ \t]+)(.*))?$")
ORDERED = re.compile(r"^( {0,3})(\d{1,9})([.)])(?:([ \t]+)(.*))?$")
SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
TABLE_DELIM = re.compile(r"^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
FOOTDEF = re.compile(r"^ {0,3}\[\^([^\]\s]+)\]:[ \t]?(.*)$")
REFDEF = re.compile(r"^ {0,3}\[([^\]\^][^\]]*)\]:[ \t]*<?([^\s>]+)>?(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?[ \t]*$")
ESCAPABLE = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
TAG = re.compile(r"</?([A-Za-z][A-Za-z0-9-]*)(?:\s[^<>]*)?/?>")
STYLE_TAGS = {"u": "underline", "ins": "underline", "sup": "sup", "sub": "sub", "b": "bold", "strong": "bold", "i": "italic",
              "em": "italic", "s": "strike", "del": "strike", "strike": "strike"}


def expand_tabs(line: str) -> str:
    if "\t" not in line:
        return line
    out, col = [], 0
    for ch in line:
        if ch == "\t":
            n = 4 - col % 4
            out.append(" " * n)
            col += n
        else:
            out.append(ch)
            col += 1
    return "".join(out)


def expand_leading_tabs(line: str) -> str:
    if "\t" not in line:
        return line
    lead = re.match(r"[ \t]*", line).group(0)
    return expand_tabs(lead) + line[len(lead):]


def normalize_label(label: str) -> str:
    return " ".join(label.lower().split())


def is_punct(ch: str) -> bool:
    import unicodedata

    return bool(ch) and (ch in ESCAPABLE or unicodedata.category(ch).startswith(("P", "S")))


def is_space(ch: str) -> bool:
    return not ch or ch.isspace()


# -- inline ---------------------------------------------------------------------------------------------------------


class D:
    """A delimiter run (``*``, ``_`` or ``~``) waiting to be paired."""

    __slots__ = ("ch", "n", "orig", "can_open", "can_close")

    def __init__(self, ch: str, n: int, can_open: bool, can_close: bool) -> None:
        self.ch, self.n, self.orig, self.can_open, self.can_close = ch, n, n, can_open, can_close


class M:
    """A style switched on or off."""

    __slots__ = ("kind", "on")

    def __init__(self, kind: str, on: bool) -> None:
        self.kind, self.on = kind, on


class T:
    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text


class L:
    """A link: its target and the nodes inside."""

    __slots__ = ("href", "nodes")

    def __init__(self, href: str, nodes: list) -> None:
        self.href, self.nodes = href, nodes


class Pic:
    __slots__ = ("src", "alt")

    def __init__(self, src: str, alt: str) -> None:
        self.src, self.alt = src, alt


class InlineParser:
    def __init__(self, owner: "Parser") -> None:
        self.o = owner

    def parse(self, text: str) -> list:
        nodes = self.scan(text)
        return merge_runs(self.render(self.emphasis(nodes), {}))

    def scan(self, s: str) -> list:
        nodes: list = []
        buf: list[str] = []
        brackets: list[list] = []  # [index in nodes, is_image, active]
        i, n = 0, len(s)

        def flush() -> None:
            if buf:
                nodes.append(T("".join(buf)))
                buf.clear()

        while i < n:
            ch = s[i]
            if ch == "\\" and i + 1 < n:
                if s[i + 1] in ESCAPABLE:
                    buf.append(s[i + 1])
                    i += 2
                    continue
                if s[i + 1] == "\n":
                    flush()
                    nodes.append(Br())
                    i += 2
                    continue
                buf.append(ch)
                i += 1
                continue
            if ch == "\n":
                # a soft break is a space; two spaces before it make a hard break
                joined = "".join(buf)
                buf.clear()
                hard = joined.endswith("  ")
                joined = joined.rstrip(" ")
                if hard:
                    buf.append(joined)
                    flush()
                    nodes.append(Br())
                else:
                    buf.append(joined + " ")
                i += 1
                while i < n and s[i] == " ":
                    i += 1
                continue
            if ch == "`":
                m = re.match(r"`+", s[i:])
                ticks = m.group(0)
                end = re.search(r"(?<!`)" + re.escape(ticks) + r"(?!`)", s[i + len(ticks):])
                if end:
                    code = s[i + len(ticks): i + len(ticks) + end.start()].replace("\n", " ")
                    if code.strip() and code.startswith(" ") and code.endswith(" "):
                        code = code[1:-1]
                    flush()
                    nodes.append(M("code", True))
                    nodes.append(T(code))
                    nodes.append(M("code", False))
                    i += len(ticks) + end.end()
                    continue
                buf.append(ticks)
                i += len(ticks)
                continue
            if ch == "&":
                m = re.match(r"&(?:#[xX][0-9a-fA-F]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});", s[i:])
                if m:
                    buf.append(html_lib.unescape(m.group(0)))
                    i += len(m.group(0))
                    continue
            if ch == "<":
                m = re.match(r"<(https?://[^\s<>]+|[A-Za-z0-9.+_-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)>", s[i:])
                if m:
                    flush()
                    target = m.group(1)
                    href = target if re.match(r"https?://", target) else "mailto:" + target
                    nodes.append(L(href, [T(target)]))
                    i += len(m.group(0))
                    continue
                if s.startswith("<!--", i):
                    end = s.find("-->", i + 4)
                    i = n if end < 0 else end + 3
                    continue
                m = TAG.match(s, i)
                if m:
                    name = m.group(1).lower()
                    closing = s[i + 1] == "/"
                    flush()
                    if name == "br":
                        nodes.append(Br())
                    elif name in STYLE_TAGS:
                        nodes.append(M(STYLE_TAGS[name], not closing))
                    i = m.end()
                    continue
            if ch in "*_~":
                m = re.match(re.escape(ch) + "+", s[i:])
                run = m.group(0)
                before = s[i - 1] if i > 0 else ""
                after = s[i + len(run)] if i + len(run) < n else ""
                left = not is_space(after) and (not is_punct(after) or is_space(before) or is_punct(before))
                right = not is_space(before) and (not is_punct(before) or is_space(after) or is_punct(after))
                if ch == "*":
                    can_open, can_close = left, right
                elif ch == "_":
                    can_open = left and (not right or is_punct(before))
                    can_close = right and (not left or is_punct(after))
                else:
                    can_open, can_close = left, right
                    if len(run) > 2:
                        can_open = can_close = False
                flush()
                nodes.append(D(ch, len(run), can_open, can_close))
                i += len(run)
                continue
            if ch == "!" and s.startswith("![", i):
                flush()
                brackets.append([len(nodes), True, True])
                nodes.append(T("!["))
                i += 2
                continue
            if ch == "[":
                m = re.match(r"\[\^([^\]\s]+)\]", s[i:])
                if m and normalize_label(m.group(1)) in self.o.footnotes:
                    flush()
                    nodes.append(self.o.note_ref(normalize_label(m.group(1))))
                    i += len(m.group(0))
                    continue
                flush()
                brackets.append([len(nodes), False, True])
                nodes.append(T("["))
                i += 1
                continue
            if ch == "]":
                flush()
                if not brackets:
                    buf.append("]")
                    i += 1
                    continue
                opener = brackets.pop()
                start, is_image, active = opener
                if not active and not is_image:
                    nodes.append(T("]"))
                    i += 1
                    continue
                inner_text = None
                dest = None
                j = i + 1
                if j < n and s[j] == "(":
                    parsed = self.link_dest(s, j)
                    if parsed is not None:
                        dest, j = parsed
                if dest is None:
                    label = None
                    if s.startswith("[", j):
                        end = s.find("]", j)
                        if end > j + 1:
                            label, j2 = s[j + 1: end], end + 1
                        elif end == j + 1:
                            label, j2 = "", end + 1
                    else:
                        label, j2 = "", j
                    raw = self.plain_of(nodes[start + 1:]) if label in ("", None) else label
                    ref = self.o.refs.get(normalize_label(raw)) if label is not None else None
                    if ref is not None:
                        dest, j = ref, j2
                if dest is None:
                    nodes.append(T("]"))
                    i += 1
                    continue
                inner = nodes[start + 1:]
                del nodes[start:]
                if is_image:
                    nodes.append(Pic(dest, self.plain_of(inner)))
                else:
                    nodes.append(L(dest, self.emphasis(inner)))
                    for b in brackets:  # a link never holds another link
                        if not b[1]:
                            b[2] = False
                i = j
                continue
            if ch in "hw" and (s.startswith(("http://", "https://", "www."), i)) and (i == 0 or not s[i - 1].isalnum()):
                m = re.match(r"(?:https?://|www\.)[^\s<]+", s[i:])
                url = m.group(0)
                while url and url[-1] in "?!.,:*_~'\"" or url.endswith(")") and url.count(")") > url.count("("):
                    url = url[:-1]
                if len(url) > 8:
                    flush()
                    nodes.append(L(url if url.startswith("http") else "http://" + url, [T(url)]))
                    i += len(url)
                    continue
            buf.append(ch)
            i += 1
        flush()
        return nodes

    @staticmethod
    def plain_of(nodes: list) -> str:
        out = []
        for x in nodes:
            if isinstance(x, T):
                out.append(x.text)
            elif isinstance(x, L):
                out.append(InlineParser.plain_of(x.nodes))
            elif isinstance(x, D):
                out.append(x.ch * x.n)
            elif isinstance(x, Pic):
                out.append(x.alt)
        return "".join(out)

    @staticmethod
    def link_dest(s: str, j: int) -> tuple[str, int] | None:
        """The destination of ``(dest "title")`` at ``s[j] == '('``: (dest, index after the closing paren)."""
        n = len(s)
        j += 1
        while j < n and s[j] in " \t\n":
            j += 1
        dest = ""
        if j < n and s[j] == "<":
            end = s.find(">", j)
            if end < 0 or "\n" in s[j:end]:
                return None
            dest, j = s[j + 1: end], end + 1
        else:
            depth = 0
            start = j
            while j < n:
                c = s[j]
                if c == "\\" and j + 1 < n and s[j + 1] in ESCAPABLE:
                    j += 2
                    continue
                if c in " \t\n" or ord(c) < 32:
                    break
                if c == "(":
                    depth += 1
                elif c == ")":
                    if depth == 0:
                        break
                    depth -= 1
                j += 1
            dest = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", s[start:j])
        while j < n and s[j] in " \t\n":
            j += 1
        if j < n and s[j] in "\"'(":
            close = ")" if s[j] == "(" else s[j]
            end = s.find(close, j + 1)
            if end < 0:
                return None
            j = end + 1
            while j < n and s[j] in " \t\n":
                j += 1
        if j < n and s[j] == ")":
            return dest, j + 1
        return None

    @staticmethod
    def emphasis(nodes: list) -> list:
        nodes = list(nodes)
        i = 0
        # Two guards against quadratic time on hostile text (as in CommonMark's reference parser): a closer that found no
        # opener tells the next closer of the same kind where to stop looking ("bottoms"), and one pair of delimiter runs
        # is nested at most 64 deep (more is not emphasis a person wrote; the rest stays as the characters).
        bottoms: dict = {}
        streak, last = 0, (None, None)
        while i < len(nodes):
            d = nodes[i]
            if not (isinstance(d, D) and d.can_close and d.n > 0):
                i += 1
                continue
            found = None
            key = (d.ch, d.can_open, d.orig % 3)
            stop = bottoms.get(key)
            for j in range(i - 1, -1, -1):
                o = nodes[j]
                if isinstance(o, D) and o.ch == d.ch and o.can_open and o.n > 0:
                    if not ((o.can_close or d.can_open) and (o.orig + d.orig) % 3 == 0 and not (o.orig % 3 == 0 and d.orig % 3 == 0)):
                        found = j
                        break
                if o is stop:
                    break
            if found is None:
                bottoms[key] = d
                i += 1
                continue
            o = nodes[found]
            streak = streak + 1 if (o is last[0] and d is last[1]) else 1
            last = (o, d)
            if streak > 64:
                i += 1
                continue
            if d.ch == "~":
                if o.n < 2 or d.n < 2:
                    i += 1
                    continue
                use, kind = 2, "strike"
            else:
                use = 2 if o.n >= 2 and d.n >= 2 else 1
                kind = "bold" if use == 2 else "italic"
            o.n -= use
            d.n -= use
            nodes.insert(found + 1, M(kind, True))
            i += 1
            nodes.insert(i, M(kind, False))
            for k in range(found + 2, i):
                if isinstance(nodes[k], D):
                    nodes[k] = T(nodes[k].ch * nodes[k].n)
            if d.n == 0:
                del nodes[i + 1]
            if o.n == 0:
                del nodes[found]
                i -= 1
        return [T(x.ch * x.n) if isinstance(x, D) else x for x in nodes if not (isinstance(x, D) and x.n == 0)]

    def render(self, nodes: list, state: dict) -> list:
        out: list = []
        state = dict(state)
        for x in nodes:
            if isinstance(x, M):
                if x.on:
                    state[x.kind] = state.get(x.kind, 0) + 1
                else:
                    state[x.kind] = max(state.get(x.kind, 0) - 1, 0)
            elif isinstance(x, T):
                if x.text:
                    out.append(Text(clean_text(x.text), self.style(state)))
            elif isinstance(x, D):
                out.append(Text(x.ch * x.n, self.style(state)))
            elif isinstance(x, Br):
                out.append(x)
            elif isinstance(x, NoteRef):
                out.append(x)
            elif isinstance(x, L):
                href = safe_target(x.href)
                inner = self.render(x.nodes, state)
                if href:
                    out.append(Link(href, inner))
                else:
                    out.extend(inner)
            elif isinstance(x, Pic):
                loaded = self.o.load_image(x.src)
                if loaded is not None:
                    out.append(Image(loaded[0], loaded[1], None, None, x.alt))
                elif x.alt:
                    out.append(Text(clean_text(x.alt), self.style(state)))
        return out

    @staticmethod
    def style(state: dict) -> Style:
        if not any(state.values()):
            return PLAIN
        return Style(bold=bool(state.get("bold")), italic=bool(state.get("italic")), underline=bool(state.get("underline")),
                     strike=bool(state.get("strike")), sup=bool(state.get("sup")), sub=bool(state.get("sub")),
                     face=MONO_FACE if state.get("code") else None)


# -- blocks ---------------------------------------------------------------------------------------------------------


def split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells, cur, i = [], [], 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line) and line[i + 1] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "`":  # a pipe inside a code span still splits a GFM row: keep it simple and split
            pass
        if ch == "|":
            cells.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    cells.append("".join(cur).strip())
    return cells


class Parser:
    def __init__(self, base_dir: Path | None) -> None:
        self.doc = Doc()
        self.refs: dict[str, str] = {}
        self.footnotes: dict[str, list[str]] = {}
        self.cited: dict[str, int] = {}
        self.inline = InlineParser(self)
        self.paragraphs = 0
        self.depth = 0
        self.images = Converter(Node("#root", {}, None), [], base_dir)  # (its image loader: data URIs and files in base_dir)

    def load_image(self, src: str):
        src = html_lib.unescape(src)
        return self.images.load_image(src)

    def note_ref(self, label: str) -> NoteRef:
        if label not in self.cited:
            note = Note(len(self.doc.notes) + 1, [])
            self.doc.notes.append(note)
            self.cited[label] = note.number
            if self.depth < 4:
                self.depth += 1
                try:
                    note.blocks = self.blocks(self.footnotes[label])
                finally:
                    self.depth -= 1
        return NoteRef(self.cited[label])

    # pre-pass: definitions

    def collect_definitions(self, lines: list[str]) -> list[str]:
        out: list[str] = []
        fence = None
        i = 0
        while i < len(lines):
            line = lines[i]
            m = FENCE.match(line)
            if fence is None and m and not (m.group(2)[0] == "`" and "`" in m.group(3)):
                fence = (m.group(2)[0], len(m.group(2)))
            elif fence is not None and m and m.group(2)[0] == fence[0] and len(m.group(2)) >= fence[1] and not m.group(3).strip():
                fence = None
            elif fence is None:
                fm = FOOTDEF.match(line)
                if fm and not line.startswith("    "):
                    body = [fm.group(2)]
                    i += 1
                    while i < len(lines):
                        nxt = lines[i]
                        if nxt.strip() == "":
                            if i + 1 < len(lines) and lines[i + 1].startswith(("    ", "\t")):
                                body.append("")
                                i += 1
                                continue
                            break
                        if nxt.startswith(("    ", "\t")):
                            body.append(nxt[4:] if nxt.startswith("    ") else nxt[1:])
                        elif FOOTDEF.match(nxt) or self.starts_block(nxt):
                            break
                        else:
                            body.append(nxt)  # a lazy continuation of the note's paragraph
                        i += 1
                    self.footnotes.setdefault(normalize_label(fm.group(1)), body)
                    continue
                rm = REFDEF.match(line)
                if rm and not line.startswith("    "):
                    self.refs.setdefault(normalize_label(rm.group(1)), rm.group(2))
                    i += 1
                    continue
            out.append(line)
            i += 1
        return out

    @staticmethod
    def starts_block(line: str) -> bool:
        return bool(ATX.match(line) or FENCE.match(line) or HR.match(line) or line.lstrip(" ").startswith(">")
                    or (BULLET.match(line) and (BULLET.match(line).group(4) or "").strip())
                    or (ORDERED.match(line) and ORDERED.match(line).group(2) == "1" and (ORDERED.match(line).group(5) or "").strip()))

    # block parsing

    def blocks(self, lines: list[str], list_level: int = 0) -> list:
        out: list = []
        i, n = 0, len(lines)
        para: list[str] = []

        def end_para() -> None:
            if para:
                self.add_para(out, "\n".join(x.lstrip(" \t") for x in para).rstrip(), 0)
                para.clear()

        while i < n:
            if len(out) > MAX_PARAGRAPHS:
                raise ImportFailed("the Markdown has too many paragraphs")
            line = lines[i]
            if line.strip() == "":
                end_para()
                i += 1
                continue
            m = FENCE.match(line)
            if m and not (m.group(2)[0] == "`" and "`" in m.group(3)):
                end_para()
                indent, fence = len(m.group(1)), m.group(2)
                body = []
                i += 1
                while i < n:
                    cm = FENCE.match(lines[i])
                    if cm and cm.group(2)[0] == fence[0] and len(cm.group(2)) >= len(fence) and not cm.group(3).strip():
                        i += 1
                        break
                    body.append(re.sub(r"^ {0,%d}" % indent, "", lines[i]))
                    i += 1
                for text in body or [""]:
                    out.append(Para([Text(clean_text(text))] if text else [], kind="code"))
                continue
            if not para and line.startswith("    "):  # an indented code block
                body = []
                while i < n and (lines[i].startswith("    ") or lines[i].strip() == ""):
                    body.append(lines[i][4:] if lines[i].strip() else "")
                    i += 1
                while body and body[-1] == "":
                    body.pop()
                for text in body:
                    out.append(Para([Text(clean_text(text))] if text else [], kind="code"))
                continue
            m = ATX.match(line)
            if m:
                end_para()
                self.add_para(out, (m.group(2) or "").strip(), len(m.group(1)))
                i += 1
                continue
            if para:
                m = SETEXT.match(line)
                if m:
                    text = "\n".join(x.lstrip(" \t") for x in para).rstrip()
                    para.clear()
                    self.add_para(out, text, 1 if m.group(1)[0] == "=" else 2)
                    i += 1
                    continue
            if HR.match(line):
                end_para()
                i += 1
                continue
            if line.lstrip(" ").startswith(">") and len(line) - len(line.lstrip(" ")) <= 3:
                end_para()
                inner: list[str] = []
                while i < n:
                    cur = lines[i]
                    stripped = cur.lstrip(" ")
                    if stripped.startswith(">") and len(cur) - len(stripped) <= 3:
                        rest = stripped[1:]
                        inner.append(rest[1:] if rest.startswith(" ") else rest)
                    elif cur.strip() and inner and inner[-1].strip() and not self.starts_block(cur) and not FENCE.match(cur):
                        inner.append(cur)  # lazy continuation
                    else:
                        break
                    i += 1
                if self.depth < MAX_DEPTH // 4:
                    self.depth += 1
                    try:
                        sub = self.blocks(inner, list_level)
                    finally:
                        self.depth -= 1
                    for b in sub:
                        if isinstance(b, Para):
                            b.quote += 1
                            if b.kind == "normal":
                                b.kind = "quote"
                    out.extend(sub)
                else:  # nested too deep: the rest is one quoted paragraph
                    self.add_para(out, re.sub(r"^[>\s]+", "", " ".join(inner)), 0)
                    if out and isinstance(out[-1], Para):
                        out[-1].quote, out[-1].kind = self.depth, "quote"
                continue
            if self.list_starts(line, bool(para)):
                end_para()
                i = self.list_blocks(lines, i, out, list_level)
                continue
            if not para and "|" in line and i + 1 < n and TABLE_DELIM.match(lines[i + 1]) and "|" in lines[i + 1] + line:
                head = split_row(line)
                delim = split_row(lines[i + 1])
                if len(head) == len(delim):
                    j = i + 2
                    rows = [head]
                    while j < n and lines[j].strip() and "|" in lines[j] and not self.starts_block(lines[j]):
                        row = split_row(lines[j])
                        rows.append((row + [""] * len(head))[: len(head)])
                        j += 1
                    out.append(self.table(rows, delim))
                    i = j
                    continue
            if line.lstrip().startswith("<!--"):
                end_para()
                while i < n and "-->" not in lines[i]:
                    i += 1
                i += 1
                continue
            para.append(line)
            i += 1
            # a paragraph ends where another block starts (a setext underline is handled at the top of the loop)
            while i < n:
                nxt = lines[i]
                if nxt.strip() == "" or SETEXT.match(nxt) or self.starts_block(nxt):
                    break
                para.append(nxt)
                i += 1
        end_para()
        return out

    def add_para(self, out: list, text: str, heading: int) -> None:
        self.paragraphs += 1
        if self.paragraphs > MAX_PARAGRAPHS:
            raise ImportFailed("the Markdown has too many paragraphs")
        inlines = self.inline.parse(text)
        while inlines and isinstance(inlines[-1], Br):
            inlines.pop()
        if heading and not inlines:
            return
        out.append(Para(inlines, heading=heading))

    # lists

    @staticmethod
    def list_match(line: str):
        """(ordered, marker char or delimiter, number, content column, rest of the line) of a list item line, or None."""
        bm = BULLET.match(line)
        if bm:
            ordered, key, number = False, bm.group(2), 1
            indent, marker, gap, rest = len(bm.group(1)), bm.group(2), bm.group(3) or "", bm.group(4) or ""
        else:
            om = ORDERED.match(line)
            if not om:
                return None
            ordered, key, number = True, om.group(3), int(om.group(2))
            indent, marker, gap, rest = len(om.group(1)), om.group(2) + om.group(3), om.group(4) or "", om.group(5) or ""
        if not rest.strip():
            return ordered, key, number, indent + len(marker) + 1, ""
        if len(gap) > 4:
            rest, gap = gap[1:] + rest, " "
        return ordered, key, number, indent + len(marker) + len(gap), rest

    def list_starts(self, line: str, para_open: bool) -> bool:
        m = self.list_match(line)
        if m is None or HR.match(line):
            return False
        if para_open:  # only a non-empty item, and an ordered one only when it starts at 1, may interrupt a paragraph
            return bool(m[4].strip()) and (not m[0] or m[2] == 1)
        return True

    def list_blocks(self, lines: list[str], i: int, out: list, level: int) -> int:
        n = len(lines)
        kind = None
        number = 1
        while i < n:
            m = self.list_match(lines[i])
            if m is None or HR.match(lines[i]):
                break
            ordered, key, num, content, rest = m
            if kind is None:
                kind, number = (ordered, key), num
            elif (ordered, key) != kind:
                break
            body = [rest]
            i += 1
            blanks = 0
            while i < n:
                cur = lines[i]
                if cur.strip() == "":
                    blanks += 1
                    i += 1
                    continue
                lead = len(cur) - len(cur.lstrip(" "))
                if lead >= content:
                    body.extend([""] * blanks)
                    blanks = 0
                    body.append(cur[content:])
                    i += 1
                    continue
                if blanks == 0 and body[-1].strip() and not self.starts_block(cur) and self.list_match(cur) is None \
                        and not HR.match(cur) and not SETEXT.match(cur):
                    body.append(cur.lstrip(" "))  # a lazy continuation line
                    i += 1
                    continue
                break
            while body and body[-1].strip() == "":
                body.pop()
            if self.depth > MAX_DEPTH // 4:
                sub: list = [Para([Text(clean_text(" ".join(body)))])]
            else:
                self.depth += 1
                try:
                    sub = self.blocks(body, level + 1)
                finally:
                    self.depth -= 1
            info = ListInfo(ordered, min(level, 9), "", "DIGIT", number if ordered else 1)
            number += 1
            if sub and isinstance(sub[0], Para) and sub[0].kind == "normal" and not sub[0].heading and sub[0].list is None:
                sub[0].list = info
            else:
                sub.insert(0, Para([], list=info))
            for b in sub[1:]:
                if isinstance(b, Para) and b.list is None and b.kind != "code":
                    b.left = max(b.left, 2000 * (level + 1))
            out.extend(sub)
            if i >= n:
                break
            nxt = self.list_match(lines[i])
            if nxt is None or (nxt[0], nxt[1]) != kind or HR.match(lines[i]):
                break
        return i

    # tables

    def table(self, rows: list[list[str]], delim: list[str]) -> Table:
        cols = len(delim)
        if len(rows) * cols > MAX_CELLS:
            raise ImportFailed("a table in the Markdown is too big")
        aligns = []
        for d in delim:
            d = d.strip()
            aligns.append("CENTER" if d.startswith(":") and d.endswith(":") else "RIGHT" if d.endswith(":") else "LEFT" if d.startswith(":") else None)
        t = Table(len(rows), cols, header_rows=1, border=True)
        for r, row in enumerate(rows):
            for c in range(cols):
                text = row[c] if c < len(row) else ""
                inlines = self.inline.parse(text)
                para = Para(inlines, align=aligns[c])
                t.cells.append(Cell([para], r, c, header=r == 0))
        return t


def parse(text: str, base_dir: Path | None = None) -> Doc:
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = [expand_leading_tabs(x) for x in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    p = Parser(base_dir)
    try:
        lines = p.collect_definitions(lines)
        p.doc.blocks = p.blocks(lines)
    except RecursionError:
        raise ImportFailed("the Markdown is nested too deeply") from None
    doc = p.doc
    if not doc.blocks:
        doc.blocks.append(Para())
    for b in doc.blocks:
        if isinstance(b, Para) and b.heading and b.inlines:
            doc.title = clean_text(b.text()).strip()[:200]
            break
    return doc


def import_(data: bytes, *, base_dir=None, name: str = "") -> bytes:
    check_size(data)
    return build_hwpx(parse(decode(bytes(data))[0], Path(base_dir) if base_dir else None))
