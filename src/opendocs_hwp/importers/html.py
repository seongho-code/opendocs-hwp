"""HTML (.html, .htm) as an HWPX document: ``import_(data, base_dir=None, **options) -> bytes``.

The file is parsed with ``html.parser`` (standard library) into a small element tree (nesting beyond ``MAX_DEPTH`` and
trees beyond ``MAX_NODES`` are cut), and the tree is read into the neutral document of ``opendocs_hwp.docir``. The
mapping follows js/htmlpaste.js (the paste path of the editor) where the two overlap: ``b/strong``, ``i/em``, ``u/ins``,
``s/strike/del``, ``sup``, ``sub``, ``font`` and CSS colour, size, face, background, weight, style and decoration;
paragraph alignment; ``br``; ``ul/ol/li`` as bullets and numbers; tables with ``rowspan`` and ``colspan``. Beyond
that: ``h1``..``h6`` become the outline styles 개요 1..6, ``blockquote`` an indented paragraph, ``pre`` code lines in a
fixed-width face, ``a href`` a hyperlink (web, mail and in-page targets only), ``img`` a picture, notes written like
the exporter writes them (or like pandoc: ``section.footnotes`` with ``li#fn1`` and ``a[href=#fn1]``) footnotes.

Safety: ``script``, ``style``, ``iframe``, ``object``, ``svg``, forms' controls and elements hidden by ``hidden`` or
``display:none`` are never read; no URL is ever fetched. A picture is taken from a ``data:`` URI, or from a file whose
path is relative, has no ``..`` that leaves ``base_dir`` (the folder of the HTML file) and, once symbolic links are
resolved, lies inside it. Anything else (``http:``, ``file:``, absolute paths) stays text (the ``alt``).
CSS is read only from ``<style>`` blocks and ``style`` attributes: rules with a tag or a class selector
(``p``, ``.c3``, ``td.c3``, lists of them), enough for what the exporter writes and for simple pages.
"""

from __future__ import annotations

import base64
import binascii
import re
import urllib.parse
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import Path

from ..docir import (PLAIN, Box, Br, Cell, Doc, Equation, Image, Link, ListInfo, Note, NoteRef, Para, Ruby, Style,
                     Table, Text)
from ..export.walk import safe_target
from ..hwpx.picture import HWPUNIT_PER_PIXEL_96DPI, image_info
from . import (MAX_CELLS, MAX_DEPTH, MAX_IMAGE, MAX_IMAGES_TOTAL, MAX_NODES, MAX_PARAGRAPHS, MAX_SPAN, ImportFailed,
               check_size)
from .build import MONO_FACE, build_hwpx, clean_text
from .text import decode

OPTIONS: list[dict] = []

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP = {"script", "style", "head", "noscript", "template", "iframe", "object", "embed", "svg", "canvas", "math", "audio",
        "video", "select", "textarea", "button", "input", "datalist", "dialog", "applet", "frame", "frameset", "map"}
BLOCK = {"p", "div", "section", "article", "header", "footer", "main", "nav", "aside", "address", "figure", "figcaption",
         "form", "fieldset", "dl", "dt", "dd", "details", "summary", "center", "body", "html", "h1", "h2", "h3", "h4", "h5",
         "h6", "ul", "ol", "li", "blockquote", "pre", "table", "hr", "caption", "menu", "dir", "legend", "hgroup", "title"}
CLOSES_P = BLOCK - {"body", "html", "caption", "title"}
TABLE_PARTS = {"thead", "tbody", "tfoot"}
NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff", "yellow": "#ffff00",
    "gray": "#808080", "grey": "#808080", "orange": "#ffa500", "purple": "#800080", "navy": "#000080", "maroon": "#800000",
    "olive": "#808000", "teal": "#008080", "silver": "#c0c0c0", "lime": "#00ff00", "aqua": "#00ffff", "cyan": "#00ffff",
    "fuchsia": "#ff00ff", "magenta": "#ff00ff", "pink": "#ffc0cb", "brown": "#a52a2a", "gold": "#ffd700",
    "darkblue": "#00008b", "darkgreen": "#006400", "darkred": "#8b0000", "lightgray": "#d3d3d3", "lightgrey": "#d3d3d3",
    "dimgray": "#696969", "crimson": "#dc143c", "indigo": "#4b0082", "violet": "#ee82ee", "skyblue": "#87ceeb",
}
KEYWORD_PX = {"xx-small": 9, "x-small": 10, "small": 13, "medium": 16, "large": 18, "x-large": 24, "xx-large": 32}
FONT_TAG_PX = [0, 10, 13, 16, 18, 24, 32, 48]
LIST_TYPES = {"decimal": "DIGIT", "decimal-leading-zero": "DIGIT", "lower-alpha": "LATIN_SMALL", "lower-latin": "LATIN_SMALL",
              "upper-alpha": "LATIN_CAPITAL", "upper-latin": "LATIN_CAPITAL", "lower-roman": "ROMAN_SMALL",
              "upper-roman": "ROMAN_CAPITAL"}
