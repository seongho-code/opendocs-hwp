"""A small, strict XML reader for parts that come from outside (signatures, HWPML in the history), and Canonical XML.

No DTD, no entities (so nothing can expand), bounded size, depth and number of elements. Elements keep their
qualified names and namespace declarations, which Canonical XML needs (``xml.etree`` drops the prefixes).
"""

from __future__ import annotations

from xml.parsers import expat

MAX_BYTES = 16 * 1024 * 1024
MAX_DEPTH = 100
MAX_NODES = 200_000
XML_NS = "http://www.w3.org/XML/1998/namespace"


class XmlError(ValueError):
    """Not well-formed, too big, or with a DTD."""


class Node:
    __slots__ = ("qname", "attrs", "nsdecl", "scope", "parent", "children")

    def __init__(self, qname: str, attrs: dict, parent: "Node | None") -> None:
        self.qname, self.parent = qname, parent
        self.nsdecl = {("" if k == "xmlns" else k[6:]): v for k, v in attrs.items() if k == "xmlns" or k.startswith("xmlns:")}
        self.attrs = {k: v for k, v in attrs.items() if not (k == "xmlns" or k.startswith("xmlns:"))}
        base = parent.scope if parent else {"xml": XML_NS}
        self.scope = {**base, **self.nsdecl} if self.nsdecl else base
        self.children: list = []  # Node, str (text) or (target, data) for a processing instruction

    @property
    def local(self) -> str:
        return self.qname.rpartition(":")[2]

    @property
    def ns(self) -> str:
        return self.scope.get(self.qname.rpartition(":")[0], "")

    def iter(self):
        stack = [self]
        while stack:
            el = stack.pop()
            yield el
            stack.extend(c for c in reversed(el.children) if isinstance(c, Node))

    def find(self, local: str, ns: str | None = None):
        """The first child element with that local name (and namespace)."""
        return next((c for c in self.children if isinstance(c, Node) and c.local == local and ns in (None, c.ns)), None)

    def findall(self, local: str, ns: str | None = None) -> list:
        return [c for c in self.children if isinstance(c, Node) and c.local == local and ns in (None, c.ns)]

    def text(self) -> str:
        return "".join(c for c in self.children if isinstance(c, str))


def parse(data: bytes, limit: int = MAX_BYTES) -> Node:
    if len(data) > limit:
        raise XmlError("the XML is too big")
    parser = expat.ParserCreate()
    parser.buffer_text = True
    root: list[Node] = []
    stack: list[Node] = []
    count = [0]

    def start(name, attrs):
        count[0] += 1
        if count[0] > MAX_NODES or len(stack) >= MAX_DEPTH:
            raise XmlError("the XML is too big or too deep")
        node = Node(name, attrs, stack[-1] if stack else None)
        (stack[-1].children if stack else root).append(node)
        stack.append(node)

    def end(_name):
        stack.pop()

    def chars(text):
        if stack:
            stack[-1].children.append(text)

    def pi(target, value):
        if stack:
            stack[-1].children.append((target, value))

    def doctype(*_args):
        raise XmlError("a DTD is not accepted")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler, parser.ProcessingInstructionHandler = chars, pi
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = doctype
    try:
        parser.Parse(data, True)
    except XmlError:
        raise
    except (expat.ExpatError, ValueError, LookupError) as exc:  # LookupError: an unknown encoding in the declaration
        raise XmlError(f"not well-formed XML: {exc}") from None
    return root[0]


_TEXT = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;", "\r": "&#xD;"})
_ATTR = str.maketrans({"&": "&amp;", "<": "&lt;", '"': "&quot;", "\t": "&#x9;", "\n": "&#xA;", "\r": "&#xD;"})


def canonical(apex: Node, *, exclusive: bool = False, inclusive_prefixes: tuple = (), skip: "Node | None" = None,
              limit: int = MAX_BYTES) -> bytes:
    """Canonical XML 1.0 (or Exclusive XML Canonicalization 1.0) of the element ``apex`` and what it holds, without
    comments; ``skip`` leaves one subtree out (the enveloped-signature transform)."""
    out: list[str] = []
    size = [0]

    def put(s: str) -> None:
        size[0] += len(s)
        if size[0] > limit:
            raise XmlError("the canonical form is too big")
        out.append(s)

    def walk(el: Node, shown: dict) -> None:
        if el is skip:
            return
        attrs = dict(el.attrs)
        if el is apex and not exclusive:  # inherited xml:lang, xml:space ... come along with a subset
            up = el.parent
            while up is not None:
                for k, v in up.attrs.items():
                    if k.startswith("xml:"):
                        attrs.setdefault(k, v)
                up = up.parent
        if exclusive:
            used = {el.qname.rpartition(":")[0]} | {k.rpartition(":")[0] for k in attrs if ":" in k}
            used |= {"" if p == "#default" else p for p in inclusive_prefixes if (("" if p == "#default" else p) in el.scope)}
        else:
            used = set(el.scope) | {""}
        used.discard("xml")
        now = dict(shown)
        decls = []
        for prefix in sorted(used):
            uri = el.scope.get(prefix, "")
            if now.get(prefix, "") != uri:
                decls.append(f' {"xmlns:" + prefix if prefix else "xmlns"}="{uri.translate(_ATTR)}"')
                now[prefix] = uri

        def key(item):
            prefix, _, local = item[0].rpartition(":")
            return (el.scope.get(prefix, "") if prefix else "", local)

        put("<" + el.qname + "".join(decls) + "".join(f' {k}="{v.translate(_ATTR)}"' for k, v in sorted(attrs.items(), key=key)) + ">")
        for child in el.children:
            if isinstance(child, str):
                put(child.translate(_TEXT))
            elif isinstance(child, tuple):
                put(f"<?{child[0]}{' ' + child[1] if child[1] else ''}?>")
            else:
                walk(child, now)
        put(f"</{el.qname}>")

    walk(apex, {})
    return "".join(out).encode("utf-8")
