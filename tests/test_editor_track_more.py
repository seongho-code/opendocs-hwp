"""Tracked paragraph marks and objects on the server and in the library: resolving a deletion or an insertion that
takes paragraph marks (``paraend``) joins the paragraphs, in the model, the exports and the HWPX -> HWP
conversion alike. Recording them is tested in test_editor_track_more_e2e.py."""

from __future__ import annotations

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import track as TRK
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.writer import hwpx_to_hwp

from test_editor_tables import open_doc, save
from test_editor_track import FORMATS, check, mark, server, with_tables  # noqa: F401  (fixture)


def texts(model: dict) -> list[str]:
    return ["".join(i.get("t", "") for i in p["items"]) for p in model["sections"][0]["paragraphs"]]


def joined_file(server, tmp_path, hwp: bool):
    """Four paragraphs: "하나 둘" and "셋 넷" lose "둘" + mark + "셋 ", a mark is inserted inside "다섯여섯"."""
    doc = HwpxDocument()
    for t in ("하나 둘", "셋 넷", "다섯", "여섯"):
        doc.add_paragraph(t)
    path = tmp_path / ("join.hwp" if hwp else "join.hwpx")
    if hwp:
        path.write_bytes(doc.to_hwp_bytes())
    else:
        doc.save(path)
    opened = open_doc(server, path)
    model = with_tables(opened["model"], ["홍길동"], [("Delete", 1), ("Insert", 1)])
    ps = model["sections"][0]["paragraphs"]
    first, second, third = ps[-4], ps[-3], ps[-2]
    cs = first["items"][-1]["cs"]
    lead = [i for i in first["items"] if "t" not in i]
    first["items"] = lead + [{"t": "하나 ", "cs": cs}, mark("deleteBegin", 1, "a1"), {"t": "둘", "cs": cs},
                             mark("deleteEnd", 1, "a2", paraend=1)]
    second["items"] = [mark("deleteBegin", 1, "a3"), {"t": "셋 ", "cs": cs}, mark("deleteEnd", 1, "a4"),
                       {"t": "넷", "cs": cs}]
    third["items"] = [{"t": "다섯", "cs": cs}, mark("insertBegin", 2, "a5"), mark("insertEnd", 2, "a6", paraend=1)]
    save(server, opened, model)
    return path, check(path, hwp)


@FORMATS
def test_resolving_joins_the_paragraphs(server, tmp_path, hwp):
    path, model = joined_file(server, tmp_path, hwp)
    assert texts(model) == ["하나 둘", "셋 넷", "다섯", "여섯"]
    assert texts(TRK.resolve_all(model, "final")) == ["하나 넷", "다섯", "여섯"]
    assert texts(TRK.resolve_all(model, "original")) == ["하나 둘", "셋 넷", "다섯여섯"]


@pytest.mark.parametrize("choice,want", [("final", ["하나 넷", "다섯", "여섯"]),
                                         ("original", ["하나 둘", "셋 넷", "다섯여섯"])])
def test_hwpx_to_hwp_resolves_paragraph_marks(server, tmp_path, choice, want):
    path, _ = joined_file(server, tmp_path, False)
    data = hwpx_to_hwp(path, track_changes=choice)
    assert HwpFile.open(data).text.split("\n")[:len(want)] == want
