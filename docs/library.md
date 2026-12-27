# 라이브러리 사용법

```python
from opendocs_hwp import HwpxDocument, PageSetup, units

doc = HwpxDocument()                       # A4 세로, 한글 빈 문서와 같은 기본 스타일
doc.metadata.title = "보고서"

doc.add_paragraph("제목", align="center", size=18, bold=True)
doc.add_paragraph("개요", style="개요 1")   # 한글 기본 스타일 이름(또는 "Outline 1")

p = doc.add_paragraph("본문은 ")
p.add_run("굵게", bold=True)
p.add_run(", ")
p.add_run("빨갛게", color="#FF0000")
p.add_run(" 쓸 수 있습니다.")

doc.add_paragraph("항목\t값\n다음 줄")      # \t = 탭, \n = 줄바꿈(Shift+Enter)
doc.add_paragraph("들여쓰기", indent=units.pt(10), line_spacing=200)
doc.add_paragraph("새 쪽", page_break=True)

doc.add_section(PageSetup(landscape=True))  # 새 구역(가로 용지)
doc.add_paragraph("가로 용지 구역")

doc.save("out.hwpx")
```

- 글자 옵션: `bold`, `italic`, `underline`, `strikeout`, `size`(pt), `color`("#RRGGBB"), `font`(글꼴 이름),
  `superscript`, `subscript`, `char_spacing`(자간 %), `width_ratio`(장평 %)
- 문단 옵션: `align`(left/right/center/justify/distribute), `line_spacing`(%), `indent`, `margin_left`,
  `margin_right`, `space_before`, `space_after`(HWPUNIT, `units.pt()`/`units.mm()`로 변환),
  `keep_with_next`, `keep_lines`, `widow_orphan`
- 같은 서식은 자동으로 하나의 글자/문단 모양을 공유합니다.

## 표

```python
table = doc.add_table(3, 3, data=[["항목", "수량", "비고"], ["사과", 3, ""], ["배", 5, "제철"]],
                      header_rows=1, align="center")
table.cell(0, 0).background = "#D9E2F3"     # 셀 배경
table.cell(2, 2).vertical_align = "bottom"   # top / center / bottom
table.cell(1, 2).paragraphs[0].add_run("굵게", bold=True)
cell = table.merge(1, 0, 2, 1)               # (1,0)~(2,1) 병합, 병합된 칸의 글자는 첫 칸으로 모임
cell.add_paragraph("셀 안 둘째 문단", italic=True)
```

- 너비는 `width`(전체) 또는 `col_widths`(열별, HWPUNIT)로 지정하고, 기본값은 본문 폭입니다.
- `header_rows`로 지정한 행은 제목 행이 되어 쪽이 넘어가면 반복됩니다.
- 한 쪽에 들어가는 짧은 표는 글자처럼 취급하고, 긴 표는 자동으로 쪽을 넘어 나뉩니다(`treat_as_char`로 강제 가능).

## 그림

```python
doc.add_picture("logo.png", align="center")             # 96 DPI 기준 크기, 본문 폭보다 크면 축소
doc.add_picture(png_bytes, width=units.mm(60))           # 한쪽만 주면 비율 유지
p = doc.add_paragraph("글자처럼 들어간 그림: ")
p.add_picture("icon.png", height=units.pt(10))
```

PNG, JPEG, GIF, BMP를 지원합니다. 같은 이미지를 여러 번 넣어도 파일 안에는 한 번만 저장됩니다.

## 머리말·꼬리말·쪽 번호

```python
doc.add_header("보고서 제목", align="right", size=9, color="#666666")
footer = doc.add_footer(align="center")
footer.paragraphs[0].add_run("- ")
footer.paragraphs[0].add_page_number()          # 꼬리말 안의 현재 쪽 번호
footer.paragraphs[0].add_run(" -")

doc.set_page_number("bottom_center")            # 또는 한글의 "쪽 번호 매기기"
```

`page_type="odd"`/`"even"`으로 홀수·짝수 쪽 머리말을 따로 둘 수 있습니다. 머리말·꼬리말과 쪽 번호는
현재 구역에 적용됩니다.

## 각주·미주

```python
p = doc.add_paragraph("각주가 달린 문장입니다")
p.add_footnote("각주 내용")       # 번호는 저장할 때 문서 순서대로 매겨짐
p.add_run(". 이어지는 문장")
p.add_endnote("미주 내용")
```

## 글머리표·번호 목록

```python
doc.add_bullet("항목")
doc.add_bullet("하위 항목", level=1)     # 수준마다 20pt 들여쓰기
doc.add_bullet("네모 글머리표", char="■")
doc.add_numbered("첫째")                 # 1.
doc.add_numbered("둘째")                 # 2.
doc.add_numbered("하위", level=1)        # 가.
doc.add_numbered("새 목록", restart=True)  # 다시 1.
```

