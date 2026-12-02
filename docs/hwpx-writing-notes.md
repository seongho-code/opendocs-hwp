# HWPX 쓰기 구현 메모

한글이 실제로 저장한 HWPX 두 종류를 풀어서 관찰한 결과와, 그에 따라 정한 구현 규칙입니다.

- 관찰 대상 A: 한글 2020 계열(Windows)이 저장한 문서. `appVersion="11, 0, 0, 8969"`, `xmlVersion="1.4"`
- 관찰 대상 B: 한글 2024 계열이 저장한 빈 문서(python-hwpx에 포함된 `Skeleton.hwpx`).
  `appVersion="13, 0, 0, 1408"`, `xmlVersion="1.5"`

표기: **[관찰]** 한글 저장본에서 확인, **[검증]** 우리 출력이 한글 뷰어에서 열림 확인, **[추정]** 미검증 판단.

## 패키지(ZIP)

- [관찰] 엔트리 순서: `mimetype`, `version.xml`, `Contents/header.xml`, `Contents/section0.xml`,
  `Preview/PrvText.txt`, `settings.xml`, `Preview/PrvImage.png`, `META-INF/container.rdf`,
  `Contents/content.hpf`, `META-INF/container.xml`, `META-INF/manifest.xml`.
- [관찰] `mimetype`(값 `application/hwp+zip`)과 `version.xml`은 무압축(STORED)이고, 나머지는 deflate입니다.
  `PrvImage.png`도 A에서는 무압축입니다.
- [검증] `Preview/PrvImage.png`는 빼도 열립니다. 우리는 쓰지 않습니다.
- [관찰] `Preview/PrvText.txt`는 BOM 없는 UTF-8이고 줄 끝은 CRLF입니다.
- [관찰] `content.hpf`의 manifest에는 header, section, settings만 있고 미리보기 파일은 없습니다.
  `container.xml`의 rootfile은 `content.hpf`, `PrvText.txt`, `container.rdf` 3개입니다.
- [검증] `version.xml`의 `application`을 `opendocs-hwp`로 바꿔도 뷰어가 엽니다.
  `appVersion`이 한컴 형식(`"11, 0, 0, 8969 WIN32LEWindows_10"`)이 아니어도 됩니다.
- [추정] 스트리밍 쓰기 때 생기는 ZIP data descriptor(플래그 0x08)는 한글이 쓰지 않는 형식이므로
  메모리에서 ZIP을 만든 뒤 저장합니다.

## XML 공통

- [관찰] 선언은 `<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>`(`?>` 앞 공백 포함)이고,
  줄바꿈·들여쓰기 없이 한 줄로 씁니다.
- [관찰] `hh:head`, `hs:sec`, `opf:package` 루트는 사용 여부와 관계없이 15개 네임스페이스를
  모두 선언합니다(`ha hp hp10 hs hc hh hhs hm hpf dc opf ooxmlchart hwpunitchar epub config`).
  ElementTree로 쓰면 미사용 선언이 빠지고 접두사가 `ns0`로 바뀌므로 자체 직렬화기를 씁니다.
- [관찰] 실제 네임스페이스는 `http://www.hancom.co.kr/hwpml/2011/...`입니다.
  python-hwpx에 포함된 KS X 6101:2024 XSD는 `http://www.owpml.org/owpml/2024/...`를 씁니다.
  **스키마와 한글 실제 출력이 다릅니다.**

## header.xml

- [관찰] 스키마와 다른 점:
  - `paraPr` 자식 순서가 align, heading, breakSetting, **autoSpacing**, switch(margin, lineSpacing), border입니다.
    XSD는 autoSpacing을 맨 뒤에 둡니다.
  - 루트 마지막 요소 이름이 `hh:trackchageConfig`(오타 그대로)입니다. XSD는 `trackchangeConfig`입니다.
  - `hh:slash`/`hh:backSlash`의 속성 이름이 `Crooked`(대문자 C)입니다.
  - 문단 여백의 첫 줄 들여쓰기 요소 이름이 `hc:intent`입니다.
- [관찰] 문단 여백과 줄 간격은 `hp:switch`로 두 번 씁니다.
  `hp:case hp:required-namespace=".../2016/HwpUnitChar"` 쪽에는 실제 값을,
  `hp:default` 쪽에는 **여백 값을 2배로** 씁니다(줄 간격 % 값은 같음). 우리도 그대로 따릅니다.
- [관찰] 개요 8~10 수준의 `heading`은 `hp:switch`(case: 2016 paragraph 네임스페이스)로 감싸고
  default에는 `type="NONE"`을 둡니다.
- [관찰] id 체계: charPr·paraPr·tabPr·style·font는 0부터, borderFill·numbering·bullet은 1부터 시작합니다.
  `4294967295`(u32 최대값)는 "지정 안 함"입니다.
