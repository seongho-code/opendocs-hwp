# 개발 안내

## 개발용 설치

```sh
git clone https://github.com/seongho-code/opendocs-hwp && cd opendocs-hwp
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,crosscheck]"   # crosscheck: 교차 검증용 python-hwpx
.venv/bin/opendocs-hwp edit 문서.hwp
```

Windows에서는 `.venv\Scripts\pip`, `.venv\Scripts\opendocs-hwp`입니다.

## 맥 앱 만들기 (`macos/`)

같은 편집기를 브라우저 대신 맥 창에서 씁니다(WebKit). 만들어서 `~/Applications`에 넣으려면:

```sh
macos/build.sh --install     # --install 없이는 dist/OpenDocs HWP.app만 만듦
macos/build.sh --release     # 배포용: Python을 넣은 앱과 dist/OpenDocs-HWP-Mac.zip
```

Xcode나 Command Line Tools의 `swiftc`가 있어야 하고(macOS 12 이상, Apple 실리콘·인텔 겸용으로 만듦), `--release`로 만든
앱에는 Python 3.14([python-build-standalone](https://github.com/astral-sh/python-build-standalone))가 들어갑니다. 그냥 만든 앱은 컴퓨터의
Python 3.10 이상을 씁니다(Homebrew, python.org, `/usr/bin/python3` 순으로 찾음). 다른 것을 쓰려면 `defaults write local.opendocs-hwp.editor PythonPath /경로/python3`.

- Finder에서 .hwp·.hwpx를 앱으로 끌어 놓거나 "다음으로 열기"로 열면 탭으로 열립니다. 늘 이 앱으로 열려면 파일의
  정보 가져오기 > 다음으로 열기에서 고르고 "모두 변경". 맥 메뉴의 파일 > 최근 문서, 창 제목의 문서 이름·아이콘,
  저장하지 않은 표시(닫기 단추의 점)
- 인쇄는 맥 인쇄 창(프린터, 용지, 미리 보기, PDF로 저장)으로. 쪽 범위·모아 찍기 같은 편집기의 인쇄 옵션은 그대로
- 파일 > PDF로 저장은 창 없이 WebKit으로 만듭니다. 창 없이 시험: `ODH_PDF_HTML=쪽.html ODH_PDF_OUT=out.pdf <실행 파일>`
- 끝낼 때 저장하지 않은 문서가 있으면 물어봄. 편집기 서버는 앱과 함께 끝남(앱이 갑자기 꺼져도)
- 서버 기록: 도움말 > 편집기 서버 기록 보기(`~/Library/Logs/OpenDocs HWP/server.log`)

서명은 ad-hoc이라(Apple 개발자 인증서 없음) 브라우저로 내려받은 앱은 Gatekeeper가 처음 한 번 막습니다. `install.sh`처럼 `curl`로
받은 파일에는 격리 표시가 붙지 않아 바로 열립니다.

## Windows 프로그램 만들기 (`packaging/windows/`)

```sh
python3 packaging/windows/build.py                 # dist/OpenDocs-HWP-Windows.zip, OpenDocs-HWP-Setup.exe
python3 packaging/windows/build.py --no-installer  # zip만
```

컴파일하는 것이 없어 맥·리눅스에서도 만듭니다. python.org의 embeddable Python(SHA-256 확인) 옆에 이 패키지를 두고, 시작 메뉴와
연결 프로그램은 `pythonw.exe -m opendocs_hwp app "%1"`을 부릅니다. 설치 프로그램에는 NSIS 3이 있어야 합니다
(`brew install makensis`, `apt install nsis`). 창은 Edge·Chrome·웨일의 앱 모드이고(`app/desktop.py`), 두 번째로 연 파일은 이미 떠 있는
편집기로 갑니다. 창을 띄우는 브라우저는 `OPENDOCS_HWP_BROWSER`로 바꿀 수 있습니다. 기록은
`%LOCALAPPDATA%\opendocs-hwp\window.log`에 남습니다.

## 릴리스 만들기

`pyproject.toml`과 `src/opendocs_hwp/__init__.py`의 버전을 올리고 맥에서:

```sh
packaging/release.sh      # 맥 앱, Windows 설치 프로그램·zip, 휠·sdist, SHA256SUMS.txt를 dist/에
gh release create vX.Y.Z dist/OpenDocs-HWP-* dist/opendocs_hwp-* dist/SHA256SUMS.txt
```

README의 내려받기 주소와 `install.sh`는 늘 최신 릴리스의 같은 파일 이름을 가리키므로 고칠 것이 없습니다.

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
    desktop.py          창 모드(opendocs-hwp app): 브라우저 찾기, 창 띄우기, 두 번째 파일 이어 열기, 창이 닫히면 끝내기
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
      js/hanja.js, hanjalib.js
                        한자 바꾸기 대화상자와 규칙 (자료는 GET /api/hanja)
      js/spell.js       맞춤법 밑줄·대화상자·사용자 사전 (검사는 POST /api/spell)
      js/find.js, findlib.js, blocklib.js, blocktools.js, shapelib.js, drawlib.js, labels.js, pageops.js, fileformats.js
                        찾기·바꾸기, 문단 정렬·블록 계산, 그리기마당, 라벨 문서, 쪽 복제·지우기, 파일 형식 고르기
      js/paths.js, window.js
                        파일 경로 나누기·잇기(Windows 포함), 창 모드에서 창이 떠 있음을 서버에 알리기
      js/macro.js, doctabs.js, split.js, cmd-window.js
                        매크로 기록·실행, 문서 탭, 창 나누기, 창 메뉴
  hanja/                한글 ↔ 한자: 음·훈·낱말 자료(hanja.xz, tools/make_hanja_data.py가 만듦)와 Python 함수
  spell/                맞춤법: 검사(__init__.py), 고치는 규칙(rules.py), 낱말 자료(words.xz, tools/make_spell_data.py가 만듦)
  hwp3/                 HWP 3.0 읽기(reader.py), 문자 코드(charset.py), HWPX로 바꾸기(convert.py)
macos/                  맥 앱: OpenDocsHWP.swift(WebKit 창, 서버 실행, 메뉴·인쇄·파일 열기), build.sh, make_icon.swift
                        (페이지 쪽은 app/static/js/host.js)
packaging/              Windows 프로그램(windows/build.py, installer.nsi)과 릴리스 묶음(release.sh)
install.sh              맥 앱 한 줄 설치
```

설계 근거와 한글 실제 출력에서 관찰한 사실은 [docs/hwpx-writing-notes.md](hwpx-writing-notes.md)와
[docs/hwp5-notes.md](hwp5-notes.md), 편집기는 [docs/editor-notes.md](editor-notes.md), HWP 5.0 → HWPX 변환은
[docs/hwp5-to-hwpx.md](hwp5-to-hwpx.md),
조사 자료는 [reports/HWP 파일 쓰기 구현 자료.md](../reports/HWP%20파일%20쓰기%20구현%20자료.md)에 있습니다.

## 테스트

```sh
.venv/bin/python -m pytest
```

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
`tests/test_desktop.py`는 `opendocs-hwp app`의 창 열기·이어 열기·끝내기를(`tests/fake_browser.py`가 브라우저를 대신함),
`tests/test_layout_lines.py`는 저장된 줄 배치 정보 읽기를,
`tests/test_pdf.py`(브라우저 없이: 대체 브라우저 스크립트로 시간 제한·정리·메시지·서버)·`test_pdf_e2e.py`(실제 headless 브라우저, 결과는
`tests/pdf_lib.py`로 읽음)·`test_pdf_mac.py`(`OPENDOCS_HWP_MAC_APP=1`)는 PDF로 저장을,
`tests/test_editor_e2e.py`·`test_editor_stage4_e2e.py`·`test_editor_layout_e2e.py`는 헤드리스 Chrome으로 실제 화면에서
입력·한글 조합·되돌리기·셀 편집·서식·목록·찾기·인쇄·줄 나눔·다단·저장을 시험합니다
(Chrome이 없으면 건너뜀, 다른 위치면 `OPENDOCS_HWP_CHROME`에 경로 지정).

한글이 저장한 문서는 저장소에 넣지 않습니다. 가지고 있는 `.hwpx`/`.hwp` 파일로 읽기·수정·변환을 시험하려면 폴더를 지정합니다.

```sh
OPENDOCS_HWP_SAMPLES=~/hwp-samples .venv/bin/python -m pytest tests/test_editor.py tests/test_hwp5.py tests/test_hwp5_writer.py
```

예를 들어 [hwplib](https://github.com/neolord0/hwplib) 저장소의 .hwp 시험 파일을 모은 폴더를 지정하면 됩니다.
