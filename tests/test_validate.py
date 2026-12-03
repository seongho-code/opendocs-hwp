from opendocs_hwp import HwpxDocument, validate_hwpx

from helpers import read_part, rebuild_zip


def good() -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("검증용", bold=True)
    return doc.to_bytes()


def errors(data: bytes) -> list[str]:
    return [f"{i.part}: {i.message}" for i in validate_hwpx(data) if i.severity == "error"]


def test_clean_package_has_no_issues():
    assert validate_hwpx(good()) == []


def test_manifest_item_missing_from_the_package_is_an_error_unless_linked():
    data = good()
    hpf = read_part(data, "Contents/content.hpf")
    extra = b'<opf:item id="image9" href="BinData/image9.png" media-type="image/png" isEmbeded="1"/>'
    linked = b'<opf:item id="image8" href="C:\\Users\\x\\clip.avi" media-type="image/avi" isEmbeded="0"/>'
    for item, expected in ((extra, ["Contents/content.hpf: manifest item image9 -> BinData/image9.png is not in the package"]),
                           (linked, [])):
        xml = hpf.replace(b"</opf:manifest>", item + b"</opf:manifest>")
        assert b"image" in xml and xml != hpf
        assert errors(rebuild_zip(data, replace={"Contents/content.hpf": xml})) == expected


def test_not_a_zip():
    assert errors(b"not a zip") == ["(package): not a ZIP file: File is not a zip file"]


def test_compressed_mimetype_is_an_error():
    found = errors(rebuild_zip(good(), compress_mimetype=True))
    assert found == ["mimetype: must be stored without compression"]


def test_missing_header_is_an_error():
    found = errors(rebuild_zip(good(), drop=("Contents/header.xml",)))
    assert "Contents/header.xml: missing" in found


def test_itemcnt_mismatch_is_an_error():
    data = good()
    xml = read_part(data, "Contents/header.xml").replace(b'<hh:styles itemCnt="23">', b'<hh:styles itemCnt="24">')
    found = errors(rebuild_zip(data, replace={"Contents/header.xml": xml}))
    assert found == ["Contents/header.xml: styles itemCnt=24 but has 23 item(s)"]


def test_dangling_char_pr_reference_is_an_error():
    data = good()
    xml = read_part(data, "Contents/section0.xml").replace(b'charPrIDRef="7"', b'charPrIDRef="99"')
    found = errors(rebuild_zip(data, replace={"Contents/section0.xml": xml}))
    assert found and all("charPrIDRef=99 does not exist" in f for f in found)


def test_dangling_style_reference_in_header_is_an_error():
    data = good()
    xml = read_part(data, "Contents/header.xml").replace(b'name="\xeb\xb3\xb8\xeb\xac\xb8" engName="Body" paraPrIDRef="1"',
                                                         b'name="\xeb\xb3\xb8\xeb\xac\xb8" engName="Body" paraPrIDRef="77"')
    found = errors(rebuild_zip(data, replace={"Contents/header.xml": xml}))
    assert found == ["Contents/header.xml: style 1 paraPrIDRef=77 does not exist (paraPr)"]


def test_missing_secpr_is_an_error():
    data = good()
    xml = read_part(data, "Contents/section0.xml")
    start = xml.index(b"<hp:secPr")
    end = xml.index(b"</hp:secPr>") + len(b"</hp:secPr>")
    found = errors(rebuild_zip(data, replace={"Contents/section0.xml": xml[:start] + xml[end:]}))
    assert found == ["Contents/section0.xml: first paragraph does not start with a run containing hp:secPr"]


def test_malformed_xml_is_an_error():
    found = errors(rebuild_zip(good(), replace={"settings.xml": b"<broken"}))
    assert len(found) == 1 and found[0].startswith("settings.xml: not well-formed XML")


def test_missing_namespace_declaration_is_a_warning():
    data = good()
    xml = read_part(data, "Contents/section0.xml").replace(
        b' xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history"', b"", 1
    )
    issues = validate_hwpx(rebuild_zip(data, replace={"Contents/section0.xml": xml}))
    assert [(i.severity, i.part) for i in issues] == [("warning", "Contents/section0.xml")]
