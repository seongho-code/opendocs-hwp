"""Editor stage 4, server side: bullets, numbering (new definitions and the
paragraph shapes' ``heading``) and the fields of the character/paragraph
format dialogs, saved into both formats and read back."""

from __future__ import annotations

import copy

import pytest

from opendocs_hwp.app.server import load
from opendocs_hwp.hwp5.validate import validate_hwp
from opendocs_hwp.hwpx.validate import validate_hwpx

from test_editor_server import request, sample_doc, server  # noqa: F401  (server is a fixture)


def open_sample(server, tmp_path, hwp, name="h"):
    path = tmp_path / (f"{name}.hwp" if hwp else f"{name}.hwpx")
    if hwp:
        path.write_bytes(sample_doc().to_hwp_bytes())
    else:
        sample_doc().save(path)
    _, doc, _ = request(server, "POST", "/api/open", {"path": str(path)})
    return path, doc, copy.deepcopy(doc["model"])


def numbering_def(new_id, fmt="^1)", num_format="DIGIT"):
    levels = [{"level": k + 1, "start": 1, "align": "LEFT", "numFormat": num_format if k == 0 else "HANGUL_SYLLABLE",
               "format": fmt if k == 0 else f"^{k + 1}.", "textOffset": 50, "textOffsetPercent": True,
               "charShape": None} for k in range(7)]
    return {"id": new_id, "start": 1, "levels": levels}


def check(data, hwp):
    assert (validate_hwp(data) if hwp else validate_hwpx(data)) == []


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_bullets_and_numbering_are_saved(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp)
    nb, nn = len(model["bullets"]), len(model["numberings"])
    model["bullets"][str(nb + 1)] = {"id": nb + 1, "char": "◆"}
    model["numberings"][str(nn + 1)] = numbering_def(nn + 1, "(^1)")
    ps = model["paraShapes"]
    paras = model["sections"][0]["paragraphs"]
    m = len(ps)
    ps.append(dict(ps[paras[0]["ps"]], id=m, base=paras[0]["ps"], left=2000,
                   heading={"type": "BULLET", "id": nb + 1, "level": 0}))
    ps.append(dict(ps[paras[1]["ps"]], id=m + 1, base=paras[1]["ps"], left=4000, indent=-1500,
                   heading={"type": "NUMBER", "id": nn + 1, "level": 1}))
    paras[0]["ps"], paras[1]["ps"] = m, m + 1
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200, saved
    data = path.read_bytes()
    check(data, hwp)
    back = load(data).export()
    assert back["bullets"][nb + 1]["char"] == "◆"
    levels = back["numberings"][nn + 1]["levels"]
    assert levels[0]["format"] == "(^1)" and levels[0]["numFormat"] == "DIGIT"
    assert levels[1]["numFormat"] == "HANGUL_SYLLABLE"
    q = back["sections"][0]["paragraphs"]
    assert back["paraShapes"][q[0]["ps"]]["heading"] == {"type": "BULLET", "id": nb + 1, "level": 0}
    s1 = back["paraShapes"][q[1]["ps"]]
    assert s1["heading"] == {"type": "NUMBER", "id": nn + 1, "level": 1}
    assert (s1["left"], s1["indent"]) == (4000, -1500)

    # saving the same tables again adds nothing; turning it off is just another shape
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200 and path.read_bytes() == data
    ps.append(dict(ps[m], id=m + 2, base=m, heading={"type": "NONE", "id": 0, "level": 0}))
    paras[0]["ps"] = m + 2
    status, _, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200
    data = path.read_bytes()
    check(data, hwp)
    back = load(data).export()
    assert back["paraShapes"][back["sections"][0]["paragraphs"][0]["ps"]]["heading"]["type"] == "NONE"
    assert len(back["bullets"]) == nb + 1


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_outline_levels_one_to_seven(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp, "lv")
    ps = model["paraShapes"]
    paras = model["sections"][0]["paragraphs"]
    base = paras[1]["ps"]
    n = len(ps)
    for k in range(7):
        ps.append(dict(ps[base], id=n + k, base=base, heading={"type": "OUTLINE", "id": 0, "level": k}))
    paras[1]["ps"] = n + 6
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200, saved
    data = path.read_bytes()
    check(data, hwp)
    back = load(data).export()
    assert back["paraShapes"][n + 6]["heading"] == {"type": "OUTLINE", "id": 0, "level": 6}
    assert back["paraShapes"][n + 2]["heading"]["level"] == 2


