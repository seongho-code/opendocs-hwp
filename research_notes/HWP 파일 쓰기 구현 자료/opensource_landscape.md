# HWP/HWPX 오픈소스 구현체 비교 조사 (쓰기 지원 중심) — 2026-12-02 기준

조사 방법: GitHub API(`gh api`), crates.io API, 각 저장소 README와 이슈를 직접 열람. 별 수·최종 push·릴리스 날짜는 2026-12-02 조회값이다. 직접 확인하지 못한 항목은 "미확인"으로 표시했다. 사용자 보고 이슈는 보고자 주장이며 재현 여부는 각 이슈에서 확인한 범위까지만 적었다.

## 1. 비교 표와 프로젝트별 노트

### Takeaway
HWP 5.0 바이너리를 "쓸 수 있다"고 주장하는 구현체는 hwplib, rhwp, hwpers, kordoc(patch) 등이다. 이 중 한컴 오피스에서 열림이 확인되는 경로는 hwplib의 "한글이 만든 양식 파일을 읽어 수정 후 저장"과 rhwp의 편집 저장(버그를 계속 수정 중)이다. 처음부터 새 HWP를 합성하는 경로는 hwpers(저장소 이슈에서 "손상" 보고, 미해결)와 hwplib BlankFileMaker 후 수동 채우기 정도이며 모두 제약이 크다. HWPX 쓰기는 hwpxlib, python-hwpx, kordoc, pypandoc-hwpx, openhwp, rhwp 등으로 선택지가 훨씬 많다. HWP 3.x는 읽기 전용 구현(LibreOffice hwpfilter, kordoc 읽기)뿐이며 쓰기 구현은 찾지 못했다.

### Cited Findings

#### 비교 표 (저작 가능 여부 중심)

| 프로젝트 | 언어 | 라이선스 | HWP 5.0 | HWP 3.x | HWPX | 쓰기 수준 | 최근 활동 / 별 |
|---|---|---|---|---|---|---|---|
| neolord0/hwplib | Java | Apache-2.0 | 읽기+쓰기 | 없음 | 없음 | 객체모델 직렬화, 양식 기반 수정이 권장 방식 | push 2026-11-25, 릴리스 1.1.11(2026-09), 별 590 |
| neolord0/hwpxlib | Java | Apache-2.0 | 없음 | 없음 | 읽기+쓰기 | 객체모델 직렬화(OWPML 전체) | push 2026-11-25, 별 189 |
| neolord0/hwp2hwpx | Java | Apache-2.0 | 읽기(입력) | 없음 | 쓰기(출력) | HWP→HWPX 변환 | push 2026-11-25, 별 63 |
| edwardkim/rhwp | Rust/WASM | MIT | 읽기+쓰기(편집 저장) | 없음(미확인) | 읽기+쓰기 | 편집 저장, HWPX→HWP 변환, 한컴 호환 버그 다수 추적 중 | push 2026-12-02, v0.9.1(2026-11-18), 별 약 4,200 |
| Indosaram/hwpers | Rust | MIT/Apache-2.0(README 배지) | 읽기+쓰기(주장) | 없음 | 없음 | Writer 주장, 그러나 출력이 한컴에서 손상 보고 | v0.5.0(2026-01-18), 별 191 |
| openhwp/openhwp | Rust | MIT | 읽기만 | 없음 | 읽기+쓰기 | HWPX만 | push 2025-12-12, 별 92 |
| mete0r/pyhwp | Python | AGPL-3.0+ | 읽기만 | 없음 | 없음 | 쓰기 없음 | push 2026-05-19, 별 302 |
| hahnlee/hwp.js | TypeScript | Apache-2.0 | 읽기(뷰어) | 없음 | 없음 | 쓰기 없음 | push 2025-01-10, 별 1,306 |
| hahnlee/hwp-rs (+libhwp) | Rust | Apache-2.0 | 읽기만 | 없음 | 없음 | 쓰기 없음 | push 2022-11-11, 별 231 |
| ohah/hwpjs | JS/WASM(Zig CFB) | MIT | 읽기, 편집은 실험 | 없음 | 읽기 | 저수준 CFB 읽기·쓰기, 미재조판 저장은 실험 | push 2026-12-02, 별 160 |
| airmang/python-hwpx | Python | Apache-2.0 | .hwp 읽어 HWPX로 저장 (.hwp 쓰기는 실험) | 없음 | 읽기+쓰기(생성·편집) | 새 문서·편집, 한글이 저장한 파일 근거로 거부 규칙 | v7.0.3(2026-11-28), 별 128 |
| chrisryugj/kordoc | TypeScript | MIT | 읽기, 서식 보존 patch 쓰기 | 읽기(README) | 읽기+쓰기(Markdown→HWPX) | HWP5 patch가 손상 파일을 쓰던 버그를 4.25.35에서 수정 | v4.25.39(2026-12-02), 별 약 3,200 |
| ebandal/H2Orestart | Java(LibreOffice 확장) | GPL-3.0 | 읽기(import) | 읽기 불가 | 읽기, 쓰기는 v0.8.2부터 실험 | HWPX 출력은 실험 | v0.8.1 릴리스(2026-11-20), 별 203 |
| LibreOffice hwpfilter | C++ | LibreOffice 소스(MPL-2.0 계열, 이 노트에서 미확인) | 읽기 불가 | 읽기(3.0/HWP97) | 없음 | 쓰기 없음 | 미확인 |
| msjang/pypandoc-hwpx | Python | MIT | 없음 | 없음 | 쓰기만 | docx/md/html→HWPX, 표 병합·이미지 | push 2025-12-18, 별 187 |
| martiniifun/pyhwpx | Python | MIT | COM 자동화 | COM | COM | 한컴 설치된 Windows 필수 | push 2026-03-19, 별 60 |
| hancom-io/hwpx-owpml-model | C++ | Apache-2.0 | 없음 | 없음 | 모델(읽기, 샘플은 텍스트 추출) | 쓰기 샘플 없음 | push 2023-10-24, 별 40 |

