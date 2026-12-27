"""HWP 5.0 writer: fields, drawing objects, equations and the small controls.

Record layouts were compared with 한글-saved files (hwplib samples); the
sample-gated tests at the end do that comparison when OPENDOCS_HWP_SAMPLES
points at them.
"""

import io
import os
import struct
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpFile, HwpxDocument, validate_hwp
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.to_hwpx import convert_ex
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx import namespaces as ns
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx
from opendocs_hwp.hwpx import namespaces as ns

RUN = '<hp:run charPrIDRef="0"><hp:t>MARK</hp:t></hp:run>'


def convert(snippet: str, *, valid: bool = True) -> tuple[bytes, HwpFile]:
    """A one-paragraph HWPX whose body run is replaced by ``snippet``, converted to HWP 5.0."""
    doc = HwpxDocument()
    doc.add_paragraph("MARK")
    buf = io.BytesIO()
    doc.save(buf, format="hwpx")
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "Contents/section0.xml":
                text = data.decode("utf-8")
                assert RUN in text
                data = text.replace(RUN, snippet).encode("utf-8")
            dst.writestr(info, data)
    hwp = hwpx_to_hwp(out.getvalue())
    if valid:
        assert validate_hwp(hwp) == []
    return hwp, HwpFile.open(hwp)


def records(f: HwpFile) -> list[R.Record]:
    return f.records("BodyText/Section0")


def find(f: HwpFile, ctrl: str) -> list[tuple[int, R.Record]]:
    cid = ctrl.encode("latin-1")[::-1]
    return [(k, r) for k, r in enumerate(records(f)) if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == cid]


def tags(recs: list[R.Record], start: int, level: int) -> list[tuple[str, int]]:
    """(tag name, level) of the records below ``recs[start]`` (which has ``level``)."""
    out = []
    for r in recs[start + 1:]:
        if r.level <= level:
            break
        out.append((r.name, r.level - level))
    return out


def wstr(text: str) -> bytes:
    return struct.pack("<H", len(text)) + text.encode("utf-16-le")


# -- fields --------------------------------------------------------------------------

CLICK = ('Clickhere:set:66:Direction:wstring:23:이곳을 마우스로 누르고 내용을 입력하세요. '
         'HelpState:wstring:0:  ')


def field(kind: str, name: str, command: str, dirty: str = "0", fid: str = "1775756197", prop: str = "9") -> str:
    return (f'<hp:ctrl><hp:fieldBegin id="{fid}" type="{kind}" name="{name}" editable="1" dirty="{dirty}" zorder="-1" '
            f'fieldid="627272811"><hp:parameters cnt="2" name=""><hp:integerParam name="Prop">{prop}</hp:integerParam>'
            f'<hp:stringParam name="Command" xml:space="preserve">{command}</hp:stringParam></hp:parameters>'
            f'</hp:fieldBegin></hp:ctrl>')


def field_end(fid: str = "1775756197") -> str:
    return f'<hp:ctrl><hp:fieldEnd beginIDRef="{fid}" fieldid="627272811"/></hp:ctrl>'


def test_click_here_field_layout_and_reading():
    xml = ('<hp:run charPrIDRef="0">' + field("CLICK_HERE", "이름", CLICK, dirty="1") + "<hp:t>홍길동</hp:t>"
           + field_end() + "</hp:run>")
    data, f = convert(xml)
    (k, head), = find(f, "%clk")
    recs = records(f)
    # CTRL_HEADER: id, attribute (editable + changed), other byte, command, instance id and a zero DWORD
    attr, other, n = struct.unpack_from("<IBH", head.data, 4)
    assert (attr, other) == (0x8001, 9)
    assert head.data[11:11 + 2 * n].decode("utf-16-le") == CLICK
    assert struct.unpack_from("<II", head.data, 11 + 2 * n) == (1775756197, 0)
    assert len(head.data) == 4 + 7 + 2 * n + 8
    # the name sits in a CTRL_DATA parameter set (item 0x4000, string)
    assert recs[k + 1].tag == R.TAG_CTRL_DATA and recs[k + 1].level == head.level + 1
    assert recs[k + 1].data == struct.pack("<HhHHHH", 0x021B, 1, 0, 0x4000, 1, 2) + "이름".encode("utf-16-le")
    # text: begin (code 3), value, end (code 4: id with the other byte, then 1)
    text = next(r.data for r in recs if r.tag == R.TAG_PARA_TEXT and b"%" in r.data)
    begin = text.index(struct.pack("<H", 3) + b"klc%")
    end = text.index(struct.pack("<H", 4) + b"klc\x09")
    assert text[end + 2:end + 14] == b"klc\x09" + struct.pack("<I", 1) + b"\x00" * 4
    assert begin < end
    assert f.fields["이름"] == "홍길동" and f.text == "홍길동"
    f.fields["이름"] = "김철수"
    assert f.fields["이름"] == "김철수"


def test_untouched_click_here_field_is_not_dirty():
    xml = ('<hp:run charPrIDRef="0">' + field("CLICK_HERE", "", CLICK) + "<hp:t>안내문</hp:t>" + field_end()
           + "</hp:run>")
    _, f = convert(xml)
    (k, head), = find(f, "%clk")
    assert struct.unpack_from("<I", head.data, 4)[0] == 1  # editable only
    assert all(r.tag != R.TAG_CTRL_DATA for r in records(f))  # no name, no CTRL_DATA


def test_click_here_command_is_built_from_the_parameters():
    snippet = ('<hp:run charPrIDRef="0"><hp:ctrl><hp:fieldBegin id="7" type="CLICK_HERE" name="x" editable="1" '
               'dirty="0"><hp:parameters cnt="2" name=""><hp:stringParam name="Direction">이름</hp:stringParam>'
               '<hp:stringParam name="HelpState">도움</hp:stringParam></hp:parameters></hp:fieldBegin></hp:ctrl>'
               "<hp:t>이름</hp:t>" + field_end("7") + "</hp:run>")
    _, f = convert(snippet)
    (_, head), = find(f, "%clk")
    n = struct.unpack_from("<H", head.data, 9)[0]
    command = head.data[11:11 + 2 * n].decode("utf-16-le")
    body = "Direction:wstring:2:이름 HelpState:wstring:2:도움 "
    assert command == f"Clickhere:set:{len(body)}:{body} "


