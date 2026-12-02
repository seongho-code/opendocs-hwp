# HWPX(OWPML, KS X 6101) 쓰기 구현 및 HWP 5.0 대비 전략 (조사 시점: 2026-12-02)

> 범례: [스펙] = 공식 규격/제조사 문서, [관측] = 서드파티 구현·블로그에서 관측된 Hancom 동작, [추론] = 본 노트의 추론. 한 번의 조사(약 15회 도구 호출)이므로 실제 한글 프로그램으로 검증한 내용은 없다. 모든 [관측]은 해당 저자의 주장이며 독립 검증되지 않았다.

## 1. 패키지 구조 (mimetype, version.xml, META-INF, content.hpf 등)와 필수 파일

### Takeaway
HWPX는 ZIP 안에 XML을 담은 OPC/ODF 유사 컨테이너다. 서드파티 writer들은 공통적으로 `mimetype`(값 `application/hwp+zip`)을 첫 엔트리·무압축(STORED)으로 쓰고, `version.xml`, `META-INF/container.xml`, `Contents/content.hpf`, `Contents/header.xml`, `Contents/section0.xml`을 최소 구성으로 삼는다. 단 "한글이 열기 위해 반드시 필요한 최소 집합"을 공식 문서로 확인한 자료는 찾지 못했다.

