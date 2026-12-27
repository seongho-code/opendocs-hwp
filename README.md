# opendocs-hwp

한글 문서(HWP·HWPX)를 만들고, 읽고, 고치는 **무료 편집기**와 **Python 라이브러리**입니다. 한컴이 공개한 자료만으로 만들었습니다.

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/seongho-code/opendocs-hwp?label=release)](https://github.com/seongho-code/opendocs-hwp/releases/latest)
![Windows · macOS · Linux](https://img.shields.io/badge/Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-555.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)

[설치](#설치) · [편집기](#편집기) · [Python에서 쓰기](#python에서-쓰기) · [명령줄](#명령줄) · [안 되는 것](#아직-안-되는-것) · [English](#english)

![편집기에서 연 HWPX 문서](https://raw.githubusercontent.com/seongho-code/opendocs-hwp/main/docs/images/editor.png)

- **편집**: 표·그림·도형·수식·차트, 머리말·각주·쪽 번호, 변경 추적, 메일 머지까지 한글과 비슷한 메뉴로 고칩니다
- **양식 채우기**: 한글로 만든 양식의 누름틀과 표를 채웁니다. 건드리지 않은 부분은 원본 그대로 남습니다
- **변환**: HWP ↔ HWPX, DOCX·ODT·HTML·Markdown·TXT로 내보내기와 가져오기, PDF로 저장
- **내 컴퓨터에서만**: 문서를 인터넷으로 보내지 않습니다. 계정도 필요 없습니다

## 설치

### Windows

**[OpenDocs-HWP-Setup.exe 내려받기](https://github.com/seongho-code/opendocs-hwp/releases/latest/download/OpenDocs-HWP-Setup.exe)** (약 12MB, 64비트 Windows 10 이상)

실행하면 시작 메뉴에 **OpenDocs HWP**가 생깁니다. Python을 따로 설치하거나 관리자 권한을 얻을 필요가 없습니다.

- "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**을 누르세요. 유료 인증서로 서명하지 않아서 나오는 안내입니다.
- `.hwp`를 두 번 눌러 이 편집기로 열려면 파일을 오른쪽 단추로 눌러 **연결 프로그램 → 다른 앱 선택 → OpenDocs HWP → 항상**을 고르세요.
  컴퓨터에 한글 문서를 여는 프로그램이 없었다면 고르지 않아도 이 편집기가 연결됩니다.
- 설치할 수 없는 컴퓨터라면 [설치 없이 쓰는 zip](https://github.com/seongho-code/opendocs-hwp/releases/latest/download/OpenDocs-HWP-Windows.zip)을
  풀고 `OpenDocs HWP.cmd`를 실행하세요.

### 맥

터미널에 아래 한 줄을 붙여 넣으세요(macOS 12 이상, Apple 실리콘·인텔). `~/Applications`에 **OpenDocs HWP** 앱이 설치됩니다.

```sh
curl -fsSL https://raw.githubusercontent.com/seongho-code/opendocs-hwp/main/install.sh | bash
```

[앱 zip](https://github.com/seongho-code/opendocs-hwp/releases/latest/download/OpenDocs-HWP-Mac.zip)을 직접 내려받아도 됩니다. 이때는 맥이 처음 한 번
실행을 막으므로 **시스템 설정 → 개인정보 보호 및 보안 → 그래도 열기**를 누르세요.

### 리눅스, 또는 Python이 있는 컴퓨터

Python 3.10 이상이면 됩니다. 다른 패키지는 설치하지 않습니다.

```sh
pip install https://github.com/seongho-code/opendocs-hwp/archive/main.zip
opendocs-hwp app            # 편집기 창 열기 (Chrome·Edge·웨일이 없으면 기본 브라우저)
```

[uv](https://docs.astral.sh/uv/)를 쓴다면 `uv tool install https://github.com/seongho-code/opendocs-hwp/archive/main.zip`도 됩니다.

### 업데이트와 삭제

| | 업데이트 | 삭제 |
|---|---|---|
| Windows | 새 Setup.exe 실행 | 설정 → 앱 → OpenDocs HWP → 제거 |
| 맥 | 설치 명령을 다시 실행 | `~/Applications`의 앱을 휴지통으로 |
| pip | 설치 명령에 `--force-reinstall`을 붙여 실행 | `pip uninstall opendocs-hwp` |

내려받은 파일이 맞는지는 [릴리스](https://github.com/seongho-code/opendocs-hwp/releases/latest)의 `SHA256SUMS.txt`로 확인할 수 있습니다.

## 편집기

`.hwp`, `.hwpx`를 바로 열고, `.docx`, `.odt`, `.html`, `.md`, `.txt`는 새 한글 문서로 바꿔 엽니다. 배포용 문서는 읽기 전용으로 엽니다.

| | 할 수 있는 것 |
|---|---|
| 글과 문단 | 글자·문단 모양, 스타일, 글머리표·번호, 탭, 다단, 세로쓰기, 맞춤법 검사, 한자 바꾸기, 찾기·바꾸기(서식·정규식) |
| 표 | 만들기, 합치기·나누기, 테두리·배경, 계산식, 정렬, 자동 채우기, 표를 따라 바뀌는 차트 만들기 |
| 개체 | 그림(자르기·효과), 도형·글상자(글에 맞게 커짐, 다음 글상자로 잇기)·글맵시, 수식, 차트(3차원 포함), OLE 개체(엑셀·워드 문서 등 파일 담기), 양식 개체, 동영상, 묶기, 맞춤·배분, 다른 문서 탭으로도 복사해 붙이기 |
| 쪽 | 편집 용지, 머리말·꼬리말, 각주·미주, 쪽 번호, 줄 번호, 바탕쪽, 워터마크, 원고지 |
| 검토 | 메모, 변경 추적, 문서 비교, 개인 정보 찾아 가리기 |
| 인쇄와 PDF | 인쇄 옵션(범위·모아 찍기 등), 인쇄 창 없이 PDF로 저장 |
| 도구 | 차례, 상호 참조, 메일 머지, 라벨, 매크로, 서식 13가지, 문서 탭, 자동 저장과 복구 |

저장할 때는 고친 문단만 다시 씁니다. 저장하기 전에 결과를 검사해, 오류가 있으면 원본을 건드리지 않습니다.
열어 둔 사이에 다른 프로그램이 파일을 바꾸었으면 덮어쓰기 전에 묻습니다.
전체 목록과 단축키는 [편집기에서 되는 것](docs/editor-features.md)에 있습니다.

## Python에서 쓰기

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

표·그림·머리말·각주·번호 목록, 기존 문서 읽기와 고치기, 변환은 [라이브러리 사용법](docs/library.md)에 있습니다.

## 명령줄

```sh
opendocs-hwp app 문서.hwp                     # 편집기 창으로 열기
opendocs-hwp edit 문서.hwp                    # 기본 브라우저의 탭으로 열기
opendocs-hwp convert 문서.hwp 문서.hwpx        # .hwp ↔ .hwpx, .docx, .odt, .md, .html, .txt
opendocs-hwp convert 문서.hwp 문서.pdf         # 인쇄할 모양 그대로 PDF (Edge·Chrome 계열 브라우저 필요)
opendocs-hwp fill 신청서.hwp 결과.hwp 성명=홍길동 # 누름틀 채우기
opendocs-hwp text 문서.hwp                    # 본문 글자 뽑기
opendocs-hwp validate 문서.hwp                # 파일 구조 검사
```

## 아직 안 되는 것

| | 지금은 |
|---|---|
| 암호가 걸린 문서, DRM 문서 | 열지 못합니다. 암호를 걸어 저장할 수도 없습니다 |
| 배포용 문서 풀기 | 읽기 전용으로만 엽니다 |
| 띄어쓰기 검사, 유의어·낱말 뜻 사전 | 없습니다. 맞춤법 검사는 낱말 단위라 있는 낱말로 잘못 쓴 것(낳다·낫다)은 잡지 못합니다. 한글 ↔ 한자 바꾸기의 낱말은 뜻풀이 없이 한자만 보여 주고(글자 훈음은 보임), 다섯 글자 이상의 낱말은 나누어 바꿉니다 |
| 구역(쪽 전체) 세로쓰기의 일부 | HWPX는 한글 뷰어에서 잰 배치를 따릅니다. 글 속의 표는 쪽에서 나누지 않고, 바탕쪽은 돌리지 않으며, 떠 있는 개체는 끌어 옮길 수 없습니다. HWP 5.0 파일은 한글 뷰어에서 가로로 보입니다 |
| 교정 부호 넣기 | 없습니다 |
| 전자 서명 | 서명하지 못합니다. 서명이 있는 문서는 알려 주고(HWPX의 표준 XML 서명은 확인), 고쳐 저장하면 물은 뒤 서명을 지웁니다. HWP 5.0 서명은 형식이 비공개라 확인하지 못합니다. 법적 효력은 판단하지 않습니다 |
| 한글이 저장한 문서 이력 | 목록과 마지막 문서의 글만 봅니다. 예전 버전을 되살리지 못합니다(저장 방식 비공개) |
| 문서 스크립트, 양식 개체의 매크로 | 일부러 실행하지 않습니다. 글로 읽고 지울 수 있습니다 |
| OLE 개체 안의 문서 고치기 | 편집기 안에서는 못 고칩니다. "포함된 파일 저장"으로 꺼내 고친 뒤 "개체 파일 바꾸기"를 하세요. 한글 뷰어에서 개체의 그림은 보이지만, 한글에서 두 번 눌러 안의 문서가 열리는지는 확인하지 못했습니다 |
| 옛 한글 형식 차트 | 차트 종류를 읽지 못해 세로 막대로 보여 주며, 데이터를 고치려면 새 형식으로 바꿔야 합니다 |
| 표와 연결된 차트 | 이 편집기에서 표를 고칠 때만 따라 바뀝니다. 한글에서 표를 고쳐도 차트는 그대로입니다 |
| 다른 문서에 붙인 개체의 일부 | 차트는 종류·데이터·제목·범례 등만 옮기고, 그림이 든 묶음 등은 빠집니다. 붙일 때 알려 줍니다. 같은 문서 안에서는 그대로 복사합니다 |
| 글상자 연결의 일부 | 표 안·머리말·묶음 안의 글상자는 연결하지 못합니다 |
| 변경 내용 기록 중의 서식·표 구조·개체 속성·쪽 설정 변경 | 기록하지 않고 알려 줍니다 |

형식을 바꿀 때 빠지는 것도 있습니다.

- **HWP(.hwp)로 저장**: 변경 추적은 최종본이나 원본 가운데 하나로 저장합니다. 개체에 건 하이퍼링크, 줄 번호 설정,
  한글의 문서 이력, 그리고 금칙 문자·인쇄 설정 같은 몇 가지 작은 설정은 옮기지 못하며, 저장할 때 알려 줍니다. 양식의 스크롤 막대나 마지막 쪽·임의 쪽 바탕쪽이 있으면 HWPX로만 저장할 수 있습니다.
  차트는 한글이 볼 수 있게 편집기가 그린 그림을 함께 넣습니다(화면 모양과 조금 다를 수 있습니다).
- **DOCX·ODT 등으로 내보내기**: 변경 추적은 최종본으로 내보냅니다. 각주 안의 각주는 바깥 각주에 괄호로 넣습니다.
- **DOCX 가져오기**: 댓글은 메모로, 첫 쪽만 다른 머리말·꼬리말은 첫 쪽의 글상자로 들어옵니다. 댓글의 "해결됨" 표시와 댓글 안의 그림은 빠집니다.
- **HWP 3.0 열기**: 그리기 개체, 수식 모양, 다단은 옮기지 못하며, 열 때 알려 줍니다. 표나 그림이 든 실제 한글 3.0 파일로는 시험하지 못했습니다.

### 어디까지 확인했나

- 저장한 문서는 macOS용 한글 뷰어로 열어 확인했습니다. **Windows용 한글에서는 아직 확인하지 못했습니다.** 중요한 문서는 사본으로 먼저 시험해 주세요.
- Windows 프로그램은 Windows 호환 환경(Wine)에서 설치·실행·제거를 확인했고, 실제 Windows에서는 아직 시험하지 못했습니다.
- 줄과 쪽이 나뉘는 자리는 컴퓨터에 있는 글꼴에 따라 한글과 조금 다를 수 있습니다. 파일에는 영향이 없습니다.

기능마다 확인한 방법은 [기능별 확인 상태](docs/status.md)에 있습니다.

## 문서

- [편집기에서 되는 것](docs/editor-features.md) · [라이브러리 사용법](docs/library.md) · [기능별 확인 상태](docs/status.md)
- [개발 안내](docs/development.md): 개발용 설치, 맥 앱·Windows 프로그램 만들기, 코드 구조, 시험
- 형식 메모: [HWPX 쓰기](docs/hwpx-writing-notes.md) · [HWP 5.0](docs/hwp5-notes.md) · [HWP 3.0](docs/hwp3-notes.md) ·
  [HWP → HWPX 변환](docs/hwp5-to-hwpx.md) · [편집기](docs/editor-notes.md)

안 열리는 문서나 이상하게 보이는 문서가 있으면 [이슈](https://github.com/seongho-code/opendocs-hwp/issues)로 알려 주세요. 개인 정보가 든 문서는 올리지 마세요.

## 라이선스와 고지

[Apache License 2.0](LICENSE)입니다. 함께 배포할 때는 [NOTICE](NOTICE)의 고지도 함께 둡니다.

> 본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.

([한컴 HWP 문서 파일 형식 사용권 및 저작권](https://www.hancom.com/support/downloadCenter/hwpOwpml)에 따른 고지입니다. 편집기에서는 도움말 >
opendocs-hwp 정보에 있습니다.) 한글, HWP, 한컴은 한글과컴퓨터의 상표이며, 이 프로젝트는 한글과컴퓨터와 관계없는 독립 프로젝트입니다.

- 형식은 한컴이 공개한 HWP 문서 파일 형식 문서(HWP 5.0, 배포용 문서, 수식, 차트, HWP 3.0)와 KS X 6101(OWPML)을 따랐습니다.
- 바이트 배치와 값의 뜻은 공개 구현인 [hwplib](https://github.com/neolord0/hwplib)·[hwpxlib](https://github.com/neolord0/hwpxlib)(Apache-2.0),
  [python-hwpx](https://github.com/airmang/python-hwpx)(Apache-2.0)의 문서, rhwp의 공개 설명으로 확인했습니다. 이 프로젝트들의 코드나 시험 파일은
  저장소에 넣지 않았습니다.
- 맞춤법 검사의 낱말 자료는 [mecab-ko-dic](https://bitbucket.org/eunjeon/mecab-ko-dic)(Apache-2.0)에서 뽑았습니다. 문서의 글은 컴퓨터 밖으로
  보내지 않습니다.
- 한자 바꾸기의 사전은 [libhangul](https://github.com/libhangul/libhangul)의 `hanja.txt`(BSD 3-Clause)로 만들었습니다. 조건 글은 NOTICE에 있습니다.
- 한글이 저장한 문서와 한컴 글꼴 파일도 저장소에 없습니다. 컴퓨터에 한컴 프로그램이 있으면 편집기가 그 글꼴을 읽어 씁니다.

## English

opendocs-hwp is a free editor and a pure-Python library for Hancom Hangul (한글) word-processor documents: HWPX (OWPML, KS X 6101) and
HWP 5.0. It is built only from Hancom's published format documents and has no runtime dependencies. Documents never leave your computer.

- **Windows** (10 or later, 64-bit): run [OpenDocs-HWP-Setup.exe](https://github.com/seongho-code/opendocs-hwp/releases/latest/download/OpenDocs-HWP-Setup.exe).
  It is not code-signed, so SmartScreen asks first: More info → Run anyway.
- **macOS** (12 or later): `curl -fsSL https://raw.githubusercontent.com/seongho-code/opendocs-hwp/main/install.sh | bash`
- **Linux, or anywhere with Python 3.10+**: `pip install https://github.com/seongho-code/opendocs-hwp/archive/main.zip`, then `opendocs-hwp app`

It converts between HWP, HWPX, DOCX, ODT, HTML and Markdown, saves PDF, fills in form fields, and edits documents in a WYSIWYG editor (Korean interface).
Hangul, HWP and Hancom are trademarks of Hancom Inc.; this project is independent of Hancom.
