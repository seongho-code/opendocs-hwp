"""보안 > 개인 정보 보호: the patterns (js/privacylib.js, run with node), and 개인 정보 보안 문서 on the server: FileHeader bit 13
written on request (HWP 5.0 only), shown when present, and %cpr fields kept byte for byte. What 한글 stores for such a
document beyond the bit and the field id is not public, so there is nothing else to test (see privacy.py)."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import threading
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument, privacy as PV
from opendocs_hwp.app.server import EditorServer, Session, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp

from compare_lib import fmt_bytes, texts
from test_editor_fields import hwpx_multi
from test_editor_server import request

node = shutil.which("node")


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def checks():
    if node is None:
        pytest.skip("node is not installed")
    run = subprocess.run([node, str(Path(__file__).with_name("privacy_check.mjs"))], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_every_kind_is_found_and_plain_numbers_are_not(checks):
    p = checks["positive"]
    assert p["rrn"] == ["rrn:900101-1234567"] and p["frn"] == ["frn:900101-5234567"]
    # without the hyphen only a number with a good check digit is one; the check can be asked for with the hyphen too
    assert p["rrnNoHyphenBadCheck"] == [] and p["rrnNoHyphenGoodCheck"] == ["rrn:9001011234568"]
    assert p["rrnCheckOn"] == [] and p["rrnCheckOnGood"] == ["rrn:900101-1234568"]
    assert p["mobile"] == ["mobile:010-1234-5678", "mobile:01012345678", "mobile:010.1234.5678", "mobile:+82 10-1234-5678"]
    assert p["phone"] == ["phone:02-123-4567", "phone:031-123-4567", "phone:(02) 1234-5678", "phone:070-1234-5678"]
    assert p["email"] == ["email:hong.gildong+x@example.co.kr"]
    assert p["card"] == ["card:4111-1111-1111-1111", "card:4111111111111111", "card:3782-822463-10005"]  # the Luhn-bad ones are left out
    assert p["account"] == ["account:110-123-456789", "account:123-456-7890", "account:12345678901234", "account:12345678901"]
    assert p["passport"] == ["passport:M12345678", "passport:A1234567"]
    assert p["license"] == ["license:11-12-345678-90", "license:서울 11-12-345678-90"]
    assert p["ip"] == ["ip:192.168.0.1", "ip:10.0.0.255"]
    assert p["birth"] == ["birth:1990.01.15", "birth:1985년 2월 28일"] and p["birthAny"] == ["birth:2024-03-01"]
    assert p["custom"] == ["custom:사번:AB-1234", "custom:리터럴:ab-1234"]
    assert checks["plain"] == []  # dates, times, prices, ids, versions, long numbers without a check
    assert checks["off"] == ["email:a@b.com"]  # a kind that is off is not looked for
    assert checks["overlap"] == ["mobile:010-1234-5678", "license:11-12-345678-90", "card:4111-1111-1111-1111"]  # not also 계좌 번호


def test_masking_checks_and_limits(checks):
    m = checks["mask"]
    assert m == {"digits": "900101-*******", "none": "******-*******", "email": "ho##@#.###", "korean": "XX XX-XX-XXXXXX-XX"}
    ok = [c.get("error") is None for c in checks["checks"]["mask"]]
    assert ok == [True, False, False, False, False, False, False, False, True]
    assert checks["checks"]["custom"] == ["bad", "bad", "bad", "ok", "bad", "bad"]  # bad regex, empty match, nested quantifier, too long, empty
    assert checks["checks"]["clean"] == 2
    assert checks["checks"]["luhn"] == [True, False, False] and checks["checks"]["rrn"] == [True, False]
    assert checks["big"]["count"] == 4000 and checks["big"]["ms"] < 3000


# -- 개인 정보 보안 문서 -------------------------------------------------------------------------------------------------------


def hwp_doc(*lines: str) -> bytes:
    d = HwpxDocument()
    for line in lines or ("주민번호 900101-1234567", "끝"):
        d.add_paragraph(line)
    return d.to_hwp_bytes()


def flags_of(data: bytes) -> int:
    return R.FileHeader.parse(CompoundFile.open(data).read("FileHeader")).flags


def open_path(server, path):
    status, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    assert status == 200, doc
    return doc


def save(server, doc, *, path=None, privacy=None, expect=200):
    body = {"model": doc["model"]}
    if path is not None:
        body["path"] = str(path)
    if privacy is not None:
        body["privacy"] = privacy
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", body)
    assert status == expect, out
    return out


def test_the_bit_is_written_shown_kept_and_cleared(server, tmp_path):
    path = tmp_path / "보안.hwp"
    path.write_bytes(hwp_doc())
    doc = open_path(server, path)
    assert "privacy" not in doc and not flags_of(path.read_bytes()) & PV.FLAG
    out = save(server, doc, privacy=True)
    assert out["privacy"] == {"flag": True, "fields": 0}
    data = path.read_bytes()
    assert flags_of(data) & PV.FLAG and [str(i) for i in validate_hwp(data) if i.severity == "error"] == []
    assert texts(load(data).export()) == texts(load(hwp_doc()).export())
    # a normal save keeps it (privacy not given), and a new session shows it
    out = save(server, doc)
    assert out["privacy"]["flag"] and flags_of(path.read_bytes()) & PV.FLAG
    again = Session().open(str(path)).info()
    assert again["privacy"] == {"flag": True, "fields": 0} and HwpFile.open(path.read_bytes()).header.flags & PV.FLAG
    # an unchanged save of a marked file leaves the header bytes as they were
    cfb = CompoundFile.open(path.read_bytes())
    header = cfb.read("FileHeader")
    save(server, doc)
    assert CompoundFile.open(path.read_bytes()).read("FileHeader") == header
    out = save(server, doc, privacy=False)
    assert "privacy" not in out and not flags_of(path.read_bytes()) & PV.FLAG


def test_hwpx_has_no_such_mark_and_a_converted_save_can_carry_it(server, tmp_path):
    path = tmp_path / "문서.hwpx"
    path.write_bytes(HwpxDocument().to_bytes())
    doc = open_path(server, path)
    out = save(server, doc, privacy=True, expect=400)
    assert ".hwp" in out["error"]
    # saving the HWPX document as .hwp with the mark writes the bit on the converted file
    target = tmp_path / "변환.hwp"
    out = save(server, doc, path=target, privacy=True)
    assert out["privacy"]["flag"] and flags_of(target.read_bytes()) & PV.FLAG
    # later saves of this document as .hwp keep it; as .hwpx they do not (and do not fail)
    save(server, doc)
    assert flags_of(target.read_bytes()) & PV.FLAG
    other = tmp_path / "다시.hwpx"
    out = save(server, doc, path=other)
    assert "privacy" not in out


@pytest.mark.parametrize("value", [1, "yes", [], {}, 0.5])
def test_a_privacy_value_that_is_no_boolean_is_a_400(server, tmp_path, value):
    path = tmp_path / "a.hwp"
    path.write_bytes(hwp_doc())
    doc = open_path(server, path)
    before = path.read_bytes()
    status, out, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "privacy": value})
    assert status == 400 and "privacy" in out["error"]
    assert path.read_bytes() == before


def test_a_refused_save_leaves_the_bit_and_the_adapter_as_they_were(server, tmp_path):
    path = tmp_path / "a.hwp"
    path.write_bytes(hwp_doc())
    doc = open_path(server, path)
    bad = json.loads(json.dumps(doc["model"]))
    for p in bad["sections"][0]["paragraphs"]:
        for it in p["items"]:
            if "t" in it:
                it["cs"] = 99999
    before = path.read_bytes()
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": bad, "privacy": True})
    assert status == 400 and path.read_bytes() == before
    held = server.session.doc(doc["id"])
    assert held.restore_failures == 0 and not held.adapter.file.header.flags & PV.FLAG
    assert not flags_of(held.adapter.to_bytes()) & PV.FLAG
    save(server, doc)  # the next save works and is unmarked
    assert not flags_of(path.read_bytes()) & PV.FLAG


def with_cpr(data: bytes) -> bytes:
    """A click-here field of the built test document turned into a %cpr field (control id in the records and in the text)."""
    cfb = CompoundFile.open(data)
    raw = R.decompress(cfb.read("BodyText/Section0"))
    assert raw.count(b"klc%") >= 2
    cfb.write("BodyText/Section0", R.compress(raw.replace(b"klc%", b"rpc%")))
    return cfb.to_bytes()


def section_records(data: bytes) -> list[bytes]:
    raw = R.decompress(CompoundFile.open(data).read("BodyText/Section0"))
    return [R.serialize_records([r]) for r in R.parse_records(raw)]


def test_cpr_fields_are_counted_shown_and_kept_byte_for_byte(server, tmp_path):
    data = with_cpr(hwpx_to_hwp(hwpx_multi()))
    assert PV.count_fields(CompoundFile.open(data)) == 1  # one CTRL_HEADER per field (the end is a character of the text)
    path = tmp_path / "cpr.hwp"
    path.write_bytes(data)
    doc = open_path(server, path)
    assert doc["privacy"] == {"flag": False, "fields": 1} and doc["privacy"]["flag"] is False
    fields = [it for s in doc["model"]["sections"] for p in s["paragraphs"] for it in p["items"] if it.get("kind") == "fieldBegin"]
    assert fields and fields[0]["fieldType"] == "PRIVATE_INFO_SECURITY" and fields[0]["ctrlId"] == "%cpr"
    before = section_records(path.read_bytes())
    save(server, doc)
    assert section_records(path.read_bytes()) == before
    # an edit elsewhere leaves the field's records alone
    edited = json.loads(json.dumps(doc["model"]))
    last = edited["sections"][0]["paragraphs"][-1]
    last["items"] = [dict(i, t=i["t"] + "!") if "t" in i else i for i in last["items"]]
    save_out = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": edited})
    assert save_out[0] == 200
    after = section_records(path.read_bytes())
    cpr = [r for r in after if b"rpc%" in r[:12]]
    assert cpr and cpr == [r for r in before if b"rpc%" in r[:12]]
    # set the bit as well
    out = save(server, doc, privacy=True)
    assert out["privacy"] == {"flag": True, "fields": 1}
    assert [r for r in section_records(path.read_bytes()) if b"rpc%" in r[:12]] == cpr
    ok = [str(i) for i in validate_hwp(path.read_bytes()) if i.severity == "error"]
    assert ok == []


def test_cpr_fields_go_through_conversion_as_fields(tmp_path):
    from opendocs_hwp.hwp5.to_hwpx import convert

    data = with_cpr(hwpx_to_hwp(hwpx_multi()))
    hwpx = convert(data)
    model = load(hwpx).export()
    types = [it.get("fieldType") for s in model["sections"] for p in s["paragraphs"] for it in p["items"] if it.get("kind") == "fieldBegin"]
    assert types == ["PRIVATE_INFO_SECURITY"]  # [추정] the OWPML type name follows the FIELD_* naming of the spec
    assert texts(model) == texts(load(data).export())


def test_the_privacy_info_shows_in_the_document_listing(server, tmp_path):
    path = tmp_path / "x.hwp"
    path.write_bytes(hwp_doc())
    doc = open_path(server, path)
    save(server, doc, privacy=True)
    status, docs, _ = request(server, "GET", "/api/docs")
    assert status == 200 and docs[0]["privacy"] == {"flag": True, "fields": 0}


def test_a_file_without_the_mark_is_byte_identical_after_the_new_code_saves_it(tmp_path):
    s = Session()
    path = tmp_path / "a.hwp"
    data = hwp_doc()
    path.write_bytes(data)
    doc = s.open(str(path))
    s.save(doc, doc.adapter.export(), None)
    first = path.read_bytes()
    s.save(doc, doc.adapter.export(), None)
    assert path.read_bytes() == first
    assert CompoundFile.open(first).read("FileHeader") == CompoundFile.open(data).read("FileHeader")
