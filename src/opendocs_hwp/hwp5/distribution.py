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

import hashlib
import secrets
import struct
from dataclasses import dataclass

from . import aes
from . import records as R

RECORD_SIZE = 256

# Restriction WORD (at offset + 80). [관찰] 한글's sample has 0x8001 (copy restricted); 0 = nothing restricted.
# [추정] Which bit is which is not public: bit 0 = 복사 제한 (the sample), bit 1 = 인쇄 제한 (a guess), and bit 15 is set
# whenever any restriction is set (as in the sample). Only the combinations written by :func:`restriction_word` are
# reported by ``restricts_copy`` / ``restricts_print``.
RESTRICT_COPY = 0x0001
RESTRICT_PRINT = 0x0002
RESTRICT_MARK = 0x8000


def restriction_word(no_print: bool = False, no_copy: bool = False) -> int:
    bits = (RESTRICT_COPY if no_copy else 0) | (RESTRICT_PRINT if no_print else 0)
    return bits | RESTRICT_MARK if bits else 0


def password_area(password: str | None) -> str:
    """The 40-character hex string stored after the key. [추정] SHA-1 (upper-case hex) of the UTF-8 password, which
    is what the sample's string looks like; without a password, the SHA-1 of 20 fresh random bytes."""
    raw = password.encode("utf-8") if password else secrets.token_bytes(20)
    return hashlib.sha1(raw).hexdigest().upper()


@dataclass(frozen=True)
class DistributionInfo:
    """What a distribution document says about itself."""

    seed: int
    #: The restriction WORD (0 = nothing restricted). Bit meanings are not public.
    restriction_bits: int
    #: The 40-character string stored in the record ([추정] a SHA-1 hex digest of the password; "" if unreadable).
    password_hash: str = ""

    @property
    def restricts_copy(self) -> bool:
        """[추정] bit 0 (see RESTRICT_COPY)."""
        return bool(self.restriction_bits & RESTRICT_COPY)

    @property
    def restricts_print(self) -> bool:
        """[추정] bit 1 (see RESTRICT_PRINT)."""
        return bool(self.restriction_bits & RESTRICT_PRINT)

    def check_password(self, password: str) -> bool:
        """[추정] Whether ``password`` hashes to the stored string (only documents written by this library carry a
        password hash we know how to check)."""
        return bool(self.password_hash) and secrets.compare_digest(self.password_hash.upper(), password_area(password))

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
    area = bytes(data[offset : offset + 80]).decode("utf-16-le", "replace").rstrip("\x00")
    return DistributionInfo(seed, bits, area if len(area) == 40 and all(c in "0123456789ABCDEFabcdef" for c in area) else ""), key, raw[4 + RECORD_SIZE :]


def decrypt_stream(raw: bytes) -> tuple[DistributionInfo, bytes]:
    """Decrypt one ViewText stream; the result is what BodyText holds (deflate data if compressed)."""
    info, key, payload = parse_stream(raw)
    whole = len(payload) // 16 * 16
    plain = aes.decrypt_ecb(payload[:whole], key) + payload[whole:]
    pad = plain[-1] if plain else 0
    if 1 <= pad <= 16 and plain.endswith(bytes([pad]) * pad) and not payload[whole:]:
        plain = plain[:-pad]  # PKCS#5 padding (hwplib reads it as AES/ECB/PKCS5Padding)
    return info, plain


def build_stream(payload: bytes, *, seed: int = 0x12345678, restriction_bits: int = 0,
                 password: str = "0123456789ABCDEF0123456789ABCDEF0123456789", pad: str = "pkcs5") -> bytes:
    """A ViewText stream for ``payload``: inverse of :func:`decrypt_stream`. ``password`` is the string stored after
    the key (see :func:`password_area`); ``pad`` is "pkcs5" or "zero" (zero fill, as 한글's own file ends)."""
    offset = 4 + (seed & 0xF)
    block = bytearray(RECORD_SIZE)
    struct.pack_into("<I", block, 0, seed)
    area = password.encode("utf-16-le")[:80].ljust(80, b"\x00")
    block[offset : offset + 80] = area
    struct.pack_into("<H", block, offset + 80, restriction_bits)
    plain, _ = _decode_record(bytes(block))  # XOR is its own inverse
    key = area[:16]
    if pad == "zero":
        body = aes.encrypt_ecb(payload + b"\x00" * (-len(payload) % 16), key)
    else:
        n = 16 - len(payload) % 16
        body = aes.encrypt_ecb(payload + bytes([n]) * n, key)
    return struct.pack("<I", R.TAG_DISTRIBUTE_DOC_DATA | (RECORD_SIZE << 20)) + bytes(plain) + body


NOTICE = ("이 문서는 배포용 문서입니다. 문서를 읽으려면 한글 또는 한글 전용 뷰어가 필요합니다. "
          "(주의! 현재 상태에서 저장하면 원래 문서의 내용이 사라집니다.)")


