"""전자 서명, 파일 지문, 문서 스크립트 and 한글's history text (signature.py, x509.py, safexml.py, docscripts.py and the server).
The browser side is in test_editor_security_e2e.py. All input is built here (signature_build.py)."""

from __future__ import annotations

import hashlib
import json
import random
import struct

import pytest

from opendocs_hwp import docscripts as DS, history as H, safexml as X, signature as SIG, x509
from opendocs_hwp.app.server import Session, container, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.to_hwpx import convert_ex as hwp_to_hwpx
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

import signature_build as B
from test_editor_server import request
from test_editor_history import server, with_text  # noqa: F401  (fixture)

FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def cont(data: bytes):
    c = H.open_bytes(data)
    return c.cfb if c.format == "hwp" else c.pkg


def valid(data: bytes) -> None:
    errors = validate_hwp(data) if data[:4] != b"PK\x03\x04" else validate_hwpx(data)
    assert [str(i) for i in errors if i.severity == "error"] == []


def opened(server, tmp_path, data: bytes, ext: str):
    path = tmp_path / ("문서." + ext)
    path.write_bytes(data)
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc, path


def post(server, doc, what, body=None, expect=200):
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/{what}", body or {})
    assert status == expect, out
    return out


# -- Canonical XML and certificates --------------------------------------------------------------------------------


def test_canonical_xml():
    root = X.parse(b'<?xml version="1.0"?><a:r xmlns:a="urn:a" xmlns:b="urn:b" xml:lang="ko">'
                   b'<a:c z="2" b:y="1" a="&#9;&quot;&lt;">x&gt;\r\n<!--no--><e xmlns="urn:e"/></a:c></a:r>')
    child = root.find("c")
    assert X.canonical(child) == (b'<a:c xmlns:a="urn:a" xmlns:b="urn:b" a="&#x9;&quot;&lt;" z="2" xml:lang="ko" b:y="1">x&gt;\n'
                                  b'<e xmlns="urn:e"></e></a:c>')
    assert X.canonical(child, exclusive=True) == (b'<a:c xmlns:a="urn:a" xmlns:b="urn:b" a="&#x9;&quot;&lt;" z="2" b:y="1">x&gt;\n'
                                                  b'<e xmlns="urn:e"></e></a:c>')


@pytest.mark.parametrize("data", [
    b'<!DOCTYPE a [<!ENTITY x "xxxxxxxxxx"><!ENTITY y "&x;&x;&x;&x;">]><a>&y;</a>', b'<!DOCTYPE a SYSTEM "file:///etc/passwd"><a/>',
    b"<a>" * 500 + b"</a>" * 500, b"<a>", b"\xff\xfe<", b'<?xml version="1.0" encoding="no-such"?><a/>'],
    ids=["entities", "external", "deep", "open", "utf16", "encoding"])
def test_xml_is_refused(data):
    with pytest.raises(X.XmlError):
        X.parse(data)


def test_certificate_is_read():
    cert = x509.certificate(B.certificate())
    assert cert["subject"] == {"O": "시험 기관", "CN": "홍길동"} and cert["issuer"]["CN"] == "시험 인증기관"
    assert (cert["notBefore"], cert["notAfter"], cert["serial"], cert["keyType"]) == (
        "2026-01-01T00:00:00Z", "2036-01-01T00:00:00Z", "1234", "RSA")
    assert cert["spki"] == B.FAKE_SPKI
    assert x509.find_certificates(b"junk\x30\x82\xff\xff" + B.certificate() + b"tail")[0]["serial"] == "1234"


def test_damaged_certificates_only_raise_their_error():
    rnd = random.Random(7)
    good = B.certificate()
    for _ in range(1500):
        data = bytearray(good)
        for _ in range(rnd.randint(1, 6)):
            data[rnd.randrange(len(data))] = rnd.randrange(256)
        data = bytes(data[:rnd.randrange(1, len(data) + 1)] if rnd.random() < 0.3 else data)
        try:
            x509.certificate(data)
        except (x509.DerError, IndexError):
            pass
        x509.find_certificates(data)


# -- what is said about a signature ---------------------------------------------------------------------------------


def test_hwpx_signature_is_described_and_its_digests_checked():
    data = B.signed_hwpx()
    found = SIG.inspect(cont(data))
    sig = found["signatures"][0]
    assert found["parts"] == [B.SIG_PART] and sig["signer"]["subject"]["CN"] == "홍길동"
    assert sig["signingTime"] == "2026-12-01T09:00:00Z" and sig["covers"] == "all"
    assert [r["status"] for r in sig["references"]] == ["ok", "ok"]
    assert sig["verify"]["type"] == "RSA" and sig["verify"]["hash"] == "SHA-256"
    pkg = HwpxPackage.open(data)
    pkg.write("Contents/section0.xml", pkg.read("Contents/section0.xml") + b" ")
    pkg.remove("Contents/header.xml")
    sig = SIG.inspect(pkg)["signatures"][0]
    assert [r["status"] for r in sig["references"]] == ["missing", "changed"] and sig["covers"] == "none"


