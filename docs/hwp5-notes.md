# HWP 5.0 구현 노트

공개 문서 「한글 문서 파일 형식 5.0」(revision 1.3, 2018-11)을 기준으로 하고, 문서와 실제 파일이 다른 곳은
한글이 저장한 파일(hwplib 시험 파일 43개, 5.0.2.2~5.1.0.1)에서 관찰한 대로 따랐습니다. 표 번호는 위 문서 기준입니다.
스펙 PDF는 저장소에 넣지 않습니다([한컴 다운로드 센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)).

## 복합 파일(CFB)

- 표준 라이브러리에 CFB 쓰기가 없고 olefile은 같은 길이 덮어쓰기만 되므로 MS-CFB 공개 명세로 직접 구현했습니다(`hwp5/cfb.py`).
- 쓰기는 항상 버전 3(512바이트 섹터, 64바이트 미니 섹터, 미니 스트림 기준 4096바이트)으로 합니다. 한글 파일도 이 형식입니다.
- 디렉터리 형제 노드는 이름 규칙(UTF-16 길이 → 대문자 변환 코드 순)으로 정렬한 균형 이진 트리로 만들고 모두 검은색으로 둡니다
  (MS-CFB §2.6.4가 허용). 한글 뷰어가 이 방식으로 다시 쓴 파일을 그대로 엽니다.
- 섹터 배치: FAT → DIFAT → 디렉터리 → 미니 FAT → 미니 스트림 → 큰 스트림. FAT 섹터 수는 자기 자신을 포함해야 해서
  고정점 반복으로 구합니다.
- 버전 3 파일의 스트림 크기 상위 32비트는 쓰레기 값일 수 있어(명세 언급) 읽을 때 무시합니다.
- 43개 시험 파일 모두 읽기 → 쓰기 → olefile로 다시 읽기에서 스트림 내용이 같았습니다.

## 스트림과 레코드

- FileHeader 256바이트: 서명 32바이트, 버전 DWORD(0xMMnnPPrr), 속성 DWORD(bit0 압축, bit1 암호, bit2 배포용, bit4 DRM ...).
- 압축 스트림은 zlib 헤더가 없는 raw deflate(wbits −15)입니다. 저장할 때 압축 수준은 9를 씁니다.
- 레코드 헤더: 태그 10비트, 레벨 10비트, 크기 12비트. 크기가 0xFFF면 DWORD 크기가 뒤따릅니다.
  한글은 4095바이트 미만인 레코드에도 확장 크기를 쓰는 경우가 있어서 그 표시를 보존합니다(바이트 동일 재기록).
- 84개 스트림(DocInfo·본문) 모두 레코드 분해 → 재조립이 바이트 단위로 같았습니다.

## 문단

- `PARA_HEADER`(5.0.3.2 이상 24바이트): `nchars`(bit31 = 목록의 마지막 문단), 컨트롤 마스크, 문단 모양, 스타일,
  나누기 종류, 글자 모양 수, 범위 태그 수, 줄 배치 수, 인스턴스 id, 변경 추적 2바이트.
- 자식(레벨 +1): `PARA_TEXT`(글자가 문단 끝 하나뿐이면 **없음**), `PARA_CHAR_SHAPE`(위치·id 쌍, 첫 위치 0),
  `PARA_LINE_SEG`(줄마다 36바이트), `PARA_RANGE_TAG`, 그리고 확장 컨트롤마다 `CTRL_HEADER` 하나(본문 순서대로).
- 글자 단위는 WCHAR. 컨트롤 문자(표 6): 1칸짜리 {0, 10, 13, 24~31}, 인라인 8칸 {4~9, 19, 20}(9 = 탭),
  확장 8칸 {1~3, 11, 12, 14~18, 21~23}. 8칸 컨트롤은 코드, 정보 6칸(확장은 앞 4바이트가 뒤집힌 컨트롤 id), 코드.
- 컨트롤 마스크는 본문에 있는 컨트롤 코드마다 `1 << code`를 세운 값인데, **설명되지 않는 비트가 붙는 경우가 있습니다**.
  0x800(코드 11)이 표 셀 문단, 표 뒤 문단 등에서 본문에 코드 11이 없어도 켜져 있습니다(문단 666개 중 114개).
  그래서 편집할 때는 편집 전후 본문에 있던/생긴 코드의 비트만 바꾸고 나머지 비트는 그대로 둡니다.
- 문단 목록: 컨트롤 안의 문단 목록(셀, 캡션, 머리말, 각주, 글상자)은 `LIST_HEADER` 뒤에 **같은 레벨**의 `PARA_HEADER`가 옵니다.
  `LIST_HEADER`의 문단 수는 명세상 INT16이지만 한글은 4바이트로 채워 쓰고, 셀 속성은 8바이트 뒤(열, 행, 열 병합, 행 병합 ...)에 옵니다.
- 표 캡션도 `LIST_HEADER`이며 `TABLE` 레코드 **앞**에 옵니다. 셀은 `TABLE` 뒤의 `LIST_HEADER`만 셉니다.

## 편집 규칙

- 바꾸기와 글자 설정은 토큰(글자 하나 또는 8칸 컨트롤 하나) 단위로 하고, 컨트롤은 넘지 않습니다.
  탭과 줄바꿈은 본문 글자로 다룹니다(`\t` ↔ 탭 컨트롤 9, `\n` ↔ 10).
- 글자 모양 위치는 바뀐 구간 뒤로 길이 차이만큼 옮기고, 구간 안에서 시작하던 모양은 구간 끝으로 모읍니다.
  앞 모양과 같은 모양이 이어지면 합칩니다.
- 줄 배치(`PARA_LINE_SEG`): 수정한 문단은 첫 줄 값으로 한 줄만 남기고 글자 위치를 0으로 둡니다.
  macOS 한글 뷰어는 그대로 두기·지우기·한 줄 초기화 세 방식 모두 다시 배치해 정상으로 보였고,
  구조가 한글 출력과 가장 가까운 한 줄 초기화를 기본으로 정했습니다(Windows 한글 확인 필요).
- 레코드 삭제는 **객체 동일성**으로 합니다. 같은 내용의 줄 배치·글자 모양 레코드가 흔해서
  `list.remove`(같음 비교)로 지우면 다른 문단의 레코드가 지워집니다(검증기가 잡아 낸 버그).
- 문단 추가: 앞 문단의 문단 모양·스타일, 그리고 앞 문단 **마지막 글자**의 글자 모양을 씁니다. 앞 문단에 글자가 없으면
  스타일의 글자 모양을 씁니다(빈 문단의 모양은 화면에 안 보이고 누름틀 안내문의 빨간 기울임처럼 엉뚱한 경우가 많음).
  목록 마지막 표시(bit31)와 `LIST_HEADER` 문단 수를 함께 고칩니다.
- 문단 삭제: 구역 정의(`secd`)를 가진 첫 문단과 목록의 유일한 문단은 지우지 않습니다.
- 미리보기 텍스트(`PrvText`, UTF-16LE)는 본문이 바뀌면 다시 씁니다. 미리보기 이미지는 그대로 둡니다.