- [관찰] 글꼴은 7개 언어(HANGUL, LATIN, HANJA, JAPANESE, OTHER, SYMBOL, USER)별 목록이고
  charPr의 `fontRef`가 언어별 인덱스를 가리킵니다. `typeInfo`가 없는 글꼴도 있습니다.
- [관찰] 2024(1.5)는 `paraPr@textDir`와 `hh:metaTag`를 추가로 씁니다. 우리는 1.4 형태로 쓰며 둘 다 생략합니다.
- [관찰] 비어 있는 목록(예: bullets)은 요소 자체를 생략합니다.
- [관찰] 빈 문서 기본값: 함초롬돋움(0)/함초롬바탕(1), 바탕글 10pt·줄 간격 160%,
  charPr 7개, paraPr 20개, tabPr 3개, numbering 1개(개요 번호), borderFill 2개, style 23개.
  `Header.default()`가 이를 재현합니다.
- [관찰] 취소선은 `hh:strikeout shape="SOLID"`, 밑줄은 `hh:underline type="BOTTOM"`입니다. [검증]

## section XML

- [관찰] 구역 첫 문단의 첫 run에 `hp:secPr`와 `hp:ctrl/hp:colPr`만 들어가고, 본문 텍스트는 다음 run부터입니다.
  secPr의 `outlineShapeIDRef="1"`은 numbering id 1을 가리키므로 numbering 1은 반드시 있어야 합니다.
- [검증] `hp:linesegarray`(줄 배치 캐시)를 생략해도 한글 뷰어가 줄 나눔을 다시 계산해 정상 표시합니다.
- [관찰] 문단 `id`는 `0` 또는 `2147483648`이 섞여 있습니다. 우리는 모두 `0`을 씁니다. [검증]
- [관찰] 탭은 `<hp:t>` 안의 `<hp:tab width=".." leader="0" type="1"/>`이고, `width`는 레이아웃 결과값입니다.
  [검증] 속성 없이 `<hp:tab/>`만 써도 뷰어가 탭 위치를 다시 계산해 표시합니다. 우리는 이렇게 씁니다.
- [관찰] Shift+Enter 줄바꿈은 `<hp:t>` 안의 `<hp:lineBreak/>`입니다. [검증]
- [관찰] 빈 문단은 `<hp:run charPrIDRef=".."/>`, 첫 문단이 비었을 때는 secPr run 뒤에 `<hp:run><hp:t/></hp:run>`입니다.
- [검증] 가로 용지는 용지 크기는 그대로 두고 `landscape="NARROWLY"`입니다. 세로(A4 기본)는 `WIDELY`입니다.
- [관찰] 쪽 나누기는 문단 속성 `pageBreak="1"`입니다. [검증]

## 컨트롤 공통

- [관찰] 표·그림 같은 개체는 `hp:run` 안에서 `hp:t`와 형제로 들어가고, 개체 뒤에 빈 `<hp:t/>`가 붙습니다.
  머리말·꼬리말·각주·쪽 번호 같은 컨트롤은 `hp:ctrl`로 감쌉니다.
- [추정] 개체 `id`와 `instId`는 문서 안에서 겹치지만 않으면 됩니다. 우리는 1000000001부터 차례로 씁니다.
  `zOrder`는 0부터 개체마다 하나씩 올립니다. [검증] 이 방식으로 열림.
- [검증] 컨트롤 안 문단 목록(`hp:subList`)에도 `linesegarray`를 쓰지 않아도 됩니다.

## 표 (hp:tbl)

- [관찰] 각 `hp:tr`에는 그 행에서 시작하는 셀만 들어갑니다. 병합된 셀은 왼쪽 위 셀이 `hp:cellSpan`을 갖고,
  덮인 셀은 아예 쓰지 않습니다. [검증] 가로·세로 병합 모두 표시 확인.
- [관찰] `hp:tc` 자식 순서: `subList`, `cellAddr`, `cellSpan`, `cellSz`, `cellMargin`.
- [검증] `cellSz@height`에 최솟값 282(1mm)를 써도 한글이 내용에 맞게 행 높이를 늘립니다.
- [관찰] 새 표의 셀 안 여백은 좌우 510, 위아래 141(1.8mm/0.5mm)입니다.
- [검증] 셀 배경은 테두리/배경(`hh:borderFill`)의 `hc:fillBrush/hc:winBrush@faceColor`로 지정합니다.
  같은 모양은 같은 borderFill을 공유합니다.
