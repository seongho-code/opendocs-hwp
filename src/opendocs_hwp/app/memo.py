"""메모 (memos) in the editor: a field of type MEMO around the text it comments on, holding a paragraph list.

Model: the same ``fieldBegin`` / ``fieldEnd`` pair as hyperlinks and click-here fields (app/marks.py), with
``fieldType: "MEMO"`` and the extra fields::

    {"kind": "fieldBegin", "fieldType": "MEMO", "author": "홍길동", "date": "2026-12-03 14:05",
     "lists": [{"tmp"/"key", "paragraphs": [...]}]}

The text between begin and end is the commented range (it may be empty: the memo then sits at a point). ``author``
(0-64 characters) and ``date`` (empty or ``YYYY-MM-DD`` with an optional `` HH:MM[:SS]``) may be edited on a known
memo; the memo's own paragraphs are edited like any list. Memos in files are shown and kept even when they are of a
kind this module did not make (a memo's other data is not touched).

HWPX [관찰, public description]: the form 한글 2024 writes, from python-hwpx docs/internals/memo-structure.md and rhwp
tests/cases/issue_5866_memo_field_hwpx.rs: ``hp:fieldBegin type="MEMO"`` with seven ``hp:parameters`` (Prop, Command = the HWP
command, ID, Number, Author, MemoShapeIDRef 65535, CreateDateTime = local time ``...T..:..:..Z``) and the memo's
``hp:subList`` inside the field begin. Memos of the older four-parameter form (empty Command) are still read.

HWP 5.0 [관찰]: 한글's layout, written by this editor since 한글-saved files with memos were seen (hwp5/memo5.py has the
record details): the commented text is an ordinary field begin/end pair whose CTRL_HEADER is ``%unk`` with the command
``MEMO/65535/<n>/<FILETIME low>/<FILETIME high>/<author>/\\;;``; the memo paragraphs are blocks (MEMO_LIST, LIST_HEADER,
paragraphs) after the last paragraph of the last section, in document order; DocInfo has a MEMO_SHAPE. The first
guess (a ``%%me`` field with its paragraphs as child records) was refused by 한글; files an old version wrote that
way are still read and edited in place, but nothing writes that layout any more.

``date`` is local time (``YYYY-MM-DD HH:MM``); in HWP 5.0 it is the memo's FILETIME (UTC) shown in the local time zone
[추정: that 한글 shows the creation time in the local zone]. The memo text is part of ``HwpFile.text`` (the block
paragraphs at the end of the document come after the body text).

Both formats are converted into each other by hwp5/writer.py and hwp5/to_hwpx_body.py.
"""

from __future__ import annotations

import re

from .common import EditError

AUTHOR_MAX = 64
TEXT_MAX = 20000
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?")
FIELDS = ("author", "date")


#: [관찰] 한글 refused every HWP 5.0 file with a memo written in the first guessed layout (``%%me`` field with child
#: records), so that layout is not written. New memos go out in the layout 한글 itself writes (hwp5/memo5.py); set this
#: to False to refuse them again.
WRITE_HWP5 = True
HWP5_REFUSED = ("메모는 HWP 5.0 파일에 넣을 수 없습니다. HWPX로 저장한 문서에서 사용하세요.")


def _u16len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def check_author(value: object) -> str:
    if not isinstance(value, str) or len(value) > AUTHOR_MAX:
        raise EditError(f"bad memo author (at most {AUTHOR_MAX} characters)")
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or value != value.strip():
        raise EditError("bad memo author: control characters or surrounding space")
    return value


def check_date(value: object) -> str:
    if not isinstance(value, str) or (value and not DATE_RE.fullmatch(value)):
        raise EditError("bad memo date (YYYY-MM-DD HH:MM)")
    return value


def check_item(it: dict) -> None:
    """A new memo: author, date and one paragraph list with a paragraph."""
    check_author(it.get("author", ""))
    check_date(it.get("date", ""))
    lists = it.get("lists")
    if not (isinstance(lists, list) and len(lists) == 1 and isinstance(lists[0], dict) and lists[0].get("paragraphs")):
        raise EditError("a memo needs one paragraph list with a paragraph")
    size = 0
    for p in lists[0]["paragraphs"]:
        for x in p.get("items", ()):
            if "t" in x:
                size += len(x["t"])
            else:
                raise EditError("a memo holds text only")
    if size > TEXT_MAX:
        raise EditError("the memo is too long")


def command(author: str, date: str) -> str:
    """The HWP 5.0 command string of a memo field."""
    body = f"Author:wstring:{_u16len(author)}:{author} Date:wstring:{_u16len(date)}:{date} "
    return f"Memo:set:{_u16len(body)}:{body} "


def _param(cmd: str, key: str) -> str:
    marker = f"{key}:wstring:"
    at = cmd.find(marker)
    if at < 0:
        return ""
    pos = at + len(marker)
    colon = cmd.find(":", pos)
    if colon < 0 or not cmd[pos:colon].isdigit():
        return ""
    return cmd[colon + 1: colon + 1 + int(cmd[pos:colon])]


def export_command(cmd: str) -> dict:
    return {"author": _param(cmd, "Author"), "date": _param(cmd, "Date")}


def export_hwp5(node, cmd: str) -> dict:
    return export_command(cmd)


ISO_RE = re.compile(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):(\d{2})Z?")


def iso_of(date: str) -> str:
    """The ``CreateDateTime`` parameter of 한글 2024's HWPX memos: local time as ``YYYY-MM-DDTHH:MM:SSZ`` (the Z is not UTC)."""
    if not date:
        return ""
    day, _, rest = date.partition(" ")
    parts = (rest.split(":") + ["00", "00"])[:3] if rest else ["00", "00", "00"]
    return f"{day}T{parts[0]}:{parts[1]}:{parts[2]}Z"


def date_of_iso(text: str) -> str:
    """The editor's date of a ``CreateDateTime`` text (an editor date of the older form is kept as it is)."""
    m = ISO_RE.fullmatch(text or "")
    if m is None:
        return text or ""
    return f"{m.group(1)} {m.group(2)}" + ("" if m.group(3) == "00" else f":{m.group(3)}")


def hwpx_params(number: int, author: str, date: str) -> list[tuple[str, str, bool]]:
    """The seven parameters 한글 2024 writes into a memo's field begin: (name, text, is string)
    [관찰, public description: python-hwpx docs/internals/memo-structure.md, rhwp issue_5866_memo_field_hwpx]."""
    from ..hwp5 import memo5 as M5

    low, high = M5.filetime_of(date)
    return [("Prop", "0", False), ("Command", M5.make_command(number, low, high, author), True),
            ("ID", f"memo{number}", True), ("Number", str(number), False), ("Author", author, True),
            ("MemoShapeIDRef", str(M5.GROUP), True), ("CreateDateTime", iso_of(date), True)]


def export_hwpx(field) -> dict:
    """author and date of a memo field: from its Command when that is a memo command, else from the Author and
    CreateDateTime parameters (the older form of this editor)."""
    from ..hwp5 import memo5 as M5
    from .marks import HP, _param as xml_param

    def text(name: str) -> str:
        p = xml_param(field, name)
        return (p.text or "") if p is not None else ""

    info = M5.parse_command(text("Command"))
    if info is not None:
        return {"author": info["author"], "date": M5.date_of(info["low"], info["high"])}
    return {"author": text("Author"), "date": date_of_iso(text("CreateDateTime"))}