GENERIC_FACES = {"inherit", "initial", "unset", "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui"}


# -- the element tree ---------------------------------------------------------------------------------------------


class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict[str, str], parent: "Node | None") -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node | str] = []
        self.parent = parent

    def get(self, name: str, default: str = "") -> str:
        return self.attrs.get(name, default)

    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()


class TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.stack: list[Node] = [self.root]
        self.nodes = 0
        self.ignored: dict[str, int] = {}  # end tags to ignore: elements that were not opened because of the depth limit
        self.styles: list[str] = []
        self.in_style = False

    # -- implied ends

    def _close_to(self, names: set[str], barriers: set[str]) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            tag = self.stack[i].tag
            if tag in barriers:
                return
            if tag in names:
                del self.stack[i:]
                return

    def handle_starttag(self, tag: str, attrs) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ImportFailed("the HTML has too many elements")
        if tag == "style":
            self.in_style = True
        attrs_d = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag in CLOSES_P and self.stack[-1].tag == "p":
            self.stack.pop()
        if tag == "li":
            self._close_to({"li"}, {"ul", "ol", "table", "td", "th"})
        elif tag in ("dt", "dd"):
            self._close_to({"dt", "dd"}, {"dl", "table", "td", "th"})
        elif tag in ("td", "th"):
            self._close_to({"td", "th"}, {"tr", "table"})
        elif tag == "tr":
            self._close_to({"tr"}, {"table"})
            self._close_to({"td", "th"}, {"tr", "table"})
        elif tag in TABLE_PARTS:
            self._close_to(TABLE_PARTS | {"tr"}, {"table"})
        node = Node(tag, attrs_d, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag in VOID:
            return
        if len(self.stack) >= MAX_DEPTH:
            self.ignored[tag] = self.ignored.get(tag, 0) + 1  # too deep: the element's content joins its parent's
            node.tag = "#cut"
            return
        self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self.in_style = False
        if tag in VOID:
            return
        if self.ignored.get(tag):
            self.ignored[tag] -= 1
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if self.in_style:
            if sum(map(len, self.styles)) < 500_000:
                self.styles.append(data)
            return
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ImportFailed("the HTML has too many elements")
        kids = self.stack[-1].children
        if kids and isinstance(kids[-1], str):
            kids[-1] += data
        else:
            kids.append(data)


# -- CSS ----------------------------------------------------------------------------------------------------------


def parse_decls(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in text.split(";")[:200]:
        k, sep, v = part.partition(":")
        if sep and len(v) < 300:
            out[k.strip().lower()] = v.strip().rstrip("!important").strip() if "!important" in v else v.strip()
    return out


def parse_css(text: str) -> list[tuple[int, str, str, dict[str, str]]]:
    """[(specificity, tag, class, declarations)] for the simple selectors in ``text``."""
    text = re.sub(r"/\*.*?\*/", "", text[:500_000], flags=re.S)
    rules = []
    for m in re.finditer(r"([^{}@]+)\{([^{}]*)\}", text):
        decls = parse_decls(m.group(2))
        if not decls:
            continue
        for sel in m.group(1).split(","):
            sel = sel.strip()
            sm = re.fullmatch(r"([a-zA-Z][\w-]*)?(?:\.([\w-]+))?", sel)
            if sm and (sm.group(1) or sm.group(2)):
                rules.append((1 if sm.group(2) else 0, (sm.group(1) or "").lower(), sm.group(2) or "", decls))
    rules.sort(key=lambda r: r[0])
    return rules[:5000]


def css_color(value: str | None) -> str | None:
    """A CSS colour (hex, rgb(), a common name; in a shorthand such as ``background`` the first that is one) as #rrggbb."""
    if not value:
        return None
    text = value.strip().lower()
    tokens = [text] if text.startswith("rgb") else text.split()
    for v in tokens:
        if v in NAMED_COLORS:
            return NAMED_COLORS[v]
        m = re.fullmatch(r"#([0-9a-f]{6})", v)
        if m:
            return "#" + m.group(1)
        m = re.fullmatch(r"#([0-9a-f])([0-9a-f])([0-9a-f])", v)
        if m:
            return "#" + "".join(c * 2 for c in m.groups())
        m = re.fullmatch(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+%?))?\s*\)", v)
        if m:
            alpha = m.group(4)
            if alpha is not None and alpha.rstrip("%").replace(".", "", 1).isdigit() and float(alpha.rstrip("%")) == 0:
                return None
            return "#%02x%02x%02x" % tuple(min(255, int(x)) for x in m.groups()[:3])
    return None


