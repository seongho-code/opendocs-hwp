"""Namespace URIs and prefixes used in HWPX packages.

The prefixes and the order of the root declaration block are copied from what
Hancom 한글 (2020 / 2024, Windows) writes on ``hh:head``, ``hs:sec`` and
``opf:package``. Note that these are the ``hancom.co.kr/hwpml/2011`` URIs that
Hancom actually emits, not the ``owpml.org/owpml/2024`` URIs used by the
KS X 6101:2024 schema files.
"""

from __future__ import annotations

HA = "http://www.hancom.co.kr/hwpml/2011/app"
HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HP10 = "http://www.hancom.co.kr/hwpml/2016/paragraph"
HS = "http://www.hancom.co.kr/hwpml/2011/section"
HC = "http://www.hancom.co.kr/hwpml/2011/core"
HH = "http://www.hancom.co.kr/hwpml/2011/head"
HHS = "http://www.hancom.co.kr/hwpml/2011/history"
HM = "http://www.hancom.co.kr/hwpml/2011/master-page"
HPF = "http://www.hancom.co.kr/schema/2011/hpf"
DC = "http://purl.org/dc/elements/1.1/"
OPF = "http://www.idpf.org/2007/opf/"
OOXMLCHART = "http://www.hancom.co.kr/hwpml/2016/ooxmlchart"
HWPUNITCHAR = "http://www.hancom.co.kr/hwpml/2016/HwpUnitChar"
EPUB = "http://www.idpf.org/2007/ops"
CONFIG = "urn:oasis:names:tc:opendocument:xmlns:config:1.0"
HV = "http://www.hancom.co.kr/hwpml/2011/version"
OCF = "urn:oasis:names:tc:opendocument:xmlns:container"
ODF_MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
PKG_META = "http://www.hancom.co.kr/hwpml/2016/meta/pkg#"

# Order matters only for byte-level similarity with Hancom output.
ROOT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("ha", HA),
    ("hp", HP),
    ("hp10", HP10),
    ("hs", HS),
    ("hc", HC),
    ("hh", HH),
    ("hhs", HHS),
    ("hm", HM),
    ("hpf", HPF),
    ("dc", DC),
    ("opf", OPF),
    ("ooxmlchart", OOXMLCHART),
    ("hwpunitchar", HWPUNITCHAR),
    ("epub", EPUB),
    ("config", CONFIG),
)


def root_namespace_attrs() -> dict[str, str]:
    """The full ``xmlns:*`` block Hancom puts on every main XML root."""
    return {f"xmlns:{prefix}": uri for prefix, uri in ROOT_PREFIXES}

#: the root tag of a master page part: ``hm:masterPage``, or a bare ``masterPage`` as 한글 also writes it
#: [관찰: hwpxlib error_20250808, error_20260806]
MASTER_PAGE_TAGS = ("{%s}masterPage" % HM, "masterPage")
