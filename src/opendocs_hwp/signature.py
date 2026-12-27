"""전자 서명 정보 in HWP 5.0 and HWPX documents: find it, describe it, check what can be checked, take it out.

What is public (docs/editor-notes.md "전자 서명"):

* HWP 5.0 [스펙: 표 3, 3.2.8]: FileHeader bits 7 (서명 정보) and 9 (서명 예비 저장); the streams
  ``DocOptions/DigitalSignature`` and ``PublicKeyInfo``. **Their contents are not described**, so nothing about such a
  signature can be checked here; certificates lying in them as plain DER are shown [추정].
* HWPX: Hancom's published OWPML model names the part ``META-INF/signatures.xml`` with a root ``ocf:signatures``
  [스펙: hwpx-owpml-model] and nothing about what is inside. When the part holds W3C XML Signature elements (as in
  OCF/ODF packages), the digests of the referenced parts are checked here and the signature value in the browser
  (WebCrypto). Whether 한글 writes that form is [추정].

Nothing here says anything about who is trustworthy or about legal effect: no certificate chain, revocation or
time stamp is checked. Nothing is ever signed.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import zlib
from urllib.parse import unquote

from . import safexml as X
from . import x509
from .hwp5 import records as R
from .hwp5.cfb import CompoundFile

DS = "http://www.w3.org/2000/09/xmldsig#"
HWP_FLAGS = R.FLAG_SIGNATURE | (1 << 9)
HWP_STREAMS = ("docoptions/digitalsignature", "docoptions/publickeyinfo", "docoptions/signatureinfo")
HWPX_PART = re.compile(r"^META-INF/[^/]*signatur[^/]*\.(xml|p7s|sig)$", re.I)
MAX_XML = 2 * 1024 * 1024
MAX_SIGNATURES = 10
MAX_REFERENCES = 200
MAX_REFERENCED = 512 * 1024 * 1024  # bytes hashed over all references of a signature

DIGESTS = {DS + "sha1": "sha1", "http://www.w3.org/2001/04/xmlenc#sha256": "sha256",
           "http://www.w3.org/2001/04/xmldsig-more#sha384": "sha384", "http://www.w3.org/2001/04/xmlenc#sha512": "sha512"}
_MORE = "http://www.w3.org/2001/04/xmldsig-more#"
SIGNING = {DS + "rsa-sha1": ("RSA", "SHA-1"), _MORE + "rsa-sha256": ("RSA", "SHA-256"), _MORE + "rsa-sha384": ("RSA", "SHA-384"),
           _MORE + "rsa-sha512": ("RSA", "SHA-512"), _MORE + "ecdsa-sha1": ("EC", "SHA-1"), _MORE + "ecdsa-sha256": ("EC", "SHA-256"),
           _MORE + "ecdsa-sha384": ("EC", "SHA-384"), _MORE + "ecdsa-sha512": ("EC", "SHA-512")}
#: canonicalization algorithm -> exclusive
C14N = {"http://www.w3.org/TR/2001/REC-xml-c14n-20010315": False, "http://www.w3.org/2006/12/xml-c14n11": False,
        "http://www.w3.org/2001/10/xml-exc-c14n#": True}
ENVELOPED = DS + "enveloped-signature"


def _hwp_streams(cfb: CompoundFile) -> list[str]:
    return [n for n in cfb.streams() if n.lower() in HWP_STREAMS]


def _hwpx_parts(pkg) -> list[str]:
    return [n for n in pkg.names() if HWPX_PART.match(n)]


def present(container) -> bool:
    """Whether a compound file or HWPX package says it is signed (header bit, signature stream or part)."""
    if isinstance(container, CompoundFile):
        flags = R.FileHeader.parse(container.read("FileHeader")).flags
        return bool(flags & HWP_FLAGS) or any(n.lower() == HWP_STREAMS[0] for n in container.streams())
    return bool(_hwpx_parts(container))


def remove(container) -> bool:
    """Take the signature out of the compound file or package: streams and header bits, or parts and their entries in
    the manifests. True when there was one."""
    if not present(container):
        return False
    if isinstance(container, CompoundFile):
        for name in _hwp_streams(container):
            container.delete(name)
        header = R.FileHeader.parse(container.read("FileHeader"))
        header.flags &= ~HWP_FLAGS
        container.write("FileHeader", header.to_bytes())
        return True
    gone = _hwpx_parts(container)
    for name in gone:
        container.remove(name)
    paths = {n.lower() for n in gone}
    for listing, attr in (("META-INF/manifest.xml", "full-path"), ("META-INF/container.xml", "full-path"),
                          ("Contents/content.hpf", "href")):
        if listing not in container:
            continue
        try:
            part = container.xml(listing)
        except Exception:  # noqa: BLE001 - a listing that is not XML is left as it is
            continue
        ids, changed = set(), False
        for parent in list(part.root.iter()):
            for child in list(parent):
                value = next((v for k, v in child.attrib.items() if k.rsplit("}", 1)[-1] == attr), "")
                if value.lstrip("/").lower() in paths:
                    ids.add(child.get("id"))
                    parent.remove(child)
                    changed = True
        for parent in list(part.root.iter()):
            for child in list(parent):
                if child.tag.endswith("}itemref") and child.get("idref") in ids:
                    parent.remove(child)
        if changed:
            container.mark_dirty(listing)
    return True


def _public(cert: dict) -> dict:
    return {k: v for k, v in cert.items() if k != "spki"}


def _b64(text: str) -> bytes:
    try:
        return base64.b64decode("".join(text.split()), validate=True)
    except (binascii.Error, ValueError):
        raise X.XmlError("bad base64") from None


def inspect(container) -> dict | None:
    """What can be said about the signature of an open compound file or package; None when there is none."""
    if not present(container):
        return None
    if isinstance(container, CompoundFile):
        return _inspect_hwp(container)
    return _inspect_hwpx(container)


def _inspect_hwp(cfb: CompoundFile) -> dict:
    flags = R.FileHeader.parse(cfb.read("FileHeader")).flags
    certs, streams = [], []
    for name in _hwp_streams(cfb):
        data = cfb.read(name)
        streams.append({"name": name, "size": len(data)})
        found = x509.find_certificates(data)
        if not found:  # some streams are deflated
            try:
                found = x509.find_certificates(R.decompress(data, x509.MAX_SCAN))
            except (zlib.error, R.HwpError):
                pass
        certs += [_public(c) for c in found]
    return {"format": "hwp", "flag": bool(flags & R.FLAG_SIGNATURE), "spare": bool(flags & 1 << 9), "streams": streams,
            "certificates": certs[:4], "signatures": []}


def _inspect_hwpx(pkg) -> dict:
    out = {"format": "hwpx", "parts": _hwpx_parts(pkg), "signatures": [], "problems": []}
    for name in out["parts"]:
        try:
            data = pkg.read(name)
            if len(data) > MAX_XML:
                raise X.XmlError("the signature part is too big")
            root = X.parse(data, MAX_XML)
            found = [el for el in root.iter() if el.local == "Signature" and el.ns == DS]
            if not found:
                out["problems"].append(f"{name}: W3C XML 전자 서명 형식이 아니어서 내용을 확인할 수 없습니다.")
            for el in found[:MAX_SIGNATURES - len(out["signatures"])]:
                out["signatures"].append(_one(pkg, root, el, name))
        except (X.XmlError, RecursionError) as exc:
            out["problems"].append(f"{name}: 읽을 수 없습니다 ({exc}).")
    return out


def _one(pkg, root: X.Node, sig: X.Node, part: str) -> dict:
    info: dict = {"part": part, "signer": None, "signingTime": "", "references": [], "algorithm": "", "covers": "none",
                  "problem": "", "verify": None}
    try:
        cert = None
        for el in sig.iter():
            if el.local == "X509Certificate" and el.ns == DS and cert is None:
                try:
                    cert = x509.certificate(_b64(el.text()))
                except (x509.DerError, IndexError) as exc:
                    info["problem"] = f"인증서를 읽을 수 없습니다 ({exc})."
            elif el.local == "SigningTime" and not info["signingTime"]:
                info["signingTime"] = el.text().strip()[:40]
        if cert:
            info["signer"] = _public(cert)
        signed = sig.find("SignedInfo", DS)
        if signed is None:
            raise X.XmlError("SignedInfo가 없습니다")
        method = signed.find("CanonicalizationMethod", DS)
        scheme = signed.find("SignatureMethod", DS)
        refs = signed.findall("Reference", DS)
        if method is None or scheme is None or not refs or len(refs) > MAX_REFERENCES:
            raise X.XmlError("SignedInfo의 모양이 올바르지 않습니다")
        info["algorithm"] = scheme.attrs.get("Algorithm", "")[:120]
        budget = [MAX_REFERENCED]
        info["references"] = [_reference(pkg, root, sig, ref, budget) for ref in refs]
        sections = [n for n in pkg.names() if re.match(r"Contents/(section\d+|header)\.xml$", n, re.I)]
        good = {r["part"] for r in info["references"] if r["status"] == "ok"}
        info["covers"] = "all" if sections and all(n in good for n in sections) else "some" if good & set(sections) else "none"
        value = sig.find("SignatureValue", DS)
        known = SIGNING.get(info["algorithm"])
        c14n = C14N.get(method.attrs.get("Algorithm", ""))
        if value is not None and cert is not None and known is not None and c14n is not None and cert["keyType"] == known[0]:
            info["verify"] = {"type": known[0], "hash": known[1], "curve": cert["curve"],
                              "data": base64.b64encode(X.canonical(signed, exclusive=c14n, inclusive_prefixes=_prefixes(method),
                                                                   limit=MAX_XML)).decode(),
                              "signature": base64.b64encode(_b64(value.text())).decode(),
                              "key": base64.b64encode(cert["spki"]).decode()}
    except (X.XmlError, RecursionError) as exc:
        info["problem"] = f"서명을 읽을 수 없습니다 ({exc})."
    return info


def _prefixes(el: X.Node) -> tuple:
    inner = next((c for c in el.iter() if c.local == "InclusiveNamespaces"), None)
    return tuple(inner.attrs.get("PrefixList", "").split()[:50]) if inner else ()


def _reference(pkg, root: X.Node, sig: X.Node, ref: X.Node, budget: list) -> dict:
    """One ds:Reference: "ok", "changed", "missing" (no such part) or "unchecked"."""
    uri = ref.attrs.get("URI", "")[:300]
    out = {"uri": uri, "part": "", "status": "unchecked"}
    method, value = ref.find("DigestMethod", DS), ref.find("DigestValue", DS)
    algorithm = DIGESTS.get(method.attrs.get("Algorithm", "")) if method is not None else None
    transforms = ref.find("Transforms", DS)
    steps = transforms.findall("Transform", DS) if transforms is not None else []
    if algorithm is None or value is None or len(steps) > 3:
        return out
    names = [t.attrs.get("Algorithm", "") for t in steps]
    if any(n not in C14N and n != ENVELOPED for n in names):
        return out
    canon = next((t for t in steps if t.attrs.get("Algorithm") in C14N), None)
    exclusive = C14N[canon.attrs["Algorithm"]] if canon is not None else False
    prefixes = _prefixes(canon) if canon is not None else ()
    try:
        if uri.startswith("#"):
            targets = [el for el in root.iter() if uri[1:] in (el.attrs.get("Id"), el.attrs.get("ID"), el.attrs.get("id"))]
            if len(targets) != 1:  # none, or an ambiguous id
                return out
            data = X.canonical(targets[0], exclusive=exclusive, inclusive_prefixes=prefixes,
                               skip=sig if ENVELOPED in names else None, limit=MAX_XML)
        else:
            path = unquote(uri)
            if "://" in path or path.startswith(("http:", "https:", "file:")) or not path or ENVELOPED in names:
                return out
            path = path.removeprefix("../").lstrip("/")  # relative to the root of the package (OCF)
            if path not in pkg:
                return out | {"part": path, "status": "missing"}
            out["part"] = path
            data = pkg.read(path)
            budget[0] -= len(data)
            if budget[0] < 0:
                return out
            if canon is not None:
                data = X.canonical(X.parse(data), exclusive=exclusive, inclusive_prefixes=prefixes)
        out["status"] = "ok" if hashlib.new(algorithm, data).digest() == _b64(value.text()) else "changed"
    except (X.XmlError, RecursionError):
        pass
    return out
