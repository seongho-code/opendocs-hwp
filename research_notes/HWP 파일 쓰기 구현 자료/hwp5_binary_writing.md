# HWP 5.0 바이너리(.hwp) 쓰기 구현 기술 요약

표기: **[SPEC]** = 공식 스펙(한글 문서 파일 형식 5.0 rev1.3, 2018-11-08) 직접 확인, **[CODE]** = 오픈소스 구현체 소스에서 확인, **[COMM]** = 커뮤니티/제3자 주장(단일 출처, 재현 미검증), **[INF]** = 본 조사자의 추론.
스펙 PDF: [한글문서파일형식_5.0_revision1.3.pdf](https://cdn.hancom.com/link/docs/한글문서파일형식_5.0_revision1.3.pdf) (직접 내려받아 텍스트 추출하여 확인. 아래 [SPEC] 표기는 모두 이 PDF).

조사 한계: 한컴 오피스 실기 테스트는 수행하지 못함(조사만). 따라서 "한컴이 거부한다/허용한다"는 모두 타인 보고 기반이다.

## 1. 컨테이너 구조 / 스트림 목록 / 필수 여부 / CFB 요구사항

### Takeaway
HWP 5.0은 MS-CFB(복합 파일) 안에 FileHeader(256B, 비압축), DocInfo·BodyText/SectionN(레코드 스트림, 압축 플래그 시 raw deflate) 등을 담는다. 스펙은 어떤 스트림이 "필수"인지 명시하지 않는다. 가장 믿을 만한 최소 구성은 hwplib BlankFileMaker가 만드는 구성(FileHeader, DocInfo, BodyText/Section0, Scripts 2종 등)이며, CFB는 sector 512(v3) 사용이 확인된 안전한 선택이다.

### Cited Findings
- 문서 파일은 Windows Compound File 기반이며 문자 코드는 UTF-16LE. [SPEC §1](https://cdn.hancom.com/link/docs/한글문서파일형식_5.0_revision1.3.pdf)
- 스펙 표 2의 스트림 목록 [SPEC §3.1]: `FileHeader`(고정), `DocInfo`(레코드, 압축/암호 대상), `BodyText/Section0..N`(레코드, 압축/암호 대상), `\005HwpSummaryInformation`(고정), `BinData/BinaryData0..`(압축 대상; 실제 파일명은 BIN%04X.ext 형태로 알려져 있으나 이 PDF 본문에서는 확인 못함 - Gaps 참조), `PrvText`(고정), `PrvImage`(가변), `DocOptions/_LinkDoc, DrmLicense, ...`, `Scripts/DefaultJScript, JScriptVersion`, `XMLTemplate/...`, `DocHistory/VersionLog%d`(압축/암호). 어떤 것이 필수인지는 스펙에 서술 없음.
- 압축: 압축 문서도 "기본적인 정보를 저장하는 부분은 압축되지 않으며", 실제 압축 대상은 본문·그림 데이터. 압축에 zlib 사용. [SPEC §1, §3.1 표 2]. 표 2 상 압축 대상 열 체크는 DocInfo, BodyText, BinData, DocHistory.
- 구현체는 zlib 헤더 없는 raw deflate 사용: hwpers는 `DeflateEncoder`(raw)로 DocInfo, 각 Section, BinData를 `is_compressed()`일 때만 압축. [hwpers serializer.rs](https://docs.rs/crate/hwpers/latest/source/src/writer/serializer.rs) [CODE]
- hwpers는 CFB를 `cfb::Version::V3`(512B sector)로 만들며 코멘트로 "for HWP compatibility"라 적음; `/BodyText`, `/DocOptions`, `/Scripts` 스토리지를 선생성, `/BinData`는 이미지가 있을 때만; `/PrvText`는 본문 앞 약 1000자 UTF-16LE, `/PrvImage`는 빈 스트림("required for compatibility" 코멘트), `/DocOptions/_LinkDoc` 24바이트(첫 u32 = 1), `/Scripts/JScriptVersion` 8바이트, `/Scripts/DefaultJScript` 272바이트(비압축 UTF-16LE). 같은 소스에 SummaryInformation 스트림 생성 코드는 없음. [hwpers serializer.rs](https://docs.rs/crate/hwpers/latest/source/src/writer/serializer.rs) [CODE]
- hwplib BlankFileMaker: JScriptVersion = `01 00 00 00 00 00 00 00`(8B), DefaultJScript = 20바이트(0 채움 + 끝 4바이트 FF FF FF FF; 스펙 표 9의 "헤더/소스/Pre/Post 길이 4개(=0) + end flag(-1)" 구조와 일치). [BlankFileMaker.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/tool/blankfilemaker/BlankFileMaker.java) [CODE]; 스펙 표 9 [SPEC]
- hwplib 이력: "Script 부분에 기본값 넣기(2024.08.05)", "BlankFileMaker.make()로 생성 시 손상된 스크립트 포함 메시지 오류 수정(Issue 281, 2025.03)" — 즉 Scripts 스트림이 없거나 이상하면 한컴이 "스크립트 손상" 경고를 낼 수 있음을 시사. [hwplib README](https://github.com/neolord0/hwplib) [CODE/이력]
- CFB 디렉터리 트리: hwpkit 문서는 "한컴은 열 때 MS-CFB 디렉터리 red-black tree 불변식(형제 정렬: UTF-16 길이 우선 비교 후 대소문자 무시 코드포인트, MS-CFB §2.6.4)을 검증하며, 단순 CFB writer가 이름 비교를 틀리면 '손상' 처리된다"고 주장. [hwpkit GOTCHAS.md](https://raw.githubusercontent.com/psychofict/hwpkit/main/docs/GOTCHAS.md) [COMM, 단일 출처]
- olefile `write_stream`은 같은 길이 재기록만 허용(hwpkit 설명). [hwpkit GOTCHAS.md] [COMM]; hwpkit은 원본 128B 디렉터리 엔트리의 sid_left/right/child/color를 그대로 보존하는 방식으로 우회. [hwpkit PyPI](https://pypi.org/project/hwpkit/)
- Rust `cfb` crate(0.16.0)는 MS-CFB를 읽고 쓰며 in-place 변경 지원, `Version` enum 보유(변종·CLSID 설정은 해당 페이지에서 확인 불가). [docs.rs/cfb](https://docs.rs/cfb/latest/cfb/) [CODE]. SheetJS `cfb`(JS)는 `CFB.write/writeFile`, `cfb_new/cfb_add` API 제공(섹터 크기 제어 여부 미확인). [js-cfb mirror](https://awesome.ecosyste.ms/projects/github.com%2Fsheetjs%2Fjs-cfb)
- 스펙 저작권 조항: 결과물에 "본 제품은 한글과컴퓨터의 글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다."를 UI/매뉴얼/도움말/소스 중 존재하는 곳에 기재해야 함. [SPEC 저작권 페이지]

### Inferences
- [INF] 한컴이 실제로 요구하는 최소 스트림 집합은 스펙에 없으므로, "hwplib BlankFileMaker 산출물과 동일한 스트림 구성(FileHeader, DocInfo, BodyText/Section0, Scripts/JScriptVersion, Scripts/DefaultJScript) + 안전하게 PrvText/PrvImage/_LinkDoc/SummaryInformation 포함"을 기본 전략으로 삼고, 하나씩 빼며 한컴으로 이분 탐색하는 것이 합리적.
- [INF] CFB는 v3(512B sector, mini stream cutoff 4096, mini sector 64B)로 만들고, 디렉터리 엔트리 정렬은 MS-CFB 규칙(길이 우선→대소문자 무시 비교)을 직접 구현/검증하는 CFB writer를 쓰는 것이 안전. 이름이 `\005HwpSummaryInformation`처럼 제어문자 포함이므로 라이브러리가 이를 처리하는지 확인 필요.
- [INF] 라이브러리별: Rust `cfb`는 hwpers가 실제 사용(V3) → 가장 근거가 많음. Python은 olefile만으론 부족(동일 길이 쓰기 제한)이므로 자체 CFB writer 또는 hwpkit 방식 필요. Java POI POIFS, .NET OpenMCDF, libgsf의 HWP 호환성은 이번 조사에서 근거를 찾지 못함.

### Gaps
- 스트림별 "한컴이 거부하는 필수 여부" 공식 근거 없음(스펙 미기재).
- BinData 스트림 실제 이름 규칙(`BIN0001.png`류), CFB CLSID, 디렉터리 순서, 스트림 생성 순서 요구사항은 확인한 1차 자료 없음.
- POI/OpenMCDF/libgsf/compoundfiles/pyole의 호환성 보고 미확인.

## 2. FileHeader

### Takeaway
256바이트 고정, 비압축. 시그니처 32B + 버전 DWORD + 속성 DWORD 2개 + EncryptVersion + KOGL 국가 + 예약 207B. 쓰기 시 압축 비트만 켜는 것이 hwplib 빈 파일의 선택.

### Cited Findings
- 구성 [SPEC 표 3]: signature BYTE[32]("HWP Document File"로 시작, 나머지 0 패딩), 파일 버전 DWORD 0xMMnnPPrr(예 5.0.3.0), 속성 DWORD, 속성2 DWORD(bit0 CCL/공공누리, bit1 복제 제한, bit2 동일조건 복제허가), EncryptVersion DWORD(0 None, 1 글2.5이하, 2 글3.0 Enhanced, 3 글3.0 Old, 4 글7.0 이후), KOGL 국가 BYTE(6 KOR, 15 US), 예약 207B → 총 256.
- 속성 비트 [SPEC]: 0 압축, 1 암호, 2 배포용, 3 스크립트 저장, 4 DRM, 5 XMLTemplate 존재, 6 문서이력 존재, 7 전자서명 정보, 8 공인인증서 암호화, 9 전자서명 예비 저장, 10 공인인증서 DRM, 11 CCL, 12 모바일 최적화, 13 개인정보 보안, 14 변경추적, 15 KOGL, 16 비디오 컨트롤 포함, 17 차례 필드 컨트롤 포함, 18~31 예약.
- 버전 의미 [SPEC]: MM/nn 불일치는 비호환, PP는 레코드 추가(구버전 호환), rr은 레코드 필드 추가. 일부 레코드 필드는 버전 조건부(예: PARA_HEADER 변경추적 병합 필드는 5.0.3.2+, ID_MAPPINGS 15~17번은 5.0.2.1/5.0.3.2+, SECD 대표 Language는 5.0.1.5+).
- hwplib BlankFileMaker는 버전 5.0.3.4, `compressed=true`만 설정, 나머지(암호/배포/스크립트저장/DRM 등) 모두 false. [BlankFileMaker.java] [CODE]. (스크립트 저장 플래그 false인데도 Scripts 스트림은 만든다.)

### Inferences
- [INF] 버전은 5.0.3.4(또는 보수적으로 레코드 길이를 맞춘 5.0.3.x)로 쓰고, 선택한 버전이 요구하는 레코드 길이(예: PARA_HEADER 24B, ID_MAPPINGS 18개)를 모두 채워야 함. 최신 한컴(5.1.x.x 이상)이 낸 파일의 새 필드는 읽기 구현이 보수적으로 처리해야 함.

### Gaps
- 최신 한컴 오피스(2024/2025)가 저장하는 버전값과 추가 레코드는 이번 조사에서 확인하지 못함.

## 3. 레코드 구조와 태그

### Takeaway
32비트 헤더(TagID 10b | Level 10b | Size 12b, 하위→상위 비트 순), Size==0xFFF면 뒤에 DWORD 길이 추가. HWPTAG_BEGIN=0x10.

### Cited Findings
- 헤더: TagID 10비트(0x000~0x3FF; 0x000~0x00F 특수, 0x010~0x1FF 한컴 내부용 예약, 0x200~0x3FF 외부 앱용), Level 10비트(트리 depth), Size 12비트; 12비트 모두 1이면(스펙 표현: 4095 바이트 이상) 헤더 뒤 DWORD로 실제 길이. [SPEC §4.1]
- DocInfo 태그(표 13) [SPEC]: DOCUMENT_PROPERTIES=0x10, ID_MAPPINGS=0x11, BIN_DATA=0x12, FACE_NAME=0x13, BORDER_FILL=0x14, CHAR_SHAPE=0x15, TAB_DEF=0x16, NUMBERING=0x17, BULLET=0x18, PARA_SHAPE=0x19, STYLE=0x1A, DOC_DATA=0x1B, DISTRIBUTE_DOC_DATA=0x1C, COMPATIBLE_DOCUMENT=0x1E, LAYOUT_COMPATIBILITY=0x1F, TRACKCHANGE=0x20, MEMO_SHAPE=BEGIN+76(0x5C), FORBIDDEN_CHAR=BEGIN+78(0x5E), TRACK_CHANGE=BEGIN+80, TRACK_CHANGE_AUTHOR=BEGIN+81. (hwpers가 쓰는 값 0x10/0x11/0x13/0x14/0x15/0x16/0x19/0x1A/0x1E/0x1F와 일치 [CODE])
- 본문 태그(표 57) [SPEC]: PARA_HEADER=BEGIN+50(0x42), PARA_TEXT=+51(0x43), PARA_CHAR_SHAPE=+52(0x44), PARA_LINE_SEG=+53(0x45), PARA_RANGE_TAG=+54(0x46), CTRL_HEADER=+55(0x47), LIST_HEADER=+56(0x48), PAGE_DEF=+57(0x49), FOOTNOTE_SHAPE=+58(0x4A), PAGE_BORDER_FILL=+59(0x4B), SHAPE_COMPONENT=+60(0x4C), TABLE=+61(0x4D), SHAPE_COMPONENT_LINE/RECT/ELLIPSE/ARC/POLYGON/CURVE/OLE/PICTURE/CONTAINER=+62..+70, CTRL_DATA=+71, EQEDIT=+72, TEXTART=+74, FORM_OBJECT=+75, MEMO_SHAPE=+76, MEMO_LIST=+77, CHART_DATA=+79, VIDEO_DATA=+82. (※ 일부 파서 문서는 PARA_HEADER=0x50이라고 적은 사례가 있으나 이는 BEGIN=0x10일 때 +50=0x42와 불일치. 스펙 계산 기준 0x42; hwpkit도 LINE_SEG를 0x45로 표기 [COMM].)
- 레벨 규칙(스펙 표 4/5 "레벨" 열) [SPEC]: DocInfo에서 DOCUMENT_PROPERTIES/ID_MAPPINGS는 level 0, 나머지 항목(BIN_DATA, FACE_NAME, BORDER_FILL, CHAR_SHAPE, TAB_DEF, NUMBERING, BULLET, PARA_SHAPE, STYLE, COMPATIBLE_DOCUMENT(표에는 0), LAYOUT_COMPATIBILITY)은 대부분 level 1(표 기재 기준). 본문: PARA_HEADER 0, PARA_TEXT/CHAR_SHAPE/LINE_SEG/RANGE_TAG/CTRL_HEADER 1, LIST_HEADER/PAGE_DEF/FOOTNOTE_SHAPE/PAGE_BORDER_FILL/SHAPE_COMPONENT/TABLE/CTRL_DATA 2, 도형별 레코드 3.
- hwplib 쓰기 순서: PARA_HEADER → (레벨 +1) PARA_TEXT → PARA_CHAR_SHAPE → PARA_LINE_SEG → PARA_RANGE_TAG → 각 컨트롤(CTRL_HEADER...) → (레벨 -1). [ForParagraph.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/writer/bodytext/paragraph/ForParagraph.java) [CODE]
- 스펙 내부 불일치(쓰기 시 주의): 표 4/5는 DOCUMENT_PROPERTIES 30B, ID_MAPPINGS 32B, PARA_HEADER 22B라 적었으나, 상세 표는 각각 26B(표 14), 72B(18×INT32, 표 15), 24B(표 58)로 적음. 실제 구현체(hwpers)는 ID_MAPPINGS 72B, PARA_HEADER 24B 사용. [SPEC] + [hwpers serializer.rs]
- 스펙 용어: 스펙에는 레코드 헤더가 "리틀엔디언 DWORD, TagID가 하위 10비트"라고 명시적으로 쓰이진 않으나 그림 45 구조 및 구현체 관행상 bits 0-9 TagID, 10-19 Level, 20-31 Size. [INF]

### Gaps
- 레벨 필드의 정확한 값(특히 컨트롤 내부 문단 리스트 안의 문단 level이 부모+1로 증가하는지)은 스펙 텍스트에서 명시적으로 확인하지 못함; hwplib의 `upRecordLevel` 방식 [CODE]에 의존.

## 4. 최소 유효 문서(Minimum Viable Document)

### Takeaway
스펙은 최소 구성을 규정하지 않는다. 검증된 선례는 hwplib BlankFileMaker(한컴 호환 빈 문서 생성)와 hwpers의 from-scratch writer. 첫 문단 하나에 `secd` + `cold` 확장 컨트롤 2개와 0x0D를 넣은 17글자 문단이 핵심.

### Cited Findings
- BlankFileMaker 생성 순서: FileHeader(5.0.3.4, compressed) → DocumentProperties(구역 1, 모든 시작번호 1, 캐럿 0) → FaceName, BorderFill, CharShape, TabDef, Numbering, ParaShape, Style 추가 → CompatibleDocument(HWPCurrent=0) → LayoutCompatibility(모두 0) → Section 1개 + EmptyParagraph → Scripts. [BlankFileMaker.java] [CODE]. 이력: "누락된 BorderFill 추가(2021.02)" — BorderFill 부재가 실제 문제를 일으켰음을 시사. [hwplib README](https://github.com/neolord0/hwplib) [CODE/이력]
- EmptyParagraphAdder: PARA_HEADER nchars=17, controlMask=4, lastInList=true, paraShapeId=3, styleId=0, divide sort 3, charShape 수 1, rangeTag 0, lineAlign 수 1, instanceId 0; PARA_TEXT = secd 확장문자 + cold 확장문자(+0x0D); PARA_CHAR_SHAPE (pos 0, id 0) 1개; PARA_LINE_SEG 1개(startPos 0, y 0, lineHeight 1000, textHeight 1000, baseline 850, lineSpace 600, columnStart 0, segWidth 42520, tag 393216 = 0x60000); 그 후 SectionDefine, ColumnDefine 컨트롤. [EmptyParagraphAdder.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/tool/blankfilemaker/EmptyParagraphAdder.java) [CODE]
- SectionDefineAdder 기본값: CTRL_HEADER(secd): 속성 0, 단 간격 1134, 세로/가로 줄맞춤 0, 기본 탭 간격 8000, 번호문단모양 ID 1, 시작번호 0들; PAGE_DEF: 59528×84188(A4), 좌우 8504, 위 5668, 아래 4252, 머리말/꼬리말 4252, 제본 0; FOOTNOTE_SHAPE 2개(각주/미주, 구분선 길이 -1 vs 14692344 등); PAGE_BORDER_FILL 3개(양쪽/짝/홀, 속성 1, 간격 1417, borderFillId 1). [SectionDefineAdder.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/tool/blankfilemaker/SectionDefineAdder.java) [CODE]. 스펙: 구역정의 하위 PAGE_DEF 40B, 각주/미주 모양 각 26B, 쪽테두리/배경 12B(표 129, 135), 단 정의 `cold` 12+2×cnt B(표 138). [SPEC]
- 스펙 요건: "각 구역의 첫 문단에는 구역 정의, 각 단 설정의 첫 문단에는 단 정의 레코드가 저장된다"; 각 구역 끝에 확장 바탕쪽 정보가 저장될 수 있음. [SPEC §3.2.3]
- hwpers: 각 섹션을 하드코딩 secd 문단(nchars=17, 코멘트 "NOT last!")으로 시작하고 이어서 내용 문단 작성. [hwpers serializer.rs] [CODE]
- hwplib 빈 파일 문서 템플릿: 이 방식은 한컴 실기 검증을 거쳐 널리 사용됨(Issue 이력상 지속 유지보수). 다만 "한컴에서 열림"이 README에 명시적으로 보증된 문구는 이번 조사에서 확인 못함.

### Inferences
- [INF] 17 = secd(8 WCHAR) + cold(8 WCHAR) + 0x0D(1). controlMask 4 = 1<<2 (제어문자 코드 2 = 구역/단 정의, 스펙 "control mask = (1<<ctrlch) 조합"과 일치).
- [INF] 가장 위험이 적은 구현 전략: (A) hwplib BlankFileMaker 출력을 바이트 단위 골든 템플릿으로 삼아 DocInfo/Section0 구조를 복제하고, 문단을 그 뒤에 추가 (B) 한컴에서 저장한 빈 문서를 템플릿으로 내장. 전적으로 새로 설계하려면 BorderFill/CharShape/ParaShape/Style/TabDef/Numbering 각 최소 1개 이상 필요(ParaShape ID 3, NumberingId 1, BorderFillId 1 등 기본 참조값이 존재해야 함).

### Gaps
- BorderFill 1개만, 또는 Numbering 0개로도 열리는지 등 "진짜 최소" 경계는 이분 탐색 자료 없음.

## 5. 일관성 규칙 (쓰기 시 유지해야 할 파생 데이터)

### Takeaway
(1) ID_MAPPINGS 개수 = 실제 레코드 수, (2) 모든 ID 참조는 DocInfo 범위 내(0-base), (3) PARA_HEADER의 개수 필드들은 후속 레코드와 일치, (4) PARA_TEXT의 제어문자 8-WCHAR 규칙과 nchars 일치, (5) PARA_LINE_SEG는 사실상 필수(보고 상), 값은 더미로 두면 한컴이 재계산한다는 보고.

### Cited Findings
- ID_MAPPINGS(18×INT32) 인덱스 [SPEC 표 16]: 0 BinData, 1~7 글꼴(한글/영어/한자/일어/기타/기호/사용자), 8 BorderFill, 9 CharShape, 10 TabDef, 11 Numbering, 12 Bullet, 13 ParaShape, 14 Style, 15 MemoShape(5.0.2.1+), 16 변경추적(5.0.3.2+), 17 변경추적 사용자(5.0.3.2+). 표 15 말미: "doc version에 따라 가변".
- hwpers 코드 주석: "ID_MAPPINGS counts must EXACTLY match the number of actual records that follow"; 이 구현은 모든 글꼴을 한글 범주에 몰아 넣음. [hwpers serializer.rs] [CODE] (※ 모든 언어 슬롯이 같은 face를 가리킨다면 동작하나 범주별 개수와 CHAR_SHAPE 안 faceId 해석이 일치해야 함 [INF])
- PARA_HEADER(24B) [SPEC 표 58]: UINT32 nchars(`if (nchars & 0x80000000) nchars &= 0x7fffffff`), UINT32 control mask(1<<ctrlch 조합), UINT16 문단모양 ID, UINT8 스타일 ID, UINT8 단나누기 종류(0x01 구역 나누기, 0x02 다단 나누기, 0x04 쪽 나누기, 0x08 단 나누기), UINT16 글자모양 정보 수, UINT16 range tag 수, UINT16 줄 align(=LINE_SEG) 수, UINT32 instance ID, UINT16 변경추적 병합 여부(5.0.3.2+).
- 스펙은 bit31의 의미(마지막 문단 표시)를 명시하지 않고 마스킹 규칙만 기재. 구현체는 이를 "리스트의 마지막 문단"(lastInList)으로 사용: hwplib `header.setLastInList(true)`, hwpers `char_count | 0x80000000 // lastInList = true`. [EmptyParagraphAdder.java], [hwpers serializer.rs] [CODE]. 즉 각 문단 리스트(섹션, 셀, 머리말 등)의 마지막 문단에만 설정.
- PARA_TEXT: WCHAR×nchars, 0x0D로 끝남; 텍스트 수가 0이면(원문: "텍스트의 수가 1 이상이면...그렇지 않을 경우 PARA_BREAK로 문단 생성") 실질적으로 PARA_TEXT 레코드가 없을 수 있음 [SPEC 4.3.1]. 문단 글자 모양: 최소 1개, 첫 pos는 반드시 0. [SPEC 4.3.3]
- 제어문자(코드 0-31) [SPEC 표 6]: char형(크기 1): 0(unusable), 10(줄 끝), 13(문단 끝), 24(하이픈), 30(묶음 빈칸), 31(고정폭 빈칸); inline형(크기 8 WCHAR): 4(필드 끝), 5-7, 8(title mark), 9(탭), 19-20; extended형(크기 8 WCHAR, 코드 + 4B ctrl ID + 8B 나머지 + 코드 반복 구조로 알려짐; 별도 오브젝트가 컨트롤 레코드로 뒤따름): 1, 2(구역/단 정의), 3(필드 시작), 11(그리기 개체/표), 12, 14, 15(숨은 설명), 16(머리말/꼬리말), 17(각주/미주), 18(자동번호), 21(페이지 컨트롤), 22(책갈피), 23(덧말/글자겹침). "8개의 ch"를 차지하므로 nchars에 8로 산입. [SPEC §3.2.3] — 탭(9)도 inline 8 WCHAR 형태임에 유의(파서가 읽을 때 구현체별 처리: [INF]).
- 컨트롤 ID는 MAKE_4CHID('s','e','c','d') = (a<<24)|(b<<16)|(c<<8)|d, 컨트롤 레코드는 CTRL_HEADER(4B ctrl ID + 컨트롤별 속성). 개체 컨트롤: 'tbl ', '$lin', '$rec', '$ell', '$arc', '$pol', '$cur', 'eqed', '$pic', '$ole', '$con'. [SPEC 표 64, 67, 128]
- PARA_LINE_SEG(36B/줄) [SPEC 표 62]: UINT32 텍스트 시작 위치, INT32 줄 세로 위치, 줄 높이, 텍스트 부분 높이, 베이스라인까지 거리, 줄간격, 컬럼에서의 시작 위치, 세그먼트 폭, UINT32 tag(bit0 페이지 첫 줄, bit1 컬럼 첫 줄, bit16 빈 세그먼트, bit17 줄 첫 세그먼트, bit18 줄 마지막 세그먼트, bit19 auto-hyphenation, bit20 indentation 적용, bit21 문단 머리모양 적용, bit31 구현 편의). 스펙 설명: "문단의 각 줄을 출력할 때 사용한 Cache 정보".
- PARA_LINE_SEG 처리에 대한 보고(상충):
  - hwpkit(Python 라이브러리, 2025-26): LINE_SEG 레코드를 그대로 두면 "새 텍스트가 한 줄에 겹쳐 그려짐", 레코드 삭제하면 "한컴이 손상 파일로 거부"(필수), 다중 세그먼트를 만들어도 마지막 세그먼트에 겹침, **36바이트 전부 0으로 교체하면 한컴이 PARA_CHAR_SHAPE 메트릭으로 재계산** — 이것이 해결책. [hwpkit GOTCHAS.md](https://raw.githubusercontent.com/psychofict/hwpkit/main/docs/GOTCHAS.md) [COMM]
  - pyhwp: LineSeg가 없을 때(배포용 문서의 더미 BodyText) 모든 필드 0의 "더미 LineSeg"를 읽기용으로 합성. 이는 읽기측 대응이며 한컴 쓰기 검증은 아님. [pyhwp xmlmodel.py](https://raw.githubusercontent.com/mete0r/pyhwp/master/src/hwp5/xmlmodel.py) [CODE]
  - hwplib: 필드 값 설정 시 "해당 문단의 LineSeg 삭제"(2021.8.27) 기능이 존재 → LineSeg 삭제 후에도 한컴이 열고 재계산한다는 증거로 해석 가능하나 README는 손상 여부를 서술 안 함. [hwplib README] [CODE/이력] — hwpkit의 "삭제하면 손상" 주장과 충돌 가능(문단당 lineAlign 수 필드를 0으로 함께 갱신했는지 등 조건 차이일 수 있음 [INF]).
  - hwpers/hwplib 빈 문서: 고정 더미 값(height 1000, baseline 850, spacing 600, width 42520, tag 0x60000)을 문단마다 기록 — 실제 레이아웃 계산 없음. [CODE]
  - HWPX 쪽 사례(md2hwp, HWP 바이너리 아님): linesegarray에 세그먼트 1개만 두면 한컴이 줄바꿈을 재계산하지 않아 자간 압축으로 한 줄에 몰아넣음; 일반 문단에서 linesegarray 자체를 제거하여 해결. [md2hwp Line_Wrapping_Fix.md](https://app.unpkg.com/md2hwp@1.2.7/files/docs/Line_Wrapping_Fix.md) [COMM] (HWPX는 바이너리와 플래그 비트 의미가 다르므로 직접 적용 불가 [INF]).
- hwpkit 추가 주의: 원래 비어 있던 문단은 chars==1이고 PARA_TEXT 레코드가 **없음**; 이를 chars==1 + PARA_TEXT(`\r`)로 바꾸면 다른 표 셀 편집과 결합 시 "손상" 판정. 해결: 빈 문단은 PARA_TEXT 생략. [hwpkit GOTCHAS.md §4] [COMM, 경험적 이분 탐색 결과 제시]
- hwpkit 추가: CHAR_SHAPE의 글꼴 슬롯 7개(한글/영문/한자/일어/기호/사용자/기타)에 각각 faceId; 한컴 툴바 글꼴 변경이 한 슬롯에만 반영되는 UX 이슈. 쓰기 시 7슬롯 모두 유효 faceId로 채워야 함. [hwpkit GOTCHAS.md §3] [COMM]; 스펙 CHAR_SHAPE 72B(표 33). [SPEC]
- 그림 크기 단위: HWPUNIT=1/7200 inch, 96dpi 기준 1px=75 HWPUNIT. [hwpkit GOTCHAS.md §5] [COMM]; HWPUNIT 정의는 [SPEC 표 1]

### Inferences
- [INF] 안전한 PARA_LINE_SEG 전략 우선순위: ① 문단당 정확히 1개(lineAlign 수=1) 세그먼트를 항상 쓰고 ② 값은 hwpkit식 전부 0(재계산 유도) 또는 hwplib식 더미(1000/850/600/42520)를 쓰되, 두 방식을 실제 한컴(최소 최신 버전 1종)으로 A/B 테스트. 레코드 생략은 "손상" 위험(hwpkit)이 있어 피함.
- [INF] 문단 내 tag의 bit 값 0x60000(= bit17,18: 줄 첫/마지막 세그먼트)이 hwplib/hwpers의 더미값에 사용됨 — 더미를 쓸 거면 이 값을 따를 것.
- [INF] 본 writer가 반드시 자체 검증할 항목: (a) Σ(WCHAR 수, 확장/inline 컨트롤은 8로 환산, 마지막 0x0D 포함) = nchars & 0x7fffffff, (b) controlMask = OR(1<<ctrlcode), (c) charShape/rangeTag/lineSeg 개수 = 후속 레코드 수, (d) ctrlchar 개수 = 후속 CTRL_HEADER 개수 및 순서, (e) 각 리스트의 마지막 문단만 bit31, (f) 각 레벨 정합성, (g) ID 참조 범위.

### Gaps
- instanceID가 0이어도 되는지(hwplib 빈 문서는 0) 및 한컴이 중복 ID를 허용하는지 미확인.
- LINE_SEG 삭제 vs 0채움 vs 더미값의 한컴 버전별 동작 차이는 이번에 재현 못함(1차 실험 없음).
- 스펙은 bit31의 의미를 설명하지 않음 → lastInList는 구현체 관행.

## 6. 표·이미지·리스트/번호·머리말/꼬리말·각주·필드/하이퍼링크 추가 주의

### Takeaway
이들은 "CTRL_HEADER + 공통 개체 속성 + LIST_HEADER(문단 리스트) + 자식 문단" 구조라 레벨·개수 불일치 위험이 크다. 이번 조사에서는 스펙 구조와 구현체의 범위 정도만 확인했고, 한컴 거부 사례는 제한적.

### Cited Findings
- 표/그림 등 개체: 확장 컨트롤(코드 11) + CTRL_HEADER(ctrl ID 'tbl ' 등, 개체 공통 속성) + TABLE 레코드 + 셀마다 LIST_HEADER(+셀 속성) + 셀 안 문단들. LIST_HEADER 6B(문단 수 INT16, 속성 UINT32: 텍스트 방향, 줄바꿈, 세로정렬). [SPEC 표 65, 67, §4.3.9]
- 그림: BIN_DATA(DocInfo, type EMBEDDING=1, 확장자 문자열 jpg/bmp/gif 등, binary data ID) → BinData 스토리지의 스트림 + SHAPE_COMPONENT + SHAPE_COMPONENT_PICTURE(스토리지의 BinData ID 참조). BIN_DATA 속성 bit4-5: 0 스토리지 기본 모드 따름, 0x10 무조건 압축, 0x20 무조건 비압축; bit8-9 상태(0 미접근, 0x100 성공, 0x200 실패). [SPEC 표 17, 18]
- hwpers: 하이퍼링크(URL/이메일/파일/북마크), 머리말/꼬리말+쪽번호, 표(스타일, 셀 병합) 작성을 지원하나 "일부 고급 표 기능은 구버전 한글에서 동작하지 않을 수 있음", 쓰기 시 압축 미지원으로 표기된 시점 있음(README, 버전별 상이), 도형·차트·수식·양식·메모·변경추적 미구현. [hwpers README](https://docs.rs/crate/hwpers/latest/source/README.md) [CODE]
- hwplib는 컨트롤 복사·추가(문단 추가 시 컨트롤/메모 복사 누락 이력 등) 이슈 이력이 있으며(예: `CtrlHeaderGso.copy()` 오류 Issue 252 수정), 도형/표 쓰기는 지원. [hwplib README](https://github.com/neolord0/hwplib)
- 필드(하이퍼링크 등): 필드 시작(코드 3, extended) ~ 필드 끝(코드 4, inline) 쌍, CTRL_HEADER ctrl ID 'klh'류(하이퍼링크 '%hlk'), CTRL_DATA로 필드 이름/하이퍼링크 파라미터 셋 저장. [SPEC 표 66, 128] (정확한 ID 문자열은 PDF 표 128 참조; 이번에 전체 확인 안 함)

### Inferences
- [INF] 표 셀 편집 시 hwpkit 사례처럼 "빈 문단 PARA_TEXT 생략" 규칙과 LINE_SEG 재계산 문제는 셀 내부 문단에서 특히 민감(표 높이/셀 높이 캐시도 존재). 표를 생성할 때 TABLE 레코드의 행/열 수, 셀 주소/병합 span, 셀 폭 합계와 개체 공통 속성 크기가 서로 일치해야 한다고 보는 것이 안전(스펙 표 상세 필드 미정독).

### Gaps
- 표/그림/머리말/각주/필드 생성 시 한컴이 "손상"으로 거부한 구체적 사례와 원인은 공개 자료에서 찾지 못함(hwpkit GOTCHAS 4번 외).
- gso(그리기 개체) 쓰기 시 SHAPE_COMPONENT 내 변환 행렬, 개체 인스턴스 ID/ z-order 필드 등 세부 일관성 규칙은 이번 범위에서 미조사.

## 7. 텍스트 인코딩 / 특수문자

### Cited Findings
- 문자열은 UTF-16LE. [SPEC §1]
- 탭=코드 9(inline, 8 WCHAR 소비), 줄 끝(line break)=코드 10(char형, 1 WCHAR), 문단 끝=코드 13(char형, 문단 마지막에 필수적으로 위치), 하이픈 24, 묶음 빈칸 30, 고정폭 빈칸 31. [SPEC 표 6]
- 코드 0-31 문자는 특수 용도이므로 일반 텍스트 안에 우연히 그 값이 들어가면 안 된다(제어문자 취급됨). [SPEC §3.2.3 "문자 코드가 0-31인 문자들은 특수 용도"]

### Inferences
- [INF] 쓰기 시 사용자 텍스트에서 \n → 문단 분리(0x0D 종결 문단) 또는 코드 10; \t → 8 WCHAR inline 탭 시퀀스(코드 9 + 6 WCHAR 정보 + 코드 9 반복 형태가 파서들의 통상 구현이나 이번에 PDF에서 바이트 레이아웃은 직접 확인하지 못함); 0-31 범위 문자는 제거/치환. BMP 밖 문자는 서로게이트 쌍 2 WCHAR로 nchars에 2 산입.

### Gaps
- 탭 inline 8 WCHAR 내부 구성 바이트(스펙 그림)의 정확한 값은 텍스트 추출에서 확인 못함.

## 8. \005HwpSummaryInformation

### Cited Findings
- OLE Summary Information 속성 집합. 한컴 정의 속성: Title(2), Subject(3), Author(4), Keywords(5), Comments(6), LastSavedBy(8), RevNumber(9), LastPrinted(0xB, FILETIME), Create time(0xC), LastSave time(0xD), PageCount(0xE, VT_I4), 사용자 정의 HWPPIDSI_DATE_STR(0x14, VT_LPSTR), HWPPIDSI_PARACOUNT(0x15, VT_I4). 자세한 형식은 MSDN(Summary Information Property Set) 참조. [SPEC §3.2.4 표 7]
- hwpers writer는 SummaryInformation 스트림을 만들지 않으며, hwplib BlankFileMaker 코드에도 없음(코드 상). [hwpers serializer.rs], [BlankFileMaker.java] [CODE]

### Inferences
- [INF] 선택 사항일 가능성이 높다(두 구현체가 생략). 단, 한컴이 저장하는 파일에는 존재하므로 문서 메타데이터 보존이 목적이면 MS-OLEPS 형식으로 작성해야 함. 한컴 열기 시 필수 여부는 실기 확인 필요.

### Gaps
- 두 구현체가 SummaryInformation 없이 만든 파일이 실제 한컴에서 정상 열리는지 직접 근거 없음(hwpers는 한컴 호환성 보증 문구를 못 찾음).

## 9. PrvText / PrvImage

### Cited Findings
- PrvText: 미리보기 텍스트(유니코드), PrvImage: BMP 또는 GIF(스펙 §3.2.6-7). [SPEC] (실제로 PNG를 쓰는 한컴 버전이 있다는 보고가 있으나 이번 조사에서 1차 확인 못함)
- hwpers는 PrvText에 본문 첫 ~1000자 기록, PrvImage는 빈 스트림을 "호환성을 위해 필수" 코멘트와 함께 생성. [hwpers serializer.rs] [CODE]
- 스펙은 필수 여부 미기재.

### Inferences
- [INF] 선택 사항일 가능성이 있으나 hwpers 작성자가 "required for compatibility"라 주석했으므로 빈 스트림이라도 만들어 두는 편이 안전. 최소 비용으로 1x1 BMP/GIF 또는 빈 스트림 + 실기 테스트.

### Gaps
- PrvImage 부재/빈 스트림 시 한컴 동작은 실기 테스트 자료 없음.

## 10. 배포용 문서 / 암호 문서

### Cited Findings
- FileHeader bit1(암호), bit2(배포용), bit4(DRM), bit8/10(공인인증서 암호/DRM); EncryptVersion; DocInfo HWPTAG_DISTRIBUTE_DOC_DATA(256B) "배포용 문서에서는 모든 스트림에 배포용 문서 데이터가 들어간다". [SPEC 표 3, 53]
- 스펙은 "배포용 문서에 관해서는 별도의 문서에서 설명"한다고 명시, ViewText/AES-128 키 유도는 이 PDF에 서술 없음(grep 결과 ViewText·AES 문자열 부재). [SPEC "본 문서에 대하여"]
- pyhwp 소스 주석: 배포용 문서의 더미 BodyText에는 LineSeg 정보가 없음(pyhwp issue #33). [pyhwp xmlmodel.py] [CODE]
- hwplib는 암호화 문서의 읽기/쓰기를 지원하지 않음. [hwplib README](https://github.com/neolord0/hwplib) [CODE]

### Inferences
- [INF] 쓰기 지원 범위에서 암호/배포용/DRM 문서는 제외(플래그를 모두 0으로 쓰고, 입력이 해당 플래그를 가지면 에러 처리)하는 것이 합당. ViewText 및 키 유도(이른바 AES-128 ECB, 256B 데이터에서 SHA-1/키 추출)는 커뮤니티 역공학 지식이며 이번에 1차 출처를 확인하지 못해 본 노트에서는 사실로 단정하지 않음. 또한 배포용 문서 제작은 복제 제한 우회와 닿아 있어 법적/윤리적 검토 필요.

### Gaps
- ViewText 스트림 구조, AES 키 유도 절차의 신뢰할 만한 공개 문서(예: hwplib/pyhwp/hwp.js 소스 위치)는 이번 조사에서 직접 열람하지 못함 → 타 연구자(라이브러리 조사)에게 위임 권장.

## 11. 검증 전략 / 도구

### Cited Findings
- 도구 후보: pyhwp `hwp5proc`(레코드/XML 덤프, 출력 예시는 [hwp5proc.txt 예시](https://huggingface.co/spaces/ginigen/TeXray/blob/main/tests/cli_tests/hwp5proc.txt)); olefile(CFB 열람); hwplib(Java 읽기 후 재기록 Round-trip 샘플 `TestReWritingHWPFile.java`, 빈 파일 `Making_BlankFile.java`) [hwplib README]; hwpers/unhwp/kreuzberg 등 Rust 파서(레코드 구조 참고 구현); h2orestart(LibreOffice용 HWP 필터, Java, LineSeg 등 파서 소스: [HwpParagraph.java](https://sources.debian.org/src/h2orestart/0.7.10-1/source/HwpDoc/paragraph/HwpParagraph.java)); hwpforge는 HWP5 쓰기 미지원이며 HWP5→HWPX 변환과 audit/census CLI를 제공. [hwpforge README](https://docs.rs/crate/hwpforge/0.6.0/source/README.md)
- hwpkit: 문제를 "최소 편집만 적용 → 점진적으로 편집 추가하며 이분 탐색(bisect)"으로 격리하는 방법을 사용(GOTCHAS §4). [hwpkit GOTCHAS.md]

### Inferences
- [INF] 권장 검증 파이프라인: (1) 자체 writer 출력을 자체 reader + 독립 reader(pyhwp, hwplib)로 파싱, 레코드 트리·길이·개수 검증기(§5 [INF] 항목) 실행; (2) 한컴 저장 파일 → reader → writer → 바이트/레코드 단위 diff(라운드트립 동일성); (3) 한컴 오피스 실기(가능하면 Windows 한컴 2020/2022/2024)에서 열기·저장·PDF 변환 자동화 시도; (4) 퍼징형 이분 탐색(레코드 하나씩 제거/추가). 한컴 뷰어 없이 열기 검증이 어려우므로, 골든 템플릿 + 최소 변이 전략이 비용 대비 효과적.

### Gaps
- macOS/Linux에서 한컴 열기 자동 검증 방법(무료 뷰어 CLI 등)은 이번에 확인 못함.

## 12. 출처 신뢰도 요약 (작성자용 메모)
- 높음: 스펙 PDF 직접 인용(§1-5, 7-9).
- 중간: hwplib/hwpers 소스(동작 구현이나 "한컴 열림 보증"은 문서화돼 있지 않음). hwplib는 이력상 수년간 사용·수정된 점에서 신뢰도 상대적으로 높음.
- 낮음/주의: hwpkit GOTCHAS(v1.0.0, 단일 저자, 재현 절차 일부 제시, 단 "LINE_SEG 삭제 시 손상", "RB-tree 검증"은 외부 검증 없음), md2hwp(HWPX).
- 사실상 비교 불가한 충돌: LINE_SEG 삭제 가능성(hwplib 이력 vs hwpkit 주장). 반드시 실기 확인.