def test_hyperlink_and_other_field_kinds():
    xml = ('<hp:run charPrIDRef="0">' + field("HYPERLINK", "", "http\\://example.com;1;0;0;", prop="0", fid="5")
           + "<hp:t>링크</hp:t>" + field_end("5") + field("DATE", "", "yyyy", prop="0", fid="6") + "<hp:t>날짜</hp:t>"
           + field_end("6") + "</hp:run>")
    _, f = convert(xml)
    heads = [r for _, r in find(f, "%hlk") + find(f, "%dte")]
    assert len(heads) == 2
    n = struct.unpack_from("<H", heads[0].data, 9)[0]
    assert heads[0].data[11:11 + 2 * n].decode("utf-16-le") == "http\\://example.com;1;0;0;"
    assert f.text == "링크날짜"


def test_unknown_field_type_raises():
    xml = '<hp:run charPrIDRef="0"><hp:ctrl><hp:fieldBegin id="1" type="NO_SUCH"/></hp:ctrl></hp:run>'
    with pytest.raises(R.HwpError):
        convert(xml)


def test_bookmark_and_hidden_comment_and_index_mark():
    xml = ('<hp:run charPrIDRef="0"><hp:ctrl><hp:bookmark name="abc123"/></hp:ctrl>'
           '<hp:ctrl><hp:indexmark><hp:firstKey>ABC</hp:firstKey><hp:secondKey>DEF</hp:secondKey></hp:indexmark></hp:ctrl>'
           f'<hp:ctrl><hp:hiddenComment><hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="TOP">'
           '<hp:p id="0" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>숨은 글</hp:t></hp:run></hp:p>'
           '</hp:subList></hp:hiddenComment></hp:ctrl><hp:t>본문</hp:t></hp:run>')
    _, f = convert(xml)
    recs = records(f)
    (k, bokm), = find(f, "bokm")
    assert bokm.data == b"mkob" and recs[k + 1].data == (
        struct.pack("<HhHHHH", 0x021B, 1, 0, 0x4000, 1, 6) + "abc123".encode("utf-16-le"))
    (_, idxm), = find(f, "idxm")
    assert idxm.data == b"mxdi" + wstr("ABC") + wstr("DEF") + b"\x00\x00" and len(idxm.data) == 22
    (k, tcmt), = find(f, "tcmt")
    assert tcmt.data == b"tmct"
    assert recs[k + 1].tag == R.TAG_LIST_HEADER and len(recs[k + 1].data) == 16
    assert struct.unpack_from("<h", recs[k + 1].data)[0] == 1
    assert recs[k + 2].tag == R.TAG_PARA_HEADER and recs[k + 2].level == recs[k + 1].level
    assert "숨은 글" in [p.text for p in f.iter_paragraphs()] or "본문" in f.text


def test_new_number_page_hiding_and_page_number_control():
    xml = ('<hp:run charPrIDRef="0"><hp:ctrl><hp:newNum num="23" numType="PAGE"/></hp:ctrl>'
           '<hp:ctrl><hp:pageHiding hideHeader="1" hideFooter="0" hideMasterPage="0" hideBorder="1" hideFill="0" '
           'hidePageNum="1"/></hp:ctrl><hp:ctrl><hp:newNum num="2" numType="TABLE"/></hp:ctrl>'
           '<hp:ctrl><hp:pageNumCtrl pageStartsOn="ODD"/></hp:ctrl><hp:t>본문</hp:t></hp:run>')
    _, f = convert(xml)
    nwno = [r.data for _, r in find(f, "nwno")]
    assert nwno == [b"onwn" + struct.pack("<IH", 0, 23), b"onwn" + struct.pack("<IH", 4, 2)]
    (_, pghd), = find(f, "pghd")
    assert pghd.data == b"dhgp" + struct.pack("<I", 1 | 8 | 32)  # 한글's value for border + page number is 0x28
    (_, pgct), = find(f, "pgct")
    assert pgct.data == b"tcgp" + struct.pack("<I", 2)


def test_ruby_text_and_overlapped_characters():
    xml = ('<hp:run charPrIDRef="0"><hp:dutmal posType="BOTTOM" szRatio="50" option="4" styleIDRef="3" align="CENTER">'
           '<hp:mainText>ABC</hp:mainText><hp:subText>1234</hp:subText></hp:dutmal>'
           '<hp:compose circleType="SHAPE_CIRCLE" charSz="-3" composeType="SPREAD" composeText="12" charPrCnt="2">'
           '<hp:charPr prIDRef="0"/><hp:charPr prIDRef="4294967295"/></hp:compose><hp:t>x</hp:t></hp:run>')
    _, f = convert(xml)
    (_, tdut), = find(f, "tdut")
    assert tdut.data == b"tudt" + wstr("ABC") + wstr("1234") + struct.pack("<5I", 1, 50, 4, 3, 3)
    (_, tcps), = find(f, "tcps")
    assert tcps.data == b"spct" + wstr("12") + struct.pack("<BbBB", 1, -3, 1, 2) + struct.pack("<II", 0, 0xFFFFFFFF)
    assert "x" in f.text