## 누름틀

- 본문: 필드 시작(확장 컨트롤 3, id `%clk`) … 필드 끝(인라인 컨트롤 4). 여러 문단에 걸칠 수 있습니다.
- `CTRL_HEADER %clk`: 속성 DWORD, 기타 속성 BYTE, 명령 문자열(`Clickhere:set:66:Direction:wstring:23:안내문 HelpState:...`),
  id DWORD. 이름은 자식 `CTRL_DATA`의 파라미터 셋(항목 id 0x4000, 형식 1 = BSTR)에 있습니다.
- 속성 bit15는 "내용이 수정됨"입니다. 0이면 필드 사이 글자는 안내문이고 빨간 기울임 글자 모양을 씁니다.
  채울 때는 필드 앞 글자 모양을 쓰고 bit15를 켭니다(HWPX `dirty="1"`과 같은 의미).
- 여러 문단에 걸친 누름틀은 읽기만 되고, 채우려 하면 `ValueError`를 냅니다.

## 검증기

`hwp5/validate.py`의 검사 항목은 한글 파일 43개에서 모두 성립하는 것만 넣었습니다(배포용 1개는 내용 검사 생략):
DocInfo `ID_MAPPINGS` 개수(글꼴은 7개 언어 합), 문단별 `nchars`와 `PARA_TEXT` 길이, 글자 모양·줄 배치·범위 태그 개수,
글자 모양 위치 증가, 확장 컨트롤 수 = `CTRL_HEADER` 수, 모양·스타일 id 범위, 문단 목록의 마지막 표시와 문단 수.

## 새 문서 쓰기(`hwp5/writer.py`)

`HwpxDocument`가 만든 `header.xml`·`sectionN.xml`을 요소마다 레코드로 옮깁니다. OWPML이 HWP 5.0 레코드의
XML 표현이라 대부분 1:1로 대응합니다. 모르는 요소는 버리지 않고 `HwpError`를 냅니다.
아래 값은 모두 한글 뷰어(macOS)에서 열어 표시를 확인했습니다.

### 파일과 DocInfo

- 스트림은 `FileHeader`, `DocInfo`, `BodyText/SectionN`, 그림이 있으면 `BinData/BIN0001.png`(압축), `PrvText`를 씁니다(문서 정보·스크립트·문서 이력이 있으면 그 스트림도).
  한글 뷰어는 앞의 세 개만 있어도 엽니다(요약 정보·미리보기 이미지·스크립트는 없어도 됨).
- 출력 버전은 5.1.0.1(현재 한글). 이 버전의 크기: `PARA_SHAPE` 58바이트(끝에 수준 UINT32, 10수준 개요용),
  `CHAR_SHAPE` 74바이트(72 + 0 두 바이트), `BULLET` 25바이트, `NUMBERING`은 7수준 → 시작 번호 → 7수준 시작값 →
  8~10수준 → 그 시작값 순서.
- 레벨: `DOCUMENT_PROPERTIES`·`ID_MAPPINGS`·`COMPATIBLE_DOCUMENT`는 0, 나머지는 1(`LAYOUT_COMPATIBILITY`도 1).
- `BORDER_FILL`의 네 변과 대각선은 변마다 (종류 1, 굵기 1, 색 4)가 **번갈아** 옵니다(명세 표 23은 종류 배열 → 굵기 배열 → 색 배열).
  명세대로 쓰면 표의 가로 선이 사라졌습니다. 테두리 종류는 0이 "없음", 1이 실선입니다.
- 실제 파일 기준 값: 개체 배치 `textWrap`은 0 어울림, 1 자리 차지, 2 글 뒤로, 3 글 앞으로.
  표 쪽 나눔은 0 나누지 않음, 1 표 단위, 2 셀 단위(한글 기본값). 용지 방향 `WIDELY` = 0, `NARROWLY` = 1.
  개요 문단 모양의 번호 참조는 0이고, 번호·글머리표 id는 1부터.
- `BIN_DATA`: 속성 1(포함), id(1부터), 확장자 WSTR.

### 본문

- 줄 배치(`PARA_LINE_SEG`)는 문단마다 한 줄짜리 기본값만 넣습니다. 한글이 열 때 다시 배치합니다.
- 구역 정의 문단은 나누기 종류 3(구역 + 다단)입니다. `secd` 데이터는 0으로 채워 47바이트로 씁니다(시험 파일 42개 중 14개가 47바이트, 나머지는 38바이트).
- [관찰: 한글 뷰어] 47바이트 `secd`의 30–37번째 바이트(0부터)는 0이어야 합니다. 값이 있으면 뷰어가 파일을 열지 않습니다. 39–46번째 바이트는 보이는 영향이 없었습니다.
- [관찰: 한글 뷰어] `secd` 속성 bit 16–18(텍스트 방향)이 1·2·4·7이어도, 다른 알 수 없는 속성 비트를 함께 켜도 구역은 가로로 보입니다. 세로쓰기 구역은 규격대로 적고 변환 경고와 저장 알림으로 알립니다.
- 셀 `LIST_HEADER`: 문단 수(4바이트로 채움), 속성, 열·행·열 병합·행 병합, 폭·높이, 여백 4개, 테두리/배경 id,
  텍스트 폭, 0 9바이트(모두 47바이트).

### 그림

- 본문 확장 컨트롤 11(`gso `). 레코드: `CTRL_HEADER gso `(레벨 +0, 개체 공통 속성) → `SHAPE_COMPONENT`(+1) →
  `SHAPE_COMPONENT_PICTURE`(+2).
- `SHAPE_COMPONENT`는 최상위 개체라 컨트롤 id `$pic`을 두 번 씁니다. 크기 196바이트(변환 행렬 1벌).
  뒤집기 필드에는 한글 그림마다 0x24080000이 켜져 있어 그대로 씁니다(다른 도형은 0x80000).
- 개체 공통 속성의 폭·높이는 그림 크기 + 안쪽 여백입니다.
- `SHAPE_COMPONENT_PICTURE`: 테두리(색, 굵기, 속성), 이미지 사각형 **점 네 개(x, y 쌍)**(명세는 x 배열 → y 배열),
  자르기(왼, 위, 오른, 아래 — 원본 이미지 크기 단위), 안쪽 여백, 밝기·명암·효과·BinData id, 테두리 투명도,
  인스턴스 id, 그림 효과, 원본 이미지 크기(폭, 높이). 효과가 없으면 90바이트로 한글과 같습니다.
- 그림 효과: 플래그(bit0 그림자, bit1 네온, bit2 부드러운 가장자리, bit3 반사) 뒤에 그 순서로 이어집니다.
  반사는 56바이트(명세는 53). 효과 색은 종류(0 = RGB), **0x00rrggbb**(명세대로; COLORREF 순서로 쓰면 금색 네온이
  파랗게 보임), 색 효과 수, (종류 + 500, 값)… 색 효과 종류는 명세 표 115 값에 500을 더해 저장합니다(SAT_MOD 16 → 516).
  네 효과를 모두 쓴 레코드는 한글과 같은 234바이트입니다.

