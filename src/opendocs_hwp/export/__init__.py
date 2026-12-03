"""Save-as formats other than HWP/HWPX: DOCX and ODT (the TXT/HTML/Markdown ones live in the same registry).

``FORMATS`` maps a format key to ``(label, extension, mime type, export function, export_ex function)``. An export
function takes the bytes of an HWPX or HWP 5.0 document and returns the bytes of the new file; ``export_ex`` also
returns the warnings (what was approximated or left out). See ``export/docx.py`` and ``export/odt.py``.
"""

from __future__ import annotations

from . import docx, odt

#: key -> (label, extension, mime type, export(data) -> bytes, export_ex(data) -> (bytes, warnings))
FORMATS: dict[str, tuple] = {
    "docx": ("Word 문서 (DOCX)", ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             docx.export, docx.export_ex),
    "odt": ("OpenDocument 텍스트 (ODT)", ".odt", "application/vnd.oasis.opendocument.text", odt.export, odt.export_ex),
}


def format_for_path(path: str) -> str | None:
    """The key of the format a file name ends with (``.docx`` -> ``docx``), or None."""
    low = path.lower()
    for key, spec in FORMATS.items():
        if low.endswith(spec[1]):
            return key
    return None
