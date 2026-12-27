"""The script entry of the editor's model: ``model["script"]`` is True while the document holds a script (one that is
not 한글's empty one) and False after 문서 스크립트 > 모두 지우기, so removing it is one undo step like any other.

A document without a script has no entry. What was removed is kept by the adapter for the session (``script_stash``),
so that undoing after a save puts the scripts back.
"""

from __future__ import annotations

from .. import docscripts as DS
from .common import EditError


def export(adapter, container, model: dict) -> None:
    if DS.has(container):
        if getattr(adapter, "script_stash", None) is None:
            adapter.script_stash = DS.stash(container)
        model["script"] = True


def apply(adapter, container, model: dict) -> None:
    wanted = model.get("script")
    if wanted is None:
        return
    if not isinstance(wanted, bool):
        raise EditError("script must be true or false")
    now = DS.has(container)
    if not wanted and now:
        DS.remove(container)
    elif wanted and not now and getattr(adapter, "script_stash", None) is not None:
        DS.restore(container, adapter.script_stash)