def test_highlighter_range_tags_and_other_text_children():
    xml = ('<hp:run charPrIDRef="0"><hp:t>가<hp:markpenBegin color="#FFFF00"/>나다<hp:markpenEnd/>라'
           '<hp:titleMark ignore="0"/><hp:nbSpace/>마</hp:t></hp:run>')
    _, f = convert(xml)
    recs = records(f)
    k = next(k for k, r in enumerate(recs) if r.tag == R.TAG_PARA_RANGE_TAG)
    assert struct.unpack("<III", recs[k].data) == (17, 19, 2 << 24 | 0x00FFFF)  # after the 16 characters of the section and column definitions
    assert recs[k - 1].tag == R.TAG_PARA_LINE_SEG  # after the line segments, as in 한글's files
    header = next(r for r in recs if r.tag == R.TAG_PARA_HEADER)
    assert struct.unpack_from("<H", header.data, 14)[0] == 1  # range tag count
    assert "가나다라" in f.text


def test_unclosed_highlighter_ends_with_the_paragraph():
    _, f = convert('<hp:run charPrIDRef="0"><hp:t>가<hp:markpenBegin color="#FF0000"/>나</hp:t></hp:run>')
    rec = next(r for r in records(f) if r.tag == R.TAG_PARA_RANGE_TAG)
    assert struct.unpack("<III", rec.data) == (17, 18, 2 << 24 | 0x0000FF)


# -- drawing objects -----------------------------------------------------------------

MATRICES = ('<hp:renderingInfo><hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            '<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
            '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>')
LINE = ('<hp:lineShape color="#000000" width="33" style="SOLID" endCap="FLAT" headStyle="NORMAL" tailStyle="NORMAL" '
        'headfill="1" tailfill="1" headSz="MEDIUM_MEDIUM" tailSz="MEDIUM_MEDIUM" outlineStyle="NORMAL" alpha="0"/>')
SHADOW = '<hp:shadow type="NONE" color="#B2B2B2" offsetX="0" offsetY="0" alpha="0"/>'
WHITE = '<hc:fillBrush><hc:winBrush faceColor="#FFFFFF" hatchColor="#000000" alpha="0"/></hc:fillBrush>'
COMMON = ('<hp:sz width="{w}" widthRelTo="ABSOLUTE" height="{h}" heightRelTo="ABSOLUTE" protect="0"/>'
          '<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="0" allowOverlap="1" holdAnchorAndSO="0" '
          'vertRelTo="PAPER" horzRelTo="PAPER" vertAlign="TOP" horzAlign="LEFT" vertOffset="12063" horzOffset="10339"/>'
          '<hp:outMargin left="0" right="0" top="0" bottom="0"/>')


def shape(tag: str, w: int, h: int, geometry: str, *, attrs: str = "", fill: str = WHITE, extra: str = "",
          comment: str = "도형입니다.", group: int = 0, common: bool = True) -> str:
    tail = COMMON.format(w=w, h=h) if common else ""
    return (f'<hp:{tag} id="2134107576" zOrder="0" numberingType="PICTURE" textWrap="IN_FRONT_OF_TEXT" '
            f'textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" href="" groupLevel="{group}" instid="1060365753" {attrs}>'
            f'<hp:offset x="0" y="0"/><hp:orgSz width="{w}" height="{h}"/><hp:curSz width="{w}" height="{h}"/>'
            f'<hp:flip horizontal="0" vertical="0"/><hp:rotationInfo angle="0" centerX="{w // 2}" centerY="{h // 2}" '
            f'rotateimage="1"/>{MATRICES}{LINE}{fill}{SHADOW}{extra}{geometry}{tail}'
            f'<hp:shapeComment>{comment}</hp:shapeComment></hp:{tag}>')


def draw_text(text: str, valign: str = "CENTER") -> str:
    return (f'<hp:drawText lastWidth="11589" name="" editable="0"><hp:subList id="" textDirection="HORIZONTAL" '
            f'lineWrap="BREAK" vertAlign="{valign}" linkListIDRef="0" linkListNextIDRef="0" textWidth="0" textHeight="0" '
            f'hasTextRef="0" hasNumRef="0"><hp:p id="0" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0">'
            f'<hp:t>{text}</hp:t></hp:run></hp:p></hp:subList><hp:textMargin left="283" right="283" top="283" '
            f'bottom="283"/></hp:drawText>')


def rect_points(w: int, h: int) -> str:
    return "".join(f'<hc:pt{k} x="{x}" y="{y}"/>' for k, (x, y) in enumerate([(0, 0), (w, 0), (w, h), (0, h)]))


def run(*items: str) -> str:
    return '<hp:run charPrIDRef="0">' + "".join(items) + "</hp:run>"


def test_rectangle_with_text_matches_the_layout_of_hancom():
    xml = run(shape("rect", 11589, 8319, draw_text("안녕") + rect_points(11589, 8319), attrs='ratio="20"'))
    _, f = convert(xml)
    recs = records(f)
    (k, gso), = find(f, "gso ")
    assert gso.data[:4] == b" osg" and len(gso.data) == 44 + 2 + 2 * 6  # common attributes + "도형입니다."
    kids = tags(recs, k, gso.level)
    assert kids == [("SHAPE_COMPONENT", 1), ("CTRL_DATA", 2), ("LIST_HEADER", 2), ("PARA_HEADER", 2), ("PARA_TEXT", 3),
                    ("PARA_CHAR_SHAPE", 3), ("PARA_LINE_SEG", 3), ("SHAPE_COMPONENT_RECTANGLE", 2)]
    comp = recs[k + 1]
    assert comp.data[:8] == b"cer$cer$" and len(comp.data) == 252
    assert struct.unpack_from("<I", comp.data, 36)[0] == 0x01080000  # bit 19 always, bit 24 with text
    assert comp.data[196:] == (struct.pack("<IiIB", 0, 33, 0xD1000041, 0) + struct.pack("<I", 1)
                               + struct.pack("<IIi", 0xFFFFFF, 0, -1) + struct.pack("<I", 0) + b"\x00"
                               + struct.pack("<IIii", 0, 0xB2B2B2, 0, 0) + b"\x00" * 6)
    assert recs[k + 2].data == b"\x00" * 6
    lst = recs[k + 3].data
    assert len(lst) == 33 and struct.unpack_from("<hHI", lst) == (1, 0, 0x20)  # one paragraph, vertical centre
    assert struct.unpack_from("<4HI", lst, 8) == (283, 283, 283, 283, 11589) and lst[20:] == b"\x00" * 13
    geo = recs[-1] if recs[-1].tag == R.TAG_SHAPE_COMPONENT_RECTANGLE else next(
        r for r in recs if r.tag == R.TAG_SHAPE_COMPONENT_RECTANGLE)
    assert geo.data == struct.pack("<B8i", 20, 0, 0, 11589, 0, 11589, 8319, 0, 8319)
    assert any(p.text == "안녕" for p in f.iter_paragraphs())