### Cited Findings
- [관측] Rust 구현 jw-hwp-core는 mimetype 값을 `application/hwp+zip`으로 쓴다 — [xml_gen.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/xml_gen.rs)
- [관측] 같은 writer는 엔트리 순서를 mimetype → version.xml → settings.xml → Contents/content.hpf → Contents/header.xml → Contents/section0.xml → META-INF/container.xml → META-INF/container.rdf → META-INF/manifest.xml → Preview/PrvText.txt로 쓰고, 코드 주석 "mimetype MUST be first entry, stored (not compressed)"에 따라 mimetype만 STORED, 나머지는 Deflate — [writer.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/writer.rs)
- [관측] 다른 도구(hwpx-skill)도 "mimetype은 첫 ZIP 엔트리, ZIP_STORED"를 규칙으로 둔다 — [jkf87/hwpx-skill README](https://raw.githubusercontent.com/jkf87/hwpx-skill/main/README.md)
- [관측] version.xml 예: `<hv:HWPVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" version="1.5"/>` (jw-hwp-core 생성 코드). 반면 hwpxlib BlankFileMaker는 version.xml에 targetApplication=WordProcessor, application="hwpxlib", 버전 major 5 / minor 0 / micro 5 / build 0을 넣는다(= 한글 문서 포맷 버전 `5.0.5.0`류 표기) — [xml_gen.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/xml_gen.rs), [BlankFileMaker.java](https://raw.githubusercontent.com/neolord0/hwpxlib/master/src/main/java/kr/dogfoot/hwpxlib/tool/blankfilemaker/BlankFileMaker.java). 두 값이 서로 다른 속성(HWPVersion@version vs xmlVersion/ 앱 버전)일 가능성이 있으나 원문 대조는 못 했다.
- [관측] container.xml: `<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>` — [xml_gen.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/xml_gen.rs), hwpxlib BlankFileMaker도 동일 경로/미디어타입 — [BlankFileMaker.java](https://raw.githubusercontent.com/neolord0/hwpxlib/master/src/main/java/kr/dogfoot/hwpxlib/tool/blankfilemaker/BlankFileMaker.java)
- [관측] manifest.xml은 빈 `<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>`로 써도 writer 쪽에서는 문제 없다고 보고 있음(생성 코드 기준) — 같은 xml_gen.rs. hwpxlib 변경 이력에는 "manifest.xml이 없어도 처리"(= 선택 요소)라고 되어 있다 — [hwpxlib README](https://github.com/neolord0/hwpxlib)
- [관측] hwpxlib BlankFileMaker가 만드는 파일: settings.xml(캐럿 위치), version.xml, META-INF/container.xml, Contents/content.hpf, header.xml, section0.xml (mimetype은 별도 writer 단계) — [BlankFileMaker.java](https://raw.githubusercontent.com/neolord0/hwpxlib/master/src/main/java/kr/dogfoot/hwpxlib/tool/blankfilemaker/BlankFileMaker.java)
- [관측] 검증 도구 중 하나는 mimetype, header.xml, section0.xml, content.hpf 존재와 XML 파싱 가능 여부만 점검한다; 다른 읽기 구현은 mimetype 내용에 "hwp" 또는 "owpml"이 포함되는지만 본다(검색 요약 기반) — [wikidocs 393350 검색결과](https://wikidocs.net/393350) (직접 fetch는 403으로 실패, 검색 스니펫만 사용; 신뢰도 낮음)
- [스펙/제조사] Hancom 문서에 따르면 OWPML 확장자는 `.owpml`이 한글 2018부터 지원되고 `.hwpx`는 2010부터 — [Hancom 다운로드센터](https://www.hancom.com/support/downloadCenter/hwpOwpml) (페이지에서 OWPML 규격서 파일 자체는 확인되지 않음)

### Inferences
- 안전한 쓰기 전략: mimetype 첫 엔트리 STORED + extra field 없음, 나머지 Deflate, 위 최소 6개 + Preview(선택) 구성. 이는 여러 구현이 수렴한 패턴이지 Hancom 공식 요구사항이 아니다.
- 실제 한글이 요구하는 필수 파일은 "한글에서 열리는지" 테스트로만 확정 가능 — 프로젝트 CI에 Hancom 열림 게이트가 필요(jakal-hwpx는 Windows Hancom 게이트를 쓴다고 서술 — [PyPI jakal-hwpx](https://pypi.org/project/jakal-hwpx/)).

### Gaps
- 실제 한글이 저장한 version.xml 원문(속성 전체), content.hpf의 정확한 필수 요소, Preview/Scripts의 필수 여부는 1차 자료(실제 파일 또는 KS X 6101 본문)에서 확인하지 못함.
- mimetype 값이 공식 규격에 명시되어 있는지 확인하지 못함(관측만 있음).

## 2. XML 네임스페이스와 접두사, 2011 vs 2016, 버전 문자열

### Takeaway
확인된 것은 `http://www.hancom.co.kr/hwpml/2011/{paragraph,section,head,core,version}` 계열이다. 2016+ 네임스페이스(2016/ 계열)에 대해서는 이번 조사에서 확인 가능한 자료를 찾지 못했다.

### Cited Findings
- [관측] 접두사/URI: hp=`.../hwpml/2011/paragraph`, hs=`.../2011/section`, hh=`.../2011/head`, hc=`.../2011/core`, hv=`.../2011/version` — [jw-hwp-core xml_gen.rs](https://docs.rs/crate/jw-hwp-core/0.1.2/source/src/hwpx/xml_gen.rs)
- [관측] 해당 코드는 이 네임스페이스 선언 묶음(HANCOM_NS)을 content.hpf / header.xml / sectionN.xml 루트에 모두 넣어야 하며 "한글 Office strict-rejects files missing these"라고 주석을 남겼다. (구현자의 실험 주장; 어떤 네임스페이스가 실제로 필수인지는 불명) — 같은 파일
- [관측] hwpx-skill은 빌드 후 `fix_namespaces.py` 실행을 "필수 절차"로 둔다. 라이브러리가 뽑은 XML의 네임스페이스 선언/접두사가 한글에서 문제가 된 경험을 시사 — [README](https://raw.githubusercontent.com/jkf87/hwpx-skill/main/README.md)
- [관측] Hancom은 `4294967295`(u32::MAX)를 "inherit/auto" 센티넬로 쓰며 i32로 읽으면 -1 — [hwpforge schema/mod.rs](https://docs.rs/crate/hwpforge-smithy-hwpx/0.2.0/source/src/schema/mod.rs)
- [관측] hwpxlib 변경 이력: 제어 태그 `hp:hyphen` → `hp:hypen`으로 이름 변경(저자는 규격 자체의 철자 오류로 판단, 2026.08.31). 즉 규격서 표기와 실제 Hancom 출력이 어긋나는 사례 — [hwpxlib README](https://github.com/neolord0/hwpxlib)

### Inferences
- XML 직렬화기는 접두사를 고정(hp/hs/hh/hc/opf/hpf 등)하고 루트에 전 네임스페이스를 항상 선언하는 방식이 안전하다. 접두사를 임의로 바꾸는 범용 XML 라이브러리 기본 동작은 피해야 한다(근거는 위 두 관측뿐).

### Gaps
- 2016 이후 네임스페이스(예: `hwpml/2016/...`)와 한글 버전별 version.xml 문자열 변천: 확인 못 함.
- opf/hpf(content.hpf) 네임스페이스 URI 원문은 표본 코드 일부만 확인(`{HANCOM_NS}` 인라인) — 정확한 URI를 직접 인용하지 못함.

## 3. header.xml / section XML 구조, ID 참조, linesegarray

### Takeaway
header.xml에 refList(글꼴·테두리/배경·글자모양·탭·번호·글머리표·문단모양·스타일)를 두고, section은 ID로 참조한다. ID 불일치는 오류 없이 서식이 사라지는 식으로 조용히 실패한다는 보고가 있다. linesegarray는 생략/제거 가능하다는 관측이 다수이며, 오히려 낡은 linesegarray가 재레이아웃을 막는다는 보고가 있다.

### Cited Findings
- [제조사 블로그] 문자·문단 모양 정보는 XML 여러 파일에 분산되어 header.xml을 참조해 해석해야 한다 — [Hancom blog](https://blog.hancom.com/en/?p=1184)
- [관측] 본문이 쓰는 스타일 번호는 header.xml에 정의되어 있어야 하며, 어긋나면 오류 없이 서식만 사라진다 — [검색 요약; wikidocs 393350](https://wikidocs.net/393350) (스니펫 수준)
- [관측] HwpForge 문서: 문단에 run이 없으면 검증 실패, 문서에는 섹션이 최소 1개, 스타일 인덱스는 인코딩 전에 HWPX 스타일 테이블에 재바인딩해야 함 — [HwpForge guide](https://ai-scream.ai/HwpForge/guide/hwpx-codec.html)
- [관측] python-hwpx(airmang): 문단 내용이 바뀌면 저장된 줄 레이아웃(linesegarray)을 지우고 한글이 열 때 다시 계산하게 한다. 한글에서 레이아웃 재계산은 한글 쪽이 처리하며 목차/상호참조 쪽수도 한글이 채운다. 실험적 `write_line_caches`는 확신 가능한 문단에만 레이아웃을 쓴다 — [airmang/python-hwpx README](https://raw.githubusercontent.com/airmang/python-hwpx/main/README.md)
- [관측] hwpx-skill: XML 텍스트 치환 후 `hp:linesegarray`를 제거하는 것이 규칙(stale cache 제거) — [README](https://raw.githubusercontent.com/jkf87/hwpx-skill/main/README.md)
- [관측] md2hwp 개발자 메모: 한 개의 lineseg만 든 linesegarray가 있으면 한글이 줄바꿈을 재계산하지 않았고, 일반 문단·목록에서 제거하자 한글이 계산했다. flags bit 21=1이 "재계산 안 함" 의미라는 해석(플래그만 고쳐서는 해결 안 됨). 제목·표·셀에서는 정확한 간격을 위해 유지했다. 한글 버전은 명시되지 않음 — [Line_Wrapping_Fix.md](https://app.unpkg.com/md2hwp@1.2.7/files/docs/Line_Wrapping_Fix.md)
- [관측] 한글 열림 호환 점검을 위해 "표 셀의 긴 단일 문단 분할, 짧은 행 높이" 같은 레이아웃 위험 신호를 점검하는 도구도 있다 — [hwpx-skill README](https://raw.githubusercontent.com/jkf87/hwpx-skill/main/README.md)
- [관측] 엔진이 쓰는 XML 패턴은 "Hancom이 직접 저장한 파일로 뒷받침된 패턴만"으로 제한하고, 지원되지 않는 조합은 쓰기를 거부한다 — python-hwpx README (위 링크)

### Inferences
- 처음 구현할 때는 `hp:linesegarray`를 아예 쓰지 않는 쪽이 가장 단순하고 다수 구현이 선택하는 방식이다. 단 한글 버전별로 생략 시 표시/쪽수 차이가 있는지는 검증되지 않았다(python-hwpx는 macOS 한글 12.30.0에서 72개 문서 열림만 보고함; Windows 미검증).
- itemCnt 속성, charPrIDRef/paraPrIDRef/styleIDRef/borderFillIDRef 일관성 규칙은 이번 조사에서 1차 자료로 확인하지 못했다. 안전책: refList 항목 수와 itemCnt를 직렬화 시 자동 계산하고 모든 IDRef를 존재 검증하는 "저장 전 검증기"를 구현.

### Gaps
- itemCnt 불일치 시 한글 동작, 첫 run의 secPr 필수 속성(페이지 크기, 여백) 전체 목록, tbl/pic 필수 속성, 수식/폰트 임베딩 처리: 확인 못 함. KS X 6101 본문 또는 실제 한글 저장 파일 대조 필요.

## 4. 최소 유효 HWPX 예시와 템플릿

### Takeaway
공개된 "빈 문서 생성기"로 hwpxlib BlankFileMaker(Java, Apache-2.0)와 python-hwpx `HwpxDocument.new()`가 있다. 가장 현실적인 최소 패키지 확보 방법은 이들이 만드는 빈 문서를 템플릿 삼아 section0.xml만 바꾸는 것이다.

### Cited Findings
- [관측] hwpxlib: 2023년부터 BlankFileMaker, ObjectFinder, TextExtractor 유틸 제공; Apache-2.0; Maven `kr.dogfoot:hwpxlib` 최신 1.0.8(2025.11.14) — [hwpxlib](https://github.com/neolord0/hwpxlib)
- [관측] python-hwpx: `HwpxDocument.new()`로 빈 문서 생성, 7.0부터 첫 빈 줄 없음; Apache-2.0; 저장 전 "한글에서 열려야 한다" 검사, 수정 안 한 부분은 원본 바이트 보존하는 `mode="patch"` — [airmang/python-hwpx README](https://raw.githubusercontent.com/airmang/python-hwpx/main/README.md)
- [관측] hwpx-skill은 base 템플릿(mimetype, META-INF, version.xml, settings.xml, Preview, Contents)을 두고 section0.xml만 바꾸어 빌드 — [skills.sh 요약](https://skills.sh/eoash/ash-skills/hwpx), [hwpx-skill](https://github.com/jkf87/hwpx-skill)
- [관측] 기타 Rust writer: hwp2md, jw-hwp-core, HwpForge — [docs.rs hwp2md](https://docs.rs/crate/hwp2md/0.2.0/source/src/hwpx/writer.rs), [HwpForge](https://ai-scream.ai/HwpForge/guide/hwpx-codec.html)

### Inferences
- 본 프로젝트가 라이선스를 지키려면 위 구현의 소스를 복사하기보다, 이들 출력 파일(및 Hancom 저장 파일)을 관찰한 결과로 자체 템플릿을 작성하는 편이 안전(각 저장소 라이선스 별도 확인 필요; Apache-2.0은 NOTICE 유지 조건으로 재사용 가능).

### Gaps
- "hello world" 최소 파일의 바이트 단위 원문을 직접 확인하지 못했다(ForHeaderXMLFile 등 본문 미열람). 직접 `pip install python-hwpx` 후 빈 문서를 풀어 보는 것이 가장 빠른 확인 방법.

## 5. 쓰기 시 알려진 함정

### Takeaway
(1) mimetype 첫 엔트리·STORED, (2) 루트 네임스페이스 전체 선언, (3) ID 참조 일관성, (4) 낡은 linesegarray 제거, (5) 규격서 철자와 실제 출력 불일치(hyphen/hypen) — 다섯 가지가 서드파티 구현에서 반복 보고된다.

### Cited Findings
- 위 1~3절 인용 참조.
- [관측] hwpxlib 변경 이력: 구버전과 신버전 한글 파일의 settings.xml `configitemset` 구조가 달라 2023.04 수정, XML 특수문자, SAX 네임스페이스 처리, `hp:t`/`hp:run` 내 알 수 없는 자식 태그 처리 수정 — [hwpxlib README](https://github.com/neolord0/hwpxlib)
- [관측] hwp2hwpx 변경 이력: 서로게이트 쌍이 U+FFFD로 렌더, 대체 글꼴 매핑 미구현, 표/열 테두리선 스타일 뒤바뀜, 짝 없는 fieldEnd 예외 등 — [hwp2hwpx](https://github.com/neolord0/hwp2hwpx). 최근 항목(PR#18, 2026.10.26)은 한글 저장본과 비교해 10개 변환 차이를 수정
- [관측] 암호화: HWPX는 파일 단위 암호화(HWP는 스트림 전체) — [Hancom blog](https://blog.hancom.com/en/?p=1184); hwpxlib는 암호화를 별도 hwpxlib_ext로 제공

### Inferences
- 이미지(BinData/ + content.hpf manifest 등록 + hc:img binaryItemIDRef), 표, 수식, 폰트 처리는 이번 조사에서 1차 근거를 얻지 못했다. 따라서 v0.1은 텍스트·문단 서식·단순 표·이미지 정도로 범위를 제한하고, 항목마다 "한글이 저장한 파일과 diff"로 검증하는 방식을 권장.

### Gaps
- 한글 버전별 거부 사례(2010/2014/NEO/2018+)에 대한 1차 자료 없음.

## 6. 스키마(XSD) 및 Hancom 공식 오픈소스

### Takeaway
Hancom은 GitHub(hancom-io)에 C++ OWPML 모델과 검증기를 공개했으나, XSD 파일 자체를 확인하지 못했다. 규격서는 Hancom 다운로드 페이지에서 받는다.

### Cited Findings
- [제조사] github.com/hancom-io 공개 저장소 5개: hwpx-owpml-model(C++, Apache-2.0, 2023-10 갱신), metatag-ex(Apache-2.0), dvc("HWPX Document Validation Checker", 라이선스 표시 없음), oss-notice, devcenter-archive — [hancom-io](https://github.com/hancom-io)
- [제조사] hwpx-owpml-model: OOXML 유사 OWPML 파일 필터 모델, 루트에 `.xsd` 없음, README가 상세 규격을 Hancom 다운로드 페이지로 안내, 샘플은 첫 섹션 텍스트만 추출, Visual Studio 2017/Windows 빌드 — [hwpx-owpml-model](https://github.com/hancom-io/hwpx-owpml-model)
- [제조사] 개발자 페이지는 "OWPML file filter model"과 HWPX 메타태그 추출 오픈소스를 언급하나 XSD/규격 다운로드는 언급 없음 — [Hancom developer](https://www.hancom.com/en/service/developer)
- [제조사] Hancom 다운로드센터: HWP 3.0/HWPML, HWP 5.0, 배포용 문서, 수식, 차트 형식 문서 제공. 사용 시 저작권 표시 및 "Hancom HWP 파일 형식 문서를 참고해 개발했다"는 고지 의무 등 조건 존재 — [다운로드센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- [제조사] 오래된 HWPML 3.0(revision1.2, 2014-11-05) 문서는 별도로 공개 — [HWPML 3.0 PDF](https://cdn.hancom.com/link/docs/한글문서파일형식3.0_HWPML_revision1.2.pdf) (이는 HWPX가 아닌 구형 XML 포맷)
- KS X 6101:2024로 표준화되어 있다 — [HwpForge guide](https://ai-scream.ai/HwpForge/guide/hwpx-codec.html), [LibreOffice 검색 결과 요약](https://ask.libreoffice.org/t/call-for-translators-to-help-bug-165215-fixed/118797)

### Inferences
- 공개 XSD가 없다면 hwpxlib의 Java 객체 모델(`ObjectType` 열거형에 헤더/섹션/컨트롤/도형/폼 등 요소 전수 정리 — [ObjectType.java](https://raw.githubusercontent.com/neolord0/hwpxlib/master/src/main/java/kr/dogfoot/hwpxlib/object/common/ObjectType.java))와 hancom-io C++ 모델이 사실상의 "머신 리더블 스키마" 역할을 한다.

### Gaps
- OWPML 규격서 PDF의 정확한 다운로드 URL과 XSD 존재 여부: 다운로드센터 fetch 결과에 명시 파일이 나오지 않음. standard.go.kr의 KS X 6101 본문 접근 여부도 미확인.

## 7. 전략 비교: HWPX 쓰기 vs HWP 5.0 쓰기, 변환 경로, 호환성

### Takeaway
신규 쓰기 대상으로는 HWPX가 구현 난이도·디버깅 용이성 면에서 유리하고 공공 영역에서도 HWPX가 기본이 되었다. 구버전 한글/구형 뷰어 호환이 필요하면 HWP 5.0 쓰기가 별도 필요하나, 이는 바이너리 레코드/CFB 구현 위험이 크다. HWPX→HWP 오픈소스 경로는 있으나 성숙도 검증이 안 되었다.

### Cited Findings
- [관측] 2021-04-15 정기 패치로 한컴오피스 2014 VP, 네오, 2018, 2020의 한글 기본 저장 형식이 HWP에서 HWPX로 변경 발표 — [아주경제](https://www.ajunews.com/view/20210415145023299) (검색 스니펫 요약; 원문 직접 미확인)
- [제조사] 한글은 2010부터 HWPX 읽기/쓰기를 지원(Hancom 다운로드센터 서술). 한글 2010에서 열리지 않으면 HWPX 지원 패치가 필요하고 2007 이하는 미지원이라는 블로그 설명 — [extrememanual](https://extrememanual.net/50987) (블로그, 신뢰도 낮음)
- [뉴스] 행정안전부가 2026년 5월부터 온나라 문서시스템에서 HWP 첨부를 제한하고 HWPX를 요구한다고 서술 — [Hancom blog](https://blog.hancom.com/en/?p=1184)
- [관측] 비 Hancom 뷰어: Polaris Office는 HWPX를 읽기 전용으로 열 수 있다(블로그 요약); LibreOffice는 H2Orestart 확장(Java 필요)으로 hwp/hwpx를 열고 ODT로만 저장 가능, HWPX 쓰기 불가; 네이티브 HWPX 지원은 개발 의지 표명 수준이며 출시 증거 없음 — [LibreOffice Extensions](https://extensions.libreoffice.org/en/extensions/show/27504), [seoulstart](https://seoulstart.com/guides/hwp-file-guide)
- [관측] HWP→HWPX: neolord0/hwp2hwpx(Apache-2.0, 단방향, hwplib+hwpxlib 의존, 2026.10까지 유지보수) — [hwp2hwpx](https://github.com/neolord0/hwp2hwpx). PyPI에도 hwp2hwpx 패키지 있음 — [PyPI](https://pypi.org/project/hwp2hwpx/)
- [관측] HWPX→HWP: neolord0의 hwpx2hwp는 찾지 못했다. vsdn/hwpConverter(NSoftware, Apache-2.0)가 "HWPX→HWP는 자체 바이너리 writer"라 밝히나 커밋 5개/스타 21, 충실도·검증 버전 서술 없음 — [vsdn/hwpConverter](https://github.com/vsdn/hwpConverter)
- [관측] Python HWP 쓰기는 python-hwpx에서 "실험적" 기능 — [python-hwpx README](https://raw.githubusercontent.com/airmang/python-hwpx/main/README.md); hwplib(Java)는 HWP 쓰기 라이브러리로 hwp2hwpx와 vsdn이 사용(타 연구자 범위)

### Inferences
- HWPX 쓰기: XML 텍스트라 diff/디버깅이 쉽고, 한글이 저장한 파일을 열어 풀어 보며 반복 검증 가능. 주요 위험은 규격서·관측 불일치와 레이아웃 캐시(linesegarray), 구버전(2010/2014) 호환.
- HWP 5.0 쓰기: CFB 컨테이너 + 레코드 스트림 + 압축/DocInfo 일관성 등 오류 시 파일 손상 위험이 커 진단이 어렵다(타 연구자 범위; 본 노트는 비교용 판단).
- 권장 [추론]: 1단계 HWPX 쓰기(+ 저장 전 검증기 + 한글 열림 CI), 2단계에서 필요 시 구버전 사용자를 위해 HWPX→HWP 경로(자체 구현 또는 hwplib 기반)를 별도로 검토. 사용자 안내문: 구버전 한글은 HWPX 지원 패치/최신 업데이트 필요.
- 공공부문 영향: HWPX가 기본 저장 및 온나라 요구 형식이 되어 신규 생성은 HWPX가 수요와 부합.

### Gaps
- 한컴 공식 "HWPX 호환 한글 버전 표"와 Naver/Synap 뷰어의 HWPX 지원 범위: 확인 못 함.
- hwpConverter의 실제 HWPX→HWP 품질, 한글 2014 이하에서의 열림 여부: 검증 자료 없음.
- 한글 Windows 최신판에서 linesegarray 생략 파일의 실제 동작(예: 쪽수/표 높이 차이): 직접 검증 필요.