### 머리말·꼬리말, 쪽 번호, 각주·미주

- 머리말/꼬리말(확장 컨트롤 16): `CTRL_HEADER head/foot` = 적용 쪽(0 양쪽, 1 짝수, 2 홀수 — 뷰어에서 확인), 일련번호(종류별 1부터).
  명세 표 140의 텍스트 영역 폭·높이와 참조 바이트는 `LIST_HEADER` 쪽에 있고, 그 뒤에 0 16바이트가 붙어 34바이트입니다.
- 각주/미주(확장 컨트롤 17): `CTRL_HEADER fn  /en  ` = 번호, 앞·뒤 장식 문자, 번호 모양, 인스턴스 id(20바이트).
  `LIST_HEADER`는 속성 뒤 0 8바이트(16바이트).
- 자동 번호(확장 컨트롤 18, `atno`): 속성(번호 종류 bit0~3, 모양 bit4~11, 위 첨자 bit12), 번호, 사용자 기호, 앞·뒤 장식.
- 쪽 번호 위치(확장 컨트롤 21, `pgnp`): 속성(모양 bit0~7, 위치 bit8~11), 사용자 기호, 앞·뒤 장식, 줄표 문자.
  `sideChar="-"`를 마지막 칸에 넣으면 "- 1 -"로 표시됩니다.

### 필드, 책갈피, 작은 컨트롤

- 필드 시작(확장 컨트롤 3, id는 `%clk` `%hlk` `%bmk` `%unk` ... 형식): `CTRL_HEADER` = id, 속성 u32(bit0 수정 가능, bit15 내용 수정됨 = HWPX `dirty`),
  기타 속성 u8(HWPX `Prop`; 누름틀 9), command(WORD 길이 + WCHAR, HWPX `Command` 그대로), 인스턴스 id u32, **0 u32 한 개**(명세 15 + 2len보다 4바이트 큼).
  이름은 자식 `CTRL_DATA`: 파라미터 셋 id 0x021B, 개수 1, 0, 항목 0x4000, 형식 1(문자열), 길이, 글자. 이름이 없으면 `CTRL_DATA`도 없습니다.
- 필드 끝(인라인 컨트롤 4): 정보 12바이트 = 필드 id의 앞 3글자 + **기타 속성 바이트**, DWORD 1 또는 0, 0 DWORD.
  [관찰] DWORD는 속성에 bit0이나 bit15가 있으면 1(누름틀 모두, `%unk`), 속성 0인 `%smr`은 0이었습니다. 명세에는 없는 값입니다.
- 누름틀 command: `Clickhere:set:N:Direction:wstring:L:안내문 HelpState:wstring:L2:도움말 ` + 공백 하나(N은 안쪽 내용 길이). HWPX에 `Command`가 없으면 `Direction`/`HelpState`로 만듭니다.
- 하이퍼링크(`%hlk`), 날짜 등 나머지 종류는 id만 다르고 같은 레코드입니다. [미확인] 하이퍼링크 파일은 시험 파일에 없어 command를 HWPX 문자열 그대로(`http\://...;1;0;0;`) 씁니다.
- 책갈피(확장 22, `bokm`): `CTRL_HEADER` 4바이트 + `CTRL_DATA`(이름, 위와 같은 파라미터 셋). 찾아보기 표식(`idxm`): id + WSTR 두 개(시험 파일은 20바이트로 뒤 dummy 없음).
- 숨은 설명(확장 15, `tcmt`): `CTRL_HEADER` 4바이트 + `LIST_HEADER` 16바이트(각주와 같은 8바이트 덧붙임) + 문단.
- 새 번호(21, `nwno`) id + 속성 u32(종류 bit0~3) + 번호 u16 = 10바이트. 감추기(`pghd`) id + u32 = 8바이트(명세는 2바이트라 했지만 4바이트이고,
  bit0 머리말, 1 꼬리말, 2 바탕쪽, 3 테두리, 4 배경, 5 쪽 번호). 홀짝 조정(`pgct`) id + u32.
- 덧말(23, `tdut`): 본말 WSTR, 덧말 WSTR, 위치(0 위, 1 아래, 2 가운데), 크기 비율, 옵션, 스타일 번호, 정렬(표 6 값) u32 다섯 개.
  글자 겹침(`tcps`): 글자 WSTR, 테두리 u8, 안쪽 글자 크기 i8, 펼침 u8, 글자 모양 수 u8, 글자 모양 id u32 배열(HWPX `4294967295`는 그대로).
- 형광펜(`markpenBegin/End`)은 글자 속 컨트롤이 아니라 `PARA_RANGE_TAG`(줄 배치 뒤)입니다: 시작, 끝, 종류 << 24 | 데이터. 종류 2 = 형광펜, 데이터 = 색(COLORREF).
  헤더의 범위 태그 수도 맞춥니다. 닫지 않은 형광펜은 문단 끝에서 닫습니다. `titleMark`는 인라인 컨트롤 8(정보 12바이트 0)이고 정보 칸의 뜻은 [미확인]입니다.

### 한글이 쓴 HWPX를 HWP 5.0으로 옮길 때 만나는 값 (issue #6 주변, hwpxlib error_* 샘플)

- [관찰] `hp:markpenBegin/End`는 `hp:t` 안뿐 아니라 `hp:run` 바로 아래(표·필드를 감쌀 때)에도 있습니다. 둘 다 같은 범위 태그가 됩니다.
- [관찰: 한글 뷰어] `outlineShapeIDRef="0"`과 문단 머리 `NUMBER idRef="0"`은 파일에 정의가 없는 한글의 내장 번호(1. / 1.1. / 1.1.1. …)이고, 둘은 번호를 이어서 셉니다.
  HWP에도 0을 쓰면 같게 보입니다(개요 문단 머리의 idRef는 늘 0이고 구역의 번호를 따릅니다).
- [관찰] 음수는 부호 없는 32비트(`4294967295` = -1, `4294964867` = -2429)로도 적힙니다. 위치·점·회전 중심은 그렇게 읽습니다.
  셀 여백 -1(`hasMargin="0"` 셀)은 16비트 칸에 표의 안쪽 여백을 씁니다(화면은 같음) [추정: 한글이 HWP에 쓰는 값은 모름].
  스타일 `langID`는 부호 없는 16비트로 씁니다(44284 같은 값이 있음). 칸을 넘는 값은 저장을 거절합니다.
