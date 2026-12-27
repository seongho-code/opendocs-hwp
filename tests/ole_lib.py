"""Small office files built here for the tests of embedded objects (no file of anybody else)."""

from __future__ import annotations

import io
import zipfile

from opendocs_hwp.hwp5.cfb import CompoundFile

_X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">%s</Types>'
_DEFAULTS = ('<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>')


def zipped(parts: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue()


def _types(part: str, kind: str) -> str:
    return _CT % (_DEFAULTS + f'<Override PartName="/{part}" ContentType="application/vnd.openxmlformats-officedocument.{kind}"/>')


def _root_rels(target: str) -> str:
    return (f'<Relationships xmlns="{_PR}"><Relationship Id="rId1" Type="{_R}/officeDocument" Target="{target}"/>'
            "</Relationships>")


DEFAULT_ROWS = [["품목", "수량", "금액"], ["사과", 3, 4500], ["배", 12, 36000], ["합계", None, ("SUM(C2:C3)", 40500)]]


def cell_ref(r: int, c: int) -> str:
    return f"{chr(65 + c)}{r + 1}"


def xlsx(rows=None, extra: dict | None = None, sheet_extra: str = "") -> bytes:
    """A workbook with one sheet: texts are inline, a tuple is (formula, cached value); the header is bold and framed."""
    rows = DEFAULT_ROWS if rows is None else rows
    body = []
    for r, row in enumerate(rows):
        cells = []
        for c, v in enumerate(row):
            s = 1 if r == 0 else 2 if isinstance(v, (int, float)) and c == 2 else 0
            at = f'r="{cell_ref(r, c)}" s="{s}"'
            if v is None:
                continue
            if isinstance(v, tuple):
                cells.append(f"<c {at}><f>{v[0]}</f><v>{v[1]}</v></c>")
            elif isinstance(v, str):
                cells.append(f'<c {at} t="inlineStr"><is><t>{v}</t></is></c>')
            else:
                cells.append(f"<c {at}><v>{v}</v></c>")
        body.append(f'<row r="{r + 1}">{"".join(cells)}</row>')
    sheet = (f'<worksheet {_X}><cols><col min="1" max="1" width="14" customWidth="1"/><col min="2" max="3" width="9"/></cols>'
             f'<sheetData>{"".join(body)}</sheetData>{sheet_extra}</worksheet>')
    styles = (f'<styleSheet {_X}><fonts count="2"><font/><font><b/></font></fonts>'
              '<fills count="3"><fill/><fill/><fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/></patternFill></fill></fills>'
              '<borders count="2"><border/><border><left style="thin"/><right style="thin"/><top style="thin"/>'
              '<bottom style="medium"/></border></borders>'
              '<cellXfs count="3"><xf/><xf fontId="1" fillId="2" borderId="1"/><xf numFmtId="3"/></cellXfs></styleSheet>')
    parts = {
        "[Content_Types].xml": _types("xl/workbook.xml", "spreadsheetml.sheet.main+xml"),
        "_rels/.rels": _root_rels("xl/workbook.xml"),
        "xl/workbook.xml": f'<workbook {_X} xmlns:r="{_R}"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{_PR}"><Relationship Id="rId1" Type="{_R}/worksheet" '
                                      'Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": sheet,
        "xl/styles.xml": styles,
    }
    parts.update(extra or {})
    return zipped(parts)


def docx(text: str = "포함된 워드 문서", extra: dict | None = None) -> bytes:
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    parts = {
        "[Content_Types].xml": _types("word/document.xml", "wordprocessingml.document.main+xml"),
        "_rels/.rels": _root_rels("word/document.xml"),
        "word/document.xml": f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>',
    }
    parts.update(extra or {})
    return zipped(parts)


def pptx() -> bytes:
    return zipped({"[Content_Types].xml": _types("ppt/presentation.xml", "presentationml.presentation.main+xml"),
                   "ppt/presentation.xml": '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>'})


def old_office(stream: str, payload: bytes = b"\x09\x08" * 3000, extra: dict | None = None) -> bytes:
    """A compound file that looks like an old .xls / .doc / .ppt: its main stream, a small one and a storage."""
    cf = CompoundFile()
    cf.write(stream, payload)
    cf.write("\x05SummaryInformation", b"summary" * 3)
    cf.write("MBD01/Contents", b"nested")
    for name, data in (extra or {}).items():
        cf.write(name, data)
    return cf.to_bytes()
