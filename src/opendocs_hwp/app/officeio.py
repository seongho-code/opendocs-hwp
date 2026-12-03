"""DOCX / ODT in the editor: opening (import into a new unsaved HWPX document) and saving a copy (export).

The converters live in ``opendocs_hwp.importers`` and ``opendocs_hwp.export``; this module only sniffs files and
wraps their errors. Wiring in ``app/server.py``: ``Session.open`` calls :func:`sniff` and :func:`convert_in`,
``POST /api/doc/<id>/export`` calls :func:`export_bytes`.
"""

from __future__ import annotations

import io
import zipfile

from ..export import FORMATS, format_for_path
from ..importers import docx as _docx, odt as _odt
from ..office.safe import OfficeError

IMPORT_EXTENSIONS = (".docx", ".odt")
#: The keys of ``export.FORMATS`` this module writes (the registry also holds TXT/HTML/Markdown, see app/formats.py).
OFFICE_FORMATS = ("docx", "odt")


def sniff(data: bytes, suffix: str = "") -> str | None:
    """"docx", "odt" or None for the bytes of a file (by its package, not by its name; the name only decides for
    packages that carry neither marker)."""
    if data[:4] != b"PK\x03\x04":
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "mimetype" in names:
                head = zf.read("mimetype")[:100]
                if head.startswith(b"application/vnd.oasis.opendocument.text"):
                    return "odt"
                if head.startswith(b"application/hwp+zip"):
                    return None
            if "[Content_Types].xml" in names and any(n.startswith("word/") for n in names):
                return "docx"
    except Exception:  # noqa: BLE001 - a damaged package is not ours; load() reports it (UnicodeDecodeError, BadZipFile, ...)
        pass
    low = suffix.lower()
    return low.lstrip(".") if low in IMPORT_EXTENSIONS else None


def convert_in(kind: str, data: bytes) -> tuple[bytes, list[str]]:
    """(HWPX bytes, warnings) for DOCX/ODT bytes. Raises OfficeError (a ValueError) for a damaged or hostile file."""
    try:
        return (_docx if kind == "docx" else _odt).import_ex(data)
    except OfficeError:
        raise
    except RecursionError:
        raise OfficeError("the document is nested too deeply") from None
    except Exception as exc:  # noqa: BLE001 - whatever a damaged file does to the parsers
        raise OfficeError(f"cannot read the document: {exc}") from None


def export_bytes(fmt: str, data: bytes) -> tuple[bytes, list[str]]:
    """(file bytes, warnings) for the bytes of an HWPX or HWP 5.0 document."""
    spec = FORMATS.get(fmt) if fmt in OFFICE_FORMATS else None
    if spec is None:
        raise OfficeError(f"unknown export format {fmt!r}")
    return spec[4](data)


__all__ = ["FORMATS", "IMPORT_EXTENSIONS", "OFFICE_FORMATS", "OfficeError", "convert_in", "export_bytes", "format_for_path", "sniff"]