전체 예제는 [examples/features.py](../examples/features.py)에 있습니다.

## HWP 5.0(.hwp)으로 저장

위 API로 만든 문서는 이름만 `.hwp`로 주면 HWP 5.0 파일로 저장됩니다.

```python
doc.save("out.hwp")                     # 확장자로 형식 결정 (.hwp → HWP 5.0, 그 밖 → HWPX)
doc.save(stream, format="hwp")          # 파일 객체에 쓸 때는 format 지정
data = doc.to_hwp_bytes()
```

```sh
opendocs-hwp convert 문서.hwpx 문서.hwp
```

- HWPX를 먼저 만든 뒤 요소마다 HWP 5.0 레코드로 옮깁니다(OWPML이 HWP 5.0 레코드의 XML 표현이라 1:1로 대응).
  출력 버전은 현재 한글이 쓰는 5.1.0.1이고, 스트림은 압축합니다.
- 위 기능(글자·문단 모양, 스타일, 탭·줄바꿈, 구역·단, 표, 그림, 머리말·꼬리말·쪽 번호, 각주·미주, 글머리표·번호·개요)을
  모두 옮기며, 그림 효과(그림자·네온·부드러운 가장자리·반사)도 옮깁니다.
- 누름틀·하이퍼링크 등 필드, 책갈피, 숨은 설명, 새 번호·감추기, 덧말·글자 겹침, 도형(선·사각형·타원·호·다각형·곡선·묶음)·글상자,
  수식, 캡션, 연결선, 글맵시, 도형 그림자, OLE 개체·차트, 변경 추적(`track_changes="keep"|"final"|"original"`)도 옮깁니다.
  옮기지 못하는 요소를 만나면 `HwpError`로 알립니다. 한글이 저장한 HWPX 시험 파일(hwpxlib) 17개가 모두 변환됩니다.
  연결선·글맵시·그림자·차트·변경 추적의 HWP 5.0 배치는 일부 [추정]이라 한글 뷰어 확인이 남았습니다.
- 줄 배치 정보는 문단마다 한 줄짜리 값만 넣습니다. 한글은 문서를 열 때 다시 배치합니다.

## HWP 5.0(.hwp)을 HWPX로 바꾸기

```python
from opendocs_hwp import HwpFile

data = HwpFile.open("양식.hwp").to_hwpx()   # HWPX 바이트
```

```sh
opendocs-hwp convert 문서.hwp 문서.hwpx
```

- DocInfo(글꼴·테두리/배경·글자·문단 모양·탭·번호·글머리표·스타일)는 `header.xml`로, 본문 레코드는 구역 XML로 옮깁니다.
  표, 그림, 도형·글상자, 수식, 캡션, 머리말·꼬리말, 각주·미주, 필드·책갈피, 바탕쪽, OLE·차트(OLE 개체로)를 옮깁니다.
- hwplib 시험 파일 42개(복사 제한이 있는 배포용 문서 1개 제외)를 바꾼 뒤 편집기 모델로 원본과 비교합니다(`tests/test_hwp5_to_hwpx.py`).
  옮기지 못하는 것(연결된 외부 그림, 종류를 모르는 도형 그림자)은 `HwpError`로 알리고, 그림 채우기의 외부 그림은 경고와 함께 뺍니다.
  자세한 대응은 [docs/hwp5-to-hwpx.md](hwp5-to-hwpx.md).

## 다른 형식으로 내보내기·가져오기 (DOCX, ODT, TXT, HTML, Markdown)

```sh
opendocs-hwp convert 문서.hwpx 문서.docx        # .odt, .txt, .html, .md도 같음 (입력은 .hwpx·.hwp·HWP 3.0)
opendocs-hwp convert 문서.hwp 문서.txt --option encoding=cp949 --option newline=crlf
opendocs-hwp convert 보고서.docx 보고서.hwpx    # .odt, .txt, .html, .md를 한글 문서(.hwpx·.hwp)로
```

- 내보내기는 사본을 씁니다. 표·그림·각주·글머리표·머리말 같은 서식은 그 형식이 담을 수 있는 만큼 옮기고, DOCX·ODT에서 뺀 것(도형, OLE, 차트 등)은 경고로 알립니다.
  TXT·HTML·Markdown의 `--option`: `encoding`(utf-8, utf-8-bom, utf-16, cp949), `newline`(lf, crlf), `headers`(true면 머리말·꼬리말 포함),
  `numbers`(개요 번호), HTML·Markdown의 그림 방식 등은 잘못된 키를 주면 오류 메시지에 나옵니다. 명령줄에서는 그림을 파일 안에 담습니다.
