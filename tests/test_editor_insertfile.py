"""문서 끼워 넣기 (server side): the other file's body in the editor's insert shape, applied like the editor does,
saved, validated and read again, in both formats. The browser side is in test_editor_insertfile_e2e.py."""

from __future__ import annotations

import copy
import glob
import os
from pathlib import Path

import pytest

from opendocs_hwp import HwpxDocument
from opendocs_hwp.app import savecheck
from opendocs_hwp.app.server import ApiError, Session, load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_hwp5_writer import png

SAMPLES = os.environ.get("OPENDOCS_HWP_SAMPLES")
DEF_KEYS = ("charShapes", "paraShapes", "tabDefs", "borderFills", "numberings", "bullets", "styles")
FORMATS = ["hwpx", "hwp"]


# -- helpers: what the editor does with the answer ---------------------------------------------------------------------


def defs_of(model: dict) -> dict:
    return {k: model[k] for k in DEF_KEYS}


def make_target(tmp_path: Path, fmt: str, name: str = "target") -> Path:
    doc = HwpxDocument()
    doc.add_paragraph("대상 문서 첫 줄")
    doc.add_paragraph("대상 문서 둘째 줄")
    path = tmp_path / f"{name}.{fmt}"
    path.write_bytes(doc.to_hwp_bytes() if fmt == "hwp" else doc.to_bytes())
    return path


def splice(model: dict, payload: dict, para: int | None = None) -> dict:
    """The model the editor holds after inserting ``payload`` (after paragraph ``para`` of the first section, default
    at the end; or as new sections when the page setup is kept)."""
    m = copy.deepcopy(model)
    m.update(copy.deepcopy(payload["defs"]))
    first = m["sections"][0]
    if not payload["keepPage"]:
        paras = [p for s in payload["sections"] for p in copy.deepcopy(s["paragraphs"])]
        at = len(first["paragraphs"]) if para is None else para + 1
        first["paragraphs"][at:at] = paras
        return m
    secd = next(it for it in first["paragraphs"][0]["items"] if it.get("kind") == "secd")
    for n, s in enumerate(copy.deepcopy(payload["sections"])):
        items = [{"tmp": f"sx{n}", "cs": 0, "kind": "secd", "from": secd["c"]}]
        if s.get("cols"):
            items.append({"tmp": f"cx{n}", "cs": 0, "kind": "cold", "cols": s["cols"]})
        paras = s["paragraphs"] or [{"tmp": f"px{n}", "ps": 0, "st": 0, "pageBreak": False, "columnBreak": False,
                                     "ecs": 0, "items": []}]
        paras[0]["items"] = items + paras[0]["items"]
        sec = {"tmp": f"secx{n}", "paragraphs": paras}
        for k in ("page", "pageStart", "pageBorder", "noteShapes", "masterPages"):
            if k in s:
                sec[k] = s[k]
        m["sections"].append(sec)
    return m


def insert(sess: Session, doc, source: Path, *, char=True, para=True, style=True, page=False, at=None, names=()) -> tuple[dict, dict]:
    """(payload, the model before inserting)."""
    model = sess.payload(doc)["model"]
    req = {"path": str(source), "options": {"char": char, "para": para, "style": style, "page": page},
           "at": at or {"cs": 0, "ps": 0, "st": 0}, "defs": defs_of(model), "bookmarks": list(names)}
    return sess.insert_document(doc, req), model


def body_texts(model: dict) -> list[str]:
    return ["".join(it["t"] for it in p["items"] if "t" in it) for s in model["sections"] for p in s["paragraphs"]]


def check_file(path: Path, original: str | None = None) -> dict:
    """The saved file has no errors; ``original`` names the document it was made from, whose own errors (a sample
    with dangling next styles, which 한글 accepts) may stay."""
    data = path.read_bytes()
    if original is None:
        issues = validate_hwpx(data) if path.suffix == ".hwpx" else validate_hwp(data)
        assert [str(i) for i in issues if i.severity == "error"] == []
    else:
        assert savecheck.refusals(data, Path(original).read_bytes()) == []
    return load(data).export()


def kinds_of(model: dict) -> list[str]:
    out: list[str] = []

    def visit(paras):
        for p in paras:
            for it in p["items"]:
                if "t" not in it:
                    out.append(it["kind"])
                    for lst in it.get("lists") or ():
                        visit(lst["paragraphs"])

    for s in model["sections"]:
        visit(s["paragraphs"])
    return out


# -- a source document made here ---------------------------------------------------------------------------------------


