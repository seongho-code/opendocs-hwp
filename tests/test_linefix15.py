"""Wave 15 line fixes: 한글 reads two HWPX meanings the other way round.

* ``breakNonLatinWord``: KEEP_WORD = 글자 (HWP para shape attr1 bit 7 = 1), BREAK_WORD = 어절 (bit 7 = 0).
* line types: HWPX ``DASH`` is drawn as fine dots (HWP border/leader 3, strikeout/underline shape 2) and ``DOT`` as short
  dashes (HWP 2 / 1). The model keeps the OWPML names; only the numbers in HWP and the pictures changed."""

from __future__ import annotations

import io
import re
import struct
import zipfile

from opendocs_hwp import HwpFile, HwpxDocument, validate_hwp
from opendocs_hwp.app import common
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.writer import BORDER_TYPES, LINE_SHAPES, hwpx_to_hwp
from opendocs_hwp.hwpx.header import BorderFill, BorderLine, CharPr, ParaPr, Strikeout, TabPr
from opendocs_hwp.hwpx.validate import validate_hwpx


def _patch_header(data: bytes, fn) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
        for it in zin.infolist():
            b = zin.read(it.filename)
            if it.filename.endswith("header.xml"):
                b = fn(b.decode("utf-8")).encode("utf-8")
            zout.writestr(it, b)
    return buf.getvalue()


def _doc(*, strike: str, border: str, leader: str) -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("가나다")
    cp = doc.header.add_char_pr(CharPr(strikeout=Strikeout(shape=strike)))
    tab = doc.header.add_tab_pr(TabPr())
    pp = doc.header.add_para_pr(ParaPr(tab_pr_id=tab))
    tbl = doc.add_table(1, 1, border=False)
    cell = tbl.cell(0, 0)
    cell._node.border_fill_id = doc.header.add_border_fill(BorderFill(bottom=BorderLine(border, "0.4 mm", "#000000")))
    cell.text = "x"
    para = cell._node.paragraphs[0]
    para.para_pr_id = pp
    para.runs[-1].char_pr_id = cp

    def add_item(s: str) -> str:
        pat = re.compile(r'(<hh:tabPr id="%d"[^>]*?)/>' % tab)
        assert pat.search(s)
        return pat.sub(lambda m: m.group(1) + f'><hh:tabItem pos="7500" type="RIGHT" leader="{leader}"/></hh:tabPr>', s, 1)

    return _patch_header(doc.to_bytes(), add_item)


def _docinfo(hwp: bytes, tag: int) -> list[bytes]:
    return [r.data for r in HwpFile.open(hwp).docinfo if r.tag == tag]


def test_dash_and_dot_numbers_in_hwp():
    for name, border_no, shape_no in (("DASH", 3, 2), ("DOT", 2, 1)):
        hwpx = _doc(strike=name, border=name, leader=name)
        assert validate_hwpx(hwpx) == []
        hwp = hwpx_to_hwp(hwpx)
        assert validate_hwp(hwp) == []
        # border fill: attr u16, then (type u8, width u8, color u32) for left, right, top, bottom
        assert border_no in [d[2 + 6 * 3] for d in _docinfo(hwp, R.TAG_BORDER_FILL)]
        assert shape_no in [struct.unpack_from("<I", d, 46)[0] >> 26 & 15 for d in _docinfo(hwp, R.TAG_CHAR_SHAPE)]
        tabs = [d for d in _docinfo(hwp, R.TAG_TAB_DEF) if struct.unpack_from("<i", d, 4)[0] == 1]
        assert border_no in [struct.unpack_from("<iBB", d, 8)[2] for d in tabs]
        # back to HWPX and into the editor model: the same OWPML names
        header = zipfile.ZipFile(io.BytesIO(convert(hwp))).read("Contents/header.xml").decode()
        assert f'<hh:strikeout shape="{name}"' in header and f'leader="{name}"' in header and f'bottomBorder type="{name}"' in header
        model = load(hwp).export()
        assert any(t["leader"] == name for d in model["tabDefs"] for t in d["tabs"])
        assert any(c.get("strikeShape") == name for c in model["charShapes"] if c.get("strike"))


def test_tables_put_dash_and_dot_where_hancom_reads_them():
    assert BORDER_TYPES.index("DOT") == 2 and BORDER_TYPES.index("DASH") == 3
    assert LINE_SHAPES.index("DOT") == 1 and LINE_SHAPES.index("DASH") == 2
    assert common.BORDER_TYPES == BORDER_TYPES and list(common.LINE_SHAPES) == LINE_SHAPES


