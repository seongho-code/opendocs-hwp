from __future__ import annotations

import io
import zipfile
import xml.etree.ElementTree as ET

from opendocs_hwp.hwpx import namespaces as ns

HH = "{%s}" % ns.HH
HP = "{%s}" % ns.HP
HS = "{%s}" % ns.HS
HC = "{%s}" % ns.HC
OPF = "{%s}" % ns.OPF


def read_part(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read(name)


def parse_part(data: bytes, name: str) -> ET.Element:
    return ET.fromstring(read_part(data, name))


def rebuild_zip(data: bytes, *, replace: dict[str, bytes] | None = None, compress_mimetype: bool = False,
                drop: tuple[str, ...] = (),
                add: dict[str, bytes] | None = None) -> bytes:
    """Copy a package, optionally replacing/dropping entries (to craft broken files)."""
    replace = replace or {}
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            if info.filename in drop:
                continue
            payload = replace.get(info.filename, src.read(info.filename))
            new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new.compress_type = info.compress_type
            if info.filename == "mimetype" and compress_mimetype:
                new.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(new, payload)
        for name, payload in (add or {}).items():
            dst.writestr(name, payload)
    return out.getvalue()