- 가져오기는 HTML·Markdown의 그림을 `data:` 주소나 그 파일이 있는 폴더 안의 파일에서만 읽고, 네트워크에서는 받지 않습니다.

## PDF로 저장

```sh
opendocs-hwp convert 문서.hwp 문서.pdf                       # .hwpx, HWP 3.0, .docx, .odt, .txt, .html, .md도 같음
opendocs-hwp convert 문서.hwp 문서.pdf --option pages=1-3,5 --option nup=2
```

```python
from opendocs_hwp.pdf import PdfError, to_pdf

to_pdf("문서.hwp", "문서.pdf")                                  # PDF 바이트도 돌려줍니다
data = to_pdf("문서.hwpx", pages="2-", hide_furniture=True)     # nup, reverse, watermark, memos
```

- 편집기의 인쇄와 같은 쪽을 만듭니다. 이 컴퓨터의 Chromium 계열 브라우저(Edge, Chrome, 웨일, Brave, Chromium)를 창 없이 띄워 쓰고,
  다른 것을 쓰려면 `--browser 경로`나 `OPENDOCS_HWP_BROWSER`, `to_pdf(..., browser=...)`로 알려 줍니다. 없으면 메시지를 내고
  종료 코드 1로 끝납니다(`PdfError`).
- 브라우저는 임시 프로필로 띄워 DevTools 파이프로만 다루고(포트를 열지 않음), 끝나면 프로필을 지웁니다. 제한 시간은 120초(`timeout=`)입니다.
- 글꼴은 이 컴퓨터에 있는 것을 씁니다. 용지 크기는 Chromium이 0.24pt 단위로 맞추므로 0.3mm 이내로 다를 수 있습니다.
- 인쇄 제한이 있는 배포용 문서는 만들지 않습니다.

## HWP 3.0(한글 3.x/97) 문서 바꾸기

```sh
opendocs-hwp convert 옛문서.hwp 새문서.hwpx   # 또는 새문서.hwp(HWP 5.0)
```

- 파일 앞부분의 서명으로 3.0 문서를 알아봅니다. 글자·문단 모양, 쪽 설정, 표(표 안의 표, 캡션 포함), 내장 그림과 캡션, 머리말·꼬리말, 각주·미주, 숨은 설명,
  쪽 번호를 옮기고 옮기지 못한 것은 경고로 알립니다. 라이브러리는 `opendocs_hwp.hwp3.convert_ex(...)`.
- 실제 한글 3.0 파일은 글자만 있는 것 하나로 시험했습니다(표·그림은 스펙대로 만든 시험 파일만). 자세한 내용은 [docs/hwp3-notes.md](hwp3-notes.md).

## 기존 HWPX 문서 읽기·수정

```python
from opendocs_hwp import HwpxFile

doc = HwpxFile.open("양식.hwpx")          # 한글이 저장한 문서
print(doc.text)                          # 본문·표·각주·머리말까지 문단 순서대로

doc.replace_text("{{이름}}", "홍길동")     # 서식이 다른 런에 걸친 글자도 바꿈
doc.fields["날짜"] = "2026-12-02"         # 누름틀(이름 붙은 필드) 채우기
print(dict(doc.fields))

table = doc.tables[0]
table.cell(1, 2).text = "완료"            # 병합 셀은 덮는 위치 어디로 접근해도 같은 셀
table.add_row(["새 행", 1, 2])            # 마지막 행 모양을 복사해 추가
table.cell(0, 0).background = "#FFF2CC"

sec = doc.sections[0]
p = sec.add_paragraph("추가 문단")         # 스타일을 안 주면 앞 문단 모양을 따라감
p.add_run(" 굵게", bold=True)
sec.add_paragraph("제목", style="개요 1", after=doc.paragraphs[0], align="center")
sec.add_table(2, 2, data=[["키", "값"], ["a", 1]], header_rows=1)
sec.add_picture("logo.png", align="center")

doc.save("결과.hwpx")
```

- 건드리지 않은 부분은 한글이 쓴 그대로 둡니다. 다른 ZIP 항목(그림, 스크립트, 미리보기 이미지 등)은 바이트 단위로 같고,
  수정한 XML 파트 안에서도 손대지 않은 요소·속성·네임스페이스 선언은 그대로입니다.
- 수정한 문단(과 그 문단을 품은 표의 문단)만 줄 배치 캐시(`linesegarray`)를 지워 한글이 다시 배치하게 합니다.
- 바꾸기는 표·필드 경계 같은 컨트롤을 넘어가지 않습니다. 새 글자는 일치가 시작된 런의 서식을 따릅니다.
- 누름틀이 안내문(빨간 글자)을 담고 있으면 채운 값은 주변 글자 모양으로 쓰고 "수정됨"(`dirty="1"`)으로 표시합니다.