- HWP 5.0의 문단 목록에는 문단이 하나는 있어야 해, 문단 없는 `hp:subList`에는 빈 문단 하나를 씁니다. 구역 정의(`hp:secPr`)로 시작하지 않는 구역은 거절합니다.
- [관찰] 한글은 `Custom/bibliography.xml` 같은 XML도 spine에 넣습니다. 구역은 `sectionN.xml`이거나 뿌리가 `hs:sec`인 부분만입니다.
- [관찰: hwpxlib SimpleTextArt] 글맵시 `fontStyle`은 글꼴의 스타일 이름("진하게")이고 그대로 문자열로 씁니다. HWPX의 `␍␊`(U+240D U+240A)는 레코드에서
  CR LF로 씁니다 [관찰: 한글 뷰어에서 두 줄로, 원본 HWPX와 같게 보임].
- 마지막 쪽·임의 쪽 바탕쪽은 HWP 5.0에서의 위치를 몰라 저장을 거절합니다.

#### 작은 설정 (issue #4)

- 옮기는 것: 캐럿 위치(`settings.xml` `CaretPosition` ↔ `DOCUMENT_PROPERTIES`의 리스트·문단·글자 위치 [스펙 표 14]), `hp:pos@holdAnchorAndSO` ↔ 개체 공통
  속성의 '쪽 나눔 방지' [스펙 표 69, 이름 대응은 추정], 숫자로 적은 메모 선 굵기(`memoPr@lineWidth="3"`).
- HWP 5.0 안의 위치를 몰라 기본값이 아닐 때만 알리는 것: 금칙 문자(`forbiddenWordList`; 빈칸만 있으면 조용), 인쇄 설정(`PrintInfo`), 스타일 `lockForm`,
  표 `noAdjust`·`hp:label`, 탭의 채움 모양·종류(`hp:tab@leader/type`; 탭 정의의 채움은 옮김), 테두리 `breakCellSeparateLine`, 연결 문서 `linkinfo@path`,
  변경 추적 암호, 개체 `lock`·`dropcapstyle`·`parameterset`, 구역의 `memoShapeIDRef`(2 이상이고 메모가 있을 때).
- 알리지 않는 것: 미리보기 그림(`Preview/PrvImage`, 편집 뒤에는 낡은 그림이 되므로 쓰지 않음), 번호 문단 머리의 `checkable`(화면에 나타나지 않음).

### 그리기 개체, 수식, 캡션

- 구조: `CTRL_HEADER gso `(개체 공통) → [캡션 `LIST_HEADER` + 문단] → `SHAPE_COMPONENT` → [`CTRL_DATA` 6바이트(사각형만)] → [글상자 `LIST_HEADER` + 문단] → 모양별 레코드.
  묶음(`$con`)은 `SHAPE_COMPONENT` 밑에 자식 `SHAPE_COMPONENT`(레벨 +1, 컨트롤 id 한 번)와 그 모양 레코드를 둡니다. 자식은 공통 속성이 없습니다.
- `SHAPE_COMPONENT`: 앞 196바이트는 그림과 같고(변환 행렬 한 벌; 묶음 안 개체는 두 벌), 뒤는 선(color u32, 굵기 i32, 속성 u32, 외곽선 u8 = 13바이트),
  채우기, 그림자 22바이트(종류, 색, 오프셋 x·y, 0 여섯 바이트)입니다. 묶음은 선·채우기 대신 자식 수 u16, 자식 컨트롤 id들, 0 u32(= 14바이트 / 자식 3개면 18).
  선 속성 하위 6비트는 테두리와 같은 표(0 없음, 1 실선), bit6 끝 모양(1 flat), 화살표 모양·크기, bit30·31 화살표 채움. 한글 기본 선은 0xD1000041.
- 뒤집기 필드 bit19는 모든 도형에 켜져 있고(그림은 0x24080000), 글상자 글이 있으면 bit24도 켜집니다.
- 채우기(표 28): 종류 u32, 단색 12바이트, 그러데이션(유형 u8, 각도·중심 x·y·번짐·색 수 각 i32 [관찰: 한글이 저장한 basic_etc.hwp; 스펙 표 28은 각 i16] / 색이 둘보다 많으면 위치 i32 배열 / 색 u32 배열),
  그림 6바이트(방식, 밝기, 대비, 효과, BinData id), 추가 크기 u32(그러데이션이면 1과 번짐 중심 1바이트), 채우기 종류마다 투명도 1바이트. 채우기 없음은 u32 두 개(0, 0).
  `DocInfo`의 테두리/배경 채우기도 같은 함수를 씁니다. 그러데이션의 색 위치는 HWPX에 없어 고르게 나눕니다.
- 모양별 레코드(좌표는 개체 자신의 크기 기준): 선 = 시작·끝 + u32(`isReverseHV`) 20바이트, 사각형 = 곡률 u8 + (x, y) 네 쌍 33바이트(명세의 x 배열, y 배열이 아님),
  타원 = 속성(bit0 구간 재계산, bit1 호, bit2~9 호 종류) + 중심, 제1축, 제2축 + 시작1·끝1·시작2·끝2 = 60바이트, **호는 종류 u8 + 중심·축1·축2 = 25바이트**(명세는 28),
  다각형 = 점 수 **i32** + (x, y) 쌍, 곡선 = 점 수 i32 + (x, y) 쌍 + (점 수 − 1)개 선분 종류(0 직선, 1 곡선) + 0 네 바이트.
- 글상자 글 `LIST_HEADER` 33바이트: 8바이트 목록 헤더, 여백 u16 네 개, 글 폭 u32, 글상자 연결 u32 둘, 양식 모드 편집 i32(`editable`), 이름(아래 "셀·글상자 이름"). HWPX `lastWidth`가 글 폭.
  - [관찰: 한글 뷰어] 연결: 20바이트 자리 = 상자 자신의 번호(`linkListIDRef`), 24바이트 자리 = 다음 상자의 번호(`linkListNextIDRef`), 연결이 없으면 둘 다 0. 뒤의 5바이트(28..32)는 연결과 무관합니다(편집 i32와 이름 표시 바이트, [참조 구현: hwplib]).
- 수식(`eqed`): `CTRL_HEADER`는 개체 공통(번호 종류 3), 캡션이 있으면 그 뒤에 `EQEDIT`: 속성 u32(bit0 줄 단위), WSTR 스크립트, 글자 크기 u32(`baseUnit`),
  색 u32, 기준선 i16, **0 WORD**, 버전 WSTR, 글꼴 WSTR(명세 표 105에는 WORD와 길이가 없음). 시험 파일은 글꼴이 빈 문자열이고 HWPX 값(`HYhwpEQ`)을 씁니다.
- 캡션 `LIST_HEADER` 30바이트: 8바이트 목록 헤더, 속성 u32(bit0~1 왼·오·위·아래, bit2 폭 전체), 캡션 폭 u32, 간격 u16, 글 폭 u32, 0 8바이트. 표·그림·도형·수식 모두 `CTRL_HEADER` 바로 뒤.
- 그림 테두리: `SHAPE_COMPONENT_PICTURE` 앞의 (색, 굵기 i32, 선 속성)을 HWPX `lineShape`로 채우고, 끝의 투명도 바이트는 `lineShape alpha`입니다(테두리가 있을 때). 테두리가 없는 그림은 이 바이트에 그림 자체의 투명도(`hc:img@alpha`)를 담습니다 [추정, editor-notes.md "그림 속성"].

