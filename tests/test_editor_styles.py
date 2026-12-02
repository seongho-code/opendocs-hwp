"""Styles, paragraph/character borders and shading, and page borders made in the editor (server side, both
formats): app/styles.py and the shape fields in app/common.py. The browser side is in
test_editor_styles_e2e.py."""

from __future__ import annotations

import copy
import io
import struct
import threading
import zipfile

import pytest

from opendocs_hwp.app.server import EditorServer, load
from opendocs_hwp.hwp5 import records as R
from opendocs_hwp.hwp5.document import HwpFile
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request
from test_editor_tables import make_file, open_doc


@pytest.fixture()
def server():
    srv = EditorServer(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


FORMATS = pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])


def check(path, hwp: bool) -> dict:
    data = path.read_bytes()
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []
    return load(data).export()


def save(server, doc, model, expect=200):
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == expect, saved
    return saved


def current(server, doc) -> dict:
    status, value, _ = request(server, "GET", f"/api/doc/{doc['id']}")
    assert status == 200
    return value["model"]


def style_records(path) -> list[bytes]:
    return [r.data for r in HwpFile.open(path.read_bytes()).docinfo if r.tag == R.TAG_STYLE]


def style_elements(path) -> list[str]:
    import re

    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as zf:
        header = zf.read("Contents/header.xml").decode()
    return re.findall(r"<hh:style [^>]*/>", header)


def style_count_mapping(path) -> int:
    rec = next(r for r in HwpFile.open(path.read_bytes()).docinfo if r.tag == R.TAG_ID_MAPPINGS)
    return struct.unpack_from("<i", rec.data, 4 * 14)[0]


def new_style(model, name, kind="PARA", **fields) -> dict:
    s = {"id": len(model["styles"]), "name": name, "engName": name.upper(), "type": kind, "next": 0,
         "paraShape": 0, "charShape": 0}
    s.update(fields)
    model["styles"].append(s)
    return s


def plain(model, k=0):
    return [p for p in model["sections"][k]["paragraphs"]]


def sides(kind="SOLID", width=0.4, color="#FF0000"):
    one = {"type": kind, "width": width, "color": color}
    return {"left": dict(one), "right": dict(one), "top": dict(one), "bottom": dict(one),
            "diagonal": {"type": "NONE", "width": 0.1, "color": "#000000"}}


# -- the style table ------------------------------------------------------------------------------


