"""Writing 배포용 문서 (보안 > 배포용 문서로 저장): HwpFile.save_distribution, the CLI, the server route, validation.

The layout follows what 한글 saved in hwplib's distribution.hwp (docs/hwp5-notes.md); bit meanings and the password
hash are guesses [추정], so the tests check consistency with our own reader, not 한글.
"""

from __future__ import annotations

import os
import struct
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
from opendocs_hwp.hwp5.validate import validate_hwp

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def editor_doc() -> HwpxDocument:
    doc = HwpxDocument()
    doc.add_paragraph("배포용 문서 본문", bold=True)
    doc.add_paragraph("둘째 문단 abc 123")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    return doc


def errors(data: bytes) -> list:
    return [i for i in validate_hwp(data) if i.severity == "error"]


def view_plain(data: bytes) -> bytes:
    """The decrypted ViewText/Section0 (deflate data when compressed)."""
    return D.decrypt_stream(CompoundFile.open(data).read("ViewText/Section0"))[1]


def test_constants_and_word():
    assert D.restriction_word() == 0
    assert D.restriction_word(no_copy=True) == 0x8001
    assert D.restriction_word(no_print=True) == 0x8002
    assert D.restriction_word(no_print=True, no_copy=True) == 0x8003


def test_write_read_roundtrip_unrestricted(tmp_path):
    doc = editor_doc()
    path = tmp_path / "d.hwp"
    HwpFile.open(doc.to_hwp_bytes()).save_distribution(path)
    data = path.read_bytes()
    assert errors(data) == []
    cfb = CompoundFile.open(data)
    assert R.FileHeader.parse(cfb.read("FileHeader")).flags & R.FLAG_DISTRIBUTION
    assert "ViewText/Section0" in cfb.streams()
    back = HwpFile.open(data)
    assert back.distribution is not None and back.distribution.restriction_bits == 0
    assert not back.distribution.restricted and not back.distribution.restricts_copy and not back.distribution.restricts_print
    assert back.text == HwpFile.open(doc.to_hwp_bytes()).text
    assert "배포용 문서 본문" in back.text and "라" in back.text


@pytest.mark.parametrize("no_print,no_copy,bits", [(True, False, 0x8002), (False, True, 0x8001), (True, True, 0x8003)])
def test_restrictions_are_reported(no_print, no_copy, bits):
    data = HwpFile.open(editor_doc().to_hwp_bytes()).to_distribution_bytes(no_print=no_print, no_copy=no_copy)
    info = HwpFile.open(data).distribution
    assert info.restriction_bits == bits
    assert (info.restricts_print, info.restricts_copy) == (no_print, no_copy)
    assert info.restricted and not info.convert_allowed  # the reader's conservative policy
    with pytest.raises(HwpError):
        HwpFile.open(data).to_bytes()


def test_password_hash_and_check():
    data = HwpFile.open(editor_doc().to_hwp_bytes()).to_distribution_bytes(password="비밀 pw")
    info = HwpFile.open(data).distribution
    assert len(info.password_hash) == 40 and info.password_hash == info.password_hash.upper()
    assert info.check_password("비밀 pw") and not info.check_password("비밀 pW")
    other = HwpFile.open(HwpFile.open(editor_doc().to_hwp_bytes()).to_distribution_bytes()).distribution
    assert len(other.password_hash) == 40 and not other.check_password("")


def test_fresh_seed_each_time():
    base = editor_doc().to_hwp_bytes()
    a = HwpFile.open(HwpFile.open(base).to_distribution_bytes()).distribution
    b = HwpFile.open(HwpFile.open(base).to_distribution_bytes()).distribution
    assert a.seed != b.seed and a.password_hash != b.password_hash


def test_viewtext_is_the_real_section_and_bodytext_the_placeholder():
    base = editor_doc().to_hwp_bytes()
    src = CompoundFile.open(base).read("BodyText/Section0")
    data = HwpFile.open(base).to_distribution_bytes(no_copy=True)
    cfb = CompoundFile.open(data)
    assert view_plain(data).startswith(src)  # the stored stream, then the padding
    recs = R.parse_records(R.decompress(cfb.read("BodyText/Section0")))
    tops = [r for r in recs if r.level == 0]
    assert len(tops) == 1 and tops[0].tag == R.TAG_PARA_HEADER
    head = tops[0].data
    nchars, mask = struct.unpack_from("<II", head, 0)
    assert nchars & 0x80000000 and mask == 4 and head[11] == 3
    assert struct.unpack_from("<HHH", head, 12) == (1, 0, 0)
    text = next(r for r in recs if r.tag == R.TAG_PARA_TEXT).data
    assert len(text) // 2 == nchars & 0x7FFFFFFF and text.endswith(b"\r\x00")
    assert struct.unpack_from("<H", text, 0)[0] == 2  # secd control first
    ids = [r.data[:4] for r in recs if r.tag == R.TAG_CTRL_HEADER]
    assert ids[0] == b"dces"
    assert not any(r.tag == R.TAG_PARA_LINE_SEG for r in recs)
    assert D.NOTICE not in HwpFile.open(data).text  # the reader shows the real text


