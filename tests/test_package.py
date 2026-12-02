import io
import zipfile
from datetime import datetime, timezone

from opendocs_hwp import HwpxDocument
from opendocs_hwp.hwpx.package import MIMETYPE

from helpers import OPF, parse_part, read_part

EXPECTED_ORDER = [
    "mimetype",
    "version.xml",
    "Contents/header.xml",
    "Contents/section0.xml",
    "Preview/PrvText.txt",
    "settings.xml",
    "META-INF/container.rdf",
    "Contents/content.hpf",
    "META-INF/container.xml",
    "META-INF/manifest.xml",
]


def make(sections: int = 1) -> bytes:
    doc = HwpxDocument()
    doc.add_paragraph("첫 문단")
    for i in range(1, sections):
        doc.add_section()
        doc.add_paragraph(f"구역 {i}")
    return doc.to_bytes()


def test_entry_order_and_compression_match_hancom():
    data = make()
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        assert [i.filename for i in infos] == EXPECTED_ORDER
        stored = {i.filename for i in infos if i.compress_type == zipfile.ZIP_STORED}
        assert stored == {"mimetype", "version.xml"}
        assert all(not (i.flag_bits & 0x08) for i in infos), "no data descriptors"
        assert zf.read("mimetype") == MIMETYPE.encode()
    # The mimetype must be readable at a fixed offset by sniffers.
    assert data[30:38] == b"mimetype"
    assert data[38:38 + len(MIMETYPE)] == MIMETYPE.encode()


def test_multiple_sections_are_listed_everywhere():
    data = make(sections=3)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = zf.namelist()
    assert [n for n in names if n.startswith("Contents/section")] == [
        "Contents/section0.xml",
        "Contents/section1.xml",
        "Contents/section2.xml",
    ]
    hpf = parse_part(data, "Contents/content.hpf")
    assert [i.get("idref") for i in hpf.iter(OPF + "itemref")] == ["header", "section0", "section1", "section2"]
    rdf = read_part(data, "META-INF/container.rdf").decode()
    assert rdf.count("SectionFile") == 3
    assert parse_part(data, "Contents/header.xml").get("secCnt") == "3"


def test_preview_text_is_utf8_crlf():
    data = make()
    assert read_part(data, "Preview/PrvText.txt") == "첫 문단\r\n".encode("utf-8")


def test_metadata_is_written():
    doc = HwpxDocument()
    doc.metadata.title = "제목"
    doc.metadata.creator = "작성자"
    doc.metadata.created = datetime(2026, 12, 2, 9, 30, 5, tzinfo=timezone.utc)
    data = doc.to_bytes()
    hpf = parse_part(data, "Contents/content.hpf")
    assert hpf.find(f"{OPF}metadata/{OPF}title").text == "제목"
    metas = {m.get("name"): m.text for m in hpf.iter(OPF + "meta")}
    assert metas["creator"] == "작성자"
    assert metas["CreatedDate"] == "2026-12-02T09:30:05Z"
    assert metas["ModifiedDate"] == "2026-12-02T09:30:05Z"


def test_output_is_deterministic_for_fixed_dates():
    def build() -> bytes:
        doc = HwpxDocument()
        doc.metadata.created = datetime(2026, 1, 1, tzinfo=timezone.utc)
        doc.add_paragraph("같은 내용", bold=True)
        return doc.to_bytes()

    assert build() == build()
