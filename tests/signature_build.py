"""Test input for the signature and script tests: DER certificates and XML Signature parts built at run time."""

from __future__ import annotations

import base64
import hashlib
import io
import struct
import zipfile

from opendocs_hwp import HwpxDocument, safexml as X
from opendocs_hwp.hwp5 import records as R, scripts as SC
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage

DS = "http://www.w3.org/2000/09/xmldsig#"
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
SIG_PART = "META-INF/signatures.xml"


def tlv(tag: int, *parts: bytes) -> bytes:
    body = b"".join(parts)
    n = len(body)
    length = bytes([n]) if n < 128 else bytes([0x80 | (n.bit_length() + 7) // 8]) + n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag]) + length + body


def _oid(text: str) -> bytes:
    nums = [int(x) for x in text.split(".")]
    out = bytearray([40 * nums[0] + nums[1]])
    for v in nums[2:]:
        chunk = [v & 0x7F]
        while v > 0x7F:
            v >>= 7
            chunk.append(v & 0x7F | 0x80)
        out += bytes(reversed(chunk))
    return tlv(6, bytes(out))


def name(cn: str, org: str = "시험 기관") -> bytes:
    return tlv(0x30, *(tlv(0x31, tlv(0x30, _oid(o), tlv(0x0C, v.encode()))) for o, v in (("2.5.4.10", org), ("2.5.4.3", cn))))


#: an RSA SubjectPublicKeyInfo with a made-up modulus (enough to be read, not to verify anything)
FAKE_SPKI = tlv(0x30, tlv(0x30, _oid("1.2.840.113549.1.1.1"), tlv(5)), tlv(3, b"\0", tlv(0x30, tlv(2, b"\0" + b"\xc1" * 256), tlv(2, b"\1\0\1"))))


def certificate(spki: bytes = FAKE_SPKI, cn: str = "홍길동", issuer: str = "시험 인증기관") -> bytes:
    algorithm = tlv(0x30, _oid("1.2.840.113549.1.1.11"), tlv(5))
    tbs = tlv(0x30, tlv(0xA0, tlv(2, b"\2")), tlv(2, b"\x12\x34"), algorithm, name(issuer), tlv(0x30, tlv(0x17, b"260101000000Z"),
              tlv(0x18, b"20360101000000Z")), name(cn), spki)
    return tlv(0x30, tbs, algorithm, tlv(3, b"\0" + b"\x55" * 64))


def signed_info(package: bytes, parts=("Contents/header.xml", "Contents/section0.xml"), method: str = RSA_SHA256) -> str:
    z = zipfile.ZipFile(io.BytesIO(package))
    refs = "".join(f'<ds:Reference URI="{p}"><ds:DigestMethod Algorithm="{SHA256}"/><ds:DigestValue>'
                   f'{base64.b64encode(hashlib.sha256(z.read(p)).digest()).decode()}</ds:DigestValue></ds:Reference>' for p in parts)
    return (f'<ds:SignedInfo><ds:CanonicalizationMethod Algorithm="{C14N}"/><ds:SignatureMethod Algorithm="{method}"/>'
            f"{refs}</ds:SignedInfo>")


def signature_xml(info: str, cert: bytes, value: bytes = b"\x01" * 256) -> bytes:
    return (f'<?xml version="1.0" encoding="UTF-8"?><ocf:signatures xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container">'
            f'<ds:Signature xmlns:ds="{DS}">{info}<ds:SignatureValue>{base64.b64encode(value).decode()}</ds:SignatureValue>'
            f'<ds:KeyInfo><ds:X509Data><ds:X509Certificate>{base64.b64encode(cert).decode()}</ds:X509Certificate></ds:X509Data></ds:KeyInfo>'
            f'<ds:Object><SigningTime>2026-12-01T09:00:00Z</SigningTime></ds:Object></ds:Signature></ocf:signatures>').encode()


def to_be_signed(info: str) -> bytes:
    """The canonical bytes a signer signs."""
    root = X.parse(f'<ocf:signatures xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container"><ds:Signature xmlns:ds="{DS}">{info}'
                   "</ds:Signature></ocf:signatures>".encode())
    return X.canonical(next(e for e in root.iter() if e.local == "SignedInfo"))


def with_part(package: bytes, part: str, data: bytes) -> bytes:
    pkg = HwpxPackage.open(package)
    pkg.write(part, data)
    return pkg.to_bytes()


def document(*lines: str) -> bytes:
    d = HwpxDocument()
    for line in lines or ("서명한 문단", "둘째 문단"):
        d.add_paragraph(line)
    return d.to_bytes()


def signed_hwpx(cert: bytes | None = None) -> bytes:
    data = document()
    return with_part(data, SIG_PART, signature_xml(signed_info(data), cert or certificate()))


def signed_hwp(cert: bytes | None = None, stream: bytes | None = None) -> bytes:
    cfb = CompoundFile.open(hwpx_to_hwp(document()))
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    header.flags |= R.FLAG_SIGNATURE
    cfb.write("FileHeader", header.to_bytes())
    cfb.write("DocOptions/DigitalSignature", stream if stream is not None else struct.pack("<I", 1) + (cert or certificate()))
    cfb.write("DocOptions/PublicKeyInfo", b"\0" * 16)
    return cfb.to_bytes()


SCRIPT = ['var Documents = XHwpDocuments;\r\nvar secret = "<b>&amp;</b>";\r\n',
          'function OnDocument_Open()\r\n{\r\n\talert("열림");\r\n}\r\n', "", ""]


def scripted_hwpx() -> bytes:
    pkg = HwpxPackage.open(document())
    for k, text in enumerate(SCRIPT[:2]):
        pkg.write(SC.part_name(k), text.encode("utf-16-le"))
        pkg.add_manifest_item(SC.PART_IDS[k], SC.part_name(k), SC.MEDIA_TYPE, embedded=False)
    return pkg.to_bytes()


def scripted_hwp() -> bytes:
    return hwpx_to_hwp(scripted_hwpx())
