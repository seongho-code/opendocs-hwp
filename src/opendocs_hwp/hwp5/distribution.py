"""배포용 문서 (distribution documents): the ViewText streams and their key.

A distribution document keeps its real body in ``ViewText/SectionN`` instead
of ``BodyText/SectionN`` (which only holds a placeholder). Each ViewText
stream is one ``HWPTAG_DISTRIBUTE_DOC_DATA`` record (256 bytes, spec 4.2.13)
followed by the section records, AES-128/ECB encrypted and, if the file
header says so, raw-deflate compressed *before* encryption.

The spec only says what the record is; how its bytes become the key is not
in the public text. What this module does is [관찰] (verified on a file saved
by 한글, and matching the open-source readers hwplib/rhwp):

1. ``seed`` = the first 4 bytes (LE). The other 252 bytes are XORed with a
   byte stream from the MSVC ``rand()`` LCG started at ``seed``: a key byte
   ``rand() & 0xFF`` is used for ``(rand() & 0xF) + 1`` bytes, then renewed.
2. ``offset = 4 + (seed & 0xF)``. The AES key is the 16 bytes at ``offset``.
   (The 80 bytes at ``offset`` are a UTF-16LE hex string; only the first 16
   bytes are the key.)
3. The payload after the record is decrypted with AES-128/ECB.

Restriction flags: a little-endian WORD right after those 80 bytes
(``offset + 80``) is non-zero in files saved with 복사/인쇄 제한. [추정] which
bit means what is not public, so the library only distinguishes "no
restriction bit" from "some restriction" (see :class:`DistributionInfo`).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from . import aes
from . import records as R

RECORD_SIZE = 256


@dataclass(frozen=True)
class DistributionInfo:
    """What a distribution document says about itself."""

    seed: int
    #: The restriction WORD (0 = nothing restricted). Bit meanings are not public.
    restriction_bits: int

    @property
    def restricted(self) -> bool:
        return self.restriction_bits != 0

    # The two sides cannot be told apart from public information, so both
    # follow the same conservative rule: allowed only when no bit is set.
    @property
    def copy_allowed(self) -> bool:
        return not self.restricted

    @property
    def print_allowed(self) -> bool:
        return not self.restricted

    @property
    def convert_allowed(self) -> bool:
        """Whether converting / saving a copy as another format is allowed without an explicit override."""
        return self.copy_allowed


def _decode_record(record: bytes) -> tuple[bytearray, int]:
    data = bytearray(record)
    seed = struct.unpack_from("<I", data, 0)[0]
    state = seed

    def rand() -> int:
        nonlocal state
        state = (state * 214013 + 2531011) & 0xFFFFFFFF
        return (state >> 16) & 0x7FFF

    i, left, key = 0, 0, 0
    while i < RECORD_SIZE:
        if left == 0:
            key = rand() & 0xFF
            left = (rand() & 0xF) + 1
        if i >= 4:  # the seed itself stays in the clear, but its bytes still consume key stream
            data[i] ^= key
        i += 1
        left -= 1
    return data, seed


def parse_stream(raw: bytes) -> tuple[DistributionInfo, bytes, bytes]:
    """Split a ViewText stream: (info, AES key, encrypted payload)."""
    if len(raw) < 4 + RECORD_SIZE:
        raise R.HwpError("ViewText stream too short for the distribution record")
    (header,) = struct.unpack_from("<I", raw, 0)
    if header & 0x3FF != R.TAG_DISTRIBUTE_DOC_DATA or header >> 20 != RECORD_SIZE:
        raise R.HwpError("ViewText stream does not start with HWPTAG_DISTRIBUTE_DOC_DATA")
    data, seed = _decode_record(raw[4 : 4 + RECORD_SIZE])
    offset = 4 + (seed & 0xF)
    key = bytes(data[offset : offset + 16])
    (bits,) = struct.unpack_from("<H", data, offset + 80)
    return DistributionInfo(seed, bits), key, raw[4 + RECORD_SIZE :]


def decrypt_stream(raw: bytes) -> tuple[DistributionInfo, bytes]:
    """Decrypt one ViewText stream; the result is what BodyText holds (deflate data if compressed)."""
    info, key, payload = parse_stream(raw)
    whole = len(payload) // 16 * 16
    plain = aes.decrypt_ecb(payload[:whole], key) + payload[whole:]
    pad = plain[-1] if plain else 0
    if 1 <= pad <= 16 and plain.endswith(bytes([pad]) * pad) and not payload[whole:]:
        plain = plain[:-pad]  # PKCS#5 padding (hwplib reads it as AES/ECB/PKCS5Padding)
    return info, plain


def build_stream(payload: bytes, *, seed: int = 0x12345678, restriction_bits: int = 0, password: str = "0123456789ABCDEF0123456789ABCDEF0123456789") -> bytes:
    """A ViewText stream for ``payload`` (test fixtures): inverse of :func:`decrypt_stream`."""
    offset = 4 + (seed & 0xF)
    block = bytearray(RECORD_SIZE)
    struct.pack_into("<I", block, 0, seed)
    area = password.encode("utf-16-le")[:80].ljust(80, b"\x00")
    block[offset : offset + 80] = area
    struct.pack_into("<H", block, offset + 80, restriction_bits)
    plain, _ = _decode_record(bytes(block))  # XOR is its own inverse
    key = area[:16]
    pad = 16 - len(payload) % 16
    body = aes.encrypt_ecb(payload + bytes([pad]) * pad, key)
    return struct.pack("<I", R.TAG_DISTRIBUTE_DOC_DATA | (RECORD_SIZE << 20)) + bytes(plain) + body