def _bit7(hwp: bytes) -> list[int]:
    return [struct.unpack_from("<I", d, 0)[0] >> 7 & 1 for d in _docinfo(hwp, R.TAG_PARA_SHAPE)]


def test_non_latin_break_meaning():
    doc = HwpxDocument()
    doc.add_paragraph("가나다")
    data = doc.to_bytes()
    # a new document's 바탕글 breaks by 글자 like 한글's own default
    assert 'breakNonLatinWord="KEEP_WORD"' in zipfile.ZipFile(io.BytesIO(data)).read("Contents/header.xml").decode()
    hwp = hwpx_to_hwp(data)
    assert all(_bit7(hwp))  # KEEP_WORD = 글자 = bit 7 set
    assert {p["breakNonLatin"] for p in load(hwp).export()["paraShapes"]} == {"KEEP_WORD"}
    # BREAK_WORD (어절) clears the bit and survives both conversions
    hwp2 = hwpx_to_hwp(_patch_header(data, lambda s: s.replace('breakNonLatinWord="KEEP_WORD"', 'breakNonLatinWord="BREAK_WORD"')))
    assert not any(_bit7(hwp2))
    assert {p["breakNonLatin"] for p in load(hwp2).export()["paraShapes"]} == {"BREAK_WORD"}
    assert 'breakNonLatinWord="BREAK_WORD"' in zipfile.ZipFile(io.BytesIO(convert(hwp2))).read("Contents/header.xml").decode()


def test_bare_tab_item_is_hwpunit():
    """[관찰: 15차 뷰어] a tabItem outside an hp:switch is read by 한글 as HWPUNIT (10500 = 3.7 cm); HWP stores twice that."""
    doc = HwpxDocument()
    tab = doc.header.add_tab_pr(TabPr())
    doc.add_paragraph("가")
    hwpx = _patch_header(doc.to_bytes(), lambda s: re.sub(
        r'(<hh:tabPr id="%d"[^>]*?)/>' % tab, lambda m: m.group(1) + '><hh:tabItem pos="10500" type="RIGHT" leader="NONE"/></hh:tabPr>', s, count=1))
    hwp = hwpx_to_hwp(hwpx)
    stops = [struct.unpack_from("<iBB", d, 8)[0] for d in _docinfo(hwp, R.TAG_TAB_DEF) if struct.unpack_from("<i", d, 4)[0] == 1]
    assert stops == [21000]
    assert any(t["pos"] == 10500 for d in load(hwpx).export()["tabDefs"] for t in d["tabs"])
    assert any(t["pos"] == 10500 for d in load(hwp).export()["tabDefs"] for t in d["tabs"])


def test_double_wave_name_and_tab_switch_rule():
    """[관찰: 15차 뷰어] OWPML writes the double wave as DOUBLEWAVE (DOUBLE_WAVE draws nothing); in an hp:switch the case
    (HWPUNIT) value wins over the default branch."""
    assert "DOUBLEWAVE" in BORDER_TYPES and "DOUBLEWAVE" in LINE_SHAPES and "DOUBLE_WAVE" not in list(BORDER_TYPES)
    assert BORDER_TYPES.index("DOUBLE_WAVE") == BORDER_TYPES.index("DOUBLEWAVE") == 13  # the old spelling still loads
    hwpx = _doc(strike="DOUBLE_WAVE", border="DOUBLE_WAVE", leader="DOUBLE_WAVE")
    model = load(hwpx).export()
    assert any(c.get("strikeShape") == "DOUBLEWAVE" for c in model["charShapes"] if c.get("strike"))
    hwp = hwpx_to_hwp(hwpx)
    header = zipfile.ZipFile(io.BytesIO(convert(hwp))).read("Contents/header.xml").decode()
    assert 'leader="DOUBLEWAVE"' in header and "DOUBLE_WAVE" not in header
    doc = HwpxDocument()
    tab = doc.header.add_tab_pr(TabPr())
    doc.add_paragraph("가")
    sw = ('<hp:switch><hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar"><hh:tabItem pos="5250" '
          'type="RIGHT" leader="NONE" unit="HWPUNIT"/></hp:case><hp:default><hh:tabItem pos="21000" type="RIGHT" leader="NONE"/>'
          '</hp:default></hp:switch>')
    data = _patch_header(doc.to_bytes(), lambda s: re.sub(
        r'(<hh:tabPr id="%d"[^>]*?)/>' % tab, lambda m: m.group(1) + ">" + sw + "</hh:tabPr>", s, count=1))
    stops = [struct.unpack_from("<iBB", d, 8)[0] for d in _docinfo(hwpx_to_hwp(data), R.TAG_TAB_DEF) if struct.unpack_from("<i", d, 4)[0] == 1]
    assert stops == [10500]