- [검증] 제목 행: 표의 `repeatHeader="1"`과 해당 셀의 `header="1"`이면 다음 쪽에서 제목 행이 반복됩니다.
- [검증] 글자처럼 취급(`pos@treatAsChar="1"`)한 표는 쪽을 넘어 나뉘지 않습니다.
  긴 표는 `treatAsChar="0"`, `pageBreak="CELL"`(셀 단위로 나눔)로 써야 다음 쪽으로 이어집니다.
  우리는 행 수 × 1900이 본문 높이보다 작을 때만 글자처럼 취급합니다(대략적인 기준).
- [관찰] 셀 세로 정렬은 셀 `hp:subList@vertAlign`(TOP/CENTER/BOTTOM)입니다. [검증]
- [검증] 셀 안 그림(글자처럼 취급), 셀 안 문장에 단 각주도 표시됩니다. 각주는 쪽 아래로 나갑니다.

## 그림 (hp:pic)

- [관찰] 이미지 파일은 `BinData/image1.png`처럼 ZIP에 넣고, `content.hpf` manifest에
  `<opf:item id="image1" href="BinData/image1.png" media-type="image/png" isEmbeded="1"/>`로 등록합니다
  (`isEmbeded` 철자 그대로). spine에는 넣지 않습니다.
- [검증] header.xml에 `hh:binDataList`가 없어도 그림이 표시됩니다.
- [검증] PNG/JPEG/GIF는 이미 압축된 형식이라 ZIP에 무압축으로 넣어도 됩니다.
- [관찰] `hp:pic` 자식 순서: `offset`, `orgSz`, `curSz`, `flip`, `rotationInfo`, `renderingInfo`,
  `imgRect`, `imgClip`, `inMargin`, `imgDim`, `hc:img`, `effects`, `sz`, `pos`, `outMargin`
  (python-hwpx가 한글 저장본에서 재현한 순서를 따름).
- [추정] 해상도 정보가 없으면 96 DPI로 보고 1픽셀 = 75 HWPUNIT으로 크기를 정합니다. 본문 폭을 넘으면 비율을 유지해 줄입니다.
- [검증] 글자처럼 취급한 작은 그림이 문장 안에 들어가고, 문단 정렬(가운데·오른쪽)이 그림에도 적용됩니다.

## 머리말·꼬리말·쪽 번호

- [관찰] 머리말·꼬리말은 구역 첫 문단의 첫 run, `hp:ctrl/hp:colPr` 뒤에 `hp:ctrl/hp:header`(또는 `hp:footer`)로
  들어갑니다. `applyPageType`은 BOTH/EVEN/ODD입니다. [검증]
- [관찰] 머리말 `subList`는 `vertAlign="TOP"`, 꼬리말은 `BOTTOM`이고, `textWidth`는 본문 폭,
  `textHeight`는 머리말/꼬리말 여백입니다. 문단 스타일은 "머리말"을 씁니다.
- [검증] 꼬리말 안의 현재 쪽 번호는 `hp:ctrl/hp:autoNum numType="PAGE"` + `hp:autoNumFormat type="DIGIT"`입니다.
- [검증] 한글의 "쪽 번호 매기기"는 같은 run의 `hp:ctrl/hp:pageNum pos="BOTTOM_CENTER" formatType="DIGIT" sideChar="-"`이고
  "- 1 -" 모양으로 표시됩니다.

## 각주·미주

- [관찰] 각주는 본문 run 안, 가리키는 글자 바로 뒤에 `hp:ctrl/hp:footNote number="1" suffixChar="41" instId=".."`로 들어갑니다
  (`suffixChar`는 ")"의 문자 코드). 미주는 `hp:endNote`이고 번호는 각주와 따로 셉니다.
- [관찰] 각주 본문(`subList`)의 첫 run은 `hp:ctrl/hp:autoNum numType="FOOTNOTE"`로 시작합니다.
  python-hwpx 기록에 따르면 이것이 없으면 한글이 각주를 표시하지 않습니다.
- [검증] 번호 뒤에 공백 하나를 넣어야 "1) 내용"처럼 보입니다. 공백이 없으면 "1)내용"으로 붙습니다.
- [관찰] 한글은 구역 정의(`hp:secPr`)에 `hp:footNotePr`/`hp:endNotePr`(번호 모양, 구분선, 간격, 위치)를 늘 씁니다. 우리도 씁니다.
- [검증] 각주는 해당 쪽 아래 구분선 밑에, 미주는 문서 끝에 표시됩니다.

## 글머리표·번호 목록

- [관찰] 문단 모양(`hh:paraPr`)의 `hh:heading`이 목록을 정합니다.
  글머리표는 `type="BULLET" idRef=(hh:bullet id)`, 번호는 `type="NUMBER" idRef=(hh:numbering id)`, `level`은 0부터입니다.
- [관찰] `hh:bullets`는 `hh:numberings` 바로 뒤에 오고, 글머리표가 없으면 요소 자체를 생략합니다.
  `hh:bullet`은 `char`와 `hh:paraHead` 하나를 가집니다.
