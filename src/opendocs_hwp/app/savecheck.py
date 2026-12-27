"""The check before the editor writes a document.

The validators (``hwpx/validate.py``, ``hwp5/validate.py``) keep us from writing a broken document. A file that was
opened may have defects of its own that 한글 accepts (a style whose next style does not exist ...); they must not
keep the user from saving. So the problems of the result are compared with those of the document(s) it was made
from, and only new ones refuse the save. A document the library creates has no such original: it is checked as it is.
"""

from __future__ import annotations

import re
from collections import Counter

from ..hwp5.to_hwpx import convert_ex as hwp_to_hwpx_ex
from ..hwp5.validate import validate_hwp
from ..hwp5.writer import hwpx_to_hwp
from ..hwpx.validate import Issue, validate_hwpx

#: a reference to something that is not there: a copy of it (a pasted paragraph, a shape derived from the broken one)
#: is no worse, so one such problem in the original allows any number of the same
_DANGLING = re.compile(r"does not exist|is not in the manifest|is not a master page")
_SUBJECT = re.compile(r"^(paraPr|charPr|style) \d+ ")


def _is_hwpx(data: bytes) -> bool:
    return data[:4] == b"PK\x03\x04"


def _errors(data: bytes) -> list[Issue]:
    issues = validate_hwpx(data) if _is_hwpx(data) else validate_hwp(data)
    return [i for i in issues if i.severity == "error"]


def _key(issue: Issue) -> tuple[str, str]:
    """A problem without what an edit may renumber: which shape or style has it, which section it is in."""
    return re.sub(r"section\d+", "section", issue.part), _SUBJECT.sub(r"\1 * ", issue.message)


def _like(data: bytes, original: bytes) -> list[Issue]:
    """The problems ``original`` has in the format of ``data`` (converted to it first when it is the other one)."""
    try:
        if _is_hwpx(data) != _is_hwpx(original):
            original = hwp_to_hwpx_ex(original)[0] if _is_hwpx(data) else hwpx_to_hwp(original)
        return _errors(original)
    except Exception:  # noqa: BLE001 - nothing to compare with: every problem of the result counts
        return []


def refusals(data: bytes, *originals: bytes | None) -> list[str]:
    """The problems of ``data`` that none of the ``originals`` it was made from already had (empty = write it)."""
    errors = _errors(data)
    if not errors:
        return []
    had: Counter = Counter()
    for original in originals:
        if original:
            had |= Counter(_key(i) for i in _like(data, original))
    out = []
    for issue in errors:
        key = _key(issue)
        if had[key] > 0:
            if not _DANGLING.search(issue.message):
                had[key] -= 1
            continue
        out.append(str(issue))
    return out
