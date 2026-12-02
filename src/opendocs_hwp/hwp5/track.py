"""Tracked changes (변경 추적) in HWP 5.0: DocInfo records and the marks in paragraph text.

The public format document (rev 1.3) only names the pieces: DocInfo records ``HWPTAG_TRACK_CHANGE_AUTHOR``
(0x61) and ``HWPTAG_TRACK_CHANGE`` (0x60) with counts at ID_MAPPINGS slots 17 and 16, FileHeader property bit 14,
and a 2-byte "track change merged paragraph" field in PARA_HEADER. It does not give their layouts, and none of
the sample files holds tracked changes, so the layouts below are [추정]: invented to carry everything HWPX's
``hh:trackChange`` / ``hh:trackChangeAuthor`` and ``hp:insertBegin`` ... ``hp:deleteEnd`` hold, so a document
survives HWPX -> HWP -> HWPX. They have not been checked against a file 한글 wrote.

* TRACK_CHANGE_AUTHOR: UINT32 id, UINT32 mark, WORD length, WCHAR[length] name.
* TRACK_CHANGE: UINT32 id, UINT32 type (0 Insert, 1 Delete), SYSTEMTIME (8 WORD: year, month, day of week, day,
  hour, minute, second, millisecond; UTC), UINT32 author id, UINT32 hide.
* In PARA_TEXT a mark is an inline control (8 WCHAR): code 5 begins a range, code 6 ends it; the 12 info bytes hold
  UINT32 change id, UINT32 mark id, UINT32 flags (bit 0: the range includes the paragraph end, bit 1: a deletion).
"""

from __future__ import annotations

import struct
from datetime import datetime, timezone

CODE_BEGIN = 5
CODE_END = 6
TYPES = ("Insert", "Delete")
NAMES = {(False, False): "insertBegin", (False, True): "insertEnd", (True, False): "deleteBegin",
         (True, True): "deleteEnd"}
#: HWPX element name -> (is it a deletion, is it an end)
MARKS = {name: key for key, name in NAMES.items()}


def encode_author(author_id: int, name: str, mark: int = 1) -> bytes:
    units = name.encode("utf-16-le")
    return struct.pack("<IIH", author_id, mark, len(units) // 2) + units


def decode_author(data: bytes) -> dict:
    # the id comes first in the record, then the mark flag (see the module docstring)
    author_id, mark, n = struct.unpack_from("<IIH", data)
    return {"id": author_id, "name": data[10:10 + 2 * n].decode("utf-16-le", "replace"), "mark": mark}


def _systemtime(date: str) -> bytes:
    try:
        when = datetime.strptime(date, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        when = datetime(1601, 1, 1, tzinfo=timezone.utc)
    return struct.pack("<8H", when.year, when.month, (when.weekday() + 1) % 7, when.day, when.hour, when.minute,
                       when.second, 0)


def encode_change(change_id: int, kind: str, date: str, author: int, hide: int = 0) -> bytes:
    if kind not in TYPES:
        raise ValueError(f"cannot write track change type {kind!r}")
    return struct.pack("<II", change_id, TYPES.index(kind)) + _systemtime(date) + struct.pack("<II", author, hide)


def decode_change(data: bytes) -> dict:
    change_id, kind = struct.unpack_from("<II", data)
    year, month, _dow, day, hour, minute, second, _ms = struct.unpack_from("<8H", data, 8)
    author, hide = struct.unpack_from("<II", data, 24)
    return {"id": change_id, "type": TYPES[kind] if kind < len(TYPES) else "Insert",
            "date": f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z",
            "author": author, "hide": hide}


def encode_mark(name: str, change_id: int, mark_id: int, paraend: bool = False) -> bytes:
    """The 8 WCHARs of one mark; ``name`` is the HWPX element name (insertBegin ...)."""
    deletion, end = MARKS[name]
    code = CODE_END if end else CODE_BEGIN
    info = struct.pack("<III", change_id, mark_id, (1 if paraend else 0) | (2 if deletion else 0))
    return struct.pack("<H", code) + info + struct.pack("<H", code)


def decode_mark(raw: bytes) -> dict | None:
    """{name, tc, id, paraend} for the 8 WCHARs of a mark, or None for any other control."""
    if len(raw) != 16:
        return None
    code = struct.unpack_from("<H", raw)[0]
    if code not in (CODE_BEGIN, CODE_END):
        return None
    tc, mark_id, flags = struct.unpack_from("<III", raw, 2)
    return {"name": NAMES[(bool(flags & 2), code == CODE_END)], "tc": tc, "id": mark_id, "paraend": flags & 1}
