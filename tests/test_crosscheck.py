"""Read our output back with an independent implementation (python-hwpx).

Skipped when python-hwpx is not installed (``pip install -e .[crosscheck]``).
This catches cases our own validator would miss because it shares our
assumptions; it is still not a substitute for opening the file in 한글.
"""

import pytest

hwpx = pytest.importorskip("hwpx")

from opendocs_hwp import HwpxDocument, PageSetup  # noqa: E402


def test_python_hwpx_reads_text_and_structure(tmp_path):
    doc = HwpxDocument(PageSetup(landscape=True))
    doc.add_paragraph("첫 구역", bold=True)
    p = doc.add_paragraph("탭\t다음")
    p.add_run(" 빨강", color="#FF0000")
    doc.add_section()
    doc.add_paragraph("둘째 구역", style="본문")
    path = tmp_path / "x.hwpx"
    doc.save(path)

    other = hwpx.HwpxDocument.open(str(path))
    assert len(other.sections) == 2
    text = other.text.plain()
    for expected in ("첫 구역", "탭\t다음 빨강", "둘째 구역"):
        assert expected in text
    report = other.validate()
    assert list(report.issues) == []


def test_python_hwpx_reads_feature_document(tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
    try:
        import features
    finally:
        sys.path.pop(0)

    path = tmp_path / "features.hwpx"
    features.build().save(path)
    other = hwpx.HwpxDocument.open(str(path))
    assert list(other.validate().issues) == []
    text = other.text.plain()
    for expected in ("항목", "셀 안의 둘째 문단", "각주가 달린 문장입니다", "글머리표 1", "45행"):
        assert expected in text