- [검증] 번호 모양은 numbering의 `hh:paraHead`(수준별)에서 옵니다. 한글 기본 개요 번호와 같은 정의를 쓰면
  수준 0은 "1.", 수준 1은 "가."로 표시됩니다.
- [검증] 새 numbering 정의를 만들어 참조하면 번호가 1부터 다시 시작합니다. 같은 정의를 참조하는 문단은 번호가 이어집니다.
- [검증] `level`만 바꾸면 번호 모양만 바뀌고 들여쓰기는 그대로입니다. 들여쓰기는 문단 왼쪽 여백으로 줘야 합니다.
  우리는 수준마다 20pt를 더합니다(한글 개요 스타일도 수준마다 왼쪽 여백이 늘어남).

## 기존 문서 읽기·수정에서 관찰한 것

추가 관찰 대상: hwpxlib(Apache-2.0) 시험 파일 17개. 한글 2018(`9, 1, 1, 5656`), 한글 2014 계열(`9, 6, 1`),
Linux 한글 2022 계열(`12, 0, 0, 65535 LIN64L`, xmlVersion 1.5)이 저장한 문서입니다. 저장소에는 넣지 않았습니다.

- [관찰] 한글 2018은 **글자 스타일**(`hh:style type="CHAR"`)의 `paraPrIDRef`에 의미 없는 큰 수(초기화 안 된 값)를 씁니다.
  검증기는 글자 스타일의 이 값을 검사하지 않습니다.
- [관찰] Linux 한글 2022 문서는 spine에 `Scripts/headerScripts`, `Scripts/sourceScripts`(JavaScript, XML 아님)를
  넣습니다. 구역 목록은 spine 중 XML 항목만 셉니다.
- [관찰] 어떤 저장본은 XML을 들여쓰기·줄바꿈해서 씁니다(run 안에도 공백 텍스트가 있음). 읽기에는 지장이 없습니다.
- [관찰] `hp:shapeComment` 같은 텍스트에 CRLF가 그대로 들어 있습니다. XML 파서가 LF로 바꾸므로 다시 쓰면 LF가 됩니다(의미는 같음).
- [관찰] `container.rdf`는 `hasPart`마다 네임스페이스를 다시 선언합니다. 우리는 선언 위치까지 보존합니다.
- [검증] HWPX 파일 27개(hwpxlib 시험 파일 17개, Skeleton, 우리 출력 9개)의 XML 파트 201개를 모두 읽고 다시 쓰면 정규화(C14N) 결과가 같고,
  197개는 바이트까지 같습니다(나머지는 위 CRLF와 선언 뒤 줄바꿈).
- [관찰] 누름틀은 `hp:ctrl/hp:fieldBegin type="CLICK_HERE" name=".."`이 든 run, 내용 run들, `hp:fieldEnd beginIDRef=".."`이 든 run 순서입니다.
  **비어 있는 누름틀도 안내문(Direction) 글자를 실제 텍스트로 저장**하고, 그 run은 빨간 글자 모양을 씁니다. 이때 `dirty="0"`입니다.
- [추정] `dirty`는 HWP 5.0 필드 속성의 15번 비트("필드 내용이 수정되었는지")에 해당합니다. 값을 채우면 `1`로 바꿉니다.
- [검증] 누름틀 값을 바꾸면서 안내문 run의 글자 모양을 필드 시작 run의 글자 모양으로 바꾸면 일반 글자처럼 표시됩니다.
- [검증] 수정한 문단의 `linesegarray`만 지우고(표 안이면 표를 품은 문단 것도) 나머지 캐시는 그대로 둬도 정상 표시됩니다.
- [검증] 새 글자 모양·문단 모양·테두리/배경은 기존 목록 끝에 `id = 최댓값+1`로 붙이고 `itemCnt`를 고치면 됩니다.
  같은 모양이 이미 있으면 재사용합니다.
- [검증] 기존 문서에 넣는 표·그림의 개체 `id`는 문서 안 최댓값보다 크게, `zOrder`도 최댓값 다음부터 씁니다.

## 아직 확인하지 못한 것

- Windows 한글 편집기(2020/2022/2024)와 구버전(2014/NEO/2018)에서 열리는지
- 한글에서 열어 **수정 후 저장**해도 문제가 없는지(뷰어는 저장을 못 함)
- 이모지 등 보조 평면 문자 표시(XML에는 정상 기록되고 python-hwpx로는 읽힘)
- 표 안의 표를 한글에서 표시하는지(구조 검증만 함. 공개 API로는 아직 만들 수 없음)
- 글자처럼 취급하지 않는(떠 있는) 그림과 본문 배치
