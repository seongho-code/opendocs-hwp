"""HWPX container (ZIP) writer.

Entry order, compression and the small XML parts mirror what Hancom 한글
writes:

====================  ============  =========================================
entry                 compression   notes
====================  ============  =========================================
mimetype              stored        must be first, ``application/hwp+zip``
version.xml           stored
Contents/header.xml   deflate
Contents/sectionN.xml deflate
Preview/PrvText.txt   deflate       UTF-8 plain-text preview, CRLF lines
settings.xml          deflate
META-INF/container.rdf deflate
Contents/content.hpf  deflate       OPF manifest + spine + metadata
META-INF/container.xml deflate      rootfiles
META-INF/manifest.xml deflate       empty ODF manifest
====================  ============  =========================================

BinData/<id>.<ext>   stored        embedded images, listed in content.hpf

``Preview/PrvImage.png`` (a thumbnail) is optional and not written.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import namespaces as ns
from .xmlwriter import Element, to_xml_bytes

MIMETYPE = "application/hwp+zip"
PREVIEW_TEXT_LIMIT = 1024  # characters; the preview is informational only

APPLICATION_NAME = "opendocs-hwp"


@dataclass
class Metadata:
    title: str = ""
    creator: str = ""
    subject: str = ""
    description: str = ""
    keywords: str = ""
    language: str = "ko"
    created: datetime | None = None
    modified: datetime | None = None
    last_saved_by: str = ""


@dataclass(frozen=True)
class BinaryItem:
    """An embedded file (image) stored under ``BinData/``."""

    item_id: str  # manifest id referenced by hc:img@binaryItemIDRef, e.g. "image1"
    extension: str  # png | jpg | gif | bmp
    media_type: str
    data: bytes
    embedded: bool = True  # isEmbeded: 한글 writes 0 for OLE objects
    link: str = ""  # a linked file outside the package (isEmbeded="0", href = this path, no data in the ZIP)

    @property
    def path(self) -> str:
        return self.link or f"BinData/{self.item_id}.{self.extension}"


@dataclass(frozen=True)
class ExtraPart:
    """Another part listed in the manifest (a master page, a chart): ``spine`` also lists it in the reading order."""

    item_id: str
    href: str
    media_type: str
    data: bytes
    spine: bool = False
    listed: bool = True  # False: written to the package but not listed in the manifest (한글 does not list charts)


# Already-compressed formats are stored as-is.
_STORED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}


@dataclass
class PackageParts:
    """Serialized XML parts ready to be zipped."""

    header_xml: bytes
    section_xmls: list[bytes]
    preview_lines: list[str] = field(default_factory=list)
    caret: tuple[int, int, int] = (0, 0, 0)  # list, paragraph, character position
    metadata: Metadata = field(default_factory=Metadata)
    app_version: str = "0.1.0"
    binaries: list[BinaryItem] = field(default_factory=list)
    extra_parts: list[ExtraPart] = field(default_factory=list)


def _iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_KO_WEEKDAYS = ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")


def _korean_date(value: datetime) -> str:
    """Format like Hancom's ``date`` meta: ``2026년 12월 2일 수요일 오후 6:59:09``."""
    local = value.astimezone()
    ampm = "오전" if local.hour < 12 else "오후"
    hour12 = local.hour % 12 or 12
    return (
        f"{local.year}년 {local.month}월 {local.day}일 {_KO_WEEKDAYS[local.weekday()]} "
        f"{ampm} {hour12}:{local.minute:02d}:{local.second:02d}"
    )


def version_xml(app_version: str) -> bytes:
    return to_xml_bytes(
        Element(
            "hv:HCFVersion",
            {
                "xmlns:hv": ns.HV,
                "tagetApplication": "WORDPROCESSOR",  # sic, as written by Hancom
                "major": 5,
                "minor": 1,
                "micro": 0,
                "buildNumber": 1,
                "os": 1,
                "xmlVersion": "1.4",
                "application": APPLICATION_NAME,
                "appVersion": app_version,
            },
        )
    )


def settings_xml(caret: tuple[int, int, int] = (0, 0, 0)) -> bytes:
    return to_xml_bytes(
        Element(
            "ha:HWPApplicationSetting",
            {"xmlns:ha": ns.HA, "xmlns:config": ns.CONFIG},
            [Element("ha:CaretPosition", {"listIDRef": caret[0], "paraIDRef": caret[1], "pos": caret[2]})],
        )
    )


def container_xml() -> bytes:
    return to_xml_bytes(
        Element(
            "ocf:container",
            {"xmlns:ocf": ns.OCF, "xmlns:hpf": ns.HPF},
            [
                Element(
                    "ocf:rootfiles",
                    children=[
                        Element(
                            "ocf:rootfile",
                            {"full-path": "Contents/content.hpf", "media-type": "application/hwpml-package+xml"},
                        ),
                        Element("ocf:rootfile", {"full-path": "Preview/PrvText.txt", "media-type": "text/plain"}),
                        Element(
                            "ocf:rootfile",
                            {"full-path": "META-INF/container.rdf", "media-type": "application/rdf+xml"},
                        ),
                    ],
                )
            ],
        )
    )


def manifest_xml() -> bytes:
    return to_xml_bytes(Element("odf:manifest", {"xmlns:odf": ns.ODF_MANIFEST}))