#### hwplib (Java, neolord0)
- Apache-2.0, 별 590, push 2026-11-25, 최신 변경 이력 2026-11-20 — [GitHub API](https://api.github.com/repos/neolord0/hwplib), [README](https://github.com/neolord0/hwplib)
- 할 수 있는 일로 파일→객체, 객체→파일 저장(Rewriting_HWPFile, SimpleEditing_HWPFile), 필드 텍스트 설정, 표 삽입·셀 병합·행 삭제, 이미지·하이퍼링크 삽입, 용지 크기 변경을 나열한다. 미지원은 암호화 파일 읽고 쓰기, 이미지/PDF/HTML 변환, 페이지 수 계산 — [README](https://github.com/neolord0/hwplib)
- 도구 패키지에 `blankfilemaker`, `objectfinder`, `paragraphadder`, `textextractor`, `TableCellMerger`가 있다 — [tool 디렉터리](https://github.com/neolord0/hwplib/tree/master/src/main/java/kr/dogfoot/hwplib/tool)
- 메인테이너는 `BlankFileMaker.make()`로 만든 문서에 `addNewParagraph()`만 호출하면 문단 속성이 비어 있어 한글에서 열리지 않으며, `EmptyParagraphAdder`를 참고해 하위 속성을 모두 채워야 한다고 답했다 — [hwplib #287](https://github.com/neolord0/hwplib/issues/287)
- 메인테이너는 빈 문서에서 텍스트·이미지·섹션을 채우려면 자식 객체와 속성을 전부 직접 설정해야 하므로, 특정 양식이 있다면 한글로 양식 hwp를 만든 뒤 hwplib로 읽어 변경분만 반영해 저장하는 방법이 가장 좋다고 권장했다 — [hwplib #289](https://github.com/neolord0/hwplib/issues/289)
- 수정 후 한글이 파일을 못 여는 원인은 (1) hwplib은 읽는데 한글이 거부하는 값 설정, (2) hwplib 자체 버그로 나뉘며, 안전한 설정값은 한글이 만든 결과 파일을 hwplib로 열어 디버거로 확인하는 방식이 최선이라고 안내했다. 같은 이슈에서 HWPX→HWP 변환은 계획이 없다고 답했다 — [hwplib #286](https://github.com/neolord0/hwplib/issues/286)
- 편집 도구는 자기가 고친 문단의 LineSeg(조판 캐시)만 지우는 규약이며, 구조를 바꾸는 편집 뒤 나머지 문단의 LineSeg가 남으면 저장된 조판을 신뢰하는 뷰어에서 쪽수가 달라진다는 제안이 있다. 메인테이너는 한글이 LineSeg가 없으면 다시 계산하는 것으로 추측하며 성능상 변경 문단만 지우는 쪽이 낫다고 답했다(추측임을 밝힘) — [hwplib #312](https://github.com/neolord0/hwplib/issues/312)
- 변경 이력에 "목차에 Hyperlink가 있는 문서 열고 저장 시 오류"(#302, 2026-01-13), `StreamWriter.writeBytes()` 오류(#295, 2025-09-15), `CharShape.clone()` 오류(#299) 수정이 있다. 열고-저장 왕복에서 생기는 버그가 지금도 간헐적으로 고쳐지는 상태다 — [README 변경 이력](https://github.com/neolord0/hwplib)
- 이슈 #310 "현행 JDK로 소스 빌드 불가"(com.sun.jmx.snmp import)가 2026-09-02에 보고되었고 2026-09-04에 수정되었다 — [hwplib #310](https://github.com/neolord0/hwplib/issues/310), [README 변경 이력](https://github.com/neolord0/hwplib)
- 저자는 이 라이브러리를 기반으로 한 상용 제품이 있다고 밝히면서도 저작권은 개인에게 있고 Apache-2.0으로 계속 사용할 수 있다고 적었다 — [README](https://github.com/neolord0/hwplib)
- 객체 모델을 파일 포맷 레코드 그대로 두고 읽기/쓰기 패키지(`reader`/`writer`)로 직렬화하는 구조다(README의 HWPReader/HWPWriter 예제와 이슈 #287의 `HWPWriter.toFile` 사용 기준). 알 수 없는 레코드 보존 정책은 이 조사에서 코드를 열어 확인하지 않아 미확인.

#### hwpxlib, hwp2hwpx (Java, neolord0)
- hwpxlib: Apache-2.0, 별 189, 읽기와 쓰기 모두 지원하는 Java 라이브러리다. 암호화된 hwpx 읽기/쓰기는 별도 확장 라이브러리(hwpxlib_ext)로 분리 — [README](https://github.com/neolord0/hwpxlib)
- hwpxlib 이슈는 대부분 알 수 없는 태그를 만났을 때 읽기 NPE(#31, #32, #33, #23)이며 모두 순차 수정되었다. 쓰기 쪽 보고는 "저장 시 형광펜 색 및 Preview 이미지 사라지는 문제"(#26)다 — [hwpxlib issues](https://github.com/neolord0/hwpxlib/issues)
- hwp2hwpx: Apache-2.0, 별 63, 사용법은 `HWPReader.fromFile` → `Hwp2Hwpx.toHWPX` → `HWPXWriter.toFilepath`. 2026-10-26에 "한글 저장본과 대조해 찾은 HWP→HWPX 변환 차이 10가지 수정" PR#18이 반영되었다 — [README](https://github.com/neolord0/hwp2hwpx)
- HWPX→HWP(hwpx2hwp) 변환기는 neolord0 쪽에는 없다(메인테이너가 "아직 생각하고 있지 않다"고 답변) — [hwplib #286](https://github.com/neolord0/hwplib/issues/286)

#### rhwp (Rust+WASM, edwardkim) — 가장 활발한 신규 쓰기 구현
- MIT, 별 약 4,200, push 2026-12-02, v0.9.1(2026-11-18), crates.io `rhwp` 0.9.1 — [GitHub API](https://api.github.com/repos/edwardkim/rhwp), [crates.io](https://crates.io/crates/rhwp)
- 지원: HWP 5.0, HWPX, HML 파싱. 저장은 "HWP 편집 저장, HWPX/HML 의미 보존 저장, HWPX→HWP 변환 경로". 소스 트리에 HWP/HWPX/HML serializer가 있다 — [README](https://github.com/edwardkim/rhwp)
- 한컴 호환 문제 사례(전부 이슈 본문 확인):
  - HWP5 SectionDef의 CTRL_DATA 중복 직렬화로 편집 저장본이 macOS 한글 Viewer와 Windows 한글 2024에서 "파일이 손상되었습니다"(rhwp 자체 재파싱은 성공). 2026-07-29 종료 — [#3507](https://github.com/edwardkim/rhwp/issues/3507)
  - 편집으로 만든 글상자의 SHAPE_COMPONENT 저장 워드에 글상자 비트(0x0100_0000) 누락 시 한컴 2024가 손상 문서로 거부. 같은 문서를 HWPX로 저장하면 정상. 2026-10-26 종료 — [#8172](https://github.com/edwardkim/rhwp/issues/8172)
  - 빈 머리말·꼬리말을 HWP5로 저장하면 웹한글기안기에서 열리지 않음(원인: 새 문단 `char_count=0`을 저장기가 처리). 2026-09-30 종료 — [#7459](https://github.com/edwardkim/rhwp/issues/7459)
  - HWPX 출처 문서를 HWP로 저장하면 한컴2020이 거부했던 사례와 "HWPX 직접 저장은 한컴 호환 보장 못함" 경고 모달 이슈 — [#196](https://github.com/edwardkim/rhwp/issues/196)
  - 표 안 이미지 삽입 후 HWPX 저장 시 한컴 데스크탑이 "문서 변조" 오류(2026-09-17 보고, 열림 상태) — [#7219](https://github.com/edwardkim/rhwp/issues/7219)
  - 10k 문서 전수 스윕에서 저장 왕복 텍스트 소실 163문서 보고(종료) — [#4677](https://github.com/edwardkim/rhwp/issues/4677)
- 설계상 교훈: 자체 파서로 재읽기하면 성공하는데 한컴이 거부하는 경우가 반복된다. 한컴의 "엄격한 control child record 계약"이 직접 거론되었다 — [#3507](https://github.com/edwardkim/rhwp/issues/3507)
- HWPX→HWP 저장 손상 진단 문서화가 프로젝트 위키에 있다 — [위키 링크 (README 경유)](https://github.com/edwardkim/rhwp/wiki/HWPX2HWP-Probe-%EC%B6%94%EC%A0%81-%EC%98%A8%EB%B3%B4%EB%94%A9)
- 파생 MCP: treesoop/hwp-mcp(MIT, 별 113, rhwp 기반, 읽기·수정·새 문서 생성을 표방) — [README](https://github.com/treesoop/hwp-mcp)

#### hwpers (Rust, Indosaram)
- crates.io 0.5.0(2026-01-18), 별 191, README는 v0.3.0+에서 "Full HWP document writing support"(서식, 표, 목록, 이미지, 글상자, 하이퍼링크, 머리말/꼬리말)라고 주장 — [README](https://github.com/Indosaram/hwpers), [crates.io](https://crates.io/crates/hwpers)
- 그러나 이슈 #4(2026-01-19, 열림 상태)에서 `HwpWriter`로 만든 최소 문서도 0.4.0/0.5.0 모두 한컴(macOS Hancom Docs)에서 "파일이 손상되었습니다"로 보고됨 — [hwpers #4](https://github.com/Indosaram/hwpers/issues/4)
- 따라서 쓰기 코드는 참고용(레코드 생성 방식)일 뿐, 동작 검증된 기준으로 쓰기 어렵다.

#### openhwp (Rust)
- MIT, 별 92, 마지막 push 2025-12-12. 지원 표에 HWP 5.0은 읽기만, HWPX는 읽기+쓰기, 중간 표현(ir) 크레이트가 HWP↔HWPX 변환을 목표로 한다. README의 HWP→HWPX 예시는 "ir을 hwpx로 변환..."으로 끝나 구현이 완료되지 않았음을 시사 — [README](https://github.com/openhwp/openhwp)
- crates.io에는 `openhwp`가 없고 git 의존성으로 설치 — [crates.io 조회 결과 404](https://crates.io/api/v1/crates/openhwp)

#### pyhwp (Python, mete0r)
- 라이선스 AGPL-3.0 이상(README 본문 명시. GitHub API는 NOASSERTION). 기능은 내부 스트림 분석·추출, (실험) ODT/텍스트 변환이며 쓰기 없음. 별 302, 마지막 push 2026-05-19. README 필수 환경은 Python 2.7, 3.5~3.8 — [README](https://github.com/mete0r/pyhwp)
- 명세 "HWP Binary Specification 1.1" 기준으로 개발했다고 고지 — [README](https://github.com/mete0r/pyhwp)
- 본문 파서(`hwp5proc`, `hwp5odt`, `hwp5html`)의 상세 명세 서술은 레코드 모델 참고용으로 유용하나 AGPL이므로 코드 재사용은 라이선스 전염 때문에 부적합. 문서 읽기용 참조 구현으로만 활용 권장(이 항은 추론).

#### hwp.js / hwp-rs / ohah/hwpjs (JS·Rust)
- hwp.js: Apache-2.0, 별 1,306, 뷰어와 파서. 마지막 push 2025-01-10이며 쓰기 없음. README 크레딧에 hwplib가 있다 — [README](https://github.com/hahnlee/hwp.js)
- hwp-rs: Apache-2.0, 별 231, 마지막 push 2022-11-11, 읽기 파서와 Python 읽기 바인딩 libhwp, 쓰기 없음. crates.io `hwp` 0.2.0(2022-11-11) — [README](https://github.com/hahnlee/hwp-rs), [crates.io](https://crates.io/crates/hwp)
- ohah/hwpjs: MIT, 별 160, push 2026-12-02. "HWP5·HWPX용 Headless API와 저수준 CFB 읽기·쓰기". 편집 저장은 "실험"이며 "저장 파일의 조판을 한글에서 확인하라"는 경고 — [README](https://github.com/ohah/hwpjs)

#### Python/Node HWPX 쓰기 계열
- airmang/python-hwpx: Apache-2.0, 별 128, v7.0.3(2026-11-28). 새 HWPX 생성·편집, lxml만 필요. HWP5는 읽어 HWPX로 저장하며 ".hwp로 다시 쓰기는 실험 기능". 새로 쓰는 XML은 "한/글이 실제로 저장한 파일"을 근거로 삼고 근거 없는 조합은 쓰기 전에 거부한다는 설계가 명시됨 — [README](https://github.com/airmang/python-hwpx)
- 같은 계열: airmang/python-hwpx-automation(MCP, Apache-2.0, 별 71) — [GitHub](https://github.com/airmang/python-hwpx-automation)
- chrisryugj/kordoc: MIT, 별 약 3,200, v4.25.39(2026-12-02). HWP 3.x·5.x·HWPX·HWPML 읽기, Markdown→HWPX/HWP 생성, 서식 보존 patch 편집. 변경 이력에 "4.25.35: HWP 5.x patch가 탭 든 새 문단·행 등에서 손상된 파일을 쓰던 것을 고쳤다"가 있어, 쓰기 경로가 있으나 실제 손상 사례가 있었음을 알 수 있다 — [README](https://github.com/chrisryugj/kordoc)
- msjang/pypandoc-hwpx: MIT, 별 187. Pandoc으로 docx/md/html→HWPX, 참조용 `blank.hwpx`의 스타일·페이지 설정을 복제하는 템플릿 방식 — [README](https://github.com/msjang/pypandoc-hwpx)
- Dayoooun/hwpx-mcp(MIT, 별 38), jkf87/hwpx-skill(별 329), Canine89/hwpxskill(별 341), DoHyun468/claw-hwp(MIT, 별 234, "한컴 없이 읽기/만들기/편집"을 표방), UpstageAI/korean-report-hwpx(MIT, 별 26), BlackBuddle/hwpx-docs(AGPL-3.0, 별 44)가 AI 에이전트용 HWPX 생성 스킬·MCP로 존재한다. 각 항목의 품질은 직접 검증하지 못했다 — [GitHub 검색 결과](https://github.com/search?q=hwpx&type=repositories)
- 읽기 위주: iyulab/unhwp(Rust, MIT, 별 16, crates.io 0.24.2, HWP/HWPX→Markdown 추출) — [README](https://github.com/iyulab/unhwp), [crates.io](https://crates.io/crates/unhwp)

#### LibreOffice 계열
- LibreOffice 내장 hwpfilter는 HWP 3.0(HWP97) 형식만 읽는다는 개발 목록 글이 있다(2021). 5.x는 별도 확장이 처리한다. 읽기 전용. 현재 LibreOffice 마스터에서의 상태는 직접 확인 못함 — [개발자 목록 글](https://lists.freedesktop.org/archives/libreoffice/2021-November/088097.html), [hwpfilter 문서](https://docs.libreoffice.org/hwpfilter.html)
- Apache OpenOffice는 2015년 hwpfilter 빌드/배포를 중단 — [AOO bug 126281](https://bz.apache.org/ooo/show_bug.cgi?id=126281)
- H2Orestart: GPL-3.0, 별 203, v0.8.1(2026-11-20), hwplib 기반이라는 사전 정보가 있으나 이 조사에서 소스를 열어 확인하지 않아 미확인. README 기준 HWP5/HWPX 읽기 확장이고, v0.8.2부터 HWPX 쓰기는 실험(`hwpx:Hwpx_Writer`)이라 되어 있다(README 문구와 릴리스 최신 태그 v0.8.1 사이에 불일치가 있어 쓰기 기능 배포 여부는 미확인). HWP 3.x는 처리하지 않는다 — [README](https://github.com/ebandal/H2Orestart), [LibreOffice 검색 요약](https://community.linuxmint.com/software/view/libreoffice-h2orestart)
- 열린 이슈에 NullPointerException으로 변환이 중단되거나 조용히 빈 PDF를 만드는 사례(#78, #79, #86, #87) — [issues](https://github.com/ebandal/H2Orestart/issues)

#### 한컴 공식 공개 코드
- github.com/hancom-io: `hwpx-owpml-model`(C++, Apache-2.0, 마지막 push 2023-10-24, 샘플은 첫 섹션 텍스트 추출), `dvc`(HWPX 문서 검증기, 라이선스 "Other"), `metatag-ex`(2023-01), `oss-notice`, `devcenter-archive` — [org repo 목록](https://github.com/hancom-io)
- OWPML 모델 라이브러리는 요소를 생성·추출·저장할 수 있다고 설명하나 유지보수는 2023년 이후 정체 — [README](https://github.com/hancom-io/hwpx-owpml-model)

#### 한컴 자동화 (COM) 계열
- pyhwpx: MIT, 별 60, pywin32로 한컴 HwpAutomation을 호출. Windows 전용이며 한/글 설치 필수 — [README](https://github.com/martiniifun/pyhwpx)
- Rust COM 바인딩 `hwp-core` 0.4.0(2026-11-04) — [crates.io](https://crates.io/crates/hwp-core)
- 한컴독스 API/Synap/Polaris 등 상용 제품은 이 조사에서 열람하지 않아 미확인.

### Inferences
- 순수 오픈소스로 "한컴이 열어 주는 HWP5 바이너리"를 만든 검증된 선례는 hwplib(양식 수정)과 rhwp(편집 저장)뿐이다. 둘 다 한컴 실물 파일이 출발점인 템플릿/왕복 방식이다.
- 새 문서 합성 방식(hwpers)이 실패한 반면 hwplib 메인테이너가 "한글이 만든 양식을 읽어 수정하라"고 권하는 것은, 한컴이 레코드 순서·ID 참조·CTRL_DATA·char_count 등 암묵적 불변식을 엄격하게 검사하기 때문으로 보인다(rhwp #3507, #7459, #8172의 원인과 일치).
- 라이선스상 재사용하기 쉬운 것은 hwplib/hwpxlib/hwp2hwpx(Apache-2.0), rhwp(MIT), hwp.js·hwp-rs(Apache-2.0)이다. pyhwp(AGPL)와 H2Orestart(GPL-3.0)는 코드 재사용이 아니라 명세 해석 참고용으로만 쓰는 것이 안전하다(법률 자문 아님).
- 실무 변환 경로 중 COM(pyhwpx), 한컴독스, LibreOffice+H2Orestart는 한컴 제품 설치나 GPL 구성요소에 의존하므로 순수 오픈소스 라이터의 대체재가 되지 못하며 검증 오라클(열림 테스트)로만 쓸 만하다.
- 실사용 오라클로는 한컴 웹한글기안기(rhwp #7459에서 사용)와 macOS 한글 Viewer(#3507에서 사용)가 CI에 쓸 만한 후보다.

### Gaps
- hwplib/hwpxlib의 "알 수 없는 레코드 보존" 여부와 BlankFileMaker의 내부 방식: 소스를 열어 보지 않음.
- H2Orestart가 hwplib 기반인지, HWPX 쓰기가 실제 릴리스에 포함되었는지 미확인.
- HWP 3.x 쓰기 구현은 찾지 못함(없음으로 단정하지 않고 "발견되지 않음"으로 기록).
- LibreOffice hwpfilter의 현재 마스터 상태와 라이선스, 한컴독스 API, Synap, Polaris 등 상용 제품은 미조사.
- GeekNews/velog/OKKY 등 한국어 커뮤니티 경험담은 이번 조사에서 직접 검색하지 못함. 위 "열림/손상" 근거는 모두 GitHub 이슈에서 확인한 범위이다.
- rhwp 별 수(약 4,200)는 검색 결과 기준이며, kordoc도 동일하다. 정확한 수치는 조회 시점에 따라 다르다.
- kordoc, claw-hwp, python-hwpx가 만든 HWP/HWPX를 실제 한컴에서 열어 본 독자 검증은 하지 않음. 각 README의 주장일 뿐이다.
