"""메모 (memos) in the editor: a field of type MEMO around the text it comments on, holding a paragraph list.

Model: the same ``fieldBegin`` / ``fieldEnd`` pair as hyperlinks and click-here fields (app/marks.py), with
``fieldType: "MEMO"`` and the extra fields::

    {"kind": "fieldBegin", "fieldType": "MEMO", "author": "홍길동", "date": "2026-12-03 14:05",
     "lists": [{"tmp"/"key", "paragraphs": [...]}]}

The text between begin and end is the commented range (it may be empty: the memo then sits at a point). ``author``
(0-64 characters) and ``date`` (empty or ``YYYY-MM-DD`` with an optional `` HH:MM[:SS]``) may be edited on a known
memo; the memo's own paragraphs are edited like any list. Memos in files are shown and kept even when they are of a
kind this module did not make (a memo's other data is not touched).

[추정] Nobody here has a file that 한글 wrote with memos, so the storage is modelled on the other fields; the public
specification only names the control id (``%%me``), the DocInfo memo shape and a memo list header
(HWPTAG_MEMO_LIST) at the end of the last section. What is written:

* HWPX: ``hp:fieldBegin type="MEMO" editable="1"`` with ``hp:parameters`` (``Prop`` 0, ``Command``, ``Author``,
  ``CreateDateTime`` as strings) and the memo's ``hp:subList`` inside the field begin, then ``hp:fieldEnd``.
* HWP 5.0: a ``%%me`` field CTRL_HEADER like the other fields (command string
  ``Memo:set:<n>:Author:wstring:<n>:<author> Date:wstring:<n>:<date> `` in the style of the click-here command), a
  child LIST_HEADER with the memo paragraphs (as in a hidden comment), and the field end inline control.

Both are converted into each other by hwp5/writer.py and hwp5/to_hwpx_body.py. Whether 한글 itself reads them is
not verified.
"""

from __future__ import annotations

import re

from .common import EditError

AUTHOR_MAX = 64
TEXT_MAX = 20000
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2}(:\d{2})?)?")
FIELDS = ("author", "date")


#: [관찰] 한글 refused every HWP 5.0 file that had a memo written the way this editor guessed (the ``%%me`` field with its
#: paragraphs as child records; also with a DocInfo MEMO_SHAPE and a section-end MEMO_LIST), and no 한글-saved sample
#: with a memo is public. The editor and the HWPX -> HWP writer therefore do not write new memos to HWP 5.0.
#: The old guessed layout stays available for the tests, which need HWP files with memos as older versions wrote them
#: (such memos are still read and edited in place).
WRITE_HWP5 = False
HWP5_REFUSED = ("메모는 HWP 5.0 파일에 넣을 수 없습니다(한글이 읽는 저장 모양을 알 수 없어 만든 파일을 한글이 열지 못합니다). "
                "HWPX로 저장한 문서에서 사용하세요.")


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


def export_hwpx(field) -> dict:
    from .marks import HP, _param as xml_param

    out = {}
    for key, name in (("author", "Author"), ("date", "CreateDateTime")):
        p = xml_param(field, name)
        out[key] = (p.text or "") if p is not None else ""
    return out