def test_line_ellipse_arc_polygon_and_curve_geometry():
    line = shape("line", 10200, 200, '<hc:startPt x="0" y="0"/><hc:endPt x="10200" y="200"/>', attrs='isReverseHV="0"')
    ellipse = shape("ellipse", 7404, 4438, "".join(
        f'<hc:{n} x="{x}" y="{y}"/>' for n, (x, y) in [("center", (3702, 2219)), ("ax1", (7404, 2219)),
                                                      ("ax2", (3702, 0)), ("start1", (1, 2)), ("end1", (3, 4)),
                                                      ("start2", (5, 6)), ("end2", (7, 8))]),
                    attrs='intervalDirty="1" hasArcPr="1" arcType="PIE"')
    arc = shape("arc", 11460, 5040, '<hc:center x="0" y="0"/><hc:ax1 x="0" y="5040"/><hc:ax2 x="11460" y="0"/>',
                attrs='type="CHORD"')
    polygon = shape("polygon", 24420, 14400, "".join(f'<hc:pt x="{x}" y="{y}"/>' for x, y in
                                                      [(8040, 0), (18660, 3600), (11520, 7560), (24420, 11520)]))
    curve = shape("curve", 100, 100, '<hp:seg type="CURVE" x1="0" y1="0" x2="50" y2="60"/>'
                                     '<hp:seg type="LINE" x1="50" y1="60" x2="100" y2="100"/>')
    _, f = convert(run(line, ellipse, arc, polygon, curve))
    recs = records(f)
    geo = {r.tag: r.data for r in recs if R.TAG_SHAPE_COMPONENT_LINE <= r.tag <= R.TAG_SHAPE_COMPONENT_CURVE}
    assert geo[R.TAG_SHAPE_COMPONENT_LINE] == struct.pack("<4iI", 0, 0, 10200, 200, 0)
    assert geo[R.TAG_SHAPE_COMPONENT_ELLIPSE] == struct.pack("<I14i", 1 | 2 | 1 << 2, 3702, 2219, 7404, 2219, 3702, 0,
                                                             1, 2, 3, 4, 5, 6, 7, 8)
    assert len(geo[R.TAG_SHAPE_COMPONENT_ELLIPSE]) == 60
    assert geo[R.TAG_SHAPE_COMPONENT_ARC] == struct.pack("<B6i", 2, 0, 0, 0, 5040, 11460, 0)  # 25 bytes as in 한글
    assert geo[R.TAG_SHAPE_COMPONENT_POLYGON] == struct.pack("<i8i", 4, 8040, 0, 18660, 3600, 11520, 7560, 24420, 11520)
    assert geo[R.TAG_SHAPE_COMPONENT_CURVE] == struct.pack("<i6i", 3, 0, 0, 50, 60, 100, 100) + b"\x01\x00" + b"\x00" * 4
    ids = [r.data[:8] for r in recs if r.tag == R.TAG_SHAPE_COMPONENT]
    assert ids == [b"nil$nil$", b"lle$lle$", b"cra$cra$", b"lop$lop$", b"ruc$ruc$"]


def test_rotation_and_flip_are_kept():
    xml = run(shape("rect", 1000, 500, rect_points(1000, 500)).replace(
        '<hp:flip horizontal="0" vertical="0"/><hp:rotationInfo angle="0" centerX="500" centerY="250"',
        '<hp:flip horizontal="1" vertical="0"/><hp:rotationInfo angle="30" centerX="400" centerY="200"').replace(
        'e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/><hc:rotMatrix', 'e1="2" e2="0" e3="0" e4="0" e5="1" e6="0"/><hc:rotMatrix'))
    _, f = convert(xml)
    comp = next(r.data for r in records(f) if r.tag == R.TAG_SHAPE_COMPONENT)
    assert struct.unpack_from("<I", comp, 36)[0] == 0x80001
    assert struct.unpack_from("<hii", comp, 40) == (30, 400, 200)
    assert struct.unpack_from("<H6d", comp, 50)[2:] == (0.0, 0.0, 0.0, 1.0, 0.0)  # translation matrix
    assert struct.unpack_from("<6d", comp, 100)[0] == 2.0  # scale matrix e1


def test_container_with_children():
    children = (shape("rect", 5589, 2865, rect_points(5589, 2865), group=1, common=False)
                + shape("line", 1000, 0, '<hc:startPt x="0" y="0"/><hc:endPt x="1000" y="0"/>', group=1, common=False))
    group = shape("container", 17372, 3250, "", fill="")
    group = group.replace(LINE, "").replace(SHADOW, "")
    # the children come first inside hp:container, the container's own size and position last
    group = group.replace("<hp:sz ", children + "<hp:sz ", 1)
    _, f = convert(run(group))
    recs = records(f)
    (k, gso), = find(f, "gso ")
    comps = [(r.level - gso.level, r.data) for r in recs[k:] if r.tag == R.TAG_SHAPE_COMPONENT]
    assert [lv for lv, _ in comps] == [1, 2, 2]
    top = comps[0][1]
    assert top[:8] == b"noc$noc$" and top[-14:] == struct.pack("<H", 2) + b"cer$nil$" + b"\x00" * 4
    assert comps[1][1][:4] == b"cer$" and comps[1][1][4:8] != b"cer$"  # a child writes its id once
    assert struct.unpack_from("<H", comps[1][1], 12)[0] == 1  # group level
    geometry = [(r.name, r.level - gso.level) for r in recs[k:] if R.TAG_SHAPE_COMPONENT_LINE <= r.tag <= R.TAG_SHAPE_COMPONENT_CURVE]
    assert geometry == [("SHAPE_COMPONENT_RECTANGLE", 3), ("SHAPE_COMPONENT_LINE", 3)]


