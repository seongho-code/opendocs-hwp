"""Parse and re-serialize existing XML parts without losing what 한글 wrote.

ElementTree alone renames prefixes (``ns0:``) and drops namespace
declarations that the tree does not use, both of which 한글 output relies on
(every root declares all 15 namespaces). Here we keep, per part:

* the XML declaration exactly as it was,
* the root's namespace declarations, in their original order and prefixes,
* comments and processing instructions,
* attribute order and mixed content (``text``/``tail``), which ElementTree
  already preserves.

The serializer writes 한글's style: one line, ``<a/>`` for empty elements,
``&quot;`` only inside attributes. For 한글-saved parts the result is
byte-identical to the input (checked by the test-suite on every part we
can get hold of), so re-saving a part we did not change is not even needed.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import namespaces as ns

_DECL_RE = re.compile(rb"^\s*<\?xml[^>]*\?>")
_ILLEGAL_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")

#: Prefixes for namespaces a part does not declare yet (e.g. when we insert
#: a picture into a section that had none). Matches 한글's prefixes.
KNOWN_PREFIXES = {uri: prefix for prefix, uri in ns.ROOT_PREFIXES}


@dataclass
class XmlPart:
    """A parsed XML part: its tree plus what ElementTree would forget."""

    root: ET.Element
    declaration: bytes = b'<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
    namespaces: list[tuple[str, str]] = field(default_factory=list)  # (prefix, uri) declared on the root
    #: Declarations on elements below the root (rare; 한글's container.rdf
    #: repeats one on every ``hasPart``). Keyed by element identity.
    nested_namespaces: dict[ET.Element, list[tuple[str, str]]] = field(default_factory=dict)

    def prefix_for(self, uri: str) -> str:
        for prefix, known in self.namespaces:
            if known == uri:
                return prefix
        for declarations in self.nested_namespaces.values():
            for prefix, known in declarations:
                if known == uri:
                    return prefix
        # Not declared anywhere: add it to the root.
        taken = {p for p, _ in self.namespaces}
        prefix = KNOWN_PREFIXES.get(uri) or "ns0"
        while prefix in taken:
            prefix += "_"
        self.namespaces.append((prefix, uri))
        return prefix

    def to_bytes(self) -> bytes:
        return serialize(self)


def parse(data: bytes) -> XmlPart:
    match = _DECL_RE.match(data)
    declaration = match.group(0).strip() if match else b""

    root: ET.Element | None = None
    root_ns: list[tuple[str, str]] = []
    nested: dict[ET.Element, list[tuple[str, str]]] = {}
    pending: list[tuple[str, str]] = []
    builder = ET.TreeBuilder(insert_comments=True, insert_pis=True)
    events = ("start-ns", "start")
    for event, item in ET.iterparse(io.BytesIO(data), events=events, parser=ET.XMLParser(target=builder)):
        if event == "start-ns":
            pending.append(item)
        elif event == "start":
            if root is None:
                root, root_ns = item, pending
            elif pending:
                nested[item] = pending
            pending = []
    if root is None:
        raise ET.ParseError("no root element")
    return XmlPart(root=root, declaration=declaration, namespaces=root_ns, nested_namespaces=nested)


def _declarations(namespaces: list[tuple[str, str]]) -> str:
    return "".join(
        f' xmlns:{prefix}="{_escape_attr(uri)}"' if prefix else f' xmlns="{_escape_attr(uri)}"'
        for prefix, uri in namespaces
    )


_TEXT_SPECIAL = re.compile("[&<>\r\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_ATTR_SPECIAL = re.compile("[&<>\"\n\r\t\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def _escape_text(value: str) -> str:
    if not _TEXT_SPECIAL.search(value):  # (most of a document: nothing to escape)
        return value
    value = _ILLEGAL_XML_CHARS.sub("", value)
    # a raw CR is read back as LF (XML end-of-line handling), so it is written as a character reference
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def _escape_attr(value: str) -> str:
    if not _ATTR_SPECIAL.search(value):
        return value
    value = _ILLEGAL_XML_CHARS.sub("", value)
    value = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    return value.replace("\n", "&#10;").replace("\r", "&#13;").replace("\t", "&#9;")


def serialize(part: XmlPart) -> bytes:
    # (written with local names and one closure: a section is hundreds of thousands of elements)
    out: list[str] = []
    append = out.append
    root = part.root
    nested = part.nested_namespaces
    qcache: dict[str, str] = {}
    comment, pi = ET.Comment, ET.ProcessingInstruction
    text_special = _TEXT_SPECIAL.search
    attr_special = _ATTR_SPECIAL.search

    def qname(name: str) -> str:
        hit = qcache.get(name)
        if hit is None:
            if name.startswith("{"):
                uri, local = name[1:].split("}", 1)
                if uri == "http://www.w3.org/XML/1998/namespace":
                    hit = "xml:" + local
                else:
                    prefix = part.prefix_for(uri)
                    hit = f"{prefix}:{local}" if prefix else local
            else:
                hit = name
            qcache[name] = hit
        return hit

    def element(el: ET.Element) -> None:
        tag = el.tag
        if tag is comment:
            append(f"<!--{el.text or ''}-->")
        elif tag is pi:
            append(f"<?{el.text or ''}?>")
        else:
            name = qcache.get(tag) or qname(tag)
            append("<" + name)
            if el is root:
                append("\x00NS\x00")  # filled in once all prefixes are known
            elif nested and el in nested:
                append(_declarations(nested[el]))
            for key, value in el.attrib.items():
                if attr_special(value):
                    value = _escape_attr(value)
                append(f' {qcache.get(key) or qname(key)}="{value}"')
            text = el.text
            if text or len(el):
                append(">")
                if text:
                    append(_escape_text(text) if text_special(text) else text)
                for child in el:
                    element(child)
                append(f"</{name}>")
            else:
                append("/>")
        tail = el.tail
        if tail and el is not root:
            append(_escape_text(tail) if text_special(tail) else tail)

    element(root)
    body = "".join(out).replace("\x00NS\x00", _declarations(part.namespaces), 1)
    return part.declaration + body.encode("utf-8")