### 옮기지 못하는 것과 확인하지 못한 것

셀 영역(`hp:cellzone`)은 `TABLE` 레코드의 영역 수와
(시작 행, 시작 열, 끝 행, 끝 열, 테두리/배경) u16 다섯 개로 씁니다. 스펙 표 79에는 열이 먼저라고 되어 있지만 한글 뷰어는 행을 먼저 읽습니다 [관찰: 2026-12-26, 비대칭 영역으로 확인]. 문서 정보는 `\005HwpSummaryInformation`에 씁니다(속성 id는 app/docinfo.py).
변경 추적·연결선·글맵시·그림자는 옮기지만(아래 절) 샘플이 없어 배치는 [추정]이고, 화살표 모양(NORMAL 외)과 글자 겹침 테두리의 이름 순서는 hwplib 기준이라 한글에서 확인하지 못했습니다.

### 셀·글상자 이름, 문서 스크립트, 글꼴 정보

- [관찰: hwplib setting-celltext-by-field.hwp, inserting_image_cell.hwp] 셀 `LIST_HEADER`의 글 폭 뒤(오프셋 38)와 글상자 `LIST_HEADER`의 오프셋 32는 이름이 없으면 0 한 바이트,
  있으면 `0xFF` + 파라미터 셋(ID 0x021B, 항목 0x4000 문자열)입니다. 셀은 뒤에 0 8바이트가 옵니다. `hp:tc@name`, `hp:drawText@name`을 양방향으로 옮깁니다. 글상자의 `editable`은 이름 앞 i32입니다(hwplib의 필드 순서).
- [스펙: 표 8, 9] 스크립트는 `Scripts/DefaultJScript`(머리, 소스, Pre, Post 각각 DWORD 길이 + UTF-16LE, 끝 -1)와 `Scripts/JScriptVersion`(HIGH 1, LOW 0)이고, 압축 문서에서는 deflate입니다. FileHeader bit 3(스크립트 저장)을 켭니다.
  [관찰: hwpxlib 샘플] HWPX는 `Scripts/headerScripts.js`, `sourceScripts.js`(UTF-16LE, BOM 없음, media-type `application/x-javascript ;charset=utf-16`, manifest와 spine)입니다. [추정] Pre/Post는 `preScripts.js`/`postScripts.js`로 씁니다.
  한글이 모든 문서에 넣는 빈 스크립트(머리의 두 `var` 줄, 빈 `OnDocument_New`)는 없는 것으로 보고 옮기지 않으며 알리지도 않습니다. 배포용 문서의 스크립트 스트림은 본문처럼 암호화되어 있어 풀어서 읽습니다 [관찰: distribution.hwp]. 스크립트는 자료로만 옮기고 실행하지 않습니다.
- [스펙: 표 19] `FACE_NAME`의 대체 글꼴(0x80)과 글꼴 유형 정보(0x40)를 씁니다. HWPX에 없는 세리프 유형 바이트는 0입니다.

### 저장 위치를 몰라 알리기만 하는 것

HWPX → HWP에서 다음은 쓰지 않고 `warnings`에 개수를 알립니다. 근거가 될 공개 배치나 샘플이 없어 추측해서 쓰지 않습니다(틀리면 한글이 파일 전체를 거부할 수 있음).

- 개체 하이퍼링크(`href`). 스펙 4.3.8은 `CTRL_DATA`에 하이퍼링크 정보를 둔다고만 하고 항목 ID가 없습니다.
- 구역의 줄 번호 설정(`hp:lineNumberShape`, `showLineNumber`). 표 129·130에 없고, hwplib도 `secd`의 해당 비트·남는 바이트를 해석하지 않으며, 샘플의 `secd` 남는 바이트는 모두 0입니다. 문단 모양의 "줄 번호에서 제외"(`suppressLineNumbers`)는 `PARA_SHAPE` 속성2 bit 6으로 옮깁니다 [참조 구현: hwplib].
- 한글 문서 이력(`DocHistory`), 메모 답글 연결(`memoExtended.xml`), 참고 문헌(`Custom/bibliography.xml`), 프레젠테이션 설정(`hp:presentation`), 값이 있는 메타태그(`metaTag`).

### OLE 개체와 차트

- [관찰: 한글 뷰어] 편집기가 만든 OLE 개체는 HWPX·HWP 모두 열리고, `\x02OlePres000`의 WMF·EMF는 그려지며 DIB는 빈자리, 스트림이 없으면 X 표시 회색 상자입니다. 루트 CLSID가 없어도 그림은 같습니다.
- 편집기가 만드는 OLE 항목 [관찰: basic_ole.hwp와 같은 배치]: `\x01Ole`는 20바이트(버전 0x02000001, 나머지 0), `\x01CompObj`는 머리 28바이트 + 사용자 형식, 클립 형식 없음(0), ProgID, `0x71B239F4`와 0 셋, `\x02OlePres000`는 아래 머리 뒤 WMF. `\x01Ole10Native`의 Package 배치(전체 크기, 2, 이름, 원본 경로, 0, 3, 임시 경로, 데이터, UTF-16 이름 셋)는 공개 문서가 없어 알려진 분석에 따른 것입니다 [추정]. 자세한 것은 `editor-notes.md`의 "OLE 개체 넣기".

