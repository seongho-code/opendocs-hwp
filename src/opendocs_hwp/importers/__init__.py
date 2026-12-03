"""Reading plain text, HTML and Markdown files as new HWPX documents (파일 > 열기 for other formats).

Each format module has ``import_(data: bytes, **options) -> bytes`` returning the bytes of an HWPX document (see the
interface note in ``opendocs_hwp.export``). The readers parse into the neutral tree of ``opendocs_hwp.docir``;
``build.py`` writes that tree through the library's HWPX writer. A file that cannot be read raises ``ImportFailed``
(a ``ValueError``: the editor answers 400 with the message).

Limits, so that a hostile or huge file cannot hang or exhaust the editor: ``MAX_BYTES`` for the file, ``MAX_DEPTH`` for
nested elements (deeper ones are flattened), ``MAX_CELLS`` for table cells, ``MAX_SPAN`` for a merged cell,
``MAX_IMAGE`` for one picture and ``MAX_IMAGES_TOTAL`` for all of them. Nothing is ever fetched from a network, and
a picture file is read only when it lies inside the folder of the file being opened (``base_dir``).
"""

from __future__ import annotations

MAX_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 100
MAX_NODES = 1_500_000
MAX_CELLS = 40_000
MAX_SPAN = 200
MAX_IMAGE = 20 * 1024 * 1024
MAX_IMAGES_TOTAL = 100 * 1024 * 1024
MAX_PARAGRAPHS = 400_000


class ImportFailed(ValueError):
    """The file cannot be read as a document of this format."""


def check_size(data: bytes) -> None:
    if not isinstance(data, (bytes, bytearray)):
        raise ImportFailed("the file content must be bytes")
    if len(data) > MAX_BYTES:
        raise ImportFailed(f"the file is too big ({len(data) // (1024 * 1024)} MB; the limit is {MAX_BYTES // (1024 * 1024)} MB)")