@pytest.mark.parametrize("hwp", [False, True], ids=["hwpx", "hwp"])
def test_dialog_fields_round_trip(server, tmp_path, hwp):
    path, doc, model = open_sample(server, tmp_path, hwp, "dlg")
    cs, ps = model["charShapes"], model["paraShapes"]
    p = model["sections"][0]["paragraphs"][1]
    base = next(i["cs"] for i in p["items"] if "t" in i)
    n, m = len(cs), len(ps)
    cs.append(dict(cs[base], id=n, base=base, faces=["맑은 고딕"] * 7, size=1350, ratio=[90] * 7, spacing=[-5] * 7,
                   color="#112233", shade="#FFEE00", underline="BOTTOM", strike=True, sup=True, bold=True,
                   italic=True))
    ps.append(dict(ps[p["ps"]], id=m, base=p["ps"], align="DISTRIBUTE", left=1200, right=800, indent=-900,
                   before=300, after=450, lineType="AT_LEAST", lineValue=1800))
    ps.append(dict(ps[p["ps"]], id=m + 1, base=p["ps"], align="CENTER", lineType="BETWEEN_LINES", lineValue=500))
    p["items"] = [{"t": "대화상자", "cs": n}]
    p["ps"] = m
    model["sections"][0]["paragraphs"][0]["ps"] = m + 1
    status, saved, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": model})
    assert status == 200, saved
    data = path.read_bytes()
    check(data, hwp)
    back = load(data).export()
    r = back["sections"][0]["paragraphs"][1]
    c = back["charShapes"][r["items"][0]["cs"]]
    assert c["faces"] == ["맑은 고딕"] * 7 and c["size"] == 1350 and c["ratio"] == [90] * 7
    assert c["spacing"] == [-5] * 7 and c["color"] == "#112233" and c["shade"] == "#FFEE00"
    assert c["underline"] == "BOTTOM" and c["strike"] and c["sup"] and not c["sub"] and c["bold"] and c["italic"]
    s = back["paraShapes"][r["ps"]]
    assert (s["align"], s["left"], s["right"], s["indent"], s["before"], s["after"]) == (
        "DISTRIBUTE", 1200, 800, -900, 300, 450)
    assert (s["lineType"], s["lineValue"]) == ("AT_LEAST", 1800)
    s2 = back["paraShapes"][back["sections"][0]["paragraphs"][0]["ps"]]
    assert s2["align"] == "CENTER" and s2["lineType"] == "BETWEEN_LINES"


def test_bad_headings_and_definitions_are_refused(server, tmp_path):
    path, doc, model = open_sample(server, tmp_path, False, "bad")
    original = path.read_bytes()
    nb, nn = len(model["bullets"]), len(model["numberings"])
    ps = model["paraShapes"]
    n = len(ps)

    def attempt(mutate, words):
        m = copy.deepcopy(model)
        mutate(m)
        status, err, _ = request(server, "POST", f"/api/doc/{doc['id']}/save", {"model": m})
        assert status == 400 and words in err["error"], err

    def heading(kind, ref, level):
        return lambda m: m["paraShapes"].append(dict(ps[0], id=n, base=0,
                                                     heading={"type": kind, "id": ref, "level": level}))

    attempt(heading("BULLET", nb + 7, 0), "bullet")
    attempt(heading("NUMBER", nn + 7, 0), "numbering")
    attempt(heading("NUMBER", 1, 8), "heading")
    attempt(heading("TITLE", 1, 0), "heading")
    attempt(lambda m: m["bullets"].update({str(nb + 2): {"id": nb + 2, "char": "●"}}), "continue")
    attempt(lambda m: m["bullets"].update({str(nb + 1): {"id": nb + 1, "char": "ab"}}), "bullet character")
    attempt(lambda m: m["numberings"].update({str(nn + 1): {"id": nn + 1, "start": 1, "levels": []}}), "numbering")
    attempt(lambda m: m["numberings"].update({str(nn + 1): numbering_def(nn + 1, "^1", "WINGDING")}),
            "numbering level")
    assert path.read_bytes() == original