def test_gradient_and_image_fills():
    gradient = ('<hc:fillBrush><hc:gradation type="LINEAR" angle="90" centerX="0" centerY="0" step="50" colorNum="2" '
                'stepCenter="40" alpha="0"><hc:color value="#FF0000"/><hc:color value="#0000FF"/></hc:gradation></hc:fillBrush>')
    brush = ET_fill(gradient)
    from opendocs_hwp.hwp5.writer import fill_bytes
    # [관찰] 한글 writes a BYTE type and five INT32 (hwplib basic_etc.hwp), not the six INT16 of the spec table
    assert fill_bytes(brush) == (struct.pack("<IB5i", 4, 1, 90, 0, 0, 50, 2) + struct.pack("<II", 0x0000FF, 0xFF0000)
                                 + struct.pack("<I", 1) + b"\x28" + b"\x00")
    three = ET_fill(gradient.replace('colorNum="2"', 'colorNum="3"').replace(
        '<hc:color value="#0000FF"/>', '<hc:color value="#00FF00"/><hc:color value="#0000FF"/>'))
    assert fill_bytes(three)[25:37] == struct.pack("<3i", 0, 50, 100)
    image = ET_fill('<hc:fillBrush><hc:imgBrush mode="TOTAL"><hc:img binaryItemIDRef="image1" bright="0" contrast="0" '
                    'effect="REAL_PIC" alpha="0"/></hc:imgBrush></hc:fillBrush>')
    assert fill_bytes(image, {"image1": 3}) == (struct.pack("<I", 2) + struct.pack("<BbbBH", 5, 0, 0, 0, 3)
                                                + struct.pack("<I", 0) + b"\x00")
    with pytest.raises(R.HwpError):
        fill_bytes(image, {})
    assert fill_bytes(None) == b"\x00" * 8


def ET_fill(xml: str):
    import xml.etree.ElementTree as ET

    return ET.fromstring(xml.replace("<hc:", "<hc:", 1).replace(
        "<hc:fillBrush>", f'<hc:fillBrush xmlns:hc="{ns.HC}">', 1))


def test_line_attributes_arrows_and_unsupported_shadow():
    arrows = LINE.replace('headStyle="NORMAL"', 'headStyle="ARROW"').replace('tailSz="MEDIUM_MEDIUM"', 'tailSz="LARGE_LARGE"')
    xml = run(shape("line", 100, 100, '<hc:startPt x="0" y="0"/><hc:endPt x="100" y="100"/>').replace(LINE, arrows))
    _, f = convert(xml)
    comp = next(r.data for r in records(f) if r.tag == R.TAG_SHAPE_COMPONENT)
    attr = struct.unpack_from("<I", comp, 196 + 8)[0]
    assert attr & 0x3F == 1 and attr >> 6 & 1 == 1  # solid, flat end
    assert attr >> 10 & 0x3F == 1 and attr >> 16 & 0x3F == 0  # arrow head, plain tail
    assert attr >> 22 & 0xF == 4 and attr >> 26 & 0xF == 8 and attr >> 30 == 3
    shadowed = shape("rect", 10, 10, rect_points(10, 10)).replace('type="NONE"', 'type="PARELLELOGRAM"')
    with pytest.raises(R.HwpError):
        convert(run(shadowed))


def test_caption_on_a_shape():
    cap = ('<hp:caption side="BOTTOM" fullSz="0" width="8504" gap="850" lastWidth="4072"><hp:subList id="" '
           'textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="TOP"><hp:p id="0" paraPrIDRef="0" styleIDRef="0">'
           '<hp:run charPrIDRef="0"><hp:t>그림 1</hp:t></hp:run></hp:p></hp:subList></hp:caption>')
    xml = run(shape("rect", 100, 100, rect_points(100, 100)).replace("<hp:shapeComment>", cap + "<hp:shapeComment>"))
    _, f = convert(xml)
    recs = records(f)
    (k, gso), = find(f, "gso ")
    head = recs[k + 1]
    assert head.tag == R.TAG_LIST_HEADER and head.level == gso.level + 1
    assert head.data == struct.pack("<hHI", 1, 0, 0) + struct.pack("<IIHI", 3, 8504, 850, 4072) + b"\x00" * 8
    assert [r.tag for r in recs[k + 2:k + 5]] == [R.TAG_PARA_HEADER, R.TAG_PARA_TEXT, R.TAG_PARA_CHAR_SHAPE]
    assert next(r for r in recs[k:] if r.tag == R.TAG_SHAPE_COMPONENT).level == gso.level + 1


def test_equation_record():
    xml = run('<hp:equation id="1137177714" zOrder="0" numberingType="EQUATION" textWrap="TOP_AND_BOTTOM" '
              'textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" version="Equation Version 60" baseLine="61" '
              'textColor="#FF0000" baseUnit="1100" lineMode="CHAR" font="HYhwpEQ">'
              '<hp:sz width="3825" widthRelTo="ABSOLUTE" height="3311" heightRelTo="ABSOLUTE" protect="0"/>'
              '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
              'vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
              '<hp:outMargin left="56" right="56" top="0" bottom="0"/><hp:shapeComment>수식입니다.</hp:shapeComment>'
              '<hp:script>{"123"} over {123 sqrt {3466}}</hp:script></hp:equation>')
    _, f = convert(xml)
    recs = records(f)
    (k, eqed), = find(f, "eqed")
    assert eqed.data[:4] == b"deqe"
    attr, = struct.unpack_from("<I", eqed.data, 4)
    assert attr & 1 and attr >> 26 & 7 == 3  # inline, numbered as an equation
    assert struct.unpack_from("<II", eqed.data, 16) == (3825, 3311)
    eq = recs[k + 1]
    assert eq.tag == R.TAG_EQEDIT and eq.level == eqed.level + 1
    script = '{"123"} over {123 sqrt {3466}}'
    expected = struct.pack("<I", 0) + wstr(script) + struct.pack("<IIhH", 1100, 0x0000FF, 61, 0)
    assert eq.data == expected + wstr("Equation Version 60") + wstr("HYhwpEQ")