명령줄에서도 쓸 수 있습니다.

```sh
opendocs-hwp text --fields 양식.hwpx
opendocs-hwp fill 양식.hwpx 결과.hwpx 날짜=2026-12-02 이름=홍길동 --replace "0000년=2026년"
```

## 기존 HWP 5.0(.hwp) 문서 읽기·수정

```python
from opendocs_hwp import HwpFile

doc = HwpFile.open("양식.hwp")
print(doc.text)
doc.replace_text("{{이름}}", "홍길동")
doc.fields["날짜"] = "2026-12-02"          # 누름틀 채우기
doc.tables[0].cell(1, 0).text = "첫 줄\n둘째 줄"   # 줄마다 셀 문단 하나
doc.add_paragraph("추가 문단")              # 앞 문단 모양을 따라감
doc.add_paragraph("제목", style="개요 1")
doc.paragraphs[3].delete()
doc.save("결과.hwp")
```

- 파일은 새 복합 파일(OLE)로 다시 쓰지만 바꾸지 않은 스트림(그림, 스크립트, 미리보기 이미지, 요약 정보)은 그대로이고,
  바꾼 스트림 안에서도 손대지 않은 레코드는 바이트 단위로 같습니다. 미리보기 텍스트(PrvText)는 새 본문으로 갱신합니다.
- 바꾸기는 컨트롤(표, 필드 시작/끝, 구역 정의 등)을 넘어가지 않습니다. 글자 모양 위치, 문단 글자 수,
  컨트롤 마스크를 함께 고치고, 수정한 문단의 줄 배치 정보는 한 줄로 초기화해 한글이 다시 배치하게 합니다.
- 암호·DRM 문서는 열지 않습니다(`HwpError`). 배포용 문서는 열어서 읽을 수 있고(`HwpFile.distribution`에 제한 정보),
  복사·인쇄 제한이 있는 문서는 저장·변환을 거절합니다. 자세한 정책은 [docs/hwp5-notes.md](hwp5-notes.md)의 "배포용 문서".
- 배포용 문서로 저장: `HwpFile.save_distribution("배포.hwp", password=..., no_print=True, no_copy=True)` 또는
  `opendocs-hwp convert 문서.hwp 배포.hwp --distribution [--password 암호] [--no-print] [--no-copy]`.
  암호를 담는 방식과 인쇄 제한 비트는 [추정]입니다.

명령줄의 `text`, `fill`, `validate`는 `.hwp`도 받습니다(형식은 파일 내용으로 판별).

## 검증

```sh
opendocs-hwp validate out.hwpx 결과.hwp
```

HWPX는 ZIP 구성(mimetype 위치·무압축), manifest/spine, `itemCnt`·`fontCnt`, id 중복, 모든 `...IDRef`
참조를 검사합니다. HWP 5.0은 복합 파일·FileHeader·압축·레코드 레벨, DocInfo의 `ID_MAPPINGS` 개수,
문단마다 글자 수·글자 모양·줄 배치·컨트롤 수, 문단 목록의 마지막 문단 표시와 개수를 검사합니다.
한글이 저장한 파일(HWPX 한글 2018~2024 저장본, HWP 5.0 hwplib 시험 파일 42개)은 오류 없이 통과합니다.
다만 이 검사를 통과해도 한글이 거부할 수 있으므로 **최종 확인은 한글(뷰어)로 열어 보는 것**입니다.

## 한글 ↔ 한자

```python
from opendocs_hwp import hanja

hanja.to_hangul("女子와 男女의 理由")   # '여자와 남녀의 이유' (두음 법칙, 여러 음은 낱말로)
hanja.candidates("한자")               # ['漢字', '漢子', '韓子'] (한 글자면 글자 후보)
hanja.meaning("漢", "한")              # '한수 한'
```

자료는 libhangul의 한자 사전(BSD 3-clause)이며 `NOTICE`에 조건이 있습니다.

## 맞춤법 검사

```python
from opendocs_hwp import spell

spell.check("몇일 동안 않되었다")   # [Issue(start=0, end=2, word='몇일', kind='rule', fix='며칠', ...), ...]
spell.suggest("책를")               # ['책을', ...]
spell.check("쀍뛟에서", frozenset({"쀍뛟"}))   # [] (사용자 낱말)
```

`kind`는 `rule`(고칠 말을 아는 흔한 실수) 또는 `word`(사전에 없는 말)입니다. 띄어쓰기는 검사하지 않습니다.
