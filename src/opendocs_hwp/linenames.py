"""OWPML line-type names in HWP binary order.

[관찰: 15차 뷰어] 한글 writes and reads the double wave as ``DOUBLEWAVE``; the spelling ``DOUBLE_WAVE`` draws nothing.
``LineNames`` accepts the old spelling when a name is looked up, so files written before that still load."""

from __future__ import annotations

ALIASES = {"DOUBLE_WAVE": "DOUBLEWAVE"}


def canon(name):
    """The name 한글 uses (``DOUBLE_WAVE`` -> ``DOUBLEWAVE``); anything else unchanged."""
    return ALIASES.get(name, name) if isinstance(name, str) else name


class LineNames(list):
    """A list of line names whose ``in`` and ``index`` also take the old spelling of the double wave."""

    def __contains__(self, item) -> bool:
        return list.__contains__(self, canon(item))

    def index(self, item, *args):
        return list.index(self, canon(item), *args)
