"""Minimal, deterministic XML serializer used for every HWPX part.

We deliberately avoid ``xml.etree.ElementTree`` for *writing*: it rewrites
namespace prefixes (``ns0:``) and drops namespace declarations that are not
used in the tree, while Hancom 한글 expects the fixed prefixes and the full
root declaration block it writes itself. Building the text ourselves keeps the
output byte-for-byte predictable.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping, Union

# Hancom writes the declaration with a space before "?>"; we mirror it.
XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'

# Characters that are not allowed in XML 1.0 documents (plus lone surrogates,
# which cannot be encoded as UTF-8). Tab, LF and CR are allowed.
_ILLEGAL_XML_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff￾￿]")

AttrValue = Union[str, int, bool, None]
Child = Union["Element", str]


def clean_text(value: str) -> str:
    """Remove characters that cannot appear in an XML 1.0 document."""
    return _ILLEGAL_XML_CHARS.sub("", value)


def escape_text(value: str) -> str:
    value = clean_text(value)
    # a raw CR would be read back as LF (XML end-of-line handling): write it as a character reference
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\r", "&#13;")


def escape_attr(value: str) -> str:
    return (
        escape_text(value)
        .replace('"', "&quot;")
        .replace("\t", "&#9;")
        .replace("\n", "&#10;")
        .replace("\r", "&#13;")
    )


def format_attr(value: AttrValue) -> str:
    # bool must be checked before int (bool is a subclass of int).
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    return escape_attr(str(value))


class Element:
    """An XML element with ordered attributes and mixed content.

    ``children`` may contain ``Element`` instances and plain strings (text
    nodes). Attributes whose value is ``None`` are omitted.
    """

    __slots__ = ("tag", "attrs", "children")

    def __init__(
        self,
        tag: str,
        attrs: Mapping[str, AttrValue] | None = None,
        children: Iterable[Child] = (),
    ) -> None:
        self.tag = tag
        self.attrs: dict[str, AttrValue] = dict(attrs) if attrs else {}
        self.children: list[Child] = list(children)

    def append(self, child: Child) -> Child:
        self.children.append(child)
        return child

    def sub(self, tag: str, attrs: Mapping[str, AttrValue] | None = None, children: Iterable[Child] = ()) -> "Element":
        """Create, append and return a child element."""
        child = Element(tag, attrs, children)
        self.children.append(child)
        return child

    def write(self, out: list[str]) -> None:
        out.append("<")
        out.append(self.tag)
        for name, value in self.attrs.items():
            if value is None:
                continue
            out.append(f' {name}="{format_attr(value)}"')
        if not self.children:
            out.append("/>")
            return
        out.append(">")
        for child in self.children:
            if isinstance(child, str):
                out.append(escape_text(child))
            else:
                child.write(out)
        out.append(f"</{self.tag}>")

    def to_string(self) -> str:
        out: list[str] = []
        self.write(out)
        return "".join(out)


def to_xml_bytes(root: Element) -> bytes:
    """Serialize a document (declaration + root) to UTF-8 bytes, no BOM."""
    return (XML_DECLARATION + root.to_string()).encode("utf-8")
