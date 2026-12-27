# HWP 5.0 → HWPX 변환

`opendocs_hwp.hwp5.to_hwpx`는 `hwp5/writer.py`의 반대 방향입니다. 표시: [스펙] 공개 스펙, [관찰] 샘플 파일에서 확인, [추정] 추측(한글에서 열어 보지 않음).

```python
from opendocs_hwp.hwp5.to_hwpx import convert, convert_ex
data = convert("문서.hwp")             # HWPX 바이트
data, warnings = convert_ex("문서.hwp")  # 근사한 부분의 경고 목록도 받음
HwpFile.open("문서.hwp").to_hwpx()
```

명령줄은 `opendocs-hwp convert IN.hwp OUT.hwpx`, 편집기는 HWP 문서를 "다른 이름으로" `.hwpx`에 저장할 수 있습니다
(모델을 HWP 바이트에 적용 → 변환 → `validate_hwpx` → 임시 파일 후 교체). 변환할 수 없는 내용은 `HwpError`로 알리고, 근사하거나 뺀 것은 경고(`convert_ex`)로 돌려주며 편집기는 저장한 뒤 그 목록을 보여 줍니다.

## 구성

- `to_hwpx_head.py`: DocInfo → `header.xml`(글꼴, 테두리/배경, 글자·문단 모양, 탭, 번호, 글머리표, 스타일, 메모 모양, BinData 목록).
- `to_hwpx_body.py`: BodyText 구역 → `sectionN.xml`(문단, run, `linesegarray`, 구역 정의, 단, 머리말/꼬리말, 각주/미주, 필드, 책갈피 등).
- `to_hwpx_objects.py`: 표, 그림, 도형, 묶음, 글상자, 수식, OLE, 캡션.
- `to_hwpx.py`: 위를 묶고 BinData, 미리보기 글, 요약 정보(`HwpSummaryInformation`)를 옮김.
- 번호 규칙: 글자·문단·탭·스타일·글꼴은 둘 다 0부터, 테두리/배경·번호·글머리표는 둘 다 1부터입니다. HWP의 문단 여백은 두 배로 저장되어 있어 HWPX의 `hp:switch`에는 case는 절반, default는 원래 값을 씁니다 [관찰].

## 검증 (tests/test_hwp5_to_hwpx.py)

hwplib 샘플 42개(배포용 문서 1개는 읽기 단계에서 거부)를 모두 변환해 `validate_hwpx == []`를 확인하고, HWPX 어댑터로 연 모델을
원본의 HWP5 어댑터 모델과 비교합니다(본문, 문단 수, 글자·문단 모양, 컨트롤 종류, 크기·위치, 목록 구조). 두 어댑터의 표기 차이만 `normalize`에서 맞춥니다.
- 그림 id: HWP는 BinData 저장소 번호, HWPX는 manifest id라 내용 해시로 비교.
- 실수 반올림(행렬), 쓰지 않는 취소선 모양, 이름 없는 필드(`%unk`, `%smr`)의 표기, 호/곡선의 `closed`(HWPX 어댑터가 보이지 않음).
- 형광펜(range tag)은 HWPX 어댑터에서 marker 항목으로 보이고 HWP5 어댑터는 보이지 않음.
- OLE/차트는 HWP5 어댑터가 도형 종류 `ole`로, HWPX 어댑터가 `ole` 항목으로 보임.
- 쪽 테두리가 테두리/배경 0("없음")을 가리키면 변환기가 빈 테두리/배경 하나를 덧붙입니다(HWPX는 0 참조를 받지 않음). 비교에서 그 하나는 제외.
- HWPX → HWP → HWPX: hwpxlib 샘플과 writer 시연 파일(`demo_*`, `reader_writer_*`, `tool_*`)을 한 바퀴 돌려 같은 방식으로 비교합니다.

반대 방향(`writer.py`)도 문서 정보(content.hpf → `HwpSummaryInformation`)와 표의 셀 영역(`cellzone`)을 옮기고, 셀·글상자 이름과 문서 스크립트도 옮깁니다. 개체 하이퍼링크, 줄 번호, 글상자 연결, 한글 문서 이력, 몇 가지 작은 설정 등 HWP 5.0의 저장 위치를 모르는 것은 경고합니다(`hwpx_to_hwp(..., warnings=[])`, hwp5-notes.md).