def make_source(tmp_path: Path, fmt: str, name: str = "source") -> Path:
    """Styled text, a table, a picture, a footnote, a bookmark, a hyperlink and a numbered paragraph."""
    doc = HwpxDocument()
    doc.add_paragraph("끼워 넣을 제목", bold=True, size=18, color="#FF0000", align="center")
    p = doc.add_paragraph("본문 ")
    p.add_run("기울임", italic=True)
    p.add_footnote("각주 내용")
    doc.add_paragraph("들여쓴 문단", indent=2000, margin_left=3000, line_spacing=200)
    doc.add_numbered("번호 문단")
    doc.add_table(2, 2, data=[["가", "나"], ["다", "라"]])
    doc.add_picture(png(40, 20))
    path = tmp_path / f"{name}.{fmt}"
    path.write_bytes(doc.to_hwp_bytes() if fmt == "hwp" else doc.to_bytes())
    # a bookmark and a hyperlink go in through the editor model (the library has no call for them)
    sess = Session()
    d = sess.open(str(path))
    model = sess.payload(d)["model"]
    paras = model["sections"][0]["paragraphs"]
    paras[1]["items"] += [
        {"tmp": "bk", "cs": 0, "kind": "bookmark", "name": "표식"},
        {"tmp": "lb", "cs": 0, "kind": "fieldBegin", "fieldType": "HYPERLINK", "target": "https://example.com/a", "name": ""},
        {"t": "링크", "cs": 0},
        {"tmp": "le", "cs": 0, "kind": "fieldEnd", "begin": "lb"},
    ]
    sess.save(d, model, str(path))
    return path


@pytest.fixture(scope="module")
def sources(tmp_path_factory):
    base = tmp_path_factory.mktemp("insert-src")
    return {fmt: make_source(base, fmt) for fmt in FORMATS}


# -- tests -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("src_fmt", FORMATS)
@pytest.mark.parametrize("dst_fmt", FORMATS)
def test_insert_a_made_document_in_both_formats(tmp_path, sources, src_fmt, dst_fmt):
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, dst_fmt)))
    payload, model = insert(sess, doc, sources[src_fmt])
    assert payload["format"] == src_fmt and not payload["keepPage"]
    kinds = [k for s in payload["sections"] for p in s["paragraphs"] for k in [it.get("kind") for it in p["items"] if "t" not in it]]
    for want in ("table", "picture", "footnote", "bookmark", "fieldBegin", "fieldEnd"):
        assert want in kinds, want
    assert payload["added"].get("charShapes", 0) >= 2  # the bold red title, the italic run
    assert payload["added"].get("paraShapes", 0) >= 1
    assert payload["dropped"] == []
    out = tmp_path / f"out.{dst_fmt}"
    sess.save(doc, splice(model, payload), str(out))
    reread = check_file(out)
    texts = body_texts(reread)
    assert texts[:2] == ["대상 문서 첫 줄", "대상 문서 둘째 줄"]
    for want in ("끼워 넣을 제목", "본문 기울임", "들여쓴 문단", "번호 문단"):
        assert any(want in t for t in texts), want
    assert "표식" in [it.get("name") for s in reread["sections"] for p in s["paragraphs"] for it in p["items"] if "t" not in it]
    # the picture is a picture of this document with the same image bytes
    pic = next(it for s in reread["sections"] for p in s["paragraphs"] for it in p["items"] if it.get("kind") == "picture")
    data, _ = load(out.read_bytes()).binary(pic["src"])
    assert data == png(40, 20)
    # the new shapes are in the file: bold + 18 pt + red, and the indented paragraph
    assert any(c["bold"] and c["size"] == 1800 and c["color"] == "#FF0000" for c in reread["charShapes"])
    assert any(c["italic"] for c in reread["charShapes"])
    assert any(s["left"] == 1500 or s["indent"] for s in reread["paraShapes"])
    # an unchanged second save stays as it is
    again = sess.save(doc, sess.payload(doc)["model"], str(tmp_path / f"again.{dst_fmt}"))
    assert again["created"] == {}


