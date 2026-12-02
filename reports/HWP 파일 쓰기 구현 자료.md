# HWP 쓰기, 스펙만으로는 열리지 않는다

HWP/HWPX 쓰기 구현의 출발점은 한컴 공개 스펙이다. 다만 스펙만으로는 "한글에서 열리는 파일"을 만들 수 없다. 한컴은 **HWP 5.0 본문 스펙 revision 1.3(2018-11-08)** 을 포함한 5종 문서를 무료로 열람하게 하고, 이를 참고해 개발한 제품에는 출처 고지를 요구한다. 쓰기를 금지하는 문구는 조사한 범위에서 없었다 ([Hancom 다운로드 센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)). 그러나 스펙은 필수 스트림, 레코드 불변식, 조판 캐시(LINE_SEG) 처리를 규정하지 않는다. 한컴은 이 암묵적 규칙을 엄격하게 검사하는 것으로 보고된다. 그래서 오픈소스 구현체 가운데 "한글이 열어 주는 HWP5 바이너리"를 낸 검증된 선례는, 한글이 만든 파일을 읽어 고쳐 저장하는 방식의 hwplib와 rhwp 정도다. 처음부터 합성하는 hwpers는 "손상" 보고가 있다. 2026-04 정부의 HWPX 전환 정책을 고려하면 **1순위는 HWPX 쓰기, 2순위는 HWP5 "템플릿 기반 수정 저장"**, 3순위는 HWP5 신규 합성이다. 모든 단계에 한글 실기 열림 검증을 넣어야 한다. 아래 내용은 공식 스펙의 사실, 구현자·커뮤니티 보고, 이 보고서의 추론을 구분해 표기한다. 조사 중 한컴 오피스로 직접 열어 본 실험은 없었다.

표기 규칙: **[스펙]** 공식 문서에서 확인, **[구현]** 오픈소스 코드·이슈에서 확인, **[보고]** 단일 구현자·블로그의 주장(재현 미검증), **[추론]** 조사자의 판단.

## 공식 자료는 5종 PDF와 모델 코드뿐이고, 이용 조건은 "고지 의무"가 핵심이다

### 문서 목록과 다운로드 경로

한컴 "HWP/OWPML 형식" 페이지는 HWP 3.0/HWPML, HWP 5.0, 배포용 문서, 수식, 차트의 5종을 HWP와 PDF로 제공한다. 2010-06-29에 HWP 2.x~5.x와 HWPML을 처음 공개했고 2014-10에 배포용 문서·수식·차트 보완 스펙을 냈다 ([Hancom 다운로드 센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)). 페이지 텍스트에는 문서별 직접 링크가 보이지 않아, 아래 URL은 검색과 직접 내려받기로 확인한 것이다.