def css_pt(value: str | None, parent: float) -> float | None:
    """A CSS length as points (``parent``: the size of the surrounding text, for em and %)."""
    if not value:
        return None
    v = value.strip().lower()
    if v in KEYWORD_PX:
        return KEYWORD_PX[v] * 0.75
    if v == "smaller":
        return parent * 0.83
    if v == "larger":
        return parent * 1.2
    m = re.fullmatch(r"([\d.]+)(px|pt|em|rem|%|pc|mm|cm|in)?", v)
    if not m:
        return None
    try:
        n = float(m.group(1))
    except ValueError:
        return None
    if not n > 0:
        return None
    unit = m.group(2) or "px"
    return {"pt": n, "px": n * 0.75, "em": n * parent, "rem": n * parent, "%": n * parent / 100, "pc": n * 12,
            "mm": n * 72 / 25.4, "cm": n * 72 / 2.54, "in": n * 72}[unit]


def css_hwp(value: str | None, parent: float = 10.0) -> int | None:
    """A CSS length (not 0 or negative) as HWPUNIT."""
    pt = css_pt(value, parent)
    return None if pt is None else int(min(pt, 2000) * 100)


@dataclass(frozen=True)
class Ctx:
    style: Style = PLAIN
    size: float = 10.0
    pre: bool = False


@dataclass
class Frame:
    heading: int = 0
    align: str | None = None
    left: int = 0
    indent: int = 0
    before: int = 0
    after: int = 0
    line: int | None = None
    quote: int = 0
    item: ListInfo | None = None
    break_before: bool = False


