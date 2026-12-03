"""교정 부호 (proofreading mark) fields: the spec lists only their control ids (FIELD_REVISION_*, `%%*d` ...), no
sample has their data, so they are read, shown (js/marks.js) and kept, never made. These tests check that they are
read as ``REVISION_*`` fields in both formats, survive the editor's save and the HWPX <-> HWP conversion, and that
the one file with such a field that 한글 wrote (hwplib's basic_etc.hwp, a ``%unk`` field with ``$RevisionSimpleChange;``)
is kept. Fields made by hand here follow the HWPX layout of the other fields; that 한글 reads them is not verified."""

from __future__ import annotations

import io
import os
import re
import zipfile
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.to_hwpx import convert as hwp_to_hwpx
from opendocs_hwp.hwp5.writer import FIELD_IDS, hwpx_to_hwp

from test_editor_merge import controls, valid
from test_editor_tables import open_doc, save
from test_editor_merge import server  # noqa: F401  (fixture)

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def revision_hwpx(kinds=("REVISION_DELETE", "REVISION_SIMPLEINSERT", "REVISION_TRANSFER")) -> bytes:
    """A document whose second paragraph holds one revision field per kind around a word."""
    doc = HwpxDocument()
    doc.add_paragraph("교정")
    doc.add_paragraph("앞")
    data = doc.to_bytes()
    z = zipfile.ZipFile(io.BytesIO(data))
    xml = z.read("Contents/section0.xml").decode()
    parts = ""
    for n, kind in enumerate(kinds, 1):
        fid = 2000000000 + n
        parts += (f'<hp:ctrl><hp:fieldBegin id="{fid}" type="{kind}" name="" editable="0" dirty="0" zorder="-1" '
                  f'fieldid="{fid}"><hp:parameters cnt="2" name=""><hp:integerParam name="Prop">0</hp:integerParam>'
                  f'<hp:stringParam name="Command"></hp:stringParam></hp:parameters></hp:fieldBegin></hp:ctrl>'
                  f'<hp:t>글{n}</hp:t><hp:ctrl><hp:fieldEnd beginIDRef="{fid}" fieldid="{fid}"/></hp:ctrl>')
    xml, count = re.subn(r"<hp:t>앞</hp:t>", "<hp:t>앞</hp:t>" + parts, xml, count=1)
    assert count == 1
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for info in z.infolist():
            payload = xml.encode() if info.filename == "Contents/section0.xml" else z.read(info.filename)
            new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new.compress_type = info.compress_type
            dst.writestr(new, payload)
    return out.getvalue()


def revision_file(tmp_path: Path, hwp: bool = False) -> Path:
    data = revision_hwpx()
    path = tmp_path / ("rev.hwp" if hwp else "rev.hwpx")
    path.write_bytes(hwpx_to_hwp(data) if hwp else data)
    return path


def revision_types(model: dict) -> list[str]:
    return [f["fieldType"] for f in controls(model, "fieldBegin")]


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_revision_fields_are_read_by_type_and_kept_by_the_editor(server, tmp_path, hwp):  # noqa: F811
    path = revision_file(tmp_path, hwp)
    before = path.read_bytes()
    model = valid(before)
    assert revision_types(model) == ["REVISION_DELETE", "REVISION_SIMPLEINSERT", "REVISION_TRANSFER"]
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == before  # an unchanged save is byte for byte the same
    # a changed paragraph keeps the fields (they are rewritten with it)
    doc = open_doc(server, path)
    model = doc["model"]
    para = next(p for p in model["sections"][0]["paragraphs"] if any(it.get("kind") == "fieldBegin" for it in p["items"]))
    para["items"].append({"t": "!", "cs": para["items"][0]["cs"]})
    save(server, doc, model)
    after = valid(path.read_bytes())
    assert revision_types(after) == ["REVISION_DELETE", "REVISION_SIMPLEINSERT", "REVISION_TRANSFER"]
    if hwp:
        f = HwpFile.open(path.read_bytes())
        ids = {r.data[:4][::-1] for s in f.cfb.streams() if s.startswith("BodyText") for r in f.records(s)
               if r.tag == 0x47 and r.data[3:4] == b"%"}
        assert ids == {FIELD_IDS["REVISION_DELETE"].encode(), FIELD_IDS["REVISION_SIMPLEINSERT"].encode(),
                       FIELD_IDS["REVISION_TRANSFER"].encode()}


def test_revision_fields_survive_the_conversion_both_ways():
    data = revision_hwpx()
    hwp = hwpx_to_hwp(data)
    assert revision_types(valid(hwp)) == revision_types(valid(data))
    back = hwp_to_hwpx(hwp)
    assert revision_types(valid(back)) == revision_types(valid(data))
    assert [f["fieldType"] for f in controls(load(back).export(), "fieldBegin")]  # the text between stays too


def test_revision_field_ids_follow_the_spec_table():
    # spec table 128 (FIELD_REVISION_*): the four characters of each id
    spec = {"SIGN": "%sig", "DELETE": "%%*d", "ATTACH": "%%*a", "CLIPPING": "%%*C", "SAWTOOTH": "%%*S",
            "THINKING": "%%*T", "PRAISE": "%%*P", "LINE": "%%*L", "SIMPLECHANGE": "%%*c", "HYPERLINK": "%%*h",
            "LINEATTACH": "%%*A", "LINELINK": "%%*i", "LINETRANSFER": "%%*t", "RIGHTMOVE": "%%*r",
            "LEFTMOVE": "%%*l", "TRANSFER": "%%*n", "SIMPLEINSERT": "%%*e", "SPLIT": "%spl", "CHANGE": "%%mr"}
    for name, ident in spec.items():
        assert FIELD_IDS["REVISION_" + name] == ident and len(ident) == 4


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES is not set")
def test_hwplib_sample_with_a_revision_field_is_kept(server, tmp_path):  # noqa: F811
    src = Path(SAMPLES) / "hwplib" / "basic_etc.hwp"
    if not src.exists():
        pytest.skip("basic_etc.hwp is not in the samples")
    path = tmp_path / "etc.hwp"
    path.write_bytes(src.read_bytes())
    doc = open_doc(server, path)
    fields = controls(doc["model"], "fieldBegin")
    assert [f["command"] for f in fields] == ["$RevisionSimpleChange;"]
    assert fields[0]["fieldType"] == "%unk"
    save(server, doc, doc["model"])
    again = load(path.read_bytes()).export()
    assert [f["command"] for f in controls(again, "fieldBegin")] == ["$RevisionSimpleChange;"]
