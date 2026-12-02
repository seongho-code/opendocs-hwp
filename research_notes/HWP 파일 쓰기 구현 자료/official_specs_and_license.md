# 한컴 공식 HWP/HWPX 스펙 문서 인벤토리와 라이선스 (기준일: 2026-12-02)

작성 방법 주의: 한컴 페이지·기사는 WebFetch(요약 모델)를 거쳐 읽었다. 따라서 "verbatim" 인용으로 표기한 문장 외에는 요약이다. 이용 조건 전문은 원문 페이지(아래 URL)에서 재확인해야 한다. 스펙 PDF 본문(표지·저작권 문구)은 바이너리 압축 때문에 직접 읽지 못했다(Gaps 참조).

## 1. 한컴 공식 문서 공개 페이지: 문서 목록, 판본, URL

### Takeaway
한컴은 공식 "HWP/OWPML 형식" 공개 페이지에 5종(HWP 3.0/HWPML, HWP 5.0, 배포용 문서, 수식, 차트)을 HWP와 PDF 두 형식으로 올려 두었다. 최신 HWP 5.0 본문은 revision 1.3(2018-11-08)로 확인된다. 현재 페이지에서 직접 확인한 한컴의 마지막 보완 공개는 2014-10이다.

### Cited Findings
- 공개 페이지(현재 URL): 5개 문서(HWP 3.0/HWPML, HWP 5.0, 배포용 문서 형식, 수식 형식, 차트 형식)가 각각 HWP·PDF 두 형식으로 제공된다. 페이지 텍스트에는 개별 판본·날짜·직접 URL이 보이지 않는다(동적 링크로 추정). — [Hancom 다운로드 센터 HWP/OWPML](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- 공개 이력: 2010-06-29에 HWP 2.x/3.x ~ HWP 2002 ~ 2014/2018(5.x)과 HWPML을 공개했고, 2014-10에 HWP 5.0 보완 스펙(배포용 문서, 수식, 차트)을 공개했다. — [같은 페이지](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- 파일 확장자 안내: OWPML(".owpml")은 한글 2018부터, 이전 버전은 한글 2010부터 ".hwpx"를 쓴다는 설명이 페이지에 있다(원문 그대로의 표현은 미확인, 요약). — [같은 페이지](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- HWP 5.0 본문 PDF: "한글문서파일형식 5.0 revision1.3", 표지 날짜 20181108 (영문 "Hwp Document File Formats 5.0 revision 1.3:20181108")이라는 검색 결과 설명. 직접 URL: https://cdn.hancom.com/link/docs/한글문서파일형식_5.0_revision1.3.pdf (811.5KB, A4 PDF로 다운로드 확인). — [PDF](https://cdn.hancom.com/link/docs/한글문서파일형식_5.0_revision1.3.pdf)
- 수식 PDF: https://cdn.hancom.com/link/docs/한글문서파일형식_수식_revision1.3.pdf — [PDF](https://cdn.hancom.com/link/docs/한글문서파일형식_수식_revision1.3.pdf)
- HWPML 3.0 PDF: "한글문서파일형식3.0 HWPML revision1.2" — [PDF](https://cdn.hancom.com/link/docs/한글문서파일형식3.0_HWPML_revision1.2.pdf) (검색 결과에서 제목과 URL만 확인, 내용 미열람)
- OWPML 모델 구현은 별도로 GitHub `hancom-io/hwpx-owpml-model`에 공개되어 있고, README가 OWPML 상세 스펙은 한컴 다운로드 페이지를 보라고 안내한다. — [GitHub](https://github.com/hancom-io/hwpx-owpml-model)
- hwplib 계열 오픈소스와 hwp.js는 이 공개 문서를 기반으로 개발되었다고 밝힌다. — [Hancom 블로그](https://blog.hancom.com/en/?p=1184) (2026-06 기준 확인이라고 명시)

### Inferences
- 배포용 문서와 차트 PDF의 정확한 파일명/revision은 확인하지 못했다. cdn.hancom.com/link/docs/ 아래 한글 파일명 패턴(한글문서파일형식_<주제>_revision1.x.pdf)으로 추정만 가능하다.
- 5.0 본문이 2018-11 이후 개정되었다는 근거는 찾지 못했다. 즉 revision 1.3이 2026-12 시점에도 최신일 가능성이 높지만 확정은 아니다.

### Gaps
- 공개 페이지의 개별 문서별 revision/날짜/직접 URL (페이지 텍스트에 없음). 브라우저로 링크를 직접 열어 확인 필요.
- 2018-11 이후 신규 개정판 유무.
- 스펙 PDF 본문의 목차와 저작권 문구 (자동 추출 실패).

## 2. 라이선스/이용 조건 (저작권 및 이용 조건)

### Takeaway
이용 조건은 열람은 자유, 배포는 무수정 원본만, 파생 제품에는 "공개 문서를 참고하여 개발" 고지 의무, 결과물의 저작권은 개발자 소유로 요약된다. 특허·상표 조항이나 "쓰기(저장) 허용" 문구는 확인된 바 없으며, 쓰기를 명시적으로 허용하거나 금지하는 문장도 없다.

### Cited Findings
- 이용 조건 요약(페이지를 요약 모델로 읽은 결과): (1) 누구나 열람 가능, 복사·배포·게재·내용 이용 시 한컴의 저작권을 인정하고 조건에 동의해야 함. (2) 배포는 원 내용이 일체 수정되지 않은 원본 또는 복사본으로 제한되며 최신 스펙 버전을 포함해야 함. (3) 이 문서를 이용해 개발한 제품에는 UI, 매뉴얼, 도움말, 소스코드(해당되는 것) 등에 공개 문서를 참고해 개발했다는 문구를 표기해야 함. (4) 개발 결과물의 저작권은 개발자에게 귀속. (5) 한컴은 이 문서로 개발된 제품의 정확성·진실성을 보증하지 않음. (6) 결과물에 기반해 배타적 권리를 주장하는 자에 대해 한컴이 조치를 취할 수 있음. — [Hancom 다운로드 센터](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- 원문 인용(요약 모델이 제시한 짧은 발췌): "한컴은 문서 형식의 개방성과 표준화에 대하여 적극 찬성합니다." / "배포는 원 내용이 일체 수정되지 않은 원본 또는 복사본으로 제한됩니다." — [같은 페이지](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- 표기 문구, 현재 페이지에서 인용된 형태: "본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다." — [같은 페이지](https://www.hancom.com/support/downloadCenter/hwpOwpml)
- 표기 문구, hwplib README의 인용 형태(구버전 문구로 보임): "본 제품은 한글과컴퓨터의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다." — [neolord0/hwplib](https://github.com/neolord0/hwplib). 두 문구가 "한컴의"/"한글과컴퓨터의"로 다르다. 현재 공식 문구는 한컴 페이지 쪽이 기준이다. (참고: 사용자 요청서의 예시는 "한/글 문서 파일"이었으나 어느 출처에서도 그 표기는 확인되지 않았다.)
- 사례: hwplib는 Apache-2.0으로 배포되며 읽기와 쓰기를 모두 지원한다("저장 모듈 완료" 2017-06-01; 암호화된 HWP의 읽기/쓰기는 미지원). 즉 공개 스펙 기반의 쓰기 구현을 Apache-2.0 오픈소스로 배포하며 위 고지를 README에 둔 선례가 있다. — [hwplib](https://github.com/neolord0/hwplib)

### Inferences
- 조건 어디에도 "읽기 전용"이라는 제한이 요약에 나타나지 않으므로, 고지 문구를 표기하는 한 쓰기 구현은 조건 위반으로 보이지 않는다(법적 해석이 아닌 독해이며, 법률 검토 필요).
- 스펙 PDF 자체를 저장소에 포함해 재배포하려면 "무수정 원본 + 최신 버전" 조건을 지켜야 하므로, 링크만 두는 편이 안전하다.
- 고지 문구는 UI, 매뉴얼/README, 소스코드 세 곳에 모두 넣는 것이 안전하다. 문구 버전 차이는 현재 공식 페이지 문구를 따르면 된다.

### Gaps
- 이용 조건 전문(조항 번호·정확한 문장)은 요약으로만 확보. 브라우저로 원문을 복사해 확인해야 함.
- 배포용 문서(복호화) 스펙에 별도 제한이 있는지, 특허 비주장/상표("한글", "HWP") 사용 제한 조항이 있는지는 찾지 못함.
- 스펙 PDF 내부에 별도 저작권 문구가 있는지 미확인.

## 3. HWPX / OWPML (KS X 6101)

### Takeaway
HWPX의 근거 표준은 KS X 6101(OWPML 문서 구조)이며 2011-12-30 제정, 2015/2018/2024 개정 이력이 있다. 한컴은 GitHub에 OWPML 모델 구현(Apache-2.0)을 공개했지만, XSD 포함 여부와 표준 원문의 구입 경로·가격은 확인하지 못했다.

### Cited Findings
- 표준명: 개방형 워드프로세서 마크업 언어(OWPML) 문서 구조. 제정 2011-12-30, 개정 이력 2015-07-28(국제표준 개정 반영), 2018-11-08(수요조사 반영), 2024-10-30(사회적 요구, 최종 개정확인일). 범위: 바이너리 HWP와 완전 호환 가능한 개방형 텍스트 문서 형식, 호환성 평가 기준, 메타데이터 등 확장 방법. 가격 정보는 페이지에 없고 "고시원문 보기"/"기계가독 원문보기" 링크가 있음. — [국가표준인증통합정보시스템 KS X 6101](https://www.standard.go.kr/KSCI/standardIntro/getStandardSearchView.do?ksNo=KSX6101)
- 한컴 이사는 2025-11 콘퍼런스에서 KS X 6101을 3차 개정했다고 발언(날짜 미기재). — [전자신문 2025-11-06](https://www.etnews.com/20251106000177)
- ISO 20271 시리즈(장기보존용 텍스트 문서): 2026-11 보도에 따르면 KS X 6101(OWPML)이 ISO 20271-2 참고 문헌에 ODF, OOXML과 함께 나열되고, Part 3 Annex D에서 OWPML이 매핑 대상. 정부 정책 언급은 없음. — [전자신문 2026-11-11](https://www.etnews.com/20261111000090)
- 한컴 개발자 오픈소스: `hancom-io/hwpx-owpml-model`(OWPML 파일 필터 모델, Windows/Visual Studio 2017 기준 C++ 솔루션, 사이드바 표기 Apache-2.0, Expat은 MIT, TideSDK는 Apache-2.0). 페이지 최상위에 XSD 파일은 보이지 않음. — [GitHub](https://github.com/hancom-io/hwpx-owpml-model)
- 영문 스펙 번역 요청 글이 있어 표준 원문은 한국어만 제공되는 것으로 보인다는 검색 요약(약한 근거). — [LibreOffice Ask](https://ask.libreoffice.org/t/call-for-translators-to-help-bug-165215-fixed/118797)

### Inferences
- 2024-10-30 개정이 "KS X 6101:2024"로 불리는 판본으로 보이나 정식 판본 연도 표기 확인은 못했다. 2021년 판은 이력에 없다(이력에 2021 개정이 없음).
- HWPX 쓰기 구현은 KS X 6101 원문과 한컴의 OWPML 스펙 PDF(5종 외 별도 존재 여부 불명), 모델 소스 코드를 함께 봐야 할 가능성이 높다.

### Gaps
- KS X 6101 원문의 구입처(KSA 스토어), 가격, 열람 무료 여부, 원문 저작권 조건.
- 한컴이 무료 OWPML 스펙 문서(PDF)와 XSD를 공개하는지(hwpx-owpml-model README는 다운로드 페이지의 "OWPML 스펙"을 언급하나, 다운로드 페이지 요약에는 OWPML 별도 문서가 목록에 없음). 확인 필요.

## 4. 한컴 개발자 리소스 (Office 설치/상용 라이선스 여부)

### Takeaway
공식 SDK(Hwp SDK)는 상용이며 Hancom Office 설치 없이 HWP/HWPX 생성·저장이 가능하다고 소개되나 가격·라이선스는 비공개(구매 문의)다. 포맷 레벨 구현이 목적이면 이들은 참고용일 뿐 대체재가 아니다.

### Cited Findings
- Hwp SDK: HWP/HWPX 처리 라이브러리, 약 1,000개 Hwp 함수, 문서 생성/열기/저장, 텍스트·이미지·표 삽입/편집, HTML/PDF 변환, 암호 설정. "한글 소프트웨어를 설치하지 않고" 개발 가능하다고 설명. 라이선스/가격/플랫폼은 미표기("Purchase Hancom Hwp SDK"). — [Hancom Hwp SDK](https://www.hancom.com/en/product/sdk/hwpSdk)
- 개발자 페이지: 문서(개요/개발 가이드), API/SDK 도구, 오픈소스(OWPML 모델, HWPX 메타태그 추출 `metatag-ex`), 포럼, 기술 블로그(tech.hancom.com). 요건·가격은 미표기, 구매 문의 안내. — [Hancom Developer](https://www.hancom.com/en/service/developer), [metatag-ex](https://github.com/hancom-io/metatag-ex)
- 한컴 개발자 포럼에는 Hancom API로 서버 미들웨어 없이 hwp/hwpx를 PDF로 변환하는 방법을 묻는 글이 있고, 메일 문의에 응답이 없었다는 내용이 있다. — [포럼](https://forum.developer.hancom.com/t/hancom-api/2477)
- HwpAutomation(COM 자동화) 래퍼 hwpapi는 Windows와 한글 오피스 설치가 필수. — [PyPI hwpapi](https://pypi.org/project/hwpapi/)
- Hancom Data Loader는 HWP SDK 코어 기술 기반의 파싱 도구(읽기 중심). — [Hancom 블로그](https://blog.hancom.com/en/?p=1184)

### Inferences
- COM 자동화(HwpCtrl)는 한글 설치 필요, SDK는 상용 서버 라이브러리라는 구도다. 두 경우 모두 오픈소스 프로젝트의 의존성으로 쓰기는 어렵다.

### Gaps
- Web Hwp(웹한글/기안기) API 문서, 한컴독스 API의 약관·요금: 접근 가능한 자료를 찾지 못함.
- developer.hancom.com 본 포털의 문서 본문(차단 또는 미색인).

## 5. 공식 스펙의 오류/누락 (커뮤니티 문서화)

### Takeaway
체계적인 공식 정오표는 찾지 못했다. 구현체 문서에서 개별 불일치(표 79 주변 등)가 확인되나 모두 단일 소스·단일 샘플 기반이다.

### Cited Findings
- Go 패키지 hwprec 문서: (a) LIST_HEADER 뒤 셀 속성이 스펙(표 65 + 표 80)대로 offset 6이 아니라 offset 8에서 시작하며 "two bytes the specification does not list sit between them"; 822개 셀 중 406개가 offset 6에서 표 밖으로 벗어났고 offset 8에서는 모두 맞음. (b) 리스트의 문단은 LIST_HEADER와 같은 record level에 저장되는데 표 79가 이를 명시하지 않음. 한글 5.0.5.0이 만든 단일 샘플 파일 기준이며 다른 제작 도구의 파일은 다를 수 있다고 저자가 경고. — [hwprec](https://pkg.go.dev/github.com/doxuta/hwprec)
- 커뮤니티 레퍼런스 문서(출처·라이선스 미표기, 신뢰도 낮음)는 HWPTAG_BEGIN+73이 RESERVED, +99가 SHAPE_COMPONENT_UNKNOWN으로 표 57에서 설명이 없다고 정리. — [md2hwp 문서](https://unpkg.com/md2hwp@1.2.7/docs/HWP_Document_Data_Records.md)
- Daum 기사에 따르면 공개 스펙과 실제 HWP 파일의 차이에 대한 논의가 hwp-foss 구글 그룹에서 이뤄졌다는 언급이 있다(제목 "기계도, 사람도 읽을 수 있는 문서는?②"). — [Daum](https://v.daum.net/v/EdWbqlVyYL)
- hwplib는 버전별 버그가 있고 암호화 HWP 읽기/쓰기는 미지원. — [hwplib](https://github.com/neolord0/hwplib)

### Inferences
- 쓰기 구현은 스펙 PDF만으로 부족하고, 한글이 만든 실제 파일과 바이너리 대조(라운드트립 테스트)가 필수일 가능성이 크다.

### Gaps
- pyhwp/hwplib/hwp.js GitHub 이슈의 구체적 스펙 오류 목록은 검색으로 찾지 못함(직접 이슈 트래커 열람 필요).
- 한글 버전별 스펙 미기재 필드의 체계적 목록.

## 6. 정부/공공 정책 (2025-2026)

### Takeaway
2026-04 정부는 공공 문서 유통 채널에서 HWP 첨부를 제한하고 HWPX로 단계 전환하는 정책을 발표했다. 한글에서 HWP를 수정 저장 시 HWPX로 변환 저장되도록 한컴과 협의 중이다. 쓰기 구현의 전략적 우선순위는 HWPX가 높다.

### Cited Findings
- 발표: 국가AI전략위원회가 행정안전부, 문화체육관광부와 함께 발표(전자신문 기준 4월 23일 발표, 24일자 보도; 일부 기사는 24일 발표로 표기해 날짜 불일치). 목적은 AI 학습 데이터 확대. — [전자신문](https://m.etnews.com/20260423000325), [Korea Times 2026-04-26](https://www.koreatimes.co.kr/southkorea/20260426/govt-to-phase-out-hwp-file-format-for-ai-compatibility)
- 일정: 5월 공직자통합메일에서 HWP 첨부 시 HWPX 권장 팝업, 2026-05-18 지방정부 온나라시스템까지 확대(중앙부처는 2022년부터 HWPX 의무라고 보도됨), 2026-10 공직자통합메일 HWP 첨부 제한 및 온메일 개방형 파일 전환 추진. — [전자신문](https://m.etnews.com/20260423000325)
- 기존 hwp를 재작성/수정 저장하면 hwpx로 변환 저장되도록 한컴과 협의. — [전자신문](https://m.etnews.com/20260423000325), [Korea Times](https://www.koreatimes.co.kr/southkorea/20260426/govt-to-phase-out-hwp-file-format-for-ai-compatibility)
- 예외 조항은 기사에 명시되지 않음.
- 2025-11 한컴은 HWPX를 AI 학습용 고품질 데이터로 내세움; 한국전력, 국회 AI 플랫폼, 행안부 지능형 업무관리 시스템 도입 언급. — [전자신문 2025-11-06](https://www.etnews.com/20251106000177)
- 같은 주제의 기타 보도(미열람, 검색 스니펫만): [MTN](https://news.mtn.co.kr/news-detail/2026042407250110165), [헤럴드경제](https://www.heraldk.com/article/2026042316000053545), [디지털데일리 2025 국감](https://www.ddaily.co.kr/page/view/2025101415400444080)

### Inferences
- 신규 HWP 쓰기는 레거시 호환(기존 HWP 수정, 비공공 사용자)에 의미가 있고, 공공 유통은 HWPX 중심이므로 HWPX 라이터를 먼저/동시에 만드는 편이 정책 방향과 맞다.

### Gaps
- 2026-10 이후 실제 시행 결과(시행 여부, 예외).
- 행안부 공식 보도자료 원문(검색에서 접근하지 못함).