class Converter:
    def __init__(self, root: Node, styles: list[str], base_dir: Path | None) -> None:
        self.root = root
        self.rules = parse_css("\n".join(styles))
        self.base_dir = base_dir.resolve() if base_dir is not None else None
        self.doc = Doc()
        self.out: list = self.doc.blocks
        self.cur: Para | None = None
        self.frames: list[Frame] = []
        self.links: list[list] = []  # open links: [href, inlines]
        self.lists: list[list] = []  # open lists: [ordered, next number, plain (no markers)]
        self.images_total = 0
        self.paragraphs = 0
        self.notes: dict[str, Node] = {}
        self.note_ids: dict[str, int] = {}
        self.skip_ids: set[int] = set()
        self._cache: dict[tuple, dict] = {}

    # -- CSS of an element

    def css(self, node: Node) -> dict[str, str]:
        key = (node.tag, node.get("class"))
        base = self._cache.get(key)
        if base is None:
            base = {}
            classes = set(node.classes())
            for _, tag, cls, decls in self.rules:
                if (not tag or tag == node.tag) and (not cls or cls in classes):
                    base.update(decls)
            self._cache[key] = base
        style = node.get("style")
        return {**base, **parse_decls(style)} if style else base

    def hidden(self, node: Node, css: dict[str, str]) -> bool:
        if "hidden" in node.attrs or node.get("aria-hidden") == "true":
            return True
        return css.get("display", "").strip().lower() == "none" or css.get("visibility", "").strip().lower() == "hidden"

    # -- paragraphs

    def frame_attrs(self) -> Frame:
        out = Frame()
        for f in self.frames:
            out.left += f.left
            out.quote += f.quote
            out.heading = f.heading or out.heading
            out.align = f.align or out.align
            out.indent = f.indent or out.indent
            out.before = f.before or out.before
            out.after = f.after or out.after
            out.line = f.line or out.line
        return out

    def open_para(self) -> Para:
        if self.cur is None:
            a = self.frame_attrs()
            p = Para(align=a.align, left=min(a.left, 5_000_000), indent=a.indent, before=a.before, after=a.after,
                     line_percent=a.line, heading=a.heading, quote=a.quote, kind="quote" if a.quote else "normal")
            for f in self.frames:
                if f.break_before:
                    p.page_break = True
                    f.break_before = False
            for f in reversed(self.frames):
                if f.item is not None:
                    p.list, f.item = f.item, None
                    break
            self.cur = p
        return self.cur

    def sink(self) -> list:
        return self.links[-1][1] if self.links else self.open_para().inlines

    def add_text(self, text: str, ctx: Ctx) -> None:
        text = clean_text(text)
        if not ctx.pre:
            text = re.sub(r"[ \t\r\n\f]+", " ", text)
            last = None
            if self.links and self.links[-1][1]:
                last = self.links[-1][1][-1]
            elif self.cur is not None and self.cur.inlines:
                last = self.cur.inlines[-1]
            before = "\n" if last is None else last.text[-1:] if isinstance(last, Text) else "\n" if isinstance(last, Br) else "x"
            if text.startswith(" ") and before in (" ", "\n", ""):
                text = text[1:]
        if not text:
            return
        sink = self.sink()
        if sink and isinstance(sink[-1], Text) and sink[-1].style == ctx.style:
            sink[-1] = Text(sink[-1].text + text, ctx.style)
        else:
            sink.append(Text(text, ctx.style))

    def flush(self, *, keep_empty: bool = False) -> None:
        if self.links:
            para = self.open_para() if any(e[1] for e in self.links) else self.cur
            for entry in self.links:  # a link that crosses a block boundary ends here and goes on after it
                if entry[1] and para is not None:
                    para.inlines.append(Link(entry[0], entry[1]))
                entry[1] = []
        p = self.cur
        self.cur = None
        if p is None:
            return
        had_br = False
        if p.inlines and isinstance(p.inlines[-1], Br):  # a break at the end of a block shows nothing (<p><br></p> is an empty line)
            p.inlines.pop()
            had_br = True
        while p.inlines and isinstance(p.inlines[-1], Text):
            t = p.inlines[-1]
            stripped = t.text.rstrip(" ")
            if stripped == t.text:
                break
            if stripped:
                p.inlines[-1] = Text(stripped, t.style)
                break
            p.inlines.pop()
        if not p.inlines and not keep_empty and p.list is None and not had_br:
            return
        self.paragraphs += 1
        if self.paragraphs > MAX_PARAGRAPHS:
            raise ImportFailed("the HTML has too many paragraphs")
        self.out.append(p)

    # -- elements

    def style_of(self, node: Node, css: dict[str, str], ctx: Ctx) -> Ctx:
        tag = node.tag
        st = ctx.style
        size = ctx.size
        changes: dict = {}
        if tag in ("b", "strong", "th"):
            changes["bold"] = True
        if tag in ("i", "em", "cite", "dfn", "var"):
            changes["italic"] = True
        if tag in ("u", "ins"):
            changes["underline"] = True
        if tag in ("s", "strike", "del"):
            changes["strike"] = True
        if tag == "sup":
            changes["sup"] = True
        if tag == "sub":
            changes["sub"] = True
        if tag == "mark":
            changes["shade"] = "#FFFF00"
        if tag in ("code", "kbd", "samp", "tt"):
            changes["face"] = MONO_FACE
        if tag == "font":
            c = css_color(node.get("color"))
            if c:
                changes["color"] = c.upper()
            try:
                n = int(node.get("size", "0"))
            except ValueError:
                n = 0
            if 1 <= n <= 7:
                changes["size"] = size = FONT_TAG_PX[n] * 0.75
            face = node.get("face").split(",")[0].strip(" \"'")
            if face and face.lower() not in GENERIC_FACES:
                changes["face"] = face[:80]
        w = css.get("font-weight")
        if w:
            if w in ("bold", "bolder") or (w.isdigit() and int(w) >= 600):
                changes["bold"] = True
            elif w == "normal" or (w.isdigit() and int(w) < 600):
                changes["bold"] = False
        fs = css.get("font-style")
        if fs:
            changes["italic"] = bool(re.search("italic|oblique", fs))
        deco = css.get("text-decoration-line") or css.get("text-decoration")
        if deco:
            if "underline" in deco:
                changes["underline"] = True
            if "line-through" in deco:
                changes["strike"] = True
            if deco.strip().startswith("none"):
                changes["underline"] = changes["strike"] = False
        va = css.get("vertical-align")
        if va == "super":
            changes["sup"] = True
        elif va == "sub":
            changes["sub"] = True
        pt = css_pt(css.get("font-size"), ctx.size)
        if pt:
            changes["size"] = size = round(min(pt, 200) * 2) / 2
        color = css_color(css.get("color"))
        if color:
            changes["color"] = color.upper()
        shade = css_color(css.get("background-color") or css.get("background"))
        if shade and tag not in ("td", "th", "table", "body", "html"):
            changes["shade"] = shade.upper()
        face = css.get("font-family", "").split(",")[0].strip(" \"'")
        if face and face.lower() not in GENERIC_FACES:
            changes["face"] = face[:80]
        elif face.lower() == "monospace":
            changes["face"] = MONO_FACE
        pre = ctx.pre
        ws = css.get("white-space", "").strip().lower()
        if ws in ("pre", "pre-wrap", "break-spaces") or tag == "pre":
            pre = True
        elif ws in ("normal", "nowrap", "pre-line"):
            pre = False
        if changes or pre != ctx.pre or size != ctx.size:
            return replace(ctx, style=replace(st, **changes) if changes else st, size=size, pre=pre)
        return ctx

    def frame_of(self, node: Node, css: dict[str, str]) -> Frame:
        tag = node.tag
        f = Frame()
        if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
            f.heading = int(tag[1])
        align = (css.get("text-align") or node.get("align")).strip().lower()
        f.align = {"left": "LEFT", "center": "CENTER", "right": "RIGHT", "justify": "JUSTIFY"}.get(align)
        if tag == "center":
            f.align = "CENTER"
        if tag == "blockquote":
            f.quote = 1
        if tag == "dd":
            f.left = 2000
        f.left += css_hwp(css.get("margin-left") or css.get("padding-left"), 10) or 0
        indent = css.get("text-indent")
        if indent:
            pt = css_pt(indent.lstrip("-"), 10)
            f.indent = int((pt or 0) * 100) * (-1 if indent.strip().startswith("-") else 1)
        f.before = min(css_hwp(css.get("margin-top"), 10) or 0, 3_000_000) if tag != "li" else 0
        f.after = min(css_hwp(css.get("margin-bottom"), 10) or 0, 3_000_000) if tag != "li" else 0
        lh = css.get("line-height", "").strip()
        m = re.fullmatch(r"([\d.]+)(%?)", lh)
        if m:
            try:
                v = float(m.group(1)) * (1 if m.group(2) else 100)
                if 50 <= v <= 500:
                    f.line = int(v)
            except ValueError:
                pass
        brk = css.get("page-break-before") or css.get("break-before") or ""
        f.break_before = brk.strip() in ("always", "page", "left", "right")
        return f

    def flow(self, node: Node, ctx: Ctx) -> None:
        for child in node.children:
            if isinstance(child, str):
                self.add_text(child, ctx)
            else:
                self.element(child, ctx)

    def element(self, node: Node, ctx: Ctx) -> None:
        tag = node.tag
        if tag in SKIP:
            return
        if id(node) in self.skip_ids:
            return
        css = self.css(node)
        if self.hidden(node, css):
            return
        if tag == "br":
            self.sink().append(Br())
            return
        if tag == "hr":
            self.flush()
            return
        if tag == "img":
            self.image(node, css)
            return
        if tag == "table":
            self.flush()
            t = self.table(node, ctx)
            if t is not None:
                self.out.append(t)
            return
        if tag == "ruby":
            base, rt = [], []
            for c in node.children:
                if isinstance(c, str):
                    base.append(c)
                elif c.tag == "rt":
                    rt.append(text_of(c))
                elif c.tag != "rp":
                    base.append(text_of(c))
            self.sink().append(Ruby(clean_text("".join(base)).strip(), clean_text("".join(rt)).strip()))
            return
        if tag == "pre":
            self.flush()
            self.code_lines(node)
            return
        if tag == "code" and "equation" in node.classes():
            script = clean_text(text_of(node)).strip()
            if script:
                self.sink().append(Equation(script))
            return
        if tag == "a":
            self.anchor(node, css, ctx)
            return
        own = self.style_of(node, css, ctx)
        if tag in ("ul", "ol"):
            self.flush()
            self.lists_enter(node, css)
            self.flow(node, own)
            self.flush()
            self.lists.pop()
            return
        if tag in BLOCK:
            self.flush()
            frame = self.frame_of(node, css)
            if tag == "li":
                frame.item = self.list_item(node, css)
            elif tag in ("dt",):
                own = replace(own, style=replace(own.style, bold=True))
            self.frames.append(frame)
            self.flow(node, own)
            self.flush()
            self.frames.pop()
            return
        self.flow(node, own)

    # -- lists

    def lists_enter(self, node: Node, css: dict[str, str]) -> None:
        ordered = node.tag == "ol"
        try:
            start = int(node.get("start", "1")) if ordered else 1
        except ValueError:
            start = 1
        plain = "lb" in node.classes() or css.get("list-style", css.get("list-style-type", "")).strip().startswith("none")
        self.lists.append([ordered, max(min(start, 1_000_000), -1_000_000), plain, css.get("list-style-type", node.get("type"))])

    def list_item(self, node: Node, css: dict[str, str]) -> ListInfo | None:
        if not self.lists or self.lists[-1][2]:
            return None
        entry = self.lists[-1]
        if entry[0] and node.get("value").lstrip("-").isdigit():
            entry[1] = int(node.get("value"))
        n = entry[1]
        if entry[0]:
            entry[1] += 1
        kind = {"1": "DIGIT", "a": "LATIN_SMALL", "A": "LATIN_CAPITAL", "i": "ROMAN_SMALL", "I": "ROMAN_CAPITAL"}.get(
            str(entry[3] or ""), LIST_TYPES.get(str(entry[3] or "").strip().lower(), "DIGIT"))
        level = sum(1 for e in self.lists if not e[2]) - 1
        return ListInfo(entry[0], max(level, 0), "", kind, n if entry[0] else 1)

    # -- code, links, images

    def code_lines(self, node: Node) -> None:
        text = clean_text(text_of(node, br="\n")).replace("\r", "")
        lines = text.split("\n")
        if lines and lines[0] == "":
            lines = lines[1:]
        if lines and lines[-1] == "":
            lines.pop()
        a = self.frame_attrs()
        for line in lines or [""]:
            self.paragraphs += 1
            if self.paragraphs > MAX_PARAGRAPHS:
                raise ImportFailed("the HTML has too many paragraphs")
            p = Para([Text(line)] if line else [], kind="code", left=a.left, quote=a.quote)
            self.out.append(p)

    def anchor(self, node: Node, css: dict[str, str], ctx: Ctx) -> None:
        href = node.get("href").strip()
        role = node.get("role")
        classes = node.classes()
        if role == "doc-backlink" or any(c in ("footnote-back", "footnote-backref", "backref") for c in classes):
            return
        if href.startswith("#") and (role == "doc-noteref" or any("fnref" in c or "footnote" in c for c in classes)
                                     or href[1:] in self.notes and re.fullmatch(r"\[?\(?\d+\)?\]?", text_of(node).strip() or "x")):
            note = self.notes.get(href[1:])
            if note is not None:
                self.sink().append(NoteRef(self.note_number(href[1:], note)))
                return
        target = safe_target(href) if href else None
        own = self.style_of(node, css, ctx)
        if target is None or self.links:
            self.flow(node, own)
            return
        self.links.append([target, []])
        self.flow(node, own)
        entry = self.links.pop()
        if entry[1]:
            self.open_para().inlines.append(Link(entry[0], entry[1]))

    def note_number(self, nid: str, node: Node) -> int:
        saved = (self.out, self.cur, self.frames, self.links, self.lists)
        self.out, self.cur, self.frames, self.links, self.lists = [], None, [], [], []
        try:
            self.flow(node, Ctx(size=self.doc.base_size))
            self.flush()
            blocks = self.out
        finally:
            self.out, self.cur, self.frames, self.links, self.lists = saved
        note = Note(len(self.doc.notes) + 1, blocks)
        self.doc.notes.append(note)
        self.note_ids[nid] = note.number
        return note.number

    def load_image(self, src: str) -> tuple[bytes, str] | None:
        src = src.strip()
        data: bytes | None = None
        if src[:5].lower() == "data:":
            head, sep, payload = src[5:].partition(",")
            if not sep or len(payload) > MAX_IMAGE * 2:
                return None
            try:
                if head.lower().endswith(";base64"):
                    data = base64.b64decode(re.sub(r"\s+", "", urllib.parse.unquote(payload)) + "===", validate=False)
                else:
                    data = urllib.parse.unquote_to_bytes(payload)
            except (binascii.Error, ValueError):
                return None
        elif self.base_dir is not None and src and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", src) and not src.startswith(("/", "\\", "//")):
            rel = urllib.parse.unquote(re.split(r"[?#]", src, maxsplit=1)[0])
            if not rel or "\x00" in rel or "\\" in rel:
                return None
            try:
                path = (self.base_dir / rel).resolve()
                if self.base_dir != path and self.base_dir not in path.parents:
                    return None
                if not path.is_file() or path.stat().st_size > MAX_IMAGE:
                    return None
                data = path.read_bytes()
            except (OSError, ValueError, RuntimeError):
                return None
        if not data or len(data) > MAX_IMAGE:
            return None
        try:
            info = image_info(data)
        except (ValueError, IndexError, struct_error):
            return None
        if info.width_px <= 0 or info.height_px <= 0 or info.width_px * info.height_px > 400_000_000:
            return None
        return data, info.media_type

    def image(self, node: Node, css: dict[str, str]) -> None:
        alt = clean_text(node.get("alt")).strip()
        loaded = self.load_image(node.get("src"))
        if loaded is None:
            if alt:
                self.add_text(alt, Ctx())
            return
        self.images_total += len(loaded[0])
        if self.images_total > MAX_IMAGES_TOTAL:
            raise ImportFailed("the pictures in the file are too big together")

        def px(value: str | None) -> int | None:
            m = re.fullmatch(r"\s*([\d.]+)(px)?\s*", value or "")
            try:
                return max(1, min(int(float(m.group(1)) * HWPUNIT_PER_PIXEL_96DPI), 5_000_000)) if m else None
            except ValueError:
                return None

        w = px(node.get("width")) or px(css.get("width"))
        h = px(node.get("height")) or px(css.get("height"))
        self.sink().append(Image(loaded[0], loaded[1], w, h, alt))

    # -- tables

    def table(self, node: Node, ctx: Ctx) -> Table | None:
        rows: list[tuple[Node, bool]] = []
        caption: Node | None = None
        cols: list[Node] = []

        def gather(parent: Node, in_head: bool) -> None:
            for c in parent.children:
                if isinstance(c, str):
                    continue
                if c.tag == "tr":
                    rows.append((c, in_head))
                elif c.tag in TABLE_PARTS:
                    gather(c, in_head or c.tag == "thead")
                elif c.tag == "caption":
                    nonlocal caption
                    caption = caption or c
                elif c.tag == "colgroup":
                    cols.extend(x for x in c.children if not isinstance(x, str) and x.tag == "col")
                elif c.tag == "col":
                    cols.append(c)

        gather(node, False)
        if not rows:
            return None
        occupied: set[tuple[int, int]] = set()
        cells: list[tuple[Node, int, int, int, int, bool]] = []
        ncols = 0
        for r, (tr, in_head) in enumerate(rows):
            c = 0
            for td in tr.children:
                if isinstance(td, str) or td.tag not in ("td", "th"):
                    continue
                while (r, c) in occupied:
                    c += 1
                try:
                    cs = max(1, min(int(td.get("colspan", "1")), MAX_SPAN))
                    rs = max(1, min(int(td.get("rowspan", "1")), MAX_SPAN))
                except ValueError:
                    cs = rs = 1
                rs = min(rs, len(rows) - r)
                # a span never covers a slot that is taken
                while cs > 1 and any((r, c + k) in occupied for k in range(cs)):
                    cs -= 1
                while rs > 1 and any((r + i, c + k) in occupied for i in range(rs) for k in range(cs)):
                    rs -= 1
                for i in range(rs):
                    for k in range(cs):
                        occupied.add((r + i, c + k))
                cells.append((td, r, c, rs, cs, in_head))
                c += cs
                ncols = max(ncols, c)
                if ncols > 1000 or len(cells) > MAX_CELLS:
                    raise ImportFailed("a table in the HTML is too big")
        if not cells or len(rows) * ncols > MAX_CELLS:
            if cells:
                raise ImportFailed("a table in the HTML is too big")
            return None
        table = Table(len(rows), ncols, border=False)
        css_t = self.css(node)
        bordered = self.bordered(node, css_t)
        header_rows = 0
        for r, (tr, in_head) in enumerate(rows):
            kids = [x for x in tr.children if not isinstance(x, str) and x.tag in ("td", "th")]
            if kids and (in_head or all(x.tag == "th" for x in kids)) and header_rows == r:
                header_rows += 1
        table.header_rows = header_rows
        for td, r, c, rs, cs, in_head in cells:
            css = self.css(td)
            if self.hidden(td, css):
                blocks: list = []
            else:
                blocks = self.sub_blocks(td, self.style_of(td, css, ctx), self.frame_of(td, css))
            bordered = bordered or self.bordered(td, css)
            fill = css_color(css.get("background-color") or css.get("background") or td.get("bgcolor"))
            va = (css.get("vertical-align") or td.get("valign")).strip().lower()
            cell = Cell(blocks, r, c, rs, cs, td.tag == "th" or r < header_rows, None,
                        fill.upper() if fill and fill.lower() != "#ffffff" else None,
                        {"top": "TOP", "middle": "CENTER", "bottom": "BOTTOM"}.get(va))
            table.cells.append(cell)
        table.border = bordered
        if caption is not None:
            table.caption = [replace(p, kind="caption") for p in self.sub_blocks(caption, ctx, Frame()) if isinstance(p, Para)]
        widths = [self.col_width(x) for x in cols]
        if len(widths) == ncols and all(widths):
            for cell in table.cells:
                if cell.colspan == 1:
                    cell.width = int(widths[cell.col] * 1000)
        return table

    @staticmethod
    def col_width(col: Node) -> float:
        raw = col.get("width") or ""
        for decl in (col.get("style"),):
            if decl:
                raw = parse_decls(decl).get("width", raw)
        m = re.fullmatch(r"\s*([\d.]+)%?\s*", raw)
        try:
            return float(m.group(1)) if m else 0
        except ValueError:
            return 0

    def bordered(self, node: Node, css: dict[str, str]) -> bool:
        b = node.get("border")
        if b and b.strip() not in ("0", ""):
            return True
        if node.tag in ("td", "th") and node.parent is not None and node.parent.tag == "tr":
            pass
        for k, v in css.items():
            if k.startswith("border") and k not in ("border-collapse", "border-spacing", "border-radius"):
                low = v.strip().lower()
                if low and not re.match(r"^(none|0|0px|0pt|hidden)\b", low) and "none" not in low.split():
                    return True
        return False

    def sub_blocks(self, node: Node, ctx: Ctx, frame: Frame) -> list:
        """The blocks of an element read on their own (table cell, note)."""
        saved = (self.out, self.cur, self.frames, self.links, self.lists)
        self.out, self.cur, self.frames, self.links, self.lists = [], None, [frame], [], []
        try:
            self.flow(node, ctx)
            self.flush()
            return self.out
        finally:
            self.out, self.cur, self.frames, self.links, self.lists = saved

    # -- notes

    def find_notes(self) -> None:
        """Note bodies written like the exporter or pandoc do: ``li`` with an id, inside ``section.footnotes`` (or with
        a doc-endnote/doc-footnote role). They are read where they are referenced and skipped where they stand."""
        def in_notes(n: Node | None) -> bool:
            while n is not None:
                if n.get("role") in ("doc-endnotes", "doc-footnotes") or any(c in ("footnotes", "footnote", "endnotes") for c in n.classes()):
                    return True
                n = n.parent
            return False

        def walk(n: Node) -> None:
            for c in n.children:
                if isinstance(c, str):
                    continue
                if c.tag == "li" and c.get("id") and (c.get("role") in ("doc-endnote", "doc-footnote") or in_notes(c)):
                    self.notes[c.get("id")] = c
                    self.skip_ids.add(id(c))
                walk(c)

        walk(self.root)

    def run(self) -> Doc:
        self.doc.base_size = 10.0
        self.find_notes()
        # a notes container that holds only notes is dropped as a whole (its rule and list marks, too)
        self.flow(self.root, Ctx())
        self.flush()
        for blocks in (self.doc.blocks,):
            while blocks and isinstance(blocks[-1], Para) and not blocks[-1].inlines and blocks[-1].list is None:
                blocks.pop()
        if not self.doc.blocks:
            self.doc.blocks.append(Para())
        return self.doc