@pytest.mark.parametrize("dst_fmt", FORMATS)
def test_options_off_take_the_shapes_at_the_caret(tmp_path, sources, dst_fmt):
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, dst_fmt)))
    payload, model = insert(sess, doc, sources["hwpx"], char=False, para=False, style=False, at={"cs": 0, "ps": 0, "st": 0})
    # (what stays is the shapes of text inside the table, the footnote ... : those belong to their controls)
    on, _ = insert(sess, sess.open(str(make_target(tmp_path, dst_fmt, "t1"))), sources["hwpx"])
    assert payload["added"].get("charShapes", 0) < on["added"]["charShapes"]
    assert payload["added"].get("paraShapes", 0) < on["added"]["paraShapes"]
    # top-level text and paragraphs take the caret's shapes; the table cell text keeps its own
    for p in (p for s in payload["sections"] for p in s["paragraphs"]):
        assert p["ps"] == 0 and p["st"] == 0 and p["ecs"] == 0
        assert all(it["cs"] == 0 for it in p["items"] if "t" in it)
    out = tmp_path / f"out.{dst_fmt}"
    sess.save(doc, splice(model, payload), str(out))
    assert any("끼워 넣을 제목" in t for t in body_texts(check_file(out)))
    # with the options on the same file brings its own shapes
    assert any(p["ps"] != 0 for s in on["sections"] for p in s["paragraphs"])


def test_equal_shapes_are_reused(tmp_path, sources):
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, "hwpx")))
    payload, model = insert(sess, doc, sources["hwpx"])
    out = tmp_path / "once.hwpx"
    sess.save(doc, splice(model, payload), str(out))
    n_chars = len(check_file(out)["charShapes"])
    # the same file again into the saved document brings no new shape
    sess2 = Session()
    doc2 = sess2.open(str(out))
    payload2, _ = insert(sess2, doc2, sources["hwpx"])
    assert payload2["added"].get("charShapes", 0) == 0 and payload2["added"].get("paraShapes", 0) == 0
    assert len(payload2["defs"]["charShapes"]) == n_chars


@pytest.mark.parametrize("dst_fmt", FORMATS)
def test_bookmark_names_that_clash_get_a_suffix(tmp_path, sources, dst_fmt):
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, dst_fmt)))
    payload, model = insert(sess, doc, sources["hwpx"], names=["표식", "표식_2"])
    names = [it["name"] for s in payload["sections"] for p in s["paragraphs"] for it in p["items"] if it.get("kind") == "bookmark"]
    assert names == ["표식_3"]
    out = tmp_path / f"o.{dst_fmt}"
    sess.save(doc, splice(model, payload), str(out))
    assert "표식_3" in [it.get("name") for s in check_file(out)["sections"] for p in s["paragraphs"] for it in p["items"] if "t" not in it]


@pytest.mark.parametrize("dst_fmt", FORMATS)
def test_keeping_the_page_setup_makes_a_section(tmp_path, dst_fmt):
    src = HwpxDocument()
    src.add_paragraph("가로 용지 문서")
    from opendocs_hwp import PageSetup
    src.add_section(PageSetup(landscape=True))
    src.add_paragraph("가로 구역 본문")
    source = tmp_path / "land.hwpx"
    src.save(source)
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, dst_fmt)))
    payload, model = insert(sess, doc, source, page=True)
    assert payload["keepPage"] and len(payload["sections"]) == 2
    assert [s["page"]["landscape"] for s in payload["sections"]] == [False, True]
    out = tmp_path / f"o.{dst_fmt}"
    sess.save(doc, splice(model, payload), str(out))
    reread = check_file(out)
    assert len(reread["sections"]) == 3
    assert [s["page"]["landscape"] for s in reread["sections"]] == [False, False, True]
    assert any("가로 구역 본문" in t for t in body_texts(reread))
    # flowing in instead: one section, the second one's text follows
    payload2, model2 = insert(sess, sess.open(str(make_target(tmp_path, dst_fmt, "t2"))), source)
    assert not payload2["keepPage"] and len(payload2["sections"]) == 2
    assert payload2["sections"][1]["paragraphs"][0]["pageBreak"]


def test_headers_footers_are_dropped_unless_the_section_is_kept(tmp_path):
    src = HwpxDocument()
    src.add_header("머리말 글")
    src.add_footer("꼬리말 글")
    src.add_paragraph("본문")
    source = tmp_path / "hf.hwpx"
    src.save(source)
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, "hwpx")))
    flow, _ = insert(sess, doc, source)
    assert {d["what"] for d in flow["dropped"]} >= {"머리말", "꼬리말"}
    assert "header" not in [it["kind"] for s in flow["sections"] for p in s["paragraphs"] for it in p["items"] if "t" not in it]
    keep, model = insert(sess, doc, source, page=True)
    assert {"header", "footer"} <= {it["kind"] for s in keep["sections"] for p in s["paragraphs"] for it in p["items"] if "t" not in it}
    out = tmp_path / "o.hwpx"
    sess.save(doc, splice(model, keep), str(out))
    assert {"header", "footer"} <= set(kinds_of(check_file(out)))