def test_hwp_signature_shows_the_certificate_it_holds():
    found = SIG.inspect(cont(B.signed_hwp()))
    assert found["flag"] and found["certificates"][0]["subject"]["CN"] == "홍길동" and found["signatures"] == []
    assert SIG.inspect(cont(B.signed_hwp(stream=b"\x00" * 64)))["certificates"] == []


@FORMATS
def test_removing_a_signature(hwp):
    c = cont(B.signed_hwp() if hwp else B.signed_hwpx())
    assert SIG.present(c) and SIG.remove(c) and not SIG.present(c) and not SIG.remove(c) and SIG.inspect(c) is None
    if hwp:
        assert not [n for n in c.streams() if n.startswith("DocOptions/Digital") or n.startswith("DocOptions/Public")]
        assert not R.FileHeader.parse(c.read("FileHeader")).flags & SIG.HWP_FLAGS
    valid(c.to_bytes())


def test_listed_signature_part_leaves_the_manifest():
    pkg = HwpxPackage.open(B.signed_hwpx())
    pkg.add_manifest_item("sig", B.SIG_PART, "application/xml", embedded=False)
    SIG.remove(pkg)
    assert B.SIG_PART.encode() not in pkg.read("Contents/content.hpf")
    valid(pkg.to_bytes())


@pytest.mark.parametrize("part", [
    b"not xml", b"<a/>", b'<!DOCTYPE x><x/>', b"<ds:Signature xmlns:ds='http://www.w3.org/2000/09/xmldsig#'/>",
    b"x" * (3 * 1024 * 1024)], ids=["text", "other", "dtd", "empty", "huge"])
def test_a_broken_signature_part_is_reported_not_an_error(server, tmp_path, part):
    doc, _ = opened(server, tmp_path, B.with_part(B.document(), B.SIG_PART, part), "hwpx")
    assert doc["signature"] is True
    found = post(server, doc, "security")["signature"]
    assert found["problems"] or found["signatures"][0]["problem"]


def test_fuzzed_signature_parts_never_raise():
    rnd = random.Random(3)
    base = B.document()
    good = B.signature_xml(B.signed_info(base), B.certificate())
    for _ in range(300):
        data = bytearray(good)
        for _ in range(rnd.randint(1, 5)):
            at = rnd.randrange(len(data))
            data[at:at + rnd.randint(0, 40)] = rnd.choice([b"", b"<", b">", b"&", b'"', bytes([rnd.randrange(256)]), good[:rnd.randrange(60)]])
        pkg = HwpxPackage.open(base)
        pkg.write(B.SIG_PART, bytes(data))
        SIG.inspect(pkg)


# -- opening and saving -------------------------------------------------------------------------------------------------


@FORMATS
def test_unchanged_signed_document_keeps_its_bytes(server, tmp_path, hwp):
    data = B.signed_hwp() if hwp else B.signed_hwpx()
    doc, path = opened(server, tmp_path, data, "hwp" if hwp else "hwpx")
    assert doc["signature"] is True
    res = post(server, doc, "save", {"model": doc["model"]})
    assert res["signature"] is True and path.read_bytes() == data
    copy = path.with_name("사본" + path.suffix)
    post(server, doc, "save", {"model": doc["model"], "path": str(copy)})
    assert copy.read_bytes() == data


@FORMATS
def test_changed_signed_document_asks_then_removes_the_signature(server, tmp_path, hwp):
    data = B.signed_hwp() if hwp else B.signed_hwpx()
    doc, path = opened(server, tmp_path, data, "hwp" if hwp else "hwpx")
    model = with_text(doc["model"], "고친 글")
    refused = post(server, doc, "save", {"model": model}, expect=400)
    assert "[signature-choice]" in refused["error"] and path.read_bytes() == data
    res = post(server, doc, "save", {"model": model, "signature": "remove"})
    assert "signature" not in res and any("서명" in w for w in res["warnings"])
    saved = path.read_bytes()
    assert not SIG.present(cont(saved))
    valid(saved)
    post(server, doc, "save", {"model": model})  # nothing left to ask