- [스펙] 개체 `CTRL_HEADER 'gso '` 아래 `SHAPE_COMPONENT`(ID `$ole`) + `SHAPE_COMPONENT_OLE`. [관찰: basic_ole.hwp, basic_차트.hwp] 레코드는 속성 u32(그리기 모양 0~7비트, 모니커 8비트, 기준선 9~15비트, 종류 16~21비트: 0 알 수 없음·1 포함·2 연결·3 정적·4 수식), 크기 확장 i32 x2, BinData 번호 u16(오프셋 12), 테두리(색 u32, 굵기 i32, 선 속성 u32). 실제 차트는 종류 0, 크기 7200x7200이었습니다.
- DocInfo `BIN_DATA`는 속성 0x0002(STORAGE) + 저장소 번호 u16 + 확장자 "OLE"(WSTR) [관찰]. 본문은 `BinData/BIN%04X.OLE`이고 머리 플래그가 압축이면 deflate입니다.
- OLE 본문은 4바이트 크기 + 복합 파일(CFB)이며, HWPX의 `BinData/oleN.ole`과 바이트가 같습니다 [관찰].
- 복합 파일 안: `\x01CompObj`(클래스 이름·ProgID), `\x02OlePres000`(머리 `ffffffff, 클립 형식(3 METAFILEPICT·8 DIB·14 EMF), 장치 크기(4), 면, lindex, advf, 예약, 너비, 높이, 크기` 뒤에 데이터; 시험 파일은 WMF), PBrush는 `\x01Ole10Native`(4바이트 크기 + BMP 파일) [관찰].
- 차트 저장소는 `Contents`(옛 한글 Neo "VtChart" 바이너리) 또는 `OOXMLChartContents`(OOXML `c:chartSpace`) 스트림을 가집니다 [스펙 4.3.9.6]. 한컴 차트 문서(revision 1.2)는 개체 속성만 싣고 바이너리 배치는 싣지 않아, `Contents`는 basic_차트.hwp 한 개로만 읽습니다 [추정]: 토큰 5=문자열(u16 길이 + ANSI), 7=int32, 6=클래스 소개이고, 앞쪽 문자열은 열 이름, 마지막 문자열이 첫 행 이름입니다(5행 x 4계열이 맞음). 종류는 읽지 못해 세로 막대로 그립니다. 값을 제자리에서 고쳐 쓰지 않고, 편집기는 고칠 때 `OOXMLChartContents`로 바꿉니다(editor-notes.md). [관찰: basic_차트.hwp 1개] `VtObject\0` + u16 버전 뒤의 행렬에 행 6, 열 5가 u16로 있어 데이터(5행 x 4계열 + 이름)와 맞습니다.
- 쓰기: HWPX의 `hp:ole`은 그대로 STORAGE로, `hp:chart`는 `OOXMLChartContents`만 가진 새 저장소로 씁니다(CLSID와 CompObj 없음). `hp:switch`는 차트 가지를 쓰고 `hp:default`의 OLE에 같은 저장소가 있으면 그 나머지 스트림을 이어받되 옛 `Contents`는 버립니다.
- [관찰: 한글 뷰어] HWP 5.0의 차트는 `OOXMLChartContents`로 그리지 않고 저장소의 `\x02OlePres000` 그림(WMF 또는 EMF)을 그립니다. 그림이 없으면 X 표시 상자입니다. CLSID·CompObj·`\x01Ole`은 없어도 되고, 옛 VtChart CLSID(`5A721580-…`)가 있으면 그림도 그리지 않습니다. 그래서 차트를 쓰는 모든 길(`ole.chart_storage`: 편집기, HWPX → HWP, 병합)은 XML에서 WMF 그림(`chart_picture.py`)을 새로 만들고 옛 그림을 지우며, VtChart CLSID를 비웁니다. 차트 XML이 안 바뀐 저장소는 바이트 그대로입니다.

## 쓰기 3차: 호·곡선·묶음·연결선·그림자·글맵시

- [관찰] 호 레코드 25바이트(종류 바이트 0 NORMAL/1 PIE/2 CHORD + 중심, 축 끝 둘), 곡선 레코드(점 수, 점, 구간 종류 바이트, 0 네 바이트)는 샘플에서 확인했고 작성기는 이미 썼다.
- [추정] 연결선 `$col`: SHAPE_COMPONENT 아래 LINE 모양 레코드(종류 u32, 시작 x,y,ID,인덱스, 끝 x,y,ID,인덱스, 제어점 수, 각 x i32,y i32,type u16).
  글맵시 `$tat`는 SHAPE_COMPONENT 컨트롤 ID `$tat`와 태그 BEGIN+74(0x5A) 레코드(글, 모서리 점 8×i32, 글꼴 이름, 스타일, 글꼴 종류·모양·줄 간격·자간·정렬, 그림자 블록).
- [추정] 그림자: SHAPE_COMPONENT 끝의 22바이트 블록. 종류는 `SHADOW_TYPES` 순서, 알파는 뒤 6바이트의 첫 바이트. 이전의 "도형 그림자" HwpError와 변환기의 "그림자 종류 0 아님"
  오류는 없앴다(`hwp5/shape_ext.py`, `writer.py`, `to_hwpx_objects.py`). 연결선·글맵시·그림자는 어떤 샘플에도 없어 뷰어 확인 전까지는 추정이다.
- HWPX→HWP→HWPX 왕복은 호·곡선·다각형·묶음·연결선·그림자·글맵시를 같은 모델로 되돌린다(tests/test_editor_draw3.py).

## 변경 추적 (trackChange)

HWPX [관찰: reader_writer_ChangeTrack.hwpx]
- `hp:t` 안의 빈 요소: `<hp:deleteBegin Id="2" TcId="2"/>` 글 `<hp:deleteEnd Id="2" TcId="2" paraend="0"/>`. `insertBegin/insertEnd`도 같음. 끝 표시에만 `paraend`가 있습니다.
- `hh:refList` 안(`hh:styles` 뒤)에 `hh:trackChanges itemCnt`(`hh:trackChange type="Insert|Delete" date authorID hide id`)와
  `hh:trackChangeAuthors`(`hh:trackChangeAuthor name mark id`). 헤더 끝에 `hh:trackchageConfig flags="56"`(철자 그대로).
- 시험 파일에서 `authorID="1"`이 id 0인 작성자를 가리킵니다. 그래서 작성자 번호는 목록 위치 + 1로 다룹니다 [추정].

HWP 5.0
- [스펙] 이름만 있음: DocInfo `TRACK_CHANGE`(HWPTAG_BEGIN+80), `TRACK_CHANGE_AUTHOR`(+81), ID_MAPPINGS 16번(변경)·17번(작성자), FileHeader bit 14,
  문단 머리의 "변경 추적 병합" 필드, 설정 레코드(tag 32, 1032바이트, 첫 DWORD 56). 레코드 배치와 본문 표시는 적혀 있지 않고, 이 저장소의 샘플에도 변경 추적을 쓴 .hwp가 없습니다.
- [추정] 여기서 쓰는 배치(hwp5/track.py): 작성자 = u32 id, u32 mark, WORD 길이, UTF-16 이름. 변경 = u32 id, u32 종류(0 삽입, 1 삭제), SYSTEMTIME(WORD 8개), u32 작성자, u32 hide.
  본문 표시는 확장 컨트롤(8 WCHAR): 코드 5 = 시작, 6 = 끝, 정보 12바이트 = u32 변경 id, u32 표시 id, u32 플래그(bit0 paraend, bit1 삭제).
- 위 내용은 한글에서 열어 확인하지 못했습니다. 한글이 거절하면 `hwpx_to_hwp(track_changes="final"|"original")`로 변경 내용을 풀어 쓸 수 있습니다.
- 읽기: `Paragraph.text`는 삭제된 글을 뺀 최종본 글이고 `text_with_deleted`는 포함합니다.

## 배포용 문서 (distribution document)

읽기: `HwpFile.open()`이 열고, `HwpFile.distribution`(`DistributionInfo`)에 제한 정보가 들어 있습니다. 구현은 `hwp5/distribution.py`, `hwp5/aes.py`(순수 Python AES-128/ECB, FIPS-197 시험 벡터로 검증).

- [스펙] FileHeader 속성 bit 2 = 배포용 문서. 본문은 `BodyText/SectionN`(자리 채움 내용)이 아니라 `ViewText/SectionN`에 있고, 각 스트림 맨 앞에
  `HWPTAG_DISTRIBUTE_DOC_DATA`(tag 28, 256바이트) 레코드가 있다고만 적혀 있습니다(4.2.13). 키 만드는 방법은 공개 스펙에 없습니다.
