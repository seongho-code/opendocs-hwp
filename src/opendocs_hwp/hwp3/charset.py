"""한글 3.0 character codes -> Unicode.

The HWP 3.0 spec only names the types: ``hchar`` is a 2-byte internal code,
``kchar`` a byte string in 상용조합형 (Johab). It does not list the code
tables, so the mapping below is [관찰] from how the open-source LibreOffice
``hwpfilter`` reads such files (hcode.cxx, MPL-2.0; only the rules are used,
no tables are copied) plus the Johab layout:

* ``< 0x80``: ASCII.
* ``0x8000`` bit set: 상용조합형 한글. 5 bits each of initial (bits 14-10),
  medial (9-5) and final (4-0) sound.
* ``0x4000`` bit set (and not 0x8000): 한자. ``code - 0x4000`` is the index in
  the KS C 5601 hanja area (rows 0xCA..0xFD, 94 columns per row).
* ``0x00A0-0x00FF``: Latin-1; ``0x3590-0x3599`` circled roman numerals, ``0x36E7-0x36F0``
  circled digits.
* Everything else (the special-symbol area) is not covered by the public
  text: it becomes U+25A1, as LibreOffice does for unknown codes.
"""

from __future__ import annotations

UNKNOWN = "□"

# 5-bit sound codes -> index into the Unicode syllable formula
_INITIAL = {c: c - 2 for c in range(2, 21)}  # 2=ㄱ ... 20=ㅎ
_MEDIAL = {3: 0, 4: 1, 5: 2, 6: 3, 7: 4, 10: 5, 11: 6, 12: 7, 13: 8, 14: 9, 15: 10, 18: 11, 19: 12, 20: 13,
           21: 14, 22: 15, 23: 16, 26: 17, 27: 18, 28: 19, 29: 20}
_FINAL = {c: (c - 1 if c <= 17 else c - 2) for c in list(range(2, 18)) + list(range(19, 30))}  # 2=ㄱ ... 29=ㅎ


# Hangul compatibility jamo (U+3131..) for the initial and final sounds
_COMPAT_INITIAL = [0x3131, 0x3132, 0x3134, 0x3137, 0x3138, 0x3139, 0x3141, 0x3142, 0x3143, 0x3145, 0x3146, 0x3147,
                   0x3148, 0x3149, 0x314A, 0x314B, 0x314C, 0x314D, 0x314E]
_COMPAT_FINAL = [0x3131, 0x3132, 0x3133, 0x3134, 0x3135, 0x3136, 0x3137, 0x3139, 0x313A, 0x313B, 0x313C, 0x313D,
                 0x313E, 0x313F, 0x3140, 0x3141, 0x3142, 0x3144, 0x3145, 0x3146, 0x3147, 0x3148, 0x314A, 0x314B,
                 0x314C, 0x314D, 0x314E]


def hangul(code: int) -> str:
    """One 상용조합형 code word to text (a syllable, or compatibility jamo for incomplete ones)."""
    ini, med, fin = (code >> 10) & 0x1F, (code >> 5) & 0x1F, code & 0x1F
    i, m = _INITIAL.get(ini), _MEDIAL.get(med)
    f = 0 if fin == 1 else _FINAL.get(fin)
    if i is not None and m is not None and f is not None:
        return chr(0xAC00 + (i * 21 + m) * 28 + f)
    # incomplete syllable: emit the sounds that exist as compatibility jamo
    out = ""
    if i is not None:
        out += chr(_COMPAT_INITIAL[i])
    if m is not None:
        out += chr(0x314F + m)
    if f:
        out += chr(_COMPAT_FINAL[f - 1])
    return out or UNKNOWN


def hanja(index: int) -> str:
    if not 0 <= index < 4888:
        return UNKNOWN
    pair = bytes([index // 94 + 0xCA, index % 94 + 0xA1])
    try:
        return pair.decode("euc_kr")
    except UnicodeDecodeError:
        return UNKNOWN


def hchar(code: int) -> str:
    """One hchar (>= 32) to text."""
    if code < 0x80:
        return chr(code)
    if code & 0x8000:
        return hangul(code)
    if code & 0x4000:
        return hanja(code - 0x4000)
    if 0xA0 <= code <= 0xFF:
        return chr(code)
    if 0x3590 <= code <= 0x3599:
        return chr(0x2160 + code - 0x3590)
    if 0x36E7 <= code <= 0x36F0:
        return chr(0x2460 + code - 0x36E7)
    return UNKNOWN


def hchars(words) -> str:
    """hchar array to text; stops at a 0 word, skips control codes."""
    out = []
    for w in words:
        if w == 0:
            break
        if w >= 32:
            out.append(hchar(w))
    return "".join(out)


def kchars(data: bytes) -> str:
    """kchar string (상용조합형 bytes, NUL terminated) to text."""
    return data.split(b"\x00", 1)[0].decode("johab", "replace")


# -- the inverse, for building test fixtures ------------------------------------------------------------------------

_INITIAL_INV = {v: k for k, v in _INITIAL.items()}
_MEDIAL_INV = {v: k for k, v in _MEDIAL.items()}
_FINAL_INV = {v: k for k, v in _FINAL.items()}


def encode_hchar(ch: str) -> int:
    """One character to its hchar (ASCII, Hangul syllables, KS hanja, Latin-1)."""
    c = ord(ch)
    if c < 0x80:
        return c
    if 0xAC00 <= c <= 0xD7A3:
        n = c - 0xAC00
        i, m, f = n // 588, n % 588 // 28, n % 28
        return 0x8000 | (_INITIAL_INV[i] << 10) | (_MEDIAL_INV[m] << 5) | (1 if f == 0 else _FINAL_INV[f])
    if 0xA0 <= c <= 0xFF:
        return c
    try:
        raw = ch.encode("euc_kr")
    except UnicodeEncodeError:
        raise ValueError(f"no hchar for {ch!r}") from None
    if len(raw) == 2 and 0xCA <= raw[0] <= 0xFD:
        return 0x4000 + (raw[0] - 0xCA) * 94 + (raw[1] - 0xA1)
    raise ValueError(f"no hchar for {ch!r}")
