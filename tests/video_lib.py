"""A tiny valid video written by a script (no download, no encoder): an MP4 with H.264 baseline I_PCM macroblocks.

``tiny_mp4()`` returns a few seconds of fifteen 64x48 frames that change colour from frame to frame. Every frame is an IDR
picture whose macroblocks are I_PCM (raw samples), so the bitstream needs no transform coding: the file is about 70 KB
and plays in any player that has an H.264 decoder. ``fake(fmt)`` returns the first bytes of the other accepted
formats (enough for the format check, not playable).
"""

from __future__ import annotations

import struct


class _Bits:
    def __init__(self) -> None:
        self.bits: list[int] = []

    def u(self, n: int, v: int) -> None:
        self.bits += [(v >> (n - 1 - k)) & 1 for k in range(n)]

    def ue(self, v: int) -> None:
        v += 1
        n = v.bit_length()
        self.u(n - 1, 0)
        self.u(n, v)

    def se(self, v: int) -> None:
        self.ue(2 * v - 1 if v > 0 else -2 * v)

    def align_zero(self) -> None:
        while len(self.bits) % 8:
            self.bits.append(0)

    def trailing(self) -> None:
        self.bits.append(1)
        self.align_zero()

    def bytes(self) -> bytes:
        assert len(self.bits) % 8 == 0
        return bytes(int("".join(map(str, self.bits[k: k + 8])), 2) for k in range(0, len(self.bits), 8))


def _escape(rbsp: bytes) -> bytes:
    out = bytearray()
    zeros = 0
    for b in rbsp:
        if zeros >= 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def _nal(ref_idc: int, kind: int, rbsp: bytes) -> bytes:
    return bytes([ref_idc << 5 | kind]) + _escape(rbsp)


def _sps(width_mbs: int, height_mbs: int) -> bytes:
    b = _Bits()
    b.u(8, 66)
    b.u(8, 0xC0)
    b.u(8, 30)
    b.ue(0)  # sps id
    b.ue(0)  # log2_max_frame_num_minus4
    b.ue(2)  # pic_order_cnt_type 2: output order is decoding order
    b.ue(1)  # max_num_ref_frames
    b.u(1, 0)
    b.ue(width_mbs - 1)
    b.ue(height_mbs - 1)
    b.u(1, 1)  # frame_mbs_only_flag
    b.u(1, 1)  # direct_8x8_inference_flag
    b.u(1, 0)  # no cropping
    b.u(1, 0)  # no VUI
    b.trailing()
    return _nal(3, 7, b.bytes())


def _pps() -> bytes:
    b = _Bits()
    b.ue(0)
    b.ue(0)
    b.u(1, 0)  # CAVLC
    b.u(1, 0)
    b.ue(0)
    b.ue(0)
    b.ue(0)
    b.u(1, 0)
    b.u(2, 0)
    b.se(0)
    b.se(0)
    b.se(0)
    b.u(1, 0)  # deblocking_filter_control_present_flag
    b.u(1, 0)
    b.u(1, 0)
    b.trailing()
    return _nal(3, 8, b.bytes())


def _idr(width_mbs: int, height_mbs: int, index: int, y: int, cb: int, cr: int) -> bytes:
    b = _Bits()
    b.ue(0)  # first_mb_in_slice
    b.ue(7)  # slice_type I (all slices)
    b.ue(0)  # pps id
    b.u(4, 0)  # frame_num
    b.ue(index % 2)  # idr_pic_id differs between consecutive IDR pictures
    b.u(1, 0)  # no_output_of_prior_pics_flag
    b.u(1, 0)  # long_term_reference_flag
    b.se(0)  # slice_qp_delta
    data = bytearray()
    for _ in range(width_mbs * height_mbs):
        b.ue(25)  # mb_type I_PCM
        b.align_zero()
        data += b.bytes()
        b = _Bits()
        data += bytes([y]) * 256 + bytes([cb]) * 64 + bytes([cr]) * 64
    b.trailing()
    return _nal(3, 5, bytes(data) + b.bytes())


