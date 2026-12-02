"""AES-128 in ECB mode, pure Python (FIPS-197), decryption and encryption.

Used only to read 배포용 문서 (distribution documents), whose ViewText
streams are AES-128/ECB encrypted. Not meant for anything security
sensitive: it is table based and not constant time.
"""

from __future__ import annotations


def _xtime(a: int) -> int:
    a <<= 1
    return (a ^ 0x11B) & 0xFF if a & 0x100 else a


def _mul(a: int, b: int) -> int:
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _make_sbox() -> tuple[list[int], list[int]]:
    # multiplicative inverse in GF(2^8) followed by the affine transform (FIPS-197 5.1.1)
    inv = [0] * 256
    for a in range(1, 256):
        for b in range(1, 256):
            if _mul(a, b) == 1:
                inv[a] = b
                break
    sbox = []
    for a in range(256):
        x = inv[a]
        s = x
        for k in range(1, 5):
            s ^= ((x << k) | (x >> (8 - k))) & 0xFF
        sbox.append(s ^ 0x63)
    rsbox = [0] * 256
    for i, v in enumerate(sbox):
        rsbox[v] = i
    return sbox, rsbox


SBOX, RSBOX = _make_sbox()
_M9 = [_mul(i, 9) for i in range(256)]
_M11 = [_mul(i, 11) for i in range(256)]
_M13 = [_mul(i, 13) for i in range(256)]
_M14 = [_mul(i, 14) for i in range(256)]
_M2 = [_mul(i, 2) for i in range(256)]
_M3 = [_mul(i, 3) for i in range(256)]


def expand_key(key: bytes) -> list[list[int]]:
    """Round keys (11 lists of 16 bytes) for a 16-byte key."""
    if len(key) != 16:
        raise ValueError("AES-128 needs a 16-byte key")
    w = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [SBOX[t[1]] ^ rcon, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]]
            rcon = _xtime(rcon)
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    return [sum(w[4 * r : 4 * r + 4], []) for r in range(11)]


def _encrypt_block(block: bytes, rk: list[list[int]]) -> bytes:
    s = [b ^ k for b, k in zip(block, rk[0])]
    for r in range(1, 11):
        s = [SBOX[b] for b in s]
        # ShiftRows (state is column-major: index = 4*col + row)
        s = [s[(4 * (c + r_) + r_) % 16] for c in range(4) for r_ in range(4)]
        if r < 10:
            out = []
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c : 4 * c + 4]
                out += [
                    _M2[a0] ^ _M3[a1] ^ a2 ^ a3,
                    a0 ^ _M2[a1] ^ _M3[a2] ^ a3,
                    a0 ^ a1 ^ _M2[a2] ^ _M3[a3],
                    _M3[a0] ^ a1 ^ a2 ^ _M2[a3],
                ]
            s = out
        s = [b ^ k for b, k in zip(s, rk[r])]
    return bytes(s)


def _decrypt_block(block: bytes, rk: list[list[int]]) -> bytes:
    s = [b ^ k for b, k in zip(block, rk[10])]
    for r in range(9, -1, -1):
        # InvShiftRows
        s = [s[(4 * (c - r_) + r_) % 16] for c in range(4) for r_ in range(4)]
        s = [RSBOX[b] for b in s]
        s = [b ^ k for b, k in zip(s, rk[r])]
        if r > 0:
            out = []
            for c in range(4):
                a0, a1, a2, a3 = s[4 * c : 4 * c + 4]
                out += [
                    _M14[a0] ^ _M11[a1] ^ _M13[a2] ^ _M9[a3],
                    _M9[a0] ^ _M14[a1] ^ _M11[a2] ^ _M13[a3],
                    _M13[a0] ^ _M9[a1] ^ _M14[a2] ^ _M11[a3],
                    _M11[a0] ^ _M13[a1] ^ _M9[a2] ^ _M14[a3],
                ]
            s = out
    return bytes(s)


def encrypt_ecb(data: bytes, key: bytes) -> bytes:
    """Encrypt whole 16-byte blocks (no padding is added)."""
    if len(data) % 16:
        raise ValueError("data length must be a multiple of 16")
    rk = expand_key(key)
    return b"".join(_encrypt_block(data[i : i + 16], rk) for i in range(0, len(data), 16))


def decrypt_ecb(data: bytes, key: bytes) -> bytes:
    """Decrypt whole 16-byte blocks (padding, if any, is left to the caller)."""
    if len(data) % 16:
        raise ValueError("data length must be a multiple of 16")
    rk = expand_key(key)
    return b"".join(_decrypt_block(data[i : i + 16], rk) for i in range(0, len(data), 16))
