"""메모 (memos) in HWP 5.0 files as 한글 stores them. Layout facts are [관찰] in 한글-saved files (version 5.1.1.0) unless
tagged otherwise; see docs/editor-notes.md ("메모, 한글이 저장하는 모양").

* The commented text sits between a field begin (char 3) and a field end (char 4). The begin's inline info is the
  stored id ``%%me`` and zeros; the end's info is ``em%`` 0x00, ``01 ff ff 00`` and the memo number as u32.
* The CTRL_HEADER that pairs with the begin is *not* ``%%me`` but ``%unk``: attr 0x8001, one byte 0, a command
  ``MEMO/65535/<n>/<FILETIME low>/<FILETIME high>/<author>/\\;;``, a field id and the memo number. It has no children.
* The memo paragraphs are records at the very end of the last section, after everything of its last level-0
  paragraph: per memo (in document order) a MEMO_LIST record (u32 number), a LIST_HEADER (paragraph count u16 and 14
  zero bytes) and the paragraphs at level 1 (their records at level 2), the last one with the 0x80000000 bit.
* DocInfo has a MEMO_SHAPE (22 bytes) and ID_MAPPINGS counts it at index 15.
"""

from __future__ import annotations

import re
import struct
from datetime import datetime, timezone

from . import records as R

CTRL_ID = b"knu%"  # "%unk" as stored
BEGIN_ID = b"em%%"  # the id in the field begin character ("%%me" as stored)
ATTR = 0x8001  # editable + changed
GROUP = 65535
#: MEMO_SHAPE: width 15591, line type 1, line width 1, line colour 0, fill #CCFF99, active fill #FFFF99, type 0
DEFAULT_SHAPE = bytes.fromhex("e73c0000" "01" "01" "00000000" "ccff9900" "ffff9900" "00000000")
SHAPE_MAPPING = 15  # ID_MAPPINGS count index of the memo shapes
COMMAND = re.compile(r"MEMO/(\d+)/(\d+)/(\d+)/(\d+)/(.*)/\\;;", re.S)
BAD_AUTHOR = "/\\;"  # [추정] the command has no escaping, so these would make it ambiguous
_EPOCH = 116444736000000000  # 1970-01-01 as FILETIME (100 ns units)


def u16len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def wstr(text: str) -> bytes:
    return struct.pack("<H", u16len(text)) + text.encode("utf-16-le")


# -- the command and the dates --


def parse_command(cmd: str) -> dict | None:
    """``{"group", "number", "low", "high", "author"}`` of a memo command, or None for any other command."""
    m = COMMAND.fullmatch(cmd)
    if m is None:
        return None
    return {"group": int(m.group(1)), "number": int(m.group(2)), "low": int(m.group(3)), "high": int(m.group(4)),
            "author": m.group(5)}


def make_command(number: int, low: int, high: int, author: str, group: int = GROUP) -> str:
    return f"MEMO/{group}/{number}/{low}/{high}/{author}/\\;;"


def date_of(low: int, high: int) -> str:
    """The editor's date text (local time, ``YYYY-MM-DD HH:MM`` and ``:SS`` when seconds are not zero) of a FILETIME
    (UTC); "" for 0 or a time that cannot be shown."""
    ticks = high << 32 | low
    if not ticks:
        return ""
    try:
        when = datetime.fromtimestamp((ticks - _EPOCH) / 1e7)
    except (OverflowError, OSError, ValueError):
        return ""
    return when.strftime("%Y-%m-%d %H:%M") + (when.strftime(":%S") if when.second else "")


def filetime_of(date: str) -> tuple[int, int]:
    """(low, high) of the FILETIME of an editor date (local time); (0, 0) for an empty date."""
    if not date:
        return 0, 0
    fmt = "%Y-%m-%d %H:%M:%S" if date.count(":") == 2 else "%Y-%m-%d %H:%M" if ":" in date else "%Y-%m-%d"
    try:
        stamp = datetime.strptime(date, fmt).astimezone(timezone.utc).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0, 0
    ticks = int(round(stamp * 1e7)) + _EPOCH
    return ticks & 0xFFFFFFFF, ticks >> 32


# -- records --


def header_data(number: int, author: str, date: str, field_id: int, time: tuple[int, int] | None = None) -> bytes:
    low, high = time if time is not None else filetime_of(date)
    return (CTRL_ID + struct.pack("<IB", ATTR, 0) + wstr(make_command(number, low, high, author))
            + struct.pack("<II", field_id & 0xFFFFFFFF, number))