def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I", 8 + len(body)) + kind + body


def _full(kind: bytes, version_flags: int, *parts: bytes) -> bytes:
    return _box(kind, struct.pack(">I", version_flags), *parts)


def tiny_mp4(frames: int = 15, width: int = 64, height: int = 48, fps: int = 5, brand: bytes = b"isom") -> bytes:
    """A playable H.264 MP4: ``frames`` pictures whose colour changes, ``width`` x ``height`` (multiples of 16)."""
    wm, hm = width // 16, height // 16
    sps, pps = _sps(wm, hm), _pps()
    samples = []
    for k in range(frames):
        t = k / max(frames - 1, 1)
        y = round(60 + 120 * t)
        cb = round(200 - 100 * t)
        cr = round(90 + 90 * t)
        nal = _idr(wm, hm, k, y, cb, cr)
        samples.append(struct.pack(">I", len(nal)) + nal)
    timescale, delta = 1000, 1000 // fps
    duration = delta * frames
    ftyp = _box(b"ftyp", brand, struct.pack(">I", 512), b"isomiso2avc1mp41")
    avcc = _box(b"avcC", bytes([1, 66, 0xC0, 30, 0xFF, 0xE1]), struct.pack(">H", len(sps)), sps, bytes([1]),
                struct.pack(">H", len(pps)), pps)
    avc1 = _box(b"avc1", bytes(6), struct.pack(">H", 1), bytes(16), struct.pack(">HH", width, height),
                struct.pack(">II", 0x00480000, 0x00480000), bytes(4), struct.pack(">H", 1), bytes(32),
                struct.pack(">Hh", 0x18, -1), avcc)
    matrix = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)

    def moov(offset: int) -> bytes:
        stbl = _box(b"stbl",
                    _full(b"stsd", 0, struct.pack(">I", 1), avc1),
                    _full(b"stts", 0, struct.pack(">III", 1, frames, delta)),
                    _full(b"stsc", 0, struct.pack(">IIII", 1, 1, frames, 1)),
                    _full(b"stsz", 0, struct.pack(">II", 0, frames), b"".join(struct.pack(">I", len(s)) for s in samples)),
                    _full(b"stco", 0, struct.pack(">II", 1, offset)))
        minf = _box(b"minf", _full(b"vmhd", 1, bytes(8)),
                    _box(b"dinf", _full(b"dref", 0, struct.pack(">I", 1), _full(b"url ", 1))), stbl)
        mdia = _box(b"mdia", _full(b"mdhd", 0, struct.pack(">IIII", 0, 0, timescale, duration), struct.pack(">HH", 0x55C4, 0)),
                    _full(b"hdlr", 0, bytes(4), b"vide", bytes(12), b"VideoHandler\x00"), minf)
        trak = _box(b"trak", _full(b"tkhd", 3, struct.pack(">IIIII", 0, 0, 1, 0, duration), bytes(8),
                                   struct.pack(">hhhH", 0, 0, 0, 0), matrix, struct.pack(">II", width << 16, height << 16)),
                    mdia)
        mvhd = _full(b"mvhd", 0, struct.pack(">IIII", 0, 0, timescale, duration), struct.pack(">IH", 0x10000, 0x100),
                     bytes(10), matrix, bytes(24), struct.pack(">I", 2))
        return _box(b"moov", mvhd, trak)

    size = len(moov(0))
    offset = len(ftyp) + size + 8
    return ftyp + moov(offset) + _box(b"mdat", *samples)


FAKE = {
    "webm": b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01\x42\xf7\x81\x01\x42\xf2\x81\x04\x42\xf3\x81\x08\x42\x82\x84webm",
    "avi": b"RIFF\x24\x00\x00\x00AVI LIST\x00\x00\x00\x00hdrl",
    "wmv": bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c") + b"\x00" * 24,
    "mov": b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00qt  ",
    "mp4": b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom",
}


def fake(fmt: str) -> bytes:
    """Bytes that carry the signature of ``fmt`` (webm, avi, wmv, mov, mp4) but no real video."""
    return FAKE[fmt]
