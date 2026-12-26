"""Save-as formats other than HWP/HWPX in one registry: plain text, HTML and Markdown (``text``, ``html``, ``markdown``)
and DOCX, ODT (``docx``, ``odt``). The editor's own list (labels, option descriptors, which importer opens which
extension) is ``app/formats.py``; DOCX/ODT are wired through ``app/officeio.py``.

The interface of the TXT/HTML/Markdown modules, here and in ``opendocs_hwp.importers`` (a format is added by one line
in ``app/formats.py``):

* ``export(source, warnings=None, **options) -> bytes`` in ``export/<format>.py`` (``warnings``: a list that gets what
  was left out or changed): the document as the bytes of the file. ``source`` is
  the editor model (a dict, see ``app/common.py``), the bytes or path of an HWPX/HWP file, or an adapter
  (``HwpxAdapter``/``Hwp5Adapter``). ``OPTIONS`` in the module lists the options (id, label, type, default) the editor
  offers; a value that is not valid raises ``ValueError``. A format that wants extra files (pictures next to the
  file) gets a dict in ``assets`` and fills it with ``{relative path: bytes}``; without one it keeps everything in
  the one file.
* ``import_(data, **options) -> bytes`` in ``importers/<format>.py``: the bytes of a file of that format as an HWPX
  document (bytes).

The editor model is the source because it is one shape for both formats, carries the resolved shapes and the unsaved
edits (see ``walk.py``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..docir import Doc
from .walk import Walker

Binary = Callable[[str], "tuple[bytes, str]"]


def load_model(source: Any) -> tuple[dict, Binary | None]:
    """(model, binary resolver) of whatever ``source`` is."""
    if isinstance(source, dict):
        return source, None
    if isinstance(source, (str, Path)):
        source = Path(source).read_bytes()
    if isinstance(source, (bytes, bytearray)):
        from ..app.server import load  # (the server module is heavy: only needed for files)

        source = load(bytes(source))
    if hasattr(source, "export") and hasattr(source, "binary"):
        return source.export(), source.binary
    raise TypeError("source must be a model dict, file bytes, a path or an adapter")


def build_doc(source: Any, *, binary: Binary | None = None, headers: bool = False, numbers: bool = True) -> Doc:
    model, found = load_model(source)
    return Walker(model, binary or found, headers=headers, numbers=numbers).run()


def check_options(spec: list[dict], given: dict) -> dict:
    """``given`` checked against the option descriptors ``spec`` (ValueError for an unknown option or a bad value);
    the result has every option, defaults filled in."""
    by_id = {o["id"]: o for o in spec}
    unknown = sorted(set(given) - set(by_id))
    if unknown:
        raise ValueError(f"unknown option: {', '.join(unknown)}")
    out = {}
    for o in spec:
        value = given.get(o["id"], o["default"])
        if o["type"] == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{o['id']} must be true or false")
        elif o["type"] == "choice":
            if value not in [c[0] for c in o["choices"]]:
                raise ValueError(f"{o['id']} must be one of {', '.join(c[0] for c in o['choices'])}")
        out[o["id"]] = value
    return out


#: The options every text-like format has.
COMMON_OPTIONS = [
    {"id": "headers", "label": "머리말·꼬리말 포함", "type": "bool", "default": False},
    {"id": "numbers", "label": "개요 번호 포함", "type": "bool", "default": True},
]


# -- the registry shared with the office formats (same shape as the DOCX/ODT exporters) ---------------------------------
# key -> (label, extension, mime type, export(data) -> bytes, export_ex(data) -> (bytes, warnings)). ``data`` is the bytes of an
# HWPX or HWP 5.0 document; options (encoding, images, headers ...) are keyword arguments with defaults, see each module.
# The editor's own list (with option descriptors) is app/formats.py, which reads the modules directly.
from . import docx, odt  # noqa: E402  (DOCX/ODT: export(data) -> bytes, export_ex(data) -> (bytes, warnings))
from . import html as _html, markdown as _markdown, text as _text  # noqa: E402


def _ex(func):
    def export_ex(data, **options):
        warnings: list[str] = []
        return func(data, warnings=warnings, **options), warnings

    return export_ex


FORMATS: dict[str, tuple] = {
    "docx": ("Word 문서 (DOCX)", ".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             docx.export, docx.export_ex),
    "odt": ("OpenDocument 텍스트 (ODT)", ".odt", "application/vnd.oasis.opendocument.text", odt.export, odt.export_ex),
    "txt": ("텍스트 (TXT)", ".txt", "text/plain", _text.export, _ex(_text.export)),
    "html": ("웹 문서 (HTML)", ".html", "text/html", _html.export, _ex(_html.export)),
    "md": ("마크다운 (Markdown)", ".md", "text/markdown", _markdown.export, _ex(_markdown.export)),
}


def format_for_path(path: str) -> str | None:
    """The key of the format whose extension ``path`` ends in (``.htm`` counts as HTML), or None."""
    low = str(path).lower()
    if low.endswith(".htm"):
        return "html"
    if low.endswith(".markdown"):
        return "md"
    return next((k for k, v in FORMATS.items() if low.endswith(v[1])), None)