@FORMATS
def test_conversion_of_a_signed_document(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, B.signed_hwp() if hwp else B.signed_hwpx(), "hwp" if hwp else "hwpx")
    other = path.with_suffix(".hwpx" if hwp else ".hwp")
    post(server, doc, "save", {"model": doc["model"], "path": str(other)}, expect=400)
    post(server, doc, "save", {"model": doc["model"], "path": str(other), "signature": "remove"})
    assert not SIG.present(cont(other.read_bytes()))
    # the library's converters say that they leave it out
    if hwp:
        assert any("서명" in w for w in hwp_to_hwpx(B.signed_hwp())[1])
    else:
        warnings: list = []
        hwpx_to_hwp(B.signed_hwpx(), warnings=warnings)
        assert any("서명" in w for w in warnings)


@FORMATS
def test_what_is_made_from_a_signed_document_is_not_signed(server, tmp_path, hwp):
    doc, path = opened(server, tmp_path, B.signed_hwp() if hwp else B.signed_hwpx(), "hwp" if hwp else "hwpx")
    dist = path.with_name("배포.hwp")
    res = post(server, doc, "distribution", {"model": doc["model"], "path": str(dist), "password": "pw"})
    assert any("서명" in w for w in res["warnings"]) and not SIG.present(cont(dist.read_bytes()))
    assert not SIG.present(cont(server.session.scratch_bytes(server.session.doc(doc["id"]), doc["model"])))
    post(server, doc, "history/clear", expect=400)
    post(server, doc, "history/save", {"model": doc["model"], "description": "판"}, expect=400)
    post(server, doc, "history/save", {"model": doc["model"], "description": "판", "signature": "remove"})
    assert not SIG.present(cont(path.read_bytes()))


