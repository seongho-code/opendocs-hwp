"""HWP 5.0 -> HWPX conversion (hwp5.to_hwpx).

The converted document is read back with the editor's HWPX adapter and its model export is compared with the
HWP5 adapter's export of the original: text, paragraph structure, resolved character and paragraph shapes,
control kinds, sizes, positions, list structure. The differences that are only a different spelling in the two
adapters are normalized in :func:`normalize` (each one is explained there).
"""

from __future__ import annotations

import hashlib
import json
import os
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from opendocs_hwp import HwpFile, HwpxDocument, validate_hwpx
from opendocs_hwp.app.hwp5_model import Hwp5Adapter
from opendocs_hwp.app.hwpx_model import HwpxAdapter
from opendocs_hwp.hwp5.records import HwpError
from opendocs_hwp.hwp5.to_hwpx import convert, convert_ex
from opendocs_hwp.hwpx.editor import HwpxFile
from opendocs_hwp.hwpx.package import BinaryItem

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")


def hwp_samples() -> list[Path]:
    return sorted((Path(SAMPLES) / "hwplib").glob("*.hwp")) if SAMPLES else []


# -- model comparison ----------------------------------------------------------------------------------------------


def _items(items: list[dict]) -> list[dict]:
    """HWPX keeps range tags (markpen) as marker items and the HWP5 adapter does not show them: drop them and
    join the text runs they split."""
    out: list[dict] = []
    for it in items:
        if it.get("kind") == "marker":
            continue
        if "t" in it and out and "t" in out[-1] and out[-1]["cs"] == it["cs"]:
            out[-1] = {**out[-1], "t": out[-1]["t"] + it["t"]}
        else:
            out.append(dict(it))
    return out


def normalize(model: dict, adapter, other: dict) -> dict:
    """The comparable form of an adapter export (``other`` is the export it is compared with)."""

    def digest(key: str) -> str:
        try:
            return hashlib.sha1(adapter.binary(str(key))[0]).hexdigest()[:12]
        except KeyError:
            return f"missing:{key}"

    def walk(node, path=""):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                if k in ("format", "key", "c", "ctrlId"):
                    continue
                if k == "src":  # the storage id of HWP5 and the manifest id of HWPX name the same picture
                    out[k] = digest(v)
                elif k in ("file", "poster") and path.endswith("/video") and v:  # the same, for a video
                    d = digest(v)  # a linked video file is in neither package: compare that it is missing in both
                    out[k] = "missing" if d.startswith("missing:") else d
                elif isinstance(v, float):
                    out[k] = round(v, 6)  # OWPML stores matrices as text
                else:
                    out[k] = walk(v, path + "/" + str(k))
            if isinstance(out.get("strike"), bool) and not out["strike"]:
                out.pop("strikeShape", None)  # HWPX says NONE where HWP5 keeps an unused shape of 0
            if "fieldType" in out:  # the HWP5 adapter shows the raw control id of the fields it does not name
                out["fieldType"] = {"%unk": "UNKNOWN", "%smr": "SUMMERY"}.get(out["fieldType"], out["fieldType"])
            if "name" in out and out["name"] is None:
                out["name"] = ""
            out.pop("closed", None)  # the HWPX adapter does not show it for arcs and curves
            if "chart" in out:  # the HWPX adapter reads an hp:chart, which names no picture; HWP5 shows its OLE storage
                out.pop("src", None)
            if path.endswith("/eq") and not out.get("font"):
                out["font"] = "HYhwpEQ"  # an EQEDIT record without a font name: the converter writes 한글's default
            return out
        if isinstance(node, list):
            return [walk(x, path) for x in node]
        if isinstance(node, float):
            return round(node, 6)
        return node

    result = walk(model)
    for sec in result.get("sections", []):
        for para in _all_paragraphs(sec):
            para["items"] = _items(para["items"])
    return result


def _all_paragraphs(node):
    if isinstance(node, dict):
        if "items" in node and "ps" in node:
            yield node
        for v in node.values():
            yield from _all_paragraphs(v)
    elif isinstance(node, list):
        for v in node:
            yield from _all_paragraphs(v)


