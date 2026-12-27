# 브라우저 편집기 노트 (`opendocs-hwp edit`)

편집기의 구조와, 화면에 그리기 위해 새로 읽게 된 형식 정보를 적습니다. [관찰]은 한글이 저장한 파일(HWPX 저장본,
hwplib 시험 파일)과 한글 뷰어(macOS) 표시를 비교해 확인한 내용입니다.

## 구조

- 서버(`app/server.py`)는 127.0.0.1에만 열고, 실행할 때마다 만드는 토큰이 있어야 API를 씁니다(`X-OpenDocs-Token`
  헤더, 그림만 `?t=`). Host 헤더가 127.0.0.1/localhost가 아니면 거부해 DNS 리바인딩을 막고, 정적 파일에는 CSP를 붙입니다.
- 요청 본문은 경로가 쓰지 않더라도 **항상 끝까지 읽습니다.** 남겨 두면 keep-alive 연결의 다음 요청 앞에 붙어
  잘못된 요청이 되고, Chrome은 그 연결로 보낸 다음 이동을 멈춘 채 기다립니다. 거부하는 요청(토큰·Host 오류)은
  본문을 읽지 않고 연결을 닫습니다.
- 문서 모델은 두 형식이 같은 JSON입니다(`app/common.py` 머리 주석). 문단과 컨트롤은 원래 객체(XML 요소, 레코드 노드)를
  가리키는 키를 가지고, 저장할 때 `shallow()`가 처음과 다른 문단만 다시 만듭니다. 나머지는 바이트까지 그대로입니다.
- 편집기에서 만든 문단은 `tmp` id로 보내고, 서버가 저장 후 `created`(tmp → 키)를 돌려줍니다. 다음 저장부터는 그 키로 보냅니다.
- 저장 순서: 모델 적용 → 바이트 → (HWPX를 .hwp로 저장하면 변환) → 검증기 → 오류가 있으면 저장하지 않음 →
  임시 파일에 쓰고 `os.replace`. 그 뒤 다시 내보내 기준선을 새로 잡습니다.
- 화면은 빌드 도구 없는 표준 JS 모듈입니다. `layout.js`가 쪽마다 그릴 항목 목록을 만들고, 같은 목록으로 SVG를 그리고
  (`render.js`) 마우스 위치를 찾습니다(`editor.js`). 보이는 쪽만 그리고(IntersectionObserver), 내용이 바뀐 쪽만 다시 그립니다.
- `beforeunload` 경고는 저장하지 않은 내용이 있을 때만 등록합니다. 항상 등록해 두면 뒤로/앞으로 캐시에서 빠지고,
  Chrome이 같은 사이트로 돌아오는 이동을 멈춘 채 기다리는 경우가 있었습니다.

## 입력

- 숨긴 textarea가 입력을 받습니다. `beforeinput`의 글자 입력은 막고 모델에 넣습니다. 한글 조합 중에는 조합 중인 글자를
  화면에만 그리고, `compositionend`에서 한 번에 넣어 되돌리기 한 단계가 됩니다.
- 위치는 `{list, para, off}`이고 off는 UTF-16 단위, 컨트롤은 1칸입니다. 목록 id는 구역 본문 `s<N>`, 컨트롤의 k번째 목록
  `<컨트롤 키>:<k>`입니다. 선택은 한 목록 안에서만 합니다.
- 구역 정의·단 정의·머리말/꼬리말·쪽 번호 같은 컨트롤(`STICKY`)은 글자를 지워도 문단에 남깁니다.
- 표 안에서 Tab/Shift+Tab은 다음/이전 셀의 처음으로 갑니다(내용을 선택하지 않으므로 바로 입력해도 셀 내용이 지워지지 않음).
  캡션 안에서는 탭 문자를 넣습니다.

## 조판(화면 표시용 근사)

고치지 않은 문단은 파일에 저장된 줄 배치 정보(`PARA_LINE_SEG` / `hp:linesegarray`)대로 줄을 나누고 쪽·단을 넘기며, 고친 문단과
저장된 정보가 없는 문단은 이 컴퓨터의 글꼴로 다시 계산합니다. 고친 문단의 줄 배치 정보는 저장할 때 초기화하므로 한글이 열 때
다시 배치합니다.

### 저장된 줄 배치 정보 사용

- 어댑터가 문단마다 `lines: [{start, vpos, height, textHeight, baseline, spacing, x, width, flags}]`를 읽기 전용으로 내보냅니다.
  `start`는 모델 오프셋(컨트롤 1)으로 바꾼 값입니다. 파일의 글자 위치는 일반 글자 1, 탭과 확장·인라인 컨트롤 8이라 어댑터가
  위치 표(`offsets`)로 바꿉니다. HWPX `textpos`도 같은 규칙으로 읽습니다[추정 — 한글이 저장한 탭·컨트롤이 든 여러 줄 HWPX 표본이 없어
  HWP 5.0 규칙을 그대로 따랐습니다].
- `lines`는 `shallow()` 비교와 저장 모델에 들어가지 않습니다(`M.serialize`가 문단을 새로 만들므로 떨어집니다).
- 폭이 0인 조각(이 라이브러리가 쓰는 자리표시 줄)과 첫 조각이 0이 아니거나 위치가 늘지 않는 정보는 쓰지 않습니다.
- 화면: 불러올 때 `M.stampLines`가 문단 내용의 서명(`lineSig`)을 적어 두고, `layout.js`는 서명이 그대로이고 조각 폭이
  지금 문단 폭과 맞을 때만(허용 오차 0.4%, 같은 `vpos`를 나눠 쓰는 조각은 폭이 더 좁아도 됨) 저장된 줄 시작·높이·기준선·x를 씁니다.
  `{...p, items}` 같은 복사본은 서명이 달라져 저절로 측정 배치로 돌아갑니다. 줄 안의 글자 위치는 측정값을 저장된 폭에 맞춰
  줄이거나(글꼴이 더 넓을 때, 최대 40%) 맞춤 규칙으로 늘립니다.
- 조각이 하나뿐인데 측정한 글자 폭이 그 폭의 1.5배를 넘으면 저장 뒤 아직 한글이 다시 배치하지 않은 문단으로 보고 쓰지 않습니다.
- 쪽·단 넘김: 고치지 않은 줄의 `vpos`가 앞 줄보다 작아지면 한글이 거기서 새 단·쪽을 시작한 것이므로 그대로 따르고, 줄의 y는
  `기준 + vpos`로 맞춥니다. 구역(또는 목록) 안에서 고친·새 문단이 나오거나 표가 쪽을 넘기면 그 뒤로는 저장된 줄 높이만 쓰는 측정
  배치(넘치면 쪽을 넘김)로 흐릅니다. 표·개체가 문단 앞에 놓이면 y 기준을 다시 잡습니다.
- 같은 `vpos`에 조각이 둘 이상이면 개체를 돌려 싸는 줄입니다. 앞 조각의 높이를 0으로 두고 `x`·폭을 그대로 씁니다.
- 셀·글상자 목록(`placeList`)에도 같은 방식으로 `vpos`를 씁니다.

### 다단

- `cold` 컨트롤(HWPX `hp:colPr`)에 `cols: {count, type, layout, same, gap, widths, gaps, line}`를 내보냅니다. HWP 5.0은 단 너비가
  (너비, 간격) 쌍이거나 너비만 있는 두 꼴을 크기로 가려 읽습니다.
- 단 정의는 그 컨트롤이 든 문단부터 적용되고, 정의가 바뀌면 지금까지 쓴 단 중 가장 아래에서 새 영역을 시작합니다. 단 하나가 차면
  다음 단으로, 마지막 단이 차면 다음 쪽으로 넘기며 `columnBreak`는 다음 단으로 보냅니다. 구분선은 영역의 시작부터 가장 긴 단의
  끝까지 단 사이 가운데에 그립니다.
- 문단은 시작하는 단의 폭으로 배치합니다(너비가 다른 단 사이로 넘어가는 문단은 다시 배치하지 않습니다). 위·아래 이동은 단 순서
  (`cser`: 줄이 놓인 단의 문서 전체 일련번호)로 이어져 첫 단 끝에서 아래로 가면 둘째 단 위로 갑니다.

- 단위는 HWPUNIT, 100%에서 1 CSS px = 75 HWPUNIT. 글자 폭은 캔버스 `measureText`(100px)를 비례로 줄여 씁니다.
- 줄 높이: 글자 높이 + 글자 높이 × (줄 간격 % − 100) / 100. 기준선은 글자 크기의 0.85.
- [관찰] 셀·머리말·각주처럼 목록의 높이를 잴 때는 마지막 줄의 줄 간격을 빼야 한글과 셀 높이가 같습니다.
  넣으면 표가 길어져 2쪽 문서가 3쪽이 됐습니다.
- 표는 행 단위로 쪽을 넘기고 제목 행을 반복합니다. 칸 경계는 셀 폭을 왼쪽부터 더해 정합니다.
- 글 뒤로·글 앞으로 놓은 개체, 쪽·종이 기준으로 놓은 개체는 본문 흐름에 영향을 주지 않습니다.
- 굵게: macOS의 AppleMyungjo처럼 굵은 꼴이 없는 글꼴은 Chrome이 굵게 만들지 않습니다. 굵게/보통의 잉크 양을 비교해
  (1.12배 미만) 그런 글꼴이면 같은 색 외곽선(글자 크기/28)으로 굵게 그립니다.

## 세로쓰기 (셀·글상자·구역)

- 값: HWPX `hp:subList textDirection` = `HORIZONTAL` | `VERTICAL`(영문 눕힘) | `VERTICALALL`(영문 세움). HWP 5.0 문단 목록 속성
  bit 0–2 = 0 | 1 | 2. [스펙]은 0 가로, 1 세로만 적고, 1·2를 눕힘·세움으로 나눈 것은 hwplib의 해석, HWPX 이름과의 짝은
  [추정]입니다. 표본(HWPX 5,950개 목록, HWP 표본)에는 세로쓰기 목록이 하나도 없어 실제 파일로 확인한 것은 없습니다. 모델은
  세로 목록에만 `textDir`를 붙입니다(셀 객체, 글상자의 `lists[k]`).
- 조판: 세로 목록은 줄 길이를 상자의 높이로 잡아 가로처럼 배치한 뒤 시계 방향 90°로 돌립니다(`js/vertical.js`). 논리 좌표
  (u 줄 방향, v 줄이 쌓이는 방향)의 쪽 위 위치는 (X − v, Y + u), (X, Y)는 글 영역의 오른쪽 위입니다. 그래서 문단 정렬 왼쪽은
  위, 오른쪽은 아래가 되고 들여쓰기·줄 간격·문단 간격도 따라 돕니다. 셀·글상자 세로 정렬 위/가운데/아래는 단(세로줄)의
  오른쪽/가운데/왼쪽으로 옮깁니다[추정]. 안 여백은 물리 방향(왼·오·위·아래) 그대로입니다.
- 글자: 한글·한자·가나·전각 문자는 바로 세웁니다(글자 하나씩 -90° 되돌림, 줄 방향 폭은 글자 크기 1em). 영문 눕힘은 영문·
  숫자·ASCII 부호를 돌리고, 영문 세움은 세웁니다(각 1em). CSS `writing-mode`를 쓰지 않고 SVG 변환만 쓰므로 화면·인쇄·PDF,
  Chrome·WebKit에서 같습니다. 부호(`js/vertical.js`, 화면과 인쇄에만 적용하고 글·복사·저장은 그대로):
  - [관찰: 한글 뷰어] 두 방향 모두 ASCII `.` `,`는 `。` `、`(칸의 오른쪽 위)로, `“ ”`는 `『 』`, `‘ ’`는 `「 」`(돌린 모양)로
    그리고 네모 칸 하나(1em)를 차지합니다. `3.14`, `1,000`도 같습니다(캡처에서 줄 길이로 쟀습니다). 전각 `（ ） 〜 ： ； ， ．`는
    바로 세웁니다.
  - [관찰: 한글 뷰어] `… → = _ ; " ' /`는 영문 세움에서는 세우고 영문 눕힘에서는 돌립니다. `- – — ー ~ :`와 모든 괄호
    (`( ) [ ] { } < > 〈 〉 《 》 【 】 「 」 『 』`)는 두 방향 모두 돌립니다.
  - [추정] 그 밖의 글자는 UAX #50에 가깝게 정했습니다(다른 화살표는 `→`처럼, 수학 기호·선 문자는 돌립니다).
- 개체(그림·표·수식 등)는 돌리지 않습니다. 줄 방향으로는 개체의 높이, 줄이 쌓이는 방향으로는 너비를 차지합니다. 떠 있는 개체는
  글 영역을 기준으로 가로 문서처럼 놓습니다[추정].
- 세로 셀의 세로줄이 셀 너비에 다 안 들어가면 행을 높여 줄을 길게 합니다[추정]. 쪽을 넘는 표에서 세로 셀은 나누지 않고 시작한
  쪽에 통째로 그립니다. 글상자에서는 넘치는 세로줄이 왼쪽으로 나갑니다.
- 설정: 서식 > 글자 방향(`js/textdir.js`), 표/셀 속성의 '글자 방향'(블록의 셀 전부), 개체 속성(글상자). 방향을 바꾸면 그 목록의
  저장된 줄 배치를 지웁니다. 저장은 셀이 `_set_tc`/`_cell_header`, 글상자가 `objects.changes()`의 `textDir`, 새 글상자는
  `check_new_shape`입니다. 모델에 `textDir`가 없으면 가로입니다(되돌리기 뒤 저장이 가로로 되돌립니다). 캡션·머리말·각주의
  글자 방향은 다루지 않습니다.
- 화면 목록의 줄 항목은 `x, y, cx0, cx1, bh`가 쪽 위의 상자이고 `vert`에 변환과 논리 좌표가 있습니다. 줄 안 위치를 쓰는 코드는
  `lineRect`/`alongOf`/`localPoint`를 거칩니다.
- 캐럿은 세로줄을 가로지르는 납작한 막대입니다. 화살표는 보이는 대로 움직입니다(아래 = 다음 글자, 왼쪽 = 다음 줄).
  셀의 마지막 줄을 넘으면 그쪽에 있는 셀로 갑니다. 마우스 위치, 선택 사각형, 찾기·메모·누름틀 강조, 조합 중 밑줄(줄의
  왼쪽)도 같은 변환을 씁니다. 세로줄에서는 눈금자를 그리지 않습니다.
- 구역(쪽 전체, `hp:secPr textDirection`, HWP 5.0 `secd` 속성 bit 16–18). 아래는 [관찰: 한글 뷰어](200×110 mm 용지의 작은 문서를
  화면에서 잰 값)이고, `flowGeometry`/`flowXY`(`js/layout.js`)가 구현합니다. 흐름은 가로 문서처럼 논리 좌표에서 배치한 뒤 돌립니다.
  - 용지 모양은 그대로이고 여백이 글과 함께 시계 방향으로 돕니다(왼쪽→위, 위→오른쪽, 오른쪽→아래, 아래→왼쪽).
  - `textVerticalWidthHead="0"`(기본): 머리말·꼬리말은 돌린 여백 안쪽 위·아래의 가로 띠이고, 쪽 번호도 가로로 꼬리말 띠에
    놓습니다. 본문은 남는 영역입니다. `"1"`: 가로·세로를 바꾼 용지의 가로 쪽을 통째로 90° 돌립니다(머리말은 오른쪽의 세로줄,
    꼬리말·쪽 번호는 왼쪽). 편집 용지의 '머리말/꼬리말도 세로로'입니다. HWP 5.0에는 저장 위치를 모릅니다.
  - 각주는 본문의 왼쪽 끝, 구분선은 본문 위에서 시작하는 세로선입니다. 마지막 각주의 줄 간격 여분은 세지 않습니다. 다단이면 각주는 그 단의 왼쪽 끝에 있고
    그 단만 짧아집니다. 단은 위에서 아래로 쌓입니다.
  - 떠 있는 개체는 돌린 틀에 바로 선 채 놓습니다. 세로 오프셋은 기준(종이·쪽·문단 첫 줄)의 오른쪽에서 개체 오른쪽까지, 가로
    오프셋은 기준의 위에서 개체 위까지입니다. 어울림은 개체의 위·아래로 줄을 자릅니다.
  - 글자처럼 취급하지 않는 블록 표는 흐름에 바로 선 블록으로 서고 글은 왼쪽으로 이어집니다(쪽에서 나누지 않습니다[추정]).
  - 줄 번호는 줄마다 글 시작 위에 영문처럼 눕혀 그리고, 표·개체가 든 줄은 그 가운데에 둡니다. 영문 세움의 번호는 [추정].
  - 바탕쪽은 돌리지 않습니다[추정]. 이 구역의 떠 있는 개체는 마우스로 끌어 옮길 수 없고 개체 속성에서 위치를 바꿉니다.
  - 알려진 차이: 개체의 바깥 여백이 옆 줄에 0.5 mm쯤 걸치면 이 편집기는 줄을 자르는데 뷰어는 자르지 않았습니다.
  - HWP 5.0: 뷰어는 bit 16–18이 어떤 값(1·2·4·7)이어도 가로로 보입니다. 규격대로 적고, 저장할 때 알립니다.
## 형식 정보 (표시에 쓰는 것)

### 도형 (HWP 5.0 `gso `)

- `SHAPE_COMPONENT`: 최상위 개체는 컨트롤 id를 두 번(오프셋 0, 4) 쓰고 묶음 안의 개체는 한 번만 씁니다. 그 뒤
  x, y 오프셋, 묶음 수, 버전, 원래 폭·높이, 현재 폭·높이, 속성(32바이트)과 회전 정보 10바이트, 행렬 쌍 수 u16,
  이동 행렬(double 6개), 쌍 수만큼 (확대 행렬, 회전 행렬)이 옵니다. 행렬은 2×3 `x' = a·x + b·y + c` 순서이고,
  합친 행렬 = 이동 · 확대1 · 회전1 · 확대2 · 회전2 … 입니다.
- 그림·OLE·묶음이 아니면 이어서 선 정보 13바이트(색, 굵기 i32, 속성 u32 — 하위 6비트가 선 종류, 0이면 선 없음 — , 외곽선 u8),
  채우기 정보가 옵니다. 채우기: 종류 u32(bit0 단색, bit1 그림, bit2 그러데이션), 단색 12바이트(배경색, 무늬색, 무늬 종류),
  그러데이션(종류 u8, 각도·중심 x·y·번짐·색 수 각 i32 [관찰: basic_etc.hwp; 스펙 표 28은 i16이라 그 배치도 읽음], 색 수가 2보다 크면 위치 i32 배열, 색 배열), 그림 6바이트, 추가 크기 u32와
  그만큼의 데이터, 채우기 종류마다 투명도 1바이트.
- 모양별 레코드(좌표는 개체 자신의 원래 크기 기준): 사각형 = 곡률 u8 + 꼭짓점 4개(i32 쌍), 타원 = 속성 + 중심·축1·축2,
  선 = 시작·끝(i32 4개), 다각형·곡선 = 점 수 i32 + 점들.
- 글상자 글: `SHAPE_COMPONENT`의 자식 `LIST_HEADER` → 문단들. 오프셋 4의 속성 bit 5–6이 세로 정렬,
  오프셋 8부터 안쪽 여백 u16 4개(왼, 오른, 위, 아래).
- 높이가 0인 직선처럼 행렬이 특이(singular)하면 SVG `transform`으로는 아무것도 안 보이므로 점을 JS에서 변환해 그립니다.

### 캡션

- [관찰] HWP 5.0: 캡션은 `CTRL_HEADER` 바로 아래, 개체 자신의 레코드(`TABLE`, `SHAPE_COMPONENT`, `EQEDIT`)보다 **앞**의
  `LIST_HEADER`입니다. 오프셋 8: 속성(bit 0–1 위치 — 왼쪽, 오른쪽, 위, 아래), 12: 캡션 폭 u32(왼쪽·오른쪽일 때), 16: 개체와의 간격 u16.
- HWPX: `hp:caption side width gap` 아래 `hp:subList`.
- 표시: 위·아래 캡션은 개체 폭, 왼쪽·오른쪽 캡션은 캡션 폭을 씁니다. 표 캡션은 쪽을 넘기는 표의 처음(위) 또는 끝(아래)에 붙습니다.
  basic_표.hwp의 "표 1"이 한글 뷰어와 같은 자리에 나옵니다.

### 쪽 테두리/배경

- HWP 5.0: 구역 정의 아래 `PAGE_BORDER_FILL` 레코드 3개(양쪽, 짝수, 홀수 순). 각각 속성 u32, 간격 u16 4개(왼, 오른, 위, 아래),
  테두리/배경 id u16. 속성 bit0 = 위치 기준(1 종이, 0 본문), bit1 머리말 포함, bit2 꼬리말 포함, bit 3–4 채울 영역(종이, 쪽, 테두리).
- HWPX: `hp:pageBorderFill type textBorder headerInside footerInside fillArea` + `hp:offset`.
- 홀수/짝수 항목에 내용이 있으면 그것을, 아니면 양쪽 항목을 씁니다. [관찰] 배경 그림(`imgBrush`)으로 쪽 전체를 채운 문서가 있어
  그림·그러데이션 채우기도 그립니다.

### HWPX 도형

- `hp:renderingInfo` 아래 `hc:transMatrix`, 그리고 `hc:scaMatrix`/`hc:rotMatrix` 쌍(e1…e6)이 HWP 5.0 행렬과 같은 뜻입니다.
- 선 `hp:lineShape`, 채우기 `hc:fillBrush`(`winBrush`, `gradation`, `imgBrush`), 글상자 `hp:drawText/hp:subList` +
  `hp:textMargin`.

## 글머리표·문단 번호, 대화상자, 찾기, 인쇄 (4단계)

- 문단 모양의 `heading = {type: NONE|OUTLINE|NUMBER|BULLET, id, level}`을 고칠 수 있습니다(`PARA_EDITABLE`). 수준은 0~6(1~7수준).
  HWPX는 `hh:heading type idRef level`, HWP 5.0은 PARA_SHAPE 속성1의 비트 23–24(종류)·25–27(수준), 오프셋 30의 번호/글머리표 id,
  5.1 이후 레코드면 오프셋 54의 수준 전체 값입니다. OUTLINE의 id는 구역의 개요 번호 모양이라 0으로 둡니다.
- 새 글머리표·문단 번호 모양은 모양 표와 같은 방식(append-only)으로 더합니다. 클라이언트가 `bullets[id] = {id, char}`,
  `numberings[id] = {id, start, levels: [{level, start, align, numFormat, format, textOffset, textOffsetPercent, charShape: null}]}`을
  넣고(id는 문서의 가장 큰 id 다음 번호부터 이어서), 서버가 저장할 때 그 뒤 id를 정의로 더합니다. HWPX는 `hh:bullets`/`hh:numberings`
  자식(없으면 refList 순서에 맞춰 컨테이너를 만들고 `itemCnt` 갱신), HWP 5.0은 `NUMBERING`/`BULLET` 레코드와 ID_MAPPINGS 11/12번 칸입니다.
  새 모양 항목이 없는 번호·글머리표를 가리키면 거부합니다(`check_heading_refs`).
- 문단 번호를 새로 켜면 새 번호 모양을 만들어 1부터 시작하고, 바로 위 문단이 같은 모양의 번호면 그 번호를 잇습니다(한글은 같은 번호 모양이면
  문서 전체에서 이어서 셉니다). 수준을 바꾸면 왼쪽 여백이 수준당 20pt씩 바뀝니다(`lists.js`의 `LEVEL_INDENT`). 한글이 저장한 시험 파일은
  1수준 여백이 0이었습니다. 자동 내어쓰기(`autoIndent`)는 아래 "편집 용지·구역·쪽 번호" 절 참고.
- 글자 모양(Alt+L)·문단 모양(Alt+T) 대화상자(`dialogs.js`)는 바꾼 칸만 `setChar`/`setPara`로 보냅니다. 단위는 pt(1pt = 100 HWPUNIT).
- 찾기·바꾸기(`find.js`): 문단 목록을 문서 순서(본문 → 컨트롤 안의 목록)로 훑고, 문단 경계와 컨트롤을 넘는 일치는 건너뜁니다.
  찾은 것은 선택(`editor.setSel`)하고 모두 노란 표시(`editor.overlayExtra`)합니다. 모두 바꾸기는 되돌리기 한 단계입니다.
  입력칸은 일반 `<input>`이라 한글 조합이 되고, 조합 중 Enter는 무시합니다.
- 인쇄(`print.js`): 쪽을 전부 그려 `#print-root`에 넣고(쪽은 화면에서 보일 때만 그리므로), 인쇄 스타일이 나머지를 숨깁니다.
  용지 크기는 `@page <이름> { size }`와 쪽마다 `page:` 속성으로 정합니다(구역마다 용지가 달라도 됩니다). 1 HWPUNIT = 1/7200 in.
  인쇄 대화상자(범위, 매수, 모아 찍기, 쪽 순서, 워터마크, 메모, 머리말·꼬리말 숨기기)는 "인쇄 대화상자" 절을 보세요.
- PDF로 저장(`pdf.js`, `app/headless.py`, `pdf.py`): 인쇄와 같은 `#print-root`와 인쇄 스타일을 씁니다.
  - 편집기: 페이지가 만든 print root·스타일·글꼴 `@font-face`를 `POST /api/doc/<id>/pdf`로 보내면(저장하지 않은 변경 포함), 서버가 이를
    스크립트가 없는 CSP의 페이지(`/api/print-job/<key>`)로 만들어 headless 브라우저에 읽히고 `Page.printToPDF`(`preferCSSPageSize`)로 받습니다.
  - 명령줄·라이브러리: 임시 서버(최근 문서·자동 저장본은 임시 폴더)에서 편집기 페이지를 열고 `printApi.preparePrint`를 부른 뒤 같은 방법.
  - 브라우저는 `--remote-debugging-pipe`(fd 3·4; Windows는 작은 Python 실행기가 C 런타임으로 넘김 [추정: 실제 Windows 확인 전])로만 다루므로
    포트가 없고, 토큰이 든 주소는 명령줄에 나오지 않습니다. 준비 확인은 `headless.READY_JS`(글꼴·그림·두 프레임).
  - 맥 앱: `hostPdf` → Swift `PDFRenderer`가 보이지 않는 WKWebView에 같은 페이지를 읽혀 쪽마다 `createPDF`로 찍고 용지 크기의 한 파일로 합칩니다.
    (WebKit의 `NSPrintOperation`은 `@page` 크기를 모릅니다.) 실패하면 서버(설치된 브라우저), 그것도 없으면 인쇄 창.

## 새 컨트롤과 표 편집

### 새 컨트롤 규약 (표, 이후 그림·머리말·쪽 번호·각주도 같은 길)

편집기에서 만든 컨트롤은 `c`(키)가 없고 `tmp`·`kind`·`cs`와 종류별 필드를 가진 항목입니다. 그 안의 목록(`lists`)과
문단도 `tmp`를 가집니다(키가 이미 있는 문단·목록은 새로 만들지 않고 옮깁니다). 저장할 때 어댑터가 `_build_control(item)`
한 곳에서 `kind`별로 만들고(못 만드는 종류는 `EditError`), `created`가 컨트롤·목록·문단의 tmp를 모두 새 키로 돌려줍니다.
클라이언트는 그 대응표(`keyOfTmp`)로 다음 저장부터 `tmp` 대신 `c`/`key`를 보냅니다(`model.js`의 `serialize`).
화면 안에서는 새 컨트롤도 레이아웃과 위치 id(`<c>:<k>`)를 위해 `c: "~<tmp>"`를 가지지만 서버로 보낼 때는 뺍니다.
`shallow()`는 새 컨트롤을 `{new: tmp}`로 보므로 그 문단은 다시 만들어집니다.

### 표

- 표 항목: `rows, cols, width, height, inline, pos, outMargin, inMargin, borderFill, pageBreak, repeatHeader`와 셀 목록
  (`row, col, rowSpan, colSpan, width, height, margin, borderFill, vAlign, header`). 셀은 `lists`에서 캡션 앞에 오고
  `caption.list`는 그에 맞춰 갱신합니다.
- 어댑터는 내보낼 때 표 구조 요약(`table_struct`)을 적어 두고, 저장할 때 다르면 그 표의 줄·셀만 다시 씁니다. 같으면 바이트까지
  그대로입니다. 셀 목록의 순서가 곧 레코드/요소 순서(행 우선)입니다.
  - HWPX: `hp:tr`을 줄 수에 맞춰 다시 짜고 `hp:tc`(`cellAddr`, `cellSpan`, `cellSz`, `cellMargin`, `hasMargin`, `header`,
    `borderFillIDRef`, `subList@vertAlign`)를 맞춥니다. `rowCnt/colCnt`, `hp:sz`, `repeatHeader`도.
  - HWP5: `TABLE` 레코드(줄·칸 수, 줄마다 셀 수, 제목 줄 반복 비트, 테두리 id)와 셀마다 `LIST_HEADER`(위치·병합·크기·여백·
    테두리 id·세로 정렬·제목 셀)를 맞추고 `CTRL_HEADER`의 폭·높이를 고칩니다. 셀 폭이 바뀐 셀의 문단은 줄 배치 정보를 초기화합니다.
  - 합친 셀은 글을 가진 문단을 (키를 유지한 채) 앞 셀로 옮깁니다. 셀 구조 검사(`check_table`): 모든 칸이 셀 하나에 정확히 덮여야 합니다.
- 새 표의 기본값은 한글이 저장한 표를 따릅니다: 글자처럼 취급 안 함(`treatAsChar=0`, 위아래 배치, 문단 기준·단 기준),
  바깥 여백 283, 안쪽 여백 510/510/141/141, 폭은 본문 폭에서 바깥 여백 566을 뺀 값(A4·여백 30mm에서 41954)을 칸 수로
  나눔, 셀은 세로 가운데, 테두리 0.12mm 실선, 제목 줄 반복. 줄 높이는 비어 있는 셀 글이 차지하는 높이(레이아웃 값)입니다.
  표는 자기 문단에 들어갑니다(커서가 글 가운데면 문단을 나눠 앞·표·뒤).
- 테두리/배경: 새 `borderFills` 항목 `{id, base, sides, fill}`을 문서 것 뒤에 이어 붙이고(id는 연속), 저장할 때 HWPX는
  `hh:borderFill`(base를 복사해 선·`fillBrush`만 바꿈), HWP5는 `BORDER_FILL` 레코드와 `ID_MAPPINGS` 8번 칸을 늘립니다.
  base에 그러데이션·그림 채우기가 있으면 새 항목은 단색(또는 없음)이 됩니다.

### 셀 블록 (한글의 F5)

- `editor.cellSel = {ctrl, a, f}`(표 키와 두 모서리 셀). F5(셀 → 표 전체 → 해제), 마우스로 다른 셀까지 끌기, 셀 블록에서
  Shift+방향키로 넓히기, 방향키로 옮기기, Esc로 끝내기. 병합 셀을 자르지 않도록 사각형을 넓힙니다(`expandRect`).
  블록에서 M은 합치기, S는 나누기 창, Delete는 내용 지우기이고 다른 글쇠를 누르면 블록이 풀리며 입력은 기준 셀로 갑니다.
- 글자·문단 서식(`formatChars`/`formatParas`)은 블록의 모든 셀의 글에 적용합니다(`formatTargets`).
- 줄·칸 추가: 위/아래·왼쪽/오른쪽(칸을 넣으면 표 폭은 그대로, 다른 칸이 좁아집니다), 지우기, 합치기, 나누기(줄·칸 수;
  모자라면 표 전체에 줄·칸을 더하고 다른 셀은 걸쳐 넓어짐), 셀 배경색, 테두리 모두/없음. 단축키: Ctrl/⌘+Enter(표 안에서 아래 줄 추가,
  표 밖에서는 쪽 나누기), Alt+Insert(줄/칸 추가 창), Alt+Delete(줄/칸 지우기 창; macOS에서는 블록일 때만).

### 그림

- 올리기: `POST /api/doc/<id>/bin`(토큰 필수, 본문은 PNG/JPEG/GIF/BMP 바이트 그대로, 20 MB까지)가 `{id: "u1", format, width, height}`
  (픽셀)를 돌려줍니다. 형식은 `Content-Type`이 아니라 바이트 머리로 판단하고(`image_info`), 모르는 형식·빈 본문은 400,
  `Content-Length`가 20 MB를 넘으면 본문을 읽지 않고 413(연결 닫음). 문서마다 올린 그림 합계는 256 MB까지. 올린 바이트는
  어댑터(`adapter.uploads`)가 세션이 끝날 때까지 들고 있고 기존 `GET .../bin/<id>`로 그대로 내보내므로 저장 전에도 그릴 수 있습니다
  (저장한 뒤에도 클라이언트 모델의 `src`는 `u1` 그대로 남아 계속 그려집니다).
- 새 그림 항목(새 컨트롤 규약): `{tmp, c: "~tmp"(클라이언트만), cs, kind: "picture", src: "u1", inline: true, width, height,
  zOrder, pos, outMargin}`. 글자처럼 취급(`inline`)만 만들 수 있고 아니면 `EditError`. 크기는 이미지 픽셀 × 75(96 dpi)를 캐럿 줄 폭·
  쪽 본문 높이의 90%에 맞춰 비율 그대로 줄인 값. 원본 크기(`imgDim`)는 업로드한 이미지의 크기. `created`는 그림의 `tmp`를 키로 돌려줍니다.
  - HWPX: `file._add_binary`(`BinData/imageN.ext`, `content.hpf` 항목, 같은 바이트는 한 번만)와 `PictureNode`(같은 라이브러리 쓰기 코드)
    의 `hp:pic`. 새 `hp:pic` 뒤에 한글처럼 빈 `hp:t`를 둡니다.
  - HWP5: `BIN_DATA` 레코드(EMBEDDING, 압축은 파일을 따름)를 마지막 `BIN_DATA` 뒤에 넣고 `ID_MAPPINGS` 0번 칸을 늘리며,
    `BinData/BIN%04X.ext` 스트림(파일이 압축이면 압축)을 만들고, 레코드는 같은 `hp:pic` 요소를 `SectionWriter.picture`에
    넣어 만든 `gso ` CTRL_HEADER / SHAPE_COMPONENT / SHAPE_COMPONENT_PICTURE입니다. 그림의 BinItem 참조값은 `BIN_DATA` 순서(1부터)이고
    저장소 id도 같게 잡습니다(겹치면 다음 빈 번호). HWPX를 .hwp로 저장하는 길은 매니페스트의 `BinData`를 그대로 옮기므로 그대로 됩니다.
- 이미 있는 그림 크기 바꾸기: 어댑터가 내보낼 때 `pic_base`(키 → 폭·높이)를 적어 두고, 저장할 때 항목의 폭·높이가 다르면 그 그림의 크기
  필드만 고칩니다. 한글이 저장한 그림은 `orgSz`(넣을 때 크기) ≠ `curSz`(지금 크기)이고 `scaMatrix`가 그 비율입니다(예: orgSz
  8460×6748, curSz 6329×7714, 배율 0.748/1.143로 확인). 그래서 `sz`/CTRL_HEADER 크기를 바꾸고, `curSz`와 배율 행렬의 e1·e5(HWP5는
  SHAPE_COMPONENT의 현재 크기, 회전 중심, 첫 배율 행렬)를 같은 비율로 곱합니다. 회전한 그림은 `sz`(바깥 상자)와 `curSz`(회전 전)가
  다르므로 값을 똑같이 맞추지 않고 비율로 곱합니다. 문단의 캐시된 줄 배치는 지웁니다(HWPX `linesegarray` 삭제, HWP5는 한 줄 자리표시로 초기화).
  바뀌지 않은 그림은 바이트까지 그대로입니다.
- 클라이언트(`js/pictures.js`): 그림 단추와 파일 선택, 붙여넣기(글 없이 이미지 파일만 있을 때), 쪽 위에 끌어놓기. 그림을 고르면 선택
  영역이 그 항목 하나(`[off, off+1)`)가 되므로 Delete/Backspace·글자 입력·방향키·잘라내기·되돌리기가 일반 글자처럼 동작합니다. 고른 그림은
  오버레이에 테두리와 네 모서리 손잡이를 그리고, 모서리를 끌면 비율을 지키며(Shift는 자유 비율) 윤곽선으로 미리 보여 주다가 놓을 때
  한 번에 확정(되돌리기 한 번)합니다. 아직 지원하지 않는 것: 글자처럼 취급 안 함 배치(위치 이동), 변 가운데 손잡이, 자르기, 회전, 캡션 넣기.

## 누름틀 (click-here 필드)

- 모델: `fieldBegin` 항목 중 `fieldType == "CLICK_HERE"`는 `dirty`(사용자가 내용을 채웠는지)와 `guide`(command의 `Direction` 안내문),
  `memo`(`HelpState`)를 가집니다. 서버는 `dirty`의 false → true만 받아 쓰고(HWPX `dirty="1"`, HWP 5.0 필드 속성 bit 15), true → false·
  누름틀이 아닌 항목의 `dirty`/`guide`는 `EditError`로 거부합니다. 안내문·메모·이름은 고칠 수 있습니다(아래 "하이퍼링크·책갈피·누름틀…" 절).
  파일의 현재 값과 비교하므로 저장 뒤 다시 보내도 됩니다. 문단을 다시 만들지 않고 속성만 바꿉니다.
- command 문자열은 `Clickhere:set:<길이>:Direction:wstring:<n>:<안내문> HelpState:wstring:<m>:<도움말> ` 꼴이고 `Direction`의 `<n>`은
  글자 수입니다.
- [관찰] 안 건드린 누름틀의 내용은 안내문 그대로이고 안내문 글자 모양(빨강·기울임)이 따로 있습니다. 한글이 저장한 시험 파일에서 HWPX
  `reader_writer_sample1.hwpx`는 `dirty="0"`, hwplib `setting-fields.hwp`의 안내문은 필드 속성 0x1(글자 모양 7), 값을 채워 저장한
  `basic_필드-누름틀.hwp`·`getting_clickhere_text.hwp`·`finding-all-field.hwp`는 0x8001(내용은 보통 글자 모양 0)이었습니다.
- [스펙] HWP 5.0 필드 컨트롤(표 152·153): ctrl id(4), 속성 u32(bit 0 읽기 전용에서도 수정 가능, bit 11–14 하이퍼링크, **bit 15 내용이
  수정되었는지**), 기타 속성 1, command 길이 u16, command(WCHAR), 문서 내 id u32. 위 시험 파일로 bit 15를 확인했습니다.
- [관찰] HWPX `reader_writer_sample1.hwpx`는 한 `hp:ctrl` 안에 `hp:colPr`, `hp:newNum`, `hp:fieldBegin`이 함께 있습니다. 어댑터는 자식
  하나마다 항목을 하나씩 내보냅니다(키는 자식의 키). 문단이 그대로면 파일은 그대로이고, 고친 문단은 자식마다 `hp:ctrl`을 따로 만들어 씁니다.
- 편집기: 캐럿이 안 건드린 누름틀 밖에서 안으로 들어오거나(클릭·방향키), 문서를 열 때 캐럿이 거기 있으면 안내문 전체를 선택합니다. 입력·
  한글 조합·붙여넣기·지우기는 선택 영역을 바꾸는 보통 경로로 안내문을 지우고, 그 필드를 `dirty: true`로 표시합니다(되돌리기 한 단계가 안내문과
  `dirty: false`를 되돌립니다). 빈 필드에 쓰는 글자는 안내문이 아니라 `fieldBegin` 항목의 글자 모양을 씁니다. 채운 필드의 내용을 모두 지워도
  `fieldBegin`/`fieldEnd`가 남고 untouched로 돌아가지 않습니다. 필드 시작·끝 표시는 Backspace/Delete가 넘지 않습니다.
- 저장 뒤 되돌리기로 안내문까지 돌아가도 파일에서는 `dirty`를 되돌리지 않으므로, 편집기는 파일에 `dirty`로 있는 필드를 계속 true로 보냅니다.
- 한계: 시작과 끝이 다른 문단에 있는 누름틀(여러 줄 누름틀)은 안 건드린 필드로 선택하지 않습니다. 필드 윤곽·배경 표시는 아직 없습니다.
  시험 `tests/test_editor_fields.py`(서버, Chrome, `OPENDOCS_HWP_SAMPLES`의 `hwpxlib/`·`hwplib/` 시험 파일은 있을 때만).

## 시험

- `tests/test_editor_server.py`: 토큰·Host 검사, 정적 파일 경로, keep-alive 연결, HWPX/HWP 열기·수정·저장(바뀌지 않은 저장은
  바이트 동일), tmp → 키, HWPX → .hwp, HWP → HWPX 거부, 잘못된 모델이 파일을 건드리지 않음, 폴더 목록.
- `tests/test_editor_e2e.py`: 헤드리스 Chrome(DevTools 프로토콜, `tests/cdp.py`)으로 입력, 한글 조합, 되돌리기·다시 실행,
  선택 바꾸기, 셀 이동·편집, 문단 나누기, 두 번 저장. Chrome이 없으면 건너뜁니다.
- `tests/test_editor_format.py`(서버): heading·새 번호/글머리표 정의·대화상자 칸이 두 형식에서 저장되고 읽힘, 잘못된 값 거부.
  `tests/test_editor_stage4_e2e.py`(Chrome): 글머리표/번호 단추와 수준, 대화상자, 찾기·바꾸기·되돌리기, 찾기 입력칸의 한글 조합,
  `Page.printToPDF`로 쪽 수와 용지 크기(가로 구역 포함).

- `tests/test_editor_tables.py`: 새 컨트롤·표(저장 → 키로 다시 저장), 줄·칸·병합·나누기, 새 테두리/배경, 거부되는 구조.
  `tests/test_editor_tables_e2e.py`: 셀 블록(F5·마우스·Shift+방향키), 서식 일괄 적용, 줄·칸 추가·삭제, 표 만들기 창, 저장 후 읽기.
- `tests/test_editor_pictures.py`: 올리기 엔드포인트(토큰, 잘못된 바이트, 20 MB 초과 413), 새 그림(본문·셀, 두 형식, 키로 다시 저장은 바이트 동일),
  HWPX → .hwp, 잘못된 그림 거부, 기존 그림 크기 바꾸기(크기 필드만, 실제 한글 파일은 `OPENDOCS_SAMPLES`가 있을 때).
  `tests/test_editor_pictures_e2e.py`(Chrome): 파일 입력·붙여넣기·끌어놓기로 넣기, 손잡이로 크기 바꾸기, Delete, 되돌리기, 저장 후 읽기.
- 저장소 밖 시험 파일(HWPX 저장본·hwplib .hwp)로는 전부 열기(자바스크립트 오류 없음), 캡션·글상자 편집 후 저장,
  한글 뷰어 표시 비교를 했습니다.

## 머리말·꼬리말·쪽 번호·각주·미주 만들기

새 컨트롤 규약(위)을 그대로 따르는 종류 `header`, `footer`, `pageNum`, `footnote`, `endnote`, `autoNum`입니다. 서버는
`app/furniture.py`에서 검사하고 만들며(`_build_control`이 한 줄로 부름), 화면은 `static/js/furniture.js`(편집기 메서드, "쪽" 도구 모음,
Ctrl+N N/E)입니다.

- 항목 필드: 머리말/꼬리말 `apply`(BOTH/EVEN/ODD)와 목록 하나(`vAlign`, `width`·`height` = 글 영역, 문단들); 쪽 번호 `pos`(NONE 제외),
  `format`(NUM_FORMATS), `sideChar`(없거나 한 글자); 각주/미주 `number`와 목록 하나, 첫 문단은 새 `autoNum`(`numType` FOOTNOTE/ENDNOTE,
  `number`, `format`, `prefix`, `suffix`, `sup`)으로 시작하고 그 뒤에 공백과 글; `autoNum`은 `numType`, `number`, `format`, `prefix`, `suffix`, `sup`.
  `created`는 컨트롤·목록·문단 tmp 모두를 돌려주고 안쪽의 새 `autoNum`도 포함합니다.
- 검사(`check_model`, 저장 때 모델 전체): 머리말/꼬리말/쪽 번호는 구역의 본문 문단에만 새로 넣을 수 있고, 새 것이 끼면 구역에 같은
  종류·`apply`(쪽 번호는 구역당)가 둘 이상일 수 없습니다. 각주/미주는 머리말·꼬리말·각주·미주 안에 새로 넣을 수 없습니다.
  잘못된 항목은 `EditError`(400)이고 파일은 그대로입니다. 지우기는 항목을 문단에서 빼는 것입니다(저장 때 컨트롤이 빠짐).
- [관찰] 한글(hwplib 시험 파일 `basic_머리글꼬리글.hwp`, `basic_각주미주.hwp`, hwpxlib HWPX)에서 머리말·꼬리말·쪽 번호는 **구역 첫 문단**에,
  구역 정의·단 정의 뒤에 있습니다(HWPX는 첫 문단 첫 run, HWP 5.0은 첫 문단의 `CTRL_HEADER` 자식 순서). 새것도 거기, 앞서 있는 컨트롤 뒤에 넣습니다.
  각주/미주는 글 가운데(캐럿 자리)의 확장 컨트롤입니다.
- HWP 5.0 레코드(`hwp5.writer`와 같고 한글 파일과 바이트까지 같은 꼴을 확인했습니다): 머리말/꼬리말 `head`/`foot` = 쪽 종류 u32(0 양쪽, 1 짝수, 2 홀수)
  + 일련번호 u32(종류마다 1부터), `LIST_HEADER`는 34바이트(문단 수 i16, 0 u16, 속성 u32 — 세로 정렬은 비트 5–6 —, 글 영역 폭·높이 u32,
  0 2바이트, 0 16바이트); 각주/미주 `fn  `/`en  ` = 번호 u32, 앞·뒤 장식 u16 둘, 번호 모양 u32, 인스턴스 id u32 + 16바이트 `LIST_HEADER`
  (문단 수, 0, 속성, 0 8바이트); 첫 문단 안에 `atno`(속성 = 종류 | 모양 << 4 | 위첨자 << 12, 번호 u16, 사용자 문자, 앞·뒤 장식 u16);
  쪽 번호 `pgnp` = 속성(모양 | 위치 << 8), 사용자·앞·뒤 u16 0, 줄표 문자 u16. HWPX는 `hp:ctrl` 아래 `hp:header/footer`(`id`,
  `applyPageType`, `hp:subList` — 머리말 `vertAlign=TOP`, 꼬리말 `BOTTOM`, `textWidth/Height`), `hp:footNote/endNote`(`number`,
  `suffixChar`, `instId`), `hp:autoNum`, `hp:pageNum(pos formatType sideChar)`. `id`/`instId`는 문서에 있는 가장 큰 값 다음(최소 1000000001)입니다.
- 새 각주·미주의 문단 모양·글자 모양·번호 꼴(앞·뒤 장식, 번호 모양)은 문서에 이미 있는 같은 종류 노트에서 가져오고, 없으면
  `각주`/`미주` 스타일(머리말·꼬리말은 `머리말`/`꼬리말` 스타일), 그것도 없으면 첫 스타일을 씁니다. 화면의 번호는 문서 순서로 다시 세므로(`numberingPass`)
  앞에 노트를 넣으면 뒤 노트의 번호가 화면에서 바로 바뀝니다. **파일에 적힌** 뒤쪽 노트의 `number`/`autoNum`은 고치지 않고(한글이 열 때 다시 셈)
  새 노트의 `number`만 앞선 같은 종류 노트 수 + 1로 적습니다.
- 화면: 머리말/꼬리말 단추는 "쪽 종류"(양쪽/홀수쪽/짝수쪽)에 같은 종류가 이미 있으면 새로 만들지 않고 캐럿만 그 안으로 옮깁니다. 새 것은
  구역 첫 문단에 넣고 캐럿을 그 안(빈 문단)에 놓습니다. 머리말/꼬리말 안에서 "지우기"는 컨트롤을 뺍니다. 쪽 번호 대화상자는 위치(11가지,
  바깥쪽/안쪽 포함)·번호 모양·"- 1 -" 줄표를 고르고, 구역에 이미 있으면 그 자리에서 바꿉니다("쪽 번호 없음"은 지움). 각주/미주는 캐럿
  자리에 표시를 넣고 캐럿을 노트 글 안으로 옮기며, 표시를 지우면 노트도 사라집니다. 모두 되돌리기/다시 실행 한 단계입니다.
- 한계: 새로 시작하는 쪽 번호(`newNum`)와 쪽 숨김은 아래 "편집 용지·구역·쪽 번호" 절. 노트 번호 모양·장식과
  머리말/꼬리말 문단 서식은 스타일/기존 노트를 따를 뿐 대화상자가 없습니다. Windows의 Chrome은 Ctrl+N을 가로채지 못하므로 거기서는 단추를 씁니다.
- 시험: `tests/test_editor_furniture.py`(서버, 두 형식: 만들기·키로 다시 저장·바이트 동일·HWPX→.hwp 변환·잘못된 항목 거부),
  `tests/test_editor_furniture_e2e.py`(Chrome: 머리말 입력과 모든 쪽에 그리기, 쪽 번호 대화상자와 바꾸기, Ctrl+N N/E, 되돌리기, 저장 후 읽기).

## 편집 용지·구역·쪽 번호·내어쓰기·오른쪽 단추 메뉴

표시: [스펙] 공개 스펙/HWPX 스키마, [관찰] 한글이 저장한 시험 파일에서 확인, [추정] 확인하지 못해 가정한 것.

- 편집 용지(F7, 도구줄 "편집 용지", 오른쪽 메뉴): 용지(A4/A3/B4/B5/Letter/Legal/사용자), 방향, 여백(위·아래·왼쪽·오른쪽·머리말·꼬리말·제본),
  제본 방식, 적용 범위(캐럿 구역/문서 전체). 저장 위치는 HWPX `hp:secPr/hp:pagePr`(+`hp:margin`, `gutterType`)과 HWP 5.0 `secd`
  아래 `PAGE_DEF` [스펙]. 용지 너비·높이는 세로 기준 값이고 가로는 `landscape`(HWPX) / 속성 비트 0(HWP) 플래그로 돌립니다 [관찰: 한글은 값을
  맞바꾸지 않음]. 화면 조판은 `landscape`이고 너비<높이이면 맞바꿔 그립니다. 바꾸지 않은 mm 값은 원래 HWPUNIT을 그대로 둡니다(297mm = 84188).
- 서버(`app/sections.py`): 파일과 다른 쪽 설정만 검사하고(`check_page`: 용지 크기·여백 범위, 본문 폭/높이 최소) 거부 시 `EditError`. 바뀌지 않은 문서는
  바이트 동일하게 저장됩니다. 저장 실패 시 어댑터 상태는 되돌립니다(HWPX 새 부분 제거, HWP5 루트 복원).
- 구역 나누기(Alt+Shift+Enter): 새 구역의 첫 문단에 새 `secd` 항목(필요하면 `cold`)을 `from`=복사할 컨트롤 키/tmp로 넣고, 모델의 구역에는 `tmp`가
  붙습니다. `created`가 tmp→키를 돌려줍니다. HWPX는 `Contents/sectionN.xml`, manifest `opf:item`, spine `opf:itemref`, `hh:head secCnt`를
  만들고, HWP5는 `BodyText/SectionN` 스트림과 DocInfo 구역 수를 갱신합니다. 복사본은 쪽 정의·각주 모양·쪽 테두리만 가지며 시작 번호(바이트 20:28)는
  0(이어서)으로 둡니다. 표 칸 안에서는 할 수 없습니다. 한계: 구역 삭제/병합/순서 바꾸기는 서버가 거부합니다. HWPX `container.rdf`는 새 부분을
  적지 않습니다.
- 새 번호로 시작(`newNum`: `numType` PAGE/FOOTNOTE/ENDNOTE/PICTURE/TABLE/EQUATION, `number`)과 감추기(`pageHiding`: header/footer/masterPage/border/fill/pageNum)
  는 새 컨트롤 규약으로 만들고 지웁니다. HWPX는 `hp:newNum`/`hp:pageHiding`, HWP5는 `nwno`/`pghd` CTRL_HEADER(감추기 비트 0x01~0x20) [스펙, 시험 파일 `basic_새번호지정.hwp`,
  `basic_페이지숨김.hwp`의 구조와 같음]. 조판은 컨트롤이 있는 문단의 첫 줄에서 적용합니다: PAGE이면 그 쪽부터 쪽 번호를 다시 세고(머리말/꼬리말 짝/홀 선택도 다시),
  감추기는 그 쪽만 머리말·꼬리말·쪽 번호·테두리/배경을 그리지 않습니다. 각주/미주/그림/표/수식 번호도 `numberingPass`가 따릅니다.
  HWPX→.hwp 변환에서는 `hwp5/writer.py`가 `newNum`/`pageHiding`을 씁니다.
- 내어쓰기: 번호/글머리표가 있는 문단의 둘째 줄부터는 `autoIndent`가 켜져 있으면 첫 줄 번호 뒤 글자 위치에 맞춰(`firstX + 번호 폭`) 시작하고, 꺼져 있으면
  `left + max(-indent, 0)`. [추정] 한글의 정확한 규칙은 확인하지 못했습니다: 시험 파일에 줄이 넘어가는 번호 문단이 없습니다.
- 오른쪽 단추 메뉴(`contextmenu.js`): 잘라내기/복사하기/붙이기(시스템 클립보드 + `editor.localClip`에 리치 조각 보관), 글자/문단 모양, 표 안이면 줄·칸 추가/삭제·셀 합치기/나누기·표 지우기,
  `editor.onObjectProperties?.()`가 함수이고 그림/개체가 선택되면 개체 속성, 머리말/꼬리말 안이면 지우기, 편집 용지, 구역 나누기. 오른쪽 클릭은 선택 안이면 선택을 유지합니다.
  Shift+F10/메뉴 키로 캐럿에서 열리고, 화살표·Home/End·Enter, Esc/바깥 클릭/스크롤로 닫힙니다.
- 시험: `tests/test_editor_pagesetup.py`(서버, 두 형식: 쪽 설정·구역 나누기·중간 구역·newNum/pageHiding·바이트 동일·잘못된 값 거부·HWPX→.hwp),
  `tests/test_editor_pagesetup_e2e.py`(Chrome: F7 가로 전환과 재조판, 구역 나누기와 구역별 설정, 되돌리기, 쪽 번호 다시 시작·감추기, 내어쓰기 기하, 오른쪽 메뉴).

## 개체 속성, 이동, 도형 만들기, 어울림

`src/opendocs_hwp/app/objects.py`(서버), `static/js/objects.js`(편집기), `layout.js`(어울림). [관찰] = 한글이 만든 샘플(`basic_글상자.hwp`, `basic_선-사각형-타원.hwp`, `basic_그림.hwp`)에서 확인, [스펙] = 공개 스펙 문서 그대로.

### 규약

* 그림·도형 항목: `kind` `picture|shape`, `inline`, `width`/`height`, `outMargin`, `pos`
  (`vertRelTo/vertAlign/vertOffset/horzRelTo/horzAlign/horzOffset/flowWithText/allowOverlap/textFlow/textWrap`).
* 새 도형: `tmp`, `kind:"shape"`, `shape.type` `rect|ellipse|line`, `shape.line`, `shape.fill`, 글상자는 `shape.text`(안쪽 여백, 세로 정렬)와 `lists[0]`.
  서버가 만들고 `created`로 키를 돌려준다. 새 그림도 떠 있는 상태(`inline:false`)로 저장할 수 있다(그림은 인라인으로 만든 뒤 배치만 덧씌움).
* 서버는 내보낼 때의 값(`obj_base`: 배치와 선/채움 스냅샷)과 달라진 필드만 쓴다. 바뀐 것이 없으면 바이트가 그대로다.
  잘못된 값(열거형 밖, 음수 크기, 색 형식 등)은 400으로 거절한다.
* 동선: 개체 더블클릭/Alt+Enter/도구줄 `sb-props`로 대화상자, 끌어서 이동(문단/쪽/종이 기준 오프셋, 앵커 문단은 그대로),
  방향키 1mm, 핸들 8개로 크기 조절, 도구줄 선/사각형/타원/글상자 도구는 쪽 위에서 끌어 만든다(클릭만 하면 30x20mm).

### 조판: 어울림(SQUARE)

글자처럼 취급하지 않는 개체 중 TOP_AND_BOTTOM은 줄 앞에 차지하는 블록, BEHIND/IN_FRONT는 떠 있는 개체,
SQUARE/TIGHT/THROUGH는 사각형으로 보고 줄이 그 사각형을 피해 양쪽으로 흐른다(`rowSlots`).
한계: 저장된 줄 배치를 쓰는 편집 안 한 문단은 한글의 줄 그대로 두므로 다시 감싸지 않는다. 앵커 문단과 그 뒤의 다시 배치된
문단(같은 쪽·단)만 감싼다. 셀/글상자 안에서는 감싸지 않는다.

### 형식 사실

* [관찰] HWP5 사각형 `SHAPE_COMPONENT_RECTANGLE`: 모서리 반지름 1바이트 + (x,y) 쌍이 이어진 4점(총 33바이트). 선: 시작/끝 (x,y)와 4바이트(20바이트).
* [관찰] 글상자 `LIST_HEADER`는 30바이트(문단 수, 속성, 안쪽 여백 4개, 텍스트 폭 등), 줄/채움/그림자 레코드는 SHAPE_COMPONENT 꼬리에 있다.
* [관찰] HWPX 도형은 `hp:sz` 다음 `hp:pos` 등 한글 순서를 지켜야 한다(`hwpx_element`가 그 순서로 만든다). 일부 샘플은 `curSz`가 0.
* [스펙] 한글 기본 채움은 흰색, 선 굵기 0.12mm(33 단위), 검정.
* 한계: 그라데이션/그림 채움은 편집하지 못한다. 도형은 본문 목록에만 만든다.

## 다단 설정, 단 나누기, 배분·평행 다단

`src/opendocs_hwp/app/columns.py`(서버), `static/js/columns.js`(대화상자·편집 동작), `layout.js`(조판). 표시: [스펙]/[관찰]/[추정].

### 모델과 저장

- `cold` 항목의 `cols = {count, type, layout, same, gap, widths, gaps, line}`. `type`은 `NEWSPAPER`/`BALANCED_NEWSPAPER`/`PARALLEL`
  (HWP5 속성 비트 0–1: 일반/배분/평행), `layout`은 `LEFT`/`RIGHT`/`MIRROR`(비트 10–11), `line`은 `{type, width(mm), color}` 또는 없음 [스펙].
- 새 `cold`는 `{tmp, kind:'cold', cols}`(`from` 없음)로 보냅니다. 문단 앞머리에 들어가고 그 문단부터 새 다단 영역이 시작합니다
  (본문 문단에만 가능: 표·머리말·각주 안은 400). `from`이 있으면 예전처럼 복사입니다(구역 나누기).
- 파일에 있던 `cold`의 `cols`가 내보낸 값과 다르면 그 자리에서 고칩니다(HWPX `hp:colPr`의 속성과 `colSz`/`colLine` 자식, HWP5 CTRL_HEADER 데이터;
  HWP5는 속성 비트 13–15와 속성2 상위 16비트를 원래 값으로 둡니다). 값이 같으면 바이트까지 그대로입니다. 어댑터는 `cols_base`(키 → 내보낸 값)를 갖습니다.
- 검사(`check_cols`): 단 수 1–255, 종류/방향 열거형, 간격 0–65535, 같은 너비가 아니면 단마다 너비(1–65535)·간격, 구분선 종류(NONE 제외)·굵기(0.1~5.0 mm 표)·색.
  잘못되면 400이고 아무것도 저장하지 않습니다.
- 다단이 바뀌면 그 구역에서 컨트롤이 든 문단부터 줄 배치 캐시를 비웁니다(HWPX `linesegarray` 삭제, HWP5 `_reset_lines`). 한글이 열 때 다시 배치합니다.
- **같지 않은 단 너비는 상대값입니다** [관찰: reader_writer_MultiColumn.hwpx — `colSz` 6552/12234/12236, 간격 873/873/0, 합 32768; 본문 42520에서 저장된 줄 너비 8502 = 6552×42520/32768].
  편집기도 같은 방식으로(`relativeWidths`: 합이 32768, 반올림 차이는 마지막 단) 쓰고, 읽을 때 합(너비+단 사이 간격)이 32768±2n이면 상대값, 아니면 HWPUNIT로 봅니다.
  `same`이면 `gap`만 HWPUNIT입니다(HWPX `sameGap`).
- HWP5에서 같지 않은 너비는 (너비, 간격) 쌍으로 씁니다 [추정: 스펙 표는 너비 배열만 적지만 HWPX 표본의 단별 간격과 기존 읽기 코드가 쌍을 전제합니다. 한글 뷰어로 열어 확인할 것].
  `hwp5/writer.py`의 HWPX→HWP 변환도 이제 쌍으로 씁니다(전에는 너비만).
- HWPX `colPr`의 자식 순서는 `colSz`… 다음 `colLine` [추정: 시험 파일에 구분선이 있는 표본이 없음].

### 편집기

- 쪽 도구줄 "다단 설정", 오른쪽 메뉴 "다단 설정…". 대화상자(`#columns-dialog`): 종류, 단 개수(1–20), 방향, 단 너비 동일하게(끄면 단마다 너비·간격 mm, 본문 너비에 맞춰 상대값으로
  저장), 간격, 구분선(종류/굵기/색), 적용 범위: **현재 다단**(캐럿 위치에서 유효한 `cold`를 그 자리에서), **새 다단으로**(캐럿 문단 앞에 새 `cold`; 글 한가운데이면 문단을 나눔;
  이미 그 문단이 `cold`로 시작하면 그것을 고침), **구역 전체**(첫 `cold`를 고치고 뒤의 것은 지움). 되돌리기 한 단계.
- 단 나누기 Ctrl+Shift+Enter(도구줄 "단 나누기", 메뉴): 캐럿에서 문단을 나누고 뒷 문단에 `columnBreak`. 다단 나누기 Ctrl+Alt+Enter(도구줄 "다단 나누기"):
  지금 단 설정 그대로 새 영역(새 `cold`)을 캐럿에서 시작 — 배분 다단은 이 지점에서 끝나므로 균형을 맞춥니다.

### 조판 (`layout.js`)

- 단 너비는 위 상대값 규칙으로 계산(`columnsOf`), 방향 `RIGHT`이면 단 순서를 뒤집습니다(첫 단이 오른쪽). `MIRROR`(맞쪽)은 왼쪽부터와 같게 그립니다.
- 새 단 정의는 같은 모양이어도 새 영역을 시작합니다(영역 위아래로 쌓임, 구분선은 영역마다). 영역 안에서 쪽이 넘어가면 단은 처음 단부터 다시 채웁니다.
- 배분 다단(`balanceRegion`): 영역의 **마지막 쪽** 줄들을 단마다 높이가 같도록(줄을 나누지 않는 가장 작은 높이, 이분 탐색) 다시 놓습니다. 영역이 끝날 때(다음
  `cold`, 구역 끝, 문서 끝)에만 하고, 단 나누기가 있거나 줄이 아닌 것(표·개체)이 있거나 영역이 모두 저장된 위치로 놓였으면(한글이 이미 균형 맞춘 모양) 건드리지 않습니다.
  [추정] 한글의 정확한 균형 규칙(고아/과부 줄, 문단 앞뒤 간격)은 표본이 없어 확인하지 못했습니다.
- 평행 다단: 단 나누기는 같은 줄 높이에서 다음 단으로, 마지막 단 뒤에는 새 줄(가장 긴 단 아래)에서 첫 단으로 갑니다. 단이 차서 넘기는 건 일반 다단과 같게 다음 단으로 갑니다
  [추정: 한글 평행 다단은 단마다 독립이라 다를 수 있음].
- 저장된 줄 위치(vpos 스냅)는 그대로 씁니다. 영역이 다단이 아닌 줄과 같은 쪽에 쌓이는 것은 `regionTop`으로 맞춥니다.

### 한계

- 문단은 시작하는 단의 너비로 배치합니다. 너비가 다른 단 사이로 옮겨지는 줄(배분 다단 균형, 단 너비가 다른 영역에서의 넘김)은 다시 감싸지 않습니다.
- 배분 균형은 줄만(표·개체·각주가 있는 영역은 균형 없음), 맞쪽(MIRROR)은 방향을 바꾸지 않습니다.
- 대화상자는 단 20개까지, 단 하나의 너비가 약 1.8 mm 미만이면 거부합니다. 파일은 255개까지 읽습니다.
- 시험: `tests/test_editor_columns.py`(서버, 두 형식: 새/바뀐 정의·상대 너비 왕복·바이트 동일·줄 캐시·잘못된 값·표 안 거부·HWPX→.hwp·단 나누기),
  `tests/test_editor_columns_e2e.py`(Chrome: 대화상자 세 범위, 같지 않은 너비 위치, 배분 균형, 단 나누기·다단 나누기 키, 오른쪽 방향, 표본의 상대 너비).

## 수식 (equation)

두 어댑터가 읽던 수식(`kind: 'equation'`)을 편집기에서 그리고, 넣고, 고칩니다. 서버 쪽은 `app/equations.py`,
브라우저 쪽은 `static/js/eqlayout.js`(스크립트 해석·조판, DOM 없음)와 `static/js/equation.js`(대화상자·선택·키).

### 모델

항목은 개체 공통 필드(`inline`, `width`, `height`, `pos`, `outMargin`)에 `eq`가 더해진 모양입니다.

```
eq: {script, size (HWPUNIT, 1000 = 10pt), color "#RRGGBB", lineMode "CHAR"|"LINE", baseLine 0..100 (%), version, font}
```

* HWPX: `hp:equation`의 version/baseLine/textColor/baseUnit/lineMode/font 속성, `hp:script`, 상자는 `hp:sz`. [관찰: hwpxlib SimpleEquation]
* HWP5: `eqed` CTRL_HEADER(개체 공통, 상자는 16..24바이트)와 `HWPTAG_EQEDIT`: 속성(비트 0 = 줄 모드), 스크립트(WORD 길이 + WCHAR),
  글자 크기 DWORD, 색 COLORREF, 기준선 short, 0인 WORD, 버전 문자열, 글꼴 문자열. [스펙 표 104/105 + 관찰: hwplib basic_수식.hwp,
  글꼴 문자열이 빈 파일도 있다] 알 수 없는 속성 비트와 문자열 뒤의 바이트는 수정할 때 그대로 둔다.
* 새 수식은 새 컨트롤 규약(`tmp`/`created`/`~tmp`)으로 글자처럼 취급하는 개체로만 넣는다. HWP5는 라이브러리 쓰기 모듈의
  `SectionWriter.equation`을 그대로 써서 HWPX 요소에서 레코드를 만든다.
* 아는 수식의 `eq`·`width`·`height`가 내보낸 값과 다르면 그 부분만 고친다(HWPX: 속성·`hp:script`·`hp:sz`, HWP5: EQEDIT 데이터·
  CTRL_HEADER 크기). 같으면 손대지 않아 바이트까지 같다. 고친 문단은 저장된 줄 배치를 버린다. 배치 필드(`pos`, `outMargin`,
  `inline`)는 수식에서 편집하지 않는다.
* 서버 검사: 스크립트는 문자열(2만 자 이하, XML에 못 쓰는 제어 문자·서로게이트 금지), 크기 1~200pt, 색 `#RRGGBB`, 줄 모드, 기준선 0~100,
  상자 1~0xFFFFFF, 새 수식은 `inline: true`. 어긋나면 400.

### 스크립트 해석 (`eqlayout.js`)

문법 출처: 한컴 공개 문서 「한글 문서 파일 형식 - 수식」 revision 1.3(cdn.hancom.com/link/docs/한글문서파일형식_수식_revision1.3.pdf)과
샘플의 스크립트. 문서에 있는 것: `{}` 묶음, `~` 빈칸, `` ` `` 1/4 빈칸, `"…"` 낱말 묶음, `#` 줄 바꿈, `&` 칸 맞춤, `rm`/`it`/`bold`,
기본 함수(sin cos … 로만체, 앞 글자를 띄우면 이탤릭), `over atop sqrt root..of ^ _ sup sub`, `int oint sum prod union inter lim` +
`from…to`/`_ ^`, `left…right`, `matrix pmatrix bmatrix dmatrix`, `pile lpile rpile cases eqalign`, `bigg`, `not`, `rel buildrel`,
`choose binom`, 글자 장식(hat check tilde acute grave dot ddot bar vec dyad arch under), `color {R,G,B}`, 그리스 문자(대소문자
구분), 연산·관계·화살표 기호. 알 수 없는 낱말은 이탤릭 글자로, 해석이 막히면 그 글자를 건너뛰어 항상 무언가 그린다(예외를 던지지 않는다).

* [추정] 항은 빈칸으로 가른다. `over`의 분자는 앞쪽의 빈칸 없이 이어진 낱말들, 분모는 뒤쪽의 같은 묶음이다(`x+1 over y`는 (x+1)/y).
  묶음 없는 첨자 인수는 빈칸·`{`·명령어 앞까지 이어진다(`x^2+1`은 2+1이 위 첨자).
* [관찰] 한글이 저장한 `(a+b) ^{2} = a ^{2} + 2ab+b ^{2}`(10pt)의 상자는 1.01 x 0.116 pt-em 정도(너비 10105, 높이 1163, 기준선 89 %)이고
  우리 조판은 거의 같은 크기를 낸다. 나머지 크기(분수 간격, 첨자 크기 0.62, 행렬 간격 등)는 [추정]이다. 큰 기호(∑ ∏ ∫ ∪ ∩ 괄호 근호)는
  글꼴 글리프 대신 SVG 경로로 그려 글꼴과 상관없이 같은 모양이 나온다.
* 그리기: 저장된 상자의 기준선 비율(`baseLine`)에 글을 맞춰 자연 크기로 그린다(저장된 너비에 맞춰 늘이지 않는다). 새 수식이나
  고친 수식은 조판이 잰 너비·높이·기준선으로 저장한다. 글줄 안에서는 수식의 기준선이 글줄 기준선에 놓이고 줄 높이에 반영된다
  (`layout.js` `objectBase`).

### 명령 범위와 조판 (2차: 한글 수식 편집기에 가깝게)

출처: 위 한컴 공개 문서(1.2 기본 명령어, 1.2.4 기호 종류)가 명령 목록이다. 기호 표는 그림이라 이름만 글자로 나오므로 이름에 붙인 글리프는
유니코드 짝을 고른 것이다([추정], 특히 att hund thou well base benzene lslant rslant xor diamond). 문서에 없는 것은 EQN 관례를 따랐고 [추정]으로 적는다.

* 명령 표(`eqlayout.js`의 `KNOWN`, 시험 `tests/test_equation_layout_node.py`의 `COMMANDS`): 분수 `over atop choose binom`, 근호 `sqrt root..of`,
  첨자 `^ _ sup sub lsub lsup`(모든 조합), 큰 연산자 `sum prod coprod union inter int oint dint tint odint otint` + `from..to`/`_ ^`/`small`(`SMALLUNION`처럼 붙여 써도 됨),
  `lim Lim`(+ [추정] `max min det gcd Pr`도 아래 첨자를 아래에), `left..right`(괄호 종류 `( ) [ ] { } | lline rline ldline rdline lceil rceil lfloor rfloor langle rangle < > / \\ none`,
  자동 크기), `bigg`(뒤의 괄호를 그만큼 크게. [스펙] 문서에는 BIGG만 있고 [관찰] 뷰어는 `big`을 그냥 글자로 그려 `big`은 명령에서 뺐다), `matrix pmatrix bmatrix dmatrix`(+`col lcol rcol`로 칸 단위 입력), `cases pile lpile rpile eqalign ladder sladder longdiv`,
  장식 `hat check tilde acute grave dot ddot bar vec dyad arch under`, `rm it bold`, `~ ` ` ` `"…"`, `# &`, `not`, `rel buildrel`, `color {R,G,B}`, `scale`(무시).
  그리스 문자 24 + 변형 8(`vartheta varpi varsigma varupsilon varphi varepsilon` [스펙] + `varrho varkappa` [추정]), 관계·화살표·집합·기타 기호는 문서의 이름을 모두 넣었다.
* 대소문자: [스펙] `lim`과 `Lim`은 구별한다. [관찰/스펙 표] `larrow ←`와 `LARROW ⇐`, `Alpha Α`와 `alpha α`처럼 표에 대소문자 두 형태가 따로 있는 것만 구별한다.
  [추정] 나머지 명령(`SUM = sum`, `LEFT`, `MATRIX`, `LEQ`)은 대소문자를 가리지 않고, 모두 대문자 `ALPHA`는 대문자 그리스로 읽는다(한글이 어떻게 읽는지는 확인하지 못했다).
  함수(sin cos tan … det max min)는 항상 로만체, 앞 글자를 띄우면(`s in`) 이탤릭 낱말이 된다.
* [추정] 새로 넣은 형태: 프라임 `f'`·`f''`(위 첨자 ′), (`overbrace`·`underbrace`는 뷰어가 모르는 이름이라 뺐다: 아래 "수식 뷰어 확인 2"), `matrix {col {a # b} lcol {c # d}}`의 열 쓰기, `lsub/lsup`은
  `x lsub y`(앞 항의 왼쪽), `right }`는 닫는 `}`가 하나 더 남을 때만 괄호로 읽는다.
* 괄호는 글줄 하나 높이까지는 글꼴 글리프, 그보다 크면 경로로 그린다(글꼴에 큰 괄호가 없다). 큰 기호(∑ ∏ ∫ ∪ ∩ 근호)와 장식(hat/tilde/arch는 긴 항에서 넓어진다)도 경로.
* 글자 너비는 Times 너비표를 `eqlayout.js`에 고정해 두었다(글꼴이 없는 컴퓨터에서도 저장되는 상자 크기가 같다). 그림은 시스템 글꼴.
* 나쁜 스크립트: `layoutEquation`은 예외를 던지지 않는다. 해석·조판이 실패하면(3000단 중첩 등) 빨간 점선 "수식 오류" 상자를 그리고 `error`를 돌려준다. 저장되는 스크립트는 입력한 그대로다.
  `checkScript`는 짝 없는 `{ }`, `left`/`right`, 닫히지 않은 따옴표를 위치와 함께 알려 준다.

크기 비교(한글이 저장한 상자 = 정답, 표본에 수식이 둘뿐이다): 시험 `test_boxes_match_the_equations_hancom_saved`(너비 6 %, 높이 3 %, 기준선 3점 이내).

| 표본 (스크립트, 글자 크기) | 항목 | 한글 | 이전 조판 | 지금 |
| --- | --- | --- | --- | --- |
| basic_수식.hwp (`(a+b) ^{2} =a ^{2} +2ab+b ^{2}`, 10pt) | 너비 | 10105 | 9460 (-6.4 %) | 10125 (+0.2 %) |
|  | 높이 / 기준선 | 1163 / 89 % | 1166 / 89 % | 1166 (+0.3 %) / 89 % |
| reader_writer_SimpleEquation.hwpx (`{"123"} over {123 sqrt {3466}} sum _{34} ^{12}`, 11pt) | 너비 | 3825 | 5918 (+54.7 %) | 3912 (+2.3 %) |
|  | 높이 / 기준선 | 3311 / 61 % | 2820 (-14.8 %) / 61 % | 3302 (-0.3 %) / 59 % |

* 이전 값은 같은 너비표로 이전 조판을 돌린 것이다. 첫 표본은 연산자 좌우 간격(`PARAMS.binPad .3`, `relPad .37`)으로 맞췄다([추정], 연산자 4개 8면에 약 0.095 em씩).
  둘째 표본은 분수 안의 글자가 본문보다 작아야 너비가 맞는다(`fracK 0.55`), 큰 합 기호는 높이 1.5 em·너비 0.9 em, 한계 글자 0.7배, 간격 0.1 em으로 맞췄다. [추정] 이 값들은 표본 한 개에 맞춘 것이라
  `PARAMS` 하나(상수 표)를 고치면 되고, 한글 뷰어에서 모양을 확인해야 한다. 분수 크기 0.55는 가장 불확실하다(숫자 너비가 다른 글꼴일 가능성도 있다).

#### eqfix3: 뷰어 확대 그림에 맞춘 상수 (위 표의 `fracK .55`, `binPad .3`, `relPad .37`을 대체)

* [관찰] 뷰어 3배 확대(g2): `(a/b)`의 a·b와 `a+b / a-b`는 `[x]`의 x와 같은 크기다. `a+b` 너비 97 px = 2.2 em(44 px/em)이라 `fracK 1.0`. 분수 속 분수는 [추정] 같은 1.0을 겹쳐 쓴다(뷰어 확인 필요, `g5_nest`).
* [관찰] pmatrix/bmatrix/dmatrix의 `1 2 3`은 칸 간격 35 px에 숫자 폭 20 px, 곧 빈틈 약 0.35 em: `colGap 0.9 -> 0.35`. `cases`는 두 칸 사이가 32 px = 0.8 em: 따로 `casesGap 0.8`(전엔 0.5 em 고정).
* [관찰] 한글의 `=`·`+`·`>=`는 폭 0.78 em(9배 확대에서 100 px/130 px)이고 좌우에 TeX 같은 0.28(관계)/0.22(이항) em가 붙는다. 우리 Times의 `=`는 0.56 em라 빈틈만 커 보였다.
  그래서 `relPad .28`, `binPad .22`, 그리고 한 글자 `= + - < > >= <= != ~= ==`는 가로로 늘려 `opW 0.78`을 채운다(최대 1.45배). 한글이 저장한 `(a+b)^2=a^2+2ab+b^2` 상자(10105)는 이 값으로 10329(+2.2 %)이고, 빈틈만 줄였을 때는 8885(-12 %)였다.
* [관찰] `left lceil w right rceil`: 뷰어는 한 줄 높이 본문 옆에서 작은 모서리 표시(약 0.5 em, 위쪽만)를 그린다: `cornerH 0.5`. lfloor/rfloor는 같은 코드라 [추정] 아래쪽에 같은 크기. 본문이 더 크면 전체 높이 경로.
* [관찰: 뷰어 재확인] 한글 표본 `{"123"} over {123 sqrt {3466}} sum _{34} ^{12}`(Equation Version 60)의 저장 너비는 3825지만, 뷰어도 분수를 제 크기로 그려
  잉크 너비가 약 6200(저장 상자의 1.7배)이다. 저장 상자는 옛 수식 조판의 값이라 정답이 아니다. 우리는 6105(-1.5 %). 시험은 이 표본만 뷰어 너비(8 % 이내)와 비교한다.
  분수 속 분수(`g5_nest`)도 뷰어에서 같은 1.0 크기로 겹쳐 그려진다[관찰].
* 저장된 크기: 기존 수식은 파일의 너비·높이·기준선으로 글줄 배치를 하고(`layout.js`), 그림만 우리 조판을 자연 크기로 그린다. 스크립트나 크기를 고쳤을 때만 새로 잰 상자를 쓴다. 열기만 한 수식의 상자는 바뀌지 않는다.

### 편집기

* `수식` 대화상자: Ctrl+N, M(쪽 구성 연쇄 키 뒤), 도구 모음 단추, 오른쪽 단추 메뉴(수식 넣기/편집), 선택한 수식에서 Enter·Alt+Enter·더블클릭·`개체 속성`.
* 팔레트(`eqpalette.js`): 구조 / 괄호 / 연산자 / 관계 / 화살표 / 그리스 / 장식 / 행렬 여덟 묶음의 탭. 단추를 누르면 캐럿 위치에 틀이 들어가고 캐럿은 첫 빈 `{}` 안에 놓인다.
  스크립트 칸에서 Tab은 캐럿 뒤의 다음 빈 `{}`로 간다(없으면 기본 동작). 모든 틀은 시험이 해석한다.
* 스크립트 칸 뒤의 겹친 층이 짝 없는 괄호·`left/right`·따옴표를 붉게 표시하고, 칸 수와 함께 문구를 보인다(저장은 막지 않는다). 실시간 미리 보기, 그릴 수 없는 스크립트는 오류 상자.
* 최근 수식 20개(`localStorage` `opendocs-hwp.equation-history`, 저장소가 없거나 깨져도 빈 목록), `스크립트 복사`(clipboard, 안 되면 `execCommand`).
* 글자 크기(pt), 글자 색, 기준선(%), 글꼴 이름을 고친다. 스크립트나 크기를 바꾸면 상자(너비·높이·기준선)를 다시 재고(기준선을 직접 고쳤으면 그 값), 글꼴·색·기준선만 바꾸면 상자는 그대로다.
  저장은 기존 규칙(바뀐 필드만 쓴다): HWPX `hp:equation`의 `font`·`textColor`·`baseLine`·`baseUnit`, HWP `HWPTAG_EQEDIT`의 글꼴 문자열·COLORREF·기준선·크기.
  HWPX와 HWP 사이의 "다른 이름으로 저장"은 이 필드들을 그대로 가져간다(시험이 표본으로 확인).
* 클릭하면 수식이 선택(테두리만, 크기 조절 손잡이는 없음)되고 Delete, 복사, 되돌리기가 그림과 같이 동작한다.
* 시험: `tests/test_equation_layout_node.py`(node, 브라우저 없이: 명령 표 전부의 해석과 상자 크기 관계, 그리스·관계·화살표·함수, 대소문자, 나쁜 스크립트, 팔레트 틀, 표본 크기 비교),
  `tests/test_equation_commands_server.py`(두 형식: 모든 명령 스크립트 저장·읽기 동일, 필드 하나만 고치기, 표본 편집과 형식 변환, 잘못된 값 400),
  `tests/test_editor_equations_e2e.py`(Chrome: 팔레트 묶음·틀·Tab, 짝 없는 괄호 표시와 그대로 저장, 오류 상자, 최근 수식·복사, 글꼴·색·기준선 고치기 저장).
* 한계: `ladder/sladder/longdiv`는 표 모양의 근사(실제 사다리·나눗셈 선은 없다), `scale`은 무시, 한 낱말 9자 규칙은 적용하지 않는다. 줄 모드(LINE)의 그리기 차이, 수식 번호/캡션 편집, 떠 있는 수식의 위치 편집은 하지 않는다.
  한글 뷰어와 크기·간격이 조금 다를 수 있다.

## 스타일(F6)과 테두리/배경

`src/opendocs_hwp/app/styles.py`(서버), `static/js/styles.js`·`borders.js`·`parabox.js`·`dlgkit.js`(편집기). [스펙] = 공개 스펙, [관찰] = 샘플/한글 동작, [추정] = 확인하지 못한 가정.

### 모델과 규약

* `doc.styles` = `[{id, name, engName, type PARA|CHAR, next, paraShape, charShape, deleted?}]`, `id == 인덱스`. 지운 스타일은 클라이언트 목록에 `deleted:true`로 남는다.
* 저장 시 서버가 HWPX `hh:styles`(itemCnt)와 HWP5 DocInfo STYLE 레코드(ID_MAPPINGS 14번 칸)를 덧붙이거나 고친다. 건드리지 않은 스타일은 바이트가 그대로다.
* 이름은 비어 있지 않고 중복 없이 60자 이하, 스타일은 최대 250개(HWP5 스타일 번호가 1바이트). 0번은 지울 수 없다. 잘못된 값은 400.
* 스타일 편집은 문단/글자 모양을 새로 덧붙인다(기존 모양은 그대로).
* 저장 계획은 멱등이다: 적용 시점에 문서에서 옛 값을 다시 읽으므로 저장이 실패해도 상태가 어긋나지 않는다.

### 스타일을 고치면 문단이 따라가는가

문단 스타일의 모양을 고치면 그 스타일을 쓰는 문단이 따라간다. 단 직접 서식을 준 부분은 건드리지 않는다:
문단은 `ps`가 옛 스타일의 문단 모양과 같을 때, 런은 `cs`가 옛 글자 모양과 같을 때만 새 모양으로 바뀐다.
글자 스타일은 런마다 저장되지 않으므로(문단 스타일의 글자 모양만 쓰임) 고치면 표만 바뀐다.

### 스타일 삭제

지우려면 대체 스타일을 골라야 한다. 저장 때 서버가 스타일을 제거하고 모든 문단(본문, 표 셀, 머리말 등)의 `styleIDRef`(HWPX) 또는
PARA_HEADER의 스타일 바이트(HWP5, 오프셋 10)를 다시 매기고 `next`도 맞춘다. 응답에 `styleMap`(옛 id → 새 id)이 오면
편집기는 문서를 다시 읽는다(되돌리기 기록이 지워진다).

### 문단 테두리/배경

* 문단 모양 필드: `borderFill`, `borderOffset [좌,우,위,아래]`(HWPUNIT), `borderConnect`.
* [스펙] HWP5 PARA_SHAPE: 테두리/배경 ID u16 오프셋 32, 간격 4×i16 오프셋 34..42, 연결 = attr1 bit 28. HWPX `hh:border borderFillIDRef offsetLeft/Right/Top/Bottom connect`.
* 연결이 켜져 있고 설정이 같은 이웃 문단은 하나의 상자로 합친다. 상자는 쪽마다 그리므로 쪽을 넘으면 쪽 경계에서 끊겼다 이어진다.
* [추정] 상자는 본문 폭에서 간격만큼 바깥으로 넓어지고, 새로 배치하는 문단은 위/아래 간격을 앞뒤 여백에 더한다(저장된 줄 배치는 그대로).

### 글자 테두리/음영

글자 모양 `borderFill`(HWP5 CHAR_SHAPE 오프셋 68, HWPX `charPr@borderFillIDRef`)과 `shade`. 같은 모양이 이어진 글자를 하나의 상자로 그린다.

### 쪽 테두리/배경

* `sections[k].pageBorder = {BOTH|EVEN|ODD: {borderFill, textBorder PAPER|CONTENT, headerInside, footerInside, fillArea PAPER|PAGE|BORDER, offset[4]}}`.
* [스펙] HWP5 PAGE_BORDER_FILL 3개(양쪽, 짝수, 홀수 순)가 `secd` 아래에 온다. attr bit0 종이 기준, bit1 머리말 포함, bit2 꼬리말 포함, bit3-4 채움 영역. HWPX는 `hp:pageBorderFill`.
* 대화상자에서 "양쪽"은 세 항목을 모두 쓰고, 홀수/짝수는 해당 항목만 쓴다. 조판은 홀수/짝수 항목이 보이면 그것을, 아니면 양쪽을 쓴다.
* [추정] "첫 쪽 포함 여부"는 파일 형식에 없다. 구역 첫 문단 앞에 `pageHiding {border, fill}`을 넣어 구현한다. 기존 감추기를 존중한다.

### 시험

`tests/test_editor_styles.py`(서버: 바이트 동일, 추가, 편집, 삭제와 재번호, 거절 값, 문단/글자/쪽 테두리, 두 형식),
`tests/test_editor_styles_e2e.py`(Chrome: 스타일/문단 테두리/글자 테두리/쪽 테두리 대화상자).

### 한계

* 그라데이션/그림 채움, 대각선은 편집하지 못한다(있으면 보존).
* HWP5 문서에 PAGE_BORDER_FILL이 없으면 항목 세 개를 모두 새로 쓴다.
* 글자 스타일은 런 단위로 저장되지 않는다. 스타일 삭제는 되돌리기 기록을 지운다.
* 문단 상자 geometry와 첫 쪽 제외는 [추정]이라 한글에서의 모양이 조금 다를 수 있다.

## 하이퍼링크·책갈피·누름틀·숨은 설명·문자표·날짜

서버는 `app/marks.py`, 화면은 `js/marks.js`(편집기 메서드와 대화상자)와 `js/charmap.js`(문자표·날짜 형식 자료). 도구 모음 "넣기" 줄
(`#in-link` 등)과 단축키 Ctrl+K 다음 H(하이퍼링크)/B(책갈피)/E(누름틀)/D(날짜·시간), Ctrl+N 다음 H(숨은 설명), Ctrl+F10(문자표).

### 모델과 새 컨트롤

새 컨트롤 규약(`tmp`/`created`)을 그대로 따릅니다.

* `fieldBegin {fieldType: "HYPERLINK", target, name}` 또는 `{fieldType: "CLICK_HERE", guide, memo, name, dirty}`와 같은 문단 뒤쪽의
  `fieldEnd {begin: <fieldBegin의 tmp>}`. 둘 사이의 글이 링크/누름틀 내용입니다. 시작 없는 끝, 끝 없는 시작, 시작보다 앞선 끝, 다른 종류는 400.
* `bookmark {name}`(점 책갈피), `comment {lists: [{paragraphs}]}`(숨은 설명; 안에 다른 숨은 설명은 못 둡니다).
* 있는 컨트롤은 어댑터가 내보내는 같은 이름으로 고칩니다: 하이퍼링크 `target`, 누름틀 `guide`/`memo`/`name`(`dirty`는 false → true만),
  책갈피 `name`. 파일과 다를 때만 command 문자열을 다시 쓰므로 안 고친 저장은 바이트 그대로이고, 그 밖의 필드(`dirty`를 하이퍼링크에
  붙이는 것 등)는 `EditError`(400)입니다. 숨은 설명 안의 문단은 다른 목록처럼 `lists`로 고칩니다.
* 검사: 책갈피 이름 1–255자, 제어 문자·앞뒤 빈칸·`;`·`\`·`|` 금지, 문서 안에서 유일(새로 만들거나 바꾼 것만 검사). 링크 대상 1–2000자,
  `#책갈피`, `mailto:주소`(@ 필요), http/https/ftp 주소, 스킴 없는 주소(`www.daum.net`)만 허용하고 `javascript:` `data:` `file:` 같은 스킴은 거부.
  누름틀 안내문·메모 0–1000자, 이름 0–255자.

### 형식

* [관찰] HWPX 하이퍼링크는 `hp:ctrl/hp:fieldBegin type="HYPERLINK" editable="0" dirty="0" fieldid="627600491"`(매개변수 `Prop` 0, `Command`,
  `Path`, `Category`, `TargetType`, `DocOpenType`)와 `hp:ctrl/hp:fieldEnd beginIDRef fieldid`. 링크 글은 시작을 담은 런과 다른 런이고 그 글자 모양이
  **글자색 #0000FF, 아래 밑줄(BOTTOM, 색 #0000FF)**입니다(`error_20240919_테스트문서.hwpx`의 charPr 7). 편집기는 같은 모양을
  글자 모양 표에 새로 덧붙입니다(`derive`). 시작/끝 표지의 글자 모양은 링크 앞 글자의 것.
* [관찰] command는 `<대상>;1;0;0;` 꼴(시험 파일 `…;1;0;1;`, 옛 파일 `www.daum.net|-;1;0;0`). 대상의 `\`, `:`, `?`는 `\`로 이스케이프합니다
  (`http\://host/a\?b=c`). `;`도 이스케이프하는 것은 [추정]. 편집기는 `;1;0;0;`을 쓰고 고칠 때는 파일의 `;…` 꼬리를 보존합니다.
* [추정] 전자 메일은 `mailto\:주소`, 문서 안 책갈피는 `#이름`으로 쓰고 Category를 `HWPHYPERLINK_TYPE_EMAIL` / `HWPHYPERLINK_TYPE_BOOKMARK`로 했습니다
  (시험 파일에 두 종류는 없어 한글이 쓰는 값과 다를 수 있습니다. 읽을 때는 접두 `#`·`mailto:`로 구분하고 Category는 보지 않습니다).
* [스펙] HWP 5.0 필드는 CTRL_HEADER(ctrl id `%hlk`/`%clk`, 속성, 기타 속성 1바이트, command, 문서 내 id)와 이름을 담은 CTRL_DATA, 필드 끝은
  CTRL_HEADER 없는 인라인 컨트롤(코드 4). 새 필드는 `hwp5/writer.py`의 `field_begin`/`field_end`와 같은 바이트를 쓰고(누름틀 속성 1·기타 속성 9,
  하이퍼링크 0), 문서 내 id는 파일에서 가장 큰 필드 id + 1부터 셉니다. HWPX → .hwp 변환은 writer가 같은 HWPX 요소를 읽어 처리합니다(시험).
* [스펙] 책갈피 `bokm`은 CTRL_HEADER(ctrl id만)와 이름 CTRL_DATA(항목 0x4000), 숨은 설명 `tcmt`는 ctrl id만 있는 CTRL_HEADER와 LIST_HEADER +
  문단들(코드 15). HWPX는 `hp:bookmark name`, `hp:hiddenComment/hp:subList`([추정]: 시험 파일에 HWPX 책갈피·숨은 설명이 없음).
* [관찰] 누름틀 command는 `Clickhere:set:<길이>:Direction:wstring:<n>:<안내문> HelpState:wstring:<m>:<메모> ` + 빈칸 하나, `<길이>`는 `Direction…`
  부터 끝 빈칸까지의 글자 수. 새 누름틀의 안내문 글자 모양은 빨강 기울임(문서 글자 모양 표에 덧붙임).

### 편집기

* 하이퍼링크: 글을 고른 채(한 문단 안, 글만) 또는 캐럿 자리에 표시할 글을 쓰고 넣습니다. 캐럿이 링크 안이면 같은 대화상자가 "고치기"이고
  "링크 지우기"는 글을 남기고 링크 표지만 지웁니다(링크 모양은 링크 앞 글의 모양으로 되돌림). Ctrl(Mac은 ⌘)+클릭은 http/https/mailto를
  새 탭으로 열고(`window.open`, noopener) `#책갈피`는 캐럿을 옮깁니다. 위에 마우스를 올리면 대상을 보여 줍니다(`#link-tip`).
  링크 끝 바로 뒤에 치는 글은 링크 모양을 잇지 않습니다(`typingShape` → `linkOutsideShape`).
* 책갈피: 캐럿(고른 글이 있으면 그 시작)에 점 책갈피. 목록에서 이동(두 번 눌러도 됨)/이름 바꾸기/지우기. 같은 이름은 거부.
* 누름틀: 안내문을 고른 채로 만들어(바로 치면 내용이 되고 `dirty`) 저장합니다. 누름틀 안이면 "누름틀 고치기"가 되어 안 건드린 누름틀은 안내문 글도
  함께 바꿉니다. 숨은 설명: 글 상자(줄 = 문단)로 넣고 고치며, 캐럿이 컨트롤 바로 앞뒤에 있으면 고치기가 됩니다.
* 조판 부호 단추: 책갈피(이름), 숨은 설명, 하이퍼링크·누름틀의 시작/끝에 작은 이름표를 쪽 위에 덧그립니다(`markOverlay`; 배치는 바뀌지 않음).
* 문자표: 기호, 도형, 원/괄호 문자, 로마 숫자, 화살표, 수학 기호, 단위, 그리스 문자, 라틴 확장, 한글 자모(호환·낱자), 일본어, 괘선, 한자 일부,
  화폐, 문장 부호와 "최근 사용한 문자"(이 브라우저의 `localStorage`에만 저장). 누르면 아래 칸에 쌓이고 넣기 또는 두 번 누름으로 캐럿에 넣습니다.
* 날짜/시간: 지금 시각을 15가지 모양(예: `2026년 12월 3일 목요일`, `2026-12-03`, `오후 3:05`)으로 보여 주고 고른 모양의 글을 넣습니다.
  날짜 코드(자동으로 바뀌는 필드)가 아니라 보통 글입니다.
* 오른쪽 단추 메뉴: 링크 안에서 하이퍼링크 열기/고치기/지우기, 누름틀 안에서 누름틀 고치기, 숨은 설명 옆에서 고치기/지우기(`marksContext`).

### 한계

* 블록 책갈피(`%bmk` 필드)는 만들지 않습니다. 선택 영역이 있어도 점 책갈피 하나입니다. 기존 파일의 블록 책갈피는 그대로 둡니다.
* 하이퍼링크는 한 문단 안의 글에만 만들 수 있습니다(표·그림이 섞인 선택은 거부). "문서 안 책갈피" 링크는 `#이름`만 쓰고 다른 문서·쪽 링크는 못 만듭니다.
* 링크·누름틀의 시작이나 끝만 지우는 선택 삭제는 막지 않아 짝이 맞지 않는 표지가 남을 수 있습니다(Backspace/Delete는 막음).
* 숨은 설명의 글을 고치면 한 가지 글자 모양(첫 글자의 것)으로 다시 씁니다. 안에 표 같은 컨트롤을 넣지 못합니다.
* 한글 뷰어에서 하이퍼링크 Category/TargetType, 메일·책갈피 링크의 command, HWPX 책갈피·숨은 설명 표시는 아직 확인하지 않았습니다.
* 시험: `tests/test_editor_marks.py`(서버: 새 표지·고치기·거부·HWPX/HWP 바이트·변환), `tests/test_editor_marks_samples.py`(시험 파일의 하이퍼링크·책갈피·
  숨은 설명·누름틀 고치기), `tests/test_editor_marks_e2e.py`(Chrome: 대화상자, 단축키, Ctrl+클릭, 마우스 올림, 조판 부호, 오른쪽 단추 메뉴).

## 개체 2차: 자르기, 회전·뒤집기, 캡션, 쌓임 순서, 다른 목록 안의 개체

모델 필드 (그림·도형): `angle`(0..359), `flipH`, `flipV`, `cur`(회전 전 크기), 그림은 `m`(합성 행렬)·`orig`·`crop`([l,t,r,b], imgDim 단위)·`imgDim`, 도형은 행렬이 `shape.m`. 서버는 내보낼 때의 기준(`obj_base`, `pic_base`, `cap_base`)과 다른 필드만 쓴다. 바뀐 게 없으면 바이트가 같다.

- 자르기 [관찰: basic_그림.hwp]: `crop`은 그림의 일부를 개체 상자에 늘려 보인다. 자르면 상자가 줄어 배율이 유지된다. HWPX `imgClip`, HWP5 그림 레코드 44..60.
- 회전 [관찰]: `width`/`height`는 회전한 뒤의 바깥 상자다. `curSz`가 회전 전 크기이고, 중심은 `curSz`의 가운데. 행렬은 M = trans·sca·rot. 회전 방향(시계 방향), 뒤집기가 플래그와 행렬에 모두 들어간다는 것, 행렬 순서는 [추정]이라 뷰어 확인이 필요하다. HWP5: SHAPE_COMPONENT base+28 뒤집기, +32 각도, +34/+38 중심, +44 trans, +92 sca, +140 rot.
- 회전한 개체는 크기를 바꿀 수 없고, 회전과 크기 변경을 한 번에 하면 거절한다 (상자 크기가 `rot_bbox`와 같은 변경은 허용).
- 캡션: `item.caption = {side,width,gap,list}`, `item.lists[list] = {caption:true,...}`가 항상 마지막. HWPX `hp:caption`(outMargin 뒤), HWP5는 CTRL_HEADER 아래 LIST_HEADER 30바이트(방향 비트 0-1: LEFT, RIGHT, TOP, BOTTOM). 문단은 "그림 "/"표 " + autoNum.
- 쌓임 순서: 클라이언트가 z 작업 때 전체를 연번으로 다시 매기고 `zSet:true`를 붙인 것만 서버가 쓴다. layout.js는 (글 뒤로, zOrder) 순서로 그린다.
- 셀·머리말·각주·글상자 안: 글자처럼 취급은 어디서나, 떠 있는 개체는 셀과 머리말에서 된다 (셀 안 떠 있는 개체 둘레 글은 감싸지 않는다).
- 도형: 다각형(polygon)은 서버가 두 형식에 쓴다 (HWPX `hc:pt`, HWP5 `$pol`, 닫힘은 [추정]). 클라이언트 그리기 도구는 아직 없다.
- `.page svg` CSS가 안쪽 svg를 망가뜨려 자르기는 clipPath + `<image>`로 그린다.

한계: 호/곡선/묶기·풀기 없음, 다각형 도구 없음, 회전한 개체는 크기 조절 불가, 묶은 개체 회전 거절.
시험: tests/test_editor_objects2.py (서버, 두 형식, HWPX→.hwp), tests/test_editor_objects2_e2e.py (브라우저).

## 개체 맞춤·배분·크기 같게

`static/js/arrange.js`. 그려진 자리(쪽 좌표)로 계산하고 결과는 개체마다 자기 기준(`home`)에서의 오프셋(왼쪽·위쪽 정렬)으로 되돌려 쓰므로 종이·쪽·단·문단
기준이 섞여도 됩니다. 바꾸는 축의 필드만 씁니다. 개체를 옮기면 글이 다시 흘러 문단 기준 개체가 따라 움직일 수 있어, 새 배치로 최대 두 번 더 맞춘 뒤
되돌리기 한 단계로 남깁니다.

- 맞춤의 기준은 고른 개체 전체의 바깥 상자, 회전한 개체는 회전한 뒤의 바깥 상자입니다. 간격 같게는 양 끝 개체를 두고 사이를 나눕니다(세 개 이상).
- 크기 같게의 기준은 마지막에 누른 개체입니다. 회전한 개체, 크기 고정(`hp:sz protect`) 개체, 크기가 0인 선의 그 방향은 바꾸지 않습니다.
- 여러 쪽에 걸쳐 고른 개체는 쪽마다 따로 맞춥니다(크기 같게는 쪽과 상관없음).
- 글자처럼 취급 개체, 보호된 개체(HWPX `lock="1"`)는 빼고 알립니다. 보호된 개체도 맞춤의 바깥 상자에는 들어갑니다. 다른 개체에 붙은 연결선은 붙은 개체를
  따라갑니다. HWP 5.0의 개체 보호가 저장되는 자리는 확인하지 못해 읽지 않습니다 [추정].

시험: `tests/test_editor_arrange_e2e.py`.

## 표 2차: 표/셀 속성, 끌어서 크기 바꾸기, 표 나누기·붙이기, 계산식·정렬, 글↔표

### 모델과 저장

- 표 항목 필드: 이미 있던 `inline, pos, outMargin, inMargin, pageBreak, repeatHeader` 가운데 이제 **이미 있는 표의 자리·여백·쪽 경계 나눔도** 고칠 수
  있다. 서버는 내보낼 때 `tprop_base[표 키] = tables2.props_snapshot(item)`을 적어 두고, 저장할 때 `props_changes`가 **다른 값만** 검사해 쓴다
  (그림·도형의 `obj_base`와 같은 방식). 바뀐 게 없으면 바이트가 같다. HWPX는 `hp:pos`·`hp:outMargin`·`hp:inMargin`·`tbl@pageBreak`·`tbl@textWrap`,
  HWP5는 CTRL_HEADER(개체 공통 속성: `objects.hwp5_apply_place`)와 TABLE 레코드(안쪽 여백은 10..18바이트, 속성 비트 0-1이 쪽 경계 나눔).
  쪽 경계 나눔 값은 기존 내보내기와 같게 NONE 0 / TABLE 1 / CELL 2 [관찰: 한글이 새 표에 CELL=2를 쓴다]. 한글 대화상자의 "나눔 / 셀 단위로 나눔 / 나누지 않음"이
  TABLE / CELL / NONE에 해당한다는 짝은 [관찰]로 올렸습니다: 아래 "쪽 나눔 어긋남 다섯 가지" 4번(CELL 표가 칸 안에서 잘림).
- 셀 필드: `protect`(셀 보호), `oneLine`(한 줄로 입력), `name`(필드 이름)이 더해졌다. `table_struct`에 들어가므로 바뀌면 그 표의 셀이 다시 쓰인다.
  HWPX는 `hp:tc@protect`, `hp:tc@name`, `hp:subList@lineWrap`(SQUEEZE가 한 줄로 입력). HWP5는 LIST_HEADER 속성 비트 17(셀 보호)과 3-4(줄바꿈 1 = "자간을 조종하여 한 줄을 유지")
  [스펙: 표 65의 줄바꿈 값, 비트 17은 라이브러리 writer/to_hwpx가 쓰는 위치와 같음, [추정]: 한글의 "한 줄로 입력"이 정말 1번 값인지는 뷰어 확인이 필요하다].
  HWP5 셀의 필드 이름은 LIST_HEADER의 38바이트 자리에 0, 또는 0xff와 매개 변수 집합(항목 0x4000)으로 있다 [관찰: hwplib setting-celltext-by-field.hwp]. 이름 말고
  다른 항목이 더 든 집합이면 이름을 바꾸지 않고 `EditError`.
- 테두리/배경(`doc.borderFills[id]`): `diag: {slash, backSlash}`가 더해졌다(대각선 `/`, `\`를 그릴지). 새 항목은 `{id, base, sides{left,right,top,bottom,diagonal}, fill, diag}`이고
  `borderFillWith(base, {sides, fill, diag})`가 같은 것을 찾거나 이어 붙인다. HWPX는 `hh:slash`/`hh:backSlash`의 `type`(NONE/CENTER), HWP5는 BORDER_FILL 속성 비트
  2-4(slash)와 5-7(backslash)에 `010`(가운데 선) [스펙 표 24]. `sides.diagonal`이 대각선의 선 모양. 렌더러(`render.js renderCell`)가 대각선을 그린다.
  그러데이션·그림 배경은 그대로 두며(대화상자에서 읽기 전용), 새 항목은 단색 또는 없음.
- 두 형식 사이 변환(HWPX→.hwp `hwp5/writer.py`, .hwp→.hwpx `hwp5/to_hwpx.py`)은 이 필드를 이미 같은 위치로 옮긴다(시험에서 확인).

### 표/셀 속성 대화상자 (`js/tableprops.js`)

- 셀 블록에서 P, 오른쪽 단추 메뉴 "표/셀 속성…", 표 도구 모음의 "표/셀 속성". 탭: 표(너비·높이, 글자처럼 취급, 본문과의 배치, 세로/가로 위치와 간격, 바깥·안 여백, 쪽 경계에서,
  제목 줄 자동 반복), 셀(너비·높이는 셀 하나일 때만, 안 여백(셀마다 지정), 세로 정렬, 한 줄로 입력, 셀 보호, 제목 셀, 필드 이름), 테두리(위·아래·왼·오른쪽 선 종류·굵기·색,
  블록이 여러 줄/칸이면 안쪽 가로/세로, 대각선 `/` `\` 와 그 모양), 배경(색/없음).
- 바뀐 값만 보냅니다(`editor.applyTableProps(patch)`; 되돌리기 한 번). 안 건드린 칸은 파일의 값이 그대로 남습니다(mm로 줄여 보여 주므로 비교는 보여 준 값과 합니다).
  테두리는 블록 바깥 변에 `top/bottom/left/right`, 블록 안쪽 경계에 `insideH/insideV`를 적용하고, 블록과 맞닿은 이웃 셀의 마주 보는 변도 같이 바꿉니다(`bordered`).
- 너비·높이를 바꾸면 열 너비·줄 높이를 비율로 늘이거나 줄이고(`tables2.scaleTo`), 셀 하나의 너비·높이는 그 셀 오른쪽/아래쪽 경계를 옮기는 것과 같다(열은 이웃과 맞바꿈, 줄은 표 높이 변화).

### 끌어서 크기 바꾸기 (`js/table-resize.js`, `table-ops.js`)

- 셀 경계 3px 안에서 포인터가 `col-resize`/`row-resize`가 되고, 눌러 끌면 안내선을 보여 주다가 놓을 때 한 번(되돌리기 한 번)에 적용한다. 왼쪽·위쪽 바깥 경계는 못 옮긴다.
- 기본: 열 경계는 왼쪽 열이 넓어지고 오른쪽 열이 그만큼 좁아져 표 폭이 그대로(표의 오른쪽 끝 경계는 마지막 열만 넓어짐), 줄 경계는 위쪽 줄만 늘어 표 높이가 바뀐다.
  Shift를 누르면 서로 바뀐다(열: 왼쪽 열만 바뀌고 표 폭이 바뀜 / 줄: 아래 줄과 맞바꿈). 한글의 끌기·Ctrl·Alt 조합을 파일로 확인하지 못해 이 짝은 [추정]이다.
- 키보드(셀 블록에서): Ctrl(macOS는 ⌘)+←→는 블록 오른쪽 경계, ↑↓는 블록 아래쪽 경계를 1 mm(283) 옮긴다(기본 동작과 같음); Alt+방향키는 Shift와 같은 반대 동작; Shift를 더하면 0.1 mm(28). [추정]
- 표는 격자(열 너비 + 줄 높이)로 보므로 합친 셀도 항상 덮은 열 너비의 합·줄 높이의 합과 같다(`tables2.withWidths/withHeights`). 줄 높이는 저장값과 화면에 그려진 값(글 높이 때문에 더 큰 값) 중 큰 쪽에서
  시작하되 경계가 닿는 줄만 바꾼다. 최소 열 너비 200, 최소 줄 높이 282.
- W / H(셀 블록): 블록의 열/줄을 같은 너비/높이로(합계 유지). "줄/칸 개수 정하기"(표 도구 모음, 오른쪽 단추 메뉴)는 끝에서부터 줄·칸을 더하거나 지운다.

### 표 나누기·붙이기

- 표 나누기(Ctrl+N, A): 캐럿(또는 블록 첫) 셀의 줄 위에서 표를 둘로 자르고 아랫부분을 **새 문단의 새 표**(셀은 새 `tmp`, 글 문단은 키를 가진 채 옮김)로 만든다. 세로로 합쳐 걸친 셀이 있으면 거부.
  캡션은 위쪽 표에 남는다. 표 붙이기(Ctrl+N, Z): 바로 아래(빈 문단만 건너뜀) 표를, 칸 수가 같을 때, 위 표의 아래에 새 셀로 붙이고 열 너비는 위 표를 따른다. 아랫표의 문단은 지워진다.
- 서버는 이를 "새 표 컨트롤 + 옮겨진 문단 키"와 "표에 새 셀 + 옮겨진 문단 키"로 이미 받는다(키를 가진 문단은 새로 만들지 않고 옮김). 두 형식에서 확인했다.

### 계산식·정렬 (`tables2.js`)

- 블록 합계/평균/곱(Ctrl+Shift+S/A/P, 도구 모음, 오른쪽 단추 메뉴): 숫자("1,234.5", "-3", "(7)")인 셀만 센다. 여러 줄 블록은 칸마다 블록 아래 줄에, 한 줄 블록은 오른쪽 칸에 결과를 **글로** 넣는다
  (자리가 없으면 거부). **한글의 계산식 필드(`%fmu` 등)는 만들지 않는다.** 결과는 소수 여섯 자리까지 반올림한 보통 글.
- 정렬(대화상자: 기준 칸·오름/내림·숫자/글): 블록의 줄을 기준 칸의 값으로 정렬한다. 내용(문단)만 셀 사이를 옮기고 셀 속성은 그대로. 세로로 합친 셀이나 줄마다 칸 모양이 다르면 거부.
  숫자가 아닌 값은 맨 뒤, 같은 값은 원래 순서(안정 정렬). 글은 `localeCompare('ko')`.

### 문자열 ↔ 표

- 문자열을 표로(글 블록 → 대화상자 또는 오른쪽 단추 메뉴): 고른 문단마다 한 줄, 구분 글자(탭/쉼표/공백/글자 하나)로 칸을 나눈다. 공백은 이어진 것을 하나로 본다. 개체가 있는 문단은 거부. 표는 글 폭에 맞고 줄 높이는 글에 맞춘다.
- 표를 문자열로(표 안): 줄마다 한 문단, 칸 사이에 구분 글자. 한 문단에 표 말고 다른 내용이 있거나 셀 안에 개체가 있으면 거부. 셀 안 여러 문단은 공백으로 이은다.

### 한계

- 한글이 끌기·Ctrl/Alt/Shift·방향키 크기 조절에서 정확히 무엇을 바꾸는지(표 폭 유지 여부 등)는 확인하지 못했다(위 [추정]). 한글 뷰어 확인 전.
- 계산식 필드가 아니라 글이므로 값이 바뀌어도 다시 계산되지 않는다. 쪽 경계 나눔 세 값의 이름 짝, 한 줄로 입력(HWP5 줄바꿈 1)은 뷰어 확인이 필요하다.
- 표 가장자리(왼쪽/위쪽 바깥)·표 전체를 끌어 옮기기, 안쪽 여백만 바꾸는 끌기, 셀 블록이 여러 표를 걸치는 경우는 없다. 정렬은 기준 칸 하나.
- 이미 있는 표의 `zOrder`, `textFlow`/`allowOverlap`은 대화상자에 없다(자리 값 중 대화상자에 있는 것만 바뀜). 새 표는 `textFlow=BOTH_SIDES`, `allowOverlap=0`으로 만들어진다.
- 시험: `tests/test_editor_tables2.py`(서버: 두 형식, 자리·여백·쪽 경계, 셀 플래그, 대각선, 합친 셀의 정확한 폭·높이, 나누기·붙이기·정렬, 거부, 두 방향 변환),
  `tests/test_editor_tables2_e2e.py`(Chrome: 끌기·커서, 키보드·W/H, 대화상자, 안쪽 테두리, 정렬·계산식·나누기·붙이기 저장, 줄/칸 수, 글↔표).

## OLE 개체와 차트

만든 곳: 라이브러리 `ole.py`(저장소 읽기·WMF/EMF를 SVG로), `chart.py`(차트 XML 읽기·만들기·제자리 고치기), 편집기 `app/ole.py`(검사),
`static/js/chart.js`(그리기와 대화상자), 두 어댑터의 `kind: 'ole'` 항목. 형식 사실은 `hwp5-notes.md`의 "OLE 개체와 차트".

- 보이기: BMP/DIB는 그대로, WMF/EMF는 서버에서 아주 작은 SVG 변환(`GET /api/doc/<id>/bin/ole~<번호>`)으로, 그 밖에는 클래스 이름을 넣은 자리표시 SVG. 차트는 서버가 읽은 모델(`item.chart`)을 `chart.js`가 막대·꺾은선·영역·원·도넛으로 그립니다(제목, 축, 범례, 데이터 레이블, 축 제목).
- 고르기·옮기기·크기: `layout.js`가 OLE를 그림 항목으로 내보내 그림의 선택·끌기·핸들·개체 속성 대화상자를 그대로 씁니다. 회전 손잡이와 캡션은 없습니다.
- 차트 데이터 대화상자: 차트를 고르고 Enter, 두 번 누르기, 오른쪽 단추 메뉴 "차트 데이터 편집…". 종류, 누적, 제목, 범례, 데이터 레이블, 축 제목, 데이터 표(항목·계열 추가/삭제), 실시간 미리 보기. 원·도넛은 계열 1개. 되돌리기 한 단계.
- 차트 넣기: 도구 막대 "차트"(또는 메뉴). 글자처럼 취급(32250x18750)으로 들어가고 6가지 종류를 고를 수 있습니다. HWPX는 `hp:switch/hp:case/hp:chart` + `Chart/chartN.xml`(manifest 밖), HWP는 STORAGE `BIN_DATA` + `OOXMLChartContents` 저장소 + `gso`/`SHAPE_COMPONENT_OLE`.
- 저장: 서버는 `item.chart`를 내보낼 때 모델과 비교해 바뀐 차트만 고칩니다. 안 바뀐 파일은 그대로(컨테이너 재기록 말고는) 같고, 데이터·제목·범례·색은 기존 XML에 제자리로 반영(접두사 보존)하며, 종류나 누적이 바뀌면 `build_chart_xml`로 다시 만듭니다. 표면·"기타" 차트는 데이터와 서식만 고칠 수 있고 종류는 못 바꿉니다(3차원은 아래 "3차원 차트").
- 한계: 옛 `Contents` 차트는 종류를 읽지 못해 세로 막대로 그리며, 고치려면 새 형식으로 바꿉니다(아래 "옛 한글 형식 차트"). 고친 차트에서 옛 `Contents`는 버립니다. OLE 자르기·캡션 없음(임의 파일 넣기는 아래 "OLE 개체 넣기"). 회전은 `hp:rotationInfo`가 있을 때만. WMF/EMF는 흔한 레코드만 그립니다(클리핑·영역·팔레트·복잡한 래스터 연산은 건너뜀). 레코드 수·크기 상한 있음.
- 시험: `tests/test_editor_ole.py`(서버: 라이브러리, 두 형식의 새 차트 6종, 데이터·종류 수정, 이동·크기, 바이트 동일 저장, 거부 값, 두 방향 변환), `tests/test_editor_ole_e2e.py`(보이기, 선택·이동·크기, 대화상자, 넣기, 되돌리기).

## 차트 2차: 모든 종류, 차트 모양 대화상자, 제자리 고치기

만든 곳: `chart.py`(모델·읽기·`normalize`), `chart_build.py`(새 차트 XML), `chart_patch.py`(제자리 고치기), 편집기 `app/ole.py`(`check_chart`), `static/js/chartsvg.js`(그리기, DOM 없음), `chart.js`(데이터 대화상자), `chartfmt.js`(차트 모양 대화상자). 명령은 `registry.define`(`chart.data`, `chart.format`, `chart.swap`)과 `cmd-layout.js`(서식>개체 메뉴, 개체 리본의 "차트" 묶음, 오른쪽 단추 메뉴 "차트 모양…").

모델 필드 (`item.chart`, `chart.normalize`가 모든 키를 채웁니다):
- 차트: `type`(col/bar/line/area/pie/doughnut/scatter/radar/bubble/stock), `style`(scatter: marker/line/lineMarker/smooth/smoothMarker, radar: standard/marker/filled), `grouping`(clustered/stacked/percent), `is3d`·`readonlyType`, `title`·`titleSize`, `legend`(""/r/l/t/b/tr)·`legendOverlay`·`legendSize`, `labels`·`labelOpts`({value,percent,category,series,pos}), `xTitle`/`yTitle`/`y2Title`, `gapWidth`·`overlap`·`firstSliceAng`·`holeSize`·`bubbleScale`, `chartArea`·`plotArea`({fill,line,lineWidth,dash}), `categories`, `series`, `axes`.
- 계열: `name`, `values`, `sizes`(거품), `color`, `line`, `lineWidth`, `dash`, `marker`, `markerSize`, `smooth`, `explosion`, `pointColors`, `kind`(콤보에서 계열마다 col/line/area), `axis`("secondary"면 보조 값 축).
- 축 (`axes.cat`/`val`/`val2`): `min`, `max`, `major`, `minor`, `numFmt`, `reverse`, `log`, `gridMajor`, `gridMinor`, `line`, `hidden`, `majorTick`, `minorTick`, `labelPos`, `size`.
- 분산·거품은 항목을 숫자 x 값으로 씁니다. 주식형은 계열 3개(고가·저가·종가) 또는 4개(시가 추가, 상승/하락 막대).
- 색 묶음 5가지(기본, 바다, 숲, 노을, 흑백: 직접 정한 색)는 "색" 탭에서 계열(원은 조각)에 색을 칠합니다.

파일 배치 (두 형식 모두 같은 DrawingML `c:chartSpace`) [스펙: ECMA-376 Part 1 21.2]:
- HWPX `Chart/chartN.xml`(manifest 밖, `hp:chart@chartIDRef`), HWP는 BinData의 OLE 저장소 안 `OOXMLChartContents` 스트림. 변환은 이 XML을 그대로 옮기므로 모든 설정이 따라갑니다.
- 종류: `c:barChart`(barDir col/bar, grouping clustered/stacked/percentStacked), `lineChart`, `areaChart`, `pieChart`, `doughnutChart`, `scatterChart`(scatterStyle), `radarChart`(radarStyle), `bubbleChart`, `stockChart`, 콤보는 한 `plotArea`에 그룹 둘 이상. 보조 축은 둘째 그룹의 `axId` 쌍, 숨긴 `catAx`와 `crosses max`인 `valAx`.
- 모양: 차트 영역 `chartSpace/c:spPr`, 그림 영역 `plotArea/c:spPr`, 제목 크기 `title/c:tx/c:rich`의 `defRPr@sz`, 범례 `legendPos`·`overlay`, 축 `scaling`(min·max·logBase·orientation)·`majorUnit`·`minorUnit`·`numFmt`·`majorGridlines`·`minorGridlines`·`majorTickMark`·`tickLblPos`·`delete`, 계열 `spPr`(채움·`a:ln` w·`prstDash`)·`marker`·`smooth`·`explosion`·`dPt`·`dLbls`, 막대 `gapWidth`·`overlap`.
- 3D(`bar3DChart` 따위)는 `is3d`와 `view3d`·`shape`·`gapDepth`로 읽고 입체로 그립니다(아래 "3차원 차트"). 표면(`surface`)과 여러 그룹이 섞인 3D는 `readonlyType`입니다.

저장: 모델과 읽은 모델을 비교해 종류·`style`·묶음·계열의 `kind`/`axis`가 바뀌면 `build_chart_xml`로 다시 만들고(이때 한글만의 알 수 없는 요소는 잃습니다), 그 밖의 모든 바뀜(데이터·이름·모양)은 `chart_patch.apply_chart`가 **바뀐 요소만** 고칩니다. 안 바뀐 XML은 바이트까지 같고, 한글이 쓰는 비표준 자식 순서(`crossAx`가 `delete`보다 앞)와 알 수 없는 요소(`extLst`, `userShapes`, 다른 이름공간)는 그대로 둡니다. 새 요소는 스키마 순서에서 "있는 앞 요소 바로 뒤"에 넣습니다 [관찰: 한글은 두 순서 모두 읽음]. 편집기가 모르는 값(None)은 "설정 안 함"이어서, 파일에서 다시 읽은 기본값(원 표식 5, 직선, "General")과는 같은 것으로 보고 다시 쓰지 않습니다. 값 검사는 `check_chart`(색 `#rrggbb`, 숫자 범위, 최솟값<최댓값, 로그는 양수, 종류별 레이블 위치: 누적 막대에 `outEnd` 없음, 영역·도넛·방사형·주식형에 레이블 위치 없음)이며 틀리면 400이고 문서는 그대로입니다.

데이터: 계열 이름과 항목 이름은 표에서 고칩니다. "행/열 바꾸기"(`chart.swap`)는 계열과 항목을 맞바꿉니다. 한글 표나 스프레드시트에서 복사한 탭 구분 블록을 표 칸에 붙여 넣으면(왼쪽 위가 빈 칸이면 첫 줄은 계열 이름, 첫 열은 항목) 필요한 만큼 늘어납니다.

한계:
- 한글에서 저장한 OOXML 차트는 `samples/`에 없습니다. 그래서 한글이 쓴 모양은 hwpx-docs의 차트 3개(`OPENDOCS_CHART_FIXTURES`로 지정, 저장소에는 없음)와 같은 모양의 합성 XML(`HANCOM`)로만 확인했습니다. 읽기·바이트 동일 저장·한 설정만 고치기는 통과합니다.
- 분산·방사형·거품·주식형·콤보·보조 축·`percentStacked`가 **한글 뷰어에서 열리고 같게 그려지는지는 확인하지 못했습니다** [추정]. 규격대로 만들었지만 한글 쪽 해석은 열어 봐야 압니다.
- 종류를 바꾸면(다시 만들기) 한글이 넣은 알 수 없는 요소는 사라집니다. 글꼴·글자 색·그림자·효과·그라데이션·무늬·추세선·오차 막대·표 데이터(`dTable`)는 만들거나 고치지 않습니다(읽을 때는 그대로 둡니다).
- 숫자 서식은 자주 쓰는 부분(`0`, `#,##0`, `0.0%`, `"..."` 글자, 구역 `;`, `E+00`, `General`)만 그립니다. 로그 눈금은 0 이하 값을 그리지 않습니다.
- 대화상자의 "기본"(None) 표식 선택은 이미 정해진 표식을 지우지 않습니다. 지우려면 "없음"을 고릅니다.

시험: `tests/test_editor_chart2.py`(서버: 모든 종류와 모든 설정을 두 형식으로 저장·읽기·변환, 한글식 XML에서 하나만 고치기, 알 수 없는 요소 보존, 3D, 거부 값 400), `tests/test_editor_chart2_draw.py`+`tests/chart_check.mjs`(node로 종류마다·설정마다 SVG 구조 확인, 숫자 서식·눈금), `tests/test_editor_chart2_e2e.py`(Chrome: 새 종류 넣기, 붙여 넣기, 행/열 바꾸기, 차트 모양 모든 탭, 되돌리기·다시 하기, 두 형식 저장 후 읽기, 색 묶음, 취소, 틀린 범위).

## 3차원 차트, 표와 연결된 차트, 옛 한글 형식 차트

만든 곳: `static/js/chart3d.js`(입체 그리기, DOM 없음), `chartlink.js`(표와 연결), `chart.js`·`chartfmt.js`(대화상자), `chart.py`·`chart_build.py`·`chart_patch.py`(`view3d`, `link`), 두 어댑터(`tid`, 옛 차트 바꾸기).

### 3차원 차트
- 파일 [스펙: ECMA-376 Part 1 21.2]: `c:view3D`(rotX, hPercent, rotY, depthPercent, rAngAx, perspective), `c:floor`/`c:sideWall`/`c:backWall`(원형은 없음), `bar3DChart`(`gapDepth`, `shape`, 묶음 `standard`는 계열을 앞뒤로), `line3DChart`, `area3DChart`, `pie3DChart`. 계열 축 `serAx`는 꺾은선, 겹치지 않는 영역, `standard` 막대에만 씁니다. 3차원 막대에는 `overlap`이, 3차원 원형에는 `firstSliceAng`이 없어 `view3D`의 rotY가 조각 각도입니다.
- [관찰: hwpxlib error_20230426_HwpxTest1.hwpx] 표본의 3차원 막대는 `rAngAx=1`, rotX 15, rotY 20, perspective 30, depthPercent 100, gapDepth 150, shape box이고 벽·바닥 요소는 없습니다. 새 차트의 기본값은 이것을 따릅니다.
- 그리기: 장면은 x(오른쪽)·y(위)·z(뒤)의 상자입니다. `rAngAx`이면 앞면은 그대로 두고 깊이를 비스듬히, 아니면 rotY·rotX로 돌려 원근 투영합니다. 뒤쪽 벽 두 면과 바닥을 눈 위치로 골라 그리고, 막대는 먼 것부터, 보이는 면만 밝기를 달리해 칠합니다. 원통·원뿔·각뿔, 꺾은선 리본, 영역, 두께 있는 원(조각 분리), 값 구간으로 나눈 표면을 그립니다. SVG 경로·선·글자만 써서 화면·인쇄·PDF가 같습니다.
- 대화상자: "3차원" 체크(막대·꺾은선·영역·원), "앞뒤 배치", "모양". 차트 모양 대화상자의 "3차원" 탭에서 회전·원근·깊이·높이를 고칩니다. 3차원을 끄면 `view3D`와 벽이 빠지고 데이터·색·제목은 남습니다. 콤보와 보조 축은 3차원이 없습니다.
- [추정] 한글의 그림과 픽셀 단위로 맞춘 것은 아닙니다(눈금 간격, 벽 색, 글자 자리, 원근의 세기). 뷰어와 비교할 부분입니다.

### 표와 연결된 차트
- 공개 문서에서 표와 차트의 연결을 적는 자리는 찾지 못했습니다(`c:f` 수식은 없는 시트를 가리키는 이름일 뿐입니다). 그래서 차트 XML의 `c:chartSpace/c:extLst/c:ext uri="{6F1D0E52-3A7B-4C8E-9B4A-2D5E1C7F8A90}"`에 `od:tableLink`(이름공간 `urn:opendocs-hwp:chart`; `table r0 c0 r1 c1 byRow`)를 둡니다. 모르는 `ext`는 무시해도 되는 자리입니다 [스펙: CT_Extension]. 한글 뷰어가 그냥 여는지는 확인이 필요합니다 [추정].
- 표는 인스턴스 ID로 가리킵니다(HWPX `hp:tbl@id`, HWP `CTRL_HEADER 'tbl '` 36번째 바이트 u32; 편집기 모델의 `tid`). HWPX↔HWP 변환은 그대로 옮깁니다. 연결할 때 ID가 없거나 다른 표와 겹치면 새로 주고, 연결된 ID를 가진 표가 복사되어 들어오면 복사본에 새 ID를 줍니다.
- `editor.commit` 안의 `syncCharts`가 바뀐 표의 차트를 고치므로 **표의 편집과 같은 되돌리기 한 단계**입니다. 첫 줄·첫 칸은 이름, 나머지는 `parseChartNumber`(쉼표, %, 통화, 단위, 괄호 음수; `45%`는 45)로 읽고 숫자가 아니면 빈 값입니다. 범위 안의 줄·칸을 넣고 지우면 범위가 따라갑니다(남은 셀의 목록 키로 판단). 계열의 색·모양은 이름(없으면 순서)으로 이어받습니다. 주식형에서 계열 수가 맞지 않으면 그대로 둡니다.
- 표를 지우면 알리고 데이터와 연결 정보를 남깁니다(되돌리면 다시 이어짐). 연결된 차트의 데이터 표는 대화상자에서 못 고치고, "표와 연결 끊기"·"새로 고침"·"표와 연결"(다른 표, 줄/칸 방향)을 씁니다. 읽기 전용에서는 아무것도 바꾸지 않습니다.
- 한계: 다른 프로그램(한글 포함)에서 표를 고치면 차트는 다음에 그 표를 편집기에서 고칠 때(또는 새로 고침) 따라옵니다. 셀의 계산식 결과는 저장된 글을 읽습니다.

### 옛 한글 형식 차트 (`Contents`, VtChart)
- 한컴 차트 문서(revision 1.2)는 개체 속성과 `ChartType` 값만 싣고 `Contents`의 배치는 싣지 않습니다. 종류와 모든 값을 확실하게 읽을 수 없어 **바이트를 고쳐 쓰지 않습니다**.
- 대신 "새 형식으로 바꿔 고치기": 읽은 데이터로 세로 막대 `c:chartSpace`를 만들어 `OOXMLChartContents`만 가진 저장소를 쓰고 `Contents`는 버립니다. 모양이 달라질 수 있다고 먼저 알립니다. 되돌리기 뒤에 저장하면 처음의 저장소 바이트를 그대로 다시 씁니다(편집기를 연 동안만; 저장하고 다시 열면 되돌릴 기록이 없습니다).
- [관찰: 한글 뷰어] HWPX에서 `hp:ole` 안의 `OOXMLChartContents`만 있는 차트는 빈 곳으로 보였습니다. 그래서 `hp:ole`에 있는 차트를 고치면(옛 차트를 바꾸는 경우 포함) `hp:switch` > `hp:case` > `hp:chart` + `Chart/chartN.xml`로 씁니다. 원래 `hp:ole`은 `hp:default`에 남고, id·순서·크기·위치·여백·캡션·설명은 옮깁니다. 되돌린 뒤 저장하면 원래 `hp:ole`과 저장소 바이트가 돌아옵니다. 바꾼 결과가 뷰어에 보이는지는 확인이 필요합니다.

### HWP 5.0의 차트 그림
- 한글은 HWP 5.0 차트를 저장소의 그림으로 그립니다(hwp5-notes.md). `chart_picture.py`가 차트 모델에서 그림(WMF)을 만듭니다. 편집기 화면의 SVG를 옮겨 보내지 않고 **서버의 파이썬 그리기 하나**를 씁니다: 편집기·HWPX → HWP 변환·명령줄이 같은 XML에서 같은 그림을 만들어 빠지거나 뒤처지는 길이 없고, 클라이언트가 보낸 그리기 데이터를 검사할 일도 없습니다.
- 화면과 다른 점: 3차원은 비스듬 투영만(원근·회전각 반영 없음, 원통·원뿔·각뿔은 상자), 점선 계열은 실선, 표면·알 수 없는 종류는 데이터 표, 글꼴은 맑은 고딕. 개체 크기만 바꾸면 그림은 다시 만들지 않아 늘여 보입니다.

### 서식이 없는 차트의 모양
- [관찰: 한글 뷰어] `spPr`이 없으면 차트 둘레에 가는 회색(#868686) 테, 축선·눈금·주 눈금선도 같은 회색이고, 3차원의 벽·바닥은 채우지 않습니다. 2차원 값 축은 최댓값보다 범위의 5 % 여유를 두고 다음 눈금까지, 3차원은 여유가 없습니다. 3차원 면은 앞 1.0, 윗면 0.7, 옆면 0.49의 밝기입니다. 누적 영역의 범례는 위 계열부터, 3차원 꺾은선의 범례는 사각형, 원의 레이블은 검은 글자로 가장자리 가까이입니다. `chartsvg.js`·`chart3d.js`·`chart_picture.py`가 같이 따릅니다. 우리 새 차트 XML도 이 부분에 `spPr`을 쓰지 않습니다.

시험: `tests/test_editor_chart3d.py`+`tests/chart3d_check.mjs`(파일 왕복, 요소 순서, 손상·이상 값, 투영·그리기 범위·칠하는 순서·무작위 값, 표 데이터, 두 형식 저장·변환, 옛 차트 바꾸기와 바이트 복원), `tests/test_editor_chart3d_e2e.py`(Chrome: 대화상자, 표를 고치면 따라 바뀜, 되돌리기, 연결 끊기·다시 연결, 읽기 전용, 옛 차트), `tests/test_chart_picture.py`(차트 그림, `hp:ole` 차트를 `hp:chart`로).

## 드로잉 3차: 호·다각형·곡선, 묶기, 연결선, 그림자, 글맵시

모델 필드 (`shape`): `arcType`(NORMAL/PIE/CHORD)·`arc`([cx,cy,ax1,ay1,ax2,ay2]), 곡선 `points`·`segs`(구간마다 1=곡선, 0=직선), 다각형 `points`·`closed`,
`shadow`({type,color,offsetX,offsetY,alpha}), 연결선 `connType`·`start`/`end`({ref,idx})·`points`·`ctrl`, 글맵시 `textart`({text,fontName,fontStyle,
fontType,textShape,lineSpacing,charSpacing,align,pts}), 묶음 `container`의 `children`(자식 모델, 각 `m`이 자기 좌표 → 묶음 상자). 그려진 도형은 `oid`(개체 ID)를
내보내 연결선이 가리킨다. 새 도형을 클라이언트가 정한 `oid`로 만들면 저장 전 도형도 연결선이 참조할 수 있다. 새 개체는 `tmp` 규약 그대로이고,
저장은 `obj_base`와 달라진 필드만 쓰므로 안 바뀐 파일은 바이트가 같다. 서버 검사는 `app/shapes3.py`, 두 형식 공용 레코드는 `hwp5/shape_ext.py`.

도구: 호(상자를 끌고 대화상자에서 호/부채꼴/활), 다각형(점 클릭, 두 번 클릭·Enter로 끝, Esc 취소), 곡선(점 클릭, Shift는 직선 구간), 연결선(종류 선택 뒤
두 개체의 연결점 사이를 끌기), 글맵시(상자를 끌고 글·글꼴·모양 대화상자), 개체 선택(끌어 여러 개 고르기, Shift+클릭), 묶기/풀기(G/U, 오른쪽 단추 메뉴).
여러 개체는 화살표로 함께 움직이고 Delete로 함께 지운다. 그림자는 개체 속성 대화상자의 "그림자" 줄에서 고친다.

- 호 [관찰: basic_호-곡선.hwp]: ARC 레코드 25바이트(종류 1 + 중심, 축 끝 둘). 중심 (0,0), 축 (0,h)·(w,0)이고 호는 c + r1 cos t + r2 sin t, t∈[0,π/2].
- 곡선 [관찰]: CURVE 레코드는 점 수, 점들, 구간 종류 바이트(점 수−1개), 0 네 바이트. 화면은 Catmull-Rom을 3차 베지어로 그린다 [추정].
- 묶기: 새 `container` 항목을 만들고 자식의 `m`이 묶음 상자에 놓는다. 글이 없는 새 자식은 모델로 만들고, 글상자·그림·알고 있는 개체는 아래 "글상자·그림 묶기"의 길을 쓴다. 알고 있는 묶음의 이동은 위치, 크기 조절은 묶음 행렬(sca)을 곱해 자식이 따라가게 한다. 한글은 배율을 자식의 마지막 sca에 굽는다 [추정].
- 그림자 [추정]: 종류 번호는 `SHADOW_TYPES` 순서, HWP5 22바이트 그림자 블록의 알파는 뒤 6바이트의 첫 바이트로 읽고 쓴다. 화면은 도형을 오프셋만큼 옮겨 그림자 색·
  투명도(1−알파/100)로 한 번 더 그린다. 비스듬한 그림자도 평행처럼 그린다.
- 연결선 [추정]: HWPX `hp:connectLine`의 `hp:startPt`/`hp:endPt`/`hp:controlPoints`, HWP5 `$col` 레코드(종류 u32, 시작·끝 x,y,ID,인덱스, 제어점 수와 각 x,y,type).
  연결점 번호는 0 위, 1 왼쪽, 2 아래, 3 오른쪽. 연결된 개체를 움직이면 연결선 끝이 따라가고 저장한다.
- 글맵시 [추정]: HWPX `hp:textart`/`hp:textartPr`, HWP5 `$tat`(SHAPE_COMPONENT 태그 BEGIN+74). 모양(PLAIN, ARCH_UP, ARCH_DOWN, WAVE, SLANT_UP, SLANT_DOWN)의
  번호와 레코드 필드 순서는 추측이며 화면은 글을 상자에 맞추거나 `textPath`로 휜다. 샘플에는 연결선·글맵시·그림자가 없어 당시에는 확인하지 못했다(그 뒤 한글 뷰어에서 연결선 끝점과 글맵시를 확인, HWPX·HWP).

### 화살표 (선 끝 모양, `app/lineends.py`, `js/lineends.js`)

모델은 `line.head`(선의 시작)·`line.tail`(끝)에 `{style, size, filled}`를 두고, 화살표가 없는 끝은 키를 두지 않는다. HWPX는 `hp:lineShape`의
`headStyle`/`tailStyle`·`headSz`/`tailSz`·`headfill`/`tailfill`, HWP 5.0은 선 속성 비트 10~31 [스펙 표 87]. 모양은 OWPML의 일곱 이름이고 채운 마름모·원·사각은
`EMPTY_*`에 채움 표시다. 파일의 값 7~9는 채운 모양으로 읽는다 [추정]. 바꾸지 않은 끝의 속성·비트는 그대로 둔다.

- 한글은 연결선 종류(`ONEWAY` 등)가 아니라 선의 화살표로 끝을 그린다 [관찰: 한글 뷰어, 표본 hwpxlib error_20230818_test.hwpx]. 새 연결선과 종류를 바꾼 연결선은
  화살표를 종류에 맞추고(`ONEWAY` 끝, `BOTH` 양쪽, `NOARROW` 없음), 화살표를 바꾸면 종류를 맞춘다. 화면과 인쇄는 화살표만 본다.
  따라서 전에 화살표 없이 저장한 연결선은 화면에도 화살표가 없다(종류를 다시 고르면 생긴다).
- 그리는 것: 선, 연결선, 열린 호·다각형·곡선. `SIZE_SIZE`의 앞은 선 방향 길이, 뒤는 폭이다.
- 크기 [관찰: 한글 뷰어 그림을 재어 맞춤, 굵기 12·33·100·200·283·400·567 HWPUNIT]: 선 굵기(300 HWPUNIT보다 가늘면 300)의 작게 2·보통 4·크게 6배.
  마름모·원·사각은 보통이 10/3배이고 끝점에 가운데를 둔다. 이것은 윤곽선의 가운데 기준이고, 윤곽선은 선 굵기로 모서리를 둥글게 그리므로 실제로는 굵기만큼 더 크다.
  오목한 화살은 길이의 0.625에서 파인다. 빈 모양의 속은 흰색으로 칠한다.
- 개체 속성의 "화살표 시작"·"화살표 끝"(모양 목록의 글자가 미리 보기, 크기 9가지).
- 시험: `tests/test_editor_lineends.py`, `tests/test_editor_lineends_e2e.py`.

### 글상자·그림 묶기, 풀기 (`app/grouping.py`)

글상자와 그림은 모델로 다시 만들지 않는다. 원래 요소(HWP 5.0은 레코드 나무)를 복사해 자리만 바꾸므로 글 속의 컨트롤, 그림 원본과 조정 값이 그대로 남는다.

- 규약: 새 묶음 항목의 `sources`에 묶을 개체들, `shape.children[k]`에 `{from, at, lists}`. 풀어 낸 개체는 `origin: {group, path, base}`. 글상자 문단만 모델에서
  원래 문단 key로 다시 적용한다. 원본은 등록부에 남아 저장 뒤의 되돌리기가 그대로 되살린다. 저장 전에 고친 값은 원본에 먼저 적용한 뒤 복사한다.
- 형식 [관찰: hwpxlib SimpleContainer.hwpx, hwplib basic_묶음.hwp]: 묶음의 자식은 `groupLevel` 1 이상이고 이동은 `offset`·`transMatrix`에 있으며 `sz`·`pos`·`outMargin`이
  없다. HWP 5.0은 `CTRL_HEADER` 없이 컨트롤 id를 한 번만 쓰는 `SHAPE_COMPONENT`다. 풀 때는 `renderingInfo` 행렬을 모두 곱해 위치·크기·각도·뒤집기로 나눈다
  (기운 변환은 크기 행렬에 남김). 한글이 이렇게 만든 행렬을 받아들이는지는 [추정]이며 뷰어 확인 전이다.
- 거절: 글자처럼 취급, 캡션이 있는 개체와 묶음, 보호된 개체, 연결된 글상자, 첫 글자 장식, OLE·차트 등 그리기 개체가 아닌 것.
- 한계: 묶은 개체의 개체 설명(대체 텍스트)과 HWP 5.0 공통 속성의 개체 id는 남지 않는다. 묶음 안 그림의 밝기·효과는 화면에 그리지 않는다(파일에는 남음).
- 묶음 안 개체의 캡션은 TXT·HTML·MD 내보내기에도 나온다(`innerCaptions`).

### 만든 뒤 고치기

개체 속성 대화상자에서 호 종류(호/부채꼴/활), 글맵시 설정(글·글꼴·모양), 연결선 종류와 양 끝점(쪽 기준 mm, "연결 끊기")을 고친다. 연결선을 고르면 양 끝에 점이 보이고
끌어서 다른 개체의 연결점에 붙인다. 있는 레코드의 해당 필드만 고친다. HWP 5.0의 호는 25바이트 배치만 바꾸며 그 밖에는 알리고 거절한다. 끝점을 옮긴 연결선은
원래 크기·현재 크기·행렬을 자기 상자에 맞게 다시 쓴다 [추정].

크기를 바꾸고 저장하지 않은 채 돌리면 크기가 사라지던 것을 고쳤다(돌리기 전에 편집기의 회전 전 크기 `cur`로 먼저 맞춘다).

한계: 다각형·곡선의 점 편집은 없다. 비스듬한 그림자는 화면에서 평행으로 그린다.
시험: tests/test_editor_draw3.py (서버, 두 형식, HWPX↔HWP 변환), tests/test_editor_draw3_e2e.py (Chrome: 도구, 대화상자, 묶기/풀기, 그림자, 연결선),
tests/test_editor_group.py, tests/test_editor_group_e2e.py (글상자·그림 묶기/풀기, 저장 뒤 되돌리기, 만든 뒤 고치기).


## 변경 추적

- 모델: `model.track = {authors, changes, flags}`와 문단 안의 표시 항목(`kind:"marker"`, 이름 `insertBegin|insertEnd|deleteBegin|deleteEnd`, `tc`, `id`, `paraend`). 두 형식 모두 같은 모양으로 내보냅니다(app/track.py, hwp5/track.py).
- 서버 규칙: 파일의 작성자는 그대로, 새 작성자는 뒤에 붙습니다. 변경 항목은 바꿀 수 없고, 새 항목은 파일의 가장 큰 id보다 크게 늘어납니다. 표시가 하나도 가리키지 않는 항목은 저장 때 빠집니다. 고치지 않은 파일은 바이트(HWP)·부분(HWPX) 그대로 저장됩니다.
- 보기: 최종본 및 변경 내용(삽입 = 작성자 색 밑줄, 삭제 = 취소선), 최종본, 원본. 말풍선에 작성자·종류·날짜. 색은 작성자 순서대로 정해진 팔레트에서 고릅니다. 보기에 따라 숨는 글은 폭 0 원자라서 줄 나누기가 달라지고, 저장된 줄 배치는 쓰지 않습니다.
- 적용/취소: 캐럿, 선택 영역, 모두. 적용은 삭제 글을 지우고, 취소는 삽입 글을 지웁니다. 한 번의 되돌리기 단위이고 오른쪽 클릭 메뉴와 검토 도구 모음에 있습니다.
- 기록(Ctrl+Shift+E, Mac은 ⌘⇧E): 입력은 삽입으로, 지우기는 삭제 표시로 바뀝니다(한글 조합 입력 포함). 자기가 넣은 것을 지우면 그냥 지워집니다. 연달아 입력·Backspace·Delete는 한 변경으로 이어 붙입니다. 작성자 이름은 처음에 묻고 브라우저에 기억합니다.
  편집 함수마다 고치지 않고 `commit`에서 바꾸기 전후의 문서를 견줍니다(`trackmodel.js` `record`). 바뀐 문단 묶음을 글자·컨트롤·**문단 끝**을 한 낱개로 하는 한 줄로 읽으므로, 문단 나누기·합치기·여러 문단 삭제·여러 줄 붙여넣기가 글 편집과 같은 길입니다. 바뀌지 않은 문단은 객체 비교만 하므로 타자 속도는 문서 길이와 거의 무관합니다. "aa"처럼 어디가 바뀐 것인지 글만으로 알 수 없으면 편집 전 캐럿 위치를 씁니다.
- **문단 끝**(`paraend`): 넣거나 지운 문단 끝은 그 문단의 맨 뒤(폭 없는 것만 뒤에 옴)에 `paraend="1"`인 끝 표시가 있는 범위입니다(`paraMarkState`). 범위는 문단마다 따로 열고 닫으며 같은 변경 번호를 나눠 씁니다. Enter는 앞 문단에 빈 삽입 범위를, Backspace/Delete로 합치기는 문단을 그대로 둔 채 앞 문단에 빈 삭제 범위를 남깁니다. 화면은 그 ¶를 작성자 색으로(삽입 밑줄, 삭제 취소선) 그리고 인쇄에도 남습니다.
  `paraend`는 스키마(`TrackChangeTag`)에 이름만 있지만, 한글 뷰어(최종본으로 보여 줌)는 삭제 범위의 `paraend="1"`에서 두 문단을 잇고, 문단마다 나눈 삭제 범위의 글과 개체를 모두 감춥니다. 시작은 첫 문단, 끝은 마지막 문단에 둔 한 범위는 삭제로 보지 않습니다 [관찰: 한글 뷰어]. 삽입 범위의 `paraend`는 최종본에서 티가 나지 않아 같은 뜻으로 둡니다 [추정]. 문서 비교·내보내기·가져오기도 모두 같은 규칙입니다.
- 개체와 컨트롤: 표·그림·도형·수식·OLE·양식 개체·덧말·글자 겹침·각주·미주·필드(시작과 끝이 함께일 때)·책갈피·찾아보기 표시·숨은 설명은 범위 안에 넣습니다. 지운 개체는 점선 테두리로 남고 적용할 때 사라집니다. 자기가 넣은 개체·표 안의 글은 따로 기록하지 않습니다(삽입 하나). 표 칸·각주·머리말 글 고치기는 그 목록 안에 기록합니다.
  옮긴 개체(끌기, 잘라 붙이기: 지움 표시 안에 있는 원본을 새 자리로 가져옴)는 키가 하나뿐이어야 하므로 새 자리에 표시 없이 두고 알립니다. 옮긴 문단의 글은 원래 자리 삭제 + 새 자리 삽입입니다.
- 적용/취소: 빠지는 문단 끝이 있으면 그 문단의 남은 것을 다음 문단 앞에 붙입니다(빈 문단이면 다음 문단의 모양, 아니면 앞 문단의 모양). 서버(`app/track.py`), 내보내기(`export/walk.py`), DOCX 등으로 바꾸기(`office/from_hwpx.py`), `hwpx_to_hwp(track_changes="final"|"original")`가 같은 규칙입니다. 복사는 지운 글을 빼고 합니다.
- 보기(최종본·원본): 보여 줄 것이 없고 문단 끝도 빠지는 문단은 높이가 0입니다. 글이 남은 문단은 끝이 빠져도 줄이 이어 보이지는 않습니다.
- **기록하지 않는 것**: 마크에 담을 수 없는 편집은 문서마다 종류별로 한 번 토스트로 알립니다(글자 모양, 문단 모양·스타일, 표의 줄·칸·속성, 개체의 크기·위치·속성, 개체 옮기기, 쪽·구역·단 설정, 머리말·꼬리말·쪽 번호 넣고 지우기).
- 서식 변경 추적을 쓰지 않는 까닭: OWPML 스키마에는 `hh:trackChange type="CharShape|ParaShape"`와 `hp:run charTcId`, `hp:p paraTcId`가 있습니다. 그러나 (1) 변경 항목의 모양 번호 속성 이름이 스키마는 `charShapeID`/`paraShapeID`, hwpxlib는 `charshapeID`/`parashapeID`로 서로 다르고, (2) 그 번호가 바꾸기 전 모양인지 후 모양인지 어디에도 적혀 있지 않으며(run이 새 모양을 이미 가리키므로 전 모양일 것 [추정]), (3) 표본이 없고 HWP 5.0에는 대응하는 배치를 모릅니다. 거꾸로 적으면 한글에서 "취소"가 틀린 모양을 만들므로 쓰지 않습니다. 확인되면 만들 수 있습니다.
- 변경 표는 메모리에서 늘기만 하고(되돌리기가 줄이지 않음), 저장 때 표시가 가리키는 것만 보냅니다.
- 한계: 범위의 짝이 없는 시작/끝은 문단 끝까지로 칩니다. 찾기는 보기를 무시합니다. 인쇄는 현재 보기를 따릅니다.
  작성자 번호 = 목록 위치 + 1은 [추정]. HWP 레코드 배치는 [추정]이고 한글에서 확인하지 못했습니다(hwp5-notes.md). `hwpx_to_hwp`의 기본값은 `keep`입니다.
- 시험: tests/test_editor_track.py(서버·라이브러리, 두 형식), tests/test_editor_track_more.py(문단 끝 적용·취소, 변환), tests/test_editor_track_e2e.py(브라우저, 한글 조합 입력 포함), tests/test_editor_track_more_e2e.py(문단 나누기·합치기·여러 문단 삭제·개체·알림).

## 글자·문단 모양 확장, 탭 설정, 눈금자

대화상자의 "글자 모양"과 "문단 모양"에 "확장" 탭이 생겼고, 서식 줄에 "탭 설정"과 "눈금자" 단추가 있다. 새 모듈은
`app/static/js/format2.js`(두 확장 탭), `tabdlg.js`(탭 설정), `ruler.js`(눈금자), `tabs.js`(탭 칸 너비), `keeps.js`(쪽 나눔 규칙),
`charfx.js`(글자 효과 그리기)이다.

### 모델
- 글자 모양 새 필드: `relSize`, `offset`(언어별 7칸), `outline`·`shadow`(종류 문자열), `shadowColor/X/Y`, `emboss`, `engrave`, `underlineShape`,
  `strikeShape`, `symMark`, `useFontSpace`, `useKerning`. 비트 위치는 HWP 5.0 CHAR_SHAPE `attr`(밑줄 2-3, 밑줄 모양 4-7, 외곽선 8-10,
  그림자 11-12, 양각 13, 음각 14, 취소선 18-20, 강조점 21-24, 글꼴 빈칸 25, 취소선 모양 26-29, 커닝 30) [스펙].
- 문단 모양 새 필드: `breakLatin/NonLatin`, `widowOrphan`, `keepWithNext`, `keepLines`, `pageBreakBefore`, `condense`, `vAlign`, `lineWrap`,
  `snapToGrid`, `tabDef`. PARA_SHAPE `attr1`(영어 줄 나눔 5-6, 한글 줄 나눔 7, 격자 8, 최소 공백 9-15, 외톨이줄 16, 다음 문단과 함께 17,
  문단 보호 18, 쪽 나눔 앞 19, 세로 정렬 20-21) [스펙].
- 새 표 `model["tabDefs"]`: `{id, autoLeft, autoRight, tabs: [{pos, type, leader}]}`. 다른 모양 표와 같이 "덧붙이기만" 한다. 저장할 때 HWPX는
  `hh:tabPr`를 `itemCnt`와 함께, HWP는 `TAB_DEF`와 ID_MAPPINGS의 탭 칸 수(10번)를 늘린다. 같은 값은 기존 정의를 다시 쓴다.
  위치 단위는 HWPUNIT(여백과 같음). HWP는 이중 값으로 저장한다 [관찰]: HWPX는 `hp:switch`의 `case`에 단위 값, `default`에 두 배 값.
- 이전에 `hwp5/writer.py`의 `_tab_def`가 두 분기를 각각 정지점으로 써서 정지점이 중복되던 것을 `default` 분기(또는 `case`×2)만 쓰도록 고쳤다.
- 거부: 양각+음각 동시, 알 수 없는 열거값, 중복·음수 탭 위치, 64개 초과 탭, 없는 탭 정의 번호. 거부되면 파일은 그대로다.

### 조판 규칙
- 탭: 왼쪽·오른쪽·가운데·소수점 정지점과 채움 선, "내어쓰기용 자동 탭"(`autoLeft`: 첫 줄 탭이 `왼쪽+|내어쓰기|`에 멈춤), "오른쪽 끝 자동 탭"
  (`autoRight`: 문단 오른쪽 끝에 오른쪽 정렬). 위치는 문단 왼쪽 여백 기준으로 잰다 [추정], 정지점이 없으면 기본 간격(`env.tabStop`).
  맞춤(양쪽) 줄에 사용자 탭이 있으면 늘이지 않는다.
- 줄 나눔: 한글 글자(`KEEP_WORD`)/어절(`BREAK_WORD`) [관찰: 15차 뷰어, HWP 비트 7 = 1 "글자" ↔ `KEEP_WORD`; 아래 "줄 나눔과 선 종류 해석 바로잡기"], 영어 단어/하이픈/글자. 하이픈은 단어 앞뒤에 두 글자 이상 남을 때만 끊고 줄 끝에 `-`를 그린다.
- 쪽 나눔: 다음 문단과 함께(연쇄 포함: 이어지는 문단의 첫 줄까지), 문단 보호, 외톨이줄 보호(위아래 최소 2줄), 쪽 나눔 앞. 한 쪽보다 큰 문단은 그대로 나눈다.
- 최소 공백(`condense`): 공백이 줄일 수 있는 비율(0-75 %)로 해석한다 [추정]. 한 줄로 입력(`SQUEEZE`는 글자 폭을 줄여 맞춤, `KEEP`은 그대로 넘침) [추정].
- 글자 효과(외곽선, 그림자 종류·색·위치, 양각/음각, 밑줄·취소선 모양, 강조점, 글자 위치, 상대 크기, 장평)는 SVG로 근사해서 그린다.
  양각/음각의 모양 [추정].

### 한글이 저장한 줄과의 관계
- 샘플 중 외톨이줄·다음 문단과 함께·문단 보호·쪽 나눔 앞을 쓰는 것이 없다 [관찰]. 그래서 쪽 나눔 규칙이 한글의 결과와 같은지는 확인하지 못했다.
- 한글이 저장한 줄(편집하지 않은 문단)은 그 위치를 그대로 쓰고 위 규칙으로 옮기지 않는다. 편집해서 다시 나눈 문단에만 규칙이 적용된다.
- 샘플 54개 문단 모양이 한글 줄 나눔 비트 7 = 1(글자, HWPX `KEEP_WORD`)을 쓰고, 영어 줄 나눔은 기본값 `KEEP_WORD`(단어)와 다른 것이 샘플에 없다 [관찰].

### 눈금자
- 위쪽 눈금자는 캐럿이 있는 문단의 여백·들여쓰기·탭을 보여 주고(mm 눈금, 본문 영역 음영), 도구 줄의 단추로 켜고 끈다.
  마커: 첫 줄(▼), 왼쪽(▲, 문단 전체를 옮김), 오른쪽(▲), 탭(주황). 끌고 놓으면 한 번의 실행 취소 단계로 반영된다(100 HWPUNIT 단위로 맞춤).
- 첫 줄 마커: 나중 줄 위치는 그대로 두고 `left = min(첫 줄, 나중 줄)`, `indent = 첫 줄 − 나중 줄`(양수는 들여쓰기, 음수는 내어쓰기).
- 눈금자 빈 곳을 누르면 왼쪽 탭이 생기고, 탭을 눈금자 밖(12px 이상)으로 끌면 지워지며, 두 번 누르면 탭 설정이 열린다. 줌을 바꾸면 다시 그린다.

### 한계
- 줄 격자(`snapToGrid`)는 이제 구역의 줄 격자와 함께 조판에 쓰인다("줄 격자·글자 격자·원고지" 절). 커닝은 화면에 차이가 없다. [관찰] 글꼴에 어울리는 빈칸(`useFontSpace`)이 꺼진 보통의 경우 한글은 U+0020을 어떤 글꼴이든 0.5em + 자간으로 둔다(맑은 고딕 20pt 굵게, 자간 -14 %: 빈칸 740, 계산값 0.5em - 0.14em = 720, 우리 대체 글꼴은 246이었다). 켜진 경우는 글꼴 자신의 빈칸 폭 [추정]. 자세한 것은 "빈칸의 폭" 항(글꼴 대체 절).
- 다음 문단과 함께는 뒤따르는 표·개체의 높이를 헤아리지 않고, 뒤 문단의 첫 줄 높이만 센다.
- 글자 효과는 한글의 그림과 정확히 같지 않은 근사이다(특히 그림자 연속형, 양각/음각, 외곽선 굵기).
- 눈금자는 첫 쪽 본문 영역 기준의 한 단 문단에만 정확하고, 다단·표 셀 안에서는 셀/단의 왼쪽 가장자리를 쓰지 않는다.
- 탭 설정은 문단 모양 대화상자 위에 겹쳐 열리고, 탭 정의는 이름이 없어 같은 값은 합쳐진다.
- 새 탭 정의와 모양은 덧붙이기만 한다: 쓰이지 않게 된 정의를 지우지 않는다.

### 시험
- `tests/test_editor_format2.py`: 두 형식의 읽기·쓰기 왕복, 같은 저장의 바이트 동일, 변경 없는 파일 바이트 동일, 탭 정의 공유와 ID_MAPPINGS,
  거부 값, HWPX↔HWP 변환.
- `tests/test_editor_format2_e2e.py`(Chrome 필요): 두 확장 탭과 탭 설정 대화상자, 탭 정지점 위치, 줄 나눔 방식, 쪽 나눔 규칙, 한 줄로 입력·최소 공백,
  눈금자 드래그·탭 추가·삭제·줌.

## 문서 수준 기능: 차례, 개요 창, 문서 정보, 보기, 자동 저장

### 차례 (toc.js) [추정]
공개 스펙에 차례 컨트롤이 없어 한글의 자동 차례 필드는 만들지 않는다. 대신 일반 문단으로 만든다.
- 항목 문단: 수준마다 공백 3칸 들여쓰기, 왼쪽 여백 0, 본문 너비 오른쪽 탭 + 점 채움(tabDef).
- 각 항목은 `#_Toc000001` 꼴 책갈피를 가리키는 HYPERLINK 필드이고, 책갈피는 제목(또는 표/그림 캡션)에 둔다.
- 첫 항목에 표지 책갈피 `_TocBlock<n>_<H|T|F><수준><p/l/d>`를 두어 새로 고침이 블록을 찾는다. 블록은 `_Toc` 링크가 아니면서 첫 항목과 문단 모양이 다른 첫 문단에서 끝난다.
- 쪽 번호는 편집기 배치(layoutDocument)로 계산하며, 번호 자릿수가 바뀌면 안정될 때까지 최대 5회 반복한다.
- 차례 새로 고침은 하나의 실행 취소 단위다.

### 모델 필드
- `model.tabDefs`: `{id, autoLeft, autoRight, items:[{pos, type, leader}]}`. 문서에 있던 개수 이후의 새 항목만 저장한다. pos는 문단 왼쪽 여백 기준 HWPUNIT [추정]. 문단 모양의 `tabDef`도 편집 가능.
  - HWPX: `hh:tabPr` + `hp:switch`(case는 pos, default는 pos×2). HWP5: TAB_DEF 레코드, ID_MAPPINGS 슬롯 10, PARA_SHAPE 오프셋 28.
- `model.meta`: title, subject, author, keywords, comments, lastAuthor(편집 가능), created, modified(ISO UTC). 변경을 저장하면 modified를 갱신한다. 바뀌지 않은 파일은 바이트가 그대로다.
  - HWPX: content.hpf의 opf:title / opf:meta. HWP5: `\005HwpSummaryInformation` OLE 속성 집합(FMTID 9FA2B660-1061-11D4-B4C6-006097C09D8C, 헤더 0x30, 구역 1개). 속성 id 2 제목, 3 주제, 4 작성자, 5 키워드, 6 설명, 8 마지막 저장자, 12 만든 시각, 13 저장 시각. 문자열은 VT_LPWSTR(4바이트 맞춤), 시각은 VT_FILETIME. 모르는 속성은 그대로 복사하고, 스트림이 없으면 새로 만든다.

### 개요 창, 찾아가기, 보기
- 개요 창: 제목 클릭 이동, 스크롤 시 현재 제목 강조, 쪽 썸네일. Alt+G는 쪽/줄/책갈피로 이동.
- 보기: 쪽 맞춤, 폭 맞춤, 두 쪽, 여러 쪽, 배율, Ctrl+휠 확대, 쪽 윤곽 끄기, 전체 화면 읽기 모드.

### 자동 저장과 최근 파일 (autosave.py)
- 저장소는 사용자 전용 캐시(`OPENDOCS_HWP_CACHE` 또는 OS 캐시 폴더), 폴더 0700, 파일 0600. 실제 파일은 절대 덮어쓰지 않는다.
- 복구 조건: 같은 서버 세션이면 가능. 서버가 다시 시작된 뒤에는 그 세션에서 저장한 적이 없고, 경로를 알며, 파일 stat이 그대로일 때만 가능하다. 저장 또는 닫기 시 자동 저장본을 지운다. 본문 최대 64MB(초과는 413).
- 최근 파일은 recent.json(최대 20, 존재하는 파일만). 변경이 있으면 beforeunload 경고.

### 한계
- 탭 pos의 기준점은 추정이다. 차례 들여쓰기는 공백이고 실제 한글 차례 필드가 아니다.
- hwpx→hwp 변환은 문서 정보(meta)를 새 요약 정보 스트림으로 옮긴다(한글에서 확인하지 않음). 셀 필드 이름도 옮긴다. 저장 응답의 `warnings`를 화면에 보여 준다.
- 자동 저장 복구는 서버 재시작 후 문서를 저장했거나 파일이 바뀌었으면, 그리고 제목 없는 문서는 불가능하다. 복구 본문은 편집기 문서 JSON 전체라 클 수 있다.
- 읽기 모드는 모든 경로에서 완전한 읽기 전용은 아니다. 여러 쪽 보기는 행/열 선택이 없다.
- 표/그림 차례는 캡션이 있어야 한다. 쪽 윤곽 끄기의 잘라내기는 근사치다.

## 메뉴 막대, 탭 리본, 명령 레지스트리

화면 위쪽은 한글 2018+처럼 메뉴 막대(파일 편집 보기 입력 서식 쪽 보안 검토 도구 표), 탭 리본, 서식 한 줄로 이뤄진다. 예전의 9줄 도구 모음(약 300px)은 약 175px가 되었다. index.html에는 `#menubar`, `#ribbon`, `#formatbar` 빈 상자만 있고, 나머지는 모두 js에서 만든다.

### 파일
| 파일 | 하는 일 |
| --- | --- |
| js/commands.js | 레지스트리 `registry`(싱글턴). 명령 정의, 실행(`run`), 상태 조회(`isEnabled`/`isChecked`), 한 곳의 새로 고침(`refresh`), 단축키 표기(`formatShortcut`) |
| js/cmd-defs.js | 내장 명령 정의(`defineBuiltins`). 새 기능은 여기에 한 항목을 더하거나 자기 setup에서 `registry.define([...])`를 부른다 |
| js/cmd-layout.js | 어디에 놓이는가: `MENUS`(메뉴), `RIBBON_TABS`(탭·그룹), `FORMAT_ROW`(서식 줄). 데이터뿐이다 |
| js/icons.js | 버튼 요소 id별 SVG 아이콘(`ICONS`)과 글자 모양 버튼(`GLYPHS`) |
| js/ribbon.js | 리본·서식 줄을 레이아웃과 레지스트리에서 만든다. 상황 탭, 그룹 접기 |
| js/menubar.js | 메뉴 막대와 드롭다운(키보드·마우스) |
| ribbon.css | 위 모두의 스타일 (상태 막대의 쪽/배율 조절 포함) |

### 명령 한 항목
```js
{ id: 'edit.undo', el: 'btn-undo', label: '되돌리기', shortcut: 'Mod+Z',
  run: ({ editor }) => editor.undo(), enabled: ctx => ctx.editor.undoStack.length > 0 }
```
- `id` 점으로 나눈 고유 이름. `el` 리본 버튼의 요소 id(예전 id를 그대로 둬서 모듈과 e2e 테스트가 id로 찾는다). 없으면 `cmd-<id의 점을 -로>`가 만들어진다.
- `label` 리본 버튼 글자, `menuLabel` 메뉴 글자(기본은 label, 끝의 …는 대화 상자), `tip` 말풍선(기본은 label). 말풍선과 메뉴의 단축키 글자는 `shortcut`에서 만든다(`Mod`는 Mac에서 ⌘, 그 밖에서 Ctrl. 연속 키는 `'Ctrl+N, M'`). 단축키는 표시용이며 실제 키 처리는 지금처럼 editor.js와 각 모듈이 한다(사용자가 바꾼 키만 `js/shortcuts.js`가 가로챈다: "환경 설정, 단축키 사용자 설정, 보기 옵션" 절).
- `run(ctx)` 동작. 없으면 `el` 버튼의 click이 동작이다. 즉 기존 모듈이 `document.getElementById(el)`에 click을 달아 둔 "레거시 명령"은 그대로 두고 레지스트리가 설명(라벨·단축키·배치·상태)만 맡는다. 메뉴는 이 click을 대신 눌러 준다.
- `enabled(ctx)` / `checked(ctx)` 술어. 있으면 `registry.refresh()`가 버튼의 disabled / aria-pressed를 써 준다. 없으면 버튼의 현재 상태를 그대로 읽는다(레거시). 토글 버튼인데 술어가 없으면 `toggle: true`.
- `ctx`는 `{editor, st(editor.status()), ts(editor.tableState()), app}`. `app`은 `registry.init(...)`에 넘긴 훅(finder, toast, newDoc, openDialog, save…).
- `icon`(SVG 안쪽 마크업), `noMenu`(메뉴에 일부러 없음: 글머리표 모양 화살표), `noRibbon`(리본 버튼 없음: 확대 배율 50% 등), `keepFocus`(실행 뒤 편집창으로 포커스를 돌려주지 않음), `cls`.

### 새 기능을 더하는 순서
1. 명령 정의: `registry.define([{ id, label, shortcut, run, enabled }])` (cmd-defs.js).
2. 메뉴: cmd-layout.js `MENUS`의 알맞은 메뉴에 id를 넣는다(구분선은 `'-'`, 하위 메뉴는 `{label, items}`).
3. 리본: `RIBBON_TABS`의 그룹 `items`에 id를 넣는다. 서식 줄에 두려면 `FORMAT_ROW`. 셀렉트처럼 명령이 아닌 위젯은 `{html: '…'}`(요소 id는 그대로 쓸 수 있다).
4. 같은 명령을 두 곳에 놓아도 된다. 두 번째 버튼은 id가 없고(`dup`) 새로 고침 때 상태만 따라간다.
5. 컨텍스트 메뉴(contextmenu.js)는 `addCmd('항목id', '명령id')`로 같은 명령을 쓴다(라벨·상태·동작이 레지스트리에서 온다). 표 관련 항목이 그렇게 되어 있다.
tests/test_editor_ui_e2e.py의 "모든 명령이 메뉴와 리본에 있다" 테스트가 `noMenu`/`noRibbon`이 아닌 명령이 메뉴·리본에 빠졌거나, 배치에 없는 id가 있거나, 요소 id가 겹치면 실패한다.

### 상태 새로 고침
app.js `refreshStatus()`(선택·문서가 바뀔 때마다)가 끝에서 `registry.refresh()`를 한 번 부른다. 술어가 있는 명령의 버튼 상태, 상황 탭(표/그리기·개체)의 보임, 중복 버튼의 상태가 여기서 갱신된다. 메뉴는 열릴 때 술어를 새로 평가한다. 되돌리기·글자 서식 토글·정렬·글머리표·수준·표 도구는 술어로 옮겼다. 머리말/꼬리말(furniture.js), 편집 용지·다단(pagesetup.js, columns.js), 변경 추적(track.js)은 아직 모듈이 자기 버튼의 disabled/aria-pressed를 직접 쓰는 레거시 방식이고, 메뉴는 그 버튼 상태를 읽는다.

### 탭과 상황 탭
기본 / 입력 / 서식 / 쪽 / 검토 / 보기와, 캐럿이 표 안일 때만 나타나는 표 탭, 개체(그림·도형·묶음)를 고르면 나타나는 그리기/개체 탭(`ribbon.js CONTEXTS`의 술어). 상황 탭이 사라질 때 그 탭이 열려 있었으면 기본으로 돌아간다. 자동으로 그 탭으로 넘어가지는 않는다. 표 도구 버튼들은 표 탭 안에 있으므로 표 밖에서는 보이지 않는다(요소는 있으므로 `click()`은 된다).

### 메뉴 막대 키보드
Alt를 혼자 눌렀다 떼거나 F10(Shift/Ctrl 없이)이면 메뉴 막대로 포커스가 간다(다시 누르면 문서로). ←/→ 메뉴 사이 이동(열려 있으면 열어 둔 채), ↓/Enter/Space 열기, 메뉴 안에서 ↑/↓(사용 불가 항목은 건너뜀), → 하위 메뉴 열기(하위 메뉴가 없으면 다음 메뉴), ← 하위 메뉴 닫기(최상위면 이전 메뉴), Enter 실행, Esc 한 단계 닫기(두 번째 Esc는 문서로), Tab은 문서로. 사용 불가 항목은 `aria-disabled="true"`, 토글은 `role=menuitemcheckbox`+`aria-checked`. 한글의 Alt+글자 니모닉(Alt+F 등)은 만들지 않았다(Alt+L/T 같은 기존 단축키와 겹친다).

### 좁은 창
탭 내용이나 서식 줄이 폭에 안 맞으면 오른쪽 그룹부터 "그룹 이름 ▾" 한 버튼으로 접힌다(버튼 둘 이상인 그룹만. 서식 줄은 첫 그룹만 남기고 "⋯"). 누르면 버튼들이 떠 있는 상자로 열리고, 안의 버튼을 누르거나 바깥을 누르거나 Esc를 누르면 닫힌다. 요소는 DOM에서 옮기지 않으므로 id와 모듈의 핸들러는 그대로다.

### 상태 막대
`#st-page`(n/m 쪽, 누르면 찾아가기)와 이전/다음 쪽 버튼(`#st-prev`, `#st-next`), 확대/축소 슬라이더(`#st-zoomslider` 25~400%)와 ±10% 버튼, 배율 상자 `#zoom`(view.js, 상태 막대로 옮김).

### 한계
- 메뉴 항목의 단축키 글자는 표시용이다. 사용자가 바꾼 키만 `js/shortcuts.js`가 가로채고, 나머지는 예전 처리기가 한다.
- 보안 메뉴의 문서 암호 설정은 사용할 수 없는 항목(회색)으로만 있다. 배포용 문서로 저장은 "배포용 문서로 저장" 절.
- 글머리표/문단 번호 "모양" 화살표 버튼, 색 고르개, 글꼴·크기·스타일·줄 간격 상자 같은 위젯은 레지스트리 명령이 아니라 `{html}` 위젯이며 메뉴에는 없다.
- 리본 단추 그림은 기존 SVG를 쓰고, 새 명령(오려 두기, 복사, 모두 선택, 쪽 맞춤…)은 간단히 그린 아이콘이다. 다크 모드는 없다.

## 큰 문서에서의 속도 (증분 조판, 쪽 그리기, 서버)

시험 문서: `tests/perf_docs.py`(문단·표·그림·각주·머리말/꼬리말을 섞은 합성 문서, 50/300/1000쪽, HWPX/HWP), 측정: `tests/perf_bench.py`
(`PYTHONPATH=src:tests python tests/perf_bench.py <쪽수> <hwpx|hwp>`), 느린 시험: `OPENDOCS_HWP_PERF=1 pytest tests/test_editor_perf.py -k benchmark`.
숫자는 헤드리스 Chrome(macOS), 밀리초. "타자" = `insertInline` 한 번이 끝날 때까지(조판 + 쪽 그리기 + 캐럿), 중앙값.

| 항목 | 전 | 후 |
|---|---|---|
| 1000쪽 HWPX 타자(동기 시간), 1쪽 / 500쪽 | 37 / 36 | 9 / 9 |
| 1000쪽 Enter·Backspace (뒤 쪽 전체가 밀림) | 40–45 | 17–25 |
| 1000쪽 열기 합계(서버 열기 + 내보내기 + 첫 화면) | 760 | 790 |
| 1000쪽 찾기(모두 표시) | 60 | 28 |
| 1000쪽 HWPX 저장(고친 것 있음) | 730 | 470 |
| 300쪽 HWPX 타자 / 열기 / 저장 | 10–15 / 325 / 214 | 3–6 / 340 / 132 |
| 1000쪽 HWP 저장(한 군데 고침) | 12 300 | 1 650 (새 기준선 읽기 약 3 s는 응답 뒤) |
| 1000쪽 HWP 열기 합계 / 서버 내보내기 | 3 260 / 1 370 | 3 000 / 1 200 |

(타자·Enter의 "쪽 그리기까지" 값은 화면 갱신 주기(약 16 ms)에 묶여 15–20 ms.)

### 증분 조판 (`layout.js` `layoutDocument(doc, env, prev)`)
- 본문 문단마다 문단을 시작할 때의 전체 상태(`snapshot`: 쪽, y, 단, 구역 영역, 머리말/꼬리말, 쪽 번호, `anchor/lastV/dirty`, 살아 있는 어울림
  개체 …)를 `ck.secs[k].snaps[pi]`에 적는다. 다음 조판(`editor.update`가 `this.layout`을 넘김)은 ① 구역·문단 배열을 앞에서/뒤에서 객체 동일성으로 비교해
  처음 바뀐 문단과 끝의 안 바뀐 꼬리를 찾고 ② 처음 바뀐 문단(앞 문단이 다음 문단과 함께면 더 앞)의 스냅샷에서 다시 시작해(그 쪽만 잘라낸 복사본을 쓰고
  앞 쪽은 그대로 씀) ③ 꼬리의 각 문단 앞에서 상태가 이전 조판의 스냅샷과 같아지면(재동기) 그 뒤 쪽을 그대로 가져온다. 문단 수가 달라졌으면 가져온 항목의
  `pi`(항목, `flat`, 줄 색인)를 옮긴다. 끝 상태(`ck.final`)로 미주를 이어 붙인다.
- 불변식: 결과는 처음부터 한 조판과 항목 하나까지 같다(`tests/test_editor_perf.py`가 무작위 편집마다 비교: 합성 문서, 저장된 줄이 있는 문서, 2단, HWP, 표본).
  증분은 ① 모양 표·번호/글머리·각주 번호(`env.shapesKey`, `labelsKey`, `prefixes`)·구역 정보·`options.useStored`가 같을 때만 쓰고, 아니면 전체 조판이다.
  균형 다단 영역 안에서는 스냅샷을 만들지 않는다(영역 끝에서 앞 항목을 고치므로). 이전 조판은 쓰고 나면 못 쓴다(쪽을 제자리에서 고침).
- 상태가 같아지지 않는 편집(줄 수가 바뀌어 뒤가 전부 밀림, 저장된 줄 위치가 있던 문서의 첫 편집으로 `dirty`가 바뀜)은 끝까지 다시 하지만 문단 배치는
  문단 캐시를 쓰므로 1000쪽에 10~20 ms.
- 쪽 객체가 그대로면 `editor.syncPages`/`paintPages`는 크기·서명 계산 없이 건너뛰고, `indexLines`는 쪽마다 줄·칸 기록(`page.idx`)을 캐시한다
  (`cells`, `all`은 처음 쓸 때 만든다).

### 쪽 그리기
- 보이는 쪽(IntersectionObserver, 위아래 1200px)만 SVG를 그리고, 그린 쪽이 40을 넘으면 창에서 12쪽 넘게 떨어진 쪽은 비운다(`evictPages`). 조판·위치 찾기·캐럿은
  DOM이 아니라 조판 결과를 쓰므로 안 그려진 쪽도 된다. 인쇄(`print.js`)는 모든 쪽을 `renderPage`로 직접 그린다. 쪽 상자에 `contain: layout style`.

### 서버
- HWP 저장: `PrvText`가 문서 전체를 읽어 문단마다 레코드 목록을 훑던(O(n²), 1000쪽에서 9 s) 것을 앞 1024자만 읽도록, `HwpParagraph._index`에 위치 힌트.
  HWPX도 미리보기는 앞부분만. `_track_refs`는 변경 추적 표시 코드가 없는 문단은 디코딩하지 않는다.
- 400 KB가 넘는 파일은 저장 뒤 새 기준선 읽기(`export`)를 응답 뒤 백그라운드로 하고, 다음 저장/불러오기는 문서 잠금으로 기다린다.

### 남은 병목
- 줄이 늘어나 뒤 쪽이 전부 밀리는 편집(Enter 등)은 끝까지 다시 조판하고 쪽 기록을 다시 만든다. 열기는 모든 쪽을 한 번 `flatten`한다(1000쪽 0.5 s).
- 서버 HWP 내보내기/검증은 문단마다 `_Tok` 객체를 만든다(1000쪽 0.9 s + 1.3 s). → 2차에서 글자만 있는 문단은 고쳤다(아래).
- 저장 때 모델 전체를 JSON으로 보낸다(1000쪽 6 MB). (2차에서도 그대로: 아래 "남은 것".)

### 2차: 무겁고 큰 문서 (heavy 시험 문서, CPU 측정)

**시험 문서** `tests/perf_heavy.py` (`build_case(이름, 형식, 규모)`, 규모 < 1이면 작은 복사본 — 빠른 시험이 씀). 표 안에 표, 글상자,
수식, 필드, 변경 추적, 메모는 편집기가 쓰는 새 개체 규약(`tmp`)으로 어댑터에 넣어 만들므로 편집기가 저장한 파일과 같다. 이름: `mixed1000`(1000쪽 섞임),
`tables300`(10×10 표 300개), `bigtable`(200×20 표 하나가 여러 쪽), `nested`(표 안의 표 60쌍), `pics200`, `shapes300`(도형과 글상자), `notes500`(각주),
`eq2000`(수식), `fields`(하이퍼링크·책갈피·누름틀 900개), `longpara`(5만 자 문단 하나), `tracked`(변경 추적 400곳 + 메모 200개), `sections20`(구역 20개).
**측정** `PYTHONPATH=src:tests python tests/perf_bench.py <이름|쪽수|all> <hwpx|hwp|both> [--only=typing,save] [--out=파일.json]`
(열기·내보내기, 첫 화면, 처음부터 모든 쪽 조판, 첫/중간/끝 쪽과 표 칸 안 타자, Enter/Backspace, 문단 500개 붙여넣기, 스크롤, 모두 찾기,
모두 선택 + 진하게 + 되돌리기, 자동 저장 직렬화, 저장(고치지 않음/한 군데 고침: 서버 시간, 바뀐 부분 수), JS 힙).
**프로파일** `tests/perf_profile.py <이름> <형식> <typing|typing_cell|enter|paste|scroll|find|bold>[+앞 시나리오]`는 CDP Profiler로 자기 시간이 큰 함수를 보이고,
서버는 `cProfile`을 썼다. 느린 시험: `OPENDOCS_HWP_PERF=1 pytest tests/test_editor_perf.py -k benchmark`.

**측정에 관한 주의** [관찰] 이 작업을 하는 동안 컴퓨터는 다른 시험으로 부하 평균 80~130이었다(코어 수보다 훨씬 많음). 벽시계 시간은 믿을 수 없어서 마지막 비교는
서버는 `process_time`(CPU), 브라우저는 CDP `ThreadTime`(주 스레드 CPU)로 쟀고, 고치기 전(`git archive`로 뽑은 옛 소스)과 고친 뒤를 **동시에** 돌렸다.
그래도 같은 문서의 숫자가 실행마다 ±30%(저장은 2~3배) 흔들린다. `baseline.json`/`after.json`의 `save_*`는 타자·붙여넣기 같은 편집을 모두 한 뒤의 저장이고(이 숫자들의 순서는 나중에
`perf_bench.py`에서 바꿨다: 지금은 편집 전 저장 → 한 글자 고친 저장 → 편집 시나리오 → 마지막 저장), 한 군데만 고친 저장은 단계별 값(`process_time`, 아래 표)을 쓴다. 그래서 아래 표에서 믿을 만한 것은 크게 달라진 것(3배 이상)뿐이고, 나머지는 "달라지지 않음"으로 읽어야 한다.
브라우저 숫자는 한 글자당 주 스레드 CPU 전체(조판 + SVG 만들기 + 브라우저 배치/칠하기)라서 1 round-trip의 "동기 시간"보다 크다. 열별 전체 숫자는 `baseline.json`/`after.json`(측정 결과라 저장소에는 넣지 않았다: 작업 폴더 `out/`).

| 항목 (CPU ms, 전 → 후) | 전 | 후 |
|---|---|---|
| bigtable.hwp 한 군데 고치고 저장(서버 apply, 4000칸) | 21 380 | 450 |
| mixed1000.hwp 서버 내보내기 | 3 110 | 630 |
| mixed1000.hwp 저장 한 번(apply + 쓰기 + 검증) | 1 830 | 920 |
| mixed1000.hwpx 저장 한 번(apply + 쓰기 + 검증) | 1 610 | 1 150 |
| tables300.hwp apply | 3 890 | 1 300 |
| tables300.hwpx XML 쓰기 / 검증 | 1 900 / 2 440 | 770 / 1 240 |
| 변경 추적 + 메모 200개 문서에서 타자(한 글자, 브라우저 주 스레드) | 148–166 | 36–60 |
| 같은 문서, 메모 칸 안 타자 | 135 | 20 |
| bigtable(200×20 표) 칸 안 타자 | 199 | 152 |
| tables300.hwpx 타자 / 모두 찾기 / 스크롤 | 127 / 242 / 6096 | 36 / 32 / 1552 (부하 때문에 일부는 잡음) |
| longpara.hwp 서버 열기(내보내기) | 1 207 | 39 |

**고친 것** (각각 빠른 시험이 있다)
1. **HWP 어댑터 `apply`가 표 칸마다 제어 전체를 훑었다**(`_parent_of` + `_list_groups`: 칸 수의 제곱). 4000칸 표 하나를 고쳐 저장하는 데 15~20 s.
   제어 하나마다 부모 지도와 목록 묶음을 한 번만 만들고 칸마다 찾기만 한다(`_parent_map`, 목록 순서가 바뀔 때만 다시 만듦). 800칸 표에서 `_list_groups` 호출은 칸 수 → 제어 수.
2. **HWP 내보내기/검증이 글자마다 `_Tok`을 만들었다.** 글자와 문단 끝(13)만 있는 문단(대부분)은 `PARA_TEXT`를 한 번에 풀고(`_plain_text`/`_plain_paragraph`) 글자 모양
   경계마다 한 덩어리로 만든다(`offsets`는 `dict(zip(range, range))`). 서로게이트 쌍(이모지)은 WCHAR 2개라 위치가 달라지므로 일반 반복문으로 돌린다(시험이 잡아낸 오류였다).
   검증은 `scan_text`(끝 코드와 확장 제어 개수만 셈). 옛 구현과 JSON 모델이 표본 43개 + 합성 문서 7개에서 같다(비교 도구는 시험 아님, 본문 확인용).
3. **XML 쓰기**(`hwpx/xmltree.py serialize`): 속성·글에 특수 문자가 없으면 이스케이프를 건너뛰고, 이름 변환을 캐시하고, 클래스 대신 지역 변수 닫힘으로 다시 썼다. 출력 바이트는 같다(표본 17개 + 합성 문서의 모든 XML 부분이 해시로 같음).
4. **HWPX 검증**(`hwpx/validate.py`): 같은 구역을 두 번 파싱하던 것을 한 번으로(`_Report.parsed`), `_local` 캐시.
5. **저장 뒤 새 기준선 읽기**(`Session.save`)를 64 KB가 넘는 파일부터 응답 뒤로 미룬다(전에는 400 KB). 다음 저장/불러오기는 문서 잠금으로 기다리므로 안전하다. 1000쪽 응답에서 약 0.3~0.8 s를 던다.
6. **큰 표의 쪽 조각**(`layout.js emitTable`): 쪽마다 표의 칸 전체를 훑었다(쪽 수 × 칸 수 = 200쪽 × 4000칸). `layoutTable`이 칸이 줄 순서일 때 `rowFirst`(줄마다 첫 칸 위치)와 `maxSpan`을 만들고
   쪽 조각은 자기 줄의 칸만 본다(순서가 줄 순서가 아니면 예전대로). 칸 안 타자 51 → 39 ms(동기), `visibleBorderFill` 결과도 WeakMap에 둔다.
7. **메모 창**(`memo.js`): 한 글자마다 문서가 새로 만들어져 메모 카드(textarea 포함) 200개를 전부 다시 만들고, 카드마다 `getBoundingClientRect`/`offsetHeight`를 쓰기 사이에 읽어
   배치를 되풀이했다. 바뀌지 않은 카드는 그대로 두고(서명 `no|작성자|날짜|앵커|글`), 읽기를 모두 모은 뒤에 쓴다. 타자 148~166 → 36~60 ms CPU.
8. **줄 색인**(`layout.js indexLines`): `byPara`를 모든 쪽에서 매번 합치던 것(문단 1.7만 개 = 6 ms)을, 한 문단씩 쪽 색인에서 찾고 64개를 넘게 물으면(모두 선택, 찾기) 한 번에 합치도록.
   `fonts.js width100`은 마지막 글꼴 표를 기억해 글자마다 문자열 열쇠를 만들지 않는다(`clearFontCache`에서 비움).

**회귀 시험** (시간이 아니라 횟수를 센다: 바쁜 컴퓨터에서도 흔들리지 않음)
- `tests/test_editor_perf_server.py`(Chrome 없이 15초): 큰 HWP 표 `apply`에서 `_list_groups` 호출 < 20(전 1200), 글자만 있는 문단이 `decode_text`를 거치지 않음,
  빠른 길 = 일반 반복문(이모지·글자 모양·탭 포함), `scan_text` = `decode_text`(무작위 400건), 이스케이프 빠른 길 = 옛 이스케이프(무작위 500건),
  HWPX 검증이 부분마다 한 번만 파싱, **모든 heavy 문서(12종 × 2형식)에서 고치지 않은 저장이 바이트까지 같음**(+ 기준선을 응답 뒤에 읽은 뒤 두 번째 저장도),
  구역 5개 문서에서 한 군데 고치고 저장하면 바뀐 부분이 구역 하나뿐이고 직렬화 횟수 ≤ 3, 큰 표에서 거절된 저장이 어댑터를 되돌림.
- `tests/test_editor_perf.py`: heavy 문서마다(작은 복사본) 무작위 편집 뒤 **증분 조판 = 처음부터 조판**, HWP 표 문서, 큰 표의 쪽 조각이 읽는 칸 수 = 쪽에 보이는 줄의 칸 수(전 394 000회 읽기 → 3 960),
  메모 있는 문서에서 타자가 메모 카드를 새로 만들지 않음.

**목표와 결과**
- 1000쪽 문서 어디서든 한 글자 → 그림 50 ms 안: [관찰] 부하가 적은 첫 측정(`baseline_wall_first.json`)에서 동기 시간 12~15 ms, 그림까지 약 32 ms(화면 두 주기)로 **충족**. 부하 평균 100이 넘는 마지막 측정에서는
  1000쪽 HWPX가 주 스레드 CPU 한 글자 60~85 ms이고 옛 코드도 같았다(`81/74/20 → 80/85/60`, 바뀐 것이 없다). 부하 때문인지 확인하지 못했다 [추정: 브라우저가 쪽 DOM 배치를 강제로 하는 `pageOffset`이 995쪽 문서에서 큼].
- 첫 화면 1.5 s 안: mixed1000.hwpx 0.8~1.0 s **충족**. mixed1000.hwp는 서버 내보내기가 CPU 3.1 → 0.6 s로 줄어 첫 화면 3.8 → 1.9 s(부하 중), **미달**(남은 것은 HWP 열기의 `flatten`과 JSON 4.7 MB).
- 한 군데 고치고 저장이 구역 하나만 쓰고 1 s 안: **구역 하나만 다시 쓰는 것은 충족**(어댑터는 `_dirty` 부분만 직렬화하고, 구역 5개 문서에서 바뀐 부분이 구역 하나뿐임을 시험으로 고정. 한 군데 고치면 바뀐 부분은 2개: 구역 + 미리보기/`PrvText`).
  시간은 **미달 또는 경계**: 1000쪽 HWP는 서버 CPU 약 0.9 s(전 1.8 s)로 충족, 1000쪽 HWPX는 약 1.15 s(전 1.6 s)로 **미달**(apply 0.37 + XML 쓰기 0.34 + 검증 0.44, 구역이 하나라서 부분 전체를 다시 쓰고 다시 읽는다),
  표 300개(칸 3만 개)는 HWPX 약 3 s·HWP 약 2.5 s로 **미달**(모델 검사 `check_structure`/`check_unique_keys`가 칸마다 돌고, HWPX 쓰기 0.8 s + 검증 1.2 s, HWP apply 1.3 s). 새 기준선 읽기(0.4~1 s)는 응답 뒤로 옮겼다.
  쓰는 바이트는 한 파일 전체(zip/CFB)이며 바뀐 부분만 쓰는 것은 아니다.
  [관찰] `perf_bench.py`의 `save_*` 값(서버 시간·CPU)은 컴퓨터 부하와 앞 저장의 백그라운드 기준선 읽기 CPU가 섞여 같은 문서도 2~3배 흔들렸다(그래서 위 표는 한 단계씩 쟀다).

**남은 것** (이번에 하지 않음)
- 5만 자 문단 하나(`longpara`): 한 글자마다 문단 전체를 다시 조판하고(O(글자 수), 약 25 ms) 보이는 모든 쪽의 SVG를 다시 만든다(줄 객체가 새로 만들어져 `signature`가 달라짐). 줄을 이전과 같으면 재사용하고 쪽 SVG를 줄 단위로 갱신해야 한다. 한 글자 CPU 140~210 ms.
- 한 쪽에 걸쳐 이어지는 큰 표(`bigtable`)는 칸 하나를 고쳐도 표 객체가 새로 만들어져 199쪽 전부가 새 쪽이 되어 `flatten`/색인을 다시 한다(한 글자 CPU 약 150). 줄 높이가 같으면 바뀌지 않은 쪽을 재사용하는 길이 있다.
- `editor.update`마다 `M.indexOf(doc)`(문서 전체 목록 지도), `numberingPass`, 표시 겹침 목록 만들기가 문서 크기에 비례해 돈다(3만 칸 표 문서에서 한 글자 2~3 ms).
- 저장 요청이 모델 전체를 JSON으로 보낸다(표 300개 = 10.7 MB). 자동 저장도 `snapshotState`를 20초마다 같은 크기로 보낸다(측정: 직렬화 자체는 1~20 ms, 보내는 쪽 JSON 만들기가 주 스레드를 약 20 ms 막음).
- 스크롤 중 가끔 한 단계가 수 초 걸렸다(`scroll_step.max` 1~14 s). 같은 문서를 다시 돌리면 사라지고 긴 작업(`longtask`)이 잡히지 않아 부하 때문으로 본다 [추정]. 그래서 표에는 `p90`을 쓴다.

## 문단 번호·개요 번호·글머리표 모양 (사용자 정의, 그림·확인용 글머리표, 개요 수준)

`app/numbering.py`(검사·비교), 각 어댑터의 `_add_definitions`, `js/numdlg.js`(대화상자·명령·클릭), `js/lists.js`(개요 적용·수준 이동). [스펙] = 공개 스펙, [관찰] = 샘플, [추정] = 확인하지 못한 가정.

### 모델
* `numberings[id] = {id, start, levels: [{level, start, align, numFormat, format, textOffset, textOffsetPercent, autoIndent, widthAdjust, useInstWidth, charShape}]}` (1~10수준),
  `bullets[id] = {id, char, checkedChar, src, align, textOffset, textOffsetPercent, autoIndent, widthAdjust, useInstWidth, charShape}`. 빠진 칸은 새 정의면 기본값, 고치는 정의면 현재 값.
* 새 id는 문서의 다음 번호부터 이어서(append-only). **이미 있는 id는 고칠 수 있다**: 저장할 때 문서에서 지금 값을 다시 읽어 비교하고 달라진 정의만 제자리에서 다시 쓴다(안 바뀐 파일은 바이트가 그대로).
  한글처럼 정의는 그것을 가리키는 모든 문단이 공유하므로 **고치면 쓰는 문단이 모두 따라간다**(대화상자는 "이 번호 모양 고치기 (쓰는 문단 N개 모두 바뀜)"와 "새 번호 모양으로 만들어 적용"을 고르게 한다). 수준 수는 늘릴 수 없다.
* HWPX: `hh:paraHead`의 `align/useInstWidth/autoIndent/widthAdjust/textOffsetType(PERCENT|HWPUNIT [추정])/textOffset/charPrIDRef`. HWP5: 문단 머리 12바이트(표 39·40: 비트0-1 정렬, 2 번호 너비, 3 자동 내어쓰기, 4 간격 종류, 5-8 번호 형식)를 제자리에서 고친다. HWP5 번호 형식은 4비트라 `DECAGON_CIRCLE_HANJA`는 거절한다.
* 거절: 정렬/형식 이름, 범위 밖 값(간격 0~32767, 너비 조정 ±32767, 시작 0~65535), 서식 40자 초과, 없는 글자 모양, 한 글자가 아닌 글머리표, 없는 그림, 수준 수 증가.

### 그림 글머리표 [스펙 표 42 + 관찰]
BULLET 레코드는 25바이트: 머리 12, 문자 2, 그림 여부 i32(0 또는 BinItem 번호), 그림 정보 5(대비, 밝기, 효과, BinItem id u16), 체크 문자 2. HWPX는 `hh:bullet useImage="1"` 안에 `hc:img binaryItemIDRef` [추정: paraHead 앞]. 올린 그림(`u1`)은 그림 넣기와 같은 길로 BinData에 저장되고, 저장 뒤에도 클라이언트가 `u1`을 들고 있어도 다시 저장하면 아무것도 바뀌지 않는다. 두 형식 변환(HWPX↔HWP)에서 그림·확인용 글머리표를 보존한다(예전의 "picture bullets cannot be converted"는 없어졌다).

### 확인용 글머리표 [추정]
`checkedChar`가 있는 글머리표. 문단별 "체크됨" 비트는 HWP5에서 찾지 못해서, 글머리표(☐)를 누르면 `char`와 `checkedChar`를 맞바꾼 쌍둥이 정의(☑)로 바꾼다. `char`가 체크 글리프(☑☒✔✓✅■…)이면 체크된 것으로 본다. 한글이 저장한 HWPX의 `paraPr checked`는 읽지 않는다.

### 개요
구역 `outline` 번호 정의가 개요 번호다. 개요 번호 모양 대화상자는 그것을 고친다(개요 문단이 모두 따라감). 개요 N 적용은 `개요 N` 스타일(문단·글자 모양)을 적용하고, 스타일이 없으면 heading만 정한다. 한 수준 증가/감소도 다음 개요 스타일로 옮긴다(개요 8~10은 번호 정의에 수준이 있을 때까지, HWP5 5.1 이전 레코드는 7수준).
단축키 [추정, 한글 기본 스타일 단축키]: Ctrl+1 바탕글, Ctrl+2 본문, Ctrl+3~9 개요 1~7. 메뉴 서식 > 개요 수준. 명령 `format.numdlg/outlinedlg/bulletdlg/check/outline.N`.

### 조판
번호 영역 너비 = 번호 너비 + 너비 조정, 번호는 영역 안에서 정렬(왼쪽/가운데/오른쪽), 본문은 영역 + 간격 뒤에 시작 [추정]. 번호/기호 글자 모양(크기·색·굵게)을 따르고, 그림 글머리표는 글자 크기의 정사각형으로 기준선 위에 그린다.

### 한계
* 문단의 NUMBER/BULLET 수준은 1~7(OUTLINE만 더 깊이). 확인 상태는 쌍둥이 정의 방식이라 문단별 상태가 따로 저장되지 않는다.
* 번호 형식 `^N`(마침표 붙는 경로)은 다루지 않는다(`^n`만). 그림 글머리표의 밝기·대비·효과는 편집하지 않는다.
* 구역에 개요 번호 정의가 없으면 개요 번호 모양 대화상자는 열리지 않는다.
* 한글 뷰어에서의 모양(번호 영역 폭, 그림 크기, 확인용 글머리표)은 확인하지 못했다.

### 시험
`tests/test_editor_numbering.py`(서버, 두 형식: 새/고친 정의, 바이트 동일, 그림·확인용 글머리표, 거절 값, HWP5 레코드, 변환), `tests/test_editor_numbering_e2e.py`(대화상자, 미리 보기, 적용, 고치면 문단이 따라감과 되돌리기, 개요 단축키·수준, 클릭으로 체크, 그림 올리기).

## 무작위 견고성 시험 (`tests/test_fuzz_*.py`)
공통 도구는 `tests/fuzz_lib.py`(작은 시드 생성기, 클라이언트 모델 연산의 파이썬 이식, `Client`), 연산 목록은 `tests/fuzz_ops.py`(약 37개: 글자·
쪽 나누기/합치기·모양 추가·표·그림·도형·수식·필드·책갈피·주석·머리말·구역/단·스타일·탭·변경 추적 표시·캡션), 모델 훼손은 `tests/fuzz_mutate.py`.
- `test_fuzz_model.py`: 모든 표본과 합성 문서에 무작위 편집 → 저장. 검사: 400 또는 성공(500 금지), 검증기 통과, 다시 열면 보낸 모델과 같음,
  바꾸지 않은 두 번째 저장은 바이트 동일, HWPX→HWP→HWPX / HWP→HWPX→HWP 글자 보존.
- `test_fuzz_malformed.py`: 저장 요청의 모델을 망가뜨림(틀린 형, 빠진 키, 큰 수, 모르는 종류, 없는 tmp/key 참조, 중복, 순환). 응답은 200/400뿐,
  400이면 파일 그대로·임시 파일 없음·문서 다시 읽기 가능.
- `test_fuzz_corrupt.py`: 잘못된 JSON 본문·경로, 잘리거나 비트가 뒤집힌 HWPX 압축/HWP 복합 파일, 레코드 변조. 열기는 400(또는 열림)이고 멈추지 않는다.
- `test_fuzz_client.py`(Chrome 필요): 키·IME·클릭·끌기·복사/잘라내기/붙여넣기·되돌리기를 무작위로. 단계마다 모델 불변식(키 유일, 모양 번호 범위, 빈 글자 없음,
  필드 균형, 구역 첫머리 secd, 선택 위치 유효)과 콘솔 오류 없음, 모두 되돌리기=처음·모두 다시=끝, 마지막에 저장.
- `test_fuzz_regressions.py`: 찾아낸 버그의 최소 재현.

실행: 기본은 몇 개 시드뿐이다. `OPENDOCS_FUZZ_ITERATIONS=N`(시드 0..N-1), `OPENDOCS_FUZZ_SEED=S`(하나만), `OPENDOCS_FUZZ_ROUNDS`(저장 회차),
`OPENDOCS_FUZZ_STEPS`(클라이언트 단계 수), 표본은 `OPENDOCS_HWP_SAMPLES`. 한 세션만 되풀이: `python tests/fuzz_run.py <이름> <시드>`.

고친 것 (무작위 시험이 찾은 뒤)
- **저장은 어댑터에도 전부 아니면 전무**: `Session.save`는 저장 전에 어댑터가 파일 바이트 밖에 가진 상태(편집기가 쥔 키의 기록, 올린 그림, 구역 키)를
  적어 두고, 적용·바이트 만들기·변환·검증·쓰기 중 무엇이 실패하든(400뿐 아니라 500도) 직전 바이트(`doc.base`: 열 때의 원본, 저장 뒤에는 어댑터가 쓴
  바이트)에서 어댑터를 다시 만들고 `Registry.replay`로 같은 순서의 내보내기가 같은 키를 받게 합니다. 다시 만든 쪽의 내보낸 모델이 편집기가 가진 모델과
  같은지는 지문(`model_digest`)으로 확인하고, 다르면 `doc.restore_failures`를 올립니다(시험은 0을 요구). 비용은 실패한 저장에서만 한 번 여는 만큼이고,
  성공한 저장은 바이트 한 벌을 더 들고 있을 뿐입니다(깊은 복사는 쓰지 않음: 큰 문서에서 열기 시간만큼 걸리고 `id()`로 묶은 표가 많음).
  시험: `test_fuzz_malformed.py`가 거절마다 (1) 복원 실패 없음 (2) 원래 모델을 저장하면 거절된 적 없는 쌍둥이 문서와 바이트 동일 (3) 이어서 편집·저장이 됨을 확인.
- **필드 안에서 Enter**: 하이퍼링크는 한글처럼 문단 나누기에서 끝내고 다음 문단에서 같은 링크로 다시 엽니다(`model.js`의 `splitParaAt`/`linkSplit`: 링크의
  맨 앞·맨 끝에서는 링크를 자르지 않음, 겹친 링크도, 붙여넣기의 여러 줄도). 원래 끝 표지는 버리고 새 끝 표지 둘을 만듭니다. 서버는 새 `fieldEnd`가
  이미 있는 시작을 키로 가리키는 것을 받습니다(`marks._hwpx_begin_of`/`_hwp5_begin_of`). 누름틀은 파일에 여러 문단 누름틀이 있으므로(HWP5·HWPX 모두
  쓰고 읽어서 확인) 하나로 이어집니다: 새 누름틀의 끝이 같은 목록의 뒤쪽 문단에 있어도 저장합니다. 하이퍼링크의 시작·끝이 다른 문단이면 400.
  시험: `tests/test_editor_fieldsplit.py`(서버, 두 형식, 새/있는 필드, 겹침, 가장자리), `test_editor_marks_e2e.py`(Enter, 되돌리기, 저장).
- **BIN_DATA 참조**: 그림·채우기·글머리표는 BIN_DATA 레코드의 **저장소 id**(`BinData/BINnnnn`의 번호, 레코드의 id 칸)를 가리키고 목록의 순번이 아닙니다
  ([스펙] 4.2.3 "BINDATASTORAGE에 저장된 바이너리 데이터의 아이디", 그림 정보 "BinItem의 아이디 참조값"; 표본 60개는 모두 두 값이 같습니다). 읽기·변환
  (`to_hwpx_head`)은 처음부터 그랬고, 어댑터가 올린 그림·차트에 순번을 쓰던 것을 저장소 id로 고쳤습니다. 시험: `tests/test_bindata_ids.py`(id 5·3 순서의 합성 파일).
- **압축 폭탄**: HWPX는 파일 수 10000, 파일당 256 MB, 전체 1 GB, 8 MB 넘는 파일의 압축률 500배까지(`hwpx/archive.py`의 상수, `HwpxError`)이고, ZIP 목록의
  크기를 먼저 보고 풀면서 바이트를 다시 셉니다(목록이 거짓이어도 막힘). HWP 5.0 스트림은 `records.decompress`가 1 MB씩 풀며 512 MB를 넘으면 `HwpError`,
  HWP 3.0 본문도 같은 한도입니다. 편집기 열기는 모두 400. 시험: `tests/test_inflate_limits.py`.
- 같은 시험이 찾은 500 하나: 새 각주의 자동 번호 형식이 틀리면(`furniture.check_item`) 400으로 거절.

- **Ctrl+S가 끝나지 않던 것**: 원인은 모달 대화상자였습니다. 선택한 개체에서 무작위 Enter가 개체 속성 대화상자를 열고(`syn1.hwpx` 시드 11), 대화상자가
  열려 있으면 `app.js`의 키 처리가 Ctrl+S를 그냥 돌려보내 아무 일도 없었고 브라우저의 "페이지 저장"이 뜰 수도 있었습니다. 지금은 `preventDefault`와 함께
  "열려 있는 대화상자를 닫은 뒤 저장하세요." 토스트를 띄웁니다(저장하지는 않음: 대화상자는 모달). 클라이언트 시험은 저장 전에 Escape로 열린 대화상자를 닫고,
  그래도 저장이 안 끝나면 실패하며(예전의 모델 직접 전송 우회는 없앰) 열린 대화상자·포커스·토스트를 보여 줍니다. 시험: `test_editor_marks_e2e.py`
  `test_ctrl_s_behind_an_open_dialog_...`.

확인했지만 재현하지 못한 것
- 끌기 중 멈춤: 같은 세션(`syn1.hwpx` 시드 11)이 개체 대화상자를 연 채 끌기를 이어 간 것이어서 그 상태에서 끌기·누르기·놓기를 직접 해 봤지만 페이지는
  멈추지 않았습니다. 클라이언트 시험을 3개 문서 × 시드 약 200개 × 단계 80으로 돌렸습니다(약 600세션, 합쳐 30분 이상). 무한 루프는 나오지 않았습니다.
  멈춤 감시를 넣었습니다: 단계가 45초 안에 안 끝나면 `Chrome.hang_stack()`이 `Debugger.pause`로 걸린 JS 함수 목록을 읽고 스크립트를 끝낸 뒤
  시험이 실패합니다(`Chrome.watch_hangs()`로 미리 디버거를 켜 둬야 하고, `tests/test_fuzz_client.py`의 감시 시험이 일부러 만든 무한 루프로 확인).
  한 번 세션 하나가 응답 없이 오래 걸렸으나(시드 17 근처) 같은 시드 단독 실행에서는 다시 나오지 않았고, 그때 어느 탭을 보고 있었는지 확실하지 않아 원인을 모릅니다.

## 바탕쪽, 각주/미주 모양, 구역 시작 쪽 번호

표시: [스펙] / [관찰] / [추정]. 서버·파일 형식 쪽과 브라우저 쪽(화면 표시, 바탕쪽 편집 모드, 대화상자, 조판 반영)을 모두 구현했습니다.

### 모델
- `sections[k].masterPages`: `[{key|tmp, type, pageNumber, pageDuplicate, pageFront, width, height, paragraphs}]` (`app/masterpage.py`).
  `type`은 BOTH/ODD/EVEN/LAST_PAGE/OPTIONAL_PAGE. `key`가 있으면 파일의 바탕쪽, `tmp`면 새 것, 목록에서 빠진 기존 것은 지워진다.
  내용은 보통 문단 목록(글, 표, 그림, 도형)이다. 머리말·꼬리말·쪽 번호·새 번호·감추기·각주/미주·구역/단 정의·필드·책갈피는 새로 넣을 수 없다(400).
  바탕쪽이 없는 구역은 앞 구역 것을 쓴다(앞 구역 바탕쪽 사용) [추정: 파일에 플래그가 없음].
- `sections[k].noteShapes`: `{footnote, endnote}`, 각각 `format`(17가지 + `SYMBOL` 0x80 + `USER_CHAR` 0x81), `userChar`, `prefix`, `suffix`, `sup`, `start`,
  `numbering`(CONTINUOUS/ON_SECTION/ON_PAGE; 미주는 ON_PAGE 불가), `place`, `beneath`, `lineLength/Type/Width/Color`, `above/below/between` (`app/notes.py`).
  파일과 다른 모양만 검사·저장하고 나머지 바이트는 그대로다. 모양이 바뀌면 구역의 각 노트(HWPX `footNote@suffixChar`와 안의 `autoNum`, HWP5 `fn  `/`en  `와 `atno`)도 같은 장식·번호 모양으로 고친다.
- `sections[k].pageStart`(구역 첫 쪽 번호, 0 = 이어서)도 이제 저장한다(HWPX `startNum@page`, HWP5 `secd` 바이트 20–21).

### 파일
- HWPX: `hp:secPr/hp:masterPage@idRef` → manifest → `Contents/masterPageN.xml`(루트 `hm:masterPage`, `hp:subList` 하나). 새 바탕쪽은 부분·manifest·spine·`masterPageCnt`를 만들고 지우면 모두 없앤다.
  검사기가 바탕쪽 부분(루트, type, subList, 참조)과 쓰이지 않는/없는 idRef를 검사한다. 이름·id는 [추정](실제 한글 파일을 보지 못함).
- HWP 5.0: `secd` 아래 `PAGE_BORDER_FILL` 뒤의 `LIST_HEADER`(34바이트) + 문단 [관찰: basic_바탕쪽.hwp, 양쪽 하나]. 레코드에 종류가 없어 k번째를 양쪽·홀수·짝수로 본다 [추정].
  홀수/짝수만 있으면 앞의 빈 목록을 채워 쓴다. 마지막 쪽/임의 쪽(확장 바탕쪽)은 쓰지 못해 400/`HwpError`.
- 변환: HWPX→HWP는 `writer.master_pages`, HWP→HWPX는 기존 변환기(순서로 종류 정함). 각주 번호 모양 0x80/0x81을 양쪽 변환기가 처리한다.
- FOOTNOTE_SHAPE는 28바이트(구분선 길이가 4바이트 INT32, 스펙 표의 26과 다름) [관찰]. 길이의 음수 값은 한글의 고르기입니다 [관찰: 한글 뷰어]: -1 = 5 cm, -2 = 2 cm, -3 = 단 너비의 1/3, -4 = 단 너비.
- 본문의 각주·미주 번호에도 앞/뒤 장식 문자가 붙습니다("1)") [관찰: 한글 뷰어, 각주]. 상호 참조의 번호에는 붙이지 않습니다 [추정].

### 시험
`tests/test_editor_master.py`(92개: 두 형식의 만들기/고치기/지우기, 홀짝, 그림·도형·표, 둘째 구역, 거부 값, 변환 양방향, 시료 basic_바탕쪽/각주미주, 노트 모양, 구역 시작 쪽 번호, 바이트 동일). HWP 시료는 레코드 스트림 기준 동일(복합 파일 틀은 새로 씀).

### 브라우저
- 바탕쪽 화면 표시(`layout.js` `mastersOn`, `flatten`): 양쪽/홀수/짝수(홀수·짝수가 양쪽을 덮음), 마지막 쪽, 임의 쪽(쪽 번호가 맞는 쪽). 마지막/임의 쪽은 `pageDuplicate`가 아니면
  기본 바탕쪽을 대신한다 [추정]. 감추기의 `바탕쪽`이면 그리지 않고, `pageFront`면 본문 위에 그린다. 바탕쪽 목록 `m<구역>:<k>`는 `model.js`가 문단 목록으로 색인하고(zone `master`)
  `serialize`가 저장 형태로 내보낸다. 구역 셸 비교(`sameShell`)는 `masterPages`를 무시하고, 쪽의 그림 캐시는 `pageKey`(어느 바탕쪽이 어떤 모양으로 걸리는지)로 구분해 본문 증분 조판은 그대로 쓴다.
- 편집 모드(`js/masterpage.js`): 쪽 → 바탕쪽… 대화상자(종류·임의 쪽 번호·겹치기·본문 앞, 만들기/고치기·지우기·앞 구역 바탕쪽 사용), 맥락 리본 탭 "바탕쪽"(닫기·지우기·넣기), 위쪽 띠, Shift+Esc.
  편집 중에는 캐럿이 바탕쪽 목록에 있고(`editor.masterEdit = {si, k}`, 캐럿에서 따라 정해짐: 되돌리기로 바탕쪽이 사라지면 저절로 끝남) 본문은 흐리게 그린다(`dimStart`).
  머리말·꼬리말·글상자와 같은 문단 목록이라 글, 표, 그림, 도형 넣기가 그대로 되고, 쪽 번호·머리말/꼬리말·각주/미주·구역 나누기·새 번호/감추기는 거부한다(서버도 400).
  바탕쪽이 없는 구역에서 만들면 앞 구역 것을 복사하지 않고 빈 쪽에서 시작한다 [추정]. HWP 5.0 문서는 양쪽/홀수/짝수만 고를 수 있다.
- 각주/미주 모양(`js/noteshape.js`): 쪽 → 각주/미주 모양… (번호 모양 17가지 중 십각형 원 둘을 뺀 15 + 기호 + 사용자 문자, 앞/뒤 장식 문자, 위 첨자, 시작 번호, 번호 매기기, 위치, 구분선 종류·굵기·색·길이, 간격 셋, 모든 구역에 적용).
  조판이 따라간다: 본문의 번호 표시와 노트 안 번호(`noteNumber`, 장식 문자와 위 첨자), 구역마다/쪽마다 새로 시작(쪽마다는 조판 뒤 번호를 다시 매겨 한 번 더 조판), 구분선 길이·선 모양(`noteRule`), 위/아래/사이 간격(`noteGaps`),
  미주 위치 `구역의 마지막`. 쪽마다 새로 시작이나 구역의 마지막이 있는 문서는 증분 조판 대신 전체 조판을 한다. 새 노트의 번호 장식은 구역의 모양을 따른다.
- 쪽 번호 매기기: 번호 모양 15가지(조판이 쓸 수 있는 전부)와 "구역의 시작 쪽 번호"(`pageStart`, 0 = 앞 구역에 이어서). 시작 번호는 이미 있는 `newNum`(새 번호로 시작)과 별도로 구역 첫 쪽에만 적용한다.
- 시험: `tests/test_editor_master_e2e.py`(바탕쪽 표시·편집·대화상자·저장 두 형식, 각주/미주 모양 대화상자와 조판 반영, 쪽마다 새 번호, 구역 끝 미주, 쪽 번호 대화상자와 시작 번호).

### 한계 / 하지 않은 것
- 각주 위치 `EACH_COLUMN`/`RIGHT_MOST_COLUMN`과 `beneath`(본문 바로 아래)는 저장만 하고 조판은 항상 쪽 아래 전체 너비로 둔다. 구분선 길이의 음수 값은 모두 단 너비의 1/3로 본다 [추정].
- 기호(SYMBOL) 번호의 네 문자(`* † ‡ §`)와 사용자 문자의 반복 규칙(번호만큼 반복)은 [추정]. 새 노트의 안쪽 번호 항목은 SYMBOL/USER_CHAR 모양이면 DIGIT로 적히고 화면은 모양을 따른다.
- 십각형 원 번호 모양은 파일에서 읽고 쓰기는 하지만 조판은 숫자로 그린다.
- 확장 바탕쪽은 HWP5에 쓰지 못한다. 바탕쪽 안 개체의 스타일 삭제 재번호는 HWPX에서 따라가지 않는다. 바탕쪽을 고치면 그 쪽에 걸리는 그림만 다시 그린다(본문 조판 불변).
- 실제 한글에서 열어 본 확인은 하지 못했다(뷰어를 쓰지 않음).

## 메모, 덧말 넣기, 글자 겹치기, 상용구

코드: `app/memo.py`, `app/textobj.py`(서버), `static/js/memo.js`, `textobj.js`, `textobj-draw.js`, `boilerplate.js`, `cmd-memo.js`, `static/memo.css`.
메뉴는 입력 > 메모 / 덧말 넣기 / 글자 겹치기 / 상용구와 검토 > 메모 넣기·메모 보이기, 리본은 입력 탭 "문자"와 검토 탭 "메모" 그룹.

### 메모
- 모델: `fieldBegin {fieldType:'MEMO', author, date, lists:[{paragraphs}]}` … 달린 글 … `fieldEnd`. 메모 안은 글자 모양을 지키지 않고 문단별 글만 다룬다.
- 저장([추정], 표본이 없다): [스펙] 컨트롤 ID `%%me`, DocInfo `MEMO_SHAPE`, 마지막 구역 끝의 `HWPTAG_MEMO_LIST`가 있다는 것만 공개돼 있다.
  이 편집기는 다른 필드를 본떠서 만든다. HWPX는 `hp:fieldBegin type="MEMO"`에 `hp:parameters`(Prop, Command, Author, CreateDateTime)와 안의 `hp:subList`,
  HWP는 `%%me` CTRL_HEADER(명령 `Memo:set:..:Author:wstring:..: Date:wstring:..:`)에 자식 LIST_HEADER와 문단, 인라인 필드 끝.
  MEMO_SHAPE와 MEMO_LIST는 쓰지 않는다. [관찰] 한글은 이 HWP 배치를 열지 못했다. **지금은 HWP 5.0에 한글이 쓰는 배치로 쓴다**(아래 "메모, 한글이 저장하는 모양 (15차)"); 이 문단의 HWP 쪽 설명은 옛 추측이고, 그 옛 배치는 읽기만 한다.
- 오른쪽 여백의 `#memo-pane`에 메모마다 풍선 카드(번호, 작성자 색, 작성자, 날짜, 달린 글, 내용 입력 칸)가 있고 달린 글 높이에 놓인다. 쪽에는 달린 글의 색 강조,
  점선, 오른쪽 가장자리의 번호 표시가 그려진다(인쇄에는 안 나온다). 내용 칸을 고치면(change) 저장 모양으로 바뀌고 Ctrl+Enter는 확정, Esc는 본문으로 돌아간다.
  머리 줄 더블클릭은 작성자·날짜 대화상자, ✕는 지우기. 이전/다음 메모는 창 끝에서 돌아 처음/끝으로. 보이기/숨기기는 `opendocs-memo-hidden`에 기억한다.
- 키: 메모 넣기 Ctrl+N, D([추정] 한글 단축키와 같은지 모름). 선택이 없으면 그 자리에 빈 달린 글로 넣는다. 작성자 기본값은 `opendocs-memo-author`(브라우저).
- 거부: 작성자 64자 초과·제어 문자·앞뒤 공백, 날짜가 `YYYY-MM-DD[ HH:MM[:SS]]`가 아님. 새 컨트롤이 아닌 기존 메모는 작성자·날짜가 바뀐 것만 고친다(안 바뀌면 바이트 그대로).
- 변환: HWPX 메모는 HWP로, HWP 메모는 HWPX로 `to_hwpx_body.py`, `writer.py`가 서로 바꾼다(작성자, 날짜, 내용 문단).

### 덧말 / 글자 겹치기
- [스펙] 덧말(`tdut`, 표 151): 본말 WSTR, 덧말 WSTR, 위치(0 위, 1 아래, 2 가운데), 크기 비율, 옵션, 스타일, 정렬(UINT32 5개). [관찰] `basic_덧말.hwp`는 비율 0, 옵션 4, 스타일 3.
  글자 겹침(`tcps`, 표 150): 글 WSTR, 틀 UINT8, 크기 INT8, 펼침 UINT8, 개수 UINT8, 글자 모양 id × 개수. [관찰] 한글은 개수 10에 `[모양, 0xFFFFFFFF × 9]`, 크기 -3을 쓴다.
  틀 9가지(`CHAR`, 원, 반전 원, 사각, 반전 사각, 삼각, 반전 삼각, 마름모, 반전 마름모)는 스펙 철자(`SHAPE_REVERSAL_TIRANGLE`)대로 쓴다.
- 이전에는 폭 0 자리 표시(점선 상자)였지만 이제 필드를 읽어 `inline` 항목으로 조판하고 고친다. 덧말이 위면 줄 높이가 커지고(`base`로 기준선을 맞춘다) 아래면 줄 아래에 그린다.
  해석하지 못한 덧말/겹침은 `inline`이 없는 채로 남아 이전처럼 동작한다.
- 글자 겹치기 안 글자 크기는 `clamp(1 + 크기/10, 0.4, 1.3)`배다([추정] 한글과 같은지 모름). 반전 틀은 색을 뒤집어 그린다.
- 덧말: Ctrl+N, T([추정] 한글 키와 같다고 봄) 또는 메뉴. 선택한 글이 본말이 된다. 개체를 고르고 Enter/더블클릭/오른쪽 단추는 고치기·지우기(본말은 남는다).
- 거부: 본말·덧말이 비었거나 200자 초과, 위치/정렬/틀이 목록 밖, 비율 0~200 밖, 겹치기 글이 비었거나 10자 초과, 크기 -128..127 밖, 모르는 글자 모양 id.

### 상용구
- 선택 글을 이름과 함께 등록(Alt+I)하고 목록(Ctrl+F3)에서 찾기, 넣기, 이름 바꾸기, 지우기. 저장은 브라우저 `localStorage`의 `opendocs-hwp.boilerplates`(`[{id,name,text}]`)뿐이고
  저장소나 문서 파일에는 쓰지 않는다. 이름은 중복·빈 이름을 거부한다.
- 넣기는 같은 문서를 연 채로는 글자 모양을 지킨다(메모리에 모양을 따로 기억). 다른 문서나 새로 불러온 뒤에는 글만 넣는다.

### 한계
- 메모와 MEMO 저장 모양은 [추정]이라 한글에서 열렸을 때 메모로 보이는지 확인되지 않았다. 한글이 쓴 메모 파일(표본 없음)은 못 읽는다.
- 메모 내용은 글자 모양, 표, 그림 없이 글만이다. 겹치는 메모 카드는 아래로 밀 뿐 선이 겹칠 수 있고 쪽을 넘나드는 메모의 카드 정렬은 단순하다.
- 덧말의 크기 비율·정렬 옵션은 값을 그대로 저장하고 그림은 단순화한다(중심 맞춤, 한 줄). 글자 겹치기는 10자까지, 한글의 틀 그리기와 크기는 [추정]이다.
- 상용구 목록은 브라우저마다 따로이며 서식 있는 상용구는 같은 문서 안에서만 된다.

## 양식 개체 (체크 상자, 라디오 단추, 명령 단추, 입력 상자, 콤보 상자, 목록 상자, 스크롤 막대)

서버는 `app/forms.py`, 읽기·쓰기 형식은 `hwp5/formobj.py`(레코드 형식은 `docs/hwp5-notes.md`의 "양식 개체"), 화면은 `js/forms.js`.
이전에는 HWP에서 `{kind: 'other', ctrlId: 'form'}`로 보이고 HWPX는 그리기 개체로 잘못 보였으며 HWP → HWPX 변환은 `control 'form' cannot be converted`로 실패했습니다.

### 모델
`{kind: 'form', form: 'check'|'radio'|'button'|'edit'|'combo'|'list'|'scroll', name, groupName, foreColor, backColor, borderType, drawFrame, enabled, charShape}`에
개체 공통 필드(`inline`, `width`, `height`, `pos`, `outMargin`, `zOrder`)와 종류별 필드를 더합니다.
- check/radio/button: `caption`, `value`(`UNCHECKED`/`CHECKED`/`INDETERMINATE`), `radioGroupName`, `backStyle`(`TRANSPARENT`/`OPAQUE`), `triState`.
- edit: `text`, `multiLine`, `align`, `readOnly`. combo/list: `items: [{text, value}]`, `selected`(선택한 값). scroll: `value`, `min`, `max`, `scrollType`.
- 새 개체는 새 컨트롤 규약(`tmp`, `cs`, `kind`, `inline: true`)을 따르고 빠진 필드는 기본값(`forms.NEW`: 크기·배경색·테두리 종류·이름)으로 채웁니다.
- 저장: `forms.EDITABLE`의 필드와 크기만 바뀐 것을 씁니다(어댑터는 내보낸 값의 `snapshot`과 비교). 안 바뀌면 바이트가 같습니다. 잘못된 값(값 집합 밖의 `value`,
  색, 255자 넘는 이름, 제어 문자, 크기 범위)은 400. HWPX는 속성·`hp:listItem`·`hp:text`·`hp:sz`만, HWP 5.0은 FORM_OBJECT의 속성 문자열에서 달라진 항목만 고쳐 다시 직렬화합니다
  (한글이 쓴 나머지 항목과 순서는 그대로). 다른 이름으로 저장(HWPX → .hwp)과 HWP → HWPX 변환은 양쪽 모두 됩니다.

### 화면
- `layout.js`에서는 `OBJECT_KINDS`에 `form`을 더해 글자처럼 놓이는 개체로 취급하고, `render.js`가 `renderForm`을 부릅니다. 글자 모양은 개체 자신의 `charShape`.
- 선택 상자는 □/✓ 뒤에 캡션, 라디오는 ○/◉, 명령 단추는 3D 틀(`borderType` 4, 볼록)과 가운데 캡션, 입력 상자·콤보·목록은 오목 틀(5)과 배경색, 콤보는 오른쪽 화살표 단추,
  목록은 항목 줄과 선택 줄 강조, 스크롤 막대는 화살표·막대. 배경은 `backStyle`이 `TRANSPARENT`가 아니면 `backColor`로 채웁니다(입력류는 항상). 틀은 `drawFrame`이고 [관찰] `borderType` 0이면 없음.
  `borderType`의 값 뜻(4 볼록, 5 오목, 1~3 평면)은 [추정]입니다.
- 누르기: 선택 상자는 선택됨 ↔ 선택 안 됨(`triState`면 불확정 포함), 라디오는 선택하고 같은 `radioGroupName`(없으면 `groupName`)의 다른 라디오를 끔(되돌리기 한 단계), 입력 상자는 개체 위에 입력칸
  (`#form-popup`)을 띄워 Enter(여러 줄은 Ctrl+Enter)나 포커스를 잃을 때 쓰고 Esc는 취소, 콤보 상자는 항목 목록을 아래에 띄워 고르기, 목록 상자는 줄 고르기, 스크롤 막대는 눌린 자리로 값 이동.
  눌러도 개체가 선택되므로(Delete로 지움) 두 번 누르거나 Alt+Enter로 "양식 개체 속성"을 엽니다(이름, 그룹, 설명 글, 값, 라디오 그룹, 내용, 항목, 크기(mm), 색, 테두리·사용 가능).
- 입력 → 양식 개체 하위 메뉴가 `insert.form.<종류>` 명령(`registry.define`, 리본 버튼은 없음(`noRibbon`): 입력 탭이 이미 좁은 창에서 가득 참)으로 캐럿 자리에 새 개체를 넣습니다.

### 한계
- 한글에서 양식 개체를 "편집 모드"와 "실행(채우기) 모드"로 나누는지 확인하지 못해 누르기는 항상 값을 바꿉니다. 명령 단추의 `command`(매크로)는 실행하지 않습니다.
- 입력 상자의 글자 수 제한·숫자만·암호 문자, 콤보의 직접 입력은 저장만 하고 동작하지 않습니다. 입력 상자는 한 줄/여러 줄 글을 그대로 그리고 줄 바꿈·스크롤은 하지 않습니다.
- 개체 속성 대화상자에서 글자 모양(`charShape`)·테두리 종류·위치·글 어울림은 고치지 않습니다. 새 개체는 글자처럼 취급(`treatAsChar`)으로만 만듭니다.
- 한글 뷰어에서의 표시는 확인하지 않았습니다. 시험: `tests/test_editor_forms.py`(속성 문자열 왕복, 레코드, 두 형식의 읽기·저장·거부, 변환, 선택적으로 hwpxlib 시험 파일은
  `OPENDOCS_HWP_FORM_SAMPLES`), `tests/test_editor_forms_e2e.py`(Chrome: 그리기, 눌러서 바꾸기, 라디오 그룹, 입력·콤보, 메뉴, 대화상자, 저장).

## 미리보기 그림과의 비교, 글꼴 대체, 저장된 줄 맞춤

한글이 모든 파일에 넣어 두는 미리보기 그림과 우리 화면(1쪽)을 숫자로 비교하는 개발 도구와, 그 결과로 고친 세 가지.

**측정 도구** `tests/preview_compare.py` (런타임 패키지 밖, 표준 라이브러리만)
- 미리보기: HWPX `Preview/PrvImage.png`, HWP 5.0 `PrvImage` 스트림 [관찰: 샘플은 GIF 14개, PNG 3개; 한 HWPX의 `.png`는 실제로는 JPEG이라 건너뜀]. PNG(모든 필터, 팔레트), BMP, GIF(LZW)를 직접 푼다.
- 우리 화면: 헤드리스 Chrome(`tests/cdp.py`)으로 편집기를 열어 1쪽만 캡처하고, 미리보기 크기로 면적 평균 축소한다.
- 점수: `ncc`(흐린 먹 지도의 정규화 상관, 주 점수), `rows`/`cols`(행/열 먹 분포 상관), 글줄 y 위치(미리보기 줄 중 1.5px 안에 우리 줄이 있는 수), `ink`(우리 먹 총량 / 미리보기 먹 총량).
- 150px 미만이거나 빈 미리보기는 건너뛴다(샘플 60개 중 30개; 대부분 hwplib 샘플에는 미리보기가 없다).
- 사용: `python tests/preview_compare.py SAMPLES_DIR --json 결과.json --png-dir 그림폴더` (그림: 미리보기 | 우리 | 겹침).
- 한계: 미리보기는 낮은 해상도에 안티앨리어싱이 다르고 쪽 가장자리가 약간 다를 수 있어, 절대값보다 전후 비교로 본다. 미리보기가 거의 빈 문서는 ncc가 높게 나온다.

**측정값(샘플 30개 점수화; 이전 → 이후)**: ncc 평균 0.7934 → 0.7985, cols 0.6502 → 0.6604, rows 0.7099 → 0.7099. 가장 좋아진 것: HeaderFooter 0.817 → 0.928, distribution.hwp 0.519 → 0.561(제목 글줄 폭이 미리보기의 85%에서 94%로).

**글꼴 대체** (`static/js/fonts.js`)
- `PROFILES`: HY견고딕/헤드라인/그래픽, 중고딕·휴먼고딕·양재·문체부, 견명조, 신명조·휴먼명조·한양명조, 맑은 고딕, 나눔, Noto/Source Han 등을 패턴으로 잡아, 글꼴 자신 → 별칭 → 대체 목록(맥 이름 뒤에 Windows·Linux 이름을 그대로 둠) → 일반 계열 순으로 쌓는다. 설치되지 않은 무거운 글꼴은 CSS `font-weight`(견고딕·헤드라인·그래픽·튼튼 800, 중고딕 500, 견명조 700)로 그린다. 원래 글꼴이 설치돼 있으면 가중치를 바꾸지 않는다(`isInstalled`: 캔버스 폭 비교). 가중치는 눈으로 고른 값이다 [추정].
- `drawsBoxes`(깨진 글꼴 거르기)는 그대로 쓴다. 대체 목록의 글꼴도 거른다.
- `glyphScale`: [관찰] macOS의 Apple SD Gothic Neo는 한글 음절 폭이 0.865em이라, 맑은 고딕 16pt 제목이 미리보기보다 15% 좁았다. 글꼴이 설치돼 있지 않으면 한글·한자 글리프를 최대 12% 늘려 음절 폭이 약 0.98em이 되게 한다. 조판(`charWidth`)과 그리기(`render.js`의 ratio)가 같은 값을 쓴다. 한글 쪽 실제 음절 폭(맑은 고딕 약 1em)은 제목 폭으로 거꾸로 짐작한 것이다 [추정].

**저장된 줄 맞춤** (`layout.js` `storedLines`)
- 고치지 않은 문단은 파일의 줄 나눔과 줄 폭을 그대로 따른다(줄 나눔은 바뀌지 않는다). 우리 글꼴이 더 넓어 줄이 폭을 넘으면, 이전에는 모든 advance를 균일 축소하고 글리프는 그대로 그려 겹쳤다.
- 이제 글리프(와 그 advance)만 비율 `sq`로 줄이고 자간은 유지한다: `sq = (줄 폭 - 자간 합 - 글자 아닌 것 폭) / 글리프 폭 합`. 0.6 아래로 내려가야 하면 예전처럼 전부 균일 축소한다. 그린 쪽은 `sq`를 장평에 곱한다(기존 한 줄 입력 SQUEEZE와 같은 방식).
- 편집한 문단(줄 정보가 없는)은 압축하지 않고 평소대로 다시 흐른다. 양쪽/배분 정렬 줄은 폭에 딱 맞게 줄이므로 `align`이 나눠 줄 여유가 없다. 줄이 폭보다 짧을 때는 늘리지 않는다(양쪽 정렬만 공백 분배).

**시험**: `tests/test_editor_layout_e2e.py::test_stored_line_is_squeezed_into_its_width`(120pt 견고딕·자간 -10%: 저장된 줄은 폭 안, 글리프만 줄어듦; 편집된 문단은 `sq` 없음). 성능 시험의 증분 = 전체 조판 비교는 그대로 통과.
**하지 않은 것**: 설치되지 않은 글꼴의 영문·숫자 폭 보정(한글보다 글꼴마다 달라 근거가 부족), JPEG 미리보기 해독, 글꼴 파일 번들.

**실제 신청서 양식으로 더 고친 것** (한글이 저장한 HWP 5.0 양식 2개, 미리보기와 비교; 파일은 저장소에 없음)
- 셀의 마지막 문단의 문단 아래 간격: [관찰] 한글은 셀 높이를 정할 때도, 셀 안 글을 세로 가운데/아래로 놓을 때도 마지막 문단의 아래 간격을 세지 않는다
  (아래 간격 10pt인 한 줄 셀이 가운데에 있고, 두 줄 셀의 줄 높이가 파일에 저장된 값과 같다). `placeList`가 `inner`(높이 - 마지막 문단 아래 간격)를
  함께 돌려주고, 표 셀의 필요 높이·세로 정렬과 글상자의 세로 정렬이 그것을 쓴다. 쌓이는 목록(각주, 머리말)은 `height` 그대로.
  양식 하나의 점수 ncc 0.517 → 0.692.
- KS 시대 글꼴의 넓은 기호와 공백: [관찰] HY견고딕·휴먼고딕 글에서 한글은 가운뎃점(·)을 전각으로, 공백을 반각(0.5em)으로 그린다("수집 · 이용 · 제공",
  오른쪽 정렬 "2026년    월    일"이 대체 글꼴보다 훨씬 넓다). `fonts.js` `ksWidth`: 이름이 HY/휴먼/한양/양재(및 신명조·중고딕 등)로 시작하고 설치되지 않은
  글꼴에서 공백 0.5em, `· ‥ … ° ± × ÷ § ¶` 1em(그리기는 좁은 글리프를 칸 가운데에 둔다). 가운뎃점 밖의 기호가 전각인지는 [추정]. 다른 양식 ncc 0.586 → 0.644.
  시험: `test_cell_ignores_the_after_spacing_of_its_last_paragraph`, `test_substituted_ks_fonts_have_an_em_wide_dot_and_a_half_em_space`.
  샘플 30개 점수는 그대로(0.7985).
- 빈칸의 폭: [관찰] 한글이 저장한 미리보기 그림(맑은 고딕, 모든 언어, 2000 굵게, 장평 100, 자간 -14 %, `useFontSpace` 끔, 가운데 맞춘
  한 줄 "가가가가 가가 가가가" 꼴: 음절 16개, 낱말 6개, 보통 빈칸 5개, 저장된 줄 폭 32632)을 82.2 HWPUNIT/픽셀로 재서 낱말 시작 위치에 최소제곱을 맞췄다.
  음절 advance 1756(0.878em), 빈칸 advance 740(0.37em; 0.5em + 자간 -0.14em = 720과 20 차이, 최소제곱의 오차 범위로 보고 720을 쓴다), 줄 먹 폭 약 31570. 우리 편집기(맥, 맑은 고딕이 없어 대체 글꼴)는
  음절 1658, 빈칸 246(대체 글꼴의 빈칸 글리프 약 0.26em + 자간 -0.14em), 줄 27758이라 낱말이 붙어 보였다. 그러므로 `useFontSpace`가 꺼진 보통의
  경우 U+0020은 어떤 글꼴이든 그려지는 크기의 0.5em에 그 언어의 자간 x 크기를 더한 폭이다(2000, 자간 -14 %는 720).
  `fonts.js` `spaceEm`, `layout.js` `charWidth`/`charSpacing`: 글꼴 폭이 아니라 0.5em이므로 대체 글꼴에 쓰는 `glyphScale`(음절 늘림)은 곱하지 않는다.
  * [추정] 장평은 다른 글자처럼 빈칸에도 곱한다(관찰한 줄은 장평 100이라 확인되지 않음).
  * [추정] `useFontSpace`가 켜지면 설치된 글꼴은 자기 빈칸 글리프의 폭을, 설치되지 않은 글꼴은 0.5em을 쓴다(없는 글꼴은 따를 폭이 없다).
  * 자간은 `charSpacing`(빈칸에도 적용)으로 글리프와 가른다: 저장된 줄을 폭에 맞춰 줄일 때는 글리프 부분(0.5em x 장평)만 `sq`로 줄고 자간은 남는다.
    최소 공백 줄임(`shrink`)과 양쪽 정렬의 늘림은 빈칸의 전체 폭을 다룬다(바뀌지 않음).
  * 다른 빈칸 문자: 묶음 빈칸(`hp:nbSpace`, 모델에서는 U+00A0)은 줄 끝에서 지워지거나 양쪽 정렬로 늘지는 않지만 폭은 보통 빈칸과 같다 [추정:
    글꼴 빈칸 글리프이던 이전 폭이 아니라 같은 규칙]. 고정폭 빈칸(`hp:fwSpace`, U+2007)은 이름대로 `useFontSpace`와 상관없이 항상 0.5em이고
    장평·자간을 받는다 [추정: 이전에는 자간 없이 0.5em]. 수의 하이픈(U+00AD)은 0. 줄 나눔·정렬에서 빈칸으로 다루는 것은 U+0020뿐(바뀌지 않음).
  * 조판, 그리기(`render.js`는 조판의 x 위치에 낱말을 놓는다), 캐럿·클릭 위치·선택·찾기 상자·탭·덧말·글자 겹치기·글자 격자·글머리·머리말/꼬리말·글상자·셀은
    모두 조판의 `charWidth`/`textWidth`를 쓴다. 따로 재는 곳은 글 워터마크(`textwm.js`, 빈칸 0.32em 근사)와 수식(`eqlayout.js`, 수식 글꼴 표)뿐이고
    한글 본문의 빈칸 규칙과 별개라 바꾸지 않았다.
  * 저장된 줄은 한글의 줄 나눔을 그대로 두므로 줄 안의 위치만 바뀐다. 새로 쓰거나 고친 문단은 빈칸이 넓어진 만큼(대체 글꼴 0.26em 대신 0.5em) 달리 나뉠 수 있다.
  * 시험: `test_space_is_half_an_em_plus_jagan_when_the_font_space_is_off`(맑은 고딕 굵게 20pt, 자간 -14 %, "가가가가 가가 가가가": 조판과
    그리기 모두 720, 묶음/고정폭 빈칸 720, 수의 하이픈 0), `test_font_space_uses_the_installed_faces_own_width`.

**한글이 저장한 서식 44개의 미리보기와 비교해 더 고친 것** (파일은 저장소에 없음; 1쪽을 같은 크기로 그려 블록 차이로 비교)
- 형광펜과 줄 위치: [관찰] HWPX의 `hp:markpenBegin`/`hp:markpenEnd`는 `textpos`에서 글자 위치를 차지하지 않는다(형광펜이 든 줄 다음 조각이
  글자 수 위치에서 시작; HWP 5.0에서는 형광펜이 본문 밖의 범위 태그). 8로 세던 탓에 줄 끝의 글이 다음 줄로 밀려 보이지 않았다.
  시작 표시는 뒤 글자와, 끝 표시는 앞 글자와 같은 줄에 둔다. 다른 표시(변경 추적 등)는 그대로 8 [추정].
- 쪽 번호: [관찰] 꼬리말 여백이 0인 서식에서 가운데 아래 쪽 번호는 본문 아래(아래쪽 여백 안)에, 기준선이 꼬리말 영역 위에서 1.45em 아래에 있다.
  꼬리말 영역이 그보다 작으면 이 자리를 쓴다. 쪽 번호의 빈칸("- 1 -")은 0.5em으로 그린다(미리보기의 줄표–숫자 간격 0.5–0.66em; 대체 글꼴의 빈칸은 0.22em).
- 쪽 테두리: [관찰] 종이 기준(HWP 속성 bit0 = 1, HWPX `textBorder="PAPER"`)으로 저장된 테두리를 한글은 본문에서 간격만큼 바깥에 그린다
  (서식 하나와 reader_writer_PageFunctions.hwpx; 왼쪽 8504 − 1417, 위 5668 + 4252 − 1417이 미리보기와 1px 안). 본문 기준(`CONTENT`)은 파일에서
  본 적이 없어 종이 가장자리에서 잰다 [추정]. 저장 값과 대화상자는 그대로. 맥 한글 뷰어는 쪽 테두리를 그리지 않아 뷰어로는 확인하지 못했다.
- 표 하나뿐인 문단: [관찰] 글자처럼 취급하지 않은 자리 차지 표만 든 문단(한글은 줄 정보를 쓰지 않는다)은 문단 위 간격 없이 문단 맨 위 + 바깥 여백에
  표를 두고, 다음 문단의 첫 줄은 표의 바깥 여백 바로 아래에 온다(그 문단의 위 간격도 없음). 19곳에서 다음 줄의 저장 위치가 표 + 여백과 정확히 맞고,
  위 간격 500인 두 서식에서 500을 더하면 어긋난다. 본문에만 적용; 셀 안은 예전대로 [추정].
- 대체 글꼴 굵기: [관찰] 미리보기와 먹 양을 비교해, 설치되지 않은 HY중고딕·휴먼고딕은 보통(400), 굴림·돋움(체)은 가늘게(300), 함초롬돋움 굵게는
  중간(500)으로 그린다(전에는 500/400/700: 먹이 한글보다 30–50% 많았고, 이제 맑은 고딕 서식과 비슷한 10–25%).
- 결과: 44개 중 42개가 미리보기에 더 가까워졌다(블록 차이 평균 0.69 → 0.63, 가장 크게는 0.84 → 0.51; 쪽 테두리·표 문단·함초롬 굵기는 그 뒤에 더함). 나머지 두 개의 차이는 캡처 위치의
  1px 미만 어긋남과 같은 크기였다.
- 남은 차이: 이중선(`DOUBLE_SLIM` 0.5mm는 한글에서 1px 두 줄이 3px 간격, `SLIM_THICK` 0.7mm는 2px 한 줄)이 우리 쪽은 더 흐리다. 없는 글꼴은 대체 글꼴
  모양 그대로(설치되지 않은 글꼴은 한글도 다른 글꼴로 바꿔 그린다).

**같은 44개, 2차: 선 모양과 글자 폭** (미리보기는 파일마다 축척이 다르다: 724폭 대부분은 A4를 0.993배, 730폭과 몇 개는 1.0배로 그림 — 같은 축척으로
찍어야 아래쪽이 7px까지 어긋나지 않는다. 화면 전용인 투명 선·쪽 모서리 표시는 끄고 비교)
- 여러 줄 선: [관찰] 맥 한글 뷰어에서 1·2·3·5mm 셀 테두리를 재 보니 이중선 `DOUBLE_SLIM`은 ¼·½·¼(선·틈·선), 얇고 굵은 `SLIM_THICK`은 ¼·¼·½,
  굵고 얇은 `THICK_SLIM`은 ½·¼·¼, 삼중선 `SLIM_THICK_SLIM`은 ⅙·⅙·⅓·⅙·⅙로, 위/왼쪽부터 놓이고 전체 폭이 선 굵기이며 테두리 선의 가운데에 걸친다
  (`render.js` `multiLineParts`). 굵기는 "1.0 mm"처럼 적어야 한다(뷰어는 "1 mm"를 무시했다).
- 가는 선: [관찰] 한글은 가는 선·점선·이중선의 각 선을 최소 1장치 픽셀, 검게 그린다(0.5mm 이중선은 1px 두 줄이 2px 간격). 1픽셀보다 가는 선은
  `vector-effect="non-scaling-stroke"` 1px로, 가로·세로 선은 `crispEdges`로 그리고 점선 단위도 화면 픽셀로 한다. 여러 줄 선은 4px 폭 아래로 줄이지 않는다.
- KS 글꼴의 칸: [관찰] 굴림·돋움·바탕·궁서(체), HY·휴먼·한양·양재·신명 글꼴은 한글 음절·한자·KS X 1001 기호를 1em 칸에, 빈칸을 0.5em에 놓고,
  '체' 글꼴은 ASCII도 0.5em 칸이다(굴림체 서식의 ‘가나다’처럼 따옴표로 싼 말은 따옴표마다 1em, "1234.5.6"은 반 em 여덟 칸). 여는 따옴표·괄호는 칸의 오른쪽,
  닫는 것은 왼쪽에 붙는다. 대체 글꼴로 그릴 때 이 칸을 쓰고 글자는 칸 안에 놓는다(`fonts.js` `ksWidth`/`ksAlign`). '체' 글꼴의 ASCII는 고정폭
  글꼴(Menlo/Courier New, `unicodeRange`로 ASCII만)로 그린다. 이름에 고딕·돋움·굴림이 든 글꼴(신명 태고딕 등)은 바탕 계열 이름이 섞여도 고딕으로 대체.
  [관찰] KS 글꼴의 U+2024(점 하나 리더, 서식에서 '가․나'처럼 씀)는 KS 가운뎃점처럼 1em 칸 가운데에 그린다.
- 맑은 고딕: [관찰] 미리보기의 한글 음절은 1em이다(32개 서식 390줄 맞춤: 늘린 대체 글꼴의 0.969em보다 0.032em 넓음). 없을 때 한글·한자를 1em 칸에 둔다.
- 함초롬바탕·함초롬돋움: 한글이 새 문서에 쓰는 이 두 글꼴은 맥 한글 뷰어가 함께 설치하는 글꼴 파일(HCR Batang/Dotum)의 글자 폭을 쓴다: 한글 음절·자모 0.97em,
  한자 1em, KS 기호와 화살표·수학·원 문자·상자·도형·CJK 문장부호 블록은 따로 적지 않으면 0.97em, ASCII와 나머지 문장부호는 표(`HCR_WIDTHS`, 1/1000em).
  굵은 글꼴도 폭이 같다. 설치되지 않았을 때 이 폭으로 줄을 짜고 대체 글꼴 글자를 그 안에 그린다. 함초롬바탕처럼 비례폭인 바탕 계열이 없으면
  ASCII 문장부호·따옴표·•·…는 Times 계열(`odh-punct-serif`)로 그린다(AppleMyungjo는 이것들을 전각으로 그려 •·괄호·마침표가 든 줄이 4–8% 넓었다).
- 빈칸과 장평: [관찰] 빈칸에도 장평이 적용된다(굴림체 장평 90%의 앞 빈칸 43개 뒤 글이 미리보기와 2px 안). 다만 라틴 전용 글꼴(HCI Poppy, 장평 95%,
  자간 -7%)의 앞 빈칸 32개 뒤 글은 한글에서 18px 오른쪽에서 시작했다 — 장평을 빼면 이쪽은 5px로 줄지만 앞의 경우가 18px 어긋나 두지 않았다(원인 미상).
- 굵기: [관찰] 한양중고딕은 보통(400)으로(중간 500은 미리보기보다 눈에 띄게 굵고 먹이 25% 많았다), 굵은 표시용 글꼴(HY견고딕 등)의 기호(○ □ ※)는
  가늘게 그린다(대체 글꼴의 굵은 ○가 작고 진한 고리가 됐다).
- 결과: 블록 차이 평균 0.445 → 0.382(축척을 맞춘 값). 44개 중 41개가 미리보기에 더 가까워졌다(가장 크게는 0.45 → 0.29). 하나는 그대로이고,
  0.01 나빠진 두 개는 글이 넓어져 맞았지만 1px 위치가 어긋나거나 세로선이 미리보기보다 1px 왼쪽에 놓였다.
- 남은 차이: 글자 모양(Windows의 ClearType·작은 크기 힌팅과 대체 글꼴), HY중고딕의 라틴 글자(한글 쪽이 약 0.12em 넓음, 서식 하나라 두지 않음),
  작성자 PC에 없던 글꼴(한글도 명조 같은 다른 글꼴로 그림), A3 쪽의 아주 작은 글자(미리보기는 1px 획으로 진하게 그림).

**같은 44개, 3차: 이 컴퓨터의 한컴 글꼴** (`app/localfonts.py`, `GET /api/localfonts`, `fonts.js` `registerLocalFonts`)
- 함초롬바탕·함초롬돋움(HCR Batang/Dotum, 보통·굵게)과 한컴돋움(Haansoft Dotum)은 한컴의 저작권 글꼴이라 저장소에 넣지 않는다(파일 다섯 개 합쳐 약 112MB).
  대신 편집기 서버가 이 컴퓨터에서 찾는다: `OPENDOCS_HWP_FONT_DIRS`의 폴더(PATH처럼 구분), 그다음 한컴 프로그램의 글꼴 폴더
  (macOS `/Applications/Hancom*.app/Contents/Resources/Hnc/Shared/TTF`, Windows `Program Files\H[Nn][Cc]*\Shared*\TTF`, Linux `/opt/hnc`).
  파일의 name 표(이름 1·16)로 가족을, OS/2 굵기와 head 스타일로 굵기·기울임을 읽어 (가족, 400/700, 기울임)마다 하나만 둔다. 복사하지 않고 요청 때 읽어 준다
  (토큰 필요, `Cache-Control: private, max-age=86400`). `OPENDOCS_HWP_LOCAL_FONTS=0`이면 찾지 않는다.
- 브라우저는 시작할 때 목록을 받아 `FontFace`로 'odh-local-<가족>'을 등록하고(아직 내려받지 않음), 문서를 열거나 탭을 바꿀 때 그 문서의 글자 모양이 쓰는
  글꼴만 첫 조판 전에 불러온다. 불러온 글꼴은 설치된 글꼴로 친다: `isInstalled`가 참이고 `fontStack` 맨 앞에 오며, 글자 폭 표(`HCR_WIDTHS`)와 대체 글꼴 대신
  글꼴 자체의 글리프와 폭을 쓴다. 문서를 연 뒤에 새로 쓰인 글꼴은 불러온 다음 다시 조판한다.
- 다른 시험은 대체 글꼴을 전제로 하므로 `tests/conftest.py`가 끈다. `tests/test_editor_localfonts.py`는 가짜 글꼴 파일로 찾기·내주기를,
  시스템의 고정폭 TrueType을 '함초롬바탕'으로 내주어 브라우저가 그 글꼴로 재는지를 본다.
- 결과(맥 한글 뷰어의 글꼴로): 함초롬 글꼴을 쓰는 서식 12개의 블록 차이 평균 0.369 → 0.335. 10개가 0.02–0.11 좋아졌고, 하나는 그대로,
  A3 쪽의 아주 작은 글자 서식 하나는 0.01 나빠졌다(먹이 이미 미리보기의 62%). 44개 전체는 0.382 → 0.372(13개 좋아짐, 30개 그대로, 1개 나빠짐).

### 조판 충실도 2차 (표 바깥 여백, 가는 선, 쪽 번호 자리)

표시 전용 작업이라 저장 바이트는 그대로입니다(JS 조판·그리기만 바꿨습니다). 측정은 두 도구로 했습니다.

**도구**
- `tests/preview_compare.py`(위): 미리보기 그림과 1쪽 비교.
- `tests/lineseg_compare.py`(새): 한글이 저장한 줄 정보(`lineseg`)와 우리 줄을 비교. 기본 모드는 이웃한 줄 쌍의 `y` 간격 대 `vpos` 간격(표본 60개에서 1pt 넘게 어긋난 쌍 0개:
  고치지 않은 문단은 저장된 `vpos`에 붙으므로 당연한 결과), `--measure`는 저장 줄을 끄고(`options.useStored = false`) 우리가 직접 조판한 줄 높이·기준선·글자 높이를 저장값과 비교.
  [관찰] 표본의 모든 줄이 `PERCENT`(150/160%)이고, 같은 줄 수로 맞는 986줄에서 줄 높이·기준선(0.85 em)·글자 높이가 한글 값과 정확히 같습니다(어긋난 6줄은 덧말·글자 겹침·수식 줄).
  그래서 줄 간격 종류(FIXED/BETWEEN_LINES/AT_LEAST)와 위아래 간격은 이 표본으로는 검증도 반증도 못 했습니다. 어긋남은 줄 높이가 아니라 아래 네 가지에서 나왔습니다.

**고친 것** (ncc = 미리보기와의 상관, 30개 표본)
1. 표 바깥 여백(`layout.js` `marginDx`) [관찰]: 한글은 단/문단 기준 왼쪽 맞춤 표를 바깥 여백 왼쪽(283 = 1 mm)만큼 오른쪽에서 시작하고(오른쪽 맞춤은 오른쪽 여백만큼 왼쪽에서 끝남),
   우리는 이 여백을 위쪽에만 반영했다(표가 724px 미리보기에서 3px 왼쪽). 종이/쪽 기준 위치는 정확한 오프셋으로 둠 [추정]. SimpleTable 0.691 → 0.954, inserting_image_cell 0.673 → 0.934(가는 선 포함),
   source 0.748 → 0.882, merging-cell 0.824 → 0.923.
2. 가는 선(`render.js` `border`) [관찰]: 한글은 0.1/0.12 mm 테두리를 어떤 배율에서든 온전한 1 장치 픽셀로 그린다(저장된 미리보기의 표 선이 검은 1px). 우리는 실제 굵기(100%에서 0.45px)라 옅은 회색이었다.
   0.2 mm 미만의 실선은 `stroke-width 1` + `vector-effect: non-scaling-stroke`. 점선·이중선은 그대로. 표 표본 점수가 함께 올랐다(위 값에 포함; 따로 끄고 잰 값은 없음).
3. 쪽 번호 세로 자리(`layout.js` flatten) [관찰 1파일]: 쪽 번호 "가운데 아래"는 꼬리말 영역 아래 끝에 붙는다(PageFunctions 미리보기: 숫자 가운데가 아래 끝에서 6.8pt 위, 이전 자리는 영역 가운데로 21pt 위).
   기준선 = 아래 끝 - 0.33 em로 맞췄다. 위쪽 위치는 그대로(근거 없음) [추정].

**전후 표** (`out/baseline.json` → 이 변경 이후, 30개): ncc 평균 0.7976 → 0.8267, cols 0.6575 → 0.7373, rows 0.7120 → 0.7189, 줄 위치 일치 122 → 122/170.
나쁜 5개 전: basic_그림 0.224, RectInRect 0.329, SimplePicture 0.377, PageFunctions 0.489, distribution 0.561. 후: basic_그림 0.224, RectInRect 0.329, PageFunctions 0.360, SimplePicture 0.377, distribution 0.561.
**나빠진 것은 PageFunctions 하나(0.489 → 0.360)**: 가는 선이 온전한 픽셀이 되면서, 우리가 엉뚱한 자리에 그리는 쪽 테두리(아래 첫째 항목)가 더 진하게 보이기 때문. 쪽 번호 자리는 맞아졌다.

**아직 어긋난 것과 이유**
- 쪽 테두리 위치 [관찰 1파일, 스펙과 충돌, 고치지 않음]: PageFunctions.hwpx(`textBorder="PAPER"`, 간격 1417)의 미리보기에서 한글은 테두리를 **본문 영역 바깥 1417**에 그리는데(x 7138..52380, 본문 8504..51024),
  우리는 종이 가장자리 안쪽 1417에 그린다. 스펙은 bit0 = 1이 "종이 기준"이라 하고 표본 60개가 모두 bit0=1·1417이다(테두리 없음). 한글이 PAPER를 본문처럼 그리는 것인지 이 파일만의 일인지 몰라 바꾸지 않았다. **한글 뷰어로 이 파일을 열어 확인 필요.**
- 줄 번호: 당시에는 그리지 않았다. 지금은 그린다(아래 "줄 번호").
- 글상자 안 세로 가운데: RectInRect 미리보기에서 한글은 글줄과 그 문단에 매인 도형(글 앞으로 놓기)의 아래 끝까지를 내용 높이로 보고 가운데 맞춘다(계산이 한글 위치와 일치: 위 6327 대 6280 HWPUNIT). 우리는 글줄만 센다. 개체가 든 글상자의 한 파일 관찰이라 고치지 않았다.
- SimplePicture: 그림 효과(그림자·네온·반사·부드러운 가장자리)가 있는 그림이 미리보기에서 종이 기준 위치보다 (+1255, +1165) HWPUNIT 아래·오른쪽이다. 효과 때문인지 모른다.
- distribution.hwp: 줄 피치가 저장된 vpos 간격(1652)보다 미리보기에서 0.5~1% 작다(아래로 갈수록 3~8px 어긋남). 다른 표본(MultiColumn 등)은 정확하므로 이 파일의 저장 줄 정보가 낡았거나 그림이 다르게 만들어졌을 것 [추정]. ① 같은 원문자 폭도 다르다.
- 글자 먹의 양(`ink` 0.3~0.9)은 우리 글꼴이 한글의 비트맵 글꼴보다 가늘어서이며 조판이 아니다. 글꼴 대체(위)는 건드리지 않았다.
- 그림 테두리(시도했다가 되돌림): changing-image·basic_그림의 그림은 미리보기에서 검은 테두리가 있는데 모델에는 없다. 그림 개체 속성의 앞 12바이트가 `0xC0000001`(굵기 0)이고 속성 0인 그림은 테두리가 없어 처음에는 이것이 테두리라고 보았으나,
  `hwp5/writer.py`의 주석은 한글이 테두리 없는 그림에도 0xC0000001을 쓴다고 하고(HWP→HWPX 변환 시험이 모델 `border`를 못 옮겨 실패) 상충해 되돌렸다. 테두리의 출처는 모른다.
- basic_그림: 미리보기에는 그림 1개뿐인데 우리는 4개를 1쪽에 그린다(나머지 셋은 효과가 있는 그림이라 한글이 다른 방식으로 둔 것으로 보이나 확인 못 함).

**시험**: `tests/test_editor_fidelity_e2e.py`(왼쪽/오른쪽 맞춤 표의 바깥 여백, 쪽 번호 기준선, 가는 선 SVG). 증분 조판 = 전체 조판(`tests/test_editor_perf.py`)은 그대로.

## 배포용 문서로 저장

보안 > 배포용 문서로 저장…(`security.distribution`). 파일 형식과 [스펙]/[관찰]/[추정]의 근거는 docs/hwp5-notes.md "배포용 문서 > 쓰기".

### 동작
- 대화상자(`js/distribution.js`): 저장할 파일 경로(기본 `<원래 이름>_배포용.hwp`, 같은 폴더; 저장한 적 없는 문서는 홈 폴더), 암호와 암호 확인(다르면 대화상자가 열린 채 오류),
  인쇄 제한, 복사 제한. 경로는 `.hwp`여야 합니다. 이미 배포용 문서로 열린(읽기 전용) 문서에서는 명령이 꺼집니다.
- 서버 `POST /api/doc/<id>/distribution` `{model, path, password, noPrint, noCopy}` → `{path, name, format, noPrint, noCopy, passwordSet}`
  (`Session.save_distribution`). 모델 적용 → 바이트 → HWPX면 `hwpx_to_hwp` → `make_distribution` → `validate_hwp` → 임시 파일에 써 `os.replace`.
  원본(`doc.path`)이나 이미 있는 배포용 문서는 거절(400). **열려 있는 문서는 바뀌지 않습니다**: 경로·이름·저장 표시는 그대로이고, 성공이든 실패든
  어댑터를 저장 전 바이트에서 다시 만들어(`_roll_back`, 키 재현) 편집기가 쥔 저장 안 한 편집과 어긋나지 않게 합니다. 그래서 `created`도 돌려주지 않습니다.
- 만든 파일을 편집기로 열면 읽기 전용이고, 제한 값이 있으면 복사·인쇄·저장·변환이 막힙니다(기존 동작 그대로). 제한이 없는 배포용 문서는 '다른 이름으로 저장'으로 일반 문서 사본을 만들 수 있습니다.

### 모델/코드
- 새 모델 필드는 없습니다. 라이브러리: `DistributionInfo`에 `password_hash`, `restricts_copy`, `restricts_print`, `check_password()` 추가, 상수 `RESTRICT_COPY/PRINT/MARK`,
  `restriction_word()`, `password_area()`, `build_stream(pad=)`, `make_distribution()`.
- CLI: `opendocs-hwp convert IN OUT.hwp --distribution [--password PW] [--no-print] [--no-copy]`(별도 하위 명령 대신 기존 `convert`의 옵션). 그 옵션들은 `--distribution` 없이 주면 오류.
- HWP 3.0 입력은 HWPX로 바꾼 뒤 HWP로 변환하고 배포용으로 만듭니다.

### 한계
- [추정] 암호 해시(SHA-1 16진)와 제한 비트 대응(bit0 복사, bit1 인쇄, bit15 표지)은 한글에서 확인하지 못했습니다. 한글이 암호를 어떻게 확인하고 배포용 설정을 푸는지 몰라 푸는 기능은 없고,
  `check_password()`는 우리가 쓴 파일만 검사합니다. 암호화 키가 문자열 앞 16바이트라 보안 기능이 아닙니다.
- 인쇄만 제한한 파일도 우리 편집기는 복사까지 막습니다(읽는 쪽 정책이 "비트가 있으면 모두 제한").
- 쓰기 결과를 한글(뷰어)로 열어 보는 것은 메인이 합니다.

### 시험
`tests/test_distribution_write.py`(왕복, 제한·암호·seed, ViewText = 실제 구역, 자리 채움 배치, PKCS#5/압축 안 한 파일, HWPX 경로, CLI, 서버 세션: 열린 문서 유지·거절 사례,
검증기, hwplib 표본 8개), `tests/test_distribution_e2e.py`(Chrome: 대화상자, 암호 불일치, 결과를 읽기 전용으로 다시 열기), `tests/test_editor_ui_e2e.py`(메뉴 항목 사용 가능).

## 문서 끼워 넣기 (입력 > 문서 끼워 넣기)

다른 HWPX·HWP 5.0·HWP 3.0 파일의 본문을 캐럿 자리에 끼워 넣습니다. 서버는 `app/insertfile.py`(변환)와 `app/insertcheck.py`(시험 적용과 진입점 `build`),
화면은 `js/insertfile.js`입니다. 표시: [스펙] 공개 스펙, [관찰] 한글이 저장한 파일, [추정] 추측. 한글에서 같은 기능이 정확히 어떻게 동작하는지(캐럿이 문단 가운데일 때
앞뒤 문단의 모양, 기본으로 켜진 옵션)는 확인하지 못해 아래에서 [추정]으로 적었습니다.

### 흐름
1. 명령 `insert.file`(입력 메뉴, 리본 없음, 읽기 전용 문서에서는 사용 불가, 단축키 없음: Ctrl+O는 이 편집기에서 "열기"입니다)이 파일 대화상자를 `insert` 모드로 엽니다
   (제목 "끼워 넣을 문서", 단추 "다음"). 파일을 고르면 옵션 대화상자(`#insert-dialog`: `#ins-char`, `#ins-para`, `#ins-style`, `#ins-page`)가 뜹니다.
   기본은 글자·문단·스타일 모양 유지 켬, 쪽 모양 유지 끔 [추정].
2. `POST /api/doc/<id>/insert` `{path, options: {char, para, style, page}, at: {cs, ps, st}, defs, bookmarks}`. `defs`는 편집기가 지금 가진 정의
   (`charShapes, paraShapes, tabDefs, borderFills, numberings, bullets, styles`), `at`은 캐럿 자리의 글자·문단 모양과 스타일, `bookmarks`는 이미 있는 책갈피 이름입니다.
   서버는 아무것도 기억하지 않고, 문서는 바뀌지 않습니다(그림만 `adapter.uploads`에 올라갑니다: 그림 넣기와 같은 길, 같은 그림은 한 번만).
3. 응답은 `{defs, added, sections: [{paragraphs, page?, cols?, pageBorder?, noteShapes?, masterPages?}], keepPage, dropped: [{what, why, count}], stats, ...}`.
   `defs`는 보낸 목록에 새 정의를 붙인 것입니다. 클라이언트(`applyInsert`)가 이를 문서에 넣고 문단을 끼워 넣어 `commit` 한 번 = 되돌리기 한 단계입니다.
   저장하면 새 모양·번호·스타일은 기존 길(`new_shapes`, `new_border_fills`, `numbering.plan`, `styles.plan_styles`)로, 새 컨트롤은 새 컨트롤 규약(`tmp` → `created`)으로 쓰입니다.
4. 결과 대화상자(`#insert-report`)가 끼워 넣은 문단·글자·개체 수, 새로 더한 정의, **끼워 넣지 못한 것**(`#insert-dropped`: 종류, 개수, 이유)을 보여 줍니다.

### 정의 맞추기 (`Definitions`)
- 글자 모양·문단 모양: 같은 값(`CHAR_EDITABLE`/`PARA_EDITABLE`의 필드)이 이미 있으면 그 번호를 쓰고 없으면 `{**모양, id: 새 번호, base: 0}`을 붙입니다(편집기가 모양을 파생할 때와 같음).
  편집기가 거절할 값(범위 밖 장평 등)은 기본 모양(0번)의 값으로 바꿉니다. 모양이 가리키는 테두리/배경·탭·번호·글머리표도 같이 옮깁니다.
- 테두리/배경(`borderFills`): 변·대각선·단색 채우기·대각선 방향만 옮깁니다(`base: 1`). **그러데이션·그림 채우기는 단색 또는 없음으로 바뀌고** 보고서에 "채우기"로 나옵니다.
- 탭 설정, 문단 번호·개요 번호(`numberings`, 글자 모양 번호도 옮김), 글머리표(`bullets`): 내용이 같으면 재사용, 아니면 다음 번호로 추가. **그림 글머리표는 글머리표 문자로** 바뀝니다.
- 스타일: 이름과 종류가 같은 스타일이 이 문서에 있으면 그것을 씁니다(한글처럼 이름으로 맞추고 이 문서의 정의가 이깁니다 [추정]). 없으면 새 스타일(문단·글자 모양과 다음 스타일 포함)을 붙입니다. 250개 한도.
- 옵션을 끄면: 본문 최상위 문단과 그 글자만 캐럿 자리의 모양(`at`)을 따릅니다. 표·글상자·각주 안의 문단은 그 개체의 것이라 모양을 유지합니다 [추정].
  스타일 유지가 꺼져 있어도 그 안의 문단은 이름이 같은 이 문서의 스타일을 씁니다.

### 컨트롤
- 문단, 목록, 컨트롤은 키를 버리고 `tmp`를 받습니다(`c`, `ctrlId`, `oid`, `lines`는 버림: 도형의 `oid`는 다른 문서의 번호라 겹칠 수 있음). 필드 끝(`fieldEnd`)은 같은 목록 안에서 짝이 되는 시작과 쌓는 순서로 맞춰 `begin`을 채웁니다
  (여러 문단 누름틀 포함).
- 그림: 이미지 바이트를 `adapter.uploads`에 올리고 `src`를 업로드 id로 바꿉니다. PNG·JPEG·GIF·BMP만 됩니다(WMF/EMF, OLE 미리 보기는 "그림 ... 읽을 수 없음"으로 빠짐).
  그림이 든 묶음 개체, 도형의 그림 채우기, 차트가 아닌 OLE는 빠집니다.
- 책갈피: 이름이 이미 있으면 `이름_2`, `이름_3`으로 바꾸고 같은 파일 안의 `#이름` 하이퍼링크도 따라갑니다. 연결 대상이 편집기 규칙(`marks.check_target`: http/https/ftp/mailto/#책갈피/스킴 없는 주소)에 안 맞으면
  링크만 빼고 글은 남깁니다. 하이퍼링크·누름틀·메모가 아닌 필드(날짜 등)는 글만 남깁니다.
- 도형: 저장된 크기와 행렬을 그대로 쓰도록 `honorMatrix`를 켭니다. 글상자 글은 사각형만 가질 수 있어 **다른 도형의 안의 글은 빠집니다**.
- 쪽 모양을 유지하지 않으면: 머리말·꼬리말·쪽 번호, 단 정의, 바탕쪽은 빠지고 보고서에 나옵니다. 찾아보기 표시, 알 수 없는 개체도 빠집니다.
  그 밖의 컨트롤(표, 도형, 수식, 차트, 양식 개체, 덧말·글자 겹침, 각주·미주, 자동 번호, 새 번호, 감추기, 책갈피, 누름틀, 숨은 설명)은 들어갑니다.
  양식 개체는 이 저장소의 표본에 없어서 서버 시험에서는 확인하지 못했습니다(편집기가 만든 것과 같은 길).
- **시험 적용**: 응답을 주기 전에 서버가 이 문서(`doc.base`로 다시 연 복사본)에 결과를 적용하고 저장해 검증기까지 돌립니다. 거절되면 먼저 구역 부속(바탕쪽, 각주 모양, 쪽 테두리)을 빼 보고,
  그래도 안 되면 컨트롤을 하나씩 따로 시험해 안 되는 것을 빼며(최대 300개까지 확인), 마지막에는 글만 넣습니다. 빠진 것은 모두 보고서에 나옵니다. 그래서 끼워 넣은 뒤 저장이 거절되는 일은 없습니다
  (복사본은 편집기가 아직 저장하지 않은 편집은 모르므로, 정의와 구역 키처럼 편집기의 것은 요청에 실린 값을 씁니다).

### 위치
- 쪽 모양 유지 끔: 본문 문단 목록에서만 됩니다(표·머리말·각주 안은 "본문에서만"). 캐럿 문단을 둘로 나눠 첫 문단은 앞 글에, 마지막 문단은 뒤 글에 이어 붙고 가운데는 따로 문단이 됩니다.
  앞(뒤) 글이 비어 있으면 그 문단은 끼워 넣는 첫(마지막) 문단의 문단 모양·스타일을 가집니다 [추정]. 다음 구역은 새 쪽에서 시작했으므로 그 첫 문단에 `pageBreak`를 겁니다.
- 쪽 모양 유지 켬: 캐럿의 구역을 둘로 나누고(구역 나누기와 같음) 사이에 파일의 구역마다 새 구역(`tmp`, 첫 문단에 `secd`(`from` = 이 구역의 구역 정의)와 필요하면 `cold`)을 넣습니다.
  새 구역은 파일의 쪽 설정(`page`), 쪽 테두리(`pageBorder`, 테두리/배경 번호는 옮김), 각주/미주 모양, 바탕쪽, 머리말·꼬리말·쪽 번호, 단 정의를 가집니다. 시작 쪽 번호는 이어서(0).
  캐럿 뒤의 글은 원래 구역을 복사한 새 구역에서 계속합니다(캐럿이 구역 맨 끝이면 만들지 않음).
- 캐럿은 끼워 넣은 내용의 끝에 놓입니다.

### 파일에 쓰이는 모양
새 컨트롤과 새 정의가 하는 일 그대로입니다: 한 가지 형식의 새 모양/스타일/번호는 저장할 때 DocInfo(HWP) 또는 head.xml(HWPX)에 붙고, 그림은 `BinData`에 새 항목으로, 새 구역은 `secd`를 복사한
뒤 쪽 설정을 덮어쓴 구역으로 갑니다. 형식 변환(HWPX ↔ HWP)도 같은 길을 가므로 저장 형식이 다른 경우도 됩니다(시험: 두 형식 × 두 형식).

### 한계 / 하지 않은 것
- 다른 문서의 글자 모양·문단 모양은 편집기가 다루는 필드만 옮깁니다(그 밖의 필드, 예를 들어 줄 간격의 일부 종류는 기본 모양 값). 그러데이션·그림 채우기, 그림 글머리표, 그림의 자르기·테두리 같은 세부
  속성은 새 그림 규약이 다루는 만큼만 옮깁니다.
- 변경 추적 표시는 옮기지 않고, 변경 내용이 있는 파일은 모두 적용한 최종본을 끼워 넣습니다(보고서에 나옴). 메모(`%%me`)의 작성자 정보, 연결선의 연결 대상, 한글의 문서 연결 필드는 옮기지 않습니다.
- 캐럿이 본문이 아니면(표 안 등) 거절합니다. 배포용 문서(복사 제한)에는 끼워 넣을 수도, 끼워 넣어질 수도 없습니다.
- 한글 뷰어에서 끼워 넣은 결과를 열어 본 것은 메인이 합니다.

### 시험
`tests/test_editor_insertfile.py`(서버: 만든 문서를 두 형식 × 두 형식으로, 옵션 끔, 같은 모양 재사용, 책갈피 이름, 구역 유지(가로 용지), 머리말·꼬리말, 잘못된 요청 400, 복사 제한 문서 거절,
거절된 저장 뒤 복원, 표본 전부를 편집기가 만든 문서에(글 흐름·구역) 그리고 다른 표본에 넣어 저장 → 검증 → 다시 열어 같은 글),
`tests/test_editor_insertfile_e2e.py`(Chrome: 메뉴, 파일 대화상자, 옵션, 보고서, 한 번에 되돌리기·다시 하기, 구역, 저장, 읽기 전용, 서버 오류).

## 메일 머지와 교정 부호

도구 → 메일 머지: 필드 넣기·고치기·지우기, 레코드 미리 보기, 데이터로 새 문서(또는 레코드마다 파일) 만들기. 코드: `app/merge.py`(서버), `static/js/merge.js`(클라이언트), 필드 읽기·쓰기는 `app/marks.py`.

### 메일 머지 필드
- 모델: `fieldBegin`/`fieldEnd` 쌍에 `fieldType: "MAILMERGE"`, `name`. 편집기에서는 `{{이름}}` 모양의 자리표시 글자(연한 파란 배경)로 보입니다. 이름은 1~100자, 중괄호·제어 문자 없음.
- HWP5: [스펙] 필드 id `%mmg`(바이트는 뒤집어 저장), CTRL_HEADER 뒤에 CTRL_DATA. [추정] 속성 0, 명령 문자열 = 필드 이름, 이름은 CTRL_DATA에도 넣음.
- HWPX: [스펙] `hp:fieldBegin type="MAILMERGE"`와 `hp:parameters`(`Prop`, `Command`). [추정] `Prop` 0, `Command` = 필드 이름, `fieldid` = id.
- [추정] 한글이 직접 저장한 메일 머지 표본이 없어 위 값은 모두 추측입니다. 한글이 이 필드를 메일 머지 필드로 읽는지는 확인하지 못했습니다(뷰어에서는 글자로 보일 것으로 예상).
- 명령: `merge.field`(캐럿이 필드 안이면 이름 고치기, 아니면 넣기), `merge.fieldDel`. 필드 바로 뒤의 캐럿은 필드 밖입니다(고치기와 새로 넣기를 구분하려고).

### 데이터
- CSV/TSV(UTF-8, BOM 있는 UTF-8, CP949 자동 판별, 구분자는 쉼표·탭·세미콜론 중 추정), 다른 HWP/HWPX의 첫 표(첫 줄이 필드 이름), 붙여 넣은 글.
- 한계: 20 MB, 레코드 20000, 필드 256. 문서로 합치기 1000 레코드, 파일로 만들기 5000 레코드. 고르는 창은 `/api/fs`에 `exts`, `dirsOnly`를 더해 파일 종류·폴더만 보이게 했습니다.
- 데이터 파일이 잘못이면 400과 한글 오류 문구. 템플릿에 있는데 데이터에 없는 필드는 빈 값으로 채우고 경고를 돌려줍니다.

### 합치기
- 새 문서 하나(`POST /api/doc/<id>/merge`, 저장하지 않은 문서로 열림, 쪽 나누기로 레코드 구분, 여러 구역 템플릿은 구역 나누기): 레코드마다 템플릿 전체를 복사해 필드를 값으로 바꿉니다. 복사할 때 개체 id, `instid`, 필드 id(`fieldid`, `beginIDRef`)를 새로 매깁니다. 표·그림·도형 안의 필드도 채웁니다.
- 레코드마다 파일: 고른 폴더에 고른 필드 값으로 이름을 짓고(금지 글자 정리, 겹치면 번호) 임시 파일에 써서 검증한 뒤 바꿔 놓습니다. 형식을 바꿔 저장할 수 있습니다.
- 미리 보기(`merge.preview`): 저장하지 않고 편집기의 문서를 레코드 값으로 바꿔 보여 주며 이전/다음으로 넘깁니다. 미리 보기 중에는 편집, 되돌리기, 자동 저장, 저장이 막히고 끝내면 원래 문서로 돌아옵니다.
- 값 정리: 제어 문자와 줄 바꿈은 공백으로.

### 한계
- 단일 구역 템플릿의 머리말·꼬리말·바탕쪽에 있는 필드는 첫 레코드 값만 씁니다(쪽마다 다른 값은 못 냄).
- 책갈피 이름은 복사본에서 겹칩니다. 연결선이 가리키는 개체 id는 새로 매기지 않습니다. HWPX 바탕쪽은 여러 구역일 때만 복사합니다.

### 교정 부호 (읽기만)
- [스펙] 필드 id만 있고(`%%*d`, `%%*a`, `%%*C`, `%%*S`, `%%*T`, `%%*P`, `%%*L`, `%%*c`, `%%*h`, `%%*A`, `%%*i`, `%%*t`, `%%*r`, `%%*l`, `%%*n`, `%%*e`, `%spl`, `%%mr`, `%sig`) 부호 모양·위치·글자에 미치는 영향은 어디에도 없습니다. 표본에서는 hwplib `basic_etc.hwp`의 `%unk` 필드(명령 `$RevisionSimpleChange;`) 하나뿐이었습니다.
- 그래서 넣기는 만들지 않았고(검토 → 교정 부호 넣기 없음) 읽기·표시·보존만 합니다. 두 형식에서 `REVISION_*` 필드로 읽고, 편집기는 "교정 부호 이름" 중립 표시만 그리며, 저장과 HWPX↔HWP 변환에서 필드를 그대로 둡니다. 모양은 지어내지 않았습니다.
- 고친 것: `writer.py`의 `FIELD_IDS`에서 `%%spl`, `%%mrg`를 `%spl`, `%%mr`로 바로잡고 `%sig`를 더했습니다.

### 시험
`tests/test_editor_merge.py`(서버: 데이터 읽기, 필드 저장·이름 바꾸기·지우기, 두 형식의 합치기, 구역, 경고, 파일 모드, 400), `tests/test_editor_merge_revision.py`(교정 부호 보존·변환), `tests/test_editor_merge_e2e.py`(Chrome: 필드 넣기·고치기·지우기, 고르기 창으로 CSV 고르기, 미리 보기, 문서·파일로 합치기). 공용 도구는 `tests/merge_lib.py`.

## 필드: 상호 참조, 문서 필드, 계산식, 찾아보기

태그: [스펙] 공개 스펙에 있음, [관찰] 한글이 저장한 시험 파일에서 확인, [추정] 위 둘로 확인하지 못해 이 편집기가 정한 것.

### 모델
- 필드는 모두 같은 `fieldBegin`/`fieldEnd` 쌍입니다. 새 종류는 `fieldType`이 `CROSSREF`(`%xrf`), `FORMULA`(`%fmu`), `DATE`(`%dte`), `DOC_DATE`(`%ddt`), `PATH`(`%pat`),
  `SUMMERY`(`%smr`), `USER_INFO`(`%usr`)이고 명령 문자열을 `command`에 담습니다(길이 2000 이하, 서버가 종류별로 접두사를 검사: FORMULA는 `=`, SUMMERY·USER_INFO는 `$`,
  CROSSREF는 `Crossref:set:`). 이전에는 `%smr`가 알 수 없는 필드였고 이제 `SUMMERY`로 읽습니다.
- 찾아보기 표시는 `kind: "indexMark"`(HWPX `hp:indexmark`, HWP5 `idxm`)에 `first`, `second`(각 255자 이하)가 있습니다. 새 컨트롤은 기존 규약(`tmp` → `created` → `~tmp`)을 따릅니다.
- 글 자리 규칙: 계산하는 필드(위 7종 중 `idxm` 제외)의 보이는 글은 필드 안의 보통 글이고, 저장할 때 그 글이 그대로 저장됩니다.

### 파일 모양
- HWPX [스펙+추정]: `hp:fieldBegin type="…"`에 `Prop`=8, `Command`(`xml:space="preserve"`) 매개변수, 끝은 `hp:fieldEnd beginIDRef`. 찾아보기는 `hp:indexmark` 아래 `hp:firstKey`, `hp:secondKey`.
- HWP5 [스펙]: `CTRL_HEADER` = 컨트롤 id + 속성 u32 + 속성 바이트 + 명령(WORD 길이 + WCHAR) + 인스턴스 id + 0, 끝은 글자 제어 코드 4. `idxm`은 id + 첫째 키(WORD 길이 + WCHAR) + 둘째 키 + 더미 WORD,
  본문에는 제어 코드 22. 쓰기(`hwp5/writer.py`)는 더미 WORD를 붙이도록 고쳤습니다.
- [관찰] 한글이 저장한 명령은 `basic_필드.hwp`의 `%smr`에서 `$author`(속성 8) 하나만 봤습니다. 나머지 종류의 명령 문법은 모두 [추정]입니다.

### 명령 문법 [추정]
- 문서 필드: SUMMERY `$title $author …`, USER_INFO `$user_name …`, PATH `$name $path`, DATE `yyyy-MM-dd`(15가지 날짜 모양 목록), DOC_DATE `created:` 또는 `modified:` + 날짜 모양.
- 계산식: `=식;모양`. 모양은 `#,##0.00`(쉼표 + 소수점 자리), `G`(자동, 최대 6자리). 식은 `A1`, 범위 `A1:B3`, `ABOVE LEFT BELOW RIGHT`, 사칙·`^`·`%`·비교, 함수
  SUM AVG PRODUCT MIN MAX COUNT ABS INT TRUNC ROUND ROUNDUP ROUNDDOWN SQRT MOD POW EXP LN LOG SIGN CEILING FLOOR PI IF AND OR NOT(인자 구분은 `,` 또는 `;`).
  빈 칸·글 칸은 0으로 세지 않고 건너뜁니다. 오류는 글 `#0으로 나눔`, `#순환 참조`, `#수식 오류…`로 빨갛게 보입니다.
- 상호 참조: `Crossref:set:<길이>:Kind:wstring:<n>:<종류> Target:wstring:<n>:<책갈피> Show:wstring:<n>:<page|number|text|pos>`(누름틀과 같은 `이름:wstring:길이:값` 목록). 표·그림·수식·각주·미주·제목은
  보이지 않는 책갈피 `_Ref<n>`을 붙여 가리킵니다(차례의 `_Toc<n>`과 같은 방식).
- 찾아보기: 만든 곳을 표시하는 책갈피 `_IdxBlock<n>_<옵션>` / `_IdxEnd<n>` [추정].

### 편집기
- 계산하는 필드는 조판 뒤에 다시 계산합니다(`docfields.js` settleFields, 최대 3번 반복, 같은 되돌리기 단계 안에서 문서를 바꿔 끼움). 열 때는 계산한 값이 문서를 "고침" 상태로 만들지 않습니다
  (`editor.saved`를 맞춤). F9(`field.refresh`)은 한 되돌리기 단계로 모두 새로 만듭니다. 필드 한가운데서 Enter는 필드 뒤에서 줄을 나눕니다(서버가 시작과 끝을 한 문단에 요구).
- 입력 > 필드 입력(`insert.field`), 상호 참조(`insert.xref`: ⌘/Ctrl+클릭으로 대상으로 이동, 대상이 없으면 `오류! 참조 대상을 찾을 수 없습니다.`를 빨갛게),
  찾아보기 표시(`insert.indexmark`: 선택한 글이 첫째 키 기본값), 찾아보기 만들기(`insert.index`, 새로 고침 `insert.indexrefresh`: 차례처럼 보통 문단으로 만들고 ㄱ·ABC·숫자 묶음 머리글,
  둘째 키 들여쓰기, 쪽 번호와 연속 쪽 묶음 `3–5`, 채움 모양 선택). 표 > 계산식(`table.formula`, 표 안에서만). 날짜/시간 넣기는 그대로 글을 넣고 "날짜 필드로 넣기" 확인란만 추가했습니다.
  표 > 블록 합계·평균·곱은 그대로(필드 없이 숫자만 씀).
- 새 명령은 메뉴에만 있고 리본 버튼은 없습니다(`noRibbon`).

### 한계
- 한글에서 위 새 필드를 열어 보지 않았고(뷰어 확인 안 함) 명령 문법이 한글과 같은지는 알 수 없습니다. 한글이 쓴 `CROSSREF`·`FORMULA`는 모양이 다르면 글만 보이고 새로 계산하지 않습니다.
- 계산식은 같은 표 안의 칸만 읽고 한글의 모든 함수(통계·재무)는 없습니다. 상호 참조는 쪽 번호·번호·내용·위/아래만, 바깥 문서 참조는 없습니다.
- 찾아보기 표시는 본문(머리글·각주 제외)만 모읍니다.
- 시험: `tests/test_editor_docfields.py`(서버, 두 형식, 변환), `tests/test_formula_engine.py` + `tests/formula_check.mjs`(node), `tests/test_editor_docfields_e2e.py`(Chrome: 대화상자, 실시간 갱신, 되돌리기, 저장).


## 편집 편의 기능 (모양 복사, 문단 첫 글자 장식, 글자 바꾸기, 골라 붙이기, 조판 부호 지우기, 자동 고침)

여섯 기능 모두 명령만 있고 리본 버튼이 없습니다(`noRibbon`, 메뉴 전용). 코드는 `js/editconv.js`(모양 복사·글자 바꾸기·조판 부호·붙이기), `js/dropcap.js`, `js/textconv.js`,
`js/htmlpaste.js`, `js/autocorrect.js`, 명령 정의는 `js/cmd-conv.js`, 메뉴 자리는 `js/cmd-layout.js`(편집: 골라 붙이기·조판 부호 지우기, 서식: 모양 복사·글자 바꾸기·문단 첫 글자 장식, 도구: 자동 고침).

### 모양 복사 (Alt+C)
- 선택이 없으면 대화상자(글자 모양 / 문단 모양 / 둘 다 / 스타일)로 캐럿 자리의 모양을 `editor.shapeClip`에 담고, 선택이나 표 셀 블록이 있으면 담아 둔 모양을 입힙니다.
- 새 모양은 기존 `editor.derive(table, baseId, changes)`로 만듭니다. 모양 표에 덧붙이기만 하므로 저장할 때 새 정의로 쓰입니다(두 형식 같음). 파일 형식에 새로 생기는 것은 없습니다.
- 한 번에 되돌립니다. 표 셀 블록은 블록을 유지한 채 각 셀 문단의 문단 모양을 바꿉니다.

### 문단 첫 글자 장식
- 모델: 글상자 `shape` 항목에 `dropcap: 'DoubleLine'|'TripleLine'|'Margin'`(2줄/3줄/여백). 항목은 문단에 붙은(`vertRelTo`/`horzRelTo` PARA, 오프셋 0) 어울림(`textWrap` SQUARE) 글상자이고
  첫 글자는 문단에서 빠져 글상자 안 문단으로 갑니다. 2줄/3줄은 상자 높이가 첫 줄 높이의 2배/3배, 여백은 2줄 높이에 `horzOffset`을 음수로 해 왼쪽 여백에 놓습니다.
  글꼴·글자 색·면 색·테두리·본문과의 간격(`outMargin`)을 고르며, 없음을 고르면 글자를 문단에 되돌립니다(뒤따르는 글의 글자 모양으로).
- 저장: 서버 `app/objects.py`의 `check_new_shape`가 `dropcap`을 검사하고(값 집합 밖, 글 없는 개체, 글자처럼 취급은 400) `dropcap.py`가 값·표시를 맡습니다.
  - HWPX: 개체의 `dropcapstyle` 속성. [관찰] 한글 파일에는 `None`으로 있습니다. `DoubleLine`/`TripleLine`/`Margin` 값은 OWPML 열거형에서 온 [추정]입니다.
  - HWP 5.0: 공개 스펙(표 69 개체 공통 속성)에는 첫 글자 장식 항목이 없고 비트 0..28까지만 정의됩니다 [스펙]. 한글이 어디에 쓰는지 알 수 없어 비워 두었습니다 [추정].
  - 두 형식 공통: 개체 설명 글에 `문단 첫 글자 장식(2줄|3줄|여백)` [추정]. 읽을 때 `dropcapstyle` 속성이나 이 설명에서 `dropcap`을 복원하므로 HWP 5.0 ↔ HWPX 변환
    (`hwp5/to_hwpx_objects.py`가 `dropcapstyle`을 내보냄)과 다른 이름으로 저장에서도 유지됩니다.
- 한글이 이 개체를 글상자로 보는지 문단 속성으로 보는지는 확인하지 못했습니다 [추정]. 한글에서는 일반 글상자(어울림)로 열릴 것이고 장식으로 인식되는지는 모릅니다.
- 한계: 본문 문단에만(표 안 제외), 글로 시작하는 문단에만, 한 문단에 하나. 어울림은 줄 배치를 다시 계산하는 문단에서만 적용됩니다.

### 글자 바꾸기
- 대문자/소문자/단어 첫 글자만 대문자, 전각 ↔ 반각(ASCII, 공백↔U+3000, 통화 기호, 반각 가타카나(탁점 결합), 반각 한글 자모 ↔ 호환 자모). 글자 수가 바뀌는 변환(ß 등)은 그 글자만 둡니다.
  글자 모양은 런마다 유지되고 한 번에 되돌립니다. 한글 ↔ 한자는 아래 "한글 ↔ 한자 바꾸기"를 보세요.

### 골라 붙이기 (Ctrl+Alt+V)
- 원본 형식 유지 / 텍스트만 / 현재 모양에 맞춤. 시스템 클립보드의 HTML(굵게·기울임·밑줄·취소선·위/아래 첨자·크기·색·배경·글꼴·정렬·표)은 `DOMParser`로 읽습니다(스크립트는 실행되지 않음).
  `navigator.clipboard.read()`가 1.5초 안에 답하지 않거나 막히면 직접 복사한 것(`editor.lastCopy`)이나 붙여넣기 이벤트를 씁니다.
- 한계: 링크는 글자만, `colspan`/`rowspan`은 칸 하나씩으로 펼침, 표 안의 표 없음, 목록은 글머리 글자를 본문에 넣습니다.

### 조판 부호 지우기
- 컨트롤 종류별 체크 상자(`CATEGORIES`)를 보여 주고 고른 것을 선택 범위(없으면 문서 전체)에서 한 번에 지웁니다. 되돌리기 한 단계.

### 자동 고침
- 기본 표(`DEFAULT_RULES`), 편집 대화상자, `localStorage`(`opendocs-hwp.autocorrect`)에 저장, 켜기/끄기. 낱말은 바꾸지 않고 기호·표기만 고칩니다. 기호로 끝나는 규칙은 바로,
  글자·숫자로 끝나는 규칙은 다음 글자가 낱말을 끝낼 때 바꿉니다. 가장 긴 규칙이 이깁니다.

### 시험
- `tests/test_editor_dropcap.py`(두 형식 × 세 장식의 저장·읽기, 속성·설명, 변환, 잘못된 값 거부, 지우기), `tests/test_editor_convenience_e2e.py`(Chrome: 메뉴 전용, 여섯 기능, 변환 단위 시험).
- 한글 뷰어에서의 표시는 확인하지 않았습니다.

## 그림 속성(밝기·대비·효과·투명도), 그림 효과, 쪽 배경 그림과 워터마크

서버 `app/picfx.py`, 화면 `static/js/picfx.js`(SVG), `picfxdlg.js`(개체 속성 대화상자의 그림 줄), `borders.js`(쪽 테두리/배경의 "배경 그림" 탭, 쪽 > 워터마크).
공개 스펙은 표 32·표 107~115(HWP 5.0 그림 정보와 그림 효과), HWPX는 `hc:img`와 `hp:effects`입니다.

### 모델
- 그림 항목: `bright`, `contrast`(-100..100), `effect`(`REAL_PIC`/`GRAY_SCALE`/`BLACK_WHITE`/`PATTERN8x8`), `alpha`(투명도 %, 0..100, HWP 5.0에서 테두리가 있는 그림은 `null`),
  `fx`(`shadow`/`glow`/`softEdge`/`reflection` 가운데 있는 것만). 효과 값은 HWPX 속성과 같은 이름·단위입니다: 반경·거리는 HWPUNIT(100 = 1pt), 방향은 도,
  `alpha`류는 0..1 **투명도**, 색은 `{rgb:[r,g,b], mods:[[종류, 값]]}`(`mods`는 표 115 색 효과, 예: `SAT_MOD` 1.75). `fx`가 없으면 읽을 수 없는 효과(RGB가 아닌 색 등)가 있는
  그림이라 대화상자가 효과 줄을 막고 저장도 건드리지 않습니다. 새 그림은 모두 기본값(`0, 0, REAL_PIC, 0, {}`)으로 만들고 다른 값이면 저장 때 쓰입니다.
- 쓰기: 내보낼 때의 값(`obj_base[키]["pic"]`)과 다른 것만 씁니다. 밝기·대비·효과·투명도는 바뀐 필드 하나씩, 효과는 **바뀐 종류 하나씩**(`None`이면 지움). 안 바뀐 종류는 바이트·XML 그대로입니다.
  값 검사(범위, 열거, NaN, 색 배열)는 `picfx._check_*`가 하고 400을 돌려줍니다. 안 바뀐 파일은 HWP는 스트림이, HWPX는 파트가 같습니다(시험).

### 파일 배치
- HWPX: `hc:img@bright/contrast/effect/alpha`, `hp:effects` 아래 `hp:shadow`(style, alpha, radius, direction, distance, alignStyle, rotationStyle + skew, scale, effectsColor), `hp:glow`, `hp:softEdge`,
  `hp:reflection`(alignStyle, radius, direction, distance, rotationStyle, fadeDirection + skew, scale, alpha start/end, pos start/end). [관찰: reader_writer_SimplePicture.hwpx에 네 가지가 모두 있음]
- HWP 5.0: SHAPE_COMPONENT_PICTURE 레코드. 68..72 그림 정보(밝기 i8, 대비 i8, 효과 u8, BinItem u16), 73 "테두리 투명도", 74 instance id, 78 효과 플래그 u32와 효과 블록(그림자 44+색,
  네온 8+색, 부드러운 가장자리 4, 반사 56), 맨 끝에 원본 크기 8바이트. 반사 블록이 스펙(53)보다 3바이트 많은 것은 기존 writer와 같음 [관찰]. 효과 블록 바이트 배치는 쓰던
  `SectionWriter.picture_effects`를 그대로 씁니다(HWPX 요소를 만들어 그 함수에 넣음). 한 종류만 바뀌면 그 블록만 새로 만들고 나머지 바이트는 둡니다. [관찰: basic_그림.hwp의
  그림 4개가 그림자·네온·반사 조합을 가짐, hwplib 시험 파일 가운데 밝기·대비·효과가 0이 아닌 그림은 없었음]
- 변환: HWPX ↔ HWP 5.0 모두 같은 값으로 옮깁니다(시험). `PATTERN8x8`은 기존대로 3으로 씁니다(스펙 표 32에는 4라고 되어 있어 어느 쪽인지 [추정], 읽을 때는 3 이상을 모두 `PATTERN8x8`로 봄).

### 추정(뷰어 확인 필요)
- **투명도(`alpha`) 위치 [추정]**: HWPX는 `hc:img@alpha`(0..255로 보고 `alpha = round(퍼센트 × 255 / 100)`). HWP 5.0 공개 스펙에는 그림 자체의 투명도 칸이 없고 73번 바이트가 "테두리 투명도"뿐입니다.
  테두리가 없는 그림에서는 그 바이트가 쓰이지 않으므로 거기에 그림 투명도를 넣었습니다(HWPX → HWP는 `lineShape` 굵기가 0이면 `img@alpha`, 아니면 `lineShape@alpha`;
  HWP → HWPX는 그 반대). 테두리가 있는 HWP 5.0 그림은 투명도를 쓸 수 없어(`alpha: null`) 바꾸면 400입니다. 한글이 정말 이렇게 읽는지는 모릅니다.
- **워터마크 효과 [추정]**: `effect = REAL_PIC`, `bright = 70`, `contrast = -70`(그림을 흐리게 하는 한글의 "워터마크 효과" 미리 정한 값으로 기억하는 값). 대화상자의 "워터마크" 선택은
  이 값을 칸에 채울 뿐이고, 파일에는 밝기·대비·효과로만 남습니다. 파일의 값이 70/-70이면 대화상자가 "워터마크"로 보여 줍니다.
- 효과의 `alpha`는 투명도로 읽습니다 [관찰: 반사 끝 투명도 0.997은 OOXML의 "tight reflection" 끝 불투명도 0.3%와 맞음]. 그림자 `direction`은 도(시계 방향, 45 = 오른쪽 아래), 효과
  단위는 HWPUNIT(그림자 흐림 600 = 6pt)로 읽는 것은 [추정]입니다. 안쪽 그림자(`INSIDE`)는 화면에서 바깥 그림자처럼 그립니다.

### 화면
- `picfx.js`의 `decoratePicture`가 그림을 `<g filter mask opacity>`로 감쌉니다. 밝기·대비·효과는 `feColorMatrix`(채도 0)와 `feComponentTransfer`(선형: 기울기 1 + 대비/50(대비 ≥ 0)
  또는 1 + 대비/100, 절편에 밝기/200, 흑백은 이산 0/1), 투명도는 `opacity`, 부드러운 가장자리는 가장자리를 `feGaussianBlur`로 뭉갠 마스크, 그림자·네온은 `SourceAlpha`를
  흐리고 옮기고 색을 입힌 `feFlood` 합성(한 필터 `data-fx="shadow,glow"`), 반사는 세로로 뒤집어 아래에 한 번 더 그리고 시작/끝 투명도의 그러데이션 마스크를 씌웁니다.
  어느 것도 없는 그림은 예전 마크업 그대로입니다. 모두 한글 모양의 근사입니다.
- 개체 속성 대화상자(그림): "그림 효과"(원래 그림/회색조/흑백/워터마크 [+ 8x8 패턴이 있을 때]), 밝기, 대비, 투명도, 그림자·네온·부드러운 가장자리·반사 줄(체크와 값, 값을 안 건드리면 파일의 값 그대로).
  바뀐 값만 `patch.pic`으로 `setObject`에 가고 되돌리기는 한 번입니다.

### 쪽 배경 그림, 워터마크
- 배경 그림은 `doc.borderFills[id].image = {src, mode, bright, contrast, effect, dim}`입니다(`dim`은 서버가 내보낼 때 붙이는 그림 픽셀 크기, 타일링에 씀). `mode`는 `IMAGE_MODES` 16가지.
  새 테두리/배경 항목(`new_border_fills`)은 `image`를 받고(`check_fill_image`가 검사), HWPX는 `hc:fillBrush/hc:imgBrush@mode/hc:img`, HWP 5.0은 BORDER_FILL 채우기 종류 비트 1(그림 6바이트: 방식,
  밝기, 대비, 효과, BinItem)로 씁니다. 그림은 올린 것(`u1`, 두 형식에서 BinData로 저장) 또는 문서에 이미 있는 그림입니다. 파일에 있던 배경 그림의 밝기·대비·효과도 이제 읽습니다
  [관찰: 한글 파일의 `imgBrush` 모드/효과, 변환은 이미 같은 값을 옮김]. 클라이언트 `borderFillWith`는 새 `image` 인자를 받고, 채우기 색만 바꾸면 그림은 빠지며, 선만 바꾸면 그림이 남습니다.
- 쪽 테두리/배경 대화상자의 "배경 그림" 탭: 파일 고르기, 그림 없음, 채우기(바둑판식, 위/아래 가로 반복, 왼쪽/오른쪽 세로 반복, 크기에 맞추어, 확대, 가운데·위·아래·왼쪽·오른쪽 놓기),
  그림 효과(원래/회색조/흑백/워터마크 효과), 밝기, 대비. 홀수/짝수 쪽을 고르면 그 쪽의 그림을 보여 줍니다.
- **쪽 > 워터마크 넣기…**(`page.watermark`, 메뉴 전용), **워터마크 지우기**(`page.watermarkDel`): 그림 파일을 고르면 지금 구역의 모든 쪽(`BOTH`/`EVEN`/`ODD`) 배경 그림으로
  가운데(`CENTER`) 놓고 워터마크 효과(밝기 70, 대비 -70)를 줍니다. 쪽 테두리 선과 배경색은 그대로 둡니다. 큰 회색 글자로 된 글 워터마크는 만들지 않았습니다. 한글이 이 명령을 어떻게 만드는지
  공개 자료로는 알 수 없어, 파일 형식에서 확인되는 방법(쪽 배경 그림 + 워터마크 효과)을 골랐습니다 [추정].
- 그림 그리기(`fillImage`): `TOTAL`은 상자에 늘리고, 놓기 모드는 그림의 원래 크기(96 dpi 픽셀 × 75)로 놓아 상자로 자르고, 타일은 `<pattern>`(전체·가로 띠·세로 띠)입니다. `ZOOM`은
  상자를 덮도록 키웁니다 [추정]. 크기를 모르는 그림은 상자에 맞춥니다.

### 한계
- 효과는 최상위 그림만(묶음 안의 그림, OLE 제외). RGB가 아닌 효과 색(스키마·시스템 색)은 읽지 못해 그 그림의 효과를 건드리지 않습니다. 그림자 기울기·확대, 반사 방향은 모델에는 있지만
  대화상자에서는 고치지 못합니다(파일 값 보존). 화면은 안쪽 그림자·기울어진 그림자·반사 방향을 단순하게 그립니다. 쪽 배경 그림은 구역 안 모든 쪽에 같게 들어가고(홀수/짝수는 대화상자에서),
  글 워터마크(글맵시)는 없습니다. 쪽 배경 그림의 투명도는 다루지 않습니다.
- 시험: `tests/test_editor_picfx.py`(서버: 읽기·쓰기·한 종류만 고치기·거부 값·새 그림·떠 있는 새 그림·변환 양방향·한글 시험 파일 바이트 동일·쪽 배경 그림 두 형식과 변환),
  `tests/test_editor_picfx_e2e.py`(Chrome: 대화상자와 SVG 필터 속성, 효과 켜기/끄기, 저장 후 읽기, 쪽 테두리/배경의 배경 그림 탭, 워터마크 명령).

## 줄 격자·글자 격자·원고지 (쪽 > 원고지, 편집 용지)

표시: [스펙] 공개 스펙, [관찰] 한글이 저장한 파일에서 본 것, [추정] 추측. 한글 뷰어에서 어떻게 보이는지는 확인하지 못했습니다(메인이 확인).

### 한글이 저장하는 방식 (공개 정보)
- [스펙] HWP 5.0 구역 정의(`secd`, 표 128/129): `HWPUNIT16 세로로 줄맞춤(0 = off, 1~n = 간격 HWPUNIT)`, `HWPUNIT16 가로로 줄맞춤(같음)`; 속성(표 130) bit 22 = "원고지 정서법 적용 여부".
  컨트롤 아이디 4바이트를 포함한 자료에서 속성은 4, 세로 줄맞춤은 10, 가로 줄맞춤은 12번째 바이트다. 문단 모양(표 43)의 bit 8 = "편집 용지의 줄 격자 사용 여부".
- [스펙: OWPML] HWPX는 `hp:secPr/hp:grid`의 `lineGrid`, `charGrid`, `wonggojiFormat`. 시료 17개와 hwplib 시료는 모두 0이라 값이 있는 실제 파일은 못 봤다 [관찰].
- 따라서 원고지의 "칸" 자체는 속성이 아니다. 공개 정보는 격자 간격 둘과 정서법 표시 하나뿐이고, 칸 그림은 어디에 있는지 알려진 바가 없다.
  이 구현은 칸을 **양쪽 바탕쪽의 선 개체**로 그린다 [추정: 한글도 바탕쪽을 쓰는지 모름]. 한글이 만든 원고지 파일(바탕쪽의 표 등)은 열어 보지 못했다.

### 모델과 파일
- `sections[k].grid = {line, char, wonggoji}`: HWPUNIT(0 = 끔, 최대 65535)과 정서법 표시. 항상 내보낸다(파일에 격자가 없으면 모두 0/false). `app/sections.py`: `check_grid`, `hwpx_grid`/`hwpx_write_grid`, `hwp5_grid`/`hwp5_write_grid`.
- 파일과 다른 격자만 쓴다(안 바꾼 저장은 바이트 동일). 격자가 바뀌면 구역의 저장된 줄 배치를 버린다: HWPX는 구역 문단의 `hp:linesegarray`를 지우고, HWP는 `PARA_LINE_SEG`를 한 줄 표지로 줄인다(열 정의가 바뀔 때와 같은 방식) — 한글이 다시 조판하도록 [추정].
- 새 구역(구역 나누기)은 `secd` 복사로 격자를 이어받고, 클라이언트는 모델 `grid`를 복사한다.
- 잘못된 값(음수, 65535 초과, 정수 아님, 알 수 없는 키)은 400이고 파일은 그대로다.
- 변환: HWPX→HWP는 `hwp5/writer.py`가 `wonggojiFormat`을 속성 bit 22로 쓰고(이전에는 늘 0), HWP→HWPX는 `to_hwpx_body.py`가 bit 22를 `wonggojiFormat`으로 옮긴다. 두 변환기 모두 간격 값은 이미 옮기고 있었다.

### 조판 (`layout.js`)
- 구역의 격자는 본문 문단에만 적용한다(표 칸·머리말·꼬리말·각주 제외, `env.grid`는 본문 문단을 조판하는 동안만 켠다). 문단 캐시 키와 구역 셸 비교에 격자가 들어가 켜고 끌 때 전체를 다시 조판한다. 저장된 줄 배치(`p.lines`)는 격자가 있으면 쓰지 않는다.
- 글자 격자(`char > 0`) [추정: 한글의 규칙은 공개되지 않음]: 글자마다 `char` 폭 한 칸. 반각 글자(라틴 문자, 숫자, ASCII 문장 부호, 빈칸; 코드 ≤ U+024F 와 반각 가타카나)는 반 칸이라 두 글자가 한 칸을 나눠 쓰고, 혼자 있는 반각 글자는 한 칸을 다 차지해 다음 전각 글자는 칸 경계에서 시작한다. 글자 모양은 칸(또는 반 칸) 가운데에 그린다(`gx`). 자간·최소 공백 줄임은 쓰지 않고, 양쪽/배분 정렬은 왼쪽 정렬처럼 둔다(칸이 위치를 정하므로).
- 원고지 정서법(`wonggoji`): 영문 소문자와 숫자만 두 자가 한 칸이고 대문자·문장 부호·빈칸은 한 칸씩 [추정: 한국어 원고지 쓰기 규칙을 따름]. 줄 머리에 문장 부호가 오지 않게 앞 줄 끝 칸에 붙이는 규칙, 문단 첫 칸 들여쓰기는 구현하지 않았다.
- 줄 격자(`line > 0`, 문단 `snapToGrid` ≠ false): 줄 높이를 `line`의 배수로 올림하고 글을 줄 가운데에 둔다(ascent/descent에 같은 값을 더함). 문단 위/아래 간격도 올림해 문단이 달라도 같은 가로줄에 앉는다 [추정]. 개체가 비켜 가는 줄(높이 0 조각)은 그대로 둔다.
- 증분 조판은 전체 조판과 같다(`tests/test_editor_manuscript_e2e.py`가 격자를 켠 문서로 `incremental_check.js` 무작위 편집을 돌린다).

### 편집기
- 편집 용지(F7): "줄 격자 (mm)", "글자 격자 (mm)", "원고지 정서법" 세 칸을 더했다(0 = 쓰지 않음). 적용 범위는 현재 구역/문서 전체이고 한 번의 되돌리기 단계다.
- 쪽 > 원고지…(`js/manuscript.js`, 메뉴 전용): 200자(20×10), 400자(20×20), 1000자(25×40), 선 색 4가지(검정·초록·갈색·빨강), 쓰지 않음. 칸 크기는 200자·400자 8 mm, 1000자 6.5 mm [추정: 한글의 기본값을 모름].
  켜면 한 번에 ① 용지를 A4 세로로 하고 머리말/꼬리말 여백 0, 칸이 가운데 오게 좌우 여백(200자·400자는 위 30 mm) ② 구역 격자 `{line: 칸, char: 칸, wonggoji: true}` ③ 양쪽 바탕쪽에 칸을 이루는 선 개체(세로 `cols+1`, 가로 `rows+1`, 쪽 기준 위치, 글 뒤)를 만든다.
  끄면 격자 0, 원고지 바탕쪽(선 개체만 있는 양쪽 바탕쪽)을 지우고, 용지는 켜기 전 값(이번 세션에 기억한 값, 없으면 표준 여백)으로 돌린다. 원고지가 아닌 양쪽 바탕쪽이 있으면 켜기를 거부한다(내용을 지우지 않기 위해).
  바탕쪽을 모두 지우는 편집은 `masterPages: []`로 보낸다(`masterPages`가 없으면 "바꾸지 않음"이다). 기존 `deleteMaster`는 마지막 바탕쪽을 지울 때 이 키를 빼서 저장해도 파일에서 안 지워지는 오류가 있어 같이 고쳤다(`masterpage.js`, `test_editor_master_e2e.py`).
- 한계: 다시 연 파일에서 "끄기"의 용지는 표준 여백이다. 원고지 모양의 한글 문서는 우리가 만든 구조(선 개체 바탕쪽)만 원고지로 알아본다. 글자 크기는 바꾸지 않는다(칸 안에 가운데 맞춤).

### 시험
- `tests/test_editor_manuscript.py`(21개): 두 형식의 저장·되읽기·바이트 동일, 파일 바이트(HWPX 속성, HWP 오프셋 10/12·bit 22), 줄 배치 버림(시료), 잘못된 값 거부, 변환 양방향.
- `tests/test_editor_manuscript_e2e.py`(16개, Chrome): 글자 칸 위치, 반각 두 자 한 칸, 정서법 규칙, 줄 격자 높이·가로줄, 편집 용지 대화상자 칸, 원고지 대화상자 200/400/1000 × 두 형식(칸 수, 선 개체 수와 색, 저장·다시 열기), 끄기, 다른 바탕쪽 거부, 증분 조판.

## 인쇄 대화상자 (파일 > 인쇄, Ctrl+P)

- 인쇄(`print.js`)는 여전히 브라우저의 `window.print()`다. 인쇄 전용 DOM(`#print-root`)을 만들고 `@page`로 용지를 정한다. PDF 라이브러리는 없다. "PDF로 저장"은 브라우저 인쇄 창의 대상을 PDF로 고르는 것이다(대화상자에 안내).
  브라우저 자체의 인쇄 메뉴(`beforeprint`)는 예전처럼 모든 쪽을 인쇄한다.
- 선택 사항(`options`): `range`(`all` 모두 / `current` 현재 쪽 / `pages` "1-3,5"·"7-"(끝까지) / `selection` 선택한 부분이 걸친 쪽), `copies`(1~99)와 `collate`, `nup`(1·2·4·8), `reverse`, `watermark`, `memos`, `hideFurniture`.
  마지막 선택은 `localStorage`에 기억한다(범위 제외).
- 쪽 번호는 문서에서 몇 번째 쪽인지(1부터)이지 쪽 번호 매기기의 숫자가 아니다 [추정: 한글은 어느 쪽 번호를 보는지 확인 못함]. 선택 인쇄는 선택한 글 자체가 아니라 그 글이 있는 쪽 전체를 찍는다(한글은 블록만 찍을 것으로 보지만 확인 못함) [추정].
- 매수·한 부씩: 브라우저 인쇄 창은 매수를 프로그램이 정할 수 없어서, 인쇄 DOM에서 쪽을 되풀이한다(한 부씩 1 2 3 1 2 3, 아니면 1 1 2 2 3 3). 한 번에 3000장까지. 인쇄 창의 자체 매수는 1로 두라고 안내한다.
  브라우저가 못 하는 것: 프린터·양면·용지 칸·흑백 고르기(브라우저 인쇄 창에서 직접), 인쇄 창을 건너뛰고 바로 인쇄, 브라우저 머리글/바닥글 끄기(여백 0이라 보통 안 나온다).
- 모아 찍기: 2·4·8쪽을 한 장에 줄여 담는다. 세로 쪽 둘은 같은 종이를 가로로 돌려 2×1, 8쪽은 가로 4×2, 4쪽은 방향을 그대로 2×2(가로 쪽은 2쪽이 1×2, 8쪽은 2×4). 쪽마다 칸에 맞게 줄이고(`data-scale`), 가장자리 5 mm, 칸 사이 3 mm, 쪽 둘레에 0.1 mm 회색 선을 긋는다.
  종이 크기가 다른 쪽도 각자 칸에 맞춘다(장 크기는 묶음의 첫 쪽). 쪽 순서는 왼쪽에서 오른쪽, 위에서 아래 [추정].
- 쪽 순서 역순: 장을 거꾸로 낸다(모아 찍기의 한 장 안에서는 읽는 순서 그대로). 매수와 함께면 한 부씩 한 벌이 거꾸로다.
- 워터마크: 쪽 배경(쪽 테두리/배경의 색·그라데이션·그림)과 바탕쪽의 그림을 뺀다(`flatten`이 바탕쪽 항목에 `master` 표시를 달고 `renderPage`가 `skip`을 받는다). 쪽 테두리 선과 바탕쪽의 선·글은 남는다. 배경이 없는 문서에서는 칸이 꺼진다.
- 메모 인쇄: 메모는 쪽 안에 그리지 않고(조판이 달라지므로) 인쇄한 쪽에 있는 메모만 뽑아 끝에 "메모" 장을 더한다(번호, 쪽, 작성자·날짜, 달린 글, 내용). 3000자쯤마다 장을 넘긴다. 메모가 없으면 칸이 꺼진다.
- 머리말·꼬리말 숨기기: 인쇄할 쪽의 복사본에 `hide.header/footer`를 켜서 다시 그린다. 문서와 화면은 바뀌지 않는다. 쪽 번호는 남는다.
- 시험(`tests/test_editor_print_e2e.py`, Chrome, 실제로 인쇄하지 않음): 범위 네 가지와 잘못된 범위 8가지, 매수·한 부씩·역순, 모아 찍기 묶음·장 크기·칸 위치·겹침, 장 수는 DevTools PDF로 확인, 워터마크, 메모(범위에 따라), 머리말·꼬리말, 대화상자(비활성 칸, 오류, 기억, `window.print` 대체).

## 문서 비교와 스타일 가져오기/내보내기

### 문서 비교 (검토 > 문서 비교…)
- 열어 둔 문서와 다른 HWPX/HWP 파일을 비교해, 달라진 곳을 변경 추적으로 담은 저장하지 않은 새 문서 `문서 비교 (이전 ↔ 새것).<형식>`을 엽니다.
  작성자 이름은 대화상자에서 정하고(기본: 편집기의 변경 추적 작성자), 어느 쪽이 새 문서인지도 고릅니다. 두 원본은 바뀌지 않습니다. 구현은 `app/compare.py`(서버)와
  `static/js/compare.js`(대화상자, 옆 창 목록)입니다. HTTP: `POST /api/doc/<id>/compare {model, path, author, newer}`.
- 결과의 본문은 새 문서이고 이전 문서에만 있는 글·개체는 삭제 표시로 들어갑니다. 모두 적용하면 새 문서의 글, 모두 취소하면 이전 문서의 글이 됩니다(시험으로 확인).
- 차이 찾기 순서: 문단 → 낱말 → 글자. 문단은 `difflib.SequenceMatcher`(`autojunk=False`)로 맞추고, 짝이 된 문단(비슷한 정도 0.45 이상)은 `\s+|\w+|[^\w\s]` 조각으로,
  조각이 거의 다르면(0.5 미만) 글자 단위로 다시 비교합니다. 그래서 "를"→"가"처럼 바뀐 글자만 표시됩니다. 개체는 사설 영역 글자(플레인 15)로 대신해 같은 알고리즘에 태웁니다.
- 표: 행·열·칸 배치가 같으면 칸마다 비교하고 표 크기·칸 크기 차이는 서식 목록으로 보냅니다. 배치가 다르면 이전 표를 삭제, 새 표를 삽입으로 둡니다.
  그림·도형·수식 등: 내용(바이트)이나 속성이 다르면 삭제 + 삽입(이전 그림은 결과 문서의 BinData로 올려 보존), 같으면 그대로.
- 글자·문단 모양, 표 크기, 개체 속성 변화는 변경 추적으로 쓰지 않아("변경 추적" 절의 "서식 변경 추적을 쓰지 않는 까닭") 옆 창의 "서식 변경" 목록에만 올리고, 항목을 누르면 그 자리로 갑니다. 최대 3000건.
- 지움·넣음이 문단 전체이면 문단 끝 표시(`paraend`)를 붙여 적용/취소 때 빈 문단이 남지 않게 했습니다(`trackmodel.js`가 같은 규칙으로 처리).
  HWPX는 끝 표시에만 `paraend`를 쓰고, 변경 번호는 파일의 최대 번호보다 큰 값으로 새로 붙입니다(`check_tables`).
- 변경 추적이 이미 들어 있는 문서와 배포용 문서는 거절합니다(표시가 섞이면 적용/취소의 뜻이 모호해짐).
- 화면: 변경 추적에 든 그림·표 등은 작성자 색 테두리(삭제는 점선)로 그립니다(`render.js` `trk`). 보기 전환(최종본/원본)에서는 해당 개체를 숨깁니다.
- 속도: 문단 7000개(약 300쪽) + 표 140개 문서의 비교가 1초 안팎입니다(`tests/test_editor_compare.py`의 시험은 8초 한도).
- 한계: 옮겨진 글은 삭제 + 삽입으로 보입니다(이동 인식 없음). 각주·미주는 같은 칸 수일 때만 안쪽을 비교합니다. 머리말/꼬리말, 도형 안 글상자 안쪽은 비교하지 않고 개체 단위로만 비교합니다.
  한글에서 이 결과가 변경 추적으로 보이는지는 뷰어로 확인하지 않았습니다(기존 변경 추적 기록·읽기와 같은 구조를 씁니다) [추정].

### 스타일 가져오기/내보내기 (서식 > 스타일 > 가져오기…/내보내기…, F6 대화상자의 같은 이름 단추)
- 가져오기: 다른 파일의 스타일 목록(`POST .../styles/other`)에서 표시한 것을 `.../styles/import`로 가져옵니다. 이름이 같으면 "바꿈"(그 스타일을 쓰던 문단이 새 모양을 따름, 스타일 수정과 같은 규칙)
  또는 "건너뜀(그대로 둠)"을 고릅니다. 종류(문단/글자)가 다르면 건너뜁니다(스타일 종류는 바꿀 수 없음). 스타일 이름은 문서 안에서 유일, 60자 이하, 최대 250개입니다.
- 스타일이 가리키는 글자 모양·문단 모양·탭·테두리/배경·번호 매기기·글머리표는 `문서 끼워 넣기`의 변환기(`insertfile.Converter`)로 열어 둔 문서의 목록에 맞춰 붙이거나 새로 추가합니다.
  `next`(다음 스타일)도 새 번호로 바꿔 줍니다. 편집기는 결과를 되돌리기 한 단계로 문서에 넣고 다음 저장 때 반영합니다.
- 내보내기: 고른 스타일을 이미 있는 다른 HWPX/HWP에 씁니다. 서버가 먼저 계획(무엇을 추가·바꿈·건너뜀)을 돌려주고, 대화상자가 확인을 받은 뒤 `confirm: true`로 다시 보내야 그 파일에 바로(원자적으로) 저장합니다.
  자기 자신, 편집기에 열려 있는 파일, 배포용 문서는 거절합니다. 경로를 비우면 그 스타일만 담은 새(저장하지 않은) 문서를 엽니다.
- 시험: `tests/test_editor_compare.py`, `test_editor_compare_e2e.py`, `test_editor_styleio.py`, `test_editor_styleio_e2e.py`.

## 보안: 개인 정보 보호와 문서 이력 관리

공개 자료가 말해 주는 것과 말해 주지 않는 것을 먼저 적습니다. 말해 주지 않는 부분은 지어내지 않고 이 편집기 자신의 방식으로만 했습니다.

### 개인 정보 보호 (보안 > 개인 정보 보호…, `security.privacy`)
- 찾기: 문서 전체(본문, 표 칸, 글상자, 머리말/꼬리말, 각주/미주, 바탕쪽)의 문단 목록을 훑습니다(`js/privacy.js`의 `scanDocument`, 찾기와 같은 `M.indexOf(doc).lists`).
  패턴과 검사는 DOM 없는 `js/privacylib.js`에 있어 node로 시험합니다(`tests/privacy_check.mjs`). 한 문단 안에서만 찾고 컨트롤을 가로지르는 일치는 버립니다.
- 종류와 규칙(보수적으로: 그냥 숫자는 걸리지 않게 했습니다):
  - 주민등록번호: 생년월일(날짜로 유효)+성별 1~4·9·0 + 6자리. 하이픈이 있으면 모양만 맞아도 걸리고(2020년 10월 이후 번호는 검증 숫자가 없음), "검증 번호까지 확인"을 켜면 검증 숫자도 봅니다.
    하이픈이 없으면 검증 숫자가 맞는 것만 걸립니다. 외국인등록번호는 성별 5~8이고 검증 숫자에 2를 더해 확인합니다. 검증 공식은 널리 알려진 가중치 2,3,4,5,6,7,8,9,2,3,4,5입니다.
  - 휴대전화(010·011·016~019, +82), 일반 전화(02, 지역번호, 070), 전자 메일, 신용카드(4-4-4-4, 4-6-5, 붙여 쓴 15·16자리 — **Luhn 검사가 맞아야 함**), 여권(`M12345678` 꼴, 또는 "여권" 뒤의 영문 1자+숫자 7~8자리),
    운전면허(`11-12-345678-90`, 앞에 지역 이름 가능), 계좌 번호(하이픈으로 나눈 3~4덩이 숫자 10~14자리, 또는 "계좌"·은행 이름 뒤 10~14자리), IP 주소(IPv4, 0~255), 생년월일(**"생년월일·생일·출생·birth" 같은 말 뒤의 날짜**만; 모든 날짜는 선택 사항).
  - 겹치면 앞에서 든 종류가 이깁니다(전화 번호가 계좌 번호로도 걸리지 않음). 종류마다 켜고 끌 수 있고, 설정은 이 브라우저(`localStorage` `opendocs-privacy`)에 저장됩니다.
  - 내 패턴: 글자 그대로 또는 정규식, 20개까지, 200자까지. 빈 글에 맞는 패턴, 문법 오류, `(a+)+` 같은 겹친 반복은 거절합니다. 내 패턴은 기본 종류보다 먼저 이깁니다. 5000건에서 멈춥니다.
- 결과 목록(`#pv-results`): 종류, **가린 글**(원본은 목록에 나오지 않음), 자리("1구역 3문단 · 표 2문단", "머리말" ...). 누르면 문서에서 그 글을 선택합니다. 칸을 눌러 고른 것만 가리거나 모두 가립니다.
- 가리기: 글자·숫자를 가림 글자(기본 `*`, 숫자·글자·빈칸이 아닌 한 글자)로 바꾸고 구분 기호(`- . @` 등)는 둡니다. 앞에서 남길 글자 수(0~20, 기본 0)를 정할 수 있습니다. 한 번의 되돌리기 단계이고
  (`editor.commit`), 찾은 뒤 문서가 바뀌었으면 "다시 찾으세요"로 거절합니다. **가린 글은 되돌릴 수 없는 일반 글입니다.** 한글처럼 원본을 암호화해 두지 않습니다.
- 한계: 가림 글자 개수가 원본과 같아 길이가 드러납니다. 한 문단 안에서 줄바꿈으로 갈라진 번호는 찾지 못합니다. 이미지 속 글, 글맵시, 수식, 변경 추적으로 지워진 글은 훑지 않습니다(지운 글은 그대로 남음).
  한글의 개인 정보 보호가 찾는 범위와 같은지는 모릅니다.

### 개인 정보 보안 문서 (파일 형식)
- [스펙] FileHeader 속성 bit 13 = "개인 정보 보안 문서 여부"(표 3). 필드 컨트롤 ID `FIELD_PRIVATE_INFO_SECURITY` = `%cpr`(표 128). 스펙에는 이것이 전부입니다: `%cpr` 필드의 명령 문자열에 무엇이 들어가는지,
  가린 글이 필드 안에 있는지, **숨겨 둔 원본이 암호화되어 파일에 남는지**, 어디에·어떻게 암호화하는지는 적혀 있지 않습니다. $S/s.pdf는 같은 5.0 문서였고 OWPML의 해당 부분은 찾지 못했습니다.
- [관찰] hwplib 43개·hwpxlib 17개 시료 어디에도 bit 13이나 `%cpr`가 없습니다(검사: FileHeader 비트와 모든 섹션의 CTRL_HEADER).
- 그래서 한 일(`opendocs_hwp/privacy.py`):
  - 읽기: HWP는 bit 13과 `%cpr` 컨트롤 수를 세어 문서 정보 `privacy: {flag, fields}`로 돌려주고 편집기가 위쪽 알림 줄에 보입니다. 필드는 보통 필드로 모델에 올라가고(`fieldType: "PRIVATE_INFO_SECURITY"`, `ctrlId: "%cpr"`),
    저장해도 레코드가 바이트까지 그대로입니다(시험: 클릭 필드의 ID를 `%cpr`로 바꾼 문서).
  - 쓰기: 보안 > 개인 정보 보안 문서로 저장…(`security.privacy.save`)이 bit 13만 켜거나 끄고 저장합니다(`POST .../save {privacy: true|false}`). HWP 5.0 파일에만 쓸 수 있고(HWPX는 400),
    HWPX 문서를 .hwp로 저장할 때도 쓸 수 있습니다. 값을 주지 않으면 지금 상태를 유지합니다. 바꾸지 않은 파일은 머리 바이트까지 그대로입니다.
  - **하지 않은 것**: 원본을 암호화해 숨기는 일, `%cpr` 필드를 우리가 만들어 감싸는 일(명령 문자열을 모름), HWPX 쪽 표시(스키마에 해당 속성을 찾지 못함). 가리기는 되돌릴 수 없는 마스킹뿐입니다.
    [추정] 한글은 bit 13이 켜졌는데 암호화된 원본이 없는 파일을 어떻게 여는지 확인하지 못했습니다. 뷰어 확인용 파일은 `masked_private.hwp`입니다.
  - 변환: `%cpr`는 HWPX 쪽에서 `type="PRIVATE_INFO_SECURITY"`로 씁니다. 이름은 FIELD_* 이름 규칙(`REVISION_*`, `MEMO`)을 따른 [추정]이고, 이전에는 HWP→HWPX 변환이 이 필드에서 오류였습니다. bit 13은 HWPX로 옮기지 않습니다.

### 문서 이력 관리 (파일·보안 > 문서 이력 관리…, `file.history`)
- 대화상자: 번호·날짜·작성자·설명·종류 목록, 선택한 버전의 본문(읽기 전용 보기), [새 버전 저장], [새 문서로 열기], [현재 문서와 비교], [삭제], [모두 지우기](두 번 눌러야 지움).
  작성자 기본값은 사용자 정보의 이름 → 변경 추적 작성자 → 문서 정보의 지은이 → "사용자"입니다.
- 서버 `POST /api/doc/<id>/history/{list,text,open,compare,save,delete,clear}`(`Session.history_*`, `app/server.py`). `save`는 보통 저장과 같은 길(`Session.save(version=...)`)이라 문서도 같이 저장하고,
  실패하면 어댑터를 되돌립니다(`_roll_back`; 이력은 어댑터가 쥔 파일 컨테이너(CFB/zip) 안의 부분이라 파일 바이트에서 다시 만들면 저절로 사라져 `carry_state`에 더할 것이 없었습니다).
  저장하지 않은 새 문서는 먼저 저장해야 합니다(400). 삭제·모두 지우기는 열린 어댑터, 되돌리기용 기준 바이트, 디스크의 파일에 같이 적용해 다음 저장이 되살리지 않습니다.
- 비교는 문서 비교(`app/compare.py`)를 그대로 씁니다: 고른 버전이 이전, 지금 편집기 내용이 새 문서이고 결과는 변경 추적이 든 저장하지 않은 새 문서입니다.
  비교·메일 머지·스타일 내보내기의 결과 문서에는 이력이 들어가지 않습니다(`scratch_bytes`가 뗍니다).
- 한글의 이력과 우리 이력:
  - [스펙 3.2.11, 4.4] HWP 5.0은 저장소 `DocHistory`에 `VersionLog<n>` 스트림과 `HistoryLastDoc`을 두고(FileHeader bit 6), 스트림은 "압축·암호화"되며, 레코드는 STAG(0x10: flag WORD, option UINT), VERSION(0x20 DWORD),
    DATE(0x21 SYSTEMDATE), WRITER(0x22 WCHAR), DESCRIPTION(0x23 WCHAR), DIFFDATA(0x30 DiffML 문자열), LASTDOCDATA(0x31 HWPML 문자열), ETAG(0x11)입니다. **암호화 방법과 DiffML·최종 문서 형식은 공개되어 있지 않습니다.**
  - HWPX는 `hhs:history`(`DocHistory/versionlog*.xml` [추정]) 부분과 그 `hhs:historyEntry`(revisionNumber/Date/Author/Desc/Lock, autoSave, packageDiff/headDiff/bodyDiff/tailDiff)입니다. 이 구조는 OWPML 스키마를 따라 만든
    외부 라이브러리(python-hwpx)의 설명에서 알았고 시료로 확인한 적은 없습니다 [추정]. hwpxlib 17개 시료에도 없습니다.
  - 그래서 **읽기**: HWP `DocHistory/VersionLog<n>`은 raw deflate + 레코드를 시도해 번호·날짜(SYSTEMDATE)·작성자·설명을 읽고(WCHAR 앞의 길이 WORD는 [추정]), 안 풀리면 "읽을 수 없음"으로 목록에만 올립니다.
    HWPX `hhs:historyEntry`는 속성을 읽습니다. 예전 버전은 복원하지 못하고(열기·비교·하나씩 삭제는 400) "모두 지우기"만 지울 수 있습니다(HWP는 bit 6도 끔). 한글이 저장한 이력은 저장할 때 바이트 그대로 둡니다(시험).
  - **함께 저장된 마지막 문서의 글**: [스펙: hwpx-owpml-model `HISTORYLASTDOC_FILENAME`] HWPX는 `DocHistory/historylastdoc.hml`(HWPML, UTF-8)을, [스펙 4.4] HWP 5.0은 LASTDOCDATA 레코드를 둡니다.
    읽을 수 있으면 [내용 보기]로 **글만** 보여 줍니다(`history.hancom_text`; HWPML의 P > TEXT > CHAR, DTD·엔티티 거절, 20만 자까지). 문서로 바꾸지 않으며, 한글이 쓴 표본이 없어 시험 입력은 직접 만든 것입니다.
  - **예전 버전을 되살리지 않는 이유**: HWPX의 diff는 `insert`/`update`/`delete`/`position` 요소와 `path`·`oldValue` 속성까지만 공개 모델에 있고, `path`를 어떻게 적는지와 넣은 내용의 모양은
    정해져 있지 않습니다(Hancom의 읽기 코드도 `delete` 안의 XML만 글자열로 보관). HWP 5.0은 스트림의 암호화 방법이 공개되지 않았습니다. 2026-12에 다시 찾아봤지만 공개된 설명은 없었습니다.
    틀린 버전을 "예전 문서"로 보여 주는 것보다 안 하는 쪽이 낫다고 보았습니다.
  - 함께 고친 것: "모두 지우기"가 `historylastdoc.hml`(문서 전체가 든 파일)을 남기던 것, 지운 부분이 content.hpf에 남던 것.
  - **쓰기**: 한글 형식을 지어 쓰지 않았습니다. 새 버전은 이 편집기 자신의 컨테이너에 문서 전체를 담습니다:
    HWP = 복합 파일의 `OpenDocsHistory/Version<n>` 스트림, HWPX = zip의 `OpenDocsHistory/Version<n>.bin`(content.hpf에 올리지 않음). 내용 = `ODHV1` + u32 메타 길이 + 메타(JSON: n, date, author, desc, format, size, auto, lock)
    + 문서 바이트의 raw deflate. 버전 안에는 이전 이력이 들어가지 않고, 번호는 다시 쓰지 않으며, 최대 200개입니다. 저장한 시점의 문서 형식 그대로라 버전 보기·열기·비교는 기존 읽기 코드로 합니다.
    [추정] 한글은 모르는 저장소·부분을 무시한다고 보고 한 일이고, FileHeader bit 6은 켜지 않습니다(한글이 읽을 수 없는 이력을 읽으려 하지 않게). 한글이 이 버전을 보여 주지 않는 것은 정해진 한계입니다.
  - 변환: HWPX→HWP(`hwp5/writer.py` `_carry_history`)와 HWP→HWPX(`to_hwpx.py`, `listed=False` 부분)가 우리 버전을 그대로 옮깁니다(내용이 형식에 상관없는 덩어리). 한글이 저장한 이력(DocHistory, hhs)은 형식이 달라 옮기지 못하고 버립니다.
  - 바꾸지 않은 파일은 이력 코드가 건드리지 않아 바이트가 그대로입니다. 보통 저장은 있는 이력을 보존합니다.
- 뷰어 확인용(`$S/agent-history/out/`): `history_3versions.hwp/.hwpx`(버전 3개가 든 문서; 한글이 열고 현재 본문이 "셋째 버전, 현재"로 보이면 됨), `hanword_*_version.*`(한글이 저장한 시료에 버전을 하나 더한 것),
  `masked_private.hwp`(bit 13 + 가린 글), `masked_private.hwpx`.

### 시험
- `tests/test_editor_history.py`(라이브러리 왕복·잘못된 글·개수 제한·한글 이력 목록과 바이트 보존·hhs 목록·서버 저장/목록/본문/열기/비교/삭제/모두 지우기·거절된 저장·잘못된 본문 400·변환·시료 24개),
  `tests/test_editor_history_fuzz.py`(이상한 본문 무작위, 500 없음·파일 검증 통과), `tests/test_editor_privacy.py`(node로 패턴과 검사, bit 13 쓰기/표시/끄기, HWPX 거절, 거절된 저장, `%cpr` 바이트 유지·변환),
  `tests/test_editor_history_e2e.py`, `tests/test_editor_privacy_e2e.py`(Chrome: 대화상자, 종류 끄기, 내 패턴 저장, 결과 누르면 선택, 가리기 한 단계·되돌리기, 보안 문서로 저장).
- 찾아 고친 오류 [관찰]: 문서 비교에서 한 낱말에 글자만 **더해진**(또는 빠진) 경우가 변경 없음으로 나왔습니다(`refine_text`가 삽입·삭제 이름을 서로 바꿔 씀). 시험 `test_a_comparison_sees_letters_added_or_removed_inside_a_word`.
- 하지 않은 것: 한글 뷰어에서의 확인(메인이 합니다), HWP의 `DocHistory`에 쓰기, HWPX `hhs` 쓰기, 한글이 암호화한 원본의 복원.

## 전자 서명, 파일 지문, 문서 스크립트

### 전자 서명 (`signature.py`, `x509.py`, `safexml.py`, `js/security.js`)
- 공개된 것: [스펙 표 3, 3.2.8] HWP 5.0 FileHeader bit 7(서명 정보)·9(서명 예비 저장), `DocOptions/DigitalSignature`·`PublicKeyInfo` 스트림(**내용 모양은 비공개**).
  [스펙: hwpx-owpml-model] HWPX의 부분 이름 `META-INF/signatures.xml`, 루트 `ocf:signatures`(안의 내용은 정하지 않음; 공개 예제 코드는 이 파일이 있으면 문서를 열지 않음).
  한글이 서명한 표본은 hwplib·hwpxlib에 없습니다. 한글이 W3C XML-DSig를 쓰는지는 [추정]입니다.
- 열 때: 서명이 있으면 문서 위에 알립니다. 문서 정보 > 보안·서명: HWPX는 XML-DSig일 때 서명자·발급자·기간(인증서의 이름), 서명에 적힌 시각, 참조한 부분의 다이제스트(Python),
  서명 값(브라우저 WebCrypto: RSA PKCS#1 v1.5, ECDSA P-256/384/521), 본문이 서명 범위에 있는지를 보입니다. 정규화는 C14N 1.0과 Exclusive C14N(주석 제외)을 `safexml.canonical`이 합니다.
  HWP 5.0은 확인할 수 없고, 서명 스트림에 DER 그대로 든 X.509 인증서가 있으면 그 이름만 보입니다 [추정].
  **인증서 신뢰(체인)·폐지·시점 확인은 하지 않으며 법적 효력(전자서명법)을 말하지 않습니다.** KCDSA·RSA-PSS 같은 다른 알고리즘은 "확인하지 못함"입니다.
- 저장: 아무것도 바꾸지 않은 저장(같은 형식)은 연 파일의 바이트를 그대로 써서 서명이 남습니다. 바뀌었으면 `400 [signature-choice]` → 대화상자 "서명 지우고 저장" →
  `{"signature": "remove"}`. 지우기: HWP는 세 스트림과 bit 7·9, HWPX는 `META-INF/*signatur*.xml`과 manifest.xml·container.xml·content.hpf의 항목.
  배포용 저장·문서마당·메일 머지·비교 결과에는 서명을 넣지 않고, 서명이 있는 파일의 이력 삭제와 스타일 내보내기는 거절합니다. 변환(`hwpx_to_hwp`, `convert_ex`)은 빠졌다고 알리고,
  `opendocs-hwp fill`은 바꾼 경우 지우고 알립니다. 라이브러리의 `save()`는 손대지 않습니다(`signature.remove`를 직접 부를 수 있음).
- **서명하기는 만들지 않았습니다.** HWPX 안에 무엇을 어떻게 담아야 한글이나 다른 프로그램이 확인하는지 공개된 규정이 없어, 지어서 쓰면 법적 서명처럼 보이지만 아무도 확인하지 못하는
  파일이 됩니다. 대신 **파일 지문(SHA-256)**을 문서 정보에 보입니다(저장된 파일 기준, 두 사본이 같은지 비교용; 서명이 아님).
- XML은 DTD·엔티티를 거절하고 크기(2 MB)·깊이·개수를 제한합니다. DER 읽기도 길이를 검사합니다. 고장 난 입력은 "읽을 수 없음"으로 보고하고 500을 내지 않습니다(시험).

### 문서 스크립트 (도구 > 문서 스크립트…, `tools.scripts`; `docscripts.py`, `app/scriptmodel.py`)
- **문서의 코드는 실행하지 않습니다**(sandbox iframe 안에서도). 스크립트가 있으면 열 때 문서 위에 알리고, 대화상자에서 글로 읽고(`textContent`, 부분마다 10만 자까지), 모두 지웁니다.
  명령 단추를 누르면 매크로를 실행하지 않는다고 알립니다. 한글의 빈 틀(`hwp5/scripts.py`의 `is_default`)은 스크립트로 치지 않습니다.
- 편집기 모델 `model["script"]`(true/false)라 지우기가 되돌리기 한 단계입니다. 지운 것은 어댑터가 `script_stash`에 두어 저장 뒤 되돌려도 다시 넣습니다.
- 지운 결과: HWP는 `Scripts` 저장소를 없애고 FileHeader bit 3을 끔, HWPX는 `Scripts/` 부분과 manifest·spine 항목을 없앰. 이 편집기가 새로 만드는 문서와 같은 상태입니다.
  문서 이력에 저장해 둔 예전 버전에는 남습니다(대화상자가 알립니다).
- 변환: HWPX ↔ HWP에서 스크립트를 옮깁니다(hwp5-notes.md). 함께 고친 것: 배포용 문서를 풀 때 암호화된 `Scripts/*`도 풀어, 다른 이름으로 저장한 사본에 암호문이 남지 않습니다.

### 시험
- `tests/test_editor_security.py`(정규화·XML 거절·인증서·DER/XML 무작위·서명 확인과 지우기·저장 규칙·변환·스크립트·깨진 스트림·이력 마지막 문서),
  `tests/test_editor_security_e2e.py`(Chrome: WebCrypto RSA·ECDSA 확인, 저장 물음, 스크립트 대화상자와 되돌리기, 읽기 전용). 시험 입력은 `tests/signature_build.py`가 실행 때 만듭니다.

## 새 기능의 무작위 시험 (퍼저 2차)
- 대상: 메모, 덧말, 글자 겹치기, 바탕쪽·각주 모양, 번호·개요·글머리표, 양식 개체, 필드(상호 참조·문서 필드·계산식·찾아보기 표시), 메일 머지, 문서 끼워 넣기,
  배포용 저장, 문단 첫 글자 장식, HWP 3.0 읽기.
- 파일: `tests/fuzz_new.py`(새 컨트롤 편집 생성기 `NEW_OPS`와 변환 뒤 개수를 세는 `inventory`), `tests/fuzz_mutate_new.py`(망가뜨리기: 잘못된 형·범위, 없는 참조,
  `fieldEnd` 빠짐·옮김·중복, 이름 중복), `tests/test_fuzz_new.py`, `tests/test_fuzz_endpoints.py`(메일 머지 원본·병합, 끼워 넣기, 배포용 저장, 손상 배포 문서,
  임의 HWP 3.0 파일, 계산식은 `tests/formula_fuzz.mjs`를 node로), `tests/test_fuzz_regressions.py`(찾은 오류마다 하나).
- 검사: 500 없음, 거부된 저장은 파일과 어댑터를 그대로 둠(`restore_failures` 0), 받아들인 저장은 다시 열려 검증을 통과, 유효한 모델은 그대로 왕복, HWPX ↔ HWP 변환 뒤에도 검증 통과.
- 더 많은 시드: `OPENDOCS_FUZZ_ITERATIONS=60 pytest tests/test_fuzz_new.py tests/test_fuzz_endpoints.py`, 한 시드만 `OPENDOCS_FUZZ_SEED=7`. 기본값은 전체 시험에 약 1분 안쪽만 더합니다.
- 찾아 고친 오류 [관찰]: 바탕쪽에 엉뚱한 문단이 있으면 저장에서 500(`check_structure`가 바탕쪽을 검사하지 않았음), 모델 어디든 짝 없는 서로게이트 글자가 있으면 500,
  배포용 비밀번호에 서로게이트가 있으면 500이고 문자열이 아닌 비밀번호는 무시됨, 아주 깊거나 긴 계산식이 스택을 넘침(`formula.js`에 길이 1000·깊이 40 한도), 메일 머지 필드 이름만 바꾸면 저장이 변경 없음으로 처리됨.
- 불안정한 e2e 시험 원인 [추정]: Chrome이 대화상자 `close` 이벤트를 애니메이션 프레임 이벤트와 함께 내보내서 바쁜 쪽에서 늦게 오고, 그동안 대화상자가 남고 포커스가 돌아오지 않음.
  그래서 `dlgkit.retireWithClose`가 `close()` 호출 즉시 대화상자를 지우고 포커스를 돌려주며 Esc는 이벤트로 처리합니다. 차트 시험은 다시 그리기를 기다리고(그리기는 다음 프레임),
  최근 파일 시험은 대화상자 닫힘을 기다립니다. CPU 부하 아래 반복 실행으로 확인했으나 원인 증명까지는 못 했습니다.
- 하지 못한 것: 한글 뷰어에서의 확인, HWP 5.0 바탕쪽 플래그(저장 불가).

## 표 3차: 표 마당, 표 자동 채우기, 뒤집기·행/열 바꾸기, 자릿점·소수점, 표로 차트

모두 브라우저(`js/tables3.js`의 순수 함수 + `js/table-style.js`의 편집기 메서드·대화상자·명령)에서 보통의 표 항목(셀 위치, `borderFill`, 문단, 글자 모양)을 바꾸고,
서버는 새 코드 없이 기존 경로(표 구조 비교, 새 `borderFills`/`charShapes` 덧붙이기, 새 차트 컨트롤)로 저장합니다. 모든 명령은 되돌리기 한 단계입니다.
셀 영역은 표를 고쳐도 지우지 않고 셀을 따라 옮깁니다(아래 절).

### 표를 고칠 때의 셀 영역 (`app/cellzones.py`)
- 모델에서는 영역을 셀에 적습니다: `cell["zones"] = [[번호, borderFill], ...]` (번호는 파일 속 순서, 뒤의 것이 위). 영역에 조금이라도 걸친 셀은 그 영역의 셀이고, 표 밖 주소만 가진 영역은 어느 셀에도 없습니다.
  편집기의 표 연산은 셀을 펼쳐 복사하므로 영역이 셀을 따라가고, 되돌리기(저장한 뒤에도)에 따로 처리할 것이 없습니다. 서버는 영역을 기억하지 않습니다.
- 규칙: 영역 사각형 안에 넣은 줄·칸은 영역에 들어갑니다(`tables.js`의 `stampZones`). 나눈 셀의 조각은 원래 셀의 영역을 따릅니다. 합친 셀은 남는 셀(왼쪽 위)의 영역을 따릅니다. 표 나누기·붙이기·쪽 복제는 셀의 영역을 그대로 가져갑니다.
  표 전체 뒤집기·행/열 바꾸기는 영역 테두리의 변도 함께 바꿉니다. 블록만 뒤집기와 정렬은 내용·셀 서식만 옮기고 영역은 자리에 남깁니다.
- 저장: 셀의 배치(줄, 칸, 병합)가 바뀐 표만 영역 기록을 다시 만듭니다. 영역의 셀이 바깥 사각형을 꽉 채우면 사각형 하나, 아니면 다른 셀이 섞이지 않게 여러 사각형으로 나눕니다(영역 64개, 사각형 256개까지).
  나뉜 사각형은 파일에서 각각 하나의 영역이므로 영역 테두리가 조각마다 그려질 수 있습니다 [추정]. 셀이 하나도 남지 않은 영역은 없어집니다. 배치가 그대로면 기록은 바이트 그대로입니다.
- `zones` 없이 새 셀을 보내는 클라이언트는 서버가 같은 사각형 규칙을 씁니다. 이미 있던 셀에서 `zones`를 빼면 그 셀은 영역에서 빠집니다.
- 저장으로 표에서 빠진 셀을 되돌리기로 다시 보내면 어댑터가 빼 둔 `hp:tc`·LIST_HEADER를 다시 씁니다(`dropped_cells`). 예전에는 "list … is not a cell of …"로 저장이 거부됐습니다. 저장이 실패해 어댑터를 다시 만든 뒤에는 이 기억이 없습니다.
- 화면·인쇄: `layout.js`가 `zoneRects`(서버의 `cover`와 같은 사각형)로 `zone` 항목을 냅니다. 영역을 큰 셀 하나처럼 보고 배경은 셀 아래, 선은 셀 위에 그립니다.
  자기 배경이 있는 셀은 그 배경이 영역 위에 보입니다 [관찰: 한글 뷰어, HWPX·HWP].

### 표 스타일이라는 개체가 파일에 있는가 [스펙]
- `$S/s.pdf`(받아 둔 한컴 PDF)를 풀어 보니 **OWPML이 아니라 HWP 5.0 문서 파일 형식 rev 1.3(spec.txt와 같은 문서)** 였습니다. HWPX의 `hp:tbl` 속성은 거기 없습니다.
  HWP 5.0 표 개체(표 74)는 속성(쪽 경계 나눔, 제목 줄 반복), 줄·칸 수, 셀 간격, 안쪽 여백, 줄별 셀 수, 표 전체 테두리/배경 id, 영역 속성(시작 열·행, 끝 열·행, 테두리/배경 id)뿐이고
  "표 스타일"이라는 이름·번호는 없습니다. 스타일(표 47)은 문단/글자 스타일뿐입니다. HWPX 쪽은 받아 둔 한글/hwpxlib HWPX 17개의 `hp:tbl` 4개를 훑었고 속성이 `borderFillIDRef`, `cellSpacing`, `colCnt`, `rowCnt`, `repeatHeader`, `pageBreak`, `textWrap`, `textFlow`,
  `zOrder`, `lock`, `noAdjust`, `numberingType`, `id`, `dropcapstyle`뿐이고 스타일을 가리키는 것은 없었습니다 [관찰: 표본이 작음]. `hp:cellzoneList`는 이 표본에는 없고 HWP→HWPX 변환기가 영역 정보가 있을 때 씁니다.
- 그래서 표 마당은 **보통의 서식을 쓰는 도구**입니다. 적용하면 각 셀의 `borderFill`(새 항목은 문서 목록 뒤에 덧붙임)과 글자 모양(제목 줄 굵게 등, 새 글자 모양도 뒤에 덧붙임)을 바꿀 뿐이고
  "어떤 마당을 썼는가"는 파일에 남지 않습니다. 다시 열면 그냥 서식입니다.

### 표 마당 (표 메뉴 > 표 마당…, 표 도구 모음의 "모양" 묶음, 오른쪽 단추 메뉴)
- 모양 12가지는 이 저장소에서 만든 것입니다(한컴의 모양 이름·생김새를 따르지 않음): 바둑판, 제목 줄 음영, 줄무늬 줄, 첫째 칸 강조, 강조색 제목, 바깥 이중선, 세로선 없음,
  세 줄 표, 점선 안쪽, 줄무늬 칸, 합계 줄, 음영만. `tables3.js`의 `PRESETS`에 선(`lines`: 바깥·가로·세로, 제목 줄 아래 `headSep`, 마지막 줄 위 `footSep`, 첫 칸 오른쪽 `firstSep`),
  음영(`fills`: 색 또는 강조색과 흰색을 섞은 `{tint}`), 굵게 할 부분(`bold`), 처음 켤 부분(`on`)이 있습니다.
- 적용 부분(체크): 제목 줄, 첫째 칸, 마지막 줄, 마지막 칸, 줄무늬 줄, 줄무늬 칸. 강조색(강조색을 쓰는 모양에서만), "제목 줄 등을 굵게"(글자 모양을 바꿀지). 대화상자에 미리 보기가 있고
  적용할 때와 같은 `resolveStyle`로 그립니다(CSS 테두리: 실선·점선·이중선, 굵기는 mm를 픽셀로).
- 규칙: 선은 셀의 위·아래·왼·오른쪽 변이 놓인 **격자 경계 번호**로 정해져(`hEdge(k)`, `vEdge(k)`) 합친 셀도 이웃과 같은 선이 됩니다. 음영 우선순위는 제목 줄 > 마지막 줄 > 첫째 칸 > 마지막 칸 > 줄무늬 줄 > 줄무늬 칸.
  글자는 굵게만 바꿉니다(글자 색은 건드리지 않아, 다른 모양으로 다시 적용해도 하얀 글자가 남는 일이 없습니다). "굵게"를 켜면 꾸미지 않는 셀의 글은 굵게가 풀립니다(문단 끝 글자 모양도 같이 바뀌어
  빈 제목 칸에 입력해도 굵게 나옵니다). 그러데이션·그림 배경이던 셀은 단색(또는 없음)이 됩니다(`borderFillWith`의 기존 규칙). 표 전체가 대상이고 셀 블록이 있어도 표 전체입니다.
- 파일: 새 `borderFills` 항목(HWPX `hh:borderFill`, HWP5 `BORDER_FILL`)과 `charShapes` 항목. 이중선은 `DOUBLE_SLIM`(0.5mm) [관찰: 두 형식의 테두리 종류 표에 이미 있음, 뷰어 표시는 확인 필요].

### 표 자동 채우기 (표 메뉴 > 표 자동 채우기…, 셀 블록에서)
- 블록의 첫 줄(아래로) 또는 첫 칸(오른쪽으로)의 **앞쪽 값이 있는 셀 한두 개**가 시작값입니다. 방향 "블록 모양에 맞춤": 한 줄 블록은 오른쪽, 한 칸 블록은 아래, 그 밖에는 줄이 칸보다 많거나 같으면 아래, 아니면 오른쪽.
  "빈 셀만 채우기"(기본): 시작값 뒤의 빈 셀만 채우고 값이 있는 셀은 그대로(건너뛴 자리도 순번은 셉니다). 끄면 시작값 뒤의 모든 셀을 덮어씁니다("처음 두 개를 빼고 다 채움"에 해당).
  덮어쓸 때 셀 안의 첫 문단만 남고 그 글자 모양을 유지합니다(`withText`). 합친 셀은 하나의 셀로 셉니다.
- 인식 순서(`makeSeries`): 숫자(두 값의 차가 간격, 값이 하나면 +1, 소수 자릿수·천 단위 쉼표 유지, `001` 같은 0 채움은 글 안 숫자로) → 날짜 → 목록(사용자 목록 먼저, 요일 `월화수…`/`월요일…`/`Mon…`, `Jan…`,
  천간 `갑을병…`, 지지, `가나다…`, 자음 `ㄱㄴㄷ…`, `①②③…`, `⑴⑵⑶…`, `㉮㉯…`, `㉠㉡…`, `A B C`, `a b c`; 끝에서 처음으로 돌아감; 둘째 값이 있으면 목록 안 간격) → 로마 숫자 `I II III`/`i ii iii`
  (한 글자 `I`는 영문자 목록이 먼저라 `J`가 됩니다. `I`, `II`처럼 두 값이면 로마 숫자) → 글 안의 마지막 숫자(`1번`, `제1장`, `Q3`, `3-1`; `N월`은 12에서 1로, `N분기`는 4에서 1로 돌아감) → 그 밖에는 시작값을 되풀이.
- 날짜: `2026-01-01`, `2026.1.31`, `2026. 1. 31.`, `2026년 12월 31일` 같은 꼴을 구분 글자 그대로 이어 갑니다. 값이 하나면 하루씩(`2026.1.31` → `2026.2.1`, 윤년 처리), 둘이면 날수 간격,
  **두 값이 모두 그 달 말일이면 달 간격 + 말일 맞춤**(`2026-01-31, 2026-02-28` → `03-31`, `04-30`), 같은 날짜로 달만 다르면 달 간격(말일을 넘으면 그 달 말일). 자리 수(`01` 대 `1`)는 시작값을 따릅니다 [추정: 한글의 정확한 규칙은 모름].
- 사용자 목록: 대화상자에 한 줄에 하나(쉼표 또는 빈칸으로 나눔), 이 브라우저의 `localStorage['opendocs-hwp.fillLists']`에만 저장(상용구와 같음). 항목은 둘 이상, 같은 항목 없음, 최대 50개 목록·200항목·100자.

### 표 뒤집기, 행/열 바꾸기 (표 메뉴 > 뒤집기 ▸ 좌우로·위아래로, 행/열 바꾸기)
- 표 전체(셀 블록이 없거나 블록이 표 전체): **셀의 위치·병합을 바꾸고 칸 너비·줄 높이를 뒤집습니다.** 셀(키·문단·서식)은 그대로 따라가고 테두리의 왼↔오른쪽(좌우), 위↔아래(상하), 왼↔위·오른↔아래(행/열)를 맞바꿉니다.
  거울에 비친 병합은 항상 유효한 격자라 거절할 일이 없습니다. 위아래·행/열은 제목 셀 표시를 지웁니다(제목 줄이 아래로 가면 의미가 없으므로). 행/열 바꾸기는 표 너비를 그대로 두고 새 칸 너비를 같게 나누며(새 줄 높이는 옛 평균), 줄이 256개를 넘는 표는 거절합니다.
- 셀 블록(표 전체가 아님): 위치는 그대로 두고 **셀 내용과 서식(문단, 테두리, 세로 정렬, 여백, 보호·한 줄)을 맞은편 셀과 맞바꿉니다**(셀 이름·제목 표시·크기는 자리에 남음). 맞은편에 **같은 모양의 셀**이 없으면
  "블록 안에 합친 셀의 모양이 뒤집은 뒤와 맞지 않는 곳이 있어 …" 메시지로 거절하고 아무것도 바꾸지 않습니다. 행/열 바꾸기는 블록의 줄 수와 칸 수가 같아야 합니다.
- 서버는 이 결과를 일반 표 구조 변경으로 받습니다(셀 목록의 순서는 (줄, 칸) 순으로 다시 정렬되고, 키가 있는 셀과 문단은 따라감).

### 숫자 서식 (표 메뉴 > 숫자 서식 ▸ 자릿점 넣기/빼기, 숫자 서식…)
- 대상은 셀 블록의 셀(블록이 없으면 캐럿이 있는 셀). 한 문단·한 글자 모양(런)인 셀만 바꿉니다(다르면 건너뛰고 알림).
- 인식하는 꼴: `[₩$€£¥￦]?` 부호 숫자(쉼표 포함 가능) 소수 `(…)`(괄호 음수) 뒤에 `원 만원 억원 천원 % 달러 명 개 건 점 배 억 만 천` 중 하나. `2026년` 같은 글, `007` 같은 부호, 쉼표 자리가 틀린 `1,2`는 건드리지 않습니다.
- "소수점 자리 맞춤": 0~15자리로 0을 채우거나 반올림(BigInt로 문자열 반올림, 0.5는 올림). `-0.001` → `0.00`(부호 없는 0).

### 표로 차트 만들기 (표 메뉴 > 표로 차트 만들기…)
- 표(셀 블록이 두 칸 이상이면 그 블록)의 **첫 줄과 첫 칸을 이름으로 쓰고** 나머지 숫자로 `chart` 모델을 만든 뒤, 기존 새 차트(`chart.js newChartItem`)를 **표가 든 문단 바로 다음의 새 문단**에 넣고 차트를 고른 상태로 둡니다.
  종류: 세로 막대·가로 막대·꺾은선·원형(원형은 첫 계열만). 계열: 열마다(기본) / 줄마다. 제목은 선택.
- 거절(메시지): 줄·칸이 2개 미만, 합친 셀이 있음, 숫자가 아닌 데이터(`"abc"`와 그 위치를 알려 줌; `50%` 같은 글도 숫자가 아님), 데이터가 모두 빔, 항목 500·계열 50 초과, 본문(`s<N>`)이 아닌 곳의 표(머리말·글상자·표 안의 표).
  빈 셀은 빈 값(`null`)입니다. 이름이 비면 `항목 n`/`계열 n`, 이름은 100자·제어 문자 제거.
- 파일·변환: 새 차트와 같은 길(HWPX `hp:chart` + `Chart/chartN.xml`, HWP `OOXMLChartContents`). "OLE와 차트" 절의 한계(뷰어 확인 필요 [추정])가 그대로 적용됩니다.

### 명령과 배치
- 명령 id: `table.style`, `table.fill`, `table.flipH`, `table.flipV`, `table.transpose`, `table.comma`, `table.uncomma`, `table.numfmt`, `table.chart`(`table-style.js`의 `defineTableStyleCommands`).
  표 메뉴에 놓였고(뒤집기·숫자 서식은 하위 메뉴) 표 도구 모음에는 "모양" 묶음(표 마당, 자동 채우기, 표로 차트)만 있습니다(나머지는 `noRibbon`: 리본 너비 시험 때문). 오른쪽 단추 메뉴(표 안)에도 같은 명령이 있습니다.
- `app.toast`는 종류를 넘기지 않아 `cmd-defs`의 오류 알림도 같은 모양의 토스트로 나옵니다(기존 동작).

### 한계 / 하지 않은 것
- 한글 뷰어에서의 확인 전입니다. 특히 `DOUBLE_SLIM` 바깥선, HWP에서 셀 테두리/배경 변경 뒤 영역 정보를 비운 표, 차트를 표 뒤 문단에 넣은 모양이 확인 대상입니다.
- 표 마당 모양은 파일에 이름이 남지 않으므로 "현재 모양"을 알아내거나 되돌리는 기능이 없습니다(되돌리기 단계만). 모양별 줄 굵기와 색을 사용자가 바꾸는 대화상자는 없습니다.
- 자동 채우기: 날짜의 한글 요일 괄호 `(월)`은 따라 바뀌지 않고, 영문자는 Z 뒤에 A로 돌아갑니다(`AA`가 되지 않음). 소수가 아닌 복잡한 서식(퍼센트·통화 기호가 앞뒤로 섞임)은 글 안 숫자로 처리됩니다.
- 숫자 서식은 한 셀 안에 숫자 하나만 다룹니다. 천 단위 쉼표를 한글의 "자릿점" 셀 속성(없음)이 아니라 글로 넣습니다. 합계·평균 같은 계산 결과는 글이라 숫자 서식을 바꿔도 다시 계산되지 않습니다.
- 표로 차트: 합친 셀이 있는 표, 머리말·표 안의 표는 거절. "표의 값이 바뀌면 차트도 바꾸기"(기본 켬)는 편집기 자체의 연결입니다("표와 연결된 차트" 절).
- 시험: `tests/test_editor_table3.py`(서버: 엔진을 node로 돌려 두 형식에서 모양·채우기·뒤집기·행/열·숫자·차트를 저장·다시 읽기·변환, 병합 거절, 거부된 입력 400과 다음 저장, 무작위 표·연산 사슬·값 망가뜨리기,
  한글이 저장한 표 6개), `tests/table3_check.mjs`·`table3_apply.mjs`(node 엔진), `tests/test_editor_table3_e2e.py`(Chrome: 대화상자·미리 보기·한 단계 되돌리기·명령 레지스트리·토스트·저장).

## 문서마당, 미리 보기, 글자 워터마크

### 문서마당 (파일 > 새 문서 > 문서마당…, 파일 > 새 문서 > 현재 문서를 문서마당에 저장…)
- 기본 서식 13종(`app/templates.py`)은 이 저장소가 직접 만든 디자인입니다. 한글의 문서마당 파일은 쓰지도 베끼지도 않았습니다. 공문, 보고서(표지와 본문 두 구역, 쪽 테두리·머리말·쪽 번호),
  회의록, 업무 일지, 주간 계획표(가로), 이력서, 자기소개서, 편지, 안내문, 견적서, 거래명세서, 상장, 감사장입니다. 표, 스타일(글자·문단 모양), 머리말·꼬리말, 쪽 테두리(`pageBorder`)를 쓰고
  채울 곳은 누름틀(`fieldBegin` CLICK_HERE + 안내문 + `fieldEnd`)로 만듭니다. 안내문은 빨간 기울임 글자 모양입니다.
- 만드는 방법: 빌더가 `HwpxDocument`로 문서를 쓰고(`⟦안내문⟧` 표시) `finish()`가 모델로 읽어 표시를 누름틀로 바꾼 뒤 어댑터로 저장합니다. HWPX와 HWP 5.0 둘 다 만들 수 있고(`build(id, fmt)`), 만든 파일은
  검증을 통과해야 반환합니다. 두 형식의 글 내용은 같습니다(시험으로 확인).
- 열기: `POST /api/new {"template"|"user", "format"?}`는 이름만 있고 경로가 없는 저장하지 않은 문서를 엽니다(저장하면 다른 이름으로 저장 대화상자).
  갤러리(`js/templates.js`)는 `POST /api/templates/model`로 모델을 받아 같은 렌더러(`layoutDocument`, `renderPage`)로 첫 쪽 그림을 그립니다. 그림은 따로 저장하지 않습니다.
- 내 문서마당: `~/.opendocs-hwp/templates`(환경 변수 `OPENDOCS_HWP_TEMPLATES`로 바꿈, 시험은 임시 폴더). 폴더는 0700, 파일은 0600입니다. 항목은 `<16자리 16진수>.hwpx|.hwp`와 `<id>.json`
  (이름, 형식, 저장 시각)이고 이름은 라벨일 뿐 경로에 쓰지 않습니다. id는 `^[0-9a-f]{16}$`만 받고 그 밖에는 400입니다. 이름 60자, 최대 100개, 파일 20 MB. 같은 이름은 확인 뒤 `replace`로 덮어씁니다.
  저장 내용은 편집기가 저장할 바이트(`scratch_bytes`)를 검증한 것이고 배포용 문서는 거절합니다. 저장·목록·삭제: `POST /api/doc/<id>/template`, `GET /api/templates`, `POST /api/templates/delete`.
- 시험: `tests/test_editor_templates.py`(서버: 13종 x 두 형식 열기·편집·저장·재열기·변환, 사용자 템플릿, 경로 안전, 잘못된 입력 400), `tests/test_editor_templates_e2e.py`.
- 한글 뷰어로 열리는지는 병합 뒤 따로 확인합니다(이 단계에서 확인하지 못했습니다).

### 미리 보기 (파일 > 미리 보기, Ctrl+Alt+P / ⌘⌥P)
- 단축키: Ctrl+F2(한글의 미리 보기)는 쓰지 않고, 비어 있는 Ctrl+Alt+P를 씁니다(다른 명령과 겹치지 않음은 `tests/test_editor_ui_e2e.py`의 단축키 시험이 확인) [추정].
- 전체 화면 읽기 전용(`js/preview.js`, `preview.css`). 인쇄 대화상자와 같은 쪽 그림(`print.js`의 `pageMarkup`, 메모 쪽 `memoSheets`)을 그대로 씁니다. 배치를 다시 만들지 않습니다.
- 배율: 한 쪽(쪽 맞춤), 두 쪽, 폭 맞춤, 여러 쪽, 75/100/150%. 한 쪽·두 쪽은 쪽 이동, 나머지는 스크롤하며 보이는 쪽만 그립니다(IntersectionObserver).
- 이동: 처음·이전·다음·끝 단추, 쪽 번호 입력, PageUp/PageDown, 화살표, Home/End. 옵션: 워터마크 끄기, 메모 포함, 머리말·꼬리말 숨기기(`print.js`의 옵션과 같은 뜻).
  인쇄 단추는 현재 옵션을 채운 인쇄 대화상자를 엽니다. 닫기 또는 Esc는 편집 화면의 스크롤 위치와 포커스를 되돌립니다.
- 시험: `tests/test_editor_preview_e2e.py`.

### 글자 워터마크 (쪽 > 워터마크 넣기… > 글자 워터마크 탭, 쪽 > 워터마크 지우기)
- 설정: 글(60자 이하), 글꼴, 크기(0은 자동 맞춤, 8~400 pt), 굵게, 색, 투명도(0~95 %), 회전(0~359도, 기본 315도 = 오른쪽 위로), 배치(가운데 하나 / 바둑판 최대 30개), 저장 방식 3가지.
  투명도는 파일 형식에 알파가 없어 글자색을 흰색 쪽으로 옅게 한 색으로 씁니다 [추정].
- 저장 방식은 한글이 어떻게 저장하는지 확인하지 못해 모두 [추정]입니다. 후보 세 가지를 모두 만들었고 `out/`에 견본이 있습니다. 모두 공개 스펙의 평범한 개체라 형식 변환과 검증을 통과합니다.
  - `textbox`(기본): 선과 채우기 없는 글상자를 `BEHIND_TEXT`, 종이 기준 위치로 BOTH 바탕쪽에 둡니다. 가장 평범한 개체라 한글이 못 읽을 위험이 가장 작다고 보아 기본값으로 했습니다.
  - `textart`: 같은 자리의 글맵시(편집기 그림에서는 회전도 그려집니다).
  - `header`: 첫 머리말 안의 같은 글상자(바탕쪽을 쓰지 않음). 머리말이 있어야 합니다.
- 표시: 개체에 `wm: true`를 둡니다. HWPX는 `hp:shapeComment`, HWP 5.0은 개체 설명 문자열이 `글자 워터마크`인 글상자·글맵시를 읽을 때 `wm`으로 되돌립니다(문단 첫 글자 장식과 같은 방식).
  서버는 `wm`이 `true`가 아니거나 글상자·글맵시가 아닌 개체, 글자처럼 취급, 첫 글자 장식이면 400입니다. 새 개체가 회전한 경우 행렬이 이미 회전을 담고 있으면 두 번 도는 것을 막도록 크기 비율만 남깁니다.
- 지우기: 그림 워터마크(쪽 배경 그림)와 글자 워터마크를 모두 지웁니다. 글자 워터마크만 담고 있던 바탕쪽은 함께 지웁니다.
- 서버 쪽 `app/textwm.py`와 편집기 쪽 `js/textwm.js`가 같은 규칙입니다(서버는 시험과 견본용). 가로 용지는 종이 크기를 바꿔 계산합니다.
- 한계 [관찰]: 편집기 화면은 회전한 글상자 안의 글을 회전해 그리지 못해 `textbox`는 수평으로 보입니다(저장된 각도는 그대로이고 글맵시는 회전해 보입니다). 한글에서의 모습은 확인하지 못했습니다.
- 시험: `tests/test_editor_textwm.py`(설정 검사, 세 방식 x 두 배치 x 두 형식 저장·재열기·변환, 교체·삭제, 기존 바탕쪽 보존, 가로 용지, 잘못된 개체 400, 한글 저장 견본), `tests/test_editor_textwm_e2e.py`.

## 환경 설정, 단축키 사용자 설정, 보기 옵션 (도구 > 환경 설정…/단축키…, 보기 메뉴)

세 가지 모두 이 브라우저의 설정이고 문서 파일에는 아무것도 쓰지 않습니다(저장 형식·변환·검증과 무관). 예외는 하나뿐입니다: **백업 복사본**은 저장할 때 문서 옆에 `<파일 이름>.bak`을 만듭니다(꺼짐이 기본, 아래).

### 파일
| 파일 | 하는 일 |
| --- | --- |
| js/prefs.js | 설정의 저장·검증(`sanitize`)·적용(`applyPrefs`), 편집 옵션(수정 모드, 줄 단위 이동, 빈 글머리표에서 Enter)을 `Editor.prototype`에 거는 `installPrefs`, 환경 설정 대화상자(편집·파일·보기·글꼴 탭) |
| js/units.js | 길이 단위 변환기 하나(`fromUnits`, `toUnits`, `tr`, `step`, `fromMm`). 아래 "단위" |
| js/shortcuts.js | 단축키 저장·충돌 검사·가져오기/내보내기·키 가로채기·단축키 대화상자 |
| js/fonts.js | `setSubstitutions(map)`: 없는 글꼴을 설치된 다른 글꼴로 그리는 대체 설정(`fontStack`이 읽음) |
| js/view.js, render.js, editor.js | 보기 옵션(`setViewOptions`, `gridOverlay`, `snapGrid`, `renderPage`의 `view` 인자) |
| app/server.py | `GET/POST /api/prefs`, `POST /api/new {face, size}`, 저장 때 `.bak` |
| tests | `test_editor_prefs.py`(서버), `test_editor_prefs_e2e.py`(Chrome) |

### 설정의 저장 (환경 설정)
- `localStorage`의 한 키 `opendocs-hwp.prefs`에 `{version: 1, edit, file, view, fonts}`를 JSON으로 둡니다. 시작할 때 읽고, 바뀔 때마다 `setPrefs`가 검사해(`sanitize`: 모르는 값·범위 밖 값은 기본값으로) 저장하고 듣는 쪽(`onPrefs`)에 알립니다.
  버전이 다르거나 JSON이 아니면 기본값으로 시작합니다(저장된 것은 다음 변경 때 덮어씀). 자동 고침의 켜기/끄기는 예전 키 `opendocs-hwp.autocorrect`를 그대로 쓰고 대화상자가 같은 값을 읽고 씁니다.
- 대화상자(도구 > 환경 설정…): **편집** 새 문서 기본 글꼴·크기, 방향키 이동(글자/줄 단위), 빈 글머리표에서 Enter(목록 끝내기), 입력 방식 기본값(삽입/수정), 되돌리기 단계(1~5000, 기본 500), 자동 고침.
  **파일** 자동 저장 켜기와 간격(5~3600초, 기본 20), 백업 복사본, 최근 문서 수(1~20, 기본 8), 새 문서의 기본 저장 형식(HWPX/HWP). **보기** 기본 확대 배율, 눈금자, 단위(mm·cm·inch·pt·HWPUNIT), 선택 색.
  **글꼴** 먼저 보일 글꼴(글꼴 목록 `#fmt-faces`의 앞쪽), 대체 글꼴. "기본값으로" 단추가 모든 설정과 자동 고침을 처음 값으로 돌립니다.
  문단 부호·투명 선·격자·격자 맞춤·격자 간격은 보기 메뉴에서 바꾸고 같은 설정(`view`)에 저장됩니다.
- 적용: 시작할 때 한 번(`applyPrefs(cfg, null)`), 바뀔 때는 달라진 부분만(눈금자·확대 배율은 그 항목이 바뀐 때만 다시 적용하므로 사용자가 손으로 켠 눈금자를 다른 설정이 되돌리지 않음). 확대 배율과 눈금자의 기본값은 시작할 때와 그 항목을 바꿀 때만 쓰고, 문서를 열 때마다 되돌리지 않습니다.
- 서버가 알아야 하는 둘(백업 복사본, 최근 문서 수)은 `POST /api/prefs {backup?: bool, recent?: 1..20}`으로 보냅니다(시작할 때와 파일 설정이 바뀔 때). 모르는 키·형이 다른 값·범위 밖은 400이고 아무것도 바꾸지 않습니다. `GET /api/prefs`가 현재 값을 줍니다.
  서버는 세션 메모리에만 갖습니다(서버를 다시 켜면 브라우저가 다시 보냄). 서버에 닿지 않으면 브라우저 쪽 값만 남고 대화상자는 오류를 내지 않습니다.
- **새 문서의 기본 글꼴**: `POST /api/new {face?, size?}`(글꼴 80자 이하·제어 문자와 `<>&"'` 없음, 크기 1~200pt). 서버가 빈 문서의 0번 글자 모양(바탕글·본문·개요 1~7이 쓰는 모양)에 새 글꼴(모든 언어 칸)과 크기를 넣고 글꼴 목록에 한 줄을 더합니다.
  쪽 번호·머리말·각주·차례 등 다른 글자 모양은 그대로입니다. 설정이 기본(글꼴 없음, 10pt)이면 아무것도 보내지 않아 기존 빈 문서와 바이트까지 같습니다. 결과는 HWPX 검증을 통과하고 HWP로 저장·변환도 됩니다(시험).
- **백업 복사본**: 켜 두면 `Session.save`가 쓰기 직전에(검증을 통과한 뒤) 기존 파일을 `<이름>.bak`으로 복사합니다(`copyfile` + `copystat`, 이미 있으면 덮어씀. 새 파일이거나 대상이 아직 없으면 만들지 않음).
  복사가 실패하면(같은 이름의 폴더, 쓰기 권한 없음) 저장 전체를 400으로 거절하고 어댑터는 이전 상태로 돌립니다(거절된 저장과 같은 경로). `.bak`이라는 이름은 우리가 정한 것이고 한글의 백업 파일 규칙과 같은지는 확인하지 못했습니다 [추정].
- **최근 문서 수**: 서버의 `GET /api/recent`가 설정한 수까지만 돌려줍니다(저장은 최대 20개, `autosave.py`). 열기 대화상자가 그 목록을 보입니다.
- **자동 저장**: `autosaveUi.configure({enabled, interval})`이 타이머를 다시 맞춥니다. 끄면 주기·창을 숨길 때·`pagehide`의 보관도 하지 않습니다(복구본이 생기지 않음).
- **되돌리기 단계**: `editor.undoLimit`. 줄이면 오래된 단계부터 바로 잘라 냅니다. 되돌리기는 문서 전체의 불변 스냅샷 목록이라 큰 문서에서 단계를 늘리면 메모리가 늘어납니다.
- **편집 옵션**(`installPrefs`가 `Editor.prototype`의 메서드를 감쌉니다):
  - 수정(덮어쓰기): Insert 키로 바꾸고 상태 막대 `#st-ins`에 삽입/수정을 보입니다. 수정이면 글을 넣을 때 캐럿 뒤의 같은 개수의 일반 글자를 지우고(줄 바꿈·탭·필드·개체는 건드리지 않음) 같은 되돌리기 단계로 묶습니다. 한글 조합 중에는 조합이 끝난 글에만 적용됩니다.
    기본값 설정은 시작할 때와 그 항목을 바꿀 때만 씁니다.
  - 방향키 이동 "줄 단위": 왼쪽/오른쪽 화살표가 줄의 처음/끝으로 갑니다(Ctrl/Alt와 함께 누른 낱말 이동은 그대로). **한글의 같은 이름 설정이 정확히 무엇을 바꾸는지 확인하지 못했고 위 동작은 추정입니다** [추정].
  - 빈 글머리표에서 Enter: 글머리표·문단 번호가 붙은 빈 문단에서 Enter를 누르면 새 문단을 만드는 대신 목록 모양을 벗깁니다(`Lists.toggleBullet/toggleNumber`). 개요 문단은 해당 없음. 끄면 예전처럼 새 목록 문단이 추가됩니다.
- **글꼴**: 대체 글꼴은 "글꼴 A가 이 컴퓨터에 없을 때 B로 그린다"입니다(B는 설치되어 있어야 하며 `isInstalled`로 확인). `fontStack(A)`는 A와 별칭 뒤, 기존 비슷한 글꼴(PROFILES) 앞에 B를 넣습니다.
  설치된 글꼴은 항상 그대로 그리고, 한글 폭 보정(`glyphScale`)·KS 글꼴 폭 규칙(`ksWidth`)은 그대로 적용됩니다. 바꾸면 캐시를 비우고 처음부터 다시 조판합니다. 문서에는 원래 글꼴 이름이 남습니다(표시용).
  "먼저 보일 글꼴"은 글꼴 입력 상자의 목록(`datalist`)에서 문서 글꼴보다 앞에 둡니다(최대 30개).

### 단위 (`js/units.js`)
- 파일의 길이는 늘 HWPUNIT입니다. 대화상자만 설정한 단위로 보이고 읽습니다: `fromUnits(u)`(그 단위로 반올림: mm 0.1, cm 0.01, inch 0.001, pt 0.1, HWPUNIT 정수), `fromUnitsFine`(한 자리 더),
  `toUnits(v)`, `step()`(입력 칸의 `step`; 브라우저가 단계가 안 맞는 값을 거절하므로 단위마다 맞춰야 함), `fromMm(v)`(mm로 쓴 한도를 그 단위로), `tr('너비 (mm)')`(라벨의 mm를 현재 단위 이름으로).
- 바꾼 대화상자(기본 단위 mm에서는 모든 값·라벨이 이전과 같아 기존 시험이 그대로 통과): 편집 용지와 다단 설정(`pagesetup.js`의 `mmOf`/`unitsOf`가 이 변환기를 가리킴), 쪽 테두리/배경·문단 모양·각주/미주 모양의 간격(`borders.js`의 `mm`/`toUnits`),
  개체 속성(`objects.js`), 표/셀 속성(`tableprops.js`), 격자 간격 대화상자(`cmd-defs.js`).
- **바꾸지 못한 대화상자**(각자 mm 변환 함수를 따로 가짐, 여전히 mm): 도형 그림자·그리기 3차(`draw3.js`), 양식 개체 크기(`forms.js`), 문단 첫 글자 장식(`dropcap.js`), 그림 효과 대화상자(`picfxdlg.js`, pt), 원고지 설정(`manuscript.js`), 눈금자 눈금(`ruler.js`, cm 고정),
  선 굵기 목록 `0.12 mm`(한글의 고정 목록이라 단위 설정과 무관), 그리고 몇몇 오류 문구의 "mm"(예: "0에서 200 mm 사이"). 편집 용지에서 "A4" 같은 용지 이름 맞춤은 ±3 HWPUNIT 허용인데 inch(0.001=7.2)나 pt(0.1=10)처럼 거친 단위에서는 정확히 맞는 값도 "사용자 정의"로 보일 수 있습니다.

### 단축키 사용자 설정 (`js/shortcuts.js`)
- 명령 레지스트리의 각 명령은 `shortcut`(표시용 문자열)을 가집니다. 지금까지는 실제 키 처리를 `editor.js`와 각 모듈이 따로 했기 때문에, 이 모듈이 **바꾼 키만** 다룹니다. 바꾸지 않은 키는 예전 처리기가 그대로 받습니다.
  - 저장: `localStorage` 키 `opendocs-hwp.keys` = `{version: 1, bindings: {명령 id: "Alt+J" | ""}}`. `""`은 키 없음. 기본값과 같으면 항목이 없습니다. 읽을 때 모르는 명령·알 수 없는 키·한 글자 키·같은 키를 둘이 쓴 경우는 버립니다(손으로 고친 파일 방어).
  - `installShortcuts`가 명령의 원래 키를 `defaultShortcut`에 두고 `command.shortcut`을 지금 키로 바꿉니다. 메뉴(`menubar.js`), 말풍선(`registry.tooltip`; 바꿀 때 리본 버튼의 `title`도 다시 씀), 오른쪽 단추 메뉴, 단축키 목록이 모두 이 값을 읽으므로 사용자의 키가 보입니다.
  - 키 가로채기: `window`의 `keydown` 캡처 처리기 하나. (1) 사용자가 지정한 키 조합이면 그 명령을 `registry.run`으로 실행하고 `preventDefault` + `stopImmediatePropagation`. (2) 명령을 다른 키로 옮기거나 없앴으면 **옛 기본 키를 삼킵니다**(다른 명령이 그 키를 새로 쓰고 있지 않다면) — 그래야 옛 처리기(예: Ctrl+B)가 더는 동작하지 않습니다.
  - 조합 표기: `Mod+Shift+S` 꼴(Mod=Mac의 ⌘/그 밖의 Ctrl, 순서 Mod·Ctrl·Alt·Shift). 글자·숫자는 `event.code`(KeyJ→J)로 읽어 Mac의 Option 조합이나 한글 자판에서도 같습니다.
  - **한글 입력(IME) 안전**: `isComposing`, `keyCode 229`, `key==='Process'|'Dead'`, `editor.composing`이면 아무것도 하지 않습니다. 대화상자가 열려 있거나(키 지정 대화상자 자신 포함), 글 입력 상자(편집창이 아닌 input·textarea·select), 전체 화면 읽기 모드에서도 가로채지 않습니다.
    키 지정 중에 한글 입력 상태의 키가 오면 "영문 입력으로 바꾼 뒤 다시 누르세요"라고 알립니다.
  - **허용하지 않는 키**: Ctrl/Alt/⌘ 없이 글자·숫자·기호만(Shift만으로는 부족), 조합 키 없는 Enter·Tab·Backspace·Delete·방향키·Home/End·PageUp/Down·Esc·Insert, 빈칸(입력 전환에 쓰임), 브라우저가 가져가는 키(⌘W·⌘T·⌘Q·⌘N·⌘L·⌘R·F5·F11·F12·Alt+F4 등), 연속 키(`Ctrl+N, D`)를 새 키로 지정하는 것.
    F1~F24는 혼자서도 됩니다.
- 대화상자(도구 > 단축키…): 명령 이름·키로 거르는 목록, 명령마다 "변경"(키를 누르면 지정; Esc 취소; Backspace/Delete는 키 없애기)과 "기본값"(바꾼 것만 보임). **충돌**: 이미 쓰는 키면 어느 명령인지 알리고 "바꾸기"(그 명령은 키를 잃음) 또는 "그대로 두기"를 묻습니다.
  기본 키가 원래부터 두 명령에 겹쳐 있는 것(예: 파일의 다른 이름 저장과 표의 합계)은 새 충돌로 세지 않습니다. 아래 단추: 내보내기(JSON 파일 `opendocs-hwp-keys.json`), 가져오기, 모두 기본값.
- 파일 형식: `{"format": "opendocs-hwp-keys", "version": 1, "bindings": {...}}`. 가져오기는 형식·버전·명령 id·키 형식·허용 여부·다른 명령과의 겹침을 모두 확인하고 하나라도 틀리면 아무것도 바꾸지 않고 이유를 알립니다. 크기 1MB 이하.
- 한계: 옛 기본 키가 연속 키(`Ctrl+N, D`)인 명령을 옮겨도 옛 연속 키는 계속 동작합니다(첫 키를 다른 명령이 쓰므로 삼킬 수 없음). 기본 키 없이 편집기가 직접 처리하는 키(방향키·Enter·Tab·Backspace 등)와 Alt 단독/F10(메뉴 막대)은 명령이 아니라 바꿀 수 없습니다.
  Mac의 Ctrl 조합과 Windows/Linux의 Ctrl은 같은 칸(Mod)이 아니라서, 다른 플랫폼에서 내보낸 파일을 가져오면 일부가 다르게 보일 수 있습니다 [추정]. 키 가로채기는 명령이 사용 불가여도 키를 삼킵니다.

### 보기 옵션 (보기 메뉴: 문단 부호, 투명 선, 격자, 격자에 맞춤, 격자 간격…)
- 모두 **화면 전용**입니다. 문서 모델·저장 파일·조판(`layoutDocument` 결과)에 영향이 없고, 인쇄(`print.js`는 `renderPage`를 `view` 없이 부름)에 나오지 않습니다. 설정은 `view` 아래에 저장되어 다시 열어도 유지됩니다.
  `Editor.viewOpts`, `viewKey`(그림 캐시 열쇠에 포함되어 바꾸면 보이는 쪽만 다시 그림), `setViewOptions`(view.js).
- **문단 부호**(`view.parabreaks`): 줄이 문단의 마지막 줄이면 끝에 `¶`, 줄 바꿈(`\n`) 자리에 `↵`를 글자 크기의 0.8배로 그립니다(`render.js paragraphMarks`, 클래스 `pmark para|br`). 자리를 차지하지 않으므로 줄·쪽 나눔이 같습니다(시험: 켜기 전후 `editor.layout`이 같은 객체이고 쪽 항목 수가 같음).
  빈 문단, 표 칸 안의 문단에도 그립니다. 한글의 문단 부호 모양과 같은지는 확인하지 못했고 요청대로 ¶/↵를 썼습니다 [추정]. 조판 부호(`view.marks`)와는 별개입니다.
- **투명 선**(`view.transparent`): 선이 없는 표 칸(테두리/배경이 없거나 네 변이 모두 없음)의 테두리를 화면에 가는 점선(`stroke-dasharray 8 24`)으로 그립니다. **이전에는 항상 그렸고 인쇄에도 나왔습니다**(`render.js`가 칸마다 `guide` 사각형을 넣음).
  지금은 기본이 켜짐(한글처럼)이고 끌 수 있으며, 인쇄·쪽 목록(`outline.js`)에는 나오지 않습니다.
- **격자**(`view.grid`, 격자에 맞춤 `view.gridsnap`, 간격 `view.gridsize`): 쪽 왼쪽 위를 원점으로 한 격자(보조선 + 다섯 칸마다 굵은 선)를 쪽 위의 오버레이로 그립니다(`view.js gridOverlay`; 오버레이라 인쇄 DOM에 없음). 간격 기본 5 mm(1417 HWPUNIT), 대화상자에서 설정한 단위로 정합니다(약 1.4~100 mm).
  격자가 켜져 있고 맞춤이 켜져 있으면 개체를 끌어 옮길 때 왼쪽 위 모서리가, 크기를 바꿀 때 움직이는 변이, 도형을 새로 그릴 때 시작점과 끝점이 가장 가까운 격자선으로 갑니다(`objects.js beginMove/beginResize/beginDraw`, `snapGrid`).
  비율을 지키는 모서리 크기 조절은 맞추지 않습니다. 화살표 키로 옮기는 것(1 mm), 대화상자 입력, 회전, 다각형 점, 선 도구 외의 `draw3.js` 도구는 맞추지 않습니다. 맞춘 결과는 정수 HWPUNIT이고 개체의 위치 기준(문단·쪽)으로 오프셋을 다시 계산해 저장하므로 문서에는 평범한 위치·크기만 남습니다.
- 쪽 윤곽(`view.pageoutline`)과 확대 배율 명령은 그대로이고 새 항목은 그 옆(조판 부호 다음)에 있습니다. 리본의 보기 탭에는 넣지 않았습니다(`noRibbon`; 좁은 창 시험이 넘침을 막습니다).

### 시험
- `tests/test_editor_prefs.py`(서버): `/api/prefs` 기본값·변경·잘못된 값 13가지의 400과 변경 없음·토큰·JSON 객체, 최근 목록 자르기, 백업(기본 꺼짐·저장 전 파일과 바이트 같음·다음 저장이 덮어씀·새 파일엔 없음·쓸 수 없으면 저장 거절하고 파일 그대로),
  `/api/new`의 글꼴·크기(검증 통과, 저장·다시 열기, HWP 저장, 잘못된 값 15가지의 400과 문서가 열리지 않음), 임의 몸체 300회에서 500 없음.
- `tests/test_editor_prefs_e2e.py`(Chrome): 설정이 다시 불러온 뒤에도 남고 적용됨(확대·되돌리기 단계·선택 색·눈금자·자동 저장 간격·서버 설정), 기본값으로, 잘못된 값 거절, 깨진 저장값, 새 문서 기본 글꼴, 단위별 편집 용지 값(mm·cm·inch·pt·HWPUNIT, inch로 입력한 값이 HWPUNIT로 저장됨),
  자동 저장 간격과 끄기, 수정 모드·줄 단위 이동, 빈 글머리표 Enter, 되돌리기 한도, 자동 고침 연결, 대체 글꼴·먼저 보일 글꼴, 기본 저장 형식과 최근 수, 키 바꾸기(동작·옛 키 무효·메뉴/말풍선 표시·새로고침 뒤 유지·기본값 복원),
  충돌 검출과 바꾸기, 글자 키·예약 키 거절, 한글 조합 중에는 동작하지 않음(합성 이벤트와 실제 조합), 내보내기·가져오기(틀린 파일 10가지 거절), 깨진 저장값 무시, 문단 부호/투명 선/격자가 화면에 그려지고 인쇄 DOM에는 없음, 격자 맞춤(그리기·크기·이동), 격자 간격 대화상자, 보기 메뉴 항목.
- 속도: `tests/test_editor_perf.py`(증분 조판 = 처음부터 조판)가 통과합니다. 보기 옵션은 그림 캐시 열쇠에만 들어가고 조판에는 들어가지 않습니다.
- 한글 뷰어 확인은 필요 없습니다(문서 파일이 바뀌지 않음). 백업 복사본이 만드는 `.bak`만 문서 옆의 새 파일입니다.

## 찾기/바꾸기 3차: 찾기 옵션, 서식 찾기, 조판 부호 찾기, 모두 찾기, 문단 정렬, 블록 계산

모두 편집기(브라우저) 쪽 기능이고 문서 모델·파일 형식은 그대로입니다. 새로 생기는 것은 글자 모양 정의(append-only)뿐이고, 저장은 글자 서식을 바꿀 때와 같은 길입니다.
코드: `js/findlib.js`(DOM 없는 찾기 엔진), `js/find.js`(찾기 막대), `js/blocklib.js`·`js/blocktools.js`(문단 정렬, 블록 계산).

### 찾기 막대와 옵션 (Ctrl+F, Ctrl+H, F3 / Shift+F3)
- 찾기 막대(`#findbar`)는 이전과 같은 자리·같은 id(`find-q`, `find-r`, `find-case`, `find-word`, `find-prev/next/replace/all/close`)를 쓰고, 옵션과 "서식·조판 부호" 칸이 늘었습니다.
  Ctrl+F(찾기), Ctrl+H(찾아 바꾸기)는 그대로이고 **F3 / Shift+F3**(다음/이전 찾기, 막대가 닫혀 있어도)과 편집 메뉴의 "다음 찾기"/"이전 찾기"를 더했습니다. 한글의 다시 찾기 키(Ctrl+L)는 브라우저의 주소 입력과 겹치고 Alt+L이 글자 모양이라 쓰지 않았습니다 [추정: 한글 쪽 키 배정은 확인하지 못함].
- 옵션: 대소문자 구분, **온전한 낱말**, **띄어쓰기 무시**(찾는 말의 띄어쓰기와 글 속의 띄어쓰기를 모두 무시: "한글문서"가 "한글  문서"를 찾음), **한글 초성**(ㄱㄴ → 가나…; 초성과 완성 글자를 섞어도 됨: "가ㄴ"), **여러 낱말**(쉼표로 나눈 것 중 하나, 긴 낱말 먼저),
  검색 방식 = 일반 / **와일드카드**(`?` 한 글자, `*` 아무 글자들, `\?` `\*`는 글자 그대로) / **정규식**(JavaScript, 유니코드 `u` 플래그; 대소문자 구분이 꺼져 있으면 `i`), 방향 = 문서 전체 / 아래로 / 위로.
- 구현은 모든 방식을 정규식 하나로 바꿔서 문단마다 돌립니다. 초성은 글자 하나를 문자 집합 `[ㄱ가-깋]`으로 바꾸고(초성마다 588글자 구간), 띄어쓰기 무시는 글자 사이에 `[ \t…]*`를 넣습니다. 컨트롤 자리(U+FFFC)는 `\n`으로 바꿔 검색하고 컨트롤에 닿는 일치는 버립니다(`.`·`\s`·`*`가 컨트롤을 넘지 못함, 문단 경계도 못 넘음: 이전과 같음).
- **온전한 낱말의 경계** [추정]: 한글이 어떻게 자르는지 확인하지 못했습니다. 여기서는 일치 앞뒤가 글자·숫자·밑줄(모든 문자)에 붙어 있지 않아야 하므로 **조사가 붙은 말은 낱말이 아닙니다**("학교에서" 안의 "학교"는 안 찾음, "학교," "학교." 는 찾음). 찾는 말의 처음/끝이 낱말 문자가 아니면(예: "(cat)") 그쪽은 경계를 보지 않습니다. 정규식 방식에서는 전체 패턴 앞뒤에 같은 경계를 붙입니다.
- **정규식 오류**는 막대 안의 빨간 글(`#find-error`)과 개수 칸의 "오류"로 알리고 예외를 내지 않습니다(`new RegExp` 실패를 잡음). 모두 바꾸기도 오류면 아무것도 하지 않고 같은 메시지를 알립니다. 빈 일치(`x*`)는 건너뜁니다. 역추적이 폭발하는 패턴은 막지 않습니다(브라우저가 멈출 수 있음).
- **바꿀 내용**: 일반 방식에서는 글자 그대로. 정규식에서는 `$1`~`$99`, `$&`, `$$`. 와일드카드에서는 `?`·`*`가 차례로 `$1`, `$2`…(낱말이 하나일 때; 여러 낱말이면 그룹 없음). 없는 그룹은 빈 글.
- 방향: Enter가 가는 쪽이 방향 옵션을 따르고 Shift+Enter가 반대입니다(▲▼ 단추는 항상 위/아래). 끝(처음)을 넘으면 알림("문서의 끝까지 찾았습니다. 처음부터 다시 찾습니다.")과 함께 처음(끝)에서 이어 찾습니다. 한글처럼 묻지 않습니다 [추정].
- 개수와 노란 표시는 방향과 상관없이 문서 전체 기준입니다.

### 서식으로 찾기·바꾸기 (막대의 "서식·조판 부호")
- **찾을 글자 모양**: 굵게·기울임·밑줄(켬/끔/상관없음), 글자색, 글꼴(한글 또는 영문 글꼴 이름이 같음), 크기(pt), 형광펜(있음/없음/이 색). **찾을 문단 모양**: 정렬, 스타일 이름. 지정한 것을 모두 만족해야 합니다.
- 글자 없이(찾을 내용이 비어) 서식만 지정하면 조건을 만족하는 **글 조각**(같은 문단에서 이어지는 글)을 찾습니다. 글과 함께 지정하면 일치한 글 **전부**가 조건을 만족해야 합니다(모양이 둘로 나뉜 곳에 걸치면 하나라도 안 맞을 때 제외). 컨트롤은 서식 조건이 있으면 조각을 끊습니다. 문단 조건만 있으면 그 문단 전체가 일치입니다.
- **바꿀 글자 모양**: 굵게·기울임·밑줄, 글자색, 글꼴(7개 언어 칸 모두), 크기, 형광펜(지우기/이 색). 바꿀 내용이 **비어 있고** 새 모양이 있으면 글은 그대로 두고 모양만 바꿉니다(글을 지우려면 새 모양을 지정하지 않음). 바꿀 내용과 새 모양을 함께 쓰면 새 글이 새 모양으로 들어갑니다.
  새 모양은 `editor.derive`(서식 명령과 같은 함수)로 기존 모양에서 파생해 `charShapes` 끝에 더합니다(append-only, `base` 기록). 같은 모양이 이미 있으면 그것을 씁니다. "모두 바꾸기"는 `commit` 한 번이라 되돌리기 한 단계이고, 되돌려도 더한 모양 정의는 남습니다(서식 명령과 같음, 저장 파일에는 안 쓰는 정의가 늘 수 있음).
- 변경 내용 추적 중의 동작은 따로 시험하지 않았습니다(`commit`을 그대로 부릅니다).

### 조판 부호 찾기
- "조판 부호" 선택(`find-ctrl`)을 고르면 글 대신 그 종류의 컨트롤을 찾습니다: 표, 그림, 도형·글상자, 수식, 차트·OLE, 각주, 미주, 각주·미주, 필드(하이퍼링크·메모 제외), 책갈피, 하이퍼링크, 메모, 숨은 설명, 양식 개체, 머리말, 꼬리말, 쪽 번호·새 번호, 덧말·글자 겹침, 찾아보기 표시, 자동 번호, 다단 설정, 쪽 나누기, 단 나누기, 구역 나누기(둘째 구역부터 첫 문단).
  다음/이전/모두 찾기가 글 찾기와 똑같이 동작하고(개수 `n/m개`), 찾은 컨트롤은 한 글자 범위로 선택됩니다. 책갈피와 메모는 `찾아가기`의 `editor.gotoBookmark`/`gotoMemo`를 그대로 씁니다. 이 모드에서는 바꾸기 단추가 꺼집니다.
- 구역·쪽·단 나누기는 컨트롤이 아니라 문단 속성(`pageBreak`, `columnBreak`)이거나 구역의 첫 문단입니다.

### 모두 찾기와 찾는 범위
- "모두 찾기"(`find-listbtn`)는 막대 아래에 목록(`#find-results`, 위치 + 앞뒤 글, 최대 500개)을 보이고 클릭하면 그곳으로 갑니다(선택). 노란 표시는 막대가 열려 있는 동안 모든 일치에 그립니다(이전에도 그랬음, 최대 3000개). **화면 전용 오버레이**(`editor.overlayExtra`)라서 문서·저장 파일·인쇄·조판에 영향이 없고, 증분 조판 시험(`test_editor_perf.py`)이 통과합니다.
- 찾는 범위는 `M.indexOf(doc).lists`(문서 순서): 본문, 표 칸, 글상자(그리기 개체의 글), 머리말/꼬리말, 각주/미주, 메모, 숨은 설명, 캡션, 바탕쪽. 컨트롤의 `lists`에 문단이 있으면 어디든 들어가므로(묶음 도형의 글도 최상위 `lists`에 있음) 빠진 곳은 찾지 못했고 코드는 늘리지 않았습니다 [관찰: 시험에서 글상자·메모·각주·머리말·표 칸을 모두 찾음]. 변경 내용 추적의 삭제된 글도 일반 글처럼 찾습니다.

### 도구 > 문단 정렬 / 블록 계산 (`noRibbon`)
- **문단 정렬**(`tools.sortparas`): 블록으로 지정한 문단들(같은 목록 안; 마지막 문단은 앞 0글자만 걸쳤으면 뺌)을 글자 순으로 재배열합니다. `Intl.Collator('ko')`(가나다 순; 같은 글이면 원래 순서를 지킴), 오름/내림, **숫자는 크기 순**(`numeric`), 기준 = 줄 전체 또는 n번째 필드(구분: 탭/쉼표/공백). 키가 빈 문단(필드가 없는 줄)은 오름·내림과 상관없이 맨 끝입니다.
  문단 객체를 통째로 옮기므로 문단 모양·글자 모양·컨트롤이 함께 갑니다. `commit` 한 번 = 되돌리기 한 단계. 저장은 두 형식 모두 문단 순서 변경을 받아들이는 것을 시험했습니다(HWPX/HWP 저장 뒤 다시 읽어 순서·굵기 확인). 한글에서 어떻게 보이는지는 뷰어 확인이 필요합니다.
  라틴 글자와 한글이 섞이면 ICU의 순서(시험 환경에서는 숫자 → 한글 → 라틴)를 따르며 다른 브라우저에서는 다를 수 있습니다 [추정]. 셀 블록은 표 > 블록 정렬(`table.sort`)을 씁니다.
- **블록 계산**(`tools.blockcalc`): 블록의 글에서 숫자를 모아 합계·평균·개수·최솟값·최댓값을 보이고, "캐럿에 넣기"(블록 끝에 합계/평균/개수/최솟값/최댓값 또는 "합계·평균·개수 한 줄"을 입력)와 "복사"를 줍니다. 숫자 규칙: `1,234.5`, `-3`·`−3`(유니코드 빼기), `(1,000)`은 음수(장부 표기) [추정], 글자나 숫자에 바로 붙은 숫자 앞의 `-`는 부호가 아님("2024-01-02" = 2024, 1, 2), 글자에 붙은 숫자(`A1`)는 숫자가 아님, 천 단위 쉼표 모양이 아니면(`1,23`) 쉼표에서 끊음. 합계는 부동 소수 오차를 10자리에서 반올림합니다. 원본에 쉼표 숫자가 있으면 결과도 천 단위 쉼표로 보입니다.
  셀 블록은 표 > 블록 합계(`table.sum`)를 쓰도록 알립니다.

### 한계
- 서식 찾기는 글자 모양의 굵게·기울임·밑줄·취소선·색·글꼴·크기·형광펜만, 문단은 정렬과 스타일 이름만 봅니다(줄 간격·여백·테두리 조건 없음). 글자 모양 바꾸기는 취소선을 UI에 넣지 않았습니다(엔진은 지원).
- 서식 찾기에서 글자 색은 정확히 같은 색만 찾고, 크기는 0.01pt 이내입니다. 바꾸기에서 문단 모양은 바꾸지 않습니다. 정규식은 한 문단 안에서만 일치하며 `\n` 바꾸기(문단 나누기)는 없습니다.
- 한글의 찾기 대화상자와 모양이 다릅니다(대화상자가 아니라 편집 화면 위의 막대). 한글의 "문단 정렬" 같은 이름의 기능이 있는지, 한글의 필드·컨트롤 찾기 목록 순서와 같은지는 확인하지 못했습니다 [추정].

### 시험
- `tests/test_editor_find2.py` + `tests/find_check.mjs`(node): 옵션 하나하나(대소문자, 온전한 낱말 + 조사, 띄어쓰기 무시, 초성: 홑·겹·섞음·끝 글자, 여러 낱말, 와일드카드, 정규식 6가지 오류와 메시지, 컨트롤을 넘지 않음), 서식 조건 20여 가지, 찾는 범위, 조판 부호 찾기, 정렬 순서(가나다, 숫자, 필드, 빈 키), 블록 계산(쉼표·음수·괄호·날짜·소수).
- `tests/test_editor_find2_e2e.py`(Chrome): 옵션 흐름, 정규식/와일드카드 `$1` 모두 바꾸기와 되돌리기 한 단계, 방향·돌아감 알림, F3, 서식 찾기와 새 모양 바꾸기(모양 정의 추가·되돌리기), 두 형식 저장 검증, 한글이 저장한 시험 파일 3개에 서식 바꾸기 후 저장·검증, 조판 부호 찾기·찾아가기, 모두 찾기 목록·클릭·화면 전용, 글상자·메모·각주·머리말·표 칸 범위, 문단 정렬(두 형식 저장·되돌리기), 블록 계산(넣기·복사·되돌리기), 메뉴 배치와 Ctrl+F/H.


## 그리기마당, 라벨 문서, 쪽 단위 편집

세 기능 모두 **문서 모델에 새 필드를 만들지 않습니다.** 그리기마당은 기존 도형 모델(`shape`)을, 라벨 문서는 표를, 쪽 단위 편집은 문단 목록 편집을 쓰므로 HWPX와 HWP 5.0 양쪽에 같은 모델이 그대로 저장되고 서로 변환됩니다.
저장 형식·변환 방법은 도형·표 절을 따릅니다. 이 절은 새로 정한 것과 확인하지 못한 것만 적습니다.

### 그리기마당 (입력 > 그리기마당…, 입력 > 그리기마당에 저장…)
- **내용**: `js/shapelib.js`(DOM 없는 순수 모듈, node로도 읽힘)에 132개 — 기본 도형 68, 순서도 28, 블록 화살표 16, 수학 기호 10, 클립아트 10. 모두 이 저장소에서 직접 그린 좌표이고 한컴 도형의 이름·좌표·그림을 옮기지 않았습니다.
  항목마다 부품 목록(`P` 다각형, `E` 타원, `R` 사각형, `L` 선, `C` 곡선, `A` 호)이고, `buildShape(item, 너비)`가 부품 하나면 도형 하나로, 여럿이면 `container`(묶음)로 만듭니다. 묶음의 자식은 자기 상자만 가지며 `m`(이동 행렬)로 묶음 상자 안에 놓입니다.
- **모델 [관찰]**: 도형 종류는 기존 `rect`(`radius` 0~50 %), `ellipse`, `line`, `polygon`(`points`는 `orig` 안의 정수), `curve`, `arc`, `container`뿐이고 공통 필드(`orig`, `m`, `line`, `fill`)도 기존 그대로입니다. 글을 넣을 수 있는 것은 `rect`(글상자)뿐이라 글상자 모양 5개(사각형, 둥근 사각형, 처리, 대체 처리, 터미네이터)만 넣을 때 글상자 목록을 같이 만듭니다.
  다각형을 파일에서 다시 읽으면 닫는 점(첫 점)이 끝에 하나 더 붙어 돌아옵니다 [관찰] — 시험은 앞쪽 점만 비교합니다.
- **넣기**: 캐럿 자리에 보통의 새 컨트롤(`tmp` 항목)로 들어갑니다. 글자처럼 취급(`TOP_AND_BOTTOM`) 또는 떠 있는 개체(`IN_FRONT_OF_TEXT`)를 고를 수 있고 너비는 mm로 정합니다. 개체가 골라져 있으면 그 뒤에 넣고, 도형·묶음마다 새 `oid`를 받습니다. 넣은 뒤에는 크기·채우기·선·글을 보통 도형처럼 고칠 수 있습니다.
- **내 그리기마당**: 고른 도형·묶음을 `localStorage` `opendocs.drawlib.user`에 JSON(도형 모델과 이름·크기, 최대 60개)으로 보관합니다. 불러올 때 항목마다 `checkUserEntry`로 검증(종류, 점의 정수·범위, 깊이, 개수)해서 틀린 것은 버리고, 저장소를 못 쓰면 메모리에서만 동작합니다. 대화상자에서 지울 수 있고 사용자 항목은 문서에 넣을 때 `honorMatrix`를 켭니다.
  서버는 사용자 항목과 갤러리 항목을 구별하지 않고 `check_new_shape`/`check_child`가 같은 규칙으로 검사합니다.
- **한계**: 곡선·호는 기존 `curve`/`arc` 표현의 범위(베지어 조각, 부채꼴/활꼴)만 씁니다. 그리기마당 항목의 자식으로는 글과 그림을 받지 않습니다(`only drawing shapes without text can be grouped`).
  한글의 도형 모양이 이것과 일치하는지는 확인하지 못했습니다 — 모양은 같은 이름의 그리기마당 항목과 닮게 그렸을 뿐입니다 [추정].
- **시험**: `tests/test_editor_drawlib.py`(서버, node 필요) — 갤러리의 모든 도형(132개)을 HWPX·HWP로 저장해 다시 읽고 서로 변환, 변경 없는 저장은 바이트 동일, 다각형 점·묶음 자식, 잘못된 도형 18가지의 400.
  `tests/test_editor_drawlib_e2e.py`(Chrome) — 갤러리 대화상자, 범주마다 하나씩 넣고(별, 판단, 나누기, 오른쪽 화살표, 달력, 둥근 사각형) 고치고 저장·다시 읽기, 내 그리기마당(저장·깨진 값 버림·50 mm로 넣기·지우기).
  [관찰] 그림은 `$S/agent-drawlib/shots`의 화면 캡처로 확인했고 한글 뷰어에서는 열어 보지 않았습니다.

### 라벨 문서 만들기 (도구 > 라벨 문서 만들기…)
- **무엇을 만드나**: 새 문서(저장하지 않은 문서) 하나에 **한 쪽에 표 하나**(쪽마다 별도 문단, 둘째 쪽부터 `page_break`). `app/labels.py`가 HWPX를 만들고 HWP는 `hwpx_to_hwp`로 바꿉니다(`POST /api/labels`, `GET /api/labels`는 규격 목록).
  - 규격은 **크기만 말하는 일반 규격** 14개(`A4 2×5 (99.1×57 mm)` 꼴)와 직접 입력(용지, 라벨 크기, 열·행, 왼쪽·위쪽 여백, 가로·세로 간격). 상표나 제품 번호는 쓰지 않았습니다. 용지는 세로만 받습니다.
  - 표 칸의 폭·높이가 라벨 크기(고정), 라벨 사이 간격은 폭·높이가 간격인 빈 칸(칸 안 여백 0, 1 pt 빈 문단)입니다. 쪽 여백(왼쪽·위쪽)이 표를 첫 라벨 자리에 놓고 **머리말·꼬리말 여백은 0**입니다(`layout.js`가 본문 위를 `top + header`로 잡기 때문).
  - 선: 기본 없음, "점선 안내선"을 켜면 칸 테두리가 `DOT 0.12 mm #808080`입니다. 안쪽 여백(`pad`, 칸 여백)은 기본 2 mm.
- **내용**: 같은 내용 되풀이(개수를 비우면 첫 쪽을 채움) 또는 메일 머지 자료(`merge.py`의 `read_source`·`record_values`를 그대로 씀; 파일 경로나 붙여넣은 글, `{{필드}}` 자리표시자)에서 레코드마다 라벨 하나. 시작 위치(행·열)를 주면 첫 쪽의 앞 칸은 비워 둡니다(이미 쓴 용지). 없는 필드는 빈 글로 두고 경고를 돌려줍니다.
  한도: 라벨 20000개, 400쪽, 글 5000자, 열 20·행 60.
- **치수 [관찰]**: 칸 크기와 위치는 HWPUNIT 정수로 반올림하므로 mm와 어긋나는 것은 0.1 mm 안입니다(시험이 5개 규격 × 2형식에서 모든 칸의 위치·크기를 확인). 라벨이 용지 가장자리까지 꽉 차는 규격은 반올림으로 표가 쪽보다 최대 3 HWPUNIT 커질 수 있어, 격자를 밀고 라벨 크기를 1~3 단위 줄입니다.
- **[추정]** 표 높이와 본문 높이가 정확히 같으면 한글이 쪽을 하나 더 만들 수 있어 본문을 표보다 0.5 mm 높게 잡았습니다(아래 여백을 0.5 mm 줄임). 고정 칸 높이는 글이 들어가면 늘지 않는다고 보았습니다. 점선 테두리가 인쇄에서 안내선으로 나온다는 것도 확인하지 못했습니다. 이 셋은 한글 뷰어로 보지 않았습니다.
- **시험**: `tests/test_editor_labels.py`(서버 22개) — 규격 일반성, 5개 규격 × 2형식의 칸 위치(0.1 mm), 직접 입력(간격·여백·칸 여백), 시작 위치와 쪽 수, 메일 머지(경고, 쪽 나눔), 변환, 점선/없음, 규격 목록, 잘못된 요청 약 45가지의 400.
  `tests/test_editor_labels_e2e.py`(Chrome 5개) — 대화상자와 쪽 미리 보기, 되풀이 새 문서 수정·저장(양 형식), 붙여넣은 자료와 시작 위치, 잘못된 값의 메시지.

### 쪽 단위 편집 (쪽 > 현재 쪽 복제, 현재 쪽 지우기)
- 한글 파일에는 "쪽"이 없고 쪽은 조판 결과입니다. 그래서 단위를 **편집기가 보여 주는 조판**으로 정했습니다 `js/pageops.js`:
  - **문단의 쪽 = 그 문단의 첫 줄(표면 첫 행)이 그려지는 쪽.** 이 쪽에서 시작하는 문단들이 "현재 쪽의 내용"입니다. 앞 쪽에서 이어지는 문단은 속하지 않습니다.
  - **마지막 문단이 다음 쪽까지 이어지면 문단 전체를 가져갑니다**(여러 쪽에 걸친 문단은 시작한 쪽의 것, 쪽에 걸쳐 나뉜 표도 시작한 쪽의 것). 지우기는 이어지는 부분까지 지우고, 복제는 문단 전체를 복사해 새 쪽들로 이어집니다.
  - 떠 있는 개체는 붙은 문단을 따라갑니다. 이 정의는 한글이 말하는 쪽과 다를 수 있습니다 [추정].
- **지우기**: 확인을 묻고(`window.confirm`) 그 문단들을 목록에서 뺍니다. 구역·열 정의·머리말·쪽 번호 같은 **고정 컨트롤**(`M.STICKY`)이 든 문단은 그 컨트롤을 뒤따르는 문단 앞으로 옮기고(없으면 비운 문단으로 남김) 구역 설정이 사라지지 않게 합니다. 문서가 통째로 비면 빈 문단 하나를 남깁니다. 되돌리기 한 번(`commit` 한 번).
- **복제**: 문단들을 마지막 문단 바로 뒤에 넣고 첫 문단에 쪽 나누기를 겁니다. 복사본 만들기는 붙이기와 같은 모듈(`js/clone.js`, 서버 `app/clone.py`, 아래 "개체 복사·붙여넣기")이라
  표·그림·도형·연결선·수식·차트·OLE·양식 개체·각주·미주·자동 번호가 새 식별자를 가진 사본이 됩니다.
  구역·열·머리말·쪽 번호 등 고정 컨트롤과 책갈피·찾아보기 표시·표식은 복사하지 않습니다(이름이 겹치면 안 됨). 되돌리기 한 번.
  저장 전에 서버에 `POST /api/doc/<id>/check`로 "이 모델이 저장되는지"를 물어(복사본 어댑터, 파일·어댑터 그대로) 규칙에 걸리면 **아무것도 바꾸지 않고** 이유를 알립니다.
- **거절하는 경우**(메시지로 알림, 문서는 그대로): 이 쪽에서 시작하는 문단이 없음(앞 쪽에서 이어지는 내용뿐), 한 쪽에 구역이 둘 이상, 읽기 전용(배포용) 문서, 필드가 블록 밖으로 이어짐(지우기) 또는 문단을 넘는 필드(누름틀 등, 복제),
  홀짝 조정·알 수 없는 컨트롤(복제), 서버 점검 실패(예: 선 끝점이 상자 밖인 도형, 호스트 없는 하이퍼링크 주소, 알 수 없는 필드 종류).
- **시험**: `tests/test_editor_pageops.py`(서버) — 점검 엔드포인트(좋은 모델은 200과 파일 그대로, 나쁜 모델 10가지는 400이고 어댑터가 그대로), 복제된 문단의 저장·다시 읽기·변환.
  `tests/test_editor_pageops_e2e.py`(Chrome 11개) — 표가 든 쪽 복제(쪽 수 +1, 표 둘, 열쇠가 다름, 되돌리기 한 번, 양 형식 저장), 그림 복제(다시 올림), 지우기(묻기, 거절하면 그대로, 되돌리기·다시 하기, 양 형식), 다음 쪽까지 이어지는 문단 통째, 이어지는 쪽의 거절, 읽기 전용, 각주가 든 쪽 거절, 첫 쪽 지우기에서 구역 설정 유지.
- **한계**: 표 안·머리말 안의 쪽은 다루지 않습니다(구역 본문 목록만). 쪽 번호·바탕쪽 설정은 쪽 단위가 아니라 구역 단위이므로 복제해도 따로 생기지 않습니다. 복제한 쪽의 쪽 번호는 조판이 새로 매깁니다.

## DOCX / ODT 내보내기와 불러오기 (다른 이름으로 저장 > Word·OpenDocument, 열기)

공개 표준(ECMA-376 / ISO 29500의 WordprocessingML, ODF 1.2 / ISO 26300)과 직접 확인한 동작만 썼고 다른 프로젝트의 코드는 쓰지 않았습니다. 표준 라이브러리(`zipfile`, `xml.etree`)만 씁니다.
참고한 공개 문서: https://www.ecma-international.org/publications-and-standards/standards/ecma-376/ , https://docs.oasis-open.org/office/v1.2/OpenDocument-v1.2.html (내용을 옮기지 않고 링크만 둡니다).

### 구조: 중립 모델(IR)을 가운데 둔 허브
- 형식 쌍마다 변환기를 만들지 않고 `office/ir.py`의 중립 모델(`Doc`/`Section`/`Paragraph`/`Table`/`Style`/`ListDef` 등)을 가운데 둡니다.
  내보내기: HWPX(또는 HWP 5.0을 `hwp5.to_hwpx.convert`로 바꾼 HWPX) → `office/from_hwpx.py` → IR → `export/docx.py`·`export/odt.py`.
  불러오기: `importers/docx.py`·`importers/odt.py` → IR → `office/to_hwpx.py` → HWPX 바이트(`HwpxDocument` 작성기 사용, `validate_hwpx` 통과).
- 길이는 HWPUNIT(1/7200 inch)로 들고, DOCX는 twip(= HWPUNIT/5)·EMU(= HWPUNIT×127), ODT는 cm로 바꿉니다. 글자·문단 서식은 모두 Optional(없으면 상속)이고 문단·글자에는 스타일과 다른 값만 담습니다.
- 모듈 규약: `export.docx.export(hwpx_or_hwp_bytes) -> bytes`, `export_ex(...) -> (bytes, warnings)`, `importers.docx.import_(bytes) -> HWPX bytes`, `import_ex -> (bytes, warnings)` (odt도 같음).
  `export/__init__.py`의 `FORMATS`가 형식 이름 → (이름표, 확장자, MIME, export, export_ex)이고 `format_for_path`가 확장자로 고릅니다. 다른 내보내기(TXT·HTML 등)는 이 사전에 한 줄을 더하면 됩니다.

### 편집기 연결
- 서버(`app/officeio.py` + `app/server.py`): `Session.open`이 파일 내용으로 DOCX/ODT를 알아보고(`sniff`: ODT는 `mimetype`, DOCX는 `[Content_Types].xml`+`word/`) `_open_office`가 HWPX로 바꿔 **저장하지 않은 새 문서**로 엽니다(경로 없음, 이름은 원본 이름의 `.hwpx`, 안내 문구와 생략 건수는 `notice`). 원본 파일은 읽기만 합니다.
  `POST /api/doc/<id>/export` `{model, path, format?}`는 `scratch_bytes`(편집기가 저장할 바이트를 복사본에서 만듦)로 현재 상태를 얻어 변환하고 임시 파일 → 이름 바꾸기로 씁니다. 열린 문서의 경로·형식·저장 상태는 그대로이고, 배포용 문서는 400입니다. `OfficeError`와 변환 중 예외는 모두 400입니다.
  `/api/fs`의 기본 확장자에 `.docx`, `.odt`가 늘었습니다.
- 화면(`js/app.js`, `index.html`): 저장 대화상자의 형식 상자에 Word(.docx)·OpenDocument(.odt)가 있고, 고르거나 이름 끝에 확장자를 쓰면 `save` 대신 `exportOffice`를 부릅니다(토스트에 근사·생략 건수). 열기 대화상자는 목록에 두 형식도 보입니다.

### 내보내기가 담는 것
- 쪽: 용지 크기·방향·여백·머리말/꼬리말 간격(구역별). 한글은 본문 위쪽 = 위 여백 + 머리말 높이라서 DOCX는 `w:top = 위+머리말`, `w:header = 위`로, ODT는 머리말 스타일의 `min-height`로 옮깁니다. 가로 쪽은 HWPX의 NARROWLY 표시와 맞바꿉니다. [관찰]
- 문단: 정렬·왼쪽/오른쪽/첫 줄 들여쓰기·줄 간격(퍼센트·고정·최소)·문단 위/아래 간격·쪽 나눔·다단 나눔. 글자: 한글 글꼴 칸(eastAsia / `style:font-name-asian`)·크기·굵게·기울임·밑줄·취소선·색·음영(강조)·위/아래 첨자·자간.
- 이름 있는 스타일(개요 수준 포함), 글머리표·번호(수준별 들여쓰기는 문단에 명시), 표(병합·열 너비·칸 테두리·배경·세로 맞춤·머리 행), 그림(글자처럼 취급은 인라인, 그 밖은 문단에 붙인 앵커; PNG/JPEG/GIF/BMP만), 머리말·꼬리말(쪽 번호·전체 쪽수 필드), 각주·미주, 하이퍼링크·책갈피, 수식(스크립트 글자로).
- 변경 추적 문서는 최종본으로 내보냅니다(삭제한 글·개체는 빼고 넣은 것은 남기며 `warnings`에 알림). TXT/HTML/Markdown도 같습니다.
- 메모는 DOCX에서 Word 메모(`word/comments.xml`), ODT에서 `office:annotation`이 됩니다. 머리말·꼬리말·각주 안의 메모와 TXT/HTML/Markdown의 메모는 건수를 알리고 뺍니다.
- 담지 않는 것: 글상자는 한 칸짜리 표로, 그 밖의 그리기 개체·OLE·차트·양식 개체·숨은 설명은 빼고 `warnings`에 건수를 남깁니다. 덧말(dutmal)과 글자 겹침은 글자(본말)만 남깁니다. 지원하지 않는 그림 형식(EMF/WMF 등)도 같습니다.
- DOCX 구성: `[Content_Types].xml`, `_rels/.rels`, `word/document.xml`, `styles.xml`, `numbering.xml`, `settings.xml`, `fontTable.xml`, `footnotes.xml`/`endnotes.xml`(구분선 id -1, 0), 머리말·꼬리말 부품과 자체 rels, `word/media/*`, `docProps/*`. 요소 순서는 스키마(rPr·pPr·tblPr·tcPr)를 따릅니다. [스펙]
- ODT 구성: 첫 항목이 압축 없는 `mimetype`, `META-INF/manifest.xml`, `content.xml`, `styles.xml`, `meta.xml`, `Pictures/*`. 쪽마다 쪽 배치 + 바탕쪽, 구역이 바뀌는 첫 문단·표에 `style:master-page-name`, 제목은 `text:h` + `text:outline-style`. [스펙]

### 불러오기가 읽는 것과 안전 한계
- DOCX/ODT의 루비는 덧말(`hp:dutmal`)이 됩니다(200자를 넘으면 `본말(덧말)` 글자). ODT에서 쪽에 고정한 그림·글상자는 가까운 문단에 놓고 `warnings`에 알립니다.
- DOCX: `docDefaults`와 스타일 상속 사슬, 번호 정의(수준·글머리표), 표 스타일 테두리, `gridSpan`/`vMerge`, `PAGE`/`NUMPAGES`/`HYPERLINK` 필드(복합·간단 모두), `AlternateContent`(Choice만), `sdt`, 글상자(한 칸짜리 표로), `oMath` 글자, 쪽/단 나눔(문단을 나눠 `break_before`로), 각주·미주, 머리말·꼬리말(`first`는 무시), 그림.
  ODT: 자동 스타일(`P1` 등)을 문단에 접고 가장 가까운 이름 있는 스타일을 씁니다. 반복 열·행, 덮인 칸, 바탕쪽 전환(새 구역·쪽 나눔)을 처리합니다.
- 모르는 부품·요소는 조용히 무시합니다. 제목 스타일은 한글의 "개요 N"에 맞추지 않고 원본 이름의 사용자 스타일로 둡니다. 고정/최소 줄 간격은 퍼센트로 근사합니다. [추정: 한글에서 열었을 때 줄 높이가 원본 Word와 조금 다를 수 있음]
- 한계는 `office/safe.py`: HWPX 읽기와 같은 zip 한계(항목 수·풀린 크기·압축비)를 재사용하고, `<!DOCTYPE`·`<!ENTITY`는 거절, XML 128 MB·깊이 200·노드 600만 상한, 경로를 벗어나는 이름은 버리며 표 칸은 25만 개까지입니다. 네트워크는 쓰지 않습니다(외부 그림 링크는 무시).

### 확인
- LibreOffice(`soffice`, 별도 `-env:UserInstallation`)로 DOCX·ODT를 열어 PDF/PNG로 그려 보고(제목 번호, 글머리표·번호, 병합 표와 머리 행 색, 그림, 각주, 머리말, 쪽 번호), LibreOffice가 만든 DOCX/ODT를 불러와 같은 구조가 나옴을 확인했습니다. [관찰]
  이 환경의 soffice는 한글 글꼴이 안 보여 그림 확인용 복사본에서만 글꼴 이름을 바꿨고 내보낸 파일의 글꼴 이름은 그대로입니다. 한컴 오피스·Word에서 연 확인은 하지 않았습니다. [추정: Word에서도 열림 — 스키마 순서와 필수 부품은 맞췄지만 직접 열어 보지는 못함]
- 샘플 60개 중 `distribution.hwp`(배포용)를 뺀 전부가 두 형식으로 오류 없이 내보내지고, 허브(HWPX → IR → HWPX)로 돌려도 `validate_hwpx`와 `HwpxFile.open`을 통과합니다.

### 시험
- `tests/test_office_export_import.py`: 꾸러미 구성(ODT의 `mimetype` 첫 항목·무압축, 모든 XML 부품 파싱), 내보내기 → 불러오기 왕복(글·병합 표·그림·서식·각주·머리말), 두 번 왕복해도 글이 같음, DOCX ↔ ODT 교차, HWP 입력, 샘플 전부 내보내기(`OPENDOCS_HWP_SAMPLES`),
  해로운 입력(zip이 아님·부품 없음·잘못된 mimetype·DOCTYPE/엔티티·압축 폭탄·깊은 중첩·거대한 표)이 `OfficeError`, 서버(열면 경로 없는 새 문서와 안내·원본 불변, 깨진 파일 400, 내보내기 후 열린 문서 불변·잘못된 이름/폴더 400, 파일 목록에 두 형식).
  `OPENDOCS_HWP_SOFFICE=1`이면 LibreOffice로 변환해 되읽는 시험도 돕니다(기본은 건너뜀; 기본 시험은 약 10초).
- 한글 뷰어 확인: 불러온 문서를 `.hwpx`/`.hwp`로 저장한 파일은 `validate_hwpx`/`validate_hwp`를 통과합니다. 뷰어에서 열어 본 확인은 병합 뒤 메인이 합니다.

## 다른 형식으로 저장하고 열기 (TXT·HTML·Markdown, 파일 > 다른 이름으로 저장/열기)

### 짜임
- `src/opendocs_hwp/docir.py`: 내보내기와 가져오기가 함께 쓰는 **중립 트리**(`Doc` > `Para`/`Table`(칸 `Cell`) > `Text`/`Br`/`Link`/`Image`/`NoteRef`/`Equation`/`Ruby`). 형식마다 따로 모델을 읽지 않고 이 트리만 만들거나 읽습니다.
- `export/`: `walk.py`(편집기 모델 → `Doc`), `text.py`, `html.py`, `markdown.py`. 공통 약속(모듈 docstring에 있음): `export(source, **options) -> bytes`. `source`는 모델 dict, HWPX/HWP 바이트, 경로, 어댑터 중 아무거나입니다.
  그림 파일이 따로 필요하면 `assets={}`에 `폴더/이름 → 바이트`를 채워 줍니다. 모르는 옵션·틀린 값은 `ValueError`. 공통 옵션: `headers`(머리말·꼬리말 넣기, 기본 꺼짐), `numbers`(번호·글머리표 글자, 기본 켜짐).
- `importers/`: `text.py`, `html.py`, `markdown.py`, `build.py`(트리 → HWPX, 라이브러리의 `HwpxDocument` 사용). 약속: `import_(data, *, base_dir=None, name="") -> HWPX 바이트`. 실패는 `ValueError`(`ImportFailed`).
  다른 모듈(DOCX, ODT 등)은 같은 이름으로 옆에 두면 됩니다.
- `app/formats.py`: 형식 목록(`FORMATS`). 한 줄을 더하면 저장 대화상자의 목록, 열기 대화상자의 확장자, 옵션 상자가 모두 따라옵니다. `GET /api/formats`가 이를 편집기에 줍니다(`js/fileformats.js`).

### 서버 (app/server.py)
- `POST /api/doc/<id>/export {model, path, format, options?}` → `{path, name, format, files, size}`. **내보내기는 저장이 아닙니다.** 문서의 경로·이름·형식·`dirty`·어댑터는 그대로이고, 저장하지 않은 모델(편집 중인 내용)이 그대로 쓰입니다.
  거절(모두 400, 500 없음): 모르는 형식, 확장자 불일치, 없는 폴더, 폴더 이름, 열려 있는 문서 자신의 파일, 배포용 문서(복사·변환 제한), 틀린 모델(`check_structure`), 틀린 옵션, 쓸 수 없는 위치.
  그림 폴더(`이름_files/`)는 파일 하나씩, 본문은 맨 뒤에 임시 파일로 쓰고 바꿔치기(`_write_atomically`)합니다. 폴더 이름에 `..`·`/`·`\`이 들어간 그림 이름은 거절합니다.
- 열기: `Session.open`이 `.txt`/`.html`/`.htm`/`.md`/`.markdown`을 가져와 **경로 없는 새 HWPX 문서**(이름 `원본이름.hwpx`)로 엽니다. 원본은 바꾸지 않고, 변환 결과는 `validate_hwpx`를 통과해야 합니다. 안내 문구(`notice`)가 붙고 편집기가 토스트로 알립니다.
  HTML·Markdown의 그림은 `data:` 주소이거나 **그 파일이 있는 폴더 아래의 파일**일 때만 넣습니다(심볼릭 링크를 풀고 확인, `..`·절대 경로·체계(`http:`)·역슬래시 거절). 네트워크는 쓰지 않습니다.
- `/api/fs`의 확장자 거름 목록의 확장자 한 개 길이 한도를 8자에서 10자로 넓혔습니다(`.markdown`; 개수 한도 12개는 그대로) [관찰: 기존 시험이 개수 한도를 확인함].

### 내보내기 규칙
- **TXT**: UTF-8(기본), UTF-8 BOM, UTF-16(LE+BOM), CP949; 줄바꿈 LF/CRLF. 표는 칸을 탭으로, 줄은 줄바꿈으로. 각주·미주는 맨 끝에 `[1] ...`. 머리말·꼬리말은 `headers`일 때만. 번호·글머리표는 글자로 앞에 붙입니다.
- **HTML**: 한 파일의 HTML5(`<!doctype html>`, UTF-8, CSS는 `<style>` 하나). 개요 수준 → `h1`~`h6`, 글자 서식(굵게·기울임·밑줄·취소선·위/아래 첨자·색·배경·글꼴·크기), 문단 정렬·들여쓰기·간격, 표(`colgroup`, `thead`, `rowspan`/`colspan`, 테두리·배경), 목록(`ol`/`ul`, 번호 모양 `type`; `lists=text`면 글자 번호),
  링크(하이퍼링크 필드), 각주(`section.footnotes`, 되돌아가기 링크), 쪽 나눔(`page-break-before`), 수식(`<script type="text/x-hwp-equation">` 안의 수식 글자), 코드 모양 글꼴 문단(`pre>code`), 도형·OLE 등은 건너뛰고 HTML 주석에 개수와 종류를 남깁니다. 그림은 `data:` 주소(기본) 또는 `이름_files/`, 또는 넣지 않음.
  모든 글자·속성은 이스케이프하고, 링크는 `http`/`https`/`ftp`/`mailto`/`#`/상대 경로만 씁니다(`javascript:` 등은 글자만 남김).
- **Markdown**: CommonMark + GFM 표. 제목은 ATX(`#`), 목록은 4칸 들여쓰기, 코드 문단은 울타리, 표는 첫 줄을 머리글로(합친 칸은 풀어서 쓰고 주석으로 알림), 각주 `[^1]`, 그림은 `이름_files/` 또는 `data:`(옵션), 특수 문자는 이스케이프, 줄 시작의 `#`·`-`·`1.` 등도 이스케이프합니다.
  밑줄·위/아래 첨자는 Markdown에 없어 인라인 HTML(`<u>`, `<sub>`, `<sup>`)로 씁니다.
- 번호 글자는 편집기의 조판(`layout.js numberingPass`/`formatNumber`)과 같은 규칙을 `walk.py`로 옮겼습니다. 한글 자체가 보여 주는 번호와 같은지는 모든 번호 모양에서 확인하지 못했습니다 [추정].

### 가져오기 규칙
- **TXT** 글자 코드 순서: ① BOM(UTF-8, UTF-16, UTF-32) ② BOM 없는 UTF-16(16비트 단위의 90% 이상이 ASCII·한글이면) ③ 엄격한 UTF-8 ④ CP949 ⑤ 깨진 곳을 대체한 UTF-8. 한 줄이 한 문단, 탭 유지. BOM 없는 UTF-16의 판정은 경험적인 방법입니다 [추정].
- **HTML**: 표준 라이브러리 `html.parser`. 규칙은 붙여넣기(`js/htmlpaste.js`)와 같은 방향입니다: `h1`~`h6` → 스타일 `개요 N`(문단 모양의 자동 개요 번호는 끔), `p`/`div`/`li`/`pre`, `b/strong`·`i/em`·`u`·`s/del`·`sup`·`sub`·`font`·`span style`, `a`(링크), `br`, `ul/ol`(중첩), `table`(`rowspan`/`colspan`, `th`는 머리 행, 배경색), `img`, 각주(`section.footnotes`, `sup>a`).
  `<style>`의 간단한 규칙(`tag`, `.class`, `tag.class`)과 `style` 속성의 `color`, `background`, `font-*`, `text-align`, `margin-left`, `text-indent`, `white-space`, `display:none`을 읽습니다. `script`·`style`·`iframe`·`object`·`svg`·`form` 등과 숨긴 내용은 버립니다. 링크는 편집기의 `marks.check_target` 규칙을 통과한 것만 링크로 만들고, 나머지는 글자만 남깁니다.
  표 안의 표는 줄로 펼칩니다(칸 안에 칸을 넣지 않음).
- **Markdown**: 신중하게 줄인 CommonMark: ATX/Setext 제목, 문단·강한 줄바꿈, 강조(구분자 알고리즘), 코드(들여쓴 것·울타리), 인용(중첩), 목록(중첩·번호 시작), 구분선, 링크·참조 링크·자동 링크·그림, GFM 표·취소선·각주, 줄 안 HTML(`<u>`, `<sub>`, `<sup>`, `<br>`). 그 밖의 HTML 블록은 글자로 둡니다.
- 한도(`importers/__init__.py`): 파일 64 MB, 중첩 100, 노드 150만, 표 칸 4만, 합친 칸 200, 그림 하나 20 MB·합계 100 MB, 문단 40만. 넘으면 400. 깊은 중첩은 납작하게 펴고 인용은 한 문단으로 둡니다.
- 가져온 문서는 **새 문서**이므로 서식은 근사입니다. 링크는 `HwpxAdapter.apply`로(편집기가 저장할 때와 같은 길) 하이퍼링크 필드로 만듭니다.

### 한계
- TXT·Markdown에는 서식·표 병합·그림 위치가 없어 내용만 남습니다. HTML은 한글의 조판(쪽, 단, 표 안의 정확한 크기, 도형, 글상자 위치)을 재현하지 않습니다.
- 각주는 번호 순서로 이어 붙이고(편집기의 번호 매기기를 쓰지 않음), 미주도 같은 목록에 들어갑니다. 수식은 수식 글자 그대로이고 렌더링하지 않습니다.
- 내보낸 뒤 다시 가져와도 빈 문단(Markdown), 앞 들여쓰기, 글꼴 이름은 같지 않을 수 있습니다. 글자 내용은 같습니다.
- 한글 뷰어에서의 모양은 병합 뒤 확인이 필요합니다(가져온 .hwpx/.hwp를 열어 보는 일). 이 작업에서는 뷰어를 열지 않았습니다.

### 시험
- `tests/test_export_import.py`(22): TXT 인코딩·옵션, HTML 구조·균형·그림 폴더·링크·쪽 나눔, Markdown 이스케이프, 왕복(HTML·Markdown·TXT), CSS 해석, 각주, 글자 코드 판정, 악성 입력(스크립트·`javascript:`·네트워크 그림·깊은 중첩·무작위 바이트), **모든 샘플을 세 형식으로 내보내기**(깨지지 않음, UTF-8, 태그 균형)와 다시 가져오기.
- `tests/test_export_import_server.py`(10): `/api/formats`, 내보내기(파일·그림 폴더, 문서가 그대로, 저장하면 바이트 같음), 400 열 가지, 열기(경로 없는 새 문서·안내), 폴더 밖 그림 무시, 나쁜 파일.
- `tests/test_export_import_e2e.py`(Chrome, 4): 저장 대화상자 형식 목록·옵션·안내, 내보내기 뒤 문서 그대로, 확장자 입력으로 형식 고르기, 오류 토스트, `.md`/`.html` 열기.

### 두 내보내기를 한 목록으로 (병합 메모)
- 형식 목록은 하나입니다. 편집기 쪽은 `app/formats.py`(`GET /api/formats`, 고르기 목록·선택 사항·열기 확장자)이고 DOCX·ODT도 여기 `office=True`로 들어 있습니다.
  파일 쪽 등록부는 `export/__init__.py`의 `FORMATS`(docx, odt, txt, html, md)입니다.
- `POST /api/doc/<id>/export`는 하나입니다. `format`이 docx·odt면(없으면 파일 이름 끝으로 판단) `Session.export_office`(`app/officeio.py`, 선택 사항 없음)로,
  나머지는 `Session.export`로 갑니다. 열기는 DOCX·ODT를 이름이 아니라 꾸러미 내용(`officeio.sniff`)으로 알아보고, TXT·HTML·Markdown은 확장자(`formats.import_format`)로 알아봅니다.

## 동영상 개체와 글상자 연결 (입력 > 동영상 넣기…)

만든 곳: 편집기 `app/video.py`(형식 판별, 레코드, 검사, 기본 포스터), `app/pictures.py`(`UploadStore.add_video`), 두 어댑터의 `kind: 'ole'` + `video` 항목,
`hwp5/writer.py`·`hwp5/to_hwpx_objects.py`(변환), 두 검증기, 서버 `POST /api/doc/<id>/video`와 `Range`를 받는 `GET .../bin/<키>`, 클라이언트 `static/js/video.js`.
공개 근거: HWP 5.0 문서 형식 revision 1.3의 4.3.9.8 "동영상 개체", 표 57(`HWPTAG_VIDEO_DATA` = `HWPTAG_BEGIN+82`), 표 3(FileHeader 속성 비트 16 "비디오 컨트롤 포함 여부"),
표 122~126.

### 파일 속의 모양
- [스펙] **HWP 5.0**: `gso ` 컨트롤(개체 공통 속성) 아래 `SHAPE_COMPONENT`(컨트롤 ID `$vid`)와 그 자식 `HWPTAG_VIDEO_DATA`. 데이터는 `INT32` 종류(0 로컬, 1 웹) 뒤에
  로컬이면 `UINT16` 동영상 BinData ID와 `UINT16` 썸네일 BinData ID(표 125, 길이 4), 웹이면 태그 문자열과 `UINT16` 썸네일 ID(표 126).
- [추정] 표 126은 문자열 앞의 길이 칸을 적지 않았습니다(표의 전체 길이도 `2×len+2`). 다른 가변 문자열처럼 `UINT16` 글자 수 + `WCHAR[len]`으로 읽고 씁니다.
  `$vid`의 `SHAPE_COMPONENT`는 그림·OLE와 같은 배치(`shape_component`)를 쓰고 `VIDEO_DATA`가 그 자식(레벨 +1)이라는 것도 같은 [추정]입니다. 한글이 저장한 동영상 파일은 표본 60개에 없어 [관찰]한 적이 없습니다.
  `VIDEO_DATA`가 `SHAPE_COMPONENT`의 자식이 아니라 컨트롤의 자식인 파일도 읽을 수 있게 둘 다 찾습니다.
- 썸네일이 없을 때(0)가 한글에서 허용되는지는 알 수 없어서 [추정] 새 동영상은 항상 포스터를 가집니다. 고르지 않으면 서버가 어두운 16:9 PNG에 재생 기호를 그린 기본 포스터를 만들어 넣습니다(`default_poster`).
  읽을 때는 목록에 없는 ID를 0 취급(포스터 없음)으로 둡니다.
- [스펙] **FileHeader 비트 16**: HWPX→HWP 변환(`hwpx_to_hwp`)과 편집기에서 새 동영상을 저장할 때 켭니다. 동영상이 없는 파일에서는 건드리지 않으므로 바이트 그대로입니다.
- 동영상 파일의 BinData는 `EMBEDDING`에 "압축하지 않음"(속성 비트 4~5 = 2, 값 `0x0021`)으로 적고 스트림도 그대로 둡니다(이미 압축된 데이터라서). 읽을 때는 BIN_DATA의 압축 칸을 따릅니다(0이면 파일을 따름).
- **HWPX**: `hp:video`. 속성 `videotype`(`Local`/`Web`), `fileIDRef`(manifest의 동영상 항목), `imageIDRef`(manifest의 포스터), `tag`(웹)이고 공통 개체 속성과 `offset/orgSz/curSz/flip/rotationInfo/renderingInfo` + `sz/pos/outMargin`을 둡니다.
  **[관찰]**: 한글이 저장한 hwpxlib의 `testFile/reader_writer/SimpleVideo.hwpx`의 `hp:video`도 같은 속성 이름·순서, `videotype="Local"`이고 끝에 `hp:shapeComment`("동영상입니다.")가 있습니다.
  다른 점: 한글은 동영상 항목을 `imageN` id, `media-type="image/avi"`처럼 `image/확장자`로 올리고, 이 표본은 동영상을 파일 밖에 연결(`isEmbeded="0"`, href는 만든 사람 컴퓨터의 절대 경로)했습니다.
  이 편집기가 쓴 `videoN`·`video/mp4` 항목도 한글 뷰어에서 포스터와 재생 단추가 보입니다(2026-12-03 확인). 연결된 동영상은 HWP 5.0으로 바꿀 때 LINK 종류 BIN_DATA 기록(속성 종류 0, 절대 경로·상대 경로 [스펙 표 17], 우리는 같은 경로를 두 번 씀)이 되고 BinData 흐름은 없습니다. 동영상은 이 기록을 목록 순서 번호(1부터)로 가리킵니다 [추정: 연결 항목의 번호 매김을 보여 주는 한글 표본이 없음]. HWP 5.0 → HWPX는 그 기록을 다시 `isEmbeded="0"`·href=경로인 매니페스트 항목으로 만듭니다. 한글 뷰어에서 연결 기록이 든 HWP를 열어 보는 확인은 남았습니다.
  읽을 때는 `videotype`/`videoType` 대소문자를 가리지 않습니다. 파일은 `BinData/videoN.mp4`로 manifest에 `video/mp4` 등으로 올립니다(`content.hpf`의 `media-type`).
- 웹 동영상의 `tag`는 스펙대로 "웹 태그"입니다. 편집기는 주소(URL)나 퍼가기(embed) 코드를 그대로 `tag`에 넣고, 화면용 `url`은 그 안의 첫 `http(s)://` 주소입니다. 한글이 `tag`에 어떤 형식(주소만, `<iframe>` 코드)을 기대하는지는 모릅니다 [추정].

### 모델 (`kind: 'ole'`, `chart` 대신 `video`)
- `{kind: 'ole', className: '동영상', src: <포스터 키 또는 null>, video: {type: 'local'|'web', file, poster, tag, url, format, mime}, ...그림처럼 inline/width/height/pos/outMargin}`.
  동영상은 OLE 항목의 한 갈래로 두었습니다. 그래서 배치·고르기·끌기·크기·개체 속성 대화상자·쌓임 순서·삭제·되돌리기·복사가 그림과 같은 코드를 씁니다(`OBJ.snapshot`/`changes`, `pic_base`). 회전 손잡이와 캡션은 OLE처럼 없습니다.
- 키(`file`, `poster`)는 `GET /api/doc/<id>/bin/<키>`가 내줍니다: HWPX는 manifest id, HWP는 BinData 저장소 id, 올린 것은 `v1`(동영상)/`u1`(그림). 동영상은 `Content-Type: video/…`(manifest가 틀려도 확장자로 바로잡음)와
  `Accept-Ranges: bytes`, `Range: bytes=a-b`/`a-`/`-n`이면 206 + `Content-Range`, 범위가 밖이면 416, 모르는 형식의 `Range`는 무시하고 200. `<video>`가 탐색할 수 있게 한 것이고 HEAD도 같은 길입니다.
- 읽을 수 없는 `VIDEO_DATA`(모르는 종류 값, 짧음)는 동영상으로 보이지 않고 기존처럼 알 수 없는 그리기 개체(`shape`)로 남으며, 레코드는 한 바이트도 바뀌지 않습니다. 검증기는 이 경우를 경고로만 알립니다.
- 바뀌지 않은 동영상은 바이트까지 그대로입니다. 위치·크기만 바꿀 수 있고(그림과 같은 규칙) 동영상 파일·포스터·웹 태그를 고치는 기능은 없습니다. 지우고 새로 넣습니다.

### 새 동영상 (새 컨트롤 규약)
- 올리기: `POST /api/doc/<id>/video`(토큰 필수, 본문은 파일 바이트 그대로)가 `{id: "v1", format, mime, size}`를 돌려줍니다. 형식은 이름·`Content-Type`이 아니라 **바이트 머리**로 정합니다(`detect`):
  mp4(`ftyp`), mov(`ftyp qt`/QuickTime 상자), webm(EBML + `webm`), avi(`RIFF…AVI `), wmv(ASF 머리). 그 밖의 Matroska·빈 본문·다른 파일은 400.
- **한도는 그림과 같은 것**: 파일 하나 20 MB(`MAX_IMAGE_BYTES`, `Content-Length`가 넘으면 본문을 읽지 않고 413), 한 문서의 올린 것(그림+동영상) 합계 256 MB(`MAX_UPLOADS_BYTES`). 대화상자가 이 한도를 글로 보여 주고 파일을 올리기 전에 크기·확장자를 검사합니다.
- 새 항목: `{tmp, c: "~tmp"(클라이언트만), cs, kind: 'ole', inline, width, height, zOrder, outMargin, pos, className, video: {type: 'local', file: 'v1', poster: 'u1'|null} 또는 {type: 'web', tag, poster}}`.
  `inline`은 true·false 모두 받습니다(글자처럼 취급 또는 떠 있는 개체). 새 개체는 그림처럼 `OBJ.new_base`를 기준으로 보낸 배치 값을 모두 씁니다. 크기 기본은 24000×13500(84.7×47.6 mm, 16:9).
  파일이 없거나(`file`이 올린 동영상 아님), 포스터가 그림 올린 것이 아니거나, 웹 태그가 `http(s)://` 주소를 담지 않거나(4000자·제어 문자 상한), 크기·`inline`이 틀리면 `EditError` → 400이고, 어댑터는 아무것도 쓰지 않은 채입니다(검사가 쓰기보다 먼저).
  - HWPX: `file._add_binary`(`BinData/videoN.ext`/`imageN.ext`, 같은 바이트는 한 번만)와 `hp:video`.
  - HWP: 동영상용 `BIN_DATA`(비압축)와 포스터용 `BIN_DATA`, `gso `/`$vid`/`VIDEO_DATA` 레코드, FileHeader 비트 16. `upload_items`/`upload_bins`로 같은 올림이 한 번만 들어가고, 저장이 거절되면 기존 규칙대로 어댑터를 다시 만듭니다.
- 변환: HWPX→HWP(`SectionWriter.video`/`video_component`)는 `fileIDRef`/`imageIDRef`를 저장소 id로 바꾸고 비트 16을 켭니다. HWP→HWPX(`to_hwpx_objects.video_element`)는 BinData를 `videoN.ext`로 manifest에 올립니다
  (`MEDIA_TYPES`에 mp4·webm·mov·avi·wmv). 없는 BinData를 가리키면 변환 오류입니다. 웹 동영상의 태그도 그대로 갑니다.
- 검증기: `hwpx/validate.py`는 `videotype`가 Local/Web인지, 로컬의 `fileIDRef`·`imageIDRef`가 manifest에 있는지, 웹에 `tag`가 있는지 봅니다. `hwp5/validate.py`는 `VIDEO_DATA`가 `SHAPE_COMPONENT` 아래에 있는지, BinData id가 DocInfo에 있는지(오류),
  읽을 수 없는 레코드와 비트 16이 꺼져 있는 것(경고)을 봅니다.

### 화면과 재생
- 그리기: 포스터를 상자에 가득(`xMidYMid slice`) 깔고 가운데에 반투명 원과 흰 삼각형(재생 기호)을 그립니다. 포스터가 없으면 어두운 바탕입니다. 웹 동영상은 아래 왼쪽에 "웹 동영상" 글자가 붙습니다(`renderVideoEntry`, `g.video[data-video]`).
- 재생: 고른 동영상에서 Enter 또는 두 번 누르기(오른쪽 단추 메뉴 "동영상 재생")는 `#video-player-dialog` 안의 `<video controls>`를 엽니다. `src`는 위 `bin` 경로(토큰 포함, 올린 것은 저장 전에도)이고 닫으면 멈춥니다.
  브라우저가 형식을 못 풀면(`canPlayType`, `error`) 안내 글만 보입니다(avi·wmv는 대개 그렇고 한글에서는 재생됩니다). 더블클릭이 개체 속성 대화상자 대신 재생을 여는 방식은 차트의 데이터 대화상자와 같습니다(`pictureMouseDown`/`openObjectDialog`/`objectKey`를 감쌈).
  웹 동영상은 주소(`code`)와 "브라우저에서 열기" 링크(`target=_blank`, `rel=noopener noreferrer`, `http(s)`만)를 보여 주고, **페이지도 서버도 그 주소를 가져오지 않습니다.**
- 넣기: 입력 > 동영상 넣기…(`insert.video`, 리본에는 넣지 않음 `noRibbon`), 오른쪽 단추 메뉴. 대화상자는 파일/웹 선택, 동영상 파일, 웹 주소, 미리보기 그림(PNG·JPEG·GIF·BMP), 글자처럼 취급, 한도 안내 글입니다.

### 글상자 연결 (서식 > 개체 > 글상자 연결, 연결 끊기; 오른쪽 단추 메뉴, 리본의 그리기/개체)

첫 글상자에 넘친 글이 다음 글상자로 이어집니다.

#### 형식에서 알려진 것
- [스펙] HWP 5.0: 글상자 `LIST_HEADER`(표 65 + 표 89·90)에 다음 글상자를 가리키는 칸은 설명되어 있지 않습니다. [참조 구현: hwplib] 글 최대 폭 뒤 8바이트는 모르는 값이고 [관찰] 표본은 모두 0입니다.
- [관찰: 한글 뷰어] 그 8바이트가 연결입니다. **20바이트 자리 u32 = 상자 자신의 번호, 24바이트 자리 u32 = 다음 상자의 번호**(hwp5-notes.md). 같은 두 상자를 값과 자리만 바꿔 열었을 때 이 배치만 [01]–[20] 왼쪽, [21]–[40] 오른쪽으로 흘렀고,
  꼬리를 그대로 둔 것, u16으로 쓴 것, 순서를 바꾼 것, 24바이트부터 쓴 것, Next만 쓴 것은 모두 왼쪽 상자가 커져 40낱말을 다 담고 오른쪽은 비었습니다. 모두 알림 없이 열렸습니다.
- [스펙: HWPML 3.0 표 96] `PARALIST`에 `LinkListID`, `LinkListIDNext`(설명 없음). HWPX는 `hp:subList`의 `linkListIDRef`, `linkListNextIDRef`입니다. [관찰] 가진 표본의 값은 모두 0입니다.
- [스펙: 한컴 도움말 "글상자 연결"] 첫 글상자를 고르고 연결을 누른 뒤 둘째 글상자를 누릅니다. 빈 글상자에 연결하며, 글이 있는 상자를 고르면 덮어쓸지 묻습니다.
- [관찰: 제3자 렌더러 rhwp의 코드와 이슈 — 한글이 저장한 HWP 5.0을 보고 만든 것] 연결된 글은 **모두 첫 글상자의 문단 목록**에 있고, 다음 글상자는 비어 있으며, 저장된 줄 위치가 다음 상자에서 다시 0부터 시작합니다.
- [관찰: 한글 뷰어, HWPX] 글 40낱말을 첫 상자에만 담은 글상자 둘을 값만 바꿔 열어 보았습니다.
  `linkListIDRef` = 상자 자신의 번호, `linkListNextIDRef` = 다음 상자의 번호이며 **짝만 맞으면 어떤 번호든 됩니다**. 번호를 1·2로 하고 `hp:subList`의 `id`에도 쓴 것, `id=""`로 둔 것, 개체 id를 번호로 쓴 것 모두 [01]–[20]은 왼쪽, [21]–[40]은 오른쪽 상자에 흐르고 두 상자의 크기가 그대로였습니다.
  자신의 번호가 0이면(Next만 있음) 연결되지 않고 첫 상자가 40낱말을 다 담도록 커집니다. 연결이 없는 상자도 커집니다.
  글을 상자마다 나눠 담고 연결하면 왼쪽 상자는 제 [01]–[10]만 보이고 **오른쪽 상자는 비어 보입니다**(그 상자의 글은 가려지고 상자는 더 커짐). 따라서 연결된 글은 모두 첫 상자에 담아야 합니다.
- [관찰: 한글 뷰어] 연결 없는 글상자에 글이 넘치면 한글은 상자를 키워 보입니다(아래 "넘치는 글상자"). 편집기도 같습니다.

#### 모델과 저장
- 모델: 글상자마다 `shape.text.link = {id, next}`(next = 이어지는 상자의 id, 0 = 없음). 글은 첫 상자의 목록에만 있고 나머지는 빈 문단 하나입니다. 위 관찰과 같은 모양입니다.
- 사슬 읽기(`js/linkbox.js`의 `chainsOf`): 가리키는 상자가 없거나, 비어 있지 않거나, 글자 방향이 다르거나, 고리면 그 연결은 무시하고 상자마다 제 글을 보입니다(글이 안 보이게 되는 일이 없음). 번호가 겹치면(복사본) 뒤에 있는 가장 가까운 상자를 고릅니다.
- HWPX에 쓰는 값은 한 곳(`app/objects.py`의 `link_attrs`)에서 정합니다 [관찰: 한글 뷰어에서 흐름 확인]: `linkListIDRef` = 상자의 번호, `linkListNextIDRef` = 다음 상자의 번호, `hp:subList`의 `id`도 그 번호.
  연결이 없으면 `id=""`, 두 값 0. 자신의 번호가 0인 상자의 Next는 값만 보존하고 잇지 않습니다(한글도 잇지 않음).
- HWP 5.0은 같은 두 번호를 `LIST_HEADER` 20..28바이트에 씁니다(`objects.hwp5_apply_link`). 다른 바이트는 그대로 두고, 연결을 바꾸지 않은 상자는 바이트가 같습니다. HWPX ↔ HWP 변환은 사슬을 그대로 옮깁니다.
  u32에 들지 않는 번호나 글상자가 아닌 곳의 연결만 .hwp로 저장할 때 알리고 뺍니다.
- 두 문서가 만나는 곳에서는 번호를 겹치지 않게 옮깁니다: 문서 끼워 넣기(들어오는 번호에 이 문서의 가장 큰 번호를 더함, `shiftLinks`), 문서 비교(이전 문서에서 되살린 상자), 메일 머지의 사본(`merge.py`).
- TXT·HTML·Markdown·DOCX·ODT 내보내기는 글을 첫 글상자에서 한 번, 순서대로 냅니다.

#### 조판 (`layout.js`의 `chainFlow`)
- 상자마다 그 상자의 폭으로 조판하고, 들어가지 않는 줄부터 다음 상자로 보냅니다(줄 아래끝 = 글자 높이까지, 줄 간격은 셈하지 않음). 문단이 갈리면 나머지를 다음 상자 폭으로 다시 줄 나눕니다. 표·개체는 그 문단의 첫 줄과 함께 통째로 옮깁니다.
  어느 줄도 들어가지 않는 작은 상자는 비우고 넘깁니다. 마지막 상자는 남은 글을 모두 받고, 저장된 높이를 넘으면 상태 줄에 "마지막 상자 넘침"이 나오며 키워 보입니다(아래). 세로 정렬은 상자마다 따로, 세로쓰기는 같은 방향끼리.
- 줄마다 어느 상자에 있는지(`chain`)를 달아 캐럿·클릭·위아래 이동(상자 안의 가로 위치를 지킴)·선택·찾기가 상자를 건넙니다. 상자가 앞 쪽에 있어도 줄의 차례는 글의 차례입니다. 글이 닿지 않은 상자를 누르면 글 끝으로 갑니다.
- 저장된 줄 배치(`linesegarray`)는 연결된 글에 쓰지 않고 새로 잽니다(그 값은 다른 폭의 것일 수 있음). 그래서 한글이 만든 연결 파일도 줄 자리가 한글과 조금 다를 수 있습니다 [추정].
- 증분 조판: 사슬의 흐름이 바뀌면 전부 다시 조판합니다(상자가 고친 곳보다 앞 쪽에 있거나 멀리 뒤에 있을 수 있음). 사슬이 그대로면 평소처럼 일부만 합니다.

#### 명령과 고치기
- 거절(이유를 알림): 표 칸·머리말·꼬리말·각주·바탕쪽·글상자 안의 상자(반복해 그려지거나 쪽에 걸쳐 잘림), 묶은 개체 안(개체 하나에 목록이 여럿), 첫 글자 장식·워터마크 상자, 잠긴 상자, 비어 있지 않은 대상, 이미 연결된 대상, 이미 다음이 있는 상자, 고리, 글자 방향이 다른 상자. 글자처럼 취급 상자는 됩니다(상자 크기가 고정이라 흐름에 지장 없음).
  한글은 글이 있는 대상을 덮어쓸지 묻지만 여기서는 비우고 다시 하라고 알립니다. 연결된 상자의 글자 방향은 바꾸지 못합니다.
- 키보드: 명령 뒤 Tab/Shift+Tab으로 연결할 수 있는 상자를 고르고 Enter, Esc로 취소.
- 연결 끊기: 고른 상자에서 다음 상자로 가는 연결(마지막 상자면 들어오는 연결)을 끊습니다. 글은 앞 상자에 남습니다.
- 사슬의 상자를 지우면 남은 상자끼리 이어지고, 첫 상자를 지우면 글이 다음 상자로 옮겨 갑니다(`repairChains`, 한 번의 되돌리기). 상자를 복사·잘라내면 연결 없는 상자가 됩니다. 첫 상자를 잘라내고 다른 상자가 남으면 글은 사슬에 남고 붙인 상자는 비어 있습니다.
- 묶기는 연결된 상자를 거절합니다.

#### 확인한 것과 남은 것
한글 뷰어에서 HWPX와 HWP 5.0의 연결 흐름을 확인했습니다(위의 [관찰]). 상자 셋의 차례는 자리가 아니라 연결을 따릅니다(왼쪽→가운데→오른쪽, 왼쪽→오른쪽→가운데 모두). 셋째 상자가 2쪽에 있으면 1쪽에는 앞의 두 몫만 보입니다(2쪽의 셋째 상자는 화면에서 보지 못함).
한글 프로그램이 저장한 연결 파일은 가진 것이 없습니다.

### 한계
- 동영상 파일·포스터·웹 태그 고치기, 캡션, 회전, 자르기 없음. 20 MB를 넘는 영상은 못 넣습니다(그림과 같은 한도). 한글 뷰어는 두 형식의 동영상을 모두 알아봅니다(상태 막대에 "동영상", 포스터 위에 한글이 재생 단추를 그림; 포스터를 고르지 않으면 기본 포스터인 어두운 그림).
- 브라우저가 풀 수 있는 형식(보통 mp4/H.264, webm)만 편집기에서 재생됩니다. 형식 판별은 머리 바이트만 보므로 머리만 맞고 깨진 파일은 넣어집니다.

### 시험
- `tests/test_editor_video.py`(서버, 약 70): 형식 판별, 웹 태그, 레코드 왕복, 기본 포스터, 한도·예산, 올리기·`Content-Type`·`Range`(206/416/무시), 새 동영상(로컬+포스터, 포스터 없음, 웹, 떠 있는 것, 둘 이상·같은 파일 두 번)을 두 형식으로 저장·읽기,
  거절 값 14가지(모두 400이고 파일이 그대로이며 이어서 저장됨), 바뀌지 않은 저장의 바이트 동일, 이동·크기·삭제, 두 방향 변환(+비트 16, BinData 이름), 변환된 파일 다시 고치기, 모르는 `VIDEO_DATA` 바이트 동일, 두 검증기.
- `tests/test_editor_video_e2e.py`(Chrome): 메뉴 명령과 한도 글, 나쁜 입력을 올리기 전에 거르는 것·서버 거절 표시, 넣기→그리기(포스터·재생 기호)→Enter 재생(`<video>`의 `src`가 `video/mp4`로 206 응답)→저장, 끌기·크기·더블클릭 재생, 웹 동영상(주소 표시, 가져오지 않음, 링크 속성),
  저장한 파일을 다시 열어 재생. 실제 디코딩은 검사하지 않습니다(직접 확인에서는 헤드리스 Chrome이 시험용 mp4를 풀었습니다).
- `tests/test_editor_textbox_link.py`: 연결 속성을 읽고 쓰고 끊는 것, 글 수정·크기 변경·변환에서 지키는 것, HWP로 저장할 때의 알림, 내보내기에 글이 한 번씩 차례대로, HWP 글상자 헤더 꼬리 보존.
- `tests/test_editor_textbox_link_e2e.py`(Chrome): 연결·끊기·거절, 상자를 건너는 캐럿·선택·입력, 다른 쪽의 상자, 지우기·잘라내기, 증분 조판 = 전체 조판, 무작위 연산(모든 글자가 정확히 한 줄에).
- 무작위 시험: `tests/fuzz_new.py`의 `op_new_empty_textbox`, `op_link_textboxes`, `op_unlink_textbox`.
- 무작위 시험: `tests/fuzz_new.py`에 `op_new_video`(로컬 5형식·웹·포스터 유무·inline), `op_edit_video`를 넣고 `inventory`가 동영상 수를 셉니다(변환 뒤 같아야 함). `fuzz_mutate_new.py`는 동영상 항목과 `video` 안을 망가뜨립니다.
- 시험용 영상: `tests/video_lib.py`의 `tiny_mp4()`가 H.264 baseline I_PCM 매크로블록만으로 64×48, 15프레임, 약 70 KB의 재생 가능한 mp4를 스크립트로 씁니다(ffprobe로 확인, 내려받은 것 없음). `fake(형식)`은 머리 바이트만 있는 다른 형식입니다.

## 넘치는 글상자 (`layout.js`의 `shapeLayout`)

글이 들어가지 않는 글상자는 화면·인쇄·PDF·미리 보기에서 아래로 키워 보입니다. 선택 핸들, 클릭, 어울림, 글자처럼 취급한 줄, 표 칸 높이도 키운 크기를 씁니다.
파일과 모델의 크기는 바꾸지 않습니다. 열고 보고 저장하면 바이트가 같고 되돌리기 단계나 '저장 안 됨' 표시도 생기지 않습니다.

### 한글에서의 모습 [관찰: 한글 뷰어, 이 라이브러리로 만든 HWPX(일부 HWP 5.0), 저장된 줄 배치 없음, 모든 상자의 저장 높이는 글보다 작음]
- 보이는 높이 = 위 안쪽 여백 + 내용 + 아래 안쪽 여백. 내용은 마지막 줄의 글자 아래 끝까지(줄 간격 160%·300%의 남는 부분과 마지막 문단의 문단 아래 간격은 빼고, 첫 문단의 문단 위 간격과 빈 문단은 셈).
  고정 줄 간격이 글자보다 작아도 마지막 줄은 글자 높이를 셉니다. 안의 표, 글자처럼 취급한 그림, 문단에 매인 떠 있는 그림(글 앞으로 놓기 포함)의 아래 끝도 셉니다.
- **줄어들지는 않습니다.** 글보다 큰 상자는 그대로입니다. 너비는 바뀌지 않습니다.
- 키운 상자는 **처음부터 그 크기로 저장한 상자와 똑같이** 놓입니다: 위 기준이면 위 끝이 그대로, 종이·쪽의 아래 기준이면 아래 끝이 그대로, 가운데 기준이면 가운데가 그대로입니다.
  위아래 배치와 어울림은 키운 크기를 피하고, 글자처럼 취급한 상자는 줄을 키우며(쪽이 모자라면 다음 쪽으로), 캡션은 아래로 밀리고, 표 칸은 높아집니다. 머리말·꼬리말, 세로쓰기 구역의 가로 상자도 같습니다.
- 타원·다각형·둥근 사각형, 돌린 상자(30°·90°)는 **외곽 상자를 아래로 늘인 모양**이 됩니다(30°는 비스듬한 평행사변형). 글은 언제나 수평으로 외곽 상자 안에 놓입니다. 뒤집은 상자는 사각형과 같습니다.
- 연결한 글상자: 다음 상자가 있는 상자는 키우지 않고, **마지막 상자는 키웁니다**.
- **키우지 않는 것**(넘친 글은 잘려 보이지 않음): 세로쓰기 글상자(너비도 높이도 그대로), 묶음 안의 글상자, 크기 보호(`hp:sz protect="1"`, HWP 5.0 개체 속성 비트 20)를 켠 상자, 다음 상자가 있는 연결 상자.

### 편집기의 처리
- 위의 크기 규칙을 그대로 따릅니다. 반올림 때문에 커지지 않도록 10 HWPUNIT까지는 두고 봅니다. 첫 글자 장식은 줄에 맞춰 만든 크기를 둡니다 [추정]. 종이·쪽 기준이나 문단 가운데·아래 기준으로 떠 있는 안쪽 개체는 내용 높이에 넣지 않습니다 [추정].
- 키우지 않는 상자의 넘친 글은 한글과 달리 **상자 밖에 그대로 보입니다**. 편집기에서는 글과 캐럿이 안 보이게 되지 않는 편이 낫다고 보았습니다.
- 크기 핸들: 키운 상자에서 아래/위 핸들을 끌면 끈 높이가 저장 높이가 되고(글보다 작으면 다시 키워 보임), 옆 핸들은 너비만 바꿉니다. 움직임 없이 눌렀다 놓으면 아무것도 바뀌지 않습니다.
- 저장된 줄 배치가 있는 문서는 그 줄 자리로 높이를 셉니다. 저장소 밖 시험 파일의 글상자 28개 가운데 이 규칙 때문에 새로 늘려 그리는 것은 없습니다.

### 저장: 키운 크기를 쓰지 않습니다
- [관찰: 한글 뷰어] 작은 크기 그대로인 HWPX와 HWP 5.0 파일을 뷰어가 스스로 키워 보입니다. 그래서 파일에 적지 않아도 한글에서의 모습이 같습니다.
- [관찰: 저장소 밖 시험 파일] 한글이 저장한 파일은 대개 키운 높이를 `hp:sz`(HWP 5.0 개체 공통 속성)와 `curSz`·배율 행렬에 함께 적습니다(`orgSz`와 꼭짓점은 그대로). 한 상자는 `curSz`만 키운 값이었습니다.
  즉 한글 편집기는 적지만, **꼭 적어야 하는 것은 아닙니다**.
- 적지 않는 까닭: 우리가 잰 높이는 대체 글꼴의 것이라 한글과 다를 수 있고, 한글은 상자를 줄이지 않으므로 한 번 크게 적은 값은 남습니다. 뷰어는 제 글꼴로 다시 키웁니다.
- 한계: 스스로 키우지 않고 저장된 크기만 읽는 프로그램에서는 글이 상자를 넘치거나 잘립니다. 한글 편집기(Windows)가 이런 파일을 다시 저장할 때의 모습은 확인하지 못했습니다.

### 남은 차이
- 문단 기준으로 떠 있는 어울림 상자가 쪽 끝을 넘으면 뷰어는 다음 쪽으로 옮기는데 편집기는 그 쪽에 둡니다(처음부터 큰 상자도 같아, 키우기와는 별개).
- 키워 보이던 상자를 묶으면 저장된 크기로 묶이므로 묶음 안에서는 글이 넘칩니다. 한글 편집기가 묶을 때 커진 크기를 쓰는지는 확인하지 못했습니다.

## OLE 개체 넣기와 포함된 파일 (입력 > OLE 개체…)

만든 곳: `ole_embed.py`(파일 → OLE 항목, 다시 꺼내기), `ole_picture.py`(개체 그림: WMF/EMF/DIB 쓰기와 xlsx 첫 시트 그리기), `app/oleobj.py`(업로드·새 개체·바꾸기), 두 어댑터의 `_build_object`/`_apply_ole`, `static/js/oleobj.js`.

- 명령: 입력 > OLE 개체…(`insert.ole`), 서식 > 개체와 오른쪽 단추 메뉴의 "포함된 파일 저장"(`ole.save`), "개체 파일 바꾸기…"(`ole.replace`). 파일은 `POST /api/doc/<id>/object?name=`(20 MB까지, 그림·동영상과 같은 예산), 꺼내기는 `GET /api/doc/<id>/olefile/<src>`(항상 내려받기: `application/octet-stream`, `attachment`, `nosniff`). 복사가 제한된 배포용 문서에서는 편집기가 꺼내기를 막습니다.
- 종류는 확장자가 아니라 바이트로 정합니다. xlsx/docx/pptx(매크로 형식 포함)는 `Package` 스트림 + Excel.Sheet.12 / Word.Document.12 / PowerPoint.Show.12의 CLSID·`\x01CompObj`, 옛 xls/doc/ppt는 원래 스트림·저장소 그대로(+ `\x01Ole`, 그림, `\x01CompObj`가 없을 때만 추가), 그 밖은 Package 개체(`\x01Ole10Native`, 클래스 `Package`). 확장자가 오피스인데 내용이 아니면 거절합니다(암호 문서는 파일 개체 + 경고).
- 거절: 실행 파일·스크립트·바로 가기·HTML·디스크 이미지 확장자, MZ/ELF/Mach-O/`#!`/LNK 머리, MSI. 한글에서 파일 개체를 두 번 누르면 실행될 수 있고 문서는 남에게 건네지기 때문입니다. 압축 파일 안은 들여다보지 않습니다. 매크로(vbaProject.bin, `_VBA_PROJECT_CUR`, `Macros`)는 경고만 합니다. PowerPoint 옛 형식의 매크로는 알아내지 못합니다.
- 그림: xlsx는 보이는 첫 시트의 쓰인 범위(최대 40행 16열, 640x560px): 열 너비·행 높이·병합·테두리·채우기(직접 색만)·굵게·흔한 숫자/날짜 형식, 수식은 저장된 값. 테마 색·조건부 서식·차트는 그리지 않습니다. 그 밖에는 문서 아이콘 + 파일 이름 + 종류. 기본 형식은 샘플이 쓰는 `CF_METAFILEPICT`(WMF, 글자는 cp949·한글 문자 집합·맑은 고딕; cp949에 없는 글자는 `?`)입니다. `embed(presentation=…, clsid=…)`로 EMF·DIB·그림 없음·CLSID 없음 시험 파일을 만들 수 있습니다.
- 파일 배치: HWPX는 `BinData/oleN.ole`(manifest `application/ole`, `isEmbeded="0"`) + `hp:ole objectType="EMBEDDED" drawAspect="CONTENT"`, HWP는 STORAGE `BIN_DATA` + `gso`/`SHAPE_COMPONENT_OLE`(종류 1). 두 방향 변환은 OLE 항목의 바이트를 그대로 옮깁니다.
- 꺼내기: `Package`와 파일 개체는 바이트 그대로입니다. 옛 오피스 개체는 복합 문서를 다시 쓰므로 스트림 내용은 같지만 파일 전체 바이트는 다를 수 있습니다. 한글·오피스가 만든 개체도 `Package`, `Ole10Native`(Paint는 .bmp), `CONTENTS`(PDF), `Workbook`/`WordDocument`가 있으면 꺼냅니다. `Package`에서 나온 이름은 `개체.xlsx`처럼 종류만 압니다(오피스 개체는 원래 파일 이름을 담지 않음). 실행 파일 이름은 뒤에 `.bin`을 붙입니다.
- 바꾸기·지우기: 개체의 `src`만 바뀌어 되돌리기 한 단계입니다. 저장할 때, 이번 편집에서 지웠거나 바꿔서 아무 개체도 가리키지 않게 된 데이터는 파일에서 빠집니다(그림까지). HWPX는 `BinData/oleN.ole`과 manifest 항목을 지웁니다. HWP는 다른 항목의 번호가 밀리지 않게 `BIN_DATA` 레코드와 스트림은 두고 내용을 빈 복합 문서로 바꿉니다. 빠진 데이터는 편집기가 메모리에 갖고 있어 저장한 뒤 되돌리기를 하면 다시 들어갑니다(`ole_stash`, `ole_tracked`; `carry_state`로 옮김).
  - 건드리지 않는 것: 열 때부터 아무도 가리키지 않던 데이터, 문서 이력의 버전(그때의 파일 전체를 담음), 백업 파일, 한글이 만들어 둔 미리 보기 그림(`PrvImage`). 그림·동영상에는 이 정리가 없습니다. 비밀 내용이 있던 문서는 이력도 지우고 확인하십시오.
  - 변경 추적 중에 지운 개체는 "삭제" 구간 안에 남아 있으므로 적용(또는 최종본 저장) 전에는 파일에 있습니다.
- 복사해 붙이면 개체가 하나 더 생깁니다(아래 "개체 복사·붙여넣기"). 문서 끼워 넣기와 탭 사이 붙이기는 차트가 아닌 OLE도 저장 영역 바이트째 옮깁니다. DOCX/ODT 내보내기는 개체를 담지 않습니다.
- 확인 [관찰: 한글 뷰어, .hwp와 .hwpx 같음]: 모든 파일이 경고 없이 열립니다. xlsx(WMF)는 네 줄 표, docx는 DOCX 아이콘과 이름, txt·zip은 파일 아이콘과 이름이 보입니다. `\x02OlePres000`이 없으면 X 표시한 회색 상자, EMF는 WMF와 같게, DIB는 아무것도 안 그려지고(크기만큼 빈자리), 루트 CLSID가 없어도 그림은 같습니다. 그래서 기본은 WMF입니다. 개체를 두 번 눌러 여는 것은 확인하지 않았습니다 [추정: CLSID·`\x01CompObj` 값은 Windows 등록 정보이고 `Package`를 한글·오피스가 여는지는 모름].
- 깨진 입력: CFB 읽기에 섹터 크기·DIFAT 수·디렉터리 중복 방문·스트림 총량 상한을 더했고, xlsx XML은 DOCTYPE을 거절하며 부분마다 32 MB까지만 읽습니다(선언 크기 합 400 MB 초과는 거절). 시험 `tests/test_editor_oleobj.py`, `test_editor_oleobj_e2e.py`.

## 매크로 (도구 > 매크로 정의…, 기록 중지, 매크로 실행…, 매크로 칸)

한글의 키보드 매크로처럼 사용자가 한 일을 기록해 다시 실행합니다. 모두 이 브라우저 안에서만 일하고 문서 파일 형식·저장·변환과 무관합니다(한글 뷰어 확인 불필요). 한글의 매크로 정의/실행 대화상자와 같은 모양인지는 확인하지 못했습니다 [추정].

### 파일
| 파일 | 하는 일 |
| --- | --- |
| js/macro.js | 단계 검사(`cleanStep`/`cleanMacro`), 칸 10개 저장, 기록(`startRecording`/`stopRecording`), 실행(`playMacro`/`runSlot`), 내보내기·가져오기, 대화상자(정의·실행 목록·단계 편집), 칸 단축키, 명령 `defineMacroCommands`, 상태 막대 `setupMacroUi` |
| js/commands.js | `registry.run`이 비동기 명령의 약속을 `registry.pending`에 둠(실행이 기다리는 데 씀) |
| js/app.js | Alt+L/Alt+T가 대화상자를 직접 열던 것을 `registry.run('format.char'/'format.para')`로 바꿈(기록에 보이게) |
| tests/test_editor_macro_e2e.py | Chrome 시험 13개 |

### 기록
- **편집기 입력 메서드와 `registry.run`을 건드립니다.** 기록을 시작할 때만 `editor`의 메서드(`insertInline`, `insertText`, `splitParagraph`, `backspace`, `deleteForward`, `nextCell`, `horizontal`, `vertical`, `lineEdge`, `docEdge`, `pageMove`, `selectAll`, `toggleChar`, `stepSize`, `setChar`, `setPara`)와 `registry.run`을 감싸고 끝나면 거둡니다. 기록하지 않을 때는 아무것도 감싸지 않아 타이핑 속도에 영향이 없고 아무것도 기록되지 않습니다(시험: 기록 안 할 때 편집기에 감싼 메서드가 없음). 상시로 남는 것은 칸 단축키용 keydown 처리기 하나뿐이며 Alt가 없으면 바로 돌아갑니다.
- **가장 바깥 호출만 기록합니다**(`state.depth`). 명령이 안에서 부르는 편집기 메서드, 다른 메서드가 부르는 메서드는 기록하지 않습니다. 대화상자가 열려 있는 동안의 호출도 기록하지 않습니다.
- **글**은 날것의 키 이벤트가 아니라 글로 기록합니다. 한글 조합은 `compositionEnd`가 `insertInline(완성된 글)`을 부를 때 한 번만 기록되고(조합 중 글자는 기록 안 됨), 이어 입력한 글은 한 단계로 합칩니다(`{k:'text', text:'가한글'}`). 탭과 Shift+Enter는 `{k:'char'}`, Enter는 `enter`, Backspace/Delete는 `back`/`del`(`word`: 낱말 단위), 표 안의 Tab은 `cell`(성공했을 때만).
- **이동·선택**: 방향키, Home/End, Ctrl+Home/End, PageUp/Down, 낱말 이동, 모두 선택, Shift 확장(`ext`)을 `move` 단계(`m`: h, v, line, doc, page)로 기록합니다. 마우스로 문서를 누르는 것(캐럿·선택·끌기)은 **기록하지 않습니다**. 한글의 키보드 매크로도 그렇고, 대화상자 첫 문단과 상태 막대에 그렇게 적혀 있습니다. Esc로 선택 접기는 기록하지 않습니다.
- **명령**: 메뉴·리본·오른쪽 단추 메뉴·단축키가 모두 `registry.run`을 지나므로 `{k:'cmd', id}`로 기록합니다. `run`이 없는 레거시 명령의 리본 단추는 click 처리기(캡처)가 봅니다. 사용 불가 명령은 기록하지 않습니다. 서식 줄의 글꼴·크기·색 위젯(`setChar`) 같은 직접 호출은 값과 함께 `fmt` 단계로 기록합니다. 한글 단축키 Ctrl+B 등은 `fmt/toggle`.
- **기록하지 않는 명령**: `file.*`, `security.*`, `insert.file`, `*.save`·`*.import`·`*.export`(파일을 열고 쓰는 것), `edit.undo`/`edit.redo`, `macro.*`(매크로가 매크로를 실행하지 못하게).

### 대화상자를 가진 명령
| 명령 | 기록 | 실행 |
| --- | --- | --- |
| 글자 모양(`format.char`), 문단 모양(`format.para`) | **값을 기록**: 두 대화상자에는 이미 `opts.onChanges(changes)`가 있어 "적용된 값"만 받습니다. 적용했을 때만 기록되고 취소하면 아무것도 남지 않습니다. 값은 `CHAR_KEYS`/`PARA_KEYS`의 검사를 통과한 것(글꼴, 크기, 장평, 자간, 색, 음영, 밑줄, 진하게·기울임·취소선·첨자 / 정렬, 여백, 문단 간격, 들여쓰기, 줄 간격)만이고 | 대화상자 없이 `editor.setChar`/`setPara`로 적용 |
| 위 두 대화상자에서 테두리·확장 탭 값(`borderFill`, 탭 설정 등)까지 바뀐 경우 | 값 없이 `ui: true` | 대화상자를 열고 사용자가 값을 정함 |
| 그 밖의 모든 대화상자 명령(표 속성, 쪽 설정, 찾기 …) | 명령만, 명령을 실행한 직후(80 ms) 열린 `<dialog>`가 있으면 `ui: true`. 그 대화상자에서 한 일은 기록되지 않음 | 명령을 실행하고 대화상자가 닫힐 때까지 기다린 뒤 이어서 실행 |
`<dialog>`가 아닌 창(찾기 상자)은 `ui` 표시 없이 그냥 명령으로 실행됩니다. "적용하는 깨끗한 함수"가 있어 값을 기록하는 것은 지금 글자/문단 모양 둘뿐입니다.

### 저장과 가져오기
- `localStorage`의 한 키 `opendocs-hwp.macros` = `{version: 1, slots: {"1": {name, steps}, … "10": …}}`. 읽을 때마다 `cleanMacro`로 검사하고, 깨진 JSON·다른 버전은 빈 칸으로, 칸 하나가 틀리면 그 칸만 버립니다(편집기는 영향 없음). 이름 40자, 단계 2000개, 글 2000자 이하.
- 내보내기: `{format: "opendocs-hwp-macros", version: 1, macros: [{slot, name, steps}]}` JSON 파일(`opendocs-hwp-macros.json`). 가져오기는 파일에 쓴 칸만 덮어쓰고, **하나라도 틀리면 아무것도 바꾸지 않고** 이유(몇 번째 칸, 몇 번째 단계)를 알립니다. 1MB 이하.
- **보안**: 매크로는 데이터일 뿐입니다. JavaScript를 실행하지 않고(`eval`·`Function` 없음), 단계 종류를 화이트리스트(`text char enter back del cell move selectAll fmt cmd`)로 검사해 모르는 종류·모르는 필드·`__proto__`·범위 밖 값을 거절합니다. `cmd`의 `id`는 레지스트리에 있고 위 제외 목록에 없어야 합니다. 파일을 읽거나 쓰는 것은 명령 자신이 하는 만큼뿐입니다.

### 실행
- 도구 > 매크로 실행…: 칸 목록(이름, 단계 수, 단축키), "되풀이 횟수"(1~10000), 실행·편집·지우기, 내보내기·가져오기. 칸의 명령 `macro.slot1~10`(도구 > 매크로 칸)으로도 하나씩 실행합니다.
- 재생은 사용자와 같은 길입니다: 글은 `insertInline`/`insertText`, 키는 `splitParagraph`·`backspace`·`horizontal`…, 명령은 `registry.run`(사용 불가면 멈춤). 그래서 되돌리기·변경 추적·조판이 사용자가 한 것과 같습니다.
- **되돌리기 한 번**: 실행하는 동안 쌓인 되돌리기 항목을 끝에서 첫 항목 하나만 남기고 접습니다(`editor.undoStack`의 실행 전 항목은 그대로). 되풀이 전체와, 중간에 멈춘 실행도 한 단계입니다. 실행 시작 때 `lastEdit`을 지워 앞의 입력과 합쳐지지 않게 합니다. 대화상자 단계는 열린 동안 사용자가 한 변경도 같은 한 단계로 접힙니다.
- **멈춤**(상태 막대·알림에 이유와 몇 번째 실행의 몇 번째 단계인지): 명령을 쓸 수 없음(예: 선택이 없어 복사하기 불가), 지우기·이동이 더 못 감(문서의 처음/끝; Home/End는 줄 끝에서도 오류 아님), 표 칸이 아님, 문서가 바뀜(단계 사이에 `editor.doc`이 우리가 만든 것과 다름: 사용자가 끼어 입력하거나 다른 문서가 열림), 한글 입력 시작, 읽기 전용·미리 보기, **Esc**(20 ms마다 이벤트 루프에 양보하므로 긴 되풀이도 멈춤. 대화상자가 열려 있을 때의 Esc는 대화상자를 닫음). 멈춘 곳까지의 변경은 남습니다.
- **매크로가 매크로를 실행하지 못함**: `macro.*` 명령은 기록도 재생도 안 되고(가져오기도 거절), 실행·기록 중에는 `macro.run`·칸 명령이 사용 불가입니다.

### 단축키 [추정]
칸 1~9, 10은 `Mod+Alt+1`…`Mod+Alt+9`, `Mod+Alt+0`(Mac ⌥⌘1, 그 밖 Ctrl+Alt+1). 기존 모든 명령의 키와 겹치지 않고(시험이 레지스트리 전체와 대조), `problemWith`(예약 키)에 걸리지 않으며 Ctrl+숫자(스타일)와도 다릅니다. **한글의 실제 매크로 키와 같은지는 확인하지 못했습니다** [추정]. 기본 키는 `shortcuts.js`가 처리하지 않으므로(바꾼 키만 처리) macro.js의 keydown 처리기가 맡고, 사용자가 단축키 대화상자에서 키를 바꾸면 그 처리는 `shortcuts.js`로 넘어갑니다(환경 설정 > 단축키 사용자 설정의 충돌 검사가 칸 명령에도 똑같이 적용됨). 한글 입력 중·대화상자·글 입력 상자에서는 반응하지 않습니다.

### 편집
실행 목록의 "편집": 이름 바꾸기, 단계 목록(위/아래/지우기), 글 입력 단계의 글 고치기. 저장하면 전체를 다시 검사하고 틀리면 이유를 보이고 저장하지 않습니다. 단계 값(이동 방향, 서식 값 등)을 직접 고치는 화면은 없습니다.

### 한계
- 마우스 클릭·끌기, Esc로 선택 접기, 스타일 지정(`applyStyle`), 붙여넣기 이벤트(Ctrl+V 직접 입력은 `insertText` 글로 기록되지만 클립보드의 서식은 빠짐; 메뉴의 `edit.paste`는 명령으로 기록)는 정확히 되살리지 못합니다.
- 대화상자 명령은 위 표의 둘 외에는 값이 기록되지 않고 재생할 때 사용자가 다시 정해야 합니다. 값 기록을 더하려면 그 대화상자에 `opts.onChanges`를 달고 macro.js `VALUED`에 한 줄을 넣으면 됩니다.
- 되돌리기 접기는 `editor.undoStack`의 항목 모양(`{doc, sel}`)에 기댑니다. 되돌리기 한도(`undoLimit`)에 닿으면 가장 오래된 항목이 밀려날 수 있습니다.

### 시험
`tests/test_editor_macro_e2e.py`(Chrome): 기록 안 할 때 아무것도 감싸지 않음, 입력·한글 조합(`chrome.compose`)·이동·삭제·Tab·Enter 기록과 다른 곳에서의 재생, N번 반복과 한 번의 되돌리기, 글자/문단 모양 대화상자 값 재생(대화상자 안 열림), 값 없는 대화상자는 `ui` 표시 후 사용자가 닫을 때까지 기다림, 새로 고침 뒤 유지와 깨진 저장값, 내보내기·가져오기와 틀린 JSON 20여 가지 거절(전부 아니면 아무것도 아님), 사용 불가 명령에서 멈춤, 문서 끝·문서 변경·Esc로 멈춤, 매크로가 매크로를 못 부름·칸 단축키가 겹치지 않음과 작동, 상태 막대·대화상자·단계 편집, Ctrl+B·Delete·Shift+Enter·레거시 단추 기록. `test_editor_ui_e2e.py`(모든 명령이 배치됨, 리본 넘침 없음)와 `test_editor_perf.py`가 그대로 통과합니다.

## 문서 탭과 창 나누기

한 창에서 문서 여러 개를 탭으로 열고(`js/doctabs.js`), 같은 문서를 두 창으로 나눠 봅니다(`js/split.js`). 파일 형식에는 아무 영향이 없습니다(모델 필드 없음, 변환 없음).
한글에서 같은 기능이 어떻게 동작하는지는 요청서의 설명을 따랐을 뿐 직접 확인하지 못했습니다 [추정]: 새 문서·열기가 기본으로 새 탭, 창 나누기의 가로/세로/없음.

### 구조: 에디터 하나가 문서를 바꿔 끼웁니다
- **선택**: 탭마다 Editor를 만들어 DOM을 숨겨 두는 대신, `Editor` 하나가 문서를 바꿔 끼웁니다. 편집기의 모든 모듈(`setupXxxUi({editor})`, 요소 id로 찾는 단추, `registry`의 `ctx.editor`)은
  시작할 때 `editor` 하나와 페이지의 요소 id에 묶입니다. Editor를 여러 개 두면 그 모두를 탭마다 복제하거나 "지금 편집기"를 거치게 고쳐야 해서 한 모듈만 빠져도 다른 문서의 상태를 건드립니다.
  바꿔 끼우는 쪽은 고칠 곳이 한 군데이고, 탭이 가져가는 필드의 목록이 한 곳(`TAB_FIELDS`)에 있어 빠진 것을 찾기 쉽습니다.
- **탭이 가진 것** (`captureTab()` → `restoreTab(snap)`): `doc`, `saved`(저장 기준선), `keyOfTmp`, `dirtyFields`, `trackKnown`, 되돌리기·다시 실행 스택, `lastEdit`, `sel`, `cellSel`, `goalX`, 배율(`zoom`), 스크롤 위치,
  읽기 전용·복사/인쇄 제한(`readOnly`, `noCopy`, `noPrint`), `docId`, `fileFormat/filePath/fileName`, `compareInfo`, 바탕쪽 편집(`masterEdit`, `masterReturn`), 메일 머지 자료(`mergeSource`), 변경 추적(`recording`, `trackView`),
  `activeMemo`, `multi`. 서버 쪽 `info`(이름·경로·형식·개인 정보 보안)와 쪽 위의 안내 줄(`#doc-banner`)도 탭의 것입니다.
  모듈이 자기 상태를 가지면 `registerTabHook({name, save, restore})`로 붙입니다: 찾기 창(`Finder.saveState/restoreState`: 입력한 말, 옵션, 열림, 목록), 보기 배율 방식(`viewUi.save/restore`), 창 나누기(`split`).
  `restore(undefined)`는 처음 보는 문서의 시작 상태입니다. 환경 설정·단축키·글꼴 같은 사용자 수준 설정과 문서 가장자리의 보기 옵션(문단 부호, 투명 선, 격자, 쪽 윤곽)은 탭 공통입니다.
- **섞이지 않게**: 탭을 바꿀 때마다 쪽 요소(`resetPages()`)와 조판 결과(`layout = null`)를 버리고 새 문서로 처음부터 조판합니다(증분 조판의 이전 조판으로 다른 문서 것을 쓰는 일이 없음). 조판·모델·찾기·메모·변경 추적의 캐시는
  모두 문단·목록 **객체를 열쇠로 하는 WeakMap**(`layout.js paraCache/tableCache/listCache`, `model.js lenCache/indexCache`, `docfields.js`, `findlib.js`, `memo.js`, `marks.js`, `trackmodel.js`, `eqlayout.js`)이라
  다른 문서의 문단에는 답할 수 없고, 글꼴 캐시(`fonts.js`)는 글꼴 이름과 크기만 열쇠입니다. 쓰지 않는 탭은 쪽 요소도 조판 결과도 들고 있지 않아 메모리는 모델과 되돌리기 스택뿐입니다.
  바꿀 때 메일 머지 미리 보기는 끝나고(`endMergePreview({restore: true})`), 저장·내보내기가 돌고 있으면 끝나길 기다립니다(`idle()`). 바꾸기·열기·닫기는 한 줄로 차례대로 실행되어(`queue`) 로딩 중에 누른 탭도 잃지 않습니다.
- 새 탭은 환경 설정의 기본 배율(`view.zoom`)로 시작하고(예전에는 앞 문서의 배율이 남았음), 되돌리기 스택·찾기·바탕쪽 편집은 비어 있습니다.

### 서버와 새로 고침
- `Session.docs`가 열린 문서를 쥐고 있습니다. 새 요청 `POST /api/doc/<id>/close`는 탭을 닫을 때 문서를 세션에서 뺍니다(`Session.close`). 복구본(자동 저장)은 그대로 둡니다. `GET /api/docs`는 그대로입니다.
- 주소의 `#doc=<id>`는 보이는 탭의 문서입니다(탭을 바꿀 때마다 갱신, `hashchange`로 주소를 직접 바꿔도 따라감). 이 창의 탭 목록은 `sessionStorage`(`opendocs-tabs`: 서버 토큰, id 목록, 보이는 탭)에 두고,
  새로 고치면 `GET /api/docs`와 맞춰 **세션에 아직 있는 것만** 탭으로 되살립니다(기억이 없고 `#doc=`도 없는 새 창이면 세션의 모든 문서). 보이는 탭만 `GET /api/doc/<id>`로 읽고 나머지는 처음 보일 때 읽습니다. 새로 고치면 화면에서 고치던 저장 안 한 내용은 사라지고(서버에는 저장된 상태만 있음),
  자동 저장 복구본이 있으면 그 탭이 처음 보일 때 복구 여부를 묻습니다. 다른 창(다른 sessionStorage)에는 이 탭들이 나오지 않습니다.
- 열린 파일을 다시 열면(`Session.open`이 경로로 같은 문서를 돌려줌) 새 탭을 만들지 않고 그 탭으로 갑니다.

### 열기, 새 문서, 닫기
- 새 문서·열기·문서마당·라벨·메일 머지·문서 비교·이력에서 연 문서·스타일 내보내기의 새 문서는 모두 `show(payload)` → 새 탭. **환경 설정 > 파일 > "새 문서·열기를 새 탭으로"**(`file.newTab`, 기본 켬)를 끄면 보이는 탭을 바꿔 끼웁니다:
  저장하지 않은 내용이 있으면 예전처럼 "버릴까요?"를 묻고, 바뀐 문서는 서버에서도 닫습니다. 새 탭 모드에서는 어떤 것도 버리지 않으므로 묻지 않습니다.
- 닫기(탭의 ×, 가운데 단추, `파일 > 문서 닫기`, Alt+W): 저장하지 않은 변경이 있으면 **저장 / 저장 안 함 / 취소**를 묻습니다(`#tabclose-dialog`, `#tabclose-save`, `#tabclose-discard`, `#tabclose-cancel`).
  뒤에 있는 탭이면 먼저 그 탭으로 갑니다. 저장하면 닫고, 파일이 없는 문서는 다른 이름으로 저장 대화상자를 거치며 취소하면 탭이 남습니다. "저장 안 함"은 자동 저장 복구본도 지웁니다. 마지막 탭을 닫으면 빈 문서가 하나 열립니다.
- 창을 닫을 때(`beforeunload`)는 **어느 탭이든** 고친 곳이 있을 때만 경고합니다(`tabsUi.anyDirty()`; 늘 등록해 두면 뒤로/앞으로 캐시에서 빠지는 문제는 그대로 피함).
- 탭 줄: 이름, 고친 표시(●), × 단추, 말풍선은 경로(없으면 "저장하지 않은 새 문서"). `창 > 문서 목록…`(`#doclist-dialog`)은 열린 문서를 이름·경로·고친 표시와 함께 늘어놓고 누르면 그 탭으로 갑니다.

### 단축키
| 동작 | 키 |
|---|---|
| 다음/이전 문서 | Ctrl+Tab / Ctrl+Shift+Tab, **Alt+PageDown / Alt+PageUp** |
| 문서 닫기 | **Alt+W** (Ctrl/⌘+W도 페이지에 전달될 때만) |
| 문서 목록 | 창 > 문서 목록… (키 없음) |

브라우저(Chrome)는 Ctrl+Tab과 Ctrl/⌘+W를 보통 창에서는 페이지에 주지 않고 자기 탭에 씁니다. 그래서 같은 일을 하는 키를 따로 두었습니다(Alt+PageDown/PageUp, Alt+W). 앱 모드나 DevTools 시험 입력처럼 페이지가 받는 곳에서는 앞의 키도 됩니다.
키 처리는 캡처 단계의 `window` 리스너 하나(`doctabs.js`)이고, 대화상자가 열려 있거나 IME 조합 중이면 아무것도 하지 않습니다.

### 자동 저장과 복구
- 20초마다(`환경 설정`의 간격) 고친 **모든 탭**의 상태를 `POST /api/doc/<id>/autosave`로 보냅니다(탭마다 `last`에 보낸 문서를 적어 두어 바뀐 것만 다시 보냄). 서버의 키는 문서마다(파일 경로, 새 문서는 세션과 id)라 원래부터 문서별입니다.
  복구 질문은 문서를 처음 읽어 들일 때 합니다(열기, 새로 고친 뒤 그 탭이 처음 보일 때). 탭을 오가며 보이는 것은 메모리의 상태라 묻지 않습니다. 저장하면 서버가 그 문서의 복구본을 지우는 것도 그대로입니다.

### 창 나누기 (보기 > 창 나누기: 가로 나누기 / 세로 나누기 / 나누기 없음)
- 가로 나누기는 위아래 두 창, 세로 나누기는 좌우 두 창입니다 [추정: 한글 용어의 방향]. 나뉜 창(`#pane2`)에는 자기 배율 상자와 닫기 단추가 있습니다. 나눈 상태·배율·스크롤·어느 창에 포커스가 있는지는 탭마다 따로 기억합니다(`split` 탭 훅).
- **한 문서, 한 조판, 두 보기**: 두 번째 창은 두 번째 Editor가 아니라 `editor.layout`을 그대로 쓰는 보기입니다. 자기 쪽 요소(`#workspace2` 안)를 가지고, 자기 `IntersectionObserver`로 **자기 창에서 보이는 쪽만** `renderPage`로 그립니다
  (같은 건너뛰기 규칙: `pageKey`와 `signature`가 같으면 다시 그리지 않음, 40쪽을 넘기면 먼 쪽을 비움). 그래서 조판은 편집마다 한 번이고, 그리기만 보이는 쪽 수만큼 늘어납니다. 창 나누기가 꺼져 있으면 아무 일도 하지 않습니다(`paintSelection` 감싸개의 `split?.refresh()`).
- **편집은 하나**: 어느 창에서 입력해도 같은 `editor.doc`, 같은 되돌리기 스택, 같은 선택입니다. `Editor.paintSelection`(모든 편집과 캐럿 이동의 끝)이 두 번째 창도 갱신하므로 한쪽에서 고치면 다른 쪽이 바로 따라옵니다.
- **캐럿은 포커스가 있는 창에**: 창을 누르면 그 창이 활성(`split.active`)이 되어 IME용 숨은 `textarea`(`editor.input`)가 그 창의 쪽 상자 안으로 옮겨 가고, 캐럿(깜박임)과 `.focused` 표시도 그 창에만 나옵니다.
  활성 창만 캐럿으로 스크롤합니다(`scrollToCaret`, `pageMove`). 다른 창은 제자리에 있습니다. 배율 상자·확대/축소 단추·상태 막대 슬라이더는 활성 창에 적용되고(`editor.setZoom` → `split.setZoomMode`), 창 크기가 바뀌었을 때 맞춤 배율은 각 창이 따로 다시 맞춥니다.
  두 번째 창의 마우스는 첫째 창과 같은 동작을 하는 것만 구현했습니다: 누르기, 두/세 번 누르기(낱말·문단 선택), Shift+누르기, 끌기(`Editor.hit(x, y, els, scale)`가 창의 쪽 요소와 배율을 받음).
- **한계** [두 번째 창에서 안 되는 것]: 그림·도형 선택 틀과 끌기, 표 크기 끌기 안내선, 오른쪽 단추 메뉴, 메모 창, 격자, 쪽 윤곽 끄기(두 번째 창은 늘 쪽 전체), 조합 중 밑줄. 이 도구들은 첫째 창의 요소에 묶여 있어서(`editor.pagesEl`에 이벤트를 달거나 `pageEls`에 틀을 그림) 두 번째 창으로 옮기지 않았습니다.
  그 일은 첫째 창을 누른 뒤 하면 됩니다. 글자 입력, 한글 조합, 이동, 선택, 서식·찾기·되돌리기 명령은 두 창 모두에서 됩니다.

### 한계
- 새로 고치면 화면의 저장 안 한 편집은 서버에 없어(자동 저장 복구본만 있음) 다시 불러올 때 복구 질문으로 되살립니다. 탭 목록은 같은 브라우저 탭(sessionStorage)에서만 되살아납니다.
- 쓰지 않는 탭의 쪽 요소와 조판 결과를 버리므로 탭을 바꿀 때 큰 문서는 한 번 다시 조판합니다(문단 캐시는 살아 있어 1000쪽에서도 눈에 띄는 지연은 아님: 아래 시험 참고).
- 창 메뉴에 열린 문서를 항목으로 나열하지 않고 대화상자로 보여 줍니다(메뉴 막대가 정적 목록이라서).
- 탭 순서를 끌어서 바꾸거나 탭을 다른 창으로 떼어 내는 기능은 없습니다.

### 시험
`tests/test_editor_tabs_e2e.py`(Chrome): 세 문서를 탭으로 열어 각각 고치고 한 탭의 되돌리기·다시 실행이 다른 탭을 건드리지 않음, 배율·스크롤·캐럿 탭별 유지, 저장하면 그 탭의 ●만 꺼짐과 창 닫기 경고, 닫기 질문(취소·저장 안 함·저장, 뒤 탭, 서버에서 빠짐),
단축키와 문서 목록, 새로 고침 뒤 탭 복원, 탭별 자동 저장과 복구, 탭별 찾기, 환경 설정으로 바꿔 끼우기, 창 나누기(두 스크롤·배율, 한쪽 입력이 다른 쪽에 보임, 두 번째 창을 눌러 캐럿·입력·되돌리기, 탭마다 나눈 상태).
기존 시험은 `MENU_LABELS`에 "창"이 늘고 마지막 메뉴 번호가 9→10이 된 것(`tests/test_editor_ui_e2e.py`)만 고쳤습니다.


## 새 기능의 무작위 시험 (퍼저 3차)

10~12차에 들어온 기능(표 결과·개인정보 보호·문서 이력·문서마당·글자 워터마크·환경 설정·라벨·검사·내보내기·가져오기·수식 조판·동영상·차트 제자리 고침·글상자 연결)을 무작위로 흔든 기록입니다. 시험은 `tests/fuzz_wave3.py`(편집 연산)와 `tests/test_fuzz_wave3.py`(서버·가져오기·차트)이고, 고친 버그마다 `tests/test_fuzz_regressions.py`에 최소 시험 하나씩 있습니다.

### 무엇을 시험하나

- 모델 편집(합성 문서와 표본 문서 모두): 표 결과 흉내(많은 `borderFills`, 새 글자 모양, 병합이 있는 표에서 병합 아닌 칸끼리 문단 바꾸기), 글자 워터마크(`app/textwm.apply`), 수식 중괄호 뒤섞기(제어 문자는 서버가 400으로 거르므로 뺌), 글상자 연결 속성. 저장하면 다시 열려 검증을 통과하고, 바꾸지 않은 저장은 바이트가 같고, HWP↔HWPX 변환이 계속 되어야 합니다.
- 서버: 개인정보 보호(`privacy` 저장 플래그, `%cpr` 필드가 바이트 그대로 남는지), 이력(추가·목록·보기·열기·비교·삭제·비우기 무작위 순서, 잘못된 id, 아주 긴 설명, 읽는 중 삭제), 문서마당(내장 id, 사용자 저장·목록·삭제, `..`가 든 이름, 16자리 16진수가 아닌 id), 새 문서 글꼴·크기와 환경 설정의 이상한 값, 라벨(0·음수·거대 크기, 행×열 폭발, 이상한 CSV), `/check`는 아무것도 쓰지 않음, `/export`(txt·html·md·docx·odt)의 이상한 옵션과 경로(`..`, 폴더, 열려 있는 파일, 없는 폴더).
- 가져오기: 적대적 HTML(깊은 중첩, 큰 속성, 잘못된 엔티티, `img src` 속임수), Markdown(강조 병리, 긴 줄), 무작위 zip·XML 폭탄·DOCTYPE·틀린 mimetype·잘린 부분이 든 DOCX/ODT, 모든 인코딩의 무작위 바이트 TXT. 결과는 400이거나 저장·검증되는 문서여야 합니다.
- 동영상 올리기(무작위 바이트)와 `Range` 머리글(잘못된 값), 차트 제자리 고침(무작위 설정과 모르는 XML을 가진 차트).
- 불변식: 응답은 200 또는 400이고 500은 없음. 400 뒤에는 아무것도 쓰이지 않고 세션이 그대로임.

### 찾아 고친 버그

1. 수식 스크립트의 CR이 사라짐. XML 파서는 줄 끝의 CR을 LF로 바꿉니다 [스펙: XML 1.0 줄 끝 정규화]. HWPX 저장과 HWP→HWPX 변환(`xmlwriter.escape_text`, `xmltree._escape_text`)이 CR을 그대로 썼습니다. 이제 `&#13;`로 씁니다.
2. 너무 긴 파일 이름으로 저장·내보내기하면 500. 파일 시스템의 `OSError`를 서버 디스패치에서 400으로 바꿉니다.
3. 차트 조각에 주석이나 처리 명령이 있으면 제자리 고침이 `AttributeError`로 멈춤(`chart._local`이 문자열이 아닌 태그를 받음). 이제 빈 이름으로 봅니다.
4. 범례가 없는 차트에 `legendOverlay`·`legendSize`가 남아 다시 읽으면 달라짐. `check_chart`가 범례가 없으면 둘을 지웁니다.
5. Markdown 강조 처리가 제곱 시간(`*`×20000 + 글 + `*`×20000에 33초). CommonMark 구분자 스택에 바닥 표지와 한 쌍당 반복 한도를 두어 0.6초가 됐습니다 [관찰].
6. `merged_items`가 글자 이어붙이기를 둘씩 해서 제곱 시간. 한 글자 런 10만 개에 1.3초라, 큰 런이 든 적대적 DOCX를 HWP로 저장해 다시 읽는 일이 사실상 멈췄습니다. 이제 선형입니다.

7. HWPX 검사기가 `isEmbeded="0"`인 매니페스트 항목(묶음 밖 파일을 가리키는 연결 동영상, `SimpleVideo.hwpx`)을 "패키지에 없음" 오류로 셌습니다. 연결 파일은 건너뜁니다 [관찰: 표본 한 개].

알려진 한계(고치지 않음): 문단이 수만 개인 문서는 열 때 제곱 시간입니다(`_para_pr_for`, 문단 2만 개에 약 19초) [관찰].

### 흔들리던 e2e 시험의 원인

- `test_editor_merge_e2e::test_choose_data_with_the_file_dialog_and_preview`: `browse()`의 경쟁. 처음 목록의 답이 사용자가 입력한 폴더의 답보다 늦게 와서 목록과 경로를 덮고 `.selected`를 지웠고 확인이 아무 일도 안 했습니다. 요청 번호(`browseSeq`)로 늦은 답을 버리고 `data-busy`를 달아 시험이 그것을 기다리게 했습니다. 옛 느린 목록이 새 목록을 덮지 않는 시험을 더했습니다 [관찰: 느린 응답을 일부러 넣으면 재현].
- `test_editor_marks_e2e::test_ctrl_s_behind_an_open_dialog...`: Esc가 `<dialog>`를 닫지만 `close` 이벤트는 Chrome이 나중에(애니메이션 프레임과 함께) 쏘므로, 그 사이 `open=false`인데 요소는 DOM에 남아 있었습니다. `retireWithClose`가 `cancel`에서도 정리하게 했습니다. 남은 실패는 CDP "30초 동안 답 없음"(부하 평균 80~200)이며 CPU 기근으로 보지만 [추정], 증명하지 못했습니다. `Chrome.call`은 이제 멈춤을 `CDPError`로 알리고 `watch_hangs()`를 켠 시험은 스택을 덧붙입니다.
- `test_editor_equations_e2e::test_insert_with_ctrl_n_m_edit_undo_and_save`: 쪽은 늦게 그려지는데 시험이 그려진 SVG 글자를 곧바로 단언했습니다. `chrome.wait`로 바꿨습니다.
- `test_editor_docfields_e2e::test_index_marks_and_generated_index[hwpx]`: 약 50회 반복에서 한 번도 실패하지 않아 원인을 못 찾았습니다. marks와 같은 닫는 대화상자 `close` 이벤트 문제일 것으로 보지만 [추정], 확인하지 못했습니다.

### 실행 스위치

`OPENDOCS_FUZZ_ITERATIONS`(시드 수), `OPENDOCS_FUZZ_SEED`, `OPENDOCS_FUZZ_ROUNDS`, 그리고 큰 크기(수십만 글자·수십만 런)를 켜는 `OPENDOCS_FUZZ_LONG=1`. 기본 실행은 크기를 줄여 추가 시간을 3분 안팎으로 둡니다.

## 한글 뷰어로 확인한 HWP 5.0 인코딩 (바탕쪽 비트, 글상자 비트 24, 그림 대비/밝기, 변경 추적 비트)

한글 뷰어(macOS)에서 변형 파일을 열어 확인한 결과입니다. 아래는 모두 [관찰]이고(스펙 아님), 증거는 변형 파일을 만든 스크립트와 캡처 쪽에 있습니다.

- **바탕쪽**: `secd` CTRL_HEADER 속성의 비트 29 = 양쪽(BOTH), 비트 30 = 짝수(EVEN), 비트 31 = 홀수(ODD)가 "어떤 바탕쪽이 있는가"를 말합니다.
  비트 없이 바탕쪽 LIST_HEADER를 쓰면 한글이 "파일이 손상"이라고 합니다. 목록(LIST_HEADER + 문단)은 **양쪽, 짝수, 홀수** 순서로, 비트가 선 종류만 쓰입니다.
  뷰어 시험(첫 쪽은 홀수 쪽): 양쪽만 = 그 글, 홀수만 = 그 글, 짝수만 = 첫 쪽에 아무것도 없음, 짝수+홀수 [D, E] = E, 셋 다 [F, G, H] = H, 양쪽+홀수 [I, J] = J.
  홀수 바탕쪽은 홀수 쪽에서 양쪽을 대신합니다. 샘플 `basic_바탕쪽.hwp`는 비트 29만, `basic_etc.hwp`는 비트 29와 31에 목록 2개입니다.
  - 읽기: `app/masterpage.py` `hwp5_types`와 `hwp5/to_hwpx_body.py`가 비트로 종류를 정합니다. 비트가 없거나 개수가 안 맞는 파일은 위치(양쪽, 짝수, 홀수)로 읽습니다.
  - 쓰기: `masterpage.hwp5_apply`와 `hwp5/writer.py`(`section_def`, `master_pages`)가 비트를 세우고 있는 종류만 위 순서로 씁니다. 빈 자리 목록(자리 채움)은 더 이상 쓰지 않습니다.
    바뀌지 않은 파일은 그대로(스트림 동일)입니다. 이전의 "양쪽, 홀수, 짝수 위치" 가정 [추정]은 틀렸습니다.
- **글이 있는 도형**: SHAPE_COMPONENT 속성의 비트 24(0x1000000)가 도형에 글 목록(LIST_HEADER + 문단)이 있다는 표시이고, 없으면 한글이 파일이 손상되었다고 합니다.
  `hwp5/writer.py`는 이미 세웠지만 편집기의 `_build_shape`(`app/hwp5_model.py`)가 `text=`를 안 넘겼습니다(글상자, 글상자 워터마크, 그리기마당, 캡션/중첩/회전 글상자). 이제 넘깁니다.
  `app/objects.py`의 글상자 LIST_HEADER는 30바이트에서 샘플과 같은 33바이트(마지막 0이 13바이트)로 맞췄습니다(샘플 4개 모두 33).
- **그림 정보**: 한글은 **대비를 먼저, 밝기를 그다음**으로 읽습니다(스펙 표 32의 순서와 반대). 그림 글머리표는 이미 이 순서였습니다.
  그림 레코드의 오프셋 68(대비), 69(밝기), 채우기 그림, HWP → HWPX 변환까지 모두 바꿨습니다. 같은 파일을 이전 버전으로 열면 두 값이 서로 바뀌어 보입니다.
- **변경 추적**: FileHeader 속성 비트 14(0x4000, 변경 추적 문서)가 서 있으면 뷰어가 모든 파일을 거부합니다(DocInfo의 1032바이트 TRACKCHANGE 레코드를 한글 파일에서 복사해 넣어도 마찬가지).
  비트를 끄면 우리가 쓴 작성자/변경 레코드와 본문 표시(삽입/삭제 시작·끝)가 모두 열립니다(`T_a`, `C_a`, `C_b`). 그래서 쓰기는 비트 14를 **세우지 않고**,
  편집기는 바꾼 파일을 저장할 때 이미 서 있는 비트를 끕니다. 레코드와 표시는 그대로 둡니다. 비트 14가 있는 한글 저장 샘플은 없어서 한글이 이 비트로 무엇을 하는지는 [추정]도 못 합니다.
  `T_a`가 "변경 추적 ⟨빈칸⟩ 인간은"만 보여 주는 것은 원문(`reader_writer_ChangeTrack.hwpx`)이 `변경 추적`, 탭, `인간은`이기 때문이고 우리 표시가 글을 숨기는 것이 아닙니다(삭제 표시 안의 "추적"도 보임).
- 시험: `tests/test_hwp5_viewer_fixes.py`(샘플 비트, 글상자 비트 24와 33바이트, 대비/밝기, 변경 추적 비트), `tests/test_editor_master.py`(비트와 순서), `test_editor_picfx.py`, `test_editor_track.py`(비트 14가 꺼져 있음).

## HWP 5.0 단 정의·연결선·글맵시·그림자·양식·메모 바로잡기 (14차)

뷰어(한글)로 열어 보니 HWP 5.0 쪽의 아래 항목이 틀렸습니다. HWPX 쪽은 그대로입니다. 레코드 배치는 공개 스펙과 한글이 저장한 표본으로는 정해지지 않아,
hwplib(Apache-2.0)의 읽기·쓰기 코드를 배치만 보려고 읽었습니다(코드는 가져오지 않음) [관찰: hwplib]. 시험은 `tests/test_hwp5_draw14.py`와 고친 기존 시험.

### 단 정의 (`cold` CTRL_HEADER)
- [스펙 표 138]은 "속성 u16, 단 사이 간격 u16, 너비 WORD×개수, 속성2 u16, 선 종류, 선 굵기, 선 색"이라 쓰지만 [관찰: hwplib]은 다릅니다. 너비가 같을 때(또는 단이 2개 미만):
  `속성 u16, 간격 u16, 속성2 u16`; 너비가 다를 때: `속성 u16, 속성2 u16, (너비 u16, 간격 u16) × 개수`(간격 단어가 따로 없음). 둘 다 `선 종류 u8, 굵기 u8, 색 u32`로 끝납니다.
- 이전 쓰기는 `속성, 간격, (너비, 간격)×n, 속성2, 선`이라 속성2·선이 어긋나 구분선이 사라지고 너비가 틀렸습니다. 읽기는 크기로 어림해 읽어 같은 파일을 서로 되읽었기에 시험이 못 잡았습니다.
- `hwp5/records.py`의 `parse_column_def`/`build_column_def`가 읽기·쓰기 한 곳입니다(`hwp5/writer.py`, `to_hwpx_body.py`, `app/hwp5_model.py`, `app/columns.py`가 씀).
  단이 1개이면 같은 너비로 봅니다. 한글이 쓴 표본 43개의 `cold`는 모두 16바이트(같은 너비)입니다 [관찰]; 다른 너비 표본은 없어 그 배치는 hwplib 읽기 코드를 따랐습니다 [추정: 한글이 실제로 그렇게 쓰는지는 뷰어 확인 대기].
- 한계: 한글이 너비를 상대값(합 32768)으로 저장하는지는 `app/columns.py`의 기존 [추정]을 그대로 둡니다. 변환(HWPX↔HWP)은 `MultiColumn` 표본으로 확인(너비·간격이 되돌아옴).

### 연결선 (`$col`)
- `SHAPE_COMPONENT_LINE` 레코드 배치 [관찰: hwplib]: 시작 x, y, 끝 x, y(i32×4), 종류 u32(0 직선, 1 직선 한쪽 화살표, 2 직선 양쪽, 3~5 꺾인선, 6~8 곡선), 시작 개체 id·연결점 u32 둘, 끝 개체 id·연결점 u32 둘,
  제어점 수 u32, 제어점 `(x u32, y u32, 종류 u16)`, 마지막에 0 바이트 4개. 이전 추정은 점과 개체 id를 섞어 놓아서 한글이 연결선을 그리지 않았습니다.
- `hwp5/shape_ext.py`의 `connect_record`/`parse_connect`. 개체 id는 HWPX 개체 id를 그대로 씁니다 [추정: 한글이 쓰는 개체 인스턴스 id와 같아야 연결되는지는 모름].
  뷰어에서 여전히 안 그려지면 `bisect/K_a_connectors_no_subject.hwp`(연결 대상 id 0)로 id가 원인인지 가립니다.

### 글맵시 (`$tat`, `SHAPE_COMPONENT_TEXTART`)
- 배치 [관찰: hwplib]: 네 모서리 점(x, y i32×4쌍), 글 WSTR, 글꼴 이름 WSTR, 글꼴 스타일 WSTR, i32 다섯(글꼴 종류 0 알 수 없음/1 TTF/2 HFT, **모양 0~54**, 줄 간격, 글자 간격, 정렬 0 왼/1 오른/2 가운데/3 양쪽/4 배분),
  그림자 종류 i32, 그림자 오프셋 x·y i32, 그림자 색 u32, 윤곽선 점 수 i32와 점 `(x, y)`. 이전 추정은 글이 맨 앞이고 정렬 번호·그림자 필드 순서가 달라 `draw3_textart.hwp`는 뷰어가 뜨지 못했고
  `textwm_textart_center`는 기울어졌습니다.
- 모양 이름은 OWPML(`hp:textartPr@textShape`)과 같은 55개: `PARALLELOGRAM`(0) … `ARCH_UP`(48), `ARCH_DOWN`(49) … `DOUBLE_LINE_CIRCLE`(54), `RECTANGLE`(42), `WAVE1`(16) [관찰: hwpxlib].
  편집기가 쓰던 `PLAIN`/`WAVE`/`SLANT_UP`/`SLANT_DOWN`은 한글에 없는 이름이라 HWP에는 `RECTANGLE`/`WAVE1`/`PARALLELOGRAM`/`INVERTED_PARALLELOGRAM`으로 쓰고 읽을 때는 그 이름으로 돌아옵니다(`TEXTART_ALIAS`).
  글꼴 종류 이름은 `HFT`(이전 철자 `HTF`도 받음). 정렬 이름 순서는 한글 순서(왼, 오른, 가운데, 양쪽, 배분)로 바로잡았습니다.
- [추정] 글 모양이 `RECTANGLE`이 아닌 것(물결, 아치 등)이 뷰어에서 어떻게 보일지, 한글이 점 4개를 모양과 별개로 쓰는지는 확인 전입니다. 윤곽선 점은 비워 둡니다.

### 그림자 투명도
- `SHAPE_COMPONENT`의 그림자 뒤 6바이트는 개체 인스턴스 id u32, 건너뛰는 1바이트, **투명도 u8**입니다 [관찰: hwplib]. 이전에는 첫 바이트를 투명도로 써서 id를 깨뜨렸습니다. 이제 여섯째 바이트(`shadow_bytes`/`parse_shadow`).

### 둥근 사각형 그러데이션
- 그러데이션 채우기는 이미 `종류 1바이트 + 값 5개 INT32` [관찰: basic_etc.hwp, hwplib `ForFillInfo`]로 쓰고 있어 현재 코드가 낸 `demo_shapes.hwp`는 그 배치입니다
  (뷰어에서 본 파일은 그 고침 전에 만든 INT16 6개 판이었습니다 [추정: 파일 시각으로 보면 그렇다]). 확인용 `bisect/R_a·R_b·R_c`(그러데이션+둥근 모서리, 모서리 0, 단색)를 만들어 두었습니다.

### 양식 개체
- 스크롤 막대(`+scb`, `ScrollBarSet`)가 든 파일은 한글이 열지 못했습니다. hwplib에는 스크롤 막대(와 목록 상자)의 종류 id가 아예 없어(푸시·선택·콤보·라디오·입력 5가지만) 공개된 배치가 없습니다 [관찰].
  HWP 5.0 쪽은 스크롤 막대를 쓰지 않습니다: 편집기는 400 `스크롤 막대는 …`, HWPX→HWP 변환은 `HwpError`(`SCROLLBAR_REFUSED`)로 거부합니다. HWPX와 이미 있는 한글 파일의 스크롤 막대는 그대로입니다.
- 목록 상자(`+lsb`, 추정 id)는 열리지만 테두리 일부만 그려졌습니다 [관찰: `F_i_listbox`]. 거부하지는 않았고 [추정] 표시가 불완전합니다.
- 콤보 상자는 이름(`ComboBox20`)이 붉은 기울임으로 보였습니다. 입력 상자의 `Text` 항목이 통하므로 [관찰: `F_g_edit`] 콤보에도 선택 항목의 표시 글을 `Text`로 `SelectedValue` 다음에 씁니다 [추정]. 확인용 `bisect/G_a~G_d`.

### 메모
- 메모가 든 모든 변형(`M_c`, `M_f`, `M_g`, `M_h`)을 한글이 열지 못했습니다. 공개된 것: DocInfo `MEMO_SHAPE`(22바이트: 너비 u32, 선 종류 u8, 굵기 u8, 선·채움·활성 색 u32×3, 알 수 없는 u32) [관찰: hwplib],
  마지막 구역 끝의 `MEMO_LIST`(4바이트, 메모 번호)와 이어지는 16바이트 `LIST_HEADER`(문단 수 i32, 속성 u32, 글 폭·높이 u32)와 문단들 [관찰: hwplib 쓰기 코드], `%%me` 필드. 필드와 메모 내용을 잇는 방법은 공개되어 있지 않습니다.
- 우리 이전 배치(필드 아래에 `LIST_HEADER`+문단)는 한글이 받지 않습니다. 그래서 **새 메모를 HWP 5.0에 쓰지 않습니다**: 편집기 400 `메모는 HWP 5.0 파일에 넣을 수 없습니다…`, HWPX→HWP 변환은 `HwpError`.
  HWPX의 메모는 그대로입니다. 이미 파일에 있는 메모(이전 버전이 쓴 것이든 한글이 쓴 것이든)는 읽고, 작성자·날짜 외에는 바이트 그대로 보존합니다.
- 시험은 `conftest.py`가 `app.memo.WRITE_HWP5`를 켜서(이전 배치를 만들어) 메모 읽기·고치기 시험을 유지하고, 거부 시험(`test_editor_memo.py`)만 끕니다.
- 확인용 `bisect/N_a~N_h`: 필드만(자식 없음), 필드+구역 끝 `MEMO_LIST`/`LIST_HEADER`/문단(번호 1부터·0부터, 필드 id를 번호와 같게/다르게, 문단 한 단계 깊게), `MEMO_SHAPE` 없음, 빈 명령 문자열.
  어느 것이 열리면 그 배치로 쓰기·읽기를 구현할 수 있습니다.

### 시험·한계
- 새 시험: 단 정의 배치(같은/다른 너비, 되읽기, 변환 왕복), 연결선·글맵시·그림자·그러데이션 바이트 배치, 콤보 `Text`, 스크롤 막대·메모 거부(편집기 400, 변환 오류, 어댑터 그대로).
  고친 시험: 글맵시 모양 이름 되돌아옴, 양식·메모 시험의 HWP 쪽.
- 한계: 위 [추정] 항목은 뷰어 확인 전입니다. 스크롤 막대·메모는 한글이 읽는 저장 모양을 알아야 쓸 수 있습니다. 편집기가 아닌 성능 도구(`tests/perf_*.py`)가 HWP에 새 메모를 만들면 이제 거부됩니다.

### 14차 뷰어 확인 뒤 보탬
- [관찰: 뷰어] 단(같은·다른 너비), 연결선, 둥근 사각형 그러데이션, 글맵시 6종, 그림자, `forms_no_scrollbar`가 한글에서 의도대로 열리고 보였습니다. 연결선의 곡선 끝점은 HWPX 쪽과 조금 다릅니다(사소).
- [관찰: 뷰어] 콤보 상자 `Text`(`G_a~G_d`)는 읽힙니다. `Text`만 있고 항목이 없어도 보입니다(`G_d`).
- [관찰: 뷰어] 글맵시를 **HWPX**에 `PLAIN`/`WAVE` 같은 한글에 없는 이름으로 쓰면 기울어져 그려졌습니다(HWP로 갔다 온 파일은 곧게 그려짐). `shapes3`가 HWPX에도 OWPML 이름(`RECTANGLE`, `WAVE1`, `PARALLELOGRAM`, `INVERTED_PARALLELOGRAM`)으로 씁니다.
  글자 워터마크의 글맵시도 같은 길입니다. `textwm_textart_*.hwp`가 열리지 않던 것은 [추정] hwp5fix의 SHAPE_COMPONENT 24번 비트(글이 든 도형) 문제로 보고 이 가지에서는 건드리지 않았습니다.
- [관찰: 뷰어] 메모: `N_*` 변형은 모두 열리고 메모 상자 세 개가 보이지만 상자에는 시간("14:36")만 있고 글과 작성자가 없습니다. `N_a`(구역 끝 메모 목록 없음)와 같으므로 필드만으로 상자가 생기고,
  구역 끝의 `MEMO_LIST`+`LIST_HEADER`+문단은 아직 찾아지지 않습니다 [추정: 위치·수준·목록 머리 값이 다름]. 시간이 모두 같은 것은 필드 명령 문자열의 작성자·날짜도 읽히지 않는다는 뜻입니다.
  다음 확인용 `bisect/P_a~P_f`: 목록 머리 없음, 글 영역 크기, 속성 0x20, 문단 한 단계 깊게, 전부 수준 0, 필드 속성 0. 여전히 새 메모는 HWP 5.0에 쓰지 않습니다(`WRITE_HWP5` 꺼짐).
- [관찰: 뷰어] `P_a~P_f`도 모두 상자 셋(시간만, 비어 있음)이라 목록 머리 값은 원인이 아닙니다. 다음 확인용 `bisect2/Q_a~Q_f`: 자식 목록을 둔 채 구역 끝 목록 추가, 번호 0부터, 목록 위치(마지막 문단 앞·구역 맨 앞), 번호 1000대, 문단 수준 0. 여전히 새 메모는 HWP 5.0에 쓰지 않습니다.
- [관찰: 뷰어] `bisect2/Q_*`: 자식 목록을 둔 채 구역 끝 목록을 더한 것(`Q_a`), 메모 기록을 마지막 문단 앞(`Q_c`)이나 구역 맨 앞(`Q_d`)에 둔 것은 "파일이 손상되었습니다"로 거부됩니다.
  구역 끝에 자식 목록 없이 둔 `Q_b`, `Q_e`, `Q_f`는 열리지만 상자는 비어 있습니다. 곧 `MEMO_LIST`는 구역 끝에, 필드는 자식 없이 두어야 열린다는 것까지만 확인됐습니다.
- [관찰: 뷰어] 마지막 확인용 `bisect3/R_a~R_f`: 필드 명령 문자열을 비우거나(`R_a`) `MemoIndex`·`MemoShapeID`를 더하고(`R_b~R_d`, `R_f`), 목록 머리를 문단 목록 모양으로 바꾼 것(`R_e`, `R_f`). 이 가운데 글이 보이는 것이 없으면 여기서 멈추고 새 메모는 계속 HWP 5.0에 쓰지 않습니다(`WRITE_HWP5` 꺼짐, HWPX로 저장하라는 안내).
  메모의 실제 저장 모양은 한글이 저장한 메모 견본 없이는 알 수 없습니다 [추정].
- [관찰: 한글 뷰어, A5·A6 가로] 가운데 놓은 회전 글맵시 워터마크(글자 크기 상자 + 회전 정보의 각도 + 돌린 상자의 모서리 오프셋, 타일과 같은 값)는 쪽 가운데에 45도로 놓입니다(`.hwp`·`.hwpx` 모두).
  앞서 "가운데에서 벗어났다"고 본 것은 A4 쪽의 위쪽만 보이는 화면 캡처 때문이었습니다(쪽 가운데가 보이는 영역 밖).
- [관찰: 뷰어] 돌림을 글맵시 네 모서리 점(`pts`)에 넣고 상자를 돌린 상자 크기·각도 0으로 쓰면 뷰어는 점을 무시하고 글을 곧게 상자 전체에 늘여 그렸습니다. 그래서 쓰지 않습니다.
  메모는 `bisect3/R_*`도 상자가 비어 있어 여기서 멈춥니다: 새 메모는 계속 HWP 5.0에 쓰지 않습니다.

## 한글 뷰어에서 찾은 기능 오류 고치기 (14차, edfix)

한글 뷰어(macOS)로 우리가 만든 파일을 열어 본 결과를 항목별로 따졌습니다. 표시: [스펙] 공개 스펙, [관찰] 한글 뷰어나 한글이 저장한 파일, [추정] 추측.

고친 것:

- **배포용 문서를 압축 없이 저장하면 뷰어가 빈 문서를 보여 줌** (`hwp5/distribution.py`, `make_distribution`). 원본이 압축하지 않은 파일(한글 시료 `basic_*.hwp`는 모두 플래그 0)이면
  `ViewText`는 암호화만 하고 `BodyText`는 자리표시 문단만 있었는데, 뷰어는 "빈 문서 1"(제목 없음, 0글자)을 보였습니다. 편집기가 만든 압축 파일과 한글이 저장한 시료
  `distribution.hwp`(플래그 0x5)는 열렸습니다 [관찰]. 이제 압축하지 않은 원본은 `DocInfo`, `Scripts/*`, `DocHistory/*`, `ViewText`(암호화 전), `BodyText`를 deflate하고
  압축 플래그를 켜서 씁니다. 원본이 이미 압축이면 달라진 것이 없습니다. 압축한 파일은 뷰어에서 열리고 그림도 맞게 보입니다 [관찰: 한글 뷰어]. 포함 그림(`BIN_DATA`의 압축 비트 4-5가 0 = 파일 머리를 따름)도 함께 deflate해야 합니다. 안 하면 깨진 그림으로 보였습니다 [관찰: 한글 뷰어].
- **HWPX 직선의 너비나 높이가 0이면 뷰어가 그리지 않음** (`app/objects.py` `hwpx_element`, `hwp5/to_hwpx_objects.py` `shape_element`). 원고지 칸 선처럼 가로선(높이 0)과 세로선(너비 0)의 `sz`,
  `orgSz`, `curSz`가 0이었습니다. 1로 바꾸니 보였습니다 [관찰]. 한글이 저장한 HWP 시료 `basic_선-사각형-타원.hwp`에는 너비나 높이가 0인 직선이 있어서(HWP→HWPX 변환 결과가 1×11932, 15501×1이 됨) 변환 시험은 그 차이를 허용합니다 [관찰].
  새로 만드는 선·연결선(`line`, `connectLine`)은 상자 크기와 원래 크기, 현재 크기가 모두 1 이상이고 끝점은 그대로(0,0 → 0,3000)입니다. HWP→HWPX 변환도 같은 값을 씁니다.
  이미 있는 개체의 크기 고침(`changes`)은 건드리지 않았습니다. 새로 만든 선이 HWP에도 같은 요소를 거쳐 가므로 HWP 파일에도 1이 들어갑니다(눈에 안 띔).
- **수식 글꼴 입력칸이 문자열 입력이었음** (`js/equation.js`). 뷰어는 `HYhwpEQ`와 `HancomEQN`은 두 형식에서 맞게 그리고 `Batang` 같은 글꼴은 깨뜨렸습니다 [관찰]. 이제 선택 상자이고
  선택지는 `HYhwpEQ`(기본값. 한글 시료 `basic_수식.hwp`, `reader_writer_SimpleEquation.hwpx`가 쓰는 값 [관찰])와 `HancomEQN`입니다. 문서가 이미 가진 다른 글꼴 이름은 "(이 문서의 글꼴)"이라는
  덧붙임과 함께 선택지로 남아서 설정을 눌러도 값이 바뀌지 않습니다.
- **수식 명령 `big`이 뷰어에서 글자로 그려짐** (`js/eqlayout.js`). 수식 명세의 명령은 `BIGG`뿐입니다 [스펙: 수식 명세 "BIGG 기호"]. 뷰어도 `bigg`는 먹고 `big`은 `big`이라는 글자로 그렸습니다 [관찰].
  편집기 조판이 `big`을 명령으로 알던 것을 지워서 미리 보기도 뷰어와 같아졌습니다. 팔레트는 처음부터 `bigg`만 썼습니다. 뷰어가 `bigg`를 크게 그리는지는 이 캡처로는 가릴 수 없었습니다([추정]: 크기 확대는 뒤의 기호가 한 글자일 때만).
- **수식 뷰어 확인 2** (`js/eqlayout.js`, `js/eqpalette.js`). 한글 뷰어가 두 형식에서 같게 보여 준 것 [관찰]:
  `overbrace`·`underbrace`·`perp`는 명령이 아니라 이탤릭 낱말로 그려지고(수식 명세의 이름 목록에도 없음 [스펙]), `bigg /`(명세의 예)는 크게 그리지만 `bigg (`·`bigg )`는 보통 크기입니다.
  `col`/`rcol`로 쓴 행렬은 열 사이 간격이 없고, 따옴표 안의 영문도 이탤릭입니다. 편집기 조판을 같게 고쳤습니다: 두 이름을 명령에서 뺐고(괄호 묶음 팔레트 항목 둘 삭제, ⊥은 명세 목록에 있는 `BOT` [추정: 뷰어에서 ⊥으로 그려지는지는 미확인]),
  `bigg`는 `/`만 크게(다른 구분 기호는 보통 크기 [추정]), 팔레트에서 큰 `(` `)` `|` 삭제, `col` 표의 열 간격 0, 따옴표 글 이탤릭(`rm` 안에서는 로만).
  나머지 보고는 시험 스크립트의 잘못이었습니다: `cases {…} lpile {…} rpile {…}`를 한 수식에 이어 쓰면 서로 붙어 그려지는 것이 맞고(떼려면 `~`), `big /`은 명령이 아닙니다. 따옴표 안 겹 빈칸이 줄어드는지는 확인하지 못했습니다 [추정: 그대로 둠].
  시험: `tests/test_equation_layout_node.py`(`test_what_the_viewer_does_not_know_is_drawn_as_words`, `test_palette_has_no_items_the_viewer_lacks`).

고치지 않은 것(이유):

- **라벨 첫 줄이 비어 있음**: 정상입니다. 라벨 만들기를 `start: {row: 2, col: 1}`(시작 위치)로 불러서 첫 줄을 건너뛴 것입니다.
- **메일 머지 편지 틀의 "위와 같이{{이름}} 청구합니다."**: 정상입니다. 시험 틀(`tests/merge_lib.py`)이 "위와 같이 청구합니다."를 "위와 같이" 바로 뒤에서 잘라 필드를 넣어서 공백이 필드 뒤에 있습니다. 제품 코드의 문제가 아닙니다.
- **글→표 결과가 틀림**: 편집기가 아니라 파일을 만든 스크립트의 문제였습니다. 스크립트가 `make_table`로 표를 하나 더 만들 때, 마지막 문단이 이미 글→표로 만든 표라서 새 표가 그 앞에 들어갔고
  (표 목록의 마지막 번호가 옛 표를 가리킴) 글자가 옛 표 칸에 쳐졌으며 그 표를 다시 글로 바꿨습니다. 편집기 쪽은 같은 단계를 직접 따라 해 보니 표 칸 글이 맞았습니다. 올바른 순서로 다시 만든 파일은 `out/text_table.*`입니다.
- **HWP 3.0 입력 파일(`hwp3_sample_input.hwp`)이 빈 화면**: 우리가 직접 만든 합성 HWP 3.0 파일입니다. 뷰어는 읽지 못하는 파일에 같은 "빈 문서(제목 없음)" 화면을 보입니다 [관찰]. 한글이 저장한
  진짜 HWP 3.0 파일은 시료에 없어서 뷰어가 HWP 3.0을 읽는지는 가릴 수 없습니다. 변환한 `hwp3_sample.hwp/.hwpx`는 맞게 열렸습니다.
- **구역을 유지한 문서 끼워 넣기(`insert_sample_sections_into_hwp.hwp`)가 "<I> <II> 1)"만 보임**: 상태 줄이 1/2쪽, 1/2구역, 27글자입니다. 대상 시료(`basic_각주미주.hwp`)의 첫 구역은 각주·미주 표시뿐이고,
  끼워 넣은 구역은 둘째 쪽이라 캡처에 안 나온 것으로 보입니다 [추정]. 이상은 아닙니다.

### 뷰어 결과로 이어서 고친 것 (vq6)

- **`%pat`(파일 이름/경로) 필드의 명령 문자열** [관찰: 한글 뷰어]. 같은 문서에 명령만 달리 넣은 파일을 열어 보니: 빈 문자열, `$F`, `$FileName`은 파일 이름, `$FilePath`도 파일 이름만, `$P`는 폴더("//private/…/"처럼 닫는 `/`까지),
  `$path`, `$name`, `$dir`, `$filename`, `$fullpath`, `$docpath`는 `{?}`(`$path`는 `?`), `Path:set:0:`과 `%pat`은 빈 글이었습니다. 그래서 편집기는 이제 파일 이름 `$F`, 폴더 `$P`, 전체 경로 `$P$F`를 씁니다
  (`js/docfields.js` `PATH_KEYS`). 전체 경로는 `$P$F`입니다 [관찰: 한글 뷰어: 앞쪽에 `/` 하나인 전체 경로. `$F$P`는 파일 이름만, `$P/$F`는 폴더만 보임]. 예전 키 `$path $name $dir`는 새로 고칠 때 계속 알아듣습니다.
- **HWP 원본의 표를 HWP로 끼워 넣으면 뷰어가 "파일이 손상되었습니다"**: 표 원본이 HWP이면 대상과 상관없이 거절, HWPX 표·글만·그림은 열렸습니다 [관찰]. 한글 시료에서 개체 공통 속성의 bit 29는 캡션이 있는 개체(표 1, 그림·도형 2)에만 있고 캡션 없는
  54개에는 없습니다 [관찰]. 끼워 넣은 `basic_표`의 표는 캡션이 있는데 우리가 다시 만든 표에는 bit 29가 없었습니다. 이제 `hwp5_model._apply_caption`(편집기에서 캡션을 붙이고 뗄 때, 새 개체)과 `hwp5/writer.py` `object_common`(HWPX→HWP)이
  캡션이 있으면 bit 29를 켜고 없으면 끕니다. bit 29만 맞추면 뷰어에서 열립니다 [관찰: 한글 뷰어, `ins_H`~`ins_M` 모두 열림]. 캡션 문단의 마스크(bit 11)·줄 너비, 표 속성 bit 26, 첫 칸 `LIST_HEADER` 길이는 상관없습니다.
- **원고지 HWP 파일이 손상으로 거절됨**: 구역 정의의 바탕쪽 비트(29~31)가 꺼져 있었습니다. 이 저장소의 hwp5fix 수정(`premerge14`)에 이미 들어 있어서, 합치고 다시 만든 `원고지200/400.hwp`는 구역 속성이 `0x20400000`이 됩니다. 원고지 HWP가 열리고 격자와 글이 맞게 보입니다 [관찰: 한글 뷰어].

못 가린 것(변형 파일을 `out/bisect/`에 두었음):

- (위 bit 29 수정 전의 기록) HWP→HWP 문서 끼워 넣기에서 표가 든 원본을 끼우면 뷰어가 거절(`insert_sample_hwp_into_hwp.hwp`; HWPX→HWP는 열림): 레코드를 비교하면 DocInfo(번호 매핑 3/6/13), 문단 머리, 글자·문단 모양 번호는 맞습니다.
  원인은 개체 공통 속성 bit 29로 가려졌습니다(위). 아래 기록은 그 전의 것입니다. `bisect/ins_*.hwp`로 대상·원본을 하나씩 바꿔 봐야 합니다.

시험: `tests/test_distribution_write.py`(압축하지 않은 원본과 시료의 배포용 문서가 압축으로 쓰이고 되읽힘), `tests/test_editor_objects.py`(HWPX 직선 상자 ≥ 1, 끝점 유지, HWP→HWPX에서 0인 선), `tests/test_editor_manuscript_e2e.py`(원고지 HWPX의 선 32개 상자 ≥ 1),
`tests/test_editor_equations_e2e.py`(글꼴 선택 상자, 아는 글꼴 둘과 문서의 글꼴 유지), `tests/test_equation_layout_node.py`(`big`은 명령이 아님).

- **캡션 표시 비트 (개체 공통 속성 비트 29)** [관찰: 한글 뷰어, 그림·도형·표 × 4 방향]: hwplib 샘플의 개체(그림/도형/표) 중 캡션이 있는 3개(`basic_글상자.hwp`의 글상자, `basic_표.hwp`의 표 등)는 CTRL_HEADER 속성의 비트 29가 모두 서 있고,
  캡션이 없는 54개는 모두 꺼져 있습니다(스펙 표 70은 비트 26~28까지만 설명). 뷰어에서 캡션이 있는 변형 12개가 모두 거부되고(문단 마스크 비트 11, 줄 너비 0은 원인이 아님) 캡션을 뗀 대조군은 열렸습니다. 그래서 캡션이 있을 때 비트 29를 세우고 없앨 때 끕니다
  (`hwp5/writer.py` `object_common`, 편집기 `_caption_bit`). 비트 29만 세운 변형 15개가 모두 열리고 캡션이 맞는 쪽에 보였습니다.

### 줄 나눔과 선 종류 해석 바로잡기 (15차 linefix)

15차 뷰어 확인에서 한글이 HWPX의 값 두 가지를 우리와 반대로 읽는다는 것이 드러났습니다. 모델과 HWPX 파일에 쓰는 값(OWPML 이름)은 그대로 두고, 값이 뜻하는 것과 HWP 숫자와의 짝을 바꿨습니다(저장 안 한 HWPX는 바이트가 그대로).

**1. 한글 줄 나눔 `breakNonLatinWord`** [관찰: 한글이 저장한 HWPX `tool_textextractor_multipara.hwpx`와 15차 뷰어 캡처]
- `KEEP_WORD` = **글자** 단위(CJK 글자 사이 어디서나 끊음), `BREAK_WORD` = **어절** 단위. 한글이 저장한 `KEEP_WORD` 문단의 `linesegs`가 "메이저|리그", "그리|샴", "93마|일"처럼 낱말 중간에서 끊겨 있고,
  우리가 새로 만든 `BREAK_WORD` 문단은 한글이 어절로 줄바꿈하며 줄을 늘여 그렸습니다.
- HWP 문단 모양 attr1 비트 7(스펙: 1 = 글자) ↔ HWPX `KEEP_WORD`, 비트 7 = 0 ↔ `BREAK_WORD` [관찰: 한글 기본값이 HWPX 바탕글 `KEEP_WORD`, HWP 샘플 문단 모양은 대부분 비트 7 = 1].
- 바꾼 곳: `layout.js` `canBreakBetween`, `format2.js` 라벨(글자/어절), `hwp5_model.py`(읽기·쓰기), `hwp5/writer.py`, `hwp5/to_hwpx_head.py`, `hwpx/header.py` 기본값(새 문서 문단 0은 한글 기본값 `KEEP_WORD`).
  영어 줄 나눔(`breakLatinWord` ↔ 비트 5~6)은 그대로(`KEEP_WORD` = 단어).
- 효과: 한글이 저장한 문서 대부분이 `KEEP_WORD`라 `useStored = false`로 우리가 직접 조판하면 줄이 글자 단위로 끊깁니다. `lineseg_compare.py --measure`(30개 표본 61개 파일)에서 저장 줄 수와 같은 문단의 줄 일치가
  `tool_textextractor_multipara.hwpx` 18 → 22줄(저장 23줄)로 늘었고 나머지 파일은 같습니다. 저장된 줄을 쓰는 기본 모드(`lineseg_compare.py`, `preview_compare.py`)의 숫자는 전후 같습니다
  (ncc 평균 0.8320, rows 0.7277, cols 0.7457, 줄 일치 123/171; 줄 간격 어긋난 쌍 0).

**2. 선 종류 `DASH`/`DOT`** [관찰: 15차 뷰어, 표 테두리·취소선·탭 채움 모양]
- HWPX에서 한글은 `DASH`를 **가는 점**, `DOT`를 **짧은 파선**으로 그립니다(탭 채움 모양 `DOT` = 짧은 파선, `DASH` = 가는 점, `CIRCLE` = 굵은 점, `LONG_DASH` = 긴 파선, `DASH_DOT` = 일점쇄선, `SOLID` = 실선).
  HWP에서는 테두리 값 2 = 파선, 3 = 점선으로 그려서, 우리 표가 위치로 짝지어 둘을 서로 바꿔 쓰고 있었습니다.
- 그래서 HWP 값 2 ↔ HWPX `DOT`, 3 ↔ `DASH`. `BORDER_TYPES`(`app/common.py`, `hwp5/writer.py`)는 `NONE, SOLID, DOT, DASH, DASH_DOT, ...`, 밑줄·취소선 모양 `LINE_SHAPES`는 `SOLID, DOT, DASH, ...`(스펙 표 25, 테두리보다 한 칸 앞)로 바꿨습니다.
  변환기(`to_hwpx_head/body/objects`)와 HWP 어댑터가 모두 이 표를 쓰므로 테두리·탭 채움·밑줄/취소선·도형 선·쪽 테두리·단 구분선·각주 구분선이 함께 따라옵니다.
  취소선·밑줄 모양(`LINE_SHAPES`)은 테두리보다 한 칸 앞서고 같은 짝이라는 것을 확인했습니다 [관찰: 15차 뷰어 36pt 이분 탐색 파일, HWP 색인 ↔ HWPX 이름 행마다 같은 그림].
- 그리기(`charfx.js`, `render.js`, `table-style.js`, `export/html.py`, `office/*`)와 선택 상자(`DOT` = "파선", `DASH` = "점선")도 한글 그림에 맞췄습니다. 차례/찾아보기의 기본 채움 모양은 `DASH`(가는 점), 표 모양 "점선 안쪽"과 라벨 점선 테두리도 `DASH`입니다.
- 이분 탐색 파일: `tests/`에는 두지 않고 개발 때만 만들었습니다(표 한 장, 행마다 한 종류: 칸 아래 테두리 + 취소선 + 탭 채움; HWPX와 변환한 HWP 한 쌍).
- 나머지 종류도 위치 그대로가 맞았습니다 [관찰: 15차 뷰어, 테두리·탭 채움·밑줄·취소선]: SOLID, DOT(짧은 파선), DASH(가는 점), DASH_DOT, DASH_DOT_DOT, LONG_DASH(긴 파선), CIRCLE(굵은 점),
  DOUBLE_SLIM(두 줄), SLIM_THICK(위 가늘고 아래 굵음), THICK_SLIM, SLIM_THICK_SLIM(가늘고 굵고 가늚), WAVE(물결). 편집기 그림(`charfx.js`)이 이미 이 모양과 같습니다.
- **이중 물결선 이름은 `DOUBLEWAVE`** (밑줄 없음) [관찰: 15차 뷰어]. `DOUBLE_WAVE`로 쓰면 HWPX에서 테두리·탭 채움·밑줄·취소선 모두 아무것도 그려지지 않고, HWP 색인 13(밑줄·취소선은 12)은 이중 물결로 그려집니다.
  `BORDER_TYPES`/`LINE_SHAPES`(`opendocs_hwp/linenames.py`의 `LineNames`)는 `DOUBLEWAVE`를 쓰고, 옛 철자 `DOUBLE_WAVE`는 읽을 때(`in`, `index`, HWPX 어댑터 `canon`)만 받아 `DOUBLEWAVE`로 바꿉니다.
- `THICK_3D`, `THICK_3D_REVERS`, `3D`, `3D_REVERS`는 HWPX에서도 HWP(색인 14~17)에서도 아무것도 그려지지 않았습니다 [관찰]. 이름이 다른지 한글이 그리지 않는 값인지는 모릅니다 [추정: 건드리지 않음].
- **탭 위치 단위** [관찰: 15차 뷰어 `tabpos_bisect`]: HWP `TAB_DEF`의 위치는 HWPUNIT의 2배(저장 10500 = 1.9 cm, 21000 = 3.7 cm). HWPX는 `hp:switch` 밖의 `tabItem`(맨몸)을 HWPUNIT으로 읽고(10500 = 3.8 cm),
  `hp:switch`가 있으면 `case`(HWPUNIT) 값이 이깁니다(case 5250 / default 10500 → 1.9 cm). 그래서 읽기·쓰기(`hwpx_model.py`, `hwp5/writer.py` `_tab_def`)를 고쳤습니다:
  맨몸 = HWPUNIT(HWP에는 2배), switch는 case 우선. 이전에는 맨몸 값을 2배로 간주해(추정이었음) 맨몸 `tabItem`을 우리 라이브러리로 쓴 HWP의 탭이 절반 위치에 그려졌습니다.
  한글이 저장한 HWP/HWPX와 편집기가 쓰는 switch 형태는 원래 맞았습니다.

**시험**: `tests/test_linefix15.py`(HWPX → HWP → HWPX에서 DASH/DOT의 HWP 숫자와 이름, 줄 나눔 비트 7, 새 문서 기본값, 맨몸 탭 단위, `DOUBLEWAVE` 이름과 옛 철자, switch의 case 우선), `test_editor_format2_e2e.py::test_line_break_modes`(편집기 조판이 `BREAK_WORD` = 어절, `KEEP_WORD` = 글자).

## 개체·필드·변경 추적·스타일 바로잡기 (15차, objfix)

태그: [스펙] 공개 스펙, [관찰] 한글 뷰어에서 본 것, [추정] 짐작.

### 쌓은 막대 차트의 겹침
- [관찰] 묶은 막대로 만든 차트를 편집기에서 "쌓기"로 바꾸면 `c:grouping`만 `stacked`가 되고 `<c:overlap val="0"/>`이 남아, 한글이 계열마다 옆으로 밀어 계단처럼 그렸습니다.
  새로 만든 쌓은 차트(`chart_build.py`)는 처음부터 100을 썼습니다.
- 고침: 모델의 `overlap`은 서버 `app/ole.py` `check_chart`가 정합니다. 묶음 방식이 묶은 막대→쌓기/백분율로 바뀌고 사용자가 겹침 값을 따로 건드리지 않았으면 100을 쓰고,
  쌓기→묶은 막대로 돌아갈 때 값이 100이었으면 기본값(요소 없음)으로 되돌립니다. 같이 보낸 겹침 값이 있으면 그 값이 이깁니다. (JS의 차트 창은 이미 같은 일을 합니다.)
- 편집기 그림(`chartsvg.js`)도 한글처럼 쌓은 막대에 겹침을 적용합니다(전에는 쌓기면 겹침을 무시하고 항상 겹쳐 그렸음). 겹침이 없는 쌓은 차트는 100으로 그립니다([스펙: OOXML 기본] 쌓기는 100).
- 시험: `tests/test_editor_chart2.py`(묶음 방식 바꿈이 겹침을 쓰고 되돌림, 같이 보낸 값 우선), `tests/test_editor_chart2_draw.py`(겹침 0과 100이 다른 모양).

### 크기를 바꾼 한글 차트 (HWP 5.0 옛 차트)
- [관찰] `basic_차트.hwp`의 차트를 70 %로 줄여 저장하면 뷰어에서 범례만 크게 남고 그림 영역이 사라집니다(HWPX 변환도 같음). 원본 레코드: CTRL_HEADER 크기 27750×20250,
  SHAPE_COMPONENT 처음·현재 크기 7200×7200, 확대 행렬 1.0, OLE 레코드 범위 7200×7200. 옛 차트 `Contents` 스트림 머리에 16616×12118(비율이 개체와 같음)이 있습니다 [관찰].
- [관찰: 한글 뷰어, 크기만 바꾼 변형] 개체 크기(CTRL_HEADER)만 바꾸고 나머지(현재 크기, 확대 행렬, OLE 범위, `Contents` 머리)는 그대로 둔 파일과 이것들을 함께 바꾼 파일이 모두 같게 보였습니다: 한글은 옛 차트를 새 상자에 맞춰 다시 배치하고, 쓴 다른 값은 영향이 없습니다.
  크기별로 50 %: 범례(2×2)만 그려지고 그림 영역이 없음; 70 %×70 %: 그림 영역이 가는 줄(범례가 2×2); 폭 70 %·높이 100 %: 좁은 그림 영역에 범례 한 열, 항목 이름은 "행1"만; 폭 100 %·높이 70 %: 낮은 그림 영역, 항목 이름 행1·행4, 세로축 0–150(50 단위);
  90 %: 항목 이름 행1/행3/행5, 세로축 0–150(50 단위); 110 %: 보통(세로축 0–120, 20 단위); 130 %: 보통(0–120, 24 단위); 200 %: 크게 그려져 쪽 오른쪽 밖으로 나가고 범례가 잘림(오류 없음). 100 %는 원본과 같음.
- 그래서 저장하는 레코드는 바꾸지 않았고 크기 제한도 두지 않았습니다. 편집기는 구형 한글 차트를 처음 크기의 60 % 아래로 줄이면 막지 않는 짧은 경고를 보입니다(`objects.js` `warnSmallChart`; [관찰: 50 %는 범례만 보임]).
  한글의 항목 이름 솎아내기와 세로축 눈금 간격을 편집기 그림에도 맞추는 일은 하지 않았습니다(선택 사항). 시험: `tests/test_editor_ole_e2e.py::test_shrinking_an_old_format_chart_below_60_percent_warns`.

### 날짜 필드(DATE)가 한글에서 비어 보임
- [관찰: 한글 뷰어, 시험 파일 date_A/date_B] `DATE` 필드(`%dte`)는 명령이 무엇이든(22가지 모양, 빈 명령, Prop 0/1/8/24, `created:` 접두사) 저장한 글도 날짜도 아니고 아무것도 그리지 않습니다(.hwp와 .hwpx 모두).
  `DOC_DATE`(`%ddt`)는 저장한 글을 그립니다(`created:`/`modified:` 접두사가 있든 없든, 빈 명령이든). 아는 필드 종류가 아닌 HWPX `type="%dte"`/`"%ddt"`는 저장한 글로 되돌아가 보입니다.
- 고침: 편집기가 새로 넣는 날짜 필드(필드 입력 > 현재 날짜/시간, 날짜/시간 넣기의 "날짜 필드로 넣기")는 `DOC_DATE`로 만들고, 명령은 날짜 모양만(`yyyy-MM-dd`), 글은 그 모양으로 쓴 오늘 날짜입니다(`docfields.js` `insertComputedField`).
  접두사 없는 `DOC_DATE`는 열 때와 새로 고침 때 오늘 날짜로 다시 쓰고, `created:`/`modified:`는 문서 정보를 따릅니다. 한글이 저장한 `DATE` 필드는 건드리지 않아 안 고친 저장은 바이트 동일합니다. 보이는 글은 저장한 글 그대로(뷰어의 빈 칸은 이유를 몰라 따라 하지 않음).

### 변경 추적 문서를 HWP 5.0으로 저장
- [관찰] 변경 추적 비트(파일 머리 비트 14)를 세우면 한글 뷰어가 파일을 거부하고, 비트 없이 쓴 변경 기록은 뷰어가 쓰지 않아 지운 글과 넣은 글이 모두 보입니다(`r12_compare_report_new.hwp`).
- 규칙: `POST .../save`(와 `history/save`)에 `trackChanges: "final"|"original"`이 없으면, HWP 5.0으로 저장하는 문서에 변경 표시(`insertBegin`...`deleteEnd`)가 있을 때
  400 `변경 내용 기록이 있는 문서는 HWP 5.0 파일로 저장할 수 없습니다. ... [track-changes-choice]`을 돌려줍니다(어댑터는 건드리지 않음). `final`은 모든 변경을 적용(지운 글·개체 삭제),
  `original`은 모두 취소(넣은 글·개체 삭제)한 모델을 저장합니다(`app/track.py` `resolve_all`, `trackmodel.js` `resolve`의 파이썬 쪽 쌍둥이: 표 칸·글상자 안, 문단 표시까지 처리).
  HWPX로 저장하면 그대로 남습니다. 묻는 경우는 이번 작업에서 새로 만든 변경 표시(`c` 없는 마커)가 있을 때, 또는 HWPX 문서·다른 파일로 복사·새 파일로 저장할 때뿐입니다. 열었던 그 .hwp에 덮어쓰며 마커가 모두 파일에 이미 있으면(안 고쳤거나 다른 문단만 고침) 묻지 않고 예전처럼 저장합니다(안 고친 저장은 바이트 동일). 열 때 파일 머리에 비트 14가 서 있던 HWP(한글이 쓴 변경 기록)는 묻지 않고 그대로 저장합니다(`OpenDocument.hancom_track`; 변경한 파일은 지금까지처럼 비트 없이 저장).
- 편집기(`app.js` `save`): 400의 `[track-changes-choice]`를 받으면 "최종본 저장 / 원본 저장 / 취소" 창을 띄우고, 고르면 화면의 문서도 모두 적용(또는 취소)한 뒤(되돌리기 한 단계) 같은 요청에 `trackChanges`를 붙여 다시 저장합니다.
- 시험 전용 스위치 `Session.keep_hwp_track`(기본 False)은 HWP 5.0 변경 기록 레코드 자체를 보는 옛 시험(`test_editor_track.py`, `test_editor_compare.py`)에서만 켭니다.
- 시험: `tests/test_editor_track_hwp.py`(거부와 어댑터 유지, 두 선택, 잘못된 값, 변경 없는 문서, HWPX 저장·HWPX→.hwp, 한글 기록 유지, 변환 함수).

### 스타일 가져오기 뒤 "가." (바로잡을 것 없음)
- [관찰] `r12_styles_import_new.hwpx`의 본문2 줄 앞에 "가."가 보였습니다. 원인은 시험 파일의 원본 문서: 본문2의 문단 모양을 개요 2의 모양(`paraShapes[3]`, 개요 수준 1)에서 복사해 개요 번호가 따라왔습니다.
  한글이 맞게 그렸고 가져오기도 원본 그대로 옮긴 것입니다. `tests/test_editor_styleio.py`의 `source_doc`가 본문2의 번호 모양을 없음으로 두도록 고쳤습니다(파일 `out/r12_styles_import_new.hwp(x)` 다시 만듦).

## 메모, 한글이 저장하는 모양 (15차, memo)

한글이 저장한 HWP 5.0 파일(버전 5.1.1.0, 메모 여러 개)의 레코드 배치를 본 뒤 메모를 한글 모양으로 읽고 쓰게 했습니다. 파일 자체는 개인 문서라 저장소에 없고, 시험은 이 배치를 직접 만든 합성 파일로 합니다.
코드는 `hwp5/memo5.py`(배치 상수와 변환), `app/hwp5_model.py`(읽기·고치기·지우기·덧붙이기), `app/marks.py`(새 메모와 작성자·날짜 고치기), `hwp5/writer.py`(HWPX→HWP), `hwp5/to_hwpx_body.py`·`to_hwpx.py`(HWP→HWPX)입니다.

### 한글의 HWP 5.0 배치 [관찰]
- **달린 글**(본문·표 칸 문단): `PARA_TEXT`에 필드 시작(문자 3)·끝(문자 4) 확장 문자가 있고 문단 머리 컨트롤 마스크의 비트 3·4(0x18)가 섭니다.
  시작 문자의 정보 12바이트는 `656d2525`("%%me"를 거꾸로 저장) + 0 8바이트. 끝 문자의 정보 12바이트는 `656d2500 01ffff00 NN000000`(NN은 메모 번호 u32; 앞 3바이트 "em%", 넷째 0).
- 시작 문자와 짝인 `CTRL_HEADER`는 `%%me`가 **아니라 `%unk`**(저장 바이트 `6b6e7525`)이고 **자식 레코드가 없습니다**. 데이터: 컨트롤 id 4 + 속성 u32 `0x00008001` + 1바이트 `00` + 명령 길이 u16(WCHAR 수) + UTF-16LE 명령
  `MEMO/65535/<번호>/<FILETIME 아래 u32 십진수>/<FILETIME 위 u32 십진수>/<작성자>/\;;`(끝은 역슬래시 하나와 세미콜론 둘) + 필드 id u32(번호마다 비슷한 값) + 메모 번호 u32.
  예: `MEMO/65535/1/3342074896/31088774/user/\;;` = 2024-02-16 03:18:14 UTC.
- **번호**는 1부터이고 만든 차례로 보입니다. 한 파일의 문서 순서는 1, 2, 5, 3, 4, 6이었습니다.
- **메모 본문**은 **마지막 구역의 마지막 0수준 문단** 뒤(그 문단의 `PARA_TEXT`·`CHAR_SHAPE`·`LINE_SEG`·`CTRL_HEADER` 자식 다음)에 메모마다, 필드가 문서에 나오는 순서대로 이어집니다:
  `MEMO_LIST`(태그 93 = HWPTAG_BEGIN+77, 수준 1, u32 번호), `LIST_HEADER`(수준 1, 16바이트: 문단 수 u16 + 0 14바이트), 메모 문단들(`PARA_HEADER` 수준 1, 그 자식은 수준 2, 마지막 문단에 0x80000000 비트).
  메모 문단 머리는 22바이트입니다(예: `25000000 00000000 3900 00 00 0300 0000 0100 00000000`). 빈 문단은 `PARA_TEXT` 없이 머리·`CHAR_SHAPE`·`LINE_SEG`만 있습니다. 마지막 0수준 문단의 "마지막" 비트는 그대로입니다.
- **DocInfo**: `MEMO_SHAPE`(태그 92, 22바이트 `e73c0000 01 01 00000000 ccff9900 ffff9900 00000000` = 너비 15591, 선 종류 1, 굵기 1, 선 색 0, 채움 #CCFF99, 활성 채움 #FFFF99, 종류 0)가 하나 있고
  `ID_MAPPINGS`(72바이트, 개수 18개)의 15번 개수가 1입니다. 메모가 없는 한글 파일에도 이 `MEMO_SHAPE`와 개수 1이 있는 것이 여럿 있습니다.
- 앞서 뷰어 시험(14차 "메모")과 맞습니다: 필드는 자식 없이, `MEMO_LIST`는 구역 끝에.

### 편집기 모델
- 한글 메모는 기존 메모 필드와 같은 모델로 보입니다: `fieldBegin {fieldType:'MEMO', ctrlId:'%unk', author, date, lists:[{key, vAlign, paragraphs}]}` … `fieldEnd`. `lists[0]`은 구역 끝의 그 번호 블록(`LIST_HEADER`가 키)입니다.
  `date`는 FILETIME(UTC)을 **현지 시간**으로 바꾼 `YYYY-MM-DD HH:MM`(초가 0이 아니면 `:SS`), FILETIME 0이면 빈 문자열. [추정] 한글도 만든 시각을 현지 시간으로 보여 준다(확인 전).
  날짜만 쓴 값(`2026-12-04`)은 FILETIME에 시각이 있으므로 HWP에서는 `2026-12-04 00:00`으로 되읽힙니다.
- 어댑터는 읽을 때 마지막 구역의 메모 블록을 레코드 트리에서 떼어 `memo_blocks`(번호 → 블록)에 둡니다. 트리의 마지막 문단은 그 블록을 모르므로 `_rebuild`가 순서를 흩지 못합니다. 쓸 때 마지막 구역의 레코드 뒤에 붙입니다.
  블록이 정확히 위 모양(MEMO_LIST, LIST_HEADER, 끝 비트가 있는 문단들)이 아니면 손대지 않고(예전 그대로 마지막 문단의 자식) 메모로 읽지 않습니다.
- 고치지 않은 저장은 레코드 스트림이 그대로입니다(블록·필드가 바뀌지 않으면 구역을 다시 쓰지 않음). 메모 하나의 글을 고치면 그 블록만 다시 쓰고(다른 블록·본문 레코드는 그대로), 필드를 지우면 그 필드와 블록이 사라집니다.
  필드나 블록이 늘거나 줄거나 필드 순서가 바뀌면 블록을 문서 순서로 다시 놓습니다. 한글이 문서 순서와 다르게 놓은 파일은 늘거나 줄지 않는 한 순서를 건드리지 않습니다(`memo_canonical`). 필드가 없는 블록(고아)은 맨 끝에 그대로 둡니다.
  마지막 구역이 바뀌는 경우(구역을 뒤에 더함)에도 블록이 새 마지막 구역으로 옮겨 갑니다.
- 작성자·날짜 고치기(`marks.hwp5_edit`): 명령만 다시 쓰고 번호·필드 id·그룹(65535)·바뀌지 않은 시각은 그대로. 작성자에 `/`, `\`, `;`는 쓸 수 없습니다(HWP만, 400): 명령에 이스케이프가 없어 모호해집니다 [추정].
- **새 메모**: 번호는 파일의 모든 번호보다 큰 다음 수(`Hwp5Adapter.memo_number`), 필드 id는 다른 필드 id 다음 값, 명령 그룹은 65535. 블록은 22바이트 문단 머리로 씁니다. `MEMO_SHAPE`가 없으면 한글 값 그대로 넣고 `ID_MAPPINGS` 15번 개수를 올립니다
  (개수가 16개 미만이면 0으로 늘림; 위치는 마지막 `STYLE` 다음 [추정]). 필드 id·FILETIME 외에는 한글 파일과 같은 모양입니다. `app/memo.py`의 `WRITE_HWP5`를 켜 두었습니다(끄면 예전처럼 400).
- 옛 추측 배치(`%%me` 필드 + 자식 `LIST_HEADER`·문단)는 읽고 고치기만 합니다(기존 시험용 파일이 그렇다). 새로 쓰지 않습니다.
- 메일 머지 서식에 메모가 있으면(한글 배치) 복사본이 블록을 나누게 되어 `MergeError`로 거절합니다.

### 변환
- HWPX→HWP(`writer.py`): `hp:fieldBegin type="MEMO"`를 한글 배치로 씁니다. 번호는 문서에 나온 차례 1, 2, 3…, 작성자·`CreateDateTime`(현지 시간 문자열)을 FILETIME으로, `subList`의 문단을 블록으로
  (마지막 구역 끝, 문단 머리 22바이트). `DocInfo`는 `hh:memoPr`가 있으면 그 값으로, 없고 본문에 메모가 있으면 한글 기본 `MEMO_SHAPE`를 쓰고 개수를 맞춥니다. 메모 없는 변환은 그대로입니다(`memoPr`만 있는 HWPX는 이제 `MEMO_SHAPE`를 얻음).
- HWP→HWPX(`to_hwpx_body.py`, `to_hwpx.py`): 이전에는 한글 배치 메모가 글까지 사라졌습니다(`%unk`를 필드로 바꾸지 못해 오류, 또는 본문이 마지막 문단의 자식으로 무시됨). 이제 편집기의 HWPX 메모와 같은 모양으로 바꿉니다:
  `hp:fieldBegin type="MEMO" editable dirty fieldid` + `hp:parameters`(Prop 0, 빈 Command, Author, CreateDateTime) + 안의 `hp:subList`(블록의 문단) + `hp:fieldEnd`. 블록이 없는 필드는 경고 `memo N has no text in the file`.
- **HWPX 쪽 모양** [관찰, public description]: 처음에는 4개 매개변수(Prop, 빈 Command, Author, CreateDateTime)로 추측해 썼는데 뷰어에서 작성자가 비고 시각만("14:36") 보였습니다(`m1_new.hwpx`, `m3_hwp_to_hwpx.hwpx`).
  그래서 한글 2024가 쓴다고 공개된 설명(python-hwpx `docs/internals/memo-structure.md` https://github.com/airmang/python-hwpx, rhwp `tests/cases/issue_5866_memo_field_hwpx.rs` https://github.com/edwardkim/rhwp; 코드는 옮기지 않음)대로 쓴다:
  `hp:fieldBegin type="MEMO"` 안 `hp:parameters cnt="7"`: `Prop`=0(정수), `Command`=HWP와 같은 `MEMO/65535/<n>/<FILETIME 아래>/<위>/<작성자>/\;;`(UTC, 초 단위), `ID`=`memo<n>`, `Number`=n(정수),
  `Author`(작성자 없으면 빈 요소), `MemoShapeIDRef`=65535, `CreateDateTime`=**현지 시간** `YYYY-MM-DDTHH:MM:SSZ`(Z는 UTC가 아님). 글은 필드의 `hp:subList`, 한글 2024는 `hp:memogroup`을 쓰지 않는다.
  구역의 메모 모양은 `hp:secPr@memoShapeIDRef`(0=기본)가 머리의 `hh:memoPr`를 가리키고 필드는 늘 65535를 가진다(우리는 `secPr`을 건드리지 않음). 뷰어로 이 형태를 다시 확인하기 전까지 위 모양 자체는 공개 설명을 믿은 것입니다.
- 읽기: Command가 메모 명령이면 작성자·날짜를 거기서 먼저 읽고(날짜는 FILETIME을 현지 시간으로), 아니면 Author·CreateDateTime에서 읽습니다(옛 4개 형태와 빈 Command도 그대로 읽고, 고치지 않으면 바이트 동일).
  작성자·날짜를 고치면 Command(번호·그룹·안 바뀐 시각 유지), Author, CreateDateTime을 함께 고칩니다. 새 메모 번호는 문서의 `Number`·Command 번호 중 가장 큰 값 다음입니다.
  HWPX→HWP는 Command의 작성자와 FILETIME을 그대로 쓰고(없을 때만 Author·CreateDateTime), HWP→HWPX는 파일의 Command 문자열을 그대로 옮깁니다.

### 본문 글(`HwpFile.text`)
- 메모 문단은 구역 끝에 있으므로 `HwpFile.text`와 문단 순회에 본문 글 뒤로 나옵니다(스펙 구조 그대로). [추정] 검색·추출에 메모 글이 들어가는 것이 맞다고 봅니다. 따로 빼려면 `memo5.split_tail`로 나누면 됩니다.

### 시험·한계
- `tests/test_memo_hancom.py`: 합성 한글 모양 파일(본문·표 칸, 번호 1·3·2)의 읽기, 고치지 않은 저장의 바이트 동일, 메모 하나 고치기(다른 블록·본문 레코드 그대로)·작성자·날짜 고치기, 지우기, 새 메모(번호, 22바이트 머리, 문단 마스크, 필드 끝 정보, `MEMO_SHAPE`·`ID_MAPPINGS`),
  새 HWP 문서, 구역을 뒤에 더하기, 옛 배치 읽기·고치기, HWPX↔HWP 변환과 왕복. 고친 시험: `test_editor_memo.py`(HWP 레코드 확인, 날짜만 쓴 값), `conftest.py`(옛 배치 스위치 없앰), `fuzz_new.py`(날짜에 시각).
- 한계: 필드 id는 한글 값과 달라도 되는지 모릅니다(번호 옆 값으로 둠). 메모 문단의 글자·문단 모양은 한글 파일(문단 모양 0x39, 글자 모양 3개)과 달리 편집기 값(보통 0)입니다. 모양 변경 추적 표시, 메모 안의 컨트롤은 지원하지 않습니다.
  뷰어 확인용 파일: `agent-memo/out/m1_new.hwp`·`m1_new.hwpx`·`m2_hwpx_to_hwp.hwp`·`m3_hwp_to_hwpx.hwpx`·`m4_edit.hwp`(결과는 뷰어 확인 뒤 보탬).

### 쪽 나눔 어긋남 다섯 가지 (한글이 저장한 서식 44개와 편집기 쪽 수 비교)
시험: `tests/test_editor_pagebreak_e2e.py`(만든 문서 `tests/pagebreak_helpers.py`; 한글 파일의 글·바이트는 쓰지 않음). 고친 곳은 `layout.js`.
1. [관찰] 같은 문단의 TOP_AND_BOTTOM 표 위의 글줄. 쪽 59528×84186, 여백 좌우 4251·위아래 2834·머리말꼬리말 4252. 문단 한 줄(vpos 24089, 높이 1100, 줄간격 660) + 표(PARA 기준,
   vertOffset 1592, 바깥여백 141, 50237×13380) + 글. 한글은 줄을 표 위에 둡니다(줄 끝 25189 < 표 위 25681). 다음 문단은 vpos 39343 = 24089+1592+141+13380+141, 곧 표 아래입니다.
   저장 줄이 쓰일 때 줄 끝이 (첫 줄 vpos + 표의 vertOffset) 이하인 줄은 표 앞에 놓고, 표는 문단 맨 위 기준으로 놓습니다. 구역 첫 문단(secd·cold·pageNum 뒤 vertOffset 3031의 표,
   그 뒤 treatAsChar 1×1 표 5176×2131이 든 줄 vpos 0)도 같습니다: 줄이 쪽 맨 위에, 큰 표는 문단 위 + 3031.
2. [관찰] 본문 아래로 넘친 빈 줄. 쪽 59528×84188, 본문 높이 71435: 문서 마지막 빈 문단 vpos 71300, 높이 1048(바닥보다 913 아래), 앞 문단 vpos 69060.
   다른 서식은 본문 높이 72848인 쪽에서 빈 문단 둘이 70671(1500)·73071(1000)이고, 둘째의 위가 이미 본문 밖입니다. 글줄은 44개 서식 어디서도 본문 밖으로 안 나갔고 빈 줄만 최대 2512 나갔습니다.
   글도 개체도 없는 문단의 저장 줄은 바닥을 넘어도 그 자리에 두고 배치를 dirty로 만들지 않습니다.
3. [관찰] 줄이 하나도 없고 어울림(SQUARE) 표만 든 문단. 쪽 61228×85890(좌우 6519), 표 47907×5222(바깥여백 283)가 단 너비를 거의 채워 곁에 자리가 없습니다. 다음 문단 vpos 5788 = 5222+2×283.
   다른 서식은 59528×84188, 표 50698×54386, 앞 줄 vpos 5760(1000, 간격 800), 다음 문단 62514. 곁 자리가 2000 미만이고 문단에 글이 없으면 TOP_AND_BOTTOM 개체처럼 놓습니다
   (빈 줄은 표 위, 높이 더하지 않음, dirty 아님).
4. [관찰] pageBreak CELL 표는 칸 안에서 잘립니다("셀 단위로 나눔"). 본문 높이 76932인 구역의 표: 30행 5열, 0행 2131, 1~12행은 rowSpan 12 칸 하나(61601), 13~28행은 rowSpan 16 칸 하나(65554, 13행만 22782),
   29행 3495. 칸 높이 합 132781인데 저장된 표 높이는 첫 쪽 몫인 71190뿐이고, 다음 쪽의 다음 문단은 vpos 62131입니다. 이는 쪽 경계가 13행 안쪽일 때만 맞습니다.
   CELL이면 칸마다 줄 경계에서 자르고 남은 줄은 다음 쪽 맨 위부터 이어 그립니다(칸 테두리·배경은 두 쪽 모두, 반복 머리글 행은 그대로 반복). TABLE(행 통째)과 NONE은 그대로입니다.
5. [관찰] 새 쪽의 첫 줄 vpos가 앞 줄과 같음. 쪽 61228×85890: 문단 한 줄 vpos 0, 높이 67288(쪽을 채우는 treatAsChar 표 48188×67288), 다음 문단 첫 줄도 vpos 0(높이 1200)이며 한글은 새 쪽입니다.
   앞 줄 높이가 0보다 크고 vpos가 같거나 작으면 새 쪽(높이 0인 줄 뒤는 같은 쪽).

## 맥 앱과 WebKit (22차)

맥 앱(`macos/OpenDocsHWP.swift`)은 편집기 서버를 자식 프로세스로 띄우고(`python -m opendocs_hwp edit --no-browser`,
번들 안의 `Resources/python`을 `PYTHONPATH`로) 서버가 찍은 주소를 WKWebView로 엽니다. 파이썬 실행기는 넣지 않았습니다
(크기와 서명 문제). 컴퓨터의 Python 3.10 이상을 찾아 씁니다.

### WebKit에서 Chrome과 달랐던 것

- 화면 배치(쪽 수, 줄 나눔, 표·그림 자리)는 Chrome과 같았습니다. 다른 것은 아래 셋뿐이었습니다.
- `user-select: none`을 WebKit은 `-webkit-user-select`로만 받습니다. 리본·탭에서 글자가 선택되지 않게 둘 다 씀.
- 페이지가 복사·잘라내기를 직접 하는 경우(숨은 입력 칸) WebKit은 편집 메뉴의 복사·잘라내기를 끕니다.
  `beforecopy`/`beforecut`에서 `preventDefault()`를 해야 켜집니다(선택이 있을 때만, 읽기 전용이면 잘라내기는 끔).
- WKWebView는 `beforeunload`를 보내지 않습니다. 앱이 끝나기 전에 `tabsUi.anyDirty()`를 물어 저장하지 않은 문서가 있으면 묻습니다.

### 앱과 페이지 사이 (`js/host.js`)

- 메시지 이름 `odhHost`(답을 받는 메시지 처리기). 페이지 → 앱: `print`(답: 인쇄 창이 닫힘), `state`(문서 이름·경로·
  저장 안 함: 창 제목, 제목 줄 아이콘, 닫기 단추의 점), `recent`(열거나 저장한 파일: 파일 > 최근 문서).
  처리기가 없으면(브라우저) 아무것도 하지 않습니다.
- WKWebView의 `window.print()`는 아무것도 하지 않으므로 인쇄는 앱이 `printOperation(with:)`로 합니다. 인쇄용 DOM
  (`#print-root`)은 앱이 답할 때까지 두고, 그사이 오는 `afterprint`는 무시합니다. 용지 크기는 `@page`가 정하므로
  인쇄 정보의 여백은 0.
- ⌘ 단축키는 페이지가 먼저 받습니다. 페이지가 처리한 키는 메뉴로 가지 않으므로 편집 메뉴의 ⌘C·⌘V·⌘Z가 두 번
  실행되지 않습니다(키 이벤트로 시험). 파일 메뉴 항목에는 단축키를 달지 않고 페이지의 명령(`registry.run`)을 부릅니다.

### 파일 이름의 한글 (NFC/NFD)

Finder와 `open`이 주는 경로, 그리고 Foundation `Process`가 넘기는 명령줄 인자는 한글이 풀어 쓴 꼴(NFD)입니다.
그대로 두면 탭 이름이 겉보기는 같아도 다른 문자열이라 같은 파일을 두 번 여는지 가리는 비교 등이 틀립니다.
앱은 경로를 모아 쓴 꼴(NFC)로 바꿔 넘기고, 서버도 여는 경로를 NFC로 바꿉니다(`server.composed`: NFC 경로가 같은
파일일 때만. 두 꼴을 다른 이름으로 치는 파일 시스템에서는 그대로).

### 앱이 끝날 때

`OPENDOCS_HWP_EXIT_WITH_PARENT=1`이면 서버가 1초마다 부모 프로세스를 보고 바뀌었으면(앱이 강제로 꺼져 launchd가
맡음) 스스로 끝납니다. 보통 끝낼 때는 앱이 서버를 멈춥니다.

### 시험

`tests/test_editor_host_e2e.py`는 Chrome에 가짜 `odhHost`를 두고 인쇄·제목·최근 문서 메시지를 봅니다.
`tests/test_macos_app.py`는 서버가 부모와 함께 끝나는지, NFD 경로를 NFC로 여는지를 보고, `OPENDOCS_HWP_MAC_APP=1`이면
앱을 임시 폴더에 만들어(번들·서명·Info.plist) 실행합니다. 앱의 시험 훅(`ODH_TEST_SCRIPT`, `ODH_TEST_OUT`,
`ODH_TEST_QUIT`, `ODH_PRINT_TO_PDF`)은 단계(JS, 키, 기다림)를 돌리고 결과·창 제목·저장 안 함 표시를 JSON으로 씁니다.
`ODH_PRINT_TO_PDF`이면 인쇄 창 없이 그 PDF로만 인쇄합니다(프린터로 보내지 않음).

## 줄 번호

- 설정: `sections[k].lineNumbers {show, restartType, countBy, distance, startNumber}` (`hwpx/linenumber.py`, `js/linenumber.js`). HWPX
  `hp:visibility@showLineNumber`와 `hp:lineNumberShape`의 이름 그대로입니다. 기본값(모두 0, 표시 안 함)인 구역에는 키가 없습니다.
  `restartType` 1 쪽마다, 2 구역마다, 3 이어서 [참조 구현: hwpxlib]. 0은 쪽마다로 봅니다 [추정].
- 자리 [관찰: reader_writer_PageFunctions.hwpx의 미리 보기 그림]: 숫자의 오른쪽 끝이 본문 왼쪽에서 `distance`(1417)만큼 왼쪽,
  기준선은 그 줄의 기준선, 빈 줄에도 번호가 붙습니다. 우리 화면은 이 그림과 같은 자리에 1, 2, 3을 그립니다.
- [관찰: 한글 뷰어] 표 안의 줄은 세지 않고, 표만 든 문단은 한 줄로 셉니다(번호는 표의 아래쪽 줄 옆). `countBy`가 5면 5, 10, 15에만 표시하고,
  `startNumber`가 3이면 첫 줄이 3입니다.
- [추정]: 다단은 단마다 그 단의 왼쪽에 그립니다. 글상자·각주·미주·머리말 안의 줄은 세지 않습니다.
  어울림으로 양쪽에 나뉜 글은 한 줄입니다. `countBy` 0은 1, `startNumber` 0은 1입니다.
  번호 표시가 없는 구역의 줄은 "이어서"에서 세지 않습니다. 글자 모양은 `줄 번호` 스타일, 없으면 바탕글입니다.
- 번호는 조판에 들어가지 않습니다. 조판 뒤에 `numberLines`가 쪽마다 첫 번호(`page.ln`)만 정하고, 그리기는 보이는 쪽에서만 합니다.
- HWP 5.0에는 저장 위치를 모릅니다. .hwp 문서에서 설정하면 화면·인쇄에 적용되고, HWPX로 저장하거나 DOCX·ODT로 내보낼 때는 변환 결과에
  써 넣으며(`linenumber.carry`), .hwp로 저장하면 알립니다. .hwp 문서를 다시 열거나 자동 저장에서 복구하면 설정은 없습니다.
- 내보내기: DOCX `w:lnNumType`(문단 제외는 `w:suppressLineNumbers`), ODT `text:linenumbering-configuration`(문서 전체에 하나뿐이라
  첫 설정을 쓰고, 구역마다 새로 시작과 시작 번호는 옮기지 못한다고 알림). HTML·TXT·Markdown에는 넣지 않습니다. DOCX의 `w:start`는
  표준 설명대로 첫 번호로 읽고 씁니다(Word에서 확인 전).
- 시험: `tests/test_editor_linenumber.py`, `tests/test_editor_linenumber_e2e.py`.

## 저장할 때 바깥에서 바뀐 파일

- 서버는 문서마다 마지막으로 읽거나 쓴 파일의 SHA-256을 기억합니다(`OpenDocument.on_disk`). 같은 파일에 저장할 때 디스크의 내용이 그와 다르면 409와 `code: "file-changed"`로 거절하고, 편집기가 다른 이름으로 저장·덮어쓰기·취소를 묻습니다. 덮어쓰기는 `overwrite: true`로 다시 보냅니다.
- 시각이 아니라 내용을 견줍니다. 클라우드 폴더는 내용이 같은 파일의 시각만 바꾸기도 합니다. 지워진 파일은 묻지 않고 다시 만듭니다(잃을 것이 없음).
- 이미 열린 파일을 다시 열면 서버는 열린 문서를 돌려줍니다(고친 내용을 지키려고). 디스크의 내용이 다르면 응답에 `changedOutside`가 붙고, 편집기는 탭을 닫고 다시 열라고 알립니다.
- 문서 이력 지우기는 디스크의 파일을 직접 고치므로 지문도 함께 바꿉니다. 그 전에 이미 바깥에서 바뀌어 있었으면 지문을 그대로 두어 다음 저장에서 묻습니다.
- 시험: `tests/test_editor_file_changed.py`.

## 저장 전 검사: 연 파일에 원래 있던 문제

저장 전 검증(`hwpx/validate.py`, `hwp5/validate.py`)은 우리가 깨진 문서를 쓰지 않으려는 것입니다. 한글이 만들고 여는 파일에도
검증기가 지적하는 것이 있어서, 편집기는 `app/savecheck.py`의 `refusals(결과, 원본…)`로 **원본에 없던 문제만** 거절합니다
(저장, 배포용 저장, 문서마당에 저장, 끼워 넣기, 메일 머지, 문서 비교, 스타일 가져오기/내보내기). 원본이 다른 형식이면 결과 형식으로
바꿔 검사한 것과 견줍니다. 없는 것을 가리키는 참조는 원본에 하나라도 있으면 같은 것이 늘어도 되고(붙여 넣은 문단), 그 밖의 문제는 원본의 개수까지만
허용합니다. 라이브러리가 새로 만드는 문서(템플릿, 가져오기, 라벨)는 그대로 엄격하게 검사합니다.

- [관찰: hwpxlib error_20230809_test] 문단 모양의 `heading type="NUMBER" idRef="0"`: 파일에 정의가 없는 한글의 내장 번호입니다. 한글 뷰어는
  수준마다 1. / 1.1. / 1.1.1. …로 그리고, `outlineShapeIDRef="0"`인 구역의 개요 문단도 같은 번호를 이어서 셉니다(HWPX·HWP) [관찰: 한글 뷰어].
  화면과 내보내기는 `lists.js`의 `numberingOf`(파이썬은 `export/walk.py`의 `BUILTIN_NUMBERING`)로 같은 모양을 씁니다. (`OUTLINE idRef="0"`은 구역의 개요 번호라는 보통 값입니다.)
- [관찰: hwpxlib error_20260806] 없는 스타일을 가리키는 `nextStyleIDRef`: 그대로 둡니다. 스타일을 고칠 때도 막지 않습니다.
- [관찰: hwpxlib error_20240305_2022] spine에 `Custom/bibliography.xml`처럼 구역이 아닌 XML이 있습니다. 루트가 `hs:sec`인 것만 구역입니다.
- [관찰: hwpxlib error_20250808, error_20260806] 바탕쪽 파트는 manifest에만 있고 spine에는 없으며, 루트가 이름공간 없는 `masterPage`입니다.
- [관찰: hwpxlib error_20250808] 문단 스타일과 글자 스타일의 이름이 같고(끼워 넣을 때 뒤의 것에 `(2)`), 탭 위치가 음수인 탭 정의가 있습니다(유지).
- 구역 정의가 없이 온 구역, 문단이 없이 온 구역은 그대로 저장합니다 [추정: 한글이 이런 파일을 만드는 것은 보지 못함]. 있던 구역 정의를 지우면 거절합니다.

## 한글 ↔ 한자 바꾸기

### 자료 (`hanja/hanja.xz`, 약 880 KB)

- libhangul `data/hanja/hanja.txt`(커밋 7aa71a1, 파일 머리의 BSD 3-clause; 저장소의 COPYING은 라이브러리의 LGPL이고 이 파일은 자체 조건을 가짐)에서
  `tools/make_hanja_data.py`로 만듭니다. 조건 글은 `NOTICE`와 `hanja/LICENSE.txt`(휠·맥 앱·Windows 프로그램에 함께 들어감).
  같은 폴더의 `freq-*.txt`는 조건 표시가 없어 쓰지 않았고, Unihan은 필요가 없었습니다.
- 넣은 것: 모든 글자의 음, 훈(셋까지), KS X 1001 한자로만 된 2~4글자 낱말. 뺀 것: 5글자 이상, 한글이 섞였거나 KS 밖 글자인 낱말, 낱말의 뜻,
  두음 법칙 표기만 다른 겹친 항목(녀자, 비률).
- 자료의 낱말 순서는 쓰임과 맞지 않아(餘資가 女子보다 앞) 더 긴 낱말에 많이 쓰이는 것, 그다음 흔한 글자 순(글자 목록의 순서)으로 다시 정합니다.
  [추정] 실제 사용 빈도가 아니므로 첫 후보가 늘 가장 흔한 낱말은 아닙니다.

### 한자 → 한글 (`hanjalib.js`, `opendocs_hwp.hanja`: 같은 규칙, `tests/test_hanja.py`가 비교)

- 한자 연속을 왼쪽부터 가장 긴 낱말로 자릅니다. 낱말은 사전의 음(樂園 낙원, 音樂 음악), 남는 글자는 대표 음(낱말 안에서 가장 많이 읽는 음,
  몇 글자는 생성기에서 지정: 茶 차, 畫 화, 率 률, 暴 폭, 咽 인). 연속의 첫 글자에는 두음 법칙, 모음·ㄴ 뒤의 렬·률은 열·율, ㄷ·ㅈ 앞의 不은 부.
- 낱말 중간의 조각에는 두음 법칙을 붙이지 않지만 낱말의 첫머리에는 사전의 음을 씁니다(社會理念 사회이념). 띄어 쓰지 않은 합성어의 경계는
  사전에 있는 낱말로만 압니다.
- 호환 한자(U+F900..)는 통합 한자로 봅니다.

### 화면 (`js/hanja.js`)

- F9은 한글처럼 한자 바꾸기입니다. 전에 F9이던 필드 새로 고침은 Ctrl+F9(⌘F9)로 옮겼습니다. 조합 중 F9은 조합을 끝낸 뒤 엽니다.
  Windows의 한자 키(`HanjaMode`/`Lang2`)는 조합 중이 아닐 때만 받습니다. 조합 중에는 IME의 한자 후보 창이 맡습니다. [추정] 실제 Windows에서는 확인하지 못했습니다.
- 캐럿 앞 낱말: 캐럿 앞 한글 연속에서 가장 긴 낱말(같으면 캐럿에 가까운 것, 그래서 "학교에"는 학교), 없으면 마지막 글자.
  블록이면 낱말을 차례로(두 글자 이상의 낱말이 하나도 없으면 글자마다).
- 바꾸기는 `replaceInPara` + `commit`: 변경 추적 기록(`track.js`), 되돌리기가 그대로 따라옵니다. 지운 것으로 기록된 글은 다시 바꾸지 않습니다.
  덧말 형태는 덧말 개체(본말 漢字, 덧말 한자, 위, 50%)이고 글자 모양은 첫 글자의 것입니다.
- 자료는 처음 쓸 때 `GET /api/hanja`로 읽습니다(해석 약 0.3초). 고른 한자(낱말마다 6개, 낱말 200개)와 바꾸는 모양은 `localStorage`
  `opendocs-hwp.hanja`에 남고 문서에는 들어가지 않습니다. 문자표의 한자에는 훈음이 풍선말로 뜹니다.

## 맞춤법 검사 (F8, 도구 > 맞춤법 …)

문서의 글은 사용자의 컴퓨터를 벗어나지 않습니다. 화면(`js/spell.js`)이 문단의 글을 이 컴퓨터의 서버(`POST /api/spell`)에 보내고,
서버는 `opendocs_hwp.spell`(표준 라이브러리만)로 검사합니다.

### 브라우저의 맞춤법 검사를 쓰지 않는 까닭

- 편집기의 글은 SVG로 그리고 입력만 숨은 `textarea`가 받습니다. 브라우저 검사는 편집 칸의 글에만 밑줄을 긋고, 낱말이 맞는지 페이지의
  스크립트가 물어볼 API가 없습니다. 그래서 그린 글에는 쓸 수 없습니다(입력 칸의 `spellcheck`는 꺼 둡니다).
- Chrome의 "향상된 맞춤법 검사"는 입력한 글을 Google로 보냅니다(Chrome 설정의 설명). 기본 검사의 언어 목록에는 `ko`가 있지만
  (Chromium `spellcheck_common.cc`) 사용자의 설정과 운영체제에 따라 다릅니다.

### 자료를 고른 과정

- [관찰: LICENSE.md] Hunspell 한국어 사전(spellcheck-ko/hunspell-dict-ko 0.7.94): 만들어진 `ko.aff`·`ko.dic`은 **GPL-3.0**입니다
  (생성 코드와 일부 단어는 MPL/GPL/LGPL 3중, 단어 대부분은 CC BY-SA 4.0이지만 합친 결과물은 GPL-3). 펼치면 14 MB이고 NFD 자모와
  변환표 위에서 동작합니다. Apache-2.0으로 함께 내는 휠·앱·설치 프로그램에 넣기에는 맞지 않아 쓰지 않았습니다.
- [관찰: COPYING] mecab-ko-dic 2.1.1-20180720: **Apache-2.0**. 여기서 낱말의 표기만 뽑아(`tools/make_spell_data.py`) `spell/words.xz`(약
  1.1 MB)로 만듭니다. 고지는 `NOTICE`와 `spell/LICENSE.txt`. 사전은 형태소 분석용이라 어미·조사에 옛말과 사투리가 섞여 있어, 오타를
  가릴 것은 `_NO_ENDING`으로 뺍니다. 용언의 활용(불규칙, 시·었·겠, 준말)은 이 프로젝트의 규칙입니다.
- 국립국어원 우리말샘·표준국어대사전은 CC BY-SA 2.0 KR이지만 내려받으려면 로그인이 필요해 쓰지 않았습니다. 사용자가 사전 파일을 직접
  고르는 방식은 처음 쓸 때 아무것도 검사되지 않아 택하지 않았습니다.

### 검사하는 법 (`spell/__init__.py`, `spell/rules.py`)

- 규칙(`rules.py`): 옳은 말로는 쓰이지 않는 표기만(됬, 않되, 몇일, 어의없, 웬지, 설겆이, -ㄹ께, 일일히 …). 고칠 말은 규칙이 압니다.
  두 어절에 걸친 것(몇 일, 안 되요)도 잡습니다. 밑줄과 바꾸기는 어절 단위입니다.
- mecab-ko-dic은 실제 글을 읽으려고 만든 사전이라 틀린 표기(찌게, 컨텐츠, 메세지, 모자르다, 헛점 …)도 싣고 있습니다. 그런 표기는 `_SPELLINGS`(틀린 꼴과 바른 꼴, 약 130줄)가
  사전보다 먼저 잡습니다. 다른 뜻으로 옳은 말(일부로, 상치, 실증이, 가던지, 갈려고)은 넣지 않았습니다. 외래어는 외래어 표기법을 따릅니다(타겟 → 타깃).
- 나머지 어절은 읽히면 맞다고 봅니다: 명사(+접사, 합성어, 최대 다섯 조각) + 조사(받침에 맞는 것), 용언 어간의 활용형 + 어미(+조사),
  붙여 쓴 보조 용언, 명사 + 하다·되다 류, 이다, 부사·관형사, 인명, 수 + 단위. 어느 것도 아니면 "사전에 없는 말"입니다.
- 검사하지 않는 것: 띄어쓰기, 한 글자, 41자 이상, 영문·숫자·한자·○□ 등에 붙은 한글. 낱말은 맞지만 뜻이 틀린 것(낳다/낫다,
  로서/로써, 결제/결재)은 잡지 못합니다. 붙여 쓴 긴 법령 이름은 틀린 말로 표시됩니다.
- 제안: 규칙의 고칠 말, 아니면 받침·모음·첫소리 하나를 바꾸거나 글자를 빼고 넣고 맞바꾼 말 가운데 읽히는 것, 잘못 붙은 조사, 둘로 띄우기.
  20자를 넘는 말은 띄우기만.
- 요청의 크기: 문단 2,000개, 문단마다 50,000자, 합쳐 200,000자, 사용자 낱말 5,000개. 넘으면 400.

### 잰 것 (2026-12, Apple 실리콘)

| 글 | 어절 | 표시 | 비율 |
|---|---|---|---|
| 법률 4개(규칙을 다듬을 때 본 것) | 48,963 | 30 | 0.06% |
| 법률 8개(다듬을 때 보지 않은 것) | 151,182 | 124 | 0.08% |
| 따로 지은 공문·생활 글 | 186 | 0 | 0% |
| hwplib·hwpxlib 표본 | 28,647 | 2,197 (그 가운데 2,042는 시험용 낱말 하나의 반복) | 0.5% (그 낱말을 빼면) |

법률에서 표시된 것은 거의 띄어 쓰지 않은 법령 이름·위원회 이름(`…에관한법률`)입니다. 법률은 법제처 본문(저장소에 넣지 않음)입니다.
오타는 고른 60개(다듬을 때 봄) 가운데 58개를 표시하고 57개에 바른 말을 제안, 따로 지은 25개 가운데 21개 표시·20개 제안입니다. 빠진 것은
실제 낱말이 되는 오타(개체합니다)와 드문 명사로 읽히는 것(에산)입니다.
처음 검사할 때 자료를 읽는 데 약 0.15초, 메모리 약 60~100 MB, 검사는 100만 자에 약 2~3초. 브라우저에서 109쪽(17만 자) 문서를 다 검사하는 데
약 0.7초였고, 글자를 칠 때 걸리는 시간은 도우미를 켜나 끄나 같았습니다(약 7 ms).

### 화면 (`js/spell.js`)

- 밑줄은 쪽마다 선택 표시 층 아래의 `svg.spell-layer`에 보이는 쪽만 그립니다. 인쇄·PDF·저장·내보내기는 이 층을 읽지 않습니다.
- 마지막 변경 뒤 0.5초가 지나면 아직 검사하지 않은 문단을 보이는 쪽부터 나눠 보냅니다. 답은 문단의 글을 열쇠로 기억합니다. 고치는 중인
  문단은 검사하기 전까지 그대로인 낱말의 밑줄을 남깁니다. 방금 친 낱말(캐럿이 떠나기 전)은 표시하지 않습니다.
- F8(맞춤법 검사…): 캐럿부터 문서 끝, 다시 처음부터 캐럿까지 본문·표·글상자·머리말·각주·메모·바탕쪽을 살핍니다. 바꾸기·모두 바꾸기는
  되돌리기 한 번이고 글자 모양을 지키며, 변경 추적 중에는 삭제+삽입으로 남습니다. 지운 것으로 기록된 글은 검사하지 않습니다. 읽기 전용
  문서는 검사만 합니다.
- 도우미의 켬·끔과 사용자 사전은 `localStorage` `opendocs-hwp.spell`에 남습니다(문서에는 들어가지 않음).
- 창 나누기의 둘째 칸에는 밑줄이 보이지 않습니다.

### 유의어·낱말 사전 (아직 없음)

함께 낼 수 있는 자료를 찾지 못했습니다. mecab-ko-dic에는 뜻과 유의 관계가 없습니다. 우리말샘·표준국어대사전(CC BY-SA 2.0 KR)은
내려받으려면 로그인이 필요하고 수백 MB여서 함께 내려면 따로 결정할 일입니다. KorLex(부산대)는 재배포 조건을 확인하지 못했습니다
(Global WordNet Association 목록에는 열람 전용으로 되어 있음).

## 개체 복사·붙여넣기 (복사본의 식별자, 다른 문서 탭)

코드: `js/clone.js`(새 식별자와 클립보드 검증), `js/editconv.js`의 `pasteSource`(붙이기), `app/clone.py`(같은 문서의 사본), `app/clip.py`(다른 문서).

### 같은 문서
- 붙인 항목은 새 `tmp` 열쇠와 `copyOf`(원본 컨트롤의 서버 열쇠)를 가집니다. 저장할 때 서버가 모델로 다시 만들지 않고 **원본 요소(HWPX)·레코드(HWP 5.0)를 그대로 복사**해
  식별자만 바꾼 뒤, 파일에 원래 있던 컨트롤처럼 모델과의 차이만 적용합니다. 모델이 보여 주지 않는 속성(개체 설명문, 차트 XML의 모르는 요소 등)이 남고,
  복사한 뒤 원본을 고치거나 지워도 복사할 때의 내용이 붙습니다. 원본이 사라진 경우(문서를 다시 연 뒤 등)에는 모델로 새로 만듭니다(그림·OLE는 다시 올림).
- 새로 매기는 것: HWPX `id`·`instid`·`instId`·필드 `id`/`fieldid`와 `beginIDRef`, HWP 5.0 CTRL_HEADER의 개체 instance ID(공통 속성 36바이트 위치 [스펙 4.3.9 개체 공통 속성])와 필드 ID.
  함께 복사한 개체를 잇는 연결선은 사본을 가리키고, 상대를 함께 복사하지 않은 끝은 풉니다.
- 차트는 데이터(HWPX의 차트 파트·OLE 저장 영역, HWP의 BinData)도 따로 만듭니다. 표에 연결한 차트를 표와 함께 복사하면 사본 표를 따르고, 차트만 복사하면 원래 표를 계속 따릅니다.
  다른 문서에 붙이면 연결을 끊고 데이터만 남깁니다.
- 양식 개체 이름은 겹치지 않게 번호를 올립니다. 이름이 바뀐 라디오 단추는 선택을 풉니다(한 묶음에 선택은 하나). 책갈피·찾아보기 표시·메모는 복사하지 않습니다.
- 잘라낸 것을 붙일 때 원본이 문서에 없으면 **이동**(식별자 유지, 변경 추적 중의 이동도 종전 그대로)이고, 두 번째부터는 복사입니다.
  개체를 골라 둔 채 붙이면 고른 개체를 덮지 않고 그 뒤에 넣습니다 [추정: 한글의 동작은 확인하지 않음].
- 붙일 수 없는 자리: 머리말·꼬리말·각주·미주·바탕쪽 안의 각주·미주, 숨은 설명 안의 숨은 설명, 30단계 넘게 겹친 표·글상자. 메시지를 보이고 아무것도 바꾸지 않습니다.
  글상자 안의 각주는 편집기의 각주 넣기가 허용하는 대로 둡니다 [추정].

### 다른 문서 탭
- 복사할 때 `POST /api/doc/<id>/clip`으로 조각과 정의 목록을 서버에 두고(그림·동영상·OLE 바이트를 그때 읽으므로 원본 탭을 닫아도 됨), 클립보드에는 무작위 이름만 싣습니다.
  붙일 때 `POST /api/doc/<id>/paste`가 문서 끼워 넣기의 변환기(`insertfile.py`)로 모양·스타일·테두리·번호 매기기를 이 문서에 맞추고 옮기지 못한 것을 알립니다.
  최대 8개, 합계 128MB이며 서버를 다시 켜면 없어집니다(그때는 글·HTML로 붙이고 알림). 배포용(복사 제한) 문서에서는 만들지 않습니다.
- 모델로 다시 만들기 때문에 모델에 없는 속성은 옮기지 않습니다(차트는 편집기가 다루는 속성만, 그림·OLE를 담은 묶음과 도형의 그림 채우기 등은 문서 끼워 넣기와 같이 보고).

### 클립보드 검증
- 편집기 형식(`application/x-opendocs`)은 어느 웹 페이지든 실을 수 있어 `parseClip`이 구조·크기(20MB)·깊이를 검사합니다. 같은 문서 붙이기는 `doc`과 열 때마다 새로 정하는 `origin`이
  모두 맞아야 하고, 서버는 `copyOf`를 자기 등록부의 열쇠로만 찾으며 종류가 맞지 않으면 쓰지 않습니다. 다른 문서 붙이기는 서버에 있는 이름만 씁니다.
- 시험: `tests/test_editor_clone.py`(서버), `tests/test_editor_paste_e2e.py`(Chrome, HWPX·HWP). [관찰] 한글 뷰어에서의 확인 전입니다.
