"""문서마당: documents to start a new document from, and the user's own templates.

The built-in templates are written here in Python with the library's own writer (:class:`HwpxDocument`): tables, styles,
headers and footers, page numbers. Two things the writer has no call for are added afterwards through the editor's
model (the same path the editor itself saves by): the 누름틀 (click-here fields) for the blanks and the page border.
A blank is written as ``⟦안내문⟧`` in the text; :func:`finish` turns each into a click-here field whose guide text is
the text between the brackets. Every layout, wording and colour here is made up for this project: no template of 한글, no
government form and no real organisation's layout, name or logo.

:func:`build` gives a template as HWPX or HWP 5.0 bytes (cached). The user's templates live in a per-user folder
(``$OPENDOCS_HWP_TEMPLATES``, else ``~/.opendocs-hwp/templates``)::

    <id>.hwpx | <id>.hwp     the document, as the editor saved it
    <id>.json                {"name", "format", "savedAt"}

``<id>`` is 16 hex digits made here; a request never names a path, only an id of that shape (the server finds the files
itself), and a name is a label, never part of a path.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import time
from pathlib import Path

from ..hwp5.records import HwpError
from ..hwp5.validate import validate_hwp
from ..hwp5.writer import hwpx_to_hwp
from ..hwpx.document import HwpxDocument
from ..hwpx.section import PageSetup
from ..hwpx.validate import validate_hwpx
from .autosave import _private_dir, _write_private
from .common import EditError

MAX_TEMPLATES = 100
MAX_BYTES = 20 * 1024 * 1024
NAME_MAX = 60
GUIDE = re.compile("⟦([^⟦⟧]{1,80})⟧")
GUIDE_COLOR = "#FF0000"
ID = re.compile(r"^[0-9a-f]{16}$")

NAVY = "#1F3864"
BLUE = "#DCE6F2"
GREY = "#F2F2F2"
TEAL = "#2E75B6"
WHITE = "#FFFFFF"


def mm(v: float) -> int:
    return round(v * 283.465)


def _page(**kw) -> PageSetup:
    base = {"margin_left": mm(25), "margin_right": mm(25), "margin_top": mm(20), "margin_bottom": mm(18),
            "margin_header": mm(10), "margin_footer": mm(10)}
    base.update(kw)
    return PageSetup(**base)


# --------------------------------------------------------------------- helpers --


def widths(total: int, *ratios: float) -> list[int]:
    s = sum(ratios)
    out = [int(total * r / s) for r in ratios]
    out[-1] += total - sum(out)
    return out


def put(cell, text: str, *, align: str = "left", bg: str | None = None, valign: str = "center", **char) -> None:
    """Replace the text of a table cell (lines split at newlines) with the given format."""
    cell._node.paragraphs.clear()
    for line in str(text).split("\n"):
        cell.add_paragraph(line, align=align, line_spacing=130, **char)
    if bg:
        cell.background = bg
    cell.vertical_align = valign


def heights(table, row: int, h: int) -> None:
    for node in table._node.cells.values():
        if node.row == row:
            node.height = max(node.height, h)


def grid(doc, rows, cols, col_widths, *, data=None, row_h=None, label_cols=(), label_bg=BLUE, header_rows=0, align="center",
         **kw):
    """A bordered table; ``label_cols`` get a shaded, bold, centred look, the first ``header_rows`` rows too."""
    t = doc.add_table(rows, cols, col_widths=col_widths, header_rows=header_rows, align=align, treat_as_char=False,
                      border_color=kw.pop("border_color", "#7F7F7F"), **kw)
    for r in range(rows):
        if row_h:
            heights(t, r, row_h)
        for c in range(cols):
            try:
                cell = t.cell(r, c)
            except KeyError:
                continue
            text = data[r][c] if data and r < len(data) and c < len(data[r]) else ""
            head = r < header_rows
            if head or c in label_cols:
                put(cell, text, align="center", bg=label_bg, bold=True, size=10)
            else:
                put(cell, text, size=10)
    return t


def title(doc, text, *, size=22, color=NAVY, before=0, after=1200, align="center", **kw):
    return doc.add_paragraph(text, align=align, size=size, bold=True, color=color, space_before=before, space_after=after,
                             **kw)


def para(doc, text="", *, size=11, **kw):
    return doc.add_paragraph(text, size=size, line_spacing=kw.pop("line_spacing", 160), **kw)


def gap(doc, pt=8):
    return doc.add_paragraph("", size=pt)


def banner(doc, text, width, *, bg=NAVY, color=WHITE, size=18, h=mm(14)):
    """A one-cell shaded band with the text in it (a title bar)."""
    t = doc.add_table(1, 1, col_widths=[width], align="center", treat_as_char=False, border_color=bg)
    heights(t, 0, h)
    put(t.cell(0, 0), text, align="center", bg=bg, bold=True, size=size, color=color)
    return t


def page_footer(doc, text=""):
    doc.set_page_number("bottom_center", side_char="-")
    if text:
        f = doc.add_footer(text, align="right", size=8, color="#7F7F7F")
        return f


# ------------------------------------------------------------------- templates --


def t_official():
    doc = HwpxDocument(_page())
    w = doc.page.text_width
    title(doc, "⟦기관명⟧", size=20, after=300)
    doc.add_paragraph("⟦부서명⟧ · ⟦주소⟧ · 전화 ⟦전화번호⟧", align="center", size=9, color="#595959", space_after=1000)
    t = grid(doc, 4, 2, widths(w, 1.4, 6), label_cols=(0,), row_h=mm(9), data=[
        ["문서 번호", "⟦문서 번호⟧"], ["시행 일자", "⟦2000. 1. 1.⟧"], ["수 신", "⟦수신 기관 또는 수신자⟧"], ["제 목", "⟦제목⟧"]])
    put(t.cell(3, 1), "⟦제목을 쓰세요⟧", bold=True, size=12)
    gap(doc, 14)
    para(doc, "1. 관련: ⟦관련 근거(문서 번호, 법령 등)⟧", space_after=300)
    para(doc, "2. ⟦본문 내용을 쓰세요. 목적, 내용, 요청 사항의 순서로 씁니다.⟧", space_after=300)
    para(doc, "    가. ⟦세부 내용⟧", margin_left=1000)
    para(doc, "    나. ⟦세부 내용⟧", margin_left=1000, space_after=300)
    para(doc, "3. 붙임: ⟦붙임 서류 이름⟧ 1부.  끝.", space_after=2400)
    doc.add_paragraph("⟦기관장 직위와 이름⟧", align="center", size=18, bold=True, space_before=1200, space_after=1600)
    s = grid(doc, 2, 3, widths(w, 1, 1, 1), header_rows=1, row_h=mm(8), data=[["담당", "검토", "결재"], ["", "", ""]])
    heights(s, 1, mm(16))
    page_footer(doc)
    return doc


def t_report():
    doc = HwpxDocument(_page())
    w = doc.page.text_width
    for _ in range(5):
        gap(doc, 20)
    title(doc, "⟦보고서 제목⟧", size=30, before=3000, after=800)
    doc.add_paragraph("⟦부제 또는 한 줄 설명⟧", align="center", size=14, color="#595959", space_after=4000)
    cover = grid(doc, 3, 2, widths(w, 1, 3), label_cols=(0,), row_h=mm(9), data=[
        ["작성자", "⟦이름⟧"], ["소 속", "⟦부서⟧"], ["작성일", "⟦2000. 1. 1.⟧"]])
    for _ in range(6):
        gap(doc, 20)
    doc.add_paragraph("⟦기관 또는 팀 이름⟧", align="center", size=16, bold=True, color=NAVY)
    doc.add_section(_page())
    doc.add_header("⟦보고서 제목⟧", align="right", size=9, color="#7F7F7F")
    page_footer(doc)
    banner(doc, "1. 개요", w, size=13, h=mm(9))
    gap(doc, 6)
    grid(doc, 3, 2, widths(w, 1.3, 5), label_cols=(0,), row_h=mm(9), data=[
        ["목 적", "⟦보고 목적⟧"], ["기 간", "⟦시작일 ~ 종료일⟧"], ["대 상", "⟦대상 또는 범위⟧"]])
    gap(doc, 12)
    banner(doc, "2. 추진 내용", w, size=13, h=mm(9))
    gap(doc, 6)
    para(doc, "⟦핵심 내용 첫째⟧", list_type="bullet")
    para(doc, "⟦핵심 내용 둘째⟧", list_type="bullet")
    para(doc, "⟦핵심 내용 셋째⟧", list_type="bullet", space_after=600)
    banner(doc, "3. 결과와 분석", w, size=13, h=mm(9))
    gap(doc, 6)
    grid(doc, 4, 3, widths(w, 2, 2, 3), header_rows=1, row_h=mm(8), data=[
        ["항 목", "목 표", "실 적"], ["⟦항목⟧", "⟦목표⟧", "⟦실적과 해석⟧"], ["⟦항목⟧", "⟦목표⟧", "⟦실적과 해석⟧"],
        ["⟦항목⟧", "⟦목표⟧", "⟦실적과 해석⟧"]])
    gap(doc, 12)
    banner(doc, "4. 향후 계획", w, size=13, h=mm(9))
    gap(doc, 6)
    para(doc, "⟦앞으로 할 일과 일정⟧", space_after=600)
    para(doc, "붙임: ⟦붙임 자료⟧", size=10, color="#595959")
    return doc, {"border": {"section": 0, "type": "DOUBLE_SLIM", "width": 0.5, "color": NAVY, "offset": mm(12)}}


def t_minutes():
    doc = HwpxDocument(_page())
    w = doc.page.text_width
    title(doc, "회  의  록", size=24, after=600)
    t = grid(doc, 4, 4, widths(w, 1.2, 3, 1.2, 3), label_cols=(0, 2), row_h=mm(9), data=[
        ["회의명", "⟦회의 이름⟧", "일 시", "⟦날짜와 시간⟧"], ["장 소", "⟦장소⟧", "작성자", "⟦작성자⟧"],
        ["참석자", "⟦참석자 이름⟧", "", ""], ["불참자", "⟦불참자와 사유⟧", "", ""]])
    t.merge(2, 1, 2, 3)
    t.merge(3, 1, 3, 3)
    gap(doc, 12)
    doc.add_paragraph("■ 안건과 논의", size=13, bold=True, color=NAVY, space_after=300)
    d = grid(doc, 5, 4, widths(w, 0.7, 2.3, 4, 1.6), header_rows=1, row_h=mm(16), data=[
        ["번호", "안 건", "논의 내용과 결정 사항", "담당·기한"],
        ["1", "⟦안건⟧", "⟦논의 내용⟧", "⟦담당⟧"], ["2", "⟦안건⟧", "⟦논의 내용⟧", "⟦담당⟧"],
        ["3", "⟦안건⟧", "⟦논의 내용⟧", "⟦담당⟧"], ["4", "", "", ""]])
    heights(d, 0, mm(8))
    gap(doc, 12)
    doc.add_paragraph("■ 다음 회의", size=13, bold=True, color=NAVY, space_after=300)
    para(doc, "일시: ⟦다음 회의 날짜⟧   장소: ⟦장소⟧   안건: ⟦예정 안건⟧")
    page_footer(doc)
    return doc


def t_resume():
    doc = HwpxDocument(_page(margin_top=mm(18)))
    w = doc.page.text_width
    title(doc, "이  력  서", size=26, after=600)
    t = grid(doc, 4, 5, widths(w, 1.1, 2.5, 1.1, 2.5, 1.8), label_cols=(0, 2), row_h=mm(10), data=[
        ["성 명", "⟦이름⟧", "생년월일", "⟦2000. 1. 1.⟧", ""], ["연락처", "⟦전화번호⟧", "이메일", "⟦이메일 주소⟧", ""],
        ["주 소", "⟦주소⟧", "", "", ""], ["희망 직무", "⟦지원 분야⟧", "", "", ""]])
    t.merge(0, 4, 3, 4)
    put(t.cell(0, 4), "사 진\n(3 × 4 cm)", align="center", bg=GREY, color="#7F7F7F", size=9)
    t.merge(2, 1, 2, 3)
    t.merge(3, 1, 3, 3)
    gap(doc, 10)
    doc.add_paragraph("학  력", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 4, 3, widths(w, 2.2, 4.2, 1.8), header_rows=1, row_h=mm(8), data=[
        ["기 간", "학교와 전공", "구 분"], ["⟦시작 ~ 종료⟧", "⟦학교, 전공⟧", "⟦졸업/재학⟧"],
        ["⟦시작 ~ 종료⟧", "⟦학교, 전공⟧", "⟦졸업/재학⟧"], ["", "", ""]])
    gap(doc, 10)
    doc.add_paragraph("경  력", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 4, 3, widths(w, 2.2, 3, 3.2), header_rows=1, row_h=mm(8), data=[
        ["기 간", "근무처와 직위", "담당 업무"], ["⟦시작 ~ 종료⟧", "⟦근무처, 직위⟧", "⟦담당 업무⟧"],
        ["⟦시작 ~ 종료⟧", "⟦근무처, 직위⟧", "⟦담당 업무⟧"], ["", "", ""]])
    gap(doc, 10)
    doc.add_paragraph("자격 · 면허 · 수상", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 3, 3, widths(w, 2.2, 4.2, 1.8), header_rows=1, row_h=mm(8), data=[
        ["취득일", "이름", "발급 기관"], ["⟦취득일⟧", "⟦자격·면허·수상⟧", "⟦기관⟧"], ["", "", ""]])
    gap(doc, 14)
    doc.add_paragraph("위 내용은 사실과 다름이 없습니다.", align="center", size=11, space_after=600)
    doc.add_paragraph("⟦2000. 1. 1.⟧", align="center", size=11, space_after=300)
    doc.add_paragraph("작성자  ⟦이름⟧  (서명)", align="center", size=12, bold=True)
    return doc


def t_selfintro():
    doc = HwpxDocument(_page())
    w = doc.page.text_width
    title(doc, "자 기 소 개 서", size=24, after=300)
    grid(doc, 1, 4, widths(w, 1, 2.4, 1, 2.4), label_cols=(0, 2), row_h=mm(9), data=[["성 명", "⟦이름⟧", "지원 분야", "⟦분야⟧"]])
    gap(doc, 12)
    for head, hint in (("1. 성장 과정", "어떤 환경에서 무엇을 배우며 자랐는지 씁니다."),
                       ("2. 성격의 장단점", "장점은 사례로 보여 주고, 단점은 고치려는 노력과 함께 씁니다."),
                       ("3. 지원 동기", "이 일에 관심을 가진 계기와 준비한 것을 씁니다."),
                       ("4. 입사 후 포부", "입사한 뒤 하고 싶은 일과 목표를 씁니다.")):
        banner(doc, head, w, bg=BLUE, color=NAVY, size=12, h=mm(8))
        gap(doc, 4)
        para(doc, f"⟦{hint}⟧", space_after=1400)
    page_footer(doc)
    return doc


def t_letter():
    doc = HwpxDocument(_page(margin_top=mm(30)))
    doc.add_paragraph("⟦2000년 1월 1일⟧", align="right", size=11, space_after=1600)
    doc.add_paragraph("⟦받는 분⟧ 님께", size=15, bold=True, color=NAVY, space_after=1200)
    para(doc, "⟦안부 인사를 쓰세요. 계절이나 요즘의 일로 시작하면 자연스럽습니다.⟧", space_after=500)
    para(doc, "⟦전하고 싶은 이야기를 쓰세요.⟧", space_after=500)
    para(doc, "⟦마무리 인사를 쓰세요.⟧", space_after=2400)
    doc.add_paragraph("⟦보내는 사람⟧ 드림", align="right", size=13, bold=True, space_before=600)
    return doc, {"border": {"section": 0, "type": "SOLID", "width": 0.3, "color": TEAL, "offset": mm(12)}}


def t_notice():
    doc = HwpxDocument(_page())
    w = doc.page.text_width
    banner(doc, "⟦행사 또는 안내 제목⟧", w, size=22, h=mm(22))
    gap(doc, 14)
    doc.add_paragraph("⟦한 줄 인사말을 쓰세요.⟧", align="center", size=12, space_after=1200)
    grid(doc, 5, 2, widths(w, 1.3, 5), label_cols=(0,), row_h=mm(11), data=[
        ["일 시", "⟦날짜와 시간⟧"], ["장 소", "⟦장소⟧"], ["대 상", "⟦참여 대상⟧"],
        ["신청 방법", "⟦신청 방법과 기한⟧"], ["문 의", "⟦담당 부서와 전화번호⟧"]])
    gap(doc, 14)
    doc.add_paragraph("안내 사항", size=13, bold=True, color=NAVY, space_after=300)
    para(doc, "⟦알려야 할 내용 첫째⟧", list_type="bullet")
    para(doc, "⟦알려야 할 내용 둘째⟧", list_type="bullet")
    para(doc, "⟦알려야 할 내용 셋째⟧", list_type="bullet", space_after=2000)
    doc.add_paragraph("⟦2000년 1월 1일⟧", align="center", size=12, space_after=300)
    doc.add_paragraph("⟦발신 기관⟧", align="center", size=17, bold=True)
    return doc


def _items_table(doc, w, rows, *, last_label="금액"):
    data = [["번호", "품 목", "규 격", "수 량", "단 가", last_label]]
    for k in range(1, rows + 1):
        data.append([str(k), "⟦품목⟧" if k == 1 else "", "", "", "", ""])
    t = grid(doc, rows + 1, 6, widths(w, 0.8, 3.2, 1.6, 1, 1.6, 1.8), header_rows=1, row_h=mm(8), data=data)
    return t


def t_quote():
    doc = HwpxDocument(_page(margin_top=mm(18)))
    w = doc.page.text_width
    title(doc, "견  적  서", size=26, after=500)
    grid(doc, 3, 2, widths(w, 1.4, 5), label_cols=(0,), row_h=mm(9), data=[
        ["수 신", "⟦받는 분⟧ 귀하"], ["견적일", "⟦2000. 1. 1.⟧"], ["유효 기간", "견적일로부터 ⟦30⟧일"]])
    gap(doc, 10)
    doc.add_paragraph("아래와 같이 견적합니다.", size=11, space_after=300)
    g = grid(doc, 1, 2, widths(w, 1.4, 5), label_cols=(0,), row_h=mm(11), data=[["합계 금액", "일금 ⟦금액⟧원정 (부가세 ⟦포함/별도⟧)"]])
    put(g.cell(0, 1), "일금 ⟦금액⟧원정 (부가세 ⟦포함/별도⟧)", bold=True, size=12)
    gap(doc, 10)
    _items_table(doc, w, 10)
    s = grid(doc, 3, 2, widths(w, 7.2, 1.8), label_cols=(0,), row_h=mm(8), data=[["소 계", ""], ["부가세", ""], ["합 계", ""]])
    gap(doc, 10)
    doc.add_paragraph("공급자", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 3, 4, widths(w, 1.1, 2.6, 1.1, 2.6), label_cols=(0, 2), row_h=mm(8), data=[
        ["상 호", "⟦상호⟧", "대표자", "⟦대표자 이름⟧"], ["주 소", "⟦주소⟧", "", ""], ["연락처", "⟦전화번호⟧", "이메일", "⟦이메일⟧"]])
    gap(doc, 8)
    para(doc, "비고: ⟦납기, 결제 조건 등⟧", size=10, color="#595959")
    return doc


def t_invoice():
    doc = HwpxDocument(_page(margin_top=mm(18)))
    w = doc.page.text_width
    title(doc, "거 래 명 세 서", size=24, after=400)
    grid(doc, 1, 4, widths(w, 1.1, 2.4, 1.1, 2.4), label_cols=(0, 2), row_h=mm(9), data=[["거래일자", "⟦2000. 1. 1.⟧", "명세서 번호", "⟦번호⟧"]])
    gap(doc, 8)
    p = grid(doc, 4, 4, widths(w, 0.9, 2.2, 0.9, 2.2), label_cols=(0, 2), row_h=mm(9), data=[
        ["공급자", "⟦상호⟧", "공급받는자", "⟦상호⟧"], ["대표자", "⟦이름⟧", "담당자", "⟦이름⟧"],
        ["연락처", "⟦전화번호⟧", "연락처", "⟦전화번호⟧"], ["주 소", "⟦주소⟧", "주 소", "⟦주소⟧"]])
    gap(doc, 10)
    _items_table(doc, w, 12, last_label="공급가액")
    grid(doc, 2, 4, widths(w, 1.4, 2.6, 1.4, 2.6), label_cols=(0, 2), row_h=mm(9), data=[
        ["공급가액 합계", "", "세 액", ""], ["총 합계", "", "미수금", ""]])
    gap(doc, 14)
    grid(doc, 1, 4, widths(w, 1.1, 2.4, 1.1, 2.4), label_cols=(0, 2), row_h=mm(14), data=[["인도자", "(서명)", "인수자", "(서명)"]])
    return doc


def t_worklog():
    doc = HwpxDocument(_page())
    w = doc.page.text_width
    title(doc, "업 무 일 지", size=24, after=500)
    grid(doc, 1, 6, widths(w, 1, 1.8, 1, 1.8, 1, 1.8), label_cols=(0, 2, 4), row_h=mm(9), data=[
        ["작성일", "⟦2000. 1. 1.⟧", "작성자", "⟦이름⟧", "부 서", "⟦부서⟧"]])
    gap(doc, 10)
    doc.add_paragraph("■ 오늘 한 일", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 7, 4, widths(w, 1.5, 4.5, 1.2, 2), header_rows=1, row_h=mm(9), data=[
        ["시 간", "업무 내용", "진행률", "비 고"], ["⟦09:00~⟧", "⟦업무⟧", "⟦%⟧", ""], ["", "", "", ""], ["", "", "", ""],
        ["", "", "", ""], ["", "", "", ""], ["", "", "", ""]])
    gap(doc, 10)
    doc.add_paragraph("■ 내일 할 일", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 3, 1, [w], row_h=mm(9), data=[["⟦내일의 계획⟧"], [""], [""]], align="center")
    gap(doc, 10)
    doc.add_paragraph("■ 이슈와 건의", size=12, bold=True, color=NAVY, space_after=200)
    grid(doc, 2, 1, [w], row_h=mm(14), data=[["⟦막힌 일, 도움이 필요한 일⟧"], [""]])
    page_footer(doc)
    return doc


def t_weekly():
    doc = HwpxDocument(_page(landscape=True, margin_left=mm(15), margin_right=mm(15), margin_top=mm(15), margin_bottom=mm(12)))
    w = doc.page.text_width
    title(doc, "주 간 계 획 표", size=22, after=300)
    grid(doc, 1, 4, widths(w, 1, 3, 1, 3), label_cols=(0, 2), row_h=mm(8), data=[["기 간", "⟦월 일 ~ 월 일⟧", "이 름", "⟦이름⟧"]])
    gap(doc, 6)
    days = ["구 분", "월", "화", "수", "목", "금", "토", "일"]
    data = [days, ["오 전"] + [""] * 7, ["오 후"] + [""] * 7, ["저 녁"] + [""] * 7, ["메 모"] + [""] * 7]
    data[1][1] = "⟦할 일⟧"
    t = grid(doc, 5, 8, widths(w, 1, 2, 2, 2, 2, 2, 2, 2), header_rows=1, label_cols=(0,), row_h=mm(26), data=data)
    heights(t, 0, mm(9))
    gap(doc, 6)
    para(doc, "이번 주 목표: ⟦목표⟧", size=11)
    return doc


def t_award():
    doc = HwpxDocument(_page(margin_top=mm(40), margin_bottom=mm(30)))
    doc.add_paragraph("제 ⟦번호⟧ 호", align="right", size=12, space_after=2400)
    doc.add_paragraph("상    장", align="center", size=44, bold=True, color="#7B2D26", space_after=2800)
    doc.add_paragraph("⟦부문 또는 상 이름⟧", align="center", size=16, bold=True, space_after=1200)
    doc.add_paragraph("⟦소속⟧    ⟦받는 사람 이름⟧", align="center", size=22, bold=True, space_after=2800)
    para(doc, "위 사람은 ⟦공적 내용을 쓰세요⟧ 하였기에 이 상장을 수여합니다.", align="center", size=15, line_spacing=200, space_after=3600)
    doc.add_paragraph("⟦2000년 1월 1일⟧", align="center", size=15, space_after=2800)
    doc.add_paragraph("⟦수여 기관⟧    ⟦직위와 이름⟧", align="center", size=20, bold=True)
    return doc, {"border": {"section": 0, "type": "DOUBLE_SLIM", "width": 1.0, "color": "#7B2D26", "offset": mm(12)}}


def t_thanks():
    doc = HwpxDocument(_page(margin_top=mm(40), margin_bottom=mm(30)))
    doc.add_paragraph("감  사  장", align="center", size=40, bold=True, color="#1E5B3A", space_after=3200)
    doc.add_paragraph("⟦받는 분⟧ 님", align="center", size=22, bold=True, space_after=2400)
    para(doc, "⟦감사하는 이유와 도움 받은 내용을 쓰세요.⟧", align="center", size=14, line_spacing=200, space_after=1600)
    para(doc, "깊은 감사의 마음을 담아 이 감사장을 드립니다.", align="center", size=14, line_spacing=200, space_after=3600)
    doc.add_paragraph("⟦2000년 1월 1일⟧", align="center", size=14, space_after=2400)
    doc.add_paragraph("⟦보내는 기관 또는 사람⟧", align="center", size=19, bold=True)
    return doc, {"border": {"section": 0, "type": "SLIM_THICK", "width": 1.0, "color": "#1E5B3A", "offset": mm(14)}}


# id, category, name, description, builder
TEMPLATES = [
    ("official", "업무 문서", "공문 (기안문 형식)", "머리 정보 표, 번호 붙은 본문, 결재란이 있는 공문입니다.", t_official),
    ("report", "업무 문서", "보고서 (표지와 본문)", "표지에 쪽 테두리가 있고, 개요·추진 내용·결과·계획 틀이 있습니다.", t_report),
    ("minutes", "업무 문서", "회의록", "회의 정보, 안건별 논의와 결정, 다음 회의를 적습니다.", t_minutes),
    ("worklog", "업무 문서", "업무 일지", "시간별 업무, 내일 계획, 이슈를 적는 하루 일지입니다.", t_worklog),
    ("weekly", "일정", "주간 계획표 (가로)", "월요일부터 일요일까지 오전·오후·저녁 칸이 있는 가로 용지 표입니다.", t_weekly),
    ("resume", "개인 문서", "이력서", "인적 사항, 학력, 경력, 자격을 적는 표 형식 이력서입니다.", t_resume),
    ("selfintro", "개인 문서", "자기소개서", "성장 과정, 장단점, 지원 동기, 포부의 네 항목 틀입니다.", t_selfintro),
    ("letter", "개인 문서", "편지", "쪽 테두리가 있는 편지지입니다.", t_letter),
    ("notice", "안내", "안내문 · 공지문", "제목 띠, 일시·장소·대상·문의 표와 안내 사항이 있습니다.", t_notice),
    ("quote", "상거래", "견적서", "합계 금액, 품목 표, 소계·부가세·합계, 공급자 정보가 있습니다.", t_quote),
    ("invoice", "상거래", "거래명세서", "공급자와 공급받는자, 품목 표, 합계, 인수 서명란이 있습니다.", t_invoice),
    ("award", "증서", "상장", "이중 쪽 테두리 안에 상장 문구를 적습니다.", t_award),
    ("thanks", "증서", "감사장", "굵은 선과 가는 선 쪽 테두리의 감사장입니다.", t_thanks),
]
CATEGORIES = list(dict.fromkeys(t[1] for t in TEMPLATES))
BY_ID = {t[0]: t for t in TEMPLATES}


# ----------------------------------------------------------------- finishing --


def _guides(model: dict) -> int:
    """Turn every ``⟦guide⟧`` of the model into a click-here field (guide text in red italics). Returns how many."""
    shapes = model["charShapes"]
    guide_cs: dict[int, int] = {}
    count = 0

    def shape_for(cs: int) -> int:
        if cs not in guide_cs:
            new = copy.deepcopy(shapes[cs])
            new.update(color=GUIDE_COLOR, italic=True, id=len(shapes), base=cs)
            shapes.append(new)
            guide_cs[cs] = new["id"]
        return guide_cs[cs]

    def walk(paragraphs: list[dict]) -> None:
        nonlocal count
        for p in paragraphs:
            out = []
            for it in p["items"]:
                for lst in it.get("lists") or ():
                    walk(lst.get("paragraphs") or [])
                if "t" not in it or "⟦" not in it["t"]:
                    out.append(it)
                    continue
                text, cs, at = it["t"], it["cs"], 0
                for m in GUIDE.finditer(text):
                    if m.start() > at:
                        out.append({"t": text[at:m.start()], "cs": cs})
                    count += 1
                    tb, te = f"tg{count}b", f"tg{count}e"
                    out.append({"tmp": tb, "cs": cs, "kind": "fieldBegin", "fieldType": "CLICK_HERE", "name": "",
                                "dirty": False, "guide": m.group(1), "memo": ""})
                    out.append({"t": m.group(1), "cs": shape_for(cs)})
                    out.append({"tmp": te, "cs": cs, "kind": "fieldEnd", "begin": tb})
                    at = m.end()
                if at < len(text):
                    out.append({"t": text[at:], "cs": cs})
            p["items"] = out

    for sec in model["sections"]:
        walk(sec["paragraphs"])
    return count


def _page_border(model: dict, spec: dict) -> None:
    sec = model["sections"][spec.get("section", 0)]
    line = {"type": spec["type"], "width": spec["width"], "color": spec["color"]}
    none = {"type": "NONE", "width": 0.1, "color": "#000000"}
    new_id = max(int(k) for k in model["borderFills"]) + 1
    model["borderFills"][new_id] = {"id": new_id, "base": 1, "sides": {
        "left": dict(line), "right": dict(line), "top": dict(line), "bottom": dict(line), "diagonal": dict(none)},
        "fill": None, "diag": {"slash": False, "backSlash": False}}
    entry = {"borderFill": new_id, "textBorder": "PAPER", "headerInside": False, "footerInside": False,
             "fillArea": "PAPER", "offset": [spec["offset"]] * 4}
    sec["pageBorder"] = {k: dict(entry, offset=list(entry["offset"])) for k in ("BOTH", "EVEN", "ODD")}


def finish(raw: bytes, extras: dict | None = None) -> bytes:
    """HWPX bytes of a built document with its click-here fields and page border."""
    from .server import load  # late: server imports this module

    adapter = load(raw)
    model = adapter.export()
    _guides(model)
    if extras and extras.get("border"):
        _page_border(model, extras["border"])
    adapter.apply(model)
    return adapter.to_bytes()


_cache: dict[tuple[str, str], bytes] = {}


def build(template_id: str, fmt: str = "hwpx") -> bytes:
    """The template as ``hwpx`` or ``hwp`` bytes."""
    if template_id not in BY_ID:
        raise EditError(f"no such template: {template_id}")
    if fmt not in ("hwpx", "hwp"):
        raise EditError("the format is hwpx or hwp")
    key = (template_id, fmt)
    if key not in _cache:
        built = BY_ID[template_id][4]()
        doc, extras = built if isinstance(built, tuple) else (built, None)
        data = finish(doc.to_bytes(), extras)
        if fmt == "hwp":
            data = hwpx_to_hwp(data)
        errors = [str(i) for i in (validate_hwp(data) if fmt == "hwp" else validate_hwpx(data)) if i.severity == "error"]
        if errors:
            raise HwpError(f"template {template_id} is invalid: {errors[:3]}")
        _cache[key] = data
    return _cache[key]


def listing() -> list[dict]:
    return [{"id": i, "category": c, "name": n, "desc": d} for i, c, n, d, _ in TEMPLATES]


# ------------------------------------------------------------ the user's own --


def user_root() -> Path:
    override = os.environ.get("OPENDOCS_HWP_TEMPLATES")
    return Path(override).expanduser() if override else Path.home() / ".opendocs-hwp" / "templates"


def _dir() -> Path:
    return _private_dir(user_root())


def check_name(name: object) -> str:
    if not (isinstance(name, str) and name == name.strip() and 1 <= len(name) <= NAME_MAX
            and all(c.isprintable() for c in name)):
        raise EditError(f"the template name is 1 to {NAME_MAX} characters, without line breaks or blanks at the ends")
    return name


def user_list() -> list[dict]:
    out = []
    try:
        metas = sorted(_dir().glob("*.json"))
    except OSError:
        return []
    for meta in metas:
        if not ID.match(meta.stem):
            continue
        try:
            info = json.loads(meta.read_bytes())
            fmt = info["format"]
            if fmt not in ("hwpx", "hwp") or not isinstance(info["name"], str) or not (meta.with_suffix("." + fmt)).is_file():
                continue
            out.append({"id": meta.stem, "name": info["name"], "format": fmt, "savedAt": float(info.get("savedAt") or 0)})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda e: -e["savedAt"])


def user_save(name: object, data: bytes, fmt: str, *, replace: bool = False) -> dict:
    name = check_name(name)
    if fmt not in ("hwpx", "hwp") or len(data) > MAX_BYTES:
        raise EditError("the document cannot be stored as a template")
    existing = [t for t in user_list() if t["name"] == name]
    if existing and not replace:
        raise EditError(f"같은 이름의 문서마당이 이미 있습니다: {name}")
    if not existing and len(user_list()) >= MAX_TEMPLATES:
        raise EditError(f"내 문서마당에는 {MAX_TEMPLATES}개까지 저장할 수 있습니다.")
    for old in existing:
        user_delete(old["id"])
    tid = secrets.token_hex(8)
    root = _dir()
    _write_private(root / f"{tid}.{fmt}", data)
    _write_private(root / f"{tid}.json", json.dumps({"name": name, "format": fmt, "savedAt": time.time()},
                                                    ensure_ascii=False).encode())
    return {"id": tid, "name": name, "format": fmt}


def _check_id(tid: object) -> str:
    if not (isinstance(tid, str) and ID.match(tid)):
        raise EditError("bad template id")
    return tid


def user_read(tid: object) -> tuple[bytes, str, str]:
    """(bytes, format, name) of a user template."""
    tid = _check_id(tid)
    for t in user_list():
        if t["id"] == tid:
            try:
                return (_dir() / f"{tid}.{t['format']}").read_bytes(), t["format"], t["name"]
            except OSError as exc:
                raise EditError(f"cannot read the template: {exc.strerror or exc}") from None
    raise EditError("no such template")


def user_delete(tid: object) -> bool:
    tid = _check_id(tid)
    gone = False
    for ext in (".hwpx", ".hwp", ".json"):
        try:
            (_dir() / f"{tid}{ext}").unlink()
            gone = True
        except OSError:
            pass
    return gone