def test_padding_is_pkcs5_and_uncompressed_files_work():
    for compress in (True, False):
        base = editor_doc().to_hwp_bytes(compress=compress)
        data = HwpFile.open(base).to_distribution_bytes()
        _, key, payload = D.parse_stream(CompoundFile.open(data).read("ViewText/Section0"))
        raw = aes.decrypt_ecb(payload, key)
        pad = raw[-1]
        assert 1 <= pad <= 16 and raw.endswith(bytes([pad]) * pad)
        assert HwpFile.open(data).text == HwpFile.open(base).text and errors(data) == []
    # [관찰] 한글's own tail is zero filled: the reader takes that too
    zero = D.build_stream(b"abc" * 5, pad="zero")
    assert D.decrypt_stream(zero)[1].startswith(b"abc" * 5)


def test_hwpx_document_converts_first(tmp_path):
    doc = editor_doc()
    doc.save_distribution(tmp_path / "a.hwp", password="x", no_copy=True)
    back = HwpFile.open((tmp_path / "a.hwp").read_bytes())
    assert back.distribution.restricts_copy and back.distribution.check_password("x")
    assert "둘째 문단" in back.text and errors((tmp_path / "a.hwp").read_bytes()) == []
    from opendocs_hwp.hwpx.editor import HwpxFile

    HwpxFile.open(doc.to_bytes()).save_distribution(tmp_path / "b.hwp")
    assert HwpFile.open((tmp_path / "b.hwp").read_bytes()).distribution is not None


def test_already_protected_is_refused():
    data = HwpFile.open(editor_doc().to_hwp_bytes()).to_distribution_bytes(no_copy=True)
    with pytest.raises(HwpError):
        HwpFile.open(data).to_distribution_bytes()  # restricted: not turned into another file
    with pytest.raises(HwpError):
        D.make_distribution(data)


def test_validator_checks_distribution_content():
    data = HwpFile.open(editor_doc().to_hwp_bytes()).to_distribution_bytes()
    cfb = CompoundFile.open(data)
    cfb.write("ViewText/Section0", cfb.read("ViewText/Section0")[:200])
    assert errors(cfb.to_bytes())


