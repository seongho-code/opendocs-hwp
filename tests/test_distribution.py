"""배포용 문서 (distribution documents): AES, the ViewText key, read-only policy, converting, the editor.

Fixtures are made here from an ordinary document: its section stream is encrypted into ViewText/Section0
the way the spec describes (see hwp5/distribution.py), so no 한글-made file is needed for most tests.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwp5 import aes
from opendocs_hwp.hwp5 import distribution as D
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.cfb import CompoundFile
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.records import HwpError
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.validate import validate_hwpx

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def distribution_of(hwp_bytes: bytes, bits: int = 0, seed: int = 0x1234ABCD) -> bytes:
    """An ordinary HWP document turned into a 배포용 문서: sections move (encrypted) to ViewText."""
    cfb = CompoundFile.open(hwp_bytes)
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    header.flags |= R.FLAG_DISTRIBUTION
    cfb.write("FileHeader", header.to_bytes())
    for name in [n for n in cfb.streams() if n.startswith("BodyText/Section")]:
        real = cfb.read(name)
        cfb.write("ViewText/" + name.split("/")[1], D.build_stream(real, seed=seed, restriction_bits=bits))
        cfb.write(name, R.compress(R.serialize_records([])) if header.compressed else b"")  # placeholder body
    return cfb.to_bytes()


def plain_hwp() -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("배포용 문서 본문", bold=True)
    doc.add_paragraph("둘째 문단 abc 123")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    return doc.to_hwp_bytes()


# -- AES -------------------------------------------------------------------------------------------------------------


def test_aes128_fips197_vectors():
    key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
    plain = bytes.fromhex("00112233445566778899aabbccddeeff")
    cipher = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")  # FIPS-197 Appendix C.1
    assert aes.encrypt_ecb(plain, key) == cipher
    assert aes.decrypt_ecb(cipher, key) == plain
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")  # Appendix B / SP 800-38A F.1.1 (ECB-AES128)
    blocks = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a" "ae2d8a571e03ac9c9eb76fac45af8e51")
    expect = bytes.fromhex("3ad77bb40d7a3660a89ecaf32466ef97" "f5d3d58503b9699de785895a96fdbaaf")
    assert aes.encrypt_ecb(blocks, key) == expect
    assert aes.decrypt_ecb(expect, key) == blocks


def test_aes_sbox_known_values_and_key_schedule():
    assert aes.SBOX[0x00] == 0x63 and aes.SBOX[0x53] == 0xED and aes.RSBOX[0x63] == 0x00
    rk = aes.expand_key(bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c"))
    assert bytes(rk[10]).hex() == "d014f9a8c9ee2589e13f0cc8b6630ca6"  # FIPS-197 Appendix A.1, last round key


def test_aes_rejects_bad_sizes():
    with pytest.raises(ValueError):
        aes.expand_key(b"short")
    with pytest.raises(ValueError):
        aes.decrypt_ecb(b"x" * 15, b"k" * 16)


# -- the ViewText record -----------------------------------------------------------------------------------------------


def test_stream_roundtrip_and_flags():
    payload = b"records " * 33
    raw = D.build_stream(payload, seed=0xDEADBEEF, restriction_bits=0x8001)
    info, plain = D.decrypt_stream(raw)
    assert plain == payload
    assert info.seed == 0xDEADBEEF and info.restriction_bits == 0x8001 and info.restricted
    assert not info.copy_allowed and not info.print_allowed and not info.convert_allowed
    free, _ = D.decrypt_stream(D.build_stream(payload, restriction_bits=0))
    assert free.convert_allowed and free.copy_allowed and free.print_allowed


def test_record_header_is_checked():
    with pytest.raises(HwpError):
        D.decrypt_stream(b"\x00" * 300)
    with pytest.raises(HwpError):
        D.decrypt_stream(b"\x00" * 10)


# -- HwpFile -----------------------------------------------------------------------------------------------------------


def test_distribution_document_opens_and_reads_like_bodytext():
    plain = HwpFile.open(plain_hwp())
    dist = HwpFile.open(distribution_of(plain_hwp(), bits=0x8001))
    assert dist.distribution is not None and dist.distribution.restricted
    assert dist.text == plain.text
    assert "배포용 문서 본문" in dist.text
    assert len(dist.tables) == 1


def test_unrestricted_distribution_document_reports_everything_allowed():
    dist = HwpFile.open(distribution_of(plain_hwp(), bits=0))
    assert dist.distribution.copy_allowed and dist.distribution.print_allowed and dist.distribution.convert_allowed


def test_ordinary_document_has_no_distribution_info():
    assert HwpFile.open(plain_hwp()).distribution is None


def test_save_to_the_same_format_is_refused_unless_asked():
    dist = HwpFile.open(distribution_of(plain_hwp(), bits=0x8001))
    with pytest.raises(HwpError, match="배포용"):
        dist.to_bytes()
    with pytest.raises(HwpError):
        dist.save(os.devnull)
    dist.allow_restricted_save()
    data = dist.to_bytes()
    again = HwpFile.open(data)
    assert again.distribution is None  # an ordinary, unrestricted copy
    assert again.text == dist.text
    assert validate_hwp(data) == []


def test_conversion_to_hwpx_is_refused_when_restricted_and_allowed_otherwise():
    restricted = distribution_of(plain_hwp(), bits=1)
    with pytest.raises(HwpError, match="restrictions"):
        convert_ex(restricted)
    data, _ = convert_ex(restricted, allow_restricted=True)
    assert validate_hwpx(data) == []
    assert "배포용 문서 본문" in HwpxFile.open(data).text
    free_data, _ = convert_ex(distribution_of(plain_hwp(), bits=0))  # no restriction bit: allowed
    assert validate_hwpx(free_data) == []


def test_other_protection_is_still_refused():
    cfb = CompoundFile.open(plain_hwp())
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    header.flags |= R.FLAG_ENCRYPTED
    cfb.write("FileHeader", header.to_bytes())
    with pytest.raises(HwpError):
        HwpFile.open(cfb.to_bytes())


# -- a real file saved by 한글 -----------------------------------------------------------------------------------------


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
def test_sample_distribution_document_text_is_korean_text():
    path = Path(SAMPLES, "hwplib", "distribution.hwp")
    if not path.exists():
        pytest.skip("sample missing")
    doc = HwpFile.open(path)
    assert doc.distribution is not None and doc.distribution.restricted
    text = doc.text
    assert len(text) > 500
    hangul = sum("가" <= c <= "힣" for c in text)
    printable = sum(c.isprintable() or c in "\n\t" for c in text)
    assert hangul > 200 and printable == len(text)  # Korean text, no control garbage
    assert "입찰" in text and "2025" in text
    # the converted document says the same
    data, _ = convert_ex(HwpFile.open(path), allow_restricted=True)
    assert validate_hwpx(data) == []
    assert HwpxFile.open(data).text.replace("\n", "").replace(" ", "")[:100] == text.replace("\n", "").replace(" ", "")[:100]
    with pytest.raises(HwpError):
        convert_ex(path)  # refused without the explicit override


# -- the editor ---------------------------------------------------------------------------------------------------------


@pytest.fixture()
def server():
    from opendocs_hwp.app.server import EditorServer

    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_editor_opens_distribution_read_only_and_blocks_saving_when_restricted(server, tmp_path):
    path = tmp_path / "배포.hwp"
    path.write_bytes(distribution_of(plain_hwp(), bits=0x8001))
    doc = server.session.open(str(path))
    payload = server.session.payload(doc)
    lock = payload["distribution"]
    assert lock == {"copyAllowed": False, "printAllowed": False, "saveAllowed": False, "notice": lock["notice"]}
    assert "읽기 전용" in lock["notice"] and payload["model"]["sections"]
    from opendocs_hwp.app.server import ApiError

    model = payload["model"]
    for target in (None, str(tmp_path / "copy.hwp"), str(tmp_path / "copy.hwpx")):
        with pytest.raises(ApiError, match="배포용"):
            server.session.save(doc, model, target)
    assert not (tmp_path / "copy.hwp").exists() and not (tmp_path / "copy.hwpx").exists()


def test_editor_allows_save_as_only_when_unrestricted_and_never_over_the_original(server, tmp_path):
    from opendocs_hwp.app.server import ApiError

    path = tmp_path / "free.hwp"
    original = distribution_of(plain_hwp(), bits=0)
    path.write_bytes(original)
    doc = server.session.open(str(path))
    payload = server.session.payload(doc)
    assert payload["distribution"]["saveAllowed"] is True
    with pytest.raises(ApiError, match="원본"):
        server.session.save(doc, payload["model"], None)
    assert path.read_bytes() == original
    res = server.session.save(doc, payload["model"], str(tmp_path / "free-copy.hwpx"))
    assert "distribution" not in res  # now an ordinary document
    assert validate_hwpx((tmp_path / "free-copy.hwpx").read_bytes()) == []
    assert "배포용 문서 본문" in HwpxFile.open((tmp_path / "free-copy.hwpx").read_bytes()).text
    assert path.read_bytes() == original


def test_cli_convert_respects_the_restriction_flags(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    src = tmp_path / "r.hwp"
    src.write_bytes(distribution_of(plain_hwp(), bits=0x8001))
    out = tmp_path / "r.hwpx"
    assert main(["convert", str(src), str(out)]) == 1
    assert not out.exists() and "restrictions" in capsys.readouterr().err
    assert main(["convert", str(src), str(out), "--allow-restricted"]) == 0
    assert validate_hwpx(out.read_bytes()) == []
    free = tmp_path / "f.hwp"
    free.write_bytes(distribution_of(plain_hwp(), bits=0))
    assert main(["convert", str(free), str(tmp_path / "f.hwpx")]) == 0
