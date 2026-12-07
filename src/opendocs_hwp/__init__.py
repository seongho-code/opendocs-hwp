"""opendocs-hwp: read/write Hancom 한글 documents from public format information.

본 제품은 한컴의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.

Licensed under the Apache License, Version 2.0 (LICENSE, NOTICE). 한글, HWP and 한컴 are trademarks of Hancom Inc.;
this project is independent of Hancom.
"""

__version__ = "0.1.0"

from . import units  # noqa: E402
from .hwp5.document import HwpFile  # noqa: E402
from .hwp5.validate import validate_hwp  # noqa: E402
from .hwpx.archive import HwpxError  # noqa: E402
from .hwpx.document import Cell, HeaderFooter, HwpxDocument, Note, Paragraph, Run, Table  # noqa: E402
from .hwpx.editor import HwpxFile  # noqa: E402
from .hwpx.section import PageSetup  # noqa: E402
from .hwpx.validate import Issue, validate_hwpx  # noqa: E402

__all__ = ["Cell", "HeaderFooter", "HwpFile", "HwpxDocument", "HwpxError", "HwpxFile", "Issue", "Note", "PageSetup", "Paragraph", "Run", "Table", "units", "validate_hwp", "validate_hwpx", "__version__"]