| 문서 | 판본 | URL | 상태 |
|---|---|---|---|
| HWP 5.0 본문 | revision 1.3, 2018-11-08 | [PDF](https://cdn.hancom.com/link/docs/한글문서파일형식_5.0_revision1.3.pdf) | 내려받아 텍스트 추출 확인(811.5KB) |
| 수식 | revision 1.3 | [PDF](https://cdn.hancom.com/link/docs/한글문서파일형식_수식_revision1.3.pdf) | URL만 확인 |
| HWPML 3.0 | revision 1.2 | [PDF](https://cdn.hancom.com/link/docs/한글문서파일형식3.0_HWPML_revision1.2.pdf) | 구형 XML 포맷이며 HWPX가 아님 |
| 배포용 문서, 차트 | 미확인 | 위 페이지 | 파일명 패턴만 추정 가능 |

5.0 본문이 2018-11 이후 개정되지 않았을 가능성이 높지만 확정은 아니다 [추론]. 스펙 본문 자체가 "배포용 문서는 별도 문서에서 설명한다"고 밝히며, 이 PDF에는 ViewText나 AES 키 유도에 대한 서술이 없다 [스펙, 표 53과 "본 문서에 대하여"].

### HWPX의 근거는 KS X 6101이고 무료 XSD는 확인되지 않았다

HWPX의 표준은 KS X 6101(OWPML 문서 구조)이다. 2011-12-30 제정, 2015-07-28, 2018-11-08, 2024-10-30 개정 이력이 있다 ([국가표준인증통합정보시스템](https://www.standard.go.kr/KSCI/standardIntro/getStandardSearchView.do?ksNo=KSX6101)). 한컴 이사가 2025-11 콘퍼런스에서 3차 개정을 언급했다 ([전자신문](https://www.etnews.com/20251106000177)). 2026-11 보도에 따르면 KS X 6101은 ISO 20271 시리즈에서 ODF, OOXML과 함께 참고 문헌으로 거론된다 ([전자신문](https://www.etnews.com/20261111000090)). 한컴은 C++ OWPML 모델 `hancom-io/hwpx-owpml-model`(Apache-2.0)과 HWPX 검증기 `dvc`를 GitHub에 공개했다. 이 모델은 2023-10-24 이후 갱신이 없고 저장소 루트에 XSD도 없다 ([GitHub](https://github.com/hancom-io/hwpx-owpml-model), [hancom-io](https://github.com/hancom-io)). README가 "상세 스펙은 다운로드 페이지"라고 안내하지만 그 페이지의 5종 목록에는 OWPML 전용 문서가 없다. 따라서 **HWPX 쓰기에 쓸 무료 공식 스키마가 있는지는 미해결**이다. 현재 실질적인 머신 리더블 스키마는 hwpxlib의 Java 객체 모델과 한컴 C++ 모델이다 [추론] ([ObjectType.java](https://raw.githubusercontent.com/neolord0/hwpxlib/master/src/main/java/kr/dogfoot/hwpxlib/object/common/ObjectType.java)).

### 이용 조건과 필수 고지 문구

아래 조건은 한컴 페이지를 요약 모델로 읽은 결과다. 따라서 프로젝트 공개 전에 원문 전문을 직접 확인해야 한다 ([Hancom 다운로드 센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)).

- 열람은 누구나 가능하다. 복사·배포·게재·이용 시 한컴 저작권을 인정하고 조건에 동의해야 한다.
- 배포는 "원 내용이 일체 수정되지 않은 원본 또는 복사본"으로 제한되며 최신 스펙을 포함해야 한다. 스펙 PDF를 저장소에 넣지 말고 링크만 두는 편이 안전하다 [추론].
- 이 문서를 이용해 개발한 제품은 UI, 매뉴얼, 도움말, 소스코드(해당되는 것)에 공개 문서를 참고해 개발했다는 문구를 표기해야 한다.
- 개발 결과물의 저작권은 개발자에게 귀속된다. 한컴은 결과물의 정확성을 보증하지 않으며, 결과물을 근거로 배타적 권리를 주장하는 자에게 조치할 수 있다.
- 쓰기(저장)를 명시적으로 허용하거나 금지하는 문장은 확인되지 않았다. 고지를 지키는 한 위반으로 보이지 않는다는 것은 독해일 뿐 법률 검토가 아니다 [추론].

고지 문구는 출처마다 표기가 다르다. 현재 한컴 페이지에서 인용된 형태는 "본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다."이다. hwplib README는 "한글과컴퓨터의 HWP 문서 파일(.hwp)" 형태를 쓴다 ([hwplib](https://github.com/neolord0/hwplib)). 스펙 PDF 저작권 페이지를 읽은 조사는 "한글과컴퓨터의 글 문서 파일(.hwp)"로 옮겼다 [스펙 저작권 페이지, 요약 경유]. **세 표기가 서로 달라 어느 것이 현행 정본인지 원문 확인이 필요하다.** HWPX 구현에 같은 문구를 써야 하는지도 페이지가 명시하지 않는다. 안전책은 README, 소스 헤더, 해당 UI(있다면)에 현행 한컴 페이지 문구를 넣고, HWPX 쪽에는 "OWPML/HWPX 공개 자료를 참고했다"는 취지를 덧붙이는 것이다 [추론]. 선례로 hwplib는 Apache-2.0으로 읽기·쓰기 구현을 배포하면서 이 고지를 README에 두고 있다 ([hwplib](https://github.com/neolord0/hwplib)).

공식 SDK는 쓸 수 없는 대안이다. Hwp SDK는 한글 설치 없이 HWP/HWPX를 생성·저장할 수 있다고 소개되지만 상용이고 가격이 비공개다 ([Hancom Hwp SDK](https://www.hancom.com/en/product/sdk/hwpSdk)). HwpAutomation(COM) 래퍼 pyhwpx는 Windows와 한글 설치가 필수다 ([pyhwpx](https://github.com/martiniifun/pyhwpx)). 둘 다 오픈소스 라이브러리의 의존성으로는 부적합하고, COM 자동화는 검증 오라클로만 쓸 만하다 [추론].

## HWP 5.0 쓰기: CFB와 레코드 스트림은 단순하지만 암묵적 불변식이 함정이다

### 구조와 필수 요소

HWP 5.0은 Windows Compound File 안에 `FileHeader`(256바이트, 비압축), `DocInfo`, `BodyText/SectionN`(레코드 스트림, 압축 플래그 시 압축)을 담고, 문자는 UTF-16LE다 [스펙 §1, §3.1 표 2]. 구현체는 zlib 헤더 없는 raw deflate를 쓴다 ([hwpers serializer.rs](https://docs.rs/crate/hwpers/latest/source/src/writer/serializer.rs)) [구현]. 레코드 헤더는 TagID 10비트, Level 10비트, Size 12비트이고 Size가 모두 1이면 뒤에 DWORD 길이가 붙는다. HWPTAG_BEGIN은 0x10이다. 본문 태그 계산상 PARA_HEADER는 0x42이다 [스펙 §4.1, 표 13, 57]. FileHeader에는 버전과 속성 비트(0 압축, 1 암호, 2 배포용, 4 DRM 등)가 들어간다. 버전의 PP·rr 자리는 레코드와 필드 추가를 뜻하고, PARA_HEADER의 변경추적 필드는 5.0.3.2 이상에서만 존재하는 식으로 버전 조건부 필드가 있다 [스펙 표 3].

스펙은 어떤 스트림이 필수인지 말하지 않는다. 가장 믿을 만한 최소 구성은 hwplib `BlankFileMaker`다. 이 클래스는 버전 5.0.3.4, 압축 on으로 FileHeader, DocInfo(FaceName·BorderFill·CharShape·TabDef·Numbering·ParaShape·Style 등), Section 1개와 빈 문단, 그리고 Scripts 스트림을 만든다 ([BlankFileMaker.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/tool/blankfilemaker/BlankFileMaker.java)) [구현]. 이 코드의 변경 이력에는 "누락된 BorderFill 추가(2021.02)"와 "손상된 스크립트 메시지 오류 수정(Issue 281, 2025.03)"이 있어, 빠뜨린 요소가 실제 문제를 일으켰다는 정황이 된다 [구현/이력]. 빈 문서의 첫 문단은 nchars=17(구역 정의 확장 컨트롤 8 + 단 정의 8 + 0x0D), controlMask=4이고, 구역 정의에는 PAGE_DEF(A4 59528×84188), 각주·미주 모양 2개, 쪽 테두리 3개가 따른다 ([EmptyParagraphAdder.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/tool/blankfilemaker/EmptyParagraphAdder.java), [SectionDefineAdder.java](https://raw.githubusercontent.com/neolord0/hwplib/master/src/main/java/kr/dogfoot/hwplib/tool/blankfilemaker/SectionDefineAdder.java)) [구현]. 메인테이너는 `BlankFileMaker` 결과에 `addNewParagraph()`만 호출하면 속성이 비어 한글에서 열리지 않는다고 답했다 ([hwplib #287](https://github.com/neolord0/hwplib/issues/287)). 같은 메인테이너는 양식 hwp를 한글로 만든 뒤 읽어서 변경분만 반영해 저장하는 방식을 가장 좋다고 권한다 ([hwplib #289](https://github.com/neolord0/hwplib/issues/289)). 이 권고가 이 프로젝트 전략의 근거다.

### 쓰기 시 반드시 맞춰야 할 일관성 규칙

스펙과 구현체에서 확인된 규칙은 다음과 같다 [스펙/구현].

- ID_MAPPINGS의 개수는 이어지는 실제 레코드 수와 정확히 일치해야 한다. 코드 주석은 "must EXACTLY match"라고 적는다.
- 모든 ID 참조(글자 모양, 문단 모양, 스타일, 테두리/배경)는 DocInfo 범위 안에 있어야 한다.
- PARA_HEADER의 nchars는 WCHAR 수다. 확장·인라인 컨트롤은 8로 환산해 넣고, 문단은 0x0D로 끝난다. bit31은 스펙에 마스킹 규칙만 있고, 구현체는 이를 "리스트의 마지막 문단"으로 쓴다(스펙에 의미 설명 없음).
- controlMask는 컨트롤 코드의 `1<<code` 조합이고, 글자 모양·range tag·line seg 개수는 후속 레코드 수와 맞아야 한다. 첫 글자 모양 위치는 0이다.
- 레벨은 PARA_HEADER가 0이고 하위 레코드가 +1이다.
- 코드 0-31은 특수 용도라 일반 텍스트에 섞이면 제어문자로 취급되므로 제거하거나 치환해야 한다.

스펙 내부에도 불일치가 있다. 표 4/5는 DOCUMENT_PROPERTIES 30B, ID_MAPPINGS 32B, PARA_HEADER 22B라고 적지만 상세 표는 26B, 72B(18×INT32), 24B이고 실제 구현체는 후자를 쓴다 [스펙 + 구현]. Go 패키지 hwprec의 저자는 표 셀에서 스펙(표 65+표 80)과 달리 셀 속성이 offset 6이 아니라 8에서 시작하고(822개 셀 중 406개가 어긋남), 리스트 문단이 LIST_HEADER와 같은 레벨에 저장된다고 보고했다. 한글 5.0.5.0이 만든 단일 샘플 기준이다 ([hwprec](https://pkg.go.dev/github.com/doxuta/hwprec)) [보고]. 따라서 스펙 PDF는 1차 근거로 쓰되, 실제 한글 파일과의 바이트 대조가 필수다 [추론].

### 가장 위험한 함정 세 가지

첫째는 **PARA_LINE_SEG(조판 캐시)** 이고, 보고가 서로 충돌한다. hwpkit(Python, 단일 저자)은 레코드를 삭제하면 한컴이 손상 파일로 거부하고, 36바이트를 전부 0으로 채우면 한컴이 글자 모양 메트릭으로 재계산한다고 주장한다 ([hwpkit GOTCHAS.md](https://raw.githubusercontent.com/psychofict/hwpkit/main/docs/GOTCHAS.md)) [보고]. 반면 hwplib는 "문단의 LineSeg 삭제" 기능이 있고 메인테이너는 한글이 LineSeg가 없으면 다시 계산한다고 추측한다(추측임을 밝힘) ([hwplib #312](https://github.com/neolord0/hwplib/issues/312)) [구현]. hwplib와 hwpers의 빈 문서는 고정 더미값(높이 1000, 베이스라인 850, 줄간격 600, 폭 42520, tag 0x60000)을 쓴다 [구현]. 조건 차이(문단당 lineAlign 수 갱신 여부)일 수도 있다 [추론]. 이 충돌은 한글 실기 A/B 테스트로만 해소된다.

둘째는 **자체 파서로 재읽기해도 한컴이 거부하는 경우**다. rhwp는 SectionDef의 CTRL_DATA 중복 직렬화로 macOS 한글 Viewer와 Windows 한글 2024에서 "파일이 손상되었습니다"가 나왔고 자체 재파싱은 성공했다 ([rhwp #3507](https://github.com/edwardkim/rhwp/issues/3507)). 편집으로 만든 글상자의 SHAPE_COMPONENT에서 글상자 비트(0x0100_0000)가 빠져 한컴 2024가 거부했다. 같은 문서를 HWPX로 저장하면 정상이었다 ([#8172](https://github.com/edwardkim/rhwp/issues/8172)). 빈 머리말·꼬리말(새 문단 `char_count=0`)은 웹한글기안기에서 열리지 않았다 ([#7459](https://github.com/edwardkim/rhwp/issues/7459)) [구현/이슈]. 한컴이 control의 자식 레코드 계약을 엄격히 검사한다는 해석이 이슈에서 직접 거론된다 [보고]. hwpkit은 원래 비어 있던 문단에 PARA_TEXT(`\r`)를 새로 넣으면 다른 편집과 결합해 "손상"이 되므로 빈 문단은 PARA_TEXT를 생략해야 한다고 보고한다 [보고].

셋째는 **CFB 컨테이너**다. hwpkit은 한컴이 열 때 MS-CFB 디렉터리 red-black tree의 정렬 불변식을 검증하며 이름 비교(길이 우선, 대소문자 무시)가 틀리면 손상 처리된다고 주장한다. 이는 단일 출처다 [보고]. 반면 hwpers는 Rust `cfb` crate를 V3(512B 섹터)로 쓴다 ([docs.rs/cfb](https://docs.rs/cfb/latest/cfb/)) [구현]. 지금까지 근거가 가장 많은 선택은 이 조합이다 [추론]. Python olefile은 같은 길이 재기록만 허용해 쓰기용으로 부족하다는 보고가 있다 [보고]. 스트림 이름에 제어문자가 들어가는 `\005HwpSummaryInformation`을 라이브러리가 처리하는지도 확인해야 한다 [추론].

그 밖에 확인된 사항이 있다. PrvText와 PrvImage는 스펙에 필수 여부가 없고, hwpers는 빈 PrvImage를 "호환성에 필요"하다는 주석과 함께 생성한다. SummaryInformation은 hwplib와 hwpers 모두 생성하지 않는다 [구현]. CHAR_SHAPE의 글꼴 슬롯 7개는 모두 유효한 faceId로 채워야 한다는 보고가 있다 [보고]. 암호·배포용·DRM 문서는 hwplib도 지원하지 않으므로 쓰기 범위에서 제외하고 입력에 해당 플래그가 있으면 오류로 거부하는 것이 합당하다 [추론]. 배포용 문서 제작은 복제 제한 우회와 닿으므로 법적·윤리적 검토도 필요하다.

## HWPX 쓰기: XML이라 디버깅은 쉽지만 규격과 한글의 실제 동작이 어긋난다

HWPX는 ZIP 안의 XML이다. 서드파티 writer들이 수렴한 패턴은 `mimetype`(`application/hwp+zip`)을 첫 엔트리에 STORED(무압축)로 쓰고, 이어서 `version.xml`, `META-INF/container.xml`, `Contents/content.hpf`, `Contents/header.xml`, `Contents/section0.xml`을 두며 나머지는 Deflate로 압축하는 것이다 ([jw-hwp-core writer.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/writer.rs), [hwpx-skill](https://raw.githubusercontent.com/jkf87/hwpx-skill/main/README.md)) [구현]. 이는 여러 구현이 수렴한 관행이지 한컴의 공식 요구사항으로 확인된 것이 아니다. container.xml의 rootfile은 `Contents/content.hpf`, 미디어 타입은 `application/hwpml-package+xml`이다 [구현]. hwpxlib `BlankFileMaker`는 settings.xml, version.xml, container.xml, content.hpf, header.xml, section0.xml을 만든다 ([BlankFileMaker.java](https://raw.githubusercontent.com/neolord0/hwpxlib/master/src/main/java/kr/dogfoot/hwpxlib/tool/blankfilemaker/BlankFileMaker.java)). hwpxlib 변경 이력에는 manifest.xml 없이도 처리한다는 항목이 있다 ([hwpxlib](https://github.com/neolord0/hwpxlib)). 한컴이 저장한 version.xml 원문과 content.hpf의 정확한 필수 요소는 확인하지 못했다.

네임스페이스는 `http://www.hancom.co.kr/hwpml/2011/{paragraph,section,head,core,version}`(접두사 hp, hs, hh, hc, hv)만 확인됐다. jw-hwp-core는 코드 주석에서 이 선언을 루트 요소에 모두 넣어야 한다고 적었다("한글 Office strict-rejects files missing these"). hwpx-skill은 빌드 후 `fix_namespaces.py` 실행을 필수 절차로 둔다 ([xml_gen.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/xml_gen.rs)) [보고]. 범용 XML 직렬화기가 접두사를 임의로 바꾸는 동작을 피하고, 접두사를 고정하는 것이 안전하다 [추론]. 2016 이후 네임스페이스는 확인하지 못했다.

본문은 header.xml의 refList(글꼴, 테두리/배경, 글자 모양, 탭, 번호, 글머리표, 문단 모양, 스타일)를 ID로 참조한다. 참조가 어긋나면 오류 없이 서식만 사라진다는 보고가 있으나 근거는 검색 스니펫 수준이다 ([wikidocs](https://wikidocs.net/393350)) [보고]. 조판 캐시인 `hp:linesegarray`는 여러 구현이 제거하는 쪽으로 수렴한다. python-hwpx는 문단 내용이 바뀌면 줄 레이아웃을 지워 한글이 열 때 재계산하게 한다 ([python-hwpx](https://raw.githubusercontent.com/airmang/python-hwpx/main/README.md)). hwpx-skill도 텍스트 치환 후 linesegarray를 제거한다. md2hwp 메모는 세그먼트가 1개뿐인 낡은 캐시가 있으면 한글이 줄바꿈을 재계산하지 않았다고 전한다 ([Line_Wrapping_Fix.md](https://app.unpkg.com/md2hwp@1.2.7/files/docs/Line_Wrapping_Fix.md)) [보고]. 다만 검증 범위가 좁다. python-hwpx는 macOS 한글 12.30.0에서 72개 문서 열림만 보고했고 Windows는 미검증이다 [보고]. 이 보고들은 HWPX 쪽이고 HWP5 바이너리에 그대로 적용할 수 없다 [추론].

그 밖의 함정으로는 규격 철자와 실제 출력의 불일치가 있다. hwpxlib는 제어 태그를 `hp:hyphen`에서 `hp:hypen`으로 바꿨다(2026.08.31). 구버전과 신버전 한글의 settings.xml `configitemset` 구조도 달라 2023.04에 수정됐다 ([hwpxlib](https://github.com/neolord0/hwpxlib)) [구현]. 한컴은 `4294967295`(u32::MAX)를 "inherit/auto" 센티넬로 쓴다 ([hwpforge](https://docs.rs/crate/hwpforge-smithy-hwpx/0.2.0/source/src/schema/mod.rs)) [보고]. hwp2hwpx 이력에는 서로게이트 쌍이 U+FFFD로 렌더되는 문제, 표 테두리선 스타일 뒤바뀜, 짝 없는 fieldEnd 예외가 있고, 2026-10-26의 PR#18은 한글 저장본과 비교해 변환 차이 10가지를 고쳤다 ([hwp2hwpx](https://github.com/neolord0/hwp2hwpx)) [구현]. rhwp에서는 표 안 이미지를 넣고 HWPX로 저장하면 한컴 데스크탑이 "문서 변조" 오류를 내는 사례가 열린 상태다 ([#7219](https://github.com/edwardkim/rhwp/issues/7219)). HWPX 직접 저장은 한컴 호환을 보장하지 못한다는 경고 이슈도 있다 ([#196](https://github.com/edwardkim/rhwp/issues/196)). HWPX도 "XML이니 쉽다"로 끝나지 않는다. 이미지(BinData와 content.hpf 등록), 표, 수식, 폰트의 규칙은 1차 근거를 확보하지 못했다.

## 재사용할 구현체: 라이선스가 맞는 쪽은 Java 쌍과 rhwp이고, 신규 합성 선례는 약하다

| 프로젝트 | 라이선스 | 쓰기 범위 | 상태 | 비고 |
|---|---|---|---|---|
| [hwplib](https://github.com/neolord0/hwplib) (Java) | Apache-2.0 | HWP5 읽기+쓰기 | 릴리스 1.1.11(2026-09), 별 590 | 양식 수정이 권장 방식. 암호 문서 미지원. 열고-저장 버그가 간헐적으로 수정됨(#295, #299, #302) |
| [hwpxlib](https://github.com/neolord0/hwpxlib) (Java) | Apache-2.0 | HWPX 읽기+쓰기, BlankFileMaker | 1.0.8(2025.11), 별 189 | 암호화는 별도 확장 hwpxlib_ext |
| [hwp2hwpx](https://github.com/neolord0/hwp2hwpx) (Java) | Apache-2.0 | HWP→HWPX 변환 | 2026-10 유지보수, 별 63 | 단방향. HWPX→HWP는 메인테이너가 계획 없다고 답변(#286) |
| [rhwp](https://github.com/edwardkim/rhwp) (Rust/WASM) | MIT | HWP5 편집 저장, HWPX 저장, HWPX→HWP | v0.9.1(2026-11-18), 별 약 4,200 | 한컴 호환 버그를 계속 수정 중. 이슈가 가장 풍부한 실기 증거 |
| [python-hwpx](https://github.com/airmang/python-hwpx) | Apache-2.0 | HWPX 생성·편집, patch 모드 | v7.0.3(2026-11-28) | 한글이 저장한 파일을 근거로 쓰기 규칙 한정. HWP5 쓰기는 실험 |
| [kordoc](https://github.com/chrisryugj/kordoc) (TS) | MIT | HWPX 생성, HWP5 patch | v4.25.39 | 4.25.35에서 손상 파일 생성 버그 수정 |
| [hwpers](https://github.com/Indosaram/hwpers) (Rust) | MIT/Apache(README 배지) | HWP5 신규 합성 주장 | v0.5.0(2026-01) | 최소 문서도 한컴에서 "손상"(#4, 열림 상태) |
| [pypandoc-hwpx](https://github.com/msjang/pypandoc-hwpx) | MIT | docx/md/html→HWPX | 별 187 | blank.hwpx 템플릿 복제 방식 |
| [openhwp](https://github.com/openhwp/openhwp) (Rust) | MIT | HWPX만 쓰기 | 2025-12 이후 정체 | HWP↔HWPX 변환은 미완성으로 보임 |
| [pyhwp](https://github.com/mete0r/pyhwp) | AGPL-3.0+ | 쓰기 없음 | Python 2.7/3.5-3.8 | `hwp5proc` 레코드 덤프가 유용. 코드 재사용은 라이선스상 부적합 |
| [hwp.js](https://github.com/hahnlee/hwp.js), [hwp-rs](https://github.com/hahnlee/hwp-rs) | Apache-2.0 | 읽기만 | 정체(2025/2022) | 읽기 참조용 |
| [H2Orestart](https://github.com/ebandal/H2Orestart) | GPL-3.0 | HWPX 쓰기는 실험 | v0.8.1(2026-11-20) | README의 쓰기 기능과 최신 릴리스 태그가 맞지 않아 배포 여부 미확인 |
| [pyhwpx](https://github.com/martiniifun/pyhwpx) (COM) | MIT | 한컴 설치 Windows 필수 | 별 60 | 검증 오라클용 |

별 수와 push 날짜는 2026-12-02 조회값이다 (조사자가 GitHub API로 직접 조회했고, rhwp와 kordoc의 별 수는 검색 결과 기준 근사값이다). 라이선스 측면에서는 Apache-2.0(hwplib, hwpxlib, hwp2hwpx)과 MIT(rhwp)가 재사용하기 쉽다. pyhwp(AGPL)와 H2Orestart(GPL)는 코드 복사 대신 명세 해석 참고로 한정하는 것이 안전하다 [추론, 법률 자문 아님]. Apache-2.0 코드를 가져올 때는 NOTICE와 라이선스 고지를 유지해야 한다. 세 구현의 대비는 다음과 같이 읽힌다. 템플릿·왕복 방식(hwplib, rhwp)은 한컴이 열어 주는 결과를 냈고, 신규 합성 방식(hwpers)은 실패 보고가 열린 채 남아 있다. 이는 한컴의 엄격한 불변식 검사와 부합하는 해석이다 [추론]. rhwp의 이슈 기록에서 눈에 띄는 점은 자체 재파싱 성공과 한컴 열림이 별개라는 사실이다. 따라서 라운드트립 테스트만으로는 합격 기준이 될 수 없다.

HWPX 쪽 선택지는 훨씬 넓다(hwpxlib, python-hwpx, kordoc, pypandoc-hwpx, rhwp, openhwp). 반면 HWPX→HWP는 vsdn/hwpConverter(Apache-2.0)가 자체 바이너리 writer를 표방하지만 커밋 5개, 별 21에 충실도 검증 서술이 없다 ([vsdn/hwpConverter](https://github.com/vsdn/hwpConverter)) [보고]. HWP 3.x 쓰기 구현은 발견되지 않았다(없다고 단정하지는 않음). 쓰기 구현체 전반에서 가장 큰 공백은 "한컴 열림" 검증이 README의 주장에 그친다는 점이다. kordoc, claw-hwp, python-hwpx가 만든 파일을 독자적으로 열어 본 검증은 이번 조사에 없다.

## 2026년 정책을 반영한 권고: HWPX 먼저, HWP5는 템플릿 수정부터

### 정책 배경

2026-04 국가AI전략위원회가 행정안전부, 문화체육관광부와 공공 문서 유통 채널의 HWP 첨부를 제한하고 HWPX로 단계 전환하는 정책을 발표했다. 목적은 AI 학습 데이터 확대다. 5월 공직자통합메일에서 HWPX 권장 팝업, 5월 18일 지방정부 온나라시스템 확대, 2026-10 공직자통합메일 HWP 첨부 제한이 계획됐고, 기존 hwp를 수정 저장하면 hwpx로 변환 저장되도록 한컴과 협의 중이라고 보도됐다 ([전자신문](https://m.etnews.com/20260423000325), [Korea Times](https://www.koreatimes.co.kr/southkorea/20260426/govt-to-phase-out-hwp-file-format-for-ai-compatibility)). 발표일은 매체마다 23일/24일로 엇갈린다. 중앙부처는 2022년부터 HWPX가 의무라는 보도도 있다. 또 2021-04 정기 패치로 한컴오피스 2014 VP, 네오, 2018, 2020의 기본 저장 형식이 HWPX로 바뀌었다 ([아주경제](https://www.ajunews.com/view/20210415145023299), 검색 스니펫 요약). 2026-10 이후 실제 시행 결과와 예외 조항은 확인하지 못했다.

### 권고 전략

신규 HWP5 합성은 위험 대비 효용이 낮고, HWPX가 정책 방향과 맞으며, 디버깅도 쉽다는 것이 조사 결과의 종합이다 [추론]. 권고는 다음과 같다.

1. **HWPX 쓰기를 주력 기능으로 한다.** 한글이 저장한 빈 문서와 단순 문서를 분해해 만든 자체 템플릿에서 시작한다. hwpxlib, python-hwpx, hwpx-skill의 출력을 관찰해 구성하고 소스 복사는 피한다. 각 저장소의 라이선스는 별도 확인이 필요하다.
2. **쓰기 전에 검증하는 직렬화 계층을 둔다.** refList 항목 수와 `itemCnt` 자동 계산, 모든 IDRef 존재 검증, 접두사 고정, mimetype 첫 엔트리 STORED, 지원하지 않는 조합 쓰기 거부(python-hwpx의 설계)를 넣는다. 처음에는 linesegarray를 쓰지 않는다.
3. **HWP5는 "한글이 만든 파일을 읽어 일부만 바꿔 저장"하는 수정 저장부터 시작한다.** 알 수 없는 레코드와 스트림은 원본 그대로 보존한다. 이 보존 정책을 hwplib가 지키는지는 조사에서 코드를 열어 확인하지 못했다. 신규 문서는 한글이 저장한 빈 문서나 BlankFileMaker 출력을 골든 템플릿으로 삼는다 [추론].
4. **암호·배포용·DRM, 수식, 차트, 변경추적은 v1 범위에서 제외**하고, 입력에 있으면 명확히 거부한다.
5. 기존 HWP5를 수정 저장하되 정부 정책상 HWPX로 내보내는 경로(hwp2hwpx 방식)를 제공할지 설계 초기에 결정한다.

## 어디서부터 시작할까: 읽는 순서와 첫 마일스톤

### 읽는 순서

1. 한컴 이용 조건 원문을 읽는다([다운로드 센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)). 고지 문구를 확정하고 PDF 직접 재배포는 하지 않는다.
2. HWP 5.0 스펙 §1~§4(구조, FileHeader, 레코드 헤더, DocInfo와 본문 레코드)를 읽는다. 읽을 때 스펙의 표 4/5와 상세 표 사이 길이 불일치를 염두에 둔다.
3. hwplib의 `BlankFileMaker`, `EmptyParagraphAdder`, `SectionDefineAdder`, `ForParagraph.java`(쓰기 순서)를 읽는다. 최소 문서와 문단 구성의 가장 믿을 만한 기준이다.
4. hwplib 이슈 #286, #287, #289, #312와 rhwp 이슈 #3507, #7459, #8172를 읽는다. 한컴이 거부한 실제 사례의 모음이다.
5. HWPX는 hwpxlib `BlankFileMaker`와 `ObjectType.java`, 한컴 `hwpx-owpml-model`, python-hwpx README를 읽는다.
6. 한글에서 직접 저장한 빈 hwp·hwpx를 풀어 본다. 최소 파일 바이트의 1차 확인은 이번 조사에서 하지 못했다. `pip install python-hwpx` 후 `HwpxDocument.new()` 결과를 풀어 보면 가장 빠르다.
7. KS X 6101 원문(구입 경로와 가격 미확인)과 pyhwp의 `hwp5proc` 출력(읽기 참조용)을 본다.

### 첫 마일스톤

- **M0, 검증 환경.** 한글 열림 오라클을 확보한다. 후보는 Windows 한글(2020/2022/2024), macOS 한글 Viewer, 웹한글기안기이며 rhwp 이슈에서 실제로 쓰인 것들이다. 한글이 만든 파일 코퍼스(빈 문서, 단락, 표, 이미지)를 모은다.
- **M1, 읽기-쓰기 무변경 왕복.** HWPX는 ZIP과 XML을, HWP5는 CFB와 레코드를 파싱한 뒤 바이트 수준으로 동일하게 다시 쓴다. 변경 없는 저장이 성립하지 않으면 이후 단계가 무의미하다.
- **M2, HWPX 빈 문서와 텍스트 문단.** 템플릿 기반 생성, 저장 전 검증기, 한글 열림 게이트를 통과시킨다.
- **M3, HWPX 서식·표·이미지.** 항목마다 "한글이 저장한 파일과 diff"로 검증한다.
- **M4, HWP5 수정 저장.** 한글이 만든 hwp에서 텍스트 치환과 문단 추가를 한다. 편집한 문단의 LINE_SEG만 갱신한다.
- **M5, HWP5 신규 합성.** BlankFileMaker 수준의 골든 템플릿 위에서 시작하고, 레코드를 하나씩 빼며 이분 탐색한다(hwpkit이 쓴 방법).

### 검증 방법

권장 파이프라인은 다음과 같다 [추론]. (1) 자체 writer 출력을 자체 reader와 독립 reader(pyhwp, hwplib)로 파싱하고 레코드 트리·길이·개수를 검사하는 검증기를 돌린다. 검사 항목은 nchars 합계, controlMask, 각 개수 필드, 리스트별 마지막 문단 bit31, 레벨, ID 범위다. (2) 한글이 저장한 파일을 reader→writer로 거쳐 바이트·레코드 단위로 diff한다. (3) 한글 실기에서 열기·저장·PDF 변환을 자동화한다. (4) 레코드를 하나씩 추가·제거하며 이분 탐색한다. rhwp의 사례가 보여 주듯 (1)만 통과하는 것은 합격 기준이 되지 못한다. 한글 없이 하는 자동 열림 검증 수단(무료 뷰어 CLI 등)은 확인하지 못했다.

## 한글 실기에서 확인해야 할 미해결 질문

1. HWP5의 최소 필수 스트림 집합은 무엇인가. Scripts, PrvText, PrvImage, SummaryInformation, `_LinkDoc`를 하나씩 뺀 결과가 필요하다. 한글 버전별(2020/2022/2024)로 다른지도 확인한다.
2. PARA_LINE_SEG를 삭제하면 손상인가(hwpkit 주장), 재계산되는가(hwplib 메인테이너 추측)? 0채움, 더미값, 삭제를 한글 버전별로 비교해야 한다. 문단당 lineAlign 수 필드와의 연동 여부도 본다.
3. 빈 문단에서 PARA_TEXT를 생략해야 하는가(hwpkit)? nchars=1과 `\r` 레코드를 쓰면 어떻게 되는가? `char_count=0`은 (rhwp #7459) 어느 뷰어에서 거부되는가?
4. CFB 디렉터리 트리 정렬 위반은 정말 손상 처리되는가(hwpkit 주장, 단일 출처)? 어느 CFB 라이브러리(Rust cfb, POI, OpenMCDF 등)가 한글 호환인지는 근거가 없다.
5. instanceID 0 허용 여부와 중복 허용 여부, BorderFill 1개 또는 Numbering 0개로도 열리는지 같은 "진짜 최소" 경계.
6. 최신 한컴 오피스(2024/2025)가 저장하는 FileHeader 버전과 추가 레코드. 스펙은 2018-11 이후 갱신이 확인되지 않았고 5.1 이상 필드의 처리가 불명이다.
7. HWPX에서 한글이 실제로 필수로 보는 파일과 네임스페이스는 무엇인가. version.xml과 content.hpf의 필수 요소, Preview 필수 여부, 루트 네임스페이스 전부가 필요한지, `itemCnt` 불일치 시 동작, 2016 이후 네임스페이스 존재 여부를 본다.
8. HWPX에서 linesegarray를 생략하면 한글 Windows 최신판에서 쪽수와 표 높이가 달라지는가(python-hwpx의 검증은 macOS 한글 12.30.0, 72개 문서에 그침)?
9. 구버전(2010/2014/2018 이전)과 HWPX의 호환 범위, 한컴의 "HWPX 호환 한글 버전 표".
10. 공식 문서 측 확인 사항: 이용 조건 전문과 현행 고지 문구 정본, 특허·상표("한글", "HWP") 조항 유무, 스펙 PDF 내부 저작권 문구, 배포용·차트 PDF의 정확한 URL과 revision, OWPML 전용 스펙 PDF나 XSD의 존재, KS X 6101 원문의 구입처와 가격과 열람 조건.
11. 표, 그림, 머리말, 각주, 필드의 한컴 거부 사례. 표 셀 offset 8(hwprec 보고)이 다른 제작 도구와 한글 버전에서도 일관되는지. 그리기 개체(gso)의 SHAPE_COMPONENT 일관성 규칙.
12. 2026-10 이후 정부 정책의 실제 시행 여부와 예외, "수정 저장 시 HWPX로 변환 저장" 협의 결과, 행안부 공식 보도자료 원문. 이 변화가 HWP 신규 쓰기의 수요를 얼마나 줄이는가.

## 결론

이 조사에서 가장 중요한 발견은 "스펙이 있으니 쓸 수 있다"는 가정이 성립하지 않는다는 점이다. 스펙은 읽기용 지도에 가깝고, 한컴의 수용 기준(필수 스트림, 컨트롤 자식 레코드 계약, 조판 캐시)은 한글 실기 결과로만 알 수 있다. 가장 활발한 구현체의 이슈 기록이 사실상 그 기준을 쌓아 가는 공개 데이터이며, 자체 파서가 받아 주는 파일과 한컴이 받아 주는 파일이 다르다는 사례가 반복된다. 그래서 프로젝트의 차별점은 파서의 완성도가 아니라 "한글 열림 게이트를 갖춘 검증 인프라"에 있다고 보는 것이 합리적이다.

전략적으로는 정책이 HWPX로 기울고 한컴도 수정 저장을 HWPX로 유도하는 방향이므로, HWP5 신규 합성에 들이는 비용은 가장 늦게 쓰는 것이 맞다. 다만 HWPX 쪽도 규격서와 실제 출력의 불일치, 공개 XSD 부재라는 불확실성이 남아 있으므로, 한글이 만든 파일을 관찰해 만든 템플릿과 저장 전 검증기가 두 포맷 모두에서 핵심 자산이 된다.
