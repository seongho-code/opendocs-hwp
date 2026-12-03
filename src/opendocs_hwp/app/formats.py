"""The file formats of the editor's 열기 and 다른 이름으로 저장: one list, so a format is added by one line.

A format is the two native ones (HWPX and HWP 5.0: saving them is a save) or a foreign one with an *exporter*
(``export(source, **options) -> bytes``, module ``opendocs_hwp.export.<x>``) and/or an *importer*
(``import_(data, **options) -> bytes`` of HWPX, module ``opendocs_hwp.importers.<x>``); see the note in
``opendocs_hwp/export/__init__.py``. Saving as a foreign format is an export: it never changes the open document's path or
format. Opening one converts it to a new, unsaved HWPX document. ``GET /api/formats`` hands the list to the browser,
which builds the format chooser of the file dialog from it (including the options each exporter declares).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Format:
    id: str
    label: str
    ext: str  # the extension a saved file gets (with the dot)
    exts: tuple[str, ...] = ()  # every extension that belongs to the format (lower case)
    native: bool = False
    exporter: str | None = None  # module with export()
    importer: str | None = None  # module with import_()
    office: bool = False  # DOCX/ODT: opened and exported through app/officeio.py (export(data) -> bytes, no options)

    def module(self, which: str):
        name = self.exporter if which == "export" else self.importer
        return importlib.import_module(name) if name else None


#: Add a format here.
FORMATS: list[Format] = [
    Format("hwpx", "한글 문서 (.hwpx)", ".hwpx", (".hwpx",), native=True),
    Format("hwp", "한글 97~ 문서 (.hwp)", ".hwp", (".hwp",), native=True),
    Format("txt", "텍스트 문서 (.txt)", ".txt", (".txt",), exporter="opendocs_hwp.export.text",
           importer="opendocs_hwp.importers.text"),
    Format("html", "HTML 문서 (.html)", ".html", (".html", ".htm"), exporter="opendocs_hwp.export.html",
           importer="opendocs_hwp.importers.html"),
    Format("md", "Markdown 문서 (.md)", ".md", (".md", ".markdown"), exporter="opendocs_hwp.export.markdown",
           importer="opendocs_hwp.importers.markdown"),
    Format("docx", "Word 문서 (.docx)", ".docx", (".docx",), exporter="opendocs_hwp.export.docx",
           importer="opendocs_hwp.importers.docx", office=True),
    Format("odt", "OpenDocument 텍스트 (.odt)", ".odt", (".odt",), exporter="opendocs_hwp.export.odt",
           importer="opendocs_hwp.importers.odt", office=True),
]

BY_ID = {f.id: f for f in FORMATS}


def import_format(path: Path) -> Format | None:
    """The foreign format whose importer opens ``path`` (by its extension), or None. DOCX/ODT are not among them:
    ``Session.open`` recognises those by their package (``officeio.sniff``), whatever the name."""
    suffix = path.suffix.lower()
    return next((f for f in FORMATS if f.importer and not f.office and suffix in f.exts), None)


def export_format(format_id: object) -> Format | None:
    """The TXT/HTML/Markdown ... format of an export request (DOCX/ODT go to ``Session.export_office``)."""
    f = BY_ID.get(format_id) if isinstance(format_id, str) else None
    return f if f is not None and f.exporter and not f.office else None


def listing() -> dict:
    """The answer of ``GET /api/formats``."""
    save = []
    for f in FORMATS:
        entry = {"id": f.id, "label": f.label, "ext": f.ext, "exts": list(f.exts), "native": f.native}
        if f.exporter and not f.office:
            entry["options"] = list(getattr(f.module("export"), "OPTIONS", []))
        if f.native or f.exporter:
            save.append(entry)
    open_exts = [e for f in FORMATS if f.native or f.importer for e in f.exts]
    return {"save": save, "open": {"exts": open_exts, "foreign": [e for f in FORMATS if f.importer for e in f.exts]}}