@FORMATS
def test_unchanged_styles_and_table_are_identical(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == original


@FORMATS
def test_new_styles_are_appended_and_old_ones_keep_their_bytes(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    n = len(model["styles"])
    before = style_records(path) if hwp else style_elements(path)
    a = new_style(model, "강조 문단", paraShape=3, charShape=1, next=0)
    b = new_style(model, "빨간 글자", kind="CHAR", paraShape=0, charShape=2, next=0)
    model["sections"][0]["paragraphs"][1]["st"] = a["id"]
    saved = save(server, doc, model)
    assert "styleMap" not in saved
    after = style_records(path) if hwp else style_elements(path)
    assert len(after) == n + 2 and after[:n] == before
    if hwp:
        assert style_count_mapping(path) == n + 2
    got = check(path, hwp)
    assert [s["name"] for s in got["styles"][n:]] == ["강조 문단", "빨간 글자"]
    assert got["styles"][n]["type"] == "PARA" and got["styles"][n + 1]["type"] == "CHAR"
    assert (got["styles"][n]["paraShape"], got["styles"][n]["charShape"]) == (3, 1)
    assert got["sections"][0]["paragraphs"][1]["st"] == a["id"]
    assert b["id"] == n + 1
    # saved again unchanged: nothing moves
    again = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == again


@FORMATS
def test_edit_a_style_in_place(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    before = style_records(path) if hwp else style_elements(path)
    # a new paragraph shape (a copy of shape 2 with a left margin) for style 3
    ps = dict(model["paraShapes"][2], id=len(model["paraShapes"]), base=2, left=2000)
    model["paraShapes"].append(ps)
    st = model["styles"][3]
    st.update(name="둘째 개요", engName="Second", next=1, paraShape=ps["id"], charShape=1)
    save(server, doc, model)
    after = style_records(path) if hwp else style_elements(path)
    assert [x for i, x in enumerate(after) if i != 3] == [x for i, x in enumerate(before) if i != 3]
    assert after[3] != before[3]
    got = check(path, hwp)
    assert got["styles"][3] == {"id": 3, "name": "둘째 개요", "engName": "Second", "type": "PARA", "next": 1,
                                "paraShape": ps["id"], "charShape": 1}
    assert got["paraShapes"][ps["id"]]["left"] == 2000


@FORMATS
def test_delete_a_style_renumbers_the_ones_above(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    n = len(model["styles"])
    names = [s["name"] for s in model["styles"]]
    paras = model["sections"][0]["paragraphs"]
    paras[0]["st"], paras[1]["st"], paras[2]["st"], paras[3]["st"] = 5, 1, 7, 6
    save(server, doc, model)
    model = current(server, doc)
    # delete style 5 (paragraph 0 moves to style 1) and style 6 (paragraph 3 moves to 0)
    model["styles"][5]["deleted"] = True
    model["styles"][6]["deleted"] = True
    model["sections"][0]["paragraphs"][0]["st"] = 1
    model["sections"][0]["paragraphs"][3]["st"] = 0
    saved = save(server, doc, model)
    assert saved["styleMap"] == {str(i): i - (i > 5) - (i > 6) for i in range(n) if i not in (5, 6)}
    got = check(path, hwp)
    assert [s["name"] for s in got["styles"]] == [x for i, x in enumerate(names) if i not in (5, 6)]
    assert [p["st"] for p in got["sections"][0]["paragraphs"]] == [1, 1, 5, 0]
    assert [s["id"] for s in got["styles"]] == list(range(n - 2))
    # next-style references follow the renumbering
    assert all(0 <= s["next"] < n - 2 for s in got["styles"])
    assert got["styles"][4]["next"] == 4 and got["styles"][5]["next"] == 5
    if hwp:
        assert style_count_mapping(path) == n - 2
    # the session's model is the renumbered one; a second unchanged save changes nothing
    again = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == again


@FORMATS
def test_delete_a_style_in_a_table_cell_paragraph_is_renumbered(server, tmp_path, hwp):
    from test_editor_tables import new_table

    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    table = new_table(1, 1, 1)
    table["lists"][0]["paragraphs"][0]["st"] = 8
    model["sections"][0]["paragraphs"][0]["items"].append(table)
    saved = save(server, doc, model)
    model = current(server, doc)
    model["styles"][4]["deleted"] = True
    got_before = check(path, hwp)
    assert saved
    save(server, doc, model)
    got = check(path, hwp)
    cell_p = next(it for it in got["sections"][0]["paragraphs"][0]["items"] if it.get("kind") == "table")["lists"][0]["paragraphs"][0]
    assert cell_p["st"] == 7 and got_before


@FORMATS
@pytest.mark.parametrize("mutate", [
    lambda m: m["styles"][3].update(name=""),
    lambda m: m["styles"][3].update(name="  "),
    lambda m: m["styles"][3].update(name="x" * 80),
    lambda m: m["styles"][3].update(name="본문"),                          # duplicate
    lambda m: m["styles"][3].update(name="a\x00b"),
    lambda m: m["styles"][3].update(engName=5),
    lambda m: m["styles"][3].update(next=99),
    lambda m: m["styles"][3].update(next=-1),
    lambda m: m["styles"][3].update(paraShape=999),
    lambda m: m["styles"][3].update(charShape=999),
    lambda m: m["styles"][3].update(type="CHAR"),
    lambda m: m["styles"][0].update(deleted=True),                         # style 0 stays
    lambda m: m["styles"][3].update(deleted=True),                         # still used below
    lambda m: (m["styles"][3].update(next=4), m["styles"][4].update(deleted=True)),  # style 3 has it as next
    lambda m: m["styles"].append({"id": 5, "name": "x", "engName": "", "type": "PARA", "next": 0, "paraShape": 0, "charShape": 0}),
    lambda m: m["styles"].append({"id": len(m["styles"]), "name": "새", "engName": "", "type": "OTHER", "next": 0, "paraShape": 0, "charShape": 0}),
    lambda m: m["styles"].append({"id": len(m["styles"]), "name": "본문", "engName": "", "type": "PARA", "next": 0, "paraShape": 0, "charShape": 0}),
    lambda m: m["styles"].pop(),
    lambda m: m["sections"][0]["paragraphs"][0].update(st=500),
    lambda m: m.update(styles="none"),
])
def test_bad_styles_are_refused(server, tmp_path, hwp, mutate):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["paragraphs"][1]["st"] = 3
    mutate(model)
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original
    save(server, doc, doc["model"])  # the session still saves


@FORMATS
def test_too_many_styles_are_refused(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    for k in range(240):
        new_style(model, f"스타일 {k}")
    save(server, doc, model, expect=400)


# -- paragraph borders and character borders/shade -------------------------------------------------


def border_fill_entry(model, sides_, fill, base=1):
    new_id = max(int(k) for k in model["borderFills"]) + 1
    model["borderFills"][str(new_id)] = {"id": new_id, "base": base, "sides": sides_, "fill": fill}
    return new_id


@FORMATS
def test_paragraph_border_and_background_are_saved(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides("DASH", 0.5, "#0000FF"), "#FFFF99")
    base = model["paraShapes"][0]
    assert base["borderOffset"] == [0, 0, 0, 0] and base["borderConnect"] is False
    ps = dict(base, id=len(model["paraShapes"]), base=0, borderFill=bf, borderOffset=[283, 284, 100, 200],
              borderConnect=True)
    model["paraShapes"].append(ps)
    model["sections"][0]["paragraphs"][1]["ps"] = ps["id"]
    save(server, doc, model)
    got = check(path, hwp)
    saved = got["paraShapes"][ps["id"]]
    assert (saved["borderFill"], saved["borderOffset"], saved["borderConnect"]) == (bf, [283, 284, 100, 200], True)
    fill = got["borderFills"][bf]
    assert fill["sides"]["left"] == {"type": "DASH", "width": 0.5, "color": "#0000FF"} and fill["fill"] == "#FFFF99"
    assert got["sections"][0]["paragraphs"][1]["ps"] == ps["id"]
    again = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == again


@FORMATS
def test_paragraph_border_can_be_removed_again(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides(), None)
    ps = dict(model["paraShapes"][0], id=len(model["paraShapes"]), base=0, borderFill=bf)
    model["paraShapes"].append(ps)
    ps2 = dict(ps, id=ps["id"] + 1, base=ps["id"], borderFill=model["paraShapes"][0]["borderFill"],
               borderConnect=False)
    model["paraShapes"].append(ps2)
    save(server, doc, model)
    got = check(path, hwp)
    assert got["paraShapes"][ps2["id"]]["borderFill"] == model["paraShapes"][0]["borderFill"]


@FORMATS
@pytest.mark.parametrize("change", [
    {"borderFill": 999}, {"borderFill": -1}, {"borderFill": "2"}, {"borderOffset": [1, 2, 3]},
    {"borderOffset": [1, 2, 3, -4]}, {"borderOffset": [1, 2, 3, 99999]}, {"borderOffset": "0"},
    {"borderConnect": 1}, {"borderConnect": "yes"},
])
def test_bad_paragraph_border_values_are_refused(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["paraShapes"].append(dict(model["paraShapes"][0], id=len(model["paraShapes"]), base=0, **change))
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original


@FORMATS
def test_character_border_and_shade_are_saved(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides("SOLID", 0.3, "#00AA00"), None)
    cs = dict(model["charShapes"][0], id=len(model["charShapes"]), base=0, borderFill=bf, shade="#CCFFCC")
    model["charShapes"].append(cs)
    p = model["sections"][0]["paragraphs"][1]
    p["items"] = [{"t": "테두리 글자", "cs": cs["id"]}]
    save(server, doc, model)
    got = check(path, hwp)
    assert got["charShapes"][cs["id"]]["borderFill"] == bf and got["charShapes"][cs["id"]]["shade"] == "#CCFFCC"
    assert got["borderFills"][bf]["sides"]["top"]["color"] == "#00AA00"


@FORMATS
@pytest.mark.parametrize("change", [{"borderFill": 999}, {"borderFill": True}, {"shade": "blue"}])
def test_bad_character_border_values_are_refused(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["charShapes"].append(dict(model["charShapes"][0], id=len(model["charShapes"]), base=0, **change))
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original


@FORMATS
@pytest.mark.parametrize("bad", [
    {"type": "WIGGLY"}, {"width": 0.33}, {"color": "red"}, {"width": "0.4"},
])
def test_bad_border_fill_sides_are_refused(server, tmp_path, hwp, bad):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    s = sides()
    s["left"].update(bad)
    border_fill_entry(model, s, None)
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original


# -- page borders ---------------------------------------------------------------------------------


def page_border(model, bf, **entry):
    out = copy.deepcopy(model)
    pb = out["sections"][0]["pageBorder"]
    for key in ("BOTH", "EVEN", "ODD"):
        pb[key].update(borderFill=bf, **entry)
    return out


@FORMATS
def test_page_border_is_saved(server, tmp_path, hwp):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    save(server, doc, doc["model"])
    assert path.read_bytes() == original
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides("DOUBLE_SLIM", 0.5, "#123456"), "#EEEEFF")
    edited = page_border(model, bf, textBorder="CONTENT", headerInside=True, footerInside=True, fillArea="BORDER",
                         offset=[100, 200, 300, 400])
    edited["sections"][0]["pageBorder"]["ODD"]["offset"] = [1, 2, 3, 4]
    save(server, doc, edited)
    got = check(path, hwp)
    pb = got["sections"][0]["pageBorder"]
    assert pb == edited["sections"][0]["pageBorder"]
    assert got["borderFills"][bf]["fill"] == "#EEEEFF"
    again = path.read_bytes()
    save(server, doc, current(server, doc))
    assert path.read_bytes() == again


def test_page_border_file_facts(server, tmp_path):
    """HWPX: hp:pageBorderFill attributes and hp:offset; HWP 5.0: attribute bit 0 = paper, bits 1/2 header/footer
    inside, bits 3-4 fill area; offsets and the border fill id follow."""
    path = make_file(tmp_path, False)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides(), None)
    save(server, doc, page_border(model, bf, textBorder="CONTENT", headerInside=True, fillArea="PAGE", offset=[1, 2, 3, 4]))
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as zf:
        xml = zf.read("Contents/section0.xml").decode()
    import re

    tags = re.findall(r"<hp:pageBorderFill [^>]*>", xml)
    assert len(tags) == 3 and all(f'borderFillIDRef="{bf}"' in t and 'textBorder="CONTENT"' in t and 'headerInside="1"' in t
                                  and 'fillArea="PAGE"' in t for t in tags)
    assert re.findall(r'<hp:offset left="1" right="2" top="3" bottom="4"/>', xml)

    path = make_file(tmp_path, True, "h")
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides(), None)
    save(server, doc, page_border(model, bf, textBorder="CONTENT", headerInside=True, fillArea="PAGE", offset=[1, 2, 3, 4]))
    recs = [r for r in HwpFile.open(path.read_bytes()).records("BodyText/Section0") if r.tag == R.TAG_PAGE_BORDER_FILL]
    assert len(recs) == 3
    attr, *offs, ref = struct.unpack_from("<I4HH", recs[0].data)
    assert (attr & 0x1F, offs, ref) == (0b01010, [1, 2, 3, 4], bf)


@FORMATS
@pytest.mark.parametrize("change", [
    {"borderFill": 999}, {"borderFill": "1"}, {"textBorder": "PAGE"}, {"headerInside": 1}, {"fillArea": "ALL"},
    {"offset": [1, 2, 3]}, {"offset": [1, 2, 3, -1]}, {"offset": [1, 2, 3, 70000]}, {"offset": "0"},
])
def test_bad_page_borders_are_refused(server, tmp_path, hwp, change):
    path = make_file(tmp_path, hwp)
    original = path.read_bytes()
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    model["sections"][0]["pageBorder"]["BOTH"].update(change)
    save(server, doc, model, expect=400)
    assert path.read_bytes() == original
    save(server, doc, doc["model"])


@FORMATS
def test_page_border_of_a_new_section_follows_its_copy(server, tmp_path, hwp):
    from test_editor_pagesetup import many_paragraphs, split_at

    path = many_paragraphs(tmp_path, hwp)
    doc = open_doc(server, path)
    model = copy.deepcopy(doc["model"])
    bf = border_fill_entry(model, sides("SOLID", 0.7, "#AA0000"), None)
    edited = page_border(model, bf)
    edited = split_at(edited, 0, 3)
    edited["sections"][1]["pageBorder"] = copy.deepcopy(edited["sections"][0]["pageBorder"])
    edited["sections"][1]["pageBorder"]["BOTH"]["offset"] = [10, 20, 30, 40]
    save(server, doc, edited)
    got = check(path, hwp)
    assert got["sections"][0]["pageBorder"]["BOTH"]["borderFill"] == bf
    assert got["sections"][1]["pageBorder"]["BOTH"]["offset"] == [10, 20, 30, 40]