def _placeholder(real: list[R.Record]) -> list[R.Record]:
    """The BodyText 한글 leaves in a distribution document: one paragraph that carries the section's definitions
    (secd and cold with their child records) and a notice text. [관찰] layout of the sample, own wording."""
    if not real or real[0].tag != R.TAG_PARA_HEADER:
        raise R.HwpError("section without a first paragraph")
    end = next((i for i in range(1, len(real)) if real[i].tag == R.TAG_PARA_HEADER and real[i].level == 0), len(real))
    first = real[:end]
    text = next((r for r in first if r.tag == R.TAG_PARA_TEXT), None)
    lead = b""
    if text is not None:
        d = text.data
        while len(d) >= len(lead) + 16 and struct.unpack_from("<H", d, len(lead))[0] == 2:  # secd / cold (code 2)
            lead += d[len(lead) : len(lead) + 16]
    kept: list[R.Record] = []
    i = 0
    while i < len(first):
        r = first[i]
        if r.tag == R.TAG_CTRL_HEADER and r.level == 1 and r.data[:4] in (b"dces", b"dloc"):
            j = i + 1
            while j < len(first) and first[j].level > 1:
                j += 1
            kept += first[i:j]
            i = j
        else:
            i += 1
    shape = 0
    cs = next((r for r in first if r.tag == R.TAG_PARA_CHAR_SHAPE), None)
    if cs is not None and len(cs.data) >= 8:
        shape = struct.unpack_from("<I", cs.data, 4)[0]
    body = lead + NOTICE.encode("utf-16-le") + b"\r\x00"
    head = bytearray(first[0].data)
    struct.pack_into("<I", head, 0, (len(body) // 2) | 0x80000000)
    struct.pack_into("<I", head, 4, 4)
    head[11] = 3  # section + column break
    struct.pack_into("<HHH", head, 12, 1, 0, 0)
    return ([R.Record(R.TAG_PARA_HEADER, 0, bytes(head)), R.Record(R.TAG_PARA_TEXT, 1, body),
             R.Record(R.TAG_PARA_CHAR_SHAPE, 1, struct.pack("<II", 0, shape))] + kept)


def make_distribution(hwp_bytes: bytes, *, password: str | None = None, no_print: bool = False,
                      no_copy: bool = False) -> bytes:
    """An ordinary HWP 5.0 file as a 배포용 문서: each section moves (encrypted) to ViewText and BodyText keeps the
    placeholder paragraph. One seed and key for the whole file, as in 한글's sample."""
    from .cfb import CompoundFile

    cfb = CompoundFile.open(hwp_bytes)
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    if header.flags & (R.FLAG_DISTRIBUTION | R.FLAG_ENCRYPTED | R.FLAG_DRM | R.FLAG_CERT_ENCRYPTED | R.FLAG_CERT_DRM):
        raise R.HwpError("the document is already protected")
    if not header.compressed:
        # [관찰] 한글's viewer shows an empty document for an uncompressed 배포용 문서 (the 한글 sample is compressed), so
        # the file is always written compressed: DocInfo, the sections, Scripts and DocHistory are deflated here.
        # An embedded BinData item whose BIN_DATA record says "default" (compress bits 4-5 = 0) follows the file header, so
        # it has to be deflated too, or the viewer shows a broken picture [관찰: 한글 뷰어, pictures of a distribution
        # document made from an uncompressed file]. Items that state their own compression stay as they are.
        follows: set[str] = set()
        for rec in R.parse_records(cfb.read("DocInfo")):
            if rec.tag == R.TAG_BIN_DATA and len(rec.data) >= 6:
                attr, ident = struct.unpack_from("<HH", rec.data, 0)
                if attr & 0xF in (1, 2) and not attr >> 4 & 3:
                    (n,) = struct.unpack_from("<H", rec.data, 4)
                    ext = rec.data[6: 6 + 2 * n].decode("utf-16-le", "replace")
                    follows.add(f"BinData/BIN{ident:04X}.{ext}".lower())
        for name in cfb.streams():
            if name == "DocInfo" or name.startswith(("Scripts/", "DocHistory/")) or name.lower() in follows:
                cfb.write(name, R.compress(cfb.read(name)))
        header.flags |= R.FLAG_COMPRESSED
        uncompressed = True
    else:
        uncompressed = False
    seed = secrets.randbits(32)
    area = password_area(password)
    bits = restriction_word(no_print, no_copy)
    names = [n for n in cfb.streams() if n.startswith("BodyText/Section")]
    if not names:
        raise R.HwpError("document without sections")
    for name in names:
        real = cfb.read(name)
        recs = R.parse_records(real if uncompressed else R.decompress(real) if header.compressed else real)
        holder = R.serialize_records(_placeholder(recs))
        if uncompressed:
            real = R.compress(real)
        cfb.write("ViewText/" + name.split("/")[1],
                  build_stream(real, seed=seed, restriction_bits=bits, password=area))
        cfb.write(name, R.compress(holder) if header.compressed or uncompressed else holder)
    header.flags |= R.FLAG_DISTRIBUTION
    cfb.write("FileHeader", header.to_bytes())
    return cfb.to_bytes()
