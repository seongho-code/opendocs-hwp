"""Document scripts: ``Scripts/DefaultJScript`` of HWP 5.0 and the ``Scripts/`` parts of HWPX. Data only, never run.

[스펙 표 8, 9] DefaultJScript is header, source, pre source and post source, each a DWORD length (in WCHARs) and
UTF-16LE text, then -1; JScriptVersion is the version, DWORD HIGH and DWORD LOW. The streams are deflated like the
body in a compressed file. [관찰: reader_writer_SimpleComboBox.hwpx, error_20231219_test1.hwpx] HWPX keeps header
and source as ``Scripts/headerScripts.js`` and ``sourceScripts.js`` (some files without ``.js``): UTF-16LE without
BOM, listed in the manifest and the spine. [추정] pre and post are ``preScripts`` / ``postScripts``: no sample has them.
"""

from __future__ import annotations

import struct

STREAM, VERSION_STREAM = "Scripts/DefaultJScript", "Scripts/JScriptVersion"
VERSION = struct.pack("<II", 1, 0)  # [관찰: hwplib samples] HIGH 1, LOW 0
NAMES = ("header", "source", "pre", "post")
PART_IDS = ("headersc", "sourcesc", "presc", "postsc")
MEDIA_TYPE = "application/x-javascript ;charset=utf-16"
# [관찰: hwplib blank.hwp, hwpxlib samples] what 한글 writes into a document nobody has scripted
_DEFAULTS = ("var Documents = XHwpDocuments;\nvar Document = Documents.Active_XHwpDocument;",
             "function OnDocument_New()\n{\n\t//todo : \n}")


def part_name(index: int) -> str:
    return f"Scripts/{NAMES[index]}Scripts.js"


def part_index(name: str) -> int | None:
    """Which of the four texts an HWPX part is, or None for a part we do not know."""
    base = name.rsplit("/", 1)[-1].lower().removesuffix(".js")
    return next((k for k, n in enumerate(NAMES) if base == f"{n}scripts"), None)


def is_default(texts: list[str]) -> bool:
    """True for no script at all or only 한글's stubs: nothing a user would miss."""
    plain = [t.replace("\r\n", "\n").strip() for t in texts]
    return all(t in ("", d) for t, d in zip(plain, (*_DEFAULTS, "", "")))


def decode_part(data: bytes, media_type: str = "") -> str:
    """The text of an HWPX script part; UnicodeDecodeError when it is not in the encoding it claims."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig" if "utf-8" in media_type.lower() else "utf-16-le")


def build(texts: list[str]) -> bytes:
    out = bytearray()
    for text in texts:
        raw = text.encode("utf-16-le", "surrogatepass")
        out += struct.pack("<I", len(raw) // 2) + raw
    return bytes(out) + b"\xff\xff\xff\xff"


def parse(data: bytes) -> list[str]:
    """The four texts of DefaultJScript; ValueError when a length runs past the stream."""
    texts, pos = [], 0
    for _ in NAMES:
        if pos + 4 > len(data):
            raise ValueError("the script stream is too short")
        size = 2 * struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if size > len(data) - pos:
            raise ValueError("a script length runs past the stream")
        texts.append(data[pos:pos + size].decode("utf-16-le", "replace"))
        pos += size
    return texts
