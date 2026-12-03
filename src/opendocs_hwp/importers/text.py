"""Plain text (.txt) as an HWPX document: ``import_(data, **options) -> bytes`` (see ``importers/__init__.py``).

One paragraph per line; tabs stay tabs; an empty line is an empty paragraph. The character encoding is found by trying
in this order (the first that fits wins):

1. a byte order mark: UTF-8 (``EF BB BF``), UTF-16 (``FF FE`` / ``FE FF``), UTF-32 (``FF FE 00 00`` / ``00 00 FE FF``);
2. UTF-16 without a mark, when at least 90% of the 16-bit units (in one of the two byte orders) are ASCII text or
   Hangul (syllables and jamo): text written in UTF-16 reads like that, bytes of another encoding do not;
3. UTF-8 (strict: any invalid byte sequence rejects it);
4. CP949 (a superset of EUC-KR, what 한글 calls ANSI);
5. UTF-8 with ``?`` replacement characters for what is left (never a failure).
"""

from __future__ import annotations

from ..docir import Doc, Para, Text
from . import MAX_PARAGRAPHS, check_size
from .build import build_hwpx, clean_text

OPTIONS: list[dict] = []


def decode(data: bytes) -> tuple[str, str]:
    """(text, encoding name) following the order of the module docstring."""
    if data.startswith(b"\xff\xfe\x00\x00") or data.startswith(b"\x00\x00\xfe\xff"):
        return data.decode("utf-32", errors="replace"), "utf-32"
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-bom"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16"
    guess = utf16_guess(data[:4096])
    if guess:
        return data.decode(guess, errors="replace"), guess.replace("utf-16-", "utf-16")
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp949"), "cp949"
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace"), "utf-8-replace"


def utf16_guess(sample: bytes) -> str | None:
    """"utf-16-le" or "utf-16-be" when ``sample`` (no byte order mark) reads like UTF-16 text, else None."""
    if len(sample) < 4:
        return None
    sample = sample[: len(sample) // 2 * 2]
    best = None
    for codec, order in (("utf-16-le", "little"), ("utf-16-be", "big")):
        units = [int.from_bytes(sample[i: i + 2], order) for i in range(0, len(sample), 2)]
        ok = sum(1 for u in units if 0x20 <= u < 0x7F or u in (9, 10, 13) or 0xAC00 <= u <= 0xD7A3 or 0x3130 <= u <= 0x318F
                 or 0xA0 <= u <= 0x24F or 0x2000 <= u <= 0x206F)
        if ok * 10 >= len(units) * 9:
            best = codec if best is None else best
    return best


def parse(text: str) -> Doc:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # the newline that ends the last line
    if len(lines) > MAX_PARAGRAPHS:
        from . import ImportFailed

        raise ImportFailed(f"too many lines ({len(lines)}; at most {MAX_PARAGRAPHS})")
    doc = Doc()
    for line in lines:
        line = clean_text(line)
        doc.blocks.append(Para([Text(line)] if line else []))
    if not doc.blocks:
        doc.blocks.append(Para())
    return doc


def import_(data: bytes, *, base_dir=None, name: str = "") -> bytes:
    check_size(data)
    text, _ = decode(bytes(data))
    return build_hwpx(parse(text))