def begin_chars() -> bytes:
    return struct.pack("<H", 3) + BEGIN_ID + b"\x00" * 8 + struct.pack("<H", 3)


def end_info(number: int) -> bytes:
    return b"em%\x00" + b"\x01\xff\xff\x00" + struct.pack("<I", number)


def end_chars(number: int) -> bytes:
    return struct.pack("<H", 4) + end_info(number) + struct.pack("<H", 4)


def command_of(data: bytes) -> str:
    (n,) = struct.unpack_from("<H", data, 9)
    return data[11: 11 + 2 * n].decode("utf-16-le", "replace")


def number_of(data: bytes) -> int | None:
    """The memo number of a ``%unk`` CTRL_HEADER that holds a memo command, else None."""
    if len(data) < 15 or data[:4] != CTRL_ID:
        return None
    (n,) = struct.unpack_from("<H", data, 9)
    if len(data) < 11 + 2 * n + 8 or parse_command(command_of(data)) is None:
        return None
    return struct.unpack_from("<I", data, 11 + 2 * n + 4)[0]


def check_author(author: str) -> None:
    if any(c in author for c in BAD_AUTHOR):
        from ..app.common import EditError

        raise EditError("a memo author in an HWP 5.0 file cannot have / \\ or ; in it")


def list_header(count: int) -> bytes:
    return struct.pack("<H", count) + b"\x00" * 14


# -- the tail of the last section --


def split_tail(records: list) -> tuple[list, list]:
    """(body records, memo records) of the records of the last section: the memo records are the ones from the first
    MEMO_LIST after the last level-0 paragraph on, when they are exactly memo blocks (MEMO_LIST, LIST_HEADER and
    paragraphs that end with the 0x80000000 one); otherwise all records are the body."""
    last = None
    for i in range(len(records) - 1, -1, -1):
        if records[i].tag == R.TAG_PARA_HEADER and records[i].level == 0:
            last = i
            break
    if last is None:
        return records, []
    at = next((i for i in range(last + 1, len(records))
               if records[i].tag == R.TAG_MEMO_LIST and records[i].level == 1), None)
    if at is None:
        return records, []
    tail = records[at:]
    return (records[:at], tail) if valid_tail(tail) else (records, [])


def valid_tail(tail: list) -> bool:
    i, n = 0, len(tail)
    seen: set[int] = set()
    while i < n:
        if tail[i].tag != R.TAG_MEMO_LIST or tail[i].level != 1 or len(tail[i].data) != 4:
            return False
        number = struct.unpack("<I", tail[i].data)[0]
        if number in seen or i + 2 >= n or tail[i + 1].tag != R.TAG_LIST_HEADER or tail[i + 1].level != 1:
            return False
        seen.add(number)
        i += 2
        count = 0
        ended = False
        while i < n and tail[i].tag == R.TAG_PARA_HEADER and tail[i].level == 1 and len(tail[i].data) >= 4:
            ended = bool(struct.unpack_from("<I", tail[i].data)[0] & 0x80000000)
            count += 1
            i += 1
            while i < n and tail[i].level >= 2:
                i += 1
            if ended:
                break
        if not count or not ended:
            return False
    return True


def groups(roots: list) -> list[tuple[int, object, object, list]]:
    """(number, MEMO_LIST node, LIST_HEADER node, paragraph nodes) of the memo blocks among the roots of a tree built
    from the tail records (nodes with ``.rec`` or with ``.tag`` / ``.data``)."""
    def tag(n):
        return n.rec.tag if hasattr(n, "rec") else n.tag

    def data(n):
        return n.rec.data if hasattr(n, "rec") else n.data

    out = []
    i = 0
    while i < len(roots):
        if tag(roots[i]) != R.TAG_MEMO_LIST or i + 1 >= len(roots) or tag(roots[i + 1]) != R.TAG_LIST_HEADER:
            i += 1
            continue
        number = struct.unpack("<I", data(roots[i]))[0]
        head, lh = roots[i], roots[i + 1]
        j = i + 2
        paras = []
        while j < len(roots) and tag(roots[j]) == R.TAG_PARA_HEADER:
            paras.append(roots[j])
            j += 1
            if struct.unpack_from("<I", data(paras[-1]))[0] & 0x80000000:
                break
        out.append((number, head, lh, paras))
        i = j
    return out