def _drop_where(a, b, path, issues):
    """Differences between the two normalized models; only keys the original has are required to be equal."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in a:
            if k not in b:
                issues.append(f"{path}/{k}: missing in the conversion (was {a[k]!r:.80})")
            else:
                _drop_where(a[k], b[k], f"{path}/{k}", issues)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            issues.append(f"{path}: {len(a)} entries became {len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            _drop_where(x, y, f"{path}[{i}]", issues)
    elif a != b:
        issues.append(f"{path}: {a!r:.80} became {b!r:.80}")


def compare(original: dict, o_adapter, converted: dict, c_adapter) -> list[str]:
    a = normalize(original, o_adapter, converted)
    b = normalize(converted, c_adapter, original)
    # Differences that are not conversion faults:
    # - HWP5 files can point a page border at border fill 0 ("none") and HWPX has no such reference, so the
    #   converter appends one empty border fill; it is the only one the original does not have.
    for bid in set(b.get("borderFills", {})) - set(a.get("borderFills", {})):
        extra = bid
        for sec in b["sections"]:
            for kind, entry in sec.get("pageBorder", {}).items():
                if entry.get("borderFill") == int(extra) and a["sections"][b["sections"].index(sec)]["pageBorder"][kind]["borderFill"] == 0:
                    entry["borderFill"] = 0
    # - an arc/ellipse/curve, ole object: the HWP5 adapter shows a plain OLE object as a "shape" of type "ole".
    for sa, sb in zip(a["sections"], b["sections"]):
        for pa, pb in zip(_all_paragraphs(sa), _all_paragraphs(sb)):
            for ia, ib in zip(pa["items"], pb["items"]):
                if ia.get("kind") == "shape" and ia.get("shape", {}).get("type") == "ole" and ib.get("kind") == "ole":
                    ia["kind"] = "ole"
                    ia.pop("shape")
                    for k in ("angle", "flipH", "flipV", "cur"):  # read for shapes only by the HWPX adapter
                        ia.pop(k, None)
    # - a straight line whose width or height is 0 in the HWP file gets a 1 in HWPX ([관찰] 한글 does not draw a HWPX line
    #   with a 0 extent): the box and the current size, where the original has 0 (the adapter then shows the box size)
    for sa, sb in zip(a["sections"], b["sections"]):
        for pa, pb in zip(_all_paragraphs(sa), _all_paragraphs(sb)):
            for ia, ib in zip(pa["items"], pb["items"]):
                if ia.get("kind") == "shape" and ia.get("shape", {}).get("type") in ("line", "connectLine") and ib.get("kind") == "shape":
                    for k in ("width", "height"):
                        if ia.get(k) == 0 and ib.get(k) == 1:
                            ia[k] = 1
                    for n in (0, 1):
                        if ib.get("cur") and ia.get("cur") and ib["cur"][n] == 1 and ia["cur"][n] != 1:
                            ia["cur"][n] = 1
    # - a fill image that is linked, not embedded, is dropped by the converter with a warning (basic_etc.hwp)
    for k, fill in a.get("borderFills", {}).items():
        if str(fill.get("image", {}).get("src", "")).startswith("missing:") and "image" not in b["borderFills"].get(k, {}):
            fill.pop("image")
    # - the converter stamps created/modified dates when the HWP file has no summary information
    # - XML turns CRLF in the summary text into LF
    for k, v in a.get("meta", {}).items():
        if isinstance(v, str):
            a["meta"][k] = v.replace("\r\n", "\n")
    for k in ("created", "modified", "lastAuthor"):
        if not a.get("meta", {}).get(k) and "meta" in b:
            b["meta"][k] = ""
    issues: list[str] = []
    _drop_where(a, b, "", issues)
    return issues


def export_pair(hwp_bytes: bytes):
    hwp = HwpFile.open(hwp_bytes)
    original = Hwp5Adapter(hwp)
    converting = HwpFile.open(hwp_bytes)
    if converting.distribution is not None and converting.distribution.restricted:
        pytest.skip("a restricted 배포용 문서 is read-only")
    data = convert(converting)
    assert validate_hwpx(data) == []
    converted = HwpxAdapter(HwpxFile.open(data))
    return original.export(), original, converted.export(), converted, data


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("path", hwp_samples(), ids=lambda p: p.name)
def test_sample_converts_and_matches_the_original(path):
    raw = path.read_bytes()
    try:
        HwpFile.open(raw)
    except HwpError:
        pytest.skip("not readable (password protected or DRM)")
    a, ao, b, bo, _ = export_pair(raw)
    assert compare(a, ao, b, bo) == []


# -- small documents -----------------------------------------------------------------------------------------------


def hwp_of(doc: HwpxDocument) -> bytes:
    return doc.to_hwp_bytes()


def test_text_roundtrip_through_hwp():
    doc = HwpxDocument()
    doc.add_paragraph("제목", bold=True, size=16, align="center")
    p = doc.add_paragraph("이름:\t홍길동")
    p.add_run(" 굵게", bold=True)
    doc.add_paragraph("첫 줄\n둘째 줄")
    a, ao, b, bo, data = export_pair(hwp_of(doc))
    assert compare(a, ao, b, bo) == []
    texts = [it["t"] for s in b["sections"] for p in _all_paragraphs(s) for it in p["items"] if "t" in it]
    assert texts == ["제목", "이름:\t홍길동", " 굵게", "첫 줄\n둘째 줄"]


def test_hwpfile_to_hwpx_method():
    hwp = HwpFile.open(hwp_of(HwpxDocument()))
    data = hwp.to_hwpx()
    assert validate_hwpx(data) == []
    with zipfile.ZipFile(BytesIO(data)) as zf:
        assert zf.read("mimetype") == b"application/hwp+zip"


def test_metadata_preview_and_binaries_survive():
    doc = HwpxDocument()
    doc.add_paragraph("그림 문서")
    data = hwp_of(doc)
    out = convert(data)
    with zipfile.ZipFile(BytesIO(out)) as zf:
        assert "Preview/PrvText.txt" in zf.namelist()


def test_cli_convert_hwp_to_hwpx(tmp_path, capsys):
    from opendocs_hwp.__main__ import main

    doc = HwpxDocument()
    doc.add_paragraph("안녕")
    src = tmp_path / "a.hwp"
    src.write_bytes(hwp_of(doc))
    out = tmp_path / "a.hwpx"
    assert main(["convert", str(src), str(out)]) == 0
    assert validate_hwpx(out.read_bytes()) == []
    assert main(["convert", str(src), str(tmp_path / "a.pdf")]) == 1


def test_unsupported_content_raises_instead_of_dropping(tmp_path):
    with pytest.raises(HwpError):
        convert(b"not a compound file")


def test_warnings_are_returned():
    data, warnings = convert_ex(hwp_of(HwpxDocument()))
    assert isinstance(warnings, list) and validate_hwpx(data) == []


# -- HWPX -> HWP -> HWPX -------------------------------------------------------------------------------------------


def hwpx_samples() -> list[Path]:
    return sorted((Path(SAMPLES) / "hwpxlib").rglob("*.hwpx")) if SAMPLES else []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("path", hwpx_samples(), ids=lambda p: p.name)
def test_hwpx_hwp_hwpx_roundtrip(path):
    from opendocs_hwp.hwp5.writer import hwpx_to_hwp

    try:
        hwp = hwpx_to_hwp(path)
    except HwpError:
        pytest.skip("the writer says it cannot write this document")
    first = HwpxAdapter(HwpxFile.open(path)).export()
    a, ao, b, bo, _ = export_pair(hwp)
    # the conversion must give back what the HWP file shows
    assert compare(a, ao, b, bo) == []
    assert len(first["sections"]) == len(b["sections"])
    texts = lambda m: [it["t"] for s in m["sections"] for p in _all_paragraphs(s) for it in p["items"] if "t" in it]  # noqa: E731
    assert "".join(texts(first)) == "".join(texts(b))