def test_file_fingerprint(server, tmp_path):
    data = B.document()
    doc, path = opened(server, tmp_path, data, "hwpx")
    out = post(server, doc, "security")
    assert out == {"signature": None, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    status, new, _ = request(server, "POST", "/api/new", {})
    assert post(server, new, "security")["sha256"] == ""


def test_cli_fill_removes_the_signature(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    for k, data in enumerate((B.signed_hwpx(), B.signed_hwp())):
        src = tmp_path / f"s{k}{'.hwp' if k else '.hwpx'}"
        src.write_bytes(data)
        out = src.with_name("out" + src.suffix)
        assert main(["fill", str(src), str(out), "--replace", "둘째=셋째"]) == 0
        assert not SIG.present(cont(out.read_bytes())) and "서명" in capsys.readouterr().err


# -- document scripts ---------------------------------------------------------------------------------------------------


@FORMATS
def test_scripts_are_read_removed_and_put_back(server, tmp_path, hwp):
    data = B.scripted_hwp() if hwp else B.scripted_hwpx()
    doc, path = opened(server, tmp_path, data, "hwp" if hwp else "hwpx")
    assert doc["model"]["script"] is True
    out = post(server, doc, "scripts")
    assert out["has"] and [p["text"] for p in out["parts"]] == B.SCRIPT[:2] and out["unreadable"] == []
    post(server, doc, "save", {"model": doc["model"]})
    assert DS.has(cont(path.read_bytes()))
    post(server, doc, "save", {"model": doc["model"] | {"script": False}})
    saved = path.read_bytes()
    valid(saved)
    c = cont(saved)
    assert not DS.has(c) and not [n for n in (c.streams() if hwp else c.names()) if n.startswith("Scripts/")]
    if hwp:
        assert not R.FileHeader.parse(c.read("FileHeader")).flags & R.FLAG_SCRIPT
    assert post(server, doc, "scripts") == {"has": False, "parts": [], "unreadable": [], "removedInFile": True}
    post(server, doc, "save", {"model": doc["model"]})  # undone after the save: they come back
    back = path.read_bytes()
    valid(back)
    assert [p["text"] for p in DS.read(cont(back))["parts"]] == B.SCRIPT[:2]
    if hwp:
        assert R.FileHeader.parse(cont(back).read("FileHeader")).flags & R.FLAG_SCRIPT


def test_empty_scripts_of_hangul_are_not_a_script():
    c = cont(hwpx_to_hwp(B.document()))
    stubs = ["var Documents = XHwpDocuments;\r\nvar Document = Documents.Active_XHwpDocument;\r\n",
             "function OnDocument_New()\r\n{\r\n\t//todo : \r\n}\r\n\r\n", "", ""]
    c.write("Scripts/DefaultJScript", R.compress(DS.SC.build(stubs)))
    assert DS.read(c) == {"has": False, "parts": [], "unreadable": []}
    assert "script" not in load(c.to_bytes()).export()


@pytest.mark.parametrize("raw", [b"", b"\xff\xff\xff\xff", struct.pack("<I", 1 << 31) + b"ab", b"\x00" * 7, None],
                         ids=["empty", "end", "length", "short", "bomb"])
def test_broken_script_streams(server, tmp_path, raw):
    c = cont(hwpx_to_hwp(B.document()))
    c.write("Scripts/DefaultJScript", R.compress(bytes(64 * 1024 * 1024) if raw is None else raw))
    doc, path = opened(server, tmp_path, c.to_bytes(), "hwp")
    out = post(server, doc, "scripts")
    assert out["has"] and out["unreadable"] == ["Scripts/DefaultJScript"]
    post(server, doc, "save", {"model": doc["model"] | {"script": False}})
    assert not DS.has(cont(path.read_bytes()))


def test_a_long_script_is_cut_for_reading(server, tmp_path):
    pkg = HwpxPackage.open(B.scripted_hwpx())
    pkg.write("Scripts/sourceScripts.js", ("a" * 300_000).encode("utf-16-le"))
    pkg.write("Scripts/other.bin", b"\xff")
    doc, _ = opened(server, tmp_path, pkg.to_bytes(), "hwpx")
    out = post(server, doc, "scripts")
    part = out["parts"][1]
    assert part["truncated"] and part["length"] == 300_000 and len(part["text"]) == DS.MAX_SHOWN
    assert out["unreadable"] == ["Scripts/other.bin"]


def test_a_bad_script_value_is_refused(server, tmp_path):
    doc, _ = opened(server, tmp_path, B.scripted_hwpx(), "hwpx")
    post(server, doc, "save", {"model": doc["model"] | {"script": "yes"}}, expect=400)


# -- 한글's document history: the HWPML document kept with it -----------------------------------------------------------

HWPML = ('<?xml version="1.0" encoding="UTF-8" standalone="no"?><HWPML Version="2.8"><BODY><SECTION><P><TEXT><CHAR>마지막 '
         '<TAB/>문서</CHAR></TEXT></P><P><TEXT><TABLE><ROW><CELL><PARALIST><P><TEXT><CHAR>칸</CHAR></TEXT></P></PARALIST></CELL>'
         "</ROW></TABLE></TEXT></P></SECTION></BODY></HWPML>")


def test_hwpx_history_last_document_text(server, tmp_path):
    pkg = HwpxPackage.open(B.document())
    pkg.write("DocHistory/historylastdoc.hml", HWPML.encode())
    pkg.add_manifest_item("historylastdoc", "DocHistory/historylastdoc.hml", "application/hwpml+xml", embedded=False)
    doc, path = opened(server, tmp_path, pkg.to_bytes(), "hwpx")
    versions = post(server, doc, "history/list")["versions"]
    assert [(v["kind"], v["hasText"], v["restorable"]) for v in versions] == [("lastdoc", True, False)]
    out = post(server, doc, "history/text", {"n": -1, "kind": "lastdoc"})
    assert out["text"] == "마지막 \t문서\n\n칸"
    post(server, doc, "history/clear")
    saved = path.read_bytes()
    assert "DocHistory/historylastdoc.hml" not in HwpxPackage.open(saved).names()
    valid(saved)


@pytest.mark.parametrize("body", [b"<!DOCTYPE HWPML [<!ENTITY a 'b'>]><HWPML>&a;</HWPML>", b"<html/>", b"\x00"])
def test_bad_history_document_is_refused(server, tmp_path, body):
    pkg = HwpxPackage.open(B.document())
    pkg.write("DocHistory/historylastdoc.hml", body)
    doc, _ = opened(server, tmp_path, pkg.to_bytes(), "hwpx")
    post(server, doc, "history/text", {"n": -1, "kind": "lastdoc"}, expect=400)
    post(server, doc, "history/text", {"n": "x", "kind": "lastdoc"}, expect=400)
    post(server, doc, "history/text", {"n": 3, "kind": "hancom"}, expect=400)


def test_hwp_history_entry_with_a_readable_last_document(server, tmp_path):
    def rec(tag, data):
        return R.serialize_records([R.Record(tag, 0, data)])

    c = cont(hwpx_to_hwp(B.document()))
    stream = (rec(0x10, struct.pack("<HI", 0x21, 0)) + rec(0x20, struct.pack("<I", 2)) + rec(0x31, HWPML.encode("utf-16-le"))
              + rec(0x11, b""))
    c.write("DocHistory/VersionLog2", R.compress(stream))
    doc, _ = opened(server, tmp_path, c.to_bytes(), "hwp")
    v = post(server, doc, "history/list")["versions"][0]
    assert (v["kind"], v["n"], v["hasText"]) == ("hancom", 2, True)
    assert post(server, doc, "history/text", {"n": 2, "kind": "hancom"})["text"].startswith("마지막")


def test_scripts_of_our_own_distribution_document_are_still_read():
    from opendocs_hwp.hwp5.distribution import make_distribution

    a = load(make_distribution(B.scripted_hwp()))
    assert [p["text"] for p in DS.read(a.file.cfb)["parts"]] == B.SCRIPT[:2]