def container_rdf(section_count: int) -> bytes:
    root = Element("rdf:RDF", {"xmlns:rdf": ns.RDF})

    def part(href: str, kind: str) -> None:
        root.sub(
            "rdf:Description",
            {"rdf:about": ""},
            [Element("ns0:hasPart", {"xmlns:ns0": ns.PKG_META, "rdf:resource": href})],
        )
        root.sub(
            "rdf:Description",
            {"rdf:about": href},
            [Element("rdf:type", {"rdf:resource": ns.PKG_META + kind})],
        )

    part("Contents/header.xml", "HeaderFile")
    for i in range(section_count):
        part(f"Contents/section{i}.xml", "SectionFile")
    root.sub("rdf:Description", {"rdf:about": ""}, [Element("rdf:type", {"rdf:resource": ns.PKG_META + "Document"})])
    return to_xml_bytes(root)


def content_hpf(
    section_count: int,
    meta: Metadata,
    created: datetime,
    modified: datetime,
    binaries: list[BinaryItem] = (),  # type: ignore[assignment]
    extra_parts: list[ExtraPart] = (),  # type: ignore[assignment]
) -> bytes:
    root = Element("opf:package", {**ns.root_namespace_attrs(), "version": "", "unique-identifier": "", "id": ""})

    metadata = root.sub("opf:metadata")
    metadata.sub("opf:title", children=[meta.title] if meta.title else [])
    metadata.sub("opf:language", children=[meta.language])

    def text_meta(name: str, value: str) -> None:
        metadata.sub("opf:meta", {"name": name, "content": "text"}, [value] if value else [])

    text_meta("creator", meta.creator)
    text_meta("subject", meta.subject)
    text_meta("description", meta.description)
    text_meta("lastsaveby", meta.last_saved_by or meta.creator)
    text_meta("CreatedDate", _iso_z(created))
    text_meta("ModifiedDate", _iso_z(modified))
    text_meta("date", _korean_date(created))
    text_meta("keyword", meta.keywords)

    manifest = root.sub("opf:manifest")
    manifest.sub("opf:item", {"id": "header", "href": "Contents/header.xml", "media-type": "application/xml"})
    for i in range(section_count):
        manifest.sub(
            "opf:item", {"id": f"section{i}", "href": f"Contents/section{i}.xml", "media-type": "application/xml"}
        )
    manifest.sub("opf:item", {"id": "settings", "href": "settings.xml", "media-type": "application/xml"})
    for item in binaries:
        # sic: "isEmbeded" is how 한글 spells it.
        manifest.sub(
            "opf:item", {"id": item.item_id, "href": item.path, "media-type": item.media_type,
                         "isEmbeded": 1 if item.embedded else 0}
        )
    for part in extra_parts:
        if part.listed:
            manifest.sub("opf:item", {"id": part.item_id, "href": part.href, "media-type": part.media_type})

    spine = root.sub("opf:spine")
    spine.sub("opf:itemref", {"idref": "header", "linear": "yes"})
    for part in extra_parts:
        if part.spine:
            spine.sub("opf:itemref", {"idref": part.item_id, "linear": "yes"})
    for i in range(section_count):
        spine.sub("opf:itemref", {"idref": f"section{i}", "linear": "yes"})
    return to_xml_bytes(root)


def preview_text(lines: list[str]) -> bytes:
    text = "\r\n".join(line.replace("\n", " ").replace("\t", " ") for line in lines)
    return (text[:PREVIEW_TEXT_LIMIT] + "\r\n").encode("utf-8")


def build_package(parts: PackageParts) -> bytes:
    """Assemble the HWPX ZIP in memory and return its bytes.

    Building in memory (instead of streaming) guarantees that sizes and CRCs
    are written in the local headers, without data descriptors.
    """
    meta = parts.metadata
    now = datetime.now(timezone.utc)
    created = meta.created or meta.modified or now
    modified = meta.modified or created
    zip_time = modified.astimezone().timetuple()[:6]
    if zip_time[0] < 1980:
        zip_time = (1980, 1, 1, 0, 0, 0)

    n = len(parts.section_xmls)
    entries: list[tuple[str, bytes, int]] = [
        ("mimetype", MIMETYPE.encode("ascii"), zipfile.ZIP_STORED),
        ("version.xml", version_xml(parts.app_version), zipfile.ZIP_STORED),
        ("Contents/header.xml", parts.header_xml, zipfile.ZIP_DEFLATED),
        *((f"Contents/section{i}.xml", xml, zipfile.ZIP_DEFLATED) for i, xml in enumerate(parts.section_xmls)),
        ("Preview/PrvText.txt", preview_text(parts.preview_lines), zipfile.ZIP_DEFLATED),
        ("settings.xml", settings_xml(parts.caret), zipfile.ZIP_DEFLATED),
        ("META-INF/container.rdf", container_rdf(n), zipfile.ZIP_DEFLATED),
        ("Contents/content.hpf", content_hpf(n, meta, created, modified, parts.binaries, parts.extra_parts),
         zipfile.ZIP_DEFLATED),
        ("META-INF/container.xml", container_xml(), zipfile.ZIP_DEFLATED),
        ("META-INF/manifest.xml", manifest_xml(), zipfile.ZIP_DEFLATED),
        *((part.href, part.data, zipfile.ZIP_DEFLATED) for part in parts.extra_parts),
        *(
            (
                item.path,
                item.data,
                zipfile.ZIP_STORED if item.extension in _STORED_EXTENSIONS else zipfile.ZIP_DEFLATED,
            )
            for item in parts.binaries
            if not item.link
        ),
    ]

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, data, compression in entries:
            info = zipfile.ZipInfo(name, date_time=zip_time)
            info.compress_type = compression
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return buffer.getvalue()