def test_picture_border_line():
    image = HwpxDocument()
    from test_hwp5_writer import png

    image.add_picture(png(40, 20))
    from opendocs_hwp import HwpxFile  # noqa: F401  (the package is importable)

    buf = io.BytesIO()
    image.save(buf, format="hwpx")
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "Contents/section0.xml":
                text = data.decode("utf-8")
                marker = "<hp:effects/>" if "<hp:effects/>" in text else None
                line = ('<hp:lineShape color="#FF0000" width="100" style="DASH" endCap="ROUND" headStyle="NORMAL" '
                        'tailStyle="NORMAL" headfill="1" tailfill="1" headSz="MEDIUM_MEDIUM" tailSz="MEDIUM_MEDIUM" '
                        'outlineStyle="NORMAL" alpha="0"/>')
                assert "<hp:imgRect>" in text
                text = text.replace("<hp:imgRect>", line + "<hp:imgRect>", 1)
                data = text.encode("utf-8")
                del marker
            dst.writestr(info, data)
    hwp = hwpx_to_hwp(out.getvalue())
    assert validate_hwp(hwp) == []
    pic = next(r.data for r in HwpFile.open(hwp).records("BodyText/Section0") if r.tag == R.TAG_SHAPE_COMPONENT_PICTURE)
    color, width, attr = struct.unpack_from("<IiI", pic)
    assert (color, width) == (0x0000FF, 100)
    assert attr & 0x3F == 3 and attr >> 30 == 3  # DASH = HWP 3 (fine dots in 한글); arrow fill flags


def test_still_unsupported_elements_raise():
    for xml in ('<hp:ole/>', '<hp:ctrl><hp:unknownThing/></hp:ctrl>', "<hp:t>a<hp:unknownMark/></hp:t>"):
        with pytest.raises(R.HwpError):
            convert(run(xml))


# -- 한글-saved samples (optional) ---------------------------------------------------


def samples(kind: str) -> dict[str, Path]:
    folder = os.environ.get("OPENDOCS_HWP_SAMPLES")
    return {p.name: p for p in sorted(Path(folder).rglob(f"*.{kind}"))} if folder else {}


def first(path: Path | bytes, tag: int, ctrl: str | None = None, nth: int = 0) -> R.Record:
    recs = [r for r in HwpFile.open(path).records("BodyText/Section0") if r.tag == tag
            and (ctrl is None or r.data[:4] == ctrl.encode("latin-1")[::-1])]
    return recs[nth]


def record_sizes(path: Path | bytes, ctrl: str) -> list[tuple[str, int, int]]:
    """(tag, relative level, size) of the object records after the first CTRL_HEADER with ``ctrl``."""
    recs = HwpFile.open(path).records("BodyText/Section0")
    k = next(k for k, r in enumerate(recs) if r.tag == R.TAG_CTRL_HEADER and r.data[:4] == ctrl.encode("latin-1")[::-1])
    out = []
    for r in recs[k + 1:]:
        if r.level <= recs[k].level:
            break
        if r.tag not in (R.TAG_PARA_LINE_SEG, R.TAG_PARA_CHAR_SHAPE):
            out.append((r.name, r.level - recs[k].level, len(r.data)))
    return out


needs_samples = pytest.mark.skipif(not samples("hwpx") or not samples("hwp"), reason="OPENDOCS_HWP_SAMPLES not set")


@needs_samples
def test_text_box_rectangle_has_the_records_hancom_wrote():
    ours = record_sizes(hwpx_to_hwp(samples("hwpx")["reader_writer_sample1.hwpx"]), "gso ")
    # sizes of 한글's rectangle with two paragraphs of text (basic_글상자.hwp, second shape)
    assert ours[:4] == [("SHAPE_COMPONENT", 1, 252), ("CTRL_DATA", 2, 6), ("LIST_HEADER", 2, 33),
                        ("PARA_HEADER", 2, 24)]
    assert ours[-1] == ("SHAPE_COMPONENT_RECTANGLE", 2, 33)


@needs_samples
def test_rectangle_text_box_list_header_equals_hancoms():
    path = samples("hwp")["basic_글상자.hwp"]
    recs = HwpFile.open(path).records("BodyText/Section0")
    theirs = next(r.data for k, r in enumerate(recs) if r.tag == R.TAG_LIST_HEADER and len(r.data) == 33
                  and recs[k - 2].tag == R.TAG_SHAPE_COMPONENT)
    ours = first(hwpx_to_hwp(samples("hwpx")["reader_writer_sample1.hwpx"]), R.TAG_LIST_HEADER, None, 0)
    assert theirs[4:8] == ours.data[4:8] == b"\x20\x00\x00\x00" and len(ours.data) == len(theirs)
    assert ours.data[8:16] == theirs[8:16]  # the four 283 margins


