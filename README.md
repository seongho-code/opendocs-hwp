# opendocs-hwp

한글(HWP·HWPX) 문서를 **공개된 자료만으로** 만들고, 읽고, 고치는 순수 Python 라이브러리와 편집기입니다.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)

![브라우저 편집기에서 연 HWPX 문서](https://raw.githubusercontent.com/seongho-code/opendocs-hwp/main/docs/images/editor.png)

<sub>브라우저 편집기(`opendocs-hwp edit`)에서 연 문서입니다. 이 문서도 아래 API로 만들었고, 한글 뷰어에서도 같은 모양으로 열립니다.</sub>

- **새 문서 쓰기**: HWPX(OWPML)와 HWP 5.0(.hwp)으로 씁니다. 글자·문단 모양, 스타일, 표, 그림, 머리말·꼬리말, 각주·미주, 글머리표·번호
- **기존 문서 고치기**: 한글로 만든 .hwp·.hwpx 양식을 열어 글자를 바꾸고 누름틀과 표를 채웁니다. 건드리지 않은 부분은 원본 바이트 그대로 둡니다
- **변환**: HWP 5.0 ↔ HWPX, HWP 3.0 → HWPX, DOCX·ODT·HTML·Markdown·TXT로 내보내기와 가져오기
- **편집기**: 한글과 비슷한 메뉴·리본을 갖춘 WYSIWYG 편집기를 브라우저나 맥 앱에서 씁니다. 표·그림·수식·차트·변경 추적·메일 머지까지
- **의존성 없음**: Python 3.10 이상의 표준 라이브러리만 씁니다

## 빠르게 시작하기

```sh
pip install git+https://github.com/seongho-code/opendocs-hwp
```

새 문서 만들기:

```python
from opendocs_hwp import HwpxDocument

doc = HwpxDocument()
doc.add_paragraph("회의록", align="center", size=16, bold=True)
p = doc.add_paragraph("일시: 2026년 12월 8일  ")
p.add_run("장소: 3층 회의실", color="#1F5FBF")
doc.add_table(2, 3, data=[["안건", "담당", "기한"], ["예산안 검토", "홍길동", "12/15"]], header_rows=1)
doc.save("회의록.hwp")            # 확장자가 .hwpx면 HWPX로 저장
```

한글로 만든 양식 채우기:

```python
from opendocs_hwp import HwpFile      # .hwpx 문서는 HwpxFile

doc = HwpFile.open("신청서.hwp")
doc.fields["성명"] = "홍길동"          # 누름틀 채우기
doc.replace_text("0000년", "2026년")
doc.save("신청서_홍길동.hwp")
```

명령줄:

```sh
opendocs-hwp edit 문서.hwp                # 편집기 열기 (파일 없이 실행하면 새 문서)
opendocs-hwp convert 문서.hwp 문서.hwpx    # .hwp ↔ .hwpx, .docx, .odt, .md, .html, .txt
opendocs-hwp text 문서.hwp                 # 본문 글자 뽑기
```

**English** — opendocs-hwp writes, reads and edits Hancom Hangul (한글) word-processor documents, HWPX (OWPML, KS X 6101)
and HWP 5.0, in pure Python, built only from Hancom's published format documents. It converts between HWP, HWPX, DOCX,
ODT, HTML and Markdown, and comes with a browser-based WYSIWYG editor. No runtime dependencies.
Hangul, HWP and Hancom are trademarks of Hancom Inc.; this project is independent of Hancom.

> 본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.

([한컴 HWP 문서 파일 형식 사용권 및 저작권](https://www.hancom.com/support/downloadCenter/hwpOwpml)에 따라 사용자 인터페이스,
설명서, 도움말, 소스에 적는 고지입니다. 편집기에서는 도움말 > opendocs-hwp 정보에 있습니다.)

Apache License 2.0으로 배포합니다([LICENSE](LICENSE), [NOTICE](NOTICE)). 한글, HWP, 한컴은 한글과컴퓨터의 상표이며,
이 프로젝트는 한글과컴퓨터와 관계없는 독립 프로젝트입니다.

## 개발용 설치

```sh
git clone https://github.com/seongho-code/opendocs-hwp && cd opendocs-hwp
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,crosscheck]"   # crosscheck: 교차 검증용 python-hwpx
```

## 화면에서 편집하기 (`opendocs-hwp edit`)

```sh
.venv/bin/opendocs-hwp edit 문서.hwp      # .hwpx도 됩니다. 파일 없이 실행하면 새 문서
```

브라우저에 편집기가 열립니다. 이 컴퓨터(127.0.0.1)에서만 접속되는 서버이고, 터미널에 나온 주소(접근 토큰 포함)로만
쓸 수 있으며, 문서는 밖으로 보내지 않습니다. 끝내려면 터미널에서 Ctrl+C를 누릅니다.
`--port N`으로 포트를 정하고, `--no-browser`이면 주소만 출력합니다.

<details>
<summary><b>편집기에서 되는 것 (전체 목록)</b></summary>

- 쪽 단위 표시: 용지·여백, 글자·문단 모양, 표(병합·테두리·배경·제목 행 반복·쪽 넘김), 그림, 글상자·도형,
  캡션, 머리말/꼬리말(양쪽·홀수·짝수), 쪽 번호, 각주·미주, 글머리표·문단 번호, 쪽 테두리/배경
- 글자 입력(한글 입력기 조합 포함), 지우기(Backspace/Delete, 단어 단위), 문단 나누기(Enter), 줄바꿈(Shift+Enter),
  쪽 나누기(Ctrl+Enter), 되돌리기·다시 실행, 마우스·키보드 선택(두 번 클릭 단어, 세 번 클릭 문단), 복사·잘라내기·붙이기
- 표 셀, 머리말/꼬리말, 각주·미주, 글상자, 캡션 안의 글자 편집. 표 안에서 Tab/Shift+Tab은 다음/이전 셀로 이동
- 저장(Ctrl+S), 다른 이름으로 저장(Ctrl+Shift+S), HWPX 문서를 .hwp로·HWP 5.0 문서를 .hwpx로 저장, 확대/축소
- 서식 도구 모음(2단계): 스타일, 글꼴, 크기(크게·작게), 진하게·기울임·밑줄·취소선(Ctrl+B/I/U), 위·아래 첨자,
  글자 색, 형광펜, 정렬(양쪽·왼쪽·가운데·오른쪽·배분, Ctrl+Shift+M/L/C/R/T), 줄 간격.
  아무것도 선택하지 않고 서식을 고르면 다음에 입력하는 글자에 적용됩니다. 저장할 때 새 글자·문단 모양을 문서에 추가합니다
  (같은 모양이 있으면 그것을 씁니다)
- 표 편집(3단계): 표 만들기, 셀 블록(F5, 마우스 끌기, Shift+방향키), 줄·칸 추가(위·아래·왼쪽·오른쪽, Alt+Insert,
  표 안에서 Ctrl+Enter는 아래 줄 추가)와 지우기(Alt+Delete), 셀 합치기(M)·나누기(S), 셀 배경색, 테두리 모두/없음.
  블록을 잡고 서식을 고르면 모든 셀에 적용됩니다
- 그림 넣기: 그림 단추(파일 고르기), 그림 붙여넣기, 쪽 위로 끌어 놓기. 글자처럼 취급하는 그림으로 들어가고, 눌러서 고른 뒤 모서리를
  끌어 크기를 바꾸며(Shift: 비율 무시), Delete로 지웁니다. 문서에 있던 그림의 크기도 바꿀 수 있습니다
- 쪽 도구 모음: 머리말·꼬리말 넣기(양쪽·홀수쪽·짝수쪽)와 지우기, 쪽 번호(위치·모양·줄표), 각주(Ctrl+N, N)·미주(Ctrl+N, E)
- 개체: 그림·도형을 눌러 고른 뒤 끌어서 옮기고(방향키로 1mm씩), 손잡이 8개로 크기를 바꿉니다. 개체 속성 대화상자에서 글자처럼 취급,
  본문과의 배치(어울림·자리 차지·글 뒤로·글 앞으로), 크기, 위치(기준·정렬·거리), 바깥 여백, 선·채우기를 바꿉니다. 어울림 개체는 글이 피해 갑니다
- 도형 넣기: 선·사각형·타원·글상자 도구로 쪽 위에 끌어서 그립니다. 글상자에는 바로 글자를 입력합니다
- 편집 용지(F7): 용지 종류·방향·여백·제본, 구역 나누기(Alt+Shift+Enter), 새 번호로 시작, 감추기(머리말·꼬리말·쪽 번호·테두리·배경)
- 오른쪽 단추 메뉴(Shift+F10): 잘라내기·복사하기·붙이기, 글자·문단 모양, 표 줄·칸 조작, 개체 속성·캡션·순서, 하이퍼링크·누름틀 고치기,
  편집 용지, 다단 설정, 구역 나누기
- 그림 자르기(대화상자·자르기 손잡이), 회전(회전 손잡이·각도)·뒤집기, 캡션 넣기·지우기(위·아래·왼쪽·오른쪽, 그림·표 번호),
  개체 순서(맨 앞·맨 뒤·앞으로·뒤로). 표 칸·머리말/꼬리말·각주·글상자 안에도 그림과 도형을 넣습니다
- 수식(Ctrl+N, M): 한글 수식 스크립트(분수·근호·행렬·적분·합·극한·경우·그리스 문자 등)를 그려 보여 주고, 수식 대화상자에서
  스크립트를 미리 보며 넣거나 고칩니다(두 번 클릭 또는 Enter)
- 스타일(F6): 스타일 추가·편집·지우기(쓰던 문단은 고른 스타일로 바뀜). 문단 테두리/배경(문단 모양), 글자 테두리/음영(글자 모양),
  쪽 테두리/배경(양쪽·홀수·짝수, 종이·본문 기준)
- 다단 설정: 단 개수·종류(일반·배분·평행)·너비(같게·단마다)·간격·구분선, 단 나누기(Ctrl+Shift+Enter), 다단 나누기(Ctrl+Alt+Enter)
- 표 2차: 표/셀 속성(P; 크기·위치·여백·쪽 경계 나눔·제목 줄, 셀 여백·보호·한 줄로 입력, 변마다 테두리·대각선, 배경), 칸·줄 경계를 끌어
  크기 바꾸기(셀 블록에서 Ctrl/Alt+방향키), 너비·높이 같게(W/H), 표 나누기(Ctrl+N, A)·붙이기(Ctrl+N, Z), 블록 합계·평균·곱,
  정렬, 문자열을 표로·표를 문자열로
- 글자 모양 확장(언어별 글꼴, 밑줄·취소선 모양과 색, 외곽선, 그림자, 양각·음각, 강조점), 문단 모양 확장(줄 나눔 기준, 과부·고아 줄,
  다음 문단과 함께, 문단 보호, 문단 앞에서 쪽 나눔, 한 줄로 입력, 세로 정렬), 탭 설정(채움 모양), 눈금자(여백·들여쓰기·탭 끌기)
- 그리기 3차: 호(호·부채꼴·활)·다각형·곡선·연결선·글맵시 도구, 개체 선택(끌어서 여러 개)·묶기/풀기(G/U), 도형 그림자
- OLE 개체·차트: 미리 보기 그림(BMP, WMF/EMF) 표시, 옮기기·크기 바꾸기, 차트(세로·가로 막대, 꺾은선, 영역, 원, 도넛) 그리기와
  차트 데이터 대화상자, 새 차트 넣기
- 변경 추적: 변경 내용 기록(Ctrl+Shift+E), 작성자마다 색, 보기(최종본 및 변경 내용·최종본·원본), 적용·취소(한 곳·선택·모두)
- 문서: 차례 만들기·새로 고침(개요 수준, 표·그림 차례), 개요 보기 창(쪽 목록 포함), 찾아가기(Alt+G), 문서 정보(제목·지은이 등과 통계),
  쪽 맞춤·폭 맞춤·두 쪽·여러 쪽, Ctrl+휠 확대, 쪽 윤곽, 전체 화면 읽기, 자동 저장과 복구, 최근 문서
- 하이퍼링크(Ctrl+K, H; 웹·메일·책갈피, ⌘/Ctrl+클릭으로 따라가기), 책갈피(Ctrl+K, B), 누름틀 만들기·고치기(Ctrl+K, E),
  숨은 설명(Ctrl+K, D), 문자표(Ctrl+F10), 날짜/시간 넣기, 조판 부호 보기
- 누름틀: 안 건드린 누름틀에 들어가면 안내문 전체가 선택되어 입력한 글자로 바뀌고, 저장할 때 채운 누름틀로 표시합니다(되돌리기 가능)
- 글머리표·문단 번호(4단계): 도구 모음의 글머리표·문단 번호 단추와 모양 목록, 수준 올리기·내리기(Ctrl+NumPad +/−).
  새 글머리표·번호 정의는 저장할 때 문서에 추가합니다
- 글자 모양(Alt+L)·문단 모양(Alt+T) 대화상자: 글꼴·크기·장평·자간·색, 여백·들여쓰기·내어쓰기·문단 위아래 간격·줄 간격
- 찾기(Ctrl+F)·바꾸기(Ctrl+H, 모두 바꾸기 포함), 인쇄(Ctrl+P, 화면과 같은 쪽 나눔)
- 메뉴 막대(파일·편집·보기·입력·서식·쪽·보안·검토·도구·표)와 탭 리본(기본·입력·서식·쪽·검토·보기, 표 안이나 개체를 고르면 나타나는
  표·그리기 탭), 서식 줄, 상태 표시줄의 쪽 이동·확대 비율. 메뉴·리본·오른쪽 단추 메뉴가 한 명령 목록을 함께 씁니다
- 큰 문서: 고친 문단부터만 다시 배치하고 앞뒤가 같아지면 나머지 쪽은 그대로 씁니다. 보이는 쪽만 그립니다.
  저장은 고친 구역만 다시 쓰고, 큰 표(HWP 5.0 적용 21초 → 0.45초)·내보내기·XML 쓰기를 빠르게 했습니다. 5만 자 한 문단과 여러 쪽에 걸친 큰 표는 아직 느립니다
  (1000쪽 문서에서 글자 입력 약 9 ms, HWP 저장 약 1.7초)
- 줄·쪽 나눔(5단계): 고치지 않은 문단은 파일에 한글이 저장해 둔 줄 나눔과 세로 위치를 그대로 따르므로 한글과 같은 자리에서
  줄과 쪽이 나뉩니다. 고친 문단부터는 이 컴퓨터의 글꼴로 다시 계산합니다. 다단(여러 단, 구분선 포함)도 표시합니다
- 메모(Ctrl+N, D): 오른쪽 여백의 풍선 카드에서 내용·작성자·날짜를 고치고, 이전/다음 메모로 옮겨 다니고, 보이기/숨기기
- 덧말 넣기(Ctrl+N, T)와 글자 겹치기(틀 9가지): 표시하고 넣고 고칩니다. 상용구 등록(Alt+I)·넣기(Ctrl+F3, 이 브라우저에만 저장)
- 바탕쪽(쪽 → 바탕쪽): 양쪽·홀수·짝수·마지막 쪽·임의 쪽 바탕쪽 표시와 편집 모드(글·표·그림·도형), 각주/미주 모양 대화상자(번호 모양,
  장식 문자, 구역·쪽마다 새 번호, 구분선, 간격, 미주 위치), 구역의 시작 쪽 번호
- 문단 번호·개요 번호·글머리표 모양 대화상자: 수준마다 번호 형식·서식·정렬·간격·글자 모양, 그림 글머리표, 확인용 글머리표(눌러서 체크),
  개요 수준 적용(Ctrl+3~9)과 수준 이동. 이미 있는 모양을 고치면 그 모양을 쓰는 문단이 모두 따라갑니다
- 양식 개체(입력 → 양식 개체): 체크 상자·라디오 단추·명령 단추·입력 상자·콤보 상자·목록 상자·스크롤 막대를 그리고, 눌러서 체크하거나
  값을 고르고, 속성 대화상자로 고치고, 새로 넣습니다. 두 형식 사이 변환도 됩니다
- 배포용 문서(.hwp)는 읽기 전용으로 엽니다(복사·인쇄 제한이 있으면 복사·인쇄·저장·변환도 막음). HWP 3.0 문서는 HWPX로 바꿔
  저장하지 않은 새 문서로 엽니다
- 하이퍼링크 안에서 Enter를 치면 링크를 두 문단으로 나눠 이어 갑니다(누름틀은 여러 문단 누름틀이 됨). 저장이 거절되면
  편집기가 들고 있는 문서 상태도 저장 전으로 돌아가서 그대로 고쳐 다시 저장할 수 있습니다
- 필드: 상호 참조(책갈피·캡션 번호·각주·개요 제목의 쪽/번호/내용/위·아래, ⌘/Ctrl+클릭으로 이동), 필드 입력(날짜·문서 날짜·파일 이름/경로·
  문서 요약·사용자 정보, F9로 새로 고침), 표 계산식(`=SUM(ABOVE)`, `=B2*C2` 등, 참조한 칸이 바뀌면 다시 계산), 찾아보기 표시와 찾아보기 만들기
- 메일 머지(도구 > 메일 머지): `{{이름}}` 필드를 달고, CSV/TSV(UTF-8·CP949)나 다른 문서의 표를 자료로 골라, 미리 보기로 넘겨 보고,
  한 문서(레코드마다 쪽·구역 나누기)나 레코드마다 파일 하나로 만듭니다. 교정 부호는 읽어서 표시하고 그대로 보존합니다
- 문서 끼워 넣기(입력 > 문서 끼워 넣기): 다른 HWPX·HWP·HWP 3.0 문서를 캐럿 자리에 넣습니다(글자·문단 모양·스타일·쪽 모양 유지 선택,
  넣지 못한 것은 목록으로 알림). 배포용 문서로 저장(보안 > 배포용 문서로 저장): 암호, 인쇄·복사 제한을 골라 새 .hwp로 저장
- 편집 도구: 모양 복사(Alt+C), 문단 첫 글자 장식, 글자 바꾸기(대·소문자, 전각·반각), 골라 붙이기(Ctrl+Alt+V, 웹 페이지 서식·표 붙이기),
  조판 부호 지우기, 빠른 교정(입력할 때 (c)→© 같은 자동 고침)
- 없는 글꼴: HY·휴먼·한양 같은 글꼴이 없으면 굵기와 폭이 비슷한 글꼴로 대신 그리고, 한글이 저장한 줄이 대신 그린 글꼴로 넘치면 글자 폭만
  줄여 맞춥니다. `tests/preview_compare.py`로 파일 속 미리 보기 그림과 화면을 숫자로 비교할 수 있습니다
- 한컴 글꼴: 한글이 새 문서에 쓰는 함초롬바탕·함초롬돋움과 한컴돋움은, 이 컴퓨터에 한글 뷰어나 한컴오피스가 있으면 그 프로그램의 글꼴 파일로
  그리고 잽니다(편집기 서버가 파일을 복사하지 않고 읽어 브라우저에 넘김). 다른 폴더의 글꼴은 `OPENDOCS_HWP_FONT_DIRS`(경로 구분자로 여러 개),
  끄려면 `OPENDOCS_HWP_LOCAL_FONTS=0`. 저장소에는 글꼴 파일을 넣지 않으며, 없으면 위의 대체 글꼴과 글자 폭 표를 씁니다
- 그림: 밝기·대비, 효과(회색조·흑백·워터마크), 투명도, 그림 효과(그림자·네온·반사·부드러운 가장자리). 쪽 배경 그림(채우기 방식·효과)과
  쪽 > 워터마크
- 문서 비교(검토 > 문서 비교): 다른 판과의 차이를 변경 추적으로 보여 주는 새 문서(모두 적용하면 새 판, 모두 취소하면 옛 판), 서식 변경 목록.
  스타일 가져오기·내보내기(다른 문서의 스타일을 골라 가져오거나 내보내기)
- 원고지(쪽 > 원고지: 200·400·1000자, 선 색), 편집 용지의 줄 격자·글자 격자. 인쇄 대화상자: 범위(현재 쪽, `1-3,5`, 선택한 쪽), 매수·한 부씩,
  모아 찍기(2·4·8쪽), 역순, 워터마크·메모 인쇄, 머리말·꼬리말 숨기기
- 표 마당(직접 만든 표 모양 12가지, 제목 줄·첫 칸·줄무늬 등 적용할 곳 고르기), 표 자동 채우기(1 2 3, 월 화 수, 1월, 1분기, 갑을병,
  ①②③, 날짜, 내 목록), 표 뒤집기(좌우·상하)·행/열 바꾸기, 자릿점 넣기·빼기·소수점 맞춤, 표로 차트 만들기(막대·꺾은선·원)
- 보안 > 개인 정보 보호(주민등록번호·전화·전자우편·카드·계좌·여권·운전면허·IP·생년월일 찾기, `*`로 가리기, 보안 문서 표시),
  문서 이력(판 저장·보기·새 문서로 열기·현재와 비교·지우기)
- 파일 > 새 문서 > 문서마당(직접 만든 서식 13가지: 공문, 보고서, 회의록, 이력서, 견적서 등, 빈칸은 누름틀; 내 문서마당에 저장),
  파일 > 미리 보기(Ctrl+Alt+P), 쪽 > 워터마크의 글자 워터마크
- 도구 > 환경 설정(새 문서 글꼴, 자동 저장, 백업 사본, 최근 문서 수, 길이 단위, 글꼴 대체), 단축키 바꾸기(충돌 확인, 내보내기·가져오기),
  보기 > 문단 부호·투명 선·격자(격자에 맞춤)
- 찾기·바꾸기: 대소문자·온전한 낱말·띄어쓰기 무시·초성(ㄱㄴ)·여러 낱말·와일드카드·정규식(`$1`), 서식으로 찾기·서식 바꾸기, 조판 부호 찾기(표·그림·각주·필드 등 24가지),
  모두 찾기 목록. 도구 > 문단 정렬(가나다순, 칸 기준), 블록 계산(합계·평균·개수)
- 입력 > 그리기마당(직접 만든 도형·순서도·블록 화살표·수학 기호·클립아트 132가지, 내 그리기마당), 도구 > 라벨 문서 만들기(크기로 고르는
  배치 14가지·사용자 정의, 같은 내용 반복 또는 메일 머지 자료), 쪽 > 현재 쪽 복제·지우기
- 다른 형식으로 저장(사본 내보내기): TXT(UTF-8·UTF-16·CP949), HTML, Markdown, Word(.docx), OpenDocument(.odt).
  열기에서 .txt·.html·.md·.docx·.odt를 고르면 HWPX로 바꾼 새 문서로 엽니다
- 수식 2차: 한글 수식 문서의 명령 전체(행렬·경우·괄호 크기·악센트·위아래 묶음 등), 기호 모음(8개 탭)·틀 넣기·짝 안 맞는 괄호 표시·최근 수식
- 입력 > 동영상: 내장 동영상(mp4·webm·mov·avi·wmv)과 웹 동영상 주소, 포스터 그림. 편집기에서 재생(웹 동영상은 주소만 보여 줌)
- 차트 2차: 100% 누적, 분산형, 방사형, 거품형, 주식형, 막대+꺾은선 혼합(보조 축). 차트 모양 대화상자(영역·제목·범례·축·계열·데이터 레이블·색 구성표),
  데이터 표에 표·클립보드 붙여넣기, 행/열 바꾸기. 고친 설정만 차트 XML에 고쳐 써서 모르는 요소는 그대로 둠
- 도구 > 매크로: 입력·이동·명령(글자/문단 모양 대화상자 값 포함) 기록, 칸 10개(Ctrl+Alt+숫자로 실행), 되풀이 실행(한 번에 되돌리기),
  단계 편집, JSON 내보내기·가져오기(허용된 명령만). 이 브라우저 안에만 저장
- 문서 탭: 문서마다 되돌리기·선택·화면 위치·확대·찾기·자동 저장을 따로 둠, 닫을 때 저장 물음, 새로 고침하면 탭 되살림, 창 메뉴(문서 목록·다음/이전·닫기),
  Ctrl+Tab(또는 Alt+PageDown/PageUp)으로 옮김. 보기 > 창 나누기(가로·세로): 한 문서를 두 칸에서 따로 스크롤·확대

</details>

macOS에서는 Ctrl 대신 ⌘를 누릅니다.

저장할 때는 고친 문단만 다시 쓰고 나머지는 원본 바이트 그대로 둡니다. 결과를 검증해 오류가 있으면 저장하지 않고,
임시 파일에 쓴 뒤 바꿔치기하므로 저장 도중 문제가 생겨도 원본이 깨지지 않습니다.

아직 안 되는 것: 암호·DRM 문서, 한글↔한자 바꾸기(사전 필요), 맞춤법 검사, 양식 개체의 매크로 실행, 배포용 문서 풀기.
메일 머지 필드·상호 참조·계산식의 저장 모양, 문단 첫 글자 장식(HWP 5.0은 글상자로 만듦), 원고지 칸(바탕쪽의 선으로 그림),
HWP 5.0 그림 투명도의 자리, 글자 워터마크(바탕쪽의 글상자로 만듦), 개인 정보 보안 문서 표시(가린 원문은 남기지 않음)는
한글이 쓴 표본이 없어 [추정]입니다. 문서 이력은 한글의 이력 형식(압축·암호 방식 비공개)이 아니라 이 편집기의 판 저장 칸에 쓰므로
한글의 문서 이력 창에는 나오지 않습니다.
한글 뷰어에서 바탕쪽·양식 개체·파일 이름 필드와 메모(HWP 5.0·HWPX 모두 글·작성자·날짜)는 확인했습니다. HWP 5.0 메모는 한글이 저장한
양식에서 본 모양으로 씁니다. 파일 이름·경로 말고 다른 필드는 아직 확인하지 않았습니다.
수식의 글자 간격, 배분·평행 다단과 과부·고아 줄 규칙은 한글과 조금 다를 수 있습니다.
고친 문단과 프로그램이 만든 문서의 줄·쪽 나눔은 이 컴퓨터에 있는 글꼴로 계산하므로 한글과 조금 다를 수 있습니다
(파일에는 영향 없음: 한글이 열 때 다시 배치합니다). 없는 글꼴은 비슷한 글꼴로 대신 보여 줍니다.

## 맥 앱 (`macos/`)

같은 편집기를 브라우저 대신 맥 창에서 씁니다(WebKit). 만들어서 `~/Applications`에 넣으려면:

```sh
macos/build.sh --install     # --install 없이는 dist/OpenDocs HWP.app만 만듦
```

Xcode나 Command Line Tools의 `swiftc`가 있어야 하고(macOS 12 이상, Apple 실리콘·인텔 겸용으로 만듦), 앱 안에는 이 패키지의
파이썬 코드가 들어가지만 파이썬 실행기는 들어가지 않습니다. 컴퓨터에 Python 3.10 이상이 있어야 하며(Homebrew,
python.org, `/usr/bin/python3` 순으로 찾음), 다른 것을 쓰려면 `defaults write local.opendocs-hwp.editor PythonPath /경로/python3`.

- Finder에서 .hwp·.hwpx를 앱으로 끌어 놓거나 "다음으로 열기"로 열면 탭으로 열립니다. 늘 이 앱으로 열려면 파일의
  정보 가져오기 > 다음으로 열기에서 고르고 "모두 변경". 맥 메뉴의 파일 > 최근 문서, 창 제목의 문서 이름·아이콘,
  저장하지 않은 표시(닫기 단추의 점)
- 인쇄는 맥 인쇄 창(프린터, 용지, 미리 보기, PDF로 저장)으로. 쪽 범위·모아 찍기 같은 편집기의 인쇄 옵션은 그대로
- 끝낼 때 저장하지 않은 문서가 있으면 물어봄. 편집기 서버는 앱과 함께 끝남(앱이 갑자기 꺼져도)
- 서버 기록: 도움말 > 편집기 서버 기록 보기(`~/Library/Logs/OpenDocs HWP/server.log`)

서명은 이 컴퓨터용(ad-hoc)이라 내려받은 앱을 다른 맥에서 열면 Gatekeeper가 막습니다. 그 맥에서 직접 만들어 쓰세요.

## 사용법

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

### 표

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

### 그림

```python
doc.add_picture("logo.png", align="center")             # 96 DPI 기준 크기, 본문 폭보다 크면 축소
doc.add_picture(png_bytes, width=units.mm(60))           # 한쪽만 주면 비율 유지
p = doc.add_paragraph("글자처럼 들어간 그림: ")
p.add_picture("icon.png", height=units.pt(10))
```

PNG, JPEG, GIF, BMP를 지원합니다. 같은 이미지를 여러 번 넣어도 파일 안에는 한 번만 저장됩니다.

### 머리말·꼬리말·쪽 번호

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

### 각주·미주

```python
p = doc.add_paragraph("각주가 달린 문장입니다")
p.add_footnote("각주 내용")       # 번호는 저장할 때 문서 순서대로 매겨짐
p.add_run(". 이어지는 문장")
p.add_endnote("미주 내용")
```

### 글머리표·번호 목록

```python
doc.add_bullet("항목")
doc.add_bullet("하위 항목", level=1)     # 수준마다 20pt 들여쓰기
doc.add_bullet("네모 글머리표", char="■")
doc.add_numbered("첫째")                 # 1.
doc.add_numbered("둘째")                 # 2.
doc.add_numbered("하위", level=1)        # 가.
doc.add_numbered("새 목록", restart=True)  # 다시 1.
```

전체 예제는 [examples/features.py](examples/features.py)에 있습니다.

### HWP 5.0(.hwp)으로 저장

위 API로 만든 문서는 이름만 `.hwp`로 주면 HWP 5.0 파일로 저장됩니다.

```python
doc.save("out.hwp")                     # 확장자로 형식 결정 (.hwp → HWP 5.0, 그 밖 → HWPX)
doc.save(stream, format="hwp")          # 파일 객체에 쓸 때는 format 지정
data = doc.to_hwp_bytes()
```

```sh
.venv/bin/opendocs-hwp convert 문서.hwpx 문서.hwp
```

- HWPX를 먼저 만든 뒤 요소마다 HWP 5.0 레코드로 옮깁니다(OWPML이 HWP 5.0 레코드의 XML 표현이라 1:1로 대응).
  출력 버전은 현재 한글이 쓰는 5.1.0.1이고, 스트림은 압축합니다.
- 위 기능(글자·문단 모양, 스타일, 탭·줄바꿈, 구역·단, 표, 그림, 머리말·꼬리말·쪽 번호, 각주·미주, 글머리표·번호·개요)을
  모두 옮기며, 그림 효과(그림자·네온·부드러운 가장자리·반사)도 옮깁니다.
- 누름틀·하이퍼링크 등 필드, 책갈피, 숨은 설명, 새 번호·감추기, 덧말·글자 겹침, 도형(선·사각형·타원·호·다각형·곡선·묶음)·글상자,
  수식, 캡션, 연결선, 글맵시, 도형 그림자, OLE 개체·차트, 변경 추적(`track_changes="keep"|"final"|"original"`)도 옮깁니다.
  옮기지 못하는 요소를 만나면 버리지 않고 `HwpError`로 알립니다. 한글이 저장한 HWPX 시험 파일(hwpxlib) 17개가 모두 변환됩니다.
  연결선·글맵시·그림자·차트·변경 추적의 HWP 5.0 배치는 일부 [추정]이라 한글 뷰어 확인이 남았습니다.
- 줄 배치 정보는 문단마다 한 줄짜리 값만 넣습니다. 한글은 문서를 열 때 다시 배치합니다.

### HWP 5.0(.hwp)을 HWPX로 바꾸기

```python
from opendocs_hwp import HwpFile

data = HwpFile.open("양식.hwp").to_hwpx()   # HWPX 바이트
```

```sh
.venv/bin/opendocs-hwp convert 문서.hwp 문서.hwpx
```

- DocInfo(글꼴·테두리/배경·글자·문단 모양·탭·번호·글머리표·스타일)는 `header.xml`로, 본문 레코드는 구역 XML로 옮깁니다.
  표, 그림, 도형·글상자, 수식, 캡션, 머리말·꼬리말, 각주·미주, 필드·책갈피, 바탕쪽, OLE·차트(OLE 개체로)를 옮깁니다.
- hwplib 시험 파일 42개(복사 제한이 있는 배포용 문서 1개 제외)를 바꾼 뒤 편집기 모델로 원본과 비교합니다(`tests/test_hwp5_to_hwpx.py`).
  옮기지 못하는 것(연결된 외부 그림, 종류를 모르는 도형 그림자)은 `HwpError`로 알리고, 그림 채우기의 외부 그림은 경고와 함께 뺍니다.
  자세한 대응은 [docs/hwp5-to-hwpx.md](docs/hwp5-to-hwpx.md).

### 다른 형식으로 내보내기·가져오기 (DOCX, ODT, TXT, HTML, Markdown)

```sh
.venv/bin/opendocs-hwp convert 문서.hwpx 문서.docx        # .odt, .txt, .html, .md도 같음 (입력은 .hwpx·.hwp·HWP 3.0)
.venv/bin/opendocs-hwp convert 문서.hwp 문서.txt --option encoding=cp949 --option newline=crlf
.venv/bin/opendocs-hwp convert 보고서.docx 보고서.hwpx    # .odt, .txt, .html, .md를 한글 문서(.hwpx·.hwp)로
```

- 내보내기는 사본을 씁니다. 표·그림·각주·글머리표·머리말 같은 서식은 그 형식이 담을 수 있는 만큼 옮기고, DOCX·ODT에서 뺀 것(도형, OLE, 차트 등)은 경고로 알립니다.
  TXT·HTML·Markdown의 `--option`: `encoding`(utf-8, utf-8-bom, utf-16, cp949), `newline`(lf, crlf), `headers`(true면 머리말·꼬리말 포함),
  `numbers`(개요 번호), HTML·Markdown의 그림 방식 등은 잘못된 키를 주면 오류 메시지에 나옵니다. 명령줄에서는 그림을 파일 안에 담습니다.
- 가져오기는 HTML·Markdown의 그림을 `data:` 주소나 그 파일이 있는 폴더 안의 파일에서만 읽고, 네트워크에서는 받지 않습니다.

### HWP 3.0(한글 3.x/97) 문서 바꾸기

```sh
.venv/bin/opendocs-hwp convert 옛문서.hwp 새문서.hwpx   # 또는 새문서.hwp(HWP 5.0)
```

- 파일 앞부분의 서명으로 3.0 문서를 알아봅니다. 글자·문단 모양, 쪽 설정, 표, 내장 그림, 머리말·꼬리말, 각주·미주, 쪽 번호를 옮기고
  옮기지 못한 것은 경고로 알립니다. 라이브러리는 `opendocs_hwp.hwp3.convert_ex(...)`.
- 실제 한글 3.0 파일로는 시험하지 못했습니다(스펙대로 만든 시험 파일만). 자세한 내용은 [docs/hwp3-notes.md](docs/hwp3-notes.md).

### 기존 HWPX 문서 읽기·수정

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
.venv/bin/opendocs-hwp text --fields 양식.hwpx
.venv/bin/opendocs-hwp fill 양식.hwpx 결과.hwpx 날짜=2026-12-02 이름=홍길동 --replace "0000년=2026년"
```

### 기존 HWP 5.0(.hwp) 문서 읽기·수정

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
  복사·인쇄 제한이 있는 문서는 저장·변환을 거절합니다. 자세한 정책은 [docs/hwp5-notes.md](docs/hwp5-notes.md)의 "배포용 문서".
- 배포용 문서로 저장: `HwpFile.save_distribution("배포.hwp", password=..., no_print=True, no_copy=True)` 또는
  `opendocs-hwp convert 문서.hwp 배포.hwp --distribution [--password 암호] [--no-print] [--no-copy]`.
  암호를 담는 방식과 인쇄 제한 비트는 [추정]입니다.

명령줄의 `text`, `fill`, `validate`는 `.hwp`도 받습니다(형식은 파일 내용으로 판별).

### 검증

```sh
.venv/bin/python -m opendocs_hwp validate out.hwpx 결과.hwp
```

HWPX는 ZIP 구성(mimetype 위치·무압축), manifest/spine, `itemCnt`·`fontCnt`, id 중복, 모든 `...IDRef`
참조를 검사합니다. HWP 5.0은 복합 파일·FileHeader·압축·레코드 레벨, DocInfo의 `ID_MAPPINGS` 개수,
문단마다 글자 수·글자 모양·줄 배치·컨트롤 수, 문단 목록의 마지막 문단 표시와 개수를 검사합니다.
한글이 저장한 파일(HWPX 한글 2018~2024 저장본, HWP 5.0 hwplib 시험 파일 42개)은 오류 없이 통과합니다.
다만 이 검사를 통과해도 한글이 거부할 수 있으므로 **최종 확인은 한글(뷰어)로 열어 보는 것**입니다.

## 현재 상태

확인 환경: Hancom Office HWP Viewer(macOS). 한글 편집기(Windows 2020/2022/2024)에서의 확인은 아직입니다.

<details>
<summary><b>기능별 확인 상태 (표)</b></summary>

| 항목 | 상태 |
|---|---|
| 텍스트 문단, 글자 모양(굵게·기울임·밑줄·취소선·크기·색·글꼴·위/아래 첨자) | 한글 뷰어(macOS)에서 표시 확인 |
| 문단 정렬, 줄 간격, 들여쓰기·여백, 문단 위 간격 | 한글 뷰어에서 표시 확인 |
| 탭, 줄바꿈, 쪽 나누기, 여러 구역, 가로 용지 | 한글 뷰어에서 표시 확인 |
| 한글 기본 스타일 23종(바탕글·본문·개요 1~10 등) | 생성됨, `개요 1` 자동 번호 확인 |
| 표: 셀 병합, 셀 배경, 세로 정렬, 제목 행 반복, 쪽을 넘는 긴 표 | 한글 뷰어에서 표시 확인 |
| 그림: 문단 그림, 글자처럼 취급한 그림(PNG/JPEG/GIF/BMP) | 한글 뷰어에서 표시 확인 |
| 머리말/꼬리말, 꼬리말 안 쪽 번호, 쪽 번호 매기기 | 한글 뷰어에서 표시 확인 |
| 각주, 미주 | 한글 뷰어에서 표시 확인 |
| 글머리표, 번호 목록(수준, 다시 시작) | 한글 뷰어에서 표시 확인 |
| 기존 HWPX 읽기: 텍스트, 문단, 표(병합 포함), 누름틀 | 한글 2018·2022(Linux)·2024 저장본으로 확인 |
| 기존 HWPX 수정: 바꾸기, 누름틀 채우기, 셀 글자·배경, 행 추가, 문단·표·그림 추가 | 한글 뷰어에서 표시 확인 |
| 기존 HWP 5.0 읽기: 텍스트, 표(병합 포함), 누름틀(여러 문단 포함), 스타일 | hwplib 시험 파일 42개(5.0.2.2~5.1.0.1)로 확인 |
| 기존 HWP 5.0 수정: 바꾸기, 누름틀 채우기, 셀 글자(문단 추가·삭제), 문단 추가·삭제, 머리말 글자 | 한글 뷰어에서 표시 확인 |
| HWP 5.0 새 문서: 글자·문단 모양, 스타일, 탭·줄바꿈, 쪽 나누기 | 한글 뷰어에서 표시 확인 |
| HWP 5.0 새 문서: 표(병합, 배경, 세로 정렬, 제목 행 반복, 쪽 넘김) | 한글 뷰어에서 표시 확인 |
| HWP 5.0 새 문서: 그림(문단·글자처럼 취급·셀 안), 그림 효과 | 한글 뷰어에서 표시 확인 |
| HWP 5.0 새 문서: 머리말/꼬리말(양쪽·홀수·짝수), 쪽 번호, 각주, 미주 | 한글 뷰어에서 표시 확인 |
| HWP 5.0 새 문서: 글머리표, 번호 목록, 개요 번호 | 한글 뷰어에서 표시 확인 |
| HWP 5.0 새 문서: 글상자·도형, 수식, 캡션 | 한글 뷰어에서 표시 확인(글 있는 도형은 개체 요소 비트 24, 캡션은 개체 속성 비트 29, 수식 글꼴 HYhwpEQ·HancomEQN) |
| HWP 5.0 새 문서: 누름틀·필드·책갈피 | 구현. 파일 이름·경로 필드는 한글 뷰어에서 표시 확인(`$F` 이름, `$P` 폴더, `$P$F` 전체 경로), 나머지 필드는 확인 전 |
| HWP 5.0 → HWPX 변환 | hwplib 시험 파일 42개를 편집기 모델로 원본과 비교, 변환본을 한글 뷰어에서 표시 확인(첫 쪽, 글은 원본과 같음; 숨은 설명 표본은 원본처럼 보안 확인 창이 뜸) |
| 브라우저 편집기: 표시, 글자 입력(한글 조합), 지우기, 문단 나누기, 되돌리기, 선택, 클립보드, 셀·머리말·주석·글상자·캡션 편집 | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 서식 도구 모음(글자·문단 모양, 스타일), 새 모양 추가 저장 | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 글머리표·문단 번호, 글자·문단 모양 대화상자, 찾기·바꾸기, 인쇄 | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 저장된 줄·쪽 나눔 따르기, 다단 표시 | 표본 60개의 저장된 줄 나눔과 비교, 한글 뷰어 화면과 줄 나눔·세로 위치 비교 |
| 브라우저 편집기: 표 만들기, 줄·칸 추가·삭제, 셀 합치기·나누기, 셀 배경·테두리 | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 누름틀 입력(안내문 바꾸기, 채움 표시) | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 그림 넣기·크기 바꾸기·지우기(셀 안 포함, HWPX → .hwp 변환 포함) | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 머리말/꼬리말·쪽 번호·각주·미주 넣기 | Chrome에서 확인, 저장본을 한글 뷰어에서 표시 확인(HWPX·HWP·HWPX → .hwp, 한글 저장본 수정) |
| 브라우저 편집기: 개체 옮기기·속성, 도형 넣기, 어울림, 편집 용지·구역·새 번호·감추기, 오른쪽 단추 메뉴 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP): 어울림 네 가지·회전·글 앞/뒤, 가로 용지·여백·새 쪽 번호·머리말 감추기 |
| 브라우저 편집기: 그림 자르기·회전·뒤집기, 캡션, 개체 순서, 셀·머리말 안 개체 | Chrome에서 확인, 캡션은 그림·도형·표 × 네 방향 HWP 저장본을 한글 뷰어에서 표시 확인 |
| 브라우저 편집기: 수식 표시·넣기·고치기 | Chrome에서 확인, 저장본 수식이 한글 뷰어에 표시됨(글꼴 HYhwpEQ·HancomEQN, 기본 HYhwpEQ) |
| 브라우저 편집기: 스타일, 문단·글자·쪽 테두리/배경 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 다단 설정(같지 않은 너비·배분·평행), 단 나누기 | Chrome에서 확인, HWP 5.0 단 정의(같지 않은 너비 포함) 한글 뷰어에서 표시 확인 |
| 브라우저 편집기: 하이퍼링크·책갈피·누름틀 만들기·숨은 설명·문자표·날짜 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP)(숨은 설명은 한글이 알아보고 보안 확인 창을 띄움) |
| 브라우저 편집기: 표/셀 속성, 크기 끌기, 표 나누기·붙이기, 계산·정렬, 문자열↔표 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 글자·문단 모양 확장, 탭 설정, 눈금자 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP): 외곽선·그림자·장평·자간·상대 크기·글자 위치·밑줄·취소선·강조점, 들여쓰기·줄 간격 세 가지·탭 네 가지와 채움선(양각·음각은 화면에서 구별 못 함) |
| 브라우저 편집기: 호·다각형·곡선·연결선·글맵시, 묶기/풀기, 그림자 | Chrome에서 확인, 글맵시 6가지 모양을 HWPX·HWP 모두 한글 뷰어에서 표시 확인(이름은 OWPML 55가지) |
| 브라우저 편집기: OLE 개체·차트 표시와 편집 | Chrome에서 확인, 한글 뷰어 확인 전 |
| 브라우저 편집기: 변경 추적 | Chrome에서 확인. HWP 5.0 파일 머리의 변경 추적 비트(14)는 한글 뷰어가 거부해 쓰지 않음(변경 기록 레코드는 [추정]) |
| 브라우저 편집기: 차례, 개요 보기, 찾아가기, 문서 정보, 보기 방식, 자동 저장 | Chrome에서 확인, 차례(채움선·쪽 번호·고친 뒤 새로 고침)는 한글 뷰어에서 표시 확인(HWPX·HWP). 나머지는 파일에 남지 않거나 쪽에 그려지지 않음 |
| 브라우저 편집기: 메뉴 막대·탭 리본·상태 표시줄 | Chrome에서 확인 |
| 브라우저 편집기: 큰 문서(1000쪽) 증분 조판·쪽 그리기 | 처음부터 한 조판과 같은지 무작위 편집으로 비교 |
| 브라우저 편집기: 메모, 덧말 넣기, 글자 겹치기, 상용구 | Chrome에서 확인. 메모는 HWP 5.0·HWPX 모두 한글 뷰어에서 글·작성자·날짜 표시 확인(HWP 5.0은 한글이 저장한 양식의 `%unk`·MEMO_LIST 모양, HWPX는 공개 설명의 7개 매개변수 모양). HWP↔HWPX 변환에서도 메모를 옮김 |
| 브라우저 편집기: 바탕쪽 편집, 각주/미주 모양, 구역 시작 쪽 번호 | Chrome에서 확인, HWP 5.0 바탕쪽(양쪽·짝수·홀수, 구역 속성 비트 29~31) 한글 뷰어에서 표시 확인 |
| 브라우저 편집기: 문단 번호·개요 번호·글머리표 모양 대화상자, 그림·확인용 글머리표 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 양식 개체(체크 상자 등 7종) 읽기·그리기·고치기·변환 | 한글이 저장한 신청서 양식에서 체크 상자 위치·상태가 미리 보기 그림과 같음. HWP 저장본의 체크 상자·라디오·명령 단추·입력·콤보·목록 상자를 한글 뷰어에서 표시 확인. 스크롤 막대는 HWP 5.0에서 뷰어가 거부해 저장하지 않음 |
| 배포용 문서 읽기(제한 문서는 읽기 전용), HWP 3.0 → HWPX/HWP 변환 | 한글이 저장한 배포용 문서 1개, 3.0은 스펙대로 만든 시험 파일 |
| 무작위 견고성 시험(망가진 모델·파일, 무작위 편집) | 500 응답·멈춤·저장 후 다시 열기 실패 없음, 거절된 저장 뒤 상태 복원 |
| 무작위 시험 3차(10~12차 기능: 표 마당·수식 2차·차트 2차·내보내기·가져오기 등) | 버그 7개 고침(수식 속 CR, 긴 파일 이름, Markdown·병합 셀 이차 시간 등), 불안정한 e2e 원인 3개 고침 |
| 브라우저 편집기: 상호 참조, 필드 입력, 표 계산식, 찾아보기 | Chrome에서 확인, 한글 뷰어 확인 전(명령 문자열은 대부분 [추정]) |
| 브라우저 편집기: 메일 머지(필드, 자료, 미리 보기, 문서·파일로 만들기), 교정 부호 보존 | Chrome에서 확인, 메일 머지 필드(필드로 표시)·만든 문서·교정 부호를 지킨 한글 표본을 한글 뷰어에서 표시 확인(HWPX·HWP) |
| 브라우저 편집기: 문서 끼워 넣기, 배포용 문서로 저장 | 표본마다 다른 표본에 끼워 넣어 검증·다시 열기. 한글 뷰어: 배포용 저장본 열림(든 그림은 압축해 넣어 표시 확인), HWPX 원본·글·그림 끼워 넣기 열림, HWP 원본의 표 끼워 넣기 열림(캡션 비트 29) |
| 브라우저 편집기: 모양 복사, 문단 첫 글자 장식, 글자 바꾸기, 골라 붙이기, 조판 부호 지우기, 빠른 교정 | Chrome에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP)(첫 글자 장식은 글상자로 보임) |
| 브라우저 편집기: 그림 밝기·대비·효과·투명도, 그림 효과, 쪽 배경 그림·워터마크 | Chrome에서 확인, HWP 5.0 그림 밝기·대비(대비가 먼저) 한글 뷰어에서 표시 확인 |
| 브라우저 편집기: 문서 비교, 스타일 가져오기·내보내기 | 표본과 고친 사본을 비교해 모두 적용·취소 결과 확인, 한글 뷰어 확인 전 |
| 브라우저 편집기: 원고지, 줄·글자 격자, 인쇄 대화상자 옵션 | Chrome에서 확인, 원고지는 HWPX·HWP 모두 한글 뷰어에서 표시 확인(HWP는 바탕쪽 비트를 켜야 열림) |
| 브라우저 편집기: 표 마당, 표 자동 채우기, 표 뒤집기·행/열 바꾸기, 자릿점, 표로 차트 | 두 형식·변환·한글 표본 표에서 확인, 한글 뷰어에서 표시 확인(HWPX·HWP)(표로 만든 차트는 HWPX만 그려짐, HWP 5.0 새 차트는 아직) |
| 브라우저 편집기: 개인 정보 보호, 문서 이력 | Chrome에서 확인, 가린 글·보안 문서 표시(비트 13)·판 저장 칸이 든 파일이 한글 뷰어에서 열림(판 목록은 한글에 안 보임) |
| 브라우저 편집기: 문서마당, 미리 보기, 글자 워터마크 | 서식 13가지 두 형식 검증. 글맵시 워터마크(바둑판·가운데)는 HWPX·HWP 한글 뷰어에서 표시 확인(가운데 배치는 A5·A6 가로 쪽에서 쪽 가운데 45도) |
| 브라우저 편집기: 환경 설정, 단축키 바꾸기, 문단 부호·투명 선·격자 | Chrome에서 확인 (문서 파일은 바뀌지 않음) |
| 브라우저 편집기: 찾기 옵션·서식 찾기/바꾸기·조판 부호 찾기, 문단 정렬, 블록 계산 | Chrome에서 확인, 서식 바꾸기 저장은 한글 뷰어 확인 전 |
| 브라우저 편집기: 그리기마당, 라벨 문서, 쪽 복제·지우기 | 두 형식에서 저장·검증, 라벨 위치 0.1 mm 이내, 한글 뷰어 확인 전 |
| TXT·HTML·Markdown 내보내기·열기 | 표본 60개 내보내기, 왕복 비교, 악성 HTML 시험 |
| DOCX·ODT 내보내기·열기 | LibreOffice로 열어 그림으로 확인, LibreOffice가 만든 파일 열기, Word·한글에서는 확인 전 |
| 없는 글꼴 대체, 저장된 줄 맞춤, 셀 세로 정렬 | 파일 속 미리 보기 그림과 비교(표본 30개, 한글이 저장한 신청서 양식 2개) |
| 조판 충실도 2차: 표 바깥 여백, 가는 선, 쪽 번호 위치 | 미리 보기 그림과의 평균 유사도 0.798 → 0.827(표본 30개), 저장된 줄 높이·기준선 986줄 일치 |
| 브라우저 편집기: 수식 2차(명령 전체, 기호 모음) | 한글이 저장한 수식 크기와 비교(폭·높이 오차 2.3% 이내), 한글 뷰어 확인 전 |
| 브라우저 편집기: 차트 2차(새 종류, 차트 모양) | 두 형식·변환·제자리 고치기에서 확인, 새 종류는 한글 뷰어 확인 전 |
| 브라우저 편집기: 동영상 개체, 글상자 연결 보존 | 두 형식·변환에서 확인, 한글 뷰어에서 두 형식 모두 포스터·재생 단추 표시. HWPX 요소는 한글이 쓴 표본(hwpxlib SimpleVideo.hwpx)과 같은 이름. 연결(파일 밖) 동영상은 HWP 5.0에서 LINK BinData로 쓰고 읽으며, 한글 뷰어에서 포스터·재생 단추 표시 확인 |
| 브라우저 편집기: 매크로, 문서 탭·창 나누기 | 헤드리스 Chrome 시험(문서 파일 형식과 무관) |

</details>

## 구조

```
src/opendocs_hwp/
  units.py              HWPUNIT 변환 (1pt = 100, 1inch = 7200)
  privacy.py, history.py
                        개인 정보 찾기·가리기, 문서 이력(판) 읽기·쓰기
  export/, importers/   다른 형식으로 내보내기(text, html, markdown, docx, odt)와 그 형식 읽어 HWPX 만들기
  docir.py, office/     내보내기·가져오기의 중간 문서 모양(TXT·HTML·Markdown용, DOCX·ODT용)
  hwpx/
    xmlwriter.py        고정 접두사·결정적 출력용 XML 직렬화기
    namespaces.py       한글이 쓰는 네임스페이스와 루트 선언 순서
    header.py           header.xml (글꼴, 테두리/배경, 글자·문단 모양, 스타일, 번호)
    section.py          sectionN.xml (문단, 런, 구역 정의, 머리말/꼬리말, 쪽 번호)
    table.py            표 (hp:tbl)
    picture.py          그림 (hp:pic)과 이미지 크기 읽기
    notes.py            각주/미주
    package.py          ZIP 컨테이너와 부속 파트 (content.hpf, container.xml 등)
    document.py         새 문서 고수준 API (HwpxDocument)
    xmltree.py          기존 XML 파트를 잃는 것 없이 읽고 다시 쓰기
    archive.py          기존 HWPX 패키지 열기·저장 (건드리지 않은 항목은 그대로)
    editor.py           기존 문서 읽기·수정 API (HwpxFile)
    validate.py         구조 검증기
  hwp5/
    cfb.py              복합 파일(MS-CFB) 읽기·쓰기
    records.py          FileHeader, 압축, 레코드 헤더
    document.py         기존 문서 읽기·수정 API (HwpFile)
    writer.py           새 문서 쓰기 (HWPX 파트 → DocInfo·BodyText 레코드)
    to_hwpx*.py         HWP 5.0 → HWPX 변환 (DocInfo → header.xml, 레코드 → 구역 XML)
    validate.py         구조 검증기
    distribution.py, aes.py
                        배포용 문서 읽기·쓰기 (순수 Python AES-128)
    formobj.py          양식 개체 레코드
  app/                  브라우저 편집기 (opendocs-hwp edit)
    server.py           127.0.0.1 전용 서버: 토큰·Host 검사, 열기·저장 API, 폴더 목록
    common.py           두 형식이 함께 쓰는 JSON 문서 모델
    hwpx_model.py       HWPX ↔ 모델 (내보내기, 고친 문단만 되쓰기)
    hwp5_model.py       HWP 5.0 ↔ 모델 (레코드 트리, 고친 문단만 되쓰기)
    pictures.py, objects.py, furniture.py, sections.py, columns.py, equations.py, styles.py, marks.py
                        컨트롤 종류별 두 형식 공용 코드 (그림·도형, 머리말·쪽 번호·주석, 편집 용지·구역, 다단, 수식,
                        스타일·테두리, 하이퍼링크·책갈피·누름틀)
    memo.py, textobj.py, masterpage.py, notes.py, numbering.py, forms.py
                        메모, 덧말·글자 겹치기, 바탕쪽, 각주/미주 모양, 번호 모양, 양식 개체
    merge.py, insertfile.py, insertcheck.py
                        메일 머지, 문서 끼워 넣기(다른 문서를 넣을 모양으로 바꾸고 검증)
    picfx.py, compare.py, styleio.py
                        그림 효과·쪽 배경 그림, 문서 비교, 스타일 가져오기·내보내기
    templates.py, textwm.py
                        문서마당 서식(직접 만든 디자인)과 내 문서마당, 글자 워터마크
    labels.py, formats.py, officeio.py
                        라벨 문서, 열기·다른 형식으로 저장의 형식 목록, DOCX·ODT 연결
    static/             편집기 화면 (표준 JS 모듈, 빌드 도구 없음)
      js/model.js       문서 모델 편집 (위치, 삽입, 삭제, 직렬화)
      js/layout.js      조판: 줄 나눔, 쪽 나눔, 표·개체·주석 배치, 위치 계산
      js/render.js      쪽마다 SVG로 그리기
      js/editor.js      캐럿, 선택, 키보드·입력기, 되돌리기, 클립보드
      js/app.js         도구 모음, 파일 대화상자, 서버와 통신
      js/tables.js, pictures.js, objects*.js, furniture.js, pagesetup.js, columns.js, equation.js, eqlayout.js,
      js/styles.js, borders.js, parabox.js, marks.js, charmap.js, lists.js, dialogs.js, find.js, print.js,
      js/contextmenu.js  기능별 편집 동작과 대화상자 (eqlayout.js: 수식 스크립트 해석·조판)
      js/commands.js, cmd-defs.js, cmd-layout.js, ribbon.js, menubar.js, icons.js
                        명령 목록(이름·단축키·상태·동작)과 그 배치(메뉴·리본·서식 줄)
      js/memo.js, textobj*.js, boilerplate.js, masterpage.js, noteshape.js, numdlg.js, forms.js
                        메모·덧말·글자 겹치기·상용구, 바탕쪽, 각주/미주 모양, 번호 모양 대화상자, 양식 개체
      js/xref.js, docfields.js, formula.js, tableformula.js, indexing.js, merge.js, insertfile.js, distribution.js,
      js/editconv.js, dropcap.js, textconv.js, htmlpaste.js, autocorrect.js
                        상호 참조·필드·계산식·찾아보기, 메일 머지, 문서 끼워 넣기, 배포용 저장, 편집 도구
      js/picfx.js, picfxdlg.js, compare.js, styleio.js, manuscript.js
                        그림 효과, 문서 비교, 스타일 가져오기·내보내기, 원고지 (인쇄는 print.js)
      js/tables3.js, table-style.js, privacy*.js, history.js, templates.js, preview.js, textwm.js
                        표 마당·자동 채우기·뒤집기·표로 차트, 개인 정보 보호, 문서 이력, 문서마당, 미리 보기, 글자 워터마크
      js/prefs.js, shortcuts.js, units.js
                        환경 설정, 단축키 바꾸기, 길이 단위
      js/find.js, findlib.js, blocklib.js, blocktools.js, shapelib.js, drawlib.js, labels.js, pageops.js, fileformats.js
                        찾기·바꾸기, 문단 정렬·블록 계산, 그리기마당, 라벨 문서, 쪽 복제·지우기, 파일 형식 고르기
      js/macro.js, doctabs.js, split.js, cmd-window.js
                        매크로 기록·실행, 문서 탭, 창 나누기, 창 메뉴
  hwp3/                 HWP 3.0 읽기(reader.py), 문자 코드(charset.py), HWPX로 바꾸기(convert.py)
macos/                  맥 앱: OpenDocsHWP.swift(WebKit 창, 서버 실행, 메뉴·인쇄·파일 열기), build.sh, make_icon.swift
                        (페이지 쪽은 app/static/js/host.js)
```

설계 근거와 한글 실제 출력에서 관찰한 사실은 [docs/hwpx-writing-notes.md](docs/hwpx-writing-notes.md)와
[docs/hwp5-notes.md](docs/hwp5-notes.md), 편집기는 [docs/editor-notes.md](docs/editor-notes.md), HWP 5.0 → HWPX 변환은
[docs/hwp5-to-hwpx.md](docs/hwp5-to-hwpx.md),
조사 자료는 [reports/HWP 파일 쓰기 구현 자료.md](reports/HWP%20파일%20쓰기%20구현%20자료.md)에 있습니다.

## 테스트

```sh
.venv/bin/python -m pytest
```

<details>
<summary><b>시험 파일별 설명</b></summary>

`tests/test_crosscheck.py`는 독립 구현체(python-hwpx)로 결과물을 다시 읽어 교차 검증하고,
`tests/test_hwp5.py`는 복합 파일 출력을 olefile로 다시 읽어 봅니다(`crosscheck` 의존성).
`tests/test_hwp5_writer.py`는 새 HWP 5.0 문서의 레코드 배치(한글 뷰어로 확인한 값)와 검증·다시 읽기를 시험합니다.
`tests/test_editor_server.py`는 편집기 서버(토큰·Host 검사, 열기·저장·변환, 폴더 목록)를,
`tests/test_editor_tables.py`·`test_editor_tables_e2e.py`는 새 컨트롤 저장 규약과 표 편집을,
`tests/test_editor_pictures*.py`는 그림 올리기·넣기·크기 바꾸기를, `tests/test_editor_furniture*.py`는 머리말·쪽 번호·주석 넣기를,
`tests/test_editor_fields.py`는 누름틀 입력을,
`tests/test_editor_objects*.py`·`test_editor_objects2*.py`는 개체 옮기기·속성·도형·자르기·회전·캡션·순서를,
`tests/test_editor_pagesetup*.py`·`test_editor_columns*.py`는 편집 용지·구역·오른쪽 단추 메뉴·다단을,
`tests/test_editor_equations*.py`는 수식 해석·넣기·고치기를, `tests/test_editor_styles*.py`는 스타일과 테두리/배경을,
`tests/test_editor_marks*.py`는 하이퍼링크·책갈피·누름틀 만들기·숨은 설명·문자표를,
`tests/test_hwp5_to_hwpx.py`는 HWP 5.0 → HWPX 변환을,
`tests/test_editor_tables2*.py`·`test_editor_format2*.py`·`test_editor_draw3*.py`·`test_editor_ole*.py`·`test_editor_track*.py`·
`test_editor_docfeat*.py`는 표 2차, 글자·문단 확장·탭·눈금자, 그리기 3차, OLE·차트, 변경 추적, 문서 기능을,
`tests/test_editor_memo*.py`·`test_editor_master*.py`·`test_editor_numbering*.py`·`test_editor_forms*.py`는 메모·덧말·글자 겹치기,
바탕쪽·주석 모양, 번호 모양 대화상자, 양식 개체를, `tests/test_distribution.py`·`test_hwp3.py`는 배포용 문서와 HWP 3.0을,
`tests/test_fuzz_*.py`는 무작위 견고성 시험(망가진 모델·파일, 무작위 편집; 더 많이 돌리는 법은 `tests/fuzz_lib.py`, 큰 입력은 `OPENDOCS_FUZZ_LONG=1`)을,
`tests/test_editor_docfields*.py`·`test_editor_merge*.py`·`test_editor_insertfile*.py`·`test_distribution_write.py`·
`test_editor_dropcap.py`·`test_editor_convenience_e2e.py`는 필드·메일 머지·문서 끼워 넣기·배포용 저장·편집 도구를,
`tests/test_editor_picfx*.py`·`test_editor_compare*.py`·`test_editor_styleio*.py`·`test_editor_manuscript*.py`·`test_editor_print_e2e.py`는
그림 효과, 문서 비교, 스타일 가져오기·내보내기, 원고지·격자, 인쇄 옵션을,
`tests/test_editor_table3*.py`·`test_editor_privacy*.py`·`test_editor_history*.py`·`test_editor_templates*.py`·`test_editor_preview_e2e.py`·
`test_editor_textwm*.py`·`test_editor_prefs*.py`는 표 3차, 개인 정보 보호, 문서 이력, 문서마당, 미리 보기, 글자 워터마크, 환경 설정·단축키·보기 옵션을,
`tests/test_editor_find2*.py`·`test_editor_drawlib*.py`·`test_editor_labels*.py`·`test_editor_pageops*.py`는 찾기 2차·문단 정렬·블록 계산, 그리기마당, 라벨 문서, 쪽 복제·지우기를,
`tests/test_export_import*.py`·`test_office_export_import.py`는 TXT·HTML·Markdown과 DOCX·ODT 내보내기·열기를(`OPENDOCS_HWP_SOFFICE=1`이면 LibreOffice로 연 확인도),
`tests/test_editor_macro_e2e.py`·`test_editor_tabs_e2e.py`는 매크로 기록·실행과 문서 탭·창 나누기를,
`tests/test_editor_ui_e2e.py`는 메뉴·리본(모든 명령이 배치되어 있는지)을, `tests/test_editor_perf.py`는 증분 조판이
처음부터 한 조판과 같은지를(`OPENDOCS_HWP_PERF=1`이면 큰 문서 속도 측정도; 명령줄 측정은 `tests/perf_bench.py`),
`tests/test_editor_format.py`는 새 글자·문단 모양과 글머리표·번호 정의 저장을,
`tests/test_editor_localfonts.py`는 이 컴퓨터의 한컴 글꼴 찾기·내주기와 브라우저에서 그 글꼴로 재는지를(다른 시험은 이 글꼴을 끄고 돌림),
`tests/test_editor_host_e2e.py`·`test_macos_app.py`는 맥 앱과 페이지 사이의 연결(인쇄·제목·최근 문서), 앱이 끝나면 서버도 끝나는지,
맥 앱 만들기·실행(`OPENDOCS_HWP_MAC_APP=1`일 때: 번들 검사, 문서 열기, PDF로 인쇄)을,
`tests/test_layout_lines.py`는 저장된 줄 배치 정보 읽기를,
`tests/test_editor_e2e.py`·`test_editor_stage4_e2e.py`·`test_editor_layout_e2e.py`는 헤드리스 Chrome으로 실제 화면에서
입력·한글 조합·되돌리기·셀 편집·서식·목록·찾기·인쇄·줄 나눔·다단·저장을 시험합니다
(Chrome이 없으면 건너뜀, 다른 위치면 `OPENDOCS_HWP_CHROME`에 경로 지정).

</details>

한글이 저장한 문서는 저장소에 넣지 않습니다. 가지고 있는 `.hwpx`/`.hwp` 파일로 읽기·수정·변환을 시험하려면 폴더를 지정합니다.

```sh
OPENDOCS_HWP_SAMPLES=~/hwp-samples .venv/bin/python -m pytest tests/test_editor.py tests/test_hwp5.py tests/test_hwp5_writer.py
```

예를 들어 [hwplib](https://github.com/neolord0/hwplib) 저장소의 .hwp 시험 파일을 모은 폴더를 지정하면 됩니다.

## 라이선스와 참고한 자료

[Apache License 2.0](LICENSE). 함께 배포할 때는 [NOTICE](NOTICE)의 고지도 함께 둡니다.

- 형식: 한컴이 공개한 HWP 문서 파일 형식 문서(HWP 5.0, 배포용 문서, 수식, 차트, HWP 3.0)와 KS X 6101(OWPML).
- 확인용 공개 구현: [hwplib](https://github.com/neolord0/hwplib)·[hwpxlib](https://github.com/neolord0/hwpxlib)(Apache-2.0)의 읽기·쓰기 코드와
  시험 파일, [python-hwpx](https://github.com/airmang/python-hwpx)(Apache-2.0)의 문서, rhwp의 공개 설명에서 바이트 배치와 값의 뜻을 확인했습니다
  (코드에 `[관찰: hwplib …]`처럼 표시). 이 프로젝트들의 코드나 시험 파일은 저장소에 넣지 않았습니다.
- 한글이 저장한 문서와 한컴 글꼴 파일은 저장소에 없습니다. 편집기는 이 컴퓨터에 한컴 프로그램이 있으면 그 글꼴을 읽어 씁니다
  (위 "한컴 글꼴" 참고).
- 실행에 필요한 외부 패키지는 없습니다. 시험에는 pytest(MIT), python-hwpx(Apache-2.0), olefile(BSD)을 설치해 씁니다.