def test_bad_requests_are_400s(tmp_path, sources):
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, "hwpx")))
    model = sess.payload(doc)["model"]
    good = {"path": str(sources["hwpx"]), "options": {}, "at": {"cs": 0, "ps": 0, "st": 0}, "defs": defs_of(model)}
    junk = tmp_path / "junk.hwp"
    junk.write_bytes(b"not a document" * 20)
    for bad in ({**good, "path": None}, {**good, "path": str(tmp_path / "none.hwp")}, {**good, "path": str(junk)},
                {**good, "at": {"cs": -1}}, {**good, "defs": {}}, {**good, "defs": {**good["defs"], "charShapes": "x"}},
                {**good, "bookmarks": [1]}, {**good, "options": "all"}):
        with pytest.raises(ApiError):
            sess.insert_document(doc, bad)
    assert sess.insert_document(doc, good)["sections"]  # still fine afterwards


@pytest.mark.parametrize("dst_fmt", FORMATS)
def test_an_hwp3_document_can_be_inserted(tmp_path, dst_fmt):
    import hwp3_build as B

    src = tmp_path / "old.hwp"
    src.write_bytes(B.build([B.Para(["옛 문서 첫 줄"]), B.Para([("진하게", B.char_shape(size=300, bold=True))]),
                             B.Para([B.table([(0, 0, 3000, 500, [B.Para(["칸"])]), (3000, 0, 3000, 500, [B.Para(["칸2"])])])]),
                             B.Para(["옛 문서 끝"])]))
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, dst_fmt)))
    payload, model = insert(sess, doc, src)
    assert payload["format"] == "hwpx" and payload["dropped"] == []  # (a 3.0 file is read through its HWPX conversion)
    out = tmp_path / f"o.{dst_fmt}"
    sess.save(doc, splice(model, payload), str(out))
    texts = body_texts(check_file(out))
    assert "옛 문서 첫 줄" in texts and "옛 문서 끝" in texts


def test_a_copy_restricted_distribution_document_is_refused(tmp_path):
    from opendocs_hwp.hwp5.document import HwpFile

    d = HwpxDocument()
    d.add_paragraph("배포용")
    dist = tmp_path / "dist.hwp"
    HwpFile.open(d.to_hwp_bytes()).save_distribution(dist, no_copy=True)
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, "hwpx")))
    model = sess.payload(doc)["model"]
    with pytest.raises(ApiError, match="배포용"):
        sess.insert_document(doc, {"path": str(dist), "options": {}, "at": {"cs": 0, "ps": 0, "st": 0}, "defs": defs_of(model)})


def test_a_refused_save_after_inserting_leaves_the_document_as_it_was(tmp_path, sources):
    sess = Session()
    doc = sess.open(str(make_target(tmp_path, "hwpx")))
    payload, model = insert(sess, doc, sources["hwpx"])
    m = splice(model, payload)
    m["sections"][0]["paragraphs"][-1]["items"].append({"tmp": "zz", "cs": 0, "kind": "nonsense"})
    with pytest.raises(ApiError):
        sess.save(doc, m, str(tmp_path / "bad.hwpx"))
    assert doc.restore_failures == 0
    # the same insertion can still be saved (the uploads and keys survived the rollback)
    sess.save(doc, splice(model, payload), str(tmp_path / "good.hwpx"))
    assert any("끼워 넣을 제목" in t for t in body_texts(check_file(tmp_path / "good.hwpx")))


# -- the samples 한글 saved ----------------------------------------------------------------------------------------------


def sample_files() -> list[str]:
    if not SAMPLES:
        return []
    return sorted(f for f in glob.glob(os.path.join(SAMPLES, "*", "*")) if not f.endswith("distribution.hwp"))


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
@pytest.mark.parametrize("dst_fmt", FORMATS)
@pytest.mark.parametrize("page", [False, True], ids=["flow", "section"])
def test_every_sample_into_an_editor_made_document(tmp_path, dst_fmt, page):
    failures = []
    for f in sample_files():
        sess = Session()
        doc = sess.open(str(make_target(tmp_path, dst_fmt, "t")))
        try:
            payload, model = insert(sess, doc, Path(f), page=page)
            out = tmp_path / f"out.{dst_fmt}"
            sess.save(doc, splice(model, payload), str(out))
            reread = check_file(out)
            sent = body_texts(splice(model, payload))
            assert body_texts(reread) == sent, "text changed"
            assert len(reread["sections"]) == (len(payload["sections"]) + 1 if page else 1)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{os.path.basename(f)}: {type(exc).__name__}: {str(exc)[:200]}")
    assert failures == []


