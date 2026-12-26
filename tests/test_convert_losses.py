"""HWPX <-> HWP 5.0: 문서 정보 and cell zones are carried, what cannot be (셀 필드 이름) is said, and a save in the other
format answers with the converter's warnings."""

from __future__ import annotations

import io
import struct
import threading
import xml.etree.ElementTree as ET

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwp5.writer import hwpx_to_hwp
from opendocs_hwp.hwpx.archive import HwpxPackage
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_tables import open_doc
from test_editor_server import request

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
OPF = "{http://www.idpf.org/2007/opf/}"
META = {"title": "분기 보고서", "subject": "매출", "author": "홍길동", "keywords": "보고 매출"}


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def source() -> bytes:
    """A document with 문서 정보, a table with a cell zone and a cell with a field name."""
    d = HwpxDocument()
    d.add_table(2, 2)
    pkg = HwpxPackage.open(d.to_bytes())
    hpf = pkg.xml("Contents/content.hpf")
    md = hpf.root.find(OPF + "metadata")
    title = md.find(OPF + "title")
    if title is None:
        title = ET.SubElement(md, OPF + "title")
    title.text = META["title"]
    for key, name in (("subject", "subject"), ("author", "creator"), ("keywords", "keyword")):
        el = next((m for m in md.findall(OPF + "meta") if m.get("name") == name), None)
        if el is None:
            el = ET.SubElement(md, OPF + "meta", {"name": name, "content": "text"})
        el.text = META[key]
    pkg.mark_dirty("Contents/content.hpf")
    name = pkg.section_names()[0]
    tbl = next(pkg.xml(name).root.iter(HP + "tbl"))
    zones = ET.Element(HP + "cellzoneList")
    ET.SubElement(zones, HP + "cellzone", {"startRowAddr": "0", "startColAddr": "0", "endRowAddr": "0", "endColAddr": "1",
                                           "borderFillIDRef": tbl.get("borderFillIDRef")})
    tbl.insert(list(tbl).index(tbl.find(HP + "tr")), zones)
    next(tbl.iter(HP + "tc")).set("name", "amount")
    pkg.mark_dirty(name)
    buf = io.BytesIO()
    pkg.save(buf)
    return buf.getvalue()


def test_summary_information_and_cell_zones_survive_hwp():
    warnings: list[str] = []
    data = hwpx_to_hwp(source(), warnings=warnings)
    assert [str(i) for i in validate_hwp(data) if i.severity == "error"] == []
    assert any("셀 필드 이름 1개" in w for w in warnings)
    meta = load(data).export()["meta"]
    assert {k: meta[k] for k in META} == META
    # the zone (row 0, columns 0-1) in the TABLE record: rows before columns, as the 한글 viewer reads them
    table = next(r for r in HwpFile.open(data).sections[0].records if r.tag == R.TAG_TABLE)
    assert struct.unpack("<5H", table.data[-10:])[:4] == (0, 0, 0, 1)
    back = convert(data)
    assert [str(i) for i in validate_hwpx(back) if i.severity == "error"] == []
    assert {k: load(back).export()["meta"][k] for k in META} == META
    pkg = HwpxPackage.open(back)
    zone = next(pkg.xml(pkg.section_names()[0]).root.iter(HP + "cellzone"))
    assert [zone.get(k) for k in ("startRowAddr", "startColAddr", "endRowAddr", "endColAddr")] == ["0", "0", "0", "1"]


def test_saving_in_the_other_format_answers_with_the_warnings(server, tmp_path):
    path = tmp_path / "a.hwpx"
    path.write_bytes(source())
    doc = open_doc(server, path)
    def save_to(target) -> dict:
        status, res, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": doc["model"], "path": str(target)})
        assert status == 200, res
        return res

    res = save_to(tmp_path / "a.hwp")
    assert res["count"] >= 1 and any("셀 필드 이름" in w for w in res["warnings"])
    assert "warnings" not in save_to(path)