- [관찰] hwplib/rhwp 같은 공개 구현과 한글이 저장한 샘플(distribution.hwp)로 확인한 방법:
  1. 레코드 첫 4바이트 = seed(LE). 나머지 252바이트는 MSVC `rand()`(seed·214013+2531011, `>>16 & 0x7fff`)로 만든 바이트열과 XOR합니다.
     키 바이트 = `rand() & 0xFF`를 `(rand() & 0xF) + 1`바이트마다 새로 뽑습니다. seed 4바이트도 키 바이트열은 소비합니다.
  2. `offset = 4 + (seed & 0xF)`. AES 키 = 풀린 데이터의 `offset`부터 16바이트(그 뒤 80바이트는 UTF-16 16진 문자열). SHA-1은 쓰지 않습니다.
  3. 레코드 뒤 나머지를 AES-128/ECB로 풀면 BodyText와 같은 내용(압축 플래그가 있으면 raw deflate)이고 PKCS#5 채움이 붙습니다.
- [추정] 제한 플래그: 풀린 레코드의 `offset + 80`에 있는 WORD. 샘플은 0x8001이고, 0이면 제한 없음. 어느 비트가 복사/인쇄인지는 공개 자료에 없어서
  라이브러리는 "비트가 하나라도 있으면 제한"으로만 다룹니다(`copy_allowed`, `print_allowed`, `convert_allowed`는 모두 `not restricted`).
- 구현 방식: 열 때 ViewText를 풀어 메모리 안의 CFB에서 `BodyText/SectionN`으로 옮기고 ViewText와 FileHeader의 배포용 비트를 지웁니다.
  그래서 `.text`, 표, HWPX 변환, 편집기 모델이 일반 문서와 똑같이 동작합니다.

정책 (한글이 배포용 문서를 읽기 전용으로 보여 주고 복사·인쇄를 막는 뜻을 따릅니다)
- 읽기(`.text`, 표시)는 항상 됩니다. 풀어서 보여 주는 것은 공개 스펙이 읽는 쪽에 기대하는 동작입니다.
- 제한 비트가 있는 문서는 읽기만 합니다. `HwpFile.save()/to_bytes()`와 HWPX 변환(`to_hwpx`, `convert_ex`, CLI `convert`)은
  `HwpError`로 거절하고, 이를 풀어 주는 옵션은 두지 않습니다(작성자가 복사를 막은 문서를 제한 없는 사본으로 만들지 않음).
- 제한 비트가 없는 배포용 문서는 변환되고, 같은 형식 저장은 `allow_restricted_save()`를 명시적으로 부르면 일반 문서로 저장합니다.
- 편집기: 읽기 전용으로 열고 안내 줄(배너)을 보여 줍니다. 입력·붙여넣기·잘라내기를 막고, 제한이 있으면 복사·인쇄도 막습니다.
  원본에는 저장하지 않으며 '다른 이름으로 저장'은 제한 비트가 없을 때만 됩니다(제한이 있으면 저장·변환 모두 거절). 저장한 사본은 일반 문서입니다.
- 한계: 암호 설정, DRM, 공인인증서 문서는 여전히 열지 않습니다. `distribution.hwp`는 제한 비트가 있어 변환되지 않습니다.

### 쓰기 (배포용 문서로 저장)

`HwpFile.save_distribution(path, password=, no_print=, no_copy=)` / `to_distribution_bytes(...)`, `HwpxDocument.save_distribution`, `HwpxFile.save_distribution`
(HWPX는 `hwpx_to_hwp`로 먼저 바꿈), CLI `opendocs-hwp convert IN OUT.hwp --distribution [--password PW] [--no-print] [--no-copy]`(입력은 .hwpx, .hwp, HWP 3.0).
구현은 `hwp5/distribution.py`의 `make_distribution`. 새 파일로만 저장하며(원본 덮어쓰기는 CLI·편집기 모두 거절), 이미 배포용인 문서는 거절합니다.

- [관찰] 샘플의 BodyText 배치를 따라 구역마다 문단 하나만 남깁니다: PARA_HEADER(쪽/단 나눔 3, 글자 모양 1개, 줄 배치·범위 태그 0, nChars 상위 비트 = 마지막 문단,
  컨트롤 마스크 4), PARA_TEXT = 구역 정의(secd)와 단 정의(cold)의 확장 컨트롤 16바이트씩 + 안내 글 + 문단 끝, PARA_CHAR_SHAPE 한 항목,
  그리고 원래 첫 문단의 secd·cold CTRL_HEADER와 그 아래 레코드(PAGE_DEF, 각주/미주 모양, 쪽 테두리·배경). PARA_LINE_SEG는 없습니다.
  안내 글은 샘플의 문장을 베끼지 않고 직접 쓴 문장입니다. 실제 구역 스트림(압축 플래그대로)은 `ViewText/SectionN`에 암호화되어 들어가고, FileHeader에 배포용 비트가 켜집니다.
  DocInfo, BinData, PrvText 등은 원본 그대로입니다. 한 파일에서 seed와 키는 구역마다 같습니다(샘플도 구역이 하나라 확인 못 함) [추정].
- 키: 새 seed(32비트 난수) → `offset = 4 + (seed & 15)`에 80바이트 UTF-16 문자열을 놓고 그 뒤 WORD에 제한 값 → 레코드 252바이트를 `rand()` 키열과 XOR(자기 역연산).
  AES 키는 문자열의 처음 16바이트(= 16진 문자 8개)라서 암호화 자체는 보안 기능이 아니라 뷰어가 지키는 표시입니다.
- [추정] 80바이트 문자열 = 암호의 SHA-1(UTF-8) 16진 대문자 40자. 샘플의 문자열이 40자 16진수여서 SHA-1 모양이라고 짐작했을 뿐, 어떤 입력의 해시인지는 확인하지 못했습니다.
  암호가 없으면 난수 20바이트의 SHA-1을 씁니다. `DistributionInfo.check_password()`는 이 추정이 맞다고 보고 비교합니다(우리가 쓴 파일에서만 의미가 있음).
- [추정] 제한 값: 샘플 0x8001. bit0 = 복사 제한(샘플과 일치), bit1 = 인쇄 제한(짐작), 제한이 하나라도 있으면 bit15도 켬(샘플 모양). 제한 없음 = 0.
  `restricts_copy` / `restricts_print`는 이 대응으로만 읽습니다. 정책(`copy_allowed` 등)은 그대로 "비트가 하나라도 있으면 모두 제한"입니다.
  한글이 없음을 0이 아닌 값으로 쓰는지, 인쇄 제한이 실제로 bit1인지는 한글 뷰어로 확인해야 합니다.
- [관찰] 한글이 저장한 샘플의 복호화 결과 끝은 PKCS#5가 아니라 0과 몇 바이트가 섞인 32바이트(deflate 끝 뒤)입니다. 읽는 쪽은 둘 다 받아들입니다.
  쓰는 쪽은 PKCS#5로 채웁니다(압축 파일은 inflate가 뒤를 무시하고, 압축하지 않은 파일은 읽기 쪽이 PKCS#5를 벗깁니다). 한글이 PKCS#5 꼬리를 싫어하면 `build_stream(pad="zero")`로 바꿀 수 있습니다.
