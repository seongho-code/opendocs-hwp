import xml.etree.ElementTree as ET

from opendocs_hwp.hwpx.xmlwriter import XML_DECLARATION, Element, to_xml_bytes


def test_self_closing_and_attribute_formatting():
    el = Element("a:b", {"n": 3, "t": True, "f": False, "skip": None, "s": "x"})
    assert el.to_string() == '<a:b n="3" t="1" f="0" s="x"/>'


def test_text_and_attribute_escaping():
    el = Element("t", {"v": 'a"b<c>&\n\t'}, ['<x> & "y"'])
    out = el.to_string()
    assert out == '<t v="a&quot;b&lt;c&gt;&amp;&#10;&#9;">&lt;x&gt; &amp; "y"</t>'
    parsed = ET.fromstring(out)
    assert parsed.get("v") == 'a"b<c>&\n\t'
    assert parsed.text == '<x> & "y"'


def test_illegal_xml_characters_are_removed():
    el = Element("t", children=["a\x00b\x0bc\x1fd\ud800e"])
    assert el.to_string() == "<t>abcde</t>"


def test_mixed_content_order_is_preserved():
    el = Element("hp:t", children=["앞", Element("hp:tab"), "뒤"])
    assert el.to_string() == "<hp:t>앞<hp:tab/>뒤</hp:t>"


def test_document_has_hancom_style_declaration_and_no_bom():
    data = to_xml_bytes(Element("root"))
    assert data.startswith(XML_DECLARATION.encode())
    assert XML_DECLARATION.endswith(' standalone="yes" ?>')
    assert not data.startswith(b"\xef\xbb\xbf")