try:
    from struct import error as struct_error
except ImportError:  # pragma: no cover
    struct_error = ValueError


def text_of(node: Node, br: str = "") -> str:
    """All text inside an element (``br``: what a ``<br>`` is)."""
    out: list[str] = []
    stack: list = [node]
    count = 0
    while stack:
        n = stack.pop()
        if isinstance(n, str):
            out.append(n)
            continue
        count += 1
        if count > 200_000:
            break
        if n.tag in SKIP:
            continue
        if n.tag == "br":
            out.append(br)
            continue
        stack.extend(reversed(n.children))
    return "".join(out)


def detect_charset(data: bytes) -> str | None:
    m = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?\s*([\w-]+)", data[:4096], re.I)
    return m.group(1).decode("ascii", "ignore") if m else None


def decode_html(data: bytes) -> str:
    if not data.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        label = detect_charset(data)
        if label:
            try:
                return data.decode(label)
            except (LookupError, UnicodeDecodeError):
                pass
    return decode(data)[0]


def parse(html_text: str, base_dir: Path | None = None) -> Doc:
    builder = TreeBuilder()
    try:
        builder.feed(html_text)
        builder.close()
    except ImportFailed:
        raise
    except RecursionError:
        raise ImportFailed("the HTML is nested too deeply") from None
    except Exception as exc:  # noqa: BLE001 - html.parser raises on some broken markup; that is a file we cannot read
        raise ImportFailed(f"cannot read the HTML: {exc}") from None
    def find_title(n: Node, depth: int = 0) -> str | None:
        for c in n.children:
            if isinstance(c, str) or depth > 4:
                continue
            if c.tag == "title":
                return text_of(c)
            found = find_title(c, depth + 1)
            if found is not None:
                return found
        return None

    title = " ".join(clean_text(find_title(builder.root) or "").split())[:200]
    try:
        doc = Converter(builder.root, builder.styles, base_dir).run()
    except RecursionError:
        raise ImportFailed("the HTML is nested too deeply") from None
    doc.title = title
    return doc


def import_(data: bytes, *, base_dir=None, name: str = "") -> bytes:
    check_size(data)
    doc = parse(decode_html(bytes(data)), Path(base_dir) if base_dir else None)
    return build_hwpx(doc)
