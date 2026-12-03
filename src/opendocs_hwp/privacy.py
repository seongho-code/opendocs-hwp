"""개인 정보 보호 (보안 > 개인 정보 보호): what the files say about it, and what is written.

[스펙, rev 1.3] FileHeader property bit 13 = "개인 정보 보안 문서 여부" (table 3) and the field control id
``FIELD_PRIVATE_INFO_SECURITY`` = ``%cpr`` (table 128). The spec says nothing else: not what the ``%cpr`` field's
command string holds, whether the hidden original is kept in the file, nor how it would be encrypted. No sample file
(hwplib 43, hwpxlib 17) has the bit or such a field [관찰]. So this module does only what is certain:

* read the bit (HWP 5.0) and count ``%cpr`` fields (HWP 5.0 control id ``%cpr``; HWPX: a field whose ``type`` names
  PRIVATE_INFO_SECURITY [추정]), to show them;
* set or clear the bit on request (the editor's "보안 문서로 저장");
* the masking itself is a plain, irreversible text replacement in the editor (static/js/privacy.js): the original is
  not stored anywhere, so 한글's "개인 정보 보호 풀기" has nothing to restore.

``%cpr`` fields in a file are ordinary field controls to the editor: they are kept byte for byte on save.
"""

from __future__ import annotations

from .hwp5 import records as R
from .hwp5.cfb import CompoundFile

FLAG = R.FLAG_PRIVATE_INFO
CTRL_ID = b"rpc%"  # "%cpr" as stored in the CTRL_HEADER (ids are written reversed)


def hwp_flag(cfb: CompoundFile) -> bool:
    return bool(R.FileHeader.parse(cfb.read("FileHeader")).flags & FLAG)


def set_hwp_flag(cfb: CompoundFile, on: bool) -> bool:
    """Set or clear bit 13 in the FileHeader stream of ``cfb``; True when it changed."""
    header = R.FileHeader.parse(cfb.read("FileHeader"))
    flags = (header.flags | FLAG) if on else (header.flags & ~FLAG)
    if flags == header.flags:
        return False
    header.flags = flags
    cfb.write("FileHeader", header.to_bytes())
    return True


def set_flag_bytes(data: bytes, on: bool) -> bytes:
    """HWP 5.0 file bytes with bit 13 set or cleared (unchanged bytes when it already is)."""
    cfb = CompoundFile.open(data)
    return cfb.to_bytes() if set_hwp_flag(cfb, on) else data


def count_fields(cfb: CompoundFile, header: R.FileHeader | None = None) -> int:
    """How many ``%cpr`` field controls the body sections of an HWP 5.0 file hold."""
    header = header or R.FileHeader.parse(cfb.read("FileHeader"))
    total = 0
    for name in cfb.streams():
        if not name.startswith("BodyText/Section"):
            continue
        raw = cfb.read(name)
        try:
            recs = R.parse_records(R.decompress(raw) if header.compressed else raw)
        except Exception:  # noqa: BLE001 - a damaged section is not this module's business
            continue
        total += sum(1 for r in recs if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == CTRL_ID)
    return total


def count_fields_hwpx(xml_parts: list[bytes]) -> int:
    return sum(p.count(b"PRIVATE_INFO") for p in xml_parts)