@needs_samples
def test_line_tail_container_and_equation_match_hancom():
    container = hwpx_to_hwp(samples("hwpx")["reader_writer_SimpleContainer.hwpx"])
    line = first(container, R.TAG_SHAPE_COMPONENT, None, 3).data  # container, pic, pic, line
    theirs = first(samples("hwp")["basic_선-사각형-타원.hwp"], R.TAG_SHAPE_COMPONENT, None, 0).data
    assert line[-43:] == theirs[-43:]  # line, fill and shadow of a default line, byte for byte
    top = first(container, R.TAG_SHAPE_COMPONENT, None, 0).data
    ref = first(samples("hwp")["basic_묶음.hwp"], R.TAG_SHAPE_COMPONENT, None, 0).data
    assert (len(top) - 214, len(ref) - 210) == (0, 0) and top[:8] == ref[:8] == b"noc$noc$"
    assert top[-4:] == ref[-4:] == b"\x00" * 4

    eq = first(hwpx_to_hwp(samples("hwpx")["reader_writer_SimpleEquation.hwpx"]), R.TAG_EQEDIT).data
    ref = first(samples("hwp")["basic_수식.hwp"], R.TAG_EQEDIT).data

    def parts(data: bytes) -> tuple:
        n = struct.unpack_from("<H", data, 4)[0]
        p = 6 + 2 * n
        size, colour, base, zero, vlen = struct.unpack_from("<IIhHH", data, p)
        return (struct.unpack_from("<I", data, 0)[0], data[p + 14:p + 14 + 2 * vlen].decode("utf-16-le"), zero,
                data[p + 14 + 2 * vlen:])

    assert parts(eq)[:3] == parts(ref)[:3]


@needs_samples
def test_fields_and_page_controls_match_hancom():
    ours = hwpx_to_hwp(samples("hwpx")["reader_writer_sample1.hwpx"])
    theirs = samples("hwp")["basic_필드-누름틀.hwp"]
    a, b = first(ours, R.TAG_CTRL_HEADER, "%clk"), first(theirs, R.TAG_CTRL_HEADER, "%clk")
    assert a.data[:4] == b.data[:4] and a.data[8] == b.data[8] == 9  # id, other byte
    assert len(a.data) - 2 * struct.unpack_from("<H", a.data, 9)[0] == len(b.data) - 2 * struct.unpack_from("<H", b.data, 9)[0]
    end = struct.pack("<H", 4) + b"klc\x09" + struct.pack("<I", 1)
    assert any(end in r.data for r in HwpFile.open(ours).records("BodyText/Section0") if r.tag == R.TAG_PARA_TEXT)
    assert any(end in r.data for r in HwpFile.open(theirs).records("BodyText/Section0") if r.tag == R.TAG_PARA_TEXT)

    pages = hwpx_to_hwp(samples("hwpx")["reader_writer_PageFunctions.hwpx"])
    for ctrl, ref in (("nwno", "basic_새번호지정.hwp"), ("pghd", "basic_페이지숨김.hwp")):
        assert len(first(pages, R.TAG_CTRL_HEADER, ctrl).data) == len(first(samples("hwp")[ref], R.TAG_CTRL_HEADER, ctrl).data)


@needs_samples
def test_converted_hancom_samples_with_these_features_read_back():
    from opendocs_hwp import HwpxFile

    for name in ("reader_writer_sample1.hwpx", "reader_writer_SimpleContainer.hwpx", "reader_writer_SimpleEquation.hwpx",
                 "reader_writer_PageFunctions.hwpx", "error_20250523_프로젝트_계획서.hwpx",
                 "tool_textextractor_RectInRect.hwpx", "tool_textextractor_Table.hwpx"):
        path = samples("hwpx")[name]
        data = hwpx_to_hwp(path)
        assert validate_hwp(data) == [], name
        assert HwpFile.open(data).text == HwpxFile.open(path).text, name


def test_hatch_style_numbers_are_zero_based_both_ways():
    # 무늬 종류 0~5, -1 = none [관찰: 한글's basic_etc.hwp stores 4 and draws a + grid, i.e. CROSS]
    import xml.etree.ElementTree as ET
    from opendocs_hwp.hwp5.to_hwpx_head import Rd, fill_brush
    from opendocs_hwp.hwp5.writer import fill_bytes
    from opendocs_hwp.hwpx.xmlwriter import to_xml_bytes

    styles = ["HORIZONTAL", "VERTICAL", "BACK_SLASH", "SLASH", "CROSS", "CROSS_DIAGONAL"]
    for number, style in enumerate(styles):
        brush = ET.fromstring(
            '<hc:fillBrush xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">'
            f'<hc:winBrush faceColor="#C75252" hatchColor="#315F97" hatchStyle="{style}" alpha="0"/></hc:fillBrush>')
        data = fill_bytes(brush)
        assert struct.unpack_from("<i", data, 12)[0] == number
        back = to_xml_bytes(fill_brush(Rd(data), lambda _id: None)).decode()
        assert f'hatchStyle="{style}"' in back
    plain = ET.fromstring('<hc:fillBrush xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">'
                          '<hc:winBrush faceColor="#C75252" hatchColor="#000000" alpha="0"/></hc:fillBrush>')
    assert struct.unpack_from("<i", fill_bytes(plain), 12)[0] == -1
    assert "hatchStyle" not in to_xml_bytes(fill_brush(Rd(fill_bytes(plain)), lambda _id: None)).decode()


# -- values and shapes of 한글's own HWPX files --------------------------------------


def test_highlighter_around_controls():
    """한글 puts hp:markpenBegin/End directly in a run, around a table or a field."""
    _, f = convert('<hp:run charPrIDRef="0"><hp:markpenBegin color="#FFFF00"/><hp:t>가나</hp:t><hp:markpenEnd/></hp:run>')
    rec = next(r for r in records(f) if r.tag == R.TAG_PARA_RANGE_TAG)
    assert struct.unpack("<III", rec.data) == (16, 18, 2 << 24 | 0x00FFFF)
    _, f = convert('<hp:run charPrIDRef="0"><hp:markpenBegin color="#FFFF00"/><hp:markpenEnd/><hp:t>가</hp:t></hp:run>')
    assert not any(r.tag == R.TAG_PARA_RANGE_TAG for r in records(f))  # it covers nothing


