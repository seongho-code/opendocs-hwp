"""Reader for the old HWP 3.0 binary format (한글 3.x/97), converting to HWPX.

Format source: Hancom "한글 문서 파일 형식 3.0 / HWPML revision 1.2"
(https://cdn.hancom.com/link/docs/한글문서파일형식3.0_HWPML_revision1.2.pdf), sections 1-11.
"""

from .convert import SIGNATURE, convert, convert_ex, is_hwp3

__all__ = ["SIGNATURE", "convert", "convert_ex", "is_hwp3"]
