"""Decompression bombs: limits on opening an HWPX package and on inflating an HWP 5.0 stream (and an HWP 3.0 body).

The limits are module constants (hwpx/archive.py, hwp5/records.py); the tests lower them instead of building files of
hundreds of megabytes. Errors are HwpxError / HwpError (ValueError), and the editor answers 400 for them.
"""

from __future__ import annotations

import io
import threading
import zipfile
import zlib

import pytest

from opendocs_hwp import HwpxDocument, HwpxError, HwpxFile
from opendocs_hwp.app.server import EditorServer
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwpx import archive
from test_editor_server import request


def package(extra: dict[str, bytes] | None = None, base: bytes | None = None) -> bytes:
    """A real HWPX package with more files in it."""
    doc = HwpxDocument()
    doc.add_paragraph("text")
    src = zipfile.ZipFile(io.BytesIO(base or doc.to_bytes()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for info in src.infolist():
            zf.writestr(info, src.read(info))
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return out.getvalue()


def test_a_normal_package_opens():
    assert HwpxFile.open(package({"BinData/image1.bin": bytes(range(256)) * 100})).text == "text"


def test_too_many_files(monkeypatch):
    monkeypatch.setattr(archive, "MAX_ENTRIES", 20)
    data = package({f"BinData/f{n}.bin": b"x" for n in range(30)})
    with pytest.raises(HwpxError, match="more than 20"):
        HwpxFile.open(data)


def test_one_file_too_big(monkeypatch):
    monkeypatch.setattr(archive, "MAX_ENTRY_BYTES", 1 << 20)
    data = package({"BinData/big.bin": bytes(4 << 20)})
    with pytest.raises(HwpxError, match="big.bin"):
        HwpxFile.open(data)


def test_all_files_together_too_big(monkeypatch):
    monkeypatch.setattr(archive, "MAX_TOTAL_BYTES", 3 << 20)
    data = package({f"BinData/p{n}.bin": bytes([n]) * (1 << 20) for n in range(4)})
    with pytest.raises(HwpxError, match="more than 3 MB"):
        HwpxFile.open(data)


def test_a_compression_ratio_beyond_reason(monkeypatch):
    monkeypatch.setattr(archive, "RATIO_FROM", 1 << 20)
    data = package({"BinData/bomb.bin": bytes(8 << 20)})  # about 8 KB packed, 1000 times
    with pytest.raises(HwpxError, match="ZIP bomb"):
        HwpxFile.open(data)


def test_the_ratio_is_not_checked_for_small_files():
    HwpxFile.open(package({"BinData/zeros.bin": bytes(1 << 20)}))


def test_the_sizes_are_counted_again_while_inflating(monkeypatch):
    """A directory that claims small sizes does not get past the limits: the bytes are counted as they come."""
    monkeypatch.setattr(archive, "MAX_ENTRY_BYTES", 1 << 20)

    class Info:
        filename = "BinData/liar.bin"
        compress_size = 1 << 20
        file_size = 10  # the claim

    class Zip:
        def open(self, info):
            return io.BytesIO(bytes(3 << 20))  # what is really in it

    with pytest.raises(HwpxError, match="liar.bin"):
        archive._inflate(Zip(), Info(), archive.MAX_ENTRY_BYTES)


def test_a_damaged_package_is_a_clear_error():
    with pytest.raises(HwpxError, match="not a ZIP"):
        HwpxFile.open(b"PK\x03\x04 not really")
    good = package()
    with pytest.raises(HwpxError):
        HwpxFile.open(good[: len(good) // 2])


def test_the_editor_answers_400(monkeypatch, tmp_path):
    monkeypatch.setattr(archive, "MAX_ENTRY_BYTES", 1 << 20)
    path = tmp_path / "bomb.hwpx"
    path.write_bytes(package({"BinData/big.bin": bytes(4 << 20)}))
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, body, _ = request(srv, "POST", "/api/open", {"path": str(path)})
        assert status == 400 and "big.bin" in body["error"]
    finally:
        srv.shutdown()
        srv.server_close()


# -- HWP 5.0 streams ---------------------------------------------------------------------------------------


def deflate(data: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def test_a_stream_inflates_as_before():
    payload = bytes(range(256)) * 5000
    assert R.decompress(deflate(payload)) == payload
    assert R.decompress(deflate(b"")) == b""


def test_a_truncated_stream_gives_what_there_is():
    payload = bytes(range(256)) * 400
    packed = deflate(payload)
    assert payload.startswith(R.decompress(packed[: len(packed) // 2]))


def test_a_stream_bomb_is_refused():
    packed = deflate(bytes(64 << 20))
    assert len(packed) < 100_000
    with pytest.raises(R.HwpError, match="decompression bomb"):
        R.decompress(packed, limit=8 << 20)
    assert len(R.decompress(packed, limit=64 << 20)) == 64 << 20


def test_a_hwp_file_with_a_bomb_stream_does_not_open(monkeypatch):
    from opendocs_hwp.hwp5.document import HwpFile

    doc = HwpxDocument()
    doc.add_paragraph("text")
    f = HwpFile.open(doc.to_hwp_bytes())
    f.cfb.write("BodyText/Section0", deflate(bytes(16 << 20)))
    opened = HwpFile.open(f.to_bytes())
    monkeypatch.setattr(R, "MAX_INFLATED", 4 << 20)
    with pytest.raises(R.HwpError, match="decompression bomb"):
        opened.records("BodyText/Section0")