HWP → HWPX(`convert_ex`)에서는 셀·글상자 이름과 스크립트를 옮깁니다. 다음은 배치를 몰라 읽지 않고 경고합니다 [추정: 샘플에는 해당 값이 없음].

- `gso `/`tbl `/`eqed` 컨트롤의 항목이 있는 `CTRL_DATA`(개체 하이퍼링크 등). HWPX `href`는 빈 값입니다.
- `secd`의 설명 없는 속성 비트와 남는 바이트(줄 번호 등). HWPX `lineNumberShape`는 0입니다.
- 글상자 `LIST_HEADER`의 설명 없는 8바이트(글상자 연결 등).
- `DocHistory/VersionLog<n>`(한글 문서 이력).
- 전자 서명 정보(`DocOptions/DigitalSignature` 등). 반대 방향(`META-INF/signatures.xml`)도 옮기지 않고 알립니다.

## 알게 된 점

- [관찰] 한글이 만든 파일(basic_etc.hwp)의 그러데이션 채우기는 종류 1바이트 + 나머지 다섯 값 INT32입니다. 스펙 표 28의 INT16 6개와 다릅니다.
  변환기와 `app/hwp5_model.py`는 관찰된 배치를 먼저 시도하고(각도·색 수 범위 검사) 안 맞으면 스펙 배치로 읽습니다. `hwp5/writer.py`는 관찰된 배치로 씁니다.
- [관찰] 같은 파일의 이미지 채우기는 링크 BinData(0)를 가리켜서 그림 없이 경고만 남깁니다.
- [관찰] OLE는 `BinData/oleN.ole`에 4바이트 크기 머리를 붙인 채로 두고 manifest는 `isEmbeded="0"`입니다(hwpxlib의 SimpleOLE과 같은 모양).
- [추정] 바탕쪽은 `Contents/masterPageN.xml`(루트 `hm:masterPage`)로 만들어 manifest와 spine에 올리고 `secPr`의 `hp:masterPage idRef`로 연결합니다.
  `hwpx/archive.section_names`와 검사기는 id가 `masterpage`로 시작하는 항목을 구역으로 세지 않습니다.
- [추정] 탭 정의(한 `hp:switch`에 전부), 메모 모양, 표 가운데 선(`centerLine`) 값.

## 한계

- 차트: 저장소에 `OOXMLChartContents`가 있으면 `hp:switch > hp:case(ooxmlchart 이름공간) > hp:chart(chartIDRef="Chart/chartN.xml")`와 같은 내용의 부품 `Chart/chartN.xml`로 옮기고, `hp:default`에 옛 방식 `hp:ole`을 남깁니다 [관찰: 한글 2024가 저장한 형태, hwpx-docs 프로젝트의 CH01~CH14 노트]. 부품은 `content.hpf`에 올리지 않습니다(한글도 올리지 않음). 옛 `Contents` 스트림만 있는 차트(한글 Neo의 VtChart)는 읽을 수 있는 OOXML이 없어 그냥 OLE 개체로 둡니다 [관찰: basic_차트.hwp].
- 그림자 종류 값이 알려진 표(`shape_ext.SHADOW_TYPES`)에 없는 도형은 `HwpError`입니다.
- 금칙 문자 표, 호환 레이아웃 플래그는 옮기지 않고 경고합니다(샘플에는 모두 0이거나 기본값).
- 변경 추적은 옮깁니다: DocInfo 96/97 레코드를 `hh:trackChanges`/`hh:trackChangeAuthors`로, 본문 코드 5/6 표시를 `hp:insertBegin` 등으로 바꿉니다(배치는 [추정], hwp5-notes.md 참고).
- 파일 밖에 연결된 그림(링크 BinData)을 쓰는 그림 컨트롤은 `HwpError`, 채우기에 쓰였으면 버리고 경고.
- 암호/DRM 문서는 읽을 수 없습니다. 배포용 문서는 읽지만, 복사·인쇄 제한이 있으면 변환하지 않습니다(hwp5-notes.md "배포용 문서").
- 샘플에 없는 레코드(탭 문자, 메모 모양 등)는 스펙대로 만들었지만 실제 파일로 확인하지 못했습니다.