def test_cli(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    src = tmp_path / "s.hwpx"
    editor_doc().save(src)
    out = tmp_path / "o.hwp"
    assert main(["convert", str(src), str(out), "--distribution", "--password", "pw", "--no-print", "--no-copy"]) == 0
    info = HwpFile.open(out.read_bytes()).distribution
    assert info.restriction_bits == 0x8003 and info.check_password("pw")
    hwp = tmp_path / "h.hwp"
    hwp.write_bytes(editor_doc().to_hwp_bytes())
    assert main(["convert", str(hwp), str(tmp_path / "o2.hwp"), "--distribution"]) == 0
    assert HwpFile.open((tmp_path / "o2.hwp").read_bytes()).distribution.restriction_bits == 0
    assert main(["convert", str(src), str(tmp_path / "x.hwp"), "--no-copy"]) == 1  # needs --distribution
    assert main(["convert", str(src), str(tmp_path / "x.hwpx"), "--distribution"]) == 1
    assert main(["convert", str(hwp), str(hwp), "--distribution"]) == 1
    capsys.readouterr()


# -- the server --------------------------------------------------------------------------------------------------------


@pytest.fixture()
def server():
    from opendocs_hwp.app.server import EditorServer

    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_session_save_distribution_keeps_the_document_editable(server, tmp_path, hwp):
    from opendocs_hwp.app.server import ApiError

    path = tmp_path / ("s.hwp" if hwp else "s.hwpx")
    path.write_bytes(editor_doc().to_hwp_bytes() if hwp else editor_doc().to_bytes())
    before = path.read_bytes()
    doc = server.session.open(str(path))
    payload = server.session.payload(doc)
    model = payload["model"]
    first = next(it for p in model["sections"][0]["paragraphs"] for it in p["items"] if "t" in it)
    first["t"] = "고친 제목"
    target = tmp_path / "dist.hwp"
    res = server.session.save_distribution(doc, model, str(target), password="pw", no_print=True, no_copy=False)
    assert res["noPrint"] is True and res["noCopy"] is False and res["format"] == "hwp"
    info = HwpFile.open(target.read_bytes())
    assert info.distribution.restricts_print and not info.distribution.restricts_copy
    assert "고친 제목" in info.text and errors(target.read_bytes()) == []
    assert path.read_bytes() == before and doc.path == path.resolve()  # the source is untouched, still the open document
    assert doc.restore_failures == 0
    for bad in (str(path), str(tmp_path / "x.hwpx"), None, ""):
        with pytest.raises(ApiError):
            server.session.save_distribution(doc, model, bad)
    # the document is still an ordinary one: the same model saves normally afterwards
    out = server.session.save(doc, model, str(tmp_path / "plain.hwpx"))
    assert "distribution" not in out
    again = server.session.open(str(target))
    assert again.distribution is not None
    with pytest.raises(ApiError, match="배포용"):
        server.session.save_distribution(again, server.session.payload(again)["model"], str(tmp_path / "again.hwp"))


def test_an_uncompressed_document_is_written_as_a_compressed_distribution_document():
    """[관찰] 한글's viewer shows an empty document for an uncompressed 배포용 문서; the sample 한글 saved is compressed."""
    base = editor_doc().to_hwp_bytes(compress=False)
    assert not R.FileHeader.parse(CompoundFile.open(base).read("FileHeader")).compressed
    data = HwpFile.open(base).to_distribution_bytes(no_copy=True)
    cfb = CompoundFile.open(data)
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    assert header.compressed and header.flags & R.FLAG_DISTRIBUTION
    for name in ("DocInfo", "BodyText/Section0"):
        R.decompress(cfb.read(name))  # raw deflate
    assert R.parse_records(view_plain_inflated(data))[0].tag == R.TAG_PARA_HEADER
    back = HwpFile.open(data)
    assert back.text == HwpFile.open(base).text and back.distribution.restricts_copy and errors(data) == []


def view_plain_inflated(data: bytes) -> bytes:
    return R.decompress(view_plain(data))


# -- samples -----------------------------------------------------------------------------------------------------------


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
@pytest.mark.parametrize("name", ["basic_표.hwp", "basic_그림.hwp", "basic_각주미주.hwp", "basic_머리글꼬리글.hwp",
                                  "basic_바탕쪽.hwp", "basic_수식.hwp", "blank.hwp", "basic_글상자.hwp"])
def test_samples_roundtrip(name):
    src = Path(SAMPLES, "hwplib", name).read_bytes()
    plain = HwpFile.open(src)
    data = HwpFile.open(src).to_distribution_bytes(no_print=True, no_copy=True)
    assert errors(data) == []
    back = HwpFile.open(data)
    assert back.text == plain.text and back.distribution.restriction_bits == 0x8003
    assert [len(s.paragraphs) for s in back.sections] == [len(s.paragraphs) for s in plain.sections]


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_an_uncompressed_sample_with_scripts_is_compressed_everywhere():
    src = Path(SAMPLES, "hwplib", "basic_그림.hwp").read_bytes()  # flags 0, has Scripts/* and a picture
    assert not HwpFile.open(src).header.compressed
    data = HwpFile.open(src).to_distribution_bytes()
    cfb = CompoundFile.open(data)
    assert R.FileHeader.parse(cfb.read("FileHeader")).compressed
    for name in ("DocInfo", "BodyText/Section0", "Scripts/DefaultJScript", "Scripts/JScriptVersion"):
        R.decompress(cfb.read(name))
    assert HwpFile.open(data).text == HwpFile.open(src).text and errors(data) == []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_embedded_pictures_of_an_uncompressed_source_are_deflated_with_the_file():
    """[관찰] a picture whose BIN_DATA says "default compression" follows the file header: the viewer showed broken pictures
    when the document was made compressed but BinData stayed raw."""
    import zlib

    src = Path(SAMPLES, "hwplib", "basic_그림.hwp").read_bytes()
    raw = CompoundFile.open(src).read("BinData/BIN0001.png")
    assert raw[:4] == b"\x89PNG"
    cfb = CompoundFile.open(HwpFile.open(src).to_distribution_bytes())
    assert zlib.decompress(cfb.read("BinData/BIN0001.png"), -15) == raw
    # a compressed source keeps its BinData stream byte for byte
    src2 = editor_doc().to_hwp_bytes(compress=True)
    assert [CompoundFile.open(src2).read(n) for n in CompoundFile.open(src2).streams() if n.startswith("BinData")] == \
        [cfb2.read(n) for cfb2 in [CompoundFile.open(HwpFile.open(src2).to_distribution_bytes())]
         for n in cfb2.streams() if n.startswith("BinData")]