@pytest.mark.skipif(not SAMPLES, reason="OPENDOCS_HWP_SAMPLES not set")
def test_every_sample_into_another_sample(tmp_path):
    files = sample_files()
    hwp = [f for f in files if f.endswith(".hwp")]
    hwpx = [f for f in files if f.endswith(".hwpx")]
    failures = []
    for i, f in enumerate(files):
        for target in (hwp[(i * 3 + 1) % len(hwp)], hwpx[(i * 5 + 2) % len(hwpx)]):
            sess = Session()
            try:
                doc = sess.open(target)
                payload, model = insert(sess, doc, Path(f), page=(i % 3 == 0))
                out = tmp_path / ("out" + Path(target).suffix)
                sess.save(doc, splice(model, payload), str(out))
                reread = check_file(out, target)
                assert body_texts(reread) == body_texts(splice(model, payload)), "text changed"
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{os.path.basename(f)} -> {os.path.basename(target)}: {type(exc).__name__}: {str(exc)[:200]}")
    assert failures == []


# -- shapes 한글 makes: gradients, unsigned negative offsets; finding the control that cannot be inserted ------------------


@pytest.mark.parametrize("dst_fmt", FORMATS)
def test_a_gradient_shape_stays_with_one_colour_and_an_unsigned_negative_offset_is_negative(tmp_path, dst_fmt):
    import re
    import zipfile

    from test_editor_objects import new_shape, shapes_of

    path = make_target(tmp_path, "hwpx", "gradient")
    sess = Session()
    d = sess.open(str(path))
    model = sess.payload(d)["model"]
    model["sections"][0]["paragraphs"][0]["items"] += [new_shape("rect")]
    sess.save(d, model, str(path))
    with zipfile.ZipFile(path) as z:
        parts = [(i.filename, i.compress_type, z.read(i)) for i in z.infolist()]
    grad = ('<hc:gradation type="LINEAR" angle="90" centerX="0" centerY="0" step="255" colorNum="2" stepCenter="50" alpha="0">'
            '<hc:color value="#FF0000"/><hc:color value="#0000FF"/></hc:gradation>')
    with zipfile.ZipFile(path, "w") as z:
        for name, kind, data in parts:
            if name.endswith("section0.xml"):
                text, n = re.subn(r"<hc:winBrush[^>]*/>", grad, data.decode())
                text, k = re.subn(r'vertOffset="500"', 'vertOffset="4294963558"', text)
                assert (n, k) == (1, 1)
                data = text.encode()
            z.writestr(name, data, kind)
    source = shapes_of(load(path.read_bytes()).export())[0]
    assert source["pos"]["vertOffset"] == -3738 and source["shape"]["fill"]["gradient"]["colors"] == ["#FF0000", "#0000FF"]

    target = make_target(tmp_path, dst_fmt)
    doc = sess.open(str(target))
    payload, before = insert(sess, doc, path)
    assert [(x["what"], x["count"]) for x in payload["dropped"]] == [("그러데이션 채우기", 1)]
    sess.save(doc, splice(before, payload), None)
    shape = shapes_of(check_file(target))[0]
    assert shape["shape"]["fill"]["color"] == "#7F007F" and shape["pos"]["vertOffset"] == -3738


def test_the_controls_that_cannot_be_inserted_are_found_in_groups():
    from opendocs_hwp.app import insertcheck
    from opendocs_hwp.app.common import EditError

    trials = []

    class Scratch:
        def export(self):
            return {"sections": [{"paragraphs": [{"items": []}]}]}

        def apply(self, model):
            controls = [it for p in model["sections"][0]["paragraphs"] for it in p["items"] if "t" not in it]
            trials.append(len(controls))
            if any(it.get("bad") for it in controls):
                raise EditError("no")

    controls = [{"tmp": f"c{k}", "kind": "equation", "cs": 0, **({"bad": True} if k in (3, 150) else {})} for k in range(200)]
    defs = {k: [] for k in DEF_KEYS}
    payload = {"defs": defs, "keepPage": False, "dropped": [],
               "sections": [{"paragraphs": [{"items": [{"t": "글", "cs": 0}, it]} for it in controls]}]}
    insertcheck.check_payload(payload, Scratch, lambda scratch: [])
    left = [it["tmp"] for p in payload["sections"][0]["paragraphs"] for it in p["items"] if "t" not in it]
    assert left == [f"c{k}" for k in range(200) if k not in (3, 150)]
    assert [(x["what"], x["count"]) for x in payload["dropped"]] == [("수식", 2)]
    assert len(trials) < 40