BOX = ('<hp:run charPrIDRef="0"><hp:rect id="1" zOrder="0" numberingType="PICTURE" textWrap="SQUARE">'
       '<hp:offset x="4294967295" y="0"/><hp:orgSz width="1000" height="1000"/>'
       '<hp:drawText lastWidth="1000" name=""><hp:subList/></hp:drawText>'
       '<hp:sz width="1000" height="1000"/><hp:pos vertOffset="4294964867" horzOffset="4294967295"/>'
       '<hp:outMargin left="4294967295" right="0" top="0" bottom="0"/></hp:rect></hp:run>')


def test_wrapped_offsets_and_a_text_box_without_paragraphs():
    hwp, f = convert(BOX)
    (_, ctrl), = find(f, "gso ")
    assert struct.unpack_from("<ii", ctrl.data, 8) == (-2429, -1)
    assert struct.unpack_from("<H", ctrl.data, 28)[0] == 0xFFFF
    back = convert_ex(hwp)[0]  # the empty text box got an empty paragraph, so it can be read again
    assert validate_hwpx(back) == []


def test_cell_margin_of_minus_one_takes_the_table_margin():
    doc = HwpxDocument()
    doc.add_table(1, 1)
    buf = io.BytesIO()
    doc.save(buf, format="hwpx")
    pkg = HwpxPackage.open(buf.getvalue())
    name = pkg.section_names()[0]
    root = pkg.xml(name).root
    hp = "{%s}" % ns.HP
    inner = next(root.iter(hp + "inMargin"))
    cell = next(root.iter(hp + "cellMargin"))
    for side in ("left", "right", "top", "bottom"):
        cell.set(side, "4294967295")
    pkg.mark_dirty(name)
    out = io.BytesIO()
    pkg.save(out)
    f = HwpFile.open(hwpx_to_hwp(out.getvalue()))
    cell_list = next(r for r in records(f) if r.tag == R.TAG_LIST_HEADER)
    assert list(struct.unpack_from("<4H", cell_list.data, 24)) == [int(inner.get(k)) for k in ("left", "right", "top", "bottom")]


def test_a_value_no_field_holds_is_refused_in_korean():
    with pytest.raises(R.HwpError, match="저장할 수|담을 수"):
        convert(BOX.replace('left="4294967295"', 'left="70000"'))


def test_outline_and_numbering_zero_stay_zero():
    doc = HwpxDocument()
    doc.add_paragraph("MARK")
    buf = io.BytesIO()
    doc.save(buf, format="hwpx")
    pkg = HwpxPackage.open(buf.getvalue())
    name = pkg.section_names()[0]
    next(pkg.xml(name).root.iter("{%s}secPr" % ns.HP)).set("outlineShapeIDRef", "0")
    head = pkg.xml(pkg.header_name()).root
    for heading in head.iter("{%s}heading" % ns.HH):
        if heading.get("type") == "NONE":
            heading.set("type", "NUMBER")
    pkg.mark_dirty(name)
    pkg.mark_dirty(pkg.header_name())
    out = io.BytesIO()
    pkg.save(out)
    hwp = hwpx_to_hwp(out.getvalue())
    f = HwpFile.open(hwp)
    (_, secd), = find(f, "secd")
    assert struct.unpack_from("<H", secd.data, 20)[0] == 0
    assert validate_hwpx(convert_ex(hwp)[0]) == []


def test_section_without_its_definition_is_refused():
    doc = HwpxDocument()
    doc.add_paragraph("MARK")
    buf = io.BytesIO()
    doc.save(buf, format="hwpx")
    pkg = HwpxPackage.open(buf.getvalue())
    name = pkg.section_names()[0]
    root = pkg.xml(name).root
    for p in list(root):
        root.remove(p)
    pkg.mark_dirty(name)
    out = io.BytesIO()
    pkg.save(out)
    with pytest.raises(R.HwpError, match="구역"):
        hwpx_to_hwp(out.getvalue())


def test_other_xml_parts_in_the_spine_are_not_sections():
    doc = HwpxDocument()
    doc.add_paragraph("본문")
    buf = io.BytesIO()
    doc.save(buf, format="hwpx")
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            if info.filename == "Contents/content.hpf":
                data = data.replace(b"</opf:manifest>", b'<opf:item id="bib" href="Custom/bibliography.xml" '
                                    b'media-type="application/xml"/></opf:manifest>')
                data = data.replace(b"</opf:spine>", b'<opf:itemref idref="bib" linear="yes"/></opf:spine>')
            dst.writestr(info, data)
        dst.writestr("Custom/bibliography.xml", '<?xml version="1.0"?><Sources/>')
    assert validate_hwpx(out.getvalue()) == []
    assert HwpxPackage.open(out.getvalue()).section_names() == ["Contents/section0.xml"]
    assert validate_hwp(hwpx_to_hwp(out.getvalue())) == []


def test_text_art_keeps_a_font_style_name_and_line_breaks():
    xml = ('<hp:run charPrIDRef="0"><hp:textart id="1" zOrder="0" text="첫 줄\u240d\u240a둘째">'
           '<hp:orgSz width="1000" height="1000"/><hp:curSz width="1000" height="1000"/>'
           '<hp:textartPr fontName="함초롬바탕" fontStyle="진하게" fontType="TTF" textShape="RECTANGLE"/>'
           '<hp:sz width="1000" height="1000"/><hp:pos/></hp:textart></hp:run>')
    hwp, f = convert(xml)
    rec = next(r for r in records(f) if r.name == "SHAPE_COMPONENT_TEXTART")
    assert "첫 줄\r\n둘째".encode("utf-16-le") in rec.data and "진하게".encode("utf-16-le") in rec.data
    with zipfile.ZipFile(io.BytesIO(convert_ex(hwp)[0])) as z:
        back = z.read("Contents/section0.xml").decode("utf-8")
    assert 'fontStyle="진하게"' in back and "첫 줄\u240d\u240a둘째" in back
