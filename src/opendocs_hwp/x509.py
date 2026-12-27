"""A small DER reader for the certificate of a signature: who it names, who issued it, when it is valid, its key.

It reads, it does not judge: no signature of the certificate, no chain, no revocation list is checked.
"""

from __future__ import annotations

import datetime

MAX_CERT = 64 * 1024
MAX_SCAN = 4 * 1024 * 1024
MAX_TRIES = 2000

_NAMES = {"2.5.4.3": "CN", "2.5.4.10": "O", "2.5.4.11": "OU", "2.5.4.6": "C", "2.5.4.8": "ST", "2.5.4.7": "L",
          "2.5.4.5": "serialNumber", "1.2.840.113549.1.9.1": "email"}
_STRINGS = {0x0C: "utf-8", 0x13: "ascii", 0x16: "ascii", 0x1E: "utf-16-be", 0x14: "latin-1", 0x1A: "ascii"}
RSA = "1.2.840.113549.1.1.1"
EC = "1.2.840.10045.2.1"
CURVES = {"1.2.840.10045.3.1.7": "P-256", "1.3.132.0.34": "P-384", "1.3.132.0.35": "P-521"}


class DerError(ValueError):
    pass


def tlv(data: bytes, pos: int, end: int) -> tuple[int, int, int]:
    """(tag, start of the value, end of the value) of the element at ``pos``; definite lengths only."""
    if pos + 2 > end:
        raise DerError("truncated")
    tag, n = data[pos], data[pos + 1]
    pos += 2
    if tag & 0x1F == 0x1F:
        raise DerError("long tags are not read")
    if n & 0x80:
        count = n & 0x7F
        if not 1 <= count <= 4 or pos + count > end:
            raise DerError("bad length")
        n = int.from_bytes(data[pos:pos + count], "big")
        pos += count
    if n > end - pos:
        raise DerError("a length runs past the end")
    return tag, pos, pos + n


def children(data: bytes, start: int, end: int) -> list[tuple[int, int, int, int]]:
    """(tag, header start, value start, value end) of the elements inside."""
    out = []
    pos = start
    while pos < end:
        tag, a, b = tlv(data, pos, end)
        out.append((tag, pos, a, b))
        pos = b
        if len(out) > 64:
            raise DerError("too many elements")
    return out


def oid(raw: bytes) -> str:
    if not raw or len(raw) > 64:
        raise DerError("bad object identifier")
    parts, value = [], 0
    for byte in raw:
        value = value << 7 | byte & 0x7F
        if not byte & 0x80:
            parts.append(value)
            value = 0
    first = min(parts[0] // 40, 2)
    return ".".join(map(str, [first, parts[0] - 40 * first, *parts[1:]]))


def _expect(item, tag: int):
    if item[0] != tag:
        raise DerError("not the expected element")
    return item


def _name(data: bytes, item) -> dict:
    out: dict[str, str] = {}
    for rdn in children(data, item[2], item[3]):
        for attr in children(data, _expect(rdn, 0x31)[2], rdn[3]):
            pair = children(data, _expect(attr, 0x30)[2], attr[3])
            if len(pair) != 2 or pair[1][0] not in _STRINGS:
                continue
            key = _NAMES.get(oid(data[pair[0][2]:pair[0][3]]))
            if key:
                text = data[pair[1][2]:pair[1][3]].decode(_STRINGS[pair[1][0]], "replace")
                out[key] = "".join(c for c in text if c.isprintable())[:200]
    return out


def _time(data: bytes, item) -> str:
    text = data[item[2]:item[3]].decode("ascii", "replace")
    fmt = "%y%m%d%H%M%SZ" if item[0] == 0x17 else "%Y%m%d%H%M%SZ" if item[0] == 0x18 else None
    if fmt is None:
        raise DerError("not a time")
    try:
        when = datetime.datetime.strptime(text, fmt)
    except ValueError:
        raise DerError("bad time") from None
    if item[0] == 0x17 and when.year >= 2050:  # RFC 5280: two-digit years 50-99 are 19xx
        when = when.replace(year=when.year - 100)
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def certificate(data: bytes) -> dict:
    """{"subject", "issuer" (dicts), "serial" (hex), "notBefore", "notAfter", "spki" (DER bytes), "keyType", "curve"}."""
    if len(data) > MAX_CERT:
        raise DerError("too big for a certificate")
    tag, a, b = tlv(data, 0, len(data))
    if tag != 0x30:
        raise DerError("not a certificate")
    outer = children(data, a, b)
    if len(outer) != 3 or outer[1][0] != 0x30 or outer[2][0] != 0x03:
        raise DerError("not a certificate")
    fields = children(data, _expect(outer[0], 0x30)[2], outer[0][3])
    if fields and fields[0][0] == 0xA0:
        fields = fields[1:]
    if len(fields) < 6:
        raise DerError("not a certificate")
    serial, _alg, issuer, validity, subject, spki = fields[:6]
    times = children(data, _expect(validity, 0x30)[2], validity[3])
    if len(times) != 2:
        raise DerError("bad validity")
    key = children(data, _expect(spki, 0x30)[2], spki[3])
    alg = children(data, _expect(key[0], 0x30)[2], key[0][3]) if key else []
    if not alg:
        raise DerError("no public key")
    kind = oid(data[alg[0][2]:alg[0][3]])
    curve = oid(data[alg[1][2]:alg[1][3]]) if kind == EC and len(alg) > 1 and alg[1][0] == 0x06 else ""
    return {"subject": _name(data, _expect(subject, 0x30)), "issuer": _name(data, _expect(issuer, 0x30)),
            "serial": data[_expect(serial, 0x02)[2]:serial[3]].hex()[:80], "notBefore": _time(data, times[0]),
            "notAfter": _time(data, times[1]), "spki": bytes(data[spki[1]:spki[3]]),
            "keyType": "RSA" if kind == RSA else "EC" if kind == EC else kind, "curve": CURVES.get(curve, curve)}


def find_certificates(data: bytes, most: int = 4) -> list[dict]:
    """Certificates lying as plain DER anywhere inside ``data`` (a stream whose layout is not known)."""
    data = data[:MAX_SCAN]
    found: list[dict] = []
    pos = tries = 0
    while len(found) < most and tries < MAX_TRIES:
        pos = data.find(b"\x30\x82", pos)
        if pos < 0:
            break
        tries += 1
        end = pos + 4 + int.from_bytes(data[pos + 2:pos + 4], "big")
        if end <= len(data):
            try:
                found.append(certificate(data[pos:end]))
                pos = end
                continue
            except (DerError, IndexError):
                pass
        pos += 1
    return found
