"""Generate a sample HWPX document exercising the supported features.

    python examples/hello.py out/hello.hwpx
"""

from __future__ import annotations

import sys
from pathlib import Path

from opendocs_hwp import HwpxDocument, units, validate_hwpx


def build() -> HwpxDocument:
    doc = HwpxDocument()
    doc.metadata.title = "opendocs-hwp 예제"
    doc.metadata.creator = "opendocs-hwp"

    doc.add_paragraph("opendocs-hwp HWPX 쓰기 예제", align="center", size=18, bold=True)
    doc.add_paragraph("공개 스펙 기반으로 생성한 문서입니다.", align="center", color="#666666")
    doc.add_paragraph("")

    doc.add_paragraph("글자 모양", style="개요 1")
    p = doc.add_paragraph("기본 ")
    p.add_run("굵게", bold=True)
    p.add_run(" ")
    p.add_run("기울임", italic=True)
    p.add_run(" ")
    p.add_run("밑줄", underline=True)
    p.add_run(" ")
    p.add_run("취소선", strikeout=True)
    p.add_run(" ")
    p.add_run("빨간색", color="#FF0000")
    p.add_run(" ")
    p.add_run("14pt", size=14)
    p.add_run(" ")
    p.add_run("맑은 고딕", font="맑은 고딕")
    p.add_run(" H")
    p.add_run("2", subscript=True)
    p.add_run("O, x")
    p.add_run("2", superscript=True)

    doc.add_paragraph("문단 모양", style="개요 1")
    doc.add_paragraph("왼쪽 정렬", align="left")
    doc.add_paragraph("가운데 정렬", align="center")
    doc.add_paragraph("오른쪽 정렬", align="right")
    doc.add_paragraph(
        "양쪽 정렬과 줄 간격 200%: 이 문단은 여러 줄로 넘어가도록 충분히 긴 문장을 넣었습니다. "
        "한글이 문서를 열 때 줄 나눔을 다시 계산하므로 linesegarray 없이도 올바르게 보여야 합니다.",
        line_spacing=200,
    )
    doc.add_paragraph(
        "첫 줄 들여쓰기 10pt, 왼쪽 여백 20pt: 들여쓰기와 여백이 함께 적용된 문단입니다. "
        "두 번째 줄부터는 왼쪽 여백만 적용됩니다.",
        indent=units.pt(10),
        margin_left=units.pt(20),
    )
    doc.add_paragraph("문단 위 12pt 간격", space_before=units.pt(12))

    doc.add_paragraph("탭과 줄바꿈", style="개요 1")
    doc.add_paragraph("항목\t값\n두 번째 줄(Shift+Enter)\t값2")
    doc.add_paragraph("특수문자: <태그> & \"따옴표\" '작은따옴표' © ① ㉠ 漢字 にほんご 😀")

    doc.add_paragraph("쪽 나누기", style="개요 1")
    doc.add_paragraph("이 문단은 새 쪽에서 시작합니다.", page_break=True)
    doc.add_paragraph("본문 스타일 문단입니다.", style="본문")
    return doc


def main() -> int:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "out/hello.hwpx")
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = build()
    doc.save(target)
    issues = validate_hwpx(target)
    for issue in issues:
        print(issue)
    print(f"wrote {target} ({target.stat().st_size} bytes, {len(issues)} issue(s))")
    return 1 if any(i.severity == "error" for i in issues) else 0


if __name__ == "__main__":
    raise SystemExit(main())