- 검증기: 배포용 문서는 BodyText 자리 채움이 읽히는지, ViewText가 풀리는지 보고, 푼 구역을 일반 문서처럼 검사합니다(이전에는 건너뛰었음).
## 양식 개체 (form, FORM_OBJECT)

코드는 `hwp5/formobj.py`. 표시: [스펙] 공개 스펙, [관찰] 한글 2024(HWP 5.1.1.0) 파일·공개 시험 코드, [추정] 추측.

- [스펙] 태그만 있습니다: `HWPTAG_FORM_OBJECT` = HWPTAG_BEGIN + 75(91), "양식 개체". 레코드 내용은 스펙에 없습니다.
- [관찰] 컨트롤은 ctrl id `form`(디스크 바이트 `6d 72 6f 66`)의 CTRL_HEADER이고 id 뒤는 `gso `와 같은 개체 공통 속성(표 69: 속성 u32,
  세로·가로 오프셋, 너비, 높이, z-order, 바깥 여백 4×u16, 인스턴스 id, 쪽 나눔 방지 i32, 설명 길이 WORD)입니다. 자식으로 레벨이 하나 깊은
  FORM_OBJECT 레코드 하나가 있습니다. 문단 글에서는 확장 컨트롤 11번(`gso `와 같음)으로 놓입니다 [추정: hwplib이 같은 방식으로 읽음].
- [관찰: 한글 2024 체크 상자와 hwplib `ForFormControl`/`ForControlForm`(Apache-2.0)이 서로 맞음] FORM_OBJECT 레코드:

  | 오프셋 | 크기 | 내용 |
  |---|---|---|
  | 0 | u32 | 종류 id. 이름 `+cbt`가 ctrl id처럼 거꾸로 저장되어 바이트는 `tbc+` |
  | 4 | u32 | 같은 id |
  | 8 | u32 | 속성 문자열 길이(WCHAR 수). 예 0x19c |
  | 12 | u16 + WCHAR[] | 같은 길이, UTF-16LE 속성 문자열. (그래서 u32로 읽으면 0x0043019c, 0x43은 'C') |

  뒤에 남는 바이트가 있으면 그대로 보존합니다(`Record.tail`).
- [관찰: hwplib] 종류 id: `+pbt` 명령 단추, `+cbt` 선택 상자, `+rbt` 라디오 단추, `+edt` 입력 상자, `+cob` 콤보 상자. [추정] 목록 상자 `+lsb`와
  스크롤 막대 `+scb`는 공개 자료에 id가 없어 정한 값입니다. 읽을 때는 id가 모르는 값이어도 속성 집합 이름(`ListBoxSet`, `ScrollBarSet`,
  `ComboBoxSet`, `EditSet`)으로 종류를 알아냅니다.
- [관찰] 속성 문자열은 한컴의 "집합" 직렬화입니다. 항목은 `이름:형:값` 뒤에 공백 하나. `wstring`은 `길이:글자들`(글자에 공백·콜론이 있어도 되고 길이는
  UTF-16 단위), `set`은 `길이:안쪽 항목들`(길이는 마지막 공백까지의 글자 수), `int`·`bool`은 다음 공백까지. 시험의 예(412자):
  `CommonSet:set:216:Name:wstring:9:CheckBox1 GroupName:wstring:0: TabStop:bool:1 TabOrder:int:3 … Printable:bool:1  CharShapeSet:set:72:CharShapeID:int:40 … ButtonSet:set:66:Caption:wstring:3:동의함 Value:int:0 TriState:bool:0 BackStyle:int:1  `
  `parse_props`/`serialize_props`는 이 문자열을 바이트까지 그대로 되돌립니다(`tests/test_editor_forms.py`).
- [관찰] `CommonSet`(Name, GroupName, TabStop, TabOrder, Command, Editable, ForeColor, BackColor, Enabled, BorderType, DrawFrame, Printable),
  `CharShapeSet`(CharShapeID, FollowContext, AutoSize, WordWrap), 선택 상자의 `ButtonSet`(Caption, Value, TriState, BackStyle)은 한글 파일에서 확인.
  색은 COLORREF 정수(0x00BBGGRR, 15921906 = #F2F2F2), Value 0/1(/2 [추정] 불확정), BackStyle 0 투명/1 불투명 [추정: HWPX `TRANSPARENT`/`OPAQUE`와 대응].
- [추정] 다른 종류의 집합과 항목은 HWPX 속성 이름을 따라 지었습니다: `ButtonSet`의 `RadioGroupName`, `EditSet`(MultiLine, PasswordChar, MaxLength,
  ScrollBars, TabKeyBehavior, NumOnly, ReadOnly, AlignText, Text), `ComboBoxSet`(ListBoxRows, ListBoxWidth, EditEnable, SelectedValue),
  `ListBoxSet`(ItemHeight, TopIndex, SelectedValue), `ScrollBarSet`(Delay, LargeChange, SmallChange, Min, Max, Page, Value, Type), 콤보·목록의 항목은
  `ItemCount`와 `ItemText<i>`/`ItemValue<i>`. 한글이 실제로 쓰는 이름과 다를 수 있어, 읽을 때 없는 항목은 기본값으로 두고 쓸 때는 읽은 항목만 고칩니다.
- HWPX 쪽(`hp:btn`, `hp:checkBtn`, `hp:radioBtn`, `hp:comboBox`, `hp:listBox`, `hp:edit`, `hp:scrollBar`)은 OWPML 스키마와 hwpxlib 시험 파일
  `SimpleButtons`/`SimpleComboBox`/`SimpleEdit`로 확인했습니다. 런의 자식(`hp:ctrl` 안이 아님)이며 `hp:formCharPr`, 내용(`hp:listItem`/`hp:text`), `hp:sz`,
  `hp:pos`, `hp:outMargin` 순서입니다. `Form` 클래스가 두 표현의 가운데(HWPX 속성 이름의 문자열 사전)이고, `to_hwpx_objects.form`(HWP5 → HWPX)과
  `writer.SectionWriter.form`(HWPX → HWP 5.0)이 이를 씁니다. `borderTypeIDRef` ↔ `BorderType`, `charPrIDRef` ↔ `CharShapeID`는 값을 그대로 옮깁니다 [추정].
- 한계: 저장소에는 한글이 저장한 양식 개체 .hwp 파일이 없어(공개 시험 파일에 없음) 선택 상자 한 개의 속성 문자열만 관찰 사례입니다. 다른 종류의 속성 이름,
  목록 상자·스크롤 막대의 id, 개체 속성 중 HWPX에 없는 것(캡션 따위)은 [추정]이거나 옮기지 않습니다. 한글 뷰어에서의 열림은 확인하지 않았습니다.
